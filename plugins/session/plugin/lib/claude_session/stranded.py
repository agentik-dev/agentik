"""Packet lr4-stranded (design/42 §3 D, items 15 and 16): the sweep that finds a line nobody
closed, whatever box it is in, for `line list --stranded [--older AGE] [--all] [--json]`.

One row for each of: a request waiting longer than AGE; one taken or opened and not closed for
longer than AGE; a notice not printed for longer than AGE; a pointer set aside; a box whose
checkout is no longer a checkout's top (the last two at any age). From a checkout the sweep
covers its box and those of the checkouts the map (`answers.py`) says it answers for; a map's
fault covers the checkout alone, and the verb says so. `every` covers every box and reads no map.

It reads only: nothing here moves, rewrites, prunes or makes a file. A line is judged as `list`
judges it where it waits, and by its fields alone once printed, as `show` and the count do; a
notice is asked before `opened` is, since a shown notice reads `opened` (lr3's review 2, note 3).
Of a set-aside pointer no field is printed, only its why (design/42 item 8). Nothing on disk is
trusted: an age is `lines._sent_at`'s, a path or a name is cleaned, and a box's checkout is the
`to` of a pointer in it only where that `to` names the box's folder, which is a hash, or the
checkout swept from or mapped that names it. A line has one row, whatever is renamed while the
sweep reads. A link in `lines/` or in a box's place for a folder is passed over, as the prune
passes it over; it, and a folder or a file that cannot be read, is named in `unread`, so that no
sweep that missed something reads as clean.
"""
from __future__ import annotations

import os
import re
import stat
import time
from pathlib import Path

from . import lines

SCHEMA = "agentik.session.stranded/1"
OLDER = 86400                               # AGE where none is given: one day
FOLDERS = (*lines.OPEN, lines.CLOSING, lines.CLOSED, lines.ASIDE)   # as a line goes through them
GONE = "checkout gone"                      # a box's row: its checkout is no checkout's top
_AGE = re.compile(r"([0-9]{1,9})([smhd])\Z")
_UNIT = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def seconds(text: str) -> int | None:
    """AGE in seconds: up to nine digits and one of s, m, h, d; None for anything else."""
    m = _AGE.match(text)
    return int(m.group(1)) * _UNIT[m.group(2)] if m else None


def _dir(d: Path, unread: list, need: int = os.R_OK | os.X_OK, link: bool = False) -> bool:
    """Whether `d` is a folder to read; one that is there and is not (no folder, no access, a
    link unless `link`) is kept in `unread`, since no row from it would read as a clean box."""
    linked = os.path.islink(d)
    try:
        if stat.S_ISDIR(os.stat(d).st_mode) and (link or not linked) and os.access(d, need):
            return True
    except FileNotFoundError:
        if not linked:
            return False
    except OSError:
        pass
    _unread(unread, d)
    return False


def _unread(unread: list, *paths) -> None:
    unread += [lines._clean(str(p)) for p in paths]


def _names(ptr, name: str) -> str | None:
    """The pointer's `to`, or its `for` (lr6 R2), where it names the box's folder `name`, else
    None: a spelt path (so a hash of it raises nothing), by the key its volume gives now or,
    where the checkout went with its volume, by either key."""
    for k in ("to", "for"):                 # lr6 R2: a line moved to its `for`'s own box
        to = ptr.get(k) if isinstance(ptr, dict) else None
        if isinstance(to, str) and not lines._bad(to) and os.path.isabs(to) \
                and os.path.normpath(to) == to and name in lines.addresses(to):
            return to
    return None


def _files(b: Path, now: float, unread: list) -> list:
    """(folder, path, pointer or None, when sent) for each pointer file of one box, closed ones
    too. A file moved meanwhile is no line where it was: it is read again where it went, since a
    line only goes on through FOLDERS."""
    found = []
    if not _dir(b, unread):
        return found
    for f in FOLDERS:
        d = b / f if f else b
        if f and not _dir(d, unread):
            continue
        refused: list = []
        for p in lines._oldest(d, refused):
            ptr = lines._load(p)
            at = lines._sent_at(p, ptr, now)
            if ptr is None or at is None:
                shut = at is None or not os.access(p, os.R_OK)
                if not os.path.lexists(p):
                    continue
                if shut:
                    refused.append(p)
            if at is not None:
                found.append((f, p, ptr, at))
        _unread(unread, *refused)
    return found


def _by_line(kept: list) -> list:
    """`_files`' entries by line, one list for each name in a box: the files that stand now, or
    the last one read where none does; with a closed one, none that its close left behind."""
    by: dict = {}
    for e in kept:
        by.setdefault(e[1].stem, []).append(e)
    out = []
    for es in by.values():
        es = es if len(es) == 1 else [e for e in es if os.path.lexists(e[1])] or es[-1:]
        closed = any(e[0] == lines.CLOSED for e in es)
        out.append([e for e in es if not (closed and e[0] == lines.CLOSING)])
    return out


def _state(f: str, p: Path, ptr, name: str) -> str | None:
    """The state a row gives the line, or None for one that is never a row: closed, or a notice
    printed."""
    if f == lines.CLOSED:
        return None
    if f == lines.ASIDE or not isinstance(ptr, dict) or "closed" in ptr:
        return "set aside"
    why = lines._why_not(ptr, p.stem, None, from_checkout=False, printed=f != "")
    if why == lines.NO_POINTER or (not f and why not in (None, lines.WAIT)) \
            or _names(ptr, name) is None:
        return "set aside"
    unseen = f != "" and lines._unseen(p.parent.parent, p.stem, f)
    if lines.notice(ptr):                   # asked before `opened`, which a shown one reads
        return "waiting" if unseen or not f else None
    if f == lines.CLOSING:                  # review 1, F6: its close was cut between two renames
        return "taken"
    return lines._state(f, ptr, os.path.lexists(lines._mark(p, f)), unseen)


def _is_top(path: str) -> bool:
    t = lines.top(path)
    return t is not None and lines.same(t, path)


def _box_rows(root, b: Path, given: str | None, now: float, older: float, unread: list) -> list:
    """One box's rows. `given`: the checkout that names it, the one swept from or a mapped one."""
    from . import mod
    kept = _files(b, now, unread)
    place = next((to for to in (_names(e[2], b.name) for e in kept) if to), None)
    where = place or lines._clean(given or b.name)
    found, ages = [], [max(0.0, now - e[3]) for e in kept]
    for es in _by_line(kept):
        got = []
        for f, p, ptr, at in es:
            age = max(0.0, now - at)
            st = _state(f, p, ptr, b.name)
            if st is None or (st != "set aside" and not age > older):
                continue
            row = {"id": lines._cut(lines._clean(p.stem), 64), "state": st,
                   "age": mod._ago(age), "box": where, "sender": None, "head": None}
            if st == "set aside":
                row["why"] = lines._aside_why(root, f, p, ptr)
            else:
                row.update(sender=ptr.get("from") or lines.NO_SENDER, head=lines.head_of(ptr))
            got.append(row)
        found += sorted(got, key=lambda r: r["state"] == "set aside")[:1]
    names = [c for c in (place, given) if c]
    if names and not any(_is_top(c) for c in names):
        found.insert(0, {"id": None, "state": GONE, "age": mod._ago(max(ages, default=0.0)),
                         "box": where, "sender": None, "head": None})
    return found


def sweep(root, t: str | None, now: float | None = None, older: float = OLDER,
          every: bool = False) -> tuple[dict, str | None]:
    """(the object of `--json`: the rows by box, oldest file first in each folder; the map's
    fault, or None). `t` is the checkout swept from, not read with `every`."""
    from . import answers
    now = time.time() if now is None else now
    fault, only, unread, found = None, None, [], []
    if not every:
        mine, fault = answers.answered_by(t)
        only = {a: c for c in mine for a in lines.addresses(c)}
        only.update({a: t for a in lines.addresses(t)})
    d, names = Path(root) / lines.DIR, []
    if _dir(d.parent, unread, os.X_OK, link=True) and _dir(d, unread, link=True):
        try:
            names = sorted(os.listdir(d))
        except OSError:
            _unread(unread, d)
    for name in names:
        b = d / name
        if only is not None and name not in only:
            continue
        if only is None and os.path.isfile(b) and not os.path.islink(b):
            continue                        # a stray file of `lines/` is no box
        found += _box_rows(root, b, only and only[name], now, older, unread)
    return {"schema": SCHEMA, "checkout": None if every else t, "all": every, "older": older,
            "rows": found, "unread": unread}, fault


def text(row: dict) -> str:
    """One row as the verb prints it: the object's own words, each clean there already."""
    said = f"{row['id'] or '-'}  {row['state']} {row['age']}  in {row['box']}"
    if row["id"] is None:
        return said
    if "why" in row:
        return f"{said}  ({row['why']})"
    said = f"{said}  from {row['sender']}"
    return f"{said}: {row['head']}" if row["head"] else said
