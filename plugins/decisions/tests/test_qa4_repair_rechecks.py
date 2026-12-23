"""Row qa4-terminal-challenge-hardening, the cold read's findings F1 and F15: `render --repair`'s
two checks of a temp file's bytes through the descriptor it holds, each reached by a write at
the one moment only it can see. The fixture is step 4's (`test_qa4_repair_swap`): a batch
stopped after its journal, below the test's temporary folder."""

import io
import os
from unittest import mock

from decisions import format2, recover
from decisions.common import Refusal
from tests import test_qa4_challenge_helper as helper
from tests import test_qa4_repair_swap as swap

EVIL = swap.EVIL


class Rechecks(helper.Helper):

    stopped = swap.Step4Swap.stopped
    entries = swap.Step4Swap.entries
    complete = swap.Step4Swap.complete
    approved = swap.Step4Swap.approved
    before = swap.Step4Swap.before

    def assert_approved_or_untouched(self, approved, before):
        """Step 4's assertion, where a target the refused run never made is absent too."""
        made = {target: want for target, want in approved.items()
                if before[target] is not None or os.path.lexists(target)}
        swap.Step4Swap.assert_approved_or_untouched(self, made, before)

    def test_f1_bytes_written_into_the_held_temp_while_asked_are_refused(self):
        # the cold read's F1 (mutant x4, stage 1's probe): the temp's own inode is rewritten
        # while the person types, so only `_place`'s recheck through the descriptor sees it
        self.stopped()
        approved = self.approved()
        before = self.before(approved)

        def in_place(temp):
            fd = os.open(temp, os.O_WRONLY | os.O_TRUNC)
            os.write(fd, EVIL)
            os.close(fd)
        with self.assertRaises(Refusal) as caught:
            self.complete(in_place)
        self.assertIn("its temp file changed after the question", str(caught.exception))
        self.assert_approved_or_untouched(approved, before)

    def test_f15_bytes_swapped_in_after_examine_are_refused_before_the_question(self):
        # the cold read's F15 (mutant y_hold): a rename onto the temp between `examine` and
        # `_hold`; `_hold` checks the bytes it opened, so nothing is asked and nothing written
        self.stopped()
        approved = self.approved()
        before = self.before(approved)
        real = recover.examine

        def examined(*args, **kwargs):
            found = real(*args, **kwargs)
            for _target, temp, _want in found.replace:
                with open(temp + ".evil", "wb") as handle:
                    handle.write(EVIL)
                os.rename(temp + ".evil", temp)
            return found
        path = os.path.join(self.north, "DECISIONS.md")
        bounds = format2.journal_bounds(path, self.north, None)
        asked = []
        with mock.patch.object(recover, "examine", examined):
            with self.assertRaises(Refusal) as caught:
                recover.complete(self.north, io.StringIO(), bounds,
                                 lambda digest, gated: asked.append(digest))
        self.assertIn("holds other bytes than the journal names", str(caught.exception))
        self.assertEqual(asked, [])
        self.assert_approved_or_untouched(approved, before)
        self.assertTrue(os.path.exists(os.path.join(self.north, recover.NAME)))


if __name__ == "__main__":
    import unittest
    unittest.main()
