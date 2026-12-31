"""Exercise local gate routing through the real queue and inbox in temporary state."""
import json
import os
import subprocess
from contextlib import ExitStack
from pathlib import Path

import pytest

from _assignment_child import exit_child, reserved, stub
from claude_session import assignment, gate, resolver
from test_assignment import brief as brief


def setup_repo(repo):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()

    git("init", "-q", "-b", "topic")
    git("-c", "user.name=test", "-c", "user.email=test", "commit", "-qm", "base", "--allow-empty")
    return git("rev-parse", "HEAD")


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_child_routes_jobs_from_its_own_environment(brief, host):
    repo, source = brief
    head = setup_repo(repo)
    root = resolver.state_dir(os.environ)
    parent = dict(PATH=os.environ["PATH"], HOME=str(repo.parent),
                  XDG_STATE_HOME=os.environ["XDG_STATE_HOME"],
                  PYTHONPATH=str(Path(assignment.__file__).resolve().parents[1]),
                  AGENTIK_HOST="codex", AGENTIK_CHAIN="parked", AGENTIK_CHAIN_GEN="99",
                  AGENTIK_CODEX_CHAIN="prior", CLAUDE_SESSION_CHAIN="other",
                  CODEX_THREAD_ID="prior", CLAUDE_CODE_SESSION_ID="old",
                  AGENTIK_HANDOFF="old", AGENTIK_CODEX_WORK="parked prompt",
                  CLAUDE_SESSION_GATE_JOB="unrelated")
    with assignment.bind(repo, parent, host, source) as binding:
        first = binding.claim
        for generation in (1, 2):
            claim = binding.claim
            env = binding.job_environment(claim, parent)
            assert parent["AGENTIK_CHAIN"] == "parked"
            assert env["AGENTIK_HOST"] == host
            assert env["AGENTIK_CHAIN_GEN"] == str(generation)
            assert not env.keys() & {"AGENTIK_HANDOFF", "AGENTIK_CODEX_WORK", gate.JOB_MARK,
                                     "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID"}
            assert "private goal" not in str(env) and claim.nonce not in str(env)
            with ExitStack() as stack:
                proc, pipe = binding.reserve(claim, lambda writer: stack.enter_context(
                    stub(writer, "enqueue", env=env, state=root)))
                binding.acknowledge(claim, proc, pipe)
                binding.checkpoint(claim, progress="only this task")
                exit_child(proc)
            successor = binding.rotate(claim)
            jobs = gate.entries(root, strict=True)
            assert len(jobs) == generation
            assert all(j["chain"] == binding.job_address and j["expected_sha"] == head
                       for j in jobs)
            assert {j["job_id"] for j in binding.job_evidence(successor)} == {j["id"] for j in jobs}
            with pytest.raises(assignment.Refused):
                binding.job_environment(first, parent)
        binding.stop()


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_private_route_requires_same_state_and_no_foreign_session(brief, host):
    repo, source = brief
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, host, source) as binding:
        first = binding.claim
        with pytest.raises(assignment.Refused):
            binding.job_environment(first, dict(os.environ, XDG_STATE_HOME=str(repo.parent)))
        for key in ("CLAUDE_SESSION_HELPER", "CLAUDE_SESSION_DEPTH", "RELAY_ROW"):
            with pytest.raises(assignment.Refused):
                binding.job_environment(first, {**os.environ, key: "1"})
        gate.write_sitting(root, binding.job_address, "other-session", 1800000000)
        with pytest.raises(assignment.Refused):
            binding.job_environment(first, os.environ)
        binding.stop()


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("when", ["before", "after"])
def test_private_result_delivered_across_checkpoint(brief, host, when):
    repo, source = brief
    head = setup_repo(repo)
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, host, source) as binding:
        first = binding.claim
        with reserved(binding, first) as (proc, pipe):
            binding.acknowledge(first, proc, pipe)
            # No inherited launch variables, real jobs or runner.
            env = {"AGENTIK_HOST": host, "AGENTIK_CHAIN": "private-" + first.assignment}
            job = gate.enqueue(root, repo, ["fixture"], env, [], 60, "", None, 1800000000)
            assert job["chain"] == binding.job_address
            assert job["expected_sha"] == head
            if when == "after":
                binding.checkpoint(first, progress="verify")
            fx = gate.Fx(env={"HOME": str(repo.parent)}, post=lambda *a: pytest.fail("notification"))
            gate._finish(root, fx, {}, dict(job, head=head), 0, 1800000001, 1800000002, False)
            assert not gate.entries(root)
            assert gate.chain_count(root, binding.job_address) == 1
            notice = gate.chain_inbox(root, job["chain"]) / (job["id"] + ".json")
            original = notice.read_bytes()
            if when == "before":
                binding.checkpoint(first, progress="verify")
            exit_child(proc)
        successor = binding.rotate(first)
        assert binding.job_evidence(successor) == [
            dict(job_id=job["id"], branch="topic", expected_sha=head, state="finished", exit=0)]
        assert gate.chain_count(root, binding.job_address) == 1
        assert notice.read_bytes() == original
        binding.stop()


@pytest.mark.parametrize("change", ["chain", "id", "repo", "exit", "head", "kind", "missing"])
@pytest.mark.parametrize("explicit", [True, False])
def test_unverified_delivery_cannot_pin_a_result(brief, change, explicit):
    repo, source = brief
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, "codex", source) as binding:
        claim = binding.claim
        with reserved(binding, claim) as (proc, pipe):
            binding.acknowledge(claim, proc, pipe)
            job = dict(id="20261218-101112-7", repo=str(repo), chain=binding.job_address,
                       head="a" * 40, expected_sha="a" * 40, branch="topic", exit=0)
            notice = gate.inbox_write(root, None, job)
            if change != "missing":
                result = gate.result_path(root, job["id"])
                result.parent.mkdir(parents=True, exist_ok=True)
                result.write_text(json.dumps(job))
                changed = json.loads(notice.read_text())
                changed[change] = False if change == "exit" else "other"
                notice.write_text(json.dumps(changed))
            with pytest.raises(assignment.Refused, match="delivered"):
                binding.checkpoint(claim, progress="verify", jobs=[job["id"]] if explicit else [])
            assert binding.job_evidence(claim) == []
            assert notice.exists()
            exit_child(proc)


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("event", ["UserPromptSubmit", "PostToolUse"])
@pytest.mark.parametrize("old", [False, True])
def test_private_hook_preserves_fast_job_for_checkpoint(brief, host, event, old):
    from claude_session import hooks

    repo, source = brief
    root = resolver.state_dir(os.environ)
    sid = "fixture-session"
    with assignment.bind(repo, os.environ, host, source) as binding:
        first = binding.claim
        child = binding.job_environment(first, os.environ)
        with reserved(binding, first) as (proc, pipe):
            binding.acknowledge(first, proc, pipe)
            job = dict(id="20261218-101112-7", repo=str(repo), chain=binding.job_address,
                       head="a" * 40, expected_sha="a" * 40, branch="topic", exit=0,
                       ended=1 if old else None)
            result = gate.result_path(root, job["id"])
            result.parent.mkdir(parents=True, exist_ok=True)
            result.write_text(json.dumps(job))
            notice = gate.inbox_write(root, None, job)
            original = notice.read_bytes()
            own = gate.inbox_write(root, sid, dict(id="20261218-101113-8", exit=0, repo=str(repo)))
            lines = hooks._gate_lines({"session_id": sid}, child, event, {}, event == "UserPromptSubmit")
            binding.checkpoint(first, progress="verify")
            exit_child(proc)
        successor = binding.rotate(first)
        assert binding.job_evidence(successor) == [
            dict(job_id=job["id"], branch="topic", expected_sha=job["head"], state="finished", exit=0)]
        assert notice.read_bytes() == original
        assert not own.exists()
        assert len(lines) == 1 and "20261218-101113-8" in lines[0]
        binding.stop()


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("change", [
    "session", "conflict", "other", "subdirectory", "root", "unborn", "rotated", "stopped", "unconfirmed",
])
def test_private_job_cannot_escape_the_active_binding(brief, host, change):
    repo, source = brief
    if change == "unborn":
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
    else:
        setup_repo(repo)
    root = resolver.state_dir(os.environ)
    target = repo
    with assignment.bind(repo, os.environ, host, source) as binding:
        first = binding.claim
        child = binding.job_environment(first, os.environ)

        def refused():
            with pytest.raises(gate.GateError, match="private assignment"):
                gate.enqueue(root, target, ["fixture"], child, [], 60, "", "session",
                             1800000000, named=change == "session")
            assert gate.entries(root, strict=True) == []

        with reserved(binding, first) as (proc, pipe):
            if change == "unconfirmed":
                refused()
            binding.acknowledge(first, proc, pipe)
            if change == "conflict":
                gate.write_sitting(root, binding.job_address, "second", 1800000000)
            elif change == "other":
                target = repo.parent / "other"
                target.mkdir()
                setup_repo(target)
            elif change == "subdirectory":
                target = repo / "subdirectory"
                target.mkdir()
            elif change == "root":
                root = repo.parent / "other-state"
            if change not in ("rotated", "stopped", "unconfirmed"):
                refused()
            if change == "rotated":
                binding.checkpoint(first, progress="continue")
            exit_child(proc)
        if change == "rotated":
            second = binding.rotate(first)
            with reserved(binding, second) as (proc, pipe):
                binding.acknowledge(second, proc, pipe)
                refused()
                exit_child(proc)
        binding.stop()
    if change == "stopped":
        refused()


@pytest.mark.parametrize("change", ["stop", "conflict"])
def test_private_route_is_rechecked_under_the_queue_lock(brief, change):
    repo, source = brief
    setup_repo(repo)
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, "codex", source) as binding:
        claim = binding.claim
        child = binding.job_environment(claim, os.environ)
        with reserved(binding, claim) as (proc, pipe):
            binding.acknowledge(claim, proc, pipe)

            def while_locked():
                if change == "stop":
                    assert binding.stop() is proc
                else:
                    gate.write_sitting(root, binding.job_address, "second", 1800000000)

            with pytest.raises(gate.GateError, match="private assignment"):
                gate.enqueue(root, repo, ["fixture"], child, [], 60, "", "session",
                             1800000000, unless=while_locked)
            assert not (gate.gate_dir(root) / "counter").exists()
            assert not gate.entries(root, strict=True)
            exit_child(proc)
        binding.stop()


@pytest.mark.parametrize("transition", ["rotate", "finish"])
def test_old_generation_cannot_queue_during_final_capture(brief, monkeypatch, transition):
    repo, source = brief
    setup_repo(repo)
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, "codex", source) as binding:
        claim = binding.claim
        child = binding.job_environment(claim, os.environ)
        with reserved(binding, claim) as (proc, pipe):
            binding.acknowledge(claim, proc, pipe)
            if transition == "rotate":
                binding.checkpoint(claim, progress="verify")
            exit_child(proc)
        capture = binding._capture

        def late_job():
            jobs = capture()
            with pytest.raises(gate.GateError, match="private assignment"):
                gate.enqueue(root, repo, ["fixture"], child, [], 60, "", "session", 1800000000)
            return jobs

        with monkeypatch.context() as patch:
            patch.setattr(binding, "_capture", late_job)
            getattr(binding, transition)(claim)
        assert not (gate.gate_dir(root) / "counter").exists()
        assert gate.entries(root, strict=True) == []
        binding.stop()


@pytest.mark.parametrize("transition", ["rotate", "finish", "stop"])
def test_final_capture_waits_for_admitted_job_publication(brief, monkeypatch, transition):
    repo, source = brief
    head = setup_repo(repo)
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, "claude", source) as binding:
        claim = binding.claim
        child = binding.job_environment(claim, os.environ)
        with reserved(binding, claim) as (proc, pipe):
            binding.acknowledge(claim, proc, pipe)
            if transition == "rotate":
                binding.checkpoint(claim, progress="verify")
            write = gate._write_private

            def finalize():
                if transition == "stop":
                    binding.stop()
                else:
                    getattr(binding, transition)(claim)

            def after_admission(path, text):
                if path.parent == gate._queue(root):
                    exit_child(proc)
                    with pytest.raises(assignment.Refused, match="job"):
                        finalize()
                write(path, text)

            with monkeypatch.context() as patch:
                patch.setattr(gate, "_write_private", after_admission)
                job = gate.enqueue(root, repo, ["fixture"], child, [], 60, "", "session", 1800000000)
        finalize()
        record = json.loads((root / "assignments" / claim.assignment / "binding.json").read_bytes())
        assert record["jobs"] == [dict(job_id=job["id"], branch="topic", expected_sha=head)]
        assert record["status"] == {"rotate": "bound", "finish": "complete", "stop": "stopped"}[transition]
        binding.stop()


def test_failed_queue_write_releases_private_admission(brief, monkeypatch):
    repo, source = brief
    setup_repo(repo)
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, "codex", source) as binding:
        claim = binding.claim
        child = binding.job_environment(claim, os.environ)
        with reserved(binding, claim) as (proc, pipe):
            binding.acknowledge(claim, proc, pipe)
            write = gate._write_private

            def fail_job(path, text):
                if path.parent == gate._queue(root):
                    raise OSError("write failed")
                write(path, text)

            with monkeypatch.context() as patch:
                patch.setattr(gate, "_write_private", fail_job)
                with pytest.raises(OSError, match="write failed"):
                    gate.enqueue(root, repo, ["fixture"], child, [], 60, "", "session", 1800000000)
            exit_child(proc)
        binding.finish(claim)
        assert not gate.entries(root, strict=True)


@pytest.mark.parametrize("phase", ["acknowledged", "checkpoint", "successor"])
@pytest.mark.parametrize("change", ["brief", "revision", "progress", "generation", "missing"])
def test_private_queue_requires_current_inputs(brief, phase, change):
    repo, source = brief
    setup_repo(repo)
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, "codex", source) as binding:
        claim = binding.claim
        if phase == "successor":
            with reserved(binding, claim) as (proc, pipe):
                binding.acknowledge(claim, proc, pipe)
                binding.checkpoint(claim, progress="verify")
                exit_child(proc)
            claim = binding.rotate(claim)
        child = binding.job_environment(claim, os.environ)
        folder = root / "assignments" / claim.assignment
        path = folder / "binding.json"
        with reserved(binding, claim) as (proc, pipe):
            binding.acknowledge(claim, proc, pipe)
            if phase == "checkpoint":
                binding.checkpoint(claim, progress="verify")

            def change_inputs():
                record = json.loads(path.read_bytes())
                if change == "brief":
                    (folder / "brief").write_text("different goal")
                elif change == "progress" and phase != "acknowledged":
                    (folder / "progress-1").write_text("different progress")
                else:
                    if change == "revision":
                        record["revision"] = "0" * 64
                    elif change == "missing":
                        del record["progress"]
                    elif change == "generation":
                        record["progress"] = dict(record["progress"] or {}, generation=True)
                    else:
                        record["progress"] = []
                    path.write_text(json.dumps(record))

            with pytest.raises(gate.GateError, match="private assignment"):
                gate.enqueue(root, repo, ["fixture"], child, [], 60, "", "session",
                             1800000000, unless=change_inputs)
            assert not (gate.gate_dir(root) / "counter").exists()
            assert not gate.entries(root, strict=True)
            assert binding.stop() is proc
            exit_child(proc)
        with pytest.raises(assignment.Refused):
            binding.stop()


def test_queue_rechecks_binding_after_reading_brief(brief, monkeypatch):
    repo, source = brief
    setup_repo(repo)
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, "claude", source) as binding:
        claim = binding.claim
        child = binding.job_environment(claim, os.environ)
        path = root / "assignments" / claim.assignment / "binding.json"
        with reserved(binding, claim) as (proc, pipe):
            binding.acknowledge(claim, proc, pipe)
            read = assignment._read

            def changed_record(fd, name, *args):
                data = read(fd, name, *args)
                if name == "brief":
                    path.write_text("{}")
                return data

            with monkeypatch.context() as patch:
                with pytest.raises(gate.GateError, match="private assignment"):
                    gate.enqueue(root, repo, ["fixture"], child, [], 60, "", "session", 1800000000,
                                 unless=lambda: patch.setattr(assignment, "_read", changed_record))
            assert path.read_text() == "{}"
            assert not (gate.gate_dir(root) / "counter").exists()
            assert not gate.entries(root, strict=True)
            exit_child(proc)


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("checkpoint", [False, True])
def test_private_admission_ends_with_the_supervisor(brief, host, checkpoint):
    repo, source = brief
    setup_repo(repo)
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, host, source) as binding:
        claim = binding.claim
        child = binding.job_environment(claim, os.environ)
        with reserved(binding, claim) as (proc, pipe):
            binding.acknowledge(claim, proc, pipe)
            if checkpoint:
                binding.checkpoint(claim, progress="verify")
            assert assignment.accepts_job(root, repo, child, binding.job_address)
            exit_child(proc)
        # Leave the durable marker for reconciliation without a final transition.
    marker, = (root / "assignments").glob("active-*")
    assert marker.read_text() == claim.assignment
    with pytest.raises(gate.GateError, match="private assignment"):
        gate.enqueue(root, repo, ["fixture"], child, [], 60, "", "session", 1800000000)
    assert not (gate.gate_dir(root) / "counter").exists()
    assert not gate.entries(root, strict=True)
    assert marker.read_text() == claim.assignment


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("transition", ["finish", "stop", "rotate", "automatic"])
def test_load_timeout_cannot_queue_a_retry_outside_the_assignment(brief, host, transition):
    repo, source = brief
    head = setup_repo(repo)
    root = resolver.state_dir(os.environ)

    def submit(env):
        return gate.enqueue(root, repo, ["fixture"], env, [], 60, "", "session",
                            1800000000, rerun=True)

    if transition == "automatic":
        job = submit({"AGENTIK_HOST": host, "AGENTIK_CHAIN": "regular"})
    else:
        parent = dict(PATH=os.environ["PATH"], HOME=str(repo.parent),
                      XDG_STATE_HOME=os.environ["XDG_STATE_HOME"])
        with assignment.bind(repo, parent, host, source) as binding:
            claim = binding.claim
            env = binding.job_environment(claim, parent)
            with reserved(binding, claim) as (proc, pipe):
                binding.acknowledge(claim, proc, pipe)
                job = submit(env)
                if transition == "rotate":
                    binding.checkpoint(claim, progress="verify")
                exit_child(proc)
            if transition == "stop":
                binding.stop()
            elif transition == "finish":
                binding.finish(claim)
            else:
                successor = binding.rotate(claim)
                assert [j["job_id"] for j in binding.job_evidence(successor)] == [job["id"]]

    # The gate finishes an admitted job after the submitting generation exited.
    original, = gate.entries(root, strict=True)
    original.update(head=head, load={"start": [4]}, ceiling=4)
    flake = gate.is_flake(original, 124, gate.entry_dir(root, job["id"]) / "log")
    fx = gate.Fx(env={"HOME": str(repo.parent)}, post=lambda *a: pytest.fail("notification"))
    result = gate._finish(root, fx, {}, original, 124, 1800000001, 1800000002, False, flake=flake)
    queued = gate.entries(root, strict=True)
    if transition == "automatic":
        retry, = queued
        assert retry["rerun_of"] == job["id"] and result["rerun"] == retry["id"]
    else:
        assert len(queued) == 0 and "rerun" not in result
        assert result["exit"] == 124
        notice = gate.chain_inbox(root, job["chain"]) / (job["id"] + ".json")
        assert json.loads(notice.read_text())["exit"] == 124


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("change", ["status", "generation", "progress", "finish"])
def test_ambiguous_binding_cannot_publish_a_private_job(brief, host, change):
    repo, source = brief
    setup_repo(repo)
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, host, source) as binding:
        claim = binding.claim
        child = binding.job_environment(claim, os.environ)
        path = root / "assignments" / claim.assignment / "binding.json"
        with reserved(binding, claim) as (proc, pipe):
            binding.acknowledge(claim, proc, pipe)
            binding.checkpoint(claim, progress="verify")
            before = path.read_text()

            def change_binding():
                if change == "status":
                    text = '{"status":"stopped",' + before[1:]
                elif change == "generation":
                    text = '{"generation":2,' + before[1:]
                elif change == "progress":
                    text = before.replace('"progress": {', '"progress": {"generation":2,')
                else:
                    text = before.replace('"on_finish": "pause"', '"on_finish": "continue"')
                assert text != before
                path.write_text(text)

            with pytest.raises(gate.GateError, match="private assignment"):
                gate.enqueue(root, repo, ["fixture"], child, [], 60, "", "session",
                             1800000000, unless=change_binding)
            assert not (gate.gate_dir(root) / "counter").exists()
            assert not gate.entries(root, strict=True)
            exit_child(proc)


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("fault", [
    "acknowledged", "progress", "checkpoint", "checkpoint-saved", "stopping", "complete", "bound",
])
def test_failed_publication_revokes_private_jobs_before_reaping(brief, host, fault, monkeypatch):
    repo, source = brief
    setup_repo(repo)
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, host, source) as binding:
        claim = binding.claim
        child = binding.job_environment(claim, os.environ)
        marker, = (root / "assignments").glob("active-*")
        publish = assignment._publish

        def interrupted(directory, name, data):
            label = "progress" if name.startswith("progress-") else json.loads(data)["status"]
            if label != fault.split("-")[0]:
                return publish(directory, name, data)
            if fault in ("acknowledged", "checkpoint-saved"):
                publish(directory, name, data)
            raise OSError("interrupted publication")

        with reserved(binding, claim) as (proc, pipe):
            if fault != "acknowledged":
                binding.acknowledge(claim, proc, pipe)
                assert assignment.accepts_job(root, repo, child, binding.job_address)
            if fault == "bound":
                binding.checkpoint(claim, progress="verify")
            if fault in ("complete", "bound"):
                exit_child(proc)
            with monkeypatch.context() as patch:
                patch.setattr(assignment, "_publish", interrupted)
                if fault == "stopping":
                    assert binding.stop() is proc
                else:
                    with pytest.raises(OSError, match="interrupted publication"):
                        if fault == "acknowledged":
                            binding.acknowledge(claim, proc, pipe)
                        elif fault == "bound":
                            binding.rotate(claim)
                        elif fault == "complete":
                            binding.finish(claim)
                        else:
                            binding.checkpoint(claim, progress="verify")
            with pytest.raises(assignment.Refused):
                binding.context(claim)
            with pytest.raises(gate.GateError, match="private assignment"):
                gate.enqueue(root, repo, ["fixture"], child, [], 60, "", "session", 1800000000)
            assert not (gate.gate_dir(root) / "counter").exists()
            assert not gate.entries(root, strict=True)
            if proc.poll() is None:
                assert binding.stop() is proc
                exit_child(proc)
    assert marker.read_text() == claim.assignment


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_restore_after_failed_stop_cannot_reopen_admission(brief, host):
    repo, source = brief
    setup_repo(repo)
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, host, source) as binding:
        claim = binding.claim
        child = binding.job_environment(claim, os.environ)
        path = root / "assignments" / claim.assignment / "brief"
        original = path.read_bytes()
        with reserved(binding, claim) as (proc, pipe):
            binding.acknowledge(claim, proc, pipe)

            def stop_during_submission():
                path.write_bytes(b"changed")
                assert binding.stop() is proc
                path.write_bytes(original)

            with pytest.raises(gate.GateError, match="private assignment"):
                gate.enqueue(root, repo, ["fixture"], child, [], 60, "", "session",
                             1800000000, unless=stop_during_submission)
            with pytest.raises(assignment.Refused):
                binding.context(claim)
            assert not (gate.gate_dir(root) / "counter").exists()
            assert not gate.entries(root, strict=True)
            exit_child(proc)
