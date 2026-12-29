"""Review tools must come from outside all reviewed folders."""

import os
from pathlib import Path

from tests.test_c3_review import ReviewBase, answer, fenced
from consult import review, table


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
