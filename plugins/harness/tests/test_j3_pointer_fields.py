"""`j3-harness-pointer-fields`: no field of the handover pointer, of any type or depth, makes a hook raise.

The pointer is a conversation's own `sessions/<cid>/meter.json`. A number is read as a number only
where it is an `int` or `float` (not `bool`) that converts to a finite float, else as absent (R2);
text is read as text only where it is a `str` (R3); Stop's gates fail closed on any truthy value
(R4); a roster is a list of names (R5). A `successor_cid` that is present and not a readable id
holds the pointer: a stale wakeup ends with a message that names no id (R10, R11). Review 3's
mutants of `update_meter`'s failed-write fallback are killed with a read-only session folder (R6).

A list or mapping nested 100,000 deep is built in memory by a loop, so its cases run on every
interpreter; the same depth parsed from a file runs only where the parser loads it (3.15), and
each such test says which interpreter it judges.
"""

import json
import math
import os
import sys
import time
import unittest
from unittest import mock

from agentik_harness import band, hooks, meter
from agentik_harness.band import (
    format_band_markdown,
    handover_unattached_minutes,
    patch_meter,
    read_meter,
    session_dir,
    update_meter,
)
from agentik_harness.hooks import evaluate_stop_handover, handle_hook_event
from tests.test_hooks_handover import CID, SUCC
from tests.test_j3_handover_fields import _DEEP, _SLOT, PointerFieldBase, iso

_DEPTH = 100000
_DEEP_MAP = '{"a": ' * _DEPTH + "1" + "}" * _DEPTH
_ABSENT = object()


def deep_list(n=_DEPTH):
    value = []
    for _ in range(n):
        value = [value]
    return value


def deep_map(n=_DEPTH):
    value = {}
    for _ in range(n):
        value = {"a": value}
    return value


DEEP_LIST = deep_list()
DEEP_MAP = deep_map()
IN_MEMORY = (("a list nested 100,000 deep", DEEP_LIST), ("a mapping nested 100,000 deep", DEEP_MAP))


_LOADS = {}


def parser_loads(text):
    """True where this interpreter's JSON parser loads `text` (3.15 loads 100,000 deep; 3.9 does not)."""
    if text not in _LOADS:
        try:
            json.loads(text)
            _LOADS[text] = True
        except RecursionError:
            _LOADS[text] = False
    return _LOADS[text]


def judged(text):
    return "python %s, the parser %s the file" % (
        sys.version.split()[0], "loads" if parser_loads(text) else "refuses")


# R1's five pointers, by letter (`PointerBase.pointer`).
POINTERS = "abcde"

# R1's values: the cutter's 13 shallow values, `false` and `null`.
SHALLOW = (
    ("a string", '"x"'), ("7", "7"), ("-7", "-7"), ("1.5", "1.5"), ("true", "true"),
    ("false", "false"), ("null", "null"), ("[1]", "[1]"), ('{"a": 1}', '{"a": 1}'),
    ('["a", 7]', '["a", 7]'), ("NaN", "NaN"), ("Infinity", "Infinity"),
    ("-Infinity", "-Infinity"), ("1e999", "1e999"), ("an integer of 400 digits", "1" + "0" * 400),
)

# Every key a harness writer puts in the pointer, or a hook reads from it (`## Open` 5).
KEYS = (
    "agy_pid", "band", "ceiling_tokens", "compacted_count", "context", "conversation_id",
    "created_at", "error", "estimated_tokens", "fallback_command", "handed_over_at",
    "handover_created_at", "handover_error", "handover_kind", "handover_mode", "handover_path",
    "handover_requested_at", "handover_state", "initial_prompt", "initial_prompt_consumed",
    "last_compacted_at_epoch", "last_notified_band", "last_notified_mark", "last_notified_swarm",
    "last_user_turn", "last_worker_respawn_notice", "launch_id", "mark", "model", "notes", "ok",
    "parent_cid", "pre_compaction_tokens", "predecessor_cid", "quota_bucket", "ratio", "reset_5h",
    "running_subagents", "session_mode", "stale_wakeup_steps", "started_at_epoch",
    "successor_attached_at", "successor_cid", "swarm_active", "swarm_wave_closed_at",
    "swarm_wave_denied", "swarm_wave_started_at", "swarm_waves", "swarm_worker",
    "swarm_worker_names", "tags", "updated_at", "updated_at_epoch", "used_5h", "used_7d",
    "user_turns", "workspace",
)

TEXT_KEYS = ("handover_state", "successor_cid", "last_notified_swarm", "parent_cid", "model",
             "session_mode", "fallback_command", "mark")

UNREADABLE = "a successor whose id is not readable"
DONE = ("This conversation's handover completed with no successor; Agentik terminated a stale "
        "scheduled or system wakeup.")


class PointerBase(PointerFieldBase):

    def setUp(self):
        super().setUp()
        self.owner_tpath = os.path.join(self.tmp, "owner.jsonl")
        self.write(self.owner_tpath, "".join(json.dumps(r) + "\n" for r in (
            {"step_index": 4, "type": "PLANNER_RESPONSE", "source": "MODEL", "input_tokens": 10},
            {"step_index": 6, "type": "USER_INPUT", "source": "USER", "created_at": self.stamp,
             "content": "carry on"},
        )))
        self.write(os.path.join(self.repo, "history", "sittings", "2026-12-16-1.md"), "# a charter\n")
        self.latch_path = os.path.join(session_dir(CID), "handover.latch")

    def pointer(self, which):
        """R1's pointers (a) to (e)."""
        doc = dict(self.good)
        if which != "a":
            doc.pop("successor_cid", None)
            doc.pop("handed_over_at", None)
            doc["handover_state"] = "none"
        if which == "b":
            doc.update(handover_state="written_unspawned",
                       fallback_command="agentik harness session --resume conv-made-up-1")
        elif which == "c":
            doc.update(session_mode="interactive", started_at_epoch=round(self.now - 3600, 3))
        elif which == "d":
            doc.update(swarm_active=True, swarm_waves=1, swarm_worker_names=["w1"])
        elif which == "e":
            doc.update(swarm_worker=True)
        return doc

    def text(self, doc, key=None, literal=None):
        doc = dict(doc)
        if key is None:
            return json.dumps(doc)
        if literal is None:
            doc.pop(key, None)
            return json.dumps(doc)
        doc[key] = _SLOT
        return json.dumps(doc).replace(json.dumps(_SLOT), literal)

    def put(self, text):
        """Rewrite the pointer and take back the Stop latch before each call."""
        try:
            os.unlink(self.latch_path)
        except OSError:
            pass
        self.write(self.meter_path, text)

    def payload(self, tpath=None, invocation=None):
        p = {"conversationId": CID, "cwd": self.repo}
        if tpath:
            p["transcriptPath"] = tpath
        if invocation is not None:
            p["invocationNum"] = invocation
        return p

    def events(self):
        """R1's events: the session events in three groups, one per transcript (a system wakeup,
        none, an owner turn), and the rest; each a list of (label, event, payload)."""
        groups = []
        for tlabel, tpath in (("a system wakeup", self.tpath), ("no transcript", None),
                              ("an owner turn", self.owner_tpath)):
            group = [("SessionStart, %s" % tlabel, "SessionStart", self.payload(tpath))]
            for inv in (0, 3):
                group.append(("PreInvocation %d, %s" % (inv, tlabel), "PreInvocation",
                              self.payload(tpath, inv)))
            groups.append(group)
        rest = [("PostInvocation", "PostInvocation", self.payload(self.tpath)),
                ("Stop", "Stop", self.stop_payload(transcriptPath=self.tpath))]
        for tlabel, tool in (("swarm add", {"name": "swarm", "args": {"action": "add", "name": "w1"}}),
                             ("swarm kill", {"name": "swarm", "args": {"action": "kill", "name": "w1"}}),
                             ("view_file", {"name": "view_file", "args": {"AbsolutePath": "/x"}})):
            for ev in ("PreToolUse", "PostToolUse"):
                p = self.payload()
                p["toolCall"] = tool
                rest.append(("%s, %s" % (ev, tlabel), ev, p))
        return groups, rest

    def call(self, text, event, payload):
        self.put(text)
        return handle_hook_event(event, payload, host="agy")

    def message(self, resp):
        return resp["injectSteps"][0]["systemMessage"]["systemMessage"]

    def markdown(self, resp):
        return resp["injectSteps"][0]["systemMessage"]["metadata"]["user_markdown"]

    def inject(self, key, value):
        """Hand the hook's handler a context with `key` set to an in-memory `value` (or absent)."""
        real = hooks.collect_band_snapshot

        def fake(*args, **kwargs):
            snap = real(*args, **kwargs)
            ctx = dict(snap["context"])
            if value is _ABSENT:
                ctx.pop(key, None)
            else:
                ctx[key] = value
            snap["context"] = ctx
            return snap

        return mock.patch.object(hooks, "collect_band_snapshot", fake)


def shallow_cells(which):
    """The shallow cells the matrix runs for pointer `which`, each a (key, value label, session
    event group): a third of the product, turning with the key, the value and the pointer, so
    that three pointers in a row run all of it."""
    pi = POINTERS.index(which)
    return [(key, vlabel, (ki // 3 + vi // 3 + pi // 3) % 3)
            for ki, key in enumerate(KEYS)
            for vi, (vlabel, _literal) in enumerate(SHALLOW)
            if (ki + vi + pi) % 3 == 0]


class MatrixChoiceTest(unittest.TestCase):
    """What the matrix's choice of cells reaches, read from the function the matrix runs."""

    CLASSES = (
        ("a string", ("a string",)), ("a whole number", ("7", "-7")), ("a fraction", ("1.5",)),
        ("a boolean", ("true", "false")), ("null", ("null",)), ("a list", ("[1]", '["a", 7]')),
        ("a map", ('{"a": 1}',)), ("not finite", ("NaN", "Infinity", "-Infinity", "1e999")),
        ("400 digits", ("an integer of 400 digits",)),
    )

    def short(self, chosen):
        """What `chosen`, a map of pointer to cells, fails to reach: a list of sentences."""
        labels = [vlabel for vlabel, _literal in SHALLOW]
        short = []
        for which in POINTERS:
            cells = chosen[which]
            for key in KEYS:
                met = {v for k, v, _g in cells if k == key}
                if len(met) < 5:
                    short.append("%s: key %s meets %d values" % (which, key, len(met)))
            for label in labels:
                met = {k for k, v, _g in cells if v == label}
                if len(met) < len(KEYS) // 3:
                    short.append("%s: value %s meets %d keys" % (which, label, len(met)))
            for name, members in self.CLASSES:
                met = {g for _k, v, g in cells if v in members}
                if met != {0, 1, 2}:
                    short.append("%s: %s meets the groups %s" % (which, name, sorted(met)))
        run = {(k, v) for which in POINTERS for k, v, _g in chosen[which]}
        for what, at, names in (("key", 0, KEYS), ("value", 1, labels)):
            for name in names:
                met = {c[2] for which in POINTERS for c in chosen[which] if c[at] == name}
                if met != {0, 1, 2}:
                    short.append("all pointers: %s %s meets the groups %s" % (what, name, sorted(met)))
        short += ["no pointer: key %s with value %s" % (key, label)
                  for key in KEYS for label in labels if (key, label) not in run]
        return short

    def test_the_cells_reach_every_key_value_class_and_event_group(self):
        self.assertEqual(sorted(m for _name, members in self.CLASSES for m in members),
                         sorted(vlabel for vlabel, _literal in SHALLOW))
        self.assertEqual(self.short({which: shallow_cells(which) for which in POINTERS}), [])

    def test_a_narrower_choice_falls_short(self):
        full = {which: shallow_cells(which) for which in POINTERS}
        product = [(key, vlabel, (ki + vi) % 3) for ki, key in enumerate(KEYS)
                   for vi, (vlabel, _literal) in enumerate(SHALLOW)]
        cuts = [("one cell in five", {which: product[pi::5] for pi, which in enumerate(POINTERS)}),
                ("one group", {which: [(k, v, 0) for k, v, _g in full[which]] for which in POINTERS}),
                ("one group a key", {which: [(k, v, KEYS.index(k) // 3 % 3) for k, v, _g in full[which]]
                                     for which in POINTERS})]
        cuts += [("without the value %s" % label,
                  {which: [c for c in full[which] if c[1] != label] for which in POINTERS})
                 for label, _literal in SHALLOW]
        cuts += [("without the key %s" % key,
                  {which: [c for c in full[which] if c[0] != key] for which in POINTERS})
                 for key in KEYS]
        for name, chosen in cuts:
            with self.subTest(cut=name):
                self.assertNotEqual(self.short(chosen), [])


class PointerMatrixTest(PointerBase):
    """R1: for each pointer (a) to (e) with one key replaced, no hook raises. The deep files run
    where the parser loads them, for R3's keys (R8's time)."""

    def run_matrix(self, which):
        """Each cell of `shallow_cells` runs every event but the session events, which take the
        cell's one transcript group: over the five pointers each key and each value meets all
        three groups. `MatrixChoiceTest` holds what the cells reach."""
        doc = self.pointer(which)
        groups, rest = self.events()
        for key, vlabel, group in shallow_cells(which):
            text = self.text(doc, key, dict(SHALLOW)[vlabel])
            for elabel, event, payload in groups[group] + rest:
                with self.subTest(pointer=which, key=key, value=vlabel, event=elabel):
                    self.assertIsInstance(self.call(text, event, payload), dict)
        # The parsed deep files, for R3's keys: one shape and one session event a key, turning,
        # with every other event (R3's own tests run the session events with both shapes).
        shapes = (("a list nested 100,000 deep", _DEEP), ("a mapping nested 100,000 deep", _DEEP_MAP))
        pi = POINTERS.index(which)
        for ki, key in enumerate(TEXT_KEYS):
            vlabel, literal = shapes[(ki + pi) % 2]
            if not parser_loads(literal):
                continue
            text = self.text(doc, key, literal)
            session = groups[(ki + pi) % 3][ki % 3]
            for elabel, event, payload in [session] + rest:
                with self.subTest(pointer=which, key=key, value=vlabel, event=elabel,
                                  judged=judged(literal)):
                    self.assertIsInstance(self.call(text, event, payload), dict)

    def test_a_handed_over(self):
        self.run_matrix("a")

    def test_b_written_unspawned(self):
        self.run_matrix("b")

    def test_c_respawn_interactive_with_a_charter(self):
        self.run_matrix("c")

    def test_d_swarm_coordinator_past_the_cutoff(self):
        self.run_matrix("d")

    def test_e_swarm_worker_at_respawn(self):
        self.run_matrix("e")


class NumberFieldTest(PointerBase):
    """R2: a number is read as a number only where it is one; any other value reads as absent."""

    def banner(self, resp):
        return self.markdown(resp).split("\n\n")[0]

    def test_banner_reads_a_malformed_number_as_absent(self):
        doc = self.pointer("a")
        for k in ("estimated_tokens", "ceiling_tokens", "ratio"):
            doc.pop(k, None)
        want = self.banner(self.call(self.text(doc), "SessionStart", self.payload()))
        self.assertIn("ctx `0k/350k` (0%", want)
        for key in ("estimated_tokens", "ceiling_tokens", "ratio"):
            for vlabel, literal in (("a string", '"x"'), ("true", "true"), ("NaN", "NaN"),
                                    ("1e999", "1e999")):
                with self.subTest(key=key, value=vlabel):
                    resp = self.call(self.text(doc, key, literal), "SessionStart", self.payload())
                    self.assertEqual(self.banner(resp), want)

    def test_format_band_markdown_reads_a_malformed_number_as_absent(self):
        snap = {"band": {"band": "steady"}, "context": {"mark": "OK"}}
        want = format_band_markdown(snap)
        self.assertIn("ctx `0k/350k` (0%)", want)
        for key in ("estimated_tokens", "ceiling_tokens", "ratio"):
            for vlabel, value in (("a string", "x"), ("true", True), ("null", None)) + IN_MEMORY:
                with self.subTest(key=key, value=vlabel):
                    got = format_band_markdown(dict(snap, context={"mark": "OK", key: value}))
                    self.assertEqual(got, want)
        # A finite ratio too large to scale reads as no percentage, never a raise.
        got = format_band_markdown(dict(snap, context={"mark": "OK", "ratio": 1e308}))
        self.assertIn("ctx `0k/350k` (0%)", got)

    def test_ctx_thresholds_read_a_malformed_number_as_absent(self):
        want = hooks._ctx_thresholds({}, {})
        for key in ("estimated_tokens", "ceiling_tokens"):
            for vlabel, value in (("a string", "x"), ("true", True), ("NaN", float("nan")),
                                  ("an integer of 400 digits", 10 ** 400)) + IN_MEMORY:
                with self.subTest(key=key, value=vlabel):
                    self.assertEqual(hooks._ctx_thresholds({key: value}, {}), want)

    def test_stop_predicates_read_a_malformed_number_as_absent(self):
        base = {"estimated_tokens": 320000, "ceiling_tokens": 350000, "mark": "RESPAWN",
                "running_subagents": 0, "handover_state": "none"}
        payload = self.stop_payload()
        for key in ("running_subagents", "swarm_waves", "estimated_tokens"):
            absent = {k: v for k, v in base.items() if k != key}
            want = evaluate_stop_handover(payload, absent, {})
            for vlabel, value in (("a string", "x"),) + IN_MEMORY:
                with self.subTest(key=key, value=vlabel):
                    got = evaluate_stop_handover(payload, dict(absent, **{key: value}), {})
                    self.assertEqual(got, want)

    def test_swarm_add_reads_a_malformed_wave_count_as_none(self):
        doc = self.pointer("c")
        args = {"action": "add", "name": "w1"}
        call = {"conversationId": CID, "cwd": self.repo, "toolCall": {"name": "swarm", "args": args}}
        self.put(self.text(doc, "swarm_waves", '"x"'))
        self.assertEqual(handle_hook_event("PostToolUse", call, host="agy"), {})
        meter = read_meter(CID)
        self.assertEqual((meter["swarm_waves"], meter["swarm_worker_names"]), (1, ["w1"]))
        for vlabel, value in IN_MEMORY:
            with self.subTest(value=vlabel):
                got = []

                def fake(cid, fn, env=None, create=True):
                    got.append(fn(dict(doc, swarm_waves=value)))
                    return got[-1]

                with mock.patch.object(hooks, "modify_meter", fake):
                    hooks._record_swarm_call(call, args, os.environ)
                self.assertEqual((got[0]["swarm_waves"], got[0]["swarm_worker_names"]), (1, ["w1"]))

    def test_an_owner_turn_reads_a_malformed_turn_count_as_none(self):
        doc = self.pointer("c")
        resp = self.call(self.text(doc, "user_turns", '"x"'), "PreInvocation",
                         self.payload(self.owner_tpath, 0))
        self.assertIsInstance(resp, dict)
        self.assertEqual(read_meter(CID)["user_turns"], 1)
        for vlabel, value in IN_MEMORY:
            with self.subTest(value=vlabel):
                self.put(self.text(doc))
                with self.inject("user_turns", value):
                    handle_hook_event("PreInvocation", self.payload(self.owner_tpath, 0), host="agy")
                self.assertEqual(read_meter(CID)["user_turns"], 1)

    def test_the_charter_target_reads_a_malformed_start_as_none(self):
        want = hooks.resolve_handover_target(self.repo, {})
        for vlabel, value in (("a string", "x"), ("true", True), ("Infinity", float("inf"))) + IN_MEMORY:
            with self.subTest(value=vlabel):
                self.assertEqual(hooks.resolve_handover_target(self.repo, {"started_at_epoch": value}),
                                 want)


class TextFieldTest(PointerBase):
    """R3: text is read as text only where it is a `str`."""

    KEY_POINTER = (("handover_state", "a"), ("last_notified_swarm", "d"), ("parent_cid", "a"),
                   ("model", "a"), ("session_mode", "c"), ("fallback_command", "b"), ("mark", "c"))

    def session_events(self):
        return (("SessionStart", "SessionStart", self.payload(self.tpath)),
                ("PreInvocation 0", "PreInvocation", self.payload(self.tpath, 0)),
                ("PreInvocation 3", "PreInvocation", self.payload(self.tpath, 3)))

    def test_a_deep_file_reads_as_the_key_absent(self):
        for vlabel, literal in (("a deep list", _DEEP), ("a deep mapping", _DEEP_MAP)):
            seen = judged(literal)
            for key, which in self.KEY_POINTER:
                doc = self.pointer(which)
                for elabel, event, payload in self.session_events():
                    with self.subTest(key=key, value=vlabel, event=elabel, judged=seen):
                        want = self.call(self.text(doc, key), event, payload)
                        got = self.call(self.text(doc, key, literal), event, payload)
                        if parser_loads(literal):
                            self.assertEqual(json.dumps(got), json.dumps(want))
                        else:
                            self.assertIsInstance(got, dict)

    def test_a_deep_successor_file_holds_the_pointer(self):
        for vlabel, literal in (("a deep list", _DEEP), ("a deep mapping", _DEEP_MAP)):
            seen = judged(literal)
            text = self.text(self.pointer("a"), "successor_cid", literal)
            for elabel, event, payload in self.session_events():
                with self.subTest(value=vlabel, event=elabel, judged=seen):
                    resp = self.call(text, event, payload)
                    if parser_loads(literal) and elabel == "PreInvocation 0":
                        self.assertEqual(resp.get("terminationBehavior"), "terminate")
                        self.assertIn(UNREADABLE, self.message(resp))
                    else:
                        self.assertIsInstance(resp, dict)

    def test_an_in_memory_deep_field_reads_as_the_key_absent(self):
        for key, which in self.KEY_POINTER:
            if key in ("parent_cid", "model"):
                continue
            text = self.text(self.pointer(which))
            for vlabel, value in IN_MEMORY:
                for elabel, event, payload in self.session_events():
                    with self.subTest(key=key, value=vlabel, event=elabel):
                        self.put(text)
                        with self.inject(key, _ABSENT):
                            want = handle_hook_event(event, payload, host="agy")
                        self.put(text)
                        with self.inject(key, value):
                            got = handle_hook_event(event, payload, host="agy")
                        self.assertEqual(json.dumps(got), json.dumps(want))

    def test_an_in_memory_deep_successor_holds_the_pointer(self):
        text = self.text(self.pointer("a"))
        for vlabel, value in IN_MEMORY:
            with self.subTest(value=vlabel):
                self.put(text)
                with self.inject("successor_cid", value):
                    resp = self.wakeup()
                self.assertEqual(resp.get("terminationBehavior"), "terminate")
                self.assertIn(UNREADABLE, self.message(resp))

    def test_the_pure_readers_take_a_deep_text_as_absent(self):
        for vlabel, value in IN_MEMORY:
            with self.subTest(value=vlabel):
                self.assertEqual(hooks._handover_callout({"handover_state": value}, self.repo), "")
                self.assertEqual(hooks._handover_callout(
                    {"handover_state": "written_unspawned", "fallback_command": value}, self.repo), "")
                self.assertEqual(hooks._session_mode({}, {"session_mode": value}), "interactive")
                swarm = {"estimated_tokens": 320000, "ceiling_tokens": 350000, "swarm_waves": 1}
                want = hooks._swarm_notices(CID, swarm, {}, "PreInvocation")
                got = hooks._swarm_notices(CID, dict(swarm, last_notified_swarm=value,
                                                     handover_state=value), {}, "PreInvocation")
                self.assertEqual(got, want)
                old = iso(self.now - 3600)
                ptr = {"successor_cid": SUCC, "created_at": old}
                self.assertEqual(handover_unattached_minutes(dict(ptr, handover_state=value)),
                                 handover_unattached_minutes(ptr))
                self.assertIsNone(handover_unattached_minutes(dict(ptr, successor_cid=value)))
                snap = {"band": {"band": "steady"}, "context": {"estimated_tokens": 0}}
                self.assertEqual(format_band_markdown(dict(snap, context={"mark": value})),
                                 format_band_markdown(snap))

    def test_a_deep_parent_or_model_in_the_snapshot_reads_as_absent(self):
        self.put(self.text(self.pointer("a")))
        for key in ("parent_cid", "model"):
            for vlabel, value in IN_MEMORY:
                with self.subTest(key=key, value=vlabel):
                    loaded = dict(self.pointer("a"), **{key: value})

                    def fake(conversation_id=None, env=None):
                        return dict(loaded) if conversation_id == CID else None

                    with mock.patch.object(band, "read_meter", fake), \
                            mock.patch.object(hooks, "read_meter", fake):
                        snap = band.collect_band_snapshot(cwd=self.repo, conversation_id=CID)
                        self.assertEqual(snap["band"]["bucket"], "gemini")
                        hooks._resolve_hook_workspace({"conversationId": CID, "cwd": self.repo})

    def test_a_successor_that_is_not_text_holds_the_pointer_and_names_no_id(self):
        # `## Settled`, Open 1: it ends a stale wakeup with a message and a callout that name no id.
        doc = self.pointer("a")
        for vlabel, literal in (("7", "7"), ("[1]", "[1]"), ('{"a": 1}', '{"a": 1}'),
                                ("true", "true"), ("a list nested 200 deep", "[" * 200 + "]" * 200)):
            with self.subTest(value=vlabel):
                resp = self.call(self.text(doc, "successor_cid", literal), "PreInvocation",
                                 self.payload(self.tpath, 0))
                self.assertEqual(resp.get("terminationBehavior"), "terminate")
                self.assertIn(UNREADABLE, self.message(resp))
                self.assertIn(UNREADABLE, self.markdown(resp))
                self.assertNotIn("`%s`" % literal, json.dumps(resp))
                resp = self.call(self.text(doc, "successor_cid", literal), "PreInvocation",
                                 self.payload(self.tpath, 3))
                self.assertIn("already handed over to %s" % UNREADABLE, self.message(resp))


class GuardCallTest(PointerBase):
    """Guard calls the matrix misses, or meets under one pointer alone and so with a third of the
    values: each with every value of `SHALLOW` its guard refuses, whatever cells the matrix runs.
    `_handover_callout`'s guard on `written_unspawned` has no test: the value is compared by
    `==` alone, and nothing a pointer holds but that string equals it."""

    NOT_TEXT = tuple(cell for cell in SHALLOW if cell[0] != "a string")
    NOT_NUMBER = tuple(cell for cell in SHALLOW if cell[0] not in ("7", "-7", "1.5"))

    def test_a_reset_that_is_no_time_reads_as_absent(self):
        for value, want in (("2026-12-31T00:00:00Z", "2026-12-31T00:00:00Z"), ("soon", None), ("", None)):
            with self.subTest(value=value):
                got = band.normalize_auggie_usage({"used": 1, "limit": 2, "resetAt": value})
                self.assertEqual((got["used_ratio"], got["reset_at"]), (0.5, want))

    def test_stop_reads_a_deep_conversation_id_as_absent(self):
        payload = self.stop_payload()
        del payload["conversationId"]
        meter = {"estimated_tokens": 320000, "ceiling_tokens": 350000, "mark": "RESPAWN"}
        for vlabel, value in IN_MEMORY:
            with self.subTest(value=vlabel):
                self.assertEqual(evaluate_stop_handover(payload, dict(meter, conversation_id=value), {}),
                                 (True, "respawn"))

    def test_a_malformed_swarm_notice_mark_is_no_change_to_write(self):
        for label, prev, writes in (("a notice to take back", "cutoff", 1), ("absent", None, 0),
                                    ("7", 7, 0), ("[1]", [1], 0)) + tuple(
                                        (vlabel, value, 0) for vlabel, value in IN_MEMORY):
            with self.subTest(value=label), mock.patch.object(hooks, "patch_meter") as patch:
                self.assertEqual(hooks._swarm_notices(CID, {"last_notified_swarm": prev}, {},
                                                      "PreInvocation"), [])
                self.assertEqual(patch.call_count, writes)

    def test_a_malformed_state_still_gets_the_respawn_notice(self):
        doc = self.pointer("c")
        want = self.message(self.call(self.text(doc, "handover_state"), "SessionStart", self.payload()))
        self.assertIn("reached RESPAWN (320k/350k tokens)", want)
        for vlabel, literal in self.NOT_TEXT:
            with self.subTest(value=vlabel):
                resp = self.call(self.text(doc, "handover_state", literal), "SessionStart", self.payload())
                self.assertEqual(self.message(resp), want)

    def test_each_meter_notice_reads_a_malformed_number_as_absent(self):
        for which, mark, words in (("c", "CHECKPOINT", "Finish the current unit"),
                                   ("c", "RESPAWN", "Do not compact"),
                                   ("e", "RESPAWN", "in this /swarm worker")):
            doc = dict(self.pointer(which), mark=mark, estimated_tokens=290000)
            for key, shown in (("estimated_tokens", "0k/350k"), ("ceiling_tokens", "290k/350k")):
                for vlabel, literal in self.NOT_NUMBER:
                    with self.subTest(notice=words, key=key, value=vlabel):
                        resp = self.call(self.text(doc, key, literal), "SessionStart", self.payload())
                        self.assertIn("reached %s (%s tokens)" % (mark, shown), self.message(resp))
                        self.assertIn(words, self.message(resp))

    def test_the_context_line_reads_every_malformed_number_as_absent(self):
        snap = {"band": {"band": "steady"}, "context": {"mark": "OK"}}
        want = format_band_markdown(snap)
        self.assertIn("ctx `0k/350k` (0%)", want)
        for key in ("estimated_tokens", "ceiling_tokens", "ratio"):
            for vlabel, literal in self.NOT_NUMBER:
                with self.subTest(key=key, value=vlabel):
                    context = {"mark": "OK", key: json.loads(literal)}
                    self.assertEqual(format_band_markdown(dict(snap, context=context)), want)

    def test_an_owner_turn_reads_every_malformed_turn_count_as_none(self):
        doc = self.pointer("c")
        for vlabel, literal in self.NOT_NUMBER:
            with self.subTest(value=vlabel):
                self.call(self.text(doc, "user_turns", literal), "PreInvocation",
                          self.payload(self.owner_tpath, 0))
                self.assertEqual(read_meter(CID)["user_turns"], 1)

    def test_an_unattached_successor_with_no_readable_start_has_no_minutes(self):
        ptr = {"successor_cid": SUCC}
        for key in ("created_at", "handover_created_at"):
            self.assertEqual(handover_unattached_minutes(dict(ptr, **{key: iso(self.now - 3600)}),
                                                         now=self.now), 60)
            for vlabel, literal in SHALLOW:  # "x" is text, and no time
                with self.subTest(key=key, value=vlabel):
                    self.assertIsNone(handover_unattached_minutes(dict(ptr, **{key: json.loads(literal)}),
                                                                  now=self.now))

    def test_a_session_mode_that_is_not_text_is_interactive(self):
        self.assertEqual(hooks._session_mode({}, {"session_mode": "unattended"}), "unattended")
        for vlabel, literal in self.NOT_TEXT:
            with self.subTest(value=vlabel):
                self.assertEqual(hooks._session_mode({}, {"session_mode": json.loads(literal)}),
                                 "interactive")


class NullSuccessorTest(PointerBase):
    """R10: a null successor with an inactive state is no handover; the held cases end the wakeup."""

    INACTIVE = (("absent", None), ("null", "null"), ("none", '"none"'), ("empty", '""'),
                ("requested", '"requested"'), ("written_unspawned", '"written_unspawned"'))

    def test_a_null_successor_with_an_inactive_state_runs(self):
        doc = self.pointer("a")
        doc.pop("handover_state")
        for slabel, literal in self.INACTIVE:
            with self.subTest(state=slabel):
                text = self.text(dict(doc, successor_cid=None), "handover_state", literal)
                resp = self.call(text, "PreInvocation", self.payload(self.tpath, 0))
                self.assertNotIn("terminationBehavior", resp)
                self.assertNotIn("handed over", self.message(resp))

    def test_the_held_cases_end_the_wakeup(self):
        # R12: a completed handover with no successor names none; "not readable" is for a
        # successor that is present and unreadable alone.
        doc = self.pointer("a")
        cases = [("completed, successor null", dict(doc, successor_cid=None), DONE),
                 ("completed, successor absent",
                  {k: v for k, v in doc.items() if k != "successor_cid"}, DONE)]
        for slabel, state in (("completed", "completed"), ("none", "none")):
            for vlabel, value in (("7", 7), ("0", 0), ("true", True), ("false", False), ("[]", []),
                                  ("[1]", [1]), ("{}", {}), ('{"a": 1}', {"a": 1}), ("empty", ""),
                                  ("blank", "   ")):
                cases.append(("%s, successor %s" % (slabel, vlabel),
                              dict(doc, handover_state=state, successor_cid=value), UNREADABLE))
        for label, ptr, words in cases:
            with self.subTest(label):
                resp = self.call(json.dumps(ptr), "PreInvocation", self.payload(self.tpath, 0))
                self.assertEqual(resp.get("terminationBehavior"), "terminate")
                self.assertIn(words, self.message(resp))
                if words == DONE:
                    self.assertNotIn("not readable", json.dumps(resp))


class DonePointerTest(PointerBase):
    """R12: the pointer `respawn --done` writes (`conversations_client.py`'s done path) names no
    successor: an owner turn answers as at the base, and a wakeup ends with words that name none."""

    def done_pointer(self, drop_successor=False):
        doc = dict(self.good)
        doc.update(handover_state="completed", handover_kind="done", handed_over_at=self.handed,
                   successor_cid=None, successor_attached_at=None, fallback_command=None,
                   handover_error=None)
        if drop_successor:
            doc.pop("successor_cid")
        return json.dumps(doc)

    def shapes(self):
        return (("successor null", self.done_pointer()),
                ("successor absent", self.done_pointer(drop_successor=True)))

    def test_an_owner_turn_gets_no_notice(self):
        for label, text in self.shapes():
            with self.subTest(label):
                resp = self.call(text, "PreInvocation", self.payload(self.owner_tpath, 3))
                self.assertNotIn("terminationBehavior", resp)
                said = json.dumps(resp)
                self.assertNotIn("handed over", said)
                self.assertNotIn("not readable", said)
                self.assertNotIn("successor", said)

    def test_a_wakeup_ends_with_words_that_name_no_successor(self):
        for label, text in self.shapes():
            with self.subTest(label):
                resp = self.call(text, "PreInvocation", self.payload(self.tpath, 0))
                self.assertEqual(resp.get("terminationBehavior"), "terminate")
                self.assertIn(DONE, self.message(resp))
                self.assertNotIn("not readable", json.dumps(resp))


class PathGuardTest(PointerBase):
    """R11: a `successor_cid` holding `/`, `\\`, `..` or NUL is never joined to the meters folder."""

    def test_a_path_like_successor_is_unreadable_and_never_read(self):
        sessions = os.path.dirname(session_dir(CID))
        doc = self.pointer("a")
        for label, succ in (("a slash", "victim/x"), ("a backslash", "victim\\x"),
                            ("dot dot", "..victim"), ("a NUL", "victim\x00x"),
                            ("all four", "../victim\\\x00x")):
            with self.subTest(label):
                planted = os.path.join(sessions, succ.replace("\x00", ""), "meter.json")
                self.write(planted, json.dumps({"agy_pid": 4242}))
                # Were the planted file read, its process would read as gone and the wakeup run.
                with mock.patch.object(hooks.os, "kill", side_effect=ProcessLookupError):
                    resp = self.call(json.dumps(dict(doc, successor_cid=succ)), "PreInvocation",
                                     self.payload(self.tpath, 0))
                self.assertEqual(resp.get("terminationBehavior"), "terminate")
                self.assertIn(UNREADABLE, self.message(resp))
                self.assertNotIn("victim", json.dumps(resp))


class StopGateTest(PointerBase):
    """R4: Stop's gates fail closed on any truthy value, with no `str()` on it."""

    def meter(self, **over):
        doc = {"estimated_tokens": 320000, "ceiling_tokens": 350000, "mark": "RESPAWN",
               "running_subagents": 0}
        doc.update(over)
        return doc

    def test_a_truthy_value_of_any_type_latches(self):
        payload = self.stop_payload()
        for label, over, why in (
                ("handover_state [1]", {"handover_state": [1]}, "latched"),
                ("successor_cid 7", {"successor_cid": 7}, "latched"),
                ("parent_cid 7", {"parent_cid": 7}, "child-worker"),
                ("a deep handover_state", {"handover_state": DEEP_LIST}, "latched"),
                ("a deep mapping handover_state", {"handover_state": DEEP_MAP}, "latched"),
                ("a deep successor_cid", {"successor_cid": DEEP_LIST}, "latched"),
                ("a deep parent_cid", {"parent_cid": DEEP_LIST}, "child-worker"),
                ("a deep mapping parent_cid", {"parent_cid": DEEP_MAP}, "child-worker")):
            with self.subTest(label):
                self.assertEqual(evaluate_stop_handover(payload, self.meter(**over), {}), (False, why))

    def test_falsy_or_none_does_not_latch(self):
        payload = self.stop_payload()
        for label, value in (("none", "none"), ("empty", ""), ("null", None), ("false", False)):
            with self.subTest(label):
                self.assertEqual(evaluate_stop_handover(payload, self.meter(handover_state=value), {}),
                                 (True, "respawn"))
                if value != "none":  # a `successor_cid` of `"none"` is a truthy id: it latches
                    self.assertEqual(
                        evaluate_stop_handover(payload, self.meter(successor_cid=value), {}),
                        (True, "respawn"))

    def test_the_latch_compare_and_set_holds_a_deep_state(self):
        doc = self.pointer("c")
        self.put(self.text(doc))
        for vlabel, value in IN_MEMORY:
            with self.subTest(value=vlabel):
                seen = []

                def fake(cid, fn, env=None, create=True):
                    seen.append(fn(dict(doc, handover_state=value)))
                    return seen[-1]

                with mock.patch.object(hooks, "modify_meter", fake):
                    resp = handle_hook_event("Stop", self.stop_payload(), host="agy")
                self.assertEqual(seen, [None])
                self.assertNotEqual(resp.get("decision"), "continue")
                self.assertFalse(os.path.exists(self.latch_path))


class RosterTest(PointerBase):
    """R5: a roster is a list of names; anything else is an empty roster."""

    SHAPES = (("7", "7", 7), ("true", "true", True), ('{"a": 1}', '{"a": 1}', {"a": 1}),
              ('["a", 7]', '["a", 7]', ["a", 7]))

    def test_session_events_return_on_a_malformed_roster(self):
        doc = self.pointer("d")
        cases = [(label, literal) for label, literal, _v in self.SHAPES] + [("a deep list", _DEEP)]
        for label, literal in cases:
            for elabel, event, payload in (("SessionStart", "SessionStart", self.payload(self.tpath)),
                                           ("PreInvocation 3", "PreInvocation",
                                            self.payload(self.tpath, 3))):
                with self.subTest(value=label, event=elabel, judged=judged(literal)):
                    self.assertIsInstance(self.call(self.text(doc, "swarm_worker_names", literal),
                                                    event, payload), dict)
        text = self.text(doc)
        for label, value in [(label, v) for label, _l, v in self.SHAPES] + list(IN_MEMORY):
            with self.subTest(value=label, memory=True):
                self.put(text)
                with self.inject("swarm_worker_names", value):
                    self.assertIsInstance(handle_hook_event(
                        "PreInvocation", self.payload(self.tpath, 3), host="agy"), dict)

    def test_a_swarm_add_keeps_only_the_names(self):
        doc = self.pointer("d")
        args = {"action": "add", "name": "w1"}
        call = {"conversationId": CID, "cwd": self.repo, "toolCall": {"name": "swarm", "args": args}}
        for label, literal, value in self.SHAPES:
            want = ["a", "w1"] if label == '["a", 7]' else ["w1"]
            with self.subTest(value=label):
                self.put(self.text(doc, "swarm_worker_names", literal))
                self.assertEqual(handle_hook_event("PostToolUse", call, host="agy"), {})
                self.assertEqual(read_meter(CID)["swarm_worker_names"], want)
        for label, value in IN_MEMORY:
            with self.subTest(value=label, memory=True):
                got = []

                def fake(cid, fn, env=None, create=True):
                    got.append(fn(dict(doc, swarm_worker_names=value)))
                    return got[-1]

                with mock.patch.object(hooks, "modify_meter", fake):
                    hooks._record_swarm_call(call, args, os.environ)
                self.assertEqual(got[0]["swarm_worker_names"], ["w1"])


class FailedWriteFallbackTest(PointerBase):
    """R6: with the session folder read-only, `update_meter`'s fallback judges the pointer as
    loaded, merged, under the caller's `env`. Green at the base by design; each test kills one of
    review 3's mutants of that line."""

    def test_unavailable_lock_preserves_pointer(self):
        self.write_pointer()
        before = read_meter(CID)
        lock = os.path.join(session_dir(CID), "meter.json.lock")
        with mock.patch("agentik_harness.meter.os.open", side_effect=PermissionError) as denied:
            self.assertIsNone(patch_meter(CID, {"successor_cid": None}))
            self.assertEqual(denied.call_args.args[0], lock)
        self.assertEqual(read_meter(CID), before)

    def test_unusable_transcript_tail_keeps_last_valid_count(self):
        with open(self.tpath, "w", encoding="utf-8") as stream:
            stream.write('{"type":"PLANNER_RESPONSE","input_tokens":127}\n')
            stream.write('{"type":"PLANNER_RESPONSE","input_tokens":{}}\n')
            stream.write('["PLANNER_RESPONSE"]\n')
        self.assertEqual(meter.estimate_transcript_tokens(self.tpath), 127)

    def lock(self, sdir):
        if os.geteuid() == 0:
            self.skipTest("the effective user is root: a 0500 folder is still writable")
        os.chmod(sdir, 0o500)
        self.addCleanup(os.chmod, sdir, 0o700)

    def test_m4_the_loaded_handed_over_at_ends_the_wakeup(self):
        self.good["created_at"] = iso(self.now - 120)
        self.write_pointer("handed_over_at", '"abc"')
        self.lock(session_dir(CID))
        self.assert_ends(self.wakeup(), "handed_over_at unreadable, the write failed")
        os.chmod(session_dir(CID), 0o700)
        self.write_pointer(drop=("handed_over_at",))
        self.lock(session_dir(CID))
        self.assert_runs(self.wakeup(), "handed_over_at missing, the write failed")

    def test_m2_the_fallback_merges_the_loaded_pointer(self):
        start = math.floor(time.time() * 1000) / 1000.0
        self.write_pointer()
        self.lock(session_dir(CID))
        doc, _path = update_meter(CID, transcript_path=self.tpath)
        self.assertEqual(doc["estimated_tokens"], meter.estimate_transcript_tokens(self.tpath))
        self.assertNotEqual(doc["estimated_tokens"], 320000)
        self.assertGreaterEqual(doc["updated_at_epoch"], start)
        self.assertEqual((doc["successor_cid"], doc["handed_over_at"]), (SUCC, self.handed))

    def test_m1_the_fallback_reads_under_the_callers_env(self):
        other = os.path.join(self.tmp, "other-state")
        env = dict(os.environ, XDG_STATE_HOME=other)
        patch_meter(CID, dict(self.good, successor_cid="conv-other-3"), env=env)
        self.lock(session_dir(CID, env))
        doc, _path = update_meter(CID, transcript_path=self.tpath, env=env)
        self.assertEqual(doc["successor_cid"], "conv-other-3")
