"""d50: the preferences log, its fold, the generated file and its lint, as a library.

Every file is made under a temp folder. The fixtures are the two preferences of the
design's example for `spoold`, a made-up print-queue daemon, in the section `State and
moving parts`."""

import os
import re
import tempfile
import unittest
from unittest import mock

from decisions import preferences

STATE = "State and moving parts"
P1_TEXT = ("`spoold` keeps its state in plain files under one directory, even over an "
           "embedded database or a second daemon, because an operator can read, back up and "
           "repair a file with tools already on the host. This covers queue state, job "
           "metadata and history. It yields when several hosts write one queue at once.")
P2_TEXT = ("A new setting is one flag with a default, even over a section of a configuration "
           "file, because every key becomes an interface to keep. This covers the daemon and "
           "the CLI. It yields when a setting differs per printer and the printers number in "
           "the dozens.")
ADD1 = {"event": "prefer", "id": "P1", "kind": "add", "date": "2027-01-10", "section": STATE,
        "title": "Files before a service", "text": P1_TEXT, "source": "survey item 1"}
ADD2 = {"event": "prefer", "id": "P2", "kind": "add", "date": "2027-01-10", "section": STATE,
        "title": "Flags before a configuration language", "text": P2_TEXT,
        "source": "survey item 2"}

# The design's example file, wrapped as the design wraps it.
EXAMPLE = """---
revised: 2027-01-10
---
# Preferences

Guidance for design work, not rules. A design may depart from a paragraph below when its
ADR names the paragraph in `departs-from` and gives the reason. What binds is in
`DECISIONS.md`.

## State and moving parts

**P1. Files before a service.** `spoold` keeps its state in plain files under one
directory, even over an embedded database or a second daemon, because an operator can
read, back up and repair a file with tools already on the host. This covers queue state,
job metadata and history. It yields when several hosts write one queue at once.

**P2. Flags before a configuration language.** A new setting is one flag with a default,
even over a section of a configuration file, because every key becomes an interface to
keep. This covers the daemon and the CLI. It yields when a setting differs per printer
and the printers number in the dozens.
"""
# The design's `add` line, byte for byte.
DESIGN_LINE = ('{"event":"prefer","id":"P1","kind":"add","date":"2027-01-10","section":'
               '"State and moving parts","title":"Files before a service","text":"`spoold` '
               'keeps its state in plain files …","source":"survey item 1"}')
PREAMBLE = ("Guidance for design work, not rules. A design may depart from a paragraph below "
            "when its ADR names the paragraph in `departs-from` and gives the reason. What "
            "binds is in `DECISIONS.md`.")

REWORDED = P1_TEXT + " A cache may live in memory."
REVERSED_TITLE = "A configuration file before flags"
REVERSED = ("A setting lives in one configuration file, even over a flag per setting, because "
            "the printers differ. It yields when a setting is the same for every printer.")
SEQUENCE = [
    {"event": "prefer", "id": "P1", "kind": "reword", "date": "2027-02-01", "text": REWORDED,
     "source": "question 3"},
    {"event": "prefer", "id": "P2", "kind": "reword", "date": "2027-02-02",
     "section": "Interfaces", "source": "question 4"},
    {"event": "prefer", "id": "P2", "kind": "reverse", "date": "2027-03-01",
     "title": REVERSED_TITLE, "text": REVERSED, "source": "question 5"},
    {"event": "prefer", "id": "P1", "kind": "retire", "date": "2027-03-02",
     "source": "question 6"},
]


def unwrapped(text):
    """`text` with each blank-line-separated block joined onto one line."""
    return [" ".join(block.split("\n")) for block in text.strip("\n").split("\n\n")]


def head(revised):
    return "---\nrevised: %s\n---\n# Preferences\n\n%s\n" % (revised, PREAMBLE)


def add(ident, text, section=STATE, title=None, **more):
    event = {"event": "prefer", "id": ident, "kind": "add", "date": "2027-01-11",
             "section": section, "title": title or "Title %s" % ident, "text": text,
             "source": "survey item 9"}
    event.update(more)
    return event


class LogLines(unittest.TestCase):

    def test_r1_line_is_the_designs_line_byte_for_byte(self):
        event = dict(ADD1, text="`spoold` keeps its state in plain files …")
        shuffled = dict(reversed(list(event.items())))
        self.assertEqual(preferences.line(event), DESIGN_LINE)
        self.assertEqual(preferences.line(shuffled), DESIGN_LINE)
        self.assertEqual(preferences.line({"source": "q", "kind": "retire", "id": "P1",
                                           "event": "prefer", "date": "2027-03-02"}),
                         '{"event":"prefer","id":"P1","kind":"retire","date":"2027-03-02",'
                         '"source":"q"}')

    def test_r1_an_appended_file_round_trips_and_a_missing_one_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "log.jsonl")
            self.assertEqual(preferences.read(path), [])
            for event in [ADD1, ADD2] + SEQUENCE:
                preferences.append(path, event)
            self.assertEqual(preferences.read(path), [ADD1, ADD2] + SEQUENCE)
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "".join(preferences.line(e) + "\n"
                                                        for e in [ADD1, ADD2] + SEQUENCE))

    def test_r1_a_bad_line_is_unreadable_with_its_number(self):
        good = preferences.line(ADD1)
        bad = ("not json", '["prefer"]', '{"event":"decide","kind":"add"}',
               '{"event":"prefer","kind":"amend"}', '{"event":"prefer"}')
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "log.jsonl")
            for text in bad:
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(good + "\n" + text + "\n")
                with self.assertRaises(preferences.Unreadable) as caught:
                    preferences.read(path)
                self.assertEqual(caught.exception.lineno, 2, text)
                self.assertIn("log.jsonl:2:", str(caught.exception))


class Render(unittest.TestCase):

    def test_r4_the_two_adds_render_the_designs_example_but_for_wrapping(self):
        text = preferences.render([ADD1, ADD2])
        self.assertEqual(unwrapped(text), unwrapped(EXAMPLE))
        self.assertEqual(text, head("2027-01-10") + "\n## %s\n\n**P1. Files before a service.** "
                         "%s\n\n**P2. Flags before a configuration language.** %s\n"
                         % (STATE, P1_TEXT, P2_TEXT))
        self.assertEqual(preferences.render([]), "")

    def test_r4_each_kind_renders_and_an_empty_section_is_not_written(self):
        log = [ADD1, ADD2]
        log.append(SEQUENCE[0])
        self.assertIn("**P1. Files before a service.** %s\n" % REWORDED, preferences.render(log))
        log.append(SEQUENCE[1])
        moved = preferences.render(log)
        self.assertEqual(moved, head("2027-02-02") + "\n## %s\n\n**P1. Files before a service.** "
                         "%s\n\n## Interfaces\n\n**P2. Flags before a configuration language.** "
                         "%s\n" % (STATE, REWORDED, P2_TEXT))
        log.append(SEQUENCE[2])
        self.assertIn("**P2. %s.** %s\n" % (REVERSED_TITLE, REVERSED), preferences.render(log))
        log.append(SEQUENCE[3])
        last = preferences.render(log)
        self.assertEqual(last, head("2027-03-02") + "\n## Interfaces\n\n**P2. %s.** %s\n"
                         % (REVERSED_TITLE, REVERSED))
        self.assertEqual(last, preferences.render(list(log)))
        self.assertEqual(log[1]["text"], P2_TEXT, "the earlier wording stays in its line")

    def test_r4_the_first_named_section_stays_first(self):
        log = [ADD1, ADD2] + SEQUENCE + [add("P3", "Queues stay local, even over a broker.",
                                             title="Local queues")]
        text = preferences.render(log)
        self.assertLess(text.index("## %s" % STATE), text.index("## Interfaces"))
        self.assertIn("revised: 2027-01-11\n", text, "the last line's date, not the latest")
        self.assertEqual(text, preferences.render(log))


class Fold(unittest.TestCase):

    def test_r3_fold_after_the_sequence(self):
        state = preferences.fold([ADD1, ADD2] + SEQUENCE[:1])
        self.assertEqual(state.live["P1"].revised, "2027-02-01")
        self.assertEqual(state.live["P2"].revised, "2027-01-10")
        state = preferences.fold([ADD1, ADD2] + SEQUENCE)
        self.assertEqual(state.live, {"P2": preferences.Preference(
            "P2", "Interfaces", REVERSED_TITLE, REVERSED, None, "2027-03-01")})
        self.assertEqual(state.retired, {"P1"})
        self.assertEqual(state.sections, [STATE, "Interfaces"])
        self.assertEqual(state.revised, "2027-03-02")
        empty = preferences.fold([])
        self.assertEqual((empty.live, empty.retired, empty.sections, empty.revised),
                         ({}, set(), [], None))


class Check(unittest.TestCase):

    def refused(self, log, event, *words):
        refusals, warnings = preferences.check(log, event)
        self.assertEqual(len(refusals), 1, refusals)
        self.assertEqual(warnings, [])
        for word in words:
            self.assertIn(word, refusals[0])

    def passes(self, log, event):
        self.assertEqual(preferences.check(log, event), ([], []))

    def test_r5_each_refusal(self):
        retired = [ADD1, ADD2, SEQUENCE[3]]
        self.refused([ADD1], dict(ADD2, id="P1"), "P1")
        self.refused(retired, dict(ADD2, id="P1", date="2027-03-02"), "P1")
        for ident in ("P0", "X1", "P01", "p3"):
            self.refused([], dict(ADD1, id=ident), ident)
        self.refused([ADD1], dict(SEQUENCE[0], id="P9"), "P9")
        self.refused(retired, dict(SEQUENCE[2], id="P1", date="2027-03-02"), "P1")
        self.refused([ADD1], dict(SEQUENCE[3], id="P9"), "P9")
        self.refused([], {k: v for k, v in ADD1.items() if k != "text"}, "text")
        self.refused([ADD1], {"event": "prefer", "id": "P1", "kind": "reword",
                              "date": "2027-02-01", "source": "q"}, "section")
        self.refused([ADD1, ADD2], {k: v for k, v in SEQUENCE[2].items() if k != "title"},
                     "title")
        self.refused([ADD1], {k: v for k, v in SEQUENCE[3].items() if k != "source"}, "source")
        self.refused([ADD1], dict(SEQUENCE[3], date="10 Jan 2027"), "date")
        self.refused([], dict(ADD1, text="A setting MUST be a flag, even over a file."), "MUST")
        self.refused([], dict(ADD1, title="Flags SHOULD NOT wait"), "SHOULD NOT")
        self.refused([], dict(ADD1, replaces="P4"), "P4")
        self.passes([], dict(ADD1, text="The word `MUST` stays in statements, even over "
                                        "\"MAY\" here."))
        self.passes([], dict(ADD1, replaces="tree:P4"))
        self.assertEqual(preferences.check([], ADD1, rules=object()), ([], []))

    def warned(self, log, event, *words):
        refusals, warnings = preferences.check(log, event)
        self.assertEqual(refusals, [])
        self.assertEqual(len(warnings), 1, warnings)
        for word in words:
            self.assertIn(word, warnings[0])

    @mock.patch("decisions.common.today_iso", lambda: "2027-12-31")  # c3 r1 B1: after the fixtures
    def test_r5_each_warning(self):
        self.warned([], dict(ADD1, text="even over " + "word " * 120), "120")
        self.warned([], dict(ADD1, text="`spoold` stays simple."), "even over")
        self.warned([ADD1], dict(SEQUENCE[0], text="It stays simple."), "even over")
        small = [add("P%d" % n, "Small, even over large.") for n in range(1, 16)]
        self.passes(small[:14], small[14])
        self.warned(small, add("P16", "Small, even over large."), "15")
        long = "Long, even over short. " + "printer " * 90
        big = [add("P%d" % n, long) for n in range(1, 12)]
        self.assertGreater(len(preferences.render(big).encode("utf-8")), 8192)
        self.assertLessEqual(len(preferences.render(big[:10]).encode("utf-8")), 8192)
        self.passes(big[:9], big[9])
        self.warned(big[:10], big[10], "8,192")


class NextId(unittest.TestCase):

    def test_r6_next_id(self):
        self.assertEqual(preferences.next_id([]), "P1")
        self.assertEqual(preferences.next_id([ADD1]), "P2")
        self.assertEqual(preferences.next_id([ADD1, ADD2, dict(SEQUENCE[3], id="P2")]), "P3")


class Lint(unittest.TestCase):

    def first_line(self, file_text, log):
        problems = preferences.lint(file_text, log)
        self.assertEqual(len(problems), 1, problems)
        return int(re.search(r"\bline (\d+)\b", problems[0]).group(1))

    def test_r7_a_rendered_file_is_clean_and_each_hand_edit_is_named(self):
        log = [ADD1, ADD2]
        text = preferences.render(log)
        self.assertEqual(preferences.lint(text, log), [])
        self.assertEqual(preferences.lint("", []), [])
        lines = text.split("\n")
        self.assertEqual(lines[11], "**P2. Flags before a configuration language.** " + P2_TEXT)
        edits = (
            (12, text.replace("even over a section", "never a section")),
            (8, text.replace("## " + STATE, "## Rules")),
            (6, text.replace("not rules", "rules")),
            (10, "\n".join(lines[:9] + lines[11:])),
            (12, text.rstrip("\n")),
            (13, text + "\n"),
        )
        for number, edited in edits:
            self.assertNotEqual(edited, text)
            self.assertEqual(self.first_line(edited, log), number)

    def test_r7_a_second_add_of_p1_in_the_log_is_named(self):
        log = [ADD1, ADD2, dict(ADD2, id="P1", date="2027-01-12")]
        problems = preferences.lint(preferences.render(log), log)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("log line 3", problems[0])
        self.assertIn("P1", problems[0])
        self.assertEqual(preferences.fold(log).live["P1"].title, "Files before a service")


class ReviewOne(unittest.TestCase):
    """Fix round 1 of review 1: each finding's reproduction, made a test."""

    def test_r4_a_section_is_one_line_and_a_forged_paragraph_is_not_written(self):
        log = [add("P1", "a even over b", section="A", title="One")]
        forged = add("P2", "c even over d", section="B\n\n**P9. Forged.** a even over b",
                     title="Two")
        refusals, _ = preferences.check(log, forged)
        self.assertEqual(len(refusals), 1, refusals)
        self.assertIn("section", refusals[0])
        for section in ("  ", "B\r\nC", "B\u2028C", "B\n"):
            self.assertEqual(len(preferences.check(log, dict(forged, section=section))[0]), 1,
                             repr(section))
        text = preferences.render(log + [forged])
        self.assertFalse([row for row in text.split("\n") if row.startswith("**P9.")], text)
        self.assertEqual(text.count("\n**P"), 2, text)
        problems = preferences.lint(text, log + [forged])
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("log line 2", problems[0])

    @mock.patch("decisions.common.today_iso", lambda: "2027-12-31")  # c3 r1 B1: after the fixtures
    def test_r4_sections_alike_but_for_blanks_are_one_section(self):
        log = [add("P1", "a even over b", section="A  b"),
               add("P2", "c even over d", section=" A b ")]
        self.assertEqual(preferences.check(log[:1], log[1]), ([], []))
        state = preferences.fold(log)
        self.assertEqual(state.sections, ["A b"])
        self.assertEqual(state.live["P2"].section, "A b")
        self.assertEqual(preferences.render(log).count("## "), 1)

    def test_r5_a_keyword_is_bounded_by_what_is_not_an_ascii_letter_or_digit(self):
        for text in ("x _MUST_ y", "x __MAY__ y", "x MUST_NOT y", "x *SHOULD* y", "MUST."):
            refusals, _ = preferences.check([], dict(ADD1, text=text + " even over z"))
            self.assertEqual(len(refusals), 1, text)
        for text in ("MUSTARD and MAYBE", "a `_MUST_` span", "a \"*MAY*\" quote", "MUST2x"):
            self.assertEqual(preferences.check([], dict(ADD1, text=text + ", even over z")),
                             ([], []), text)

    def test_r1_append_onto_a_last_line_without_its_newline_writes_one_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "log.jsonl")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(preferences.line(ADD1))
            self.assertEqual(len(preferences.read(path)), 1)
            preferences.append(path, ADD2)
            self.assertEqual(preferences.read(path), [ADD1, ADD2])
            open(path, "w").close()
            preferences.append(path, ADD1)
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), preferences.line(ADD1) + "\n")

    def test_r5_a_key_outside_the_nine_is_refused_so_a_pass_never_raises_in_line(self):
        refusals, _ = preferences.check([], dict(ADD1, foo="bar"))
        self.assertEqual(len(refusals), 1, refusals)
        self.assertIn("foo", refusals[0])

    def test_r1_line_leaves_out_a_key_whose_value_is_none(self):
        self.assertEqual(preferences.line(dict(ADD1, replaces=None)), preferences.line(ADD1))


class Replaces(unittest.TestCase):

    def test_replaces_titles_the_paragraph_and_a_bare_identifier_is_refused(self):
        event = add("P5", "One JSON object per line, even over free text.",
                    section="Logs", title="Structured logs", replaces="user:P4")
        self.assertEqual(preferences.check([], event), ([], []))
        self.assertIn("\n**P5. Structured logs (in place of user:P4).** One JSON",
                      preferences.render([event]))
        refusals, _ = preferences.check([], dict(event, replaces="P4"))
        self.assertEqual(len(refusals), 1, refusals)
        self.assertEqual(preferences.fold([event]).live["P5"].replaces, "user:P4")


if __name__ == "__main__":
    unittest.main()
