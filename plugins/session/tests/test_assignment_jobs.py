"""Only synthetic gate records in a temporary state directory."""
import json
import os

import pytest

from _assignment_child import exit_child, reserved
from claude_session import assignment, gate, resolver
from test_assignment import brief as brief, private_root

GID = "20261218-101112-7"
SECOND = "20261218-101113-8"
SHA = "a" * 40


def entry(repo, binding, **changes):
    job = dict(id=GID, chain=binding.job_address, repo=str(repo), branch="topic",
               expected_sha=SHA, command=["private input"])
    job.update(changes)
    return job


def write(job, done=False):
    root = resolver.state_dir(os.environ)
    gid = job["id"]
    path = gate.result_path(root, gid) if done else gate._queue(root) / (gid + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(job))
    return path


def record(claim):
    raw = (private_root() / claim.assignment / "binding.json").read_text()
    assert "private input" not in raw and "private goal" not in raw
    return json.loads(raw)


@pytest.mark.parametrize("host", ["codex", "claude"])
def test_private_jobs_are_pinned_before_handoff_and_again_on_exit(brief, host):
    repo, source = brief
    with assignment.bind(repo, os.environ, host, source) as binding:
        claim = binding.claim
        assert gate.chain_address(binding.job_address)
        assert binding.job_address.startswith("codex:") == (host == "codex")
        with reserved(binding, claim) as (proc, pipe):
            binding.acknowledge(claim, proc, pipe)
            job = entry(repo, binding)
            path = write(job)
            write(entry(repo, binding, id="20261218-101114-9", chain="other"))
            binding.checkpoint(claim, progress="verify")
            assert record(claim)["jobs"] == [{"job_id": GID, "branch": "topic", "expected_sha": SHA}]
            write(entry(repo, binding, id=SECOND))
            exit_child(proc)
        new = binding.rotate(claim)
        assert [j["job_id"] for j in record(new)["jobs"]] == [GID, SECOND]
        path.unlink()
        assert binding.job_evidence(new)[0]["state"] == "unavailable"
        result = dict(job, exit=0, head=SHA)
        write(result, True)
        assert binding.job_evidence(new)[0]["state"] == "finished"
        for changes in (dict(head="b" * 40), dict(expected_sha="c" * 40), dict(branch="other"),
                        dict(chain="other"), dict(repo=str(repo.parent)), dict(exit=False),
                        dict(exit=-1), dict(exit=256)):
            write(dict(result, **changes), True)
            stale = binding.job_evidence(new)[0]
            assert stale["state"] == "mismatch" and "exit" not in stale
        assert record(new)["jobs"][0]["expected_sha"] == SHA
        assert not list(repo.iterdir())


@pytest.mark.parametrize("change", ["branch", "expected_sha", "repo", "chain", "missing"])
def test_requested_foreign_or_unpinned_job_refused(brief, change):
    repo, source = brief
    with assignment.bind(repo, os.environ, "claude", source) as binding:
        first = binding.claim
        with reserved(binding, first) as (proc, pipe):
            binding.acknowledge(first, proc, pipe)
            if change != "missing":
                job = entry(repo, binding)
                job[change] = None
                write(job)
            with pytest.raises(assignment.Refused):
                binding.checkpoint(first, progress="verify", jobs=[GID])
            assert record(first)["status"] == "acknowledged"
            exit_child(proc)


def test_late_oversize_job_disarms_without_replacing_checkpoint(brief):
    repo, source = brief
    with assignment.bind(repo, os.environ, "codex", source) as binding:
        claim = binding.claim
        with reserved(binding, claim) as (proc, pipe):
            binding.acknowledge(claim, proc, pipe)
            binding.checkpoint(claim, progress="verify")
            write(entry(repo, binding, branch="x" * assignment.LIMIT))
            exit_child(proc)
        with pytest.raises(assignment.Refused):
            binding.rotate(claim)
        with pytest.raises(assignment.Refused):
            binding.context(claim)
        assert record(claim)["status"] == "checkpoint"


@pytest.mark.parametrize("transition", ["checkpoint", "rotate", "finish", "stop"])
def test_changed_record_while_reading_jobs_cannot_be_overwritten(brief, monkeypatch, transition):
    repo, source = brief
    with assignment.bind(repo, os.environ, "codex", source) as binding:
        claim = binding.claim
        path = private_root() / claim.assignment / "binding.json"
        with reserved(binding, claim) as (proc, pipe):
            binding.acknowledge(claim, proc, pipe)
            if transition == "rotate":
                binding.checkpoint(claim, progress="verify")
            if transition != "checkpoint":
                exit_child(proc)
            original = gate.entries

            def replace(*args, **kwargs):
                rows = original(*args, **kwargs)
                path.write_text("changed")
                return rows

            monkeypatch.setattr(gate, "entries", replace)
            with pytest.raises(assignment.Refused):
                if transition == "checkpoint":
                    binding.checkpoint(claim, progress="verify")
                elif transition == "stop":
                    binding.stop()
                elif transition == "rotate":
                    binding.rotate(claim)
                else:
                    binding.finish(claim)
            assert path.read_text() == "changed"
            if transition == "checkpoint":
                assert binding.stop() is proc
                exit_child(proc)
    assert list(private_root().glob("active-*"))
    assert not list(repo.iterdir())


def test_exit_during_capture_cannot_publish_progress(brief, monkeypatch):
    repo, source = brief
    with assignment.bind(repo, os.environ, "claude", source) as binding:
        claim = binding.claim
        with reserved(binding, claim) as (proc, channel):
            binding.acknowledge(claim, proc, channel)
            write(entry(repo, binding))
            capture = binding._capture

            def exiting(jobs):
                captured = capture(jobs)
                exit_child(proc)
                return captured

            monkeypatch.setattr(binding, "_capture", exiting)
            with pytest.raises(assignment.Refused, match="exited"):
                binding.checkpoint(claim, progress="verify")
            assert record(claim)["status"] == "acknowledged"
            assert not (private_root() / claim.assignment / "progress-1").exists()
            assert binding.job_evidence(claim) == record(claim)["jobs"] == []


@pytest.mark.parametrize("change", ["binding", "exit", "removed", "unrelated"])
def test_job_report_rechecks_original_claim_and_selected_results(brief, monkeypatch, change):
    repo, source = brief
    with assignment.bind(repo, os.environ, "codex", source) as binding:
        claim = binding.claim
        with reserved(binding, claim) as (proc, channel):
            binding.acknowledge(claim, proc, channel)
            job = entry(repo, binding)
            write(job)
            write(entry(repo, binding, id=SECOND))
            binding.checkpoint(claim, progress="verify")
            exit_child(proc)
        successor = binding.rotate(claim)
        first = write(dict(job, head=SHA, exit=0), True)
        last = write(dict(job, id=SECOND, head=SHA, exit=1), True)
        original = gate._load

        def replace(path, strict=False):
            result = original(path, strict=strict)
            if path == last:
                if change == "binding":
                    (private_root() / claim.assignment / "binding.json").write_text("changed")
                elif change == "exit":
                    write(dict(job, head=SHA, exit=1), True)
                elif change == "removed":
                    first.unlink(missing_ok=True)
                else:
                    write(dict(job, id="20261218-101114-9", head=SHA, exit=1), True)
            return result

        monkeypatch.setattr(gate, "_load", replace)
        if change == "binding":
            with pytest.raises(assignment.Refused):
                binding.job_evidence(successor)
        else:
            report = binding.job_evidence(successor)
            assert [row["job_id"] for row in report] == [GID, SECOND]
            assert report[1]["exit"] == 1
            if change == "unrelated":
                assert report[0]["exit"] == 0
            else:
                assert report[0]["state"] == "unavailable" and "exit" not in report[0]
