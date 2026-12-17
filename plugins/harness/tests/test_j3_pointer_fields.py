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
from unittest import mock

from agentik_harness import band, hooks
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


class PointerMatrixTest(PointerBase):
    """R1: for each pointer (a) to (e) with one key replaced, no hook raises. The deep files run
    where the parser loads them, for R3's keys (R8's time)."""

    def run_matrix(self, which):
        """Each key and value runs every event but the session events, which take one transcript
        group per (key, value), turning with both: each key and each value meets all three groups,
        and the file stays under R8's 100 s (the full product takes over 90 s a pointer)."""
        doc = self.pointer(which)
        groups, rest = self.events()
        for ki, key in enumerate(KEYS):
            for vi, (vlabel, literal) in enumerate(SHALLOW):
                text = self.text(doc, key, literal)
                for elabel, event, payload in groups[(ki + vi) % 3] + rest:
                    with self.subTest(pointer=which, key=key, value=vlabel, event=elabel):
                        self.assertIsInstance(self.call(text, event, payload), dict)
        # The parsed deep files, for R3's keys: one shape and one session event a key, turning,
        # with every other event (R3's own tests run the session events with both shapes).
        shapes = (("a list nested 100,000 deep", _DEEP), ("a mapping nested 100,000 deep", _DEEP_MAP))
        pi = "abcde".index(which)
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
