"""Packet ux-hr-source: `config`'s house_rules row names only the layers that can set it.

R1: the row's values and source come from the shipped default, the user file's
`defaults.house_rules` and a profile body that states `keep`, never from a repo's file, its local
file or an overlay, in the dict and in `describe config --json`'s text alike. R2: under a `keep`
profile over the user's `off`, the block shows the user file's `off` and `value` the resolved `on`.

Every state is under the per-test temp roots (conftest); no test starts a `claude` or a `make`.
"""
import json
import os
import subprocess
from pathlib import Path

import pytest

from claude_session import plug, resolver

ROOT = Path(__file__).resolve().parents[1]
S = ROOT / "plugin" / "bin" / "agentik-session"
SHIPPED = str(resolver.SHIPPED)
SID = "uxhr-session-0001"


def _user_file(text):
    p = Path(os.environ["HOME"]) / ".claude" / "agentik" / "profiles.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def _repo(cwd, name, text):
    p = cwd / ".claude" / "agentik" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def _env(**extra):
    env = dict(os.environ)
    env.update(extra)
    return env


def _row(cwd, env):
    d, rc = plug.config_read(str(cwd), env, "house_rules")
    assert rc == 0, d
    assert len(d["settings"]) == 1, d["settings"]
    return d["settings"][0]


def _cli_row(cwd, env):
    p = subprocess.run([str(S), "describe", "config", "--json", "house_rules"], cwd=str(cwd),
                       env=env, capture_output=True, timeout=60)
    assert p.returncode == 0, p.stderr.decode()
    return json.loads(p.stdout.decode())["settings"][0]


def _shipped_line(n):
    return Path(SHIPPED).read_text().splitlines()[n - 1]


def _profile_of(n):
    """The shipped profile whose body holds line `n`."""
    lines = Path(SHIPPED).read_text().splitlines()[:n]
    return next(ln.strip().rstrip(":") for ln in reversed(lines)
                if ln.startswith("  ") and not ln.startswith("   ") and ln.rstrip().endswith(":"))


def _is_default(src):
    assert src["layer"] == "default" and src["path"] == SHIPPED, src
    assert _shipped_line(src["line"]).strip() == 'house_rules: "on"', src


@pytest.fixture
def cwd(tmp_path):
    c = tmp_path / "cwd"
    c.mkdir()
    return c


# ---- R1: no repo, local or overlay line is named --------------------------------------------


@pytest.mark.parametrize("where", ["repo", "local", "overlay"])
def test_r1_a_repo_local_or_overlay_off_is_not_the_source(cwd, where):
    env = _env()
    if where == "repo":
        _repo(cwd, "config.yaml", 'session:\n  house_rules: "off"\n')
    elif where == "local":
        _repo(cwd, "config.local.yaml", 'session:\n  house_rules: "off"\n')
    else:
        env = _env(CLAUDE_CODE_SESSION_ID=SID)
        ov = resolver.state_dir(env) / "overlays" / f"{SID}.json"
        ov.parent.mkdir(parents=True, exist_ok=True)
        ov.write_text(json.dumps({"house_rules": "off"}))
    for row in (_row(cwd, env), _cli_row(cwd, env)):
        assert row["value"] == "on"
        _is_default(row["source"])
        assert [v["layer"] for v in row["values"]] == ["default"], row["values"]


def test_r1_a_repos_defaults_or_profile_line_is_not_the_source(cwd):
    _repo(cwd, "config.yaml", 'defaults:\n  house_rules: "off"\nprofiles:\n  starter:\n'
                              '    house_rules: "off"\nsession:\n  house_rules: "off"\n')
    row = _row(cwd, _env())
    assert row["value"] == "on"
    _is_default(row["source"])


def test_r1_the_users_off_under_frontier_names_the_user_file(cwd):
    user = _user_file('defaults:\n  profile: frontier\n  house_rules: "off"\n')
    _repo(cwd, "config.yaml", 'session:\n  house_rules: "on"\n')
    for row in (_row(cwd, _env()), _cli_row(cwd, _env())):
        assert row["value"] == "off"
        assert row["source"] == {"layer": "user-defaults", "path": str(user), "line": 3}
        assert [v["layer"] for v in row["values"]] == ["default", "user-defaults"]


def test_r1_the_users_off_under_orchestrator_names_the_keep_line(cwd):
    _user_file('defaults:\n  profile: orchestrator\n  house_rules: "off"\n')
    _repo(cwd, "config.yaml", 'session:\n  house_rules: "off"\n')
    for row in (_row(cwd, _env()), _cli_row(cwd, _env())):
        assert row["value"] == "on"
        src = row["source"]
        assert src["layer"] == "profile" and src["path"] == SHIPPED, src
        assert _shipped_line(src["line"]).strip() == "house_rules: keep"
        assert _profile_of(src["line"]) == "orchestrator"
        assert [v["layer"] for v in row["values"]] == ["default", "user-defaults", "profile"]


def test_r1_a_users_keep_body_is_named(cwd):
    user = _user_file('defaults:\n  profile: frontier\n  house_rules: "off"\n'
                      'profiles:\n  frontier:\n    house_rules: keep\n')
    row = _row(cwd, _env())
    assert row["value"] == "on"
    assert row["source"] == {"layer": "user", "path": str(user), "line": 6}


# ---- R2: the block shows the user file's value -----------------------------------------------


def test_r2_under_keep_the_block_shows_the_files_off_and_value_the_resolved_on(cwd):
    _user_file('defaults:\n  profile: orchestrator\n  house_rules: "off"\n')
    row = _row(cwd, _env())
    assert row["value"] == "on"
    assert row["change"]["block"] == 'defaults:\n  house_rules: "off"'


def test_r2_outside_keep_the_block_is_the_value(cwd):
    _user_file('defaults:\n  profile: frontier\n  house_rules: "off"\n')
    row = _row(cwd, _env())
    assert row["value"] == "off" and row["change"]["block"] == 'defaults:\n  house_rules: "off"'
    _user_file('defaults:\n  profile: orchestrator\n')
    row = _row(cwd, _env())
    assert row["value"] == "on" and row["change"]["block"] == 'defaults:\n  house_rules: "on"'
