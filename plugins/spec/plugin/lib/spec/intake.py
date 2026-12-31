"""`agentik spec intake <file> [--dry-run] [--json]`: a ready revision of a requirements file
frozen as a copy and logged, with its delta against the last revision taken in.

The folder `requirements/` is at the top of the records holder that the vendored
`agentik_records.resolve` answers for the folder holding the file; `requirements/<key>.md` is
the live file, `requirements/<key>/<revision>.md` a frozen copy and
`requirements/<key>/intake.jsonl` the intake log, one line a revision. The parse, the lint, the
log's reading and every digest are reqlint's: this module reads no requirements text itself.
It runs no git command but the resolver's, writes no live file and commits nothing; the caller
commits what it wrote. Its bytes leave through reqlint's `write`, as `lint`'s do.

Where the key has a proposals log, `requirements/<key>/proposals.jsonl`, the intake reads it by
the store's reader, gives it to the lint, and closes each open proposal an intake line answers,
or whose ids are all removed: the closes are derived from the intake log alone and appended
after its own line, so a run cut between the two writes loses nothing, and every later run
first writes the closes the log owes. Where the key has none, the lint reads an empty log, so
an `## Answered` line names a proposal the log does not hold and is refused.

Where `CLAUDE_SESSION_SERVICE` is a non-empty string (a service session, or a child of one), the
intake runs only where the records holder's setting `spec.accept` is `intake` (module `config`);
under `notice`, or where a layer's file is there and cannot be read (`config.limit`), it is
`Held`, exit 1, before anything is written, naming the file. Unset or empty, the setting is not
read: a person's intake is the person's.
"""

import datetime
import json
import os
import re

import reqlint

from . import config, journal, options

SCHEMA = "agentik.spec.intake/1"
CLASSES = ("removed", "added", "reworded", "group changed", "held", "released", "unchanged")
DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
DATE_VARIABLE = "AGENTIK_SPEC_DATE"
# a temp file of `_temp`: `.<revision>.md.<pid>.<n>.tmp`
TEMP = re.compile(r"^\.[0-9]+\.md\.([0-9]{1,10})\.[0-9]+\.tmp$")


class Refusal(Exception):
    """A usage error or a place the intake cannot use: one line, exit 2."""

    def __init__(self, message, code="usage"):
        Exception.__init__(self, message)
        self.message, self.code = message, code


class Held(Refusal):
    """The intake held by `spec.accept` in a service session: one line, exit 1."""

    exit = 1


def service_limit(holder, env):
    """Nothing where no service session asks or the setting is `intake`; else Held, naming the
    key and the file that sets it. A value refused is a Refusal, exit 2."""
    if not env.get(config.SERVICE):
        return
    try:
        value, closed = config.limit(holder, env)
    except config.BadValue as exc:
        raise Refusal(exc.message, exc.code)
    if closed:
        _, path, line = closed
        raise Held("%s cannot be read whole from %s%s and %s is set, so a service session "
                   "takes no revision in; the file is read as `%s:` then `  %s: VALUE`"
                   % (config.SHOWN, reqlint.shown(path, None),
                      " (line %d)" % line if line else "", config.SERVICE, config.SECTION,
                      config.KEY), "held")
    if value != "intake":
        raise Held("%s is %s and %s is set, so a service session takes no revision in; "
                   "`accept: intake` under `%s:` in %s lets it"
                   % (config.SHOWN, value, config.SERVICE, config.SECTION,
                      reqlint.shown(config.repo_path(holder), None)), "held")


def shown_path(path):
    """`path` relative to the working folder where it lies under it, else absolute; never cut,
    each control or format character shown as `?`."""
    try:
        here = os.path.realpath(os.getcwd())
    except OSError:
        here = None
    if here is not None:
        prefix = here.rstrip(os.sep) + os.sep
        if path.startswith(prefix) and len(path) > len(prefix):
            path = path[len(prefix):]
    return reqlint.shown(path, None)


def holder_of(start):
    """The records holder for the folder `start`, or a Refusal naming the state."""
    import agentik_records
    try:
        answer = agentik_records.resolve(start)
    except agentik_records.NoRepo:
        raise Refusal("%s is in no git checkout, so it has no records holder"
                      % reqlint.shown(start, None), "no_holder")
    state, holder = answer.get("state"), answer.get("holder")
    if state in ("unset", "broken"):
        raise Refusal("the records of the checkout at %s are %s%s, so there is no records "
                      "holder" % (reqlint.shown(answer.get("repo") or start, None), state,
                                  " (%s)" % answer["why"] if answer.get("why") else ""),
                      "no_holder")
    if not holder:
        raise Refusal("the records folder of the checkout at %s is in no git checkout, so "
                      "there is no records holder" % reqlint.shown(answer.get("repo") or start,
                                                                   None), "no_holder")
    return holder


def is_live(folder, key, path):
    """Whether `path` is the live file of `key` in the requirements folder `folder`: an entry of
    that folder whose name, as the path gives it and as the folder lists it, is `<key>.md` byte
    for byte, that leads out of the folder through no link, and that is the same file as
    `<folder>/<key>.md`. So a name in another case on a file system that folds case, or a hard
    link under another name, is not the live file. `intake` and `status --check` both ask this,
    so the two never disagree about a file."""
    name = key + ".md"
    base = os.path.realpath(folder)
    if os.path.basename(path) != name or not within(folder, path) \
            or os.path.realpath(os.path.dirname(os.path.abspath(path))) != base:
        return False
    try:
        return name in os.listdir(base) and os.path.isfile(path) \
            and os.path.samefile(path, os.path.join(folder, name))
    except OSError:
        return False


def within(folder, path):
    """Whether `path`, resolved through any link, lies inside the requirements folder."""
    base = os.path.realpath(folder) + os.sep
    return os.path.realpath(path).startswith(base)


def today(env):
    value = env.get(DATE_VARIABLE)
    if value is None:
        return datetime.date.today().isoformat()
    try:
        good = bool(DATE.match(value)) and datetime.date.fromisoformat(value).isoformat() == value
    except ValueError:
        good = False
    if not good:
        raise Refusal("%s is not a date of the form YYYY-MM-DD" % DATE_VARIABLE)
    return value


def read_bytes(path, what):
    """The file's bytes and their text, read once; a Refusal in reqlint's words."""
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        raise Refusal("%s: cannot read the %s (%s)" % (reqlint.shown(path, None), what,
                      exc.strerror or exc.__class__.__name__), "bad_file")
    try:
        return data, data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Refusal("%s: the %s is not UTF-8 (byte %d)" % (reqlint.shown(path, None), what,
                      exc.start + 1), "bad_file")


def read_log(path, key):
    """The log's lines as reqlint reads them; an absent log is an empty one. A log is zero
    bytes or lines each ended by one newline, so a last line with no newline is refused."""
    if not os.path.lexists(path):
        return []
    try:
        text = reqlint.read_text(path, "intake log")
        if text and not text.endswith("\n"):
            raise reqlint.Usage("line %d has no newline at its end" % (text.count("\n") + 1),
                                "bad_log")
        return reqlint.read_history(text, key)
    except reqlint.Usage as exc:
        if exc.code == "bad_log":
            raise Refusal("%s: %s" % (reqlint.shown(path, None), exc.message), exc.code)
        raise Refusal(exc.message, exc.code)


def _removed_by(history, record):
    """The intake line above the record's revision at which the last of the record's ids is
    removed, by its own `## Removed` line or its group's, or None: a record with no id, or with
    an id not removed, is not."""
    last = None
    for id_ in record["against"]:
        group = reqlint.group_of(id_) if reqlint.kind_of(id_) == "sentence" else None
        at = next((line for line in history if line["revision"] > record["revision"]
                   and (id_ in line["removed"] or (group and group in line["removed"]))), None)
        if at is None:
            return None
        if last is None or at["revision"] > last["revision"]:
            last = at
    return last


def owed_closes(history, lines):
    """The closes the intake log owes the proposals log's `lines`, in the proposals' order,
    each an object of `id`, `revision`, `date`, `closed` and `as` or `text` where it holds one:
    an open proposal that an intake line answers takes the answer of the earliest such line,
    with its revision and date; else an open proposal whose ids are all removed closes
    `removed` at the revision of the line that removed the last of them."""
    records, closed = [], set()
    for line in lines:
        if "closed" in line:
            closed.add(line["id"])
        else:
            records.append(line)
    found = []
    for record in records:
        if record["id"] in closed:
            continue
        answered = reqlint.answered_by(history, record)
        if answered is not None:
            at, (word, as_, text) = answered
        else:
            at, word, as_, text = _removed_by(history, record), "removed", None, None
            if at is None:
                continue
        close = {"id": record["id"], "revision": at["revision"], "date": at["date"],
                 "closed": word}
        if as_ is not None:
            close["as"] = as_
        if text is not None:
            close["text"] = text
        found.append(close)
    return found


def _named(id_, named):
    """Whether a question names the id, a group's id standing for each of its sentences."""
    return id_ in named or (reqlint.kind_of(id_) == "sentence"
                            and reqlint.group_of(id_) in named)


def _question_ids(questions):
    named = set()
    if isinstance(questions, dict):
        for ids in questions.values():
            if isinstance(ids, list):
                named.update(x for x in ids if isinstance(x, str))
    return named


def delta(parts, history):
    """(order, classes, held): the ids with a class in their order, each id's class, and the
    ids a question holds now. `parts` is reqlint's digests() of the file, `history` the log's
    lines; `reworded` and `group changed` compare with the last line alone."""
    last = history[-1] if history else None
    ever, gone = set(), set()
    for line in history:
        ever.update(line["ids"])
        gone.update(line["removed"])
    # an id reads `removed` at one revision alone: a removed group's sentences went with it
    gone.update([s for s in ever if reqlint.kind_of(s) == "sentence"
                 and reqlint.group_of(s) in gone])
    now =_question_ids(parts["questions"])
    then = _question_ids(last.get("questions")) if last else set()
    order, classes = [], {}

    def put(id_, kind):
        if id_ not in classes:
            order.append(id_)
            classes[id_] = kind

    for id_, digest in parts["ids"].items():
        group = reqlint.group_of(id_)
        if id_ not in ever:
            put(id_, "added")
        elif last is None or last["ids"].get(id_) != digest:
            put(id_, "reworded")
        elif reqlint.kind_of(id_) == "sentence" \
                and last["groups"].get(group) != parts["groups"].get(group):
            put(id_, "group changed")
        elif _named(id_, now):
            put(id_, "held")
        elif _named(id_, then):
            put(id_, "released")
        else:
            put(id_, "unchanged")
    for id_ in parts["removed"]:
        if id_ in gone:
            continue
        put(id_, "removed")
        if reqlint.kind_of(id_) == "group":
            sentences = [s for s in ever if reqlint.kind_of(s) == "sentence"
                         and reqlint.group_of(s) == id_ and s not in gone]
            for s in sorted(sentences, key=lambda s: int(s.split(".", 1)[1])):
                put(s, "removed")
    held = [id_ for id_ in order if id_ in parts["ids"] and _named(id_, now)]
    return order, classes, held


def log_line(doc, parts, date):
    """The log line's bytes: the object's keys sorted, UTF-8, no space, one newline."""
    obj = {"format": reqlint.INTAKE, "key": doc.value("key"),
           "revision": int(doc.value("revision")), "date": date}
    obj.update(parts)
    return (json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            + "\n").encode("utf-8")


def _temp(folder, name):
    """A new temp file beside `name` in `folder`: (descriptor, path)."""
    for n in range(100):
        path = os.path.join(folder, ".%s.%d.%d.tmp" % (name, os.getpid(), n))
        try:
            return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666), path
        except FileExistsError:
            continue
    raise OSError("no temp name is free in %s" % folder)


def _alive(pid):
    """Whether another process of this pid runs now; this process's own pid is a leftover of an
    earlier one, since this run has made no temp file yet."""
    if pid <= 0 or pid == os.getpid():
        return False
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, OverflowError):
        return False
    except OSError:
        return True
    return True


def remove_left(folder):
    """Remove the temp files of `_temp`'s pattern that an earlier run left in `folder`: a run
    stopped before its rename. A temp file of a process that runs now is kept."""
    for name in os.listdir(folder):
        m = TEMP.match(name)
        if m and not _alive(int(m.group(1))):
            try:
                os.unlink(os.path.join(folder, name))
            except OSError:
                pass


def take_in(folder, copy, log, data, line):
    """The temp files an earlier run left removed, the copy written whole (a temp file renamed),
    then the line appended by one write: the last write, and the only one that counts."""
    if not os.path.isdir(folder):
        os.mkdir(folder)
    remove_left(folder)
    fd, tmp = _temp(folder, os.path.basename(copy))
    try:
        try:
            view = memoryview(data)
            while view:
                written = os.write(fd, view)
                if not written:
                    raise OSError("the frozen copy was written short")
                view = view[written:]
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, copy)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    journal.append(log, line)


def parse_args(argv):
    path, dry, as_json = None, False, False
    for arg in options.parse("intake", argv).items:
        word, name = arg.word, arg.name
        if name == "--dry-run" and not dry:
            dry = True
        elif name == "--json" and not as_json:
            as_json = True
        elif name is not None and word != "-":
            raise Refusal("no option `%s`; agentik spec intake --help" % reqlint.shown(word))
        elif path is None:
            path = word
        else:
            raise Refusal("one requirements file at a time; agentik spec intake --help")
    if path is None or not path:
        raise Refusal("name a requirements file; agentik spec intake --help")
    return path, dry, as_json


def _answer(key, revision, previous, written, copy, log, cut, held, answered):
    return {"schema": SCHEMA, "ok": True, "tool": "spec", "key": key, "revision": revision,
            "previous": previous, "written": written, "copy": copy, "log": log,
            "delta": cut, "held": held, "answered": answered}


def _closes(plog, key, history, lines, dry):
    """The closes the intake log `history` owes, written under the log's lock unless `dry`,
    or as they would be written: the close objects."""
    from . import proposals
    if dry:
        dates = {line["revision"]: line["date"] for line in history}
        floor, found = lines[-1]["revision"] if lines else 1, []
        for c in owed_closes(history, lines):
            date = c["date"] if c["revision"] >= floor else dates.get(floor, c["date"])
            floor = max(c["revision"], floor)
            found.append(json.loads(proposals.close_bytes(key, c["id"], floor, date,
                                                          c["closed"], c.get("as"),
                                                          c.get("text"))))
        return found
    return proposals.write_closes(plog, key, lambda now: owed_closes(history, now),
                                  {line["revision"]: line["date"] for line in history})


def _said(closes):
    return "".join("closed: %s %s\n" % (c["id"], c["closed"]) for c in closes)


def run(argv, env):
    """(exit, stdout text); raises Refusal for exit 2."""
    path, dry, as_json = parse_args(argv)
    date = today(env)
    real = os.path.realpath(path)
    holder = holder_of(os.path.dirname(real))
    service_limit(holder, env)
    folder = os.path.join(holder, "requirements")
    data, text = read_bytes(path, "requirements file")
    doc = reqlint.parse(text)
    key = doc.value("key")
    if not key or not reqlint.KEY_VALUE.match(key):
        raise Refusal("%s: the front matter names no key of lower-case letters, digits and "
                      "`-`, so the file has no place under %s"
                      % (reqlint.shown(path, None), reqlint.shown(folder, None)), "bad_place")
    live = os.path.join(folder, key + ".md")
    if not is_live(folder, key, path):
        raise Refusal("%s: the requirements file of key `%s` is %s"
                      % (reqlint.shown(path, None), key, reqlint.shown(live, None)), "bad_place")
    try:
        with journal.transaction(folder, dry=dry):
            return _submit(folder, key, path, data, doc, date, dry, as_json)
    except OSError as exc:
        raise Refusal("%s: cannot update the intake log (%s)"
                      % (reqlint.shown(folder, None), exc.strerror or str(exc)),
                      "write_failed") from exc


def _submit(folder, key, path, data, doc, date, dry, as_json):
    """Compare the candidate with the latest committed revision under the lock."""
    keydir = os.path.join(folder, key)
    log = os.path.join(keydir, "intake.jsonl")
    plog = os.path.join(keydir, "proposals.jsonl")
    for what, where in (("the folder", keydir), ("the intake log", log),
                        ("the proposals log", plog)):
        if not within(folder, where):
            raise Refusal("%s: %s %s leads out of %s through a link"
                          % (reqlint.shown(path, None), what, reqlint.shown(where, None),
                             reqlint.shown(folder, None)), "bad_place")
    revision = doc.value("revision")
    revision = int(revision) if revision and reqlint.REVISION.match(revision) else None
    copy = os.path.join(keydir, "%d.md" % revision) if revision else None
    if copy and os.path.islink(copy):
        raise Refusal("%s: the frozen copy's path %s is a link"
                      % (reqlint.shown(path, None), reqlint.shown(copy, None)), "bad_place")
    history = read_log(log, key)
    previous = history[-1]["revision"] if history else None
    lines = closes = None
    if os.path.lexists(plog):
        from . import proposals
        lines = proposals.read_log(plog, key)
        owed = owed_closes(history, lines)
        try:
            closes = _closes(plog, key, history, lines, dry) if owed else []
        except Refusal as exc:
            raise Refusal("%s: the closes of %s that the intake log owes are not written, and "
                          "nothing is taken in: %s" % (key, " ".join(c["id"] for c in owed),
                                                       exc.message), exc.code)
        lines = lines + closes
    # an absent proposals log reads as an empty one: an answer line names a logged proposal
    findings = reqlint.lint(doc, history, [] if lines is None else lines)
    refused = None
    if any(f["level"] == "refused" for f in findings):
        refused = "lint"
    elif doc.value("status") == "draft":
        refused = "draft"
    elif previous is not None and revision <= previous:
        refused = "revision"
    if refused:
        if as_json:
            obj = _answer(key, revision, previous, False, copy, log, None, None, None)
            obj["refused"] = refused
            if refused == "lint":
                obj["findings"] = findings
            if closes is not None:
                obj["closed"] = closes
            return 1, json.dumps(obj, ensure_ascii=True) + "\n"
        said = _said(closes or [])
        if refused == "lint":
            return 1, said + reqlint.report(path, doc, findings, False)
        reason = ("the status is draft; the intake takes a ready revision" if refused == "draft"
                  else "revision %d is not above the last taken in, %d" % (revision, previous))
        return 1, said + "intake: %s: %s\n" % (reqlint.shown(path, None), reason)
    parts = reqlint.digests(doc)
    order, classes, held = delta(parts, history)
    line = log_line(doc, parts, date)
    if not dry:
        try:
            take_in(keydir, copy, log, data, line)
        except OSError as exc:
            raise Refusal("%s: cannot write the frozen copy or the log line (%s)"
                          % (reqlint.shown(keydir, None), exc.strerror or str(exc)),
                          "write_failed")
    if lines is not None:
        now = history + [json.loads(line.decode("utf-8"))]
        owed = owed_closes(now, lines)
        try:
            closes = closes + (_closes(plog, key, now, lines, dry) if owed else [])
        except Refusal as exc:
            raise Refusal("%s revision %d is taken in, and the closes of %s are not written: "
                          "%s; run `agentik spec intake %s` again to write them"
                          % (key, revision, " ".join(c["id"] for c in owed), exc.message,
                             reqlint.shown(path, None)), exc.code)
    if as_json:
        cut = dict((kind, [i for i in order if classes[i] == kind]) for kind in CLASSES)
        obj = _answer(key, revision, previous, not dry, copy, log, cut, held,
                      parts["answered"])
        if closes is not None:
            obj["closed"] = closes
        return 0, json.dumps(obj, ensure_ascii=True) + "\n"
    out = []
    for kind in CLASSES:
        ids = [i for i in order if classes[i] == kind]
        if ids:
            out.append("%s: %s" % (kind, " ".join(ids)))
    out.extend("closed: %s %s" % (c["id"], c["closed"]) for c in closes or [])
    out.append("intake: %s revision %d %s (last %s): %s"
               % (key, revision, "would be taken in" if dry else "taken in",
                  "none" if previous is None else previous, shown_path(copy)))
    return 0, "\n".join(out) + "\n"


def error_object(schema, exc):
    return json.dumps({"schema": schema, "ok": False, "tool": "spec",
                       "error": {"code": exc.code, "message": exc.message, "remedy": None}},
                      ensure_ascii=True) + "\n"


def main(argv, out, err, env=None):
    env = os.environ if env is None else env
    argv = options.parse("intake", argv)
    try:
        code, text = run(argv, env)
    except Refusal as exc:
        if argv.json:
            reqlint.write(out, error_object(SCHEMA, exc))
        reqlint.write(err, "intake: %s\n" % exc.message)
        return getattr(exc, "exit", 2)
    reqlint.write(out, text)
    return code
