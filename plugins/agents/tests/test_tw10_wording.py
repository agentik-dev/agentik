#!/usr/bin/python3
"""Row tw10-wording's suite: the prompt line's phases counted (n192), `resume.budget` at a need of
0 and `resume.from` for a base the repository lacks (n212, n211), a line or paragraph separator
escaped in a helper's `last` (n194), `verify.py`'s header, the tool's note and the resume's prompt
after `check-no-start` (n241), and the skill's and the README's words on the probes and on `dirs`
(n220, n241).
    python3 tests/test_tw10_wording.py [Class]
No test starts claude; `BaseTest` plans a resumed job in al25's temporary repository.
"""
import hashlib
import os
import sys
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "plugin", "lib"))
sys.path.insert(0, HERE)
import test_al25_checkpoint_resume as al25  # noqa: E402  (its repository and lane)
from apilane import job as J  # noqa: E402
from apilane import messages as M  # noqa: E402
from apilane import report as R  # noqa: E402
from apilane import resume as RES  # noqa: E402
from apilane import run as RUN  # noqa: E402
from apilane import verify as V  # noqa: E402
from apilane import write as W  # noqa: E402

SKILL = os.path.join(REPO, "plugin", "skills", "api-lane", "SKILL.md")
DESCRIPTION = ('description: "Load before an API-lane job: `agentik agents fanout plan` checks it, '
               'then start, watch, resume."\n')


def flat(*rel):
    with open(os.path.join(REPO, *rel), encoding="utf-8") as fh:
        return " ".join(fh.read().split())


class TypesTest(unittest.TestCase):
    """n192: a phase several writers share is counted once, so the line is bounded by the
    phases, not by the writers."""

    def test_one_phase_each_reads_as_at_main(self):
        self.assertEqual(R._types(["implement"]), "implement")
        self.assertEqual(R._types(["implement"], ["check"]), "implement: check")
        self.assertEqual(R._types(["implement", "implement", "explore"], ["check", "turn", None]),
                         "2 implement: check/turn, 1 explore")

    def test_a_shared_phase_is_counted(self):
        names = ["implement"] * 8
        phases = ["turn", "turn", "check", "turn", "screen", "turn", "check", "turn"]
        self.assertEqual(R._types(names, phases), "8 implement: 5 turn/2 check/1 screen")

    def test_the_line_is_bounded_by_the_phases(self):
        names = ["implement"] * 200 + ["mend"] * 100
        phases = [R.PHASES[k % len(R.PHASES)] for k in range(300)]
        got = R._types(names, phases)
        self.assertLess(len(got), 200, got)
        self.assertTrue(got.startswith("200 implement: 29 queued/29 worktree/"), got)


class ResumeSentenceTest(unittest.TestCase):
    """n212: a need of 0 is not said; n211: the sentence for a base the repository lacks."""

    def test_a_need_of_0_is_not_said(self):
        got = M.say("resume.budget", id="c0", left_usd=0.0, need_usd=0.0, spent_usd=5.0,
                    budget_usd=5.0)
        self.assertEqual(got, "agentik agents fanout resume: job c0 has $0.00 of its $5.00 left "
                              "after the $5.00 its helpers booked. Nothing ran; give the new job "
                              "its budget with --budget-usd.")

    def test_a_need_above_0_reads_as_at_main(self):
        got = M.say("resume.budget", id="c0", left_usd=1.0, need_usd=3.0, spent_usd=4.0,
                    budget_usd=5.0)
        self.assertEqual(got, "agentik agents fanout resume: job c0 has $1.00 of its $5.00 left "
                              "after the $4.00 its helpers booked, under the $3.00 the helpers to "
                              "resume need. Nothing ran; give the new job its budget with "
                              "--budget-usd.")

    def test_the_base_the_repository_lacks(self):
        got = M.say("resume.from", sha="0" * 40, id="c0", repo="/r")
        self.assertEqual(got, "agentik agents fanout resume: the base %s of job c0 is not in /r. "
                              "Nothing ran; the old job's records name a commit this repository "
                              "no longer holds." % ("0" * 40))


class BaseTest(al25.Resume):
    """n211: a resumed job whose base the repository lacks is refused as `resume.from`."""

    def test_a_base_the_repository_lacks_is_resume_from(self):
        res = {"from": "c0", "first": "c0", "base": "0" * 40, "kept": []}
        with self.assertRaises(W.WriteError) as e:
            W.plan(J.from_obj(al25.obj(None, repo=self.repo, id="c0-r2", resume=res)),
                   self.lane(), self.roots)
        self.assertEqual((e.exception.code, e.exception.fields.get("sha"),
                          e.exception.fields.get("id")), ("resume.from", "0" * 40, "c0"))
        self.assertIn("the old job's records name a commit",
                      M.say(e.exception.code, **e.exception.fields))


class LastTest(unittest.TestCase):
    """n194: a line or paragraph separator is escaped as a control character is."""

    def test_a_separator_is_escaped(self):
        self.assertEqual(RUN.shown("a\u2028b\u2029c\x1bd\x9be"),
                         "a\\u2028b\\u2029c\\x1bd\\x9be")

    def test_other_text_reads_as_at_main(self):
        self.assertEqual(RUN.shown("Edit a.py \u00e9\t"), "Edit a.py \u00e9\\x09")


class VerifyTextTest(unittest.TestCase):
    """n241: the header names every `why` form; the tool's note holds where the tail is empty."""

    def test_the_header_names_every_why_form(self):
        doc = " ".join(V.__doc__.split())
        for form in ("`WHYS`", "`state:<the turn's state>`", "`check-wrote:<the screen's refusal>`",
                     "`check-refused:<code>`", "`check-no-start:<exit>`"):
            self.assertIn(form, doc)

    def test_the_note_does_not_promise_a_tail(self):
        text, _bad = V.tool_text([0], [["tool"]], [{"exit": 127, "tail": "", "seconds": 0.1}],
                                 None, started=set())
        self.assertIn("where it printed any, its last lines say what was missing", text)
        self.assertNotIn("; its last lines say what was missing", text)


class NoStartResumeTest(unittest.TestCase):
    """n241: the resume's prompt after `check-no-start` says the next check ends the same way."""

    def test_the_prompt_says_the_next_check_ends_the_same_way(self):
        import tempfile
        import types as _t
        v = {"proof": "unverified", "why": "check-no-start:127", "rounds": 1,
             "commands": [{"argv": ["tool"], "exit": 127, "tail": ""}]}
        bad = RES.failed_check(_t.SimpleNamespace(state=tempfile.gettempdir()), [], "r1", v)
        text = " ".join(RES.section("j1", "/nowhere", "0" * 40, None, [], 1, bad).split())
        self.assertIn("The next check ends the same way unless the job's dirs or the command "
                      "change.", text)
        v["why"] = "rounds"
        bad = RES.failed_check(_t.SimpleNamespace(state=tempfile.gettempdir()), [], "r1", v)
        self.assertNotIn("The next check ends", RES.section("j1", "/nowhere", "0" * 40, None, [],
                                                            1, bad))


class DocsTest(unittest.TestCase):
    """n220 and n241: the skill and the README say the probes are the records', and which
    `dirs` entry is taken; the skill's description is main's, byte for byte."""

    def test_the_skill_says_the_probes_are_the_records(self):
        self.assertIn("the probes as of the CLI version on record", flat(SKILL))

    def test_the_skill_and_the_readme_say_which_dirs_entry_is_taken(self):
        for rel in (("README.md",), ("plugin", "skills", "api-lane", "SKILL.md")):
            self.assertIn("A `dirs` entry may be a folder under the home; the home itself", flat(*rel))
        self.assertIn("and a folder that holds or lies in a secret store are refused",
                      flat("README.md"))

    def test_the_skills_description_is_unchanged(self):
        with open(SKILL, encoding="utf-8") as fh:
            lines = fh.read().splitlines(True)
        self.assertEqual([ln for ln in lines if ln.startswith("description:")], [DESCRIPTION])

    def test_the_readme_is_its_source_and_its_sums_hold(self):
        with open(os.path.join(REPO, "README.md"), "rb") as fh:
            readme = fh.read()
        with open(os.path.join(REPO, "design", "readme", "source.md"), "rb") as fh:
            self.assertEqual(fh.read(), readme)
        digest = hashlib.sha256(readme).hexdigest()
        with open(os.path.join(REPO, "design", "readme", "rendered.sha256")) as fh:
            self.assertEqual(fh.read(), "%s  design/readme/source.md\n%s  README.md\n"
                             % (digest, digest))


if __name__ == "__main__":
    unittest.main()
