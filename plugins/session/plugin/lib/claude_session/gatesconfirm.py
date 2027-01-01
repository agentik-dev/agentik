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
where a variable of an agent's families is set (`CLAUDE_*` less the exact names of `OWNER_NAMES`
(R8), `ANTIGRAVITY_*`, `GEMINI_*`, `AUGMENT_*`, `AGENTIK_DRIVER`, `AGENTIK_ROLE`, `CLAUDECODE`)
or an ancestor is `claude`, `agy`, `antigravity` or `auggie`; (2) the open terminal's device
(`os.ttyname`, or this process's row of the process table for `/dev/tty` itself) refused where
a live agent process is attached to it (`ps -ax` with `tty` and `comm`); (3) the device shown to be a person's terminal session:
a live `utmpx` `USER_PROCESS` entry of the user on it whose process sits on that device (R21)
and whose parent passes the leader rule (R11 D1), or a session leader whose parent is `login`, `sshd`, `sshd-session` or a terminal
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
AGENT_FAMILIES = ("CLAUDE_", "ANTIGRAVITY_", "GEMINI_", "AUGMENT_", "CODEX_")  # eg5 R1 (1): prefixes
# eg5 R8, s1-codex-owner-confirm R5: an agent's own config folder, which the owner's shell sets;
# s2-session-owner-tmpdir: Claude Code's temp folder, which the owner's login shell exports
OWNER_NAMES = ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_TMPDIR", "CODEX_HOME")
AGENTS = ("claude", "agy", "antigravity", "auggie", "codex")             # eg5 R1: by base name
# eg5 R1 (3), R11 D1, R12 F1: an accepted parent is named by its executable's path, which the
# kernel gives (never argv[0], which its starter sets); never tmux, screen or an editor's panel
LOGIN_EXES = ("/usr/bin/login", "/bin/login")
SSHD_EXES = ("/usr/sbin/sshd", "/usr/libexec/sshd-session", "/usr/lib/openssh/sshd-session",
             "/usr/lib/ssh/sshd-session")
TERMINAL_EXES = (    # R23: on macOS R13's four and no other (iTerm2's server: ITERM_SERVERS)
    "/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal",
    "/Applications/iTerm.app/Contents/MacOS/iTerm2",
    "/Applications/Ghostty.app/Contents/MacOS/ghostty",
    "/Applications/WezTerm.app/Contents/MacOS/wezterm-gui",
    "/usr/libexec/gnome-terminal-server", "/usr/lib/gnome-terminal/gnome-terminal-server",
    "/usr/bin/konsole", "/usr/bin/xterm", "/usr/bin/urxvt", "/usr/bin/foot", "/usr/bin/tilix",
    "/usr/bin/xfce4-terminal", "/usr/bin/alacritty", "/usr/bin/kitty", "/usr/bin/wezterm-gui",
    "/usr/bin/ghostty")
ITERM_SERVERS = "Library/Application Support/iTerm2"    # under the user's home: parent must pass
LIBPROC = "/usr/lib/libproc.dylib"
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


def _scripts(words: list) -> list:
    """eg5 R22, R25: the words of an interpreter's command line that are no option, each by its
    base name, folded. A word an option or a lone `-` (the script from stdin) comes right before
    is read and the reading goes on, since it may be that option's value (`node -r <file>
    <path>/agy`) or the script; the first word no option comes right before is read and ends it.
    So with no option before the script, the script alone is read; with one before it, the
    script's own words are read too, up to and with the first that no option of the script's
    comes right before (`node --no-warnings <script> claude` reads `claude`): the reader cannot
    tell an option's value from the script and refuses where it cannot decide (R12 F4). The module
    of `-m` ends the reading; after `--`, R27, every later word is read."""
    rest, out, after_option = words[1:], [], False
    for i, w in enumerate(rest):
        if w == "--":
            return out + [_base(x) for x in rest[i + 1:]]           # R27
        if w == "-m":
            return out + ([_base(rest[i + 1])] if i + 1 < len(rest) else [])
        if w.startswith("-"):                    # R25: a lone `-` stands as an option does
            after_option = True
            continue
        out.append(_base(w))
        if not after_option:
            break                          # the script: what follows is its own
        after_option = False
    return out


def hosted(words: list, interpreter: bool | None = None) -> str | None:
    """eg5 R1 (1), R12 F3: the agent an interpreter hosts (`node .../agy`), by its script's
    name or, R22, by any word of its own options (`node -r <file> .../agy`), or None; checks (1) and (2) read it by this one rule. `interpreter` says whether the
    process is an interpreter where its executable says so (check 2); else its first word."""
    if not words:
        return None
    if not (_interpreter(words[0]) if interpreter is None else interpreter):
        return None
    return next((s for s in _scripts(words) if s in AGENTS), None)    # R22


def argv_of(pid):
    """R6 of s1-codex-owner-confirm: process `pid`'s argv as the kernel holds it, by `sysctl`
    `KERN_PROCARGS2` on macOS and `/proc/<pid>/cmdline` on Linux, each word whole, never `ps`'s
    text joined on spaces; None where it cannot be read (another user's process, one ended)."""
    import sys
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return None
    if sys.platform == "darwin":
        import ctypes
        try:
            libc = ctypes.CDLL(None, use_errno=True)
            most, size = ctypes.c_int(0), ctypes.c_size_t(ctypes.sizeof(ctypes.c_int))
            if libc.sysctl((ctypes.c_int * 2)(1, 8), ctypes.c_uint(2), ctypes.byref(most),
                           ctypes.byref(size), None, ctypes.c_size_t(0)) != 0 or most.value < 8:
                return None                                         # CTL_KERN, KERN_ARGMAX
            buf, size = ctypes.create_string_buffer(most.value), ctypes.c_size_t(most.value)
            if libc.sysctl((ctypes.c_int * 3)(1, 49, pid), ctypes.c_uint(3), buf,
                           ctypes.byref(size), None, ctypes.c_size_t(0)) != 0:
                return None                                         # KERN_PROCARGS2
        except (OSError, AttributeError, ValueError, TypeError, OverflowError):
            return None
        raw = buf.raw[:size.value]
        count = int.from_bytes(raw[:4], sys.byteorder) if len(raw) >= 4 else 0
        end = raw.find(b"\0", 4)                                    # after the executable's path
        if count < 1 or end < 0:
            return None
        words = raw[end:].lstrip(b"\0").split(b"\0")[:count]
        if len(words) < count:
            return None
    else:
        try:
            with open("/proc/%d/cmdline" % pid, "rb") as fh:
                raw = fh.read()
        except OSError:
            return None
        if not raw:
            return None                                             # a kernel thread, a zombie
        words = (raw[:-1] if raw.endswith(b"\0") else raw).split(b"\0")
    return [word.decode("utf-8", "surrogateescape") for word in words]


def _own(pid, command, args):
    """R6: the names process `pid` goes by, from its `ps` row (`ucomm`, `args`): its command and
    its first word by base name, as before, and the agent an interpreter hosts, read from the
    argv the kernel holds (`argv_of`), never from `args` split on spaces; None where an
    interpreter's argv cannot be read or its first word names no interpreter (build 4, review 3
    F1: an empty argv[0] shifts the words the kernel holds, so the reading fails closed)."""
    words = args.split()
    own = {os.path.basename(command)} | {os.path.basename(word) for word in words[:1]}
    if _interpreter(command) or any(_interpreter(word) for word in words[:1]):
        whole = argv_of(pid)
        if not whole or not _interpreter(whole[0]):
            return None
        agent = hosted(whole, True)
        if agent:
            own.add(agent)
    return own - {""}


def ancestor_names() -> list | None:
    """The base names of this process's ancestors up to pid 1 (each one's command and its first
    word, and an interpreter's script read whole, `_own`), or None where `ps` cannot say or an
    interpreter's argv cannot be read."""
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
            rows[int(parts[0])] = (int(parts[1]), parts[2], parts[3] if len(parts) > 3 else "")
    names, pid, seen = [], os.getppid(), set()
    while pid in rows and pid not in seen:
        seen.add(pid)
        ppid, command, args = rows[pid]
        own = _own(pid, command, args)                    # R6: an interpreter's argv, whole
        if own is None:
            return None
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
    """eg5 R1 (2), (3): [(pid, ppid, tty, command line)] of every process, from `ps -ax` with
    the columns `pid`, `ppid`, `tty` and `args`, less the `ps` that read it (it has ended when
    its executable is asked for); None where `ps` cannot say. A row's words are its starter's,
    so no check names a process by them alone (R12 F1): `process_exe` does."""
    try:
        with subprocess.Popen([PS, "-axww", "-o", "pid=", "-o", "ppid=", "-o", "tty=",
                               "-o", "args="], stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                              text=True) as p:
            try:
                out, _ = p.communicate(timeout=WALL)
            except subprocess.TimeoutExpired:
                p.kill()
                return None
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode != 0:
        return None
    rows = []
    for line in out.splitlines():
        parts = line.split(None, 3)
        if len(parts) >= 3 and parts[0].isdigit() and parts[1].isdigit() \
                and int(parts[0]) != p.pid:
            rows.append((int(parts[0]), int(parts[1]), parts[2],
                         parts[3] if len(parts) > 3 else ""))
    return rows or None


def process_exe(pid) -> str | None:
    """eg5 R12 F1: the path of process `pid`'s executable as the kernel gives it
    (`proc_pidpath` on macOS, `/proc/<pid>/exe` on Linux), never its argv[0]; None where the
    platform gives none (a permission error, a process that has ended, a file deleted)."""
    import sys
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return None
    if sys.platform == "darwin":
        import ctypes
        try:
            lib = ctypes.CDLL(LIBPROC)
            buf = ctypes.create_string_buffer(4096)
            n = lib.proc_pidpath(ctypes.c_int(pid), buf, ctypes.c_uint32(4096))
        except (OSError, AttributeError, ValueError):
            return None
        path = buf.value.decode("utf-8", "surrogateescape") if n > 0 else ""
    else:
        try:
            path = os.readlink(f"/proc/{pid}/exe")
        except OSError:
            return None
        if path.endswith(" (deleted)"):
            return None
    return path if path.startswith("/") else None


def process_uid(pid) -> int | None:
    """eg5 R12 F2: the effective user id of process `pid` (`ps -o uid=`); None where `ps`
    cannot say (a process that has ended)."""
    try:
        p = subprocess.run([PS, "-o", "uid=", "-p", str(int(pid))], capture_output=True,
                           text=True, timeout=WALL, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError, TypeError, ValueError):
        return None
    out = p.stdout.strip()
    return int(out) if p.returncode == 0 and out.isdigit() else None


def _home() -> str | None:
    """The user's home folder from the user database (never `HOME`, which a caller sets)."""
    import pwd
    try:
        return pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return None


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
        "sid": lambda: os.getsid(0), "user": _user_name,     # eg5 R1: each faked by a test
        "exe": process_exe, "home": _home, "uid": process_uid}   # R12 F1, F2


def agent_variable(env) -> str | None:
    """eg5 R1 (1), R8: the first variable of an agent's families set in `env`, or None; every
    `CLAUDE_*` name counts, one a later release adds included, except the exact names of
    `OWNER_NAMES` (`CLAUDE_CONFIG_DIR`, `CLAUDE_CODE_TMPDIR`)."""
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


def _exe_names(exe: str) -> set:
    """An executable's names: its base name, and for a versioned install
    (`.../claude/versions/2.1.9`) the folder that holds the versions."""
    names = {_base(exe)}
    up = os.path.dirname(exe)
    if os.path.basename(up) == "versions":
        names.add(_base(os.path.dirname(up)))
    return names - {""}


def agent_on(dev: str, table: list, exe=None) -> str | None:
    """eg5 R1 (2), R12 F1: a live agent process attached to the device `dev`, named, or None.
    Each process on it is named by its executable's path (`exe(pid)`) and by its first word;
    one whose executable the platform does not give is refused too."""
    exe = process_exe if exe is None else exe
    for pid, _ppid, tty, cmd in table:
        if _dev(tty) != dev:
            continue
        path = exe(pid)
        if not path:
            return f"the executable of pid {pid}, attached to that terminal, cannot be read"
        words = cmd.split()
        names = _exe_names(path) | ({_base(words[0])} if words else set())
        agent = hosted(words, any(_interpreter(n) for n in names) or None)    # R12 F3
        hit = sorted((names | {agent}) & set(AGENTS))
        if hit:
            return f"an agent process, `{hit[0]}` (pid {pid}), is attached to that terminal"
    return None


def _iterm_server(path: str, home) -> bool:
    """iTerm2's server, which iTerm2 copies under the user's home (`iTermServer-<version>`)."""
    return bool(home) and os.path.dirname(path) == os.path.join(home, ITERM_SERVERS) \
        and os.path.basename(path).startswith("iTermServer-")


def _vouches(rows: dict, pid, host: dict, seen: frozenset = frozenset()) -> tuple:
    """eg5 R1 (3), R11 D1, R12 F1: whether process `pid` is one a person's terminal session hangs
    from, judged by its executable's path (`host["exe"]`), never by its argv[0]: a terminal
    application's at its fixed path; `login`, `sshd` or `sshd-session` at their system paths
    only where its own parent passes (R12 F2: `login` is setuid, so any process can start it),
    the chain rooted in the system's listener, an `sshd` or `sshd-session` of root
    (`host["uid"]`) under process 1; iTerm2's server, under the user's home, only where its own
    parent passes. Never process 1, one not listed, or one whose executable the platform does
    not give. (ok, its name)"""
    if pid is None or pid not in rows or pid in seen:
        return False, "unknown"
    if pid <= 1:
        return False, "process 1"
    path = host["exe"](pid)
    if not path:
        return False, f"pid {pid}, whose executable cannot be read"
    name = os.path.basename(path)
    ppid = rows[pid][0]
    if path in TERMINAL_EXES:
        return True, name
    if path in SSHD_EXES and ppid == 1 and host["uid"](pid) == 0:
        return True, name                 # R12 F2: the system's listener, which no user starts
    if path in LOGIN_EXES or path in SSHD_EXES or _iterm_server(path, host["home"]()):
        return _vouches(rows, ppid, host, seen | {pid})[0], name     # R12 F2, R13
    return False, name


def user_session(dev: str, table: list, utmp: list, sid, user, host=None) -> str | None:
    """eg5 R1 (3): None where `dev` belongs to a person's terminal session: a live
    `USER_PROCESS` entry `(user, line, pid)` of `user` on it whose process sits on `dev` (R21)
    and whose parent passes the leader rule (R11 D1), or a session leader `sid` whose parent passes it (`_vouches`: `login`,
    `sshd`, `sshd-session` or a terminal application, by the executable's path; never
    `python`, `node`, `script`, an agent, `tmux`, `screen` or an editor's terminal panel);
    else why not."""
    host = HOST if host is None else host
    rows = {pid: (ppid, cmd) for pid, ppid, _tty, cmd in table}
    on = {pid: _dev(tty) for pid, _ppid, tty, _cmd in table}   # R21: each process's device
    if user and any(len(e) == 3 and e[0] == user and _dev(e[1]) == dev and e[2] in rows
                    and on[e[2]] == dev
                    and _vouches(rows, rows[e[2]][0], host)[0] for e in utmp or ()):
        return None
    if sid not in rows:
        return (f"no utmpx entry of the user on it whose process's parent passes, and its "
                f"session leader (pid {sid}) is not listed")
    ok, b = _vouches(rows, rows[sid][0], host)
    if ok:
        return None
    return (f"no utmpx entry of the user on it whose process's parent passes, and its session "
            f"leader's parent is `{b}`, not login, sshd or sshd-session at its system path or "
            f"a terminal application's own executable")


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
    who = agent_on(dev, table, host["exe"])
    if who is not None:
        return f"{who} ({dev})"
    why = user_session(dev, table, host["utmp"](), host["sid"](), host["user"](), host)
    if why is not None:
        return f"the terminal {dev} is not shown to be a user's terminal session ({why})"
    return None


def terminal_name(term, host: dict) -> str | None:
    """The device of the open terminal, `/dev/tty` read from this process's row as above."""
    dev = host["device"](term)
    if dev in (None, "", "tty"):
        dev = next((_dev(t) for pid, _pp, t, _c in host["procs"]() or ()
                    if pid == os.getpid()), None)
    return dev


def _forget_typed(term) -> None:
    """Discards what was typed before the code is shown; a terminal that cannot do it keeps a
    text that is not the code, which writes nothing."""
    import termios
    try:
        termios.tcflush(term.fileno(), termios.TCIFLUSH)
    except (termios.error, OSError, AttributeError, ValueError):
        pass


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


def code_line(what: str, code: str) -> str:
    """The line that asks for the code; what is typed goes on after it."""
    return (f"To write {what}, type the code {code} and press return "
            "(anything else writes nothing): ")


def confirm(t: str, gone: list, failed, env, err, say: str, ancestors=None, tty=None,
            host=None, head=None, show=None, what="it") -> bool:
    """R2, R5; eg5 R1, R7: True where the owner typed the code at the terminal; else the
    refusal is written to `err` and False. Before a code is made: an agent's variable or
    ancestor refuses before the terminal is opened (1); then the terminal's device, an agent
    attached to it (2), and whether it is a person's terminal session (3). `head` names what
    is written, a list's removed patterns by default. `show(term)`, a batch's, writes its own
    text to a terminal that passed; the terminal is then judged again just before the code is
    made and again after the answer, since a person reads for minutes with the code in view.
    `what` names what the code is for."""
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
            asked = head
            if why is None and show is not None:
                show(term)
                why, asked = terminal_refusal(term, hk), ""
                _forget_typed(term)
            if why is not None:
                err.write(f"{head}{rule}, and {why}: run the line in a terminal of your own; "
                          "nothing written\n")
                return False
            code = "".join(secrets.choice(CODE_CHARS) for _ in range(CODE_LEN))
            term.write((asked + code_line(what, code)).encode("utf-8", "replace"))
            answer = term.readline(ANSWER_CAP)
            why = terminal_refusal(term, hk) if show is not None else None
            if why is not None:
                err.write(f"{head}{rule}, and {why}: run the line in a terminal of your own; "
                          "nothing written\n")
                return False
    except OSError as e:
        err.write(f"{say}the terminal could not be read ({e.strerror or e}); nothing written\n")
        return False
    if not secrets.compare_digest(answer.strip(), code.encode("ascii")):
        err.write(f"{say}the answer was not the code shown at the terminal; nothing written\n")
        return False
    return True
