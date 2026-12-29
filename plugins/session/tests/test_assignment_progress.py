"""A restart follows the private checkpoint, even with a newer queue handoff."""
import json
import os

import pytest

from _assignment_child import exit_child, reserved
from claude_session import assignment
from test_assignment import brief, private_root  # noqa: F401


def advance(binding, claim, text):
    with reserved(binding, claim) as (proc, pipe):
        binding.acknowledge(claim, proc, pipe)
        binding.checkpoint(claim, progress=text)
        with pytest.raises(assignment.Refused):
            binding.checkpoint(claim, progress="second")
        exit_child(proc)
    return binding.rotate(claim)


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_restart_progress_is_separate_from_authority(brief, host):
    repo, source = brief
    with assignment.bind(repo, os.environ, host, source) as binding:
        first = binding.claim
        assert binding.progress(first) is None
        second = advance(binding, first, "verify change")
        queued = repo / "history/sittings/2026-12-22-1.md"
        queued.parent.mkdir(parents=True)
        queued.write_text("## Next act\nRESPAWN: release queue\n")
        source.write_text("different brief")
        assert binding.progress(second) == "verify change"
        assert binding.context(second) == "private goal"
        third = advance(binding, second, "report outcome")
        assert binding.progress(third) == "report outcome"
        with pytest.raises(assignment.Refused):
            binding.progress(second)
        root = private_root() / first.assignment
        assert (root / "progress-1").read_text() == "verify change"
        assert (root / "progress-2").stat().st_mode & 0o777 == 0o600
        raw = (root / "binding.json").read_text()
        assert "report outcome" not in raw and json.loads(raw)["progress"]["generation"] == 2
        with reserved(binding, third, "omit-progress") as (proc, pipe):
            with pytest.raises(assignment.Refused):
                binding.acknowledge(third, proc, pipe)
        assert queued.read_text() == "## Next act\nRESPAWN: release queue\n"


@pytest.mark.parametrize("how", ["missing", "changed", "linked"])
def test_restart_validates_snapshot_before_spawn(brief, how):
    repo, source = brief
    with assignment.bind(repo, os.environ, "claude", source) as binding:
        new = advance(binding, binding.claim, "continue here")
        path = private_root() / new.assignment / "progress-1"
        path.unlink()
        if how == "changed":
            path.write_text("new instructions")
            path.chmod(0o600)
        elif how == "linked":
            path.symlink_to(source)
        with pytest.raises(assignment.Refused):
            binding.reserve(new, lambda writer: pytest.fail("used corrupt snapshot"))


def test_refuse_invalid_progress_and_hold_uncertain_publish(brief, monkeypatch):
    repo, source = brief
    with assignment.bind(repo, os.environ, "codex", source) as binding:
        claim = binding.claim
        with reserved(binding, claim) as (proc, pipe):
            binding.acknowledge(claim, proc, pipe)
            for bad in (" ", "a\x00b", "a" * 65537, "\ud800", {}):
                with pytest.raises(assignment.Refused):
                    binding.checkpoint(claim, progress=bad)
            orig = assignment._publish
            def fail(directory, name, data):
                if name == "binding.json":
                    raise OSError("disk full")
                orig(directory, name, data)
            monkeypatch.setattr(assignment, "_publish", fail)
            with pytest.raises(OSError):
                binding.checkpoint(claim, progress="private text")
            with pytest.raises(assignment.Refused):
                binding.context(claim)
            raw = (private_root() / claim.assignment / "binding.json").read_text()
            assert json.loads(raw)["progress"] is None
