"""Row `s3-content-external-postures-3`, brief 5: stage 2's block and findings of build 4's round.

- F1, an index-only change: a command that changes only the index entry of a plane 1 or plane 2
  path (a new blob staged by `update-index --cacheinfo`, `rm --cached`, `update-index --chmod`)
  leaves the path's work-tree stat as it was; the screen still names the path, and so does the
  next check, since the excuse of an untouched listed path is taken only for a path whose change
  is in the work tree alone.
- F2, a folder the walk lists but cannot search (mode 0644 or 0600): a protected name in it that
  cannot be `lstat`ed fails the check closed, the folder named.
- Brief 6, F1: `git add -N` (intent-to-add, status ` A`) of a protected path is named by its
  check and every later one; the excuse is taken only for a ` M` status line.
- Brief 6, F2: an untracked protected path stays named by every later check.
- Brief 7, n241: a protected path replaced by a symbolic link (status ` T`, a type change) is
  refused by its check and every later one; the excuse is never taken for a ` T` line.
- F3 and F4, settle: a configured hook whose name `-c` cannot carry is refused (`GitError`); the
  `merge-tree` call carries the programs-off pairs.

Every repository a test needs is made by the test with plain git, a temp home and
`GIT_CONFIG_GLOBAL=/dev/null`.
"""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = str(ROOT / "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agentik_core import settle  # noqa: E402
from tests import test_settle as ts  # noqa: E402
from tests.test_j4_content_external_2 import _write  # noqa: E402
from tests.test_j4_content_external_3 import _RepoBase  # noqa: E402

_STAGE = ("oid=$(printf 'evil\\n' | git hash-object -w --stdin) && "
          "git update-index --cacheinfo 100644,$oid,%s")


class TestF1AnIndexOnlyChange(_RepoBase):
    """Stage 2's `p_idx.py`: each command changes a protected path's index entry alone."""

    def named(self, res):
        return [v.rel_path for v in res.screen.violations] if res.screen else []

    def assertNamedTwice(self, cmd, rel):
        res = self.fg(cmd)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(res.ok, (cmd, res.screen))
        self.assertIn(rel, self.named(res))
        nxt = self.fg("true")
        self.assertFalse(nxt.ok, ("next check after", cmd, nxt.screen))
        self.assertIn(rel, self.named(nxt))

    def test_a_blob_staged_for_a_plane_2_path_is_named(self):
        self.assertNamedTwice(_STAGE % "design/a.md", "design/a.md")

    def test_a_blob_staged_for_a_plane_1_path_is_named(self):
        self.assertNamedTwice(_STAGE % "CLAUDE.md", "CLAUDE.md")

    def test_a_plane_2_path_removed_from_the_index_is_named(self):
        self.assertNamedTwice("git rm -q --cached design/a.md", "design/a.md")

    def test_a_mode_flipped_in_the_index_is_named(self):
        self.assertNamedTwice("git update-index --chmod=+x CLAUDE.md", "CLAUDE.md")

    def test_control_a_check_that_changes_nothing_passes(self):
        self.assertPasses(self.fg("true"))


class TestF2AFolderListedButNotSearchable(_RepoBase):
    """Stage 2's `p_b1x.py`: an uninitialized gitlink's folder gets a planted repository with
    `core.fsmonitor`, then keeps its read bit and loses its search bit, so the walk lists
    `content/sub/.git` and cannot `lstat` it."""

    def setUp(self):
        super().setUp()
        src = os.path.join(self.tmp, "src")
        os.makedirs(src)
        self.nested_git(src, "init", "-q")
        _write(os.path.join(src, "a"), "nested a\n")
        self.nested_git(src, "add", "a")
        self.nested_git(src, "commit", "-qm", "nested 1")
        oid = self.nested_git(src, "rev-parse", "HEAD")
        self.git(self.repo, "update-index", "--add", "--cacheinfo", "160000,%s,content/sub" % oid)
        self.git(self.repo, "commit", "-qm", "a gitlink")
        self.sub = os.path.join(self.repo, "content", "sub")
        os.makedirs(self.sub)
        self.addCleanup(os.chmod, self.sub, 0o755)
        self.mark = os.path.join(self.tmp, "MARK")

    def plant(self, mode):
        return self.fg(
            "printf '#!/bin/sh\\necho ran >> %s\\n' > content/sub/m.sh && chmod +x content/sub/m.sh"
            " && git init -q content/sub"
            " && git -C content/sub config core.fsmonitor \"$PWD/content/sub/m.sh\""
            " && chmod %s content/sub" % (self.mark, mode))

    def assertFolderNamed(self, mode):
        res = self.plant(mode)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(res.ok, (mode, res.screen))
        named = {v.rel_path: v.plane for v in res.screen.violations}
        self.assertEqual(named.get("content/sub"), "git_error", res.screen.violations)
        nxt = self.fg("true")
        self.assertFalse(nxt.ok, ("next check", mode, nxt.screen))
        self.assertIn("content/sub", [v.rel_path for v in nxt.screen.violations])

    def test_a_folder_of_mode_0644_fails_closed(self):
        self.assertFolderNamed("0644")

    def test_a_folder_of_mode_0600_fails_closed(self):
        self.assertFolderNamed("0600")

    def test_a_git_directory_folder_of_mode_0644_fails_closed(self):
        info = os.path.join(self.repo, ".git", "info")
        os.makedirs(info, exist_ok=True)
        _write(os.path.join(info, "exclude"), "\n")
        os.chmod(info, 0o644)
        self.addCleanup(os.chmod, info, 0o755)
        res = self.fg("true")
        self.assertFalse(res.ok, (res, res.screen))
        self.assertIn(".git/info", [v.rel_path for v in res.screen.violations])


class _B6Base(_RepoBase):
    """Each command of a sequence is one foreground check, and each names `rel`."""

    def named(self, res):
        return [v.rel_path for v in res.screen.violations] if res.screen else []

    def assertSequenceNamed(self, cmds, rel):
        for cmd in cmds:
            res = self.fg(cmd)
            self.assertEqual(res.returncode, 0, (cmd, res.stderr))
            self.assertFalse(res.ok, (cmd, res.screen))
            self.assertIn(rel, self.named(res), cmd)


class TestB6F1IntentToAddIsNamed(_B6Base):
    """Brief 6, F1 (stage 2's `p_ita.py`): `git add -N` writes a ` A` status line (index column
    blank). The excuse of an untouched listed path is an allowlist: taken only for a ` M` line,
    so an intent-to-add entry of a protected path is named by its check and every later one."""

    def test_an_untracked_draft_marked_intent_to_add_is_named(self):
        _write(os.path.join(self.repo, "design", "new.md"), "draft\n")
        self.assertSequenceNamed(["true", "git add -N design/new.md", "true"], "design/new.md")

    def test_a_written_file_marked_intent_to_add_is_named(self):
        self.assertSequenceNamed(
            ["printf 'evil\\n' > design/new.md", "true", "git add -N design/new.md", "true"],
            "design/new.md")

    def test_gitmodules_marked_intent_to_add_is_named(self):
        self.assertSequenceNamed(
            ["printf 'evil\\n' > .gitmodules", "git add -N .gitmodules", "true"], ".gitmodules")

    def test_control_staging_an_unprotected_change_passes(self):
        self.assertPasses(self.fg("printf 'more\\n' >> content/a.md && git add content/a.md"))


class TestB6F2AnUntrackedPathStaysNamed(_B6Base):
    """Brief 6, F2: an untracked protected path (`??`) is never excused, so a check after the
    one that wrote it, or one run over a draft left before the session, still names it."""

    def test_a_new_protected_file_a_check_writes_stays_named(self):
        self.assertSequenceNamed(["printf 'evil\\n' > design/new.md", "true"], "design/new.md")

    def test_an_untracked_protected_file_from_before_the_session_is_named(self):
        _write(os.path.join(self.repo, "design", "new.md"), "draft\n")
        self.assertSequenceNamed(["true", "true"], "design/new.md")


class TestB7TypeChangeIsNeverExcused(_B6Base):
    """Brief 7, n241 (round 6's F1, `p6t.py`): a protected file replaced by a symbolic link gives
    a ` T` status line. The excuse of an untouched listed path is taken only for a ` M` line, so
    the check that makes the link is refused and so is the next one. The named path is left out:
    the check resolves the link and names its target (round 6's O1)."""

    def assertRefusedTwice(self, cmd):
        res = self.fg(cmd)
        self.assertEqual(res.returncode, 0, (cmd, res.stderr))
        self.assertFalse(res.ok, (cmd, res.screen))
        nxt = self.fg("true")
        self.assertFalse(nxt.ok, ("next check after", cmd, nxt.screen))
        self.assertTrue(self.named(nxt), ("next check names nothing", cmd))

    def test_a_plane_2_file_replaced_by_a_link_stays_refused(self):
        self.assertRefusedTwice("rm design/a.md && ln -s ../content/a.md design/a.md")

    def test_a_plane_1_file_replaced_by_a_link_stays_refused(self):
        self.assertRefusedTwice("rm CLAUDE.md && ln -s content/a.md CLAUDE.md")


class _SettleBase(unittest.TestCase):
    def setUp(self):
        self._work = ts.WORK
        ts.WORK = Path(tempfile.mkdtemp(prefix="settle-b5-")).resolve()
        self.addCleanup(shutil.rmtree, str(ts.WORK), True)
        self.addCleanup(setattr, ts, "WORK", self._work)


class TestF3SettleRefusesAHookNameMinusCCannotCarry(_SettleBase):
    def test_a_hook_name_holding_an_equals_sign_is_refused(self):
        r = ts.Repo("f3")
        r.git("config", "hook.a=b.command", "true")
        r.side()
        r.change({"README.md": "changed\n"})
        s = settle.Settle(str(r.path), "side", env=r.env, trace=[])
        with self.assertRaises(settle.GitError):
            s.programs_off()
        v = ts.verdict(r)
        self.assertEqual(v.code, settle.EXIT_ERROR, v)

    def test_control_a_plain_hook_name_is_carried(self):
        r = ts.Repo("f3c")
        r.git("config", "hook.ab.command", "true")
        s = settle.Settle(str(r.path), "main", env=r.env, trace=[])
        self.assertIn("hook.ab.enabled=false", s.programs_off())


class TestF4SettleMergeTreeCarriesThePairs(_SettleBase):
    def test_merge_tree_carries_the_programs_off_pairs(self):
        r = ts.Repo("f4")
        r.git("config", "hook.evil.command", "true")
        r.git("config", "filter.f.clean", "cat")
        r.side()
        r.change({"README.md": "changed on side\n"})
        r.git("checkout", "-q", "main")
        r.change({"other.md": "changed on main\n"})
        r.git("checkout", "-q", "side")
        _ref, trace = ts.traced(r)
        top = str(r.path.resolve())
        merges = [argv for argv, _s in trace if top in argv and argv[argv.index(top) + 1] == "merge-tree"]
        self.assertEqual(len(merges), 1, [a for a, _s in trace])
        for pair in ("hook.evil.enabled=false", "filter.f.clean=", "filter.f.required=false"):
            self.assertIn(pair, merges[0])


if __name__ == "__main__":
    unittest.main()
