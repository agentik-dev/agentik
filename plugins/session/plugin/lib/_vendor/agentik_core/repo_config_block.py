"""The flow values of a repository's `.claude/agentik/config.yaml` rewritten as block YAML.

`repo_config.read`, the strict reader, refuses a flow mapping or a flow list, which the same
parser accepts with its two options. `to_block` turns a text of the second kind into one of the
first: only the lines that hold a flow value change, every other byte stays, and a comment after
the value goes on the key's own line. The proof is in the function: the new text, read strictly,
equals the old text read with the two options, types included, or it refuses with the file and
the line (`repo_config.RepoConfigError`), as it does for a value block form cannot hold.

`plan(top)` reads one checkout's file and gives its changes, and `write(plan)` replaces the file
by a temporary one in its own folder, the mode kept. Both refuse a link, at the file or at a
folder above it inside the top, a file that is not regular and one that changed since the plan's
read. Standard library only; nothing here runs git.
"""

from __future__ import annotations

import contextlib
import dataclasses
import os
import re
import stat
import tempfile
from typing import Any, List, NamedTuple, Optional, Tuple

from . import repo_config
from .repo_config import RepoConfigError

STEP = "  "                                         # a block's indent below its key
_VALUE = re.compile(r"^( *[A-Za-z0-9_][A-Za-z0-9_.-]* *:) +(?=[\[{])")
_ITEM = re.compile(r"^ *- +(?=[\[{])")
_CLOSER = {"{": "}", "[": "]"}


class Change(NamedTuple):
    """One line that holds a flow value: its number, its text and the block lines in its place."""
    line: int
    old: str
    new: Tuple[str, ...]


def _items(flow: str) -> Tuple[List[str], int]:
    """(the items of the flow value `flow` opens with, as typed, the index after its closer).

    It splits only what the reader has accepted, by the reader's own quote rule: a quote opens
    anywhere, a backslash escapes inside double quotes, a doubled quote inside single ones."""
    closer, quote = _CLOSER[flow[0]], ""
    items, start, i = [], 1, 1
    while i < len(flow):
        ch = flow[i]
        if quote:
            if quote == '"' and ch == "\\":
                i += 1
            elif ch == quote and quote == "'" and flow[i + 1:i + 2] == "'":
                i += 1
            elif ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch in (",", closer):
            items.append(flow[start:i].strip(" "))
            start = i + 1
            if ch == closer:
                break
        i += 1
    return ([] if items == [""] else items), i + 1


def _change(n: int, line: str, path: str) -> Optional[Change]:
    """The change of line `n`, its text with no line ending; None where it holds no flow value."""
    if _ITEM.match(line):
        raise RepoConfigError(path, n, "a flow mapping in a list: block form cannot hold it here")
    m = _VALUE.match(line)
    if not m:
        return None
    flow = line[m.end():]
    items, end = _items(flow)
    if not items:
        what = "mapping (`{}`)" if flow[0] == "{" else "list (`[]`)"
        raise RepoConfigError(path, n, f"an empty flow {what}: block form cannot hold it")
    pad = " " * (len(line) - len(line.lstrip(" "))) + STEP + ("" if flow[0] == "{" else "- ")
    return Change(n, line, ((m.group(1) + flow[end:]).rstrip(" "),) + tuple(pad + x for x in items))


def _rewrite(text: str, path: str) -> Tuple[str, Tuple[Change, ...]]:
    """(the new text, the lines that changed), proven; a refusal otherwise."""
    old = repo_config.load(text, path, allow_flow=True, allow_block_list_mappings=True)[0]
    raws = text.split("\n")
    changes: List[Change] = []
    out: List[str] = []
    came: List[int] = []                            # each new line's number in the old text
    crlf = False                                    # whether the line above ended in CR LF
    for n, raw in enumerate(raws, 1):
        cr = raw.endswith("\r")
        made = _change(n, raw[:-1] if cr else raw, path)
        if made is None:
            lines = [raw]
        else:                                       # the last line's own end stays as it was
            changes.append(made)
            inner = "\r" if cr or (n == len(raws) and crlf) else ""
            lines = [x + inner for x in made.new[:-1]] + [made.new[-1] + ("\r" if cr else "")]
        out += lines
        came += [n] * len(lines)
        crlf = cr
    if not changes:
        return text, ()
    new = "\n".join(out)
    try:
        got: Any = repo_config.load(new, path)[0]
    except RepoConfigError as e:
        line = came[e.line - 1] if e.line is not None else changes[0].line
        raise RepoConfigError(path, line, f"block form cannot hold this file: {e.reason}") from None
    if repr(got) != repr(old):                      # `repr`: 1, 1.0 and true differ, and the order
        raise RepoConfigError(path, changes[0].line,
                              "the block form would not read as the flow form does")
    return new, tuple(changes)


def to_block(text: str, path: str) -> str:
    """`text` with each flow value in block form; `text` itself where it holds none."""
    return _rewrite(text, path)[0]


def changes(text: str, path: str) -> Tuple[Change, ...]:
    """The lines `to_block` changes, in the file's order."""
    return _rewrite(text, path)[1]


# --- one checkout's file ------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class Plan:
    path: str                                       # the file, under the top's real path
    changes: Tuple[Change, ...]
    data: bytes                                     # the file as read
    new: bytes
    ident: Tuple[int, int]                          # the file's device and inode


def _read(path: str) -> Tuple[bytes, os.stat_result]:
    """(the bytes, the open file's stat) of the regular file at `path`, no link followed at it
    and nothing waited for; an OSError, or ValueError where it is not regular."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(fd, "rb") as fh:
        st = os.fstat(fh.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("not a regular file")
        return fh.read(), st


def plan(top: str) -> Optional[Plan]:
    """What `write` would do to the file of the checkout at `top`, nothing written; None where the
    checkout has no such file. Raises RepoConfigError on any refusal."""
    _real, path, target = repo_config.locate(top)
    if target is None:
        return None
    if target != path:
        raise RepoConfigError(path, None, f"a link, at it or above it: its real path is {target}")
    try:
        data, st = _read(path)
    except (OSError, ValueError) as e:
        raise RepoConfigError(path, None, f"cannot read: {getattr(e, 'strerror', None) or e}") from None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise RepoConfigError(path, data.count(b"\n", 0, e.start) + 1, "not UTF-8") from None
    new, made = _rewrite(text, path)
    return Plan(path, made, data, new.encode("utf-8"), (st.st_dev, st.st_ino))


def _unchanged(p: Plan) -> int:
    """The file's mode bits, where it is still the file the plan read, by its identity and its
    bytes; a refusal otherwise."""
    try:
        data, st = _read(p.path)
        if os.path.realpath(p.path) == p.path and (st.st_dev, st.st_ino) == p.ident and data == p.data:
            return stat.S_IMODE(st.st_mode)
    except (OSError, ValueError):
        pass
    raise RepoConfigError(p.path, None, "changed since it was read: nothing was written")


def write(p: Plan) -> None:
    """Replace the file by the plan's new text: a temporary file in its folder, its mode the
    file's, moved over it once the file is seen to be unchanged. A RepoConfigError where it
    changed, an OSError where the folder or the disk refuses; the file is then as it was and the
    temporary one removed. A plan with no change writes nothing."""
    if not p.changes:
        return
    _unchanged(p)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(p.path), prefix=".config.yaml.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(p.new)
            fh.flush()
            os.fsync(fh.fileno())
            os.fchmod(fh.fileno(), _unchanged(p))
        os.replace(tmp, p.path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
