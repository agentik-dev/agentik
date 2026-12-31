"""One ADR of format 2 (design d44 section 3): a file `decisions/NNNN-slug.md` with flat
front matter, a `# ADR N: Title` heading and the sections `## Context`, `## Decision` and
`## Consequences`, and a converted ADR's optional `## Coverage` after them, kept as text
(d67a R1). c3 R1: `## Decision` is prose.

`parse` reads a file's text into an `Adr`, or raises `Malformed` naming the line. A pure
library: it reads and writes no file.
"""

import datetime
import hashlib
import re

from . import vocab

__all__ = ["Adr", "Malformed", "parse", "digest", "with_status", "STATUSES", "REQUIRED",
           "SECTIONS", "PREFERENCE_KEYS", "PREFERENCE_ID", "COVERAGE"]

STATUSES = ("proposed", "accepted", "superseded", "rejected", "imported")
REQUIRED = ("adr", "title", "status", "area", "date")
SECTIONS = ("Context", "Decision", "Consequences")
# d67a R1: the optional fourth section, after `## Consequences`
COVERAGE = "Coverage"

FENCE = "---"
# s4a R1: a UTF-8 byte-order mark, as `str` decoding with "utf-8" keeps it
BOM = "\ufeff"
BLANKS = " \t"
KEY = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*):(?:[ \t]+(.*))?$")
NUMBER = re.compile(r"^[1-9][0-9]*$")
DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
HEADING = re.compile(r"^## (.*?)\s*$")
CODE_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
# a1 R1: a line in the form of an operation; a `## Decision` with none is prose
OPERATION_FORM = re.compile(r"^- (?:[0-9]+\.[0-9]+ |retires )")
# c3 R1: the refusal of a line in that form
STATEMENT_REFUSAL = ("an ADR's `## Decision` is prose, and this line is a statement; write a "
                     "statement with `agentik spec propose`")
# R3: `MUST NOT` and `SHOULD NOT` are one keyword each, tried before `MUST` and `SHOULD`.
KEYWORD = re.compile(r"\b(?:MUST\s+NOT|SHOULD\s+NOT|MUST|SHOULD|MAY)\b")
# d56 R4: the two keys that name preferences, and the attribute each is read into
PREFERENCE_KEYS = (("drawn-from", "drawn_from"), ("departs-from", "departs_from"))
PREFERENCE = r"(?:(?:user|tree):)?P[1-9][0-9]*"
PREFERENCE_ID = re.compile(r"^%s\Z" % PREFERENCE)
PREFERENCES = re.compile(r"^%s(?:, %s)*\Z" % (PREFERENCE, PREFERENCE))
# d60 R6: an ADR with no executable proof says `proof: none`
PROOF = "proof"
PROOFS = ("none",)
# a1 R2: the ADRs in prose an ADR in prose supersedes, `N` or `N, M`
SUPERSEDES = "supersedes"
NUMBERS = re.compile(r"^[1-9][0-9]*(?:, [1-9][0-9]*)*\Z")
class Malformed(ValueError):
    """An ADR's text that breaks the format: `line` is 1-based, `path` set by a reader."""

    def __init__(self, line, message, path=None):
        self.line, self.message, self.path = line, message, path
        super().__init__("%s:%d: %s" % (path, line, message) if path
                         else "line %d: %s" % (line, message))

    def at(self, path):
        """The same fault, naming `path`."""
        return Malformed(self.line, self.message, path)


class Adr:
    """A parsed ADR: its front matter in file order (`keys`), the sections' text
    (`sections`, outer blank lines dropped; `Coverage` where the file has one). a1 R1:
    `prose`, the text of its `## Decision`."""

    def __init__(self, keys: dict[str, str], sections: dict[str, str], prose=None):
        self.keys = keys
        self.prose = prose
        self.sections = sections
        self.number = int(keys["adr"])
        self.title, self.status = keys["title"], keys["status"]
        self.area, self.date = keys["area"], keys["date"]
        # d56 R4: the preferences named, in file order; empty where the key is absent
        self.drawn_from = tuple(keys["drawn-from"].split(", ")) if keys.get("drawn-from") else ()
        self.departs_from = tuple(keys["departs-from"].split(", ")) if keys.get("departs-from") else ()
        # d60 R6: "none", or None where the key is absent
        self.proof = keys.get(PROOF)
        # a1 R2: the numbers `supersedes` names, in file order; empty where it is absent
        self.supersedes = tuple(int(n) for n in keys[SUPERSEDES].split(", ")) \
            if SUPERSEDES in keys else ()

    def __repr__(self):
        return "Adr(%d, %r)" % (self.number, self.title)


def parse(text: str) -> Adr:
    """The `Adr` of one file's `text`, or `Malformed` naming the first line at fault. A line
    ends at `\n` and nowhere else, a `\r` before it belonging to the ending, as in `digest`
    and `with_status`. s4a R1: a byte-order mark at the start is `Malformed` at line 1."""
    if text.startswith(BOM):
        raise Malformed(1, "the file starts with a UTF-8 byte-order mark, and an ADR file "
                        "holds none")
    lines = [bare(line) for line in lines_of(text)]
    keys, body, _ = _front_matter(lines)
    expected = "# ADR %s: %s" % (keys["adr"], keys["title"])
    at = _next_text(lines, body)
    if at is None or lines[at].rstrip() != expected:
        raise Malformed(at + 1 if at is not None else len(lines),
                        "the heading must read %r, as the front matter says" % expected)
    sections, starts = _sections(lines, at + 1)
    _is_prose(lines, starts["Decision"])
    return Adr(keys, sections, sections["Decision"])


def _is_prose(lines, span):
    """a1 R1: True when no line of `## Decision`, its lines `span`, is in the form of an
    operation. c3 R1: `Malformed` at the first such line, as `STATEMENT_REFUSAL` says."""
    for index in range(*span):
        if OPERATION_FORM.match(lines[index].rstrip()):
            raise Malformed(index + 1, STATEMENT_REFUSAL)
    return True


def _front_matter(lines):
    """(keys, index of the first line after the closing `---`, {key: its 1-based line})."""
    if not lines or lines[0] != FENCE:
        raise Malformed(1, "the file must open with a `---` line of front matter")
    keys, lines_of = {}, {}
    for index in range(1, len(lines)):
        raw = lines[index]
        if raw == FENCE:
            break
        if not raw:
            continue
        match = KEY.match(raw)
        if not match:
            raise Malformed(index + 1, "front matter holds `key: value` lines only")
        key, value = match.group(1), (match.group(2) or "").strip(BLANKS)
        if key in keys:
            raise Malformed(index + 1, "the key %r is given twice" % key)
        keys[key], lines_of[key] = value, index + 1
    else:
        raise Malformed(len(lines), "the front matter has no closing `---` line")
    close = index + 1
    for key in REQUIRED:
        if not keys.get(key):
            raise Malformed(lines_of.get(key, close), "the front matter needs %r" % key)
    if not NUMBER.match(keys["adr"]):
        raise Malformed(lines_of["adr"], "adr must be an integer from 1, not %r" % keys["adr"])
    if keys["status"] not in STATUSES:
        raise Malformed(lines_of["status"], "status %r is not one of %s"
                        % (keys["status"], ", ".join(STATUSES)))
    if not _is_date(keys["date"]):
        raise Malformed(lines_of["date"], "date %r is not YYYY-MM-DD" % keys["date"])
    for key in keys:
        # s4a R4: a key that differs from a preference key in case or `_` for `-` alone
        like = key.lower().replace("_", "-")
        if key not in dict(PREFERENCE_KEYS) and like in dict(PREFERENCE_KEYS):
            raise Malformed(lines_of[key], "the key %r is spelled %r" % (key, like))
    for key, _name in PREFERENCE_KEYS:
        if key in keys and not PREFERENCES.match(keys[key]):
            raise Malformed(lines_of[key], "%s holds P<n>, user:P<n> or tree:P<n>, separated "
                            "by a comma and a space, not %r" % (key, keys[key]))
        named = keys[key].split(", ") if key in keys else []
        twice = next((ident for at, ident in enumerate(named) if ident in named[:at]), None)
        if twice is not None:
            # s4a R4: an identifier is named once in a key
            raise Malformed(lines_of[key], "%s names %s twice" % (key, twice))
    if PROOF in keys and keys[PROOF] not in PROOFS:
        raise Malformed(lines_of[PROOF], "proof holds none, or the key is absent, not %r"
                        % keys[PROOF])
    if SUPERSEDES in keys:
        named = keys[SUPERSEDES].split(", ")
        if not NUMBERS.match(keys[SUPERSEDES]) or len(set(named)) < len(named) \
                or keys["adr"] in named:
            # a1 R2: ADR numbers, each once, none the ADR's own
            raise Malformed(lines_of[SUPERSEDES], "supersedes holds ADR numbers N or N, M, "
                            "each once and none the ADR's own, not %r" % keys[SUPERSEDES])
    return keys, close, lines_of


def _is_date(value):
    if not DATE.match(value):
        return False
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _next_text(lines, start):
    """The index of the first non-blank line at or after `start`, or None."""
    for index in range(start, len(lines)):
        if lines[index].strip():
            return index
    return None


def outside_fences(lines, start=0):
    """Yield the index and text of each line outside a fenced example."""
    fence = None
    for index in range(start, len(lines)):
        line = bare(lines[index])
        marker = CODE_FENCE.match(line)
        if fence is not None:
            if marker and marker[1].startswith(fence) and marker.end() == len(line):
                fence = None
        elif marker and (marker[1][0] == "~" or "`" not in line[marker.end():]):
            fence = marker[1]
        else:
            yield index, line


def section_headings(lines, start=0):
    """Yield (name, index) of each heading outside fenced examples."""
    for index, line in outside_fences(lines, start):
        heading = HEADING.match(line)
        if heading:
            yield heading[1], index


def _sections(lines, start):
    """Section text and spans for the three sections and optional Coverage."""
    first = _next_text(lines, start)
    if first is not None and not HEADING.match(lines[first]):
        raise Malformed(first + 1, "text before `## Context`")
    headings = []
    for name, index in section_headings(lines, start):
        if name not in SECTIONS + (COVERAGE,):
            raise Malformed(index + 1, "%r is not a section of an ADR (%s)"
                            % (name, ", ".join(SECTIONS)))
        if any(seen == name for seen, _ in headings):
            raise Malformed(index + 1, "the section %r is given twice" % name)
        headings.append((name, index))
    names = [name for name, _ in headings]
    for position, want in enumerate(SECTIONS):
        if position < len(names) and names[position] == want:
            continue
        line = headings[position][1] + 1 if position < len(headings) else len(lines)
        if want in names:
            raise Malformed(line, "`## %s` must come before `## %s`" % (want, names[position]))
        raise Malformed(line, "no `## %s` section" % want)
    sections, starts = {}, {}
    for position, (name, index) in enumerate(headings):
        end = headings[position + 1][1] if position + 1 < len(headings) else len(lines)
        sections[name] = "\n".join(lines[index + 1:end]).strip("\n")
        starts[name] = (index + 1, end)
    return sections, starts


def set_aside(text: str) -> str:
    """`text` with its code spans, then its double-quoted text, each one space."""
    return vocab.QUOTED_SPAN.sub(" ", vocab.CODE_SPAN.sub(" ", text))


def digest(text):
    """`sha256:<hex>` of an ADR file's bytes (`text`, str as UTF-8, or bytes) without its
    front matter's `status:` line, that line's newline included (R4), so the status the
    tool rewrites never moves it."""
    data = text.encode("utf-8") if isinstance(text, str) else bytes(text)
    lines = lines_of(data)
    index = _status_index(lines)
    if index is not None:
        del lines[index]
    return "sha256:" + hashlib.sha256(b"".join(lines)).hexdigest()


def with_status(text, status):
    """`text` with its front matter's `status:` line set to `status`, every other byte
    kept; `Malformed` when the front matter holds no such line. s4a R3: `text` is str, or
    bytes decoded as UTF-8, as `digest` takes it; a str is returned."""
    if status not in STATUSES:
        raise ValueError("status %r is not one of %s" % (status, ", ".join(STATUSES)))
    lines = lines_of(text.decode("utf-8") if isinstance(text, bytes) else text)
    index = _status_index(lines)
    if index is None:
        raise Malformed(1, "the front matter holds no `status:` line")
    old = lines[index]
    lines[index] = "status: %s%s" % (status, old[len(old.rstrip("\r\n")):])
    return "".join(lines)


def lines_of(text):
    """`text` (str or bytes) cut after each newline, every byte kept."""
    newline = "\n" if isinstance(text, str) else b"\n"
    parts = text.split(newline)
    return [part + newline for part in parts[:-1]] + ([parts[-1]] if parts[-1] else [])


def bare(line):
    """`line` (str or bytes) without its `\n`, a `\r` before it, and trailing blanks."""
    newline, ret, blanks = ("\n", "\r", BLANKS) if isinstance(line, str) else (
        b"\n", b"\r", BLANKS.encode())
    if line.endswith(newline):
        line = line[:-1]
    if line.endswith(ret):
        line = line[:-1]
    return line.rstrip(blanks)


def _status_index(lines):
    """The index of the front matter's first `status:` line in `lines`, or None: the one
    line `parse` reads the status from, since it refuses a second."""
    fence, key = (FENCE, "status:") if lines and isinstance(lines[0], str) else (b"---",
                                                                                  b"status:")
    if not lines or bare(lines[0]) != fence:
        return None
    for index in range(1, len(lines)):
        if bare(lines[index]) == fence:
            return None
        if lines[index].startswith(key):
            return index
    return None
