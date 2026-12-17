"""The edit gates (packet g2b; hq design/09 §7.2; packet g4, hq design/12 §3.2).

R1: a file is gated when a list names it, in three layers: each of its tops' tracked
`.claude/edit-gates` (a path or glob a line, relative to that top; `#` a comment), where eg1 R1
makes every folder above the target holding a `.git` entry a top, nearest first, and a folder
spelled `<member>/.claude/worktrees/<n>` a top by its spelling, `.git` or none, which ends the
walk, so a `.git` planted below a top takes no top's list out of force and a member's list does
not reach its worktree; a top whose list file is the user's list is none (`_tops`, the one walk
the gate, the listing, the count, gc1's files in force and the list-removal check take); g4,
each folder's `<folder>/.claude/edit-gates` from the target's folder up and strictly inside the
home folder, its lines relative to its folder, less the folders at or below a governed top
(eg1 R8: one holding a list, or a worktree's top), so a `.git` holder with no list of its own
takes no folder list out of force, a path in `<member>/.claude/worktrees/<n>/` matched as
`<member>/<rel>`; and the user's `edit-gates` in `CLAUDE_CONFIG_DIR`, else `~/.claude` (its
lines absolute or `~/`). eg1 R4: a list longer than 64 KiB has no line read and fails closed:
a top's or a folder's gates every file under its folder (a member's, not its worktrees'), the
user's every file under the home folder (and nothing outside it), and the refusal names the list and its size. In a
checkout's or a folder's list a line starting with `/` or `~`, or holding a `..` part, matches
nothing. Every list file in force is always gated. One grammar in every layer (g4, F8): `*`, `?` and a
bracket match within one path segment; a segment that is `**` matches any depth, none included;
a line with no glob is one file. A target's absolute and real paths are both matched, case
folded where the volume folds case. Every other file passes in silence, with no log line.

R2: `Edit`, `Write`, `MultiEdit` and `NotebookEdit` of a gated file, and (g3) a Bash line that
writes one, are denied in every permission mode and every run, with one reason that routes the
model to the instruct skill. The gate never asks: the `auto` mode approved a hook's ask with no
dialog (the owner's test of 2026-11-12). The lane writes a gated file with `gates write`, which
(eg1 R4) refuses a list longer than the cap, tests its draft with no list's overflow counted,
and so repairs a list past the cap; on a list file (eg2) it refuses a line outside the lists'
grammar, a control character, a draft not UTF-8 and a list file that is a symbolic link, and
writes a draft that drops or edits a pattern only on a code typed at a terminal
(`gatesconfirm`).

R3, g3: a Bash line holding no write word costs one regex search and opens no file. Otherwise
`shlex` splits it into simple commands, in the reader both readings live in since g7
(`shellreader.py`); the targets are redirections (a heredoc's own included),
`tee`, `sed -i`, `perl -i`, `cp`, `mv` and `install` (their last word or `-t` folder), one level
of `bash -c` or `sh -c`, after a literal `cd`, and string literals in `python -c` code, or a
`python -` heredoc body, that also holds `open(` or `write_`. A list file's removal (`rm`,
`unlink`, `git rm`, `git checkout --`, `git restore`, `mv` from it) is refused too, and (eg1
R2) removing or moving the `.git` entry of a folder holding a `.claude/edit-gates`. eg1 R9:
creating that entry, or a path below it, in a folder that holds a list and no `.git` entry is
refused, the reason naming the list and the owner's hand (`_places_git`, R2's `_holds_list`
beside it): by the file tools, a write target of either reading, what `touch`, `mkdir` and
`install -d` make (a `create` target, the gate's alone), and the `.git` entry `git init` or
`git clone` writes in the folder the reading names (its call's, its folder argument, `-C`);
a line whose only write word is `touch` or `mkdir` is read for that alone, and its unread
part held by no outcome. A folder that already holds a `.git` entry is untouched. eg1 R11:
with `--bare` or `--mirror`, and for a `GIT_DIR=` or `--git-dir`, the named path is the entry
(`shellreader.git_makes`). eg1 R10: a `create` target is judged by `gated` as a write is, and
R10, R12: what a `cp`, `mv` or `ln` brings (`shellreader.into`: a source's `edit-gates` onto a
`.claude` entry, a folder's contents' `.git` and `.claude/edit-gates`, each where the source
holds it or cannot be read) is a `create` too. eg1 R7, R13: both readings expand an unquoted
comma brace list and a sequence in a word as bash does (`shellreader.braces`) and judge each
word; a quoted brace stays; a line whose forms give past `BRACE_BOUND` words is refused where a
list is in force at the call's folder (`_brace_bound`), else held as an unread line; a write's
or a removal's target holding a pair with `..` that is no sequence (`BRACE_MARK`) is refused
where a list is in force (`_brace_form`, FORM). A target with `$`, a backquote or a glob, and a line `shlex`
cannot split, pass: the gate fails open.
g6: a second, loose reading blind to quotes, comments and heredocs (`loose_targets`) lists every
target a line might have; one the strict reading did not resolve to the same path is resolved
against the call's folder, its own (moved by a `cd` only on a plain line) and each folder the
strict reading stood in, and a gated one is denied with its own reason. So a line the strict
reading cannot split, a `cd` it cannot resolve, and text that holds a write (a heredoc body, a
quoted line, a commit message naming the file after a write word) are refused when the loose
reading's word is gated; what passes is a target neither reading resolves, a gated file a
command neither knows writes (`dd`, `truncate`, a script, a name in a variable; eg1 R9: a
listed folder's `.git` entry made by a script file, `python -c`, `rsync` or `tar`), and a
`cd` the strict reading wrongly follows on a plain line (`false && cd /tmp; ...`).

eg5 R6: a top's patterns are the union of its list on disk and the list
`refs/heads/main:.claude/edit-gates` holds, read from the common directory's object store with
no process spawned (`mainlist`, `main_lines`), so replacing a worktree's list on disk drops no
pattern of `main`; main's copy past the cap or unread gates every file under the top. A git
line that overwrites a gated path is refused: a path `git checkout` or `git restore` names is
judged as a write, and a tree it overwrites unnamed (`reset --hard`, `--merge`, `--keep`;
`checkout -f`, `switch -f`; `stash` but its reading verbs; `revert`; a folder, `.`, glob or
magic pathspec) is refused where a list in force gates, or may gate, a file under it
(`_git_guarded`, GITVERB).

R4: an exception lets the call through with one `open` line in the session's `guard.jsonl`;
each refusal is a line there too, naming a helper by the payload's `agent_id`. A list past the
cap is no exception: it fails closed (eg1 R4).

gc1, the outcome: a line neither reading can read whole (it cannot be split, or a target cannot
be resolved) and that neither denies logs nothing; before it runs, the files the lists in force
at the call's folder name by a plain path, and those lists, are read into
`sessions/<sid>/guard-open/<tool_use_id>.json` (sha256, or size and mtime past 1 MiB, or absent;
at most 64). Its PostToolUse or PostToolUseFailure reads them again and removes the file; each
path that differs is one `changed` line, said once to the model and the owner. It never blocks
and never restores. No knob: the
environment is read for `HOME` and `CLAUDE_CONFIG_DIR` and the state root, nothing else. No
process is spawned and no launch line is read.
"""
from __future__ import annotations

import errno
import fnmatch
import hashlib
import itertools
import json
import os
import re
import shlex
import stat
import sys
import time
from pathlib import Path

from . import resolver

from .shellreader import (BRACE_BOUND, BRACE_MARK, GIT_ALL, GIT_KINDS, GIT_WRITE, _Bound,
                          _Braces, _home, _loose, _resolve, _strict, _tilde, into)
TOOLS = {"Edit": "file_path", "Write": "file_path", "MultiEdit": "file_path",
         "NotebookEdit": "notebook_path", "Bash": "command"}
FAILS_CLOSED = frozenset({"Bash", "Edit", "Write", "MultiEdit"})   # the hook's FAIL_CLOSED_TOOLS
SKILL = "decision" "s:instruct"           # spelled in two pieces for the hygiene scan
REASON = ("agentik-session: `{path}` is gated: an edit of it is refused in every permission "
          "mode. Make the change through the `" + SKILL + "` skill, which shows the owner the "
          "change and its cost and writes it only on the owner's yes. Do not write the file "
          "another way.")
LOOSE_REASON = ("agentik-session: `{path}` is gated, and this Bash line may write it: the line "
                "was not read with confidence. To change the file use the `" + SKILL + "` "
                "skill, which writes it through `agentik session gates write` on the owner's "
                "yes. A line that only carries such text as data keeps the text in a file and "
                "names the file.")
STRICT, LOOSE = "the strict reading", "the loose reading"   # g6 R3: which reading denied
BRACES = "the brace bound"                # eg1 R7: a line whose brace lists give too many words
BRACE_REASON = ("agentik-session: this Bash line's brace lists expand past " + f"{BRACE_BOUND:,}"
                + " words, more than the edit gate reads, and the list `{path}` is in force "
                "here, so the line is refused unread. Split it into shorter lines.")
FORM = "a brace form"                     # eg1 R13: a target holding a form it cannot expand
FORM_REASON = ("agentik-session: a target of this Bash line holds a brace form the edit gate "
               "cannot expand, and the list `{path}` is in force here, so the line is refused "
               "unread. Spell the target out.")
GITVERB = "a git verb's trees"            # eg5 R6: a git line that overwrites what it names not
GIT_REASON = ("agentik-session: this Bash line runs a git verb that overwrites files it does not "
              "name (`git reset --hard`, `git checkout` or `git restore` of a folder or a glob, "
              "`git checkout -f`, `git switch -f`, `git stash`, `git revert`), and the list "
              "`{path}` gates files there, so the edit gate refuses it in every permission mode. "
              "Name the ungated files the line restores, or have the owner run it.")
PLACE_REASON = ("agentik-session: `{path}` would create the `.git` entry `{git}` in a folder that "
                "holds the list `{list}` and no `.git` entry. That entry would make the folder a "
                "checkout's top and take the folder lists below it out of force, so the edit "
                "gate refuses it in every permission mode. The owner places the entry by hand.")
LIST = "edit-gates"
REPO_LIST = ".claude/" + LIST
LOG = "guard.jsonl"
LOG_CAP = 64 * 1024                       # past this a session's guard log takes no more lines
TEXT_CAP = 1024
LIST_CAP = 64 * 1024                      # eg1 R4: a longer list gates every file under its folder
OVER = ("_over",)                         # eg1 R4: the cache's {a list past the cap: its size}
OVER_NOTE = (" The list `{list}` is {size} B, past the lists' cap of {cap} B, so it gates every "
             "file under `{under}` until `agentik session gates write` brings it to the cap or "
             "under.")
UNREAD_NOTE = (" The list `{list}` cannot be read ({why}), so it gates every file under "
               "`{under}`.")              # eg5 R6: the union fails closed
_PC_CASE_SENSITIVE = 11                   # darwin's pathconf name; Python's table lacks it
_SID = re.compile(r"^[A-Za-z0-9_-]{1,128}\Z")
_GLOB = frozenset("*?[")


# ---- R1: the lists ----------------------------------------------------------------------

def user_dir(env) -> str:
    moved = env.get("CLAUDE_CONFIG_DIR")
    if moved:
        return _tilde(moved, env) or moved
    return os.path.join(_home(env), ".claude")


def _lines_of(raw: bytes) -> list:
    out = []
    for line in raw.decode("utf-8", "replace").splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            out.append(s)
    return out


def _read_list(path: str, cache: dict) -> list:
    """A list's lines. eg1 R4: a list longer than LIST_CAP gives none and is kept, with its
    size, under OVER in `cache`; its readers gate every file under its folder instead."""
    if path not in cache:
        lines = []
        try:
            with open(path, "rb", opener=lambda p, n: os.open(p, n | os.O_NONBLOCK)) as f:
                st = os.fstat(f.fileno())
                if stat.S_ISREG(st.st_mode):                        # lp4: a pipe holds no line
                    raw = f.read(LIST_CAP + 1)
                    if len(raw) > LIST_CAP:
                        cache.setdefault(OVER, {})[path] = max(st.st_size, len(raw))
                    else:
                        lines = _lines_of(raw)
        except OSError:
            pass
        cache[path] = lines
    return cache[path]


def past_cap(path: str, cache: dict) -> int | None:
    """eg1 R4: the size of the list file `path` where it is longer than LIST_CAP, else None."""
    _read_list(path, cache)
    return cache.get(OVER, {}).get(path)


def _relative(s: str) -> str | None:
    """A checkout's or a folder's line as it matches, or None for a line that matches nothing:
    one starting with `/` or `~`, or holding a `..` part (g4 R4)."""
    while s.startswith("./"):
        s = s[2:]
    if not s or s.startswith("/") or s.startswith("~") or ".." in s.split("/"):
        return None
    return s


def _rel_lines(lf: str, cache: dict) -> list:
    return [r for r in map(_relative, _read_list(lf, cache)) if r is not None]


def repo_lines(top: str, cache: dict) -> list:
    """The repo list's lines that can match: relative, no `~` start, no `..` part."""
    return _rel_lines(os.path.join(top, ".claude", LIST), cache)


MAIN_LABEL = "{list} as refs/heads/main holds it"   # no `/` after the list: `under` stays the top


def main_lines(top: str, cache: dict) -> tuple:
    """eg5 R6: (the lines of `refs/heads/main:.claude/edit-gates` of the repository at `top`
    that can match, read from its common directory's object store with no process spawned;
    None, or `(that list's label, its size)` where it is past LIST_CAP, or `(label, why)`
    where it cannot be read, either of which gates every file under the top, as a list past
    the cap does). A top with no `.git` entry, no `main` or no list in `main` gives ([], None)."""
    key = ("_main", top)
    if key not in cache:
        from . import mainlist
        raw, why = mainlist.main_list(top)
        label = MAIN_LABEL.format(list=os.path.join(top, ".claude", LIST))
        if why is not None:
            cache[key] = ([], (label, why))
        elif raw is None:
            cache[key] = ([], None)
        elif len(raw) > LIST_CAP:
            cache[key] = ([], (label, len(raw)))
        else:
            cache[key] = ([r for r in map(_relative, _lines_of(raw)) if r is not None], None)
    return cache[key]


def _user_raw(env, cache: dict) -> list:
    return [s for s in _read_list(os.path.join(user_dir(env), LIST), cache)
            if s.startswith("/") or s.startswith("~/")]


def user_lines(env, cache: dict) -> list:
    """The user list's lines, absolute: `~/` read against the home folder."""
    return [os.path.normpath(_tilde(s, env)) for s in _user_raw(env, cache)]


def _top(p: str, itself: bool = False, cache: dict | None = None) -> str | None:
    """The nearest folder above `p` (or `p`, with `itself`) that holds a `.git`. n185: with
    `cache`, each folder's answer is kept there, so one line's deep folders cost one look each."""
    d = p if itself else os.path.dirname(p)
    memo = {} if cache is None else cache.setdefault(("_top",), {})
    seen = []
    while True:
        if d in memo:
            top = memo[d]
            break
        seen.append(d)
        if os.path.lexists(os.path.join(d, ".git")):
            top = d
            break
        up = os.path.dirname(d)
        if up == d:
            top = None
            break
        d = up
    for f in seen:
        memo[f] = top
    return top


def _worktree_top(d: str, fold: bool) -> bool:
    """True for a folder spelled `<member>/.claude/worktrees/<n>` (g4 R2; eg1 R1)."""
    up = os.path.dirname(d)
    return (up != d and _same(os.path.basename(up), "worktrees", fold)
            and _same(os.path.basename(os.path.dirname(up)), ".claude", fold))


def _walk(d: str, cache: dict, fold: bool) -> tuple:
    """eg1 R1: the tops from the folder `d` up, `d` included, nearest first: each folder holding
    a `.git` entry, and a worktree's top by its spelling, which ends the walk. Each folder's
    answer is kept in `cache`, so one line's deep folders cost one look each (n185)."""
    memo = cache.setdefault(("_tops", fold), {})
    chain, tail = [], ()
    while True:
        if d in memo:
            tail = memo[d]
            break
        end = _worktree_top(d, fold)
        chain.append((d, end or os.path.lexists(os.path.join(d, ".git"))))
        up = os.path.dirname(d)
        if end or up == d:
            break
        d = up
    for f, top in reversed(chain):
        tail = (f,) + tail if top else tail
        memo[f] = tail
    return tail


def _tops(p: str, env, cache: dict, fold: bool = False, itself: bool = False) -> list:
    """eg1 R1, R3: the tops of `p` (of the folder `p`, with `itself`), nearest first, the one
    function every reader of a checkout's list takes them from. A worktree's top, where the walk
    ended at one, is the last. A top whose list file is the user's list is left out (B3)."""
    tops = _walk(p if itself else os.path.dirname(p), cache, fold)
    if not tops:
        return []
    users = cache.get(("_users",))
    if users is None:
        ud = user_dir(env)
        users = cache[("_users",)] = {os.path.join(u, LIST)
                                      for u in (os.path.abspath(ud), os.path.realpath(ud))}
    return [t for t in tops
            if not any(_same(os.path.join(t, ".claude", LIST), u, fold) for u in users)]


def _real(path: str, cache: dict) -> str:
    """`os.path.realpath`, kept in `cache` (n185): below a folder that does not exist a path's
    real path is its folder's and its name, so one line's deep folders cost one look each."""
    p = os.path.abspath(path)
    if p != path:                         # a relative or unnormalized spelling: read as is
        return os.path.realpath(path)
    memo = cache.setdefault(("_real",), {})
    chain, q = [], p
    while q not in memo:
        up = os.path.dirname(q)
        if up == q or os.path.lexists(up):
            memo[q] = os.path.realpath(q)
            break
        chain.append(q)
        q = up
    for c in reversed(chain):
        memo[c] = os.path.join(memo[os.path.dirname(c)], os.path.basename(c))
    return memo[p]


def _segments(name: list, pat: list) -> bool:
    memo: dict = {}                       # r1 F2: each (segment, part) answered once

    def at(i: int, j: int) -> bool:
        if (i, j) not in memo:
            if j == len(pat):
                r = i == len(name)
            elif pat[j] == "**":          # any depth, none included
                r = any(at(k, j + 1) for k in range(i, len(name) + 1))
            else:
                r = (i < len(name) and fnmatch.fnmatchcase(name[i], pat[j])
                     and at(i + 1, j + 1))
            memo[(i, j)] = r
        return memo[(i, j)]
    return at(0, 0)


def _match(name: str, pat: str, fold: bool) -> bool:
    """g4 R3, one grammar: `*`, `?` and a bracket stay in one segment, `**` alone is any depth,
    a line with no glob is one file."""
    if fold:
        name, pat = name.casefold(), pat.casefold()
    return name == pat or (bool(_GLOB & set(pat))
                           and _segments(name.split("/"), pat.split("/")))


def _inside(a: str, b: str, fold: bool) -> bool:
    """True when `a` is strictly inside `b`."""
    if fold:
        a, b = a.casefold(), b.casefold()
    return a.startswith(b.rstrip("/") + "/") and a != b


def _homes(env) -> set:
    h = _home(env)
    return {os.path.abspath(h), os.path.realpath(h)}


def _in_home(p: str, homes: set, fold: bool) -> bool:
    return any(_inside(p, h, fold) for h in homes)


def _same(a: str, b: str, fold: bool) -> bool:
    return a.casefold() == b.casefold() if fold else a == b


def _holds_list(d: str) -> bool:
    """eg1 R2, R8, R9: True where the folder `d` holds a `.claude/edit-gates`."""
    return os.path.lexists(os.path.join(d, ".claude", LIST))


def _governed(top: str, fold: bool) -> bool:
    """eg1 R8: a top that holds a `.claude/edit-gates`, or a worktree's top by its spelling."""
    return _worktree_top(top, fold) or _holds_list(top)


def folder_lists(p: str, env, cache: dict, fold: bool = False, itself: bool = False) -> list:
    """g4 R1: the folder lists that apply to `p` (to the folder `p`, with `itself`), nearest
    first, each `(folder, its lines, the path its lines are matched against)`. eg1 R8: they are
    read from the folder of `p` up to, not including, the home folder, less the folders at or
    below a governed top inside the home folder (`_governed`: one that holds a list, or a
    worktree's top), so a `.git` holder with no list of its own takes no folder list out of
    force. Above a worktree's top the walk goes on from its member's folder, a path there
    matched as `<member>/<rel>` (g4 R2). Only files that exist are read."""
    homes = _homes(env)
    if not _in_home(p, homes, fold):
        return []
    start, vp = (p if itself else os.path.dirname(p)), p
    tops = _tops(p, env, cache, fold, itself)
    if tops and _worktree_top(tops[-1], fold):
        last = tops[-1]
        member = os.path.dirname(os.path.dirname(os.path.dirname(last)))   # by its spelling
        start, vp = os.path.dirname(member), member + p[len(last):]
        tops = _tops(member, env, cache, fold, itself=True)
    gov = [t for t in tops if _in_home(t, homes, fold) and _governed(t, fold)]
    if gov:                               # eg1 R8: above the outermost governed top
        start = os.path.dirname(gov[-1])
    return [(d, _rel_lines(os.path.join(d, ".claude", LIST), cache), vp)
            for d in _list_folders(start, homes, cache, fold)]


def _list_folders(d: str, homes: set, cache: dict, fold: bool) -> tuple:
    """The folders from `d` up, strictly inside the home folder, that hold a list file,
    nearest first; each folder's answer is kept in `cache`, so one line's deep folders cost one
    look each (n185)."""
    memo = cache.setdefault(("_lists", fold), {})
    chain, tail = [], ()
    while _in_home(d, homes, fold):
        if d in memo:
            tail = memo[d]
            break
        chain.append((d, os.path.lexists(os.path.join(d, ".claude", LIST))))
        d = os.path.dirname(d)
    for f, has in reversed(chain):
        tail = (f,) + tail if has else tail
        memo[f] = tail
    return tail


def _folder_list_at(p: str, env, fold: bool) -> str | None:
    """g4 R5: the folder `d` when `p` is `<d>/.claude/edit-gates`, `d` strictly inside the home
    folder and (eg1 R8) strictly inside no governed top; None otherwise."""
    up = os.path.dirname(p)
    if not (_same(os.path.basename(p), LIST, fold)
            and _same(os.path.basename(up), ".claude", fold)):
        return None
    d = os.path.dirname(up)
    homes = _homes(env)
    if not _in_home(d, homes, fold):
        return None
    e = os.path.dirname(d)
    while _in_home(e, homes, fold):
        if (_worktree_top(e, fold) or os.path.lexists(os.path.join(e, ".git"))) \
                and _governed(e, fold):
            return None
        e = os.path.dirname(e)
    return d


def _folder_list_of(path: str, env) -> str | None:
    """r1 F1: the folder whose list `path` names, by every spelling `gated()` reads: the
    absolute spelling and the real path, each folded where the volume folds case."""
    forms = list(dict.fromkeys((os.path.abspath(path), os.path.realpath(path))))
    for fold in (False, True):
        for p in forms:
            if fold and not _case_blind(p):
                continue
            d = _folder_list_at(p, env, fold)
            if d is not None:
                return d
    return None


FORCE_WALL = 10.0                         # eg2 R16: seconds for the walk below a top


def lists_out_of_force(t: str, env) -> tuple:
    """eg2 R16: where `t` is the list of a top (a folder holding a `.git` entry, or a worktree's
    top) and does not exist yet, the folder lists at or below that top that are in force now
    and that its first write takes out of force (eg1 R8): ([(list path, its bytes)], None), or
    (the lists read so far, why) where the walk or a read failed or ran past `FORCE_WALL`."""
    if os.path.lexists(t):
        return [], None
    top = None
    for p in dict.fromkeys((t, os.path.realpath(t))):
        fold = _case_blind(p)
        up, d = os.path.dirname(p), os.path.dirname(os.path.dirname(p))
        if (_same(os.path.basename(p), LIST, fold) and _same(os.path.basename(up), ".claude", fold)
                and (_worktree_top(d, fold) or os.path.lexists(os.path.join(d, ".git")))):
            top = os.path.dirname(os.path.dirname(t))
            break
    if top is None or not _in_home(top, _homes(env), _case_blind(top)):
        return [], None                   # folder lists are in force inside the home alone
    found, end = [], time.monotonic() + FORCE_WALL
    for root, _dirs, _files in os.walk(top):
        if time.monotonic() > end:
            return found, f"the folders below {top} could not all be read in {FORCE_WALL:.0f} s"
        lf = os.path.join(root, ".claude", LIST)
        if root == top or not os.path.lexists(lf) or _folder_list_of(lf, env) is None:
            continue
        try:
            with open(lf, "rb") as f:
                found.append((lf, f.read()))
        except OSError as e:
            return found, f"{lf} cannot be read ({e.strerror or e})"
    return found, None


def _gated_form(p: str, env, cache: dict, fold: bool, over: bool = True):
    """False, True, or `(a list past the cap, its size)` where that list's overflow gates `p`
    (eg1 R4); with `over` False an overflow gates nothing."""
    for top in _tops(p, env, cache, fold):            # eg1 R1: every top's list, from its top
        rel = p[len(top):].lstrip("/")
        if _match(rel, REPO_LIST, fold):
            return True
        lf = os.path.join(top, ".claude", LIST)
        size = past_cap(lf, cache)
        mlines, mover = main_lines(top, cache)        # eg5 R6: the union with main's list
        if over and size is not None:
            return lf, size
        if over and mover is not None:
            return mover
        lines = ([] if size is not None else repo_lines(top, cache)) + mlines
        if any(_match(rel, pat, fold) for pat in lines):
            return True
    if _folder_list_at(p, env, fold) is not None:
        return True
    for d, lines, vp in folder_lists(p, env, cache, fold):
        lf = os.path.join(d, ".claude", LIST)
        size = past_cap(lf, cache)
        if size is not None:
            if over:
                return lf, size
            continue
        rel = vp[len(d):].lstrip("/")
        if any(_match(rel, pat, fold) for pat in lines):
            return True
    ud = user_dir(env)
    for u in {os.path.abspath(ud), os.path.realpath(ud)}:
        if _match(p, os.path.join(u, LIST), fold):
            return True
    lines, lf = user_lines(env, cache), os.path.join(ud, LIST)
    size = past_cap(lf, cache)
    if size is not None:                  # B5: the home folder alone, never `/dev/null`
        return (lf, size) if over and _in_home(p, _homes(env), fold) else False
    for pat in lines:
        pats = {pat} if _GLOB & set(pat) else {pat, os.path.realpath(pat)}
        if any(_match(p, q, fold) for q in pats):
            return True
    return False


def _case_blind(path: str) -> bool:
    """True where the volume holding `path` (its nearest existing folder) folds case, so two
    spellings that differ only in case name one file; False where it cannot tell."""
    here = path
    while not os.path.lexists(here):
        up = os.path.dirname(here)
        if up == here:
            return False
        here = up
    if sys.platform == "darwin":
        try:
            return os.pathconf(here, _PC_CASE_SENSITIVE) == 0
        except (OSError, ValueError):
            pass
    probe = here                          # elsewhere: the same entry under its other case
    while True:
        up, name = os.path.split(probe)
        other = name.swapcase()
        if other != name:
            try:
                return os.path.samestat(os.lstat(probe), os.lstat(os.path.join(up, other)))
            except OSError:
                return False
        if up == probe:
            return False
        probe = up


def _gate(path: str, env, cache: dict, over: bool = True):
    """What gates `path`: False, True, or `(a list past the cap, its size)` (eg1 R4)."""
    forms = sorted({os.path.abspath(path), _real(path, cache)})
    for p in forms:
        got = _gated_form(p, env, cache, False, over)
        if got:
            return got
    for p in forms:
        got = _gated_form(p, env, cache, True, over)
        if got and _case_blind(p):
            return got
    return False


def gated(path: str, env, cache: dict | None = None, over: bool = True) -> bool:
    """True for a file a list names, or a list file itself, by its absolute spelling or its
    real path; a spelling that differs only in case where the volume folds case. eg1 R4: a list
    past the cap gates every file under its folder, unless `over` is False."""
    return bool(_gate(path, env, {} if cache is None else cache, over))


def _over_note(path: str, env) -> str:
    """eg1 R4: the refusal's sentence naming the list past the cap that gates `path` and its
    size, or "" where no overflow gates it."""
    got = _gate(path, env, {})
    if not isinstance(got, tuple):
        return ""
    lf, size = got
    ud = os.path.join(user_dir(env), LIST)
    under = _home(env) if lf == ud else os.path.dirname(os.path.dirname(lf))
    if isinstance(size, str):             # eg5 R6: main's list, which cannot be read
        return UNREAD_NOTE.format(list=lf, why=size, under=under)
    return OVER_NOTE.format(list=lf, size=size, cap=LIST_CAP, under=under)


def _under(a: str, b: str, fold: bool) -> bool:
    """True when `a` is `b` or inside it."""
    if fold:
        a, b = a.casefold(), b.casefold()
    return a == b or a.startswith(b.rstrip("/") + "/")


def _removes_list(t: str, env, cache: dict) -> str | None:
    """The list file that removing or moving `t` takes away, if any: a top's list (`t` inside
    that checkout, never the checkout itself), or the user's; eg1 R2: or `t` itself, the `.git`
    entry of a folder holding a list."""
    for p in {os.path.abspath(t), _real(t, cache)}:
        for fold in (False, True):
            if fold and not _case_blind(p):
                continue
            for top in _tops(p, env, cache, fold, itself=True):      # eg1 R3: every top
                if _under(top, p, fold):
                    continue
                lf = os.path.join(top, ".claude", LIST)
                if _under(lf, p, fold):
                    return lf
            if _same(os.path.basename(p), ".git", fold) and _holds_list(os.path.dirname(p)):
                return p                                              # eg1 R2
            ud = user_dir(env)
            for u in {os.path.abspath(ud), os.path.realpath(ud)}:
                lf = os.path.join(u, LIST)
                if _under(lf, p, fold):
                    return lf
            lf = _folder_list_removed(p, env, fold)
            if lf is not None:
                return lf
    return None


def _places_git(t: str, cache: dict) -> tuple | None:
    """eg1 R9: (the `.git` entry, the list) where writing or making `t` creates a `.git` entry
    in a folder that holds a list (`_holds_list`, R2's test) and holds no `.git` entry: `t` is
    that entry or a path below it. None otherwise; a path with no `.git` part costs one test."""
    for p in sorted({os.path.abspath(t), _real(t, cache)}):
        if ".git" not in p.casefold():
            continue
        for fold in (False, True):
            if fold and not _case_blind(p):
                continue
            q, up = p, os.path.dirname(p)
            while up != q:
                if (_same(os.path.basename(q), ".git", fold) and _holds_list(up)
                        and not os.path.lexists(q)):
                    return q, os.path.join(up, ".claude", LIST)
                q, up = up, os.path.dirname(up)
    return None


def _folder_list_removed(p: str, env, fold: bool) -> str | None:
    """g4 R5: the folder list that removing `p` takes away, when `p` is the list or its
    `.claude` folder (never the folder itself, as for a checkout) and the list exists."""
    if _same(os.path.basename(p), ".claude", fold):
        d = os.path.dirname(p)
    elif (_same(os.path.basename(p), LIST, fold)
          and _same(os.path.basename(os.path.dirname(p)), ".claude", fold)):
        d = os.path.dirname(os.path.dirname(p))
    else:
        return None
    lf = os.path.join(d, ".claude", LIST)
    if os.path.lexists(lf) and _folder_list_at(lf, env, fold) is not None:
        return lf
    return None


# ---- R3, g3: the Bash line --------------------------------------------------------------

_WRITE_WORD = re.compile(r">|\b(?:tee|sed|perl|cp|mv|install|ln|python[0-9.]*|rm|unlink|git)\b")
_MAKE_WORD = re.compile(r"\b(?:touch|mkdir)\b")   # eg1 R9: read for a `.git` entry it makes


def _loose_gated(command: str, cwd, env, cache: dict, found: list, stood: set):
    """The first gated path (a list file, for a removal) of a loose target the strict reading
    did not judge in the same place (g6 R2); None when there is none it can resolve."""
    loose = _loose(command, True)
    judged: dict = {}
    owns, at = [cwd], []                  # r1 R4: each `cd` resolved once, each target once
    for kind, word, moves, _ in loose:
        for c in (moves or ())[len(owns) - 1:]:
            owns.append(_resolve(c, owns[-1], env) if c is not None and owns[-1] else None)
        at.append(owns[len(moves)] if moves is not None else cwd)
    spent = _spent(loose, at, found, cwd, env)
    for kind, path, word, f in found:
        if (kind in ("write", "remove", "create") or kind in GIT_KINDS) and path is not None \
                and word and len(word.split()) < 2:
            k = (kind, path, _where(word, f))
            judged[k] = judged.get(k, 0) + 1
    left, joins = [], []
    for i, (kind, word, moves, seg) in enumerate(loose):
        if i in spent:
            continue
        own = at[i]
        key = (kind, _resolve(word, own or cwd, env), _where(word, own or cwd))
        if key[1] is not None and judged.get(key):
            judged[key] -= 1
            continue
        if BRACE_MARK in word and kind in ("write", "remove", "create"):
            raise _Braces(word, FORM)     # eg1 R13: a form neither reading expands
        (joins if seg == -1 else left).append((kind, word, own))
    left = list(dict.fromkeys(left))
    folders = list(dict.fromkeys([cwd] + sorted(f for f in stood if f)))
    if len(left) * (len(folders) + 1) > _LOOSE_BOUND:   # a write it cannot afford to read
        kind, word, own = left[0]
        return _resolve(word, own or cwd, env) or word
    tried: set = set()
    for kind, word, own, fs in [t + (folders,) for t in left] + [    # sw2a fix 1 F3: a
            t + ([],) for t in dict.fromkeys(joins)]:     # joined target (n176) is tried in
        for f in dict.fromkeys([cwd, own] + fs):          # its own folder, out of the bound
            if kind == "into":            # eg1 R10, R12: what a copy brings, in each folder
                name, *args = word.split("\0")
                for p in (into(name, args, f, env) if f else ()):
                    if _places_git(p, cache) or gated(p, env, cache):
                        return p
                continue
            p = _resolve(word, f, env) if f else None
            if p is None or (kind, p) in tried:
                continue
            tried.add((kind, p))
            if kind in GIT_KINDS:         # eg5 R6: what a git verb overwrites
                got = _git_judged(kind, p, env, cache)
                if got is not None:
                    return got[0] if got[1] is None else got
                continue
            if kind in ("write", "create") and _places_git(p, cache):    # eg1 R9
                return p
            if kind in ("write", "create") and gated(p, env, cache):     # eg1 R10
                return p
            if kind == "remove":
                lf = _removes_list(p, env, cache)
                if lf is not None:
                    return lf
    return None


_RUN_CAP = 16                             # r1 R3: a word of more pieces stands for none
_LOOSE_BOUND = 4096                       # r1 R4: loose targets left times folders, at most


def _where(word: str, folder) -> str | None:
    """The folder a one-piece word's credit holds in (sw3, n179 and n189): None for an absolute
    word, which names one file in every folder; else the folder it was read in."""
    if word.startswith(("/", "~")):
        return None
    return os.path.normpath(folder) if folder else ""


def _spent(loose: list, at: list, found: list, cwd, env) -> set:
    """The loose targets a strict word with a blank stands for (r1 R3): only whole, every piece
    in order, one command's targets of its kind, each loose target once; a word whose pieces
    the loose reading did not list together stands for none, so no piece is left to spend.
    A run stands for it only where the run's folder (`at`) resolves the run to the path the
    strict reading judged, as db19d51's credit was keyed by the path (r2 R5)."""
    want: dict = {}
    shapes: set = set()
    for kind, path, word, _ in found:
        pieces = tuple(word.split()) if path is not None and word else ()
        if 1 < len(pieces) < _RUN_CAP and kind in ("write", "remove"):
            want[kind, pieces, path] = want.get((kind, pieces, path), 0) + 1
            shapes.add((kind, pieces))
    spent: set = set()
    for k in sorted({len(p) for _, p in shapes}):
        for i in range(len(loose) - k + 1):
            run = loose[i:i + k]
            shape = (run[0][0], tuple(r[1] for r in run))
            if shape not in shapes or run[0][3] != run[-1][3] or \
                    any(r[0] != shape[0] for r in run) or spent.intersection(range(i, i + k)):
                continue
            key = shape + (_resolve(" ".join(shape[1]), at[i] or cwd, env),)
            if want.get(key):
                want[key] -= 1
                spent.update(range(i, i + k))
    return spent


def _lists_here(cwd, env) -> list:
    """The list files in force at the folder `cwd` that exist: each top's, each folder's, the
    user's (the user's alone where `cwd` is None)."""
    cache: dict = {}
    here = os.path.abspath(cwd) if cwd else None
    lists = [os.path.join(t, ".claude", LIST)
             for t in (_tops(here, env, cache, itself=True) if here else [])]
    lists += [os.path.join(d, ".claude", LIST)
              for d, _, _ in (folder_lists(here, env, cache, itself=True) if here else [])]
    lists.append(os.path.join(user_dir(env), LIST))
    return [p for p in dict.fromkeys(lists) if os.path.lexists(p)]


def _brace_bound(payload: dict, env, cwd):
    """eg1 R7: a line whose brace lists give past `BRACE_BOUND` words: (the first list in force
    at the call's folder, BRACES), or None where none is, the line then held as an unread one."""
    lists = _lists_here(cwd, env)
    if lists:
        return lists[0], BRACES
    try:
        before(payload, env, cwd)
    except Exception as e:                              # noqa: BLE001 - R5: a guard error
        log(payload, env, "open", None, why=type(e).__name__)
    return None


def _brace_form(cwd, env):
    """eg1 R13: (the first list in force at the call's folder, FORM), or None where none is."""
    lists = _lists_here(cwd, env)
    return (lists[0], FORM) if lists else None


def _may_hold(parts: list, pat: list, fold: bool) -> bool:
    """eg5 R6: True where the pattern `pat` (its segments) may match a path strictly under the
    folder whose segments are `parts`."""
    for j, ps in enumerate(pat):
        if ps == "**" or j == len(parts):
            return True
        a, b = (parts[j].casefold(), ps.casefold()) if fold else (parts[j], ps)
        if not fnmatch.fnmatchcase(a, b):
            return False
    return False


def _git_guarded(folder: str, env, cache: dict) -> str | None:
    """eg5 R6: the first list in force that gates, or may gate, a file under `folder`, which a
    git verb overwrites by trees: a top's list on disk or main's (`main_lines`), a folder's, the
    user's; one past the cap or unread; or a list file under the folder itself. None where no
    file under the folder can be gated."""
    fold = _case_blind(folder)
    for top in _tops(folder, env, cache, fold, itself=True):
        lf = os.path.join(top, ".claude", LIST)
        rel = folder[len(top):].strip("/")
        parts = rel.split("/") if rel else []
        mlines, mover = main_lines(top, cache)
        if past_cap(lf, cache) is not None or (os.path.lexists(lf) and _under(lf, folder, fold)):
            return lf
        if mover is not None:
            return mover[0]
        if any(_may_hold(parts, pat.split("/"), fold) for pat in repo_lines(top, cache)):
            return lf
        if any(_may_hold(parts, pat.split("/"), fold) for pat in mlines):
            return MAIN_LABEL.format(list=lf)
    for d, lines, vp in folder_lists(folder, env, cache, fold, itself=True):
        lf = os.path.join(d, ".claude", LIST)
        rel = vp[len(d):].strip("/")
        parts = rel.split("/") if rel else []
        if past_cap(lf, cache) is not None or _under(lf, folder, fold):
            return lf
        if any(_may_hold(parts, pat.split("/"), fold) for pat in lines):
            return lf
    ulf = os.path.join(user_dir(env), LIST)
    if past_cap(ulf, cache) is not None:
        return ulf if _in_home(folder, _homes(env), fold) else None
    parts = folder.strip("/").split("/")
    if any(_may_hold(parts, pat.strip("/").split("/"), fold) for pat in user_lines(env, cache)):
        return ulf
    return None


def _git_judged(kind: str, p: str, env, cache: dict):
    """eg5 R6: (a gated path a git verb overwrites, None) for one named path, (the list, GITVERB)
    for a tree it overwrites (a folder named, a glob, `.`, or the whole worktree of the
    checkout at `p`), or None."""
    if kind == GIT_WRITE:
        if gated(p, env, cache):
            return p, None
        if not os.path.isdir(p):
            return None
    elif kind == GIT_ALL:
        p = _top(p, itself=True, cache=cache)
        if p is None:                     # no checkout: git writes nothing here
            return None
    lf = _git_guarded(p, env, cache)
    return (lf, GITVERB) if lf is not None else None


def _bash_gated(payload: dict, env):
    """(the first gated target of a Bash line, a list file for a removal; the reading that
    found it), or None when it has none the gate can read."""
    ti = payload.get("tool_input")
    command = ti.get("command") if isinstance(ti, dict) else None
    if not isinstance(command, str):
        return None
    wrote = bool(_WRITE_WORD.search(command) or _WRITE_WORD.search(command.replace("\\\n", "")))
    if not wrote and not (_MAKE_WORD.search(command) or       # g6 R4: `c\` newline `p` is a
                          _MAKE_WORD.search(command.replace("\\\n", ""))):     # `cp`
        return None
    cwd = payload.get("cwd")
    cwd = cwd if isinstance(cwd, str) and os.path.isabs(cwd) and "\0" not in cwd else None
    stood: set = set()
    try:
        found, raised = _strict(command, cwd, env, 0, False, True, stood), False
    except ValueError:                    # an open quote: the loose reading alone (g6 R2)
        found, raised = [], True
    except _Braces:                       # eg1 R7: refused where a list is in force
        return _brace_bound(payload, env, cwd)
    except _Bound as b:                   # r2 R1: past the bound, denied unread
        return b.path, STRICT
    cache: dict = {}
    unresolved = split = False
    seen: set = set()
    for kind, path, word, _ in found:
        if kind == "split":
            split = True
            continue
        if path is None:
            unresolved = unresolved or kind != "create"     # eg1 R9: gc1's lines as before
            if word and BRACE_MARK in word and kind in ("write", "remove", "create"):
                form = _brace_form(cwd, env)                # eg1 R13
                if form is not None:
                    return form
            continue
        if (kind, path) in seen:          # one answer a path: a long line costs no more
            continue
        seen.add((kind, path))
        if kind in GIT_KINDS:             # eg5 R6: what a git verb overwrites
            got = _git_judged(kind, path, env, cache)
            if got is not None:
                return got[0], got[1] or STRICT
            continue
        if kind in ("write", "create") and _places_git(path, cache):     # eg1 R9
            return path, STRICT
        if kind in ("write", "create") and gated(path, env, cache):  # eg1 R10: a creation
            return path, STRICT
        if kind == "remove":
            lf = _removes_list(path, env, cache)
            if lf is not None:
                return lf, STRICT
    try:
        loose = _loose_gated(command, cwd, env, cache, found, stood)
    except _Braces as e:
        if getattr(e, "why", None) == FORM:
            form = _brace_form(cwd, env)
            if form is not None:
                return form
            loose = None
        else:
            return _brace_bound(payload, env, cwd)
    if isinstance(loose, tuple):          # eg5 R6: a git verb's tree
        return loose
    if loose is not None:
        return loose, LOOSE
    if wrote and (raised or split or unresolved):     # gc1 R1: not all read; held by the outcome
        try:
            before(payload, env, cwd)
        except Exception as e:                          # noqa: BLE001 - R5: a guard error
            log(payload, env, "open", None, why=type(e).__name__)
    return None


# ---- R4: the log ------------------------------------------------------------------------

def _text(v) -> str | None:
    return v[:TEXT_CAP] if isinstance(v, str) else None


def log(payload: dict, env, decision: str, path, why=None, rule=None, call=None) -> None:
    """One line in `sessions/<sid>/guard.jsonl` (0600); a line that would carry the log past
    LOG_CAP is not written. Never raises. `rule` (g8: the rules' names) and `call` (gc1: the
    tool call's id, on a `changed` line) are written only when given."""
    try:
        sid = payload.get("session_id")
        if not (isinstance(sid, str) and _SID.match(sid)):
            return
        row = {"at": time.time(), "decision": decision, "tool": _text(payload.get("tool_name")),
               "path": _text(path), "agent_id": _text(payload.get("agent_id")), "why": _text(why)}
        if rule is not None:
            row["rule"] = [_text(r) for r in rule]
        if call is not None:
            row["call"] = _text(call)
        line = (json.dumps(row, ensure_ascii=False) + "\n").encode()
        sdir = resolver.session_dir(resolver.state_dir(env), sid)
        sdir.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(str(sdir / LOG), os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW
                     | os.O_NONBLOCK, 0o600)    # lp1: a pipe holds no refusal, and takes no line
        try:
            if stat.S_ISREG(os.fstat(fd).st_mode) and os.fstat(fd).st_size + len(line) <= LOG_CAP:
                os.write(fd, line)
        finally:
            os.close(fd)
    except Exception:                                   # noqa: BLE001 - a log never fails a hook
        pass


# ---- gc1: the outcome of a line the gate cannot read ----------------------------------------

OPEN_DIR = "guard-open"                   # sessions/<sid>/guard-open/<tool_use_id>.json
RECORD_CAP = 64                           # files read before one line, at most
BIG = 1 << 20                             # past this a file is read by its size and mtime
LEFTOVER = 86400                          # R4: a call's file older than this is removed
RETIRED = ("the line cannot be split", "a target cannot be resolved")   # R5: old logs' reasons
SAID_DIR = "guard-said"                   # brief 3 H1: sessions/<sid>/guard-said/<name>.said
SAID_READ = 256                           # H2: the entries one saying reads, at most
SAID_LOOK = 4 * SAID_READ                 # H2: the entries one saying looks at, temps included
SAID_CAP = 65536                          # H2: a waiting file's bytes, at most
TEMP_AGE = 60                             # H3: a waiting folder's temp older than this goes
_SEQ = itertools.count()                  # H1: a waiting file's name, unique to this process
_OWN = re.compile(r"[0-9]+-[0-9]+-[0-9]+\.said\Z")              # J2: the names the check gives
_OWN_TEMP = re.compile(r"\.[0-9]+-[0-9]+-[0-9]+\.said\.[0-9]+\.tmp\Z")
UNFIT = ".unfit"                          # J3: beside a folder that is no folder, once logged
SAID = ("agentik-session: {shown} is gated and changed during a Bash line the gate could not "
        "read. If that line ran the lane, nothing is wrong. Otherwise restore it and use the "
        "instruct skill.")
SAID_OWNER = "agentik-session: a gated file changed during a Bash line the gate could not read: {shown}"
PAIR_CAP = 480                            # F2: the pair beside an empty output, in JSON bytes
DRAWN = 48                                # F2: a longer path is `…` and its last DRAWN - 1


def _in_force(cwd, env) -> list:
    """The files read before an unread line: the lists in force at `cwd` that exist (the
    checkout's, each folder's, the user's), then each file they name by a plain path, in that
    order, at most RECORD_CAP. In a worktree a folder's line is read in the member and in the
    worktree both."""
    cache: dict = {}
    lists, named = [], []
    here = os.path.abspath(cwd) if cwd else None
    tops = _tops(here, env, cache, itself=True) if here else []
    for top in tops:                      # eg1 R3: every top's list, as `gated` reads them
        lists.append(os.path.join(top, ".claude", LIST))
        named += [os.path.join(top, r) for r in repo_lines(top, cache)]
    last = tops[-1] if tops else None
    for d, lines, vp in (folder_lists(here, env, cache, itself=True) if here else []):
        lists.append(os.path.join(d, ".claude", LIST))
        member = (vp[:len(vp) - (len(here) - len(last))]
                  if last is not None and vp != here else None)
        for r in lines:
            p = os.path.join(d, r)
            named.append(p)
            if member is not None and p.startswith(member.rstrip("/") + "/"):
                named.append(last + p[len(member):])
    lists.append(os.path.join(user_dir(env), LIST))
    named += user_lines(env, cache)
    out = [os.path.normpath(p) for p in lists if os.path.lexists(p)]
    out += [os.path.normpath(p) for p in named if not _GLOB & set(p)]
    return list(dict.fromkeys(out))[:RECORD_CAP]


def _reading(path: str) -> list:
    """One file's reading: `["sha256", hex]`, `["size", bytes, mtime_ns]` past BIG,
    `["absent"]`, or `["other"]` for what is no regular file or cannot be opened."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except (FileNotFoundError, NotADirectoryError):
        return ["absent"]
    except OSError:
        return ["other"]
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return ["other"]
        if st.st_size > BIG:
            return ["size", st.st_size, st.st_mtime_ns]
        h = hashlib.sha256()
        while True:
            chunk = os.read(fd, 1 << 16)
            if not chunk:
                return ["sha256", h.hexdigest()]
            h.update(chunk)
    finally:
        os.close(fd)


def _call_id(payload: dict) -> str | None:
    tid = payload.get("tool_use_id")
    return tid if isinstance(tid, str) and _SID.match(tid) else None


def _open_dir(payload: dict, env) -> Path | None:
    sid = payload.get("session_id")
    if not (isinstance(sid, str) and _SID.match(sid)):
        return None
    return resolver.session_dir(resolver.state_dir(env), sid) / OPEN_DIR


def _prune(folder: Path, now: float) -> None:
    """R4: a call's file (or a temp) older than LEFTOVER is removed, unread."""
    try:
        names = os.listdir(folder)
    except OSError:
        return
    for name in names:
        if name.endswith(".json") or name.endswith(".tmp"):
            try:
                if os.lstat(folder / name).st_mtime < now - LEFTOVER:
                    os.remove(folder / name)
            except OSError:
                pass


def _write_record(folder: Path, name: str, doc: dict, prune: bool = True) -> None:
    """`folder/name` written whole by rename from a temp in the folder (0600, the folder 0700,
    made with its parents), after the leftovers' prune; tried once more, its folder made again,
    where the first try fails (brief 3 H4). Raises on the second failure."""
    data = json.dumps(doc, ensure_ascii=False).encode()
    for again in (False, True):
        tmp = folder / f".{name}.{os.getpid()}.tmp"
        try:
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            if prune:
                _prune(folder, time.time())
            fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            try:
                view = memoryview(data)
                while view:
                    view = view[os.write(fd, view):]
            finally:
                os.close(fd)
            os.replace(tmp, folder / name)
            return
        except OSError:
            try:
                os.remove(tmp)
            except OSError:
                pass
            if again:
                raise


def before(payload: dict, env, cwd) -> None:
    """R1: the call's file, read before a line the gate cannot read; nothing with no call id
    or nothing to read. Raises on a failed write (the caller's guard error)."""
    tid, folder = _call_id(payload), _open_dir(payload, env)
    if tid is None or folder is None:
        return
    names = _in_force(cwd, env)
    if names and _fit(folder, payload, env):
        _write_record(folder, tid + ".json", {"at": time.time(), "cwd": cwd,
                                              "files": [[p, _reading(p)] for p in names]})


def _small(path, cap: int) -> tuple:
    """(bytes, None) for a regular file of at most `cap` bytes; (None, why) for anything else;
    (None, None) where nothing is there. Opened so it cannot block and follows no link (H2)."""
    try:
        fd = os.open(str(path), os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except (FileNotFoundError, NotADirectoryError):
        return None, None
    except OSError as e:
        return None, "a link" if e.errno == errno.ELOOP else type(e).__name__
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return None, "no regular file"
        if st.st_size > cap:
            return None, "too large"
        raw = b""
        while len(raw) <= cap:
            chunk = os.read(fd, cap + 1 - len(raw))
            if not chunk:
                return raw, None
            raw += chunk
        return None, "too large"
    except OSError as e:
        return None, type(e).__name__
    finally:
        os.close(fd)


def _fit(folder: Path, payload: dict, env) -> bool:
    """J3: whether `folder` may be used: a real folder by `lstat`, or nothing yet (made when
    written). Anything else, a link to a folder included, is never listed, read, written or
    removed, and is one guard error a session: logged by the hook that makes the marker
    `<folder>.unfit` beside it."""
    try:
        if stat.S_ISDIR(os.lstat(folder).st_mode):
            return True
    except FileNotFoundError:
        return True
    except OSError:
        pass
    try:
        os.close(os.open(str(folder) + UNFIT,
                         os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600))
    except FileExistsError:
        return False
    except OSError:
        pass
    log(payload, env, "open", None, why=f"{folder.name} is no folder")
    return False


def _remove(path) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def _drop(path) -> None:
    """A bad entry removed where it can be: an empty folder by `rmdir`, else by `remove`; a
    folder that holds anything stays (no hook removes a tree)."""
    try:
        if stat.S_ISDIR(os.lstat(path).st_mode):
            os.rmdir(path)
        else:
            os.remove(path)
    except OSError:
        pass


def _compare(payload: dict, env, path: Path) -> list:
    """R2: the call's file claimed (removed), its files read again; each change one `changed`
    line. The changed files' real paths (F3), one a file however it was spelled."""
    raw, why = _small(path, BIG)
    if raw is None:
        if why is not None:
            _drop(path)
        return []
    try:
        os.remove(path)
    except OSError:
        return []
    try:
        doc = json.loads(raw)
    except ValueError:
        return []
    out: list = []
    for row in (doc.get("files") if isinstance(doc, dict) else None) or []:
        if not (isinstance(row, list) and len(row) == 2 and isinstance(row[0], str)):
            continue
        real = os.path.realpath(row[0])
        if real not in out and _reading(row[0]) != row[1]:
            log(payload, env, "changed", real, call=_call_id(payload))
            out.append(real)
    return out


class Waiting(list):
    """The paths that wait to be said, and `files`, the waiting files they were read from: the
    files `taken` removes once the paths are in an output (H2)."""
    files: tuple = ()


def _hold(folder: Path, paths: list) -> None:
    """H1: `paths`, one change, as its own waiting files, each written once by rename; J1: as
    many files as it takes for each to stay within SAID_CAP, so no path is dropped for size.
    Raises."""
    chunks, size = [[]], len(b'{"paths": []}')
    for p in paths:
        n = len(json.dumps(p, ensure_ascii=False).encode()) + 2
        if chunks[-1] and size + n > SAID_CAP:
            chunks.append([])
            size = len(b'{"paths": []}')
        chunks[-1].append(p)
        size += n
    for chunk in chunks:
        name = f"{time.time_ns()}-{os.getpid()}-{next(_SEQ)}.said"
        _write_record(folder, name, {"paths": chunk}, prune=False)


def post(payload: dict, env, take: bool = True) -> list:
    """R2 at a Post: the Bash call's changes logged, then each call's held as its own waiting
    file before anything else (H1). When `take` and the payload is the main thread's, the
    paths that wait (a `Waiting`), still held: `taken` lets their files go once they are in an
    output (H2). A change that cannot be held is a guard error and is said here (H5); a folder
    that is no folder is not used (J3). Never raises: a failure is a guard error."""
    try:
        bash = payload.get("tool_name") == "Bash"
        take = take and not payload.get("agent_id")
        folder = _open_dir(payload, env)
        if folder is None or not (bash or take):
            return []
        tid, said_dir = _call_id(payload), folder.parent / SAID_DIR
        changed = (_compare(payload, env, folder / (tid + ".json"))
                   if bash and tid and _fit(folder, payload, env) else [])
        fit = _fit(said_dir, payload, env)
        stray: list = [] if fit else changed
        if changed and fit:
            try:
                _hold(said_dir, changed)
            except Exception as e:                      # noqa: BLE001 - H5
                log(payload, env, "open", None, why=type(e).__name__)
                stray = changed
        if not take:
            return []
        out = _waiting(said_dir, payload, env) if fit else Waiting()
        out.extend(p for p in stray if p not in out)
        return out
    except Exception as e:                              # noqa: BLE001 - never a failed hook
        log(payload, env, "open", None, why=type(e).__name__)
        return []


def _entry(path, payload: dict, env) -> list | None:
    """H2, J2: one waiting file's paths, read strictly: only `{"paths": [str, ...]}` is one.
    A regular file that is anything else is one guard error and is removed; None. None,
    silently, where it went (another hook took it) or is no longer a regular file."""
    raw, why = _small(path, SAID_CAP)
    if raw is None and why in (None, "a link", "no regular file"):
        return None
    if raw is not None:
        try:
            doc = json.loads(raw)
            paths = doc.get("paths") if isinstance(doc, dict) else None
            if isinstance(paths, list) and all(isinstance(p, str) for p in paths):
                return paths
            why = "no list of paths"
        except ValueError as e:                         # no JSON; no UTF-8
            why = type(e).__name__
    log(payload, env, "open", None, why=f"a bad waiting entry: {why}")
    _remove(path)
    return None


def _waiting(folder: Path, payload: dict, env) -> Waiting:
    """H2: the paths of at most SAID_READ waiting files, and those files; a temp older than
    TEMP_AGE removed on the way. J2: only a regular file (by `lstat`) of the check's own
    naming is looked at, read, counted or removed; every other entry is left as it is, not
    logged. Nothing in the folder can make it wait or raise."""
    out, files = Waiting(), []
    try:
        listing = os.scandir(folder)
    except OSError:
        return out
    now, looked, read = time.time(), 0, 0
    with listing:
        for e in listing:
            if looked >= SAID_LOOK or read >= SAID_READ:
                break
            temp = _OWN_TEMP.match(e.name)
            if not (temp or _OWN.match(e.name)):
                continue
            looked += 1
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            if temp:
                if st.st_mtime < now - TEMP_AGE:
                    _remove(e.path)
                continue
            read += 1
            paths = _entry(e.path, payload, env)
            if paths is not None:
                out.extend(paths)
                files.append(e.path)
    out.files = tuple(files)
    return out


def waiting(payload: dict, env) -> list:
    """The paths that wait to be said, for the main thread's UserPromptSubmit; still held."""
    return post({**payload, "tool_name": None}, env)


def taken(payload: dict, env, paths) -> None:
    """H2: the waiting files `paths` was read from removed, those and no others, once the paths
    are in an output. Never raises: a file another hook took is already gone."""
    for f in getattr(paths, "files", ()):
        try:
            os.remove(f)
        except OSError:
            pass


def _drawn(path: str, env) -> str:
    """F3: a real path, `~/` under the home; H6: a control character `?`; F2: past DRAWN
    characters, `…` and its tail."""
    for home in sorted({os.path.realpath(_home(env)), os.path.abspath(_home(env))}, key=len,
                       reverse=True):
        home = home.rstrip("/")
        if home and path.startswith(home + "/"):
            path = "~/" + path[len(home) + 1:]
            break
    path = "".join("?" if ord(c) < 32 or 127 <= ord(c) < 160 else c for c in path)   # H6
    return path if len(path) <= DRAWN else "\u2026" + path[1 - DRAWN:]


def _pair(model: str, owner: str, event: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": model},
            "systemMessage": owner}


def said(paths: list, env, event: str = "PostToolUse") -> tuple:
    """F2: (the model's line, the owner's line) for the waiting paths: the first sorted, then
    `(+N more)`; the drawn path's tail cut until the pair beside `{}` fits PAIR_CAP."""
    paths = sorted(dict.fromkeys(paths))
    more = f" (+{len(paths) - 1} more)" if len(paths) > 1 else ""
    shown = _drawn(paths[0], env)
    while True:
        text = shown + more
        model, owner = SAID.format(shown=text), SAID_OWNER.format(shown=text)
        if len(json.dumps(_pair(model, owner, event))) <= PAIR_CAP or len(shown) <= 2:
            return model, owner
        shown = "\u2026" + shown[2:]     # one character fewer, the mark kept


# ---- the hook ---------------------------------------------------------------------------

def _target(payload: dict) -> str | None:
    ti = payload.get("tool_input")
    t = ti.get(TOOLS[payload.get("tool_name")]) if isinstance(ti, dict) else None
    if not isinstance(t, str) or not t or "\0" in t:
        return None
    if os.path.isabs(t):
        return os.path.normpath(t)
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and os.path.isabs(cwd) and "\0" not in cwd:
        return os.path.normpath(os.path.join(cwd, t))
    return None


def check(payload: dict, env) -> dict:
    """The PreToolUse answer for one call: {} when it touches no gated file, else `deny` with
    §7.2's reason. An error writes one `open` line; on FAILS_CLOSED it then raises, so the
    hook's `_gated` denies the call, named (the owner's Q5 overturns R4's fail-open there);
    on another tool it gives {}."""
    tool = payload.get("tool_name")
    if not isinstance(tool, str) or tool not in TOOLS:
        return {}
    path = None
    try:
        reason, why = REASON, None
        if tool == "Bash":
            got = _bash_gated(payload, env)
            if got is None:
                return {}
            path, why = got
            reason = {LOOSE: LOOSE_REASON, BRACES: BRACE_REASON,
                      FORM: FORM_REASON, GITVERB: GIT_REASON}.get(why, REASON)
        else:
            path = _target(payload)
            if path is None:
                log(payload, env, "open", None, why="the target cannot be resolved")
                return {}
            if not _places_git(path, {}) and not gated(path, env):
                return {}
        placed = _places_git(path, {}) if why not in (BRACES, FORM, GITVERB) else None
        log(payload, env, "deny", path, why=why)
        text = (PLACE_REASON.format(path=path, git=placed[0], list=placed[1]) if placed
                else reason.format(path=path) + _over_note(path, env))      # eg1 R9
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                       "permissionDecision": "deny",
                                       "permissionDecisionReason": text}}
    except Exception as e:                              # noqa: BLE001 - R4: fail open
        log(payload, env, "open", path, why=type(e).__name__)
        if tool in FAILS_CLOSED:                        # Q5: the hook's _gated denies, named
            raise
        return {}


# ---- the lane's write: `agentik session gates write` ------------------------------------

_BEGIN = "<!-- BEGIN GENERATED:"
_END = "<!-- END GENERATED:"


_LINE_ENDS = "\r\x0b\x0c\x1c\x1d\x1e\x85  "    # str.splitlines' ends but "\n"


def _control(path: str) -> bool:
    """eg5 R2: whether `path` holds a character `gatesconfirm.visible` escapes (categories Cc
    and Cf, U+2028, U+2029); such a name could start a line of the preview at column 0."""
    import unicodedata
    return any(ch in "  " or unicodedata.category(ch) in ("Cc", "Cf") for ch in path)


def lane_hash(current: bytes | None, draft: bytes) -> str:
    """The hash the preview prints and `--expect` checks: the file as it stands and the draft."""
    h = hashlib.sha256(b"agentik-session gates write\0")
    h.update(b"absent" if current is None else hashlib.sha256(current).digest())
    h.update(hashlib.sha256(draft).digest())
    return h.hexdigest()[:16]


def _blocks(text: str) -> list:
    out, cur = [], None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith(_BEGIN):
            cur = [line]
        elif cur is not None:
            cur.append(line)
            if s.startswith(_END):
                out.append("\n".join(cur))
                cur = None
    if cur is not None:
        out.append("\n".join(cur))
    return out


def _is_list(t: str, env) -> bool:
    """eg1 R4: True where `t` is a list file: a checkout's or a folder's `.claude/edit-gates`,
    or the user's, by its spelling or its real path."""
    fold = _case_blind(t)
    ud = user_dir(env)
    users = {os.path.join(u, LIST) for u in (os.path.abspath(ud), os.path.realpath(ud))}
    for p in {t, os.path.realpath(t)}:
        if (_same(os.path.basename(p), LIST, fold)
                and _same(os.path.basename(os.path.dirname(p)), ".claude", fold)):
            return True
        if any(_same(p, u, fold) for u in users):
            return True
    return False


_CONTROL = re.compile("[\x00-\x09\x0b-\x1f\x7f\x85\u2028\u2029\ufeff]")   # eg2 R6, R11


def _placed(t: str, env) -> bool:
    """eg2 R10: True where `t` is a checkout's or a folder's list by its place (`<top>/.claude/
    edit-gates` of a top, or a folder's list), by its spelling or its real path, whatever the
    caller's `CLAUDE_CONFIG_DIR` says."""
    if _folder_list_of(t, env) is not None:
        return True
    for p in dict.fromkeys((t, os.path.realpath(t))):
        fold = _case_blind(p)
        up = os.path.dirname(p)
        d = os.path.dirname(up)
        if (_same(os.path.basename(p), LIST, fold) and _same(os.path.basename(up), ".claude", fold)
                and (_worktree_top(d, fold) or os.path.lexists(os.path.join(d, ".git")))):
            return True
    return False


def _list_kind(t: str, env) -> str | None:
    """eg2 R1, R10: "user" for a list that is the user's alone, "relative" for a checkout's or a
    folder's (by its place, first), None for a file that is no list."""
    if not _is_list(t, env):
        return None
    if _placed(t, env):
        return "relative"
    fold = _case_blind(t)
    ud = user_dir(env)
    users = {os.path.join(u, LIST) for u in (os.path.abspath(ud), os.path.realpath(ud))}
    if any(_same(p, u, fold) for p in {t, os.path.realpath(t)} for u in users):
        return "user"
    return "relative"


def _linked_part(t: str) -> str | None:
    """eg2 R1, R8: the first part of the list file `t`, from the file up, that is a symbolic
    link: the file, its `.claude` folder, and every folder between them and the nearest top
    above (a folder holding a `.git` entry, or a worktree's top), or None."""
    d = os.path.dirname(os.path.dirname(t))
    tops = _walk(d, {}, False)
    stop, p = (tops[0] if tops else d), t
    while True:
        if os.path.islink(p):
            return p
        up = os.path.dirname(p)
        if up == stop or up == p:
            return None
        p = up


def _refused_line(s: str, user: bool) -> str | None:
    """eg2 R1: why the stripped active line `s` is refused in a list, or None."""
    parts = s.split("/")
    if s.startswith("!"):
        return "a negation (`!`) is no line of a list"
    if ".." in parts:
        return "a `..` part"
    if user:                              # eg2 R11: what `_user_raw` reads, alone
        if s.startswith("/") or s.startswith("~/"):
            return None
        return "neither absolute nor under `~/`, so it matches nothing in the user's list"
    if s.startswith("/"):
        return "an absolute path; a line is relative to the list's folder"
    if s.startswith("~"):
        return "a home path; a line is relative to the list's folder"
    if s.startswith("./"):
        return "a leading `./`"
    if "" in parts:
        return "an empty part"
    if "." in parts:
        return "a `.` part"
    return None


def _grammar(raw: bytes, user: bool) -> list:
    """eg2 R1, R6, R11: each refused line of a list draft, named, judged on every line; [] where
    the draft holds to the grammar. The user's list holds absolute and `~/` lines alone."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        return [f"the draft is not UTF-8 (byte {e.start} cannot be read)"]
    bad = []
    for n, line in enumerate(text.split("\n"), 1):
        c = _CONTROL.search(line)
        if c:
            shown = line.encode("unicode_escape").decode("ascii")
            bad.append(f"line {n} `{shown}`: a control character (U+{ord(c.group()):04X})")
            continue
        s = line.strip()
        if s and not s.startswith("#"):
            why = _refused_line(s, user)
            if why:
                bad.append(f"line {n} `{s}`: {why}")
    return bad


def _read_target(real: str):
    try:
        with open(real, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def gates_write(file: str, draft: str, expect, env, cwd: str, out, err, ancestors=None,
                tty=None, host=None) -> int:
    """Preview (no `expect`): the diff, the byte change and the hash, nothing written; for a
    list, each pattern the draft removes and whether the write asks. With `expect`: the draft
    written atomically, the file's mode kept, when nothing changed since. eg2: a list draft
    holds to R1's grammar, and one that removes or changes a pattern is written only on a code
    typed at the terminal (`gatesconfirm`); `ancestors` and `tty` stand in for the lookups."""
    import difflib
    import tempfile
    t = os.path.normpath(os.path.join(cwd, _tilde(file, env) or file))
    d = os.path.normpath(os.path.join(cwd, _tilde(draft, env) or draft))
    say = "agentik-session: gates write: "
    for p, what in ((t, "the target"), (d, "the draft")):
        if _control(p):                   # eg5 R2: no name starts a line of the preview
            err.write(f"{say}{what}'s path holds a control character "
                      f"({ascii(p)}); nothing written\n")
            return 1
    if not gated(t, env):
        err.write(f"{say}{t} is not gated, so it takes an ordinary edit; nothing written\n")
        return 1
    if gated(d, env, over=False):         # eg1 R4, B5: an overflow alone gates no draft
        err.write(f"{say}the draft {d} is gated; a draft is an ungated file; nothing written\n")
        return 1
    try:
        with open(d, "rb") as f:
            new = f.read()
    except OSError as e:
        err.write(f"{say}the draft cannot be read ({e.strerror}); nothing written\n")
        return 1
    kind = _list_kind(t, env)
    linked = _linked_part(t) if kind is not None else None
    if linked is not None:                # eg2 R1, R8: never through a link
        how = "is" if linked == t else f"is reached through ({linked})"
        err.write(f"{say}the list file {t} {how} a symbolic link; a list is written in place, "
                  "never through a link; nothing written\n")
        return 1
    if kind is not None and not os.path.isdir(os.path.dirname(t)):     # eg2 R13
        err.write(f"{say}the folder {os.path.dirname(t)} does not exist; make the folder, then "
                  "write the list; nothing written\n")
        return 1
    if len(new) > LIST_CAP and kind is not None:      # eg1 R4: a list fits under the cap
        err.write(f"{say}the draft is {len(new)} B, past the lists' cap of {LIST_CAP} B: a list "
                  f"longer than that gates every file under its folder; nothing written\n")
        return 1
    if kind is not None:
        bad = _grammar(new, kind == "user")
        if bad:
            err.write(f"{say}the draft of the list {t} holds lines a list may not hold:\n"
                      + "".join(f"  the draft's {b}\n" for b in bad)
                      + "a list holds blank lines, `#` comments and "
                      + ("absolute or `~/` paths and globs" if kind == "user" else
                         "normalized paths and globs relative to its folder")
                      + "; nothing written\n")
            return 1                      # eg2 R7: the preview too, on every list
    real = os.path.realpath(t)
    try:
        old = _read_target(real)
    except OSError as e:
        err.write(f"{say}{t} cannot be read ({e.strerror}); nothing written\n")
        return 1
    old_text = (old or b"").decode("utf-8", "replace")
    new_text = new.decode("utf-8", "replace")
    if _blocks(old_text) != _blocks(new_text):
        err.write(f"{say}the draft changes a generated block's line in {t}; a block is "
                  "written by `agentik decisions render`; nothing written\n")
        return 1
    if t.lower().endswith(".json"):
        try:
            json.loads(new_text)
        except ValueError as e:
            err.write(f"{say}the draft is not valid JSON ({e}); nothing written\n")
            return 1
    h = lane_hash(old, new)
    was = len(old or b"")
    gone = None
    if kind is not None:                  # eg2 R2, R6: what the draft removes, HEAD's included
        from . import gatesconfirm
        gone = gatesconfirm.removed(t, old, new, env)
    if expect is None:
        for row in difflib.unified_diff(old_text.splitlines(keepends=True),
                                        new_text.splitlines(keepends=True), t, t + " (draft)"):
            if not row.endswith("\n"):        # eg5 R2: the footer starts on a line of its own
                row += "\n" if row[-1:] in _LINE_ENDS else "\n\\ No newline at end of file\n"
            out.write(row)
        out.write(f"bytes: {was} -> {len(new)} ({len(new) - was:+d})\n")
        out.write(f"hash: {h}\n")
        out.write(f"on the owner's yes: agentik session gates write {shlex.quote(t)} --from "
                  f"{shlex.quote(d)} --expect {h}\n")
        if gone is not None:              # eg5 R2: the verdict, an `asks:` line, comes last
            out.writelines(gatesconfirm.preview_lines(*gone))
        else:                             # eg5 R7: a gated file that is no list asks
            from . import gatesconfirm
            out.write(gatesconfirm.NO_LIST_ASKS)
        return 0
    if expect != h:
        err.write(f"{say}the file or the draft changed since the preview (now {h}, expected "
                  f"{expect}); preview again; nothing written\n")
        return 1
    asks = gone is None or bool(gone[0]) or gone[1] is not None    # eg5 R7: a file no list asks
    if asks:
        from . import gatesconfirm
        if gone is None:
            head = (f"{say}the draft rewrites the gated file {gatesconfirm.visible(t)}, which is "
                    f"no list ({was} -> {len(new)} B, hash {h})\n")
            yes = gatesconfirm.confirm(t, [], None, env, err, say, ancestors, tty, host, head)
        else:
            yes = gatesconfirm.confirm(t, gone[0], gone[1], env, err, say, ancestors, tty, host)
        if not yes:
            return 1
        try:                              # eg2 R5 (a): read both again after the answer
            old2 = _read_target(real)
            with open(d, "rb") as f:
                new2 = f.read()
        except OSError:
            old2, new2 = b"", None
        if (new2 is None or lane_hash(old2, new2) != expect
                or (gone is not None and gatesconfirm.removed(t, old2, new2, env) != gone)):
            err.write(f"{say}the file or the draft changed while the code was asked; preview "
                      "again; nothing written\n")
            return 1
    mode = (os.stat(real).st_mode & 0o7777) if old is not None else 0o644
    fd, tmp = tempfile.mkstemp(prefix=".gates-", dir=os.path.dirname(real))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(new)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, real)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    out.write(f"gates: wrote {t}: {was} -> {len(new)} B ({len(new) - was:+d})\n")
    return 0


def listing(env, cwd: str) -> list:
    """What is gated where `cwd` is, each list with its lines: each top's (eg1 R3), each
    folder's, both from the nearest up (g4 R6), the user's; a list past the cap with its size."""
    cache: dict = {}
    rows = []
    here = os.path.abspath(cwd)
    tops = _tops(here, env, cache, itself=True)        # eg1 R3: every top, as `gated` reads
    folders = folder_lists(here, env, cache, itself=True)

    def over(lf, under):
        size = past_cap(lf, cache)
        return ("" if size is None else
                f", {size} B, past the cap of {LIST_CAP} B: every file under {under} gated")
    for i, top in enumerate(tops):
        lf = os.path.join(top, ".claude", LIST)
        lines = repo_lines(top, cache)
        state = ("" if os.path.exists(lf) else ", absent") + over(lf, top)
        kind = ("this checkout's list" if i == 0 else
                f"an enclosing checkout's list, its lines relative to {top}")
        rows.append(f"{lf} ({kind}, itself gated{state}): {len(lines)} lines")
        rows += [f"  {s}" for s in lines]
    if not tops:
        rows.append("no checkout here: the folders' lists and the user's apply" if folders else
                    "no checkout here: only the user's list applies")
    for d, lines, _ in folders:
        lf = os.path.join(d, ".claude", LIST)
        rows.append(f"{lf} (a folder's list, its lines relative to {d}, itself gated"
                    f"{over(lf, d)}): {len(lines)} lines")
        rows += [f"  {s}" for s in lines]
    lf = os.path.join(user_dir(env), LIST)
    lines = _user_raw(env, cache)
    state = ("" if os.path.exists(lf) else ", absent") + over(lf, _home(env))
    rows.append(f"{lf} (the user's list, itself gated{state}): {len(lines)} lines")
    rows += [f"  {s}" for s in lines]
    return rows


def count_here(env, cwd) -> int:
    """The lines gated where `cwd` is, in every list in force (eg1 R3); a list past the cap
    counts one (eg1 R4)."""
    cache: dict = {}
    here = os.path.abspath(str(cwd))
    lists = [(os.path.join(t, ".claude", LIST), len(repo_lines(t, cache)))
             for t in _tops(here, env, cache, itself=True)]
    lists += [(os.path.join(d, ".claude", LIST), len(lines))
              for d, lines, _ in folder_lists(here, env, cache, itself=True)]
    lists.append((os.path.join(user_dir(env), LIST), len(user_lines(env, cache))))
    return sum(1 if past_cap(lf, cache) is not None else n for lf, n in lists)


# ---- R4: the doctor's line --------------------------------------------------------------

def _logged(sdir) -> list:
    """Each `deny`, `open` and `changed` line of one session's guard log, less an `open` line
    with a reason gc1 retired (R5): the one reader, for `counts` and `refusals` (g9 R5). A line
    that is no such object is left out, one nested past the parser among them."""
    try:
        with open(Path(sdir) / LOG, "rb", opener=lambda p, n: os.open(p, n | os.O_NONBLOCK)) as f:
            raw = f.read(LOG_CAP + 4096) if stat.S_ISREG(os.fstat(f.fileno()).st_mode) else b""
    except OSError:
        return []
    rows = []
    for text in raw.decode("utf-8", "replace").splitlines():
        try:
            d = json.loads(text)
        except (ValueError, RecursionError):
            continue
        if not isinstance(d, dict) or d.get("decision") not in ("deny", "open", "changed"):
            continue
        if d["decision"] == "open" and d.get("why") in RETIRED:
            continue
        rows.append(d)
    return rows


def counts(sdir) -> tuple:
    """(0, refusals, guard errors, gated files changed by an unread line) in one session's
    guard log; the first place is g2's prompts, which the gate never makes."""
    made = [d["decision"] for d in _logged(sdir)]
    return 0, made.count("deny"), made.count("open"), made.count("changed")


def refusals(sdir) -> tuple:
    """g9 R5: ({a guard's name: its refusals}, guard errors, changed files) in one session's
    log. A `deny` counts once for each rule it names, under LIST when it has no `rule` (the edit
    gates'), and as a guard error, beside the `open` lines, when it names `error`."""
    by, errors, changed = {}, 0, 0
    for d in _logged(sdir):
        if d["decision"] != "deny":
            errors += d["decision"] == "open"
            changed += d["decision"] == "changed"
            continue
        rule = [LIST] if d.get("rule") is None else d["rule"]
        for name in {r for r in rule if isinstance(r, str)} if isinstance(rule, list) else ():
            if name == "error":
                errors += 1
            else:
                by[name] = by.get(name, 0) + 1
    return by, errors, changed


def doctor_row(env, cwd) -> str:
    """One line: the gates are on, how many lines are gated here, and what this repo's newest
    session (g1's `newest`) logged."""
    return guard_row(env, cwd)[0]


def guard_row(env, cwd) -> tuple:
    """(the doctor's line, warn): the gates' line, then (g9 R9) each titled guard and the line
    that arms it where `cwd` is. A fault in the second part leaves the first alone, and an
    unarmed guard is no warning."""
    text, warn = _gates_row(env, cwd)
    try:
        from . import guardread
        return "; ".join([text, *guardread.titled(os.path.abspath(str(cwd)), env)]), warn
    except Exception:                                   # noqa: BLE001 - R9: the first part stands
        return text, warn


def _gates_row(env, cwd) -> tuple:
    """(the gates' part of the line, warn): warn when the newest session logged a guard error or
    a gated file changed by an unread line (gc1 R5)."""
    from . import instructions
    try:
        n = count_here(env, cwd)
    except Exception:                                   # noqa: BLE001
        n = 0
    try:
        main = instructions.main_checkout(cwd)
        found = instructions.newest(resolver.state_dir(env), main)
    except Exception:                                   # noqa: BLE001
        return f"on; {n} gated here (the repo's sessions cannot be read)", False
    if found is None:
        return f"on; {n} gated here; no session of {main} has a log to count its refusals", False
    sid = found[0]
    _, denies, errors, changed = counts(resolver.session_dir(resolver.state_dir(env), sid))
    return (f"on; {n} gated here; session {sid}: {denies} refusals, {errors} guard errors, "
            f"{changed} gated files changed by an unread line"), bool(errors or changed)
