"""No active generation can survive stop or hand itself over after a crash."""
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack

import pytest

from _assignment_child import exit_child, stub
from claude_session import assignment
from test_assignment import brief, private_root  # noqa: F401
from test_assignment_child import status


def test_stop_before_start_has_no_side_effects(brief):
    repo, source = brief
    with assignment.bind(repo, os.environ, "claude", source) as binding:
        first = binding.claim
        assert binding.stop() is None
        assert status(first)["status"] == "stopped"
        with pytest.raises(assignment.Refused):
            binding.reserve(first, lambda writer: pytest.fail("unexpected spawn"))
    with assignment.bind(repo, os.environ, "codex", source) as new:
        assert new.claim != first
        new.stop()


@pytest.mark.parametrize("phase", ["starting", "acknowledged", "checkpoint"])
def test_stop_owns_child_until_exit(brief, phase):
    repo, source = brief
    with assignment.bind(repo, os.environ, "codex", source) as binding, ExitStack() as stack:
        claim = binding.claim
        child, pipe = binding.reserve(claim, lambda writer: stack.enter_context(stub(writer)))
        if phase != "starting":
            binding.acknowledge(claim, child, pipe)
        if phase == "checkpoint":
            binding.checkpoint(claim, progress="verify")
        assert binding.stop() is child
        assert status(claim)["status"] == "stopping"
        with pytest.raises(assignment.Refused):
            binding.acknowledge(claim, child, pipe)
        child.terminate()
        child.wait(timeout=5)
        assert binding.stop() is None
        assert status(claim)["status"] == "stopped"
        with pytest.raises(assignment.Refused):
            binding.rotate(claim)
    with assignment.bind(repo, os.environ, "claude", source) as new:
        new.stop()


def test_stop_races_successor_once(brief):
    repo, source = brief
    with assignment.bind(repo, os.environ, "claude", source) as binding, ExitStack() as stack:
        first = binding.claim
        child, pipe = binding.reserve(first, lambda writer: stack.enter_context(stub(writer)))
        binding.acknowledge(first, child, pipe)
        binding.checkpoint(first, progress="verify")
        exit_child(child)
        with ThreadPoolExecutor(2) as pool:
            stop = pool.submit(binding.stop)
            rotate = pool.submit(binding.rotate, first)
        assert stop.result() is None
        if rotate.exception():
            assert isinstance(rotate.exception(), assignment.Refused)
        else:
            with pytest.raises(assignment.Refused):
                binding.reserve(rotate.result(), lambda writer: pytest.fail("revived"))
        assert status(first)["status"] == "stopped"


@pytest.mark.parametrize("crash", ["before", "during"])
def test_crash_holds_next_private_start_even_after_lock_release(brief, crash):
    repo, source = brief
    script = """
import os, sys
from claude_session import assignment
with assignment.bind(os.getcwd(), os.environ, "codex", sys.argv[1]) as bound:
    if sys.argv[2] == "during":
        bound.reserve(bound.claim, lambda writer: os._exit(14))
    os._exit(14)
"""
    result = subprocess.run([sys.executable, "-c", script, str(source), crash],
                            capture_output=True, timeout=10)
    assert result.returncode == 14, result.stderr
    before = set(private_root().iterdir())
    with pytest.raises(assignment.Refused, match="reconcile"), assignment.bind(
            repo, os.environ, "claude", source):
        pytest.fail("speculative relaunch")
    assert set(private_root().iterdir()) == before
    assert not list(repo.iterdir())
    other = repo.parent / "other"
    other.mkdir()
    with assignment.bind(other, os.environ, "claude", source) as new:
        new.stop()


def test_changed_marker_refuses_start(brief):
    repo, source = brief
    with assignment.bind(repo, os.environ, "codex", source) as binding:
        claim = binding.claim
        marker, = private_root().glob("active-*")
        marker.write_text("other")
        with pytest.raises(assignment.Refused):
            binding.reserve(claim, lambda writer: pytest.fail("lost checkout hold"))
    assert marker.read_text() == "other"


def test_invalid_state_cannot_revive_after_a_stop(brief):
    repo, source = brief
    with assignment.bind(repo, os.environ, "codex", source) as binding:
        claim = binding.claim
        path = private_root() / claim.assignment / "brief"
        original = path.read_bytes()
        path.write_bytes(b"changed")
        with pytest.raises(assignment.Refused):
            binding.stop()
        path.write_bytes(original)
        with pytest.raises(assignment.Refused):
            binding.reserve(claim, lambda writer: pytest.fail("revived after stop"))


def test_spawn_fault_cannot_retry(brief):
    repo, source = brief
    with assignment.bind(repo, os.environ, "claude", source) as binding:
        first = binding.claim
        def fail(writer):
            raise OSError("failed")
        with pytest.raises(OSError):
            binding.reserve(first, fail)
        with pytest.raises(assignment.Refused):
            binding.reserve(first, lambda writer: pytest.fail("retry"))
    with pytest.raises(assignment.Refused), assignment.bind(repo, os.environ, "codex", source):
        pytest.fail("new start")
