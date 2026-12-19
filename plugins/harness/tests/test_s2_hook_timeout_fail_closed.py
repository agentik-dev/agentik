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

from agentik_harness import agy_assets, drivers, hooks, pretool

LIB = Path(hooks.__file__).resolve().parents[1]
LAUNCHER = "/opt/example/bin/agentik-harness"
CHILD = """import os, subprocess, sys, time
from agentik_harness import cli, drivers, hooks
timeout, slow, sleep = float(sys.argv[1]), sys.argv[2], float(sys.argv[3])
if timeout:
    drivers.PRE_TOOL_TIMEOUT_SEC = timeout
def note(*pids):
    open("pids.new", "w").write(" ".join(map(str, pids)))
    os.rename("pids.new", "pids")
def busy(*a, **k):
    other = subprocess.Popen(["/bin/sleep", "40"], stdin=subprocess.DEVNULL)
    note(os.getpid(), other.pid)
    sum(range(10 ** 11))                # one call that no signal handler interrupts
def said(*a, **k):
    print("y" * 60000)                  # more than a stream's buffer holds
    time.sleep(sleep)
def half(*a, **k):
    real = os.write
    def write(fd, data):
        if len(data) <= 4096:
            return real(fd, data)
        real(fd, bytes(data[:4096]))
        os.kill(os.getpid(), 9)
    os.write = write
    return {"late": "z" * 200000}
def slowly(*a, **k):
    print("partial")
    open("ready", "w").close()
    time.sleep(sleep)
if slow == "guard":
    hooks._check_command_guards = slowly
elif slow == "handler":
    hooks.handle_hook_event = lambda *a, **k: slowly() or {"late": True}
elif slow in ("busy", "said"):
    hooks._check_command_guards = {"busy": busy, "said": said}[slow]
elif slow == "half":
    hooks.handle_hook_event = half
elif slow == "big":
    hooks.handle_hook_event = lambda *a, **k: {"late": "z" * 200000}
elif slow == "raise":
    def raising(*a, **k):
        raise LookupError("made up")
    hooks.handle_hook_event = raising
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

    def start(self, argv, timeout=1.5, slow="", sleep=LONG, stdout=subprocess.PIPE, **extra):
        env = {"HOME": self.home, "XDG_STATE_HOME": os.path.join(self.home, "state"),
               "PATH": "/usr/bin:/bin", "PYTHONPATH": str(LIB), "PYTHONDONTWRITEBYTECODE": "1"}
        env.update(extra)
        p = subprocess.Popen([sys.executable, "-c", CHILD, str(timeout), slow, sleep] + argv,
                             cwd=self.home, env=env, stdin=subprocess.PIPE,
                             stdout=stdout, stderr=subprocess.PIPE, text=True)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        for stream in (p.stdin, p.stdout, p.stderr):
            if stream is not None:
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

    # ---- R13: the deadline is held by a process that does not run the guard

    def hosted(self, argv, payload, wall):
        """The plugin's own launcher as the host runs it: killed at `wall`, its exit None then."""
        env = {"HOME": self.home, "XDG_STATE_HOME": os.path.join(self.home, "state"),
               "XDG_CACHE_HOME": os.path.join(self.home, "cache"), "PATH": "/usr/bin:/bin"}
        p = subprocess.Popen([str(LIB.parent / "bin" / "agentik-harness")] + argv, cwd=self.home,
                             env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        try:
            out, err = p.communicate(json.dumps(payload), timeout=wall)
            return p.returncode, out, err
        except subprocess.TimeoutExpired:
            p.kill()
            out, err = p.communicate()
            return None, out, err

    def pids(self):
        f = Path(self.home, "pids")
        return [int(x) for x in f.read_text().split()] if f.exists() else []

    def left_running(self, within=3.0):
        """The fixture's processes still there `within` seconds on; each is then ended."""
        def there(pid):
            try:
                os.kill(pid, 0)
                return True
            except ProcessLookupError:
                return False
        until = time.monotonic() + within
        while any(map(there, self.pids())) and time.monotonic() < until:
            time.sleep(0.02)
        left = [pid for pid in self.pids() if there(pid)]
        for pid in left:
            os.kill(pid, signal.SIGKILL)
        return left

    def held(self, argv, payload, slow, wall):
        """`call`, with the host's own cut at `wall` seconds."""
        p = self.start(argv, timeout=1.5, slow=slow)
        try:
            out, err = p.communicate(json.dumps(payload), timeout=wall)
            return p.returncode, out, err
        except subprocess.TimeoutExpired:
            self.left_running(0)
            p.kill()
            p.communicate()
            return None, "", ""

    def test_r13_a_configured_pattern_slow_on_a_long_line_never_passes_the_call(self):
        """Both hosts' command lines, the rendered timeout, a line inside the guard's bound."""
        word, slow = "cu" + "rl ", "[a-z]" + ".*" + "made-up"
        config = Path(self.home, ".config", "agentik")
        config.mkdir(parents=True)
        config.joinpath("config.yaml").write_text(
            "command_guards:\n  - deny_pattern: '%s'\n    reason: 'no'\n" % slow)
        line = word * (250000 // len(word))
        agy = agy_call()
        agy["toolCall"]["args"]["CommandLine"] = line
        auggie = auggie_call()
        auggie["tool_input"]["command"] = line
        code, out, _ = self.hosted(AGY, agy, drivers.PRE_TOOL_TIMEOUT_SEC)
        self.assertEqual(code, 0, "the host cut the hook with no answer")
        self.assertIn("reached its deadline", json.loads(out)["reason"])
        code, out, _ = self.hosted(AUGGIE, auggie, drivers.PRE_TOOL_TIMEOUT_SEC)
        self.assertEqual(code, 2)
        self.assertIn("reached its deadline", json.loads(out)["stopReason"])

    def test_r13_a_guard_no_signal_interrupts_is_denied_and_leaves_no_process(self):
        self.agy_denied(self.held(AGY, agy_call(), "busy", 5), "run_command")
        self.assertEqual((len(self.pids()), self.left_running()), (2, []))
        self.auggie_denied(self.held(AUGGIE, auggie_call(), "busy", 5), "launch-process")
        self.assertEqual(self.left_running(), [])

    def test_r13_a_guard_that_dies_half_way_through_its_answer_is_denied(self):
        for argv, payload, want in ((AGY, agy_call(), 0), (AUGGIE, auggie_call(), 2)):
            with self.subTest(argv=argv):
                code, out, err = self.call(argv, payload, slow="half", timeout=30)
                self.assertEqual((code, len(out.splitlines())), (want, 1), err)
                doc = json.loads(out)
                self.assertTrue(doc.get("decision") == "deny" or doc.get("continue") is False)
                self.assertIn("ended with no whole answer", err)

    def test_r13_term_ends_the_hook_and_the_guard(self):
        p = self.start(AUGGIE, timeout=60, slow="busy")
        p.stdin.write(json.dumps(auggie_call()))
        p.stdin.close()
        until = time.monotonic() + 30
        while not self.pids():
            self.assertTrue(p.poll() is None and time.monotonic() < until)
            time.sleep(0.01)
        p.send_signal(signal.SIGTERM)
        try:
            self.assertEqual(p.wait(timeout=3), -signal.SIGTERM)
        finally:
            left = self.left_running()
        self.assertEqual(left, [])

    def test_r13_the_time_the_hook_took_to_start_counts(self):
        """A runner that began 60 s ago is past its deadline; one that began now is not."""
        child = ("import sys, time\nfrom agentik_harness import pretool\n"
                 "pretool.main(time.monotonic() - float(sys.argv.pop(1)), lambda: time.sleep(1))\n")
        env = {"HOME": self.home, "PATH": "/usr/bin:/bin", "PYTHONPATH": str(LIB)}
        for ago, want in (("60", 2), ("0", 0)):
            r = subprocess.run([sys.executable, "-c", child, ago] + AUGGIE, env=env, text=True,
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
            self.assertEqual(r.returncode, want, r.stderr)
        self.assertIn("began = time.monotonic()", (LIB / "agentik-harness").read_text())

    # ---- R14: one answer, one writer

    def test_r14_what_the_guard_had_said_never_goes_with_the_denial(self):
        self.agy_denied(self.call(AGY, agy_call(), slow="said"), "run_command")
        self.auggie_denied(self.call(AUGGIE, auggie_call(), slow="said"), "launch-process")

    def test_r14_an_answer_longer_than_a_pipe_holds_is_whole(self):
        code, out, err = self.call(AGY, agy_call(), slow="big", timeout=30)
        self.assertEqual((code, json.loads(out), err), (0, {"late": "z" * 200000}, ""))

    def test_r14_a_full_stdout_leaves_the_reason_on_stderr(self):
        for argv, want in ((AGY_NAMED, 0), (AUGGIE, 2)):
            with self.subTest(argv=argv):
                rd, wr = os.pipe()          # never read, and full before the hook starts
                self.addCleanup(os.close, rd)
                self.addCleanup(os.close, wr)
                os.set_blocking(wr, False)
                try:
                    while True:
                        os.write(wr, b"x" * 1024)
                except BlockingIOError:
                    pass
                os.set_blocking(wr, True)
                p = self.start(argv, stdout=wr)
                self.assertEqual(p.wait(timeout=20), want)
                self.assertIn("reached its deadline", p.stderr.read())

    # ---- R21: an exception the guards raise is a denial

    def raised(self, got, host, tool, error):
        """The denial in the host's own form, one whole answer, naming the tool and the class."""
        code, out, err = got
        self.assertEqual((code, len(out.splitlines())), (2 if host == "auggie" else 0, 1), got)
        doc = json.loads(out)
        why = doc["stopReason"] if host == "auggie" else doc["reason"]
        self.assertEqual(doc, pretool.auggie_deny(why) if host == "auggie"
                         else {"decision": "deny", "reason": why})
        self.assertEqual(err, why + "\n")
        self.assertIn("agentik-harness: %s denied:" % tool, why)
        self.assertIn("(%s)" % error, why)

    def test_r21_an_argument_of_the_wrong_type_beside_a_gated_edit_is_denied(self):
        """Through the launcher: the edit alone is the gate's to deny, and with it no less."""
        os.makedirs(os.path.join(self.home, ".git"))
        gates = Path(self.home, ".claude", "edit-gates")
        gates.parent.mkdir()
        gates.write_text("CLAUDE.md\n")
        for extra in ({}, {"Path": 1}, {"Path": ["a.txt"]}):
            with self.subTest(host="agy", extra=extra):
                payload = agy_call("edit_file")
                payload["toolCall"]["args"] = dict({"TargetFile": "CLAUDE.md"}, **extra)
                got = self.hosted(AGY, payload, 60)
                if extra:
                    self.raised(got, "agy", "edit_file", "TypeError")
                else:
                    self.assertIn("is protected by", json.loads(got[1])["reason"])
        for extra in ({}, {"path": 1}, {"path": {"a": 1}}):
            with self.subTest(host="auggie", extra=extra):
                payload = auggie_call("str-replace-editor")
                payload["tool_input"] = dict({"file_path": "CLAUDE.md"}, **extra)
                got = self.hosted(AUGGIE, payload, 60)
                if extra:
                    self.raised(got, "auggie", "str-replace-editor", "TypeError")
                else:
                    self.assertIn("is protected by", json.loads(got[1])["stopReason"])

    def test_r21_any_tool_is_denied(self):
        self.raised(self.call(AGY, agy_call("read_file"), slow="raise", timeout=30),
                    "agy", "read_file", "LookupError")
        self.raised(self.call(AUGGIE, auggie_call("view"), slow="raise", timeout=30),
                    "auggie", "view", "LookupError")

    def test_r21_a_payload_that_cannot_be_decoded_is_denied(self):
        for argv, host in ((AGY, "agy"), (AUGGIE, "auggie")):
            with self.subTest(host=host):
                p = self.start(argv, timeout=30, PYTHONIOENCODING="utf-8:strict")
                p.stdin.buffer.write(b'{"tool_name": "\xff"}')
                out, err = p.communicate(timeout=60)
                self.raised((p.returncode, out, err), host, "unknown tool", "UnicodeDecodeError")

    def test_r21_another_event_and_a_guard_that_cannot_start_keep_exit_1(self):
        for argv in (["hook", "Stop"], ["hook", "--host", "auggie", "Stop"]):
            code, out, err = self.call(argv, {}, slow="raise")
            self.assertEqual((code, out), (1, ""))
            self.assertIn("LookupError: made up", err)
        child = ("from agentik_harness import pretool\ndef cli():\n    import made_up_module\n"
                 "pretool.main(None, cli)\n")
        env = {"HOME": self.home, "PATH": "/usr/bin:/bin", "PYTHONPATH": str(LIB)}
        r = subprocess.run([sys.executable, "-c", child] + AUGGIE, env=env, text=True,
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("made_up_module", r.stderr)

    # ---- R15: the length of the line a command guard matches

    def test_r15_a_line_past_the_bound_is_denied_unmatched(self):
        guards = {"command_guards": [{"deny_pattern": "made-up", "reason": "no"}]}

        def check(line):
            with unittest.mock.patch.object(hooks, "load_merged_preferences",
                                            lambda **k: (guards, None)):
                return hooks._check_command_guards(line, self.home)
        self.assertIsNone(check("a" * hooks.LINE_MAX))
        self.assertEqual(check("a" * (hooks.LINE_MAX - 7) + "made-up"), "no")
        why = check("a" * (hooks.LINE_MAX + 1))
        self.assertIn("%d characters" % (hooks.LINE_MAX + 1), why)
        guards["command_guards"] = []
        self.assertIsNone(check("a" * (hooks.LINE_MAX + 1)))


if __name__ == "__main__":
    unittest.main()
