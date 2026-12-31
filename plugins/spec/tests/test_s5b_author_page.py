"""Packet s5b-author, the page: docs/spec-author.md, its example files, the table of the six
kinds of the pass between sentences, and its worked example run as it is written.

Every lint and intake runs in a temp git checkout with a temp home and the user's git
configuration switched off. A text is split on `\\n` alone.
"""

import os
import re
import subprocess
import unittest

from tests.test_s2_intake import LAUNCHER, ROOT, Temp
from tests._timing import scaled

PAGE = os.path.join(ROOT, "docs", "spec-author.md")
EXAMPLES = os.path.join(ROOT, "docs", "examples")
FINAL = os.path.join(EXAMPLES, "tool-loans.md")
PLANTED = os.path.join(EXAMPLES, "tool-loans-contradiction.md")
KINDS = ("the same trigger, with responses that cannot both hold",
         "two limits on one quantity that disagree",
         "a sentence a non-goal rules out",
         "a sentence stated twice in two groups",
         "a sentence that depends on an open question",
         "a response with no trigger a user can cause")
ITEM = re.compile(r"^(G|N|Q|\?|R)([1-9][0-9]*)(?:\.([1-9][0-9]*))?(?: \(([^)]*)\))?: ")
FRONT = ("---\nformat: requirements/1\nkey: alone\ntitle: One line alone\nrevision: 1\n"
         "status: draft\n---\n\n## Problem\n\nOne line of a table, linted alone.\n")


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def section(heading, path=PAGE):
    """The lines of the `## heading` section, up to the next `## ` heading outside a fenced
    block."""
    lines = read(path).split("\n")
    found, fenced = [], False
    for line in lines[lines.index("## " + heading) + 1:]:
        if line.startswith("```"):
            fenced = not fenced
        elif not fenced and line.startswith("## "):
            break
        found.append(line)
    return found


def table(heading, path=PAGE):
    """The rows of the first table of a section, each a list of its cells, a cell's
    backticks dropped where it is one code span."""
    rows = [ln for ln in section(heading, path) if ln.startswith("| ")]
    out = []
    for row in rows[1:]:
        cells = [c.strip() for c in row.strip("|").split(" | ")]
        out.append([c[1:-1] if c[:1] == c[-1:] == "`" and c.count("`") == 2 else c
                    for c in cells])
    return out


def blocks(heading, path=PAGE):
    """The fenced blocks of a section, each a list of its lines."""
    found, current = [], None
    for line in section(heading, path):
        if line.startswith("```"):
            if current is None:
                current = []
            else:
                found.append(current)
                current = None
        elif current is not None:
            current.append(line)
    return found


def alone(line):
    """A requirements file that holds one line of the table in its section, and what that
    line needs to stand: a group for a sentence, and each id an open question names."""
    m = ITEM.match(line)
    if m is None:
        raise AssertionError(line)
    kind, n, named = m.group(1, 2, 4)
    groups = {}
    if kind == "R":
        groups.setdefault(n, []).append("- " + line)
    for ref in (named or "").split(", "):
        if ref:
            g, k = ref[1:].split(".")
            groups.setdefault(g, []).append("- R%s.%s: The app shall keep a list of tools." % (g, k))
    if not groups:
        groups["99"] = ["- R99.1: The app shall keep a list of tools."]
    parts = [FRONT]
    if kind == "G":
        parts.append("\n## Goals\n\n- %s\n" % line)
    if kind == "N":
        parts.append("\n## Non-goals\n\n- %s\n" % line)
    parts.append("\n## Requirements\n")
    for g, items in sorted(groups.items()):
        parts.append("\n### R%s: A group\nPriority: must\n\n%s\n" % (g, "\n".join(items)))
    if kind == "Q":
        parts.append("\n## Qualities\n\n- %s\n" % line)
    if kind == "?":
        parts.append("\n## Open questions\n\n- %s\n" % line)
    return "".join(parts)


def unstated(text, rows):
    """The lines of a requirements file under `## Goals`, `## Non-goals`, `## Requirements`,
    `## Qualities`, `## Open questions` and `## Removed`, but a heading, a `Priority:` line and a
    blank one, that no row of the words table holds as its line: a line the person's words do
    not give."""
    written, found, inside = set(line for _w, line in rows), [], False
    for line in text.split("\n"):
        if line.startswith("## "):
            inside = line[3:] in ("Goals", "Non-goals", "Requirements", "Qualities",
                                  "Open questions", "Removed")
        elif inside and line.strip() and not line.startswith(("### ", "Priority: ")):
            if line not in written:
                found.append(line)
    return found


class Holder(Temp):
    """A temp git checkout, the records holder, and runs of the tool in it."""

    def setUp(self):
        Temp.setUp(self)
        self.repo = os.path.join(self.tmp, "tool-library")
        os.makedirs(self.repo)
        subprocess.run(["git", "-C", self.repo, "init", "-q"], env=self.env, check=True,
                       stdin=subprocess.DEVNULL, timeout=scaled(30))

    def tool(self, *argv):
        return subprocess.run([LAUNCHER] + list(argv), cwd=self.repo, env=self.env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=scaled(60))

    def place(self, text, name="requirements/tool-loans.md"):
        return self.write(os.path.join(self.repo, name), text)


class TheExamples(Holder):
    def test_each_example_file_passes_the_lint_with_no_warning(self):
        for path in (FINAL, PLANTED):
            with self.subTest(path=os.path.basename(path)):
                self.place(read(path))
                p = self.tool("lint", "requirements/tool-loans.md")
                self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
                self.assertEqual(p.stdout, b"reqlint: requirements/tool-loans.md: ok, revision 1, "
                                           b"draft, 7 sentences\n")

    def test_the_planted_file_is_the_example_with_the_late_fee_in_place_of_r1_4(self):
        final, planted = read(FINAL).split("\n"), read(PLANTED).split("\n")
        self.assertEqual(len(final), len(planted))
        changed = [(a, b) for a, b in zip(final, planted) if a != b]
        self.assertEqual(len(changed), 1)
        self.assertTrue(changed[0][0].startswith("- R1.4: While "), changed)
        self.assertIn("late fee", changed[0][1])


class TheKinds(Holder):
    def test_the_table_has_the_six_kinds_in_order(self):
        self.assertEqual(tuple(row[0] for row in table("The pass between sentences")), KINDS)

    def test_each_line_of_each_pair_passes_the_lint_alone(self):
        for kind, one, other, asked in table("The pass between sentences"):
            self.assertTrue(asked.endswith("?"), asked)
            for line in (one, other):
                with self.subTest(kind=kind, line=line):
                    self.place(alone(line), "requirements/alone.md")
                    p = self.tool("lint", "requirements/alone.md")
                    self.assertEqual(p.returncode, 0, p.stdout)
                    self.assertNotIn(b"warn", p.stdout)

    def test_the_planted_pair_is_the_non_goal_row_and_both_lines_are_in_the_draft(self):
        row = [r for r in table("The pass between sentences") if r[0] == KINDS[2]][0]
        lines = read(PLANTED).split("\n")
        self.assertIn("- " + row[1], lines)
        self.assertIn("- " + row[2], lines)
        self.assertNotIn("- " + row[2], read(FINAL).split("\n"))
        quoted = " ".join(ln[2:] for ln in section("A worked example") if ln.startswith("> "))
        self.assertIn(row[1], quoted)
        self.assertIn(" ".join(row[2].split()), " ".join(quoted.split()))
        self.assertIn(row[3], quoted)


class TheWords(Holder):
    def test_every_line_of_the_words_table_is_a_line_of_the_example(self):
        lines = read(FINAL).split("\n")
        rows = table("How an answer becomes a sentence")
        for words, line in rows:
            with self.subTest(line=line):
                self.assertIn(line, lines)
                self.assertTrue(words)

    def test_every_line_of_the_examples_sections_has_a_row(self):
        rows = table("How an answer becomes a sentence")
        self.assertEqual(len(rows), 14)
        self.assertEqual(unstated(read(FINAL), rows), [])

    def test_a_story_line_put_back_is_a_line_with_no_row(self):
        story = ("As a volunteer at the counter, I want each loan and return recorded, so that "
                 "the list of tools that are in is right.")
        text = read(FINAL).replace("Priority: must\n", "Priority: must\n" + story + "\n", 1)
        self.assertIn(story, text)
        self.assertEqual(unstated(text, table("How an answer becomes a sentence")), [story])

    def test_an_open_question_or_a_removed_line_put_in_is_a_line_with_no_row(self):
        rows = table("How an answer becomes a sentence")
        question = "- ?2 (R1.1): May a member lend a borrowed tool to a neighbour?"
        removed = "- R3.1: Reservations are left out."
        text = read(FINAL)
        self.assertIn("\n## Open questions\n", text)
        self.assertEqual(unstated(text + question + "\n", rows), [question])
        self.assertEqual(unstated(text + "\n## Removed\n\n" + removed + "\n", rows), [removed])

    def test_the_interview_asks_in_the_packets_order(self):
        steps = [ln for ln in section("The interview") if re.match(r"^\d\. ", ln)]
        words = ("the area and its key", "the goals", "the non-goals", "how much it matters",
                 "the qualities", "the open questions")
        self.assertEqual(len(steps), len(words))
        for step, word in zip(steps, words):
            self.assertIn(word, step)


class TheWorkedExample(Holder):
    def test_the_draft_with_the_planted_pair_prints_the_pages_lint_line(self):
        first = blocks("A worked example")[0]
        self.place(read(PLANTED))
        p = self.tool("lint", "requirements/tool-loans.md")
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout.decode("utf-8").split("\n")[:-1], first)

    def test_the_draft_is_refused_by_the_intake_and_the_ready_file_is_taken_in(self):
        text = read(FINAL)
        self.place(text)
        p = self.tool("intake", "requirements/tool-loans.md", "--dry-run")
        self.assertEqual(p.returncode, 1)
        self.assertIn(b"the status is draft", p.stdout)
        self.place(text, "elsewhere/tool-loans.md")
        q = self.tool("intake", "elsewhere/tool-loans.md", "--dry-run")
        self.assertEqual(q.returncode, 2)
        self.assertIn(b"requirements/tool-loans.md", q.stderr)
        self.place(text.replace("\nstatus: draft\n", "\nstatus: ready\n", 1))
        run = blocks("A worked example")[1]
        self.assertEqual(run[0], "$ agentik spec intake requirements/tool-loans.md")
        p = self.tool(*run[0][len("$ agentik spec "):].split())
        self.assertEqual((p.returncode, p.stderr), (0, b""))
        self.assertEqual(p.stdout.decode("utf-8").split("\n")[:-1], run[1:])
        self.assertTrue(os.path.isfile(os.path.join(self.repo, "requirements", "tool-loans",
                                                    "1.md")))


class TheCount(unittest.TestCase):
    def test_the_pages_count_of_pairs_is_the_rule_over_the_draft(self):
        items = [ln[2:].split(":", 1)[0] for ln in read(PLANTED).split("\n") if ln.startswith("- ")]
        read_ = [i for i in items if i[0] in "RQ"]
        other = [i for i in items if i[0] in "GN?"]
        pairs = len(read_) * (len(read_) - 1) // 2 + len(read_) * len(other)
        self.assertEqual((len(read_), len(other), pairs), (8, 5, 68))
        text = " ".join(" ".join(section("A worked example")).split())
        self.assertIn("28 pairs", text)
        self.assertIn("40 pairs: 68 pairs in all", text)
