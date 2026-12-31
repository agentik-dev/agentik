"""The Makefile's `test` rule: the suite under two Pythons at once, or in turn on one CPU.

Each test runs the real rule in a temporary copy whose suite is made up. PY and FLOOR are two
launchers of this interpreter that tell the suite which of the two it is, `live` or `held`.
"""
import contextlib
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from tests._timing import scaled

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The rule's two variables: the Python whose output is shown as it comes, then the held one.
LIVE, HELD = "PY", "FLOOR"
# Seconds: bounds for a loaded machine, spent only where the rule is wrong.
MEET = 30
BOUND = scaled(90)
# Stops while the rule starts: how many, and the latest, in seconds.
STOPS = 9
LATEST = 0.18
# The rule runs in a process group of its own, which a stop of this suite does not reach, so all
# that holds in it ends once the process of the test that started it is gone.
WATCH = 'while kill -0 "$MADE_UP_OWNER" 2>/dev/null; do sleep 0.2; done'

SUITE = '''import os, signal, subprocess, sys, tempfile, time, unittest

RUN, PLACE = os.environ["MADE_UP_RUN"], os.environ["MADE_UP_PLACE"]
OTHER = {"live": "held", "held": "live"}[RUN]


def note(word):
    with open(os.path.join(PLACE, RUN + word), "w") as fh:
        fh.write(tempfile.gettempdir())


def wait(name):
    limit = time.monotonic() + float(os.environ["MADE_UP_MEET"])
    while not os.path.exists(os.path.join(PLACE, name)):
        os.kill(int(os.environ["MADE_UP_OWNER"]), 0)
        if name != "never" and time.monotonic() > limit:
            raise AssertionError("%s never saw %s" % (RUN, name))
        time.sleep(0.02)


class MadeUp(unittest.TestCase):
    def test_the_run(self):
        time.sleep(float(os.environ.get("MADE_UP_LATE", "0")))
        if RUN == os.environ.get("MADE_UP_DEAF"):
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        print(RUN, "first", file=sys.stderr, flush=True)
        shut = os.path.join(tempfile.mkdtemp(), "shut")
        os.makedirs(os.path.join(shut, "in"))
        os.chmod(shut, 0)
        if os.environ.get("MADE_UP_CHILD"):
            subprocess.Popen(["/bin/sh", "-c", os.environ["MADE_UP_CHILD"]])
        note(".began")
        wait(os.environ.get("MADE_UP_WAIT_" + RUN.upper(), RUN + ".began"))
        note(".done")
        print(RUN, "last", file=sys.stderr, flush=True)
        self.assertNotIn(RUN, os.environ.get("MADE_UP_RED", ""), RUN + " is red")
'''


class BuildInstructions(unittest.TestCase):
    def test_missing_python_targets_exist(self):
        with open(os.path.join(ROOT, "Makefile"), encoding="utf-8") as fh:
            rules = fh.read()
        messages = [line for line in rules.splitlines() if "minimum-Python check" in line]
        expected = ("test", "acceptance")
        self.assertEqual(len(messages), len(expected))
        for rule, message in zip(expected, messages):
            with self.subTest(rule=rule):
                targets = re.findall(r"\bmake ([\w-]+)", message)
                for target in targets:
                    self.assertRegex(rules, rf"(?m)^{re.escape(target)}:")
                self.assertEqual(targets, [rule])
                self.assertIn(f"make {rule} FLOOR=/path/to/python3.9", message)


class SideBySide(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="side-by-side-"))
        self.addCleanup(self.clear, self.tmp)
        self.copy, self.place, self.spool = (os.path.join(self.tmp, name)
                                             for name in ("copy", "place", "spool"))
        for folder in (os.path.join(self.copy, "tests"), self.place, self.spool):
            os.makedirs(folder)
        shutil.copy(os.path.join(ROOT, "Makefile"), self.copy)
        self.write(os.path.join(self.copy, "tests", "__init__.py"), "")
        self.write(os.path.join(self.copy, "tests", "test_made_up.py"), SUITE)
        self.python = {run: self.launcher(run) for run in ("live", "held")}

    def clear(self, top):
        """`top` goes, the folders that a made-up suite shut included."""
        for path, folders, _ in os.walk(top):
            for name in folders:
                os.chmod(os.path.join(path, name), 0o700)
        shutil.rmtree(top)

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def launcher(self, run):
        path = os.path.join(self.tmp, run + "-python")
        self.write(path, '#!/bin/sh\nMADE_UP_RUN=%s exec "%s" "$@"\n' % (run, sys.executable))
        os.chmod(path, 0o755)
        return path

    def start(self, cpus=None, live=None, held=None, out=None, **made_up):
        """The rule in a process group of its own, both streams in one file as a gate's log has
        them, or stdout in `out`. The environment is built here: a `make` this suite runs under
        passes it nothing."""
        for name in os.listdir(self.place):
            os.unlink(os.path.join(self.place, name))
        env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": self.tmp, "TMPDIR": self.spool,
               "MADE_UP_PLACE": self.place, "MADE_UP_MEET": str(MEET),
               "MADE_UP_OWNER": str(os.getpid())}
        if cpus is not None:
            env["AGENTIK_CPUS"] = cpus
        env.update({"MADE_UP_" + key.upper(): value for key, value in made_up.items()})
        words = ["make", "test", "%s=%s" % (LIVE, live or self.python["live"]),
                 "%s=%s" % (HELD, self.python["held"] if held is None else held)]
        with open(os.path.join(self.tmp, "log"), "wb") as log:
            p = subprocess.Popen(
                words, cwd=self.copy, env=env, stdin=subprocess.DEVNULL,
                stdout=log if out is None else out, stderr=log, start_new_session=True,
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

    def run_rule(self, **how):
        rc = self.start(**how).wait(timeout=BOUND + 2 * MEET)
        with open(os.path.join(self.tmp, "log"), encoding="utf-8") as fh:
            return rc, fh.read()

    def noted(self, name):
        with open(os.path.join(self.place, name)) as fh:
            return fh.read()

    def until(self, what, why):
        limit = time.monotonic() + BOUND
        while not what():
            self.assertLess(time.monotonic(), limit, why)
            time.sleep(0.02)

    def words(self, log):
        """What the two suites said, in the order of the log."""
        return [line for line in log.splitlines()
                if line in ("live first", "live last", "held first", "held last")]

    def test_the_two_runs_overlap_and_a_green_one_is_0(self):
        # Each waits for the other to begin, so one after the other can not be green.
        for cpus in (None, "", "4"):
            with self.subTest(cpus=cpus):
                rc, log = self.run_rule(cpus=cpus, wait_live="held.began", wait_held="live.began")
                self.assertEqual(rc, 0, log)
                self.assertEqual(log.count("Ran 1 test in"), 2, log)

    def test_each_run_has_a_temporary_folder_of_its_own_and_none_is_left(self):
        rc, log = self.run_rule()
        self.assertEqual(rc, 0, log)
        live, held = self.noted("live.began"), self.noted("held.began")
        self.assertNotEqual(live, held)
        for folder in (live, held):
            self.assertEqual(os.path.commonpath([self.spool, folder]), self.spool)
            self.assertNotEqual(folder, self.spool)
        self.assertEqual(os.listdir(self.spool), [])

    def test_no_run_writes_bytecode_or_a_report_into_the_checkout(self):
        for cpus in ("1", "2"):
            with self.subTest(cpus=cpus):
                rc, log = self.run_rule(cpus=cpus)
                self.assertEqual(rc, 0, log)
                self.assertEqual(sorted(os.listdir(self.copy)), ["Makefile", "tests"])
                self.assertEqual(sorted(os.listdir(os.path.join(self.copy, "tests"))),
                                 ["__init__.py", "test_made_up.py"])

    def test_a_red_run_is_red_and_named_and_its_output_is_whole(self):
        # Whichever ends last: that run waits for the other one's end.
        for red in ("live", "held", "live held"):
            for last, first in (("live", "held"), ("held", "live")):
                with self.subTest(red=red, last=last):
                    rc, log = self.run_rule(red=red, **{"wait_" + last: first + ".done"})
                    self.assertEqual(rc, 2, log)
                    self.assertEqual(self.words(log),
                                     ["live first", "live last", "held first", "held last"], log)
                    ends = log.split("Ran 1 test in")
                    self.assertEqual(len(ends), 3, log)
                    self.assertNotIn("held is red", ends[0])
                    self.assertNotIn("live is red", ends[1])
                    named = [line for line in log.splitlines() if "the suite is red" in line]
                    self.assertEqual(len(named), len(red.split()), log)
                    for run, line in zip(red.split(), named):
                        self.assertIn(run + " is red", log)
                        self.assertIn(self.python[run], line)
                    self.assertEqual(os.listdir(self.spool), [])

    def test_a_run_killed_outright_is_red(self):
        for run in ("live", "held"):
            with self.subTest(run=run):
                # Only kill the suite. The driver uses -c and the suite may have -W before -m.
                self.write(self.python[run], '#!/bin/sh\n'
                                             'for arg do [ "$arg" != -m ] || kill -9 $$; done\n'
                                             'exec "%s" "$@"\n' % sys.executable)
                rc, log = self.run_rule()
                self.assertEqual(rc, 2, log)
                self.python[run] = self.launcher(run)

    def test_on_one_cpu_the_runs_go_in_turn_and_a_red_one_ends_them(self):
        rc, log = self.run_rule(cpus="1", wait_held="live.done")
        self.assertEqual(rc, 0, log)
        self.assertEqual(self.words(log), ["live first", "live last", "held first", "held last"])
        rc, log = self.run_rule(cpus="1", red="live")
        self.assertEqual(rc, 2, log)
        self.assertEqual(self.words(log), ["live first", "live last"], log)
        rc, log = self.run_rule(cpus="1", red="held")
        self.assertEqual(rc, 2, log)
        self.assertEqual(self.words(log), ["live first", "live last", "held first", "held last"])

    def test_a_missing_floor_is_red_after_the_other_run(self):
        missing = os.path.join(self.tmp, "no-such-python")
        for cpus in ("1", "2"):
            with self.subTest(cpus=cpus):
                rc, log = self.run_rule(cpus=cpus, held=missing)
                self.assertEqual(rc, 2, log)
                self.assertEqual(self.words(log), ["live first", "live last"], log)
                self.assertIn(
                    f"test: minimum-Python check skipped, {missing} not found. Retry with Python 3.9:\n    make test FLOOR=/path/to/python3.9",
                    log,
                )

    def gone(self, pgid):
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:  # a zombie not yet reaped
            pass
        return False

    def test_a_stop_ends_both_runs_and_leaves_nothing(self):
        # A stop of the group reaches what the tests started too; one of make alone does not, as
        # with one run.
        for name, child in (("SIGINT", WATCH), ("SIGTERM", WATCH), ("SIGHUP", WATCH), ("make", "")):
            with self.subTest(stop=name):
                p = self.start(child=child, wait_live="never", wait_held="never")
                began = [os.path.join(self.place, run + ".began") for run in ("live", "held")]
                self.until(lambda: all(map(os.path.exists, began)), "the two runs never overlapped")
                if name == "make":
                    p.terminate()
                else:
                    os.killpg(p.pid, getattr(signal, name))
                self.assertNotEqual(p.wait(timeout=BOUND), 0)
                self.until(lambda: self.gone(p.pid), "a process outlived the stop")
                self.assertEqual(os.listdir(self.spool), [])

    def test_a_stop_while_the_rule_starts_leaves_nothing(self):
        for n in range(STOPS):
            name, delay = ("SIGTERM", "SIGINT", "SIGHUP")[n % 3], LATEST * n / STOPS
            with self.subTest(stop=name, delay=delay):
                p = self.start(wait_live="never", wait_held="never")
                time.sleep(delay)
                os.killpg(p.pid, getattr(signal, name))
                self.assertNotEqual(p.wait(timeout=BOUND), 0)
                self.until(lambda: self.gone(p.pid), "a process outlived the stop")
                self.assertEqual(os.listdir(self.spool), [])

    def test_a_stop_between_a_runs_fork_and_its_python_ends_that_run(self):
        # Such a stop can not be timed from outside, so each fork of the rule's driver, which alone
        # is started with -I, sends itself one.
        hook = ("import os, signal; os.register_at_fork("
                "after_in_child=lambda: os.kill(os.getpid(), signal.SIGTERM))")
        self.write(self.python["live"],
                   '#!/bin/sh\nif [ "$1" = -I ]; then code="%s\n$3"; shift 3; '
                   'exec "%s" -I -c "$code" "$@"; fi\nMADE_UP_RUN=live exec "%s" "$@"\n'
                   % (hook, sys.executable, sys.executable))
        rc, log = self.run_rule()
        self.assertEqual(os.listdir(self.place), [], "a run began after the stop\n" + log)
        self.assertEqual(rc, 2, log)
        for run in ("live", "held"):
            self.assertIn(self.python[run] + ": the suite is red, exit -15\n", log)
        self.assertEqual(os.listdir(self.spool), [])

    def test_an_interrupt_from_before_the_runs_were_there_reaches_both(self):
        # A full pipe as its stdout holds the rule at its first line, with neither run there yet.
        # An interrupt not handed on lets both go on for 2 s, long enough to begin.
        reader, writer = os.pipe()
        self.addCleanup(os.close, reader)
        for end in (reader, writer):
            os.set_blocking(end, False)
        with contextlib.suppress(BlockingIOError):
            while True:
                os.write(writer, b"\n")
        os.set_blocking(writer, True)
        p = self.start(out=writer, late="1", wait_live="never", wait_held="never")
        os.close(writer)
        self.until(lambda: os.listdir(self.spool), "the rule never started")
        os.killpg(p.pid, signal.SIGINT)

        def emptied():
            with contextlib.suppress(BlockingIOError):
                while os.read(reader, 65536):
                    pass
                return True
            return False

        self.until(emptied, "the rule outlived the stop")
        self.assertNotEqual(p.wait(timeout=BOUND), 0)
        self.until(lambda: self.gone(p.pid), "a process outlived the stop")
        self.assertEqual(os.listdir(self.place), [], "a run went on after the stop")
        self.assertEqual(os.listdir(self.spool), [])

    def test_a_run_deaf_to_a_stop_is_killed(self):
        p = self.start(deaf="held", wait_live="never", wait_held="never")
        began = os.path.join(self.place, "held.began")
        self.until(lambda: os.path.exists(began), "the held run never began")
        os.killpg(p.pid, signal.SIGTERM)
        self.assertNotEqual(p.wait(timeout=BOUND), 0)
        self.until(lambda: self.gone(p.pid), "a process outlived the stop")
        self.assertEqual(os.listdir(self.spool), [])


if __name__ == "__main__":
    unittest.main()
