"""term_links.py: an MkDocs hook that gives each defined term a permalink.

The glossary defines each term in a paragraph that opens with the term in
bold and carries an id from attr_list (`{ #context-window }`), so a page can
link to one term. Headings get Material's permalink from the toc extension;
these paragraphs get the same `<a class="headerlink">` after the bold term,
so a reader can find and copy the anchor. Material shows it on hover, on
focus and when the term is the link target; agentik-site.css sets it in the
margin to the left of the term, where it takes no room in the line.
"""
import re
from html import escape
from html.parser import HTMLParser


class Terms(HTMLParser):
    def __init__(self, html: str):
        super().__init__()
        self.html = html
        self.lines = [0] + [m.end() for m in re.finditer("\n", html)]
        self.literal: list[str] = []
        self.term = ""
        self.start = 0
        self.bold = False
        self.links: list[tuple[int, str]] = []
        self.feed(html)
        self.close()

    def absolute_offset(self) -> int:
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("code", "pre", "script", "style", "textarea"):
            self.literal.append(tag)
        elif not self.literal:
            if tag == "p":
                self.term = dict(attrs).get("id") or ""
                self.start = self.absolute_offset() + len(self.get_starttag_text() or "")
                self.bold = False
            elif tag == "strong" and self.term:
                self.bold = not self.html[self.start:self.absolute_offset()].strip()

    def handle_endtag(self, tag: str) -> None:
        if self.literal:
            if self.literal[-1] == tag:
                self.literal.pop()
        elif tag == "strong" and self.bold:
            end = self.html.index(">", self.absolute_offset()) + 1
            if not self.html.startswith('<a class="headerlink ak-termlink"', end):
                self.links.append((end, escape(self.term)))
            self.term = ""
            self.bold = False
        elif tag == "p":
            self.term = ""
            self.bold = False


def on_page_content(html: str, page, config, files) -> str:
    if page.file.src_uri != "glossary.md":
        return html
    parts = []
    pos = 0
    for end, term in Terms(html).links:
        parts.append(html[pos:end])
        parts.append(f'<a class="headerlink ak-termlink" href="#{term}" '
                     'title="Permanent link to this term">&para;</a>')
        pos = end
    return "".join(parts) + html[pos:]
