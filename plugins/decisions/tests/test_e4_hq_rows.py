"""e4-hq-rows: hq rows n13 and n24. R1: `expire --write` refuses a NICE_TO_HAVE.md that
is a link to a file outside the repo, naming the link and the file, and writes nothing.
R2: `instruct` step 7 and `audit-claude-md` step 6 name the lane for a `CLAUDE.md` no
edit-gates list names: `gates write` of the list, then of the file, each with
`--preview` and then `--expect`. Temp homes and temp repos only."""

import contextlib
import os
import unittest
from unittest import mock

from decisions import expire

from tests.test_expire import HANDOFF, NICE, Fixture, git, repo_at, snapshot
from tests.test_plugin import PLUGIN

INSTRUCT = os.path.join(PLUGIN, "skills", "instruct", "SKILL.md")
AUDIT = os.path.join(PLUGIN, "skills", "audit-claude-md", "SKILL.md")


def linked_nice(repo, target):
    """`repo`'s NICE_TO_HAVE.md replaced by a link to `target`, the link committed."""
    nice = os.path.join(repo, "NICE_TO_HAVE.md")
    os.unlink(nice)
    os.symlink(target, nice)
    git(repo, "add", "NICE_TO_HAVE.md")
    git(repo, "commit", "-q", "-m", "link")
    return nice


class R1LinkedNice(Fixture):
    """n13: a NICE_TO_HAVE.md linked to another repo's is moved there at the pin, under
    this repo's lock, so two repos sharing one file could race."""

    def shared(self):
        other = repo_at(os.path.join(self.top, "other"),
                        {"NICE_TO_HAVE.md": NICE, "HANDOFF.md": HANDOFF})
        return os.path.join(other, "NICE_TO_HAVE.md")

    def refused(self, argv, target):
        before = snapshot(self.top)
        code, _, err = self.run_cli(*argv + ("--write",))
        self.assertEqual(code, 2, err)
        top = os.path.realpath(self.repo)
        self.assertIn("expire: %s is a link to %s, outside %s; nothing written"
                      % (os.path.join(top, "NICE_TO_HAVE.md"), os.path.realpath(target), top),
                      " ".join(err.split()))
        self.assertEqual(snapshot(self.top), before)

    def test_r1_a_link_to_another_repos_file_is_refused(self):
        target = self.shared()
        linked_nice(self.repo, target)
        self.refused((self.repo,), target)

    def test_r1_the_refusal_comes_before_any_repos_write(self):
        target = self.shared()
        clean = repo_at(os.path.join(self.top, "clean"),
                        {"NICE_TO_HAVE.md": NICE, "HANDOFF.md": HANDOFF})
        linked_nice(self.repo, target)
        self.refused((clean, self.repo), target)

    def test_r1_a_link_to_a_file_in_no_repo_is_refused(self):
        target = os.path.join(self.top, "loose.md")
        with open(target, "w", encoding="utf-8") as handle:
            handle.write(NICE)
        linked_nice(self.repo, target)
        self.refused((self.repo,), target)

    def test_r1_b2_a_link_to_a_nested_repos_file_is_refused(self):
        sub = repo_at(os.path.join(self.repo, "sub"),
                      {"NICE_TO_HAVE.md": NICE, "HANDOFF.md": HANDOFF})
        target = os.path.join(sub, "NICE_TO_HAVE.md")
        linked_nice(self.repo, os.path.join("sub", "NICE_TO_HAVE.md"))
        before = snapshot(self.top)
        code, _, err = self.run_cli(self.repo, "--write")
        self.assertEqual(code, 2, err)
        top = os.path.realpath(self.repo)
        self.assertIn("expire: %s is a link to %s, in the repo %s, not %s; nothing written"
                      % (os.path.join(top, "NICE_TO_HAVE.md"), os.path.realpath(target),
                         os.path.realpath(sub), top), " ".join(err.split()))
        self.assertEqual(snapshot(self.top), before)

    def test_r1_n3_a_link_made_under_the_lock_is_refused(self):
        target = self.shared()
        real_held = expire.held

        @contextlib.contextmanager
        def swapping(*args, **kwargs):
            with real_held(*args, **kwargs):
                os.unlink(self.nice)
                os.symlink(target, self.nice)
                yield
        before = snapshot(os.path.dirname(target))
        with mock.patch("decisions.expire.held", swapping):
            code, _, err = self.run_cli(self.repo, "--write")
        self.assertEqual(code, 2, err)
        top = os.path.realpath(self.repo)
        self.assertIn("expire: %s is a link to %s, outside %s; nothing written"
                      % (os.path.join(top, "NICE_TO_HAVE.md"), os.path.realpath(target), top),
                      " ".join(err.split()))
        self.assertEqual(snapshot(os.path.dirname(target)), before)
        self.assertFalse(os.path.exists(self.archive))

    def test_r1_the_dry_view_still_reads_the_linked_file(self):
        linked_nice(self.repo, self.shared())
        before = snapshot(self.top)
        code, out, err = self.run_cli(self.repo)
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith("== tool  expire: 2 closed, 3 S4"))
        self.assertEqual(snapshot(self.top), before)

    def test_r1_a_link_inside_the_repo_keeps_working(self):
        inner = os.path.join(self.repo, "notes", "nice.md")
        os.makedirs(os.path.dirname(inner))
        with open(inner, "w", encoding="utf-8", newline="") as handle:
            handle.write(NICE)
        git(self.repo, "add", "notes/nice.md")
        linked_nice(self.repo, os.path.join("notes", "nice.md"))
        code, _, err = self.run_cli(self.repo, "--write")
        self.assertEqual(code, 0, err)
        self.assertTrue(os.path.islink(self.nice))
        with open(inner, encoding="utf-8") as handle:
            self.assertNotIn("an old S4 on no step", handle.read())


def step(path, number):
    """The text of step `number` of a skill page, its line breaks made spaces."""
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    start = text.index("\n%d. **" % number)
    end = text.index("\n%d. **" % (number + 1), start)
    return " ".join(text[start:end].split())


class R2ListFirstLane(unittest.TestCase):
    """n24: a first `CLAUDE.md` no list names is sent to an ordinary edit at the pin,
    which auto mode refuses; the pages name the list-first lane."""

    def lane(self, text):
        at = 0
        for needle in ("agentik session gates write <repo>/.claude/edit-gates --from",
                       "--preview",
                       "--expect <hash>", "agentik session gates write <file> --from <draft>",
                       "--preview", "--expect <hash>"):
            found = text.find(needle, at)
            self.assertGreaterEqual(found, at, "%r not found after offset %d" % (needle, at))
            at = found + len(needle)

    def folder_first(self, text):
        """r1 B1: the lane makes the repo's `.claude/` folder before it writes the list,
        since `gates write` makes no missing folder."""
        self.assertNotIn("makes a missing", text)
        made = text.index("`mkdir -p ")
        self.assertLess(made, text.index(".claude/edit-gates --from"))
        self.assertEqual(text[made:].split("`")[1].split()[-1].rstrip("/").split("/")[-1],
                         ".claude")

    def test_r2_b1_the_lanes_make_the_folder_first(self):
        text = step(INSTRUCT, 7)
        self.folder_first(text[text.index("- an instruction file"):])
        self.folder_first(step(AUDIT, 6))

    def test_r2_n4_the_list_is_named_at_the_repos_top_level(self):
        text = step(INSTRUCT, 7)
        for lane in (text[text.index("- an instruction file"):], step(AUDIT, 6)):
            self.assertIn("`<repo>` the repo's top level (`git rev-parse --show-toplevel`)",
                          lane)
            self.assertIn("`mkdir -p <repo>/.claude`", lane)
            self.assertNotIn(" .claude/edit-gates", lane)

    def test_r2_n1_step_6_holds_the_lists_diff_and_the_files_draft(self):
        text = step(INSTRUCT, 7)
        lane = text[text.index("- an instruction file"):]
        self.assertNotIn("Both diffs", lane)
        self.assertIn("step 6's question holds the list's diff and the file's draft text",
                      lane)

    def test_r2_audit_never_changes_a_list_but_by_step_6(self):
        with open(AUDIT, encoding="utf-8") as handle:
            text = " ".join(handle.read().split("## What you never do", 1)[1].split())
        self.assertIn("or change an edit-gates list other than by step 6's lane.", text)

    def test_r2_instruct_step_7_names_the_list_then_the_file(self):
        text = step(INSTRUCT, 7)
        self.lane(text)
        self.assertIn("first `CLAUDE.md`", text)

    def test_r2_b3_the_lane_is_for_an_instruction_file_only(self):
        text = step(INSTRUCT, 7)
        self.assertIn("- a hand line or a page no list names: an ordinary edit in the main "
                      "thread;", text)
        lane = text[text.index("- an instruction file (`CLAUDE.md`, `AGENTS.md`) no list "
                               "names"):]
        self.lane(lane)

    def test_r2_audit_step_6_names_the_list_then_the_file(self):
        text = step(AUDIT, 6)
        self.lane(text)
        self.assertNotIn("when none names it, by an ordinary edit", text)


if __name__ == "__main__":
    unittest.main()
