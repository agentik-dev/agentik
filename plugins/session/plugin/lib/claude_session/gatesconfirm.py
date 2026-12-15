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

eg5 R1 (the owner's three checks, before any code is made or printed): (1) refused at once
where a variable of an agent's families is set (`CLAUDE_*` less `CLAUDE_CONFIG_DIR` (R8),
`ANTIGRAVITY_*`, `GEMINI_*`, `AUGMENT_*`, `AGENTIK_DRIVER`, `AGENTIK_ROLE`, `CLAUDECODE`) or an
ancestor is `claude`, `agy`, `antigravity` or `auggie`; (2) the open terminal's device
(`os.ttyname`, or this process's row of the process table for `/dev/tty` itself) refused where
a live agent process is attached to it (`ps -ax` with `tty` and `comm`); (3) the device shown to be a person's terminal session:
a live `utmpx` `USER_PROCESS` entry of the user on it whose process's parent passes the leader
rule (R11 D1), or a session leader whose parent is `login`, `sshd`, `sshd-session` or a terminal
application, never `python`, `node`, `script`, an agent, `tmux`, `screen` or an editor's
terminal panel (R11 D1: only the parents named pass).
The lookups are `HOST`'s, each replaced by a test. eg5 R7: `gates write` asks for every gated
file that is no list (`NO_LIST_ASKS`) and for a list write that removes or changes a pattern.
eg4 R1: a list past LIST_CAP (as it stands, `HEAD`'s copy, or a folder list R16 takes out of
force) counts as a pattern matching every file under its folder (`Cap`); the asks line names
the cap and the size.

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

SESSION_MARKERS = ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "AGENTIK_DRIVER", "AGENTIK_ROLE")
AGENT_FAMILIES = ("CLAUDE_", "ANTIGRAVITY_", "GEMINI_", "AUGMENT_")     # eg5 R1 (1): prefixes
OWNER_NAMES = ("CLAUDE_CONFIG_DIR",)        # eg5 R8: the one CLAUDE_* name the owner's shell sets
AGENTS = ("claude", "agy", "antigravity", "auggie")                       # eg5 R1: by base name
LEADER_PARENTS = ("login", "sshd", "sshd-session")      # eg5 R1 (3), R11 D1: never tmux, screen
TERMINAL_APPS = ("terminal", "iterm2", "itermserver", "ghostty", "alacritty", "kitty",
                 "wezterm", "wezterm-gui", "warp", "hyper", "tabby", "rio", "gnome-terminal-server",
                 "konsole", "xterm", "urxvt", "foot", "tilix", "terminator", "xfce4-terminal")
NEVER_PARENTS = ("python", "node", "script") + AGENTS                     # eg5 R1 (3): refused
USER_PROCESS = 7                                                          # utmpx.h, both hosts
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


from .instructionguard import LIST_CAP                    # eg4 R1: the reader's one constant


def _lines(raw: bytes) -> set:
    from .instructionguard import _lines_of
    return set(_lines_of(raw))


class Cap:
    """eg4 R1: a list past LIST_CAP, which the reader reads as one pattern matching every file
    under its folder; a draft under the cap over it removes that pattern. `where` is the list as
    it stands, `HEAD`'s copy, or a folder list's path (R16)."""
    __slots__ = ("where", "size")

    def __init__(self, where: str, size: int):
        self.where, self.size = where, size

    def __eq__(self, other):
        return isinstance(other, Cap) and (self.where, self.size) == (other.where, other.size)

    def __hash__(self):
        return hash((self.where, self.size))

    def __repr__(self):
        return f"Cap({self.where!r}, {self.size})"

    def words(self) -> str:
        return (f"every file under its folder: {self.where} is {self.size} B, past the lists' "
                f"cap of {LIST_CAP} B")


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
    caps = []                             # eg4 R1: a source past the cap, which gates all
    if old is not None and len(old) > LIST_CAP:
        caps.append(Cap("the list as it stands", len(old)))
    for head in heads or ():
        have |= _lines(head)
        if len(head) > LIST_CAP:
            caps.append(Cap("HEAD's copy", len(head)))
    out = sorted(have - _lines(new))
    if old is None:
        lists, why = lists_out_of_force(path, env)
        out += sorted({(g, lf) for lf, raw in lists for g in _lines(raw)}, key=lambda x: x[::-1])
        caps += [Cap(lf, len(raw)) for lf, raw in lists if len(raw) > LIST_CAP]
        if failed is None and why is not None:
            failed = ("lists", why)
    if len(new) <= LIST_CAP:              # a draft past the cap is refused before this
        out += list(dict.fromkeys(caps))
    return out, failed


def _failure(failed) -> str:
    """The words for a read that failed: `HEAD`'s copy (a string), or R16's walk (a pair)."""
    if isinstance(failed, tuple):
        return (f"every pattern of the folder lists this list takes out of force, which cannot "
                f"all be read ({visible(failed[1])})")
    return f"every pattern of HEAD's copy, which cannot be read ({visible(failed)})"


def _of(g) -> tuple:
    """A removed item's pattern and, for a folder list's (R16), the words that name its list;
    eg4 R1: for a list past the cap, the words that name it, its size and the cap."""
    if isinstance(g, Cap):
        return g.words(), ""
    if isinstance(g, tuple):
        return g[0], f" (the list {visible(g[1])}, out of force once this list exists)"
    return g, ""


def _base(command: str) -> str:
    """A process's command as one name: its base name, a login shell's `-` dropped, folded."""
    return os.path.basename(command.strip()).lstrip("-").casefold()


def _interpreter(command: str) -> bool:
    b = _base(command)
    return b in ("node", "bun", "deno") or b.startswith("python")


def _is_agent(command: str) -> bool:
    return _base(command) in AGENTS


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
            words = parts[3].split()[:2] if len(parts) > 3 else []
            own = {os.path.basename(parts[2])} | {os.path.basename(w) for w in words[:1]}
            if words and _interpreter(words[0]) and len(words) > 1:
                own.add(os.path.basename(words[1]))       # eg5 R1: `node .../agy`
            rows[int(parts[0])] = (int(parts[1]), own - {""})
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


def _dev(name) -> str | None:
    """A terminal device's name as `ps` prints it (`ttys003`, `pts/3`); None for none."""
    if not name or name in ("?", "??"):
        return None
    return name[len("/dev/"):] if name.startswith("/dev/") else name


def device_of(term) -> str | None:
    """eg5 R1 (2): the device of the open terminal (`os.ttyname` of its descriptor)."""
    try:
        return _dev(os.ttyname(term.fileno()))
    except (OSError, AttributeError, ValueError):
        return None


def process_table() -> list | None:
    """eg5 R1 (2), (3): [(pid, ppid, tty, command)] of every process, from `ps -ax` with the
    columns `pid`, `ppid`, `tty` and `comm`; None where `ps` cannot say."""
    try:
        p = subprocess.run([PS, "-axww", "-o", "pid=", "-o", "ppid=", "-o", "tty=", "-o", "comm="],
                           capture_output=True, text=True, timeout=WALL,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode != 0:
        return None
    rows = []
    for line in p.stdout.splitlines():
        parts = line.split(None, 3)
        if len(parts) == 4 and parts[0].isdigit() and parts[1].isdigit():
            rows.append((int(parts[0]), int(parts[1]), parts[2], parts[3]))
    return rows or None


def utmp_entries() -> list:
    """eg5 R1 (3), R11 D1: [(user, line, pid)] of each `USER_PROCESS` entry of `utmpx` whose
    process is alive, read through the C library (`getutxent`); [] where it cannot be read."""
    import ctypes
    import ctypes.util
    import sys
    try:
        libc = ctypes.CDLL(ctypes.util.find_library("c"))
    except OSError:
        return []

    class TV(ctypes.Structure):
        _fields_ = [("sec", ctypes.c_long), ("usec", ctypes.c_int32)]
    if sys.platform == "darwin":
        class U(ctypes.Structure):
            _fields_ = [("user", ctypes.c_char * 256), ("id", ctypes.c_char * 4),
                        ("line", ctypes.c_char * 32), ("pid", ctypes.c_int32),
                        ("type", ctypes.c_short), ("tv", TV), ("host", ctypes.c_char * 256),
                        ("pad", ctypes.c_uint32 * 16)]
    elif sys.platform.startswith("linux"):
        class U(ctypes.Structure):    # glibc: the fields read, in their order
            _fields_ = [("type", ctypes.c_short), ("pid", ctypes.c_int32),
                        ("line", ctypes.c_char * 32), ("id", ctypes.c_char * 4),
                        ("user", ctypes.c_char * 32), ("host", ctypes.c_char * 256)]
    else:
        return []
    try:
        libc.getutxent.restype = ctypes.POINTER(U)
        libc.setutxent()
        out = []
        while True:
            e = libc.getutxent()
            if not e:
                break
            u = e.contents
            if u.type != USER_PROCESS or u.pid <= 0:
                continue
            try:
                os.kill(u.pid, 0)
            except ProcessLookupError:
                continue
            except PermissionError:
                pass
            out.append((u.user.decode("utf-8", "replace"), u.line.decode("utf-8", "replace"),
                        int(u.pid)))
        libc.endutxent()
        return out
    except (AttributeError, OSError, ValueError):
        return []


def _user_name() -> str | None:
    import pwd
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return None


HOST = {"device": device_of, "procs": process_table, "utmp": utmp_entries,
        "sid": lambda: os.getsid(0), "user": _user_name}     # eg5 R1: each faked by a test


def agent_variable(env) -> str | None:
    """eg5 R1 (1), R8: the first variable of an agent's families set in `env`, or None; every
    `CLAUDE_*` name counts, one a later release adds included, except `CLAUDE_CONFIG_DIR`."""
    for k in sorted(env):
        if k in OWNER_NAMES:
            continue
        if k in SESSION_MARKERS or k.startswith(AGENT_FAMILIES):
            return k
    return None


def in_session(env, ancestors) -> str | None:
    """R5 (b), eg5 R1 (1): why this process runs inside an agent's session, or None."""
    k = agent_variable(env)
    if k is not None:
        return f"the environment holds {k}"
    names = ancestors()
    if names is None:
        return "this process's ancestors cannot be read"
    for n in names:
        if _base(n) in AGENTS:                               # R13: folded
            return f"an ancestor process is `{_base(n)}`"
    return None


def agent_on(dev: str, table: list) -> str | None:
    """eg5 R1 (2): a live agent process attached to the device `dev`, named, or None."""
    for pid, _ppid, tty, cmd in table:
        if _dev(tty) == dev and _is_agent(cmd):
            return f"`{_base(cmd)}` (pid {pid})"
    return None


def _terminal_app(b: str) -> bool:
    return b in TERMINAL_APPS or b.startswith("itermserver")


def _parent_passes(rows: dict, pid) -> tuple:
    """eg5 R1 (3), R11 D1: the leader rule on process `pid`: (whether its parent is `login`,
    `sshd`, `sshd-session` or a terminal application and never `python`, `node`, `script` or an
    agent, the parent's base name). `tmux`, `screen` and an editor's terminal panel are no
    listed parent, so they fail it."""
    parent = rows.get(rows[pid][0], (None, ""))[1] if pid in rows else ""
    b = _base(parent)
    never = b in NEVER_PARENTS or b.startswith("python")
    return (not never and (b in LEADER_PARENTS or _terminal_app(b))), b


def user_session(dev: str, table: list, utmp: list, sid, user) -> str | None:
    """eg5 R1 (3): None where `dev` belongs to a person's terminal session: a live
    `USER_PROCESS` entry `(user, line, pid)` of `user` on it whose process's parent passes the
    leader rule (R11 D1), or a session leader `sid` whose parent passes it (`login`, `sshd`,
    `sshd-session` or a terminal application; never `python`, `node`, `script`, an agent,
    `tmux`, `screen` or an editor's terminal panel); else why not."""
    rows = {pid: (ppid, cmd) for pid, ppid, _tty, cmd in table}
    if user and any(len(e) == 3 and e[0] == user and _dev(e[1]) == dev and e[2] in rows
                    and _parent_passes(rows, e[2])[0] for e in utmp or ()):
        return None
    if sid not in rows:
        return (f"no utmpx entry of the user on it whose process's parent passes, and its "
                f"session leader (pid {sid}) is not listed")
    ok, b = _parent_passes(rows, sid)
    if ok:
        return None
    return (f"no utmpx entry of the user on it whose process's parent passes, and its session "
            f"leader's parent is `{b or 'unknown'}`, not login, sshd, sshd-session or a terminal "
            f"application")


def terminal_refusal(term, host: dict) -> str | None:
    """eg5 R1 (2), (3): why the open terminal `term` is no terminal of a person's own, or None;
    asked before any code is made."""
    dev = host["device"](term)
    table = host["procs"]()
    if table is None:
        return "the process table cannot be read, so the terminal cannot be judged"
    if dev in (None, "", "tty"):          # `/dev/tty` itself: this process's row names it
        dev = next((_dev(t) for pid, _pp, t, _c in table if pid == os.getpid()), None)
    if not dev:
        return "the terminal's device cannot be named"
    who = agent_on(dev, table)
    if who is not None:
        return f"an agent process, {who}, is attached to that terminal ({dev})"
    why = user_session(dev, table, host["utmp"](), host["sid"](), host["user"]())
    if why is not None:
        return f"the terminal {dev} is not shown to be a user's terminal session ({why})"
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
    caps = [g for g in gone if isinstance(g, Cap)]
    if caps:                              # eg4 R1: the asks line names the cap and the size
        rows.append(f"asks: {caps[0].where} is {caps[0].size} B, past the lists' cap of "
                    f"{LIST_CAP} B, so it gates every file under its folder, and the draft "
                    "under the cap removes that; the write asks for a code typed at a terminal "
                    "of your own (/dev/tty); no flag or variable stands in\n")
    elif gone or failed is not None:
        rows.append("asks: the write removes or changes a pattern, so it asks for a code typed "
                    "at a terminal of your own (/dev/tty); no flag or variable stands in\n")
    else:
        rows.append("asks: nothing; the draft only adds to the list\n")
    return rows


NO_LIST_ASKS = ("asks: the file is gated and is no list, so the write asks for a code typed at "
                "a terminal of your own (/dev/tty); no flag, variable or hash stands in\n")


def confirm(t: str, gone: list, failed, env, err, say: str, ancestors=None, tty=None,
            host=None, head=None) -> bool:
    """R2, R5; eg5 R1, R7: True where the owner typed the code at the terminal; else the
    refusal is written to `err` and False. Before a code is made: an agent's variable or
    ancestor refuses before the terminal is opened (1); then the terminal's device, an agent
    attached to it (2), and whether it is a person's terminal session (3). `head` names what
    is written, a list's removed patterns by default."""
    ancestors = ancestor_names if ancestors is None else ancestors
    tty = open_tty if tty is None else tty
    hk = dict(HOST, **(host or {}))
    if head is None:
        head = (f"{say}the draft removes or changes these patterns of {visible(t)}:\n"
                f"{_listed(gone, failed)}")
    rule = "this write is made only on a code typed at a terminal of your own"
    why = in_session(env, ancestors)
    if why is not None:
        err.write(f"{head}{rule}, and this runs inside an agent's session ({why}): run the line "
                  "in a terminal of your own; nothing written\n")
        return False
    try:
        term = tty()
    except OSError as e:
        err.write(f"{head}{rule}, and there is no terminal to ask at (/dev/tty: "
                  f"{e.strerror or e}): run the line in a terminal of your own; nothing "
                  "written\n")
        return False
    try:
        with term:
            why = terminal_refusal(term, hk)
            if why is not None:
                err.write(f"{head}{rule}, and {why}: run the line in a terminal of your own; "
                          "nothing written\n")
                return False
            code = "".join(secrets.choice(CODE_CHARS) for _ in range(CODE_LEN))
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
