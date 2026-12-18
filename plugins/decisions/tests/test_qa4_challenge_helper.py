"""Row qa4-terminal-challenge-hardening, step 2: the helper `agentik decisions challenge`.

The fixture is dc2's (`Batch`): two made-up ledgers' drafts. The environment, the ancestors and
the direct run's terminal are `batchaccept.HOST`'s; the helper's terminal (checks 2 and 3 in
production), the home its record folder is under and the clock are `codes.HOST`'s; each is
replaced here, so no test opens `/dev/tty` or writes under the live home."""

import hashlib
import json
import os
import re
import stat
from unittest import mock

from decisions import batchaccept, codes
from tests.test_dc2_batch_accept import DIGEST, PERSON, Batch, FakeTerminal

NOW = 1_900_000_000.0
SHOWN_CODE = re.compile(rb"the code for (accept|render --repair) sha256 [0-9a-f]{12} is "
                        rb"([A-Z0-9]{6});")


class Helper(Batch):

    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.tmp, "home-of-maple")
        os.makedirs(self.home)
        self.shown = FakeTerminal(lambda written: b"")
        self.helper_host(lambda: self.shown)

    def helper_host(self, tty):
        patch = mock.patch.dict(codes.HOST, {"home": lambda: self.home, "now": lambda: NOW,
                                             "tty": tty})
        patch.start()
        self.addCleanup(patch.stop)

    def records(self):
        folder = os.path.join(self.home, codes.CODE_RECORDS)
        if not os.path.isdir(folder):
            return []
        return sorted(os.path.join(folder, name) for name in os.listdir(folder))

    def mint(self, *argv):
        """Run the helper; (code shown at the terminal, stdout, stderr)."""
        code, out, err = self.run_cli("challenge", *argv)
        self.assertEqual(code, 0, out + err)
        found = SHOWN_CODE.search(self.shown.written)
        return found.group(2).decode("ascii"), out, err


class Step2Helper(Helper):

    def test_s2_the_code_is_at_the_terminal_alone_with_the_preview_and_digest(self):
        targets = self.two()
        _c, preview, _e = self.run_cli("accept", *targets, "--preview")
        want = DIGEST.findall(preview)[0]
        code, out, err = self.mint("accept", *targets)
        written = self.shown.written.decode("utf-8")
        self.assertIn("batch: sha256 %s" % want, written)
        self.assertIn("ledger north/DECISIONS.md", written)
        self.assertNotIn(code, out + err)
        self.assertIn(want[:12], out)

    def test_s2_the_record_holds_salt_hash_action_digest_and_expiry(self):
        targets = self.two()
        _c, preview, _e = self.run_cli("accept", *targets, "--preview")
        want = DIGEST.findall(preview)[0]
        code, _out, _err = self.mint("accept", *targets)
        [path] = self.records()
        self.assertEqual(stat.S_IMODE(os.lstat(path).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.lstat(os.path.dirname(path)).st_mode), 0o700)
        with open(path, encoding="utf-8") as handle:
            record = json.load(handle)
        self.assertEqual(record["action"], "accept")
        self.assertEqual(record["digest"], want)
        self.assertEqual(record["expires"], NOW + codes.LIFE)
        self.assertLessEqual(codes.LIFE, 30 * 60)
        salt = bytes.fromhex(record["salt"])
        self.assertEqual(len(salt), 16)
        self.assertEqual(record["hash"], hashlib.sha256(salt + code.encode()).hexdigest())
        self.assertNotIn(code, json.dumps(record))

    def test_s2_each_code_is_its_own_file(self):
        targets = self.two()
        first, _o, _e = self.mint("accept", *targets)
        second, _o, _e = self.mint("accept", *targets)
        self.assertEqual(len(self.records()), 2)

    def test_s2_check1_refuses_before_the_terminal_is_opened(self):
        targets = self.two()
        opened = []
        self.helper_host(lambda: opened.append(1) or self.shown)
        for env, ancestors in (({"CLAUDECODE": "1"}, PERSON),
                               ({}, ["zsh", "claude", "login"])):
            self.host(env=env, ancestors=ancestors, answer=None)
            code, out, err = self.run_cli("challenge", "accept", *targets)
            self.assertEqual(code, 2, out + err)
            self.assertIn("agent's session", " ".join(err.split()))
        self.assertEqual(opened, [])
        self.assertEqual(self.records(), [])

    def test_s2_checks_2_and_3_refuse_before_any_code(self):
        targets = self.two()

        def not_persons():
            raise batchaccept.Attached("the terminal ttys044 is not shown to be a user's "
                                       "terminal session (its leader's parent is `process 1`)")
        self.helper_host(not_persons)
        code, out, err = self.run_cli("challenge", "accept", *targets)
        self.assertEqual(code, 2, out + err)
        self.assertIn("not one of your own", " ".join(err.split()))
        self.assertEqual(self.records(), [])

    def test_s2_the_helper_s_terminal_takes_checks_2_and_3(self):
        # the production opener judges by `terminal.person_refusal`, check 3 included
        from decisions import terminal
        calls = []

        class Opened:
            def close(self):
                calls.append("closed")

        with mock.patch("builtins.open", return_value=Opened()), \
                mock.patch.object(terminal, "person_refusal",
                                  side_effect=lambda term: calls.append("judged") or "tmux"):
            with self.assertRaises(batchaccept.Attached):
                codes._open_person_tty()
        self.assertEqual(calls, ["judged", "closed"])

    def test_s2_repair_with_no_stopped_write_makes_no_code(self):
        self.two()
        os.chdir(self.north)
        code, out, err = self.run_cli("challenge", "repair")
        self.assertEqual(code, 2, out + err)
        self.assertIn("takes no code", " ".join(err.split()))
        self.assertEqual(self.records(), [])

    def test_s2_a_bare_number_is_refused(self):
        self.two()
        code, out, err = self.run_cli("challenge", "accept", "3")
        self.assertEqual(code, 2, out + err)
        self.assertEqual(self.records(), [])

    def test_s2_a_record_folder_open_to_others_is_refused(self):
        targets = self.two()
        folder = os.path.join(self.home, codes.CODE_RECORDS)
        os.makedirs(folder)
        os.chmod(folder, 0o755)
        code, out, err = self.run_cli("challenge", "accept", *targets)
        self.assertEqual(code, 2, out + err)
        self.assertIn("0700", err)
        self.assertEqual(os.listdir(folder), [])
