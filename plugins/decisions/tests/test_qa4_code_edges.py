"""Row qa4-terminal-challenge-hardening, the cold read's findings F3, F4, F13 and F14: the code's
records and its use at their edges. The fixtures and lookups are step 2's (`Helper`): two
made-up ledgers, the record folder under the test's temporary home, no `/dev/tty`."""

import json
import os
import shutil
import tempfile
import unittest

from decisions import codes, common, recover
from decisions.common import Refusal
from tests.test_qa3_recovery import JOURNAL, Stop, stopping
from tests.test_qa3_repair_bounds import EMPTY_BLOCK
from tests import test_qa4_challenge_helper as helper
from tests import test_qa4_code_use as use

DIGEST = "a" * 64


class Records(helper.Helper):

    def test_f3_a_folder_at_a_record_s_name_is_no_record(self):
        # the cold read's F3 (mutant x6): `take` passes over what is not a regular file of
        # this user, and finds the record after it
        code = codes.mint("accept", DIGEST)
        folder = os.path.join(self.home, codes.CODE_RECORDS)
        os.mkdir(os.path.join(folder, "accept.-a-folder.json"))
        self.assertEqual(sorted(os.listdir(folder))[0], "accept.-a-folder.json")
        burn = codes.take("accept", DIGEST, code)
        burn()
        self.assertEqual(os.listdir(folder), ["accept.-a-folder.json"])

    def test_f13_a_journal_whose_entries_are_all_done_takes_no_code(self):
        # the cold read's F13 (mutant y_prevrep): the stopped write's repair changes no file
        use.Step3Repair.stopped(self)
        with open(JOURNAL, encoding="utf-8") as handle:
            found = json.load(handle)
        for entry in found["files"]:
            shutil.copyfile(entry["temp"], entry["target"])
        for entry in found["removes"]:
            os.remove(entry["path"])
        code, out, err = self.run_cli("challenge", "repair")
        self.assertEqual(code, 2, out + err)
        self.assertIn("the stopped write's repair changes no file", " ".join(err.split()))
        self.assertEqual(self.records(), [])
        self.assertNotIn(b"is ", self.shown.written)

    def test_f14_a_repair_whose_block_went_into_another_file_takes_into(self):
        # the cold read's F14 (mutant y_cliinto): `challenge repair --into` names the file the
        # stopped `render --into` wrote, as `render --repair --into` does
        self.two()
        os.chdir(self.north)
        with open("notes.md", "w", encoding="utf-8") as handle:
            handle.write("# Notes\n\n" + EMPTY_BLOCK)
        patch, _calls = stopping("replace", 2)
        with patch:
            with self.assertRaises(Stop):
                self.run_cli("render", "--into", "notes.md")
        with open(JOURNAL, encoding="utf-8") as handle:
            targets = [os.path.basename(e["target"]) for e in json.load(handle)["files"]]
        self.assertIn("notes.md", targets)
        code, _out, _err = self.mint("repair", "--into", "notes.md")
        self.assertIn(b"notes.md", self.shown.written)
        self.ok("render", "--repair", "--into", "notes.md", "--code", code)
        self.assertFalse(os.path.exists(JOURNAL))
        self.assertEqual(self.records(), [])
        with open("notes.md", encoding="utf-8") as handle:
            self.assertNotEqual(handle.read(), "# Notes\n\n" + EMPTY_BLOCK)


class BurnRaises(unittest.TestCase):
    """F4 (mutant x8): a burn that raises past the commit marker leaves no journal and no temp
    file, and replaces nothing (`commit_texts(on_commit=...)`, spec 15.16)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="qa4-burn-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_f4_a_burn_that_raises_leaves_no_journal_and_no_temp_file(self):
        target = os.path.join(self.tmp, "DECISIONS.md")
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("old\n")
        journal = os.path.join(self.tmp, recover.NAME)
        burned = []

        def burn():
            burned.append(os.path.exists(journal))
            raise Refusal("accept: the code was used by another run first; nothing written")
        with self.assertRaises(Refusal):
            common.commit_texts([(target, "new\n")], journal=journal, on_commit=burn)
        self.assertEqual(burned, [True])
        self.assertEqual(sorted(os.listdir(self.tmp)), ["DECISIONS.md"])
        with open(target, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "old\n")


if __name__ == "__main__":
    unittest.main()
