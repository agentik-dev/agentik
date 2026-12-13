"""Packet sb4-except R1 to R5: `accept --except N.K`, the cut and the new draft. Each run is a
child process in a temp git checkout with a temp HOME, but the in-process writes that fail,
which set the same environment around them."""

import io
import json
import os
import unittest
from unittest import mock

from spec import record as rec
from spec import store
from tests.test_sb1_store import DATE, SOURCE, Temp
from tests.test_sb3_adopt import NINE
from tests.test_sb4_vocabulary import FILE, WINDOW

SA = "`spoold` MUST answer `Diag.Dump` on the Unix socket `admin.sock` alone."
SB = "`spoold` SHOULD cut a dump at `dump_max_bytes`."
SC = "`spoold` MUST log each dump to `dumps.log`."
SD = "`spoold` MUST keep at most `max_jobs` jobs queued."
TITLE = "Dumps are bounded"
NAME_2 = "0002-dumps-are-bounded.md"
THREE = "- 2.1 %s (rewords 1.1)\n- 2.2 %s (replaces 1.2)\n- 2.3 %s\n" % (SA, SB, SC)


class Base(Temp):
    def three(self):
        """Record 1 accepted; draft 2 adds three statements, the first two with a tail."""
        self.first()
        self.propose(TITLE, "Transport", THREE)

    def drafts(self):
        place = self.path("spec", "proposed")
        return sorted(os.listdir(place)) if os.path.isdir(place) else []

    def log(self):
        return [json.loads(line) for line in self.read("spec", "log.jsonl").split("\n")
                if line]

    def frozen(self, text):
        """`text`, a draft's, as accept freezes it with SOURCE on DATE."""
        return text.replace("status: proposed", "status: accepted").replace(
            "date: %s\n" % DATE, "date: %s\nsource: %s\n" % (DATE, SOURCE))


class Line1(Base):
    """Section 3 line 1: a statement cut from the frozen text and drafted anew."""

    def test_the_cut_statement_goes_to_the_next_draft_with_its_tail(self):
        self.three()
        text = self.read("spec", "proposed", NAME_2)
        out = self.ok("accept", "2", "--except", "2.2", "--source", SOURCE)
        frozen = self.read("spec", NAME_2)
        self.assertEqual(frozen, self.frozen(text.replace("- 2.2 %s (replaces 1.2)\n" % SB,
                                                          "")))
        self.assertEqual(self.drafts(), ["0003-dumps-are-bounded.md"])
        three = self.read("spec", "proposed", "0003-dumps-are-bounded.md")
        self.assertEqual(three, store.skeleton(3, TITLE, "Transport", DATE, None,
                                               ["- 3.1 %s (replaces 1.2)" % SB]))
        last = self.log()[-1]
        self.assertEqual((last["spec"], last["adds"], last["retires"], last["digest"]),
                         (2, ["2.1", "2.3"], ["1.1"], rec.digest(frozen)))
        self.assertEqual(out, "Recorded: spec record 2.\n  2.1 added: %s\n  2.3 added: %s\n"
                         "  1.1 removed: reworded as 2.1\n"
                         "Statement 2.2 was left out of spec record 2 at its acceptance on "
                         "%s.\nLeft in draft spec record 3: 3.1 (was 2.2) %s\n"
                         % (SA, SC, DATE, SB))
        self.ok("render", "--check")
        self.assertIn("1.2", self.read("SPEC.md"))
        self.ok("accept", "3", "--source", SOURCE)
        self.assertNotIn("1.2 ", self.read("SPEC.md"))
        self.assertIn(SB, self.read("SPEC.md"))

    def test_a_kept_statement_keeps_its_tail(self):
        self.three()
        self.ok("accept", "2", "--except", "2.3", "--source", SOURCE)
        frozen = rec.parse(self.read("spec", NAME_2))
        self.assertEqual(frozen.removes, {"1.1": ("rewords", "2.1"), "1.2": ("replaces", "2.2")})
        self.assertIn("- 3.1 %s\n" % SC, self.read("spec", "proposed",
                                                    "0003-dumps-are-bounded.md"))

    def test_two_statements_of_one_record(self):
        self.three()
        out = self.ok("accept", "2", "--except", "2.3", "--except", "2.2", "--source", SOURCE)
        self.assertEqual(list(rec.parse(self.read("spec", NAME_2)).adds), ["2.1"])
        three = self.read("spec", "proposed", "0003-dumps-are-bounded.md")
        self.assertIn("## Statements\n- 3.1 %s (replaces 1.2)\n- 3.2 %s\n" % (SB, SC), three)
        self.assertIn("Statements 2.2 and 2.3 were left out of spec record 2", out)
        self.assertIn("Left in draft spec record 3: 3.1 (was 2.2) %s\n"
                      "Left in draft spec record 3: 3.2 (was 2.3) %s\n" % (SB, SC), out)

    def test_one_statement_each_of_two_records(self):
        self.three()
        self.propose("Queue bound", "Queue", "- 3.1 %s\n- 3.2 %s\n" % (SD, SC.replace(
            "dumps.log", "queue.log")))
        out = self.ok("accept", "3", "2", "--except", "3.2", "--except", "2.3",
                      "--source", SOURCE)
        self.assertEqual(self.drafts(), ["0004-dumps-are-bounded.md", "0005-queue-bound.md"])
        self.assertIn("area: Queue\n", self.read("spec", "proposed", "0005-queue-bound.md"))
        self.assertIn("Left in draft spec record 4: 4.1 (was 2.3) %s\n" % SC, out)
        self.assertIn("Left in draft spec record 5: 5.1 (was 3.2)", out)
        self.ok("render", "--check")

    def test_the_same_id_twice_counts_once(self):
        self.three()
        self.ok("accept", "2", "--except", "2.2", "--except", " 2.2", "--source", SOURCE)
        self.assertEqual(list(rec.parse(self.read("spec", NAME_2)).adds), ["2.1", "2.3"])
        self.assertEqual(list(rec.parse(self.read("spec", "proposed",
                                                  "0003-dumps-are-bounded.md")).adds), ["3.1"])

    def test_without_except_accept_is_unchanged(self):
        self.three()
        text = self.read("spec", "proposed", NAME_2)
        self.ok("accept", "2", "--source", SOURCE)
        self.assertEqual(self.read("spec", NAME_2), self.frozen(text))
        self.assertEqual(self.drafts(), [])


class Line2(Base):
    """Section 3 line 2 and R2, R4: the retirements go with a cut; every statement cut."""

    def retiring(self):
        self.first()
        self.propose(TITLE, "Transport", "- 2.1 %s\n- 2.2 %s\n- retires 1.2\n" % (SB, SC))

    def test_the_retirement_is_in_the_new_draft_alone(self):
        self.retiring()
        out = self.ok("accept", "2", "--except", "2.2", "--source", SOURCE)
        frozen = self.read("spec", NAME_2)
        self.assertNotIn("retires", frozen)
        self.assertEqual(self.log()[-1]["retires"], [])
        self.assertIn("1.2", self.read("SPEC.md"))
        self.assertIn("## Statements\n- 3.1 %s\n- retires 1.2\n" % SC,
                      self.read("spec", "proposed", "0003-dumps-are-bounded.md"))
        self.assertIn("Left in draft spec record 3: retires 1.2 (was in spec record 2)\n", out)
        self.assertNotIn("removed", out)
        self.ok("accept", "3", "--source", SOURCE)
        self.assertNotIn("1.2 ", self.read("SPEC.md"))

    def test_every_statement_cut_leaves_the_draft_as_it_is(self):
        self.retiring()
        self.propose("Queue bound", "Queue", "- 3.1 %s\n" % SD)
        text = self.read("spec", "proposed", NAME_2)
        out = self.ok("accept", "2", "3", "--except", "2.1", "--except", "2.2",
                      "--source", SOURCE)
        self.assertEqual(self.read("spec", "proposed", NAME_2), text)
        self.assertEqual(self.drafts(), [NAME_2])
        self.assertEqual(out, "Recorded: spec record 3.\n  3.1 added: %s\nNot accepted: spec "
                         "record 2, every statement it adds left out; its draft stays as it "
                         "is.\n" % SD)
        self.ok("render", "--check")

    def test_the_preview_lists_what_is_left_for_a_draft(self):
        self.retiring()
        self.propose("Queue bound", "Queue", "- 3.1 %s\n" % SD)
        before = self.listing()
        out = self.ok("accept", "2", "3", "--except", "2.1", "--preview")
        self.assertEqual(self.listing(), before)
        self.assertTrue(out.startswith("Accept: 2 spec records, 2 statements.\n"), out)
        self.assertIn("\nleft in a draft: 2.1 %s\nleft in a draft: retires 1.2\n--- SPEC.md\n"
                      % SB, out)
        self.assertNotIn("Left in draft", out)
        out = self.ok("accept", "2", "3", "--except", "2.1", "--except", "2.2", "--preview")
        self.assertIn("\nleft in a draft: 2.1 %s\nleft in a draft: 2.2 %s\nleft in a draft: "
                      "retires 1.2\n" % (SB, SC), out)
        self.assertTrue(out.endswith("Not accepted: spec record 2, every statement it adds "
                                     "left out; its draft stays as it is.\n"), out)
        self.assertEqual(self.listing(), before)


class Line3(Base):
    """Section 3 line 3 and R5: each refusal leaves the checkout's listing and bytes equal."""

    def test_each_refusal(self):
        self.three()
        self.propose("Queue bound", "Queue", "- 3.1 %s\n" % SD)
        none = "accept: --except %s names no statement that a draft of the batch adds."
        for mode in (["--source", SOURCE], ["--preview"]):
            for argv, code, said in (
                    (["2", "--except", "two"], 2,
                     "accept: --except 'two' is not a statement id N.K; nothing written\n"),
                    (["2", "--except", "2.1.1"], 2, "is not a statement id N.K"),
                    (["2", "--except", "3.1"], 1, none % "3.1" + " Nothing written.\n"),
                    (["2", "--except", "1.2"], 1, none % "1.2"),
                    (["2", "--except", "2.7"], 1, none % "2.7"),
                    (["2", "3", "--except", "2.7", "--except", "4.1"], 1,
                     "accept: --except 2.7 names no statement that a draft of the batch adds. "
                     "--except 4.1 names no statement that a draft of the batch adds. "
                     "Nothing written.\n"),
                    (["2", "2", "--except", "2.7"], 1,
                     "accept: Spec record 2 is named twice in the batch. Nothing written.\n"),
                    (["3", "--except", "3.1"], 1, "accept: every spec record of the batch is "
                     "left with no added statement; nothing written\n"),
                    (["2", "--except", "2.1", "--except", "2.2", "--except", "2.3"], 1,
                     "every spec record of the batch is left with no added statement")):
                with self.subTest(argv=argv, mode=mode):
                    self.refused(["accept"] + argv + mode, code, said)
            self.refused(["accept", "2"] + mode + ["--except"], 2,
                         "accept: --except needs a value; agentik spec accept --help\n")

    def test_a_cut_draft_the_parser_refuses(self):
        self.three()
        self.write("spec/proposed/0003-broken.md", store.skeleton(
            3, "Broken", "Queue", DATE, None, ["- 3.1 %s" % SD, "* not an operation"]))
        p = self.refused(["accept", "2", "3", "--except", "3.1", "--source", SOURCE], 1,
                         "accept: --except 3.1: Spec record 3: ")
        said = p.stderr.decode("utf-8")
        self.assertIn("spec/proposed/0003-broken.md", said)
        self.assertNotIn("names no statement", said)

    def test_a_new_draft_that_would_be_refused_refuses_the_batch(self):
        self.three()
        self.write(FILE, WINDOW)
        self.write("spec/proposed/" + NAME_2, self.read("spec", "proposed", NAME_2).replace(
            "- 2.3 %s" % SC, "- 2.3 `spoold` MUST close the window."))
        for mode in (["--source", SOURCE],):
            self.refused(["accept", "2", "--except", "2.3"] + mode, 1,
                         "accept: the draft for the statements left out of spec record 2 would "
                         "be refused: Statement 3.1 is refused: the retired term 'window' (name "
                         "the concrete phase). Nothing written.\n")
        out = self.ok("accept", "2", "--except", "2.3", "--preview")
        self.assertIn("left in a draft: 2.3 `spoold` MUST close the window.\n", out)

    def test_the_preview_writes_nothing(self):
        self.three()
        before = self.listing()
        out = self.ok("accept", "2", "--except", "2.2", "--preview")
        self.assertEqual(self.listing(), before)
        self.assertTrue(out.startswith("Accept: 1 spec record, 2 statements.\n"), out)
        self.assertIn("  2.1 %s\n  2.3 %s\n  rewords 1.1\nleft in a draft: 2.2 %s\n--- SPEC.md"
                      % (SA, SC, SB), out)


class TheNewDraft(Base):
    """R3: the new draft's number, its front matter, its check and its acceptance."""

    def test_its_number_comes_after_a_draft_outside_the_batch(self):
        self.three()
        self.propose("Queue bound", "Queue", "- 3.1 %s\n" % SD)
        out = self.ok("accept", "2", "--except", "2.3", "--source", SOURCE)
        self.assertEqual(self.drafts(), ["0003-queue-bound.md", "0004-dumps-are-bounded.md"])
        self.assertIn("Left in draft spec record 4: 4.1 (was 2.3) %s\n" % SC, out)
        self.ok("accept", "3", "4", "--source", SOURCE)

    def test_its_number_is_never_below_first_number(self):
        self.three()
        self.write("SPEC.md", self.read("SPEC.md").replace("format: spec/1\n",
                                                           "format: spec/1\nfirst-number: 40\n"))
        self.ok("accept", "2", "--except", "2.3", "--source", SOURCE)
        self.assertEqual(self.drafts(), ["0040-dumps-are-bounded.md"])
        self.assertIn("first-number: 40\n", self.read("SPEC.md"))
        self.ok("render", "--check")

    def test_its_number_in_a_store_made_by_adopt(self):
        """The store `adopt` makes holds `first-number`, here above the highest number taken:
        the new draft takes the number `propose` gives after the batch, as a twin store that
        accepts the whole draft shows."""
        with open(NINE, "rb") as fh:
            export = json.loads(fh.read().decode("utf-8"))
        export["next"] = 15
        saved = os.path.join(self.tmp, "export.json")
        with open(saved, "wb") as fh:
            fh.write(json.dumps(export).encode("utf-8"))
        drafting = ["propose", "--title", TITLE, "--area", "Transport", "--statement", SB,
                    "--statement", SC]
        twin = self.checkout("twin")
        for top in (self.repo, twin):
            self.ok("adopt", saved, cwd=top)
            self.assertIn("first-number: 15\n", self.read_at(top, "SPEC.md"))
            given = self.ok(*drafting, cwd=top)
            self.assertTrue(given.startswith("propose: wrote spec/proposed/0015-"), given)
        self.ok("accept", "15", "--source", SOURCE, cwd=twin)
        given = self.ok("propose", "--title", TITLE, "--area", "Transport", "--statement", SC,
                        cwd=twin)
        self.assertTrue(given.startswith("propose: wrote spec/proposed/0016-"), given)
        out = self.ok("accept", "15", "--except", "15.2", "--source", SOURCE)
        self.assertEqual(self.drafts(), ["0016-dumps-are-bounded.md"])
        self.assertIn("Left in draft spec record 16: 16.1 (was 15.2) %s\n" % SC, out)
        self.ok("render", "--check")
        self.ok("accept", "16", "--source", SOURCE)
        self.ok("render", "--check")

    def read_at(self, top, *parts):
        with open(os.path.join(top, *parts), "rb") as fh:
            return fh.read().decode("utf-8")

    def test_its_front_matter_copies_the_adr_key_and_holds_no_source(self):
        self.first()
        self.propose(TITLE, "Transport", None, "--adr", "7")
        rel = self.draft(2)
        text = self.read(rel)
        self.write(rel, text[:text.index("Replace this line")] + THREE)
        self.ok("accept", "2", "--except", "2.2", "--except", "2.3", "--source", SOURCE)
        made = self.read("spec", "proposed", "0003-dumps-are-bounded.md")
        self.assertEqual(made, "---\nspec: 3\ntitle: %s\nstatus: proposed\narea: Transport\n"
                         "date: %s\nadr: 7\n---\n# Spec record 3: %s\n\n## Statements\n"
                         "- 3.1 %s (replaces 1.2)\n- 3.2 %s\n" % (TITLE, DATE, TITLE, SB, SC))
        self.assertEqual(rec.parse(self.read("spec", NAME_2)).adr, 7)
        self.ok("accept", "3", "--source", SOURCE)
        self.assertEqual(rec.parse(self.read("spec", "0003-dumps-are-bounded.md")).adr, 7)

    def test_it_is_checked_against_the_state_the_batch_leaves(self):
        self.three()
        self.propose("Queue bound", "Queue", "- retires 1.2\n")
        self.refused(["accept", "2", "3", "--except", "2.2", "--source", SOURCE], 1,
                     "accept: the draft for the statements left out of spec record 2 would be "
                     "refused: Spec record 4 removes 1.2, which is not in force. Nothing "
                     "written.\n")
        self.refused(["accept", "2", "3", "--source", SOURCE], 1,
                     "accept: Spec record 3 removes 1.2, which is not in force.")

    def test_a_retired_term_in_a_cut_statement_refuses_the_batch(self):
        self.three()
        self.write(FILE, WINDOW)
        rel = os.path.join("spec", "proposed", NAME_2)
        self.write(rel, self.read(rel).replace(SC, "`spoold` MUST close the window."))
        self.refused(["accept", "2", "--except", "2.3", "--source", SOURCE], 1,
                     "Statement 3.1 is refused: the retired term 'window'")
        self.refused(["accept", "2", "--source", SOURCE], 1,
                     "accept: Statement 2.3 is refused: the retired term 'window'")
        # the preview builds no draft, so it checks none
        self.assertIn("left in a draft: 2.3 `spoold` MUST close the window.\n",
                      self.ok("accept", "2", "--except", "2.3", "--preview"))

    def test_a_record_with_a_coverage_section_is_refused_cut_or_not(self):
        # the source's test of a coverage section under `--except` (d67a Fixes n9)
        self.first()
        self.propose(TITLE, "Transport", THREE + "\n## Coverage\n- 2.1 to 2.3: The dump.\n")
        for argv in (["2", "--preview"], ["2", "--source", SOURCE, "--except", "2.2"],
                     ["2", "--preview", "--except", "2.2"]):
            with self.subTest(argv=argv):
                self.refused(["accept"] + argv, 1, "Spec record 2 holds a `## Coverage` "
                             "section, which only `agentik spec adopt` writes. Nothing written.")


class TheWriter(Base):
    """R1, R3: the frozen records and the new draft in one write, all or none."""

    def test_a_write_cut_at_each_rename_leaves_nothing(self):
        self.three()
        before = self.listing()
        steps = 0
        while True:
            steps += 1
            real, calls = os.replace, []

            def failing(src, dst, _calls=calls, _at=steps):
                _calls.append(dst)
                if len(_calls) == _at:
                    raise OSError(28, "No space left on device")
                return real(src, dst)
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, self.env, clear=True), \
                    mock.patch("os.replace", failing):
                code = store.main("accept", ["2", "--except", "2.2", "--source", SOURCE,
                                             "--repo", self.repo], out, err,
                                  env=dict(self.env))
            if code == 0:
                break
            self.assertEqual(code, 2, err.getvalue())
            self.assertEqual(self.listing(), before, steps)
        self.assertGreater(steps, 3)
        self.assertTrue(any("0003-" in dst for dst in calls))
        self.assertEqual(self.drafts(), ["0003-dumps-are-bounded.md"])
        self.ok("render", "--check")


if __name__ == "__main__":
    unittest.main()
