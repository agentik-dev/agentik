"""design/71 section 5, stage 2: one wake for the one reply, or the one gate job's result, that
the charter's Next act waits for.

Every sender is a double, over a temporary state folder, two checkouts and a charter; no Codex
runs and no gate does."""
import json
import os
import re
import secrets
import time

import pytest

from claude_session import (charter, codex_chain, codex_wake, codex_work, gate, hooks, lines,
                            resolver, waiter)
from test_codex_offer import T1, T2, Sup, switched_on  # noqa: F401
from test_codex_wake import SID, Writer, blocked, box  # noqa: F401
from test_in3_line import checkout, send, state, two  # noqa: F401
from test_lr3_standing import made_up, plain  # noqa: F401

NOTE = "2026-12-31-4.md"
DAY = time.mktime((2026, 12, 31, 0, 0, 1, 0, 0, -1))     # the launch's first day: NOTE's
JOB, OTHER = "20261231-010203-41", "20261231-010203-42"


class Work(Sup):
    """A supervisor whose launch was started with --wake-work, and its charter."""

    def __init__(self, co, name="alpha-codex", thread=T1, turn="turn-1", file=NOTE):
        super().__init__(co, name, thread, turn)
        self.file = file
        self.dir = co / charter.DEFAULT_DIR
        self.dir.mkdir(parents=True, exist_ok=True)
        self.doc.update(wake_work=True, charter_dir=charter.DEFAULT_DIR, incoming=False, started=DAY,
                        chain_key=secrets.token_hex(32))
        (self.home / "launch.json").write_text(json.dumps(self.doc))
        self.offers = codex_wake.Offers(codex_wake.launch_id(name, self.doc), work=True)
        self.record.ended_at = time.time()

    def note(self, line, name=None, more="", record=True):
        """The charter `name`, its own by default, written; and marked as the session's own,
        unless `record` is False."""
        f = self.dir / (name or self.file)
        f.write_text(f"# Sitting 2026-12-31-4: made up\n\n| item | value |\n|---|---|\n"
                     f"| goal | made up |\n\n## Next act\n\n{line}\n{more}")
        if record:
            self.opened(f)

    def row(self, name=None):
        """The `chain` row of the charter `name`, its own by default, as this launch's thread
        opens it (fix brief 6, item 6)."""
        mark = " ".join(codex_work._mark(self.home, self.doc, self.thread))
        return f"| chain | {codex_work.value(mark, name or self.file)} |\n"

    def opened(self, f):
        """The charter it opened, as `charter open` marks it for this launch."""
        self.mine = f
        text = re.sub(r"\| chain \|.*\n", "", f.read_text())
        f.write_text(text.replace("|---|---|\n", "|---|---|\n" + self.row(f.name)))

    def own(self):
        """The charter the supervisor reads as this session's own."""
        return codex_work.own(self.home, self.doc, self.thread)

    def act(self):
        """The Next act the supervisor reads for this session now."""
        return codex_work.act(self.cwd, self.doc["charter_dir"], self.own())

    def accept(self, at=None):
        os.rename(self.home / "idle-turn.json", self.home / "wake-accepted.json")
        assert self.poll(at=at) == "the wake was accepted"


@pytest.fixture
def sup(two, plain):
    return Work(two[0])


def wait_on(*ids, tell="its result is there"):
    return f"WAITING 1: {' and '.join(ids)}; {tell}; by the other session; est none"


def asked(a, b, how=None):
    """A line `a` sent `b`, ended there as `how`: (its ID, the reply's or None)."""
    lid = send(a, b)
    return lid, lines.close(state(), str(b.resolve()), lid, how)[0] if how else None


def result(gid=JOB, **more):
    f = gate.result_path(state(), gid)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"id": gid, "exit": 0, "cut": None, **more}))
    return f


def used(co, thread=T1):
    return waiter._wakes(state(), str(co.resolve()), thread)["ids"]


# ---- the reply ------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["done", "declined"])
def test_the_named_reply_wakes_once(sup, two, how):
    a, b = two
    lid, back = asked(a, b, how)
    sup.note(wait_on(f"line {lid}"))
    said = sup.poll(after=0)
    assert said and "waits for" in said and len(sup.fx.queued) == 1
    text = sup.fx.queued[0][1]
    assert lid not in text and "fix the gate" not in text and codex_wake.WAKE.match(text)
    assert "line inbox" in text and "gate show" in text and "STOP" in text
    assert sup.sent()["ids"] == [lid, back] and used(a) == {lid, back}
    assert (lines.box(state(), str(a.resolve())) / f"{back}.json").exists()      # still there
    sup.accept()
    sup.idle("turn-2")
    assert sup.poll() is None and len(sup.fx.queued) == 1


@pytest.mark.parametrize("beside", [False, True], ids=["alone", "beside a line"])
def test_a_result_already_shown_still_wakes(sup, two, beside):
    """Review 9, F1: a shown result is not a handled one while the Next act waits for it."""
    a, b = two
    sup.note(wait_on(f"gate job {JOB}"))
    done = json.loads(result(repo=sup.cwd, seconds=60, ended=1.0, log="/dev/null").read_text())
    assert gate.inbox_write(state(), T1, done)
    if beside:
        lid = send(b, a)
        assert sup.poll() and sup.sent()["ids"] == [lid] and "stage" not in sup.sent()
    assert len(gate.inbox_take(state(), T1, limit=1)) == 1           # a turn's hook shows it
    if beside:
        sup.accept()
        sup.idle("turn-2")
    assert "waits for" in sup.poll()
    assert sup.sent()["stage"] == 2 and sup.sent()["ids"] == [JOB]
    assert gate.inbox_take(state(), T1) == []


def test_a_reply_that_waits_wakes_nobody(sup, two):
    lid, back = asked(*two, "waits")
    assert back
    sup.note(wait_on(lid))
    assert sup.poll() is None and not sup.fx.queued


def test_no_reply_yet_and_another_reply_wake_nobody(sup, two):
    lid, _ = asked(*two)
    other, _ = asked(*two, "done")
    sup.note(wait_on(lid))
    assert sup.poll() is None and not sup.fx.queued
    sup.note(wait_on(other))
    assert sup.poll()


def test_a_reply_already_taken_wakes_nobody(sup, two):
    """The hook of a turn printed it, so the session has the answer."""
    a, b = two
    lid, back = asked(a, b, "done")
    d = lines.box(state(), str(a.resolve()))
    (d / lines.TAKEN).mkdir(exist_ok=True)
    os.rename(d / f"{back}.json", d / lines.TAKEN / f"{back}.json")
    sup.note(wait_on(lid))
    assert sup.poll() is None and not sup.fx.queued


def test_a_closure_of_a_line_this_checkout_never_sent(sup, two, tmp_path):
    a, b = two
    gamma = checkout(tmp_path, "gamma")
    lid, back = asked(gamma, b, "done")                # gamma asked and beta answered gamma
    src = lines.box(state(), str(gamma.resolve())) / f"{back}.json"
    ptr = dict(json.loads(src.read_text()), to=str(a.resolve()), file=str(b / "word.md"))
    (b / "word.md").write_text("words")
    here = lines.box(state(), str(a.resolve()))
    here.mkdir(parents=True, exist_ok=True)
    (here / f"{back}.json").write_text(json.dumps(ptr))      # it reached alpha all the same
    assert waiter._takable([(here / f"{back}.json", ptr)], str(a.resolve())) == [back]
    sup.note(wait_on(lid))
    assert sup.poll() is None and not sup.fx.queued
    (here / f"{back}.json").write_text(json.dumps(dict(ptr, closes="0123456789ab")))
    sup.note(wait_on("0123456789ab"))                  # nor one that no box holds
    assert sup.poll() is None and not sup.fx.queued


def test_the_same_reply_twice_is_one_wake(sup, two):
    a, b = two
    lid, back = asked(a, b, "done")
    sup.note(wait_on(lid))
    assert sup.poll()
    sup.accept()
    here = lines.box(state(), str(a.resolve()))
    ptr = json.loads((here / f"{back}.json").read_text())
    (here / "aaaaaaaaaaaa.json").write_text(json.dumps(dict(ptr, id="aaaaaaaaaaaa")))
    sup.idle("turn-2")
    assert sup.poll() is None and len(sup.fx.queued) == 1


def test_a_wake_for_a_waiting_line_keeps_the_reply_used(sup, two):
    a, b = two
    lid, _ = asked(a, b, "done")
    sup.note(wait_on(lid))
    assert sup.poll()
    sup.accept()
    send(b, a, "another word")
    sup.idle("turn-2")
    assert "1 waiting line" in sup.poll()
    sup.accept()
    sup.idle("turn-3")
    assert sup.poll() is None and lid in used(a)


def test_a_waiting_line_goes_first(sup, two):
    a, b = two
    result()
    sup.note(wait_on(JOB))
    lid = send(b, a)
    assert "1 waiting line" in sup.poll() and sup.sent()["ids"] == [lid]
    assert sup.poll() is None and len(sup.fx.queued) == 1            # one offer out at a time
    sup.accept()
    sup.idle("turn-2")
    assert sup.poll() and sup.sent()["ids"] == [JOB]


def test_two_sessions_in_one_checkout_wake_one(two, plain):
    a, b = two
    first, second = Work(a), Work(a, "alpha-codex-2", T2)
    made_up(a, T1, time.time())
    made_up(a, T2, time.time())
    lid, _ = asked(a, b, "done")
    first.note(wait_on(lid))
    assert first.poll() and second.poll() is None
    assert len(first.fx.queued) == 1 and not second.fx.queued


# ---- the gate job ---------------------------------------------------------------------------

@pytest.mark.parametrize("more", [{}, {"exit": 1}, {"exit": 130, "dropped": True},
                                  {"exit": 137, "cut": "wall"}],
                         ids=["green", "red", "dropped", "cut"])
def test_the_named_jobs_result_wakes_once_whatever_its_exit(sup, two, more):
    sup.note(wait_on(f"gate job {JOB}", tell=f"`agentik session gate show {JOB}` prints it"))
    assert sup.poll() is None
    result(**more)
    assert sup.poll() and len(sup.fx.queued) == 1
    text = sup.fx.queued[0][1]
    assert JOB not in text and "green" not in text and "red" not in text.split()
    assert sup.sent()["ids"] == [JOB] and used(two[0]) == {JOB}
    sup.accept()
    sup.idle("turn-2")
    assert sup.poll() is None and len(sup.fx.queued) == 1


@pytest.mark.parametrize("entry", [{"id": JOB}, {"id": JOB, "started": 1.0, "pid": 1}],
                         ids=["queued", "running"])
def test_a_job_with_no_result_wakes_nobody(sup, monkeypatch, entry):
    q = gate._queue(state())
    q.mkdir(parents=True, exist_ok=True)
    (q / f"{JOB}.json").write_text(json.dumps(entry))
    monkeypatch.setattr(gate, "wait", lambda *a, **k: 1 / 0)          # never waited on
    sup.note(wait_on(JOB))
    assert sup.poll() is None and not sup.fx.queued


def test_a_job_not_named_wakes_nobody(sup):
    result(OTHER)
    sup.note(wait_on(JOB))
    assert sup.poll() is None and not sup.fx.queued
    sup.note("WAITING 1: the gate; its result; by the other session; est none")
    assert sup.poll() is None and not sup.fx.queued


@pytest.mark.parametrize("torn", ["", "{", "[]", "{}", json.dumps({"id": OTHER, "exit": 0}),
                                  json.dumps({"id": JOB})])
def test_a_torn_result_wakes_nobody(sup, torn):
    result().write_text(torn)
    sup.note(wait_on(JOB))
    assert sup.poll() is None and not sup.fx.queued


# ---- what the Next act names ----------------------------------------------------------------

def test_two_ids_of_either_kind_register_nothing(sup, two):
    a, b = two
    lid, _ = asked(a, b, "done")
    more, _ = asked(a, b, "done")
    result()
    result(OTHER)
    for ids in ((lid, more), (JOB, OTHER), (JOB, lid), (lid, JOB)):
        sup.note(wait_on(*ids))
        assert sup.poll() is None and not sup.fx.queued, ids
    sup.note(wait_on(lid, lid))                        # one ID said twice is one
    assert sup.poll()


@pytest.mark.parametrize("line, found", [
    ("WAITING 1: job 20261231-010203-41; its line; by me; est none", JOB),
    ("WAITING: .../gate/20261231-010203-41/result.json", JOB),
    ("WAITING 1: line 0123456789ab.", "0123456789ab"),
    ("WAITING on 01234567-89ab-cdef-0123-456789abcde1", None),       # a session's ID is neither
    ("WAITING 1: 20261231-010203-41-2", None),
    ("WAITING 1: 20261231-010203-123456789012", "20261231-010203-123456789012"),
    ("RESPAWN: go on with 20261231-010203-41", None),
    ("Wait for 20261231-010203-41", None),
    ("STALLED: 20261231-010203-41; by me; since noon", None),
    ("WAITING 1: the owner; a word; by the owner; est none", None),
    (None, None), ("", None)])
def test_the_one_id_a_line_names(line, found):
    assert codex_work.named(line) == found


def test_a_next_act_changed_before_the_send_wakes_nobody(sup, two, monkeypatch):
    result()
    sup.note(wait_on(JOB))
    real = codex_wake.offer

    def offer(*a):
        got = real(*a)
        sup.note("RESPAWN: go on with the build")
        return got

    monkeypatch.setattr(codex_wake, "offer", offer)
    assert sup.poll() is None and not sup.fx.queued and used(two[0]) == set()
    assert not (sup.home / "wake-offer.json").exists()


# ---- which charter --------------------------------------------------------------------------

def anothers(f):
    """`f` marked, well, by a chain that is not this one."""
    row = f"| chain | {codex_work.value('0' * 12 + ' ' + '0' * 16, f.name)} |\n"
    f.write_text(f.read_text().replace("|---|---|\n", "|---|---|\n" + row))


def test_the_newest_charter_is_never_taken_for_the_sessions_own(sup):
    """A later one with no mark may be its own, so none is read (fix brief 6, item 6); one with
    another chain's is not."""
    result()
    sup.note(wait_on(JOB))
    later = "2026-12-31-10-alpha.md"                                # 10 is after 4, not its own
    sup.note("RESPAWN: WAITING 1: the build; its line; by me; est none", later, record=False)
    assert sup.poll() is None
    anothers(sup.dir / later)
    assert sup.poll()


@pytest.mark.parametrize("day, read", [("2026-12-30", True), ("2026-12-29", False)])
def test_a_charter_of_the_day_before_the_launch_is_read(sup, day, read):
    """Fix brief 7, item 5: a day of margin, for a child whose zone is not the supervisor's."""
    result()
    sup.note(wait_on(JOB), f"{day}-4.md")
    assert bool(sup.poll()) is read


def test_a_session_that_opens_a_second_charter_reads_the_second(sup):
    result()
    sup.note("WAITING 1: the build; its line; by me; est none")
    assert sup.poll() is None
    sup.note(wait_on(JOB), "2026-12-31-5.md")                       # its second charter
    assert sup.poll()


def test_a_second_charter_is_read_even_where_it_is_not_the_newest(sup):
    """Where the newest is another chain's."""
    result()
    sup.note(wait_on(JOB), "2026-12-31-2.md")
    sup.note("WAITING 1: the build; its line; by me; est none", record=False)
    assert sup.poll() is None
    anothers(sup.dir / NOTE)
    assert sup.poll()


def _handed(sup, rel, gen=2):
    """A launch of generation `gen` that a handoff naming `rel` began."""
    sup.gen = gen
    sup.doc.update(gen=gen, started=sup.doc["started"] + gen, incoming=True)
    (sup.home / "launch.json").write_text(json.dumps(sup.doc))
    sup.offers = codex_wake.Offers(codex_wake.launch_id(sup.name, sup.doc), work=True)
    codex_chain.handoff_path(sup.home, gen - 1).write_text(json.dumps(
        {"gen": gen - 1, "charter_path": rel, "commit_sha": "a" * 40}))


def test_a_handoffs_charter_wakes_nobody_until_one_is_opened(sup):
    """Fix brief 7, item 1: a session is woken for the charter it opened in this start alone."""
    result()
    sup.note(wait_on(JOB), record=False)
    assert sup.poll() is None                                       # gen 1: no mark, no handoff
    _handed(sup, f"{charter.DEFAULT_DIR}/{NOTE}")
    assert sup.act() is None and sup.poll() is None
    sup.note(wait_on(JOB), "2026-12-31-9.md")                       # marked, as the gen 1 opened it
    _handed(sup, f"{charter.DEFAULT_DIR}/2026-12-31-9.md", gen=3)
    assert sup.act() is None and sup.poll() is None
    sup.note(wait_on(OTHER), "2026-12-31-7.md")             # opened, before the handoff's
    result(OTHER)
    assert sup.poll() is None
    sup.note(wait_on(OTHER), "2026-12-31-10.md")                    # opened: it wins
    assert sup.poll() and sup.sent()["ids"] == [OTHER]


def test_in_a_codex_thread_the_cli_writes_no_record(two, plain, monkeypatch, capsys):
    """Fix brief 5, item 3's first step: the record is not there for a Codex thread. The
    chain's child has no CLAUDE_CODE_SESSION_ID, and the CLI records only under that id, so
    the session's folder, with its request.json as SessionStart leaves it, gets no record."""
    from claude_session import cli
    co = two[0]
    assert "CLAUDE_CODE_SESSION_ID" not in codex_chain.child_env(
        dict(os.environ, CLAUDE_CODE_SESSION_ID=SID), "alpha-codex")
    sdir = resolver.session_dir(state(), T1)
    sdir.mkdir(parents=True)
    resolver.save_request(sdir, co, None, None)
    monkeypatch.chdir(co)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("CLAUDE_SESSION_HELPER", raising=False)
    monkeypatch.setenv("CODEX_THREAD_ID", T1)
    d = os.path.join(os.path.realpath(co), charter.DEFAULT_DIR)
    assert cli._records_here(d, {}) is None
    assert cli.main(["charter", "open", "made-up goal"]) in (0, None)
    made = capsys.readouterr().out.strip()
    assert made and (co / made).is_file()
    assert not (sdir / hooks.CHARTER_REC).exists()


@pytest.mark.parametrize("how", ["none", "ended", "unreadable", "no text", "a link",
                                 "in a fence", "no folder", "outside", "no key", "a key cut short"])
def test_no_charter_no_wake(sup, how):
    result()
    sup.note(wait_on(JOB))
    f = sup.dir / NOTE
    if how == "none":
        f.unlink()
    elif how == "ended":
        sup.note(wait_on(JOB), more="\n## Exit\n- exit taken: 10:00\n")
    elif how == "unreadable":
        f.unlink()
        f.mkdir()
    elif how == "no text":
        f.write_bytes(f.read_bytes() + b"\xff")
    elif how == "a link":
        os.rename(f, sup.dir / "kept")
        f.symlink_to("kept")
    elif how == "in a fence":
        sup.note("```\n" + wait_on(JOB) + "\n```")
    elif how in ("no folder", "outside"):
        doc = dict(sup.doc, charter_dir="nowhere" if how == "no folder" else "../beta")
        (sup.home / "launch.json").write_text(json.dumps(doc))
    elif how in ("no key", "a key cut short"):                      # fix brief 7, item 4
        key = sup.doc.pop("chain_key")
        if how == "a key cut short":
            sup.doc["chain_key"] = key[:-1]
        (sup.home / "launch.json").write_text(json.dumps(sup.doc))
    assert sup.poll() is None and not sup.fx.queued


# ---- the same holds, and the opt-in -----------------------------------------------------------

@pytest.mark.parametrize("hold", ["cap", "keystroke", "stop", "handoff", "no marker", "four"])
def test_the_offer_waits(sup, two, hold):
    result()
    sup.note(wait_on(JOB))
    if hold == "cap":
        sup.cap = True
    elif hold == "keystroke":
        sup.fx.idle = codex_wake.QUIET - 1
    elif hold == "stop":
        (sup.home / "STOP").touch()
    elif hold == "handoff":
        codex_chain.handoff_path(sup.home, 1).write_text("{}")
    elif hold == "no marker":
        (sup.home / "idle-turn.json").unlink()
    elif hold == "four":
        now = time.time() + 100
        f = waiter._wakes_file(state(), str(two[0].resolve()), T1)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"session": T1, "at": [now - 40, now - 30, now - 20, now - 10],
                                 "ids": []}))
    assert sup.poll() is None and not sup.fx.queued


def test_without_the_flag_nothing_is_read_or_offered(two, plain, monkeypatch):
    a, _ = two
    s = Sup(a, "alpha-codex", T1)
    monkeypatch.setattr(codex_work, "act", lambda *x: 1 / 0)
    result()
    (a / charter.DEFAULT_DIR).mkdir(parents=True)
    (a / charter.DEFAULT_DIR / NOTE).write_text(f"## Next act\n{wait_on(JOB)}\n")
    before = sorted(str(p) for p in state().rglob("*"))
    assert s.poll() is None and not s.fx.queued
    assert sorted(str(p) for p in state().rglob("*")) == before


def test_a_refused_wake_leaves_its_event_for_one_more_a_minute_on(sup, two):
    result()
    sup.note(wait_on(JOB))
    t0 = time.time() + 120
    assert sup.poll(at=t0)
    (sup.home / "wake-refused.json").write_text(json.dumps(
        {"digest": sup.sent()["digest"], "reason": "a STOP file is present", "turn": "turn-9"}))
    assert "refused" in sup.poll(at=t0 + 2) and used(two[0]) == set()
    assert sup.poll(at=t0 + 30) is None and sup.poll(at=t0 + 63)
    assert len(sup.fx.queued) == 2


def _hook(box, work):
    w = Writer(box)
    w.issue(dict(json.loads(w.launch.read_text()), **({"wake_work": True} if work else {})))
    w.end()
    wake = codex_wake.offer(w.state, "crate-none-codex", 1, w.cwd, w.env[codex_wake.LAUNCH_VAR])
    return w, wake["digest"]


@pytest.mark.parametrize("stage", [n for n in codex_wake.TEXTS if n > 1])
def test_the_acceptance_refuses_a_launch_that_did_not_opt_in(box, stage):
    w, tag = _hook(box, work=False)
    out = w.submit(codex_wake.wording(stage, tag))
    assert blocked(out) and "opt in" in out["reason"] and w.marker.exists()
    with pytest.raises(ValueError, match="opt in"):
        codex_wake.offer(w.state, "crate-none-codex", 1, w.cwd, w.env[codex_wake.LAUNCH_VAR],
                         stage)
    assert not blocked(w.submit(codex_wake.wording(1, tag)))       # stage 1 is as before


@pytest.mark.parametrize("stage", [n for n in codex_wake.TEXTS if n > 1])
def test_the_acceptance_takes_it_once_where_the_launch_opted_in(box, stage):
    w, tag = _hook(box, work=True)
    text = codex_wake.wording(stage, tag)
    assert not blocked(w.submit(text)) and not w.marker.exists()
    # Main's acceptance also names the turn it began (merge brief 2, item 1).
    assert json.loads((w.home / "wake-accepted.json").read_text()) == {"thread": SID,
                                                                       "turn": "turn-1",
                                                                       "began": "turn-2"}
    assert blocked(w.submit(text, "turn-3"))


@pytest.mark.parametrize("stage", list(codex_wake.TEXTS))
def test_a_queued_one_is_blocked_once_the_setting_is_off(box, monkeypatch, stage):
    w, tag = _hook(box, work=True)
    text = codex_wake.wording(stage, tag)
    monkeypatch.setattr(codex_wake, "enabled", lambda *a, **k: False)
    assert blocked(w.submit(text)) and w.marker.exists()
    for owner in (text + "\n", "see: " + text, text.replace("Then read", "Then  read")):
        assert not blocked(w.submit(owner)), owner


def test_a_waiting_line_under_a_respawn_mark_alone_registers(sup, two):
    """Fix brief 4, item 4: the act on the line after `RESPAWN:` registers as on the first."""
    sup.note("RESPAWN:", more=f"\n{wait_on(JOB)}\n")
    assert sup.poll() is None and not sup.fx.queued
    result()
    said = sup.poll()
    assert said and "waits for" in said and sup.sent()["ids"] == [JOB]



@pytest.mark.parametrize("alone", [False, True], ids=["attended", "unattended"])
def test_the_named_result_after_four_in_an_hour(sup, two, alone):
    """Fix brief 4, item 5: stage 2, like stage 1, has no hourly bound in an unattended chain."""
    from test_codex_offer import unattended
    if alone:
        unattended(sup)
    result()
    sup.note(wait_on(JOB))
    now = time.time() + 100
    f = waiter._wakes_file(state(), str(two[0].resolve()), T1)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"session": T1, "at": [now - 40, now - 30, now - 20, now - 10],
                             "ids": []}))
    said = sup.poll()
    assert (said is not None and "waits for" in said) is alone
    assert len(sup.fx.queued) == int(alone)
