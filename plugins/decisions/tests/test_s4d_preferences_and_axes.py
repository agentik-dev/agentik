"""s4d (design/packets/s4d-preferences-and-axes.md): the S4 rows of the preferences log
and the axes file, rulings R1 to R4. The log's fixtures are d50's, the two preferences of
the made-up print-queue daemon `spoold`; the axes file is d58's SMALL. Every file is made
under a temp folder."""

import os
import tempfile
import unittest
from unittest import mock

from decisions import axes, cli, preferences, vocab
from decisions.common import Refusal
from tests import test_d58_preferences_axes as d58
from tests.test_d50_preferences_log import ADD1, P1_TEXT, SEQUENCE, add
from tests.test_d55_preferences_verbs import Fixture

# The line ends `str.splitlines` splits on beside CR and LF
LINE_ENDS = ("\u2028", "\u2029", "\x85", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e")


def refusals(log, event):
    return preferences.check(log, event)[0]


def words(n):
    """A text of `n` words that holds the phrase."""
    return " ".join(["even", "over"] + ["word"] * (n - 2))


class R1(unittest.TestCase):
    """R1 (n221): the spans `check` sets aside, and the word count's and the phrase's
    reach."""

    def test_r1_a_double_backtick_span_holding_a_backtick(self):
        self.assertEqual(preferences.check([], dict(ADD1, text="``a`MUST`` stays, even over "
                                                               "z")), ([], []))

    def test_r1_a_span_may_cross_one_line_end(self):
        for text in ("`a\nMUST` x", '"a\nMUST" x', "“a\nMUST” x", "`a\r\nMUST` x"):
            with self.subTest(text=text):
                self.assertEqual(preferences.check([], dict(ADD1, text=text + ", even over y")),
                                 ([], []))
        self.assertEqual(len(refusals([], dict(ADD1, text='"a\n\nMUST" x, even over y'))), 1)

    def test_r1_the_word_count_leaves_out_the_title(self):
        self.assertEqual(preferences.check([], dict(ADD1, title="Three word title",
                                                    text=words(120))), ([], []))
        self.assertEqual(preferences.warnings([dict(ADD1, text=words(120))]), [])

    def test_r1_the_word_count_counts_a_code_span(self):
        text = words(117) + " `a b c d`"
        self.assertEqual(preferences.check([], dict(ADD1, text=text))[1],
                         ["P1 is 121 words, past 120: shorten it or split it."])

    def test_r1_even_over_in_a_code_span_is_not_the_phrase(self):
        self.assertEqual(preferences.check([], dict(ADD1, text="z `even over` q"))[1],
                         ['P1 lacks the words "even over", so it names no choice it is '
                          'preferred over.'])

    def test_r1_even_over_in_the_title_alone_does_not_warn(self):
        self.assertEqual(preferences.check([], dict(ADD1, title="Files even over a service",
                                                    text="Plain files.")), ([], []))


class R2(unittest.TestCase):
    """R2 (n222): the title's full stop and bold, the line ends a text holds, `append`'s
    errors and `line`'s None."""

    def test_r2_a_title_that_ends_in_a_full_stop_renders_one(self):
        out = preferences.render([dict(ADD1, title="Two.")])
        self.assertIn("\n**P1. Two.** `spoold`", out)
        self.assertNotIn("..", out)
        out = preferences.render([dict(ADD1, title="Two.", replaces="tree:P4")])
        self.assertIn("\n**P1. Two (in place of tree:P4).** `spoold`", out)
        self.assertIn("\n**P1. Wait...** ", preferences.render([dict(ADD1, title="Wait...")]))

    def test_r2_a_title_that_holds_two_asterisks_is_refused(self):
        self.assertEqual(refusals([], dict(ADD1, title="a ** b")), [
            "The title holds **, which would end the bold of the rendered title."])
        self.assertEqual(refusals([], dict(ADD1, text="a ** b, even over c")), [])

    def test_r2_each_other_line_end_is_refused(self):
        for end in LINE_ENDS:
            for key in ("title", "text"):
                with self.subTest(end=end, key=key):
                    event = dict(ADD1, **{key: "a%sb, even over c" % end})
                    self.assertEqual(refusals([], event), [
                        "The %s holds U+%04X, a line end the file does not join; write a "
                        "newline or a space." % (key, ord(end))])
        self.assertEqual(refusals([], dict(ADD1, text="a\r\nb\rc\nd, even over e")), [])

    def test_r2_append_to_a_missing_folder_is_a_refusal(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(tmp, "preferences")
            with self.assertRaises(Refusal) as caught:
                preferences.append(os.path.join(folder, "log.jsonl"), ADD1)
            self.assertEqual(str(caught.exception), "The folder %s does not exist, so the "
                             "preferences log cannot be written; nothing is written." % folder)
            self.assertEqual(os.listdir(tmp), [])

    def test_r2_append_of_text_that_cannot_be_encoded_is_a_refusal(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "log.jsonl")
            preferences.append(path, ADD1)
            with open(path, "rb") as handle:
                before = handle.read()
            event = dict(ADD1, id="P2", text="a \ud800 b")
            with self.assertRaises(Refusal) as caught:
                preferences.append(path, event)
            said = str(caught.exception)
            self.assertTrue(said.startswith('The line {"event":"prefer","id":"P2",'), said)
            self.assertIn('"text":"a \\ud800 b"', said)
            self.assertTrue(said.endswith("holds U+D800, which UTF-8 cannot encode; nothing is "
                                          "written."), said)
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), before)

    def test_r2_line_leaves_out_a_key_whose_value_is_none(self):
        self.assertEqual(preferences.line(dict(ADD1, replaces=None)), preferences.line(ADD1))
        self.assertNotIn("null", preferences.line(dict(ADD1, replaces=None)))


class R3(unittest.TestCase):
    """R3 (n223): the keys a kind holds, the order of dates, the no-op reword, and the add
    with no section."""

    def test_r3_a_key_the_kind_does_not_hold_is_refused(self):
        log = [ADD1]
        cases = ((dict(SEQUENCE[0], replaces="tree:P4"), "reword", "replaces",
                  "section, title and text"),
                 (dict(SEQUENCE[2], id="P1", section="B"), "reverse", "section",
                  "title and text"),
                 (dict(SEQUENCE[3], text="Gone."), "retire", "text", None))
        for event, kind, key, holds in cases:
            with self.subTest(kind=kind):
                tail = ("beside event, id, kind, date and source, it holds %s" % holds
                        if holds else "it holds event, id, kind, date and source alone")
                self.assertEqual(refusals(log, event), [
                    "A %s line holds no %s; %s." % (kind, key, tail)])

    def test_r3_a_key_outside_the_nine_is_refused(self):
        self.assertEqual(len(refusals([], dict(ADD1, foo="x"))), 1)

    @mock.patch("decisions.common.today_iso", lambda: "2027-12-31")  # c3 R5: a day after the line ahead
    def test_r3_a_line_dated_before_the_line_ahead_of_it_is_refused(self):
        log = [ADD1, SEQUENCE[0]]
        self.assertEqual(refusals(log, dict(SEQUENCE[3], date="2027-01-15")), [
            "The date 2027-01-15 is before 2027-02-01, the date of the line ahead of it; a "
            "line is dated on or after the line before it."])
        self.assertEqual(refusals(log, dict(SEQUENCE[3], date="2027-02-01")), [])

    def test_r3_a_reword_that_changes_nothing_is_refused(self):
        said = ["This reword of P1 changes nothing; a reword changes the section, the title "
                "or the text."]
        for change in ({"text": P1_TEXT}, {"section": " State  and moving parts"},
                       {"title": ADD1["title"], "text": P1_TEXT}):
            with self.subTest(change=change):
                event = {"event": "prefer", "id": "P1", "kind": "reword",
                         "date": "2027-02-01", "source": "q"}
                event.update(change)
                self.assertEqual(refusals([ADD1], event), said)
        moved = dict(SEQUENCE[0])
        self.assertEqual(refusals([ADD1], moved), [])
        self.assertEqual(preferences.fold([ADD1, moved]).live["P1"].revised, "2027-02-01")

    def test_r3_an_add_with_no_section_is_refused_and_its_fold_stays(self):
        short = {k: v for k, v in add("P1", "a even over b").items() if k != "section"}
        self.assertEqual(refusals([], short), [
            "This add line lacks section, which a line of its kind holds."])
        shown = {"event": "prefer", "id": "P1", "kind": "reword", "date": "2027-01-12",
                 "section": "A", "source": "q"}
        state = preferences.fold([short, shown])
        self.assertEqual(state.live["P1"].section, "A")
        problems = preferences.lint(preferences.render([short, shown]), [short, shown])
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith("The log line 1 (P1, add) would have been "
                                               "refused"), problems)


class R4(unittest.TestCase):
    """R4 (n236): `axes.problems` checks the whole form, and d58's render test reads what
    it names."""

    def test_r4_the_first_line_is_the_title(self):
        for text in (d58.SMALL.replace("# Design axes\n\n", "", 1),
                     "\n" + d58.SMALL, d58.SMALL.replace("# Design axes", "# Design Axes")):
            with self.subTest(text=text[:20]):
                self.assertEqual([p for p in axes.problems(text) if p[0] == 1],
                                 [(1, "the first line is not `# Design axes`")])

    def test_r4_a_number_with_a_leading_zero(self):
        text = d58.SMALL.replace("## 1. Queues", "## 01. Queues")
        self.assertEqual(axes.problems(text), [
            (5, "axis 1 is numbered 01; a number has no leading zero")])

    def test_r4_a_shows_in_line_before_a_design(self):
        text = d58.SMALL.replace("- Wait for a signal from the writer.\n"
                                 "Shows in: a daemon that picks up new jobs.\n",
                                 "Shows in: a daemon that picks up new jobs.\n"
                                 "- Wait for a signal from the writer.\n")
        self.assertEqual(axes.problems(text), [
            (13, "the `Shows in:` line of axis 2 comes before a design; it follows the "
                 "designs")])

    def test_r4_a_second_shows_in_line(self):
        text = d58.SMALL + "Shows in: a second place.\n"
        self.assertEqual(axes.problems(text), [
            (15, "axis 2 has a second `Shows in:` line; an axis has one")])

    def test_r4_the_form_stays_clean(self):
        self.assertEqual(axes.problems(d58.SMALL), [])
        with open(axes.SHIPPED, encoding="utf-8") as handle:
            self.assertEqual(axes.problems(handle.read()), [])

    def render_test(self):
        """The result of d58's `test_r3_render_ignores_an_axes_file`, run here."""
        result = unittest.TestResult()
        d58.Prefs("test_r3_render_ignores_an_axes_file").run(result)
        return result

    def test_r4_the_render_test_needs_no_in_effect(self):
        kept = axes.in_effect
        del axes.in_effect
        try:
            result = self.render_test()
        finally:
            axes.in_effect = kept
        self.assertTrue(result.wasSuccessful(), result.errors + result.failures)

    def test_r4_the_render_test_fails_when_render_reads_the_axes_file(self):
        real, read = cli.VERBS2["render"], []

        def reading(args, path, out, err):
            folder = path if os.path.isdir(path) else os.path.dirname(os.path.abspath(path))
            found = os.path.join(folder, "preferences", "axes.md")
            if os.path.isfile(found):
                with open(found, encoding="utf-8") as handle:
                    read.append(handle.read())
            return real(args, path, out, err)
        with mock.patch.dict(cli.VERBS2, {"render": reading}):
            result = self.render_test()
        self.assertTrue(read)
        self.assertFalse(result.wasSuccessful())


LACKS = ['P1 lacks the words "even over", so it names no choice it is preferred over.']


class B1(unittest.TestCase):
    """Review 1, B1: a code span's text is left out of the phrase's search without joining
    the words on either side of it."""

    def test_b1_a_code_span_does_not_join_the_words_beside_it(self):
        for text in ("Prefer files even `x` over a service.",
                     "Prefer files even\n`x` over a service.",
                     "Prefer files even ``x`` over a service."):
            with self.subTest(text=text):
                self.assertEqual(preferences.check([], dict(ADD1, text=text))[1], LACKS)

    def test_b1_a_title_with_a_code_span_between_the_words_warns(self):
        self.assertEqual(preferences.check([], dict(ADD1, title="Files even `x` over",
                                                    text="Plain."))[1], LACKS)

    def test_b1_the_phrase_beside_a_code_span_still_counts(self):
        self.assertEqual(preferences.check([], dict(ADD1, text="Prefer `files` even over `a "
                                                               "service`."))[1], [])


NO_ID = "This reword line lacks id, which a line of its kind holds."
# An id that is not a string, as `read` accepts it from a JSON line
NOT_STRINGS = (["P1"], {"P": 1}, 1, None)


class B2(Fixture):
    """Review 1, B2: an id that is not a string is refused as lacking, before any lookup."""

    def reword(self, ident):
        return {"event": "prefer", "id": ident, "kind": "reword", "date": "2099-01-01",
                "text": "New, even over old.", "source": "q"}

    def test_b2_check_refuses_an_id_that_is_not_a_string(self):
        for ident in NOT_STRINGS:
            with self.subTest(ident=ident):
                self.assertEqual(refusals([ADD1], self.reword(ident)), [NO_ID])

    def test_b2_lint_names_the_line(self):
        for ident in NOT_STRINGS:
            with self.subTest(ident=ident):
                events = [ADD1, self.reword(ident)]
                problems = preferences.lint(preferences.render(events), events)
                self.assertEqual(problems, ["The log line 2 (%r, reword) would have been "
                                            "refused: %s" % (ident, NO_ID)])

    def test_b2_the_verbs_exit_with_the_refusal(self):
        repo = self.made()
        self.both(repo)
        with open(self.log_path, "a", encoding="utf-8") as handle:
            handle.write('{"event":"prefer","id":["P1"],"kind":"reword","date":"2099-01-01",'
                         '"text":"New, even over old.","source":"q"}\n')
        said = "The log line 3 (['P1'], reword) would have been refused: " + NO_ID
        for argv in (["prefs", "--lint"], ["render", "--lint"]):
            with self.subTest(argv=argv):
                code, out, err = self.run_cli(*argv)
                self.assertEqual((code, err), (1, ""))
                self.assertIn(said + "\n", out)
        code, out, err = self.run_cli("prefer", "retire", "P2", "--source", "q")
        self.assertEqual((code, out), (2, ""))
        self.assertIn(said, err)
        self.assertIn("nothing written", err)



class N1(unittest.TestCase):
    """Review 1, N1: a line is compared only against a valid calendar date on the line
    ahead of it."""

    def test_n1_a_date_that_is_no_calendar_date_is_not_compared(self):
        for ahead in ("2027-02-30", "2027-13-01", "2027-00-10"):
            with self.subTest(ahead=ahead):
                log = [ADD1, dict(SEQUENCE[0], date=ahead)]
                self.assertEqual(refusals(log, dict(SEQUENCE[3], date="2027-02-28")), [])

    @mock.patch("decisions.common.today_iso", lambda: "2027-12-31")  # c3 R5: a day after the line ahead
    def test_n1_a_valid_date_ahead_still_refuses(self):
        log = [ADD1, dict(SEQUENCE[0], date="2027-02-28")]
        self.assertEqual(refusals(log, dict(SEQUENCE[3], date="2027-02-27")), [
            "The date 2027-02-27 is before 2027-02-28, the date of the line ahead of it; a "
            "line is dated on or after the line before it."])



# Review 1, N3: each typographic form beside its straight form
QUOTE_FORMS = (("x \u201c MUST \u201d y", 'x " MUST " y'),
               ("x\u201cMUST\u201dy", 'x"MUST"y'),
               ("x \u201cMUST\u201dy", 'x "MUST"y'),
               ("x\u201cMUST\u201d y", 'x"MUST" y'),
               ("x \u201cMUST\u201d y", 'x "MUST" y'))


class N3(unittest.TestCase):
    """Review 1, N3 (amends R1): typographic quotes follow the in-order rule of straight
    quotes."""

    def test_n3_in_order_aside_treats_both_forms_alike(self):
        for typographic, straight in QUOTE_FORMS:
            with self.subTest(text=typographic):
                kept = "MUST" in vocab.in_order_aside(typographic)
                self.assertEqual(kept, "MUST" in vocab.in_order_aside(straight))
        self.assertIn("MUST", vocab.in_order_aside("x \u201c MUST \u201d y"))
        self.assertIn("MUST", vocab.in_order_aside("x\u201cMUST\u201dy"))
        self.assertNotIn("MUST", vocab.in_order_aside("x \u201cMUST\u201d y"))

    def test_n3_check_refuses_a_keyword_between_quotes_out_of_order(self):
        for typographic, straight in QUOTE_FORMS:
            with self.subTest(text=typographic):
                self.assertEqual(refusals([], dict(ADD1, text=typographic + ", even over z")),
                                 refusals([], dict(ADD1, text=straight + ", even over z")))

class N8(unittest.TestCase):
    """Review 1, N8: this module writes U+2028 and U+2029 as escapes."""

    def test_n8_the_module_holds_no_literal_line_separator(self):
        with open(__file__.replace(".pyc", ".py"), encoding="utf-8") as handle:
            source = handle.read()
        self.assertEqual([ch for ch in ("\u2028", "\u2029") if ch in source], [])
        self.assertEqual(LINE_ENDS[:2], ("\u2028", "\u2029"))


if __name__ == "__main__":
    unittest.main()
