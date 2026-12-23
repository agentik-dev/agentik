#!/usr/bin/python3
"""Row tw36-test-rows: the rows whose case is not in another row's test file. Run as
`python3 tests/test_tw36_test_rows.py [Class]`. No test starts the real claude: the server is the
lane's own body run by this interpreter's system twin, every folder a throwaway. Stdlib, 3.9.

- n346: `tw2.Server.hear` reads lines from its own buffer, so two lines in one write are both
  heard.
- n348: `keys_text` prints a key holding a lone surrogate escaped and never raises; a string
  need of "nan" or "inf" reads `$?`, as n324's numeric case does.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from _timing import scaled  # noqa: E402
import test_al22_check_tool as al22  # noqa: E402  (its server body)
import test_tw2_checktool as tw2  # noqa: E402  (the server spoken to over its pipes)
from apilane import messages as M  # noqa: E402

CT, PY = al22.CT, al22.PY


# -- n346 --------------------------------------------------------------------------------------
class HearTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="tw36-server-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.conf = CT.config(python=PY, tool_dir=self.dir, shown=["make test"], cap_sec=5)
        self.srv = tw2.Server(self, self.conf)

    def test_two_lines_in_one_write_are_both_heard(self):
        pings = (b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n'
                 b'{"jsonrpc":"2.0","id":2,"method":"ping"}\n')
        # both answers of a server that has ended, in a file: the first read takes the two
        s, both = self.conf["mcpServers"]["lane"], os.path.join(self.dir, "both")
        with open(both, "wb") as fh:
            subprocess.run([s["command"]] + s["args"], input=pings, stdout=fh, env={}, check=True,
                           timeout=scaled(10))
        with open(both, "rb") as fh:
            held = tw2.Server.__new__(tw2.Server)
            held.proc, held.buf = types.SimpleNamespace(stdout=fh), b""
            self.assertEqual(held.hear(sec=scaled(10))["id"], 1)
            self.assertIn(b"\n", held.buf)      # the second line, read with the first
            self.assertEqual(held.hear(sec=scaled(10))["id"], 2)
            self.assertEqual(held.buf, b"")
        self.srv.raw(pings)     # and over the live server's pipe
        self.assertEqual(self.srv.hear(sec=scaled(10))["id"], 1)
        self.assertEqual(self.srv.hear(sec=scaled(10))["id"], 2)
        self.assertTrue(self.srv.quiet(0.2))
        self.srv.say({"jsonrpc": "2.0", "id": 3, "method": "ping"})
        self.assertEqual(self.srv.hear(), {"jsonrpc": "2.0", "id": 3, "result": {}})


# -- n348 --------------------------------------------------------------------------------------
class KeysTextTest(unittest.TestCase):
    def test_a_lone_surrogate_is_escaped(self):
        self.assertEqual(M.keys_text(["a\ud800"]), "a\\ud800")
        self.assertEqual(M.keys_text(["a\ud800", "b"]), "a\\ud800, b")
        self.assertEqual(M.keys_text("\udcff" * 300), "1 key")

    def test_others_as_before(self):
        self.assertEqual(M.keys_text(["a", "b"]), "a, b")
        self.assertEqual(M.keys_text(["\u00e9t\u00e9"]), "\u00e9t\u00e9")
        self.assertEqual(M.keys_text(["x" * 200, "y"]), "y, and 1 more")


class StringNeedTest(unittest.TestCase):
    def need(self, v):
        return M._texts({"need_usd": v})["need_text"]

    def test_a_nan_or_inf_string_reads_unknown(self):
        for v in ("nan", "inf", "-inf", "NaN", "Infinity"):
            with self.subTest(v=v):
                self.assertEqual(self.need(v), ", under the $? the helpers to resume need")

    def test_others_as_before(self):
        self.assertEqual(self.need("1.5"), ", under the $1.50 the helpers to resume need")
        self.assertEqual(self.need("x"), ", under the $? the helpers to resume need")
        self.assertEqual(self.need(None), ", under the $? the helpers to resume need")
        self.assertEqual(self.need(0.0), "")


if __name__ == "__main__":
    unittest.main()
