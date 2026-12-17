"""Row `s3-content-external-postures-3`, brief 5: stage 2's block and findings of build 4's round.

- F1, an index-only change: a command that changes only the index entry of a plane 1 or plane 2
  path (a new blob staged by `update-index --cacheinfo`, `rm --cached`, `update-index --chmod`)
  leaves the path's work-tree stat as it was; the screen still names the path, and so does the
  next check, since the excuse of an untouched listed path is taken only for a path whose change
  is in the work tree alone.
- F2, a folder the walk lists but cannot search (mode 0644 or 0600): a protected name in it that
  cannot be `lstat`ed fails the check closed, the folder named.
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


if __name__ == "__main__":
    unittest.main()
