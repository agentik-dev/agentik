"""Tests for K2 (s4-prep-distill-holdouts) harness CLI wiring (`milestone distill`, `holdouts run`).

Python 3.9 floor; standard library only.
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HARNESS_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = HARNESS_ROOT.parents[1]
GHERKIN_RUN = str(REPO_ROOT / "packages" / "commons" / "scripts" / "gherkin-run")

from agentik_harness import VERSION  # noqa: E402
from agentik_harness import cli as harness_cli  # noqa: E402


def _init_git_repo(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    email = "builder" + "@" + "example.invalid"
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q", str(path)], check=True, env=env)
    (path / "README.txt").write_text("fixture\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(path), "add", "README.txt"], check=True, env=env)
    subprocess.run(
        [
            "git",
            "-C",
            str(path),
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=" + email,
            "commit",
            "-q",
            "-m",
            "init fixture",
        ],
        check=True,
        env=env,
    )


def _git_common_dir(path: Path) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    out = subprocess.check_output(
        ["git", "-C", str(path), "rev-parse", "--path-format=absolute", "--git-common-dir"],
        env=env,
    )
    return out.decode("utf-8").strip()


class TestK2MilestoneHoldoutsCLI(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.repo = self.tmp / "product-repo"
        self.repo.mkdir()
        self.db_path = self.tmp / "state.db"

    def tearDown(self):
        self._tmp.cleanup()

    def _run(self, argv, env=None):
        out, err = io.StringIO(), io.StringIO()
        merged_env = dict(os.environ)
        merged_env["NO_COLOR"] = "1"
        if env:
            merged_env.update(env)
        rc = harness_cli.main(argv, out=out, err=err, env=merged_env)
        return rc, out.getvalue(), err.getvalue()

    def test_T2_checkout_ignores_repo_store_and_migrate_names_activation(self):
        from agentik_core import state_db
        local = self.repo / "state/state.db"
        local.parent.mkdir()
        state_db.open(local, create=True).close()
        home = self.tmp / "home"
        home.mkdir()
        env = {"AGENTIK_STATE_DB": "", "HOME": str(home), "CLAUDE_CONFIG_DIR": str(home / "cc")}
        for key in ("STATE", "CACHE", "CONFIG", "DATA"):
            env["XDG_" + key + "_HOME"] = str(home / key)
        for argv in (["holdouts", "run", "app"], ["milestone", "distill", "1"]):
            rc, out, err = self._run(argv + ["--repo", str(self.repo), "--json"], env)
            self.assertEqual(rc, 2, out + err)
            self.assertIn("AGENTIK_STATE_DB", out + err)
            self.assertEqual(list(home.iterdir()), [])
        rc, out, err = self._run(["state", "migrate", "--db", str(local), "--json"], env)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("scripts/activate-store", out + err)

    def test_r3_verbs_and_version_registered(self):
        self.assertIn("milestone", harness_cli.HARNESS_ONLY_VERBS)
        self.assertIn("milestone", harness_cli.HARNESS_ONLY_SUMMARIES)
        self.assertIn("holdouts", harness_cli.HARNESS_ONLY_VERBS)
        self.assertIn("holdouts", harness_cli.HARNESS_ONLY_SUMMARIES)
        manifest = json.loads(
            (HARNESS_ROOT / "plugin" / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
        )
        self.assertEqual(manifest["version"], VERSION)
        self.assertGreaterEqual(tuple(int(p) for p in VERSION.split(".")[:3]), (0, 5, 23))

    def test_r3_help_pages_zero_side_effects(self):
        for argv in (
            ["milestone", "--help"],
            ["milestone", "distill", "--help"],
            ["holdouts", "--help"],
            ["holdouts", "run", "--help"],
        ):
            rc, out, err = self._run(argv)
            self.assertEqual(rc, 0, f"{argv} failed: {err}")
            self.assertTrue(out.strip())
        for argv in (
            ["milestone", "--json"],
            ["holdouts", "--json"],
        ):
            rc_m, out_m, _err_m = self._run(argv)
            self.assertEqual(rc_m, 2)
            self.assertFalse(json.loads(out_m)["ok"])
        self.assertFalse(self.db_path.exists())

    def test_r3_milestone_distill_cli_writes_artifacts(self):
        from agentik_core import state_db

        conn = state_db.open(str(self.db_path), create=True)
        try:
            state_db.park_finding(
                conn,
                records_repo="demo-records", identity=state_db.repo_identity(str(self.repo)),
                ext_id="F10",
                level="S3",
                finding="Keep outputs atomic",
                now=1765620000.0,
                area="core",
            )
        finally:
            conn.close()

        rc, out, err = self._run(
            [
                "milestone",
                "distill",
                "4",
                "--repo",
                str(self.repo),
                "--db",
                str(self.db_path),
                "--item",
                "core:R1.1: Shipped atomic milestone distill",
                "--item",
                "Tidied scratch fixtures [non-spec]",
                "--json",
            ]
        )
        self.assertEqual(rc, 0, err)
        payload = json.loads(out)
        self.assertEqual(payload["milestone"], "4")
        self.assertTrue((self.repo / "STATE.md").is_file())
        self.assertTrue((self.repo / "DELTA-m4.md").is_file())
        self.assertTrue((self.repo / "state" / "snapshot-open.json").is_file())

        # Global --json flag before verb also works
        rc2, out2, err2 = self._run(
            [
                "--json",
                "milestone",
                "distill",
                "4",
                "--repo",
                str(self.repo),
                "--db",
                str(self.db_path),
                "--item",
                "core:R1.1: Shipped atomic milestone distill",
            ]
        )
        self.assertEqual(rc2, 0, err2)
        self.assertEqual(json.loads(out2)["milestone"], "4")

    def test_r5_milestone_distill_says_a_standing_snapshot_was_replaced_unread(self):
        from agentik_core import state_db

        conn = state_db.open(str(self.db_path), create=True)
        try:        # the store knows the repository as a product's
            state_db.park_finding(
                conn, records_repo="demo-records",
                identity=state_db.repo_identity(str(self.repo)), ext_id="F10", level="S3",
                finding="Keep outputs atomic", now=1765620000.0)
        finally:
            conn.close()
        argv = ["milestone", "distill", "4", "--repo", str(self.repo), "--db", str(self.db_path)]
        snap = self.repo / "state" / "snapshot-open.json"
        snap.parent.mkdir()
        snap.write_bytes(b"<<<<<<< an unmerged file")
        rc, out, err = self._run(argv + ["--json"])
        self.assertEqual(rc, 0, err)
        why = json.loads(out)["standing_snapshot"]
        self.assertIn("not JSON", why)
        snap.write_bytes(b"<<<<<<< an unmerged file")
        rc, out, err = self._run(argv)
        self.assertEqual(rc, 0, err)
        said = " ".join(out.split())
        self.assertIn("standing_snapshot", said)
        self.assertIn("replaced unread, so no closure is carried from it: " + " ".join(why.split()),
                      said)
        rc, out, err = self._run(argv)
        self.assertEqual(rc, 0, err)
        self.assertNotIn("standing_snapshot", out)

    def test_r3_milestone_distill_refuses_symlink(self):
        from agentik_core import state_db

        state_db.open(str(self.db_path), create=True).close()
        decoy = self.tmp / "decoy.md"
        decoy.write_text("safe\n", encoding="utf-8")
        os.symlink(str(decoy), str(self.repo / "STATE.md"))

        rc, _out, err = self._run(
            [
                "milestone",
                "distill",
                "1",
                "--repo",
                str(self.repo),
                "--db",
                str(self.db_path),
                "--item",
                "Task [non-spec]",
            ]
        )
        self.assertNotEqual(rc, 0)
        self.assertEqual(decoy.read_text(encoding="utf-8"), "safe\n")
        self.assertFalse((self.repo / "DELTA-m1.md").exists())

    def test_r3_holdouts_run_unknown_target_exits_1(self):
        from agentik_core import state_db

        state_db.open(str(self.db_path), create=True).close()
        rc, out, _err = self._run(
            [
                "holdouts",
                "run",
                "nonexistent-target",
                "--repo",
                str(self.repo),
                "--db",
                str(self.db_path),
                "--json",
            ]
        )
        self.assertEqual(rc, 1)
        payload = json.loads(out)
        self.assertFalse(payload["ok"])

    def test_r3_holdouts_run_pass_and_blind_fail_cli(self):
        from agentik_core import state_db

        state_db.open(str(self.db_path), create=True).close()
        target_repo = self.tmp / "target-app"
        _init_git_repo(target_repo)
        common = _git_common_dir(target_repo)

        cfg_dir = self.repo / ".claude" / "agentik"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        (cfg_dir / "config.yaml").write_text(
            "schema: agentik.repo/1\n"
            "role: product\n"
            "targets:\n"
            "  app:\n"
            f"    checkout: {target_repo}\n"
            f"    git_common_dir: {common}\n",
            encoding="utf-8",
        )

        hdir = self.repo / "holdouts" / "app"
        sdir = hdir / "steps"
        sdir.mkdir(parents=True, exist_ok=True)
        (hdir / "check.feature").write_text(
            "@spec-1.2\n"
            "Feature: CLI blind check\n"
            "  @core:R2.1 @secret-tag\n"
            "  Scenario: SECRET_SCENARIO_TITLE\n"
            "    Then invariant holds\n",
            encoding="utf-8",
        )
        (sdir / "steps.py").write_text(
            "from gherkin_run import step\n"
            "@step(r'invariant holds')\n"
            "def ok(ctx):\n"
            "    assert True\n",
            encoding="utf-8",
        )

        rc, out, err = self._run(
            [
                "holdouts",
                "run",
                "app",
                "--repo",
                str(self.repo),
                "--db",
                str(self.db_path),
                "--gherkin-run",
                GHERKIN_RUN,
                "--json",
            ]
        )
        self.assertEqual(rc, 0, err)
        doc = json.loads(out)
        self.assertEqual(doc["passed"], 1)
        self.assertEqual(doc["failed"], 0)
        self.assertEqual(doc["total"], 1)
        self.assertEqual(doc["failed_tags"], [])

        # Now make it fail and ensure zero leaks on stdout or stderr
        (sdir / "steps.py").write_text(
            "from gherkin_run import step\n"
            "@step(r'invariant holds')\n"
            "def bad(ctx):\n"
            "    assert False, 'SECRET_DIFF_PAYLOAD_999'\n",
            encoding="utf-8",
        )
        rc2, out2, err2 = self._run(
            [
                "holdouts",
                "run",
                "app",
                "--repo",
                str(self.repo),
                "--db",
                str(self.db_path),
                "--gherkin-run",
                GHERKIN_RUN,
                "--json",
            ]
        )
        self.assertEqual(rc2, 1)
        doc2 = json.loads(out2)
        self.assertEqual(doc2["passed"], 0)
        self.assertEqual(doc2["failed"], 1)
        self.assertEqual(doc2["total"], 1)
        self.assertEqual(doc2["failed_tags"], ["@spec-1.2", "core:R2.1"])
        combined = out2 + "\n" + err2
        self.assertNotIn("SECRET_SCENARIO_TITLE", combined)
        self.assertNotIn("SECRET_DIFF_PAYLOAD_999", combined)
        self.assertNotIn("secret-tag", combined)

        # Human output on failure leaks nothing; --retries 1 runs 2 attempts; --retries > 1 is refused
        rc_bad_retry, out_bad_retry, _err_bad_retry = self._run(
            [
                "holdouts",
                "run",
                "app",
                "--repo",
                str(self.repo),
                "--db",
                str(self.db_path),
                "--retries",
                "5",
                "--gherkin-run",
                GHERKIN_RUN,
                "--json",
            ]
        )
        self.assertEqual(rc_bad_retry, 2)
        self.assertFalse(json.loads(out_bad_retry)["ok"])

        rc3, out3, err3 = self._run(
            [
                "holdouts",
                "run",
                "app",
                "--repo",
                str(self.repo),
                "--db",
                str(self.db_path),
                "--retries",
                "1",
                "--gherkin-run",
                GHERKIN_RUN,
            ]
        )
        self.assertEqual(rc3, 1)
        combined3 = out3 + "\n" + err3
        self.assertIn("attempts: 2", combined3)
        self.assertIn("@spec-1.2", combined3)
        self.assertIn("core:R2.1", combined3)
        self.assertNotIn("SECRET_SCENARIO_TITLE", combined3)
        self.assertNotIn("SECRET_DIFF_PAYLOAD_999", combined3)
        self.assertNotIn("secret-tag", combined3)

    def test_r3_vendored_agentik_core_loader(self):
        distill_mod, holdouts_mod, state_db_mod = harness_cli._load_agentik_core()
        self.assertTrue(hasattr(distill_mod, "distill_milestone"))
        self.assertTrue(hasattr(holdouts_mod, "run_holdouts"))
        self.assertTrue(hasattr(state_db_mod, "export_snapshot"))


if __name__ == "__main__":
    unittest.main()
