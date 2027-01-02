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


@pytest.mark.parametrize("host", ["claude", "codex", "agy", "auggie"])
@pytest.mark.parametrize("selector", ["--harness {}", "--harness={}", "--host {}", "--host={}"])
def test_run_selector(tmp_path, monkeypatch, capsys, host, selector):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path))
    argv = ["run", *selector.format(host).split(), "-n"]
    if host == "claude":
        argv.extend(["--", "first prompt"])
    assert cli.main(argv) == 0
    words = shlex.split(capsys.readouterr().out)
    if host in ("agy", "auggie"):
        assert words[:4] == ["agentik-harness", "session", "--driver", host]
    else:
        assert host in words


@pytest.mark.parametrize("flag", ["-h", "--help"])
def test_run_help_leads_with_harness(flag, capsys):
    with pytest.raises(SystemExit) as status:
        cli.main(["run", flag])
    assert status.value.code == 0
    help_text = " ".join(capsys.readouterr().out.split())
    assert "[--harness {claude,codex,agy,auggie}]" in help_text
    assert help_text.index("--harness") < help_text.index("--host")
    assert "default: claude" in help_text


@pytest.mark.parametrize("flag", ["--harness", "--host"])
@pytest.mark.parametrize("value,reason", [([], "expected one argument"),
                                         (["Codex"], "invalid choice")])
def test_run_invalid_selector(flag, value, reason, capsys):
    with pytest.raises(SystemExit) as status:
        cli.main(["run", "-n", flag, *value])
    assert status.value.code == 2
    error = capsys.readouterr().err
    assert "--harness" in error and reason in error


@pytest.mark.parametrize("options,expected", [
    (["--host", "agy", "--profile", "builder"], "--profile is unsupported for --harness agy"),
    (["--harness=auggie", "--style", "design"], "--style requires --harness codex or --harness agy"),
    (["--diagnose"], "--diagnose require --harness codex"),
    (["--harness", "claude", "--unattended"], "--unattended and --diagnose require --harness codex"),
])
def test_run_selector_errors(options, expected, capsys):
    with pytest.raises(SystemExit) as status:
        cli.main(["run", "-n", *options])
    assert status.value.code == 2
    assert expected in capsys.readouterr().err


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
    tail = ["--", "--model", "model name", "--plain", "--host=other", "--harness", "codex",
            "--host", "claude", "--harness=other"]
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


PROMPT = "Read the newest charter under history/sittings and act from its Next act."
START = "AGENTIK_START_PROMPT"
NOT_SENT = "run.prompt, which reads the newest charter there, is not sent"
NAMES_WORK = [
    ["mine"], ["--", "mine"], ["--model", "m", "mine"], ["-i", "mine"], ["--prompt-interactive=mine"],
    ["-p", "mine"], ["--print=mine"], ["--prompt", "mine"], ["-r", "id"], ["--resume=id"],
    ["--conversation", "id"], ["--conversation-id", "id"], ["--session-id", "id"], ["-c"],
    ["--continue"], ["-rid"], ["--help"]]
NAMES_NONE = [[], ["--model", "m"], ["--model=m", "--debug"], ["--add-dir", "/w"], ["--debug", "--"]]


@pytest.fixture
def place(tmp_path):
    """A repository with an empty home, stand-in hosts, and a harness that records its start."""
    repo, stubs, home = tmp_path / "repo", tmp_path / "stubs", tmp_path / "home"
    for folder in (repo, stubs, home):
        folder.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True, timeout=12)
    harness = stubs / "agentik-harness"
    harness.write_text(f"#!{sys.executable}\n" + """
import json, os, sys
with open(os.environ["HOME"] + "/call", "w") as out:
    json.dump([sys.argv[1:], os.environ.get("AGENTIK_START_PROMPT")], out)
""")
    for host in ("agy", "auggie"):
        (stubs / host).write_text("#!/bin/sh\nexit 42\n")
    for program in stubs.iterdir():
        program.chmod(0o755)
    env = dict(HOME=str(home), XDG_STATE_HOME=str(tmp_path / "state"),
               PATH=f"{stubs}{os.pathsep}/usr/bin:/bin", GIT_CEILING_DIRECTORIES=str(tmp_path))

    def configure(text):
        folder = repo / ".claude/agentik"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "config.yaml").write_text(f"session:\n  run:\n    prompt: {text}\n")

    def run(host, *options, **extra):
        """(exit, stdout, stderr, None or what the harness got), at a terminal."""
        tool = Path(cli.__file__).resolve().parents[1] / "agentik-session"
        master, slave = os.openpty()
        quiet = "-n" in options or "--preview" in options
        try:
            done = subprocess.run([sys.executable, str(tool), "run", "--harness", host, *options],
                                  cwd=repo, env=dict(env, **extra), stdin=slave,
                                  stdout=subprocess.PIPE if quiet else slave,
                                  stderr=subprocess.PIPE, text=True, timeout=30)
        finally:
            os.close(slave)
            os.close(master)
        call = home / "call"
        got = json.loads(call.read_text()) if call.exists() else None
        call.unlink(missing_ok=True)
        return done.returncode, done.stdout, done.stderr, got

    place = mock.Mock(repo=repo, run=run, configure=configure, sittings=repo / "history/sittings")
    place.sittings.mkdir(parents=True)
    return place


@pytest.mark.parametrize("host", ["agy", "auggie"])
def test_the_start_prompt_goes_to_the_harness_beside_its_arguments(place, host):
    """An older harness reads the arguments alone, so they stay as they were."""
    plain = ["session", "--driver", host, "--auto-rotate"]
    assert place.run(host, **{START: "the caller's"}) == (0, None, "", [plain, PROMPT])
    place.configure('"Go on."')
    assert place.run(host, "--", "--model", "m")[2:] == ("", [plain + ["--", "--model", "m"], "Go on."])


@pytest.mark.parametrize("host", ["agy", "auggie"])
def test_no_start_prompt_without_a_charter_folder(place, host):
    place.sittings.rmdir()
    plain = ["session", "--driver", host, "--auto-rotate"]
    rc, _, err, got = place.run(host, **{START: "the caller's"})
    assert rc == 0 and got == [plain, None]
    assert NOT_SENT in err and f"{host} starts with no first prompt" in err
    assert err.count("\n") == 1 and "claude" not in err and "restart" not in err
    assert place.run(host, "--", "mine") == (0, None, "", [plain + ["--", "mine"], None])


@pytest.mark.parametrize("host", ["agy", "auggie"])
@pytest.mark.parametrize("text,said", [
    ('""', "run.prompt is empty"), ('"-x"', "starts with a dash"), ('"a\\u0000b"', "NUL character")])
def test_a_refused_start_prompt_is_named_and_the_host_still_starts(place, host, text, said):
    place.configure(text)
    rc, _, err, got = place.run(host)
    assert rc == 0 and got == [["session", "--driver", host, "--auto-rotate"], None]
    assert said in err and f"{host} starts with no first prompt" in err and err.count("\n") == 1
    assert place.run(host, "--", "mine")[:3] == (0, None, "")


@pytest.mark.parametrize("host", ["agy", "auggie"])
def test_session_says_what_harness_places(host):
    """The same lines as in Harness's test of its own reading, in its test_session_loop.py."""
    for words in NAMES_WORK:
        assert not cli._harness_places(host, words), words
    for words in NAMES_NONE:
        assert cli._harness_places(host, words), words


def test_auggies_session_option_names_a_conversation_in_one_word_too():
    """The same lines again: agy has no such option."""
    for words in (["--session=/log"], ["--model", "m", "--session=/log"], ["--session", "/log"]):
        assert not cli._harness_places("auggie", words), words
    assert cli._harness_places("agy", ["--session=/log"])
    assert not cli._harness_places("agy", ["--session", "/log"])
    for host in ("agy", "auggie"):
        assert cli._harness_places(host, ["--model", "--session=/log"])


@pytest.mark.parametrize("host", ["agy", "auggie"])
def test_the_dry_run_shows_the_start_prompt_that_goes(place, host):
    start = ["agentik-harness", "session", "--driver", host, "--auto-rotate"]

    def dry(*options):
        rc, out, err, got = place.run(host, "-n", *options, **{START: "the caller's"})
        assert rc == 0 and got is None
        return shlex.split(out), err

    assert dry() == ([f"{START}={PROMPT}", *start], "")
    assert dry("--", "--model", "m") == ([f"{START}={PROMPT}", *start, "--", "--model", "m"], "")
    for own in NAMES_WORK:
        assert dry("--", *own)[0] == start + ["--", *own]
    place.configure('"-x"')
    words, err = dry()
    assert words == start and "starts with a dash" in err
    place.configure("null")
    place.sittings.rmdir()
    words, err = dry()
    assert words == start and NOT_SENT in err
    assert dry("--", "mine")[1] == ""


def test_a_styled_dry_run_says_the_prompt_goes_and_keeps_its_text_out(place):
    styled = ["-n", "--style", "design"]
    rc, out, err, _ = place.run("agy", *styled)
    assert rc == 0 and out.rstrip().endswith(" prompt=run.prompt") and PROMPT not in out + err
    assert "prompt=" not in place.run("agy", *styled, "--", "-i", "mine")[1]
    place.sittings.rmdir()
    _, out, err, _ = place.run("agy", *styled)
    assert "prompt=" not in out and NOT_SENT in err


@pytest.mark.parametrize("host", ["agy", "auggie"])
def test_preview_names_the_charter_where_the_prompt_goes(place, host):
    def look(rc=0):
        code, out, err, got = place.run(host, "--preview")
        assert (code, err, got) == (rc, "", None)
        return json.loads(out)

    empty = look()
    assert empty["source"] == "charter" and empty["charter"] is None
    assert "No charter found" in empty["next"] and empty["blockers"] == []
    note = place.sittings / "2026-12-01-1.md"
    note.write_text("# Sitting 2026-12-01-1: demo, preview\n"
                    "| goal | check |\n| budget | 1 |\n| pin | here |\n"
                    "| window | 100 |\n| agents | one |\n"
                    "## Done-ness\n## Handover\n## Next act\nRESPAWN: check output\n")
    sent = look()
    assert sent["source"] == "charter" and Path(sent["charter"]) == note.resolve()
    assert sent["readiness"] == "unknown" and sent["rotation"] == "delegated"
    assert sent["profile"] is None and sent["next"].startswith("Check the installed Harness driver")
    place.configure('"-x"')
    refused = look()
    assert refused["source"] == "driver" and refused["charter"] is None
    assert refused.keys() == sent.keys()
    place.configure("null")
    note.unlink()
    place.sittings.rmdir()
    assert look()["source"] == "driver"
