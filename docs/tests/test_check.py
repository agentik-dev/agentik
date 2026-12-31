"""Run each structural rule against a small site built in a private directory."""
import contextlib
import io
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
with patch.object(sys, "path", [str(SCRIPTS), *sys.path]):
    CHECK = runpy.run_path(str(SCRIPTS / "check"))["check"]
PAGE = "# Page\n\nText.[^a]\n\n## Sources\n\n[^a]: Reference\n    <https://example.org/>\n"


class Structure(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.write("README.md", "Guide")
        self.write("docs/index.md", PAGE)
        self.config("[Open]")

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def config(self, allowed):
        self.write("mkdocs.yml", "nav:\n  - Guide:\n      - index.md\nplugins:\n  - blog:\n"
                   f"      categories_allowed: {allowed}\n")

    def verdict(self, expected=None):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            status = CHECK(self.root)
        self.assertEqual(status, int(expected is not None), output.getvalue())
        if expected:
            self.assertIn(expected, output.getvalue())

    def test_invalid_config_shape(self):
        for config in ("", "- item", "plugins: null"):
            with self.subTest(config=config):
                self.write("mkdocs.yml", config)
                self.verdict("mkdocs.yml")

    def test_missing_nav_entry(self):
        self.write("docs/extra.md", PAGE)
        self.verdict("page is not in mkdocs.yml nav")

    def test_mixed_category_forms(self):
        for allowed, categories in [("[Open]", "\n  - Open"), ("\n        - Open", "[Open]")]:
            with self.subTest(allowed=allowed):
                self.config(allowed)
                self.write("docs/journal/posts/post.md",
                           f"---\ndate: 2025-01-01\ncategories: {categories}\n---\n" + PAGE)
                self.verdict()

    def test_block_list_rejects_unknown_category(self):
        self.config("\n        - Open")
        self.write("docs/journal/posts/post.md", "---\ndate: 2025-01-01\ncategories: [Closed]\n---\n" + PAGE)
        self.verdict("is not in categories_allowed")

    def test_duplicate_definition(self):
        self.write("docs/index.md", PAGE + "[^a]: <https://example.org/>\n")
        self.verdict("duplicate definition")

    def test_missing_url(self):
        self.write("docs/index.md", PAGE.split("    <")[0])
        self.verdict("carries no URL")

    def test_fenced_draft_is_literal(self):
        self.write("docs/index.md", "````\n```\nTODO\n````\n" + PAGE)
        self.verdict()

    def test_fence_with_info_does_not_close_a_literal(self):
        self.write("docs/index.md", "```text\n```python\nTODO\n```\n" + PAGE)
        self.verdict()

    def test_invalid_date_is_reported(self):
        self.write("docs/journal/posts/post.md",
                   "---\ndate: 2025-02-29\ncategories: [Open]\n---\n" + PAGE)
        self.verdict("front matter")

    def test_draft(self):
        self.write("docs/index.md", PAGE + "TODO\n")
        self.verdict("draft marker")

    def test_note_needs_origin(self):
        self.write("research/sources/entry.md", "---\nkind: reported\naccessed: 2025-01-01\n---\n")
        self.verdict("neither url nor repo")

    def test_live_charter_limit(self):
        self.write(".hygiene-live", "notes # active\n")
        self.write("history/sittings/2025-01-01-9-notes.md", "small")
        self.write("history/sittings/2025-01-01-10-notes.md", "x" * 4096)
        self.verdict("4096 bytes")

    def test_older_charter_does_not_count(self):
        self.write(".hygiene-live", "-\n")
        self.write("history/sittings/2025-01-01-9.md", "x" * 4096)
        self.write("history/sittings/2025-01-01-10.md", "x" * 4095)
        self.verdict()
