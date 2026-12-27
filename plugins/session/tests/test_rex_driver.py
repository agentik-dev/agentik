"""Direct Codex driver starts use a finite PTY, stub host and recording shell."""
import json
import os
import pty
import select
import signal
import sys
import time

import pytest

from claude_session import chain, cli, codex_chain
from test_codex_chain import _starts, box  # noqa: F401


def _terminal_run(argv, env):
    """Drain both terminal streams while the foreground process runs."""
    pid, master = pty.fork()
    if pid == 0:
        try:
            os.execve(sys.executable, argv, env)
        finally:
            os._exit(1)
    output = bytearray()
    try:
        end = time.monotonic() + 17
        while time.monotonic() < end:
            done, status = os.waitpid(pid, os.WNOHANG)
            if done:
                return os.waitstatus_to_exitcode(status), bytes(output[-600:])
            if select.select([master], [], [], 0.05)[0]:
                try:
                    output.extend(os.read(master, 4096))
                except OSError:  # Linux PTY EOF
                    pass
        os.kill(pid, signal.SIGKILL)
        pytest.fail(f"driver timed out: {bytes(output[-600:])!r}")
    finally:
        os.close(master)


@pytest.mark.parametrize("plan,driver,expected", [
    ("respawn,quit", True, 42), ("crash", True, 42), ("quit", False, 0),
])
def test_foreground_return(box, plan, driver, expected):
    shell = box["stubs"] / "test shell"
    shell.write_text(f"#!{sys.executable}\n" + """
import json, os, sys
with open("shell.log", "a") as log:
    print(json.dumps([sys.argv[1:], os.getcwd(), os.environ.get("CLAUDE_SESSION_PROFILE"),
                      os.environ.get("AGENTIK_CHAIN"), os.environ["ORIGINAL"]]), file=log)
sys.exit(42)
""")
    shell.chmod(0o755)
    env = dict(box["env"], TERM_PROGRAM="rex", SHELL=str(shell), ORIGINAL="keep",
               STUB_PLAN=plan, STUB_WAIT="12")
    (box["crate"] / "history/sittings").mkdir(parents=True)
    args = ["run", "--harness", "codex", "--profile", "frontier", "--floor", "0", "--settle", "0"]
    if driver:
        args.append("--rex-driver")
    code, output = _terminal_run([sys.executable, "-m", "claude_session", *args], env)
    assert code == expected, output
    log = box["crate"] / "shell.log"
    if expected == 42:
        assert json.loads(log.read_text()) == [["-i"], os.getcwd(), None, None, "keep"]
    else:
        assert not log.exists()
    starts = _starts(box["log"].read_text().splitlines())
    assert len(starts) == len(plan.split(",")) and all("--rex-driver" not in x for x in starts)


@pytest.mark.parametrize("args,env", [
    (["--dry-run"], {}), (["--diagnose"], {}), (["--unattended"], {}),
    (["--profile", "builder"], {}), (["--no-input"], {}), ([], {"AGENTIK_ROLE": "worker"}),
    ([], {"RELAY_ROW": "example"}), ([], {"AGENTIK_SESSION_MODE": "print"}),
])
def test_no_shell_for_non_driver(box, monkeypatch, args, env):
    monkeypatch.setattr(os, "environ", dict(box["env"], SHELL="/fake", **env))
    monkeypatch.setattr(chain, "on_tty", lambda: True)
    monkeypatch.setattr(os, "tcgetpgrp", lambda fd: os.getpgrp())
    monkeypatch.setattr(os, "isatty", lambda fd: True)

    def finish(self):
        self.child_exited = True
        return 0

    monkeypatch.setattr(codex_chain.Chain, "run", finish)
    monkeypatch.setattr(os, "execve", lambda *a: pytest.fail("unexpected shell"))
    cli.main(["run", "--host", "codex", "--rex-driver", *args])


def test_driver_requires_foreground_codex(box, monkeypatch, capsys):
    monkeypatch.setattr(os, "environ", dict(box["env"], SHELL="/fake"))
    monkeypatch.setattr(chain, "on_tty", lambda: False)
    monkeypatch.setattr(os, "execve", lambda *a: pytest.fail("unexpected shell"))
    for host, reason in [("codex", "terminal"), ("agy", "--harness codex")]:
        with pytest.raises(SystemExit) as exc:
            cli.main(["run", "--harness", host, "--rex-driver"])
        assert exc.value.code == 2 and reason in capsys.readouterr().err
    assert not box["log"].exists()


@pytest.mark.parametrize("forwarded,rc,code", [
    (signal.SIGHUP, 0, 0), (signal.SIGTERM, 0, 0), (None, -signal.SIGTERM, 143),
])
def test_terminated_chain_starts_no_shell(box, monkeypatch, forwarded, rc, code):
    monkeypatch.setattr(os, "environ", dict(box["env"], SHELL="/fake"))
    monkeypatch.setattr(chain, "on_tty", lambda: True)
    monkeypatch.setattr(cli, "_rex_foreground", lambda: True)
    monkeypatch.setattr(os, "execve", lambda *a: pytest.fail("unexpected shell"))
    monkeypatch.setattr(codex_chain.Effects, "spawn", lambda *a: object())

    def watch(self, *args):
        if forwarded:
            self.got.append(forwarded)
        return rc, "signal" if forwarded else None, None, None

    monkeypatch.setattr(codex_chain.Chain, "_watch", watch)
    assert cli.main(["run", "--host", "codex", "--rex-driver"]) == code


@pytest.mark.parametrize("late", [signal.SIGTERM, signal.SIGHUP])
def test_late_signal_during_stop_suppresses_shell(box, monkeypatch, late):
    monkeypatch.setattr(os, "environ", dict(box["env"], SHELL="/fake"))
    monkeypatch.setattr(chain, "on_tty", lambda: True)
    monkeypatch.setattr(cli, "_rex_foreground", lambda: True)
    monkeypatch.setattr(os, "execve", lambda *a: pytest.fail("unexpected shell"))
    monkeypatch.setattr(codex_chain.Effects, "spawn", lambda *a: object())
    monkeypatch.setattr(codex_chain.Chain, "_watch", lambda *a: (3, None, None, None))
    original = signal.getsignal(late)
    caught = []

    def append(self, state, entry):
        handler = signal.getsignal(late)
        assert handler is not original and entry["kind"] == "stop"
        handler(late, None)
        caught.append(late)

    monkeypatch.setattr(codex_chain.Effects, "append", append)
    assert cli.main(["run", "--host", "codex", "--rex-driver"]) == 3
    assert caught == [late] and signal.getsignal(late) is original


@pytest.mark.parametrize("options", [
    ["--rex", "--", "--rex-driver"], ["--rex-driver", "--rex-driver"],
    ["--rex-driver", "--rex"], ["--rex", "--rex-driver"],
])
def test_driver_flag_requires_one_exact_session_option(box, monkeypatch, options):
    monkeypatch.setattr(os, "environ", dict(box["env"]))
    monkeypatch.setattr(chain, "on_tty", lambda: True)
    monkeypatch.setattr(codex_chain.Chain, "run", lambda self: pytest.fail("unexpected launch"))
    with pytest.raises(SystemExit) as exc:
        cli.main(["run", "--host", "codex", *options])
    assert exc.value.code == 2


@pytest.mark.parametrize("driver", [[], ["--rex-driver"]])
def test_native_driver_argument_survives_restart(box, monkeypatch, driver):
    monkeypatch.setattr(os, "environ", dict(box["env"]))
    monkeypatch.setattr(chain, "on_tty", lambda: True)
    root = ["run", "--host", "codex"]
    native = ["--rex-driver", "--rex", "--", "two words"]

    def check(self):
        assert self.argv == ["agentik", "session", *root, "--", *native]
        assert self.args == native
        return 0

    monkeypatch.setattr(codex_chain.Chain, "run", check)
    assert cli.main([*root, *driver, "--", *native]) == 0
