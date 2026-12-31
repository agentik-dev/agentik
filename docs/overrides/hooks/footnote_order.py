"""footnote_order.py: an MkDocs hook that numbers a page's notes in reading order.

mkdocs.yml sets the footnotes extension's USE_DEFINITION_ORDER to false, so a
note's number comes from where the text first cites it, not from where it is
defined under "## Sources". Python-Markdown still numbers the citations inside
a `<div markdown>` block (a verdict box, a limits card, the home page's
findings) after every citation outside one, so a page could read 1, 4, 5, 2.
This hook renumbers each page's rendered notes by first citation in the page,
reorders the list under "Sources" to match, and fixes each back-link's title.

A run of adjacent marks (nothing but white space between them, as `[^a][^b]`
writes) is then sorted by number, so a cluster reads 7,14,16 and not
14,16,7, and a separator goes between each two marks:
`<span class="ak-fn-sep">,</span>`, which agentik-site.css sets as a raised
comma. Both live in the HTML, so the order and the comma hold without
JavaScript. The runs are sorted on the finished page (on_post_page), which
also reaches the excerpts on the journal's list pages, whose marks link to
the entry (`href="2026/10/05/<slug>/#fn:key"`).

It touches only the footnotes extension's own markup.
"""
import re

from html.parser import HTMLParser
from typing import NamedTuple

SEP = '<span class="ak-fn-sep">,</span>'
TITLE = re.compile(r'(title="Jump back to footnote )\d+( in the text")')


class Element(NamedTuple):
    start: int
    inner: int
    close: int
    end: int
    attrs: dict[str, str]


class Notes(HTMLParser):
    """Index relevant tags by offset so all other markup survives verbatim."""

    def __init__(self, html: str):
        super().__init__()
        self.html = html
        self.lines = [0] + [m.end() for m in re.finditer("\n", html)]
        self.literal: list[str] = []
        self.opened: dict[str, list[tuple[int, int, dict[str, str]]]] = {
            tag: [] for tag in ("div", "ol", "li", "sup", "a")
        }
        self.elements: dict[str, list[Element]] = {tag: [] for tag in self.opened}
        self.feed(html)
        self.close()

    def absolute_offset(self) -> int:
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("code", "pre", "script", "style", "textarea"):
            self.literal.append(tag)
        elif not self.literal and tag in self.opened:
            start = self.absolute_offset()
            self.opened[tag].append((start, start + len(self.get_starttag_text() or ""),
                                     {k: v or "" for k, v in attrs}))

    def handle_endtag(self, tag: str) -> None:
        if self.literal:
            if self.literal[-1] == tag:
                self.literal.pop()
        elif self.opened.get(tag):
            start, inner, attrs = self.opened[tag].pop()
            close = self.absolute_offset()
            self.elements[tag].append(Element(start, inner, close, self.html.index(">", close) + 1, attrs))

    def marks(self, local: bool):
        anchors = {a.start: a for a in self.elements["a"]}
        for sup in self.elements["sup"]:
            match = re.fullmatch(r"fnref\d*:(.+)", sup.attrs.get("id", ""))
            a = anchors.get(sup.inner)
            if not match or not a or a.end != sup.close:
                continue
            key = match[1]
            href = a.attrs.get("href", "")
            number = self.html[a.inner:a.close]
            if ("footnote-ref" in a.attrs.get("class", "").split()
                    and href.endswith("#fn:" + key) and (not local or href.startswith("#"))
                    and re.fullmatch("[0-9]+", number)):
                yield sup, a, key, int(number)


def on_page_content(html: str, page, config, files) -> str:
    if "footnote" not in html:
        return html
    notes = Notes(html)
    box = next((div for div in reversed(notes.elements["div"])
                if "footnote" in div.attrs.get("class", "").split()), None)
    if not box:
        return html
    listing = next((ol for ol in reversed(notes.elements["ol"])
                    if box.inner <= ol.start and ol.end <= box.close), None)
    if not listing:
        return html

    order: dict[str, int] = {}
    parts: list[str] = []
    pos = 0
    for sup, a, key, _ in notes.marks(local=True):
        if sup.start >= box.start:
            break
        rank = order.setdefault(key, len(order) + 1)
        parts.extend((html[pos:a.inner], str(rank)))
        pos = a.close

    items = [li for li in notes.elements["li"] if listing.inner <= li.start and li.end <= listing.close
             and li.attrs.get("id", "").startswith("fn:")]
    keys = [li.attrs["id"][3:] for li in items]
    if not order or not order.keys() <= set(keys) or len(set(keys)) != len(keys):
        return html
    ranked = []
    for key, li in zip(keys, items):
        rank = order.get(key, len(order) + 1)
        item = html[li.start:li.end]
        if key in order:
            item = TITLE.sub(lambda m: f"{m[1]}{rank}{m[2]}", item)
        ranked.append((rank, item))

    # Keep whitespace, nested lists and everything after the note list intact.
    for li, (_, item) in zip(items, sorted(ranked, key=lambda pair: pair[0])):
        parts.extend((html[pos:li.start], item))
        pos = li.end
    return "".join(parts) + html[pos:]


def on_post_page(output: str, page, config) -> str:
    if "footnote-ref" not in output:
        return output
    parts: list[str] = []
    run: list[tuple[int, str]] = []
    pos = 0
    for sup, _, _, number in Notes(output).marks(local=False):
        gap = output[pos:sup.start]
        if not run or gap.strip() not in ("", SEP):
            parts.append(SEP.join(mark for _, mark in sorted(run, key=lambda pair: pair[0])))
            parts.append(gap)
            run.clear()
        run.append((number, output[sup.start:sup.end]))
        pos = sup.end
    parts.append(SEP.join(mark for _, mark in sorted(run, key=lambda pair: pair[0])))
    return "".join(parts) + output[pos:]
