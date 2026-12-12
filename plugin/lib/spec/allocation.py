"""The allocation log of a requirements key: its line, its reader and its writer.

`requirements/<key>/allocation.jsonl` sits in the records holder beside the intake log. A line
sends a sentence or a quality of the key, at a revision taken in, to statements and/or choices
named with their repo, to a deferral with its reason, or to a proposal. The log is append-only;
the newest line of an id is the one in force. A line's bytes follow the intake log's rules:
keys sorted, no space, UTF-8 as itself, one newline.

    agentik spec allocation <key> <id>... (--to <repo>/<N.K>)... (--choice <repo>/<N>)...
                            [--dry-run] [--json]
    agentik spec allocation <key> <id>... --defer <reason> [--dry-run] [--json]
    agentik spec allocation <key> <id>... --proposal P<n> [--dry-run] [--json]

The writer finds the holder from the working folder, as `status --check` does, takes the intake
log's last revision and the date as the intake reads it, and appends one line for each id in
one write, or nothing. It checks no statement against a store and commits nothing.
"""

import collections
import datetime
import json
import os
import re
import sys
import unicodedata

import reqlint

from .intake import Refusal, error_object, holder_of, shown_path, today, within
from . import intake

FORMAT = "agentik.spec-allocation/1"
WRITE_SCHEMA = "agentik.spec.allocation-write/1"
LOG = "allocation.jsonl"
FIELDS = ("format", "key", "id", "revision", "date")
TARGETS = ("statements", "choices", "deferred", "proposal")
# a repo as `statements --json` names it: the base name of a checkout's folder
_REPO = r"[A-Za-z0-9_][A-Za-z0-9._-]{0,99}"
_NUMBER = r"[1-9][0-9]{0,8}"
# a statement's id as the store reads it (`N.K`, K from 0), and a record's number
STATEMENT = re.compile(r"^%s/%s\.(?:0|%s)\Z" % (_REPO, _NUMBER, _NUMBER))
CHOICE = re.compile(r"^%s/%s\Z" % (_REPO, _NUMBER))
PROPOSAL = re.compile(r"^P[1-9][0-9]*\Z")
DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
FORMS = {"statements": (STATEMENT, "<repo>/<N.K>"), "choices": (CHOICE, "<repo>/<N>")}
KNOWN = frozenset(FIELDS + TARGETS)
TAKES = ("sentence", "quality")

Place = collections.namedtuple("Place", "holder folder keydir intake log proposals")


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

def _pairs(pairs):
    found = {}
    for name, value in pairs:
        if name in found:
            raise ValueError("twice: %s" % name)
        found[name] = value
    return found


def _whole(s):
    # a number too long to be a revision reads as None, as reqlint reads the intake log
    return int(s) if len(s) <= 20 else None


def _shown(value):
    return reqlint.shown(value) if isinstance(value, str) else json.dumps(value)[:40]


def _values(n, obj, name):
    values = obj[name]
    form, words = FORMS[name]
    if not isinstance(values, list) or not values:
        return "line %d's `%s` is no list of one or more values" % (n, name)
    seen = set()
    for value in values:
        if not isinstance(value, str) or not form.match(value):
            return "line %d's `%s` holds `%s`, not of the form %s" % (n, name, _shown(value),
                                                                      words)
        if value in seen:
            return "line %d's `%s` holds `%s` twice" % (n, name, _shown(value))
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
        return "line %d is of format `%s`, not %s" % (n, _shown(obj["format"]), FORMAT)
    for name in obj:
        if name not in KNOWN:
            return "line %d has the unknown field `%s`" % (n, reqlint.shown(name))
    if not isinstance(obj.get("key"), str):
        return "line %d has no key" % n
    if key is not None and obj["key"] != key:
        return "line %d is of key `%s`, not `%s`" % (n, _shown(obj["key"]), key)
    id_ = obj.get("id")
    if not isinstance(id_, str) or reqlint.kind_of(id_) not in TAKES:
        return "line %d's id `%s` is no sentence or quality" % (n, _shown(id_))
    revision = obj.get("revision")
    if type(revision) is not int or not 1 <= revision <= reqlint.LAST_REVISION:
        return "line %d has no revision, a whole number from 1 to %d" % (
            n, reqlint.LAST_REVISION)
    if before is not None and revision < before:
        return "line %d's revision %d is below line %d's, %d" % (n, revision, n - 1, before)
    date = obj.get("date")
    if not isinstance(date, str) or not DATE.match(date) or not _real_date(date):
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
            return "line %d's `proposal` `%s` is not of the form P<n>" % (n, _shown(obj[name]))
    return None


def _real_date(text):
    try:
        datetime.date(int(text[:4]), int(text[5:7]), int(text[8:]))
    except ValueError:
        return False
    return True


def read_lines(data, key=None):
    """The lines of a log's bytes, as objects, oldest first; a Refusal (`bad_log`) that names
    the line. A log is zero bytes or lines each ended by one newline."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Refusal("line %d is not UTF-8" % (data.count(b"\n", 0, exc.start) + 1),
                      "bad_log")
    raws = text.split("\n")
    last = raws.pop()
    if last:
        raise Refusal("line %d has no newline at its end" % (len(raws) + 1), "bad_log")
    found, before = [], None
    loads = json.JSONDecoder(object_pairs_hook=_pairs, parse_int=_whole).decode
    for n, raw in enumerate(raws, 1):
        if not raw.strip():
            raise Refusal("line %d is blank" % n, "bad_log")
        try:
            obj = loads(raw)
        except (ValueError, RecursionError):
            raise Refusal("line %d is not JSON" % n, "bad_log")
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
        raise Refusal("%s: %s" % (reqlint.shown(path, None), exc.message), exc.code)


def read_key(place, key, writing=False):
    """(history, lines): a key's intake log and its allocation log, as every reader of the two
    and the writer read them. The allocation log is read first and the intake log after it:
    the intake log only grows, so a line a writer appends between the two reads is at or below
    the intake log's last revision. Its bytes are parsed after the intake log is read, so a key
    whose two logs are both refused names the intake log's fault. A line above the intake log's
    last revision, which the writer never writes, is a Refusal (`bad_log`): it would stand as
    the line in force for its id's later changes."""
    data = _taken(place.log)
    history = intake.read_log(place.intake, key)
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

def place_of(start, key, holder=None):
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


# ---- the writer --------------------------------------------------------------------------

def _value(argv, i, word, name):
    """(value, next index) of an option that takes a value, in either form."""
    if word.startswith(name + "="):
        return word[len(name) + 1:], i + 1
    if i + 1 >= len(argv):
        raise Refusal("%s needs a value; agentik spec allocation --help" % name)
    value = argv[i + 1]
    if value.startswith("--"):
        raise Refusal("%s needs a value and the next word is `%s`; write %s=VALUE for a value "
                      "that starts with `--`; agentik spec allocation --help"
                      % (name, reqlint.shown(value), name))
    return value, i + 2


def parse_write(argv):
    """(key, ids, target, dry, as_json); a Refusal for a usage error."""
    words, to, choices, defer, dry, as_json = [], [], [], None, False, False
    proposal = None
    i = 0
    while i < len(argv):
        word = argv[i]
        name = word.split("=", 1)[0]
        if word == "--dry-run" and not dry:
            dry, i = True, i + 1
        elif word == "--json" and not as_json:
            as_json, i = True, i + 1
        elif name == "--proposal" and proposal is None:
            proposal, i = _value(argv, i, word, name)
            if not PROPOSAL.match(proposal):
                raise Refusal("--proposal `%s` is not of the form P<n>; agentik spec allocation "
                              "--help" % reqlint.shown(proposal))
        elif name in ("--to", "--choice"):
            value, i = _value(argv, i, word, name)
            listed, (form, shape) = ((to, FORMS["statements"]) if name == "--to"
                                     else (choices, FORMS["choices"]))
            if not form.match(value):
                raise Refusal("%s `%s` is not of the form %s; agentik spec allocation --help"
                              % (name, reqlint.shown(value), shape))
            if value in listed:
                raise Refusal("%s `%s` is given twice" % (name, reqlint.shown(value)))
            listed.append(value)
        elif name == "--defer" and defer is None:
            defer, i = _value(argv, i, word, name)
            if not one_line(defer):
                raise Refusal("--defer takes a reason of one line, not empty, with no control "
                              "character, no byte that is not UTF-8 and no line or paragraph "
                              "separator")
        elif word.startswith("-") and word != "-":
            raise Refusal("no option `%s` here; agentik spec allocation --help"
                          % reqlint.shown(word))
        else:
            words.append(word)
            i += 1
    if not words:
        raise Refusal("name a key and one or more ids; agentik spec allocation --help")
    if len(words) < 2:
        raise Refusal("name one or more ids after the key; agentik spec allocation --help")
    if proposal is not None and (to or choices or defer is not None):
        raise Refusal("--proposal takes the place of --to, --choice and --defer, never beside "
                      "them")
    if defer is not None and (to or choices):
        raise Refusal("--defer takes the place of --to and --choice, never beside them")
    if defer is None and proposal is None and not (to or choices):
        raise Refusal("give a target: --to <repo>/<N.K>, --choice <repo>/<N>, --defer "
                      "<reason> or --proposal P<n>; agentik spec allocation --help")
    target = {"deferred": defer} if defer is not None else {}
    if proposal is not None:
        target["proposal"] = proposal
    if to:
        target["statements"] = to
    if choices:
        target["choices"] = choices
    ids = []
    for id_ in words[1:]:
        if id_ not in ids:
            ids.append(id_)
    return words[0], ids, target, dry, as_json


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
            if isinstance(named, list) and intake._named(id_, set(
                    x for x in named if isinstance(x, str))):
                found.append(q)
    return found


def refusal_of(id_, history, gone):
    """Why the writer refuses a line for `id_` at the intake log's last revision, or None."""
    if not history:
        return "no revision of this key is taken in"
    last = history[-1]
    kind = reqlint.kind_of(id_)
    if kind in ("goal", "non-goal", "group"):
        return "a %s takes no allocation line" % kind
    if id_ in gone:
        return "removed at revision %d" % gone[id_]
    if id_ not in last["ids"] or kind not in TAKES:
        return "not in revision %d, the last taken in" % last["revision"]
    named = held_by(id_, last.get("questions"))
    if named:
        return "an open question holds it (%s)" % " ".join(named)
    return None


def proposal_refusal(id_, number, known):
    """Why a line for `id_` to the proposal `number` is refused, of the proposals `known`
    (`proposals.proposals_of`), or None: the log lacks it, it is closed, or it does not name
    the id."""
    found = known.get(number)
    if found is None:
        return "%s is not in the proposals log" % number
    if found.close is not None:
        return "%s is closed (%s)" % (number, found.close["closed"])
    if id_ not in found.record["against"]:
        return "%s does not name it" % number
    return None


def append(path, data):
    """`data` appended to the log in one write, or the log left as it was. A log whose last
    line has no newline is never appended to."""
    fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o666)
    try:
        append_to(fd, data)
    finally:
        os.close(fd)


def append_to(fd, data):
    """`data` appended to the log open at `fd` (read and write, append) in one write and
    synced, or the log cut back to its size before; the caller closes `fd`."""
    size = os.fstat(fd).st_size
    if size and os.pread(fd, 1, size - 1) != b"\n":
        raise OSError("the log's last line has no newline at its end")
    try:
        if os.write(fd, data) != len(data):
            raise OSError("the lines were written short")
        os.fsync(fd)
    except BaseException:
        os.ftruncate(fd, size)
        raise


def _answer(key, revision, written, log, lines, same):
    return {"schema": WRITE_SCHEMA, "ok": True, "tool": "spec", "key": key,
            "revision": revision, "written": written, "log": log, "lines": lines,
            "same": same}


def run_write(argv, env):
    """(exit, stdout text); raises Refusal for exit 2."""
    key, ids, target, dry, as_json = parse_write(argv)
    date = today(env)
    place = place_of(os.getcwd(), key)
    history, lines = read_key(place, key, writing=True)
    revision = history[-1]["revision"] if history else None
    gone = removed_at(history)
    refused = [(id_, refusal_of(id_, history, gone)) for id_ in ids]
    if "proposal" in target:
        from . import proposals
        known = proposals.proposals_at(place, key)
        refused = [(id_, why or proposal_refusal(id_, target["proposal"], known))
                   for id_, why in refused]
    refused = [(id_, why) for id_, why in refused if why]
    if refused:
        if as_json:
            obj = _answer(key, revision, False, place.log, [], [])
            obj["refused"] = [{"id": id_, "reason": why} for id_, why in refused]
            return 1, json.dumps(obj, ensure_ascii=True) + "\n"
        return 1, "".join("allocation: %s: %s: %s\n" % (key, reqlint.shown(id_), why)
                          for id_, why in refused)
    newest = {}
    for line in lines:
        newest[line["id"]] = line
    same, chunks, objs = [], [], []
    for id_ in ids:
        old = newest.get(id_)
        if old is not None and old["revision"] == revision and target_of(old) == target:
            same.append(id_)
            continue
        data = line_bytes(key, id_, revision, date, target)
        chunks.append(data)
        objs.append(json.loads(data.decode("utf-8")))
    if chunks and not dry:
        try:
            append(place.log, b"".join(chunks))
        except OSError as exc:
            raise Refusal("%s: cannot append to the allocation log (%s)"
                          % (reqlint.shown(place.log, None), exc.strerror or str(exc)),
                          "write_failed")
    if as_json:
        return 0, json.dumps(_answer(key, revision, bool(chunks) and not dry, place.log, objs,
                                     same), ensure_ascii=True) + "\n"
    out = []
    if same:
        out.append("allocation: %s: left out, its newest line already says this at revision "
                   "%d: %s" % (key, revision, " ".join(same)))
    if chunks:
        out.append("allocation: %s revision %d: %s %s to %s"
                   % (key, revision, " ".join(o["id"] for o in objs),
                      "would be appended" if dry else "appended", shown_path(place.log)))
    else:
        out.append("allocation: %s revision %d: nothing to write" % (key, revision))
    return 0, "\n".join(out) + "\n"


# ---- the due revision --------------------------------------------------------------------

DUE_CLASSES = ("added", "reworded", "group changed", "released")
# `closed`: the close that set the due revision, (proposal, word), or None; `named`: the closed
# proposal its line in force names, (proposal, word), where that line is read as none, or None
Due = collections.namedtuple("Due", "id due line held closed named", defaults=(None, None))


def file_order(id_):
    """A sentence's or a quality's place in a requirements file: the sentences by group and
    number, then the qualities."""
    if reqlint.kind_of(id_) == "sentence":
        group, n = id_.split(".", 1)
        return (0, int(group[1:]), int(n))
    return (1, int(id_[1:]), 0)


def due_of(history, lines, known=None):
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
        _order, classes, _held = intake.delta(line, history[:i])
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


def state_of(item):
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


# ---- the check ---------------------------------------------------------------------------

CHECK_SCHEMA = "agentik.spec.allocation/1"
STATEMENTS_SCHEMA = "agentik.spec.statements/1"
STATES = (("allocated", "allocated"), ("choices", "by choices alone"),
          ("deferred", "deferred"), ("proposal", "to a proposal"), ("held", "held"),
          ("owed", "owed"))
BY = {"rewords": "reworded as", "replaces": "replaced by"}
KINDS = ("rewords", "replaces", "retires", "unbuilt")
ROWS_SCHEMA = "agentik.rows/1"
ROWS_TOOL = "agentik decisions rows --json"
STDIN_TWICE = "--rows - and --statements - read standard input once, and it is given to both"
NO_CLOSED = "no row: closed rows not read, the file has no closed list"


def parse_check(argv):
    """(key or None, the --statements values, the --rows value or None, as_json); a Refusal
    for a usage error."""
    words, files, rows, as_json, check = [], [], None, False, False
    i = 0
    while i < len(argv):
        word = argv[i]
        name = word.split("=", 1)[0]
        if word == "--check" and not check:
            check, i = True, i + 1
        elif word == "--json" and not as_json:
            as_json, i = True, i + 1
        elif name == "--statements":
            value, i = _value(argv, i, word, name)
            if value == "-" and "-" in files:
                raise Refusal("--statements - reads standard input once, and it is given twice")
            if value == "-" and rows == "-":
                raise Refusal(STDIN_TWICE)
            files.append(value)
        elif name == "--rows":
            if rows is not None:
                raise Refusal("--rows is given twice; agentik spec allocation --help")
            rows, i = _value(argv, i, word, name)
            if rows == "-" and "-" in files:
                raise Refusal(STDIN_TWICE)
        elif word.startswith("-"):
            raise Refusal("no option `%s` with --check; agentik spec allocation --help"
                          % reqlint.shown(word))
        else:
            words.append(word)
            i += 1
    if len(words) > 1:
        raise Refusal("--check takes one key or none; agentik spec allocation --help")
    return (words[0] if words else None), files, rows, as_json


def _by_form(by):
    """Whether a `removed` entry's `by` is of the schema's form: its `record`, its `kind` and
    the `statement` that took its place, a string or null, each key present."""
    return isinstance(by, dict) and type(by.get("record")) is int \
        and by.get("kind") in KINDS and "statement" in by \
        and (by["statement"] is None or isinstance(by["statement"], str))


def _list_of(name, data):
    """One statements list's (repo, {id: statement}, {id: by} or None), from its bytes."""
    shown = "standard input" if name == "-" else reqlint.shown(name, None)
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise Refusal("%s is not JSON" % shown, "bad_statements")
    good = isinstance(obj, dict) and obj.get("schema") == STATEMENTS_SCHEMA \
        and obj.get("ok") is True and isinstance(obj.get("repo"), str) and re.match(r"^%s\Z" % _REPO, obj["repo"]) \
        and isinstance(obj.get("statements"), list) \
        and all(isinstance(s, dict) and isinstance(s.get("id"), str) for s in obj["statements"]) \
        and isinstance(obj.get("removed", []), list) \
        and all(isinstance(s, dict) and isinstance(s.get("id"), str) and _by_form(s.get("by"))
                for s in obj.get("removed", []))
    if not good:
        raise Refusal("%s is no %s object of `agentik spec statements --json`"
                      % (shown, STATEMENTS_SCHEMA), "bad_statements")
    live = dict((s["id"], s) for s in obj["statements"])
    removed = None
    if "removed" in obj:
        removed = dict((s["id"], s["by"]) for s in obj["removed"])
    return obj["repo"], live, removed


def read_lists(files, stdin):
    """{repo: (live, removed)} of the --statements files, or of the working checkout's own
    store where none is given and it has one."""
    found = {}
    if not files:
        from . import store
        try:
            here = store.place(os.getcwd())
            obj = store.statements_answer(here, True) if here.exists() else None
        except store.Refusal as exc:
            raise Refusal("the working checkout's spec store cannot be read: %s"
                          % exc.message, "bad_statements")
        if obj is not None:
            repo, live, removed = _list_of("the store", json.dumps(obj).encode("utf-8"))
            found[repo] = (live, removed)
        return found
    for name in files:
        if name == "-":
            data = stdin.read()
        else:
            try:
                with open(name, "rb") as fh:
                    data = fh.read()
            except OSError as exc:
                raise Refusal("%s: cannot read the statements list (%s)" % (
                    reqlint.shown(name, None), exc.strerror or exc.__class__.__name__),
                    "bad_statements")
        repo, live, removed = _list_of(name, data)
        if repo in found:
            raise Refusal("two statements lists of the repo `%s`" % repo)
        found[repo] = (live, removed)
    return found


def _row_named(shown, part, n, row):
    """How a refusal names a row: by its `row` value where it is a string, else by place."""
    if isinstance(row, dict) and isinstance(row.get("row"), str):
        return "%s: row `%s` of `%s`" % (shown, reqlint.shown(row["row"]), part)
    return "%s: row %d of `%s`" % (shown, n, part)


def read_rows(name, stdin):
    """(the statements the rows of one `agentik.rows/1` object name, as a set; whether it has
    its `closed` list), from the file `name` or, for `-`, standard input."""
    shown = "standard input" if name == "-" else reqlint.shown(name, None)
    if name == "-":
        data = stdin.read()
    else:
        try:
            with open(name, "rb") as fh:
                data = fh.read()
        except OSError as exc:
            raise Refusal("%s: cannot read the rows file (%s)" % (
                shown, exc.strerror or exc.__class__.__name__), "bad_rows")
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise Refusal("%s is not JSON" % shown, "bad_rows")
    if not (isinstance(obj, dict) and obj.get("schema") == ROWS_SCHEMA
            and obj.get("ok") is True):
        raise Refusal("%s is no %s object of `%s`" % (shown, ROWS_SCHEMA, ROWS_TOOL), "bad_rows")
    named = set()
    for part in ("rows", "closed"):
        if part == "closed" and part not in obj:
            continue
        if not isinstance(obj.get(part), list):
            raise Refusal("%s: `%s` is no list" % (shown, part), "bad_rows")
        for n, row in enumerate(obj[part], 1):
            which = _row_named(shown, part, n, row)
            if not isinstance(row, dict):
                raise Refusal("%s is no object" % which, "bad_rows")
            if "statements" not in row:
                raise Refusal("%s has no `statements` key" % which, "bad_rows")
            if not isinstance(row["statements"], list):
                raise Refusal("%s: `statements` is no list" % which, "bad_rows")
            for value in row["statements"]:
                if not (isinstance(value, str) and STATEMENT.match(value)):
                    raise Refusal("%s: `%s` is not of the form <repo>/<N.K>" % (
                        which, reqlint.shown(value if isinstance(value, str)
                                             else json.dumps(value))), "bad_rows")
                named.add(value)
    return named, "closed" in obj


def keys_of(holder):
    """The keys of the holder that have an intake log, in name order."""
    folder = os.path.join(holder, "requirements")
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    return [n for n in names if reqlint.KEY_VALUE.match(n)
            and os.path.isfile(os.path.join(folder, n, "intake.jsonl"))]


def _gone_why(value, removed):
    repo = value.split("/", 1)[0]
    by = (removed or {}).get(value.split("/", 1)[1])
    if by is None:
        return "%s, not in %s's list" % (value, repo)
    if by.get("statement"):
        return "%s, %s %s/%s" % (value, BY.get(by.get("kind"), "replaced by"), repo,
                                 by["statement"])
    if by.get("kind") == "unbuilt":
        return "%s, closed unbuilt by spec record %d" % (value, by["record"])
    return "%s, retired by spec record %d" % (value, by["record"])


def check_key(key, items, lists, known=None):
    """The findings of one key's ids: (id, finding, statement, said) in the ids' order;
    `known` is the key's proposals (`proposals.proposals_of`), where they are read."""
    findings = []
    for item in items:
        if item.held:
            continue
        if item.line is None:
            if item.closed:
                why = ": %s closed %s" % item.closed
            elif item.named:
                why = ": its line names %s, closed %s" % item.named
            else:
                why = ""
            findings.append((item.id, "owed", None, "owed since revision %d%s" % (item.due, why)))
            continue
        number = item.line.get("proposal")
        if number is not None and known is not None:
            found = known.get(number)
            if found is None:
                findings.append((item.id, "no proposal", None,
                                 "no proposal: %s, not in the proposals log" % number))
            elif item.id not in found.record["against"]:
                findings.append((item.id, "no proposal", None,
                                 "no proposal: %s does not name %s" % (number, item.id)))
        for value in item.line.get("statements", []):
            repo, number = value.split("/", 1)
            if repo not in lists:
                findings.append((item.id, "unread", value, "unread: %s, no list of %s given"
                                 % (value, repo)))
            elif number not in lists[repo][0]:
                findings.append((item.id, "not in force", value,
                                 "not in force: " + _gone_why(value, lists[repo][1])))
    return findings


def _record_of(ident, s):
    """The spec record of a statement of a list."""
    if type(s.get("record")) is int:
        return s["record"]
    return int(ident.split(".")[0]) if ident.split(".")[0].isdigit() else 0


def unallocated(lists, named):
    """Each spec record of the lists with statements no line in force names: (repo, record,
    [statement values]), by repo and record."""
    found = collections.OrderedDict()
    for repo in sorted(lists):
        for ident, s in lists[repo][0].items():
            value = "%s/%s" % (repo, ident)
            if value not in named:
                found.setdefault((repo, _record_of(ident, s)), []).append(value)
    return [(repo, record, values) for (repo, record), values in found.items()]


def no_row(lists, named, rowed):
    """Each statement in force of the lists that a line in force of a checked key names, the
    set `named`, and that no row names, the set `rowed`: by repo, record and statement."""
    found = collections.OrderedDict()
    for repo in sorted(lists):
        for ident, s in lists[repo][0].items():
            value = "%s/%s" % (repo, ident)
            if value in named and value not in rowed:
                found.setdefault((repo, _record_of(ident, s)), []).append(value)
    return [value for values in found.values() for value in values]


def run_check(argv, env, stdin):
    """(exit, stdout text); raises Refusal for exit 2. It writes nothing."""
    key, files, rows_file, as_json = parse_check(argv)
    holder = holder_of(os.getcwd())
    if key is not None:
        place = place_of(None, key, holder)
        if not os.path.isfile(place.intake):
            raise Refusal("key `%s` has no intake log %s" % (key, reqlint.shown(
                place.intake, None)), "bad_place")
        keys = [key]
    else:
        keys = keys_of(holder)
    from . import proposals
    lists = read_lists(files, stdin) if keys else {}
    rows = read_rows(rows_file, stdin) if rows_file is not None else None
    report, findings, named, checked = [], [], set(), set()
    # the findings and the closing lines are the checked keys'; the statements named are
    # read from the lines in force of every key of the holder, the checked ones first
    for k in keys + [k for k in keys_of(holder) if k not in keys]:
        place = place_of(None, k, holder)
        history, lines = read_key(place, k)
        known = proposals.proposals_at(place, k) if k in keys else None
        items = due_of(history, lines, known)
        for item in items:
            if item.line is not None:
                named.update(item.line.get("statements", []))
                if k in keys:
                    checked.update(item.line.get("statements", []))
        if k in keys:
            report.append((k, history[-1]["revision"] if history else None, items, known))
            findings.extend((k,) + f for f in check_key(k, items, lists, known))
    spare = unallocated(lists, named)
    unrowed = no_row(lists, checked, rows[0]) if rows is not None else []
    code = 1 if findings else 0
    if as_json:
        keys_json = []
        for k, revision, items, known in report:
            counts = collections.OrderedDict((s, 0) for s, _ in STATES)
            ids = []
            for item in items:
                state = state_of(item)
                counts[state] += 1
                ids.append({"id": item.id, "due": item.due, "state": state,
                            "line": item.line, "held": item.held,
                            "closed": {"proposal": item.closed[0], "closed": item.closed[1]}
                            if item.closed else None})
            keys_json.append({"key": k, "revision": revision, "counts": counts, "ids": ids,
                              "proposals": [{"id": p.id, "kind": p.record["kind"],
                                             "against": p.record["against"]}
                                            for p in known.values() if p.close is None]})
        obj = {"schema": CHECK_SCHEMA, "ok": True, "tool": "spec", "keys": keys_json,
               "lists": sorted(lists),
               "findings": [{"key": k, "id": i, "finding": f, "statement": s, "said": said}
                            for k, i, f, s, said in findings],
               "unallocated": [{"repo": r, "record": n, "statements": v}
                               for r, n, v in spare]}
        if rows is not None:
            obj["no_row"] = unrowed
            obj["closed_rows"] = rows[1]
        return code, json.dumps(obj, ensure_ascii=True) + "\n"
    out = ["allocation: %s: %s: %s" % (k, i, said) for k, i, _f, _s, said in findings]
    out.extend("unallocated: %s/%d: %s" % (r, n, " ".join(v)) for r, n, v in spare)
    if unrowed and not rows[1]:
        out.append(NO_CLOSED)
    out.extend("no row: " + value for value in unrowed)
    for k, revision, items, _known in report:
        counts = collections.Counter(state_of(item) for item in items)
        out.append("allocation: %s revision %s: %s" % (k, revision, ", ".join(
            "%d %s" % (counts[s], words) for s, words in STATES)))
    return code, "".join(x + "\n" for x in out)


def main(argv, out, err, env=None, stdin=None):
    env = os.environ if env is None else env
    argv = list(argv)
    check = "--check" in argv
    try:
        if check:
            code, text = run_check(argv, env, stdin if stdin is not None else sys.stdin.buffer)
        else:
            code, text = run_write(argv, env)
    except Refusal as exc:
        if "--json" in argv:
            reqlint.write(out, error_object(CHECK_SCHEMA if check else WRITE_SCHEMA, exc))
        reqlint.write(err, "allocation: %s\n" % exc.message)
        return 2
    reqlint.write(out, text)
    return code
