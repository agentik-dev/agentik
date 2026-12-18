"""Row qa4-terminal-challenge-hardening, step 5: a sandboxed worker's settings deny reads and
writes of the one-time code records (`<state folder>/code-records`), by the sandbox's own lists
and by the file tools' rules. Fixtures are `test_sandbox_settings`'s."""

import os
import unittest

from agentik_runner import sandbox_settings as ss
from tests.test_sandbox_settings import Base


class Step5CodeRecords(Base):

    def records(self):
        return os.path.join(os.path.realpath(self.state), "code-records")

    def test_s5_the_record_folder_is_denied_reads_by_its_real_path(self):
        s = self.compile().settings
        self.assertEqual(s["sandbox"]["filesystem"]["denyRead"], [self.records()])

    def test_s5_the_record_folder_is_denied_writes(self):
        dw = self.compile().settings["sandbox"]["filesystem"]["denyWrite"]
        found = [p for p in dw
                 if self.records() == p or self.records().startswith(p.rstrip("/") + "/")]
        self.assertTrue(found, dw)

    def test_s5_the_file_tools_are_denied_its_reads_and_edits(self):
        deny = self.compile().settings["permissions"]["deny"]
        self.assertIn("Read(/%s)" % self.records(), deny)
        self.assertIn("Read(/%s/**)" % self.records(), deny)
        self.assertIn("Edit(/%s)" % os.path.realpath(self.state), deny)
        self.assertEqual(len(deny), len(set(deny)))

    def test_s5_the_key_names_its_source(self):
        row = [r for r in ss.KEYS if tuple(r[0]) == ("sandbox", "filesystem", "denyRead")]
        self.assertEqual(len(row), 1)
        self.assertIn("qa4", row[0][2])

    def test_s5_the_folder_is_named_code_records(self):
        self.assertEqual(ss.CODE_RECORDS, "code-records")


if __name__ == "__main__":
    unittest.main()
