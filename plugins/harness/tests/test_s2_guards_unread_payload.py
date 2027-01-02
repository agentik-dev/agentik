"""Row s2-spawn-payload-fail-closed R2: a PreToolUse payload that is no JSON object is denied.

No guard can judge a call it cannot read, so the hook answers each host in its own form, by
`pretool.denial`; an event that only reports answers as before. Every case runs under a temporary
home and state folder.
"""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests._timing import scaled

LIB = Path(__file__).resolve().parents[1] / "plugin" / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from agentik_harness import hooks  # noqa: E402

CUT = ('{"session_id": "made-up", "tool_name": "Bash", '
       '"tool_input": {"command": "git add -A"}')             # the reader's: its last brace is gone
UNREAD = {"not json{{": "is not JSON", CUT: "is not JSON", "": "is empty", " \n": "is empty",
          '{"a":' * 100000: "is nested too deep", "[]": "is no JSON object",
          "null": "is no JSON object", '"x"': "is no JSON object"}
LINE = ("agentik-harness: unknown tool denied: the PreToolUse hook's payload {why}, so its guards "
        "cannot judge the call, which fails closed. Retry once; if it repeats, report this line.")


class UnreadPayload(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = os.path.realpath(tmp.name)
        self.env = {"HOME": home, "XDG_STATE_HOME": os.path.join(home, "state"),
                    "XDG_CONFIG_HOME": os.path.join(home, "config"), "PATH": "/usr/bin:/bin"}
        patch = mock.patch.dict(os.environ, self.env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def answer(self, event, host, raw):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(raw)):
            code = hooks._run_hook(event, self.env, host, out, err)
        return code, out.getvalue(), err.getvalue()

    def denied(self, got, host, line):
        code, out, err = got
        said = json.loads(out)
        self.assertEqual(err, line + "\n")
        if host == "auggie":
            self.assertEqual((code, said["continue"], said["stopReason"]), (2, False, line))
            self.assertEqual(said["hookSpecificOutput"], {
                "hookEventName": "PreToolUse", "permissionDecision": "deny",
                "permissionDecisionReason": line})
        else:
            self.assertEqual((code, said), (0, {"decision": "deny", "reason": line}))

    def test_each_host_denies_in_its_own_form(self):
        for raw, why in UNREAD.items():
            for host in ("agy", "auggie", "auto"):
                with self.subTest(raw=raw[:20], host=host):
                    self.denied(self.answer("PreToolUse", host, raw), host, LINE.format(why=why))

    def test_an_empty_object_is_read_and_passes(self):
        self.assertEqual(json.loads(self.answer("PreToolUse", "agy", "{}")[1]),
                         {"decision": "allow"})
        self.assertEqual(json.loads(self.answer("PreToolUse", "auggie", "{}")[1]),
                         {"continue": True})

    def test_another_event_answers_as_an_empty_object(self):
        for event, host in (("PostToolUse", "agy"), ("Stop", "agy"), ("PostToolUse", "auggie"),
                            ("Stop", "auggie")):
            want = self.answer(event, host, "{}")
            self.assertEqual(want[0], 0)
            for raw in UNREAD:
                with self.subTest(event=event, host=host, raw=raw[:20]):
                    self.assertEqual(self.answer(event, host, raw), want)

    def test_the_shipped_hook_denies_the_readers_payload(self):
        launcher = LIB.parent / "bin" / "agentik-harness"
        for host in ("agy", "auggie"):
            with self.subTest(host=host):
                r = subprocess.run([str(launcher), "hook", "--host", host, "PreToolUse"], input=CUT,
                                   env=dict(self.env, AGENTIK_PYTHON=sys.executable,
                                            PYTHONDONTWRITEBYTECODE="1"),
                                   cwd=self.env["HOME"], text=True, capture_output=True,
                                   timeout=scaled(60))
                self.denied((r.returncode, r.stdout, r.stderr), host, LINE.format(why="is not JSON"))


if __name__ == "__main__":
    unittest.main()
