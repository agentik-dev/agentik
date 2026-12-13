#!/usr/bin/python3
"""Row tw27-messages' suite: the prompt line's phases counted where a split could hide and a need
under a cent not said (n254), a helper's `last` cut on an escape's bound with format characters
escaped (n255), the trial's error line without a doubled space (n260), the refused keys on a
trial's `skipped:config` line (n280), and `resume.live`'s stop for any helper of the job (n310).
    python3 tests/test_tw27_messages.py [Class]
No test starts claude or git.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "plugin", "lib"))
from apilane import messages as M  # noqa: E402
from apilane import report as R  # noqa: E402
from apilane import run as RUN  # noqa: E402
from apilane import trial as T  # noqa: E402


class TypesTest(unittest.TestCase):
    """n254: a type whose phases do not cover its writers, or a line where another type is
    counted, shows counts; one phase each, covering every writer, reads as at main."""

    def test_a_writer_with_no_phase_does_not_hide_the_split(self):
        self.assertEqual(R._types(["implement"] * 3, ["turn", "check", None]),
                         "3 implement: 1 turn/1 check")
        self.assertEqual(R._types(["implement"] * 2, ["turn"]), "2 implement: 1 turn")

    def test_one_line_holds_one_form(self):
        names = ["implement"] * 3 + ["mend"] * 2
        phases = ["turn", "turn", "check", "check", "turn"]
        self.assertEqual(R._types(names, phases), "3 implement: 2 turn/1 check, 2 mend: 1 check/1 turn")

    def test_one_phase_each_reads_as_at_main(self):
        self.assertEqual(R._types(["implement"], ["check"]), "implement: check")
        self.assertEqual(R._types(["implement", "implement", "explore"], ["check", "turn", None]),
                         "2 implement: check/turn, 1 explore")
        self.assertEqual(R._types(["explore", "review", "explore"]), "2 explore, 1 review")


class NeedTest(unittest.TestCase):
    """n254: a need that reads as $0.00 is not said."""

    def test_a_need_under_a_cent_is_not_said(self):
        for need in (0.001, 0.0049, 0, -1.0):
            got = M.say("resume.budget", id="c0", left_usd=0.0, need_usd=need, spent_usd=5.0,
                        budget_usd=5.0)
            self.assertNotIn("under the", got)
            self.assertIn("helpers booked. Nothing ran", got)

    def test_a_need_of_a_cent_is_said(self):
        got = M.say("resume.budget", id="c0", left_usd=0.0, need_usd=0.005, spent_usd=5.0,
                    budget_usd=5.0)
        self.assertIn(", under the $0.01 the helpers to resume need.", got)


class ShownTest(unittest.TestCase):
    """n255: the cut never ends inside an escape; a format character is escaped."""

    def test_the_cut_never_splits_an_escape(self):
        for text in ("a" * 118 + " ", "a" * 118 + "\x1b", "a" * 117 + "‮"):
            got = RUN.shown(text)
            self.assertEqual(got, "a" * len(text[:-1]), got)
        self.assertEqual(RUN.shown("a" * 114 + "\x1b"), "a" * 114 + "\\x1b")

    def test_a_bidirectional_control_or_an_invisible_space_is_escaped(self):
        self.assertEqual(RUN.shown("ab‮cd​⁦﻿"),
                         "ab\\u202ecd\\u200b\\u2066\\ufeff")

    def test_joiners_and_tags_stay_as_ordinary_text_needs_them(self):     # review 1 note 1
        for text in ("می‌خواهم",
                     "👨‍👩‍👧",
                     "🏴󠁧󠁢󠁿", "co­op"):
            self.assertEqual(RUN.shown(text), text)

    def test_other_text_reads_as_at_main(self):
        self.assertEqual(RUN.shown("Edit a.py é\t"), "Edit a.py é\\x09")
        self.assertEqual(RUN.shown("é" * 70), "é" * 60)
        self.assertEqual(RUN.shown("a" * 200), "a" * 120)


def trial(**fields):
    t = {"worktree": "/r/.claude/worktrees/c1-trial", "branch": "c1-trial", "head": "a" * 40,
         "merged": [], "conflicts": [], "untried": []}
    t.update(fields)
    return {"trial": t}


class TrialLinesTest(unittest.TestCase):
    """n260: one space after the error's prefix; n280: the refused keys on the branch line."""

    def test_the_error_has_one_space(self):
        lines = M.trial_lines(trial(skipped="worktree", error="fatal: a path is in the way",
                                    verify=T._verify("skipped:worktree")))
        self.assertEqual(lines[1], "trial: ended on an error: a path is in the way")

    def test_the_keys_are_named(self):
        lines = M.trial_lines(trial(skipped="config", keys=["include.path", "merge.x.driver"],
                                    merged=["c1-01"], untried=["c1-02"],
                                    verify=T._verify("skipped:config")))
        self.assertEqual(lines[0], "trial: branch c1-trial at aaaaaaa, merged 1 of 2; not verified "
                                   "(skipped:config): include.path, merge.x.driver; not tried: c1-02")

    def test_the_keys_are_cut(self):
        keys = ["include.path%03d" % k for k in range(40)]
        line = M.trial_lines(trial(skipped="config", keys=keys, merged=["c1-01"],
                                   verify=T._verify("skipped:config")))[0]
        self.assertLessEqual(len(line.split("): ", 1)[1].encode("utf-8")), M.KEYS_MAX, line)
        self.assertTrue(line.endswith(" more"), line)
        self.assertIn("include.path000, include.path001", line)

    def test_a_skip_before_a_merge_reads_as_at_main(self):
        lines = M.trial_lines(trial(skipped="config", keys=["include.path"],
                                    verify=T._verify("skipped:config")))
        self.assertEqual(lines, ["trial: skipped (config): include.path"])


class StopTest(unittest.TestCase):
    """n310: any helper id of the job (its id, a dash, digits) names the job's stop."""

    def test_any_helper_of_the_job(self):
        for running, stop in (("c1-100", "c1"), ("c1-02", "c1"), ("c1-1", "c1"),
                              ("c1-r2", "c1-r2"), ("c1-", "c1-"), ("c1-0x", "c1-0x"),
                              ("c1-١٢", "c1-١٢")):
            self.assertIn("agentik agents fanout stop %s ends it." % stop,
                          M.say("resume.live", id="c1", running=running), running)

    def test_a_job_id_ending_in_a_dash_and_digits(self):
        """n325: the job `c1-2`'s helpers name `c1-2`; `c1`'s helper `c1-2` is no helper of it."""
        for fid, running, stop in (("c1-2", "c1-2-03", "c1-2"), ("c1-2", "c1-2", "c1-2"),
                                   ("c1-2", "c1-20", "c1-20"), ("c1-2", "c1-2-x", "c1-2-x"),
                                   ("c1", "c1-2-03", "c1-2-03"), ("c1-r2", "c1-r2-01", "c1-r2")):
            self.assertIn("agentik agents fanout stop %s ends it." % stop,
                          M.say("resume.live", id=fid, running=running), (fid, running))


if __name__ == "__main__":
    unittest.main()
