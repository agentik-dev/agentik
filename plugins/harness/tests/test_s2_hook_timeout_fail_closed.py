"""Row s2-hook-timeout-fail-closed R3: the harness's agy and Auggie PreToolUse hooks deny a call
at an inner deadline, the timeout rendered for the host less half a second.

Each slow case is the real `agentik-harness hook` command line in a child, under a temporary home,
with one guard made slow; the rendered timeout is shortened in the child by its one constant. The
names are made up and nothing named is run.
"""

import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import types
import unittest
import unittest.mock
from pathlib import Path

from agentik_harness import agy_assets, drivers, hooks

LIB = Path(hooks.__file__).resolve().parents[1]
LAUNCHER = "/opt/example/bin/agentik-harness"
CHILD = """import sys, time
from agentik_harness import cli, drivers, hooks
timeout, slow, sleep = float(sys.argv[1]), sys.argv[2], float(sys.argv[3])
if timeout:
    drivers.PRE_TOOL_TIMEOUT_SEC = timeout
def slowly(*a, **k):
    print("partial")
    open("ready", "w").close()
    time.sleep(sleep)
if slow == "guard":
    hooks._check_command_guards = slowly
elif slow == "handler":
    hooks.handle_hook_event = lambda *a, **k: slowly() or {"late": True}
raise SystemExit(cli.main(sys.argv[4:]))
"""
LONG = "12"
AGY = ["hook", "PreToolUse"]                           # as `agy_assets` renders it, no host named
AGY_NAMED = ["hook", "--host", "agy", "PreToolUse"]
AUGGIE = ["hook", "--host", "auggie", "PreToolUse"]    # as `drivers` renders it


def agy_call(tool="run_command"):
    return {"conversationId": "c-made-up", "toolCall": {"name": tool, "args": {"CommandLine": "true"}}}


def auggie_call(tool="launch-process"):
    return {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {"command": "true"}}


class Deadline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.realpath(tmp.name)

    def start(self, argv, timeout=1.5, slow="", sleep=LONG, **extra):
        env = {"HOME": self.home, "XDG_STATE_HOME": os.path.join(self.home, "state"),
               "PATH": "/usr/bin:/bin", "PYTHONPATH": str(LIB), "PYTHONDONTWRITEBYTECODE": "1"}
        env.update(extra)
        p = subprocess.Popen([sys.executable, "-c", CHILD, str(timeout), slow, sleep] + argv,
                             cwd=self.home, env=env, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        for stream in (p.stdin, p.stdout, p.stderr):
            self.addCleanup(stream.close)
        return p

    def call(self, argv, payload, **kw):
        p = self.start(argv, **kw)
        out, err = p.communicate(json.dumps(payload), timeout=60)
        return p.returncode, out, err

    def unread(self, argv, **kw):
        """The hook's answer while its stdin stays open and empty."""
        p = self.start(argv, **kw)
        code = p.wait(timeout=20)
        return code, p.stdout.read(), p.stderr.read()

    def agy_denied(self, got, tool):
        """agy's deny form. Exit 0: a non-zero hook exit fails open in Antigravity (README)."""
        code, out, err = got
        self.assertEqual((code, len(out.splitlines())), (0, 1), got)
        doc = json.loads(out)
        self.assertEqual((sorted(doc), doc["decision"]), (["decision", "reason"], "deny"))
        self.reason(doc["reason"], err, tool)

    def auggie_denied(self, got, tool):
        code, out, err = got
        self.assertEqual((code, len(out.splitlines())), (2, 1), got)
        doc = json.loads(out)
        why = doc["stopReason"]
        self.assertEqual(doc, {"continue": False, "stopReason": why, "hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": why}})
        self.reason(why, err, tool)

    def reason(self, why, err, tool):
        self.assertEqual(err, why + "\n")
        self.assertIn("agentik-harness: %s denied:" % tool, why)
        self.assertIn("(1 s,", why)

    def test_r3_agy_a_slow_guard_is_denied(self):
        for argv in (AGY, AGY_NAMED):
            with self.subTest(argv=argv):
                self.agy_denied(self.call(argv, agy_call(), slow="guard"), "run_command")

    def test_r3_auggie_a_slow_guard_is_denied(self):
        self.auggie_denied(self.call(AUGGIE, auggie_call(), slow="guard"), "launch-process")

    def test_r7_any_tool_is_denied(self):
        self.agy_denied(self.call(AGY, agy_call("read_file"), slow="handler"), "read_file")
        self.auggie_denied(self.call(AUGGIE, auggie_call("view"), slow="handler"), "view")

    def test_r7_a_payload_never_read_is_denied(self):
        self.agy_denied(self.unread(AGY), "unknown tool")
        self.auggie_denied(self.unread(AUGGIE), "unknown tool")

    def test_r3_the_host_is_inferred_as_the_handler_infers_it(self):
        self.auggie_denied(self.call(AGY, auggie_call(), slow="guard"), "launch-process")
        self.auggie_denied(self.unread(AGY, AGENTIK_DRIVER="auggie"), "unknown tool")

    def test_r9_a_deny_that_cannot_be_written_keeps_its_exit(self):
        for argv, code in ((AUGGIE, 2), (AGY, 0)):
            with self.subTest(argv=argv):
                p = self.start(argv)
                p.stdout.close()
                p.stderr.close()
                self.assertEqual(p.wait(timeout=20), code)

    def test_r2_the_one_constant_moves_the_deadline(self):
        """A guard of 2 s: denied at a 1.5 s timeout, let through at 30 s."""
        self.assertEqual(self.call(AUGGIE, auggie_call(), slow="handler", sleep="2")[0], 2)
        code, out, err = self.call(AUGGIE, auggie_call(), slow="handler", sleep="2", timeout=30)
        self.assertEqual((code, out, err), (0, 'partial\n{"late": true}\n', ""))

    def test_r2_the_rendered_timeouts_are_the_constant(self):
        def rendered():
            files = agy_assets.render_agy_plugin_files({}, LAUNCHER)
            agy = json.loads(files["hooks.json"])["agentik-harness"]["PreToolUse"]
            auggie = drivers.compile_auggie_settings(None, LAUNCHER)["hooks"]["PreToolUse"]
            return agy[0]["hooks"][0]["timeout"], auggie[0]["hooks"][0]["timeout"]
        self.assertEqual(rendered(), (8, 8000))
        with unittest.mock.patch.object(drivers, "PRE_TOOL_TIMEOUT_SEC", 11):
            self.assertEqual(rendered(), (11, 11000))

    def test_r4_no_variable_moves_it(self):
        for extra in ({"AGENTIK_HOOK_TIMEOUT": "600", "AGENTIK_HARNESS_HOOK_TIMEOUT": "600"},
                      {"AGENTIK_ALLOW_GATED_EDIT": "1", "AGENTIK_HOOK_FAIL_OPEN": "1"}):
            with self.subTest(extra=extra):
                self.auggie_denied(self.call(AUGGIE, auggie_call(), slow="guard", **extra),
                                   "launch-process")

    def test_r5_a_call_in_time_and_another_event_are_as_before(self):
        self.assertEqual(self.call(AGY, agy_call()), (0, '{"decision": "allow"}\n', ""))
        self.assertEqual(self.call(AUGGIE, auggie_call()), (0, '{"continue": true}\n', ""))
        for argv in (["hook", "Stop"], ["hook", "--host", "auggie", "Stop"]):
            with self.subTest(argv=argv):
                self.assertEqual(self.call(argv, {}, timeout=0.6, slow="handler", sleep="1"),
                                 (0, 'partial\n{"late": true}\n', ""))

    def test_r10_term_ends_the_hook_as_before(self):
        p = self.start(AUGGIE, timeout=60, slow="handler")
        p.stdin.write(json.dumps(auggie_call()))
        p.stdin.close()
        ready, end = Path(self.home, "ready"), time.monotonic() + 30
        while not ready.exists():
            self.assertTrue(p.poll() is None and time.monotonic() < end)
            time.sleep(0.01)
        p.send_signal(signal.SIGTERM)
        self.assertEqual(p.wait(timeout=60), -signal.SIGTERM)

    def test_r5_the_handler_and_timer_are_put_back(self):
        before = signal.getsignal(signal.SIGALRM)
        with unittest.mock.patch.object(sys, "stdin", io.StringIO("{}")):
            out = io.StringIO()
            args = types.SimpleNamespace(event="PreToolUse", host="auggie",
                                                       _env={"HOME": self.home})
            self.assertEqual(hooks.cmd_hook(args, out, out), 0)
        self.assertEqual(out.getvalue(), '{"continue": true}\n')
        self.assertIs(signal.getsignal(signal.SIGALRM), before)
        self.assertEqual(signal.getitimer(signal.ITIMER_REAL), (0.0, 0.0))


if __name__ == "__main__":
    unittest.main()
