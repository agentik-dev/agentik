#!/usr/bin/python3
"""The API lane's check runner: one named command at a time, inside the sandbox, capped (row al21).

`run(commands, ...)` runs a writing job's check commands in a helper's worktree and returns one
record a command, `{argv, exit, seconds, cut, tail, log, swept}`; the list stops at the first command
that exits other than 0 or is cut. Every refusal of the call's inputs is raised before anything runs, as
`CheckError`: `check.command` (an empty argv, an argument that is no string, a relative `argv[0]`
that holds a slash, a miss on the lane's `PATH`, a file that is no executable regular file, a
command whose folder the wall cannot guard, an argument the file system's encoding cannot encode or
of more than `WORD_MAX` bytes, a command whose argv and variables pass the system's `ARG_MAX`),
`check.env` (a name that is not `[A-Za-z_][A-Za-z0-9_]*`, a value that is no string, holds a NUL,
cannot be encoded or is more than `WORD_MAX` bytes) and `check.folder` (the job's `dirs` is no
list of strings; the worktree or the run's folder is not an absolute path in its `normpath` spelling; the worktree, the run's folder or its
log folder is a link or no real folder, read by `lstat` as given before any real path is taken; the
run's folder is in the worktree, or the worktree in `<run>/check` or `<run>/log`; the check's
folder is there at round 1, or is no real folder at a later round). After a command has run,
`check.run` raises nothing but `CheckError`: `check.folder` or `check.command` with `command`, the
number of the command that was not started (review 2's B2). Before each command the worktree, as
given and as its real path, `<run>/check` and `<run>/log` are read again and the worktree must be
enterable, since a check may rename the worktree and `<run>/check`, put a link in their place, or
chmod the worktree; an `OSError` or `ValueError` from building the wall or starting the process is
`check.folder` where the worktree's state caused it (it cannot be entered, a `.git` link the wall
cannot name) and `check.command` otherwise. A command that cannot be started is refused, never
given a record of its own.

The resolution, outside the sandbox: an absolute `argv[0]` is taken by its real path; a bare name
is searched on the lane's own `PATH`, absolute entries only. The process is `nice -n 10` (by
absolute path), then `wall.wrap(..., net="none")` of a lane-written argv with no `env` word: the
launcher's interpreter with a fixed `-c` body that takes the variables as words, sets them, and
`exec`s the resolved argv; where the `exec` fails the body prints one line and exits 127 (not
found) or 126 (found, not runnable). Its `cwd` is the worktree, its `read` the job's `dirs` and the
command's folder, its `write` the worktree, `<run>/check` and the caller's `write` list (empty
by default), its standard input `/dev/null`, and the `Popen` gets `PATH` alone, never the lane's
environment, so the sandbox's wrapper holds no secret. Inside, the variables are `PATH`, `HOME`,
`TMPDIR`, `XDG_CACHE_HOME`, `GOCACHE`, `PYTHONPYCACHEPREFIX` (each a folder under `<run>/check`;
no `GOTMPDIR`, so Go's own temp folder is `TMPDIR`'s), `LANG=C.UTF-8`, then the caller's.

The folders (the refuter's B1): `<run>/check` holds only what the check owns; the lane makes it
and its folders once, mode 0700, at round 1 before the first command, and after that never makes,
chmods or opens a path under it. The lane's logs are in `<run>/log/`, which no sandbox writes;
each is written by a new name and one rename.

The caps: past `wall_sec` on the monotonic clock the lane sends TERM to the command's process
group, then KILL after the shard's grace (`cut` `wall`); a thread samples once a second the
resident memory of the command's process tree (`/proc` on Linux, `ps` elsewhere) and ends it past
`memory_mb` (`cut` `memory`), a sampled cap against an accident and no kernel limit; a caller's
`stop` ends it (`cut` `stopped`), and one set before its start starts none (the same record, no
log; n256). Every end, a command's own exit included, ends what is left of
its process group. On Linux the wrapper's end ends its whole process namespace. On macOS, where
the call is to the platform's own wall, each command's profile carries a tag (row mc2): a fresh
file `<run>/check-tag/<token>` it alone may read, beside an `other` it may not, both written by
the lane before the command starts, and its signals and process reads stay in its own sandbox.
After the group's end `sweep` finds by `sandbox_check` every process of that sandbox, whatever
its group, session or parent, stops each, scans again until `SWEEP_QUIET_SCANS` scans in a row
have found nothing new (at most `SWEEP_SCANS` scans), checks each match once more (one that fails gets SIGCONT) and
kills the rest. The record's `swept` is the count it ended, the count already ended where the
recheck fails; `null` where no sweep ran (Linux, a stand-in wall) or it could not run, a planted
tag folder included. A check is never refused for it. Unclaimed: a chain that forks and exits
faster than a scan can outlive the sweep; the later scans meet it often, not always (n301: 7 of
10 runs at a load near 120, the base 1 of 4).

The output: stdout and stderr merged and read to their end, whatever the size. The first
megabyte is kept for the log `<run>/log/round-<k>-<n>.log` (n357: a tool call's command then has
it renamed `round-<k>-call-<n>.log`, n its place in the call, by `verify._log_as`; where that
rename fails it keeps the runner's name), the last 16 KB or 200 lines, the smaller, for the
record's `tail`, cut on a byte bound and decoded as UTF-8 with replacement.
The lane's key scan (`classify.holds_secret`, with the key where the caller gives it) reads the
whole stream as it is read, decoded with replacement, behind a carry across reads one character
shorter than the longest pattern, so a key across the log's cut, in the middle of a long output or
across two reads is seen; the kept head and tail are scanned again before either is written or
returned. On a hit the record reads `cut` `leak`, with no tail and no log.
"""

import atexit
import json
import os
import platform
import pwd
import re
import secrets
import select
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time

from apilane.fs import launch_python, write_all

CUTS = ("wall", "memory", "stopped", "leak")
# The check's own folders under `<run>/check`, and the variable each is.
FOLDERS = (("HOME", "home"), ("TMPDIR", "tmp"), ("XDG_CACHE_HOME", "cache"),
           ("GOCACHE", "go-build"), ("PYTHONPYCACHEPREFIX", "pycache"))
CHECK = "check"
LOG = "log"
TAG = "check-tag"
OTHER = "other"
GROUP = "check-group.json"  # n210: the running command's group, for a start after the lane's kill
RECORD_MAX = 64 * 1024   # n401: the longest group record read; a real one is about 70 B
START_KEEP_SEC = 86400   # n397: a dead start's folder whose group is not known is kept this long
SWEEP_SCANS = 10
SWEEP_QUIET_SCANS = 3   # n301: the sweep ends after this many scans in a row found nothing new
_LIBSYSTEM = "/usr/lib/libSystem.B.dylib"
_SANDBOX_FILTER_PATH = 1
LOG_CAP = 1 << 20
TAIL_BYTES = 16 << 10
TAIL_LINES = 200
SAMPLE_SEC = 1.0
NICE = next((p for p in ("/usr/bin/nice", "/bin/nice") if os.access(p, os.X_OK)), "/usr/bin/nice")
NICENESS = "10"
PS = next((p for p in ("/bin/ps", "/usr/bin/ps") if os.access(p, os.X_OK)), "/bin/ps")
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
LANG = "C.UTF-8"
# The body the interpreter runs inside the sandbox, as `<python> -I -S -B -c BODY <n> <name>
# <value>... <argv>...`: no `env` word, so a path holding `=` is a path (the refuter's N11).
BODY = ("import os,sys\n"
        "a=sys.argv[1:];n=int(a[0]);e={}\n"
        "for i in range(n):e[a[1+2*i]]=a[2+2*i]\n"
        "c=a[1+2*n:]\n"
        "try:os.execve(c[0],c,e)\n"
        "except OSError as x:\n"
        " sys.stderr.write('check: %s: %s\\n'%(c[0],x.strerror or x));sys.stderr.flush()\n"
        " os._exit(127 if x.errno in (2,20) else 126)\n")
_READ = 1 << 16
# The kernel's bounds on an `exec` (review 1's B3), held before anything runs: one word is under
# Linux's `MAX_ARG_STRLEN` (32 pages, its NUL counted) on every platform, so a job that passes
# here passes there; the whole argv, a pointer and a NUL a word, and the environment, under the
# platform's `ARG_MAX` less a page for what the kernel and the wrapper add.
WORD_MAX = 32 * 4096 - 1


def _arg_max():
    try:
        n = os.sysconf("SC_ARG_MAX")
    except (AttributeError, ValueError, OSError):
        n = -1
    return n if n > 0 else 1 << 18


ARG_ROOM = _arg_max() - 4096
# The wall's words, which only the run can build (they name the worktree it has not made yet): the
# plan holds back this much and four times each read folder's bytes (review 2 note 2).
WALL_ROOM = 8192


def exec_bytes(argv, *, words, python, entries, wall=None, reads=()):
    """The bytes `exec` gets for one command, counted one way at the plan and at the run (al21b
    review 2 note 2): the lane's own variable (`PATH`), `nice` and its words, the wall's words,
    the interpreter, `BODY`, the variables' `words` and the argv, a pointer and a NUL a word.
    `wall` is the wrapped list the run builds; at the plan, with none, `WALL_ROOM` and each of
    `reads` four times stand for the wall's words."""
    env = {"PATH": ":".join(entries) or "/usr/bin:/bin"}
    size = sum(len(os.fsencode(k)) + len(os.fsencode(v)) + 2 + 8 for k, v in env.items())
    if wall is None:
        wall = inner_argv(argv, words, python)
        size += WALL_ROOM + sum(4 * (len(os.fsencode(d)) + 16) for d in reads)
    return size + sum(len(os.fsencode(w)) + 1 + 8 for w in [NICE, "-n", NICENESS] + list(wall))


def inner_argv(argv, words, python):
    """What the wall runs: the interpreter, `BODY`, the variables' count and words, the argv."""
    return [python, "-I", "-S", "-B", "-c", BODY, str(len(words) // 2)] + list(words) + list(argv)


def _encoded(word):
    """`word` as the bytes `exec` gets, or None where the file system's encoding cannot encode
    it (a lone surrogate JSON can carry)."""
    try:
        return os.fsencode(word)
    except UnicodeError:
        return None


class CheckError(Exception):
    """An error a user may see: `code` and `fields`; `str()` is the code."""

    def __init__(self, code, **fields):
        super().__init__(code)
        self.code = code
        self.fields = fields

    def __str__(self):
        return self.code


# -- the plan, before anything runs ------------------------------------------------------------

def refusal_text(e):
    """A refusal as a person reads it: one raised after a command ran (N1) says which, by number
    and argv, and what ran before it."""
    from apilane import messages
    code = getattr(e, "code", "check.command")
    fields = dict(getattr(e, "fields", None) or {})
    if "number" in fields:
        return messages.say(code + ".ran", **fields)
    return messages.say(code, **fields)


def lane_path(path=None):
    """The lane's own `PATH`, its absolute entries alone, each once, in order."""
    raw = os.environ.get("PATH", "") if path is None else path
    out = []
    for entry in raw.split(os.pathsep):
        if entry and os.path.isabs(entry) and entry not in out:
            out.append(entry)
    return out


def shown_command(argv):
    try:
        return " ".join(str(a) for a in argv)
    except TypeError:
        return repr(argv)


def _runnable(real):
    try:
        st = os.stat(real)
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and os.access(real, os.X_OK)


def resolve(argv, path, home):
    """`argv` with its first word resolved, and the folder that joins `read`; `check.command`."""
    if not isinstance(argv, (list, tuple)):
        raise CheckError("check.command", command=repr(argv)[:200],
                         why="a command that is no list of words")
    if not argv:
        raise CheckError("check.command", command="[]", why="an empty command")
    for a in argv:
        if not isinstance(a, str):
            raise CheckError("check.command", command=shown_command(argv),
                             why="an argument that is no string")
        if "\0" in a:
            raise CheckError("check.command", command=shown_command(argv),
                             why="an argument that holds a NUL")
        raw = _encoded(a)
        if raw is None:
            raise CheckError("check.command", command=shown_command(argv),
                             why="an argument the file system's encoding cannot encode")
        if len(raw) > WORD_MAX:
            raise CheckError("check.command", command=shown_command(argv)[:200],
                             why="an argument of more than %d bytes" % WORD_MAX)
    first = argv[0]
    if not first:
        raise CheckError("check.command", command=shown_command(argv), why="an empty first word")
    if os.path.isabs(first):
        real = os.path.realpath(first)
        if not _runnable(real):
            raise CheckError("check.command", command=shown_command(argv),
                             why="not an executable regular file")
    elif "/" in first:
        raise CheckError("check.command", command=shown_command(argv),
                         why="a relative path; name an absolute path or a bare name")
    else:
        real = None
        for entry in path:
            cand = os.path.join(entry, first)
            if _runnable(cand):
                real = os.path.realpath(cand)
                break
        if real is None:
            raise CheckError("check.command", command=shown_command(argv),
                             why="not found on the lane's PATH")
    from apilane import wall
    try:
        folder = wall.check_dirs([os.path.dirname(real)], home=home)[0]
    except wall.WallError as e:
        raise CheckError("check.command", command=shown_command(argv),
                         why="its folder %s" % (e.fields.get("why") or e.code))
    return [real] + list(argv[1:]), folder


def pairs(env):
    """The caller's variables as (name, value) pairs, in order; `check.env`."""
    items = list(env.items()) if isinstance(env, dict) else list(env or ())
    out = []
    for item in items:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise CheckError("check.env", name=repr(item), why="not a name and a value")
        name, value = item
        if not isinstance(name, str) or not NAME.match(name):
            raise CheckError("check.env", name=str(name), why="not a name [A-Za-z_][A-Za-z0-9_]*")
        if not isinstance(value, str) or "\0" in value:
            raise CheckError("check.env", name=name, why="a value that is no string or holds a NUL")
        raw = _encoded(value)
        if raw is None:
            raise CheckError("check.env", name=name,
                             why="a value the file system's encoding cannot encode")
        if len(raw) > WORD_MAX:
            raise CheckError("check.env", name=name, why="a value of more than %d bytes" % WORD_MAX)
        out.append((name, value))
    return out


def variables(check_dir, path, extra=()):
    """The variables inside: PATH, the folders, LANG, then the caller's pairs."""
    out = [("PATH", ":".join(path))]
    out += [(name, os.path.join(check_dir, leaf)) for name, leaf in FOLDERS]
    out.append(("LANG", LANG))
    return out + list(extra)


def _make_folders(check_dir):
    """`<run>/check` and its folders, new, mode 0700; `check.folder` where it is there."""
    try:
        os.mkdir(check_dir, 0o700)
    except FileExistsError:
        raise CheckError("check.folder", path=check_dir, why="there before the first round")
    except OSError as e:
        raise CheckError("check.folder", path=check_dir, why=e.strerror or str(e))
    os.chmod(check_dir, 0o700)
    for _name, leaf in FOLDERS:
        p = os.path.join(check_dir, leaf)
        os.mkdir(p, 0o700)
        os.chmod(p, 0o700)


def _real_folder(path, why):
    """`path` is a real folder of this account, read by `lstat`, never followed."""
    try:
        st = os.lstat(path)
    except OSError:
        raise CheckError("check.folder", path=path, why=why + ", and it is gone")
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise CheckError("check.folder", path=path, why=why + ", and it is no real folder")


def _spelled(path, why):
    """`path` is absolute and its own `normpath`: no trailing separator, no `.` or `..` part, no
    doubled separator (review 2's B1: `<link>/` or `<link>/.` makes `lstat` follow the link);
    `check.folder`."""
    if not isinstance(path, str) or not os.path.isabs(path) or path.startswith("//") \
            or os.path.normpath(path) != path:
        raise CheckError("check.folder", path=path if isinstance(path, str) else repr(path),
                         why=why + ", which is not an absolute path in its normal spelling")


def _folder(given, why):
    """The real path of `given`, a real folder read by `lstat` as given, before its real path is
    taken, and then as that real path (review 1's B1)."""
    _real_folder(given, why)
    real = os.path.realpath(given)
    _real_folder(real, why)
    return real


def _within(path, folder):
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def _folders_hold(given, worktree, check_dir, log_dir, n):
    """Before command `n`: the worktree, as given and as its real path, the check's folder and
    the log folder are still real folders, so a command that swapped one for a link gets the
    next refused, never run in the link's target."""
    try:
        _real_folder(given, "the worktree")
        if os.path.realpath(given) != worktree:
            raise CheckError("check.folder", path=given, why="the worktree, and its real path moved")
        _real_folder(worktree, "the worktree")
        if not os.access(worktree, os.X_OK):
            raise CheckError("check.folder", path=given, why="the worktree cannot be entered")
        _real_folder(check_dir, "the check's folder")
        _real_folder(log_dir, "the log folder")
    except CheckError as e:
        e.fields["command"] = n
        raise


# -- one command ----------------------------------------------------------------------------------

class _Sink:
    """The output's first megabyte and last 16 KB, and its size; the key scan over the whole
    stream as it is read (review 1's B2).

    The stream is decoded as UTF-8 with replacement by an incremental decoder, so a character
    split between two reads is decoded whole, and each read's text is scanned by
    `classify.holds_secret` behind a carry of the last `keep` characters of the text before it.
    `keep` is one less than the longest text a pattern can match: the caller's key, or the
    longest of several (`key in text`, its own length) and the age key's prefix (`AGE_PREFIX in text.upper()`, at most its
    own length of characters, since `upper` never turns one character into none). A match that
    ends in a read then starts in the carry or the read, so no match falls between two reads,
    and the stream is never held whole. On a hit the sink keeps nothing more and drops what it
    kept."""

    def __init__(self, key=None):
        import codecs
        from apilane import classify
        self.head = bytearray()
        self.tail = bytearray()
        self.size = 0
        self.key = key or None
        self.keep = max(map(len, classify.values(key) + (classify.AGE_PREFIX,))) - 1
        self.carry = ""
        self.leaked = False
        self._holds = classify.holds_secret
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")

    def _scan(self, data, final=False):
        if self.leaked:
            return
        text = self.carry + self._decoder.decode(data, final)
        if self._holds(text, self.key):
            self.leaked = True
            self.carry = ""
            self.head = bytearray()
            self.tail = bytearray()
            return
        self.carry = text[len(text) - self.keep:] if len(text) > self.keep else text

    def finish(self):
        """The decoder's last bytes, scanned."""
        self._scan(b"", final=True)

    def add(self, data):
        self.size += len(data)
        self._scan(data)
        if self.leaked:
            return
        room = LOG_CAP - len(self.head)
        if room > 0:
            self.head += data[:room]
        self.tail += data
        if len(self.tail) > TAIL_BYTES:
            del self.tail[:len(self.tail) - TAIL_BYTES]


def _drain(fd, sink, quit_):
    """Read `fd` to its end; stop early only where `quit_` is set (a process outside the group
    holds the pipe)."""
    while not quit_.is_set():
        try:
            ready, _, _ = select.select([fd], [], [], 0.2)
        except (OSError, ValueError):
            return
        if not ready:
            continue
        try:
            data = os.read(fd, _READ)
        except OSError:
            return
        if not data:
            return
        sink.add(data)


def last_lines(data, n=TAIL_LINES):
    """The last `n` lines of `data`, a final newline not counted as a line."""
    end = len(data) - 1 if data.endswith(b"\n") else len(data)
    pos = end
    for _ in range(n):
        pos = data.rfind(b"\n", 0, pos)
        if pos < 0:
            return bytes(data)
    return bytes(data[pos + 1:])


def tail_text(data):
    """The record's tail: the last 16 KB or 200 lines, the smaller, decoded with replacement; a
    character the byte cut split is dropped, not shown as a replacement."""
    data = last_lines(bytes(data[-TAIL_BYTES:]))
    if len(data) == TAIL_BYTES:
        i = 0
        while i < 3 and i < len(data) and 0x80 <= data[i] <= 0xBF:
            i += 1
        data = data[i:]
    return data.decode("utf-8", "replace")


def _group_alive(pg):
    try:
        os.killpg(pg, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return False   # macOS answers EPERM for a group of zombies alone
    return True


def end_group(pg, proc, grace):
    """TERM to the group, then KILL after `grace` where any of it is left; reaps `proc`."""
    try:
        os.killpg(pg, signal.SIGTERM)
    except OSError:
        pass
    end = time.monotonic() + grace
    while time.monotonic() < end:
        proc.poll()
        if not _group_alive(pg):
            break
        time.sleep(0.05)
    else:
        try:
            os.killpg(pg, signal.SIGKILL)
        except OSError:
            pass
    try:
        proc.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        try:
            os.kill(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        proc.wait()


def _proc_tree_kb(root, pg):
    """The resident memory, in KB, of `root`'s descendants and `pg`'s members, from `/proc`."""
    page_kb = os.sysconf("SC_PAGE_SIZE") // 1024
    rows = {}
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open("/proc/%s/stat" % name, "rb") as fh:
                fields = fh.read().rsplit(b")", 1)[1].split()
            with open("/proc/%s/statm" % name, "rb") as fh:
                rss = int(fh.read().split()[1]) * page_kb
        except (OSError, IndexError, ValueError):
            continue
        rows[int(name)] = (int(fields[1]), int(fields[2]), rss)
    return _sum_tree(rows, root, pg)


def _ps_tree_kb(root, pg):
    """The same from `ps`, by its absolute path."""
    try:
        done = subprocess.run([PS, "-A", "-o", "pid=,ppid=,pgid=,rss="], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              env={"PATH": "/bin:/usr/bin", "LC_ALL": "C"}, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return 0
    rows = {}
    for line in done.stdout.decode("ascii", "replace").splitlines():
        w = line.split()
        if len(w) == 4 and all(x.isdigit() for x in w):
            rows[int(w[0])] = (int(w[1]), int(w[2]), int(w[3]))
    return _sum_tree(rows, root, pg)


def _sum_tree(rows, root, pg):
    """Sum the resident KB of `root`, its descendants and the members of group `pg`."""
    kids = {}
    for pid, (ppid, _g, _r) in rows.items():
        kids.setdefault(ppid, []).append(pid)
    seen, todo = set(), [root] + [p for p, (_pp, g, _r) in rows.items() if g == pg]
    while todo:
        p = todo.pop()
        if p in seen:
            continue
        seen.add(p)
        todo += kids.get(p, [])
    return sum(rows[p][2] for p in seen if p in rows)


def tree_kb(root, pg):
    if sys.platform.startswith("linux") and os.path.isdir("/proc/self"):
        return _proc_tree_kb(root, pg)
    return _ps_tree_kb(root, pg)


def _sample(proc, pg, limit_kb, over, done, every):
    while not done.wait(every):
        if proc.poll() is not None:
            return
        if tree_kb(proc.pid, pg) > limit_kb:
            over.set()
            return


def read_regular(path, cap):
    """The bytes of a regular file a sandbox may have written, at most `cap`, else None: opened
    `O_NOFOLLOW|O_NONBLOCK`, so a link or a FIFO is never followed nor waited on, then `fstat`."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > cap:
            return None
        return os.read(fd, cap + 1)[:cap]
    except OSError:
        return None
    finally:
        os.close(fd)


def _write_log(path, data):
    """`data` to `path` by a new name and one rename, mode 0600; never through a link."""
    tmp = "%s.tmp.%d.%d" % (path, os.getpid(), threading.get_ident())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        try:
            write_all(fd, data)
        finally:
            os.close(fd)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


# -- the sweep, on macOS (row mc2) -----------------------------------------------------------------

def _says_for(fn, machine):
    """`says(pid, path)` over libsystem's `sandbox_check` for `machine`: 0 where the process of
    `pid` may read `path`, 1 where its sandbox denies it; None for a machine that is neither arm64
    nor x86_64. On arm64 the variadic path goes on the stack, so five fillers take x3 to x7; on
    x86_64 it is the fourth argument."""
    import ctypes
    if machine == "arm64":
        fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int] + [ctypes.c_long] * 5 \
            + [ctypes.c_char_p]
        pad = (0,) * 5
    elif machine == "x86_64":
        fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p]
        pad = ()
    else:
        return None
    fn.restype = ctypes.c_int

    def says(pid, path):
        return fn(pid, b"file-read-data", _SANDBOX_FILTER_PATH, *pad, os.fsencode(path))
    return says


def _says_default():
    """`sandbox_check` for this machine, or None where it cannot be called."""
    if sys.platform != "darwin":
        return None
    import ctypes
    try:
        return _says_for(ctypes.CDLL(_LIBSYSTEM, use_errno=True)["sandbox_check"],
                         platform.machine())
    except (OSError, AttributeError):
        return None


def _pids_default():
    """Every pid of the system, by `proc_listallpids`."""
    import ctypes
    fn = ctypes.CDLL(_LIBSYSTEM, use_errno=True)["proc_listallpids"]
    fn.argtypes = [ctypes.c_void_p, ctypes.c_int]
    fn.restype = ctypes.c_int
    n = fn(None, 0)
    if n <= 0:
        return []
    buf = (ctypes.c_int * (n + 64))()
    n = fn(buf, ctypes.sizeof(buf))
    return [buf[i] for i in range(max(0, min(n, len(buf)))) if buf[i] > 0]


def sweep(tag, *, says=None, pids=None, kill=os.kill):
    """End every process whose sandbox reads `tag` and not the `other` beside it; the count
    ended, or None where the sweep cannot run (no call, a failed self-test of the lane's own pid,
    a scan of fewer than one pid, a fault), after a SIGCONT to what it stopped. It scans until no
    `SWEEP_QUIET_SCANS` scans in a row have found nothing new, at most `SWEEP_SCANS` (n301); a
    fault in the recheck sends SIGCONT to what is left and returns the count already ended."""
    other = os.path.join(os.path.dirname(tag), OTHER)
    held, ended = [], None
    try:
        says = says or _says_default()
        if says is None:
            return None
        listing = pids or _pids_default
        me = os.getpid()
        if says(me, tag) != 0 or says(me, other) != 0:
            return None     # the lane's own process reads both where the call answers as measured

        def ours(pid):
            return says(pid, tag) == 0 and says(pid, other) == 1

        quiet = 0
        for _scan in range(SWEEP_SCANS):
            listed = listing()
            if len(listed) < 1:
                raise LookupError("a scan of no pid")
            new = [p for p in listed if p > 1 and p != me and p not in held and ours(p)]
            for p in new:
                try:
                    kill(p, signal.SIGSTOP)
                    held.append(p)
                except OSError:
                    pass
            quiet = 0 if new else quiet + 1
            if quiet >= SWEEP_QUIET_SCANS:
                break
        ended = 0
        while held:
            p = held[0]
            try:
                if ours(p):
                    kill(p, signal.SIGKILL)
                    ended += 1
                else:
                    kill(p, signal.SIGCONT)     # N4: a pid reused since its scan goes on
            except OSError:
                pass
            held.pop(0)
        return ended
    except Exception:   # noqa: BLE001 -- a sweep that cannot finish ends nothing it stopped
        for p in held:
            try:
                kill(p, signal.SIGCONT)
            except OSError:
                pass
        return ended


def _new_file(path):
    # tw51 review 1 F1: O_NONBLOCK, so a FIFO at `path` refuses (ENXIO) rather than waits
    os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
                     | getattr(os, "O_CLOEXEC", 0), 0o600))


def group_at(run_dir):
    """n361: where the record of `run_dir`'s running check is kept: beside the run's folder, in
    the folder that holds it, which a helper's turn never writes (it writes its run folder)."""
    return os.path.join(os.path.dirname(run_dir), ".%s.%s" % (os.path.basename(run_dir), GROUP))


def _record(pg, wall_sec, at, by):
    """n210: the record of the command's group: its pid; `at` and `by`, the clock read before its
    start and after it (n369)."""
    return json.dumps({"pid": pg, "at": round(at, 3), "by": round(by, 3),
                       "wall_sec": wall_sec}).encode()


def _mark(path, data):
    """n210: the record `data` at `path`, where a start after the lane's kill reads it
    (`runs.left_checks`); True where written. No process is started for it."""
    try:
        _write_log(path, data)
    except OSError:
        return False
    return True


def _same(path, data):
    # n421: an empty `data` matches only an empty regular file, never an empty FIFO
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            if not data and not stat.S_ISREG(os.fstat(fd).st_mode):
                return False
            return os.read(fd, len(data) + 1) == data
        finally:
            os.close(fd)
    except OSError:
        return False


def _unmark(path, data):
    """n365: remove the record at `path` only where it is still the one this check wrote. n379:
    it is taken to a private name by one rename and read again there, so a record another writer
    renames in after the first read is never removed: one not this check's goes back. n407: back
    by a link, only where no record was written meanwhile; else it stays aside (n409 sweeps it)."""
    if not _same(path, data):
        return
    aside = "%s.unmark.%d.%d" % (path, os.getpid(), threading.get_ident())
    try:
        os.rename(path, aside)
    except OSError:
        return
    try:
        if not _same(aside, data):
            os.link(aside, path, follow_symlinks=False)
        os.unlink(aside)
    except OSError:
        pass


def _one(argv, *, cmd, worktree, log_path, wall_sec, memory_mb, key, stop, grace, sample_sec,
         popen_env, tag=None, group=None):
    from apilane import classify
    t0, at = time.monotonic(), time.time()
    # n378: what needs no process is made before its start, so no raise falls between the
    # start and the `try` that ends its group
    sink, quit_, done, over = _Sink(key), threading.Event(), threading.Event(), threading.Event()
    reader = sampler = cut = None
    deadline = t0 + float(wall_sec)
    # n400: an empty record until the group's replaces it, so the start's sweep keeps the folder
    # of a start killed between the two (`_group_runs`)
    held = None
    try:
        if group is not None:
            _new_file(group)
            held = b""
    except OSError:
        pass
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, cwd=worktree, env=popen_env,
                                start_new_session=True, close_fds=True)
    except (OSError, ValueError) as e:
        # nothing started: the worktree's state, or the command's (review 2's B2)
        if held is not None:
            _unmark(group, held)
        if getattr(e, "filename", None) == worktree:
            raise CheckError("check.folder", path=worktree,
                             why="the worktree cannot be entered: %s" % (e.strerror or e))
        raise CheckError("check.command", command=shown_command(argv)[:200],
                         why="it could not be started: %s" % (getattr(e, "strerror", None) or e))
    pg, marked = proc.pid, held
    try:
        if group is not None:   # n364: inside the `try`, so every end below removes it
            marked = _record(pg, wall_sec, at, time.time())    # n378: held before it is written
            marked = marked if _mark(group, marked) else held
        reader = threading.Thread(target=_drain, args=(proc.stdout.fileno(), sink, quit_),
                                  daemon=True)
        sampler = threading.Thread(target=_sample, args=(proc, pg, int(memory_mb) * 1024, over,
                                                         done, sample_sec), daemon=True)
        reader.start()
        sampler.start()
        while True:
            try:
                proc.wait(timeout=0.05)
                break
            except subprocess.TimeoutExpired:
                pass
            if stop is not None and stop.is_set():
                cut = "stopped"
            elif over.is_set():
                cut = "memory"
            elif time.monotonic() >= deadline:
                cut = "wall"
            if cut:
                break
    finally:
        # every end, the command's own exit included, ends what is left of its group
        end_group(pg, proc, grace)
        if marked is not None:
            _unmark(group, marked)
        done.set()
        if getattr(reader, "ident", None) is not None:   # n364: one never started is not joined
            reader.join(grace)
        quit_.set()
        for t in (reader, sampler):
            if getattr(t, "ident", None) is not None:
                t.join()
        proc.stdout.close()
    # mc2: a process that left the group, found by its sandbox's tag
    swept = sweep(tag) if tag else None
    seconds = round(time.monotonic() - t0, 3)
    rc = proc.returncode
    if rc is not None and rc < 0:
        rc = 128 - rc
    sink.finish()
    head = bytes(sink.head)
    tail = tail_text(sink.tail)
    # the stream's scan holds; the kept head and tail are read again as a second guard
    if sink.leaked or classify.holds_secret(head.decode("utf-8", "replace"), key) \
            or classify.holds_secret(tail, key):
        return {"argv": argv, "exit": None, "seconds": seconds, "cut": "leak", "tail": None,
                "log": None, "swept": swept}
    _write_log(log_path, head)
    return {"argv": argv, "exit": None if cut else rc, "seconds": seconds, "cut": cut,
            "tail": tail, "log": log_path, "swept": swept}


# -- the runner -----------------------------------------------------------------------------------

def run(commands, *, worktree, run_dir, dirs, env=(), wall_sec, memory_mb, round_no, key=None,
        wrap=None, stop=None, home=None, path=None, grace_sec=None, sample_sec=SAMPLE_SEC,
        python=None, started=None, write=()):
    """Run `commands` in order in `worktree`, each inside the sandbox; the list of records.
    `write` is the sandbox's extra write list, empty unless a caller names folders (design/67's
    run folders of a host cache): each is refused where a job's folder is, and joins the wall's
    `write` after the worktree and `<run>/check`, so the `.git`, state and secret rules still win.
    `started`, where given, is called at each command's start with its number (from 1) and its
    argv (al24 review 1 B6); a fault of it never stops the check."""
    from apilane import run as _run, wall
    if wrap is None:
        wrap = wall.wrap
    if home is None:
        home = pwd.getpwuid(os.getuid()).pw_dir
    grace = _run.GRACE_SEC if grace_sec is None else grace_sec
    # a folder the caller gives is spelled as its `normpath` before it is read (review 2's B1)
    _spelled(worktree, "the worktree")
    _spelled(run_dir, "the run's folder")
    for name, v in (("wall_sec", wall_sec), ("memory_mb", memory_mb), ("round_no", round_no)):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not v > 0:
            raise ValueError("check.run: %s is a number above 0, not %r" % (name, v))
    entries = lane_path(path)
    if not isinstance(commands, (list, tuple)):
        raise CheckError("check.command", command=repr(commands)[:200],
                         why="commands that are no list of commands")
    if not commands:
        raise CheckError("check.command", command="[]", why="no command")
    plan = []
    for n, argv in enumerate(commands, 1):
        try:
            plan.append(resolve(argv, entries, home))
        except CheckError as e:
            # al21b review 1 B3: a resolver's refusal names its command by number, before any ran
            e.fields.update(number=n, ran=0)
            e.records = []
            raise

    def tell(n, argv):
        if started is not None:
            try:
                started(n, list(argv))
            except Exception:   # noqa: BLE001 -- a view's fault never stops a check
                pass

    def stopped(argv):      # n256: the record of a command a stop kept from its start
        return {"argv": argv, "exit": None, "seconds": 0.0, "cut": "stopped", "tail": None,
                "log": None, "swept": None}

    if stop is not None and stop.is_set():  # n316: a stop set before the call makes no folder
        tell(1, plan[0][0])
        return [stopped(plan[0][0])]
    extra = pairs(env)
    given = worktree
    # each folder is read by `lstat` as given before its real path is taken (review 1's B1)
    worktree = _folder(given, "the worktree")
    run_dir = _folder(run_dir, "the run's folder")
    if dirs is not None and not isinstance(dirs, (list, tuple)):
        raise CheckError("check.folder", path=repr(dirs)[:200],
                         why="the read folders are no list of paths")
    for d in dirs or ():
        if not isinstance(d, str):
            raise CheckError("check.folder", path=repr(d)[:200], why="a read folder that is no string")
    reads = wall.check_dirs(list(dirs or ()), home=home)
    if not isinstance(write, (list, tuple)) or not all(isinstance(d, str) for d in write):
        raise CheckError("check.folder", path=repr(write)[:200],
                         why="the extra write folders are no list of paths")
    writes_more = wall.check_dirs(list(write), home=home)
    check_dir = os.path.join(run_dir, CHECK)
    log_dir = os.path.join(run_dir, LOG)
    tag_dir = os.path.join(run_dir, TAG)
    if _within(run_dir, worktree):
        raise CheckError("check.folder", path=run_dir,
                         why="the run's folder is in the worktree, which the check writes")
    for leaf in (check_dir, log_dir, tag_dir):
        if _within(worktree, leaf):
            raise CheckError("check.folder", path=worktree,
                             why="the worktree is in the run's %s folder" % os.path.basename(leaf))
    if os.path.lexists(log_dir):
        _real_folder(log_dir, "the log folder")
    if int(round_no) == 1:
        if os.path.lexists(check_dir):
            raise CheckError("check.folder", path=check_dir, why="there before the first round")
    else:
        _real_folder(check_dir, "the check's folder at round %d" % round_no)
    words = []
    for name, value in variables(check_dir, entries, extra):
        words += [name, value]
    py = python or launch_python()
    popen_env = {"PATH": ":".join(entries) or "/usr/bin:/bin"}     # as `exec_bytes` counts it
    # mc2: a fresh tag a command, where the call is to macOS's own wall
    tagged = sys.platform == "darwin" and wrap is wall.wrap
    tags = [os.path.join(tag_dir, secrets.token_hex(16)) if tagged else None for _ in plan]
    marks = list(tags)      # the profile's: its rules stay where the sweep's tag cannot be made

    writes = [worktree, check_dir] + [d for d in writes_more if d not in (worktree, check_dir)]

    def build(argv, folder, n):
        inner = inner_argv(argv, words, py)
        rd = list(reads) + ([folder] if folder not in reads else [])
        contain = {"contain": marks[n - 1]} if marks[n - 1] else {}
        try:
            cmd = [NICE, "-n", NICENESS] + list(wrap(inner, read=rd, write=writes,
                                                     net="none", home=home, **contain))
        except (OSError, ValueError, wall.WallError) as e:
            # the wall reads the worktree's `.git`, which a command may have made a link
            raise CheckError("check.folder", path=worktree, command=n,
                             why="the wall cannot be built: %s" % e)
        # the argv `exec` gets, held under the kernel's bound before anything runs (B3)
        size = exec_bytes(argv, words=words, python=py, entries=entries, wall=cmd[3:])
        if size > ARG_ROOM:
            raise CheckError("check.command", command=shown_command(argv)[:200],
                             why="%d bytes of argv and variables, past the system's limit of %d"
                             % (size, ARG_ROOM))
        return cmd

    cmds = []
    for n, (argv, folder) in enumerate(plan, 1):
        try:
            cmds.append(build(argv, folder, n))
        except CheckError as e:
            e.fields.update(number=n, command=shown_command(argv)[:200], ran=0)
            e.records = []
            raise
    # every refusal is above, but a swapped folder's; the lane makes folders only from here
    if int(round_no) == 1:
        _make_folders(check_dir)
    try:
        os.mkdir(log_dir, 0o700)
    except FileExistsError:
        pass
    _real_folder(log_dir, "the log folder")
    if tagged:
        try:
            try:
                os.mkdir(tag_dir, 0o700)
            except FileExistsError:
                pass
            _real_folder(tag_dir, "the check's tag folder")
            _new_file(os.path.join(tag_dir, OTHER))
        except (CheckError, OSError):
            # ruling 4: the sweep never refuses a check; a planted tag folder or `other` (the
            # writer's profile writes the run folder) leaves no sweep and `swept` null
            tags = [None] * len(tags)
    out = []
    try:    # n259, n315: any raise in the loop, a signal between two commands too, carries the
        for n, (argv, folder) in enumerate(plan, 1):    # records of the commands that ran
            try:
                held = stop is not None and stop.is_set()   # n317: it wins over a later refusal
                if not held:
                    _folders_hold(given, worktree, check_dir, log_dir, n)
                    # a later command's wall is built again, from the folders as the earlier left
                    cmd = cmds[n - 1] if n == 1 else build(argv, folder, n)
                tell(n, argv)
                if held or (stop is not None and stop.is_set()):  # n256: a stop before the start
                    out.append(stopped(argv))                   # starts none
                    break
                tag = tags[n - 1]
                if tag:
                    try:
                        _new_file(tag)
                    except OSError:
                        tag = None      # the profile still holds its rules; no sweep, `swept` null
                log = os.path.join(log_dir, "round-%d-%d.log" % (int(round_no), n))
                try:
                    rec = _one(argv, cmd=cmd, worktree=worktree, log_path=log,
                               wall_sec=wall_sec, memory_mb=memory_mb, key=key, stop=stop,
                               grace=grace, sample_sec=sample_sec, popen_env=popen_env, tag=tag,
                               group=group_at(run_dir))
                finally:
                    if tag:
                        try:
                            os.unlink(tag)
                        except OSError:
                            pass
            except CheckError as e:
                # al21b N1, N4: the refusal names the command by number and by its argv, says how
                # many ran, and carries the records of those that did
                e.fields.update(number=n, command=shown_command(argv)[:200], ran=n - 1)
                raise
            out.append(rec)
            if rec["cut"] or rec["exit"] != 0:
                break
        return out      # review 1 F2: inside the try, so a signal here keeps the records
    except BaseException as e:
        e.records = list(out)
        raise


# -- the start, at the plan (al28) ----------------------------------------------------------------

# A command's one start before anything is reserved: cut at this many seconds, a grace of one.
START_SEC = 2
# Al28 build 2: past this many paths tracked at the job's base the start is skipped.
START_PATHS = 20000
# The bytes of a command as `check.start` shows it.
SHOWN_BYTES = 200


def shown_bytes(argv, limit=SHOWN_BYTES):
    """`shown_command(argv)` cut at `limit` bytes of UTF-8 on a character boundary (al28 review 1 N4);
    a lone surrogate is shown as its escape (n296), whole or not at all (n326)."""
    out, size = [], 0
    for ch in shown_command(argv):
        piece = ch.encode("utf-8", "backslashreplace")
        size += len(piece)
        if size > limit:
            break
        out.append(piece.decode("utf-8"))
    return "".join(out)


def _placeholders(worktree, tree):
    """Al28 build 2: an empty file for each `(mode, path)` of `tree`, a path tracked at the job's
    base, executable where git's mode is 100755 (or 120000, a link whose target is not read),
    a folder where it is 160000 (a submodule), and the folders between. A path that is not plain
    and relative, or that meets another on the file system, is passed over."""
    for mode, rel in tree or ():
        parts = rel.split("/") if isinstance(rel, str) else []
        if not parts or any(x in ("", ".", "..") or "\0" in x for x in parts):
            continue
        path = os.path.join(worktree, *parts)
        try:
            os.makedirs(os.path.dirname(path), 0o755, exist_ok=True)
            if mode == "160000":
                os.makedirs(path, 0o755, exist_ok=True)
                continue
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            try:
                os.fchmod(fd, 0o755 if mode in ("100755", "120000") else 0o644)
            finally:
                os.close(fd)
        except OSError:
            continue


def start(argv, *, dirs, env=(), memory_mb, home=None, path=None, wrap=None, wall_sec=START_SEC,
          python=None, tree=None):
    """al28: `argv` run once by `run`, in its sandbox with its variables, in a temporary folder
    as its worktree and another as its run's folder, cut at `wall_sec`; the one record, or None
    where the runner refused (the start proves nothing; the run's own check meets it). The
    worktree holds an empty placeholder for each `(mode, path)` of `tree`, the paths tracked at
    the job's base (`_placeholders`), so a command that runs a repo's script by a relative path
    finds it; with no `tree` it is empty. The temporary folder, its log among it, is gone on
    return: the output is never shown. N297: where the command left the placeholders as they
    were made, they are kept for the next start of the same `tree` object, which takes them in
    place of a second build (at the cap a build and its removal take over 2 s). N352: the folder
    is `apilane-start-<pid>-*`, so a start ended by a signal it cannot catch leaves one the next
    start removes (`_sweep_starts`) once the command group it recorded has ended (n387)."""
    kept = _take(tree) if tree else None
    if kept:
        top, scan = kept
    else:
        _sweep_starts()
        try:
            top = os.path.realpath(tempfile.mkdtemp(prefix="apilane-start-%d-" % os.getpid()))
        except OSError:
            return None
        scan = None
    worktree, run_dir = os.path.join(top, "tree"), os.path.join(top, "run")
    try:
        if not kept:
            os.mkdir(worktree, 0o700)
            _placeholders(worktree, tree)
            scan = _scan(worktree) if tree else None
        os.mkdir(run_dir, 0o700)
        recs = run([list(argv)], worktree=worktree, run_dir=run_dir, dirs=dirs, env=env,
                   wall_sec=wall_sec, memory_mb=memory_mb, round_no=1, wrap=wrap, home=home,
                   path=path, grace_sec=1, python=python)
        return recs[0] if recs else None
    except (CheckError, OSError):
        return None
    finally:
        if scan is not None:
            shutil.rmtree(run_dir, True)
        if scan is not None and not os.path.lexists(run_dir) and _scan(worktree) == scan:
            _keep(tree, top, scan)
        else:
            _remove(top)


def _sweep_starts():
    """N352: each `apilane-start-<pid>-*` folder of this account in the temp folder whose pid is
    gone removed: a start ended by SIGKILL or a default SIGTERM ran no `finally`. A folder of a
    live pid, of another account, or of another name stays, and so does one whose recorded group
    still runs (n387, `_group_runs`); nothing is raised, and a folder not removed is not written
    of, since this start does not own it (n386)."""
    tmp = tempfile.gettempdir()
    try:
        names = os.listdir(tmp)
    except OSError:
        return
    for name in names:
        pid, dash, _rest = name[len("apilane-start-"):].partition("-")
        if not (name.startswith("apilane-start-") and dash and pid.isdigit()):
            continue
        path = os.path.join(tmp, name)
        try:
            st = os.lstat(path)
            if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
                continue
            os.kill(int(pid), 0)
            continue        # its owner is alive (or the pid is taken again): it stays
        except ProcessLookupError:
            if not _group_runs(path):
                _remove(path, say=False)
        except (OSError, OverflowError, ValueError):
            continue


def _group_runs(top):
    """N387: whether the command group a start recorded in `top` (`group_at`) still has a
    process, an orphan that may run in the folder; a record not read is no group. N397, n400,
    n401: a group not known, another account's (EPERM), or the empty file of a start killed before
    its group's record (`_one`), runs while the record is younger than `START_KEEP_SEC`, aged from
    the later of its mtime and ctime, a time past now not read (n420); a record over `RECORD_MAX`
    bytes is a group that runs, with no bound (n420); nothing is signalled."""
    young = True
    try:
        fd = os.open(group_at(os.path.join(top, "run")),
                     os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            st = os.fstat(fd)
            now = time.time()       # n420: a future mtime, which `utime` sets, ages from ctime
            born = max([t for t in (st.st_mtime, st.st_ctime) if t <= now] or [now])
            young = now - born < START_KEEP_SEC
            data = os.read(fd, RECORD_MAX + 1)
        finally:
            os.close(fd)
        if len(data) > RECORD_MAX:
            return True
        if not data and stat.S_ISREG(st.st_mode):
            return young
        pg = json.loads(data)["pid"]
        if type(pg) is not int or pg <= 1:
            return False
        os.killpg(pg, 0)
    except PermissionError:
        return young
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
        return False
    return True


# n297: `[tree, top, scan]` of the placeholders the last start left, for the next start of `tree`
_KEPT = []
_KEPT_LOCK = threading.Lock()
_EXIT_REGISTERED = False


def _scan(worktree):
    """N297: `(path, mode, size, flags, ctime)` of each entry under `worktree`, sorted; None
    where one is not read. The inode's change time moves on any ACL, flag, extended attribute,
    mode or content change, so a command's `chmod +a` or `chflags` is a changed tree (review 1
    F1), at no cost beyond the `lstat`."""
    out, faults = [], []
    for here, folders, files in os.walk(worktree, onerror=faults.append):
        for name in folders + files:
            try:
                st = os.lstat(os.path.join(here, name))
            except OSError:
                return None
            out.append((os.path.join(here, name), st.st_mode, st.st_size,
                        getattr(st, "st_flags", 0), st.st_ctime_ns))
    return None if faults else sorted(out)


def _take(tree):
    """N297: the kept `(top, scan)` where it was made for `tree`, the same object, else None; a
    kept folder of another tree is removed. A folder taken is no longer kept, so two starts at
    once never share one. N345: the match is by identity, so a caller never changes a tree list
    in place; a changed tree is a new list (`fanout._start_tree` builds one a call)."""
    with _KEPT_LOCK:
        kept = list(_KEPT)
        del _KEPT[:]
    if kept and kept[0] is tree:
        return kept[1], kept[2]
    if kept:
        _remove(kept[1])
    return None


def _keep(tree, top, scan):
    global _EXIT_REGISTERED
    with _KEPT_LOCK:
        if not _EXIT_REGISTERED:
            atexit.register(drop_kept)
            _EXIT_REGISTERED = True
        old = list(_KEPT)
        _KEPT[:] = [tree, top, scan]
    if old:
        _remove(old[1])


def drop_kept():
    """N297: the kept folder removed; run at the process's exit."""
    _take(None)


def _remove(top, say=True):
    """n295: `top` removed; where that fails, each folder left under it is made readable and
    writable again, since a check may have run `chmod 000` on one, and removed once more; a
    failure then is written to stderr where `say`, never raised."""
    try:
        shutil.rmtree(top)
        return
    except OSError:
        pass
    folders = [top]
    while folders:
        here = folders.pop()
        try:
            os.chmod(here, 0o700)
            with os.scandir(here) as items:
                folders.extend(e.path for e in items if e.is_dir(follow_symlinks=False))
        except OSError:
            continue
    try:
        shutil.rmtree(top)
    except OSError as e:
        if say:
            sys.stderr.write("apilane: the start's temporary folder %s was not removed: %s\n"
                             % (top, e))
