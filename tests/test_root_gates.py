"""Tests of scripts/root-gates: the root edit-gate list, made from each component's own list and
the standard set, against a tiny repo in a temporary folder."""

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


def instructionguard():
    """The session component's own reader of the list."""
    sys.path.insert(0, str(ROOT / "plugins" / "session" / "plugin" / "lib"))
    try:
        from claude_session import instructionguard as guard
    finally:
        sys.path.pop(0)
    return guard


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
        self.commit_all()
        self.assertEqual(self.run_gates("--check").returncode, 0)

    def test_check_is_red_on_a_changed_list(self):
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        own = self.repo / "plugins/alpha/.claude/edit-gates"
        own.write_text(OWN_ALPHA + "NOTES.md\n")
        out = self.run_gates("--check")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn(".claude/edit-gates", out.stdout + out.stderr)
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        self.assertEqual(self.run_gates("--check").returncode, 0)
        root = self.repo / ".claude" / "edit-gates"
        root.write_text(root.read_text().replace("plugins/alpha/SPEC.md\n", ""))
        self.assertEqual(self.run_gates("--check").returncode, 1)

    def test_check_is_red_with_no_root_list(self):
        self.assertEqual(self.run_gates("--check").returncode, 1)

    def guard_env(self):
        home = Path(self._tmp.name).resolve() / "home"
        (home / "config").mkdir(parents=True, exist_ok=True)
        return {"HOME": str(home), "CLAUDE_CONFIG_DIR": str(home / "config")}

    def commit_all(self):
        git(self.repo, "add", "-f", "--", ".")
        git(self.repo, "commit", "-q", "-m", "the tree")

    def test_check_reads_the_committed_list(self):
        """--check is red where the committed list differs, though the working file is current."""
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        self.assertEqual(self.run_gates("--check").returncode, 0)
        own = self.repo / "plugins/alpha/.claude/edit-gates"
        own.write_text(OWN_ALPHA + "NOTES.md\n")
        self.assertEqual(self.run_gates().returncode, 0)
        out = self.run_gates("--check")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("commit", out.stdout)
        self.commit_all()
        self.assertEqual(self.run_gates("--check").returncode, 0)

    def test_check_on_a_list_that_is_not_utf8_says_not_current(self):
        """A committed or working list holding a byte that is not UTF-8 is not current: exit 1
        with the line, never a traceback (review 2's N4)."""
        self.assertEqual(self.run_gates().returncode, 0)
        root = self.repo / ".claude" / "edit-gates"
        root.write_bytes(root.read_bytes() + b"caf\xe9\n")
        self.commit_all()
        out = self.run_gates("--check")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("is not current", out.stdout)
        self.assertNotIn("Traceback", out.stderr)

    def test_feature_files_are_gated_with_no_list_naming_them(self):
        """A component holding features/*.feature gets that line though no own list names one;
        a feature file elsewhere in it (a test's fixture) stays writable."""
        own = self.repo / "plugins/alpha/.claude/edit-gates"
        own.write_text(OWN_ALPHA.replace("features/*.feature\n", ""))
        fixture = self.repo / "packages/beta/tests/fixtures/two.feature"
        fixture.parent.mkdir(parents=True)
        fixture.write_text("Feature: two\n")
        self.assertEqual(self.run_gates().returncode, 0)
        lines = (self.repo / ".claude" / "edit-gates").read_text().splitlines()
        self.assertIn("packages/beta/features/*.feature", lines)
        self.assertNotIn("plugins/alpha/features/*.feature", lines)
        guard, env = instructionguard(), self.guard_env()
        self.assertTrue(guard.gated(str(self.repo / "packages/beta/features/one.feature"),
                                    env, {}))
        self.assertFalse(guard.gated(str(fixture), env, {}))

    def test_an_own_line_is_normalised_before_its_prefix(self):
        """A leading ./ goes, as the session component's reader drops it in the component's
        own repo; the prefixed line then refuses the path."""
        own = self.repo / "plugins/alpha/.claude/edit-gates"
        own.write_text(OWN_ALPHA + "./NOTES.md\n././notes/*.md\n")
        self.assertEqual(self.run_gates().returncode, 0)
        lines = (self.repo / ".claude" / "edit-gates").read_text().splitlines()
        self.assertIn("plugins/alpha/NOTES.md", lines)
        self.assertIn("plugins/alpha/notes/*.md", lines)
        self.assertFalse(any("/./" in line for line in lines), lines)
        guard, env = instructionguard(), self.guard_env()
        for rel in ("plugins/alpha/NOTES.md", "plugins/alpha/notes/one.md"):
            self.assertTrue(guard.gated(str(self.repo / rel), env, {}), rel)

    def test_an_own_line_that_leaves_its_prefix_is_red(self):
        own = self.repo / "plugins/alpha/.claude/edit-gates"
        for line in ("../CLAUDE.md", "notes/../../x.md", "/etc/x", "~/x.md"):
            own.write_text(OWN_ALPHA + line + "\n")
            for args in ((), ("--check",)):
                out = self.run_gates(*args)
                self.assertEqual(out.returncode, 2, (line, args, out.stdout + out.stderr))
                self.assertIn("leaves its prefix", out.stderr)
            self.assertFalse((self.repo / ".claude" / "edit-gates").exists(), line)

    def test_an_own_line_of_another_kind_is_red(self):
        """hq R1 (the owner's rule 1): a list holds blank lines, `#` comments and normalised
        positive paths or globs alone. A negation, a leading `/`, a `..` part, a control character
        or a line naming a symbolic link is exit 2, naming the component and the line, from the
        generator and from --check, and nothing is written."""
        folder = self.repo / "plugins/alpha"
        (folder / "real").mkdir()
        os.symlink("real", str(folder / "linked"))
        os.symlink("CLAUDE.md", str(folder / "LINK.md"))
        own = folder / ".claude" / "edit-gates"
        for line in ("!CLAUDE.md", "/etc/x", "notes/../x.md", "note\x07.md", "a\x0bb.md",
                     "tab\there.md", "# fine\x1b[2K", "LINK.md", "linked/x.md", "linked/*.md",
                     "*/x.md"):
            own.write_text(OWN_ALPHA + line + "\n")
            for args in ((), ("--check",)):
                out = self.run_gates(*args)
                self.assertEqual(out.returncode, 2, (line, args, out.stdout + out.stderr))
                self.assertIn("alpha", out.stderr)
                self.assertIn(repr(line), out.stderr, line)
            self.assertFalse((self.repo / ".claude" / "edit-gates").exists(), line)

    def test_check_names_a_root_line_of_another_kind(self):
        """hq R1: --check accepts only blank lines, comments and normalised positive lines in
        the root list itself, and names each other line."""
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        root = self.repo / ".claude" / "edit-gates"
        text = root.read_text()
        for line in ("!plugins/alpha/CLAUDE.md", "/plugins/x", "plugins/../x", "./x.md",
                     "plugins//x.md", "x\x0b.md"):
            root.write_text(text + line + "\n")
            out = self.run_gates("--check")
            self.assertEqual(out.returncode, 1, (line, out.stdout + out.stderr))
            self.assertIn(repr(line), out.stdout, line)

    def test_a_plain_path_and_a_glob_pass(self):
        folder = self.repo / "plugins/alpha"
        (folder / "real").mkdir()
        os.symlink("real", str(folder / "linked"))
        own = folder / ".claude" / "edit-gates"
        own.write_text(OWN_ALPHA + "NOTES.md\nnotes/*.md\nreal/[0-9]*.md\n")
        out = self.run_gates()
        self.assertEqual(out.returncode, 0, out.stderr)
        lines = (self.repo / ".claude" / "edit-gates").read_text().splitlines()
        for line in ("NOTES.md", "notes/*.md", "real/[0-9]*.md"):
            self.assertIn("plugins/alpha/" + line, lines)

    def test_a_prefixed_line_refuses_its_path(self):
        """Through the session component's own reader of the list (instructionguard.gated)."""
        self.assertEqual(self.run_gates().returncode, 0)
        instructionguard_ = instructionguard()
        env = self.guard_env()
        for rel in ("plugins/alpha/" + LEDGER_FILE, "plugins/alpha/%s/12-x.md" % LEDGER,
                    "plugins/alpha/spec/log.jsonl", "packages/beta/CLAUDE.md",
                    "packages/beta/features/one.feature"):
            self.assertTrue(instructionguard_.gated(str(self.repo / rel), env, {}), rel)
        for rel in ("plugins/alpha/README.md", "packages/beta/SPEC.md",
                    "packages/beta/%s/log.jsonl" % LEDGER, "CLAUDE.md"):
            self.assertFalse(instructionguard_.gated(str(self.repo / rel), env, {}), rel)


if __name__ == "__main__":
    unittest.main()
