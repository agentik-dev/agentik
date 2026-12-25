"""The spec store and its verbs: `propose`, `accept`, `reject`, `render`, `statements` and
`adopt`, whose reading and check are in `adopt`.

The store is found from the working folder by the bounded lookup (hq ADR 142's ruling): the
deepest of the folders the git top's `.claude-plugin/marketplace.json` registers, and the top
itself, that holds `SPEC.md` and `spec` and is the working folder or above it; where none does,
the top, where `propose` makes one. `--repo DIR` names the top of the git working tree `DIR`
stands in, not looked up. A store is `SPEC.md` (generated, its front matter `format: spec/1`),
`spec/NNNN-<slug>.md` (a record, frozen at its acceptance), `spec/proposed/` (drafts) and
`spec/log.jsonl`. This module holds the place, the lock, the whole-or-none writer, the
main-tree guard and the verbs; `record` parses one record and `speclog` folds the store. It
starts no process but git and the records resolver's git, and opens no file of the ledger
tool. Its bytes leave through reqlint's `write`, as `intake`'s do. Standard library, 3.9.
"""

import contextlib
import datetime
import difflib
import fcntl
import json
import os
import re
import signal
import stat
import subprocess
import tempfile
import time

import reqlint

from . import record as rec
from . import speclog, vocab
from .record import ident_key

SCHEMA = "agentik.spec.statements/1"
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
PLACEHOLDER = ("Replace this line with one line a statement, `- %d.1 sentence` holding one "
               "RFC 2119 keyword, closed by `(rewords A.B)` or `(replaces A.B)` where it "
               "takes another's place, or `- retires A.B`, closed by `(unbuilt)` where A.B "
               "was never built.")
PLACEHOLDER_ANY = re.compile(r"^%s\Z" % re.escape(PLACEHOLDER).replace(r"%d", r"[1-9][0-9]*"))
LEADING = re.compile(r"^([0-9]+)")
DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
NOT_UTF8 = re.compile("[\ud800-\udfff]")
FIRST_VIEW = "---\nformat: %s\n---\n" % FORMAT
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


# The environment the verbs read, set by `main`
_ENV = os.environ


def shown(text):
    return reqlint.shown(text, None)


def display(path, cwd=None):
    """`path` relative to `cwd` (the working folder where None) when below it, else under
    `~`, else absolute: how the proof's verbs name a file a person reads."""
    cwd = os.getcwd() if cwd is None else cwd
    path = os.path.abspath(path)
    rel = os.path.relpath(path, cwd)
    if not rel.startswith(os.pardir):
        return rel
    home = os.path.expanduser("~")
    if path.startswith(home.rstrip(os.sep) + os.sep):
        return "~" + os.sep + os.path.relpath(path, home)
    return path


def today():
    value = _ENV.get(DATE_VARIABLE)
    if value is None:
        return datetime.date.today().isoformat()
    if not rec._is_date(value) or not DATE.match(value):
        raise Refusal("%s is not a date of the form YYYY-MM-DD" % DATE_VARIABLE)
    return value


# Git


def _git_env():
    return {k: v for k, v in _ENV.items()
            if k not in LOCAL_ENV and not k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))}


def git(folder, *args):
    """(exit, stdout less its last newline) of git in `folder`, bounded at GIT_TIMEOUT s;
    a Refusal when git is absent or does not answer in time."""
    try:
        p = subprocess.run(["git", "--no-replace-objects", "-C", folder] + list(args),
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, env=_git_env(), timeout=GIT_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise Refusal("git did not answer within %d s in %s" % (GIT_TIMEOUT, shown(folder)),
                      "no_checkout")
    except OSError as exc:
        raise Refusal("git cannot run (%s)" % (exc.strerror or exc), "no_checkout")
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
    try:
        out, err = child.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except OSError:
            pass
        child.communicate()
        raise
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


def place(repo):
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
        listed = json.loads(data.decode("utf-8")).get("plugins")
    except Exception:
        # rule 2a: a decode error, a JSON error, a recursion limit, a top that is no object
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
        raise Refusal("%s: unreadable (%s)" % (shown(path), exc.strerror or exc), code)
    except UnicodeDecodeError as exc:
        raise Refusal("%s: not UTF-8 (byte %d)" % (shown(path), exc.start + 1), code)


def front_value(text, key):
    """The value of the front matter's first `key:` line, its blanks trimmed; None when there
    is none. A line ends at `\\n` alone."""
    lines = [rec._bare(line) for line in rec._lines(text)]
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
    value = _ENV.get(LOCK_WAIT_VARIABLE)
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
                          % (verb, shown(path), exc.strerror or exc), "locked")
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
    except OSError:
        umask = os.umask(0)
        os.umask(umask)
        return 0o666 & ~umask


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


def commit_texts(texts):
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
                          "unwritable")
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
                          % (reason, "; ".join(left)), "unwritable")
        raise Refusal("%s; nothing written" % reason, "unwritable")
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
                          % (verb, store.rel(folder), exc.strerror or exc), "unwritable")
        made.append(folder)
    return made


def remove_folders(made):
    for folder in reversed(made):
        try:
            os.rmdir(folder)
        except OSError:
            pass


def _unlink(path, verb, err):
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


def state_of(store, verb):
    try:
        return speclog.fold(store.spec)
    except (speclog.Unreadable, rec.Malformed) as exc:
        raise Refusal("%s: %s; `agentik spec render --check` lists every problem"
                      % (verb, exc), "bad_store")


def vocabulary(store, verb):
    """(rules that refuse, rules that only warn) of the vocabulary file found from the
    store's top, as `vocab.vocabulary` gives them; a Refusal for a file it cannot read."""
    try:
        return vocab.vocabulary(store.top, _ENV)
    except vocab.Unreadable as exc:
        raise Refusal("%s: the vocabulary file %s; nothing written" % (verb, exc),
                      "bad_vocabulary")


def _leading(name):
    digits = LEADING.match(name).group(1)
    short = digits.lstrip("0") or "0"
    return int(short) if len(short) <= rec.MAX_DIGITS else None


def next_number(store):
    """1 past the highest number taken: the leading number of each file in `spec/` and
    `spec/proposed/` and each `spec` of the log; never below `SPEC.md`'s `first-number`,
    which `adopt` writes."""
    numbers = []
    for folder in (store.spec, store.drafts):
        for name in os.listdir(folder) if os.path.isdir(folder) else ():
            if LEADING.match(name):
                number = _leading(name)
                if number is None:
                    raise Refusal("propose: %s's leading number has more than %d digits; "
                                  "nothing written" % (shown(os.path.join(folder, name)),
                                                       rec.MAX_DIGITS), "bad_store")
                numbers.append(number)
    try:
        numbers += [event["spec"]
                    for _line, event in speclog.numbered(speclog.read(store.log))]
    except speclog.Unreadable as exc:
        raise Refusal("propose: %s; `agentik spec render --check` lints the store; nothing "
                      "written" % exc, "bad_store")
    found = max(numbers, default=0) + 1
    first = speclog.first_number(read_text(store.view)) if os.path.lexists(store.view) else None
    if first is not None:
        if not rec.NUMBER.match(first):
            raise Refusal("propose: %s: first-number holds %r, and it holds a number from 1 of "
                          "at most %d digits; `agentik spec render --check` lints the store; "
                          "nothing written" % (VIEW, first[:40], rec.MAX_DIGITS), "bad_store")
        found = max(found, int(first))
    if found > speclog.MAX_NUMBER:
        raise Refusal("propose: every number of %d digits is taken; nothing written"
                      % rec.MAX_DIGITS, "bad_store")
    return found


def draft_of(store, number, verb):
    """The path of draft `number` in `spec/proposed/`, by its leading number; None where
    there is none; a Refusal where there are several."""
    found = []
    if os.path.isdir(store.drafts):
        for name in sorted(os.listdir(store.drafts)):
            path = os.path.join(store.drafts, name)
            if speclog.RECORD_FILE.match(name) and _leading(name) == number \
                    and os.path.isfile(path):
                found.append(path)
    if len(found) > 1:
        raise Refusal("%s: %d drafts hold spec record %d (%s); nothing written" % (
            verb, len(found), number, ", ".join(store.rel(f) for f in found)), "bad_store")
    return found[0] if found else None


def unfilled(text):
    """`text` without each line that is the skeleton's placeholder, for any number; None
    where it holds none."""
    lines = rec._lines(text)
    kept = [line for line in lines if not PLACEHOLDER_ANY.match(rec._bare(line))]
    return "".join(kept) if len(kept) < len(lines) else None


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
        answer = agentik_records.resolve(store.top)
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


CHECK_LINE = "accept: allocation: %s; agentik spec allocation --check\n"
# the most ids the line names; the rest are counted
SUSPECT_SHOWN = 20


def allocation_check(store, batch, err, state=None):
    """The one stderr line of the allocation after `accept`'s writes, for the store as the
    batch leaves it (`state`, the state `--preview` computes, else the store as written),
    where the records holder has a key with an intake log; else none. It refuses nothing: a
    reader that refuses, or any fault of the check, is the `not checked` line."""
    try:
        said = allocation_said(store, batch, state)
    except Exception as exc:  # the check never changes accept's exit
        words = getattr(exc, "message", None) or str(exc) or exc.__class__.__name__
        said = "not checked: %s" % reqlint.shown(words, None)
    if said is not None:
        check_line_out(err, CHECK_LINE % said)


def check_line_out(err, text):
    """`text` written to `err` by `reqlint.write`, as every other line of `accept` is written,
    or dropped in silence where that write raises, `err` closed, absent, a pipe with no reader
    or a stream that refuses, so that the line's write never changes `accept`'s exit; an
    interrupt or an exit passes."""
    try:
        reqlint.write(err, text)
    except Exception:  # the line's write never changes accept's exit
        pass


def allocation_said(store, batch, state=None):
    """The words of the allocation line, or None where the holder has no key with an intake
    log: the ids the batch makes `suspect`, by key in name order and in file order, and the
    count of the ids `owed` of every key. A reader's refusal is raised."""
    import agentik_records
    from . import allocation, intake, proposals, states
    try:
        holder = agentik_records.resolve(store.top).get("holder")
    except agentik_records.NoRepo:
        return None
    folder = os.path.join(holder, "requirements") if holder else None
    if folder is None or not os.path.isdir(folder):
        return None
    try:
        os.listdir(folder)
    except OSError as exc:
        raise intake.Refusal("%s: cannot list the requirements folder (%s)" % (
            reqlint.shown(folder, None), exc.strerror or exc.__class__.__name__))
    keys = allocation.keys_of(holder)
    if not keys:
        return None
    answer = statements_answer(store, True, state=state)
    repo, live, removed = allocation._list_of("the store", json.dumps(answer).encode("utf-8"))
    lists = {repo: (live, removed)}
    taken = set("%s/%s" % (repo, old) for _number, _draft, _text, parsed in batch.items
                for old in parsed.removes)
    named, owed = [], 0
    for key in keys:
        place = allocation.place_of(None, key, holder)
        history, lines = allocation.read_key(place, key)
        known = proposals.proposals_at(place, key)
        one = states.states_of(history, lines, known, lists)
        owed += one.counts["owed"]
        ids = [s.id for s in one.ids if s.state == "suspect"
               and any(not x.in_force and x.value in taken for x in s.statements)]
        if ids:
            named.append((key, ids))
    if not named:
        return "no id made suspect; %d owed" % owed
    shown, left = [], SUSPECT_SHOWN
    for key, ids in named:
        if left > 0:
            shown.append(" ".join([key] + ids[:left]))
        left -= len(ids)
    more = " and %d more" % -left if left < 0 else ""
    return "suspect by this batch: %s%s; %d owed" % (", ".join(shown), more, owed)


# propose


def skeleton(number, title, area, date, adr=None, lines=None):
    """A draft's text; its `## Statements` holds `lines`, or the placeholder line where
    `lines` is None."""
    keys = "spec: %d\ntitle: %s\nstatus: proposed\narea: %s\ndate: %s\n" % (
        number, title, area, date)
    if adr is not None:
        keys += "adr: %d\n" % adr
    body = PLACEHOLDER % number if lines is None else "\n".join(lines)
    return "---\n%s---\n# Spec record %d: %s\n\n## Statements\n%s\n" % (
        keys, number, title, body)


def statement_lines(number, statements, retires):
    """`- N.K S` for each of `statements`, K from 1 in order, then `- retires A.B` for each
    of `retires`."""
    lines = ["- %d.%d %s" % (number, k, sentence) for k, sentence in enumerate(statements, 1)]
    return lines + ["- retires %s" % removed for removed in retires]


def flag_value(value, verb, flag):
    """`value` on one line, as `one_line` gives it; a Refusal where it still holds a control
    character."""
    found = one_line(value, verb, flag)
    if speclog.CONTROL.search(found):
        raise Refusal("%s: %s holds a control character; nothing written" % (verb, flag))
    return found


def check_draft(state, text, rules):
    """(Record or None, refusals) of a draft's `text` read through the record's parser and
    the acceptance check against `state`, the vocabulary's refusing `rules` with it; the
    refusals are sentences, empty where the draft would be accepted."""
    try:
        parsed = rec.parse(text)
    except rec.Malformed as exc:
        number = front_value(text, "spec")
        return None, ["Draft spec record %s: %s." % (number, exc)]
    return parsed, speclog.check_accept(state, parsed, rules=rules)


def cmd_propose(store, opts, out, err):
    drafting = bool(opts["statements"] or opts["retires"])
    if opts["renumber"] is not None:
        if any(opts[k] is not None for k in ("title", "area", "adr")) or drafting:
            raise Refusal("propose: --renumber takes no --title, --area, --adr, --statement "
                          "or --retires; nothing written")
        store.needed("propose --renumber")
        return _renumber(store, opts["renumber"], out, err)
    if opts["title"] is None or opts["area"] is None:
        raise Refusal("propose: a draft needs --title and --area; nothing written")
    title = one_line(opts["title"], "propose", "--title")
    area = one_line(opts["area"], "propose", "--area")
    statements = [flag_value(value, "propose", "--statement") for value in opts["statements"]]
    retires = [flag_value(value, "propose", "--retires") for value in opts["retires"]]
    date = today()
    rules, codes = vocabulary(store, "propose") if drafting else ([], [])
    parsed = None
    if not store.exists():
        from_component(store, "propose")
    with held(store, "propose", err):
        first = not store.exists()
        number = next_number(store)
        draft = os.path.join(store.drafts, "%04d-%s.md" % (number, slug(title)))
        lines = statement_lines(number, statements, retires) if drafting else None
        text = skeleton(number, title, area, date, opts["adr"], lines)
        if drafting:
            state = speclog._fold({}, []) if first else state_of(store, "propose")
            parsed, refusals = check_draft(state, text, rules)
            if refusals:
                raise Refusal("propose: %s Nothing written." % " ".join(refusals), "refused",
                              exit=1)
        texts = [(draft, text)]
        union = False
        if first:
            texts.append((store.view, speclog.live_view(FIRST_VIEW, speclog._fold({}, []))))
            union = covered(store)
            if not union:
                texts.extend(merge_line(store))
        made = make_folders(store, (store.spec, store.drafts), "propose")
        try:
            commit_texts(texts)
        except BaseException:
            remove_folders(made)
            raise
    if first and union:
        reqlint.write(out, "propose: made the spec store at %s: %s and %s/; %s already merges "
                      "by union, so no %s was written\n"
                      % (shown(store.top), VIEW, FOLDER, shown(log_path(store)), ATTRIBUTES))
    elif first:
        reqlint.write(out, "propose: made the spec store at %s: %s, %s/ and the merge line "
                      "in %s\n" % (shown(store.top), VIEW, FOLDER, ATTRIBUTES))
    reqlint.write(out, "propose: wrote %s, draft spec record %d; its number is provisional "
                  "until accept or reject logs it\n" % (store.rel(draft), number))
    if parsed is not None:
        reqlint.write(err, "".join(statement_warnings("propose", parsed, codes)))
    return 0


def _renumber(store, number, out, err):
    verb = "propose --renumber"
    main_tree_only(store, verb)
    with held(store, "propose", err):
        draft = draft_of(store, number, verb)
        if draft is None:
            raise Refusal("%s: no draft spec record %d is in %s/%s/; nothing written"
                          % (verb, number, FOLDER, DRAFTS), "no_draft")
        text = read_text(draft)
        if _holds_coverage(text):
            raise Refusal("%s: draft spec record %d holds a `## %s` section, which only "
                          "`agentik spec adopt` writes; nothing written"
                          % (verb, number, rec.COVERAGE))
        key = front_value(text, "spec")
        if key is None or not rec.NUMBER.match(key) or int(key) != number:
            raise Refusal("%s: the draft %s holds `spec: %s`, and its name holds spec record "
                          "%d; make them agree first; nothing written"
                          % (verb, store.rel(draft), shown((key or "")[:40]), number))
        new = next_number(store)
        name = os.path.basename(draft)
        moved = os.path.join(store.drafts, "%04d%s" % (new, name[len(
            LEADING.match(name).group(1)):]))
        commit_texts([(moved, renumbered(text, number, new))])
        _unlink(draft, "propose", err)
    reqlint.write(out, "propose: draft spec record %d is now spec record %d, at %s\n"
                  % (number, new, store.rel(moved)))
    return 0


def _holds_coverage(text):
    fenced = False
    for line in rec._lines(text):
        bare = rec._bare(line)
        if rec.CODE_FENCE.match(bare):
            fenced = not fenced
        elif not fenced:
            match = rec.HEADING.match(bare)
            if match and match.group(1) == rec.COVERAGE:
                return True
    return False


def renumbered(text, old, new):
    """`text` with `spec: old` as `spec: new`, the heading `# Spec record old:` as
    `# Spec record new:`, each `- old.K` of `## Statements` as `- new.K` and the placeholder's
    number; every other byte kept, a parenthetical naming another record's statement among
    them."""
    lines = rec._lines(text)
    key = re.compile(r"^spec:[ \t]*%d[ \t]*(\r?\n)?$" % old)
    heading = "# Spec record %d:" % old
    added = re.compile(r"^- %d\.([1-9][0-9]*)(?=[ \t])" % old)
    fence, statements, titled = 0, False, False
    hint = PLACEHOLDER % old
    for index, line in enumerate(lines):
        bare = line.rstrip("\r\n")
        if fence < 2:
            fence += bare == rec.FENCE
            if key.match(line):
                lines[index] = "spec: %d%s" % (new, line[len(bare):])
            continue
        if not titled and line.strip():
            titled = True
            if line.startswith(heading):
                lines[index] = "# Spec record %d:%s" % (new, line[len(heading):])
                continue
        if rec.HEADING.match(bare):
            statements = bare.strip() == "## " + rec.STATEMENTS
        elif statements and added.match(line):
            lines[index] = added.sub(lambda m: "- %d.%s" % (new, m.group(1)), line)
        elif statements and bare == hint:
            lines[index] = PLACEHOLDER % new + line[len(bare):]
    return "".join(lines)


# accept


def named_twice(numbers):
    return ["Spec record %d is named twice in the batch." % n for n in dict.fromkeys(numbers)
            if numbers.count(n) > 1]


class Batch:
    """The drafts `numbers` checked in turn, each against the state the ones before it
    leave. `items` [(number, draft path, text, Record)]; `before` and `after` the states;
    `refusals` one sentence each. `texts` {number: text} stands in for a draft's bytes: a
    draft as `--except` cuts it."""

    def __init__(self, store, numbers, date, rules=None, texts=None):
        self.items, self.refusals = [], named_twice(numbers)
        self.before = self.after = state = state_of(store, "accept")
        if self.refusals:
            return
        records, events = dict(state.records), list(state.events)
        for number in numbers:
            draft = draft_of(store, number, "accept")
            if draft is None:
                self.refusals.append(
                    "Spec record %d is in the log already." % number if number in state.logged
                    else "Spec record %d's number is held already by a file in spec/." % number
                    if number in state.records else "No draft spec record %d is in %s/%s/."
                    % (number, FOLDER, DRAFTS))
                continue
            try:
                text = texts[number] if texts and number in texts else read_text(draft)
            except Refusal as exc:
                self.refusals.append("Spec record %d: %s." % (number, exc.message))
                continue
            name = os.path.basename(draft)
            if unfilled(text) is not None:
                self.refusals.append("Spec record %d still holds the skeleton's placeholder "
                                     "line; replace it with its statements." % number)
                continue
            try:
                parsed = rec.parse(text)
            except rec.Malformed as exc:
                self.refusals.append("Spec record %d: %s." % (number,
                                                             exc.at(store.rel(draft))))
                continue
            if parsed.number != number or not name.startswith("%04d-" % number):
                self.refusals.append("The draft %s must hold spec record %d and be named "
                                     "%04d-<slug>.md." % (store.rel(draft), number, number))
                continue
            found = speclog.check_accept(state, parsed, batch=set(numbers), rules=rules)
            if found:
                self.refusals += found
                continue
            records[number] = parsed
            events.append(speclog.record("accept", parsed, text, date))
            state = speclog._fold(records, events)
            self.items.append((number, draft, text, parsed))
        self.after = state


EXCEPT_NONE = "--except %s names no statement that a draft of the batch adds."
LEFT_OUT = "%s %s %s left out of spec record %d at its acceptance on %s."


def _said(idents):
    """`a`, `a and b`, `a, b and c`."""
    return ", ".join(idents[:-1]) + " and " + idents[-1] if len(idents) > 1 else idents[0]


class Cut:
    """The drafts `numbers` with each `--except N.K` line cut. `texts` {N: the cut text};
    `numbers` the records still accepted; `empty` the records left with no added statement,
    whose drafts stay as they are; `left` [(N, N.K, the line's text after `- N.K`,
    sentence)]; `retired` {N: [each `retires A.B` line the new draft takes]}; `records`
    {N: Record} of each record cut in part; `listed` [(first, rest)] of each `left in a
    draft:` line of the preview, in the batch's order. A Refusal for a value that is no
    `N.K` (exit 2) and for a cut the batch cannot take (exit 1)."""

    def __init__(self, store, numbers, excepted):
        twice = named_twice(numbers)
        if twice:
            # a number named twice is refused before any fault of a cut
            raise Refusal("accept: %s Nothing written." % " ".join(twice), "refused", exit=1)
        self.texts, self.empty, self.left, self.records = {}, [], [], {}
        self.retired, self.listed = {}, []
        named = []
        for raw in excepted:
            match = rec.IDENT.match(raw.strip())
            if not match:
                raise Refusal("accept: --except %r is not a statement id N.K; nothing written"
                              % raw)
            if match.group(0) not in named:
                named.append(match.group(0))
        parsed, faults = {}, {}
        for number in dict.fromkeys(numbers) if named else ():
            draft = draft_of(store, number, "accept")
            if draft is None:
                continue
            try:
                text = read_text(draft)
                parsed[number] = (text, rec.parse(text))
            except Refusal as exc:
                faults[number] = exc.message
            except rec.Malformed as exc:
                faults[number] = exc.at(store.rel(draft))
        refusals = []
        for ident in named:
            number = int(ident.split(".")[0])
            if number in faults:
                # the draft's own fault, not a statement it lacks
                refusals.append("--except %s: Spec record %d: %s." % (ident, number,
                                                                      faults[number]))
            elif number not in parsed or ident not in parsed[number][1].adds:
                refusals.append(EXCEPT_NONE % ident)
        if refusals:
            raise Refusal("accept: %s Nothing written." % " ".join(refusals), "refused",
                          exit=1)
        for number, (text, record) in parsed.items():
            ops = [op for op in record.operations if op.adds in named]
            if not ops:
                continue
            lines = rec._lines(text)
            gone = {op.line - 1 for op in ops}
            # a `retires A.B` line is no kept statement's, so it goes with the cut ones; a
            # `(rewords A.B)` or `(replaces A.B)` tail stays with its own statement
            retires = [op for op in record.operations if op.kind in ("retires", "unbuilt")]
            retired = [rec._bare(lines[op.line - 1])[len("- "):] for op in retires]
            self.listed += [(op.adds, op.sentence) for op in ops] + [
                tuple(line.split(" ", 1)) for line in retired]
            if len(ops) == len(record.adds):
                # removals alone are not accepted: its draft stays as it is, `retires` lines
                # and all
                self.empty.append(number)
                continue
            gone |= {op.line - 1 for op in retires}
            self.texts[number] = "".join(line for i, line in enumerate(lines) if i not in gone)
            self.records[number] = record
            self.left += [(number, op.adds, rec._bare(lines[op.line - 1])[
                len("- %s" % op.adds):], op.sentence) for op in ops]
            self.retired[number] = retired
        self.numbers = [n for n in numbers if n not in self.empty]
        if not self.numbers:
            raise Refusal("accept: every spec record of the batch is left with no added "
                          "statement; nothing written", "refused", exit=1)

    def drafts(self, store, batch, rules, date):
        """[(path, text, [each line said of it])]: one new draft for each record a statement
        was cut from, in ascending order, numbered from `next_number`, each one that
        `accept` takes on the state `batch` leaves; a Refusal where one would not be."""
        made, number = [], next_number(store)
        for old in sorted(self.records):
            record = self.records[old]
            mine = [item for item in self.left if item[0] == old]
            idents = [ident for _n, ident, _rest, _s in mine]
            lines = ["- %d.%d%s" % (number, k, rest)
                     for k, (_n, _ident, rest, _s) in enumerate(mine, 1)]
            lines += ["- " + line for line in self.retired.get(old, ())]
            text = skeleton(number, record.title, record.area, date, record.adr, lines)
            _parsed, refused = check_draft(batch.after, text, rules)
            if refused:
                raise Refusal("accept: the draft for the statements left out of spec record "
                              "%d would be refused: %s Nothing written."
                              % (old, " ".join(refused)), "refused", exit=1)
            place = os.path.join(store.drafts, "%04d-%s.md" % (number, slug(record.title)))
            said = [LEFT_OUT % ("Statement" if len(idents) == 1 else "Statements",
                                _said(idents), "was" if len(idents) == 1 else "were", old,
                                date)]
            said += ["Left in draft spec record %d: %d.%d (was %s) %s"
                     % (number, number, k, ident, sentence)
                     for k, (_n, ident, _r, sentence) in enumerate(mine, 1)]
            said += ["Left in draft spec record %d: %s (was in spec record %d)"
                     % (number, line, old) for line in self.retired.get(old, ())]
            made.append((place, text, said))
            number += 1
        return made

    def say(self):
        """One line for each record left with no added statement."""
        return "".join("Not accepted: spec record %d, every statement it adds left out; its "
                       "draft stays as it is.\n" % number for number in self.empty)


def with_keys(text, date, source):
    """`text` with `date` set and `source` set after it, a `source` it lacks added on the
    line after `date`; every other byte kept."""
    lines = rec._lines(text)
    close = next(i for i in range(1, len(lines)) if rec._bare(lines[i]) == rec.FENCE)

    def ending(line):
        return line[len(line.rstrip("\r\n")):] or "\n"
    at = {}
    for index in range(1, close):
        match = rec.KEY.match(rec._bare(lines[index]))
        if match:
            at.setdefault(match.group(1), index)
    lines[at["date"]] = "date: %s%s" % (date, ending(lines[at["date"]]))
    if "source" in at:
        lines[at["source"]] = "source: %s%s" % (source, ending(lines[at["source"]]))
    else:
        lines.insert(at["date"] + 1, "source: %s%s" % (source, ending(lines[at["date"]])))
    return "".join(lines)


def log_text(store, events):
    old = read_text(store.log) if os.path.exists(store.log) else ""
    if old and not old.endswith("\n"):
        old += "\n"
    return old + "".join(speclog.line(event) + "\n" for event in events)


def accepted_texts(store, batch, source, date):
    """Every (path, text) the acceptance of `batch` writes, in order: the records, the
    earlier records it leaves superseded, the log, then `SPEC.md` where it changes."""
    state, texts, events = batch.after, [], []
    for number, draft, text, _parsed in batch.items:
        moved = rec.with_status(with_keys(text, date, source), state.status(number))
        texts.append((os.path.join(store.spec, os.path.basename(draft)), moved))
        events.append(speclog.record("accept", rec.parse(moved), moved, date, source))
    for name, data, parsed in speclog._files(store.spec):
        number = getattr(parsed, "number", None)
        if number in batch.before.logged and parsed.status in ("accepted", "imported") and \
                state.status(number) == "superseded":
            texts.append((os.path.join(store.spec, name),
                          rec.with_status(data.decode("utf-8"), "superseded")))
    texts.append((store.log, log_text(store, events)))
    old = read_text(store.view)
    view = speclog.live_view(old, state)
    if view != old:
        texts.append((store.view, view))
    return texts


def _removal(kind, by, number):
    return {"rewords": "reworded as %s" % by, "replaces": "replaced by %s" % by,
            "unbuilt": "retired by spec record %d, unbuilt" % number}.get(
                kind, "retired by spec record %d" % number)


def recorded(batch):
    lines = ["Recorded: %s.\n" % ", ".join("spec record %d" % item[0] for item in batch.items)]
    for _number, _draft, _text, parsed in batch.items:
        lines += ["  %s added: %s\n" % item for item in parsed.adds.items()]
        lines += ["  %s removed: %s\n" % (old, _removal(kind, by, parsed.number))
                  for old, (kind, by) in parsed.removes.items()]
    return "".join(lines)


def statement_warnings(verb, parsed, codes=()):
    """One `<verb>: warning:` line for each warning of each statement `parsed` adds: the
    precision check's, then each session code of the vocabulary's warning rules `codes`."""
    return ["%s: warning: statement %s: %s\n" % (verb, ident, warning)
            for ident, sentence in parsed.adds.items()
            for warning in rec.precise(sentence)[1] + vocab.session_codes(sentence, codes)]


def warnings_of(batch, codes=()):
    return [line for _n, _d, _t, parsed in batch.items
            for line in statement_warnings("accept", parsed, codes)]


def _noted(line, notes):
    return line + ("  [%s]" % "; ".join(notes) if notes else "") + "\n"


def batch_text(store, batch, codes=(), left=()):
    items = batch.items
    count = sum(len(parsed.adds) for _, _, _, parsed in items)
    lines = ["Accept: %d spec record%s, %d statement%s.\n" % (
        len(items), "" if len(items) == 1 else "s", count, "" if count == 1 else "s")]
    wide = max([len(ident) for item in items for ident in item[3].adds] or [0])
    for number, _draft, _text, parsed in items:
        lines.append(_noted("spec record %d %s (%s)" % (number, parsed.title, parsed.area),
                            vocab.session_codes(parsed.title, codes)))
        for ident, sentence in parsed.adds.items():
            notes = rec.precise(sentence)[1] + vocab.session_codes(sentence, codes)
            lines.append(_noted("  %-*s %s" % (wide, ident, sentence), notes))
        removals = ["%s %s%s" % ("retires" if kind == "unbuilt" else kind, old,
                                 " (unbuilt)" if kind == "unbuilt" else "")
                    for old, (kind, _by) in parsed.removes.items()]
        if removals:
            lines.append("  %s\n" % "; ".join(removals))
    lines += ["left in a draft: %s %s\n" % pair for pair in left]
    old = read_text(store.view)
    new = speclog.live_view(old, batch.after)
    if new == old:
        lines.append("%s: no change\n" % VIEW)
    else:
        lines += [line if line.endswith("\n") else line + "\n" for line in
                  difflib.unified_diff(rec._lines(old), rec._lines(new), VIEW,
                                       VIEW + " (after)")]
    return "".join(lines)


def cmd_accept(store, opts, out, err):
    numbers = opts["numbers"]
    if opts["preview"] and opts["source"] is not None:
        raise Refusal("accept: --preview writes nothing, so it takes no --source")
    if not opts["preview"] and opts["source"] is None:
        raise Refusal("accept: name who accepted with --source, or print the batch with "
                      "--preview; nothing written")
    if not numbers:
        raise Refusal("accept: name one or more draft numbers; nothing written")
    store.needed("accept")
    date = today()
    rules, codes = vocabulary(store, "accept")
    excepted = opts["excepted"]
    if opts["preview"]:
        sound(store, "accept")
        cut = Cut(store, numbers, excepted)
        batch = Batch(store, cut.numbers, date, rules, cut.texts)
        if batch.refusals:
            raise Refusal("accept: %s Nothing written." % " ".join(batch.refusals),
                          "refused", exit=1)
        reqlint.write(out, batch_text(store, batch, codes, cut.listed) + cut.say())
        allocation_check(store, batch, err, batch.after)
        return 0
    source = one_line(opts["source"], "accept", "--source")
    main_tree_only(store, "accept")
    with held(store, "accept", err):
        sound(store, "accept")
        cut = Cut(store, numbers, excepted)
        batch = Batch(store, cut.numbers, date, rules, cut.texts)
        if batch.refusals:
            raise Refusal("accept: %s Nothing written." % " ".join(batch.refusals),
                          "refused", exit=1)
        drafts = cut.drafts(store, batch, rules, date)
        commit_texts(accepted_texts(store, batch, source, date)
                     + [(path, text) for path, text, _said in drafts])
        for _number, draft, _text, _parsed in batch.items:
            _unlink(draft, "accept", err)
    reqlint.write(out, recorded(batch) + "".join(
        line + "\n" for _path, _text, said in drafts for line in said) + cut.say())
    reqlint.write(err, "".join(warnings_of(batch, codes)))
    list_gates(store, "accept", out, err)
    allocation_check(store, batch, err)
    return 0


# reject


def cmd_reject(store, opts, out, err):
    numbers = opts["numbers"]
    if len(numbers) != 1:
        raise Refusal("reject: name one draft number; nothing written")
    if opts["reason"] is None:
        raise Refusal("reject: say why with --reason; nothing written")
    reason = one_line(opts["reason"], "reject", "--reason")
    number = numbers[0]
    store.needed("reject")
    main_tree_only(store, "reject")
    date = today()
    with held(store, "reject", err):
        sound(store, "reject")
        state = state_of(store, "reject")
        draft = draft_of(store, number, "reject")
        if draft is None:
            raise Refusal("reject: %s Nothing written." % (
                "Spec record %d is in the log already." % number if number in state.logged
                else "No draft spec record %d is in %s/%s/." % (number, FOLDER, DRAFTS)),
                "refused", exit=1)
        text = read_text(draft)
        if _holds_coverage(text):
            raise Refusal("reject: Spec record %d holds a `## %s` section, which only "
                          "`agentik spec adopt` writes. Nothing written."
                          % (number, rec.COVERAGE), "refused", exit=1)
        try:
            parsed = rec.parse(text)
        except rec.Malformed as exc:
            text = unfilled(text)
            try:
                parsed = rec.parse(text) if text is not None else None
            except rec.Malformed:
                parsed = None
            if parsed is None:
                raise Refusal("reject: Spec record %d: %s. Nothing written."
                              % (number, exc.at(store.rel(draft))), "refused", exit=1)
        if parsed.number != number or not os.path.basename(draft).startswith("%04d-" % number):
            raise Refusal("reject: The draft %s must hold spec record %d and be named "
                          "%04d-<slug>.md. Nothing written."
                          % (store.rel(draft), number, number), "refused", exit=1)
        if number in state.logged:
            raise Refusal("reject: Spec record %d is in the log already. Nothing written."
                          % number, "refused", exit=1)
        if number in state.records:
            raise Refusal("reject: Spec record %d's number is held already by a file in spec/. "
                          "Nothing written." % number, "refused", exit=1)
        moved = rec.with_status(text, "rejected")
        event = speclog.record("reject", parsed, moved, date, source=reason)
        records = dict(state.records)
        records[number] = rec.parse(moved)
        after = speclog._fold(records, list(state.events) + [event])
        target = os.path.join(store.spec, os.path.basename(draft))
        texts = [(target, moved), (store.log, log_text(store, [event]))]
        old = read_text(store.view)
        view = speclog.live_view(old, after)
        if view != old:
            texts.append((store.view, view))
        commit_texts(texts)
        _unlink(draft, "reject", err)
    reqlint.write(out, "reject: spec record %d %s is rejected, at %s; its number stays taken\n"
                  % (number, parsed.title, store.rel(target)))
    list_gates(store, "reject", out, err)
    return 0


# render


def cmd_render(store, opts, out, err):
    store.needed("render")
    if opts["check"]:
        found = problems(store)
        if found:
            reqlint.write(out, "".join(problem + "\n" for problem in found))
            reqlint.write(err, "render: %d problem%s\n" % (len(found),
                                                          "" if len(found) == 1 else "s"))
            return 1
        return 0
    with held(store, "render", err):
        sound(store, "render", view=False)
        state = state_of(store, "render")
        old = read_text(store.view)
        view = speclog.live_view(old, state)
        if view != old:
            commit_texts([(store.view, view)])
            reqlint.write(out, "render: wrote %s\n" % VIEW)
        else:
            reqlint.write(out, "render: %s is current\n" % VIEW)
    list_gates(store, "render", out, err)
    return 0


# statements


def statements_answer(store, every, proof=None, err=None, cwd=None, state=None):
    """The `agentik.spec.statements/1` object of the store; empty lists where none. With
    `proof`, a list of result files, each statement gains `proof` (its word as `trace`
    prints it given those files, whether its record expects a proof, and its citing tests)
    and the object `results`, the count of files read; `trace`'s notes and problems go to
    `err`. A path a refusal of that read names is shown from `cwd` (the working folder where
    None). `state` stands in for the store's fold: the state a batch would leave."""
    repo = repo_name(store)
    answer = {"schema": SCHEMA, "ok": True, "tool": "spec", "repo": repo, "statements": []}
    if every:
        answer["removed"] = []
    if not store.exists():
        if proof is not None:
            from . import cucumber
            for given in proof:
                _traced(cucumber.read, given)
            answer["results"] = len(proof)
        return answer
    state = state_of(store, "statements") if state is None else state
    proved = None
    if proof is not None:
        proved = _proof_view(store, proof, err, cwd)

    def removed_by(record, ident, kind):
        ops = [op for op in record.operations if op.adds == ident]
        return [old for op in ops for old in op.removes if op.kind == kind]
    for ident in sorted(state.live, key=ident_key):
        sentence, number, area = state.live[ident]
        record = state.records[number]
        answer["statements"].append({
            "repo": repo, "id": ident, "text": sentence, "record": number, "area": area,
            "adr": record.adr, "rewords": removed_by(record, ident, "rewords"),
            "replaces": removed_by(record, ident, "replaces")})
        if proved is not None:
            answer["statements"][-1]["proof"] = proved(ident, record)
    if every:
        added = {}
        for number in state.records:
            if state.logged.get(number) and state.status(number) != "rejected":
                for ident, sentence in state.records[number].adds.items():
                    added[ident] = (sentence, number)
        for ident in sorted(state.removed, key=_safe_key):
            kind, by, number = state.removed[ident]
            sentence, owner = added.get(ident, (None, None))
            record = state.records.get(owner)
            answer["removed"].append({
                "repo": repo, "id": ident, "text": sentence, "record": owner,
                "area": record.area if record else None, "adr": record.adr if record else None,
                "by": {"record": number, "kind": kind, "statement": by}})
    if proof is not None:
        answer["results"] = len(proof)
    return answer


def _traced(function, *args):
    """`function(*args)`, a refusal of `trace`'s read in the words `trace` gives it, under
    this verb's name."""
    try:
        return function(*args)
    except Refusal as exc:
        message = exc.message
        if message.startswith("trace: "):
            message = "statements: " + message[len("trace: "):]
        raise Refusal(message, exc.code, exc.exit)


def _proof_view(store, results, err, cwd=None):
    """The function from a statement in force and its record to its `proof` object, read
    with `trace`'s own functions; a path a refusal names is shown from `cwd`."""
    from . import trace
    _state, links, states, notes, problems = _traced(trace.proof_view, store.view, results,
                                                     cwd)
    if err is not None:
        for problem in problems:
            reqlint.write(err, trace.relative(problem, store.top) + "\n")
        for note in notes or ():
            reqlint.write(err, "statements: %s\n" % note)

    def proved(ident, record):
        word, tests, failed = trace.proof_of(ident, links, states)
        return {"state": word, "expected": record.proof != "none",
                "tests": [{"path": path, "line": line, "failed": bad}
                          for path, line, bad in trace.tested(tests, store.top, failed)]}
    return proved


def _safe_key(ident):
    return ident_key(ident) if rec.IDENT.match(ident) else (0,)


def cmd_statements(store, opts, out, err):
    if not opts["json"]:
        raise Refusal("statements: prints one JSON object alone; run `agentik spec statements "
                      "--json`")
    if opts["results"] and not opts["proof"]:
        raise Refusal("statements: --results reads with --proof; agentik spec statements "
                      "--help")
    proof = list(opts["results"]) if opts["proof"] else None
    reqlint.write(out, json.dumps(statements_answer(store, opts["all"], proof, err),
                                  ensure_ascii=True) + "\n")
    return 0


# The command line


# The options a verb takes any number of times, each value kept in order in a list.
REPEATED = {"propose": {"--statement": "statements", "--retires": "retires"},
            "accept": {"--except": "excepted"}, "statements": {"--results": "results"}}
OPTIONS = {
    "propose": ({"--title": "title", "--area": "area", "--adr": "adr",
                 "--renumber": "renumber", "--repo": "repo"}, {}, False),
    "accept": ({"--source": "source", "--repo": "repo"}, {"--preview": "preview"}, True),
    "reject": ({"--reason": "reason", "--repo": "repo"}, {}, True),
    "render": ({"--repo": "repo"}, {"--check": "check"}, False),
    "statements": ({"--repo": "repo"}, {"--json": "json", "--all": "all", "--proof": "proof"},
                   False),
    "adopt": ({"--repo": "repo"}, {"--preview": "preview"}, "file"),
}


def cmd_adopt(store, opts, out, err):
    from . import adopt
    return adopt.cmd_adopt(store, opts, out, err)


VERBS = {"propose": cmd_propose, "accept": cmd_accept, "reject": cmd_reject,
         "render": cmd_render, "statements": cmd_statements, "adopt": cmd_adopt}


def _next_value(verb, name, words):
    """The value of option `name` given without `=`: the next word, taken from `words`. A
    next word that starts with `--` is another option, not a value; `--name=VALUE` holds such
    a value."""
    if not words:
        raise Refusal("%s: %s needs a value; agentik spec %s --help" % (verb, name, verb))
    if words[0].startswith("--"):
        raise Refusal("%s: %s needs a value and the next word is `%s`; write %s=VALUE for a "
                      "value that starts with `--`; agentik spec %s --help"
                      % (verb, name, reqlint.shown(words[0]), name, verb))
    return words.pop(0)


def parse_args(verb, argv):
    valued, flags, takes_numbers = OPTIONS[verb]
    repeated = REPEATED.get(verb, {})
    opts = {name: None for name in valued.values()}
    opts.update({name: [] for name in repeated.values()})
    opts.update({name: False for name in flags.values()})
    opts["numbers"], opts["file"] = [], None
    words = list(argv)
    while words:
        word = words.pop(0)
        name, value = word, None
        if word.startswith("--") and "=" in word:
            name, value = word.split("=", 1)
        if name in repeated:
            if value is None:
                value = _next_value(verb, name, words)
            opts[repeated[name]].append(value)
        elif name in valued:
            key = valued[name]
            if opts[key] is not None:
                raise Refusal("%s: %s is given twice; agentik spec %s --help" % (verb, name, verb))
            if value is None:
                value = _next_value(verb, name, words)
            opts[key] = value
        elif name in flags and value is None:
            if opts[flags[name]]:
                raise Refusal("%s: %s is given twice; agentik spec %s --help" % (verb, name, verb))
            opts[flags[name]] = True
        elif word.startswith("-"):
            raise Refusal("%s: no option `%s`; agentik spec %s --help"
                          % (verb, reqlint.shown(word), verb))
        elif takes_numbers is True and rec.NUMBER.match(word):
            opts["numbers"].append(int(word))
        elif takes_numbers == "file" and opts["file"] is None:
            opts["file"] = word
        else:
            raise Refusal("%s: `%s` is not %s; agentik spec %s --help"
                          % (verb, reqlint.shown(word), "a spec record number of at most 9 "
                             "digits" if takes_numbers is True else "an option", verb))
    for key in ("adr", "renumber"):
        if opts.get(key) is not None:
            if not rec.NUMBER.match(opts[key]):
                raise Refusal("%s: --%s takes a number from 1 of at most 9 digits; nothing "
                              "written" % (verb, key))
            opts[key] = int(opts[key])
    return opts


def main(verb, argv, out, err, env=None):
    """Run `verb` with `argv`; the exit code."""
    global _ENV
    _ENV = os.environ if env is None else env
    opts = None
    try:
        opts = parse_args(verb, argv)
        store = place(opts["repo"])
        return VERBS[verb](store, opts, out, err)
    except Refusal as exc:
        if verb == "statements" and opts is not None and opts["json"]:
            reqlint.write(out, json.dumps({
                "schema": SCHEMA, "ok": False, "tool": "spec",
                "error": {"code": exc.code, "message": exc.message,
                          "remedy": "agentik spec render --check"
                          if exc.code == "bad_store" else None}}, ensure_ascii=True) + "\n")
        message = exc.message
        if not message.startswith(verb + ":") and not message.startswith(verb + " "):
            message = "%s: %s" % (verb, message)
        reqlint.write(err, message + "\n")
        return exc.exit
