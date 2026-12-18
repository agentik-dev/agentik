"""Row qa4-terminal-challenge-hardening, step 4 (the refuter's B4, probe p2): while the person
types the code, another process of the user swaps the temp file a stopped write names, by a
rename of other bytes onto its path or by a link. `render --repair` renames nothing it did not
create, so the target gets the approved bytes or nothing, and never a link."""

import hashlib
import io
import json
import os

from decisions import format2, recover
from tests import test_qa4_code_use as use
from tests.test_qa4_challenge_helper import Helper

EVIL = b"SWAPPED: bytes the person never approved\n"


class Step4Swap(Helper):

    stopped = use.Step3Repair.stopped

    def entries(self):
        with open(os.path.join(self.north, recover.NAME), encoding="utf-8") as handle:
            return json.load(handle)["files"]

    def complete(self, swap):
        """`recover.complete` on north's journal, `swap` run while the question is asked."""
        path = os.path.join(self.north, "DECISIONS.md")
        bounds = format2.journal_bounds(path, self.north, None)
        asked = []

        def confirm(digest, gated):
            asked.append(digest)
            for entry in self.entries():
                swap(entry["temp"])
        recover.complete(self.north, io.StringIO(), bounds, confirm)
        self.assertEqual(len(asked), 1)

    def approved(self):
        return {e["target"]: e["sha256"] for e in self.entries()}

    def assert_approved_or_untouched(self, approved, before):
        for target, want in approved.items():
            self.assertFalse(os.path.islink(target), target)
            with open(target, "rb") as handle:
                data = handle.read()
            self.assertNotIn(EVIL, data)
            self.assertIn(hashlib.sha256(data).hexdigest(), (want, before.get(target)))

    def before(self, approved):
        out = {}
        for target in approved:
            try:
                with open(target, "rb") as handle:
                    out[target] = hashlib.sha256(handle.read()).hexdigest()
            except FileNotFoundError:
                out[target] = None
        return out

    def test_s4_bytes_renamed_onto_the_temp_while_asked_never_reach_the_target(self):
        self.stopped()
        approved = self.approved()
        before = self.before(approved)

        def swap(temp):
            evil = temp + ".evil"
            with open(evil, "wb") as handle:
                handle.write(EVIL)
            os.rename(evil, temp)
        try:
            self.complete(swap)
        except Exception:
            pass
        self.assert_approved_or_untouched(approved, before)

    def test_s4_a_link_put_at_the_temp_while_asked_never_becomes_the_target(self):
        self.stopped()
        approved = self.approved()
        before = self.before(approved)
        outside = os.path.join(self.tmp, "outside")
        with open(outside, "wb") as handle:
            handle.write(EVIL)

        def link(temp):
            os.unlink(temp)
            os.symlink(outside, temp)
        try:
            self.complete(link)
        except Exception:
            pass
        self.assert_approved_or_untouched(approved, before)
        with open(outside, "rb") as handle:
            self.assertEqual(handle.read(), EVIL)

    def test_s4_the_target_is_placed_from_a_folder_the_run_made(self):
        self.stopped()
        approved = self.approved()
        made = []
        real = recover.tempfile.mkdtemp

        def mkdtemp(*args, **kwargs):
            folder = real(*args, **kwargs)
            made.append((folder, oct(os.stat(folder).st_mode & 0o777)))
            return folder
        recover.tempfile.mkdtemp = mkdtemp
        try:
            self.complete(lambda temp: None)
        finally:
            recover.tempfile.mkdtemp = real
        self.assertEqual(len(made), len(approved))
        self.assertTrue(all(mode == "0o700" and not os.path.exists(folder)
                            for folder, mode in made))
        for target, want in approved.items():
            with open(target, "rb") as handle:
                self.assertEqual(hashlib.sha256(handle.read()).hexdigest(), want)
