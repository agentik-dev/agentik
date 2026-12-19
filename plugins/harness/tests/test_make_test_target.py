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

ROOT = Path(__file__).resolve().parents[1]
# Seconds. How long a made-up suite waits for the other one's file, and how long a test waits for
# a process to start or to go: bounds for a loaded machine, spent only where the target is wrong.
MEET = 30
BOUND = 90

SUITE = '''import os
import sys
import time
import unittest

RUN = os.environ["MADE_UP_RUN"]
PLACE = os.environ["MADE_UP_PLACE"]
OTHER = {"dev": "floor", "floor": "dev"}[RUN]


def say(word):
    sys.stderr.write("%s %s\\n" % (RUN, word))
    sys.stderr.flush()


class MadeUp(unittest.TestCase):
    def test_the_run(self):
        say("first line")
        with open(os.path.join(PLACE, RUN + ".tmp"), "w") as fh:
            fh.write(str(os.getpid()))
        os.rename(os.path.join(PLACE, RUN + ".tmp"), os.path.join(PLACE, RUN))
        if os.environ.get("MADE_UP_HOLD"):
            time.sleep(600)
        if os.environ.get("MADE_UP_ALONE") != RUN:
            limit = time.monotonic() + float(os.environ["MADE_UP_MEET"])
            while not os.path.exists(os.path.join(PLACE, OTHER)):
                self.assertLess(time.monotonic(), limit, "%s never met the other run" % RUN)
                time.sleep(0.02)
        say("second line")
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

    def start(self, floor=None, **made_up):
        """The target, in a process group of its own, its stdout and stderr in two files. The
        environment is built here, so a `make` this suite runs under passes it nothing."""
        env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": self.tmp, "TMPDIR": self.spool,
               "PYTHONDONTWRITEBYTECODE": "1", "MADE_UP_PLACE": self.place,
               "MADE_UP_MEET": str(MEET)}
        env.update({"MADE_UP_" + key.upper(): value for key, value in made_up.items()})
        with open(os.path.join(self.tmp, "out"), "wb") as out, \
                open(os.path.join(self.tmp, "err"), "wb") as err:
            # A shell starts a background job with SIGINT ignored, and this suite is one under the
            # target it tests: the default is put back, as a terminal's `make` has it.
            p = subprocess.Popen(
                ["make", "test", "PY=" + self.dev, "FLOOR=" + (floor or self.floor)],
                cwd=self.copy, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                start_new_session=True,
                preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
        self.addCleanup(self.end, p)
        return p

    def end(self, p):
        """Whatever a failing test left of the group it started is killed."""
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        p.wait()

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
        env = dict(os.environ, HOME=self.tmp, TMPDIR=self.spool, MADE_UP_PLACE=self.place,
                   MADE_UP_MEET=str(MEET), PYTHONDONTWRITEBYTECODE="1")
        for name in ("MAKEFLAGS", "MFLAGS", "MAKELEVEL"):
            env.pop(name, None)
        p = subprocess.run(["make", "test", "PY=" + self.dev, "FLOOR=" + self.floor],
                           cwd=self.copy, env=env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=BOUND + MEET)
        text = p.stdout.decode("utf-8")
        self.assertEqual(p.returncode, 0, text)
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
                for name in os.listdir(self.place):
                    os.unlink(os.path.join(self.place, name))
                rc, out, err = self.run_target(red=red)
                self.assertNotEqual(rc, 0, out + err)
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

    def test_a_missing_floor_is_red_and_named(self):
        missing = os.path.join(self.tmp, "no-such-python")
        rc, out, err = self.run_target(floor=missing, alone="dev")
        self.assertNotEqual(rc, 0, out + err)
        self.assertIn("dev last line", err)
        lines = self.named(err)
        self.assertEqual(len(lines), 1, err)
        self.assertIn(missing, lines[0])
        self.assertNotIn(self.dev, lines[0])

    def stopped(self, stop):
        """The target with both suites held in their test, ended by `stop(make)`: no process of
        its group, and no file in its TMPDIR, is left."""
        for name in os.listdir(self.place):
            os.unlink(os.path.join(self.place, name))
        p = self.start(hold="1")
        paths = [os.path.join(self.place, run) for run in ("dev", "floor")]
        self.until(lambda: all(map(os.path.exists, paths)), "the two runs never overlapped")
        stop(p)
        self.assertNotEqual(p.wait(timeout=BOUND), 0)

        def gone():
            try:
                os.killpg(p.pid, 0)
            except ProcessLookupError:
                return True
            except PermissionError:  # only a zombie not yet reaped is left
                return False
            return False
        self.until(gone, "a process of the target outlived the stop")
        self.assertEqual(os.listdir(self.spool), [])

    def test_a_stop_leaves_no_process(self):
        # `bounded`'s limit is a TERM to the group and a Ctrl-C an INT to it; a plain `kill` of
        # make reaches the recipe's shell alone.
        for name, stop in (
                ("TERM to the group", lambda p: os.killpg(p.pid, signal.SIGTERM)),
                ("INT to the group", lambda p: os.killpg(p.pid, signal.SIGINT)),
                ("TERM to make alone", lambda p: os.kill(p.pid, signal.SIGTERM))):
            with self.subTest(stop=name):
                self.stopped(stop)


if __name__ == "__main__":
    unittest.main()
