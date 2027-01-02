"""A warning can accompany a successful handoff on either host."""
import json
from pathlib import Path

import pytest

from claude_session import charter, cli, limit_warnings, rules, schedule
from test_handoff_continuity import CHECK, NOTE, _run, box, git, launch  # noqa: F401

HOLD = "- Delay release; covers row 1; by owner, 2026-12-01; until standing"
PROFILE = {"CLAUDE_SESSION_PROFILE": "frontier"}


def draft():
    path = Path(NOTE)
    opened = charter.open(path.parent, "build", {}, None)
    opened.rename(path)
    return path.read_text().partition("## Next act")[0] + "## Next act\n"


def commit(text):
    Path(NOTE).write_text(text)
    git("add", "--", NOTE)
    git("commit", "-qm", "record", "--", NOTE)


@pytest.mark.parametrize("verb", ["check", "close"])
def test_stopped_and_dropped_at_cli(box, verb):
    base = draft()
    commit(base.replace("## Limits\n- none", "## Limits\n" + HOLD) + "continue\n")
    Path(NOTE).write_text(base + "STOPPED: no tasks\n")
    step = {"n": 2, "level": "S2", "state": {"word": "open"}}
    doc = dict(schema="agentik.work.order/1", records_repo="crate", ok=True, steps=[step])
    tool = box["stubs"] / "agentik"
    tool.write_text("#!/bin/sh\necho '" + json.dumps(doc) + "'\n")
    tool.chmod(0o755)
    rc, out, err = _run(box, "charter", verb, NOTE, env=PROFILE)
    assert rc == 0, (out, err)
    assert HOLD in err and "1 open" in err and "including 2" in err


def order(box):
    doc = dict(schema="agentik.work.order/1", records_repo="crate", ok=True,
               steps=[{"n": 2, "level": "S2", "state": {"word": "open"}}])
    tool = box["stubs"] / "agentik"
    tool.write_text("#!/bin/sh\necho '" + json.dumps(doc) + "'\n")
    tool.chmod(0o755)


@pytest.mark.parametrize("part", [True, False])
def test_no_part_check_warns_nothing(box, part):
    """Design L1: without `## Limits` no stop warning; with `- none` the warning stays."""
    base = draft()
    base = base if part else base.replace("## Limits\n- none\n", "")
    assert ("## Limits" in base) == part
    order(box)
    Path(NOTE).write_text(base + "STOPPED: no tasks\n")
    rc, out, err = _run(box, "charter", "check", NOTE, env=PROFILE)
    assert rc == 0, (out, err)
    assert ("stops beside 1 open row including 2" in err) == part, err


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("part", [True, False])
def test_no_part_checkpoint_warns_nothing(box, host, part):
    base = draft()
    base = base if part else base.replace("## Limits\n- none\n", "")
    commit(base + "RESPAWN: work\n")
    env = launch(box)[1] if host == "codex" else {"CLAUDE_CODE_SESSION_ID": "test-session"}
    order(box)
    Path(NOTE).write_text(base + "RESPAWN: STALLED: no tasks\n")
    rc, out, err = _run(box, *CHECK, env=dict(env, **PROFILE))
    assert rc == 0 and "checkpoint recorded" in out, (out, err)
    assert ("stops beside 1 open row including 2" in err) == part, err


@pytest.mark.parametrize("host", ["claude", "codex"])
@pytest.mark.parametrize("profile", ["frontier", "starter"])
def test_respawn_still_records(box, host, profile):
    base = draft() + "RESPAWN: work\n"
    commit(base.replace("## Limits\n- none", "## Limits\n" + HOLD))
    env = launch(box)[1] if host == "codex" else {"CLAUDE_CODE_SESSION_ID": "test-session"}
    Path(NOTE).write_text(base.replace("## Limits\n- none", "## Limits\n- malformed"))
    rc, out, err = _run(box, *CHECK, env=dict(env, CLAUDE_SESSION_PROFILE=profile))
    assert rc == 0 and "checkpoint recorded" in out, (out, err)
    assert "Limits line" in err
    assert (HOLD in err) == (profile == "frontier")
    assert not git("status", "--porcelain")


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_checkpoint_prints_the_shape_not_the_pacing(box, host):
    """Review 2 O3: a checkpoint prints the Limits shape, never check's other warnings."""
    base = draft() + "RESPAWN: work\n"
    assert rules.SEED in base
    commit(base)
    env = launch(box)[1] if host == "codex" else {"CLAUDE_CODE_SESSION_ID": "test-session"}
    Path(NOTE).write_text(base.replace(rules.SEED, "- moved on")
                          .replace("## Limits\n- none", "## Limits\n- malformed"))
    rc, out, err = _run(box, "charter", "check", NOTE, env=PROFILE)
    assert "Limits line" in err and rules.HANDOVER in err                 # the control
    rc, out, err = _run(box, *CHECK, env=dict(env, **PROFILE))
    assert rc == 0 and "checkpoint recorded" in out, (out, err)
    assert "Limits line" in err and rules.HANDOVER not in err, err


def test_chain_uses_exact_predecessor(box):
    base = draft() + "RESPAWN: work\n"
    folder, env = launch(box)
    Path(NOTE).write_text(base.replace("## Limits\n- none", "## Limits\n" + HOLD))
    assert _run(box, *CHECK, env=env)[0] == 0
    prior = folder / "handoff-gen-1.json"
    launch_file = folder / "launch.json"
    launch_file.write_text(json.dumps(dict(json.loads(launch_file.read_text()), gen=2,
                                          incoming=True, base=git("rev-parse", "HEAD"))))
    env.update(PROFILE, AGENTIK_CHAIN_GEN="2", AGENTIK_HANDOFF=str(prior))
    commit(base)
    Path(NOTE).write_text(base.replace("work", "more work"))
    rc, out, err = _run(box, *CHECK, env=env)
    assert rc == 0 and "checkpoint recorded" in out, (out, err)
    assert err.count(HOLD) == 1


def test_failed_resolution_keeps_shape(tmp_path, capsys):
    path = tmp_path / "note.md"
    path.write_text("## Limits\n- draft\n")
    assert not cli._warn(path, None)
    assert "Limits line" in capsys.readouterr().err


def test_backlog_command_and_schema_match_the_existing_tool(tmp_path, monkeypatch):
    calls = []
    def answer(args, deadline):
        calls.append(args)
        return {}
    monkeypatch.setattr(limit_warnings, "_answer", answer)
    assert not limit_warnings.order(tmp_path)
    assert calls[1] == [schedule.ROWS_TOOL.removeprefix("agentik-"), "backlog", str(tmp_path)]
