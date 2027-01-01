"""The Makefile's harness (ADV11-1, ADV11-2) and its `decisions` step.

Each test copies `Makefile`, `src/`, `plugin/lib/` and the harness (tests/run.py, gates.py,
skips.allow) into a temp repo and runs `make PY=<this python> <goal>` there.
`test` runs the runner and skip pin extracted at the base: HEAD on main, the
merge base with `main` on a branch, and no `main` is exit 2. Neither the
command line nor the environment moves the base; DECISIONS_BASE is the one
validated pin. `decisions` runs `render --check` when the repo keeps a ledger.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.hermetic import REPO, SAMPLE, Hermetic

PASSING = ("import unittest\n\n\nclass T(unittest.TestCase):\n"
           "    def test_runs(self):\n        self.assertTrue(True)\n")
SKIPPING = ("import unittest\n\n\nclass S(unittest.TestCase):\n"
            "    @unittest.skip('probe')\n    def test_skips(self):\n        pass\n")
FAILING = ("import unittest\n\n\nclass F(unittest.TestCase):\n"
           "    def test_fails(self):\n        self.fail('forged')\n")


class Install(unittest.TestCase):
    """d25: `make install` refuses a dirty tree, then runs the plugin's install-cli under PREFIX,
    by default HOME/.local; a clone of HEAD, a temp HOME, PATH=/usr/bin:/bin."""

    def setUp(self):
        self.t = os.path.realpath(tempfile.mkdtemp(prefix="decisions-install-"))
        self.addCleanup(shutil.rmtree, self.t, True)
        # mr2-decisions: REPO is a folder of a larger repo; clone its git top, then work in
        # the clone's copy of this folder
        top, prefix = subprocess.run(["git", "rev-parse", "--show-toplevel", "--show-prefix"],
                                     cwd=REPO, check=True, capture_output=True, text=True,
                                     timeout=60).stdout.split("\n")[:2]
        subprocess.run(["git", "clone", "-q", top, os.path.join(self.t, "clone")], check=True,
                       capture_output=True, timeout=60)
        self.clone = os.path.join(self.t, "clone", prefix)
        self.home = os.path.join(self.t, "home")
        os.makedirs(self.home)

    def make(self, *argv):
        return subprocess.run(["make", "-s", "install"] + list(argv), cwd=self.clone,
                              env={"HOME": self.home, "PATH": "/usr/bin:/bin"},
                              capture_output=True, text=True, timeout=120)

    def version(self, launcher):
        return subprocess.run([launcher, "--version"], env={"HOME": self.home, "PATH": "/usr/bin:/bin"},
                              capture_output=True, text=True, timeout=60).stdout

    def test_a_clean_tree_installs_under_home_then_prefix(self):
        run = self.make()
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        bindir = os.path.join(self.home, ".local", "bin")
        # ak10-sync: the synced module writes the old-name link only where one stands (GUIDE §10)
        self.assertFalse(os.path.lexists(os.path.join(bindir, "decisions")))
        self.assertTrue(os.access(os.path.join(bindir, "agentik"), os.X_OK))
        self.assertTrue(self.version(os.path.join(bindir, "agentik-decisions")).startswith(
            "agentik-decisions "))
        prefix = os.path.join(self.t, "p")
        run = self.make("PREFIX=" + prefix)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertTrue(os.access(os.path.join(prefix, "bin", "agentik-decisions"), os.X_OK))
        self.assertTrue(os.path.isdir(os.path.join(prefix, "share", "agentik-decisions")))

    def test_a_dirty_tree_is_refused_and_writes_nothing(self):
        with open(os.path.join(self.clone, "stray"), "w", encoding="utf-8") as handle:
            handle.write("x\n")
        run = self.make()
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertIn("install: refused", run.stderr)
        self.assertEqual(os.listdir(self.home), [])


class Gate(Hermetic):

    BRANCH = "main"
    # True: the first commit holds no harness, and a second commit adds it
    HARNESS_LATER = False

    def setUp(self):
        super().setUp()
        # p1a: the recipe under test runs its fake suite in one process, as these tests
        # (n275's pids and partial output among them) read it; Hermetic restores the variable
        os.environ["DECISIONS_TEST_JOBS"] = "1"
        self.root = tempfile.mkdtemp(prefix="decisions-makefile-")
        self.addCleanup(shutil.rmtree, self.root, True)
        shutil.copy(os.path.join(REPO, "Makefile"), self.root)
        for rel in ("src", os.path.join("plugin", "lib")):
            shutil.copytree(os.path.join(REPO, rel), os.path.join(self.root, rel),
                            ignore=shutil.ignore_patterns("__pycache__"))
        self.git("init", "-q", "-b", self.BRANCH)
        self.git("config", "maintenance.auto", "false")  # no background repack while it is removed
        self.git("config", "gc.auto", "0")
        if self.HARNESS_LATER:
            self.commit("base")
        os.makedirs(os.path.join(self.root, "tests"))
        for name in ("run.py", "gates.py"):
            shutil.copy(os.path.join(REPO, "tests", name), os.path.join(self.root, "tests"))
        self.write(os.path.join("tests", "__init__.py"), "")
        self.write(os.path.join("tests", "skips.allow"), "# none\n")
        self.write(os.path.join("tests", "test_tiny.py"), PASSING)
        self.commit("harness")

    def git(self, *argv):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t"] + list(argv),
                              cwd=self.root, check=True, capture_output=True, text=True,
                              timeout=30).stdout.strip()

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-qm", message)

    def write(self, relpath, text):
        with open(os.path.join(self.root, relpath), "w", encoding="utf-8") as handle:
            handle.write(text)

    def make(self, *argv, env=None):
        environ = dict(os.environ, **(env or {}))
        return subprocess.run(["make", "--no-print-directory", "PY=" + sys.executable]
                              + list(argv), cwd=self.root, capture_output=True, text=True,
                              timeout=120, env=environ)

    def assertRecipe(self, run, code):
        """make exits 2 on any failed recipe; the recipe's own code is in `Error N`."""
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertRegex(run.stderr, r"make: \*\*\* \[\w+\] Error %d\n" % code)


class NoMain(Gate):

    BRANCH = "trunk"

    def test_no_main_fails_early(self):
        run = self.make("test")
        self.assertRecipe(run, 2)
        self.assertIn("harness: no merge base with main", run.stderr)
        self.assertNotIn("tests/run.py at", run.stdout)


class OnMain(Gate):

    def test_committed_gates_reject_both_broken_extensionless_scripts(self):
        # The fixture committed the candidate harness. A working copy cannot
        # replace it with a no-op, even when the scripts themselves are dirty.
        revision = self.git("rev-parse", "HEAD")
        self.write("tests/gates.py", "")
        os.makedirs(os.path.join(self.root, "scripts"))
        scripts = ("scripts/readme-render", "plugin/lib/agentik-decisions")
        for path in scripts:
            self.write(path, "if (\n")
        run = self.make("gates")
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertIn("gates: tests/gates.py at " + revision, run.stdout)
        for path in scripts:
            self.assertIn("gate: %s is not 3.12-compatible" % path, run.stderr)

    def test_main_runs_the_harness_at_head(self):
        run = self.make("test")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("test: tests/run.py at %s" % self.git("rev-parse", "HEAD"), run.stdout)


# p1a: each module appends `<module> <pid>` to the file P1A_PIDS names
PID_MODULE = ("import os\nimport unittest\n\n\nclass P(unittest.TestCase):\n"
              "    def test_pid(self):\n"
              "        with open(os.environ['P1A_PIDS'], 'a') as handle:\n"
              "            handle.write('%s %d\\n' % (__name__, os.getpid()))\n")


class Jobs(Gate):
    """p1a: `make test` exports DECISIONS_TEST_JOBS, 8 unless set, so each pass runs each
    module in its own process; DECISIONS_TEST_JOBS=1 keeps each pass one process."""

    def setUp(self):
        super().setUp()
        for name in ("test_pa", "test_pb"):
            self.write(os.path.join("tests", name + ".py"), PID_MODULE)
        self.commit("pid modules")
        self.pids = os.path.join(self.root, "pids")
        del os.environ["DECISIONS_TEST_JOBS"]

    def records(self, *argv):
        run = self.make("test", *argv, env={"P1A_PIDS": self.pids})
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        with open(self.pids, encoding="utf-8") as handle:
            lines = [line.split() for line in handle.read().splitlines()]
        # the venv pass and the floor pass, each module once in each
        self.assertEqual(sorted(name for name, _ in lines),
                         ["tests.test_pa", "tests.test_pa", "tests.test_pb", "tests.test_pb"])
        return run, {pid for _, pid in lines}

    def test_the_default_is_one_process_per_module(self):
        run, pids = self.records()
        self.assertEqual(len(pids), 4, run.stdout + run.stderr)
        self.assertIn("Ran 3 tests in", run.stderr)

    def test_one_on_the_command_line_is_one_process_per_pass(self):
        run, pids = self.records("DECISIONS_TEST_JOBS=1")
        self.assertEqual(len(pids), 2, run.stdout + run.stderr)

    def test_one_in_the_environment_is_one_process_per_pass(self):
        os.environ["DECISIONS_TEST_JOBS"] = "1"
        run, pids = self.records()
        self.assertEqual(len(pids), 2, run.stdout + run.stderr)

    def test_one_cpu_of_the_gate_is_one_process_per_pass(self):
        # p1a R5: unset, the count follows the gate's AGENTIK_CPUS
        os.environ["AGENTIK_CPUS"] = "1"
        run, pids = self.records()
        self.assertEqual(len(pids), 2, run.stdout + run.stderr)

    def jobs(self, *argv):
        """The count the Makefile exports, read by a second makefile's goal."""
        self.write("show.mk", "show-jobs:\n\t@echo \"jobs=$$DECISIONS_TEST_JOBS\"\n")
        run = self.make("-f", "Makefile", "-f", "show.mk", "show-jobs", *argv)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        return run.stdout.strip()

    def test_the_count_follows_the_gates_cpus(self):
        # p1a R5: min(8, max(1, int(AGENTIK_CPUS))) when DECISIONS_TEST_JOBS is unset;
        # a value int() refuses keeps the default
        for cpus, want in ((None, 8), ("4", 4), ("1", 1), ("8", 8), ("64", 8), ("0", 1),
                           ("-2", 1), (" 3 ", 3), ("", 8), ("many", 8)):
            with self.subTest(cpus=cpus):
                os.environ.pop("AGENTIK_CPUS", None)
                if cpus is not None:
                    os.environ["AGENTIK_CPUS"] = cpus
                self.assertEqual(self.jobs(), "jobs=%d" % want)
        self.assertEqual(self.jobs("AGENTIK_CPUS=2"), "jobs=2")

    def test_a_set_count_wins_over_the_gates_cpus(self):
        os.environ["AGENTIK_CPUS"] = "4"
        self.assertEqual(self.jobs("DECISIONS_TEST_JOBS=3"), "jobs=3")
        os.environ["DECISIONS_TEST_JOBS"] = "5"
        self.assertEqual(self.jobs(), "jobs=5")


class OverrideIgnored(Gate):

    def setUp(self):
        super().setUp()
        self.git("checkout", "-qb", "work")
        self.base = self.git("rev-parse", "HEAD")

    def test_the_command_line_is_ignored(self):
        run = self.make("-n", "test", "HARNESS_REV=bogus")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn("bogus", run.stdout)
        self.assertIn('harness="%s"' % self.base, run.stdout)

    def test_the_environment_is_ignored(self):
        run = self.make("-n", "test", env={"HARNESS_REV": "bogus"})
        self.assertNotIn("bogus", run.stdout)


class Harness(Gate):
    """ADV11-1: the base's runner and skip pin over the branch tree."""

    HARNESS_LATER = True

    def setUp(self):
        super().setUp()
        self.git("checkout", "-qb", "work")
        self.base = self.git("rev-parse", "HEAD")

    def forge_runner(self):
        """A branch whose runner passes anything, and a failing test beside it."""
        self.write(os.path.join("tests", "run.py"), "import sys\nsys.exit(0)\n")
        self.write(os.path.join("tests", "test_forged.py"), FAILING)

    def test_a_forged_runner_on_the_branch_reads_red(self):
        self.forge_runner()
        self.commit("forged runner")
        run = self.make("test")
        self.assertRecipe(run, 1)
        self.assertIn("FAILED", run.stderr)

    def test_a_moved_main_under_the_pin_reads_red(self):
        self.forge_runner()
        self.commit("forged")
        self.git("update-ref", "refs/heads/main", "HEAD")
        moved = self.make("test")
        self.assertEqual(moved.returncode, 0, moved.stdout + moved.stderr)
        run = self.make("test", env={"DECISIONS_BASE": self.base})
        self.assertRecipe(run, 1)

    def test_a_pin_off_the_history_is_two(self):
        self.git("checkout", "-q", "--orphan", "side")
        self.commit("off the history")
        side = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "work")
        run = self.make("test", env={"DECISIONS_BASE": side})
        self.assertRecipe(run, 2)
        self.assertIn("DECISIONS_BASE %s is not an ancestor of HEAD" % side, run.stderr)
        bogus = self.make("test", "DECISIONS_BASE=no-such-rev")
        self.assertRecipe(bogus, 2)
        self.assertIn("DECISIONS_BASE no-such-rev is not a commit", bogus.stderr)

    def test_the_base_skip_pin_wins(self):
        green = self.make("test")
        self.assertEqual(green.returncode, 0, green.stdout + green.stderr)
        self.write(os.path.join("tests", "skips.allow"), "1 probe\n")
        self.write(os.path.join("tests", "test_skip.py"), SKIPPING)
        self.commit("raise the pin")
        run = self.make("test")
        self.assertRecipe(run, 1)
        self.assertIn("skips: probe counted 1, pinned 0", run.stdout)

    def test_a_harness_path_absent_at_the_base_is_two(self):
        first = self.git("rev-list", "--max-parents=0", "HEAD")
        run = self.make("test", env={"DECISIONS_BASE": first})
        self.assertRecipe(run, 2)
        self.assertIn("harness: tests/run.py absent at %s" % first, run.stderr)


class DecisionsStep(Gate):
    """`make decisions`: absent ledger says so; fresh is 0; stale is red with the diff."""

    def test_no_ledger(self):
        run = self.make("decisions")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("decisions: no DECISIONS.md, no block to check", run.stdout)

    def test_fresh_then_stale(self):
        shutil.copy(SAMPLE, os.path.join(self.root, "DECISIONS.md"))
        # dc2 R7: init adds the block; render rewrites one that is there
        render = subprocess.run([sys.executable, "src/decisions.py", "init", "--ledger",
                                 "DECISIONS.md"], cwd=self.root, capture_output=True, text=True,
                                timeout=60)
        self.assertEqual(render.returncode, 0, render.stderr)
        fresh = self.make("decisions")
        self.assertEqual(fresh.returncode, 0, fresh.stdout + fresh.stderr)
        self.assertIn("decisions: render --check", fresh.stdout)
        claude = os.path.join(self.root, "CLAUDE.md")
        with open(claude, encoding="utf-8") as handle:
            text = handle.read()
        with open(claude, "w", encoding="utf-8") as handle:
            handle.write(text.replace("- 4 Tests first (Build)\n", ""))
        red = self.make("decisions")
        self.assertRecipe(red, 1)
        self.assertIn("+- 4 Tests first (Build)", red.stdout)
