"""Row qa4-terminal-challenge-hardening, step 1: eg5 R1's checks 2 and 3 on the terminal a code
is shown at, ported from the session plugin's `gatesconfirm` (no plugin imports another's
module; check 1 is `batchaccept.in_session`).

Check 2 (spec 15.11): the open terminal's device (`os.ttyname` of its descriptor, or this
process's row of the process table for `/dev/tty` itself) is refused where a live agent process
is attached to it, each process on it named by its executable's path as the kernel gives it and
by its first word (`agent_on`). Check 3: the device is shown to be a person's terminal session,
by a live `utmpx` `USER_PROCESS` entry of the user on it whose process sits on that device and
whose parent passes the leader rule, or by a session leader whose parent passes it (`login`,
`sshd`, `sshd-session` or a terminal application, by the executable's path; never `python`,
`node`, `script`, an agent, `tmux`, `screen` or an editor's terminal panel).

The direct run of `accept` and `render --repair` takes all three (spec 15.11, 19.1, which
replaces 15.12): checks 2 and 3 are `attached` and `session_refusal`, the functions the helper
`agentik decisions challenge` takes through `person_refusal`, so a terminal multiplexer, `screen`
or an editor's terminal panel is refused in the direct run as in the helper. A window an
agent opens through a terminal application's own interface passes all three and shows it the
code: a residual risk, named, as `gatesconfirm` names it. The lookups are `HOST`'s, each
replaced by a test.
"""

import os
import subprocess

from .batchaccept import AGENTS, PS, WALL, _base, _interpreter, hosted

__all__ = ["HOST", "attached", "session_refusal", "person_refusal", "agent_on", "user_session"]

LOGIN_EXES = ("/usr/bin/login", "/bin/login")
SSHD_EXES = ("/usr/sbin/sshd", "/usr/libexec/sshd-session", "/usr/lib/openssh/sshd-session",
             "/usr/lib/ssh/sshd-session")
TERMINAL_EXES = (
    "/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal",
    "/Applications/iTerm.app/Contents/MacOS/iTerm2",
    "/Applications/Ghostty.app/Contents/MacOS/ghostty",
    "/Applications/WezTerm.app/Contents/MacOS/wezterm-gui",
    "/usr/libexec/gnome-terminal-server", "/usr/lib/gnome-terminal/gnome-terminal-server",
    "/usr/bin/konsole", "/usr/bin/xterm", "/usr/bin/urxvt", "/usr/bin/foot", "/usr/bin/tilix",
    "/usr/bin/xfce4-terminal", "/usr/bin/alacritty", "/usr/bin/kitty", "/usr/bin/wezterm-gui",
    "/usr/bin/ghostty")
ITERM_SERVERS = "Library/Application Support/iTerm2"
LIBPROC = "/usr/lib/libproc.dylib"
USER_PROCESS = 7


def _dev(name):
    """A terminal device's name as `ps` prints it (`ttys003`, `pts/3`); None for none."""
    if not name or name in ("?", "??"):
        return None
    return name[len("/dev/"):] if name.startswith("/dev/") else name


def device_of(term):
    """The device of the open terminal (`os.ttyname` of its descriptor), or None."""
    try:
        return _dev(os.ttyname(term.fileno()))
    except (OSError, AttributeError, ValueError):
        return None


def process_table():
    """[(pid, ppid, tty, command line)] of every process, less the `ps` that read it; None
    where `ps` cannot say."""
    try:
        with subprocess.Popen([PS, "-axww", "-o", "pid=", "-o", "ppid=", "-o", "tty=",
                               "-o", "args="], stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                              universal_newlines=True) as p:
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


def process_exe(pid):
    """The path of process `pid`'s executable as the kernel gives it (`proc_pidpath` on
    macOS, `/proc/<pid>/exe` on Linux), never its argv[0]; None where none is given."""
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
            path = os.readlink("/proc/%d/exe" % pid)
        except OSError:
            return None
        if path.endswith(" (deleted)"):
            return None
    return path if path.startswith("/") else None


def process_uid(pid):
    """The effective user id of process `pid` (`ps -o uid=`), or None."""
    try:
        p = subprocess.run([PS, "-o", "uid=", "-p", str(int(pid))], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True, timeout=WALL,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError, TypeError, ValueError):
        return None
    out = p.stdout.strip()
    return int(out) if p.returncode == 0 and out.isdigit() else None


def user_home():
    """The user's home folder from the user database (never `HOME`, which a caller sets)."""
    import pwd
    try:
        return pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return None


def utmp_entries():
    """[(user, line, pid)] of each live `USER_PROCESS` entry of `utmpx`; [] where it cannot
    be read."""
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
        class U(ctypes.Structure):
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


def user_name():
    import pwd
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return None


# the terminal's lookups, each replaced by a test
HOST = {"device": device_of, "procs": process_table, "utmp": utmp_entries,
        "sid": lambda: os.getsid(0), "user": user_name, "exe": process_exe,
        "home": user_home, "uid": process_uid, "pid": os.getpid}


def _exe_names(exe):
    names = {_base(exe)}
    up = os.path.dirname(exe)
    if os.path.basename(up) == "versions":
        names.add(_base(os.path.dirname(up)))
    return names - {""}


def agent_on(dev, table, exe):
    """Check 2: a live agent process attached to the device `dev`, named, or None; one whose
    executable the platform does not give is refused too."""
    for pid, _ppid, tty, cmd in table:
        if _dev(tty) != dev:
            continue
        path = exe(pid)
        if not path:
            return "the executable of pid %s, attached to that terminal, cannot be read" % pid
        words = cmd.split()
        names = _exe_names(path) | ({_base(words[0])} if words else set())
        agent = hosted(words, any(_interpreter(n) for n in names) or None)
        hit = sorted((names | {agent}) & set(AGENTS))
        if hit:
            return "an agent process, `%s` (pid %s), is attached to that terminal" % (
                hit[0], pid)
    return None


def _iterm_server(path, home):
    return bool(home) and os.path.dirname(path) == os.path.join(home, ITERM_SERVERS) \
        and os.path.basename(path).startswith("iTermServer-")


def _vouches(rows, pid, host, seen=frozenset()):
    """Check 3's leader rule: (ok, name) for process `pid`, judged by its executable's path."""
    if pid is None or pid not in rows or pid in seen:
        return False, "unknown"
    if pid <= 1:
        return False, "process 1"
    path = host["exe"](pid)
    if not path:
        return False, "pid %s, whose executable cannot be read" % pid
    name = os.path.basename(path)
    ppid = rows[pid][0]
    if path in TERMINAL_EXES:
        return True, name
    if path in SSHD_EXES and ppid == 1 and host["uid"](pid) == 0:
        return True, name
    if path in LOGIN_EXES or path in SSHD_EXES or _iterm_server(path, host["home"]()):
        return _vouches(rows, ppid, host, seen | {pid})[0], name
    return False, name


def user_session(dev, table, utmp, sid, user, host):
    """Check 3: None where `dev` belongs to a person's terminal session, else why not."""
    rows = {pid: (ppid, cmd) for pid, ppid, _tty, cmd in table}
    on = {pid: _dev(tty) for pid, _ppid, tty, _cmd in table}
    if user and any(len(e) == 3 and e[0] == user and _dev(e[1]) == dev and e[2] in rows
                    and on[e[2]] == dev
                    and _vouches(rows, rows[e[2]][0], host)[0] for e in utmp or ()):
        return None
    if sid not in rows:
        return ("no utmpx entry of the user on it whose process's parent passes, and its "
                "session leader (pid %s) is not listed" % sid)
    ok, name = _vouches(rows, rows[sid][0], host)
    if ok:
        return None
    return ("no utmpx entry of the user on it whose process's parent passes, and its session "
            "leader's parent is `%s`, not login, sshd or sshd-session at its system path or "
            "a terminal application's own executable" % name)


def _device(term, table, host):
    dev = host["device"](term)
    if dev in (None, "", "tty"):
        dev = next((_dev(t) for pid, _pp, t, _c in table if pid == host["pid"]()), None)
    return dev


def attached(term, host=None):
    """Check 2 (spec 15.11): why an agent may be attached to the open terminal `term`, or
    None; asked before any code is made."""
    host = HOST if host is None else host
    table = host["procs"]()
    if table is None:
        return "the process table cannot be read, so the terminal cannot be judged"
    dev = _device(term, table, host)
    if not dev:
        return "the terminal's device cannot be named"
    who = agent_on(dev, table, host["exe"])
    return None if who is None else "%s (%s)" % (who, dev)


def session_refusal(term, host=None):
    """Check 3 alone: why the open terminal `term` is not shown to be a person's terminal
    session, or None. The helper takes it after check 2 (`person_refusal`), and so does the
    direct run of `accept` and `render --repair` (spec 19.1, `batchaccept.open_tty`)."""
    host = HOST if host is None else host
    table = host["procs"]()
    if table is None:
        return "the process table cannot be read, so the terminal cannot be judged"
    dev = _device(term, table, host)
    if not dev:
        return "the terminal's device cannot be named"
    why = user_session(dev, table, host["utmp"](), host["sid"](), host["user"](), host)
    if why is not None:
        return "the terminal %s is not shown to be a user's terminal session (%s)" % (dev, why)
    return None


def person_refusal(term, host=None):
    """Checks 2 and 3: why the open terminal `term` is no terminal of a person's own, or
    None; the helper's, asked before any code is made."""
    host = HOST if host is None else host
    why = attached(term, host)
    if why is not None:
        return why
    return session_refusal(term, host)
