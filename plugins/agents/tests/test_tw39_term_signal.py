#!/usr/bin/python3
"""Row tw39-term-signal: two CLI rows, n354, n355.

n354: `_line_out` off the main thread makes no `signal.signal` call. n355: `run.starting` has one
field set, `{"id", "exit"}`, from `fanout stop` as from `--detach`. n349 (the live region's
re-entrant write) moved to agentik-commons, whose `lib/agentik_term/term.py` this repo vendors.

Run as `python3 tests/test_tw39_term_signal.py [Class]`. Stdlib, 3.9.
"""

import io
import json
import os
import signal
import sys
import threading
import types
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
LIB = os.path.join(os.path.dirname(HERE), "plugin", "lib")
sys.path.insert(0, LIB)
from apilane import cli as CLI  # noqa: E402
from apilane import runs as RUNS  # noqa: E402
from _timing import scaled  # noqa: E402



class LineOutThreadTest(unittest.TestCase):
    def test_off_the_main_thread_no_signal_call_is_made(self):
        out, calls = io.StringIO(), []
        real = signal.signal

        def spy(*a):
            calls.append(a)
            return real(*a)
        with mock.patch.object(CLI.signal, "signal", spy):
            t = threading.Thread(target=CLI._line_out, args=(out, "a line"))
            t.start()
            t.join(scaled(30))
        self.assertEqual(out.getvalue(), "a line\n")
        self.assertEqual(calls, [])


class StartingFieldsTest(unittest.TestCase):
    def test_stop_json_gives_detachs_field_set(self):
        run = {"id": "p1", "end": None, "start": None}
        out, err = io.StringIO(), []
        parts = types.SimpleNamespace(alive=lambda pid, started: True)
        with mock.patch.object(RUNS, "resolve", lambda *a: run), \
                mock.patch.object(RUNS, "state", lambda *a, **k: "starting"):
            rc = CLI.run_verbs(("stop", ["p1"], True), None, parts, out, err.append)
        obj = json.loads(out.getvalue())
        self.assertEqual(rc, 124)
        self.assertEqual((obj["code"], obj["fields"]), ("run.starting", {"exit": 124, "id": "p1"}))
        self.assertEqual(len(err), 1)
        self.assertTrue(err[0].startswith("fan-out p1: still starting"), err[0])


if __name__ == "__main__":
    unittest.main()
