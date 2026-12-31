"""Tests of the root's own files that tools read at the git top: the session config and the two
workflows. No test runs a workflow."""

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


def block(text, key):
    """The lines of the top-level mapping `key:`, up to the next top-level line."""
    lines, inside = [], False
    for line in text.splitlines():
        if re.match(r"^\S", line):
            inside = line.split("#", 1)[0].strip() in (key + ":", '"%s":' % key)
            continue
        if inside and line.strip() and not line.strip().startswith("#"):
            lines.append(line)
    return lines


def keys(lines):
    """The keys of a block's first level (two spaces in)."""
    return [m.group(1) for m in (re.match(r"^  ([A-Za-z_][\w-]*):", line) for line in lines)
            if m]


class WorkflowTest(unittest.TestCase):
    def test_pages_is_started_by_hand_alone(self):
        text = (WORKFLOWS / "pages.yml").read_text()
        self.assertNotIn("push", text.split("permissions:")[0])
        self.assertEqual(keys(block(text, "on")), ["workflow_dispatch"])

    def test_pages_builds_the_site_folder(self):
        text = (WORKFLOWS / "pages.yml").read_text()
        self.assertIn("working-directory: docs", text)
        self.assertIn("path: docs/site", text)

    def test_site_check_runs_on_a_pull_request(self):
        text = (WORKFLOWS / "site-check.yml").read_text()
        self.assertEqual(keys(block(text, "on")), ["pull_request", "workflow_dispatch"])
        self.assertIn("working-directory: docs", text)

    def test_the_old_files_stay(self):
        for name in ("check.yml", "pages.yml"):
            self.assertTrue((ROOT / "docs" / ".github" / "workflows" / name).is_file(), name)


class ConfigTest(unittest.TestCase):
    def test_verify_seconds_allows_the_largest_component_check(self):
        """The root's verify wall is at least each component's own (the session's 3,520 s)."""
        root = (ROOT / ".claude" / "agentik" / "config.yaml").read_text()
        wall = re.compile(r"^  verify_seconds:\s*(\d+)", re.M)
        found = wall.search(root)
        self.assertIsNotNone(found)
        owns = [*ROOT.glob("*/.claude/agentik/config.yaml"),
                *ROOT.glob("*/*/.claude/agentik/config.yaml")]
        self.assertTrue(owns)
        for own in owns:
            theirs = wall.search(own.read_text())
            if theirs:
                self.assertGreaterEqual(int(found.group(1)), int(theirs.group(1)), own)


class MakefileTest(unittest.TestCase):
    def recipe(self, target):
        lines, inside = [], False
        for line in (ROOT / "Makefile").read_text().splitlines():
            if re.match(r"^[\w.%-]+:", line):
                inside = line.startswith(target + ":")
            elif inside and line.startswith("\t"):
                lines.append(line.strip())
        return lines

    def test_check_runs_root_lints_after_the_root_tests(self):
        check = self.recipe("check")
        tests = check.index("$(PY) scripts/root-tests")
        self.assertEqual(check[tests + 1], "$(MAKE) --no-print-directory root-lints")

    def test_test_runs_the_root_tests_as_check_does(self):
        self.assertEqual(self.recipe("test"), ["$(PY) scripts/root-tests"])

    def test_root_lints_holds_the_gate_list_then_the_scan(self):
        self.assertEqual(self.recipe("root-lints"),
                         ["$(PY) scripts/root-gates --check",
                          "$(PY) scripts/build-plugins --check",
                          "$(MAKE) --no-print-directory sync-check",
                          "$(MAKE) --no-print-directory copy-check",
                          "$(MAKE) --no-print-directory hygiene"])

    def test_copy_check_detects_each_drift(self):
        paths = ("plugins/session/plugin/lib/claude_session/guardproc.py",
                 "plugins/harness/plugin/lib/agentik_harness/guardproc.py",
                 "packages/commons/scripts/recordlint",
                 "plugins/harness/plugin/lib/scaffold/hq/scripts/recordlint")
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp)
            shutil.copy(ROOT / "Makefile", top)
            (top / "components.tsv").touch()
            for path in paths:
                (top / path).parent.mkdir(parents=True, exist_ok=True)
                (top / path).write_bytes(b"same")

            def check():
                return subprocess.run(["make", "-s", "copy-check"], cwd=tmp,
                                      capture_output=True, text=True)

            self.assertEqual(check().returncode, 0)
            for path in paths[1::2]:
                with self.subTest(path=path):
                    (top / path).write_bytes(b"drift")
                    self.assertNotEqual(check().returncode, 0)
                    (top / path).write_bytes(b"same")

    def test_sync_check_runs_commons_sync_check_on_every_component_with_a_pin_list(self):
        recipe = " ".join(self.recipe("sync-check"))
        self.assertIn("packages/commons/scripts/sync --check", recipe)
        self.assertIn("exit 1", recipe)
        self.assertNotIn("vendor --check", recipe)


    def test_sync_check_is_red_where_no_component_holds_a_pin_list(self):
        # hq ADR 140: a check of zero components is no pass (review 1's N2). The root's Makefile in
        # a scratch tree with a stand-in for commons' sync that passes every component.
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp)
            shutil.copy(ROOT / "Makefile", top / "Makefile")
            sync = top / "packages" / "commons" / "scripts" / "sync"
            sync.parent.mkdir(parents=True)
            sync.write_text("exit 0\n")
            env = {k: v for k, v in os.environ.items() if not k.startswith("MAKE")}

            def run():
                return subprocess.run(["make", "-s", "sync-check"], cwd=tmp, env=env,
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            r = run()
            self.assertNotEqual(r.returncode, 0, r.stdout)
            pins = top / "plugins" / "x" / "scripts" / "vendored.sha256"
            pins.parent.mkdir(parents=True)
            pins.write_text("")
            r = run()
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn("sync-check: 1 components", r.stdout)


class PinListTest(unittest.TestCase):
    """The components that hold commons' copies, each with its pin list, scripts/vendored.sha256,
    the list sync-check takes: a removed list is a red test, never a component the check skips."""

    HOLDERS = ("packages/agentik_runner", "plugins/agents", "plugins/consult", "plugins/decisions",
               "plugins/harness", "plugins/observer", "plugins/relay", "plugins/respeak",
               "plugins/session", "plugins/spec")

    def test_each_holder_has_its_pin_list_and_no_other_component_has_one(self):
        found = sorted(str(p.parent.parent.relative_to(ROOT))
                       for pattern in ("packages/*/scripts/vendored.sha256",
                                       "plugins/*/scripts/vendored.sha256")
                       for p in ROOT.glob(pattern))
        self.assertEqual(found, sorted(self.HOLDERS))


if __name__ == "__main__":
    unittest.main()
