"""Packet s5d-spec, the skill: plugin/skills/spec/SKILL.md, how a builder or a reviewer reads and
cites a statement. Its frontmatter and bounds; the things it never does, each by its whole
bullet; the tags word for word against the table of docs/spec-proof.md; every command line held
against the usage lines of the tool's `cli.py` by the check of tests/test_s5a_convert_skill.py,
each a verb that writes nothing, one command to a code span; each page and heading it names; and
each command line run once in a temp git checkout with a store, its output held against what the
skill says of it. The four skills' descriptions together: none shares its first six words with
another. A text is split on `\\n` alone.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.test_s2_intake import ROOT
from tests.test_s5a_convert_skill import COMMAND, bullets, commands, frontmatter, problems, read
from tests.test_sp1_skill_tools import TOOLS as SKILL_TOOLS
from tests import states_fixture
from tests._timing import scaled

SKILL = os.path.join(ROOT, "plugin", "skills", "spec", "SKILL.md")
SKILLS = ("convert", "author", "merge", "spec")
# row sp1 R4: the verbs the skill runs, never a writing verb it forbids
TOOLS = SKILL_TOOLS["spec"]
NEVER = ("A test cites a statement and never a requirement's id.",
         "Never edit `SPEC.md`: it is generated from the records in `spec/`.",
         "Never write a proposal, never reword a statement and never edit a requirements file: "
         "tell your coordinator, who raises the proposal.",
         "Never run a command of the tool but the forms this page gives, with your own ids, area, "
         "key and file: each of them writes nothing.")
DISAGREE = ("stop that part of the work and tell your coordinator: the statement's id or the "
            "requirement's id, what the code does, and why. The coordinator raises the proposal "
            "to the product side")
PROVEN = "What is proven, and what a requirement waits for"
LINT = ("`agentik spec trace --lint` checks each tag in the forms above, under the names the "
        "store's front matter sets, one `path:line: sentence` a problem, exit 1 on a problem: a "
        "tag that cites no statement is one. A tag under any other name, such as `@Spec-2.1`, "
        "`@spec2.1`, a bare `@R1.2` or `@spec-2.1` where `SPEC.md` renames the tag, is passed "
        "over in silence, so the lint's silence does not show that a citation is read: after you "
        "write a tag, run `agentik spec trace` and see the test's `path:line` under the "
        "statement it cites.")
TRACE = ("each removed statement but a reworded or unbuilt one, as `replaced` or `retired by "
         "spec record N`, with its reversing tests;",
         "each stale test, one that cites a statement since replaced or retired: where your task "
         "covers the statement that replaced it, make the test prove that statement and cite it, "
         "and otherwise name the test to your coordinator and change nothing.",
         "A citation of a reworded statement stands for the statement in force at the end of its "
         "rewordings, not for the next one alone.")
MILESTONE = ("`@milestone-M` puts the test in milestone M, one the log has opened, else the lint "
             "names the tag: `agentik spec log` prints the log's events, each milestone it opened "
             "among them, and where none is the one for your test, ask your coordinator for M;")
DISAGREEMENT = (
    "Where the code does otherwise than a statement in force, where a statement or a requirement "
    "cannot be met as worded, or where code has behaviour that no statement names, " + DISAGREE +
    " (`docs/spec-proposals.md`, \"The five kinds\"). Until it answers, change neither the code "
    "nor a test to settle which of them is right; a reviewer reports the disagreement as a "
    "finding.")
READS = {"log", "trace", "status", "statements", "render"}
WRITES = ("intake", "allocation", "raise", "propose", "accept", "reject", "adopt", "milestone",
          "install-cli")
CITED = re.compile(r"`docs/([a-z0-9-]+\.md)`, \"([^\"]+)\"")
SPAN = re.compile(r"`([^`]*)`")


def flat(path=SKILL):
    return " ".join(read(path).split())


def description(name):
    fields, _body = frontmatter(read(os.path.join(ROOT, "plugin", "skills", name, "SKILL.md")))
    return fields["description"]


def command_spans():
    """Each code span of the skill that holds a command of the tool, as written."""
    return [s for s in SPAN.findall(flat()) if COMMAND.search(s)]


class TheFrontmatter(unittest.TestCase):
    def test_the_skill_has_its_three_keys_inside_their_bounds(self):
        fields, body = frontmatter(read(SKILL))
        self.assertEqual(sorted(fields), ["allowed-tools", "description", "name"])
        self.assertEqual(fields["name"], "spec")
        self.assertLessEqual(len(fields["description"].encode("utf-8")), 160)
        self.assertIn("; use when building or reviewing code", fields["description"])
        self.assertEqual(fields["allowed-tools"].split(", "), TOOLS)
        if body and body[-1] == "":
            body = body[:-1]
        self.assertLessEqual(len(body), 60)

    def test_the_plugins_description_bytes_are_inside_the_ceiling(self):
        p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts",
                                                         "plugin-description-bytes"),
                            os.path.join(ROOT, "plugin")], stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=scaled(30))
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
        for name in SKILLS:
            self.assertIn(("  skill  %s\n" % name).encode(), p.stdout)


class TheFourDescriptions(unittest.TestCase):
    def test_no_two_share_their_first_six_words_and_each_says_when(self):
        self.assertEqual(sorted(os.listdir(os.path.join(ROOT, "plugin", "skills"))),
                         sorted(SKILLS))
        firsts = {}
        for name in SKILLS:
            text = description(name)
            with self.subTest(skill=name):
                self.assertLessEqual(len(text.encode("utf-8")), 160)
                self.assertIn("; use ", text)
                first = tuple(text.split()[:6])
                self.assertNotIn(first, firsts, firsts.get(first))
                firsts[first] = name


class TheText(unittest.TestCase):
    def test_the_skill_names_each_thing_it_never_does(self):
        self.assertEqual(bullets(read(SKILL), "What you never do"), list(NEVER))

    def test_a_disagreement_goes_to_the_coordinator_who_raises_the_proposal(self):
        self.assertIn(DISAGREE, flat())
        self.assertIn("\n## Where the code and a statement disagree\n", read(SKILL))

    def test_the_disagreement_paragraph_is_held_whole(self):
        text = read(SKILL).split("\n## Where the code and a statement disagree\n", 1)[1]
        self.assertEqual(" ".join(text.split("\n## ", 1)[0].split()), DISAGREEMENT)

    def test_the_tags_and_their_keys_are_the_proof_pages_word_for_word(self):
        page = read(os.path.join(ROOT, "docs", "spec-proof.md")).split("\n")
        start = page.index("## The tags and the keys that rename them")
        rows = []
        for line in page[start + 1:]:
            if line.startswith("## "):
                break
            if line.startswith("| `"):
                rows.append(line)
        tags = [t for row in rows for t in SPAN.findall(row.split(" | ")[0])]
        keys = [SPAN.findall(row)[-1] for row in rows]
        self.assertEqual(len(tags), 7)
        self.assertEqual(keys, ["tag-adr", "tag-reverses", "tag-milestone", "tag-pending",
                                "tag-manual"])
        text = flat()
        for name in tags + keys:
            with self.subTest(name=name):
                self.assertIn("`%s`" % name, text)
        self.assertIn("by a tag on its feature, rule, scenario or examples table", text)
        self.assertIn("Those are all the tags.", text)

    def test_the_lint_bullet_says_what_the_lint_passes_over_and_what_to_run_after(self):
        self.assertIn(LINT, bullets(read(SKILL), PROVEN))

    def test_the_trace_bullet_says_what_it_prints_and_what_a_stale_test_gets(self):
        found = [b for b in bullets(read(SKILL), PROVEN) if b.startswith("`agentik spec trace` ")]
        self.assertEqual(len(found), 1, found)
        for sentence in TRACE:
            with self.subTest(sentence=sentence):
                self.assertIn(sentence, found[0])

    def test_a_milestone_tag_names_one_the_log_opened_and_the_skill_never_opens_one(self):
        found = [b for b in bullets(read(SKILL), "How a test cites a statement")
                 if b.startswith("`@milestone-M` ")]
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith(MILESTONE), found[0])
        self.assertNotIn("milestone open", flat())

    def test_each_page_and_heading_the_skill_names_is_there(self):
        text = flat()
        cited = CITED.findall(text)
        self.assertEqual(sorted(set(n for n, _h in cited)),
                         ["spec-proof.md", "spec-proposals.md", "spec-status.md", "spec-store.md"])
        for name, heading in cited:
            with self.subTest(page=name, heading=heading):
                lines = read(os.path.join(ROOT, "docs", name)).split("\n")
                self.assertTrue({"## " + heading, "### " + heading} & set(lines))
        for name in re.findall(r"`docs/([^`]+)`", text):
            self.assertTrue(os.path.isfile(os.path.join(ROOT, "docs", name)), name)

    def test_the_skill_has_no_em_dash(self):
        self.assertNotIn("\u2014", read(SKILL))


class TheCommandLines(unittest.TestCase):
    def test_every_command_of_the_skill_is_in_the_usage_lines(self):
        text = read(SKILL)
        self.assertGreaterEqual(len(commands(text)), 10)
        self.assertEqual(problems(text), [])

    def test_a_made_up_option_fails_the_check(self):
        text = read(SKILL)
        self.assertEqual(text.count("`agentik spec trace --lint`"), 1)
        found = problems(text.replace("`agentik spec trace --lint`", "`agentik spec trace --lnt`"))
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith("trace has no --lnt"), found)

    def test_the_skill_runs_only_verbs_that_write_nothing(self):
        found = commands(read(SKILL))
        self.assertEqual(set(v for v, _o, _l in found), READS)
        for verb, options, line in found:
            with self.subTest(line=line):
                if verb == "render":
                    self.assertEqual(options, ["--check"])
                self.assertNotIn("--write", options)
        self.assertNotIn("--write", read(SKILL))
        for span in SPAN.findall(flat()):
            for verb in WRITES:
                with self.subTest(span=span, verb=verb):
                    self.assertFalse(span == verb or span.startswith(verb + " "))
                    self.assertNotIn("spec " + verb, span)

    def test_one_command_to_a_code_span_and_no_fenced_block(self):
        spans = command_spans()
        self.assertGreaterEqual(len(spans), 10)
        for span in spans:
            with self.subTest(span=span):
                self.assertEqual(len(COMMAND.findall(span)), 1)
                self.assertTrue(span.startswith("agentik spec "))
        self.assertNotIn("```", read(SKILL))


FEATURE = """Feature: Diagnostics

  @spec-2.1
  Scenario: A dump over the admin socket
    When an administrator requests a dump
    Then the reply holds the dump

  @spec-1.1
  Scenario: The first wording
    When an administrator requests a dump
    Then the reply holds the dump

  @spec-1.2
  Scenario: The cut
    When a dump is long
    Then it is cut

  @spec-7.1
  Scenario: No such record
    When nothing
    Then nothing
"""
# A well-formed tag beside a mistyped one, `@Spec-2.2`, which no line of the lint names.
TYPO = """Feature: Typo

  @spec-2.1
  Scenario: A dump
    When an administrator requests a dump
    Then the reply holds the dump

  @Spec-2.2
  Scenario: A log
    When a dump is made
    Then it is logged
"""
# A citation of 1.1, which 2.1 rewords and 3.1 rewords again.
FIRST = """Feature: First wording

  @spec-1.1
  Scenario: A dump over the admin socket
    When an administrator requests a dump
    Then the reply holds the dump
"""
# A test of milestone %d, which the fixture's log opens for 1 alone.
MILESTONED = """@milestone-%d
Feature: Diagnostics

  @spec-2.1
  Scenario: A dump over the admin socket
    When an administrator requests a dump
    Then the reply holds the dump
"""
REPORT = [{"uri": "features/diag.feature", "name": "Diagnostics", "keyword": "Feature",
           "elements": [{"type": "scenario", "line": 4, "name": "A dump over the admin socket",
                         "keyword": "Scenario",
                         "steps": [{"keyword": "Then ", "name": "the reply holds the dump",
                                    "line": 6, "result": {"status": "passed", "duration": 1}}]}]}]
# Each command line of the skill: its exit, and lines its output holds.
EXPECTED = {
    "agentik spec statements --json": (0, ['"id": "2.1"', '"area": "Transport"', '"record": 2']),
    "agentik spec statements --json --all": (0, ['"removed": [', '"kind": "rewords"']),
    "agentik spec log": (0, ["accept spec record 2 Bounded: adds 2.1, 2.2; removes 1.1, 1.2",
                             "milestone-open 1 Diagnostics"]),
    "agentik spec log --area Transport": (0, ["accept spec record 1 Dumps: adds 1.1, 1.2",
                                              "accept spec record 2 Bounded: adds 2.1, 2.2; "
                                              "removes 1.1, 1.2"]),
    "agentik spec log 2.1": (0, ["accept spec record 2 Bounded: adds 2.1, 2.2; removes 1.1, 1.2"]),
    "agentik spec log 2": (0, ["accept spec record 2 Bounded: adds 2.1, 2.2; removes 1.1, 1.2"]),
    "agentik spec render --check": (0, []),
    "agentik spec trace": (0, ["2.1   cited   features/diag.feature:4, :9", "2.2   uncited",
                               "1.2   retired by spec record 2",
                               "stale: features/diag.feature:14 cites 1.2"]),
    "agentik spec trace --lint": (1, ["features/diag.feature:19: The tag `@spec-7.1`"]),
    "agentik spec trace --results report.json": (0, ["2.1   proven   features/diag.feature:4, :9"]),
    "agentik spec status bakery": (0, ["| R1.1 | owed |"]),
}


class TheCommandsRun(unittest.TestCase):
    """Each command line of the skill, run once in a temp git checkout with a store, a test
    folder and a requirements key, with a temp home and the user's git configuration off."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="spec-s5d-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = {"HOME": os.path.join(self.tmp, "home"), "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": os.devnull, "AGENTIK_SPEC_DATE": "2026-12-01",
                    "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                    "GIT_AUTHOR_NAME": "A Builder", "GIT_AUTHOR_EMAIL": "builder",
                    "GIT_COMMITTER_NAME": "A Builder",
                    "GIT_COMMITTER_EMAIL": "builder"}
        os.makedirs(self.env["HOME"])
        self.repo = os.path.join(self.tmp, "shop")
        os.makedirs(os.path.join(self.repo, "requirements"))
        os.makedirs(os.path.join(self.repo, "features"))
        self.git("init", "-q", "-b", "main")

    def git(self, *argv):
        subprocess.run(["git", "-C", self.repo] + list(argv), env=self.env, check=True,
                       capture_output=True, timeout=scaled(30))

    def run_cli(self, argv):
        return subprocess.run([states_fixture.LAUNCHER] + list(argv), cwd=self.repo,
                              env=self.env, capture_output=True, timeout=scaled(60))

    def ok(self, *argv):
        p = self.run_cli(argv)
        self.assertEqual(p.returncode, 0, p.stderr)

    def write(self, rel, text):
        with open(os.path.join(self.repo, rel), "w", encoding="utf-8") as fh:
            fh.write(text)

    def store(self):
        """Records 1 and 2 accepted and committed: 2.1 rewords 1.1, 1.2 is retired."""
        self.write("requirements/bakery.md", states_fixture.text(1))
        self.ok("intake", "requirements/bakery.md")
        self.ok("propose", "--title", "Dumps", "--area", "Transport",
                "--statement", "`spoold` MUST answer `Diag.Dump` on `admin.sock`.",
                "--statement", "`spoold` SHOULD cut a dump at `dump_max`.")
        self.git("add", "requirements", "spec", "SPEC.md", ".gitattributes")
        self.git("commit", "-qm", "one")
        self.ok("accept", "1", "--source", "the owner")
        self.ok("propose", "--title", "Bounded", "--area", "Transport", "--statement",
                "`spoold` MUST answer `Diag.Dump` on `admin.sock` alone. (rewords 1.1)",
                "--statement", "`spoold` MAY log a dump in `dump.log`.", "--retires", "1.2")
        self.write("features/diag.feature", FEATURE)
        self.write("report.json", json.dumps(REPORT))
        self.git("add", "spec", "SPEC.md", "features", "report.json")
        self.git("commit", "-qm", "two")
        self.ok("accept", "2", "--source", "the owner")
        self.ok("milestone", "open", "1", "--title", "Diagnostics")
        self.git("add", "spec", "SPEC.md", ".claude")
        self.git("commit", "-qm", "three")

    def test_each_command_line_of_the_skill_gives_what_the_skill_says(self):
        self.store()
        # Each command line once, but `agentik spec trace`: its own bullet and the lint's name it.
        self.assertEqual(sorted(command_spans()), sorted(list(EXPECTED) + ["agentik spec trace"]))
        for span in sorted(EXPECTED):
            code, lines = EXPECTED[span]
            with self.subTest(command=span):
                p = self.run_cli(span[len("agentik spec "):].split())
                self.assertEqual(p.returncode, code, p.stderr)
                out = p.stdout.decode("utf-8").split("\n")
                for line in lines:
                    self.assertTrue(any(line in got for got in out), (line, out))
                if not lines:
                    self.assertEqual((p.stdout, p.stderr), (b"", b""))
        self.assertEqual(subprocess.run(["git", "-C", self.repo, "status", "--porcelain"],
                                        env=self.env, capture_output=True,
                                        timeout=scaled(30)).stdout, b"")

    def test_a_mistyped_tag_is_passed_over_by_the_lint_and_trace_reads_it_uncited(self):
        self.store()
        os.remove(os.path.join(self.repo, "features", "diag.feature"))
        self.write("features/typo.feature", TYPO)
        p = self.run_cli(["trace", "--lint"])
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, b"", b""))
        p = self.run_cli(["trace"])
        self.assertEqual(p.returncode, 0, p.stderr)
        out = p.stdout.decode("utf-8").split("\n")
        self.assertIn("2.1   cited   features/typo.feature:4", out)
        self.assertIn("2.2   uncited", out)

    def test_a_citation_of_a_statement_reworded_twice_stands_for_the_one_in_force(self):
        self.store()
        self.ok("propose", "--title", "Alone", "--area", "Transport", "--statement",
                "`spoold` MUST answer `Diag.Dump` on `admin.sock` only. (rewords 2.1)")
        self.git("add", "spec", "SPEC.md")
        self.git("commit", "-qm", "four")
        self.ok("accept", "3", "--source", "the owner")
        os.remove(os.path.join(self.repo, "features", "diag.feature"))
        self.write("features/first.feature", FIRST)
        p = self.run_cli(["trace"])
        self.assertEqual(p.returncode, 0, p.stderr)
        out = p.stdout.decode("utf-8").split("\n")
        self.assertIn("3.1   cited   features/first.feature:4", out)
        self.assertIn("1.2   retired by spec record 2; no reversing test", out)
        for removed in ("1.1", "2.1"):
            with self.subTest(reworded=removed):
                self.assertEqual([ln for ln in out if removed in ln], [])

    def test_the_lint_refuses_a_milestone_the_log_has_not_opened(self):
        self.store()
        os.remove(os.path.join(self.repo, "features", "diag.feature"))
        for milestone, code in ((1, 0), (2, 1)):
            with self.subTest(milestone=milestone):
                self.write("features/m.feature", MILESTONED % milestone)
                p = self.run_cli(["trace", "--lint"])
                self.assertEqual(p.returncode, code, (p.stdout, p.stderr))
                lines = [] if code == 0 else [
                    "features/m.feature:5: @milestone-2 names no milestone the log opens"]
                self.assertEqual(p.stdout.decode("utf-8").split("\n")[:-1], lines)


class TheSurface(unittest.TestCase):
    def test_the_readme_lists_the_skill(self):
        rows = [ln for ln in read(os.path.join(ROOT, "README.md")).split("\n")
                if ln.startswith("| the skill `spec` |")]
        self.assertEqual(len(rows), 1)
        self.assertIn("SPEC.md", rows[0])
