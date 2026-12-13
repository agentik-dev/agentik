"""`check`'s discovery (packet c1-check R1, R2): which repositories a PATH names, which files
each holds, and the kind of each file by its path.

Git runs as `git -c core.fsmonitor=false -C <folder>` with `GIT_OPTIONAL_LOCKS=0` and the
caller's own repository variables dropped, so no read takes the index lock, answers for another
repository or starts a program the repository's configuration names. Nothing here writes a file.
"""

import os
import subprocess

import agentik_records

from .table import LEDGER_FILES, LEDGER_FOLDER, SPEC_FILE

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


class Refused(Exception):
    """A PATH that names no repository and no folder of checkouts (exit 2, nothing run)."""


def git_env(env):
    """`env` less the repository variables and the inherited config items, with no optional
    lock and NO_PROGRAM's items as the only config items."""
    out = {k: v for k, v in env.items() if k not in GIT_DROP
           and not k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))}
    out["GIT_OPTIONAL_LOCKS"] = "0"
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


def top_of(folder, env):
    """The top of the git working tree `folder` stands in, a linked worktree its own; None
    where it stands in none."""
    code, out = git(folder, env, "rev-parse", "--show-toplevel")
    top = out.strip()
    return os.path.realpath(top) if code == 0 and top else None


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


class File(object):
    """One file: `rel` from its base, `base` the top or the records folder, `shown` as the
    report names it, `kind`, `read`, the checkers that read it, and its counts."""

    def __init__(self, base, rel, shown, records=False, store=True):
        self.base, self.rel, self.shown, self.records = base, rel, shown, records
        self.path = os.path.join(base, rel)
        self.kind = kind_of(rel, records, store)
        self.read = []
        # the counts `check`'s own rules give a file of a loaded kind (gaps.py), else None
        self.bytes = self.tokens = None


class Repo(object):
    """One repository's files and its records folder (R2)."""

    def __init__(self, top, env):
        self.top = top
        self.files, self.unread = [], None
        self.records, self.records_state, self.records_why = None, "own", None
        names = listed(top, env)
        if names is None:
            self.unread = "git ls-files failed in %s" % top
            names = []
        store = SPEC_FILE in names and holds_store(top)
        self.files = [File(top, rel, rel, store=store) for rel in names
                      if os.path.isfile(os.path.join(top, rel))]
        try:
            answer = agentik_records.resolve(top)
        except agentik_records.NoRepo:
            answer = {"state": "own"}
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
