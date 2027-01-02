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
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "plugin" / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from claude_session import (gatelists, hooks, instructionguard, lineguard, resolver,  # noqa: E402
                            store)

SHIM = ROOT / "plugin" / "hooks" / "run"
FOUR = ("Bash", "Edit", "Write", "MultiEdit")
LINE = ("agentik-session: {tool} denied: the guard {rule} failed ({cls}) and fails closed. "
        "Retry once; if it repeats, report this line.")
NOTE = "agentik-session: denied a {tool} call: the guard {rule} failed."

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
                        out = box.run(tool)
                        got, reason = decision(out)
                        self.assertEqual(got, "deny")
                        self.assertEqual(reason, LINE.format(tool=tool, rule=rule,
                                                             cls="Raised"))
                        self.assertEqual(out.get("systemMessage"),       # F1: the note too
                                         NOTE.format(tool=tool, rule=rule))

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


SLEEP_LOOP = "while true; do sleep 5; done"
CLOSE = "agentik session checkpoint --respawn --charter history/sittings/2026-11-20-2.md"


def shadow(*a, **k):
    raise NameError("a shadowed name")


class B1InnerFaultDeniesTest(unittest.TestCase):
    """B1 (cold reads 1 and 2): a fault inside `_helper_wait`, `_main_wait`, `_jobs_out_line`
    or `instructionguard.check`, which each caught it and passed the call, now reaches `_gated`
    and denies, the rule and the class named (the owner's update 19 Q5). Each fault comes with
    its control: the same call, the rule unbroken, is denied by the rule itself."""

    def setUp(self):
        self.box = Box().__enter__()
        self.addCleanup(self.box.__exit__)
        self.sdir = resolver.session_dir(resolver.state_dir(self.box.env), "s2fc-sess")

    def refuse(self):
        store._write_private(self.sdir / "resolved.json", json.dumps({"session": {
            "profile": "frontier", "posture": "signal", "helpers": {"wait": "refuse"}}}))

    def bash(self, command, **more):
        p = self.box.payload("Bash", **more)
        p["tool_input"]["command"] = command
        return hooks.pre_tool_use(p, self.box.env)

    def assertNamed(self, out, tool, rule, cls):
        got, reason = decision(out)
        self.assertEqual(got, "deny")
        self.assertEqual(reason, LINE.format(tool=tool, rule=rule, cls=cls))
        self.assertEqual(out.get("systemMessage"), NOTE.format(tool=tool, rule=rule))

    def test_b1_helper_wait_inner_fault_denies(self):
        """p0, p1: the n228 incident, `_WORD` shadowed by a str inside the sleep-loop rule."""
        self.refuse()
        got, reason = decision(self.bash(SLEEP_LOOP, agent_id="agent-1"))
        self.assertEqual(got, "deny")                       # the control: the rule intact
        self.assertIn("never the wait", reason)
        with mock.patch.object(hooks, "_WORD", r"[A-Za-z_]+"):
            self.assertNamed(self.bash(SLEEP_LOOP, agent_id="agent-1"), "Bash",
                             "_helper_wait", "AttributeError")

    def test_b1_main_wait_inner_fault_denies(self):
        """p2: the main thread's `sleep 600` with `_sleep_seconds` raising."""
        self.refuse()
        got, reason = decision(self.bash("sleep 600"))
        self.assertEqual(got, "deny")                       # the control
        self.assertIn("a foreground wait holds this session's turn", reason)
        with mock.patch.object(hooks, "_sleep_seconds", shadow):
            self.assertNamed(self.bash("sleep 600"), "Bash", "_main_wait", "NameError")

    def job(self):
        d = self.sdir / hooks.JOBS
        d.mkdir(parents=True, exist_ok=True)
        (d / "toolu_01ExampleCall").write_text(
            json.dumps({"at": time.time() - 3600, "task": "bkx7q2"}))

    def test_b1_jobs_out_line_inner_fault_denies(self):
        """Stage 2's p4: a foreground respawn close with an unasked job, `_hhmm` raising."""
        self.job()
        with mock.patch.object(hooks, "_hhmm", shadow):
            self.assertNamed(self.bash(CLOSE), "Bash", "_jobs_out_line", "NameError")
        got, reason = decision(self.bash(CLOSE))
        self.assertEqual(got, "deny")                       # the control: still unasked
        self.assertIn("background job of this sitting", reason)

    def log(self):
        p = self.sdir / instructionguard.LOG
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def test_b1_instructionguard_inner_fault_denies(self):
        """p3: `_places_git` raising inside `check`'s own try (`gated` forced), and `_target`
        and `_bash_gated` raising, on each of the four tools; g2b's `open` row is kept."""
        with mock.patch.object(gatelists, "gated", lambda *a, **k: True):    # where file_check reads it
            got, reason = decision(self.box.run("Write"))
            self.assertEqual(got, "deny")                   # the control: a gated target
            self.assertIn("is gated", reason)
            with mock.patch.object(gatelists, "_places_git", shadow):
                self.assertNamed(self.box.run("Write"), "Write", "instructionguard.check",
                                 "NameError")
        self.assertEqual([(r["decision"], r["why"]) for r in self.log()][-1],
                         ("open", "NameError"))
        for tool, mod, attr in (("Edit", gatelists, "_target"), ("Write", gatelists, "_target"),
                                ("MultiEdit", gatelists, "_target"),
                                ("Bash", instructionguard, "_bash_gated")):
            with self.subTest(tool=tool), mock.patch.object(mod, attr, shadow):
                n = len(self.log())
                self.assertNamed(self.box.run(tool), tool, "instructionguard.check",
                                 "NameError")
                self.assertEqual(len(self.log()), n + 1)     # one `open` row, no second

    def test_b1_another_tool_keeps_todays_answer(self):
        """A fault inside these rules on a tool outside FAILS_CLOSED is passed, as before; on
        NotebookEdit it denies, named (row s2-spawn-payload-fail-closed R1)."""
        p = self.box.payload("Read")
        p["tool_name"], p["tool_input"] = "NotebookEdit", {
            "notebook_path": os.path.join(self.box.cwd, "n.ipynb"), "new_source": "x"}
        with mock.patch.object(gatelists, "_target", shadow):
            self.assertNamed(hooks.pre_tool_use(p, self.box.env), "NotebookEdit",
                             "instructionguard.check", "NameError")
            self.assertEqual(self.log()[-1]["decision"], "open")
        self.refuse()
        p = self.box.payload("Read")
        p["tool_input"] = {"command": "sleep 600"}
        with mock.patch.object(hooks, "_sleep_seconds", shadow):
            self.assertIsNone(hooks._main_wait(p, self.box.env))
            p["tool_name"] = "Bash"
            with self.assertRaises(NameError):
                hooks._main_wait(p, self.box.env)



UNREAD = 'echo x > "$F"'      # a write the gate cannot read: held by its outcome (gc1 R1)


class Review2B1Test(unittest.TestCase):
    """Review 2's B1: a fault inside `instructionguard.before`, which `_bash_gated` and
    `_brace_bound` each caught and passed, now reaches `_gated` and denies the Bash call, named,
    with one `open` row. Each comes with its control: the same line, `before` intact, passes and
    writes the call's record. Review 2's N6: `lineguard._bare` takes a Red alone."""

    def setUp(self):
        self.box = Box().__enter__()
        self.addCleanup(self.box.__exit__)
        home = Path(self.box.env["HOME"])
        (Path(self.box.cwd) / "notes.txt").write_text("a\n")
        (home / ".claude" / "edit-gates").write_text(
            os.path.join(self.box.cwd, "notes.txt") + "\n")
        self.sdir = resolver.session_dir(resolver.state_dir(self.box.env), "s2fc-sess")

    def bash(self, command, tid):
        p = self.box.payload("Bash", tool_use_id=tid)
        p["tool_input"]["command"] = command
        return hooks.pre_tool_use(p, self.box.env)

    def records(self):
        d = self.sdir / instructionguard.OPEN_DIR
        return sorted(x.name for x in d.iterdir()) if d.is_dir() else []

    def log(self):
        p = self.sdir / instructionguard.LOG
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def assertNamed(self, out, cls):
        got, reason = decision(out)
        self.assertEqual(got, "deny", out)
        self.assertEqual(reason, LINE.format(tool="Bash", rule="instructionguard.check",
                                             cls=cls))

    def test_r2b1_before_fault_in_bash_gated_denies(self):
        self.assertEqual(self.bash(UNREAD, "toolu_ctl"), {})      # the control
        self.assertIn("toolu_ctl.json", self.records())
        n = len(self.log())
        with mock.patch.object(instructionguard, "before", shadow):
            self.assertNamed(self.bash(UNREAD, "toolu_flt"), "NameError")
        self.assertNotIn("toolu_flt.json", self.records())
        self.assertEqual([(r["decision"], r["why"]) for r in self.log()[n:]],
                         [("open", "NameError")])                 # one row, no second

    def test_r2b1_before_real_fault_denies(self):
        """No mock: the session folder is read-only, so `before`'s record write raises."""
        self.sdir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.sdir, 0o500)
        try:
            out = self.bash(UNREAD, "toolu_ro")
        finally:
            os.chmod(self.sdir, 0o700)
        self.assertNamed(out, "PermissionError")

    def test_r2b1_before_fault_in_brace_bound_denies(self):
        """A line past the brace bound with no list in force at the call's folder is held as an
        unread one (`_brace_bound`); `before` raising there denies too."""
        def braces(*a, **k):
            raise instructionguard._Braces("x")
        with mock.patch.object(instructionguard, "_strict", braces), \
                mock.patch.object(instructionguard, "_lists_here", lambda *a, **k: []):
            self.assertEqual(self.bash(UNREAD, "toolu_bctl"), {})     # the control
            self.assertIn("toolu_bctl.json", self.records())
            n = len(self.log())
            with mock.patch.object(instructionguard, "before", shadow):
                self.assertNamed(self.bash(UNREAD, "toolu_bflt"), "NameError")
            self.assertEqual([(r["decision"], r["why"]) for r in self.log()[n:]],
                             [("open", "NameError")])

    def test_r2b1_bare_operand_fault_refuses(self):
        """N6: a Red is the verbs' own miss and judges the operand where it stands, as before;
        any other fault in `land.resolve_repo` reaches lineguard's R14 refusal. Patched in its
        defining module, where `_bare` reads it (session's `land` only re-exports it)."""
        from agentik_runner import land as runner_land

        def red(name):
            raise runner_land.Red("repo", 1, "no checkout")
        with mock.patch.object(runner_land, "resolve_repo", red):
            self.assertIsNone(lineguard._bare("somerepo"))         # the control
        with mock.patch.object(runner_land, "resolve_repo", shadow):
            with self.assertRaises(NameError):
                lineguard._bare("somerepo")



FALLBACK = ("agentik-session: denied: the guard pre_tool_use failed and fails closed. "
            "Retry once; if it repeats, report this line.")


class Review2FindingsTest(unittest.TestCase):
    """Review 2's F1 and F2: `_fails_closed` names gatelists' set and no other tool (a spawn and
    NotebookEdit joined it in row s2-spawn-payload-fail-closed R1), and a fault in `_guard_failed` itself ends in the fallback deny."""

    def test_r2f1_fails_closed_names_exactly_its_tools(self):
        named = FOUR + ("NotebookEdit", "Agent", "Task", "Workflow")
        others = ("Read", "Grep", "Glob", "WebFetch", "bash", "", None, 1)
        self.assertEqual([t for t in named + others if hooks._fails_closed(t)], list(named))
        with Box() as box, mock.patch.object(hooks, "_reviewer_write", boom):
            p = box.payload("Read")
            with self.assertRaises(Raised):          # today's answer: the dispatcher's {}
                hooks.pre_tool_use(p, box.env)
            self.assertEqual(hooks._dispatch_failed("PreToolUse", p, Raised()), {})
            self.assertEqual(decision(box.run("Write"))[0], "deny")    # the control

    def test_r2f2_a_fault_in_guard_failed_ends_in_the_fallback_deny(self):
        def broken(*a, **k):
            raise KeyError("tool")
        with Box() as box, mock.patch.object(hooks, "_reviewer_write", boom):
            p = box.payload("Bash")
            got, reason = decision(hooks._dispatch_failed("PreToolUse", p, Raised()))
            self.assertEqual(reason, LINE.format(tool="Bash", rule="pre_tool_use",
                                                 cls="Raised"))     # the control
            with mock.patch.object(hooks, "_guard_failed", broken):
                with self.assertRaises(KeyError):       # it escapes pre_tool_use itself
                    hooks.pre_tool_use(p, box.env)
                for event in ("PreToolUse", "pre-tool-use"):
                    with self.subTest(event=event):
                        got, reason = decision(hooks._dispatch_failed(event, p, KeyError()))
                        self.assertEqual((got, reason), ("deny", FALLBACK))
                self.assertEqual(hooks._dispatch_failed("PostToolUse", p, KeyError()), {})


class OrdinaryCallNoFaultTest(unittest.TestCase):
    """The check of 22748a602: `_main_wait` read `tool_input` as a dict with a `command`, and
    `_bash_checks` as a dict or nothing; a payload without one faulted, and Q5 made the fault a
    named deny (`test_hooks`'s `{"tool_name": "Bash"}`). No rule faults on such a call, in any
    `helpers.wait`; a rule that does fault still denies, named (B1's tests)."""

    SHAPES = ("missing", None, {}, "ls", 5, [], {"command": None}, {"command": 5})

    def calls(self, box):
        for shape in self.SHAPES:
            for more in ({}, {"agent_id": "agent-1"}):
                p = box.payload("Bash", **more)
                if shape == "missing":
                    del p["tool_input"]
                else:
                    p["tool_input"] = shape
                yield shape, more, p

    def test_no_rule_faults_on_a_bash_call_without_a_command(self):
        with Box() as box:
            sdir = resolver.session_dir(resolver.state_dir(box.env), "s2fc-sess")
            for wait in ("allow", "say", "refuse"):
                store._write_private(sdir / "resolved.json", json.dumps({"session": {
                    "profile": "frontier", "posture": "signal", "helpers": {"wait": wait}}}))
                for shape, more, p in self.calls(box):
                    with self.subTest(wait=wait, shape=shape, **more):
                        self.assertIsNone(hooks._main_wait(dict(p), box.env))
                        self.assertIsNone(hooks._bash_checks(dict(p), box.env))
                        got, reason = decision(hooks.pre_tool_use(dict(p), box.env))
                        self.assertNotIn("fails closed", reason)
                got, reason = decision(hooks.pre_tool_use(
                    dict(box.payload("Bash"), tool_input={"command": "sleep 600"}), box.env))
                if wait == "refuse":                     # the control: the rule intact
                    self.assertEqual(got, "deny")
                    self.assertIn("a foreground wait holds this session's turn", reason)

    def test_a_bash_call_without_tool_input_passes(self):
        """test_hooks' `test_only_spawning_tools_are_gated`, here under a temporary home."""
        with Box() as box:
            for tool in ("Read", "Edit", "Bash", "Grep"):
                with self.subTest(tool=tool):
                    self.assertEqual(hooks.pre_tool_use({"tool_name": tool}, box.env), {})


if __name__ == "__main__":
    unittest.main()
