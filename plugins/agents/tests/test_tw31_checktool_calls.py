#!/usr/bin/python3
"""Row tw31-checktool-calls: the check tool's server (`apilane.checktool`, row al22) and its
calls' steps in `apilane.verify`. Run as `python3 tests/test_tw31_checktool_calls.py [Class]`.
No test starts the real claude: the server is the lane's own body run by this interpreter's
system twin, every folder a throwaway. Stdlib, 3.9.

- n313: `{"id":null}` with no `method` is answered -32600 with id null; a client's response
  with id null, and a notification, get no answer, as before.
- n314: a client's response that arrives while a call waits gets no answer, as one outside a
  call gets none, and the call's own answer is as ever.
- n259: the view names a command before its `check.start` is told; a wrapper of `started`
  still ends the command it started on a raise.
"""
import concurrent.futures
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al21_check_runner as al21  # noqa: E402  (its temp home and its runner's call)
import test_al22_check_tool as al22  # noqa: E402  (its server body and its tool's world)
import test_tw2_checktool as tw2  # noqa: E402  (the server spoken to over its pipes)
import test_tw24_check_stop as tw24  # noqa: E402  (its stand-in context for `teller`)
from apilane import verify as V  # noqa: E402

CT, PY, check = al22.CT, al22.PY, al21.check


class _Server(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="tw31-server-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.srv = tw2.Server(self, CT.config(python=PY, tool_dir=self.dir, shown=["make test"],
                                              cap_sec=5))

    def quiet(self, sec=0.5):
        """n359: the server's own, so a line `hear` already holds is not quiet."""
        return self.srv.quiet(sec)


# -- n313 --------------------------------------------------------------------------------------
class NullIdTest(_Server):
    def test_a_null_id_with_no_method_is_an_invalid_request_with_id_null(self):
        self.srv.raw(b'{"jsonrpc":"2.0","id":null}\n')
        got = self.srv.hear()
        self.assertEqual((got["id"], got["error"]["code"]), (None, -32600), got)
        self.assertIn("id", got)

    def test_a_null_id_response_and_a_notification_get_no_answer_as_before(self):
        self.srv.raw(b'{"jsonrpc":"2.0","id":null,"result":{}}\n')
        self.srv.raw(b'{"jsonrpc":"2.0","id":null,"error":{"code":-1,"message":"x"}}\n')
        self.srv.say({"jsonrpc": "2.0", "method": "notifications/x"})
        self.assertTrue(self.quiet())
        self.srv.say({"jsonrpc": "2.0", "id": 6, "method": "ping"})
        self.assertEqual(self.srv.hear(), {"jsonrpc": "2.0", "id": 6, "result": {}})


# -- n314 --------------------------------------------------------------------------------------
class HeldResponseTest(_Server):
    def test_a_clients_response_during_a_call_gets_no_answer_as_outside_one(self):
        self.srv.say({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                      "params": {"name": "check", "arguments": {}}})
        path = os.path.join(self.dir, "request-1.json")
        self.assertTrue(tw2.wait_for(lambda: os.path.exists(path)))
        with open(path) as fh:
            req = json.load(fh)
        self.srv.raw(b'{"jsonrpc":"2.0","id":40,"result":{}}\n')
        self.srv.raw(b'{"jsonrpc":"2.0","id":41,"error":{"code":-1,"message":"x"}}\n')
        self.assertTrue(self.quiet(0.3))     # the call still waits: nothing is said
        fd = os.open(self.dir, os.O_RDONLY)
        try:
            CT.write_at(fd, "response-1.json", json.dumps(
                {"n": 1, "nonce": req["nonce"], "text": "the lane's", "error": False}).encode())
        finally:
            os.close(fd)
        got = self.srv.hear()
        self.assertEqual((got["id"], got["result"]["content"][0]["text"]), (7, "the lane's"))
        self.assertTrue(self.quiet())        # neither held response is answered after it
        self.srv.say({"jsonrpc": "2.0", "id": 8, "method": "ping"})
        self.assertEqual(self.srv.hear(), {"jsonrpc": "2.0", "id": 8, "result": {}})


# -- n259 --------------------------------------------------------------------------------------

class _Events(object):
    def __init__(self):
        self.events = []

    def event(self, name, **f):
        self.events.append((name, f))


class LiveLagTest(unittest.TestCase):
    def test_a_start_reported_on_another_thread_ends_on_interrupt(self):
        ctx = tw24._Ctx(mock.Mock(home=mock.Mock(root="/unused")))
        started, _told, raised = V.teller(ctx, "/unused", 1, lambda argv: None)

        def interrupt(commands, *, started, **kw):
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as worker:
                worker.submit(started, 1, commands[0]).result()
            raise KeyboardInterrupt

        ctx.check_run = interrupt
        with self.assertRaises(KeyboardInterrupt):
            V.check_once(ctx, None, [["a"]], "/unused", "/unused", 1,
                         started=lambda n, argv: started(n, argv), raised=raised)
        self.assertEqual([(name, fields["argv"]) for name, fields in ctx.events],
                         [("check.start", ["a"]), ("check.end", ["a"])])

    def test_the_view_names_each_command_before_its_check_start(self):
        ctx, seen = _Events(), []
        started, _told, raised = V.teller(ctx, "/r", 1, lambda argv: seen.append(
            [n for n, _f in ctx.events]))
        started(1, ["a"])
        started(2, ["b"])
        self.assertEqual(seen, [[], ["check.start", "check.end"]])
        self.assertEqual([(n, f["command"]) for n, f in ctx.events],
                         [("check.start", 1), ("check.end", 1), ("check.start", 2)])

    def test_a_fault_of_the_view_still_tells_the_start(self):
        ctx = _Events()

        def view(argv):
            raise RuntimeError("view")
        started, _told, raised = V.teller(ctx, "/r", 1, view)
        with self.assertRaises(RuntimeError):
            started(1, ["a"])
        self.assertEqual([n for n, _f in ctx.events], ["check.start"])


class WrappedStartTest(al21.Case):
    def setUp(self):
        super().setUp()
        if al21.BACKEND is None:
            self.skipTest("no wall is proved on %s" % sys.platform)

    def test_a_wrapper_of_started_still_ends_the_first_command_on_a_raise(self):
        ctx = tw24._Ctx(self)
        started, _told, raised = V.teller(ctx, self.run_dir, 1, lambda argv: None)

        def wrapped(n, argv):       # a plain closure: no `.raised` of its own
            started(n, argv)
        real = check._folders_hold

        def hold(given, worktree, check_dir, log_dir, n):
            if n == 2:
                raise KeyboardInterrupt
            return real(given, worktree, check_dir, log_dir, n)
        with mock.patch.object(check, "_folders_hold", hold):
            with self.assertRaises(KeyboardInterrupt):
                V.check_once(ctx, None, [tw24.writes("one.txt"), tw24.writes("two.txt")],
                              self.wt, self.run_dir, 1, started=wrapped, raised=raised)
        self.assertEqual([(n, f["command"]) for n, f in ctx.events],
                         [("check.start", 1), ("check.end", 1)], ctx.events)
        self.assertEqual((ctx.events[1][1]["exit"], ctx.events[1][1]["cut"]), (0, None))


if __name__ == "__main__":
    unittest.main()
