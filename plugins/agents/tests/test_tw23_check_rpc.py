#!/usr/bin/python3
"""Row tw23-check-rpc: two rows of the in-turn check tool (`apilane.checktool`, row al22).
Run as `python3 tests/test_tw23_check_rpc.py [Class]`. No test starts the real claude: the server
is the lane's own body run by this interpreter's system twin, every folder a throwaway. Stdlib,
3.9.

- n257: an object with an `id` and no `method` is answered -32600; a client's response object
  (`id` with `result` or `error`) gets no answer.
- n180: a call's command logs keep the command's place in the call in their name, and the
  shard's rounds count on from there; n312: a call's log is `round-<k>-call-<n>.log`, n its place
  in the call, so its name never reads as an after-turn run's `round-<k>-<n>.log`, n the job's
  command index.
"""
import os
import shutil
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al22_check_tool as al22  # noqa: E402  (its server body and its tool's world)
import test_tw2_checktool as tw2  # noqa: E402  (the server spoken to over its pipes)

CT, PY = al22.CT, al22.PY


# -- n257 --------------------------------------------------------------------------------------
class NoMethodTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="tw23-server-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.srv = tw2.Server(self, CT.config(python=PY, tool_dir=self.dir, shown=["make test"],
                                              cap_sec=5))

    def quiet(self, sec=0.5):
        return self.srv.quiet(sec)

    def test_an_id_with_no_method_is_an_invalid_request(self):
        self.srv.raw(b'{"jsonrpc":"2.0","id":3}\n')
        got = self.srv.hear()
        self.assertEqual((got["id"], got["error"]["code"]), (3, -32600))

    def test_a_clients_response_gets_no_answer_and_the_next_request_does(self):
        self.srv.raw(b'{"jsonrpc":"2.0","id":4,"result":{}}\n')
        self.srv.raw(b'{"jsonrpc":"2.0","id":5,"error":{"code":-1,"message":"x"}}\n')
        self.assertTrue(self.quiet())
        self.srv.say({"jsonrpc": "2.0", "id": 6, "method": "ping"})
        self.assertEqual(self.srv.hear(), {"jsonrpc": "2.0", "id": 6, "result": {}})

    def test_the_rest_is_as_before(self):       # probe_rpc.py's other cases
        self.srv.say({"jsonrpc": "2.0", "id": 0, "method": "server/discover"})
        self.assertEqual(self.srv.hear()["error"]["code"], -32601)
        self.srv.say({"jsonrpc": "2.0", "method": "notifications/x"})
        self.srv.say({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertTrue(self.quiet())
        self.srv.raw(b'{"jsonrpc":"2.0","id":2,"method":"tools/list"}\r\n')
        self.assertIn("tools", self.srv.hear()["result"])
        self.srv.raw(b"null\n")
        self.assertEqual(self.srv.hear()["error"]["code"], -32600)


# -- n180 --------------------------------------------------------------------------------------
class LogNameTest(al22.Tool):
    def test_a_calls_logs_keep_each_commands_index_and_the_rounds_count_on(self):
        cmds = [al22.sh("true"), al22.sh("true"), al22.sh("true")]
        answers, dirs = [], []

        def script(h, n, turn):
            al22.put(h.tree, "ok.txt")
            answers.append((h.ask(), h.ask([2])))
            dirs.append(h.run_dir)
        self.tool({"commands": cmds, "rounds": 1}, script)
        self.assertTrue(all(a and not a["error"] for a in answers[0]), answers)
        got = sorted(os.listdir(os.path.join(dirs[0], "log")))
        self.assertEqual(got, ["round-1-call-1.log", "round-1-call-2.log", "round-1-call-3.log",
                               "round-2-call-1.log",
                               "round-3-1.log", "round-3-2.log", "round-3-3.log"])


class LogRenameFailsTest(al22.Tool):
    """Review 1 B1: a call whose second log cannot be renamed renames no later log, so every
    `check.end` names a log holding its own command's output."""

    def test_each_log_holds_its_own_commands_output(self):
        import json
        from unittest import mock
        from apilane import runs as RUNS
        real, failed = os.rename, []

        def rename(src, dst, *a, **k):
            if dst.endswith("round-1-call-2.log") and not failed:
                failed.append(dst)
                raise OSError(5, "injected")
            return real(src, dst, *a, **k)

        os.makedirs(RUNS.folder(self.roots, "c1"), mode=0o700)
        cmds = [al22.sh("echo A; true"), al22.sh("echo B; true"), al22.sh("echo C; true")]

        def script(h, n, turn):
            al22.put(h.tree, "ok.txt")
            with mock.patch("os.rename", rename):
                h.ask()
        self.tool({"commands": cmds, "rounds": 1}, script)
        self.assertTrue(failed)
        seen = 0
        for root, _d, files in os.walk(self.roots.state):
            if "events.jsonl" not in files:
                continue
            with open(os.path.join(root, "events.jsonl")) as fh:
                for line in fh:
                    o = json.loads(line)
                    if o.get("event") != "check.end" or not o.get("log"):
                        continue
                    want = (o.get("argv") or [""])[-1].split()[1].rstrip(";").encode()
                    with open(o["log"], "rb") as f:
                        self.assertEqual(f.read().splitlines()[:1], [want], o["log"])
                    seen += 1
        self.assertGreaterEqual(seen, 3)


if __name__ == "__main__":
    unittest.main()
