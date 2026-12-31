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
@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("when", ["before", "during", "failed-read"])
def test_terminal_hangup_at_final_capture(brief, terminal, monkeypatch, transition, host, when):
    from claude_session import resolver
    from test_assignment_child import status

    repo, source = brief
    send, tty = terminal
    fd = tty.fileno()
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, host, source, terminal_fd=fd) as bound, ExitStack() as stack:
        claim = bound.claim
        env = bound.job_environment(claim, os.environ)
        proc, channel = bound.reserve(claim, lambda writer: stack.enter_context(child(writer, fd)))
        bound.acknowledge(claim, proc, channel)
        if transition == "rotate":
            bound.checkpoint(claim, progress="verify")
        assert assignment.accepts_job(root, repo, env, bound.job_address)
        send.write(b"0\n")
        assert proc.wait(timeout=5) == 0
        capture = bound._capture

        def hangup():
            jobs = capture()
            send.close()
            if when == "failed-read":
                raise assignment.Refused("queue read failed")
            return jobs

        with monkeypatch.context() as patch:
            if when == "before":
                send.close()
            else:
                patch.setattr(bound, "_capture", hangup)
            with pytest.raises(assignment.Refused, match="terminal"):
                getattr(bound, transition)(claim)
        assert not assignment.accepts_job(root, repo, env, bound.job_address)
        assert status(claim)["status"] == "stopping"
        with pytest.raises(assignment.Refused):
            _ = bound.claim
        assert bound.stop() is None
        assert status(claim)["status"] == "stopped"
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


def _interrupt_terminal(stack, fault, send, fd, changed):
    if fault == "hangup":
        send.close()
    elif fault == "replaced":
        master, other = os.openpty()
        stack.callback(os.close, master)
        stack.callback(os.close, other)
        os.dup2(other, fd)
    else:
        termios.tcsetattr(fd, termios.TCSANOW, changed)


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("when", ["before", "receipt"])
@pytest.mark.parametrize("fault", ["hangup", "replaced", "active-mode"])
def test_terminal_during_assignment_receipt(brief, terminal, monkeypatch, host, when, fault):
    import socket

    from _assignment_child import reserved
    from test_assignment_child import status

    repo, source = brief
    send, tty = terminal
    fd = tty.fileno()
    with assignment.bind(repo, os.environ, host, source, terminal_fd=fd) as bound, ExitStack() as stack:
        claim = bound.claim
        # Keep the child's control pipe independent of the PTY under test.
        proc, channel = stack.enter_context(reserved(bound, claim))
        changed = termios.tcgetattr(fd)
        changed[3] ^= termios.ECHO

        sent = []
        sendall = socket.socket.sendall
        recv = socket.socket.recv

        def observe(sock, *args):
            if sock is channel:
                sent.append(True)
            return sendall(sock, *args)

        def receive(sock, *args):
            data = recv(sock, *args)
            if sock is channel and when == "receipt":
                monkeypatch.setattr(socket.socket, "recv", recv)
                _interrupt_terminal(stack, fault, send, fd, changed)
            return data

        monkeypatch.setattr(socket.socket, "sendall", observe)
        monkeypatch.setattr(socket.socket, "recv", receive)
        if when == "before":
            _interrupt_terminal(stack, fault, send, fd, changed)
        if fault == "active-mode":
            bound.acknowledge(claim, proc, channel)
            assert termios.tcgetattr(fd) == changed
        else:
            with pytest.raises(assignment.Refused, match="terminal"):
                bound.acknowledge(claim, proc, channel)
            assert sent == ([] if when == "before" else [True])
            assert status(claim)["status"] == "stopping"
            with pytest.raises(assignment.Refused):
                bound.checkpoint(claim, progress="verify")
        assert bound.stop() is proc
        proc.terminate()
        proc.wait(timeout=5)
        assert bound.stop() is None


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("phase", ["acknowledged", "before-checkpoint", "checkpoint"])
@pytest.mark.parametrize("fault", ["hangup", "replaced", "active-mode"])
def test_active_terminal_across_private_writes(brief, terminal, monkeypatch, host, phase, fault):
    import json

    from _assignment_child import reserved
    from test_assignment_child import status

    repo, source = brief
    send, tty = terminal
    fd = tty.fileno()
    with assignment.bind(repo, os.environ, host, source, terminal_fd=fd) as bound, ExitStack() as stack:
        claim = bound.claim
        proc, channel = stack.enter_context(reserved(bound, claim))
        changed = termios.tcgetattr(fd)
        changed[3] ^= termios.ECHO

        publish = assignment._publish

        def interrupt_write(directory, name, data):
            publish(directory, name, data)
            if name == "binding.json" and json.loads(data)["status"] == phase:
                _interrupt_terminal(stack, fault, send, fd, changed)

        monkeypatch.setattr(assignment, "_publish", interrupt_write)
        if phase != "acknowledged":
            bound.acknowledge(claim, proc, channel)
        if phase == "before-checkpoint":
            _interrupt_terminal(stack, fault, send, fd, changed)

        def advance():
            if phase == "acknowledged":
                bound.acknowledge(claim, proc, channel)
            else:
                bound.checkpoint(claim, progress="verify")

        if fault == "active-mode":
            advance()
            assert termios.tcgetattr(fd) == changed
            assert status(claim)["status"] == ("acknowledged" if phase == "acknowledged" else "checkpoint")
        else:
            with pytest.raises(assignment.Refused, match="terminal"):
                advance()
            assert status(claim)["status"] == "stopping"
            if phase == "before-checkpoint":
                assert status(claim)["progress"] is None
            with pytest.raises(assignment.Refused):
                bound.context(claim)
        assert bound.stop() is proc
        proc.terminate()
        proc.wait(timeout=5)
        assert bound.stop() is None


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("loss", ["hangup", "exit", "none"])
def test_failed_checkpoint_read_rechecks_child_and_terminal(brief, terminal, monkeypatch, host, loss):
    from _assignment_child import exit_child, reserved
    from claude_session import resolver
    from test_assignment_child import status

    repo, source = brief
    send, tty = terminal
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, host, source, terminal_fd=tty.fileno()) as bound:
        claim = bound.claim
        env = bound.job_environment(claim, os.environ)
        with reserved(bound, claim) as (proc, channel):
            bound.acknowledge(claim, proc, channel)
            assert assignment.accepts_job(root, repo, env, bound.job_address)

            def unreadable(jobs):
                if loss == "hangup":
                    send.close()
                elif loss == "exit":
                    exit_child(proc, 9)
                raise assignment.Refused("queue read failed")

            with monkeypatch.context() as patch:
                patch.setattr(bound, "_capture", unreadable)
                with pytest.raises(assignment.Refused):
                    bound.checkpoint(claim, progress="verify")

            assert status(claim)["progress"] is None
            assert assignment.accepts_job(root, repo, env, bound.job_address) == (loss == "none")
            if loss == "none":
                bound.checkpoint(claim, progress="retry")
                assert status(claim)["status"] == "checkpoint"
            else:
                assert status(claim)["status"] == "stopping"
                with pytest.raises(assignment.Refused):
                    _ = bound.claim
            if loss != "exit":
                assert bound.stop() is proc
                exit_child(proc)
            assert bound.stop() is None
            assert status(claim)["status"] == "stopped"
    assert not list(repo.iterdir())


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("transition", ["rotate", "finish"])
@pytest.mark.parametrize("loss", ["hangup", "exit", "none"])
def test_busy_publication_cannot_mask_child_or_terminal_loss(brief, terminal, host, transition, loss):
    from _assignment_child import exit_child, reserved
    from claude_session import resolver
    from test_assignment_child import status

    repo, source = brief
    send, tty = terminal
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, host, source, terminal_fd=tty.fileno()) as bound:
        claim = bound.claim
        env = bound.job_environment(claim, os.environ)
        with reserved(bound, claim) as (proc, channel):
            bound.acknowledge(claim, proc, channel)
            if transition == "rotate":
                bound.checkpoint(claim, progress="verify")
            advance = getattr(bound, transition)
            with ExitStack() as publication:
                assert assignment.accepts_job(root, repo, env, bound.job_address, publication=publication)
                exit_child(proc, 9 if loss == "exit" else 0)
                if loss == "hangup":
                    send.close()
                with pytest.raises(assignment.Refused):
                    advance(claim)
                assert assignment.accepts_job(root, repo, env, bound.job_address) == (loss == "none")
            if loss == "none":
                advance(claim)
                if transition == "rotate":
                    bound.stop()
            else:
                assert status(claim)["status"] == "stopping"
                assert bound.stop() is None
                assert status(claim)["status"] == "stopped"
    assert not list(repo.iterdir())


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("transition", ["rotate", "finish", "checkpoint", "duplicate"])
@pytest.mark.parametrize("hangup", [True, False])
def test_early_refusal_checks_live_terminal(brief, terminal, host, transition, hangup):
    from _assignment_child import exit_child, reserved
    from claude_session import resolver
    from test_assignment_child import status

    repo, source = brief
    send, tty = terminal
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, host, source, terminal_fd=tty.fileno()) as bound:
        claim = bound.claim
        env = bound.job_environment(claim, os.environ)
        with reserved(bound, claim) as (proc, channel):
            bound.acknowledge(claim, proc, channel)
            if transition in ("rotate", "duplicate"):
                bound.checkpoint(claim, progress="verify")
            if hangup:
                send.close()
            with pytest.raises(assignment.Refused):
                if transition == "duplicate":
                    bound.checkpoint(claim, progress="again")
                elif transition == "checkpoint":
                    bound.checkpoint(claim, progress="")
                else:
                    getattr(bound, transition)(claim)
            assert assignment.accepts_job(root, repo, env, bound.job_address) == (not hangup)
            if hangup:
                assert status(claim)["status"] == "stopping"
            else:
                assert bound.claim == claim
            assert bound.stop() is proc
            exit_child(proc)
            assert bound.stop() is None
            assert status(claim)["status"] == "stopped"
    assert not list(repo.iterdir())


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("transition", ["checkpoint", "rotate", "finish"])
@pytest.mark.parametrize("loss", ["exit", "hangup", "none"])
def test_failed_entry_check_cannot_mask_child_or_terminal_loss(brief, terminal, host, transition, loss):
    from _assignment_child import exit_child, reserved
    from claude_session import gate, resolver
    from test_assignment_route import setup_repo

    repo, source = brief
    setup_repo(repo)
    send, tty = terminal
    root = resolver.state_dir(os.environ)
    with assignment.bind(repo, os.environ, host, source, terminal_fd=tty.fileno()) as bound:
        claim = bound.claim
        env = bound.job_environment(claim, os.environ)
        path = root / "assignments" / claim.assignment / "brief"
        original = path.read_bytes()
        with reserved(bound, claim) as (proc, channel):
            bound.acknowledge(claim, proc, channel)
            if transition == "rotate":
                bound.checkpoint(claim, progress="verify")
            if loss == "exit":
                exit_child(proc, 9)
            elif loss == "hangup":
                send.close()
            path.write_bytes(b"changed")
            with pytest.raises(assignment.Refused):
                if transition == "checkpoint":
                    bound.checkpoint(claim, progress="next")
                else:
                    getattr(bound, transition)(claim)
            path.write_bytes(original)
            if loss == "none":
                assert bound.claim == claim
                assert assignment.accepts_job(root, repo, env, bound.job_address)
            else:
                with pytest.raises(gate.GateError, match="private assignment"):
                    gate.enqueue(root, repo, ["fixture"], env, [], 60, "", "session", 1800000000)
                assert not gate.entries(root, strict=True)
                with pytest.raises(assignment.Refused):
                    _ = bound.claim
            if loss != "exit":
                assert bound.stop() is proc
                exit_child(proc)
            if loss == "none":
                assert bound.stop() is None
    assert bool(list((root / "assignments").glob("active-*"))) == (loss != "none")
