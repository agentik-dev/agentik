"""s4a (design/packets/s4a-adr-and-log.md): the S4 rows of the ADR parser, `precise` and
the log's lint, rulings R1 to R10. Fixture L is d65's, imported in each test that needs a
log; draft D2 is d67a's; `Base.by_hand` and `Base.set_line` are d67b's. The daemon is the
made-up `spoold`."""

import os
import shutil
import tempfile
import unittest

from decisions import adr, adrlog
from tests import test_d56_preferences_hierarchy as d56
from tests.builders import D2, DATE, OWN, D67bBase as Base

DOC = OWN % ""
# c2 R1: DOC in prose
PROSE_DOC = DOC.replace("- 9.1 `spoold` MUST read its limits from `spoold.conf`.",
                        "`spoold` reads its limits from `spoold.conf`.")
assert PROSE_DOC != DOC
TEN = "0009-limits-as-set.md"


def fronted(text, *lines):
    """`text` with `lines` added last in its front matter."""
    return text.replace("\n---\n# ADR", "\n%s\n---\n# ADR" % "\n".join(lines), 1)


class R1(unittest.TestCase):
    """R1: a byte-order mark is `Malformed` at line 1, naming the mark."""

    def test_r1_a_byte_order_mark(self):
        with self.assertRaises(adr.Malformed) as caught:
            adr.parse("﻿" + DOC)
        self.assertEqual(caught.exception.line, 1)
        self.assertIn("byte-order mark", caught.exception.message)

class R3(Base):
    """R3: every `*.md` of `proposed/` is numbered; `with_status` takes bytes."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r3_a_draft_with_no_number_anywhere",)

    def test_r3_a_draft_with_no_number_anywhere(self):
        self.converted_setup()
        os.makedirs(self.path("decisions", "proposed"))
        self.write(os.path.join("decisions", "proposed", "notes.md"), "notes\n")
        self.check(0)

    def test_r3_with_status_takes_bytes(self):
        found = adr.with_status(D2.replace("\n", "\r\n").encode("utf-8"), "accepted")
        self.assertEqual(found, adr.with_status(D2.replace("\n", "\r\n"), "accepted"))
        self.assertIsInstance(found, str)
        self.assertIn("\nstatus: accepted\r\n", found)


class R4(d56.Fixture):
    """R4: a preference key misspelled or with an identifier twice; `prefs`'s `repo:`."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r4_an_identifier_twice", "test_r4_prefs_prints_the_repo_line_with_none_above")

    def test_r4_a_key_that_differs_in_case_or_underscore(self):
        for written, key in (("Drawn-From", "drawn-from"), ("drawn_from", "drawn-from"),
                             ("DEPARTS_FROM", "departs-from")):
            with self.assertRaises(adr.Malformed) as caught:
                adr.parse(fronted(DOC, "%s: P1" % written))
            self.assertEqual(caught.exception.line, 7, written)
            self.assertEqual(caught.exception.message,
                             "the key %r is spelled %r" % (written, key))

    def test_r4_an_identifier_twice(self):
        with self.assertRaises(adr.Malformed) as caught:
            adr.parse(fronted(PROSE_DOC, "drawn-from: P1, tree:P2, P1"))
        self.assertEqual(caught.exception.message, "drawn-from names P1 twice")
        self.assertEqual(adr.parse(fronted(PROSE_DOC, "drawn-from: P1, tree:P1")).drawn_from,
                         ("P1", "tree:P1"))

    def test_r4_prefs_prints_the_repo_line_with_none_above(self):
        self.made(user=False)
        os.remove(self.tree_claude)
        self.assertEqual(self.ok("prefs"), "repo: %s\n%s" % (
            self.tilde(os.path.join(self.repo_path, "DECISIONS.md")), d56.REPO_PART))


class R5(unittest.TestCase):
    """R5: keys in `ORDER`, then the rest in the event's order."""

    def test_r5_other_keys_keep_their_order(self):
        event = {"zeta": 1, "event": "accept", "log": 3, "adr": 2, "title": "t", "alpha": 2,
                 "date": DATE, "digest": "sha256:0"}
        self.assertEqual(adrlog.line(event),
                         '{"event":"accept","adr":2,"date":"2026-12-09","digest":"sha256:0",'
                         '"title":"t","log":3,"zeta":1,"alpha":2}')


class R6(Base):
    """R6: a `migrate` line's `next` too low; an accept line for a file that adds N.0."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r6_next_at_or_below_a_number_held",)

    def test_r6_next_at_or_below_a_number_held(self):
        self.converted_setup()
        self.check(0)
        for low in (8, 5):
            self.set_line(0, dict(self.log()[0], next=low))
            self.assertEqual(self.one_problem(), "log.jsonl:1: the migrate line's next %d is "
                             "not above 8, a number the archive holds" % low)

class R10(Base):
    """R10: an `archive/` with no `migrate` line; an archive file that cannot be read."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r10_an_archive_file_that_cannot_be_read",)

    def test_r10_an_archive_with_no_migrate_line(self):
        place = tempfile.mkdtemp(prefix="decisions-s4a-")
        self.addCleanup(shutil.rmtree, place, True)
        archive = os.path.join(place, adrlog.ARCHIVE)
        os.makedirs(archive)
        said = "archive/ holds %s, which show N reads, and log.jsonl holds no migrate line"
        for name, want in (("0002-old.md", []), ("DECISIONS.md", [said % "DECISIONS.md"]),
                           ("answered.md", [said % "DECISIONS.md and answered.md"])):
            # d46's fixture: an archive/ that holds no file `show N` reads passes
            with open(os.path.join(archive, name), "w") as handle:
                handle.write("# Decisions\n")
            self.assertEqual(adrlog.lint(place), want, name)

    def test_r10_an_archive_file_that_cannot_be_read(self):
        self.converted_setup()
        held = self.path("decisions", "archive", "answered.md")
        os.chmod(held, 0)
        self.addCleanup(os.chmod, held, 0o644)
        self.assertEqual(self.one_problem(), "log.jsonl:1: archive/answered.md cannot be read: "
                         "Permission denied")


class B1(Base):
    """Review 1 B1: a number of the archive too long to compare is one lint line naming its
    file and line, never a `ValueError`."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_b1_a_legacy_line_of_5000_digits",
             "test_b1_a_number_of_30_digits_is_compared",
             "test_b1_an_answered_line_of_5000_digits",)

    def grown(self, name, row):
        """`archive/<name>` with `row` added last; the 1-based number of that line."""
        held = self.path("decisions", "archive", name)
        with open(held, "rb") as handle:
            count = handle.read().count(b"\n")
        with open(held, "a", encoding="utf-8") as handle:
            handle.write(row + "\n")
        return count + 1

    def test_b1_an_answered_line_of_5000_digits(self):
        self.converted_setup()
        at = self.grown("answered.md", "- %s. a long one" % ("1" * 5000))
        want = ["log.jsonl:1: archive/answered.md differs from the digest the migrate line "
                "holds",
                "log.jsonl:1: archive/answered.md:%d holds a number of 5000 digits, more than "
                "the 30 the lint compares" % at]
        self.assertEqual(adrlog.lint(self.path("decisions")), want)
        self.assertEqual(self.check(1), want)

    def test_b1_a_legacy_line_of_5000_digits(self):
        self.converted_setup()
        at = self.grown("DECISIONS.md", "%s. a long one" % ("7" * 5000))
        want = ["log.jsonl:1: archive/DECISIONS.md differs from the digest the migrate line "
                "holds",
                "log.jsonl:1: archive/DECISIONS.md:%d holds a number of 5000 digits, more than "
                "the 30 the lint compares" % at]
        self.assertEqual(adrlog.lint(self.path("decisions")), want)
        self.assertEqual(self.check(1), want)

    def test_b1_a_number_of_30_digits_is_compared(self):
        self.converted_setup()
        self.grown("answered.md", "- %s. a long one" % ("9" * 30))
        self.assertIn("log.jsonl:1: the migrate line's next 9 is not above %s, a number the "
                      "archive holds" % ("9" * 30), adrlog.lint(self.path("decisions")))


class N6(Base):
    """Review 1 N6: an `archive/` folder that cannot be listed is one lint line."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_n6_an_archive_folder_that_cannot_be_listed",)

    def test_n6_an_archive_folder_that_cannot_be_listed(self):
        self.converted_setup()
        held = self.path("decisions", "archive")
        os.chmod(held, 0)
        self.addCleanup(os.chmod, held, 0o755)
        said = "log.jsonl:1: archive/ cannot be listed: Permission denied"
        self.assertEqual(adrlog.lint(self.path("decisions")), [said])
        self.assertEqual(self.one_problem(), said)


if __name__ == "__main__":
    unittest.main()
