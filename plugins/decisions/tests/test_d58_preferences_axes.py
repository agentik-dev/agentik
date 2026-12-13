"""d58 (design/packets/d58-preferences-axes.md): the axes file the plugin ships, its form and
its seven problems (r1), and `prefs --axes` (r3, r3_render). The fixture is d56's: a temp
home whose `.claude/CLAUDE.md` names a format-2 ledger, the parent folder's `CLAUDE.md`
naming a second one, and under it the temp git repo of the made-up print daemon `spoold`."""

import os
import unittest
from unittest import mock

from decisions import axes
from tests.test_d45_format_guard import snapshot
from tests.test_d48_format2_writes import git
from tests.test_d56_preferences_hierarchy import Fixture

# A file in R1's form, two axes, made-up for the problems below
SMALL = """\
# Design axes

Two made-up axes.

## 1. Queues or a lock
- Order the jobs through a queue.
- Order the jobs through a lock file.

Shows in: two writers of one spool directory.

## 2. Polling or a signal
- Poll the spool directory.
- Wait for a signal from the writer.
Shows in: a daemon that picks up new jobs.
"""


# R2: the twelve titles, the design's four first
TWELVE = ["Files or a service", "Flags or a configuration language", "Own code or a dependency",
          "Stop on failure or continue degraded", "Refuse malformed input or repair it",
          "The case at hand or a general mechanism", "Keep the old interface or change it once",
          "Output for a person or for a program", "Measure before optimising or design for speed",
          "Deny by default or allow inside the boundary", "One platform or every platform",
          "A manual step with a check or an automated job"]


def axis(number, title="Axis", designs=2, shows=True):
    """The text of one axis part."""
    return "## %d. %s %d\n%s%s\n" % (number, title, number,
                                     "".join("- Design %d.\n" % k for k in range(designs)),
                                     "Shows in: a place.\n" if shows else "")


class Form(unittest.TestCase):

    def test_r1_parse_gives_the_axes_in_order(self):
        found = axes.parse(SMALL)
        self.assertEqual([(a.number, a.title, a.line) for a in found],
                         [(1, "Queues or a lock", 5), (2, "Polling or a signal", 11)])
        self.assertEqual(found[1].designs, ["Poll the spool directory.",
                                            "Wait for a signal from the writer."])
        self.assertEqual(found[0].shows, "two writers of one spool directory.")
        self.assertEqual(axes.problems(SMALL), [])

    def test_r1_no_axis(self):
        self.assertEqual(axes.problems("# Design axes\n\nNone yet.\n"),
                         [(1, "no axis; each starts with a line `## <n>. <Title>`")])

    def test_r1_more_than_twelve(self):
        text = "# Design axes\n\n" + "".join(axis(n) for n in range(1, 14))
        heads = [a.line for a in axes.parse(text)]
        self.assertEqual(axes.problems(text),
                         [(heads[12], "axis 13 is one more than the 12 a file holds")])

    def test_r1_a_number_out_of_order(self):
        text = "# Design axes\n\n" + axis(1) + axis(3)
        self.assertEqual(axes.problems(text), [(
            axes.parse(text)[1].line,
            "axis 2 is numbered 3; axes are numbered from 1 with no gap")])

    def test_r1_a_title_used_twice(self):
        text = SMALL.replace("Polling or a signal", "Queues or a lock")
        self.assertEqual(axes.problems(text), [
            (11, "the title Queues or a lock is used twice; axis 1 holds it first")])

    def test_r1_fewer_than_two_or_more_than_three_designs(self):
        one = SMALL.replace("- Order the jobs through a lock file.\n", "")
        self.assertEqual(axes.problems(one), [(5, "axis 1 has 1 design; an axis has two or "
                                                  "three")])
        four = SMALL.replace("- Poll the spool directory.\n",
                             "- Poll.\n- Watch.\n- Wait.\n")
        self.assertEqual(axes.problems(four), [(11, "axis 2 has 4 designs; an axis has two "
                                                    "or three")])

    def test_r1_a_missing_shows_in_line(self):
        for text in (SMALL.replace("Shows in: a daemon that picks up new jobs.\n", ""),
                     SMALL.replace("Shows in: a daemon that picks up new jobs.", "Shows in:")):
            self.assertEqual(axes.problems(text), [(11, "axis 2 has no `Shows in:` line")])

    def test_r1_a_design_that_holds_recommended(self):
        text = SMALL.replace("Wait for a signal from the writer.",
                             "Wait for a signal from the writer (Recommended).")
        self.assertEqual(axes.problems(text), [(13, "a design of axis 2 holds (Recommended); "
                                                    "no design is marked as the better one")])

    def test_r1_the_shipped_file(self):
        with open(axes.SHIPPED, encoding="utf-8") as handle:
            text = handle.read()
        self.assertTrue(text.startswith("# Design axes\n\n"), text[:40])
        self.assertEqual(axes.problems(text), [])
        found = axes.parse(text)
        self.assertEqual([a.title for a in found], TWELVE)
        for a in found:
            self.assertIn(len(a.designs), (2, 3), a)
            self.assertTrue(a.shows, a)
        self.assertEqual(len(found[0].designs), 3)
        for design in (d for a in found for d in a.designs):
            self.assertNotRegex(design.lower(), r"recommend|better|best|prefer|should|maintained|the job")

    def test_r1_problems_come_by_line(self):
        text = SMALL.replace("## 2. Polling or a signal", "## 3. Queues or a lock").replace(
            "- Order the jobs through a queue.", "- Order the jobs (Recommended).")
        self.assertEqual([line for line, _sentence in axes.problems(text)], [6, 11, 11])


class ReviewOne(unittest.TestCase):

    def test_r1_n1_a_heading_not_in_the_form(self):
        for bad in ("## 2 Polling or a signal", "##2. Polling or a signal",
                    "### 2. Polling or a signal", "## 2. "):
            with self.subTest(bad=bad):
                text = SMALL.replace("## 2. Polling or a signal", bad)
                self.assertEqual(axes.problems(text), [
                    (11, "this line starts with ## but is not a heading `## <n>. <Title>`")])
                found = axes.parse(text)
                self.assertEqual([a.title for a in found], ["Queues or a lock"])
                self.assertEqual(len(found[0].designs), 2)
                self.assertEqual(found[0].shows, "two writers of one spool directory.")


    def test_r1_n2_lines_end_at_cr_and_lf_only(self):
        feed = SMALL.replace("\n## 2.", "\f\n\n## 2.")
        self.assertEqual([a.line for a in axes.parse(feed)], [5, 12])
        self.assertEqual(axes.problems(feed.replace("Wait for", "(Recommended) Wait for")),
                         [(14, "a design of axis 2 holds (Recommended); no design is marked "
                               "as the better one")])
        split = SMALL.replace("Poll the spool directory.", "Poll the spool\u2028directory.")
        found = axes.parse(split)
        self.assertEqual(found[1].designs[0], "Poll the spool\u2028directory.")
        self.assertEqual(found[1].shows, "a daemon that picks up new jobs.")
        self.assertEqual(axes.problems(split), [])
        self.assertEqual(axes.parse(SMALL.replace("\n", "\r\n")), axes.parse(SMALL))

class Words(unittest.TestCase):

    def test_r4_n8_the_usage_row_and_the_records_folder(self):
        from decisions.cli import DETAIL
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "design", "readme", "source.md"), encoding="utf-8") as fh:
            source = fh.read()
        row = next(line for line in source.splitlines() if line.startswith("| `prefs ["))
        self.assertIn("`prefs --axes`", row)
        part = source[source.index("`prefs --axes` prints"):]
        part = part[:part.index("\n\n")]
        self.assertEqual(part.count(". "), 2, part)
        self.assertIn("`the plugin`", part)
        # A13: the README names no record, so it names the question file's folder
        for text, folder in ((part, "beside the question file"),
                             (" ".join(DETAIL["prefs"].split()), "in the records folder")):
            self.assertIn(folder, text)
            self.assertNotIn("beside the repo's", text)


THIRTEEN = "# Design axes\n\nToo many.\n\n" + "".join(axis(n) for n in range(1, 14))


class Prefs(Fixture):
    # c3 R1: a decision is prose, so the fixture is the prose form
    PROSE = True

    def place(self, ledger, text):
        """`text` written as `preferences/axes.md` beside `ledger`; its path."""
        found = os.path.join(os.path.dirname(ledger), "preferences", "axes.md")
        self.write(found, text)
        return found

    def shipped(self):
        return self.read(axes.SHIPPED)

    def test_r3_the_shipped_file(self):
        self.made()
        before = (snapshot(self.tmp), snapshot(self.home))
        self.assertEqual(self.run_cli("prefs", "--axes"),
                         (0, self.shipped(), "prefs: axes from the plugin\n"))
        self.assertEqual((snapshot(self.tmp), snapshot(self.home)), before)

    def test_r3_the_nearest_file_replaces_the_others_whole(self):
        repo = self.made()
        user = self.place(self.user_ledger, SMALL.replace("Two", "The user's two"))
        self.assertEqual(self.run_cli("prefs", "--axes"),
                         (0, self.read(user), "prefs: axes from %s\n" % self.tilde(user)))
        self.assertTrue(self.tilde(user).startswith("~/ledgers/own/preferences/"), user)
        tree = self.place(self.tree_ledger, SMALL.replace("Two", "The tree's two"))
        self.assertEqual(self.run_cli("prefs", "--axes"),
                         (0, self.read(tree), "prefs: axes from %s\n" % tree))
        own = self.place(os.path.join(repo, "DECISIONS.md"), SMALL)
        self.assertEqual(self.run_cli("prefs", "--axes"),
                         (0, SMALL, "prefs: axes from %s\n" % own))

    def test_r3_a_file_in_effect_with_a_problem(self):
        repo = self.made()
        self.place(self.tree_ledger, SMALL)
        own = self.place(os.path.join(repo, "DECISIONS.md"), THIRTEEN)
        line = axes.parse(THIRTEEN)[12].line
        self.assertEqual(self.run_cli("prefs", "--axes"),
                         (2, "", "%s:%d: axis 13 is one more than the 12 a file holds\n"
                          % (own, line)))

    def test_r3_axes_takes_no_identifier_and_no_other_flag(self):
        self.made()
        for argv in (["--axes", "P1"], ["--axes", "--lint"], ["--axes", "--drawn", "P1"],
                     ["--axes", "--departs", "P1"]):
            with self.subTest(argv=argv):
                code, out, err = self.run_cli("prefs", *argv)
                self.assertEqual((code, out), (2, ""), err)
                self.assertIn("prefs: --axes takes no ", err)

    def test_r3_a_format1_ledger(self):
        repo = os.path.join(self.tmp, "one")
        os.makedirs(repo)
        git(repo, "init", "-q", "-b", "main")
        os.chdir(repo)
        self.ok("init")
        said = self.refused(repo, "prefs", "--axes")
        self.assertEqual(said, self.refused(repo, "prefs"))
        self.assertIn("prefs writes a format-2 ledger; this one is format 1", said)

    def test_r3_render_ignores_an_axes_file(self):
        repo = self.made()
        ledger = os.path.join(repo, "DECISIONS.md")

        def runs():
            return [self.run_cli(*argv) for argv in (["render"], ["render", "--check"],
                                                     ["render", "--lint"])]
        absent = runs(), snapshot(repo)
        own = self.place(ledger, THIRTEEN)
        opened, real = [], open

        def recording(file, *more, **named):
            opened.append(file)
            return real(file, *more, **named)
        # s4d R4: the test reads what it names, the axes file never opened by render
        with mock.patch("builtins.open", recording), mock.patch("io.open", recording):
            ran = runs()
        present = ran, snapshot(repo)
        self.assertTrue(opened)
        self.assertNotIn(os.path.realpath(own), [os.path.realpath(os.fsdecode(name))
                                                 for name in opened if not isinstance(name, int)])
        self.assertEqual(present[1].pop(own), THIRTEEN.encode())
        self.assertEqual(present, absent)
        self.assertEqual([code for code, _out, _err in present[0]], [0, 0, 0], present[0])
