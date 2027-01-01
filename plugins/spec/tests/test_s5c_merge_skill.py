"""Packet s5c-merge, the skill: plugin/skills/merge/SKILL.md, its frontmatter and bounds, the five
things it never does, each by its whole bullet, the rules of the batch by fixed words (one batch,
never an answer of its own, never a dropped proposal, `ready` on the person's word alone, the
revision raised once, what it does with no plain-language skill and with no AskUserQuestion), the
choices it offers against the page's table, and every command line of the skill and of
docs/spec-merge.md held against the usage lines of the tool's `cli.py`, by the check of
tests/test_s5a_convert_skill.py. A text is split on `\\n` alone.
"""

import os
import re
import subprocess
import sys
import unittest

from tests.test_s2_intake import ROOT
from tests.test_s5a_convert_skill import bullets, commands, frontmatter, problems, read
from tests.test_s5b_author_skill import run_form, spans
from tests.test_s5c_merge_choices import rows
from tests.test_s5c_merge_page import EXAMPLE, Example, edits
from tests.test_sp1_skill_tools import TOOLS as SKILL_TOOLS
from tests._timing import scaled

SKILL = os.path.join(ROOT, "plugin", "skills", "merge", "SKILL.md")
PAGE = os.path.join(ROOT, "docs", "spec-merge.md")
# row sp1 R4: the verbs the skill runs, never a writing verb it forbids
TOOLS = SKILL_TOOLS["merge"]
NEVER = ("Never answer a proposal for the person: each answer is the person's own choice and "
         "words.",
         "Never leave a proposal out of the batch: every open proposal is put, each once.",
         "Never write a line for a proposal the person left unanswered: it stays open for the "
         "next batch.",
         "Never set `status: ready` but on the person's word alone.",
         "Never run `raise`, `allocation`, `propose` or `accept`: they are the execution side's.")
ONE_BATCH = "Put every open proposal in one batch, never one at a time."
ONCE = ("For the whole batch, set `revision:` to one above the `revision` that step 1 read, the "
        "last taken in; where the file holds that number already, leave it.")
READY = "Where they say ready, set `status: ready`, run step 6's lint once more, then run"
RENDER = ("render it once through the `respeak` skill (`respeak:respeak` in a session's list of "
          "skills),")
PROFILE = "with the reader named as the product side (its audience profile `product`)"
NO_RENDER = ("Where that skill is not installed, say so once, to the person at the head of the "
             "first block, and write every block yourself: "
             "short plain sentences, the person's own words for their product, no id without its "
             "sentence.")
EVERY = ("Before you put a block to the person (the batch, the second batch that asks for words, "
         "the question of the group, the file's difference, the question on ready and the "
         "report, " + "and anything else you tell or ask the person, such as that a key has no "
         "open proposal, a warning of the lint, a question on a fix and what the intake "
         "refused), ")
STEP_8 = ("owed means the builders of the product have still to say how the product meets it",
          "the frozen copy, this revision's file kept as it is now for the product's builders to "
          "read,", "the logs, the list of the revisions taken in and the list of the proposals "
          "with their answers,")
NO_ASK = ("Where the session has no `AskUserQuestion`, print the batch as a numbered list and "
          "stop for the answers: each question numbered, its parts in step 2's order, its choices "
          "lettered `a.`, `b.`, `c.`, the recommended one first and marked `(recommended)` with "
          "its reason.")
WHATEVER = "they follow from what the proposal holds, whatever its kind:"
WARNING = ("A line `<file>:<line>: warning: <rule>: <message>` is a warning, and the last line "
           "then ends `<n> warned`: a warning does not fail the lint. Tell the person of each "
           "warning, and never reword a sentence the person took word for word to end one.")
NO_ANSWER = ("A result that holds no answer, as one that ran out of time, is no answer: the "
             "proposal stays open.")
SHAPES = (("it names an id and proposes a sentence", ("one", "a sentence")),
          ("it names no id and proposes a sentence", ("none", "a sentence")),
          ("it proposes no sentence", ("one or more", "none")),
          ("it proposes no sentence", ("none", "none")))


def flat(path=SKILL):
    return " ".join(read(path).split())


class TheFrontmatter(unittest.TestCase):
    def test_the_skill_has_its_three_keys_inside_their_bounds(self):
        fields, body = frontmatter(read(SKILL))
        self.assertEqual(sorted(fields), ["allowed-tools", "description", "name"])
        self.assertEqual(fields["name"], "merge")
        self.assertLessEqual(len(fields["description"].encode("utf-8")), 160)
        self.assertIn("product side", fields["description"])
        self.assertIn("one batch", fields["description"])
        self.assertTrue(fields["description"].endswith("; use when status lists a proposal open."))
        first = fields["description"].split()[:6]
        for name in ("author", "convert"):
            other, _body = frontmatter(read(os.path.join(ROOT, "plugin", "skills", name,
                                                         "SKILL.md")))
            self.assertNotEqual(other["description"].split()[:6], first, name)
        self.assertEqual(fields["allowed-tools"].split(", "), TOOLS)
        if body and body[-1] == "":
            body = body[:-1]
        self.assertLessEqual(len(body), 140)

    def test_the_plugins_description_bytes_are_inside_the_ceiling(self):
        p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts",
                                                         "plugin-description-bytes"),
                            os.path.join(ROOT, "plugin")], stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=scaled(30))
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
        self.assertIn(b"  skill  merge\n", p.stdout)


class TheText(unittest.TestCase):
    def test_the_skill_names_each_of_the_five_things_it_never_does(self):
        self.assertEqual(bullets(read(SKILL), "What you never do"), list(NEVER))

    def test_the_skill_holds_the_batchs_rules_by_fixed_words(self):
        text = flat()
        for words in (ONE_BATCH, ONCE, READY, RENDER, PROFILE, NO_RENDER, NO_ASK, NO_ANSWER,
                      WHATEVER, WARNING,
                      "Ask through `AskUserQuestion`: one question a proposal, its choices as "
                      "the options, the recommended one first and marked as recommended."):
            with self.subTest(words=words[:40]):
                self.assertEqual(text.count(words), 1)

    def test_every_block_put_to_the_person_is_rendered_and_the_report_says_its_words(self):
        def rendered(text):
            return text.count(EVERY + RENDER) == 1 and text.count(NO_RENDER) == 1

        text = flat()
        self.assertTrue(rendered(text))
        self.assertFalse(rendered(text.replace(EVERY, "Before you put the batch to the person, ")))
        rest = ("and anything else you tell or ask the person, such as that a key has no open "
                "proposal, a warning of the lint, a question on a fix and what the intake "
                "refused)")
        self.assertEqual(text.count(rest), 1)
        self.assertFalse(rendered(text.replace("report, " + rest, "report)")))
        for words in STEP_8:
            with self.subTest(words=words[:40]):
                self.assertEqual(text.count(words), 1)
        page = flat(PAGE)
        self.assertIn("Each block the session puts to the person (the batch, a second batch that "
                      "asks for the words a choice needs, the question of the group a new "
                      "sentence goes in, the file's difference, the question on ready and the "
                      "report, and anything else", page)
        self.assertIn("and anything else the session tells or asks the person, such as that a key "
                      "has no open proposal, a warning of the lint, a question on a fix and what "
                      "the intake refused) goes once through the suite's plain-language skill",
                      page)
        self.assertIn("the session says so once, to the person at the head of the first block, and "
                      "writes every block itself", page)

    def test_ready_comes_after_the_check_and_the_intake_after_ready(self):
        text = flat()
        ready = text.index(READY)
        self.assertLess(text.index("6. **Check.**"), ready)
        self.assertLess(ready, text.index("`agentik spec intake <file>`. It prints"))
        self.assertLess(text.index("5. **Raise the revision once.**"), text.index("6. **Check.**"))

    def test_the_skill_names_the_two_pages_and_the_heading_it_cites(self):
        text = flat()
        self.assertIn("`docs/spec-merge.md`", text)
        self.assertIn("`docs/spec-proposals.md`", text)
        self.assertIn("`docs/spec-merge.md`, \"The choices by kind\"", text)
        self.assertIn("## The choices by kind", read(PAGE).split("\n"))

    def test_the_skills_choices_are_the_tables(self):
        text = flat()
        table = dict(((ids, proposed), [c for c in cells.values()
                                        if c not in ("refused", "not offered")])
                     for _k, ids, proposed, cells in rows())
        for words, key in SHAPES:
            with self.subTest(shape=words):
                self.assertRegex(text, re.escape("- %s: %s" % (words, ", ".join(table[key])))
                                 + "[;.] ")

    def test_the_skills_steps_are_eight_and_numbered(self):
        steps = [ln for ln in read(SKILL).split("\n") if re.match(r"^\d+\. \*\*", ln)]
        self.assertEqual([s.split(".", 1)[0] for s in steps], [str(n) for n in range(1, 9)])


class TheCommandLines(unittest.TestCase):
    def test_every_command_of_the_skill_and_of_the_page_is_in_the_usage_lines(self):
        for path, least in ((SKILL, 6), (PAGE, 8)):
            with self.subTest(path=os.path.basename(path)):
                text = read(path)
                self.assertGreaterEqual(len(commands(text)), least)
                self.assertEqual(problems(text), [])

    def test_the_skill_runs_status_lint_and_intake_alone(self):
        found = commands(read(SKILL))
        self.assertEqual(set(v for v, _o, _l in found), {"status", "lint", "intake"})
        options = set(o for _v, opts, _l in found for o in opts)
        self.assertEqual(options, {"--json", "--dry-run", "--history", "--proposals"})

    def test_a_made_up_option_on_a_line_of_the_skill_fails_the_check(self):
        text = read(SKILL)
        written = "`agentik spec lint <file> --history <log> --proposals <proposals>`"
        self.assertEqual(text.count(written), 1)
        found = problems(text.replace(written, written.replace("--proposals", "--proposal")))
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith("lint has no --proposal"), found)


class TheForms(Example):
    """The skill's commands as written, their names given, over the example's checkout."""

    NAMES = dict(file="requirements/seeds.md", log="requirements/seeds/intake.jsonl",
                 proposals="requirements/seeds/proposals.jsonl", key="seeds")

    def test_the_skills_lint_passes_the_examples_draft_and_its_intake_takes_it_in(self):
        written = spans(SKILL)
        for span in ("agentik spec status <key> --json", "agentik spec intake <file> --dry-run",
                     "agentik spec lint <file> --history <log> --proposals <proposals>",
                     "agentik spec intake <file>"):
            self.assertIn(span, written)
        p = self.tool(*run_form("agentik spec intake <file> --dry-run", **self.NAMES))
        self.assertNotEqual(p.returncode, 2, p.stderr)
        self.place(edits(self.live()))
        p = self.tool(*run_form("agentik spec lint <file> --history <log> --proposals "
                                "<proposals>", **self.NAMES))
        self.assertEqual(p.returncode, 0, p.stdout)
        self.place(read(EXAMPLE))
        p = self.tool(*run_form("agentik spec intake <file>", **self.NAMES))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn(b"closed: P1 taken\nclosed: P2 taken\n", p.stdout)

    def test_the_dry_run_names_a_file_in_the_wrong_place(self):
        self.write(os.path.join(self.repo, "elsewhere", "seeds.md"), self.live())
        p = self.tool(*run_form("agentik spec intake <file> --dry-run", file="elsewhere/seeds.md"))
        self.assertEqual(p.returncode, 2)
        self.assertIn(b"requirements/seeds.md", p.stderr)


NOT_BUILT = re.compile(r"skill that puts the open proposals to a person")


class TheSurface(unittest.TestCase):
    def test_the_readme_lists_the_skill_and_the_proposals_page_links_the_page(self):
        rows_ = [ln for ln in read(os.path.join(ROOT, "README.md")).split("\n")
                 if ln.startswith("| the skill `merge` |")]
        self.assertEqual(len(rows_), 1)
        self.assertIn("[docs/spec-merge.md](docs/spec-merge.md)", rows_[0])
        text = read(os.path.join(ROOT, "docs", "spec-proposals.md"))
        self.assertEqual(text.count("](spec-merge.md)"), 1)
        self.assertNotIn("\n## Not built yet\n", text)

    def test_no_page_says_the_skill_is_not_built(self):
        paths = [os.path.join(ROOT, "README.md")]
        for name in sorted(os.listdir(os.path.join(ROOT, "docs"))):
            if name.endswith(".md"):
                paths.append(os.path.join(ROOT, "docs", name))
        for path in paths:
            with self.subTest(path=os.path.basename(path)):
                self.assertIsNone(NOT_BUILT.search(" ".join(read(path).split())))
        self.assertIsNotNone(NOT_BUILT.search("a skill that puts the open proposals to a "
                                              "person"))


class TheWarning(Example):
    def test_a_taken_sentence_that_warns_passes_the_lint_in_the_skills_words(self):
        self.assertEqual(flat().count(WARNING), 1)
        warns = "When a member takes a packet, the app shall lower that seed's count by some packets."
        p = self.tool("raise", "seeds", "--kind", "question", "--against", "R1.1", "--from",
                      "conversion", "--reason", "R1.1 does not say how many.", "--proposed", warns)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        text = edits(self.live())
        old = [ln for ln in text.split("\n") if ln.startswith("- R1.1: ")][0]
        self.place(text.replace(old, "- R1.1: " + warns, 1) + "- P3: taken\n")
        p = self.tool(*run_form("agentik spec lint <file> --history <log> --proposals "
                                "<proposals>", **TheForms.NAMES))
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
        lines = p.stdout.decode("utf-8").split("\n")[:-1]
        self.assertEqual(len(lines), 2, lines)
        self.assertRegex(lines[0], r"^requirements/seeds\.md:[0-9]+: warning: vague: ")
        self.assertTrue(lines[1].startswith("reqlint: requirements/seeds.md: ok, "), lines[1])
        self.assertTrue(lines[1].endswith(" 1 warned"), lines[1])
