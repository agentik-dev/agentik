"""d59 (design/packets/d59-preferences-capture.md): the skill `/decisions:preferences`, which
builds a first preferences file (r1), and the plugin's five skills (r1_plugin). The fixture
is d56's: a temp home whose `.claude/CLAUDE.md` names a format-2 ledger, the parent folder's
`CLAUDE.md` naming a second one, and under it the temp git repo of the made-up print daemon
`spoold`. Each `agentik decisions ...` line of the page runs there as `python -m decisions`."""

import os
import re
import shlex
import unittest

from decisions import preferences
from tests.test_d45_format_guard import snapshot
from tests.test_d48_format2_writes import git
from tests.test_d53_format2_questions import Fixture as Questions
from tests.test_d56_preferences_hierarchy import Fixture

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(ROOT, "plugin", "skills")
PAGE = os.path.join(SKILLS, "preferences", "SKILL.md")
README_SOURCE = os.path.join(ROOT, "design", "readme", "source.md")
FIVE = ["ask", "audit-claude-md", "decisions", "instruct", "preferences"]
ADD = 'agentik decisions prefer add --section S --title T --text X --source "survey item N"'
# R1: each command line the page names, in the page's order, and the exit it gives there
LINES = [("agentik decisions prefs", 0), ("agentik decisions prefs --axes", 0),
         (ADD + " --preview", 0), (ADD, 0), ("agentik decisions prefs --lint", 0)]
OPTIONS = ["`Keep (Recommended)`", "`Reword`", "`Too strong`", "`Drop`"]
ENDS = "state the tool's sentence to the person and end the session."
# R1: the page's five parts in order, and in each part's own text the sentences that carry
# R1's rules
RULES = {
    "Before": [
        "The session does this and nothing else.",
        "On a format-1 ledger both exit 2: " + ENDS],
    "1. Read what exists": [
        "Read, in order of how deliberate each is:",
        "Only a choice between alternatives counts;",
        "A candidate you infer needs two occurrences, in different sessions and in different "
        "weeks.",
        "Word it at the narrowest scope its occurrences support, and take an occurrence against "
        "it as its yielding case.",
        "Order the candidates by their count of occurrences, never by your own confidence, and "
        "keep at most eight.",
        "An axis that a candidate or a preference in force already answers leaves the survey."],
    "2. The survey": [
        "Ask one item per axis left, at most 12, four items to an `AskUserQuestion` call.",
        "Each item is a concrete situation in this project,",
        "then `It depends on` last,",
        "No survey option is marked as recommended.",
        "No item asks for agreement with a sentence, or about a value in the abstract.",
        "The last call holds four items: the reason behind two of the answers, and two axes "
        "asked again in another situation.",
        "An axis answered differently the second time is written with that difference as its "
        "yielding case, or left out."],
    "3. Draft and confirm once": [
        "Draft one paragraph per axis with a stable answer and one per candidate, grouped in "
        "three to five sections.",
        "so that a refusal or a warning is met before the person sees the draft.",
        "Show the person the whole draft, four paragraphs to an `AskUserQuestion` call, each "
        "with the options `Keep (Recommended)`, `Reword`, `Too strong` and `Drop`, in that "
        "order."],
    "Write": [
        "For each paragraph kept or reworded, run `%s`." % ADD,
        "Then run `agentik decisions prefs --lint` and `agentik decisions prefs`.",
        "State to the person each `prefer:` line the tool printed and each paragraph left out, "
        "and end the session."],
}
# step 3's four outcomes, in OPTIONS' order, and what each writes
OUTCOMES = ["the paragraph is written as drafted.",
            "the paragraph is written in the person's wording.",
            "no preference is written; the paragraph becomes a line of "
            "`preferences/candidates.md`, with the date.",
            "nothing is written."]


def read(path):
    with open(path, encoding="utf-8", newline="") as handle:
        return handle.read()


def front_matter(text):
    """The front matter's `key: value` lines of a skill page, as a dict."""
    lines = text.splitlines()
    end = lines.index("---", 1)
    return dict(line.split(": ", 1) for line in lines[1:end] if ": " in line)


def flat(text):
    """`text` with each run of white space made one space."""
    return " ".join(text.split())


def parts(text):
    """Each `## ` part of a page, by its heading, as written."""
    pieces = re.split(r"(?m)^## (.+)\n", text)
    return dict(zip(pieces[1::2], pieces[2::2]))


def source(number):
    """Step 1's source `number`, as one line."""
    body = parts(read(PAGE))["1. Read what exists"]
    found = dict(re.findall(r"(?m)^(\d)\. (.+(?:\n   .+)*)", body))
    return flat(found[str(number)])


def command_lines(text):
    """Each `agentik decisions ...` code span of `text`, once, in the order of the page."""
    found = []
    for span in re.findall(r"`(agentik decisions [^`]*)`", text):
        if span not in found:
            found.append(span)
    return found


class Page(unittest.TestCase):

    def test_r1_front_matter(self):
        front = front_matter(read(PAGE))
        self.assertEqual(front["name"], "preferences")
        self.assertEqual(front["disable-model-invocation"], "true")
        self.assertEqual(front["allowed-tools"],
                         "Bash(agentik decisions *), Bash(agentik-decisions *), AskUserQuestion")
        description = front["description"]
        # one sentence: one full stop, at its end, and no other mark that ends or joins one
        self.assertTrue(description.endswith("."), description)
        self.assertEqual(re.findall(r"[.!?;:]", description), ["."], description)

    def test_r1_size_and_names(self):
        with open(PAGE, "rb") as handle:
            raw = handle.read()
        self.assertLessEqual(len(raw), 6144)
        text = raw.decode("utf-8")
        for needed in ("`agentik decisions prefs --axes`", "prefer add", "--preview",
                       '--source "survey item N"', "`It depends on`",
                       "`preferences/candidates.md`", "`AskUserQuestion`"):
            self.assertIn(needed, text, needed)
        self.assertIn("prefer add --section S --title T --text X --source \"survey item N\" "
                      "--preview", text)
        places = [text.find(option) for option in OPTIONS]
        self.assertNotIn(-1, places, places)
        self.assertEqual(places, sorted(places))
        self.assertEqual(text.count("(Recommended)"), 1)

    def test_r1_the_five_parts_in_order(self):
        found = parts(read(PAGE))
        self.assertEqual(list(found), list(RULES))
        for head, sentences in RULES.items():
            for sentence in sentences:
                with self.subTest(part=head, sentence=sentence):
                    self.assertIn(sentence, flat(found[head]))

    def test_r1_the_survey_marks_no_option_and_ends_on_it_depends(self):
        survey = flat(parts(read(PAGE))["2. The survey"])
        self.assertEqual(survey.lower().count("recommend"), 1, survey)
        self.assertEqual(survey.count("`It depends on`"), 1, survey)

    def test_r1_four_outcomes_each_with_what_it_writes(self):
        draft = parts(read(PAGE))["3. Draft and confirm once"]
        self.assertEqual(flat(draft).lower().count("recommend"), 1, draft)
        bullets = [flat(b) for b in re.findall(r"(?m)^- (.+(?:\n  .+)*)", draft)]
        self.assertEqual([b.split(":")[0] for b in bullets], [o.strip("`") .replace(
            " (Recommended)", "") for o in OPTIONS], bullets)
        for bullet, writes in zip(bullets, OUTCOMES):
            with self.subTest(bullet=bullet):
                self.assertIn(writes, bullet)

    def test_r1_the_page_names_these_command_lines(self):
        self.assertEqual(command_lines(read(PAGE)), [line for line, _ in LINES])


    def test_n3_the_draft_stays_inside_the_tool_bound(self):
        found = parts(read(PAGE))
        self.assertEqual(preferences.COUNT, 15)
        self.assertIn("The draft holds at most %d paragraphs, the count past which the tool "
                      "warns; with more, leave out the candidates with the fewest occurrences, "
                      "and name them at the end." % preferences.COUNT,
                      flat(found["3. Draft and confirm once"]))
        self.assertIn("When `prefs --lint` prints a warning, state it to the person.",
                      flat(found["Write"]))


    def test_n4_the_one_file_edit_is_asked_for(self):
        text = read(PAGE)
        self.assertEqual(front_matter(text)["allowed-tools"],
                         "Bash(agentik decisions *), Bash(agentik-decisions *), AskUserQuestion")
        draft = parts(text)["3. Draft and confirm once"]
        strong = [flat(b) for b in re.findall(r"(?m)^- (Too strong: .+(?:\n  .+)*)", draft)]
        self.assertEqual(len(strong), 1, draft)
        self.assertIn("`preferences/candidates.md`, with the date. That line is the session's "
                      "one file edit, and the person is asked to allow it.", strong[0])


    def test_n6_wording(self):
        text = read(PAGE)
        self.assertNotIn("steer", text)
        self.assertIn("since a recommendation would bias the answer", flat(text))
        description = front_matter(text)["description"]
        self.assertIn("who started this skill", description)
        self.assertNotIn("command", description)
        found = [p for p in read(README_SOURCE).split("\n\n") if p.startswith("First capture: ")]
        self.assertEqual(len(found), 1, found)
        self.assertIn(" then runs a survey ", found[0])
        self.assertNotIn("puts a survey", found[0])
        self.assertLessEqual(len(found[0].encode("utf-8")), 600)


class Lines(Fixture):
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_n5_a_paragraph_has_the_preview_checklist_parts",
             "test_r1_every_command_line_runs_as_written",
             "test_r1_the_add_prints_a_prefer_line",)

    def run_line(self, line):
        argv = shlex.split(line)
        self.assertEqual(argv[:2], ["agentik", "decisions"], line)
        return self.run_cli(*argv[2:])

    def test_r1_every_command_line_runs_as_written(self):
        self.made()
        exits = dict(LINES)
        for line in command_lines(read(PAGE)):
            exit_code = exits[line]
            with self.subTest(line=line):
                before = (snapshot(self.tmp), snapshot(self.home))
                code, out, err = self.run_line(line)
                self.assertEqual(code, exit_code, out + err)
                if line != ADD:
                    # the reads and the preview write nothing
                    self.assertEqual((snapshot(self.tmp), snapshot(self.home)), before, line)
        # the add issued P3 under section S, and the last line the page names lists it
        code, out, err = self.run_line("agentik decisions prefs")
        self.assertEqual(code, 0, err)
        self.assertIn("P3 T (S)\nX\n", out)
        self.assertIn(out.index("P3 T (S)"), range(out.index("repo: "), len(out)), out)

    def test_r1_the_add_prints_a_prefer_line(self):
        self.made()
        text = read(PAGE)
        self.assertIn("each `prefer:` line the tool printed", " ".join(text.split()))
        code, out, err = self.run_line(ADD)
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith("prefer: P3 add, "), out)

    def test_r1_a_format1_ledger_ends_it(self):
        repo = os.path.join(self.tmp, "one")
        os.makedirs(repo)
        git(repo, "init", "-q", "-b", "main")
        os.chdir(repo)
        self.ok("init")
        self.assertIn("On a format-1 ledger both exit 2: " + ENDS,
                      flat(parts(read(PAGE))["Before"]))
        for line in ("agentik decisions prefs", "agentik decisions prefs --axes"):
            with self.subTest(line=line):
                said = self.refused(repo, *shlex.split(line)[2:])
                self.assertIn("this one is format 1", said)

    def test_n5_a_folder_with_no_ledger_ends_it(self):
        bare = os.path.join(self.tmp, "bare")
        os.makedirs(bare)
        git(bare, "init", "-q", "-b", "main")
        os.chdir(bare)
        self.assertIn("A folder with no ledger also exits 2 and ends the session the same way.",
                      flat(parts(read(PAGE))["Before"]))
        for line in ("agentik decisions prefs", "agentik decisions prefs --axes"):
            with self.subTest(line=line):
                said = self.refused(bare, *shlex.split(line)[2:])
                self.assertIn("no ledger at", said)

    def test_n5_a_paragraph_has_the_preview_checklist_parts(self):
        self.made()
        code, out, err = self.run_line(ADD + " --preview")
        self.assertEqual(code, 0, out + err)
        self.assertIn("\n  3. where it applies\n", out)
        draft = flat(parts(read(PAGE))["3. Draft and confirm once"])
        self.assertIn('A paragraph names the choice, what it wins "even over", the reason, where '
                      "it applies, and its yielding case.", draft)
        self.assertIn("Nothing inferred is written before the person confirms it.", draft)


class Sources(Questions):
    """Step 1's sources, where a format-2 ledger keeps them: d53's question 4 on `spoold`,
    whose recommended option is `Admin socket`."""

class FirstCapture(Questions):
    """The usual start: a format-2 repo made by `init --format 2`, with no preference in the
    user's, the tree's or the repo's file."""

    def test_n2_the_lines_run_with_no_preference_yet(self):
        text = read(PAGE)
        self.assertIn("With no preference yet, `prefs` says so and exits 0;",
                      flat(parts(text)["Before"]))
        self.repo(drafts={})
        home = os.environ["HOME"]
        lines = command_lines(text)
        self.assertEqual(lines, [line for line, _ in LINES])
        for line in lines:
            with self.subTest(line=line):
                before = (snapshot(self.tmp), snapshot(home))
                code, out, err = self.run_cli(*shlex.split(line)[2:])
                self.assertEqual(code, 0, out + err)
                if line == ADD:
                    self.assertTrue(out.startswith("prefer: P1 add, "), out)
                    continue
                # the reads and the preview write no file
                self.assertEqual((snapshot(self.tmp), snapshot(home)), before, line)
                if line == "agentik decisions prefs":
                    self.assertEqual(out, "prefs: no preferences beside this ledger\n")


class Plugin(unittest.TestCase):

    def test_r1_plugin_five_skills(self):
        self.assertEqual(sorted(os.listdir(SKILLS)), FIVE)

    def test_r1_plugin_two_disable_model_invocation(self):
        found = sorted(name for name in os.listdir(SKILLS)
                       if front_matter(read(os.path.join(SKILLS, name, "SKILL.md")))
                       .get("disable-model-invocation") == "true")
        self.assertEqual(found, ["audit-claude-md", "preferences"])


if __name__ == "__main__":
    unittest.main()
