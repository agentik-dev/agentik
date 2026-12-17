"""Row s2-hook-fail-closed-on-error: a PreToolUse gating rule that raises denies the call, named.

R1: every gating rule `hooks.pre_tool_use` runs for `Bash`, `Edit`, `Write` and `MultiEdit` runs
through one wrapper; a rule that raises denies with the spawn gate's wording, the rule and the
exception's class named. R2: an exception escaping `pre_tool_use` itself for those four tools
prints a deny through the hook shim; other events and other tools keep today's answer. A stamp,
a heartbeat or a call file is no gate and stays fail-open. Each case runs under a temporary home
and state folder; the names are made up and never run.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "plugin" / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from claude_session import hooks, instructionguard, lineguard  # noqa: E402

SHIM = ROOT / "plugin" / "hooks" / "run"
FOUR = ("Bash", "Edit", "Write", "MultiEdit")
LINE = ("agentik-session: {tool} denied: the guard {rule} failed ({cls}) and fails closed. "
        "Retry once; if it repeats, report this line.")

# (the module holding the rule, its attribute, the rule's name in the line, the tools it runs on)
RULES = (
    (hooks, "_helper_charter", "_helper_charter", FOUR),
    (hooks, "_reviewer_write", "_reviewer_write", FOUR),
    (hooks, "_background_close", "_background_close", ("Bash",)),
    (lineguard, "check", "lineguard.check", ("Bash",)),
    (hooks, "_bash_checks", "_bash_checks", ("Bash",)),
    (instructionguard, "check", "instructionguard.check", FOUR),
    (hooks, "_jobs_out_line", "_jobs_out_line", ("Bash",)),
    (hooks, "_helper_wait", "_helper_wait", ("Bash",)),
    (hooks, "_main_wait", "_main_wait", ("Bash",)),
)
STAMPS = ("_write_heartbeat", "_tool_stamp", "_open_call")


class Raised(Exception):
    """The class a deliberately raising rule raises, so the line must name it."""


def boom(*a, **k):
    raise Raised("a rule that raises")


class Box:
    """A temporary home, state folder and working folder."""

    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(os.path.realpath(self.tmp.name))
        (self.root / "h" / ".claude").mkdir(parents=True)
        (self.root / "w").mkdir()
        self.cwd = str(self.root / "w")
        self.env = {"HOME": str(self.root / "h"), "XDG_STATE_HOME": str(self.root / "state"),
                    "PATH": "/usr/bin:/bin"}
        self.patch = mock.patch.dict(os.environ, self.env)
        self.patch.start()
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        return self

    def __exit__(self, *exc):
        self.patch.stop()
        self.tmp.cleanup()

    def payload(self, tool, **more):
        target = os.path.join(self.cwd, "notes.txt")
        tool_input = {
            "Bash": {"command": "ls -la"},
            "Edit": {"file_path": target, "old_string": "a", "new_string": "b"},
            "Write": {"file_path": target, "content": "b\n"},
            "MultiEdit": {"file_path": target, "edits": [{"old_string": "a", "new_string": "b"}]},
            "Read": {"file_path": target},
        }[tool]
        return {"session_id": "s2fc-sess", "transcript_path": "/t.jsonl",
                "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input,
                "tool_use_id": "toolu_1", "cwd": self.cwd, **more}

    def run(self, tool, **more):
        return hooks.pre_tool_use(self.payload(tool, **more), self.env)


def decision(out):
    h = (out or {}).get("hookSpecificOutput") or {}
    return h.get("permissionDecision"), h.get("permissionDecisionReason") or ""


class R1RaisingRuleDeniesTest(unittest.TestCase):
    """R1: each gating rule on the four tools' path, raising, denies with its name and class."""

    def test_no_rule_raises_the_four_tools_pass(self):
        with Box() as box:
            for tool in FOUR:
                with self.subTest(tool=tool):
                    self.assertEqual(box.run(tool), {})

    def test_each_raising_rule_denies_named(self):
        with Box() as box:
            for module, attr, rule, tools in RULES:
                for tool in tools:
                    with self.subTest(rule=rule, tool=tool), \
                            mock.patch.object(module, attr, boom):
                        got, reason = decision(box.run(tool))
                        self.assertEqual(got, "deny")
                        self.assertEqual(reason, LINE.format(tool=tool, rule=rule,
                                                             cls="Raised"))

    def test_a_helpers_call_is_denied_the_same(self):
        with Box() as box:
            for module, attr, rule, tools in RULES:
                with self.subTest(rule=rule), mock.patch.object(module, attr, boom):
                    got, reason = decision(box.run(tools[-1], agent_id="agent-1"))
                    self.assertEqual(got, "deny")
                    self.assertIn(rule, reason)
                    self.assertIn("(Raised)", reason)

    def test_lineguard_raising_keeps_its_record_and_denies(self):
        with Box() as box, mock.patch.object(lineguard, "check", boom), \
                mock.patch.object(lineguard, "failed", wraps=lineguard.failed) as failed:
            for command in ("ls -la", "git status"):
                with self.subTest(command=command):
                    payload = box.payload("Bash")
                    payload["tool_input"]["command"] = command
                    got, reason = decision(hooks.pre_tool_use(payload, box.env))
                    self.assertEqual(got, "deny")
                    self.assertIn("lineguard.check", reason)
                    self.assertIn("(Raised)", reason)
            self.assertEqual(failed.call_count, 2)

    def test_another_tool_keeps_todays_answer(self):
        with Box() as box, mock.patch.object(hooks, "_reviewer_write", boom):
            with self.assertRaises(Raised):
                box.run("Read")


class R2DispatcherTest(unittest.TestCase):
    """R2: through the hook shim, an exception escaping `pre_tool_use` denies the four tools;
    other tools and other events print today's `{}`. A stamp stays fail-open."""

    def _box(self):
        box = Box().__enter__()
        self.addCleanup(box.__exit__)
        runner = box.root / "runner.py"
        runner.write_text(
            "import runpy, sys\n"
            "from claude_session import hooks\n"
            "def boom(payload):\n"
            "    raise LookupError('a handler that raises')\n"
            "for name in ('PreToolUse', 'pre-tool-use', 'PostToolUse', 'post-tool-use'):\n"
            "    hooks.HANDLERS[name] = boom\n"
            "sys.argv[0] = 'agentik-session'\n"
            "runpy.run_module('claude_session.cli', run_name='__main__', alter_sys=True)\n",
            encoding="utf-8")
        exe = box.root / "plugin" / "bin" / "agentik-session"
        exe.parent.mkdir(parents=True)
        exe.write_text(f'#!/bin/sh\nPYTHONPATH="{LIB}:{LIB}/_vendor" exec "{sys.executable}" '
                       f'-B "{runner}" "$@"\n', encoding="utf-8")
        exe.chmod(0o755)
        box.shim_env = {**box.env, "CLAUDE_PLUGIN_ROOT": str(box.root / "plugin")}
        return box

    def _shim(self, box, event, payload):
        return subprocess.run([str(SHIM), event], env=box.shim_env, text=True,
                              input=json.dumps(payload), capture_output=True, timeout=60)

    def test_an_escaping_exception_denies_the_four_tools(self):
        box = self._box()
        for tool in FOUR:
            with self.subTest(tool=tool):
                r = self._shim(box, "PreToolUse", box.payload(tool))
                self.assertEqual(r.returncode, 0, r.stderr)
                got, reason = decision(json.loads(r.stdout))
                self.assertEqual(got, "deny")
                self.assertEqual(reason, LINE.format(tool=tool, rule="pre_tool_use",
                                                     cls="LookupError"))

    def test_other_tools_and_events_keep_todays_answer(self):
        box = self._box()
        for event, tool in (("PreToolUse", "Read"), ("PostToolUse", "Bash")):
            with self.subTest(event=event, tool=tool):
                r = self._shim(box, event, box.payload(tool))
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stdout.strip(), "{}")

    def test_a_raising_stamp_stays_fail_open(self):
        with Box() as box:
            for attr in STAMPS:
                for tool in FOUR:
                    with self.subTest(stamp=attr, tool=tool), \
                            mock.patch.object(hooks, attr, boom):
                        self.assertEqual(box.run(tool), {})


if __name__ == "__main__":
    unittest.main()
