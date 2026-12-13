"""hq R24 (the stage 1c review's F4): a gitlink is refused, not read.

A `160000` entry makes scripts/root-gates (the generator and --check) and scripts/root-hygiene
(the tree scan and the range screen, on a plain commit and on a merge that resolves one) end
with exit 1 naming its path, never exit 2, before any `git cat-file blob` call."""

import os
import shutil
import subprocess
import unittest
from pathlib import Path

from test_import import ENV, PY, git
from test_root_gates import GATES, GatesBase
import test_root_hygiene as th
from test_root_hygiene import LIST, ROOT_HYGIENE, RootHygieneBase, commit

SHA3 = "3" * 40


def gitlink(repo, path, sha):
    git(repo, "update-index", "--add", "--cacheinfo", "160000,%s,%s" % (sha, path))


def logged_argv(tmp, run):
    """Each git call's arguments, through a logging git first on PATH."""
    folder = Path(tmp) / "argv-git"
    folder.mkdir(exist_ok=True)
    log = folder / "log"
    fake = folder / "git"
    fake.write_text("#!/bin/sh\necho \"$*\" >> \"$FAKE_GIT_LOG\"\nexec %s \"$@\"\n"
                    % shutil.which("git"))
    fake.chmod(0o755)
    out = run({"PATH": str(folder) + os.pathsep + ENV.get("PATH", ""), "FAKE_GIT_LOG": str(log)})
    return out, (log.read_text().splitlines() if log.exists() else [])


def blob_reads(calls):
    return [c for c in calls if "cat-file" in c.split() and "blob" in c.split()]


class GitlinkGatesTest(GatesBase):
    def test_the_reviews_probe_c1_on_the_generator_and_check(self):
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        gitlink(self.repo, "plugins/submod", SHA3)
        git(self.repo, "commit", "-q", "-m", "a gitlink")
        before = (self.repo / LIST).read_bytes()
        for args in ((), ("--check",)):
            out, calls = logged_argv(self._tmp.name, lambda extra: subprocess.run(
                [PY, str(GATES), *args], cwd=str(self.repo), env=dict(ENV, **extra),
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
            self.assertEqual(out.returncode, 1, (args, out.stdout + out.stderr))
            self.assertIn("plugins/submod", out.stdout + out.stderr)
            self.assertTrue(calls)
            self.assertEqual(blob_reads(calls), [], args)
        self.assertEqual((self.repo / LIST).read_bytes(), before)


class UnmergedStagesTest(GatesBase):
    """hq R32 (review 5's N6): a path counts as a gitlink or a symbolic link where any stage of
    the index gives it that mode; an unmerged path is built with update-index --index-info, its
    first stages regular files and its third the other mode."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        self.before = (self.repo / LIST).read_bytes()

    def blob(self, text):
        return subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=str(self.repo),
                              env=ENV, input=text, stdout=subprocess.PIPE, text=True,
                              check=True).stdout.strip()

    def unmerged(self, path, third):
        plain = self.blob("one side\n")
        rows = ["0 %s\t%s" % ("0" * 40, path)] + ["100644 %s %d\t%s" % (plain, n, path)
                                                  for n in (1, 2)] + [third + " 3\t" + path]
        subprocess.run(["git", "update-index", "--index-info"], cwd=str(self.repo), env=ENV,
                       input="".join(r + "\n" for r in rows), text=True, check=True)
        stages = git(self.repo, "ls-files", "--stage", "--", path).splitlines()
        self.assertEqual([s.split()[2] for s in stages], ["1", "2", "3"], stages)

    def test_a_third_stage_gitlink_is_exit_1_naming_it(self):
        self.unmerged("plugins/submod", "160000 " + SHA3)
        for args in ((), ("--check",)):
            out = self.run_gates(*args)
            self.assertEqual(out.returncode, 1, (args, out.stdout + out.stderr))
            self.assertIn("'plugins/submod' is a gitlink", out.stdout + out.stderr, args)
        self.assertEqual((self.repo / LIST).read_bytes(), self.before)

    def test_a_third_stage_link_at_a_gated_path_is_refused_as_a_link(self):
        path = "packages/beta/CLAUDE.md"
        self.unmerged(path, "120000 " + self.blob("../../elsewhere"))
        self.assertFalse(os.path.islink(str(self.repo / path)))
        for args in ((), ("--check",)):
            out = self.run_gates(*args)
            self.assertEqual(out.returncode, 2, (args, out.stdout + out.stderr))
            self.assertIn("names a symbolic link, %r" % path, out.stdout + out.stderr, args)
        self.assertEqual((self.repo / LIST).read_bytes(), self.before)


class GitlinkRangeTest(RootHygieneBase):
    def setUp(self):
        super().setUp()
        commit(self.mono, {LIST: th.GateRangeTest.ROOT_LIST}, "the list")
        git(self.mono, "checkout", "-q", "-b", "side")

    def screen(self, args=("--range", "main..side")):
        return logged_argv(self.tmp, lambda extra: subprocess.run(
            [PY, str(ROOT_HYGIENE), "--require-private", *args], cwd=str(self.mono),
            env=dict(self.env, **extra), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True))

    def assert_refused(self, sha, args=("--range", "main..side")):
        out, calls = self.screen(args)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("plugins/submod  edit-gates  a gitlink", out.stdout)
        if sha:
            self.assertIn("%s  plugins/submod" % sha[:12], out.stdout)
        self.assertEqual(blob_reads(calls), [])

    def test_the_reviews_probe_c1_a_plain_commit(self):
        gitlink(self.mono, "plugins/submod", SHA3)
        git(self.mono, "commit", "-q", "-m", "a gitlink")
        self.assert_refused(git(self.mono, "rev-parse", "HEAD"))

    def merge_resolving(self, sha):
        commit(self.mono, {"side.md": "side\n"}, "side's own")
        git(self.mono, "checkout", "-q", "-b", "other", "main")
        commit(self.mono, {"other.md": "other\n"}, "other's own")
        git(self.mono, "checkout", "-q", "side")
        git(self.mono, "merge", "-q", "--no-commit", "--no-ff", "other")
        gitlink(self.mono, "plugins/submod", sha)
        git(self.mono, "commit", "-q", "-m", "a merge resolving a gitlink")
        merge = git(self.mono, "rev-parse", "HEAD")
        self.assertEqual(len(git(self.mono, "rev-list", "--parents", "-n", "1", merge).split()),
                         3)
        return merge

    def test_the_reviews_probe_c2_a_merge_resolving_a_missing_commit(self):
        self.assert_refused(self.merge_resolving(SHA3))

    def test_the_reviews_probe_c3_a_merge_resolving_an_existing_commit(self):
        self.assert_refused(self.merge_resolving(git(self.mono, "rev-parse", "main")))

    def test_the_tree_scan(self):
        gitlink(self.mono, "plugins/submod", SHA3)
        git(self.mono, "commit", "-q", "-m", "a gitlink")
        self.assert_refused(None, ())


if __name__ == "__main__":
    unittest.main()
