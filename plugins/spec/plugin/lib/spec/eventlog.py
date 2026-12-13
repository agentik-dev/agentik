"""`log`: the spec store's events from `spec/log.jsonl`, oldest first, one line each.

`log` prints every event, a milestone's lines among them; `log N` the events naming spec
record N or a statement of it; `log N.K` statement N.K's adding and removing events; `log
--area A` the events of the records of area A; `log --milestone M` M's lines and, once M is
accepted, each statement in force at its acceptance as proven or in force. It writes nothing
and starts no process.

    cmd_log(args, path, out, err) -> exit code
"""

import datetime
import os
import re
import unicodedata

from . import record as rec
from . import speclog
from .store import DRAFTS, FOLDER, Refusal, ident_key, of_view, state_of


def event_line(event, state):
    """`<date> <event> spec record N Title: adds 9.1; removes 3.1, 3.2`; `<date>
    milestone-open M <title>` and `<date> milestone-accept M <source>; log <N>`."""
    if event["event"] == "milestone-open":
        return "%s milestone-open %d %s" % (event["date"], event["milestone"], event["title"])
    if event["event"] == "milestone-accept":
        return "%s milestone-accept %d %s; log %d" % (event["date"], event["milestone"],
                                                      event["source"], event["log"])
    number = event["spec"]
    parsed = state.records.get(number)
    parts = (["adds " + ", ".join(event["adds"])] if event.get("adds") else []) + \
        (["removes " + ", ".join(event["retires"])] if event.get("retires") else [])
    line = "%s %s spec record %d %s" % (event["date"], event["event"], number,
                                        parsed.title if parsed is not None else "(no file)")
    return line + (": " + "; ".join(parts) if parts else "")


def by_date(events):
    """`events` by date, oldest first, and in file order within a date: by the calendar
    date; an event whose date is no calendar date `YYYY-MM-DD` comes after the dated ones,
    in file order."""
    return sorted(events, key=calendar_key)


CALENDAR = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")


def calendar_key(event):
    """(0, its date) for an event whose date is a calendar date, else (1,)."""
    date = event.get("date")
    if isinstance(date, str) and CALENDAR.match(date):
        try:
            return (0, datetime.date.fromisoformat(date))
        except ValueError:
            pass
    return (1,)


def _names(event, number):
    """True when `event` is spec record `number`'s or adds or removes one of its
    statements."""
    prefix = "%d." % number
    return event["spec"] == number or any(
        ident.startswith(prefix) for ident in event.get("adds", []) + event.get("retires", []))


def _context(event, state):
    """The lines of the `## Context` section of the event's record, each indented; none
    where the record holds no such section."""
    parsed = state.records.get(event["spec"])
    if parsed is not None and "Context" not in parsed.sections:
        return []
    text = parsed.sections["Context"] if parsed is not None else "(no file)"
    return ["  " + line if line else "" for line in text.split("\n")]


def _drafts(folder):
    """{N: Record} of the drafts in `proposed/` that parse; the first by name keeps a
    number."""
    found = {}
    place = os.path.join(folder, DRAFTS)
    for name in sorted(os.listdir(place)) if os.path.isdir(place) else ():
        path = os.path.join(place, name)
        if not speclog.RECORD_FILE.match(name) or not os.path.isfile(path):
            continue
        try:
            with open(path, "rb") as handle:
                parsed = rec.parse(handle.read().decode("utf-8"))
        except (OSError, UnicodeDecodeError, rec.Malformed):
            continue
        found.setdefault(parsed.number, parsed)
    return found


def _named(folder, path):
    """`path`, in or at the store's folder `folder`, relative to the store's top, as the
    refusals of `log` name it whatever the working directory."""
    return os.path.relpath(path, os.path.dirname(folder))


def _no_record(folder, number):
    """`log N`'s refusal of a number nothing holds."""
    return "log: no spec record %d is in %s or its %s/" % (number, _named(folder, folder),
                                                           DRAFTS)


def cmd_log(args, path, out, err):
    """The log's events, oldest first; those naming spec record N or a statement of it;
    statement N.K's adding and removing events; an area's records. The milestone lines
    print in the first form alone. `--milestone M`, M's lines and, once M is accepted,
    each statement in force then, proven or in force."""
    folder = os.path.join(os.path.dirname(os.path.abspath(path)), FOLDER)
    state = state_of(of_view(path), "log")
    target, area = args.target, args.area
    if target is not None and area is not None:
        raise Refusal("log: name N, N.K or --area, not two of them")
    number = getattr(args, "milestone", None)
    if number is not None:
        if target is not None or area is not None:
            raise Refusal("log: --milestone M takes no N, N.K or --area beside it")
        _title, opened, accepted = state.milestones.get(number, (None, None, None))
        if opened is None:
            raise Refusal("log: no line of the log opens milestone %d" % number)
        # A milestone accepted twice has no one fold; the lint's line names it.
        again = [problem for problem in speclog._milestones(state.events)
                 if ": milestone %d is accepted again; " % number in problem]
        if again:
            err.writelines("log: %s\n" % problem for problem in again)
            return 1
        lines = [event_line(e, state) for e in state.events
                 if e["event"] in speclog.MILESTONE_EVENTS and e["milestone"] == number]
        if accepted is not None:
            event = accepted[1]
            then = speclog.before(state, event["log"])
            proven = event.get("proven")
            proven = {i for i in proven if isinstance(i, str)} if isinstance(proven, list) \
                else set()
            lines.append("in force at its acceptance:")
            lines += ["%s   %s" % (ident, "proven" if ident in proven else "in force")
                      for ident in sorted(then.live, key=ident_key)]
        out.writelines(line + "\n" for line in lines)
        return 0
    # `log N`, `log N.K` and `log --area` read the record events alone: by date, then in
    # file order within a date.
    events = by_date(event for _line, event in speclog.numbered(state.events))
    lines = []
    if area is not None:
        numbers = {n for n, parsed in state.records.items()
                   if parsed.area.casefold() == area.strip().casefold()}
        if not numbers:
            raise Refusal("log: no spec record in %s has the area %s"
                          % (_named(folder, folder), quoted(area.strip())))
        lines = [event_line(e, state) for e in events if e["spec"] in numbers]
    elif target is None:
        lines = [event_line(e, state) for e in by_date(state.events)]
    elif speclog.WHOLE_RECORD.match(target.strip()):
        number = int(target)
        if number not in state.records and number not in _drafts(folder):
            raise Refusal(_no_record(folder, number))
        lines = [event_line(e, state) for e in events if _names(e, number)]
    elif rec.IDENT.match(target.strip()):
        ident = target.strip()
        number = int(ident.split(".")[0])
        parsed = state.records.get(number)
        if parsed is None or ident not in parsed.adds:
            raise Refusal("log: no spec record in %s adds the statement %s"
                          % (_named(folder, folder), ident))
        for key in ("adds", "retires"):
            for event in events:
                if ident in event.get(key, []):
                    lines += [event_line(event, state)] + _context(event, state)
    else:
        raise Refusal("log: %s is neither a spec record number N nor a statement N.K"
                      % quoted(target))
    out.writelines(line + "\n" for line in lines)
    return 0


def quoted(value):
    """`value` between backticks, as the read verbs quote a name; a value that holds a
    backtick or a control character as `%r` shows it, so it stays one unambiguous line."""
    if "`" in value or any(unicodedata.category(ch) == "Cc" for ch in value):
        return repr(value)
    return "`%s`" % value
