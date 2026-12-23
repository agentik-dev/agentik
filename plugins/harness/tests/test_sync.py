"""Unit tests for `agentik harness sync` user-home Auggie settings merge (zero repo `.augment/` files)."""

import json
import os

from tests.test_harness import HarnessBase


class AuggieSettingsSyncTest(HarnessBase):

    def test_sync_host_auggie_writes_user_settings_and_zero_repo_augment_files(self):
        settings_path = os.path.join(self.home, ".augment", "settings.json")
        rc, out, err = self.run_cli("sync", "--driver", "auggie", "--json", self.repo)
        self.assertEqual(rc, 0, err)
        self.assertTrue(os.path.isfile(settings_path))
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".augment")))
        doc = json.loads(out)
        targets = {a["target"]: a for a in doc["actions"]}
        self.assertEqual(targets[settings_path]["host"], "auggie")
        self.assertEqual(targets[settings_path]["status"], "wrote")

        rc2, out2, _ = self.run_cli("sync", "--host", "auggie", "--json", self.repo)
        self.assertEqual(rc2, 0)
        again = {a["target"]: a["status"] for a in json.loads(out2)["actions"]}
        self.assertEqual(again[settings_path], "fresh")
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".augment")))

    def test_sync_host_all_writes_zero_repo_augment_files(self):
        rc, _, err = self.run_cli("sync", "--host", "all", self.repo)
        self.assertEqual(rc, 0, err)
        self.assertTrue(os.path.isfile(os.path.join(self.home, ".augment", "settings.json")))
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".augment")))

    def test_sync_host_agy_and_claude_write_no_augment_files(self):
        for host in ("agy", "claude"):
            rc, _, err = self.run_cli("sync", "--host", host, self.repo)
            self.assertEqual(rc, 0, err)
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".augment")))

    def test_sync_check_reports_auggie_settings_and_writes_nothing(self):
        settings_path = os.path.join(self.home, ".augment", "settings.json")
        rc, out, _ = self.run_cli("sync", "--driver", "auggie", "--check", "--json", self.repo)
        self.assertEqual(rc, 1, out)
        doc = json.loads(out)
        self.assertTrue(doc["dry_run"])
        states = {a["target"]: a["status"] for a in doc["actions"]}
        self.assertEqual(states[settings_path], "would_write")
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".augment")))
        self.assertFalse(os.path.exists(os.path.join(self.home, ".augment")))

        rc_txt, out_txt, _ = self.run_cli("sync", "--host", "auggie", "--check", self.repo)
        self.assertEqual(rc_txt, 1)
        self.assertIn("settings.json", out_txt)

        rc_sync, _, err_sync = self.run_cli("sync", "--driver", "auggie", self.repo)
        self.assertEqual(rc_sync, 0, err_sync)
        rc_ok, out_ok, _ = self.run_cli("sync", "--driver", "auggie", "--check", "--json", self.repo)
        self.assertEqual(rc_ok, 0, out_ok)
        fresh = {a["target"]: a["status"] for a in json.loads(out_ok)["actions"]}
        self.assertEqual(fresh[settings_path], "fresh")
