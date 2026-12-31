#!/usr/bin/python3
"""reqlint: the form check of a product requirements file, format requirements/1.

    reqlint.py <file> [--history <log>] [--proposals <log>] [--json]
    reqlint.py --help | --version

One file on the standard library alone, at a floor of Python 3.9. It imports nothing else and
writes nothing, so a product-side tool may carry a copy of it, told from another copy by its
SHA-256 (docs/requirements-1.md says how). The format's page states every rule this file holds.

The functions a caller may import:

- parse(text): the file's parts, read once, with the findings of their form;
- front(text): the front matter alone, read as parse() reads it, from a text that may stop
  after its closing `---`;
- read_text(path, what): a file's text as UTF-8, or a Usage error in the program's words;
- read_history(text, key): the lines of an intake log, or a Usage error;
- read_proposals(data, key): the lines of a proposals log, from its bytes or its text, or a
  Usage error;
- lint(doc, history=None, proposals=None): every finding of the file, in line order;
- answer_close(answer, record): the close an answer line gives its proposal;
- digests(doc): the ids, groups, questions, removed ids and answers an intake line holds;
- report(path, doc, findings, as_json): the program's output for those findings;
- main(argv=None, out=None, err=None): the program; its output is plain text, byte for byte
  the same on any terminal, with no colour and no escape byte.

Exit 0 when nothing is refused (warnings pass), 1 when a finding is refused, 2 on a usage
error or a file or log that cannot be read.
"""

import hashlib
import json
import re
import sys
import unicodedata

FORMAT = "requirements/1"
SCHEMA = "agentik.reqlint/1"
INTAKE = "agentik.spec-intake/1"
PROPOSAL = "agentik.spec-proposal/1"
CLOSE_WORDS = ("taken", "answered", "declined", "removed")
KEYS = ("format", "key", "title", "revision", "status")
SECTIONS = ("Problem", "Goals", "Non-goals", "Requirements", "Qualities", "Terms",
            "Open questions", "Answered", "Removed")
REQUIRED = ("Problem", "Requirements")

NUM = r"[1-9][0-9]*"
KINDS = (
    ("goal", re.compile(r"^G%s$" % NUM)),
    ("non-goal", re.compile(r"^N%s$" % NUM)),
    ("group", re.compile(r"^R%s$" % NUM)),
    ("sentence", re.compile(r"^R%s\.%s$" % (NUM, NUM))),
    ("quality", re.compile(r"^Q%s$" % NUM)),
    ("question", re.compile(r"^\?%s$" % NUM)),
    ("proposal", re.compile(r"^P%s$" % NUM)),
)
# the kinds an item may name: a question's brackets, a removed line, a history id
NAMED = ("goal", "non-goal", "group", "sentence", "quality")

FRONT_LINE = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*):(?:[ \t]+(.*))?$")
KEY_VALUE = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
REVISION = re.compile(r"^[1-9][0-9]{0,8}$")
LAST_REVISION = 999999999
ITEM = re.compile(r"^- ([^\s:]+):(?: (.*))?$")
GROUP_HEAD = re.compile(r"^### ([^\s:]+):(?: (.*))?$")
PRIORITY = re.compile(r"^Priority: (must|should|could)$")
EXAMPLE = re.compile(r"^Example for ([^\s:]+): (.*\S.*)$")
TERM = re.compile(r"^- \*\*(.+?)\*\*: (.*)$")
QUESTION = re.compile(r"^- (\?[^\s(]*) \(([^)]*)\): (.*)$")
ANSWER = re.compile(r"^(taken|taken as (\S+)|answered: (.*)|declined: (.*))$")
SHALL = re.compile(r"\bshall\b", re.IGNORECASE)
CLAUSE_WORDS = {"where": "W", "while": "S", "when": "N", "if": "I"}
CLAUSE_ORDER = re.compile(r"^W?S*[NI]?$")
PHRASES = (
    ("and/or", re.compile(r"(?<![\w/])and/or(?![\w/])", re.IGNORECASE)),
    ("etc", re.compile(r"\betc\b\.?", re.IGNORECASE)),
    ("TBD", re.compile(r"\btbd\b", re.IGNORECASE)),
    ("as appropriate", re.compile(r"\bas\s+appropriate\b", re.IGNORECASE)),
    ("if possible", re.compile(r"\bif\s+possible\b", re.IGNORECASE)),
)
VAGUE = tuple((word, re.compile(r"\b%s\b" % word, re.IGNORECASE))
              for word in ("some", "about", "fast", "easy"))
SPAN = re.compile(r"`([^`]+)`")

HELP = """usage: reqlint.py <file> [--history <log>] [--proposals <log>] [--json]
       reqlint.py --help | --version

Checks the form of a requirements file of format requirements/1: its front matter, its
sections, its ids, each requirement group, each sentence and the phrases it refuses or warns
of. With --history it reads an intake log (agentik.spec-intake/1) and refuses an id that left
the file without a `## Removed` line, or came back after one. With --proposals it reads the
key's proposals log (agentik.spec-proposal/1) and refuses an answer line the log does not
allow: a proposal it does not hold, one closed or answered before by another answer, one
closed as removed, or a `taken` or `taken as` that does not fit the proposal. It prints one
line a finding, in line order, then one closing line; --json prints one agentik.reqlint/1
object instead. It writes nothing.

exit codes:
  0  nothing refused (warnings pass)
  1  one or more findings refused
  2  usage: a bad argument, a file or log that cannot be read
"""


class Usage(Exception):
    """A usage error: one line, exit 2."""

    def __init__(self, message, code="usage"):
        Exception.__init__(self, message)
        self.message = message
        self.code = code


def kind_of(token):
    """The kind of id `token` has the form of, or None."""
    for kind, form in KINDS:
        if form.match(token):
            return kind
    return None


def group_of(sentence_id):
    return sentence_id.split(".", 1)[0]


def shown(text, room=40):
    """A word of the file in a message, cut at `room` where it is given (a path is never
    cut), with each control or format character (Unicode categories Cc and Cf) made `?`."""
    if room is not None and len(text) > room:
        text = text[:room - 3] + "..."
    return "".join("?" if unicodedata.category(c) in ("Cc", "Cf") else c for c in text)


def normal(text):
    """Each run of white space made one space, the ends trimmed."""
    return re.sub(r"\s+", " ", text).strip()


def digest(text):
    return hashlib.sha256(normal(text).encode("utf-8")).hexdigest()


# The heading, the story line and the quality are read by trimming and by splitting on their
# fixed markers, so a line of any length is read in time linear in its length.

def heading(line):
    """(level, name) of a heading line, one to six `#` then white space or the end; else None."""
    if not line.startswith("#"):
        return None
    level = len(line) - len(line.lstrip("#"))
    rest = line[level:]
    if level > 6 or rest[:1] not in ("", " ", "\t"):
        return None
    return level, rest.strip(" \t")


def story_ok(line):
    """Whether the line is `As <role>, I want <aim>, so that <benefit>.`, no part empty."""
    if not line.startswith("As ") or not line.endswith(".") or len(line) < 4:
        return False
    role, want, rest = line[3:-1].partition(", I want ")
    aim, so, benefit = rest.partition(", so that ")
    return bool(want and so and role.strip() and aim.strip() and benefit.strip())


def quality_parts(text):
    """The four parts of `<name>. Scale: <unit>. Meter: <how>. Must: <threshold>.`, or None."""
    if not text.endswith("."):
        return None
    name, scale, rest = text[:-1].partition(". Scale: ")
    unit, meter, rest = rest.partition(". Meter: ")
    how, must, threshold = rest.partition(". Must: ")
    if not (scale and meter and must):
        return None
    return name, unit, how, threshold


class Item:
    """One item of a list section, or a sentence: its id, its text and its line."""

    def __init__(self, id_, text, line):
        self.id, self.text, self.line = id_, text, line


class Group:
    def __init__(self, id_, heading, line):
        self.id, self.heading, self.line = id_, heading, line
        self.skip = id_ is None
        self.seen = False          # the first non-blank line under the heading was read
        self.priority = None
        self.priority_line = None
        self.story = None
        self.taken = 0             # item lines read as sentences, well formed or not
        self.sentences = []
        self.examples = []
        self.open = None           # the example whose steps the next indented line continues
        self.gap = None            # (example, line) where a blank line closed an example


class Example:
    def __init__(self, id_, title, line, text):
        self.id, self.title, self.line = id_, title, line
        self.lines = [text]
        self.stage = 0             # 1 Given, 2 When, 3 Then
        self.bad = False


class Doc:
    """The file's parts, read once by parse()."""

    def __init__(self, lines):
        self.lines = lines
        self.front = {}            # key: (value, line)
        self.stopped = False       # the front matter could not be read at all
        self.end = None            # the index of the front matter's closing `---`
        self.sections = {}         # name: the line of its first heading
        self.problem = 0           # the lines of text under ## Problem
        self.goals, self.nongoals, self.qualities = [], [], []
        self.groups, self.terms, self.questions = [], [], []
        self.answered, self.removed = [], []
        self.defined = {}          # id: the line that defines it
        self.findings = []
        self.skipped = 0           # groups skipped for their heading
        self.unread = set()        # sentence and group ids seen only in a skipped group

    def add(self, line, rule, message, id_=None, level="refused"):
        self.findings.append({"line": line, "level": level, "rule": rule, "id": id_,
                              "message": message})

    def define(self, id_, line):
        if id_ in self.defined:
            self.add(line, "id-duplicate", "%s is defined twice, first at line %d"
                     % (id_, self.defined[id_]), id_)
            return False
        self.defined[id_] = line
        return True

    def value(self, key):
        found = self.front.get(key)
        return found[0] if found else None

    def sentences(self):
        return [s for g in self.groups for s in g.sentences]

    def removed_ids(self):
        return [item.id for item in self.removed]


# ---- the parse ---------------------------------------------------------------------------

def front(text):
    """The front matter alone, read as parse() reads it: a Doc whose `front`, `findings`,
    `stopped` and `end` (the index of the closing `---`) are set and whose body is unread.
    `text` may stop after the closing `---`; never raises on any text."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    # spaces and tabs at a line's end are dropped; a carriage return or a byte-order mark stays
    lines = [line.rstrip(" \t") for line in lines]
    doc = Doc(lines)
    if not lines or lines[0] != "---":
        doc.add(1, "front-matter", "line 1 is not `---`%s" % (
            ": the file is empty" if not lines else
            ": the file opens with a byte-order mark" if lines[0].startswith("\ufeff") else
            ": it ends with a carriage return (CRLF line ends)" if lines[0].endswith("\r")
            else ""))
        doc.stopped = True
        return doc
    end = None
    for i in range(1, len(lines)):
        if lines[i] == "---":
            end = i
            break
    if end is None:
        doc.add(1, "front-matter", "the front matter has no closing `---`")
        doc.stopped = True
        return doc
    doc.end = end
    _front(doc, lines, end)
    return doc


def parse(text):
    """The file's parts and the findings of their form; never raises on any text."""
    doc = front(text)
    if doc.stopped:
        return doc
    lines, end = doc.lines, doc.end
    section, order_at, group = None, -1, None
    for i in range(end + 1, len(lines)):
        n, line = i + 1, lines[i]
        h = heading(line)
        if h:
            level, name = h
            if level == 2:
                group = _close(doc, group)
                if name in SECTIONS:
                    at = SECTIONS.index(name)
                    if at <= order_at:
                        doc.add(n, "section-order", "`## %s` %s" % (name, "is given twice"
                                if name in doc.sections else "is out of order"))
                    else:
                        order_at = at
                    doc.sections.setdefault(name, n)
                    section = name
                else:
                    doc.add(n, "section-unknown", "`## %s` is no section of the format"
                            % shown(name))
                    section = "?"
                continue
            if level == 3 and section == "Requirements":
                group = _close(doc, group)
                group = _open(doc, line, n)
                continue
            doc.add(n, "section-unknown", "a heading of level %d %s" % (level, "here" if level == 3
                    else "is no part of the format"))
            continue
        if section is None:
            if line.strip():
                doc.add(n, "stray-text", "text before the first section")
        elif section == "?":
            continue
        elif section == "Problem":
            if line.strip():
                doc.problem += 1
        elif section == "Requirements":
            if group is None:
                if line.strip():
                    doc.add(n, "stray-text", "text in `## Requirements` before its first group")
            else:
                _group_line(doc, group, line, n)
        elif line.strip():
            if not line.startswith("- "):
                doc.add(n, "stray-text", "a line in `## %s` that is not an item" % section)
            else:
                _ITEMS[section](doc, line, n)
    _close(doc, group)
    last = max(len(lines), 1)
    for name in REQUIRED:
        if name not in doc.sections:
            doc.add(last, "section-missing", "no `## %s`" % name)
    if "Problem" in doc.sections and not doc.problem:
        doc.add(doc.sections["Problem"], "section-missing", "`## Problem` holds no text")
    if "Requirements" in doc.sections and not doc.groups and not doc.skipped:
        doc.add(doc.sections["Requirements"], "section-missing",
                "`## Requirements` holds no group")
    return doc


def _front(doc, lines, end):
    for i in range(1, end):
        n, line = i + 1, lines[i]
        m = FRONT_LINE.match(line)
        if not m:
            doc.add(n, "front-matter", "a line of the front matter that is not `key: value`")
            continue
        key, value = m.group(1), (m.group(2) or "").strip()
        if key not in KEYS:
            doc.add(n, "front-matter", "`%s` is no key of the front matter" % shown(key))
        elif key in doc.front:
            doc.add(n, "front-matter", "`%s` is given twice" % key)
        else:
            doc.front[key] = (value, n)
    for key in KEYS:
        if key not in doc.front:
            doc.add(end + 1, "front-matter", "the front matter has no `%s`" % key)
    checks = (
        ("format", lambda v: v == FORMAT, "the format `%s` is not `" + FORMAT + "`"),
        ("key", lambda v: bool(KEY_VALUE.match(v)),
         "the key `%s` is not lower-case letters, digits and `-`, 32 at most"),
        ("title", lambda v: bool(v), "the title is empty%s"),
        ("revision", lambda v: bool(REVISION.match(v)),
         "the revision `%s` is not a whole number from 1 to 999999999"),
        ("status", lambda v: v in ("draft", "ready"), "the status `%s` is neither draft nor ready"),
    )
    for key, good, message in checks:
        if key in doc.front:
            value, n = doc.front[key]
            if not good(value):
                doc.add(n, key, message % (shown(value) if key != "title" else ""))


def _open(doc, line, n):
    m = GROUP_HEAD.match(line)
    if not m or kind_of(m.group(1)) != "group" or not (m.group(2) or "").strip():
        doc.add(n, "id-form", "a group's heading is `### R<n>: <heading>`")
        doc.skipped += 1
        return Group(None, None, n)
    group = Group(m.group(1), m.group(2).strip(), n)
    doc.define(group.id, n)
    doc.groups.append(group)
    return group


def _close(doc, group):
    if group is None or group.skip:
        return None
    if not group.seen:
        doc.add(group.line, "priority", "%s has no `Priority:` line" % group.id, group.id)
    if not group.taken:
        doc.add(group.line, "group-empty", "%s has no sentence" % group.id, group.id)
    own = set([group.id] + [s.id for s in group.sentences])
    for ex in group.examples:
        if ex.id not in own:
            doc.add(ex.line, "example", "the example names %s, which is neither %s nor one of "
                    "its sentences" % (shown(ex.id), group.id), group.id)
        elif not ex.bad and ex.stage < 3:
            doc.add(ex.line, "example", "the example has no `%s` step"
                    % ("Given", "When", "Then")[ex.stage], ex.id)
    return None


def _group_line(doc, group, line, n):
    if group.skip:
        # the sentences of a skipped group are not read, and their ids raise no second finding
        m = ITEM.match(line) if line.startswith("- ") else None
        if m and kind_of(m.group(1)) == "sentence":
            doc.unread.update((m.group(1), group_of(m.group(1))))
        return
    if not line.strip():
        if group.open is not None:
            group.gap = (group.open, n)
        group.open = None
        return
    if not group.seen:
        group.seen = True
        m = PRIORITY.match(line)
        if m:
            group.priority, group.priority_line = m.group(1), line
            return
        doc.add(n, "priority", "the first line under %s is not `Priority: must`, `should` or "
                "`could`" % group.id, group.id)
        if line.lower().startswith("priority"):
            return
    if line[:1] in (" ", "\t"):
        if group.open is None and group.gap is not None:
            # a blank line inside an example: one finding, and the steps read on
            group.open, at = group.gap
            group.gap = None
            if not group.open.bad:
                doc.add(at, "example", "a blank line inside the example", group.open.id)
        if group.open is None:
            doc.add(n, "group-line", "an indented line that is no example's step", group.id)
        else:
            _step(doc, group.open, line, n)
        return
    group.open, group.gap = None, None
    if line.startswith("Priority:"):
        doc.add(n, "group-line", "a second `Priority:` line", group.id)
    elif line.startswith("As "):
        if group.story is not None:
            doc.add(n, "story", "a second story line in %s" % group.id, group.id)
        elif group.sentences or group.taken or group.examples:
            doc.add(n, "group-line", "a story line after the sentences", group.id)
        else:
            group.story = n
            if not story_ok(line):
                doc.add(n, "story", "the story line is not `As <role>, I want <aim>, so that "
                        "<benefit>.`", group.id)
    elif line.startswith("- "):
        _sentence_item(doc, group, line, n)
    elif line.startswith("Example"):
        m = EXAMPLE.match(line)
        if not m:
            doc.add(n, "example", "an example's line is `Example for <id>: <title>`", group.id)
            ex = Example(None, None, n, line)
            ex.bad = True
            group.open = ex
            return
        ex = Example(m.group(1), m.group(2).strip(), n, line)
        group.examples.append(ex)
        group.open = ex
    else:
        doc.add(n, "group-line", "a line that is no part of a group", group.id)


def _sentence_item(doc, group, line, n):
    m = ITEM.match(line)
    kind = kind_of(m.group(1)) if m else None
    if line.startswith("- **") or kind in ("goal", "non-goal", "quality", "question", "proposal"):
        doc.add(n, "group-line", "an item of another section's form", group.id)
        return
    if group.examples:
        doc.add(n, "group-line", "a sentence after an example", group.id)
        return
    group.taken += 1
    text = ((m.group(2) or "") if m else "").strip()
    if kind != "sentence" or not text:
        doc.add(n, "id-form", "a sentence is `- R<n>.<k>: <text>`", group.id)
        return
    id_ = m.group(1)
    if group_of(id_) != group.id:
        doc.add(n, "id-group", "%s is not a sentence of %s" % (id_, group.id), id_)
    if doc.define(id_, n):
        group.sentences.append(Item(id_, text, n))


def _step(doc, ex, line, n):
    ex.lines.append(line)
    if ex.bad:
        return
    parts = line.strip().split(None, 1)
    word = parts[0]
    order = {"Given": 1, "When": 2, "Then": 3}
    fault = None
    if len(parts) < 2:
        fault = "a step with no text after `%s`" % shown(word)
    elif word in ("And", "But"):
        if ex.stage == 0:
            fault = "`%s` with no step before it" % word
    elif word not in order:
        fault = "a step opens `Given`, `When`, `Then`, `And` or `But`"
    elif order[word] < ex.stage or order[word] > ex.stage + 1:
        fault = "the steps are `Given`, `When`, `Then`, in that order"
    else:
        ex.stage = order[word]
    if fault:
        ex.bad = True
        doc.add(n, "example", fault, ex.id)


def _listed(doc, line, n, kind, label):
    """A `- <id>: <text>` item of a goal, non-goal or quality: (id, text), or None."""
    m = ITEM.match(line)
    if not m or kind_of(m.group(1)) != kind:
        doc.add(n, "id-form", "an item of `## %s` is `- %s<n>: <text>`" % (label, kind[0].upper()
                if kind != "non-goal" else "N"))
        return None
    text = (m.group(2) or "").strip()
    if not text:
        doc.add(n, "id-form", "%s has no text after its id" % m.group(1), m.group(1))
        return None
    return m.group(1), text


def _goal(doc, line, n):
    found = _listed(doc, line, n, "goal", "Goals")
    if found and doc.define(found[0], n):
        doc.goals.append(Item(found[0], found[1], n))


def _nongoal(doc, line, n):
    found = _listed(doc, line, n, "non-goal", "Non-goals")
    if found and doc.define(found[0], n):
        doc.nongoals.append(Item(found[0], found[1], n))


def _quality(doc, line, n):
    found = _listed(doc, line, n, "quality", "Qualities")
    if not found:
        return
    # read on its normal form, the one its digest is taken of, as a sentence is
    parts = quality_parts(normal(found[1]))
    if not parts or not all(part.strip() for part in parts):
        doc.add(n, "quality", "a quality is `<name>. Scale: <unit>. Meter: <how measured>. "
                "Must: <threshold>.`", found[0])
    if doc.define(found[0], n):
        doc.qualities.append(Item(found[0], found[1], n))


def _term(doc, line, n):
    m = TERM.match(line)
    if not m or not m.group(1).strip() or not m.group(2).strip():
        doc.add(n, "term", "a term is `- **<term>**: <definition>`")
        return
    name = normal(m.group(1)).casefold()
    if name in [t[0] for t in doc.terms]:
        doc.add(n, "term", "the term `%s` is given twice" % shown(m.group(1)))
        return
    doc.terms.append((name, m.group(1), m.group(2).strip(), n))


def _question(doc, line, n):
    m = QUESTION.match(line)
    if not m or kind_of(m.group(1)) != "question" or not m.group(3).strip():
        doc.add(n, "question", "a question is `- ?<n> (<id>, <id>): <question>`")
        return
    named = m.group(2).split(", ") if m.group(2) else []
    if not named or any(kind_of(id_) not in NAMED for id_ in named):
        doc.add(n, "question", "%s names no id, or a word that is no id, in its brackets"
                % m.group(1), m.group(1))
        return
    if m.group(1) in [q.id for q in doc.questions]:
        doc.add(n, "question", "%s is given twice" % m.group(1), m.group(1))
        return
    item = Item(m.group(1), m.group(3).strip(), n)
    item.named = named
    doc.questions.append(item)


def _answered(doc, line, n):
    m = ITEM.match(line)
    answer = ANSWER.match((m.group(2) or "").strip()) if m and kind_of(m.group(1)) == "proposal" \
        else None
    form = "an answer is `- P<n>: taken`, `taken as <sentence>`, `answered: <text>` or " \
           "`declined: <reason>`"
    if not answer:
        doc.add(n, "answered", form, m.group(1) if m else None)
        return
    for text in (answer.group(3), answer.group(4)):
        if text is not None and not text.strip():
            doc.add(n, "answered", "%s has an empty text or reason" % m.group(1), m.group(1))
            return
    if answer.group(2) is not None and kind_of(answer.group(2)) != "sentence":
        doc.add(n, "answered", "`taken as` names a sentence's id", m.group(1))
        return
    if m.group(1) in [a.id for a in doc.answered]:
        doc.add(n, "answered", "%s is given twice" % m.group(1), m.group(1))
        return
    item = Item(m.group(1), (m.group(2) or "").strip(), n)
    item.taken_as = answer.group(2)
    doc.answered.append(item)


def _removed(doc, line, n):
    m = ITEM.match(line)
    if not m or kind_of(m.group(1)) not in NAMED or not (m.group(2) or "").strip():
        doc.add(n, "removed", "a removed line is `- <id>: <reason>`, for a goal, non-goal, "
                "group, sentence or quality", m.group(1) if m else None)
        return
    if m.group(1) in doc.removed_ids():
        doc.add(n, "removed", "%s is given twice" % m.group(1), m.group(1))
        return
    doc.removed.append(Item(m.group(1), m.group(2).strip(), n))


_ITEMS = {"Goals": _goal, "Non-goals": _nongoal, "Qualities": _quality, "Terms": _term,
          "Open questions": _question, "Answered": _answered, "Removed": _removed}


# ---- the sentence ------------------------------------------------------------------------

def read_sentence(text):
    """(rule, message) where the sentence fails one of the five steps, else None. The text is
    read on its normal form, the one its digest is taken of, so two texts of one digest get
    one verdict."""
    text = normal(text)
    if len(SHALL.findall(text)) != 1:
        return "shall", "a sentence holds the word `shall` exactly once"
    # step 1: one full stop at the end
    if not text.endswith(".") or text.endswith(".."):
        return "pattern", "the sentence does not end with one full stop"
    if ". " in text[:-1]:
        return "pattern", "a full stop inside the sentence: an item holds one sentence"
    m = SHALL.search(text)
    before, after = text[:m.start()], text[m.end():-1]
    # step 2: the subject, the last piece before ` shall `
    if not before.endswith(" ") or not after.startswith(" ") or not after.strip():
        return "pattern", "no response after `shall`" if not after.strip() else \
            "`shall` does not stand between a subject and a response"
    if after[1:] != after[1:].strip(", "):
        return "pattern", "the response begins or ends with a comma or white space"
    pieces = before[:-1].split(", ")
    subject, earlier = pieces[-1], pieces[:-1]
    then = subject.lower().startswith("then ")
    rest = subject[5:] if then else subject
    if "," in subject or not rest.lower().startswith("the ") or not rest[4:].strip():
        return "pattern", "the subject is not `the <subject>`, with no comma"
    # step 3: the clauses
    clauses = []
    for piece in earlier:
        if not piece.strip():
            return "pattern", "an empty clause"
        word, _, body = piece.partition(" ")
        if piece != piece.strip(", ") or (word.lower() in CLAUSE_WORDS and body[:1] == ","):
            return "pattern", "a clause begins or ends with a comma or white space"
        if word.lower() in CLAUSE_WORDS or not clauses:
            clauses.append((word, [piece]))
        else:
            clauses[-1][1].append(piece)
    # each clause's pieces are joined once, so a clause of many pieces is read in linear time
    clauses = [(word, ", ".join(parts)) for word, parts in clauses]
    for word, clause in clauses:
        if word.lower() not in CLAUSE_WORDS:
            return "pattern", "the sentence opens with `%s`, which starts no clause (Where, " \
                "While, When, If)" % shown(word, 20)
        if not clause[len(word):].strip():
            return "pattern", "an empty clause"
    # step 4: the order of the clauses
    kinds = "".join(CLAUSE_WORDS[word.lower()] for word, _ in clauses)
    if not CLAUSE_ORDER.match(kinds):
        return "clause-order", "the clauses are not in the order Where, While, When or If"
    if then and "I" not in kinds:
        return "pattern", "`then` before the subject with no `If` clause"
    if "I" in kinds and not then:
        return "pattern", "an `If` clause with no `then` before the subject"
    # step 5: the letter case
    if not text[:1].isupper():
        return "pattern", "the sentence does not open with a capital"
    if m.group(0) != "shall":
        return "pattern", "`shall` is written in lower case"
    for at, (word, _) in enumerate(clauses):
        want = word.lower().capitalize() if at == 0 else word.lower()
        if word != want:
            return "pattern", "`%s` is written `%s`" % (shown(word, 20), want)
    if clauses:
        want = ("then the " if then else "the ")
        if not subject.startswith(want):
            return "pattern", "the subject opens `%s`, in lower case" % want.strip()
    elif not subject.startswith("The "):
        return "pattern", "the subject opens `The`"
    return None


# ---- the lint ----------------------------------------------------------------------------

def read_history(text, key=None):
    """The intake log's lines as objects; a Usage error names the line that cannot be read."""
    found = []
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()                # the file's final newline is no blank line
    for n, raw in enumerate(lines, 1):
        if not raw.strip():
            raise Usage("line %d is blank" % n, "bad_log")
        try:
            # a number too long to be a revision is read as None, so no interpreter's limit
            # on the length of a whole number decides whether the line can be read
            obj = json.loads(raw, parse_int=lambda s: int(s) if len(s) <= 20 else None)
        except (ValueError, RecursionError):
            raise Usage("line %d is not JSON" % n, "bad_log")
        if not isinstance(obj, dict) or obj.get("format") != INTAKE \
                or not isinstance(obj.get("ids"), dict) or not isinstance(obj.get("groups"), dict) \
                or not isinstance(obj.get("removed"), list) \
                or not all(isinstance(x, str) for x in obj["removed"]) \
                or not isinstance(obj.get("key"), str):
            raise Usage("line %d is no %s object" % (n, INTAKE), "bad_log")
        revision = obj.get("revision")
        if type(revision) is not int or not 1 <= revision <= LAST_REVISION:
            raise Usage("line %d has no revision, a whole number from 1 to %d"
                        % (n, LAST_REVISION), "bad_log")
        if key is not None and obj["key"] != key:
            raise Usage("line %d is of key `%s`, not the file's `%s`"
                        % (n, shown(obj["key"]), shown(key)), "bad_log")
        found.append(obj)
    return found


def read_proposals(data, key=None):
    """The proposals log's lines as objects, oldest first, from its bytes or its text; a Usage
    error names the line that cannot be read. Of each line it reads only what the answer lines
    are checked by: `format`, `key` and `id`; a record's `revision`, `against` and `proposed`;
    a close's `closed`, `as` and `text`. A line with `closed` is a close, any other a record."""
    if isinstance(data, bytes):
        try:
            data = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise Usage("line %d is not UTF-8" % (data.count(b"\n", 0, exc.start) + 1),
                        "bad_log")
    found = []
    lines = data.split("\n")
    if lines and lines[-1] == "":
        lines.pop()                # the file's final newline is no blank line
    for n, raw in enumerate(lines, 1):
        if not raw.strip():
            raise Usage("line %d is blank" % n, "bad_log")
        try:
            obj = json.loads(raw, parse_int=lambda s: int(s) if len(s) <= 20 else None)
        except (ValueError, RecursionError):
            raise Usage("line %d is not JSON" % n, "bad_log")
        if not isinstance(obj, dict) or obj.get("format") != PROPOSAL:
            raise Usage("line %d is no %s object" % (n, PROPOSAL), "bad_log")
        if not isinstance(obj.get("key"), str):
            raise Usage("line %d has no key" % n, "bad_log")
        if key is not None and obj["key"] != key:
            raise Usage("line %d is of key `%s`, not the file's `%s`"
                        % (n, shown(obj["key"]), shown(key)), "bad_log")
        if not isinstance(obj.get("id"), str) or kind_of(obj["id"]) != "proposal":
            raise Usage("line %d has no proposal's id, `P<n>`" % n, "bad_log")
        if "closed" in obj:
            if not isinstance(obj["closed"], str) or obj["closed"] not in CLOSE_WORDS:
                raise Usage("line %d closes with none of %s" % (n, ", ".join(CLOSE_WORDS)),
                            "bad_log")
            for name in ("as", "text"):
                if name in obj and not isinstance(obj[name], str):
                    raise Usage("line %d has `%s` that is no text" % (n, name), "bad_log")
        else:
            if type(obj.get("revision")) is not int or obj["revision"] < 1:
                raise Usage("line %d has no revision, a whole number above 0" % n, "bad_log")
            against = obj.get("against")
            if not isinstance(against, list) or not all(isinstance(x, str) for x in against):
                raise Usage("line %d has no `against`, a list of ids" % n, "bad_log")
            if obj.get("proposed") is not None and not isinstance(obj["proposed"], str):
                raise Usage("line %d has `proposed` that is neither text nor null" % n,
                            "bad_log")
        found.append(obj)
    return found


def _phrases(doc, item, findings):
    def hit(line, rule, words, level, message):
        if words:
            findings.append({"line": line, "level": level, "rule": rule, "id": item.id,
                             "message": message % ", ".join("`%s`" % w for w in words)})
    text = item.text
    hit(item.line, "phrase", [name for name, form in PHRASES if form.search(text)], "refused",
        "%s, a phrase the format refuses: say what is meant")
    hit(item.line, "vague", [name for name, form in VAGUE if form.search(text)], "warning",
        "%s, a vague word: give a number or a test")
    spans = [s for s in SPAN.findall(text) if any(c in s for c in "_(/.")]
    hit(item.line, "identifier", [shown(s, 30) for s in spans], "warning",
        "%s reads as a name in code; a requirement names behaviour")


def lint(doc, history=None, proposals=None):
    """Every finding of the file, parse's and the lint's, in line order; `history` is the
    intake log's lines as read_history() gives them, `proposals` the proposals log's lines as
    read_proposals() gives them, or None where no proposals log is read."""
    findings = list(doc.findings)
    if doc.stopped:
        return findings

    def add(line, rule, message, id_=None, level="refused"):
        findings.append({"line": line, "level": level, "rule": rule, "id": id_,
                         "message": message})

    for item in doc.sentences():
        found = read_sentence(item.text)
        if found:
            add(item.line, found[0], found[1], item.id)
    for item in doc.goals + doc.nongoals + doc.sentences() + doc.qualities:
        _phrases(doc, item, findings)
    for item in doc.goals:
        if not re.search(r"[0-9]", item.text):
            add(item.line, "goal-number", "%s holds no number to measure it by" % item.id,
                item.id, "warning")
    removed = doc.removed_ids()
    for q in doc.questions:
        absent = [id_ for id_ in q.named if id_ not in doc.defined and id_ not in doc.unread]
        if absent:
            add(q.line, "question-id", "%s names %s, which the file does not define"
                % (q.id, ", ".join(absent)), q.id)
    refused_answers = set()
    for a in doc.answered:
        if a.taken_as and a.taken_as not in doc.defined and a.taken_as not in doc.unread:
            add(a.line, "answered", "%s is taken as %s, which the file does not define"
                % (a.id, a.taken_as), a.id)
            refused_answers.add(a.line)
    if proposals is not None:
        _answers(doc, history or [], proposals, refused_answers, add)
    for r in doc.removed:
        if r.id in doc.defined:
            add(r.line, "removed-present", "%s has a removed line and is defined at line %d"
                % (r.id, doc.defined[r.id]), r.id)
    if history:
        at = doc.sections.get("Removed", max(len(doc.lines), 1))
        seen = set()
        for entry in history:
            for id_ in list(entry["groups"]) + list(entry["ids"]):
                if id_ in seen:
                    continue
                seen.add(id_)
                if id_ in doc.defined or id_ in removed or group_of(id_) in removed \
                        or id_ in doc.unread or group_of(id_) in doc.unread:
                    continue
                add(at, "history-missing", "%s, in revision %s, is neither in the file nor "
                    "on a removed line" % (shown(id_), shown(str(entry.get("revision")))), id_)
        gone = []
        for entry in history:
            for id_ in entry["removed"]:
                if id_ not in gone:
                    gone.append(id_)
        for id_ in gone:
            if id_ not in removed and group_of(id_) not in removed:
                add(at, "history-removed-line", "%s was removed at an earlier revision and its "
                    "removed line is gone" % shown(id_), id_)
            again = [(id_, doc.defined[id_])] if id_ in doc.defined else []
            if kind_of(id_) == "group":
                again += [(s.id, s.line) for s in doc.sentences() if group_of(s.id) == id_]
            for used, line in again:
                add(line, "history-reused", "%s was removed at an earlier revision and is "
                    "defined again" % used, used)
    findings.sort(key=lambda f: f["line"])
    return findings


def answer_close(answer, record):
    """The close an answer line gives its proposal: (word, as, text), with None where the close
    holds no `as` or no `text`. `answer` is the text after `- P<n>: `, as an intake line holds
    it; `record` is the proposal's record, or None. `taken` of a proposal that names one id
    closes `as` that id. An answer of another form is None."""
    m = ANSWER.match(answer) if isinstance(answer, str) else None
    if not m:
        return None
    if m.group(2) is not None:
        return ("taken", m.group(2), None)
    if m.group(3) is not None:
        return ("answered", None, m.group(3))
    if m.group(4) is not None:
        return ("declined", None, m.group(4))
    against = (record or {}).get("against") or []
    return ("taken", against[0] if len(against) == 1 else None, None)


def answered_by(history, record):
    """(line, (word, as, text)) of the earliest line of the intake log `history` above the
    record's revision whose `answered` gives the proposal an answer, or None: a line taken in
    at or below the revision at which the proposal was raised is no answer to it."""
    for line in history:
        if line["revision"] <= record["revision"]:
            continue
        answered = line.get("answered")
        answer = answered.get(record["id"]) if isinstance(answered, dict) else None
        close = answer_close(answer, record) if isinstance(answer, str) else None
        if close is not None:
            return line, close
    return None


def _earlier(history, records):
    """Each proposal of `records` (id: record) that a line of `history` answers already, by
    `answered_by`: id: (that line's revision, its answer as the line holds it)."""
    earlier = {}
    for p, record in records.items():
        found = answered_by(history, record)
        if found is not None:
            earlier[p] = (found[0]["revision"], found[0]["answered"][p])
    return earlier


def _answers(doc, history, proposals, skip, add):
    """Each answer line checked against the proposals log and the history input; one finding
    a line, none for a line in `skip`, which the file's own check refused already."""
    records, closes = {}, {}
    for line in proposals:
        (closes if "closed" in line else records).setdefault(line["id"], line)
    earlier, held = _earlier(history, records), {}     # id: the first revision
    for entry in history:
        for id_ in entry["ids"]:
            held.setdefault(id_, entry["revision"])
    texts = digests(doc)["ids"]
    for a in doc.answered:
        if a.line not in skip:
            why = _answer_fault(doc, a, records.get(a.id), closes.get(a.id), earlier.get(a.id),
                                held, texts)
            if why:
                add(a.line, "answered", why, a.id)


def _answer_fault(doc, a, record, close, earlier, held, texts):
    if record is None and close is None:
        return "%s is not in the proposals log" % a.id
    mine = answer_close(a.text, record)
    if close is not None:
        if close["closed"] == "removed":
            return "%s is closed `removed`: no answer line is given for it" % a.id
        if (close["closed"], close.get("as"), close.get("text")) == mine:
            return None
        return "%s is closed `%s` with another answer: give its answer or drop the line" \
            % (a.id, close["closed"])
    if earlier is not None:
        if answer_close(earlier[1], record) == mine:
            return None
        return "%s is answered at revision %d by `%s`: give that answer or drop the line" \
            % (a.id, earlier[0], shown(earlier[1]))
    if a.taken_as is not None:
        if record["against"]:
            return "%s names %s, so it is not `taken as` a new sentence: write `taken` or " \
                "`answered`" % (a.id, ", ".join(shown(i) for i in record["against"]))
        if a.taken_as in held:
            return "%s is taken as %s, which revision %d holds: `taken as` names a new " \
                "sentence" % (a.id, a.taken_as, held[a.taken_as])
        return None
    if mine[0] != "taken":
        return None
    if record.get("proposed") is None:
        return "%s has no proposed sentence to take: write `answered`" % a.id
    if not record["against"]:
        return "%s names no id to take its sentence: write `taken as <sentence>` for a new " \
            "sentence, or `answered`" % a.id
    want = digest(record["proposed"])
    for id_ in record["against"]:
        if id_ in doc.unread:
            continue
        if id_ not in texts:
            return "%s names %s, which the file does not define: write `answered`" \
                % (a.id, shown(id_))
        if texts[id_] != want:
            return "%s's text is not the proposed sentence of %s: write `answered`" \
                % (shown(id_), a.id)
    return None


def digests(doc):
    """The parts an intake line holds: ids and groups to their digests, each question's
    named ids, the removed ids and the answers."""
    ids = {}
    for item in doc.goals + doc.nongoals + doc.sentences() + doc.qualities:
        ids[item.id] = digest(item.text)
    groups = {}
    for g in doc.groups:
        lines = [g.priority_line or ""] + [ln for ex in g.examples for ln in ex.lines]
        groups[g.id] = digest("\n".join(lines))
    return {
        "ids": ids, "groups": groups,
        "questions": dict((q.id, list(q.named)) for q in doc.questions),
        "removed": doc.removed_ids(),
        "answered": dict((a.id, a.text) for a in doc.answered),
    }


# ---- the program -------------------------------------------------------------------------

def read_bytes(path, what):
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError as exc:
        raise Usage("%s: cannot read the %s (%s)" % (shown(path, None), what,
                    exc.strerror or exc.__class__.__name__), "bad_file")


def read_text(path, what):
    data = read_bytes(path, what)
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Usage("%s: the %s is not UTF-8 (byte %d)" % (shown(path, None), what, exc.start + 1),
                    "bad_file")


def report(path, doc, findings, as_json):
    refused = sum(1 for f in findings if f["level"] == "refused")
    warned = len(findings) - refused
    if as_json:
        revision = doc.value("revision")
        obj = {"schema": SCHEMA, "ok": True, "tool": "spec", "file": path,
               "key": doc.value("key"), "title": doc.value("title"),
               "revision": int(revision) if revision and REVISION.match(revision) else revision,
               "status": doc.value("status"), "refused": refused, "warned": warned,
               "findings": findings}
        if not refused:
            obj.update(digests(doc))
        return json.dumps(obj, ensure_ascii=True) + "\n"
    name = shown(path, None)
    lines = []
    for f in findings:
        lines.append("%s:%d: %s%s: %s" % (name, f["line"], "warning: " if f["level"] == "warning"
                                          else "", f["rule"], f["message"]))
    if refused:
        lines.append("reqlint: %s: %d refused, %d warned" % (name, refused, warned))
    else:
        lines.append("reqlint: %s: ok, revision %s, %s, %d sentences%s"
                     % (name, shown(doc.value("revision") or ""),
                        shown(doc.value("status") or ""), len(doc.sentences()),
                        ", %d warned" % warned if warned else ""))
    return "\n".join(lines) + "\n"


def write(stream, text):
    """`text` written as UTF-8 whatever the locale: as bytes to the stream's buffer where it
    has one, else through the stream with `backslashreplace` for what its encoding lacks."""
    buffer = getattr(stream, "buffer", None)
    if buffer is not None:
        stream.flush()
        buffer.write(text.encode("utf-8", "backslashreplace"))
        buffer.flush()
        return
    encoding = getattr(stream, "encoding", None)
    if encoding:
        text = text.encode(encoding, "backslashreplace").decode(encoding)
    stream.write(text)


class Arguments:
    """Separate file names from flags before selecting help or an error format."""

    def __init__(self, argv):
        self.files, self.logs = [], {}
        self.as_json = self.help = False
        self.version = argv == ["--version"]
        self.error = None
        words = iter(argv)
        positional = False
        for word in words:
            name, equals, value = word.partition("=")
            if positional or not word.startswith("-") or word == "-":
                self.files.append(word)
            elif word == "--":
                positional = True
            elif word in ("-h", "--help"):
                self.help = True
            elif word == "--json" and not self.as_json:
                self.as_json = True
            elif name in ("--history", "--proposals"):
                if not equals:
                    value = next(words, None)
                if name in self.logs:
                    self.error = self.error or "%s is given twice; reqlint.py --help" % name
                if value is None:
                    what = "an intake" if name == "--history" else "a proposals"
                    self.error = self.error or "%s names %s log" % (name, what)
                self.logs[name] = value
            else:
                self.error = self.error or "no option `%s`; reqlint.py --help" % shown(word, 40)


def main(argv=None, out=None, err=None, *, default_proposals=None):
    """The program: the exit code; stdout and stderr are plain text in UTF-8."""
    if argv is None:
        argv = sys.argv[1:]
    args = argv if isinstance(argv, Arguments) else Arguments(list(argv))
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    as_json = args.as_json
    try:
        if args.help:
            write(out, HELP)
            return 0
        if args.version:
            write(out, "reqlint %s\n" % FORMAT)
            return 0
        if args.error:
            raise Usage(args.error)
        if len(args.files) > 1:
            raise Usage("one requirements file at a time; reqlint.py --help")
        path = args.files[0] if args.files else None
        log = args.logs.get("--history")
        proposals_log = args.logs.get("--proposals")
        if path is None:
            raise Usage("name a requirements file; reqlint.py --help")
        text = read_text(path, "requirements file")
        log_text = read_text(log, "intake log") if log is not None else None
        doc = parse(text)
        # a log's key is compared only with a key of the right form, so a file with a bad key
        # shows its `key` finding
        key = doc.value("key")
        key = key if key and KEY_VALUE.match(key) else None
        if proposals_log is None and default_proposals is not None:
            proposals_log = default_proposals(path, key)
        proposals_data = (read_bytes(proposals_log, "proposals log")
                          if proposals_log is not None else None)
        history = proposals = None
        if log_text is not None:
            try:
                history = read_history(log_text, key)
            except Usage as exc:
                raise Usage("%s: %s" % (shown(log, None), exc.message), exc.code)
        if proposals_data is not None:
            try:
                proposals = read_proposals(proposals_data, key)
            except Usage as exc:
                raise Usage("%s: %s" % (shown(proposals_log, None), exc.message), exc.code)
        findings = lint(doc, history, proposals)
        write(out, report(path, doc, findings, as_json))
        return 1 if any(f["level"] == "refused" for f in findings) else 0
    except Usage as exc:
        if as_json:
            write(out, json.dumps({"schema": SCHEMA, "ok": False, "tool": "spec",
                                   "error": {"code": exc.code, "message": exc.message,
                                             "remedy": None}}, ensure_ascii=True) + "\n")
        write(err, "reqlint: %s\n" % exc.message)
        return 2


if __name__ == "__main__":
    sys.exit(main())
