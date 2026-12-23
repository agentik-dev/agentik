"""p1a: `tests/run.py --jobs N`, N over 1, on tiny fake modules in a temp folder.

The summed summary is TextTestRunner's form and agrees with the serial run's; `--outcomes
FILE` writes one sorted `<test id>\\t<outcome>` line per test; a module whose process ends
without its result counts as one error; INT, TERM or HUP stops every module's process,
prints what each wrote so far and ends the parent with the signal.
"""

import io
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from tests._timing import scaled
from tests.hermetic import REPO, Hermetic

RUN = os.path.join(REPO, "tests", "run.py")

OK = ("import unittest\n\n\nclass T(unittest.TestCase):\n"
      "    def test_one(self):\n        pass\n\n"
      "    def test_two(self):\n        pass\n")
SKIP = ("import unittest\n\n\nclass S(unittest.TestCase):\n"
        "    @unittest.skip('probe')\n    def test_skips(self):\n        pass\n")
FAIL = ("import unittest\n\n\nclass F(unittest.TestCase):\n"
        "    def test_fails(self):\n        self.fail('forged')\n")
EMPTY = "import unittest\n"
# the process ends inside a test, before it writes its result
EXIT = ("import os\nimport unittest\n\n\nclass E(unittest.TestCase):\n"
        "    def test_exits(self):\n        os._exit(3)\n")
# the process is killed inside a test
KILL = ("import os\nimport signal\nimport unittest\n\n\nclass K(unittest.TestCase):\n"
        "    def test_killed(self):\n        os.kill(os.getpid(), signal.SIGKILL)\n")
# writes a line to each stream, marks `<module>-<pid>` in P1A_MARKS, then hangs
HANG = ("import os\nimport sys\nimport time\nimport unittest\n\n\n"
        "class H(unittest.TestCase):\n"
        "    def test_hangs(self):\n"
        "        sys.stdout.write('partial out %s\\n' % __name__)\n"
        "        sys.stderr.write('partial err %s\\n' % __name__)\n"
        "        sys.stdout.flush()\n        sys.stderr.flush()\n"
        "        open(os.path.join(os.environ['P1A_MARKS'], '%s-%d' % (__name__, os.getpid())),\n"
        "             'w').close()\n"
        "        time.sleep(120)\n")

# the parent with INT at its default, as a terminal starts it, though this suite may run
# under a recipe's `&`, which ignores INT
DEFAULT_INT = ("import os, signal, sys; signal.signal(signal.SIGINT, signal.SIG_DFL); "
               "os.execv(sys.argv[1], sys.argv[1:])")

# run.py's main with each module's process made by a Popen that, once the process exists,
# marks `popen-<pid>` and signals its own parent: the signal lands between the process's
# start and its record in the running list, the window review 1 named in stop()
LATE = ("import os, signal, subprocess, sys\n"
        "signal.signal(signal.SIGINT, signal.SIG_DFL)\n"
        "sys.path.insert(0, os.path.dirname(sys.argv[1]))\n"
        "import run\n"
        "class Late(subprocess.Popen):\n"
        "    def __init__(self, *args, **kwargs):\n"
        "        super().__init__(*args, **kwargs)\n"
        "        open(os.path.join(os.environ['P1A_MARKS'], 'popen-%d' % self.pid),\n"
        "             'w').close()\n"
        "        os.kill(os.getpid(), int(os.environ['P1A_SIGNAL']))\n"
        "        for _ in range(3):\n"
        "            pass\n"
        "subprocess.Popen = Late\n"
        "sys.exit(run.main(sys.argv[2:]))\n")


class Jobs(Hermetic):

    def setUp(self):
        super().setUp()
        self.root = tempfile.mkdtemp(prefix="decisions-p1a-")
        self.addCleanup(shutil.rmtree, self.root, True)
        os.mkdir(os.path.join(self.root, "fake"))
        self.write("__init__.py", "")
        for name, text in (("test_ok", OK), ("test_skip", SKIP), ("test_fail", FAIL),
                           ("test_exit", EXIT), ("test_kill", KILL), ("test_empty", EMPTY), ("test_hang_a", HANG), ("test_hang_b", HANG),
                           ("test_hang_c", HANG), ("test_hang_d", HANG)):
            self.write(name + ".py", text)
        self.allow = os.path.join(self.root, "skips.allow")
        with open(self.allow, "w", encoding="utf-8") as handle:
            handle.write("1 probe\n")
        self.marks = os.path.join(self.root, "marks")
        os.mkdir(self.marks)
        self.addCleanup(self.reap)

    def write(self, name, text):
        with open(os.path.join(self.root, "fake", name), "w", encoding="utf-8") as handle:
            handle.write(text)

    def argv(self, jobs, *modules, **kw):
        argv = [sys.executable, RUN, "--skips-allow", self.allow, "--jobs", str(jobs)]
        if kw.get("outcomes"):
            argv += ["--outcomes", kw["outcomes"]]
        return argv + ["fake." + m for m in modules]

    def run_(self, jobs, *modules, **kw):
        return subprocess.run(self.argv(jobs, *modules, **kw), cwd=self.root,
                              capture_output=True, text=True, timeout=60,
                              env=dict(os.environ, P1A_MARKS=self.marks))

    def closing(self, run):
        """The summary's two lines and the skip line, the time cut."""
        lines = run.stderr.splitlines()
        ran = [line.split(" in ")[0] for line in lines if line.startswith("Ran ")]
        verdict = [line for line in lines if line.startswith(("OK", "FAILED", "NO TESTS"))]
        return ran, verdict, run.stdout.splitlines()[-1:], run.returncode

    def marked(self):
        return {name.rsplit("-", 1)[0]: int(name.rsplit("-", 1)[1])
                for name in os.listdir(self.marks)}

    def reap(self):
        for pid in self.marked().values():
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass

    def test_the_summed_summary_is_the_serial_runs(self):
        for modules, verdict, code in (
                (("test_ok", "test_skip", "test_fail"), "FAILED (failures=1, skipped=1)", 1),
                (("test_ok", "test_skip"), "OK (skipped=1)", 0)):
            par, ser = self.run_(3, *modules), self.run_(1, *modules)
            self.assertEqual(self.closing(par), self.closing(ser), par.stderr + ser.stderr)
            ran = sum(2 if m == "test_ok" else 1 for m in modules)
            self.assertEqual(self.closing(par),
                             (["Ran %d tests" % ran], [verdict], ["skips: 1 allowed"], code),
                             par.stdout + par.stderr)

    def test_a_name_not_a_whole_module_or_named_twice_runs_serially(self):
        # F1: the parallel path widens a test id or a class to its module and runs a
        # module named twice once; such a run takes the serial path, N=1's meaning
        for modules in (("test_ok.T.test_one",), ("test_ok.T",),
                        ("test_ok", "test_skip.S"), ("test_ok", "test_ok"),
                        ("test_ok", "test_skip", "test_ok")):
            with self.subTest(modules=modules):
                out = os.path.join(self.root, "outcomes.tsv")
                par, ser = self.run_(3, *modules, outcomes=out), self.run_(1, *modules)
                self.assertEqual(self.closing(par), self.closing(ser), par.stderr + ser.stderr)
                # the serial path, as at N of 1, writes no outcomes list
                self.assertFalse(os.path.exists(out), par.stderr)

    def test_no_test_ends_as_this_interpreters_runner_ends(self):
        # F2: 3.12's runner prints `NO TESTS RAN` for no test, 3.9's `OK`
        stream = io.StringIO()
        unittest.TextTestRunner(stream=stream).run(unittest.TestSuite())
        own = stream.getvalue().splitlines()[-1]
        par, ser = self.run_(3, "test_empty"), self.run_(1, "test_empty")
        self.assertEqual(self.closing(par), self.closing(ser), par.stderr + ser.stderr)
        self.assertEqual(self.closing(par), (["Ran 0 tests"], [own], ["skips: 0 allowed"], 0),
                         par.stdout + par.stderr)
        self.assertEqual(par.stderr.splitlines()[-1], own, par.stderr)

    def test_outcomes_lists_each_test_sorted(self):
        out = os.path.join(self.root, "outcomes.tsv")
        run = self.run_(2, "test_fail", "test_ok", "test_skip", outcomes=out)
        self.assertEqual(run.returncode, 1, run.stderr)
        with open(out, encoding="utf-8") as handle:
            self.assertEqual(handle.read(),
                             "fake.test_fail.F.test_fails\tfail\n"
                             "fake.test_ok.T.test_one\tok\n"
                             "fake.test_ok.T.test_two\tok\n"
                             "fake.test_skip.S.test_skips\tskip\n")

    def test_a_process_without_its_result_is_one_error(self):
        run = self.run_(2, "test_ok", "test_exit", "test_kill")
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        self.assertEqual(self.closing(run)[:2], (["Ran 2 tests"], ["FAILED (errors=2)"]),
                         run.stderr)
        # one stderr line names each such module and how its process ended
        self.assertEqual(sorted(line for line in run.stderr.splitlines()
                                if line.startswith("ERROR: ")),
                         ["ERROR: fake.test_exit: its process ended 3 without a result",
                          "ERROR: fake.test_kill: its process ended -%d without a result"
                          % signal.SIGKILL], run.stderr)

    def test_a_signal_stops_every_process_and_prints_what_each_wrote(self):
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=sig):
                for name in os.listdir(self.marks):
                    os.remove(os.path.join(self.marks, name))
                proc = subprocess.Popen(
                    [sys.executable, "-c", DEFAULT_INT] + self.argv(2, "test_hang_a",
                                                                    "test_hang_b"),
                    cwd=self.root, env=dict(os.environ, P1A_MARKS=self.marks),
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                    start_new_session=True)
                deadline = time.monotonic() + scaled(30)
                while len(os.listdir(self.marks)) < 2 and proc.poll() is None:
                    self.assertLess(time.monotonic(), deadline, "the modules never started")
                    time.sleep(0.05)
                started = time.monotonic()
                os.kill(proc.pid, sig)
                out, err = proc.communicate(timeout=scaled(30))
                self.assertLess(time.monotonic() - started, scaled(20))
                self.assertEqual(proc.returncode, -sig, out + err)
                for module in ("fake.test_hang_a", "fake.test_hang_b"):
                    self.assertIn("partial out %s\n" % module, out)
                    self.assertIn("partial err %s\n" % module, err)
                for module, pid in sorted(self.marked().items()):
                    with self.assertRaises(ProcessLookupError, msg=module):
                        os.kill(pid, 0)

    def test_a_signal_as_a_process_starts_leaves_no_process(self):
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=sig):
                self.reap()  # a red subtest's orphan
                for name in os.listdir(self.marks):
                    os.remove(os.path.join(self.marks, name))
                run = subprocess.run(
                    [sys.executable, "-c", LATE] + self.argv(2, "test_hang_a")[1:],
                    cwd=self.root, capture_output=True, text=True, timeout=30,
                    env=dict(os.environ, P1A_MARKS=self.marks, P1A_SIGNAL=str(int(sig))),
                    start_new_session=True)
                self.assertEqual(run.returncode, -sig, run.stdout + run.stderr)
                made = [int(name.split("-", 1)[1]) for name in os.listdir(self.marks)
                        if name.startswith("popen-")]
                self.assertEqual(len(made), 1, run.stderr)
                with self.assertRaises(ProcessLookupError, msg="an orphan worker"):
                    os.kill(made[0], 0)

    def test_a_signal_starts_none_of_the_modules_still_queued(self):
        # two workers, four modules: two run, two wait in the queue when the signal comes
        hangs = ["test_hang_%s" % x for x in "abcd"]
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=sig):
                self.reap()  # a red subtest's orphan
                for name in os.listdir(self.marks):
                    os.remove(os.path.join(self.marks, name))
                proc = subprocess.Popen(
                    [sys.executable, "-c", DEFAULT_INT] + self.argv(2, *hangs),
                    cwd=self.root, env=dict(os.environ, P1A_MARKS=self.marks),
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                    start_new_session=True)
                deadline = time.monotonic() + 30
                while len(os.listdir(self.marks)) < 2 and proc.poll() is None:
                    self.assertLess(time.monotonic(), deadline, "the modules never started")
                    time.sleep(0.05)
                os.kill(proc.pid, sig)
                out, err = proc.communicate(timeout=30)
                self.assertEqual(proc.returncode, -sig, out + err)
                time.sleep(0.5)
                started = sorted(self.marked())
                self.assertEqual(len(started), 2, started)
                for module in ["fake." + m for m in hangs]:
                    ran = module in started
                    self.assertEqual("partial out %s\n" % module in out, ran, module + out)
                    self.assertEqual("partial err %s\n" % module in err, ran, module + err)
                for module, pid in sorted(self.marked().items()):
                    with self.assertRaises(ProcessLookupError, msg=module):
                        os.kill(pid, 0)


PASS = "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_x(self):\n        pass\n"
# a passing test that writes its own id to stdout, where no runner's dot lands
IDS = ("import sys\nimport unittest\n\n\nclass Y(unittest.TestCase):\n"
       "    def test_y(self):\n        sys.stdout.write('id: %s\\n' % self.id())\n"
       "        sys.stdout.flush()\n")
# unittest's load_tests recipe for a test package, its discover's pattern given
RECIPE = ("import os\n\n\ndef load_tests(loader, standard_tests, pattern):\n"
          "    this_dir = os.path.dirname(__file__)\n"
          "    package_tests = loader.discover(start_dir=this_dir, pattern=%s)\n"
          "    standard_tests.addTests(package_tests)\n"
          "    return standard_tests\n")

# the landing row's cases: each a `tests` package, run by discovery or by the names given
CASES = {
    # R2 (review B1): a failing test of a class a helper module makes
    "factory": {
        "helper.py": ("import unittest\n\n\ndef make(value):\n"
                      "    class Made(unittest.TestCase):\n"
                      "        def test_value(self):\n"
                      "            self.assertEqual(value, 1)\n"
                      "    return Made\n"),
        "test_f.py": "from tests.helper import make\n\nTwo = make(2)\n"},
    # R2 (review B1, D57): a module that only re-exports another module's class
    "reexport": {
        "test_a.py": PASS,
        "test_b.py": "from tests.test_a import T  # noqa: F401\n"},
    # R2 (review B1): a base class with a failing test, subclassed in a test module
    "basecase": {
        "base.py": ("import unittest\n\n\nclass Base(unittest.TestCase):\n"
                    "    want = 1\n\n    def test_want(self):\n"
                    "        self.assertEqual(self.want, 1)\n"),
        "test_g.py": ("from tests.base import Base\n\n\nclass Sub(Base):\n    want = 1\n\n\n"
                      "Base.want = 2\n")},
    # R2 (review B4): a module that fails to import, beside one that passes
    "import": {
        "test_imp.py": "import no_such_module_anywhere  # noqa: F401\n",
        "test_ok.py": PASS},
    # R2: a module that loads another count of tests in its own process than in the parent
    "counted": {
        "test_counted.py": ("import sys\nimport unittest\n\n\nclass C(unittest.TestCase):\n"
                            "    def test_one(self):\n        pass\n\n\n"
                            "if '--worker' in sys.argv:\n"
                            "    class More(unittest.TestCase):\n"
                            "        def test_more(self):\n            pass\n"),
        "test_ok.py": PASS},
    # R3 (review B2): a module that skips itself at import, its skip pinned
    "modskip": {
        "test_ms.py": "import unittest\n\nraise unittest.SkipTest('whole module')\n",
        "test_ok.py": PASS},
    # R4 (review B3): a passing test that writes bytes that are not UTF-8 to fd 2
    "bytes": {
        "test_raw.py": ("import os\nimport unittest\n\n\nclass Raw(unittest.TestCase):\n"
                        "    def test_bytes(self):\n"
                        "        os.write(2, b'raw fd 2 line \\xff\\xfe\\n')\n"),
        "test_ok.py": PASS},
    # R8 (review 1 B1): a test subpackage whose load_tests is unittest's documented recipe
    "recipe": {
        "sub/__init__.py": RECIPE % "pattern",
        "sub/test_y.py": IDS,
        "test_ok.py": IDS},
    # R8 (review 1 note 3): the recipe with a pattern of its own when none is given
    "recipe-default": {
        "sub/__init__.py": RECIPE % "pattern or 'test*.py'",
        "sub/test_y.py": IDS,
        "test_ok.py": IDS},
    # R9 (review 1 note 2): a passing test whose process then exits 7
    "atexit": {
        "test_ae.py": ("import atexit\nimport os\nimport unittest\n\n\n"
                       "class A(unittest.TestCase):\n    def test_a(self):\n"
                       "        atexit.register(os._exit, 7)\n"),
        "test_ok.py": PASS},
}


class Grouping(Hermetic):
    """The landing row's R2 to R4: the parallel run counts each case as the serial run does."""

    def tree(self, case, allow=""):
        root = tempfile.mkdtemp(prefix="decisions-p1a-%s-" % case)
        self.addCleanup(shutil.rmtree, root, True)
        os.mkdir(os.path.join(root, "tests"))
        for name, text in dict(CASES[case], **{"__init__.py": ""}).items():
            path = os.path.join(root, "tests", *name.split("/"))
            if not os.path.isdir(os.path.dirname(path)):
                os.makedirs(os.path.dirname(path))
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
        with open(os.path.join(root, "skips.allow"), "w", encoding="utf-8") as handle:
            handle.write(allow)
        return root

    def run_(self, root, jobs, *names):
        argv = [sys.executable, RUN, "--skips-allow", os.path.join(root, "skips.allow"),
                "--jobs", str(jobs)] + list(names)
        return subprocess.run(argv, cwd=root, capture_output=True, timeout=60,
                              env=dict(os.environ))

    def seen(self, run):
        """The exit, the summary, the skip line, each failure's heading and each test id a
        test wrote, the time cut."""
        err = run.stderr.decode("utf-8", "replace").splitlines()
        out = run.stdout.decode("utf-8", "replace").splitlines()
        return (run.returncode,
                [line.split(" in ")[0] for line in err if line.startswith("Ran ")],
                [line for line in err if line.startswith(("OK", "FAILED", "NO TESTS"))],
                out[-1:],
                sorted(line for line in err if line.startswith(("ERROR: ", "FAIL: "))),
                sorted(line for line in out if line.startswith("id: ")))

    def same(self, case, want, *names, **kw):
        root = self.tree(case, kw.get("allow", ""))
        ser, par = self.run_(root, 1, *names), self.run_(root, 2, *names)
        text = (par.stderr + par.stdout).decode("utf-8", "replace")
        self.assertEqual(self.seen(par), self.seen(ser), text)
        self.assertEqual(self.seen(par)[:4], want, text)
        return par

    def test_a_failing_test_of_a_made_class_fails(self):
        for names in ((), ("tests.test_f",)):
            with self.subTest(names=names):
                self.same("factory", (1, ["Ran 1 test"], ["FAILED (failures=1)"],
                                      ["skips: 0 allowed"]), *names)

    def test_a_reexported_test_runs_in_each_module(self):
        self.same("reexport", (0, ["Ran 2 tests"], ["OK"], ["skips: 0 allowed"]))

    def test_a_base_class_runs_where_it_is_loaded(self):
        self.same("basecase", (1, ["Ran 2 tests"], ["FAILED (failures=1)"],
                               ["skips: 0 allowed"]))

    def test_a_module_that_fails_to_import_is_an_error(self):
        for names in ((), ("tests.test_imp", "tests.test_ok")):
            with self.subTest(names=names):
                self.same("import", (1, ["Ran 2 tests"], ["FAILED (errors=1)"],
                                     ["skips: 0 allowed"]), *names)

    def test_a_count_that_differs_in_its_process_is_an_error(self):
        root = self.tree("counted")
        run = self.run_(root, 2)
        err = run.stderr.decode("utf-8", "replace")
        self.assertEqual(run.returncode, 1, err)
        self.assertIn("ERROR: tests.test_counted: 2 tests in its process, 1 as this run "
                      "loaded it\n", err)
        self.assertTrue(err.splitlines()[-1].startswith("FAILED (errors=1"), err)

    def test_a_module_skipped_at_import_is_a_skip(self):
        self.same("modskip", (0, ["Ran 2 tests"], ["OK (skipped=1)"], ["skips: 1 allowed"]),
                  allow="1 whole module\n")

    def test_bytes_that_are_not_utf8_pass_through(self):
        par = self.same("bytes", (0, ["Ran 2 tests"], ["OK"], ["skips: 0 allowed"]))
        self.assertIn(b"raw fd 2 line \xff\xfe\n", par.stderr)

    def test_a_package_with_the_load_tests_recipe_runs_as_discovery_loaded_it(self):
        # R8: a worker loads its module with discovery's pattern and top-level folder, so
        # the recipe's discover runs (B1) and each test keeps the serial run's id (note 3)
        for case in ("recipe", "recipe-default"):
            with self.subTest(case=case):
                par = self.same(case, (0, ["Ran 2 tests"], ["OK"], ["skips: 0 allowed"]))
                self.assertEqual(self.seen(par)[5], ["id: tests.sub.test_y.Y.test_y",
                                                     "id: tests.test_ok.Y.test_y"])

    def test_a_process_that_exits_other_than_0_makes_the_run_red(self):
        # R9 (note 2): the serial run exits 7; the parallel run is red with one line
        root = self.tree("atexit")
        ser, par = self.run_(root, 1), self.run_(root, 2)
        err = par.stderr.decode("utf-8", "replace")
        self.assertEqual(ser.returncode, 7, ser.stderr)
        self.assertEqual(self.seen(par)[:5],
                         (1, ["Ran 2 tests"], ["FAILED (errors=1)"], ["skips: 0 allowed"],
                          ["ERROR: tests.test_ae: its process ended 7"]), err)


if __name__ == "__main__":
    unittest.main()
