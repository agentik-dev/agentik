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
_LIST = re.compile(r"^( *)(?:[-*+]|\d+[.)])\s+(.*)")
_BOX = re.compile(r"^\[([ xX])\]\s+(.+)")
_WAIT = re.compile(r"^(?:hand|owed|ready):\s+.+")
_HEADING = re.compile(r"^ {0,3}(#{1,6})(?:\s+|$)")
_DISPOSITION = re.compile(r" => (?:completed|cancelled|canceled|deferred|transferred|edited): .+$")
_EVIDENCE = "cannot verify prior charter. Check repository history and predecessor handoff before retrying"


def _items(text, hidden=None):
    """Mark the same task blocks for accounting and exclusion from action text."""
    section = fence = None
    item = None
    indents = []
    separated = False
    lines = text.splitlines()
    for number, original in enumerate(lines + [""], 1):
        line = original.expandtabs(4)
        if fence:
            if re.fullmatch(r" *" + fence[0] + "{" + str(len(fence)) + r",}\s*", line):
                fence = None
            if hidden is not None:
                hidden.add(number)
            continue
        marker = re.match(r"^ *(`{3,}|~{3,})", line)
        heading = _HEADING.match(line)
        # A RESPAWN marker can share a line with a checklist.
        bullet = _LIST.match(re.sub(r"^RESPAWN\b[:.]?\s*", "", line))
        if item:
            if number <= len(lines) and not line.strip():
                separated = True
                continue
            indented = line.startswith(" " * item[3])
            detail = bullet and indented and not _BOX.match(bullet[2])
            if (line.strip() and not (marker or heading) and (not bullet or detail)
                    and (not separated or indented)):
                item[2].append(line)
                separated = False
                if hidden is not None:
                    hidden.add(number)
                continue
            n, closed, parts, _ = item
            separated = False
            body = " ".join(" ".join(parts).split())
            yield n, closed, _DISPOSITION.sub("", body) if closed else body
            item = None
        if marker:
            fence = marker[1]
            if hidden is not None:
                hidden.add(number)
        elif heading:
            if heading[1] == "##":
                section = line[heading.end():].strip()
            indents.clear()
        elif bullet:
            indent = len(bullet[1])
            while indents and indents[-1] > indent:
                indents.pop()
            # Four spaces at top level are code. Inside a list a child
            # marker can be indented relative to its parent's content.
            nested = indent <= (indents[-1] + 3 if indents else 3)
            if nested:
                indents.append(bullet.start(2))
            box = _BOX.match(bullet[2])
            if box and hidden is not None:
                hidden.add(number)
            if (nested and section in _SECTIONS) or hidden is not None:
                if box:
                    item = [number, box[1] != " ", [box[2]], bullet.start(2)]
                elif section in ("While waiting", "Waits on the owner") and _WAIT.match(bullet[2]):
                    item = [number, False, [bullet[2]], bullet.start(2)]
        else:
            indents.clear()


def prose(text):
    """Keep genuine Next act prose separate from checklists and fenced examples."""
    hidden = set()
    for _ in _items(text, hidden):
        pass
    return "\n".join(line for n, line in enumerate(text.splitlines(), 1) if n not in hidden)


def open_lines(text):
    """Locations only. Do not put private checklist text into diagnostics or commands."""
    return [n for n, closed, _ in _items(text) if not closed]


def check(versions, *, history=""):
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
        raise ValueError(f"open work omitted ({sum(missing.values())} items). {history}"
                         "Restore each full item, check it off, "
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
            return parents[1].decode(), parents[0].decode()
    return None, None


def _key(path):
    match = _NAME.fullmatch(path.name)
    return (path.parent, match[3]), (match[1], int(match[2]))


def _rolled_from(folder, base, change, name):
    """Recover a committed one-for-one rollover even with a newer sibling."""
    removed = _git(folder, "diff-tree", "-r", "--relative", "--no-renames", "--diff-filter=D",
                   "--name-only", "-z", base, change, "--", ".")
    group, number = _key(Path(name))
    names = [os.fsdecode(entry) for entry in removed.split(b"\0") if entry]
    prior = [n for n in names if _NAME.fullmatch(n) and _key(Path(n))[0] == group
             and _key(Path(n))[1] < number]
    return prior[0] if len(prior) == 1 else None


def verify(path, raw, *, base=None, unborn=False, predecessor=None, require_change=False,
           published=False):
    """Check before committing, including intervening changes since a pinned launch.

    A host that accepts an already committed charter also needs the version just
    before that commit, even if unrelated commits have advanced HEAD since then.
    """
    path = Path(path).absolute()
    folder = path.parent
    while not folder.is_dir() and folder != folder.parent:
        folder = folder.parent
    name = str(path.relative_to(folder))
    rev = head(folder)
    if published and (predecessor or base or unborn):
        # Compare exactly the pre-commit range, even at the history bound.
        parents = _git(folder, "rev-list", "-1", "--parents", rev).split()
        rev = parents[1].decode() if len(parents) > 1 else None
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
        change = None
        if not base and latest:
            base, change = _before_last_change(folder, rev, name)
        base = base or rev
        if not base:
            return
        if not isinstance(base, str) or not _SHA.fullmatch(base):
            raise ValueError(_EVIDENCE)
        source = _snapshot(folder, base, name, fallback=True)
        if change and source and source[0] != name:
            prior = _rolled_from(folder, base, change, name)
            if prior:
                source = _snapshot(folder, base, prior)
        previous = source[0] if source else name

    versions = [source[2]] if source else []
    where = f"from {base[:12]}" if base else "from the root commit"
    history = f"Inspect the charter changes {where} through HEAD, including intermediate commits. "
    if base != rev:
        if not rev:
            raise ValueError(_EVIDENCE)
        if base:
            _git(folder, "merge-base", "--is-ancestor", base, rev)
        # With a known source only the predecessor and destination belong to
        # this handoff. Sibling files can belong to parallel assignments.
        paths = list(dict.fromkeys([previous, name])) if source else ["."]
        changes = _git(folder, "log", "--first-parent", "--format=%H", "-65",
                       f"{base}..{rev}" if base else rev, "--", *paths).splitlines()
        if len(changes) > 64:
            raise ValueError("more than 64 charter changes. " + history +
                             "Preserve the predecessor, jobs and reconciled items in a committed "
                             "charter, then start a fresh launch from that commit")
        seen = {path: _snapshot(folder, base, path) for path in paths} if source else {}
        for commit in reversed(changes):
            if not source:
                snapshot = _snapshot(folder, commit.decode(), name, fallback=True)
                if snapshot:
                    versions.append(snapshot[2])
                continue
            for target in paths:
                snapshot = _snapshot(folder, commit.decode(), target)
                if snapshot and snapshot != seen[target]:
                    versions.append(snapshot[2])
                seen[target] = snapshot
    check((v.decode("utf-8") for v in [*versions, raw]), history=history)


def _read(path):
    with open(path, "rb", opener=lambda p, flags: os.open(p, flags | os.O_NONBLOCK | os.O_NOFOLLOW)) as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError(_EVIDENCE)
        raw = stream.read(_LIMIT + 1)
        if len(raw) > _LIMIT:
            raise ValueError(_EVIDENCE)
        return raw


def verify_selection(paths, checked=None):
    """Account for each selected charter before either repository is committed.

    A removal can roll into a single new, later charter of its own suffix.
    Existing, unselected or unrelated files never discharge the removed work.
    """
    removed, written = [], []
    for path in map(Path, paths):
        if os.path.lexists(path):
            written.append(path)
        else:
            removed.append(path)

    rolled = set()
    for path in removed:
        group, number = _key(path)
        targets = [p for p in written if _key(p)[0] == group and _key(p)[1] > number]
        replacement = b""
        if len(targets) == 1 and sum(_key(p)[0] == group for p in removed) == 1:
            target = targets[0]
            if not _snapshot(target.parent, head(target.parent), target.name):
                replacement = _read(target)
                rolled.add(target)
        verify(path, replacement)
    for path in written:
        if path != checked and path not in rolled:
            verify_file(path)


def verify_file(path):
    """The charter can live outside a checkout. Read regular files only."""
    path = Path(path).absolute()
    if not any(os.path.lexists(p / ".git") for p in path.parents):
        return
    verify(path, _read(path))
