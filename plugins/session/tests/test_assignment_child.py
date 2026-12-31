"""Exercise the private supervisor contract with disposable interpreter children."""
import json
import os

import pytest

from _assignment_child import exit_child, reserved
from claude_session import assignment
from test_assignment import brief as brief, private_root


def status(claim):
    return json.loads((private_root() / claim.assignment / "binding.json").read_bytes())


@pytest.mark.parametrize("mode", ["wrong-child", "wrong-checkout", "wrong-revision", "wrong-generation", "missing", "silent"])
def test_no_receipt_no_rotation(brief, mode):
    repo, source = brief
    with assignment.bind(repo, os.environ, "codex", source) as binding:
        first = binding.claim
        with reserved(binding, first, mode) as (proc, pipe), pytest.raises(assignment.Refused):
            binding.acknowledge(first, proc, pipe, timeout=0.5)
        assert status(first)["status"] != "acknowledged"
        with pytest.raises(assignment.Refused):
            binding.rotate(first)


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_generation_ack_and_exit(brief, host):
    repo, source = brief
    with assignment.bind(repo, os.environ, host, source) as binding:
        first = binding.claim
        with pytest.raises(assignment.Refused):
            binding.rotate(first)
        with reserved(binding, first) as (proc, pipe):
            assert status(first)["status"] == "starting"
            with pytest.raises(assignment.Refused):
                binding.reserve(first, lambda writer: pytest.fail("duplicate"))
            binding.acknowledge(first, proc, pipe)
            assert status(first)["status"] == "acknowledged"
            assert status(first)["pid"] == proc.pid
            assert source.name not in str(proc.args) and "private goal" not in str(proc.args)
            with pytest.raises(assignment.Refused):
                binding.rotate(first)
            with pytest.raises(assignment.Refused):
                binding.finish(first)
            exit_child(proc)
        with pytest.raises(assignment.Refused):
            binding.rotate(first)
        assert not list(repo.iterdir())


def test_failed_exit_cannot_finish(brief):
    repo, source = brief
    with assignment.bind(repo, os.environ, "claude", source) as binding:
        first = binding.claim
        with reserved(binding, first) as (proc, pipe):
            binding.acknowledge(first, proc, pipe)
            exit_child(proc, 9)
        with pytest.raises(assignment.Refused):
            binding.finish(first)


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("failure", ["before-checkpoint", "during-checkpoint", "finish", "rotate"])
@pytest.mark.parametrize("outcome", ["error", "signal"])
def test_failed_exit_ends_private_admission(brief, monkeypatch, host, failure, outcome):
    from claude_session import resolver

    repo, source = brief
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, host, source) as binding:
        claim = binding.claim
        env = binding.job_environment(claim, os.environ)
        with reserved(binding, claim) as (proc, pipe):
            binding.acknowledge(claim, proc, pipe)
            if failure == "rotate":
                binding.checkpoint(claim, progress="verify")
            assert assignment.accepts_job(root, repo, env, binding.job_address)

            def fail():
                if outcome == "signal":
                    proc.terminate()
                    assert proc.wait(timeout=5) < 0
                else:
                    exit_child(proc, 9)

            capture = binding._capture

            def failing_read(jobs):
                result = capture(jobs)
                fail()
                return result

            with monkeypatch.context() as patch:
                if failure == "during-checkpoint":
                    patch.setattr(binding, "_capture", failing_read)
                else:
                    fail()
                with pytest.raises(assignment.Refused):
                    if failure.endswith("checkpoint"):
                        binding.checkpoint(claim, progress="verify")
                    else:
                        getattr(binding, failure)(claim)
            assert not assignment.accepts_job(root, repo, env, binding.job_address)
            assert status(claim)["status"] == "stopping"
            with pytest.raises(assignment.Refused):
                _ = binding.claim
            if failure != "rotate":
                assert status(claim)["progress"] is None
            assert binding.stop() is None
            assert status(claim)["status"] == "stopped"
    assert not list(repo.iterdir())


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("phase", ["acknowledged", "progress-1", "checkpoint"])
@pytest.mark.parametrize("code", [0, 9])
def test_child_exit_during_private_writes(brief, monkeypatch, host, phase, code):
    from claude_session import resolver

    repo, source = brief
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, host, source) as bound:
        claim = bound.claim
        env = bound.job_environment(claim, os.environ)
        with reserved(bound, claim) as (proc, channel):
            publish = assignment._publish

            def exit_during_write(directory, name, data):
                publish(directory, name, data)
                if name == phase or (name == "binding.json" and json.loads(data)["status"] == phase):
                    exit_child(proc, code)

            def advance():
                bound.acknowledge(claim, proc, channel)
                if phase != "acknowledged":
                    bound.checkpoint(claim, progress="verify")

            monkeypatch.setattr(assignment, "_publish", exit_during_write)
            if code:
                with pytest.raises(assignment.Refused, match="exited unsuccessfully"):
                    advance()
                assert status(claim)["status"] == "stopping"
                assert not assignment.accepts_job(root, repo, env, bound.job_address)
                with pytest.raises(assignment.Refused):
                    _ = bound.claim
                assert bound.stop() is None
                assert status(claim)["status"] == "stopped"
            else:
                advance()
                if phase == "acknowledged":
                    bound.finish(claim)
                    assert status(claim)["status"] == "complete"
                else:
                    assert bound.rotate(claim).generation == claim.generation + 1
                    bound.stop()
    assert not list(repo.iterdir())
