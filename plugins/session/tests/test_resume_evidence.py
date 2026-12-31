"""Offline recovery with disposable checkouts, a stub chain and no remote."""
import json
from pathlib import Path

import pytest

from claude_session import charter, gate, resume
from test_handoff_continuity import CHECK, NOTE, _run, git, launch, note, save, write
from test_handoff_continuity import box as _box

box = _box


@pytest.mark.parametrize("heading", ["# Appendix", "   ## Notes", "##\tNotes", "##"])
def test_empty_next_act_stops_before_a_later_section(tmp_path, heading):
    text = f"## Next act\n\n{heading}\nRESPAWN: review logs\n"
    assert resume._next(text, [], tmp_path) is None
    assert charter.next_act_line(text) is None
    assert list(charter.instructions(text)) == []


@pytest.mark.parametrize("first", ["#123 needs review", "##tag", "Inspect output"])
def test_hash_prefix_without_space_is_an_instruction(tmp_path, first):
    text = f"## Next act\n{first}\n  ## Notes\nLater\n"
    assert resume._next(text, [], tmp_path) == first
    assert charter.next_act_line(text) == first
    assert list(charter.instructions(text)) == [first]


def _write_result(box, result):
    path = gate.result_path(box["state"], result["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result))


@pytest.mark.parametrize("marker", ["+ ", "12) ", "- ", "* ", "1. "])
@pytest.mark.parametrize("verb", ["land", "merge"])
def test_listed_landing_requires_evidence_before_advancing(box, marker, verb):
    sha = save("- [ ] review")
    action = f"{marker}{verb} {sha} then verify"
    write(f"## Next act\nRESPAWN:\n{action}\n")
    doc = resume.inspect(box["env"], box["crate"])
    assert doc["next_act"].startswith("Reconcile") and doc["next_act"].endswith(action)
    git("update-ref", "refs/remotes/origin/main", sha)
    assert resume.inspect(box["env"], box["crate"])["next_act"] == "verify"
    assert git("remote") == ""


@pytest.mark.parametrize("action", ["+push topic", "12)publish notes", "1.2 release", "Review + push"])
def test_non_list_text_stays_verbatim(tmp_path, action):
    assert resume._next(f"## Next act\nRESPAWN: {action}\n", [], tmp_path) == action


@pytest.mark.parametrize("verb", ["publish", "push", "1. Publish", "+ Publish", "12) Push"])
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


@pytest.mark.parametrize("separator", [
    ", and then ", "; and then ", ". And then ", " and then ", ", then ", ", and ", " then ",
])
@pytest.mark.parametrize("verb", ["push", "publish"])
def test_completed_landing_keeps_the_publication_check(box, separator, verb):
    sha = save("- [ ] review")
    git("update-ref", "refs/remotes/origin/main", sha)
    write(f"## Next act\nRESPAWN: land {sha}{separator}{verb} {sha} then verify\n")
    doc = resume.inspect(box["env"], box["crate"])
    assert "fresh remote receipt" in doc["next_act"]
    assert doc["next_act"].endswith(f"{verb} {sha} then verify")
    assert len(doc["comparisons"]) == 2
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


def test_rerun_record_cannot_replace_the_pinned_candidate(box):
    sha = save("- [ ] review")
    git("update-ref", "refs/remotes/origin/main", sha)
    repo = str(box["crate"])
    job = dict(job_id="20261218-101112-7", expected_sha=sha, repo=repo,
               branch=git("branch", "--show-current"))
    attempt = "20261218-101113-8"
    gid = job["job_id"]
    _write_result(box, dict(id=gid, repo=repo, head=sha, exit=1, flake=gate.FLAKE, rerun=attempt))
    result = dict(id=attempt, repo=repo, head=sha, exit=0, rerun_of=gid)

    def observe():
        _write_result(box, result)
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


@pytest.mark.parametrize("missing,other", [
    ("refs/remotes/origin/main", "refs/heads/refs/remotes/origin/main"),
    ("refs/remotes/origin/main", "refs/tags/refs/remotes/origin/main"),
    ("refs/heads/candidate", "refs/tags/refs/heads/candidate"),
    ("refs/heads/candidate", "refs/heads/refs/heads/candidate"),
])
def test_similarly_named_ref_cannot_replace_missing_evidence(box, missing, other):
    sha = save("- [ ] review")
    git("update-ref", "refs/remotes/origin/main", sha)
    git("branch", "candidate")
    git("update-ref", other, sha)
    write("## Next act\nRESPAWN: land candidate then verify release\n")
    assert resume.inspect(box["env"], box["crate"])["next_act"] == "verify release"
    git("update-ref", "-d", missing)
    doc = resume.inspect(box["env"], box["crate"])
    check, = doc["comparisons"]
    key = "ref_sha" if missing.startswith("refs/remotes/") else "target_sha"
    assert check[key] is None and check["ancestor"] is None
    assert doc["next_act"].startswith("Reconcile")


@pytest.mark.parametrize("target", [
    "can`didate", "`candidate", "candidate`", "candidate..", "candidate...", "candidate..,",
])
def test_inspection_never_shortens_a_different_target(box, target):
    landed = save("- [ ] review")
    git("branch", "candidate")
    git("update-ref", "refs/remotes/origin/main", landed)
    pending = save("- [ ] review\n- [ ] verify")
    git("branch", "can`didate", pending)
    write(f"## Next act\nRESPAWN: land {target} then verify release\n")
    doc = resume.inspect(box["env"], box["crate"])
    assert doc["next_act"].startswith("Reconcile")
    assert target in doc["next_act"]
    assert not doc["comparisons"]


@pytest.mark.parametrize("target", [
    "candidate", "candidate.", "`candidate`", "`candidate`.", "`candidate {sha}`",
    "candidate `{sha}`", "`candidate` `{sha}`", "`{sha}`",
])
def test_inspection_keeps_complete_markdown_targets(box, target):
    sha = save("- [ ] review")
    git("branch", "candidate")
    git("update-ref", "refs/remotes/origin/main", sha)
    write(f"## Next act\nRESPAWN: land {target.format(sha=sha)} then verify release\n")
    doc = resume.inspect(box["env"], box["crate"])
    assert doc["next_act"] == "verify release"
    comparison, = doc["comparisons"]
    assert comparison["target_sha"] == sha


def test_lost_tracking_ref_stays_lost_during_comparison(box, monkeypatch):
    import subprocess

    sha = save("- [ ] review")
    ref = "refs/remotes/origin/main"
    git("update-ref", ref, sha)
    git("tag", ref)
    write(f"## Next act\nRESPAWN: land {sha} then verify release\n")
    run = subprocess.run

    def lose_tracking(argv, *args, **kwargs):
        if "merge-base" in argv and "--is-ancestor" in argv:
            git("update-ref", "-d", ref)
        return run(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", lose_tracking)
    doc = resume.inspect(box["env"], box["crate"])
    check, = doc["comparisons"]
    assert check["ancestor"] is True and check["ref_moved"] is True
    assert doc["next_act"].startswith("Reconcile")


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
    _write_result(box, result)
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


@pytest.mark.parametrize("change", ["replace", "retire", "rerun", "parent", "exit_type"])
def test_changed_result_during_inspection_never_settles_work(box, monkeypatch, change):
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
    if change in ("rerun", "parent"):
        retry = gate.result_path(root, attempt)
        retry.parent.mkdir(parents=True, exist_ok=True)
        retry.write_text(json.dumps(dict(result, id=attempt, rerun_of=gid)))
        parent = dict(result, exit=1, flake=gate.FLAKE, rerun=attempt)
        path.write_text(json.dumps(parent))
    compare = resume._tracking

    def changed(*args):
        tracking = compare(*args)
        if change == "retire":
            path.unlink()
        elif change == "rerun":
            # The old attempt still exists unchanged, but the gate no longer follows it.
            path.write_text(json.dumps(result))
        elif change == "parent":
            path.write_text(json.dumps(dict(parent, branch="other")))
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
    assert observed["attempt_id"] == (attempt if change in ("rerun", "parent") else gid)
    assert observed["changed"] and observed["clean_check"] is None


@pytest.mark.parametrize("code", [-1, 256, False])
def test_invalid_gate_exit_cannot_settle_work(box, code):
    sha = save("- [ ] review")
    git("update-ref", "refs/remotes/origin/main", sha)
    repo = str(box["crate"])
    job = dict(job_id="20261218-101112-7", expected_sha=sha, repo=repo,
               branch=git("branch", "--show-current"))
    result = dict(id=job["job_id"], repo=repo, head=sha, exit=code)
    _write_result(box, result)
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
@pytest.mark.parametrize("change", ["branch", "tracking", "result", "rerun", "parent", "checkout",
                                    "queue", "queue_parent", "queue_retry", "queue_same", "unrelated"])
def test_recheck_selected_evidence_after_receipt_read(box, monkeypatch, change, report):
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
    if change in ("parent", "queue_parent", "queue_retry"):
        other = gate.result_path(box["state"], retry)
        other.parent.mkdir(parents=True)
        other.write_text(json.dumps(dict(result, id=retry, rerun_of=gid)))
        result.update(exit=1, flake=gate.FLAKE, rerun=retry)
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
        elif change.startswith("queue"):
            queued = retry if change == "queue_retry" else gid
            path_in_queue = gate._queue(box["state"]) / (queued + ".json")
            path_in_queue.parent.mkdir(parents=True, exist_ok=True)
            branch = job["branch"] if change == "queue_same" else "other"
            path_in_queue.write_text(json.dumps(dict(id=queued, repo=job["repo"], branch=branch,
                                                     expected_sha=sha)))
        elif change == "parent":
            # The same retry is still selected but now belongs to a different candidate.
            path.write_text(json.dumps(dict(result, head="0" * 40)))
        elif change in ("result", "unrelated"):
            path.write_text(json.dumps(dict(result, exit=1)))
        else:
            other = gate.result_path(box["state"], retry)
            other.parent.mkdir(parents=True, exist_ok=True)
            other.write_text(json.dumps(dict(result, id=retry)))
            path.write_text(json.dumps(dict(result, flake=gate.FLAKE, rerun=retry)))
        return events

    monkeypatch.setattr(recovery, "_read", replace_evidence)
    if change in ("unrelated", "queue_same"):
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


def test_disagreeing_queue_identity_refuses_before_commit(box):
    from test_continuity_matrix import pinned

    folder, env, head = pinned(box, "- [ ] review")
    write(note("- [ ] review\n- [ ] verify"))
    gid = "20261218-101112-7"
    path = gate._queue(box["state"]) / (gid + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    job = dict(id=gid, chain=gate.environment_chain(env), repo=str(box["crate"]),
               branch=git("branch", "--show-current"), expected_sha=head)
    path.write_text(json.dumps(dict(job, id="private detail")))
    handoff = folder / "handoff-gen-2.json"
    rc, out, err = _run(box, *CHECK, env=env)
    assert git("rev-parse", "HEAD") == head and not handoff.exists()
    assert rc == 2 and gid in err and "private detail" not in out + err
    path.write_text(json.dumps(job))
    assert _run(box, *CHECK, env=env)[0] == 0
    assert [j["job_id"] for j in json.loads(handoff.read_text())["pending_gate_jobs"]] == [gid]


@pytest.mark.parametrize("change", ["missing", "invalid", "wrong_id", "wrong_repo", "branch",
                                    "expected_sha", "head", "missing_exit", "bad_exit", "retry_head",
                                    "retry_pending", "retry_pass", "failed", "legacy", "passed"])
def test_checkpoint_retires_only_a_matching_terminal_attempt(box, change):
    from test_continuity_matrix import pinned

    folder, env, sha = pinned(box, "- [ ] review")
    job_id, retry = "20261218-101112-7", "20261218-101113-8"
    job = dict(job_id=job_id, repo=str(box["crate"]), branch=git("branch", "--show-current"),
               expected_sha=sha)
    prior = Path(env["AGENTIK_HANDOFF"])
    prior.write_text(json.dumps(dict(json.loads(prior.read_text()), pending_gate_jobs=[job])))
    before = prior.read_bytes()
    result = dict(id=job_id, repo=job["repo"], head=sha, exit=0)
    if change != "legacy":
        result.update(branch=job["branch"], expected_sha=sha)
    if change == "wrong_id":
        result["id"] = retry
    elif change == "wrong_repo":
        result["repo"] = str(folder)
    elif change == "branch":
        result["branch"] = "other"
    elif change in ("expected_sha", "head"):
        result[change] = "0" * 40
    elif change == "missing_exit":
        del result["exit"]
    elif change == "bad_exit":
        result["exit"] = False
    elif change == "failed":
        result["exit"] = 1
    elif change.startswith("retry_"):
        attempt = gate.result_path(box["state"], retry)
        attempt.parent.mkdir(parents=True)
        if change != "retry_pending":
            head = sha if change == "retry_pass" else "0" * 40
            attempt.write_text(json.dumps(dict(result, id=retry, head=head, rerun_of=job_id)))
        result.update(exit=1, flake=gate.FLAKE, rerun=retry)
    path = gate.result_path(box["state"], job_id)
    path.parent.mkdir(parents=True)
    if change != "missing":
        path.write_text("{" if change == "invalid" else json.dumps(result))
    write(note("- [ ] review\n- [ ] verify"))
    rc, out, err = _run(box, *CHECK, env=env)
    assert rc == 0, (out, err)
    assert prior.read_bytes() == before
    handoff = folder / "handoff-gen-2.json"
    settled = change in ("legacy", "passed", "failed", "retry_pass")
    assert json.loads(handoff.read_text())["pending_gate_jobs"] == ([] if settled else [job])


@pytest.mark.parametrize("change", ["replaced", "wrong_parent", "unrelated_retry"])
def test_inherited_job_needs_a_stable_link_to_its_result(box, monkeypatch, change):
    root = box["state"]
    gid, retry = "20261218-101112-7", "20261218-101113-8"
    sha = "1" * 40
    job = dict(job_id=gid, repo=str(box["crate"]), branch="topic", expected_sha=sha)
    result = dict(id=gid, repo=job["repo"], head=sha, exit=1, flake=gate.FLAKE, rerun=retry)
    parent, attempt = (gate.result_path(root, ident) for ident in (gid, retry))
    for path in (parent, attempt):
        path.parent.mkdir(parents=True)
    parent.write_text(json.dumps(dict(result, id=retry) if change == "wrong_parent" else result))
    record = dict(id=retry, repo=job["repo"], head=sha, exit=0,
                  rerun_of=retry if change == "unrelated_retry" else gid)
    attempt.write_text(json.dumps(record))
    read = gate._load

    def replace(path, *args, **kwargs):
        data = read(path, *args, **kwargs)
        if change == "replaced" and path == attempt:
            attempt.write_text(json.dumps(dict(record, exit=False)))
        return data

    monkeypatch.setattr(gate, "_load", replace)
    assert not resume.settled(root, job)


@pytest.mark.parametrize("case", ["missing", "wrong_parent", "wrong_commit", "unrelated", "no_link",
                                  "queued", "queued_exit", "nested", "passed", "failed", "withdrawn"])
def test_inspection_requires_linked_attempt_before_skipping(box, case):
    root = box["state"]
    sha = save("- [ ] review")
    git("update-ref", "refs/remotes/origin/main", sha)
    gid, retry = "20261218-101112-7", "20261218-101113-8"
    job = dict(job_id=gid, repo=str(box["crate"]), branch=git("branch", "--show-current"),
               expected_sha=sha)
    parent, attempt = (gate.result_path(root, ident) for ident in (gid, retry))
    parent.parent.mkdir(parents=True)
    first = dict(id=gid, repo=job["repo"], head=sha, exit=1, flake=gate.FLAKE, rerun=retry)
    result = dict(id=retry, repo=job["repo"], head=sha, exit=0, rerun_of=gid)
    if case == "wrong_parent":
        first["id"] = retry
    elif case == "wrong_commit":
        first["head"] = "0" * 40
    elif case == "unrelated":
        result["rerun_of"] = retry
    elif case == "no_link":
        del result["rerun_of"]
    elif case in ("queued", "queued_exit"):
        attempt = gate._queue(root) / (retry + ".json")
        if case == "queued":
            del result["exit"]
    elif case == "nested":
        result.update(exit=1, flake=gate.FLAKE, rerun=gid)
    elif case == "failed":
        result["exit"] = 1
    elif case == "withdrawn":
        first["flake"] = gate.NOT_RERUN
    parent.write_text(json.dumps(first))
    if case not in ("missing", "withdrawn"):
        attempt.parent.mkdir(parents=True, exist_ok=True)
        attempt.write_text(json.dumps(result))
    observed = resume._observe(root, job, set())
    action = resume._next(f"## Next act\nRESPAWN: land {gid} then verify", [observed], box["crate"])
    complete = case in ("passed", "failed", "withdrawn")
    assert resume.settled(root, job) is complete
    if complete:
        assert action == "verify"
        assert observed["state"] == ("passed" if case == "passed" else "failed")
    else:
        assert action.startswith("Reconcile") and gid in action
        assert observed["state"] == ("queued" if case == "queued" else "mismatch")
        assert "exit" not in observed


def _fresh_launch(box, gen=1, **fields):
    env = dict(box["env"], AGENTIK_HOST="codex", AGENTIK_CHAIN="fixture", AGENTIK_CHAIN_GEN=str(gen))
    folder = resume.home(box["state"], env["AGENTIK_CHAIN"])
    folder.mkdir(parents=True)
    launch = dict(gen=gen, incoming=False, cwd=str(box["crate"]), charter_dir="notes")
    launch.update(fields)
    (folder / "launch.json").write_text(json.dumps(launch))
    write("## Next act\nRESPAWN: unrelated work\n")
    return env


@pytest.mark.parametrize("gen", [1, 3])
def test_inspect_without_a_handoff_uses_the_launch_directory(box, gen):
    env = _fresh_launch(box, gen)
    empty = resume.inspect(env, box["crate"])
    assert empty["charter_path"] is None and empty["next_act"] is None
    path = Path("notes") / Path(NOTE).name
    write("## Next act\nRESPAWN: selected work\n", path)
    rc, out, err = _run(box, "resume", "--inspect", "--json", env=env)
    assert rc == 0, err
    doc = json.loads(out)
    assert doc["next_act"] == "selected work" and doc["charter_path"] == str(path.resolve())
    assert "unrelated work" not in out
    assert resume.inspect(box["env"], box["crate"])["next_act"] == "unrelated work"


@pytest.mark.parametrize("change", [{"cwd": "elsewhere"}, {"incoming": True}, {"charter_dir": None},
                                     {"charter_dir": "../other"}, {"charter_dir": ""}])
def test_first_inspection_refuses_invalid_launch_instead_of_default_work(box, change):
    env = _fresh_launch(box, **change)
    with pytest.raises(ValueError):
        resume.inspect(env, box["crate"])


@pytest.mark.parametrize("link", ["history", "sittings", "file", "none"])
def test_standalone_inspection_checks_the_default_charter_path(box, link):
    write("## Next act\nRESPAWN: inspect selected work\n")
    if link != "none":
        entry = {"history": Path("history"), "sittings": Path(NOTE).parent, "file": Path(NOTE)}[link]
        elsewhere = box["tmp"] / "elsewhere"
        entry.rename(elsewhere)
        entry.symlink_to(elsewhere, target_is_directory=elsewhere.is_dir())
    rc, out, err = _run(box, "resume", "--inspect", "--json")
    if link == "none":
        assert rc == 0 and json.loads(out)["next_act"] == "inspect selected work"
    else:
        assert rc == 1 and "inspect selected work" not in out + err
        doc = json.loads(out)
        assert doc["ok"] is False and "charter" in doc["error"] and "symbolic" in doc["error"]


def test_standalone_inspection_rechecks_a_replaced_charter_path(box, monkeypatch):
    write("## Next act\nRESPAWN: inspect selected work\n")
    choose = resume._next

    def change_inputs(*args):
        action = choose(*args)
        elsewhere = box["tmp"] / "other.md"
        Path(NOTE).rename(elsewhere)
        Path(NOTE).symlink_to(elsewhere)
        return action

    monkeypatch.setattr(resume, "_next", change_inputs)
    with pytest.raises(ValueError, match="charter"):
        resume.inspect(box["env"], box["crate"])


@pytest.mark.parametrize("link", ["folder", "file"])
def test_first_inspection_refuses_linked_charters(box, link):
    env = _fresh_launch(box)
    folder = Path("notes")
    if link == "folder":
        folder.symlink_to(Path(NOTE).parent.resolve(), target_is_directory=True)
    else:
        folder.mkdir()
        (folder / Path(NOTE).name).symlink_to(Path(NOTE).resolve())
    with pytest.raises(ValueError, match="charter"):
        resume.inspect(env, box["crate"])


@pytest.mark.parametrize("directory, accepted", [
    ("./history/sittings/", True), ("history//sittings", True),
    (".", False), ("", False), (None, False), (["history/sittings"], False),
    ("/history/sittings", False), ("elsewhere/../history/sittings", False),
])
def test_receipt_checks_the_same_directory_as_checkpoint(box, directory, accepted):
    from test_continuity_matrix import pinned

    folder, env, _ = pinned(box, "- [ ] review")
    env = {**box["env"], **env}
    path = folder / "launch.json"
    launch = json.loads(path.read_text())
    launch["charter_dir"] = directory
    path.write_text(json.dumps(launch))
    if accepted:
        assert resume._note(box["crate"], launch, NOTE)
        stage = resume.inspect(env, box["crate"], report="acknowledged")["recovery"]
        assert stage["acknowledged"]
    else:
        with pytest.raises(ValueError, match="current launch"):
            resume.inspect(env, box["crate"], report="acknowledged")
        assert not (folder / "recovery-gen-2.json").exists()


@pytest.mark.parametrize("change", [
    {"gen": 3}, {"gen": True}, {"incoming": False}, {"incoming": 1},
    {"cwd": "elsewhere"}, {"base": "0" * 40}, {"charter_dir": "other"},
])
def test_implicit_inspection_needs_the_current_launch(box, change):
    from test_continuity_matrix import pinned

    folder, launch_env, _ = pinned(box, "- [ ] inspect results")
    env = {**box["env"], **launch_env}
    path = folder / "launch.json"
    path.write_text(json.dumps(dict(json.loads(path.read_text()), **change)))
    with pytest.raises(ValueError, match="launch"):
        resume.inspect(env, box["crate"])
    # An explicit historical inspection makes no claim about this launch.
    doc = resume.inspect(env, box["crate"], handoff=env["AGENTIK_HANDOFF"])
    assert doc["next_act"] == "verify results"
    assert not (folder / "recovery-gen-2.json").exists()


def test_inspection_rechecks_launch_after_reading_successor_report(box, monkeypatch):
    from claude_session import recovery
    from test_continuity_matrix import pinned

    folder, launch_env, _ = pinned(box, "- [ ] inspect results")
    env = {**box["env"], **launch_env}
    resume.inspect(env, box["crate"], report="acknowledged")
    record = folder / "recovery-gen-2.json"
    before = record.read_bytes()
    read = recovery._read

    def change_launch(*args):
        events = read(*args)
        (folder / "launch.json").write_text("{}")
        return events

    monkeypatch.setattr(recovery, "_read", change_launch)
    with pytest.raises(ValueError, match="launch"):
        resume.inspect(env, box["crate"])
    assert record.read_bytes() == before


@pytest.mark.parametrize("change", ["launch", "edit", "delete", "newer", "created", "tracking"])
def test_first_inspection_rechecks_selection_after_gate_reads(box, monkeypatch, change):
    env = _fresh_launch(box)
    path = Path("notes") / Path(NOTE).name
    first = save("- [ ] review")
    second = save("- [ ] review\n- [ ] verify")
    git("branch", "candidate")
    git("update-ref", "refs/remotes/origin/main", second)
    if change != "created":
        write("## Next act\nRESPAWN: land candidate then verify release\n", path)
    choose = resume._next

    def change_inputs(*args):
        action = choose(*args)
        assert action == (None if change == "created" else "verify release")
        if change == "launch":
            (resume.home(box["state"], "fixture") / "launch.json").write_text("{}")
        elif change == "edit":
            write("## Next act\nRESPAWN: stop\n", path)
        elif change == "delete":
            path.unlink()
        elif change == "tracking":
            git("update-ref", "refs/remotes/origin/main", first)
        else:
            write("## Next act\nRESPAWN: stop\n", path.with_name("2026-12-20-2.md"))
        return action

    monkeypatch.setattr(resume, "_next", change_inputs)
    with pytest.raises(ValueError, match="launch|changed during inspection"):
        resume.inspect(env, box["crate"])


@pytest.mark.parametrize("change", ["repo", "branch", "expected_sha", "same"])
@pytest.mark.parametrize("operation", ["inspect", "acknowledge", "checkpoint"])
def test_a_gate_id_cannot_replace_another_pin(box, change, operation):
    from test_continuity_matrix import pinned

    folder, env, head = pinned(box, "- [ ] review")
    job = dict(job_id="20261218-101112-7", repo=str(box["crate"]), branch="topic",
               expected_sha=head)
    second = dict(job)
    if change != "same":
        second[change] = {"repo": str(folder), "branch": "another", "expected_sha": "0" * 40}[change]
    prior = Path(env["AGENTIK_HANDOFF"])
    prior.write_text(json.dumps(dict(json.loads(prior.read_text()), pending_gate_jobs=[job, second])))
    before = prior.read_bytes()
    receipt = folder / "recovery-gen-2.json"
    successor = folder / "handoff-gen-2.json"
    if operation == "checkpoint":
        write(note("- [ ] review\n- [ ] verify"))
        args = CHECK
    else:
        args = ["resume", "--inspect", "--json"] if operation == "inspect" else [
            "resume", "--record", "acknowledged", "--json"]
    rc, out, err = _run(box, *args, env=env)
    assert prior.read_bytes() == before
    if change != "same":
        assert rc != 0, (out, err)
        error = err if operation == "checkpoint" else json.loads(out)["error"]
        assert "conflicting pending gate job" in error
        assert not receipt.exists() and not successor.exists()
        assert git("rev-parse", "HEAD") == head
        assert git("diff", "--cached", "--name-only") == ""
    elif operation == "checkpoint":
        assert rc == 0, (out, err)
        assert json.loads(successor.read_text())["pending_gate_jobs"] == [job]
    else:
        assert rc == 0 and len(json.loads(out)["jobs"]) == 1, (out, err)
        assert receipt.exists() == (operation == "acknowledge")


@pytest.mark.parametrize("field", ["repo", "branch", "expected_sha", "same"])
@pytest.mark.parametrize("source", ["handoff", "result"])
def test_a_queue_pin_cannot_be_replaced_during_capture(box, field, source):
    from test_continuity_matrix import pinned

    folder, env, head = pinned(box, "- [ ] review")
    gid = "20261218-101112-7"
    pin = dict(repo=str(box["crate"]), branch=git("branch", "--show-current"), expected_sha=head)
    prior = Path(env["AGENTIK_HANDOFF"])
    if source == "handoff":
        prior.write_text(json.dumps(dict(json.loads(prior.read_text()),
                                         pending_gate_jobs=[dict(pin, job_id=gid)])))
    else:
        _write_result(box, dict(pin, id=gid, head=head, exit=0))
    before = prior.read_bytes()
    queued = dict(pin, id=gid, chain=gate.environment_chain(env))
    if field != "same":
        queued[field] = {"repo": str(folder), "branch": "other", "expected_sha": "0" * 40}[field]
    path = gate._queue(box["state"]) / (gid + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(queued))
    write(note("- [ ] review\n- [ ] verify"))
    rc, out, err = _run(box, *CHECK, env=env)
    assert prior.read_bytes() == before
    handoff = folder / "handoff-gen-2.json"
    if field == "same":
        assert rc == 0, (out, err)
        assert json.loads(handoff.read_text())["pending_gate_jobs"] == [dict(pin, job_id=gid)]
    else:
        assert rc == 2 and gid in err, (out, err)
        assert not handoff.exists()
        assert git("rev-parse", "HEAD") == head
        assert git("diff", "--cached", "--name-only") == ""


@pytest.mark.parametrize("inherited", [False, True])
def test_standalone_capture_checks_only_the_named_queue_entries(box, inherited):
    root = box["state"]
    gid = "20261218-101112-7"
    pin = dict(repo=str(box["crate"]), branch="topic", expected_sha="1" * 40)
    job = dict(pin, job_id=gid)
    args = {"inherited": [job]} if inherited else {"requested": [gid]}
    _write_result(box, dict(pin, id=gid, head=pin["expected_sha"], exit=0))
    queue = gate._queue(root)
    queue.mkdir(parents=True, exist_ok=True)
    (queue / "20261218-101113-8.json").write_text("{")
    assert resume.capture(root, {}, **args) == [job]
    (queue / (gid + ".json")).write_text(json.dumps(dict(pin, id=gid, branch="other")))
    with pytest.raises(ValueError, match=gid):
        resume.capture(root, {}, **args)


@pytest.mark.parametrize("event, initial", [
    ("acknowledged", ()),
    ("first_action", ("acknowledged",)),
    ("stopped", ("acknowledged", "first_action")),
    ("acknowledged", ("acknowledged",)),
])
def test_inspection_rechecks_progress_after_verifying_evidence(box, monkeypatch, event, initial):
    from test_continuity_matrix import pinned

    folder, launch_env, _ = pinned(box, "- [ ] inspect results")
    env = {**box["env"], **launch_env}
    repo = box["crate"]
    for previous in initial:
        resume.inspect(env, repo, report=previous)
    verify = resume._recheck_evidence
    record = folder / "recovery-gen-2.json"
    writes = []

    def advance(*args):
        verify(*args)
        monkeypatch.setattr(resume, "_recheck_evidence", verify)
        resume.inspect(env, repo, report=event)
        writes.append(record.read_bytes())

    monkeypatch.setattr(resume, "_recheck_evidence", advance)
    if event in initial:
        assert resume.inspect(env, repo)["recovery"][event]
    else:
        with pytest.raises(ValueError, match="progress changed during inspection"):
            resume.inspect(env, repo)
    assert writes == [record.read_bytes()]
    assert resume.inspect(env, repo)["recovery"][event]


def test_extending_a_report_cannot_exceed_its_read_limit(box):
    from test_continuity_matrix import pinned

    folder, launch_env, _ = pinned(box, "- [ ] inspect results")
    env, repo = {**box["env"], **launch_env}, box["crate"]
    stamp = resume.inspect(env, repo, report="acknowledged")["recovery"]["acknowledged"]
    path = folder / "recovery-gen-2.json"
    data = json.loads(path.read_bytes())
    data["extra"] = ""
    data["extra"] = "a" * (4096 - len(json.dumps(data)))
    before = json.dumps(data).encode()
    assert len(before) == 4096
    path.write_bytes(before)
    assert resume.inspect(env, repo)["recovery"]["acknowledged"] == stamp
    with pytest.raises(ValueError, match="oversized recovery record"):
        resume.inspect(env, repo, report="first_action")
    assert path.read_bytes() == before
    assert resume.inspect(env, repo)["recovery"]["acknowledged"] == stamp


def test_reporting_does_not_overwrite_a_stop_seen_during_verification(box, monkeypatch):
    from test_continuity_matrix import pinned

    folder, launch_env, _ = pinned(box, "- [ ] inspect results")
    env, repo = {**box["env"], **launch_env}, box["crate"]
    resume.inspect(env, repo, report="acknowledged")
    path = folder / "recovery-gen-2.json"
    data = json.loads(path.read_bytes())
    data["events"]["stopped"] = data["events"]["acknowledged"] + 1
    stopped = json.dumps(data).encode()
    verify = resume._recheck_evidence

    def changed(*args):
        verify(*args)
        path.write_bytes(stopped)

    monkeypatch.setattr(resume, "_recheck_evidence", changed)
    with pytest.raises(ValueError, match="progress changed"):
        resume.inspect(env, repo, report="first_action")
    assert path.read_bytes() == stopped


@pytest.mark.parametrize("file", ["handoff", "launch"])
def test_ambiguous_generation_cannot_authorize_a_receipt(box, file):
    from test_continuity_matrix import pinned

    folder, launch_env, _ = pinned(box, "- [ ] inspect results")
    env = {**box["env"], **launch_env}
    path = folder / ("handoff-gen-1.json" if file == "handoff" else "launch.json")
    before = '{"gen":99,' + path.read_text()[1:]
    path.write_text(before)
    with pytest.raises((ValueError, gate.GateError)):
        resume.inspect(env, box["crate"], report="acknowledged")
    assert not (folder / "recovery-gen-2.json").exists()
    assert path.read_text() == before


@pytest.mark.parametrize("source", ["queue", "result", "nested"])
def test_duplicate_fields_cannot_retire_a_gate_pin(box, source):
    root = box["state"]
    sha = save("- [ ] review")
    git("update-ref", "refs/remotes/origin/main", sha)
    gid = "20261218-101112-7"
    job = dict(job_id=gid, repo=str(box["crate"]), branch=git("branch", "--show-current"),
               expected_sha=sha)
    result = dict(id=gid, repo=job["repo"], head=sha, exit=0, dirty={"start": 0, "end": 0})
    _write_result(box, result)
    path = gate.result_path(root, gid)
    if source == "queue":
        path = gate._queue(root) / (gid + ".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"repo":"different","repo":' + json.dumps(job["repo"]) + ',"id":"' + gid + '"}')
    elif source == "result":
        path.write_text('{"exit":1,' + path.read_text()[1:])
    else:
        path.write_text(path.read_text().replace('"start": 0', '"start": 1, "start": 0'))
    before = path.read_bytes()
    assert not resume.settled(root, job)
    observed = resume._observe(root, job, set())
    assert observed["state"] in ("unavailable", "mismatch")
    assert resume._next(f"## Next act\nRESPAWN: land {gid} then verify", [observed],
                        box["crate"]).startswith("Reconcile")
    assert path.read_bytes() == before


def test_ambiguous_or_too_deep_gate_record_uses_the_existing_read_error(tmp_path):
    from claude_session import chain

    path = tmp_path / "record.json"
    for text in ('{"id":"one","id":"two"}', '{"x":' + '[' * 10000 + '0' + ']' * 10000 + '}'):
        path.write_text(text)
        with pytest.raises(gate.GateError, match="does not parse"):
            gate._load(path, strict=True)
        assert gate._load(path) is None
        assert chain._json(path) == {}


@pytest.mark.parametrize("case", ["missing", "moved", "wrong_link", "nested", "self", "bad_id",
                                  "queue_parent", "queue_child", "normal", "queued", "failed"])
def test_direct_retry_pin_requires_the_same_evidence_as_following_the_parent(box, case):
    root = box["state"]
    sha = save("- [ ] review")
    git("update-ref", "refs/remotes/origin/main", sha)
    parent, retry, other = "20261218-101112-7", "20261218-101113-8", "20261218-101114-9"
    pin = dict(repo=str(box["crate"]), branch=git("branch", "--show-current"), expected_sha=sha)
    job = dict(pin, job_id=retry)
    first = dict(pin, id=parent, head=sha, exit=1, flake=gate.FLAKE, rerun=retry)
    second = dict(pin, id=retry, head=sha, exit=0, rerun_of=parent)
    if case == "moved":
        first["head"] = "0" * 40
    elif case == "wrong_link":
        first["rerun"] = other
    elif case == "nested":
        first["rerun_of"] = other
    elif case == "self":
        second["rerun_of"] = retry
    elif case == "bad_id":
        second["rerun_of"] = []
    elif case == "failed":
        second["exit"] = 1
    if case != "missing":
        _write_result(box, first)
    if case != "queued":
        _write_result(box, second)
    if case in ("queue_parent", "queue_child", "queued", "normal"):
        queued = parent if case == "queue_parent" else retry
        entry = dict(pin, id=queued, rerun_of=other if case.startswith("queue_") else parent)
        queue = gate._queue(root)
        queue.mkdir(parents=True, exist_ok=True)
        (queue / (queued + ".json")).write_text(json.dumps(entry))

    complete = case in ("normal", "failed")
    for gid in (retry, parent):
        current = dict(job, job_id=gid)
        observed = resume._observe(root, current, set())
        action = resume._next(f"## Next act\nRESPAWN: land {gid} then verify", [observed], box["crate"])
        assert resume.settled(root, current) is complete
        if complete:
            assert action == "verify"
            assert observed["state"] == ("failed" if case == "failed" else "passed")
        else:
            assert action.startswith("Reconcile") and gid in action
            assert observed["state"] not in ("passed", "failed")
            if case == "queued":
                assert observed["state"] == "queued"


@pytest.mark.parametrize("linked", [False, True])
def test_checkpoint_does_not_retire_an_orphan_retry(box, linked):
    from test_continuity_matrix import pinned

    folder, env, sha = pinned(box, "- [ ] review")
    parent, retry = "20261218-101112-7", "20261218-101113-8"
    pin = dict(repo=str(box["crate"]), branch=git("branch", "--show-current"), expected_sha=sha)
    job = dict(pin, job_id=retry)
    prior = Path(env["AGENTIK_HANDOFF"])
    prior.write_text(json.dumps(dict(json.loads(prior.read_text()), pending_gate_jobs=[job])))
    before = prior.read_bytes()
    if linked:
        _write_result(box, dict(pin, id=parent, head=sha, exit=1, flake=gate.FLAKE, rerun=retry))
    _write_result(box, dict(pin, id=retry, head=sha, exit=0, rerun_of=parent))
    write(note("- [ ] review\n- [ ] verify"))
    rc, out, err = _run(box, *CHECK, env=env)
    assert rc == 0, (out, err)
    assert prior.read_bytes() == before
    current = json.loads((folder / "handoff-gen-2.json").read_text())
    assert current["pending_gate_jobs"] == ([] if linked else [job])


@pytest.mark.parametrize("case", ["no_flag", "unknown", "self", "no_retry", "passed_parent",
                                  "passed_withdrawal", "retry_again", "ordinary", "withdrawn", "linked"])
def test_only_gate_rerun_states_can_settle_a_checkpoint(tmp_path, case):
    gid, retry = "20261218-101112-7", "20261218-101113-8"
    pin = dict(repo=str(tmp_path), branch="topic", expected_sha="a" * 40)
    job = dict(pin, job_id=gid)
    result = dict(pin, id=gid, head=pin["expected_sha"], exit=1)
    attempt = dict(result, id=retry, rerun_of=gid, exit=0)
    if case != "ordinary":
        result.update(flake=gate.NOT_RERUN, rerun=retry)
    if case == "no_flag":
        del result["flake"]
    elif case == "unknown":
        result["flake"] = "unknown"
    elif case == "self":
        result["rerun"] = gid
    elif case == "no_retry":
        del result["rerun"]
    elif case == "passed_withdrawal":
        result["exit"] = 0
    elif case in ("linked", "passed_parent", "retry_again"):
        result["flake"] = gate.FLAKE
        if case == "passed_parent":
            result["exit"] = 0
        if case == "retry_again":
            attempt["rerun"] = gid
        _write_result({"state": tmp_path}, attempt)
    _write_result({"state": tmp_path}, result)
    assert resume.settled(tmp_path, job) is (case in ("ordinary", "withdrawn", "linked"))


@pytest.mark.parametrize("outcome", ["passed", "failed", "withdrawn"])
def test_inspect_gate_writer_retry_and_carry_only_unchecked_pin(box, outcome):
    from test_continuity_matrix import pinned

    folder, launch_env, sha = pinned(box, "- [ ] review")
    root, repo = box["state"], box["crate"]
    env = dict(box["env"], **launch_env)
    fx = gate.Fx(env=env, post=lambda *a, **kw: pytest.fail("unexpected notification"))
    first = gate.enqueue(root, repo, ["fixture"], env, [], 60, "", "session", 1800000000, rerun=True)
    parent, = resume.capture(root, env)
    first.update(head=sha, load={"start": [4]}, ceiling=4)
    assert gate.is_flake(first, 124, gate.entry_dir(root, first["id"]) / "log")
    gate._finish(root, fx, {}, first, 124, 1800000001, 1800000002, False, flake=True)
    retry, = gate.entries(root, strict=True)
    direct, = resume.capture(root, env)
    assert direct["job_id"] == retry["id"] != parent["job_id"]
    prior = Path(env["AGENTIK_HANDOFF"])
    prior.write_text(json.dumps(dict(json.loads(prior.read_text()), pending_gate_jobs=[parent, direct])))
    before = prior.read_bytes()
    pending = resume.inspect(env, repo)
    assert [j["state"] for j in pending["jobs"]] == ["queued", "queued"]
    assert "withdrawn" not in "\n".join(resume.lines(pending))
    assert not any(resume.settled(root, pin) for pin in (parent, direct))

    if outcome == "withdrawn":
        gate._not_rerun(root, fx, {}, retry)
    else:
        retry.update(head=sha)
        gate._finish(root, fx, {}, retry, int(outcome == "failed"), 1800000003, 1800000004, False)
    assert not gate.entries(root, strict=True)
    doc = resume.inspect(env, repo)
    original, attempt = doc["jobs"]
    summary = "\n".join(resume.lines(doc))
    if outcome == "withdrawn":
        assert original["state"] == "failed" and original["exit"] == 124
        assert attempt["state"] == "mismatch" and "exit" not in attempt
        assert attempt["withdrawn_from"] == parent["job_id"]
        assert f"retry withdrawn before checking a commit · original {parent['job_id']}" in summary
    else:
        assert original["state"] == attempt["state"] == outcome
        assert "withdrawn" not in summary
    write(note("- [ ] review\n- [ ] verify"))
    rc, out, err = _run(box, *CHECK, env=launch_env)
    assert rc == 0, (out, err)
    current = json.loads((folder / "handoff-gen-2.json").read_text())
    assert current["pending_gate_jobs"] == ([direct] if outcome == "withdrawn" else [])
    assert prior.read_bytes() == before


@pytest.mark.parametrize("case", ["unconfirmed", "different_head", "changed"])
def test_withdrawal_explanation_requires_stable_linked_results(box, monkeypatch, case):
    root, repo = box["state"], box["crate"]
    sha = save("- [ ] review")
    parent, retry = "20261218-101112-7", "20261218-101113-8"
    job = dict(job_id=retry, repo=str(repo), branch=git("branch", "--show-current"), expected_sha=sha)
    first = dict(id=parent, repo=str(repo), head=sha, exit=124, rerun=retry, flake=gate.NOT_RERUN)
    if case == "unconfirmed":
        first["flake"] = gate.FLAKE
    elif case == "different_head":
        first["head"] = "0" * 40
    _write_result(box, first)
    receipt = dict(id=retry, repo=str(repo), rerun_of=parent, flake=gate.NOT_RERUN, head=None,
                   cut=gate.CUT_CALLER, exit=gate.CALLER_EXIT, started=None)
    _write_result(box, receipt)
    if case == "changed":
        tracking = resume._tracking

        def change(*args):
            _write_result(box, dict(receipt, started=1))
            return tracking(*args)

        monkeypatch.setattr(resume, "_tracking", change)
    observed = resume._observe(root, job, set())
    assert observed["state"] == "mismatch" and "withdrawn_from" not in observed
    assert observed.get("changed", False) is (case == "changed")
    assert not resume.settled(root, job)


@pytest.mark.parametrize("case", ["absent", "withdrawn", "removing", "queued", "different_queue",
                                  "passed", "started", "wrong_parent", "wrong_candidate", "unreadable",
                                  "changed"])
def test_withdrawn_parent_must_agree_with_remaining_retry_evidence(box, monkeypatch, case):
    root, repo = box["state"], box["crate"]
    sha = save("- [ ] review")
    git("update-ref", "refs/remotes/origin/main", sha)
    gid, retry = "20261218-101112-7", "20261218-101113-8"
    job = dict(job_id=gid, repo=str(repo), branch=git("branch", "--show-current"), expected_sha=sha)
    _write_result(box, dict(id=gid, repo=str(repo), head=sha, exit=124, rerun=retry, flake=gate.NOT_RERUN))
    receipt = dict(id=retry, repo=str(repo), rerun_of=gid, flake=gate.NOT_RERUN, head=None,
                   cut=gate.CUT_CALLER, exit=gate.CALLER_EXIT, started=None)
    if case in ("queued", "removing", "different_queue"):
        entry = gate._queue(root) / f"{retry}.json"
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_text(json.dumps(dict(id=retry, repo=str(repo), rerun_of=gid,
                                         expected_sha="0" * 40 if case == "different_queue" else sha)))
    if case == "started":
        receipt["started"] = 1
    elif case == "wrong_parent":
        receipt["rerun_of"] = retry
    elif case == "wrong_candidate":
        receipt["expected_sha"] = "0" * 40
    elif case == "passed":
        receipt = dict(id=retry, repo=str(repo), head=sha, exit=0, rerun_of=gid)
    if case not in ("queued", "absent"):
        _write_result(box, receipt)
    if case == "unreadable":
        gate.result_path(root, retry).write_text("{")
    if case == "changed":
        tracking = resume._tracking

        def change(*args):
            _write_result(box, dict(receipt, started=1))
            return tracking(*args)

        monkeypatch.setattr(resume, "_tracking", change)
    observed = resume._observe(root, job, set())
    action = resume._next(f"## Next act\nRESPAWN: land {gid} then verify", [observed], repo)
    if case in ("absent", "withdrawn", "removing"):
        assert observed["state"] == "failed" and action == "verify"
        assert resume.settled(root, job)
    else:
        assert not resume.settled(root, job)
        assert observed["state"] == "mismatch" and "exit" not in observed
        assert observed.get("changed", False) is (case == "changed")
        assert action.startswith("Reconcile") and gid in action


@pytest.mark.parametrize("cut,code,valid", [
    (None, 0, True), (None, 124, True), (False, 0, True), (0, 0, False),
    (gate.CUT_WALL, 124, True), (gate.CUT_DIED, 125, True), (gate.CUT_LOCK, 126, True),
    (gate.CUT_CALLER, gate.CALLER_EXIT, True),
    (gate.CUT_WALL, 0, False), (gate.CUT_DIED, 0, False), (gate.CUT_LOCK, 0, False),
    (gate.CUT_CALLER, 0, False), (gate.CUT_WALL, gate.CALLER_EXIT, False),
    ("other", 125, False), ([], 0, False),
])
def test_interrupted_gate_result_must_match_its_exit(box, cut, code, valid):
    sha = save("- [ ] review")
    git("update-ref", "refs/remotes/origin/main", sha)
    repo = str(box["crate"])
    job = dict(job_id="20261218-101112-7", expected_sha=sha, repo=repo,
               branch=git("branch", "--show-current"))
    _write_result(box, dict(id=job["job_id"], repo=repo, head=sha, exit=code, cut=cut))
    observed = resume._observe(box["state"], job, set())
    action = resume._next(f"## Next act\nRESPAWN: land {sha} then verify release", [observed], repo)
    if valid:
        assert observed["state"] == ("failed" if code else "passed")
        assert action == "verify release"
    else:
        assert action.startswith("Reconcile") and sha in action
        assert observed["state"] == "mismatch" and "exit" not in observed
    assert resume.settled(box["state"], job) is valid


@pytest.mark.parametrize("withdrawn", [False, True])
def test_interruption_cannot_be_the_parent_of_a_load_retry(tmp_path, withdrawn):
    gid, retry = "20261218-101112-7", "20261218-101113-8"
    pin = dict(repo=str(tmp_path), branch="topic", expected_sha="a" * 40)
    result = dict(pin, id=gid, head=pin["expected_sha"], exit=124, cut=gate.CUT_WALL,
                  flake=gate.NOT_RERUN if withdrawn else gate.FLAKE, rerun=retry)
    _write_result({"state": tmp_path}, result)
    if not withdrawn:
        _write_result({"state": tmp_path}, dict(pin, id=retry, head=pin["expected_sha"], exit=0, rerun_of=gid))
        assert not resume.settled(tmp_path, dict(pin, job_id=retry))
    assert not resume.settled(tmp_path, dict(pin, job_id=gid))


@pytest.mark.parametrize("change", ["dropped", "cancelled", "during_read", "unchanged"])
def test_dropped_job_cannot_prove_a_check(box, monkeypatch, change):
    sha = save("- [ ] review")
    git("update-ref", "refs/remotes/origin/main", sha)
    repo = str(box["crate"])
    gid = "20261218-101112-7"
    job = dict(job_id=gid, expected_sha=sha, repo=repo, branch=git("branch", "--show-current"))
    result = dict(id=gid, repo=repo, head=sha, exit=0)
    if change == "cancelled":
        result.update(cut=gate.CUT_CALLER, exit=gate.CALLER_EXIT)
    if change in ("dropped", "cancelled"):
        result["dropped"] = True
    _write_result(box, result)
    if change == "during_read":
        tracking = resume._tracking

        def drop(*args):
            _write_result(box, dict(result, dropped=True))
            return tracking(*args)

        monkeypatch.setattr(resume, "_tracking", drop)
    observed = resume._observe(box["state"], job, set())
    assert observed["state"] == ("passed" if change == "unchanged" else "mismatch")
    assert observed.get("changed", False) is (change == "during_read")
    assert resume.settled(box["state"], job) is (change == "unchanged")


@pytest.mark.parametrize("linked", [False, True])
def test_landing_job_repository_must_match_unqualified_target(box, linked):
    base = save("- [ ] verify")
    git("update-ref", "refs/remotes/origin/main", base)
    other = str(box["tmp"] / "other")
    if linked:
        git("worktree", "add", "-q", "-b", "candidate", other)
    else:
        git("branch", "candidate", save("- [ ] verify local work"))
        git("init", "-q", "-b", "candidate", other)
    git("-C", other, "commit", "--allow-empty", "-qm", "job")
    sha = git("-C", other, "rev-parse", "HEAD")
    git("-C", other, "update-ref", "refs/remotes/origin/main", sha)
    gid = "20261218-101112-7"
    _write_result(box, dict(id=gid, repo=other, branch="candidate", head=sha, exit=0))

    def inspect(target):
        write(f"## Next act\nRESPAWN: land {target} then verify release\n")
        doc = resume.inspect(box["env"], box["crate"], requested=[gid])
        job, = doc["jobs"]
        assert job["state"] == "passed" and job["on_origin_main"] is True
        return doc["next_act"]

    assert inspect(gid) == "verify release"
    assert inspect(f"candidate {sha[:9]}") == "verify release"
    assert inspect(f"candidate {sha}") == "verify release"
    for target in ("candidate", sha, sha[:10]):
        if linked:
            assert inspect(target) == "verify release"
        else:
            assert inspect(target).startswith("Reconcile")


def test_landing_job_repository_is_rechecked_before_skipping(box, monkeypatch):
    sha = save("- [ ] verify")
    git("update-ref", "refs/remotes/origin/main", sha)
    other = str(box["tmp"] / "other")
    git("worktree", "add", "-q", "-b", "candidate", other)
    gid = "20261218-101112-7"
    _write_result(box, dict(id=gid, repo=other, branch="candidate", head=sha, exit=0))
    write("## Next act\nRESPAWN: land candidate then verify release\n")
    verify = resume._recheck_evidence
    key = gate.repo_key

    def change(*args):
        monkeypatch.setattr(gate, "repo_key", lambda path: "other" if path == other else key(path))
        verify(*args)

    monkeypatch.setattr(resume, "_recheck_evidence", change)
    with pytest.raises(ValueError, match="repository changed"):
        resume.inspect(box["env"], box["crate"], requested=[gid])


@pytest.mark.parametrize("requested,pair", [(True, False), (True, True), (False, True), (False, False)])
@pytest.mark.parametrize("when", ["before", "during"])
def test_short_commit_must_still_resolve_to_the_candidate(box, monkeypatch, requested, pair, when):
    sha = save("- [ ] original")
    short = sha[:10]
    git("branch", "candidate", sha)
    git("update-ref", "refs/remotes/origin/main", sha)
    later = save("- [ ] original\n- [ ] later")
    gid = "20261218-101112-7"
    repo = str(box["crate"])
    _write_result(box, dict(id=gid, repo=repo, branch="candidate", head=sha, exit=0))

    def inspect(commit):
        target = ("candidate " if pair else "") + commit
        write(f"## Next act\nRESPAWN: land {target} then verify release\n")
        return resume.inspect(box["env"], repo, requested=[gid] if requested else [])["next_act"]

    assert inspect(short) == "verify release"
    if when == "before":
        git("branch", short, later)
        assert inspect(short).startswith("Reconcile")
    else:
        verify = resume._recheck_evidence

        def change(*args):
            git("branch", short, later)
            return verify(*args)

        with monkeypatch.context() as patch:
            patch.setattr(resume, "_recheck_evidence", change)
            with pytest.raises(ValueError, match="changed during inspection"):
                inspect(short)
    assert git("rev-parse", "--verify", short + "^{commit}") == later
    assert inspect(sha) == "verify release"


@pytest.mark.parametrize("branch", ["candidate", "heads/candidate", "refs/heads/candidate"])
def test_gate_records_branch_name_even_with_a_matching_tag(box, branch):
    sha = save("- [ ] verify")
    git("checkout", "-q", "-b", branch)
    git("tag", branch, sha)
    repo = str(box["crate"])
    sid = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    env = {gate.CHAIN_VAR: "test", "CLAUDE_CODE_SESSION_ID": sid}
    job = gate.enqueue(box["state"], repo, ["fixture"], env, [], 60, "", sid, 1800000000)
    assert (job["branch"], job["expected_sha"]) == (branch, sha)
    assert resume._checkout_head(repo) == [sha, branch]
    git("checkout", "-q", "--detach", sha)
    assert gate._branch(repo) is None
    assert resume._checkout_head(repo) == [sha]


@pytest.mark.parametrize("shadow", ["heads/candidate", "refs/heads/candidate"])
def test_similar_ref_cannot_settle_another_branch(box, shadow):
    sha = save("- [ ] verify")
    git("update-ref", "refs/remotes/origin/main", sha)
    later = save("- [ ] verify later work")
    git("branch", "heads/candidate", later)
    if shadow.startswith("refs/"):
        git("branch", shadow, later)
    git("checkout", "-q", "-b", "candidate", sha)
    git("tag", "candidate", later)
    assert git("symbolic-ref", "HEAD") == "refs/heads/candidate"
    assert git("rev-parse", "refs/heads/" + shadow) == later

    def inspect(branch, requested):
        gid = "20261218-101112-7"
        repo = str(box["crate"])
        _write_result(box, dict(id=gid, repo=repo, branch=branch, head=sha, exit=0))
        write(f"## Next act\nRESPAWN: land {branch} then verify release\n")
        return resume.inspect(box["env"], repo, requested=[gid] if requested else [])

    for branch, moved in (("candidate", False), (shadow, True)):
        doc = inspect(branch, True)
        assert doc["jobs"][0]["moved"] is moved
        assert doc["next_act"] == inspect(branch, False)["next_act"]
        if moved:
            assert doc["next_act"].startswith("Reconcile")
        else:
            assert doc["next_act"] == "verify release"


def test_checkout_without_a_resolved_head_name_cannot_match_a_job(tmp_path, monkeypatch):
    # Git may print just the object ID when the symbolic name is ambiguous.
    monkeypatch.setattr(resume.subprocess, "check_output", lambda *a, **kw: "a" * 40 + "\n")
    assert resume._checkout_head(tmp_path) == []


@pytest.mark.parametrize("rewrite", ["replacement", "graft"])
@pytest.mark.parametrize("landed", [False, True])
@pytest.mark.parametrize("requested", [False, True])
def test_local_ancestry_uses_recorded_parents(box, rewrite, landed, requested):
    base = save("- [ ] original")
    pending = save("- [ ] original\n- [ ] pending")
    git("branch", "candidate", pending)
    parent, other = (pending, base) if landed else (base, pending)
    tip = git("commit-tree", "HEAD^{tree}", "-p", parent, "-m", "tracking tip")
    git("update-ref", "refs/remotes/origin/main", tip)
    if rewrite == "replacement":
        alternate = git("commit-tree", "HEAD^{tree}", "-p", other, "-m", "alternate view")
        git("replace", tip, alternate)
    else:
        path = Path(git("rev-parse", "--git-path", "info/grafts"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{tip} {other}\n")

    gid = "20261218-101112-7"
    repo = str(box["crate"])
    _write_result(box, dict(id=gid, repo=repo, branch="candidate", head=pending, exit=0))
    write(f"## Next act\nRESPAWN: land candidate {pending} then verify release\n")
    doc = resume.inspect(box["env"], repo, requested=[gid] if requested else [])
    check, = doc["comparisons"]
    assert check["ref_sha"] == tip and check["target_sha"] == pending
    assert check["ancestor"] is landed
    assert (doc["next_act"] == "verify release") is landed
    assert check["remote_freshness"] == "unknown" and git("remote") == ""
