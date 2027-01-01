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

    def __init__(self, case, base_attrs=None):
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
        self.tree = os.path.join(h.root, "src", "tree")
        self.git("worktree", "add", "-q", "-b", BRANCH, self.tree, cwd=self.repo)
        self.tree = os.path.realpath(self.tree)
        self.check = h.mkdir("run", "check")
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
                        write=[self.tree, self.check], net="none", home=self.home.root,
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


if __name__ == "__main__":
    unittest.main()
