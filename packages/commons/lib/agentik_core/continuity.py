"""Compare charter records as data. Never infer completion from a missing line."""

from __future__ import annotations

import os
import re
import stat
import subprocess
from collections import Counter
from pathlib import Path

_LIMIT = 65536
_NAME = re.compile(r"(\d{4}-\d{2}-\d{2})-(\d+)(-[A-Za-z0-9._-]+)?\.md")
_SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
_SECTIONS = {"Done-ness", "Handover", "While waiting", "Waits on the owner", "Next act"}
_BOX = re.compile(r"^ {0,3}(?:[-*+]|\d+[.)])\s+\[([ xX])\]\s+(.+)")
_WAIT = re.compile(r"^ {0,3}- ((?:hand|owed|ready):\s+.+)")
_DISPOSITION = re.compile(r" => (?:completed|cancelled|canceled|deferred|transferred|edited): .+$")
_EVIDENCE = "cannot verify prior charter. Check repository history and predecessor handoff before retrying"


def _items(text):
    """Yield (line number, checked, full normalized text), excluding code and examples."""
    section = fence = None
    item = None
    for number, line in enumerate(text.splitlines() + [""], 1):
        if fence:
            if re.fullmatch(r" {0,3}" + fence[0] + "{" + str(len(fence)) + r",}\s*", line):
                fence = None
            continue
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if item:
            if line.strip() and not marker and not re.match(r"^\s*(?:#|[-*+]\s|\d+[.)]\s)", line):
                item[2].append(line)
                continue
            n, closed, parts = item
            body = " ".join(" ".join(parts).split())
            yield n, closed, _DISPOSITION.sub("", body) if closed else body
            item = None
        if marker:
            fence = marker[1]
        elif line.startswith("## "):
            section = line[3:].strip()
        elif section in _SECTIONS:
            box = _BOX.match(line)
            if box:
                item = [number, box[1] != " ", [box[2]]]
            elif section in ("While waiting", "Waits on the owner"):
                wait = _WAIT.match(line)
                if wait:
                    item = [number, False, [wait[1]]]


def open_lines(text):
    """Locations only. Do not put private checklist text into diagnostics or commands."""
    return [n for n, closed, _ in _items(text) if not closed]


def check(versions):
    """Fold committed versions in order, retaining losses until explicitly reconciled.

    Only a *new* checked occurrence can settle a pending copy of the same item.
    A checked item removed after completion need not appear in any later version.
    """
    pending, closed, current = Counter(), Counter(), Counter()
    for text in versions:
        current, done = Counter(), Counter()
        for _, complete, body in _items(text):
            (done if complete else current)[body] += 1
        pending -= done - closed
        pending |= current
        closed = done
    missing = pending - current
    if missing:
        raise ValueError(f"open work omitted ({sum(missing.values())} items). Compare the prior "
                         "committed charter with the draft. Restore each full item, check it off, "
                         "or record '- [x] original text => transferred: destination' and retry")


def _git(folder, *args, allow=()):
    try:
        p = subprocess.run(["git", "--literal-pathspecs", *args], cwd=folder, timeout=5,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env={**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
                                "GIT_NO_REPLACE_OBJECTS": "1", "GIT_NO_LAZY_FETCH": "1",
                                "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError):
        raise ValueError(_EVIDENCE) from None
    if p.returncode in allow:
        return None
    if p.returncode:
        raise ValueError(_EVIDENCE)
    return p.stdout


def head(folder):
    """An unborn branch alone has no commit."""
    rev = _git(folder, "rev-parse", "--verify", "--quiet", "HEAD", allow=(1,))
    if rev is None:
        branch = _git(folder, "symbolic-ref", "HEAD").decode().strip()
        if _git(folder, "show-ref", "--verify", "--quiet", branch, allow=(1,)) is None:
            return None
        raise ValueError(_EVIDENCE)
    return rev.decode().strip()


def _snapshot(folder, rev, name, *, fallback=False):
    """Prefer the exact path. A new dated charter continues its own suffix only."""
    match = _NAME.fullmatch(name) if fallback else None
    candidates = {}
    for entry in _git(folder, "ls-tree", "-z", "-l", rev, "--", "." if match else name).split(b"\0"):
        if not entry:
            continue
        info, filename = entry.split(b"\t", 1)
        filename = os.fsdecode(filename)
        if filename == name:
            break
        other = _NAME.fullmatch(filename)
        if match and other and other[3] == match[3]:
            candidates[other[1], int(other[2]), filename] = info
    else:
        if not candidates:
            return None
        key = max(candidates)
        filename, info = key[-1], candidates[key]
    mode, kind, blob, size = info.split()
    if mode not in (b"100644", b"100755") or kind != b"blob" or int(size) > _LIMIT:
        raise ValueError(_EVIDENCE)
    return filename, blob.decode(), _git(folder, "cat-file", "blob", blob.decode())


def _before_last_change(folder, rev, name):
    change = _git(folder, "log", "-1", "--first-parent", "--format=%H", rev, "--", name)
    if change:
        parents = _git(folder, "rev-list", "-1", "--parents", change.decode().strip()).split()
        if len(parents) > 1:
            return parents[1].decode()
    return None


def verify(path, raw, *, base=None, unborn=False, predecessor=None, require_change=False):
    """Check before committing, including intervening changes since a pinned launch.

    A host that accepts an already committed charter also needs the version just
    before that commit, even if unrelated commits have advanced HEAD since then.
    """
    path = Path(path).absolute()
    folder, name = path.parent, path.name
    rev = head(folder)
    latest = _snapshot(folder, rev, name) if rev else None
    if require_change and latest and latest[2] == raw:
        raise ValueError("the checkpoint must change the charter before committing")
    if predecessor:
        base, previous, blob = predecessor
        if (not isinstance(previous, str) or not _NAME.fullmatch(previous)
                or not isinstance(base, str) or not _SHA.fullmatch(base)):
            raise ValueError(_EVIDENCE)
        source = _snapshot(folder, base, previous)
        if not source or source[1] != blob:
            raise ValueError(_EVIDENCE)
    elif unborn:
        source = None
        previous = name
    else:
        if not base and latest and latest[2] == raw:
            base = _before_last_change(folder, rev, name)
        base = base or rev
        if not base:
            return
        if not isinstance(base, str) or not _SHA.fullmatch(base):
            raise ValueError(_EVIDENCE)
        source = _snapshot(folder, base, name, fallback=True)
        previous = source[0] if source else name

    versions = [source[2]] if source else []
    if base != rev:
        if not rev:
            raise ValueError(_EVIDENCE)
        if base:
            _git(folder, "merge-base", "--is-ancestor", base, rev)
        # Before the proposed file first exists the same sitting may have
        # used another numbered file. Search its directory from launch.
        rollover = not source or previous != name
        paths = ["."] if rollover else [name]
        changes = _git(folder, "log", "--first-parent", "--format=%H", "-65",
                       f"{base}..{rev}" if base else rev, "--", *paths).splitlines()
        if len(changes) > 64:
            raise ValueError("too many charter changes to verify. Reconcile history before retrying")
        for commit in reversed(changes):
            snapshot = _snapshot(folder, commit.decode(), name, fallback=rollover)
            if not snapshot and previous != name:
                snapshot = _snapshot(folder, commit.decode(), previous)
            if snapshot:
                versions.append(snapshot[2])
    if latest:
        versions.append(latest[2])
    check(v.decode("utf-8") for v in [*versions, raw])


def verify_file(path):
    """The charter can live outside a checkout. Read regular files only."""
    path = Path(path).absolute()
    if not any(os.path.lexists(p / ".git") for p in path.parents):
        return
    with open(path, "rb", opener=lambda p, flags: os.open(p, flags | os.O_NONBLOCK)) as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError(_EVIDENCE)
        raw = stream.read(_LIMIT + 1)
        if len(raw) > _LIMIT:
            raise ValueError(_EVIDENCE)
    verify(path, raw)
