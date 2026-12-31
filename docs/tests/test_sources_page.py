"""Index behavior with one note. No external sources are consulted."""
import contextlib
import io
import json
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
with patch.object(sys, "path", [str(SCRIPTS), *sys.path]):
    SOURCE = runpy.run_path(str(SCRIPTS / "sources-page"))


class Notes(unittest.TestCase):
    def test_header_and_body(self):
        data, body = SOURCE["fm"]('---\ntitle: "Notes #2"\nkind: reported # scope\n---\nText')
        self.assertEqual((data, body), ({"title": "Notes #2", "kind": "reported"}, "Text"))

    def test_shortening_keeps_parentheses_balanced(self):
        text = "The description of the experiment (two trials with samples) continues."
        self.assertEqual(SOURCE["shorten"](text, 46), "The description of the experiment …")

    def test_shortening_preserves_units(self):
        self.assertEqual(SOURCE["shorten"]("Time was 120 seconds in each trial", 15), "Time was …")

    def test_access_year_is_not_publication(self):
        self.assertEqual(SOURCE["year_of"]("read March 2025"), "undated")

    def test_unsigned(self):
        self.assertEqual(SOURCE["display_author"]({}, "entry"), "Unsigned")

    def test_kind(self):
        self.assertEqual(SOURCE["source_kind"]({"repo": "org/project"}, "our-use"), "Repository")

    def test_coverage_requires_path_and_commit(self):
        note = {"d": {"repo": "org/project"}, "read": [("src/", ["ab12345"])]}
        for sha, path, ok in [("ab123456", "src/code", True), ("cd123456", "src/code", False),
                              ("ab123456", "src2/code", False)]:
            with self.subTest(sha=sha, path=path):
                self.assertEqual(SOURCE["covers"](note, ("path", "org/project", sha, path)), ok)


class Freshness(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "docs").mkdir()
        notes = self.root / "research/sources"
        notes.mkdir(parents=True)
        (notes / "entry.md").write_text(
            "---\nrepo: org/project\nkind: our-use\naccessed: 2001-02-03\ntitle: Guide\n---\n")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(SOURCE["main"]([tmp.name, "2001-02-03"]), 0)

    def test_continuation_cites_the_page_and_literal_definition_does_not(self):
        (self.root / "docs/guide.md").write_text(
            "# Guide\n\nText.[^a]\n\n```md\n[^literal]: <https://example.org/sample>\n```\n"
            "## Sources\n\n[^a]: Reference\n    <https://example.org/real>\n")
        pages = SOURCE["read_pages"](self.root)
        for suffix, expected in (("real", ["Guide"]), ("sample", ["Research notes only"])):
            entry = {"d": {"url": "https://example.org/" + suffix}}
            with self.subTest(suffix=suffix):
                self.assertEqual(SOURCE["cited_on"](entry, pages), expected)

    def snapshot(self):
        return {p: (p.stat().st_mtime_ns, p.read_bytes())
                for p in self.root.rglob("*") if p.is_file()}

    def test_no_write_for_current_files(self):
        before = self.snapshot()
        rows = json.loads((self.root / "docs/assets/data/sources.json").read_bytes())
        self.assertEqual([row["t"] for row in rows], ["Guide"])
        self.assertEqual(SOURCE["main"]([str(self.root), "--check"]), 0)
        self.assertEqual(self.snapshot(), before)

    def test_stale_page_left_untouched(self):
        page = self.root / "docs/sources.md"
        page.write_text("stale")
        before = self.snapshot()
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(SOURCE["main"]([str(self.root), "--check"]), 1)
        self.assertIn("stale docs/sources.md", err.getvalue())
        self.assertEqual(self.snapshot(), before)

    def test_missing_data_not_recreated(self):
        data = self.root / "docs/assets/data/sources.json"
        data.unlink()
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(SOURCE["main"]([str(self.root), "--check"]), 1)
        self.assertFalse(data.exists())
