"""Tests for the root /respeak:include serves in a repo with nested projects.

The root is the nearest folder, from the current directory up to the git top,
that holds .claude/respeak/config.yaml; with none below the top, it is the git
top. A repo with one project config at its top is served as before (the cases
in test_include.py run there). Each case builds on test_include.Repo: the
fixture in a temp git repo, its project config tracked, and adds a nested
project under comp/.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_include import CFG_REL, OUT_REL, Base, flat  # noqa: E402

NESTED = "comp"


class NestedRoot(Base):
    def setUp(self):
        super().setUp()
        self.nested_cfg = os.path.join(NESTED, CFG_REL)
        os.makedirs(self.r.path(os.path.dirname(self.nested_cfg)))
        with open(self.r.path(self.nested_cfg), "w") as f:
            f.write("version: 3\nnarrative: { default_mode: bluf }\n")
        self.r.git("add", self.nested_cfg)
        os.makedirs(self.r.path(os.path.join(NESTED, "deeper")))
        os.makedirs(self.r.path("other"))

    def test_nested_project_is_its_own_root(self):
        cwd = self.r.path(os.path.join(NESTED, "deeper"))
        p = self.r.run("write", cwd=cwd)
        self.assertExit(p, 0)
        self.assertTrue(p.stdout.startswith("include: wrote %s " % OUT_REL), p.stdout)
        self.assertIn("in bluf mode", flat(self.r.read(os.path.join(NESTED, OUT_REL))))
        self.assertFalse(os.path.exists(self.r.path(OUT_REL)))
        self.assertExit(self.r.run("check", cwd=cwd), 0)
        self.assertExit(self.r.run("check"), 1)

    def test_a_folder_with_no_project_below_the_top_is_served_by_the_top(self):
        p = self.r.run("write", cwd=self.r.path("other"))
        self.assertExit(p, 0)
        self.assertIn("in technical mode", flat(self.r.read()))
        self.assertFalse(os.path.exists(self.r.path(os.path.join(NESTED, OUT_REL))))

    def test_out_is_bounded_by_the_nested_root(self):
        cwd = self.r.path(NESTED)
        self.assertExit(self.r.run("write", "--out", "inc.md", cwd=cwd), 0)
        self.assertTrue(os.path.exists(self.r.path(os.path.join(NESTED, "inc.md"))))
        p = self.r.run("write", "--out", os.path.join("..", "up.md"), cwd=cwd)
        self.assertExit(p, 2)
        self.assertIn("outside the git root", p.stderr)
        self.assertFalse(os.path.exists(self.r.path("up.md")))

    def test_untracked_nested_config_is_its_root_and_is_not_read(self):
        self.r.git("rm", "-q", "--cached", self.nested_cfg)
        p = self.r.run("write", cwd=self.r.path(NESTED))
        self.assertExit(p, 0)
        self.assertIn("not tracked", p.stderr)
        text = flat(self.r.read(os.path.join(NESTED, OUT_REL)))
        self.assertNotIn("in bluf mode", text)
        self.assertFalse(os.path.exists(self.r.path(OUT_REL)))


class NotAConfigBelowTheTop(Base):
    """An entry named config.yaml that is not a regular file, after a link is
    followed, is no project config: the search goes on to the parent, and
    with none below the top the top is the root, as on a repo of one config."""

    def setUp(self):
        super().setUp()
        self.r.commit()
        self.entry = self.r.path(os.path.join(NESTED, CFG_REL))
        os.makedirs(os.path.dirname(self.entry))

    def assertServedByTheTop(self, cwd):
        p = self.r.run("write", cwd=cwd)
        self.assertExit(p, 0)
        self.assertEqual(p.stderr, "")
        self.assertIn("in technical mode", flat(self.r.read()))
        self.assertFalse(os.path.exists(self.r.path(os.path.join(NESTED, OUT_REL))))

    def test_a_dangling_link_is_not_a_config(self):
        os.symlink("no-such-config.yaml", self.entry)
        self.assertServedByTheTop(self.r.path(NESTED))

    def test_a_folder_named_config_yaml_is_not_a_config(self):
        os.makedirs(self.entry)
        self.assertServedByTheTop(self.r.path(NESTED))

    def test_a_link_to_a_folder_is_not_a_config(self):
        os.makedirs(self.r.path("somedir"))
        os.symlink(self.r.path("somedir"), self.entry)
        self.assertServedByTheTop(self.r.path(NESTED))

    def test_the_search_goes_on_past_a_dangling_link_to_a_real_config(self):
        with open(self.entry, "w") as f:
            f.write("version: 3\nnarrative: { default_mode: bluf }\n")
        self.r.git("add", os.path.join(NESTED, CFG_REL))
        deeper = os.path.join(NESTED, "deeper")
        os.makedirs(self.r.path(os.path.join(deeper, os.path.dirname(CFG_REL))))
        os.symlink("no-such-config.yaml", self.r.path(os.path.join(deeper, CFG_REL)))
        p = self.r.run("write", cwd=self.r.path(deeper))
        self.assertExit(p, 0)
        self.assertIn("in bluf mode", flat(self.r.read(os.path.join(NESTED, OUT_REL))))
        self.assertFalse(os.path.exists(self.r.path(os.path.join(deeper, OUT_REL))))
        self.assertFalse(os.path.exists(self.r.path(OUT_REL)))


class NoProjectBelowTheTop(Base):
    def test_search_stops_at_the_git_top(self):
        # a project config above the repo is never the root
        self.r.git("rm", "-q", "--cached", CFG_REL)
        os.unlink(self.r.path(CFG_REL))
        above = os.path.join(self.r.root, CFG_REL)
        os.makedirs(os.path.dirname(above))
        with open(above, "w") as f:
            f.write("version: 3\nnarrative: { default_mode: bluf }\n")
        os.makedirs(self.r.path("sub"))
        p = self.r.run("write", cwd=self.r.path("sub"))
        self.assertExit(p, 0)
        self.assertTrue(os.path.exists(self.r.path(OUT_REL)))
        self.assertFalse(os.path.exists(os.path.join(self.r.root, OUT_REL)))
        self.assertIn("in technical mode", flat(self.r.read()))


if __name__ == "__main__":
    unittest.main()
