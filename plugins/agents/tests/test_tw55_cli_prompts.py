#!/usr/bin/python3
"""Row tw55-cli-prompts: the CLI's resume prompt and its text-mode fix lines: n368, n391.

n368: a `fanout resume` that is not a dry run and has no `--yes`, on a job whose every helper is
kept and whose killed lane left a check's group running, states the group and asks before it
signals it, as the other resume prompts ask; with no terminal it refuses as they do (exit 2), and
under `--json` its one object is the `yes.need` refusal; `--yes` ends the group as before.
n391: `fanout stop` and `--detach` end a refusal in text mode with one line `fix: <command>`, the
`fix` the `--json` object carries.

Run as `python3 tests/test_tw55_cli_prompts.py [Class]`. Stdlib, 3.9.
"""

import io
import json
import os
import sys
import time
import types
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_tw30_run_followups as tw30  # noqa: E402  (a plain job's detach)
import test_tw35_fanout_cli as tw35  # noqa: E402  (the detach's timeout)
import test_tw40_check_group as tw40  # noqa: E402  (a check group's record)
from test_tw16_resume_next import RUNS  # noqa: E402
from apilane import cli as CLI  # noqa: E402
from apilane import messages as MSG  # noqa: E402
from _timing import scaled  # noqa: E402


class _Tty(io.StringIO):
    def isatty(self):
        return True


class AskTest(tw40.Base):
    """n368: `resume.done` with a running group asks before it signals."""

    def trial(self):
        job = self.no_check()
        kid, at = self.kid()
        self.plant(tw40.beside(self.folder(job.id + "-trial")), {"pid": kid.pid, "at": at})
        return job, kid

    def main(self, *argv, stdin):
        out, err = io.StringIO(), io.StringIO()
        parts = CLI.Parts()
        parts.alive, parts.wall_backend = (lambda pid, started: False), (lambda: "test")
        with mock.patch.object(CLI, "agents_cli", None), \
                mock.patch("apilane.config.lane", lambda *a, **k: self.lane()):
            rc = CLI.main(["fanout", "resume"] + list(argv), roots=self.roots, parts=parts,
                          stdin=stdin, stdout=out, stderr=err)
        return rc, out.getvalue().splitlines(), err.getvalue()

    def still(self, kid):
        time.sleep(0.3)
        self.assertIsNone(kid.poll(), "the group was signalled")

    def test_n368_no_answer_leaves_the_group_running(self):
        job, kid = self.trial()
        rc, lines, err = self.main(job.id, stdin=_Tty("n\n"))
        self.assertEqual((rc, lines), (1, []), err)
        self.assertIn("process group %d running: a resume that is not a dry run ends it."
                      % kid.pid, err)
        self.assertIn(MSG.say("ask.end").rstrip("\n"), err)
        self.assertTrue(err.endswith(MSG.say("no.end", id=job.id) + "\n"), err)
        self.still(kid)

    def test_n368_yes_at_the_terminal_ends_the_group(self):
        job, kid = self.trial()
        rc, _lines, err = self.main(job.id, stdin=_Tty("y\n"))
        self.assertEqual(rc, 0, err)
        self.assertIn(MSG.say("ask.end").rstrip("\n"), err)
        self.assertIn("; %s-trial's check left process group %d: ended." % (job.id, kid.pid), err)
        self.assertIsNotNone(kid.wait(scaled(5)))

    def test_n368_with_no_terminal_it_refuses_as_the_other_prompts(self):
        job, kid = self.trial()
        rc, lines, err = self.main(job.id, stdin=io.StringIO("y\n"))
        self.assertEqual((rc, lines), (2, []), err)
        self.assertTrue(err.endswith(MSG.say("yes.need") + "\n"), err)
        self.assertNotIn(MSG.say("ask.end").rstrip("\n"), err)
        self.still(kid)

    def test_n368_under_json_the_one_object_is_the_yes_need_refusal(self):
        job, kid = self.trial()
        rc, lines, err = self.main(job.id, "--json", stdin=_Tty("y\n"))
        self.assertEqual((rc, len(lines)), (2, 1), err)
        got = json.loads(lines[0])
        seen = "agentik agents fanout resume %s --dry-run --json" % job.id
        self.assertEqual((got["code"], got["text"], got["fix"]), (
            "yes.need", MSG.say("yes.need.json", plan=seen),
            "add --yes to run the job; %s shows what it would run" % seen))
        self.still(kid)

    def test_n368_with_yes_the_group_is_ended_with_no_prompt(self):
        job, kid = self.trial()
        rc, lines, err = self.main(job.id, "--yes", "--json", stdin=_Tty(""))
        self.assertEqual((rc, json.loads(lines[0])["code"]), (0, "resume.done"), err)
        self.assertNotIn(MSG.say("ask.end").rstrip("\n"), err)
        self.assertIn("; %s-trial's check left process group %d: ended." % (job.id, kid.pid), err)
        self.assertIsNotNone(kid.wait(scaled(5)))

    def test_n368_with_no_group_left_nothing_is_asked(self):
        self.no_check()
        rc, _lines, err = self.main("c1", stdin=_Tty(""))
        self.assertEqual((rc, err.strip()), (0, MSG.say("resume.done", id="c1", kept="s1, s2")))


class FixLineTest(unittest.TestCase):
    """n391: the text mode's last line is the `--json` object's `fix`."""

    def stop(self, as_json):
        run = {"id": "p1", "end": None, "start": None}
        out, err = io.StringIO(), []
        parts = types.SimpleNamespace(alive=lambda pid, started: True)
        with mock.patch.object(RUNS, "resolve", lambda *a: run), \
                mock.patch.object(RUNS, "state", lambda *a, **k: "starting"):
            rc = CLI.run_verbs(("stop", ["p1"], as_json), None, parts, out, err.append)
        return rc, out.getvalue(), err

    def test_n391_stop_says_the_fix_its_object_carries(self):
        _rc, out, _err = self.stop(True)
        fix = json.loads(out)["fix"]
        rc, out, err = self.stop(False)
        self.assertEqual((rc, out, err[-1]), (124, "", "fix: " + fix))
        self.assertEqual(len(err), 2, err)

    def test_n391_a_stop_with_no_run_says_its_fix_too(self):
        out, err = io.StringIO(), []
        parts = types.SimpleNamespace(alive=lambda pid, started: True)
        rc = CLI.run_verbs(("stop", ["p9"], False), _roots(self), parts, out, err.append)
        self.assertEqual(rc, 2)
        self.assertEqual(err[-1], "fix: " + CLI.FIXES["run.unknown"], err)

    def test_n391_wait_and_status_print_no_fix_line(self):
        out, err = io.StringIO(), []
        parts = types.SimpleNamespace(alive=lambda pid, started: True)
        rc = CLI.run_verbs(("wait", ["p9"], False), _roots(self), parts, out, err.append)
        self.assertEqual(rc, 2)
        self.assertFalse(any(e.startswith("fix: ") for e in err), err)

    def test_n391_the_detach_timeout_says_the_status_fix(self):
        case = tw35.DetachTimeoutTest("test_plain_prints_the_id_as_before")
        case.setUp()
        try:
            rc, out, err = case.slow()
        finally:
            case.doCleanups()
        self.assertEqual((rc, out), (124, "p1\n"))
        self.assertTrue(err.endswith("\nfix: agentik agents fanout status\n"), err)

    def detach(self, child):
        case = tw30.PlainDetachTest("test_without_json_a_child_that_ends_first_prints_nothing")
        case.setUp()
        try:
            got = [case.main(*flags, child=child) for flags in ((), ("--json",))]
        finally:
            case.doCleanups()
        return got

    def test_n391_a_detach_ended_says_its_fix(self):
        (rc, out, err), (_rc, jout, _e) = self.detach(
            ["/bin/sh", "-c", "cat >/dev/null; echo the child said no; exit 3"])
        self.assertEqual((rc, out), (3, ""))
        self.assertTrue(err.endswith("the child said no\nfix: %s\n" % json.loads(jout)["fix"]),
                        err)

    def lost(self, *flags):
        case = tw30.PlainDetachTest("test_without_json_a_child_that_ends_first_prints_nothing")
        case.setUp()
        try:
            line = '{"fanout": "p1", "kind": "reserve", "pid": %s}'
            child = ["/bin/sh", "-c", "cat >/dev/null; printf '%s\\n' \"$(printf '" + line
                     + "' $$)\" >> \"$1\"; echo the child reserved", "child",
                     os.path.join(case.roots.state, "usage.jsonl")]
            return case.main(*flags, child=child)
        finally:
            case.doCleanups()

    def test_n391_a_detach_lost_says_its_fix(self):
        rc, out, err = self.lost()
        jrc, jout, _e = self.lost("--json")
        self.assertEqual((rc, out, jrc), (1, "", 1))
        self.assertTrue(err.endswith("the child reserved\nfix: %s\n" % json.loads(jout)["fix"]),
                        err)


def _roots(test):
    """A home of no runs, under a temporary folder the test removes."""
    import shutil
    import tempfile
    from apilane import paths
    tmp = tempfile.mkdtemp()
    test.addCleanup(shutil.rmtree, tmp, True)
    return paths.Roots(*(os.path.join(tmp, n) for n in paths.Roots._fields))


if __name__ == "__main__":
    unittest.main()
