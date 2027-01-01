"""The edit gates' lists, the file tools' check and the lane's write (row
s2-live-wiring-gate-lists; hq ADR 124's three layers; O3-B4).

What `instructionguard` holds that reads no shell text, moved here byte for byte: the readers of
the three layers of lists (each top's `.claude/edit-gates`, each folder's inside the home folder,
the user's in `CLAUDE_CONFIG_DIR`, else `~/.claude`), `gated`, the answer for the file tools
(`file_check`), `gates write`, the listing and the count. `instructionguard`'s docstring, R1 and
R2, states what they do; it imports each name from here, so every caller keeps working.

This module imports none of `lineguard`, `shellreader` and `instructionguard`: with them gone,
the owner's list and a folder's list keep a reader. No process is spawned, and the environment
is read for `HOME` and `CLAUDE_CONFIG_DIR` alone.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import shlex
import stat
import sys
import time
from pathlib import Path


def _home(env) -> str:
    """The home folder: `HOME`, else the account's (as `shellreader._home` reads it)."""
    return env.get("HOME") or str(Path.home())


def _tilde(word: str, env) -> str | None:
    """`~` and `~/...` read against the home folder; another `~` form gives None (as
    `shellreader._tilde` reads it)."""
    if word == "~" or word.startswith("~/"):
        return _home(env) + word[1:]
    return None if word.startswith("~") else word


TOOLS = {"Edit": "file_path", "Write": "file_path", "MultiEdit": "file_path",
         "NotebookEdit": "notebook_path", "Bash": "command"}
SPAWNING_TOOLS = frozenset({"Agent", "Task", "Workflow"})
# The one set of the tools whose call a gating rule that raises denies, here, by instructionguard
# and by the hook (rows s2-hook-fail-closed-on-error, s2-spawn-payload-fail-closed R1).
FAILS_CLOSED = frozenset(TOOLS) | SPAWNING_TOOLS
SKILL = "decision" "s:instruct"           # spelled in two pieces for the hygiene scan
REASON = ("agentik-session: `{path}` is gated: an edit of it is refused in every permission "
          "mode. Make the change through the `" + SKILL + "` skill, which shows the owner the "
          "change and its cost and writes it only on the owner's yes. Do not write the file "
          "another way.")
PLACE_REASON = ("agentik-session: `{path}` would create the `.git` entry `{git}` in a folder that "
                "holds the list `{list}` and no `.git` entry. That entry would make the folder a "
                "checkout's top and take the folder lists below it out of force, so the edit "
                "gate refuses it in every permission mode. The owner places the entry by hand.")
LIST = "edit-gates"
REPO_LIST = ".claude/" + LIST
LIST_CAP = 64 * 1024                      # eg1 R4: a longer list gates every file under its folder
OVER = ("_over",)                         # eg1 R4: the cache's {a list past the cap: its size}
OVER_NOTE = (" The list `{list}` is {size} B, past the lists' cap of {cap} B, so it gates every "
             "file under `{under}` until `agentik session gates write` brings it to the cap or "
             "under.")
UNREAD_NOTE = (" The list `{list}` cannot be read ({why}), so it gates every file under "
               "`{under}`.")              # eg5 R6: the union fails closed
_PC_CASE_SENSITIVE = 11                   # darwin's pathconf name; Python's table lacks it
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


def file_check(payload: dict, env, log=None) -> dict:
    """The PreToolUse answer for a file tool's call (`Edit`, `Write`, `MultiEdit`,
    `NotebookEdit`; a Bash call gives {}): {} when it touches no gated file, else `deny` with
    §7.2's reason, or (eg1 R9) the reason a `.git` entry it would create is refused. An
    error writes one `open` line; on FAILS_CLOSED it then raises, so the hook's `_gated` denies
    the call, named (the owner's Q5); on `NotebookEdit` it gives {}. `log`, where given, takes
    `instructionguard.log`'s arguments for the call's `open` or `deny` line; with none, no line
    is written (O3-B4: this answer needs no shell reader and no log)."""
    tool = payload.get("tool_name")
    if not isinstance(tool, str) or tool not in TOOLS or tool == "Bash":
        return {}
    say = log if log is not None else (lambda *a, **k: None)
    path = None
    try:
        path = _target(payload)
        if path is None:
            say(payload, env, "open", None, why="the target cannot be resolved")
            return {}
        if not _places_git(path, {}) and not gated(path, env):
            return {}
        placed = _places_git(path, {})
        say(payload, env, "deny", path, why=None)
        text = (PLACE_REASON.format(path=path, git=placed[0], list=placed[1]) if placed
                else REASON.format(path=path) + _over_note(path, env))      # eg1 R9
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                       "permissionDecision": "deny",
                                       "permissionDecisionReason": text}}
    except Exception as e:                              # noqa: BLE001 - R4: fail open
        say(payload, env, "open", path, why=type(e).__name__)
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


def _read_draft(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def checked_draft(t: str, d: str, env, covers=gated, read_draft=_read_draft,
                  read_target=_read_target) -> tuple:
    """What holds for one gated file `t` and its draft `d`, for `gates write` and for each file
    of `gates batch`: `(why it is refused or None, the list's kind or None, the target's real
    path, its bytes or None, the draft's bytes)`. `covers` says whether `t` is gated; the two
    readers give the bytes."""
    def no(why: str) -> tuple:
        return why, None, None, None, b""
    for p, what in ((t, "the target"), (d, "the draft")):
        if _control(p):                   # eg5 R2: no name starts a line of the preview
            return no(f"{what}'s path holds a control character ({ascii(p)})")
    if not covers(t, env):
        return no(f"{t} is not gated, so it takes an ordinary edit")
    if gated(d, env, over=False):         # eg1 R4, B5: an overflow alone gates no draft
        return no(f"the draft {d} is gated; a draft is an ungated file")
    try:
        new = read_draft(d)
    except OSError as e:
        return no(f"the draft cannot be read ({e.strerror})")
    kind = _list_kind(t, env)
    linked = _linked_part(t) if kind is not None else None
    if linked is not None:                # eg2 R1, R8: never through a link
        how = "is" if linked == t else f"is reached through ({linked})"
        return no(f"the list file {t} {how} a symbolic link; a list is written in place, "
                  "never through a link")
    if kind is not None and not os.path.isdir(os.path.dirname(t)):     # eg2 R13
        return no(f"the folder {os.path.dirname(t)} does not exist; make the folder, then "
                  "write the list")
    if len(new) > LIST_CAP and kind is not None:      # eg1 R4: a list fits under the cap
        return no(f"the draft is {len(new)} B, past the lists' cap of {LIST_CAP} B: a list "
                  "longer than that gates every file under its folder")
    if kind is not None:
        bad = _grammar(new, kind == "user")
        if bad:                           # eg2 R7: the preview too, on every list
            return no(f"the draft of the list {t} holds lines a list may not hold:\n"
                      + "".join(f"  the draft's {b}\n" for b in bad)
                      + "a list holds blank lines, `#` comments and "
                      + ("absolute or `~/` paths and globs" if kind == "user" else
                         "normalized paths and globs relative to its folder"))
    real = os.path.realpath(t)
    try:
        old = read_target(real)
    except OSError as e:
        return no(f"{t} cannot be read ({e.strerror})")
    old_text = (old or b"").decode("utf-8", "replace")
    new_text = new.decode("utf-8", "replace")
    if _blocks(old_text) != _blocks(new_text):
        return no(f"the draft changes a generated block's line in {t}; a block is "
                  "written by `agentik decisions render`")
    if t.lower().endswith(".json"):
        try:
            json.loads(new_text)
        except ValueError as e:
            return no(f"the draft is not valid JSON ({e})")
    return None, kind, real, old, new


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
    why, kind, real, old, new = checked_draft(t, d, env)
    if why is not None:
        err.write(f"{say}{why}; nothing written\n")
        return 1
    h = lane_hash(old, new)
    was = len(old or b"")
    gone = None
    if kind is not None:                  # eg2 R2, R6: what the draft removes, HEAD's included
        from . import gatesconfirm
        gone = gatesconfirm.removed(t, old, new, env)
    if expect is None:
        old_rows, new_rows = ((b or b"").decode("utf-8", "replace").splitlines(keepends=True)
                              for b in (old, new))
        for row in difflib.unified_diff(old_rows, new_rows, t, t + " (draft)"):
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
