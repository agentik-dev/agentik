"""Packet sd1-opus-default: a session with no model named runs `opus[1m]` (D1), a session on
a 1M window is metered at 400000 by default while `builder` keeps 180000 (D2), and a layer's
ceilings still win (acceptance 6). Every resolve runs under a made-up home and state root
with no user file; none reads the live state or home.
"""
import json

import pytest

from claude_session import cli, resolver

SID = "sd1-session"
K180 = {"context": 180000, "turns": 400}
K400 = {"context": 400000, "turns": 400}


@pytest.fixture
def world(tmp_path):
    home, repo, state, cfg = (tmp_path / n for n in ("home", "repo", "state", "cfg"))
    for d in (home, repo, state, cfg):
        d.mkdir()
    env = {"HOME": str(home), "XDG_STATE_HOME": str(state), "CLAUDE_CONFIG_DIR": str(cfg),
           "PATH": "/usr/bin:/bin"}

    def put(layer, text):
        path = {"user": home / ".claude" / resolver.REPO_DIR.name / "profiles.yaml",
                "repo": repo / resolver.REPO_DIR / "config.yaml",
                "local": repo / resolver.REPO_DIR / "config.local.yaml"}[layer]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return env, repo, put


def _engine(world, window):
    """The engine's reading of the window, where the resolver reads it."""
    env = world[0]
    d = resolver.session_dir(resolver.state_dir(env), SID)
    d.mkdir(parents=True, exist_ok=True)
    (d / "measure.json").write_text(json.dumps({"context": {"tokens": 1, "window": window}}))


def session(world, profile=None, **kw):
    env, repo, _ = world
    return resolver.resolve(repo, SID, env, profile=profile, overlay={}, **kw).sections["session"]


# ---- acceptance 1: the profiles that take the defaults' model and ceilings ----

@pytest.mark.parametrize("name", [None, "starter", "frontier", "balanced", "review"])
def test_a1_no_model_named_runs_opus_1m_at_400k(world, name):
    s = session(world, name)
    assert s["model"] == "opus[1m]"
    assert (s["window"], s["ceilings"]) == (1000000, K400)          # no engine reading
    _engine(world, 1000000)
    s = session(world, name)
    assert (s["window"], s["ceilings"]) == (1000000, K400)
    _engine(world, 200000)
    s = session(world, name)
    assert (s["window"], s["ceilings"]) == (200000, K180)


# ---- acceptance 2: builder keeps 180000; the orchestrators and the review as at the pin ----

def test_a2_builder_keeps_opus_at_180k_on_both_windows(world):
    for w in (1000000, 200000):
        _engine(world, w)
        s = session(world, "builder")
        assert (s["model"], s["window"], s["ceilings"]) == ("opus", w, K180)
    assert s["windows"]["1m"]["context"] == 180000
    _engine(world, 1000000)
    assert session(world, "builder")["limits_source"] == "role:builder window:1000000"


@pytest.mark.parametrize("name,model", [("orchestrator", "fable"), ("orchestrator-opus", "opus[1m]"),
                                        ("security-review", "claude-opus-5-5")])
def test_a2_the_orchestrators_and_the_review_as_at_the_pin(world, name, model):
    s = session(world, name)
    assert s["model"] == model
    assert {k: {x: v[x] for x in ("context", "turns")} for k, v in s["windows"].items()} \
        == {"200k": K180, "1m": K400}


def test_a2_packets_keeps_fable_and_takes_400k_on_1m(world):
    _engine(world, 1000000)
    s = session(world, "packets")
    assert (s["model"], s["ceilings"]) == ("fable", K400)


# ---- acceptance 3: a bare run adds the new default model ----

def test_a3_run_defaults_adds_opus_1m_where_the_line_names_none(world, monkeypatch):
    env, repo, put = world
    monkeypatch.chdir(repo)
    assert cli.run_defaults(str(repo), env, ["go on"])[0] == ["--model", "opus[1m]", "go on"]
    assert cli.run_defaults(str(repo), env, ["--model", "sonnet", "go on"])[0] \
        == ["--model", "sonnet", "go on"]
    put("repo", "session:\n  run: {model: null}\n")
    assert cli.run_defaults(str(repo), env, ["go on"])[0] == ["go on"]


# ---- acceptance 6: a layer's ceilings still win ----

def test_a6_a_user_ceilings_wins_on_both_windows(world):
    world[2]("user", "defaults:\n  ceilings: {context: 250000}\n")
    for w in (1000000, 200000):
        _engine(world, w)
        s = session(world)
        assert s["ceilings"] == {"context": 250000, "turns": 400}
        assert s["limits_source"] == f"user window:{w}"


def test_a6_a_project_ceilings_1m_wins_over_the_new_default(world):
    world[2]("local", "session:\n  ceilings_1m: {context: 250000, turns: 400}\n")
    _engine(world, 1000000)
    s = session(world, "frontier")
    assert s["ceilings"] == {"context": 250000, "turns": 400}
    assert s["limits_source"] == "config.local.yaml window:1000000"
    _engine(world, 200000)
    assert session(world, "frontier")["ceilings"] == K180
