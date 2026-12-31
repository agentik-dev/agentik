"""Spec checkout discovery, store reads, locking and transactional writes."""

import contextlib
import datetime
import fcntl
import json
import os
import re
import stat
import subprocess
import tempfile
import time

import reqlint

from . import environment, fs

from .child import communicate
from . import record as rec
from . import speclog

FORMAT = "spec/1"
VIEW = speclog.VIEW
FOLDER = "spec"
DRAFTS = speclog.PROPOSED
LOG = speclog.LOG
BRANCH = "main"
LOCK = "agentik-spec.lock"
LOCK_WAIT = 10.0
LOCK_WAIT_VARIABLE = "AGENTIK_SPEC_LOCK_WAIT"
DATE_VARIABLE = "AGENTIK_SPEC_DATE"
GIT_TIMEOUT = 10
# what `bounded_err` raises past its bound
TimeoutExpired = subprocess.TimeoutExpired
TEMP_PREFIX = ".spec-"
KEEP_PREFIX = ".spec-kept-"
SLUG_MAX = 40
GATES = os.path.join(".claude", "edit-gates")
GATE_LINES = (VIEW, "%s/%s" % (FOLDER, LOG), "%s/[0-9]*.md" % FOLDER)
GATE_EXEMPT = frozenset({"tests", "testdata", "fixtures"})
GATES_HEAD = ("# The edit gates: an edit tool or a shell write to a file below is refused;\n"
              "# one line a path or pattern, relative to this checkout's top.\n")
ATTRIBUTES = ".gitattributes"
MERGE_LINE = "spec/log.jsonl merge=union"
INFO_MOST = 1048576  # bytes; a larger info/attributes is read as holding a rule
NOT_UTF8 = re.compile("[\ud800-\udfff]")
LOCAL_ENV = ("GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_CONFIG", "GIT_CONFIG_PARAMETERS",
             "GIT_CONFIG_COUNT", "GIT_OBJECT_DIRECTORY", "GIT_DIR", "GIT_WORK_TREE",
             "GIT_IMPLICIT_WORK_TREE", "GIT_GRAFT_FILE", "GIT_INDEX_FILE",
             "GIT_NO_REPLACE_OBJECTS", "GIT_REPLACE_REF_BASE", "GIT_PREFIX",
             "GIT_INTERNAL_SUPER_PREFIX", "GIT_SHALLOW_FILE", "GIT_COMMON_DIR")


class Refusal(Exception):
    """One line on stderr; exit 2, or `exit` where it is given."""

    def __init__(self, message, code="usage", exit=2):
        Exception.__init__(self, message)
        self.message, self.code, self.exit = message, code, exit


def shown(text):
    return reqlint.shown(text, None)


def display(path: str, cwd=None) -> str:
    """`path` relative to `cwd` (the working folder where None) when below it, else under
    `~`, else absolute: how the proof's verbs name a file a person reads."""
    cwd = os.getcwd() if cwd is None else cwd
    path = os.path.abspath(path)
    cwd = os.path.abspath(cwd)
    if path == cwd:
        return "."
    rel = fs.relative(path, cwd)
    if rel != path:
        return rel
    home = environment.current().get("HOME") or os.path.expanduser("~")
    rel = fs.relative(path, home)
    if rel and rel != path:
        return "~" + os.sep + rel
    return path


def today():
    value = environment.current().get(DATE_VARIABLE)
    if value is None:
        return datetime.date.today().isoformat()
    if not rec.is_date(value):
        raise Refusal("%s is not a date of the form YYYY-MM-DD" % DATE_VARIABLE)
    return value


# Git


def _git_env():
    return {k: v for k, v in environment.current().items()
            if k not in LOCAL_ENV and not k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))}


def git(folder, *args):
    """(exit, stdout less its last newline) of git in `folder`, bounded at GIT_TIMEOUT s;
    a Refusal when git is absent or does not answer in time."""
    try:
        p = subprocess.run(["git", "--no-replace-objects", "-C", folder] + list(args),
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, env=_git_env(), timeout=GIT_TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        raise Refusal("git did not answer within %d s in %s" % (GIT_TIMEOUT, shown(folder)),
                      "no_checkout") from exc
    except OSError as exc:
        raise Refusal("git cannot run (%s)" % (exc.strerror or exc), "no_checkout") from exc
    out = os.fsdecode(p.stdout)
    return p.returncode, out[:-1] if out.endswith("\n") else out


def log_path(store):
    """The store's `spec/log.jsonl` as a path from its checkout's top, `/` between parts."""
    return os.path.relpath(store.log, store.checkout).replace(os.sep, "/")


def covered(store):
    """True where the store's log merges by union from tracked rules alone: git, reading the
    index's `.gitattributes` files with no system and no user attributes file, answers
    `merge` `union` for it, and the repository's `info/attributes` holds no line that is
    neither blank nor a comment. A git failure, a timeout or any other answer is False, so
    the verb writes the merge line as before."""
    env = _git_env()
    env.pop("GIT_ATTR_SOURCE", None)
    env["GIT_ATTR_NOSYSTEM"] = "1"
    base = ["git", "--no-replace-objects", "-C", store.checkout]
    log = log_path(store)
    try:
        info = subprocess.run(base + ["rev-parse", "--git-path", "info/attributes"],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env=env, timeout=GIT_TIMEOUT)
        if info.returncode != 0:
            return False
        said = os.fsdecode(info.stdout).rstrip("\n")
        if not said:
            return False
        local = os.path.join(store.checkout, said)
        if os.path.lexists(local):
            if not stat.S_ISREG(os.lstat(local).st_mode):
                return False
            with open(local, "rb") as handle:
                data = handle.read(INFO_MOST + 1)
            if len(data) > INFO_MOST:
                return False
            for line in data.split(b"\n"):
                line = line.lstrip(b" \t\r")
                if line and not line.startswith(b"#"):
                    return False
        attr = subprocess.run(base + ["-c", "core.attributesFile=%s" % os.devnull,
                                      "check-attr", "--cached", "-z", "merge", "--", log],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env=env, timeout=GIT_TIMEOUT)
    except (subprocess.TimeoutExpired, OSError, ValueError):
        return False
    if attr.returncode != 0:
        return False
    return os.fsdecode(attr.stdout).split("\0") == [log, "merge", "union", ""]


def merge_line(store):
    """[(path, text)] of the store's own `.gitattributes` with the merge line appended, where
    its text lacks that exact line; else []."""
    attributes = os.path.join(store.top, ATTRIBUTES)
    old = read_text(attributes) if os.path.lexists(attributes) else ""
    if MERGE_LINE in (line.strip() for line in old.split("\n")):
        return []
    if old and not old.endswith("\n"):
        old += "\n"
    return [(attributes, old + MERGE_LINE + "\n")]


def bounded_err(argv, timeout, **kwargs):
    """(returncode, stdout, stderr) of `argv` in its own session, killed as a process group
    past `timeout`, when `subprocess.TimeoutExpired` is raised again; a byte that is not
    UTF-8 reads as U+FFFD, so a child's output never raises. OSError propagates."""
    child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, encoding="utf-8",
                             errors="replace", start_new_session=True, **kwargs)
    out, err = communicate(child, timeout)
    return child.returncode, out, err


class Store:
    """The place of a store: `top` (the folder that holds it), `spec` (the folder), `view`,
    `drafts`, `log`, and the checkout's `git_dir`, `common_dir` and `checkout` (its git top,
    `top` itself where the store is at the top), each absolute."""

    def __init__(self, top, git_dir, common_dir, checkout=None):
        self.top, self.git_dir, self.common_dir = top, git_dir, common_dir
        self.checkout = top if checkout is None else checkout
        # the working folder the lookup started from; None with `--repo`
        self.start = None
        self.spec = os.path.join(top, FOLDER)
        self.view = os.path.join(top, VIEW)
        self.drafts = os.path.join(self.spec, DRAFTS)
        self.log = os.path.join(self.spec, LOG)

    def rel(self, path):
        """`path` relative to the top, for a message."""
        return shown(os.path.relpath(path, self.top))

    def exists(self):
        """True where `SPEC.md` holds `format: spec/1`; False where there is no `SPEC.md`;
        a Refusal for a `SPEC.md` of another form or a `spec` that is no folder."""
        if os.path.lexists(self.spec) and not os.path.isdir(self.spec):
            raise Refusal("%s is no folder, so it holds no spec store" % self.rel(self.spec),
                          "bad_store")
        if not os.path.lexists(self.view):
            return False
        text = read_text(self.view, "bad_store")
        if front_value(text, "format") != FORMAT:
            raise Refusal("%s is not a spec store's view: its front matter does not say "
                          "`format: %s`" % (self.rel(self.view), FORMAT), "bad_store")
        return True

    def needed(self, verb):
        """A Refusal naming `agentik spec propose` where there is no store."""
        if not self.exists():
            raise Refusal("%s: the checkout at %s holds no spec store (no %s); `agentik spec "
                          "propose` makes one" % (verb, shown(self.top), VIEW), "no_store")


MARKETPLACE = os.path.join(".claude-plugin", "marketplace.json")
MARKETPLACE_MOST = 1048576  # bytes; a larger file registers nothing (rule 2a)
MARKS = (VIEW, FOLDER)


def place(repo) -> Store:
    """The `Store` of the working folder, by the bounded lookup (`found`); with `repo`
    (`--repo DIR`), the store at the top of the checkout `repo` stands in, not looked up (hq
    ADR 142's ruling page, rule 6)."""
    if repo is None:
        start = os.getcwd()
        store = found(start)
        store.start = start
        return store
    return Store(*_checkout(repo))


def found(start):
    """The `Store` the folder `start` reads (hq ADR 142's ruling page, rules 1 to 5a): the
    deepest candidate that holds the marks and is `start` or above it, else the git top.
    Containment is by the folder's identity (device and inode), walking `start`'s own parents
    up to the top, so a start folder typed in another letter case is the folder it opens."""
    top, git_dir, common_dir = _checkout(start)
    held = {}
    for each in candidates(top):
        if marked(each):
            ident = _identity(each)
            if ident is not None and ident not in held:
                held[ident] = each
    top_ident = _identity(top)
    folder = os.path.realpath(start)
    while held:
        ident = _identity(folder)
        if ident in held:
            return Store(held[ident], git_dir, common_dir, top)
        parent = os.path.dirname(folder)
        if ident is None or ident == top_ident or parent == folder:
            break
        folder = parent
    return Store(top, git_dir, common_dir, top)


def _identity(folder):
    """(device, inode) of `folder`, or None where it cannot be read."""
    try:
        info = os.stat(folder)
    except (OSError, ValueError):
        return None
    return info.st_dev, info.st_ino


def _checkout(folder):
    """(top, git_dir, common_dir) of the git working tree `folder` stands in, each
    resolved; a Refusal where it is no folder or in no working tree."""
    folder = os.path.abspath(folder)
    if not os.path.isdir(folder):
        raise Refusal("%s is no folder" % shown(folder), "no_checkout")
    code, said = git(folder, "rev-parse", "--show-toplevel", "--git-dir", "--git-common-dir")
    lines = said.split("\n")
    if code != 0 or len(lines) != 3 or not lines[0]:
        raise Refusal("%s is in no git working tree, so it holds no spec store"
                      % shown(folder), "no_checkout")
    return (os.path.realpath(lines[0]), os.path.realpath(os.path.join(folder, lines[1])),
            os.path.realpath(os.path.join(folder, lines[2])))


def candidates(top):
    """The folders a store may be in, resolved: each path `<top>/.claude-plugin/
    marketplace.json` registers as a plugin's string `source` inside the repo, with each of its
    ancestors below `top`, then `top`. An object source, a path that leaves the repo, or a file
    that is missing or does not parse registers nothing, and is no error. A hostile or broken
    file registers nothing and raises nothing (rule 2a): it is read only where it is a regular
    file of at most `MARKETPLACE_MOST` bytes, so a named pipe is never opened."""
    listed = _registered(os.path.join(top, MARKETPLACE))
    found = []
    for entry in listed:
        source = entry.get("source") if isinstance(entry, dict) else None
        if not isinstance(source, str) or source.startswith("/") or "\x00" in source:
            continue
        parts = [part for part in source.split("/") if part not in ("", ".")]
        if ".." in parts:
            continue
        for depth in range(len(parts), 0, -1):
            each = os.path.realpath(os.path.join(top, *parts[:depth]))
            if each not in found:
                found.append(each)
    return found + [top]


def _registered(path):
    """The `plugins` list of the marketplace file `path`, or [] where it is no regular file,
    is larger than `MARKETPLACE_MOST` bytes, cannot be read or parsed, or holds no list. A
    symbolic link is no regular file: it is read with lstat and opened with O_NOFOLLOW, as
    harness reads it (row mr3e-converge R6)."""
    try:
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MARKETPLACE_MOST:
            return []
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MARKETPLACE_MOST:
                return []
            data = handle.read(MARKETPLACE_MOST + 1)
        if len(data) > MARKETPLACE_MOST:
            return []
        document = json.loads(data.decode("utf-8"))
        listed = document.get("plugins") if isinstance(document, dict) else None
    except (OSError, ValueError, RecursionError):
        # Rule 2a treats an unreadable marketplace as an empty registration.
        return []
    return listed if isinstance(listed, list) else []


def marked(folder):
    """True where the listing of `folder` holds the entries `SPEC.md` and `spec`, compared
    exactly, as bytes, so a volume that ignores letter case does not answer for
    `spec.md`; a folder whose listing cannot be read holds none."""
    try:
        names = set(os.listdir(os.fsencode(folder)))
    except (OSError, ValueError):
        return False
    return all(os.fsencode(mark) in names for mark in MARKS)


def of_view(path):
    """The `Store` whose `SPEC.md` is `path`: the one its folder reads (`found`)."""
    return found(os.path.dirname(os.path.abspath(path)))


def read_text(path, code="bad_store"):
    try:
        with open(path, "rb") as handle:
            return handle.read().decode("utf-8")
    except OSError as exc:
        raise Refusal("%s: unreadable (%s)" % (shown(path), exc.strerror or exc), code) from exc
    except UnicodeDecodeError as exc:
        raise Refusal("%s: not UTF-8 (byte %d)" % (shown(path), exc.start + 1), code) from exc


def front_value(text, key):
    """The value of the front matter's first `key:` line, its blanks trimmed; None when there
    is none. A line ends at `\\n` alone."""
    lines = [rec.bare(line) for line in rec.split_lines(text)]
    if not lines or lines[0] != rec.FENCE:
        return None
    found = re.compile(r"^%s[ \t]*:(.*)$" % re.escape(key))
    for raw in lines[1:]:
        if raw == rec.FENCE:
            return None
        match = found.match(raw)
        if match:
            return match.group(1).strip(rec.BLANKS)
    return None


# The guard, the lock and the writer


def main_tree_only(store, verb):
    """A Refusal, in one sentence naming the checkout and the branch, unless the checkout is
    the main working tree on the branch `SPEC.md`'s `branch:` names (`main` where absent)."""
    code, head = git(store.top, "symbolic-ref", "-q", "HEAD")
    branch = head.strip() if code == 0 and head.strip() else None
    if branch and branch.startswith("refs/heads/"):
        branch = branch[len("refs/heads/"):]
    linked = store.git_dir != store.common_dir
    want = (front_value(read_text(store.view), "branch")
            if os.path.lexists(store.view) else None) or BRANCH
    if linked or branch != want:
        raise Refusal("%s: this checkout is %s %s, and %s runs only in the main working tree "
                      "on branch %s; nothing written" % (
                          verb, "a linked worktree" if linked else "the main working tree",
                          "on branch %s" % shown(branch) if branch else "with a detached HEAD",
                          verb, shown(want)), "wrong_checkout")


def _wait():
    value = environment.current().get(LOCK_WAIT_VARIABLE)
    try:
        return max(0.0, float(value)) if value is not None else LOCK_WAIT
    except ValueError:
        return LOCK_WAIT


def _running(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _own_inode(fd, path):
    try:
        return os.fstat(fd).st_ino == os.stat(path).st_ino
    except OSError:
        return False


def _holder(path):
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read().strip()
    except (OSError, UnicodeDecodeError):
        return None
    return int(text) if text.isdigit() and len(text) <= 9 and int(text) > 0 else None


@contextlib.contextmanager
def held(store, verb, err):
    """The lock file `agentik-spec.lock` in the checkout's common git folder under an
    `flock`, the holder's pid in it, removed on exit while it is still this holder's. A live
    holder is waited on, then refused naming its pid; a dead holder's pid gets one line."""
    path = os.path.join(store.common_dir, LOCK)
    wait = _wait()
    deadline = time.monotonic() + wait
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o644)
        except OSError as exc:
            raise Refusal("%s: the lock %s cannot be made (%s); nothing written"
                          % (verb, shown(path), exc.strerror or exc), "locked") from exc
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            locked = True
        except BlockingIOError:
            locked = False
        if locked:
            if _own_inode(fd, path):
                break
            os.close(fd)
            continue
        os.close(fd)
        if time.monotonic() >= deadline:
            raise Refusal("%s: the spec store's lock %s is held by pid %s; waited %.1f s; "
                          "nothing written" % (verb, LOCK, _holder(path) or "unknown", wait),
                          "locked")
        time.sleep(0.05)
    try:
        pid = _holder(path)
        if pid is not None and not _running(pid):
            reqlint.write(err, "%s: took over %s from dead pid %d\n" % (verb, LOCK, pid))
        os.ftruncate(fd, 0)
        os.write(fd, ("%d\n" % os.getpid()).encode("ascii"))
        yield
    finally:
        try:
            if _own_inode(fd, path):
                os.unlink(path)
        except OSError:
            pass
        os.close(fd)


def _mode(path):
    try:
        return os.stat(path).st_mode & 0o7777
    except FileNotFoundError:
        # Probe inside a private directory beside the staged file. The kernel
        # applies the mask without changing it for other threads.
        with tempfile.TemporaryDirectory(dir=os.path.dirname(path)) as folder:
            # Keep the probe usable when the mask also restricts directories.
            os.chmod(folder, 0o700)
            with open(os.path.join(folder, "mode"), "xb") as probe:
                return stat.S_IMODE(os.fstat(probe.fileno()).st_mode)


def _keep(real, original):
    """A name `.spec-kept-*` beside `real` that holds its original: a hard link, so a rename
    back gives the file its bytes, its mode and its inode, else a copy with its mode."""
    folder = os.path.dirname(real)
    for _ in range(100):
        kept = os.path.join(folder, "%s%s" % (KEEP_PREFIX, os.urandom(6).hex()))
        try:
            os.link(real, kept)
            return kept
        except FileExistsError:
            continue
        except OSError:
            break
    mode = _mode(real)
    fd, kept = tempfile.mkstemp(prefix=KEEP_PREFIX, dir=folder)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(original)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(kept, mode)
    except BaseException:
        _quiet_unlink(kept)
        raise
    return kept


def _quiet_unlink(path):
    try:
        os.unlink(path)
        return True
    except OSError:
        return False


def _roll_back(targets, originals, replaced, kept):
    """Each replaced file back from its kept name (one the write made is removed), every
    other kept name removed; the sentences of what could not be put back."""
    left = []
    for index in reversed(replaced):
        path, real = targets[index][0], targets[index][1]
        try:
            if originals[index] is None:
                os.unlink(real)
            else:
                os.replace(kept[index], real)
        except OSError:
            if originals[index] is None:
                left.append("%s is left in place, which the write made" % shown(path))
            else:
                left.append("%s is left changed, its original kept as %s"
                            % (shown(path), shown(kept[index])))
        kept.pop(index, None)
    for name in kept.values():
        _quiet_unlink(name)
    return left


def commit_texts(texts) -> None:
    """Write every `(path, text)` or none. Each text goes to a temp file `.spec-*` beside
    its target first; then each target that exists is kept under a name `.spec-kept-*`
    beside it and the temp replaces it, in order. On any failure the temps go, each replaced
    file is renamed back from its kept name (one that did not exist is removed), and the
    exception is raised again: an OSError as a Refusal that names the file, and names each
    file left changed where a rollback fails too. On success the kept names go. A link is
    written through."""
    targets, originals = [], []
    for path, text in texts:
        real = os.path.realpath(path)
        try:
            with open(real, "rb") as handle:
                original = handle.read()
        except FileNotFoundError:
            original = None
        except OSError as exc:
            raise Refusal("%s: unreadable (%s); nothing written" % (shown(path), exc.strerror),
                          "unwritable") from exc
        originals.append(original)
        targets.append((path, real, text))
    temps, replaced, kept, current = [], [], {}, None
    try:
        for path, real, text in targets:
            current = path
            fd, temp = tempfile.mkstemp(prefix=TEMP_PREFIX, dir=os.path.dirname(real))
            temps.append(temp)
            with os.fdopen(fd, "wb") as handle:
                handle.write(text.encode("utf-8"))
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temp, _mode(real))
        for index, ((path, real, _text), temp) in enumerate(zip(targets, temps)):
            current = path
            if originals[index] is not None:
                kept[index] = _keep(real, originals[index])
            os.replace(temp, real)
            replaced.append(index)
    except BaseException as exc:
        for temp in temps:
            _quiet_unlink(temp)
        left = _roll_back(targets, originals, replaced, kept)
        if not isinstance(exc, OSError):
            raise
        reason = "%s: unwritable (%s)" % (shown(current), exc.strerror or exc)
        if left:
            raise Refusal("%s; the rollback failed: %s; put each back by hand"
                          % (reason, "; ".join(left)), "unwritable") from exc
        raise Refusal("%s; nothing written" % reason, "unwritable") from exc
    for name in kept.values():
        _quiet_unlink(name)


def make_folders(store, folders, verb):
    """Make each folder of `folders` that does not exist, in order; the list of those made.
    A Refusal, exit 2, where one cannot be made, the ones made before it removed."""
    made = []
    for folder in folders:
        if os.path.isdir(folder):
            continue
        try:
            os.mkdir(folder)
        except OSError as exc:
            remove_folders(made)
            raise Refusal("%s: %s: unwritable (%s); nothing written"
                          % (verb, store.rel(folder), exc.strerror or exc), "unwritable") from exc
        made.append(folder)
    return made


def remove_folders(made):
    for folder in reversed(made):
        try:
            os.rmdir(folder)
        except OSError:
            pass


def unlink_draft(path, verb, err):
    try:
        os.remove(path)
    except OSError as exc:
        reqlint.write(err, "%s: warning: %s is still there (%s); delete it by hand\n"
                      % (verb, shown(path), exc.strerror))


def list_gates(store, verb, out, err):
    """Name `SPEC.md`, `spec/log.jsonl` and `spec/[0-9]*.md` once each in the checkout's
    `.claude/edit-gates` at its git top, the list the session guard reads, each its path from
    the top (`sub/SPEC.md` for a store in `sub`), every other line kept; one line on `out`
    when a line was added, one warning on `err` when the list cannot be written. A store
    under a folder named `tests`, `testdata` or `fixtures` is passed over."""
    if GATE_EXEMPT & set(store.top.split(os.sep)):
        return
    gates = os.path.join(store.checkout, GATES)
    below = os.path.relpath(store.top, store.checkout).split(os.sep)
    prefix = "" if below == [os.curdir] else "/".join(below) + "/"
    try:
        old = None
        if os.path.lexists(gates):
            with open(gates, "rb") as handle:
                old = handle.read().decode("utf-8")
        have = {line.strip() for line in old.split("\n")} if old is not None else set()
        missing = [prefix + line for line in GATE_LINES if prefix + line not in have]
        if not missing:
            return
        text = GATES_HEAD if old is None else (old if old.endswith("\n") or not old
                                               else old + "\n")
        os.makedirs(os.path.dirname(gates), exist_ok=True)
        commit_texts([(gates, text + "".join(line + "\n" for line in missing))])
    except (OSError, UnicodeDecodeError, Refusal) as exc:
        reqlint.write(err, "%s: warning: the edit-gates list %s cannot be written (%s)\n"
                      % (verb, shown(GATES), getattr(exc, "message", None) or exc))
        return
    reqlint.write(out, "%s: %s now on the edit-gates list %s\n"
                  % (verb, ", ".join(missing), shown(GATES)))


# Reading the store


def problems(store, view=True):
    """The lint's problems; I5 where `view`."""
    return speclog.lint(store.spec, read_text(store.view) if view else None)


def sound(store, verb, view=True):
    found = problems(store, view)
    if found:
        raise Refusal("%s: %s; `agentik spec render --check` lists every problem; nothing "
                      "written" % (verb, found[0]), "bad_store")


def state_of(store: Store, verb: str) -> speclog.State:
    try:
        return speclog.fold(store.spec)
    except (speclog.Unreadable, rec.Malformed) as exc:
        raise Refusal("%s: %s; `agentik spec render --check` lists every problem"
                      % (verb, exc), "bad_store") from exc


def one_line(value, verb, flag):
    """`value` with its whitespace runs made one space; a Refusal where it is empty or holds
    a byte that is not UTF-8 (a lone surrogate, as Python reads such argv bytes)."""
    if value and NOT_UTF8.search(value):
        raise Refusal("%s: %s holds a byte that is not UTF-8; nothing written" % (verb, flag))
    found = " ".join((value or "").split())
    if not found:
        raise Refusal("%s: %s names it on one line; nothing written" % (verb, flag))
    return found


def slug(title):
    """The title's runs of ASCII letters and digits, lower case, joined by `-`, cut to 40;
    `draft` when none is left."""
    found = "-".join(re.findall(r"[a-z0-9]+", title.lower()))
    return found[:SLUG_MAX].strip("-") or "draft"


def repo_name(store):
    """The store's id, the one every verb prints and takes before `/N.K`: `<repo>`, the base
    name of the main checkout's folder as the records resolver names it, else the top's own;
    for a component store (`component`), `<repo>-<name>` (hq ADR 142)."""
    import agentik_records
    try:
        answer = agentik_records.resolve(store.top, env=environment.current())
    except agentik_records.NoRepo:
        answer = {}
    repo = answer.get("repo") or store.top
    repo = os.path.basename(repo.rstrip(os.sep)) or repo
    name = component(store)
    return repo if name is None else "%s-%s" % (repo, name)


COMPONENTS = "plugins"


def component(store):
    """The name `<name>` of a store found at `<git-top>/plugins/<name>/` whose `./plugins/
    <name>/...` source the git top's marketplace file registers, as the listing of
    `<git-top>/plugins` gives it, its letter case kept; None for a store at the top, in a
    repository with no marketplace file, or anywhere else. The folders are compared by their
    identity, so a source typed in another letter case names the folder it opens."""
    here = _identity(store.top)
    top = store.checkout
    folder = os.path.join(top, COMPONENTS)
    if here is None or here == _identity(top) \
            or _identity(os.path.dirname(store.top)) != _identity(folder):
        return None
    return _component_name(top, store.top)


def _component_name(top, path):
    """The name of the folder `path`, a child of `<top>/plugins`, as that listing gives it,
    where the marketplace file of `top` registers a `./plugins/<name>/...` source naming it
    (by identity); else None."""
    here = _identity(path)
    folder = os.path.join(top, COMPONENTS)
    registered = False
    for entry in _registered(os.path.join(top, MARKETPLACE)):
        source = entry.get("source") if isinstance(entry, dict) else None
        if not isinstance(source, str) or "\x00" in source:
            continue
        parts = [part for part in source.split("/") if part not in ("", ".")]
        if len(parts) >= 2 and not source.startswith("/") and ".." not in parts \
                and _identity(os.path.join(top, parts[0])) == _identity(folder) \
                and _identity(os.path.join(top, parts[0], parts[1])) == here:
            registered = True
            break
    if not registered:
        return None
    try:
        names = sorted(os.listdir(folder))
    except (OSError, ValueError):
        return None
    for name in names:
        path = os.path.join(folder, name)
        if not os.path.islink(path) and _identity(path) == here:
            return name
    return None


def from_component(store, verb):
    """A Refusal (spec ADR 5) where a new store would be made at the git top, the lookup
    having answered the top for a working folder that is `<top>/plugins/<name>` or below it
    and `<name>` a component the marketplace file registers; nothing where the verb ran with
    `--repo`, the store is elsewhere, or the folder is in no registered component."""
    if store.start is None or _identity(store.top) != _identity(store.checkout):
        return
    top = store.checkout
    want = _identity(os.path.join(top, COMPONENTS))
    top_ident = _identity(top)
    if want is None:
        return
    folder = os.path.realpath(store.start)
    while True:
        parent = os.path.dirname(folder)
        ident = _identity(folder)
        if ident is None or ident == top_ident or parent == folder:
            return
        if _identity(parent) == want:
            break
        folder = parent
    name = _component_name(top, folder)
    if name is not None:
        raise Refusal("%s: %s/%s holds no spec store, so a store made now would be the git "
                      "top's, at %s; --repo %s makes the top's on purpose; nothing written"
                      % (verb, COMPONENTS, shown(name), shown(top), shown(top)), "component")


def log_text(store, events):
    old = read_text(store.log) if os.path.exists(store.log) else ""
    if old and not old.endswith("\n"):
        old += "\n"
    return old + "".join(speclog.line(event) + "\n" for event in events)
