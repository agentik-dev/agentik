"""Packet s5b-author, the skill: plugin/skills/author/SKILL.md, its frontmatter and bounds, the
five things it never does, each by its whole bullet, what it does with no plain-language skill
and with no AskUserQuestion, by fixed words, and every command line of the skill and of
docs/spec-author.md held against the usage lines of the tool's `cli.py`, by the check of
tests/test_s5a_convert_skill.py. A text is split on `\\n` alone.
"""

import os
import re
import subprocess
import sys
import unittest

from tests.test_s2_intake import ROOT
from tests.test_s5a_convert_skill import bullets, commands, frontmatter, problems, read
from tests.test_s5b_author_page import FINAL, Holder
from tests.test_sp1_skill_tools import TOOLS as SKILL_TOOLS
from tests._timing import scaled

SKILL = os.path.join(ROOT, "plugin", "skills", "author", "SKILL.md")
PAGE = os.path.join(ROOT, "docs", "spec-author.md")
# row sp1 R4: the verbs the skill runs, never a writing verb it forbids
TOOLS = SKILL_TOOLS["author"]
NEVER = ("Never invent a requirement the person did not state: a gap you see is asked as a "
         "question or written under `## Open questions`.",
         "Never take in a draft: the intake runs only after the person says the file is ready.",
         "Never set `status: ready` but on the person's word alone.",
         "Never edit a requirements file that exists but on the person's word.",
         "Never raise the revision number by yourself: it moves only when the person marks the "
         "file ready.")
NO_RENDER = ("Where that skill is not installed, say so once and write the questions yourself: "
             "short sentences, the person's own words for their product, no id without its "
             "sentence.")
NO_ASK = ("Where the session has no `AskUserQuestion`, print the questions as a numbered list and "
          "stop for the answers.")
PROFILE = "with the reader named as the product side (its audience profile `product`)"
RENDER = ("render it once through the `respeak` skill (`respeak:respeak` in a session's list of "
          "skills),")
KINDS = ("the same trigger with responses that cannot both hold", "two limits on one quantity "
         "that disagree", "a sentence a non-goal rules out", "a sentence stated twice in two "
         "groups", "a sentence that depends on an open question", "a response with no trigger a "
         "user can cause")


def flat(path):
    return " ".join(read(path).split())


class TheFrontmatter(unittest.TestCase):
    def test_the_skill_has_its_three_keys_inside_their_bounds(self):
        fields, body = frontmatter(read(SKILL))
        self.assertEqual(sorted(fields), ["allowed-tools", "description", "name"])
        self.assertEqual(fields["name"], "author")
        self.assertLessEqual(len(fields["description"].encode("utf-8")), 160)
        self.assertIn("product side", fields["description"])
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
        self.assertIn(b"  skill  author\n", p.stdout)


class TheText(unittest.TestCase):
    def test_the_skill_names_each_of_the_five_things_it_never_does(self):
        self.assertEqual(bullets(read(SKILL), "What you never do"), list(NEVER))

    def test_the_skill_says_what_it_does_with_no_render_and_with_no_ask(self):
        text = flat(SKILL)
        for words in (NO_RENDER, NO_ASK, PROFILE, RENDER,
                      "Ask through `AskUserQuestion`, each question with a recommended answer "
                      "where you have one."):
            with self.subTest(words=words[:40]):
                self.assertEqual(text.count(words), 1)

    def test_ready_is_set_on_the_persons_word_and_the_intake_follows_it(self):
        text = flat(SKILL)
        ready = text.index("Where they say ready, set `status: ready`.")
        self.assertLess(ready, text.index("Then run `agentik spec intake <file>`."))
        self.assertLess(text.index("Read every sentence and quality against every other"), ready)

    def test_the_skill_names_the_two_pages_and_the_six_kinds(self):
        text = flat(SKILL)
        self.assertIn("`docs/spec-author.md`", text)
        self.assertIn("`docs/requirements-1.md`", text)
        self.assertIn("`docs/spec-author.md`, \"The pass between sentences\"", text)
        self.assertIn("## The pass between sentences", read(PAGE).split("\n"))
        for kind in KINDS:
            with self.subTest(kind=kind):
                self.assertIn(kind, text)

    def test_the_skills_steps_are_seven_and_numbered(self):
        steps = [ln for ln in read(SKILL).split("\n") if re.match(r"^\d+\. \*\*", ln)]
        self.assertEqual([s.split(".", 1)[0] for s in steps], [str(n) for n in range(1, 8)])


class TheCommandLines(unittest.TestCase):
    def test_every_command_of_the_skill_and_of_the_page_is_in_the_usage_lines(self):
        for path, least in ((SKILL, 5), (PAGE, 5)):
            with self.subTest(path=os.path.basename(path)):
                text = read(path)
                self.assertGreaterEqual(len(commands(text)), least)
                self.assertEqual(problems(text), [])

    def test_the_check_reads_the_verbs_the_skill_runs(self):
        found = commands(read(SKILL))
        self.assertEqual(set(v for v, _o, _l in found), {"lint", "intake"})
        options = set(o for _v, opts, _l in found for o in opts)
        self.assertEqual(options, {"--dry-run", "--history", "--proposals"})

    def test_a_made_up_option_on_a_line_of_the_skill_fails_the_check(self):
        text = read(SKILL)
        written = "`agentik spec intake <file> --dry-run`"
        self.assertEqual(text.count(written), 1)
        found = problems(text.replace(written, written.replace("--dry-run", "--dryrun")))
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith("intake has no --dryrun"), found)


class TheSurface(unittest.TestCase):
    def test_the_readme_lists_the_skill_and_the_format_page_links_the_page(self):
        rows = [ln for ln in read(os.path.join(ROOT, "README.md")).split("\n")
                if ln.startswith("| the skill `author` |")]
        self.assertEqual(len(rows), 1)
        self.assertIn("[docs/spec-author.md](docs/spec-author.md)", rows[0])
        text = read(os.path.join(ROOT, "docs", "requirements-1.md"))
        self.assertEqual(text.count("](spec-author.md)"), 1)


def spans(path=SKILL):
    """Every code span of a text, its white space made one space."""
    return re.findall(r"`([^`]*)`", " ".join(read(path).split()))


def run_form(span, **names):
    """A command of the skill as it is written, its `<name>` parts given: the argv after
    `agentik spec`."""
    for name, value in names.items():
        span = span.replace("<%s>" % name, value)
    assert span.startswith("agentik spec "), span
    return span[len("agentik spec "):].split()


def removed_form(path=SKILL):
    """The line of `## Removed` in the skill's form of a file: (its id, its text)."""
    lines = read(path).split("\n")
    line = lines[lines.index("## Removed") + 2]
    m = re.match(r"^- (R[0-9.]+): (<[^>]+>)$", line)
    assert m, line
    return m.group(1), m.group(2)


class AChangedFile(Holder):
    LINT = "agentik spec lint <file> --history <log>"
    NAMES = dict(file="requirements/tool-loans.md", log="requirements/tool-loans/intake.jsonl")

    def test_a_dropped_sentence_is_refused_at_step_3_and_its_removed_line_passes(self):
        self.assertIn(self.LINT, spans())
        self.assertIn("\n## Removed\n", read(SKILL))
        first = read(FINAL).replace("\nstatus: draft\n", "\nstatus: ready\n", 1)
        self.place(first)
        self.assertEqual(self.tool("intake", "requirements/tool-loans.md").returncode, 0)
        dropped = [ln for ln in first.split("\n") if ln.startswith("- R1.5: ")][0]
        second = (first.replace(dropped + "\n", "", 1).replace("\nrevision: 1\n", "\nrevision: 2\n", 1)
                  .replace("\nstatus: ready\n", "\nstatus: draft\n", 1))
        self.place(second)
        p = self.tool(*run_form(self.LINT, **self.NAMES))
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertIn(b"history-missing: R1.5", p.stdout)
        form_id, form_text = removed_form()
        line = ("- %s: " % form_id).replace(form_id, "R1.5") + "the counter keeps paper cards."
        self.assertEqual(form_text[0] + form_text[-1], "<>")
        third = second + "\n## Removed\n\n" + line + "\n"
        self.place(third)
        p = self.tool(*run_form(self.LINT, **self.NAMES))
        self.assertEqual(p.returncode, 0, p.stdout)
        self.place(third.replace("\nstatus: draft\n", "\nstatus: ready\n", 1))
        p = self.tool("intake", "requirements/tool-loans.md")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn(b"removed: R1.5\n", p.stdout)
        self.assertIn(b"intake: tool-loans revision 2 taken in (last 1)", p.stdout)


class AFileInAnotherCheckout(Holder):
    """The checkout's records setting names a folder of a second checkout, the records holder."""

    def setUp(self):
        Holder.setUp(self)
        self.hq = os.path.join(self.tmp, "hq")
        os.makedirs(os.path.join(self.hq, "repos", "tool-library"))
        subprocess.run(["git", "-C", self.hq, "init", "-q"], env=self.env, check=True,
                       stdin=subprocess.DEVNULL, timeout=scaled(30))
        subprocess.run(["git", "-C", self.repo, "config", "--local", "agentik.records",
                        os.path.join(self.hq, "repos", "tool-library")], env=self.env,
                       check=True, stdin=subprocess.DEVNULL, timeout=scaled(30))

    def test_the_dry_run_names_the_holders_path_and_every_later_command_takes_it(self):
        text = flat(SKILL)
        self.assertIn("from then on that path is `<file>` in every command, with `<log>` and "
                      "`<proposals>` beside it under `<key>/`", text)
        written = spans()
        for span in ("agentik spec intake <file> --dry-run", "agentik spec lint <file>",
                     "agentik spec intake <file>", "agentik spec lint <file> --history <log>"):
            self.assertIn(span, written)
        held = os.path.join(self.hq, "requirements", "tool-loans.md")
        self.place(read(FINAL))
        p = self.tool(*run_form("agentik spec intake <file> --dry-run",
                                file="requirements/tool-loans.md"))
        self.assertEqual(p.returncode, 2)
        self.assertIn(("is %s" % held).encode(), p.stderr)
        os.remove(os.path.join(self.repo, "requirements", "tool-loans.md"))
        self.write(held, read(FINAL))
        names = dict(file=held, log=os.path.join(self.hq, "requirements", "tool-loans",
                                                 "intake.jsonl"))
        self.assertEqual(self.tool(*run_form("agentik spec lint <file>", **names)).returncode, 0)
        p = self.tool(*run_form("agentik spec intake <file> --dry-run", **names))
        self.assertEqual(p.returncode, 1)
        self.assertIn(b"the status is draft", p.stdout)
        self.write(held, read(FINAL).replace("\nstatus: draft\n", "\nstatus: ready\n", 1))
        p = self.tool(*run_form("agentik spec intake <file>", **names))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.hq, "requirements", "tool-loans",
                                                    "1.md")))
        p = self.tool(*run_form("agentik spec lint <file> --history <log>", **names))
        self.assertEqual(p.returncode, 0, p.stdout)
        for argv in (["lint", "requirements/tool-loans.md"],
                     ["intake", "requirements/tool-loans.md", "--dry-run"]):
            with self.subTest(argv=argv):
                self.assertEqual(self.tool(*argv).returncode, 2)


class TheGuesses(unittest.TestCase):
    def test_the_skill_says_the_dry_runs_exit_the_key_bound_the_priority_and_the_count(self):
        text = flat(SKILL)
        for words in ("it exits 1 where it prints `the status is draft`: that exit is expected "
                      "here", "Where it prints lint findings, the lint has not passed yet.",
                      "digits and -, 32 at most", "A line the person states with no priority is "
                      "not placed by you: ask which of `must`, `should` or `could` it is before "
                      "you write it.", "against each goal, each non-goal and each open question, "
                      "the pairs you count", "the frozen copy, this revision's file kept as it "
                      "is now", "the intake log, the list of the revisions taken in"):
            with self.subTest(words=words[:40]):
                self.assertEqual(text.count(words), 1)
