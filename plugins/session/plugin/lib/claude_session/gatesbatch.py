"""`agentik session gates batch`: one approval by the owner writes a batch of gated files (row
s2-gates-batch-approval).

A session writes a manifest, `{"schema": "agentik.gates-batch/1", "top": <checkout>, "files":
[{"file": <path below top>, "from": <draft>, "note": <at most 60 characters, optional>}]}`, and
previews it. The owner runs the preview's `--expect` line at a terminal of their own: every diff
is shown there, then one table of all the files, then one code is asked, by
`gatesconfirm.confirm`, for the whole batch.

What the approval binds: the batch hash covers `top`, its real path, and for each file its path,
real path, draft's path, bytes and mode as they stand, draft's bytes and note. All of it is read
again after the code; a difference voids the batch.

The display: `shown` doubles a backslash and writes every character that would not show in hex, so
a shown line stands for one line only. The tool wraps a long line itself: a row that goes on starts
with `~ `, so no text of a draft starts a row of the screen.

What the write holds: each file is written whole or not at all. The bytes are kept in memory, and
no backup is a file. Every folder is reached from `top` through handles that follow no link. A
staged file is compared with memory just before its rename, and the target is read again, by its
path from `top`, just after: it holds its draft under one name. Every file is read so once more
before the batch says that it wrote. On any difference what was replaced is put back from memory,
and each file's state is then read by its path too, never through a folder that was moved. A kill,
a power loss or a put-back that fails can leave a batch part written: it then holds approved bytes
alone, its staged files (`STAGED`) stop the next run, and only a new preview and a new code finish
it. No program reads the record of an approval: it is a log for a person.

What stays open to a hostile process of the same user: a change made between a check and the
rename beside it and undone before the read after it; a write through a handle opened earlier on
a staged file; a direct write or a second name (a hard link) made after a file's last read.
"""
from __future__ import annotations

import contextlib
import ctypes
import difflib
import errno
import hashlib
import itertools
import json
import os
import re
import secrets
import shlex
import signal
import stat
import subprocess
import sys
import unicodedata
from datetime import datetime, timezone

from . import config, gatelists, gatesconfirm

SCHEMA = "agentik.gates-batch/1"
MAX_FILES = 40
MAX_ROWS = 3000                           # diff lines, all files together
MAX_FILE = 1024 * 1024                    # bytes in one file, as it stands or as drafted
MAX_TEXT = 256 * 1024                     # bytes of diff text once escaped, all files together
MAX_NOTE = 60
STAGED = ".gates-batch-"                  # a staged file's name in `top` starts so
NEW_MODE = 0o644
WIDTH = 100                               # columns where no window says otherwise
SAY = "agentik-session: gates batch: "
DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
HELD = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT)


class Refused(Exception):
    """The batch cannot be taken; `why` names each reason."""

    def __init__(self, *why):
        super().__init__("; ".join(why))
        self.why = why


# ---- the display's text ---------------------------------------------------------------------

# Letters, marks and symbols that show as nothing or as a space, though their category is L, M or S.
_BLANK = frozenset(itertools.chain(
    (0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x2800, 0x3164, 0xFFA0, 0x13441, 0x13442, 0x16FE4,
     0x1D159), range(0x180B, 0x1810), range(0xFE00, 0xFE10), range(0xE0100, 0xE01F0)))
_HEX = re.compile(r"(?<!\\)(?:\\\\)*\\[xuU]")


def shown(text: str) -> str:
    """`text`, one line, so that it stands for that line alone: a backslash doubled; a character
    that is no letter, mark, number, punctuation, symbol or plain space, one that shows as
    nothing, and a space at the end, as `\\xNN`, `\\uNNNN` or `\\UNNNNNNNN`."""
    out = []
    last = len(text) - 1
    for i, ch in enumerate(text):
        n = ord(ch)
        if ch == "\\":
            out.append("\\\\")
        elif (ch == " " and i < last) or (n not in _BLANK
                                          and unicodedata.category(ch)[0] in "LMNPS"):
            out.append(ch)
        else:
            out.append("\\x%02x" % n if n < 0x100 else
                       "\\u%04x" % n if n < 0x10000 else "\\U%08x" % n)
    return "".join(out)


def shown_name(path: str) -> str:
    """`shown` for a path, a run of two or more spaces in hex too: two spaces part the table's
    columns, so a name cannot hold what looks like one."""
    return "".join("\\x20" * len(part) if part.startswith("  ") else shown(part)
                   for part in re.split("(  +)", path))


def columns(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def wrap(line: str, width: int) -> list:
    """`line` in rows of at most `width` columns, each row full but the last; one that goes on
    starts with `~ `."""
    if columns(line) <= width:
        return [line]
    rows, row, used = [], [], 0
    for ch in line:
        w = columns(ch)
        if used + w > width:
            rows.append("".join(row))
            row, used = ["~ "], 2
        row.append(ch)
        used += w
    return rows + ["".join(row)]


def _split(text: str) -> list:
    """Lines cut at `\\n` alone, each with its end."""
    rows = text.split("\n")
    last = rows.pop()
    return [r + "\n" for r in rows] + ([last] if last else [])


def diff_rows(old: str, new: str) -> list:
    """The unified diff as `(mark, text)`, the text as it is; the two rows that name the files
    are left out."""
    rows = []
    for row in itertools.islice(difflib.unified_diff(_split(old), _split(new)), 2, None):
        rows.append((row[0], row[1:-1] if row.endswith("\n") else row[1:]))
        if not row.endswith("\n"):
            rows.append(("\\", " No newline at end of file"))
    return rows


# ---- the manifest ---------------------------------------------------------------------------

def _once(pairs: list) -> dict:
    seen = {}
    for k, v in pairs:
        if k in seen:
            raise Refused(f"the manifest repeats the key {ascii(k)}")
        seen[k] = v
    return seen


def _keys(doc: dict, need: tuple, may: tuple, what: str) -> list:
    return ([f"{what} has an unknown key {ascii(k)}" for k in doc if k not in need + may]
            + [f"{what} has no {ascii(k)}" for k in need if k not in doc]
            + [f"{what}: {ascii(k)} is not text" for k, v in doc.items()
               if k in need + may and k != "files" and not _text(v)])


def _text(v) -> bool:
    try:
        return isinstance(v, str) and v.encode("utf-8") is not None
    except UnicodeEncodeError:            # half of a surrogate pair: no file or screen holds it
        return False


def _whole(path: str) -> bool:
    """An absolute path with no `.`, `..` or empty part."""
    return path.startswith("/") and path == os.path.normpath(path) and path[:2] != "//"


def read_manifest(path: str) -> tuple:
    """`(top, the entries as written)`; Refused names every fault of its form."""
    try:
        raw = read_file(path)
    except OSError as e:
        raise Refused(f"the manifest cannot be read ({e.strerror or e})")
    try:
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_once)
    except (ValueError, RecursionError) as e:
        raise Refused(f"the manifest is not JSON ({type(e).__name__})")
    if not isinstance(doc, dict):
        raise Refused("the manifest is not a JSON object")
    why = _keys(doc, ("schema", "top", "files"), (), "the manifest")
    if why:
        raise Refused(*why)
    if doc["schema"] != SCHEMA:
        why.append(f"the manifest's schema is not {SCHEMA}")
    top, files = doc["top"], doc["files"]
    if gatelists._control(top) or not _whole(top):
        why.append(f"top {ascii(top)} is not a whole, plain path")
    if not isinstance(files, list) or not files:
        why.append("the manifest names no file")
        files = []
    if len(files) > MAX_FILES:
        why.append(f"the batch has {len(files)} files, over {MAX_FILES}")
    for n, f in enumerate(files, 1):
        if not isinstance(f, dict):
            why.append(f"entry {n} is not an object")
            continue
        bad = _keys(f, ("file", "from"), ("note",), f"entry {n}")
        why += bad
        if bad:
            continue
        rel, src = f["file"], f["from"]
        if rel.startswith("/") or any(p in ("", ".", "..") for p in rel.split("/")):
            why.append(f"entry {n}: file {ascii(rel)} is not a plain path below top")
        if gatelists._control(rel) or gatelists._control(src):
            why.append(f"entry {n}: a path holds a control character")
        if not _whole(src):
            why.append(f"entry {n}: from {ascii(src)} is not a whole, plain path")
        if len(f.get("note", "")) > MAX_NOTE:
            why.append(f"entry {n}: the note is over {MAX_NOTE} characters")
    if why:
        raise Refused(*why)
    return top, files


# ---- reading through handles ----------------------------------------------------------------

def _id(fd: int) -> tuple:
    st = os.fstat(fd)
    return st.st_dev, st.st_ino


def open_folder(top_fd: int, parts) -> int:
    """A handle on the folder `parts` below `top_fd`, each part opened from the one above it and
    none through a link."""
    fd = os.dup(top_fd)
    try:
        for p in parts:
            up, fd = fd, os.open(p, DIR, dir_fd=fd)
            os.close(up)
    except BaseException:
        os.close(fd)
        raise
    return fd


def read_file(name: str, dir_fd=None, follow: bool = True) -> bytes:
    return _read(name, dir_fd, follow)[0]


def _read(name: str, dir_fd=None, follow: bool = False) -> tuple:
    """`(bytes, stat)` of a regular file of at most MAX_FILE."""
    fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | (0 if follow else os.O_NOFOLLOW),
                 dir_fd=dir_fd)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError(errno.EINVAL, "it is not a regular file")
        got, size = [], 0
        while True:
            chunk = os.read(fd, 1 << 16)
            if not chunk:
                return b"".join(got), st
            got.append(chunk)
            size += len(chunk)
            if size > MAX_FILE:
                raise OSError(errno.EFBIG, f"it is over {MAX_FILE // 1024} KiB")
    finally:
        os.close(fd)


def look(fd: int, name: str) -> tuple:
    """`((bytes, mode), names)` of the file `name` in the folder `fd`, `names` the count of its
    hard links; `(None, 1)` where there is none."""
    try:
        data, st = _read(name, fd)
    except FileNotFoundError:
        return None, 1
    return (data, stat.S_IMODE(st.st_mode)), st.st_nlink


def read_at(fd: int, name: str):
    """`(bytes, mode)` of the file `name` in the folder `fd`, or None where there is none."""
    return look(fd, name)[0]


def left_over(top_fd: int) -> list:
    return sorted(n for n in os.listdir(top_fd) if n.startswith(STAGED))


def kept_name(path: str) -> str:
    return (f"{shown_name(path)}: this name is kept for a batch's staged copy; remove the file "
            "before the next run")


# ---- the batch ------------------------------------------------------------------------------

class Entry:
    """One file of the batch: `was` is `(bytes, mode)` as it stands or None, `new` the draft."""

    def __init__(self, file: str, source: str, note: str):
        self.file, self.source, self.note = file, source, note
        *self.folder, self.name = file.split("/")
        self.was, self.new, self.missing = None, b"", 0
        self.rows, self.escaped, self.foreign = [], 0, 0

    @property
    def mode(self) -> int:
        return NEW_MODE if self.was is None else self.was[1]

    @property
    def done(self) -> bool:
        return self.was is not None and self.was[0] == self.new

    @property
    def state(self) -> str:
        return "already as drafted" if self.done else "new" if self.was is None else "changed"

    def count(self, mark: str) -> int:
        return sum(m == mark for m, _ in self.rows)

    def draw(self, budget: int) -> int:
        """The diff's rows as they are shown; the bytes they take. Past `budget` none is made."""
        rows = [] if self.done else diff_rows((self.was or (b"",))[0].decode("utf-8"),
                                              self.new.decode("utf-8"))
        size = sum(len(t) + 2 for _, t in rows)
        self.rows = rows
        if size > budget or len(rows) > MAX_ROWS:
            return size
        self.rows = [(m, t if m in "@\\" else shown(t)) for m, t in rows]
        text = [t for m, t in self.rows if m in "+- "]
        self.escaped = sum(bool(_HEX.search(t)) for t in text)
        self.foreign = sum(not t.isascii() for m, t in rows if m in "+- ")
        return sum(len(t.encode("utf-8")) + 2 for _, t in self.rows)


class Batch:
    def __init__(self, top: str, real: str, entries: list):
        self.top, self.real, self.entries = top, real, entries
        self.hash = batch_hash(top, real, entries)

    @property
    def todo(self) -> list:
        return [e for e in self.entries if not e.done]


def batch_hash(top: str, real: str, entries: list) -> str:
    """The full SHA-256 of what the approval binds, each field with its length before it."""
    h = hashlib.sha256()

    def add(field: bytes):
        h.update(len(field).to_bytes(8, "big") + field)
    for field in (SCHEMA, top, real, str(len(entries))):
        add(field.encode("utf-8"))
    for e in sorted(entries, key=lambda e: e.file):
        old, mode = (b"absent", b"absent") if e.was is None else (
            hashlib.sha256(e.was[0]).digest(), b"%o" % e.was[1])
        for field in (e.file.encode("utf-8"), f"{real}/{e.file}".encode("utf-8"),
                      e.source.encode("utf-8"), old, mode, hashlib.sha256(e.new).digest(),
                      e.note.encode("utf-8")):
            add(field)
    return h.hexdigest()


def _covered(t: str, top: str, env) -> bool:
    """Whether a list names `t` or a folder above it below `top`, as a landing's screen reads it."""
    while t != top:
        if gatelists.gated(t, env):
            return True
        t = os.path.dirname(t)
    return False


def _fill(e: Entry, top: str, real: str, top_fd: int, env) -> str | None:
    """Reads the entry's two files into it; why it is refused, or None."""
    t, at = f"{top}/{e.file}", real
    for p in e.folder + [e.name]:
        at = f"{at}/{p}"
        if os.path.islink(at):
            return f"it is reached through a symbolic link ({shown_name(at)})"
    if gatelists._is_list(t, env):
        return "it is a list of gated files, which `gates write` writes by itself"
    tops = gatelists._walk(os.path.dirname(t), {}, gatelists._case_blind(t))
    if not tops or tops[0] != top:
        return f"its checkout is {shown_name(tops[0]) if tops else 'none'}, not top"
    depth, fd = 0, os.dup(top_fd)
    try:
        for p in e.folder:
            try:
                up, fd = fd, os.open(p, DIR, dir_fd=fd)
            except FileNotFoundError:
                break
            os.close(up)
            depth += 1
        e.missing = len(e.folder) - depth
        if os.fstat(fd).st_dev != os.fstat(top_fd).st_dev:
            return "it is on another volume than top"

        def standing(_real):
            e.was = None if e.missing else read_at(fd, e.name)
            return e.was and e.was[0]
        why, _kind, _real, _old, new = gatelists.checked_draft(
            t, e.source, env, lambda p, env: _covered(p, top, env), read_file, standing)
    except OSError as err:
        return f"it cannot be reached ({err.strerror or err})"
    finally:
        os.close(fd)
    if why is not None:
        return why
    e.new = new
    for data, what in ((e.was and e.was[0], "the file"), (new, "the draft")):
        try:
            (data or b"").decode("utf-8")
        except UnicodeDecodeError:
            return f"{what} is not UTF-8"
    return None


def prepare(manifest: str, env) -> Batch:
    """The batch as the manifest, the files and the drafts stand now; Refused names every reason
    it cannot be taken. Writes nothing."""
    top, files = read_manifest(manifest)
    real = os.path.realpath(top)
    tops = gatelists._walk(top, {}, False)
    if not tops or tops[0] != top:
        raise Refused(f"top {shown_name(top)} is not the top of a checkout")
    try:
        top_fd = os.open(real, DIR)
    except OSError as e:
        raise Refused(f"top {shown_name(top)} cannot be opened ({e.strerror or e})")
    try:
        left = left_over(top_fd)
        if left:
            raise Refused(*(kept_name(f"{top}/{n}") for n in left))
        why, entries, seen = [], [], {}
        fold = gatelists._case_blind(real)
        for f in files:
            e = Entry(f["file"], f["from"], f.get("note", ""))
            key = tuple(gatesconfirm._name_key(p, fold) for p in e.file.split("/"))
            if key in seen:
                why.append(f"{shown_name(e.file)}: it is named twice (as {shown_name(seen[key])})")
                continue
            seen[key] = e.file
            bad = _fill(e, top, real, top_fd, env)
            if bad:
                why.append(f"{shown_name(e.file)}: {bad}")
            else:
                entries.append(e)
        for key, name in seen.items():
            for n in range(1, len(key)):
                if key[:n] in seen:
                    why.append(f"{shown_name(name)}: {shown_name(seen[key[:n]])} is a file of "
                               "the batch, not a folder")
    finally:
        os.close(top_fd)
    rows = size = 0
    entries.sort(key=lambda e: (e.folder, e.name))
    for e in entries:
        size += e.draw(MAX_TEXT - size)
        rows += len(e.rows)
        if size > MAX_TEXT:
            why.append(f"the changes are over {MAX_TEXT // 1024} KiB of text")
            break
        if rows > MAX_ROWS:
            why.append(f"the changes are over {MAX_ROWS} lines")
            break
    if why:
        raise Refused(*why)
    return Batch(top, real, entries)


# ---- the display ----------------------------------------------------------------------------

def files_word(n: int) -> str:
    return f"{n} file" + ("" if n == 1 else "s")


def counted(rows: list, after: int, width: int = WIDTH) -> list:
    """`rows` under a first line that says how many lines follow it, `after` more than `rows`."""
    return wrap(f"== {len(rows) + after} lines follow: set the terminal to keep them all",
                width) + rows


def changes(batch: Batch, where: str, width: int = WIDTH) -> list:
    """Every diff of the batch, in one run; `where` is `where_of`'s text."""
    lines = [f"== {files_word(len(batch.entries))} for {shown_name(batch.top)}, {where}",
             f"== real path: {shown_name(batch.real)}",
             "== \\\\ is one backslash; \\x, \\u and \\U with hex digits stand for one hidden "
             "character",
             "== a line that starts with ~ goes on from the line above"]
    for n, e in enumerate(batch.entries, 1):
        lines += ["", f"== {n} of {len(batch.entries)}: {shown_name(e.file)} ({e.state})"]
        lines += [m + t for m, t in e.rows]
        if not e.rows and not e.done:
            lines.append("== the file is empty")
    return [row for line in lines for row in wrap(line, width)]


def table(batch: Batch, where: str, width: int = WIDTH) -> list:
    """One line a file, under its folder; a note that does not fit beside its file is on the row
    below it."""
    lines = ["", f"== The files, in {shown_name(batch.top)}, {where}:"]
    if any(e.note for e in batch.entries):
        lines.append("== After | is the session's own note; this tool does not check it.")
    numbered = enumerate(batch.entries, 1)
    for folder, group in itertools.groupby(numbered, key=lambda ne: ne[1].folder):
        group = list(group)
        fresh = " (new folder)" if group[0][1].missing else ""
        # A name never starts a row: `~ ` and `== ` there are the tool's own.
        lines.append((f"in {shown_name('/'.join(folder))}/" if folder else "top folder") + fresh)
        cells = []
        for n, e in group:
            count = " ".join(f"{m}{e.count(m)}" for m in "+-" if e.count(m))
            flags = " ".join(f"{w} {k}" for w, k in (("escaped", e.escaped),
                                                     ("non-ASCII", e.foreign)) if k)
            cells.append((f"{n:>2} {shown_name(e.name)}", e.state, count, flags))
        wide = [max(columns(c[i]) for c in cells) for i in range(4)]
        for (_n, e), cell in zip(group, cells):
            line = "  ".join(c + " " * (w - columns(c)) for c, w in zip(cell, wide) if w)
            note, tight = "  | " + shown(e.note), "  ".join(c for c in cell if c)
            if not e.note:
                lines.append(line.rstrip())
            elif columns(tight + note) <= width:       # a long name does not move the others' notes
                lines.append((line if columns(line + note) <= width else tight) + note)
            else:
                lines += [line.rstrip(), " " + note]
    return [row for line in lines for row in wrap(line, width)]


def window(term):
    """The terminal's `(columns, lines)`, or None where it does not say."""
    try:
        size = os.get_terminal_size(term.fileno())
    except (OSError, AttributeError, ValueError):
        return None
    return (size.columns, size.lines) if size.columns > 0 and size.lines > 0 else None


def screen(batch: Batch, where: str, size) -> str:
    """What the owner is shown before the code is asked."""
    width = max(size[0], 40) if size else WIDTH
    listed = table(batch, where, width)
    # The code's line in the rows it takes, with the code as the owner types it there.
    blank = "X" * gatesconfirm.CODE_LEN
    asks = len(wrap(gatesconfirm.code_line(files_word(len(batch.todo)), blank) + blank, width))
    need = len(listed) + asks
    if size is None:
        listed += wrap("== The size of this window is not known: scroll up if the list starts "
                       "above it.", width)
    elif need > size[1]:
        listed += wrap(f"== The list is {need} lines and this window shows {size[1]}: scroll up "
                       "to read it all.", width)
    return "\n".join(counted(changes(batch, where, width) + listed, asks, width)) + "\n"


def write_all(term, data: bytes) -> None:
    """The terminal is unbuffered, so one write may take only a part."""
    view = memoryview(data)
    while view:
        n = term.write(view)
        if not n:
            raise OSError(errno.EIO, "the terminal takes no text")
        view = view[n:]


# ---- the write ------------------------------------------------------------------------------

def _exclusive():
    """The system's rename that fails where the new name exists, or None."""
    libc = ctypes.CDLL(None, use_errno=True)
    name, flag = ("renameatx_np", 4) if sys.platform == "darwin" else ("renameat2", 1)
    call = getattr(libc, name, None)
    if call is None:
        return None
    call.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    call.restype = ctypes.c_int
    return lambda a_fd, a, b_fd, b: call(a_fd, os.fsencode(a), b_fd, os.fsencode(b), flag)


def place(top_fd: int, staged: str, fd: int, name: str, new: bool) -> None:
    """Renames a staged file onto its target; `new` fails where a file has appeared."""
    if not new:
        os.rename(staged, name, src_dir_fd=top_fd, dst_dir_fd=fd)
        return
    call = _exclusive()
    if call is None:
        raise OSError(errno.ENOSYS, "this system has no rename that keeps an existing file")
    if call(top_fd, staged, fd, name) != 0:
        n = ctypes.get_errno()
        raise OSError(n, os.strerror(n))


@contextlib.contextmanager
def signals_held(*streams):
    """Holds the signals that would end the write. What was written to `streams` is passed on
    before they are released, since a held one then ends the process with no flush."""
    before = signal.pthread_sigmask(signal.SIG_BLOCK, HELD)
    try:
        yield
    finally:
        for s in streams:
            with contextlib.suppress(OSError):         # a reader that left; the text stays unsent
                s.flush()
        signal.pthread_sigmask(signal.SIG_SETMASK, before)


def _the_same(reach, held, what: str) -> int:
    """The folder `reach()` opens by its path now. Where the batch holds a handle on it, Refused
    says that another folder, or none, is at that path."""
    try:
        fd = reach()
    except OSError as e:
        if held is None or e.errno not in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP):
            raise
        raise Refused(f"{what} {'is gone' if e.errno == errno.ENOENT else 'was replaced'}")
    if held is not None and _id(fd) != _id(held):
        os.close(fd)
        raise Refused(f"{what} was replaced")
    return fd


SECOND = "it has a second name (a hard link)"


class Writer:
    """Writes a batch, or puts back what it replaced. `run` gives None, or why it stopped; then
    `report` names each file's state."""

    def __init__(self, batch: Batch):
        self.batch, self.mark = batch, secrets.token_hex(4)
        self.top = None
        self.staged, self.folders, self.made, self.placed = {}, {}, [], []
        self.number, self.at = itertools.count(1), None
        self.faults, self.lost = {}, {}

    def run(self) -> str | None:
        try:
            try:
                self._write()
                return None
            except BaseException as e:     # nothing is left half done, whatever stopped it
                why = f"{e.strerror}" if isinstance(e, OSError) and e.strerror else \
                    str(e) or type(e).__name__
                self._put_back()
                return f"{shown_name(self.at.file)}: {why}" if self.at else why
        finally:
            self._clean()

    def close(self) -> None:
        for fd in [*self.folders.values(), self.top]:
            if fd is not None:
                os.close(fd)
        self.folders, self.top = {}, None

    # the steps

    def _write(self) -> None:
        self.top = os.open(self.batch.real, DIR)
        todo = self.batch.todo
        ready = {}
        for self.at in todo:
            ready[self.at] = self.stage(self.at.new, self.at.mode)
        for self.at in todo:
            self._folder(self.at)
        for self.at in todo:
            self._one(self.at, ready[self.at])
        for self.at in self.batch.entries:            # once more, before the batch says it wrote
            self._holds(self.at, (self.at.new, self.at.mode), "its draft", not self.at.done)
        self.at = None

    def stage(self, data: bytes, mode: int) -> str:
        """A new file in `top` that holds `data`, flushed to the disk; its name."""
        name = f"{STAGED}{self.mark}-{next(self.number)}"
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600,
                     dir_fd=self.top)
        self.staged[name] = None
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view):]
            os.fchmod(fd, mode)
            os.fsync(fd)
            self.staged[name] = _id(fd)
        finally:
            os.close(fd)
        return name

    def _folder(self, e: Entry) -> None:
        """Makes the folders the entry lacks and holds a handle on its own."""
        key = tuple(e.folder)
        if key in self.folders:
            return
        for n in range(len(key) - e.missing + 1, len(key) + 1):
            if key[:n] in (m[0] for m in self.made):
                continue
            up = open_folder(self.top, key[:n - 1])
            try:
                os.mkdir(key[n - 1], 0o755, dir_fd=up)
                self.made.append((key[:n], None))
                fd = open_folder(up, key[n - 1:n])
                self.made[-1] = (key[:n], _id(fd))
                os.close(fd)
            finally:
                os.close(up)
        self.folders[key] = open_folder(self.top, key)

    def again(self, e: Entry) -> int:
        """The entry's folder reached afresh from `top`'s path, through no link; where the batch
        holds a folder at that path, it must be the one held."""
        top = _the_same(lambda: os.open(self.batch.real, DIR), self.top, "the checkout's folder")
        try:
            return _the_same(lambda: open_folder(top, e.folder),
                             self.folders.get(tuple(e.folder)), "its folder")
        finally:
            os.close(top)

    def _holds(self, e: Entry, want, what: str, one_name: bool = True) -> None:
        """Refused unless the file, read by its path, is `want`, `(bytes, mode)` or None for no
        file, under one name. No reason speaks of a write where the file was already as drafted."""
        fd = self.again(e)
        try:
            got, names = look(fd, e.name)
        finally:
            os.close(fd)
        if got != want:
            raise Refused("a file has appeared there" if want is None else
                          "it has another mode" if got and got[0] == want[0] else
                          f"it does not hold {what}" + ("" if e.done else " after the write"))
        if one_name and names != 1:
            raise Refused(SECOND)

    def _check_staged(self, name: str, data: bytes, mode: int) -> None:
        got, st = _read(name, self.top)
        if (got != data or stat.S_IMODE(st.st_mode) != mode or st.st_nlink != 1
                or (st.st_dev, st.st_ino) != self.staged[name]):
            raise Refused("its staged copy was changed")

    def _one(self, e: Entry, name: str) -> None:
        held = self.folders[tuple(e.folder)]
        fd = self.again(e)
        try:
            if read_at(fd, e.name) != e.was:
                raise Refused("it changed" if e.was else "a file has appeared there")
        finally:
            os.close(fd)
        self._check_staged(name, e.new, e.mode)
        place(self.top, name, held, e.name, e.was is None)
        self.placed.append((e, self.staged.pop(name)))
        self._holds(e, (e.new, e.mode), "its draft")

    # what an error takes back

    def _put_back(self) -> None:
        for e, ident in reversed(self.placed):
            fd = self.folders[tuple(e.folder)]
            try:
                if e.was is not None:
                    name = self.stage(*e.was)
                    self._check_staged(name, *e.was)
                    lost = self._other(fd, e)
                    place(self.top, name, fd, e.name, False)
                    del self.staged[name]
                else:
                    st = os.stat(e.name, dir_fd=fd, follow_symlinks=False)
                    if (st.st_dev, st.st_ino) != ident:
                        raise Refused("another file took its place")
                    lost = self._other(fd, e)
                    os.unlink(e.name, dir_fd=fd)
                if lost:
                    self.lost[e] = lost + (" and was replaced by the old text" if e.was else
                                           " and was removed")
                self._holds(e, e.was, "its old text")
            except (OSError, Refused) as err:
                self.faults[e] = getattr(err, "strerror", None) or str(err)
        for key, ident in reversed(self.made):
            try:
                up = open_folder(self.top, key[:-1])
                try:
                    if self._made_at(up, key[-1:], ident):
                        os.rmdir(key[-1], dir_fd=up)
                        if key in self.folders:         # the path holds none of the batch's now
                            os.close(self.folders.pop(key))
                    else:
                        self.faults[key] = "it was replaced"
                finally:
                    os.close(up)
            except OSError as err:
                self.faults[key] = err.strerror or str(err)

    def _other(self, fd: int, e: Entry) -> str | None:
        """What a put-back is about to replace, where that is neither the draft nor the old text."""
        try:
            got = read_at(fd, e.name)
            if got is None or got[0] in (e.new, (e.was or (None,))[0]):
                return None
            what = "other text was there"
        except OSError as err:
            what = "other text was there" if err.errno == errno.EFBIG else \
                "what was there could not be read"
        try:
            os.close(self.again(e))
        except Refused:                                # the path is another folder's now
            what = "in the folder that was moved, " + what
        except OSError:
            pass
        return what

    @staticmethod
    def _made_at(up: int, parts, ident) -> bool:
        """Whether the folder `parts` below `up` is the one the batch made."""
        fd = open_folder(up, parts)
        try:
            return _id(fd) == ident
        finally:
            os.close(fd)

    def _clean(self) -> None:
        for name in list(self.staged):
            try:
                os.unlink(name, dir_fd=self.top)
            except FileNotFoundError:
                pass
            except OSError:
                continue
            del self.staged[name]

    def report(self) -> list:
        """One line for each file of the batch, read by its path now, then what is left behind."""
        lines = []
        for e in self.batch.entries:
            try:
                state = self._state(e)
            except Refused as err:                     # its folder is not the one held
                state = str(err)
            except OSError as err:
                state = f"not known ({err.strerror or err})"
            fault = self.faults.get(e)
            if fault and fault != state and not state.startswith("as before"):
                state += f"; not put back ({fault})"
            lines.append(f"{shown_name(e.file)}: {state}")
            if e in self.lost:
                lines.append(f"{shown_name(e.file)}: {self.lost[e]}")
        try:
            top = os.open(self.batch.real, DIR)
        except OSError:
            left = []
        else:
            try:
                left = left_over(top)
            finally:
                os.close(top)
        lines += [f"{shown_name('/'.join(key))}/: {self._folder_left(key, ident)}"
                  for key, ident in reversed(self.made) if key in self.faults]
        lines += [kept_name(f"{self.batch.top}/{n}") for n in left]
        lines += [f"{n}: this staged copy may be left; remove it before the next run"
                  for n in self.staged if n not in left]
        return lines

    def _state(self, e: Entry) -> str:
        try:
            fd = self.again(e)
        except FileNotFoundError:                      # a folder the batch does not hold
            got, names = None, 1
        else:
            try:
                got, names = look(fd, e.name)
            finally:
                os.close(fd)
        if got == e.was:
            state = "as before"
        elif got is None:
            state = "gone"
        elif got[0] == e.new:
            state = "holds its approved draft" + (
                "" if got[1] == e.mode else " with another mode")
        elif e.was and got[0] == e.was[0]:
            state = "holds its old text with another mode"
        else:
            state = "holds other text"
        wrote = any(e is p for p, _ in self.placed)
        return state + (f", but {SECOND}" if wrote and names != 1 else "")

    def _folder_left(self, key: tuple, ident) -> str:
        """What is at the path of a folder the batch made and did not take back. It is said to be
        left only where the batch's own folder is seen there."""
        what = "the checkout's folder"
        try:
            top = os.open(self.batch.real, DIR)
            try:
                what = "it"
                if self._made_at(top, key, ident):
                    return f"this new folder is left ({self.faults[key]})"
                return "another folder is in its place"
            finally:
                os.close(top)
        except OSError as err:
            if err.errno == errno.ENOENT:
                return "gone" if what == "it" else f"{what} is gone"
            if err.errno in (errno.ENOTDIR, errno.ELOOP):
                return f"{what} was replaced"
            return f"not known ({err.strerror or err})"


# ---- the record -----------------------------------------------------------------------------

def head_of(top: str) -> tuple:
    """`(branch, commit)` of the checkout: `branch` is None on a detached HEAD, `commit` is None on
    a branch that has none yet. Refused where git does not answer."""
    git = gatesconfirm._git_bin()
    unread = Refused("git could not be read, so the branch is not known", "preview again")

    def ask(*words):
        """What git prints, or None where it exits 1, its answer for "there is none"."""
        try:
            r = subprocess.run([git, "-C", top, *words], env=gatesconfirm._git_env(top),
                               stdin=subprocess.DEVNULL, capture_output=True,
                               timeout=gatesconfirm.WALL)
        except (OSError, subprocess.SubprocessError):
            raise unread
        said = r.stdout.decode("utf-8", "replace").strip()
        if r.returncode not in (0, 1) or (r.returncode == 0 and not said):
            raise unread
        return said if r.returncode == 0 else None
    if git is None:
        raise unread
    branch = ask("symbolic-ref", "-q", "--short", "HEAD")
    commit = ask("rev-parse", "-q", "--verify", "HEAD")
    if branch is None and commit is None:
        raise unread
    return branch, commit


def where_of(head: tuple) -> str:
    """`head_of`'s answer as it is shown."""
    return f"a detached HEAD at {head[1]}" if head[0] is None else f"branch {shown(head[0])}"


def moved(was: tuple, now: tuple) -> str | None:
    """Why the approval does not hold for the checkout as it stands `now`, or None. A new commit
    on the branch that was shown is taken; on a detached HEAD the commit is what was shown."""
    if where_of(was) == where_of(now):
        return None
    if None in (was[0], now[0]):
        return f"the checkout was on {where_of(was)} and is now on {where_of(now)}"
    return f"the branch was {shown(was[0])} and is now {shown(now[0])}"


def write_record(batch: Batch, head: tuple, device, env) -> str:
    """The log of one approval, for a person to read; its path. It never holds the code."""
    from . import __version__
    now = datetime.now(timezone.utc)
    folder = config.state_dir(env) / "gates"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = str(folder / f"{now:%Y%m%dT%H%M%SZ}-{batch.hash[:12]}.json")
    doc = {"schema": "agentik.gates-approval/1", "at": now.isoformat(timespec="seconds"),
           "hash": batch.hash, "top": batch.top, "real_top": batch.real, "branch": head[0],
           "head": head[1], "terminal": device, "version": __version__,
           "files": [{"file": e.file,
                      "old": e.was and hashlib.sha256(e.was[0]).hexdigest(),
                      "new": hashlib.sha256(e.new).hexdigest()} for e in batch.entries]}
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1)
        f.write("\n")
    return path


# ---- the verb -------------------------------------------------------------------------------

def gates_batch(manifest: str, expect, env, cwd: str, out, err, ancestors=None, tty=None,
                host=None) -> int:
    """Preview (no `expect`): every change, the table and the hash; the terminal is not opened and
    nothing is written. With `expect`: the same at the owner's terminal, then the code, then the
    write. `ancestors`, `tty` and `host` stand in for the lookups in a test."""
    m = os.path.normpath(os.path.join(cwd, gatelists._tilde(manifest, env) or manifest))

    def refuse(why) -> int:
        err.write(f"{SAY}nothing written:\n" + "".join(f"  {w}\n" for w in why))
        return 1
    try:
        if gatelists._control(m):
            raise Refused("the manifest's path holds a control character")
        batch = prepare(m, env)
        if expect is not None and expect != batch.hash:
            n, left = len(batch.entries), len(batch.todo)
            raise Refused(f"the batch changed since the preview (now {batch.hash})",
                          *([f"{n - left} of {files_word(n)} already as drafted"]
                            if left < n else []), "preview again")
        if not batch.todo:
            raise Refused("every file is already as drafted")
        if any(e.was is None for e in batch.todo) and _exclusive() is None:
            raise Refused("this system has no rename that keeps an existing file")
        head = head_of(batch.top)
    except Refused as e:
        return refuse(e.why)
    count = files_word(len(batch.todo))
    if expect is None:
        rows = changes(batch, where_of(head)) + table(batch, where_of(head))
        out.write("\n".join(counted(rows, 4)) + "\n\n")          # the empty line and these three
        out.write(f"hash: {batch.hash}\n"
                  f"on the owner's yes: agentik session gates batch {shlex.quote(m)} --expect "
                  f"{batch.hash}\n"
                  f"asks: one code for {count}, typed at a terminal of your own (/dev/tty); no "
                  "flag, variable or hash stands in\n")
        return 0
    seen = {}

    def show(term) -> None:
        seen["device"] = gatesconfirm.terminal_name(term, dict(gatesconfirm.HOST, **(host or {})))
        write_all(term, screen(batch, where_of(head), window(term)).encode("utf-8"))
    if not gatesconfirm.confirm(m, [], None, env, err, SAY, ancestors, tty, host,
                                f"{SAY}{count} to write in {shown_name(batch.top)}\n", show, count):
        return 1
    try:
        now = head_of(batch.top)
        why = moved(head, now)
        if why:
            raise Refused(why, "preview again")
        if prepare(m, env).hash != batch.hash:
            raise Refused("a file, a draft or the manifest changed while the code was asked",
                          "preview again")
    except Refused as e:
        return refuse(e.why)
    writer = Writer(batch)
    with signals_held(out, err):
        try:
            why = writer.run()
            if why is not None:
                err.write(f"{SAY}stopped at {why}\n"
                          + "".join(f"  {w}\n" for w in writer.report()))
                return 1
        finally:
            writer.close()
        try:
            record = write_record(batch, now, seen.get("device"), env)
        except OSError as e:
            record = None
            err.write(f"{SAY}warning: the files are written, but no record of the approval "
                      f"({e.strerror or e})\n")
        out.write(f"gates: wrote {count} in {shown_name(batch.top)}\n"
                  + "".join(f"  {shown_name(e.file)} ({e.state})\n" for e in batch.todo)
                  + (f"record: {record}\n" if record else ""))
    return 0
