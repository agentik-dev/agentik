"""Exercise the private supervisor contract with disposable interpreter children."""
import json
import os

import pytest

from _assignment_child import exit_child, reserved
from claude_session import assignment
from test_assignment import brief, private_root  # noqa: F401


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
