"""n275: `make test` runs the venv run and the floor run at the same time.

Each test copies `Makefile`, `src/`, `plugin/lib/` and the harness into a temp repo
(test_makefile's `Gate`) and runs `make test` there with stdout and stderr in one
log. Both runs go through a wrapper script that names the run in N275_RUN and may
force its exit; the floor is such a wrapper over this python, so no real floor is
needed. Each run's stderr prints before its stdout, as tests/run.py writes them. The
fixture module tests/test_meet.py prints one line to each stream and,
when N275_MARKS names a folder, writes its run's marker there and waits for the
other run's marker: in series the first run waits in vain and fails.
"""

import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time

from tests._timing import scaled
from tests.hermetic import REPO
from tests.test_makefile import Gate

MEET = """import os
import sys
import time
import unittest

RUN = os.environ.get("N275_RUN", "venv")


class Meet(unittest.TestCase):

    def test_meet(self):
        print("suite: the %s run, stdout" % RUN)
        sys.stdout.flush()
        sys.stderr.write("suite: the %s run, stderr\\n" % RUN)
        marks = os.environ.get("N275_MARKS")
        if marks:
            open(os.path.join(marks, RUN), "w").close()
            other = os.path.join(marks, "floor" if RUN == "venv" else "venv")
            deadline = time.monotonic() + 15
            while not os.path.exists(other):
                self.assertLess(time.monotonic(), deadline,
                                "the %s run: the other run never started" % RUN)
                time.sleep(0.05)
"""

WRAPPER = """#!/bin/sh
N275_RUN=%(name)s
export N275_RUN
"%(python)s" "$@"
code=$?
exit %(exit)s
"""


class Parallel(Gate):

    def setUp(self):
        super().setUp()
        self.write(os.path.join("tests", "test_meet.py"), MEET)
        self.commit("meet")
        self.bin = tempfile.mkdtemp(prefix="decisions-n275-bin-")
        self.addCleanup(shutil.rmtree, self.bin, True)
        self.marks = tempfile.mkdtemp(prefix="decisions-n275-marks-")
        self.addCleanup(shutil.rmtree, self.marks, True)

    def wrapper(self, name, exit=None):
        path = os.path.join(self.bin, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(WRAPPER % {"name": name, "python": sys.executable,
                                    "exit": "$code" if exit is None else exit})
        os.chmod(path, stat.S_IRWXU)
        return path

    def run_test(self, venv_exit=None, floor_exit=None, floor=None, meet=False):
        """`make test`, stdout and stderr in one log as a gate job keeps it."""
        if floor is None:
            floor = self.wrapper("floor", floor_exit)
        env = dict(os.environ, N275_MARKS=self.marks) if meet else dict(os.environ)
        return subprocess.run(["make", "--no-print-directory", "PY=" + self.wrapper("venv", venv_exit),
                               "FLOOR=" + floor, "test"], cwd=self.root, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, timeout=120, env=env)

    def assertExit(self, run, code):
        if code == 0:
            self.assertEqual(run.returncode, 0, run.stdout)
        else:
            self.assertEqual(run.returncode, 2, run.stdout)
            self.assertRegex(run.stdout, r"make: \*\*\* \[test\] Error %d\n" % code)

    def assertOrder(self, log, *lines):
        """Each of `lines` is in `log` once, in this order."""
        at = []
        for line in lines:
            self.assertEqual(log.count(line), 1, "%r in:\n%s" % (line, log))
            at.append(log.index(line))
        self.assertEqual(at, sorted(at), log)


class R1Parallel(Parallel):
    """R1: both runs start before either ends; the log prints the venv run whole, then the floor's."""

    def test_r1_both_runs_start_before_either_ends(self):
        run = self.run_test(meet=True)
        self.assertExit(run, 0)
        self.assertEqual(sorted(os.listdir(self.marks)), ["floor", "venv"])

    def test_r1_the_log_prints_the_venv_run_then_the_floor_run(self):
        floor = os.path.join(self.bin, "floor")
        run = self.run_test(meet=True)
        self.assertExit(run, 0)
        self.assertOrder(run.stdout, "test: tests/run.py at %s\n" % self.git("rev-parse", "HEAD"),
                         "suite: the venv run, stderr\n", "suite: the venv run, stdout\n",
                         "test: the floor, %s, tests/test_bounded.py excepted\n" % floor,
                         "suite: the floor run, stderr\n", "suite: the floor run, stdout\n")
        venv, _, floor_part = run.stdout.partition("test: the floor, ")
        self.assertEqual(len(re.findall(r"^skips: 0 allowed$", venv, re.M)), 1, run.stdout)
        self.assertEqual(len(re.findall(r"^skips: 0 allowed$", floor_part, re.M)), 1, run.stdout)


class R2Exit(Parallel):
    """R2: the exit is the venv run's when it is not 0, else the floor run's; a missing floor
    prints its line after the venv run and exits 2 when the venv run passed."""

    def test_r2_a_failing_venv_run_gives_its_own_code_and_the_floor_still_prints(self):
        run = self.run_test(venv_exit=3)
        self.assertExit(run, 3)
        self.assertOrder(run.stdout, "suite: the venv run, stdout\n",
                         "test: the floor, %s, tests/test_bounded.py excepted\n"
                         % os.path.join(self.bin, "floor"), "suite: the floor run, stdout\n")

    def test_r2_a_failing_floor_run_after_a_green_venv_run_gives_the_floors_code(self):
        self.assertExit(self.run_test(floor_exit=4), 4)

    def test_r2_when_both_fail_the_venv_runs_code_wins(self):
        self.assertExit(self.run_test(venv_exit=3, floor_exit=4), 3)

    def test_r2_both_green_is_0(self):
        self.assertExit(self.run_test(), 0)

    def test_r2_a_missing_floor_after_a_green_venv_run_is_2(self):
        absent = os.path.join(self.bin, "absent")
        run = self.run_test(floor=absent)
        self.assertExit(run, 2)
        self.assertOrder(run.stdout, "suite: the venv run, stdout\n", "skips: 0 allowed\n",
                         "test: the floor unrun, no %s\n" % absent)
        self.assertNotIn("test: the floor, ", run.stdout)

    def test_r2_a_missing_floor_after_a_failing_venv_run_prints_its_line_and_gives_the_venvs_code(self):
        absent = os.path.join(self.bin, "absent")
        run = self.run_test(venv_exit=3, floor=absent)
        self.assertExit(run, 3)
        self.assertOrder(run.stdout, "suite: the venv run, stdout\n",
                         "test: the floor unrun, no %s\n" % absent)


BOUNDED = """import os
import unittest


class Bounded(unittest.TestCase):

    def test_venv_only(self):
        run = os.environ.get("N275_RUN", "venv")
        print("bounded: the %s run" % run)
        self.assertEqual(run, "venv")
"""


class R3Fixture(Parallel):
    """R3: the module runs the recipe on a temp copy with a fake floor; the floor run
    still takes FLOOR_TESTS, each module but tests/test_bounded.py."""

    def test_r3_the_fake_floor_meets_the_venv_run_and_skips_test_bounded(self):
        self.write(os.path.join("tests", "test_bounded.py"), BOUNDED)
        self.commit("bounded")
        run = self.run_test(meet=True)
        self.assertExit(run, 0)
        self.assertEqual(sorted(os.listdir(self.marks)), ["floor", "venv"])
        venv, line, floor = run.stdout.partition(
            "test: the floor, %s, tests/test_bounded.py excepted\n" % os.path.join(self.bin, "floor"))
        self.assertTrue(line, run.stdout)
        self.assertIn("bounded: the venv run\n", venv)
        self.assertNotIn("bounded:", floor)
        self.assertIn("suite: the floor run, stdout\n", floor)
        # the runs' output files stay in the recipe's temp folder, outside the tree
        left = [line for line in self.git("status", "--porcelain").splitlines()
                if "__pycache__" not in line]
        self.assertEqual(left, [])


HANG = """import os
import sys
import time
import unittest

RUN = os.environ.get("N275_RUN", "venv")


class Hang(unittest.TestCase):

    def test_hang(self):
        sys.stderr.write("suite: the %s run, test_hang is running\\n" % RUN)
        sys.stderr.flush()
        name = "%s-%d-%d" % (RUN, os.getpid(), os.getppid())
        open(os.path.join(os.environ["N275_PIDS"], name), "w").close()
        time.sleep(40)
"""

# The run as the recipe starts it: exec, so the run's pid is the recipe's $!.
EXEC = """#!/bin/sh
N275_RUN=%(name)s
export N275_RUN
exec "%(python)s" "$@"
"""


class Hung(Parallel):
    """Both runs hang in tests/test_hang.py until a signal ends the recipe."""

    def setUp(self):
        super().setUp()
        self.write(os.path.join("tests", "test_hang.py"), HANG)
        self.commit("hang")
        self.pids = tempfile.mkdtemp(prefix="decisions-n275-pids-")
        self.addCleanup(shutil.rmtree, self.pids, True)
        self.addCleanup(self.reap)

    def execer(self, name):
        path = os.path.join(self.bin, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(EXEC % {"name": name, "python": sys.executable})
        os.chmod(path, stat.S_IRWXU)
        return path

    def start(self, wall=None):
        """`make test` in its own process group; returns once both runs hang."""
        argv = ["make", "--no-print-directory", "PY=" + self.execer("venv"),
                "FLOOR=" + self.execer("floor"), "test"]
        env = dict(os.environ, N275_PIDS=self.pids)
        if wall:
            argv = [sys.executable, os.path.join(REPO, "scripts", "bounded"), "--wall", str(wall),
                    "--"] + argv
            env["BOUNDED_GRACE"] = "2"
        proc = subprocess.Popen(argv, cwd=self.root, env=env, start_new_session=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(self.kill_group, proc)
        deadline = time.monotonic() + 30
        while len(os.listdir(self.pids)) < 2 and proc.poll() is None:
            self.assertLess(time.monotonic(), deadline, "the runs never started")
            time.sleep(0.05)
        return proc

    def kill_group(self, proc):
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        proc.communicate()

    def runs(self):
        """{run: (pid, the recipe shell's pid)} from the pid files."""
        found = {}
        for name in os.listdir(self.pids):
            run, pid, ppid = name.split("-")
            found[run] = (int(pid), int(ppid))
        return found

    def alive(self):
        """The runs still alive scaled(scaled(3)) s after make ended at most."""
        deadline = time.monotonic() + scaled(scaled(3))
        while True:
            left = []
            for run, (pid, _) in sorted(self.runs().items()):
                try:
                    os.kill(pid, 0)
                    left.append(run)
                except ProcessLookupError:
                    pass
            if not left or time.monotonic() > deadline:
                return left
            time.sleep(0.05)

    def reap(self):
        for pid, _ in self.runs().values():
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def finish(self, proc):
        out, _ = proc.communicate(timeout=30)
        return out


class B1Signals(Hung):
    """B1: once both runs start, INT, TERM or HUP ends both runs, and the recipe exits
    130, 143 or 129."""

    def test_b1_int_to_the_group_leaves_no_run(self):
        proc = self.start()
        self.assertEqual(sorted(self.runs()), ["floor", "venv"])
        os.killpg(proc.pid, signal.SIGINT)
        out = self.finish(proc)
        self.assertEqual(self.alive(), [], out)

    def test_b1_term_to_make_alone_leaves_no_run(self):
        proc = self.start()
        os.kill(proc.pid, signal.SIGTERM)
        out = self.finish(proc)
        self.assertEqual(self.alive(), [], out)

    def test_b1_each_signal_to_the_recipe_gives_its_exit(self):
        for sig, code in ((signal.SIGINT, 130), (signal.SIGTERM, 143), (signal.SIGHUP, 129)):
            with self.subTest(signal=sig):
                self.reap()
                for name in os.listdir(self.pids):
                    os.remove(os.path.join(self.pids, name))
                proc = self.start()
                shells = {ppid for _, ppid in self.runs().values()}
                self.assertEqual(len(shells), 1, self.runs())
                os.kill(shells.pop(), sig)
                out = self.finish(proc)
                self.assertEqual(proc.returncode, 2, out)
                self.assertIn("make: *** [test] Error %d\n" % code, out)
                self.assertEqual(self.alive(), [], out)


class N1Partial(Hung):
    """N1: a signal or an early exit prints what each run wrote so far, the venv run first."""

    def assertPartial(self, out):
        self.assertOrder(out, "suite: the venv run, test_hang is running\n",
                         "test: the floor, %s, tests/test_bounded.py excepted\n"
                         % os.path.join(self.bin, "floor"),
                         "suite: the floor run, test_hang is running\n")

    def test_n1_the_wall_leaves_each_runs_output_in_the_log(self):
        if sys.version_info >= (3, 11):
            proc = self.start(wall=scaled(4))
        else:
            # scripts/bounded needs 3.11 (Popen's process_group), as test_bounded's floor
            # exception says; on the floor the wall's TERM to the group is sent here
            proc = self.start()
            os.killpg(proc.pid, signal.SIGTERM)
        self.assertPartial(self.finish(proc))

    def test_n1_int_to_the_group_leaves_each_runs_output_in_the_log(self):
        proc = self.start()
        os.killpg(proc.pid, signal.SIGINT)
        self.assertPartial(self.finish(proc))
