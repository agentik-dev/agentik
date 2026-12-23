"""Row J4 (`s3-content-external-postures`): tests for external target wiring in `agentik_harness.exec_run`."""

import json
import os
import shutil
import subprocess
import sys
import unittest
from unittest import mock

from tests.test_exec_run import FAKE_BIN_PY
from tests.test_harness import HarnessBase


def _clean_git_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(cwd, *args):
    subprocess.run(
        ["git", "-C", cwd, *args],
        capture_output=True,
        text=True,
        env=_clean_git_env(),
        check=True,
    )


def _init_repo(path):
    os.makedirs(path, exist_ok=True)
    _git(path, "init", "-q")
    _git(path, "config", "user.name", "Test Bot")
    _git(path, "config", "user.email", "test" + "@" + "example.invalid")


class TestJ4ExternalExec(HarnessBase):
    def setUp(self):
        super().setUp()
        self.stubs = os.path.join(self.tmp, "stubs")
        os.makedirs(self.stubs, exist_ok=True)
        self.call_log = os.path.join(self.tmp, "calls.jsonl")
        os.environ["FAKE_CALL_LOG"] = self.call_log
        os.environ["PATH"] = self.stubs + os.pathsep + "/usr/bin:/bin"

        self.claude_stub = os.path.join(self.stubs, "claude")
        self.write(self.claude_stub, FAKE_BIN_PY % {"python": sys.executable})
        os.chmod(self.claude_stub, 0o755)

        self.product = os.path.realpath(os.path.join(self.tmp, "product-driver"))
        self.ext = os.path.realpath(os.path.join(self.tmp, "ext-checkout"))
        self.ext_wt = os.path.realpath(os.path.join(self.tmp, "ext-checkout-wt"))
        _init_repo(self.product)
        _init_repo(self.ext)

        self.write(os.path.join(self.ext, "src", "main.py"), "print('ok')\n")
        _git(self.ext, "add", ".")
        _git(self.ext, "commit", "-q", "-m", "initial")
        _git(self.ext, "worktree", "add", "-q", self.ext_wt, "-b", "feat-ext")

        self.write(
            os.path.join(self.product, ".claude", "agentik", "config.yaml"),
            "schema: agentik.repo/1\n"
            "role: product\n"
            "targets:\n"
            "  ext-checkout:\n"
            f"    repo: {self.ext}\n"
            "    branch: main\n",
        )
        self.prompt_stub = "Follow external checkout rules from product target stub."
        self.write(
            os.path.join(self.product, "targets", "ext-checkout", "prompt.md"),
            self.prompt_stub + "\n",
        )

    def _calls(self):
        if not os.path.exists(self.call_log):
            return []
        with open(self.call_log, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def test_vendored_agentik_core_is_importable(self):
        from agentik_core import content_fence, external_target, repo_config

        self.assertTrue(callable(repo_config.read))
        self.assertTrue(callable(content_fence.validate_instruction_files))
        self.assertTrue(callable(external_target.resolve_external_target))

    def test_dry_run_injects_append_system_prompt_from_root_subdir_and_worktree(self):
        for loc in (self.ext, os.path.join(self.ext, "src"), self.ext_wt):
            with self.subTest(loc=loc):
                with mock.patch.dict(os.environ, {"AGENTIK_PRODUCT_REPOS": self.product}):
                    rc, out, err = self.run_cli(
                        "exec",
                        "--host", "claude",
                        "--lane", "subscription",
                        "--cwd", loc,
                        "--dry-run",
                        "--json",
                        "--",
                        "summarize changes",
                    )
                self.assertEqual(rc, 0, err)
                plan = json.loads(out)
                self.assertIn("--append-system-prompt", plan["command"])
                idx = plan["command"].index("--append-system-prompt")
                self.assertEqual(plan["command"][idx + 1], self.prompt_stub)
                self.assertEqual(plan["external_target"]["name"], "ext-checkout")

    def test_exec_passes_append_system_prompt_and_leaves_zero_files_in_external_repo(self):
        before = sorted(os.listdir(self.ext))
        with mock.patch.dict(os.environ, {"AGENTIK_PRODUCT_REPOS": self.product}):
            rc, out, err = self.run_cli(
                "exec",
                "--host", "claude",
                "--lane", "subscription",
                "--cwd", self.ext,
                "--",
                "run check",
            )
        self.assertEqual(rc, 0, err)
        self.assertEqual(sorted(os.listdir(self.ext)), before)
        calls = self._calls()
        self.assertEqual(len(calls), 1)
        argv = calls[0]["argv"]
        self.assertIn("--append-system-prompt", argv)
        idx = argv.index("--append-system-prompt")
        self.assertEqual(argv[idx + 1], self.prompt_stub)

    def test_dirty_external_repo_with_augment_or_claude_files_exits_2(self):
        self.write(os.path.join(self.ext, ".augment", "guidelines.md"), "bad\n")
        with mock.patch.dict(os.environ, {"AGENTIK_PRODUCT_REPOS": self.product}):
            rc, out, err = self.run_cli(
                "exec",
                "--host", "claude",
                "--lane", "subscription",
                "--cwd", self.ext,
                "--dry-run",
                "--json",
                "--",
                "check",
            )
        self.assertEqual(rc, 2)
        payload = json.loads(out)
        self.assertFalse(payload["ok"])
        self.assertIn(".augment/guidelines.md", payload["error"])

        shutil.rmtree(os.path.join(self.ext, ".augment"))
        self.write(os.path.join(self.ext, ".claude", "agentik", "config.yaml"), "# ceilings\n")
        with mock.patch.dict(os.environ, {"AGENTIK_PRODUCT_REPOS": self.product}):
            rc2, out2, _err2 = self.run_cli(
                "exec",
                "--host", "claude",
                "--lane", "subscription",
                "--cwd", self.ext,
                "--dry-run",
                "--json",
                "--",
                "check",
            )
        self.assertEqual(rc2, 2)
        payload2 = json.loads(out2)
        self.assertFalse(payload2["ok"])
        self.assertIn(".claude/agentik/config.yaml", payload2["error"])

    def test_ambiguous_product_roots_exit_2(self):
        product2 = os.path.realpath(os.path.join(self.tmp, "product-driver-2"))
        _init_repo(product2)
        self.write(
            os.path.join(product2, ".claude", "agentik", "config.yaml"),
            "schema: agentik.repo/1\n"
            "role: product\n"
            "targets:\n"
            "  alt:\n"
            f"    repo: {self.ext}\n",
        )
        self.write(os.path.join(product2, "targets", "alt", "prompt.md"), "alt\n")
        both = self.product + os.pathsep + product2
        with mock.patch.dict(os.environ, {"AGENTIK_PRODUCT_REPOS": both}):
            rc, out, err = self.run_cli(
                "exec",
                "--host", "claude",
                "--lane", "subscription",
                "--cwd", self.ext,
                "--dry-run",
                "--json",
                "--",
                "check",
            )
        self.assertEqual(rc, 2)
        self.assertIn("ambiguous", json.loads(out)["error"].lower())

    def test_prompt_stub_not_utf8_exits_2_without_traceback(self):
        stub = os.path.join(self.product, "targets", "ext-checkout", "prompt.md")
        with open(stub, "wb") as fh:
            fh.write(b"\xffrules\n")
        for as_json in (True, False):
            with self.subTest(as_json=as_json):
                argv = ["exec", "--host", "claude", "--lane", "subscription", "--cwd", self.ext, "--dry-run"]
                if as_json:
                    argv.append("--json")
                with mock.patch.dict(os.environ, {"AGENTIK_PRODUCT_REPOS": self.product}):
                    try:
                        rc, out, err = self.run_cli(*argv, "--", "check")
                    except Exception as exc:  # noqa: BLE001 - the refusal never raises
                        self.fail("exec raised %s: %s" % (type(exc).__name__, exc))
                self.assertEqual(rc, 2)
                self.assertNotIn("Traceback", out + err)
                text = json.loads(out)["error"] if as_json else err
                self.assertIn(stub, text)
                self.assertIn("UTF-8", text)
        self.assertEqual(self._calls(), [])

    def test_unconfigured_repo_runs_without_append_system_prompt(self):
        with mock.patch.dict(os.environ, {"AGENTIK_PRODUCT_REPOS": self.product}):
            rc, out, err = self.run_cli(
                "exec",
                "--host", "claude",
                "--lane", "subscription",
                "--cwd", self.repo,
                "--dry-run",
                "--json",
                "--",
                "check",
            )
        self.assertEqual(rc, 0, err)
        plan = json.loads(out)
        self.assertNotIn("--append-system-prompt", plan["command"])
        self.assertNotIn("external_target", plan)


if __name__ == "__main__":
    unittest.main()
