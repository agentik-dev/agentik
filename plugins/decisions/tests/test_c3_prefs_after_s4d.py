"""c3 (design/packets/c3-prefs-after-s4d.md): s4d's review notes on the preferences log
and the axes file, rulings R1 to R5. The log's fixtures are d50's, the two preferences of
the made-up print-queue daemon `spoold`; the axes file is d58's SMALL. Every file is made
under a temp folder."""

import os
import tempfile
import unittest
from unittest import mock

from decisions import axes, preferences
from decisions.common import Refusal
from tests import test_d58_preferences_axes as d58
from tests.test_d50_preferences_log import ADD1, ADD2, SEQUENCE
from tests.test_d55_preferences_verbs import P2_ADD, Fixture, add_argv


def refusals(log, event):
    return preferences.check(log, event)[0]


def bold(title, **more):
    """The bold head of P1's paragraph as the log of one add with `title` renders it."""
    rendered = preferences.render([dict(ADD1, title=title, **more)])
    line = [row for row in rendered.splitlines() if row.startswith("**P1. ")][0]
    return line[:line.index("** ") + 2]


class R1(unittest.TestCase):
    """R1 (review 1, N2): a title that ends in `.` or `?`, a blank after it or not, renders
    one stop."""

    def test_r1_a_title_ending_a_full_stop_and_a_blank_renders_one_stop(self):
        for title in ("Two. ", "Two.\n", "Two.\t", "Two."):
            with self.subTest(title=title):
                self.assertEqual(bold(title), "**P1. Two.**")

    def test_r1_a_title_ending_a_question_mark_keeps_it_and_adds_no_stop(self):
        for title in ("Why?", "Why? ", "Why?\n"):
            with self.subTest(title=title):
                self.assertEqual(bold(title), "**P1. Why?**")

    def test_r1_a_title_ending_a_question_mark_before_its_replaces(self):
        self.assertEqual(bold("Why?", replaces="user:P2"),
                         "**P1. Why (in place of user:P2)?**")  # c3 r1 N1
        self.assertEqual(bold("Two. ", replaces="user:P2"), "**P1. Two (in place of user:P2).**")

    def test_r1_a_title_with_no_stop_still_gets_one(self):
        self.assertEqual(bold("Files before a service"), "**P1. Files before a service.**")

    def test_r1_the_file_still_equals_its_render(self):
        events = [dict(ADD1, title="Why? ")]
        self.assertEqual(preferences.lint(preferences.render(events), events), [])



class N1(unittest.TestCase):
    """Review 1 of c3, N1: with `replaces`, a title's closing `?` goes after the tail as a
    closing `.` does, so the bold head closes on one stop either way."""

    def test_n1_the_closing_mark_follows_the_tail(self):
        for title, stop in (("Two.", "."), ("Two. ", "."), ("Two", "."), ("Two?", "?"),
                            ("Two? ", "?"), ("Two?\n", "?")):
            with self.subTest(title=title):
                self.assertEqual(bold(title, replaces="tree:P3"),
                                 "**P1. Two (in place of tree:P3)%s**" % stop)

    def test_n1_the_file_still_equals_its_render(self):
        events = [dict(ADD1, title="Why?", replaces="user:P2")]
        self.assertEqual(preferences.lint(preferences.render(events), events), [])

# One line of each kind that `check` accepts after [ADD1]
KINDS = {"add": (ADD1, []), "reword": (dict(SEQUENCE[0]), [ADD1]),
         "reverse": (dict(SEQUENCE[2], id="P1"), [ADD1]), "retire": (SEQUENCE[3], [ADD1]),
         "confirm": ({"event": "prefer", "id": "P1", "kind": "confirm", "date": "2027-03-05",
                      "source": "q"}, [ADD1])}


class R2(unittest.TestCase):
    """R2 (review 1, N6): a None `replaces` or `text` gets one refusal, not two."""

    def test_r2_the_lines_of_each_kind_are_accepted(self):
        for kind, (event, log) in sorted(KINDS.items()):
            with self.subTest(kind=kind):
                self.assertEqual(refusals(log, event), [])

    def test_r2_a_none_replaces_or_text_gets_one_refusal(self):
        for kind, (event, log) in sorted(KINDS.items()):
            for key in ("replaces", "text"):
                with self.subTest(kind=kind, key=key):
                    self.assertEqual(len(refusals(log, dict(event, **{key: None}))), 1)

    def test_r2_a_reword_with_a_none_replaces_names_the_key_once(self):
        self.assertEqual(refusals([ADD1], dict(SEQUENCE[0], replaces=None)), [
            "A reword line holds no replaces; beside event, id, kind, date and source, it "
            "holds section, title and text."])

    def test_r2_an_add_still_names_a_replaces_that_names_no_preference(self):
        self.assertEqual(refusals([], dict(ADD1, replaces=None)), [
            "replaces None names no preference of a file above, which is written user:P<n> "
            "or tree:P<n>."])


class N5(unittest.TestCase):
    """Review 1 of c3, N5: a None `section` gets one refusal on each kind, as R2 gives a
    None `replaces` or `text`."""

    def test_n5_a_none_section_gets_one_refusal(self):
        for kind, (event, log) in sorted(KINDS.items()):
            with self.subTest(kind=kind):
                self.assertEqual(len(refusals(log, dict(event, section=None))), 1)

    def test_n5_a_retire_with_a_none_section_names_the_key_once(self):
        self.assertEqual(refusals([ADD1], dict(SEQUENCE[3], section=None)), [
            "A retire line holds no section; it holds event, id, kind, date and source alone."])

    def test_n5_an_add_or_reword_still_names_a_section_that_is_not_one_line(self):
        for kind in ("add", "reword"):
            event, log = KINDS[kind]
            with self.subTest(kind=kind):
                self.assertEqual(refusals(log, dict(event, section=None)), [
                    "The section None is not one line of text, which a section name is."])


class R3(unittest.TestCase):
    """R3 (review 1, N7): `append` names a file parent as a file and refuses a folder path,
    nothing written either way."""

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.home))
        self.file = os.path.join(self.home, "f")
        with open(self.file, "w") as handle:
            handle.write("kept\n")

    def refused(self, path):
        with self.assertRaises(Refusal) as caught:
            preferences.append(path, ADD1)
        with open(self.file) as handle:
            self.assertEqual(handle.read(), "kept\n")
        return str(caught.exception)

    def test_r3_a_file_parent_is_named_as_a_file(self):
        said = ("The path %s is a file, not a folder, so the preferences log cannot be "
                "written; nothing is written." % self.file)
        self.assertEqual(self.refused(os.path.join(self.file, "log.jsonl")), said)
        self.assertEqual(self.refused(os.path.join(self.file, "x", "log.jsonl")), said)

    def test_r3_a_folder_path_is_refused(self):
        self.assertEqual(self.refused(self.home),
                         "The path %s is a folder, not a file, so the preferences log cannot "
                         "be written; nothing is written." % self.home)
        self.assertEqual(sorted(os.listdir(self.home)), ["f"])

    def test_r3_a_missing_folder_is_still_named_missing(self):
        missing = os.path.join(self.home, "gone")
        self.assertEqual(self.refused(os.path.join(missing, "log.jsonl")),
                         "The folder %s does not exist, so the preferences log cannot be "
                         "written; nothing is written." % missing)


class R4(unittest.TestCase):
    """R4 (review 1, N5): prose inside an axis, a `Shows in:` line before the first axis and
    an indented one are problems."""

    def test_r4_the_small_file_and_the_shipped_one_hold_no_problem(self):
        self.assertEqual(axes.problems(d58.SMALL), [])
        with open(axes.SHIPPED, encoding="utf-8") as handle:
            self.assertEqual(axes.problems(handle.read()), [])

    def test_r4_prose_inside_an_axis(self):
        text = d58.SMALL.replace("Shows in: two writers", "Some prose here.\nShows in: two "
                                 "writers")
        self.assertEqual(axes.problems(text), [
            (9, "this line of axis 1 is no design `- <design>` and no `Shows in:` line")])
        text = d58.SMALL.replace("- Poll", "Poll")
        self.assertEqual(axes.problems(text), [
            (11, "axis 2 has 1 design; an axis has two or three"),
            (12, "this line of axis 2 is no design `- <design>` and no `Shows in:` line")])

    def test_r4_a_shows_in_line_before_the_first_axis(self):
        text = d58.SMALL.replace("Two made-up axes.\n", "Two made-up axes.\nShows in: here.\n")
        self.assertEqual(axes.problems(text), [
            (4, "a `Shows in:` line before the first axis belongs to no axis")])

    def test_r4_an_indented_shows_in_line(self):
        text = d58.SMALL.replace("Shows in: a daemon", "  Shows in: a daemon")
        self.assertEqual(axes.problems(text), [
            (14, "the `Shows in:` line of axis 2 is indented; it begins the line")])

    def test_r4_parse_is_unchanged(self):
        text = d58.SMALL.replace("Shows in: two writers", "Some prose here.\nShows in: two "
                                 "writers")
        self.assertEqual(axes.parse(text), axes.parse(d58.SMALL)[:1] + [
            axes.parse(d58.SMALL)[1]._replace(line=12, design_lines=[13, 14])])


AHEAD = "The line ahead of it is dated 2099-01-20, after today, 2099-01-10; this line is " \
        "dated 2099-01-20 to keep the log in date order."
ORDER = "The date %s is before %s, the date of the line ahead of it; a line is dated on or " \
        "after the line before it."


def at(date, event):
    return dict(event, date=date)


class R5(unittest.TestCase):
    """R5 (review 1, N9): a line dated after today is one warning of `check`, and no longer
    refuses each later write."""

    def test_r5_a_line_ahead_dated_after_today_is_one_warning(self):
        log = [at("2099-01-20", ADD1)]
        with mock.patch("decisions.common.today_iso", return_value="2099-01-10"):
            refused, warned = preferences.check(log, at("2099-01-20", ADD2))  # c3 r1 B1
        self.assertEqual(refused, [])
        self.assertEqual([w for w in warned if "date order" in w], [AHEAD])

    def test_r5_a_line_ahead_dated_on_or_before_today_still_refuses(self):
        log = [at("2099-01-20", ADD1)]
        for today in ("2099-01-20", "2099-02-01"):
            with self.subTest(today=today):
                with mock.patch("decisions.common.today_iso", return_value=today):
                    self.assertEqual(refusals(log, at("2099-01-10", ADD2)), [
                        "The date 2099-01-10 is before 2099-01-20, the date of the line ahead "
                        "of it; a line is dated on or after the line before it."])

    def test_r5_the_log_stays_sound_once_the_date_passes(self):
        events = [at("2099-01-20", ADD1), at("2099-01-20", ADD2)]  # c3 r1 B1: as prefer dates it
        for today in ("2099-01-10", "2099-02-01"):
            with self.subTest(today=today):
                with mock.patch("decisions.common.today_iso", return_value=today):
                    self.assertEqual(preferences.lint(preferences.render(events), events), [])


class R5Writes(Fixture):
    """R5 through `prefer`: each write after a line dated after today is written."""

    def test_r5_prefer_writes_after_a_line_dated_after_today(self):
        self.made()
        with mock.patch("decisions.common.today_iso", return_value="2099-01-20"):
            self.ok(*add_argv())
        with mock.patch("decisions.common.today_iso", return_value="2099-01-10"):
            code, out, err = self.run_cli(*P2_ADD)
            self.assertEqual(code, 0, out + err)
            self.assertIn("prefer: warning: " + AHEAD + "\n", err)
            code, out, err = self.run_cli("prefer", "retire", "P1", "--source", "q")
            self.assertEqual(code, 0, out + err)
        self.assertEqual([e["date"] for e in self.events()],
                         ["2099-01-20", "2099-01-20", "2099-01-20"])  # c3 r1 B1
        with mock.patch("decisions.common.today_iso", return_value="2099-02-01"):
            self.ok("prefs", "--lint")



class B1(unittest.TestCase):
    """Review 1 of c3, B1: `lint` names the first line dated before the line ahead of it,
    whatever today is, as s4d R3 has it; `check` refuses that line, and warns where the line
    ahead is dated after today."""

    def test_b1_lint_names_a_line_dated_before_the_line_ahead(self):
        log = [at("2026-05-01", ADD1), at("2026-05-10", SEQUENCE[0]), at("2026-05-03", SEQUENCE[3])]
        with mock.patch("decisions.common.today_iso", return_value="2026-12-10"):
            self.assertEqual(preferences.lint(preferences.render(log), log), [
                "The log line 3 (P1, retire) would have been refused: "
                + ORDER % ("2026-05-03", "2026-05-10")])

    def test_b1_lint_names_it_where_the_line_ahead_is_after_today(self):
        events = [at("2099-01-20", ADD1), at("2099-01-10", ADD2)]
        for today in ("2099-01-10", "2099-02-01"):
            with self.subTest(today=today):
                with mock.patch("decisions.common.today_iso", return_value=today):
                    self.assertEqual(preferences.lint(preferences.render(events), events), [
                        "The log line 2 (P2, add) would have been refused: "
                        + ORDER % ("2099-01-10", "2099-01-20")])

    def test_b1_check_refuses_a_line_dated_before_a_line_ahead_after_today(self):
        with mock.patch("decisions.common.today_iso", return_value="2099-01-10"):
            self.assertEqual(refusals([at("2099-01-20", ADD1)], at("2099-01-10", ADD2)),
                             [ORDER % ("2099-01-10", "2099-01-20")])

    def test_b1_check_gives_no_warning_where_the_line_ahead_is_not_after_today(self):
        for today in ("2099-01-20", "2099-02-01"):
            with self.subTest(today=today):
                with mock.patch("decisions.common.today_iso", return_value=today):
                    warned = preferences.check([at("2099-01-20", ADD1)], at(today, ADD2))[1]
                self.assertEqual([w for w in warned if "date order" in w], [])


class B1Writes(Fixture):
    """Review 1 of c3, B1 through the verbs: `prefer` dates a line no earlier than the line
    ahead of it, so it never writes a line `prefs --lint` then refuses."""

    def test_b1_prefer_dates_a_line_today_after_a_line_dated_earlier(self):
        self.made()
        with mock.patch("decisions.common.today_iso", return_value="2099-01-10"):
            self.ok(*add_argv())
        with mock.patch("decisions.common.today_iso", return_value="2099-01-20"):
            self.ok(*P2_ADD)
            self.ok("prefs", "--lint")
        self.assertEqual([e["date"] for e in self.events()], ["2099-01-10", "2099-01-20"])

    def test_b1_prefs_lint_refuses_a_log_whose_dates_run_backwards(self):
        self.made()
        with mock.patch("decisions.common.today_iso", return_value="2099-01-20"):
            self.ok(*add_argv())
            self.ok(*P2_ADD)
        events = self.events()
        events[1]["date"] = "2099-01-10"
        with open(self.log_path, "w", encoding="utf-8") as log:
            log.writelines(preferences.line(event) + "\n" for event in events)
        with open(self.target, "w", encoding="utf-8") as target:
            target.write(preferences.render(events))
        with mock.patch("decisions.common.today_iso", return_value="2099-02-01"):
            code, out, err = self.run_cli("prefs", "--lint")
            self.assertNotEqual(code, 0, out + err)
            self.assertIn(ORDER % ("2099-01-10", "2099-01-20"), out + err)
            code, out, err = self.run_cli("prefer", "retire", "P1", "--source", "q")
            self.assertNotEqual(code, 0, out + err)
            self.assertIn("Fix the log first; nothing written", err)

if __name__ == "__main__":
    unittest.main()
