"""The Makefile's `test` target: the two unit suites, side by side.

Each test runs the real target in a temporary copy of the folder whose suite is made up, so a
change to the recipe is what turns these red. PY and FLOOR are two launchers of this interpreter
that name their run to the suite, `dev` and `floor`.
"""
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from tests._timing import scaled

ROOT = Path(__file__).resolve().parents[1]
# Seconds. How long a made-up suite waits for the other one's file, and how long a test waits for
# a process to start or to go: bounds for a loaded machine, spent only where the target is wrong.
MEET = 30
BOUND = scaled(90)
# Stops in the recipe's first milliseconds: how many, and the latest, in seconds.
STOPS = 100
LATEST = 0.03
# The inner target runs in a group of its own, which a cut of this suite does not reach. So all
# that is held in it watches the process of the test that started it, and ends once that is gone.
WATCH = 'while kill -0 "$MADE_UP_OWNER" 2>/dev/null; do sleep 1; done'
# A test process that holds the target up until it is killed, or until its stdin ends.
HOLDER = '''import sys
from tests.test_make_test_target import MakeTestTarget
held = MakeTestTarget("hold")
held.setUp()
try:
    print(held.hold().pid, flush=True)
    sys.stdin.read()
finally:
    held.doCleanups()
'''

SUITE = '''import os
import subprocess
import sys
import time
import unittest

RUN = os.environ["MADE_UP_RUN"]
PLACE = os.environ["MADE_UP_PLACE"]
OTHER = {"dev": "floor", "floor": "dev"}[RUN]


def owned():
    """True while the test process that started the target is there."""
    try:
        os.kill(int(os.environ["MADE_UP_OWNER"]), 0)
    except ProcessLookupError:
        return False
    return True


def say(word):
    sys.stderr.write("%s %s\\n" % (RUN, word))
    sys.stderr.flush()


class MadeUp(unittest.TestCase):
    def test_the_run(self):
        say("first line")
        if os.environ.get("MADE_UP_CHILD"):
            subprocess.Popen(["/bin/sh", "-c", os.environ["MADE_UP_CHILD"]])
        with open(os.path.join(PLACE, RUN + ".tmp"), "w") as fh:
            fh.write(str(os.getpid()))
        os.rename(os.path.join(PLACE, RUN + ".tmp"), os.path.join(PLACE, RUN))
        if os.environ.get("MADE_UP_HOLD"):
            while owned():
                time.sleep(0.1)
            self.fail("the test that started this run is gone")
        if os.environ.get("MADE_UP_ALONE") != RUN:
            limit = time.monotonic() + float(os.environ["MADE_UP_MEET"])
            while not os.path.exists(os.path.join(PLACE, OTHER)):
                self.assertLess(time.monotonic(), limit, "%s never met the other run" % RUN)
                self.assertTrue(owned(), "the test that started this run is gone")
                time.sleep(0.02)
        say("second line")
        if os.environ.get("MADE_UP_OVERWRITE") == RUN:
            for name in os.listdir("dist"):
                if name.endswith(".done"):
                    with open(os.path.join("dist", name), "w") as fh:
                        fh.write("green\\n")
        self.assertNotIn(RUN, os.environ.get("MADE_UP_RED", "").split(","), "%s is red" % RUN)
        say("last line")
'''


class MakeTestTarget(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="make-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.copy = os.path.join(self.tmp, "copy")
        self.place = os.path.join(self.tmp, "place")
        self.spool = os.path.join(self.tmp, "spool")
        for folder in (os.path.join(self.copy, "tests"), os.path.join(self.copy, "plugin", "lib"),
                       self.place, self.spool):
            os.makedirs(folder)
        shutil.copy(str(ROOT / "Makefile"), self.copy)
        self.write(os.path.join(self.copy, "tests", "__init__.py"), "")
        self.write(os.path.join(self.copy, "tests", "test_made_up.py"), SUITE)
        self.dev, self.floor = self.launcher("dev"), self.launcher("floor")

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def launcher(self, run):
        path = os.path.join(self.tmp, run + "-python")
        self.write(path, '#!/bin/sh\nMADE_UP_RUN=%s exec "%s" "$@"\n' % (run, sys.executable))
        os.chmod(path, 0o755)
        return path

    def start(self, floor=None, command=("make", "test"), one_log=False, **made_up):
        """The target, in a process group of its own, its stdout and stderr in two files, or in
        one. The environment is built here, so a `make` this suite runs under passes it nothing."""
        env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": self.tmp, "TMPDIR": self.spool,
               "PYTHONDONTWRITEBYTECODE": "1", "MADE_UP_PLACE": self.place,
               "MADE_UP_MEET": str(MEET), "MADE_UP_OWNER": str(os.getpid())}
        env.update({"MADE_UP_" + key.upper(): value for key, value in made_up.items()})
        with open(os.path.join(self.tmp, "out"), "wb") as out, \
                open(os.path.join(self.tmp, "err"), "wb") as err:
            # A shell starts a background job with SIGINT ignored, and this suite is one under the
            # target it tests: the default is put back, as a terminal's `make` has it.
            p = subprocess.Popen(
                list(command) + ["PY=" + self.dev, "FLOOR=" + (floor or self.floor)],
                cwd=self.copy, env=env, stdin=subprocess.DEVNULL, stdout=out,
                stderr=subprocess.STDOUT if one_log else err,
                start_new_session=True,
                preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
        self.addCleanup(self.end, p)
        return p

    def end(self, p):
        """Whatever a failing test left of the group it started is killed."""
        self.kill_group(p.pid)
        p.wait()

    def kill_group(self, pgid):
        try:
            os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    def said(self, name):
        with open(os.path.join(self.tmp, name), encoding="utf-8") as fh:
            return fh.read()

    def run_target(self, **how):
        rc = self.start(**how).wait(timeout=BOUND + MEET)
        return rc, self.said("out"), self.said("err")

    def until(self, what, why):
        limit = time.monotonic() + BOUND
        while not what():
            self.assertLess(time.monotonic(), limit, why)
            time.sleep(0.02)

    def named(self, err):
        """The target's own lines on stderr, the ones that name a red run."""
        return [line for line in err.splitlines() if line.startswith("test: ")]

    def test_both_green_is_0_and_the_two_runs_overlap(self):
        # Each run waits for a file the other writes, so one after the other can not be green.
        rc, out, err = self.run_target()
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.named(err), [])
        self.assertEqual((out + err).count("Ran 1 test in"), 2)
        self.assertEqual(os.listdir(self.spool), [])

    def test_each_run_is_printed_whole_under_its_own_command_line(self):
        rc, out, err = self.run_target()
        self.assertEqual(rc, 0, out + err)
        words = ["first line", "second line", "last line"]
        lines = [line for line in out.splitlines() if line.startswith("floor ")]
        self.assertEqual(lines, ["floor " + w for w in words])
        lines = [line for line in err.splitlines() if line.startswith("dev ")]
        self.assertEqual(lines, ["dev " + w for w in words])
        commands = [line for line in out.splitlines() if line.startswith("PYTHONPATH=plugin/lib ")]
        self.assertEqual(commands, ["PYTHONPATH=plugin/lib %s -m unittest discover -s tests -t ."
                                    % python for python in (self.dev, self.floor)])

    def test_one_log_holds_the_two_runs_one_after_the_other(self):
        # A gate job's log: both streams in one file.
        rc, text, _ = self.run_target(one_log=True)
        self.assertEqual(rc, 0, text)
        seen = [line for line in text.splitlines()
                if line.split(" ")[0] in ("dev", "floor", "PYTHONPATH=plugin/lib", "Ran", "OK")]
        self.assertEqual([line.split(" ")[0] for line in seen],
                         ["PYTHONPATH=plugin/lib", "dev", "dev", "dev", "Ran", "OK",
                          "PYTHONPATH=plugin/lib", "floor", "floor", "floor", "Ran", "OK"], text)

    def test_a_red_run_is_red_and_named_and_the_other_still_finishes(self):
        for red, named, unnamed in (("dev", [self.dev], [self.floor]),
                                    ("floor", [self.floor], [self.dev]),
                                    ("dev,floor", [self.dev, self.floor], [])):
            with self.subTest(red=red):
                self.clear()
                rc, out, err = self.run_target(red=red)
                self.assertEqual(rc, 2, out + err)
                self.assertEqual((out + err).count("Ran 1 test in"), 2, out + err)
                self.assertIn("dev second line", err)
                self.assertIn("floor second line", out)
                lines = self.named(err)
                self.assertEqual(len(lines), 1, err)
                for python in named:
                    self.assertIn(python, lines[0])
                for python in unnamed:
                    self.assertNotIn(python, lines[0])
                self.assertEqual(os.listdir(self.spool), [])

    def red_under_green_files(self, red):
        """A red run in whose tree another run, a green one, wrote its DONE files meanwhile. The red
        suite writes them itself before it fails, so nothing here depends on a race."""
        rc, out, err = self.run_target(red=red, overwrite=red)
        done = [path.read_text() for path in Path(self.copy, "dist").glob("*.done")]
        self.assertEqual(done, ["green\n"] * 2, "the files were not both green at the end")
        self.assertEqual(rc, 2, out + err)
        self.assertIn("%s is red" % red, out + err)
        lines = self.named(err)
        self.assertEqual(len(lines), 1, err)
        self.assertIn("another run wrote in this tree", lines[0])

    def test_a_red_dev_run_is_red_where_another_run_wrote_green(self):
        self.red_under_green_files("dev")

    def test_a_red_floor_run_is_red_where_another_run_wrote_green(self):
        self.red_under_green_files("floor")

    def test_a_missing_floor_is_red_and_named(self):
        missing = os.path.join(self.tmp, "no-such-python")
        rc, out, err = self.run_target(floor=missing, alone="dev")
        self.assertEqual(rc, 2, out + err)
        self.assertIn("dev last line", err)
        lines = self.named(err)
        self.assertEqual(len(lines), 1, err)
        self.assertIn(missing, lines[0])
        self.assertNotIn(self.dev, lines[0])

    def test_the_options_and_the_jobs_of_a_make_above_change_nothing(self):
        # The target alone under each option, then as a job of a `make -j4`, whose job server and
        # MAKEFLAGS its own two jobs do not take: make would warn of that in the log.
        self.write(os.path.join(self.tmp, "above.mk"),
                   "above:\n\t+@$(MAKE) test PY='$(PY)' FLOOR='$(FLOOR)'\n")
        above = ("make", "-j4", "-f", os.path.join(self.tmp, "above.mk"), "above")
        for command in (("make", "-k", "test"), ("make", "-j4", "test"), ("make", "-s", "test"),
                        above):
            for red, want in (("", 0), ("floor", 2)):
                with self.subTest(command=command[1:], red=red):
                    self.clear()
                    rc, out, err = self.run_target(command=command, red=red)
                    self.assertEqual(rc, want, out + err)
                    self.assertEqual((out + err).count("Ran 1 test in"), 2, out + err)
                    self.assertEqual(len(self.named(err)), 1 if red else 0, err)
                    self.assertNotIn("warning", out + err)
        self.clear()
        rc, out, err = self.run_target(command=("make", "-n", "test"))
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(os.listdir(self.place), [], "make -n ran a suite")

    def clear(self):
        for name in os.listdir(self.place):
            os.unlink(os.path.join(self.place, name))

    def hold(self, **made_up):
        """The target, once both suites are held in their test."""
        self.clear()
        p = self.start(hold="1", **made_up)
        paths = [os.path.join(self.place, run) for run in ("dev", "floor")]
        self.until(lambda: all(map(os.path.exists, paths)), "the two runs never overlapped")
        return p

    def until_gone(self, pgid, why):
        def gone():
            try:
                os.killpg(pgid, 0)
            except ProcessLookupError:
                return True
            except PermissionError:  # only a zombie not yet reaped is left
                return False
            return False
        self.until(gone, why)

    def test_a_stop_leaves_no_process(self):
        # `bounded`'s limit is a TERM to the group and a Ctrl-C an INT to it, and each reaches the
        # processes that the tests started too. A plain `kill` of make reaches make alone.
        for name, child, stop in (
                ("TERM to the group", WATCH, lambda p: os.killpg(p.pid, signal.SIGTERM)),
                ("INT to the group", WATCH, lambda p: os.killpg(p.pid, signal.SIGINT)),
                ("TERM to make alone", "", lambda p: os.kill(p.pid, signal.SIGTERM))):
            with self.subTest(stop=name):
                p = self.hold(child=child)
                stop(p)
                self.assertNotEqual(p.wait(timeout=BOUND), 0)
                self.until_gone(p.pid, "a process of the target outlived the stop")
                self.assertEqual(os.listdir(self.spool), [])

    def test_a_stop_while_the_target_starts_leaves_no_process(self):
        for path in (self.dev, self.floor):
            self.write(path, "#!/bin/sh\n%s\n" % WATCH)
        for n in range(STOPS):
            delay = LATEST * n / STOPS
            p = self.start()
            time.sleep(delay)
            os.killpg(p.pid, signal.SIGTERM)
            try:
                rc = p.wait(timeout=BOUND)
            except subprocess.TimeoutExpired:
                self.fail("stop %d, %.1f ms after the start: make did not end" % (n, delay * 1000))
            self.assertNotEqual(rc, 0)
            self.until_gone(p.pid, "stop %d, %.1f ms after the start, left a process"
                            % (n, delay * 1000))

    def test_the_target_ends_with_the_test_process_that_started_it(self):
        # A cut of this suite ends its process with no cleanup run, and does not reach the inner
        # target: here a test process that holds one up is killed outright.
        holder = subprocess.Popen([sys.executable, "-c", HOLDER], cwd=str(ROOT),
                                  env=dict(os.environ, TMPDIR=self.spool),
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(holder.stdout.close)
        self.addCleanup(holder.wait)
        self.addCleanup(holder.stdin.close)
        pgid = int(holder.stdout.readline() or 0)
        self.assertGreater(pgid, 1, "the holder never had the target up")
        os.killpg(pgid, 0)
        self.addCleanup(self.kill_group, pgid)
        holder.kill()
        holder.wait()
        self.until_gone(pgid, "the target outlived the test process that started it")


if __name__ == "__main__":
    unittest.main()
