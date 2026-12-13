"""Packet pf1-profile-fallback: a user `defaults.profile` that names no profile warns and falls
back to `fallback_profile`, and the warning repeats where a person reads (F1 to F4)."""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from claude_session import cli, doctor, hooks, resolver

ROOT = Path(__file__).resolve().parents[1]
TRANSCRIPT = ROOT / "tests" / "fixtures" / "transcript.jsonl"
SID = "pf1-session-0001"
BAD = "zz-nope"


def user_file() -> Path:
    return Path(os.environ["HOME"]) / ".claude" / "agentik" / "profiles.yaml"


def name_default(text: str) -> None:
    """The temp HOME's user file (conftest's quiet gate kept) gains a `defaults:` section."""
    f = user_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    old = f.read_text() if f.is_file() else ""
    f.write_text(old + ("\n" if old and not old.endswith("\n") else "") + text)


def repo(tmp_path) -> Path:
    d = tmp_path / "plain-repo"
    d.mkdir(exist_ok=True)
    return d


def words(ran="starter") -> str:
    env = os.environ
    names = resolver.load_profiles(env)[1]
    return resolver.profile_warning(env, ran, resolver.known(names, env))


def started(tmp_path, monkeypatch):
    """SessionStart in the temp roots, the session's id in the environment; its output."""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    return hooks.session_start({"session_id": SID, "cwd": str(repo(tmp_path)),
                                "transcript_path": str(TRANSCRIPT),
                                "hook_event_name": "SessionStart", "source": "startup"})


def sdir() -> Path:
    return resolver.session_dir(resolver.state_dir(os.environ), SID)


# ---- F1, the fall back ----------------------------------------------------------------------

@pytest.mark.parametrize("value", [BAD, "[a]", "''"])
def test_f1_fallback_runs_the_tool_s_default(tmp_path, monkeypatch, value):
    name_default(f"defaults:\n  profile: {value}\n")
    r = resolver.resolve(repo(tmp_path), "probe", os.environ, overlay={})
    assert r.sections["session"]["profile"] == "starter" and r.warning == words("starter")
    monkeypatch.setenv(resolver.CHAIN_VAR, "chain-one")
    r = resolver.resolve(repo(tmp_path), "probe", os.environ, overlay={})
    assert r.sections["session"]["profile"] == "frontier" and r.warning == words("frontier")


def test_f1_fallback_leaves_a_good_name_and_an_unset_one(tmp_path):
    r = resolver.resolve(repo(tmp_path), "probe", os.environ, overlay={})
    assert r.sections["session"]["profile"] == "starter" and r.warning is None
    name_default("defaults:\n  profile: frontier\n")
    r = resolver.resolve(repo(tmp_path), "probe", os.environ, overlay={})
    assert r.sections["session"]["profile"] == "frontier" and r.warning is None


def test_f1_fallback_is_the_user_layer_s_alone(tmp_path):
    """A repo layer naming a good profile wins over a bad user default, with no warning."""
    name_default(f"defaults:\n  profile: {BAD}\n")
    d = repo(tmp_path) / ".claude" / "agentik"
    d.mkdir(parents=True)
    (d / "config.yaml").write_text("session:\n  profile: frontier\n")
    r = resolver.resolve(repo(tmp_path), "probe", os.environ, overlay={})
    assert r.sections["session"]["profile"] == "frontier" and r.warning is None


@pytest.mark.parametrize("layer", ["launch", "config.yaml", "config.local.yaml"])
def test_f1_others_fail(tmp_path, layer):
    kw = {}
    if layer == "launch":
        kw["profile"] = BAD
    else:
        d = repo(tmp_path) / ".claude" / "agentik"
        d.mkdir(parents=True)
        (d / layer).write_text(f"session:\n  profile: {BAD}\n")
    with pytest.raises(resolver.UnknownProfile):
        resolver.resolve(repo(tmp_path), "probe", os.environ, overlay={}, **kw)


# ---- F2, the words --------------------------------------------------------------------------

def test_f2_words(tmp_path):
    w = words("starter")
    assert w.startswith(f"agentik-session: defaults.profile in {user_file()} names no profile; "
                        "this session runs 'starter'. Known: ")
    assert BAD not in w and "frontier" in w
    name_default(f"defaults:\n  profile: {BAD}\n")
    r = resolver.resolve(repo(tmp_path), "probe-one", os.environ, overlay={})
    doc = json.loads(resolver.write(r, resolver.state_dir(os.environ)).read_text())
    assert doc["profile_warning"] == w and BAD not in json.dumps(doc["profile_warning"])
    assert list(doc)[0] == "provider" and doc["provider"]["profile"] == "starter"


def test_f2_words_absent_for_a_good_name(tmp_path):
    r = resolver.resolve(repo(tmp_path), "probe-two", os.environ, overlay={})
    doc = json.loads(resolver.write(r, resolver.state_dir(os.environ)).read_text())
    assert "profile_warning" not in doc and "profile_warning" not in r.as_dict()


# ---- F3, where it is said -------------------------------------------------------------------

def test_f3_start(tmp_path, monkeypatch, capsys):
    name_default(f"defaults:\n  profile: {BAD}\n")
    out = started(tmp_path, monkeypatch)
    ctx = out["hookSpecificOutput"]["additionalContext"]
    assert ctx.startswith(words() + " ") and "profile 'starter'" in ctx
    assert (sdir() / "resolved.json").is_file()
    assert capsys.readouterr().err.count(words()) == 1


def test_f3_start_says_nothing_for_a_good_name(tmp_path, monkeypatch, capsys):
    out = started(tmp_path, monkeypatch)
    ctx = out["hookSpecificOutput"]["additionalContext"]
    assert ctx.startswith("agentik-session: profile 'starter'")
    assert "defaults.profile" not in ctx + capsys.readouterr().err


def _meter(pct):
    return SimpleNamespace(ceilings={"context": 180000, "turns": 400}, pct_context=pct,
                           context=int(1800 * pct), pct_turns=0.2, turns=1, used_pct=pct)


def _ctx(out):
    return out["hookSpecificOutput"]["additionalContext"]


@pytest.mark.parametrize("pct", [80.0, 100.0])
def test_f3_checkpoint(tmp_path, pct):
    names = resolver.load_profiles(os.environ)[1]       # a user file's path of a home's length
    w = resolver.profile_warning({"HOME": "/h"}, "starter", resolver.known(names, os.environ))
    pay = {"cwd": str(tmp_path / "nowhere")}
    for session in ({"charter": {"discipline": False}}, {}):
        resolved = {"session": session, "profile_warning": w}
        pin = hooks._speaking(pay, {}, tmp_path, _meter(pct), {"session": session}, None)
        out = hooks._speaking(pay, {}, tmp_path, _meter(pct), resolved, None)
        assert _ctx(out) == _ctx(pin) + "\n\n" + w and len(json.dumps(out)) <= hooks.MAX_OUT
        assert _ctx(out).startswith("CHECKPOINT: ")
        if pct == 100.0:
            assert (hooks.PLAIN_EXIT if session else hooks.EXIT_RULE) in _ctx(out)
    long = {"charter": {"dir": "h/" + "r" * 78}}         # the path's 80, then the warning past it
    pin = hooks._speaking(pay, {}, tmp_path, _meter(pct), {"session": long}, None)
    big = w + " " + "x" * (hooks.MAX_OUT - len(json.dumps(pin)))
    out = hooks._speaking(pay, {}, tmp_path, _meter(pct), {"session": long, "profile_warning": big},
                          None)
    assert out == pin and pin


@pytest.mark.parametrize("pct", [80.0, 100.0])
def test_f3_checkpoint_leaves_the_room(tmp_path, pct):
    """Review 1 F3: a warning that fits alone but not with the respawn room is dropped."""
    names = resolver.load_profiles(os.environ)[1]
    w = resolver.profile_warning({"HOME": "/h"}, "starter", resolver.known(names, os.environ))
    pay, room = {"cwd": str(tmp_path / "nowhere")}, hooks.UNCONFIRMED_SHORT
    for session in ({"charter": {"discipline": False}}, {}):
        pin = hooks._speaking(pay, {}, tmp_path, _meter(pct), {"session": session}, room)
        big = w + "x" * (hooks.MAX_OUT - len(json.dumps(hooks._after(pin, w))))
        assert len(json.dumps(hooks._after(pin, big))) <= hooks.MAX_OUT   # it fits alone
        out = hooks._speaking(pay, {}, tmp_path, _meter(pct),
                              {"session": session, "profile_warning": big}, room)
        assert out == pin and pin


def test_f3_checkpoint_keeps_the_full_respawn_line(tmp_path):
    """Review 1 F4: on a chained plain road the warning is added only where the respawn line
    the caller adds keeps its full form; where it would push it to the short one, it is not."""
    names = resolver.load_profiles(os.environ)[1]
    w = resolver.profile_warning({"HOME": "/Users/" + "u" * 12}, "starter",
                                 resolver.known(names, os.environ))
    env, pay = {hooks.CHAIN_VAR: "chain-one"}, {"cwd": str(tmp_path / "nowhere")}
    line = hooks.UNCONFIRMED.format(f="/tmp/x/history/sittings/2026-01-01-1.md")
    resolved = {"session": {"charter": {"discipline": False}}}
    pin = hooks._speaking(pay, env, tmp_path, _meter(80.0), resolved, hooks.UNCONFIRMED_SHORT)
    assert line in _ctx(hooks._with_respawn(pin, line))                 # the pin's form: full
    assert len(json.dumps(hooks._after(pin, w))) <= hooks.MAX_OUT       # the warning fits alone
    out = hooks._speaking(pay, env, tmp_path, _meter(80.0), {**resolved, "profile_warning": w},
                          hooks.UNCONFIRMED_SHORT, line)
    assert out == pin and line in _ctx(hooks._with_respawn(out, line))
    short = {"session": {"charter": {"discipline": False}}, "profile_warning": "a short word"}
    out = hooks._speaking(pay, env, tmp_path, _meter(80.0), short, hooks.UNCONFIRMED_SHORT, line)
    assert _ctx(out) == _ctx(pin) + "\n\na short word"
    assert line in _ctx(hooks._with_respawn(out, line))                 # it fits, full form kept


def test_f3_prompt(tmp_path, monkeypatch):
    name_default(f"defaults:\n  profile: {BAD}\n")
    started(tmp_path, monkeypatch)
    pay = {"session_id": SID, "cwd": str(repo(tmp_path)), "prompt": "go on"}
    ctx = _ctx(hooks.user_prompt_submit(pay)) if hooks.user_prompt_submit(pay) else ""
    assert words() not in ctx                           # the zero meter: no line, no warning
    m = sdir() / "meter.json"
    doc = json.loads(m.read_text())
    m.write_text(json.dumps({**doc, "turns": 3}))
    (sdir() / hooks.METER_LINE).unlink(missing_ok=True)
    ctx = _ctx(hooks.user_prompt_submit(pay))
    meter_words = hooks._meter_words(json.loads(m.read_text()))
    assert meter_words in ctx and words() in ctx
    assert ctx.index(words()) > ctx.index(meter_words)


def test_f3_status(tmp_path, monkeypatch, capsys):
    name_default(f"defaults:\n  profile: {BAD}\n")
    started(tmp_path, monkeypatch)
    capsys.readouterr()
    assert cli.main(["status"]) == 0
    assert capsys.readouterr().out.splitlines()[0] == words()
    assert cli.main(["status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["profile_warning"] == words()


def test_f3_status_by_transcript(tmp_path, monkeypatch, capsys):
    """Review 1 F2: the `--transcript` road, a transcript named for the session."""
    name_default(f"defaults:\n  profile: {BAD}\n")
    started(tmp_path, monkeypatch)
    t = tmp_path / f"{SID}.jsonl"
    t.write_bytes(TRANSCRIPT.read_bytes())
    capsys.readouterr()
    assert cli.main(["status", "--transcript", str(t)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == words() and out.count(words()) == 1
    assert cli.main(["status", "--transcript", str(t), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["profile_warning"] == words()


def test_f3_status_of_a_good_name(tmp_path, monkeypatch, capsys):
    started(tmp_path, monkeypatch)
    capsys.readouterr()
    assert cli.main(["status"]) == 0
    assert "defaults.profile" not in capsys.readouterr().out
    assert cli.main(["status", "--json"]) == 0
    assert "profile_warning" not in json.loads(capsys.readouterr().out)


def test_f3_profile(tmp_path, monkeypatch, capsys):
    name_default(f"defaults:\n  profile: {BAD}\n")
    monkeypatch.chdir(repo(tmp_path))
    assert cli.main(["profile"]) == 0
    got = capsys.readouterr()
    assert got.err.strip() == words()
    marked = [ln.split()[0] for ln in got.out.splitlines() if ln.endswith(cli.RUNS_MARK + ")")]
    assert marked == ["starter"]
    monkeypatch.setenv(resolver.CHAIN_VAR, "chain-one")
    assert cli.main(["profile"]) == 0
    got = capsys.readouterr()
    assert got.err.strip() == words("frontier")
    assert [ln.split()[0] for ln in got.out.splitlines()
            if ln.endswith(cli.RUNS_MARK + ")")] == ["frontier"]


def test_f3_profile_under_a_good_repo_name(tmp_path, monkeypatch, capsys):
    """Review 1 F1: a repo naming a good profile is what runs, so the bad user name is never
    reached: no warning, and the mark on the repo's name, as `resolve` says."""
    name_default(f"defaults:\n  profile: {BAD}\n")
    d = repo(tmp_path) / ".claude" / "agentik"
    d.mkdir(parents=True)
    (d / "config.yaml").write_text("session:\n  profile: frontier\n")
    monkeypatch.chdir(repo(tmp_path))
    assert cli.main(["profile"]) == 0
    got = capsys.readouterr()
    assert got.err == ""
    assert [ln.split()[0] for ln in got.out.splitlines()
            if ln.endswith(cli.RUNS_MARK + ")")] == ["frontier"]


@pytest.mark.parametrize("case", ["pd_file", "cfg_dir", "cfg_unreadable", "cwd_gone"])
def test_f3_profile_where_the_resolve_cannot_be_made(tmp_path, monkeypatch, capsys, case):
    """Review 2 F1: where the cwd's resolve fails for a reason of the file system, `profile`
    never raises: the mark and the words are the fallback's, exit 0."""
    name_default(f"defaults:\n  profile: {BAD}\n")
    r = repo(tmp_path)
    monkeypatch.chdir(r)
    d = r / ".claude" / "agentik"
    held = None
    if case == "pd_file":
        f = tmp_path / "afile"
        f.write_text("x")
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(f))
    elif case == "cfg_dir":
        (d / "config.yaml").mkdir(parents=True)
    elif case == "cfg_unreadable":
        d.mkdir(parents=True)
        held = d / "config.yaml"
        held.write_text("session:\n  profile: frontier\n")
        held.chmod(0)
    else:
        g = tmp_path / "gone-dir"
        g.mkdir()
        monkeypatch.chdir(g)
        g.rmdir()
    try:
        assert cli.main(["profile"]) == 0
        got = capsys.readouterr()
    finally:
        if held is not None:
            held.chmod(0o600)
    assert got.err.strip() == words()
    assert [ln.split()[0] for ln in got.out.splitlines()
            if ln.endswith(cli.RUNS_MARK + ")")] == ["starter"]


def test_f3_profile_of_a_good_name(capsys):
    name_default("defaults:\n  profile: frontier\n")
    assert cli.main(["profile"]) == 0
    got = capsys.readouterr()
    assert got.err == ""
    assert [ln.split()[0] for ln in got.out.splitlines()
            if ln.endswith(f" ({cli.USER_MARK})")] == ["frontier"]


@pytest.mark.parametrize("config", [False, True])
def test_f3_doctor(tmp_path, config):
    name_default(f"defaults:\n  profile: {BAD}\n")
    if config:
        d = repo(tmp_path) / ".claude" / "agentik"
        d.mkdir(parents=True)
        (d / "config.yaml").write_text("session:\n  posture: signal\n")
    rows = {c.name: c for c in doctor.run(cwd=repo(tmp_path)).checks}
    assert rows["config"].ok and words() in rows["config"].detail


def test_f3_doctor_of_a_good_name(tmp_path):
    rows = {c.name: c for c in doctor.run(cwd=repo(tmp_path)).checks}
    assert rows["config"].ok and "defaults.profile" not in rows["config"].detail


# ---- F4, not said ---------------------------------------------------------------------------

def test_f4_the_stop_hook_says_nothing(tmp_path, monkeypatch):
    name_default(f"defaults:\n  profile: {BAD}\n")
    started(tmp_path, monkeypatch)
    out = hooks.stop({"session_id": SID, "cwd": str(repo(tmp_path))})
    assert words() not in json.dumps(out)
