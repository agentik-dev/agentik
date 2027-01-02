"""Row s1-git-embedded-bare-repository, fix brief of build 23: `gitguard.standalone_bare`, the
one judgment of whether a caller that names a folder with `--git-dir` (design D4) names the bare
repository git itself would enter by the folder, and that nothing encloses."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from agentik_core import gitguard  # noqa: E402


def git(d, *a):
    return subprocess.run(["git", "-C", str(d), "-c", "user.name=T", "-c", "user.email=t", *a],
                          capture_output=True, text=True, check=True).stdout.strip()


def shape(folder):
    """A repository's shape in `folder`: HEAD, objects and refs."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "HEAD").write_text("ref: refs/heads/main\n")
    (folder / "objects").mkdir()
    (folder / "refs").mkdir()
    return folder


class StandaloneBare(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sb-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", str(self.tmp)])

    def checkout(self, name="top"):
        top = self.tmp / name
        git(self.tmp, "init", "-q", "-b", "main", str(top))
        (top / "a").write_text("a\n")
        git(top, "add", "a")
        git(top, "commit", "-q", "-m", "a")
        return top

    def test_the_owner_bare_repository(self):
        bare = self.tmp / "own.git"
        git(self.tmp, "init", "-q", "--bare", str(bare))
        self.assertTrue(gitguard.standalone_bare(bare))
        self.assertTrue(gitguard.standalone_bare(str(bare)))

    def test_a_bare_repository_reached_by_a_link(self):
        bare = self.tmp / "own.git"
        git(self.tmp, "init", "-q", "--bare", str(bare))
        os.symlink(bare, self.tmp / "ln")
        self.assertTrue(gitguard.standalone_bare(self.tmp / "ln"))

    def test_the_shape_at_a_checkout_top(self):
        self.assertFalse(gitguard.standalone_bare(shape(self.checkout())))

    def test_the_shape_at_a_linked_worktree_top(self):
        top = self.checkout()
        lw = self.tmp / "lw"
        git(top, "worktree", "add", "-q", "-b", "side", str(lw), "main")
        self.assertFalse(gitguard.standalone_bare(shape(lw)))

    def test_a_dot_git_entry_of_any_kind(self):
        for kind in ("folder", "file", "broken link"):
            with self.subTest(kind=kind):
                f = shape(self.tmp / kind.replace(" ", "-"))
                if kind == "folder":
                    (f / ".git").mkdir()
                elif kind == "file":
                    (f / ".git").write_text("gitdir: /nowhere\n")
                else:
                    os.symlink(self.tmp / "nowhere", f / ".git")
                self.assertFalse(gitguard.standalone_bare(f))

    def test_a_commondir(self):
        f = shape(self.tmp / "wt")
        (f / "commondir").write_text("..\n")
        self.assertFalse(gitguard.standalone_bare(f))

    def test_the_shape_below_a_checkout_top(self):
        self.assertFalse(gitguard.standalone_bare(shape(self.checkout() / "sub" / "deeper")))

    def test_a_bare_repository_inside_another(self):
        outer = self.tmp / "outer.git"
        git(self.tmp, "init", "-q", "--bare", str(outer))
        self.assertFalse(gitguard.standalone_bare(shape(outer / "inner")))

    def test_a_checkout_dot_git_folder_itself(self):
        self.assertFalse(gitguard.standalone_bare(self.checkout() / ".git"))

    def test_another_user_owns_it(self):
        bare = self.tmp / "own.git"
        git(self.tmp, "init", "-q", "--bare", str(bare))
        with mock.patch.object(gitguard.os, "getuid", return_value=os.getuid() + 1):
            self.assertFalse(gitguard.standalone_bare(bare))

    def test_a_folder_that_cannot_be_read(self):
        self.assertFalse(gitguard.standalone_bare(self.tmp / "absent"))
        self.assertFalse(gitguard.standalone_bare("bad\0path"))
        with mock.patch.object(gitguard, "_context", side_effect=PermissionError("denied")):
            bare = self.tmp / "own.git"
            git(self.tmp, "init", "-q", "--bare", str(bare))
            self.assertFalse(gitguard.standalone_bare(bare))

    def test_a_plain_folder(self):
        (self.tmp / "plain").mkdir()
        self.assertFalse(gitguard.standalone_bare(self.tmp / "plain"))


if __name__ == "__main__":
    unittest.main()
