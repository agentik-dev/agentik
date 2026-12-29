"""Private inputs do not select queue work or cross generation boundaries."""
import json
import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from _assignment_child import exit_child, reserved
from claude_session import assignment, cli, resolver
from agentik_core import checkout_writer


@pytest.fixture
def brief(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.chdir(repo)
    source = tmp_path / "sensitive-name"
    source.write_text("private goal")
    source.chmod(0o600)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    return repo, source


def private_root():
    return resolver.state_dir(os.environ) / "assignments"


@pytest.mark.parametrize("host", ["claude", "codex", "agy", "auggie"])
@pytest.mark.parametrize("broken", [True, False])
def test_preview(brief, host, broken, capsys, monkeypatch):
    repo, source = brief
    if broken:
        source.unlink()
    from claude_session import charter
    monkeypatch.setattr(charter, "newest", lambda *a: pytest.fail("queue selected"))
    assert cli.main(["run", "--harness", host, "--preview", "--brief", str(source)]) == 1
    out, err = capsys.readouterr()
    report = json.loads(out)
    assert report["source"] == "brief" and report["charter"] is None
    assert report["input_valid"] is not broken
    assert not report["launch_supported"] and report["rotation"] == "disabled"
    assert report["on_finish"] == "pause" and report["blockers"]
    assert source.name not in out + err and "private goal" not in out + err
    assert not private_root().exists() and not list(repo.iterdir())


@pytest.mark.parametrize("extra", [[], ["--dry-run"], ["--unattended"], ["--rejoin"],
                                   ["--preview", "--brief", "second"]])
def test_no_live_or_ambiguous_mode(brief, extra, capsys):
    _, source = brief
    with pytest.raises(SystemExit) as exc:
        cli.main(["run", "--brief", str(source), *extra])
    assert exc.value.code == 2
    out, err = capsys.readouterr()
    assert source.name not in out + err and "private goal" not in out + err
    assert not private_root().exists()


@pytest.mark.parametrize("kind", ["fifo", "mode", "symlink", "hardlink", "parent", "directory",
                                  b"", b" ", b"bad\0text", b"\xff", b"x" * 65537],
                         ids=lambda v: "bytes-" + str(len(v)) if isinstance(v, bytes) else v)
def test_input_refusals(brief, kind):
    repo, source = brief
    path = source
    if isinstance(kind, bytes):
        source.write_bytes(kind)
    elif kind == "fifo":
        path = repo / "fifo"
        os.mkfifo(path)
    elif kind == "directory":
        path = repo
    elif kind == "mode":
        source.chmod(0o640)
    elif kind == "hardlink":
        os.link(source, repo / "other")
    elif kind == "parent":
        (repo / "alias").symlink_to(source.parent)
        path = repo / "alias" / source.name
    else:
        path = repo / "link"
        path.symlink_to(source)
    with pytest.raises(assignment.Refused):
        assignment.read_brief(path)


def test_queue_writer_holds_private_start_before_snapshot(brief):
    repo, source = brief
    with checkout_writer.hold(repo), pytest.raises(checkout_writer.Unavailable):
        with assignment.bind(repo, os.environ, "claude", source):
            pytest.fail("queue writer already present")
    assert not private_root().exists()


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_private_rotation(brief, host):
    repo, source = brief
    with assignment.bind(repo, os.environ, host, source) as binding:
        first = binding.claim
        directory = private_root() / first.assignment
        assert directory.stat().st_mode & 0o777 == 0o700
        assert (directory / "brief").stat().st_mode & 0o777 == 0o600
        record = directory / "binding.json"
        assert record.stat().st_mode & 0o777 == 0o600
        assert source.name not in record.read_text() and "private goal" not in record.read_text()
        with pytest.raises(checkout_writer.Unavailable), checkout_writer.hold(repo):
            pytest.fail("writer overlap")
        assert not list(repo.iterdir())
        source.write_text("changed")
        queued = repo / "history/sittings/new.md"
        queued.parent.mkdir(parents=True)
        queued.write_text("RESPAWN: do different work")
        assert binding.context(first) == "private goal"
        with reserved(binding, first) as (proc, pipe):
            binding.acknowledge(first, proc, pipe)
            binding.checkpoint(first, progress="verify")
            with pytest.raises(assignment.Refused):
                binding.rotate(first)
            exit_child(proc)
        with ThreadPoolExecutor(2) as pool:
            tries = [pool.submit(binding.rotate, first) for _ in range(2)]
        assert sum(isinstance(t.exception(), assignment.Refused) for t in tries) == 1
        second = binding.claim
        assert second.generation == 2 and second.nonce != first.nonce
        assert binding.context(second) == "private goal"
        with pytest.raises(assignment.Refused):
            binding.finish(first)
        with reserved(binding, second) as (proc, pipe):
            binding.acknowledge(second, proc, pipe)
            exit_child(proc)
        binding.finish(second)
        with pytest.raises(assignment.Refused):
            binding.rotate(second)
        assert json.loads(record.read_text())["status"] == "complete"
        assert queued.read_text() == "RESPAWN: do different work"
    with pytest.raises(assignment.Refused):
        binding.context(second)


@pytest.mark.parametrize("name", ["brief", "binding.json"])
@pytest.mark.parametrize("change", ["missing", "modified", "replaced"])
def test_corrupt_snapshot(brief, name, change):
    repo, source = brief
    with assignment.bind(repo, os.environ, "codex", source) as binding:
        claim = binding.claim
        target = private_root() / claim.assignment / name
        if change == "modified":
            target.write_text("different")
        else:
            target.unlink()
            if change == "replaced":
                target.symlink_to(source)
        with pytest.raises(assignment.Refused):
            binding.rotate(claim)


def test_uncertain_publication_disarms(brief, monkeypatch):
    repo, source = brief
    with assignment.bind(repo, os.environ, "claude", source) as binding:
        claim = binding.claim
        def fail(*args, **kwargs):
            raise OSError("full")
        monkeypatch.setattr(os, "replace", fail)
        with pytest.raises(OSError):
            binding.reserve(claim, lambda writer: pytest.fail("start after failed write"))
        with pytest.raises(assignment.Refused):
            binding.context(claim)


def test_no_state_in_checkout_or_via_alias(brief):
    repo, source = brief
    alias = repo.parent / "alias"
    alias.symlink_to(repo)
    for folder in (repo, alias):
        with pytest.raises((assignment.Refused, OSError)), assignment.bind(
                repo, dict(os.environ, XDG_STATE_HOME=str(folder)), "claude", source):
            pytest.fail("unsafe location")
    assert not list(repo.iterdir())
