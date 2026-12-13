#!/usr/bin/python3
"""Row tw48-left-words: a left check group's words after tw46: n393, n394, n395.

n393: a resumed helper's note reads each `left_checks` state in its own words, as
`messages.LEFT` does, so only `gone` reads `messages.GONE`. n394: `left_checks`' docstring names
every case `gone` covers. n395: a leader that exits between `_began` and `getpgid` makes
`getpgid` raise; the group reads `gone`, never signalled, and the `gone` words hold there.

Run as `python3 tests/test_tw48_left_words.py [Class]`. Stdlib, 3.9.
"""

import os
import sys
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_tw40_check_group as tw40  # noqa: E402  (a check group's record)
from apilane import check as C  # noqa: E402
from apilane import messages as MSG  # noqa: E402
from apilane import resume as RES  # noqa: E402
from apilane import runs as RUNS  # noqa: E402

KEPT = "kept; c9-01's check left process group 7"


def note(state):
    notes = [{"label": "a", "note": "kept"}]
    with mock.patch.object(RES._runs, "left_checks", return_value=[
            {"run": "c9-01", "pid": 7, "state": state}]):
        RES.left([], "c9", lambda p: True, notes, {"c9-01": "a"})
    return notes[0]["note"]


class NoteWordsTest(unittest.TestCase):
    def test_n393_ended_and_unended_read_their_own_words(self):
        self.assertEqual(note("ended"), KEPT + ": ended")
        self.assertEqual(note("unended"), KEPT + " running: not ended, the resume's end of it "
                         "failed")
        for state in ("ended", "unended"):
            self.assertNotIn("not signalled", note(state), state)

    def test_n393_the_other_states_read_as_before(self):
        self.assertEqual(note("running"), KEPT + " running: the resumed lane ends it")
        self.assertEqual(note("leaderless"), KEPT + " running without its leader: not "
                         "signalled")
        gone = KEPT + " not signalled: its leader is not proved to be the check's process"
        self.assertEqual(note("gone"), gone)     # n413: the words, so a changed GONE is red
        self.assertEqual(note("other"), gone)


class DocstringTest(unittest.TestCase):
    def test_n394_the_docstring_names_every_gone_case(self):
        doc = " ".join(RUNS.left_checks.__doc__.split())
        for case in ("another start time", "its own group", "`getpgid` raising", "`at`"):
            self.assertIn(case, doc, case)


class LeaderExitsTest(tw40.Base):
    def test_n395_getpgid_raising_after_began_reads_gone_unsignalled(self):
        kid, at = self.kid()

        def raising(pid):   # the leader exits between `_began` and `getpgid`
            raise ProcessLookupError(pid)
        for fid, end in (("c7", True), ("c8", False)):
            self.job(fid)
            self.plant(C.group_at(self.folder(fid + "-01")), {"pid": kid.pid, "at": at})
            got, sent = self.left(fid, getpgid=raising, end=end)
            self.assertEqual((got, sent), ([{"run": fid + "-01", "pid": kid.pid,
                                             "state": "gone"}], []), fid)
        self.assertIsNone(kid.poll())
        self.assertIn("not proved to be the check's process", MSG.GONE)


if __name__ == "__main__":
    unittest.main()
