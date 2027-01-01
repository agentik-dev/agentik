"""The spec store's log, its fold, the citation resolver, the acceptance check and the lint.

`spec/log.jsonl` holds one JSON object a line, an `accept` or a `reject` event, its keys in
the order `event`, `spec`, `date`, `digest`, `adds`, `retires`, `source`; an `adopt` line,
which `agentik spec adopt` writes with those keys and `as`, the ledger event it takes over
(`accept`, `import` or `convert`), and which the fold reads as that event; or a milestone's
`milestone-open` or `milestone-accept` line, which no record's fold reads. The digest is
`record.digest` of the record file. A record directly in `spec/` counts when the log has an
accept line and no reject line for it; the statements it adds are in force until a later
record removes them. The lint holds five invariants:

- I1. A record outside `proposed/` has one digest line, and its file has that digest; the
  line's `adds` and `retires` are what its file adds and removes. The one exception is a
  conversion: an `adopt` line read as `convert`, after one read as `import` that adds `N.0`
  alone, takes the digest over and retires `N.0` alone.
- I2. Every record file outside `proposed/` has such a line and every line has its file,
  named `NNNN-<slug>.md`.
- I3. A number is taken once across `spec/` and `spec/proposed/`; a statement is added once,
  by its own record.
- I4. A statement is removed at most once, by another record, and was in force when that
  record was accepted; the one exception is a conversion's removal of its own record's `N.0`.
- I5. `SPEC.md` equals its render.

The lint also names a milestone opened twice or accepted twice, an accept line whose milestone
no earlier line opens, and an accept line whose `log` is not below its own line number.

The library keeps the ledger tool's function and attribute names where it copies them
(`records` for that tool's ADRs). It reads no file of that tool. Standard library, Python 3.9.
"""

import json
import os
import re
from typing import NamedTuple

from . import record as rec

LOG = "log.jsonl"
VIEW = "SPEC.md"
PROPOSED = "proposed"
EVENTS = ("accept", "reject")
# the line `adopt` writes, and the ledger events its `as` names, read as the source's fold
# reads them
ADOPT = "adopt"
AS = ("accept", "import", "convert")
# a milestone's two events, which no record's fold reads
MILESTONE_EVENTS = ("milestone-open", "milestone-accept")
# the highest milestone number, 9 digits as in a `@milestone-M` tag
MILESTONE_MAX = 999999999
# what a milestone line's title, source or date never holds: a C0 control character, DEL,
# NEL or a Unicode line or paragraph separator
CONTROL = re.compile("[\x00-\x1f\x7f\x85\u2028\u2029]")
# a line's keys in this order, a milestone line's among them; any other key follows them in
# the order the event holds it
ORDER = ("event", "spec", "milestone", "date", "digest", "title", "adds", "retires", "source",
         "as", "commits", "log")
RECORD_FILE = re.compile(r"^[0-9][^/]*\.md$")
WHOLE_RECORD = re.compile(r"^[1-9][0-9]{0,8}\Z")
LEADING = re.compile(r"^([0-9]+)")
MAX_NUMBER = 999999999
# json's short escapes (`\n`, `\t`, ...) after an even run of backslashes, and the characters
# a line break is read at that json keeps raw with `ensure_ascii=False`
SHORT_ESCAPE = re.compile(r"(?<!\\)((?:\\\\)*)\\([bfnrt])")
SHORT = {"b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}
RAW_BREAK = re.compile("[\x00-\x1f\x85  ]")
TITLE = "# Spec\n"
COMMENT = ("<!-- Generated from spec/ by `agentik spec render`; never edit this file. -->")
IN_FORCE = "## In force\n"


class Unreadable(ValueError):
    """A log line that is no event of this store (`line` 1-based), or a record file that
    cannot be read or decoded (`line` None)."""

    def __init__(self, path, line, message):
        self.path, self.line, self.message = path, line, message
        super().__init__("%s:%d: %s" % (path, line, message) if line is not None
                         else "%s: %s" % (path, message))


def read(path, blanks=None):
    """The events of the log at `path`, in file order; a missing file holds none. A line is
    read up to `\\n` alone and left to `json.loads`, so a `\\r` before it and a line break of
    another kind inside a string are read; one that is not a JSON object, gives a key twice
    or names an event other than `accept`, `reject` and a milestone's two is `Unreadable`; a
    milestone line is read as `_milestone` reads it. A blank line is
    skipped and its number added to `blanks` when given."""
    if not os.path.exists(path):
        return []
    with open(path, "rb") as handle:
        parts = handle.read().split(b"\n")
    if parts[-1] == b"":
        parts.pop()
    events = []
    for number, data in enumerate(parts, 1):
        try:
            raw = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise Unreadable(LOG, number, "not UTF-8 (byte %d)" % (exc.start + 1)) from exc
        if not raw.strip():
            if blanks is not None:
                blanks.append(number)
            continue
        events.append(parse_event(number, raw))
    return events


def parse_event(number: int, raw: str) -> dict:
    """Decode and validate one log line, reporting its one-based position."""
    try:
        event = json.loads(raw, object_pairs_hook=unique_fields)
    except DuplicateKey as exc:
        raise Unreadable(LOG, number, "the key %r is given twice" % exc.args[0]) from exc
    except ValueError as exc:
        raise Unreadable(LOG, number, "not JSON (%s)" % exc) from exc
    if not isinstance(event, dict):
        raise Unreadable(LOG, number, "not a JSON object")
    if event.get("event") in MILESTONE_EVENTS:
        return _milestone(number, event)
    if event.get("event") not in EVENTS + (ADOPT,):
        raise Unreadable(LOG, number, "the event %r is not one of %s"
                         % (event.get("event"), ", ".join(EVENTS + (ADOPT,) + MILESTONE_EVENTS)))
    if event["event"] == ADOPT and not isinstance(event.get("as"), str):
        raise Unreadable(LOG, number, "an adopt line needs `as`, the event it takes over")
    spec = event.get("spec")
    if isinstance(spec, bool) or not isinstance(spec, int) or not 1 <= spec <= MAX_NUMBER:
        raise Unreadable(LOG, number, "spec must be a number from 1 to %d" % MAX_NUMBER)
    if not isinstance(event.get("digest"), str) or not event["digest"].startswith("sha256:"):
        raise Unreadable(LOG, number, "an %s line needs a `sha256:` digest" % event["event"])
    if not isinstance(event.get("date"), str):
        raise Unreadable(LOG, number, "an %s line needs a date" % event["event"])
    for key in ("adds", "retires"):
        value = event.get(key, [])
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise Unreadable(LOG, number, "%s must be a list of statement ids" % key)
    if "source" in event and not isinstance(event["source"], str):
        raise Unreadable(LOG, number, "source must be a string")
    return event


def is_count(value: object) -> bool:
    """True when `value` is an integer from 0; a boolean is no integer."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _milestone(number, event):
    """A `milestone-open` or `milestone-accept` line, or `Unreadable` at `number`."""
    kind = event["event"]
    if not is_count(event.get("milestone")) or event["milestone"] > MILESTONE_MAX:
        raise Unreadable(LOG, number, "milestone must be an integer from 0 of at most 9 "
                         "digits, not %r" % (event.get("milestone"),))
    if not isinstance(event.get("date"), str):
        raise Unreadable(LOG, number, "a %s line needs a date" % kind)
    for key in ("title", "source", "date"):
        if isinstance(event.get(key), str) and CONTROL.search(event[key]):
            raise Unreadable(LOG, number, "the %s of a %s line holds a control character"
                             % (key, kind))
    if kind == "milestone-open":
        if not isinstance(event.get("title"), str) or not event["title"].strip():
            raise Unreadable(LOG, number, "a milestone-open line needs a title that is not "
                             "blank")
        return event
    if not isinstance(event.get("digest"), str) or not event["digest"].startswith("sha256:"):
        raise Unreadable(LOG, number, "a milestone-accept line needs a `sha256:` digest")
    if not isinstance(event.get("source"), str):
        raise Unreadable(LOG, number, "a milestone-accept line needs a source")
    if not is_count(event.get("log")):
        raise Unreadable(LOG, number, "log must be an integer from 0, not %r"
                         % (event.get("log"),))
    commits = event.get("commits")
    if not isinstance(commits, dict) or not all(value is None or isinstance(value, str)
                                                for value in commits.values()):
        raise Unreadable(LOG, number, "commits must be an object whose values are strings "
                         "or null")
    return event


class DuplicateKey(Exception):
    """A JSON object that gives one key twice."""


def unique_fields(pairs):
    found = {}
    for key, value in pairs:
        if key in found:
            raise DuplicateKey(key)
        found[key] = value
    return found


def line(event):
    """The one text of `event` as a log line: keys in `ORDER`, then any other key in the
    order `event` holds it, compact separators, non-ASCII kept, every C0 control character
    and every character a line break is read at written as a `\\uXXXX` escape."""
    keys = [key for key in ORDER if key in event]
    keys += [key for key in event if key not in ORDER]
    text = json.dumps({key: event[key] for key in keys}, ensure_ascii=False,
                      separators=(",", ":"))
    text = SHORT_ESCAPE.sub(lambda m: "%s\\u%04x" % (m.group(1), ord(SHORT[m.group(2)])),
                            text)
    return RAW_BREAK.sub(lambda m: "\\u%04x" % ord(m.group(0)), text)


def append(path, event):
    """Append `event`'s line and a newline to the log at `path`; a last line that lacks its
    newline gets one first. The store's verbs write the log whole through `store.commit_texts`
    instead, so this is for a caller outside a batch."""
    text = line(event) + "\n"
    if os.path.exists(path) and os.path.getsize(path):
        with open(path, "rb") as handle:
            handle.seek(-1, os.SEEK_END)
            if handle.read(1) != b"\n":
                text = "\n" + text
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(text)


def record(kind, parsed, text, date, source=None):
    """The `kind` event (`accept` or `reject`) of the record `parsed` from `text`. An accept
    line lists the statements it adds and, under `retires`, every statement it removes,
    whatever the kind; a reject line lists neither."""
    if kind not in EVENTS:
        raise ValueError("the event %r is not one of %s" % (kind, ", ".join(EVENTS)))
    event = {"event": kind, "spec": parsed.number, "date": date, "digest": rec.digest(text)}
    if kind == "accept":
        event["adds"] = list(parsed.adds)
        event["retires"] = list(parsed.removes)
    if source is not None:
        event["source"] = source
    return event


def kind(event):
    """The event a record line stands for: `accept` or `reject`, or an `adopt` line's `as`
    where it is one of `AS`; `adopt` for an `as` outside them, which no fold reads."""
    if event["event"] == ADOPT:
        return event["as"] if event.get("as") in AS else ADOPT
    return event["event"]


def converted(events):
    """{N: line} of each record N converted: its first line read as `convert`, where a line
    of N read as `import` that adds `N.0` alone comes before it. A later convert line, or a
    first one with no such import line before it, converts nothing; `lint` names each."""
    found, imported, seen = {}, {}, set()
    for number, event in numbered(events):
        if kind(event) == "import":
            imported.setdefault(event["spec"], event)
        elif kind(event) == "convert" and event["spec"] not in seen:
            seen.add(event["spec"])
            if event["spec"] in imported and \
                    imported[event["spec"]].get("adds") == ["%d.0" % event["spec"]]:
                found[event["spec"]] = number
    return found


def numbered(events):
    """(line, event) of each record event, an `accept` or a `reject`, its line its index
    plus one; a milestone line is passed over."""
    return [(at, event) for at, event in enumerate(events, 1)
            if event["event"] not in MILESTONE_EVENTS]


class State:
    """The fold of one `spec/` folder.

    `records` {N: Record} of every record file directly in the folder; `events` the log's
    events in file order; `logged` {N: [(line, event)]}; `live` {id: (sentence, N, area)} of
    the statements in force; `removed` {id: (kind, adding_id_or_None, removing_N)};
    `reworded` {old_id: {new_id}}. `events` holds the milestone lines too, which `logged`
    does not; `milestones` {M: (title, (line, open event), (line, accept event))}, the first
    line of each kind, None where no line of that kind names M. `converted` {N: line} of
    each record's convert line in force, as `converted` finds it."""

    def __init__(self, records, events, live, removed, reworded):
        self.records, self.events = records, events
        self.live, self.removed, self.reworded = live, removed, reworded
        self.logged = {}
        self.converted = converted(events)
        for number, event in numbered(events):
            self.logged.setdefault(event["spec"], []).append((number, event))
        found = {}
        for number, event in enumerate(events, 1):
            if event["event"] in MILESTONE_EVENTS:
                kinds = found.setdefault(event["milestone"], {})
                kinds.setdefault(event["event"], (number, event))
        self.milestones = {}
        for number, kinds in found.items():
            opened = kinds.get("milestone-open")
            self.milestones[number] = (opened[1]["title"] if opened else None, opened,
                                       kinds.get("milestone-accept"))

    def status(self, number):
        """`rejected` from a reject line; `superseded` when record `number` added a
        statement and none is in force; else `accepted`. A record taken over as imported is
        `imported` while its `N.0` is in force; a converted one is `accepted` while one of
        its statements is in force. A number with no log line raises KeyError: no event
        decides its status."""
        kinds = {kind(event) for _, event in self.logged[number]}
        if "reject" in kinds:
            return "rejected"
        parsed = self.records.get(number)
        if number in self.converted:
            return "accepted" if parsed is not None and any(
                ident in self.live for ident in parsed.adds) else "superseded"
        if "import" in kinds:
            return "imported" if "%d.0" % number in self.live else "superseded"
        if parsed is not None and parsed.adds and not any(i in self.live for i in parsed.adds):
            return "superseded"
        return "accepted"


def fold(folder: str) -> State:
    """The `State` of `folder`: its `log.jsonl` and each `[0-9]*.md` directly in it, never
    `proposed/`. `Unreadable` for the log or a file that cannot be read, and
    `record.Malformed` for a file, are raised; a folder that does not exist is empty; two
    files of one number keep the first by name, and a statement removed twice keeps the
    removal of the lowest record number, so the result never depends on the order of files
    or lines; `lint` names each of these faults."""
    events = read(os.path.join(folder, LOG))
    records = {}
    for _name, _data, parsed in record_files(folder):
        if isinstance(parsed, (rec.Malformed, Unreadable)):
            raise parsed
        records.setdefault(parsed.number, parsed)
    return fold_events(records, events)


def record_files(folder):
    """(name, bytes, Record or Malformed or Unreadable) of each record file directly in
    `folder`, by name, read as bytes so the digest is over the bytes on disk."""
    found = []
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else ():
        path = os.path.join(folder, name)
        if not RECORD_FILE.match(name) or not os.path.isfile(path):
            continue
        data = b""
        try:
            with open(path, "rb") as handle:
                data = handle.read()
            parsed = rec.parse(data.decode("utf-8"))
        except OSError as exc:
            parsed = Unreadable(name, None, "unreadable (%s)" % exc.strerror)
        except UnicodeDecodeError as exc:
            parsed = Unreadable(name, None, "not UTF-8 (byte %d)" % (exc.start + 1))
        except rec.Malformed as exc:
            parsed = exc.at(name)
        found.append((name, data, parsed))
    return found


def fold_events(records: dict[int, rec.Record], events: list[dict]) -> State:
    """The `State` of the parsed `records` and the log's `events`."""
    verdicts = {}
    for _line, event in numbered(events):
        verdicts.setdefault(event["spec"], set()).add(kind(event))
    accepted = sorted(n for n, kinds in verdicts.items()
                      if n in records and ("accept" in kinds or "import" in kinds)
                      and "reject" not in kinds)
    added, removals = {}, {}
    converts = converted(events)
    for number in accepted:
        parsed = records[number]
        for ident, sentence in parsed.adds.items():
            added[ident] = (sentence, number, parsed.area)
        if number in converts:
            # a conversion rewords `N.0` as every statement its file adds, and its file
            # removes nothing else; `lint` names one that does
            removals.setdefault("%d.0" % number, []).append((number, "rewords", None))
            continue
        for old, (how, by) in parsed.removes.items():
            removals.setdefault(old, []).append((number, how, by))
    removed, reworded = {}, {}
    for old, items in removals.items():
        number, how, by = min(items, key=lambda item: item[0])
        removed[old] = (how, by, number)
        if how == "rewords":
            reworded.setdefault(old, set()).update(
                (by,) if by is not None else records[number].adds)
    live = {ident: value for ident, value in added.items() if ident not in removed}
    return State(records, events, live, removed, reworded)


def rebuilt(parsed):
    """The imported record that the converted file `parsed` was: its one statement `N.0`,
    the coverage rows' texts joined by one blank."""
    sentence = " ".join(row.text for row in parsed.coverage)
    return rec.Record(parsed.keys, parsed.sections,
                      [rec.Operation("adds", "%d.0" % parsed.number, (), sentence, 0)])


def before(state, count):
    """The fold of the first `count` lines of `state`'s log, over the same record files. A
    record whose convert line comes later holds `N.0`, rebuilt from its coverage rows; a line
    read as `import` counts wherever it stands, as the ledger's import line is its log's
    first."""
    records = {number: rebuilt(parsed) if state.converted.get(number, 0) > count else parsed
               for number, parsed in state.records.items()}
    return fold_events(records, state.events[:count] + [
        event for event in state.events[count:]
        if event["event"] not in MILESTONE_EVENTS and kind(event) == "import"])


def resolve(ident, state):
    """The statements in force that a citation `ident` stands for: `N.K` is itself while in
    force, the statements that reworded it, followed to the end, and nothing once replaced or
    retired; `N` is the union over every statement record N added. `ident` is a str or an
    int; anything else, a bool or a float among them, raises TypeError."""
    if isinstance(ident, bool) or not isinstance(ident, (str, int)):
        raise TypeError("a citation is a str or an int, not %s" % type(ident).__name__)
    text = str(ident).strip()
    if WHOLE_RECORD.match(text):
        parsed = state.records.get(int(text))
        found = set()
        for added in (parsed.adds if parsed else ()):
            found |= _follow(added, state, set())
        return found
    if not rec.IDENT.match(text):
        raise ValueError("%r is not a citation: N or N.K" % (text[:40],))
    return _follow(text, state, set())


def _follow(ident, state, seen):
    if ident in seen:
        return set()
    seen.add(ident)
    if ident in state.live:
        return {ident}
    found = set()
    for new in sorted(state.reworded.get(ident, ())):
        found |= _follow(new, state, seen)
    return found


def check_accept(state, parsed, *, rules=None):
    """Why record `parsed` cannot be accepted onto `state`, one sentence each, empty when it
    can. A record the log names already, or whose number a file in `spec/` holds, gets that
    refusal alone; so do `N.0` and a `## Coverage`, which only taking a ledger over writes.
    `rules` holds the vocabulary's refusing
    rules, as `rec.precise` takes them."""
    number = parsed.number
    if number in state.logged:
        return ["Spec record %d is in the log already." % number]
    if number in state.records:
        return ["Spec record %d's number is held already by a file in spec/." % number]
    if "%d.0" % number in parsed.adds:
        return ["Spec record %d adds %d.0, which only `agentik spec adopt` writes."
                % (number, number)]
    if rec.COVERAGE in parsed.sections:
        return ["Spec record %d holds a `## Coverage` section, which only `agentik spec "
                "adopt` writes." % number]
    refusals = []
    for old in parsed.removes:
        if old.split(".")[0] == str(number):
            refusals.append("Spec record %d removes its own statement %s." % (number, old))
        elif old not in state.live:
            refusals.append("Spec record %d removes %s, which is not in force." % (number, old))
    for ident, sentence in parsed.adds.items():
        refused = rec.precise(sentence, rules)[0]
        if refused:
            refusals.append("Statement %s is refused: %s." % (ident, "; ".join(refused)))
    if not parsed.adds and not parsed.removes:
        refusals.append("Spec record %d adds no statement and removes none." % number)
    return refusals


# The view, `SPEC.md`


def front_matter(text):
    """The front matter of `text`, its fences included, byte for byte; "" when none. A line
    ends at `\\n` alone."""
    lines = rec.split_lines(text)
    if not lines or rec.bare(lines[0]) != rec.FENCE:
        return ""
    close = next((i for i in range(1, len(lines)) if rec.bare(lines[i]) == rec.FENCE), None)
    if close is None:
        return ""
    front = "".join(lines[:close + 1])
    return front if front.endswith("\n") else front + "\n"


def areas(state):
    """[(area, [(N.K, sentence)])] of the statements in force: areas by name case folded,
    then by name; statements by id as numbers."""
    found = {}
    for ident, (sentence, _number, area) in state.live.items():
        found.setdefault(area, []).append((ident, sentence))
    return [(area, sorted(found[area], key=lambda item: rec.ident_key(item[0])))
            for area in sorted(found, key=lambda name: (name.casefold(), name))]


def area_text(area, items):
    """One area of the view: its heading and its statements, one line each."""
    return "### %s\n%s" % (area, "".join("- %s %s\n" % item for item in items))


def live_view(view_text, state):
    """`SPEC.md` as rendered from `state`: the front matter of `view_text` byte for byte,
    `# Spec`, a blank line, the comment line, a blank line, `## In force`, then a blank line
    and each area with a statement in force, areas apart by one blank line."""
    parts = [front_matter(view_text) + TITLE, COMMENT + "\n", IN_FORCE]
    parts += [area_text(*each) for each in areas(state)]
    return "\n".join(parts)


# The lint


def lint(folder, view_text=None):
    """The problems of the `spec/` folder `folder`, one line each, `spec record N: ...`,
    `log.jsonl:L: ...` or, with `view_text` (the bytes of `SPEC.md` as text), `SPEC.md: ...`,
    sorted by number, then line; empty when sound. `view_text` None leaves I5 out."""
    blanks = []
    try:
        events = read(os.path.join(folder, LOG), blanks)
    except Unreadable as exc:
        return ["%s:%d: %s" % (LOG, exc.line, exc.message)]
    problems, records, texts, numbered_, owners = [], {}, {}, {}, {}
    broken = set()
    for name, data, parsed in record_files(folder):
        if isinstance(parsed, (rec.Malformed, Unreadable)):
            number = _leading(name)
            broken.add(number)
            problems.append("spec record %d: %s" % (number, parsed)
                            if isinstance(parsed, rec.Malformed)
                            else "spec record %d: %s: %s" % (number, name, parsed.message))
            continue
        number = parsed.number
        numbered_.setdefault(number, []).append(name)
        for ident in parsed.adds:
            owners.setdefault(ident, []).append(name)
        if number in records:
            continue
        records[number], texts[number] = parsed, data
        if not name.startswith("%04d-" % number):
            problems.append("spec record %d: the file %s must be named %04d-<slug>.md"
                            % (number, name, number))
    problems += record_problems(records, texts, events, broken)
    agree = not problems
    problems += _numbers(folder, numbered_, owners)
    state = fold_events(records, events)
    problems += removal_problems(records, events)
    problems += milestone_problems(events)
    if view_text is not None:
        problems += first_number_problems(view_text)
    for number, parsed in sorted(records.items()):
        if parsed.status == "proposed":
            problems.append("spec record %d: status: proposed, outside proposed/" % number)
        elif agree and number in state.logged and parsed.status != state.status(number):
            problems.append("spec record %d: status: %s, where the log makes it %s"
                            % (number, parsed.status, state.status(number)))
    problems += ["%s:%d: a blank line, which readers skip; delete it" % (LOG, n)
                 for n in blanks]
    if view_text is not None and live_view(view_text, state) != view_text:
        problems.append("%s: it differs from its render; `agentik spec render` writes it"
                        % VIEW)
    return sorted(problems, key=_order)


FIRST_NUMBER = re.compile(r"^first-number[ \t]*:(.*)$")


def first_number(view_text):
    """The value of `SPEC.md`'s `first-number` key as text, None where it has none."""
    for raw in rec.split_lines(front_matter(view_text))[1:-1]:
        match = FIRST_NUMBER.match(rec.bare(raw))
        if match:
            return match.group(1).strip(rec.BLANKS)
    return None


def first_number_problems(view_text):
    """The problem of a `first-number` key that is no number from 1 of at most 9 digits."""
    value = first_number(view_text)
    if value is None or rec.NUMBER.match(value):
        return []
    return ["%s: first-number holds %r, and it holds a number from 1 of at most %d digits"
            % (VIEW, value[:40], rec.MAX_DIGITS)]


def _leading(name):
    """The leading number of a file name, 0 where it has more than the digits a number
    holds."""
    digits = LEADING.match(name).group(1).lstrip("0") or "0"
    return int(digits) if len(digits) <= rec.MAX_DIGITS else 0


def record_problems(records, texts, events, broken) -> list[str]:
    """I1 and I2: one digest line a record, its file's digest, the line's lists its file's,
    a file for each line and a line for each file."""
    problems, lines, named = [], {}, set()
    for number, event in numbered(events):
        lines.setdefault(event["spec"], []).append(number)
        if event["event"] == ADOPT and kind(event) == ADOPT:
            problems.append("%s:%d: an adopt line's as is %r, not one of %s"
                            % (LOG, number, event["as"][:40], ", ".join(AS)))
    converts = converted(events)
    for number, at in sorted(lines.items()):
        found, in_force = _convert_lines(number, at, events, converts)
        problems += found
        named.update(int(problem.split(":")[1]) for problem in found)
        if number in broken:
            continue
        if number not in records:
            problems.append("spec record %d: logged at %s:%d, and no file holds it"
                            % (number, LOG, at[0]))
        elif in_force and rec.digest(texts[number]) != events[in_force - 1]["digest"]:
            problems.append("spec record %d: its file differs from the digest logged at %s:%d"
                            % (number, LOG, in_force))
        elif number in converts and "%d.0" % number in records[number].adds:
            problems.append("spec record %d: %s:%d converts it, and its file still adds %d.0"
                            % (number, LOG, converts[number], number))
        if number in records and number in converts and records[number].removes:
            problems.append("spec record %d: %s:%d converts it, and its file removes %s"
                            % (number, LOG, converts[number],
                               ", ".join(sorted(records[number].removes))))
    for number in sorted(set(records) - set(lines)):
        problems.append("spec record %d: its file has no line in %s" % (number, LOG))
    last = {event["spec"]: at for at, event in numbered(events) if kind(event) == "convert"}
    for at, event in numbered(events):
        if kind(event) == "import" and last.get(event["spec"], 0) > at:
            # the file is the convert line's now, no longer the import line's
            continue
        if at in named:
            continue
        parsed = records.get(event["spec"])
        if kind(event) == "accept" and parsed is not None and \
                "%d.0" % parsed.number in parsed.adds:
            problems.append("spec record %d: %s:%d accepts it, and its file adds %d.0, which "
                            "a line read as import alone adds" % (parsed.number, LOG, at,
                                                                  parsed.number))
            continue
        problem = _listed(event, parsed, at)
        if problem:
            problems.append(problem)
    return problems


def _convert_lines(number, at, events, converts):
    """I1 for record `number`'s digest lines at `at`: (problems, the line whose digest is
    in force, or None where a second digest line leaves none). One convert line, after an
    import line of the record, takes the digest over and retires `N.0` alone."""
    problems, in_force, first = [], at[0], None
    for extra in at:
        event = events[extra - 1]
        if kind(event) != "convert":
            if extra != at[0]:
                problems.append("%s:%d: a second digest line for spec record %d, whose first "
                                "is line %d" % (LOG, extra, number, at[0]))
                in_force = None
            continue
        if first is not None:
            problems.append("%s:%d: a second convert line for spec record %d, whose first is "
                            "line %d" % (LOG, extra, number, first))
            in_force = None
            continue
        first = extra
        imports = [line for line in at
                   if line < extra and kind(events[line - 1]) == "import"]
        if not imports:
            problems.append("%s:%d: a convert line for spec record %d, and no import line of "
                            "it comes before it" % (LOG, extra, number))
            in_force = None
        elif converts.get(number) != extra:
            problems.append("%s:%d: a convert line for spec record %d, whose import line "
                            "%s:%d adds %s, not %d.0 alone"
                            % (LOG, extra, number, LOG, imports[0],
                               _ids(set(events[imports[0] - 1].get("adds", []))), number))
            in_force = None
        elif in_force is not None:
            in_force = extra
        if event.get("retires") != ["%d.0" % number]:
            problems.append("%s:%d: the convert line of spec record %d retires %s, where a "
                            "convert line retires %d.0 alone"
                            % (LOG, extra, number, _ids(set(event.get("retires", []))),
                               number))
    return problems, in_force


def _listed(event, parsed, at):
    """The problem of a log line whose `adds` and `retires` differ, as sets, from what its
    record file adds and removes, or None. A reject line is checked for the keys it has."""
    if parsed is None:
        return None
    pairs = [(key, set(event.get(key, [])), set(want))
             for key, want in (("adds", parsed.adds), ("retires", parsed.removes))
             if (kind(event) in AS or key in event)
             and not (kind(event) == "convert" and key == "retires")]
    if all(listed == want for _, listed, want in pairs):
        return None
    return "spec record %d: %s:%d lists %s, where its file has %s" % (
        parsed.number, LOG, at,
        "; ".join("%s %s" % (key, _ids(listed)) for key, listed, _ in pairs),
        "; ".join("%s %s" % (key, _ids(want)) for key, _, want in pairs))


def _ids(found):
    return "[%s]" % ", ".join(sorted(found, key=id_order)) if found else "none"


def id_order(ident):
    match = rec.IDENT.match(ident)
    return (0, rec.ident_key(ident), ident) if match else (1, (), ident)


def _numbers(folder, numbered_, owners):
    """I3: a number names one file across `folder` and its `proposed/`; a statement is
    added by one file. Every `*.md` of `proposed/` counts, whatever its name; one that does
    not parse is numbered by its leading digits, and one with none is passed over."""
    problems = []
    drafts = os.path.join(folder, PROPOSED)
    for name in sorted(os.listdir(drafts)) if os.path.isdir(drafts) else ():
        path = os.path.join(drafts, name)
        if not name.endswith(".md") or not os.path.isfile(path):
            continue
        try:
            with open(path, "rb") as handle:
                number = rec.parse(handle.read().decode("utf-8")).number
        except (OSError, UnicodeDecodeError, rec.Malformed):
            if LEADING.match(name) is None:
                continue
            number = _leading(name)
        numbered_.setdefault(number, []).append("%s/%s" % (PROPOSED, name))
    for number, names in sorted(numbered_.items()):
        if len(names) > 1:
            problems.append("spec record %d: one number names %s" % (number, ", ".join(names)))
    for ident, names in sorted(owners.items()):
        if len(names) > 1:
            problems.append("spec record %s: statement %s is added by %s"
                            % (ident.split(".")[0], ident, ", ".join(names)))
    return problems


def removal_problems(records, events) -> list[str]:
    """I4: a statement is removed at most once, by another record, and the accept line of
    the record that added it comes before the line of the record that removes it."""
    accepted, rejected = {}, set()
    for number, event in numbered(events):
        if kind(event) == "reject":
            rejected.add(event["spec"])
        elif event["spec"] in records:
            accepted.setdefault(event["spec"], number)
    for number in rejected:
        accepted.pop(number, None)
    added = {ident for number in accepted for ident in records[number].adds}
    removers, converts, lines = {}, {}, converted(events)
    for number, at in accepted.items():
        for old in records[number].removes if number not in lines else ():
            removers.setdefault(old, []).append((at, number))
    for number, at in lines.items():
        if number in accepted:
            converts[number] = at
            added.add("%d.0" % number)
            removers.setdefault("%d.0" % number, []).append((at, number))
    problems, early = [], {}
    for old, items in sorted(removers.items()):
        items.sort()
        for _, number in items[1:]:
            problems.append("spec record %d: removes %s, which spec record %d removes already"
                            % (number, old, items[0][1]))
        owner = int(old.split(".")[0])
        for at, number in items:
            if owner == number:
                if converts.get(number) != at:
                    problems.append("spec record %d: removes its own statement %s"
                                    % (number, old))
            elif old not in added:
                problems.append("spec record %d: removes %s, which no accepted spec record "
                                "adds" % (number, old))
            else:
                # N.K, K from 1, of a converted record N is added by its convert line
                how, then = ("convert", converts[owner]) \
                    if owner in converts and old != "%d.0" % owner else ("accept",
                                                                         accepted[owner])
                if then > at:
                    early.setdefault((number, owner, how, then), []).append(old)
    for (number, owner, how, then), olds in sorted(early.items()):
        problems.append("spec record %d: its line %s:%d comes before spec record %d's %s "
                        "line %s:%d, yet it removes %s" % (number, LOG, accepted[number], owner,
                                                           how, LOG, then, ", ".join(olds)))
    return problems


class MilestoneRepeat(NamedTuple):
    kind: str
    milestone: int
    line: int
    first: int

    def __str__(self) -> str:
        verb = "opened" if self.kind == "milestone-open" else "accepted"
        return ("%s:%d: milestone %d is %s again; its first %s line is line %d"
                % (LOG, self.line, self.milestone, verb, self.kind, self.first))


def _milestone_lines(events):
    first = {}
    for number, event in enumerate(events, 1):
        kind = event["event"]
        if kind in MILESTONE_EVENTS:
            milestone = event["milestone"]
            earlier = first.setdefault((kind, milestone), number)
            repeat = MilestoneRepeat(kind, milestone, number, earlier) if earlier != number else None
            yield number, event, repeat


def duplicate_milestone_accepts(events: list[dict], number: int) -> list[MilestoneRepeat]:
    """Each later acceptance of this milestone, in log order."""
    return [repeat for _, _, repeat in _milestone_lines(events)
            if repeat and repeat.kind == "milestone-accept" and repeat.milestone == number]


def milestone_problems(events) -> list[str]:
    """A milestone opened twice or accepted twice, each at the later line; an accept line
    whose milestone no earlier line opens; an accept line whose `log` is not below its own
    line number."""
    problems, opened = [], set()
    for number, event, repeat in _milestone_lines(events):
        milestone = event["milestone"]
        if repeat:
            problems.append(str(repeat))
        if event["event"] != "milestone-accept":
            opened.add(milestone)
            continue
        if milestone not in opened:
            problems.append("%s:%d: milestone %d is accepted, and no earlier line opens it"
                            % (LOG, number, milestone))
        if event["log"] >= number:
            problems.append("%s:%d: the milestone-accept line names log %d, which is not "
                            "below its own line number %d" % (LOG, number, event["log"],
                                                              number))
    return problems


def _order(problem):
    """`spec record N` problems by N, then `log.jsonl:L` problems by L, then the rest, each
    then by text."""
    match = re.match(r"spec record ([0-9]+)", problem)
    if match:
        return (0, int(match.group(1)), problem)
    match = re.match(re.escape(LOG) + r":([0-9]+):", problem)
    if match:
        return (1, int(match.group(1)), problem)
    return (2, 0, problem)
