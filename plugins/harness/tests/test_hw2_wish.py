"""Row hw2-harness-wish: the wish list's small rows n12, n15 and n16.

Each test runs under the temporary HOME of `HarnessBase`; nothing reads or writes the live home,
and no test reaches a conversation service: the one call is replaced or refused before a socket.
"""

import io
import json
import os
from unittest import mock

from agentik_harness import cli as harness_cli
from agentik_harness import conversations_client as cc
from tests.test_harness import HarnessBase


class SpawnShapeTest(HarnessBase):
    """n15: `spawn` on a `200` whose body is not of the expected shape exits 2 with a reason."""

    BODIES = [
        ([1, 2], "a JSON list"),
        ("text", "a JSON str"),
        (7, "a JSON int"),
        ({"conversation": "c-1"}, "conversation is a JSON str"),
        ({"conversation": [1]}, "conversation is a JSON list"),
    ]

    def run_spawn(self, answer, *extra):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cc, "call_conversation_service", lambda *a, **k: (answer, None)):
            rc = harness_cli.main(["spawn"] + list(extra) + ["hello"], out=out, err=err,
                                  env=dict(os.environ))
        return rc, out.getvalue(), err.getvalue()

    def test_non_object_answer_is_a_reason(self):
        for body, why in self.BODIES:
            for extra in ([], ["--json"]):
                with self.subTest(body=body, extra=extra):
                    rc, out, err = self.run_spawn(body, *extra)
                    self.assertEqual(rc, 2, (out, err))
                    self.assertIn("spawn: CreateConversation returned an unexpected answer (%s)" % why,
                                  err)
                    self.assertNotIn("Traceback", err)
                    self.assertEqual(out, "")

    def test_annotations_not_an_object_still_prints_the_attach_line(self):
        rc, out, err = self.run_spawn({"conversation": {"id": "c-1", "annotations": "x"}})
        self.assertEqual(rc, 0, err)
        self.assertIn("spawn: started conversation c-1 ()", out)
        self.assertIn("attach: agy -r c-1", out)

    def test_metadata_not_an_object_is_no_project(self):
        calls = []

        def service(method, payload, env=None, timeout=10):
            calls.append((method, payload))
            if method == "GetConversation":
                return {"metadata": "x"}, None
            return {"conversation": {"id": "c-2"}}, None

        os.environ["ANTIGRAVITY_CONVERSATION_ID"] = "pred-1"
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cc, "call_conversation_service", service):
            rc = harness_cli.main(["spawn", "hello"], out=out, err=err, env=dict(os.environ))
        self.assertEqual(rc, 0, err.getvalue())
        self.assertNotIn("projectId", calls[-1][1])
        self.assertIn("attach: agy -r c-2", out.getvalue())

    def test_good_answer_unchanged(self):
        rc, out, _ = self.run_spawn({"conversation": {"id": "c-3", "annotations": {"title": "T"}}})
        self.assertEqual(rc, 0)
        self.assertEqual(out, "spawn: started conversation c-3 (T)\nattach: agy -r c-3\n"
                              "link: conversation://c-3\n")
        rc, out, _ = self.run_spawn({"conversation": {"id": "c-3"}}, "--json")
        self.assertEqual((rc, json.loads(out)), (0, {"conversation": {"id": "c-3"}}))


class MalformedAddressTest(HarnessBase):
    """n16: a malformed `ANTIGRAVITY_LS_ADDRESS` is `(None, reason)`, never a traceback."""

    def test_bad_ipv6_address(self):
        env = {"ANTIGRAVITY_LS_ADDRESS": "[::1", "ANTIGRAVITY_CSRF_TOKEN": "t"}
        res, why = cc.call_conversation_service("CreateConversation", {}, env=env)
        self.assertIsNone(res)
        self.assertIn("Invalid IPv6 URL", why)

    def test_spawn_with_bad_address_exits_2(self):
        os.environ.update({"ANTIGRAVITY_LS_ADDRESS": "[::1", "ANTIGRAVITY_CSRF_TOKEN": "t"})
        out, err = io.StringIO(), io.StringIO()
        rc = harness_cli.main(["spawn", "hello"], out=out, err=err, env=dict(os.environ))
        self.assertEqual(rc, 2, err.getvalue())
        self.assertIn("spawn: Invalid IPv6 URL", err.getvalue())


class HelpFormRefusalTest(HarnessBase):
    """n12: a harness flag before `help <alias>` is refused with the user's `help` form."""

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        env = {"HOME": self.home, "NO_COLOR": "1", "PATH": "/usr/bin:/bin"}
        rc = harness_cli.main(list(argv), out=out, err=err, env=env)
        return rc, out.getvalue(), err.getvalue()

    def test_json_before_help(self):
        rc, out, _ = self.run_main("--json", "help", "tasks")
        self.assertEqual(rc, 2)
        doc = json.loads(out)
        self.assertEqual(doc["error"]["remedy"], "agentik harness help tasks")
        self.assertIn("--json is not read before help tasks", doc["error"]["message"])

    def test_plain_before_help(self):
        rc, out, err = self.run_main("--plain", "help", "message")
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("agentik harness help message", err)
        self.assertNotIn("message --plain --help", err)

    def test_verb_form_unchanged(self):
        rc, out, _ = self.run_main("--json", "tasks", "x")
        self.assertEqual(json.loads(out)["error"]["remedy"], "agentik harness tasks --json x")
