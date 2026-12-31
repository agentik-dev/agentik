"""The preferences log, its fold, the generated file and its lint, as a library (d50).

A preference is one short paragraph of `PREFERENCES.md`: which of two reasonable choices
the owner prefers, why, where it applies and where it yields, under the identifier
`P<n>`. It guides a design and binds nothing. The file is generated from
`preferences/log.jsonl`, one JSON object per line and one line per event, so the log
holds every earlier wording and a hand edit of the file is found. The verbs `prefer`
and `prefs` (d55, `format2_prefs`) call it; `append` is its one write.
"""

import collections
import datetime
import json
import os
import re

from . import common
from .common import Refusal
from .vocab import MARKDOWN_CODE_SPAN, in_order_aside

__all__ = ["Unreadable", "Preference", "State", "KINDS", "read", "line", "append", "fold",
           "render", "check", "next_id", "lint", "warnings", "PREAMBLE"]

KINDS = ("add", "reword", "reverse", "retire", "confirm")
# The one order of a line's keys; `line` leaves an absent key out.
KEYS = ("event", "id", "kind", "date", "section", "title", "text", "replaces", "source")
# R2: what a line of each kind holds beside `id`, `date` and `source`, and which of the
# paragraph's parts it may change; a `reword` holds at least one of its three.
# d57 R1: a `confirm` holds nothing more and changes no part; it moves `revised` alone.
HOLDS = {"add": ("section", "title", "text"), "reword": (), "reverse": ("title", "text"),
         "retire": (), "confirm": ()}
CHANGES = {"add": ("section", "title", "text"), "reword": ("section", "title", "text"),
           "reverse": ("title", "text"), "retire": (), "confirm": ()}
# d57 R1: the keys a `confirm` line never holds
UNCONFIRMED = ("section", "title", "text", "replaces")
# s4d R3: the keys every line holds, and the keys a line of each kind may hold beside them
COMMON = ("event", "id", "kind", "date", "source")
MAY_HOLD = {"add": ("section", "title", "text", "replaces"), "reword": CHANGES["reword"],
            "reverse": CHANGES["reverse"], "retire": (), "confirm": ()}
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
IDENT = re.compile(r"P[1-9][0-9]*\Z")
REPLACES = re.compile(r"(?:user|tree):P[1-9][0-9]*\Z")
# RFC 2119's keywords in capitals belong to the ledger's statements, never to a preference.
# A keyword is bounded by a character that is not an ASCII letter or digit, so `_MUST_`,
# `*SHOULD*` and `MUST_NOT` count, and `MUSTARD` does not.
KEYWORD = re.compile(r"(?<![A-Za-z0-9])(?:MUST\s+NOT|SHOULD\s+NOT|MUST|SHOULD|MAY)"
                     r"(?![A-Za-z0-9])")
EVEN_OVER = re.compile(r"\beven\s+over\b", re.IGNORECASE)
# The warnings' bounds: words in a paragraph, preferences in force, bytes of the file.
WORDS, COUNT, BYTES = 120, 15, 8192
DONE_TO = {"reword": "reworded", "reverse": "reversed", "retire": "retired",
           "confirm": "confirmed"}
LINES = re.compile(r"[^\n]*\n|[^\n]+\Z")
BREAK = re.compile(r"[ \t]*(?:\r\n|\r|\n)\s*")
# s4d R2: the line ends `str.splitlines` splits on beside CR and LF, which BREAK does not
# join, so a title or a text that holds one is refused
OTHER_BREAK = re.compile("[\u2028\u2029\x85\x0b\x0c\x1c\x1d\x1e]")
# The tool's own text under the heading, the design's three sentences on one line.
PREAMBLE = ("Guidance for design work, not rules. A design may depart from a paragraph below "
            "when its ADR names the paragraph in `departs-from` and gives the reason. What "
            "binds is in `DECISIONS.md`.")

# A paragraph in force; `revised` is the date of the last line that changed it; d57 review
# r1 B1: `confirmed` is True when that line is a `confirm`.
Preference = collections.namedtuple("Preference", "id section title text replaces revised "
                                    "confirmed", defaults=(False,))
# The log folded: `live` {id: Preference}, `retired` a set of identifiers, `sections` the
# names in the order the log first names them, `revised` the last line's date or None.
State = collections.namedtuple("State", "live retired sections revised")


class Unreadable(Refusal):
    """A line of the log that is not a `prefer` object of a known kind; `lineno` from 1."""

    def __init__(self, path, lineno, why):
        Refusal.__init__(self, "%s:%d: %s" % (path, lineno, why))
        self.lineno = lineno


def _universal(text):
    """`text` with its line ends as a file read in text mode gives them."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _text(path):
    """The text of the log at `path`, as `read_text` gives it; d55 review r1 N1: bytes that
    are not UTF-8 are Unreadable at the number of their line, not a byte position."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
    except OSError as exc:
        raise Refusal("%s: unreadable: %s" % (path, exc)) from exc
    try:
        return _universal(raw.decode("utf-8"))
    except UnicodeDecodeError as exc:
        before = _universal(raw[:exc.start].decode("utf-8", "replace"))
        raise Unreadable(path, before.count("\n") + 1, "not UTF-8: the byte 0x%02x"
                         % raw[exc.start]) from exc


def read(path):
    """The events of the log at `path`, in file order; a missing file is no events."""
    if not os.path.exists(path):
        return []
    rows = _text(path).split("\n")
    if rows and rows[-1] == "":
        rows.pop()
    events = []
    for lineno, row in enumerate(rows, 1):
        try:
            event = json.loads(row)
        except ValueError as exc:
            raise Unreadable(path, lineno, "not JSON: %s" % exc) from exc
        if not isinstance(event, dict):
            raise Unreadable(path, lineno, "not a JSON object")
        if event.get("event") != "prefer":
            raise Unreadable(path, lineno, "the event is %r, not 'prefer'" % event.get("event"))
        if event.get("kind") not in KINDS:
            raise Unreadable(path, lineno, "the kind %r is none of %s"
                             % (event.get("kind"), ", ".join(KINDS)))
        events.append(event)
    return events


def line(event):
    """The one text of `event` as a log line, without its newline: the keys in KEYS order,
    an absent key or one whose value is None left out, compact separators, non-ASCII kept."""
    unknown = sorted(set(event) - set(KEYS))
    if unknown:
        raise ValueError("a preferences line holds no key %s" % ", ".join(unknown))
    ordered = [(key, event[key]) for key in KEYS if event.get(key) is not None]
    return json.dumps(dict(ordered), ensure_ascii=False, separators=(",", ":"))


def _given(event, key):
    """True when `event` holds `key` as a string that is not blank."""
    value = event.get(key)
    return isinstance(value, str) and value.strip() != ""


def _holds(event, key):
    """True when `event` holds `key`; a section present in any form counts, since
    `_bad_section` judges its value."""
    return key in event if key == "section" else _given(event, key)


def _section(name):
    """A section name as stored and rendered: stripped, each run of blanks one blank."""
    return " ".join(name.split())


def _bad_section(event):
    """The sentence refusing `event`'s section, or None: a section name is one line of
    text that is not blank."""
    if "section" not in event:
        return None
    name = event["section"]
    if isinstance(name, str) and name.strip() and name.splitlines() == [name]:
        return None
    return "The section %r is not one line of text, which a section name is." % (name,)


def _calendar(value):
    """True when `value` is a calendar date written YYYY-MM-DD."""
    if not isinstance(value, str) or not DATE.match(value):
        return False
    try:
        datetime.date(*(int(part) for part in value.split("-")))
    except ValueError:
        return False
    return True


def _dated(event):
    """True when `event`'s date is a calendar date written YYYY-MM-DD."""
    return _calendar(event.get("date"))


def _short(event):
    """The sentence naming what `event`, of a known kind, lacks of what R2 says it holds,
    or None."""
    kind = event["kind"]
    lacks = [key for key in ("id",) + HOLDS[kind] + ("source",) if not _holds(event, key)]
    if not _dated(event):
        lacks.append("a date written YYYY-MM-DD")
    if kind == "reword" and not any(_holds(event, key) for key in CHANGES[kind]):
        lacks.append("one of section, title and text")
    if not lacks:
        return None
    named = lacks[0] if len(lacks) == 1 else ", ".join(lacks[:-1]) + " and " + lacks[-1]
    return "This %s line lacks %s, which a line of its kind holds." % (kind, named)


class _Fold:
    """The log folded so far, one event at a time, so `check` and `lint` read each event
    against the state before it without folding the log again."""

    def __init__(self):
        self.live, self.retired, self.issued, self.sections = {}, set(), set(), []
        self.revised = None

    def apply(self, event):
        """Apply `event` when it can apply: an add of an identifier not yet issued, or a
        reword, reverse, retire or confirm of one in force. Any other event changes only
        `revised`.
        A part the event lacks is kept as it was; `check` refuses such a line."""
        self.revised = event.get("date")
        ident, kind = event.get("id"), event.get("kind")
        if not isinstance(ident, str) or not IDENT.match(ident) or kind not in KINDS:
            return
        if kind == "add":
            if ident in self.issued:
                return
            self.issued.add(ident)
            self.live[ident] = {"section": None, "title": "", "text": "",
                                "replaces": event["replaces"] if _given(event, "replaces")
                                else None}
        elif ident not in self.live:
            return
        elif kind == "retire":
            del self.live[ident]
            self.retired.add(ident)
            return
        paragraph = self.live[ident]
        paragraph.update((key, _section(event[key]) if key == "section" else event[key])
                         for key in CHANGES[kind] if _given(event, key))
        paragraph["revised"] = event.get("date")
        paragraph["confirmed"] = kind == "confirm"
        if paragraph["section"] and paragraph["section"] not in self.sections:
            self.sections.append(paragraph["section"])

    def state(self):
        live = dict((ident, Preference(ident, p["section"], p["title"], p["text"],
                                       p["replaces"], p["revised"], p["confirmed"]))
                    for ident, p in self.live.items())
        return State(live, set(self.retired), list(self.sections), self.revised)


def _folded(events):
    acc = _Fold()
    for event in events:
        acc.apply(event)
    return acc


def fold(events):
    """The State of the log `events`. An event that cannot apply is passed over, as `lint`
    names it: a second add of an identifier, or a change to one not in force."""
    return _folded(events).state()


def _number(ident):
    return int(ident[1:])


def one_line(text: str) -> str:
    return BREAK.sub(" ", text or "")


def _rendered(state):
    """The file of a log with at least one event, from its State."""
    out = ["---", "revised: %s" % (state.revised or ""), "---", "# Preferences", "", PREAMBLE]
    for section in state.sections:
        idents = sorted((ident for ident, p in state.live.items() if p.section == section),
                        key=_number)
        if not idents:
            continue
        out += ["", "## %s" % section]
        for ident in idents:
            p = state.live[ident]
            tail = " (in place of %s)" % p.replaces if p.replaces else ""
            # s4d R2, c3 R1, c3 r1 N1: one stop after the tail, the title's own `?` or `.`
            title = one_line(p.title).rstrip()
            stop = title[-1] if title.endswith(("?", ".")) else "."
            title = title[:-1] if title.endswith(("?", ".")) else title
            out += ["", "**%s. %s%s%s** %s" % (ident, title, tail, stop, one_line(p.text))]
    return "\n".join(out) + "\n"


def render(events):
    """The whole of PREFERENCES.md as the log `events` renders it; no events, no text.
    Sections come in `fold`'s order, one with no paragraph in force is not written, and the
    paragraphs of a section come by the number of their identifier, each on one line."""
    if not events:
        return ""
    return _rendered(fold(events))


def _refusals(acc, event):
    """Each sentence refusing `event` against the log folded into `acc`, or []."""
    if not isinstance(event, dict) or event.get("event") != "prefer":
        found = event.get("event") if isinstance(event, dict) else event
        return ["A preferences line is an object whose event is prefer, and this one's is %r."
                % (found,)]
    kind = event.get("kind")
    if kind not in KINDS:
        return ["The kind %r is none of add, reword, reverse, retire and confirm." % (kind,)]
    refusals = []
    held = [key for key in UNCONFIRMED if key in event] if kind == "confirm" else []
    if held:
        refusals.append("A confirm line holds id, date and source alone, and this one holds "
                        "%s." % " and ".join(held))
    unknown = sorted(str(key) for key in event if key not in KEYS)
    if unknown:
        refusals.append("A preferences line holds no key %s; its keys are %s."
                        % (", ".join(unknown), ", ".join(KEYS)))
    extra = [key for key in KEYS if key in event and key not in COMMON + MAY_HOLD[kind]]
    if extra and kind != "confirm":
        holds = ("beside %s, it holds %s" % (_and(COMMON), _and(MAY_HOLD[kind]))
                 if MAY_HOLD[kind] else "it holds %s alone" % _and(COMMON))
        refusals.append("A %s line holds no %s; %s." % (kind, _and(extra), holds))
    short = _short(event)
    if short:
        refusals.append(short)
    # review r1 N1: compared only against a calendar date on the line ahead
    if _dated(event) and _calendar(acc.revised) and event["date"] < acc.revised:
        refusals.append("The date %s is before %s, the date of the line ahead of it; a line "
                        "is dated on or after the line before it." % (event["date"], acc.revised))
    # review r1 B2: an id that is not a string is never looked up; `_short` names it lacking
    if (kind == "reword" and _given(event, "id") and event["id"] in acc.live
            and _unchanged(acc.live[event["id"]], event)):
        refusals.append("This reword of %s changes nothing; a reword changes the section, the "
                        "title or the text." % event["id"])
    # c3 r1 N5: only a kind that may hold section has it judged; another's is refused above
    section = _bad_section(event) if "section" in MAY_HOLD[kind] else None
    if section:
        refusals.append(section)
    ident = event.get("id")
    if _given(event, "id"):
        if not IDENT.match(ident):
            refusals.append("%s is not an identifier, which is P and a number from 1." % ident)
        elif kind == "add" and ident in acc.issued:
            refusals.append("%s was issued already%s, and an identifier is never issued twice."
                            % (ident, " and is retired" if ident in acc.retired else ""))
        elif kind != "add" and ident not in acc.live:
            refusals.append("%s is not in force, so it cannot be %s." % (ident, DONE_TO[kind]))
    for key in ("title", "text"):
        if isinstance(event.get(key), str):
            found = KEYWORD.search(in_order_aside(event[key]))
            if found:
                refusals.append("The %s holds %s in capitals, a keyword of the ledger's "
                                "statements that a preference does not use."
                                % (key, " ".join(found.group(0).split())))
            other = OTHER_BREAK.search(event[key])
            if other:
                refusals.append("The %s holds U+%04X, a line end the file does not join; "
                                "write a newline or a space." % (key, ord(other.group(0))))
    if isinstance(event.get("title"), str) and "**" in event["title"]:
        refusals.append("The title holds **, which would end the bold of the rendered title.")
    # c3 R2: only a kind that may hold replaces has it judged; another kind's is refused above
    if "replaces" in event and "replaces" in MAY_HOLD[kind] and not (
            isinstance(event["replaces"], str) and REPLACES.match(event["replaces"])):
        refusals.append("replaces %r names no preference of a file above, which is written "
                        "user:P<n> or tree:P<n>." % (event["replaces"],))
    return refusals


def _and(names):
    """`names` written as a list: `a`, `a and b`, `a, b and c`."""
    names = list(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _unchanged(paragraph, event):
    """s4d R3: True when the reword `event` gives at least one part and each part it gives
    is the paragraph's as it stands, a section compared as it is stored."""
    given = [key for key in CHANGES["reword"] if _given(event, key)]
    return bool(given) and all(
        (_section(event[key]) if key == "section" else event[key]) == paragraph[key]
        for key in given)


def _paragraph_warnings(ident, p):
    """Each sentence warning of the paragraph `p` in force under `ident`. s4d R1: the count
    is of the text's words, a code span's among them; the phrase is looked for in the title
    and the text, in each stretch between code spans, so a span never joins the words on
    either side of it (review r1 B1)."""
    warnings = []
    words = len(p["text"].split())
    if words > WORDS:
        warnings.append("%s is %d words, past %d: shorten it or split it."
                        % (ident, words, WORDS))
    if not any(EVEN_OVER.search(stretch) for part in (p["title"], p["text"])
               for stretch in MARKDOWN_CODE_SPAN.split(part or "")[::2]):
        warnings.append("%s lacks the words \"even over\", so it names no choice it is "
                        "preferred over." % ident)
    return warnings


def _warnings(acc, event):
    """Each sentence warning of the log folded into `acc`, `event` applied last."""
    warnings = []
    ident = event["id"]
    if event["kind"] not in ("retire", "confirm"):    # d57 review r1 N3: no wording drafted
        warnings += _paragraph_warnings(ident, acc.live[ident])
    return warnings + _set_warnings(acc)


def warnings(events):
    """d55 R4: each sentence warning of the set in force of the log `events`: each
    paragraph's, in the order of its identifier, then the count's and the file's."""
    acc = _folded(events)
    found = []
    for ident in sorted(acc.live, key=_number):
        found += _paragraph_warnings(ident, acc.live[ident])
    return found + _set_warnings(acc)


def _set_warnings(acc):
    """The count's and the file's warnings of the log folded into `acc`."""
    warnings = []
    if len(acc.live) > COUNT:
        warnings.append("%d preferences are in force, past %d: merge or retire one."
                        % (len(acc.live), COUNT))
    size = len(_rendered(acc.state()).encode("utf-8"))
    if size > BYTES:
        warnings.append("The file renders to {:,} bytes, past {:,}: merge or retire a "
                        "preference.".format(size, BYTES))
    return warnings


def check(events, event, rules=None):
    """(refusals, warnings) of `event` appended to the log `events`, each one sentence.
    A refused event is not applied, so it has no warnings. `rules` is kept for a later
    vocabulary check and not read here. c3 R5, c3 r1 B1: a line ahead dated after today is
    one warning; `prefer` dates the new line no earlier than it."""
    acc, today = _folded(events), common.today_iso()
    refusals = _refusals(acc, event)
    if refusals:
        return refusals, []
    early = (["The line ahead of it is dated %s, after today, %s; this line is dated %s to keep "
              "the log in date order." % (acc.revised, today, event["date"])]
             if _calendar(acc.revised) and acc.revised > today else [])
    acc.apply(event)
    return [], early + _warnings(acc, event)


def next_id(events):
    """`P<n>`, one past the highest number the log `events` has issued; `P1` on none."""
    return "P%d" % (max([_number(ident) for ident in _folded(events).issued] or [0]) + 1)


def lint(file_text, events):
    """The problems of PREFERENCES.md's text `file_text` against the log `events`: none when
    the file equals its render (I6), else one naming the first line that differs; then one
    per event that `check` would have refused when it was appended, in log order."""
    problems = []
    want = render(events)
    if file_text != want:
        have, wanted = LINES.findall(file_text), LINES.findall(want)
        first = next((n for n, (a, b) in enumerate(zip(have, wanted)) if a != b),
                     min(len(have), len(wanted)))
        problems.append("PREFERENCES.md differs from its render from the log at line %d, and "
                        "the next render overwrites a hand edit." % (first + 1))
    acc = _Fold()
    for number, event in enumerate(events, 1):
        refusals = _refusals(acc, event)
        if refusals:
            problems.append("The log line %d (%s, %s) would have been refused: %s"
                            % (number, event.get("id"), event.get("kind"), " ".join(refusals)))
        acc.apply(event)
    return problems


def append(path, event):
    """Append `event`'s line and a newline to the log at `path`; onto a log whose last line
    lacks its newline, a newline first, so that line stays one event. s4d R2: a Refusal,
    with nothing written, for a line UTF-8 cannot encode and for a folder that is missing;
    c3 R3: for a file where a folder of the path is, and for a path that is a folder."""
    text = line(event)
    try:
        data = (text + "\n").encode("utf-8")
    except UnicodeEncodeError as exc:
        raise Refusal("The line %s holds U+%04X, which UTF-8 cannot encode; nothing is "
                      "written." % (text.encode("utf-8", "backslashreplace").decode("utf-8"),
                                    ord(exc.object[exc.start]))) from exc
    folder = os.path.dirname(os.path.abspath(path))
    # c3 R3: the nearest part of the path that exists names a file parent as a file
    found = folder
    while not os.path.exists(found) and os.path.dirname(found) != found:
        found = os.path.dirname(found)
    if os.path.exists(found) and not os.path.isdir(found):
        raise Refusal("The path %s is a file, not a folder, so the preferences log cannot "
                      "be written; nothing is written." % found)
    if not os.path.isdir(folder):
        raise Refusal("The folder %s does not exist, so the preferences log cannot be "
                      "written; nothing is written." % folder)
    if os.path.isdir(path):
        raise Refusal("The path %s is a folder, not a file, so the preferences log cannot "
                      "be written; nothing is written." % os.path.abspath(path))
    with open(path, "ab+") as handle:
        handle.seek(0, os.SEEK_END)
        if handle.tell():
            handle.seek(-1, os.SEEK_END)
            if handle.read(1) != b"\n":
                data = b"\n" + data
        handle.write(data)
