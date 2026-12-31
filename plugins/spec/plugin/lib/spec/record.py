"""One spec record: its parser, its digest, its status line and the precision check.

A spec record is a file `spec/NNNN-<slug>.md`: flat `key: value` front matter (`spec`,
`title`, `status`, `area`, `date`, and the optional `source`, `adr` and `proof`), the heading
`# Spec record N: Title`, a `## Statements` section and an optional `## Coverage` section. Each
line of `## Statements` is one operation:

    - N.K sentence                      adds statement N.K
    - N.K sentence (rewords A.B)        adds N.K and removes A.B, the meaning kept
    - N.K sentence (replaces A.B, C.D)  adds N.K and removes A.B and C.D, the meaning changed
    - retires A.B                       removes A.B; `(unbuilt)` closes a line for one never built
    - N.0 text                          a whole statement taken over from another place

The grammar is the ledger tool's operation grammar, copied in behaviour; this module opens no
file of that tool. A line ends at `\\n` and nowhere else: U+2028, U+2029 and U+0085 are text.
Standard library, Python 3.9.
"""

import datetime
import hashlib
import re
from typing import NamedTuple, Optional, TypeVar, Union

from . import vocab

# `imported` is the status of a record `adopt` takes over as a whole statement `N.0`
STATUSES = ("proposed", "accepted", "superseded", "rejected", "imported")
REQUIRED = ("spec", "title", "status", "area", "date")
OPTIONAL = ("source", "adr", "proof")
STATEMENTS = "Statements"
COVERAGE = "Coverage"
SECTIONS = (STATEMENTS, COVERAGE)
TARGETS = ("statements", "context", "preference", "dropped", "?")
KINDS = ("adds", "rewords", "replaces", "retires", "unbuilt")
FENCE = "---"
BOM = "\ufeff"
BLANKS = " \t"
MAX_DIGITS = 9
KEY = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*):(?:[ \t]+(.*))?$")
# a number is read by its form before `int`, so a run of a million digits costs nothing
NUMBER = re.compile(r"^[1-9][0-9]{0,8}\Z")
DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
HEADING = re.compile(r"^## (.*?)\s*$")
CODE_FENCE = re.compile(r"^\s*(```|~~~)")
IDENT = re.compile(r"^([1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\Z")
ADD = re.compile(r"^- ([0-9]+\.[0-9]+) (.+?)(?: \((rewords|replaces) ([^()]+)\))?$")
RETIRE = re.compile(r"^- retires ([^ ()]+)( \(unbuilt\))?$")
WHOLE = re.compile(r"^- ([0-9]+\.0) (.+)$")
# a `(rewords` or `(replaces` parenthetical, any case, left inside a sentence by `ADD`
STRAY = re.compile(r"\((?:rewords|replaces)\b", re.IGNORECASE)
ROW = re.compile(r"^- (\?|context|preference|dropped \(([^)]+)\)|([0-9]+\.[0-9]+)"
                 r"(?: to ([0-9]+\.[0-9]+))?): (.+)$")
PROOFS = ("none",)

# The precision check's patterns. `MUST NOT` and `SHOULD NOT` are one keyword each; `_MUST_`
# counts as `*MUST*` does, underscores in pairs alone; a keyword joined by `-` to a word is none.
PRECISE_KEYWORD = re.compile(r"(?<![\w-])(_*)(MUST\s+NOT|SHOULD\s+NOT|MUST|SHOULD|MAY)\1"
                             r"(?![\w-])")
VERIFIED = re.compile(r"\bverified(?:(?:\s+|-)by\b|\s*:)", re.IGNORECASE)
TEST_SHAPED = re.compile(r"\b(?:Test[A-Z][A-Za-z0-9_]*|test_[A-Za-z0-9_]+)\b")
A_DATE = re.compile(r"\b[0-9]{4}-[0-9]{2}-[0-9]{2}\b")
CODE_SPAN = re.compile(r"`[^`\n]+`")
# a code span as Markdown pairs it: a run of backticks opens it and the next run of the same
# length closes it; a run with no closer is text
MARKDOWN_CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)", re.DOTALL)
# a double-quoted span that opens and closes in order: no word character before its opening
# mark and no blank after it, no blank before its closing mark and no word character after
# it; it may cross one line end and never a blank line
IN_ORDER_QUOTE = re.compile(r'(?<!\w)"(?=[^\s"])[^"\r\n]*(?:(?:\r\n|\r|\n)[^"\r\n]*)?'
                            r'(?<=[^\s"])"(?!\w)')
TYPOGRAPHIC_QUOTE = re.compile("(?<!\\w)“(?=[^\\s“”])[^“”\r\n]*"
                               "(?:(?:\r\n|\r|\n)[^“”\r\n]*)?"
                               "(?<=[^\\s“”])”(?!\\w)")
ENDS = (".", "?", "!")


class Malformed(ValueError):
    """A record's text that breaks the grammar: `line` is 1-based, `path` set by a reader."""

    def __init__(self, line, message, path=None):
        self.line, self.message, self.path = line, message, path
        super().__init__("%s:%d: %s" % (path, line, message) if path
                         else "line %d: %s" % (line, message))

    def at(self, path):
        """The same fault, naming `path`."""
        return Malformed(self.line, self.message, path)


# kind: one of KINDS; adds: the id added, or None; removes: the ids removed, in line order;
# sentence: the added statement's text, or None; line: 1-based.
class Operation(NamedTuple):
    kind: str
    adds: Optional[str]
    removes: tuple[str, ...]
    sentence: Optional[str]
    line: int


# target as written; kind: one of TARGETS; statements: the ids a range names, in order;
# reason: a `dropped` row's, else None; text: every byte after `: `; line: 1-based.
class Row(NamedTuple):
    target: str
    kind: str
    statements: tuple[str, ...]
    reason: Optional[str]
    text: str
    line: int


class Record:
    """A parsed spec record: `keys` in file order, `sections` {name: text}, `operations` and
    `coverage` rows in order; `number`, `title`, `status`, `area`, `date`, `source` (None
    where absent), `adr` (an int or None) and `proof` ("none" or None)."""

    def __init__(self, keys, sections, operations, coverage=()):
        self.keys = keys
        self.sections = sections
        self.operations = tuple(operations)
        self.coverage = tuple(coverage)
        self.number = int(keys["spec"])
        self.title, self.status = keys["title"], keys["status"]
        self.area, self.date = keys["area"], keys["date"]
        self.source = keys.get("source")
        self.adr = int(keys["adr"]) if "adr" in keys else None
        self.proof = keys.get("proof")

    @property
    def adds(self):
        """`{id: sentence}` of the statements this record adds, in line order."""
        return {op.adds: op.sentence for op in self.operations if op.adds}

    @property
    def removes(self):
        """`{id: (kind, adding_id_or_None)}` of the statements this record removes."""
        return {old: (op.kind, op.adds) for op in self.operations for old in op.removes}

    def __repr__(self):
        return "Record(%d, %r)" % (self.number, self.title)


def parse(text: str) -> Record:
    """The `Record` of one file's `text`, or `Malformed` naming the first line at fault. A
    line ends at `\\n`, a `\\r` before it belonging to the ending; a byte-order mark at the
    start is malformed at line 1."""
    if text.startswith(BOM):
        raise Malformed(1, "the file starts with a UTF-8 byte-order mark, and a spec record "
                        "holds none")
    lines = [bare(line) for line in split_lines(text)]
    keys, body, _lines_of = _front_matter(lines)
    expected = "# Spec record %s: %s" % (keys["spec"], keys["title"])
    at = _next_text(lines, body)
    if at is None or lines[at].rstrip() != expected:
        raise Malformed(at + 1 if at is not None else len(lines),
                        "the heading must read %r, as the front matter says" % expected)
    sections, starts = _sections(lines, at + 1)
    operations = _operations(int(keys["spec"]), lines, starts[STATEMENTS])
    coverage = _coverage(lines, starts[COVERAGE]) if COVERAGE in starts else ()
    return Record(keys, sections, operations, coverage)


def front_keys(text: str) -> dict[str, str]:
    """The front matter's keys of `text` as `parse` reads them, or `Malformed`."""
    return _front_matter([bare(line) for line in split_lines(text)])[0]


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
        if key not in REQUIRED + OPTIONAL:
            raise Malformed(index + 1, "the key %r is not one of %s"
                            % (key, ", ".join(REQUIRED + OPTIONAL)))
        keys[key], lines_of[key] = value, index + 1
    else:
        raise Malformed(len(lines), "the front matter has no closing `---` line")
    close = index + 1
    for key in REQUIRED:
        if not keys.get(key):
            raise Malformed(lines_of.get(key, close), "the front matter needs %r" % key)
    if not NUMBER.match(keys["spec"]):
        raise Malformed(lines_of["spec"], "spec must be a number from 1 of at most %d digits, "
                        "not %r" % (MAX_DIGITS, keys["spec"][:40]))
    if keys["status"] not in STATUSES:
        raise Malformed(lines_of["status"], "status %r is not one of %s"
                        % (keys["status"], ", ".join(STATUSES)))
    if not is_date(keys["date"]):
        raise Malformed(lines_of["date"], "date %r is not a calendar date YYYY-MM-DD"
                        % keys["date"])
    if "adr" in keys and not NUMBER.match(keys["adr"]):
        raise Malformed(lines_of["adr"], "adr must be a number from 1 of at most %d digits, "
                        "not %r" % (MAX_DIGITS, keys["adr"][:40]))
    if "proof" in keys and keys["proof"] not in PROOFS:
        raise Malformed(lines_of["proof"], "proof holds none, or the key is absent, not %r"
                        % keys["proof"])
    if "source" in keys and not keys["source"]:
        raise Malformed(lines_of["source"], "source names who accepted, or the key is absent")
    return keys, close, lines_of


def is_date(value: object) -> bool:
    if not isinstance(value, str) or not DATE.match(value):
        return False
    try:
        datetime.date(int(value[:4]), int(value[5:7]), int(value[8:]))
    except ValueError:
        return False
    return True


def _next_text(lines, start):
    """The index of the first non-blank line at or after `start`, or None."""
    for index in range(start, len(lines)):
        if lines[index].strip():
            return index
    return None


def _sections(lines, start):
    """({name: text}, {name: (index of its first content line, end)}) of `## Statements`
    and, after it, an optional `## Coverage`; a heading inside a code fence is text."""
    headings, fenced = [], False
    for index in range(start, len(lines)):
        if CODE_FENCE.match(lines[index]):
            fenced = not fenced
        match = None if fenced else HEADING.match(lines[index])
        if match:
            name = match.group(1)
            if name not in SECTIONS:
                raise Malformed(index + 1, "%r is not a section of a spec record (%s)"
                                % (name, ", ".join(SECTIONS)))
            if any(seen == name for seen, _ in headings):
                raise Malformed(index + 1, "the section %r is given twice" % name)
            if name == COVERAGE and not headings:
                raise Malformed(index + 1, "`## %s` must come before `## %s`"
                                % (STATEMENTS, COVERAGE))
            headings.append((name, index))
        elif not headings and lines[index].strip():
            raise Malformed(index + 1, "text before `## %s`" % STATEMENTS)
    if not headings:
        raise Malformed(len(lines), "no `## %s` section" % STATEMENTS)
    sections, starts = {}, {}
    for position, (name, index) in enumerate(headings):
        end = headings[position + 1][1] if position + 1 < len(headings) else len(lines)
        sections[name] = "\n".join(lines[index + 1:end]).strip("\n")
        starts[name] = (index + 1, end)
    return sections, starts


def _coverage(lines, span):
    """The rows of `## Coverage`, its lines `span` = (first, end) indexes."""
    rows = []
    for index in range(*span):
        raw = lines[index]
        if not raw.strip():
            continue
        match = ROW.match(raw)
        statements = ()
        if match and match.group(3) and not match.group(4):
            statements = (match.group(3),) if IDENT.match(match.group(3)) else ()
        elif match and match.group(3):
            first, last = IDENT.match(match.group(3)), IDENT.match(match.group(4))
            if first and last and first.group(1) == last.group(1):
                # each statement is a line, so a range ends at most at the count of lines;
                # the length test keeps `int` off a long run of digits
                low, high = first.group(2), last.group(2)
                if len(high) > len(str(len(lines))) or int(high) > len(lines):
                    if len(high) > len(low) or (len(high) == len(low) and high > low):
                        raise Malformed(index + 1, "the coverage row's range %s names more "
                                        "statements than the file's %d lines can hold"
                                        % (match.group(1), len(lines)))
                elif len(high) > len(low) or (len(high) == len(low) and high > low):
                    statements = tuple("%s.%d" % (first.group(1), k)
                                       for k in range(int(low), int(high) + 1))
        if not match or (match.group(3) and not statements) or (
                match.group(2) is not None and not match.group(2).strip(BLANKS)):
            raise Malformed(index + 1, "not a coverage row: `- <target>: <text>`, the target "
                            "N.K, N.K to N.M with M above K, context, preference, "
                            "dropped (<reason>) or ?")
        target = match.group(1)
        kind = "statements" if statements else "dropped" if match.group(2) else target
        rows.append(Row(target, kind, statements, match.group(2), match.group(5), index + 1))
    return rows


def _ident(raw, line, number=None):
    """`raw` as an id `N.K`; an added one (`number` given) must be `number.K`."""
    match = IDENT.match(raw.strip())
    if not match:
        raise Malformed(line, "%r is not a statement id N.K of at most %d digits a part"
                        % (raw.strip()[:40], MAX_DIGITS))
    if number is not None and match.group(1) != str(number):
        raise Malformed(line, "statement %s is not spec record %d's: a record adds %d.K only"
                        % (raw[:40], number, number))
    return match.group(0)


def _operations(number, lines, span):
    """The operations of `## Statements`, its lines `span` = (first, end) indexes."""
    found, added, removed = [], set(), set()
    for index in range(*span):
        raw = lines[index].rstrip()
        if not raw.strip():
            continue
        line = index + 1
        retire, add, whole = RETIRE.match(raw), ADD.match(raw), WHOLE.match(raw)
        if whole and not retire:
            # no parenthetical is read from a whole statement's text
            ident = _ident(whole.group(1), line, number)
            op = Operation("adds", ident, (), whole.group(2), line)
            added.add(ident)
        elif retire:
            kind = "unbuilt" if retire.group(2) else "retires"
            op = Operation(kind, None, (_ident(retire.group(1), line),), None, line)
        elif add:
            ident, sentence, kind, olds = add.groups()
            ident = _ident(ident, line, number)
            if STRAY.search(sentence):
                raise Malformed(line, "a `(rewords A.B)` or `(replaces A.B)` parenthetical "
                                "is lower case, closes the line after a sentence, and is "
                                "given once")
            if ident in added:
                raise Malformed(line, "statement %s is added twice" % ident)
            added.add(ident)
            removes = tuple(_ident(old, line) for old in olds.split(",")) if olds else ()
            op = Operation(kind or "adds", ident, removes, sentence, line)
        else:
            raise Malformed(line, "not an operation: `- N.K sentence`, with `(rewords A.B)` "
                            "or `(replaces A.B)` at its end, or `- retires A.B`, with "
                            "`(unbuilt)` at its end")
        for old in op.removes:
            if old in removed:
                raise Malformed(line, "statement %s is removed twice" % old)
            removed.add(old)
        found.append(op)
    if any(op.adds and op.adds.endswith(".0") for op in found) and len(found) > 1:
        raise Malformed(span[0] + 1, "a spec record that adds %d.0 adds no other statement "
                        "and removes none" % number)
    return found


def in_order_aside(text):
    """`text` with each code span as Markdown pairs it, then each double-quoted span that
    opens and closes in order, straight or typographic, one space."""
    bare = IN_ORDER_QUOTE.sub(" ", MARKDOWN_CODE_SPAN.sub(" ", text))
    return TYPOGRAPHIC_QUOTE.sub(" ", bare)


def sentences(paragraph):
    """`paragraph`'s sentences in order, its blank runs one space: each is cut after a word
    that ends in `.`, `?` or `!`, and the words after the last cut are one more."""
    found, current = [], []
    for word in paragraph.split():
        current.append(word)
        if word.endswith(ENDS):
            found.append(" ".join(current))
            current = []
    if current:
        found.append(" ".join(current))
    return found


def precise(sentence, rules=None):
    """(refusals, warnings) of one statement's `sentence`. Code spans and double-quoted text
    are set aside first, each that opens and closes in order; `rules` is the refusing half of
    `vocab.vocabulary`'s answer, and each retired term it matches is one refusal. `parse`
    never runs it: a draft may be imprecise."""
    bare = in_order_aside(sentence)
    refusals, warnings = [], []
    keywords = [" ".join(match.group(2).split()) for match in PRECISE_KEYWORD.finditer(bare)]
    if not keywords:
        refusals.append("no RFC 2119 keyword (MUST, MUST NOT, SHOULD, SHOULD NOT or MAY, "
                        "in capitals)")
    elif len(keywords) > 1:
        refusals.append("%d RFC 2119 keywords (%s), where one is allowed"
                        % (len(keywords), ", ".join(keywords)))
    if VERIFIED.search(bare):
        refusals.append("a `verified by` clause: the test names its statement, not the "
                        "reverse")
    refusals.extend("the retired term %r (%s)" % (term, fix)
                    for term, fix in vocab.retired(bare, rules or ()))
    if not CODE_SPAN.search(sentence):
        warnings.append("no code span naming an identifier")
    for date in A_DATE.findall(bare):
        warnings.append("the date %s: a statement says what holds, not when" % date)
    for name in sorted(set(TEST_SHAPED.findall(sentence))):
        warnings.append("%s is shaped like a test name" % name)
    count = len(sentences(sentence))
    if count > 1:
        warnings.append("%d sentences, where a statement is one" % count)
    return refusals, warnings


def ident_key(ident):
    """A statement id `N.K` as numbers, for ordering."""
    return tuple(int(part) for part in ident.split("."))


def digest(text: Union[str, bytes]) -> str:
    """`sha256:<hex>` of a record file's bytes (`text`, str as UTF-8, or bytes) without its
    front matter's `status:` line, that line's newline included, so the status the tool
    rewrites never moves it."""
    data = text.encode("utf-8") if isinstance(text, str) else bytes(text)
    lines = split_lines(data)
    index = _status_index(lines)
    if index is not None:
        del lines[index]
    return "sha256:" + hashlib.sha256(b"".join(lines)).hexdigest()


def with_status(text: Union[str, bytes], status: str) -> str:
    """`text` (str, or bytes as UTF-8) with its front matter's `status:` line set to
    `status`, every other byte kept; `Malformed` where it holds no such line."""
    if status not in STATUSES:
        raise ValueError("status %r is not one of %s" % (status, ", ".join(STATUSES)))
    lines = split_lines(text.decode("utf-8") if isinstance(text, bytes) else text)
    index = _status_index(lines)
    if index is None:
        raise Malformed(1, "the front matter holds no `status:` line")
    old = lines[index]
    lines[index] = "status: %s%s" % (status, old[len(old.rstrip("\r\n")):])
    return "".join(lines)


Text = TypeVar("Text", str, bytes)


def split_lines(text: Text) -> list[Text]:
    """`text` (str or bytes) cut after each newline, every byte kept."""
    newline = "\n" if isinstance(text, str) else b"\n"
    parts = text.split(newline)
    return [part + newline for part in parts[:-1]] + ([parts[-1]] if parts[-1] else [])


def bare(line: Text) -> Text:
    """`line` (str or bytes) without its `\\n`, a `\\r` before it, and trailing blanks."""
    newline, ret, blanks = ("\n", "\r", BLANKS) if isinstance(line, str) else (
        b"\n", b"\r", BLANKS.encode())
    if line.endswith(newline):
        line = line[:-1]
    if line.endswith(ret):
        line = line[:-1]
    return line.rstrip(blanks)


def _status_index(lines):
    """The index of the front matter's first `status:` line in `lines`, or None."""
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
