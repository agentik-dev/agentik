"""Packet lr2-answers (design/42 §3 A, items 1, 3 and 4): the map of who answers for a repo.

`~/.claude/agentik/answers.yaml` (`$CLAUDE_CONFIG_DIR/agentik/answers.yaml` where that path
exists) holds named rows in the YAML subset, each a `checkout:` path and a flat `for:` list of
paths:

    example:
      checkout: ~/src/example/example-hq
      for:
        - ~/src/example/a-repo-no-sitting-opens

A checkout is answered for by at most one other, and an answerer is answered for by none. A
file that breaks either rule, cannot be read, or is no regular file (a link is none) is a fault:
every writer reports it and routes nothing, and `doctor` names it. No file is no map, and every
line goes where it went before; a path `lstat` cannot read is a fault, no missing file (`there`).

The map is no session setting: it changes no session's posture, only the box a pointer is
written in (`lines._route`). Packet lr6-live-takes: it applies only while the repo has no live
session (`standing.live`); a live session in a mapped repo takes its own lines, and at its take
moves into its own box those waiting for it in its answerer's (`lines._carry`), waiting ones
only: one the answerer's session has taken, opened or not, stays there (n590). The profiles
file and the resolver never read it. Each path is compared by its real path, folded as a line
box's key (`answerer` also by the map's own spelling of a `for`, sw11b n644); nothing here
writes.
"""
from __future__ import annotations

import os
import stat
from pathlib import Path

from . import lines
from .yamlsubset import YAMLSubsetError, load

NAME = "answers.yaml"
_MOST = 1 << 20                             # a map past a mebibyte is no map: a fault
_ROW = {"checkout", "for"}


def there(p) -> bool:
    """lr3 A5: False only where `lstat` says the file is missing. Any other error is a file the
    read then names as a fault: a folder that cannot be searched is not a missing map."""
    try:
        os.lstat(p)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except (OSError, ValueError):
        pass
    return True


def path(env=None) -> Path:
    env = os.environ if env is None else env
    ccd = env.get("CLAUDE_CONFIG_DIR")
    if ccd and there(Path(ccd) / "agentik" / NAME):
        return Path(ccd) / "agentik" / NAME
    return Path(env.get("HOME") or Path.home()) / ".claude" / "agentik" / NAME


def _typed(v, env, where: str) -> str:
    if not isinstance(v, str) or not v or lines._bad(v):
        raise ValueError(f"{where} is no path")
    if v == "~" or v.startswith("~/"):
        v = str(Path(env.get("HOME") or Path.home())) + v[1:]
    if not os.path.isabs(v):
        raise ValueError(f"{where} is no absolute path: {v}")
    return v


def _place(v, env, where: str) -> str:
    return os.path.realpath(_typed(v, env, where))


def _rows(doc, env, spelt=None) -> dict:
    """The folded checkout answered for, to its answerer's real path; ValueError on a fault.
    `spelt`, where given, is filled: each key to the paths the map names it by, unfolded."""
    if doc is None:
        return {}
    if not isinstance(doc, dict):
        raise ValueError("the file is no mapping of named rows")
    whom, answerers = {}, {}
    for name, row in doc.items():
        if not isinstance(row, dict) or set(row) - _ROW or "checkout" not in row:
            raise ValueError(f"row {name} is no `checkout:` and `for:` list")
        h = _place(row["checkout"], env, f"row {name}'s checkout")
        fors = row.get("for") or []
        if not isinstance(fors, list):
            raise ValueError(f"row {name}'s `for` is no list")
        answerers[lines._fold(h)] = h
        for i, f in enumerate(fors):
            t = _place(f, env, f"row {name}'s for item {i + 1}")
            if t == os.sep:                 # sw11b n644: no row answers for every path
                raise ValueError(f"row {name}'s for item {i + 1} is the root, /")
            key = lines._fold(t)
            if key in whom and not lines.same(whom[key], h):
                raise ValueError(f"{t} has two answerers, {whom[key]} and {h}")
            whom[key] = h
            if spelt is not None:
                v = _typed(f, env, "").rstrip("/")
                spelt.setdefault(key, set()).update({t, v} if os.path.normpath(v) == v else {t})
    for key, h in answerers.items():
        if key in whom:
            raise ValueError(f"{h} answers and is answered for")
    return whom


def _bytes(p: Path) -> bytes | None:
    """The file's bytes to one past the bound, or None where `p` is no regular file: a link, a
    FIFO, a device or a folder is never opened to be read (review 1, F3). The open never
    blocks and follows no link, and what it opened is asked again."""
    if not stat.S_ISREG(os.lstat(p).st_mode):
        return None
    fd = os.open(p, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        with os.fdopen(fd, "rb", closefd=False) as fh:
            return fh.read(_MOST + 1)
    finally:
        os.close(fd)


def read(env=None, spelt=None) -> tuple[dict, str | None]:
    """(the map, None), ({}, None) with no file, or ({}, the fault). Never raises. `spelt` as
    `_rows` fills it."""
    env = os.environ if env is None else env
    p = path(env)
    try:
        if not there(p):
            return {}, None
        data = _bytes(p)
        if data is None:
            return {}, f"{p}: unreadable: no regular file"
        if len(data) > _MOST:
            return {}, f"{p}: over {_MOST} bytes"
        return _rows(load(data.decode("utf-8")), env, spelt), None
    except YAMLSubsetError as e:
        return {}, f"{p}: {e}"
    except UnicodeDecodeError:
        return {}, f"{p}: not UTF-8"
    except OSError as e:
        return {}, f"{p}: unreadable: {e.strerror or e}"
    except (ValueError, RecursionError) as e:
        return {}, f"{p}: {e}"


def answerer(t: str, env=None) -> tuple[str | None, str | None]:
    """(the checkout that answers for `t`, or None; the map's fault, or None). `t` is matched
    by both spellings of a row's `for` (sw11b n644): its real path, and the path as the map
    names it, so a checkout moved with a link left at its old path keeps the answers stored
    for that path. A spelling the map does not name is matched by its real path alone."""
    spelt: dict = {}
    whom, fault = read(env, spelt)
    if not whom:
        return None, fault
    h = whom.get(lines._fold(t))
    if h is None:
        h = next((whom[key] for key, names in spelt.items()
                  if any(lines.same(n, t) for n in names)), None)
    return h, fault


def answered(t: str, env=None) -> bool:
    """Whether the map names an answerer for `t`: a fault names none."""
    return answerer(t, env)[0] is not None


def answered_by(h: str, env=None) -> tuple[list, str | None]:
    """lr4 A2: (the paths of the checkouts `h` answers for, the map's fault or None): each real
    one, and the one the map names where a link stands there now, unfolded (review 1, F5)."""
    spelt: dict = {}
    whom, fault = read(env, spelt)
    return [t for key, by in whom.items() if lines.same(by, h) for t in sorted(spelt[key])], fault
