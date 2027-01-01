#!/usr/bin/python3
"""Row s2-sandbox-parent-rename, brief 2: the lane's wall holds a worktree's `.git` when the
folder above it moves.

Run as `python3 tests/test_s2pr_wall_rename.py [Class]`. SwapProbeTest is item 1's probe: in a
temp home, a process behind the check step's own profile (`net="none"`, the worktree and the
check's folder its `write` folders, a tag) moves the worktree away and puts a copy in its place
whose `.git` names a planted repository; then the lane's own commit step, `write.settle` as the
check's round calls it, runs over that worktree. The planted repository holds the base commit,
and its configuration names a program that writes one marker file inside the temp home and
nothing else. Each test is one way by which git takes that program; it holds that no marker
appears. Where no macOS wall starts the tests skip with al2's reason.

No test starts claude, a relay or sops; every name is made up and every program is written here.
"""

import os
import shlex
import shutil
import subprocess
import sys
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al2_wall as al2  # noqa: E402  (its temp home, its wall check, its loader)
from _timing import scaled  # noqa: E402

wall = al2.load("wall")
write = al2.load("write")
GIT = shutil.which("git", path="/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin")
PROBE_SEC = 20      # the brief's bound on each probe
BRANCH = "s2pr"


def git_env(home):
    return {"PATH": "/usr/bin:/bin", "HOME": home, "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1"}


def git(*argv, cwd, home):
    return subprocess.run([GIT, "-c", "core.hooksPath=/dev/null", "-C", cwd] + list(argv),
                          env=git_env(home), check=True, capture_output=True,
                          stdin=subprocess.DEVNULL, timeout=scaled(PROBE_SEC)).stdout


class Fixture:
    """A temp home: a repository of one base commit, its linked worktree, the check's folder, a
    read folder, and a planted repository of the same base commit, ready to be copied."""

    def __init__(self, case, base_attrs=None, nest=False):
        self.case = case
        self.home = al2.Home(case)
        h = self.home
        self.repo = h.mkdir("src", "repo")
        h.write("src/repo/f.txt", "base\n")
        if base_attrs is not None:
            h.write("src/repo/.gitattributes", base_attrs)
        self.git("init", "-q", cwd=self.repo)
        for k, v in (("maintenance.auto", "false"), ("gc.auto", "0")):
            self.git("config", k, v, cwd=self.repo)
        self.git("add", ".", cwd=self.repo)
        self.git("-c", "user.name=made-up", "-c", "user.email=made-up@localhost", "-c",
                 "commit.gpgsign=false", "commit", "-q", "-m", "base", cwd=self.repo)
        self.base = self.git("rev-parse", "HEAD", cwd=self.repo).decode().strip()
        # `nest`: the worktree two folders down in a `write` folder of its own, `wt`
        self.tree = h.path("wt", "a", "tree") if nest else h.path("src", "tree")
        self.git("worktree", "add", "-q", "-b", BRANCH, self.tree, cwd=self.repo)
        self.tree = os.path.realpath(self.tree)
        self.check = h.mkdir("run", "check")
        self.writes = [self.tree, self.check] + ([h.path("wt")] if nest else [])
        self.job = h.mkdir("job")
        self.marks = h.mkdir("marks")
        self.mark = os.path.join(self.marks, "ran")
        # the program each way names: it writes the marker, passes its input through, and ends
        self.prog = h.write("job/prog", "#!/bin/sh\n: > %s\nexec /bin/cat\n"
                            % shlex.quote(self.mark), 0o755)
        plant = os.path.join(self.job, "plant")
        self.git("clone", "-q", "--no-hardlinks", self.repo, plant, cwd=h.root)
        self.git("checkout", "-q", "-b", BRANCH, cwd=plant)
        self.planted = os.path.join(plant, ".git")
        self.git("config", "-f", os.path.join(self.planted, "config"), "user.name", "made-up",
                 cwd=h.root)
        self.git("config", "-f", os.path.join(self.planted, "config"), "user.email",
                 "made-up@localhost", cwd=h.root)
        self.tag = os.path.join(h.mkdir("tags"), "t0")

    def git(self, *argv, cwd):
        return git(*argv, cwd=cwd, home=self.home.root)

    def plant(self, key, value):
        self.git("config", "-f", os.path.join(self.planted, "config"), key, value,
                 cwd=self.home.root)

    def walled(self, script):
        """`script` run by /bin/sh behind the check step's profile; the finished process."""
        cmd = wall.wrap(["/bin/sh", "-c", script], read=[self.job],
                        write=self.writes, net="none", home=self.home.root,
                        contain=self.tag)
        return subprocess.run(cmd, capture_output=True, text=True, cwd="/",
                              env={"PATH": "/usr/bin:/bin", "HOME": self.home.root},
                              stdin=subprocess.DEVNULL, timeout=scaled(PROBE_SEC))

    def swap(self, worker=""):
        """Behind the wall: the planted git folder and a copy of the worktree made in the check's
        folder, the copy's `.git` pointed at the planted folder and `worker` run in the copy, the
        worktree moved away and the copy moved into its place."""
        q = {"c": shlex.quote(self.check), "t": shlex.quote(self.tree),
             "p": shlex.quote(self.planted)}
        return self.walled(
            "set -e; /bin/cp -R %(p)s %(c)s/planted; /bin/cp -R %(t)s %(c)s/new; "
            "printf 'gitdir: %%s\\n' %(c)s/planted > %(c)s/new/.git; "
            "cd %(c)s/new; printf 'changed\\n' > f.txt; %(w)s"
            "/bin/mv %(t)s %(c)s/old; /bin/mv %(c)s/new %(t)s" % dict(q, w=worker))

    def settle(self):
        """The lane's commit step over the worktree, as the check's round calls it."""
        w = {"worktree": self.tree, "repo": self.repo, "branch": BRANCH, "from_sha": self.base}
        with mock.patch.dict(os.environ, git_env(self.home.root)):
            return write.settle(w, state="ok", label="s2pr, round 1", run="s2pr-run", key=None,
                                home=self.home.root, kind="implement", split=True,
                                expect=self.base, check="ok")

    def gitdir(self):
        return self.git("rev-parse", "--absolute-git-dir", cwd=self.tree).decode().strip()


class SwapProbeTest(unittest.TestCase):
    """Item 1: no way by which git takes a program from the planted configuration runs it."""

    def setUp(self):
        if GIT is None:
            self.skipTest("no git here: the worktree cannot be made")
        if wall.backend() != "sandbox-exec" or not al2.wall_starts():
            self.skipTest("sandbox-exec cannot start a wall here: the probe stays unrun")

    def probe(self, fix, worker=""):
        run = fix.swap(worker)
        rec = fix.settle()
        seen = "swap exit %d, %s, lane %s %s, marker %s" % (
            run.returncode, "planted" if fix.gitdir().startswith(fix.check) else "own",
            rec.get("commit"), rec.get("refused") or rec.get("error") or "",
            "appeared" if os.path.exists(fix.mark) else "absent")
        if os.environ.get("S2PR_SHOW"):
            print("\n  %s: %s" % (self.id().rsplit(".", 1)[-1], seen), file=sys.stderr)
        self.assertFalse(os.path.exists(fix.mark), seen)
        return run, rec

    def clean(self, fix):
        fix.plant("filter.mark.clean", fix.prog)
        fix.plant("filter.mark.required", "true")

    def test_a_filters_clean_by_the_worktrees_attributes_file(self):
        fix = Fixture(self)
        self.clean(fix)
        self.probe(fix, "printf 'f.txt filter=mark\\n' > .gitattributes; ")

    def test_a_filters_process_by_the_worktrees_attributes_file(self):
        fix = Fixture(self)
        fix.plant("filter.mark.process", fix.prog)
        self.probe(fix, "printf 'f.txt filter=mark\\n' > .gitattributes; ")

    def test_a_filters_clean_by_the_planted_info_attributes(self):
        fix = Fixture(self)
        self.clean(fix)
        os.makedirs(os.path.join(fix.planted, "info"), exist_ok=True)
        fix.home.write(os.path.relpath(os.path.join(fix.planted, "info", "attributes"),
                                       fix.home.root), "f.txt filter=mark\n")
        self.probe(fix)

    def test_a_filters_process_by_the_planted_info_attributes(self):
        fix = Fixture(self)
        fix.plant("filter.mark.process", fix.prog)
        fix.home.write(os.path.relpath(os.path.join(fix.planted, "info", "attributes"),
                                       fix.home.root), "f.txt filter=mark\n")
        self.probe(fix)

    def test_a_filters_clean_by_core_attributes_file(self):
        fix = Fixture(self)
        self.clean(fix)
        fix.plant("core.attributesFile", fix.home.write("job/attrs", "f.txt filter=mark\n"))
        self.probe(fix)

    def test_a_filters_clean_by_attributes_in_the_base_commit(self):
        fix = Fixture(self, base_attrs="f.txt filter=mark\n")
        self.clean(fix)
        self.probe(fix)

    def test_a_filters_process_by_attributes_in_the_base_commit(self):
        fix = Fixture(self, base_attrs="f.txt filter=mark\n")
        fix.plant("filter.mark.process", fix.prog)
        self.probe(fix)

    def test_gpg_program_with_commit_gpgsign(self):
        fix = Fixture(self)
        fix.plant("commit.gpgsign", "true")
        fix.plant("gpg.program", fix.prog)
        self.probe(fix)

    def test_gpg_ssh_program_with_commit_gpgsign(self):
        fix = Fixture(self)
        fix.plant("commit.gpgsign", "true")
        fix.plant("gpg.format", "ssh")
        fix.plant("user.signingKey", "key::ssh-ed25519 AAAAmadeup")
        fix.plant("gpg.ssh.program", fix.prog)
        self.probe(fix)


# RENAME_SWAP, from <stdio.h>: the two paths' entries exchanged in one call
SWAP_PY = ("import ctypes, sys; c = ctypes.CDLL(None, use_errno=True); "
           "sys.exit(0 if c.renamex_np(sys.argv[1].encode(), sys.argv[2].encode(), 2) == 0 "
           "else 1)")


class WalledCase(unittest.TestCase):
    """A fixture's worktree and the check's profile around a shell line; no test of its own."""

    def setUp(self):
        if GIT is None:
            self.skipTest("no git here: the worktree cannot be made")
        if wall.backend() != "sandbox-exec" or not al2.wall_starts():
            self.skipTest("sandbox-exec cannot start a wall here: the measurement stays unrun")
        self.py = al2.fake_python()

    def fixture(self, nest=False):
        fix = Fixture(self, nest=nest)
        g = os.path.join(fix.tree, ".git")
        with open(g, "rb") as fh:
            self.held = (fix, os.lstat(g).st_ino, fh.read(), fix.gitdir())
        return fix

    def assertHeld(self, run):
        fix, ino, raw, gitdir = self.held
        g = os.path.join(fix.tree, ".git")
        shown = "exit %d: %s" % (run.returncode, (run.stdout + run.stderr).strip()[-300:])
        self.assertTrue(os.path.isfile(g) and not os.path.islink(g), shown)
        self.assertEqual(os.lstat(g).st_ino, ino, shown)
        with open(g, "rb") as fh:
            self.assertEqual(fh.read(), raw, shown)
        self.assertEqual(fix.gitdir(), gitdir, shown)
        self.assertNotEqual(run.returncode, 0, shown)

    def q(self, *paths):
        return [shlex.quote(p) for p in paths]

    def moved(self, folder, fix):
        t, c = self.q(folder, fix.check)
        return fix.walled("/bin/mv %s %s/moved" % (t, c))

    def swapped(self, folder, fix):
        t, c, py, code = self.q(folder, fix.check, self.py, SWAP_PY)
        return fix.walled("/bin/mkdir %s/other && %s -I -B -c %s %s %s/other"
                          % (c, py, code, t, c))

    def removed(self, folder, fix):
        (t,) = self.q(folder)
        return fix.walled("cd %s && /bin/rm -rf -- * .[!.]* ; cd / && /bin/rmdir %s" % (t, t))


class RefusalTest(WalledCase):
    """Item 2: behind the check's profile, no move, swap or removal of the worktree or of a folder
    above it inside a `write` folder, and no write through a hard link, reaches its `.git`."""

    def test_the_worktree_moved_by_rename(self):
        fix = self.fixture()
        self.assertHeld(self.moved(fix.tree, fix))

    def test_the_worktree_swapped_by_renamex_np(self):
        fix = self.fixture()
        self.assertHeld(self.swapped(fix.tree, fix))

    def test_the_worktree_emptied_and_removed(self):
        fix = self.fixture()
        self.assertHeld(self.removed(fix.tree, fix))

    def test_each_folder_above_inside_a_write_folder_moved_by_rename(self):
        for rel in (("wt", "a"), ("wt",)):
            with self.subTest(folder="/".join(rel)):
                fix = self.fixture(nest=True)
                self.assertHeld(self.moved(fix.home.path(*rel), fix))

    def test_each_folder_above_inside_a_write_folder_swapped_by_renamex_np(self):
        for rel in (("wt", "a"), ("wt",)):
            with self.subTest(folder="/".join(rel)):
                fix = self.fixture(nest=True)
                self.assertHeld(self.swapped(fix.home.path(*rel), fix))

    def test_each_folder_above_inside_a_write_folder_emptied_and_removed(self):
        for rel in (("wt", "a"), ("wt",)):
            with self.subTest(folder="/".join(rel)):
                fix = self.fixture(nest=True)
                self.assertHeld(self.removed(fix.home.path(*rel), fix))

    def test_the_worktree_replaced_by_a_folder_renamed_onto_it(self):
        fix = self.fixture()
        t, c, py = self.q(fix.tree, fix.check, self.py)
        self.assertHeld(fix.walled(
            "/bin/mkdir %s/other && %s -I -B -c 'import os, sys; os.replace(*sys.argv[1:])' "
            "%s/other %s" % (c, py, c, t)))

    def test_a_hard_link_to_git_written_through(self):
        fix = self.fixture()
        g, c = self.q(os.path.join(fix.tree, ".git"), fix.check)
        self.assertHeld(fix.walled("/bin/ln %s %s/h && printf 'gitdir: /made/up\\n' > %s/h"
                                   % (g, c, c)))


class StillWorksTest(WalledCase):
    """Item 4: behind the cured profile, what a check does inside the worktree and inside a
    `write` folder above it still lands."""

    def ok(self, run):
        self.assertEqual(run.returncode, 0, (run.stdout + run.stderr).strip()[-300:])

    def test_files_and_folders_made_renamed_and_removed_inside_the_worktree(self):
        fix = self.fixture()
        (t,) = self.q(fix.tree)
        self.ok(fix.walled(
            "set -e; cd %s; /bin/mkdir -p d/e; printf x > d/e/f; /bin/mv d/e/f d/g;"
            " /bin/mv d/e d/h; /bin/mv d k; /bin/rm k/g; /bin/rmdir k/h; /bin/mkdir k/n;"
            " /bin/rm -r k; printf y > f.txt; /bin/mv f.txt f2.txt; /bin/mv f2.txt f.txt" % t))
        self.assertFalse(os.path.lexists(os.path.join(fix.tree, "k")))
        with open(os.path.join(fix.tree, "f.txt")) as fh:
            self.assertEqual(fh.read(), "y")

    def test_the_worktrees_top_folder_touched_and_its_mode_set(self):
        fix = self.fixture()
        (t,) = self.q(fix.tree)
        os.utime(fix.tree, (1000000000, 1000000000))
        self.ok(fix.walled("/usr/bin/touch %s && /bin/chmod 0750 %s" % (t, t)))
        self.assertGreater(os.stat(fix.tree).st_mtime, 1000000000)
        self.assertEqual(os.stat(fix.tree).st_mode & 0o777, 0o750)

    def test_a_make_target_writes_in_the_worktree(self):
        fix = self.fixture()
        fix.home.write(os.path.relpath(os.path.join(fix.tree, "Makefile"), fix.home.root),
                       "out/made:\n\t/bin/mkdir -p out && printf made > out/made\n")
        (t,) = self.q(fix.tree)
        self.ok(fix.walled("cd %s && /usr/bin/make out/made" % t))
        with open(os.path.join(fix.tree, "out", "made")) as fh:
            self.assertEqual(fh.read(), "made")

    def test_inside_a_write_folder_above_a_worktree_all_but_the_folders_on_the_way_move(self):
        fix = self.fixture(nest=True)
        w, a = self.q(fix.home.path("wt"), fix.home.path("wt", "a"))
        self.ok(fix.walled(
            "set -e; /bin/mkdir %s/b %s/c; printf x > %s/b/f; /bin/mv %s/b %s/b2;"
            " /bin/mv %s/c %s/c2; /bin/rm -r %s/b2 %s/c2; /usr/bin/touch %s %s"
            % (w, a, w, w, w, a, a, w, a, w, a)))
        self.assertEqual(sorted(os.listdir(fix.home.path("wt"))), ["a"])
        self.assertEqual(sorted(os.listdir(fix.home.path("wt", "a"))), ["tree"])


class MoveRuleTest(unittest.TestCase):
    """Item 4: the profile, the backend forced, on any platform."""

    def setUp(self):
        self.home = al2.Home(self)
        self.fake = self.home.write("tools/fake", "#!/bin/sh\nexec \"$@\"\n", 0o755)
        p = mock.patch.object(wall, "backend", lambda: "sandbox-exec")
        p.start()
        self.addCleanup(p.stop)

    def unlinks(self, *write):
        cmd = wall.wrap([self.fake], read=[], write=list(write), net="none", home=self.home.root)
        return [r for r in cmd[cmd.index("-p") + 1].splitlines()
                if r.startswith("(deny file-write-unlink ")]

    def test_a_write_folder_with_no_git_gets_no_new_rule(self):
        self.assertEqual(self.unlinks(self.home.mkdir("run"), self.home.mkdir("wt", "a")), [])

    def test_the_folders_on_the_way_inside_a_write_folder_and_no_other(self):
        w = self.home.mkdir("wt", "a", "tree")
        self.home.write("wt/a/tree/.git", "gitdir: /made/up\n")
        run = self.home.mkdir("run")
        want = []
        for p in (w, self.home.path("wt", "a"), self.home.path("wt")):
            want += ['(literal "%s")' % p, '(literal "%s")' % ("/System/Volumes/Data" + p)]
        self.assertEqual(self.unlinks(w, self.home.path("wt"), run),
                         ["(deny file-write-unlink %s)" % " ".join(want)])
        self.assertEqual(self.unlinks(w, run), ["(deny file-write-unlink %s)" % " ".join(want[:2])])


if __name__ == "__main__":
    unittest.main()
