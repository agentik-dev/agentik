"""Packet ux-answers-hooks: the house rules gain one off setting (R1); a brief outranks the
helper paragraph (R2).

R1: the user file's `defaults.house_rules: off` turns off the Workflow denial and the family
rule, unless the session's profile states `house_rules: keep`. R2: SubagentStart's paragraph no
longer says it overrides a brief, and a read-only helper type gets none.

Every state is under the per-test temp roots (conftest); no test starts a `claude` or a `make`.
"""
import json
import os
from pathlib import Path

import pytest

from claude_session import hooks, plug, resolver, rules

SID = "uxah-session-0001"
WORKFLOW = {"tool_name": "Workflow", "session_id": SID, "tool_input": {"script": "x"}}


def _user_file(text):
    p = Path(os.environ["HOME"]) / ".claude" / "agentik" / "profiles.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def _resolve(tmp_path, profile, setting=None, repo=None):
    """Resolve the session under `profile`, the user file's `defaults.house_rules` set to
    `setting` (none: no user file), the repo's config.yaml to `repo`; write it as SessionStart
    does and return its `session` section."""
    if setting is not None:
        _user_file(f"defaults:\n  house_rules: {setting}\n")
    if repo is not None:
        d = tmp_path / ".claude" / "agentik"
        d.mkdir(parents=True, exist_ok=True)
        (d / "config.yaml").write_text(repo)
    r = resolver.resolve(tmp_path, SID, dict(os.environ), profile=profile)
    resolver.write(r, resolver.state_dir(os.environ))
    return r.sections["session"]


def _parent(model):
    d = hooks._session_dir(SID, os.environ)
    d.mkdir(parents=True, exist_ok=True)
    for name in ("model.json", "meter.json"):
        (d / name).write_text(json.dumps({"model": model}))


def _denied(out):
    return (out.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny"


def _workflow():
    return hooks.pre_tool_use(dict(WORKFLOW))


def _opus_under_sonnet():
    _parent("claude-sonnet-5")
    return hooks.pre_tool_use({"tool_name": "Agent", "session_id": SID,
                               "tool_input": {"prompt": "p", "description": "d",
                                              "model": "opus"}})


# ---- R1: the setting, and the profiles that keep the rules ----------------------------------

def test_r1_the_rules_hold_with_no_resolved_file():
    assert _denied(_workflow())
    assert _denied(_opus_under_sonnet())


@pytest.mark.parametrize("profile", ["frontier", "starter", "orchestrator"])
def test_r1_the_rules_hold_with_no_setting(tmp_path, profile):
    s = _resolve(tmp_path, profile)
    assert s["house_rules"] == "on"
    assert _denied(_workflow())
    assert _denied(_opus_under_sonnet())


@pytest.mark.parametrize("profile", ["frontier", "starter"])
def test_r1_off_turns_both_off_under_a_profile_that_honours_it(tmp_path, profile):
    s = _resolve(tmp_path, profile, "off")
    assert s["house_rules"] == "off"
    assert not _denied(_workflow())
    assert not _denied(_opus_under_sonnet())


@pytest.mark.parametrize("profile", ["orchestrator", "orchestrator-opus", "builder", "packets",
                                     "review", "security-review"])
def test_r1_a_profile_that_keeps_them_outranks_off(tmp_path, profile):
    s = _resolve(tmp_path, profile, "off")
    assert s["house_rules"] == "on" and "keep" in s["house_rules_source"]
    assert _denied(_workflow())
    if profile != "security-review":         # its own pin rule denies any call naming a model
        assert _denied(_opus_under_sonnet())


def test_r1_the_seven_profiles_state_keep_and_no_other_does():
    shipped = resolver._read_shipped([])["profiles"]
    keep = sorted(n for n, b in shipped.items() if (b or {}).get("house_rules") == "keep")
    assert keep == sorted(["orchestrator", "orchestrator-opus", "builder", "packets", "review",
                           "security-review", "service"])


def test_r1_on_is_the_same_as_no_setting(tmp_path):
    s = _resolve(tmp_path, "frontier", "on")
    assert s["house_rules"] == "on"
    assert _denied(_workflow())


def test_r1_a_repos_file_cannot_turn_them_off(tmp_path):
    s = _resolve(tmp_path, "frontier", repo="session:\n  house_rules: off\n")
    assert s["house_rules"] == "on"
    assert _denied(_workflow())


def test_r1_a_bad_value_refuses_the_resolve(tmp_path):
    with pytest.raises(resolver.ResolveError, match="house_rules"):
        _resolve(tmp_path, "frontier", "maybe")


def test_r1_rules_says_which_is_in_force_and_why(tmp_path):
    text = rules.render(_resolve(tmp_path, "frontier", "off"))
    assert "house rules: off (the user file's defaults.house_rules: off)" in text
    text = rules.render(_resolve(tmp_path, "orchestrator", "off"))
    assert "house rules: on (profile orchestrator states house_rules: keep)" in text
    (Path(os.environ["HOME"]) / ".claude" / "agentik" / "profiles.yaml").unlink()
    text = rules.render(_resolve(tmp_path, "frontier"))
    assert "house rules: on (the default; the user file's defaults.house_rules: off turns" in text


# ---- R2: a brief outranks the paragraph; a read-only type gets none -------------------------

def _refuse():
    d = hooks._session_dir(SID, os.environ)
    d.mkdir(parents=True, exist_ok=True)
    (d / "resolved.json").write_text(json.dumps({"session": {"helpers": {"wait": "refuse"}}}))


def _start(kind, cwd=None):
    payload = {"session_id": SID, "agent_id": "agent-uxah-1", "agent_type": kind,
               "hook_event_name": "SubagentStart"}
    if cwd is not None:
        payload["cwd"] = str(cwd)
    out = hooks.subagent_start(payload, dict(os.environ))
    return (out.get("hookSpecificOutput") or {}).get("additionalContext")


def _agent(tmp_path, name, front):
    (tmp_path / ".git").mkdir(exist_ok=True)
    d = tmp_path / ".claude" / "agents"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.md").write_text(f"---\nname: {name}\n{front}---\nA helper.\n")


@pytest.mark.parametrize("kind", ["relay:builder", "general-purpose"])
def test_r2_a_builder_type_gets_the_paragraph_without_the_override(kind):
    _refuse()
    ctx = _start(kind)
    assert ctx and ctx.startswith("agentik-session: you are a helper, and a helper never waits.")
    assert "overrides a brief" not in ctx and "bars the verb" not in ctx
    assert "overrides" not in hooks.HELPER_START


@pytest.mark.parametrize("kind", ["Explore", "Plan"])
def test_r2_a_read_only_built_in_type_gets_none(kind):
    _refuse()
    assert _start(kind) is None


def test_r2_an_agent_file_with_no_bash_gets_none(tmp_path):
    _refuse()
    _agent(tmp_path, "reader", "tools: Read, Grep, Glob\n")
    assert _start("reader", tmp_path) is None


@pytest.mark.parametrize("front", ["tools: Read, Bash, Grep\n", "tools: [Read, Bash(git:*)]\n",
                                   "model: opus\n", "tools:\n  - Read\n"])
def test_r2_an_agent_file_with_bash_or_no_list_on_one_line_gets_it(tmp_path, front):
    _refuse()
    _agent(tmp_path, "worker", front)
    assert _start("worker", tmp_path)


# ---- fix of review 1 ------------------------------------------------------------------------
def _unclosed(tmp_path, name, body):
    (tmp_path / ".git").mkdir(exist_ok=True)
    d = tmp_path / ".claude" / "agents"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(body)
    return d / name


def _spawn(tmp_path, kind):
    return hooks.pre_tool_use({"tool_name": "Agent", "session_id": SID, "cwd": str(tmp_path),
                               "tool_input": {"prompt": "p", "description": "d",
                                              "subagent_type": kind}}, dict(os.environ))


def test_f1_an_unclosed_block_is_no_frontmatter_in_the_three_value_shape(tmp_path):
    p = _unclosed(tmp_path, "notes.md", "---\nUse general-purpose for searches.\n")
    assert hooks._front(str(p)) == (None, None, None)


@pytest.mark.parametrize("name,body,kind", [
    ("notes.md", "---\nUse general-purpose for searches.\n", "general-purpose"),
    ("scout.md", "---\nname: scout\nmodel: haiku\n", "scout")])
def test_f1_a_spawn_beside_an_unclosed_agent_file_is_not_denied(tmp_path, name, body, kind):
    _unclosed(tmp_path, name, body)
    assert not _denied(_spawn(tmp_path, kind))


def _house_row(cwd):
    d, rc = plug.config_read(str(cwd), dict(os.environ))
    assert rc == 0, d
    return [s for s in d["settings"] if s["key"] == "house_rules"][0]


def test_f2_config_names_the_user_files_defaults_and_following_it_resolves(tmp_path):
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    row = _house_row(cwd)
    change = row["change"]
    user = Path(os.environ["HOME"]) / ".claude" / "agentik" / "profiles.yaml"
    assert change["kind"] == "edit" and change["path"] == str(user)
    assert change["block"] == 'defaults:\n  house_rules: "on"'
    assert "profiles" not in change["block"]
    assert "keep" in change["note"]
    assert row["choices"] == ["on", "off"]
    user.parent.mkdir(parents=True, exist_ok=True)
    user.write_text(change["block"].replace('"on"', '"off"') + "\n")   # what the user does
    r = resolver.resolve(cwd, SID, dict(os.environ), profile="frontier")
    assert r.sections["session"]["house_rules"] == "off"
    assert _house_row(cwd)["change"]["block"] == 'defaults:\n  house_rules: "off"'
