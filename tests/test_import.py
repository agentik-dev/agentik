"""Tests of scripts/import and scripts/check-affected against tiny repos in a temporary folder."""

import atexit
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
IMPORT = ROOT / "scripts" / "import"
AFFECTED = ROOT / "scripts" / "check-affected"
PY = "/usr/bin/python3"


# git's background work off in every scratch repository (ft1, n130, R10): a commit or a fetch
# starts `git maintenance run --auto --detach`, whose daemon outlives the call, even at
# gc.auto=0, and under load wrote in .git while tearDown's rmtree ran (gate job 7944). ENV
# carries them as GIT_CONFIG_COUNT, so every git call a test makes with it has them, in any
# repository and clone; make_repo also writes them in the repository's own config, since the
# scripts under test take GIT_CONFIG* out of their own git calls.
QUIET = (("core.fsmonitor", "false"), ("gc.auto", "0"), ("maintenance.auto", "false"))


def _env():
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update({
        "GIT_AUTHOR_NAME": "Test Author",
        "GIT_AUTHOR_EMAIL": "author@example.invalid",
        "GIT_COMMITTER_NAME": "Test Author",
        "GIT_COMMITTER_EMAIL": "author@example.invalid",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_COUNT": str(len(QUIET)),
    })
    for i, (key, value) in enumerate(QUIET):
        env["GIT_CONFIG_KEY_%d" % i] = key
        env["GIT_CONFIG_VALUE_%d" % i] = value
    return env


ENV = _env()


def git(cwd, *args):
    out = subprocess.run(["git", *args], cwd=str(cwd), env=ENV, check=True,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return out.stdout.strip()


def make_repo(path, files):
    path.mkdir(parents=True)
    flags = [arg for key, value in QUIET for arg in ("-c", "%s=%s" % (key, value))]
    git(path, *flags, "init", "-q", "-b", "main")
    for key, value in QUIET:
        git(path, "config", key, value)
    commit(path, files, "first")
    return path


def commit(path, files, message):
    for name, text in files.items():
        f = path / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
        git(path, "add", "--", name)
    git(path, "commit", "-q", "-m", message)
    return git(path, "rev-parse", "HEAD")


def run_script(script, *args, cwd):
    return subprocess.run([PY, str(script), *args], cwd=str(cwd), env=ENV,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


_TEMPLATES = {}   # the classes whose plant() built it: (its folder, plant's facts, its fault)


def template(cls):
    """(folder, facts) of cls's repositories, built by cls.plant once a process in a folder of
    their own, which goes when the process ends. A build that failed is not kept and not tried
    again: each test that needs it is an error with the first fault."""
    key = tuple(c for c in cls.__mro__ if "plant" in vars(c))
    if key not in _TEMPLATES:
        folder = Path(tempfile.mkdtemp(prefix="agentik-template-")).resolve()
        atexit.register(shutil.rmtree, str(folder), True)
        try:
            _TEMPLATES[key] = (folder, cls.plant(folder), None)
        except Exception as fault:
            shutil.rmtree(str(folder), True)
            _TEMPLATES[key] = (None, None, "%s: %s" % (type(fault).__name__, fault))
    folder, facts, fault = _TEMPLATES[key]
    if fault is not None:
        raise RuntimeError("the repositories of %s were not built: %s" % (key[0].__name__, fault))
    return folder, facts


def copy_template(folder, into):
    """A whole copy of the template in the folder `into`, as if it had been built there."""
    shutil.copytree(str(folder), str(into), symlinks=True, dirs_exist_ok=True)
    for marker in into.glob("*/.git"):
        git(marker.parent, "update-index", "-q", "--refresh")   # the copy's files are new inodes
        fetched = marker / "FETCH_HEAD"   # the one file where git writes a source's full path
        if fetched.exists():
            fetched.write_text(fetched.read_text().replace(str(folder), str(into)))


class Base(unittest.TestCase):
    """Two source repositories and an empty monorepo that names them. plant() builds a class's
    repositories, once a process; each test works on its own copy of them, under self.tmp."""

    @classmethod
    def plant(cls, tmp):
        """Builds the class's repositories in tmp. What it returns becomes each test's
        attributes: strings a copy shares (a commit's id), never a path, which setUp makes."""
        make_repo(tmp / "src-one", {
            "a.txt": "one\n",
            "Makefile": "check:\n\t@echo one-check\n",
        })
        make_repo(tmp / "src-two", {
            "b.txt": "two\n",
            "Makefile": "check:\n\t@exit 3\n",
        })
        make_repo(tmp / "mono", {
            "README.md": "mono\n",
            "components.tsv": "# name\tprefix\tsource\none\tplugins/one\tsrc-one\n"
                              "two\tpackages/two\tsrc-two\n",
            "depends.tsv": "# name\tdepends on\none\ntwo\n",
        })
        return {}

    @staticmethod
    def plant_import(tmp):
        """scripts/import, run in a template's mono: a build that needs it stops where it fails."""
        out = run_script(IMPORT, "--sources", str(tmp), cwd=tmp / "mono")
        if out.returncode != 0:
            raise RuntimeError("scripts/import, exit %d: %s" % (out.returncode, out.stderr))

    def setUp(self):
        folder, facts = template(type(self))
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name).resolve()
        copy_template(folder, self.tmp)
        self.one, self.two, self.mono = (self.tmp / n for n in ("src-one", "src-two", "mono"))
        vars(self).update(facts)

    def run_script(self, script, *args, cwd=None):
        return run_script(script, *args, cwd=cwd or self.mono)

    def imp(self, *args):
        return self.run_script(IMPORT, "--sources", str(self.tmp), *args)

    def head(self):
        return git(self.mono, "rev-parse", "HEAD")

    def lines(self, out):
        return out.stdout.splitlines()


def files_of(folder):
    """{path under folder: (its mode, its bytes)} of every file and folder, a folder's bytes None."""
    found = {}
    for path in sorted(folder.rglob("*")):
        kind = path.lstat().st_mode
        found[str(path.relative_to(folder))] = (
            kind, os.readlink(str(path)).encode() if stat.S_ISLNK(kind)
            else path.read_bytes() if stat.S_ISREG(kind) else None)
    return found


def repos_of(folder):
    return sorted(p.parent for p in folder.glob("*/.git"))


def fixture_classes():
    """The classes with repositories of their own (imported here: their modules import this one)."""
    from test_affected import Graph
    from test_root_hygiene import RootHygieneBase
    return (Base, Graph, RootHygieneBase)


class CopiesTest(unittest.TestCase):
    """A fixture class's repositories are built once a process, and each test works on a whole
    copy of its own: what a build gives, with no way back to the template or to another test."""

    def run_tests(self, *cases):
        """Each (class, body) as one test of the class; the result, every body's fault raised."""
        result = unittest.TestResult()
        for base, body in cases:
            type("Probe", (base,), {"runTest": body})().run(result)
        return result

    def green(self, *cases):
        result = self.run_tests(*cases)
        self.assertEqual([text for _, text in result.errors + result.failures], [])
        self.assertEqual(result.testsRun, len(cases))

    def test_one_build_serves_every_test_a_whole_copy(self):
        built, seen = [], []

        class Counted(Base):
            @classmethod
            def plant(cls, tmp):
                built.append(tmp)
                return super().plant(tmp)

        def body(test):
            self.assertFalse(list(test.tmp.rglob("alternates")))
            inodes = set()
            for path in test.tmp.rglob("*"):
                info = path.lstat()
                self.assertFalse(stat.S_ISLNK(info.st_mode), path)
                if stat.S_ISREG(info.st_mode):
                    self.assertEqual(info.st_nlink, 1, path)
                inodes.add(info.st_ino)
            seen.append((test.tmp, inodes, set(files_of(test.tmp))))
        self.green((Counted, body), (Counted, body), (Counted, body))
        self.assertEqual(len(built), 1)
        held = {p.lstat().st_ino for p in built[0].rglob("*")}
        self.assertTrue(held)
        for tmp, inodes, names in seen:
            self.assertNotEqual(tmp, built[0])
            self.assertEqual(names, set(files_of(built[0])))
            self.assertFalse(inodes & held, "the first test's copy is a copy too")

    def test_a_class_that_adds_a_repository_has_its_own_template(self):
        built = []

        class Parent(Base):
            @classmethod
            def plant(cls, tmp):
                built.append(cls.__name__)
                return super().plant(tmp)

        class Child(Parent):
            @classmethod
            def plant(cls, tmp):
                facts = super().plant(tmp)
                make_repo(tmp / "src-three", {"c.txt": "three\n"})
                return facts

        def body(names):
            return lambda test: self.assertEqual([r.name for r in repos_of(test.tmp)], names)
        parent = body(["mono", "src-one", "src-two"])
        child = body(["mono", "src-one", "src-three", "src-two"])
        self.green((Child, child), (Parent, parent), (Child, child), (Parent, parent))
        self.assertEqual(len(built), 2)

    def test_a_copy_is_what_the_build_gave(self):
        def body(test):
            held, facts = template(type(test))
            for repo in repos_of(test.tmp):
                # diff-files first: status would refresh the index it reads
                self.assertEqual(git(repo, "diff-files"), "", repo)
                self.assertEqual(git(repo, "status", "--porcelain"),
                                 git(held / repo.name, "status", "--porcelain"))
                self.assertEqual(git(repo, "status", "--porcelain"), "")
                for ask in (("fsck", "--no-progress"), ("show-ref", "--head"),
                            ("config", "--local", "--list"), ("symbolic-ref", "HEAD"),
                            ("ls-files", "--stage"), ("reflog", "--all")):
                    self.assertEqual(git(repo, *ask), git(held / repo.name, *ask), ask)
                loose = subprocess.run(["git", "cat-file", "--batch-all-objects", "--batch"],
                                       cwd=str(repo), env=ENV, check=True, stdout=subprocess.PIPE)
                self.assertNotIn(held.name.encode(), loose.stdout)
            mine, built = files_of(test.tmp), files_of(held)
            self.assertEqual({k: v[0] for k, v in mine.items()},
                             {k: v[0] for k, v in built.items()})
            for path, (_, data) in built.items():
                if not path.endswith("/.git/index"):   # its stat data is the copy's own
                    own = data and data.replace(str(held).encode(), str(test.tmp).encode())
                    self.assertEqual(mine[path][1], own, path)
                self.assertNotIn(held.name.encode(), mine[path][1] or b"", path)
            self.assertNotIn(held.name, repr(vars(test)))
            for name, value in facts.items():
                self.assertIsInstance(value, str, name)   # nothing a test could change for another
        for base in fixture_classes():
            with self.subTest(base.__name__):
                self.green((base, body), (base, body))

    def test_a_test_that_wrecks_its_copy_leaves_the_template(self):
        def wreck(test):
            repos = repos_of(test.tmp)
            self.assertGreaterEqual(len(repos), 3)
            for repo in repos:
                git(repo, "branch", "keep")
                commit(repo, {"new.txt": "new\n"}, "a new commit")
                git(repo, "commit", "-q", "--amend", "-m", "history rewritten")
                git(repo, "checkout", "-q", "--detach")
                git(repo, "update-ref", "-d", "refs/heads/main")
                git(repo, "reflog", "expire", "--expire=now", "--all")
                git(repo, "gc", "-q", "--prune=now")
            for path in test.tmp.rglob("*"):
                if path.is_file():
                    path.chmod(0o600)
                    with open(str(path), "r+b") as f:   # in place, so a link would carry it
                        f.write(b"wrecked")
        for base in fixture_classes():
            with self.subTest(base.__name__):
                held, _ = template(base)
                before = files_of(held)
                self.green((base, wreck))
                self.assertEqual(files_of(held), before)

    def test_a_build_that_fails_is_an_error_in_every_test(self):
        built, ran = [], []

        class Broken(Base):
            @classmethod
            def plant(cls, tmp):
                built.append(tmp)
                make_repo(tmp / "half", {"a.txt": "half\n"})
                if len(built) == 1:
                    raise ValueError("the second repository is not to be had")
                return super().plant(tmp)
        with tempfile.TemporaryDirectory() as folder, mock.patch("tempfile.tempdir", folder):
            result = self.run_tests(*[(Broken, lambda test: ran.append(test))] * 3)
            self.assertEqual(os.listdir(folder), [])
        self.assertEqual((len(result.errors), result.failures, ran), (3, [], []))
        for _, text in result.errors:
            self.assertIn("the second repository is not to be had", text)
        self.assertEqual(len(built), 1)

    def test_nothing_is_left_when_the_process_ends(self):
        script = """if True:
            import sys, unittest
            sys.path.insert(0, sys.argv[1])
            from test_import import Base
            class Broken(Base):
                @classmethod
                def plant(cls, tmp):
                    (tmp / "half").mkdir()
                    raise ValueError("no build")
            class Green(Base):
                def test(self): pass
            class Late(Base):
                def setUp(self):
                    super().setUp()
                    raise ValueError("a set-up that fails after the copy")
                def test(self): pass
            class Red(Base):
                def test(self): self.fail("red")
            class Unbuilt(Broken):
                def test(self): pass
            class Stopped(Base):
                def test(self): raise KeyboardInterrupt
            names = sys.argv[2:]
            unittest.main(argv=["probe"] + names)
        """
        for names, code in ((["Green"], 0), (["Green", "Late", "Red", "Unbuilt"], 1),
                            (["Green", "Stopped"], None)):
            with self.subTest(names), tempfile.TemporaryDirectory() as folder:
                env = dict(ENV, TMPDIR=folder, PYTHONDONTWRITEBYTECODE="1")
                out = subprocess.run([sys.executable, "-c", script, str(ROOT / "tests"), *names],
                                     env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True)
                if code is None:
                    self.assertNotEqual(out.returncode, 0, out.stderr)
                    self.assertIn("KeyboardInterrupt", out.stderr)
                else:
                    self.assertEqual(out.returncode, code, out.stderr)
                    self.assertIn("Ran %d test" % len(names), out.stderr)
                self.assertEqual(os.listdir(folder), [])


class ImportTest(Base):
    def test_add_then_current(self):
        out = self.imp()
        self.assertEqual(out.returncode, 0, out.stderr)
        one = git(self.one, "rev-parse", "main")
        two = git(self.two, "rev-parse", "main")
        self.assertEqual(self.lines(out), ["added one " + one[:12], "added two " + two[:12]])
        self.assertEqual((self.mono / "plugins/one/a.txt").read_text(), "one\n")
        self.assertEqual(git(self.mono, "rev-parse", "HEAD:plugins/one"),
                         git(self.one, "rev-parse", "main^{tree}"))
        git(self.mono, "merge-base", "--is-ancestor", one, "HEAD")
        lock = (self.mono / "import.lock").read_text()
        self.assertIn("one\tplugins/one\t%s\t%s" % (one, git(self.one, "rev-parse", "main^{tree}")), lock)
        self.assertEqual(git(self.mono, "status", "--short"), "")
        before = self.head()
        again = self.imp()
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(self.lines(again), ["current one " + one[:12], "current two " + two[:12]])
        self.assertEqual(self.head(), before)

    def test_default_sources_is_the_parent_of_the_top(self):
        out = self.run_script(IMPORT)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual([l.split()[0] for l in self.lines(out)], ["added", "added"])

    def test_new_source_commit_is_pulled_as_one_merge(self):
        self.assertEqual(self.imp().returncode, 0)
        before = self.head()
        new = commit(self.one, {"a.txt": "one, again\n"}, "second")
        out = self.imp()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(self.lines(out)[0], "pulled one " + new[:12])
        self.assertTrue(self.lines(out)[1].startswith("current two "))
        merges = git(self.mono, "rev-list", "--merges", before + "..HEAD").split()
        self.assertEqual(len(merges), 1)
        git(self.mono, "merge-base", "--is-ancestor", new, "HEAD")
        self.assertEqual((self.mono / "plugins/one/a.txt").read_text(), "one, again\n")
        self.assertIn(new, (self.mono / "import.lock").read_text())
        self.assertEqual(git(self.mono, "status", "--short"), "")

    def test_verify_pure_then_history_then_red(self):
        self.assertEqual(self.imp().returncode, 0)
        out = self.imp("--verify")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual([l.split()[:3] for l in self.lines(out)],
                         [["ok", "pure", "one"], ["ok", "pure", "two"]])
        commit(self.mono, {"plugins/one/a.txt": "edited here\n"}, "edit one")
        out = self.imp("--verify")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual([l.split()[:3] for l in self.lines(out)],
                         [["ok", "history", "one"], ["ok", "pure", "two"]])
        lock = self.mono / "import.lock"
        two = git(self.two, "rev-parse", "main")
        lock.write_text(lock.read_text().replace(two, "f" * 40))
        out = self.imp("--verify")
        self.assertEqual(out.returncode, 1)
        self.assertEqual([l.split()[:2] for l in self.lines(out)],
                         [["ok", "history"], ["red", "two"]])

    def test_verify_red_on_a_missing_lock_row(self):
        self.assertEqual(self.imp().returncode, 0)
        lock = self.mono / "import.lock"
        lock.write_text("".join(l for l in lock.read_text().splitlines(True)
                                if not l.startswith("two\t")))
        out = self.imp("--verify")
        self.assertEqual(out.returncode, 1)
        self.assertEqual(self.lines(out)[1].split()[:2], ["red", "two"])

    def assertRefused(self, out, word):
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertEqual(out.stdout, "")
        self.assertEqual(len(out.stderr.splitlines()), 1, out.stderr)
        self.assertIn(word, out.stderr)

    def test_refuses_a_dirty_tree(self):
        (self.mono / "README.md").write_text("changed\n")
        before = self.head()
        self.assertRefused(self.imp(), "dirty")
        self.assertEqual(self.head(), before)

    def test_refuses_a_source_off_main(self):
        git(self.two, "checkout", "-q", "-b", "other")
        before = self.head()
        self.assertRefused(self.imp(), "not on main")
        self.assertEqual(self.head(), before)
        self.assertFalse((self.mono / "plugins/one").exists())

    def test_refuses_a_dirty_source(self):
        (self.one / "a.txt").write_text("uncommitted\n")
        self.assertRefused(self.imp(), "dirty")
        self.assertFalse((self.mono / "plugins/one").exists())

    def test_refuses_a_missing_source(self):
        self.assertRefused(self.run_script(IMPORT, "--sources", str(self.tmp / "nowhere")), "missing")


IDENTITY = ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL")
GLOBAL_ID = ("Global Person", "global@example.invalid")


class IdentityTest(Base):
    """hq R31 (with R32's N3): the import.lock commit takes the identity scripts/import resolves
    in its preflight, never one git derives from the machine: the four GIT_AUTHOR_* and
    GIT_COMMITTER_* variables where all four are set, else user.name and user.email from the
    caller's configuration; with neither, a refusal before git subtree runs. Run with a
    temporary HOME and no identity variable; no email or hostname is ever printed."""

    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        (self.home / ".config").mkdir(parents=True)

    def global_identity(self):
        (self.home / ".gitconfig").write_text("[user]\n\tname = %s\n\temail = %s\n" % GLOBAL_ID)

    def run_import(self, **extra):
        """scripts/import through a logging git first on PATH; (result, each call's argv)."""
        folder = self.tmp / "argv-git"
        folder.mkdir(exist_ok=True)
        log = folder / "log"
        fake = folder / "git"
        fake.write_text("#!/bin/sh\necho \"$*\" >> \"$FAKE_GIT_LOG\"\nexec %s \"$@\"\n"
                        % shutil.which("git"))
        fake.chmod(0o755)
        env = {k: v for k, v in ENV.items() if k not in IDENTITY and k != "GIT_CONFIG_GLOBAL"}
        env.update(HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / ".config"),
                   PATH=str(folder) + os.pathsep + ENV.get("PATH", ""), FAKE_GIT_LOG=str(log))
        env.update(extra)
        out = subprocess.run([PY, str(IMPORT), "--sources", str(self.tmp)], cwd=str(self.mono),
                             env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        return out, (log.read_text().splitlines() if log.exists() else [])

    def lock_identities(self):
        """(author name, author email, committer name, committer email) of each import.lock
        commit of HEAD's history."""
        rows = git(self.mono, "log", "--format=%s%x00%an%x00%ae%x00%cn%x00%ce").splitlines()
        return [tuple(r.split("\0")[1:]) for r in rows if r.startswith("import.lock:")]

    def assert_no_host_email(self):
        """No commit of a test repository has an email that ends in the machine's hostname,
        compared here and never printed."""
        host = socket.gethostname().lower()
        short = host.split(".")[0]
        for repo in (self.mono, self.one, self.two):
            emails = git(repo, "log", "--all", "--format=%ae%n%ce").splitlines()
            domains = [e.rsplit("@", 1)[-1].lower() for e in emails]
            bad = [d for d in domains if d in (host, short) or d.startswith(short + ".")]
            self.assertFalse(bad, "%d email(s) of %s end in the machine's hostname"
                             % (len(bad), repo.name))

    def test_a_global_identity_is_the_lock_commits_author_and_committer(self):
        self.global_identity()
        out, _ = self.run_import()
        self.assertEqual(out.returncode, 0, out.stderr)
        ids = self.lock_identities()
        self.assertEqual(len(ids), 2)
        self.assertTrue(all(i == GLOBAL_ID * 2 for i in ids),
                        "an import.lock commit's identity is not the global file's")
        self.assert_no_host_email()

    def test_no_identity_anywhere_is_refused_before_git_subtree(self):
        before = self.head()
        out, calls = self.run_import()
        self.assertNotEqual(out.returncode, 0, "the import ran with no identity")
        self.assertIn("user.name", out.stderr)
        self.assertEqual([c for c in calls if c.split()[:1] == ["subtree"]], [])
        self.assertEqual(self.head(), before)
        self.assertEqual(git(self.mono, "status", "--porcelain", "--ignored"), "")
        self.assertFalse((self.mono / "plugins").exists())
        self.assert_no_host_email()

    def test_the_four_variables_are_used_and_no_configuration_is_read(self):
        self.global_identity()
        given = ("Var Author", "var-author@example.invalid", "Var Committer",
                 "var-committer@example.invalid")
        out, calls = self.run_import(**dict(zip(IDENTITY, given)))
        self.assertEqual(out.returncode, 0, out.stderr)
        ids = self.lock_identities()
        self.assertEqual(len(ids), 2)
        self.assertTrue(all(i == given for i in ids),
                        "an import.lock commit's identity is not the four variables'")
        self.assertEqual([c for c in calls if "config" in c.split() and
                          ("user.name" in c or "user.email" in c)], [])
        self.assert_no_host_email()


class CheckAffectedTest(Base):
    def setUp(self):
        super().setUp()
        self.pre = self.head()
        self.assertEqual(self.imp().returncode, 0)
        self.imported = self.head()
        git(self.mono, "checkout", "-q", "-b", "work")

    def affected(self, *args):
        return self.run_script(AFFECTED, *args)

    def test_untouched_import_prints_nothing_and_the_import_runs_every_check(self):
        """No change since the import prints nothing; the import itself (its root import.lock and
        components.tsv) selects every component, its tree the lock's or not (row mr4-gate)."""
        out = self.affected()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(self.lines(out), [])
        out = self.affected("--base", self.pre)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(self.lines(out), ["one", "two", "root"])

    def test_change_under_a_prefix_prints_that_component(self):
        commit(self.mono, {"plugins/one/a.txt": "edited\n"}, "edit one")
        out = self.affected()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(self.lines(out), ["one"])

    def test_change_at_the_root_prints_root(self):
        commit(self.mono, {"notes.txt": "root file\n"}, "root edit")
        out = self.affected()
        self.assertEqual(self.lines(out), ["one", "two", "root"])

    def test_explicit_base(self):
        commit(self.mono, {"plugins/one/a.txt": "edited\n"}, "edit one")
        mid = self.head()
        commit(self.mono, {"packages/two/b.txt": "edited\n"}, "edit two")
        self.assertEqual(self.lines(self.affected("--base", mid)), ["two"])
        self.assertEqual(self.lines(self.affected("--base", self.imported)), ["one", "two"])

    def test_run_exits_with_the_first_failure(self):
        commit(self.mono, {"plugins/one/a.txt": "edited\n"}, "edit one")
        out = self.affected("--run")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("one-check", out.stdout)
        commit(self.mono, {"packages/two/b.txt": "edited\n"}, "edit two")
        out = self.affected("--run")
        # make exits 2 when a recipe fails; check-affected passes make's code on.
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("two's check exited 2", out.stderr)


if __name__ == "__main__":
    unittest.main()
