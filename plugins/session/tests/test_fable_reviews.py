"""Row s2-fable-reviews-under-opus: an Opus session may start a Fable reviewer (items 1 to 5).

1: `helpers.fable` (off or review) and `helpers.fable_max` (2), set by the user's file and the
profile alone. 2: under review, a main thread's Fable helper passes as a reviewer type alone.
3: the count, under a lock, in the session's folder. 4: the words. 5: off is the base.

Every state is under conftest's temp HOME and state root; the project and the user's config
folder are under tmp_path, with made-up type names. No test starts a `claude` or a `make`.
"""
import fcntl
import json
import os
import re
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from claude_session import config, hooks, plug, resolver, rules

SID = "fable-rev-0000-1111-2222"
OPUS, FABLE = "claude-opus-5-5", "claude-fable-5-2"
READER = "Read, Grep, Glob, Write, Bash"


@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    for k in ("CLAUDE_SESSION_CONFIG", "CLAUDE_SESSION_PROFILE", "CLAUDE_PROJECT_DIR",
              "CLAUDE_CODE_SUBAGENT_MODEL", "AGENTIK_SECURITY_RUN", "CLAUDE_SESSION_CHAIN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    repo = tmp_path / "repo"
    repo.mkdir()
    config.ensure_dirs()
    return SimpleNamespace(tmp=tmp_path, cfg=cfg, repo=repo)


def sdir():
    d = hooks._session_dir(SID, os.environ)
    d.mkdir(parents=True, exist_ok=True)
    return d


def session(model=OPUS, fable="review", top=2, **more):
    for name in ("model.json", "meter.json"):
        (sdir() / name).write_text(json.dumps({"model": model}))
    h = {"wait": "allow", **({} if fable is None else {"fable": fable, "fable_max": top})}
    (sdir() / "resolved.json").write_text(json.dumps({"session": {"helpers": h, **more}}))


def agent(w, name, model="fable", tools=READER):
    p = w.repo / ".claude" / "agents" / f"{name}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    line = "" if tools is None else f"tools: {tools}\n"
    p.write_text(f"---\nname: {name}\ndescription: d\nmodel: {model}\n{line}---\nbody\n")


def call(w, ti, **extra):
    payload = {"tool_name": "Agent", "session_id": SID, "cwd": str(w.repo),
               "tool_input": {"prompt": "p", "description": "d", **ti}, **extra}
    return hooks.pre_tool_use(payload, os.environ)


def reason(out):
    hso = out.get("hookSpecificOutput") or {}
    return hso.get("permissionDecisionReason") if hso.get("permissionDecision") == "deny" \
        else None


def used():
    return json.loads((sdir() / hooks.FABLE_COUNT).read_text())["used"]


# ---- 1: the setting -----------------------------------------------------------------------

def _user_file(text):
    p = Path(os.environ["HOME"]) / ".claude" / "agentik" / "profiles.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def _resolve(w, user=None, repo=None, local=None):
    if user is not None:
        _user_file(user)
    for name, text in (("config.yaml", repo), ("config.local.yaml", local)):
        if text is not None:
            d = w.repo / ".claude" / "agentik"
            d.mkdir(parents=True, exist_ok=True)
            (d / name).write_text(text)
    r = resolver.resolve(w.repo, SID, dict(os.environ), profile="frontier")
    return r.sections["session"]


def test_1_as_it_ships_off_and_two(world):
    s = _resolve(world)
    assert s["helpers"] == {"wait": "refuse"} and "helpers_fable_source" not in s   # the base
    assert hooks._fable_setting(None) == ("off", 2)
    assert "fable helpers: off, 0 of 2 used (the default)" in rules.render(s)


def test_1_the_users_defaults_and_profile_set_it(world):
    s = _resolve(world, "defaults:\n  helpers: {fable: review, fable_max: 3}\n")
    assert (s["helpers"]["fable"], s["helpers"]["fable_max"]) == ("review", 3)
    assert s["helpers_fable_source"] == "the user file's defaults"
    s = _resolve(world, "profiles:\n  frontier:\n    helpers: {fable: review}\n")
    assert s["helpers"]["fable"] == "review"
    assert s["helpers_fable_source"] == "the user file's profile frontier"


@pytest.mark.parametrize("where", ["repo", "local"])
def test_1_a_repositorys_file_cannot_set_either(world, where):
    text = "session:\n  helpers: {fable: review, fable_max: 40}\n"
    s = _resolve(world, **{where: text})
    assert "fable" not in s["helpers"] and "fable_max" not in s["helpers"], s["helpers"]
    s = _resolve(world, "defaults:\n  helpers: {fable_max: 1}\n", **{where: text})
    assert (s["helpers"]["fable"], s["helpers"]["fable_max"]) == ("off", 1)


@pytest.mark.parametrize("body", ["{fable: maybe}", "{fable_max: -1}", "{fable_max: true}"])
def test_1_a_bad_value_refuses_the_resolve(world, body):
    with pytest.raises(resolver.ResolveError, match=r"helpers\.fable"):
        _resolve(world, f"defaults:\n  helpers: {body}\n")


def test_1_rules_status_and_describe_show_both_and_the_count(world):
    s = _resolve(world, "defaults:\n  helpers: {fable: review}\n")
    text = rules.render(s, fable_used=(1, None))
    assert ("fable helpers: review, 1 of 2 used (the user file's defaults): a session of a "
            "lower family may start") in text
    assert "a repository's file cannot" in text
    assert "fable helpers: off, count not read (the default)" in rules.fable_line({}, None)
    d, rc = plug.config_read(str(world.repo), dict(os.environ), "helpers.fable")
    assert rc == 0, d
    row = d["settings"][0]
    assert row["value"] == "review", row
    assert "a repo's file" in json.dumps(row), row
    d, rc = plug.config_read(str(world.repo), dict(os.environ), "helpers.fable_max")
    assert rc == 0 and d["settings"][0]["value"] == 2, d


def metered():
    """A whole meter.json, which `status` needs, from the meter's own fixture."""
    from claude_session import meter
    fx = Path(__file__).parent / "fixtures" / "meter" / "under-80.jsonl"
    m = meter.parse(fx, {}, meter.limits_for(sdir(), os.environ)).as_dict()
    (sdir() / "meter.json").write_text(json.dumps({**m, "model": OPUS}))


def printed(w, monkeypatch, capsys, verb):
    """The lines that `rules` or `status` prints; a traceback fails the test."""
    from claude_session import cli
    monkeypatch.chdir(w.repo)
    capsys.readouterr()
    assert cli.main([verb]) == 0
    return capsys.readouterr().out.splitlines()


def said(w, monkeypatch, capsys, verb):
    """The one `fable helpers:` line among them."""
    line, = [x for x in printed(w, monkeypatch, capsys, verb) if x.startswith("fable helpers: ")]
    return line


def test_1_status_prints_the_line(world, monkeypatch, capsys):
    """Silent at the shipped default with nothing counted; where it prints, right after `mod:`."""
    session(fable=None)
    metered()
    out = printed(world, monkeypatch, capsys, "status")
    assert "fable" not in "\n".join(out[1:]), out
    at = [x.split(":")[0] for x in out].index("mod")
    said(world, monkeypatch, capsys, "rules")                       # which says it always
    (sdir() / hooks.FABLE_COUNT).write_text('{"used": 1}\n')        # counted under a setting since gone
    assert "off, 1 of 2 used (the default)" in said(world, monkeypatch, capsys, "status")
    (sdir() / hooks.FABLE_COUNT).unlink()
    for fable, top in (("off", 2), ("review", 2)):                  # set, to the default's words too
        session(fable=fable, top=top, helpers_fable_source="the user file's defaults")
        metered()
        assert f"{fable}, 0 of {top} used (the user" in said(world, monkeypatch, capsys, "status")
    (sdir() / hooks.FABLE_COUNT).write_text('{"used": 1}\n')
    assert "fable helpers: review, 1 of 2 used (the user" in said(world, monkeypatch, capsys, "status")
    after = printed(world, monkeypatch, capsys, "status")
    assert after[at].startswith("mod:") and after[at + 1].startswith("fable helpers:"), after


# ---- 2: the rule ----------------------------------------------------------------------------

def test_2_a_reviewer_type_passes_and_says_its_count(world):
    session()
    agent(world, "checker")
    out = call(world, {"subagent_type": "checker"})
    assert reason(out) is None, out
    assert "Fable review 1 of 2" in out.get("systemMessage", ""), out
    assert used() == 1


def test_2_a_call_naming_fable_with_a_reviewer_type_passes(world):
    session()
    agent(world, "checker", model="opus")
    assert reason(call(world, {"subagent_type": "checker", "model": "fable"})) is None


@pytest.mark.parametrize("tool", ["Edit", "MultiEdit", "NotebookEdit", "Agent", "Task",
                                  "Workflow", "Edit(src/**)"])
def test_2_a_type_that_can_edit_or_spawn_is_no_reviewer(world, tool):
    session()
    agent(world, "builder", tools=f"Read, {tool}, Bash")
    r = reason(call(world, {"subagent_type": "builder"}))
    assert r and "starts only as a reviewer" in r and tool.split("(")[0] in r, r
    assert "Name model: 'opus'" in r
    assert not (sdir() / hooks.FABLE_COUNT).exists()


def test_2_no_tools_list_no_type_or_a_missing_type_is_no_reviewer(world):
    session()
    agent(world, "plain", tools=None)
    assert "no tools list" in reason(call(world, {"subagent_type": "plain"}))
    assert "no agent type" in reason(call(world, {"model": "fable"}))
    assert "no definition" in reason(call(world, {"subagent_type": "ghost", "model": "fable"}))


def test_2_a_helpers_own_call_is_refused_as_now(world):
    session()
    agent(world, "checker")
    r = reason(call(world, {"subagent_type": "checker"}, agent_id="a1", agent_type="x"))
    assert r and "starts only under a Fable session" in r, r


def test_2_a_profiles_pin_still_wins(world):
    session(helpers_pin=None)
    d = json.loads((sdir() / "resolved.json").read_text())
    d["session"]["helpers"]["model"] = OPUS
    (sdir() / "resolved.json").write_text(json.dumps(d))
    agent(world, "checker")
    assert "pins every helper" in reason(call(world, {"subagent_type": "checker"}))


# ---- 3: the count ---------------------------------------------------------------------------

def test_3_the_count_refuses_past_its_max_and_names_the_setting(world):
    session()
    agent(world, "checker")
    for _ in range(2):
        assert reason(call(world, {"subagent_type": "checker"})) is None
    r = reason(call(world, {"subagent_type": "checker"}))
    assert "this session has used 2 of its 2 Fable reviews (helpers.fable_max: 2)" in r, r
    assert "user file's defaults or the session's profile" in r
    assert used() == 2


def test_3_the_count_survives_a_resume(world):
    session()
    agent(world, "checker")
    assert reason(call(world, {"subagent_type": "checker"})) is None
    session()                                   # SessionStart writes its file again
    assert reason(call(world, {"subagent_type": "checker"})) is None
    assert reason(call(world, {"subagent_type": "checker"}))
    assert used() == 2


def test_3_two_calls_at_once_cannot_both_take_the_last(world, monkeypatch):
    session(top=1)
    agent(world, "checker")
    read = hooks._fable_read

    def slow(d, day):                           # widen the read-then-write window
        n = read(d, day)
        threading.Event().wait(0.05)
        return n
    monkeypatch.setattr(hooks, "_fable_read", slow)
    outs = []
    ts = [threading.Thread(target=lambda: outs.append(call(world, {"subagent_type": "checker"})))
          for _ in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(20)
    assert sum(reason(o) is None for o in outs) == 1, outs
    assert used() == 1


@pytest.mark.parametrize("bad", ["garbage", '{"used": -1}', '{"used": true}', "dir"])
def test_3_a_state_that_cannot_be_read_refuses(world, bad):
    session()
    agent(world, "checker")
    p = sdir() / hooks.FABLE_COUNT
    p.mkdir() if bad == "dir" else p.write_text(bad)
    r = reason(call(world, {"subagent_type": "checker"}))
    assert r and "cannot be read" in r and "Name model: 'opus'" in r, r


# ---- fix 1, item 1: the list of reviewer tools, and only a form read for certain -------------

def raw(w, front, name="checker"):
    p = w.repo / ".claude" / "agents" / f"{name}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(f"---\nname: checker\nmodel: fable\n{front}\n---\nbody\n".encode())


@pytest.mark.parametrize("front", [
    "tools: Read, Grep, Glob, LS, NotebookRead, Bash, BashOutput, KillShell, Write, TaskStop, "
    "WebFetch, WebSearch", "tools: Read", "tools: [Read, Grep]",
    "tools: ['Read', \"Bash\"]", 'tools: "Read, Grep"', "tools: Read, Bash(git log:*)",
    "description: 'it''s one'\ntools: Read\nskills: [a, b]\nhooks:\n  Stop: x\n# note",
    "tools: Read\r"])
def test_f1_a_list_of_reviewer_tools_passes(world, front):
    session()
    raw(world, front)
    assert reason(call(world, {"subagent_type": "checker"})) is None


@pytest.mark.parametrize("front,says", [
    ("tools: # the list\n  - Read\n  - Edit", "goes on past its own line"),
    ("tools: [Read,\n  Edit, Agent]", "goes on past its own line"),
    ("tools: [Read,\nEdit, Agent]", "a line is no `key: value`"),
    ("tools: Read, Grep,\n  Edit, Agent", "goes on past its own line"),
    ("tools: Read, Grep,\n\n  Edit, Agent", "goes on past its own line"),
    ("tools: >\n  Read, Edit, Agent", "goes on past its own line"),
    ("tools: |", "block form"), ("tools: >-", "block form"),
    ("tools:\n  - Read", "goes on past its own line"),
    ("tools:\n- Read", "a line is no `key: value`"),
    ("tools: null", "no tools list"), ("tools: ~", "no tools list"), ("tools:", "no tools list"),
    ("tools: []", "no tools list"), ("description: d", "no tools list"),
    ("tools: Read\ntools: Read, Edit", "states tools twice"),
    ("tools: Read\n\"tools\": Read, Edit", "a line is no `key: value`"),
    ("tools: Read # Edit", "a comment in it"), ("tools: # none", "a comment in it"),
    ("tools: [Read, Grep", "bracket left open"),
    ("tools: '*'", "lists * among"), ("tools: *", "lists * among"),
    ("tools: Read, edit, agent", "lists edit among"), ("tools: read", "lists read among"),
    ("tools: Read, mcp__fs__edit_file", "lists mcp__fs__edit_file among"),
    ("tools: Read, mcp__*", "lists mcp__* among"), ("tools: Read, Skill", "lists Skill among"),
    ("tools: Read, Edit\ndisallowedTools: Edit", "lists Edit among"),
    ("tools: Read Edit", "lists Read Edit among"), ("tools: Read,", "lists an empty entry among"),
    ("tools: Read(a, Edit)", "lists Read(a among"),
    ("description: \"a\ntools: Read\nb\"", "the value of description may not end"),
    ("description: a ---\ntools: Read", "holds `---`"),
    ("description: a\u2028tools: Read", "control character")])
def test_f1_any_other_word_or_form_refuses_and_is_named(world, front, says):
    session()
    raw(world, front)
    r = reason(call(world, {"subagent_type": "checker"}))
    assert r and "starts only as a reviewer" in r and says in r, r
    assert not (sdir() / hooks.FABLE_COUNT).exists()


@pytest.mark.parametrize("key,front", [
    ("memory", "memory: user\ntools: Read"), ("memory", "tools: Read\nmemory:\n  scope: user"),
    ("memory", "tools: Read\nmemory:"), ("mcpServers", "mcpServers: [files]\ntools: Read"),
    ("mcpServers", "mcpServers: {files: {}}\ntools: Read"),
    ("mcpServers", "tools: Read\nmcpServers:\n  files:\n    command: x")])
def test_f1_a_type_that_states_memory_or_mcp_servers_is_no_reviewer(world, key, front):
    session()
    raw(world, front)
    r = reason(call(world, {"subagent_type": "checker"}))
    assert r and f"states {key}, which gives it tools its list does not name" in r, r
    assert not (sdir() / hooks.FABLE_COUNT).exists()


@pytest.mark.parametrize("front", [
    "memoryNotes: user", "mcpServer: files", "hooks:\n  memory: user\n  mcpServers: x",
    "description: memory and mcpServers"])
def test_f1_a_key_that_only_looks_like_them_passes(world, front):
    session()
    raw(world, front + "\ntools: Read")
    assert reason(call(world, {"subagent_type": "checker"})) is None


def test_f1_this_repositorys_two_reviewers_pass_and_its_builder_does_not(world):
    plugins = Path(__file__).resolve().parents[2]
    (world.cfg / "plugins").mkdir()
    (world.cfg / "plugins" / "installed_plugins.json").write_text(json.dumps({"plugins": {
        f"{n}@m": [{"installPath": str(plugins / n / "plugin")}] for n in ("relay", "session")}}))
    session()
    for typ in ("relay:adversary", "session:security-reviewer"):
        assert reason(call(world, {"subagent_type": typ, "model": "fable"})) is None, typ
    r = reason(call(world, {"subagent_type": "relay:builder", "model": "fable"}))
    assert "lists Edit among its tools" in r, r


def test_f5_each_definition_in_one_folder_is_judged(world):       # G3
    session()
    raw(world, "tools: Read", "one")
    raw(world, "tools: Read", "two")
    assert reason(call(world, {"subagent_type": "checker"})) is None
    for name in ("one", "two"):                 # whichever the folder lists first
        raw(world, "tools: Read", "one")
        raw(world, "tools: Read", "two")
        raw(world, "tools: Edit", name)
        assert "lists Edit" in reason(call(world, {"subagent_type": "checker"})), name


# ---- fix 1, item 3: one count for a chain and a local day -----------------------------------

def chained(monkeypatch, name="night", home=True):
    monkeypatch.setenv("CLAUDE_SESSION_CHAIN", name)
    d = resolver.state_dir(os.environ) / "respawn" / name
    if home:
        d.mkdir(parents=True, exist_ok=True)
    return d


def start(w, monkeypatch, sid):
    """One session of the chain: its own id and folder, then one reviewer call."""
    monkeypatch.setitem(globals(), "SID", sid)
    session()
    return reason(call(w, {"subagent_type": "checker"}))


def test_f3_forty_sessions_of_one_chain_share_one_count(world, monkeypatch):
    agent(world, "checker")
    home = chained(monkeypatch)
    got = [start(world, monkeypatch, f"chain-{i:04d}-1111") for i in range(40) for _ in range(3)]
    assert sum(r is None for r in got) == 2
    day = time.strftime("%Y-%m-%d")
    assert f"chain night has used 2 of its 2 Fable reviews for {day}" in got[-1], got[-1]
    assert json.loads((home / "fable.json").read_text()) == {"days": {day: 2}}
    assert not (sdir() / "fable.json").exists()


def test_f3_the_next_day_starts_at_0_and_a_clock_set_back_gives_none(world, monkeypatch):
    agent(world, "checker")
    chained(monkeypatch)
    days = ["2027-03-04"]
    monkeypatch.setattr(hooks, "_fable_day", lambda: days[0])

    def passes(day, n=3):
        days[0] = day
        return sum(start(world, monkeypatch, f"chain-{day}-{i}") is None for i in range(n))
    assert passes("2027-03-04") == 2
    assert passes("2027-03-03") == 0            # set back to a day that had used none
    assert passes("2027-03-05", 1) == 1         # the next day starts at 0
    assert passes("2027-03-04") == 0            # set back to the day used up
    assert passes("2027-03-05") == 1


def test_f3_two_chains_do_not_share_and_outside_one_it_is_the_sessions(world, monkeypatch):
    agent(world, "checker")
    for name in ("night", "day"):
        chained(monkeypatch, name)
        assert [start(world, monkeypatch, "chain-both-1111") is None for _ in range(3)] == \
            [True, True, False]
    monkeypatch.delenv("CLAUDE_SESSION_CHAIN")
    assert start(world, monkeypatch, "chain-both-1111") is None
    assert used() == 1


@pytest.mark.parametrize("name,home,says", [
    ("night", False, "the folder of chain night is missing"),
    ("../night", False, "holds no chain's name"), ("..", False, "holds no chain's name"),
    ("a b", False, "holds no chain's name")])
def test_f3_a_chain_with_no_folder_or_no_plain_name_refuses(world, monkeypatch, name, home, says):
    agent(world, "checker")
    chained(monkeypatch, name, home)
    r = start(world, monkeypatch, "chain-none-1111")
    assert r and says in r and "refuses" in r, r


@pytest.mark.parametrize("text", ["garbage", '{"used": 1}', '{"days": {"x": 1}}',
                                  '{"days": {"2027-03-04": -1}}', '{"days": {"2027-03-04": true}}'])
def test_f3_a_chains_count_that_cannot_be_read_refuses(world, monkeypatch, text):
    agent(world, "checker")
    (chained(monkeypatch) / "fable.json").write_text(text)
    r = start(world, monkeypatch, "chain-bad-1111")
    assert r and "in the chain's folder, cannot be read" in r, r


def test_f3_a_chains_folder_that_cannot_be_written_refuses(world, monkeypatch):
    agent(world, "checker")
    home = chained(monkeypatch)
    home.chmod(0o500)
    try:
        r = start(world, monkeypatch, "chain-ro-1111")
    finally:
        home.chmod(0o700)
    assert r and "its count could not be kept" in r, r


# ---- fix 1, items 4 and 5: the order, the words, and the guards with no test ----------------

def test_f4_a_call_the_role_rule_refuses_uses_none(world):
    session(posture="deny", tiers={"lookup": {"model": "haiku"}})
    agent(world, "checker")
    for _ in range(3):
        r = reason(call(world, {"subagent_type": "checker", "prompt": "tier: lookup\nx"}))
        assert "names tier: lookup" in r, r
    assert not (sdir() / hooks.FABLE_COUNT).exists()
    assert reason(call(world, {"subagent_type": "checker"})) is None and used() == 1


@pytest.mark.parametrize("fam", ["sonnet", "haiku", "opus"])
def test_f6_the_new_lines_name_the_sessions_own_family(world, fam):
    session(model=f"claude-{fam}-5", top=0)
    agent(world, "checker")
    agent(world, "builder", tools="Read, Edit")
    for typ in ("builder", "checker"):          # no reviewer, then none left
        assert f"Name model: '{fam}' on the call" in reason(call(world, {"subagent_type": typ}))
    (sdir() / hooks.FABLE_COUNT).write_text("torn")
    assert f"Name model: '{fam}' on the call" in reason(call(world, {"subagent_type": "checker"}))
    assert reason(call(world, {"subagent_type": "builder", "model": fam})) is None


@pytest.mark.parametrize("fable", ["off", "review"])
def test_f7_with_the_house_rules_off_the_line_says_so(world, fable):
    line = rules.fable_line({"house_rules": "off", "helpers": {"fable": fable}}, 0)
    assert "the house rules are off, so a Fable helper starts unchecked and uncounted" in line
    assert "only" not in line.split(":", 2)[2].split(";")[0], line


def test_f8_a_change_holds_from_the_next_session_or_the_next_set(world):
    session(top=0)
    agent(world, "checker")
    words = "holds from the next session or the next `set`"
    assert words in reason(call(world, {"subagent_type": "checker"}))
    d, _ = plug.config_read(str(world.repo), dict(os.environ), "helpers.fable_max")
    assert words in d["settings"][0]["change"]["note"]


@pytest.mark.parametrize("model", [None, "some-other-model"])
def test_f5_a_session_of_no_known_or_ranked_family_gets_no_reviewer(world, model):    # G2
    session()
    for name in ("model.json", "meter.json"):
        (sdir() / name).unlink() if model is None else \
            (sdir() / name).write_text(json.dumps({"model": model}))
    agent(world, "checker")
    r = reason(call(world, {"subagent_type": "checker"}))
    assert r and "starts only under a Fable session" in r, r
    assert not (sdir() / hooks.FABLE_COUNT).exists()


def test_f5_a_count_that_cannot_be_written_refuses(world):        # G8
    session()
    agent(world, "checker")
    (sdir() / f".{hooks.FABLE_COUNT}.{os.getpid()}.tmp").mkdir()
    r = reason(call(world, {"subagent_type": "checker"}))
    assert r and "its count could not be kept" in r, r
    assert not (sdir() / hooks.FABLE_COUNT).exists()


def test_f5_a_lock_held_past_the_wait_refuses(world, monkeypatch):       # G9
    session()
    agent(world, "checker")
    monkeypatch.setattr(hooks, "FABLE_LOCK_WAIT", 0.05)
    with open(sdir() / hooks.FABLE_LOCK, "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        r = reason(call(world, {"subagent_type": "checker"}))
    assert r and "lock was held for 0.05 s" in r, r
    assert reason(call(world, {"subagent_type": "checker"})) is None


# ---- fix 1, item 2: describe config gives both rows always ----------------------------------

def _rows(w):
    out = []
    for key in ("helpers.fable", "helpers.fable_max"):
        d, rc = plug.config_read(str(w.repo), dict(os.environ), key)
        assert rc == 0 and len(d["settings"]) == 1, d
        out.append(d["settings"][0])
    return out


def test_f2_with_nothing_set_both_rows_their_defaults_and_the_count(world):
    for row, want in zip(_rows(world), ("off", 2)):
        assert (row["value"], row["default"]) == (want, want), row
        assert row["source"]["layer"] == "default" and row["used"] == 0
        assert row["values"] == [{"layer": "default", "value": want, "path": None, "line": None}]
        assert "0 of 2 used by this session" in row["change"]["note"]


def test_f2_the_count_in_force_is_given_in_and_out_of_a_chain(world, monkeypatch):
    _user_file("defaults:\n  helpers: {fable: review}\n")
    (sdir() / hooks.FABLE_COUNT).write_text('{"used": 1}\n')
    for row in _rows(world):
        assert row["used"] == 1 and "1 of 2 used by this session" in row["change"]["note"], row
    day = time.strftime("%Y-%m-%d")
    (chained(monkeypatch) / "fable.json").write_text(json.dumps({"days": {day: 2}}))
    for row in _rows(world):
        assert row["used"] == 2 and "2 of 2 used today by chain night" in row["change"]["note"]
    (chained(monkeypatch) / "fable.json").write_text("torn")
    assert [r["used"] for r in _rows(world)] == [None, None]
    assert "count not read" in _rows(world)[0]["change"]["note"]


@pytest.mark.parametrize("name", ["config.yaml", "config.local.yaml"])
def test_f2_a_repositorys_file_alone_is_said_to_set_neither(world, name):
    d = world.repo / ".claude" / "agentik"
    d.mkdir(parents=True)
    (d / name).write_text("session:\n  helpers: {fable: review, fable_max: 40}\n")
    for row, want in zip(_rows(world), ("off", 2)):
        assert row["value"] == want and [v["layer"] for v in row["values"]] == ["default"], row
        note = row["change"]["note"]
        assert str(d / name) in note and "a repository's file cannot set it" in note, note


@pytest.mark.parametrize("verb", ["rules", "status"])
def test_f2_rules_and_status_say_the_chains_count(world, monkeypatch, capsys, verb):
    session(fable=None)
    metered()
    day = time.strftime("%Y-%m-%d")
    (chained(monkeypatch) / "fable.json").write_text(json.dumps({"days": {day: 1}}))
    assert "fable helpers: off, 1 of 2 used today by chain night (the default)" in \
        said(world, monkeypatch, capsys, verb)
    assert hooks._fable_day() == day and re.fullmatch(r"\d{4}-\d\d-\d\d", day)


# ---- fix 2, item 1: a count that cannot be reached is None, and ends no verb in a traceback ---

@pytest.mark.parametrize("fable", [None, "review"])
@pytest.mark.parametrize("where,mode", [("parent", 0), ("parent", 0o400), ("home", 0)])
def test_r1_a_chains_count_out_of_reach_is_not_read_and_no_traceback(
        world, monkeypatch, capsys, where, mode, fable):
    session(fable=fable)
    metered()
    agent(world, "checker")
    home = chained(monkeypatch)
    (home / hooks.FABLE_COUNT).write_text(json.dumps({"days": {hooks._fable_day(): 1}}))
    shut = home.parent if where == "parent" else home
    shut.chmod(mode)
    try:
        assert ", count not read (" in said(world, monkeypatch, capsys, "rules")
        if fable == "review":
            assert ", count not read (" in said(world, monkeypatch, capsys, "status")
        else:                                   # at the default an unread count tells nothing
            out = printed(world, monkeypatch, capsys, "status")
            assert not [x for x in out if x.startswith("fable helpers")], out
        for row in _rows(world):
            assert row["used"] is None and "count not read" in row["change"]["note"], row
        r = reason(call(world, {"subagent_type": "checker"}))
    finally:
        shut.chmod(0o700)
    assert r, "the launch passed"
    if fable == "review":
        assert "PermissionError" in r, r


def test_r1_the_sessions_own_count_out_of_reach_is_not_read(world):
    sdir().chmod(0)
    try:
        assert hooks.fable_used(sdir_path(), os.environ) == (None, None)
    finally:
        sdir_path().chmod(0o700)
    assert hooks.fable_used(sdir_path(), os.environ) == (0, None)           # a missing file is 0
    assert hooks.fable_used(sdir_path() / "gone", os.environ) == (0, None)  # and a missing folder


def sdir_path():
    return hooks._session_dir(SID, os.environ)


# ---- fix 2, item 2: whose count a shell outside the session is given ------------------------

def outside(monkeypatch, **env):
    """The person's own terminal: no session id and no chain in it, but for `env`."""
    for k in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_CHAIN"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)


def sitting(name, **doc):
    from claude_session import gate
    d = resolver.state_dir(os.environ) / "respawn" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / gate.SITTING).write_text(json.dumps({"at": 1, **doc}))


@pytest.mark.parametrize("env", [{}, {"CLAUDE_SESSION_CHAIN": "other"}])
def test_r2_status_from_outside_gives_the_shown_sessions_chains_count(
        world, monkeypatch, capsys, env):
    session()
    metered()
    agent(world, "checker")
    chained(monkeypatch)
    for _ in range(2):
        assert reason(call(world, {"subagent_type": "checker"})) is None
    sitting("night", session=SID)
    sitting("other", session="another-session-1111", **{"from": SID})
    outside(monkeypatch, **env)
    line = said(world, monkeypatch, capsys, "status")
    assert line.startswith("fable helpers: review, 2 of 2 used today by chain night ("), line


@pytest.mark.parametrize("homes", [(), ("night",), ("night", "day")])
def test_r2_status_from_outside_with_no_chain_known_says_so(world, monkeypatch, capsys, homes):
    session()
    metered()
    for name in homes:                          # a home naming no session, or two naming this one
        sitting(name, session=SID if len(homes) == 2 else "another-session-1111")
    (sdir() / hooks.FABLE_COUNT).write_text('{"used": 1}')
    outside(monkeypatch)
    line = said(world, monkeypatch, capsys, "status")
    assert line.startswith(f"fable helpers: review, 1 of 2 used by session {SID[:8]} alone, a "
                           "chain's count is not shown ("), line


def test_r2_rules_from_a_shell_in_no_session_gives_no_count(world, monkeypatch, capsys):
    outside(monkeypatch)
    line = said(world, monkeypatch, capsys, "rules")
    assert line.startswith("fable helpers: off, at most 2, no count shown since this shell is "
                           "in no session ("), line
    chained(monkeypatch)
    assert "0 of 2 used today by chain night (" in said(world, monkeypatch, capsys, "rules")


# ---- fix 2, item 3: the type's own `name:`, and every folder's file of it --------------------

def put(folder, stem, front):
    d = folder / "agents"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{stem}.md").write_text(f"---\n{front}\n---\nbody\n")


@pytest.mark.parametrize("front,says", [
    ("name: notes-reader\ntools: Read", "no definition"),      # the call starts the built-in
    ("tools: Read", "states no `name:` of its own"),
    ("name:\ntools: Read", "states no `name:` of its own"),
    ("name: general-purpose\nname: notes-reader\ntools: Read", "states name twice")])
def test_r3_a_files_stem_makes_no_type_a_reviewer(world, front, says):
    session()
    put(world.repo / ".claude", "general-purpose", front)
    r = reason(call(world, {"subagent_type": "general-purpose", "model": "fable"}))
    assert r and "starts only as a reviewer" in r and says in r, r
    assert not (sdir() / hooks.FABLE_COUNT).exists()


@pytest.mark.parametrize("name", ["checker", "'checker'", '"checker"', "checker # the one"])
def test_r3_a_name_in_any_plain_form_is_the_types(world, name):
    session()
    put(world.repo / ".claude", "another-stem", f"name: {name}\ntools: Read")
    assert reason(call(world, {"subagent_type": "checker", "model": "fable"})) is None


@pytest.mark.parametrize("far", ["repo", "user", "project"])
def test_r3_each_folders_file_of_the_name_is_judged_not_the_nearest_alone(
        world, monkeypatch, far):
    session()
    near = world.repo / "pkg"
    put(near / ".claude", "checker", "name: checker\nmodel: fable\ntools: Read")
    other = {"repo": world.repo / ".claude", "user": world.cfg,
             "project": world.tmp / "project" / ".claude"}[far]
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(world.tmp / "project"))
    put(other, "x", "name: checker\ntools: Read, Edit")
    r = reason(call(world, {"subagent_type": "checker"}, cwd=str(near)))
    assert r and "lists Edit among its tools" in r, r
    put(other, "x", "name: checker\ntools: Read, Grep")
    put(other, "checker", "name: another\ntools: Edit")         # of the stem, not of the name
    assert reason(call(world, {"subagent_type": "checker"}, cwd=str(near))) is None


def test_r3_a_plugins_type_is_found_as_before(world):
    put(world.tmp / "plug", "checker", "model: fable\ntools: Read")      # by its stem
    (world.cfg / "plugins").mkdir()
    (world.cfg / "plugins" / "installed_plugins.json").write_text(json.dumps({"plugins": {
        "kit@m": [{"installPath": str(world.tmp / "plug")}]}}))
    session()
    assert reason(call(world, {"subagent_type": "kit:checker"})) is None


# ---- fix 2, item 4: TodoWrite, and the later day that holds a chain's count -----------------

def test_r4_todowrite_is_a_reviewers_tool_and_its_look_alikes_are_not(world):
    session()
    agent(world, "checker", tools="Read, TodoWrite")
    assert reason(call(world, {"subagent_type": "checker"})) is None
    agent(world, "checker", tools="Read, TodoWrites")
    assert "lists TodoWrites among its tools" in reason(call(world, {"subagent_type": "checker"}))


def test_r4_the_refusal_names_the_later_day_that_holds_the_count(world, monkeypatch):
    agent(world, "checker")
    home = chained(monkeypatch)
    monkeypatch.setattr(hooks, "_fable_day", lambda: "2027-03-04")
    held = "held by the later day 2057-01-01"

    def refusal(**days):
        doc = {"days": {k[1:].replace("_", "-"): n for k, n in days.items()}}
        (home / hooks.FABLE_COUNT).write_text(json.dumps(doc))
        r = start(world, monkeypatch, "chain-ahead-1111")
        assert r is None or "has used 2 of its 2 Fable reviews for 2027-03-04" in r, r
        return r
    r = refusal(d2057_01_01=2)
    assert held in r and f"until the person removes that day from {hooks.FABLE_COUNT}" in r, r
    assert held in refusal(d2027_03_04=1, d2030_01_01=1, d2057_01_01=2)
    assert "later day" not in refusal(d2027_03_04=2)
    assert "later day" not in refusal(d2027_03_04=2, d2057_01_01=2)     # today is used up itself
    assert refusal(d2027_03_04=1, d2057_01_01=1) is None


# ---- fix 2, item 5: a test for each guard that had none ------------------------------------

def test_r5_a_definition_with_no_closing_line_is_no_reviewer(world):
    session()
    p = world.repo / ".claude" / "agents" / "checker.md"
    p.parent.mkdir(parents=True)
    p.write_text("---\nname: checker\nmodel: fable\ntools: Read\n")
    r = reason(call(world, {"subagent_type": "checker", "model": "fable"}))
    assert r and "it has no opening or no closing line" in r, r
    assert not (sdir() / hooks.FABLE_COUNT).exists()


def test_r5_a_count_that_raises_refuses_the_launch(world, monkeypatch):
    session()
    agent(world, "checker")

    def broken(*a):
        raise RuntimeError("x")
    monkeypatch.setattr(hooks, "_fable_count", broken)
    r = reason(call(world, {"subagent_type": "checker"}))
    assert r and "the count failed (RuntimeError) and fails closed" in r, r


def test_r5_a_lock_that_is_a_link_refuses_and_is_not_followed(world):
    session()
    agent(world, "checker")
    (sdir() / hooks.FABLE_LOCK).symlink_to(world.tmp / "elsewhere")
    r = reason(call(world, {"subagent_type": "checker"}))
    assert r and "its count could not be kept" in r, r
    assert not (world.tmp / "elsewhere").exists() and not (sdir() / hooks.FABLE_COUNT).exists()


# ---- 5: off, nothing set, and every other family, as at the base ----------------------------

BASE_TYPE = ("agentik-session: a Fable helper starts only under a Fable session: this one runs "
             "opus, and agent type checker names fable. Name model: 'opus' on the call.")
BASE_NAMED = ("agentik-session: a Fable helper starts only under a Fable session: this one runs "
              "opus. Name model: 'opus', or use an agent type that names its own model.")


@pytest.mark.parametrize("fable", [None, "off"])
def test_5_off_or_nothing_set_gives_the_base_lines(world, fable):
    session(fable=fable)
    agent(world, "checker")
    assert reason(call(world, {"subagent_type": "checker"})) == BASE_TYPE
    assert reason(call(world, {"model": "fable"})) == BASE_NAMED
    assert not (sdir() / "fable.json").exists()   # at the base too


@pytest.mark.parametrize("ti", [{"model": "opus"}, {"model": "haiku"}, {"model": "sonnet"},
                                {"subagent_type": "checker"}])
def test_5_under_review_another_familys_answer_is_the_base_one(world, ti):
    agent(world, "checker", model="opus")
    outs = []
    for fable in ("off", "review"):
        session(model="claude-sonnet-5", fable=fable)
        outs.append(call(world, ti))
    assert outs[0] == outs[1], outs


# ---- the batch's integration: describe config's count as `rules` and `status` give it ---------

def test_describe_from_a_shell_in_no_session_gives_no_count(world, monkeypatch):
    # Build 3's decide, as HQ read it: `fable_note` takes `fable_seen`, the same fault as F2.
    outside(monkeypatch)
    for row in _rows(world):
        note = row["change"]["note"]
        assert "by this session" not in note, note
        assert note.startswith("at most 2, no count shown since this shell is in no session"), note
    chained(monkeypatch)
    for row in _rows(world):
        assert "0 of 2 used today by chain night" in row["change"]["note"], row
