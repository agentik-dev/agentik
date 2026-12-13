"""Packet sb4-except R6 and R7: `propose --statement` and `--retires`, the draft checked when
written. Each run is a child process in a temp git checkout with a temp HOME, but the one
in-process write that fails, which sets the same environment around it."""

import io
import os
import unittest
from unittest import mock

from spec import record as rec
from spec import store
from tests.test_sb1_store import DATE, SOURCE, Temp, VIEW_2

S1 = "`spoold` MUST answer `Diag.Dump` on the Unix socket `admin.sock` alone."
S2 = "`spoold` SHOULD cut a dump at `dump_max_bytes`."
S3 = "`spoold` MUST log each dump to `dumps.log`."
NO_ID = "Dumps MUST stay local."
TITLE = "Dumps are bounded"


def draft_text(number, title, lines, area="Transport"):
    return ("---\nspec: %d\ntitle: %s\nstatus: proposed\narea: %s\ndate: %s\n---\n"
            "# Spec record %d: %s\n\n## Statements\n%s\n"
            % (number, title, area, DATE, number, title, "\n".join(lines)))


class Base(Temp):
    def drafting(self, *more, title=TITLE, **env):
        return self.run_tool("propose", "--title", title, "--area", "Transport", *more, **env)

    def drafted(self, *more, title=TITLE):
        p = self.drafting(*more, title=title)
        self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))
        return p


class Line4(Base):
    """Section 3 line 4: the draft that `accept` takes unchanged, and a refused statement."""

    def test_the_draft_is_written_and_accepted_unchanged(self):
        self.first()
        p = self.drafted("--statement", S1 + " (rewords 1.1)", "--statement", S2,
                         "--retires", "1.2")
        self.assertEqual(p.stdout.decode("utf-8"), "propose: wrote spec/proposed/0002-dumps-"
                         "are-bounded.md, draft spec record 2; its number is provisional "
                         "until accept or reject logs it\n")
        self.assertEqual(p.stderr, b"")
        rel = self.draft(2)
        text = self.read(rel)
        self.assertEqual(text, draft_text(2, TITLE, ["- 2.1 %s (rewords 1.1)" % S1,
                                                     "- 2.2 %s" % S2, "- retires 1.2"]))
        self.ok("accept", "2", "--source", SOURCE)
        self.assertEqual(self.read("SPEC.md"), VIEW_2)
        frozen = self.read("spec", "0002-dumps-are-bounded.md")
        self.assertEqual(frozen, text.replace("status: proposed", "status: accepted").replace(
            "date: %s\n" % DATE, "date: %s\nsource: %s\n" % (DATE, SOURCE)))

    def test_a_statement_with_no_keyword_is_refused(self):
        self.first()
        self.refused(["propose", "--title", TITLE, "--area", "Transport", "--statement",
                      "`spoold` serves dumps."], 1,
                     "propose: Statement 2.1 is refused: no RFC 2119 keyword (MUST, MUST NOT, "
                     "SHOULD, SHOULD NOT or MAY, in capitals). Nothing written.\n")


class Statements(Base):
    def test_numbered_from_1_in_the_order_given(self):
        self.drafted("--statement", S3, "--statement", S1, "--statement", S2)
        parsed = rec.parse(self.read(self.draft(1)))
        self.assertEqual(list(parsed.adds.items()), [("1.1", S3), ("1.2", S1), ("1.3", S2)])

    def test_the_first_propose_with_a_statement_makes_the_store(self):
        p = self.drafted("--statement", S1)
        self.assertIn("made the spec store", p.stdout.decode("utf-8"))
        self.ok("accept", "1", "--source", SOURCE)

    def test_a_tail_inside_a_statement(self):
        self.first()
        self.drafted("--statement", S1 + " (replaces 1.1)", "--statement",
                     S2 + " (rewords 1.2)")
        parsed = rec.parse(self.read(self.draft(2)))
        self.assertEqual(parsed.removes, {"1.1": ("replaces", "2.1"), "1.2": ("rewords", "2.2")})
        self.ok("accept", "2", "--source", SOURCE)

    def test_retires_unbuilt_and_retires_alone(self):
        self.first()
        self.drafted("--retires", "1.1 (unbuilt)", "--retires", "1.2")
        text = self.read(self.draft(2))
        self.assertEqual(text, draft_text(2, TITLE, ["- retires 1.1 (unbuilt)",
                                                     "- retires 1.2"]))
        self.assertEqual(rec.parse(text).removes, {"1.1": ("unbuilt", None),
                                                   "1.2": ("retires", None)})
        self.ok("accept", "2", "--source", SOURCE)

    def test_white_space_is_collapsed(self):
        self.drafted("--statement", "  `spoold`  MUST\n\thold\r\n `x`. ")
        self.assertIn("\n- 1.1 `spoold` MUST hold `x`.\n", self.read(self.draft(1)))

    def test_an_equals_sign_value(self):
        self.drafted("--statement=" + S1)
        self.assertIn("\n- 1.1 %s\n" % S1, self.read(self.draft(1)))


class Refusals(Base):
    def argv(self, *more):
        return ["propose", "--title", TITLE, "--area", "Transport"] + list(more)

    def test_an_empty_value_or_a_control_character_is_usage(self):
        self.first()
        for more, said in ((["--statement", ""], "--statement names it on one line"),
                           (["--statement", " \n\t "], "--statement names it on one line"),
                           (["--retires", ""], "--retires names it on one line"),
                           (["--statement", S1 + "\x07"], "--statement holds a control "
                            "character"),
                           (["--retires", "1.1\x1b"], "--retires holds a control character"),
                           (["--statement"], "--statement needs a value")):
            with self.subTest(more=more):
                self.refused(self.argv(*more), 2, "propose: " + said)

    def test_each_check_of_the_draft_is_exit_1(self):
        self.first()
        cases = [
            (["--statement", "`spoold` MUST serve and MAY log."],
             "Statement 2.1 is refused: 2 RFC 2119 keywords (MUST, MAY), where one is allowed."),
            (["--statement", "`spoold` MUST serve dumps, verified by a probe."],
             "Statement 2.1 is refused: a `verified by` clause"),
            (["--statement", S1, "--retires", "7.1"],
             "Spec record 2 removes 7.1, which is not in force."),
            (["--statement", S1, "--retires", "2.1"],
             "Spec record 2 removes its own statement 2.1."),
            (["--statement", S1, "--retires", "1.1 (rewords 2.1)"], "Draft spec record 2: "),
            (["--statement", S1, "--statement", "`x` MUST hold.", "--retires", "7.1"],
             "Spec record 2 removes 7.1, which is not in force."),
        ]
        for more, said in cases:
            with self.subTest(more=more):
                p = self.refused(self.argv(*more), 1, said)
                err = p.stderr.decode("utf-8")
                self.assertTrue(err.startswith("propose: ") and
                                err.endswith(" Nothing written.\n"), err)
                self.assertEqual(err.count("\n"), 1, err)

    def test_a_retired_term_is_refused_and_a_code_span_passes(self):
        self.first()
        os.makedirs(self.path(".agentik"))
        self.write(os.path.join(".agentik", "vocabulary.yaml"),
                   'retired:\n  - phrase: "window"\n    fix: "name the concrete phase"\n')
        self.refused(self.argv("--statement", "`spoold` MUST close the window."), 1,
                     "propose: Statement 2.1 is refused: the retired term 'window' (name the "
                     "concrete phase). Nothing written.\n")
        self.drafted("--statement", "`spoold` MUST close `window`.")
        self.ok("accept", "2", "--source", SOURCE)

    def test_renumber_takes_neither_flag(self):
        self.first()
        self.propose("Second")
        for more in (["--statement", S1], ["--retires", "1.1"]):
            with self.subTest(more=more):
                self.refused(["propose", "--renumber", "2"] + more, 2,
                             "--renumber takes no --title, --area, --adr, --statement or "
                             "--retires")

    def test_title_and_area_are_still_needed(self):
        for more in (["--statement", S1], ["--retires", "1.1"]):
            with self.subTest(more=more):
                self.refused(["propose"] + more, 2, "a draft needs --title and --area")
                self.refused(["propose", "--title", "T"] + more, 2,
                             "a draft needs --title and --area")


class Warnings(Base):
    def test_a_warning_passes_on_stderr(self):
        p = self.drafted("--statement", NO_ID, "--statement", S1)
        self.assertEqual(p.stderr.decode("utf-8"),
                         "propose: warning: statement 1.1: no code span naming an identifier\n")
        self.assertIn("\n- 1.1 %s\n" % NO_ID, self.read(self.draft(1)))

    def test_a_session_code_warns(self):
        os.makedirs(self.path(".agentik"))
        self.write(os.path.join(".agentik", "vocabulary.yaml"),
                   "rules:\n  no_bare_row_codes_to_owner: true\n")
        p = self.drafted("--statement", "`spoold` MUST exit 3 as ux12 says.")
        self.assertEqual(p.stderr.decode("utf-8"),
                         "propose: warning: statement 1.1: session code ux12 unexpanded\n")


class ThePin(Base):
    def test_neither_flag_writes_the_skeleton_as_before(self):
        self.write(os.path.join(".agentik", "vocabulary.yaml"), "retired:\n  - pattern: \"(\"\n")
        p = self.run_tool("propose", "--title", TITLE, "--area", "Transport", "--adr", "4")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stderr, b"")
        self.assertEqual(self.read(self.draft(1)), (
            "---\nspec: 1\ntitle: %s\nstatus: proposed\narea: Transport\ndate: %s\nadr: 4\n"
            "---\n# Spec record 1: %s\n\n## Statements\n%s\n"
            % (TITLE, DATE, TITLE, store.PLACEHOLDER % 1)))


class Draft(Base):
    """The ledger tool's `Draft` tests where they have a subject in a store: a record holds
    no question, so the draft's context is not carried, and `propose` writes in any
    checkout, so the linked worktree's refusal is not."""

    def test_r3_draft(self):
        self.first()
        p = self.drafted("--statement", S1, "--statement", NO_ID, "--retires", "1.1",
                         title="Diagnostics socket")
        path = self.draft(2)
        self.assertEqual(os.path.basename(path), "0002-diagnostics-socket.md")
        self.assertIn("draft spec record 2", p.stdout.decode("utf-8"))
        parsed = rec.parse(self.read(path))
        self.assertEqual((parsed.number, parsed.title, parsed.status, parsed.area, parsed.date),
                         (2, "Diagnostics socket", "proposed", "Transport", DATE))
        self.assertEqual(parsed.adds, {"2.1": S1, "2.2": NO_ID})
        self.assertEqual(parsed.removes, {"1.1": ("retires", None)})
        self.assertIn("statement 2.2: no code span naming an identifier",
                      p.stderr.decode("utf-8"))

    def test_r3_kinds(self):
        self.first()
        self.drafted("--statement", S2 + " (rewords 1.2)", "--retires", "1.1 (unbuilt)",
                     title="Dumps move")
        parsed = rec.parse(self.read(self.draft(2)))
        self.assertEqual(parsed.title, "Dumps move")
        self.assertEqual(parsed.removes, {"1.2": ("rewords", "2.1"), "1.1": ("unbuilt", None)})

    def test_r3_refusals(self):
        self.first()
        cases = [(["--statement", S1], 2, "a draft needs --title and --area"),
                 (["--area", "Transport", "--statement", "`spoold` serves dumps."], 1,
                  "Statement 2.1 is refused: no RFC 2119 keyword"),
                 (["--area", "Transport", "--statement", S1, "--retires", "7.1"], 1,
                  "Spec record 2 removes 7.1, which is not in force.")]
        for more, code, said in cases:
            with self.subTest(more=more):
                self.refused(["propose", "--title", "Diagnostics socket"] + more, code, said)

    def test_r4_a_failed_write_makes_no_folder(self):
        """The ledger tool's `R4Answer` test of a failed write under `--area`."""
        self.first()
        os.rmdir(self.path("spec", "proposed"))
        before = self.listing()
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch("spec.store.commit_texts",
                           side_effect=store.Refusal("SPEC.md: unwritable")):
            code = store.main("propose", ["--title", "T", "--area", "Transport", "--statement",
                                          S1, "--repo", self.repo], out, err,
                              env=dict(self.env))
        self.assertEqual(code, 2, err.getvalue())
        self.assertIn("unwritable", err.getvalue())
        self.assertFalse(os.path.isdir(self.path("spec", "proposed")))
        self.assertEqual(self.listing(), before)


if __name__ == "__main__":
    unittest.main()
