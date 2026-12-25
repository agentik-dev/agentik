"""The session launcher hands the terminal to exactly one harness process."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
from unittest import mock

import pytest

from claude_session import cli


@pytest.mark.parametrize("host", ["agy", "auggie"])
@pytest.mark.parametrize("chartered", [False, True])
def test_harness_dispatch(tmp_path, host, chartered):
    if chartered:
        folder = tmp_path / "history/sittings"
        folder.mkdir(parents=True)
        (folder / "2026-01-01-1.md").write_text("## Next act\nWait.\n")
    harness = tmp_path / "agentik-harness"
    harness.write_text(f"#!{sys.executable}\n" + """
import json, os, sys
with open("calls", "a") as out:
    print(json.dumps([os.getpid(), os.ttyname(0), os.ttyname(1), os.getcwd(),
                      os.environ["AGENTIK_DRIVER"], sys.argv[1:]]), file=out)
sys.exit(13)
""")
    harness.chmod(0o755)
    binary = tmp_path / host
    binary.write_text("#!/bin/sh\nexit 42\n")
    binary.chmod(0o755)
    env = dict(HOME=str(tmp_path), PATH=str(tmp_path), AGENTIK_DRIVER="claude")
    tool = Path(cli.__file__).resolve().parents[1] / "agentik-session"
    command = [sys.executable, str(tool), "run", "--host", host, "--cap", "5", "--settle", "7"]
    tail = ["--", "--model", "model name", "--plain", "--host=other"]
    expected = ["session", "--driver", host, "--auto-rotate", "--max-rotations", "5",
                "--quiet-seconds", "7"] + tail
    dry = subprocess.run(command + ["-n"] + tail, text=True, env=env, cwd=tmp_path,
                         capture_output=True, timeout=12)
    assert dry.returncode == 0, dry.stderr
    assert shlex.split(dry.stdout)[1:] == expected
    assert not (tmp_path / "calls").exists()
    master, slave = os.openpty()
    try:
        with subprocess.Popen(command + tail, cwd=tmp_path, env=env, stdin=slave, stdout=slave,
                              stderr=subprocess.PIPE, text=True) as process:
            _, error = process.communicate(timeout=12)
            assert process.returncode == 13, error
        assert json.loads((tmp_path / "calls").read_text()) == [
            process.pid, os.ttyname(slave), os.ttyname(slave), str(tmp_path.resolve()), host, expected]
    finally:
        os.close(slave)
        os.close(master)


@pytest.mark.parametrize("host", ["agy", "auggie"])
def test_harness_refusals(tmp_path, host, capsys):
    with mock.patch.dict(os.environ, {"HOME": str(tmp_path), "PATH": str(tmp_path)}, clear=True), \
            mock.patch("claude_session.chain.on_tty", return_value=True), \
            mock.patch("os.execve") as execute:
        def refused(why, *options):
            with pytest.raises(SystemExit) as status:
                cli.main(["run", "--host", host, *options])
            assert status.value.code == 2
            assert why in capsys.readouterr().err
            execute.assert_not_called()

        for flag in ("--chain", "--floor", "--profile"):
            refused(flag, flag, "1")
        for flag in ("--rejoin", "--unattended", "--diagnose"):
            refused(flag, flag)
        with mock.patch.dict(os.environ, {"AGENTIK_LAUNCH_ID": "nested"}):
            refused("plain terminal")
        refused("agentik-harness")
        (tmp_path / "agentik-harness").touch(mode=0o755)
        refused(host)


@pytest.mark.parametrize("host", [None, "claude", "codex"])
def test_other_hosts_keep_their_launchers(host):
    with mock.patch.object(cli, "_run_codex", return_value=9), \
            mock.patch.object(cli, "run_starter", side_effect=RuntimeError("Claude")):
        argv = ["run", "-n"] + (["--host", host] if host else [])
        if host == "codex":
            assert cli.main(argv) == 9
        else:
            with pytest.raises(RuntimeError, match="Claude"):
                cli.main(argv)
