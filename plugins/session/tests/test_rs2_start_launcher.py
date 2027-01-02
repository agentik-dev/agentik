"""Packet rs2-start-launcher: `agentik session start` under the launcher. The chain runs on
test_chain's fake effects and a start with no launcher ends in a captured exec, so no test
starts claude. One section for each acceptance line."""
import fcntl
import io
import os
import shlex
import signal
import subprocess
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import pytest

from agentik_core import checkout_writer
from agentik_runner import launch
from claude_session import chain, cli, resolver, security, sessionconfig
from test_chain import OPUS, _fx, _state, end, fake, meter_says, respawn_seq, touch  # noqa: F401

PROMPT = "Read the newest charter under history/sittings and act from its Next act."
FIRST = "do the first thing"
TWO = ("orchestrator", "orchestrator-opus")
DEPTH, PROFILE, CHAIN = "CLAUDE_SESSION_DEPTH", "CLAUDE_SESSION_PROFILE", "CLAUDE_SESSION_CHAIN"
SUPERVISOR = chain.Chain                    # the class itself, which `desk` wraps
SIGNALS = (signal.SIGINT, signal.SIGQUIT, signal.SIGHUP, signal.SIGTERM)


@pytest.fixture
def desk(fake, monkeypatch):                                                  # noqa: F811
    """A person's terminal: the fake `claude` first on PATH, exec captured, no chain yet."""
    for k in ("RELAY_ROW", "CLAUDE_SESSION_HELPER", DEPTH, PROFILE, CHAIN, "CLAUDECODE"):
        monkeypatch.setenv(k, "x")                  # so that a name the verb sets is undone
        monkeypatch.delenv(k)
    # every plugin a profile names resolves, so a start of one prints no warning of its own
    monkeypatch.setattr(launch, "resolve_plugin", lambda name: fake.bin / name)
    fake.execs, fake.tty, fake.chains = [], True, []
    monkeypatch.setattr(launch.os, "execvpe",
                        lambda prog, argv, env: fake.execs.append((prog, argv, dict(env))))
    monkeypatch.setattr(chain, "on_tty", lambda: fake.tty)
    real = chain.Chain

    def build(*a, **kw):
        assert fake.fx is not None, "a chain was started"
        fake.chains.append(real(*a, **kw))
        return fake.chains[-1]
    fake.fx = None
    monkeypatch.setattr(chain, "Chain", build)

    def plans(*p):
        fake.fx = _fx(monkeypatch, list(p))
        monkeypatch.setattr(chain, "Effects", lambda: fake.fx)
        return fake.fx
    fake.plans = plans
    return fake


def _start(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            rc = cli.main(["start", *argv])
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else 1
    return rc, out.getvalue(), err.getvalue()


def _built(name, *extra):
    """What launch.build makes of the profile, as `start` asks for it at the pin."""
    cfg = sessionconfig.from_profile(name, os.getcwd(), os.environ)
    if any(a == "--model" or a.startswith("--model=") for a in extra):
        cfg.model = cfg.effort = None
    return launch.build(cfg, list(extra))


def _close(f, *before):
    return list(before) + respawn_seq(f.charter) + [end(7200)]


def _tree(root):
    return {str(p.relative_to(root)): (p.stat().st_mtime_ns, p.read_bytes() if p.is_file()
                                       else None) for p in sorted(Path(root).rglob("*"))}


# ---- A1: the first start ---------------------------------------------------------------------

@pytest.mark.parametrize("name", [*TWO, "frontier", "mine"])
def test_a1_the_first_start_is_launch_s_under_a_chain(desk, temp_state_roots, monkeypatch, name):
    (temp_state_roots / ".claude" / "agentik" / "profiles.yaml").write_text(
        "profiles:\n  mine:\n    charter: {required: true}\n")
    monkeypatch.setenv("CLAUDE_SESSION_MAX_TURNS", "99")     # a parent's: scrubbed, then laid over
    monkeypatch.setenv(PROFILE, "builder")                   # the profile started wins
    monkeypatch.setenv(DEPTH, "0")
    want = _built(name, FIRST)
    fx = desk.plans([end(1, 3)])
    rc, out, err = _start(name, "--max-turns", "5", "--", FIRST)
    assert (rc, out, err, desk.execs) == (3, "", "", [])      # Chain.run()'s code, and no word
    (p,) = fx.procs
    assert p.argv[:2] == [want.program, "--session-id"]
    assert p.argv[3:] == [*want.argv, "--max-turns", "5"]
    assert want.env["CLAUDE_SESSION_CONFIG"] == name and want.env["CLAUDE_CODE_SUBAGENT_MODEL"]
    named = {**want.env, PROFILE: name, CHAIN: f"work-{name}", "CLAUDE_SESSION_MAX_TURNS": "5"}
    assert {k: p.env.get(k) for k in named} == named
    assert DEPTH not in p.env and "RELAY_ROW" not in p.env
    assert sessionconfig.last_started() == name


def test_a1_no_ceiling_of_a_parent_reaches_the_child(desk, monkeypatch):
    monkeypatch.setenv("CLAUDE_SESSION_MAX_TURNS", "99")
    fx = desk.plans([end(1)])
    assert _start("frontier")[0] == 0
    assert "CLAUDE_SESSION_MAX_TURNS" not in fx.procs[0].env
    assert fx.procs[0].argv[3:] == _built("frontier").argv    # no prompt, as at the pin


def test_a1_names_are_laid_over_but_never_the_chain_s_own(desk):
    fx = desk.plans([end(1)])
    c = chain.Chain("c1", ["go"], _state(), fx, {}, names={"CLAUDE_PID": "7", CHAIN: "other"})
    assert c.run() == 0
    assert fx.procs[0].env["CLAUDE_PID"] == "7" and fx.procs[0].env[CHAIN] == "c1"


# ---- A2: a restart ---------------------------------------------------------------------------

QUOTED = "it's \"one\" first thing"
GIVEN = {                           # what is typed after --, and what of it a restart sends
    "no-prompt": ([], []),
    "list-last": (["--add-dir", "a", "b"], ["--add-dir", "a", "b"]),
    "prompt-then-list": ([FIRST, "--add-dir", "a", "b"], ["--add-dir", "a", "b"]),
    "prompt-before-an-option": ([FIRST, "--effort", "low"], ["--effort", "low"]),
    "quoted": (["--verbose", QUOTED], ["--verbose"]),
    "two-words": (["--add-dir=a", FIRST, "--model", "opus", QUOTED],
                  ["--add-dir=a", "--model", "opus"]),
}


@pytest.mark.parametrize("turns", [[], ["--max-turns", "5"]], ids=["", "max-turns"])
@pytest.mark.parametrize("case", sorted(GIVEN))
def test_a2_a_restart_sends_run_prompt_and_the_same_options(desk, case, turns):
    given, kept = GIVEN[case]
    cfg_own = _built("orchestrator-opus", *given).argv
    own = cfg_own[:len(cfg_own) - len(given)]
    if "--effort" in given:                        # the line's effort wins over the profile's
        i = own.index("--effort")
        own = own[:i] + own[i + 2:]
    fx = desk.plans(_close(desk), _close(desk), [end(1)])
    rc, out, err = _start("orchestrator-opus", *turns, *(["--", *given] if given else []))
    assert rc == 0 and len(fx.procs) == 3 and desk.execs == [], (err, fx.said)
    first, *rest = fx.procs
    assert first.argv[3:] == [*own, *given, *turns]
    for p in rest:
        assert p.argv[3:] == [*own, PROMPT, *kept, *turns]
        assert own[-2:] == ["--name", "orchestrator-opus"]    # the prompt follows a lone value
        assert p.argv.count(PROMPT) == 1 and FIRST not in p.argv and QUOTED not in p.argv
        assert chain.prompt_gap(p.argv[3:]) is None
        assert p.env == first.env
    assert len({p.sid for p in fx.procs}) == 3
    assert desk.chains[0].args == first.argv[3:]


def test_a2_the_model_the_sitting_ended_on_is_carried(desk):
    own = _built("orchestrator").argv
    assert own[:2] == ["--model", "fable"]
    fx = desk.plans(_close(desk, (5, meter_says(OPUS))), _close(desk), [end(1)])
    assert _start("orchestrator", "--", FIRST)[0] == 0
    sent = [p.argv[3:] for p in fx.procs]
    assert sent == [[*own, FIRST], ["--model", f"{OPUS}[1m]", *own[2:], PROMPT], [*own, PROMPT]]


def test_a2_the_person_s_own_model_is_carried_too(desk):
    own = _built("orchestrator", "--model=fable").argv[:-1]
    fx = desk.plans(_close(desk, (5, meter_says(OPUS))), [end(1)])
    assert _start("orchestrator", "--", FIRST, "--model=fable")[0] == 0
    assert fx.procs[1].argv[3:] == [*own, PROMPT, f"--model={OPUS}[1m]"]


@pytest.mark.parametrize("args,kept", [
    ([], []), (["go"], []), (["go", ""], []),
    (["--model", "m", "go"], ["--model", "m"]),
    (["--model=m", "go", "--verbose", "on"], ["--model=m", "--verbose"]),
    (["--add-dir", "a", "b", "--effort", "low", "go"], ["--add-dir", "a", "b", "--effort", "low"]),
    (["--system-prompt-snapshot", "on", "go"], ["--system-prompt-snapshot", "on"]),
])
def test_a2_options_drops_the_positional_words_alone(args, kept):
    assert chain.options(args) == kept


# ---- A3: the line that starts it again --------------------------------------------------------

def _parsed(line, name):
    words = shlex.split(line)
    assert words[:4] == [f"{PROFILE}={name}", "agentik", "session", "start"], line
    return words, cli.build_parser().parse_args(words[3:])


def test_a3_before_a_restart_the_line_is_the_one_typed(desk):
    typed = ["frontier", "--max-turns", "5", "--", QUOTED, "--add-dir", "a", "b"]
    fx = desk.plans([end(1)])
    assert _start(*typed)[0] == 0
    words, args = _parsed(fx.said[-1], "frontier")
    assert words[4:] == typed
    assert args.func is cli.cmd_start and args.claude_args == typed[4:]


def test_a3_after_one_it_holds_run_prompt(desk):
    fx = desk.plans(_close(desk), [end(1)])
    assert _start("frontier", "--nested", "--max-turns", "5", "--", QUOTED, "--add-dir", "a",
                  "b")[0] == 0
    words, args = _parsed(fx.said[-1], "frontier")
    assert "after 1 restart(s)" in fx.said[-2]
    assert words.count(PROMPT) == 1 and QUOTED not in words
    assert args.func is cli.cmd_start and (args.config, args.max_turns, args.nested,
                                           args.dry_run) == ("frontier", 5, True, False)
    assert args.claude_args == [PROMPT, "--add-dir", "a", "b"]
    # run again, its first start is what each restart sent
    assert fx.procs[1].argv[3:] == [*_built("frontier", *args.claude_args).argv,
                                    "--max-turns", "5"]


def test_a3_a_chain_with_no_again_keeps_its_line(desk):
    fx = desk.plans(_close(desk), [end(1)])
    c = chain.Chain("c1", ["--model", "m", FIRST], _state(), fx, {"floor": 0})
    assert c.run() == 0 and [p.argv[3:] for p in fx.procs] == [["--model", "m", FIRST]] * 2
    assert shlex.split(fx.said[-1])[-1] == FIRST


# ---- A4: the starts no launcher holds ---------------------------------------------------------

def _lane(d, m):
    (d.bin / "agentik-agents").write_text("#!/bin/sh\nexit 1\n")
    (d.bin / "agentik-agents").chmod(0o755)
    _user("profiles:\n" + "".join(f"  {n}: {{lane: local}}\n" for n in (*TWO, "frontier")))


def _user(text):
    (Path(os.environ["HOME"]) / ".claude" / "agentik" / "profiles.yaml").write_text(text)


def _no_guards(d, m):
    def bad(*a):
        raise resolver.ResolveError("respawn.cap is not a guard")
    m.setattr(chain, "run_guards", bad)


def _env(**kw):
    return lambda d, m: [m.setenv(k, v) for k, v in kw.items()]


# case: (start's options, claude's arguments, what is done first, the reason's words, the depth)
CASES = {
    "no-launcher": (["--no-launcher"], [FIRST], None, None, 1),
    "local-lane": ([], [FIRST], _lane, "the local lane", 1),
    "helper": ([], [FIRST], _env(CLAUDE_SESSION_HELPER="1"), "no main sitting", 1),
    "relay-row": ([], [FIRST], _env(RELAY_ROW="r1"), "no main sitting", 1),
    "nested": (["--nested"], [FIRST], _env(CLAUDE_SESSION_DEPTH="1"), "no main sitting", 2),
    "claude-code": ([], [FIRST], _env(CLAUDECODE="1"), "CLAUDECODE", 1),
    "in-a-chain": ([], [FIRST], _env(CLAUDE_SESSION_CHAIN="other"), "inside a chain", 1),
    "print": ([], ["-p", "x"], None, None, 1),
    "print-long": ([], ["go", "--print"], None, None, 1),
    "print-after-continue": ([], ["-c", "-p", "x"], None, None, 1),
    "resume": ([], ["--resume", "x"], None, "--resume", 1),
    "a-value-that-reads-as-print": ([], ["--append-system-prompt", "-p"], None,
                                    "--append-system-prompt", 1),
    "compact": ([], ["/compact"], None, "/compact", 1),
    "no-terminal": ([], [FIRST], lambda d, m: setattr(d, "tty", False), "not a terminal", 1),
    "chain-name": ([], [FIRST], lambda d, m: m.setattr(chain, "default_name",
                                                       lambda *a: "a/b"), "'a/b'", 1),
    "guards": ([], [FIRST], _no_guards, "respawn.cap is not a guard", 1),
    "run-prompt": ([], [FIRST], lambda d, m: _user('defaults:\n  run: {prompt: "-p go"}\n'),
                   "run.prompt", 1),
}


def _runs_as_at_the_pin(desk, name, opts, given, why, depth):
    want = _built(name, *given)
    env = {**launch.scrub(os.environ), **want.env, DEPTH: str(depth)}
    rc, out, err = _start(name, *opts, *(["--", *given] if given else []))
    assert rc == 0 and out == "" and desk.chains == [], err
    assert desk.execs == [(want.program, [want.program, *want.argv], env)]
    assert sessionconfig.last_started() == name
    if name in TWO and why:
        assert err.startswith("warning: ") and err.count("warning:") == 1
        assert len(err.splitlines()) == 1 and why in err and "RESPAWN" in err
        assert "session run" not in err and "akt" not in err
    else:
        assert err == ""


@pytest.mark.parametrize("name", [*TWO, "frontier"])
@pytest.mark.parametrize("case", sorted(CASES))
def test_a4_a_start_no_launcher_holds_runs_as_at_the_pin(desk, monkeypatch, case, name):
    opts, given, before, why, depth = CASES[case]
    if before:
        before(desk, monkeypatch)
    _runs_as_at_the_pin(desk, name, opts, given, why, depth)
    assert not (_state() / "respawn").exists()


@pytest.mark.parametrize("name", [*TWO, "frontier"])
def test_a4_a_held_lock(desk, name):
    lock = _state() / "respawn" / f"work-{name}" / "lock"
    lock.parent.mkdir(parents=True)
    with open(lock, "a") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _runs_as_at_the_pin(desk, name, [], [FIRST], "already runs", 1)
    desk.plans([end(1)])
    assert _start(name, "--", FIRST)[0] == 0 and len(desk.chains) == 1        # free again


def test_a4_the_reasons_come_in_order(desk, monkeypatch):
    """Each reason stands over the ones after it: undone one by one, the next is given."""
    cfg = sessionconfig.from_profile("orchestrator", os.getcwd(), os.environ)
    args = cli.build_parser().parse_args(["start", "orchestrator", "--no-launcher", "--", "-p"])
    cfg.lane, desk.tty = "local-only", False
    env = {**os.environ, "CLAUDE_SESSION_HELPER": "1"}
    lock = _state() / "respawn" / chain.default_name(os.getcwd(), env) / "lock"
    lock.parent.mkdir(parents=True)
    got = []
    with open(lock, "a") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for undo in (lambda: setattr(args, "no_launcher", False),
                     lambda: setattr(cfg, "lane", "seat"),
                     lambda: env.pop("CLAUDE_SESSION_HELPER"),
                     lambda: args.claude_args.clear(),
                     lambda: setattr(desk, "tty", True)):
            got.append(cli.no_launcher(args, cfg, env))
            undo()
        got.append(cli.no_launcher(args, cfg, env))
    want = ("--no-launcher", "local-only lane", "no main sitting", "-p", "not a terminal",
            "already runs")
    assert len(got) == len(want)
    for words, why in zip(want, got):
        assert words in why
    assert cli.no_launcher(args, cfg, env) is None


@pytest.mark.parametrize("args,prints", [
    (["-p", "x"], True), (["go", "--print"], True), (["--model=m", "-p"], True),
    (["-c", "-p"], True), (["-cp", "x"], True), (["--add-dir", "a", "-p"], True),
    (["--append-system-prompt", "-p"], False), (["--", "-p"], False),
    (["-c", "--", "--print"], False), (["--print=x"], False), (["go -p"], False),
    (["--permission-mode", "plan"], False), ([], False),
])
def test_a4_print_mode_is_read_by_the_scan(args, prints):
    """n520: an option's value, a word after `--` and `--print=x` are not print mode."""
    assert chain.prints(args) is prints


# ---- A5: the dry run -------------------------------------------------------------------------

def test_a5_the_launched_form_and_nothing_made(desk, temp_state_roots):
    desk.tty = False                                  # the one check a dry run skips
    _start("-n", "--no-launcher", "orchestrator")     # what a first read of a fresh home makes
    want = _built("orchestrator", FIRST)
    before, env = _tree(temp_state_roots), dict(os.environ)
    rc, out, err = _start("-n", "orchestrator", "--max-turns", "5", "--", FIRST)
    assert rc == 0 and err == "" and desk.execs == desk.chains == []
    assert _tree(temp_state_roots) == before and dict(os.environ) == env
    words = shlex.split(out)
    at = words.index(want.program)
    assert dict(w.split("=", 1) for w in words[:at]) == {
        **want.env, "CLAUDE_SESSION_MAX_TURNS": "5", PROFILE: "orchestrator",
        CHAIN: "work-orchestrator"}
    assert words[at + 1] == "--session-id" and len(words[at + 2]) == 36
    assert words[at + 3:] == [*want.argv, "--max-turns", "5"]


def test_a5_no_launcher_prints_the_pin_s_form(desk):
    want = _built("orchestrator", FIRST)
    want.env[DEPTH] = "1"
    assert _start("-n", "--no-launcher", "orchestrator", "--", FIRST) == (
        0, want.shell_preview() + "\n", "")


@pytest.mark.parametrize("case", ["claude-code", "helper", "resume", "guards", "local-lane"])
def test_a5_every_other_reason_holds_on_a_dry_run(desk, monkeypatch, case):
    _, given, before, why, depth = CASES[case]
    if before:
        before(desk, monkeypatch)
    want = _built("orchestrator", *given)
    want.env[DEPTH] = str(depth)
    rc, out, err = _start("-n", "orchestrator", "--", *given)
    assert (rc, out) == (0, want.shell_preview() + "\n") and why in err
    assert desk.execs == desk.chains == []


# ---- R4, R7: the words -----------------------------------------------------------------------

@pytest.mark.parametrize("options", [
    [], ["-n"], ["--no-launcher"], ["--max-turns", "5"],
    ["-n", "--no-launcher"], ["-n", "--max-turns", "5"],
    ["--no-launcher", "--max-turns", "5"], ["-n", "--no-launcher", "--max-turns", "5"],
])
@pytest.mark.parametrize("suffix", [[], ["--", "--model", "two words"]])
def test_nested_fix_keeps_arguments(desk, monkeypatch, options, suffix):
    monkeypatch.setenv(DEPTH, "1")
    rc, out, err = _start(*options, "orchestrator", *suffix)
    assert rc == 2 and out == "" and desk.execs == desk.chains == []
    reason, fix = err.split("\n", 1)
    assert "depth 2" in reason
    label, command = fix.split(maxsplit=1)
    assert label == "fix"
    assert shlex.split(command) == [
        "agentik", "session", "start", *options, "--nested", "orchestrator", *suffix,
    ]


def test_nested_fix_keeps_options_after_config(desk, monkeypatch):
    monkeypatch.setenv(DEPTH, "1")
    args = ["orchestrator", "--no-launcher", "--max-turns", "5", "--", "--model", "two words"]
    rc, out, err = _start("--plain", *args)
    assert rc == 2 and out == "" and desk.execs == desk.chains == []
    assert shlex.split(err.split("fix", 1)[1]) == [
        "agentik", "session", "start", "--plain", "--nested", *args,
    ]


def test_nested_fix_preserves_numeric_profile(desk, monkeypatch):
    monkeypatch.setenv(DEPTH, "1")
    _user("profiles:\n  5: {description: numeric}\n")
    rc, out, err = _start("--max-turns", "5", "5")
    assert rc == 2 and out == "" and desk.execs == desk.chains == []
    assert shlex.split(err.split("fix", 1)[1]) == [
        "agentik", "session", "start", "--nested", "--max-turns", "5", "5",
    ]


def test_nested_fix_keeps_repeated_turn_limits(desk, monkeypatch):
    monkeypatch.setenv(DEPTH, "1")
    _user("profiles:\n  5: {description: numeric}\n")
    args = ["--max-turns", "5", "--max-turns", "5", "5"]
    rc, out, err = _start(*args)
    assert rc == 2 and out == "" and desk.execs == desk.chains == []
    assert shlex.split(err.split("fix", 1)[1]) == [
        "agentik", "session", "start", "--nested", *args,
    ]


def test_nested_fix_never_changes_a_multiline_prompt(desk, monkeypatch):
    monkeypatch.setenv(DEPTH, "1")
    rc, out, err = _start("-n", "orchestrator", "--", "line 1\nline 2")
    assert rc == 2 and out == "" and desk.execs == desk.chains == []
    assert "Add --nested after start in your original command." in err
    assert "agentik session start" not in err and "line 1" not in err


def test_r4_the_help_says_it(desk, capsys):
    with pytest.raises(SystemExit) as result:
        cli.main(["start", "--help"])
    output = capsys.readouterr()
    assert result.value.code == 0 and output.err == ""
    text = " ".join(output.out.split())
    assert "outside any session, with no local models" in text
    assert "restarts the session on each RESPAWN close" in text
    assert "--no-launcher run claude in this process's place" in text
    assert "nothing restarts the session on a RESPAWN close" in text


# ---- B1: a launched start whose chain cannot begin --------------------------------------------

def _made(fault, name):
    """One of seven faults in the chain's home or lock, each read as a free lock. Skips
    where this user's rights pass it."""
    home = _state() / "respawn" / name
    lock = home / "lock"
    if fault == "respawn-is-a-file":
        home.parent.parent.mkdir(parents=True, exist_ok=True)
        home.parent.write_text("")
        return
    home.parent.mkdir(parents=True)
    if fault == "home-is-a-file":
        home.write_text("")
    elif fault == "respawn-read-only":
        home.parent.chmod(0o500)
        if os.access(home.parent, os.W_OK):
            pytest.skip("this user (root) writes in a read-only folder")
    else:
        home.mkdir()
        if fault == "lock-is-a-folder":
            lock.mkdir()
        elif fault == "lock-is-a-link-loop":
            lock.symlink_to(lock)
        else:
            lock.write_text("")
            lock.chmod({"lock-unreadable": 0o000, "lock-read-only": 0o400}[fault])
            if os.access(lock, os.W_OK):
                pytest.skip("this user (root) opens a file whatever its mode")


FAULTS = ("respawn-is-a-file", "home-is-a-file", "respawn-read-only", "lock-is-a-folder",
          "lock-is-a-link-loop", "lock-unreadable", "lock-read-only")
RACES = {"race-lock": "already runs (its lock ", "race-guards": "respawn.cap went bad",
         "race-guards-oserror": "the settings went away"}


@pytest.fixture
def writable():
    """The state root's folders made writable again, for the temp root's removal."""
    yield
    if (_state() / "respawn").is_dir():
        (_state() / "respawn").chmod(0o700)


def _take(name):
    """The chain's lock, taken by another open of it."""
    fd = os.open(_state() / "respawn" / name / "lock", os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return fd


def _bad_guards(m, good, error):
    """The guards resolve `good` times, then raise `error`. Returns the calls made."""
    real, calls = chain.run_guards, []

    def guards(*a):
        calls.append(a)
        if len(calls) > good:
            raise error
        return real(*a)
    m.setattr(chain, "run_guards", guards)
    return calls


def _race(case, m, name):
    if case == "race-lock":
        real = security.held

        def held(state, which):
            why = real(state, which)
            (_state() / "respawn" / name).mkdir(parents=True)
            m.setattr(security, "taken", _take(name), raising=False)
            return why
        m.setattr(security, "held", held)
    else:
        kind = resolver.ResolveError if case == "race-guards" else OSError
        _bad_guards(m, 1, kind(RACES[case]))


@pytest.mark.parametrize("outer", [None, "builder"])
@pytest.mark.parametrize("name", [*TWO, "frontier"])
@pytest.mark.parametrize("case", [*FAULTS, *RACES])
def test_b1_a_chain_that_cannot_begin_runs_as_with_no_launcher(desk, writable, monkeypatch, case,
                                                               name, outer):
    if outer:
        monkeypatch.setenv(PROFILE, outer)
    line = [name, "--max-turns", "5", "--", FIRST, "--add-dir", "a"]
    assert _start("--no-launcher", *line) == (0, "", "")
    want = desk.execs.pop()
    assert want[2][DEPTH] == "1" and want[2].get(PROFILE) == outer
    if case in FAULTS:
        _made(case, f"work-{name}")
    else:
        _race(case, monkeypatch, f"work-{name}")
    sessionconfig.set_active("another")
    traps, seen = [signal.getsignal(s) for s in SIGNALS], []
    real = os.execvpe

    def execvpe(prog, argv, env):
        seen.append(([signal.getsignal(s) for s in SIGNALS], os.environ.get(PROFILE)))
        if case.startswith("race-guards"):
            os.close(_take(f"work-{name}"))             # the chain's own is closed by now
        real(prog, argv, env)
    monkeypatch.setattr(launch.os, "execvpe", execvpe)
    fx = desk.plans([end(1)])
    environ = dict(os.environ)
    rc, out, err = _start(*line)
    if case == "race-lock":
        os.close(security.taken)
    assert (rc, out, fx.procs, fx.said) == (0, "", [], []), err
    assert desk.execs == [want] and len(desk.chains) == 1
    assert seen == [(traps, outer)] and dict(os.environ) == environ
    assert sessionconfig.last_started() == name
    assert "session run" not in err
    if name in TWO:
        assert err.startswith("warning: ") and err.count("warning:") == 1
        assert len(err.splitlines()) == 1 and "RESPAWN" in err
        assert RACES.get(case, "reason: the chain's lock cannot be opened: [Errno ") in err
    else:
        assert err == ""


def test_b1_a_warning_of_the_build_is_printed_once(desk, monkeypatch):
    real = launch.build

    def build(*a):
        made = real(*a)
        made.warnings.append("a warning of the build")
        return made
    monkeypatch.setattr(launch, "build", build)
    _made("home-is-a-file", "work-orchestrator")
    desk.plans([end(1)])
    rc, out, err = _start("orchestrator")
    first, second = err.splitlines()
    assert rc == 0 and len(desk.execs) == 1
    assert first == "warning: a warning of the build" and "RESPAWN" in second


# ---- B2: the same with no callable, and a failure once the chain has begun --------------------

PIN = "error: agentik-session run: "


def _refused(fx, guards, **kw):
    return chain.Chain("c1", ["go"], _state(), fx, guards, warnings=["a warning"], **kw).run()


@pytest.mark.parametrize("fault", FAULTS)
def test_b2_an_open_that_fails_keeps_the_pin_s_line(desk, writable, fault):
    _made(fault, "c1")
    home, said = _state() / "respawn" / "c1", None
    try:
        home.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.open(home / "lock", os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as e:
        said = f"{PIN}the chain's lock cannot be opened: {e}"
    fx = desk.plans([end(1)])
    assert _refused(fx, {}) == 2 and fx.said == [said] and fx.procs == desk.execs == []


def test_b2_a_taken_lock_and_bad_guards_keep_the_pin_s_lines(desk):
    def bad(error):
        def guards():
            raise error
        return guards
    home = _state() / "respawn" / "c1"
    home.mkdir(parents=True)
    fx = desk.plans([end(1)])
    fd = _take("c1")
    assert _refused(fx, {}) == 2
    os.close(fd)
    assert _refused(fx, bad(resolver.ResolveError("no cap"))) == 2
    with pytest.raises(OSError, match="gone"):              # for `start` alone is it a reason
        _refused(fx, bad(OSError("gone")))
    assert fx.said == [f"{PIN}the chain c1 already runs (its lock {home / 'lock'} is held)",
                       f"{PIN}no cap"]
    assert fx.procs == desk.execs == []


def test_b2_a_spawn_that_fails_ends_the_chain_with_no_exec(desk, monkeypatch):
    fx = desk.plans([end(1)])

    def spawn(argv, env):
        raise OSError("no claude")
    monkeypatch.setattr(fx, "spawn", spawn)
    assert _start("orchestrator", "--", FIRST) == (1, "", "") and desk.execs == []
    assert fx.said[0] == "work-orchestrator: claude did not start (no claude)"
    assert "the chain stopped (spawn) after 0 restart(s)" in fx.said[-2]
    assert shlex.split(fx.said[-1])[1:] == ["agentik", "session", "start", "orchestrator", "--",
                                            FIRST]


@pytest.mark.parametrize("close,exits", [(5000, 5005), (10, 7200)],
                         ids=["claude-exits", "the-launcher-would-end-it"])
def test_b2_guards_that_fail_at_a_restart_reach_no_exec(desk, monkeypatch, close, exits):
    """Row 287 R2: the chain restarts on the last good read's guards, says so once, and
    reaches no exec when it stops."""
    calls = _bad_guards(monkeypatch, 2, resolver.ResolveError("respawn.cap went bad"))
    fx = desk.plans([*respawn_seq(desk.charter, at=close), end(exits)], [end(1)])
    rc, out, err = _start("orchestrator", "--", FIRST)
    assert len(calls) > 2 and len(fx.procs) == 2 and desk.execs == [], fx.said
    assert fx.said.count("work-orchestrator: respawn.cap went bad; the restart uses the "
                         "settings of the last good read") == 1, fx.said
    assert (out, err) == ("", "") and "the chain stopped" in fx.said[-2]


@pytest.mark.parametrize("close,exits", [(5000, 5060), (10, 7200)],
                         ids=["claude-exits", "the-launcher-would-end-it"])
def test_b2_guards_that_fail_at_a_held_stop_reach_no_exec(desk, monkeypatch, close, exits):
    """The guards fail while a stop file holds the close: the chain stops, with no exec and
    no word of a restart."""
    calls = _bad_guards(monkeypatch, 2, resolver.ResolveError("respawn.cap went bad"))
    stop = _state() / "respawn" / "work-orchestrator" / "STOP"
    fx = desk.plans([*respawn_seq(desk.charter, at=close), (close + 1, touch(stop)),
                     end(exits)], [end(1)])
    rc, out, err = _start("orchestrator", "--", FIRST)
    assert len(calls) > 2 and len(fx.procs) == 1 and desk.execs == [], fx.said
    assert not [s for s in fx.said if "went bad" in s], fx.said
    assert (out, err) == ("", "") and "the chain stopped (stop-file)" in fx.said[-2]


# ---- B3: run.prompt is read once --------------------------------------------------------------

def _changes(text):
    """The user's file, written the moment the check ends."""
    def before(m):
        real = cli.no_launcher

        def checked(*a):
            why = real(*a)
            _user(text)
            return why
        m.setattr(cli, "no_launcher", checked)
    return before


def _reads(m, second):
    """start_prompt's calls, each after the first raising or returning `second`."""
    real, calls = cli.start_prompt, []

    def read(*a):
        calls.append(a)
        if len(calls) == 1:
            return real(*a)
        if isinstance(second, Exception):
            raise second
        return second
    m.setattr(cli, "start_prompt", read)
    return calls


@pytest.mark.parametrize("second", ["-p go", resolver.ResolveError("run.prompt is empty")],
                         ids=["changes", "stops-resolving"])
def test_b3_run_prompt_is_read_once_and_that_value_sent(desk, monkeypatch, second):
    calls = _reads(monkeypatch, second)
    fx = desk.plans(_close(desk), [end(1)])
    assert _start("orchestrator", "--", FIRST) == (0, "", "") and len(calls) == 1
    own = _built("orchestrator").argv
    assert [p.argv[3:] for p in fx.procs] == [[*own, FIRST], [*own, PROMPT]]
    assert shlex.split(fx.said[-1])[-2:] == ["--", PROMPT] and desk.execs == []


def test_b3_a_file_that_changes_after_the_check_changes_nothing_sent(desk, monkeypatch):
    _changes('defaults:\n  run: {prompt: "-p go"}\n')(monkeypatch)
    fx = desk.plans(_close(desk), [end(1)])
    assert _start("orchestrator", "--", FIRST)[0] == 0
    assert fx.procs[1].argv[-1] == PROMPT and "-p go" not in " ".join(fx.said)


def test_b3_a_file_that_stops_resolving_is_one_reason_more(desk, monkeypatch):
    """The whole file is refused, so the chain's guards are too: the exec sends what was typed."""
    _changes('defaults:\n  run: {prompt: ""}\n')(monkeypatch)
    fx = desk.plans([end(1)])
    rc, out, err = _start("orchestrator", "--", FIRST)
    assert (rc, out, fx.procs, fx.said) == (0, "", [], []) and "run.prompt is empty" in err
    assert len(desk.execs) == 1 and desk.execs[0][1][-1] == FIRST


# ---- B4: what review 1's F3 to F5 changed and stayed green -----------------------------------

def test_b4_f3_with_no_again_the_line_after_a_restart_is_whole(desk):
    fx = desk.plans(_close(desk), [end(1)])
    assert chain.Chain("c1", ["--model", "m", FIRST], _state(), fx, {"floor": 0}).run() == 0
    assert "after 1 restart(s)" in fx.said[-2]
    assert shlex.split(fx.said[-1]) == ["agentik", "session", "run", "--chain", "c1", "--",
                                        "--model", "m", FIRST]


def test_b4_f4_an_option_launch_made_is_never_judged(desk):
    _user("profiles:\n  mine: {notes: 'never type /compact here'}\n")
    assert "never type /compact here" in " ".join(_built("mine").argv)
    assert chain.refusal(_built("mine").argv, os.environ)          # judged, it would be refused
    fx = desk.plans([end(1)])
    assert _start("mine", "--", FIRST) == (0, "", "") and desk.execs == []
    assert len(fx.procs) == 1


def test_b4_f5_a_restart_sends_the_started_profile_s_own_prompt(desk, monkeypatch):
    _user("profiles:\n  mine:\n    run: {prompt: 'my own act'}\n")
    monkeypatch.setenv(PROFILE, "builder")
    fx = desk.plans(_close(desk), [end(1)])
    assert _start("mine", "--", FIRST) == (0, "", "")
    assert [p.argv[-1] for p in fx.procs] == [FIRST, "my own act"]
    assert shlex.split(fx.said[-1])[-2:] == ["--", "my own act"]


# ---- a checkout whose writer lock another supervisor holds --------------------------------------

@pytest.fixture
def held(desk):
    """The lock that a live supervisor of another profile holds on this checkout."""
    subprocess.run(["git", "init", "-q", os.getcwd()], check=True, timeout=15)
    with checkout_writer.hold(os.getcwd()):
        yield desk


@pytest.mark.parametrize("name", ["orchestrator", "orchestrator-opus"])
def test_start_gives_way_to_a_plain_start_where_the_checkout_is_held(held, name):
    """As where the same profile already runs: one claude in this process's place, a warning."""
    fx = held.plans([end(1)])
    rc, _, err = _start(name, "--", FIRST)
    assert rc == 0 and fx.procs == [] and len(held.execs) == 1
    assert "no launcher holds this start" in err and "already locked" in err
    assert held.execs[0][1][-1] == FIRST


def test_run_is_refused_where_the_checkout_is_held(held):
    fx = held.plans([end(1)])
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        rc = cli.main(["run", "--chain", "other", "--", FIRST])
    assert rc == 2 and fx.procs == [] and held.execs == []
    assert "already locked" in fx.said[-1]


def test_security_review_runs_beside_the_writer_of_the_checkout(held):
    """Its session writes in the run's folder alone, so it neither takes nor meets the lock."""
    fx = held.plans([end(1)])
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        rc = cli.main(["security-review"])
    assert rc != 2 and len(fx.procs) == 1, fx.said


def test_a_writer_starts_beside_a_running_security_review(desk):
    subprocess.run(["git", "init", "-q", os.getcwd()], check=True, timeout=15)
    fx = desk.plans([end(1)])
    seen = []
    real = SUPERVISOR._supervise

    def supervise(self):
        with checkout_writer.hold(os.getcwd()):     # free while the review runs
            seen.append(self.name)
        return real(self)
    with mock.patch.object(SUPERVISOR, "_supervise", supervise), \
            redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        cli.main(["security-review"])
    assert len(seen) == 1 and len(fx.procs) == 1
