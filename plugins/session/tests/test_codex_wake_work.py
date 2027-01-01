"""design/71 section 5, stages 2 and 3: `agentik session run --harness codex --wake-work`.

Every sender is a double, over a temporary state folder, checkout and charter; no Codex runs."""
import json
import os
import pty
import re
import select
import shlex
import sys
import time

import pytest

from _timing import scaled

from claude_session import codex_chain, codex_wake, codex_work, resolver
from test_codex_chain import Fx as ChainFx, _run, box as _box
from test_codex_offer import T2
from test_codex_wake import NAME, SID, Writer
from test_codex_wake_setting import OFF, ON, on

box = _box


# ---- the flag -------------------------------------------------------------------------------

def _supervised(box, plan, envs=None, **kw):
    """The launch records of one chain run over the stub, each as its child found it, and each
    child's environment in `envs`."""
    fx = ChainFx({**box["env"], "STUB_PLAN": plan, "STUB_WAIT": "4"})
    c = codex_chain.Chain("crate-none-codex", [], "made-up start prompt", box["state"], fx,
                          {"cap": 40, "floor": 0, "settle": 0}, cwd=box["crate"], poll=0.1,
                          grace=2, kill_grace=2, record_wait=5, **kw)
    docs, spawn = [], fx.spawn

    def seen(argv, env):
        docs.append(json.loads((c.home / "launch.json").read_text()))
        if envs is not None:
            envs.append(dict(env, argv=" ".join(argv)))
        return spawn(argv, env)

    fx.spawn = seen
    assert c.run() == 0
    return docs, fx.said


def test_the_chain_keeps_the_flag_over_its_generations(box):
    on(box)
    docs, _ = _supervised(box, "respawn,quit", wake_work=True)
    assert [(d["gen"], d["wake"], d["wake_work"]) for d in docs] == [(1, True, True),
                                                                     (2, True, True)]


def test_the_chain_keeps_one_random_value_of_its_own(box):
    """Fix brief 7, item 4: made at a start with the flag, the same at each launch and at a start
    again; a start without the flag in between ends it, and a second home has its own."""
    on(box)
    envs = []
    docs, said = _supervised(box, "respawn,quit", envs, wake_work=True)
    again, _ = _supervised(box, "quit", envs, wake_work=True)
    key, = {d["chain_key"] for d in docs + again}
    assert re.match(r"[0-9a-f]{64}\Z", key) and len(envs) == 3
    assert not [e for e in envs if key in json.dumps(e)] and not [s for s in said if key in s]
    told = [p for p in box["tmp"].rglob("*") if p.is_file() and p.name != "launch.json"
            and key in p.read_text(errors="replace")]
    assert told == []
    plain, _ = _supervised(box, "quit")
    after, _ = _supervised(box, "quit", wake_work=True)
    assert "chain_key" not in plain[0] and after[0]["chain_key"] != key
    other = box["tmp"] / "other"
    other.mkdir()
    there, _ = _supervised(dict(box, state=other), "quit", wake_work=True)
    assert there[0]["chain_key"] not in (key, after[0]["chain_key"])


@pytest.mark.parametrize("was", ["X" * 64, "a" * 63, 7])
def test_a_value_not_of_its_form_is_not_carried_on(box, was):
    on(box)
    _supervised(box, "quit", wake_work=True)
    f = codex_chain.home(box["state"], "crate-none-codex") / "launch.json"
    f.write_text(json.dumps(dict(json.loads(f.read_text()), chain_key=was)))
    again, _ = _supervised(box, "quit", wake_work=True)
    assert re.match(r"[0-9a-f]{64}\Z", again[0]["chain_key"])


@pytest.mark.parametrize("hand", [True, False])
def test_a_start_by_hand_is_marked_on_its_first_launch_alone(box, hand):
    """Fix brief 5, item 5: the respawn that follows is no start by hand."""
    on(box)
    docs, _ = _supervised(box, "respawn,quit", wake_work=True, by_hand=hand)
    assert [d.get("by_hand") for d in docs] == [True if hand else None, None]
    docs, _ = _supervised(box, "quit", by_hand=hand)
    assert "by_hand" not in docs[0]


@pytest.mark.parametrize("more, hand", [("", True), (" --no-input", None)], ids=["plain", "no input"])
def test_the_command_at_a_terminal_marks_a_start_by_hand(box, more, hand):
    """Review 5's F4: the one `run` of a new pseudo-terminal, by the command itself."""
    on(box)
    log = box["tmp"] / "launches"
    doc = codex_chain.home(box["state"], "crate-none-codex") / "launch.json"
    (box["stubs"] / "codex").write_text(
        f"#!/bin/sh\ncat {shlex.quote(str(doc))} >> {shlex.quote(str(log))}\n")
    line = (f"{shlex.quote(sys.executable)} -m claude_session run --harness codex --wake-work "
            f"--chain crate-none-codex{more}")
    pid, master = pty.fork()
    if pid == 0:
        os.chdir(box["crate"])
        os.execve("/bin/sh", ["/bin/sh", "-c", f"exec {line}"], {**box["env"], "TERM": "dumb"})
    out, until = b"", time.monotonic() + scaled(20)
    try:
        while time.monotonic() < until:
            if select.select([master], [], [], 0.1)[0]:
                try:
                    block = os.read(master, 4096)
                except OSError:                     # its last writer is gone
                    break
                if not block:
                    break
                out += block
    finally:
        if os.waitpid(pid, os.WNOHANG) == (0, 0):
            os.kill(pid, 9)
            os.waitpid(pid, 0)
        os.close(master)
    assert log.exists(), out.decode(errors="replace")
    docs = [json.loads(x) for x in log.read_text().splitlines()]
    assert [(d["wake_work"], d.get("by_hand")) for d in docs] == [(True, hand)], out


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
    # Fix brief 7, item 3: first, the one command that is right at each start.
    assert codex_chain.READY_WORK.startswith(
        'Run `agentik session charter open --continue "<goal>"` first')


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


def test_the_command_counts_the_sentence_in_the_length_limit(box):
    """Review 5's F4: the command refuses what the chain would, before the first start."""
    tag = len(codex_chain.tag("crate-none-codex"))
    room = codex_chain.PROMPT_MAX - 1 - tag - len(codex_chain.prompt("x")) + 1
    on(box)
    conf = box["crate"] / resolver.REPO_DIR / "config.yaml"
    for size, flag, fits in ((room, [], True), (room, ["--wake-work"], False),
                             (room - len(codex_chain.READY_WORK), ["--wake-work"], True)):
        conf.write_text(f"{ON}  run: {{prompt: \"{'x' * size}\"}}\n")
        rc, out, err = _run(box, "run", "--harness", "codex", *flag, "-n")
        assert (rc == 0) is fits, (size, flag, err)
        assert fits or "run.prompt is longer than" in err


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


# ---- fix brief 8: the start text's command, then the handoff's steps ------------------------

def _opened(box, w, env, goal="made-up goal", argv=()):
    """`charter open` in the chain's thread, which goes through: the file it printed, absolute."""
    rc, out, err = _run(box, "charter", "open", *argv, goal, env=env)
    assert rc == 0 and not err, err
    return os.path.join(w.cwd, out.strip())


def _step(box, env, *argv):
    rc, out, err = _run(box, *argv, env=env)
    assert rc == 0, (argv, err)


@pytest.mark.parametrize("alone", [False, True], ids=["attended", "unattended"])
@pytest.mark.parametrize("how", ["the start text's order", "the other order", "started again by hand"])
def test_a_successor_that_follows_its_start_text_keeps_the_handed_charter(box, how, alone):
    """Review 7's F1: gen 2 runs its text's command, the handoff's inspection, its reports, its
    work and its own respawn, each with exit 0; the handed charter keeps its bytes, and gen 2 is
    woken for its own charter's act alone. Run twice in one start, the command gives one charter."""
    from test_codex_wake_charter import acts, recorded, text
    on(box)
    w = Writer(box)
    key, more = "c" * 64, {"unattended": True} if alone else {}
    w.issue(dict(json.loads(w.launch.read_text()), wake_work=True, chain_key=key, **more))
    recorded(w.env, w.cwd, SID, f"made-up start prompt {codex_chain.tag(NAME)}")
    env1 = {k: w.env[k] for k in ("AGENTIK_HOST", "AGENTIK_CHAIN", "AGENTIK_CHAIN_GEN",
                                  codex_chain.CHAIN_VAR, codex_wake.LAUNCH_VAR, "CODEX_THREAD_ID")}
    handed = _opened(box, w, env1)
    rel = os.path.relpath(handed, w.cwd)
    acts(handed, "RESPAWN: READY: build the parser")
    env2 = dict(env1, CODEX_THREAD_ID=T2, AGENTIK_CHAIN_GEN="2")
    if how == "started again by hand":
        _step(box, env1, "checkpoint", "--commit", rel)
        more.update(by_hand=True, incoming=False)
    else:
        _step(box, env1, "checkpoint", "--commit", rel, "--respawn", "--charter", rel)
        more.update(incoming=True, base=json.loads(w.handoff.read_text())["commit_sha"])
        env2["AGENTIK_HANDOFF"] = str(w.handoff)
    was = json.loads(w.launch.read_text())
    doc = dict(was, gen=2, started=was["started"] + 1, **more)
    w.launch.write_text(json.dumps(doc))
    env2[codex_wake.LAUNCH_VAR] = codex_wake.launch_id(NAME, doc)
    recorded(w.env, w.cwd, T2, f"made-up start prompt {codex_chain.tag(NAME)}")
    before = text(handed)
    steps = [("resume", "--inspect"), ("resume", "--record", "acknowledged"),
             ("resume", "--record", "first_action")] if doc["incoming"] else []
    if how == "the start text's order":
        mine = _opened(box, w, env2, argv=("--continue",))
    for argv in steps:
        _step(box, env2, *argv)
    if how != "the start text's order":
        mine = _opened(box, w, env2, argv=("--continue",))
    assert _opened(box, w, env2, argv=("--continue",)) == mine != handed
    assert codex_work.own(w.home, doc, T2) == os.path.realpath(mine)
    found = codex_work.act(w.cwd, doc["charter_dir"], codex_work.own(w.home, doc, T2))
    assert found and codex_work.ready(found) is None            # not the handed one's ready work
    acts(mine, "RESPAWN: READY: the successor's work")
    found = codex_work.act(w.cwd, doc["charter_dir"], codex_work.own(w.home, doc, T2))
    assert codex_work.ready(found) == "the successor's work"
    own = os.path.relpath(mine, w.cwd)
    _step(box, env2, "checkpoint", "--commit", own, "--respawn", "--charter", own)
    assert text(handed) == before

