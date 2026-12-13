"""d64 (design/packets/d64-migrate-plan.md): `migrate --plan [N]`, what an import of a
format-1 ledger as format 2 would do (design d44 section 9, step 1).

It reads the ledger and the question file beside it, and nothing else. It opens no file
for writing, takes no lock and starts no process of its own, so it runs in a linked
worktree, on any branch and outside git, and every file is byte-identical after it.

d65 (design/packets/d65-migrate-import.md): `migrate --import` makes the format-1 ledger a
format-2 one in one write (design d44 section 9, step 2): each entry in force and each
numbered Superseded line an ADR, the old file and its
answered lines in `decisions/archive/`, and the log's `migrate` and `import` lines. It
builds every text in memory, checks them, and writes them with one `commit_texts`; it
commits nothing.

a3 (design/packets/a3-prose-import.md): each entry in force is an ADR in prose instead, its
paragraph verbatim as its `## Decision`.
"""

import hashlib
import os
import re
import shutil
import sys
import tempfile

from . import adr, adrlog, common, format2, ledger, questions, vocab
from .common import RECORDS_KEY, Refusal, commit_texts, disk_text, read_text, records_of

__all__ = ["cmd_migrate", "plan", "refuse_format2", "paragraph", "markers", "classify",
           "CLASSES", "entry_text", "Import"]

# R3: the three classes, in the order a line counts them
CLASSES = ("normative", "history", "evidence")
# a3 R3: the plan's line on what each entry in force becomes
PROSE_PLAN = ("each entry in force becomes an ADR in prose: its paragraph, verbatim, is its "
              "decision")
# s4c R2: a commit is a word of 7 or more hexadecimal digits, a digit and a letter `a` to `f`
# among them, inside a code span or after the word `commit`
HEX = re.compile(r"(?=[0-9a-f]*[0-9])(?=[0-9a-f]*[a-f])[0-9a-f]{7,}")
AFTER_COMMIT = re.compile(r"\bcommit\s+([0-9A-Za-z]+)\b", re.IGNORECASE)
WORD = re.compile(r"[0-9A-Za-z]+")
VERIFIED = re.compile(r"\bverified\b", re.IGNORECASE)
# R3 and the packet's choices: a path, `was` and `until` are no sign of history; s4c R2: nor
# a word joined to another by a hyphen, nor a word in single quotes
HISTORY = re.compile(r"\b[0-9]{4}-[0-9]{2}-[0-9]{2}\b"
                     r"|(?<![\w'\u2018-])(?:measured|landed|retired|formerly)(?![\w'\u2019-])",
                     re.IGNORECASE)
# s4c R2: a test class, `TestFlight` aside, and a test name or a path that holds `test_`
TEST_CLASS = re.compile(r"\bTest[A-Z][A-Za-z0-9_]*\b")
NOT_TESTS = ("TestFlight",)
TEST_WORD = re.compile(r"\S*\btest_[A-Za-z0-9_]+\S*")
# s4c R2: a sentence that ends in one of these is joined to the next
ABBREVIATIONS = ("e.g.", "i.e.")
# R2 as review 1's B1 corrects it: `(k)` is a mention, and no clause, when the word before
# it, code spans kept, is an identifier with no punctuation after it: a code span, or a word
# that holds a digit, or a capital letter after its first letter
MARKER = re.compile(r"\(([0-9]+)\)")
IDENTIFIER = re.compile(r"[0-9]|(?<=\w)[A-Z]")
CLAUSE_END = ";,:."
ORDINALS = ("First", "Second", "Third", "Fourth", "Fifth", "Sixth", "Seventh", "Eighth",
            "Ninth", "Tenth", "Eleventh", "Twelfth")
ORDINAL = re.compile(r"\b(%s)," % "|".join(ORDINALS))
# R4: a front-matter key, and a legacy heading's identifier shaped like `N.K`
KEY = re.compile(r"^([A-Za-z0-9_][A-Za-z0-9_.-]*)[ \t]*:")
# N6: `N.K` and then a blank, `.` or `:` (but `.` and a digit) or the line's end
SHAPED = re.compile(r"^([0-9]+\.[0-9]+)(?=\s|$|:|\.(?![0-9]))")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
# N5: a numbered line of the legacy text
NUMBERED = re.compile(r"^([0-9]+)\. ")
# s4c R6: the most digits a number of the ledger holds, so that the number after it still
# converts to text; a number's length is compared before it is converted. A Python older
# than 3.11 has no limit, and takes the one 3.11 sets by default
MAX_DIGITS = (getattr(sys, "get_int_max_str_digits", lambda: 0)() or 4300) - 1


def plural(count, word, many=None):
    """`count` and `word`, or `many` (else `word` and an `s`) unless the count is 1."""
    return "%d %s" % (count, word if count == 1 else many or word + "s")


def paragraph(entry, dated=False):
    """(R2) the paragraph of `entry` between its bold title and its tail, and the tail's
    inside, or None when it has none. s4c R1: with `dated`, a closing parenthetical that holds
    no date is no tail and stays in the paragraph."""
    titled = ledger.TITLED.match(entry.body)
    body = ((titled.group(3) or "") if titled else entry.body).rstrip()
    tail = ledger.final_parenthetical(body)
    if dated and tail is not None and not ledger.DATE.search(tail):
        tail = None
    return (body[:-(len(tail) + 2)] if tail is not None else body).strip(), tail


def mention(word):
    """B1: whether a marker after `word`, read with its code spans, is a mention."""
    if not word or word[-1] in CLAUSE_END:
        return False
    return word.endswith("`") or bool(IDENTIFIER.search(word.lstrip("\"'([")))


def masked(text):
    """`text` with its code spans, then its double-quoted text, each a run of NUL characters
    of the same length, so an offset in it is an offset in `text`."""
    blank = lambda m: "\0" * len(m.group(0))
    return vocab.QUOTED_SPAN.sub(blank, vocab.CODE_SPAN.sub(blank, text))


def markers(text):
    """R2: the clause markers of the paragraph `text`, those in code spans and quoted text
    set aside; with B1, `clauses (1) to (k)` from k = 2."""
    found = [int(m.group(1)) for m in MARKER.finditer(masked(text))
             if not mention((text[:m.start()].split() or [""])[-1])]
    if len(found) > 1 and found == list(range(1, len(found) + 1)):
        return "clauses (1) to (%d)" % len(found)
    bare = adr._set_aside(text)
    said = [m.group(1) for m in ORDINAL.finditer(bare)]
    if len(said) > 1 and said == list(ORDINALS[:len(said)]):
        return "ordinals First to %s" % said[-1]
    return "no clause marker"


def sentences(text):
    """s4c R2: `ledger.sentences(text)`, each sentence cut inside a code span or quoted text,
    or after `e.g.` or `i.e.`, joined back to the next; a span that never closes is no span."""
    cut, found = ledger.sentences(text), []
    i = 0
    while i < len(cut):
        current = cut[i]
        i += 1
        while i < len(cut) and opens(current, " ".join(cut[i:])):
            current += " " + cut[i]
            i += 1
        found.append(current)
    return found


def opens(said, rest):
    """s4c R2: whether the sentence `said` leaves a code span or a quotation open that `rest`
    closes, or ends in an abbreviation."""
    if said.split()[-1].lower() in ABBREVIATIONS:
        return True
    return any(said.count(mark) % 2 and mark in rest for mark in "`\"")


def commit(sentence, bare):
    """s4c R2: whether `sentence` names a commit: a hexadecimal word inside a code span of it,
    or after `commit` in its text `bare`, code spans and quoted text set aside."""
    words = [w for span in vocab.CODE_SPAN.findall(sentence) for w in WORD.findall(span)]
    words += [m.group(1) for m in AFTER_COMMIT.finditer(bare)]
    return any(HEX.fullmatch(word) for word in words)


def tested(bare):
    """s4c R2: whether `bare` names a test: a test class, `TestFlight` aside; a test name; or a
    path that holds `test_` with a `/` or a `.py`."""
    if any(m.group(0) not in NOT_TESTS for m in TEST_CLASS.finditer(bare)):
        return True
    for found in TEST_WORD.finditer(bare):
        word = found.group(0).strip("\"'()[],;:!?").rstrip(".")
        if "/" in word or word.endswith(".py") or "." not in word:
            return True
    return False


def classify(sentence):
    """R3: the class of `sentence`, code spans and quoted text set aside, the first that fits;
    s4c R2: a commit is sought inside a code span too."""
    bare = adr._set_aside(sentence)
    if commit(sentence, bare) or tested(bare) or VERIFIED.search(bare):
        return "evidence"
    if HISTORY.search(bare):
        return "history"
    return "normative"


def entry_line(entry):
    """R2: the plan's line for `entry`, and its sentences, each (class, sentence)."""
    text, tail = paragraph(entry, dated=True)
    said = [(classify(s), s) for s in sentences(text)]
    count = ledger.amended(tail or "")
    amended = ("not amended" if not count else "amended once" if count == 1
               else "amended %d times" % count)
    classes = ["%d %s" % (n, c) for c, n in ((c, sum(k == c for k, _s in said))
                                               for c in CLASSES) if n]
    line = "%d %s (%s): %s, %s, %s, %s" % (
        entry.number, entry.title, entry.area or "no area", plural(len(entry.text.encode("utf-8")), "byte"),
        plural(len(said), "sentence"), markers(text), amended)
    return ", ".join([line] + classes), said


def refuse_format2(named, cwd, flag="--plan"):
    """R1: a Refusal when the ledger `named` from `cwd` is format 2; nothing otherwise, and
    the caller keeps its own refusal. d65: `flag` names the form that was asked."""
    path = ledger.where(named, cwd)
    try:
        text = read_text(path)
    except Refusal:
        return
    if ledger.format_of(text) == "2":
        raise Refusal("%s: this ledger is already format 2; `migrate %s` reads a format-1 "
                      "ledger%s" % (ledger.display(path, cwd), flag,
                                    REFUSED if flag == "--import" else ""))


def front(lines):
    """R4: (the index of the first line after the front matter, its keys or None)."""
    first = lines[0].lstrip("\ufeff") if lines else ""
    close = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None) \
        if first.strip() == "---" else None
    if close is None:
        return 0, None
    return close + 1, [m.group(1) for m in map(KEY.match, lines[1:close]) if m]


def size(lines):
    """R4: `lines`, blank ones aside, as `K lines, B bytes`."""
    kept = [line for line in lines if line.strip()]
    return "%s, %s" % (plural(len(kept), "line"),
                       plural(sum(len(line.encode("utf-8")) for line in kept), "byte"))


def shaped_at(lines):
    """R4 and N6: {index: N.K} of each heading of `lines` shaped like one, outside a code
    fence, in order; d66 R6: `format2`'s readers of the legacy text share it."""
    said, fence = {}, None
    for i, line in enumerate(lines):
        opens = FENCE.match(line)
        if fence is not None:
            if opens and opens.group(1)[0] == fence[0] and len(opens.group(1)) >= len(fence):
                fence = None
            continue
        if opens:
            fence = opens.group(1)
            continue
        head = ledger.HEADING.match(line.rstrip())
        found = SHAPED.match(head.group(2)) if head else None
        if found:
            said[i] = found.group(1)
    return said


def shaped(lines):
    """R4 and N6: the `N.K` of each heading of `lines` shaped like one, outside a code
    fence, in order."""
    return list(shaped_at(lines).values())


def left_out(found, text):
    """R4: the lines on what the import would not make an ADR with a statement."""
    lines = text.splitlines()
    if lines and lines[0].startswith("﻿"):
        # B2: one leading byte order mark is dropped, so the title is found behind it
        lines[0] = lines[0][1:]
    start, keys = front(lines)
    numbered = [e for e in found.entries if e.number is not None]
    superseded = [e.number for e in numbered if e.section == ledger.SUPERSEDED]
    proposed = [e.number for e in numbered if e.section == ledger.PROPOSED]
    bare = [e.line for e in found.entries if e.section == ledger.SUPERSEDED and e.number is None]
    stop = next((i for i in range(start, len(lines)) if lines[i].strip() == ledger.LEGACY
                 or lines[i].startswith("## ")), len(lines))
    preamble = [line for line in lines[start:stop] if not line.startswith("# ")]
    said = []
    if superseded:
        said.append("superseded, each an ADR with no statement: %s"
                    % ", ".join(map(str, superseded)))
    said.append("not imported as an ADR:")
    if proposed:
        said.append("  proposed, dropped since each question stays in the question file: %s"
                    % ", ".join(map(str, proposed)))
    if bare:
        said.append("  superseded with no number, kept in the archive: %s %s"
                    % ("line" if len(bare) == 1 else "lines", ", ".join(map(str, bare))))
    if any(line.strip() for line in preamble):
        said.append("  preamble, its title and blank lines aside: %s" % size(preamble))
    if found.legacy and any(line.strip() for line in found.legacy[1]):
        marker, below = found.legacy
        heads = shaped(below)
        part = "  legacy text below the marker at line %d: %s" % (marker, size(below))
        if heads:
            part += "; %s shaped like N.K: %s%s" % (
                plural(len(heads), "heading"), ", ".join(heads[:3]),
                ", and more" if len(heads) > 3 else "")
        said.append(part)
    said.append("  front matter: %s" % ("none" if keys is None else "no key" if not keys else
                                        "%s %s" % ("key" if len(keys) == 1 else "keys",
                                                   ", ".join(keys))))
    return said


def numbers(found, path, cwd):
    """R5: the line on the next free number, and the one on the Answered lines with no
    number, left out at 0. The question file is the one `records_of` finds, as
    `format2.next_number` finds it; with none, the ledger's numbers alone count."""
    taken, bare, name, problems, unset = taken_numbers(found, path, cwd)
    if not taken:
        said = ["next free number: 1; no number is taken"]
    else:
        high, place = max(taken, key=lambda pair: pair[0])
        said = ["next free number: %d, 1 past %d, %s" % (high + 1, high, place)]
    if bare:
        said.append("Answered lines with no number in %s: %d" % (name, bare))
    if problems:
        said.append(asked_said(name, problems))
    if unset:
        # s4c R3: the question file that was not sought, and how to set the key
        said.append("no question file was sought: this repo keeps its records out of its tree "
                    "and the key %s is not set; `git config %s <folder>` sets it"
                    % (RECORDS_KEY, RECORDS_KEY))
    return said


def asked_said(name, problems):
    """s4c R1: the question file's own problems, counted in one line; r1 N1: `--plan` and
    `--plan N` print it alike."""
    return ("%s has %s of its own, which block the import; `agentik decisions render --lint` "
            "lists them" % (name, plural(problems, "lint problem")))


def sought(path):
    """s4c R3: (the records folder of the ledger's real folder, None where the key is not set,
    the question file there or None, whether the key is not set). A link is followed, so the
    question file is sought beside the file the ledger's path names."""
    place = os.path.dirname(os.path.realpath(path))
    home = records_of(place, "migrate")
    asked = os.path.join(home, questions.NAME) if home is not None else None
    unset = home is None and (common.records_answer(place) or {}).get("state") == "unset"
    return home, (asked if asked is not None and os.path.isfile(asked) else None), unset


def legacy_problems(found):
    """s4c R6: (line, message) of each numbered line of `found`'s legacy text whose number has
    more digits than a number of the ledger can hold."""
    if not found.legacy:
        return []
    marker, below = found.legacy
    return [(marker + 1 + i, "a legacy line's number has %d digits, more than the %d a number "
             "of the ledger can hold" % (len(m.group(1)), MAX_DIGITS))
            for i, m in enumerate(map(NUMBERED.match, below))
            if m and len(m.group(1)) > MAX_DIGITS]


def operation_problems(found):
    """Stage A fix 1 (B2): (line, message) of each entry in force of `found` whose paragraph
    holds a line in the form of an operation (`- N.K ` or `- retires `), which the
    `## Decision` of its ADR in prose cannot hold."""
    found_lines = []
    for entry in found.entries:
        if entry.section != ledger.IN_FORCE:
            continue
        for raw in paragraph(entry)[0].splitlines():
            form = adr.OPERATION_FORM.match(raw)
            if form:
                found_lines.append((entry.line, "entry %d's paragraph starts `%s`, the form of "
                                    "an operation, so it cannot be the decision of an ADR in "
                                    "prose; reword its start" % (entry.number, form.group(0))))
                break
    return found_lines


def long_heading(text):
    """s4c r1 N5: whether a question heading of `text` has a number too long to hold."""
    return any(m and len(m.group(1)) > MAX_DIGITS
               for m in map(questions.QUESTION.match, text.splitlines()))


def question_problems(path, cwd):
    """s4c r1 N5: (name, line, message) of each question heading and Answered line of the
    question file whose number has more digits than a number of the ledger can hold, by
    R6's bound. The Answered lines are read only when every heading fits, so a heading too
    long to hold is named alone; `questions.parse` reports such a heading since c1 R5."""
    _home, asked, _unset = sought(path)
    if asked is None:
        return []
    name, text = ledger.display(asked, cwd), read_text(asked)
    rows = [(n, line, questions.QUESTION, "a question heading's")
            for n, line in enumerate(text.splitlines(), 1)]
    if not long_heading(text):
        rows += [(n, line, questions.ANSWERED_LINE, "an Answered line's")
                 for n, line in questions.parse(text).answered]
    return [(name, n, "%s number has %d digits, more than the %d a number of the ledger can "
             "hold" % (what, len(m.group(1)), MAX_DIGITS))
            for n, m, what in ((n, pattern.match(line), what) for n, line, pattern, what in rows)
            if m and len(m.group(1)) > MAX_DIGITS]


def taken_numbers(found, path, cwd):
    """d65 R5: ([(number, place)] of every number the ledger, its legacy text and the
    question file take, the count of Answered lines with no number, the question file's
    name or None, and s4c R1: the count of the question file's own problems; s4c R3: whether
    the records key is not set, so no question file was sought)."""
    name, problems = None, 0
    taken = [(e.number, "a numbered line of %s" % found.path)
             for e in found.entries if e.number is not None]
    # N5: a line below the legacy marker that starts `N. ` counts, as design section 9's
    # check puts the next number above every number of the old ledger
    taken += [(int(m.group(1)), "a numbered line of the legacy text of %s" % found.path)
              for m in map(NUMBERED.match, found.legacy[1] if found.legacy else ())
              if m and len(m.group(1)) <= MAX_DIGITS]
    _home, asked, unset = sought(path)
    bare = 0
    if asked is not None:
        name, text = ledger.display(asked, cwd), read_text(asked)
        # s4c r1 N5: with a heading too long to hold, the file is not parsed here, so its
        # problems and Answered lines are not counted; `question_problems` names the heading
        found_q = None if long_heading(text) else questions.parse(text)
        problems = len(found_q.problems) if found_q else 0
        # s4c r1 N5: a number too long to hold is a plan problem, never a number taken
        taken += [(int(m.group(1)), "a question heading of %s" % name)
                  for m in map(questions.QUESTION.match, text.splitlines())
                  if m and len(m.group(1)) <= MAX_DIGITS]
        for _n, line in (found_q.answered if found_q else ()):
            found_number = questions.ANSWERED_LINE.match(line)
            if found_number and len(found_number.group(1)) > MAX_DIGITS:
                continue
            if found_number:
                taken.append((int(found_number.group(1)), "an Answered line of %s" % name))
            elif line.startswith("- "):
                bare += 1
    return taken, bare, name, problems, unset


def plan(found, path, cwd, number=None):
    """R1: (the plan's lines, its exit) for the Ledger `found` read from `path`."""
    # s4c R6: the ledger's lint problems, then those of its legacy text; stage A fix 1
    # (B2): then each entry in the form of an operation; r1 N5: then the question file's
    # numbers too long to hold
    problems = [(found.path, n, m) for n, m in list(found.problems) + legacy_problems(found)
                + operation_problems(found)]
    problems += question_problems(path, cwd)
    in_force = [e for e in found.entries if e.section == ledger.IN_FORCE]
    rows = [(e,) + entry_line(e) for e in in_force]
    if number is not None:
        # R3: entry N's line, then each of its sentences with its class
        chosen = next((r for r in rows if r[0].number == number), None)
        if chosen is None:
            raise Refusal("%s: no entry %d is in force; `migrate --plan` lists the entries in "
                          "force" % (found.path, number))
        lines = [chosen[1]] + ["  %s: %s" % pair for pair in chosen[2]]
        _taken, _bare, name, asked, _unset = taken_numbers(found, path, cwd)
        if asked:
            # s4c r1 N1: the question file's line, as the whole plan prints it; the import
            # refuses on it, and the exit stays the ledger's
            lines.append(asked_said(name, asked))
        if not problems:
            return lines, 0
        # s4c R1: the whole plan's problems, counted, and the command that lists them
        count = len(problems)
        return lines + ["%s: %s %s the import; `agentik decisions migrate --plan` lists %s" % (
            found.path, plural(count, "problem"), "blocks" if count == 1 else "block",
            "it" if count == 1 else "them")], 1
    said = [pair for row in rows for pair in row[2]]
    # N9: the areas that hold an entry in force
    areas = {e.area for e in in_force if e.area is not None}
    counts = ", ".join("%d %s" % (sum(c == k for c, _s in said), k) for k in CLASSES)
    keyword = sum(1 for _c, s in said if adr.KEYWORD.search(adr._set_aside(s)))
    head = "%s: %s in force in %s, %s: %s; %s with an RFC 2119 keyword" % (
        found.path, plural(len(in_force), "entry", "entries"), plural(len(areas), "area"),
        plural(len(said), "sentence"), counts, plural(keyword, "sentence"))
    # a3 R3: what each entry in force becomes, once, after the entries' lines
    lines = [head] + [row[1] for row in rows] + ([PROSE_PLAN] if rows else [])
    lines += left_out(found, read_text(path))
    lines += numbers(found, path, cwd)
    if not problems:
        return lines, 0
    # R5: the ledger's own lint problems, as the lint prints them, last; s4c R6: with a
    # problem of the legacy text among them, they are no longer lint problems alone
    lines.append("these lint problems block the import:" if len(problems) == len(found.problems)
                 else "these problems block the import:")
    return lines + ["%s:%d: %s" % problem for problem in problems], 1


def cmd_migrate(args, path, out, err):
    """R1: the plan of the format-1 ledger at `path`; it writes nothing. d65 R1:
    `--import`, the import, or with `--preview` what it would write."""
    cwd = os.getcwd()
    if getattr(args, "import_", False):
        return cmd_import(args, path, out, err)
    if getattr(args, "preview", False) or getattr(args, "into", None) is not None:
        raise Refusal("migrate: --preview and --into go with --import; nothing written")
    lines, code = plan(ledger.load(path, cwd), path, cwd, args.plan)
    out.write("".join(line + "\n" for line in lines))
    return code


# d65 R4: the area of a numbered Superseded line's ADR
SUPERSEDED_AREA = "Superseded"
REFUSED = "; nothing written"
LEDGER_NAME = ledger.NAME


def temp_prefix():
    """s4c r1 B1: the prefix `common.commit_texts` gives its temp files. n267: read from
    `common.TEMP_PREFIX`, which `commit_texts` uses too, never from a source."""
    return common.TEMP_PREFIX


def held_files(folder):
    """s4c R5, r1 B1: the paths that make `folder` more than an interrupted write's leftovers:
    `[folder]` itself when it is a file or a link, else each file and each link below it
    that is not a temp file of `commit_texts`. An interrupt removes nothing, so its temp
    files and empty folders count as absent; a file it already replaced counts. r1 B2: a
    folder that cannot be listed may hold a file, so the walk raises its `OSError`."""
    if not os.path.lexists(folder):
        return []
    if os.path.islink(folder) or not os.path.isdir(folder):
        return [folder]
    prefix, held = temp_prefix(), []

    def unlisted(exc):
        raise exc
    for top, dirs, names in os.walk(folder, onerror=unlisted):
        dirs.sort()
        held += [os.path.join(top, name) for name in sorted(names)
                 if not name.startswith(prefix)]
        held += [os.path.join(top, name) for name in dirs
                 if os.path.islink(os.path.join(top, name))]
    return held


def held_said(folder, held, show):
    """s4c r1 B1: ` and holds <at most five paths> and <k> more`, or nothing when `folder`
    is itself the file in the way; `show` gives a path as the refusal prints it."""
    if held == [folder]:
        return ""
    named = ", ".join(show(p) for p in held[:5])
    return " and holds %s%s" % (named, " and %d more" % (len(held) - 5) if len(held) > 5
                                else "")


def sha(data):
    """`sha256:<hex>` of the bytes `data`."""
    return "sha256:" + hashlib.sha256(data).hexdigest()


def tail_parts(tail):
    """R2: (the first date of `tail`, the text after it and its separator), or None when
    `tail` holds no date."""
    found = ledger.DATE.search(tail or "")
    if found is None:
        return None
    return found.group(0), re.sub(r"^[\s;,:]+", "", tail[found.end():]).strip()


def title_of(entry):
    """R2, R4: the title of `entry`'s ADR: the entry's title as `ledger` reads it; for a
    Superseded line with no bold title, `Superseded entry N`."""
    if entry.section == ledger.SUPERSEDED and not ledger.TITLED.match(entry.body):
        return "Superseded entry %d" % entry.number
    return entry.title


def entry_text(entry, date):
    """R2, R4: the text of `entry`'s ADR file; `date` is the import's, which a Superseded
    line with no date takes."""
    title = title_of(entry)
    if entry.section == ledger.IN_FORCE:
        text, tail = paragraph(entry)
        first, source = tail_parts(tail)
        # a3 R1: an ADR in prose, accepted, its decision the paragraph verbatim
        keys = [("status", "accepted"), ("area", entry.area), ("date", first),
                ("source", source)]
        context, decision = "(%s)" % tail, "%s\n\n" % text
    else:
        dates = ledger.DATE.findall(entry.text)
        keys = [("status", "superseded"), ("area", SUPERSEDED_AREA),
                ("date", dates[-1] if dates else date)]
        context, decision = entry.text, "\n"
    front_lines = "".join("%s: %s\n" % pair for pair in
                          [("adr", entry.number), ("title", title)] + keys if pair[1])
    return ("---\n%s---\n# ADR %d: %s\n\n## Context\n%s\n\n## Decision\n%s## Consequences\n"
            % (front_lines, entry.number, title, context, decision))


def new_front(text):
    """R6: the live view's front matter: the old one's lines in order with `format: 2`, in
    the place of a `format:` line where it has one, else last; `format: 2` alone where the
    old file has none."""
    lines = text.lstrip("﻿").splitlines()
    start, keys = front(lines)
    if keys is None:
        return "---\nformat: 2\n---\n"
    body = lines[1:start - 1]
    at = next((i for i, line in enumerate(body)
               if KEY.match(line) and KEY.match(line).group(1) == "format"), None)
    if at is None:
        body.append("format: 2")
    else:
        body[at] = "format: 2"
    return "---\n%s\n---\n" % "\n".join(body)


def answered_move(text):
    """R6: (the Answered lines of the question file's `text` as on disk, the file without
    them); the section keeps its heading where the file's lint takes that."""
    bare, kept = text.splitlines(), text.splitlines(keepends=True)
    start, _closed = questions.body_start(bare)
    heads, _open = questions.headings(bare, start)
    moved, gone, heads_gone = [], set(), set()
    for first, stop in zip(heads, heads[1:] + [len(bare)]):
        if bare[first].rstrip() != questions.ANSWERED:
            continue
        rows = [i for i in range(first + 1, stop) if bare[i].strip()]
        moved += [kept[i] for i in rows]
        # the blank lines before the next heading stay; at the file's end, none
        last = max(rows) if rows else first
        gone |= set(range(first + 1, last + 1 if stop < len(bare) else stop))
        heads_gone.add(first)
    if not moved:
        return "", text
    left = "".join(line for i, line in enumerate(kept) if i not in gone)
    if questions.parse(left).problems:
        left = "".join(line for i, line in enumerate(kept) if i not in gone | heads_gone)
    said = "".join(moved)
    return said if said.endswith("\n") else said + "\n", left


class Import:
    """d65: the import of the format-1 ledger at `path`, built in memory. `texts` the
    entries of one `commit_texts`; `staged` the renders `_said` prints; `first` and `said_q`
    the output's lines, `paths` what the last names; `folders` the folders the write needs."""

    def __init__(self, path, cwd, date, into=None):
        place = os.path.dirname(os.path.abspath(path))
        self.folder = format2.folder_of(path)
        self.cwd, self.path = cwd, path
        archive = os.path.join(self.folder, format2.ARCHIVE)
        # R1: everything that refuses, in the ruling's order, before any text is built;
        # r1 B1: `ledger.load` refuses a ledger that cannot be opened or is not UTF-8 first
        found = ledger.load(path, cwd)
        try:
            with open(path, "rb") as handle:
                raw = handle.read()
            old = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise Refusal("%s: unreadable: %s" % (path, exc))
        problems = list(found.problems) + legacy_problems(found) + operation_problems(found)
        if problems:
            line, message = problems[0]
            raise Refusal("migrate: %s:%d: %s; `agentik decisions migrate --plan` lists every "
                          "problem%s" % (found.path, line, message, REFUSED))
        home, asked, _unset = sought(path)
        if asked is not None:
            name = ledger.display(asked, cwd)
            try:
                # r1 N8 (d): a file that cannot be read is named once, with no line
                with open(asked, "rb") as handle:
                    handle.read().decode("utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                raise Refusal("migrate: %s: unreadable: %s%s" % (
                    name, getattr(exc, "strerror", None) or exc, REFUSED))
            for _name, line, message in question_problems(path, cwd)[:1]:
                # s4c r1 N5: a question file's number too long to hold
                raise Refusal("migrate: %s:%d: %s; `agentik decisions migrate --plan` lists "
                              "every problem%s" % (name, line, message, REFUSED))
            problems = questions.parse(read_text(asked)).problems
            asked_text = disk_text(asked)
            if problems:
                line, message = problems[0]
                raise Refusal("migrate: %s:%d: %s; `agentik decisions render --lint` lists "
                              "every problem%s" % (name, line, message, REFUSED))
        try:
            held = held_files(self.folder)
        except OSError as exc:
            # s4c r1 B2: a folder that cannot be listed counts as holding a file
            raise Refusal("migrate: %s/ cannot be listed: %s%s" % (
                ledger.display(exc.filename or self.folder, cwd), exc.strerror or exc,
                REFUSED))
        if held:
            raise Refusal("migrate: %s/ exists beside the ledger already%s%s" % (
                ledger.display(self.folder, cwd),
                held_said(self.folder, held, lambda p: ledger.display(p, cwd)), REFUSED))
        if into is not None:
            # r1 N2: `--into` names a file that holds a block, as `render --into` takes it
            from . import render
            target = os.path.abspath(os.path.expanduser(into))
            if not os.path.isfile(target) or not render.holds_markers(read_text(target)):
                state, after = render.invited(target, path)
                raise Refusal("migrate: %s %s, and migrate only rewrites a block that is "
                              "there%s; %s" % (ledger.display(target, cwd), state, REFUSED,
                                               after))
        in_force = [e for e in found.entries if e.section == ledger.IN_FORCE]
        superseded = [e for e in found.entries
                      if e.section == ledger.SUPERSEDED and e.number is not None]
        for entry in in_force + superseded:
            if entry.number == 0:
                # r1 N8 (b): `adr: 0` is no ADR number
                raise Refusal("migrate: %s:%d: entry 0: an ADR's number counts from 1%s"
                              % (found.path, entry.line, REFUSED))
        for entry in in_force:
            if tail_parts(paragraph(entry)[1]) is None:
                raise Refusal("migrate: %s:%d: entry %d's tail holds no date, which its ADR's "
                              "date: takes%s" % (found.path, entry.line, entry.number, REFUSED))
        taken = taken_numbers(found, path, cwd)[0]
        self.next = max((n for n, _place in taken), default=0) + 1
        # R6: the archive, and the question file's Answered lines where it sits beside
        archived, self.left, self.said_q = [(LEDGER_NAME, raw, old)], None, None
        # r1 N1: the file itself, its links followed, must sit inside the ledger's folder;
        # s4c R3: the folder of the file the ledger's path names
        real_place = os.path.dirname(os.path.realpath(path))
        beside = asked is not None and os.path.realpath(home) == real_place
        inside = beside and os.path.realpath(asked).startswith(real_place.rstrip(os.sep) + os.sep)
        if inside:
            moved, left = answered_move(asked_text)
            if moved:
                archived.append((format2.ANSWERED, moved.encode("utf-8"), moved))
                self.left = left
                count = len(moved.splitlines())
                self.said_q = "migrate: wrote %s: %d Answered %s moved to %s" % (
                    name, count, "line" if count == 1 else "lines",
                    ledger.display(os.path.join(archive, format2.ANSWERED), cwd))
        elif beside:
            self.said_q = ("migrate: %s is a link to a file outside the ledger's folder and is "
                           "not touched; its Answered lines stay there" % name)
        elif asked is not None:
            self.said_q = ("migrate: %s is outside this checkout and is not touched; its "
                           "Answered lines stay there" % name)
        # R2, R4, R5: the ADR files and the log
        adrs = {e.number: ("%04d-%s.md" % (e.number, format2.slug(title_of(e))),
                           entry_text(e, date)) for e in in_force + superseded}
        events = [{"event": "migrate", "date": date,
                   "archive": {n: sha(data) for n, data, _t in archived}, "next": self.next}]
        events += [{"event": "import", "adr": n, "date": date, "digest": adr.digest(adrs[n][1]),
                    "adds": [], "retires": []}
                   for n in sorted(adrs)]
        self.found, self.in_force, self.adrs, self.events = found, in_force, adrs, events
        self.archived, self.asked = archived, asked
        texts = [(os.path.join(self.folder, adrs[n][0]), adrs[n][1]) for n in sorted(adrs)]
        texts.append((os.path.join(self.folder, adrlog.LOG),
                      "".join(adrlog.line(e) + "\n" for e in events)))
        texts += [(os.path.join(archive, n), t, True) for n, _data, t in archived]
        # R6: the live view, the blocks and `.gitattributes`
        self.front = new_front(old)
        parsed = {}
        for entry in sorted(in_force + superseded, key=lambda e: e.number):
            try:
                parsed[entry.number] = adr.parse(adrs[entry.number][1])
            except adr.Malformed as exc:
                # r1 N8 (a): the entry, by its line in the ledger
                raise Refusal("migrate: %s:%d: entry %d: its ADR does not parse: %s%s"
                              % (found.path, entry.line, entry.number, exc, REFUSED))
        self.state = adrlog._fold(parsed, events)
        staged = format2._stage(path, self.front, self.state, "migrate", into)
        self.staged = [(dest, read_text(path) if dest == path else was, new)
                       for dest, was, new in staged]
        texts += [(dest, new) for dest, _was, new in staged]
        if self.left is not None:
            texts.append((asked, self.left, True))
        self.union = None
        from .render import _checkout_top
        if _checkout_top(os.path.abspath(path)) is not None:
            attributes = os.path.join(place, ".gitattributes")
            was = read_text(attributes) if os.path.exists(attributes) else ""
            from .init import union_held
            # c4 R2: the union line spaced otherwise, or with a leading `/`, is held, as
            # `init` reads it
            if not union_held(was):
                self.union = attributes
                texts.append((attributes, was + ("\n" if was and not was.endswith("\n")
                                                 else "") + format2.UNION + "\n"))
        self.texts, self.folders = texts, [self.folder, archive]
        listed = [str(e.number) for e in sorted(in_force, key=lambda e: e.number)]
        # r1 N8 (c): with no entry in force, no ADR is listed
        self.first = ("Imported %d %s%s; %d superseded; archive %s; next free number %d"
                      % (len(in_force), "entry" if len(in_force) == 1 else "entries",
                         " as %s %s" % ("ADR" if len(listed) == 1 else "ADRs",
                                        ", ".join(listed)) if listed else "",
                         len(superseded), ", ".join(n for n, _d, _t in archived), self.next))
        paths = [path, self.folder] + [dest for dest, _w, _n in self.staged if dest != path]
        paths += ([asked] if self.left is not None else []) + ([self.union] if self.union
                                                              else [])
        self.paths = paths
        self.check(taken)

    def commit_line(self, gates=()):
        """The output's last line: every path the run wrote in the checkout, the edit-gates
        lists among `gates` that sit in it included (r1 N4)."""
        from .render import _checkout_top
        top = _checkout_top(os.path.abspath(self.path))
        top = os.path.realpath(top) if top is not None else None
        paths = list(self.paths)
        for _target, listed in gates:
            if listed is None or top is None or listed in paths:
                continue
            if os.path.realpath(listed).startswith(top.rstrip(os.sep) + os.sep):
                paths.append(listed)
        return "migrate: commits nothing; commit %s in one commit" % ", ".join(
            ledger.display(p, self.cwd) + ("/" if p == self.folder else "") for p in paths)

    def check(self, taken):
        """R7: the check on the built texts; a Refusal naming the entry, or the place, at
        fault."""
        def fail(what):
            raise Refusal("migrate: the check fails: %s; nothing written" % what)
        want = {}
        for entry in self.in_force:
            number, (text, tail) = entry.number, paragraph(entry)
            built = self.adrs[number][1]
            try:
                parsed = adr.parse(built)
            except adr.Malformed as exc:
                fail("entry %d's ADR does not parse: %s" % (number, exc))
            for part, found in (
                    ("title", "\ntitle: %s\n" % entry.title in built
                     and parsed.title == entry.title),
                    ("paragraph", "\n## Decision\n%s\n\n" % text in built
                     and parsed.prose == text),
                    ("tail", "\n(%s)\n" % tail in built
                     and parsed.sections["Context"] == "(%s)" % tail),
                    ("area", parsed.area == entry.area)):
                if not found:
                    fail("entry %d's %s is not found byte for byte in its ADR" % (number, part))
            want[number] = text
        # a3 R1: one ADR in prose in force per entry in force
        held = {n: parsed.prose for n, parsed in adrlog.in_prose(self.state)}
        if held != want:
            extra = sorted(set(held) ^ set(want))
            fail("the ADRs in prose in force are not one per entry in force%s"
                 % (" (%s)" % ", ".join(map(str, extra)) if extra else ""))
        problems = self.lint()
        if problems:
            fail("the lint of the built folder says %s" % problems[0])
        numbers = [n for n, _place in taken] + [
            int(m.group(1)) for _n, _d, t in self.archived[1:]
            for m in map(questions.ANSWERED_LINE.match, t.splitlines()) if m]
        if numbers and self.next <= max(numbers):
            fail("the next free number %d is not above %d" % (self.next, max(numbers)))
        if self.left is not None and questions.parse(self.left).problems:
            line, message = questions.parse(self.left).problems[0]
            fail("the question file as the import leaves it has a problem at line %d: %s"
                 % (line, message))

    def lint(self):
        """`adrlog.lint` of the built folder, written to a temp folder outside the checkout
        and removed after."""
        temp = tempfile.mkdtemp(prefix="decisions-migrate-")
        try:
            os.mkdir(os.path.join(temp, format2.ARCHIVE))
            files = [(name, text.encode("utf-8")) for name, text in self.adrs.values()]
            files.append((adrlog.LOG, "".join(adrlog.line(e) + "\n"
                                              for e in self.events).encode("utf-8")))
            files += [(os.path.join(format2.ARCHIVE, n), data) for n, data, _t in self.archived]
            for name, data in files:
                with open(os.path.join(temp, name), "wb") as handle:
                    handle.write(data)
            return adrlog.lint(temp)
        finally:
            shutil.rmtree(temp, ignore_errors=True)

    def write(self):
        """Every text in one `commit_texts`, the folders made first and removed when the
        write is refused; s4c R5, r1 B1: an interrupt removes nothing, and the next run takes
        its temp files and empty folders as absent."""
        made = []
        try:
            for place in self.folders:
                if not os.path.isdir(place):
                    try:
                        os.mkdir(place)
                    except OSError as exc:
                        # r1 B2: a folder that cannot be made is a refusal
                        raise Refusal("migrate: %s/ cannot be made: %s%s" % (
                            ledger.display(place, self.cwd), exc.strerror or exc, REFUSED))
                    made.append(place)
            commit_texts(self.texts)
        except Refusal:
            for place in reversed(made):
                shutil.rmtree(place, ignore_errors=True)
            raise


def cmd_import(args, path, out, err):
    """d65 R1, R7: the import, under the write lock, in any checkout; `--preview` builds it
    and writes nothing."""
    from .ask import today
    from .render import gate_said
    cwd = os.getcwd()
    into = getattr(args, "into", None)
    if args.preview:
        built = Import(path, cwd, today(), into)
        out.write(built.first + "\n")
        out.writelines("migrate: --preview would write %s\n" % ledger.display(t[0], cwd)
                       for t in built.texts)
        out.write("migrate: --preview wrote nothing\n")
        return 0
    with format2._lock(path, "migrate", err):
        built = Import(path, cwd, today(), into)
        built.write()
    out.write(built.first + "\n")
    format2._said(out, "migrate", path, built.staged)
    if built.union:
        out.write("migrate: wrote %s: `%s`, so two clones' log lines merge\n"
                  % (ledger.display(built.union, cwd), format2.UNION))
    if built.said_q:
        out.write(built.said_q + "\n")
    gates = format2.list_gates(path, err, "migrate")
    gate_said(out, "migrate", gates)
    if format2.tree_area(built.state) is not None:
        # r1 N5: the tree's file is render's, by its scope
        out.write("migrate: the import does not write the tree's file; `agentik decisions "
                  "render --scope tree` writes it\n")
    out.write(built.commit_line(gates) + "\n")
    # s4c R4, r1 B3: the files a repo's scan may flag, relative to the ledger's folder; e3
    # R5: `.gitattributes` only when the run wrote it
    from .init import scan_said
    scan_said(out, "migrate", path, [os.path.join(built.folder, "*.md"),
                                     os.path.join(built.folder, format2.ARCHIVE, "*"),
                                     os.path.join(built.folder, adrlog.LOG)] +
              ([built.union] if built.union else []))
    return 0
