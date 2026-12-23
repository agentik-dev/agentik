"""Row s2-live-wiring-settle-landing, the hardening round (F6): a full id given as the tip or
the base is a commit's, never peeled. An annotated tag's id, whose object peels to a commit, is
an error with no tree, for the tip and for the base; the commit's own id is the control, screened
as itself. Every repository and HOME is in a temporary folder (test_s2_settle_tree's Repo)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_s2_settle_tree import Base, settle  # noqa: E402


class TagId(Base):
    def tag(self, rev, name):
        self.r.git("tag", "-a", "-m", "a made-up tag", name, rev)
        tag = self.r.git("rev-parse", "refs/tags/" + name)
        self.assertEqual(self.r.git("cat-file", "-t", tag), "tag")
        return tag

    def test_a_tags_id_as_the_tip_is_an_error(self):
        tip = self.side({"a.txt": "side\n"})
        v = self.r.screen(self.tag(tip, "made-up-tip"))
        self.assertEqual(v.code, settle.EXIT_ERROR, v)
        self.assertIsNone(v.tree)

    def test_the_commits_id_as_the_tip_is_screened(self):
        tip = self.side({"a.txt": "side\n"})
        self.tag(tip, "made-up-tip")
        v = self.r.screen(tip)
        self.assertEqual(v.code, settle.EXIT_OK, v)
        self.assertEqual(v.tree, self.r.git("rev-parse", tip + "^{tree}"))

    def test_a_tags_id_as_the_base_is_an_error(self):
        self.side({"a.txt": "side\n"})
        v = self.r.screen("side", base=self.tag("main", "made-up-base"))
        self.assertEqual(v.code, settle.EXIT_ERROR, v)
        self.assertIsNone(v.tree)

    def test_the_commits_id_as_the_base_is_screened(self):
        self.side({"a.txt": "side\n"})
        self.tag("main", "made-up-base")
        v = self.r.screen("side", base=self.r.git("rev-parse", "main"))
        self.assertEqual(v.code, settle.EXIT_OK, v)


if __name__ == "__main__":
    unittest.main()
