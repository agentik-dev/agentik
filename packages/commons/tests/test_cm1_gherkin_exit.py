"""CM1 gherkin-run exit tests: n360 empty-run refusal (R5) and n362 early-exit guard (R6)."""

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tests._timing import scaled

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts" / "gherkin-run"

BASIC_STEPS = r'''
import os
import sys

from gherkin_run import step


@step(r"a passing step")
def passing(ctx):
    with open("ran.txt", "a", encoding="utf-8") as fh:
        fh.write("pass\n")


@step(r"the step calls os._exit (\d+)")
def call_exit(ctx, code):
    os._exit(int(code))


@step(r"the step replaces the process with pass")
def call_execv(ctx):
    os.execv(sys.executable, [sys.executable, "-c", "pass"])


@step(r"isolated mode is active")
def check_isolated(ctx):
    assert sys.flags.isolated == 1, f"expected isolated=1, got {sys.flags.isolated}"
    assert sys.flags.dont_write_bytecode == 1, f"expected -B, got {sys.flags.dont_write_bytecode}"
'''


class GherkinExitBase(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.top = os.path.realpath(self.tmp.name)
        self._pids = []
        self.write("features/steps/steps.py", BASIC_STEPS)

    def tearDown(self):
        for pid in self._pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        self.tmp.cleanup()

    def write(self, rel, text):
        path = os.path.join(self.top, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def run_tool(self, *args, py_flags=(), timeout=15, **env):
        environ = dict(os.environ, HOME=self.top, PYTHONDONTWRITEBYTECODE="1")
        environ.pop("PYTHONOPTIMIZE", None)
        environ.update(env)
        cmd = [sys.executable] + list(py_flags) + [str(RUNNER)] + list(args)
        return subprocess.run(cmd, cwd=self.top, capture_output=True, text=True,
                              env=environ, timeout=timeout)


class EmptyRunRefusalTest(GherkinExitBase):
    """R5 (n360): refuse a run that holds no runnable scenario."""

    def test_feature_with_no_scenario_exits_2_before_steps(self):
        self.write("out/report.json", "[]\n")
        self.write("features/empty.feature", "Feature: Empty\n  Only description.\n")
        p = self.run_tool("--steps", "no-such-steps", "--out", "out/report.json", "features")
        self.assertEqual((p.returncode, p.stdout), (2, ""), p.stderr)
        self.assertEqual(p.stderr.strip(), "gherkin-run: no scenario to run in features")
        self.assertFalse(os.path.exists(os.path.join(self.top, "out", "report.json")))

    def test_header_only_examples_exits_2_and_removes_old_report(self):
        self.write("out/report.json", "[]\n")
        self.write(
            "features/outline.feature",
            "Feature: Outline only\n"
            "  Scenario Outline: header only\n"
            "    Given a passing step\n"
            "    Examples:\n"
            "      | col |\n",
        )
        p = self.run_tool("--out", "out/report.json", "features/outline.feature")
        self.assertEqual((p.returncode, p.stdout), (2, ""), p.stderr)
        self.assertEqual(
            p.stderr.strip(),
            "gherkin-run: no scenario to run in features/outline.feature",
        )
        self.assertFalse(os.path.exists(os.path.join(self.top, "out", "report.json")))
        self.assertFalse(os.path.exists(os.path.join(self.top, "ran.txt")))

    def test_mixed_empty_and_populated_files_still_passes(self):
        self.write("features/a_empty.feature", "Feature: Empty\n")
        self.write(
            "features/b_full.feature",
            "Feature: Full\n  Scenario: works\n    Given a passing step\n",
        )
        p = self.run_tool("--out", "out/report.json", "features")
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertEqual(p.stdout.splitlines(), ["features/b_full.feature:2 passed works"])
        report = json.loads(Path(self.top, "out/report.json").read_text(encoding="utf-8"))
        self.assertEqual([f["uri"] for f in report],
                         ["features/a_empty.feature", "features/b_full.feature"])


class ChildCompletionGuardTest(GherkinExitBase):
    """R6 (n362): exit 0 only when the child reached its end and wrote its record."""

    def test_step_os_exit_0_exits_1(self):
        self.write(
            "features/die.feature",
            "Feature: Die\n  Scenario: early zero\n    Given the step calls os._exit 0\n",
        )
        p = self.run_tool("features")
        self.assertEqual(p.returncode, 1, (p.stdout, p.stderr))
        self.assertIn(
            "gherkin-run: the run ended before its end (exit 0); a step ended the process",
            p.stderr,
        )

    def test_step_os_exit_3_exits_1(self):
        self.write(
            "features/die.feature",
            "Feature: Die\n  Scenario: early three\n    Given the step calls os._exit 3\n",
        )
        p = self.run_tool("features")
        self.assertEqual(p.returncode, 1, (p.stdout, p.stderr))
        self.assertIn(
            "gherkin-run: the run ended before its end (exit 3); a step ended the process",
            p.stderr,
        )

    def test_step_os_execv_pass_exits_1(self):
        self.write(
            "features/exec.feature",
            "Feature: Exec\n  Scenario: replace\n    Given the step replaces the process with pass\n",
        )
        p = self.run_tool("features")
        self.assertEqual(p.returncode, 1, (p.stdout, p.stderr))
        self.assertIn(
            "gherkin-run: the run ended before its end (exit 0); a step ended the process",
            p.stderr,
        )

    def test_holder_process_holding_channel_open_does_not_hang(self):
        holder_steps = r'''
import os
import subprocess
import sys
import time

from gherkin_run import step


@step(r"a step leaves a process holding open descriptors")
def spawn_holder(ctx):
    # Verify no internal gherkin-run channel env var leaks into steps.
    leaked = [k for k in os.environ if "GHERKIN_RUN" in k]
    assert not leaked, f"channel env leaked: {leaked}"
    # Verify a subprocess started by a step does not inherit the record channel fd.
    pid = os.fork()
    if pid == 0:
        # Close stdio so parent's capture_output does not wait on stdio,
        # while keeping all fds >= 3 (including any open record channel) open for 30 s.
        for fd in (0, 1, 2):
            try:
                os.close(fd)
            except OSError:
                pass
        time.sleep(30)
        os._exit(0)
    with open("holder.pid", "w", encoding="utf-8") as fh:
        fh.write(str(pid) + "\n")
'''
        self.write("features/steps/holder.py", holder_steps)
        self.write(
            "features/hold.feature",
            "Feature: Holder\n  Scenario: leaves sleeper\n"
            "    Given a step leaves a process holding open descriptors\n",
        )
        t0 = time.monotonic()
        p = self.run_tool("features", timeout=scaled(scaled(10)))
        elapsed = time.monotonic() - t0
        pid_file = Path(self.top, "holder.pid")
        if pid_file.exists():
            self._pids.append(int(pid_file.read_text(encoding="utf-8").strip()))
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertLess(elapsed, scaled(5.0), f"run waited on holder process ({elapsed:.2f}s)")
        self.assertEqual(p.stdout.splitlines(), ["features/hold.feature:2 passed leaves sleeper"])

    def test_holder_process_with_early_exit_does_not_hang(self):
        holder_steps = r'''
import os
import time

from gherkin_run import step


@step(r"a step spawns a sleeper and exits early")
def spawn_and_exit(ctx):
    pid = os.fork()
    if pid == 0:
        for fd in (0, 1, 2):
            try:
                os.close(fd)
            except OSError:
                pass
        time.sleep(30)
        os._exit(0)
    with open("holder2.pid", "w", encoding="utf-8") as fh:
        fh.write(str(pid) + "\n")
    os._exit(0)
'''
        self.write("features/steps/holder2.py", holder_steps)
        self.write(
            "features/hold2.feature",
            "Feature: Holder2\n  Scenario: sleeper and exit\n"
            "    Given a step spawns a sleeper and exits early\n",
        )
        t0 = time.monotonic()
        p = self.run_tool("features", timeout=scaled(scaled(10)))
        elapsed = time.monotonic() - t0
        pid_file = Path(self.top, "holder2.pid")
        if pid_file.exists():
            self._pids.append(int(pid_file.read_text(encoding="utf-8").strip()))
        self.assertEqual(p.returncode, 1, (p.stdout, p.stderr))
        self.assertLess(elapsed, scaled(5.0), f"run waited on holder process ({elapsed:.2f}s)")
        self.assertIn(
            "gherkin-run: the run ended before its end (exit 0); a step ended the process",
            p.stderr,
        )

    def test_isolated_flag_passed_to_child(self):
        self.write(
            "features/flags.feature",
            "Feature: Flags\n  Scenario: isolated\n    Given isolated mode is active\n",
        )
        p = self.run_tool("features", py_flags=("-I", "-B"))
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertEqual(p.stdout.splitlines(), ["features/flags.feature:2 passed isolated"])

    def test_passing_run_exits_0_with_all_lines(self):
        self.write(
            "features/good.feature",
            "Feature: Good\n"
            "  Scenario: first\n    Given a passing step\n"
            "  Scenario: second\n    Given a passing step\n",
        )
        p = self.run_tool("--out", "out/report.json", "features")
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertEqual(
            p.stdout.splitlines(),
            [
                "features/good.feature:2 passed first",
                "features/good.feature:4 passed second",
            ],
        )
        report = json.loads(Path(self.top, "out/report.json").read_text(encoding="utf-8"))
        self.assertEqual(len(report[0]["elements"]), 2)

    def test_closing_all_extra_fds_exits_1_without_traceback(self):
        self.write(
            "features/steps/closefds.py",
            "import os\nfrom gherkin_run import step\n"
            '@step(r"the step closes extra fds")\n'
            "def close_all(ctx):\n    os.closerange(3, 256)\n",
        )
        self.write(
            "features/close.feature",
            "Feature: Close\n  Scenario: closed pipe\n    Given the step closes extra fds\n",
        )
        p = self.run_tool("features")
        self.assertEqual(p.returncode, 1, (p.stdout, p.stderr))
        self.assertNotIn("Traceback", p.stderr)
        self.assertIn(
            "gherkin-run: the run ended before its end (exit 0); a step ended the process",
            p.stderr,
        )

    def test_sigint_to_process_group_leaves_no_orphan_or_traceback_pair(self):
        self.write(
            "features/steps/slow.py",
            "import os, time\nfrom gherkin_run import step\n"
            '@step(r"a slow step")\n'
            "def slow(ctx):\n"
            '    open("child.pid", "w", encoding="utf-8").write(str(os.getpid()))\n'
            "    time.sleep(120)\n",
        )
        self.write(
            "features/slow.feature",
            "Feature: Slow\n  Scenario: interrupted\n    Given a slow step\n",
        )
        environ = dict(os.environ, HOME=self.top, PYTHONDONTWRITEBYTECODE="1")
        environ.pop("PYTHONOPTIMIZE", None)
        proc = subprocess.Popen(
            [sys.executable, str(RUNNER), "features"],
            cwd=self.top,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=environ,
            start_new_session=True,
        )
        pid_path = Path(self.top, "child.pid")
        deadline = time.monotonic() + scaled(scaled(2))
        while not (pid_path.exists() and pid_path.read_text(encoding="utf-8").strip()):
            self.assertLess(time.monotonic(), deadline, "child step never started")
            time.sleep(0.02)
        child_pid = int(pid_path.read_text(encoding="utf-8").strip())
        self._pids.append(child_pid)
        # the child is in its step's sleep and the parent in its wait: `ps` shows both asleep
        while True:
            states = subprocess.run(
                ["ps", "-o", "stat=", "-p", "%d,%d" % (proc.pid, child_pid)],
                capture_output=True, text=True).stdout.split()
            if len(states) == 2 and all(s[0] in "SI" for s in states):
                break
            self.assertLess(time.monotonic(), deadline, "not both asleep: %s" % states)
            time.sleep(0.02)
        os.killpg(proc.pid, signal.SIGINT)
        _, err = proc.communicate(timeout=scaled(scaled(5)))
        self.assertNotEqual(proc.returncode, 0)
        self.assertLessEqual(err.count("Traceback (most recent call last):"), 1, err)
        with self.assertRaises(OSError):
            os.kill(child_pid, 0)


# The mark the parent puts first in its child's arguments (row s4-prep-triage-gherkin-fixes R2).
CHILD_MARK = "--_gherkin-run-child"
TOKEN = "0123456789abcdef" * 2
DONE_ENV = "_GHERKIN_RUN_DONE"


class InheritedMarkerTest(GherkinExitBase):
    """R2 (H-B2): an inherited _GHERKIN_RUN_DONE never turns off the child process."""

    def no_traceback(self, p):
        self.assertNotIn("Traceback", p.stderr)

    def test_inherited_value_keeps_the_child_guard(self):
        self.write(
            "features/die.feature",
            "Feature: Die\n  Scenario: early zero\n    Given the step calls os._exit 0\n",
        )
        for value in ("1:x", "9:x", "zz"):
            with self.subTest(value=value):
                p = self.run_tool("features", **{DONE_ENV: value})
                self.assertEqual(p.returncode, 1, (p.stdout, p.stderr))
                self.assertIn(
                    "gherkin-run: the run ended before its end (exit 0); a step ended the process",
                    p.stderr,
                )
                self.no_traceback(p)

    def test_inherited_value_passing_run_exits_0_with_every_line(self):
        self.write(
            "features/good.feature",
            "Feature: Good\n"
            "  Scenario: first\n    Given a passing step\n"
            "  Scenario: second\n    Given a passing step\n",
        )
        p = self.run_tool("features", **{DONE_ENV: "1:x"})
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertEqual(
            p.stdout.splitlines(),
            ["features/good.feature:2 passed first", "features/good.feature:4 passed second"],
        )

    def test_a_step_sees_neither_the_variable_nor_the_mark(self):
        self.write(
            "features/steps/seen.py",
            "import json, os, sys\nfrom gherkin_run import step\n"
            '@step(r"the step writes what it sees")\n'
            "def seen(ctx):\n"
            '    with open("seen.json", "w", encoding="utf-8") as fh:\n'
            '        json.dump({"env": dict(os.environ), "argv": sys.argv}, fh)\n',
        )
        self.write(
            "features/seen.feature",
            "Feature: Seen\n  Scenario: looks\n    Given the step writes what it sees\n",
        )
        p = self.run_tool("features", **{DONE_ENV: "1:x"})
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertEqual(p.stdout.splitlines(), ["features/seen.feature:2 passed looks"])
        seen = json.loads(Path(self.top, "seen.json").read_text(encoding="utf-8"))
        self.assertNotIn(DONE_ENV, seen["env"])
        self.assertNotIn(CHILD_MARK, seen["argv"])
        self.assertFalse(any(TOKEN in a or "_gherkin-run-child" in a for a in seen["argv"]))
        self.assertEqual(seen["argv"][1:], ["features"])

    def run_marked(self, value, pass_fds=()):
        environ = dict(os.environ, HOME=self.top, PYTHONDONTWRITEBYTECODE="1")
        environ.pop("PYTHONOPTIMIZE", None)
        if value is None:
            environ.pop(DONE_ENV, None)
        else:
            environ[DONE_ENV] = value
        self.write(
            "features/good.feature",
            "Feature: Good\n  Scenario: first\n    Given a passing step\n",
        )
        return subprocess.run(
            [sys.executable, str(RUNNER), CHILD_MARK, "features"], cwd=self.top,
            capture_output=True, text=True, env=environ, timeout=15, pass_fds=pass_fds)

    def assert_refused_mark(self, p):
        self.assertEqual(p.returncode, 2, (p.stdout, p.stderr))
        self.no_traceback(p)
        lines = p.stderr.splitlines()
        self.assertEqual(len(lines), 1, p.stderr)
        self.assertTrue(lines[0].startswith("gherkin-run: the child's record channel "), lines)
        self.assertFalse(Path(self.top, "ran.txt").exists())

    def test_the_mark_with_a_malformed_value_exits_2(self):
        for value in (None, "zz", "1:x", "1:" + TOKEN[:-1], "x:" + TOKEN, "1:" + TOKEN.upper()):
            with self.subTest(value=value):
                self.assert_refused_mark(self.run_marked(value))

    def test_the_mark_with_a_closed_descriptor_exits_2(self):
        self.assert_refused_mark(self.run_marked("97:" + TOKEN))

    def test_the_mark_with_a_regular_files_descriptor_exits_2(self):
        with open(os.path.join(self.top, "record.txt"), "wb") as fh:
            fd = fh.fileno()
            p = self.run_marked("%d:%s" % (fd, TOKEN), pass_fds=(fd,))
        self.assert_refused_mark(p)
        self.assertEqual(Path(self.top, "record.txt").read_bytes(), b"")


if __name__ == "__main__":
    unittest.main()
