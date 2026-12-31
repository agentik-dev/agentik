"""Real process boundaries, with local tools and synthetic output only."""

import os
from pathlib import Path
import subprocess
import sys
import time
from unittest import mock

from tests.test_c1_check import Base
from tests.test_c3_review import FOUR, GOOD, ReviewBase, answer, fenced
from consult import review_core, check, doctor, ledger, proc, review, table


class Processes(Base):
    def test_finished(self):
        cmd = [sys.executable, "-c", "import sys; print('out'); sys.exit('err')"]
        self.assertEqual(doctor.bounded(cmd, self.env), (1, "out\n"))
        self.assertEqual(check.bounded(cmd, self.home, self.env, 5), (1, "out\n", "err\n"))

    def test_drain_both_streams_after_the_capture_limit(self):
        cmd = [sys.executable, "-c", """
import sys
for _ in range(64):
    sys.stdout.buffer.write(b"a" * 32768)
    sys.stderr.buffer.write(b"b" * 32768)
"""]
        result = proc.run(cmd, self.env, 5, 4096)
        self.assertEqual(result.code, 0)
        self.assertEqual(result.stdout, b"a" * 4096)
        self.assertEqual(result.stderr, b"b" * 4096)
        self.assertTrue(result.out_cut and result.err_cut)

    def test_deadline_after_both_pipes_close(self):
        cmd = [sys.executable, "-c", "import os,time; os.close(1); os.close(2); time.sleep(10)"]
        with self.assertRaises(check.Timeout):
            check.bounded(cmd, self.home, self.env, 0.5)

    def test_doctor_detached_writer_outlives_leader(self):
        # The detached writer exits on a broken pipe, or by its own deadline.
        marker = Path(self.tmp, "ready")
        cmd = [sys.executable, "-c", """
import os, sys, time
if os.fork():
    os._exit(0)
os.setsid()
from pathlib import Path
Path(sys.argv[1]).touch()
end = time.monotonic() + 10
while time.monotonic() < end:
    try:
        os.write(1, b"x")
    except BrokenPipeError:
        break
    time.sleep(0.05)
""", str(marker)]
        started = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            doctor.bounded(cmd, self.env, timeout=1)
        self.assertTrue(marker.exists())
        self.assertLess(time.monotonic() - started, 1 + proc.REAP + 2)

    def test_interrupted_read_reaps_leader_and_closes_pipes(self):
        popen = subprocess.Popen
        children = []

        def launch(*args, **kwargs):
            child = popen(*args, **kwargs)
            children.append(child)
            return child

        cmd = [sys.executable, "-c", "import time; time.sleep(10)"]
        with mock.patch.object(subprocess, "Popen", launch), mock.patch.object(
                proc.selectors.DefaultSelector, "select", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                check.bounded(cmd, self.tmp, self.env, 5)
        [child] = children
        self.assertIsNotNone(child.returncode)
        self.assertTrue(child.stdout.closed and child.stderr.closed)


SEND_BYTES = """#!%s
import os, pathlib, sys
sys.stdout.buffer.write(pathlib.Path(os.environ["BODY"]).read_bytes())
"""


class Bytes(ReviewBase):
    def setUp(self):
        super().setUp()
        self.body = Path(self.tmp, "body")
        self.env["BODY"] = str(self.body)
        self.stub("agentik-harness", SEND_BYTES % sys.executable)
        self.top = self.repo(files=FOUR)

    def reply(self, body):
        self.body.write_bytes(body)
        p, got = self.review_json("--yes", "--out", self.out, os.path.join(self.top, "CLAUDE.md"))
        [row] = got["checks"]
        return p.returncode, row

    def test_multibyte_reply_within_limit(self):
        for size in (review_core.REPLY_BYTES - 1, review_core.REPLY_BYTES):
            with self.subTest(size=size):
                body = answer(fenced(GOOD)).encode()
                prefix = body[:-1] + b',"pad":"'
                suffix = 'é"}'.encode()
                code, row = self.reply(prefix + b"x" * (size - len(prefix + suffix)) + suffix)
                self.assertEqual(code, 0, row["detail"])

    def test_split_reply_keeps_exact_prefix(self):
        body = b"x" * (review_core.REPLY_BYTES - 1) + "é".encode()
        code, row = self.reply(body)
        self.assertEqual(code, 3)
        self.assertIn("over 1 MiB", row["detail"])
        self.assertEqual(Path(row["output"]).read_bytes(), body[:-1])

    def test_malformed_reply_is_not_overflow(self):
        body = b"x" * (review_core.REPLY_BYTES - 1) + b"\xff"
        code, row = self.reply(body)
        self.assertEqual(code, 3)
        self.assertIn("invalid UTF-8", row["detail"])
        self.assertEqual(Path(row["output"]).read_bytes(), body)

    def test_audit_only_marks_raw_overflow_and_omits_split_character(self):
        self.stub(table.LEDGER_TOOL, SEND_BYTES % sys.executable)
        for delta in (-1, 0, 1):
            with self.subTest(delta=delta):
                body = b"x" * (check.OUT_BYTES + delta - 2) + "é".encode()
                self.body.write_bytes(body)
                result = ledger.run_audit(table.LEDGER, self.top, self.env, [self.top])
                self.assertEqual(result, (body[:check.OUT_BYTES].decode("utf-8", "ignore"),
                                          None, delta > 0))

    def test_malformed_audit_within_limit_uses_replacement(self):
        self.stub(table.LEDGER_TOOL, SEND_BYTES % sys.executable)
        body = b"x" * (check.OUT_BYTES - 1) + b"\xff"
        self.body.write_bytes(body)
        result = ledger.run_audit(table.LEDGER, self.top, self.env, [self.top])
        self.assertEqual(result, (body.decode("utf-8", "replace"), None, False))


class ExternalRecords(ReviewBase):
    def setUp(self):
        super().setUp()
        from tests.test_c4_ledger import FORMAT2
        files = dict(FORMAT2)
        del files["HANDOFF.md"]
        files[".hygiene-allow"] = "records: out\n"
        self.top = self.repo(files=files)
        self.git(self.top, "add", ".hygiene-allow")
        self.git(self.top, "commit", "-q", "-m", "declare")
        self.records = Path(self.repo("holder", files={}), "widgets")
        self.records.mkdir()
        self.git(self.top, "config", "--local", "agentik.records", str(self.records))
        self.marker = Path(self.tmp, "invoked")
        self.env.update(PATH=str(self.records) + ":" + self.env["PATH"], MARK=str(self.marker))

    def place(self, name):
        path = self.records / name
        path.write_text('#!/bin/sh\ntouch "$MARK"\nexit 0\n')
        path.chmod(0o755)

    def test_harness_from_second_repos_records_is_not_run(self):
        self.place(review.HARNESS)
        other = self.repo("other")
        p, got = self.review_json("--yes", "--out", self.out,
                                  os.path.join(other, "CLAUDE.md"),
                                  os.path.join(self.top, "CLAUDE.md"))
        self.assertFalse(self.marker.exists())
        self.assertEqual(p.returncode, 3, got)
        self.assertEqual(len(got["checks"]), 2)
        for row in got["checks"]:
            self.assertIn(str(self.records), row["detail"])

    def test_dry_run_refuses_audit_from_records(self):
        self.place(table.LEDGER_TOOL)
        before = review.snapshot(self.top, self.env)
        p, got = self.review_json("--dry-run", "--out", self.out,
                                  os.path.join(self.top, table.LEDGER))
        self.assertEqual(p.returncode, 0, got)
        self.assertFalse(self.marker.exists())
        self.assertIn(str(self.records), got["files"][0]["audit"]["state"])
        self.assertFalse(os.path.exists(self.out))
        self.assertEqual(before, review.snapshot(self.top, self.env))

    def test_ledger_proof_refuses_tool_from_records(self):
        from tests.test_c4_ledger import GOOD as ledger_good
        self.place(table.LEDGER_TOOL)
        self.harness(stdout=answer(fenced(ledger_good)))
        p, got = self.review_json("--yes", "--out", self.out,
                                  os.path.join(self.top, table.LEDGER))
        self.assertFalse(self.marker.exists())
        self.assertEqual(p.returncode, 3, got)
        self.assertIn(str(self.records), got["checks"][0]["detail"])
        self.assertIn(str(self.records), self.calls()[0]["prompt"])

    def test_measure_refuses_tool_from_records(self):
        self.place(table.LEDGER_TOOL)
        p, got = self.review_json("--yes", "--out", self.out, os.path.join(self.top, "CLAUDE.md"))
        self.assertEqual(p.returncode, 0, got)
        self.assertFalse(self.marker.exists())
        self.assertIn(str(self.records), Path(got["checks"][0]["output"]).read_text())
