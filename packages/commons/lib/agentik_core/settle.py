#!/usr/bin/python3
"""agentik_core.settle: the screen a landing runs over `main..<branch>` before it merges.

    /usr/bin/python3 -I -m agentik_core.settle <repo> <branch> [--main NAME] [--base COMMIT]

hq ADR 136 and design/57 section 7.2 Step 2: the files `main..<branch>` changes are screened
against patterns(refs/heads/main's lists) and patterns(<branch>'s lists), every
`.claude/edit-gates` at any depth, after an in-tree realpath through each tree's symbolic links
and with case folding as APFS applies it; the branch is refused where it changes a matching file,
drops a pattern of main, holds two names equal after folding, one path twice in a tree (git
fsck's duplicateEntries), a nested `.git`, a changed `.gitmodules` at any depth, a symbolic link at or above a gated path or out of the
repository, a gitlink, or an attribute that changes what a file holds, how a review's diff shows
it or how a merge writes it. Links, duplicate paths and Git directory layouts are checked in the
tip, each commit of the range and the tree the merge with main would make (`git merge-tree
--write-tree`, every directory rename made up to `RENAME_LIMIT` = 8192), whose paths that differ
from main's are screened against the patterns as the range's are; an unbounded rename limit is
quadratic O(N^2) memory and CPU in git's rename matrix (a denial of service on the gate), and
because `merge-tree` reports a skipped rename pass by nothing, settle counts deleted x added
entries (less exact one-to-one pairs) from `--no-renames` raw diffs on each side first and
refuses `rename-limit` without running `merge-tree` when either side exceeds 8192^2. Every entry
git counts is counted, gitlinks included, whatever a `.gitmodules` or config marks ignored (the
raw diffs pass `--ignore-submodules=none`); a gitlink is never an exact pair, nor a type-changed
entry part of one, so the count is an upper bound of git's; where the count cannot be known
settle refuses before `merge-tree` runs: two or more merge bases (git merges from a virtual base
settle does not count) are refused `merge-base`, and a raw-diff status outside A, D, M and T
`rename-limit`. A merge git cannot make is refused. A changed build recipe
(design/57 section 5.1 item 3) is reported in Verdict.build_triggers and one
`settle: build-trigger: <path>` line each; it refuses nothing.

`--base`, a full commit id, is read in place of refs/heads/<main> (a landing passes the commit
it read as main, so the screen is of the exact commits it merges). Exit 0: accepted, with
`settle: tree <id>`, the tree screened (the tip's where main is an ancestor of the tip, the
merge's otherwise; a landing commits only where its merge's tree is that one). Exit 1: refused, one `settle: refused: <reason>: <path>: <detail>` line a
finding on stdout. Exit 2: an error (usage, a ref that is not there, a git call that failed);
fail-closed, the landing does not go on. Nothing is ever written: every git call is a read, run
with --no-optional-locks so not even the index is refreshed, and the merge's objects go to a
temporary object folder (the repository's as its alternate), removed after the run. There is
no flag that authorises a path: a landing passes `authorised` to screen() from its own
approvals (design/59 section 3.3).
"""

import fnmatch
import os
import posixpath
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass
from itertools import chain
from typing import Optional, Tuple

LIST = ".claude/edit-gates"
EXIT_OK, EXIT_REFUSED, EXIT_ERROR = 0, 1, 2
GITLINK, SYMLINK, TREE = "160000", "120000", "040000"
FILE_MODES = ("100644", "100755")
ABSENT = "000000"


def _pair_kind(mode):
    """The kind an exact rename pair must share: a regular file (either mode) or a symbolic
    link; None for a gitlink or any other mode, which is never an exact pair."""
    if mode in FILE_MODES:
        return "file"
    return "link" if mode == SYMLINK else None

# The variables hq ADR 136 and design/57 name. scrubbed_env() removes every GIT_* variable, a
# superset of these: the named list is kept for the record and for the tests.
NAMED_OVERRIDES = (
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_REPLACE_REF_BASE", "GIT_SHALLOW_FILE",
    "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_ATTR_SOURCE", "GIT_CONFIG", "GIT_CONFIG_PARAMETERS",
    "GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0",
)
# Every git call: the fsmonitor, hooks, replacement refs, optional locks, the attributes file
# and the commit-graph file (which a repository can forge) all off. It opens with the landing's
# own pair (agentik_runner.land GIT_SAFE), since a landing runs settle and every git process a
# landing starts opens with that pair.
GIT_ARGS = ("-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
            "--no-replace-objects", "--no-optional-locks",
            "-c", "core.attributesFile=/dev/null",
            "-c", "core.commitGraph=false", "-c", "core.quotePath=false")
# The merge with main (hq ADR 136): renames on, bounded at 8,192 on merge-tree's own command
# line so git's O(N^2) rename matrix cannot exhaust memory or CPU on the gate; a merge whose
# deleted x added paths (less exact pairs) exceed RENAME_LIMIT^2 on either side fails closed
# as `rename-limit` before merge-tree runs.
RENAME_LIMIT = 8192


def merge_config(limit=None):
    n = RENAME_LIMIT if limit is None else limit
    return ("-c", "merge.directoryRenames=true", "-c", "merge.renames=true",
            "-c", "merge.renameLimit=%d" % n, "-c", "diff.renameLimit=%d" % n)

# Attributes that change what a file holds on disk, how a review's diff shows it, or how a merge
# writes it; and those refused on a list file alone.
ATTR_ANY = ("working-tree-encoding", "filter", "diff")
ATTR_MERGE_BUILTIN = ("text", "binary", "union")
ATTR_ON_LIST = ("ident", "eol", "text", "crlf")   # crlf: git's older spelling of text/eol
ATTRS = ATTR_ANY + ("merge",) + ATTR_ON_LIST

# The structural set at any depth: instruction files, ledgers, spec stores, feature files, git's
# own control files and anything under a `.claude` folder; and the root's generator files.
STRUCTURAL_NAMES = ("claude.md", "agents.md", "decisions.md", "spec.md", ".gitattributes",
                    ".gitmodules", ".gitignore")
STRUCTURAL_LOGS = ("decisions", "spec")
STRUCTURAL_ROOT = ("scripts/root-gates", "scripts/root-hygiene", "scripts/importlock.py",
                   "components.tsv", "makefile", "gnumakefile")
# Build recipes (design/57 section 5.1 item 3), at any depth, folded: a change to one is
# reported, so a caller can hold the check outside a sandbox until a person approves the tree.
RECIPE_NAMES = ("makefile", "gnumakefile")
RECIPE_FOLDERS = ("scripts", ".claude")
# Code points HFS+ ignores in a name, and git's own core.protectHFS list: `.g‌it` is `.git`.
HFS_IGNORABLE = dict.fromkeys(map(ord, "‌‍‎‏‪‫‬‭"
                                       "‮⁪⁫⁬⁭⁮⁯﻿"))
GLOB = set("*?[")
MAX_LINK_HOPS = 40


@dataclass(frozen=True)
class Refusal:
    reason: str
    path: str
    detail: str


@dataclass(frozen=True)
class Verdict:
    """code: EXIT_OK, EXIT_REFUSED or EXIT_ERROR; error is set on EXIT_ERROR alone.
    build_triggers: the changed build-recipe paths, sorted; the code ignores them."""
    code: int
    refusals: Tuple[Refusal, ...]
    error: Optional[str]
    stats: dict
    build_triggers: Tuple[str, ...] = ()
    # R1 (s2-live-wiring-settle-landing): the id of the tree settle screened, the tip's where
    # main is an ancestor of the tip and the one `merge_tree` wrote otherwise; None on a refusal
    # or an error. A landing commits only where its merge's tree equals it.
    tree: Optional[str] = None


class GitError(Exception):
    pass


def fold(s):
    """A name as a case-folding, normalization-insensitive volume (APFS) compares it.
    str.casefold() folds more than APFS does (`ß` to `ss`): the screen errs toward refusing."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFD", s).casefold())


GIT_LAYOUT_NAMES = frozenset(("head", "objects", "refs", "commondir"))


def has_git_layout(names):
    """Does this set of folded immediate child names describe a Git directory?"""
    return "head" in names and ({"objects", "refs"} <= names or "commondir" in names)


def git_directories(paths):
    """Git directories in one snapshot of relative paths, including implicit folders.
    Keep the first spelling in lexical order of each HEAD's parent for diagnostics."""
    def candidates():
        # Only HEAD paths compete to supply a spelling. Order them once so a
        # shared prefix is never compared again at each HEAD along that prefix.
        head_paths = []
        for path in paths:
            parts = fold(path).rstrip("/").split("/")
            if "head" in parts:
                head_paths.append((path, parts))
            elif not GIT_LAYOUT_NAMES.isdisjoint(parts):
                yield path, parts
        head_paths.sort(key=lambda item: item[0])
        yield from head_paths

    # Intern folded parent paths by component without copying each prefix.
    nodes, children, heads = {}, {}, {}
    for path, parts in candidates():
        parent = 0
        for depth, name in enumerate(parts):
            if name in GIT_LAYOUT_NAMES:
                children.setdefault(parent, set()).add(name)
                if name == "head":
                    heads.setdefault(parent, (path, depth))
            if depth + 1 < len(parts):
                parent = nodes.setdefault((parent, name), len(nodes) + 1)
    return sorted("/".join(path.split("/", depth)[:depth]) or "."
                  for key, (path, depth) in heads.items() if has_git_layout(children[key]))


def git_fold(component):
    return fold(component.translate(HFS_IGNORABLE)).rstrip(". ")


GIT_DIR_NAMES = (".git", "git~1")              # git~1: the NTFS short name git refuses too
GITMODULES_NAMES = (".gitmodules", "gitmod~1")


def git_control_path(path):
    """The reason a `/`-separated path below the top is git's own, at any depth, or None: one
    predicate for settle and agentik_core.content_fence (row s3-content-external-postures-3,
    R10). `nested-git` where a part is `.git` as git compares it on a case-folding volume
    (git_fold: case folded, NFC, HFS-ignorable code points and trailing dots and spaces dropped),
    so a git directory, a `gitdir:` file or a symbolic link named `.git`; `gitmodules` where the
    last part is `.gitmodules` so compared. A gitlink is a mode, GITLINK, not a path."""
    parts = path.split("/")
    if any(git_fold(p) in GIT_DIR_NAMES for p in parts):
        return "nested-git"
    if git_fold(parts[-1]) in GITMODULES_NAMES:
        return "gitmodules"
    return None


# Brief 4 of row s3-content-external-postures-3 (F1, R12): git names a configuration hook
# (`hook.<n>.command`, git 2.54) and a filter driver (`filter.<n>.clean`, `.smudge`, `.process`)
# by name, and no one setting turns every one off; `core.hooksPath` stops neither. So each git
# call of settle and of the content fence's screen passes, for every name one config read (with
# includes) lists, `hook.<n>.enabled=false` and the driver's programs blanked, `required` off.
PROGRAM_NAMES_ARGS = ("config", "--includes", "-z", "--name-only", "--get-regexp",
                      r"^(hook|filter)\.")


def config_names(out):
    """The keys `git config -z --name-only` printed (bytes), one per NUL."""
    return [k for k in _decode(out).split("\0") if k.strip("\n")]


def programs_off(names):
    """The `-c` pairs that turn off each hook and filter driver `names` (keys `hook.<n>.<var>`,
    `filter.<n>.<var>`) holds: `hook.<n>.enabled=false`; `filter.<n>.clean=`, `.smudge=` and
    `.process=` blank and `.required=false`. A name `-c` would split (one holding `=`) or one
    holding a newline raises ValueError, so a caller fails closed."""
    hooks, filters = [], []
    for key in names:
        section, dot, rest = key.partition(".")
        name, dot2, _var = rest.rpartition(".")
        if not dot or not dot2 or not name:
            continue
        if "=" in name or "\n" in name or "\0" in name:
            raise ValueError("a configured %s name git -c cannot carry: %r" % (section, name))
        kind = section.lower()
        if kind == "hook" and name not in hooks:
            hooks.append(name)
        elif kind == "filter" and name not in filters:
            filters.append(name)
    out = []
    for name in hooks:
        out += ["-c", "hook.%s.enabled=false" % name]
    for name in filters:
        for var, value in (("clean", ""), ("smudge", ""), ("process", ""), ("required", "false")):
            out += ["-c", "filter.%s.%s=%s" % (name, var, value)]
    return out


def scrubbed_env(base=None):
    """Every GIT_* variable removed (the named overrides, every GIT_CONFIG_*, GIT_ATTR_SOURCE and
    the rest), then the system and global configuration switched off and replacement off."""
    env = {k: v for k, v in (os.environ if base is None else base).items()
           if not k.startswith("GIT_")}
    env.update({
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_ATTR_NOSYSTEM": "1",
        "GIT_NO_REPLACE_OBJECTS": "1",
        # --no-replace-objects does not switch off $GIT_DIR/info/grafts, which can make the
        # branch an ancestor of main and so empty the range; this does
        "GIT_GRAFT_FILE": "/dev/null",
        # which prints git's graft advice on every read; from 2.46 on this quiets it
        # (s2-gate-graft-advice R9)
        "GIT_ADVICE": "0",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_TERMINAL_PROMPT": "0",
        "LC_ALL": "C",
    })
    return env


def identity_env(name, email, base=None):
    """A commit made under scrubbed_env() takes its identity from these four variables and runs
    with COMMIT_CONFIG, so git never derives one from the account and the hostname. settle itself
    never commits; a caller that does uses this."""
    if not name or not email:
        raise ValueError("an explicit author and committer name and email are required")
    env = scrubbed_env(base)
    env.update({"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email,
                "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email})
    return env


COMMIT_CONFIG = ("-c", "user.useConfigOnly=true")


def run_git(repo, args, env, stdin=None, ok=(0,), attr_source=None, trace=None, config=()):
    """(exit code, stdout) of one git read in `repo`, under an environment scrubbed_env() made.
    attr_source sets GIT_ATTR_SOURCE for this call alone (the empty tree for listings and diffs,
    key R3.2); config is `-c` pairs for this call alone, before `-C`. A code outside `ok` (any
    code where `ok` is None), or git not starting, raises GitError."""
    argv = ["git"] + list(GIT_ARGS) + list(config) + ["-C", repo] + list(args)
    if trace is not None:
        trace.append((argv, attr_source))
    call_env = env if attr_source is None else dict(env, GIT_ATTR_SOURCE=attr_source)
    try:
        out = subprocess.run(argv, input=stdin, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, env=call_env, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GitError("git %s: %s" % (args[0], exc))
    if ok is not None and out.returncode not in ok:
        raise GitError("git %s exited %d: %s" % (" ".join(args[:3]), out.returncode,
                                                 _reason(out.stderr).strip()[:300]))
    return out.returncode, out.stdout


def _decode(b):
    return b.decode("utf-8", "surrogateescape")


def _reason(err):
    """git's stderr less its advice, the lines that open `hint:`, before any cut: a git older
    than 2.46 prints the graft advice under scrubbed_env() (s2-gate-graft-advice R9). Where
    nothing else is left, the stderr as it came."""
    text = _decode(err)
    return "".join(ln for ln in text.splitlines(True) if not ln.startswith("hint:")).strip() \
        or text


# ---- the pattern grammar (the session gate's) -------------------------------------------------

def parse_list(text):
    """A list's patterns: one a line, `#` comments, a leading `./` dropped; a line starting `/` or
    `~` or holding a `..` part matches nothing and is dropped, as the session gate reads it."""
    out = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        while line.startswith("./"):
            line = line[2:]
        line = line.rstrip("/")
        if not line or line.startswith(("/", "~")) or ".." in line.split("/"):
            continue
        out.append(fold(line))
    return out


def _segments(name, pat):
    memo = {}

    def at(i, j):
        if (i, j) not in memo:
            if j == len(pat):
                r = i == len(name)
            elif pat[j] == "**":
                r = any(at(k, j + 1) for k in range(i, len(name) + 1))
            else:
                r = i < len(name) and fnmatch.fnmatchcase(name[i], pat[j]) and at(i + 1, j + 1)
            memo[(i, j)] = r
        return memo[(i, j)]
    return at(0, 0)


def matches(path_f, pat_f):
    """Both folded. `*`, `?` and a bracket stay in one part, `**` alone is any depth, a line
    with no glob is one path."""
    return path_f == pat_f or (bool(GLOB & set(pat_f))
                               and _segments(path_f.split("/"), pat_f.split("/")))


def gated_by(path, patterns):
    """The pattern that names the path or a folder above it, or None."""
    parts = fold(path).split("/")
    for k in range(len(parts), 0, -1):
        cand = "/".join(parts[:k])
        for p in patterns:
            if matches(cand, p):
                return p
    return None


def pattern_below(folder, patterns):
    """The pattern that can match a path strictly inside the folder, or None."""
    f = fold(folder).split("/")
    for p in patterns:
        pp = p.split("/")
        memo = {}

        def below(i, j):
            if (i, j) not in memo:
                if i == len(f):
                    r = j < len(pp)
                elif j == len(pp):
                    r = False
                elif pp[j] == "**":
                    r = below(i, j + 1) or below(i + 1, j)
                else:
                    r = fnmatch.fnmatchcase(f[i], pp[j]) and below(i + 1, j + 1)
                memo[(i, j)] = r
            return memo[(i, j)]
        if below(0, 0):
            return p
    return None


def structural(path):
    f = fold(path)
    parts = f.split("/")
    base = parts[-1]
    return (base in STRUCTURAL_NAMES or base.endswith(".feature") or ".claude" in parts
            or f in STRUCTURAL_ROOT
            or (base == "log.jsonl" and len(parts) > 1 and parts[-2] in STRUCTURAL_LOGS))


def is_list_path(path):
    parts = fold(path).split("/")
    return parts[-2:] == [".claude", "edit-gates"]


def build_trigger(path):
    """A build recipe at any depth: a makefile make reads, a path under a `scripts` or `.claude`
    folder, or a `.git*` file."""
    parts = fold(path).split("/")
    return (parts[-1] in RECIPE_NAMES or parts[-1].startswith(".git")
            or any(p in RECIPE_FOLDERS for p in parts[:-1]))


def list_prefix(path):
    """The folded folder a list's patterns are read under, with a trailing `/`, its glob
    characters escaped so a folder name never acts as a pattern; "" for the root's list."""
    folder = "/".join(fold(path).split("/")[:-2])
    if not folder:
        return ""
    return "".join("[%s]" % c if c in GLOB else c for c in folder) + "/"


# ---- the screen -------------------------------------------------------------------------------

class Settle:
    def __init__(self, repo, branch, main="main", authorised=(), env=None, trace=None,
                 base=None):
        self.repo = os.path.realpath(repo)
        self.branch = branch
        self.main_name = main
        self.base = base      # R2: a full commit id read in place of refs/heads/<main>
        self.screened = None  # R1: the tree screened, once the run has one
        self.authorised = {fold(a.strip("/")) for a in authorised}
        self.env = scrubbed_env(env)
        self.trace = trace          # a list the tests read: every git argv run, with its source
        self.refusals = []
        self._refused = set()
        self.build_triggers = []
        self._blobs = {}
        self._folded = {}
        self._trees = {}
        self._layout_dirs = {}  # explicit tree entries, including empty directories
        self.duplicates = {}  # tree-ish -> the paths its tree lists twice (R1, second row)
        self.range = []       # every commit of the range, newest first
        self.merge_conflicted = False   # the merge with main exited 1 (R6, second row)
        self.empty = None
        self.stats = {}
        self._programs_off = None

    # -- git

    def git(self, *args, stdin=None, ok=(0,), listing=False):
        return run_git(self.repo, args, self.env, stdin=stdin, ok=ok, trace=self.trace,
                       attr_source=self.empty if listing else None,
                       config=self.programs_off())[1]

    def programs_off(self):
        """The `-c` pairs PROGRAM_NAMES_ARGS's one read gives (brief 4, F1); a name `-c` cannot
        carry raises GitError."""
        if self._programs_off is None:
            _code, out = run_git(self.repo, PROGRAM_NAMES_ARGS, self.env, ok=(0, 1),
                                 trace=self.trace)
            try:
                self._programs_off = tuple(programs_off(config_names(out)))
            except ValueError as exc:
                raise GitError(str(exc))
        return self._programs_off

    def resolve(self, ref):
        oid = self.git("rev-parse", "--verify", "--quiet", "--end-of-options",
                       ref + "^{commit}", ok=(0, 1)).strip()
        if not oid:
            raise GitError("no commit at %s" % ref)
        return _decode(oid)

    def branch_ref(self):
        """The tip as git is to read it. A full commit id (40 or 64 lower-case hex digits) is
        that commit itself, checked before any name: a branch `refs/heads/<id>` never stands in
        for the commit a landing merges (review 1, B1). Then a `refs/` name, then a branch."""
        b = self.branch
        if len(b) in (40, 64) and all(c in "0123456789abcdef" for c in b):
            if self.resolve(b) != b:
                raise GitError("tip %s is no commit" % b)
            return b
        if b.startswith("refs/"):
            return b
        heads = "refs/heads/" + b
        if self._ref_exists(heads):
            return heads
        raise GitError("no branch refs/heads/%s" % b)

    def main_commit(self):
        """R2: refs/heads/<main>'s commit, or `base` where one is given: a full commit id (40
        or 64 lower-case hex digits) naming a commit itself, never a name, a prefix, a tag or a
        tree; anything else is an error (fail closed)."""
        if self.base is None:
            return self.resolve("refs/heads/" + self.main_name)
        b = self.base
        if not (isinstance(b, str) and len(b) in (40, 64)
                and all(c in "0123456789abcdef" for c in b)):
            raise GitError("base %r is no full commit id" % (b,))
        if self.resolve(b) != b:
            raise GitError("base %s is no commit" % b)
        return b

    def _ref_exists(self, ref):
        try:
            self.resolve(ref)
            return True
        except GitError:
            return False

    def tree(self, commit):
        """path -> (mode, oid) for every non-tree entry of the commit's tree. R1 (second row):
        the listing holds the tree entries too (-t), and every path it lists more than once, or
        that is a file, link or gitlink entry and also a folder of another entry, is kept in
        self.duplicates[commit]: git's own duplicateEntries, which no checkout or merge checks."""
        out = self.git("ls-tree", "-r", "-t", "-z", "--full-tree", commit, listing=True)
        entries, seen, dups = {}, set(), set()
        layout_dirs = []
        for rec in out.split(b"\0"):
            if not rec:
                continue
            meta, _, raw = rec.partition(b"\t")
            mode, _typ, oid = meta.split(b" ")
            path = _decode(raw)
            if path in seen:
                dups.add(path)
            seen.add(path)
            if mode.decode() != TREE:
                entries[path] = (mode.decode(), oid.decode())
            elif fold(path.rpartition("/")[2]) in GIT_LAYOUT_NAMES:
                layout_dirs.append(path)
        for path in entries:
            parts = path.split("/")
            dups.update(p for p in ("/".join(parts[:k]) for k in range(1, len(parts)))
                        if p in entries)
        self.duplicates[commit] = sorted(dups)
        self._layout_dirs[commit] = layout_dirs
        return entries

    def tree_of(self, commit):
        if commit not in self._trees:
            self._trees[commit] = self.tree(commit)
        return self._trees[commit]

    def blob(self, oid, mode):
        """A blob's bytes; never called for a gitlink."""
        if mode == GITLINK:
            raise AssertionError("settle never reads a gitlink's object")
        if oid not in self._blobs:
            self._blobs[oid] = self.git("cat-file", "blob", oid)
        return self._blobs[oid]

    def raw_diff_entries(self, a, b):
        """path -> (src mode, dst mode, src oid, dst oid, status) from `--no-renames`. With
        `--ignore-submodules=none`, no `ignore` value of `.gitmodules` (in the tree, the index
        or the checkout), no `submodule.<name>.ignore` and no `diff.ignoreSubmodules` hides a
        gitlink from the rename count or the gitlink screen; git's merge reads none of them."""
        out = self.git("diff-tree", "-r", "-z", "--no-renames", "--no-ext-diff",
                       "--no-textconv", "--ignore-submodules=none", "--raw", a, b,
                       listing=True)
        toks = out.split(b"\0")
        res, i = {}, 0
        while i < len(toks) - 1:
            meta = toks[i]
            if not meta.startswith(b":"):
                i += 1
                continue
            src, dst, soid, doid, status = meta[1:].decode().split(" ")
            res[_decode(toks[i + 1])] = (src, dst, soid, doid, status)
            i += 2
        return res

    def raw_diff(self, a, b):
        """path -> (src mode, dst mode, dst oid, status) between two tree-ishes."""
        return {p: (src, dst, doid, st)
                for p, (src, dst, _soid, doid, st) in self.raw_diff_entries(a, b).items()}

    def refuse(self, reason, path, detail=""):
        item = (reason, path, detail)
        if item not in self._refused:
            self._refused.add(item)
            self.refusals.append(item)

    # -- the run

    def run(self):
        env, self.quarantine = self.env, None
        try:
            return self._run()
        finally:
            self.env = env
            if self.quarantine:
                shutil.rmtree(self.quarantine, ignore_errors=True)

    def _run(self):
        started = time.monotonic()
        self.empty = _decode(self.git("hash-object", "-t", "tree", "--stdin", stdin=b"").strip())
        main = self.main_commit()
        tip = self.resolve(self.branch_ref())
        mb = _decode(self.git("merge-base", main, tip, ok=(0, 1)).strip()) or self.empty
        lines = _decode(self.git("rev-list", "--parents", "--end-of-options", tip,
                                 "^" + main)).splitlines()
        commits = [ln.split() for ln in lines if ln.strip()]

        changed = {}          # path -> set of (dst mode, dst oid) seen in the range
        for c, *parents in commits:
            diffs = [self.raw_diff(p, c) for p in parents] or [self.raw_diff(self.empty, c)]
            keys = set(diffs[0]).intersection(*diffs[1:]) if len(diffs) > 1 else set(diffs[0])
            for k in keys:
                _s, dst, doid, _st = diffs[0][k]
                changed.setdefault(k, set()).add((dst, doid))
        mb_tip = self.raw_diff_entries(mb, tip)
        for k, (_s, dst, _soid, doid, _st) in mb_tip.items():
            changed.setdefault(k, set()).add((dst, doid))

        main_t, tip_t = self.tree(main), self.tree(tip)
        self._trees.update({main: main_t, tip: tip_t})
        self.tip = tip
        self.range = [c[0] for c in commits]
        self.stats = {"commits": len(commits), "changed": len(changed), "tip_paths": len(tip_t)}
        self.build_triggers = sorted(p for p in changed if build_trigger(p))
        # R2 (second row): with main an ancestor of the tip the merge's tree is the tip's.
        # H1 R2: before merge-tree, fail closed when either side exceeds RENAME_LIMIT^2.
        merge = None
        if mb != main and self.within_rename_limit(mb, main, mb_tip):
            merge = self.merge_tree(main, tip)
        # R1 (s2-live-wiring-settle-landing): the tree every screen below reads as the merge's.
        if mb == main:
            self.screened = _decode(self.git("rev-parse", "--verify", "--end-of-options",
                                             tip + "^{tree}").strip())
        else:
            self.screened = merge

        self.screen_worktree()
        self.screen_gitlinks(tip_t, changed)
        self.screen_names(tip_t, changed)
        patterns = self.screen_lists(main_t, tip_t, merge)
        self.screen_gated(changed, main_t, tip_t, patterns)
        if merge:
            self.screen_merge_gated(main, merge, main_t, patterns)
        self.screen_links(main_t, tip_t, changed, patterns, merge)
        self.screen_attributes(tip, tip_t, [c[0] for c in commits])
        self.stats["seconds"] = round(time.monotonic() - started, 3)
        return self.refusals

    @staticmethod
    def _rename_counts(entries):
        """(sources, destinations) left for inexact rename detection after one-to-one exact
        pairs are removed. Every entry of status D or T is a source and every one of status A
        or T a destination, whatever its mode, gitlinks (160000) included; only the absent side
        (000000) is not counted. An exact pair is a D entry and an A entry of one kind and one
        id, the kind being a regular file (100644 or 100755, either) or a symbolic link
        (120000): a gitlink, or any other mode, is never an exact pair. A type-changed (T)
        entry is counted as one source and one destination and takes no part in exact pairing,
        neither removed as one nor removing another entry. Since git's merge counts no more
        entries and removes no other pairs, the result is an upper bound of git's
        `too_many_rename_candidates` count and errs toward refusing."""
        dels, adds = Counter(), Counter()
        typed_src = typed_dst = 0
        for src, dst, soid, doid, status in entries.values():
            if status == "T":
                typed_src += src != ABSENT
                typed_dst += dst != ABSENT
            elif status == "D" and src != ABSENT:
                dels[(_pair_kind(src), soid)] += 1
            elif status == "A" and dst != ABSENT:
                adds[(_pair_kind(dst), doid)] += 1
        exact = sum(min(n, adds[k]) for k, n in dels.items() if k[0] is not None)
        return (typed_src + sum(dels.values()) - exact,
                typed_dst + sum(adds.values()) - exact)

    def within_rename_limit(self, mb, main, mb_tip):
        """Refuse and return False where the count cannot be known or is over the limit, so
        `merge-tree` never runs where git would silently skip inexact rename detection: two or
        more merge bases of main and the tip are refused `merge-base` (git merges from a
        virtual base it builds, whose diff settle does not count); a raw-diff entry whose status
        is not A, D, M or T is refused `rename-limit`; and deleted x added entries (less exact
        pairs) on either side of the merge over `RENAME_LIMIT`^2 are refused `rename-limit`.
        Every entry git counts is counted, gitlinks included, a gitlink is never an exact
        pair, and a type-changed entry is never part of one (`_rename_counts`)."""
        limit = RENAME_LIMIT
        cap = limit * limit
        span = "%s..%s" % (self.main_name, self.branch)
        bases = _decode(self.git("merge-base", "--all", main, self.tip, ok=(0, 1))).split()
        if len(bases) > 1:
            self.refuse(
                "merge-base", span,
                "%s and %s have %d merge bases, so git merges from a virtual base it builds, "
                "whose renames settle does not count" % (self.main_name, self.branch, len(bases)),
            )
            return False
        sides = ((self.main_name, self.raw_diff_entries(mb, main)), (self.branch, mb_tip))
        ok = True
        for side, entries in sides:
            for path, (_s, _d, _so, _do, status) in sorted(entries.items()):
                if status not in ("A", "D", "M", "T"):
                    self.refuse(
                        "rename-limit", span,
                        "%s has a raw-diff entry of status %s at %s, so its rename count "
                        "cannot be known" % (side, status, path),
                    )
                    ok = False
        if not ok:
            return False
        for side, entries in sides:
            sources, dests = self._rename_counts(entries)
            if sources * dests > cap:
                self.refuse(
                    "rename-limit", span,
                    "%s has %d deleted and %d added paths after exact pairs "
                    "(%d x %d > %d^2), so git would skip inexact rename detection"
                    % (side, sources, dests, sources, dests, limit),
                )
                ok = False
        return ok

    def merge_tree(self, main, tip):
        """R2 (second row): the tree `git merge-tree --write-tree` makes of main and the tip, as a
        landing that merges a branch behind main would write it: no ref, index or worktree is
        written, and its objects go to a temporary object folder that every later call of the run
        reads beside the repository's. Attributes are off (the empty tree is their source), so no
        merge driver or filter runs. A conflicted merge (exit 1) gives the tree it wrote; any
        other exit is refused `merge`, and None is returned (fail closed). It runs with
        merge.directoryRenames=true, merge.renames=true and merge.renameLimit and diff.renameLimit
        bounded at RENAME_LIMIT (8192, built at call time) on its own command line: an unbounded
        limit is an O(N^2) memory and CPU denial of service in git's rename matrix, and any merge
        exceeding 8192^2 candidate pairs on either side was already refused by
        `within_rename_limit` before reaching this call."""
        objects = _decode(self.git("rev-parse", "--path-format=absolute", "--git-path",
                                   "objects").strip())
        if ":" in objects or objects.startswith('"'):
            objects = '"%s"' % objects.replace("\\", "\\\\").replace('"', '\\"')
        self.quarantine = tempfile.mkdtemp(prefix="settle-merge-")
        self.env = dict(self.env, GIT_OBJECT_DIRECTORY=self.quarantine,
                        GIT_ALTERNATE_OBJECT_DIRECTORIES=objects)
        code, out = run_git(self.repo, ("merge-tree", "--write-tree", "--no-messages", main, tip),
                            self.env, ok=None, attr_source=self.empty, trace=self.trace,
                            config=merge_config() + self.programs_off())
        oid = _decode(out).split("\n", 1)[0].strip()
        if code not in (0, 1) or len(oid) not in (40, 64) or oid.strip("0123456789abcdef"):
            self.refuse("merge", "%s..%s" % (self.main_name, self.branch),
                        "git merge-tree --write-tree exited %d, so the tree the merge with %s "
                        "would make cannot be screened" % (code, self.main_name))
            return None
        self.merge_conflicted = code == 1
        return oid

    # The checkout a landing merges in must not hold its list, or `.claude`, as a symbolic link:
    # a later write of the list would land outside the repository. lstat only.
    def screen_worktree(self):
        top = _decode(self.git("rev-parse", "--show-toplevel", ok=(0, 128)).strip())
        if not top:
            return                               # a bare repository: no checkout to screen
        for rel in (".claude", LIST):
            p = os.path.join(top, rel)
            if os.path.islink(p):
                self.refuse("worktree-symlink", rel, "the checkout's %s is a symbolic link"
                            % rel)

    # A gitlink anywhere, exit 1, its object never read.
    def screen_gitlinks(self, tip_t, changed):
        for path, (mode, oid) in tip_t.items():
            if mode == GITLINK:
                self.refuse("gitlink", path, "a 160000 entry (%s) in the branch's tree" % oid[:12])
        for path, seen in changed.items():
            for mode, oid in seen:
                if mode == GITLINK:
                    self.refuse("gitlink", path, "a 160000 entry (%s) in a commit of the range"
                                % oid[:12])

    # Case folding, the list's spelling, a nested .git, a changed .gitmodules (git_control_path).
    def screen_names(self, tip_t, changed):
        names = set(tip_t)
        for p in list(tip_t):
            parts = p.split("/")
            names.update("/".join(parts[:k]) for k in range(1, len(parts)))
        seen = {}
        for n in sorted(names):
            seen.setdefault(fold(n), []).append(n)
        for key, group in sorted(seen.items()):
            if len(group) > 1:
                self.refuse("case-collision", group[0],
                            "equal after case folding: %s" % ", ".join(group))
        for p in sorted(set(tip_t) | set(changed)):
            parts = p.split("/")
            reason = git_control_path(p)
            if reason == "nested-git":
                comp = next(c for c in parts if git_fold(c) in GIT_DIR_NAMES)
                self.refuse("nested-git", p, "the part %r is git's own folder on a "
                            "case-folding volume" % comp)
            elif reason == "gitmodules" and p in changed:
                self.refuse("gitmodules", p, "git's submodule list, which names a program's "
                            "repository; written by no branch")
            if is_list_path(p) and "/".join(parts[-2:]) != LIST:
                self.refuse("list-spelling", p, "a spelling of %s that is not lowercase" % LIST)

    # The union of main's and the branch's lists, every list at any depth, each pattern read
    # under the folder that holds the list's `.claude`; every list add-only. R6 (second row):
    # add-only as the merge with main would leave it, where there is one: each list of main's is
    # compared with that list in `merge`'s tree, so a pattern main added after the fork point is
    # no drop, and a pattern the branch and main each drop one copy of is. Where that merge is
    # conflicted, its list may hold both sides' lines, so the tip's list is compared too.
    def screen_lists(self, main_t, tip_t, merge=None):
        patterns = []
        lists = sorted(p for p in set(main_t) | set(tip_t) | {LIST} if is_list_path(p))
        for path in lists:
            prefix = list_prefix(path)
            for label, t in (("main", main_t), ("branch", tip_t)):
                patterns += [prefix + p for p in self.list_patterns(label, t, path)]
        afters = []
        if merge is None or self.merge_conflicted:
            afters.append(("the branch", tip_t))
        if merge is not None:
            afters.append(("the merge with %s" % self.main_name, self.tree_of(merge)))
        for path in sorted(p for p in main_t if is_list_path(p)):
            if fold(path) in self.authorised:
                continue
            before = set(self.list_patterns("main", main_t, path, quiet=True))
            for who, t in afters:
                after = set(self.list_patterns(who, t, path, quiet=True)) if path in t else set()
                dropped = sorted(before - after)
                if dropped:
                    self.refuse("list-drops-pattern", path,
                                "%s drops %d pattern(s) of main: %s"
                                % (who, len(dropped), ", ".join(dropped[:5])))
                    break
        return list(dict.fromkeys(patterns))

    def list_patterns(self, label, t, path, quiet=False):
        if path not in t:
            return []
        mode, oid = t[path]
        if mode not in FILE_MODES:
            if not quiet:
                self.refuse("list-not-a-file", path, "%s's list is a %s entry" % (label, mode))
            return []
        data = self.blob(oid, mode)
        try:
            if data.startswith(b"\xef\xbb\xbf"):
                raise UnicodeError("a byte-order mark")
            text = data.decode("utf-8", "strict")
        except UnicodeError as exc:
            if not quiet:
                self.refuse("list-encoding", path, "%s's list is not strict UTF-8 without a "
                            "byte-order mark (%s)" % (label, exc))
            text = data.decode("utf-8", "replace").lstrip("﻿")
        return parse_list(text)

    def realpaths(self, path, t):
        """The path's spellings once the tree's symbolic links above it are followed; None for a
        path that leaves the repository."""
        out, cur = [], path
        for _ in range(MAX_LINK_HOPS):
            parts = cur.split("/")
            for k in range(1, len(parts)):
                pre = "/".join(parts[:k])
                ent = self.link_at(pre, t)
                if ent:
                    target = _decode(self.blob(ent[1], SYMLINK))
                    joined = self.physical_join(pre, target, t)
                    if joined is None:
                        return out + [None]
                    cur = "/".join([joined] + parts[k:]) if joined else "/".join(parts[k:])
                    out.append(cur)
                    break
            else:
                return out
        return out + [None]

    def link_at(self, path, t):
        """The tree's symbolic link a case-folding volume opens at `path`, or None: the exact
        entry first, then any entry equal to it after folding."""
        ent = t.get(path)
        if ent and ent[0] == SYMLINK:
            return ent
        return self._index(t)[0].get(fold(path))

    def _index(self, t):
        """(folded path -> link entry, git's exact folder names, folded names that two exact
        names share) of a tree, built once a tree."""
        key = id(t)
        if key not in self._folded:
            links, folders = {}, set()
            for p, e in t.items():
                if e[0] == SYMLINK:
                    links.setdefault(fold(p), e)
                parts = p.split("/")
                for k in range(1, len(parts)):
                    folders.add("/".join(parts[:k]))
            spelled = {}
            for n in folders.union(t):
                spelled.setdefault(fold(n), set()).add(n)
            twins = {f for f, names in spelled.items() if len(names) > 1}
            self._folded[key] = (t, links, folders, twins)
        return self._folded[key][1:]

    def is_folder(self, path, t):
        """R16: git's exact name, never a case variant."""
        return path == "" or path in self._index(t)[1]

    def has_twin(self, path, t):
        """R16: the tree holds another name equal to `path` but for case or normalization."""
        return fold(path) in self._index(t)[2]

    def link_kind(self, path, t):
        """R12: the kind of what `path` resolves to in the tree, resolved physically as the
        kernel does: one component at a time, a link at any prefix (and at the path) followed
        before a later `..` is applied, at most MAX_LINK_HOPS links. Returns (kind, real path):
        kind is `file` (a regular file entry), `folder`, `other` (a gitlink), `dangling` (a
        component missing, or a file where a folder is needed), `outside`, `loop` or `twin`.
        R16: each lookup matches git's names exactly, and a component the tree holds beside
        another name equal to it but for case is `twin`: a case-folding volume's checkout keeps
        one of the two, and either may be a folder, so the link keeps both checks."""
        done, pending, hops = [], path.split("/"), 0
        while pending:
            c = pending.pop(0)
            if c in ("", "."):
                continue
            if c == "..":
                if not done:
                    return "outside", None
                done.pop()
                continue
            cand = "/".join(done + [c])
            if self.has_twin(cand, t):
                return "twin", None
            ent = t.get(cand)
            if ent and ent[0] == SYMLINK:
                hops += 1
                if hops > MAX_LINK_HOPS:
                    return "loop", None
                target = _decode(self.blob(ent[1], SYMLINK))
                if target.startswith("/"):
                    return "outside", None
                pending = target.split("/") + pending
                continue
            if pending and not self.is_folder(cand, t):
                return "dangling", None
            done.append(c)
        real = "/".join(done)
        ent = t.get(real) if real else None
        if ent and ent[0] in FILE_MODES:
            return "file", real
        if self.is_folder(real, t):
            return "folder", real
        return ("other", real) if ent else ("dangling", real)

    def physical_join(self, link_path, target, t):
        """R12: the path a link's target names, joined to the link's folder one component at a
        time, a link met inside the target followed before a later `..` is applied; a component
        the tree does not hold is kept as spelled. None where it leaves the repository or passes
        more than MAX_LINK_HOPS links. The last component is not followed: realpaths and
        link_kind follow it."""
        if target.startswith("/"):
            return None
        head = posixpath.dirname(link_path)
        done, pending, hops = head.split("/") if head else [], target.split("/"), 0
        while pending:
            c = pending.pop(0)
            if c in ("", "."):
                continue
            if c == "..":
                if not done:
                    return None
                done.pop()
                continue
            ent = self.link_at("/".join(done + [c]), t) if pending else None
            if ent:
                hops += 1
                if hops > MAX_LINK_HOPS:
                    return None
                inner = _decode(self.blob(ent[1], SYMLINK))
                if inner.startswith("/"):
                    return None
                pending = inner.split("/") + pending
                continue
            done.append(c)
        return "/".join(done)

    # design/57 section 7.2's first criterion: a changed path a pattern of the union names.
    def screen_gated(self, changed, main_t, tip_t, patterns):
        for path in sorted(changed):
            spellings = [path]
            for t in (main_t, tip_t):
                spellings += [s for s in self.realpaths(path, t) if s]
            for s in dict.fromkeys(spellings):
                pat = gated_by(s, patterns)
                if pat and fold(path) not in self.authorised and fold(s) not in self.authorised:
                    via = "" if s == path else " (by its real path %s)" % s
                    self.refuse("gated", path, "the edit-gate pattern %r names it%s" % (pat, via))
                    break

    def screen_merge_gated(self, main, merge, main_t, patterns):
        """R4 (second row): each path whose entry in the tree of the merge with main differs from
        main's tip's, or is absent there (or that the merge removes), is matched against the
        patterns as screen_gated matches the range's paths: a rename on main after the fork point
        can carry a file the branch adds, at a path no pattern names, into a gated folder. A path
        screen_gated already refused is not named twice."""
        merge_t = self.tree_of(merge)
        done = {p for why, p, _d in self.refusals if why == "gated"}
        for path in sorted(self.raw_diff(main, merge)):
            if path in done:
                continue
            spellings = [path]
            for t in (main_t, merge_t):
                spellings += [s for s in self.realpaths(path, t) if s]
            for s in dict.fromkeys(spellings):
                pat = gated_by(s, patterns)
                if pat and fold(path) not in self.authorised and fold(s) not in self.authorised:
                    via = "" if s == path else " (by its real path %s)" % s
                    self.refuse("gated", path, "the edit-gate pattern %r names it%s in the tree "
                                "of the merge with %s" % (pat, via, self.main_name))
                    break

    # A symbolic link at a gated or structural path, above one, or pointing at one.
    def screen_links(self, main_t, tip_t, changed, patterns, merge=None):
        # R13, R15: every link is judged in the tree of every commit that holds it, the tip and
        # each commit of the range, a link carried unchanged from main included: what a link
        # resolves to depends on the whole tree, so a commit that changes only its target, or a
        # component of its path, can turn a link to a file into one to a folder. A path that is
        # a link to a non-file in any such commit keeps both checks whatever the tip holds.
        # R2 (second row): and in `merge`, the tree the merge with main would make, where a link
        # main gained after the branch's fork point meets the branch's tree; that tree's own
        # paths are known there too. R1: each tree is checked for a path held twice first.
        base_f = merge_f = None
        refused = set()
        trees = [(self.tip, "the branch's tree")]
        trees += [(c, "commit %s" % c[:12]) for c in self.range if c != self.tip]
        if merge:
            trees.append((merge, "the tree of the merge with %s" % self.main_name))
        for commit, where in trees:
            t = self.tree_of(commit)
            self.screen_duplicates(commit, where)
            # Only siblings present together count. A range diff can include deletions,
            # and a merge can assemble the layout from two individually clean inputs.
            for folder in git_directories(chain(t, self._layout_dirs.get(commit, ()))):
                self.refuse("nested-git", folder, "Git directory layout in %s" % where)
            for path, (mode, oid) in sorted(t.items()):
                if mode != SYMLINK or path in refused:
                    continue
                if base_f is None:
                    base_f = {fold(k): k for k in set(main_t) | set(tip_t) | set(changed)}
                if commit == merge and merge_f is None:
                    merge_f = dict(base_f)
                    for k in t:
                        merge_f.setdefault(fold(k), k)
                known_f = merge_f if commit == merge else base_f
                before = len(self.refusals)
                self.screen_link(path, oid, t, known_f, patterns)
                if len(self.refusals) > before:
                    refused.add(path)

    def screen_duplicates(self, commit, where):
        """R1 (second row): a tree that holds one path twice is refused before any link is
        judged in it: which of the two entries a checkout or a lookup keeps is not git's to
        promise, so a link's kind there cannot be read."""
        for path in self.duplicates.get(commit, ()):
            self.refuse("duplicate", path, "%s lists it twice, or as a file and a folder "
                        "(git fsck's duplicateEntries)" % where)

    def screen_link(self, path, oid, t, known_f, patterns):
        if structural(path) or gated_by(path, patterns):
            self.refuse("symlink", path, "a 120000 entry at a gated or structural path")
            return
        pf = fold(path) + "/"
        under = [orig for kf, orig in known_f.items() if kf.startswith(pf)
                 and (structural(orig) or gated_by(orig, patterns))]
        # R10: a link's kind is git's mode of what it resolves to. A link to a file is that
        # file, never a folder a `**/` pattern can reach below; any other link may be one.
        # R12: it resolves physically, so `sub/..` after a link `sub` is the link's parent.
        kind, real = self.link_kind(path, t)
        to_file = kind == "file"
        pat = None if to_file else pattern_below(path, patterns)
        if under or pat:
            self.refuse("symlink", path, "a 120000 entry at a folder above %s"
                        % (under[0] if under else "the pattern %r" % pat))
            return
        target = _decode(self.blob(oid, SYMLINK))
        joined = self.physical_join(path, target, t)
        if joined is None or kind == "outside":
            self.refuse("symlink-outside", path, "its target leaves the repository, so its "
                        "real path cannot be screened")
            return
        dest = [joined] + [s for s in self.realpaths(joined, t)]
        if real is not None and real not in dest:
            dest.append(real)
        for d in dest:
            if d is None:
                self.refuse("symlink-outside", path, "its target leaves the repository")
                break
            df = fold(d)
            hit = (structural(d) or gated_by(d, patterns)
                   or (not to_file and pattern_below(d, patterns))
                   or any(kf.startswith(df + "/") and (structural(o) or gated_by(o, patterns))
                          for kf, o in known_f.items()))
            if d == "" or hit:
                self.refuse("symlink", path, "its target %s is gated or structural, or a "
                            "folder above one" % (d or "the repository's top"))
                break

    # Every .gitattributes at any depth in the tip and each commit, by its text and by git
    # check-attr on that commit's own tree.
    def screen_attributes(self, tip, tip_t, commits):
        for c in [tip] + [c for c in commits if c != tip]:
            t = tip_t if c == tip else self.tree(c)
            where = "the branch's tree" if c == tip else "commit %s" % c[:12]
            for path, (mode, oid) in sorted(t.items()):
                base = path.rsplit("/", 1)[-1]
                if fold(base) != ".gitattributes":
                    continue
                if base != ".gitattributes":
                    self.refuse("attributes-spelling", path, "a case variant of .gitattributes "
                                "(%s)" % where)
                if mode not in FILE_MODES:
                    self.refuse("attributes-not-a-file", path, "a %s entry (%s)" % (mode, where))
                    continue
                for detail in attribute_lines(self.blob(oid, mode)):
                    self.refuse("attributes", path, "%s (%s)" % (detail, where))
            self.check_attr(c, t, where)

    def check_attr(self, commit, t, where):
        paths = sorted(set(t) | {LIST})
        out = self.git("check-attr", "--source=" + commit, "-z", "--stdin", *ATTRS,
                       stdin=b"".join(p.encode("utf-8", "surrogateescape") + b"\0"
                                      for p in paths))
        toks = out.split(b"\0")
        for i in range(0, len(toks) - 2, 3):
            path, attr, info = _decode(toks[i]), toks[i + 1].decode(), toks[i + 2].decode()
            if info == "unspecified":
                continue
            if attr in ATTR_ANY:
                self.refuse("attributes", path, "%s is %s by git check-attr (%s)"
                            % (attr, info, where))
            elif attr == "merge" and info not in ("set", "unset") + ATTR_MERGE_BUILTIN:
                self.refuse("attributes", path, "merge driver %r is not one of git's built-in "
                            "drivers (%s)" % (info, where))
            elif attr in ATTR_ON_LIST and is_list_path(path):
                self.refuse("attributes", path, "%s is %s on a list file (%s)"
                            % (attr, info, where))


def attribute_lines(data):
    """The textual findings of one .gitattributes: a rule (or a macro definition) that sets a
    refused attribute, whether or not a path of the tree matches it now."""
    text = data.decode("utf-8", "replace")
    found = []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith('"'):
            end = line.find('"', 1)
            while end > 0 and line[end - 1] == "\\":
                end = line.find('"', end + 1)
            rest = line[end + 1:] if end > 0 else ""
        else:
            rest = line.split(None, 1)[1] if len(line.split(None, 1)) > 1 else ""
        macro = line.startswith("[attr]")
        for tok in rest.split():
            if tok.startswith("!"):
                continue
            name, _, value = tok.lstrip("-").partition("=")
            if name in ATTR_ANY:
                found.append("line %d sets %s" % (n, name))
            elif name == "merge" and value and value not in ATTR_MERGE_BUILTIN:
                found.append("line %d sets merge driver %r" % (n, value))
            elif macro and name in ATTR_ON_LIST + ("merge",):
                found.append("line %d: the macro %s sets %s" % (n, line.split()[0], name))
    return found


def screen(repo, branch, *, main="main", base=None, authorised=(), env=None):
    """design/59 section 3.3: the verdict on `refs/heads/<main>..<branch>` in `repo`, or on
    `<base>..<branch>` where `base`, a full commit id, is given (R2). Never raises: a git
    failure or any other fault is EXIT_ERROR with `error` set (fail closed). `env` is the base
    environment git's is scrubbed from (os.environ when None). Verdict.tree is the tree screened
    on EXIT_OK alone (R1)."""
    s = None
    try:
        s = Settle(repo, branch, main=main, authorised=authorised, env=env, base=base)
        s.run()
    except GitError as exc:
        return Verdict(EXIT_ERROR, (), str(exc), dict(s.stats) if s else {})
    except Exception as exc:                      # noqa: BLE001 - fail closed, never raise
        return Verdict(EXIT_ERROR, (), "%s: %s" % (type(exc).__name__, exc),
                       dict(s.stats) if s else {})
    refusals = tuple(Refusal(*r) for r in s.refusals)
    tree = s.screened
    if not refusals and not (isinstance(tree, str) and len(tree) in (40, 64)
                             and not tree.strip("0123456789abcdef")):
        return Verdict(EXIT_ERROR, (), "no tree was screened", dict(s.stats))
    return Verdict(EXIT_REFUSED if refusals else EXIT_OK, refusals, None, dict(s.stats),
                   tuple(s.build_triggers), None if refusals else tree)


USAGE = "usage: settle <repo> <branch> [--main NAME] [--base COMMIT]\n"


def _write(stream, text):
    """R14: a line as bytes: each path the bytes git names it by (a surrogate escape is written
    back as its byte), the rest UTF-8, so the locale's encoding plays no part. A stream with no
    byte buffer (a test's StringIO) takes the text."""
    buf = getattr(stream, "buffer", None)
    if buf is None:
        stream.write(text)
        return
    stream.flush()
    buf.write(text.encode("utf-8", "surrogateescape"))
    buf.flush()


def main(argv):
    out, err = sys.stdout, sys.stderr
    args, main_name, base = [], "main", None
    it = iter(argv[1:])
    for a in it:
        if a == "--main":
            main_name = next(it, "")
        elif a == "--base":
            base = next(it, "")
        elif a in ("-h", "--help"):
            _write(out, __doc__)
            return EXIT_OK
        elif a.startswith("-"):
            _write(err, "settle: unknown option %s\n" % a + USAGE)
            return EXIT_ERROR
        else:
            args.append(a)
    if len(args) != 2 or not main_name:
        _write(err, USAGE)
        return EXIT_ERROR
    v = screen(args[0], args[1], main=main_name, base=base)
    if v.code == EXIT_ERROR:
        _write(out, "settle: error: %s\n" % v.error)
        return EXIT_ERROR
    for r in v.refusals:
        _write(out, "settle: refused: %s: %s: %s\n" % (r.reason, r.path, r.detail))
    for p in v.build_triggers:
        _write(out, "settle: build-trigger: %s\n" % p)
    if v.refusals:
        return EXIT_REFUSED
    _write(out, "settle: tree %s\n" % v.tree)
    _write(out, "settle: accepted %s..%s (%d commits, %d paths changed, %.2f s)\n"
           % (base or "refs/heads/" + main_name, args[1], v.stats["commits"],
              v.stats["changed"], v.stats["seconds"]))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main(sys.argv))
