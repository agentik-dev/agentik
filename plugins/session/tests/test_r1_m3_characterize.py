"""r1-m3-chain-args M3-R0: what chain's process layer does, pinned before it moves.

Every name is called through `chain`, so these tests hold unchanged when the bodies
move into the runner core and `chain` re-exports them. Children are `/bin/sleep`, run
for at most a few seconds; no test reads the account's state or a terminal.
"""

import os
import signal
import subprocess
import time
import uuid

import pytest

from claude_session import chain


@pytest.mark.parametrize("rc,want", [(0, 0), (3, 3), (-9, 137), (-15, 143)])
def test_status_reads_a_signal_as_the_shell_does(rc, want):
    assert chain._status(rc) == want


@pytest.mark.parametrize("ttys,want", [({0, 1}, True), ({0}, False), ({1}, False),
                                       (set(), False)])
def test_on_tty_wants_stdin_and_stdout(monkeypatch, ttys, want):
    monkeypatch.setattr(os, "isatty", lambda fd: fd in ttys)
    assert chain.on_tty() is want


def test_lstart_reads_this_process_and_none_for_no_process():
    started = chain._lstart(os.getpid())
    assert isinstance(started, float)
    assert time.time() - 86400 * 365 < started <= time.time() + 1
    assert chain._lstart(2 ** 30) is None


def test_clock_uuid_and_environ():
    fx = chain.Effects()
    assert abs(fx.now() - time.time()) < 5
    a = fx.monotonic()
    fx.sleep(0.01)
    assert fx.monotonic() >= a + 0.005
    u = fx.uuid()
    assert str(uuid.UUID(u)) == u and fx.uuid() != u
    env = fx.environ()
    assert env == dict(os.environ) and env is not os.environ
    env["R1_M3_PROBE"] = "x"
    assert "R1_M3_PROBE" not in os.environ


def test_spawn_and_wait_on_a_short_child():
    fx = chain.Effects()
    proc = fx.spawn(("/bin/sleep", "0.1"), dict(os.environ))
    assert isinstance(proc, subprocess.Popen)
    assert fx.wait(proc, 10) == 0


def test_wait_past_its_timeout_is_none_and_send_stops_the_child():
    fx = chain.Effects()
    proc = fx.spawn(["/bin/sleep", "30"], dict(os.environ))
    try:
        assert fx.wait(proc, 0.1) is None
        fx.send(proc, signal.SIGTERM)
        assert chain._status(fx.wait(proc, 10)) == 143
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def test_send_to_a_reaped_child_is_quiet():
    fx = chain.Effects()
    proc = fx.spawn(["/bin/sleep", "0"], dict(os.environ))
    assert fx.wait(proc, 10) == 0
    fx.send(proc, 0)            # signal 0: no process is touched if the id was reused


def test_say_writes_one_line_to_stderr(capsys):
    chain.Effects().say("one line")
    out, err = capsys.readouterr()
    assert (out, err) == ("", "one line\n")


def test_tty_save_off_a_terminal_is_none_and_restore_of_none_returns():
    fx = chain.Effects()
    saved = os.dup(0)
    null = os.open(os.devnull, os.O_RDONLY)
    try:
        os.dup2(null, 0)
        assert fx.tty_save() is None
        assert fx.tty_restore(None) is None
    finally:
        os.dup2(saved, 0)
        os.close(saved)
        os.close(null)
