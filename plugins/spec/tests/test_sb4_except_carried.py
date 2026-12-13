"""Packet sb4-except R11: the ledger tool's tests of `accept --except` at 71f80f4, carried with
this tool's verb names and exit codes (a refused batch is 1 here), each fixture made by
`propose` and `accept`. A spec record has no context section, so the sentence the source writes
there is asserted on the output. Carried, by source class: d54 `R3` 8 of 8; s4f2 `R5Cut` 4 of
5; c6 `R1Twice` 3 of 3 and `R2Retires` 2 of 2; d67a `Fixes` n9's coverage half, in
test_sb4_except. No subject in a store: s4f2 `R5Cut`'s skill page, d67a n9's conversion draft,
a1 `Flow`'s prose ADR and d56 `ReviewOne`'s preference keys (test_sb4_except carries the `adr`
key in their place)."""

import io
import os
import unittest
from unittest import mock

from spec import store
from tests.test_sb1_store import DATE, SOURCE, Temp

S11 = "`spoold` MUST listen on `spool.sock` alone."
S12 = "`spoold` MUST refuse a job past `max_bytes`."
S21 = "`spoold` MUST keep at most `max_jobs` jobs queued."
S31 = "`spoold` MUST write each job to `queue/` first."
S41 = "`spoold` MUST answer a full queue with `queue_full`."
S42 = "`spoold` MUST exit 75 when its queue is full."
S51 = "`spoold` MUST keep `queue/` on local disk."
S52 = "`spoold` MUST keep at most `max_jobs` jobs queued per printer."
X6 = "`spoold` SHOULD sync `queue/` on each write."
Y6 = "`spoold` MUST refuse a job past `max_bytes` with `too_large`."
DRAFTS = (
    ("Spool socket", "Spool", "- 1.1 %s\n- 1.2 %s\n" % (S11, S12)),
    ("Queue bound", "Queue", "- 2.1 %s\n" % S21),
    ("Queue on disk", "Queue", "- 3.1 %s\n- retires 1.1\n- retires 1.2 (unbuilt)\n" % S31),
    ("A full queue has its own exit status", "CLI", "- 4.1 %s\n- 4.2 %s\n" % (S41, S42)),
    ("Queue bound kept", "Queue", "- 5.1 %s\n- 5.2 %s (rewords 2.1)\n" % (S51, S52)),
    ("Sizes", "Spool", "- 6.1 %s\n- 6.2 %s (rewords 1.2)\n- retires 1.1\n" % (X6, Y6)),
)
TWICE = "accept: Spec record %d is named twice in the batch. Nothing written.\n"
NOT_ACCEPTED = ("Not accepted: spec record %d, every statement it adds left out; its draft "
                "stays as it is.\n")


class Base(Temp):
    def made(self, accept=(1,), broken=False):
        """Drafts 1 to 6 of DRAFTS, `accept` accepted; draft 7 a draft the parser refuses
        where `broken`."""
        for title, area, lines in DRAFTS:
            self.propose(title, area, lines)
        for number in accept:
            self.ok("accept", str(number), "--source", SOURCE)
        if broken:
            self.propose("Broken", "Spool", "- 7.1 %s\n* not an operation\n" % S51)
        return self.repo

    def drafts(self):
        return sorted(os.listdir(self.path("spec", "proposed")))

    def said(self, argv, code=1):
        p = self.run_tool(*argv)
        self.assertEqual(p.returncode, code, (p.stdout, p.stderr))
        self.assertEqual(p.stdout, b"")
        return p.stderr.decode("utf-8")

    def refused_said(self, *argv):
        before = self.listing()
        said = self.said(["accept"] + list(argv))
        self.assertEqual(self.listing(), before)
        return said


class R3(Base):
    """d54 R3: `accept --except` and its edges."""

    def test_r3_accept_except(self):
        self.made()
        out = self.ok("accept", "3", "4", "--except", "4.2", "--source", SOURCE)
        four = self.read(self.draft_frozen(4))
        self.assertIn("- 4.1 " + S41, four)
        self.assertNotIn("4.2", four)
        seven = self.read("spec", "proposed", "0007-a-full-queue-has-its-own-exit-status.md")
        self.assertIn("- 7.1 %s\n" % S42, seven)
        self.assertIn("Statement 4.2 was left out of spec record 4 at its acceptance on %s."
                      % DATE, out)
        self.assertIn("area: CLI\n", seven)
        view = self.read("SPEC.md")
        self.assertIn("3.1", view)
        self.assertIn(S41, view)
        self.assertNotIn(S42, view)
        self.assertIn("Recorded: spec record 3, spec record 4.\n", out)
        self.assertIn("Left in draft spec record 7: 7.1 (was 4.2) %s\n" % S42, out)
        self.ok("render", "--check")
        self.ok("accept", "7", "--source", SOURCE)
        self.assertIn(S42, self.read("SPEC.md"))

    def draft_frozen(self, number):
        found = [n for n in os.listdir(self.path("spec")) if n.startswith("%04d-" % number)]
        self.assertEqual(len(found), 1, found)
        return os.path.join("spec", found[0])

    def test_r3_edges_only_statement_left_out(self):
        self.made()
        two = os.path.join("spec", "proposed", "0002-queue-bound.md")
        before = self.read(two)
        out = self.ok("accept", "2", "3", "--except", "2.1", "--source", SOURCE)
        self.assertEqual(self.read(two), before)
        self.assertIn("Recorded: spec record 3.\n", out)
        self.assertIn(NOT_ACCEPTED % 2, out)
        self.assertNotIn("Left in draft", out)
        self.assertEqual([n[:4] for n in self.drafts()], ["0002", "0004", "0005", "0006"])

    def test_r3_edges_removals_alone_not_accepted(self):
        self.made()
        three = os.path.join("spec", "proposed", "0003-queue-on-disk.md")
        before = self.read(three)
        out = self.ok("accept", "3", "4", "--except", "3.1", "--source", SOURCE)
        self.assertEqual(self.read(three), before)
        self.assertIn("Recorded: spec record 4.\n", out)
        self.assertNotIn("removed", out)
        self.assertNotIn("Left in draft", out)
        self.assertIn(NOT_ACCEPTED % 3, out)
        self.assertEqual([n[:4] for n in self.drafts()], ["0002", "0003", "0005", "0006"])
        said = self.refused_said("3", "--except", "3.1", "--source", SOURCE)
        self.assertIn("every spec record of the batch is left with no added statement", said)

    def test_r3_edges_reviewers_case(self):
        self.made()
        said = self.refused_said("3", "4", "--except", "3.1", "--except", "4.1", "--except",
                                 "4.2", "--source", SOURCE)
        self.assertIn("every spec record of the batch is left with no added statement", said)

    def test_r3_edges_except_names_no_draft(self):
        self.made()
        for argv in (["--except", "8.1", "--source", SOURCE],
                     ["--except", "4.2", "--except", "3.7", "--source", SOURCE],
                     ["--except", "ten", "--source", SOURCE], ["--except", "5.1", "--preview"]):
            with self.subTest(argv=argv):
                before = self.listing()
                p = self.run_tool("accept", "3", "4", *argv)
                self.assertEqual(p.returncode, 2 if "ten" in argv else 1, p.stderr)
                self.assertIn("--except", p.stderr.decode("utf-8"))
                self.assertEqual(self.listing(), before)
        self.assertIn("--except 8.1 names no statement that a draft of the batch adds",
                      self.refused_said("3", "4", "--except", "8.1", "--source", SOURCE))

    def test_r3_edges_rewords_kept(self):
        self.made(accept=(1, 2))
        out = self.ok("accept", "5", "--except", "5.2", "--source", SOURCE)
        made = self.read("spec", "proposed", "0007-queue-bound-kept.md")
        self.assertIn("- 7.1 %s (rewords 2.1)\n" % S52, made)
        self.assertIn("Left in draft spec record 7: 7.1 (was 5.2) %s\n" % S52, out)
        self.ok("accept", "7", "--source", SOURCE)
        self.assertIn(S52, self.read("SPEC.md"))

    def test_r3_edges_preview(self):
        self.made()
        before = self.listing()
        out = self.ok("accept", "3", "4", "--except", "4.2", "--preview")
        self.assertEqual(self.listing(), before)
        self.assertTrue(out.startswith("Accept: 2 spec records, 2 statements.\n"), out)
        self.assertIn("\nleft in a draft: 4.2 %s\n--- SPEC.md" % S42, out)

    def test_r3_edges_all_or_none(self):
        self.made()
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
                code = store.main("accept", ["3", "4", "--except", "4.2", "--source", SOURCE,
                                             "--repo", self.repo], out, err, env=dict(self.env))
            if code == 0:
                break
            self.assertEqual(code, 2, out.getvalue() + err.getvalue())
            self.assertEqual(self.listing(), before, steps)
        self.assertGreater(steps, 5)
        self.assertTrue(any("0007-" in d for d in calls))


class R5Cut(Base):
    """s4f2 R5: a cut into a draft the parser refuses, and the retirements of a cut record."""

    def test_r5_except_into_an_unparsable_draft(self):
        self.made(broken=True)
        said = self.refused_said("3", "7", "--except", "7.1", "--source", SOURCE)
        self.assertIn("not an operation", said)
        self.assertIn("0007-broken.md", said)
        self.assertNotIn("names no statement", said)

    def test_r5_preview_left_line_for_a_whole_record(self):
        self.made()
        before = self.listing()
        out = self.ok("accept", "3", "4", "--except", "3.1", "--preview")
        self.assertEqual(self.listing(), before)
        self.assertIn("\nleft in a draft: 3.1 %s\nleft in a draft: retires 1.1\n"
                      "left in a draft: retires 1.2 (unbuilt)\n--- SPEC.md" % S31, out)
        self.assertIn("Not accepted: spec record 3, every statement it adds left out", out)

    def test_r5_partial_cut_keeps_its_own_removals(self):
        self.made()
        out = self.ok("accept", "6", "--except", "6.1", "--source", SOURCE)
        self.assertIn("  6.2 added: %s\n" % Y6, out)
        self.assertIn("  1.2 removed: reworded as 6.2\n", out)
        self.assertNotIn("1.1 removed", out)
        self.assertIn("Left in draft spec record 7: 7.1 (was 6.1) %s\n" % X6, out)
        self.assertIn("Left in draft spec record 7: retires 1.1 (was in spec record 6)\n", out)
        self.assertIn("- 1.1 ", self.read("SPEC.md"))
        self.assertNotIn("retires 1.1", self.read("spec", "0006-sizes.md"))
        seven = self.read("spec", "proposed", "0007-sizes.md")
        self.assertIn("- 7.1 %s\n- retires 1.1\n" % X6, seven)
        self.ok("render", "--check")
        self.ok("accept", "7", "--source", SOURCE)
        self.assertNotIn("- 1.1 ", self.read("SPEC.md"))

    def test_r5_partial_cut_preview(self):
        self.made()
        out = self.ok("accept", "6", "--except", "6.1", "--preview")
        self.assertIn("\nleft in a draft: 6.1 %s\nleft in a draft: retires 1.1\n" % X6, out)
        self.assertIn("  rewords 1.2\n", out)


class R1Twice(Base):
    """c6 N1: a number named twice is reported before any fault of a `--except` cut."""

    def test_r1_twice_before_a_statement_the_draft_lacks(self):
        self.made()
        for mode in (["--source", SOURCE], ["--preview"]):
            with self.subTest(mode=mode):
                said = self.refused_said("3", "3", "--except", "3.7", *mode)
                self.assertIn(TWICE % 3, said)
                self.assertNotIn("names no statement", said)

    def test_r1_twice_before_each_cut_fault(self):
        self.made(broken=True)
        cases = {
            "not an id": ("3", "--except", "nine"),
            "every statement cut": ("3", "--except", "3.1"),
            "an unparsable draft": ("7", "--except", "7.1"),
        }
        for name, (number, flag, ident) in sorted(cases.items()):
            for mode in (["--source", SOURCE], ["--preview"]):
                with self.subTest(case=name, mode=mode):
                    said = self.refused_said(number, number, flag, ident, *mode)
                    self.assertEqual(said, TWICE % int(number))

    def test_r1_twice_among_others(self):
        self.made()
        said = self.refused_said("3", "4", "3", "--except", "4.7", "--preview")
        self.assertEqual(said, TWICE % 3)


class R2Retires(Base):
    """c6 N2: a record whose every statement `--except` cuts keeps its `retires` lines in its
    draft, and the preview says they go to the draft."""

    def test_r2_preview_lists_the_retires_lines(self):
        self.made()
        before = self.listing()
        out = self.ok("accept", "2", "3", "--except", "3.1", "--preview")
        self.assertEqual(self.listing(), before)
        self.assertIn("\nleft in a draft: 3.1 %s\nleft in a draft: retires 1.1\n"
                      "left in a draft: retires 1.2 (unbuilt)\n--- SPEC.md" % S31, out)
        self.assertIn("Not accepted: spec record 3, every statement it adds left out", out)

    def test_r2_preview_matches_what_is_written(self):
        self.made()
        draft = os.path.join("spec", "proposed", "0006-sizes.md")
        text = self.read(draft)
        out = self.ok("accept", "2", "6", "--except", "6.1", "--except", "6.2", "--preview")
        self.assertIn("\nleft in a draft: 6.1 %s\nleft in a draft: 6.2 %s\n"
                      "left in a draft: retires 1.1\n--- SPEC.md" % (X6, Y6), out)
        out = self.ok("accept", "2", "6", "--except", "6.1", "--except", "6.2",
                      "--source", SOURCE)
        self.assertIn("Not accepted: spec record 6, every statement it adds left out", out)
        self.assertEqual(self.read(draft), text)
        self.assertIn("- retires 1.1\n", text)


if __name__ == "__main__":
    unittest.main()
