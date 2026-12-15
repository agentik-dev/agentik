"""Packet ux3-run-starter: setup asks once for the restart loop (R1), `run` under starter says
what is missing (R2), `run --profile` (R3), and a starter chain is told nothing of the loop
(R4). Every test runs under its own temp home, state root and repo (the made-up `crate` and
`fresh`); none reads the live state or home, and none starts `claude`: a stub on PATH,
`--dry-run`, or the launcher's TTY refusal.
"""
import builtins
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from claude_session import chain, cli, hooks, resolver

ROOT = Path(__file__).resolve().parents[1]
QUESTION = "Restart from a written plan instead of compacting?"
BARE = "/usr/bin:/bin"


# ---- R1: setup asks once ------------------------------------------------------------------

@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    for k in ("CLAUDE_CONFIG_DIR", "CLAUDE_SESSION_PROFILE", "CLAUDE_SESSION_CHAIN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    return h


def _user(home):
    return home / ".claude" / "agentik" / "profiles.yaml"


def _setup(monkeypatch, *argv, tty=True, answer=None):
    """`setup` in process: `answer` is what the terminal types (None: input must not run)."""
    asked = []

    def typed(prompt=""):
        asked.append(prompt)
        if answer is None:
            raise AssertionError("setup asked")
        return answer
    monkeypatch.setattr(chain, "on_tty", lambda: tty)
    monkeypatch.setattr(builtins, "input", typed)
    rc = cli.main(["setup", *argv])
    return rc, asked


def test_r1_yes_writes_frontier_into_the_user_file(home, monkeypatch, capsys):
    rc, asked = _setup(monkeypatch, answer="y")
    assert rc == 0 and len(asked) == 1 and QUESTION in asked[0]
    assert resolver.user_profile(dict(os.environ)) == "frontier"
    assert "frontier" in capsys.readouterr().out


def test_r1_yes_keeps_every_other_line(home, monkeypatch):
    _user(home).parent.mkdir(parents=True)
    _user(home).write_text("# mine\ntiers:\n  build: {model: \"opus\"}\ndefaults:\n"
                           "  admission: {window: 5h}\n")
    assert _setup(monkeypatch, answer="yes")[0] == 0
    text = _user(home).read_text()
    assert text.startswith("# mine\ntiers:\n  build: {model: \"opus\"}\ndefaults:\n")
    assert "  admission: {window: 5h}\n" in text
    assert resolver.user_profile(dict(os.environ)) == "frontier"


def test_r1_no_writes_nothing_in_the_user_file(home, monkeypatch, capsys):
    rc, asked = _setup(monkeypatch, answer="n")
    assert rc == 0 and len(asked) == 1
    assert not _user(home).exists()
    assert "starter" in capsys.readouterr().out


@pytest.mark.parametrize("first", ["y", "n", ""])
def test_r1_a_second_setup_does_not_ask(home, monkeypatch, capsys, first):
    _setup(monkeypatch, answer=first)
    before = _user(home).read_text() if _user(home).exists() else None
    rc, asked = _setup(monkeypatch, answer=None)
    assert rc == 0 and asked == []
    assert (_user(home).read_text() if _user(home).exists() else None) == before


def test_r1_off_a_terminal_prints_the_how_to_and_asks_nothing(home, monkeypatch, capsys):
    rc, asked = _setup(monkeypatch, tty=False)
    out = capsys.readouterr().out
    assert rc == 0 and asked == []
    assert len(out.strip().splitlines()) == 1, out
    assert QUESTION in out and "agentik session setup --yes" in out
    assert not _user(home).exists()
    rc, asked = _setup(monkeypatch, tty=True, answer="n")    # the how-to is no answer
    assert asked


def test_r1_the_flags_answer_off_a_terminal(home, monkeypatch):
    assert _setup(monkeypatch, "--yes", tty=False)[0] == 0
    assert resolver.user_profile(dict(os.environ)) == "frontier"
    assert _setup(monkeypatch, tty=True)[1] == []


def test_r1_a_user_file_that_names_a_profile_is_not_asked(home, monkeypatch):
    _user(home).parent.mkdir(parents=True)
    _user(home).write_text("defaults:\n  profile: balanced\n")
    rc, asked = _setup(monkeypatch, answer=None)
    assert rc == 0 and asked == []
    assert _user(home).read_text() == "defaults:\n  profile: balanced\n"


def test_r1_yes_replaces_a_named_starter(home, monkeypatch):
    _user(home).parent.mkdir(parents=True)
    _user(home).write_text("defaults:\n  profile: starter\n  burst: {line: 0.5}\n")
    assert _setup(monkeypatch, "--yes", tty=False)[0] == 0
    assert _user(home).read_text() == "defaults:\n  profile: frontier\n  burst: {line: 0.5}\n"


# ---- R2 to R4: `run` ----------------------------------------------------------------------

@pytest.fixture
def box(tmp_path):
    """A temp home and state root, a stub `claude` first on PATH, and three folders: `crate`
    (a git repo with history/sittings/), `fresh` (a git repo without) and `loose` (no repo)."""
    home, stubs = tmp_path / "home", tmp_path / "stubs"
    stubs.mkdir()
    home.mkdir()
    (stubs / "claude").write_text("#!/bin/sh\nexit 0\n")
    (stubs / "claude").chmod(0o755)
    crate, fresh, loose = tmp_path / "crate", tmp_path / "fresh", tmp_path / "loose"
    for d in (crate, fresh, loose):
        d.mkdir()
    for d in (crate, fresh):
        subprocess.run(["git", "init", "-q", str(d)], check=True, capture_output=True)
    (crate / "history" / "sittings").mkdir(parents=True)
    env = {"HOME": str(home), "XDG_STATE_HOME": str(tmp_path / "state"),
           "PATH": f"{stubs}{os.pathsep}{BARE}", "PYTHONPATH": str(ROOT / "plugin" / "lib") + os.pathsep + str(ROOT / "plugin" / "lib" / "_vendor"),
           "PYTHONDONTWRITEBYTECODE": "1", "GIT_CEILING_DIRECTORIES": str(tmp_path)}
    return {"env": env, "crate": crate, "fresh": fresh, "loose": loose, "home": home,
            "tmp": tmp_path}


def _run(box, cwd, *argv, **extra):
    p = subprocess.run([sys.executable, "-m", "claude_session", *argv], cwd=cwd,
                       env={**box["env"], **extra}, capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    return p.returncode, p.stdout, p.stderr


def _names(out):
    """The dry run's env assignments, as a dict."""
    words, names = shlex.split(out.strip().splitlines()[-1]), {}
    while words and "=" in words[0] and not words[0].startswith("/"):
        k, v = words.pop(0).split("=", 1)
        names[k] = v
    return names


def _said_starter(err, box):
    assert "starter" in err and "never restarts" in err, err
    lines = [ln.strip() for ln in err.strip().splitlines()]
    assert "agentik session setup" in lines, err                  # the setup line
    user = str(box["home"] / ".claude" / "agentik" / "profiles.yaml")
    at = next(i for i, ln in enumerate(lines) if user in ln)       # ux3-starter-edges R1
    tail = ([] if "change" in lines[at] else ["defaults:"]) + ["profile: frontier"]
    assert "defaults:" in lines[at] and lines[at + 1:] == tail, err   # its fix round F1
    assert "charter open" not in err and "no agentik setup here" not in err


@pytest.mark.parametrize("where", ["fresh", "loose"])
@pytest.mark.parametrize("dry", [[], ["-n"]])
def test_r2_a_bare_run_under_starter_says_what_is_missing(box, where, dry):
    rc, out, err = _run(box, box[where], "run", *dry)
    assert rc == 2 and out == "", (out, err)
    _said_starter(err, box)


@pytest.mark.parametrize("named", ["user", "env"])
def test_r2_starter_named_is_starter_in_a_set_up_repo_too(box, named):
    extra = {}
    if named == "user":
        (box["home"] / ".claude" / "agentik").mkdir(parents=True)
        (box["home"] / ".claude" / "agentik" / "profiles.yaml").write_text(
            "defaults:\n  profile: starter\n")
    else:
        extra["CLAUDE_SESSION_PROFILE"] = "starter"
    rc, out, err = _run(box, box["crate"], "run", "-n", **extra)
    assert rc == 2 and out == "", (out, err)
    _said_starter(err, box)


def test_r2_a_set_up_repo_with_nothing_named_keeps_its_chain(box):
    rc, out, err = _run(box, box["crate"], "run", "-n")
    assert rc == 0 and "starter" not in err, err


def test_r2_a_user_file_naming_frontier_is_not_refused_in_a_fresh_repo(box):
    (box["home"] / ".claude" / "agentik").mkdir(parents=True)
    (box["home"] / ".claude" / "agentik" / "profiles.yaml").write_text(
        "defaults:\n  profile: frontier\n")
    rc, out, err = _run(box, box["fresh"], "run", "-n")
    assert rc == 0 and "starter" not in err, err


def test_r2_a_starter_chain_warns_once(box, monkeypatch):
    rc, out, err = _run(box, box["fresh"], "run", "-n", "--", "do X")
    assert rc == 0, err
    warned = [ln for ln in err.splitlines() if "starter" in ln]
    assert len(warned) == 1 and warned[0].startswith("warning:"), err
    assert "never restarts" in warned[0] and "agentik session setup" in warned[0]
    # the launch hands the chain the warning once, said at its start and never at a restart
    seen = []

    class Held:
        def __init__(self, *a, **kw):
            seen.append(list(kw.get("warnings") or []))

        def run(self):
            return 0
    for k, v in box["env"].items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("CLAUDE_SESSION_PROFILE", raising=False)
    monkeypatch.chdir(box["fresh"])
    monkeypatch.setattr(chain, "on_tty", lambda: True)
    monkeypatch.setattr(chain, "Chain", Held)
    assert cli.main(["run", "--", "do X"]) == 0
    assert len(seen) == 1 and [w for w in seen[0] if "starter" in w] == [warned[0]]


def test_r3_run_profile_starts_under_the_name_given(box):
    rc, out, err = _run(box, box["fresh"], "run", "-n", "--profile", "frontier")
    assert rc == 0, err
    names = _names(out)
    assert names.get("CLAUDE_SESSION_PROFILE") == "frontier", out
    assert names.get("CLAUDE_SESSION_CHAIN") == "fresh-frontier", out
    assert "starter" not in err


def test_r3_an_unknown_profile_is_refused(box):
    rc, out, err = _run(box, box["fresh"], "run", "-n", "--profile", "nosuch")
    assert rc == 2 and out == "" and "nosuch" in err, err


def test_r3_the_restart_line_carries_the_profile_as_a_flag():
    env = {"CLAUDE_SESSION_PROFILE": "frontier"}
    assert chain.start_line(["agentik", "session", "run", "--chain", "c1", "--", "x"], env) \
        == "agentik session run --profile frontier --chain c1 -- x"
    assert chain.start_line(["agentik", "session", "run", "--profile", "frontier", "--", "x"],
                            env) == "agentik session run --profile frontier -- x"
    assert chain.start_line(["agentik", "session", "run", "--", "--profile", "y"], env) \
        == "agentik session run --profile frontier -- --profile y"
    assert chain.start_line(["agentik", "session", "security-review"], env) \
        == "CLAUDE_SESSION_PROFILE=frontier agentik session security-review"
    assert chain.start_line(["agentik", "session", "run"], {}) == "agentik session run"


PRIORITY = re.compile(r"\bS[1-4]\b|priority")
PACING = re.compile(r"pacing|fill off|wake|cache 1h|cache 5m")


def test_r4_a_starter_chain_s_session_is_told_nothing_of_the_loop(box):
    rc, out, err = _run(box, box["fresh"], "run", "-n", "--", "do X")
    assert rc == 0, err
    env = {"HOME": box["env"]["HOME"], "XDG_STATE_HOME": box["env"]["XDG_STATE_HOME"],
           **_names(out)}
    assert env.get("CLAUDE_SESSION_CHAIN"), out
    got = hooks.session_start({"session_id": "ux3-sess-0000-1111", "cwd": str(box["fresh"])},
                              env)
    ctx = got["hookSpecificOutput"]["additionalContext"]
    assert "profile 'starter'" in ctx, ctx
    assert "charter" not in ctx.lower() and "respawn" not in ctx.lower(), ctx
    assert not PRIORITY.search(ctx) and not PACING.search(ctx), ctx


# ---- review 1's B1: the printed line starts the same chain ---------------------------------

def _stopped(capsys):
    """The chain's name and its "to start it again" line, from what the launcher said."""
    out = capsys.readouterr()
    lines = (out.out + out.err).splitlines()
    at = next(i for i, ln in enumerate(lines) if "to start it again:" in ln)
    return lines[at].split(":", 1)[0], lines[at + 1]


@pytest.mark.parametrize("named", [{}, {"CLAUDE_SESSION_PROFILE": "starter"},
                                   {"--profile": "starter"}])
def test_b1_the_printed_line_starts_the_same_chain(box, monkeypatch, capsys, named):
    for k, v in box["env"].items():
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(box["fresh"])
    monkeypatch.setattr(chain, "on_tty", lambda: True)
    flag = ["--profile", named["--profile"]] if "--profile" in named else []

    def launch(argv, env):
        monkeypatch.delenv("CLAUDE_SESSION_PROFILE", raising=False)   # a fresh shell
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        cli.main(argv)
        return _stopped(capsys)
    first, line = launch(["run", *flag, "--", "do X"],
                         {k: v for k, v in named.items() if not k.startswith("-")})
    assert ("--profile" in line) == bool(named), line
    state = resolver.state_dir(dict(os.environ))      # a rejoin's fresh start reads it too
    assert chain.saved_start(state, first).get("profile_resolved", False) is not bool(named)
    words = shlex.split(line)
    assert words[:3] == ["agentik", "session", "run"], line
    again, _ = launch(words[2:], {})
    assert again == first, (first, line)
    assert sorted(chain.chain_names(state)) == [first]
