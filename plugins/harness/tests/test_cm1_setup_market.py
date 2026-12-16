"""CM1 n91 tests: setup step 2 and doctor warn when agentik marketplace lacks a chosen plugin (R8)."""

import io
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

from agentik_harness import VERSION
from agentik_harness.cli import main as cli_main
from agentik_suite import apply, doctor, plan

REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_LIB = str(REPO_ROOT / "plugin" / "lib")


class SetupMarketWarnTest(unittest.TestCase):
    """R8: step 2 reads installLocation/.claude-plugin/marketplace.json and warns on absent plugins."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        self.home = os.path.join(self.root, "home")
        self.bin = os.path.join(self.root, "bin")
        self.config = os.path.join(self.home, ".claude")
        self.mkt_dir = os.path.join(self.home, ".local", "share", "agentik", "marketplace")
        os.makedirs(os.path.join(self.config, "plugins"), exist_ok=True)
        os.makedirs(self.bin, exist_ok=True)
        # Stub claude and git on PATH so step 1 is ok.
        for cmd in ("claude", "git"):
            exe = os.path.join(self.bin, cmd)
            with open(exe, "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\nexit 0\n")
            os.chmod(exe, 0o755)
        self.env = {
            "HOME": self.home,
            "CLAUDE_CONFIG_DIR": self.config,
            "PATH": self.bin + os.pathsep + "/usr/bin:/bin",
            "PYTHONDONTWRITEBYTECODE": "1",
        }

    def tearDown(self):
        # Restore permissions on any chmodded file before cleanup.
        for dirpath, dirnames, filenames in os.walk(self.root):
            for name in dirnames + filenames:
                p = os.path.join(dirpath, name)
                try:
                    os.chmod(p, 0o755 if os.path.isdir(p) else 0o644)
                except OSError:
                    pass
        self.tmp.cleanup()

    def _write_known(self, source, install_location):
        path = os.path.join(self.config, "plugins", "known_marketplaces.json")
        entry = {"source": source}
        if install_location is not None:
            entry["installLocation"] = install_location
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"agentik": entry}, fh)

    def _write_marketplace(self, body, raw=False):
        mpath = os.path.join(self.mkt_dir, ".claude-plugin", "marketplace.json")
        os.makedirs(os.path.dirname(mpath), exist_ok=True)
        with open(mpath, "w", encoding="utf-8") as fh:
            if raw:
                fh.write(body)
            else:
                json.dump(body, fh)
        return mpath

    def _step2(self, names):
        steps = plan.build(names, self.env, PLUGIN_LIB, "agentik-harness", VERSION,
                           cwd=self.home, hosts=("claude",))
        step2 = [s for s in steps if s["n"] == 2 and s["id"] == "marketplace"]
        self.assertEqual(len(step2), 1)
        return step2[0], steps

    def _run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        code = cli_main(argv, out=out, err=err, env=self.env)
        return code, out.getvalue(), err.getvalue()

    def test_directory_source_lacking_chosen_plugin_warns(self):
        self._write_known({"source": "directory", "path": self.mkt_dir}, self.mkt_dir)
        self._write_marketplace({"name": "agentik", "plugins": [{"name": "session"}]})
        s2, _ = self._step2(["session", "spec"])
        self.assertEqual(s2["state"], "warn")
        self.assertIsNone(s2["command"])
        self.assertEqual(s2["mid"], "setup.market.lacks.local")
        self.assertEqual(s2["values"]["names"], "spec")
        code, out, _ = self._run_cli(["setup", "session", "spec", "--dry-run", "--plain", "--host", "claude"])
        self.assertEqual(code, 0)
        self.assertIn("spec", out)
        self.assertIn("make local-marketplace", out)
        self.assertIn("~/.local/share/agentik/marketplace", out)

    def test_github_source_lacking_chosen_plugin_warns(self):
        self._write_known({"source": "github", "repo": "agentik-dev/agentik-commons"}, self.mkt_dir)
        self._write_marketplace({"name": "agentik", "plugins": [{"name": "session"}]})
        s2, _ = self._step2(["session", "spec"])
        self.assertEqual(s2["state"], "warn")
        self.assertIsNone(s2["command"])
        self.assertEqual(s2["mid"], "setup.market.lacks")
        self.assertEqual(s2["values"]["names"], "spec")
        code, out, _ = self._run_cli(["setup", "session", "spec", "--dry-run", "--plain", "--host", "claude"])
        self.assertEqual(code, 0)
        self.assertIn("spec", out)
        self.assertIn("claude plugin marketplace update agentik", out)

    def test_listed_plugin_is_ok(self):
        self._write_known({"source": "directory", "path": self.mkt_dir}, self.mkt_dir)
        self._write_marketplace({"name": "agentik", "plugins": [{"name": "session"}, {"name": "spec"}]})
        s2, _ = self._step2(["session", "spec"])
        self.assertEqual(s2["state"], "ok")
        self.assertEqual(s2["mid"], "setup.market.ok")

    def test_unreadable_or_malformed_marketplace_stays_ok(self):
        cases = [
            ("absent", None, False),
            ("not_json", "{broken", True),
            ("not_object_list", [], False),
            ("not_object_str", "hello", False),
            ("no_plugins_key", {"name": "agentik"}, False),
            ("plugins_not_list", {"name": "agentik", "plugins": {"session": {}}}, False),
        ]
        for label, body, is_raw in cases:
            with self.subTest(case=label):
                mpath = os.path.join(self.mkt_dir, ".claude-plugin", "marketplace.json")
                if os.path.exists(mpath):
                    os.unlink(mpath)
                self._write_known({"source": "directory", "path": self.mkt_dir}, self.mkt_dir)
                if body is not None:
                    self._write_marketplace(body, raw=is_raw)
                s2, _ = self._step2(["spec"])
                self.assertEqual(s2["state"], "ok", label)
                self.assertEqual(s2["mid"], "setup.market.ok", label)

        # Unreadable file (directory at marketplace.json path, and chmod 000 if non-root).
        with self.subTest(case="unreadable_dir"):
            mpath = os.path.join(self.mkt_dir, ".claude-plugin", "marketplace.json")
            if os.path.isfile(mpath):
                os.unlink(mpath)
            os.makedirs(mpath, exist_ok=True)
            s2, _ = self._step2(["spec"])
            self.assertEqual(s2["state"], "ok")
            os.rmdir(mpath)

        if os.geteuid() != 0:
            with self.subTest(case="unreadable_mode_000"):
                mpath = self._write_marketplace({"name": "agentik", "plugins": []})
                os.chmod(mpath, 0)
                s2, _ = self._step2(["spec"])
                os.chmod(mpath, stat.S_IRUSR | stat.S_IWUSR)
                self.assertEqual(s2["state"], "ok")

    def test_foreign_source_plugin_is_not_counted(self):
        self._write_known({"source": "directory", "path": self.mkt_dir}, self.mkt_dir)
        self._write_marketplace({"name": "agentik", "plugins": [{"name": "session"}]})
        # Install spec from a foreign marketplace so its finder row kind is "plugin", not "own"/"absent".
        foreign_root = os.path.join(self.root, "foreign-spec")
        os.makedirs(os.path.join(foreign_root, ".claude-plugin"), exist_ok=True)
        with open(os.path.join(foreign_root, ".claude-plugin", "plugin.json"), "w", encoding="utf-8") as fh:
            json.dump({"name": "spec", "version": "1.0.0"}, fh)
        with open(os.path.join(self.config, "plugins", "installed_plugins.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "version": 2,
                "plugins": {
                    "spec@other-market": [{
                        "scope": "user",
                        "version": "1.0.0",
                        "installPath": foreign_root,
                    }],
                },
            }, fh)
        s2, _ = self._step2(["session", "spec"])
        self.assertEqual(s2["state"], "ok")
        self.assertEqual(s2["mid"], "setup.market.ok")

    def test_run_list_is_unchanged_by_market_warn(self):
        self._write_known({"source": "directory", "path": self.mkt_dir}, self.mkt_dir)
        self._write_marketplace({"name": "agentik", "plugins": [{"name": "session"}, {"name": "spec"}]})
        _, ok_steps = self._step2(["session", "spec"])
        self._write_marketplace({"name": "agentik", "plugins": [{"name": "session"}]})
        s2, warn_steps = self._step2(["session", "spec"])
        self.assertEqual(s2["state"], "warn")
        self.assertEqual(
            [s["command"] for s in apply.runnable(warn_steps)],
            [s["command"] for s in apply.runnable(ok_steps)],
        )

    def test_doctor_reads_market_lacks_as_warn(self):
        self._write_known({"source": "directory", "path": self.mkt_dir}, self.mkt_dir)
        self._write_marketplace({"name": "agentik", "plugins": []})
        # Install session@agentik so doctor plans session (kind "own") against agentik marketplace.
        sess_root = os.path.join(self.config, "plugins", "cache", "agentik", "session", "1.0.0")
        os.makedirs(os.path.join(sess_root, ".claude-plugin"), exist_ok=True)
        with open(os.path.join(sess_root, ".claude-plugin", "plugin.json"), "w", encoding="utf-8") as fh:
            json.dump({"name": "session", "version": "1.0.0"}, fh)
        with open(os.path.join(self.config, "plugins", "installed_plugins.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "version": 2,
                "plugins": {
                    "session@agentik": [{
                        "scope": "user",
                        "version": "1.0.0",
                        "installPath": sess_root,
                    }],
                },
            }, fh)
        code, out, err = self._run_cli(["doctor", "--json", "--host", "claude"])
        self.assertIn(code, (0, 1), err)
        data = json.loads(out)
        suite_checks = data["tools"][0]["checks"]
        mkt_checks = [c for c in suite_checks if c["name"] == "marketplace agentik"]
        self.assertEqual(len(mkt_checks), 1, suite_checks)
        self.assertEqual(mkt_checks[0]["status"], "warn")
        self.assertIn("session", mkt_checks[0]["detail"])
        self.assertIn("setup.market.lacks", doctor.FACT)
        self.assertIn("setup.market.lacks.local", doctor.FACT)
        self.assertEqual(doctor.FACT["setup.market.lacks"], "doctor.plan.market.lacks")
        self.assertEqual(doctor.FACT["setup.market.lacks.local"], "doctor.plan.market.lacks")


if __name__ == "__main__":
    unittest.main()
