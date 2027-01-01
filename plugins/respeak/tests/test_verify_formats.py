"""The gate and the standalone verifier must agree about the same edits."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from _timing import scaled

SCRIPTS = Path(__file__).resolve().parents[1] / "plugin/scripts"
PAGE = """# Guide

Read the [file](guide.md) in 3 steps. Use ``a ` b``.

  ````text
```
~~~
protected
  ````
"""
SOURCE = r'''s = """prefix \""" # inside"""
t = r"\"# raw"  # outside
'''


class VerifyFormats(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(HOME=scratch.name, GIT_CONFIG_NOSYSTEM="1",
                        RESPEAK_PYTHON=sys.executable, RESPEAK_CACHE_DIR=scratch.name,
                        CLAUDE_CONFIG_DIR=scratch.name, CLAUDE_PLUGIN_ROOT=str(SCRIPTS.parent))
        config = self.root / ".claude/respeak/config.yaml"
        config.parent.mkdir(parents=True)
        config.write_text('version: 3\ngate: {enabled: true, include: ["**/*.mdx"]}\n')
        (self.root / "page.mdx").write_text(PAGE)
        (self.root / "code.py").write_text(SOURCE)
        for args in (["init", "-q"], ["add", "."],
                     ["-c", "user.name=test", "-c", "user.email=test", "commit", "-qm", "base"]):
            subprocess.run(["git", *args], cwd=self.root, env=self.env, check=True)

    def compare(self, path, data, status, message):
        target = self.root / path
        before = self.root / "before"
        before.write_bytes(target.read_bytes())
        target.write_bytes(data)
        for command in ([sys.executable, SCRIPTS / "respeak-verify-edit.py", before, path],
                        ["bash", SCRIPTS / "respeak-check.sh", "--verify", "HEAD", path]):
            with self.subTest(tool=command[1]):
                result = subprocess.run(command, cwd=self.root, env=self.env, capture_output=True,
                                        text=True, timeout=scaled(45))
                report = result.stdout + result.stderr
                self.assertEqual(result.returncode, status, report)
                if status:
                    self.assertIn(message, report)
                else:
                    self.assertIn("verified " if command[0] == "bash" else "PASS (", report)
                if status == 2:
                    self.assertNotIn("CHANGED ", report)
                    self.assertNotIn("Traceback", report)

    def test_mdx_prose(self):
        self.compare("page.mdx", PAGE.replace("Read", "Open").encode(), 0, "")

    def test_protected_markdown(self):
        for old, new, category in [
                ("Guide", "Title", "headings changed"),
                ("guide.md", "other.md", "link targets:"),
                ("3", "4", "numeric tokens:"),
                ("a ` b", "c ` b", "inline code spans:"),
                ("protected", "changed", "fenced code blocks changed")]:
            with self.subTest(category=category):
                (self.root / "page.mdx").write_text(PAGE)
                self.compare("page.mdx", PAGE.replace(old, new).encode(), 1, category)

    def test_comment(self):
        self.compare("code.py", SOURCE.replace("outside", "comment").encode(), 0, "")

    def test_escaped_quotes(self):
        for text in ("inside", "raw"):
            with self.subTest(text=text):
                (self.root / "code.py").write_text(SOURCE)
                self.compare("code.py", SOURCE.replace(text, "changed").encode(), 1,
                             "non-comment python changed")

    def test_bad_syntax(self):
        self.compare("code.py", b'x = r"\\"\n', 2, "python parse error")

    def test_invalid_encoding(self):
        self.compare("code.py", b"\xff", 2, "cannot read UTF-8 input")

    def test_missing_source(self):
        result = subprocess.run([sys.executable, SCRIPTS / "respeak-verify-edit.py",
                                 "missing", "page.mdx"], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("cannot read UTF-8 input", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_fenced_line_endings_are_protected(self):
        self.compare("page.mdx", PAGE.replace("protected\n", "protected\r\n").encode(),
                     1, "fenced code blocks changed")

    def test_unreadable_tree_entry_is_a_setup_error(self):
        before = self.root / "tree-before"
        after = self.root / "tree-after"
        before.mkdir()
        after.mkdir()
        (before / "notes.md").write_text("Original")
        (after / "notes.md").symlink_to("missing")
        result = subprocess.run([sys.executable, SCRIPTS / "respeak-verify-edit.py",
                                 "--dirs", before, after], capture_output=True, text=True, timeout=scaled(10))
        self.assertEqual(result.returncode, 2)
        self.assertIn("notes.md", result.stderr)
        self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
