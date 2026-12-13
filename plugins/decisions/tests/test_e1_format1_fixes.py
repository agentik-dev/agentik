"""e1 (design/packets/e1-format1-fixes.md): c2's two fixes reach a format-1 ledger, and
`render`'s refusal over a CLAUDE.md with no markers names a step that runs on both formats.
R1 (n199): a format-1 block's commands quote a path that needs it, `~/` outside the quotes.
R2 (n203): `render` writes a format-1 repo's absent CLAUDE.md holding the block alone, and
`--check` names `render`. R3 (c2 N5): the `init` that `render` names adds the block to a
format-2 repo's CLAUDE.md that holds no markers, as it does on format 1. Format-2 repos are
test_d47's fixture, format-1 ledgers the sectioned sample; the project is the made-up spool
daemon `spoold`."""

import os
import re
import shlex

from decisions import render
from tests.test_c2_block_and_tree import OLD, SHOW, TARGET, Base, git
from tests.test_dc1_init import snapshot

HAND = "# spoold\n\nThe spool is drained by hand on the first of the month.\n"


class R1FormatOneQuotes(Base):
    """R1: each path in a format-1 block's commands is one shell word."""

    def rendered(self, folder, name=TARGET):
        ledger = self.format_one(folder)
        target = self.marked(self.home("notes", name))
        self.ok("render", "--ledger", ledger, "--into", target)
        return ledger, target, self.lines(target)

    def test_r1_the_command_runs(self):
        # at the pin the space splits the path in two and the command exits 2
        ledger, target, lines = self.rendered(self.home("my work", "spoold"))
        command = lines[0].split(" by `")[1].split("`;")[0]
        words = [os.path.expanduser(word) for word in shlex.split(command)]
        self.assertEqual(self.run_cli(*(words[2:] + ["--check"]))[0], 0, command)
        self.assertEqual(words, ["agentik", "decisions", "render", "--ledger", ledger,
                                 "--into", target])
        word = "~/'my work/spoold/DECISIONS.md'"
        self.assertEqual(lines[0], OLD % (
            "~/my work/spoold/DECISIONS.md",
            "agentik decisions render --ledger %s --into ~/notes/CLAUDE.md" % word))
        self.assertIn("The other entries in force, one line each; " + SHOW % (
            " --ledger " + word), lines)
        show = shlex.split(SHOW.split("`")[1] % (" --ledger " + word))
        self.assertEqual([os.path.expanduser(w) for w in show][4:], ["--ledger", ledger])

    def test_r1_a_metacharacter_and_outside_home(self):
        ledger, target, lines = self.rendered(self.home("jobs&logs", "spoold"))
        self.assertIn("--ledger ~/'jobs&logs/spoold/DECISIONS.md' --into", lines[0])
        ledger, target, lines = self.rendered(os.path.join(self.tmp, "my work", "spoold"),
                                              "other.md")
        self.assertIn("--ledger %s --into ~/notes/other.md`" % shlex.quote(ledger), lines[0])
        # a plain path prints as at the pin
        ledger, target, lines = self.rendered(self.home("work", "spoold"))
        self.assertEqual(lines[0], OLD % (
            "~/work/spoold/DECISIONS.md", "agentik decisions render --ledger "
            "~/work/spoold/DECISIONS.md --into ~/notes/CLAUDE.md"))

    def test_r1_an_into_beside(self):
        ledger = self.format_one(self.home("work", "spoold"))
        target = self.marked(self.home("work", "spoold", "my notes.md"))
        self.ok("render", "--ledger", ledger, "--into", target)
        line = self.lines(target)[0]
        self.assertIn("by `agentik decisions render --into 'my notes.md'`;", line)
        git(os.path.dirname(ledger), "init", "-q")
        os.chdir(os.path.dirname(ledger))
        command = shlex.split(line.split(" by `")[1].split("`;")[0])
        self.assertEqual(self.run_cli(*(command[2:] + ["--check"]))[0], 0, line)


class R2FormatOneNoClaude(Base):
    """R2: a format-1 repo with no CLAUDE.md: `render` writes it holding the block alone."""

    def repo_one(self, folder=None):
        repo = folder or self.home("work", "spoold")
        self.format_one(repo)
        git(repo, "init", "-q")
        os.chdir(repo)
        return repo

    def test_r2_render_writes_it(self):
        repo = self.repo_one()
        code, out, err = self.run_cli("render")
        self.assertEqual(code, 0, out + err)
        text = self.read(os.path.join(repo, TARGET))
        self.assertTrue(text.startswith(render.BEGIN + "\n"), text)
        self.assertTrue(text.endswith(render.END + "\n"), text)
        self.assertEqual(text.count(render.BEGIN), 1)
        self.assertTrue(out.startswith("render: wrote CLAUDE.md: 0 B to %d B, +%d B; the block "
                                       "is loaded on every turn\n" % ((len(text.encode()),) * 2)),
                        out)
        self.assertNotIn("init", out + err)
        self.assertEqual(self.run_cli("render"), (0, "render: CLAUDE.md is fresh\n", ""))
        self.assertEqual(self.run_cli("render", "--check")[0], 0)
        # init names no render beside a block render rewrites itself (format-1 init names none)
        code, out, err = self.run_cli("init")
        self.assertEqual((code, out), (2, ""), err)
        self.assertIn("init: a ledger is already at %s; nothing written\n"
                      % os.path.join(os.path.realpath(repo), "DECISIONS.md"), err)
        self.assertNotIn("decisions render", err)

    def test_r2_check_names_render(self):
        repo = self.repo_one()
        before = snapshot(self.tmp)
        code, out, err = self.run_cli("render", "--check")
        self.assertEqual(code, 1, out + err)
        self.assertTrue(out.startswith("render: CLAUDE.md is absent; `agentik decisions render` "
                                       "writes it holding the block alone\n"), out)
        self.assertNotIn("init", out + err)
        self.assertEqual(snapshot(self.tmp), before)
        self.assertFalse(os.path.lexists(os.path.join(repo, TARGET)))

    def test_r2_the_render_init_names_runs(self):
        # r1 B1, ADR 8.1's warrant: at the pin `init --format 2` beside a format-1 ledger with
        # no CLAUDE.md names `render`, and that `render` exits 2 writing nothing
        repo = self.repo_one()
        code, out, err = self.run_cli("init", "--format", "2")
        self.assertEqual((code, out), (2, ""), err)
        found = re.search(r"; `([^`]*)` writes its block", err)
        self.assertIsNotNone(found, err)
        self.assertEqual(found.group(1), "agentik decisions render")
        code, out, err = self.run_cli(*shlex.split(found.group(1))[2:])
        self.assertEqual(code, 0, out + err)
        self.assertTrue(self.read(os.path.join(repo, TARGET)).startswith(render.BEGIN))

    def test_r2_check_with_a_ledger_named_and_its_command_runs(self):
        repo = self.repo_one(self.home("my work", "spoold"))
        os.chdir(self.tmp)
        named = "~/my work/spoold/DECISIONS.md"
        code, out, err = self.run_cli("render", "--check", "--ledger", named)
        self.assertEqual(code, 1, out + err)
        found = re.search(r"; `([^`]*)` writes it holding the block alone\n", out)
        self.assertIsNotNone(found, out)
        self.assertEqual(found.group(1), "agentik decisions render --ledger "
                                         "'~/my work/spoold/DECISIONS.md'")  # r1 B2: as at the pin
        command = [os.path.expanduser(word) for word in shlex.split(found.group(1))]
        self.assertEqual(self.run_cli(*command[2:])[0], 0)
        self.assertTrue(self.read(os.path.join(repo, TARGET)).startswith(render.BEGIN))


class R3NoMarkers(Base):
    """R3: a CLAUDE.md beside its ledger that holds no markers: `render` names `init`, and
    that `init` adds the block under the file's own lines on both formats."""
    # c3 R1: a decision is prose, so the fixture is the prose form
    PROSE = True

    def named_step(self, argv):
        code, out, err = self.run_cli(*argv)
        self.assertEqual(code, 2, out + err)
        found = re.search(r"; `([^`]*)` adds it\n", err)
        self.assertIsNotNone(found, err)
        command = [os.path.expanduser(word) for word in shlex.split(found.group(1))]
        self.assertEqual(command[:3], ["agentik", "decisions", "init"])
        return command

    def test_r3_format_two_init_adds_the_block(self):
        repo = self.repo()
        claude = os.path.join(repo, TARGET)
        self.write(claude, HAND)
        command = self.named_step(["render"])
        self.assertEqual(command, ["agentik", "decisions", "init"])
        before = self.read(os.path.join(repo, "DECISIONS.md"))
        code, out, err = self.run_cli(*command[2:])
        self.assertEqual(code, 0, out + err)
        text = self.read(claude)
        self.assertTrue(text.startswith(HAND + "\n" + render.BEGIN + "\n"), text)
        self.assertTrue(text.endswith(render.END + "\n"), text)
        self.assertEqual(self.read(os.path.join(repo, "DECISIONS.md")), before)
        lines = out.splitlines()
        self.assertEqual(lines[0], "init: DECISIONS.md is already there; it stays as it is")
        self.assertTrue(lines[1].startswith("init: wrote CLAUDE.md: 0 B to "), out)
        self.assertIn("init: next, `agentik decisions propose --title T --area A` writes a "
                      "draft ADR, and `agentik decisions accept N --source S` records it and "
                      "reaches CLAUDE.md", lines)
        self.assertEqual(lines[-1], "init: a repo's secret or hygiene scan may flag these "
                                    "written files: CLAUDE.md")
        self.assertIn("render: CLAUDE.md is fresh\n", self.ok("render"))
        self.assertEqual(self.read(claude), text)
        # the block there, init refuses as at the pin and names render
        code, out, err = self.run_cli("init", "--format", "2")
        self.assertEqual((code, out), (2, ""), err)
        self.assertIn("; `agentik decisions render` writes its block", err)

    def test_r3_format_two_a_ledger_named_and_init_format_2(self):
        repo = self.repo(folder=self.home("my work"))
        claude = os.path.join(repo, TARGET)
        os.chdir(self.tmp)
        named = "~/my work/spoold/DECISIONS.md"
        for argv in (["init", "--ledger", named], ["init", "--format", "2", "--ledger", named]):
            with self.subTest(argv=argv):
                self.write(claude, HAND)
                if argv[1] == "--ledger":
                    command = self.named_step(["render", "--ledger", named])
                    self.assertEqual(command[3:], ["--ledger", os.path.expanduser(named)])
                    self.assertIn("; `agentik decisions init --ledger ~/'my work/spoold/"
                                  "DECISIONS.md'` adds it\n", self.run_cli(
                                      "render", "--ledger", named)[2])
                code, out, err = self.run_cli(*argv)
                self.assertEqual(code, 0, out + err)
                self.assertTrue(self.read(claude).startswith(HAND + "\n" + render.BEGIN),
                                self.read(claude))
                self.assertIn("render: ~/my work/spoold/CLAUDE.md is fresh\n",
                              self.ok("render", "--ledger", named))

    def test_r3_format_one_tilde_as_at_the_pin(self):
        # r1 B2 (ADR 8.1): a format-1 refusal and --check line quote a named `~/` ledger as at
        # the pin, and the step they name runs, since `where` expands the `~`
        one = self.home("my work", "spoold")
        self.format_one(one)
        claude = os.path.join(one, TARGET)
        self.write(claude, HAND)
        os.chdir(self.tmp)
        named = "~/my work/spoold/DECISIONS.md"
        step = "`agentik decisions init --ledger '~/my work/spoold/DECISIONS.md'` adds it"
        code, out, err = self.run_cli("render", "--ledger", named)
        self.assertEqual(code, 2, out + err)
        self.assertIn("render: ~/my work/spoold/CLAUDE.md holds no generated block, and render "
                      "only rewrites a block that is there; nothing written; %s\n" % step, err)
        code, out, err = self.run_cli("render", "--check", "--ledger", named)
        self.assertEqual(code, 1, out + err)
        self.assertTrue(out.startswith("render: ~/my work/spoold/CLAUDE.md holds no generated "
                                       "block; %s\n" % step), out)
        command = shlex.split(step.split("`")[1])
        self.assertEqual(self.run_cli(*command[2:])[0], 0)
        self.assertTrue(self.read(claude).startswith(HAND + "\n" + render.BEGIN))

    def test_r3_init_format_1_refuses_as_at_the_pin(self):
        # r1 N2: `--format 1` beside a format-2 ledger writes nothing, exit 2, as at the pin
        repo = self.repo()
        self.write(os.path.join(repo, TARGET), HAND)
        before = snapshot(self.tmp)
        code, out, err = self.run_cli("init", "--format", "1")
        self.assertEqual((code, out), (2, ""), err)
        self.assertIn("format 2 is not read by", err)
        self.assertEqual(snapshot(self.tmp), before)

    def test_r3_agents_md_refused(self):
        # r1 N3: `--agents-md` on that path names the flag, exit 2, nothing written
        repo = self.repo(folder=self.home("my work"))
        claude = os.path.join(repo, TARGET)
        self.write(claude, HAND)
        os.chdir(self.tmp)
        named = "~/my work/spoold/DECISIONS.md"
        for argv in (["init", "--agents-md", "--ledger", named],
                     ["init", "--format", "2", "--agents-md", "--ledger", named]):
            with self.subTest(argv=argv):
                before = snapshot(self.tmp)
                code, out, err = self.run_cli(*argv)
                self.assertEqual((code, out), (2, ""), err)
                self.assertIn("init: --agents-md seeds no AGENTS.md beside a format-2 ledger "
                              "that is already there; nothing written; `agentik decisions init "
                              "--ledger ~/'my work/spoold/DECISIONS.md'` adds the block to "
                              "~/my work/spoold/CLAUDE.md\n", err)
                self.assertEqual(snapshot(self.tmp), before)
        command = shlex.split("agentik decisions init --ledger ~/'my work/spoold/DECISIONS.md'")
        self.assertEqual(self.run_cli(*command[2:])[0], 0)
        self.assertTrue(self.read(claude).startswith(HAND + "\n" + render.BEGIN))
        self.assertFalse(os.path.lexists(os.path.join(repo, "AGENTS.md")))

    def test_r3_both_formats_and_the_refusals(self):
        # format 1: the named init adds the block, as at the pin
        one = self.home("work", "one")
        self.format_one(one)
        git(one, "init", "-q")
        os.chdir(one)
        self.write(os.path.join(one, TARGET), HAND)
        self.assertEqual(self.run_cli(*self.named_step(["render"])[2:])[0], 0)
        self.assertEqual(self.run_cli("render"), (0, "render: CLAUDE.md is fresh\n", ""))
        # format 2: a ledger the lint refuses writes nothing, and says why on stdout
        repo = self.repo()
        self.write(os.path.join(repo, TARGET), HAND)
        os.remove(os.path.join(self.decisions, "log.jsonl"))
        self.write(os.path.join(self.decisions, "log.jsonl"), "not json\n")
        before = snapshot(self.tmp)
        code, out, err = self.run_cli("init")
        self.assertEqual(code, 1, out + err)
        self.assertTrue(out, err)
        self.assertEqual(snapshot(self.tmp), before)
