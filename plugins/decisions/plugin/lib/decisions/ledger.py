"""The ledger: one sectioned DECISIONS.md per repo, parsed and linted.

    ## In force      `### Every session` first when present, then `### <area>`;
                     each entry one line, `N. **Title.** paragraph (YYYY-MM-DD; source)`;
                     an hq's ledger may also hold `### Every session of the tree` (d36)
    ## Proposed      `N. **Title.** one sentence (proposed YYYY-MM-DD; OPEN-QUESTIONS.md)`
    ## Superseded    `- What: replaced by X (entry N), YYYY-MM-DD.` or `N. text`,
                     `merged into` or `lapsed with` in place of `replaced by`

Front matter, a title and prose may precede `## In force`. Proposed and
Superseded may be absent. Numbers are unique across the three sections; at
most 25 entries are in force. No count caps `Every session`: `render` measures the
file it checks against a ceiling in bytes instead (d36). A title ends in
`.`, `?` or `!` inside the bold; the `.` alone is dropped from `Entry.title`.
An unknown `## ` heading after a known one ends the section and the area
before it: a `N.` line under it is an entry with no section and no area, whose
number counts for the duplicate check and for `new`'s next number.

The line `<!-- decisions: legacy below -->` ends the parsed part (L4): the text
below it is an older ledger's, read by `show` and `find` and parsed as nothing.
`lint` adds the OPEN-QUESTIONS.md beside the ledger (L3).

The parser is tolerant, so `show` and `find` read a ledger the lint refuses;
each departure from the shape is one (line, message) in `Ledger.problems`.
"""

import collections
import os
import re
import shlex
from typing import NamedTuple, Optional

from .common import VERSION, Refusal, git_top, ledger_top, read_text, records_of
from . import questions
from .syntax import final_parenthetical

__all__ = ["Entry", "Area", "Ledger", "parse", "load", "locate", "where", "in_the_way", "display",
           "check_entry", "lint", "repeats", "sentences", "dropped", "unclosed",
           "final_parenthetical", "format_of", "format_guard", "FormatRefusal", "READ_FORMAT",
           "bold_title", "NAME", "IN_FORCE", "is_every", "is_tree", "ordered", "TITLES",
           "PROPOSED", "SUPERSEDED", "EVERY_SESSION", "TREE_SESSION", "IN_FORCE_CAP", "LEGACY"]

NAME = "DECISIONS.md"
IN_FORCE, PROPOSED, SUPERSEDED = "In force", "Proposed", "Superseded"
SECTIONS = (IN_FORCE, PROPOSED, SUPERSEDED)
EVERY_SESSION = "Every session"
# d36: an hq's ledger may hold this section; `render --scope tree` writes it alone into
# the CLAUDE.md of the folder that holds the hq's checkout, and the plain render leaves it out.
TREE_SESSION = "Every session of the tree"
# A ruling, not a measurement: example-mac entry 4 (2026-09-25), built by d17. d36 drops
# the count of seven under `Every session`; the ceilings in bytes are in `tree.CEILINGS`.
IN_FORCE_CAP = 25
# d36 (hq design/09 section 4): the ten behaviours' titles, in the order both blocks list
# their entries; an entry titled otherwise keeps its place after them, in ledger order.
TITLES = ("Writes", "Never run", "Devices", "Commits", "Pushes", "Never commit", "Helpers",
          "Budget", "Deciding and asking", "Changing these rules")
# The line that ends the parsed part of an older ledger (design d18 section 2, L4).
LEGACY = "<!-- decisions: legacy below -->"

HEADING = re.compile(r"^(#+)\s+(.*?)\s*$")
NUMBERED = re.compile(r"^(\d+)\.\s+(.*\S)\s*$")
BULLET = re.compile(r"^[-*]\s+(.*\S)\s*$")
# The bold title ends at the first `.**`, `?**` or `!**` followed by a space or
# the end (d-n3 item 2). A single `*` may sit inside it (a backticked `*.md`); a
# doubled one may not, since it would close the bold early.
TITLED = re.compile(r"^\*\*((?:[^*]|\*(?!\*))+?[.?!])\*\*(?=\s|$)(\s+(.*))?$")
ENDS = (".", "?", "!")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
# D22: a body that opens with a bold span, alone or after a number, repeats the title.
OPENS_BOLD = re.compile(r"^(?:\d+\.\s+)?\*\*")
# D22: the lint's name for each part of the shape a body repeats.
REPEATED = {"title": "bold title", "tail": "(date; source) tail"}
# A Superseded line names its fate (L2).
FATE = re.compile(r"\b(replaced by|superseded by|merged into|lapsed with)\b", re.IGNORECASE)
# A Proposed line's tail names the file its question sits in (d-n3 item 4).
ASKED_IN = "OPEN-QUESTIONS.md"

# number: an int, or None for an unnumbered Superseded line; title: the bold
# title without a final period (a `?` or `!` stays), else the text after the marker; body: the
# text after the marker; text: the line verbatim; section and area: None for an
# entry under an unknown `## ` heading (d-n3 fix round B1); heads: the heading
# lines it sits under, verbatim; line: 1-based.
Entry = collections.namedtuple("Entry", "number title body text section area heads line")
# name: the `###` heading's text; heads: `## In force` and the `###` line, verbatim.
Area = collections.namedtuple("Area", "name heads line")
# legacy: (the marker's 1-based line, the lines below it), or None.
Ledger = collections.namedtuple("Ledger", "path entries areas problems legacy")


def bold_title(title):
    """`title` bold, ending in a period unless it ends in `?` or `!` (d-n3 item 2)."""
    return "**%s**" % title if title.endswith(("?", "!")) else "**%s.**" % title


def repeats(body):
    """The parts of the entry shape `body` repeats, in order (D22): "title" when it
    opens with a bold span or `N. **`, "tail" when it ends in a parenthetical that
    opens with a date, then `;` or `,` and a source; [] for none. Only its start
    and its end are read, so a dated parenthetical or a `**` inside it is no repeat."""
    body = body.strip()
    found = ["title"] if OPENS_BOLD.match(body) else []
    tail = final_parenthetical(body)
    if tail is not None and questions.TAIL.match(tail.lstrip()):
        found.append("tail")
    return found


def sentences(paragraph):
    """`paragraph`'s sentences, in order, its whitespace runs one space: each is cut
    after a word that ends in `.`, `?` or `!`, and the words after the last cut are
    one more (d30 ruling 1)."""
    found, current = [], []
    for word in paragraph.split():
        current.append(word)
        if word.endswith(ENDS):
            found.append(" ".join(current))
            current = []
    if current:
        found.append(" ".join(current))
    return found


def dropped(old, new):
    """The sentences of `old` that `new` does not hold whole, between spaces or its
    ends, whitespace runs aside, in order (d30 ruling 1)."""
    held = " %s " % " ".join(new.split())
    return [s for s in sentences(old) if " %s " % s not in held]


def unclosed(body):
    """True when `body` holds a `(` followed at once by a date that no `)` closes, a
    `)` closing the nearest open `(` (d30 ruling 3)."""
    opened = []
    for i, char in enumerate(body):
        if char == "(":
            opened.append(i)
        elif char == ")" and opened:
            opened.pop()
    return any(DATE.match(body, i + 1) for i in opened)


# d31: an amendment opens `; amended DATE` (a `,` is read too) outside every nested
# parenthetical; form T2's combined clause stands for the older ones.
AMENDMENT = re.compile(r"[;,]\s*(?i:amended)\s+(\d{4}-\d{2}-\d{2})")
COMBINED = re.compile(r";\s*(?i:amended)\s+(?:once|(\d+)\s+times),\s*(\d{4}-\d{2}-\d{2})"
                      r"(?:\s+to\s+(\d{4}-\d{2}-\d{2}))?\s*(?=;|$)")


def amendments(tail):
    """(older, dated) of `tail`, read outside its nested parentheticals: `older` is
    (count, first date, last date) of a combined clause that sits before every dated
    amendment, else (0, None, None); `dated` is [(index of its separator, date)] of
    each `amended DATE`, in order (d31)."""
    older, dated, depth = (0, None, None), [], 0
    for i, char in enumerate(tail):
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(depth - 1, 0)
        elif char in ";," and depth == 0:
            combined = COMBINED.match(tail, i) if not dated and not older[0] else None
            found = AMENDMENT.match(tail, i)
            if combined:
                older = (int(combined.group(1) or 1), combined.group(2),
                         combined.group(3) or combined.group(2))
            elif found:
                dated.append((i, found.group(1)))
    return older, dated


def amended(tail):
    """How many amendments `tail` names: its combined clause's count and each
    `amended DATE` (d31)."""
    older, dated = amendments(tail)
    return older[0] + len(dated)


def folded(tail, amendment=None):
    """`tail` in form T2 (d31): its first date; one clause for the older amendments,
    `amended once, DATE` or `amended K times, DATE to DATE`; then the latest whole, to
    the tail's end. With `amendment`, a `DATE, source`, every amendment `tail` holds
    is older and `amendment` is the latest. A tail that opens with no date, or holds
    no `amended DATE` when no `amendment` is given, comes back as it is."""
    first = DATE.match(tail.lstrip())
    older, dated = amendments(tail)
    if first is None or not (dated or amendment):
        return tail
    if amendment:
        latest, before = "amended %s" % amendment, dated
    else:
        latest, before = tail[dated[-1][0] + 1:].strip(), dated[:-1]
    count = older[0] + len(before)
    start = older[1] or (before[0][1] if before else None)
    end = before[-1][1] if before else older[2]
    parts = [first.group(0)]
    if count == 1:
        parts.append("amended once, %s" % start)
    elif count > 1:
        parts.append("amended %d times, %s to %s" % (count, start, end))
    return "; ".join(parts + [latest])


def is_every(entry):
    """True for an entry in force under `### Every session`."""
    return entry.section == IN_FORCE and (entry.area or "").lower() == EVERY_SESSION.lower()


def is_tree(entry):
    """True for an entry in force under `### Every session of the tree` (d36)."""
    return entry.section == IN_FORCE and (entry.area or "").lower() == TREE_SESSION.lower()


def title_rank(title):
    """The index of `title` in TITLES, its case and runs of spaces aside, else None."""
    want = " ".join(title.split()).lower()
    return next((i for i, t in enumerate(TITLES) if t.lower() == want), None)


def ordered(entries):
    """`entries` in the order of the ten titles, then each other one in ledger order (d36)."""
    ranked = [(title_rank(e.title), i, e) for i, e in enumerate(entries)]
    known = sorted((r, i, e) for r, i, e in ranked if r is not None)
    return [e for _r, _i, e in known] + [e for r, _i, e in ranked if r is None]


def section_of(name):
    """The canonical section a `##` heading names, or None."""
    for section in SECTIONS:
        if name.strip().lower() == section.lower():
            return section
    return None


def check_entry(section, number, rest, problems, n):
    """The title of an entry line, adding a shape problem when it has one."""
    titled = TITLED.match(rest)
    title = titled.group(1).strip() if titled else rest
    if section == SUPERSEDED:
        if not DATE.search(rest) or not FATE.search(rest):
            problems.append((n, "%s: a Superseded line holds a date and names its fate: "
                                "`replaced by`, `merged into` or `lapsed with`"
                             % ("a line" if number is None else "entry %d" % number)))
        return title[:-1] if titled and title.endswith(".") else title
    if not titled or not title.endswith(ENDS) or not (titled.group(3) or "").strip():
        problems.append((n, "entry %s: the shape is `N. **Title.** text`, the title "
                            "ending in `.`, `?` or `!` inside the bold" % number))
        return title
    tail = final_parenthetical(rest)
    # d-n3 items 9 and 11: the date opens the tail, and `amended DATE` names no source.
    if section == IN_FORCE and (tail is None or not DATE.search(tail)):
        problems.append((n, "entry %s: it does not end in a parenthetical holding a date"
                            % number))
    elif section == IN_FORCE and not questions.TAIL.match(tail.lstrip()):
        problems.append((n, "entry %s: its tail names a source after the date: "
                            "`(YYYY-MM-DD; source)`" % number))
    if section == PROPOSED and (tail is None or not tail.startswith("proposed ")
                                or not DATE.search(tail)):
        problems.append((n, "entry %s: a Proposed line ends in `(proposed YYYY-MM-DD; ...)`"
                            % number))
    elif section == PROPOSED and ASKED_IN not in tail:
        problems.append((n, "entry %s: a Proposed line names `%s` in its tail"
                            % (number, ASKED_IN)))
    # D22: the body between the title and the final tail repeats neither.
    body = titled.group(3).rstrip()
    between = body[:-(len(tail) + 2)] if tail is not None else body
    if section == IN_FORCE and tail is not None and not between.strip():
        problems.append((n, "entry %s: its body is only its parenthetical; the paragraph "
                            "sits between the title and the tail" % number))
    for part in repeats(between):
        problems.append((n, "entry %s: its %s appears twice" % (number, REPEATED[part])))
    return title[:-1] if title.endswith(".") else title


# d45: the one ledger format this version reads; a front matter's `format:` names another
READ_FORMAT = "1"
FORMAT_KEY = re.compile(r"format[ \t]*:(.*)$")


class FormatRefusal(Refusal):
    """d45 R2: a ledger whose front matter names a format this version does not read."""


def format_of(text):
    """d45 R1: the ledger's format, as text, from the front matter `parse` recognises: "1"
    with no front matter, an unclosed one, no `format` key, or the value 1; else the first
    `format:` line's value stripped of blanks and of one pair of quotes, "(empty)" when none
    is left. One leading byte-order mark does not hide the front matter (F2); `parse`
    keeps not seeing it, as at main."""
    lines = text.splitlines()
    if lines and lines[0].startswith("\ufeff"):
        lines[0] = lines[0][1:]
    if not lines or lines[0].strip() != "---":
        return READ_FORMAT
    close = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if close is None:
        return READ_FORMAT  # an unclosed front matter is `parse`'s problem to report
    for line in lines[1:close]:
        found = FORMAT_KEY.match(line)
        if found:
            return scalar(found.group(1)) or "(empty)"
    return READ_FORMAT


COMMENT = re.compile(r"(?:^|[ \t])#")


def scalar(raw):
    """d45 F1: `raw` read as YAML reads a plain or quoted scalar: a quoted value up to its
    closing quote, `#` inside it kept; else the text before a ` #` comment, stripped of
    blanks and of one pair of quotes."""
    text = raw.strip()
    if text[:1] in ("\"", "'"):
        close = text.find(text[0], 1)
        rest = text[close + 1:] if close > 0 else None
        if rest is not None and (not rest.strip() or COMMENT.match(rest)):
            return text[1:close].strip()
    cut = COMMENT.search(raw)
    text = (raw[:cut.start()] if cut else raw).strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    return text


# e2 R1: a front matter line a YAML reader may take as `format: 2` where `format_of` does
# not: the key in any case, indented or quoted, or a flow mapping `{...}` that holds it
ANY_FORMAT_KEY = re.compile(r"[ \t]*([\"']?)format\1[ \t]*:(.*)$", re.IGNORECASE)
FLOW = re.compile(r"[ \t]*\{(.*)\}[ \t]*(?:#.*)?$")
# r1 B1: a line that opens a `|` or `>` block scalar, as a key's value or a list item
BLOCK_SCALAR = re.compile(r"(?:[^#]*?:|[ \t]*-)[ \t]+[|>][-+0-9]*[ \t]*(?:#.*)?$")


def root_lines(lines, every=False):
    """(line number, line) of each line of a front matter that may hold a key of its root
    mapping, `lines` starting at its opening `---` and read up to its closing one (r1 B1):
    a blank or comment line, a line of a `|` or `>` block scalar, and a line below a less
    indented one are left out. e5 R1: with `every`, a line below a less indented one is
    kept."""
    low = block = None
    for n, line in enumerate(lines[1:], 2):
        if line.strip() == "---":
            return
        indent = len(line) - len(line.lstrip(" \t"))
        if block is not None:
            if not line.strip() or indent > block:
                continue
            block = None
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if every or low is None or indent <= low:
            yield n, line
        low = indent if low is None else min(low, indent)
        if BLOCK_SCALAR.match(line):
            block = indent


# e5 R1: a `format` value a YAML 1.1 reader takes as an integer (`0o`, as YAML 1.2 spells
# octal, too), an explicit `? format` key and its `: value` line, and a merge key or alias
YAML_INT = re.compile(r"[-+]?(?:0b[01_]+|0x[0-9a-fA-F_]+|0o[0-7_]+|0[0-7_]+|0|[1-9][0-9_]*)$")
EXPLICIT = re.compile(r"[ \t]*\?[ \t]+([\"']?)format\1[ \t]*(?:#.*)?$", re.IGNORECASE)
EXPLICIT_VALUE = re.compile(r"[ \t]*:(?:[ \t]+(.*))?$")
# a merge key or an alias where a node starts; e5 r1 B2: a line's block indicators, `-`, `?`
# or `:` and a blank, after its indentation; a node's properties, an anchor or a tag
NODE = re.compile(r"<<[ \t]*:|\*[^\s,\[\]{}]")
LEAD = re.compile(r"[ \t]*(?:[-?:](?:[ \t]+|$))*")
PROPERTY = re.compile(r"[&!][^\s,\[\]{}]*(?:[ \t]+|$)")
# e5 r1 N3: a `format` key, in any case or quoted, at a line's start or in a flow mapping,
# followed by `:` and a blank, a flow indicator or the line's end; or an explicit `? format`
NAMED = re.compile(r"(?:^|[ \t{,\[])([\"']?)format\1[ \t]*:(?:[ \t,\]}]|$)", re.IGNORECASE)
QUOTED = re.compile(r"\"(?:[^\"\\]|\\.)*\"|'[^']*'")


def bare(line):
    """`line` with its quoted strings and its comment taken out (e5 R1)."""
    text = QUOTED.sub("''", line)
    cut = COMMENT.search(text)
    return text[:cut.start()] if cut else text


def uncommented(line):
    """`line` with its comment cut and its quoted strings kept (e5 r1 B1): a `#` inside a
    quoted string starts no comment."""
    masked = QUOTED.sub(lambda quoted: "'" * len(quoted.group(0)), line)
    cut = COMMENT.search(masked)
    return line[:cut.start()] if cut else line


def anchored(line, depth=0):
    """e5 r1 B2: (True when the bare `line` holds a merge key or an alias where a node
    starts, the depth of the flow collections open after it). A node starts after the
    line's indentation and its `- `, `? ` or `: ` indicators, after a `: ` (or a `:` in a
    flow collection), and, only inside a flow collection, after a `[`, `{`, `,` or `? `;
    `depth` is the flow collections opened on earlier lines and not closed. A `[` or `{`
    opens one only where a node starts; elsewhere a `*`, `-`, `?`, `,`, `[` or `{` is text
    of a plain scalar."""
    text = bare(line)
    i, start = LEAD.match(text).end(), True
    while i < len(text):
        char, after = text[i], text[i + 1:i + 2]
        if start:
            if NODE.match(text, i):
                return True, depth
            prop = PROPERTY.match(text, i)
            if char in " \t" or prop or char in "[{":
                depth += char in "[{"
                i = prop.end() if prop else i + 1
                continue
            start = False
        if char == ":" and (not after or after in " \t" or (depth and after in ",[]{}")):
            start = True
        elif depth and (char in ",[{" or (char == "?" and (not after or after in " \t"))):
            depth += char in "[{"
            start = True
        elif depth and char in "]}":
            depth -= 1
        i += 1
    return False, depth


def reads_two(raw):
    """True when a YAML reader takes the value `raw` as 2: the text "2", quoted or not, as
    e2 R1 read it; e5 R1: or, unquoted, an integer YAML 1.1 reads as 2 (`02`, `+2`, `0x2`,
    `0o2`, `0b10`, `2_`)."""
    value = scalar(raw)
    if value == "2":
        return True
    if raw.strip()[:1] in ("\"", "'") or len(value) > 64 or not YAML_INT.match(value):
        return False
    digits = value.replace("_", "")
    sign, digits = (-1 if digits[:1] == "-" else 1), digits.lstrip("+-")
    if digits[:2] in ("0b", "0x", "0o"):
        base, digits = {"0b": 2, "0x": 16, "0o": 8}[digits[:2]], digits[2:]
    else:
        base = 8 if len(digits) > 1 and digits[0] == "0" else 10
    return bool(digits) and sign * int(digits, base) == 2


def flow_pairs(text):
    """The raw values of the `format` keys of the flow mapping `text`, `{...}` on one line."""
    flow = FLOW.match(text)
    return [item.partition(":")[2] for item in (flow.group(1).split(",") if flow else ())
            if item.partition(":")[1] and item.partition(":")[0].strip().strip("\"'").lower()
            == "format"]


def flow_span(lines, k):
    """e5 R1: the flow mapping that opens at `lines[k]` and closes on a later line, its lines
    joined by one space, else None. e5 r1 B1: the raw lines are joined, comments cut, so a
    quoted key or value is read as on one line; quoted strings are left out only to count
    braces."""
    depth, joined = 0, []
    for line in lines[k:]:
        if line.strip() == "---" or (joined and depth <= 0):
            break
        text = bare(line)
        depth += text.count("{") - text.count("}")
        joined.append(uncommented(line).strip())
    return " ".join(joined) if len(joined) > 1 and depth == 0 else None


def refuse_format(path, text, cwd=None, write=False):
    """d45 R2: a FormatRefusal naming `path` when `text` is a format this version does not
    read; nothing otherwise. e2 R1: with `write`, also when `format_of` reads format 1 and
    a YAML reader would read format 2: a second `format` key, a key after an unclosed
    front matter's `---`, the key in another case, indented under no less indented line,
    or quoted, or a flow mapping that holds it; a line of a block scalar is no key (r1 B1).
    e5 R1: also a flow mapping over several lines, an explicit `? format` key, a value YAML
    1.1 reads as the integer 2, and, in a closed front matter that holds a `format` key
    (r1 N3: a key, not the word inside a value or a comment), a merge key or an alias, which
    this tool does not follow. The refusal names the file and the
    line; a form over several lines is named by its first line and quoted on one."""
    value = format_of(text)
    if value != READ_FORMAT:
        raise FormatRefusal("%s: format %s is not read by agentik-decisions %s; install a "
                            "version that reads it" % (display(path, cwd), value, VERSION))
    lines = text.splitlines()
    if not write or not lines or lines[0].lstrip("\ufeff").strip() != "---":
        return
    roots = list(root_lines(lines))
    for k, (n, line) in enumerate(roots):
        found, span = ANY_FORMAT_KEY.match(line), None
        if found:
            pairs = [found.group(2)]
        elif EXPLICIT.match(line) and k + 1 < len(roots):
            answer = EXPLICIT_VALUE.match(roots[k + 1][1])
            pairs = [answer.group(1) or ""] if answer else []
            span = "%s %s" % (line.strip(), roots[k + 1][1].strip())
        else:
            span = flow_span(lines, n - 1) if line.lstrip().startswith("{") else None
            pairs = flow_pairs(span or line)
        if any(reads_two(raw) for raw in pairs):
            raise FormatRefusal("%s:%d: a YAML reader takes `%s` as format 2, and this tool "
                                "reads the ledger as format 1; write one lower-case `format:` "
                                "key at the start of its line, inside a front matter closed "
                                "by `---`; nothing written" % (display(path, cwd), n,
                                                               span or line.strip()))
    close = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if close is None or not any(NAMED.search(uncommented(line)) or EXPLICIT.match(line)
                                for line in lines[1:close]):
        return
    depth = 0
    for n, line in root_lines(lines, every=True):
        found, depth = anchored(line, depth)
        if found:
            raise FormatRefusal("%s:%d: a YAML reader may take `%s` as format 2: this tool does "
                                "not follow an alias or a merge key, and it reads the ledger "
                                "as format 1; write the front matter with no alias or merge "
                                "key; nothing written" % (display(path, cwd), n, line.strip()))


def format_guard(path, cwd=None, write=False):
    """d45 R3: `path`, once its front matter names the format this version reads; a file
    that cannot be read passes, and the read that follows reports it as before. e2 R1: a
    verb that writes the ledger passes `write`, so `refuse_format` also refuses a front
    matter a YAML reader reads as format 2; a read is unchanged."""
    try:
        text = read_text(path)
    except Refusal:
        return path
    refuse_format(path, text, cwd, write)
    return path


def parse(text, path=NAME):
    """The Ledger of `text`; `path` names it in the problems."""
    lines = text.splitlines()
    entries, areas, problems = [], [], []
    start = 0
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                start = i + 1
                break
        else:
            problems.append((1, "the front matter has no closing `---`"))
            start = len(lines)
    marker = next((i for i in range(start, len(lines)) if lines[i].strip() == LEGACY), None)
    stop = len(lines) if marker is None else marker
    legacy = None if marker is None else (marker + 1, lines[marker + 1:])
    section, section_head, area = None, None, None
    # The unknown `## ` line the entries below sit under, when it follows a known one.
    orphan = None
    seen = []
    for i in range(start, stop):
        n, line = i + 1, lines[i].rstrip()
        if not line.strip():
            continue
        heading = HEADING.match(line)
        if heading:
            level, name = len(heading.group(1)), heading.group(2)
            if level == 1:
                if seen:
                    problems.append((n, "a level-1 heading inside the sections"))
                continue
            if level == 2:
                found = section_of(name)
                if found is None:
                    problems.append((n, "unknown section `## %s`; the sections are "
                                        "In force, Proposed and Superseded" % name))
                    # d-n3 item 1 (F7): no entry after it lands in the section or the area
                    # before it; fix round B1: its `N.` lines stay entries, for the numbers.
                    section, section_head, area = None, None, None
                    orphan = line if seen else None
                    continue
                if found in seen:
                    problems.append((n, "a second `## %s`" % found))
                elif seen and SECTIONS.index(found) < SECTIONS.index(seen[-1]):
                    problems.append((n, "`## %s` comes before `## %s`" % (found, seen[-1])))
                seen.append(found)
                section, section_head, area, orphan = found, line, None, None
                continue
            if level == 3 and section == IN_FORCE:
                if any(a.name.lower() == name.lower() for a in areas):
                    problems.append((n, "a second `### %s`" % name))
                # d36: the tree's section may sit anywhere under `## In force`
                if name.lower() == EVERY_SESSION.lower() and any(
                        a.name.lower() != TREE_SESSION.lower() for a in areas):
                    problems.append((n, "`### %s` comes first under `## In force`"
                                        % EVERY_SESSION))
                area = Area(name, (section_head, line), n)
                areas.append(area)
                continue
            problems.append((n, "a level-%d heading outside `## In force`" % level
                             if level == 3 else "a level-%d heading in the ledger" % level))
            continue
        if section is None:
            numbered = NUMBERED.match(line) if orphan else None
            if numbered:
                number, rest = int(numbered.group(1)), numbered.group(2)
                entries.append(Entry(number, check_entry(None, number, rest, [], n), rest, line,
                                     None, None, (orphan,), n))
            continue
        numbered = NUMBERED.match(line)
        bullet = BULLET.match(line) if section == SUPERSEDED else None
        if not numbered and not bullet:
            problems.append((n, "a line in `## %s` that is not an entry" % section))
            continue
        number = int(numbered.group(1)) if numbered else None
        rest = numbered.group(2) if numbered else bullet.group(1)
        title = check_entry(section, number, rest, problems, n)
        if section == IN_FORCE and area is None:
            problems.append((n, "entry %d sits outside a `###` subsection" % number))
        heads = area.heads if (section == IN_FORCE and area) else (section_head,)
        entries.append(Entry(number, title, rest, line, section,
                             area.name if (section == IN_FORCE and area) else None,
                             heads, n))
    if IN_FORCE not in seen:
        problems.append((1, "no `## In force` section"))
    first = {}
    for entry in entries:
        if entry.number is None:
            continue
        if entry.number in first:
            problems.append((entry.line, "entry %d repeats the number of line %d"
                             % (entry.number, first[entry.number])))
        else:
            first[entry.number] = entry.line
    in_force = [e for e in entries if e.section == IN_FORCE]
    if len(in_force) > IN_FORCE_CAP:
        problems.append((in_force[IN_FORCE_CAP].line, "%d entries in force; the cap is %d"
                         % (len(in_force), IN_FORCE_CAP)))
    problems.sort()
    return Ledger(path, entries, areas, problems, legacy)


def where(ledger=None, cwd=None):
    """The ledger's place, there or not: `ledger` when named, else DECISIONS.md in the folder
    the bounded lookup finds from `cwd` (`common.ledger_top`), the git top's when no
    registered plugin folder holds a ledger; outside a git work
    tree with none named, a refusal."""
    cwd = os.getcwd() if cwd is None else cwd
    if ledger:
        seps = tuple(filter(None, (os.sep, os.altsep)))
        raw = os.path.expanduser(ledger)
        bare = raw.rstrip("".join(seps)) or raw
        full = os.path.abspath(os.path.join(cwd, bare))
        parts = bare.split(os.sep)
        for k, part in enumerate(parts[1:], 1):
            # dc1 r2 F2: abspath reads `gone/..` by its letters; the system reads the disk
            if part == ".." and parts[k - 1] not in ("", ".", "..") and \
                    not os.path.isdir(os.path.join(cwd, os.sep.join(parts[:k]) or os.sep)):
                raise Refusal("no ledger: --ledger %s steps out of %s, which is no folder; "
                              "name the ledger's file by a path that is there"
                              % (shlex.quote(ledger), shlex.quote(os.sep.join(parts[:k]))))
        if parts[-1] in (".", ".."):
            # dc1 r2 F2: a last part `.` or `..` names a folder, as a trailing slash does
            raise Refusal("no ledger: --ledger %s names a folder; name the ledger's file, as %s"
                          % (shlex.quote(ledger),
                             shlex.quote(os.path.join(os.path.normpath(ledger), NAME))))
        if raw.endswith(seps) and not os.path.isfile(full):
            # dc1 r1 F4: --ledger names the ledger's file, never a folder; r2 F3: a slash
            # after an existing ledger's name reads that ledger, as before r1
            raise Refusal("no ledger: --ledger %s names a folder; name the ledger's file, as %s"
                          % (shlex.quote(ledger), shlex.quote(ledger + NAME)))
        return full
    top = ledger_top(cwd, git_top(cwd))
    if not top:
        raise Refusal("no ledger: %s is outside a git work tree; name one with --ledger" % cwd)
    return os.path.join(top, NAME)


def in_the_way(path):
    """What stands at `path` when it is there and no ledger's file, in words, else None:
    `init` refuses with it, and `locate`'s refusal says the same (dc1 r1 F4, F5)."""
    if os.path.isdir(path):
        kind = "a folder"
    elif os.path.islink(path) and not os.path.exists(path):
        kind = "a link to nothing"
    elif os.path.lexists(path) and not os.path.isfile(path):
        kind = "no regular file"
    else:
        return None
    return "%s is %s, not a ledger; move it away or name a file with --ledger" % (path, kind)


def _existing(ledger, cwd):
    """The ledger's path, by `where`; a refusal when no file is there, naming `init`."""
    path = where(ledger, cwd)
    if not os.path.isfile(path):
        way = in_the_way(path)
        if way:
            # dc1 r1 F5: what stands there, so the act it names can run
            raise Refusal("no ledger: %s; then `agentik decisions init` makes one" % way)
        # dc1 R5: the refusal names the next act
        raise Refusal("no ledger at %s; `agentik decisions init%s` makes one"
                      % (path, " --ledger %s" % shlex.quote(ledger) if ledger else ""))
    return path


class LedgerRef(NamedTuple):
    path: str
    version: str
    text: Optional[str]


def resolve_ledger(ledger=None, cwd=None) -> LedgerRef:
    """Read the format for dispatch once. The verb owns the later read under
    its lock, including the diagnostic for an unreadable file (d45 R3)."""
    path = _existing(ledger, cwd)
    try:
        text = read_text(path)
    except Refusal:
        return LedgerRef(path, READ_FORMAT, None)
    version = format_of(text)
    if version not in (READ_FORMAT, "2"):
        refuse_format(path, text, cwd)
    return LedgerRef(path, version, text)


def locate(ledger=None, cwd=None):
    """Format-1 callers keep the d45 guard."""
    return format_guard(_existing(ledger, cwd), cwd)


def display(path, cwd=None):
    """`path` relative to `cwd` when below it, else under `~`, else absolute."""
    cwd = os.getcwd() if cwd is None else cwd
    path = os.path.abspath(path)
    rel = os.path.relpath(path, cwd)
    if not rel.startswith(os.pardir):
        return rel
    home = os.path.expanduser("~")
    if path.startswith(home.rstrip(os.sep) + os.sep):
        return "~" + os.sep + os.path.relpath(path, home)
    return path


def load(path, cwd=None):
    """The Ledger at `path`, its problems naming it as `display` does; a FormatRefusal for a
    format this version does not read (d45 R3)."""
    text = read_text(path)
    refuse_format(path, text, cwd)
    return parse(text, display(path, cwd))


def lint(path, cwd=None):
    """The Ledger at `path` and each lint problem as (file, line, message): the
    ledger's own, then those of the OPEN-QUESTIONS.md beside it when present (L3),
    whose questions and Proposed lines match one to one."""
    found = load(path, cwd)
    problems = [(found.path, n, m) for n, m in found.problems]
    home = records_of(os.path.dirname(os.path.abspath(path)), "lint")  # rr4 D3
    beside = os.path.join(home, questions.NAME) if home is not None else None
    if beside is None or not os.path.isfile(beside):
        return found, problems
    name = display(beside, cwd)
    parsed = questions.parse(read_text(beside))
    problems += [(name, n, m) for n, m in parsed.problems]
    asked = {b.number: b for b in parsed.blocks}
    proposed = {e.number: e for e in found.entries if e.section == PROPOSED}
    for number in sorted(set(asked) - set(proposed)):
        problems.append((name, asked[number].start + 1, "question %d has no Proposed line "
                         "in %s" % (number, NAME)))
    for number in sorted(set(proposed) - set(asked)):
        problems.append((found.path, proposed[number].line, "entry %d: a Proposed line with "
                         "no question in %s" % (number, questions.NAME)))
    return found, problems
