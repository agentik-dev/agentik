"""Row s2-live-wiring-settle-landing, R1 and R2: the verdict names the tree settle screened, and
a base given by commit id stands in for `refs/heads/<main>`.

R1: `Verdict.tree` is the tip's tree where main is an ancestor of the tip, the tree
`git merge-tree --write-tree` makes (merge_config()'s settings, attributes off) otherwise, and
None on a refusal or an error. R2: `screen(..., base=<full commit id>)` gives the refusals and
the tree `refs/heads/<main>` gives at that commit; a short, unknown or non-commit id is an error.
Every repository and HOME is in a temporary folder.
"""

import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
if sys.path[:1] != [str(LIB)]:
    sys.path.insert(0, str(LIB))
from agentik_core import settle  # noqa: E402

FILES = {
    ".claude/edit-gates": "CLAUDE.md\nGATED.md\n",
    "CLAUDE.md": "# rules\n",
    "GATED.md": "gated\n",
    "a.txt": "a\n",
    "b.txt": "b\n",
}


class Repo:
    def __init__(self, top, name="repo"):
        self.home = os.path.join(top, "home")
        os.makedirs(self.home, exist_ok=True)
        self.env = {
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "HOME": self.home,
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "settle-test",
            "GIT_AUTHOR_EMAIL": "settle-test",
            "GIT_COMMITTER_NAME": "settle-test",
            "GIT_COMMITTER_EMAIL": "settle-test",
        }
        self.path = os.path.join(top, name)
        subprocess.run(["git", "init", "-q", "-b", "main", self.path], env=self.env, check=True)
        self.commit(FILES, "initial")

    def git(self, *args, env=None):
        p = subprocess.run(["git", "-C", self.path] + list(args), env=env or self.env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
        return p.stdout.decode().strip()

    def commit(self, files, msg):
        for rel, text in files.items():
            p = os.path.join(self.path, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as fh:
                fh.write(text)
        self.git("add", "-f", "--", *files)
        self.git("commit", "-q", "-m", msg)
        return self.git("rev-parse", "HEAD")

    def screen(self, branch, **kw):
        return settle.screen(self.path, branch, env=self.env, **kw)


class Base(unittest.TestCase):
    def setUp(self):
        self.top = os.path.realpath(tempfile.mkdtemp(prefix="s2-settle-tree-"))
        self.addCleanup(shutil.rmtree, self.top, True)
        self.r = Repo(self.top)

    def side(self, files, name="side"):
        self.r.git("checkout", "-q", "-b", name, "main")
        tip = self.r.commit(files, "on " + name)
        self.r.git("checkout", "-q", "main")
        return tip

    def main_moves(self, text="main moved\n"):
        return self.r.commit({"b.txt": text}, "main moves")


class VerdictTree(Base):
    """R1."""

    def test_ancestor_tip_gives_tip_tree(self):
        tip = self.side({"a.txt": "side\n"})
        v = self.r.screen("side")
        self.assertEqual(v.code, settle.EXIT_OK, v)
        self.assertEqual(v.tree, self.r.git("rev-parse", tip + "^{tree}"))
        self.assertEqual(self.r.screen(tip).tree, v.tree)

    def test_behind_main_gives_merge_tree(self):
        tip = self.side({"a.txt": "side\n"})
        main = self.main_moves()
        v = self.r.screen("side")
        self.assertEqual(v.code, settle.EXIT_OK, v)
        empty = self.r.git("hash-object", "-t", "tree", "/dev/null")
        env = dict(self.r.env, GIT_ATTR_SOURCE=empty)
        want = subprocess.run(
            ["git", "-c", "core.attributesFile=/dev/null"] + list(settle.merge_config())
            + ["-C", self.r.path, "merge-tree", "--write-tree", "--no-messages", main, tip],
            env=env, stdout=subprocess.PIPE, check=True).stdout.decode().split("\n")[0]
        self.assertEqual(v.tree, want)
        self.assertNotEqual(v.tree, self.r.git("rev-parse", tip + "^{tree}"))
        self.assertNotEqual(v.tree, self.r.git("rev-parse", main + "^{tree}"))

    def test_refused_gives_none(self):
        self.side({"GATED.md": "changed\n"})
        v = self.r.screen("side")
        self.assertEqual(v.code, settle.EXIT_REFUSED)
        self.assertIsNone(v.tree)

    def test_error_gives_none(self):
        v = self.r.screen("no-such-branch")
        self.assertEqual(v.code, settle.EXIT_ERROR)
        self.assertIsNone(v.tree)

    def test_cli_names_the_tree(self):
        tip = self.side({"a.txt": "side\n"})
        out, err = io.StringIO(), io.StringIO()
        old = os.environ.copy()
        os.environ.clear()
        os.environ.update(self.r.env)
        try:
            with redirect_stdout(out), redirect_stderr(err):
                code = settle.main(["settle", self.r.path, tip, "--base",
                                    self.r.git("rev-parse", "main")])
        finally:
            os.environ.clear()
            os.environ.update(old)
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        self.assertIn("settle: tree %s\n" % self.r.git("rev-parse", tip + "^{tree}"),
                      out.getvalue())


class BaseById(Base):
    """R2."""

    def test_base_sha_equals_named_main(self):
        for files in ({"a.txt": "side\n"}, {"GATED.md": "changed\n", "a.txt": "x\n"}):
            with self.subTest(files=sorted(files)):
                self.r.git("checkout", "-q", "main")
                self.r.git("branch", "-D", "side") if self.r.git(
                    "branch", "--list", "side") else None
                self.side(files)
                self.main_moves("main moved under %s\n" % sorted(files))
                main = self.r.git("rev-parse", "main")
                by_name, by_id = self.r.screen("side"), self.r.screen("side", base=main)
                self.assertEqual((by_id.code, by_id.refusals, by_id.tree),
                                 (by_name.code, by_name.refusals, by_name.tree))
                if by_name.code == settle.EXIT_OK:
                    self.assertIsNotNone(by_id.tree)

    def test_base_is_used_in_place_of_main(self):
        tip = self.side({"a.txt": "side\n"})
        old = self.r.git("rev-parse", "main")
        self.main_moves()
        v = self.r.screen("side", base=old)
        self.assertEqual(v.code, settle.EXIT_OK, v)
        self.assertEqual(v.tree, self.r.git("rev-parse", tip + "^{tree}"))

    def test_base_short_or_unknown_is_error(self):
        self.side({"a.txt": "side\n"})
        main = self.r.git("rev-parse", "main")
        tree = self.r.git("rev-parse", "main^{tree}")
        for base in (main[:12], "f" * 40, "main", "refs/heads/main", tree, main.upper(), ""):
            with self.subTest(base=base):
                v = self.r.screen("side", base=base)
                self.assertEqual(v.code, settle.EXIT_ERROR, v)
                self.assertIsNone(v.tree)


class TipById(Base):
    """Review 1, B1: a full commit id given as the tip is read as that commit, never as a
    branch `refs/heads/<id>` of the same name."""

    def test_tip_sha_shadowed_by_branch_reads_the_commit(self):
        tip = self.side({"GATED.md": "changed\n", "a.txt": "x\n"})
        self.assertEqual(self.r.screen(tip).code, settle.EXIT_REFUSED)
        self.r.git("update-ref", "refs/heads/" + tip, "main")
        v = self.r.screen(tip)
        self.assertEqual(v.code, settle.EXIT_REFUSED, v)
        self.assertIsNone(v.tree)
        self.assertEqual(self.r.screen(tip, base=self.r.git("rev-parse", "main")).code,
                         settle.EXIT_REFUSED)


if __name__ == "__main__":
    unittest.main()
