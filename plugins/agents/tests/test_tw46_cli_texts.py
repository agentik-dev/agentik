#!/usr/bin/python3
"""Row tw46-cli-texts: the CLI's and messages' texts after tw39 and tw40: n374, n376, n380.

n374: both `run.starting` objects, `fanout stop`'s and `--detach`'s, carry one `fix`,
`agentik agents fanout status`. n376: `messages.money` reads a value too large for a float as not
a figure, `$?`, as `cents` does since n358. n380: a check group in state `gone` is no longer said
to have its start time changed, since that state also holds a live leader that no longer leads its
own group and a record whose `at` does not read.

Run as `python3 tests/test_tw46_cli_texts.py [Class]`. Stdlib, 3.9.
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
import test_tw35_fanout_cli as tw35  # noqa: E402  (the detach's timeout)
import test_tw40_check_group as tw40  # noqa: E402  (a check group's record)
from apilane import check as C  # noqa: E402
from apilane import cli as CLI  # noqa: E402
from apilane import messages as MSG  # noqa: E402
from apilane import runs as RUNS  # noqa: E402

STATUS = "agentik agents fanout status"


class StartingFixTest(unittest.TestCase):
    def test_n374_fixes_names_run_starting(self):
        self.assertEqual(CLI.FIXES.get("run.starting"), STATUS)

    def test_n374_stop_json_gives_the_status_fix(self):
        run = {"id": "p1", "end": None, "start": None}
        out, err = io.StringIO(), []
        parts = types.SimpleNamespace(alive=lambda pid, started: True)
        with mock.patch.object(RUNS, "resolve", lambda *a: run), \
                mock.patch.object(RUNS, "state", lambda *a, **k: "starting"):
            rc = CLI.run_verbs(("stop", ["p1"], True), None, parts, out, err.append)
        obj = json.loads(out.getvalue())
        self.assertEqual((rc, obj["code"], obj["fix"]), (124, "run.starting", STATUS))

    def test_n374_detach_json_gives_the_same_fix(self):
        case = tw35.DetachTimeoutTest("test_json_prints_one_error_object")
        case.setUp()
        try:
            rc, out, _err = case.slow("--json")
        finally:
            case.doCleanups()
        obj = json.loads(out.splitlines()[0])
        self.assertEqual((rc, obj["code"], obj["fix"]), (124, "run.starting", STATUS))


class MoneyTest(unittest.TestCase):
    def test_n376_a_value_too_large_for_a_float_reads_as_not_a_figure(self):
        for v in (10 ** 400, -10 ** 400, float("inf"), float("-inf"), "1e999", float("nan")):
            self.assertEqual(MSG.money(v), "$?", v)

    def test_n376_figures_read_as_before(self):
        self.assertEqual([MSG.money(v) for v in (25, 25.0, "25", 0.41, 1.5, 0, None, "x")],
                         ["$25", "$25", "$25", "$0.41", "$1.50", "$0.00", "$?", "$?"])


class GoneWordsTest(tw40.Base):
    def say(self, state):
        return MSG.say("resume.done", id="c9", kept="s1",
                       checks_left=[{"run": "c9-01", "pid": 7, "state": state}])

    def test_n380_gone_is_not_said_to_have_its_start_time_changed(self):
        text = self.say("gone")
        self.assertNotIn("start time", text)
        self.assertIn("; c9-01's check left process group 7 not signalled: its leader is not "
                      "proved to be the check's process.", text)

    def test_n380_the_other_states_read_as_before(self):
        self.assertIn("process group 7 running without its leader: not signalled.",
                      self.say("leaderless"))
        self.assertIn("process group 7: ended.", self.say("ended"))
        self.assertIn("process group 7 running: a resume that is not a dry run ends it.",
                      self.say("running"))
        self.assertIn("process group 7 running: not ended, the resume's end of it failed.",
                      self.say("unended"))

    def test_n380_a_leader_out_of_its_group_and_an_unread_at_are_gone_too(self):
        # the two cases the words now hold, beside a start time that differs
        kid, at = self.kid()
        for fid, rec_at, getpgid in (("c7", at, lambda p: p + 1), ("c8", "x", os.getpgid),
                                     ("c9", time.time() + 3600, os.getpgid)):
            self.job(fid)
            self.plant(C.group_at(self.folder(fid + "-01")), {"pid": kid.pid, "at": rec_at})
            got, sent = self.left(fid, getpgid=getpgid)
            self.assertEqual((got, sent), ([{"run": fid + "-01", "pid": kid.pid,
                                             "state": "gone"}], []), fid)
        self.assertIsNone(kid.poll())

    def test_n380_a_resumes_helper_note_says_the_same_words(self):
        # the coordinator's: resume.left's note took the old words for every gone group
        from apilane import resume as RES
        notes = [{"label": "a", "note": "kept"}]
        with mock.patch.object(RES._runs, "left_checks", return_value=[
                {"run": "c9-01", "pid": 7, "state": "gone"}]):
            RES.left([], "c9", lambda p: True, notes, {"c9-01": "a"})
        self.assertEqual(notes[0]["note"], "kept; c9-01's check left process group 7 not "
                         "signalled: its leader is not proved to be the check's process")


if __name__ == "__main__":
    unittest.main()
