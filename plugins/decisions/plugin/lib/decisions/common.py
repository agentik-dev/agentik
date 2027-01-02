"""What every verb shares: the refusal, the bounded child, the git top, the
all-or-nothing write and the lock."""

import contextlib
from collections import deque
from contextvars import ContextVar
import datetime
import fcntl
import json
import os
import re
import selectors
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from typing import Optional

from . import proc, syntax

__all__ = ["Refusal", "bounded", "bounded_err", "git_top", "read_text", "write_text", "commit_texts", "held",
           "keeps_crlf", "disk_text", "on_disk", "records_of", "records_answer", "records_repo", "records_reset",
           "records_prime", "git_memo", "read_only", "today", "ledger_top",
           "RECORDS_KEY", "GIT_TIMEOUT", "VERSION"]

def today() -> datetime.date:
    """Today's date, a `datetime.date`: the one read of the clock's date in this tool.
    s4f5 R1: each verb looks it up here at call time, so one patch reaches every verb."""
    return datetime.date.today()


def today_iso() -> str:
    """Read the shared date at call time for ledger and question text."""
    return today().isoformat()


# This package's version, one with the three manifests; `agentik-decisions --version`
# prints it and `doctor` compares the tool on PATH with it.
VERSION = "0.55.16"

# Every child this tool starts is bounded (ADV6-6): a hang is a Refusal or a
# warn, never a wait. The tests lower it.
GIT_TIMEOUT = 10
# Review 1 B1: the most resolver children `records_prime` keeps uncollected at once, each
# holding two pipes in this process, so a read stays far below a descriptor limit of 256.
PRIME_WIDTH = 16


class Refusal(Exception):
    """A usage error, an unreadable file or a verb's refusal: exit 2."""


class PartWritten(Refusal):
    """Row 283 fix 1 R1: a write refused after its rollback left a file holding the new text,
    or missing; its words say which. A caller says no "nothing written" after it."""


def bounded(argv, timeout, **kwargs) -> tuple[int, str]:
    """(returncode, stdout) of `argv`, killed as a process group past `timeout`.

    Its own session, so a grandchild holding the pipe dies with it; past the
    bound `subprocess.TimeoutExpired` propagates, and OSError does too. bk1 R3: inside
    `git_memo`, a read-only git call (`read_only`) with no option but `cwd` runs once a
    (argv, cwd) pair, its failure kept as itself."""
    memo = _GIT_MEMO.get()
    if memo is None or set(kwargs) - {"cwd"} or not read_only(argv):
        return bounded_err(argv, timeout, **kwargs)[:2]
    key = (tuple(argv), kwargs.get("cwd"))
    if key not in memo:
        try:
            memo[key] = (bounded_err(argv, timeout, **kwargs)[:2], None)
        except (subprocess.TimeoutExpired, OSError) as exc:
            memo[key] = (None, exc)
    got, failure = memo[key]
    if failure is not None:
        raise failure
    assert got is not None
    return got


# bk1 R3: the git subcommands that cannot change a repo, and git's options before one that the
# memo reads past; `status` only under --no-optional-locks (else it may refresh the index),
# `worktree` only as `worktree list`.
GitKey = tuple[tuple[str, ...], Optional[str]]
GitResult = tuple[Optional[tuple[int, str]], Optional[Exception]]
_GIT_MEMO: ContextVar[Optional[dict[GitKey, GitResult]]] = ContextVar("decisions_git_memo", default=None)
READ_ONLY = ("diff", "diff-tree", "log", "merge-base", "rev-list", "rev-parse", "show")


def read_only(argv):
    """True where `argv` is a git call that reads and never writes."""
    if not argv or argv[0] != "git":
        return False
    at, unlocked = 1, False
    while at < len(argv) and argv[at].startswith("-"):
        if argv[at] in ("-C", "-c"):
            at += 2
        elif argv[at] == "--no-optional-locks":
            unlocked, at = True, at + 1
        else:
            return False
    if at >= len(argv):
        return False
    verb, rest = argv[at], list(argv[at + 1:])
    if verb in READ_ONLY:
        return True
    if verb == "status":
        return unlocked
    return verb == "worktree" and rest[:1] == ["list"]


@contextlib.contextmanager
def git_memo():
    """bk1 R3: while open, `bounded` asks each read-only git (argv, cwd) pair once; empty
    before and after, so no call outside it reads a memoized answer."""
    token = _GIT_MEMO.set({})
    try:
        yield
    finally:
        _GIT_MEMO.reset(token)


def bounded_err(argv, timeout, **kwargs):
    """(returncode, stdout, stderr) of `argv`, bounded as `bounded` is; a byte that is
    not UTF-8 reads as U+FFFD, so a child's output never raises."""
    return proc.collect(proc.start(argv, **kwargs), timeout)


def git_top(cwd):
    """The git top level above `cwd`, or None outside a work tree; a hang is a Refusal."""
    try:
        code, out = bounded(["git", "rev-parse", "--show-toplevel"], GIT_TIMEOUT, cwd=cwd)
    except subprocess.TimeoutExpired:
        raise Refusal("git rev-parse timed out after %d s in %s" % (GIT_TIMEOUT, cwd)) from None
    except OSError:
        return None
    top = out.strip()
    return top if code == 0 and top else None


LEDGER_MARKS = ("DECISIONS.md", syntax.FOLDER)  # ledger.NAME and format2.FOLDER, side by side
MARKETPLACE = os.path.join(".claude-plugin", "marketplace.json")
MARKETPLACE_BOUND = 1048576  # rule 2a: a larger marketplace file registers nothing


def ledger_top(cwd, top, marks=LEDGER_MARKS):
    """The folder of the repo the tool serves from `cwd` with no ledger named: the bounded
    lookup (draft hq ADR 142; hq's reading of it, 2026-12-12-12). `top` is the git top of
    `cwd` (`git_top(cwd)`, which each caller runs); the candidates are `top` and the folders
    the top's marketplace file registers (each plugin's relative `source` and its ancestors
    below `top`); the answer is the deepest candidate that is `cwd` or one of its ancestors,
    by the folder's identity (rule 5a), and whose own listing holds both `marks`, else `top`.
    Containment is tested before a candidate's listing is read. No other folder is ever
    tried. None outside a git work tree."""
    if not top:
        return None
    within = folder_identities(cwd, top)
    for rel in sorted(registered(top), key=lambda r: (-len(r), r)):
        folder = os.path.join(top, *rel)
        if identity(folder) in within and holds_marks(folder, marks):
            return folder
    return top


def marketplace(top):
    """The parsed marketplace file of `top`, or None (rule 2a): it is read only where it is
    a regular file of at most MARKETPLACE_BOUND bytes, so a named pipe is never opened, and
    any error while reading or parsing it (a decode error, a JSON error, a recursion limit)
    is no file. A symbolic link is no regular file: it is read with lstat and opened with
    O_NOFOLLOW, as harness reads it (row mr3e-converge R6)."""
    path = os.path.join(top, MARKETPLACE)
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MARKETPLACE_BOUND:
            return None
        flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(path, flags), "rb") as f:
            st = os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_size > MARKETPLACE_BOUND:
                return None
            raw = f.read(MARKETPLACE_BOUND + 1)
        if len(raw) > MARKETPLACE_BOUND:
            return None
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return None


def registered(top):
    """The registered paths of `top`, each a tuple of names: every plugin of
    `<top>/.claude-plugin/marketplace.json` whose `source` is a string with no NUL character
    naming a relative path inside the repo (a leading `./` dropped; no `..` segment), with
    each of its ancestors strictly below `top`. An entry that is not an object, an object
    source, a path that leaves the repo, `plugins` that is not a list, and a file that is
    absent, not regular, over the bound or does not parse register nothing (rule 2a)."""
    data = marketplace(top)
    plugins = data.get("plugins") if isinstance(data, dict) else None
    paths = set()
    for entry in plugins if isinstance(plugins, list) else ():
        source = entry.get("source") if isinstance(entry, dict) else None
        if not isinstance(source, str) or "\0" in source or os.path.isabs(source):
            continue
        names = [n for n in source.split("/") if n not in ("", ".")]
        if ".." in names:
            continue
        for depth in range(1, len(names) + 1):
            paths.add(tuple(names[:depth]))
    return paths


def holds_marks(folder, marks):
    """True where `folder`'s own listing holds every name of `marks`, compared byte for byte,
    never by a volume blind to case answering for another spelling; a listing that cannot be
    read holds no marks."""
    try:
        names = os.listdir(folder)
    except (OSError, ValueError):
        return False
    return all(mark in names for mark in marks)


def identity(path):
    """(device, inode) of `path` resolved, or None where it cannot be read."""
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return None
    return (st.st_dev, st.st_ino)


def folder_identities(cwd, top=None):
    """The identities of `cwd` resolved and of each folder above it, up to `top` and no
    further (rule 5a): the containment of the lookup's answer, by the folder itself, never
    by the letters a path was typed in."""
    here = os.path.realpath(cwd)
    last = identity(top) if top else None
    seen = set()
    while True:
        own = identity(here)
        seen.add(own)
        up = os.path.dirname(here)
        if up == here or (last is not None and own == last):
            break
        here = up
    seen.discard(None)
    return seen


# rr4 (hq design/28 §3 items 12, 18): where a repo's records are, from commons' one resolver,
# `agentik_records`, beside this package in lib/. Each folder is resolved once a call: `main`
# empties the cache, so a test's second call reads the key again.
RECORDS_KEY = "agentik.records"
Resolution = tuple[Optional[dict], list[str]]
_RESOLVED: ContextVar[Optional[dict[str, Resolution]]] = ContextVar("decisions_resolved", default=None)
WHY = {"unread": "git cannot read it as a path", "many": "it is set more than once",
       "relative": "it is not an absolute path", "missing": "it names no folder",
       "inside": "it lies inside the clone or one of its worktrees",
       "name": "its last name is not the clone's folder name",
       "holder": "the repository holding it declares its own records out"}


def records_reset():
    """End a standalone priming batch, so the next call resolves afresh."""
    _RESOLVED.set(None)


@contextlib.contextmanager
def records_memo():
    """Cache only for this invocation. Nested commands restore their caller's scope."""
    token = _RESOLVED.set({})
    try:
        yield
    finally:
        _RESOLVED.reset(token)


# review 1 C1: the resolver runs in a child of its own session, so GIT_TIMEOUT bounds the whole
# resolve and its git children die with it; the synced module stays as synced.
_CHILD = ("import json, sys\n"
          "sys.path.insert(0, sys.argv[1])\n"
          "import agentik_records as r\n"
          "try:\n"
          "    a = r.resolve(sys.argv[2])\n"
          "except r.NoRepo:\n"
          "    a = None\n"
          "v = r.values(sys.argv[2]) if a and a['state'] == 'broken' else []\n"
          "print(json.dumps({'answer': a, 'values': v}))\n")
_LIB = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _git_above(folder):
    """True where a `.git`, a folder or a file, lies in `folder` or above it."""
    here = folder
    while True:
        if os.path.lexists(os.path.join(here, ".git")):
            return True
        up = os.path.dirname(here)
        if up == here:
            return False
        here = up


def _resolved(key):
    """(the resolver's answer for `key` or None for NoRepo, the key's values) from a bounded
    child; the answer `{"state": "timeout"}` past GIT_TIMEOUT, `{"state": "nogit"}` where git
    cannot answer for a folder a `.git` lies above (review 1 C2), None where none does or no
    git is on PATH: with none, `answer` and `ask` work as d41 and d42 made them, in the clone."""
    if shutil.which("git") is None:
        return None, []
    try:
        code, out = bounded(_child_argv(key), GIT_TIMEOUT, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return {"state": "timeout", "repo": key}, []
    except OSError:
        code, out = None, None
    return _answered(key, code, out)


def _child_argv(key):
    return [sys.executable or "/usr/bin/python3", "-I", "-S", "-c", _CHILD, _LIB, key]


def _answered(key, code, out):
    """What `_resolved` answers for `key` from its child's exit and output (None: it never ran)."""
    try:
        got = json.loads(out) if code == 0 else None
    except ValueError:
        got = None
    answer = got.get("answer") if isinstance(got, dict) else None
    if isinstance(answer, dict) and answer.get("state") in ("own", "out", "unset", "broken"):
        return answer, list(got.get("values") or [])
    if _git_above(key):
        return {"state": "nogit", "repo": key, "records": None, "holder": None,
                "prefix": None}, []
    return None, []


def records_answer(folder):
    """The resolver's `agentik.records/1` object for `folder`, or None where `folder` is in
    no git checkout (read as `own`, today's behaviour); one resolve a folder a call. Besides
    the resolver's four states, `timeout` and `nogit` (see `_resolved`)."""
    return _record(folder)[0]


def _record(folder):
    key = os.path.realpath(folder)
    cache = _RESOLVED.get()
    if cache is None:
        return _resolved(key)
    if key not in cache:
        cache[key] = _resolved(key)
    return cache[key]


def _start(argv, **kwargs):
    """A child started as `bounded_err` starts one, in its own session."""
    return proc.start(argv, **kwargs)


def _collect(child, timeout):
    return proc.collect(child, timeout)[:2]


def _next_resolver(started):
    """Collect completed children first. A resolver emits JSON only at the end.
    Wait for output or the earliest deadline when all are still running."""
    first = next(iter(started))
    deadline = started[first][1] + GIT_TIMEOUT
    if len(started) == 1 or time.monotonic() >= deadline:
        return first
    for key, (child, _) in started.items():
        if child.poll() is not None:
            return key
    # poll needs no extra descriptor, including after a failed start at EMFILE.
    poll = getattr(selectors, "PollSelector", selectors.SelectSelector)
    with poll() as selector:
        for key, (child, _) in started.items():
            for stream in (child.stdout, child.stderr):
                selector.register(stream, selectors.EVENT_READ, key)
        ready = selector.select(max(0, deadline - time.monotonic()))
        return ready[0][0].data if ready else first


def records_prime(folders):
    """bk1 R1: resolve every folder not yet cached at once, caching exactly what `_resolved`
    answers for each; a key never primed resolves as before. Review 1 B1: at most
    PRIME_WIDTH children are uncollected at a time, each under GIT_TIMEOUT from its own
    start (G1); a start that fails caches nothing, so the unprimed path resolves that key,
    and every running child is collected before the next start (G2); every start is inside
    the `finally` that kills and reaps what is left (G3)."""
    cache = _RESOLVED.get()
    if cache is None:
        # Standalone priming explicitly starts a batch, ended by records_reset.
        cache = {}
        _RESOLVED.set(cache)
    if shutil.which("git") is None:
        return
    keys = deque(key for key in dict.fromkeys(map(os.path.realpath, folders))
                 if key not in cache and os.path.isdir(key))
    started, drain = {}, False
    try:
        while keys or started:
            if keys and not drain and len(started) < PRIME_WIDTH:
                key = keys.popleft()
                try:
                    child = _start(_child_argv(key), stdin=subprocess.DEVNULL)
                except OSError:
                    drain = True  # left uncached: records_answer resolves it as unprimed
                else:
                    started[key] = (child, time.monotonic())
                continue
            if not started:
                drain = False
                continue
            key = _next_resolver(started)
            child, begun = started[key]
            left = max(GIT_TIMEOUT - (time.monotonic() - begun), 0)
            if child.poll() is not None:
                left = max(left, 1.0)  # done before the wall: read what it wrote
            try:
                code, out = _collect(child, left)
            except subprocess.TimeoutExpired:
                cache[key] = ({"state": "timeout", "repo": key}, [])
            else:
                cache[key] = _answered(key, code, out)
            del started[key]
    finally:
        for child, _ in started.values():  # an interrupt leaves no child behind
            proc.stop(child)


def records_repo(folder):
    """review 1 C4: (the key a REPO argument is read once by, the folder to read it as). A
    repo whose records are out is keyed by its records folder and read at its git top, so a
    subfolder or a link of it is that repo; any other folder is its own realpath, as today."""
    real = os.path.realpath(folder)
    answer = records_answer(real) if os.path.isdir(real) else None
    if answer is None or answer["state"] != "out":
        return real, real
    top = git_top(real)
    return os.path.realpath(answer["records"]), os.path.realpath(top) if top else real


def show_value(value: str) -> str:
    return "".join(c if c.isprintable() else "\\x%02x" % ord(c) for c in value)


def records_of(folder, verb, write=False):
    """D2: the folder holding the records of `folder`'s repo. `own` (or no checkout) gives
    `folder` back unchanged; `out`, the key's folder; `unset`, None for a read, a Refusal for a
    write; `broken`, a Refusal naming the key, its values and the reason."""
    answer, values = _record(folder)
    if answer is None or answer["state"] == "own":
        return folder
    if answer["state"] == "out":
        return answer["records"]
    if answer["state"] == "timeout":
        raise Refusal("%s: git did not say within %d s where %s keeps its records (the key %s); "
                      "no record read or written" % (verb, GIT_TIMEOUT, answer["repo"], RECORDS_KEY))
    if answer["state"] == "nogit":
        if not write:
            return None
        raise Refusal("%s: git cannot say where %s keeps its records (the key %s); nothing "
                      "written" % (verb, answer["repo"], RECORDS_KEY))
    if answer["state"] == "unset":
        if not write:
            return None
        raise Refusal("%s: this repo keeps its records out of its tree and the key %s is not "
                      "set in its clone; set it with `git config %s <folder>`; nothing written"
                      % (verb, RECORDS_KEY, RECORDS_KEY))
    shown = ", ".join("'%s'" % show_value(v) for v in values) or "none"
    raise Refusal("%s: the key %s (%s) does not resolve: %s (%s); no record read or written"
                  % (verb, RECORDS_KEY, shown, WHY.get(answer["why"], answer["why"]),
                     answer["why"]))


def read_text(path):
    """The text of `path`, or a Refusal naming why it cannot be read."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise Refusal("%s: unreadable: %s" % (path, exc)) from exc


def file_mode(path):
    """The mode `path` has, or the mode a new file gets under the umask."""
    try:
        return os.stat(path).st_mode & 0o7777
    except FileNotFoundError:
        # Let the kernel apply the current umask inside a private directory.
        with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(path))) as folder:
            # The mask can also remove search or write access to the probe directory.
            os.chmod(folder, 0o700)
            with open(os.path.join(folder, "mode"), "xb") as probe:
                return stat.S_IMODE(os.fstat(probe.fileno()).st_mode)


def line_end(raw):
    """The line end of the bytes `raw`: its first line's, CRLF or LF; LF when it has none."""
    index = raw.find(b"\n")
    return "\r\n" if index > 0 and raw[index - 1:index] == b"\r" else "\n"


def keeps_crlf(path):
    """True when a write to `path` keeps CRLF: the file it names exists and its first line
    ends in CRLF, the rule `commit_texts` applies (d32 fold, F1)."""
    try:
        with open(os.path.realpath(path), "rb") as handle:
            return line_end(handle.read()) == "\r\n"
    except OSError:
        return False


def disk_text(path):
    """The text of `path` with its line ends as they are on disk, "" when it is absent."""
    if not os.path.exists(path):
        return ""
    try:
        with open(path, encoding="utf-8", newline="") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise Refusal("%s: unreadable: %s" % (path, exc)) from exc


def on_disk(text, crlf):
    """The bytes `text` takes once written: UTF-8, every line end CRLF when `crlf`."""
    return len((re.sub(r"\r?\n", "\r\n", text) if crlf else text).encode())


# n267: the prefix of `commit_texts`'s temp files; `migrate.temp_prefix` reads it, so the
# two cannot drift apart
TEMP_PREFIX = ".decisions-"


def commit_texts(texts, as_read=False, journal=None, removes=(), on_remove_error=None,
                 on_commit=None):
    """Write every `(path, text)` or none (ADV6-9).

    A path that is a link is written through it: the file it names is replaced
    and the link stays (F5). A file whose first line ends in CRLF gets every
    line end in CRLF; a new file, or one in LF, gets LF (F4). With `as_read`,
    every text is written with its line ends as it holds them, none changed
    (`reply`, in5a review 1 F2: a text read with `disk_text` keeps a file of
    mixed line ends as it was). An entry `(path, text, True)` is written as
    read on its own, inside the same all-or-none step (d48 review 1 F1: a
    frozen ADR marked superseded). Every text goes
    to a temp file beside the file it replaces first; then the temps replace
    their files in order. On any failure the temps go, every file already
    replaced gets its original bytes back (a file that did not exist is
    removed), and the write is refused.

    Row 283: two targets that resolve to one real path are refused before
    anything is written (R5). The previous bytes of each target that exists
    are staged beside it with its mode and fsynced before the first
    replacement (R1); a rollback restores a file by a rename of them and never
    opens a target for writing (R2). A rollback that cannot restore every file
    names in its Refusal each file that holds the new text and where its
    previous bytes lie, in a kept copy (KEPT_PREFIX) that no sweep takes and
    the person removes (R3). With a journal, each file's new bytes are first
    renamed back to the journal's temp name for them; the journal and those
    temps are removed only once the rollback is whole, so where it is not,
    `render --repair` completes the write and every other format-2 write is
    refused until then (R4).

    qa3 R1, R2: with `journal` set (a format-2 write's `<records>/.new.journal`),
    every temp file is written and fsynced, then the journal naming each target,
    temp, sha256 and each path of `removes` with its sha256 is written to its own
    temp, fsynced, renamed into place and its folder fsynced; then the targets
    are replaced, `removes` are removed (an OSError passed to `on_remove_error`),
    and the journal is removed. An exception before the journal is in place
    removes every temp file and re-raises; an OSError during the replacements
    rolls back as before and removes the journal. qa4 step 3: `on_commit()`, where given,
    is called once the journal is in place and its folder fsynced, before the first
    replacement (spec 15.16: the batch code is marked used after the commit marker); where
    it raises, the journal and every temp file are removed and nothing is replaced."""
    targets, originals, modes = [], [], []
    for entry in texts:
        path, text = entry[0], entry[1]
        kept = as_read or (len(entry) > 2 and entry[2])
        real = os.path.realpath(path)
        try:
            with open(real, "rb") as handle:
                original = handle.read()
                mode = stat.S_IMODE(os.fstat(handle.fileno()).st_mode)
        except FileNotFoundError:
            original, mode = None, None
        except OSError as exc:
            raise Refusal("%s: unreadable: %s" % (path, exc))
        if not kept and original is not None and line_end(original) == "\r\n":
            text = re.sub(r"\r?\n", "\r\n", text)
        originals.append(original)
        modes.append(mode)
        targets.append((path, real, text))
    _distinct(targets)
    backups = []
    if journal is None:
        temps, replaced, current = [], [], None
        try:
            for path, real, text in targets:
                current = path
                fd, temp = tempfile.mkstemp(prefix=TEMP_PREFIX, dir=os.path.dirname(real))
                temps.append(temp)
                with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
                    handle.write(text)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.chmod(temp, file_mode(real))
            for (path, real, _text), original, mode in zip(targets, originals, modes):
                current = path  # row 283 R1: the previous bytes, before the first replacement
                backups.append(None if original is None else _staged(real, original, mode))
            for index, ((path, real, _text), temp) in enumerate(zip(targets, temps)):
                current = path
                os.replace(temp, real)
                replaced.append(index)
        except OSError as exc:
            said = "%s: unwritable: %s" % (current, exc)
            _rolled_back(said, targets, temps, replaced, backups)
        _gone(*backups)
        return
    from . import recover
    raw_targets = []
    for path, real, text in targets:
        raw = text.encode("utf-8")
        raw_targets.append((path, real, raw, recover.digest(raw)))
    remove_entries = []
    for rem in removes:
        real_rem = os.path.realpath(rem)
        try:
            with open(real_rem, "rb") as handle:
                rem_data = handle.read()
        except OSError as exc:
            raise Refusal("%s: unreadable: %s" % (rem, exc))
        remove_entries.append((rem, real_rem, recover.digest(rem_data)))
    if not raw_targets and not remove_entries:
        return
    real_journal = os.path.realpath(journal)
    temps, replaced, current, journal_committed = [], [], None, False
    try:
        for path, real, raw, _digest in raw_targets:
            current = path
            fd, temp = tempfile.mkstemp(prefix=TEMP_PREFIX, dir=os.path.dirname(real))
            temps.append(temp)
            with os.fdopen(fd, "wb") as handle:
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temp, file_mode(real))
        for (path, real, _text), original, mode in zip(targets, originals, modes):
            current = path  # row 283 R1: the previous bytes, before the first replacement
            backups.append(None if original is None else _staged(real, original, mode))
        current = real_journal
        file_entries = [(real, temp, digest_hex)
                        for (_path, real, _raw, digest_hex), temp in zip(raw_targets, temps)]
        remove_meta = [(real_rem, rem_sha) for _rem, real_rem, rem_sha in remove_entries]
        jtemp = recover.stage(real_journal, file_entries, remove_meta)
        temps.append(jtemp)
        os.replace(jtemp, real_journal)
        journal_committed = True
        temps.pop()
        recover.fsync_folder(os.path.dirname(real_journal))
        if on_commit is not None:
            try:
                on_commit()
            except BaseException:
                _gone(*(temps + backups + [real_journal]))
                raise
        for index, ((path, real, _raw, _digest), temp) in enumerate(zip(raw_targets, temps)):
            current = path
            os.replace(temp, real)
            replaced.append(index)
    except OSError as exc:
        said = "%s: unwritable: %s" % (current, exc)
        if not journal_committed:
            _rolled_back(said, targets, temps, replaced, backups)
        try:
            _rolled_back(said, targets, temps, replaced, backups, (journal, real_journal))
        except Refusal:
            raise
        except BaseException:
            _gone(*backups)  # a stop: the journal's repair completes the write, as after any
            raise
    except BaseException:
        if journal_committed:
            _gone(*backups)
        else:
            _gone(*(temps + backups))
        raise
    _gone(*backups)
    for rem, real_rem, _rem_sha in remove_entries:
        try:
            os.remove(real_rem)
        except OSError as exc:
            if on_remove_error is not None:
                on_remove_error(rem, exc)
    os.remove(real_journal)


def _gone(*paths):
    """Each of `paths` that is not None removed where it is there; an error passed over."""
    for path in paths:
        if path is None:
            continue
        try:
            os.unlink(path)
        except OSError:
            pass


def _distinct(targets):
    """Row 283 R5: a Refusal, before anything is written, where two targets resolve to one
    real path, by their spelling or a symbolic link. Two names of one file by a hard link
    stay two targets, as before: each is replaced by its own rename, which parts them, and
    restored by its own (an answer writes a CLAUDE.md and its hard-linked AGENTS.md so)."""
    reals = {}
    for path, real, _text in targets:
        other = reals.get(real)
        if other is not None:
            raise Refusal("%s and %s are one file; nothing written" % (other, path))
        reals[real] = path


def _staged(real, data, mode):
    """Row 283 R1: a temp file beside `real` holding `data` with `mode`, fsynced; its path.
    Where a step fails, the file is removed and the error raised."""
    fd, temp = tempfile.mkstemp(prefix=TEMP_PREFIX, dir=os.path.dirname(real))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fchmod(handle.fileno(), mode)
            os.fsync(handle.fileno())
    except BaseException:
        _gone(temp)
        raise
    return temp


KEPT_PREFIX = ".previous-"  # row 283 R3: a kept copy; `recover.sweep` takes TEMP_PREFIX alone


def _kept(real, backup):
    """Row 283 R3: the staged previous bytes of `real` given a name beside it that no sweep
    takes, by a link made where no file is and the temp name then removed; the path they lie
    at, the temp's where no such name can be made."""
    folder, name = os.path.split(real)
    for _attempt in range(16):
        kept = os.path.join(folder, "%s%s-%s" % (KEPT_PREFIX, name, os.urandom(4).hex()))
        try:
            os.link(backup, kept)
        except FileExistsError:
            continue
        except OSError:
            if os.path.lexists(kept):
                continue
            try:
                os.rename(backup, kept)  # a system without hard links: no file is at `kept`
            except OSError:
                return backup
            return kept
        _gone(backup)
        return kept
    return backup


def _rolled_back(said, targets, temps, replaced, backups, journaled=None):
    """Row 283 R2 to R4: each replaced target, the last first, restored by a rename of its
    staged previous bytes, or removed where it did not exist; no target is opened for
    writing. With `journaled`, (the journal as given, its real path), each target is first
    renamed back to the journal's temp name for its new bytes, so the journal can complete
    the write whatever the rollback leaves (a link there would be one file with the target,
    which the repair refuses); where the restoring rename then fails, the new bytes are
    renamed back onto the target. Whole: the journal and every temp file removed, and `said`
    raised. Else a Refusal names each file that holds the new text and where its previous
    text lies, and with a journal says that the journal stays."""
    left, missing = [], []
    for index in reversed(replaced):
        _path, real, _text = targets[index]
        backup = backups[index]
        if journaled is None:
            try:
                if backup is None:
                    os.unlink(real)
                else:
                    os.replace(backup, real)
                    backups[index] = None
            except OSError:
                left.append(index)
            continue
        try:
            os.replace(real, temps[index])
        except OSError:
            left.append(index)
            continue
        if backup is None:
            continue
        try:
            os.replace(backup, real)
            backups[index] = None
        except OSError:
            try:
                os.replace(temps[index], real)
            except OSError:
                missing.append(index)
            else:
                left.append(index)
    if not left and not missing:
        if journaled is not None:
            try:
                os.unlink(journaled[1])
            except FileNotFoundError:
                pass
            except OSError as exc:
                raise Refusal("%s; every file holds its previous text, but the journal %s "
                              "cannot be removed (%s): `%s` would complete the write; remove "
                              "it by hand to keep the previous text"
                              % (said, journaled[0], exc.strerror or exc, _repair())) from None
        _gone(*(temps + backups))
        raise Refusal(said)
    held, any_kept = [], False
    for index in sorted(left + missing):
        path, real, _text = targets[index]
        if backups[index] is None:
            held.append("%s holds the new text, it did not exist before" % path)
            continue
        any_kept = True
        kept = _kept(real, backups[index])
        backups[index] = None
        kept += " (a temp name: copy it before a repair)" \
            if os.path.basename(kept).startswith(TEMP_PREFIX) else ""
        if index in missing:
            held.append("%s is missing, its new text is in %s and its previous text in %s"
                        % (path, temps[index], kept))
        else:
            held.append("%s holds the new text, its previous text is in %s" % (path, kept))
    _gone(*backups)
    tail = ""
    if journaled is None:
        _gone(*temps)
    elif missing:
        # fix 1 R6: every verb, `render --repair` too, refuses while the ledger is missing, so
        # its new text is copied into place first; the repair then finds that file done
        copies = " and ".join("`cp -p %s %s`" % (shlex.quote(temps[index]),
                                                 shlex.quote(targets[index][1]))
                              for index in sorted(missing))
        tail = ("; %s names the write: put each missing file back from its new text first, "
                "by %s, then `%s` completes the write, and every other write is refused until "
                "then" % (journaled[0], copies, _repair()))
    else:
        tail = ("; %s names the write, `%s` completes it, and every other write is refused "
                "until then" % (journaled[0], _repair()))
    kept = "; remove each kept copy by hand once it is not needed" if any_kept else ""
    raise PartWritten("%s; the rollback failed part-way: %s%s%s"
                      % (said, "; ".join(held), kept, tail))  # fix 1 R5: where one is kept


def _repair():
    from . import recover
    return recover.REPAIR

def write_text(path, text):
    """Replace `path` with `text` in one rename, keeping its mode, its line end and a link."""
    commit_texts([(path, text)])


def running(pid):
    """False only when no process `pid` exists; a pid we may not signal is alive."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def flocked(fd):
    """True when this descriptor now holds the flock (non-blocking)."""
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def own_inode(fd, path):
    """True while `path` still names the file open on `fd` (not unlinked, not replaced)."""
    try:
        return os.fstat(fd).st_ino == os.stat(path).st_ino
    except OSError:
        return False


def holder(path):
    """The pid written in the lock at `path`, or None."""
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read().strip()
    except (OSError, UnicodeDecodeError):
        return None
    return int(text) if text.isdigit() and int(text) > 0 else None


@contextlib.contextmanager
def held(path, wait, err):
    """The lock file `path` under an `fcntl.flock`, removed on exit (ADV6-8, ADV11-4).

    The flock is the truth: the kernel drops a dead holder's, so two takeovers
    cannot both hold. Once locked, the path must still name the locked inode
    (the previous holder may have removed it), else the open is retried. A live
    holder is waited on up to `wait` seconds, then refused naming the file, its
    pid and its age; a dead holder's pid gets one line on `err`. On exit the
    path is removed only while it is still this holder's inode."""
    name = os.path.basename(path)
    deadline = time.monotonic() + wait
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o644)
        except OSError as exc:
            raise Refusal("%s: unwritable: %s" % (path, exc)) from exc
        if flocked(fd):
            if own_inode(fd, path):
                break
            os.close(fd)
            continue
        os.close(fd)
        if time.monotonic() >= deadline:
            try:
                age = "%.1fs" % (time.time() - os.stat(path).st_mtime)
            except OSError:
                age = "unknown"
            raise Refusal("%s is held by pid %s, age %s; waited %.1fs"
                          % (name, holder(path) or "unknown", age, wait))
        time.sleep(0.05)
    try:
        pid = holder(path)
        if pid is not None and not running(pid):
            err.write("decisions: took over %s from dead pid %d\n" % (name, pid))
        os.ftruncate(fd, 0)
        os.write(fd, ("%d\n" % os.getpid()).encode("ascii"))
        yield
    finally:
        try:
            if own_inode(fd, path):
                os.unlink(path)
        except OSError:
            pass
        os.close(fd)
