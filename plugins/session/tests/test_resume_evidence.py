"""Offline recovery with disposable checkouts, a stub chain and no remote."""
from pathlib import Path

import pytest

from claude_session import gate, resume
from test_handoff_continuity import CHECK, NOTE, _run, git, launch, note, save, write
from test_handoff_continuity import box as _box

box = _box


@pytest.mark.parametrize("verb", ["publish", "push", "1. Publish"])
def test_local_tracking_is_not_a_publication_receipt(box, verb):
    first = save("- [ ] review")
    second = save("- [ ] review\n- [ ] verify")
    write(f"## Next act\nRESPAWN: {verb} {second} then verify release\n")
    for tip, contains in [(None, None), (first, False), (second, True), (None, None)]:
        if tip:
            git("update-ref", "refs/remotes/origin/main", tip)
        else:
            git("update-ref", "-d", "refs/remotes/origin/main")
        doc = resume.inspect(box["env"], box["crate"])
        assert "fresh remote receipt" in doc["next_act"]
        assert doc["next_act"].endswith(f"{verb} {second} then verify release")
        check, = doc["comparisons"]
        assert check["source"] == "local" and check["target"] == second
        assert check["ref_sha"] == tip and check["ancestor"] is contains
        assert check["remote_freshness"] == "unknown" and check["observed_at"] > 0
        summary = "\n".join(resume.lines(doc))
        assert (tip or "unavailable") in summary and "remote freshness unknown" in summary
    assert git("remote") == ""


def test_committed_handoff_does_not_imply_a_successor(box):
    folder, env = launch(box)
    write(note("- [ ] review"))
    assert _run(box, *CHECK, env=env)[0] == 0
    path = folder / "handoff-gen-1.json"
    data = path.read_bytes()
    path.unlink()
    with pytest.raises(ValueError, match="Check HEAD"):
        resume.inspect(box["env"], box["crate"], path)
    path.write_bytes(data)
    before = set(folder.iterdir())
    doc = resume.inspect(box["env"], box["crate"], path)
    assert doc["recovery"] == dict(committed=git("rev-parse", "HEAD"), handoff_published=1,
                                   acknowledged=None, first_action=None, stopped=None)
    assert path.read_bytes() == data and set(folder.iterdir()) == before
    Path(NOTE).write_text(note("- [ ] review") + " ")
    with pytest.raises(ValueError, match="differs"):
        resume.inspect(box["env"], box["crate"], path)
    Path(NOTE).write_text(note("- [ ] review"))
    git("commit", "--allow-empty", "-qm", "moved")
    with pytest.raises(ValueError, match="not HEAD"):
        resume.inspect(box["env"], box["crate"], path)


def test_rerun_record_cannot_replace_the_pinned_candidate(box, monkeypatch):
    sha = save("- [ ] review")
    git("update-ref", "refs/remotes/origin/main", sha)
    repo = str(box["crate"])
    job = dict(job_id="20261218-101112-7", expected_sha=sha, repo=repo,
               branch=git("branch", "--show-current"))
    attempt = "20261218-101113-8"
    monkeypatch.setattr(gate, "followed", lambda root, gid: attempt)
    result = dict(id=attempt, repo=repo, head=sha, exit=0)
    monkeypatch.setattr(gate, "show", lambda root, gid: result)
    def observe():
        return resume._observe(box["state"], job, set())
    passed = observe()
    assert passed["state"] == "passed" and passed["attempt_id"] == attempt
    assert passed["tracking"]["ref_sha"] == sha
    result["head"] = "0" * 40
    changed = observe()
    assert changed["state"] == "mismatch"
    assert resume._completed(sha, [changed], repo) is None


def test_successor_reports_are_explicit_private_and_idempotent(box):
    from test_continuity_matrix import pinned

    folder, env, sha = pinned(box, "- [ ] private task name")
    record = folder / "recovery-gen-2.json"

    def run(*args):
        return _run(box, "resume", *args, "--json", env=env)

    assert run("--inspect")[0] == 0 and not record.exists()
    assert run("--record", "first_action")[0] == 1
    assert run("--record", "acknowledged", "--handoff", env["AGENTIK_HANDOFF"])[0] == 1
    assert run("--inspect", "--record", "acknowledged")[0] == 2
    assert not record.exists()
    for event in ("acknowledged", "first_action", "stopped"):
        rc, out, err = run("--record", event)
        assert rc == 0, (out, err)
        raw = record.read_bytes()
        assert record.stat().st_mode & 0o777 == 0o600
        assert b"private task name" not in raw and b"verify results" not in raw
        assert run("--record", event)[0] == 0 and record.read_bytes() == raw
        stage = resume.inspect(box["env"], box["crate"], env["AGENTIK_HANDOFF"])["recovery"]
        assert stage["committed"] == sha and stage[event] > 0
    assert git("status", "--porcelain") == ""
    record.write_text("{}")
    assert run("--record", "stopped")[0] == 1 and record.read_text() == "{}"
    assert '"unverified"' in run("--inspect")[1]


def test_stop_before_acknowledgement_and_stale_launch(box):
    from test_continuity_matrix import pinned

    folder, env, _ = pinned(box, "- [ ] to do")
    env = {**box["env"], **env}
    stale = dict(env, AGENTIK_CHAIN_GEN="3")
    with pytest.raises(ValueError, match="precede"):
        resume.inspect(stale, box["crate"], report="acknowledged")
    stage = resume.inspect(env, box["crate"], report="stopped")["recovery"]
    assert stage["stopped"] and stage["acknowledged"] is None
    with pytest.raises(ValueError, match="already reported"):
        resume.inspect(env, box["crate"], report="acknowledged")
    (folder / "launch.json").write_text("{}")
    with pytest.raises(ValueError, match="generation"):
        resume.inspect(env, box["crate"], report="stopped")


def test_recovery_guidance_preserves_the_original_action_without_suggesting_replay(box):
    from test_continuity_matrix import pinned

    folder, env, _ = pinned(box, "- [ ] check output")
    env = {**box["env"], **env}
    for event, advice in [(None, "successor"), ("acknowledged", "already started"),
                          ("first_action", "do not repeat"), ("stopped", "stopped")]:
        if event:
            resume.inspect(env, box["crate"], report=event)
        before = {p: p.read_bytes() for p in folder.iterdir() if p.is_file()}
        doc = resume.inspect(env, box["crate"])
        assert doc["next_act"] == "verify results"
        assert advice in doc["recovery_advice"]
        text = list(resume.lines(doc))
        assert advice in text[0] and "verify results" in text[1]
        if event:
            assert "UTC" in next(line for line in text if line.startswith("reports"))
        assert before == {p: p.read_bytes() for p in folder.iterdir() if p.is_file()}


def test_recovery_refuses_out_of_order_receipts(box, monkeypatch):
    import json
    from types import SimpleNamespace
    from claude_session import recovery
    from test_continuity_matrix import pinned

    folder, env, _ = pinned(box, "- [ ] check output")
    env = {**box["env"], **env}
    resume.inspect(env, box["crate"], report="acknowledged")
    path = folder / "recovery-gen-2.json"
    before = path.read_bytes()
    data = json.loads(before)
    early = data["events"]["acknowledged"] - 1
    monkeypatch.setattr(recovery, "time", SimpleNamespace(time=lambda: early))
    with pytest.raises(ValueError, match="Check the clock"):
        resume.inspect(env, box["crate"], report="first_action")
    assert path.read_bytes() == before
    data["events"]["first_action"] = early
    path.write_text(json.dumps(data))
    doc = resume.inspect(env, box["crate"])
    assert doc["recovery"]["record"] == "unverified"
    assert "reconcile" in doc["recovery_advice"]
    with pytest.raises(ValueError, match="invalid recovery events"):
        resume.inspect(env, box["crate"], report="stopped")


def test_moving_branch_cannot_change_the_comparison_or_skip_work(box, monkeypatch):
    import subprocess

    first = save("- [ ] review")
    git("branch", "candidate")
    second = save("- [ ] review\n- [ ] verify")
    git("update-ref", "refs/remotes/origin/main", second)
    write("## Next act\nRESPAWN: land candidate then verify release\n")
    run = subprocess.run
    calls = []

    def move_before_comparison(argv, *args, **kwargs):
        if "merge-base" in argv and "--is-ancestor" in argv:
            calls.append(argv[-2:])
            git("update-ref", "refs/heads/candidate", second)
            git("update-ref", "refs/remotes/origin/main", first)
        return run(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", move_before_comparison)
    doc = resume.inspect(box["env"], box["crate"])
    assert calls == [[first, second]]
    check, = doc["comparisons"]
    assert check["target"] == "refs/heads/candidate"
    assert check["target_sha"] == first and check["ref_sha"] == second
    assert check["ancestor"] is True and check["target_moved"] is True
    assert doc["next_act"].startswith("Reconcile")
    summary = "\n".join(resume.lines(doc))
    assert first in summary and second in summary and "target moved" in summary


def test_short_commit_is_expanded_and_a_missing_target_stays_unknown(box):
    sha = save("- [ ] review")
    git("update-ref", "refs/remotes/origin/main", sha)
    for target, expected in ((sha[:10], sha), ("missing", None)):
        write(f"## Next act\nRESPAWN: land {target} then verify release\n")
        doc = resume.inspect(box["env"], box["crate"])
        check, = doc["comparisons"]
        assert check["target_sha"] == expected
        assert check["ref_sha"] == sha
        if expected:
            assert check["ancestor"] is True
            assert doc["next_act"] == "verify release"
        else:
            assert check["ancestor"] is None
            assert doc["next_act"].startswith("Reconcile")


def test_lost_tracking_ref_cannot_settle_a_gate_result(box, monkeypatch):
    import subprocess

    sha = save("- [ ] review")
    ref = "refs/remotes/origin/main"
    git("update-ref", ref, sha)
    repo = str(box["crate"])
    job = dict(job_id="20261218-101112-7", expected_sha=sha, repo=repo,
               branch=git("branch", "--show-current"))
    result = dict(id=job["job_id"], repo=repo, head=sha, exit=0, dirty=dict(start=0, end=0))
    monkeypatch.setattr(gate, "followed", lambda root, gid: gid)
    monkeypatch.setattr(gate, "show", lambda root, gid: result)
    run = subprocess.run

    def drop_ref(argv, *args, **kwargs):
        if "merge-base" in argv:
            git("update-ref", "-d", ref)
        return run(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", drop_ref)
    observed = resume._observe(box["state"], job, set())
    assert observed["state"] == "passed"
    assert observed["tracking"]["ancestor"] is True and observed["tracking"]["ref_moved"]
    assert observed["on_origin_main"] is None
    assert resume._completed(sha, [observed], repo) is None


@pytest.mark.parametrize("change", ["replace", "retire", "rerun", "exit_type"])
def test_changed_result_during_inspection_never_settles_work(box, monkeypatch, change):
    import json

    sha = save("- [ ] review")
    git("update-ref", "refs/remotes/origin/main", sha)
    gid, attempt = "20261218-101112-7", "20261218-101113-8"
    repo = str(box["crate"])
    job = dict(job_id=gid, expected_sha=sha, repo=repo, branch=git("branch", "--show-current"))
    root = box["state"]
    path = gate.result_path(root, gid)
    path.parent.mkdir(parents=True, exist_ok=True)
    result = dict(id=gid, repo=repo, head=sha, exit=0, dirty=dict(start=0, end=0))
    path.write_text(json.dumps(result))
    if change == "rerun":
        retry = gate.result_path(root, attempt)
        retry.parent.mkdir(parents=True, exist_ok=True)
        retry.write_text(json.dumps(dict(result, id=attempt)))
        path.write_text(json.dumps(dict(result, flake=gate.FLAKE, rerun=attempt)))
    compare = resume._tracking

    def changed(*args):
        tracking = compare(*args)
        if change == "retire":
            path.unlink()
        elif change == "rerun":
            # The old attempt still exists unchanged, but the gate no longer follows it.
            path.write_text(json.dumps(result))
        elif change == "exit_type":
            path.write_text(json.dumps(dict(result, exit=False)))
        else:
            path.write_text(json.dumps(dict(result, exit=1)))
        return tracking

    monkeypatch.setattr(resume, "_tracking", changed)
    observed = resume._observe(root, job, set())
    action = resume._next(f"## Next act\nRESPAWN: land {gid} then verify release", [observed], repo)
    assert action.startswith("Reconcile") and gid in action
    assert observed["state"] == "mismatch" and "exit" not in observed
    assert observed["attempt_id"] == (attempt if change == "rerun" else gid)
    assert observed["changed"] and observed["clean_check"] is None


@pytest.mark.parametrize("code", [-1, 256, False])
def test_invalid_gate_exit_cannot_settle_work(box, monkeypatch, code):
    sha = save("- [ ] review")
    git("update-ref", "refs/remotes/origin/main", sha)
    repo = str(box["crate"])
    job = dict(job_id="20261218-101112-7", expected_sha=sha, repo=repo,
               branch=git("branch", "--show-current"))
    result = dict(id=job["job_id"], repo=repo, head=sha, exit=code)
    monkeypatch.setattr(gate, "show", lambda root, gid: result)
    observed = resume._observe(box["state"], job, set())
    assert observed["state"] == "mismatch" and "exit" not in observed
    assert resume._completed(sha, [observed], repo) is None


@pytest.mark.parametrize("report", [None, "first_action"])
@pytest.mark.parametrize("change", ["commit", "charter", "handoff", "generation_type"])
def test_recheck_checkpoint_during_report_read(box, monkeypatch, change, report):
    from claude_session import recovery
    from test_continuity_matrix import pinned

    folder, launch_env, _ = pinned(box, "- [ ] inspect results")
    env = {**box["env"], **launch_env}
    resume.inspect(env, box["crate"], report="acknowledged")
    record = folder / "recovery-gen-2.json"
    before = record.read_bytes()
    read = recovery._read

    def change_checkpoint(*args):
        events = read(*args)
        if change == "commit":
            git("commit", "--allow-empty", "-qm", "new work")
        elif change == "charter":
            Path(NOTE).write_bytes(Path(NOTE).read_bytes() + b" ")
        elif change == "generation_type":
            import json
            path = Path(env["AGENTIK_HANDOFF"])
            path.write_text(json.dumps(dict(json.loads(path.read_text()), gen=True)))
        else:
            Path(env["AGENTIK_HANDOFF"]).write_text("{}")
        return events

    monkeypatch.setattr(recovery, "_read", change_checkpoint)
    with pytest.raises(ValueError, match="changed during inspection"):
        resume.inspect(env, box["crate"], report=report)
    assert record.read_bytes() == before


@pytest.mark.parametrize("defect", ["missing_action", "no_events", "duplicate_events"])
def test_invalid_report_is_never_extended(box, defect):
    import json
    from test_continuity_matrix import pinned

    folder, launch_env, _ = pinned(box, "- [ ] inspect results")
    env = {**box["env"], **launch_env}
    resume.inspect(env, box["crate"], report="acknowledged")
    path = folder / "recovery-gen-2.json"
    data = json.loads(path.read_text())
    if defect == "missing_action":
        del data["action"]
    elif defect == "no_events":
        data["events"] = {}
    raw = json.dumps(data)
    if defect == "duplicate_events":
        raw = '{"events":{"stopped":1},' + raw[1:]
    path.write_text(raw)
    doc = resume.inspect(env, box["crate"])
    assert doc["recovery"]["record"] == "unverified"
    assert doc["recovery"]["acknowledged"] is None
    rc, out, _ = _run(box, "resume", "--record", "stopped", "--json", env=launch_env)
    assert rc == 1 and json.loads(out)["ok"] is False
    assert path.read_text() == raw


@pytest.mark.parametrize("report", [None, "first_action"])
@pytest.mark.parametrize("change", ["branch", "tracking", "result", "rerun", "checkout", "unrelated"])
def test_recheck_selected_evidence_after_receipt_read(box, monkeypatch, change, report):
    import json
    import test_handoff_continuity as fixture
    from claude_session import recovery
    from test_continuity_matrix import pinned

    gid, retry = "20261218-101112-7", "20261218-101113-8"
    target = "candidate" if change in ("branch", "unrelated") else gid
    monkeypatch.setattr(fixture, "ACT", f"\n## Next act\nRESPAWN: land {target} then verify results\n")
    folder, launch_env, sha = pinned(box, "- [ ] inspect results")
    env = {**box["env"], **launch_env}
    git("branch", "candidate", sha)
    git("update-ref", "refs/remotes/origin/main", sha)
    path = gate.result_path(box["state"], gid)
    path.parent.mkdir(parents=True, exist_ok=True)
    job = dict(job_id=gid, repo=str(box["crate"]), branch=git("branch", "--show-current"),
               expected_sha=sha)
    result = dict(id=gid, repo=job["repo"], head=sha, exit=0)
    path.write_text(json.dumps(result))
    handoff = Path(env["AGENTIK_HANDOFF"])
    handoff.write_text(json.dumps(dict(json.loads(handoff.read_text()), pending_gate_jobs=[job])))
    assert resume.inspect(env, box["crate"], report="acknowledged")["next_act"] == "verify results"
    record = folder / "recovery-gen-2.json"
    before = record.read_bytes()
    read = recovery._read

    def replace_evidence(*args):
        events = read(*args)
        if change == "branch":
            git("branch", "-D", "candidate")
        elif change == "tracking":
            git("update-ref", "-d", "refs/remotes/origin/main")
        elif change == "checkout":
            git("checkout", "-q", "candidate")
        elif change in ("result", "unrelated"):
            path.write_text(json.dumps(dict(result, exit=1)))
        else:
            other = gate.result_path(box["state"], retry)
            other.parent.mkdir(parents=True, exist_ok=True)
            other.write_text(json.dumps(dict(result, id=retry)))
            path.write_text(json.dumps(dict(result, flake=gate.FLAKE, rerun=retry)))
        return events

    monkeypatch.setattr(recovery, "_read", replace_evidence)
    if change == "unrelated":
        doc = resume.inspect(env, box["crate"], report=report)
        assert doc["next_act"] == "verify results"
        assert bool(doc["recovery"]["first_action"]) == bool(report)
        return
    with pytest.raises(ValueError, match="evidence changed during inspection"):
        resume.inspect(env, box["crate"], report=report)
    assert record.read_bytes() == before


@pytest.mark.parametrize("tail", [b"", b" {}", b" " * 4096], ids=["complete", "extra", "oversize"])
def test_short_reads_do_not_hide_invalid_successor_reports(box, monkeypatch, tail):
    import os
    from test_continuity_matrix import pinned

    folder, launch_env, _ = pinned(box, "- [ ] inspect results")
    env = {**box["env"], **launch_env}
    stamp = resume.inspect(env, box["crate"], report="acknowledged")["recovery"]["acknowledged"]
    path = folder / "recovery-gen-2.json"
    prefix = path.read_bytes()
    path.write_bytes(prefix + tail)

    # End the first read on a valid JSON boundary when more bytes follow.
    original = path.stat()
    read = os.read

    def short_read(fd, size):
        if os.path.samestat(original, os.fstat(fd)):
            size = min(size, len(prefix) if tail else 7)
        return read(fd, size)

    monkeypatch.setattr(os, "read", short_read)
    stage = resume.inspect(env, box["crate"])["recovery"]
    if tail:
        with pytest.raises(ValueError):
            resume.inspect(env, box["crate"], report="first_action")
        assert path.read_bytes() == prefix + tail
        assert stage["record"] == "unverified" and stage["acknowledged"] is None
    else:
        assert stage["acknowledged"] == stamp
        assert resume.inspect(env, box["crate"], report="first_action")["recovery"]["first_action"]
