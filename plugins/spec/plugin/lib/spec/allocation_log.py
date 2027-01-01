"""Allocation records, holder paths and due revisions derived from intake history."""

import json
import os
import re
import unicodedata
from typing import NamedTuple, Optional

import reqlint

from . import journal, requirements
from .journal import Refusal
from .record import is_date
from .fs import within
from .requirements import holder_of

FORMAT = "agentik.spec-allocation/1"
LOG = "allocation.jsonl"
FIELDS = ("format", "key", "id", "revision", "date")
TARGETS = ("statements", "choices", "deferred", "proposal")
# a repo as `statements --json` names it: the base name of a checkout's folder
REPO_NAME = r"[A-Za-z0-9_][A-Za-z0-9._-]{0,99}"
_NUMBER = r"[1-9][0-9]{0,8}"
# a statement's id as the store reads it (`N.K`, K from 0), and a record's number
STATEMENT = re.compile(r"^%s/%s\.(?:0|%s)\Z" % (REPO_NAME, _NUMBER, _NUMBER))
CHOICE = re.compile(r"^%s/%s\Z" % (REPO_NAME, _NUMBER))
PROPOSAL = re.compile(r"^P[1-9][0-9]*\Z")
FORMS = {"statements": (STATEMENT, "<repo>/<N.K>"), "choices": (CHOICE, "<repo>/<N>")}
KNOWN = frozenset(FIELDS + TARGETS)
TAKES = ("sentence", "quality")


class Place(NamedTuple):
    holder: str
    folder: str
    keydir: str
    intake: str
    log: str
    proposals: str


# ---- the line ----------------------------------------------------------------------------

def line_bytes(key, id_, revision, date, target):
    """One line's bytes: `target` is a dict of `statements` and/or `choices` (lists), or of
    `deferred` (the reason) or `proposal` (`P<n>`)."""
    obj = {"format": FORMAT, "key": key, "id": id_, "revision": revision, "date": date}
    obj.update(target)
    return (json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            + "\n").encode("utf-8")


def target_of(line):
    """The target fields of a line read back, as a dict."""
    return dict((k, line[k]) for k in TARGETS if k in line)


# ---- the reader --------------------------------------------------------------------------

def _values(n, obj, name):
    values = obj[name]
    form, words = FORMS[name]
    if not isinstance(values, list) or not values:
        return "line %d's `%s` is no list of one or more values" % (n, name)
    seen = set()
    for value in values:
        if not isinstance(value, str) or not form.match(value):
            return "line %d's `%s` holds `%s`, not of the form %s" % (n, name, journal.shown(value),
                                                                      words)
        if value in seen:
            return "line %d's `%s` holds `%s` twice" % (n, name, journal.shown(value))
        seen.add(value)
    return None


# a character a reason never holds: a control (Unicode category Cc: the C0 and C1 controls
# and DEL, a tab and NEL among them), a lone surrogate (category Cs: what a byte that is not
# UTF-8 becomes in an argument) and the line and paragraph separators
BREAKS = frozenset("\u2028\u2029")
REFUSED = ("Cc", "Cs")


def one_line(text):
    """Whether a deferral's reason is one line of visible text, not empty: no character of
    category Cc or Cs, no U+2028 and no U+2029. A space, a no-break space and a letter outside
    ASCII are text."""
    return isinstance(text, str) and bool(text.strip()) and not any(
        c in BREAKS or unicodedata.category(c) in REFUSED for c in text)


def _fault(n, obj, key, before):
    """What makes line `n` no line of the log, or None."""
    if not isinstance(obj, dict) or not isinstance(obj.get("format"), str):
        return "line %d is no %s object" % (n, FORMAT)
    if obj["format"] != FORMAT:
        return "line %d is of format `%s`, not %s" % (n, journal.shown(obj["format"]), FORMAT)
    for name in obj:
        if name not in KNOWN:
            return "line %d has the unknown field `%s`" % (n, reqlint.shown(name))
    if not isinstance(obj.get("key"), str):
        return "line %d has no key" % n
    if key is not None and obj["key"] != key:
        return "line %d is of key `%s`, not `%s`" % (n, journal.shown(obj["key"]), key)
    id_ = obj.get("id")
    if not isinstance(id_, str) or reqlint.kind_of(id_) not in TAKES:
        return "line %d's id `%s` is no sentence or quality" % (n, journal.shown(id_))
    revision = obj.get("revision")
    if type(revision) is not int or not 1 <= revision <= reqlint.LAST_REVISION:
        return "line %d has no revision, a whole number from 1 to %d" % (
            n, reqlint.LAST_REVISION)
    if before is not None and revision < before:
        return "line %d's revision %d is below line %d's, %d" % (n, revision, n - 1, before)
    date = obj.get("date")
    if not is_date(date):
        return "line %d has no date of the form YYYY-MM-DD" % n
    present = [name for name in TARGETS if name in obj]
    if not present:
        return "line %d has no target: statements, choices, deferred or proposal" % n
    if len(present) > 1 and present != ["statements", "choices"]:
        alone = [p for p in present if p in ("deferred", "proposal")][0]
        other = [p for p in present if p != alone][0]
        return "line %d has `%s` beside `%s`" % (n, alone, other)
    for name in present:
        if name in FORMS:
            fault = _values(n, obj, name)
            if fault:
                return fault
        elif name == "deferred" and not one_line(obj[name]):
            return "line %d's `deferred` is not one line of text" % n
        elif name == "proposal" and (not isinstance(obj[name], str)
                                     or not PROPOSAL.match(obj[name])):
            return "line %d's `proposal` `%s` is not of the form P<n>" % (n, journal.shown(obj[name]))
    return None


def read_lines(data: bytes, key=None) -> list[dict]:
    """The lines of a log's bytes, as objects, oldest first; a Refusal (`bad_log`) that names
    the line. A log is zero bytes or lines each ended by one newline."""
    found, before = [], None
    for n, obj in journal.lines(data):
        fault = _fault(n, obj, key, before)
        if fault:
            raise Refusal(fault, "bad_log")
        before = obj["revision"]
        found.append(obj)
    return found


def read_log(path, key):
    """The allocation log's lines; an absent log is an empty one. A log that cannot be read is
    a Refusal that names the path and the line."""
    return _parsed(path, _taken(path), key)


def _taken(path):
    """The log's bytes, None where it is absent, or the OSError its read raised."""
    if not os.path.lexists(path):
        return None
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError as exc:
        return exc


def _parsed(path, data, key):
    if data is None:
        return []
    if isinstance(data, OSError):
        raise Refusal("%s: cannot read the allocation log (%s)" % (
            reqlint.shown(path, None), data.strerror or data.__class__.__name__), "bad_log")
    try:
        return read_lines(data, key)
    except Refusal as exc:
        raise Refusal("%s: %s" % (reqlint.shown(path, None), exc.message), exc.code) from exc


def read_key(place, key, writing=False):
    """(history, lines): a key's intake log and its allocation log, as every reader of the two
    and the writer read them. The allocation log is read first and the intake log after it:
    the intake log only grows, so a line a writer appends between the two reads is at or below
    the intake log's last revision. Its bytes are parsed after the intake log is read, so a key
    whose two logs are both refused names the intake log's fault. A line above the intake log's
    last revision, which the writer never writes, is a Refusal (`bad_log`): it would stand as
    the line in force for its id's later changes."""
    data = _taken(place.log)
    history = requirements.read_log(place.intake, key)
    lines = _parsed(place.log, data, key)
    revision = history[-1]["revision"] if history else None
    above = next((n for n, line in enumerate(lines, 1)
                  if revision is None or line["revision"] > revision), None)
    if above is None:
        return history, lines
    if writing and revision is not None:
        # a line at the intake's revision would fall below the log's last line
        raise Refusal("%s: the allocation log's last line is at revision %d, above the intake "
                      "log's last revision, %d; nothing written"
                      % (key, lines[-1]["revision"], revision), "bad_log")
    why = ("above the intake log's last revision, %d" % revision if revision is not None
           else "and the intake log holds no revision")
    raise Refusal("%s: line %d of the allocation log is at revision %d, %s%s"
                  % (key, above, lines[above - 1]["revision"], why,
                     "; nothing written" if writing else ""), "bad_log")


# ---- the place ---------------------------------------------------------------------------

def place_of(start, key: str, holder=None) -> Place:
    """The records holder found from the folder `start` (or `holder`, where it is given) and
    the paths of `key` in it; a Refusal (exit 2) for a key that is no key, no holder, no folder
    of the key, or a folder or log that leads out of `requirements/` through a link."""
    if not reqlint.KEY_VALUE.match(key):
        raise Refusal("`%s` is no key: lower-case letters, digits and `-`, a letter first"
                      % reqlint.shown(key), "bad_place")
    holder = holder or holder_of(start)
    folder = os.path.join(holder, "requirements")
    keydir = os.path.join(folder, key)
    place = Place(holder, folder, keydir, os.path.join(keydir, "intake.jsonl"),
                  os.path.join(keydir, LOG), os.path.join(keydir, "proposals.jsonl"))
    for what, where in (("the folder", keydir), ("the intake log", place.intake),
                        ("the allocation log", place.log),
                        ("the proposals log", place.proposals)):
        if os.path.lexists(where) and not within(folder, where):
            raise Refusal("%s %s leads out of %s through a link"
                          % (what, reqlint.shown(where, None), reqlint.shown(folder, None)),
                          "bad_place")
    if not os.path.isdir(keydir):
        raise Refusal("key `%s` has no folder %s" % (key, reqlint.shown(keydir, None)),
                      "bad_place")
    return place


def removed_at(history):
    """Each id removed by a line of the intake log, to that line's revision: a removed group's
    sentences with it."""
    gone, ever = {}, set()
    for line in history:
        ever.update(line["ids"])
        for id_ in line["removed"]:
            gone.setdefault(id_, line["revision"])
        for s in ever:
            if reqlint.kind_of(s) == "sentence" and reqlint.group_of(s) in gone:
                gone.setdefault(s, gone[reqlint.group_of(s)])
    return gone


def held_by(id_, questions):
    """The questions of an intake line that name the id, itself or by its group, in order."""
    found = []
    if isinstance(questions, dict):
        for q, named in questions.items():
            if isinstance(named, list) and requirements.question_names(id_, set(
                    x for x in named if isinstance(x, str))):
                found.append(q)
    return found


# ---- the due revision --------------------------------------------------------------------

DUE_CLASSES = ("added", "reworded", "group changed", "released")
# `closed`: the close that set the due revision, (proposal, word), or None; `named`: the closed
# proposal its line in force names, (proposal, word), where that line is read as none, or None
class Due(NamedTuple):
    id: str
    due: int
    line: Optional[dict]
    held: list[str]
    closed: Optional[tuple[str, str]] = None
    named: Optional[tuple[str, str]] = None


def file_order(id_):
    """A sentence's or a quality's place in a requirements file: the sentences by group and
    number, then the qualities."""
    if reqlint.kind_of(id_) == "sentence":
        group, n = id_.split(".", 1)
        return (0, int(group[1:]), int(n))
    return (1, int(id_[1:]), 0)


def due_of(history, lines, known=None) -> list[Due]:
    """Each sentence and quality of the intake log's last line, in file order, as a `Due`: its
    due revision (the newest revision whose delta classes it added, reworded, group changed or
    released, by replaying `intake.delta` over the log, or at which a proposal of `known`
    whose `against` holds it closed, but closed `removed`), its line in force (the newest line
    for it at that revision or a later one) or None, the questions of the last line that hold
    it, the close that set its due revision, and the closed proposal its line in force names.
    A line below the due revision and a line for an id not in the answer are history. Where the
    line in force names a closed proposal, of any close word, the id has no line in force: an
    older line is never read in its place. `known` is the key's proposals
    (`proposals.proposals_of`), or None where they are not read."""
    if not history:
        return []
    due = {}
    for i, line in enumerate(history):
        _order, classes, _held = requirements.delta(line, history[:i])
        for id_, kind in classes.items():
            if kind in DUE_CLASSES:
                due[id_] = line["revision"]
    last, gone = history[-1], removed_at(history)
    ids = sorted((id_ for id_ in last["ids"]
                  if reqlint.kind_of(id_) in TAKES and id_ not in gone), key=file_order)
    by, shut = {}, {}
    for p in (known or {}).values():
        if p.close is None:
            continue
        shut[p.id] = p.close["closed"]
        if p.close["closed"] == "removed":
            continue
        for id_ in p.record["against"]:
            if p.close["revision"] >= due.get(id_, last["revision"]):
                due[id_] = p.close["revision"]
                by[id_] = (p.id, p.close["closed"])
    force = {}
    for line in lines:
        id_ = line["id"]
        if id_ in due and line["revision"] >= due[id_]:
            force[id_] = line
    named = {}
    for id_, line in list(force.items()):
        if line.get("proposal") in shut:
            named[id_] = (line["proposal"], shut[line["proposal"]])
            del force[id_]
    return [Due(id_, due.get(id_, last["revision"]), force.get(id_),
                held_by(id_, last.get("questions")), by.get(id_), named.get(id_))
            for id_ in ids]


def state_of(item: Due) -> str:
    """An id's state for the check: held, owed, or what its line in force sends it to."""
    if item.held:
        return "held"
    if item.line is None:
        return "owed"
    if "statements" in item.line:
        return "allocated"
    if "choices" in item.line:
        return "choices"
    return "deferred" if "deferred" in item.line else "proposal"


def keys_of(holder):
    """The keys of the holder that have an intake log, in name order."""
    folder = os.path.join(holder, "requirements")
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    return [n for n in names if reqlint.KEY_VALUE.match(n)
            and os.path.isfile(os.path.join(folder, n, "intake.jsonl"))]
