"""agentik_runner.checkout (row s2aa-gate-checkout, packet 1): the checkout a gate makes from a
commit's id, its environment, its virtualenv copies, its removal and the sweep.

Every repository, home, cache, state root and virtualenv is made up, in a temp folder of the
test's own; one test reads this repository's tracked Makefiles, and nothing else of it.
"""

import contextlib
import hashlib
import os
import resource
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

PACKAGE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PACKAGE not in sys.path:
    sys.path.insert(0, PACKAGE)

from agentik_runner import checkout, land  # noqa: E402

GID = "20261218-101112-7"
TOP = os.path.dirname(os.path.dirname(PACKAGE))
PUSH = "relay-denies-push"
FOUR = [("core.attributesFile", "/dev/null"), ("core.excludesFile", "/dev/null"),
        ("user.useConfigOnly", "true"), ("advice.graftFileDeprecated", "false")]
IGNORE = ".venv\n.venv-floor\n"


def text(path, body):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(body)
    return path


def data(path):
    with open(path, "rb") as fh:
        return fh.read()


def files(folder):
    """Every file below `folder`, its bytes or its link's text."""
    out = {}
    for top, dirs, names in os.walk(folder):
        for name in names + [d for d in dirs if os.path.islink(os.path.join(top, d))]:
            p = os.path.join(top, name)
            out[os.path.relpath(p, folder)] = os.readlink(p) if os.path.islink(p) else data(p)
    return out


def modes(folder):
    """The mode of `folder` and of everything below it."""
    out = {".": stat.S_IMODE(os.lstat(folder).st_mode)}
    for top, dirs, names in os.walk(folder):
        for p in (os.path.join(top, n) for n in dirs + names):
            out[os.path.relpath(p, folder)] = stat.S_IMODE(os.lstat(p).st_mode)
    return out


def pairs(env):
    n = int(env.get("GIT_CONFIG_COUNT", "0"))
    return [(env["GIT_CONFIG_KEY_%d" % i], env["GIT_CONFIG_VALUE_%d" % i]) for i in range(n)]


MADE = {}      # one made-up repository an object format, copied for each test


def tearDownModule():
    for folder, _, _ in MADE.values():
        shutil.rmtree(folder, True)
    MADE.clear()


class Base(unittest.TestCase):
    object_format = "sha1"

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="checkout-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.cache = os.path.join(self.tmp, "cache")
        self.state = os.path.join(self.tmp, "state")
        self.repo = os.path.join(self.tmp, "repo")
        for d in (self.home, self.cache, self.state):
            os.mkdir(d)
        self.env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.home,
                    "XDG_CACHE_HOME": self.cache}
        self.git_env = dict(self.env, GIT_CONFIG_NOSYSTEM="1",
                            GIT_AUTHOR_NAME="a", GIT_AUTHOR_EMAIL="runner-test",
                            GIT_COMMITTER_NAME="a", GIT_COMMITTER_EMAIL="runner-test")
        hold = mock.patch.dict(os.environ, self.env, clear=True)
        hold.start()
        self.addCleanup(hold.stop)
        self.lines = []
        if self.object_format not in MADE:
            folder = tempfile.mkdtemp(prefix="checkout-test-source-")
            MADE[self.object_format] = (folder,) + self.source(os.path.join(folder, "repo"))
        folder, self.sha, self.main = MADE[self.object_format]
        shutil.copytree(os.path.join(folder, "repo"), self.repo, symlinks=True)
        self.root = checkout.root_for(self.state, self.env)

    def git(self, cwd, *args, env=None, ok=True):
        p = subprocess.run(("git",) + args, cwd=cwd, env=self.git_env if env is None else env,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True)
        if ok:
            self.assertEqual(p.returncode, 0, (args, p.stderr))
        return p.stdout.strip() if ok else p

    def source(self, repo):
        """A repository whose branch `work` is one commit past main: (work's sha, main's)."""
        self.git(self.tmp, "init", "-q", "-b", "main", "--object-format", self.object_format,
                 repo)
        self.git(repo, "config", "maintenance.auto", "false")  # no background repack while it is cloned
        self.git(repo, "config", "gc.auto", "0")
        text(os.path.join(repo, "a.txt"), "one\n")
        text(os.path.join(repo, ".gitignore"), IGNORE)
        self.git(repo, "add", "a.txt", ".gitignore")
        self.git(repo, "commit", "-qm", "first")
        main = self.git(repo, "rev-parse", "HEAD")
        self.git(repo, "checkout", "-qb", "work")
        text(os.path.join(repo, "b.txt"), "two\n")
        self.git(repo, "add", "b.txt")
        self.git(repo, "commit", "-qm", "second")
        sha = self.git(repo, "rev-parse", "HEAD")
        self.git(repo, "checkout", "-q", "main")
        self.git(repo, "tag", "v1")
        return sha, main

    def make(self, gid=GID, source=None, sha=None, main=None, links=None):
        return checkout.make(source or self.repo, sha or self.sha, main or self.main,
                             self.state, gid, links=links, note=self.lines.append)

    def refused(self, code, says, **kw):
        with self.assertRaises(checkout.CheckoutError) as got:
            self.make(**kw)
        self.assertEqual(got.exception.code, code, got.exception.note)
        self.assertIn(says, got.exception.note)
        self.assertFalse(os.path.lexists(os.path.join(self.root, GID)))


class OutsideBase(Base):
    """What a removal may never reach: a folder beside the cache, its bytes and each mode."""

    def setUp(self):
        super().setUp()
        self.out_dir = os.path.join(self.tmp, "outside")
        self.outside = text(os.path.join(self.out_dir, "deep", "keep"), "k")
        for path, mode in ((self.outside, 0o640), (os.path.dirname(self.outside), 0o755),
                           (self.out_dir, 0o755)):
            os.chmod(path, mode)
        self.held = files(self.out_dir), modes(self.out_dir)

    def hold(self):
        """What the test itself put outside is held too."""
        self.held = files(self.out_dir), modes(self.out_dir)

    def tearDown(self):
        self.assertEqual((files(self.out_dir), modes(self.out_dir)), self.held)

    def deep(self, folder):
        """200 folders, one in the other, below `folder`, a file in the last, the deepest path
        over the 1,024 bytes a path may have; and the limits of recursion and of open files so
        low that a removal may take neither for a level. The last folder is made first: what
        the system asks for a step grows with the depth it is made at."""
        name, levels = "a-long-name", 200
        self.assertGreater(levels * len(name), 1024)
        inner, outer = os.path.join(folder, name), os.path.join(folder, "outer")
        text(os.path.join(inner, "f"), "")
        self.addCleanup(subprocess.run, ("/bin/rm", "-rf", folder), stderr=subprocess.DEVNULL)
        for _ in range(levels - 1):
            os.mkdir(outer)
            os.rename(inner, os.path.join(outer, name))
            os.rename(outer, inner)
        frame, depth = sys._getframe(), 0
        while frame:
            frame, depth = frame.f_back, depth + 1
        self.addCleanup(sys.setrecursionlimit, sys.getrecursionlimit())
        sys.setrecursionlimit(depth + 100)
        free = os.open(os.devnull, os.O_RDONLY)
        os.close(free)
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        self.addCleanup(resource.setrlimit, resource.RLIMIT_NOFILE, (soft, hard))
        resource.setrlimit(resource.RLIMIT_NOFILE, (free + 8, hard))


class MakingTest(Base):
    """A1, A3: section 3's steps 1 to 4."""

    def assert_nothing_made(self):
        self.assertEqual(os.listdir(self.cache), [])

    def test_a_shallow_source_is_refused(self):
        shallow = os.path.join(self.tmp, "shallow")
        self.git(self.tmp, "clone", "-q", "--depth", "1", "-b", "work", "file://" + self.repo,
                 shallow)
        self.refused(2, "shallow", source=shallow, main=self.sha)
        self.assert_nothing_made()

    def test_a_partial_clone_is_refused(self):
        self.git(self.repo, "config", "uploadpack.allowFilter", "true")
        partial = os.path.join(self.tmp, "partial")
        self.git(self.tmp, "clone", "-q", "--filter=blob:none", "file://" + self.repo, partial)
        self.refused(2, "partial clone", source=partial)
        self.assert_nothing_made()

    def test_a_path_alternates_cannot_hold_is_refused(self):
        odd = os.path.join(self.tmp, "a\nb")
        shutil.copytree(self.repo, odd)
        self.refused(2, "alternates", source=odd)
        self.assert_nothing_made()

    def test_a_path_with_a_quote_a_space_and_a_hash_is_held(self):
        odd = os.path.join(self.tmp, '#a "b" c')
        shutil.copytree(self.repo, odd)
        self.assertEqual(data(os.path.join(self.make(source=odd).tree, "b.txt")), b"two\n")

    def test_an_absent_sha_a_short_one_and_a_tags_id_are_refused(self):
        self.refused(2, "commit", sha="f" * len(self.sha))
        self.refused(2, "commit", sha=self.sha[:12])
        self.refused(2, "commit", sha="work")
        self.git(self.repo, "tag", "-am", "t", "noted", self.sha)
        self.refused(2, "commit", sha=self.git(self.repo, "rev-parse", "noted"))
        self.assert_nothing_made()

    def test_an_absent_main_commit_is_refused(self):
        self.refused(2, "main", main="e" * len(self.sha))
        self.assert_nothing_made()

    def test_no_repository_and_a_source_that_is_gone_are_refused(self):
        self.refused(2, "repository", source=self.home)
        self.refused(2, "repository", source=os.path.join(self.tmp, "gone"))
        self.assert_nothing_made()

    def test_a_name_that_is_no_gate_id_is_refused(self):
        self.refused(2, "gate id", gid="../x")
        self.refused(2, "gate id", gid="")
        self.assert_nothing_made()

    def test_no_path_that_exists_is_made_over(self):
        kept = text(os.path.join(self.root, GID, "kept"), "k")
        with self.assertRaises(checkout.CheckoutError) as got:
            self.make()
        self.assertEqual(got.exception.code, 2)
        self.assertEqual(data(kept), b"k")

    def test_a_root_that_is_a_link_is_refused(self):
        other = os.path.join(self.tmp, "other")
        os.mkdir(other)
        os.makedirs(os.path.dirname(self.root))
        os.symlink(other, self.root)
        self.refused(2, "link")
        self.assertEqual(os.listdir(other), [])

    def levels(self):
        return [os.path.join(self.cache, *self.root[len(self.cache) + 1:].split("/")[:n])
                for n in (1, 2, 3)]

    def another_process(self, act):
        """`os.mkdir` at its seam: another process made each level of the root a moment ago."""
        real, levels = os.mkdir, self.levels()

        def mkdir(path, *args, **kw):
            if path in levels:
                act(real, path)
            return real(path, *args, **kw)

        return mock.patch.object(os, "mkdir", mkdir)

    def test_a_level_another_process_has_just_made_is_taken(self):
        with self.another_process(lambda mkdir, path: mkdir(path, 0o755)):
            checkout._make_root(self.root)
        self.assertEqual([stat.S_IMODE(os.lstat(p).st_mode) for p in self.levels()],
                         [0o755, 0o700, 0o700])

    def test_a_level_another_process_has_just_made_is_judged(self):
        other = os.path.join(self.tmp, "other")
        os.mkdir(other, 0o755)
        with self.another_process(lambda mkdir, path: os.symlink(other, path)):
            self.refused(2, "link")
        self.assertEqual((os.listdir(other), stat.S_IMODE(os.stat(other).st_mode)), ([], 0o755))

    def test_a_level_swapped_for_a_link_has_no_mode_changed(self):
        """The root's levels are made 0700 on a descriptor, never by a path."""
        other = os.path.join(self.tmp, "other")
        os.mkdir(other, 0o755)
        os.makedirs(self.root)
        real = checkout._own_folder

        def swap(path):
            why = real(path)
            if path == self.root:
                os.rmdir(path)
                os.symlink(other, path)
            return why

        with mock.patch.object(checkout, "_own_folder", swap):
            with self.assertRaises(checkout.CheckoutError):
                checkout._make_root(self.root)
        self.assertEqual(stat.S_IMODE(os.stat(other).st_mode), 0o755)

    def test_a_cache_inside_a_checkout_of_the_source_is_refused(self):
        linked = os.path.join(self.tmp, "linked")
        self.git(self.repo, "worktree", "add", "-q", linked, "work")
        spelled = [self.repo, linked]
        if os.path.exists(os.path.join(self.tmp, "REPO")):
            spelled.append(os.path.join(self.tmp, "REPO"))
        for folder in spelled:
            env = dict(self.env, XDG_CACHE_HOME=os.path.join(folder, "cache"))
            with self.assertRaises(checkout.CheckoutError) as got:
                checkout.make(self.repo, self.sha, self.main, self.state, GID, env=env)
            self.assertEqual(got.exception.code, 2, got.exception.note)
            self.assertIn("inside", got.exception.note)
            self.assertFalse(os.path.lexists(os.path.join(folder, "cache")))

    def test_a_cache_inside_a_work_tree_git_does_not_list_is_refused(self):
        """With a git folder of its own place, `git worktree list` names that folder alone."""
        apart = os.path.join(self.tmp, "apart")
        self.git(self.tmp, "clone", "-q", "--separate-git-dir", os.path.join(self.tmp, "gitdir"),
                 "-b", "work", self.repo, apart)
        self.assertNotIn(apart, self.git(apart, "worktree", "list", "--porcelain").split())
        env = dict(self.env, XDG_CACHE_HOME=os.path.join(apart, "cache"))
        with self.assertRaises(checkout.CheckoutError) as got:
            checkout.make(apart, self.sha, self.main, self.state, GID, env=env)
        self.assertEqual(got.exception.code, 2, got.exception.note)
        self.assertIn("inside", got.exception.note)
        self.assertFalse(os.path.lexists(os.path.join(apart, "cache")))

    def swapped(self, path, other):
        """`path` moved aside, and a link to `other` in its place."""
        os.rename(path, path + "-was")
        os.symlink(other, path)

    def test_a_root_swapped_for_a_link_as_the_folder_is_made(self):
        """Review 2's F2: the checkout's own folder is made in the root that was judged."""
        outside = os.path.join(self.tmp, "outside")
        text(os.path.join(outside, "keep"), "k")
        before, real, hit = files(self.tmp + "/outside"), os.mkdir, []

        def mkdir(path, *args, **kw):
            if os.path.basename(path) == GID and not hit:
                hit.append(path)
                self.swapped(self.root, outside)
            return real(path, *args, **kw)

        with mock.patch.object(os, "mkdir", mkdir):
            self.refused(1, "")
        self.assertEqual((len(hit), files(outside), os.listdir(outside)), (1, before, ["keep"]))

    def test_a_repository_swapped_for_a_link_is_not_written_to(self):
        """Review 2's F2: the list of borrowed objects goes into the repository made here."""
        other = os.path.join(self.tmp, "other.git")
        text(os.path.join(other, "objects", "info", "alternates"), "/another/one\n")
        before = files(other)

        def at(step):
            if step == "repository":
                self.swapped(os.path.join(self.root, GID, "repo.git"), other)

        with mock.patch.object(checkout, "at", at):
            self.refused(1, "")
        self.assertEqual(files(other), before)

    def test_the_folder_the_repository_and_the_tree(self):
        made = self.make()
        self.assertEqual(made.path, os.path.join(self.root, GID))
        for path in (made.path, self.root, os.path.dirname(self.root)):
            self.assertEqual(stat.S_IMODE(os.lstat(path).st_mode), 0o700, path)
        self.assertEqual(sorted(os.listdir(made.path)), ["repo.git", "tree"])
        self.assertEqual(self.git(made.repo, "rev-parse", "--is-bare-repository"), "true")
        self.assertEqual(self.git(made.repo, "for-each-ref", "--format=%(refname) %(objectname)"),
                         "refs/heads/main " + self.main)
        info = os.path.join(made.repo, "info")
        self.assertEqual(os.listdir(info) if os.path.isdir(info) else [], [])
        self.assertEqual(data(os.path.join(made.repo, "objects", "info", "alternates")),
                         os.fsencode(os.path.join(self.repo, ".git", "objects")) + b"\n")
        self.assertEqual(self.git(made.tree, "rev-parse", "HEAD"), self.sha)
        self.assertEqual(self.git(made.tree, "rev-parse", "HEAD^{tree}"),
                         self.git(self.repo, "rev-parse", self.sha + "^{tree}"))
        self.assertNotEqual(self.git(made.tree, "symbolic-ref", "-q", "HEAD", ok=False).returncode,
                            0)
        self.assertEqual(self.git(made.tree, "status", "--porcelain"), "")
        self.assertEqual((made.sha, made.main, made.venvs), (self.sha, self.main, {}))

    def test_a_linked_worktree_and_the_common_directory_are_sources(self):
        linked = os.path.join(self.tmp, "linked")
        self.git(self.repo, "worktree", "add", "-q", linked, "work")
        for n, source in enumerate((linked, os.path.join(self.repo, ".git")), 1):
            made = self.make(gid="20261218-101112-%d" % n, source=source)
            self.assertEqual(made.common, os.path.join(self.repo, ".git"))
            self.assertEqual(made.checkouts, [self.repo, linked])

    def test_the_confirmation_is_read_from_the_checkout(self):
        real = checkout._git

        def lies(at, says):
            def fn(cwd, *args, **kw):
                return (0, says, "") if args == at else real(cwd, *args, **kw)
            return fn

        for at, says, word in ((("rev-parse", "--verify", "HEAD"), self.main, "HEAD"),
                               (("rev-parse", "--verify", "HEAD^{tree}"), self.main, "tree"),
                               (("ls-files", "-z", "--others"), "x\0", "untracked")):
            with mock.patch.object(checkout, "_git", lies(at, says)):
                self.refused(1, word)

    def test_a_failure_of_git_is_exit_1_with_its_line_and_no_folder(self):
        real = checkout._git

        def full(cwd, *args, **kw):
            if "worktree" in args and "add" in args:
                return 128, "", "fatal: No space left on device"
            return real(cwd, *args, **kw)

        with mock.patch.object(checkout, "_git", full):
            self.refused(1, "No space left on device")
        self.assertEqual(os.listdir(self.root), [])

    def test_a_cut_while_it_is_made_removes_the_folder_and_goes_on(self):
        def cut(step):
            if step == "worktree":
                raise land.Red("cut", land.CUT)

        with mock.patch.object(checkout, "at", cut):
            with self.assertRaises(land.Red) as got:
                self.make()
        self.assertEqual(got.exception.step, "cut")
        self.assertEqual(os.listdir(self.root), [])

    def test_no_hook_of_the_source_runs(self):
        ran = os.path.join(self.tmp, "ran")
        hook = text(os.path.join(self.repo, ".git", "hooks", "post-checkout"),
                    "#!/bin/sh\necho x > '%s'\n" % ran)
        os.chmod(hook, 0o755)
        self.make()
        self.assertFalse(os.path.exists(ran))

    def test_the_root_is_the_caches_by_the_state_roots_real_path(self):
        """A3, F11."""
        key = hashlib.sha256(os.fsencode(self.state)).hexdigest()[:16]
        tail = os.path.join("agentik", "gate-checkouts", key)
        self.assertEqual(self.root, os.path.join(self.cache, tail))
        link = os.path.join(self.tmp, "state-link")
        os.symlink(self.state, link)
        self.assertEqual(checkout.root_for(link, self.env), self.root)
        self.assertNotEqual(checkout.root_for(self.home, self.env), self.root)
        for cache in (None, "", "relative"):
            env = {"HOME": self.home}
            if cache is not None:
                env["XDG_CACHE_HOME"] = cache
            self.assertEqual(checkout.root_for(self.state, env),
                             os.path.join(self.home, ".cache", tail))
        with self.assertRaises(checkout.CheckoutError):
            checkout.root_for(None, self.env)

    def test_a_run_with_no_gate_id_is_named_by_its_process(self):
        """A3, F12."""
        made = self.make(gid=None)
        self.assertEqual(os.path.basename(made.path), "pid-%d" % os.getpid())


class Sha256Test(Base):
    object_format = "sha256"

    def test_the_repository_is_in_the_sources_object_format(self):
        made = self.make()
        self.assertEqual(self.git(made.repo, "rev-parse", "--show-object-format"), "sha256")
        self.assertEqual(data(os.path.join(made.tree, "b.txt")), b"two\n")
        self.assertEqual(made.empty_tree, hashlib.sha256(b"tree 0\0").hexdigest())
        env = made.environment(self.env, None, scan=True)
        self.git(made.tree, "check-attr", "-a", "a.txt", env=env)


EXPLICIT = ("-c", "safe.bareRepository=explicit")


class NamedTest(Base):
    """Row s1-git-embedded-bare-repository, A1 and A2: every call that enters a bare repository
    names it, so each works where git takes none that it finds by folder."""

    def setUp(self):
        super().setUp()
        safe = tuple(checkout.GIT_SAFE)
        forced = mock.patch.object(checkout, "GIT_SAFE",
                                   safe if EXPLICIT[1] in safe else safe + EXPLICIT)
        forced.start()
        self.addCleanup(forced.stop)

    def refs(self, repo):
        return self.git(self.tmp, "--git-dir", repo, "for-each-ref", "refs/agentik/")

    def bare(self, name):
        """A bare repository of `name`, its two branches the source's."""
        path = os.path.join(self.tmp, name)
        self.git(self.tmp, "clone", "-q", "--bare", self.repo, path)
        return path

    def test_a_checkout_is_made_confirmed_and_released(self):
        made = self.make()
        self.assertEqual(self.git(made.tree, "rev-parse", "HEAD", "refs/heads/main").split(),
                         [self.sha, self.main])
        self.assertEqual(self.git(made.tree, "status", "--porcelain"), "")
        self.assertEqual(made.changed(), [])
        self.assertNotEqual(self.refs(os.path.join(self.repo, ".git")), "")
        self.assertTrue(made.remove())
        self.assertEqual(self.refs(os.path.join(self.repo, ".git")), "")
        self.assertEqual((os.listdir(self.root), self.lines), ([], []))

    def test_the_empty_tree_is_the_formats_own(self):
        made = self.make()
        want = self.git(self.tmp, "--git-dir", made.repo, "mktree")      # its input is empty
        self.assertEqual((made.empty_tree, len(want)), (want, len(self.sha)))


    # -- A3: a source that is itself a bare repository, whatever its name

    def held_listed_let_go(self, source, common):
        for n in "a first job", "the next, once the first one's ref is gone":
            made = self.make(source=source)
            self.assertEqual((made.common, data(os.path.join(made.tree, "b.txt"))),
                             (common, b"two\n"), n)
            self.assertEqual(self.refs(common), "%s commit\trefs/agentik/gate/%s/%s"
                             % (self.sha, GID, os.path.basename(self.root)))
            self.assertTrue(made.remove())
            self.assertEqual((self.refs(common), self.lines), ("", []))
        return made

    def test_a_bare_source_of_any_name_is_held_listed_and_let_go(self):
        for name in "src.git", "store":
            with self.subTest(name):
                bare = self.bare(name)
                self.assertEqual(self.held_listed_let_go(bare, bare).checkouts, [])

    def test_a_bare_sources_ref_of_another_job_is_seen(self):
        bare = self.bare("store")
        self.git(self.tmp, "--git-dir", bare, "update-ref", "refs/agentik/gate/%s/x" % GID,
                 self.sha)
        self.refused(1, "another job's", source=bare)

    def test_a_worktree_of_a_bare_repository_is_a_source(self):
        bare, linked = self.bare("store"), os.path.join(self.tmp, "linked")
        self.git(self.tmp, "--git-dir", bare, "worktree", "add", "-q", linked, "work")
        for source in linked, bare:
            self.assertEqual(self.held_listed_let_go(source, bare).checkouts, [linked])

    def test_a_git_folder_apart_from_its_checkout_is_a_source(self):
        apart, folder = os.path.join(self.tmp, "apart"), os.path.join(self.tmp, "folder")
        self.git(self.tmp, "clone", "-q", "--separate-git-dir", folder, "-b", "work", self.repo,
                 apart)
        self.git(apart, "branch", "-q", "main", self.main)
        for source in apart, folder:
            self.held_listed_let_go(source, folder)

    def test_a_bare_repository_that_the_git_file_beside_it_names_is_a_source(self):
        bare = self.bare(os.path.join("project", ".bare"))
        text(os.path.join(self.tmp, "project", ".git"), "gitdir: ./.bare\n")
        self.held_listed_let_go(bare, bare)

    def test_an_enclosing_repository_explains_the_refusal(self):
        self.git(self.home, "init", "-q", "-b", "main")
        bare = self.bare(os.path.join(self.home, "store"))
        self.refused(2, "enclosing repository", source=bare)
        self.refused(2, "cannot use bare repository", source=bare)
        self.assertEqual(self.refs(bare), "")

    def test_a_bare_repository_below_a_checkout_is_no_source(self):
        """A commit may have brought it there: git refuses it, with nothing made."""
        beside = self.bare(os.path.join("repo", "part", "store"))
        self.refused(2, "bare", source=beside)
        text(os.path.join(self.repo, "part", ".git"), "gitdir: store\n")
        self.refused(2, "bare", source=beside)
        os.symlink(self.bare("outside"), os.path.join(self.repo, "link"))
        self.refused(2, "bare", source=os.path.join(self.repo, "link"))


class PairTest(Base):
    """A4: the pair is on every git call of the module, and in no environment it gives."""

    def test_each_git_call_of_a_making_a_removal_and_a_sweep_holds_the_pair(self):
        real, calls = subprocess.run, []

        def run(argv, *args, **kw):
            if argv[0] == "git":
                calls.append(tuple(argv))
            return real(argv, *args, **kw)

        venv = os.path.join(self.repo, ".venv")
        os.makedirs(venv)
        text(os.path.join(venv, "pyvenv.cfg"), "home = /usr/bin\n")
        with mock.patch.object(subprocess, "run", run):
            made = self.make(links=lambda tree: [".venv"])
            self.assertEqual(made.changed(), [])
            checkout.digests(self.repo, [".venv"])
            checkout.environment_now(self.repo, self.env, None)
            made.remove()
            self.make()
            checkout.sweep(self.root, set, self.lines.append)
        for verb in ("for-each-ref", "update-ref", "hash-object", "worktree", "ls-files", "init",
                     "check-ignore", "status", "config"):
            self.assertTrue([c for c in calls if verb in c], verb)
        safe = ("-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null") + EXPLICIT
        for call in calls:
            self.assertEqual(call[1:7], safe, call)
        self.assertEqual((checkout.GIT_SAFE, land.GIT_SAFE), (safe, safe))

    def test_the_environment_of_a_check_gains_nothing(self):
        """The refuter's F1: a check's own git still takes a bare repository it finds."""
        made, bare = self.make(), os.path.join(self.tmp, "store")
        self.git(self.tmp, "init", "-q", "--bare", bare)
        held = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "a.b", "GIT_CONFIG_VALUE_0": "c"}
        for barrier, first in ((None, []), (held, [("a.b", "c")])):
            for scan in False, True:
                env = made.environment(self.env, barrier, scan=scan)
                self.assertEqual(pairs(env), first + FOUR)
                self.assertEqual({k for k in env if not k.startswith("GIT_CONFIG_")} - set(self.env),
                                 {"GIT_ATTR_NOSYSTEM", "GIT_NO_REPLACE_OBJECTS", "GIT_GRAFT_FILE",
                                  "GOWORK", "GOENV", "PWD"} | ({"GIT_ATTR_SOURCE"} if scan
                                                               else set()))
                self.assertEqual(self.git(bare, "rev-parse", "--git-dir", env=env), ".")


class PlantedTest(Base):
    """A6: a folder below a checkout's tree in a bare repository's shape, whose config names
    programs. No call of `checkout` or `land` run in it or below it starts one. `core.fsmonitor`
    is off in every call; a hook that the config names is off by no setting (settle's
    `programs_off`), so it is what shows that the folder's config was read."""

    def setUp(self):
        super().setUp()
        self.planted = os.path.join(self.repo, "part", "store")
        self.below = os.path.join(self.planted, "deep", "er")
        self.marker = os.path.join(self.tmp, "marker")
        self.git(self.tmp, "clone", "-q", "--bare", self.repo, self.planted)
        text(os.path.join(self.below, "f"), "")
        text(os.path.join(self.planted, "Makefile"), "A ?= b\n")
        said = "#!/bin/sh\necho %s >> '" + self.marker + "'\n"
        for name in "fsmonitor", "hook":
            os.chmod(text(os.path.join(self.tmp, name), said % name), 0o755)
        for key, value in (("core.fsmonitor", os.path.join(self.tmp, "fsmonitor")),
                           ("core.bare", "false"), ("core.worktree", self.planted),
                           ("safe.bareRepository", "all"),
                           ("hook.x.command", os.path.join(self.tmp, "hook"))):
            self.git(self.tmp, "--git-dir", self.planted, "config", key, value)
        for event in "reference-transaction", "post-index-change":
            self.git(self.tmp, "--git-dir", self.planted, "config", "--add", "hook.x.event", event)

    def calls(self):
        """Each way the two modules start git in a folder that is given: (its name, the call)."""
        return (
            ("make", lambda at: checkout.make(at, self.sha, self.main, self.state, GID,
                                              note=self.lines.append)),
            ("digests", lambda at: checkout.digests(at, [".venv"])),
            ("makefile_names", checkout.makefile_names),
            ("environment_now", lambda at: checkout.environment_now(at, self.env, None)),
            ("land.read", lambda at: land.read(at, "status")),
            ("land.read_z", lambda at: land.read_z(at, *land.STATUS)),
            ("land.git_bytes", lambda at: land.git_bytes(at, *land.STATUS)),
            ("land.run", lambda at: land.run(at, "git", "add", ":/Makefile")),
            ("land.intent_to_add", land.intent_to_add),
            ("land.staged", land.staged),
            ("land.worktrees", land.worktrees))

    def ran(self, git=None):
        """{(the call, where): the programs that it started}."""
        out = {}
        for name, call in self.calls():
            for where in self.planted, self.below:
                os.utime(self.below + "/f")
                with contextlib.suppress(checkout.CheckoutError, land.Red):
                    call(where)
                if os.path.exists(self.marker):
                    out[name, os.path.relpath(where, self.repo)] = \
                        sorted(set(data(self.marker).decode().split()))
                    os.unlink(self.marker)
        return out

    def test_no_call_in_or_below_a_planted_folder_starts_its_programs(self):
        self.assertEqual(self.ran(), {})

    def test_the_planted_programs_run_where_git_may_find_the_folder(self):
        """The control: with the pair's value as git's default, the same calls start them."""
        def by_folder(module):
            return mock.patch.object(module, "GIT_SAFE", tuple(
                "safe.bareRepository=all" if a == EXPLICIT[1] else a for a in module.GIT_SAFE))

        with by_folder(checkout), by_folder(land):
            ran = self.ran()
        for call in ("make", "part/store"), ("land.run", "part/store"):
            self.assertEqual(ran.get(call), ["hook"], ran)


class NamedSha256Test(NamedTest):
    object_format = "sha256"


class LeakTest(Base):
    """A2: each input of section 1 changes a worktree linked to the source, and neither the
    checkout nor a clean clone."""

    def seen(self, tree, env):
        """The file's bytes, its attribute and the status, an untracked `junk` put in."""
        text(os.path.join(tree, "junk"), "")
        return (data(os.path.join(tree, "a.txt")),
                self.git(tree, "check-attr", "eol", "--", "a.txt", env=env),
                self.git(tree, "status", "--porcelain", env=env))

    def compare(self, part, env=None, dirty=None):
        """The linked worktree's reading must differ in `part`, the checkout's in nothing."""
        env = dict(self.env, **(env or {}))
        linked = os.path.join(self.tmp, "linked")
        self.git(self.repo, "worktree", "add", "-q", "--detach", linked, self.sha, env=env)
        if dirty:
            dirty(linked)
        made = checkout.make(linked, self.sha, self.main, self.state, GID, env=env,
                             note=self.lines.append)
        clean = made.environment(env, None)
        clone = os.path.join(self.tmp, "clone")
        self.git(self.tmp, "clone", "-q", "--no-checkout", self.repo, clone, env=clean)
        self.git(clone, "checkout", "-q", "--detach", self.sha, env=clean)
        want = self.seen(clone, clean)
        self.assertEqual(want, (b"one\n", "a.txt: eol: unspecified", "?? junk"))
        self.assertNotEqual(self.seen(linked, land.git_env(env))[part], want[part],
                            "the input does not leak")
        self.assertEqual(self.seen(made.tree, clean), want)

    def rule(self, *where):
        return text(os.path.join(*where), "a.txt text eol=crlf\n")

    def test_info_attributes(self):
        self.rule(self.repo, ".git", "info", "attributes")
        self.compare(0)

    def test_info_attributes_as_check_attr_reads_them(self):
        self.rule(self.repo, ".git", "info", "attributes")
        self.compare(1)

    def test_info_exclude(self):
        text(os.path.join(self.repo, ".git", "info", "exclude"), "junk\n")
        self.compare(2)

    def test_the_sources_attributes_file(self):
        self.git(self.repo, "config", "core.attributesFile", self.rule(self.tmp, "attrs"))
        self.compare(1)

    def test_the_sources_autocrlf(self):
        self.git(self.repo, "config", "core.autocrlf", "true")
        self.compare(0)

    def test_an_index_mark(self):
        def dirty(linked):
            text(os.path.join(linked, "a.txt"), "edited\n")
            self.git(linked, "update-index", "--skip-worktree", "a.txt")
            self.assertEqual(self.git(linked, "status", "--porcelain"), "")
        self.compare(0, dirty=dirty)

    def test_a_global_file(self):
        text(os.path.join(self.home, ".gitconfig"), "[core]\n\tautocrlf = true\n")
        self.compare(0)

    def test_the_users_attributes_file(self):
        self.rule(self.tmp, "config", "git", "attributes")
        self.compare(1, env={"XDG_CONFIG_HOME": os.path.join(self.tmp, "config")})

    def test_the_users_excludes_file(self):
        text(os.path.join(self.tmp, "config", "git", "ignore"), "junk\n")
        self.compare(2, env={"XDG_CONFIG_HOME": os.path.join(self.tmp, "config")})

    def test_a_system_file(self):
        system = text(os.path.join(self.tmp, "system"), "[core]\n\tautocrlf = true\n")
        self.compare(0, env={"GIT_CONFIG_SYSTEM": system})

    def test_main_moved_after_it_was_made(self):
        linked = os.path.join(self.tmp, "linked")
        self.git(self.repo, "worktree", "add", "-q", "--detach", linked, self.sha)
        made = self.make()
        self.git(self.repo, "update-ref", "refs/heads/main", self.sha)
        self.assertEqual(self.git(linked, "rev-parse", "refs/heads/main"), self.sha)
        self.assertEqual(self.git(made.tree, "rev-parse", "refs/heads/main"), self.main)

    def test_what_the_checkout_writes_stays_there(self):
        made = self.make()
        before = files(os.path.join(self.repo, ".git"))
        text(os.path.join(made.tree, "new"), "n\n")
        self.git(made.tree, "add", "new")
        self.git(made.tree, "commit", "-qm", "in the checkout")
        self.git(made.tree, "update-ref", "refs/heads/main", "HEAD")
        self.assertEqual(files(os.path.join(self.repo, ".git")), before)


class EnvironmentTest(Base):
    """A4: section 4's table with F6 to F9, a test a row."""

    def out(self, env, barrier=None, checkouts=(), **kw):
        held = dict(self.env, **env)
        before = dict(held)
        got = checkout.environment(held, barrier, checkouts, note=self.lines.append, **kw)
        self.assertEqual(held, before)
        return got

    def test_every_git_name_goes(self):
        names = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_NAMESPACE",
                 "GIT_SHALLOW_FILE", "GIT_ATTR_SOURCE", "GIT_CONFIG_SYSTEM",
                 "GIT_CONFIG_PARAMETERS", "GIT_REPLACE_REF_BASE", "GIT_OBJECT_DIRECTORY",
                 "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_A_NAME_TO_COME", "GIT_CONFIG_KEY_9")
        got = self.out({n: "x" for n in names})
        self.assertEqual([n for n in names if n in got], [])

    def test_the_configuration_files_are_off(self):
        got = self.out({"GIT_CONFIG_NOSYSTEM": "0", "GIT_CONFIG_GLOBAL": "/x",
                        "GIT_ATTR_NOSYSTEM": "0"})
        self.assertEqual([got[n] for n in ("GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL",
                                           "GIT_ATTR_NOSYSTEM")], ["1", "/dev/null", "1"])

    def test_objects_are_read_as_they_are(self):
        got = self.out({"GIT_NO_REPLACE_OBJECTS": "0", "GIT_GRAFT_FILE": "/x"})
        self.assertEqual((got["GIT_NO_REPLACE_OBJECTS"], got["GIT_GRAFT_FILE"]),
                         ("1", "/dev/null"))

    def test_the_four_pairs_come_after_the_barriers(self):
        deny = [("remote.r%d.pushurl" % n, v) for n in range(6) for v in ("", PUSH)]
        barrier = {"GIT_CONFIG_COUNT": "x", "GIT_DIR": "/x"}
        for n, (k, v) in enumerate(deny):       # from 3, so 10 sorts after 9
            barrier.update({"GIT_CONFIG_KEY_%d" % (n + 3): k, "GIT_CONFIG_VALUE_%d" % (n + 3): v})
        got = self.out({"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.autocrlf",
                        "GIT_CONFIG_VALUE_0": "true"}, barrier)
        self.assertEqual(pairs(got), deny + FOUR)
        self.assertNotIn("GIT_DIR", got)
        self.assertEqual(pairs(self.out({})), FOUR)

    def test_a_commit_with_no_identity_fails(self):
        """F7."""
        made = self.make()
        got = self.git(made.tree, "commit", "--allow-empty", "-m", "x",
                       env=made.environment(self.env, None), ok=False)
        self.assertNotEqual(got.returncode, 0)

    def test_git_prints_no_hint(self):
        """F8."""
        made = self.make()
        got = self.git(made.tree, "log", "-1", env=made.environment(self.env, None), ok=False)
        self.assertEqual((got.returncode, got.stderr), (0, ""))

    def test_the_empty_tree_is_the_attribute_source_of_a_scan_alone(self):
        """F9, its other half in Sha256Test."""
        made = self.make()
        held = dict(self.env, GIT_ATTR_SOURCE="main")
        self.assertNotIn("GIT_ATTR_SOURCE", made.environment(held, None))
        got = made.environment(held, None, scan=True)
        self.assertEqual(got["GIT_ATTR_SOURCE"], hashlib.sha1(b"tree 0\0").hexdigest())

    def test_go(self):
        got = self.out({"GOWORK": "/x/go.work", "GOFLAGS": "-run=none"})
        self.assertEqual((got["GOWORK"], "GOFLAGS" in got), ("off", False))

    def test_a_file_of_gos_own_settings_goes(self):
        """Review 2's F1: GOENV names a file that may hold GOFLAGS."""
        held = {"GOENV": text(os.path.join(self.tmp, "goenv"), "GOFLAGS=-run=^$\n")}
        self.assertEqual(self.out(held)["GOENV"], "off")
        if not shutil.which("go"):
            self.skipTest("no go here: the name alone was asked")
        for env, said in ((dict(self.env, **held), "-run=^$"), (self.out(held), "")):
            p = subprocess.run(("go", "env", "GOFLAGS"), env=dict(env, GOTOOLCHAIN="local"),
                               cwd=self.tmp, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               universal_newlines=True)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, said), p.stderr)

    def test_the_homes_own_go_settings_file_is_not_read(self):
        """GOENV=off: with no GOENV, Go reads a file below the home, which may hold GOFLAGS."""
        for parts in ((self.home, "Library", "Application Support"), (self.home, ".config")):
            text(os.path.join(*parts, "go", "env"), "GOFLAGS=-run=^$\n")
        self.assertEqual(self.out({})["GOENV"], "off")
        if not shutil.which("go"):
            self.skipTest("no go here: the name alone was asked")
        text(os.path.join(self.repo, "Makefile"), "check:\n\t@go env GOFLAGS\n")
        self.git(self.repo, "add", "Makefile")
        self.git(self.repo, "commit", "-qm", "a check")
        made = self.make(sha=self.git(self.repo, "rev-parse", "HEAD"))
        held = dict(self.env, GOTOOLCHAIN="local")
        for env, said in ((held, "-run=^$"), (made.environment(held, None), "")):
            p = subprocess.run(("make", "check"), env=env, cwd=made.tree, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, universal_newlines=True)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, said), p.stderr)

    def test_a_recipes_make_is_make(self):
        """Review 2's F1: a check that calls `$(MAKE)`, as the root's, fails whatever the caller
        calls its make."""
        text(os.path.join(self.repo, "Makefile"),
             "check:\n\t$(MAKE) --no-print-directory lints\n\nlints:\n\t@exit 1\n")
        self.git(self.repo, "add", "Makefile")
        self.git(self.repo, "commit", "-qm", "a check")
        made = self.make(sha=self.git(self.repo, "rev-parse", "HEAD"))
        for name, value in (("MAKE", "true"), ("MAKE", "make -n"), ("MAKE", "make -i"),
                            ("MAKE_COMMAND", "true")):
            with self.subTest(name=name, value=value):
                held = dict(self.env, **{name: value})
                codes = [subprocess.run(("make", "check"), cwd=made.tree, env=env,
                                        stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL).returncode
                         for env in (held, made.environment(held, None))]
                self.assertEqual((codes[0], codes[1] != 0), (0, True))

    def test_makes_own_names_go(self):
        names = ("MAKEFLAGS", "MFLAGS", "GNUMAKEFLAGS", "MAKEFILES", "MAKELEVEL")
        self.assertEqual([n for n in names if n in self.out({n: "n" for n in names})], [])

    def test_names_that_add_code_go(self):
        names = ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE", "VIRTUAL_ENV",
                 "PYTEST_ADDOPTS", "PYTEST_PLUGINS", "NODE_PATH", "NODE_OPTIONS")
        self.assertEqual([n for n in names if n in self.out({n: "x" for n in names})], [])

    def test_names_a_makefile_is_known_to_take_go(self):
        names = ("PY", "PYTHON", "AGENTIK_CODE")
        self.assertEqual([n for n in names if n in self.out({n: "x" for n in names})], [])

    def test_names_that_change_a_recipes_shell_go(self):
        names = ("BASH_ENV", "ENV", "CDPATH", "SHELLOPTS", "BASHOPTS", "BASH_FUNC_git%%",
                 "BASH_FUNC_git()", "BASH_FUNC_")
        self.assertEqual([n for n in names if n in self.out({n: "x" for n in names})], [])
        self.assertEqual(self.out({"BASH_FUN": "x"})["BASH_FUN"], "x")

    def test_a_recipes_bash_runs_what_it_is_given(self):
        held = {"SHELLOPTS": "noexec", "BASH_FUNC_true%%": "() { echo the callers; }"}
        for env, said in ((dict(self.env, **held), b""), (self.out(held), b"ran\n"),
                          (self.out({"BASH_FUNC_true%%": held["BASH_FUNC_true%%"]}), b"ran\n")):
            p = subprocess.run(("/bin/bash", "-c", "true && echo ran"), env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(p.stdout, said, p.stderr)

    def test_a_failing_assert_fails(self):
        held = {"PYTHONOPTIMIZE": "1"}
        for env, code in ((dict(self.env, **held), 0), (self.out(held), 1)):
            p = subprocess.run((sys.executable, "-c", "assert False"), env=env,
                               stderr=subprocess.DEVNULL)
            self.assertEqual(p.returncode, code)

    def test_path_loses_what_is_empty_relative_or_in_a_checkout(self):
        bin_ = os.path.join(self.repo, ".venv", "bin")
        os.makedirs(bin_)
        link = os.path.join(self.tmp, "link")
        os.symlink(bin_, link)
        beside = self.repo + "-beside/bin"
        got = self.out({"PATH": ":".join(("/usr/bin", "", "bin", bin_, link, beside, "/bin", ""))},
                       checkouts=[self.repo])
        self.assertEqual(got["PATH"], "/usr/bin:%s:/bin" % beside)
        self.assertNotIn("PATH", self.out({"PATH": "::bin"}))

    def test_a_path_inside_a_checkout_goes_by_its_value(self):
        link = os.path.join(self.tmp, "link")
        os.symlink(self.repo, link)
        gone = os.path.join(self.tmp, "gone")
        lost = {"ONE": self.repo, "TWO": self.repo + "/a/b", "THREE": link + "/a",
                "FOUR": "/usr/lib:" + self.repo + "/lib", "FIVE": gone + "/x",
                "SIX": "file://" + self.repo}
        kept = {"SEVEN": self.repo + "-beside", "EIGHT": self.tmp, "NINE": "a word", "TEN": "/"}
        got = self.out(dict(lost, **kept), checkouts=[self.repo, gone])
        self.assertEqual({k: got.get(k) for k in kept}, kept)
        self.assertEqual([k for k in lost if k in got], [])
        said = "\n".join(self.lines)
        self.assertEqual([k for k in lost if k not in said], [])
        self.assertNotIn(self.repo, said)

    def test_pwd_is_the_tree(self):
        made = self.make()
        got = made.environment(dict(self.env, PWD=self.repo), None)
        self.assertEqual(got["PWD"], os.path.realpath(made.tree))
        self.assertNotIn("PWD", self.out({"PWD": self.repo}))

    def test_the_machines_names_are_kept(self):
        inside = os.path.join(self.repo, "x")
        kept = {n: inside for n in ("HOME", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR", "TMPDIR",
                                    "LANG", "LC_ALL", "TZ", "TERM", "PYENV_ROOT", "GOPATH",
                                    "GOCACHE", "GOMODCACHE", "AGENTIK_HYGIENE_PRIVATE")}
        got = self.out(dict(kept, USER="u"), checkouts=[self.repo])
        self.assertEqual({k: got.get(k) for k in kept}, kept)
        self.assertEqual(got["USER"], "u")

    def test_the_gates_grant_and_mark_are_kept(self):
        tree = self.tracked("Makefile", "AGENTIK_CPUS ?= 1\nAGENTIK_MEM_MB ?= 1\n"
                                        "ifndef GOMAXPROCS\nendif\nOTHER ?= 1\n")
        kept = {"AGENTIK_CPUS": "2", "AGENTIK_MEM_MB": "512", "GOMAXPROCS": "2",
                "CLAUDE_SESSION_GATE_JOB": GID}
        got = self.out(dict(kept, OTHER="x"), tree=tree, drop=["CLAUDE_SESSION_*", "AGENTIK_*"])
        self.assertEqual({k: got.get(k) for k in kept}, kept)
        self.assertNotIn("OTHER", got)

    def test_check_drop_and_the_fresh_mark_go(self):
        got = self.out({"A_SESSION_ID": "x", "ONE": "x", "TWO": "x", "one": "x",
                        land.FRESH: "1"}, drop=["*_SESSION_ID", "ONE"])
        self.assertEqual(sorted(set(got) & {"A_SESSION_ID", "ONE", "TWO", "one", land.FRESH}),
                         ["TWO", "one"])

    # F6: the names a tracked Makefile takes.

    def tracked(self, name, body):
        tree = os.path.join(self.tmp, "made-up")
        if not os.path.isdir(tree):
            self.git(self.tmp, "init", "-q", tree)
        text(os.path.join(tree, name), body)
        self.git(tree, "add", name)
        return tree

    def test_each_form_a_makefile_takes_a_name_by(self):
        tree = self.tracked("Makefile", (
            "include sub/more.mk\n"
            "A1?=d\n  export A2 ?= d\nA3 \\\n  ?= d\nshow: A4 ?= d\n"
            "ifndef B1\nB1 := d\nendif\n"
            "ifeq ($(origin C1),undefined)\nC1 := d\nendif\n"
            "ifeq (${origin C2},undefined)\nC2 := d\nendif\n"
            "NOT := d\n"
            "show:\n\t@echo $(A1) $(A2) $(A3) $(A4) $(B1) $(C1) $(C2) $(D1) $(NOT)\n"))
        self.tracked("sub/more.mk", "D1 ?= d\n")
        text(os.path.join(tree, "untracked.mk"), "FREE ?= d\n")
        names = ["A1", "A2", "A3", "A4", "B1", "C1", "C2", "D1"]
        self.assertEqual(sorted(checkout.makefile_names(tree)), names)
        held = dict({n: "caller" for n in names}, FREE="kept")
        shown = subprocess.run(("make", "show"), cwd=tree, env=dict(self.env, **held),
                               stdout=subprocess.PIPE, universal_newlines=True).stdout.split()
        self.assertEqual(shown, ["caller"] * 8 + ["d"])
        got = self.out(held, tree=tree)
        self.assertEqual(got["FREE"], "kept")
        shown = subprocess.run(("make", "show"), cwd=tree, env=got, stdout=subprocess.PIPE,
                               universal_newlines=True).stdout.split()
        self.assertEqual(shown, ["d"] * 9)

    def test_path_and_home_are_never_a_makefiles(self):
        tree = self.tracked("GNUmakefile", "HOME ?= /x\nPATH ?= /x\nX ?= $(origin $(Y))\n")
        got = self.out({"X": "x"}, tree=tree)
        self.assertEqual((got["HOME"], got["PATH"], "X" in got),
                         (self.env["HOME"], self.env["PATH"], False))

    def test_a_tree_git_cannot_list_is_an_error(self):
        with self.assertRaises(checkout.CheckoutError):
            self.out({}, tree=self.home)

    def test_this_repositorys_makefiles(self):
        """Every name a tracked Makefile here takes by `?=`, `ifndef` or `origin` is dropped, the
        refuter's list among them; the names are found again by a plainer reading."""
        listed = subprocess.run(("git", "ls-files"), cwd=TOP, stdout=subprocess.PIPE,
                                universal_newlines=True).stdout.splitlines()
        makefiles = [p for p in listed if os.path.basename(p) == "Makefile"]
        self.assertGreater(len(makefiles), 8)
        plain = set()
        for path in makefiles:
            for line in data(os.path.join(TOP, path)).decode().splitlines():
                words = line.replace("?=", " ?= ").split()
                if "?=" in words:
                    plain.add(words[words.index("?=") - 1])
                if words[:1] == ["ifndef"]:
                    plain.add(words[1])
                if "$(origin " in line:
                    plain.add(line.split("$(origin ")[1].split(")")[0])
        known = {"FLOOR", "PY", "PYTHON", "PY312", "CLAUDE", "JAVA",
                 "RESP" + "EAK_PYTHON", "DECISION" + "S_TEST_JOBS", "AGENTIK_CODE",
                 "FLOOR_PYTHON", "VENV_PYTHON"}
        self.assertLessEqual(known, plain)
        names = checkout.makefile_names(TOP)
        self.assertLessEqual(plain, names)
        got = self.out({n: "/usr/bin/true" for n in plain}, tree=TOP)
        self.assertEqual(sorted(plain & set(got)), [])


class VirtualenvTest(Base):
    """A6: section 5, on a small made-up folder."""

    def setUp(self):
        super().setUp()
        self.venv = os.path.join(self.repo, ".venv")
        text(os.path.join(self.venv, "pyvenv.cfg"), "home = /usr/bin\n")
        self.module = text(os.path.join(self.venv, "lib", "m.py"), "x = 1\n")
        for name in ("pip", "pip3", "pip3.12", "pytest"):
            text(os.path.join(self.venv, "bin", name), "#!/bin/sh\n")
        os.symlink("/usr/bin/python3", os.path.join(self.venv, "bin", "python3"))
        os.symlink("python3", os.path.join(self.venv, "bin", "python"))
        os.symlink("lib", os.path.join(self.venv, "lib64"))
        os.utime(self.module, (1600000000, 1600000000))

    def test_a_copy_and_never_a_link(self):
        seen = []
        made = self.make(links=lambda tree: seen.append(tree) or [".venv"])
        self.assertEqual(seen, [made.tree])
        copy = os.path.join(made.tree, ".venv")
        self.assertFalse(os.path.islink(copy))
        source = files(self.venv)
        self.assertEqual(files(copy), {k: v for k, v in source.items()
                                       if not k.startswith("bin/pip")})
        self.assertEqual(os.stat(os.path.join(copy, "lib", "m.py")).st_mtime, 1600000000)
        self.assertEqual(made.venvs, {".venv": checkout.digest(self.venv)})
        self.assertEqual(self.git(made.tree, "status", "--porcelain"), "")

    def test_a_write_in_the_copy_leaves_the_sources_bytes(self):
        before = files(self.venv)
        made = self.make(links=lambda tree: [".venv"])
        for name in ("lib/m.py", "lib64/m.py", "bin/pytest", "pyvenv.cfg"):
            with open(os.path.join(made.tree, ".venv", name), "a") as fh:
                fh.write("changed\n")
        os.unlink(os.path.join(made.tree, ".venv", "bin", "python"))
        self.assertEqual(files(self.venv), before)

    def test_a_link_back_into_the_source_is_made_the_copys_own(self):
        os.symlink(self.module, os.path.join(self.venv, "bin", "absolute"))
        python = os.path.join(self.venv, "bin", "python3")
        os.symlink(python, os.path.join(self.venv, "bin", "chained"))
        copy = os.path.join(self.make(links=lambda tree: [".venv"]).tree, ".venv")
        self.assertEqual(os.readlink(os.path.join(copy, "bin", "absolute")),
                         os.path.join(copy, "lib", "m.py"))
        self.assertEqual(os.readlink(os.path.join(copy, "bin", "chained")),
                         os.path.join(copy, "bin", "python3"))
        self.assertEqual(os.readlink(os.path.join(copy, "bin", "python3")), "/usr/bin/python3")

    def still_leads_back(self, link):
        before = files(self.venv)
        self.refused(1, link, links=lambda tree: [".venv"])
        self.assertEqual(files(self.venv), before)

    def test_a_link_that_leads_back_through_a_link_outside_is_red(self):
        hop = os.path.join(self.tmp, "hop")
        os.symlink(os.path.join(self.venv, "lib"), hop)
        os.symlink(hop, os.path.join(self.venv, "via_hop"))
        self.still_leads_back("via_hop")

    def test_a_link_that_spells_the_source_in_another_case_is_red(self):
        other = os.path.join(self.tmp, "REPO", ".venv", "lib", "m.py")
        if not os.path.exists(other):
            self.skipTest("the volume tells one case from another")
        os.symlink(other, os.path.join(self.venv, "other_case"))
        self.still_leads_back("other_case")

    def test_a_bin_outside_the_folder_is_red_and_its_pip_stays(self):
        outside = os.path.join(self.tmp, "outside")
        pip = text(os.path.join(outside, "pip"), "p")
        shutil.rmtree(os.path.join(self.venv, "bin"))
        os.symlink(outside, os.path.join(self.venv, "bin"))
        self.refused(1, "bin", links=lambda tree: [".venv"])
        self.assertEqual(data(pip), b"p")

    def test_a_bin_that_is_a_link_in_the_copy_loses_its_pip(self):
        os.rename(os.path.join(self.venv, "bin"), os.path.join(self.venv, "scripts"))
        os.symlink("scripts", os.path.join(self.venv, "bin"))
        copy = os.path.join(self.make(links=lambda tree: [".venv"]).tree, ".venv")
        self.assertEqual(sorted(os.listdir(os.path.join(copy, "bin"))),
                         ["pytest", "python", "python3"])

    def test_a_folder_of_the_copy_swapped_for_a_link_as_it_is_cut_loose(self):
        """Review 2's F2: what is removed or replaced lies in the copy, at each such call."""
        os.mkdir(os.path.join(self.venv, "sub"))
        os.symlink(self.module, os.path.join(self.venv, "sub", "m"))
        cases = (("listdir", "bin", "pip3"), ("unlink", "bin", "pip3"), ("unlink", "sub", "m"),
                 ("symlink", "sub", "other"))
        for n, (call, folder, name) in enumerate(cases, 1):
            with self.subTest(call=call, folder=folder):
                gid = "20261218-101112-%d" % n
                there = os.path.join(self.root, gid, "tree", ".venv", folder)
                outside = os.path.join(self.tmp, "outside%d" % n)
                os.chmod(text(os.path.join(outside, name), "not the gate's"), 0o640)
                before, real, hit = (files(outside), modes(outside)), getattr(os, call), []

                def named(*args):
                    if call == "listdir":
                        return os.path.isdir(there) and os.path.samestat(os.stat(args[0]),
                                                                         os.stat(there))
                    wanted = {"symlink": "m"}.get(call, name)
                    return os.path.basename(args[-1]) == wanted

                def seam(*args, **kw):
                    if not hit and named(*args):
                        hit.append(args)
                        os.rename(there, there + "-was")
                        link(outside, there)
                    return real(*args, **kw)

                link = os.symlink
                with mock.patch.object(os, call, seam):
                    try:
                        self.make(gid=gid, links=lambda tree: [".venv"])
                    except checkout.CheckoutError as err:
                        self.assertEqual(err.code, 1, err.note)
                self.assertEqual(len(hit), 1)
                self.assertEqual((files(outside), modes(outside)), before)

    def test_a_link_to_a_folder_above_the_source_is_red(self):
        """Review 2's F4: by its path, another spelling, a link, and the volume's own name."""
        hop = os.path.join(self.tmp, "up")
        os.symlink(self.repo, hop)
        above = [self.repo, self.tmp, "/", hop]
        above += [p for p in (os.path.join(self.tmp, "REPO"), "/System/Volumes/Data" + self.repo,
                              "/System/Volumes/Data")
                  if os.path.isdir("/System/Volumes/Data" + self.repo) and os.path.isdir(p)]
        for target in above:
            with self.subTest(target=target):
                link = os.path.join(self.venv, "above")
                os.symlink(target, link)
                try:
                    self.still_leads_back("above")
                finally:
                    os.unlink(link)
                    checkout.remove(self.root, GID)

    def test_a_link_to_another_name_of_a_file_in_the_source_is_red(self):
        """Review 2's F4: a hard link outside, whose bytes are the source's."""
        twin = os.path.join(self.tmp, "twin")
        os.link(self.module, twin)
        os.symlink(twin, os.path.join(self.venv, "by_twin"))
        self.still_leads_back("by_twin")

    def test_a_link_to_a_file_elsewhere_is_kept(self):
        """One with two names of its own, neither in the source, among them."""
        one = text(os.path.join(self.tmp, "apart", "one"), "1")
        os.link(one, one + "-too")
        os.symlink(one, os.path.join(self.venv, "one"))
        copy = os.path.join(self.make(links=lambda tree: [".venv"]).tree, ".venv")
        self.assertEqual(os.readlink(os.path.join(copy, "one")), one)

    def test_a_link_to_a_folder_outside_the_copy_is_red(self):
        """P2-5: whatever the folder holds, and wherever it lies: one that holds a link into the
        source, one that does not, one beside the source, and one reached by a second link."""
        plain = os.path.dirname(text(os.path.join(self.tmp, "plain", "f"), "1"))
        back = os.path.join(self.tmp, "back")
        os.mkdir(back)
        os.symlink(os.path.join(self.venv, "lib"), os.path.join(back, "lib"))
        beside = os.path.dirname(text(os.path.join(self.repo, "side", "f"), ""))
        hop = os.path.join(self.tmp, "hop")
        os.symlink(plain, hop)
        for name, target in (("plain", plain), ("back", back), ("beside", beside), ("hop", hop)):
            with self.subTest(name=name):
                link = os.path.join(self.venv, "lib", name)
                os.symlink(target, link)
                try:
                    self.still_leads_back("lib/" + name)
                finally:
                    os.unlink(link)
                    checkout.remove(self.root, GID)

    def test_the_links_of_a_real_virtualenv_are_taken(self):
        """`python -> python3.12 -> /outside/file`, and a folder of the copy's own (`lib64`)."""
        outside = text(os.path.join(self.tmp, "versions", "bin", "python3.12"), "#!/bin/sh\n")
        bin_ = os.path.join(self.venv, "bin")
        for name in ("python", "python3"):
            os.unlink(os.path.join(bin_, name))
            os.symlink("python3.12", os.path.join(bin_, name))
        os.symlink(outside, os.path.join(bin_, "python3.12"))
        copy = os.path.join(self.make(links=lambda tree: [".venv"]).tree, ".venv")
        self.assertEqual([os.readlink(os.path.join(copy, *p.split("/"))) for p in
                          ("bin/python", "bin/python3", "bin/python3.12", "lib64")],
                         ["python3.12", "python3.12", outside, "lib"])
        self.assertEqual(os.path.realpath(os.path.join(copy, "bin", "python")), outside)

    def test_the_digests_now_are_those_a_checkout_would_hold(self):
        """What a kept record's are compared with, read from a worktree of the commit, where a
        builder's own link may stand at the name; `held` is the record's."""
        linked = os.path.join(self.tmp, "linked")
        self.git(self.repo, "worktree", "add", "-q", linked, "work")
        os.symlink(self.venv, os.path.join(linked, ".venv"))
        text(os.path.join(self.repo, "plain", "pyvenv.cfg"), "")
        text(os.path.join(self.repo, "sub", ".venv", "pyvenv.cfg"), "")
        names = [".venv", ".venv-floor", "plain", "sub/.venv", "a.txt", "../up", ""]
        held = self.make(links=lambda tree: names).venvs
        self.assertEqual(list(held), [".venv"])

        def now(given=names, held=held):
            return checkout.digests(linked, given, held, self.env)

        self.assertEqual((now(), now(held={})), (held, held))
        self.assertEqual(now(["plain", ""]), {})
        floor = text(os.path.join(self.repo, ".venv-floor", "pyvenv.cfg"), "")
        self.assertEqual(sorted(now()), [".venv", ".venv-floor"])
        shutil.rmtree(os.path.dirname(floor))
        text(os.path.join(self.venv, "lib", "n.py"), "")
        self.assertEqual((list(now()), now() != held), ([".venv"], True))
        shutil.rmtree(self.venv)
        self.assertEqual(now(), {})

    def test_the_source_is_the_main_checkouts_folder(self):
        linked = os.path.join(self.tmp, "linked")
        self.git(self.repo, "worktree", "add", "-q", linked, "work")
        mine = os.path.join(self.tmp, "builders")
        text(os.path.join(mine, "lib", "m.py"), "x = 'the builder'\n")
        os.symlink(mine, os.path.join(linked, ".venv"))
        made = self.make(source=linked, links=lambda tree: [".venv"])
        self.assertEqual(data(os.path.join(made.tree, ".venv", "lib", "m.py")), b"x = 1\n")

    def test_what_is_not_copied_is_said(self):
        tracked = os.path.join(self.repo, "plain")
        os.mkdir(tracked)
        text(os.path.join(self.repo, "sub", ".venv", "pyvenv.cfg"), "")
        text(os.path.join(self.tmp, "up", "pyvenv.cfg"), "")
        names = [".venv-floor", "plain", "sub/.venv", "a.txt", "../up", "/usr", ""]
        made = self.make(links=lambda tree: names)
        self.assertEqual(made.venvs, {})
        self.assertEqual(sorted(os.listdir(made.tree)), [".git", ".gitignore", "a.txt", "b.txt"])
        for name, why in ((".venv-floor", "absent"), ("plain", "not ignored"),
                          ("sub/.venv", "parent"), ("a.txt", "already"), ("../up", "parent")):
            self.assertTrue(any(name in ln and why in ln for ln in self.lines),
                            (name, why, self.lines))

    def test_the_digest_is_over_path_size_and_time(self):
        """F14: an edit of the same size, a new file and a name each change it; a read does not."""
        seen = [checkout.digest(self.venv)]
        self.assertEqual(checkout.digest(self.venv), seen[0])
        text(self.module, "x = 2\n")
        seen.append(checkout.digest(self.venv))
        os.utime(self.module, (1600000000, 1600000000))
        self.assertEqual(checkout.digest(self.venv), seen[0])
        extra = text(os.path.join(self.venv, "lib", "x.pth"), "")
        seen.append(checkout.digest(self.venv))
        os.rename(extra, extra + "2")
        seen.append(checkout.digest(self.venv))
        self.assertEqual(len(set(seen)), 4)

    def changing(self, times):
        """`_cp` at its seam: the source changes in each of the first `times` copies."""
        real, calls = checkout._cp, []

        def cp(source, target):
            got = real(source, target)
            calls.append(target)
            if len(calls) <= times:
                text(self.module, "x = %s\n" % ("9" * (len(calls) + 1)))
            return got

        return mock.patch.object(checkout, "_cp", cp), calls

    def test_a_source_that_changes_once_is_copied_again(self):
        patch, calls = self.changing(1)
        with patch:
            made = self.make(links=lambda tree: [".venv"])
        self.assertEqual(len(calls), 2)
        self.assertEqual(data(os.path.join(made.tree, ".venv", "lib", "m.py")), b"x = 99\n")
        self.assertEqual(made.venvs, {".venv": checkout.digest(self.venv)})

    def test_a_source_that_changes_twice_is_red(self):
        patch, calls = self.changing(2)
        with patch:
            self.refused(1, "changed while", links=lambda tree: [".venv"])
        self.assertEqual(len(calls), 2)

    def test_a_tree_swapped_for_a_link_keeps_the_first_copys_removal_out(self):
        other = os.path.join(self.tmp, "other")
        kept = text(os.path.join(other, ".venv", "keep"), "k")
        patch, calls = self.changing(1)
        with patch:
            changed = checkout._cp

            def cp(source, target):
                got = changed(source, target)
                tree = os.path.dirname(target)
                os.rename(tree, tree + "-was")
                os.symlink(other, tree)
                return got

            with mock.patch.object(checkout, "_cp", cp):
                self.refused(1, "", links=lambda tree: [".venv"])
        self.assertEqual((len(calls), data(kept)), (1, b"k"))

    def test_a_copy_that_fails_is_red(self):
        with mock.patch.object(checkout, "_cp", lambda s, t: (1, "cp: no space")):
            self.refused(1, "cp: no space", links=lambda tree: [".venv"])


class RemovalTest(OutsideBase):
    """A7."""

    def setUp(self):
        super().setUp()
        os.makedirs(self.root, 0o700)

    def stays(self, name, path, root=None):
        self.lines.clear()
        self.assertIs(checkout.remove(root or self.root, name, self.lines.append), False)
        self.assertTrue(os.path.lexists(path), path)
        self.assertEqual(len(self.lines), 1, self.lines)

    def test_a_gate_ids_and_a_process_folder_go(self):
        made = self.make()
        self.assertTrue(made.remove())
        text(os.path.join(self.root, "pid-12", "f"), "")
        self.assertTrue(checkout.remove(self.root, "pid-12"))
        self.assertEqual(os.listdir(self.root), [])
        self.assertTrue(checkout.remove(self.root, GID, self.lines.append))
        self.assertEqual(self.lines, [])
        self.assertEqual(self.git(self.repo, "worktree", "list").count("\n"), 0)

    def test_any_other_name_is_refused(self):
        for name in ("x", "pid-0", "pid-1x", "pid-", GID + "-x", GID + "\n", "20261218-101112-0",
                     "\u0662\u0660261218-101112-7"):
            kept = text(os.path.join(self.root, name, "f"), "")
            self.stays(name, kept)
        for name in ("", ".", "..", "../" + os.path.basename(self.root), None,
                     "../../../../outside"):
            self.stays(name, self.outside)

    def test_a_link_is_refused(self):
        path = os.path.join(self.root, GID)
        os.symlink(self.out_dir, path)
        self.stays(GID, path)

    def test_a_file_is_refused(self):
        self.stays(GID, text(os.path.join(self.root, GID), "f"))

    def test_a_parent_that_is_a_link_is_refused(self):
        real = os.path.join(self.tmp, "real")
        for up in (self.root, os.path.dirname(self.root),
                   os.path.dirname(os.path.dirname(self.root))):
            shutil.rmtree(os.path.join(self.cache, "agentik"), True)
            shutil.rmtree(real, True)
            os.makedirs(self.root)
            kept = os.path.join(self.root, GID, "keep")
            text(kept, "k")
            os.rename(up, real)
            os.symlink(real, up)
            self.stays(GID, kept)
            os.unlink(up)

    def test_another_owners_folder_is_refused(self):
        kept = text(os.path.join(self.root, GID, "f"), "")
        with mock.patch.object(os, "getuid", lambda: os.geteuid() + 1):
            self.stays(GID, kept)

    def test_a_root_of_another_shape_is_refused(self):
        kept = text(os.path.join(self.out_dir, GID, "f"), "")
        self.hold()
        # One thing is wrong with each: the state's key, the two names above it, its spelling.
        agentik, key = os.path.dirname(os.path.dirname(self.root)), os.path.basename(self.root)
        for root in (self.out_dir, os.path.join(agentik, "gate-checkouts", "other"),
                     os.path.join(agentik, "other", key),
                     os.path.join(self.cache, "other", "gate-checkouts", key)):
            if root != self.out_dir:
                kept = text(os.path.join(root, GID, "f"), "")
            self.stays(GID, kept, root=root)
        kept = text(os.path.join(self.root, GID, "f"), "")
        self.stays(GID, kept, root=os.path.join(self.cache, ".", os.path.relpath(
            self.root, self.cache)))
        self.stays(GID, kept, root=os.path.relpath(self.root))

    def test_a_link_inside_is_not_followed(self):
        text(os.path.join(self.root, GID, "f"), "")
        os.symlink(self.out_dir, os.path.join(self.root, GID, "link"))
        self.assertTrue(checkout.remove(self.root, GID))

    def test_a_folder_with_no_write_mode_goes(self):
        folder = os.path.dirname(text(os.path.join(self.root, GID, "ro", "deep", "f"), ""))
        os.chmod(folder, 0o500)
        os.chmod(os.path.dirname(folder), 0o500)
        self.assertTrue(checkout.remove(self.root, GID, self.lines.append), self.lines)

    def test_a_folder_with_no_write_mode_that_holds_links_out_goes(self):
        folder = os.path.join(self.root, GID, "ro")
        os.makedirs(os.path.join(folder, "deep"))
        for where in (folder, os.path.join(folder, "deep")):
            os.symlink(self.out_dir, os.path.join(where, "a_folder"))
            os.symlink(self.outside, os.path.join(where, "a_file"))
        os.chmod(os.path.join(folder, "deep"), 0o500)
        os.chmod(folder, 0o500)
        self.assertTrue(checkout.remove(self.root, GID, self.lines.append), self.lines)

    def test_an_empty_folder_that_cannot_be_read_goes(self):
        folder = os.path.join(self.root, GID, "none")
        os.makedirs(folder)
        os.chmod(folder, 0)
        self.assertTrue(checkout.remove(self.root, GID, self.lines.append), self.lines)

    def unread(self, mode, *below, gid=GID):
        """A folder of `mode` in the checkout, or the checkout's own, that holds a file, a folder
        and a link out."""
        folder = os.path.join(self.root, gid, *below)
        text(os.path.join(folder, "deep", "f"), "")
        text(os.path.join(folder, "f"), "")
        os.symlink(self.out_dir, os.path.join(folder, "link"))
        os.chmod(folder, mode)
        self.addCleanup(lambda: os.path.isdir(folder) and os.chmod(folder, 0o700))
        return folder

    @unittest.skipUnless(sys.platform == "darwin", "no descriptor of a folder not to be read")
    def test_a_folder_its_owner_cannot_read_goes(self):
        cases = [(mode, below) for mode in (0o300, 0o100) for below in (("unread",), ())]
        for n, (mode, below) in enumerate(cases, 1):
            with self.subTest(mode=oct(mode), below=below):
                gid = "20261218-101112-%d" % n
                self.unread(mode, *below, gid=gid)
                self.assertTrue(checkout.remove(self.root, gid, self.lines.append), self.lines)

    def searched(self, act):
        """`os.open` at its seam: `act()` runs between the open that was refused and the next."""
        real, hit = os.open, []

        def opened(path, flags, *args, **kw):
            if flags & 0x40000000 and not hit:
                hit.append(path)
                act()
            return real(path, flags, *args, **kw)

        return mock.patch.object(os, "open", opened), hit

    @unittest.skipUnless(sys.platform == "darwin", "no descriptor of a folder not to be read")
    def test_an_unread_folder_swapped_before_it_is_opened_again(self):
        """No mode is changed by a name: what takes the name may be a file outside."""
        cases = (os.symlink, self.out_dir), (os.symlink, self.outside), (os.link, self.outside)
        for n, (take, target) in enumerate(cases, 1):
            with self.subTest(take=take.__name__, target=target):
                gid = "20261218-101112-%d" % n
                folder = self.unread(0o300, "unread", gid=gid)

                def swap():
                    os.rename(folder, folder + "-was")
                    take(target, folder)

                patch, hit = self.searched(swap)
                with patch:
                    checkout.remove(self.root, gid, self.lines.append)
                self.assertEqual(hit, ["unread"])
                self.assertEqual((files(self.out_dir), modes(self.out_dir)), self.held)
                self.assertTrue(checkout.remove(self.root, gid, self.lines.append), self.lines)

    @unittest.skipUnless(sys.platform == "darwin", "no descriptor of a folder not to be read")
    def test_an_unread_folder_of_another_owner_keeps_its_mode(self):
        folder = self.unread(0o300, "unread")
        other = mock.patch.object(os, "getuid", lambda: os.geteuid() + 1)
        patch, hit = self.searched(other.start)
        try:
            with patch:
                self.stays(GID, folder)
        finally:
            if hit:
                other.stop()
        self.assertEqual((hit, stat.S_IMODE(os.lstat(folder).st_mode)), (["unread"], 0o300))

    def after_the_test(self, act):
        """`_refusal` at its seam: `act()` runs once it has judged, before the removal."""
        real = checkout._refusal

        def judged(root, name):
            why = real(root, name)
            act()
            return why

        return mock.patch.object(checkout, "_refusal", judged)

    def test_a_folder_swapped_for_a_link_after_the_test(self):
        """Review 1's F1, at the top."""
        path = os.path.join(self.root, GID)
        os.mkdir(path)

        def swap():
            os.rmdir(path)
            os.symlink(self.out_dir, path)

        with self.after_the_test(swap):
            self.stays(GID, path)

    def test_a_folder_inside_swapped_for_a_link_before_it_is_opened(self):
        """Review 1's F1, below the top: at `os.path.islink`, at a change of its mode by a
        name, and at the open that follows no link."""
        ro = os.path.dirname(text(os.path.join(self.root, GID, "ro", "f"), ""))
        os.chmod(ro, 0o500)
        islink, chmod, open_, swapped = os.path.islink, os.chmod, os.open, []

        def swap():
            if not swapped:
                swapped.append(ro)
                os.rename(ro, ro + "-was")
                os.symlink(self.out_dir, ro)

        def linked(path):
            got = islink(path)
            if path == ro:
                swap()
            return got

        def by_name(path, *args, **kw):
            if path in ("ro", ro):
                swap()
            return chmod(path, *args, **kw)

        def opened(path, flags, *args, **kw):
            if path == "ro" and flags & os.O_NOFOLLOW:
                swap()
            return open_(path, flags, *args, **kw)

        with mock.patch.object(os.path, "islink", linked), \
                mock.patch.object(os, "chmod", by_name), mock.patch.object(os, "open", opened):
            got = checkout.remove(self.root, GID, self.lines.append)
        self.assertEqual(swapped, [ro])
        self.assertTrue(got, self.lines)

    def test_a_folder_moved_out_while_it_is_emptied(self):
        """The way back up is judged: no name is removed in the folder it was moved to."""
        text(os.path.join(self.root, GID, "a", "b", "f"), "")
        away = os.path.join(self.out_dir, "away")
        os.makedirs(os.path.join(away, "b-not-ours"))
        real, moved = os.unlink, []

        def unlink(path, *args, **kw):
            real(path, *args, **kw)
            if path == "f" and not moved:
                moved.append(path)
                os.rename(os.path.join(self.root, GID, "a", "b"), os.path.join(away, "b"))

        self.assertEqual(os.listdir(away), ["b-not-ours"])
        with mock.patch.object(os, "unlink", unlink):
            checkout.remove(self.root, GID, self.lines.append)
        self.assertEqual(sorted(os.listdir(away)), ["b", "b-not-ours"])
        self.hold()

    def mounted(self, *folders):
        """`os.fstat` at its seam: each of `folders` is on a device of its own, as where a
        volume is mounted on it."""
        real, held = os.fstat, {os.lstat(f).st_ino for f in folders}

        def fstat(fd):
            st = real(fd)
            if st.st_ino not in held:
                return st
            row = list(st)[:10]
            row[stat.ST_DEV] += 1
            return os.stat_result(row)

        return mock.patch.object(os, "fstat", fstat)

    def test_a_volume_mounted_in_the_checkout_stands(self):
        """Review 2's F3: below the top, at the top, and one that its owner may not read."""
        cases = [(("tree", "mnt"), 0o755), ((), 0o755)]
        if sys.platform == "darwin":
            cases += [(("tree", "mnt"), 0o300), ((), 0o300)]
        for n, (below, mode) in enumerate(cases, 1):
            with self.subTest(below=below, mode=oct(mode)):
                gid = "20261218-101112-%d" % n
                folder = os.path.join(self.root, gid, *below)
                kept = text(os.path.join(folder, "data", "keep"), "k")
                os.chmod(folder, mode)
                self.addCleanup(subprocess.run, ("/bin/chmod", "0700", folder),
                                stderr=subprocess.DEVNULL)
                with self.mounted(folder, os.path.dirname(kept)):
                    self.stays(gid, kept)
                self.assertIn("another volume", self.lines[0])
                self.assertEqual(stat.S_IMODE(os.lstat(folder).st_mode), mode)

    def test_a_copy_below_a_mounted_tree_stands(self):
        tree = os.path.join(self.root, GID, "tree")
        kept = text(os.path.join(tree, ".venv", "keep"), "k")
        with self.mounted(tree, os.path.dirname(kept)):
            with self.assertRaises(checkout.CheckoutError):
                checkout._rmtree(self.root, [GID, "tree", ".venv"])
        self.assertEqual(data(kept), b"k")

    def test_a_folder_another_remover_took_is_gone(self):
        """Review 2's N1: nothing is there, whoever removed it, and no line says otherwise."""
        path = os.path.join(self.root, GID)
        real, hit = os.rmdir, []

        def rmdir(name, *args, **kw):
            if name == "d" and not hit:
                hit.append(name)
                subprocess.run(("/bin/rm", "-rf", path), check=True)
            return real(name, *args, **kw)

        text(os.path.join(path, "d", "f"), "")
        with mock.patch.object(os, "rmdir", rmdir):
            self.assertIs(checkout.remove(self.root, GID, self.lines.append), True)
        self.assertEqual((hit, self.lines), (["d"], []))
        os.mkdir(path)
        with mock.patch.object(checkout, "_bad_root", lambda root: os.rmdir(path) or ""):
            self.assertIs(checkout.remove(self.root, GID, self.lines.append), True)
        self.assertEqual(self.lines, [])

    def test_a_parent_swapped_for_a_link_after_the_test(self):
        """Review 1's F2, at each level from the cache folder down."""
        up = self.root
        for n in range(4):
            os.makedirs(os.path.join(self.root, GID), exist_ok=True)
            there = os.path.join(self.out_dir, "level%d" % n)
            text(os.path.join(there, os.path.relpath(self.root, up), GID, "keep"), "k")
            self.hold()

            def swap():
                os.rename(up, up + "-was%d" % n)
                os.symlink(there, up)

            with self.subTest(level=up), self.after_the_test(swap):
                self.stays(GID, os.path.join(there, os.path.relpath(self.root, up), GID, "keep"))
            os.unlink(up)
            up = os.path.dirname(up)
        os.mkdir(self.cache)

    def test_the_owner_is_read_again_from_what_is_opened(self):
        kept = text(os.path.join(self.root, GID, "f"), "")
        other = mock.patch.object(os, "getuid", lambda: os.geteuid() + 1)
        self.addCleanup(other.stop)
        with self.after_the_test(other.start):
            self.stays(GID, kept)

    def test_the_owner_of_the_folder_itself_is_read_from_its_descriptor(self):
        kept = text(os.path.join(self.root, GID, "f"), "")
        other = mock.patch.object(os, "getuid", lambda: os.geteuid() + 1)
        real, hit = os.open, []

        def opened(path, flags, *args, **kw):
            if path == GID and not hit:
                hit.append(path)
                other.start()
                self.addCleanup(other.stop)
            return real(path, flags, *args, **kw)

        with mock.patch.object(os, "open", opened):
            self.stays(GID, kept)
        self.assertEqual(hit, [GID])

    def test_a_deep_folder_takes_few_descriptors_no_recursion_and_no_path(self):
        """Review 1's F3."""
        self.deep(os.path.join(self.root, GID))
        self.assertTrue(checkout.remove(self.root, GID, self.lines.append), self.lines)
        self.assertEqual(os.listdir(self.root), [])

    def test_a_failure_of_any_kind_is_one_line(self):
        kept = text(os.path.join(self.root, GID, "f"), "")
        for err in (RecursionError("deep"), MemoryError(), ValueError("v"), RuntimeError("r"),
                    checkout.CheckoutError(1, "c"), OSError(5, "io")):
            with mock.patch.object(checkout, "_rmtree", mock.Mock(side_effect=err)):
                self.stays(GID, kept)
            self.assertIn(str(err) or type(err).__name__, self.lines[0])

    def test_a_log_that_fails_changes_no_result(self):
        os.symlink(self.out_dir, os.path.join(self.root, GID))
        note = mock.Mock(side_effect=OSError(28, "No space left on device"))
        self.assertIs(checkout.remove(self.root, GID, note), False)
        self.assertEqual(note.call_count, 1)

    def test_a_failed_removal_is_one_line_and_no_error(self):
        """F12."""
        made = self.make()

        def fails(path, *args, **kw):
            raise OSError(66, "Directory not empty")

        self.lines.clear()
        with mock.patch.object(os, "rmdir", fails):
            self.assertIs(made.remove(), False)
        self.assertEqual(len(self.lines), 1)
        self.assertIn("Directory not empty", self.lines[0])
        self.assertTrue(made.remove())

    def test_a_cut_during_the_removal_goes_on(self):
        made = self.make()

        for err in (land.Red("cut", land.CUT), KeyboardInterrupt(), SystemExit(1)):
            with mock.patch.object(os, "rmdir", mock.Mock(side_effect=err)):
                with self.assertRaises(type(err)):
                    made.remove()


class SweepTest(OutsideBase):
    """A8."""

    def folder(self, name, root=None):
        text(os.path.join(root or self.root, name, "f"), "")

    def test_what_is_neither_queued_nor_running_goes(self):
        queued, running, done = ("20261218-101112-%d" % n for n in (1, 2, 3))
        for name in (queued, running, done, "other"):
            self.folder(name)
        self.assertEqual(checkout.sweep(self.root, lambda: {queued, running}), [done])
        self.assertEqual(sorted(os.listdir(self.root)), [queued, running, "other"])

    def test_a_process_folder_goes_with_its_process(self):
        child = subprocess.Popen((sys.executable, "-c", ""))
        child.wait()
        dead, huge = "pid-%d" % child.pid, "pid-" + "9" * 30
        for name in (dead, huge, "pid-%d" % os.getpid()):
            self.folder(name)
        self.assertEqual(sorted(checkout.sweep(self.root, set)), sorted([dead, huge]))
        self.assertEqual(os.listdir(self.root), ["pid-%d" % os.getpid()])

    def test_another_state_roots_folder_stays(self):
        other = checkout.root_for(self.home, self.env)
        self.folder(GID)
        self.folder(GID, other)
        self.assertEqual(checkout.sweep(self.root, set), [GID])
        self.assertTrue(os.path.isdir(os.path.join(other, GID)))

    def test_the_ids_are_read_after_the_folders(self):
        """A job queued and started between the two reads keeps its folder."""
        self.folder("20261218-101112-1")

        def live():
            self.folder(GID)
            return {"20261218-101112-1"}

        self.assertEqual(checkout.sweep(self.root, live), [])
        self.assertTrue(os.path.isdir(os.path.join(self.root, GID)))

    def test_a_failure_is_one_line_and_the_next_folder_goes(self):
        first, later = "20261218-101112-1", "20261218-101112-2"
        real = checkout._rmtree
        for err in (OSError(66, "Directory not empty"), RecursionError("deep")):
            self.lines.clear()
            self.folder(first)
            self.folder(later)
            calls = []

            def fails(*args):
                calls.append(args)
                if len(calls) == 1:
                    raise err
                return real(*args)

            with mock.patch.object(checkout, "_rmtree", fails):
                self.assertEqual(checkout.sweep(self.root, set, self.lines.append), [later])
            self.assertEqual(os.listdir(self.root), [first])
            self.assertEqual(len(self.lines), 1, self.lines)

    def test_a_deep_folder_goes_and_the_next(self):
        """Review 1's F3, for the sweep."""
        later = "20261218-101113-8"
        self.folder(later)
        self.deep(os.path.join(self.root, GID))
        self.assertEqual(checkout.sweep(self.root, set, self.lines.append), [GID, later])
        self.assertEqual((os.listdir(self.root), self.lines), ([], []))

    def test_a_folder_that_gives_no_descriptor_stays_and_the_next_goes(self):
        later, folder = "20261218-101113-8", os.path.join(self.root, GID, "none")
        text(os.path.join(folder, "f"), "")
        self.folder(later)
        os.chmod(folder, 0)
        self.addCleanup(os.chmod, folder, 0o700)
        self.assertEqual(checkout.sweep(self.root, set, self.lines.append), [later])
        self.assertEqual(os.listdir(self.root), [GID])
        self.assertEqual(len(self.lines), 1, self.lines)
        self.assertIn("Permission denied", self.lines[0])

    def test_a_sweep_that_cannot_read_is_one_line(self):
        self.folder(GID)
        unread = mock.Mock(side_effect=OSError(5, "Input/output error"))
        for patch, live in ((mock.patch.object(os, "listdir", unread), set),
                            (contextlib.nullcontext(), unread)):
            self.lines.clear()
            with patch:
                self.assertEqual(checkout.sweep(self.root, live, self.lines.append), [])
            self.assertEqual(len(self.lines), 1, self.lines)
        self.assertEqual(os.listdir(self.root), [GID])

    def test_a_sweep_that_fails_in_any_way_is_one_line_and_a_cut_goes_on(self):
        """The ids' reader is the caller's: it may raise what is no OSError."""
        self.folder(GID)
        for err in (ValueError("v"), RecursionError("deep"), MemoryError()):
            self.lines.clear()
            live = mock.Mock(side_effect=err)
            self.assertEqual(checkout.sweep(self.root, live, self.lines.append), [])
            self.assertEqual(len(self.lines), 1, self.lines)
            self.assertIn(str(err) or type(err).__name__, self.lines[0])
        self.lines.clear()
        for err in (land.Red("cut", land.CUT), KeyboardInterrupt()):
            with self.assertRaises(type(err)):
                checkout.sweep(self.root, mock.Mock(side_effect=err), self.lines.append)
        self.assertEqual((os.listdir(self.root), self.lines), ([GID], []))

    def test_another_users_process_keeps_its_folder(self):
        self.folder("pid-12")
        with mock.patch.object(os, "kill", mock.Mock(side_effect=PermissionError(1, "no"))):
            self.assertEqual(checkout.sweep(self.root, set), [])
        self.assertEqual(os.listdir(self.root), ["pid-12"])

    def test_no_root_and_a_linked_one(self):
        self.assertEqual(checkout.sweep(self.root, set), [])
        other = os.path.join(self.tmp, "other")
        self.folder(GID, other)
        os.makedirs(os.path.dirname(self.root))
        os.symlink(other, self.root)
        self.assertEqual(checkout.sweep(self.root, set, self.lines.append), [])
        self.assertTrue(os.path.isdir(os.path.join(other, GID)))


class KillTest(OutsideBase):
    """A9: SIGKILL after each step of the making, in a child interpreter. Until the sweep the source
    holds P4-8's ref, written from the step `objects` on, and no other change; after it, none."""

    DRIVE = ("import os, signal, sys\n"
             "from agentik_runner import checkout\n"
             "stop, source, sha, main, state, gid = sys.argv[1:]\n"
             "def at(step):\n"
             "    if step == stop:\n"
             "        os.kill(os.getpid(), signal.SIGKILL)\n"
             "checkout.at = at\n"
             "checkout.make(source, sha, main, state, gid or None, links=lambda t: ['.venv'])\n")

    def test_a_kill_after_each_step(self):
        text(os.path.join(self.repo, ".venv", "pyvenv.cfg"), "")
        before = files(self.repo)
        self.assertEqual(checkout.STEPS, ("folder", "repository", "objects", "main", "worktree",
                                          "confirmed", "virtualenvs"))
        for gid in (GID, ""):
            for step in checkout.STEPS:
                p = subprocess.run((sys.executable, "-c", self.DRIVE, step, self.repo, self.sha,
                                    self.main, self.state, gid), cwd=PACKAGE, env=self.env,
                                   stderr=subprocess.PIPE)
                self.assertEqual(p.returncode, -signal.SIGKILL, (step, p.stderr))
                self.assertEqual(len(os.listdir(self.root)), 1, step)
                held = {os.path.join(".git", "refs", "agentik", "gate", name,
                                     os.path.basename(self.root)):
                        self.sha.encode() + b"\n" for name in os.listdir(self.root)}
                if step in ("folder", "repository"):
                    held = {}
                self.assertEqual(files(self.repo), dict(before, **held), step)
                self.assertEqual(len(checkout.sweep(self.root, set)), 1, step)
                self.assertEqual(os.listdir(self.root), [], step)
                self.assertEqual(files(self.repo), before, step)


class PlaceTest(unittest.TestCase):
    def test_plain_checks_answer_in_place(self):
        self.assertIsNone(land.PlainChecks().place("repo", "sha", "main", "root", GID, "log"))
        self.assertIsNone(land.PlainChecks().place("repo", "sha", "main"))


class ChangedTest(Base):
    """P3-13 and P3-14: `changed` reads whether the repository is shallow, against how `make`
    left it, and a read that fails is a line."""

    def shallow(self, made, sha):
        text(os.path.join(made.repo, "shallow"), sha + "\n")

    def test_as_made_nothing(self):
        self.assertEqual(self.make().changed(), [])

    def test_made_shallow(self):
        made = self.make()
        self.shallow(made, self.sha)
        said = made.changed()
        self.assertEqual(len(said), 1, said)
        self.assertIn("shallow", said[0])

    def test_shallow_as_made_is_no_change(self):
        """A2: what was so before the step, and still is, is no difference."""
        def at(step):
            if step == "confirmed":
                self.shallow(made_by["it"], self.sha)

        made_by = {}
        real = checkout.Checkout.__init__

        def init(this, *args, **kw):
            real(this, *args, **kw)
            made_by["it"] = this

        with mock.patch.object(checkout, "at", at), \
                mock.patch.object(checkout.Checkout, "__init__", init):
            made = self.make()
        self.assertEqual(made.changed(), [])
        with self.subTest("and another list is a change"):
            self.shallow(made, self.main)
            said = made.changed()
            self.assertEqual(len(said), 1, said)
            self.assertIn("shallow", said[0])
        with self.subTest("and whole again is one too"):
            os.unlink(os.path.join(made.repo, "shallow"))
            self.assertEqual(len(made.changed()), 1)

    def test_a_shallow_file_that_cannot_be_read(self):
        made = self.make()
        os.mkdir(os.path.join(made.repo, "shallow"))
        said = made.changed()
        self.assertTrue(said and said[-1].startswith("cannot be read: "), said)

    def test_a_read_that_fails_is_a_line(self):
        """Mutant K2c: HEAD and main read as made, and the index cannot be read."""
        made = self.make()
        index = self.git(made.tree, "rev-parse", "--path-format=absolute", "--git-path", "index")
        text(index, "broken\n")
        said = made.changed()
        self.assertEqual(len(said), 1, said)
        self.assertTrue(said[0].startswith("cannot be read: git diff exit 128"), said)


    def test_gits_own_answer_is_read(self):
        """P3-15, mutant M4: the shallow file stays as made while the checkout's `commondir` names
        another repository that is shallow; git's answer alone says it."""
        made = self.make()
        other = os.path.join(self.tmp, "other.git")
        shutil.copytree(made.repo, other, symlinks=True)
        self.shallow(type("M", (), {"repo": other}), self.main)
        text(os.path.join(made.repo, "worktrees", "tree", "commondir"), other + "\n")
        said = made.changed()
        self.assertTrue(any(ln.startswith("shallow is true (no shallow file)") for ln in said),
                        said)


class VenvTextTest(Base):
    """P4-6: a virtualenv's text files that lead into a checkout of the source."""

    def setUp(self):
        super().setUp()
        self.venv = os.path.join(self.repo, ".venv")
        text(os.path.join(self.venv, "pyvenv.cfg"), "home = /usr/bin\n")
        self.site = os.path.join(self.venv, "lib", "python3", "site-packages")
        os.makedirs(self.site)
        self.linked = os.path.join(self.tmp, "linked")
        self.git(self.repo, "worktree", "add", "-q", self.linked, "work")
        self.elsewhere = os.path.join(self.tmp, "elsewhere", "src")
        os.makedirs(self.elsewhere)

    def bin(self, name, first):
        path = text(os.path.join(self.venv, "bin", name), first + "\necho hi\n")
        os.chmod(path, 0o755)
        return path

    def copied(self):
        return self.make(links=lambda tree: [".venv"])

    def test_a_bin_script_that_names_the_source_goes_and_others_stay(self):
        base = os.path.realpath(getattr(sys, "_base_executable", None) or sys.executable)
        text(os.path.join(self.venv, "pyvenv.cfg"), "home = %s\ninclude-system-site-packages = false\n"
             % os.path.dirname(base))
        os.makedirs(os.path.join(self.venv, "bin"), exist_ok=True)
        os.symlink(base, os.path.join(self.venv, "bin", "python"))
        self.bin("pytest", "#!" + os.path.join(self.venv, "bin", "python"))
        self.bin("pygmentize", "#!%s/bin/python3 -E" % self.venv)
        self.bin("in-linked", "#!" + os.path.join(self.linked, ".venv", "bin", "python"))
        self.bin("tool", "#!/bin/sh")
        self.bin("other", "#!%s/python" % self.elsewhere)
        made = self.copied()
        names = sorted(os.listdir(os.path.join(made.tree, ".venv", "bin")))
        self.assertEqual(names, ["other", "python", "tool"])
        ver = "%d.%d" % sys.version_info[:2]
        lib = os.path.join(made.tree, ".venv", "lib", "python" + ver, "site-packages", "pytest")
        text(os.path.join(lib, "__init__.py"), "")
        text(os.path.join(lib, "__main__.py"), "import sys; print(sys.prefix)\n")
        p = subprocess.run([os.path.join(made.tree, ".venv", "bin", "python"), "-m", "pytest"],
                           cwd=made.tree, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True, env=self.env)
        self.assertEqual((p.returncode, os.path.realpath(p.stdout.strip())),
                         (0, os.path.realpath(os.path.join(made.tree, ".venv"))), p.stderr)

    FOUR = {
        "x.pth": lambda at: "# a comment\nimport os\n%s\n" % at,
        "x.egg-link": lambda at: "%s\n.\n" % at,
        "x-1.0.dist-info/direct_url.json":
            lambda at: '{"url": "file://%s", "dir_info": {"editable": true}}' % at,
        "__editable___x_1_0_finder.py": lambda at: "MAPPING = {'x': %r}\n" % (at + "/x"),
    }

    def test_one_that_leads_into_a_checkout_of_the_source_is_red(self):
        for name, body in self.FOUR.items():
            for where in (os.path.join(self.repo, "src"), os.path.join(self.linked, "src")):
                with self.subTest(name=name, where=where):
                    path = text(os.path.join(self.site, name), body(where))
                    try:
                        self.refused(1, name, links=lambda tree: [".venv"])
                    finally:
                        os.unlink(path)
                        checkout.remove(self.root, GID)

    IMPORTS = ("import sys; sys.path.insert(0, %r)\n", "import\tsys; sys.path.append(%r)\n",
               "import sys; a = '/x'; sys.path[:0] = [%r]\n")

    def test_an_import_line_whose_quoted_path_leads_into_the_source_is_red(self):
        """Block 4 of review 9: `site` runs the line, so its path is one the copy would read."""
        for line in self.IMPORTS:
            for where in (os.path.join(self.repo, "src"), os.path.join(self.linked, "src")):
                with self.subTest(line=line, where=where):
                    text(os.path.join(self.site, "x.pth"), "# a comment\n" + line % where)
                    try:
                        self.refused(1, "x.pth", links=lambda tree: [".venv"])
                    finally:
                        checkout.remove(self.root, GID)

    def test_an_import_line_that_leads_elsewhere_or_has_no_path_is_taken(self):
        lines = [line % self.elsewhere for line in self.IMPORTS]
        text(os.path.join(self.site, "x.pth"), "".join(lines) + "import os\nimport sys; a = 'src'\n"
             "# import sys; sys.path.insert(0, %r)\n" % self.repo)
        self.assertIn(".venv", self.copied().venvs)

    def test_the_same_four_that_lead_elsewhere_are_taken(self):
        for name, body in self.FOUR.items():
            text(os.path.join(self.site, name), body(self.elsewhere))
        text(os.path.join(self.site, "y-1.0.dist-info", "direct_url.json"),
             '{"url": "file://%s/src", "dir_info": {"editable": false}}' % self.repo)
        made = self.copied()
        self.assertIn(".venv", made.venvs)
        for name in self.FOUR:
            self.assertTrue(os.path.exists(os.path.join(made.tree, ".venv", "lib", "python3",
                                                        "site-packages", name)))


class SourceGitTest(Base):
    """P4-7: the source's hooks, its `config` and its `info/grafts` reach no recipe's git."""

    def setUp(self):
        super().setUp()
        self.mark = os.path.join(self.tmp, "fired")
        common = os.path.join(self.repo, ".git")
        hook = "#!/bin/sh\necho %%s >> %s\n" % self.mark
        for folder in (os.path.join(common, "hooks"), os.path.join(self.tmp, "hookpath")):
            for name in ("pre-commit", "post-commit", "post-checkout", "reference-transaction"):
                os.chmod(text(os.path.join(folder, name), hook % name), 0o755)
        self.git(self.repo, "config", "alias.mark", "!echo alias >> " + self.mark)
        self.git(self.repo, "config", "core.hooksPath", os.path.join(self.tmp, "hookpath"))
        text(os.path.join(common, "info", "grafts"), self.sha + "\n")
        self.assertEqual(self.git(self.repo, "rev-list", "--count", self.sha,
                                  env=dict(self.git_env, GIT_GRAFT_FILE=os.path.join(
                                      common, "info", "grafts"))), "1")

    def recipe(self, *args):
        made = self.made if hasattr(self, "made") else None
        if made is None:
            made = self.made = self.make()
        env = dict(made.environment(self.git_env, None), GIT_AUTHOR_NAME="a",
                   GIT_AUTHOR_EMAIL="r", GIT_COMMITTER_NAME="a", GIT_COMMITTER_EMAIL="r")
        return subprocess.run(("git",) + args, cwd=made.tree, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True)

    def fired(self):
        return open(self.mark).read().split() if os.path.exists(self.mark) else []

    def test_no_hook_of_the_source(self):
        self.assertEqual(self.recipe("commit", "-q", "--allow-empty", "-m", "x").returncode, 0)
        self.assertEqual(self.recipe("checkout", "-q", "--detach", self.sha).returncode, 0)
        self.assertEqual(self.fired(), [])

    def test_no_alias_and_no_hook_path_of_the_source(self):
        self.assertNotEqual(self.recipe("mark").returncode, 0)
        self.assertEqual(self.recipe("config", "--get", "core.hooksPath").stdout, "")
        self.assertEqual(self.recipe("commit", "-q", "--allow-empty", "-m", "x").returncode, 0)
        self.assertEqual(self.fired(), [])

    def test_no_grafts_of_the_source(self):
        p = self.recipe("rev-list", "--count", self.sha)
        self.assertEqual(p.stdout.strip(), "2", p.stderr)


class HeldTest(OutsideBase):
    """P4-8: the checked sha is held by a ref of the job's own in the source, written before the
    checkout and removed with it, and by the sweep once the job is over. Its name ends in the key
    of the state root whose job wrote it."""

    def setUp(self):
        super().setUp()
        self.key = os.path.basename(self.root)
        self.REF = "refs/agentik/gate/%s/%s" % (GID, self.key)

    def refs(self):
        return self.git(self.repo, "for-each-ref", "--format=%(refname) %(objectname)",
                        "refs/agentik/")

    def test_written_and_removed(self):
        made = self.make()
        self.assertEqual(self.refs(), "%s %s" % (self.REF, self.sha))
        made.remove()
        self.assertEqual(self.refs(), "")
        self.assertEqual([names for _, _, names in os.walk(self.cache) if names], [])
        self.hold()

    def test_a_sweep_with_no_ref_to_take_runs_no_git(self):
        """J5: with the key off no checkout is made, and the sweep reads no source."""
        text(os.path.join(self.root, GID, "f"), "")
        with mock.patch.object(checkout, "_git", mock.Mock(side_effect=AssertionError("git"))):
            self.assertEqual(checkout.sweep(self.root, set, self.lines.append), [GID])
            shutil.rmtree(self.cache)
            live = mock.Mock(side_effect=AssertionError("the queue was read"))
            self.assertEqual(checkout.sweep(self.root, live, self.lines.append), [])
        self.assertEqual(self.lines, [])

    # -- block 2 of review 10: no checkout was ever made here, whatever the cache folder is

    def cache_as(self, what):
        """`<cache>/agentik` as `what`, for one case."""
        agentik, real = os.path.join(self.cache, "agentik"), os.path.join(self.tmp, "real")
        os.mkdir(real)
        if what == "a link":
            os.symlink(real, agentik)
        elif what == "a file":
            text(agentik, "")
        elif what == "unreadable":
            os.mkdir(agentik, 0o000)
        return agentik, real

    def test_a_sweep_where_none_was_made_is_silent_whatever_the_cache_is(self):
        """The key off: the runner sweeps at each start. No line, no git, no read of the queue."""
        no = mock.Mock(side_effect=AssertionError("read"))
        for what in ("absent", "a link", "a file", "unreadable"):
            with self.subTest(what):
                self.lines.clear()
                agentik, real = self.cache_as(what)
                try:
                    with mock.patch.object(checkout, "_git", no), \
                            mock.patch.object(os, "listdir", no):
                        got = checkout.sweep(self.root, no, self.lines.append)
                    self.assertEqual((got, self.lines), ([], []))
                finally:
                    if what == "unreadable":
                        os.rmdir(agentik)
                    elif what != "absent":
                        os.unlink(agentik)
                    self.assertEqual(os.listdir(real), [])
                    os.rmdir(real)

    def test_a_linked_cache_with_a_checkout_or_a_record_behind_it_is_one_line(self):
        """One was made, and the cache folder then became a link: nothing behind it is taken."""
        self.make()
        agentik, real = self.cache_as("absent")
        os.rmdir(real)
        os.rename(agentik, real)
        os.symlink(real, agentik)
        for _ in "the folder and the record", "the record alone":
            self.lines.clear()
            self.assertEqual(checkout.sweep(self.root, set, self.lines.append), [])
            self.assertEqual(len(self.lines), 1, self.lines)
            self.assertIn("not swept", self.lines[0])
            self.assertEqual(self.refs(), "%s %s" % (self.REF, self.sha))
            shutil.rmtree(self.root, True)

    def test_records_that_are_no_folder_are_one_line(self):
        """`<state>.refs` as a file or a link to nothing, its checkout there or gone: it is there,
        so it is said, and nothing is taken."""
        refs = self.root + ".refs"
        for what in ("a file", "a link to nothing"):
            for folder in (True, False):
                with self.subTest(what, folder=folder):
                    self.lines.clear()
                    if folder:
                        text(os.path.join(self.root, GID, "f"), "")
                    else:
                        os.makedirs(os.path.dirname(self.root), exist_ok=True)
                    if what == "a file":
                        text(refs, "")
                    else:
                        os.symlink(os.path.join(self.tmp, "nothing"), refs)
                    self.assertEqual(checkout.sweep(self.root, set, self.lines.append), [])
                    self.assertEqual(len(self.lines), 1, self.lines)
                    self.assertIn("not swept", self.lines[0])
                    self.assertTrue(os.path.lexists(refs))
                    self.assertEqual(os.path.exists(os.path.join(self.root, GID)), folder)
                    shutil.rmtree(self.cache)

    def test_a_cache_that_cannot_be_entered_is_one_line_where_checkouts_are_made(self):
        """Block 1 of review 11: a refusal is no absence. The caller alone knows whether
        checkouts are made, and is asked only where a folder refused the look."""
        self.make()
        checkouts = os.path.dirname(self.root)
        for folder in (self.cache, os.path.dirname(checkouts), checkouts):
            for mode in (0o000, 0o600):
                for made in (True, False, None):
                    with self.subTest(folder[len(self.tmp):], mode=oct(mode), made=made):
                        self.lines.clear()
                        more = () if made is None else (lambda: made,)
                        os.chmod(folder, mode)
                        try:
                            got = checkout.sweep(self.root, set, self.lines.append, *more)
                        finally:
                            os.chmod(folder, 0o700)
                        self.assertEqual((got, len(self.lines)), ([], int(made is True)))
                        for line in self.lines:
                            self.assertIn("not swept", line)
                            self.assertIn("Permission denied", line)
        self.assertEqual(self.refs(), "%s %s" % (self.REF, self.sha))
        self.lines.clear()
        never = mock.Mock(side_effect=AssertionError("asked"))
        self.assertEqual(checkout.sweep(self.root, set, self.lines.append, never), [GID])
        self.assertEqual((self.refs(), self.lines), ("", []))
        shutil.rmtree(self.cache)
        self.assertEqual(checkout.sweep(self.root, set, self.lines.append, never), [])

    def swept(self, changed):
        """The sweep where checkouts are made, `changed` run once, after the first look at the
        root: (the names it took, its lines)."""
        real, todo = os.lstat, [changed]

        def lstat(path, *args, **kw):
            try:
                return real(path, *args, **kw)
            finally:
                if path == self.root and todo:
                    todo.pop()()
        self.lines.clear()
        with mock.patch.object(os, "lstat", lstat):
            got = checkout.sweep(self.root, set, self.lines.append, lambda: True)
        self.assertEqual(todo, [])
        return got, self.lines

    def test_a_folder_shut_after_the_first_look_is_one_line_where_a_record_is(self):
        """Block 3 of review 12: the root is gone, and the look at its records is refused."""
        self.make()
        shutil.rmtree(self.root)
        checkouts = os.path.dirname(self.root)
        try:
            got, lines = self.swept(lambda: os.chmod(checkouts, 0))
        finally:
            os.chmod(checkouts, 0o700)
        self.assertEqual((got, len(lines)), ([], 1), lines)
        self.assertIn("not swept", lines[0])
        self.assertIn("Permission denied", lines[0])
        self.assertEqual(self.refs(), "%s %s" % (self.REF, self.sha))
        self.assertEqual(self.swept(lambda: None), ([], []))
        self.assertEqual(self.refs(), "")

    def test_a_folder_opened_after_the_first_look_is_silent_where_nothing_is(self):
        """Block 3 of review 12: a look that was refused says nothing of what is there."""
        checkouts = os.path.dirname(self.root)
        os.makedirs(checkouts)
        os.chmod(checkouts, 0)
        try:
            self.assertEqual(self.swept(lambda: os.chmod(checkouts, 0o700)), ([], []))
        finally:
            os.chmod(checkouts, 0o700)

    def test_gc_in_the_source_after_the_branch_went(self):
        made = self.make()
        self.git(self.repo, "branch", "-D", "work")
        self.git(self.repo, "reflog", "expire", "--expire=now", "--all")
        self.git(self.repo, "gc", "-q", "--prune=now")
        env = made.environment(self.git_env, None)
        p = subprocess.run(["git", "cat-file", "-e", self.sha + "^{tree}"], cwd=made.tree,
                           env=env, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(made.changed(), [])
        made.remove()
        self.assertEqual(self.refs(), "")

    def test_gone_after_a_failure_while_made(self):
        def at(step):
            if step == "worktree":
                raise checkout.CheckoutError(1, "made up")
        with mock.patch.object(checkout, "at", at):
            self.refused(1, "made up")
        self.assertEqual(self.refs(), "")

    def test_gone_after_a_kill_once_swept(self):
        self.make()                         # never removed: its process was killed
        self.assertEqual(checkout.sweep(self.root, set), [GID])
        self.assertEqual(self.refs(), "")
        self.hold()

    def test_no_push_and_no_read_of_the_checkout_sees_it(self):
        made = self.make()
        bare = os.path.join(self.tmp, "remote.git")
        self.git(self.tmp, "init", "-q", "--bare", bare)
        self.git(self.repo, "push", "-q", "--all", bare)
        self.git(self.repo, "push", "-q", "--tags", bare)
        self.assertEqual(self.git(bare, "for-each-ref", "refs/agentik/"), "")
        env = made.environment(self.git_env, None)
        p = subprocess.run(["git", "for-each-ref", "--format=%(refname)"], cwd=made.tree,
                           env=env, stdout=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(p.stdout.split(), ["refs/heads/main"])

    # -- block 2 of review 9: the ref outlives its folder, and a later sweep takes it

    def locked(self, *where):
        """A lock that another git holds in the source."""
        return text(os.path.join(self.repo, ".git", *where), "")

    def swept_clean(self, gone=()):
        self.lines.clear()
        self.assertEqual(checkout.sweep(self.root, set, self.lines.append), list(gone))
        self.assertEqual((self.refs(), self.lines), ("", []))
        self.assertEqual(checkout.sweep(self.root, set, self.lines.append), [])
        self.assertEqual(self.lines, [])

    def test_a_ref_that_the_removal_could_not_take_goes_at_the_next_sweep(self):
        made = self.make()
        self.git(self.repo, "pack-refs", "--all")
        lock = self.locked("packed-refs.lock")
        self.assertTrue(made.remove())
        self.assertEqual(len(self.lines), 1, self.lines)
        self.assertIn(self.REF, self.lines[0])
        self.assertEqual(self.refs(), "%s %s" % (self.REF, self.sha))
        self.assertFalse(os.path.lexists(made.path))
        os.unlink(lock)
        self.swept_clean()

    def test_a_ref_that_the_sweep_could_not_take_goes_at_the_next_one(self):
        self.make()                         # never removed: its process was killed
        lock = self.locked("refs", "agentik", "gate", GID, self.key + ".lock")
        for gone in ([GID], []):            # the folder goes at the first, the ref at neither
            self.lines.clear()
            self.assertEqual(checkout.sweep(self.root, set, self.lines.append), gone)
            self.assertEqual(len(self.lines), 1, self.lines)
            self.assertIn(self.REF, self.lines[0])
            self.assertEqual(self.refs(), "%s %s" % (self.REF, self.sha))
        os.unlink(lock)
        self.swept_clean()

    def test_a_ref_whose_alternates_a_recipe_emptied_goes(self):
        made = self.make()
        os.truncate(os.path.join(made.repo, "objects", "info", "alternates"), 0)
        self.swept_clean([GID])

    def test_a_ref_in_a_source_whose_objects_are_a_link_goes(self):
        store = os.path.join(self.tmp, "store")
        os.rename(os.path.join(self.repo, ".git", "objects"), store)
        os.symlink(store, os.path.join(self.repo, ".git", "objects"))
        self.make()
        self.swept_clean([GID])

    def test_a_ref_goes_though_its_folder_and_the_root_went(self):
        for gone in (os.path.join(self.root, GID), self.root):
            self.make()
            shutil.rmtree(gone)
            self.assertNotEqual(self.refs(), "")
            self.swept_clean()

    def test_a_ref_of_a_process_that_is_gone_goes_and_a_live_ones_stays(self):
        with mock.patch.object(checkout, "_runs", lambda pid: False):
            made = self.make(gid=None)
            shutil.rmtree(made.path)
            self.swept_clean()
        made = self.make(gid=None)
        shutil.rmtree(made.path)
        self.assertEqual(checkout.sweep(self.root, set, self.lines.append), [])
        self.assertIn("pid-%d/%s " % (os.getpid(), self.key), self.refs())

    def test_a_source_that_went_is_one_line_once(self):
        self.make()
        os.rename(self.repo, self.repo + "-moved")
        self.assertEqual(checkout.sweep(self.root, set, self.lines.append), [GID])
        self.assertEqual(len(self.lines), 1, self.lines)
        self.assertEqual(checkout.sweep(self.root, set, self.lines.append), [])
        self.assertEqual(len(self.lines), 1, self.lines)

    def test_no_git_runs_in_a_folder_above_a_source_that_is_no_repository(self):
        """Note 4 of review 9: git looks for a repository above, and this one has the ref."""
        above = os.path.join(self.tmp, "above")
        inner = os.path.join(above, "inner")
        self.git(self.tmp, "clone", "-q", "--bare", self.repo, inner)
        self.make(source=inner)     # nothing is above it yet: a bare one below another is no source
        shutil.copytree(self.repo, above, symlinks=True, dirs_exist_ok=True)
        self.repo = above
        self.git(self.repo, "update-ref", self.REF, self.sha)
        shutil.rmtree(inner)
        os.mkdir(inner)
        self.assertEqual(checkout.sweep(self.root, set, self.lines.append), [GID])
        self.assertEqual(self.refs(), "%s %s" % (self.REF, self.sha))
        self.assertEqual(len(self.lines), 1, self.lines)

    def test_a_sweep_that_finds_no_git_is_one_line_and_the_next_takes_the_ref(self):
        self.make()
        with mock.patch.dict(os.environ, PATH=self.home):
            self.assertEqual(checkout.sweep(self.root, set, self.lines.append), [GID])
        self.assertEqual(len(self.lines), 1, self.lines)
        self.assertNotEqual(self.refs(), "")
        self.swept_clean()

    def test_a_name_used_again_after_its_ref_stayed_is_made(self):
        made = self.make()
        lock = self.locked("refs", "agentik", "gate", GID, self.key + ".lock")
        made.remove()
        os.unlink(lock)
        self.assertNotEqual(self.refs(), "")
        self.make(sha=self.main).remove()
        self.assertEqual(self.refs(), "")

    # -- J2: whose job is over

    def test_a_ref_of_a_job_that_runs_or_waits_stays(self):
        """Its folder is gone, and its id is in the queue, read after the records are listed."""
        shutil.rmtree(self.make().path)
        self.assertEqual(checkout.sweep(self.root, lambda: {GID}, self.lines.append), [])
        self.assertEqual((self.refs(), self.lines), ("%s %s" % (self.REF, self.sha), []))
        self.swept_clean()

    def test_a_job_that_starts_while_it_sweeps_keeps_its_ref(self):
        later = "20261218-101113-8"
        shutil.rmtree(self.make().path)

        def live():
            self.make(gid=later)
            return set()

        self.assertEqual(checkout.sweep(self.root, live, self.lines.append), [])
        self.assertEqual(self.refs(), "refs/agentik/gate/%s/%s %s" % (later, self.key, self.sha))
        self.assertTrue(os.path.isdir(os.path.join(self.root, later)))

    def test_a_sweep_takes_no_ref_of_another_state_root(self):
        """Two state roots share the source: each sweeps what it made, whatever the names."""
        other, theirs = os.path.join(self.tmp, "state2"), "20261218-101113-8"
        os.mkdir(other)
        shutil.rmtree(self.make().path)
        held = checkout.make(self.repo, self.sha, self.main, other, theirs,
                             note=self.lines.append)
        want = "refs/agentik/gate/%s/%s %s" % (
            theirs, os.path.basename(checkout.root_for(other, self.env)), self.sha)
        self.swept_with(want)
        shutil.rmtree(held.path)
        self.swept_with(want)
        checkout.sweep(checkout.root_for(other, self.env), set, self.lines.append)
        self.assertEqual((self.refs(), self.lines), ("", []))

    def swept_with(self, want):
        self.assertEqual(checkout.sweep(self.root, set, self.lines.append), [])
        self.assertEqual((self.refs(), self.lines), (want, []))

    # -- block 1 of review 10: a making that ends between its record and its ref

    ENDS = ("import os, signal, sys\n"
            "from agentik_runner import checkout, land\n"
            "how, source, sha, main, state, gid, other = sys.argv[1:]\n"
            "real = checkout._git\n"
            "def cut(*_):\n"
            "    raise land.Red('cut', land.CUT)\n"
            "if how == 'cut':\n"
            "    signal.signal(signal.SIGTERM, cut)\n"
            "def git(cwd, *args, env=None):\n"
            "    if cwd == source + '/.git' and 'update-ref' in args and '-d' not in args:\n"
            "        checkout._git = real\n"
            "        if other:\n"
            "            checkout.make(source, sha, main, other, gid)\n"
            "        os.kill(os.getpid(), signal.SIGKILL if how == 'kill' else signal.SIGTERM)\n"
            "    return real(cwd, *args, env=env)\n"
            "checkout._git = git\n"
            "try:\n"
            "    checkout.make(source, sha, main, state, gid)\n"
            "except land.Red:\n"
            "    sys.exit(land.CUT)\n")

    def ends(self, how, state, other=""):
        """A making under `state` that ends as its ref is to be written; under `other` a job of
        the same id and sha is made in that window."""
        p = subprocess.run((sys.executable, "-c", self.ENDS, how, self.repo, self.sha, self.main,
                            state, GID, other), cwd=PACKAGE, env=self.env, stderr=subprocess.PIPE)
        self.assertEqual(p.returncode, {"kill": -signal.SIGKILL, "term": -signal.SIGTERM,
                                        "cut": land.CUT}[how], p.stderr)

    def test_a_making_that_ends_before_its_ref_takes_no_other_state_roots(self):
        """One id and one sha in two state roots; the other's job runs, made after the end or in
        the window itself."""
        for how in ("kill", "term", "cut"):
            for when in ("after", "in the window"):
                with self.subTest(how=how, when=when):
                    self.lines.clear()
                    state = os.path.join(self.tmp, "state-%s-%s" % (how, when[:2]))
                    os.mkdir(state)
                    root = checkout.root_for(state, self.env)
                    self.ends(how, state, self.state if when != "after" else "")
                    if when == "after":
                        self.make()
                    want = self.refs()
                    self.assertRegex(want, r"\Arefs/agentik/gate/%s\S* %s\Z" % (GID, self.sha))
                    left = [GID] if how != "cut" else []
                    self.assertEqual(checkout.sweep(root, set, self.lines.append), left)
                    self.assertEqual((self.refs(), self.lines), (want, []))
                    self.assertEqual((os.listdir(root), os.listdir(root + ".refs")), ([], []))
                    self.assertTrue(os.path.isdir(os.path.join(self.root, GID, "tree")))
                self.assertTrue(checkout.remove(self.root, GID))
                self.assertEqual(self.refs(), "")

    # -- block 3: a making removes a ref only where it wrote it

    def test_a_making_that_could_not_write_the_ref_leaves_it(self):
        other = os.path.join(self.tmp, "state2")
        os.mkdir(other)
        first = self.make()
        with self.assertRaises(checkout.CheckoutError) as got:
            checkout.make(self.repo, self.sha, self.main, other, GID, note=self.lines.append)
        self.assertEqual(got.exception.code, 1, got.exception.note)
        self.assertIn(self.REF, got.exception.note)
        there = checkout.root_for(other, self.env)
        self.assertEqual(os.listdir(there), [])
        self.assertEqual(checkout.sweep(there, set, self.lines.append), [])
        self.assertEqual((self.refs(), self.lines), ("%s %s" % (self.REF, self.sha), []))
        self.assertTrue(os.path.isdir(first.tree))
        first.remove()
        self.assertEqual(self.refs(), "")

    def test_a_ref_that_another_wrote_a_moment_before_stays(self):
        """It is there only once this making has looked for it."""
        real = checkout._git

        def git(cwd, *args, **kw):
            if "update-ref" in args and self.REF in args and not self.refs():
                self.git(self.repo, "update-ref", self.REF, self.sha)
            return real(cwd, *args, **kw)

        with mock.patch.object(checkout, "_git", git):
            self.refused(1, self.REF)
        self.assertEqual(checkout.sweep(self.root, set, self.lines.append), [])
        self.assertEqual((self.refs(), self.lines), ("%s %s" % (self.REF, self.sha), []))

    def test_a_cut_as_the_ref_is_written_leaves_none(self):
        real = checkout._git

        def git(cwd, *args, **kw):
            got = real(cwd, *args, **kw)
            if "update-ref" in args and "-d" not in args and self.REF in args:
                raise land.Red("cut", land.CUT)
            return got

        with mock.patch.object(checkout, "_git", git), self.assertRaises(land.Red):
            self.make()
        self.assertEqual((self.refs(), os.listdir(self.root), self.lines), ("", [], []))


if __name__ == "__main__":
    unittest.main()
