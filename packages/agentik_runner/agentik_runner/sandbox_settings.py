"""A spawned worker's `--settings` document: Claude Code's Bash sandbox required, writes denied.

`compile(worktree, *, patterns=..., files=..., state_dir=..., git_dir=..., git_common_dir=...,
remotes=...)` turns what the caller read (the union of the gate patterns of main's list and the
worktree's, the worktree's tracked paths, the machine's state folder, the worktree's git
directory, the common git directory and the worktree's remotes) into a `Compiled`: the settings
document and the git configuration: the block on each remote's push URL, then
`maintenance.auto=false` and `gc.auto=0`: the worker's git starts no maintenance, since
pruning and log expiry write main's files and are main's work. It reads no file and runs no command;
the calls that touch the disk are `os.path.realpath`, so the document names real paths, one
`os.listdir` of `<git_common_dir>/worktrees`, which names the other registrations, and one
`os.path.isdir` of `<git_common_dir>/logs/refs/heads`.
The same inputs give the same bytes of `json.dumps(settings, sort_keys=True)`.

The document (hq ADRs 136 and 157, design/57 section 5.1 item 2):
- the sandbox enabled, required (`failIfUnavailable`) and with no unsandboxed command;
- `sandbox.filesystem.denyWrite`: literal absolute real paths alone, sorted, no duplicates:
  the state folder; each tracked path a gate pattern names (a glob is expanded here against
  the tracked paths, so no glob reaches the document); each `.claude/edit-gates` at any depth
  (the worktree's own whether tracked or not); each tracked `features/*.feature` at any depth
  (hq ADR 137); a literal pattern for an absent file as its path; the worktree's own `.git`
  entry, the pointer file or the folder, so a worker cannot point the worktree at another git
  folder; in `git_common_dir`, `hooks`, `config`, `config.worktree`, `commondir` (git reads it
  in main's git folder too), `info`, `packed-refs`,
  `HEAD`, `index` (main's), `shallow`, `refs/heads/main`, `refs/tags`, `refs/replace`,
  `logs/refs/heads/main` (main's log, where
  `logs/refs/heads` stands: the move-blocking rules refuse the creation of each folder above a
  denied path, so a worker could not make its own branch's log, and a log is a record that git
  never runs), `objects/info/alternates` and `objects/info/http-alternates` (not `objects/info` whole: git's
  own maintenance writes `packs` there), and each registration under `worktrees/` but the
  worker's own, as it stands when the document is compiled (a link there whose target is the
  worker's git folder or worktree, above one or inside one, as itself alone); and in
  `git_dir`, `config`,
  `config.worktree`, `commondir`, `gitdir`, `hooks` (a worktree's live hooks folder where the
  worktree's configuration points `core.hooksPath` there) and `locked`. `HEAD` and `ORIG_HEAD`
  of `git_dir` stay writable (`git switch -c`, a detached commit and `git reset` write them),
  and so does a new registration under `worktrees/`, which a list of paths cannot deny without
  denying the worker's own. A denied path that is a link is denied as itself and as its target;
- `sandbox.filesystem.denyRead` (row qa4-terminal-challenge-hardening): the one-time code
  records, `<state folder>/code-records` (`CODE_RECORDS`), so a worker can neither read a
  record (its hash gives a six-character code back in minutes) nor write one; the state
  folder's `denyWrite` already covers the writes;
- `permissions.deny`: the seven session guard rules' replacements (design/57 section 5.2),
  then one `Edit(//<path>)` rule for each denied path, since the file tools run outside the
  sandbox, then `Read(//<path>)` and `Read(//<path>/**)` for each path denied reads. An `Edit` rule covers every built-in tool that edits files; a `Write(...)` rule is
  never matched, so none is written.

The pattern grammar is the session guard's: lines stripped, blank lines and `#` comments
skipped, a leading `./` dropped, a line that starts with `/` or `~` or holds a `..` part matches
nothing, no basename matching, `*`, `?` and brackets within one part, a part that is exactly
`**` spans any number of parts (zero included), case folded. A pattern, or a path the document
would hold, carrying `"`, `\\` or a control character raises `SettingsError` (fail closed), and
so does a gated path, the worktree root, the git directories or the state folder holding `*`,
`?` or `[`, which the sandbox would read as a glob, or starting with `~`. A tracked path the document does not name
is checked only for its form (relative, no `./`, `..` or trailing `/`), never for its spelling. Each path the document carries is checked as given and on its
real path, in `_real`, so a link cannot carry one of them in.

Standard library only; Python 3.9.
"""

import fnmatch
import os
from typing import NamedTuple


class SettingsError(ValueError):
    """The document cannot carry its inputs safely; nothing is produced (fail closed)."""


class Compiled(NamedTuple):
    settings: dict
    git_config: tuple


_REF = "the settings reference, sandbox settings"
_PERM = "the permissions page, read and edit rules"

# Every key the document holds: (its path, its value, where its spelling and value come from).
# A value of None is filled by compile().
KEYS = (
    (("sandbox", "enabled"), True, "design/57 section 5.1 item 2; " + _REF),
    (("sandbox", "failIfUnavailable"), True, "design/57 section 5.1 item 2; " + _REF),
    (("sandbox", "allowUnsandboxedCommands"), False,
     "design/57 section 5.1 item 2; " + _REF + " (nested under sandbox)"),
    (("sandbox", "filesystem", "denyWrite"), None,
     "hq ADR 136; " + _REF + " (a path list takes /abs)"),
    (("permissions", "deny"), None,
     "design/57 section 5.2; hq ADR 136; " + _PERM + " (a rule takes //abs)"),
    (("sandbox", "filesystem", "denyRead"), None,
     "hq ADR 136; row qa4-terminal-challenge-hardening; " + _REF + " (a path list takes /abs)"),
)
DENY_WRITE = KEYS[3][0]
PERMISSIONS_DENY = KEYS[4][0]
DENY_READ = KEYS[5][0]
# the one-time code records' folder under the state folder
CODE_RECORDS = "code-records"

# The seven rules of the session guard (`lineguard.RULES`, in its order) and the Bash deny
# rules that replace each one, verbatim from design/57 section 5.2. `reply` has none: its
# replacement is the terminal-device check in the reply verbs.
LINEGUARD_DENY = (
    ("rm", ("Bash(rm -rf /*)", "Bash(rm -rf ~*)")),
    ("init", ("Bash(git init*)",)),
    ("identity", ("Bash(git config *user.*)",)),
    ("sweep", ("Bash(git add -A*)", "Bash(git add -u*)", "Bash(git add --all*)",
               "Bash(git commit -a*)", "Bash(git commit --all*)")),
    ("push", ("Bash(git push*)",)),
    ("issue", ("Bash(gh issue *)", "Bash(gh pr *)")),
    ("reply", ()),
)

# design/57 section 5.2 rule 5: each remote's push URL is one no transport takes.
PUSHURL_KEY = "remote.%s.pushurl"
PUSHURL_VALUE = "agentik-denies-push"
MAINTENANCE_CONFIG = (("maintenance.auto", "false"), ("gc.auto", "0"))

LIST_REL = ".claude/edit-gates"
# The worktree's git entry: a pointer file in a linked worktree, a folder in a checkout. A
# worker that rewrote it could point the worktree at a git folder of its own making, whose
# configuration runs in the next unsandboxed git call there.
GIT_ENTRY = ".git"
# hq ADR 157: git control entries denied in the common directory and the worktree's own git
# directory while leaving objects, the worktree's own index and the worker's branch ref
# writable.
COMMON_GIT_ENTRIES = (
    "hooks", "config", "config.worktree", "commondir", "info", "packed-refs", "HEAD", "index",
    "shallow", "refs/heads/main", "refs/tags", "refs/replace", "objects/info/alternates",
    "objects/info/http-alternates",
)
MAIN_LOG = "logs/refs/heads/main"
WORKTREE_GIT_ENTRIES = ("config", "config.worktree", "commondir", "gitdir", "hooks", "locked")
# The common directory's folder of worktree registrations; each one but the worker's own is
# denied whole.
REGISTRATIONS = "worktrees"
_GLOB = frozenset("*?[")
_FORBIDDEN = frozenset('"\\') | frozenset(chr(c) for c in range(32)) | {"\x7f"}


def _check(text, what):
    bad = _FORBIDDEN & set(text)
    if bad:
        raise SettingsError("%s %r holds a character the settings cannot carry: %r"
                            % (what, text, sorted(bad)))


def _relative(s):
    """A pattern line as it matches, or None for one that matches nothing."""
    while s.startswith("./"):
        s = s[2:]
    if not s or s.startswith("/") or s.startswith("~") or ".." in s.split("/"):
        return None
    return s.rstrip("/") or None


def _plain(f):
    """A tracked path as git lists it: relative, no `./` prefix, no `..` part, no trailing `/`.
    Its spelling is checked only where the document names it (`_refuse`)."""
    return bool(f) and not f.startswith(("/", "./")) and not f.endswith("/") \
        and ".." not in f.split("/")


def _is_glob(p):
    return bool(_GLOB & set(p))


def _match(rel, pat):
    """The session guard's matcher, case folded."""
    rel, pat = rel.casefold(), pat.casefold()
    if rel == pat:
        return True
    if not _is_glob(pat):
        return False
    name, parts = rel.split("/"), pat.split("/")
    memo = {}

    def at(i, j):
        if (i, j) not in memo:
            if j == len(parts):
                r = i == len(name)
            elif parts[j] == "**":
                r = any(at(k, j + 1) for k in range(i, len(name) + 1))
            else:
                r = i < len(name) and fnmatch.fnmatchcase(name[i], parts[j]) and at(i + 1, j + 1)
            memo[(i, j)] = r
        return memo[(i, j)]
    return at(0, 0)


def _is_list(rel):
    f = rel.casefold()
    return f == LIST_REL or f.endswith("/" + LIST_REL)


def _is_feature(rel):
    parts = rel.casefold().split("/")
    return len(parts) >= 2 and parts[-2] == "features" and fnmatch.fnmatchcase(parts[-1], "*.feature")


def _refuse(path, what):
    """A path that holds a character the settings cannot carry, a glob one, or a leading `~`
    fails closed."""
    _check(path, what)
    if _is_glob(path):
        raise SettingsError("%s %r would read as a glob in the settings" % (what, path))
    if path.startswith("~"):
        raise SettingsError("%s %r would read as a home path in the settings" % (what, path))


def _real(path, what):
    """The real path of an absolute path; the path as given and its real path each pass
    `_refuse`, so a refusal names the path that holds the character."""
    _refuse(path, what)
    if not os.path.isabs(path):
        raise SettingsError("%s %r is not an absolute path" % (what, path))
    real = os.path.realpath(path)
    _refuse(real, what)
    return real


def _place(doc, path, value):
    for k in path[:-1]:
        doc = doc.setdefault(k, {})
    doc[path[-1]] = value


def _active(patterns):
    out = []
    for line in patterns:
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        _check(s, "pattern")
        rel = _relative(s)
        if rel is not None:
            out.append(rel)
    return out


def _deny_paths(root, rels):
    """Each gated path as its node (the folder above resolved) and, for a link, its target."""
    out = set()
    for rel in rels:
        _refuse(rel, "path")
        head, tail = os.path.split(root + "/" + rel)
        # The folder above resolved, then the path's own target: both through `_real`; the
        # node joins two checked strings, so it needs no check of its own.
        out.add(os.path.join(_real(head, "path"), tail))
        out.add(_real(root + "/" + rel, "path"))
    return out


def _other_registrations(common, gdir, root):
    """The paths to deny under `<common>/worktrees`, the worker's own registration left out: a
    name whose real path is `gdir` or `root`, a folder above one or a path inside one, as
    itself alone; any other whole. None where the folder is absent; a folder that cannot be
    listed, or a name the settings cannot carry, fails closed."""
    folder = os.path.join(common, REGISTRATIONS)
    try:
        names = os.listdir(folder)
    except (FileNotFoundError, NotADirectoryError):
        return set()
    except OSError as exc:
        raise SettingsError("the registrations in %r cannot be listed: %s" % (folder, exc))
    out = set()
    for n in names:
        path = os.path.join(folder, n)
        _refuse(path, "the registration")
        real = os.path.realpath(path)
        if real == gdir:
            continue
        if any(os.path.commonpath([real, own]) in (real, own) for own in (gdir, root)):
            out.add(os.path.join(_real(folder, "the registrations"), n))
        else:
            out |= _deny_paths(common, [REGISTRATIONS + "/" + n])
    return out


def compile(worktree, *, patterns, files, state_dir, git_dir, git_common_dir,
            remotes=("origin",)):
    """The worker's settings document and push block; see the module's text."""
    root = _real(worktree, "worktree")
    state = _real(state_dir, "state_dir")
    gdir = _real(git_dir, "git_dir")
    common = _real(git_common_dir, "git_common_dir")
    active = _active(patterns)
    gated = {LIST_REL, GIT_ENTRY}
    for f in files:
        if not _plain(f):
            raise SettingsError("tracked path %r is not a plain relative path" % (f,))
        if _is_list(f) or _is_feature(f) or any(_match(f, p) for p in active):
            gated.add(f)
    gated.update(p for p in active if not _is_glob(p))
    deny_write = sorted(
        _deny_paths(root, gated)
        | _deny_paths(common, COMMON_GIT_ENTRIES)
        | _deny_paths(common, [MAIN_LOG] if os.path.isdir(
            os.path.join(common, os.path.dirname(MAIN_LOG))) else [])
        | _other_registrations(common, gdir, root)
        | _deny_paths(gdir, WORKTREE_GIT_ENTRIES)
        | {state}
    )

    settings = {}
    for path, value, _source in KEYS:
        if value is not None:
            _place(settings, path, value)
    _place(settings, DENY_WRITE, deny_write)
    deny_read = [os.path.join(state, CODE_RECORDS)]
    _place(settings, DENY_READ, deny_read)
    bash = [r for _rule, rules in LINEGUARD_DENY for r in rules]
    reads = [r for p in deny_read for r in ("Read(/%s)" % p, "Read(/%s/**)" % p)]
    _place(settings, PERMISSIONS_DENY, bash + ["Edit(/%s)" % p for p in deny_write] + reads)
    return Compiled(settings, _push_block(remotes) + MAINTENANCE_CONFIG)


def _push_block(remotes):
    """(key, value) for each remote, sorted by name, no duplicates; a bad name fails closed."""
    names = set()
    for name in remotes:
        _check(name, "remote")
        if not name or any(c.isspace() for c in name):
            raise SettingsError("remote name %r is empty or holds white space" % (name,))
        names.add(name)
    return tuple((PUSHURL_KEY % n, PUSHURL_VALUE) for n in sorted(names))
