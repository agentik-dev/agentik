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


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("fields,valid", [
    ({"exit": 0}, True),
    ({"exit": 0, "cut": False, "dropped": False}, True),
    ({"exit": 124, "cut": None}, True),
    ({"exit": 124, "cut": gate.CUT_WALL}, True),
    ({"exit": 125, "cut": gate.CUT_DIED}, True),
    ({"exit": 126, "cut": gate.CUT_LOCK}, True),
    ({"exit": gate.CALLER_EXIT, "cut": gate.CUT_CALLER}, True),
    ({"exit": 0, "cut": gate.CUT_CALLER}, False),
    ({"exit": 124, "cut": gate.CUT_DIED}, False),
    ({"exit": 0, "cut": "unknown"}, False),
    ({"exit": 0, "cut": []}, False),
    ({"exit": 0, "cut": 0}, False),
    ({"exit": 0, "dropped": True}, False),
    ({"exit": gate.CALLER_EXIT, "cut": gate.CUT_CALLER, "dropped": True}, False),
    ({"exit": 0, "rerun_of": SECOND}, False),
    ({"exit": 0, "rerun": SECOND}, False),
    ({"exit": 0, "flake": gate.FLAKE}, False),
])
def test_private_evidence_requires_a_consistent_original_attempt(brief, host, fields, valid):
    repo, source = brief
    with assignment.bind(repo, os.environ, host, source) as binding:
        claim = binding.claim
        with reserved(binding, claim) as (proc, pipe):
            binding.acknowledge(claim, proc, pipe)
            job = entry(repo, binding)
            queued = write(job)
            binding.checkpoint(claim, progress="verify")
            exit_child(proc)
        successor = binding.rotate(claim)
        queued.unlink()
        write(dict(job, head=SHA, **fields), done=True)
        result, = binding.job_evidence(successor)
        if valid:
            assert result["state"] == "finished" and result["exit"] == fields["exit"]
        else:
            assert result["state"] == "mismatch" and "exit" not in result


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


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_job_id_disagreement_cannot_drop_a_private_job(brief, host):
    repo, source = brief
    with assignment.bind(repo, os.environ, host, source) as binding:
        claim = binding.claim
        with reserved(binding, claim) as (proc, pipe):
            binding.acknowledge(claim, proc, pipe)
            job = entry(repo, binding)
            path = write(job)
            path.write_text(json.dumps(dict(job, id=SECOND)))
            with pytest.raises(assignment.Refused, match="Cannot read private gate jobs"):
                binding.checkpoint(claim, progress="verify")
            assert record(claim)["status"] == "acknowledged"
            write(job)
            binding.checkpoint(claim, progress="verify")
            assert [j["job_id"] for j in record(claim)["jobs"]] == [GID]
            exit_child(proc)


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("field", ["branch", "repo", "expected_sha", "chain", "same"])
@pytest.mark.parametrize("operation", ["rotate", "report"])
def test_conflicting_queue_entry_cannot_be_hidden_by_an_earlier_pin(brief, host, field, operation):
    repo, source = brief
    with assignment.bind(repo, os.environ, host, source) as binding:
        claim = binding.claim
        with reserved(binding, claim) as (proc, channel):
            binding.acknowledge(claim, proc, channel)
            job = entry(repo, binding)
            write(job)
            binding.checkpoint(claim, progress="verify")
            exit_child(proc)
        if operation == "report":
            claim = binding.rotate(claim)
            write(dict(job, head=SHA, exit=0), True)
        changed = dict(job)
        if field != "same":
            changed[field] = {"repo": str(repo.parent), "branch": "other", "chain": "other",
                              "expected_sha": "b" * 40}[field]
        write(changed)
        if operation == "report":
            status = binding.job_evidence(claim)[0]
            if field == "same":
                assert status["state"] == "finished" and status["exit"] == 0
            else:
                assert status["state"] == "mismatch" and "exit" not in status
        else:
            before = record(claim)
            if field != "same":
                with pytest.raises(assignment.Refused):
                    binding.rotate(claim)
                assert record(claim) == before
                write(job)
            successor = binding.rotate(claim)
            assert record(successor)["jobs"] == before["jobs"]


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("field", ["branch", "repo", "expected_sha", "chain", "same"])
@pytest.mark.parametrize("source_kind", ["notice", "request"])
def test_first_pin_checks_queue_and_result_together(brief, host, field, source_kind):
    repo, source = brief
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, host, source) as binding:
        claim = binding.claim
        with reserved(binding, claim) as (proc, channel):
            binding.acknowledge(claim, proc, channel)
            job = entry(repo, binding)
            result = dict(job, head=SHA, exit=0)
            write(result, True)
            requested = [GID] if source_kind == "request" else []
            if source_kind == "notice":
                notice = gate.inbox_write(root, None, result)
                original = notice.read_bytes()
            queued = dict(job)
            if field != "same":
                queued[field] = {"repo": str(repo.parent), "branch": "other", "chain": "other",
                                 "expected_sha": "b" * 40}[field]
            write(queued)
            if field != "same":
                before = record(claim)
                with pytest.raises(assignment.Refused):
                    binding.checkpoint(claim, progress="verify", jobs=requested)
                assert record(claim) == before and binding.job_evidence(claim) == []
                write(job)
            binding.checkpoint(claim, progress="verify", jobs=requested)
            assert record(claim)["jobs"] == [dict(job_id=GID, branch="topic", expected_sha=SHA)]
            if source_kind == "notice":
                assert notice.read_bytes() == original
            exit_child(proc)


def test_first_pin_preserves_queue_order_during_delivery(brief):
    repo, source = brief
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, "codex", source) as binding:
        claim = binding.claim
        with reserved(binding, claim) as (proc, channel):
            binding.acknowledge(claim, proc, channel)
            write(entry(repo, binding))
            later = entry(repo, binding, id=SECOND)
            write(later)
            result = dict(later, head=SHA, exit=0)
            write(result, True)
            gate.inbox_write(root, None, result)
            binding.checkpoint(claim, progress="verify")
            assert [j["job_id"] for j in record(claim)["jobs"]] == [GID, SECOND]
            exit_child(proc)
