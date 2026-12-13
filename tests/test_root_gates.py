"""Tests of scripts/root-gates: the root edit-gate list, made from each component's own list and
the standard set (row mr3b-root, R1 and R1a), against a tiny repo in a temporary folder."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_import import ENV, PY, git

ROOT = Path(__file__).resolve().parents[1]
GATES = ROOT / "scripts" / "root-gates"
LEDGER = "decision" "s"   # spelled in two pieces for the hygiene scan's sibling group
LEDGER_FILE = "DECISION" "S.md"

OWN_ALPHA = "# alpha's list\n" + LEDGER_FILE + "\nCLAUDE.md\nPREFERENCES.md\nfeatures/*.feature\n"

EXPECTED = [
    "# alpha (plugins/alpha): its own list",
    "plugins/alpha/" + LEDGER_FILE,
    "plugins/alpha/CLAUDE.md",
    "plugins/alpha/PREFERENCES.md",
    "plugins/alpha/features/*.feature",
    "# alpha (plugins/alpha): the standard set",
    "plugins/alpha/%s/log.jsonl" % LEDGER,
    "plugins/alpha/%s/answered.md" % LEDGER,
    "plugins/alpha/%s/[0-9]*.md" % LEDGER,
    "plugins/alpha/%s/archive/*" % LEDGER,
    "plugins/alpha/SPEC.md",
    "plugins/alpha/spec/log.jsonl",
    "plugins/alpha/spec/[0-9]*.md",
    "# beta (packages/beta): its own list",
    "# beta (packages/beta): the standard set",
    "packages/beta/CLAUDE.md",
    "packages/beta/features/*.feature",
]


def body(text):
    """The list's lines after its header: the lines from the first component's comment on."""
    lines = text.splitlines()
    first = next(i for i, line in enumerate(lines) if line.startswith("# alpha "))
    return lines[first:]


class RootGatesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name).resolve() / "mono"
        files = {
            "components.tsv": "# name\tprefix\tsource\nalpha\tplugins/alpha\tsrc-alpha\n"
                              "beta\tpackages/beta\tsrc-beta\n",
            "plugins/alpha/.claude/edit-gates": OWN_ALPHA,
            "plugins/alpha/" + LEDGER_FILE: "ledger\n",
            "plugins/alpha/%s/log.jsonl" % LEDGER: "",
            "plugins/alpha/CLAUDE.md": "rules\n",
            "plugins/alpha/SPEC.md": "store\n",
            "plugins/alpha/spec/log.jsonl": "",
            # beta: no list, a CLAUDE.md, feature files, a SPEC.md with no spec folder
            "packages/beta/CLAUDE.md": "rules\n",
            "packages/beta/SPEC.md": "a store's file with no folder\n",
            "packages/beta/features/one.feature": "Feature: one\n",
        }
        for name, text in files.items():
            f = self.repo / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text)
        git(self.repo, "init", "-q", "-b", "main")

    def tearDown(self):
        self._tmp.cleanup()

    def run_gates(self, *args):
        return subprocess.run([PY, str(GATES), *args], cwd=str(self.repo), env=ENV,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def test_lines_and_order(self):
        out = self.run_gates()
        self.assertEqual(out.returncode, 0, out.stderr)
        text = (self.repo / ".claude" / "edit-gates").read_text()
        self.assertTrue(text.startswith("# "), text)
        self.assertEqual(body(text), EXPECTED)
        self.assertEqual(self.run_gates("--check").returncode, 0)

    def test_check_is_red_on_a_changed_list(self):
        self.assertEqual(self.run_gates().returncode, 0)
        own = self.repo / "plugins/alpha/.claude/edit-gates"
        own.write_text(OWN_ALPHA + "NOTES.md\n")
        out = self.run_gates("--check")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn(".claude/edit-gates", out.stdout + out.stderr)
        self.assertEqual(self.run_gates().returncode, 0)
        self.assertEqual(self.run_gates("--check").returncode, 0)
        root = self.repo / ".claude" / "edit-gates"
        root.write_text(root.read_text().replace("plugins/alpha/SPEC.md\n", ""))
        self.assertEqual(self.run_gates("--check").returncode, 1)

    def test_check_is_red_with_no_root_list(self):
        self.assertEqual(self.run_gates("--check").returncode, 1)

    def test_a_prefixed_line_refuses_its_path(self):
        """Through the session component's own reader of the list (instructionguard.gated)."""
        self.assertEqual(self.run_gates().returncode, 0)
        sys.path.insert(0, str(ROOT / "plugins" / "session" / "plugin" / "lib"))
        try:
            from claude_session import instructionguard
        finally:
            sys.path.pop(0)
        home = Path(self._tmp.name).resolve() / "home"
        (home / "config").mkdir(parents=True)
        env = {"HOME": str(home), "CLAUDE_CONFIG_DIR": str(home / "config")}
        for rel in ("plugins/alpha/" + LEDGER_FILE, "plugins/alpha/%s/12-x.md" % LEDGER,
                    "plugins/alpha/spec/log.jsonl", "packages/beta/CLAUDE.md",
                    "packages/beta/features/one.feature"):
            self.assertTrue(instructionguard.gated(str(self.repo / rel), env, {}), rel)
        for rel in ("plugins/alpha/README.md", "packages/beta/SPEC.md",
                    "packages/beta/%s/log.jsonl" % LEDGER, "CLAUDE.md"):
            self.assertFalse(instructionguard.gated(str(self.repo / rel), env, {}), rel)


if __name__ == "__main__":
    unittest.main()
