"""Read archived ledgers and retain their physical line numbers for the CLI."""

import os
import re

from . import questions
from .common import Refusal
from .ledger import HEADING, NAME as LEDGER_NAME, display, parse as parse_ledger

ARCHIVE = "archive"
ANSWERED = "answered.md"
# N6: `N.K` and then a blank, `.` or `:` (but `.` and a digit) or the line's end
SHAPED = re.compile(r"^([0-9]+\.[0-9]+)(?=\s|$|:|\.(?![0-9]))")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
# N5: a numbered line of the legacy text
NUMBERED = re.compile(r"^([0-9]+)\. ")


def shaped_at(lines):
    """R4 and N6: {index: N.K} of each heading of `lines` shaped like one, outside a code
    fence, in order; d66 R6: `format2`'s readers of the legacy text share it."""
    said, inner = {}, fenced(lines)
    for i, line in enumerate(lines):
        if i in inner:
            continue
        head = HEADING.match(line.rstrip())
        found = SHAPED.match(head.group(2)) if head else None
        if found:
            said[i] = found.group(1)
    return said


def file_lines(path, verb=None):
    """r1 B1: (text, lines, on) of `path`: its text as `read_text` gives it, CRLF and a bare
    CR made LF; its lines split at LF alone, as `find --log` counts them, a trailing CR
    aside; and for each line `str.splitlines` gives of that text, the 0-based index of the
    file's line it lies on. A named verb refuses malformed UTF-8."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read().decode("utf-8")
    except OSError:
        return None
    except UnicodeDecodeError as exc:
        if verb is not None:
            shown = os.path.join(os.path.basename(os.path.dirname(os.path.dirname(path))),
                                 ARCHIVE, os.path.basename(path))
            raise Refusal("%s: %s: not UTF-8 (%s)" % (verb, shown, exc)) from exc
        return None
    pieces, on = raw.split("\n"), []
    for i, piece in enumerate(pieces):
        last = i == len(pieces) - 1
        if not last and piece.endswith("\r"):
            piece = piece[:-1]  # a CRLF's CR, which a text-mode read drops
        piece = piece.replace("\r", "\n")  # a bare CR, which a text-mode read makes LF
        on += [i] * len(piece.splitlines() if last else (piece + "\n").splitlines())
    return (raw.replace("\r\n", "\n").replace("\r", "\n"),
            [piece.rstrip("\r") for piece in pieces], on)


def archived_ledger(folder, verb=None):
    """d66: (path, Ledger, lines, on) of the format-1 ledger in `archive/`, as
    `ledger.parse` reads it, and its lines as `file_lines` gives them; None where the file
    is missing or unreadable, which the lint reports."""
    found = os.path.join(folder, ARCHIVE, LEDGER_NAME)
    read = file_lines(found, verb)
    if read is None:
        return None
    text, lines, on = read
    return found, parse_ledger(text, display(found)), lines, on


def snapshot(folder: str, verb: str):
    """Read both files in diagnostic order once for a numbered lookup."""
    archived = archived_ledger(folder, verb)
    answered = os.path.join(folder, ARCHIVE, ANSWERED)
    return archived, answered, file_lines(answered, verb)


def archive_lines(snapshot, number):
    """d66 R1: [(path, line, where, text)] of each place the archive holds `number`: the
    archived ledger's numbered lines above its legacy marker, `where` their section; its
    lines below the marker that start `N. `, `legacy`; and the lines of `answered.md` that
    start `- N. `, `Answered`. r1 B1: each line and text is the file's, split at LF alone,
    as `find --log` prints it."""
    found = []
    archived, answered, read = snapshot
    if archived is not None:
        name, parsed, lines, on = archived
        for entry in parsed.entries:
            if entry.number == number:
                where_ = entry.section or HEADING.match(entry.heads[0]).group(2)
                at = on[entry.line - 1]
                found.append((name, at + 1, where_, lines[at]))
        marker, below = parsed.legacy or (0, [])
        inner = fenced(below)
        for i, line in enumerate(below):
            # s4f1 R5: a line inside a code fence, or numbered `07. `, is not entry 7
            numbered = None if i in inner else NUMBERED.match(line)
            at = on[marker + i]
            if numbered and numbered.group(1) == str(number) and \
                    (name, at + 1, "legacy", lines[at]) not in found:
                found.append((name, at + 1, "legacy", lines[at]))
    for line_number, line in enumerate(read[1] if read is not None else [], 1):
        numbered = questions.ANSWERED_LINE.match(line)
        if numbered and int(numbered.group(1)) == number:
            found.append((answered, line_number, "Answered", line))
    return found


def legacy_of(archived):
    """d66 R3, R4: (Ledger, {index: N.K}, on) of the archived ledger, the headings of its
    legacy text shaped like `N.K`, as d64's `shaped_at` finds them, and `on` as
    `file_lines` gives it; None where the archive holds no legacy text."""
    if archived is None or archived[1].legacy is None:
        return None
    return archived[1], shaped_at(archived[1].legacy[1]), archived[3]


def fenced(lines):
    """s4f1 R5: the indexes of `lines` inside a code fence, its fence lines included; a
    fence left open runs to the end. The fence is d64's `FENCE`, as `shaped_at`
    reads it."""
    inner, fence = set(), None
    for i, line in enumerate(lines):
        opens = FENCE.match(line)
        if fence is not None:
            inner.add(i)
            if opens and opens.group(1)[0] == fence[0] and len(opens.group(1)) >= len(fence):
                fence = None
        elif opens:
            inner.add(i)
            fence = opens.group(1)
    return inner
