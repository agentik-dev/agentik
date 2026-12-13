"""The proposals log of a requirements key: its line, its reader and `raise`.

`requirements/<key>/proposals.jsonl` sits in the records holder beside the allocation log. A
line is a record, which raises a proposal against the product side, or a close, which ends one.
The log is append-only, and its bytes follow the intake log's rules: keys sorted, no space,
UTF-8 as itself, one newline.

    agentik spec raise <key> --kind K (--against ID)... --from TEXT --reason TEXT
                       [--proposed SENTENCE] [--dry-run] [--json]

`raise` finds the holder, the revision and the date as the allocation's writer does, and appends
one record in one write, or nothing, holding an exclusive `flock` on the log from the read that
numbers the record to the end of the append, so two calls at once never give one id. The
allocation line that names a proposal is the allocation writer's (`--proposal P<n>`), so each
log has one writer. A close is the intake's: `write_closes` appends it, under the same lock.
"""

import collections
import fcntl
import json
import os

import reqlint

from .intake import Refusal, error_object, shown_path, today
from . import allocation, intake

FORMAT = "agentik.spec-proposal/1"
RAISE_SCHEMA = "agentik.spec.raise/1"
LOG = "proposals.jsonl"
KINDS = ("question", "cannot-meet", "diverged", "uncovered", "remark")
# the kinds that name one or more ids; `uncovered` and `remark` may name none
NAMING = ("question", "cannot-meet", "diverged")
CLOSES = ("taken", "answered", "declined", "removed")
FIELDS = ("format", "key", "id", "revision", "date")
RECORD = ("kind", "against", "from", "reason", "proposed")
CLOSE = ("closed", "as", "text")
KNOWN = frozenset(FIELDS + RECORD + CLOSE)

# one proposal of a key: its record, and its close or None
Proposal = collections.namedtuple("Proposal", "id record close")


# ---- the line ----------------------------------------------------------------------------

def _bytes(obj):
    return (json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            + "\n").encode("utf-8")


def record_bytes(key, id_, revision, date, kind, against, from_, reason, proposed):
    """A record's bytes: `against` a list of ids, `proposed` a sentence or None."""
    return _bytes({"format": FORMAT, "key": key, "id": id_, "revision": revision, "date": date,
                   "kind": kind, "against": list(against), "from": from_, "reason": reason,
                   "proposed": proposed})


def close_bytes(key, id_, revision, date, closed, as_=None, text=None):
    """A close's bytes: `as_` goes with `taken`, `text` with `answered` and `declined`."""
    obj = {"format": FORMAT, "key": key, "id": id_, "revision": revision, "date": date,
           "closed": closed}
    if as_ is not None:
        obj["as"] = as_
    if text is not None:
        obj["text"] = text
    return _bytes(obj)


# ---- the reader --------------------------------------------------------------------------

_shown = allocation._shown


def _text(n, obj, name):
    if not allocation.one_line(obj[name]):
        return "line %d's `%s` is not one line of text" % (n, name)
    return None


def _record_fault(n, obj, recorded):
    for name in CLOSE:
        if name in obj:
            return "line %d's record holds `%s`, a close's field" % (n, name)
    for name in RECORD:
        if name not in obj:
            return "line %d's record has no `%s`" % (n, name)
    want = "P%d" % (len(recorded) + 1)
    if obj["id"] != want:
        return "line %d's record is %s, and the next record is %s" % (n, obj["id"], want)
    if obj["kind"] not in KINDS:
        return "line %d's kind `%s` is none of %s" % (n, _shown(obj["kind"]), ", ".join(KINDS))
    against = obj["against"]
    if not isinstance(against, list):
        return "line %d's `against` is no list of ids" % n
    seen = set()
    for id_ in against:
        if not isinstance(id_, str) or reqlint.kind_of(id_) not in allocation.TAKES:
            return "line %d's `against` holds `%s`, no sentence or quality" % (n, _shown(id_))
        if id_ in seen:
            return "line %d's `against` holds `%s` twice" % (n, id_)
        seen.add(id_)
    for name in ("from", "reason"):
        fault = _text(n, obj, name)
        if fault:
            return fault
    if obj["proposed"] is not None and not allocation.one_line(obj["proposed"]):
        return "line %d's `proposed` is neither one line of text nor null" % n
    return None


def _close_fault(n, obj, recorded, closed):
    for name in RECORD:
        if name in obj:
            return "line %d's close holds `%s`, a record's field" % (n, name)
    word = obj["closed"]
    if word not in CLOSES:
        return "line %d's close `%s` is none of %s" % (n, _shown(word), ", ".join(CLOSES))
    if "as" in obj:
        if word != "taken":
            return "line %d has `as` with `%s`: `as` goes with `taken` alone" % (n, word)
        if not isinstance(obj["as"], str) or reqlint.kind_of(obj["as"]) != "sentence":
            return "line %d's `as` `%s` is no sentence's id" % (n, _shown(obj["as"]))
    if "text" in obj:
        if word not in ("answered", "declined"):
            return "line %d has `text` with `%s`: `text` goes with `answered` and `declined`" \
                % (n, word)
        fault = _text(n, obj, "text")
        if fault:
            return fault
    if obj["id"] not in recorded:
        return "line %d closes %s, which no record of the log raised" % (n, obj["id"])
    if obj["id"] in closed:
        return "line %d closes %s, closed at line %d" % (n, obj["id"], closed[obj["id"]])
    return None


def _fault(n, obj, key, before, recorded, closed):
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
    if not isinstance(id_, str) or not allocation.PROPOSAL.match(id_):
        return "line %d's id `%s` is not of the form P<n>" % (n, _shown(id_))
    revision = obj.get("revision")
    if type(revision) is not int or not 1 <= revision <= reqlint.LAST_REVISION:
        return "line %d has no revision, a whole number from 1 to %d" % (
            n, reqlint.LAST_REVISION)
    if before is not None and revision < before:
        return "line %d's revision %d is below line %d's, %d" % (n, revision, n - 1, before)
    date = obj.get("date")
    if not isinstance(date, str) or not allocation.DATE.match(date) \
            or not allocation._real_date(date):
        return "line %d has no date of the form YYYY-MM-DD" % n
    if "kind" in obj and "closed" in obj:
        return "line %d holds both `kind` and `closed`: a line is a record or a close" % n
    if "kind" in obj:
        return _record_fault(n, obj, recorded)
    if "closed" in obj:
        return _close_fault(n, obj, recorded, closed)
    return "line %d is neither a record (`kind`) nor a close (`closed`)" % n


def read_lines(data, key=None):
    """The lines of a log's bytes, as objects, oldest first; a Refusal (`bad_log`) that names
    the line. A log is zero bytes or lines each ended by one newline."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Refusal("line %d is not UTF-8" % (data.count(b"\n", 0, exc.start) + 1),
                      "bad_log")
    raws = text.split("\n")
    if raws.pop():
        raise Refusal("line %d has no newline at its end" % (len(raws) + 1), "bad_log")
    found, before, recorded, closed = [], None, set(), {}
    loads = json.JSONDecoder(object_pairs_hook=allocation._pairs,
                             parse_int=allocation._whole).decode
    for n, raw in enumerate(raws, 1):
        if not raw.strip():
            raise Refusal("line %d is blank" % n, "bad_log")
        try:
            obj = loads(raw)
        except (ValueError, RecursionError):
            raise Refusal("line %d is not JSON" % n, "bad_log")
        fault = _fault(n, obj, key, before, recorded, closed)
        if fault:
            raise Refusal(fault, "bad_log")
        before = obj["revision"]
        if "kind" in obj:
            recorded.add(obj["id"])
        else:
            closed[obj["id"]] = n
        found.append(obj)
    return found


def read_log(path, key):
    """The proposals log's lines; an absent log is an empty one. A log that cannot be read is
    a Refusal that names the path and the line."""
    if not os.path.lexists(path):
        return []
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        raise _unread(path, exc)
    return _lines_at(path, data, key)


def _unread(path, exc):
    return Refusal("%s: cannot read the proposals log (%s)" % (
        reqlint.shown(path, None), exc.strerror or exc.__class__.__name__), "bad_log")


def _lines_at(path, data, key):
    try:
        return read_lines(data, key)
    except Refusal as exc:
        raise Refusal("%s: %s" % (reqlint.shown(path, None), exc.message), exc.code)


def proposals_of(lines):
    """Each proposal of a log's lines, by id in number order: a `Proposal` of its record and
    its close or None."""
    found = collections.OrderedDict()
    for line in lines:
        if "kind" in line:
            found[line["id"]] = Proposal(line["id"], line, None)
        else:
            found[line["id"]] = found[line["id"]]._replace(close=line)
    return found


def proposals_at(place, key):
    """Each proposal of `key`, read from its log at `place` (an allocation `Place`)."""
    return proposals_of(read_log(place.proposals, key))


# ---- raise -------------------------------------------------------------------------------

VALUED = ("--kind", "--against", "--from", "--reason", "--proposed")
TEXT_RULE = ("one line, not empty, with no control character, no byte that is not UTF-8 and no "
             "line or paragraph separator")


def _value(argv, i, word, name):
    """(value, next index) of an option that takes a value, in either form."""
    if word.startswith(name + "="):
        return word[len(name) + 1:], i + 1
    if i + 1 >= len(argv):
        raise Refusal("%s needs a value; agentik spec raise --help" % name)
    value = argv[i + 1]
    if value.startswith("--"):
        raise Refusal("%s needs a value and the next word is `%s`; write %s=VALUE for a value "
                      "that starts with `--`; agentik spec raise --help"
                      % (name, reqlint.shown(value), name))
    return value, i + 2


def collapsed(text):
    """A reason's lines, each trimmed of spaces, the empty ones dropped, joined by one space."""
    return " ".join(x.strip(" ") for x in text.replace("\r\n", "\n").split("\n")
                    if x.strip(" "))


def parse_raise(argv):
    """(key, kind, ids, from, reason, proposed, dry, as_json); a Refusal for a usage error."""
    words, ids, values, dry, as_json = [], [], {}, False, False
    i = 0
    while i < len(argv):
        word = argv[i]
        name = word.split("=", 1)[0]
        if word == "--dry-run" and not dry:
            dry, i = True, i + 1
        elif word == "--json" and not as_json:
            as_json, i = True, i + 1
        elif name in VALUED:
            value, i = _value(argv, i, word, name)
            if name == "--against":
                if not allocation.one_line(value):
                    raise Refusal("--against takes an id of %s" % TEXT_RULE)
                if value not in ids:
                    ids.append(value)
            elif name in values:
                raise Refusal("%s is given twice; agentik spec raise --help" % name)
            else:
                values[name] = value
        elif word.startswith("-") and word != "-":
            raise Refusal("no option `%s` here; agentik spec raise --help" % reqlint.shown(word))
        else:
            words.append(word)
            i += 1
    if not words:
        raise Refusal("name a key; agentik spec raise --help")
    if len(words) > 1:
        raise Refusal("raise takes one key, and `%s` is a second word; give each id with "
                      "--against" % reqlint.shown(words[1]))
    kind = values.get("--kind")
    if kind is None:
        raise Refusal("give --kind: %s; agentik spec raise --help" % ", ".join(KINDS))
    if kind not in KINDS:
        raise Refusal("--kind `%s` is none of %s" % (reqlint.shown(kind), ", ".join(KINDS)))
    for name in ("--from", "--reason"):
        if name not in values:
            raise Refusal("give %s <text>; agentik spec raise --help" % name)
    from_, reason = values["--from"], collapsed(values["--reason"])
    if not allocation.one_line(from_):
        raise Refusal("--from takes %s" % TEXT_RULE)
    if not allocation.one_line(reason):
        raise Refusal("--reason takes text that collapses to %s" % TEXT_RULE)
    proposed = values.get("--proposed")
    if proposed is not None:
        if not allocation.one_line(proposed):
            raise Refusal("--proposed takes a sentence of %s" % TEXT_RULE)
        # stored as the lint reads a sentence, so its digest is the one the lint gives it
        proposed = reqlint.normal(proposed)
    if kind in NAMING and not ids:
        raise Refusal("--kind %s names one or more ids: give --against <id>" % kind)
    if kind == "uncovered" and proposed is None:
        raise Refusal("--kind uncovered needs --proposed <sentence>, the behaviour it describes")
    if proposed is not None and len(ids) > 1:
        raise Refusal("--proposed names at most one id, and %d are given with --against"
                      % len(ids))
    return words[0], kind, ids, from_, reason, proposed, dry, as_json


def sentence_findings(text, id_=None):
    """The lint's findings of one requirement sentence, as the lint gives a sentence's:
    reqlint's own reading of the sentence, then its phrases and words."""
    findings = []
    found = reqlint.read_sentence(text)
    if found:
        findings.append({"line": 0, "level": "refused", "rule": found[0], "id": id_,
                         "message": found[1]})
    reqlint._phrases(None, reqlint.Item(id_, text, 0), findings)
    return findings


def _raise_answer(key, revision, written, log, record):
    return {"schema": RAISE_SCHEMA, "ok": True, "tool": "spec", "key": key,
            "revision": revision, "written": written, "log": log, "record": record}


def _held(path):
    """(fd, made): the log at `path` open to append, made where absent (`made` true), under an
    exclusive `flock` that the close of `fd` releases. A call waits for the lock as long as
    another holds it; where the log it waited on was removed meanwhile by a maker that refused,
    it opens the log anew. Each repeat follows a change of what is at the name: a name that is
    there and cannot be opened, a link whose target does not exist among them, is an OSError."""
    while True:
        made = True
        try:
            fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_EXCL, 0o666)
        except FileExistsError:
            made = False
            try:
                fd = os.open(path, os.O_RDWR | os.O_APPEND)
            except FileNotFoundError:
                if os.path.islink(path):
                    raise
                continue
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            st = os.fstat(fd)
            try:
                now = os.stat(path)
            except FileNotFoundError:
                now = None
        except BaseException:
            os.close(fd)
            raise
        if now is not None and (now.st_dev, now.st_ino) == (st.st_dev, st.st_ino):
            return fd, made
        os.close(fd)


def _read_fd(fd, path, key):
    """The lines of the log open at `fd`, read whole from its start."""
    chunks, offset = [], 0
    try:
        while True:
            chunk = os.pread(fd, 1 << 16, offset)
            if not chunk:
                break
            chunks.append(chunk)
            offset += len(chunk)
    except OSError as exc:
        raise _unread(path, exc)
    return _lines_at(path, b"".join(chunks), key)


def _numbered(key, revision, lines):
    """The id of the next record: one above the last record's, `P1` where there is none. A
    log whose last line is above the intake's revision is refused."""
    if lines and lines[-1]["revision"] > revision:
        raise Refusal("%s: the proposals log's last line is at revision %d, above the intake "
                      "log's last revision, %d; nothing written"
                      % (key, lines[-1]["revision"], revision), "bad_log")
    last = next((x for x in reversed(lines) if "kind" in x), None)
    return "P%d" % (int(last["id"][1:]) + 1 if last else 1)


def _write_record(path, key, revision, make):
    """Under the log's lock: the log read again, the id numbered, `make(id)`'s bytes appended
    and synced; the id and the bytes. A refusal or a failure writes nothing, and a log this call
    made is removed again while it is empty."""
    try:
        fd, made = _held(path)
    except OSError as exc:
        raise _unwritten(path, exc)
    done = False
    try:
        number = _numbered(key, revision, _read_fd(fd, path, key))
        data = make(number)
        try:
            allocation.append_to(fd, data)
        except OSError as exc:
            raise _unwritten(path, exc)
        done = True
        return number, data
    finally:
        if made and not done:
            try:
                if os.fstat(fd).st_size == 0:
                    os.unlink(path)
            except OSError:
                pass
        os.close(fd)


def write_closes(path, key, owed, dates=None):
    """Under the log's lock, as `raise` holds it: the log read again, the closes `owed(lines)`
    gives appended by one write and synced; the close objects written, in that order. A close
    is never written below the log's last revision: its revision is raised to that line's,
    which only a log written before the intake wrote closes needs, and its date is then the one
    `dates` (revision: the intake line's date) holds for that revision. A refusal or a failure
    writes nothing, and a log this call made is removed again while it is empty."""
    try:
        fd, made = _held(path)
    except OSError as exc:
        raise _unwritten(path, exc)
    done = False
    try:
        lines = _read_fd(fd, path, key)
        floor = lines[-1]["revision"] if lines else 1
        closes = []
        for close in owed(lines):
            close = dict(close)
            if close["revision"] < floor:
                close["date"] = (dates or {}).get(floor, close["date"])
            floor = close["revision"] = max(close["revision"], floor)
            closes.append(close)
        if closes:
            data = b"".join(close_bytes(key, c["id"], c["revision"], c["date"], c["closed"],
                                        c.get("as"), c.get("text")) for c in closes)
            try:
                allocation.append_to(fd, data)
            except OSError as exc:
                raise _unwritten(path, exc)
        done = True
        return [json.loads(close_bytes(key, c["id"], c["revision"], c["date"], c["closed"],
                                       c.get("as"), c.get("text"))) for c in closes]
    finally:
        if made and not done:
            try:
                if os.fstat(fd).st_size == 0:
                    os.unlink(path)
            except OSError:
                pass
        os.close(fd)


def _unwritten(path, exc):
    return Refusal("%s: cannot append to the proposals log (%s)"
                   % (reqlint.shown(path, None), exc.strerror or str(exc)), "write_failed")


def run_raise(argv, env):
    """(exit, stdout text, stderr text); raises Refusal for exit 2. Every refusal that needs no
    proposals log comes first; the write then holds the log's lock from its read to its sync."""
    key, kind, ids, from_, reason, proposed, dry, as_json = parse_raise(argv)
    date = today(env)
    place = allocation.place_of(os.getcwd(), key)
    history = intake.read_log(place.intake, key)
    revision = history[-1]["revision"] if history else None
    refused, warned = [], []
    if not history:
        refused.append((None, "no revision of this key is taken in"))
    for id_ in ids if history else ():
        if reqlint.kind_of(id_) not in allocation.TAKES:
            refused.append((id_, "not of the form of a sentence or a quality"))
        elif id_ not in history[-1]["ids"]:
            refused.append((id_, "not in revision %d, the last taken in" % revision))
    if proposed is not None:
        for f in sentence_findings(proposed, ids[0] if ids else None):
            said = "the proposed sentence: %s: %s" % (f["rule"], f["message"])
            (refused if f["level"] == "refused" else warned).append((None, said))
    warn = "".join("raise: %s: warning: %s\n" % (key, said) for _id, said in warned)
    if refused:
        if as_json:
            obj = _raise_answer(key, revision, False, place.proposals, None)
            obj["refused"] = [{"id": id_, "reason": why} for id_, why in refused]
            return 1, json.dumps(obj, ensure_ascii=True) + "\n", warn
        return 1, "".join("raise: %s: %s%s\n" % (key, "" if id_ is None else
                                                  reqlint.shown(id_) + ": ", why)
                          for id_, why in refused), warn
    def make(number):
        return record_bytes(key, number, revision, date, kind, ids, from_, reason, proposed)

    if dry:
        # no lock: the id is the next one as the log stands now
        number = _numbered(key, revision, read_log(place.proposals, key))
        data = make(number)
    else:
        number, data = _write_record(place.proposals, key, revision, make)
    if as_json:
        return 0, json.dumps(_raise_answer(key, revision, not dry, place.proposals,
                                           json.loads(data.decode("utf-8"))),
                             ensure_ascii=True) + "\n", warn
    return 0, "raise: %s revision %d: %s %s to %s\n" % (
        key, revision, number, "would be appended" if dry else "appended",
        shown_path(place.proposals)), warn


def main(argv, out, err, env=None):
    env = os.environ if env is None else env
    argv = list(argv)
    try:
        code, text, warn = run_raise(argv, env)
    except Refusal as exc:
        if "--json" in argv:
            reqlint.write(out, error_object(RAISE_SCHEMA, exc))
        reqlint.write(err, "raise: %s\n" % exc.message)
        return 2
    if warn:
        reqlint.write(err, warn)
    reqlint.write(out, text)
    return code
