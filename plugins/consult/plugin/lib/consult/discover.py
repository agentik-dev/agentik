"""`check`'s discovery (packet c1-check R1, R2): which repositories a PATH names, which files
each holds, and the kind of each file by its path.

Git runs as `git -c core.fsmonitor=false -C <folder>` with `GIT_OPTIONAL_LOCKS=0` and the
caller's own repository variables dropped, so no read takes the index lock, answers for another
repository or starts a program the repository's configuration names. Nothing here writes a file.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
from dataclasses import InitVar, dataclass, field
from typing import Mapping

import agentik_records

from .table import LEDGER, LEDGER_FILES, LEDGER_FOLDER, SPEC_FILE, SPEC_FOLDER

# the git variables that would aim a read at another repository than the folder named
GIT_DROP = agentik_records.LOCAL_ENV
# the configuration under which a read of git starts no program the repo names: an index read
# (`ls-files`) runs `core.fsmonitor`'s command; each git call carries it as `-c`, and each child
# inherits it through GIT_CONFIG_COUNT, so the script copies and the tools read under it
NO_PROGRAM = (("core.fsmonitor", "false"),)

# the kinds, in the order the counting line shows them (R2 and the brief's list); the spec
# tool's two (packet c9-spec-kinds R1) stand after `ledger` and take no path another kind takes
KINDS = ("claude-md", "agents-md", "rule", "ledger", "requirements", "spec", "backlog", "charter",
         "packet", "design", "skill", "agent", "command", "readme")
BACKLOG_FILES = ("HANDOFF.md", "NICE_TO_HAVE.md")
# a candidate's marks (the bounded lookup, rule 4): a ledger's file and its folder, a spec
# store's SPEC.md and its folder; and the file, from the git top, whose plugin sources are the
# candidates below it (rule 2)
LEDGER_MARKS = (LEDGER, LEDGER_FOLDER)
STORE_MARKS = (SPEC_FILE, SPEC_FOLDER)
MARKETPLACE = os.path.join(".claude-plugin", "marketplace.json")


class Refused(Exception):
    """A PATH that names no repository and no folder of checkouts (exit 2, nothing run)."""


def git_env(env):
    """`env` less the repository variables and the inherited config items, with no optional
    lock and NO_PROGRAM's items as the only config items."""
    out = {k: v for k, v in env.items() if k not in GIT_DROP
           and not k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))}
    out["GIT_OPTIONAL_LOCKS"] = "0"
    # Reading an indexed manifest or policy must not populate a partial clone.
    out["GIT_NO_LAZY_FETCH"] = "1"
    out["GIT_CONFIG_COUNT"] = str(len(NO_PROGRAM))
    for n, (key, value) in enumerate(NO_PROGRAM):
        out["GIT_CONFIG_KEY_%d" % n], out["GIT_CONFIG_VALUE_%d" % n] = key, value
    return out


def git(folder, env, *args):
    """(exit code, stdout) of `git -C folder args`; (127, "") where git cannot start."""
    items = [w for key, value in NO_PROGRAM for w in ("-c", "%s=%s" % (key, value))]
    try:
        p = subprocess.run(["git"] + items + ["-C", folder] + list(args), env=git_env(env),
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return 127, ""
    return p.returncode, p.stdout.decode("utf-8", errors="surrogateescape")


def top_of(folder, env, marks=(LEDGER_MARKS, STORE_MARKS)):
    """The top of the repository `folder` stands in, by the bounded lookup (draft hq ADR 142;
    hq's ruling of 2026-12-12-12, rules 1 to 7 with 2a and 5a); None where it stands in no git
    working tree. The candidates are the git top (a linked worktree's its own) and the paths
    `registered` reads from that top's marketplace file; the answer is the deepest candidate
    that is `folder` or holds it and whose listing has one of `marks`, else the git top. A
    candidate holds `folder` where it is the same folder, by device and inode, as `folder` or
    one of its parents up to the top (rule 5a), so a spelling in another letter case on a
    volume that ignores case is that folder. A ledger is known by its marks, a spec store by
    its own; no other folder is ever asked."""
    code, out = git(folder, env, "rev-parse", "--show-toplevel")
    top = out.strip()
    if code != 0 or not top:
        return None
    top = os.path.realpath(top)
    chain = lineage(folder, top)
    found, here = top, identity(top)
    best = chain.index(here) if here in chain else len(chain)
    for rel in registered(top):
        try:
            candidate = os.path.realpath(os.path.join(top, rel))
        except (OSError, ValueError):
            continue
        seen = identity(candidate)
        if seen in chain and chain.index(seen) < best and holds(candidate, marks):
            found, best = candidate, chain.index(seen)
    return found


def identity(path):
    """(st_dev, st_ino) of `path`, or None where it cannot be read."""
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return None
    return st.st_dev, st.st_ino


def lineage(folder, top):
    """The identities of `folder`'s real path and of each of its parents, nearest first, up to
    the first that is `top` and no further (rule 5a); a parent that cannot be read ends it."""
    stop = identity(top)
    chain: list[tuple[int, int]] = []
    try:
        at = os.path.realpath(folder)
    except (OSError, ValueError):
        return chain
    while True:
        seen = identity(at)
        if seen is None:
            return chain
        chain.append(seen)
        up = os.path.dirname(at)
        if seen == stop or up == at:
            return chain
        at = up


def rel_of(path, top):
    """`path`'s real path from `top`, with '/' between its names as typed, where `top` is the
    same folder, by device and inode, as the path's own folder or one of its parents; else
    None. A spelling in another letter case on a volume that ignores case is inside its top."""
    stop = identity(top)
    at = os.path.realpath(path)
    names: list[str] = []
    while stop is not None:
        if identity(at) == stop:
            return "/".join(reversed(names)) or "."
        up, name = os.path.split(at)
        if up == at:
            return None
        names.append(name)
        at = up
    return None


# the most bytes the marketplace file may hold to be read (rule 2a); a larger one registers nothing
MARKETPLACE_MOST = 1048576


def registered(top):
    """The paths, from `top`, that its marketplace file registers: each plugin's `source` that
    is a relative path inside the repo, and each of its ancestors below `top` (rule 2). The
    file is read only where it is a regular file of at most MARKETPLACE_MOST bytes; one that is
    not, is missing, or fails to read or parse registers nothing and raises nothing, as does a
    `plugins` that is no list; an entry that is no object is skipped, and so is a source that
    is no string, holds a NUL, is absolute or holds `..` (rule 2a). A symbolic link is no
    regular file: it is read with lstat and opened with O_NOFOLLOW, as harness reads it (row
    mr3e-converge R6)."""
    path = os.path.join(top, MARKETPLACE)
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MARKETPLACE_MOST:
            return []
        flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(path, flags)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_size > MARKETPLACE_MOST:
                return []
            raw = b""
            while len(raw) <= MARKETPLACE_MOST:
                more = os.read(fd, MARKETPLACE_MOST + 1 - len(raw))
                if not more:
                    break
                raw += more
        finally:
            os.close(fd)
        if len(raw) > MARKETPLACE_MOST:
            return []
        data = json.loads(raw.decode("utf-8"))
    except Exception:  # rule 2a: any failure to read or parse the file registers nothing
        return []
    plugins = data.get("plugins") if isinstance(data, dict) else None
    paths = []
    for entry in plugins if isinstance(plugins, list) else ():
        source = entry.get("source") if isinstance(entry, dict) else None
        if not isinstance(source, str) or "\x00" in source or source.startswith("/"):
            continue
        parts = [part for part in source.split("/") if part not in ("", ".")]
        if ".." in parts:
            continue
        for n in range(len(parts), 0, -1):
            rel = "/".join(parts[:n])
            if rel not in paths:
                paths.append(rel)
    return paths


def holds(folder, marks):
    """Whether `folder`'s own listing has every name of one of `marks`, compared as bytes: a
    volume that ignores letter case answers a name's lower case, its listing does not (rule 4)."""
    try:
        names = set(os.listdir(os.fsencode(folder)))
    except (OSError, ValueError):
        return False
    return any(all(os.fsencode(name) in names for name in mark) for mark in marks)


def is_checkout(folder):
    return os.path.isdir(folder) and os.path.exists(os.path.join(folder, ".git"))


def cannot_read(folder):
    """Whether `folder` is a folder `os.access` cannot read or list (packet c2-gaps R6, B2)."""
    return os.path.isdir(folder) and not os.access(folder, os.R_OK | os.X_OK)


# why a child of a folder of checkouts is not checked (c2-gaps R6, B2): (the cause, the remedy)
UNREADABLE = ("{child} cannot be read", "check its permissions")
NOT_A_CHECKOUT = ("{child}: git does not read it as a checkout", "run git -C {child} status")


def repos_of(paths, env, unread=None):
    """The tops PATHs name, each once, in the order first named (R1); raises Refused on a PATH
    that answers none. A child of a folder of checkouts that is not checked goes to `unread`
    as (the folder, the child, (the cause, the remedy)) where a list is given (c2-gaps R6, n10);
    a folder with no readable checkout is refused, whatever its other children."""
    unread = [] if unread is None else unread
    tops = []
    for path in paths:
        try:
            here = os.path.abspath(path)  # a relative PATH reads the current folder
        except OSError:
            raise Refused(path)
        folder = here if os.path.isdir(here) else os.path.dirname(here)
        top = top_of(folder, env) if os.path.exists(here) else None
        if top:
            found = [top]
        elif os.path.isdir(here):
            try:
                names = sorted(os.listdir(here))
            except OSError:
                raise Refused(path)
            found, locked = [], []
            for name in names:
                child = os.path.join(here, name)
                if is_checkout(child):
                    top = top_of(child, env)
                    if top:
                        found.append(top)
                    else:
                        locked.append((child, UNREADABLE if cannot_read(child)
                                       else NOT_A_CHECKOUT))
                elif cannot_read(child):
                    locked.append((child, UNREADABLE))
            if not found:
                raise Refused(path)
            unread += [(here, child, why) for child, why in locked
                       if (here, child, why) not in unread]
        else:
            raise Refused(path)
        tops += [t for t in found if t not in tops]
    return tops


def listed(folder, env):
    """`git ls-files -co --exclude-standard` in `folder`, relative to it; None on a failure."""
    code, out = git(folder, env, "ls-files", "-z", "-co", "--exclude-standard")
    if code != 0:
        return None
    return sorted(set(name for name in out.split("\0") if name))


def kind_of(rel, records=False, store=True):
    """The kind of the file at `rel`, a path from the top or the records folder (`records`
    true); None for a file of no kind, which the hygiene scan alone reads. A file of a records
    folder is never of the spec tool's two kinds (c9 R1). `store` says the top holds SPEC.md:
    a path alone cannot say it, so a caller that reads a repo passes it, and a file under
    `spec/` is `spec` only where it is true (c9 R1a; a `spec/` folder alone is any project's
    test folder)."""
    kind = c1_kind(rel)
    if kind or records:
        return kind
    parts = rel.split("/")
    if len(parts) == 2 and parts[0] == "requirements" and parts[1].endswith(".md") \
            and parts[1] != ".md":
        return "requirements"
    if rel == SPEC_FILE or store and parts[0] == "spec" and len(parts) > 1:
        return "spec"
    return None


def holds_store(top):
    """Whether the top holds SPEC.md, the spec store's mark (c9 R1a)."""
    return os.path.isfile(os.path.join(top, SPEC_FILE))


def c1_kind(rel):
    """The kinds before the spec tool's. Those two are tried after these in kind_of, so each
    path keeps the kind it had before them (a file under `spec/agents/` stays an agent); no
    path matches one of them and a kind `KINDS` lists before it, so that list's order is the
    one the counting line shows and nothing else differs."""
    parts = rel.split("/")
    base = parts[-1]
    if base in ("CLAUDE.md", "CLAUDE.local.md"):
        return "claude-md"
    if base == "AGENTS.md":
        return "agents-md"
    if base.endswith(".md") and any(parts[i:i + 2] == [".claude", "rules"] and i == len(parts) - 3
                                    for i in range(len(parts))):
        return "rule"
    if rel in LEDGER_FILES or parts[0] == LEDGER_FOLDER and len(parts) > 1:
        return "ledger"
    if rel in BACKLOG_FILES:
        return "backlog"
    md = base.endswith(".md")
    if md and len(parts) == 3 and parts[:2] == ["history", "sittings"]:
        return "charter"
    if md and len(parts) == 3 and parts[:2] == ["design", "packets"]:
        return "packet"
    if md and (parts[0] == "design" and len(parts) > 1 or rel == "DESIGN.md"):
        return "design"
    if base == "SKILL.md" and len(parts) >= 3 and parts[-3] == "skills":
        return "skill"
    if md and len(parts) >= 2 and parts[-2] == "agents":
        return "agent"
    if md and len(parts) >= 2 and parts[-2] == "commands":
        return "command"
    if rel == "README.md":
        return "readme"
    return None


@dataclass(eq=False)
class File:
    """One file: `rel` from its base, `base` the top or the records folder, `shown` as the
    report names it, `kind`, `read`, the checkers that read it, and its counts."""

    base: str
    rel: str
    shown: str
    records: bool = False
    store: InitVar[bool] = True
    path: str = field(init=False)
    kind: str | None = field(init=False)
    read: list[str] = field(init=False, default_factory=list)
    bytes: int | None = field(init=False, default=None)
    tokens: int | None = field(init=False, default=None)

    def __post_init__(self, store: bool) -> None:
        self.path = os.path.join(self.base, self.rel)
        self.kind = kind_of(self.rel, self.records, store)


class Repo:
    """One repository's files and its records folder (R2)."""

    def __init__(self, top: str, env: Mapping[str, str]):
        self.top = top
        self.unread: str | None = None
        self.records: str | None = None
        names = listed(top, env)
        if names is None:
            self.unread = "git ls-files failed in %s" % top
            names = []
        store = SPEC_FILE in names and holds_store(top)
        self.files = [File(top, rel, rel, store=store) for rel in names
                      if os.path.isfile(os.path.join(top, rel))]
        # The bundled records reader also reads HEAD blobs, using the process
        # environment rather than the one supplied to discover.git.
        previous = os.environ.get("GIT_NO_LAZY_FETCH")
        try:
            os.environ["GIT_NO_LAZY_FETCH"] = "1"
            answer = agentik_records.resolve(top)
        except agentik_records.NoRepo:
            answer = {"state": "own"}
        finally:
            if previous is None:
                os.environ.pop("GIT_NO_LAZY_FETCH", None)
            else:
                os.environ["GIT_NO_LAZY_FETCH"] = previous
        self.records_state = answer.get("state")
        self.records_why = answer.get("why")
        if self.records_state == "out" and answer.get("records"):
            self.records = os.path.realpath(answer["records"])
            more = listed(self.records, env) or []
            self.files += [File(self.records, rel, os.path.join(self.records, rel), records=True)
                           for rel in more if os.path.isfile(os.path.join(self.records, rel))]

    def find(self, rel, records=None):
        """The files at `rel` from the top, then from the records folder."""
        return [f for f in self.files if f.rel == rel and (records is None or f.records == records)]

    def of_kind(self, kind):
        return [f for f in self.files if f.kind == kind]
