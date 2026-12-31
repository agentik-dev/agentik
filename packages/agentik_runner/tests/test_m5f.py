"""The fixes ruled to M5 (brief M5f of r1-runner-core), each test red at the commit before its
fix: the landing's reads in a made-up repo in a temp folder (its own HOME and git identity)."""

import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_land import Scratch  # noqa: E402

from agentik_runner import land  # noqa: E402


class RequireSha(unittest.TestCase):
    """M5f-R1 (F3): the "already on main" read names the branch, so a tag `main` cannot win."""

    def test_a_sha_on_main_is_refused_with_a_tag_main_behind_it(self):
        s = Scratch()
        self.addCleanup(s.close)
        s.git(s.repo, "tag", "main", "HEAD")
        sha = s.commit(s.repo, "main moves", {"g.txt": "two\n"})
        s.git(s.repo, "branch", "-f", "feat-done", sha)
        with mock.patch.dict(os.environ, s.env, clear=True):
            with self.assertRaises(land.Red) as red:
                land.require_sha(s.repo, "feat-done", sha)
        self.assertEqual((red.exception.step, red.exception.note),
                         ("sha", "%s is already on main" % sha))


PACKAGE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "agentik_runner")
STEPS = {"at", "Red", "land.Red"}    # a step's name, "main", is no spelling of the branch


def strays(name):
    """The string constants `main` and `refs/heads/main` in a module, outside the two
    definitions and a step's name (the first argument of `at` or `Red`): (line, value) each."""
    import ast
    with open(os.path.join(PACKAGE, name), encoding="utf-8") as source:
        tree = ast.parse(source.read())
    kept = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and [getattr(t, "id", "") for t in node.targets] in (
                ["MAIN"], ["MAIN_NAME"]):
            kept.add(id(node.value))
        if isinstance(node, ast.Call) and node.args and \
                (getattr(node.func, "id", "") in STEPS or getattr(node.func, "attr", "") == "Red"):
            kept.add(id(node.args[0]))
    return [(node.lineno, node.value) for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and node.value in ("main", "refs/heads/main")
            and id(node) not in kept]


class Spelling(unittest.TestCase):
    """M5f-R2 (F4): one constant for the landing branch's ref, one for its short name."""

    def test_the_two_constants(self):
        self.assertEqual((land.MAIN, land.MAIN_NAME), ("refs/heads/main", "main"))

    def test_no_other_spelling_in_land_or_train(self):
        self.assertEqual({name: strays(name) for name in ("land.py", "train.py")},
                         {"land.py": [], "train.py": []})


class SignalStatus(unittest.TestCase):
    """M5f-R5 (F9): one helper for "a signal N reads 128 + N", process's; land's `run` calls it."""

    def test_the_helper(self):
        from agentik_runner import process
        self.assertEqual([process.exit_status(rc) for rc in (-9, -15, 0, 3, None)],
                         [137, 143, 0, 3, None])
        self.assertIs(process._status, process.exit_status)

    def test_land_run_calls_it(self):
        from agentik_runner import process
        seen = []

        def status(rc):
            seen.append(rc)
            return 128 - rc if rc < 0 else rc
        with mock.patch.object(process, "exit_status", status):
            code = land.run(os.getcwd(), sys.executable, "-c",
                            "import os, signal; os.kill(os.getpid(), signal.SIGTERM)")
        self.assertEqual((code, seen), (143, [-15]))


STAMP_MAKEFILE = "check:\n\t@sh ./check.sh\nstamp:\n\t@sh ./stamp.sh \"$(STAMP_VERSION)\"\n"
# scripts/stamp's rule where no plugin path changed: the version stays, but STAMP_VERSION's
STAMP_SH = ("[ -z \"$1\" ] && exit 0\n"
            "printf '{\\n  \"name\": \"pear\",\\n  \"version\": \"%s\"\\n}\\n' \"$1\" > "
            "plugin/.claude-plugin/plugin.json\n")


class EqualVersion(unittest.TestCase):
    """M5f-R6 (n621): a branch's version is kept only above main's; equal is stamped anew."""

    def manifest(self, version):
        return '{\n  "name": "pear",\n  "version": "%s"\n}\n' % version

    def test_a_branch_at_main_s_version_lands_with_a_new_version(self):
        s = Scratch(makefile=STAMP_MAKEFILE)
        self.addCleanup(s.close)
        os.makedirs(os.path.join(s.repo, "plugin", ".claude-plugin"))
        s.commit(s.repo, "the plugin", {"plugin/.claude-plugin/plugin.json": self.manifest("0.1.0"),
                                        "stamp.sh": STAMP_SH})
        s.git(s.tree, "merge", "-q", "--ff-only", "main")
        sha = s.work()
        p = s.land(sha)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(s.git(s.repo, "show", "main:plugin/.claude-plugin/plugin.json"),
                         self.manifest("0.1.1").strip())

    def test_the_floor(self):
        self.assertEqual(land.next_version("2.0.0-alpha.299"), "2.0.0-alpha.300")
        self.assertEqual(land.next_version("0.1.9"), "0.1.10")


MANIFEST = "plugin/.claude-plugin/plugin.json"
TRAIN = ("import sys\n"
         "from agentik_runner import train\n"
         "sys.exit(train.main(sys.argv[1:]))\n")


def manifest(version):
    return '{\n  "name": "pear",\n  "version": "%s"\n}\n' % version


def below(branch="feat"):
    """Main at 0.1.0 with a stamp target, the branch cut there; the test then steps main to
    0.1.1 (another row landed while the branch was built)."""
    s = Scratch(makefile=STAMP_MAKEFILE, branch=branch)
    os.makedirs(os.path.join(s.repo, "plugin", ".claude-plugin"))
    s.commit(s.repo, "the plugin", {MANIFEST: manifest("0.1.0"), "stamp.sh": STAMP_SH})
    s.git(s.tree, "merge", "-q", "--ff-only", "main")
    return s


class BelowVersion(unittest.TestCase):
    """M5f-R6b (review 1, F1): a branch whose version is not above main's, below as well as
    equal, lands with the next version after main's, on the single landing's road and a
    train car's alike."""

    def test_a_branch_below_main_s_version_lands_above_it(self):
        s = below()
        self.addCleanup(s.close)
        s.commit(s.repo, "main's own step", {MANIFEST: manifest("0.1.1")})
        sha = s.work({"d.txt": "doc\n"})
        p = s.land(sha)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(s.git(s.repo, "show", "main:" + MANIFEST), manifest("0.1.2").strip())

    def test_train_cars_below_main_s_version_land_above_it(self):
        s = below("one")
        self.addCleanup(s.close)
        two = os.path.join(s.top, "tree-two")
        s.git(s.repo, "worktree", "add", "-q", "-b", "two", two)
        message2 = os.path.join(s.top, "merge-two")
        with open(message2, "w") as fh:
            fh.write("Merge two: the second change\n")
        s.commit(s.repo, "main's own step", {MANIFEST: manifest("0.1.1")})
        one = s.work({"d.txt": "doc\n"})
        second = s.commit(two, "the second", {"e.txt": "doc\n"})
        p = subprocess.run([sys.executable, "-c", TRAIN, s.repo, "one", one, s.message,
                            "two", second, message2], cwd=s.top, env=s.env,
                           capture_output=True, text=True, timeout=90)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual([s.git(s.repo, "show", rev + ":" + MANIFEST)
                          for rev in ("main^1", "main")],
                         [manifest("0.1.2").strip(), manifest("0.1.3").strip()])

    def test_the_stamp_note_s_words(self):
        # M5f-R6c (review 1, note 3): above main's, the branch's version kept, as at M5's base;
        # below, the version the landing gives
        for version, files, words, lands in (
                ("0.2.0", {MANIFEST: manifest("0.2.0"), "d.txt": "doc\n"},
                 ", the branch's version 0.2.0 kept", "0.2.0"),
                ("0.1.0", {"d.txt": "doc\n"}, ", STAMP_VERSION 0.1.2 given", "0.1.2")):
            with self.subTest(branch=version):
                s = below()
                self.addCleanup(s.close)
                s.commit(s.repo, "main's own step", {MANIFEST: manifest("0.1.1")})
                p = s.land(s.work(files))
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertIn("land-step: stamp: make stamp in %s%s\n" % (s.tree, words), p.stderr)
                self.assertEqual(s.git(s.repo, "show", "main:" + MANIFEST),
                                 manifest(lands).strip())


class PlainKept(unittest.TestCase):
    """M5f-R8 (M4-N3): the seam's `kept` takes a keyword `main=True`; the plain object returns
    what it returns today."""

    def test_the_keyword(self):
        import inspect
        param = inspect.signature(land.PlainChecks.kept).parameters["main"]
        self.assertEqual((param.kind, param.default), (param.POSITIONAL_OR_KEYWORD, True))
        for main in (True, False):
            self.assertEqual(land.PlainChecks().kept("r", "repo", "t", "b", "g", "h", "o",
                                                     main=main), (None, "no kept record"))


if __name__ == "__main__":
    unittest.main()
