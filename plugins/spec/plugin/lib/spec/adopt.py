"""`agentik spec adopt FILE`: a spec store made from a ledger's statements export.

FILE is one JSON object of the schema `agentik.decisions.statements-export/1`, an export of a
ledger's statements already written; this module reads that file alone and opens no file of the
ledger. A ledger already moved needs no export, and a new statement is written with
`agentik spec propose`. It writes one spec record for each ADR that is not rejected and that has a
statement or a retirement, or that a log line adds or retires a statement of, in prose or not
(one converted to no statement is exported in prose), under the ADR's number; it replays the
export's log as `adopt` lines and milestone lines; and it writes `SPEC.md` with the export's
next number and tag names.
Before any write it folds what it would write and compares the result with the export (the
check of the move): a difference is exit 1, every other refusal exit 2. Standard library, 3.9.
"""

import json
import os
import re

from . import record as rec
from . import speclog
from . import store as st

SCHEMA = "agentik.decisions.statements-export/1"
MAX_BYTES = 8 * 1024 * 1024
LEDGER_EVENTS = ("accept", "reject", "import", "convert")
MIGRATE = "migrate"
STATUSES = ("accepted", "superseded", "rejected", "imported")
TAG_KEYS = ("tag-adr", "tag-reverses", "tag-milestone", "tag-pending", "tag-manual")
FALLBACK_SOURCE = "adopted"
# a number is read by its form before `int`: an optional sign and at most 9 digits
INTEGER = re.compile(r"-?[0-9]{1,9}\Z")

TOP = (("schema", "str"), ("tags", "dict"), ("next", "int"), ("adrs", "list"), ("log", "list"),
       ("milestones", "list"), ("in_force", "list"), ("removed", "list"))
ADR = (("adr", "int"), ("title", "str"), ("area", "str"), ("date", "str"),
       ("source", "str?"), ("status", "str"), ("digest", "str"), ("proof", "str?"),
       ("supersedes", "list"), ("superseded_by", "int?"), ("prose", "bool"),
       ("statements", "list"), ("retires", "list"), ("coverage", "str?"))
STATEMENT = (("id", "str"), ("text", "str"), ("rewords", "list"), ("replaces", "list"))
RETIREMENT = (("id", "str"), ("unbuilt", "bool"))
LOG_LINE = (("line", "int"), ("event", "dict"))
LEDGER_LINE = (("adr", "int"), ("date", "str"), ("digest", "str"))
MILESTONE = (("milestone", "int"), ("title", "str?"), ("open", "int?"), ("accept", "int?"),
             ("log", "int?"))
IN_FORCE = (("id", "str"), ("text", "str"), ("adr", "int"), ("area", "str"))
REMOVED = (("id", "str"), ("how", "str"), ("by", "int"), ("into", "list"))
TYPES = {"str": "a string", "int": "an integer", "bool": "true or false", "list": "an array",
         "dict": "an object", "str?": "a string or null", "int?": "an integer or null"}


class _Number(ValueError):
    """A JSON number that is no integer of at most 9 digits."""


def _integer(text):
    if not INTEGER.match(text):
        raise _Number(text)
    return int(text)


def _decimal(text):
    raise _Number(text)


def _refuse(message, exit=2):
    return st.Refusal("adopt: %s" % message, "bad_export", exit=exit)


def read(path):
    """The export at `path` as one object, every key the schema names present and of its
    type; a Refusal, exit 2, naming the first fault."""
    shown = st.shown(path)
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_BYTES + 1)
    except OSError as exc:
        raise _refuse("%s: unreadable (%s); nothing written" % (shown, exc.strerror or exc))
    if len(data) > MAX_BYTES:
        raise _refuse("%s: larger than 8 MB, which an export never is; nothing written" % shown)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _refuse("%s: not UTF-8 (byte %d); nothing written" % (shown, exc.start + 1))
    try:
        found = json.loads(text, object_pairs_hook=speclog._unique, parse_int=_integer,
                           parse_float=_decimal)
    except speclog._Twice as exc:
        raise _refuse("%s: the key %r is given twice; nothing written"
                      % (shown, exc.args[0][:40]))
    except _Number as exc:
        raise _refuse("%s: the number %s is no integer of at most 9 digits; nothing written"
                      % (shown, exc.args[0][:40]))
    except ValueError as exc:
        raise _refuse("%s: not JSON (%s); nothing written" % (shown, exc))
    if not isinstance(found, dict):
        raise _refuse("%s: not a JSON object; nothing written" % shown)
    if found.get("schema") != SCHEMA:
        raise _refuse("%s: its schema is %r, and adopt reads %s alone; nothing written"
                      % (shown, str(found.get("schema"))[:60], SCHEMA))
    _keys(found, TOP, "the top")
    for name, keys in (("adrs", ADR), ("log", LOG_LINE), ("milestones", MILESTONE),
                       ("in_force", IN_FORCE), ("removed", REMOVED)):
        for index, item in enumerate(found[name]):
            _keys(item, keys, "%s[%d]" % (name, index))
    for index, item in enumerate(found["adrs"]):
        for name, keys in (("statements", STATEMENT), ("retires", RETIREMENT)):
            for inner, each in enumerate(item[name]):
                _keys(each, keys, "adrs[%d].%s[%d]" % (index, name, inner))
    for key in TAG_KEYS:
        if not isinstance(found["tags"].get(key), str):
            raise _refuse("tags: the key %s is absent or not a string; nothing written" % key)
    return found


def _is(value, kind):
    if kind.endswith("?") and value is None:
        return True
    kind = kind.rstrip("?")
    if kind == "int":
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, {"str": str, "bool": bool, "list": list, "dict": dict}[kind])


def _keys(item, keys, where):
    if not isinstance(item, dict):
        raise _refuse("%s: not a JSON object; nothing written" % where)
    for key, kind in keys:
        if key not in item:
            raise _refuse("%s: the key %s is absent; nothing written" % (where, key))
        if not _is(item[key], kind):
            raise _refuse("%s: the key %s is not %s; nothing written"
                          % (where, key, TYPES[kind]))


class Move:
    """What `adopt` writes for one export: `texts` {N: record text}, `events` the spec log's
    lines, `upto` [the count of lines written for the export's lines 1 to k], `skipped`
    [(N, why)], `state` the fold of what is written, `view` the text of `SPEC.md`."""

    def __init__(self, export, top):
        self.export = export
        adrs, self.skipped, self.texts, sources = {}, [], {}, {}
        for item in export["adrs"]:
            number = item["adr"]
            if not 1 <= number <= speclog.MAX_NUMBER:
                raise _refuse("adrs: ADR %d is no number from 1; nothing written" % number)
            if number in adrs:
                raise _refuse("adrs: ADR %d is given twice; nothing written" % number)
            if item["status"] not in STATUSES:
                raise _refuse("ADR %d: status %r is not one of %s; nothing written"
                              % (number, item["status"][:40], ", ".join(STATUSES)))
            adrs[number] = item
        self.adrs = adrs
        last_source = self._check_log(export["log"])
        for number, item in sorted(adrs.items()):
            # a touched ADR gets its record in prose or not: one converted to no statement
            # is exported in prose, and its lines add and retire `N.0`
            why = ("prose" if item["prose"] and number not in self.touched
                   else "rejected" if item["status"] == "rejected"
                   else None if item["statements"] or item["retires"]
                   or number in self.touched else "no statement")
            if why:
                self.skipped.append((number, why))
                continue
            sources[number] = item["source"] or last_source.get(number) or FALLBACK_SOURCE
            self.texts[number] = record_text(item, sources[number])
        self.parsed = {}
        for number, text in self.texts.items():
            try:
                self.parsed[number] = rec.parse(text)
            except rec.Malformed as exc:
                raise _refuse("ADR %d: the spec record it makes does not parse (%s); nothing "
                              "written" % (number, exc))
        self.events, self.upto = self._replay(export["log"], sources)
        self.state = speclog._fold(self.parsed, self.events)
        self.view = speclog.live_view(self._front(export, top), self.state)

    def _check_log(self, log):
        """{N: the source of ADR N's last log line, None where that line has none}, and
        `touched`, the ADRs a log line of which adds or retires a statement, as one converted
        to no statement; a Refusal for a line out of place, a ledger line of an ADR `adrs`
        lacks, a line's source that is no string or holds a line break or a control character,
        and an ADR with a record and no line."""
        last, logged, self.touched = {}, set(), set()
        for index, item in enumerate(log, 1):
            if item["line"] != index:
                raise _refuse("log[%d]: its line is %d, where the export holds every line of "
                              "the log in order; nothing written" % (index - 1, item["line"]))
            event = item["event"]
            if event.get("event") not in LEDGER_EVENTS:
                continue
            _keys(event, LEDGER_LINE, "log line %d" % index)
            number = event["adr"]
            if number not in self.adrs:
                raise _refuse("log line %d names ADR %d, which adrs lacks; nothing written"
                              % (index, number))
            logged.add(number)
            source = event.get("source")
            if source is not None and not isinstance(source, str):
                raise _refuse("log line %d: the key source is not a string or null; nothing "
                              "written" % index)
            if source is not None and speclog.CONTROL.search(source):
                raise _refuse("log line %d: its source holds a line break or a control "
                              "character; nothing written" % index)
            last[number] = source
            if event["event"] != "reject" and (event.get("adds") or event.get("retires")):
                self.touched.add(number)
        for number, item in sorted(self.adrs.items()):
            if number not in logged and not item["prose"] and item["status"] != "rejected" \
                    and (item["statements"] or item["retires"]):
                raise _refuse("ADR %d has statements and no log line; nothing written" % number)
        return last

    def _replay(self, log, sources):
        events, upto, self.accept_logs = [], [0], {}
        for index, item in enumerate(log, 1):
            event = item["event"]
            kind = event.get("event")
            if kind in LEDGER_EVENTS:
                number = event["adr"]
                if number in self.texts and kind != "reject":
                    events.append({
                        "event": speclog.ADOPT, "spec": number, "date": event["date"],
                        "digest": rec.digest(self.texts[number]),
                        "adds": event.get("adds", []), "retires": event.get("retires", []),
                        "source": event["source"] if event.get("source") is not None
                        else sources[number],
                        "as": kind})
            elif kind in speclog.MILESTONE_EVENTS:
                moved = dict(event)
                if kind == "milestone-accept":
                    self.accept_logs[moved.get("milestone")] = moved.get("log")
                    if speclog._count(moved.get("log")) and moved["log"] < index:
                        moved["log"] = upto[moved["log"]]
                    elif speclog._count(moved.get("log")):
                        raise _refuse("log line %d: the milestone-accept line names log %d, "
                                      "which is not below its own line; nothing written"
                                      % (index, moved["log"]))
                events.append(moved)
            elif kind != MIGRATE:
                raise _refuse("log line %d: the event %r is not one of %s; nothing written"
                              % (index, str(kind)[:40], ", ".join(
                                  LEDGER_EVENTS + speclog.MILESTONE_EVENTS + (MIGRATE,))))
            upto.append(len(events))
        for at, event in enumerate(events, 1):
            try:
                speclog._event(at, speclog.line(event))
            except speclog.Unreadable as exc:
                raise _refuse("the spec log's line %d, from the export, is refused: %s; nothing "
                              "written" % (at, exc.message))
        return events, upto

    def _front(self, export, top):
        number = export["next"]
        if not 1 <= number <= speclog.MAX_NUMBER:
            raise _refuse("next is %d, and it is a number from 1; nothing written" % number)
        tags = export["tags"]
        front = "---\nformat: %s\nfirst-number: %d\n%s---\n" % (
            st.FORMAT, number, "".join("%s: %s\n" % (key, tags[key]) for key in TAG_KEYS))
        from . import trace
        for key in TAG_KEYS:
            if speclog.CONTROL.search(tags[key]):
                raise _refuse("tags: %s holds a line break or a control character; nothing "
                              "written" % key)
        try:
            trace.settings(front, top)
        except st.Refusal as exc:
            raise _refuse("tags: %s; nothing written" % exc.message.split(": ", 1)[-1])
        return front

    def differences(self):
        """The check of the move: one line each where the fold of what is written differs
        from the export."""
        export, state, found = self.export, self.state, []
        want = {}
        for item in export["in_force"]:
            if item["id"] in want:
                found.append("statement %s: in_force lists it twice" % item["id"][:40])
            want[item["id"]] = item
        for ident in sorted(set(want) | set(state.live), key=speclog._id_order):
            if ident not in state.live:
                found.append("statement %s: in force in the export, and not after the replay"
                             % ident[:40])
            elif ident not in want:
                found.append("statement %s: in force after the replay, and not in the export"
                             % ident)
            else:
                sentence, number, area = state.live[ident]
                item = want[ident]
                for name, mine, theirs in (("text", sentence, item["text"]),
                                           ("ADR", number, item["adr"]),
                                           ("area", area, item["area"])):
                    if mine != theirs:
                        found.append("statement %s: its %s differs from the export's"
                                     % (ident, name))
        gone = {}
        for item in export["removed"]:
            if item["id"] in gone:
                found.append("statement %s: removed lists it twice" % item["id"][:40])
            gone[item["id"]] = item
        for ident in sorted(set(gone) | set(state.removed), key=speclog._id_order):
            if ident not in state.removed:
                found.append("statement %s: removed in the export, and not after the replay"
                             % ident[:40])
                continue
            if ident not in gone:
                found.append("statement %s: removed after the replay, and not in the export"
                             % ident)
                continue
            how, by, number = state.removed[ident]
            into = sorted(state.reworded.get(ident, ())) if how == "rewords" and by is None \
                else [by] if by is not None else []
            item = gone[ident]
            for name, mine, theirs in (("how", how, item["how"]), ("by", number, item["by"]),
                                       ("into", into, sorted(str(x) for x in item["into"]))):
                if mine != theirs:
                    found.append("statement %s: its removal's %s differs from the export's"
                                 % (ident, name))
        for number in sorted(self.parsed):
            mine, theirs = state.status(number), self.adrs[number]["status"]
            if mine != theirs:
                found.append("ADR %d: the replay makes it %s, and the export %s"
                             % (number, mine, theirs))
        found += self._milestone_differences()
        texts = {number: text.encode("utf-8") for number, text in self.texts.items()}
        found += speclog._against_the_log(self.parsed, texts, self.events, set())
        found += speclog._removals(self.parsed, self.events)
        found += speclog._milestones(self.events)
        return found

    def _milestone_differences(self):
        found, listed = [], set()
        for item in self.export["milestones"]:
            number = item["milestone"]
            listed.add(number)
            title, opened, accepted = self.state.milestones.get(number, (None, None, None))
            where = lambda at: self.upto[at] if at is not None and 0 < at < len(self.upto) \
                else None  # noqa: E731
            if item["title"] != title or where(item["open"]) != (opened and opened[0]):
                found.append("milestone %d: its open line differs from the export's" % number)
            if where(item["accept"]) != (accepted and accepted[0]) or (
                    item["accept"] is not None and self._log_differs(item, accepted)):
                found.append("milestone %d: its accept line differs from the export's" % number)
        for number in sorted(set(self.state.milestones) - listed):
            found.append("milestone %d: the log names it, and milestones does not" % number)
        return found

    def _log_differs(self, item, accepted):
        """True where the `log` of a milestone the export gives as accepted is not, as given,
        its accept line's `log`, or is null, negative or past the export's log, or where the
        accept line written does not stand at its moved position."""
        given, theirs = item["log"], self.accept_logs.get(item["milestone"])
        if not (speclog._count(given) and speclog._count(theirs)) \
                or given >= len(self.upto) or given != theirs:
            return True
        return bool(accepted) and self.upto[given] != accepted[1]["log"]


def record_text(item, source):
    """The spec record of the ADR `item`, as the parser reads it; a Refusal, exit 2, for a
    text the record cannot hold."""
    number = item["adr"]
    for key, value in (("title", item["title"]), ("area", item["area"]), ("source", source)):
        if speclog.CONTROL.search(value):
            raise _refuse("ADR %d: its %s holds a line break or a control character; nothing "
                          "written" % (number, key))
    keys = ["spec: %d" % number, "title: %s" % item["title"], "status: %s" % item["status"],
            "area: %s" % item["area"], "date: %s" % item["date"], "source: %s" % source,
            "adr: %d" % number]
    if item["proof"] is not None:
        keys.append("proof: %s" % item["proof"])
    lines = []
    for each in item["statements"]:
        ident = each["id"]
        match = rec.IDENT.match(ident)
        if not match or match.group(1) != str(number):
            raise _refuse("ADR %d: the statement id %r is not %d.K; nothing written"
                          % (number, ident[:40], number))
        if speclog.CONTROL.search(each["text"]):
            raise _refuse("ADR %d: statement %s holds a line break or a control character; "
                          "nothing written" % (number, ident))
        olds = [old for old in each["rewords"] + each["replaces"]]
        if not all(isinstance(old, str) and rec.IDENT.match(old) for old in olds):
            raise _refuse("ADR %d: statement %s rewords or replaces an id that is not N.K; "
                          "nothing written" % (number, ident))
        if each["rewords"] and each["replaces"]:
            raise _refuse("ADR %d: statement %s both rewords and replaces, which one line of a "
                          "spec record cannot hold; nothing written" % (number, ident))
        how = "rewords" if each["rewords"] else "replaces" if each["replaces"] else None
        tail = " (%s %s)" % (how, ", ".join(olds)) if how else ""
        lines.append("- %s %s%s\n" % (ident, each["text"], tail))
    for each in item["retires"]:
        if not rec.IDENT.match(each["id"]):
            raise _refuse("ADR %d: it retires %r, which is not N.K; nothing written"
                          % (number, each["id"][:40]))
        lines.append("- retires %s%s\n" % (each["id"], " (unbuilt)" if each["unbuilt"] else ""))
    text = "---\n%s---\n# Spec record %d: %s\n\n## %s\n%s" % (
        "".join(key + "\n" for key in keys), number, item["title"], rec.STATEMENTS,
        "".join(lines))
    if item["coverage"] is not None:
        text += "\n## %s\n%s\n" % (rec.COVERAGE, item["coverage"])
    return text


def summary(move, word):
    state = move.state
    skipped = ", ".join("ADR %d (%s)" % each for each in move.skipped) or "none"
    return ("%s: %d spec records, %d statements in force, %d removed, %d milestones; the next "
            "number is %d.\nNo spec record: %s.\n" % (
                word, len(move.texts), len(state.live), len(state.removed),
                len(move.export["milestones"]), move.export["next"], skipped))


def refuse_a_store(store):
    if store.exists() or os.path.lexists(store.spec):
        raise _refuse("the checkout at %s holds a spec store already (%s or %s/), and adopt "
                      "makes one only where none exists; nothing written"
                      % (st.shown(store.top), st.VIEW, st.FOLDER))


def texts_of(store, move):
    """Every (path, text) `adopt` writes, in order: the records, the log, `SPEC.md`, then
    `.gitattributes` where it lacks the merge line."""
    texts = [(os.path.join(store.spec, "%04d-%s.md" % (number, st.slug(move.parsed[number]
                                                                       .title))), text)
             for number, text in sorted(move.texts.items())]
    texts.append((store.log, "".join(speclog.line(event) + "\n" for event in move.events)))
    texts.append((store.view, move.view))
    attributes = os.path.join(store.top, st.ATTRIBUTES)
    old = st.read_text(attributes) if os.path.lexists(attributes) else ""
    if st.MERGE_LINE not in (line.strip() for line in old.split("\n")):
        if old and not old.endswith("\n"):
            old += "\n"
        texts.append((attributes, old + st.MERGE_LINE + "\n"))
    return texts


def cmd_adopt(store, opts, out, err):
    if opts["file"] is None:
        raise _refuse("name the export FILE, an agentik.decisions.statements-export/1 object "
                      "already written; a new statement is written with agentik spec propose; "
                      "agentik spec adopt --help")
    refuse_a_store(store)
    move = Move(read(opts["file"]), store.top)
    found = move.differences()
    if found:
        raise st.Refusal("\n".join("adopt: %s" % line for line in found) + "\nadopt: %d "
                         "difference%s between the export and its replay; nothing written"
                         % (len(found), "" if len(found) == 1 else "s"), "differs", exit=1)
    if opts["preview"]:
        texts = texts_of(store, move)
        st.reqlint.write(out, summary(move, "Adopt") + "".join(
            "would write %s (%d bytes)\n" % (store.rel(path), len(text.encode("utf-8")))
            for path, text in texts) + "adopt --preview: nothing written\n")
        return 0
    st.main_tree_only(store, "adopt")
    with st.held(store, "adopt", err):
        refuse_a_store(store)
        texts = texts_of(store, move)
        made = st.make_folders(store, (store.spec,), "adopt")
        try:
            st.commit_texts(texts)
        except BaseException:
            st.remove_folders(made)
            raise
    st.reqlint.write(out, summary(move, "Adopted"))
    st.list_gates(store, "adopt", out, err)
    return 0
