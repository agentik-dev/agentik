"""Tests of scripts/root-tests, each on a small made-up tests/ in a temporary folder: what makes
a run red, how many processes it uses, and what a stop leaves."""

import importlib.machinery
import importlib.util
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[1] / "scripts" / "root-tests"
WAIT = 30   # seconds a made-up test waits for another process before it fails

ONE = """import unittest
class T(unittest.TestCase):
    def test_one(self):
        %s
"""


def runner():
    loader = importlib.machinery.SourceFileLoader("root_tests_t", str(RUNNER))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


class Tree(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.top = Path(self._tmp.name).resolve()
        self.temp = self.top / "t"
        for folder in ("tests", "t", "marks"):
            (self.top / folder).mkdir()

    def files(self, **files):
        for name, text in files.items():
            (self.top / "tests" / (name + ".py")).write_text(text)

    def env(self, cpus):
        # no bytecode: a file rewritten within a second, its size the same, would run as it was
        return dict(os.environ, AGENTIK_CPUS=str(cpus), TMPDIR=str(self.temp),
                    PYTHONDONTWRITEBYTECODE="1")

    def run_it(self, cpus=2, *args):
        out = subprocess.run([sys.executable, str(RUNNER), *args], cwd=str(self.top),
                             env=self.env(cpus), stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.assertEqual(os.listdir(str(self.temp)), [], "the run's temporary folder is left")
        return out

    def reasons(self, out):
        return [line[len("root-tests: RED: "):] for line in out.stdout.splitlines()
                if line.startswith("root-tests: RED: ")]

    def red(self, *reasons, cpus=(1, 2)):
        """The run is red on one process and on two, for these reasons and no other."""
        for n in cpus:
            with self.subTest(processes=n):
                out = self.run_it(n)
                self.assertEqual(out.returncode, 1, out.stdout)
                self.assertNotIn("root-tests: OK", out.stdout)
                self.assertEqual(self.reasons(out), list(reasons), out.stdout)


class ProofTest(Tree):
    """The tests that ran are the tests a plain discover lists, by id, each once."""

    def test_green_runs_each_listed_test_once(self):
        self.files(test_a=ONE % "pass", test_b=ONE % "self.skipTest('why')", helper="raise 1\n")
        for n in (1, 2):
            with self.subTest(processes=n):
                out = self.run_it(n)
                self.assertEqual(out.returncode, 0, out.stdout)
                self.assertIn("root-tests: 2 of discover's 2 tests ran, 1 skipped", out.stdout)
                self.assertEqual(out.stdout.splitlines()[-1], "root-tests: OK")

    def test_a_file_that_does_not_import(self):
        self.files(test_a=ONE % "pass", test_b="import no_such_module\n")
        self.red("test_b: does not import")
        self.assertIn("No module named 'no_such_module'", self.run_it().stdout)

    def test_a_process_that_is_killed(self):
        # the folder it leaves goes with the run's own (run_it)
        self.files(test_a=ONE % "import os, tempfile; tempfile.mkdtemp(); os.kill(os.getpid(), 9)")
        for n, name in ((1, "the one process"), (2, "test_a.py")):
            self.red("%s: killed by SIGKILL, in test_a.T.test_one" % name,
                     "1 listed tests did not run to their end: test_a.T.test_one", cpus=(n,))

    def test_a_process_that_exits_0_before_its_tests_end(self):
        self.files(test_a=ONE % "import os; os._exit(0)")
        for n, name in ((1, "the one process"), (2, "test_a.py")):
            self.red("%s: ended with exit 0 before its tests did, in test_a.T.test_one" % name,
                     "1 listed tests did not run to their end: test_a.T.test_one", cpus=(n,))

    def test_a_process_that_fails_after_its_tests_passed(self):
        self.files(test_a="import atexit, os, sys\nif 'discover' in sys.argv:\n"
                          "    atexit.register(os._exit, 7)\n" + ONE % "pass")
        for n, name in ((1, "the one process"), (2, "test_a.py")):
            self.red("%s: exit 7 with no failing test" % name, cpus=(n,))

    def test_a_file_that_runs_no_test(self):
        self.files(test_a=ONE % "pass", test_b="X = 1\n")
        self.red("test_b: holds no test")

    def test_no_test_at_all(self):
        self.red("discover -s tests: finds no test")
        self.files(test_a="X = 1\n")
        self.red("discover -s tests: finds no test")

    def test_no_tests_folder(self):
        (self.top / "tests").rmdir()
        self.red("discover -s tests: the listing ended with exit 1")

    def test_a_listing_that_ends_early(self):
        self.files(test_a=ONE % "pass", test_b="import os\nos._exit(0)\n")
        self.red("discover -s tests: the listing ended with exit 0")

    def test_a_test_listed_twice(self):
        # a TestCase imported by name is loaded from both files, under one id
        self.files(test_a=ONE % "pass", test_b="from test_a import T\n")
        self.red("test_a.T.test_one: listed 2 times by discover", "test_a.T.test_one: ran 2 times")

    # The next three load other tests where they run than where they are listed.
    LOAD = ONE % "pass" + ("    def test_two(self):\n        pass\n\n"
                           "def load_tests(loader, tests, pattern):\n    import sys\n"
                           "    if ('discover' in sys.argv) == %s:\n        return %s\n"
                           "    return tests\n")

    def test_a_test_that_ran_twice(self):
        self.files(test_a=self.LOAD % (True, "unittest.TestSuite([tests, T('test_two')])"))
        self.red("test_a.T.test_two: ran 2 times")

    def test_a_test_that_did_not_run(self):
        self.files(test_a=self.LOAD % (True, "unittest.TestSuite([T('test_one')])"))
        self.red("1 listed tests did not run to their end: test_a.T.test_two")

    def test_a_test_that_is_not_listed(self):
        self.files(test_a=self.LOAD % (False, "unittest.TestSuite([T('test_one')])"))
        self.red("test_a.T.test_two: ran and discover does not list it")

    def test_a_package_below_tests_runs_too_and_a_plain_folder_does_not(self):
        for folder in ("sub", "data"):
            (self.top / "tests" / folder).mkdir()
        self.files(**{"test_a": ONE % "pass", "sub/__init__": "", "sub/test_a": ONE % "pass",
                      "sub/test_c": ONE % "pass", "data/test_d": "raise 1\n"})
        for n in (1, 2):
            out = self.run_it(n)
            self.assertEqual(out.returncode, 0, out.stdout)
            self.assertIn("root-tests: 3 of discover's 3 tests ran", out.stdout)

    def test_an_argument_is_refused(self):
        self.files(test_a=ONE % "pass")
        self.assertEqual(self.run_it(2, "tests").returncode, 2)


class ProcessesTest(Tree):
    """AGENTIK_CPUS, at most 4, at least 1."""

    MEET = ONE % """import os, time
        def mark(sign):
            with open("marks/log", "a") as fh:
                fh.write(sign)
        mark("+")
        end = time.monotonic() + %d
        while open("marks/log").read().count("+") < %d:
            self.assertLess(time.monotonic(), end, "the others never started")
            time.sleep(0.01)
        mark("-")"""

    def most(self, cpus, want):
        """The most files at once, where each waits until `want` have started."""
        log = self.top / "marks" / "log"
        log.write_text("")
        self.files(**{"test_%d" % i: self.MEET % (WAIT, want) for i in range(want + 2)})
        out = self.run_it(cpus)
        self.assertEqual(out.returncode, 0, out.stdout)
        depth = [log.read_text()[:k].count("+") - log.read_text()[:k].count("-")
                 for k in range(len(log.read_text()) + 1)]
        return max(depth)

    def test_that_many_files_at_once_and_no_more(self):
        for cpus, want in ((1, 1), (2, 2), (64, 4)):
            with self.subTest(cpus=cpus):
                self.assertEqual(self.most(cpus, want), want)

    def test_the_count(self):
        jobs = runner().jobs
        for value, want in (("1", 1), ("3", 3), ("4", 4), ("5", 4), ("0", 1), ("-2", 1)):
            self.assertEqual(jobs({"AGENTIK_CPUS": value}, 16), want, value)
        for environ in ({}, {"AGENTIK_CPUS": ""}, {"AGENTIK_CPUS": "x"}):
            self.assertEqual([jobs(environ, n) for n in (16, 2, 1, None)], [4, 2, 1, 1], environ)

    def test_one_process_is_the_plain_run(self):
        self.files(test_a=ONE % "print('a', __import__('sys').path[:2])",
                   test_b=ONE % "print('b', __import__('sys').argv)", test_c=ONE % "self.fail('c')")
        env = dict(self.env(1), PYTHONUNBUFFERED="1")
        said = []
        for argv in (["-m", "unittest", "discover", "-s", "tests"], [str(RUNNER)]):
            out = subprocess.run([sys.executable] + argv, cwd=str(self.top), env=env,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            text = re.sub(r"\['[^]]*unittest[^]]*\]", "ARGV", out.stdout)
            said.append(re.sub(r"in [\d.]+s", "in", text))
        plain, ours = said
        self.assertIn("FAILED (failures=1)", plain)
        self.assertEqual(ours[:len(plain)], plain)

    def test_every_file_has_a_process_of_its_own(self):
        note = ONE % "open('marks/' + __name__, 'w').write(str(__import__('os').getpid()))"
        self.files(test_a=note, test_b=note, test_c=note)
        for n, want in ((1, 1), (2, 3)):
            self.assertEqual(self.run_it(n).returncode, 0)
            pids = {p.read_text() for p in (self.top / "marks").iterdir()}
            self.assertEqual(len(pids), want)


class OutputTest(Tree):
    def test_a_red_shows_its_tests_and_their_whole_output_unmixed(self):
        body = """import os, sys, time
        for n in range(300):
            os.write(1, b"%s out %%d\\n" %% n)
            os.write(2, b"%s err %%d\\n" %% n)
            if n == 10:
                open("marks/%s", "w").close()
                end = time.monotonic() + 30
                while len(os.listdir("marks")) < 2 and time.monotonic() < end:
                    time.sleep(0.01)
        self.fail("%s is red")"""
        self.files(**{"test_" + x: ONE % (body % (x, x, x, x)) for x in "ab"})
        out = self.run_it(2)
        self.assertEqual(out.returncode, 1)
        self.assertEqual(sorted(self.reasons(out)),
                         ["FAIL: test_a.T.test_one", "FAIL: test_b.T.test_one"])
        lines = out.stdout.splitlines()
        for x in "ab":
            start = next(i for i, line in enumerate(lines)
                         if line.startswith("root-tests: test_%s.py: " % x))
            self.assertEqual(lines[start + 1:start + 601],
                             [line for n in range(300) for line in ("%s out %d" % (x, n),
                                                                    "%s err %d" % (x, n))])
            block = "\n".join(lines[start:start + 620])
            self.assertIn("FAIL: test_one (test_%s.T)" % x, block.replace("T.test_one)", "T)"))
            self.assertIn("AssertionError: %s is red" % x, block)

    def test_an_error_an_unexpected_success_and_a_class_that_does_not_set_up(self):
        expected = (ONE % "pass").replace("    def", "    @unittest.expectedFailure\n    def")
        broken = ONE % "pass" + "    @classmethod\n    def setUpClass(cls):\n        1 / 0\n"
        self.files(test_a=ONE % "raise ValueError('no')", test_b=expected, test_c=broken)
        out = self.run_it(1)
        self.assertEqual(out.returncode, 1)
        self.assertEqual(self.reasons(out), [
            "ERROR: test_a.T.test_one", "ERROR: setUpClass (test_c.T)",
            "UNEXPECTED SUCCESS: test_b.T.test_one",
            "1 listed tests did not run to their end: test_c.T.test_one"])

    def test_what_a_green_file_prints_is_kept(self):
        self.files(test_a=ONE % "print('a warning')")
        self.assertIn("a warning\n", self.run_it(2).stdout)


class StopTest(Tree):
    """A stop by signal, or an error of the runner's own, ends every process below the run, those
    a test started too."""

    START = ONE % """import os, subprocess, time
        p = subprocess.Popen(["/bin/sh", "-c", "sleep 300 & echo $! >marks/%(x)s.sleep; wait"],
                             start_new_session=%(own)s)
        open("marks/%(x)s.pids", "w").write("%%d %%d" %% (os.getpid(), p.pid))
        os.rename("marks/%(x)s.pids", "marks/%(x)s.ready")
        p.wait()"""

    def left(self, pids):
        """Those of pids that do not end within WAIT; they are ended here."""
        end, left = time.monotonic() + WAIT, list(pids)
        while left and time.monotonic() < end:
            time.sleep(0.01)
            left = [pid for pid in left if self.signal(pid, 0)]
        return [pid for pid in left if self.signal(pid, signal.SIGKILL)]

    def signal(self, pid, sig):
        try:
            os.kill(pid, sig)
        except ProcessLookupError:
            return False
        return True

    def begin(self, cpus, up):
        """The run, and the processes of the files `up` once each has all of its own."""
        marks = self.top / "marks"
        proc = subprocess.Popen([sys.executable, str(RUNNER)], cwd=str(self.top),
                                env=self.env(cpus), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        want = [marks / (x + end) for x in up for end in (".ready", ".sleep")]
        end = time.monotonic() + WAIT
        while not all(p.exists() and p.read_text().strip() for p in want):
            if time.monotonic() > end or proc.poll() is not None:
                proc.kill()
                self.fail("the tests never started: %s" % proc.communicate()[0])
            time.sleep(0.01)
        return proc, [int(pid) for p in want for pid in p.read_text().split()]

    def test_nothing_is_left(self):
        marks = self.top / "marks"
        self.files(test_a=self.START % {"x": "a", "own": False},
                   test_b=self.START % {"x": "b", "own": True})
        for n, up, sig in ((2, "ab", signal.SIGTERM), (2, "ab", signal.SIGINT),
                           (2, "ab", signal.SIGHUP), (1, "a", signal.SIGTERM)):
            with self.subTest(processes=n, signal=sig):
                for mark in marks.iterdir():
                    mark.unlink()
                proc, pids = self.begin(n, up)
                proc.send_signal(sig)
                try:
                    said = proc.communicate(timeout=WAIT)[0]
                except subprocess.TimeoutExpired:   # left, below, ends the rest
                    proc.kill()
                    said = "no end within %d s" % WAIT
                self.assertEqual(self.left(pids), [])
                self.assertEqual(proc.returncode, -sig, said)
                for x in up:
                    self.assertIn("stopped by %s, in test_%s.T.test_one" % (sig.name, x), said)
                self.assertEqual(os.listdir(str(self.temp)), [])

    # Ends when marks/go is there, having done what is in it.
    LAST = ONE % """import glob, os, time
        end = time.monotonic() + %d
        while not os.path.exists("marks/go") and time.monotonic() < end:
            time.sleep(0.01)
        exec(open("marks/go").read())""" % WAIT

    def test_nothing_is_left_by_an_error_of_the_runner(self):
        """One file ends while two run on, and the runner fails on what it then does."""
        marks = self.top / "marks"
        self.files(test_a=self.START % {"x": "a", "own": False},
                   test_b=self.START % {"x": "b", "own": True}, test_c=self.LAST)
        spoil = ("for name in glob.glob(os.environ['TMPDIR'] + '/*.record'):\n"
                 "    open(name, 'a').write('no JSON\\n')\n")
        for error, go in (("its output is closed", ""), ("a record it cannot read", spoil)):
            with self.subTest(error):
                for mark in marks.iterdir():
                    mark.unlink()
                proc, pids = self.begin(3, "ab")
                if not go:
                    proc.stdout.close()
                (marks / "new").write_text(go)
                os.rename(str(marks / "new"), str(marks / "go"))
                try:
                    proc.wait(WAIT)
                except subprocess.TimeoutExpired:   # left, below, ends the rest
                    proc.kill()
                self.assertEqual(self.left(pids), [])
                self.assertGreater(proc.wait(), 0)
                if go:
                    self.assertIn("JSONDecodeError", proc.communicate()[0])
                self.assertEqual(os.listdir(str(self.temp)), [])

    def test_the_processes_end_before_the_folder_goes(self):
        module, seen = runner(), []

        def fails(folder, *_):
            seen.append(folder)
            raise OSError("the run's own")

        module.run = fails
        module.end_all = lambda pids: seen.append((list(pids), os.path.isdir(seen[0])))
        with self.assertRaisesRegex(OSError, "the run's own"):
            module.main([])
        self.assertEqual(seen[1:], [([], True)])
        self.assertFalse(os.path.exists(seen[0]))

    def test_a_process_table_that_cannot_be_read_leaves_no_file_running(self):
        module = runner()
        proc = subprocess.Popen(["/bin/sleep", "300"])
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)

        def fails(_pid):
            raise OSError("no process left for ps")

        module.below = fails
        with self.assertRaisesRegex(OSError, "for ps"):
            module.end_all([proc.pid])
        self.assertEqual(proc.wait(WAIT), -signal.SIGKILL)


if __name__ == "__main__":
    unittest.main()
