"""The owner's yes for `gates write` on a list file (packet eg2-gates-write, R2, R5, R6).

R2: a list draft is written unconfirmed only where every active pattern of the current file,
and of `HEAD`'s copy where the file is tracked in a checkout, is in the draft (`removed`). Any
other draft is written only on an answer typed at the terminal (`confirm`). No flag or variable
stands in for that answer.

R5: the prompt, with a code of six characters drawn fresh from `secrets`, goes to `/dev/tty`
alone, never to stdout or stderr; the answer is that code, in one attempt. Before any prompt
the confirmation is refused where the process runs inside a Claude Code session: its
environment holds `CLAUDECODE` or `CLAUDE_CODE_SESSION_ID`, or an ancestor process up to pid 1
has the base name `claude`, compared with case folded (R13). This guards against drift in a
session a person drives, not against a hostile process of the same user: one outside the
session's process tree and environment that makes a terminal or drives one a person has open
can still answer itself (RUNBOOK's open classes).

R6, R8, R9: `HEAD`'s copy is looked for in every checkout the list is in, from its path as typed
and from its real path (each folder above it holding a `.git` entry, git kept from looking above
that folder); in each, the copy is the entry `HEAD`'s tree holds at the list's path from that
top, matched with case folded where the volume folds case, and every copy found counts. git is
run by a fixed absolute path (`GITS`) with an environment built from nothing (`_git_env`), so no
`PATH` entry and no `GIT_*` variable of the caller's chooses what answers. A path absent from
`HEAD`, and an unborn `HEAD` (a branch with no commit yet), count no pattern; any other failure,
no git at those paths included, counts as a removal.

R12, R17: a pattern shown on the terminal or in a refusal has each character of Unicode
categories Cc and Cf, and U+2028 and U+2029, escaped (`visible`), so an old line cannot hide
another from the person who answers; other letters are printed as they are.

R15: a name of `HEAD`'s tree and a typed part are compared in one normalization form, on every
volume, with case folded where the volume folds case (`_name_key`); a match too wide only asks.

R16: the first write of a top's list takes the folder lists at or below that top out of force
(eg1 R8), so each of their patterns counts as removed, shown with its list's path.

The edit gate's hook never imports this module: it spawns processes, and the hook spawns none.
"""
from __future__ import annotations

import os
import secrets
import subprocess
import unicodedata

SESSION_MARKERS = ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID")
GITS = ("/usr/bin/git", "/opt/homebrew/bin/git", "/usr/local/bin/git")    # R9: by full path
GIT_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
GIT_OWN = ("GIT_CEILING_DIRECTORIES", "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL",
           "GIT_NO_LAZY_FETCH", "GIT_TERMINAL_PROMPT")         # the only GIT_* a read sets
GIT_HOME = "/var/empty"
CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"    # no 0, O, 1 or I to misread
CODE_LEN = 6
ANSWER_CAP = 1024
PS = "/bin/ps"                                     # by full path: no PATH entry chooses it
WALL = 10.0                                        # seconds for one git or ps call


def _lines(raw: bytes) -> set:
    from .instructionguard import _lines_of
    return set(_lines_of(raw))


def _shown(ch: str) -> str:
    if ch in "\u2028\u2029" or unicodedata.category(ch) in ("Cc", "Cf"):
        return ch.encode("unicode_escape").decode("ascii")
    return ch


def visible(s: str) -> str:
    """R12, R17: `s` with each character of categories Cc and Cf, and U+2028 and U+2029, shown
    escaped (`\\x1b`, `\\u202e`); every other character as it is."""
    return "".join(_shown(ch) for ch in s)


def _name_key(s: str, fold: bool) -> str:
    """R15: a name in one normalization form (NFD), case folded where `fold`."""
    s = unicodedata.normalize("NFD", s)
    return unicodedata.normalize("NFD", s.casefold()) if fold else s


def _checkouts(p: str) -> list:
    """Each folder above `p` holding a `.git` entry, nearest first."""
    out, d = [], os.path.dirname(p)
    while True:
        if os.path.lexists(os.path.join(d, ".git")):
            out.append(d)
        up = os.path.dirname(d)
        if up == d:
            return out
        d = up


def _git_bin() -> str | None:
    for g in GITS:
        if os.path.isfile(g) and os.access(g, os.X_OK):
            return g
    return None


def _git_env(top: str) -> dict:
    """R9: git's environment, built from nothing: a fixed `PATH`, `HOME` and `LC_ALL`, and the
    module's own `GIT_*` (no system or global config, no lazy fetch, no prompt)."""
    return {"PATH": GIT_PATH, "HOME": GIT_HOME, "LC_ALL": "C",
            "GIT_CEILING_DIRECTORIES": os.path.dirname(top), "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"}


def _why(r) -> str:
    return (r.stderr.decode("utf-8", "replace").strip().splitlines() or
            [f"git exited {r.returncode}"])[0]


def _copies_at(git, parts: list, fold: bool) -> tuple:
    """R8, R9: (the bytes of each entry of `HEAD`'s tree at `parts`, None), ([], None) where
    `HEAD` is unborn or holds no such entry, or (None, why)."""
    r = git("rev-parse", "-q", "--verify", "HEAD^{tree}")
    if r.returncode != 0:
        sym = git("symbolic-ref", "-q", "HEAD")
        if sym.returncode == 0:
            ref = sym.stdout.decode("utf-8", "replace").strip()
            if ref.startswith("refs/heads/") and git("rev-parse", "-q", "--verify",
                                                     ref).returncode == 1:
                return [], None           # unborn: the branch has no commit yet
        return None, (_why(r) if r.stderr.strip() else "HEAD cannot be read")
    oids = [r.stdout.strip()]
    for i, part in enumerate(parts):
        key = _name_key(part, fold)
        want = b"blob" if i == len(parts) - 1 else b"tree"
        nxt = []
        for oid in oids:
            ls = git("ls-tree", "-z", oid.decode("ascii"))
            if ls.returncode != 0:
                return None, _why(ls)
            for entry in ls.stdout.split(b"\0"):
                meta, tab, name = entry.partition(b"\t")
                words = meta.split()
                if not tab or len(words) != 3 or words[1] != want:
                    continue
                n = name.decode("utf-8", "surrogateescape")
                if _name_key(n, fold) == key:
                    nxt.append(words[2])
        oids = nxt
        if not oids:
            return [], None
    out = []
    for oid in oids:
        b = git("cat-file", "blob", oid.decode("ascii"))
        if b.returncode != 0:
            return None, _why(b)
        out.append(b.stdout)
    return out, None


def head_copies(path: str, env) -> tuple:
    """R6, R8, R9: (the bytes of each copy `HEAD` holds of the list `path`, in every checkout
    it is in by its spelling or its real path, None), or (None, why) where a read failed."""
    from .instructionguard import _case_blind
    seen, out = set(), []
    for form in dict.fromkeys((os.path.abspath(path), os.path.realpath(path))):
        fold = _case_blind(form)
        for top in _checkouts(form):
            parts = os.path.relpath(form, top).split(os.sep)
            if (top, tuple(parts)) in seen:
                continue
            seen.add((top, tuple(parts)))
            exe = _git_bin()
            if exe is None:
                return None, f"no git at {', '.join(GITS)}"
            genv = _git_env(top)

            def git(*words, top=top, genv=genv):
                return subprocess.run([exe, "--no-replace-objects", "-C", top, *words],
                                      capture_output=True, env=genv, timeout=WALL,
                                      stdin=subprocess.DEVNULL)
            try:
                got, why = _copies_at(git, parts, fold)
            except (OSError, subprocess.SubprocessError) as e:
                return None, f"git cannot be run ({e})"
            if got is None:
                return None, why
            out.extend(got)
    return out, None


def removed(path: str, old, new: bytes, env) -> tuple:
    """R2, R6, R16: (the patterns of the current file and of `HEAD`'s copy that the draft lacks,
    sorted, then each `(pattern, list path)` of a folder list a first top list takes out of
    force; why a copy or a list could not be read, or None). Sets: order and repeats count
    none."""
    from .instructionguard import lists_out_of_force
    have = _lines(old or b"")
    heads, failed = head_copies(path, env)
    for head in heads or ():
        have |= _lines(head)
    out = sorted(have - _lines(new))
    if old is None:
        lists, why = lists_out_of_force(path, env)
        out += sorted({(g, lf) for lf, raw in lists for g in _lines(raw)}, key=lambda x: x[::-1])
        if failed is None and why is not None:
            failed = ("lists", why)
    return out, failed


def _failure(failed) -> str:
    """The words for a read that failed: `HEAD`'s copy (a string), or R16's walk (a pair)."""
    if isinstance(failed, tuple):
        return (f"every pattern of the folder lists this list takes out of force, which cannot "
                f"all be read ({visible(failed[1])})")
    return f"every pattern of HEAD's copy, which cannot be read ({visible(failed)})"


def _of(g) -> tuple:
    """A removed item's pattern and, for a folder list's (R16), the words that name its list."""
    if isinstance(g, tuple):
        return g[0], f" (the list {visible(g[1])}, out of force once this list exists)"
    return g, ""


def ancestor_names() -> list | None:
    """The base names of this process's ancestors up to pid 1 (each one's command and its first
    word), or None where `ps` cannot say."""
    try:
        p = subprocess.run([PS, "-A", "-ww", "-o", "pid=", "-o", "ppid=", "-o", "ucomm=",
                            "-o", "args="], capture_output=True, text=True, timeout=WALL,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode != 0:
        return None
    rows = {}
    for line in p.stdout.splitlines():
        parts = line.split(None, 3)
        if len(parts) >= 3 and parts[0].isdigit() and parts[1].isdigit():
            first = parts[3].split()[0] if len(parts) > 3 and parts[3].split() else ""
            rows[int(parts[0])] = (int(parts[1]), {os.path.basename(parts[2]),
                                                  os.path.basename(first)} - {""})
    names, pid, seen = [], os.getppid(), set()
    while pid in rows and pid not in seen:
        seen.add(pid)
        ppid, own = rows[pid]
        names.extend(sorted(own))
        if pid <= 1:
            break
        pid = ppid
    if not names:
        return None
    return names


def open_tty():
    """The controlling terminal, read and written unbuffered; OSError where there is none."""
    return open("/dev/tty", "r+b", buffering=0)


def in_session(env, ancestors) -> str | None:
    """R5 (b): why this process runs inside a Claude Code session, or None."""
    for k in SESSION_MARKERS:
        if k in env:
            return f"the environment holds {k}"
    names = ancestors()
    if names is None:
        return "this process's ancestors cannot be read"
    if any(n.casefold() == "claude" for n in names):         # R13: folded
        return "an ancestor process is `claude`"
    return None


def _listed(gone: list, failed) -> str:
    rows = [f"  - `{visible(p)}`{w}\n" for p, w in map(_of, gone)]
    if failed is not None:
        rows.append(f"  - {_failure(failed)}\n")
    return "".join(rows)


def preview_lines(gone: list, failed) -> list:
    """The preview's lines after the hash: one per pattern removed, then whether it asks."""
    rows = [f"removes: {visible(p)}{w}\n" for p, w in map(_of, gone)]
    if failed is not None:
        rows.append(f"removes: {_failure(failed)}\n")
    if gone or failed is not None:
        rows.append("asks: the write removes or changes a pattern, so it asks for a code typed "
                    "at a terminal of your own (/dev/tty); no flag or variable stands in\n")
    else:
        rows.append("asks: nothing; the draft only adds to the list\n")
    return rows


def confirm(t: str, gone: list, failed, env, err, say: str, ancestors=None, tty=None) -> bool:
    """R2, R5: True where the owner typed the code at the terminal; else the refusal is
    written to `err` and False."""
    ancestors = ancestor_names if ancestors is None else ancestors
    tty = open_tty if tty is None else tty
    head = (f"{say}the draft removes or changes these patterns of {visible(t)}:\n"
            f"{_listed(gone, failed)}")
    why = in_session(env, ancestors)
    if why is not None:
        err.write(f"{head}a removal is written only on a code typed at a terminal, and this "
                  f"runs inside a Claude Code session ({why}): run the line in a terminal of "
                  "your own; nothing written\n")
        return False
    try:
        term = tty()
    except OSError as e:
        err.write(f"{head}a removal is written only on a code typed at a terminal, and there is "
                  f"no terminal to ask at (/dev/tty: {e.strerror or e}): run the line in a "
                  "terminal of your own; nothing written\n")
        return False
    code = "".join(secrets.choice(CODE_CHARS) for _ in range(CODE_LEN))
    try:
        with term:
            term.write((f"{head}To write it, type the code {code} and press return "
                        "(anything else writes nothing): ").encode("utf-8", "replace"))
            answer = term.readline(ANSWER_CAP)
    except OSError as e:
        err.write(f"{say}the terminal could not be read ({e.strerror or e}); nothing written\n")
        return False
    if not secrets.compare_digest(answer.strip(), code.encode("ascii")):
        err.write(f"{say}the answer was not the code shown at the terminal; nothing written\n")
        return False
    return True
