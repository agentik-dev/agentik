"""`agentik spec status`: each id's state, and the revisions that wait for an intake.

    agentik spec status [<key>] [--statements FILE]... [--json | --write] [--repo DIR]
    agentik spec status --check [--json] [--repo DIR]
    agentik spec status --check --send CHECKOUT [--repo DIR]

`--repo DIR`, in either form, takes the place of the working folder: the records holder is
found from `DIR` as from inside it, the checkout's own spec store is the one at the top of the
git checkout `DIR` stands in (not looked up, as the store's verbs read `--repo`), and a path a
form prints is made as it is made from inside `DIR`; a `DIR` that is no folder, or in no git
checkout, is exit 2. No function changes the process's working folder.

The first form gives each sentence and quality of a key the first of the ten states of
`states.STATES` that applies, the key's open questions, its open proposals (each marked `stale`
or not) and its closed ones, for the key named or for each key of the records holder that has
an intake log, in name order. `--statements` is read as `allocation --check` reads it; with
none, the working checkout's own spec store is read with its proof and no result file. It
exits 0 whatever the states; a usage error, a log or a list its reader refuses is exit 2, in
the words `allocation --check` has for it. `--json` prints one `agentik.spec.status/1` object;
with neither `--json` nor `--write` it prints each key's `STATUS.md` bytes, and writes nothing.
`--write` writes `requirements/<key>/STATUS.md` of each key whole (a temp file in its folder,
then a rename) where its bytes differ, after every key's refusals are passed: a line in force
that names a repo with no list given, a `STATUS.md` that is a link or no file, a folder that
cannot be written, a file or folder flagged immutable or append-only; then every key's temp
file is made, and only then are they renamed.

`--check` is its own form: for each `requirements/*.md` of the records holder found from the
working folder (or `DIR`), in name order, it reads the front matter up to its closing `---` and no
further, at most 64 KB, with reqlint's front-matter reader, and the last line of
`requirements/<key>/intake.jsonl`, with reqlint's log reader. It starts no process but the
resolver's, writes nothing, and exits 0 whatever it finds, so it never fails a caller; only a
usage error exits 2.

`--send CHECKOUT`, with `--check`, is the sender of hq's design/55 section 4.3: after the
check's lines, where the records holder's setting `spec.accept` is `intake` (module `config`), it
sends one session line to CHECKOUT for each waiting revision, `agentik session line send --file
<file> CHECKOUT` run from the clone's main checkout. The file is
`history/sessions/spec-intake-<key>-<revision>.md` of the records folder (the clone's top where
the records are in), in `line_text`'s one form, made by an exclusive create: a revision whose
file is there, made before or by another call a moment ago, is not sent again. Under `notice`, or
where a layer's file is there and cannot be read (`config.limit`), nothing is sent and one line
says so. No `agentik` with an `agentik-session` on PATH, checked before the waiting revisions, or
a send that fails in any way (its file and the folders made for it then removed), is exit 3; a
waiting file's path with a character outside letters, digits, `.`, `_`, `-` and `/`, or a
`history/sessions` that leads out of the records folder through a link, is exit 2 before any
file is written.
"""

import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys

import reqlint

from .intake import Refusal, error_object, holder_of, is_live, shown_path, within

SCHEMA = "agentik.spec.status-check/1"
STATES_SCHEMA = "agentik.spec.status/1"
BLOCK = 65536
# the most of a requirements file read for its front matter
FRONT = 65536
# a word is echoed back only where it is plain, as the command line's own refusals do
PLAIN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
SAFE = re.compile(r"^[A-Za-z0-9/._-]+\Z")
REPO = "--repo"
SEND = "--send"
# the seconds a `session line send` has before it counts as failed
TIMEOUT = 120
# the end of `holder_of`'s words for a folder in no git checkout: with `--repo`, the `--check`
# form refuses such a `DIR`, as the store's verbs refuse it for theirs
NO_CHECKOUT = " is in no git checkout, so it has no records holder"
FILE_FORMAT = "agentik.spec-status/1"
NAME = "STATUS.md"
# a cell's text made harmless: a backslash, `|`, a backquote and `<` escaped, each line break
# a space, those that `str.splitlines` splits on among them
CELL = str.maketrans(dict({"\\": "\\\\", "|": "\\|", "`": "\\`", "<": "&lt;"},
                          **dict((c, " ") for c in "\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029")))
# the flags that keep a rename from replacing a file (absent where the system has none)
HELD = 0
for _flag in ("UF_IMMUTABLE", "SF_IMMUTABLE", "UF_APPEND", "SF_APPEND"):
    HELD |= getattr(stat, _flag, 0)


def read_front(path):
    """The file's front matter as reqlint reads it, from its bytes up to the closing `---`, of
    which at most FRONT bytes are read; None where it cannot be read, where it is not closed
    inside that bound, or where reading it gives any finding."""
    try:
        with open(path, "rb") as fh:
            data = fh.read(FRONT)
    except OSError:
        return None
    whole = len(data) < FRONT      # else a last line with no newline may be cut by the bound
    at = end = n = 0
    while end == 0:
        nl = data.find(b"\n", at)
        if nl < 0 and not whole:
            return None
        stop = len(data) if nl < 0 else nl + 1
        line = data[at:stop].rstrip(b"\n").rstrip(b" \t")
        if n == 0 and line != b"---":
            return None
        if n > 0 and line == b"---":
            end = stop
        elif nl < 0:
            return None
        at, n = stop, n + 1
    try:
        text = data[:end].decode("utf-8")
    except UnicodeDecodeError:
        return None
    doc = reqlint.front(text)
    return None if doc.stopped or doc.findings else doc


def last_line(path):
    """The log's last line, read from its end, as intake reads a log for this: None for a log of
    zero bytes, and a Usage where the log does not end in exactly one newline or its last line
    is blank."""
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        at, data = fh.tell(), b""
        while at > 0:
            step = min(BLOCK, at)
            at -= step
            fh.seek(at)
            data = fh.read(step) + data
            if b"\n" in data[:-1]:
                break
    if not data:
        return None
    if not data.endswith(b"\n"):
        raise reqlint.Usage("the last line has no newline at its end", "bad_log")
    line = data[:-1].rsplit(b"\n", 1)[-1]
    if not line.strip():
        raise reqlint.Usage("the last line is blank", "bad_log")
    return line


def for_shell(path):
    """`path` quoted for a shell, in the form of the standard library's `shlex.quote`, where it
    holds a character outside letters, digits and `/._-`; as it is where it holds none."""
    if SAFE.match(path):
        return path
    quoted = shlex.quote(path)
    return quoted if quoted != path else "'" + path + "'"


def last_revision(log, key):
    """(readable, the revision of the log's last line or None)."""
    if not os.path.lexists(log):
        return True, None
    try:
        raw = last_line(log)
        if raw is None:
            return True, None
        return True, reqlint.read_history(raw.decode("utf-8") + "\n", key)[-1]["revision"]
    except (OSError, UnicodeDecodeError, reqlint.Usage):
        return False, None


def scan(start, strict=False):
    """(waiting, unreadable): each waiting file as (key, revision, last, path) and each
    unreadable one as (path, what), in name order. With `strict` (a `--repo` given), a `start`
    in no git checkout is the Refusal of `holder_of`; else it reads as no holder."""
    try:
        holder = holder_of(start)
    except Refusal as exc:
        if strict and exc.message.endswith(NO_CHECKOUT):
            raise
        return [], []
    folder = os.path.join(holder, "requirements")
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return [], []
    base = os.path.realpath(folder) + os.sep
    waiting, unreadable = [], []
    for name in names:
        path = os.path.join(folder, name)
        if not name.endswith(".md") or not os.path.realpath(path).startswith(base) \
                or not os.path.isfile(path):
            continue
        doc = read_front(path)
        key = doc.value("key") if doc is not None else None
        if not key or not is_live(folder, key, path):
            unreadable.append((path, "front matter"))
            continue
        if doc.value("status") != "ready":
            continue
        ok, last = last_revision(os.path.join(folder, key, "intake.jsonl"), key)
        if not ok:
            unreadable.append((path, "intake log"))
            continue
        revision = int(doc.value("revision"))
        if last is None or revision > last:
            waiting.append((key, revision, last, path))
    return waiting, unreadable


def repo_value(argv, i, word, repo):
    """(DIR, next index) of `--repo` at `argv[i]`, in either form, as the store's verbs read
    it; a Refusal where it is given twice or has no value, an empty one among them, so that no
    form with `--repo` reads the working folder. Both forms of `status` parse it here."""
    from .allocation import _value
    if repo is not None:
        raise Refusal("%s is given twice; agentik spec status --help" % REPO)
    try:
        value, i = _value(argv, i, word, REPO)
    except Refusal as exc:
        raise Refusal(exc.message.replace("agentik spec allocation --help",
                                          "agentik spec status --help"))
    if value == "":
        raise Refusal("%s needs a value; agentik spec status --help" % REPO)
    return value, i


def start_of(repo):
    """The folder the records holder and the own store are found from: the working folder, or
    `DIR` of `--repo` resolved through any link, as the working folder reads from inside it; a
    Refusal, in the store's words, where `DIR` is no folder."""
    if repo is None:
        return os.getcwd()
    folder = os.path.abspath(repo)
    if not os.path.isdir(folder):
        raise Refusal("%s is no folder" % reqlint.shown(folder, None), "no_checkout")
    return spelled(folder)


def spelled(folder):
    """`folder`, an absolute path of a folder, resolved through any link and in the spelling the
    file system holds: what `os.getcwd()` returns in a process started inside it. On a file
    system that folds case or Unicode normalization a name given in another spelling still
    opens the folder; the system's own path of a descriptor opened on it (`F_GETPATH`, where
    `fcntl` has it) is the name the working folder has there. Where the system gives none,
    `os.path.realpath`."""
    try:
        import fcntl
        ask = fcntl.F_GETPATH
    except (ImportError, AttributeError):
        return os.path.realpath(folder)
    try:
        fd = os.open(folder, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) |
                     getattr(os, "O_CLOEXEC", 0))
    except OSError:
        return os.path.realpath(folder)
    try:
        said = fcntl.fcntl(fd, ask, bytes(1024)).split(b"\0", 1)[0]
    except OSError:
        said = b""
    finally:
        os.close(fd)
    path = os.fsdecode(said)
    return path if os.path.isabs(path) else os.path.realpath(folder)


def shown_from(path, here):
    """`path` as `shown_path` shows it, made relative to `here` in place of the working folder
    where `here` is given."""
    if here is None:
        return shown_path(path)
    prefix = here.rstrip(os.sep) + os.sep
    if path.startswith(prefix) and len(path) > len(prefix):
        path = path[len(prefix):]
    return reqlint.shown(path, None)


def parse_args(argv, sending=False):
    """(as_json, DIR or None) of the `--check` form, and CHECKOUT or None after them where
    `sending`; a Refusal for a usage error."""
    check = as_json = False
    repo = send = None
    i = 0
    while i < len(argv):
        word = argv[i]
        if word == "--check" and not check:
            check, i = True, i + 1
        elif word == "--json" and not as_json:
            as_json, i = True, i + 1
        elif word.split("=", 1)[0] == REPO:
            repo, i = repo_value(argv, i, word, repo)
        elif word.split("=", 1)[0] == SEND:
            if send is not None:
                raise Refusal("%s is given twice; agentik spec status --help" % SEND)
            if word == SEND:
                if i + 1 >= len(argv) or not argv[i + 1] or argv[i + 1].startswith("-"):
                    raise Refusal("%s needs a checkout; agentik spec status --help" % SEND)
                send, i = argv[i + 1], i + 2
            else:
                send, i = word.split("=", 1)[1], i + 1
                if not send:
                    raise Refusal("%s needs a checkout; agentik spec status --help" % SEND)
        elif PLAIN.match(word):
            raise Refusal("status takes no word `%s`; agentik spec status --help" % word)
        else:
            raise Refusal("status takes no such word; agentik spec status --help")
    if send is not None and as_json:
        raise Refusal("%s takes no --json; agentik spec status --help" % SEND)
    return (as_json, repo, send) if sending else (as_json, repo)


def line_name(key, revision):
    return "spec-intake-%s-%d.md" % (key, revision)


def line_text(path, revision):
    """The line's whole text (hq's row ruling R4): the file by its absolute path, the revision,
    the sentence that the intake is one command run by itself, the command, the two closes."""
    return ("Revision %d of the requirements file %s is ready for intake.\n"
            "The intake is one command, run by itself and never joined to another:\n"
            "agentik spec intake %s\n"
            "Where it exits 0: agentik session line close <id> --as done "
            "--note '<the last line the intake printed>'\n"
            "Where it refuses: agentik session line close <id> --as declined "
            "--note '<the line of the refusal>'\n" % (revision, path, path))


def session_tool(env):
    """The `agentik` on PATH where `agentik session` would run: an `agentik-session` on PATH or
    beside that door, as the door looks; else None."""
    path = env.get("PATH", "")
    door = shutil.which("agentik", path=path)
    if not door:
        return None
    if shutil.which("agentik-session", path=path) or \
            os.access(os.path.join(os.path.dirname(door), "agentik-session"), os.X_OK):
        return door
    return None


def unmake(name, made):
    """The line's file where `name`, then each folder this call made for it, deepest first;
    what is gone already, or a folder another call has filled, is left."""
    for path, remove in ([(name, os.remove)] if name else []) + [(d, os.rmdir)
                                                                 for d in reversed(made)]:
        try:
            remove(path)
        except OSError:
            pass


class Unsent(Exception):
    """The sender stopped where no line could go: one line, exit 3."""


def send_lines(start, waiting, checkout, env):
    """The sender's lines; a Refusal (exit 2) or Unsent (exit 3)."""
    import agentik_records
    from . import config
    try:
        answer = agentik_records.resolve(start)
        holder = holder_of(start)
    except (agentik_records.NoRepo, Refusal):
        answer, holder = None, None
    try:
        value, closed = config.limit(holder, env)
    except config.BadValue as exc:
        raise Refusal(exc.message, exc.code)
    if closed:
        return ["spec: %s cannot be read whole from %s%s, so no line is sent (%d waiting)"
                % (config.SHOWN, reqlint.shown(closed[1], None),
                   " (line %d)" % closed[2] if closed[2] else "", len(waiting))]
    if value != "intake":
        return ["spec: %s is %s, so no line is sent (%d waiting)"
                % (config.SHOWN, value, len(waiting))]
    door = session_tool(env)
    if door is None:
        raise Unsent("no `agentik session` on PATH, so no line is sent")
    if not waiting:
        return ["spec: no revision waits, so no line is sent"]
    for _, _, _, path in waiting:
        if not SAFE.match(path):
            raise Refusal("%s holds a character outside letters, digits, `.`, `_`, `-` and "
                          "`/`, so no line names it; nothing is sent" % reqlint.shown(path, None))
    folder = os.path.join(answer["records"], "history", "sessions")
    real = os.path.realpath(answer["records"])
    if not os.path.realpath(folder).startswith(real.rstrip(os.sep) + os.sep):
        raise Refusal("%s leads out of the records folder %s through a link, so no line is "
                      "written there; nothing is sent" % (reqlint.shown(folder, None),
                                                          reqlint.shown(real, None)))
    target = os.path.abspath(checkout)
    lines = []
    for key, revision, _, path in waiting:
        name = os.path.join(folder, line_name(key, revision))
        made = [d for d in (os.path.dirname(folder), folder) if not os.path.lexists(d)]
        try:
            os.makedirs(folder, exist_ok=True)
        except BaseException:
            unmake(None, made)
            raise
        try:
            fh = open(name, "x", encoding="utf-8")
        except FileExistsError:
            # the file is there, made long before or by another call a moment ago: sent
            lines.append("spec: %s revision %d: the line was sent before, %s; nothing is sent"
                         % (key, revision, reqlint.shown(name, None)))
            continue
        except BaseException:
            unmake(None, made)
            raise
        try:
            with fh:
                fh.write(line_text(path, revision))
            p = subprocess.run([door, "session", "line", "send", "--file", name, target],
                               cwd=answer["repo"], env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=TIMEOUT)
            if p.returncode != 0:
                said = p.stderr.decode("utf-8", "replace").strip().splitlines()
                raise Unsent("the line for %s revision %d was not sent (exit %d%s)"
                             % (key, revision, p.returncode,
                                ": " + reqlint.shown(said[-1], None) if said else ""))
        except BaseException:
            # any failure, an exception, the timeout or an interrupt among them: the next
            # --send finds no file and sends
            unmake(name, made)
            raise
        lines.append("spec: %s revision %d: a line sent to %s, %s"
                     % (key, revision, reqlint.shown(target, None), reqlint.shown(name, None)))
    return lines


def parse_states(argv):
    """(key or None, the --statements values, as_json, write, DIR or None) of the states'
    form; a Refusal for a usage error."""
    from .allocation import _value
    words, files, as_json, write, repo = [], [], False, False, None
    i = 0
    while i < len(argv):
        word = argv[i]
        name = word.split("=", 1)[0]
        if word == "--json" and not as_json:
            as_json, i = True, i + 1
        elif word == "--write" and not write:
            write, i = True, i + 1
        elif name == "--statements":
            try:
                value, i = _value(argv, i, word, name)
            except Refusal as exc:
                raise Refusal(exc.message.replace("agentik spec allocation --help",
                                                  "agentik spec status --help"))
            if value == "-" and "-" in files:
                raise Refusal("--statements - reads standard input once, and it is given twice")
            files.append(value)
        elif name == REPO:
            repo, i = repo_value(argv, i, word, repo)
        elif word.startswith("-"):
            raise Refusal("no option `%s`; agentik spec status --help" % reqlint.shown(word))
        else:
            words.append(word)
            i += 1
    if len(words) > 1:
        raise Refusal("status takes one key or none; agentik spec status --help")
    if as_json and write:
        raise Refusal("--json and --write are two forms; give one; agentik spec status --help")
    return (words[0] if words else None), files, as_json, write, repo


def own_lists(start=None, given=False):
    """{repo: (live, removed)} of the own spec store of the checkout `start` (the working
    folder where None) stands in, read with its proof and no result file; empty where it has
    none. With `given` (`start` is `--repo DIR`), the store at the top of DIR's checkout, not
    looked up, as the store's verbs read `--repo`; else the store the bounded lookup finds from
    `start`. A path a refusal of that read names is shown from `start`, as from inside it."""
    from . import allocation, store
    try:
        here = store.place(start) if given else store.found(
            os.getcwd() if start is None else start)
        obj = store.statements_answer(here, True, [], cwd=start) if here.exists() else None
    except store.Refusal as exc:
        raise Refusal("the working checkout's spec store cannot be read: %s" % exc.message,
                      "bad_statements")
    if obj is None:
        return {}
    repo, live, removed = allocation._list_of("the store", json.dumps(obj).encode("utf-8"))
    return {repo: (live, removed)}


def key_object(key, found):
    """The object of one key in `agentik.spec.status/1`, from its `states.KeyStates`."""
    return {
        "key": key, "revision": found.revision, "counts": found.counts,
        "ids": [{"id": s.id, "state": s.state, "due": s.due, "line": s.line, "held": s.held,
                 "proposals": s.proposals,
                 "statements": [{"statement": t.value, "in_force": t.in_force,
                                 "proof": t.proof, "left": t.left} for t in s.statements],
                 "reason": s.reason} for s in found.ids],
        "removed": [{"id": s.id, "revision": s.reason["revision"], "line": s.line,
                     "statements": s.reason["statements"]} for s in found.removed],
        "questions": found.questions,
        "proposals": [dict(p.record, stale=p.id in found.stale) for p in found.proposals],
        "closed": [{"id": p.id, "kind": p.record["kind"], "against": p.record["against"],
                    "closed": p.close["closed"], "revision": p.close["revision"],
                    "as": p.close.get("as"), "text": p.close.get("text")}
                   for p in found.closed]}


def cell(text):
    """A table cell's text: the record's text with a backslash, `|`, a backquote and `<`
    escaped and each line break a space, so that no text closes the cell, opens a code span or
    a comment, or starts a line of its own."""
    return ("" if text is None else str(text)).translate(CELL)


def table(head, rows):
    """The lines of a table: its head, its rule, and a line for each row, each cell made
    harmless."""
    found = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    found.extend("| " + " | ".join(cell(c) for c in row) + " |" for row in rows)
    return found


def said(statement):
    """A statement of a line, `<repo>/<N.K>` with its proof word."""
    from . import states
    if not statement.in_force:
        return "%s (not in force)" % statement.value
    word = states.word_of(statement)
    if word is None:
        return "%s (not read)" % statement.value
    if not states.expects(statement):
        return "%s (%s, no proof expected)" % (statement.value, word)
    return "%s (%s)" % (statement.value, word)


def named(proposal, kinds):
    return "%s (%s)" % (proposal, kinds.get(proposal, "not in the log"))


def reason_of(item, kinds):
    """The reason cell of an id, built from its reason's values alone."""
    why, state = item.reason, item.state
    if state == "removed":
        head = "removed at revision %d" % why["revision"]
        return "; ".join([head] + ([", ".join(said(t) for t in item.statements)]
                                   if item.statements else []))
    if state == "held":
        return "held by " + ", ".join(why["questions"])
    if state in ("question", "diverged"):
        return ", ".join(named(p["id"], kinds) for p in why["proposals"])
    if state == "owed":
        close = why["closed"]
        return "owed since revision %d" % why["since"] + (
            "; %s closed: %s" % (named(close["proposal"], kinds), close["closed"])
            if close else "")
    if state == "deferred":
        return "deferred: " + why["deferred"]
    if state == "suspect":
        return "; ".join(why["left"])
    parts = []
    if item.statements:
        parts.append(", ".join(said(t) for t in item.statements))
    if why.get("choices"):
        parts.append("choices %s, not read in force" % ", ".join(why["choices"]))
    if not parts:
        parts.append("no statement")
    if "proposal" in why:
        parts.append(named(why["proposal"], kinds))
    return "; ".join(parts)


def title_of(place, revision):
    """The title of the key's frozen copy of `revision`, or None where it cannot be read."""
    if revision is None:
        return None
    path = os.path.join(place.keydir, "%d.md" % revision)
    if not os.path.isfile(path) or not within(place.folder, path):
        return None
    doc = read_front(path)
    return doc.value("title") if doc is not None else None


def file_text(key, title, found, lists):
    """The bytes of `STATUS.md` of one key, as text: the same inputs give the same text."""
    from . import states
    kinds = dict((p.id, p.record["kind"]) for p in list(found.proposals) + list(found.closed))
    head = "# " + cell(key) + ("" if title is None else ": " + cell(title))
    head += ", no revision taken in" if found.revision is None else \
        ", revision %d" % found.revision
    lines = ["<!-- %s: generated by agentik spec status --write; do not edit -->"
             % FILE_FORMAT, "", head, "",
             ", ".join("%s %d" % (s, found.counts[s]) for s in states.STATES)]

    def part(title_, head_, rows):
        if rows:
            lines.extend(["", "## " + title_, ""] + table(head_, rows))
    part("States", ("id", "state", "reason"),
         [(s.id, s.state, reason_of(s, kinds)) for s in found.ids])
    part("Open questions", ("question", "ids"),
         [(q, ", ".join(ids) if isinstance(ids, list) else ids)
          for q, ids in found.questions.items()])
    part("Open proposals", ("proposal", "kind", "ids", "from", "reason", "proposed", "stale"),
         [(p.id, p.record["kind"], ", ".join(p.record["against"]), p.record["from"],
           p.record["reason"], p.record.get("proposed") or "",
           "stale" if p.id in found.stale else "") for p in found.proposals])
    part("Closed proposals", ("proposal", "kind", "closed", "revision", "answer"),
         [(p.id, p.record["kind"], p.close["closed"], p.close["revision"],
           "; ".join(([("as " + p.close["as"])] if p.close.get("as") else [])
                     + ([p.close["text"]] if p.close.get("text") else [])))
          for p in found.closed])
    part("Removed", ("id", "revision", "statements"),
         [(s.id, s.reason["revision"], ", ".join(said(t) for t in s.statements))
          for s in found.removed])
    part("Not read", ("repo", "why"),
         [(r, "its list holds no proof" if r in lists else "no list given")
          for r in sorted(found.unread)])
    return "\n".join(lines) + "\n"


def target_of(place, key):
    """The path of the key's `STATUS.md`; a Refusal where it is a link or no file, or where
    its folder cannot be written."""
    path = os.path.join(place.keydir, NAME)
    shown = "requirements/%s/%s" % (key, NAME)
    if os.path.islink(path):
        raise Refusal("%s is a link; status writes a file of its own there" % shown,
                      "bad_place")
    if os.path.lexists(path) and not os.path.isfile(path):
        raise Refusal("%s is not a file" % shown, "bad_place")
    if not os.access(place.keydir, os.W_OK):
        raise Refusal("cannot write %s: its folder cannot be written" % shown, "bad_place")
    return path


def current(path):
    """The file's bytes, or None where it is not there."""
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError:
        return None


def replaceable(path, shown):
    """A Refusal where a flag of the file or of its folder (immutable or append-only, read by
    `lstat`, nothing written) keeps a rename from replacing the file."""
    for where, what in ((path, "it is"), (os.path.dirname(path), "its folder is")):
        try:
            flags = getattr(os.lstat(where), "st_flags", 0)
        except OSError:
            continue
        if flags & HELD:
            raise Refusal("cannot write %s: %s flagged immutable or append-only"
                          % (shown, what), "bad_place")


def failed(shown, exc):
    return Refusal("cannot write %s (%s)" % (shown, exc.strerror or exc.__class__.__name__),
                   "bad_place")


def write_all(changed):
    """Each `(path, data, shown)` of `changed` written whole: every temp file made in its
    folder first, then the renames; a temp file that cannot be made or written removes those
    already made, so no file is written. Only a rename that fails after an earlier one leaves
    that earlier file written; the temp files not renamed are removed on any failure."""
    from . import intake
    staged, done = [], 0
    try:
        for path, data, shown in changed:
            try:
                fd, tmp = intake._temp(os.path.dirname(path), NAME)
            except OSError as exc:
                raise failed(shown, exc)
            staged.append((tmp, path, shown))
            try:
                try:
                    view = memoryview(data)
                    while view:
                        view = view[os.write(fd, view):]
                    os.fsync(fd)
                finally:
                    os.close(fd)
            except OSError as exc:
                raise failed(shown, exc)
        for tmp, path, shown in staged:
            try:
                os.replace(tmp, path)
            except OSError as exc:
                raise failed(shown, exc)
            done += 1
    except BaseException:
        for tmp, _path, _shown in staged[done:]:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        raise


def write_whole(path, data, shown):
    """`data` written to `path` whole: a temp file in its folder, then a rename; the temp file
    removed on any failure."""
    write_all([(path, data, shown)])


def run_states(argv, stdin):
    """(exit, stdout text) of the states' form; raises Refusal for exit 2. Only `--write`
    writes, and only after every key's refusals are passed."""
    from . import allocation, proposals, states
    key, files, as_json, write, repo = parse_states(argv)
    start = start_of(repo)
    holder = holder_of(start)
    if key is not None:
        place = allocation.place_of(None, key, holder)
        if not os.path.isfile(place.intake):
            raise Refusal("key `%s` has no intake log %s" % (key, reqlint.shown(
                place.intake, None)), "bad_place")
        keys = [key]
    else:
        keys = allocation.keys_of(holder)
    lists = {}
    if keys:
        lists = allocation.read_lists(files, stdin) if files else own_lists(
            start, repo is not None)
    found, unread = [], set()
    # as `allocation --check` reads them: every key's logs of the holder, the keys given first,
    # so that a log its reader refuses is exit 2 with a key given or none
    for k in keys + [k for k in allocation.keys_of(holder) if k not in keys]:
        place = allocation.place_of(None, k, holder)
        history, lines = allocation.read_key(place, k)
        if k not in keys:
            continue
        known = proposals.proposals_at(place, k)
        one = states.states_of(history, lines, known, lists)
        unread |= one.unread
        found.append((k, place, one))
    if as_json:
        obj = {"schema": STATES_SCHEMA, "ok": True, "tool": "spec",
               "keys": [key_object(k, one) for k, _place, one in found],
               "lists": sorted(lists), "unread": sorted(unread)}
        return 0, json.dumps(obj, ensure_ascii=True) + "\n"
    texts = [(k, place, file_text(k, title_of(place, one.revision), one, lists))
             for k, place, one in found]
    if not write:
        return 0, "".join(text for _k, _place, text in texts)
    for k, _place, one in found:
        missing = sorted(one.unread - set(lists))
        if missing:
            raise Refusal("key `%s`: a line in force names the repo `%s`, and no list of it is "
                          "given; give it with --statements" % (k, missing[0]),
                          "bad_statements")
    targets = [(k, target_of(place, k), text) for k, place, text in texts]
    said_, changed = [], []
    for k, path, text in targets:
        data, shown = text.encode("utf-8"), "requirements/%s/%s" % (k, NAME)
        if current(path) == data:
            said_.append("status: %s is current\n" % shown)
            continue
        replaceable(path, shown)
        changed.append((path, data, shown))
        said_.append("status: wrote %s\n" % shown)
    write_all(changed)
    return 0, "".join(said_)


def main(argv, out, err, stdin=None):
    argv = list(argv)
    if "--check" not in argv:
        try:
            code, text = run_states(argv, stdin if stdin is not None else sys.stdin.buffer)
        except Refusal as exc:
            if "--json" in argv:
                reqlint.write(out, error_object(STATES_SCHEMA, exc))
            reqlint.write(err, "status: %s\n" % exc.message)
            return 2
        reqlint.write(out, text)
        return code
    try:
        as_json, repo, send = parse_args(argv, sending=True)
        start = start_of(repo)
        waiting, unreadable = scan(start, repo is not None)
    except Refusal as exc:
        if "--json" in argv:
            reqlint.write(out, error_object(SCHEMA, exc))
        reqlint.write(err, "status: %s\n" % exc.message)
        return 2
    here = None if repo is None else start
    if as_json:
        reqlint.write(out, json.dumps({
            "schema": SCHEMA, "ok": True, "tool": "spec",
            "waiting": [{"key": key, "revision": revision, "last": last, "path": path}
                        for key, revision, last, path in waiting],
            "unreadable": [path for path, _ in unreadable]}, ensure_ascii=True) + "\n")
        return 0
    lines = []
    for key, revision, last, path in waiting:
        lines.append((path, "spec: %s revision %d is ready and not taken in (last %s); run: "
                      "agentik spec intake %s" % (key, revision, "none" if last is None else last,
                                                  for_shell(shown_from(path, here)))))
    for path, what in unreadable:
        lines.append((path, "spec: %s: %s unreadable" % (shown_from(path, here), what)))
    lines.sort(key=lambda pair: pair[0])
    if lines:
        reqlint.write(out, "".join(line + "\n" for _, line in lines))
    if send is None:
        return 0
    try:
        sent = send_lines(start, waiting, send, os.environ)
    except Refusal as exc:
        reqlint.write(err, "status: %s\n" % exc.message)
        return 2
    except (Unsent, OSError, subprocess.SubprocessError) as exc:
        reqlint.write(err, "status: %s\n" % (exc if isinstance(exc, Unsent) else
                                              "no line sent: %s" % exc))
        return 3
    reqlint.write(out, "".join(line + "\n" for line in sent))
    return 0
