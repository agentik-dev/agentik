"""Row qa3-decisions-recovery: the redo journal of a format-2 write, and `render --repair`.

R1: a format-2 write passes `commit_texts` the journal path of its records folder,
`<records>/.new.journal`, beside that folder's `.new.lock`. Every temp file is written and
fsynced first; then the journal, one JSON object naming each target with its temp file and
the sha256 of the bytes written, and each draft the write removes with the sha256 of its
bytes, is written to its own temp file, fsynced, renamed into place and its folder fsynced;
then the targets are replaced, the drafts removed (R2), and the journal removed. A stop
between two replacements leaves the journal, which names what is left to do.

R3: the hold of a format-2 write refuses, writing nothing, while the journal is there.
R4: `render --repair` reads it under R5's bounds, checks every entry before it acts on any,
completes the write, removes stray temp files 60 s old or older from the folders a write of
the ledger writes in, and removes the log lines a `merge=union` merge wrote twice (R6).

Row qa3-decisions-recovery-2, R1: a journal is acted on only where every target, temp file
and removal is a file a format-2 write of the ledger on the command line makes (`Bounds`),
and none is an edit-gates list; else it is refused whole before any file it names is read.
R2: a repair that would change an edit-gated file calls `confirm` once, the batch `accept`'s
terminal code, before its first replacement. R3: `problem` reads a journal as the repair would.
"""

import contextlib
import fnmatch
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata

from .common import TEMP_PREFIX, Refusal, file_mode, held

__all__ = ["NAME", "SCHEMA", "Fault", "path_of", "digest", "stage", "load", "check",
           "refuse_stopped", "hold", "problem", "complete", "strays", "sweep", "deduplicated"]

NAME = ".new.journal"
SCHEMA = "agentik.decisions.journal/1"
# R5: the journal's bounds
MAX_BYTES = 1048576
MAX_ENTRIES = 4096
KEYS = ("schema", "pid", "files", "removes")
FILE_KEYS = ("target", "temp", "sha256")
REMOVE_KEYS = ("path", "sha256")
HEX = re.compile(r"[0-9a-f]{64}\Z")
BREAKS = re.compile("[\x00-\x1f\x7f\x85\u2028\u2029]")
# R4 step 2: the age at which a temp file the journal does not name is a stray
STRAY_AGE = 60
REPAIR = "agentik decisions render --repair"
# macOS APFS firmlink root and Darwin `_PC_CASE_SENSITIVE` (11 in <sys/unistd.h>)
FIRMLINK = "/System/Volumes/Data"
DARWIN_CASE_SENSITIVE = 11


class Fault(ValueError):
    """R5: the first fault of a journal, one phrase."""


def _now():
    return time.time()


def path_of(home):
    """The journal of the records folder `home`, beside its `.new.lock`."""
    return os.path.join(home, NAME)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def _fsync_folder(folder):
    """The folder's entries made durable; a system that cannot fsync a folder is passed."""
    try:
        fd = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def stage(journal, files, removes):
    """R1 step 2 (first half): write the journal to its own temp file beside `journal`,
    fsync it and set its mode; return its temp path. Removes the temp file on any error
    before returning."""
    text = json.dumps({"schema": SCHEMA, "pid": os.getpid(),
                       "files": [{"target": t, "temp": p, "sha256": s} for t, p, s in files],
                       "removes": [{"path": p, "sha256": s} for p, s in removes]},
                      ensure_ascii=True) + "\n"
    folder = os.path.dirname(journal)
    fd, temp = tempfile.mkstemp(prefix=TEMP_PREFIX, dir=folder)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(text.encode("ascii"))
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp, file_mode(journal))
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise
    return temp


def _unique(pairs):
    found = {}
    for key, value in pairs:
        if key in found:
            raise Fault("holds the key %r twice" % key)
        found[key] = value
    return found


def _constant(name):
    raise Fault("holds NaN or Infinity")


def _keys(found, keys, where):
    if not isinstance(found, dict):
        raise Fault("%s is not an object" % where)
    extra = [key for key in found if key not in keys]
    if extra:
        raise Fault("%s holds an unknown key %r" % (where, extra[0]))
    missing = [key for key in keys if key not in found]
    if missing:
        raise Fault("%s has no key %r" % (where, missing[0]))


def _path(value, where):
    if not isinstance(value, str):
        raise Fault("%s is not a string" % where)
    if BREAKS.search(value):
        raise Fault("%s holds a control character" % where)
    if not os.path.isabs(value):
        raise Fault("%s is relative" % where)
    if value != os.path.normpath(value) or value.startswith("//"):
        raise Fault("%s is not in normal form" % where)
    return value


def _sha(value, where):
    if not isinstance(value, str) or not HEX.match(value):
        raise Fault("%s is not 64 lowercase hex characters" % where)
    return value


def check(data):
    """R5: (files [(target, temp, sha256)], removes [(path, sha256)]) of the journal's bytes
    `data`, or the first Fault."""
    if len(data) > MAX_BYTES:
        raise Fault("is over 1,048,576 B")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Fault("is not UTF-8")
    try:
        found = json.loads(text, object_pairs_hook=_unique, parse_constant=_constant)
    except Fault:
        raise
    except (ValueError, RecursionError):
        raise Fault("is not one JSON object")
    if not isinstance(found, dict):
        raise Fault("is not one JSON object")
    _keys(found, KEYS, "the journal")
    if found["schema"] != SCHEMA:
        raise Fault("schema is not %s" % SCHEMA)
    if type(found["pid"]) is not int:
        raise Fault("pid is not an integer")
    for part in ("files", "removes"):
        if not isinstance(found[part], list):
            raise Fault("%s is not a list" % part)
        if len(found[part]) > MAX_ENTRIES:
            raise Fault("%s holds more than 4,096 entries" % part)
    files, removes, targets, temps, gone = [], [], set(), set(), set()
    for index, entry in enumerate(found["files"]):
        where = "files[%d]" % index
        _keys(entry, FILE_KEYS, where)
        target = _path(entry["target"], where + ".target")
        temp = _path(entry["temp"], where + ".temp")
        if os.path.dirname(temp) != os.path.dirname(target):
            raise Fault("%s.temp is not in its target's folder" % where)
        if not os.path.basename(temp).startswith(TEMP_PREFIX):
            raise Fault("%s.temp is not named %s*" % (where, TEMP_PREFIX))
        files.append((target, temp, _sha(entry["sha256"], where + ".sha256")))
        if target in targets:
            raise Fault("names the target %s twice" % target)
        if temp in temps:
            raise Fault("names the temp file %s twice" % temp)
        targets.add(target)
        temps.add(temp)
    for index, entry in enumerate(found["removes"]):
        where = "removes[%d]" % index
        _keys(entry, REMOVE_KEYS, where)
        path = _path(entry["path"], where + ".path")
        removes.append((path, _sha(entry["sha256"], where + ".sha256")))
        if path in targets:
            raise Fault("names %s as a target and a removal" % path)
        if path in gone:
            raise Fault("names the removal %s twice" % path)
        gone.add(path)
    return files, removes


def load(journal):
    """R5: `check` of the journal at `journal`, read with no link followed: a link, a folder
    or any other file that is not regular is a Fault."""
    return check(_read(journal))


def _read(journal):
    """R5: the bytes of the journal at `journal`, read with no link followed."""
    try:
        found = os.lstat(journal)
    except OSError as exc:
        raise Fault("cannot be read (%s)" % (exc.strerror or exc))
    if not stat.S_ISREG(found.st_mode):
        raise Fault("is not a regular file")
    if found.st_size > MAX_BYTES:
        raise Fault("is over 1,048,576 B")
    try:
        fd = os.open(journal, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as handle:
            data = handle.read(MAX_BYTES + 1)
    except OSError as exc:
        raise Fault("cannot be read (%s)" % (exc.strerror or exc))
    return data


def _shown(path):
    from .ledger import display
    return display(path)


def refuse_stopped(home, verb):
    """R3: a Refusal naming the journal and the repair when `home` holds one."""
    journal = path_of(home)
    if os.path.lexists(journal):
        raise Refusal("%s: %s holds a stopped write; `%s` completes it; nothing written"
                      % (verb, _shown(journal), REPAIR))


@contextlib.contextmanager
def hold(home, lock, wait, err, verb):
    """R3: `common.held` on the records folder's lock, refused while its journal is there."""
    with held(os.path.join(home, lock), wait, err):
        refuse_stopped(home, verb)
        yield


def problem(home, cwd=None, bounds=None):
    """R3: the one problem `problems_of` lists for a journal in `home`, or None.
    qa3-decisions-recovery-2 R3: with `bounds`, the journal is read as the repair reads it,
    and no file it names is read: one R1 refuses is named so, and one whose completion R2
    would ask for says that the repair asks at the person's own terminal."""
    from .ledger import display
    journal = path_of(home)
    if not os.path.lexists(journal):
        return None
    try:
        files, removes = load(journal)
    except Fault as exc:
        return "%s: a stopped write whose journal %s; %s names it" % (
            display(journal, cwd), exc, REPAIR)
    tail = ""
    if bounds is not None:
        try:
            bounds.screen(files, removes)
        except Outside as exc:
            fault = bounds.said(exc.path, cwd)
        except Fault as exc:
            fault = str(exc)
        except OSError as exc:
            fault = "a folder it names cannot be read (%s)" % (exc.strerror or exc)
        else:
            fault = None
        if fault is not None:
            return ("%s: a stopped write whose journal render --repair refuses: %s; read it and "
                    "remove it by hand" % (display(journal, cwd), fault))
        pending = [target for target, temp, _want in files if os.path.lexists(temp)] + \
            [path for path, _want in removes if os.path.lexists(path)]
        if any(bounds.gated(path) for path in pending):
            tail = " at a terminal of your own"
    return "%s: a stopped write of %d file%s; %s completes it%s" % (
        display(journal, cwd), len(files), "" if len(files) == 1 else "s", REPAIR, tail)


def _bytes_of(path):
    """The sha256 of the regular file at `path`, read with no link followed; None when absent."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode):
        raise Fault("%s is a symbolic link" % path)
    if not stat.S_ISREG(info.st_mode):
        raise Fault("%s is not a regular file" % path)
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "rb") as handle:
        return digest(handle.read())


def _strip_firmlink(path):
    """Strip macOS's `/System/Volumes/Data` firmlink prefix when present."""
    if path == FIRMLINK:
        return "/"
    if path.startswith(FIRMLINK + "/"):
        return path[len(FIRMLINK):]
    return path


def _check_no_symlink_parent(path):
    """B3: refuse any symbolic link in any parent directory of `path`."""
    parent = os.path.dirname(path)
    if _strip_firmlink(os.path.realpath(parent)) != _strip_firmlink(parent):
        raise Fault("%s has a symbolic link in its parent path" % path)
    cur = parent
    while True:
        try:
            info = os.lstat(cur)
        except FileNotFoundError:
            pass
        else:
            if stat.S_ISLNK(info.st_mode):
                raise Fault("%s has a symbolic link in its parent path" % path)
        up = os.path.dirname(cur)
        if up == cur:
            break
        cur = up


def _case_insensitive(folder, cache):
    """True when the volume holding existing directory `folder` is case-insensitive."""
    try:
        st = os.lstat(folder)
    except OSError:
        return False
    key = (st.st_dev, st.st_ino)
    if key in cache:
        return cache[key]
    result = None
    if sys.platform == "darwin":
        try:
            val = os.pathconf(folder, DARWIN_CASE_SENSITIVE)
            if val in (0, 1):
                result = (val == 0)
        except (OSError, ValueError):
            pass
    if result is None:
        dev = st.st_dev
        cur = folder
        while result is None:
            try:
                names = os.listdir(cur)
            except OSError:
                names = ()
            for name in names:
                if not name.isascii():
                    continue
                swapped = name.swapcase()
                if swapped == name:
                    continue
                try:
                    s1 = os.lstat(os.path.join(cur, name))
                except OSError:
                    continue
                if s1.st_dev != dev:
                    continue
                try:
                    s2 = os.lstat(os.path.join(cur, swapped))
                except FileNotFoundError:
                    result = False
                    break
                except OSError:
                    continue
                result = (s1.st_dev, s1.st_ino) == (s2.st_dev, s2.st_ino)
                break
            if result is not None:
                break
            up = os.path.dirname(cur)
            if up == cur:
                break
            try:
                if os.lstat(up).st_dev != dev:
                    break
            except OSError:
                break
            cur = up
    result = bool(result)
    cache[key] = result
    return result


def _path_identity(path, cache):
    """B2: canonical filesystem identity of `path`: `(st_dev, st_ino)` of the deepest
    existing ancestor plus normalized relative tail (NFC, and casefolded on case-insensitive
    volumes), with macOS `/System/Volumes/Data` firmlink stripping."""
    cur = path
    tail = []
    while True:
        try:
            st = os.lstat(cur)
            break
        except FileNotFoundError:
            up = os.path.dirname(cur)
            if up == cur:
                return (None, None, tuple(reversed(tail)))
            tail.append(os.path.basename(cur))
            cur = up
    if sys.platform == "darwin" and cur == FIRMLINK and tail:
        stripped = _strip_firmlink(path)
        if stripped != path:
            return _path_identity(stripped, cache)
    if not tail:
        return (st.st_dev, st.st_ino, ())
    tail.reverse()
    ci = _case_insensitive(cur, cache) if stat.S_ISDIR(st.st_mode) else False
    if ci:
        norm_tail = tuple(
            unicodedata.normalize("NFC", unicodedata.normalize("NFC", seg).casefold())
            for seg in tail)
    elif sys.platform == "darwin":
        norm_tail = tuple(unicodedata.normalize("NFC", seg) for seg in tail)
    else:
        norm_tail = tuple(tail)
    return (st.st_dev, st.st_ino, norm_tail)


GATES = "edit-gates"


def is_list(path):
    """qa3-decisions-recovery-2 R1: `path`'s last name is `edit-gates`, compared in NFC and
    case folded, wherever it is."""
    name = os.path.basename(os.path.normpath(path)) if path else ""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", name).casefold()) == GATES


class Outside(Fault):
    """qa3-decisions-recovery-2 R1: a path a journal names that is no file a write of the
    ledger makes."""

    def __init__(self, path):
        super().__init__(path)
        self.path = path


class Bounds:
    """qa3-decisions-recovery-2 R1: the files a format-2 write of one ledger makes, every one
    taken from the command line's ledger, never from a journal.

    `places` is [(folder, test(name), gated)]: a target whose real parent folder is, by file
    system identity (`_path_identity`), `folder`, with a name `test` accepts. `drafts` is the
    one folder a removal may name, a name ending `.md`. `files()` gives the files outside
    these that the repair computes itself (the tree's file, the file `--into` names), each
    gated; it is called only for a target no place takes. A target, temp file or removal is
    a regular file or absent, reached through no symbolic link, and never an edit-gates list."""

    def __init__(self, ledger, places, drafts, files=lambda: ()):
        self.ledger = ledger
        self._cache = {}
        self._places = [(self._id(os.path.realpath(folder)), test, gated)
                        for folder, test, gated in places]
        self._drafts = self._id(os.path.realpath(drafts))
        self._files_of = files
        self._files = None

    def _id(self, path):
        return _path_identity(path, self._cache)

    def _extra(self):
        if self._files is None:
            self._files = [self._id(os.path.realpath(path)) for path in self._files_of()
                           if path]
        return self._files

    def _sound(self, path):
        """Outside unless `path` is no list and is absent or regular; a link in it is R5's
        own Fault, in R5's words, found here before any file is read."""
        if is_list(path):
            raise Outside(path)
        try:
            _check_no_symlink_parent(path)
        except OSError:
            raise Outside(path)
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            return
        except OSError:
            raise Outside(path)
        if stat.S_ISLNK(info.st_mode):
            raise Fault("%s is a symbolic link" % path)
        if not stat.S_ISREG(info.st_mode):
            raise Outside(path)

    def kind(self, path):
        """(gated by its name, a draft) of the target `path`; Outside where no write of the
        ledger makes it."""
        self._sound(path)
        parent, name = self._id(os.path.dirname(path)), os.path.basename(path)
        for folder, test, gated in self._places:
            if folder == parent and test(name):
                return gated, folder == self._drafts
        if self._id(path) in self._extra():
            return True, False
        raise Outside(path)

    def screen(self, files, removes):
        """R1 over every entry, in the journal's order, before any file it names is read:
        {path: gated by its name} of each target and removal; Outside on the first path no
        write of the ledger makes."""
        found = {}
        for target, temp, _want in files:
            found[target] = self.kind(target)[0]
            # R5 holds the temp file in its target's folder and names it TEMP_PREFIX*
            self._sound(temp)
        for path, _want in removes:
            self._sound(path)
            if self._id(os.path.dirname(path)) != self._drafts or \
                    not os.path.basename(path).endswith(".md"):
                raise Outside(path)
            found[path] = False
        return found

    def gated(self, path):
        """R2: `path`, a target or removal `screen` passed, is edit-gated: by its name, or by
        a line of its layer's list (`listed`)."""
        try:
            by_name = self.kind(path)[0]
        except Fault:
            by_name = True
        return by_name or listed(path)

    def said(self, path, cwd=None):
        from .ledger import display
        return "%s is not a file a write of %s makes" % (path, display(self.ledger, cwd))


# The session plugin's edit gate (`claude_session.instructionguard.LIST_CAP`, its eg1 R4)
# reads no line of a list longer than this and gates every file under the list's folder
# instead; the number is copied, since no plugin imports another's module.
LIST_CAP = 64 * 1024
GLOBSTAR = re.compile(r"(?<![^/])\*\*/")
GLOBSTARS = 6                       # more `**/` in one line than this counts as naming


def _folded(text):
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", text).casefold())


def _spellings(path):
    """R7: `path`'s absolute spelling and its real path, and, for each spelled inside a
    worktree `<member>/.claude/worktrees/<n>/`, `<member>/<rest>`, as the session's reader
    matches a worktree's file against the folder lists above its member."""
    found = [os.path.abspath(path), os.path.realpath(path)]
    for each in list(found):
        parts = each.split(os.sep)
        for i in range(len(parts) - 3):
            if _folded(parts[i + 1]) == ".claude" and _folded(parts[i + 2]) == "worktrees" \
                    and parts[i + 3]:
                found.append(os.sep.join(parts[:i + 1] + parts[i + 4:]))
    return list(dict.fromkeys(found))


def _lists(forms):
    """R7: [(a list file, the folders its lines are relative to)]: `.claude/edit-gates` in
    every folder above each spelling up to the root, and the user's list, whose folder is
    the home folder, by its spelling and its real path."""
    from . import render
    found = {}
    for form in forms:
        folder = os.path.dirname(form)
        while True:
            found.setdefault(os.path.join(folder, ".claude", GATES), set()).add(folder)
            up = os.path.dirname(folder)
            if up == folder:
                break
            folder = up
    home = os.path.expanduser("~").rstrip(os.sep)
    homes = {home, os.path.realpath(home)} if home else set()
    for owner in (render._owner_folder(), os.path.join(home or os.sep, ".claude")):
        found.setdefault(os.path.join(owner, GATES), set()).update(homes)
    return found


def _lines(gates):
    """The lines of the list `gates` that may name a file, [] where there is no list, or
    None where it cannot be ruled out: it exists and cannot be read, is no regular file, is
    not UTF-8, or is past LIST_CAP."""
    if not os.path.lexists(gates):
        return []
    try:
        fd = os.open(gates, os.O_RDONLY | os.O_NONBLOCK)   # a pipe never holds the read
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            raw = b""
            while len(raw) <= LIST_CAP:
                more = os.read(fd, LIST_CAP + 1 - len(raw))
                if not more:
                    break
                raw += more
        finally:
            os.close(fd)
        if len(raw) > LIST_CAP:
            return None
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    return [line.strip() for line in text.splitlines()
            if line.strip() and not line.strip().startswith("#")]


def _patterns(line, homes):
    """The forms R7 matches `line` in, folded, or None where a line cannot be ruled out (a
    brace list, too many `**/`): the line less a leading `./`; `~/` read against the home
    folder, and as relative to it; each `**/` matching no folder as well as any; an absolute
    line with no glob by its real path too, as the session's reader reads the user's list."""
    if "{" in line:
        return None
    while line.startswith("./"):
        line = line[2:]
    lines = {line}
    if line.startswith("~/"):
        lines.add(line[2:])
        lines.update(os.path.join(home, line[2:]) for home in homes)
    for each in list(lines):
        if each.startswith(os.sep) and not set("*?[").intersection(each):
            lines.add(os.path.realpath(each))
    out = set()
    for each in lines:
        pieces = GLOBSTAR.split(each)
        if len(pieces) - 1 > GLOBSTARS:
            return None
        for mask in range(2 ** (len(pieces) - 1)):
            joined = pieces[0]
            for i, piece in enumerate(pieces[1:]):
                joined += ("" if mask >> i & 1 else "**/") + piece
            out.add(_folded(joined))
    return out


def listed(path):
    """qa3-decisions-recovery-2 R7: a list that can reach `path` holds a line that may name
    it. The lists are `.claude/edit-gates` in every folder above `path`, along its absolute
    spelling and its real path, and the user's list. A line names it where, both sides in
    NFC and case folded, `fnmatch.fnmatchcase` matches the line against either spelling or
    either made relative to the folder that holds the list's `.claude` (the home folder for
    the user's list), `*` crossing `/`; a line holding `{` names it, and so does a list that
    cannot be ruled out (`_lines`). Wider than the session's reader on purpose: the repair
    asks too often, never too seldom."""
    forms = _spellings(path)
    home = os.path.expanduser("~").rstrip(os.sep)
    homes = {home, os.path.realpath(home)} if home else set()
    found = _lists(forms)
    for gates, bases in sorted(found.items()):
        if _names(_lines(gates), bases, forms, homes):
            return True
    # hq's ruling at build 2: `main`'s committed list of each checkout whose top is a folder
    # above `path`, a list of that top's folder, as the session's reader unions the two
    tops = sorted({os.path.dirname(os.path.dirname(gates)) for gates in found
                   if os.path.basename(os.path.dirname(gates)) == ".claude"})
    for top in tops:
        if os.path.lexists(os.path.join(top, ".git")) and \
                _names(_main_lines(top), {top}, forms, homes):
            return True
    return False


def _names(lines, bases, forms, homes):
    """R7: True where `lines`, a list's lines relative to each of `bases`, may name a file
    spelled as `forms`; None, a list that cannot be ruled out, names it."""
    if lines is None:
        return True
    if not lines:
        return False
    names = {_folded(form) for form in forms}
    for base in bases:
        for form in forms:
            if form.startswith(base.rstrip(os.sep) + os.sep):
                names.add(_folded(form[len(base.rstrip(os.sep)) + 1:]))
    for line in lines:
        patterns = _patterns(line, homes)
        if patterns is None:
            return True
        if any(name == pattern or fnmatch.fnmatchcase(name, pattern)
               for pattern in patterns for name in names):
            return True
    return False


MAIN_LIST = "refs/heads/main:.claude/" + GATES
# git's words, under LC_ALL=C, where the ref or the path is absent or no repository holds the
# folder: no lines then; any other failure cannot be ruled out
MAIN_ABSENT = ("fatal: invalid object name 'refs/heads/main'",
               "fatal: path '.claude/%s' does not exist in 'refs/heads/main'" % GATES,
               "fatal: not a git repository (or any of the parent directories)")


def _main_lines(top):
    """The lines of `refs/heads/main:.claude/edit-gates` in the repository of `top`, by one
    `git show` through the plugin's own bounded git call, git's repository variables left
    out of its environment: [] where the ref or the path is absent or `top` is in no
    repository; None where git fails another way, the content is no file's (a tree), is
    not UTF-8 or is past LIST_CAP."""
    from .common import GIT_TIMEOUT, bounded_err
    from .tree import REPO_VARIABLES
    env = {k: v for k, v in os.environ.items()
           if k not in REPO_VARIABLES and k not in ("LANGUAGE", "LC_ALL")}
    env["LC_ALL"] = "C"
    try:
        code, out, err = bounded_err(["git", "show", MAIN_LIST], GIT_TIMEOUT, cwd=top,
                                     env=env)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    if code != 0:
        said = err.strip()
        return [] if any(said.startswith(absent) for absent in MAIN_ABSENT) else None
    if out.startswith("tree %s\n" % MAIN_LIST) or "�" in out or \
            len(out.encode("utf-8")) > LIST_CAP:
        return None
    return [line.strip() for line in out.splitlines()
            if line.strip() and not line.strip().startswith("#")]


def complete(home, out, bounds, confirm, verb="render --repair"):
    """R4 step 1: the journal of `home` read under R5's bounds and every entry checked before
    any is acted on; then each target replaced from its temp file, each draft removed, the
    journal removed, one line printed for each file completed. A Refusal, with nothing
    written, on the first fault. The set of temp paths the journal named; None when there
    was no journal. qa3-decisions-recovery-2 R1: `bounds.screen` first, before any file the
    journal names is read; a path it refuses refuses the whole journal, which stays. R2:
    after every check, before the first replacement or removal, `confirm(sha256 of the
    journal, [each edit-gated file it changes, as shown])` is called once where any is; an
    entry already done asks nothing."""
    journal = path_of(home)
    if not os.path.lexists(journal):
        return None
    shown = _shown(journal)

    def refused(fault):
        return Refusal("%s: %s: %s; nothing written" % (verb, shown, fault))
    try:
        data = _read(journal)
        files, removes = check(data)
    except Fault as exc:
        raise refused(exc)
    try:
        bounds.screen(files, removes)
    except Outside as exc:
        raise refused(bounds.said(exc.path))
    except Fault as exc:
        raise refused(exc)
    except OSError as exc:
        raise refused("a folder it names cannot be read (%s)" % (exc.strerror or exc))
    replace, remove, changes = [], [], []
    ci_cache = {}
    seen_targets, seen_temps, seen_removes = set(), set(), set()
    try:
        for target, temp, want in files:
            for path in (temp, target):
                _check_no_symlink_parent(path)
                if os.path.islink(path):
                    raise refused("%s is a symbolic link" % path)
            target_id = _path_identity(target, ci_cache)
            temp_id = _path_identity(temp, ci_cache)
            if target_id in seen_targets:
                raise refused("names the target %s twice" % target)
            if temp_id in seen_temps:
                raise refused("names the temp file %s twice" % temp)
            if target_id == temp_id or target_id in seen_temps:
                raise refused("names %s as a target and a temp file" % target)
            if temp_id in seen_targets:
                raise refused("names %s as a target and a temp file" % temp)
            seen_targets.add(target_id)
            seen_temps.add(temp_id)
            if os.path.lexists(target) and not stat.S_ISREG(os.lstat(target).st_mode):
                raise refused("%s is not a regular file" % target)
            if os.path.lexists(temp):
                if _bytes_of(temp) != want:
                    raise refused("the temp file %s holds other bytes than the journal "
                                  "names" % temp)
                replace.append((target, temp))
                if _bytes_of(target) != want:
                    changes.append(target)
            elif _bytes_of(target) != want:
                raise refused("%s has changed since the stopped write, and its temp file "
                              "is gone" % target)
        for path, want in removes:
            _check_no_symlink_parent(path)
            if os.path.islink(path):
                raise refused("%s is a symbolic link" % path)
            path_id = _path_identity(path, ci_cache)
            if path_id in seen_targets:
                raise refused("names %s as a target and a removal" % path)
            if path_id in seen_temps:
                raise refused("names %s as a temp file and a removal" % path)
            if path_id in seen_removes:
                raise refused("names the removal %s twice" % path)
            seen_removes.add(path_id)
            found = _bytes_of(path)
            if found is None:
                continue
            if found != want:
                raise refused("%s has changed since the stopped write" % path)
            remove.append(path)
        gated = [path for path in changes + remove if bounds.gated(path)]
    except Fault as exc:
        raise refused(exc)
    except OSError as exc:
        raise refused("a file it names cannot be read (%s)" % (exc.strerror or exc))
    if gated:
        confirm(digest(data), [_shown(path) for path in gated])
    for target, temp in replace:
        try:
            os.replace(temp, target)
        except OSError as exc:
            raise Refusal("%s: %s: unwritable: %s" % (verb, _shown(target), exc))
        out.write("%s: completed %s\n" % (verb, _shown(target)))
    for path in remove:
        try:
            os.remove(path)
        except OSError as exc:
            raise Refusal("%s: %s: cannot be removed: %s" % (verb, _shown(path), exc))
        out.write("%s: completed the removal of %s\n" % (verb, _shown(path)))
    if not replace and not remove:
        out.write("%s: removed %s\n" % (verb, shown))
    os.remove(journal)
    return {temp for _target, temp, _want in files}


def strays(folders, named=()):
    """R4 step 2: [(path, age in seconds)] of each regular file named with TEMP_PREFIX in
    `folders`, not a link, not in `named`, by folder and name."""
    found, seen, now = [], set(), _now()
    for folder in folders:
        real = os.path.realpath(folder)
        if real in seen or not os.path.isdir(real):
            continue
        seen.add(real)
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        for name in names:
            path = os.path.join(folder, name)
            if not name.startswith(TEMP_PREFIX) or path in named \
                    or os.path.join(real, name) in named:
                continue
            try:
                info = os.lstat(path)
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):
                found.append((path, now - info.st_mtime))
    return found


def sweep(folders, named, out, verb="render --repair"):
    """R4 step 2: each stray 60 s old or older removed with one line; each younger one kept
    and named. The count removed."""
    removed = 0
    for path, age in strays(folders, named):
        if age >= STRAY_AGE:
            try:
                os.remove(path)
            except OSError as exc:
                out.write("%s: %s cannot be removed (%s)\n" % (verb, _shown(path),
                                                                exc.strerror or exc))
                continue
            out.write("%s: removed %s, a stray temp file %d s old\n" % (verb, _shown(path),
                                                                         age))
            removed += 1
        else:
            out.write("%s: kept %s, a temp file %d s old, under %d s\n"
                      % (verb, _shown(path), max(age, 0), STRAY_AGE))
    return removed


def _is_blank(part):
    """Match `adrlog.read`'s blank-line check: valid UTF-8 whose `str.strip()` is empty."""
    try:
        return not part.decode("utf-8").strip()
    except UnicodeDecodeError:
        return False


def deduplicated(data):
    """R6: (the log's bytes without each line whose bytes equal an earlier line's and whose
    event carries `adr`, and without each blank line; [(line, first line or None)] of the
    lines left out, 1-based, None for a blank one). Every other line is kept byte for byte."""
    parts = data.split(b"\n")
    ended = parts[-1] == b""
    if ended:
        parts.pop()
    kept, gone, first = [], [], {}
    for number, part in enumerate(parts, 1):
        if _is_blank(part):
            gone.append((number, None))
            continue
        if part in first and _carries_adr(part):
            gone.append((number, first[part]))
            continue
        first.setdefault(part, number)
        kept.append(part)
    if not gone:
        return data, []
    text = b"\n".join(kept) + (b"\n" if kept and (ended or gone[-1][0] == len(parts))
                               else b"")
    return text, gone


def _carries_adr(part):
    try:
        event = json.loads(part.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return False
    return isinstance(event, dict) and "adr" in event
