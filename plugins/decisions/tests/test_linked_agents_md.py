"""An AGENTS.md that is one file with the CLAUDE.md beside it, by a symbolic or a hard link:
`render --check` judges the file once (R1), a render writes it once and the link stays a link
(R2), and `--agents-md` in `render` and `init` makes no second write (R3). An AGENTS.md that
is a file of its own, or a link to any other file, keeps its block of its own."""

import io
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import decisions
from decisions import common, format2, init, render
from tests.hermetic import Hermetic

HAND = "# Repo contract\n\nKeep commits explicit.\n"
AGENTS_HEADER = "render --into AGENTS.md"
FORMATS = ("1", "2")
TREE_LEDGER = """# Decisions

## In force

### Every session of the tree

1. **Config first.** Each session reads `spool.conf` before it starts a job. (2026-11-02; sitting)

## Proposed

## Superseded
"""


def symbolic(claude, agents):
    os.symlink(os.path.basename(claude), agents)


def hard(claude, agents):
    os.link(claude, agents)


def reverse(claude, agents):
    """CLAUDE.md is the link and AGENTS.md the file."""
    os.rename(claude, agents)
    os.symlink(os.path.basename(agents), claude)


def both(claude, agents):
    """Both names are links to one third file."""
    third = os.path.join(os.path.dirname(claude), "RULES.md")
    os.rename(claude, third)
    os.symlink("RULES.md", claude)
    os.symlink("RULES.md", agents)


LINKS = (symbolic, hard, reverse, both)


class Base(Hermetic):

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp(prefix="decisions-linked-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.made = 0

    def repo(self, hand=HAND):
        """A new repository whose CLAUDE.md holds the lines `hand`."""
        self.made += 1
        self.folder = os.path.join(self.tmp, "r%d" % self.made)
        os.makedirs(self.folder)
        subprocess.run(["git", "-C", self.folder, "init", "-q"], check=True)
        self.ledger = os.path.join(self.folder, "DECISIONS.md")
        self.claude = os.path.join(self.folder, "CLAUDE.md")
        self.agents = os.path.join(self.folder, "AGENTS.md")
        self.write(self.claude, hand)

    def ruled(self, form):
        """The same, with a ledger of format `form` and its block in CLAUDE.md."""
        self.repo()
        self.ok("init", "--format", form)

    def treed(self):
        """A new repository below a tree's folder, whose CLAUDE.md holds the tree's block;
        `folder` is the tree's."""
        self.repo()
        self.write(self.ledger, TREE_LEDGER)
        top = os.path.join(self.tmp, "t%d" % self.made)
        os.makedirs(top)
        place = shutil.move(self.folder, os.path.join(top, "suite-hq"))
        self.folder, self.ledger = top, os.path.join(place, "DECISIONS.md")
        self.claude, self.agents = (os.path.join(top, n) for n in ("CLAUDE.md", "AGENTS.md"))
        self.ok("render", "--scope", "tree")

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        code = decisions.main(list(argv) + ["--ledger", self.ledger], out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def ok(self, *argv):
        code, out, err = self.cli(*argv)
        self.assertEqual(code, 0, out + err)
        return out

    def read(self, path):
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def stale(self, path=None):
        """Change a line of the block in place, so the links of the file stay."""
        path = path or self.claude
        text = self.read(path)
        changed = text.replace("never ", "seldom ")
        self.assertNotEqual(changed, text)
        self.write(path, changed)

    def shape(self):
        """(what each name is, whether the two are one file)."""
        return (os.path.islink(self.claude), os.path.islink(self.agents),
                os.path.samefile(self.claude, self.agents))

    def temporary(self):
        return [name for name in os.listdir(self.folder) if name.startswith(".decisions-")]

    def one_fresh_file(self, shape):
        """The link is as it was, and the file holds CLAUDE.md's block, which the check takes."""
        self.assertEqual(self.shape(), shape)
        self.assertTrue(shape[2])
        self.assertNotIn(AGENTS_HEADER, self.read(self.claude))
        self.assertEqual(self.read(self.claude).count("BEGIN GENERATED"), 1)
        self.ok("render", "--check")
        self.assertEqual(self.temporary(), [])

    def each(self, links=LINKS):
        """Each (format, kind of link)."""
        return [(form, link) for form in FORMATS for link in links]


class CheckTest(Base):
    """R1."""

    def test_a_fresh_linked_file_is_fresh(self):
        for form, link in self.each():
            with self.subTest(format=form, link=link.__name__):
                self.ruled(form)
                link(self.claude, self.agents)
                code, out, err = self.cli("render", "--check")
                self.assertEqual(code, 0, out + err)
                self.assertNotIn("AGENTS.md", out + err)

    def test_a_stale_linked_file_is_stale_once(self):
        for form, link in self.each():
            with self.subTest(format=form, link=link.__name__):
                self.ruled(form)
                link(self.claude, self.agents)
                self.stale()
                code, out, err = self.cli("render", "--check")
                self.assertEqual(code, 1, out + err)
                self.assertEqual(out.count("(rendered)"), 1, out)
                self.assertNotIn(AGENTS_HEADER, out)

    def test_a_link_spelled_in_another_case(self):
        """`AGENTS.md -> claude.md`: CLAUDE.md itself where the folder folds case, else a link
        to nothing, which has no block to judge."""
        for form in FORMATS:
            self.ruled(form)
            os.symlink("claude.md", self.agents)
            self.ok("render", "--check")
            self.stale()
            self.ok("render")
            self.assertTrue(os.path.islink(self.agents))
            self.assertNotIn(AGENTS_HEADER, self.read(self.claude))
            self.ok("render", "--check")
            listed = self.read(os.path.join(self.folder, ".claude", "edit-gates")).splitlines()
            self.assertNotIn("claude.md", listed)
            self.assertIsNone(render.companion_agents(self.ledger))


class RenderTest(Base):
    """R2, and R3's `render --agents-md`."""

    def written_once(self, *flags):
        for form, link in self.each():
            with self.subTest(format=form, link=link.__name__):
                self.ruled(form)
                link(self.claude, self.agents)
                shape = self.shape()
                self.stale()
                out = self.ok("render", *flags)
                self.assertEqual(out.count("the block is loaded on every turn"), 1, out)
                self.assertNotIn("wrote %s" % self.agents, out)
                self.one_fresh_file(shape)
                before = os.stat(self.claude)
                self.ok("render", *flags)  # nothing is stale, so nothing is written
                after = os.stat(self.claude)
                self.assertEqual((after.st_ino, after.st_mtime_ns),
                                 (before.st_ino, before.st_mtime_ns))
                self.one_fresh_file(shape)

    def test_render_writes_a_linked_file_once(self):
        self.written_once()

    def test_render_agents_md_makes_no_second_write(self):
        self.written_once("--agents-md")

    def test_render_into_claude_md_keeps_the_link(self):
        for form, link in self.each():
            with self.subTest(format=form, link=link.__name__):
                self.ruled(form)
                link(self.claude, self.agents)
                shape = self.shape()
                self.stale()
                self.ok("render", "--into", self.claude)
                self.one_fresh_file(shape)

    def test_both_names_of_a_hard_link_stay_on_the_edit_gates_list(self):
        for form in FORMATS:
            self.ruled(form)
            hard(self.claude, self.agents)
            self.stale()
            self.ok("render")
            listed = self.read(os.path.join(self.folder, ".claude", "edit-gates")).splitlines()
            self.assertEqual((listed.count("CLAUDE.md"), listed.count("AGENTS.md")), (1, 1))

    def test_a_hard_link_that_cannot_be_made_again_is_said(self):
        for form in FORMATS:
            self.ruled(form)
            hard(self.claude, self.agents)
            fresh = self.read(self.claude)
            self.stale()
            with mock.patch("os.link", side_effect=OSError(1, "no links here")):
                code, out, err = self.cli("render")
            self.assertEqual(code, 2, out + err)
            self.assertIn("AGENTS.md", err)
            self.assertIn("no links here", err)
            self.assertEqual(self.read(self.claude), fresh)
            self.assertEqual(self.temporary(), [])


    def test_a_failed_rename_leaves_no_temporary_name(self):
        """R10: the second name is linked to a temporary name first, then renamed."""
        real = os.replace

        def refused(source, dest, *rest, **more):
            if os.path.basename(dest) == "AGENTS.md":
                raise OSError(13, "no rename here")
            return real(source, dest, *rest, **more)
        for form in FORMATS:
            with self.subTest(format=form):
                self.ruled(form)
                hard(self.claude, self.agents)
                self.stale()
                with mock.patch("os.replace", refused):
                    code, out, err = self.cli("render")
                self.assertEqual(code, 2, out + err)
                self.assertIn("no rename here", err)
                self.assertEqual(self.temporary(), [])


class OtherTargetTest(Base):
    """R8: a write of a file that is not the CLAUDE.md of its folder never reaches CLAUDE.md
    or AGENTS.md by a hard link."""

    def test_into_a_hard_link_of_claude_md_leaves_claude_md_s_block(self):
        for form in FORMATS:
            for name in ("AGENTS.md", "GEMINI.md"):
                with self.subTest(format=form, into=name):
                    self.ruled(form)
                    target = os.path.join(self.folder, name)
                    os.link(self.claude, target)
                    fresh = self.read(self.claude)
                    self.ok("render", "--into", target)
                    self.assertEqual(self.read(self.claude), fresh)
                    self.assertIn("render --into " + name, self.read(target))
                    self.ok("render", "--check")
                    self.ok("render", "--check", "--into", target)

    def test_into_a_symbolic_link_of_claude_md_leaves_its_hard_link(self):
        for form in FORMATS:
            with self.subTest(format=form):
                self.ruled(form)
                hard(self.claude, self.agents)
                fresh = self.read(self.agents)
                target = os.path.join(self.folder, "GEMINI.md")
                os.symlink("CLAUDE.md", target)
                self.ok("render", "--into", target)
                self.assertIn("render --into GEMINI.md", self.read(self.claude))
                self.assertEqual(self.read(self.agents), fresh)

    def test_into_claude_md_in_another_case_keeps_the_link(self):
        """R12: on a disk that folds case, `claude.md` is the folder's CLAUDE.md."""
        for form in FORMATS:
            with self.subTest(format=form):
                self.ruled(form)
                other = os.path.join(self.folder, "claude.md")
                if not os.path.exists(other):
                    self.skipTest("this volume tells letter case apart")
                hard(self.claude, self.agents)
                shape = self.shape()
                self.stale()
                self.ok("render", "--into", other)
                self.assertEqual(self.shape(), shape)
                self.assertIn("--into claude.md", self.read(self.agents))
                self.assertIn("CLAUDE.md", os.listdir(self.folder))
                self.ok("render")
                self.one_fresh_file(shape)

    def test_another_case_where_the_disk_tells_case_apart(self):
        """R12's other half: there `claude.md` is a file beside CLAUDE.md, so it is no
        CLAUDE.md, be it a hard link of it or not. The disk's answer is given by hand."""
        self.ruled("1")
        hard(self.claude, self.agents)
        other = os.path.join(self.folder, "claude.md")
        if not os.path.exists(other):
            os.link(self.claude, other)
        with mock.patch.object(render, "_case_blind", return_value=False):
            self.assertEqual(list(render.hard_names(other)), [])
            self.assertEqual(len(render.hard_names(self.claude)), 1)


class ChangedMeanwhileTest(Base):
    """R9: an AGENTS.md that another process changes while the verb writes is left as it is."""

    OTHERS = "# The other session's new text\n"

    def replaced(self):
        os.unlink(self.agents)
        self.write(self.agents, self.OTHERS)

    def deleted(self):
        os.unlink(self.agents)

    def linked(self):
        os.unlink(self.agents)
        self.write(os.path.join(self.folder, "MINE.md"), self.OTHERS)
        os.symlink("MINE.md", self.agents)

    def saved(self):
        """R11: a save in place, which keeps the device and the inode."""
        with open(self.agents, "a", encoding="utf-8") as handle:
            handle.write(self.OTHERS)

    def changes(self):
        return self.replaced, self.deleted, self.linked, self.saved

    def stands(self, change, code, out, err, tree=False):
        """AGENTS.md is what `change` left, and the verb says so once and ends as it would."""
        self.assertEqual(os.path.lexists(self.agents), change != self.deleted, out + err)
        self.assertEqual(os.path.islink(self.agents), change == self.linked)
        if change == self.saved:
            self.assertTrue(self.read(self.agents).endswith(self.OTHERS), out + err)
        elif change != self.deleted:
            self.assertEqual(self.read(self.agents), self.OTHERS)
        self.assertEqual(code, 0, out + err)
        said = [line for line in err.splitlines() if "warning" in line]
        self.assertEqual(len(said), 1, err)
        self.assertIn("AGENTS.md", said[0])
        self.assertEqual(self.temporary(), [])
        self.assertNotIn(self.OTHERS, self.read(self.claude))
        if tree:  # a tree's file in no checkout below the home folder is on no gates list
            self.assertIn("before it prints", self.read(self.claude))
            return
        self.assertIn("Generated from", self.read(self.claude))
        listed = self.read(os.path.join(self.folder, ".claude", "edit-gates")).splitlines()
        self.assertEqual((listed.count("CLAUDE.md"), listed.count("AGENTS.md")), (1, 0))

    def as_the_write_begins(self, ready, *argv):
        for change in self.changes():
            with self.subTest(argv=argv, change=change.__name__):
                ready()
                hard(self.claude, self.agents)
                ran = []

                def raced(*args, **more):
                    ran.append(change)
                    change()
                    return common.commit_texts(*args, **more)
                # a format-2 render joins its own writes to the block's, by `format2`'s writer
                with mock.patch.object(render, "commit_texts", raced), \
                        mock.patch.object(format2, "commit_texts", raced), \
                        mock.patch.object(init, "commit_texts", raced):
                    result = self.cli(*[self.claude if word == "CLAUDE.md" else word
                                        for word in argv])
                self.assertEqual(ran, [change])  # the change was made, and once
                self.stands(change, *result, tree="tree" in argv)

    def ready(self, form):
        """A ledger of format `form`, and a CLAUDE.md whose block is stale."""
        self.ruled(form)
        self.stale()

    def bare(self, form):
        """A ledger of format `form`, and a CLAUDE.md without a block."""
        self.ruled(form)
        self.write(self.claude, HAND)

    def test_render(self):
        for form in FORMATS:
            self.as_the_write_begins(lambda form=form: self.ready(form), "render")

    def test_render_into_claude_md(self):
        for form in FORMATS:
            self.as_the_write_begins(lambda form=form: self.ready(form),
                                     "render", "--into", "CLAUDE.md")

    def test_init(self):
        for form in FORMATS:
            self.as_the_write_begins(self.repo, "init", "--format", form)
            self.as_the_write_begins(lambda form=form: self.bare(form), "init")

    def test_render_scope_tree(self):
        def ready():
            self.treed()
            self.write(self.ledger, TREE_LEDGER.replace("starts a job", "prints"))
        self.as_the_write_begins(ready, "render", "--scope", "tree")

    def test_a_change_as_the_link_is_made_again(self):
        """The look is the last step before the rename, and a link that fails is no refusal
        where the name is another's by then."""
        real = os.link
        for fails in (False, True):
            for change in self.changes():
                with self.subTest(fails=fails, change=change.__name__):
                    self.ready("1")
                    hard(self.claude, self.agents)

                    def raced(source, dest, **more):
                        change()
                        if fails:
                            raise OSError(1, "no links here")
                        return real(source, dest, **more)
                    with mock.patch("os.link", raced):
                        result = self.cli("render")
                    self.stands(change, *result)


class InitTest(Base):
    """R3's `init`, with the flag and without it."""

    def test_init_agents_md_makes_no_second_write(self):
        for form, link in self.each():
            with self.subTest(format=form, link=link.__name__):
                self.repo()
                link(self.claude, self.agents)
                shape = self.shape()
                out = self.ok("init", "--agents-md", "--format", form)
                self.assertEqual(out.count("the block is loaded on every turn"), 1, out)
                self.assertTrue(self.read(self.claude).startswith(HAND))
                self.one_fresh_file(shape)

    def test_init_agents_md_beside_a_ledger_already_there(self):
        for link in LINKS:
            with self.subTest(link=link.__name__):
                self.ruled("1")
                self.write(self.claude, HAND)
                link(self.claude, self.agents)
                shape = self.shape()
                out = self.ok("init", "--agents-md")
                self.assertEqual(out.count("the block is loaded on every turn"), 1, out)
                self.one_fresh_file(shape)

    def test_init_without_the_flag_keeps_the_link(self):
        for form, link in self.each():
            with self.subTest(format=form, link=link.__name__):
                for there in (False, True):
                    self.ruled(form) if there else self.repo()
                    self.write(self.claude, HAND)
                    link(self.claude, self.agents)
                    shape = self.shape()
                    self.ok("init", *(() if there else ("--format", form)))
                    self.one_fresh_file(shape)

    def test_init_agents_md_where_the_link_s_claude_md_is_absent(self):
        for form in FORMATS:
            self.repo()
            os.remove(self.claude)
            symbolic(self.claude, self.agents)
            self.ok("init", "--agents-md", "--format", form)
            self.one_fresh_file((False, True, True))


class OtherCallersTest(Base):
    """The verbs that take the companion from `companion_agents` too."""

    def stage(self):
        text = self.read(self.ledger)
        state = format2.adrlog.fold(format2.folder_of(self.ledger))
        return [os.path.basename(path) for path, _old, _new in
                format2.stage_views(self.ledger, text, state, "accept")]

    def test_a_format_2_accept_stages_a_symbolic_link_s_file_once(self):
        for link in (symbolic, reverse, both):
            with self.subTest(link=link.__name__):
                self.ruled("2")
                link(self.claude, self.agents)
                self.stale()
                self.assertEqual(self.stage(), ["CLAUDE.md"])

    def answered(self, link):
        self.ruled("1")
        link(self.claude, self.agents)
        self.ok("new", "--title", "Pin the interpreter", "--stands", "Two versions run.",
                "--choice", "Pin one?", "--option", "Pin: Keeps one.",
                "--option", "Track: Moves on.", "--recommend", "Pin.")
        return self.ok("answer", "1", "--pick", "Pin", "--source", "sitting",
                       "--text", "One version runs.", "--area", "Build")

    def test_an_answer_rewrites_a_symbolic_link_s_file_once(self):
        for link in (symbolic, reverse, both):
            with self.subTest(link=link.__name__):
                out = self.answered(link)
                self.assertEqual(out.count("answer: rewrote the block"), 1, out)
                self.one_fresh_file(self.shape())

    def test_an_answer_leaves_no_stale_name_of_a_hard_link(self):
        self.answered(hard)
        for path in (self.claude, self.agents):
            self.assertIn("- 1 Pin the interpreter (Build)", self.read(path))
        self.ok("render", "--check")


class UserAndTreeTest(Base):
    """The same code writes a user's file and a tree's."""

    def test_a_user_s_file_keeps_its_link(self):
        for form, link in self.each():
            with self.subTest(format=form, link=link.__name__):
                self.ruled(form)
                place = os.path.join(os.environ["HOME"], "u%d" % self.made)
                os.makedirs(place)
                self.claude, self.agents = (os.path.join(place, n) for n in ("CLAUDE.md",
                                                                             "AGENTS.md"))
                self.write(self.claude, "# Mine\n\n<!-- BEGIN GENERATED: decisions -->\n"
                                        "<!-- END GENERATED: decisions -->\n")
                link(self.claude, self.agents)
                shape = self.shape()
                self.ok("render", "--into", self.claude)
                self.assertEqual(self.shape(), shape)
                self.assertIn("Generated from", self.read(self.agents))
                self.ok("render", "--into", self.claude, "--check")

    def test_a_tree_s_file_keeps_its_link(self):
        for link in LINKS:
            with self.subTest(link=link.__name__):
                self.treed()
                link(self.claude, self.agents)
                shape = self.shape()
                self.write(self.ledger, TREE_LEDGER.replace("starts a job", "prints"))
                self.ok("render", "--scope", "tree")
                self.assertEqual(self.shape(), shape)
                self.assertIn("before it prints", self.read(self.agents))
                self.ok("render", "--scope", "tree", "--check")


class UnchangedTest(Base):
    """R3's second half: green before the change too."""

    def test_a_file_of_its_own_and_a_link_to_another_file_keep_their_block(self):
        def own(claude, agents):
            shutil.copy(claude, agents)

        def other(claude, agents):
            shutil.copy(claude, os.path.join(self.folder, "OTHER.md"))
            os.symlink("OTHER.md", agents)
        for form, kind in self.each((own, other)):
            with self.subTest(format=form, link=kind.__name__):
                self.ruled(form)
                kind(self.claude, self.agents)
                shape = self.shape()
                self.assertEqual(self.cli("render", "--check")[0], 1)
                for flags in ((), ("--agents-md",)):
                    self.stale()
                    self.stale(self.agents)
                    out = self.ok("render", *flags)
                    self.assertEqual(out.count("the block is loaded on every turn"), 2, out)
                    self.assertEqual(self.shape(), shape)
                    self.assertNotIn(AGENTS_HEADER, self.read(self.claude))
                    self.assertIn(AGENTS_HEADER, self.read(self.agents))
                    self.ok("render", "--check")
                self.repo()
                kind(self.claude, self.agents)
                self.ok("init", "--agents-md", "--format", form)
                self.assertEqual(self.shape(), shape)
                self.assertIn(AGENTS_HEADER, self.read(self.agents))
                self.ok("render", "--check")

    def test_a_hand_written_agents_md_is_never_replaced(self):
        """R13: it is no name of the file written."""
        for form in FORMATS:
            for argv in (("render",), ("render", "--into", "CLAUDE.md"), ("init",)):
                with self.subTest(format=form, argv=argv):
                    self.ruled(form)
                    self.write(self.agents, "# Agents, by hand\n")
                    self.write(self.claude, HAND) if argv == ("init",) else self.stale()
                    self.ok(*[self.claude if word == "CLAUDE.md" else word for word in argv])
                    self.assertEqual(self.read(self.agents), "# Agents, by hand\n")
                    self.assertEqual(self.shape(), (False, False, False))
                    self.assertIn("Generated from", self.read(self.claude))

    def test_a_link_to_nothing_is_passed_over_and_seeded_by_the_flag(self):
        for form in FORMATS:
            self.ruled(form)
            os.symlink("nowhere.md", self.agents)
            self.ok("render", "--check")
            self.stale()
            self.ok("render")
            self.assertFalse(os.path.exists(self.agents))
            self.ok("render", "--agents-md")
            self.assertEqual(self.shape(), (False, True, False))
            self.assertIn(AGENTS_HEADER, self.read(self.agents))
            self.ok("render", "--check")


if __name__ == "__main__":
    unittest.main()
