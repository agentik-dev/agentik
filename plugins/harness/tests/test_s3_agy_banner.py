"""Row s3-prep-agy-next-move: the Antigravity Studio Next Move module (R1 to R11).

A blocker record kept by a closed transition table, a reader that validates a record read
back, and a renderer that picks one next move and never suggests `agy -r` on a conversation
that may be running. Every name, path and id here is made up.
"""

import ast
import copy
import itertools
import json
import os
import unittest

from agentik_harness import agy_banner as ab
from agentik_harness import band, conversations_client

CID = "conv-0001-alpha"
CID2 = "conv-0002-beta"
SUCC = "conv-0003-gamma"
OLD_SUCC = "conv-0009-omega"
REPO = "/srv/example/repo"
BLOCK = {
    "kind": "question",
    "summary": "Which port should the example service use?",
    "prompt": "Use port 8080 and continue with the next act.",
    "repo": REPO,
}
NEW_BLOCK = {
    "kind": "decision",
    "summary": "Keep the old table or move to the new one?",
    "prompt": "Move to the new table and rerun its tests.",
    "repo": "/srv/example/other",
}
ESC = "\x1b[31m"
SOURCE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "plugin", "lib", "agentik_harness", "agy_banner.py",
)


def rec(state, cid=CID, since=50, **extra):
    doc = {"schema": ab.SCHEMA, "conversation_id": cid, "state": state, "since": since}
    if state == "blocked":
        doc.update(BLOCK)
    if state == "handed":
        doc["successor_cid"] = OLD_SUCC
    doc.update(extra)
    return doc


def meter(cid=CID, **extra):
    doc = {
        "conversation_id": cid,
        "agent_state": "idle",
        "running_subagents": 0,
        "tool_confirmation_pending": False,
        "swarm_active": False,
        "swarm_worker_names": [],
        "successor_cid": "",
        "handover_state": "none",
        "updated_at_epoch": 150,
    }
    doc.update(extra)
    return doc


class Boom(object):
    """A value whose truth, equality and text all raise."""

    def __bool__(self):
        raise RuntimeError("boom")

    def __eq__(self, other):
        raise RuntimeError("boom")

    def __ne__(self, other):
        raise RuntimeError("boom")

    __hash__ = object.__hash__

    def __str__(self):
        raise RuntimeError("boom")


class HostileDict(dict):
    def get(self, *args, **kwargs):
        raise RuntimeError("boom")

    def __getitem__(self, key):
        raise RuntimeError("boom")

    def __contains__(self, key):
        raise RuntimeError("boom")


def raising_iter():
    yield (meter(), rec("blocked", since=100))
    raise RuntimeError("boom")


# R5's twenty cells: (from, event) -> (state, since, what the record holds besides its four keys)
PREV = {
    "unknown": None,
    "running": rec("running"),
    "stopped": rec("stopped"),
    "blocked": rec("blocked"),
    "handed": rec("handed"),
}
ARGS = {"start": {}, "stop": {}, "block": NEW_BLOCK, "hand": {"successor_cid": SUCC}}
NOW = 200
TABLE = {
    ("unknown", "start"): ("running", NOW, {}),
    ("unknown", "stop"): ("stopped", NOW, {}),
    ("unknown", "block"): ("blocked", NOW, NEW_BLOCK),
    ("unknown", "hand"): ("handed", NOW, {"successor_cid": SUCC}),
    ("running", "start"): ("running", 50, {}),
    ("running", "stop"): ("stopped", NOW, {}),
    ("running", "block"): ("blocked", NOW, NEW_BLOCK),
    ("running", "hand"): ("handed", NOW, {"successor_cid": SUCC}),
    ("stopped", "start"): ("running", NOW, {}),
    ("stopped", "stop"): ("stopped", 50, {}),
    ("stopped", "block"): ("blocked", NOW, NEW_BLOCK),
    ("stopped", "hand"): ("handed", NOW, {"successor_cid": SUCC}),
    ("blocked", "start"): ("running", NOW, {}),
    ("blocked", "stop"): ("stopped", NOW, {}),
    ("blocked", "block"): ("blocked", NOW, NEW_BLOCK),
    ("blocked", "hand"): ("handed", NOW, {"successor_cid": SUCC}),
    ("handed", "start"): ("handed", 50, {"successor_cid": OLD_SUCC}),
    ("handed", "stop"): ("handed", 50, {"successor_cid": OLD_SUCC}),
    ("handed", "block"): ("handed", 50, {"successor_cid": OLD_SUCC}),
    ("handed", "hand"): ("handed", 50, {"successor_cid": OLD_SUCC}),
}

# R5's refusals: (name, step's keyword arguments, the argument the message names)
GOOD = {"record": None, "event": "start", "cid": CID, "now": NOW}
ERRORS = [
    ("cid escape", {"cid": ESC + "x"}, "cid"),
    ("cid int", {"cid": 7}, "cid"),
    ("cid dotdot", {"cid": "a..b"}, "cid"),
    ("event escape", {"event": ESC + "start"}, "event"),
    ("event unknown", {"event": "resume"}, "event"),
    ("now text", {"now": ESC}, "now"),
    ("now bool", {"now": True}, "now"),
    ("now nan", {"now": float("nan")}, "now"),
    ("now inf", {"now": float("inf")}, "now"),
    ("now negative", {"now": -1}, "now"),
    ("now none", {"now": None}, "now"),
    ("now float", {"now": 1.5}, "now"),
    ("now whole float", {"now": 200.0}, "now"),
    ("now 2**53 + 1", {"now": 2 ** 53 + 1}, "now"),
    ("now 10**5000", {"now": 10 ** 5000}, "now"),
    ("block kind escape", dict(BLOCK, event="block", kind=ESC + "question"), "kind"),
    ("block kind unknown", dict(BLOCK, event="block", kind="choice"), "kind"),
    ("block kind missing", dict(BLOCK, event="block", kind=None), "kind"),
    ("block summary escape", dict(BLOCK, event="block", summary=ESC + "which"), "summary"),
    ("block summary missing", dict(BLOCK, event="block", summary=None), "summary"),
    ("block prompt escape", dict(BLOCK, event="block", prompt="go " + ESC), "prompt"),
    ("block prompt missing", dict(BLOCK, event="block", prompt=None), "prompt"),
    ("block repo escape", dict(BLOCK, event="block", repo="/srv/" + ESC), "repo"),
    ("block repo relative", dict(BLOCK, event="block", repo="srv/example"), "repo"),
    ("block repo missing", dict(BLOCK, event="block", repo=None), "repo"),
    ("block takes no successor", dict(BLOCK, event="block", successor_cid=SUCC), "successor_cid"),
    ("hand successor escape", {"event": "hand", "successor_cid": ESC + "x"}, "successor_cid"),
    ("hand successor missing", {"event": "hand"}, "successor_cid"),
    ("hand successor is cid", {"event": "hand", "successor_cid": CID}, "successor_cid"),
    ("hand takes no kind", {"event": "hand", "successor_cid": SUCC, "kind": "question"}, "kind"),
    ("start takes no summary", {"event": "start", "summary": ESC + "x"}, "summary"),
    ("start takes no repo", {"event": "start", "repo": REPO}, "repo"),
    ("stop takes no successor", {"event": "stop", "successor_cid": SUCC}, "successor_cid"),
    ("stop takes no prompt", {"event": "stop", "prompt": "go"}, "prompt"),
]

# R3's refused texts, each placed inside an otherwise good text
BAD_TEXTS = [
    ("7-bit CSI", "a\x1b[31mb"),
    ("8-bit CSI", "a\x9b31mb"),
    ("OSC", "a\x1b]0;title\x07b"),
    ("8-bit OSC", "a\x9d0;title\x9cb"),
    ("C1 CSI byte", "a\x9bb"),
    ("tab", "a\tb"),
    ("line feed", "a\nb"),
    ("carriage return", "a\rb"),
    ("NUL", "a\x00b"),
    ("DEL", "a\x7fb"),
    ("NEL", "a\x85b"),
    ("U+2028", "a\u2028b"),
    ("U+2029", "a\u2029b"),
    ("U+202E", "a\u202eb"),
    ("U+2066", "a\u2066b"),
    ("U+200B", "a\u200bb"),
    ("U+FEFF", "a\ufeffb"),
    ("U+00AD", "a\u00adb"),
    ("U+2060", "a\u2060b"),
    ("lone surrogate", "a\ud800b"),
]
CAPS = {"summary": 120, "prompt": 500, "repo": 1024}

# Ids: each judged by band.valid_conversation_id
IDS = [
    "conv-0001", "a", "_x", "0", "A.b-c_d", "x" * 128, "x" * 129, ".hidden", "-lead",
    "a..b", "a/b", "a b", "", "conv\n", "conv-0001\n", "conv\x1b", "\u00e9t\u00e9", "a.", "../x",
    "a\u200b", "a\\b", "a:b",
]

# R8's repositories: a space, a quote, `$`, a non-ASCII letter, a plain path, and more
REPOS = [
    "/srv/example/my repo",
    "/srv/example/it's",
    "/srv/example/$HOME",
    "/srv/example/\u00dcn\u00efcode",
    "/srv/example/repo",
    '/srv/example/say "hi"',
    "/srv/example/a;b&c",
    "/",
]


class RecordTest(unittest.TestCase):
    def test_r5_the_twenty_cells(self):
        self.assertEqual(len(TABLE), 20)
        for (frm, event), (state, since, extra) in sorted(TABLE.items()):
            with self.subTest(frm=frm, event=event):
                before = copy.deepcopy(PREV[frm])
                out = ab.step(PREV[frm], event, CID, NOW, **ARGS[event])
                self.assertEqual(PREV[frm], before)
                want = {"schema": ab.SCHEMA, "conversation_id": CID, "state": state, "since": since}
                want.update(extra)
                self.assertEqual(out, want)
                self.assertIsNot(out, PREV[frm])
                self.assertEqual(ab.load_record(out, CID), out)

    def test_r5_a_record_of_another_conversation_or_junk_is_unknown(self):
        for name, prev in (("other cid", rec("blocked", cid=CID2)), ("junk", ["x"]),
                           ("bad schema", rec("running", schema="x"))):
            with self.subTest(name):
                out = ab.step(prev, "stop", CID, NOW)
                self.assertEqual(out["state"], "stopped")
                self.assertEqual(out["since"], NOW)
                self.assertEqual(out["conversation_id"], CID)

    def test_r5_errors_name_the_argument_never_the_value(self):
        for name, args, arg in ERRORS:
            with self.subTest(name):
                kw = dict(GOOD)
                kw.update(args)
                with self.assertRaises(ab.BlockerError) as cm:
                    ab.step(**kw)
                self.assertIsInstance(cm.exception, ValueError)
                msg = str(cm.exception)
                self.assertIn(arg, msg)
                self.assertNotIn("\x1b", msg)
                self.assertNotIn("[31m", msg)
                value = args.get(arg)
                if isinstance(value, str) and value:
                    self.assertNotIn(value, msg)
                    self.assertNotIn(repr(value), msg)

    def test_r3_texts(self):
        for field, cap in sorted(CAPS.items()):
            pre = "/" if field == "repo" else ""
            cases = [(name, pre + text, False) for name, text in BAD_TEXTS]
            cases += [
                ("leading space", " " + pre + "abc", False),
                ("trailing space", pre + "abc ", False),
                ("empty", "", False),
                ("not a str", 12, False),
                ("cap", pre + "a" * (cap - len(pre)), True),
                ("cap plus one", pre + "a" * (cap + 1 - len(pre)), False),
                ("non-ASCII letters", pre + "\u00fcber caf\u00e9 \u591a", True),
                ("inner space", pre + "a b", True),
            ]
            if field == "repo":
                cases.append(("relative", "srv/example", False))
            for name, text, ok in cases:
                with self.subTest(field=field, case=name):
                    block = dict(BLOCK)
                    block[field] = text
                    doc = rec("blocked", **{field: text})
                    if ok:
                        out = ab.step(None, "block", CID, NOW, **block)
                        self.assertEqual(out[field], text)
                        self.assertEqual(ab.load_record(doc), doc)
                    else:
                        with self.assertRaises(ab.BlockerError):
                            ab.step(None, "block", CID, NOW, **block)
                        self.assertIsNone(ab.load_record(doc))

    def test_r3_ids_follow_band(self):
        self.assertGreaterEqual(len(IDS), 14)
        for cid in IDS:
            with self.subTest(cid=cid):
                ok = band.valid_conversation_id(cid)
                self.assertEqual(ab.load_record(rec("running", cid=cid)) is not None, ok)
                if ok:
                    self.assertEqual(ab.step(None, "start", cid, NOW)["conversation_id"], cid)
                else:
                    with self.assertRaises(ab.BlockerError):
                        ab.step(None, "start", cid, NOW)
        for cid in (7, None, b"conv-0001", ["conv-0001"]):
            with self.subTest(cid=cid):
                self.assertIsNone(ab.load_record(rec("running", cid=cid)))
                with self.assertRaises(ab.BlockerError):
                    ab.step(None, "start", cid, NOW)

    def test_r4_tampered_records(self):
        cases = []
        for key in ("schema", "conversation_id", "state", "since"):
            cases.append(("missing " + key, {key: None}, "drop"))
        for key in ("kind", "summary", "prompt", "repo"):
            cases.append(("missing " + key, {key: None}, "drop"))
            cases.append((key + " int", {key: 1}, "set"))
            cases.append((key + " list", {key: ["a"]}, "set"))
        cases += [
            ("schema int", {"schema": 1}, "set"),
            ("another schema", {"schema": "agentik.agy-next/2"}, "set"),
            ("cid int", {"conversation_id": 1}, "set"),
            ("cid bad", {"conversation_id": "a/b"}, "set"),
            ("state int", {"state": 1}, "set"),
            ("state unknown", {"state": "unknown"}, "set"),
            ("state outside", {"state": "Running"}, "set"),
            ("since text", {"since": "100"}, "set"),
            ("since True", {"since": True}, "set"),
            ("since nan", {"since": float("nan")}, "set"),
            ("since inf", {"since": float("inf")}, "set"),
            ("since -1", {"since": -1}, "set"),
            ("since none", {"since": None}, "set"),
            ("since float", {"since": 100.5}, "set"),
            ("since whole float", {"since": 100.0}, "set"),
            ("since 2**53 + 1", {"since": 2 ** 53 + 1}, "set"),
            ("since 10**5000", {"since": 10 ** 5000}, "set"),
            ("kind outside", {"kind": "choice"}, "set"),
            ("repo relative", {"repo": "srv/example"}, "set"),
        ]
        for name, change, how in cases:
            with self.subTest(name):
                doc = rec("blocked")
                if how == "drop":
                    for key in change:
                        del doc[key]
                else:
                    doc.update(change)
                self.assertIsNone(ab.load_record(doc))
        for name, succ in (("successor int", 1), ("successor bad", "a..b"),
                           ("successor is self", CID), ("successor missing", None)):
            with self.subTest(name):
                doc = rec("handed")
                if succ is None:
                    del doc["successor_cid"]
                else:
                    doc["successor_cid"] = succ
                self.assertIsNone(ab.load_record(doc))
        with self.subTest("another cid than asked"):
            self.assertIsNone(ab.load_record(rec("blocked"), CID2))
            self.assertEqual(ab.load_record(rec("blocked"), CID), rec("blocked"))

    def test_r4_unknown_keys_are_dropped(self):
        for state in ("running", "stopped", "blocked", "handed"):
            with self.subTest(state=state):
                doc = rec(state, extra=1, note="x")
                if state in ("running", "stopped"):
                    doc.update(BLOCK)
                    doc["successor_cid"] = SUCC
                out = ab.load_record(doc)
                self.assertEqual(out, rec(state))
                self.assertIn("extra", doc)
        with self.subTest("since at the bounds"):
            self.assertEqual(ab.load_record(rec("running", since=0))["since"], 0)
            self.assertEqual(ab.load_record(rec("running", since=2 ** 53))["since"], 2 ** 53)

    def test_r4_junk_never_raises(self):
        junk = [None, [], ["schema"], "x", "", 3, 3.5, True, b"{}", {1: 2}, {"schema": ab.SCHEMA},
                set(), object(), Boom(), HostileDict(rec("running")),
                rec("running", conversation_id=Boom()), rec("running", since=Boom()),
                dict(rec("running"), state=Boom()), rec("blocked", summary=Boom()),
                rec("running", since=10 ** 400), rec("running", since=10 ** 5000)]
        for i, value in enumerate(junk):
            with self.subTest(i=i):
                self.assertIsNone(ab.load_record(value))
                self.assertIsNone(ab.load_record(rec("running"), Boom()))

    def test_r4_json_round_trip(self):
        outs = []
        for (frm, event) in sorted(TABLE):
            outs.append(ab.step(PREV[frm], event, CID, NOW, **ARGS[event]))
            outs.append(ab.step(PREV[frm], event, CID, 2 ** 53, **ARGS[event]))
        for i, out in enumerate(outs):
            with self.subTest(i=i):
                self.assertEqual(ab.load_record(json.loads(json.dumps(out))), out)

    def test_r14_times_are_bounded_integers(self):
        cases = [(0, True), (2 ** 53, True), (2 ** 53 + 1, False), (10 ** 5000, False),
                 (1.5, False), (200.0, False), (-1, False), (True, False)]
        for i, (now, ok) in enumerate(cases):
            with self.subTest(i=i, type=type(now).__name__):
                if ok:
                    out = ab.step(None, "stop", CID, now)
                    self.assertEqual(out["since"], now)
                    self.assertEqual(ab.load_record(json.loads(json.dumps(out))), out)
                    self.assertEqual(ab.load_record(rec("blocked", since=now)), rec("blocked", since=now))
                else:
                    with self.assertRaises(ab.BlockerError) as cm:
                        ab.step(None, "stop", CID, now)
                    self.assertIn("now", str(cm.exception))
                    self.assertIsNone(ab.load_record(rec("blocked", since=now)))


class MoveTest(unittest.TestCase):
    def test_r6_an_eligible_pair_attaches(self):
        for name, m in (("full meter", meter()), ("bare meter", {"conversation_id": CID}),
                        ("stale busy", meter(agent_state="working", updated_at_epoch=99)),
                        ("stale busy float", meter(agent_state="working", updated_at_epoch=99.999)),
                        ("stale no state", meter(agent_state=None, updated_at_epoch=0))):
            with self.subTest(name):
                move = ab.next_move([(m, rec("blocked", since=100))])
                self.assertEqual(move.kind, "attach")
                self.assertEqual(move.conversation_id, CID)

    def test_r6_each_exclusion_alone(self):
        blocked = rec("blocked", since=100)
        cases = [
            ("record running", meter(), rec("running", since=100)),
            ("record stopped", meter(), rec("stopped", since=100)),
            ("record handed", meter(), rec("handed", since=100)),
            ("record junk", meter(), {"state": "blocked"}),
            ("meter none", None, blocked),
            ("meter list", [("conversation_id", CID)], blocked),
            ("meter other cid", meter(cid=CID2), blocked),
            ("meter no cid", {"agent_state": "idle"}, blocked),
            ("successor", meter(successor_cid=OLD_SUCC), blocked),
            ("handover requested", meter(handover_state="requested"), blocked),
            ("handover unspawned", meter(handover_state="written_unspawned"), blocked),
            ("handover none value", meter(handover_state=None), blocked),
            ("swarm active", meter(swarm_active=True), blocked),
            ("swarm worker", meter(swarm_worker=True), blocked),
            ("tool confirmation", meter(tool_confirmation_pending=True), blocked),
            ("live wave", meter(swarm_worker_names=["worker-1"]), blocked),
            ("parent", meter(parent_cid="conv-0007"), blocked),
            ("subagent", meter(running_subagents=1), blocked),
            ("subagent bool", meter(running_subagents=False), blocked),
            ("subagent text", meter(running_subagents="0"), blocked),
            ("subagent float", meter(running_subagents=0.0), blocked),
            ("subagent none", meter(running_subagents=None), blocked),
            ("busy fresh", meter(agent_state="working"), blocked),
            ("busy at since", meter(agent_state="working", updated_at_epoch=100), blocked),
            ("busy no time", meter(agent_state="working", updated_at_epoch=None), blocked),
            ("busy bool time", meter(agent_state="working", updated_at_epoch=False), blocked),
            ("busy nan time", meter(agent_state="working", updated_at_epoch=float("nan")), blocked),
            ("busy text time", meter(agent_state="working", updated_at_epoch="99"), blocked),
            ("idle uppercase", meter(agent_state="IDLE"), blocked),
            ("tool use", meter(agent_state="tool_use"), blocked),
            ("hostile flag", meter(swarm_active=Boom()), blocked),
            ("hostile cid", meter(cid=Boom()), blocked),
            ("hostile meter", HostileDict(meter()), blocked),
        ]
        for name, m, r in cases:
            with self.subTest(name):
                move = ab.next_move([(m, r)])
                self.assertEqual(move, ab.NextMove("none", None, None, None, None, 0))
        with self.subTest("busy one below since admits"):
            m = meter(agent_state="working", updated_at_epoch=99)
            self.assertEqual(ab.next_move([(m, blocked)]).kind, "attach")

    def test_r7_here_comes_first(self):
        here_rec = rec("blocked", cid=CID2, since=500, **NEW_BLOCK)
        sessions = [(meter(), rec("blocked", since=100)),
                    (meter(cid=CID2, agent_state="working", swarm_active=True), here_rec)]
        move = ab.next_move(sessions, here=CID2)
        self.assertEqual(move.kind, "here")
        self.assertEqual(move.conversation_id, CID2)
        self.assertIsNone(move.command)
        self.assertEqual(move.prompt, NEW_BLOCK["prompt"])
        self.assertEqual(move.others, 1)
        self.assertEqual(move.segment, "NEXT here: %s (+1)" % NEW_BLOCK["summary"])

    def test_r7_here_not_blocked_falls_to_attach(self):
        for name, here, here_rec in (("running", CID2, rec("running", cid=CID2)),
                                     ("absent", "conv-0404", None),
                                     ("invalid", "a/b", None),
                                     ("not a str", 7, None)):
            with self.subTest(name):
                sessions = [(meter(), rec("blocked", since=100))]
                if here_rec is not None:
                    sessions.append((meter(cid=CID2), here_rec))
                move = ab.next_move(sessions, here=here)
                self.assertEqual(move.kind, "attach")
                self.assertEqual(move.conversation_id, CID)
                self.assertEqual(move.others, 0)

    def test_r7_here_is_never_attached(self):
        sessions = [(meter(cid=CID2), rec("running", cid=CID2)),
                    (meter(), rec("blocked", since=100))]
        move = ab.next_move(sessions, here=CID)
        self.assertEqual(move.kind, "here")
        self.assertEqual(move.others, 0)
        move = ab.next_move([(meter(), rec("stopped"))], here=CID)
        self.assertEqual(move.kind, "none")

    def test_r7_ordering_and_others(self):
        sessions = [
            (meter(cid="conv-a"), rec("blocked", cid="conv-a", since=300)),
            (meter(cid="conv-c"), rec("blocked", cid="conv-c", since=200)),
            (meter(cid="conv-b"), rec("blocked", cid="conv-b", since=200)),
            (meter(cid="conv-d", agent_state="working"), rec("blocked", cid="conv-d", since=10)),
            (meter(cid="conv-e"), rec("stopped", cid="conv-e", since=1)),
        ]
        move = ab.next_move(sessions)
        self.assertEqual(move.kind, "attach")
        self.assertEqual(move.conversation_id, "conv-b")
        self.assertEqual(move.others, 2)
        self.assertEqual(move.prompt, BLOCK["prompt"])
        self.assertEqual(ab.next_move(list(reversed(sessions))).conversation_id, "conv-b")
        self.assertEqual(ab.next_move(iter(sessions)).conversation_id, "conv-b")
        move = ab.next_move(sessions, here="conv-b")
        self.assertEqual((move.kind, move.conversation_id, move.others), ("here", "conv-b", 2))

    def test_r7_junk_never_raises(self):
        good = (meter(), rec("blocked", since=100))
        for name, sessions in (("none", None), ("int", 5), ("string", "ab"), ("dict", {"a": 1}),
                               ("raising iterator", raising_iter()), ("hostile pair", [(Boom(), Boom())])):
            with self.subTest(name):
                move = ab.next_move(sessions)
                self.assertIsInstance(move, ab.NextMove)
                self.assertEqual(move.kind, "none")
        with self.subTest("junk items are skipped"):
            sessions = [None, 3, "ab", (1, 2, 3), (good[0],), [good[0], good[1], 1], good, Boom()]
            move = ab.next_move(sessions)
            self.assertEqual((move.kind, move.conversation_id, move.others), ("attach", CID, 0))
        with self.subTest("none move"):
            self.assertEqual(ab.next_move([]), ab.NextMove("none", None, None, None, None, 0))

    def test_r13_one_busy_pair_excludes_the_conversation(self):
        blocked = rec("blocked", since=100)
        idle = (meter(), blocked)
        busy_cases = [
            ("busy meter", (meter(agent_state="working"), blocked)),
            ("subagent", (meter(running_subagents=2), blocked)),
            ("live wave", (meter(swarm_active=True, swarm_worker_names=["worker-1"]), blocked)),
            ("tool confirmation", (meter(tool_confirmation_pending=True), blocked)),
            ("newer start", (meter(), rec("running", since=150))),
            ("handed", (meter(), rec("handed", since=150))),
        ]
        for name, busy in busy_cases:
            for order, sessions in (("busy first", [busy, idle]), ("busy last", [idle, busy]),
                                    ("repeated", [idle, idle, busy, idle, idle])):
                with self.subTest(name, order=order):
                    self.assertEqual(ab.next_move(sessions),
                                     ab.NextMove("none", None, None, None, None, 0))
                    other = (meter(cid=CID2), rec("blocked", cid=CID2, since=500))
                    move = ab.next_move(sessions + [other])
                    self.assertEqual((move.kind, move.conversation_id, move.others),
                                     ("attach", CID2, 0))
                    move = ab.next_move([other] + sessions)
                    self.assertEqual((move.kind, move.conversation_id, move.others),
                                     ("attach", CID2, 0))

    def test_r13_repeated_idle_pairs_count_once_whatever_the_order(self):
        older = rec("blocked", since=100)
        newer = rec("blocked", since=120, **NEW_BLOCK)
        other = (meter(cid=CID2), rec("blocked", cid=CID2, since=500))
        moves = set()
        for sessions in ([(meter(), older), (meter(), newer), other],
                         [other, (meter(), newer), (meter(), older)],
                         [(meter(), older), other, (meter(), older), (meter(), newer)]):
            move = ab.next_move(sessions)
            self.assertEqual((move.kind, move.conversation_id, move.others), ("attach", CID, 1))
            moves.add(move)
        self.assertEqual(len(moves), 1)

    def test_r15_a_busy_meter_excludes_its_conversation_whatever_its_record(self):
        idle = (meter(), rec("blocked", since=100))
        float_start = rec("running", since=150)
        float_start["since"] = 150.0
        junk_block = rec("blocked", since=100, summary="a" + ESC + "b")
        busy_meters = [
            ("busy fresh", meter(agent_state="working", updated_at_epoch=500)),
            ("busy no time", meter(agent_state="working", updated_at_epoch=None)),
            ("busy minus inf", meter(agent_state="working", updated_at_epoch=float("-inf"))),
            ("successor", meter(successor_cid=OLD_SUCC)),
            ("handover requested", meter(handover_state="requested")),
            ("live wave", meter(swarm_active=True, swarm_worker_names=["worker-1"])),
            ("swarm worker", meter(swarm_worker=True)),
            ("parent", meter(parent_cid="conv-0007")),
            ("tool confirmation", meter(tool_confirmation_pending=True)),
            ("subagent", meter(running_subagents=1)),
        ]
        records = [
            ("record missing", None),
            ("record junk", junk_block),
            ("record float time", float_start),
            ("record of another", rec("blocked", cid=SUCC, since=100)),
            ("record of here", rec("blocked", cid=CID2, since=100)),
            ("running record of here", rec("running", cid=CID2, since=400)),
        ]
        for mname, busy_meter in busy_meters:
            for rname, doc in records:
                busy = (busy_meter, doc)
                for order, sessions in (("busy first", [busy, idle]), ("busy last", [idle, busy]),
                                        ("repeated", [idle, idle, busy, idle])):
                    for here in (None, CID2):
                        with self.subTest(mname, record=rname, order=order, here=here):
                            move = ab.next_move(sessions, here=here)
                            self.assertNotEqual(move.kind, "attach")
                            self.assertIsNone(move.command)
                            self.assertEqual(move.others, 0)
                            if here == CID2 and rname == "record of here":
                                self.assertEqual(move.kind, "here")
                            else:
                                self.assertEqual(move.kind, "none")

    def test_r15_the_batch_read_case(self):
        busy = meter(agent_state="working", updated_at_epoch=500)
        idle = (meter(), rec("blocked", since=100))
        start = ab.step(None, "start", CID2, 400)
        for order, sessions in (("busy first", [(busy, start), idle]),
                                ("busy last", [idle, (busy, start)])):
            with self.subTest(order):
                self.assertEqual(ab.next_move(sessions, here=CID2),
                                 ab.NextMove("none", None, None, None, None, 0))
        here_rec = rec("blocked", cid=CID2, since=100)
        move = ab.next_move([(busy, here_rec), idle], here=CID2)
        self.assertEqual((move.kind, move.conversation_id, move.others), ("here", CID2, 0))

    def test_r15_a_busy_meter_at_minus_infinity(self):
        m = json.loads('{"conversation_id": "%s", "agent_state": "working", '
                       '"updated_at_epoch": -Infinity}' % CID)
        self.assertEqual(ab.next_move([(m, rec("blocked", since=100))]),
                         ab.NextMove("none", None, None, None, None, 0))
        self.assertEqual(ab.next_move([(meter(agent_state="working", updated_at_epoch=float("-inf")),
                                        rec("blocked", since=100))]).kind, "none")

    def test_r15_a_quiet_meter_without_a_record_excludes_nothing(self):
        idle = (meter(), rec("blocked", since=100))
        for name, quiet in (("idle meter", meter()), ("bare meter", {"conversation_id": CID}),
                            ("meter of no id", meter(cid=None, agent_state="working")),
                            ("hostile meter", HostileDict(meter(agent_state="working")))):
            with self.subTest(name):
                move = ab.next_move([(quiet, None), idle])
                self.assertEqual((move.kind, move.conversation_id), ("attach", CID))

    def test_r16_the_newest_record_of_here_decides(self):
        blocked = ab.step(None, "block", CID2, 100, **BLOCK)
        newer_block = ab.step(blocked, "block", CID2, 300, **NEW_BLOCK)
        handed = ab.step(blocked, "hand", CID2, 300, successor_cid=SUCC)
        running = ab.step(blocked, "start", CID2, 300)
        stopped = ab.step(blocked, "stop", CID2, 300)
        attach = (meter(), rec("blocked", since=50))
        for name, newer in (("handed", handed), ("running", running), ("stopped", stopped)):
            for order, pairs in (("newer first", [(meter(CID2), newer), (meter(CID2), blocked)]),
                                 ("newer last", [(meter(CID2), blocked), (meter(CID2), newer)])):
                with self.subTest(name, order=order):
                    self.assertEqual(ab.next_move(pairs, here=CID2),
                                     ab.NextMove("none", None, None, None, None, 0))
                    move = ab.next_move(pairs + [attach], here=CID2)
                    self.assertEqual((move.kind, move.conversation_id), ("attach", CID))
        moves = set()
        for order, pairs in (("old first", [(meter(CID2), blocked), (meter(CID2), newer_block)]),
                             ("new first", [(meter(CID2), newer_block), (meter(CID2), blocked)])):
            with self.subTest("two blocked", order=order):
                move = ab.next_move(pairs, here=CID2)
                self.assertEqual(move.kind, "here")
                self.assertEqual(move.prompt, NEW_BLOCK["prompt"])
                moves.add(move)
        self.assertEqual(len(moves), 1)
        with self.subTest("an older handed record gives no here move in either order"):
            old_hand = ab.step(None, "hand", CID2, 50, successor_cid=SUCC)
            for pairs in ([(meter(CID2), old_hand), (meter(CID2), blocked)],
                          [(meter(CID2), blocked), (meter(CID2), old_hand)]):
                self.assertEqual(ab.next_move(pairs, here=CID2),
                                 ab.NextMove("none", None, None, None, None, 0))
                move = ab.next_move(pairs + [attach], here=CID2)
                self.assertEqual((move.kind, move.conversation_id), ("attach", CID))
        with self.subTest("a tie at one since gives the same move in either order"):
            tied = ab.step(None, "start", CID2, 100)
            a = ab.next_move([(meter(CID2), blocked), (meter(CID2), tied)], here=CID2)
            b = ab.next_move([(meter(CID2), tied), (meter(CID2), blocked)], here=CID2)
            self.assertEqual(a, b)

    def test_inputs_unchanged(self):
        sessions = [(meter(), rec("blocked", since=100)),
                    (meter(cid=CID2), rec("blocked", cid=CID2, since=90, extra=1))]
        before = copy.deepcopy(sessions)
        ab.next_move(sessions, here=CID)
        ab.next_move(sessions)
        self.assertEqual(sessions, before)
        doc = rec("blocked", extra=1)
        before = copy.deepcopy(doc)
        ab.load_record(doc)
        for event in ab.EVENTS:
            ab.step(doc, event, CID, NOW, **ARGS[event])
        self.assertEqual(doc, before)


def build_handover_chain(length, last_variant="blocked", last_extra_meter=None,
                         record_ahead_at=None, meter_ahead_at=None,
                         meter_ahead_successor_only=False, last_extra_older_block=False):
    """Build a chain H0 -> H1 -> ... -> H(n-1) as `step` and respawn write it (R5)."""
    cids = ["conv-hop-%d" % i for i in range(length)]
    pairs = []
    for i in range(length - 1):
        cid = cids[i]
        nxt = cids[i + 1]
        t_blk = 100 + i * 20
        t_hand = t_blk + 10
        blk = ab.step(
            None, "block", cid, t_blk,
            kind="question",
            summary="Hop %d needs an answer?" % i,
            prompt="Answer hop %d." % i,
            repo=REPO,
        )
        hand = ab.step(blk, "hand", cid, t_hand, successor_cid=nxt)
        m_extra = {"predecessor_cid": cids[i - 1]} if i > 0 else {}
        if record_ahead_at == i:
            m = meter(cid=cid, handover_state="none", successor_cid="", **m_extra)
            pairs.append((m, blk))
            pairs.append((m, hand))
        elif meter_ahead_at == i:
            if meter_ahead_successor_only:
                m = meter(cid=cid, handover_state="none", successor_cid=nxt, **m_extra)
            else:
                m = meter(cid=cid, handover_state="completed", successor_cid=nxt,
                          handed_over_at=t_hand, **m_extra)
            pairs.append((m, blk))
        else:
            m = meter(cid=cid, handover_state="completed", successor_cid=nxt,
                      handed_over_at=t_hand, **m_extra)
            pairs.append((m, blk))
            pairs.append((m, hand))

    last_cid = cids[-1]
    t_last = 100 + (length - 1) * 20
    m_last_extra = {
        "predecessor_cid": cids[-2],
        "handover_state": "none",
        "successor_cid": "",
    }
    if last_extra_meter:
        m_last_extra.update(last_extra_meter)
    m_last = meter(cid=last_cid, **m_last_extra)

    if last_variant == "blocked":
        if last_extra_older_block:
            old_blk = ab.step(
                None, "block", last_cid, t_last - 5,
                kind="question",
                summary="Older last hop question?",
                prompt="Old prompt on last hop.",
                repo=REPO,
            )
            pairs.append((m_last, old_blk))
        last_rec = ab.step(
            None, "block", last_cid, t_last,
            kind="decision",
            summary="Last hop decision?",
            prompt="Proceed on last hop.",
            repo=REPO,
        )
        pairs.append((m_last, last_rec))
    elif last_variant == "running":
        pairs.append((m_last, ab.step(None, "start", last_cid, t_last)))
    elif last_variant == "none":
        pairs.append((m_last, None))
    elif last_variant == "record_ahead":
        last_blk = ab.step(
            None, "block", last_cid, t_last,
            kind="decision",
            summary="Last hop decision?",
            prompt="Proceed on last hop.",
            repo=REPO,
        )
        last_hand = ab.step(last_blk, "hand", last_cid, t_last + 10, successor_cid="conv-hop-next")
        pairs.append((m_last, last_blk))
        pairs.append((m_last, last_hand))
    elif last_variant == "meter_ahead":
        last_blk = ab.step(
            None, "block", last_cid, t_last,
            kind="decision",
            summary="Last hop decision?",
            prompt="Proceed on last hop.",
            repo=REPO,
        )
        if meter_ahead_successor_only:
            m_last["successor_cid"] = "conv-hop-next"
        else:
            m_last["handover_state"] = "completed"
            m_last["successor_cid"] = "conv-hop-next"
        pairs.append((m_last, last_blk))
    return cids, pairs


class HereHandoverTest(unittest.TestCase):
    """R4: a handover of `here` gives no `here` move; busy without handover keeps it."""

    def test_r4_handed_record_of_here_at_any_since(self):
        blocked = ab.step(None, "block", CID2, 200, **BLOCK)
        other = (meter(cid=CID), rec("blocked", cid=CID, since=50))
        for label, since in (("older", 50), ("equal", 200), ("newer", 300)):
            handed = ab.step(None, "hand", CID2, since, successor_cid=SUCC)
            for order, pairs in (
                ("handed first", [(meter(CID2), handed), (meter(CID2), blocked)]),
                ("handed last", [(meter(CID2), blocked), (meter(CID2), handed)]),
            ):
                with self.subTest(since=label, order=order):
                    self.assertEqual(
                        ab.next_move(pairs, here=CID2),
                        ab.NextMove("none", None, None, None, None, 0),
                    )
                    move = ab.next_move(pairs + [other], here=CID2)
                    self.assertEqual((move.kind, move.conversation_id, move.others),
                                     ("attach", CID, 0))

    def test_r4_handover_meter_of_here_gives_no_here_move(self):
        blocked = ab.step(None, "block", CID2, 200, **BLOCK)
        other = (meter(cid=CID), rec("blocked", cid=CID, since=50))
        handover_meters = [
            ("completed", meter(cid=CID2, handover_state="completed", successor_cid=SUCC)),
            ("completed no successor", meter(cid=CID2, handover_state="completed", successor_cid="")),
            ("requested", meter(cid=CID2, handover_state="requested")),
            ("written_unspawned", meter(cid=CID2, handover_state="written_unspawned")),
            ("handover_state none value", meter(cid=CID2, handover_state=None)),
            ("successor_cid only", meter(cid=CID2, handover_state="none", successor_cid=SUCC)),
            ("self successor_cid", meter(cid=CID2, handover_state="none", successor_cid=CID2)),
            ("hostile successor_cid", meter(cid=CID2, handover_state="none", successor_cid=Boom())),
        ]
        for name, hm in handover_meters:
            with self.subTest(name, shape="paired with blocked"):
                pairs = [(hm, blocked)]
                self.assertEqual(
                    ab.next_move(pairs, here=CID2),
                    ab.NextMove("none", None, None, None, None, 0),
                )
                move = ab.next_move(pairs + [other], here=CID2)
                self.assertEqual((move.kind, move.conversation_id, move.others),
                                 ("attach", CID, 0))
            with self.subTest(name, shape="separate meter-only pair"):
                idle_pair = (meter(cid=CID2), blocked)
                for order, pairs in (("hm first", [(hm, None), idle_pair]),
                                     ("hm last", [idle_pair, (hm, None)])):
                    self.assertEqual(
                        ab.next_move(pairs, here=CID2),
                        ab.NextMove("none", None, None, None, None, 0),
                    )
                    move = ab.next_move(pairs + [other], here=CID2)
                    self.assertEqual((move.kind, move.conversation_id, move.others),
                                     ("attach", CID, 0))
        with self.subTest("unrelated handover or hostile-cid meter does not suppress here or attach"):
            other_handed = meter(cid=SUCC, handover_state="completed", successor_cid="conv-0004")
            hostile_cid = meter(cid=Boom(), handover_state="completed", successor_cid=SUCC)
            for unrelated in (other_handed, hostile_cid):
                move_here = ab.next_move([(unrelated, None), (meter(cid=CID2), blocked)], here=CID2)
                self.assertEqual((move_here.kind, move_here.conversation_id), ("here", CID2))
                move_attach = ab.next_move([(unrelated, None), other], here=CID2)
                self.assertEqual((move_attach.kind, move_attach.conversation_id), ("attach", CID))

    def test_r4_busy_here_without_handover_keeps_here_move(self):
        blocked = ab.step(None, "block", CID2, 200, **BLOCK)
        busy_cases = [
            ("working", meter(cid=CID2, agent_state="working", updated_at_epoch=500)),
            ("swarm active", meter(cid=CID2, swarm_active=True, swarm_worker_names=["w1"])),
            ("subagents", meter(cid=CID2, running_subagents=2)),
            ("tool confirm", meter(cid=CID2, tool_confirmation_pending=True)),
        ]
        for name, bm in busy_cases:
            with self.subTest(name):
                move = ab.next_move([(bm, blocked)], here=CID2)
                self.assertEqual(move.kind, "here")
                self.assertEqual(move.conversation_id, CID2)
                self.assertEqual(move.prompt, BLOCK["prompt"])


class MultiHopHandoverTest(unittest.TestCase):
    """R5: multi-hop handover chains of length 3 and 5 over both branches of `next_move`."""

    def test_r5_last_blocked_attaches_and_here_moves(self):
        for length in (3, 5):
            cids, pairs = build_handover_chain(length, last_variant="blocked")
            last = cids[-1]
            want_cmd = ab.resume_command(REPO, last)
            for here in [None] + cids[:-1]:
                with self.subTest(length=length, here=here):
                    move = ab.next_move(pairs, here=here)
                    self.assertEqual(move.kind, "attach")
                    self.assertEqual(move.conversation_id, last)
                    self.assertEqual(move.command, want_cmd)
                    self.assertEqual(move.others, 0)
                    for earlier in cids[:-1]:
                        self.assertNotIn(earlier, move.command)
                        self.assertNotEqual(move.conversation_id, earlier)
            with self.subTest(length=length, here=last):
                move = ab.next_move(pairs, here=last)
                self.assertEqual(move.kind, "here")
                self.assertEqual(move.conversation_id, last)
                self.assertIsNone(move.command)
                self.assertEqual(move.prompt, "Proceed on last hop.")
                self.assertEqual(move.others, 0)

    def test_r5_last_unavailable_gives_none_and_never_names_earlier_hop(self):
        variants = [
            ("running", "running", None),
            ("no record", "none", None),
            ("busy working", "blocked", {"agent_state": "working", "updated_at_epoch": 500}),
            ("running subagent", "blocked", {"running_subagents": 1}),
        ]
        for length in (3, 5):
            for name, variant, extra_meter in variants:
                cids, pairs = build_handover_chain(
                    length, last_variant=variant, last_extra_meter=extra_meter
                )
                for here in [None] + cids:
                    with self.subTest(length=length, variant=name, here=here):
                        move = ab.next_move(pairs, here=here)
                        if here == cids[-1] and variant == "blocked":
                            # Busy meter on `here` with no handover still gives `here` (R4).
                            self.assertEqual(move.kind, "here")
                            self.assertEqual(move.conversation_id, cids[-1])
                            self.assertIsNone(move.command)
                        else:
                            self.assertEqual(move, ab.NextMove("none", None, None, None, None, 0))
                        for earlier in cids[:-1]:
                            self.assertNotEqual(move.conversation_id, earlier)
                            if move.command is not None:
                                self.assertNotIn(earlier, move.command)

    def test_r5_order_invariance(self):
        for extra_older in (False, True):
            cids3, pairs3 = build_handover_chain(
                3, last_variant="blocked", last_extra_older_block=extra_older
            )
            with self.subTest(length=3, extra_older=extra_older):
                moves = {ab.next_move(perm) for perm in itertools.permutations(pairs3)}
                self.assertEqual(len(moves), 1)
                move = next(iter(moves))
                self.assertEqual((move.kind, move.conversation_id, move.others),
                                 ("attach", cids3[-1], 0))
                self.assertEqual(move.prompt, "Proceed on last hop.")
            cids5, pairs5 = build_handover_chain(
                5, last_variant="blocked", last_extra_older_block=extra_older
            )
            orders5 = [list(reversed(pairs5))] + [
                pairs5[k:] + pairs5[:k] for k in range(len(pairs5))
            ]
            with self.subTest(length=5, extra_older=extra_older):
                moves = {ab.next_move(seq) for seq in orders5}
                self.assertEqual(len(moves), 1)
                move = next(iter(moves))
                self.assertEqual((move.kind, move.conversation_id, move.others),
                                 ("attach", cids5[-1], 0))
                self.assertEqual(move.prompt, "Proceed on last hop.")
                here_moves = {ab.next_move(seq, here=cids5[0]) for seq in orders5}
                self.assertEqual(here_moves, moves)

    def test_r5_record_ahead_and_meter_ahead(self):
        for length in (3, 5):
            for idx in range(length - 1):
                cids, pairs = build_handover_chain(length, record_ahead_at=idx)
                for order, seq in (("forward", pairs), ("reversed", list(reversed(pairs)))):
                    with self.subTest("record ahead earlier", length=length, idx=idx, order=order):
                        m_none = ab.next_move(seq)
                        self.assertEqual((m_none.kind, m_none.conversation_id, m_none.others),
                                         ("attach", cids[-1], 0))
                        m_here = ab.next_move(seq, here=cids[idx])
                        self.assertEqual((m_here.kind, m_here.conversation_id, m_here.others),
                                         ("attach", cids[-1], 0))
                for succ_only in (False, True):
                    cids, pairs = build_handover_chain(
                        length, meter_ahead_at=idx, meter_ahead_successor_only=succ_only
                    )
                    with self.subTest("meter ahead earlier", length=length, idx=idx,
                                      succ_only=succ_only):
                        m_none = ab.next_move(pairs)
                        self.assertEqual((m_none.kind, m_none.conversation_id, m_none.others),
                                         ("attach", cids[-1], 0))
                        m_here = ab.next_move(pairs, here=cids[idx])
                        self.assertEqual((m_here.kind, m_here.conversation_id, m_here.others),
                                         ("attach", cids[-1], 0))
            cids, pairs = build_handover_chain(length, last_variant="record_ahead")
            for order, seq in (("forward", pairs), ("reversed", list(reversed(pairs)))):
                with self.subTest("record ahead last", length=length, order=order):
                    for here in (None, cids[-1]):
                        self.assertEqual(ab.next_move(seq, here=here),
                                         ab.NextMove("none", None, None, None, None, 0))
            for succ_only in (False, True):
                cids, pairs = build_handover_chain(
                    length, last_variant="meter_ahead", meter_ahead_successor_only=succ_only
                )
                with self.subTest("meter ahead last", length=length, succ_only=succ_only):
                    for here in (None, cids[-1]):
                        self.assertEqual(ab.next_move(pairs, here=here),
                                         ab.NextMove("none", None, None, None, None, 0))

    def test_r5_cycles_and_self_successor_give_none(self):
        for n in (2, 3, 5):
            cids = ["conv-cyc-%d" % i for i in range(n)]
            pairs = []
            for i, cid in enumerate(cids):
                nxt = cids[(i + 1) % n]
                prv = cids[(i - 1) % n]
                blk = ab.step(None, "block", cid, 100 + i * 10, **BLOCK)
                hand = ab.step(blk, "hand", cid, 105 + i * 10, successor_cid=nxt)
                m = meter(cid=cid, handover_state="completed", successor_cid=nxt,
                          predecessor_cid=prv)
                pairs.extend([(m, blk), (m, hand)])
            for here in [None] + cids:
                with self.subTest("cycle", n=n, here=here):
                    self.assertEqual(ab.next_move(pairs, here=here),
                                     ab.NextMove("none", None, None, None, None, 0))
        for state in ("none", "completed"):
            m_self = meter(cid=CID, handover_state=state, successor_cid=CID)
            blk = ab.step(None, "block", CID, 100, **BLOCK)
            for here in (None, CID):
                with self.subTest("self successor", handover_state=state, here=here):
                    self.assertEqual(ab.next_move([(m_self, blk)], here=here),
                                     ab.NextMove("none", None, None, None, None, 0))

    def test_r5_predecessor_cid_alone_never_excludes(self):
        m = meter(cid=CID, predecessor_cid="conv-prev-0", handover_state="none", successor_cid="")
        blk = ab.step(None, "block", CID, 100, **BLOCK)
        move_attach = ab.next_move([(m, blk)])
        self.assertEqual((move_attach.kind, move_attach.conversation_id, move_attach.others),
                         ("attach", CID, 0))
        move_here = ab.next_move([(m, blk)], here=CID)
        self.assertEqual((move_here.kind, move_here.conversation_id, move_here.others),
                         ("here", CID, 0))


class TextTest(unittest.TestCase):
    def test_r8_command_equals_attach_command(self):
        for repo in REPOS:
            with self.subTest(repo=repo):
                want = conversations_client.attach_command(repo, CID)
                self.assertEqual(ab.resume_command(repo, CID), want)
                self.assertNotIn(" -i", want)
                r = rec("blocked", since=100, repo=repo)
                move = ab.next_move([(meter(), r)])
                self.assertEqual(move.command, want)
                self.assertEqual(ab.detail_lines(move), [want, "then send: " + BLOCK["prompt"]])

    def test_r8_resume_command_refuses_what_it_cannot_quote(self):
        for name, repo, cid, arg in (("cid", REPO, "x; rm -r /srv/example", "cid"),
                                     ("cid int", REPO, 7, "cid"),
                                     ("repo", "/srv/" + ESC, CID, "repo"),
                                     ("repo relative", "srv", CID, "repo")):
            with self.subTest(name):
                with self.assertRaises(ab.BlockerError) as cm:
                    ab.resume_command(repo, cid)
                self.assertIn(arg, str(cm.exception))
                self.assertNotIn("\x1b", str(cm.exception))

    def test_r8_segments(self):
        long_name = "/srv/example/" + "n" * 60
        cases = [
            ("plain", REPO, CID, "Which port?", 0,
             "NEXT question repo conv-000: Which port?"),
            ("trailing slash", REPO + "/", CID, "Which port?", 0,
             "NEXT question repo conv-000: Which port?"),
            ("root", "/", CID, "Which port?", 0, "NEXT question / conv-000: Which port?"),
            ("others", REPO, CID, "Which port?", 3, "NEXT question repo conv-000: Which port? (+3)"),
            ("long name", long_name, CID, "Short.", 0,
             "NEXT question %s conv-000: Short." % ("n" * 24)),
        ]
        for name, repo, cid, summary, others, want in cases:
            with self.subTest(name):
                sessions = [(meter(cid=cid), rec("blocked", cid=cid, since=1, repo=repo, summary=summary))]
                for i in range(others):
                    c = "conv-z%d" % i
                    sessions.append((meter(cid=c), rec("blocked", cid=c, since=2)))
                move = ab.next_move(sessions)
                self.assertEqual(move.segment, want)
        for others in (0, 7, 12):
            with self.subTest("long summary", others=others):
                summary = "s" * 120
                sessions = [(meter(), rec("blocked", since=1, repo=long_name, summary=summary,
                                          kind="approval"))]
                for i in range(others):
                    c = "conv-z%d" % i
                    sessions.append((meter(cid=c), rec("blocked", cid=c, since=2)))
                seg = ab.next_move(sessions).segment
                self.assertEqual(len(seg), 96)
                tail = " (+%d)" % others if others else ""
                self.assertTrue(seg.endswith("..." + tail))
                self.assertTrue(seg.startswith("NEXT approval %s conv-000: sss" % ("n" * 24)))
                seg = ab.next_move(sessions, here=CID).segment
                self.assertEqual(len(seg), 96)
                self.assertTrue(seg.startswith("NEXT here: sss"))
                self.assertTrue(seg.endswith("..." + tail))
        with self.subTest("a summary that fits is not cut"):
            room = 96 - len("NEXT here: ")
            sessions = [(meter(), rec("blocked", since=1, summary="t" * room))]
            self.assertEqual(ab.next_move(sessions, here=CID).segment, "NEXT here: " + "t" * room)

    def test_r8_prompt_and_command_never_in_a_segment(self):
        prompt = "PROMPT-MARKER run the example suite"
        for repo in REPOS:
            for here in (None, CID):
                with self.subTest(repo=repo, here=here):
                    r = rec("blocked", since=1, repo=repo, prompt=prompt)
                    move = ab.next_move([(meter(), r)], here=here)
                    self.assertNotIn("PROMPT-MARKER", move.segment)
                    self.assertNotIn("agy -r", move.segment)
                    self.assertNotIn("cd ", move.segment)
                    self.assertEqual(move.prompt, prompt)

    def test_r8_detail_lines(self):
        r = rec("blocked", since=1)
        move = ab.next_move([(meter(), r)], here=CID)
        self.assertEqual(ab.detail_lines(move), ["send: " + BLOCK["prompt"]])
        self.assertEqual(ab.detail_lines(ab.next_move([])), [])
        self.assertEqual(ab.detail_lines(None), [])


class SourceTest(unittest.TestCase):
    ALLOWED = {"collections", "math", "re", "shlex", "unicodedata"}

    def setUp(self):
        with open(SOURCE, encoding="utf-8") as fh:
            self.text = fh.read()
        self.tree = ast.parse(self.text)

    def test_r1_imports_are_standard_library_only(self):
        names = set()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                names.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0)
                names.add(node.module.split(".")[0])
        self.assertTrue(names)
        self.assertLessEqual(names, self.ALLOWED)

    def test_r1_no_file_process_environment_or_clock(self):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Name):
                self.assertNotIn(node.id, ("open", "eval", "exec", "__import__", "input", "print"))
            if isinstance(node, ast.Attribute):
                self.assertNotIn(node.attr, ("environ", "getenv", "time", "now", "system", "Popen"))

    def test_r1_the_surface(self):
        self.assertEqual(sorted(ab.__all__), sorted([
            "SCHEMA", "STATES", "EVENTS", "KINDS", "BlockerError", "NextMove", "load_record",
            "step", "next_move", "resume_command", "detail_lines"]))
        self.assertTrue(issubclass(ab.BlockerError, ValueError))
        self.assertEqual(ab.NextMove._fields,
                         ("kind", "conversation_id", "segment", "command", "prompt", "others"))
        self.assertEqual(ab.SCHEMA, "agentik.agy-next/1")
        self.assertEqual(ab.STATES, ("unknown", "running", "stopped", "blocked", "handed"))
        self.assertEqual(ab.EVENTS, ("start", "stop", "block", "hand"))
        self.assertEqual(ab.KINDS, ("question", "approval", "decision"))

    def test_r2_the_docstring_states_the_limits(self):
        doc = " ".join((ast.get_docstring(self.tree) or "").lower().split())
        for phrase in ("not an observation", "terminal", "agy -r", "authenticates nothing",
                       "where the record lives"):
            self.assertIn(phrase, doc)

    def test_r9_no_entry_point_and_no_em_dash(self):
        self.assertNotIn("__main__", self.text)
        self.assertNotIn("agentik_runner", self.text)
        self.assertNotIn("\u2014", self.text)
        with open(os.path.abspath(__file__), encoding="utf-8") as fh:
            self.assertNotIn("\u2014", fh.read())


if __name__ == "__main__":
    unittest.main()
