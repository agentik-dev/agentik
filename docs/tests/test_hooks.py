"""Rendered page fragments exercise both MkDocs stages without a site build."""
from pathlib import Path
import runpy
from types import SimpleNamespace
import unittest

HOOKS = Path(__file__).resolve().parents[1] / "overrides/hooks"
NOTES = runpy.run_path(str(HOOKS / "footnote_order.py"))
TERMS = runpy.run_path(str(HOOKS / "term_links.py"))
TERM = '<p class="term" id="scope"><strong>Scope</strong>. A boundary.</p>'
EXAMPLE = f'<pre><code><div class="footnote">{TERM}</div></code></pre>'
HEADINGS = '<h2 id="guide">Guide</h2>\n<h3 id="terms">Terms</h3>'


def glossary(html, name="glossary.md"):
    page = SimpleNamespace(file=SimpleNamespace(src_uri=name))
    return TERMS["on_page_content"](html, page, None, None)


def ref(key, number, prefix="", repeat=""):
    return (f'<sup class="note" id="fnref{repeat}:{key}">'
            f'<a href="{prefix}#fn:{key}" class="footnote-ref">{number}</a></sup>')


def item(key, number):
    return (f'<li id="fn:{key}"><ol><li>Nested</li></ol>'
            f'<a class="footnote-backref" title="Jump back to footnote {number} in the text">'
            'Back</a></li>')


def page(html):
    return NOTES["on_page_content"](html, None, None, None)


def post(html):
    return NOTES["on_post_page"](html, None, None)


class Hooks(unittest.TestCase):
    def test_nested_page(self):
        def fixture(first, second, items):
            return (f'{HEADINGS}{EXAMPLE}{TERM}<div>{ref("b", first)}</div>'
                    f'{ref("a", second)} text {ref("b", first, repeat="2")}'
                    f'<div class="footnote"><hr><ol>{items}</ol></div><ol><li>Later</li></ol>')

        original = fixture(2, 1, item("a", 1) + item("b", 2))
        expected = fixture(1, 2, item("b", 1) + item("a", 2))
        self.assertEqual(page(original), expected)
        self.assertEqual(glossary(page(original)), expected.replace(TERM, glossary(TERM), 2)
                         .replace(glossary(TERM), TERM, 1))

    def test_permalink_after_first_bold_term_only(self):
        linked = glossary(TERM)
        self.assertIn('</strong><a class="headerlink ak-termlink" href="#scope"', linked)
        self.assertEqual(glossary(linked), linked)

    def test_other_page_unchanged(self):
        self.assertEqual(glossary(TERM, "index.md"), TERM)

    def test_missing_list_keeps_number(self):
        html = ref("a", 3) + '<div class="footnote"></div>'
        self.assertEqual(page(html), html)

    def test_missing_definition_keeps_number(self):
        html = ref("a", 3) + '<div class="footnote"><ol>' + item("b", 1) + '</ol></div>'
        self.assertEqual(page(html), html)

    def test_adjacent_excerpt_marks(self):
        high, low = ref("a", 11, "post/"), ref("b", 2, "post/")
        expected = low + '<span class="ak-fn-sep">,</span>' + high
        self.assertEqual(post(high + " \n" + low), expected)
        self.assertEqual(post(expected), expected)

    def test_literal_regions(self):
        for tag in ("pre", "code", "script", "style", "textarea"):
            with self.subTest(tag=tag):
                text = f'<{tag}>{TERM}{ref("a", 4)}{ref("b", 2)}</{tag}>'
                self.assertEqual(post(glossary(text)), text)
