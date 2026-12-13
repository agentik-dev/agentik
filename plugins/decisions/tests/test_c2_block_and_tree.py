"""c2 (design/packets/c2-block-and-tree.md): the block's commands quote a path that needs it
(R1, n199), `render` writes the CLAUDE.md a repo lacks (R2, n203), a tree's file from a
format-2 ledger names that ledger in its propose command (R3, n269), d68's `ThisRepo` runs
the interpreter that runs it (R4, n270), and the instruct skill names the last code span of
the `Generated from` line (R5, n271). Format-2 repos are test_d47's fixture, format-1
ledgers the sectioned sample; the project is the made-up spool daemon `spoold`."""

import argparse
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

from decisions import render, tree
from tests.hermetic import SAMPLE
from tests.test_d47_format2_reads import ADR3, ADR9, PROSE3, PROSE9, in_prose
from tests.test_d47_format2_reads import Base as D47Base

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugin")
TARGET = render.TARGET
MARKED = "%s\n%s\n" % (render.BEGIN, render.END)
FIRST = ("Generated from `%s` by `%s`; change a rule with `%s`, never by editing this block "
         "or `%s`.")
OLD = ("Generated from `%s` by `%s`; edit the ledger and rerun it, never this block.")
SHOW = "`agentik decisions show N%s` reads one."
SCOPE = "agentik decisions render --scope tree"


def inside(text):
    return text.split(render.BEGIN + "\n")[1].split(render.END)[0].splitlines()


def git(folder, *argv):
    subprocess.run(["git", "-C", folder, "-c", "user.name=t", "-c", "user.email="] + list(argv),
                   check=True, capture_output=True)


class Base(D47Base):

    def home(self, *parts):
        return os.path.join(os.environ["HOME"], *parts)

    def format_one(self, folder):
        """A format-1 ledger, the sectioned sample, in `folder`; its path."""
        os.makedirs(folder, exist_ok=True)
        ledger = os.path.join(folder, "DECISIONS.md")
        with open(SAMPLE, encoding="utf-8") as handle:
            self.write(ledger, handle.read())
        return ledger

    def marked(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.write(path, MARKED)
        return path

    def lines(self, path):
        return inside(self.read(path))


class R1Block(Base):
    """R1: on a format-2 ledger each path in the block's commands is one shell word; c2 r1
    B1 (ADR 1.2): a format-1 block prints as at the pin."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r1_a_metacharacter",
             "test_r1_a_tilde_inside_a_word",
             "test_r1_an_into_beside",
             "test_r1_format_two",
             "test_r1_outside_home",
             "test_r1_the_command_runs",)

    def rendered(self, folder):
        ledger = self.format_one(folder)
        target = self.marked(self.home("notes", TARGET))
        self.ok("render", "--ledger", ledger, "--into", target)
        return ledger, target, self.lines(target)

    def rendered_two(self, folder):
        """A format-2 repo at `folder`, its block rendered into ~/notes/CLAUDE.md."""
        repo = self.repo(name=os.path.basename(folder), folder=os.path.dirname(folder))
        ledger = os.path.join(repo, "DECISIONS.md")
        target = self.marked(self.home("notes", TARGET))
        self.ok("render", "--ledger", ledger, "--into", target)
        return ledger, target, self.lines(target)

    def test_r1_the_command_runs(self):
        ledger, target, lines = self.rendered_two(self.home("my work", "spoold"))
        command = lines[0].split(" by `")[1].split("`;")[0]
        words = [os.path.expanduser(word) for word in shlex.split(command)]
        self.assertEqual(words, ["agentik", "decisions", "render", "--ledger", ledger,
                                 "--into", target])
        self.ok(*(words[2:] + ["--check"]))

    def test_r1_a_metacharacter(self):
        ledger, target, lines = self.rendered_two(self.home("jobs&logs", "spoold"))
        self.assertIn("--ledger ~/'jobs&logs/spoold/DECISIONS.md' --into", lines[0])

    def test_r1_outside_home(self):
        ledger, target, lines = self.rendered_two(os.path.join(self.tmp, "my work", "spoold"))
        self.assertIn("--ledger %s --into" % shlex.quote(ledger), lines[0])
        self.assertIn("'", lines[0])

    def test_r1_an_into_beside(self):
        repo = self.repo(folder=self.home("work"))
        target = self.marked(os.path.join(repo, "my notes.md"))
        self.ok("render", "--into", target)
        self.assertIn("by `agentik decisions render --into 'my notes.md'`;",
                      self.lines(target)[0])

    def test_r1_format_two(self):
        repo = self.repo(folder=self.home("my work"))
        target = self.marked(self.home("notes", TARGET))
        self.ok("render", "--ledger", os.path.join(repo, "DECISIONS.md"), "--into", target)
        word = "~/'my work/spoold/DECISIONS.md'"
        lines = self.lines(target)
        self.assertEqual(lines[0], FIRST % (
            "~/my work/spoold/decisions/",
            "agentik decisions render --ledger %s --into ~/notes/CLAUDE.md" % word,
            "agentik decisions propose --ledger %s" % word, "~/my work/spoold/DECISIONS.md"))
        self.assertTrue(any(line.endswith(SHOW % (" --ledger " + word)) for line in lines),
                        lines)

    def test_r1_format_one_as_at_the_pin(self):
        # c2 r1 B1: a space, a metacharacter, a path outside the home; e1 R1 (n199, ADR 8.1)
        # quotes them on format 1 too
        for folder in (self.home("my work", "spoold"), self.home("jobs&logs", "spoold"),
                       os.path.join(self.tmp, "my work", "spoold")):
            with self.subTest(folder=folder):
                ledger, target, lines = self.rendered(folder)
                source = render.tilde(ledger)
                self.assertEqual(lines[0], OLD % (
                    source, "agentik decisions render --ledger %s --into ~/notes/CLAUDE.md"
                    % tree.shell_word(source)))
                self.assertIn("The other entries in force, one line each; " + SHOW % (
                    " --ledger " + tree.shell_word(source)), lines)
                self.assertIn("'", "\n".join(lines))

    def test_r1_format_one_an_into_beside(self):
        ledger = self.format_one(self.home("work", "spoold"))
        target = self.marked(self.home("work", "spoold", "my notes.md"))
        self.ok("render", "--ledger", ledger, "--into", target)
        self.assertIn("by `agentik decisions render --into 'my notes.md'`;",
                      self.lines(target)[0])  # e1 R1

    def test_r1_a_plain_path_unchanged(self):
        ledger, target, lines = self.rendered(self.home("work", "spoold"))
        self.assertEqual(lines[0], OLD % (
            "~/work/spoold/DECISIONS.md", "agentik decisions render --ledger "
            "~/work/spoold/DECISIONS.md --into ~/notes/CLAUDE.md"))

    def test_r1_a_tilde_inside_a_word(self):
        # c2 r1 N1: a `~` no shell expands, the only odd character, stays bare
        ledger, target, lines = self.rendered_two(self.home("work", "a~b"))
        self.assertIn("--ledger ~/work/a~b/DECISIONS.md --into ~/notes/CLAUDE.md", lines[0])
        for path, word in (("~/work/a~b", "~/work/a~b"), ("/srv/a~b/c~", "/srv/a~b/c~"),
                           ("~/~b", "~/~b"), ("~b/x", "'~b/x'"), ("a=~b", "'a=~b'"),
                           ("a:~b", "'a:~b'"), ("~/a b~", "~/'a b~'"), ("~/a", "~/a")):
            with self.subTest(path=path):
                self.assertEqual(tree.shell_word(path), word)


class R2NoClaude(Base):
    """R2: `render` writes a CLAUDE.md that holds the block alone where a format-2 repo has
    none; c2 r1 B1: a format-1 repo's is refused as at the pin."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r2_a_ledger_named_with_a_tilde",
             "test_r2_check_names_render",
             "test_r2_check_with_a_ledger_named",
             "test_r2_format_two_writes_it",
             "test_r2_init_names_render",
             "test_r2_init_on_a_dangling_link",)

    def said(self, out, err):
        self.assertNotIn("init", out + err)

    def test_r2_format_two_writes_it(self):
        repo = self.repo()
        os.remove(os.path.join(repo, TARGET))
        code, out, err = self.run_cli("render")
        self.assertEqual(code, 0, out + err)
        text = self.read(os.path.join(repo, TARGET))
        self.assertTrue(text.startswith(render.BEGIN + "\n"), text)
        self.assertTrue(text.endswith(render.END + "\n"), text)
        self.assertEqual(text.count(render.BEGIN), 1)
        self.assertIn("render: wrote CLAUDE.md: 0 B to %d B" % len(text.encode()), out)
        self.said(out, err)
        self.assertEqual(self.run_cli("render", "--check")[0], 0)

    def test_r2_format_one_as_at_the_pin(self):
        # c2 r1 B1 (ADR 1.2) refused it; e1 R2 (n203, ADR 8.1) writes it on format 1 too
        repo = self.home("work", "spoold")
        self.format_one(repo)
        git(repo, "init", "-q")
        os.chdir(repo)
        code, out, err = self.run_cli("render")
        self.assertEqual(code, 0, out + err)
        self.said(out, err)
        self.assertTrue(self.read(os.path.join(repo, TARGET)).startswith(render.BEGIN))

    def test_r2_check_names_render(self):
        repo = self.repo()
        os.remove(os.path.join(repo, TARGET))
        code, out, err = self.run_cli("render", "--check")
        self.assertEqual(code, 1, out + err)
        self.assertIn("render: CLAUDE.md is absent; `agentik decisions render` writes it "
                      "holding the block alone\n", out)
        self.said(out, err)
        self.assertFalse(os.path.lexists(os.path.join(repo, TARGET)))

    def test_r2_check_with_a_ledger_named(self):
        repo = self.repo(folder=self.home("my work"))
        os.remove(os.path.join(repo, TARGET))
        ledger = os.path.join(repo, "DECISIONS.md")
        code, out, err = self.run_cli("render", "--check", "--ledger", ledger)
        self.assertEqual(code, 1, out + err)
        self.assertIn("`agentik decisions render --ledger %s` writes it" % shlex.quote(ledger),
                      out)
        self.said(out, err)

    def test_r2_a_ledger_named_with_a_tilde(self):
        # c2 r1 N2: the hints keep a named ledger's leading `~/` outside the quotes
        repo = self.repo(folder=self.home("work"))
        os.remove(os.path.join(repo, TARGET))
        named = "~/work/spoold/DECISIONS.md"
        code, out, err = self.run_cli("render", "--check", "--ledger", named)
        self.assertEqual(code, 1, out + err)
        self.assertIn("; `agentik decisions render --ledger %s` writes it holding the block "
                      "alone\n" % named, out)
        code, out, err = self.run_cli("init", "--format", "2", "--ledger", named)
        self.assertEqual(code, 2, out + err)
        self.assertIn("; `agentik decisions render --ledger %s` writes its block" % named, err)

    def test_r2_format_one_check_as_at_the_pin(self):
        # c2 r1 B1: --check on a format-1 ledger named init; e1 R2 names render
        ledger = self.format_one(self.home("my work", "spoold"))
        code, out, err = self.run_cli("render", "--check", "--ledger", ledger)
        self.assertEqual(code, 1, out + err)
        self.assertTrue(out.startswith(
            "render: %s is absent; `agentik decisions render --ledger %s` writes it holding "
            "the block alone\n" % (
                render.display(os.path.join(os.path.dirname(ledger), TARGET)),
                shlex.quote(ledger))), out)

    def test_r2_init_names_render(self):
        repo = self.repo()
        os.remove(os.path.join(repo, TARGET))
        code, out, err = self.run_cli("init", "--format", "2")
        self.assertEqual((code, out), (2, ""), err)
        self.assertIn("init: a ledger is already at %s; nothing written; `agentik decisions "
                      "render` writes its block" % os.path.join(repo, "DECISIONS.md"), err)

    def test_r2_init_on_a_dangling_link(self):
        # c2 r1 B2: CLAUDE.md a link to nothing; e5 R3 (n281): render and init refuse alike,
        # naming the link and its missing target, and neither names the other
        repo = self.repo()
        os.remove(os.path.join(repo, TARGET))
        os.symlink(os.path.join(self.tmp, "gone.md"), os.path.join(repo, TARGET))
        link = ("CLAUDE.md is a link to %s, which is not there; remove the link or create its "
                "target; nothing written" % os.path.join(self.tmp, "gone.md"))
        code, out, err = self.run_cli("render")
        self.assertEqual(code, 2, out + err)
        self.assertIn("render: " + link, " ".join(err.split()))
        self.assertNotIn("agentik decisions init", err)
        code, out, err = self.run_cli("init", "--format", "2")
        self.assertEqual((code, out), (2, ""), err)
        self.assertIn("init: " + link, " ".join(err.split()))
        self.assertNotIn("render", err)
        self.assertFalse(os.path.exists(os.path.join(repo, TARGET)))


class R3TreeFile(Base):
    """R3: a tree's file from a format-2 ledger names that ledger in its propose command."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r3_a_space",
             "test_r3_from_a_worktree_the_main_checkout",
             "test_r3_names_the_ledger",)

    def tree_repo(self, suite):
        folder = self.home(suite)
        os.makedirs(folder)
        three, nine = (PROSE3, PROSE9) if in_prose(self) else (ADR3, ADR9)
        tree_adr = nine.replace("area: Transport", "area: Every session of the tree")
        self.assertNotEqual(tree_adr, nine)
        repo = self.repo("suite-hq", folder=folder, adrs=[(3, three), (9, tree_adr)])
        return folder, repo

    def first(self, folder):
        return inside(self.read(os.path.join(folder, TARGET)))[0]

    def test_r3_names_the_ledger(self):
        folder, repo = self.tree_repo("suite")
        self.ok("render", "--scope", "tree")
        self.assertEqual(self.first(folder), "<!-- %s -->" % FIRST % (
            "suite-hq/decisions/", SCOPE,
            "agentik decisions propose --ledger ~/suite/suite-hq/DECISIONS.md",
            "suite-hq/DECISIONS.md"))

    def test_r3_a_space(self):
        folder, repo = self.tree_repo("my suite")
        self.ok("render", "--scope", "tree")
        self.assertIn("`agentik decisions propose --ledger ~/'my suite/suite-hq/DECISIONS.md'`",
                      self.first(folder))

    def test_r3_from_a_worktree_the_main_checkout(self):
        folder, repo = self.tree_repo("suite")
        git(repo, "add", "DECISIONS.md", "CLAUDE.md", "decisions")
        git(repo, "commit", "-q", "-m", "the ledger")
        row = os.path.join(repo, ".claude", "worktrees", "row")
        git(repo, "worktree", "add", "-q", row, "-b", "row")
        self.ok("render", "--scope", "tree", "--ledger", os.path.join(row, "DECISIONS.md"))
        self.assertIn("`agentik decisions propose --ledger ~/suite/suite-hq/DECISIONS.md`",
                      self.first(folder))


class R4ThisRepo(unittest.TestCase):
    """R4: d68's `ThisRepo` passes with only /usr/bin and /bin on PATH."""

    def test_r4_a_bare_path(self):
        home = tempfile.mkdtemp(prefix="decisions-c2-")
        self.addCleanup(shutil.rmtree, home, True)
        env = {"HOME": home, "XDG_STATE_HOME": os.path.join(home, "state"),
               "XDG_CONFIG_HOME": os.path.join(home, "config"), "PATH": "/usr/bin:/bin",
               "PYTHONPATH": os.pathsep.join([os.path.join(PLUGIN, "lib"), ROOT])}
        found = subprocess.run(
            [sys.executable, "-m", "unittest", "tests.test_d68_block_lead.ThisRepo"],
            cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            universal_newlines=True)
        self.assertEqual(found.returncode, 0, found.stdout + found.stderr)


class R5Skill(unittest.TestCase):
    """R5: the instruct skill finds the Mac's ledger in the last code span."""

    def test_r5_the_last_code_span(self):
        with open(os.path.join(PLUGIN, "skills", "instruct", "SKILL.md"),
                  encoding="utf-8") as handle:
            text = handle.read()
        mac = " ".join(text.split("- The Mac's:")[1].split("- The tree's:")[0].split())
        for word in ("last code span", "`Generated from`", "`decisions/`"):
            self.assertIn(word, mac)


class HelpLine(unittest.TestCase):
    """c2 r1 N3: render's help line holds on both formats and names no `init`."""

    def test_n3_render_help(self):
        from decisions import cli
        verbs = [action for action in cli.build_parser()._actions
                 if isinstance(action, argparse._SubParsersAction)][0]
        said = {choice.dest: choice.help for choice in verbs._choices_actions}
        self.assertEqual(said["render"], "the lint, then the block rewritten in a CLAUDE.md")


if __name__ == "__main__":
    unittest.main()
