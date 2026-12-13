"""`agentik harness run-bounded`: spill fidelity, byte cap, exit-code preservation."""

import os
import stat
import sys

from agentik_harness.run_bounded import summarize
from tests.test_harness import HarnessBase

CID = "conv-bounded-1"


class RunBoundedTest(HarnessBase):

    def setUp(self):
        super().setUp()
        os.environ["ANTIGRAVITY_CONVERSATION_ID"] = CID
        self.logs = os.path.join(self.state, "agentik-harness", "sessions", CID, "logs")

    def py(self, code):
        return [sys.executable, "-c", code]

    def log_from(self, out):
        lines = out.splitlines()
        self.assertEqual(lines[-2], "full log:")
        self.assertTrue(lines[-1].startswith("    "))
        return lines[-1].strip()

    def test_spill_is_byte_exact_and_summary_bounded_with_exit_code(self):
        code = (
            "import sys\n"
            "for i in range(600):\n"
            "    sys.stdout.write('out %d ' % i + 'x' * 60 + '\\n')\n"
            "    if i == 300:\n"
            "        sys.stdout.flush(); sys.stderr.write('FAILED test_three_hundred\\n'); sys.stderr.flush()\n"
            "sys.stdout.flush()\n"
            "sys.exit(7)\n"
        )
        rc, out, err = self.run_cli("run-bounded", "--", *self.py(code))
        self.assertEqual(rc, 7, err)
        self.assertLessEqual(len(out.encode("utf-8")), 4096)
        self.assertTrue(out.startswith("run-bounded: exit 7 in "), out[:80])
        self.assertIn(", 601 lines, ", out)
        self.assertIn("failure lines: ---\nFAILED test_three_hundred\n", out)
        self.assertIn("out 0 ", out)
        self.assertIn("out 599 ", out)
        log = self.log_from(out)
        self.assertTrue(log.startswith(self.logs + os.sep), log)
        with open(log, encoding="utf-8") as fh:
            text = fh.read()
        self.assertEqual(text.count("\n"), 601)
        self.assertIn("FAILED test_three_hundred\n", text)
        for i in (0, 150, 451, 599):
            self.assertIn("out %d %s\n" % (i, "x" * 60), text)
        self.assertEqual(stat.S_IMODE(os.stat(log).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(self.logs).st_mode), 0o700)

    def test_small_output_passes_through_whole(self):
        rc, out, err = self.run_cli("run-bounded", "--", *self.py("print('hello'); print('world')"))
        self.assertEqual(rc, 0, err)
        self.assertIn(", 2 lines, 12 B: ", out)
        self.assertIn("\nhello\nworld\nfull log:\n", out)
        self.assertNotIn("elided", out)

    def test_custom_cap_env_and_config(self):
        code = "for i in range(400): print('line %d ' % i + 'y' * 900)"
        rc, out, _ = self.run_cli("run-bounded", "--max-bytes", "1024", "--", *self.py(code))
        self.assertEqual(rc, 0)
        self.assertLessEqual(len(out.encode("utf-8")), 1024)
        self.assertIn("full log:", out)

        os.environ["AGENTIK_BOUNDED_MAX_BYTES"] = "800"
        _, out2, _ = self.run_cli("run-bounded", "--", *self.py(code))
        self.assertLessEqual(len(out2.encode("utf-8")), 800)
        del os.environ["AGENTIK_BOUNDED_MAX_BYTES"]

        self.write(os.path.join(self.repo, ".agentik", "config.yaml"),
                   "context:\n  bounded_output_max_bytes: 2000\n")
        cwd = os.getcwd()
        os.chdir(self.repo)
        self.addCleanup(os.chdir, cwd)
        _, out3, _ = self.run_cli("run-bounded", "--", *self.py(code))
        self.assertLessEqual(len(out3.encode("utf-8")), 2000)
        self.assertGreater(len(out3.encode("utf-8")), 1100)

    def test_signal_missing_and_usage_exit_codes(self):
        rc, out, _ = self.run_cli("run-bounded", "--", "sh", "-c", "kill -TERM $$")
        self.assertEqual(rc, 128 + 15)
        self.assertIn("exit 143", out)
        rc2, out2, _ = self.run_cli("run-bounded", "--", "agentik-no-such-command-xyz")
        self.assertEqual(rc2, 127)
        self.assertIn("command not found", out2)
        rc3, _, err3 = self.run_cli("run-bounded")
        self.assertEqual(rc3, 2)
        self.assertIn("\n    agentik harness run-bounded -- make check\n", err3)
        rc4, _, err4 = self.run_cli("run-bounded", "--max-bytes", "100", "--", "true")
        self.assertEqual(rc4, 2)
        self.assertIn("at least 512", err4)

    def test_command_without_separator_and_local_session(self):
        del os.environ["ANTIGRAVITY_CONVERSATION_ID"]
        rc, out, err = self.run_cli("run-bounded", "echo", "hi", "--label", "x")
        self.assertEqual(rc, 0, err)
        self.assertIn("\nhi --label x\n", out)
        self.assertIn(os.path.join("sessions", "local", "logs"), self.log_from(out))

    def test_unsafe_conversation_ids_are_refused(self):
        evil = os.path.join(self.tmp, "evil2")
        rel = os.path.relpath(evil, os.path.join(self.state, "agentik-harness", "sessions"))
        rc, _, err = self.run_cli("run-bounded", "--conversation-id", rel, "--", "true")
        self.assertEqual(rc, 2)
        self.assertIn("not a safe id", err)
        os.environ["ANTIGRAVITY_CONVERSATION_ID"] = "../up"
        rc2, _, _ = self.run_cli("run-bounded", "--", "true")
        self.assertEqual(rc2, 2)
        self.assertFalse(os.path.exists(evil))

    def test_summarize_never_exceeds_cap(self):
        lines = ["z" * 1000 for _ in range(200)]
        for cap in (512, 700, 1500, 4096):
            text = summarize(lines, 200000, 1, 1.0, "cmd", "/tmp/log", max_bytes=cap)
            self.assertLessEqual(len(text.encode("utf-8")), cap)
            self.assertTrue(text.startswith("run-bounded: exit 1"))
