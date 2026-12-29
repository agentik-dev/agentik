"""Use only disposable PTYs. No access to the parent session's input or modes."""
import os
import subprocess
import sys
import termios
from contextlib import ExitStack, contextmanager

import pytest

from _assignment_child import STUB, channel_pair
from claude_session import assignment
from test_assignment import brief as brief


@pytest.fixture
def terminal():
    master, slave = os.openpty()
    with os.fdopen(master, "wb", buffering=0) as send, os.fdopen(slave, "rb", buffering=0) as tty:
        yield send, tty


@contextmanager
def child(writer, fd):
    with channel_pair() as (parent, endpoint):
        with subprocess.Popen(
            [sys.executable, "-c", STUB, str(endpoint.fileno()), "ok", str(writer)],
            pass_fds=(endpoint.fileno(), writer), stdin=fd, stdout=fd, stderr=fd,
        ) as proc:
            endpoint.close()
            try:
                yield proc, parent
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=5)


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("outcome", ["clean", "hangup", "stop"])
def test_interactive_boundary(brief, terminal, host, outcome):
    repo, source = brief
    send, tty = terminal
    fd = tty.fileno()
    before = termios.tcgetattr(fd)
    with assignment.bind(repo, os.environ, host, source, terminal_fd=fd) as bound, ExitStack() as stack:
        first = bound.claim
        proc, channel = bound.reserve(first, lambda writer: stack.enter_context(child(writer, fd)))
        bound.acknowledge(first, proc, channel)
        bound.checkpoint(first, progress="verify")
        if outcome == "stop":
            assert bound.stop() is proc
            proc.terminate()
            assert proc.wait(timeout=5) != 0
            assert bound.stop() is None
            with pytest.raises(assignment.Refused):
                bound.rotate(first)
        else:
            send.write(b"0\n")
            assert proc.wait(timeout=5) == 0
            if outcome == "hangup":
                send.close()
                with pytest.raises(assignment.Refused, match="terminal"):
                    bound.rotate(first)
                assert bound.stop() is None
                return
            assert bound.rotate(first).generation == 2
            bound.stop()
        assert termios.tcgetattr(fd) == before
    assert not list(repo.iterdir())


def test_replaced_terminal_cannot_launch(brief, terminal):
    repo, source = brief
    send, tty = terminal
    fd = tty.fileno()
    with assignment.bind(repo, os.environ, "codex", source, terminal_fd=fd) as bound:
        master, other = os.openpty()
        with os.fdopen(master, "wb"), os.fdopen(other, "rb"), os.fdopen(os.dup(fd), "rb") as saved:
            os.dup2(other, fd)
            with pytest.raises(assignment.Refused, match="terminal"):
                bound.reserve(bound.claim, lambda writer: pytest.fail("wrong terminal"))
            os.dup2(saved.fileno(), fd)
            with pytest.raises(assignment.Refused, match="terminal"):
                bound.reserve(bound.claim, lambda writer: pytest.fail("revived"))
        bound.stop()


def test_redirected_input_refused_before_binding(brief):
    repo, source = brief
    with source.open("rb") as stream, pytest.raises(assignment.Refused, match="terminal"):
        with assignment.bind(repo, os.environ, "claude", source, terminal_fd=stream.fileno()):
            pytest.fail("non-terminal input")


def test_changed_terminal_settings_block_start_without_resetting_them(brief, terminal, monkeypatch):
    repo, source = brief
    _, tty = terminal
    fd = tty.fileno()
    original = termios.tcgetattr(fd)
    with assignment.bind(repo, os.environ, "claude", source, terminal_fd=fd) as bound:
        changed = original.copy()
        changed[3] ^= termios.ECHO
        with monkeypatch.context() as patch:
            patch.setattr(termios, "tcgetattr", lambda _: changed)
            with pytest.raises(assignment.Refused, match="terminal"):
                bound.reserve(bound.claim, lambda writer: pytest.fail("changed settings"))
        assert termios.tcgetattr(fd) == original
        bound.stop()


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("outcome", ["clean", "hangup", "mode"])
def test_completion_checks_the_borrowed_terminal_after_exit(brief, terminal, host, outcome):
    repo, source = brief
    send, tty = terminal
    fd = tty.fileno()
    with assignment.bind(repo, os.environ, host, source, terminal_fd=fd) as bound, ExitStack() as stack:
        claim = bound.claim
        proc, channel = bound.reserve(claim, lambda writer: stack.enter_context(child(writer, fd)))
        bound.acknowledge(claim, proc, channel)
        send.write(b"0\n")
        assert proc.wait(timeout=5) == 0
        if outcome == "clean":
            bound.finish(claim)
        else:
            if outcome == "hangup":
                send.close()
            else:
                changed = termios.tcgetattr(fd)
                changed[3] ^= termios.ECHO
                termios.tcsetattr(fd, termios.TCSANOW, changed)
            with pytest.raises(assignment.Refused, match="terminal"):
                bound.finish(claim)
            if outcome == "mode":
                assert termios.tcgetattr(fd) == changed
            assert bound.stop() is None
        with pytest.raises(assignment.Refused):
            bound.rotate(claim)
    assert not list(repo.iterdir())


@pytest.mark.parametrize("transition", ["finish", "rotate"])
def test_terminal_hangup_during_job_capture(brief, terminal, monkeypatch, transition):
    repo, source = brief
    send, tty = terminal
    fd = tty.fileno()
    with assignment.bind(repo, os.environ, "claude", source, terminal_fd=fd) as bound, ExitStack() as stack:
        claim = bound.claim
        proc, channel = bound.reserve(claim, lambda writer: stack.enter_context(child(writer, fd)))
        bound.acknowledge(claim, proc, channel)
        if transition == "rotate":
            bound.checkpoint(claim, progress="verify")
        send.write(b"0\n")
        assert proc.wait(timeout=5) == 0
        capture = bound._capture

        def hangup():
            capture()
            send.close()

        with monkeypatch.context() as patch:
            patch.setattr(bound, "_capture", hangup)
            with pytest.raises(assignment.Refused, match="terminal"):
                getattr(bound, transition)(claim)
        assert bound.stop() is None
    assert not list(repo.iterdir())


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("fault", ["hangup", "mode"])
def test_terminal_changes_while_publishing_start(brief, terminal, monkeypatch, host, fault):
    repo, source = brief
    send, tty = terminal
    fd = tty.fileno()
    with assignment.bind(repo, os.environ, host, source, terminal_fd=fd) as bound:
        claim = bound.claim
        publish = assignment._publish
        changed = termios.tcgetattr(fd)
        changed[3] ^= termios.ECHO

        def interrupt(*args):
            publish(*args)
            if fault == "hangup":
                send.close()
            else:
                termios.tcsetattr(fd, termios.TCSANOW, changed)

        with monkeypatch.context() as patch:
            patch.setattr(assignment, "_publish", interrupt)
            with pytest.raises(assignment.Refused, match="terminal"):
                bound.reserve(claim, lambda writer: pytest.fail("start on changed terminal"))
        with pytest.raises(assignment.Refused):
            bound.context(claim)
        if fault == "mode":
            assert termios.tcgetattr(fd) == changed
        with pytest.raises(assignment.Refused):
            bound.reserve(claim, lambda writer: pytest.fail("retry after refused start"))
        assert bound.stop() is None
    assert not list(repo.iterdir())


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("transition", ["finish", "rotate"])
@pytest.mark.parametrize("fault", ["hangup", "mode"])
def test_terminal_changes_during_exit_publication(brief, terminal, monkeypatch, host, transition, fault):
    from test_assignment_child import status

    repo, source = brief
    send, tty = terminal
    fd = tty.fileno()
    with assignment.bind(repo, os.environ, host, source, terminal_fd=fd) as bound, ExitStack() as stack:
        claim = bound.claim
        proc, channel = bound.reserve(claim, lambda writer: stack.enter_context(child(writer, fd)))
        bound.acknowledge(claim, proc, channel)
        if transition == "rotate":
            bound.checkpoint(claim, progress="verify")
        send.write(b"0\n")
        assert proc.wait(timeout=5) == 0
        publish = assignment._publish
        changed = termios.tcgetattr(fd)
        changed[3] ^= termios.ECHO

        def interrupt(*args):
            publish(*args)
            monkeypatch.setattr(assignment, "_publish", publish)
            if fault == "hangup":
                send.close()
            else:
                termios.tcsetattr(fd, termios.TCSANOW, changed)

        monkeypatch.setattr(assignment, "_publish", interrupt)
        with pytest.raises(assignment.Refused, match="terminal"):
            getattr(bound, transition)(claim)
        if fault == "mode":
            assert termios.tcgetattr(fd) == changed
        assert status(claim)["status"] == "stopping"
        with pytest.raises(assignment.Refused):
            _ = bound.claim
        assert bound.stop() is None
        assert status(claim)["status"] == "stopped"
    assert not list(repo.iterdir())


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("transition", ["finish", "rotate"])
@pytest.mark.parametrize("written", [False, True])
def test_exit_hangup_with_failed_stop_preserves_marker(brief, terminal, monkeypatch, host, transition, written):
    from test_assignment import private_root
    from test_assignment_child import status

    repo, source = brief
    send, tty = terminal
    fd = tty.fileno()
    with assignment.bind(repo, os.environ, host, source, terminal_fd=fd) as bound, ExitStack() as stack:
        claim = bound.claim
        proc, channel = bound.reserve(claim, lambda writer: stack.enter_context(child(writer, fd)))
        bound.acknowledge(claim, proc, channel)
        if transition == "rotate":
            bound.checkpoint(claim, progress="verify")
        send.write(b"0\n")
        assert proc.wait(timeout=5) == 0
        publish = assignment._publish

        def interrupt(*args):
            if send.closed:
                if written:
                    publish(*args)
                raise OSError("stop write failed")
            publish(*args)
            send.close()

        with monkeypatch.context() as patch:
            patch.setattr(assignment, "_publish", interrupt)
            with pytest.raises(OSError, match="stop write failed"):
                getattr(bound, transition)(claim)
        record = status(claim)
        assert record["generation"] == (2 if transition == "rotate" else 1)
        expected = "bound" if transition == "rotate" else "complete"
        assert record["status"] == ("stopping" if written else expected)
        with pytest.raises(assignment.Refused):
            _ = bound.claim
        with pytest.raises(assignment.Refused):
            bound.stop()
    marker, = private_root().glob("active-*")
    assert marker.read_text() == claim.assignment
    assert status(claim) == record
    with pytest.raises(assignment.Refused, match="reconcile"), assignment.bind(repo, os.environ, host, source):
        pytest.fail("restarted with an unresolved stop")
    assert not list(repo.iterdir())
