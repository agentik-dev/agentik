"""Unit tests for `agentik harness sync` writing Auggie's `.augment/commands/` files."""

import json
import os

from tests.test_harness import HarnessBase

COMMANDS = ("agentik-cli-ux.md", "agentik-decisions.md", "agentik-session.md")


class AuggieCommandSyncTest(HarnessBase):

    def command_paths(self, repo=None):
        top = repo or self.repo
        return [os.path.join(top, ".augment", "commands", name) for name in COMMANDS]

    def assert_command_files(self, repo=None):
        for path in self.command_paths(repo):
            self.assertTrue(os.path.isfile(path), path)
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            self.assertTrue(text.startswith("---\ndescription: "), path)
            head = text.split("---", 2)[1]
            self.assertNotIn("\nname:", head, path)
            self.assertNotIn("\u2014", text, path)
            self.assertTrue(all(ord(ch) < 0x1F000 for ch in text), path)
            self.assertIn("\n# ", text, path)

    def test_sync_host_auggie_writes_three_command_files(self):
        rc, out, err = self.run_cli("sync", "--host", "auggie", "--json", self.repo)
        self.assertEqual(rc, 0, err)
        self.assert_command_files()
        doc = json.loads(out)
        targets = {a["target"]: a for a in doc["actions"]}
        for path in self.command_paths():
            self.assertEqual(targets[path]["host"], "auggie")
            self.assertEqual(targets[path]["status"], "wrote")
        self.assertTrue(os.path.isfile(os.path.join(self.home, ".augment", "settings.json")))

        rc2, out2, _ = self.run_cli("sync", "--host", "auggie", "--json", self.repo)
        self.assertEqual(rc2, 0)
        again = {a["target"]: a["status"] for a in json.loads(out2)["actions"]}
        for path in self.command_paths():
            self.assertEqual(again[path], "fresh")

    def test_sync_host_all_writes_command_files(self):
        rc, _, err = self.run_cli("sync", "--host", "all", self.repo)
        self.assertEqual(rc, 0, err)
        self.assert_command_files()

    def test_sync_host_agy_and_claude_write_no_command_files(self):
        for host in ("agy", "claude"):
            rc, _, err = self.run_cli("sync", "--host", host, self.repo)
            self.assertEqual(rc, 0, err)
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".augment", "commands")))

    def test_sync_check_reports_command_files_and_writes_nothing(self):
        rc, out, _ = self.run_cli("sync", "--host", "auggie", "--check", "--json", self.repo)
        self.assertEqual(rc, 1, out)
        doc = json.loads(out)
        self.assertTrue(doc["dry_run"])
        states = {a["target"]: a["status"] for a in doc["actions"]}
        for path in self.command_paths():
            self.assertEqual(states[path], "would_write")
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".augment")))
        self.assertFalse(os.path.exists(os.path.join(self.home, ".augment")))

        rc_txt, out_txt, _ = self.run_cli("sync", "--host", "auggie", "--check", self.repo)
        self.assertEqual(rc_txt, 1)
        for name in COMMANDS:
            self.assertIn(name, out_txt)

        rc_sync, _, err_sync = self.run_cli("sync", "--host", "auggie", self.repo)
        self.assertEqual(rc_sync, 0, err_sync)
        rc_ok, out_ok, _ = self.run_cli("sync", "--host", "auggie", "--check", "--json", self.repo)
        self.assertEqual(rc_ok, 0, out_ok)
        fresh = {a["target"]: a["status"] for a in json.loads(out_ok)["actions"]}
        for path in self.command_paths():
            self.assertEqual(fresh[path], "fresh")
