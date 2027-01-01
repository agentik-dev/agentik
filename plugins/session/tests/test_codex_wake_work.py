"""design/71 section 5, stages 2 and 3: `agentik session run --harness codex --wake-work`.

Every sender is a double, over a temporary state folder, checkout and charter; no Codex runs."""
import json

import pytest

from claude_session import codex_chain, codex_wake
from test_codex_chain import Fx as ChainFx, _run, box as _box
from test_codex_wake_setting import OFF, on

box = _box


# ---- the flag -------------------------------------------------------------------------------

def _supervised(box, plan, **kw):
    """The launch records of one chain run over the stub, each as its child found it."""
    fx = ChainFx({**box["env"], "STUB_PLAN": plan, "STUB_WAIT": "4"})
    c = codex_chain.Chain("crate-none-codex", [], "made-up start prompt", box["state"], fx,
                          {"cap": 40, "floor": 0, "settle": 0}, cwd=box["crate"], poll=0.1,
                          grace=2, kill_grace=2, record_wait=5, **kw)
    docs, spawn = [], fx.spawn

    def seen(argv, env):
        docs.append(json.loads((c.home / "launch.json").read_text()))
        return spawn(argv, env)

    fx.spawn = seen
    assert c.run() == 0
    return docs, fx.said


def test_the_chain_keeps_the_flag_over_its_generations(box):
    on(box)
    docs, _ = _supervised(box, "respawn,quit", wake_work=True)
    assert [(d["gen"], d["wake"], d["wake_work"]) for d in docs] == [(1, True, True),
                                                                     (2, True, True)]


@pytest.mark.parametrize("hand", [True, False])
def test_a_start_by_hand_is_marked_on_its_first_launch_alone(box, hand):
    """Fix brief 5, item 5: the respawn that follows is no start by hand."""
    on(box)
    docs, _ = _supervised(box, "respawn,quit", wake_work=True, by_hand=hand)
    assert [d.get("by_hand") for d in docs] == [True if hand else None, None]
    docs, _ = _supervised(box, "quit", by_hand=hand)
    assert "by_hand" not in docs[0]


def test_without_the_flag_the_launch_record_is_as_before(box):
    on(box)
    docs, _ = _supervised(box, "quit")
    assert list(docs[0]) == ["gen", "cwd", "base", "incoming", "charter_dir", "started", "wake",
                             "launched"]


def test_the_setting_off_leaves_a_launch_without_wakes_and_says_so(box):
    docs, said = _supervised(box, "quit", wake_work=True)
    assert "wake" not in docs[0] and "wake_work" not in docs[0]
    assert [s for s in said if "--wake-work" in s and "wake.codex" in s]


def test_the_command_refuses_the_flag_where_the_setting_is_off(box):
    line = ("run", "--harness", "codex", "--wake-work", "-n")
    rc, out, err = _run(box, *line)
    assert rc == 2 and "--wake-work needs wake.codex: on" in err and not out
    on(box)
    rc, out, err = _run(box, *line)
    assert rc == 0 and "AGENTIK_CODEX_CHAIN" in out, err


@pytest.mark.parametrize("host", ["claude", "agy", "auggie"])
def test_the_flag_is_for_codex_alone(box, host):
    rc, _, err = _run(box, "run", "--harness", host, "--wake-work", "-n")
    assert rc == 2 and "--wake-work requires --harness codex" in err


def test_a_preview_takes_no_flag(box):
    rc, _, err = _run(box, "run", "--harness", "codex", "--wake-work", "--preview")
    assert rc == 2 and "--preview" in err


# ---- fix brief 5, item 2: the session is told what ready work is ----------------------------

def _starts(box, plan, **kw):
    """The text each generation's Codex was started with, the chain's tag cut, and the chain."""
    fx = ChainFx({**box["env"], "STUB_PLAN": plan, "STUB_WAIT": "4"})
    c = codex_chain.Chain("crate-none-codex", [], "made-up start prompt", box["state"], fx,
                          {"cap": 40, "floor": 0, "settle": 0}, cwd=box["crate"], poll=0.1,
                          grace=2, kill_grace=2, record_wait=5, **kw)
    texts, spawn = [], fx.spawn

    def seen(argv, env):
        assert argv[-1].endswith(" " + c.tag)
        texts.append(argv[-1][:-len(c.tag) - 1])
        return spawn(argv, env)

    fx.spawn = seen
    return c, texts


def test_every_generation_is_told_what_ready_work_is(box):
    on(box)
    c, texts = _starts(box, "respawn,quit", wake_work=True)
    assert c.run() == 0 and len(texts) == 2
    for text in texts:
        assert text.count(codex_chain.READY_WORK) == 1 and text.startswith(codex_chain.READY_WORK)
    assert texts[0] == codex_chain.READY_WORK + "made-up start prompt"
    assert texts[1].startswith(codex_chain.READY_WORK + "Read exactly the handoff")
    for word in ("`READY:`", "WAITING", "agentik session rules"):
        assert word in codex_chain.READY_WORK, word


@pytest.mark.parametrize("setting", ["on", "off"])
def test_without_the_flag_the_text_is_the_same_to_the_byte(box, setting):
    if setting == "on":
        on(box)
    c, texts = _starts(box, "respawn,quit")
    assert c.run() == 0 and len(texts) == 2
    assert texts[0] == "made-up start prompt"
    assert texts[1] == ("Read exactly the handoff at $AGENTIK_HANDOFF and its charter_path. "
                        "Run agentik session resume --inspect before the Next act. "
                        + codex_chain.METER)


def test_a_launch_that_is_not_woken_is_not_told(box):
    c, texts = _starts(box, "quit", wake_work=True)
    assert c.run() == 0
    assert texts == ["made-up start prompt"]


def test_the_sentence_is_in_the_length_limit(box):
    on(box)
    fx = ChainFx({**box["env"], "STUB_PLAN": "quit", "STUB_WAIT": "4"})
    tag = len(codex_chain.tag("crate-none-codex"))
    room = codex_chain.PROMPT_MAX - 1 - tag
    for work, fits in ((False, True), (True, False)):
        c = codex_chain.Chain("crate-none-codex", [], "x" * room, box["state"], fx,
                              {"cap": 40, "floor": 0, "settle": 0}, cwd=box["crate"], poll=0.1,
                              grace=2, kill_grace=2, record_wait=5, wake_work=work)
        assert (c.run() == 0) is fits, work
    assert [s for s in fx.said if "exceeds the character limit" in s]


def test_the_unattended_work_text_is_told(box, monkeypatch):
    from claude_session import codex_ready
    on(box)
    monkeypatch.setattr(codex_ready, "doctor", lambda *a: {"prelaunch": True, "roots": []})
    fx, env = ChainFx(box["env"]), {}

    def capture(argv, child):
        assert argv[-1] == codex_ready.START + " " + c.tag
        env.update(child)
        raise OSError("stop before starting the host")

    monkeypatch.setattr(fx, "spawn", capture)
    work = codex_chain.prompt("made-up assignment")
    c = codex_chain.Chain("crate-none-codex", [], work, box["state"], fx, {}, cwd=box["crate"],
                          unattended=True, wake_work=True)
    assert c.run() == 1
    assert env["AGENTIK_CODEX_WORK"] == codex_chain.READY_WORK + work


def test_a_dry_run_shows_the_sentence_only_with_the_flag(box):
    on(box)
    rc, out, err = _run(box, "run", "--harness", "codex", "--wake-work", "-n")
    assert rc == 0 and "READY:" in out, err
    rc, out, err = _run(box, "run", "--harness", "codex", "-n")
    assert rc == 0 and "READY:" not in out, err


@pytest.mark.parametrize("act", ["READY: build the parser", "RESPAWN: READY: build the parser"])
def test_charter_check_takes_a_ready_next_act_with_no_new_warning(act):
    from claude_session import charter
    base = ("# Sitting 2026-12-31-4: made up\n\n| goal | made up |\n|---|---|\n\n"
            "## Done-ness\n\n- x\n\n## Handover\n\n- open by level: none\n\n## Next act\n\n{}\n")
    plain, marked = (base.format(a).encode() for a in ("build the parser", act))
    session = {"priority": {"enabled": True}, "pacing": {"enabled": True, "waiting": 3}}
    assert charter.check_text(marked) == charter.check_text(plain)
    assert charter.warnings(marked, session) == charter.warnings(plain, session)
