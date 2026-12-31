"""The safety contract as code (observer-r1 section 3.8).

`run` is the only path to a child process, `write` and `append` the only
paths to a file write, and `make_dir` the only path to a new folder;
`read_tail` reads a transcript's tail under a byte cap, and `read_back` reads
one backward, newest line first, under a 16 MiB ceiling. The tests grep the
package: the child-process module, a write-mode open, `os.open` and
`os.replace` appear in this file alone.

`run` refuses any program but `ps`, `git`, `agentik-agents`, `lsof`,
`agentik-harness`, `agy`, `df`, `agentik-spec` and `agentik-session`, named bare and found on PATH. Of git it allows the verbs `log`, `status` (with
`--no-optional-locks` before it and `--porcelain` after it), `worktree list` and
`rev-parse`, each with the options listed below; before the verb only `-C <dir>`,
`--no-optional-locks` and `--no-pager`, so no `-c` sets a configured program; and
every git child runs with `core.fsmonitor` set false in its environment
(`GIT_ENV`), so a watched repo's config cannot start its fsmonitor program. Of
the remaining programs it allows only the exact read/usage argv forms `sources`
runs (`ALLOWED_ARGV`): an extra, missing or reordered argument is refused,
`MINUTES` stands for a count of minutes, `PIDS` for one or more PIDs, `MOUNT` for an
absolute mount path and `DIR` for an absolute folder with no control character. Of
`agentik-spec` it allows two reads that write nothing, `agentik-spec status --check
--json --repo <dir>` and `agentik-spec status --json --repo <dir>`. A child gets no stdin and a timeout;
on timeout or overflow only the child this package started is terminated.

`write`, `append` and `make_dir` refuse any path that does not resolve inside the
observer's own state root, a symlink that leads out included: never a repo, a
worktree, or another tool's state root.
"""
import collections
import errno
import fcntl
import os
import re
import selectors
import time
import subprocess
import tempfile
import threading

from observer import roots

PROGRAMS = ("ps", "git", "agentik-agents", "lsof", "agentik-harness", "agy", "df", "agentik-spec", "agentik-session")
TIMEOUT = 20
TAIL_CAP = 65536
HEAD_CAP = 32768

GIT_VERBS = ("log", "status", "worktree", "rev-parse")
# before the verb; `-C` takes the next argument
GIT_GLOBALS = ("--no-optional-locks", "--no-pager")
# after the verb, by name (`--name` or `--name=value`); an argument that is not an
# option is a revision or a path, and `--` ends the options
LOG_OPTIONS = ("--since", "--until", "--after", "--before", "--format", "--pretty",
               "--oneline", "--max-count", "--no-merges", "--first-parent", "--date",
               "--reverse", "--no-color", "--abbrev-commit", "--no-decorate", "--all",
               "--branches", "-n")
STATUS_OPTIONS = ("--porcelain", "-z", "--branch", "-b", "--untracked-files", "-u",
                  "-uno", "-unormal", "-uall", "--ignore-submodules", "--no-renames",
                  "--ahead-behind", "--no-ahead-behind")
WORKTREE_LIST_OPTIONS = ("--porcelain", "-z", "-v", "--verbose")
# The exact argv forms of the programs whose every run `sources` names (slice 4 ruling 5);
# `MINUTES` stands for one argument of digits alone, `PIDS` for comma-separated PIDs.
MINUTES = "<minutes>"
PIDS = "<pids>"
MOUNT = "<mount>"
DIR = "<dir>"
# a control character: C0, DEL and C1
CONTROL = re.compile("[\x00-\x1f\x7f-\x9f]")
ALLOWED_ARGV = {
    "ps": [["ps", "-axo", "pid,ppid,etime,command"], ["ps", "-axo", "pid,tty"],
           ["ps", "-axo", "pid,ppid,%cpu,comm"]],
    "lsof": [["lsof", "-a", "-p", PIDS, "-d", "cwd", "-Fn"]],
    "agentik-agents": [["agentik-agents", "status", "--json", "--since", MINUTES]],
    "agentik-harness": [["agentik-harness", "band", "--refresh", "--json"]],
    "agy": [["agy", "usage", "--json"]],
    "df": [["df", "-Pk", MOUNT]],
    "agentik-session": [["agentik-session", "status", "--all", "--host", "codex", "--json"]],
    "agentik-spec": [["agentik-spec", "status", "--check", "--json", "--repo", DIR],
                     ["agentik-spec", "status", "--json", "--repo", DIR]],
}
# a git child's config from the environment, over every config file: no fsmonitor program, no
# signature display (which would start the gpg program a repo's config names), and a gpg
# program that only fails, should any verb reach for it.
GIT_ENV = {
    "GIT_CONFIG_COUNT": "3",
    "GIT_CONFIG_KEY_0": "core.fsmonitor", "GIT_CONFIG_VALUE_0": "false",
    "GIT_CONFIG_KEY_1": "log.showSignature", "GIT_CONFIG_VALUE_1": "false",
    "GIT_CONFIG_KEY_2": "gpg.program", "GIT_CONFIG_VALUE_2": "/usr/bin/false",
}

Result = collections.namedtuple("Result", "code out err")

# The reader's opener; a test wraps it to count the bytes `read_tail` reads.
_open = open


class GuardError(Exception):
    """A refused child or write; the message names what was refused and why."""


def check(argv):
    """The argv as a list when the guard allows it; else GuardError."""
    if isinstance(argv, (str, bytes)) or not argv:
        raise GuardError("refused: a child is a non-empty argument list, never a shell line")
    argv = list(argv)
    if not all(isinstance(arg, str) for arg in argv):
        raise GuardError("refused: every argument is a string")
    program = argv[0]
    if program not in PROGRAMS:
        raise GuardError("refused: %r is not one of %s" % (program, ", ".join(PROGRAMS)))
    if program == "git":
        _check_git(argv[1:])
    elif not any(_fits(argv, form) for form in ALLOWED_ARGV[program]):
        raise GuardError("refused: %r; %s runs only as %s" % (
            " ".join(argv), program, " or ".join(repr(" ".join(f)) for f in ALLOWED_ARGV[program])))
    return argv


def _valid_pids(text):
    """Whether `text` is one or more ASCII decimal PIDs joined by commas."""
    if not text or not text.isascii():
        return False
    parts = text.split(",")
    return all(part.isdigit() and int(part) > 0 for part in parts)


def _valid_mount(text):
    """Whether `text` is an absolute mount path with no NUL bytes."""
    return bool(text) and text.startswith("/") and "\x00" not in text


def valid_dir(text):
    """Whether `text` is an absolute folder path with no control character (`DIR`)."""
    return bool(text) and text.startswith("/") and not CONTROL.search(text)


def _fits(argv, form):
    """Whether the argv is the form word for word, `MINUTES` digits and `PIDS` comma-separated PIDs."""
    if len(argv) != len(form):
        return False
    for arg, want in zip(argv, form):
        if want == MINUTES:
            if not (arg.isdigit() and arg.isascii()):
                return False
        elif want == PIDS:
            if not _valid_pids(arg):
                return False
        elif want == MOUNT:
            if not _valid_mount(arg):
                return False
        elif want == DIR:
            if not valid_dir(arg):
                return False
        elif arg != want:
            return False
    return True


def _check_git(args):
    i, seen = 0, set()
    while i < len(args) and args[i].startswith("-"):
        arg = args[i]
        if arg == "-C":
            if i + 1 >= len(args):
                raise GuardError("refused: git -C without a directory")
            i += 2
            continue
        if arg not in GIT_GLOBALS:
            raise GuardError("refused: git option %r before the verb" % arg)
        seen.add(arg)
        i += 1
    if i >= len(args):
        raise GuardError("refused: git without a verb")
    verb, rest = args[i], args[i + 1:]
    if verb not in GIT_VERBS:
        raise GuardError("refused: git %s; only log, status, worktree list and rev-parse" % verb)
    if verb == "log":
        _check_options("log", rest, LOG_OPTIONS)
    elif verb == "status":
        porcelain = any(a == "--porcelain" or a.startswith("--porcelain=") for a in rest)
        if "--no-optional-locks" not in seen or not porcelain:
            raise GuardError("refused: git status needs --no-optional-locks and --porcelain")
        _check_options("status", rest, STATUS_OPTIONS)
    elif verb == "worktree":
        if not rest or rest[0] != "list":
            raise GuardError("refused: git worktree %s; only list" % (rest[0] if rest else "(none)"))
        _check_options("worktree list", rest[1:], WORKTREE_LIST_OPTIONS)
    elif list(rest) != ["--show-toplevel"]:
        raise GuardError("refused: only git rev-parse --show-toplevel")


def _check_options(verb, args, allowed):
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            return
        if arg.startswith("-") and arg != "-":
            name = arg.split("=", 1)[0]
            if verb == "log" and (arg[1:].isdigit() or (arg.startswith("-n") and arg[2:].isdigit())):
                pass
            elif name not in allowed:
                raise GuardError("refused: git %s %s" % (verb, arg))
            elif arg == "-n":
                i += 1
        i += 1


SESSION_CAP = 1 << 20


def _session_read(argv, timeout, env):
    """Limit the optional Session listing while reading. Never accept a prefix."""
    deadline = time.monotonic() + timeout
    data = bytearray()
    with subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, env=env) as child:
        try:
            with selectors.DefaultSelector() as ready:
                ready.register(child.stdout, selectors.EVENT_READ)
                while True:
                    left = deadline - time.monotonic()
                    if left <= 0 or not ready.select(left):
                        raise subprocess.TimeoutExpired(argv, timeout)
                    chunk = os.read(child.stdout.fileno(), min(TAIL_CAP, SESSION_CAP + 1 - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                    if len(data) > SESSION_CAP:
                        return Result(125, "", "Session listing too large")
            code = child.wait(timeout=max(0, deadline - time.monotonic()))
            try:
                return Result(code, data.decode("utf-8"), "")
            except UnicodeError:
                return Result(125, "", "invalid Session listing")
        finally:
            if child.poll() is None:
                child.kill()


def run(argv, timeout=TIMEOUT):
    """Run an allowed child: Result(code, out, err), text, decoded with replacement.

    A program not found is code 127, one that cannot start 126, a timeout 124;
    a refused argv raises GuardError and starts nothing.
    """
    argv = check(argv)
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    if argv[0] == "git":
        env.update(GIT_ENV)
    try:
        if argv[0] == "agentik-session":
            return _session_read(argv, timeout, env)
        done = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, errors="replace", timeout=timeout, env=env)
    except FileNotFoundError:
        return Result(127, "", "%s: not found on PATH" % argv[0])
    except subprocess.TimeoutExpired:
        return Result(124, "", "%s: no answer within %s s" % (argv[0], timeout))
    except OSError as exc:
        return Result(126, "", "%s: %s" % (argv[0], exc.strerror or exc))
    return Result(done.returncode, done.stdout, done.stderr)


def _root():
    return os.path.realpath(roots.observer_root())


def _resolve(path):
    return os.path.realpath(os.path.abspath(os.path.expanduser(path)))


def _inside(path, root, allow_root=False):
    """The resolved path when it lies inside root; else GuardError."""
    real = _resolve(path)
    if real == root:
        if allow_root:
            return real
    elif os.path.commonpath([root, real]) == root:
        return real
    raise GuardError("refused: %s is outside the observer's state root %s" % (path, root))


def make_dir(path):
    """Create a folder at or inside the observer's state root; its resolved path."""
    real = _inside(path, _root(), allow_root=True)
    os.makedirs(real, exist_ok=True)
    return real


def write(path, text):
    """Write text to a file inside the observer's state root, atomically.

    The text goes to a temporary file in the target's own folder, then
    `os.replace` moves it over the target; a failure leaves the old file whole.
    Returns the resolved path.
    """
    if not isinstance(text, str):
        raise TypeError("write takes text")
    root = _root()
    target = _inside(path, root)
    parent = make_dir(os.path.dirname(target))
    fd, tmp = tempfile.mkstemp(dir=parent, prefix="." + os.path.basename(target) + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return target


APPEND_FLAGS = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)


# Recovery is local to this process. Keep the write-only contract even after
# a short write. A replacement or another writer's append retires the marker.
_APPEND_LOCK = threading.Lock()
_fragments: dict[str, tuple[int, int, int]] = {}


def _append_lines(fd, target, data):
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        st = os.fstat(fd)
        identity = (st.st_dev, st.st_ino, st.st_size)
        if _fragments.get(target) == identity:
            data = b"\n" + data
        view = memoryview(data)
        offset = 0
        while offset < len(view):
            count = os.write(fd, view[offset:])
            if count == 0:
                raise OSError(errno.EIO, "record append made no progress")
            offset += count
            if offset == len(view) or data[offset - 1] == ord("\n"):
                _fragments.pop(target, None)
            else:
                _fragments[target] = (st.st_dev, st.st_ino, st.st_size + offset)
        os.fsync(fd)
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)


def append(path, text):
    """Add text at the end of a file inside the observer's state root.

    The file opens with `O_APPEND` (created 0o644 when absent, its folder through
    `make_dir`), so every write lands after whatever another writer added; it is
    never read, truncated or replaced. The text goes in one write, looping on a
    short one under a file lock, then the file is fsynced. If a short write
    leaves a partial line, the next append by this process separates it
    with a newline while the same file still ends there. Returns the
    resolved path.

    It opens the path `_inside` resolved, with `O_NOFOLLOW`, which refuses a
    symlink at the last path component only: the folders above it were
    resolved at the time of the check, and a writer of the same user who swaps
    one for a symlink between the check and the open can still lead it out.
    """
    if not isinstance(text, str):
        raise TypeError("append takes text")
    target = _inside(path, _root())
    make_dir(os.path.dirname(target))
    data = text.encode("utf-8")
    fd = os.open(target, APPEND_FLAGS, 0o644)
    try:
        with _APPEND_LOCK:
            _append_lines(fd, target, data)
    finally:
        os.close(fd)
    return target


def read_head_line(path, cap=HEAD_CAP):
    """The first line of a file from offset 0, bounded to `cap` bytes."""
    buf = bytearray()
    with _open(path, "rb") as fh:
        while len(buf) < cap:
            chunk = fh.read(min(4096, cap - len(buf)))
            if not chunk:
                break
            nl = chunk.find(b"\n")
            if nl != -1:
                buf.extend(chunk[:nl])
                break
            buf.extend(chunk)
    return buf.decode("utf-8", errors="replace").rstrip("\r")


def read_tail(path, cap=TAIL_CAP):
    """At most the last `cap` bytes of a file, as lines.

    Decoded as UTF-8 with replacement; when the read starts inside the file its
    first line, which may be partial, is dropped.
    """
    with _open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        start = max(0, size - cap)
        fh.seek(start)
        data = fh.read(cap)
    lines = data.decode("utf-8", errors="replace").splitlines()
    if start > 0 and lines:
        lines = lines[1:]
    return lines


BACK_CEILING = 16 * 1024 * 1024


def read_back(path, ceiling=BACK_CEILING, chunk=TAIL_CAP):
    """A file's lines from the last to the first, read backward `chunk` bytes at a time.

    A generator: the caller stops it when its own bound is met (a time, for the
    wake reader), and it never reads more than the last `ceiling` bytes. Each
    line is decoded as UTF-8 with replacement and has no line end; an empty
    line is skipped, and when the ceiling cuts a line, that line is dropped.
    The file opens at the first line asked for; an absent file raises OSError there.
    """
    with _open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        pos = fh.tell()
        floor = max(0, pos - ceiling)
        carry = []  # the pieces, newest first, of the line whose start is not yet read
        while pos > floor:
            step = min(chunk, pos - floor)
            pos -= step
            fh.seek(pos)
            parts = fh.read(step).split(b"\n")
            if len(parts) == 1:
                carry.append(parts[0])
                continue
            for line in [parts[-1] + b"".join(reversed(carry))] + parts[-2:0:-1]:
                if line.strip():
                    yield line.decode("utf-8", errors="replace")
            carry = [parts[0]]
        first = b"".join(reversed(carry))
        if floor == 0 and first.strip():
            yield first.decode("utf-8", errors="replace")


def state_root():
    """The observer's own state root, created through `make_dir` when absent."""
    make_dir(roots.observer_root())
    return roots.observer_root()
