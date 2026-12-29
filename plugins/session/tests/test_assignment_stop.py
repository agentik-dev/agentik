"""No active generation can survive stop or hand itself over after a crash."""
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack

import pytest

from _assignment_child import exit_child, stub
from claude_session import assignment
from test_assignment import brief as brief, private_root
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


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("fault", ["spawn_record", "progress", "stop_record", "changed_brief"])
def test_failed_transition_preserves_shutdown_handle_and_crash_hold(brief, host, fault, monkeypatch):
    repo, source = brief
    with assignment.bind(repo, os.environ, host, source) as binding, ExitStack() as stack:
        first = binding.claim
        marker, = private_root().glob("active-*")
        directory = private_root() / first.assignment

        def fail(*args):
            raise OSError("disk full")

        def spawn(writer):
            nonlocal child
            child, pipe = stack.enter_context(stub(writer))
            if fault == "spawn_record":
                monkeypatch.setattr(assignment, "_publish", fail)
            return child, pipe

        child = None
        if fault == "spawn_record":
            with pytest.raises(OSError):
                binding.reserve(first, spawn)
        else:
            child, pipe = binding.reserve(first, spawn)
            binding.acknowledge(first, child, pipe)
            if fault == "changed_brief":
                (directory / "brief").write_text("changed")
            else:
                monkeypatch.setattr(assignment, "_publish", fail)
                if fault == "progress":
                    with pytest.raises(OSError):
                        binding.checkpoint(first, progress="test")

        before = status(first)
        assert binding.stop() is child
        assert binding.stop() is child
        with pytest.raises(assignment.Refused):
            binding.context(first)
        child.terminate()
        child.wait(timeout=5)
        with pytest.raises(assignment.Refused):
            binding.stop()
        assert status(first) == before
    assert marker.read_text() == first.assignment
    with pytest.raises(assignment.Refused, match="reconcile"), assignment.bind(
            repo, os.environ, host, source):
        pytest.fail("lost crash hold")


def test_stop_does_not_overwrite_changed_record_while_reaping(brief):
    repo, source = brief
    with assignment.bind(repo, os.environ, "codex", source) as binding, ExitStack() as stack:
        first = binding.claim
        child, pipe = binding.reserve(first, lambda writer: stack.enter_context(stub(writer)))
        binding.acknowledge(first, child, pipe)
        assert binding.stop() is child
        record = private_root() / first.assignment / "binding.json"
        record.write_text("changed")
        exit_child(child)
        with pytest.raises(assignment.Refused):
            binding.stop()
        assert record.read_text() == "changed"
    assert list(private_root().glob("active-*"))


def test_spawn_cannot_overwrite_changed_binding(brief):
    repo, source = brief
    with assignment.bind(repo, os.environ, "claude", source) as binding, ExitStack() as stack:
        claim = binding.claim
        path = private_root() / claim.assignment / "binding.json"
        child = None

        def spawn(writer):
            nonlocal child
            child, channel = stack.enter_context(stub(writer))
            path.write_text("changed")
            return child, channel

        with pytest.raises(assignment.Refused):
            binding.reserve(claim, spawn)
        assert child is not None and binding.stop() is child
        child.terminate()
        child.wait(timeout=5)
        with pytest.raises(assignment.Refused):
            binding.stop()
        assert path.read_text() == "changed"
    assert list(private_root().glob("active-*"))


@pytest.mark.parametrize("change", ["missing", "replacement", "alias", "parent_mode", "mode"])
def test_moved_or_exposed_state_cannot_start_a_child(brief, change):
    repo, source = brief
    with assignment.bind(repo, os.environ, "codex", source) as binding:
        first = binding.claim
        root = private_root()
        held = root
        if change in ("missing", "replacement", "alias"):
            held = root.rename(root.with_name("parked"))
            if change == "replacement":
                root.mkdir(mode=0o700)
            if change == "alias":
                root.symlink_to(held)
        elif change == "parent_mode":
            root.chmod(0o755)
        else:
            (root / first.assignment).chmod(0o755)

        with pytest.raises(assignment.Refused):
            binding.reserve(first, lambda writer: pytest.fail("spawn on changed private state"))
        if change == "missing":
            assert not root.exists()
        if change == "replacement":
            assert not list(root.iterdir())
        assert next(held.glob("active-*")).read_text() == first.assignment


@pytest.mark.parametrize("change", ["directory", "brief", "marker"])
def test_stop_rechecks_snapshot_before_clearing_the_hold(brief, change):
    repo, source = brief
    with pytest.raises(assignment.Refused):
        with assignment.bind(repo, os.environ, "claude", source) as binding:
            claim = binding.claim
            directory = private_root() / claim.assignment
            marker, = private_root().glob("active-*")
            binding.stop()
            if change == "directory":
                directory.rename(directory.with_name("moved"))
                directory.mkdir(mode=0o700)
            elif change == "brief":
                (directory / "brief").write_text("changed")
            else:
                marker.write_text("other")
    assert marker.read_text() == ("other" if change == "marker" else claim.assignment)
    with pytest.raises(assignment.Refused, match="reconcile"), assignment.bind(
            repo, os.environ, "codex", source):
        pytest.fail("lost crash hold")


def test_moved_state_during_start_publication_prevents_spawn(brief, monkeypatch):
    repo, source = brief
    with assignment.bind(repo, os.environ, "claude", source) as binding:
        first = binding.claim
        publish = assignment._publish
        root = private_root()

        def move_after_publish(*args):
            publish(*args)
            root.rename(root.with_name("parked"))

        monkeypatch.setattr(assignment, "_publish", move_after_publish)
        with pytest.raises(assignment.Refused):
            binding.reserve(first, lambda writer: pytest.fail("spawn after move"))
        assert not root.exists()
        with pytest.raises(assignment.Refused):
            binding.context(first)


def test_moved_state_keeps_the_live_child_handle(brief):
    repo, source = brief
    with assignment.bind(repo, os.environ, "codex", source) as binding, ExitStack() as stack:
        first = binding.claim
        child, pipe = binding.reserve(first, lambda writer: stack.enter_context(stub(writer)))
        binding.acknowledge(first, child, pipe)
        root = private_root()
        held = root.rename(root.with_name("parked"))
        with pytest.raises(assignment.Refused):
            binding.checkpoint(first, progress="verify")
        assert binding.stop() is child
        exit_child(child)
        with pytest.raises(assignment.Refused):
            binding.stop()
    assert next(held.glob("active-*")).read_text() == first.assignment
    assert not root.exists()
