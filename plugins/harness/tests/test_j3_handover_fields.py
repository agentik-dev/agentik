"""`s3-content-external-postures-2-b`: the handover hook on a malformed pointer file.

The pointer is the handed-over conversation's own `sessions/<cid>/meter.json`. A field the hook
cannot read never raises: an unreadable `handed_over_at` (or, where it is absent, `created_at`)
reads as "the handover holds for this wakeup", so a system wakeup at invocation 0 with a live
successor ends, as with a well-formed pointer (R1); a missing or null `handed_over_at` reads
`created_at`, while `0`, `""` and `false` are present values (R7). A pointer whose top value is
not a mapping reads as no pointer (R2), and so does a file the JSON parser refuses whole, as one
nested too deep to decode (R6). Where the parser loads such a file and the write-back fails,
the hook judges the wakeup by the pointer as loaded (R8).
"""

import json
import os
import sys
import time

from agentik_harness.band import modify_meter, parse_iso_epoch, read_meter, session_dir
from agentik_harness.hooks import handle_hook_event
from tests.test_hooks_handover import CID, SUCC, HookHandoverBase

# The value a field takes is written into the file's text as is, so a test can hold JSON
# tokens `json.dumps` does not write (`1e999`, an integer of 400 digits).
_SLOT = "__the_field_under_test__"

# A list nested deeper than the parser can decode: `json.load` raises `RecursionError` (R6).
_DEEP = "[" * 100000 + "]" * 100000


def iso(epoch):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


class PointerFieldBase(HookHandoverBase):

    def setUp(self):
        super().setUp()
        self.now = time.time()
        self.handed = round(self.now - 600, 3)  # the handover, ten minutes ago
        self.stamp = iso(self.now - 300)  # the wakeup's record, five minutes ago
        self.seed(handover_state="completed", successor_cid=SUCC, handed_over_at=self.handed,
                  created_at=iso(self.now - 600))
        self.meter_path = os.path.join(session_dir(CID), "meter.json")
        with open(self.meter_path, encoding="utf-8") as fh:
            self.good = json.load(fh)
        # The successor's own meter records a client process that exists: this test's.
        self.seed(cid=SUCC, tokens=1000, agy_pid=os.getpid())
        self.tpath = os.path.join(self.tmp, "transcript.jsonl")
        self.write(self.tpath, "".join(json.dumps(r) + "\n" for r in (
            {"step_index": 4, "type": "PLANNER_RESPONSE", "source": "MODEL", "input_tokens": 10},
            {"step_index": 5, "type": "SYSTEM_MESSAGE", "source": "SYSTEM",
             "created_at": self.stamp, "content": "[scheduled] resume the next step"},
        )))

    def write_pointer(self, field=None, literal=None, drop=()):
        """The well-formed pointer, with `field` set to the JSON text `literal`."""
        doc = {k: v for k, v in self.good.items() if k not in drop}
        if field is None:
            text = json.dumps(doc)
        else:
            doc[field] = _SLOT
            text = json.dumps(doc).replace(json.dumps(_SLOT), literal)
        self.write(self.meter_path, text)

    def wakeup(self):
        return handle_hook_event("PreInvocation", {
            "conversationId": CID, "cwd": self.repo, "transcriptPath": self.tpath,
            "invocationNum": 0,
        }, host="agy")

    def assert_ends(self, resp, label):
        self.assertEqual(resp.get("terminationBehavior"), "terminate", label)
        self.assertIn("handed over to `%s`; Agentik terminated a stale" % SUCC,
                      resp["injectSteps"][0]["systemMessage"]["systemMessage"], label)

    def assert_runs(self, resp, label):
        self.assertNotIn("terminationBehavior", resp, label)
        self.assertIn("already handed over to `%s`" % SUCC,
                      resp["injectSteps"][0]["systemMessage"]["systemMessage"], label)


class HandedOverAtTest(PointerFieldBase):
    """R1: a `handed_over_at` the hook cannot read ends the wakeup, as a live pointer does."""

    def test_well_formed_pointer_ends_the_wakeup(self):
        self.write_pointer()
        self.assert_ends(self.wakeup(), "well formed")

    def test_unreadable_handed_over_at_ends_the_wakeup(self):
        shapes = (
            ("a string", '"abc"'),
            ("a list", "[1]"),
            ("true", "true"),
            ("NaN", "NaN"),
            ("Infinity", "Infinity"),
            ("-Infinity", "-Infinity"),
            ("1e999", "1e999"),
            ("an integer of 400 digits", "1" + "0" * 400),
            ("the year 2100", "4102444800.0"),
            ("an hour ahead", repr(round(self.now + 3600, 3))),
            ("a mapping", '{"at": 1}'),
        )
        for label, literal in shapes:
            with self.subTest(label):
                self.write_pointer("handed_over_at", literal)
                self.assert_ends(self.wakeup(), label)

    def test_absent_handed_over_at_reads_created_at_by_the_same_rule(self):
        for label, literal in (
            ("ten minutes ago", json.dumps(iso(self.now - 600))),
            ("an hour ahead", json.dumps(iso(self.now + 3600))),
            ("not a time", '"garbage"'),
            ("a number", "7"),
        ):
            with self.subTest(label):
                self.write_pointer("created_at", literal, drop=("handed_over_at",))
                self.assert_ends(self.wakeup(), label)

    def test_absent_means_missing_or_null_and_falsy_values_are_present(self):
        # R7: with `created_at` after the wakeup's record, a missing or null `handed_over_at`
        # reads `created_at` and the wakeup runs; `0`, `""` and `false` are present values,
        # so the handover holds and the wakeup ends.
        self.good["created_at"] = iso(self.now - 120)
        self.write_pointer(drop=("handed_over_at",))
        self.assert_runs(self.wakeup(), "handed_over_at missing")
        self.write_pointer("handed_over_at", "null")
        self.assert_runs(self.wakeup(), "handed_over_at null")
        for label, literal in (("0", "0"), ("an empty string", '""'), ("false", "false")):
            with self.subTest(label):
                self.write_pointer("handed_over_at", literal)
                self.assert_ends(self.wakeup(), label)

    def test_record_before_a_readable_handover_still_runs(self):
        # Unchanged: a wakeup stamped before the handover is not stale.
        self.write_pointer("handed_over_at", repr(round(self.now - 120, 3)))
        self.assert_runs(self.wakeup(), "handed_over_at after the record")
        self.write_pointer("created_at", json.dumps(iso(self.now - 120)), drop=("handed_over_at",))
        self.assert_runs(self.wakeup(), "created_at after the record")


class StaleWakeupStepsTest(PointerFieldBase):
    """R1: a `stale_wakeup_steps` that is not a list never raises, and the wakeup ends once."""

    def test_malformed_list_ends_the_wakeup_once(self):
        for label, literal in (("a string", '"abc"'), ("a number", "7"), ("a mapping", '{"a": 1}'),
                               ("true", "true")):
            with self.subTest(label):
                self.write_pointer("stale_wakeup_steps", literal)
                self.assert_ends(self.wakeup(), label)
                self.assertEqual(read_meter(CID)["stale_wakeup_steps"],
                                 [[5, parse_iso_epoch(self.stamp)]], label)
                self.assert_runs(self.wakeup(), label + ", delivered again")

    def test_elements_of_another_shape_are_skipped(self):
        # A scalar stays a step with no stamp; a two-item list is a step; anything else is skipped.
        literal = json.dumps([7, ["x", None], {"a": 1}, [1, 2, 3], [[1], 2]])
        self.write_pointer("stale_wakeup_steps", literal)
        self.assert_ends(self.wakeup(), "mixed elements")
        steps = read_meter(CID)["stale_wakeup_steps"]
        self.assertEqual(steps[:-1], [[7, None], ["x", None], [[1], 2]])
        self.assertEqual(steps[-1], [5, parse_iso_epoch(self.stamp)])
        self.assert_runs(self.wakeup(), "mixed elements, delivered again")


class PointerTopValueTest(PointerFieldBase):
    """R2: a `meter.json` whose top value is not a mapping reads as no pointer, and no hook raises."""

    SHAPES = (("a string", '"x"'), ("a list", "[]"), ("a number", "7"), ("null", "null"),
              ("true", "true"), ("a list of one", "[1]"))

    def test_read_meter_answers_none(self):
        for label, text in self.SHAPES:
            with self.subTest(label):
                self.write(self.meter_path, text)
                self.assertIsNone(read_meter(CID), label)
        self.write_pointer()
        self.assertEqual(read_meter(CID)["successor_cid"], SUCC)

    def test_no_hook_raises(self):
        for label, text in self.SHAPES:
            for event in ("PreInvocation", "SessionStart", "PostInvocation", "Stop"):
                with self.subTest(label=label, event=event):
                    self.write(self.meter_path, text)
                    payload = {"conversationId": CID, "cwd": self.repo, "transcriptPath": self.tpath,
                               "invocationNum": 0}
                    if event == "Stop":
                        payload = self.stop_payload()
                    resp = handle_hook_event(event, payload, host="agy")
                    self.assertIsInstance(resp, dict)
                    self.assertNotEqual(resp.get("terminationBehavior"), "terminate")


class DeepNestingTest(PointerFieldBase):
    """R6: a pointer file the JSON parser refuses whole (here, lists nested 100,000 deep, which
    3.9's parser refuses) reads as no pointer, and no hook raises. A newer parser may load the
    file; its indented write then fails and is read as a failed write, never a raise."""

    EVENTS = ("PreInvocation", "SessionStart", "PostInvocation", "Stop")

    def deep_files(self):
        return (("handed_over_at", lambda: self.write_pointer("handed_over_at", _DEEP)),
                ("stale_wakeup_steps", lambda: self.write_pointer("stale_wakeup_steps", _DEEP)),
                ("the top value", lambda: self.write(self.meter_path, _DEEP)))

    def parser_refuses(self):
        try:
            with open(self.meter_path, encoding="utf-8") as fh:
                json.load(fh)
        except RecursionError:
            return True
        return False

    def test_read_meter_answers_none_where_the_parser_refuses(self):
        for label, write in self.deep_files():
            with self.subTest(label):
                write()
                doc = read_meter(CID)
                if self.parser_refuses() or label == "the top value":
                    self.assertIsNone(doc, label)
                else:
                    self.assertEqual(doc["successor_cid"], SUCC, label)

    def test_modify_meter_never_raises(self):
        for label, write in self.deep_files():
            with self.subTest(label):
                write()
                refuses = self.parser_refuses()
                seen = []
                doc = modify_meter(CID, lambda prev: seen.append(prev) or dict(prev, mark="OK"))
                if refuses or label == "the top value":
                    # Read as an unreadable file: the transform sees nothing, the write succeeds.
                    self.assertEqual(seen, [{}], label)
                    self.assertEqual(doc, {"mark": "OK"}, label)
                else:
                    # Loaded, but too deep to write: a failed write, the file and no temp left.
                    self.assertIsNone(doc, label)
                    self.assertTrue(self.parser_refuses() is False, label)
                    self.assertEqual([n for n in os.listdir(session_dir(CID)) if ".tmp." in n], [],
                                     label)

    def test_no_hook_raises(self):
        for label, write in self.deep_files():
            for event in self.EVENTS:
                with self.subTest(label=label, event=event):
                    write()
                    payload = {"conversationId": CID, "cwd": self.repo, "transcriptPath": self.tpath,
                               "invocationNum": 0}
                    if event == "Stop":
                        payload = self.stop_payload()
                    self.assertIsInstance(handle_hook_event(event, payload, host="agy"), dict)

    def test_a_pointer_the_parser_loads_and_the_writer_cannot_write_ends_the_wakeup(self):
        """R8: where the parser loads the pointer and the write-back fails, the hook judges the
        wakeup by the pointer as loaded: an unreadable field ends it (R1), and the file's bytes
        stay as they were with no temp file left. Where the parser refuses the file (3.9), R6's
        reading holds: no pointer, so the wakeup runs with no handover notice."""
        for field in ("handed_over_at", "stale_wakeup_steps", "notes"):
            self.write_pointer(field, _DEEP)
            refuses = self.parser_refuses()
            judged = "python %s, the parser %s the file" % (
                sys.version.split()[0], "refuses" if refuses else "loads")
            with self.subTest(field=field, judged=judged):
                with open(self.meter_path, "rb") as fh:
                    before = fh.read()
                resp = self.wakeup()
                if refuses:
                    self.assertNotIn("terminationBehavior", resp, judged)
                    self.assertNotIn("handed over to", json.dumps(resp), judged)
                    continue
                self.assert_ends(resp, "%s: %s" % (field, judged))
                with open(self.meter_path, "rb") as fh:
                    after = fh.read()
                if field == "stale_wakeup_steps":
                    # The hook's record of the ended wakeup replaces the deep value, so that
                    # write succeeds: the pointer stays and the key is kept (R1's "ends once").
                    doc = json.loads(after)
                    self.assertEqual(doc["successor_cid"], SUCC, judged)
                    self.assertEqual(doc["stale_wakeup_steps"],
                                     [[5, parse_iso_epoch(self.stamp)]], judged)
                else:
                    self.assertEqual(after, before, judged)
                self.assertEqual([n for n in os.listdir(session_dir(CID)) if ".tmp." in n], [],
                                 judged)
