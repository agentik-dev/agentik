"""Scan requirements for revisions awaiting intake and optionally send a session line.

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
import subprocess

import reqlint

from . import config, environment, fs, options
from .intake import is_live
from .journal import Refusal
from .requirements import NoCheckout, error_object, holder_of, shown_path

SCHEMA = "agentik.spec.status-check/1"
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
        if strict and isinstance(exc, NoCheckout):
            raise
        return [], []
    folder = os.path.join(holder, "requirements")
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return [], []
    base = os.path.realpath(folder)
    waiting, unreadable = [], []
    for name in names:
        path = os.path.join(folder, name)
        if not name.endswith(".md") or not fs.inside(base, path) \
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


def repo_value(arg, repo):
    """An empty --repo must never select the working folder."""
    if repo is not None:
        raise Refusal("%s is given twice; agentik spec status --help" % REPO)
    value = arg.require("status", Refusal)
    if not value:
        raise Refusal("%s needs a value; agentik spec status --help" % REPO)
    return value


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


def parse_args(argv, sending=False):
    """(as_json, DIR or None) of the `--check` form, and CHECKOUT or None after them where
    `sending`; a Refusal for a usage error."""
    check = as_json = False
    repo = send = None
    for arg in options.parse("status", argv).items:
        word, name = arg.word, arg.name
        if name == "--check" and not check:
            check = True
        elif name == "--json" and not as_json:
            as_json = True
        elif name == REPO:
            repo = repo_value(arg, repo)
        elif name == SEND:
            if send is not None:
                raise Refusal("%s is given twice; agentik spec status --help" % SEND)
            if not arg.value or (word == SEND and arg.value.startswith("-")):
                raise Refusal("%s needs a checkout; agentik spec status --help" % SEND)
            send = arg.value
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
    try:
        answer = agentik_records.resolve(start, env=environment.current())
        holder = holder_of(start)
    except (agentik_records.NoRepo, Refusal):
        answer, holder = None, None
    try:
        value, closed = config.limit(holder, env)
    except config.BadValue as exc:
        raise Refusal(exc.message, exc.code) from exc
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
    if not fs.inside(real, folder):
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


def run(argv, out, err, env) -> int:
    """Execute the parsed --check form in the current invocation."""
    try:
        as_json, repo, send = parse_args(argv, sending=True)
        start = start_of(repo)
        waiting, unreadable = scan(start, repo is not None)
    except Refusal as exc:
        if argv.json:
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
                                                  for_shell(shown_path(path, here)))))
    for path, what in unreadable:
        lines.append((path, "spec: %s: %s unreadable" % (shown_path(path, here), what)))
    lines.sort(key=lambda pair: pair[0])
    if lines:
        reqlint.write(out, "".join(line + "\n" for _, line in lines))
    if send is None:
        return 0
    try:
        sent = send_lines(start, waiting, send, env)
    except Refusal as exc:
        reqlint.write(err, "status: %s\n" % exc.message)
        return 2
    except (Unsent, OSError, subprocess.SubprocessError) as exc:
        reqlint.write(err, "status: %s\n" % (exc if isinstance(exc, Unsent) else
                                              "no line sent: %s" % exc))
        return 3
    reqlint.write(out, "".join(line + "\n" for line in sent))
    return 0
