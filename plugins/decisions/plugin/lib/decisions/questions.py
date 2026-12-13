"""The OPEN-QUESTIONS.md beside a ledger: its open question blocks, the lines
under `## Decided without asking` and `## Answered`, and each departure from
the shape `new` writes (the lint's L3, design d18 section 2).

    # Decisions for the owner ...    the first H1
    ## N. Title                      a block: its base line, the four bold labels in order, 2 to 4
                                     options under the third, the first alone
                                     marked ` (Recommended)`, a **Your answer:** line
    ## Decided without asking        an optional paragraph, then `- ` bullets
    ## Answered                      an optional paragraph, then bullets
                                     `- N. Title: LABEL (YYYY-MM-DD; source)`

At most five blocks are open, and no two share a number or, within one block,
an option label ignoring case. Front matter between `---` lines is skipped as
the ledger's parser skips it, and a `## ` line inside a code fence is text. A
`## Decided without asking` heading may carry trailing text. The text helpers
return the file with a block replaced or removed, or an Answered line added.

A block's base line (d41), `<!-- decisions: base D D ... -->`, its own paragraph under
the heading, holds one D per non-blank line from the heading to the line above
**Your answer:**, in order: the first 8 hex digits of the sha256 of the line, its runs
of whitespace one space. `new` and `ask` write it, so a line whose digest it lacks was
typed since. A block has a base only when exactly one line above its answer line has
that exact shape (d42): with none, or with two or more, it has none, each such line
stays in its text as any line does, and every line of it is the owner's. A second
base line in a block is a problem; a block with none is not. A block whose render `ask`
kept holds one D more at its end, its mark (s4e R1): the first 8 hex digits of the sha256
of the render's tag and the block's text as the file holds it, byte for byte, its base
line alone left out (r1 B2), so a whitespace-only edit changes it. The tag is what
decides a render besides the text (`selector.render_tag`). While its other Ds are its
text's and its mark is the text's under the tag of this run, `ask` renders it no more.
A base line that ends in MARK, the mark before s4e (ux16 R2), renders once more.
"""

import collections
import hashlib
import re

from . import ledger

__all__ = ["Block", "Questions", "parse", "replace_block", "remove_block", "add_answered",
           "option_label", "is_decided", "digest", "digests", "stamped", "MARK", "mark_of", "source", "is_rendered", "BASE", "HEAD", "DECIDED", "ANSWERED", "ANSWER", "LABELS",
           "RECOMMENDED", "OPEN_CAP", "OPTIONS_MIN", "OPTIONS_MAX", "TAIL", "ANSWERED_LINE", "NAME"]

NAME = "OPEN-QUESTIONS.md"
HEAD = "# Decisions for the owner"
DECIDED = "## Decided without asking"
ANSWERED = "## Answered"
ANSWER = "**Your answer:**"
# The four bold labels of a block, in order; the third holds the options.
LABELS = ("Where things stand.", "The choice.", "What each answer sets in motion.",
          "Recommendation.")
RECOMMENDED = " (Recommended)"
# The optional fifth bold paragraph, the one `new --report` writes: a part of the
# block, in no `parts` (d30 ruling 5).
REPORT = "Report."
# AskUserQuestion takes 2 to 4 options (design d18 section 1.1); entry 1 of the
# cross-repo ledger asks once per session in one batch, so at most five are open.
OPTIONS_MIN, OPTIONS_MAX, OPEN_CAP = 2, 4, 5

QUESTION = re.compile(r"^## (\d+)\.\s+(.*?)\s*$")
OPTION = re.compile(r"^- \*\*(.+?)\.\*\*(?:\s+(.*?))?\s*$")
LISTED = re.compile(r"^(\d+[.)]|[*+])\s")
ANSWERED_LINE = re.compile(r"^- (\d+)\.\s")
# A tail names a source after its date: a `;` or a `,`, then text (L1, L3). A
# clock time may follow the date (`2026-09-25 ~16:15; source`), and `and` may join
# a second date (`2026-09-22 and 2026-09-23; source`, d-n3's probe of the real
# ledgers). `amended DATE`, in any case, names no source (d-n3 item 9), but a
# source may follow it (`2026-09-28; amended 2026-09-29; the owner's word`).
STAMP = r"\d{4}-\d{2}-\d{2}(?:\s+~?\d{1,2}:\d{2})?"
AMENDED = r"(?i:amended)\b"
# d31: form T2's combined clause, `amended once, DATE` or `amended K times, DATE to
# DATE`, names no source either; it sits before every `amended DATE`.
COMBINED = r"%s\s+(?:once|\d+\s+times),\s*%s(?:\s+to\s+%s)?" % (AMENDED, STAMP, STAMP)
TAIL = re.compile(r"%s(?:\s+and\s+%s)*[;,]\s*(?:%s\s*[;,]\s*)?(?:%s\s+%s\s*[;,]\s*)*(?!%s)\S"
                  % (STAMP, STAMP, COMBINED, AMENDED, STAMP, AMENDED))
# A fence opens and closes a code block, whose `## ` lines are text (d-n3 item 10).
FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
# d41: a block's base line, read in its exact shape above the answer line
BASE = re.compile(r"^<!-- decisions: base((?: [0-9a-f]{8})+) -->$")

# number, title; start: the heading's index, 0-based; stop: the next `## `
# heading's index or the line count; text: the block without trailing blanks;
# labels: the bold labels in the order found; options: (label, marked, effect);
# parts: each label's paragraph on one line; answer: the owner's typed text, the rest
# of the **Your answer:** line and every non-blank line after it to the block's end,
# joined by one space (d28), or None when the line is absent; stray: every other
# non-blank line above that line, in order, which no part takes: a part is a label's
# or the **Report.** bold line and the lines under it to a blank, or an option line
# under the third label (d30 ruling 5); base: the digests of its base line, a tuple, or
# None when it holds none or more than one (d41, d42 ruling 2). The one base line is no
# part, no stray line and no typed text, and `text` leaves it out with the blank lines
# after it; with none or more than one, a line of that shape is a line like any other.
Block = collections.namedtuple("Block",
                               "number title start stop text labels options parts answer "
                               "stray base raw", defaults=("",))
# raw (s4e r1 B2): the block's lines from its heading to its last non-blank one as the file
# holds them, its base line alone left out; the text its mark is of
# decided, answered: (1-based line, text) per non-blank line; problems: (line, message).
Questions = collections.namedtuple("Questions", "blocks decided answered problems")


def option_label(label):
    """`label` without its ` (Recommended)` marker."""
    return label[:-len(RECOMMENDED)] if label.endswith(RECOMMENDED) else label


def is_decided(line):
    """True when `line` opens with the `## Decided without asking` heading, so
    trailing text is allowed (d-n3 item 3)."""
    return line.startswith(DECIDED)


def body_start(lines):
    """(the index of the first line after the front matter, whether it closes): the
    front matter is skipped as `ledger.parse` skips it, an unclosed one to the end."""
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                return i + 1, True
        return len(lines), False
    return 0, True


def closing(lines, i, mark):
    """The index of the fence that closes the one at `i`: its own character, at
    least as long (d-n3 fix round); None when none does."""
    for j in range(i + 1, len(lines)):
        found = FENCE.match(lines[j])
        if found and found.group(1)[0] == mark[0] and len(found.group(1)) >= len(mark):
            return j
    return None


def headings(lines, start=0):
    """(the index of each `## ` line from `start` outside a closed code fence, the
    index of the first fence never closed or None). A fence never closed is text,
    so it hides none of the lines after it."""
    found, unclosed, i = [], None, start
    while i < len(lines):
        opened = FENCE.match(lines[i])
        if opened:
            close = closing(lines, i, opened.group(1))
            if close is not None:
                i = close + 1
                continue
            unclosed = i if unclosed is None else unclosed
        elif lines[i].startswith("## "):
            found.append(i)
        i += 1
    return found, unclosed


def digest(line):
    """A line's D in a base line: the first 8 hex digits of its sha256, its runs of
    whitespace one space (d41 ruling 1)."""
    return hashlib.sha256(" ".join(line.split()).encode("utf-8")).hexdigest()[:8]


# ux16 R2: the base line's last D after a render `ask` kept, before s4e R1's mark.
MARK = digest("<!-- decisions: rendered -->")


def digests(text):
    """The digests of block text `text`: one per non-blank line from its heading to the
    line above its **Your answer:** line, a base line left out, in order."""
    found = []
    for line in text.splitlines():
        line = line.rstrip()
        if line.startswith(ANSWER):
            break
        if line.strip() and not BASE.match(line):
            found.append(digest(line))
    return tuple(found)


def source(text):
    """Block text `text` as the file holds it, each line byte for byte, its base lines alone
    left out, one newline between lines and none at its end (s4e r1 B2)."""
    return "\n".join(line for line in text.splitlines() if not BASE.match(line.rstrip()))


def mark_of(text, tag):
    """The mark of block text `text` rendered under `tag`: the first 8 hex digits of the
    sha256 of the tag and `source(text)`, byte for byte (s4e R1)."""
    return hashlib.sha256(("%s\n%s\n%s" % (MARK, tag, source(text))).encode("utf-8")) \
        .hexdigest()[:8]


def is_rendered(block, tag=None):
    """True when `block`'s base line is its text's digests then its mark under `tag`: its
    render was kept and no byte of it has changed since (ux16 R2, s4e R1). With `tag`
    None, True when its base line holds one D after its text's digests, a mark under any
    tag."""
    found = digests(block.text)
    if tag is None:
        return block.base is not None and block.base[:-1] == found and \
            len(block.base) == len(found) + 1
    return block.base == found + (mark_of(block.raw, tag),)


def stamped(text, tag=None):
    """Block text `text` with its base line, its own paragraph under the heading, its mark
    under `tag` at its end unless `tag` is None; a base line it held goes."""
    lines = text.rstrip("\n").splitlines()
    rest = [line for line in lines[1:] if not BASE.match(line.rstrip())]
    while rest and not rest[0].strip():
        rest.pop(0)

    def written(marks):
        base = "<!-- decisions: base %s -->" % " ".join(digests(text) + marks)
        return "\n".join(lines[:1] + ["", base] + ([""] + rest if rest else []))
    # r1 B2: the mark is of the block as written here, which `source` reads past the base
    return written(() if tag is None else (mark_of(written(()), tag),))


def base_rows(lines, start, stop):
    """The indices of the base lines of the block from `start` to `stop`: each line of
    the exact shape above its **Your answer:** line."""
    rows = []
    for i in range(start + 1, stop):
        line = lines[i].rstrip()
        if line.startswith(ANSWER):
            break
        if BASE.match(line):
            rows.append(i)
    return rows


def make_block(number, title, start, stop, lines):
    bases = base_rows(lines, start, stop)
    # d42 ruling 2: the base line is the block's only when it is the one line of its shape
    bases = bases if len(bases) == 1 else []
    body = [i for i in range(start + 1, stop) if lines[i].strip() and i not in bases]
    end = body[-1] + 1 if body else start + 1
    labels, options, parts, answer, current, third = [], [], {}, None, None, False
    typed, stray, report = [], [], False
    for i in range(start + 1, stop):
        line = lines[i].rstrip()
        if i in bases:
            continue
        if not line.strip():
            current, report = None, False
            continue
        loose = answer is None
        if not loose:
            typed.append(line.strip())
        label = next((l for l in LABELS if line.startswith("**%s**" % l)), None)
        if label:
            labels.append(label)
            third, current, report = label == LABELS[2], label, False
            parts[label] = line[len(label) + 4:].strip()
            continue
        if line.startswith(ANSWER) and answer is None:
            answer, third, current = line[len(ANSWER):].strip(), False, None
            typed.append(answer)
            continue
        if line.startswith("**"):
            third, current = False, None
            report = line.startswith("**%s**" % REPORT)
            if loose and not report:
                stray.append(line.strip())
            continue
        option = OPTION.match(line)
        if third and option:
            marked = option.group(1).endswith(RECOMMENDED)
            options.append((option_label(option.group(1)), marked, option.group(2) or ""))
            current = None
        elif current:
            parts[current] = (parts[current] + " " + line.strip()).strip()
        elif loose and not report:
            stray.append(line.strip())
    if answer is not None:
        answer = " ".join(" ".join(typed).split())
    kept, after_base = [], False
    for i in range(start, end):
        if i in bases:
            after_base = True
        elif not (after_base and not lines[i].strip()):
            after_base = False
            kept.append(lines[i].rstrip())
    base = tuple(BASE.match(lines[bases[0]].rstrip()).group(1).split()) if bases else None
    return Block(number, title, start, stop, "\n".join(kept), labels, options, parts, answer,
                 tuple(stray), base, "\n".join(lines[i] for i in range(start, end)
                                               if i not in bases))


def check_list(rows, name, problems, tail):
    """An optional paragraph, then `- ` bullets (and their indented lines) only."""
    bullets = False
    for n, line in rows:
        if line.startswith("- "):
            bullets = True
            if tail and not TAIL.search(ledger.final_parenthetical(line) or ""):
                problems.append((n, "a line under `%s` ends in `(YYYY-MM-DD; source)`" % name))
        elif LISTED.match(line) or (bullets and not line.startswith(" ")):
            problems.append((n, "a line under `%s` that is not a `- ` bullet" % name))


def parse(text):
    """The Questions of `text`."""
    lines = text.splitlines()
    start, closed = body_start(lines)
    heads, unclosed = headings(lines, start)
    heads.append(len(lines))
    h1 = next((i for i in range(start, len(lines)) if lines[i].startswith("# ")), None)
    problems = [] if closed else [(1, "the front matter has no closing `---`")]
    if unclosed is not None:
        problems.append((unclosed + 1, "a code fence that is never closed"))
    if h1 is None or not lines[h1].startswith(HEAD):
        problems.append((1 if h1 is None else h1 + 1, "the first H1 does not start with `%s`"
                         % HEAD))
    blocks, decided, answered = [], [], []
    # n268: a number's length is compared before it is converted, by migrate's bound: the
    # most digits a number of the ledger holds; e2 R3: read from migrate, not copied
    from .migrate import MAX_DIGITS as most  # migrate imports this module
    for start, stop in zip(heads, heads[1:]):
        head = lines[start].rstrip()
        rows = [(i + 1, lines[i].rstrip()) for i in range(start + 1, stop) if lines[i].strip()]
        found = QUESTION.match(head)
        if found and len(found.group(1)) > most:
            problems.append((start + 1, "a question heading's number has %d digits, more than "
                             "the %d a number of the ledger can hold"
                             % (len(found.group(1)), most)))
        elif found:
            blocks.append(make_block(int(found.group(1)), found.group(2), start, stop, lines))
        elif is_decided(head):
            decided += rows
        elif head == ANSWERED:
            answered += rows
    numbered = set()
    for block in blocks:
        n, where = block.start + 1, "question %d" % block.number
        if block.number in numbered:
            problems.append((n, "%s: a second block numbered %d" % (where, block.number)))
        numbered.add(block.number)
        if block.labels != list(LABELS):
            problems.append((n, "%s: the four labels in order: %s" % (where, ", ".join(
                "**%s**" % l for l in LABELS))))
        if not OPTIONS_MIN <= len(block.options) <= OPTIONS_MAX:
            problems.append((n, "%s: %d options under the third label; 2 to 4 are asked"
                             % (where, len(block.options))))
        elif [m for _l, m, _e in block.options] != [True] + [False] * (len(block.options) - 1):
            problems.append((n, "%s: the first option alone is marked (Recommended)" % where))
        labels = set()
        for label, _marked, _effect in block.options:
            if label.lower() in labels:
                problems.append((n, "%s: two options share the label `%s`, ignoring case"
                                 % (where, label)))
            labels.add(label.lower())
        if block.answer is None:
            problems.append((n, "%s: no `%s` line" % (where, ANSWER)))
        if len(base_rows(lines, block.start, block.stop)) > 1:
            problems.append((n, "%s: a second base line `<!-- decisions: base ... -->`; a "
                             "block holds one" % where))
    if len(blocks) > OPEN_CAP:
        problems.append((blocks[OPEN_CAP].start + 1, "%d questions open; the cap is %d"
                         % (len(blocks), OPEN_CAP)))
    check_list(decided, DECIDED[3:], problems, False)
    check_list(answered, ANSWERED[3:], problems, True)
    problems.sort()
    return Questions(blocks, decided, answered, problems)


def replace_block(text, block, written):
    """`text` with `block` replaced by `written`, the lines after it kept."""
    lines = text.splitlines(keepends=True)
    after = "".join(lines[block.stop:])
    return "".join(lines[:block.start]) + written.rstrip("\n") + "\n" + (
        "\n" + after if after.strip() else "")


def remove_block(text, block):
    """`text` without `block` and the blank lines after it."""
    lines = text.splitlines(keepends=True)
    return ("".join(lines[:block.start]) + "".join(lines[block.stop:])).rstrip("\n") + "\n"


def add_answered(text, line):
    """`text` with `line` last under `## Answered`, the section made at the end."""
    lines = text.splitlines(keepends=True)
    at = next((i for i, l in enumerate(lines) if l.rstrip() == ANSWERED), None)
    if at is None:
        return text.rstrip("\n") + "\n\n%s\n\n%s\n" % (ANSWERED, line)
    stop = next((i for i in range(at + 1, len(lines)) if lines[i].startswith("## ")),
                len(lines))
    last = max(i for i in range(at, stop) if lines[i].strip())
    if not lines[last].endswith("\n"):
        lines[last] += "\n"
    gap = [] if last > at else ["\n"]
    return "".join(lines[:last + 1] + gap + [line + "\n"] + lines[last + 1:])
