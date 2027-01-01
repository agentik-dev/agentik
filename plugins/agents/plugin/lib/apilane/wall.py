#!/usr/bin/python3
"""The API lane's wall: one seam around a shard's process, a backend for each platform.

`backend()` names the wall proved on this platform, or None. `wrap(argv, ...)` returns the same
command behind that wall; it raises `wall.platform` where there is none, so the lane never runs
unwalled. `check_dirs(dirs, home=...)` returns each job dir's real path, or raises `wall.dir`.
Callers pass these few things and run what comes back: every wrapper name, profile and
platform path lives in a backend's section below, so a second backend changes this file alone.

The macOS backend (`sandbox-exec`) allows by default, then, by the write rule, denies every write
anywhere and re-allows writes to `/dev/null`, `/dev/tty` and `/dev/fd` alone; then it denies
every read and write under `/Users`, `/private/tmp`, `/Volumes` and the home (by real path and by
data-volume path), then re-allows the `read` folders and the folder of the command's own path for
reading, the metadata alone of each folder above a `write` folder (so a recursive mkdir that
stats its way down from `/` reaches it; no read of contents, no listing, no write) and the
`write` folders for reading and writing, then, by the `.git` rule, denies writes
to each `write` folder's own `.git` (the path alone where it is a file or a link, the path and
all under it where it is a folder; read once by `lstat`, never followed; where it is a link that
ends inside a `write` folder, its end by its real path gets the same rule, by what that end is,
and each step of its reading inside a `write` folder, each folder on the way and each link of a
chain, gets the path alone, so no step is moved, removed, replaced or repointed),
then, by the move rule, denies the unlink of each `write` folder that holds a `.git` and of each
folder above it that lies inside a `write` folder, by the path alone: the kernel asks it of a
rename's and a swap's (`renamex_np`) source and of an `rmdir`, so none of them is moved, swapped
or removed and no copy with another `.git` is put in its place, while what lies in each is still
made, renamed and removed and its own mode and times are still set (measured, row
s2-sandbox-parent-rename; after sandbox-runtime's move-blocking rules, Apache-2.0, which deny
`file-write-create` too: here each such folder is there when the profile is built and cannot be
taken away, so none is needed); a `write` folder that holds no `.git` when the profile is built
gets no such rule and is still moved, swapped and removed, then denies the secret roots under the home last, so a later rule keeps a secret root inside a
re-allowed folder denied. The suite's state folders are denied before the `.git` rule, and what
the lane handed that lies inside one (the run folder, its check's, the probe's) is opened again
straight after, to the read or the write it was handed, with the metadata of the folders above a
`write` one. So a shard writes its `write` folders and nothing else, for every type, and cannot
repoint its worktree's link at another repository, neither through `.git` nor by moving a folder
that holds it. `net="loopback"` denies the network and
re-allows loopback alone, so no request can leave the machine. `net="loopback:<port>"`, for a
worker whose endpoint is on this machine, re-allows a TCP connect to that one port of 127.0.0.1
and ::1 and nothing else: no other port, no listener of its own and no Unix socket; the
kernel's rule names no other loopback address, and it takes this machine's own outside address
at that same port for the same (measured: it has no narrower word). `net="none"` denies the network
whole, loopback included, with no allow: no listener of the host is reachable, and the command
cannot bind or connect anywhere (a lane-run check, row al21). `contain`, a tag file's path the
check runner alone gives (row mc2), adds after the secret roots `(deny signal process-info*)`
and its re-allow toward the command's own sandbox, so a check signals and inspects no process
outside it; `(deny sysctl-read ...)` of every name that begins with `kern.procargs`, which with
the rule before it hides the environment and the arguments of each other process (either alone
hides neither, and a process still reads its own); `(deny mach-lookup)` of every system service
but `_CHECK_LOOKUPS`; and the tag: its folder denied for reading and the tag file alone re-allowed, a mark
no process of the sandbox can shed, read from outside by `sandbox_check`. Unset, the profile is
as before; the reader's and the writer's CLI never set it.

What the wall does not hide, said once: the system's folders, `/opt` and `/Library`, the
account's temp and cache folders under `/private/var/folders` (readable, no longer writable), the
metadata (a `stat`) of each folder above a `write` folder, a
plaintext secret that sits inside a job dir, and a hard link inside a job dir to a file outside
it (measured: it reads). A `.git` made deeper in a `write` folder is not the wall's to stop.

The Linux backend (`bwrap`, bubblewrap) is proved where `/usr/bin/bwrap` is an executable file
and one trial namespace starts. It gives the command its own mount, process, IPC, host-name and
(where the kernel allows) cgroup namespaces, a fresh `/proc` and `/dev`, a new session and death
with its parent; it binds the root read-only, then replaces by empty folders the home, `/tmp`,
`/run` and `/var` whole (`/var/tmp` empty inside it), `/home`, `/media`, `/mnt` and `/nix` by
their real paths where they exist, and every other real folder directly under `/` but the short
system list below (`_BWRAP_KEEP`); it binds back read-only what a CLI needs inside those (the
nix store, and a trust file that `/etc/ssl` links into `/var`), the `read` folders and the
folder of the command's own path, and read-write the `write` folders, at their own paths, the
shallower mount first, so a deeper one wins; a `write` folder's own `.git`, where one is there,
is bound read-only over itself after the folder (the `.git` rule), and a mount point is not
renamed or removed in its own namespace, so the worktree and its `.git` stay where they are. A
folder above one is no mount point and would move with the worktree in it (measured on Linux), so
each folder the macOS move rule holds (`_held_folders`) that is no mount yet is bound on itself
too, writable, where the last mount over its path is a writable bind, directly after that bind and
before any other mount: the folder is open already then, and each later mount, a read-only `.git`
whose link lands above it among them, covers it as it did before. Inside a read-only bind no
rename is allowed, and inside an empty folder the disk's folder is out of reach, so neither gets a
bind, which would open it.
The price: a rename between such a folder and the one above it crosses two mounts and answers
"cross-device link"; no list the lane hands has one `write` folder inside another, so none of its
commands meets it. Last it covers each
secret root a shard could still see by its real path, a folder by an empty one, a file by
`/dev/null`. The secret roots are
the list below and the platform's keyring. `net="loopback"` gives the command a network
namespace whose one interface is its own loopback; `net="all"` shares the host's, and where
`/etc/resolv.conf` points into `/run` or `/var` binds back read-only its folder, or the file
alone where it lies directly in one of those two, so names still resolve. `net="none"` is the
namespace `loopback` makes (`--unshare-net`): its one interface is the command's own loopback,
so a test that binds a local listener runs and no service of the host is reachable. A state
folder a shard could see is covered first, and what was handed inside it bound back after, with
the folders held there. The
one-port mode is refused here: no namespace holds it.

What it does not hide, said once: the system list's folders (`/etc`, `/usr`, `/opt`, `/snap`,
`/sys`) and the nix store, read-only; a socket file a shard may connect to, since a read-only
bind does not stop a connect: one under `/usr`, `/opt`, `/etc`, `/snap` or the nix store, and
one inside a `read` or `write` folder; under `net="all"` the resolver's own sockets in its folder
and the host's abstract sockets; a plaintext secret inside a job dir; and a hard link inside a
job dir to a file outside it. The emptied folders are writable inside and thrown away after.
`contain` changes nothing here: the process namespace already holds the check's processes.
"""

import os
import re
import stat
import subprocess
import sys

# Under the home: the folders and files no shard may read, whatever folder it is handed. A name
# that ends with `*` is every name with that beginning, one made after the wall too.
SECRET_ROOTS = (".config/sops", ".config/agentik/agents/secrets", ".ssh", ".gnupg", ".aws",
                ".config/gh", "Library/Keychains", ".claude", ".config/agentik",
                ".config/gcloud", ".augment", ".claude.json*", ".local/state/agentik*")
# The roots among them that hold the suite's own state: a folder the lane hands inside one is
# opened again.
_STATE = ".local/state/"
NETS = ("all", "loopback", "none")
# The fourth network mode: `loopback:<port>`, the one port of an endpoint on this machine.
_ONE_PORT = "loopback:"


class WallError(Exception):
    """An error a user may see: `code` and `fields`; `str()` is the code."""

    def __init__(self, code, **fields):
        super().__init__(code)
        self.code = code
        self.fields = fields

    def __str__(self):
        return self.code


# -- the seam ----------------------------------------------------------------------------------

def backend():
    """The name of the wall proved on this platform, or None."""
    if sys.platform == "darwin" and _sandbox_exec_ready():
        return "sandbox-exec"
    if sys.platform.startswith("linux") and _bwrap_ready():
        return "bwrap"
    return None


def wrap(argv, *, read, write, net, home, contain=None):
    """`argv` behind this platform's wall, as an argv to run as it is; `contain`, where given, is
    the check's tag file, an absolute path in its `normpath` spelling."""
    name = backend()
    if name is None:
        raise WallError("wall.platform", platform=sys.platform)
    argv = list(argv)
    if not argv or not os.path.isabs(argv[0]) or os.path.realpath(argv[0]) != argv[0]:
        raise ValueError("wall.wrap: argv[0] must be an absolute real path")
    if net not in NETS and _port(net) is None:
        raise ValueError("wall.wrap: net is %r, not one of %s or %s<a port from 1 to 65535>"
                         % (net, ", ".join(NETS), _ONE_PORT))
    if contain is not None and (not isinstance(contain, str) or not os.path.isabs(contain)
                                or os.path.normpath(contain) != contain):
        raise ValueError("wall.wrap: contain is %r, not an absolute normal path" % (contain,))
    if name == "bwrap":
        return _bwrap_wrap(argv, read=read, write=write, net=net, home=home, contain=contain)
    return _sandbox_exec_wrap(argv, read=read, write=write, net=net, home=home, contain=contain)


def check_dirs(dirs, *, home):
    """Each job dir's real path; `wall.dir` for one the wall cannot guard."""
    home_real = _canon(home)
    secrets, names = _secret_places(home_real, SECRET_ROOTS)
    out = []
    for d in dirs:
        real = _canon(d)
        if not os.path.isdir(real):
            raise WallError("wall.dir", dir=d, why="missing")
        if real == "/":
            raise WallError("wall.dir", dir=d, why="root")
        if _within(home_real, real):
            raise WallError("wall.dir", dir=d, why="home")
        if any(_within(real, s) or _within(s, real) for s in secrets) \
                or any(real.startswith(n) or _within(n, real) for n in names):
            raise WallError("wall.dir", dir=d, why="secret")
        out.append(real)
    return out


def _within(path, folder):
    """True when `path` is `folder` or lies under it."""
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def _port(net):
    """The port of the one-port mode, 1 to 65535, or None where `net` is no such mode."""
    if not isinstance(net, str) or not net.startswith(_ONE_PORT):
        return None
    digits = net[len(_ONE_PORT):]
    if not (digits.isascii() and digits.isdigit()) or len(digits) > 5:
        return None
    return int(digits) if 1 <= int(digits) <= 65535 else None


def _secret_places(home_real, roots):
    """(paths, beginnings) of `roots`: each by its path under the real home and by its own real
    path. A root that ends with `*` is the beginning of a path, under its folder's name and under
    that folder's real path; an entry there now that is a link is a path too, by where it ends."""
    paths, names = [], []

    def add(to, value):
        if value not in to:
            to.append(value)
    for rel in roots:
        p = os.path.join(home_real, rel)
        if not rel.endswith("*"):
            add(paths, p)
            add(paths, _canon(p))
            continue
        folder, start = os.path.split(p[:-1])
        for q in (folder, _canon(folder)):
            add(names, os.path.join(q, start))
        for q in _starred(folder, start):
            if not any(q.startswith(n) for n in names):
                add(paths, q)
    return paths, names


def _starred(folder, start):
    """The real path of each entry of `folder` whose name begins with `start`, in order."""
    try:
        listed = sorted(os.listdir(folder))
    except OSError:
        return []
    return [_canon(os.path.join(folder, n)) for n in listed if n.startswith(start)]


def _is_place(path, places):
    """True when `path` is one of `_secret_places`' places itself."""
    paths, names = places
    return path in paths or any(path.startswith(n) and "/" not in path[len(n):] for n in names)


def _split_roots():
    """(the suite's state roots, every other secret root)."""
    state = tuple(r for r in SECRET_ROOTS if r.startswith(_STATE))
    return state, tuple(r for r in SECRET_ROOTS if r not in state)


def _inside(path, places):
    """True when `path` lies under one of `_secret_places`' places, and is not the place itself."""
    paths, names = places
    return any(path != p and _within(path, p) for p in paths) \
        or any(path.startswith(n) and "/" in path[len(n):] for n in names)


# -- the macOS backend: sandbox-exec -------------------------------------------------------------

_SANDBOX_EXEC = "/usr/bin/sandbox-exec"
_DATA_VOLUME = "/System/Volumes/Data"
_DENIED = ("/Users", "/private/tmp", "/Volumes")


def denied_root(real: str) -> bool:
    """Whether a resolved path falls under a fixed macOS wall exclusion."""
    return any(real == d or real.startswith(d + "/") for d in _DENIED)


# The system services a check may look up, each needed by a toolchain's own small test behind this
# profile (Python, Go, Node, `make` with `cc`, git; macOS 27.3): the first says who the user is,
# the second lets `cc` and git's shim find a temporary folder they can write. Nothing else: not
# the pasteboard, Launch Services, the keychain's server, the url loader or the system's log.
_CHECK_LOOKUPS = ("com.apple.system.opendirectoryd.libinfo",
                  "com.apple.system.opendirectoryd.membership")


def _sandbox_exec_ready():
    return os.path.isfile(_SANDBOX_EXEC) and os.access(_SANDBOX_EXEC, os.X_OK)


def _canon(path):
    """The real path, with a data-volume prefix taken off where it names the same file."""
    return _bare(os.path.realpath(path))


def _bare(real):
    """`real` with a data-volume prefix taken off where it names the same file."""
    if real.startswith(_DATA_VOLUME + "/"):
        bare = real[len(_DATA_VOLUME):]
        try:
            if os.path.samefile(real, bare):
                return bare
        except OSError:
            pass
    return real


def _both(path):
    """A path and its data-volume twin, both of which the kernel may report."""
    out = [path]
    if not path.startswith(_DATA_VOLUME + "/"):
        out.append(_DATA_VOLUME + path)
    return out


def _literal(path, kind="subpath"):
    for ch in path:
        if ch in '"\\' or ord(ch) < 0x20 or ord(ch) == 0x7f:
            raise ValueError("wall: a path holding a quote, a backslash or a control character "
                             "is refused: %r" % path)
    return '(%s "%s")' % (kind, path)


def _filters(paths, kind="subpath"):
    seen, out = set(), []
    for p in paths:
        for q in _both(p):
            if q not in seen:
                seen.add(q)
                out.append(_literal(q, kind))
    return " ".join(out)


def _beginning(path):
    """The filter of every path that begins with `path`, each character of it read as itself."""
    _literal(path)
    return '(regex #"^%s")' % re.sub(r"([][\\.^$*+?(){}|])", r"\\\1", path)


def _place_filters(places):
    """The filters of `_secret_places`' places: a subpath a path, a pattern a beginning."""
    paths, names = places
    out = [_filters(paths)] if paths else []
    return " ".join(out + [_beginning(q) for n in names for q in _both(n)])


# The write rule's devices, the only paths outside the `write` folders a shard may write.
_DEVICES = ('(literal "/dev/null")', '(literal "/dev/tty")', '(subpath "/dev/fd")')


def _parents(writes):
    """Each folder above a `write` folder, `/` left out: the path a recursive mkdir stats on its
    way down. The wall lets these be stat'ed and nothing more (aw1's R1)."""
    out = []
    for w in writes:
        p = os.path.dirname(w)
        while p not in ("/", "") and p not in out:
            out.append(p)
            p = os.path.dirname(p)
    return out


def _git_kind(folder):
    """What a `write` folder's own `.git` is, by one `lstat` (a link is never followed): "folder",
    "file" (a file, a link or any other kind), or None where there is none."""
    try:
        st = os.lstat(os.path.join(folder, ".git"))
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError:
        return "folder"
    return "folder" if stat.S_ISDIR(st.st_mode) else "file"


# The links one `.git` is read through before the wall gives up on its end, the kernel's own bound.
_HOPS = 32


def _link_steps(w, writes):
    """A `write` folder's `.git` link read hop by hop, as the kernel reads it, never by one
    `realpath`: (steps, end), or None where `.git` is no link. `steps` is each path the reading
    passes through between the link and its end that lies inside a `write` folder, in order, the
    folder `w` left out: each folder on the way and each link of a chain (aw1's review 1, F1).
    `end` is the end's real path and its kind, "folder" or "file", or None where it lies outside
    every `write` folder, since the write rule already denies it there, or where the chain does
    not end (aw1's R2). An end that is not there is taken as a folder, the stricter rule."""
    git = os.path.join(w, ".git")
    if not os.path.islink(git):
        return None
    steps, at, todo, hops = [], w, [".git"], 0
    while todo:
        name = todo.pop(0)
        if name in ("", "."):
            continue
        if name == "..":
            at = os.path.dirname(at)
            continue
        step = os.path.join(at, name)
        bare = _bare(step)
        if bare not in (git, w) and bare not in steps and any(_within(bare, x) for x in writes):
            steps.append(bare)
        if not os.path.islink(step):
            at = step
            continue
        hops += 1
        try:
            target = os.readlink(step)
        except OSError:
            return steps, None
        if hops > _HOPS:
            return steps, None
        if target.startswith("/"):
            at = "/"
        todo = target.split("/") + todo
    end = _bare(at)
    steps = [s for s in steps if s != end]
    if not any(_within(end, x) for x in writes):
        return steps, None
    try:
        return steps, (end, "folder" if stat.S_ISDIR(os.lstat(end).st_mode) else "file")
    except OSError:
        return steps, (end, "folder")


def _held_folders(writes):
    """Each `write` folder that holds a `.git`, and each folder above it that lies inside a `write`
    folder: the folders whose move, swap or removal would take a `.git` from its place and let
    another be put there (row s2-sandbox-parent-rename)."""
    out = []
    for w in writes:
        if _git_kind(w) is None:
            continue
        p = w
        while p not in ("/", ""):
            if p not in out and any(_within(p, x) for x in writes):
                out.append(p)
            p = os.path.dirname(p)
    return out


def _git_rules(writes):
    """The `.git` rule's lines for the `write` folders; [] where none holds a `.git`. The first
    denies every write to its filters: a literal for each `.git`, a subpath too where it is a
    folder; where it is a link, a literal for each step of its reading inside a `write` folder,
    then, where it ends inside one, the same rule again on its end. The second denies the unlink
    of each of `_held_folders`, by its literal path: the kernel asks it of a rename's and a swap's
    source and of an `rmdir`, so none of those folders moves, is swapped or is removed, while
    what lies in it is still made, renamed and removed, and its own mode and times still set."""
    rules = []
    folders = _held_folders(writes)
    out = []
    for w in writes:
        kind = _git_kind(w)
        if kind is None:
            continue
        git = os.path.join(w, ".git")
        out.append(_filters([git], "literal"))
        if kind == "folder":
            out.append(_filters([git]))
        walk = _link_steps(w, writes)
        if walk is None:
            continue
        steps, end = walk
        if steps:
            out.append(_filters(steps, "literal"))
        if end is not None:
            out.append(_filters([end[0]], "literal"))
            if end[1] == "folder":
                out.append(_filters([end[0]]))
    if out:
        rules.append("(deny file-write* %s)" % " ".join(out))
    if folders:
        rules.append("(deny file-write-unlink %s)" % _filters(folders, "literal"))
    return rules


def _sandbox_exec_wrap(argv, *, read, write, net, home, contain=None):
    home_real = _canon(home)
    reads = [_canon(p) for p in read] + [os.path.dirname(argv[0])]
    writes = [_canon(p) for p in write]
    state, secret = (_secret_places(home_real, roots) for roots in _split_roots())
    rules = ["(version 1)", "(allow default)",
             '(deny file-write* (subpath "/"))',
             "(allow file-write* %s)" % " ".join(_DEVICES),
             "(deny file-read* file-write* %s)" % _filters(list(_DENIED) + [home_real])]
    if reads:
        rules.append("(allow file-read* %s)" % _filters(reads))
    if _parents(writes):
        rules.append("(allow file-read-metadata %s)" % _filters(_parents(writes), "literal"))
    if writes:
        rules.append("(allow file-read* file-write* %s)" % _filters(writes))
    if any(state):
        # the last matching rule wins: the state folders, what the lane handed inside one again,
        # then the `.git` rule, the secret roots and the check's tag, which hold there too
        rules.append("(deny file-read* file-write* %s)" % _place_filters(state))
        for verbs, kind, paths in (
                ("file-read*", "subpath", [_canon(p) for p in read]),
                ("file-read-metadata", "literal",
                 _parents([w for w in writes if _inside(w, state)])),
                ("file-read* file-write*", "subpath", writes)):
            back = [p for p in paths if _inside(p, state)
                    or (kind == "literal" and _is_place(p, state))]
            if back:
                rules.append("(allow %s %s)" % (verbs, _filters(back, kind)))
    rules += _git_rules(writes)
    rules.append("(deny file-read* file-write* %s)" % _place_filters(secret))
    if contain is not None:
        # mc2: signals and process reads stay in the check's own sandbox (a new-session child of
        # the check stays signalable), and the tag no process inside can shed
        rules.append("(deny signal process-info*)")
        rules.append("(allow signal process-info* (target same-sandbox))")
        # with the two above: another process's environment and arguments. The prefix is needed;
        # the exact names close nothing
        rules.append('(deny sysctl-read (sysctl-name-prefix "kern.procargs"))')
        rules.append("(deny mach-lookup)")
        rules.append("(allow mach-lookup %s)" % " ".join(
            '(global-name "%s")' % n for n in _CHECK_LOOKUPS))
        rules.append("(deny file-read* %s)" % _filters([os.path.dirname(contain)]))
        rules.append("(allow file-read* %s)" % _filters([contain], "literal"))
    port = _port(net)
    if port is not None or net in ("loopback", "none"):
        rules.append("(deny network*)")
    if net == "loopback":
        rules.append('(allow network* (remote ip "localhost:*"))')
    if port is not None:
        rules.append('(allow network-outbound (remote tcp "localhost:%d"))' % port)
    return [_SANDBOX_EXEC, "-p", "\n".join(rules)] + argv


# -- the Linux backend: bwrap (bubblewrap) -------------------------------------------------------

_BWRAP = "/usr/bin/bwrap"
# Emptied always (the home is added by its real path): the temp folder, and the runtime folder and
# `/var` whole, with every socket file in them (a container daemon's, the system bus, the
# account's agent, lxd's, sssd's, a `/var/run` that is a real folder): a read-only bind does not
# stop a connect, so a folder that may hold one is emptied, never kept. `/var/tmp` comes back
# empty inside it, as before.
_BWRAP_RUN = "/run"
_BWRAP_VAR = "/var"
_BWRAP_EMPTY = ("/tmp",)
# Emptied where they exist, by their real paths, so a link to a disk elsewhere is followed: the
# other homes and the mounted disks.
_BWRAP_EMPTY_IF = ("/home", "/media", "/mnt")
# `/nix` is emptied where it exists (its daemon's socket is under `/nix/var`) and its store alone
# comes back, read-only, since a CLI installed through nix runs from there.
_BWRAP_NIX = "/nix"
# The folders directly under `/` that stay, read-only: the system's own (`/etc`, `/sys`, and the
# program and library folders where they are real, not links into `/usr`), the ones a CLI is
# installed in (`/usr` with `/usr/local`, `/opt`, `/snap`, whose mounts are read-only images),
# and `/dev` and `/proc`, made fresh. Every other real folder there (`/var`, `/nix`, `/srv`,
# `/boot`, `/root`, a machine's own `/data`) is emptied, and what is bound comes back after it.
_BWRAP_KEEP = ("bin", "dev", "etc", "lib", "lib32", "lib64", "libx32", "opt", "proc", "sbin",
               "snap", "sys", "usr")
# What a CLI needs under `/var` to start and to reach the provider, bound back read-only after
# `/var` is emptied: the trust files a TLS client reads, where one is a link out of `/etc/ssl`
# into `/var` (openSUSE's `/etc/ssl/certs` and `/etc/ssl/ca-bundle.pem` point into
# `/var/lib/ca-certificates`), by the link's target. Nothing else: the CLI and its runtime start
# from the home and `/usr` (the target's are files there, or links into `/usr/share`).
_BWRAP_TLS = ("/etc/ssl/certs", "/etc/ssl/certs/ca-certificates.crt", "/etc/ssl/cert.pem",
              "/etc/ssl/ca-bundle.pem")
# Where `/etc/resolv.conf` points into `/run` or `/var`, what of it is bound back under net="all".
_RESOLV = "/etc/resolv.conf"
# al2's secret roots and this platform's place for the keychain.
_BWRAP_SECRET_ROOTS = SECRET_ROOTS + (".local/share/keyrings",)
_BWRAP_FLAGS = ("--die-with-parent", "--new-session", "--unshare-pid", "--unshare-ipc",
                "--unshare-uts", "--unshare-cgroup-try")
_TRIAL_TIMEOUT = 10
_TRIED = {}


def _bwrap_ready():
    """`_BWRAP` is an executable file and one namespace with a shard's flags starts; kept."""
    if _BWRAP not in _TRIED:
        _TRIED[_BWRAP] = _bwrap_trial(_BWRAP)
    return _TRIED[_BWRAP]


def _bwrap_trial(path):
    if not (os.path.isfile(path) and os.access(path, os.X_OK)):
        return False
    argv = ([path] + list(_BWRAP_FLAGS) + ["--unshare-net", "--ro-bind", "/", "/",
                                            "--dev", "/dev", "--proc", "/proc",
                                            "--tmpfs", "/tmp", "--", "/bin/true"])
    try:
        done = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin"},
                              timeout=_TRIAL_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def _bwrap_top(names=None):
    """Every real folder directly under `/` off `_BWRAP_KEEP`, by path. `names` stands in for
    the root's listing of real folders (a test cannot make a folder under `/`)."""
    if names is None:
        try:
            listed = os.listdir("/")
        except OSError:
            listed = []
        names = [n for n in listed
                 if os.path.isdir("/" + n) and not os.path.islink("/" + n)]
    return sorted("/" + n for n in names if n not in _BWRAP_KEEP)


def _bwrap_whole():
    """The folders emptied whole at their top, by their real paths: the runtime folder and `/var`."""
    return [os.path.realpath(p) for p in (_BWRAP_RUN, _BWRAP_VAR)]


def _bwrap_resolver():
    """What is bound back under net="all" for `/etc/resolv.conf`, where it points into a folder
    emptied whole: the file alone where it lies directly in that folder (a bind of the folder
    itself would bring back all of `/run`), else its own folder; None where it points elsewhere."""
    real = os.path.realpath(_RESOLV)
    if real == _RESOLV or not os.path.isfile(real):
        return None
    for whole in _bwrap_whole():
        if real != whole and _within(real, whole):
            folder = os.path.dirname(real)
            return real if folder == whole else folder
    return None


def _bwrap_back():
    """What the wall binds back read-only inside a folder it empties, by real path: each trust
    file of `_BWRAP_TLS` that is a link into `/var`, and the nix store where `/nix` is a folder."""
    var = os.path.realpath(_BWRAP_VAR)
    out = []
    for p in _BWRAP_TLS:
        real = os.path.realpath(p)
        if real != var and _within(real, var) and os.path.exists(real) and real not in out:
            out.append(real)
    store = os.path.join(_BWRAP_NIX, "store")
    if os.path.isdir(_BWRAP_NIX) and os.path.isdir(store):
        out.append(os.path.realpath(store))
    return out


def _depth(path):
    return 0 if path == "/" else path.rstrip("/").count("/")


def _bwrap_order(op):
    return _depth(op[0]), op[1]


def _bwrap_holds(ops, folders):
    """`ops` (path, rank, option), in their order, with the binds that hold `folders`
    (`_held_folders`) put in: a folder is bound on itself, writable, where the last mount over it
    is a writable bind of a folder above it, directly after that bind and before any other mount,
    several on one bind the shallower first. The folder is open already when it is held, so the
    hold changes no path's kind, and each later mount lands on top of it as it did without it,
    wherever a link takes it. None for a folder that is a mount itself; none below a read-only
    bind, where no rename is allowed and a writable bind would open it; and none below an empty
    folder, whose inside is not the disk's: a bind would show it."""
    after = {}
    for folder in folders:
        over = [i for i, op in enumerate(ops) if _within(folder, op[0])]
        if over and ops[over[-1]][0] != folder and ops[over[-1]][2] == "--bind":
            after.setdefault(over[-1], []).append((folder, 2, "--bind"))
    out = []
    for i, op in enumerate(ops):
        out.append(op)
        out += sorted(after.get(i, ()), key=lambda hold: _depth(hold[0]))
    return out


def _bwrap_wrap(argv, *, read, write, net, home, contain=None):  # noqa: ARG001 -- mc2
    if _port(net) is not None:
        raise ValueError("wall.wrap: net is %r, a mode held on macOS alone" % (net,))
    home_real = _canon(home)
    emptied = []
    for p in list(_BWRAP_EMPTY) + [_BWRAP_RUN, _BWRAP_VAR, os.path.join(_BWRAP_VAR, "tmp")] \
            + [p for p in _BWRAP_EMPTY_IF + (_BWRAP_NIX,) if os.path.isdir(p)] + _bwrap_top():
        q = os.path.realpath(p)
        if q not in emptied:
            emptied.append(q)
    if home_real not in emptied:
        emptied.append(home_real)
    reads = [_canon(p) for p in read] + [os.path.dirname(argv[0])] + _bwrap_back()
    resolver = _bwrap_resolver() if net == "all" else None
    if resolver:
        reads.append(resolver)
    writes = [_canon(p) for p in write]
    # bwrap mounts in argument order: the shallower first, an empty folder before a bind at the
    # same path, a write after a read, so the deeper and the later win
    ops = [(d, 0, "--tmpfs") for d in emptied] + [(d, 1, "--ro-bind") for d in reads] \
        + [(d, 2, "--bind") for d in writes] \
        + [(os.path.join(d, ".git"), 3, "--ro-bind") for d in writes if _git_kind(d)]
    ops.sort(key=_bwrap_order)
    # each folder above a worktree that lies inside a `write` folder: Linux refuses the move of a
    # mount point alone, and the folder above one would take the worktree with it
    held = _held_folders(writes)
    held_ops = _bwrap_holds(ops, held)
    out = [_BWRAP] + list(_BWRAP_FLAGS)
    if net in ("loopback", "none"):
        out.append("--unshare-net")
    out += ["--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc"]
    seen = set()
    for path, _, flag in held_ops:
        if (path, flag) in seen:
            continue
        seen.add((path, flag))
        out += [flag, path] if flag == "--tmpfs" else [flag, path, path]
    # last, each secret root a shard could still see, by its real path: inside a bound folder,
    # or outside every emptied one (a link under the home that points out of it)
    bound, covered = reads + writes, []

    def cover(roots):
        for rel in roots:
            p = os.path.join(home_real, rel)
            for q in _starred(*os.path.split(p[:-1])) if rel.endswith("*") else [_canon(p)]:
                if any(_within(q, c) for c in covered) or not os.path.exists(q):
                    continue
                if any(_within(q, b) for b in bound) or not any(_within(q, e) for e in emptied):
                    covered.append(q)
                    out.extend(["--tmpfs", q] if os.path.isdir(q)
                               else ["--ro-bind", "/dev/null", q])
    state = _split_roots()[0]
    cover(state)
    if covered:     # what the lane handed inside a covered state folder comes back, as above
        handed = [_canon(p) for p in read] + writes + [os.path.join(d, ".git") for d in writes]
        back = [op for op in dict.fromkeys(ops) if op[2] != "--tmpfs" and op[0] in handed
                and any(op[0] != c and _within(op[0], c) for c in covered)]
        # the held folders are found again among these binds, each inside a cover: one that no
        # bind lies over stays on the cover, hidden
        for path, _, flag in _bwrap_holds(back, held):
            out += [flag, path, path]
        covered = []
    cover([r for r in _BWRAP_SECRET_ROOTS if r not in state])
    return out + ["--"] + argv
