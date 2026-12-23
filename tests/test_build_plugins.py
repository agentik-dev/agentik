"""Tests of scripts/build-plugins: each plugin's committed bundle, plugin/lib/_vendor/, from bundles.tsv.

A fixture repo: a package component k (packages/k, its package k/), a plugin p that depends on k,
a plugin q that depends on nothing, a component r under plugins/ that depends on k and has no
plugin/lib/; bundles.tsv gives p the member k. Each line --check prints names the plugin, then
what it found and the file's path from the tree's top. The script runs with the
fixture as its working directory and finds the tree's top there."""

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "build-plugins"
COMPONENTS = ("# name\tprefix\tsource\nk\tpackages/k\tsrc-k\np\tplugins/p\tsrc-p\nq\tplugins/q\tsrc-q\n"
              "r\tplugins/r\tsrc-r\n")
DEPENDS = "# name\tdepends on\nk\np\tk\nq\nr\tk\n"
BUNDLES = "# plugin\tmember\tsource\np\tk\tpackages/k/k\n"
VENDOR = "plugins/p/plugin/lib/_vendor"


sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_import import ENV  # noqa: E402  (a fixed author and no global git config)


def git(root, *args):
    subprocess.run(["git", "-C", str(root)] + list(args), check=True, env=ENV,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Fixture(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(os.path.realpath(self._tmp.name)) / "repo"
        self.make(self.root)

    def tearDown(self):
        self._tmp.cleanup()

    def make(self, root, bundles=BUNDLES):
        root.mkdir(parents=True)
        (root / "scripts").mkdir()
        shutil.copy(ROOT / "scripts" / "importlock.py", root / "scripts" / "importlock.py")
        (root / "components.tsv").write_text(COMPONENTS)
        (root / "depends.tsv").write_text(DEPENDS)
        (root / "bundles.tsv").write_text(bundles)
        pkg = root / "packages" / "k" / "k"
        (pkg / "sub").mkdir(parents=True)
        (pkg / "__init__.py").write_text('__version__ = "1.0"\n')
        (pkg / "mod.py").write_text("X = 1\n")
        (pkg / "sub" / "deep.py").write_text("Y = 2\n")
        for name in ("p", "q"):
            (root / "plugins" / name / "plugin" / "lib").mkdir(parents=True)
            (root / "plugins" / name / "plugin" / "lib" / "own.py").write_text("# own\n")
        (root / "plugins" / "r").mkdir()
        (root / "plugins" / "r" / "README.md").write_text("# r has no plugin/lib/\n")
        git(root, "init", "-q", "-b", "main")
        git(root, "add", ".")
        git(root, "commit", "-q", "-m", "fixture")

    def commit_bundle(self, message="the bundle"):
        """Commit what _vendor/ holds on disk, its removals and modes included."""
        git(self.root, "add", "-A", "-f", "--", VENDOR)
        git(self.root, "commit", "-q", "-m", message)

    def run_it(self, *args, root=None):
        return subprocess.run([sys.executable, str(SCRIPT)] + list(args), cwd=str(root or self.root),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def digest(self, root):
        h = hashlib.sha256()
        base = root / VENDOR
        for here, dirs, names in os.walk(base):
            dirs.sort()
            for n in sorted(names):
                p = Path(here) / n
                h.update(str(p.relative_to(base)).encode() + b"\0")
                h.update(oct(os.lstat(p).st_mode).encode() + b"\0" + p.read_bytes())
        return h.hexdigest()


class BuildAndCheckTest(Fixture):
    def test_no_bundle_yet_is_red_with_each_path_named(self):
        r = self.run_it("--check")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("p: missing %s/k/mod.py" % VENDOR, r.stdout.splitlines())
        self.assertIn("p: missing %s/MANIFEST.sha256" % VENDOR, r.stdout.splitlines())

    def test_a_rebuild_leaves_no_diff_and_the_check_is_green(self):
        self.assertEqual(self.run_it().returncode, 0)
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "bundle")
        r = self.run_it()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("unchanged", r.stdout)
        status = subprocess.run(["git", "-C", str(self.root), "status", "--porcelain"],
                                stdout=subprocess.PIPE, text=True).stdout
        self.assertEqual(status, "")
        r = self.run_it("--check")
        self.assertEqual((r.returncode, r.stdout.strip()),
                         (0, "build-plugins: p: %s is the build, 4 files" % VENDOR))

    def test_the_bundle_holds_the_package_and_a_manifest_and_no_other_plugin_gets_one(self):
        self.run_it()
        names = sorted(str(p.relative_to(self.root / VENDOR)) for p in (self.root / VENDOR).rglob("*")
                       if p.is_file())
        self.assertEqual(names, ["MANIFEST.sha256", "k/__init__.py", "k/mod.py", "k/sub/deep.py"])
        manifest = (self.root / VENDOR / "MANIFEST.sha256").read_text().splitlines()
        self.assertEqual(manifest[0], "# k packages/k/k")
        self.assertEqual(manifest[2], "%s  k/mod.py" % hashlib.sha256(b"X = 1\n").hexdigest())
        self.assertFalse((self.root / "plugins/q/plugin/lib/_vendor").exists())
        for p in (self.root / VENDOR).rglob("*"):
            self.assertEqual(os.lstat(p).st_mode & 0o777, 0o755 if p.is_dir() else 0o644, p)

    def test_an_edit_of_a_bundle_member_is_red_and_named(self):
        self.run_it()
        self.commit_bundle()   # R5: --check judges HEAD's tree
        (self.root / VENDOR / "k" / "mod.py").write_text("X = 2\n")
        self.commit_bundle("an edit of a member")
        r = self.run_it("--check")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.splitlines(), ["p: differs %s/k/mod.py" % VENDOR])

    def test_an_edit_of_a_source_without_a_rebuild_is_red(self):
        self.run_it()
        self.commit_bundle()   # R5: --check judges HEAD's tree
        (self.root / "packages/k/k/sub/deep.py").write_text("Y = 3\n")
        git(self.root, "commit", "-q", "-am", "the source changes")   # R9: --check reads HEAD
        r = self.run_it("--check")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.splitlines(), ["p: differs %s/MANIFEST.sha256" % VENDOR,
                                                 "p: differs %s/k/sub/deep.py" % VENDOR])
        self.run_it()
        self.commit_bundle("the rebuild")
        self.assertEqual(self.run_it("--check").returncode, 0)

    def test_an_extra_file_a_lost_file_and_an_executable_bit_are_each_red(self):
        self.run_it()
        self.commit_bundle()   # R5: --check judges HEAD's tree
        (self.root / VENDOR / "k" / "stray.py").write_text("")
        (self.root / VENDOR / "k" / "__init__.py").unlink()
        os.chmod(self.root / VENDOR / "k" / "mod.py", 0o755)
        self.commit_bundle("a stray, a loss and a bit")
        r = self.run_it("--check")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.splitlines(), ["p: missing %s/k/__init__.py" % VENDOR,
                                                 "p: mode %s/k/mod.py" % VENDOR,
                                                 "p: extra %s/k/stray.py" % VENDOR])

    def test_bytecode_is_neither_copied_nor_red(self):
        (self.root / "packages/k/k/__pycache__").mkdir()
        (self.root / "packages/k/k/__pycache__/mod.cpython-39.pyc").write_bytes(b"\0")
        self.run_it()
        self.commit_bundle()   # R5: --check judges HEAD's tree
        (self.root / VENDOR / "k" / "__pycache__").mkdir()
        self.assertEqual(self.run_it("--check").returncode, 0)

    def test_a_tracked_file_under_a_bundles_bytecode_folder_is_extra(self):
        # Review 1's B3, first reproduction: a file the source does not hold, committed with -f
        # under _vendor/**/__pycache__/, and a bytecode file beside it; each is named `extra`.
        self.run_it()
        self.commit_bundle()   # R5: --check judges HEAD's tree
        cache = self.root / VENDOR / "k" / "__pycache__"
        cache.mkdir()
        (cache / "shadow.py").write_text("S = 1\n")
        (cache / "mod.cpython-312.pyc").write_bytes(b"\0")
        git(self.root, "add", "-f", VENDOR + "/k/__pycache__")
        git(self.root, "commit", "-q", "-m", "a file the source does not hold")
        r = self.run_it("--check")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines(), [
            "p: extra " + VENDOR + "/k/__pycache__",
            "p: extra " + VENDOR + "/k/__pycache__/mod.cpython-312.pyc",
            "p: extra " + VENDOR + "/k/__pycache__/shadow.py"])

    def test_a_committed_bytecode_folder_is_the_checks_to_report_and_a_build_passes_it_over(self):
        # B3, second reproduction, as R10 rules it: a build passes over a real bytecode folder
        # from the disk alone, so the committed one stays red in --check until its removal is
        # committed; the check is then green.
        self.run_it()
        self.commit_bundle()   # R5: --check judges HEAD's tree
        cache = self.root / VENDOR / "k" / "__pycache__"
        cache.mkdir()
        (cache / "shadow.py").write_text("S = 1\n")
        git(self.root, "add", "-f", VENDOR + "/k/__pycache__/shadow.py")
        git(self.root, "commit", "-q", "-m", "a file the source does not hold")
        r = self.run_it()
        self.assertEqual((r.returncode, r.stdout.strip()),
                         (0, "build-plugins: p: %s unchanged, 4 files" % VENDOR), r.stderr)
        self.assertTrue((cache / "shadow.py").exists())
        r = self.run_it("--check")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines(), ["p: extra " + VENDOR + "/k/__pycache__",
                                                 "p: extra " + VENDOR + "/k/__pycache__/shadow.py"])
        git(self.root, "rm", "-q", "-r", "--", VENDOR + "/k/__pycache__")
        git(self.root, "commit", "-q", "-m", "the bytecode folder goes")
        self.assertEqual(self.run_it("--check").returncode, 0)

    def gitlink(self, rel, files):
        """A nested repository at rel below the tree's top, holding files, committed as a gitlink."""
        nest = self.root / rel
        nest.mkdir(parents=True, exist_ok=True)
        git(nest, "init", "-q", ".")
        for name, text in files.items():
            (nest / name).write_text(text)
        git(nest, "add", "-f", ".")
        git(nest, "commit", "-q", "-m", "inner")
        git(self.root, "add", "-f", rel)
        git(self.root, "commit", "-q", "-m", "a gitlink in the bundle")
        mode = subprocess.run(["git", "-C", str(self.root), "ls-files", "-s", "--", rel],
                              stdout=subprocess.PIPE, text=True).stdout.split(" ")[0]
        self.assertEqual(mode, "160000")

    def test_a_tracked_link_named_like_a_bytecode_folder_is_extra_and_a_build_drops_it(self):
        # Review 2's B2, A1 and A2: a tracked link to a folder, named __pycache__, has no tracked
        # path below it, and is still no file the source holds (R23).
        self.run_it()
        self.commit_bundle()   # R5: --check judges HEAD's tree
        os.symlink("sub", str(self.root / VENDOR / "k" / "__pycache__"))   # a folder the build holds
        git(self.root, "add", "-f", VENDOR + "/k/__pycache__")
        git(self.root, "commit", "-q", "-m", "a link named __pycache__")
        r = self.run_it("--check")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines(), ["p: extra " + VENDOR + "/k/__pycache__"])
        self.assertEqual(self.run_it().returncode, 0)
        self.assertFalse(os.path.lexists(str(self.root / VENDOR / "k" / "__pycache__")))
        # R37, R5: HEAD still holds the link, so the check stays red until the drop is committed.
        r = self.run_it("--check")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines(), ["p: extra " + VENDOR + "/k/__pycache__"])
        git(self.root, "rm", "-q", "--cached", VENDOR + "/k/__pycache__")
        git(self.root, "commit", "-q", "-m", "the build dropped the link")
        self.assertEqual(self.run_it("--check").returncode, 0)

    def test_a_tracked_gitlink_named_like_a_bytecode_folder_is_extra(self):
        # Review 2's B2, C1.
        self.run_it()
        self.commit_bundle()   # R5: --check judges HEAD's tree
        self.gitlink(VENDOR + "/k/__pycache__", {"x.py": "X = 1\n"})
        r = self.run_it("--check")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines(), ["p: extra " + VENDOR + "/k/__pycache__"])

    def test_a_tracked_gitlink_at_a_folder_the_build_holds_is_extra_whatever_its_name(self):
        # R23: a gitlink is extra whatever its name, even where its files are the build's bytes;
        # it is never walked into, so the files the build puts below it are missing from the tree.
        self.run_it()
        self.commit_bundle()   # R5: --check judges HEAD's tree
        shutil.rmtree(str(self.root / VENDOR / "k" / "sub"))
        git(self.root, "rm", "-r", "-q", "--cached", VENDOR + "/k/sub")
        self.gitlink(VENDOR + "/k/sub", {"deep.py": "Y = 2\n"})
        r = self.run_it("--check")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines(), ["p: missing " + VENDOR + "/k/sub/deep.py",
                                                 "p: extra " + VENDOR + "/k/sub"])

    def test_vendor_itself_tracked_as_a_gitlink_or_a_link_is_extra_whatever_the_tree_holds(self):
        # Review 3's B2, F1 (R30): the commit holds `_vendor` itself as a gitlink (or a link) and
        # no file of the bundle, while the working tree keeps the plain folder of the build.
        self.run_it()
        git(self.root, "add", "-f", VENDOR)
        git(self.root, "commit", "-q", "-m", "the bundle")
        self.assertEqual(self.run_it("--check").returncode, 0)
        head = subprocess.run(["git", "-C", str(self.root), "rev-parse", "HEAD"], env=ENV,
                              stdout=subprocess.PIPE, text=True, check=True).stdout.strip()
        blob = subprocess.run(["git", "-C", str(self.root), "hash-object", "-w", "--stdin"], env=ENV,
                              input="elsewhere", stdout=subprocess.PIPE, text=True,
                              check=True).stdout.strip()
        for mode, sha in (("160000", head), ("120000", blob)):
            with self.subTest(mode=mode):
                git(self.root, "rm", "-r", "-q", "--cached", VENDOR)
                git(self.root, "update-index", "--add", "--cacheinfo", "%s,%s,%s" % (mode, sha, VENDOR))
                git(self.root, "commit", "-q", "-m", "_vendor is mode " + mode)
                listed = subprocess.run(["git", "-C", str(self.root), "ls-files", "-s", "--", VENDOR],
                                        env=ENV, stdout=subprocess.PIPE, text=True).stdout
                self.assertEqual([line.split(" ")[0] for line in listed.splitlines()], [mode])
                self.assertTrue(os.path.isdir(str(self.root / VENDOR)))
                self.assertFalse(os.path.islink(str(self.root / VENDOR)))
                r = self.run_it("--check")
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertEqual(r.stdout.splitlines(), ["p: extra " + VENDOR])
                git(self.root, "rm", "-q", "--cached", VENDOR)
                git(self.root, "add", "-f", VENDOR)
                git(self.root, "commit", "-q", "-m", "the bundle again")
                self.assertEqual(self.run_it("--check").returncode, 0)

    def test_a_file_of_the_build_tracked_as_a_link_or_a_gitlink_is_extra_whatever_the_tree_holds(self):
        # Review 4's N1 (R37): the commit holds a file of the build as a link or a gitlink while
        # the working tree keeps the build's plain file there; each is red, as a fresh clone is.
        self.run_it()
        git(self.root, "add", "-f", VENDOR)
        git(self.root, "commit", "-q", "-m", "the bundle")
        self.assertEqual(self.run_it("--check").returncode, 0)

        def out(*args):
            return subprocess.run(["git", "-C", str(self.root)] + list(args), env=ENV, input="elsewhere",
                                  stdout=subprocess.PIPE, text=True, check=True).stdout
        head = out("rev-parse", "HEAD").strip()
        blob = out("hash-object", "-w", "--stdin").strip()
        for mode, sha, name in (("120000", blob, "k/mod.py"), ("160000", head, "k/mod.py"),
                                ("120000", blob, "MANIFEST.sha256")):
            with self.subTest(mode=mode, name=name):
                path = VENDOR + "/" + name
                was = out("ls-files", "-s", "--", path).split(" ")
                self.assertEqual(was[0], "100644")
                git(self.root, "update-index", "--cacheinfo", "%s,%s,%s" % (mode, sha, path))
                git(self.root, "commit", "-q", "-m", "%s is mode %s" % (name, mode))
                try:
                    self.assertEqual(out("ls-files", "-s", "--", path).split(" ")[0], mode)
                    self.assertTrue(os.path.isfile(str(self.root / path)))
                    self.assertFalse(os.path.islink(str(self.root / path)))
                    r = self.run_it("--check")
                    self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                    self.assertEqual(r.stdout.splitlines(), ["p: extra " + path])
                finally:
                    git(self.root, "update-index", "--cacheinfo", "100644,%s,%s" % (was[1], path))
                    git(self.root, "commit", "-q", "-m", "%s a file again" % name)
                self.assertEqual(self.run_it("--check").returncode, 0)

    def test_the_check_writes_no_bytecode_under_an_interpreter_with_no_prefix(self):
        # Review 1's N3: under a python that keeps its bytecode beside the source (no prefix, no
        # -B, no PYTHONDONTWRITEBYTECODE) the script's own import writes nothing in its tree.
        for name in ("build-plugins", "importlock.py"):
            shutil.copy(ROOT / "scripts" / name, self.root / "scripts" / name)
        git(self.root, "add", "scripts")
        git(self.root, "commit", "-q", "-m", "the script in the tree")
        self.run_it()
        git(self.root, "add", VENDOR)
        git(self.root, "commit", "-q", "-m", "the bundle")
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        code = ("import runpy, sys; sys.pycache_prefix = None; sys.dont_write_bytecode = False\n"
                "sys.argv = [sys.argv[1], '--check']; runpy.run_path(sys.argv[0], run_name='__main__')\n")
        r = subprocess.run([sys.executable, "-c", code, str(self.root / "scripts" / "build-plugins")],
                           cwd=str(self.root), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        left = subprocess.run(["git", "-C", str(self.root), "status", "--porcelain", "--ignored"],
                              stdout=subprocess.PIPE, text=True).stdout
        self.assertEqual(left, "")

    def test_an_untracked_source_file_is_not_a_member(self):
        (self.root / "packages/k/k/new.py").write_text("Z = 1\n")
        self.run_it()
        self.assertFalse((self.root / VENDOR / "k" / "new.py").exists())

    def test_two_builds_in_two_trees_are_equal_bytes(self):
        other = Path(self._tmp.name) / "other"
        self.make(other)
        self.run_it()
        os.utime(other / "packages/k/k/mod.py", (1, 1))   # a time differs; the bytes may not
        old = os.umask(0o002)
        try:
            self.run_it(root=other)
        finally:
            os.umask(old)
        self.assertEqual(self.digest(self.root), self.digest(other))

    def test_a_dropped_row_removes_the_bundle_and_check_finds_one_left(self):
        self.run_it()
        self.commit_bundle()   # R5: --check judges HEAD's tree
        (self.root / "bundles.tsv").write_text("# plugin\tmember\tsource\n")
        git(self.root, "commit", "-q", "-am", "the row goes")   # R9: --check reads HEAD's table
        r = self.run_it("--check")
        self.assertEqual(r.stdout.splitlines(), ["p: extra " + VENDOR])
        self.run_it()
        self.assertFalse((self.root / VENDOR).exists())

    def test_the_check_writes_nothing_in_the_tree(self):
        before = subprocess.run(["git", "-C", str(self.root), "status", "--porcelain", "--ignored"],
                                stdout=subprocess.PIPE, text=True).stdout
        self.run_it("--check")
        after = subprocess.run(["git", "-C", str(self.root), "status", "--porcelain", "--ignored"],
                               stdout=subprocess.PIPE, text=True).stdout
        self.assertEqual(before, after)

    def test_a_check_of_no_bundle_is_red_where_the_table_is_absent_or_holds_no_row(self):
        # hq ADR 140: a check that passes on zero targets is no pass (review 1's N1).
        for table in (None, "# plugin\tmember\tsource\n", ""):
            with self.subTest(table=table):
                if table is None:
                    git(self.root, "rm", "-q", "--", "bundles.tsv")
                else:
                    (self.root / "bundles.tsv").write_text(table)
                    git(self.root, "add", "--", "bundles.tsv")
                git(self.root, "commit", "-q", "-m", "bundles.tsv: %r" % table)   # R9: at HEAD
                r = self.run_it("--check")
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("bundles.tsv", r.stderr)

    def test_a_source_that_is_gone_is_red_and_names_the_plugin_and_the_source(self):
        self.run_it()
        git(self.root, "rm", "-q", "-r", "packages/k/k")
        git(self.root, "commit", "-q", "-m", "the source goes")
        r = self.run_it("--check")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("p: k: packages/k/k is gone", r.stderr)
        self.assertTrue((self.root / VENDOR / "k" / "mod.py").exists())   # the check wrote nothing

    def test_a_tracked_source_file_absent_from_the_tree_is_red_and_named(self):
        # A build reads the working tree; --check reads HEAD alone (R9), so the build is refused.
        (self.root / "packages/k/k/mod.py").unlink()
        r = self.run_it()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("p: k: packages/k/k/mod.py is gone", r.stderr)



def case_blind(folder):
    """True where the volume holding folder takes a name that differs only in case as the same."""
    probe = Path(folder) / "Case-Probe"
    probe.write_text("")
    try:
        return os.path.exists(str(Path(folder) / "case-probe"))
    finally:
        probe.unlink()


class CommitJudgedTest(Fixture):
    """Row hp1-hygiene-docs-mr3b, R5 (mr3-build's R39; review 5's N1 to N3): a build decides
    `unchanged` from the disk and the build's files alone, and --check judges each file of the
    build as HEAD's tree holds it, never the index or the working tree."""

    def out(self, *args, data=None):
        return subprocess.run(["git", "-C", str(self.root)] + list(args), env=ENV, input=data,
                              stdout=subprocess.PIPE, text=True, check=True).stdout

    def built(self):
        self.assertEqual(self.run_it().returncode, 0)
        git(self.root, "add", "-f", VENDOR)
        git(self.root, "commit", "-q", "-m", "the bundle")
        self.assertEqual(self.run_it("--check").returncode, 0)

    def red(self, *lines):
        r = self.run_it("--check")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines(), ["p: %s %s/%s" % (k, VENDOR, rel) if rel else
                                                 "p: %s %s" % (k, VENDOR) for k, rel in lines])

    def twice(self):
        first = self.run_it()
        self.assertEqual(first.returncode, 0, first.stderr)
        inode = os.lstat(str(self.root / VENDOR)).st_ino
        second = self.run_it()
        self.assertEqual(second.stdout.strip(),
                         "build-plugins: p: %s unchanged, 4 files" % VENDOR, first.stdout)
        self.assertEqual(os.lstat(str(self.root / VENDOR)).st_ino, inode)

    def test_n1_a_second_build_is_unchanged_with_a_tracked_link_gone_from_the_disk(self):
        self.built()
        os.symlink("sub", str(self.root / VENDOR / "k" / "__pycache__"))
        git(self.root, "add", "-f", VENDOR + "/k/__pycache__")
        git(self.root, "commit", "-q", "-m", "a link named __pycache__")
        self.twice()
        self.assertFalse(os.path.lexists(str(self.root / VENDOR / "k" / "__pycache__")))

    def test_n1_a_second_build_is_unchanged_with_vendor_itself_tracked_as_a_link(self):
        self.built()
        blob = self.out("hash-object", "-w", "--stdin", data="elsewhere").strip()
        git(self.root, "rm", "-r", "-q", "--cached", VENDOR)
        git(self.root, "update-index", "--add", "--cacheinfo", "120000,%s,%s" % (blob, VENDOR))
        git(self.root, "commit", "-q", "-m", "_vendor is a link")
        self.twice()

    def test_n2_a_link_dropped_in_the_index_and_not_committed_stays_red(self):
        self.built()
        path = VENDOR + "/k/mod.py"
        was = self.out("ls-files", "-s", "--", path).split(" ")[1]
        blob = self.out("hash-object", "-w", "--stdin", data="elsewhere").strip()
        git(self.root, "update-index", "--cacheinfo", "120000,%s,%s" % (blob, path))
        git(self.root, "commit", "-q", "-m", "mod.py is a link")
        git(self.root, "update-index", "--cacheinfo", "100644,%s,%s" % (was, path))
        self.red(("extra", "k/mod.py"))

    def test_x1_an_executable_bit_in_the_commit_and_not_on_disk_is_red(self):
        self.built()
        git(self.root, "update-index", "--chmod=+x", VENDOR + "/k/mod.py")
        git(self.root, "commit", "-q", "-m", "mod.py is 100755")
        self.assertEqual(os.lstat(str(self.root / VENDOR / "k" / "mod.py")).st_mode & 0o777, 0o644)
        self.red(("mode", "k/mod.py"))

    def test_x2_a_name_the_commit_holds_in_another_case_is_red(self):
        if not case_blind(self.root):
            self.skipTest("the volume tells names apart by case")
        self.built()
        path = VENDOR + "/k/mod.py"
        blob = self.out("ls-files", "-s", "--", path).split(" ")[1]
        git(self.root, "rm", "-q", "--cached", path)
        git(self.root, "update-index", "--add", "--cacheinfo",
            "100644,%s,%s" % (blob, VENDOR + "/k/Mod.py"))
        git(self.root, "commit", "-q", "-m", "mod.py in another case")
        self.assertEqual(self.out("status", "--porcelain"), "")
        self.red(("missing", "k/mod.py"), ("extra", "k/Mod.py"))

    def test_x4_an_intent_to_add_entry_the_commit_lacks_is_red(self):
        self.built()
        path = VENDOR + "/k/mod.py"
        git(self.root, "rm", "-q", "--cached", path)
        git(self.root, "commit", "-q", "-m", "mod.py untracked")
        git(self.root, "add", "-N", path)
        self.red(("missing", "k/mod.py"))

    def test_x6_other_bytes_in_the_commit_and_the_builds_on_disk_are_red(self):
        self.built()
        target = self.root / VENDOR / "k" / "mod.py"
        good = target.read_bytes()
        target.write_text("X = 9\n")
        git(self.root, "commit", "-q", "-a", "-m", "other bytes")
        target.write_bytes(good)
        self.red(("differs", "k/mod.py"))

    # R9 (review 1's B1): --check reads every input at HEAD, the sources and the three tables
    # included; the disk and the index give it nothing.

    def test_r9_p1_a_stale_bundle_of_head_is_red_with_the_source_put_back_on_disk(self):
        self.built()
        mod = self.root / "packages/k/k/mod.py"
        mod.write_text("X = 2\n")
        git(self.root, "commit", "-q", "-am", "the source changes, the bundle is not rebuilt")
        mod.write_text("X = 1\n")
        self.red(("differs", "MANIFEST.sha256"), ("differs", "k/mod.py"))

    def test_r9_p2_a_committed_source_file_the_index_drops_is_still_a_member(self):
        self.built()
        new = self.root / "packages/k/k/new.py"
        new.write_text("Z = 3\n")
        git(self.root, "add", "--", "packages/k/k/new.py")
        git(self.root, "commit", "-q", "-m", "a new source, the bundle is not rebuilt")
        git(self.root, "rm", "-q", "--cached", "--", "packages/k/k/new.py")
        self.red(("missing", "k/new.py"), ("differs", "MANIFEST.sha256"))

    def test_r9_p3_an_uncommitted_edit_of_a_source_leaves_a_consistent_head_green(self):
        self.built()
        (self.root / "packages/k/k/mod.py").write_text("X = 9\n")
        git(self.root, "add", "--", "packages/k/k/mod.py")
        (self.root / "packages/k/k/sub/deep.py").write_text("Y = 9\n")
        r = self.run_it("--check")
        self.assertEqual((r.returncode, r.stdout.strip()),
                         (0, "build-plugins: p: %s is the build, 4 files" % VENDOR), r.stderr)

    def test_r9_the_tables_are_read_at_head(self):
        self.built()
        (self.root / "bundles.tsv").write_text("# plugin\tmember\tsource\n")
        (self.root / "depends.tsv").write_text("garbage\n")
        r = self.run_it("--check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        git(self.root, "add", "--", "bundles.tsv", "depends.tsv")
        r = self.run_it("--check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_r9_a_source_gone_from_the_disk_alone_is_no_fault_of_the_check(self):
        self.built()
        (self.root / "packages/k/k/mod.py").unlink()
        shutil.rmtree(str(self.root / VENDOR))
        r = self.run_it("--check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    # R10 (review 1's B2): a build passes over a real bytecode folder from the disk alone,
    # whatever the index holds; a committed one is --check's to report.

    def test_r10_p4_a_bytecode_folder_is_passed_over_whatever_the_index_holds(self):
        self.built()
        cache = self.root / VENDOR / "k" / "__pycache__"
        cache.mkdir()
        (cache / "shadow.py").write_text("S = 1\n")
        git(self.root, "add", "-f", VENDOR + "/k/__pycache__/shadow.py")
        git(self.root, "commit", "-q", "-m", "a tracked file under __pycache__")
        (cache / "mod.cpython-312.pyc").write_bytes(b"\0")
        unchanged = "build-plugins: p: %s unchanged, 4 files" % VENDOR
        for state in ("the index holds shadow.py", "the index does not"):
            with self.subTest(state=state):
                if state == "the index does not":
                    git(self.root, "rm", "-q", "--cached", VENDOR + "/k/__pycache__/shadow.py")
                r = self.run_it()
                self.assertEqual((r.returncode, r.stdout.strip()), (0, unchanged), r.stderr)
                self.assertTrue((cache / "shadow.py").exists())
                self.assertTrue((cache / "mod.cpython-312.pyc").exists())
        self.red(("extra", "k/__pycache__"), ("extra", "k/__pycache__/shadow.py"))

    # R12 (review 2's note 5): the two parts of R9 no test held, each killing one mutant.

    def test_r12_check_picks_its_plugins_from_head_not_the_disk(self):
        # m_sel: a bundle HEAD holds for a plugin with no row is extra, though the disk lacks it.
        self.built()
        qv = "plugins/q/plugin/lib/_vendor"
        (self.root / qv).mkdir()
        (self.root / qv / "left.py").write_text("L = 1\n")
        git(self.root, "add", "-f", qv)
        git(self.root, "commit", "-q", "-m", "a bundle for q, which has no row")
        shutil.rmtree(str(self.root / qv))
        r = self.run_it("--check")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("q: extra " + qv, r.stdout.splitlines())

    def test_r12_check_finds_plugin_lib_at_head_not_on_the_disk(self):
        # m_lib: plugin/lib/ gone from the disk, then a link to nowhere there; HEAD holds it.
        self.built()
        shutil.rmtree(str(self.root / "plugins/p/plugin"))
        r = self.run_it("--check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        os.symlink("nowhere", str(self.root / "plugins/p/plugin"))
        r = self.run_it("--check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class BytecodeTableTest(Fixture):
    """Review 2's table (R11, its B1): the member (a plain file; one named __pycache__; one whose
    source lies under a __pycache__ folder) x a real __pycache__ folder on disk in the bundle
    (absent; present) x HEAD's bundle holding a __pycache__ entry (no; yes). A __pycache__ row is
    refused, exit 2 naming the row, by a build and --check alike; with the plain row a build is
    unchanged in all four states, and --check is red, naming the entry, where HEAD holds one."""

    ROWS = {"plain": "p\tk\tpackages/k/k",
            "named": "p\t__pycache__\tpackages/k/k",
            "under": "p\tm\tpackages/k/__pycache__/m.py"}

    def cell(self, member, disk, head):
        self.assertEqual(self.run_it().returncode, 0)
        self.commit_bundle()
        cache = self.root / VENDOR / "k" / "__pycache__"
        if head:
            cache.mkdir()
            (cache / "shadow.py").write_text("S = 1\n")
            git(self.root, "add", "-f", VENDOR + "/k/__pycache__/shadow.py")
            git(self.root, "commit", "-q", "-m", "HEAD's bundle holds a __pycache__ entry")
        if member == "under":
            (self.root / "packages/k/__pycache__").mkdir()
            (self.root / "packages/k/__pycache__/m.py").write_text("M = 1\n")
            git(self.root, "add", "-f", "packages/k/__pycache__/m.py")
        if member != "plain":
            (self.root / "bundles.tsv").write_text("# plugin\tmember\tsource\n%s\n"
                                                   % self.ROWS[member])
            git(self.root, "add", "--", "bundles.tsv")
            git(self.root, "commit", "-q", "-m", "a %s row" % member)
        if disk:
            cache.mkdir(exist_ok=True)
            (cache / "mod.cpython-312.pyc").write_bytes(b"\0")
        elif cache.exists():
            shutil.rmtree(str(cache))
        if member != "plain":
            before = self.digest(self.root)
            for args in ((), ("--check",)):
                r = self.run_it(*args)
                self.assertEqual((r.returncode, r.stdout), (2, ""), (args, r.stdout, r.stderr))
                self.assertIn(repr(self.ROWS[member]), r.stderr, args)
                self.assertIn("__pycache__", r.stderr, args)
            self.assertEqual(self.digest(self.root), before)
            return
        r = self.run_it()
        self.assertEqual((r.returncode, r.stdout.strip()),
                         (0, "build-plugins: p: %s unchanged, 4 files" % VENDOR), r.stderr)
        r = self.run_it("--check")
        if not head:
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            return
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines(), ["p: extra " + VENDOR + "/k/__pycache__",
                                                 "p: extra " + VENDOR + "/k/__pycache__/shadow.py"])

    def test_plain_member_disk_absent_head_none(self):
        self.cell("plain", disk=False, head=False)

    def test_plain_member_disk_absent_head_holds(self):
        self.cell("plain", disk=False, head=True)

    def test_plain_member_disk_present_head_none(self):
        self.cell("plain", disk=True, head=False)

    def test_plain_member_disk_present_head_holds(self):
        self.cell("plain", disk=True, head=True)

    def test_member_named_pycache_disk_absent_head_none(self):
        self.cell("named", disk=False, head=False)

    def test_member_named_pycache_disk_absent_head_holds(self):
        self.cell("named", disk=False, head=True)

    def test_member_named_pycache_disk_present_head_none(self):
        self.cell("named", disk=True, head=False)

    def test_member_named_pycache_disk_present_head_holds(self):
        self.cell("named", disk=True, head=True)

    def test_member_under_pycache_disk_absent_head_none(self):
        self.cell("under", disk=False, head=False)

    def test_member_under_pycache_disk_absent_head_holds(self):
        self.cell("under", disk=False, head=True)

    def test_member_under_pycache_disk_present_head_none(self):
        self.cell("under", disk=True, head=False)

    def test_member_under_pycache_disk_present_head_holds(self):
        self.cell("under", disk=True, head=True)


class TableFaultTest(Fixture):
    def fault(self, bundles, word):
        (self.root / "bundles.tsv").write_text("# plugin\tmember\tsource\n" + bundles)
        git(self.root, "add", "--", "bundles.tsv")
        git(self.root, "commit", "-q", "--allow-empty", "-m", "a fault")   # R9: --check reads HEAD
        for args in ((), ("--check",)):
            r = self.run_it(*args)
            self.assertEqual(r.returncode, 2, (args, r.stdout, r.stderr))
            self.assertIn(word, r.stderr)
            self.assertEqual(r.stdout, "")
        self.assertFalse((self.root / VENDOR).exists())

    def test_a_source_in_a_component_the_plugin_does_not_depend_on(self):
        self.fault("q\tk\tpackages/k/k\n", "does not make it depend on")

    def test_an_unknown_plugin_and_a_bad_member_and_a_twice_named_member(self):
        self.fault("x\tk\tpackages/k/k\n", "x is not a component")
        self.fault("p\t../k\tpackages/k/k\n", "plain name")
        self.fault("p\tk\tpackages/k/k\np\tk\tpackages/k/k/mod.py\n", "has k twice")

    def test_an_untracked_or_absent_source(self):
        self.fault("p\tk\tpackages/k/none\n", "git tracks no file there")

    def test_a_plugin_with_no_plugin_lib_is_refused(self):
        self.fault("r\tk\tpackages/k/k\n", "r: plugins/r has no plugin/lib/ folder")
        for args in (("r",), ("--check", "r")):
            r = self.run_it(*args)
            self.assertEqual((r.returncode, r.stdout), (2, ""), args)
        self.assertFalse((self.root / "plugins/r/plugin").exists())

    def test_a_tracked_link_in_a_source(self):
        os.symlink("mod.py", self.root / "packages/k/k/link.py")
        git(self.root, "add", "packages/k/k/link.py")
        self.fault(BUNDLES.split("\n", 1)[1], "not a regular file")


class RealTableTest(unittest.TestCase):
    """This repo's own bundles.tsv: every row's source in a component its plugin depends on, and
    each bundle is the build (what `make root-lints` runs)."""

    def test_session_and_relay_each_have_their_row(self):
        table = {tuple(f.strip() for f in line.split("\t")[:2])
                 for line in (ROOT / "bundles.tsv").read_text().splitlines()
                 if line.strip() and not line.startswith("#")}
        for plugin in ("session", "relay"):
            self.assertIn((plugin, "agentik_runner"), table)

    def test_the_tree_is_the_build(self):
        r = subprocess.run([sys.executable, str(SCRIPT), "--check"], cwd=str(ROOT),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class VendorRetiredTest(unittest.TestCase):
    """hq ADR 145: build-plugins --check replaces the runner package's scripts/vendor, its PIN and
    its runner.sha256 list; no Makefile and no script still calls it, and no check runs
    `vendor --check`."""

    def tracked(self):
        out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], stdout=subprocess.PIPE,
                             check=True).stdout.decode("utf-8", "surrogateescape")
        return [p for p in out.split("\0") if p]

    def test_the_script_its_pin_its_list_and_its_tests_are_gone(self):
        left = [p for p in self.tracked()
                if p == "packages/agentik_runner/scripts/vendor"
                or p.startswith("packages/agentik_runner/tests/test_vendor")
                or p.endswith("/scripts/runner.sha256")
                or (p.startswith("plugins/") and "/plugin/lib/" in p and p.endswith("/PIN"))]
        self.assertEqual(left, [])

    def test_no_makefile_and_no_script_calls_it(self):
        import re
        call = re.compile(r"scripts/vendor(?![\w.])|\bvendor --check")
        hits = []
        for p in self.tracked():
            name = os.path.basename(p)
            if not (name == "Makefile" or name.endswith(".mk") or "/scripts/" in "/" + p):
                continue
            path = ROOT / p
            if os.path.islink(path) or not path.is_file():
                continue
            text = path.read_bytes().decode("utf-8", "replace")
            hits += ["%s:%d" % (p, n) for n, line in enumerate(text.splitlines(), 1)
                     if call.search(line)]
        self.assertEqual(hits, [])

    def test_the_runner_package_names_the_bundle_and_the_check_not_the_retired_script(self):
        # Review 1's N9 (R18): the package's docstring, and each bundle's copy of it.
        for p in ("packages/agentik_runner/agentik_runner/__init__.py",
                  "plugins/session/plugin/lib/_vendor/agentik_runner/__init__.py",
                  "plugins/relay/plugin/lib/_vendor/agentik_runner/__init__.py"):
            doc = (ROOT / p).read_text().split('"""')[1]
            with self.subTest(path=p):
                for old in ("scripts/vendor", "PIN", "plugin/lib/agentik_runner/"):
                    self.assertNotIn(old, doc)
                for new in ("plugin/lib/_vendor/agentik_runner/", "build-plugins --check"):
                    self.assertIn(new, " ".join(doc.split()))


if __name__ == "__main__":
    unittest.main()
