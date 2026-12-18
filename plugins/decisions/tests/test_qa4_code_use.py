"""Row qa4-terminal-challenge-hardening, step 3: `--code` on the batch `accept` and on
`render --repair`, spec 15.13's batch code through `batch_code`, checked under the records
lock; the burn by `unlink` after the commit marker (spec 15.16, 15.17); a wrong code burns
nothing. The fixtures and lookups are step 2's (`Helper`)."""

import os
from unittest import mock

from decisions import batchaccept, codes
from tests.test_d48_format2_writes import PROSE_ADR10
from tests.test_qa3_recovery import JOURNAL, Stop, stopping
from tests.test_qa4_challenge_helper import NOW, Helper


class Step3Accept(Helper):

    def minted(self):
        targets = self.two()
        code, _out, _err = self.mint("accept", *targets)
        return targets, code

    def assert_unwritten(self):
        self.assertIsNone(self.placed_in(self.north, 3))
        self.assertIsNone(self.placed_in(self.south, 10))

    def test_s3_the_helper_s_code_writes_the_batch_and_is_burned(self):
        targets, code = self.minted()
        out = self.ok("accept", *targets, "--code", code)
        self.assertIsNotNone(self.placed_in(self.north, 3))
        self.assertIsNotNone(self.placed_in(self.south, 10))
        self.assertEqual(self.records(), [])
        with open(self.placed_in(self.north, 3), encoding="utf-8") as handle:
            self.assertIn("one-time code", handle.read())
        self.assertNotIn(code, out)

    def test_s3_no_terminal_is_opened_with_a_code(self):
        targets, code = self.minted()
        self.host(env={}, ancestors=PERSON_NONE, answer=None)    # no terminal at all
        self.ok("accept", *targets, "--code", code)

    def test_s3_a_wrong_code_refuses_and_burns_nothing(self):
        targets, code = self.minted()
        wrong = "ZZZZZZ" if code != "ZZZZZZ" else "YYYYYY"
        code_, out, err = self.run_cli("accept", *targets, "--code", wrong)
        self.assertEqual(code_, 2, out + err)
        self.assertIn("challenge", err)
        self.assert_unwritten()
        self.assertEqual(len(self.records()), 1)
        self.ok("accept", *targets, "--code", code)

    def test_s3_a_code_is_good_once(self):
        targets, code = self.minted()
        self.ok("accept", *targets, "--code", code)
        again = self.two_again()
        code_, out, err = self.run_cli("accept", *again, "--code", code)
        self.assertEqual(code_, 2, out + err)

    def two_again(self):
        """New drafts under the same numbers, so the batch is acceptable again."""
        from tests.test_d48_format2_writes import PROSE_ADR3
        os.chdir(self.tmp)
        self.write(os.path.join(self.north, "decisions", "proposed", "0011-draft.md"),
                   PROSE_ADR3)
        return ["north/DECISIONS.md:11"]

    def test_s3_an_expired_code_refuses_and_stays(self):
        targets, code = self.minted()
        with mock.patch.dict(codes.HOST, {"now": lambda: NOW + codes.LIFE + 1}):
            code_, out, err = self.run_cli("accept", *targets, "--code", code)
        self.assertEqual(code_, 2, out + err)
        self.assert_unwritten()
        self.assertEqual(len(self.records()), 1)

    def test_s3_a_code_binds_its_digest(self):
        targets, code = self.minted()
        self.draft(10, PROSE_ADR10.replace("its own exit status", "an exit status"))
        code_, out, err = self.run_cli("accept", *targets, "--code", code)
        self.assertEqual(code_, 2, out + err)
        self.assert_unwritten()
        self.assertEqual(len(self.records()), 1)

    def test_s3_a_code_binds_its_action(self):
        targets, code = self.minted()
        for path in self.records():
            os.rename(path, path.replace(os.sep + "accept.", os.sep + "repair."))
        code_, out, err = self.run_cli("accept", *targets, "--code", code)
        self.assertEqual(code_, 2, out + err)
        self.assert_unwritten()

    def test_s3_a_crash_before_the_commit_marker_leaves_the_code_unused(self):
        targets, code = self.minted()
        patch, _calls = stopping("replace", 1)       # the journal's rename: the marker
        with patch:
            with self.assertRaises(Stop):
                self.run_cli("accept", *targets, "--code", code)
        self.assertEqual(len(self.records()), 1)
        self.assert_unwritten()

    def test_s3_the_code_is_burned_after_the_marker_before_the_first_file(self):
        targets, code = self.minted()
        patch, _calls = stopping("replace", 2)       # the first target's replacement
        with patch:
            with self.assertRaises(Stop):
                self.run_cli("accept", *targets, "--code", code)
        self.assertEqual(self.records(), [])
        self.assertTrue(os.path.exists(os.path.join(self.north, JOURNAL)))

    def test_s3_the_code_is_checked_under_the_locks(self):
        targets, code = self.minted()
        order = []
        real_lock, real_take = batchaccept._lock_all, codes.take
        with mock.patch.object(batchaccept, "_lock_all",
                               side_effect=lambda *a: order.append("lock") or real_lock(*a)), \
                mock.patch.object(codes, "take",
                                  side_effect=lambda *a: order.append("take") or real_take(*a)):
            self.ok("accept", *targets, "--code", code)
        self.assertEqual(order, ["lock", "take"])

    def test_s3_no_input_with_a_code_writes(self):
        targets, code = self.minted()
        code_, out, err = self.run_cli("accept", *targets, "--code", code, no_input=True)
        self.assertEqual(code_, 0, out + err)

    def test_s3_a_code_on_the_single_form_or_plain_render_is_refused(self):
        self.two()
        os.chdir(self.north)
        for argv in (("accept", "3", "--code", "ABCDEF"),
                     ("render", "--code", "ABCDEF")):
            code_, out, err = self.run_cli(*argv)
            self.assertEqual(code_, 2, out + err)
            self.assertIn("--code", err)


PERSON_NONE = ["zsh", "login"]


class Step3Repair(Helper):

    def stopped(self):
        """A batch stopped after its journal, before its first replacement."""
        targets = self.two()

        class Yes:
            source = "a test's yes"

            def __call__(self, digest, err):
                return None

        patch, _calls = stopping("replace", 2)
        with mock.patch.object(batchaccept, "authorizer", return_value=Yes()):
            with patch:
                with self.assertRaises(Stop):
                    self.run_cli("accept", *targets)
        os.chdir(self.north)
        self.assertTrue(os.path.exists(JOURNAL))

    def test_s3_repair_with_the_helper_s_code_completes_and_burns(self):
        self.stopped()
        code, _out, _err = self.mint("repair")
        self.assertIn(b"DECISIONS.md", self.shown.written)
        self.ok("render", "--repair", "--code", code)
        self.assertFalse(os.path.exists(JOURNAL))
        self.assertEqual(self.records(), [])

    def test_s3_repair_with_a_wrong_code_keeps_the_journal_and_the_record(self):
        self.stopped()
        code, _out, _err = self.mint("repair")
        wrong = "ZZZZZZ" if code != "ZZZZZZ" else "YYYYYY"
        code_, out, err = self.run_cli("render", "--repair", "--code", wrong)
        self.assertEqual(code_, 2, out + err)
        self.assertTrue(os.path.exists(JOURNAL))
        self.assertEqual(len(self.records()), 1)

    def test_s3_an_accept_code_does_not_repair(self):
        self.stopped()
        code, _out, _err = self.mint("repair")
        for path in self.records():
            os.rename(path, path.replace(os.sep + "repair.", os.sep + "accept."))
        code_, out, err = self.run_cli("render", "--repair", "--code", code)
        self.assertEqual(code_, 2, out + err)
        self.assertTrue(os.path.exists(JOURNAL))
