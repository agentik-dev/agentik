"""The gate queue (design/gate-r1.md, packets S38 and S47): one queue per state root, run
by one detached runner, one running per key under a load ceiling.

`enqueue` writes `<state>/gate/queue/<id>.json`, its `key` the device and inode of the repo's
git common dir, so a repo and its worktrees are one key however they are spelled; `serve` is
the runner, which holds a set of children and polls them. It starts the oldest entry whose key is free and none of whose lock paths
exists or is named by a running entry; a second start waits for the ceiling (`_over`). Each
child runs in its own process group in its repo; at its end the runner writes
`<state>/gate/<id>/log` and then `result.json`, drops the entry from the queue, and tells
the caller's inbox (and ntfy when configured). `wait`, `status` and the inbox are reads. The
tool reports exit codes and judges none: 124 is the wall's cut, 125 a runner that died, 126
a lock held past the wall, 127 a command that could not start. Every effect the runner has
(the clock, spawn, flock, the group kill, the POST, the load, the cores, the head and the
machine's reads) is in Fx, so a test fakes each one.

A result also says what the machine was doing (packet gl1): `load`, `{"start": [a, b, c],
"end": [a, b, c]}`, the three load averages read just before the spawn and just after the
child is reaped; `beside`, the ids running when the job started, oldest first; `dirty`,
`{"start": n, "end": n}`, the lines of `git status --porcelain --untracked-files=all` in the
job's folder, read as `_head` reads git, with `-c core.fsmonitor=false` so it starts no daemon
and writes nothing there. A side is null where it was not read (no work tree,
git failing or past `GIT_WAIT`, a read that raised, which logs one line); a job the runner
did not start and end itself (127's end, 125, 126, a caller's 130 before a start) holds the
keys with those sides null, and `beside` null when it was not read. A result older than the
keys holds none, and every reader takes an absent key as null. No read holds a start or
moves a job's `seconds`; `_over` reads the one-minute load apart.

A result's last key, `make_env` (packet land5-publish, review 1 F2), names those of
`MAKEFLAGS`, `MFLAGS`, `GNUMAKEFLAGS` and `MAKEFILES` that are set in the job's environment,
sorted, `[]` when none, null where the entry's env is no mapping: a `make check` run under one
of them may run nothing, and `gate publish` proves a check only where the list is there and
empty. A job's environment is its caller's less its secrets (gs1-gate-env): `enqueue` and
`_requeue` write no name that reads as a secret's and no value of a known token's shape
(`withheld`), the entry's `withheld` lists the names, and the job runs without them, so no file
of the state root holds one of the environment; a command's own words are kept as typed. An
older plugin's entry runs as it was written. `show` is `gate show`, one entry with the names of
its environment and none of its values.

A result has a second form (hq ADR 138): `_finish`, and `_not_rerun` for a rerun that never ran,
upserts its `gate_jobs` row in the machine's store, `state.db`, where that file stands already
(`_store_row`). The file stays the one every
reader takes, and a store that fails changes no job; `import_results` is `gate import-results`.

A result follows the chain (packet nw2-chain-inbox, design/31 items 8 to 12). `enqueue` writes
`chain` on every entry (`chain_for`): the chain's name where the caller is a chain's sitting or
its helper and, where the chain's home holds `sitting.json`, the session it names; else null,
and null under `--session`. A chain's result keeps `chain` and `label` and its line goes to
`<state>/respawn/<chain>/inbox/`, never a session's; a result with no chain goes to its
caller's inbox as before, and its keys and line are the pin's. `inbox_take` takes a session's
own lines, then its chain's (`chain_taker`), by the same rename under the same bounds; a
sitting whose respawn mark is confirmed (`sitting_closed`) is shown each chain line once and
leaves the file for the successor; a chain line older than `OLD_LINE` is set aside into
`inbox/old/` and counted. `wait_chain` is `gate wait --chain`. An estimate counts the greens of
one command kind (`command_kind`).

One check proves a landing (packet nw5-check-proof, design/31 items 21 to 24). `gate run
<worktree> --check` queues `CHECK_JOB`, which runs `land.run_check` there: `make check` without
the eight names `land.main` drops and `gate.check_drop`'s, writing `<state>/gate/<id>/check.json`
(0600, written then renamed) at its start with a null `exit` and again at its end. Nothing else
writes that file; `_prune` removes it with its folder. Its kind is `make check`; `gate publish`
takes no such job's result as a proof, but takes its record where it is the newest of main's
head tree and holds `publish.record_proves`'s tests (packet sq4-tree-proof).

Where main's `.claude/agentik/config.yaml` holds `gate.checkout: commit`, the job's command has
two more words, the commit and the repository's common directory (row s2aa-gate-checkout;
`commit_check`): the runner starts it in that directory, and it checks a checkout of that commit,
so what becomes of the queued folder moves neither the check nor its result.

Where the checked commit's `make check` selects components, check.json also holds `land.COVERAGE`:
the tree the selection is counted from, the head's, why, and the components completed; the job's
result.json holds the same four (item 1.4b). The store's row has no column for them.

The job removes its checkout; the runner removes what a job could not, one ended by SIGKILL or
by its runner's death. `_finish` and `_recover` take the folder of the job they end
(`_drop_checkout`), once its process group is gone, after the result, the inbox line and the
entry's end; the folder is computed from the entry's own environment, as the job computed it. At
its start, after `_recover`, the runner sweeps the folder of its own state root
(`_sweep_checkouts`), where each name that is no queued or running id goes. A removal or a sweep
that fails is one line of the runner's log and changes no result, exit code or inbox line.
"""

from __future__ import annotations

import bisect
import fcntl
import fnmatch
import io
import json
import math
import os
import re
import shlex
import shutil
import signal
import stat
import statistics
import subprocess
import sys
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from agentik_term import term
from .ids import SESSION_ID as _SID
from . import install
from . import machine
from .config import PRIVATE_MARK as PRIVATE_MARK
from . import state as statefile
from . import store

ID = re.compile(r"^\d{8}-\d{6}-[1-9]\d{0,11}\Z")
WALL = 5400
# p1b change 3: a --check job's default wall, from its own history: CHECK_WALL_FACTOR times the
# median of its key's greens of its own command form, times 1 + the load per core at its start,
# between CHECK_WALL_FLOOR and CHECK_WALL_CEILING; where it has no estimate, the configured wall
# but never below WALL, so a full check queued without --wall never gets less than WALL at any
# length of history (row p1b-check-guards R8; --wall by hand still sets any wall). The user layer's
# check_wall_factor, check_wall_floor and check_wall_ceiling replace the three, but the floor
# never falls below WALL or the configured wall: a computed wall only ever raises a full check's
# (row p1b-check-guards P9; a median of short checks once gave 1800 s), and a factor that makes
# the product too big or not finite is the ceiling (N3).
CHECK_WALL_FACTOR = 2
CHECK_WALL_FLOOR = WALL
CHECK_WALL_CEILING = 14400
REACHED = "check-affected: run "      # the line check-affected writes before each component
REACHED_CHUNK = 1 << 20
REACHED_LINE = 4096                   # the most of a line carried across a chunk's start
IDLE = 60.0
POLL = 1.0
GRACE = 5.0
WAIT_POLL = 5
WAIT_FIRST, WAIT_GROWTH = 0.1, 1.5      # `wait`'s first sleep, and how much longer each next one is
KEEP = 14 * 86400
TAKE = 3
DONE_SHOWN = 5
REPO_SHOWN = 20             # `status --repo`'s done lines before its more line (packet rw3, R5)
CUT_WALL, CUT_DIED, CUT_LOCK = "wall cut", "runner died", "lock wait cut"
CUT_CALLER, CALLER_EXIT = "caller cut", 130     # a cancel mark's cut (fw5 R4)
MORE = "{n} more: agentik session gate status"
MORE_REPO = "{n} more: agentik session gate status --repo {path} --json"
LAND_JOB = ("gate", "land", "--in-job")     # a landing's job, then repo, branch, sha, merge
TRAIN_JOB = ("gate", "train", "--in-job")   # a train's job, then repo and the triples (sq2a)
CHECK_JOB = ("gate", "run", "--check", "--in-job")    # a kept check's job, then its worktree,
                                                      # or worktree, sha and common directory
PUBLISH_CHECK = ("gate", "publish", "--in-job")       # pp1 R2: publish's check, then repo, sha
ENTRY_KEYS = ("id", "repo", "command", "env", "locks", "wall", "label", "caller", "queued",
              "key", "key_name", "chain")
RESULT_KEYS = ("id", "repo", "command", "exit", "started", "ended", "seconds", "log",
               "caller", "cut", "head", "key", "load", "beside", "dirty", "make_env")
MAKE_ENV = ("MAKEFLAGS", "MFLAGS", "GNUMAKEFLAGS", "MAKEFILES")    # land5 review 1, F2
SIDES = ("start", "end")    # the two sides of `load` and `dirty` (packet gl1, R1)
INBOX_KEYS = ("at", "kind", "id", "repo", "exit", "seconds", "log")
RUNNER_KEYS = ("pid", "since", "running")
DONE_KEYS = ("id", "repo", "exit", "seconds", "cut", "load", "beside", "dirty")  # gl1 R4
GATE_DEFAULTS = {"ntfy_url": None, "ntfy_topic": None, "wall": WALL}
MAX_RUNNING = 3             # gate.max_running's default (packet S47, ruling 4)
LOAD_SHARE = 0.75           # gate.load_ceiling's default, as a share of the cores
START_SETTLE = 60.0         # the seconds between two starts, since a load average lags
GIT_WAIT = 10.0
EST_SCAN = 200              # the results an estimate reads, newest first (packet FW2, R4)
EST_GREENS = 5              # the greens of one key it keeps
EST_LEAST = 3               # under this many, a key has no estimate
_HEAD = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
DOT_GIT_MOST = 4096         # a `.git` file or a `commondir` is one short line
CHAIN_VAR = "CLAUDE_SESSION_CHAIN"          # resolver.CHAIN_VAR (a test pins both)
CHAIN_RE = re.compile(r"^(?!\.+\Z)[A-Za-z0-9._-]{1,64}\Z")    # resolver.CHAIN_RE
SITTING = "sitting.json"            # the chain home's word on its live sitting (nw2 R2)
MARKER, CONFIRMED = "respawn.json", "respawn-main.json"     # hooks.MARKER, hooks.CONFIRMED
SHOWN = "gate-shown.json"           # a closed sitting's chain lines already shown, by id
OLD_LINE = 86400.0                  # a chain line older than this is set aside (nw2 R2)
LABEL_MOST = 48                     # a chain line's label, in bytes (nw2 R3)
END_MOST = 10 ** 12                 # an end time at or above this is no time (rs2 review 2, F1)
CHAIN_KEYS = ("chain", "label")     # a chain's result's keys after RESULT_KEYS
MEASURE_KEYS = ("waited", "cpu_seconds", "tree", "peak_mb", "cpu", "mem_mb")    # hw1 W2, hw6 R6
FAIL_MOST = 80                      # a red line's failing text, in bytes (hw1 W5)
FAIL_LINE = re.compile(r"^(?:--- FAIL|FAIL|ERROR|make(?:\[\d+\])?: \*\*\*)"
                       r"|AssertionError|^(?:E\s+)?(?:[A-Za-z_][\w.]*)?Error:")
MAKE_FAIL = re.compile(r"^make(?:\[\d+\])?: \*\*\*")     # make's own; another is said first (R3)
WITHIN_MOST = 100                   # `gate run --within`'s bound, in seconds (hw1 W1)
QUEUED = 75                         # `--within`'s exit when the job is still open
TAIL = 20                           # a red's log lines `--within` prints
CHAIN_INBOX_KEYS = ("chain", "head", "dirty", "label")
CLOSED_WORDS = "this sitting has closed: the line stays for the successor"
OPEN_NAMED = 3                      # the open jobs a start line names, then `and N more`
JOB_MARK = "CLAUDE_SESSION_GATE_JOB"    # each job's env names its own id (packet FW4c, R2)
OLD_ENTRY = 3600.0                  # an entry this old is never passed over (hw5 F1)
LIGHT_WALL = 120                    # a light job's wall, and its most (hw5 F2)
RERUN_WAIT = 1800.0                 # a rerun not started this long after its flake goes (F3)
FLAKE_TAIL = 64 * 1024              # the log's bytes a flake's stop line is looked for in
STOP_LINES = (b"bounded: stop: lock", b"bounded: stop: load", b"bounded: stop: wall",
              b"panic: test timed out")         # land.STOPS's and Go's (a test pins both)
PYTEST_TIMEOUT = re.compile(rb"^(?:\++ Timeout \++|E? *Failed: Timeout >.*)$", re.M)
NOT_FLAKE = (b"--- FAIL", b"AssertionError", b"WARNING: DATA RACE")
RED_KEYS = ("ceiling", "alongside")     # a red that ran, after MEASURE_KEYS (hw5 F3)
HOLD_KEYS = ("load_held", "load_most")  # Required pair, including results from older runners.
LOAD_KEYS = ("load_alone", "load_alone_no_jobs") + HOLD_KEYS
MARK_KEYS = ("flake", "rerun", "rerun_of", "dropped", "over", "guard_unread", "would_hold") + LOAD_KEYS
CLASS_KEYS = ("cpu", "mem_mb")          # an entry's class, after the pin's keys (hw6 B1, R1)
HISTORY = 5                             # the results of one folder and command a class reads
MEM_PLUS = 1.25                         # a peak's, or a JVM heap's, grant: it plus a quarter
SAMPLE_EVERY = 10.0                     # seconds between two samples of a job's group (B2)
SNAP_EVERY = 10.0                       # the seconds one folder's snapshot is reused (B3, B4)
BUDGET_PASS = 600.0                     # an entry held this long by the budget is not passed
HOLD_MAX = 1200                         # a guard's hold of one entry, at most (B4)
GUARDS = ("load", "pressure", "disk")
GRANT_ENV = ("AGENTIK_CPUS", "AGENTIK_MEM_MB", "GOMAXPROCS")   # B5; no digest counts them
TIME_FACTOR = "AGENTIK_TEST_TIME_FACTOR"    # a test's own bounds, lengthened (row 236)
FACTOR_CALM, FACTOR_LOADED = 3, 4       # the gate's factor at or under the ceiling, and over it
HOLDS = "holds.json"                    # the runner's word on what holds each entry, since when
FLAKE, NOT_RERUN = "load", "load, not rerun"
GROUP_LOOKS, GROUP_LOOK = 40, 0.05      # the looks for a job's group to be gone, and between them
RECLAIM_WORDS = ("machine", "reclaim", "--run")     # hw10 R1: the reclaim job's last words
RECLAIM_EVERY = 3600.0                  # hw10 R6: the gate queues no reclaim within this of one
RECLAIM_WALL = 900                      # sw13 D1: the reclaim job's wall, above LIGHT_WALL
RECLAIM_READ = 200                      # the newest results R6 reads for the last reclaim
# gs1-gate-env: what reads as a secret's name, in whole segments between underscores, any case.
# DB_PASS's and MYSQL_PWD's are there since both are in use; PWD and OLDPWD name a folder.
SECRET_SEGMENTS = frozenset(("TOKEN", "SECRET", "PASSWORD", "PASSWD", "PASSPHRASE", "CREDENTIAL",
                             "CREDENTIALS", "APIKEY"))
SECRET_PAIRS = frozenset((a, "KEY") for a in ("API", "ACCESS", "PRIVATE", "SECRET"))
SECRET_ENDS = ("_PASS", "MYSQL_PWD")
SECRET_NAMES = frozenset(("PGPASSWORD", "SSHPASS", "GH_PAT", "NPM_AUTHTOKEN"))   # review 1, O1
SECRET_START = "OP_SESSION_"
PLACE_ENDS = ("_FILE", "_PATH", "_DIR", "_SOCK")    # it names a place, not a secret
# A value's known shapes, whatever its name: GitHub's, Anthropic's, Slack's and AWS's tokens, an
# age or PEM private key, a URL with a password in it. A token stands after no letter or digit
# but an escape's (review 1, F9).
SECRET_VALUE = re.compile(
    r"(?:(?<![A-Za-z0-9])|(?<=\\[nrt])|(?<=%[0-9A-Fa-f]{2}))"
    r"(?:gh[pousr]_[A-Za-z0-9_.-]{16}|github_pat_[A-Za-z0-9_]{16}"
    r"|sk-ant-[A-Za-z0-9_-]{16}|xox[A-Za-z]-[A-Za-z0-9-]{10}|AKIA[A-Z0-9]{16}"
    r"|AGE-SECRET-KEY-(?:PQ-)?1)|-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY"
    r"|://[^\s/?#:]*:[^\s/?#]+@")
LISTS = frozenset(("PATH", "MANPATH", "INFOPATH", "FPATH"))     # F5: places, not read by value
# git's counted pairs: it refuses to start where a counted name is missing.
GIT_COUNT = "GIT_CONFIG_COUNT"
GIT_PAIR = re.compile(r"(GIT_CONFIG_(?:KEY|VALUE)_)(0|[1-9][0-9]{0,9})")
PUSHURL = re.compile(r"remote\..+\.pushurl", re.I | re.A)
GIT_NUMBER = re.compile(r"[ \t\n\v\f\r]*\+?[0-9]{1,10}")      # a count as git reads one


class GateError(Exception):
    """A refusal before anything is queued: the CLI says it and exits 2."""


# ---- paths and files ---------------------------------------------------------

def gate_dir(root) -> Path:
    return Path(root) / "gate"


def _queue(root) -> Path:
    return gate_dir(root) / "queue"


def entry_dir(root, gid: str) -> Path:
    return gate_dir(root) / gid


def result_path(root, gid: str) -> Path:
    return entry_dir(root, gid) / "result.json"


def cancel_path(root, gid: str) -> Path:
    """The cancel mark of entry `gid` (fw5 R4): its caller left the wait with no result."""
    return _queue(root) / f"{gid}.cancel"


def cancel(root, gid: str) -> None:
    """Write `gid`'s cancel mark, atomically. Only the runner acts on it: an entry not started
    is closed unrun, a running one cut as the wall cuts; both read exit 130, `caller cut`."""
    _mkdir(_queue(root))
    _write_private(cancel_path(root, gid), "")


def drop_path(root, gid: str) -> Path:
    """Build 2, S7: the mark of a drop in hand, flocked by its `gate drop` while it works; the
    entry itself is never moved."""
    return _queue(root) / f"{gid}.drop"


def _hand(root, gid: str):
    """Open and flock `gid`'s drop mark, made 0600 where it is not there; the open file. One
    a sweep unlinked while this waited on its flock is opened again."""
    path = drop_path(root, gid)
    for _ in range(5):
        fh = os.fdopen(os.open(path, os.O_RDWR | os.O_CREAT, 0o600), "r+")
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            same = os.fstat(fh.fileno()).st_ino == os.stat(path).st_ino
        except OSError:
            same = False
        if same:
            return fh
        fh.close()
    raise OSError(f"the drop mark of {gid} kept moving")


def _sweep_drops(root, tell=None) -> set:
    """Build 2, S7: the ids a drop has in hand, each mark whose flock is held; a mark whose
    flock is free is a dead drop's and goes, its entry then queued as it was, or, where the
    drop wrote its result, dropped by the step as any entry beside its result is. Before the
    mark goes its id is handed to `tell` (`_sweep_told`), since the mark may be all that still
    names a job whose drop died before it told anyone (s2-gate-import-drift R24)."""
    held = set()
    try:
        names = os.listdir(_queue(root))
    except OSError:
        return held
    for name in names:
        gid = name[:-5] if name.endswith(".drop") else ""
        if not ID.match(gid):
            continue
        try:
            fd = os.open(_queue(root) / name, os.O_RDONLY)
        except OSError:
            continue
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            held.add(gid)
        else:
            if tell is not None:
                tell(gid)
            _unlink(_queue(root) / name)
        finally:
            os.close(fd)
    return held


def _sweep_marks(root) -> None:
    """A mark whose entry is gone (its job ended before the mark landed) goes."""
    try:
        names = os.listdir(_queue(root))
    except OSError:
        return
    for name in names:
        if name.endswith(".cancel") and ID.match(name[:-7]) \
                and not (_queue(root) / f"{name[:-7]}.json").exists():
            _unlink(_queue(root) / name)


def _inbox(root, sid: str) -> Path:
    return Path(root) / "sessions" / sid / "inbox"


def _mkdir(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True, mode=0o700)


def _write_private(path: Path, text: str) -> None:
    """Mode 0600, written to a dot file beside it, then renamed over it."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(text)
    os.replace(tmp, path)


def unique_object(pairs):
    """Reject ambiguous evidence before a later JSON field can replace an earlier one."""
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate field in JSON record")
    return obj


def _load(path: Path, strict: bool = False) -> dict | None:
    """The file's mapping, or None. hw6 B6: with `strict`, a file that is there and cannot be
    read, or that is no JSON mapping (fix 1, F3), raises GateError, so an unreadable gate is
    told from an empty one."""
    try:
        d = json.loads(Path(path).read_text(), object_pairs_hook=unique_object)
    except FileNotFoundError:
        return None
    except OSError as err:
        if strict:
            raise GateError(f"{path}: {err.strerror or err}") from err
        return None
    except (ValueError, RecursionError) as err:
        if strict:
            raise GateError(f"{path}: it does not parse ({err})") from err
        return None
    if strict and not isinstance(d, dict):
        raise GateError(f"{path}: it is no mapping")
    return d if isinstance(d, dict) else None


def _listdir(path, strict: bool = False) -> list[str]:
    """The folder's names, [] where it is not there; hw6 B6: with `strict`, a folder that
    cannot be read raises GateError."""
    try:
        return os.listdir(path)
    except FileNotFoundError:
        return []
    except OSError as err:
        if strict:
            raise GateError(f"{path}: {err.strerror or err}") from err
        return []


def _unlink(path: Path) -> None:
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def _counter(gid: str) -> int:
    return int(gid.rsplit("-", 1)[1])


def _hm(ts) -> str:
    return time.strftime("%H:%M", time.localtime(ts)) if isinstance(ts, (int, float)) else "?"


def _minutes(seconds) -> str:
    return str(round(seconds / 60)) if isinstance(seconds, (int, float)) else "?"


def _alive(pid) -> bool:
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:                            # a runner that is our own child is a zombie once dead
        reaped, _ = os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:       # not our child: kill(0) said enough
        return True
    except OSError:
        return True
    return reaped == 0


def _config(env, log=None) -> dict:
    """The gate section's user layer (packet ruling 4): ntfy_url, ntfy_topic, wall, and
    S47's load_ceiling and max_running when set."""
    from . import resolver
    return resolver.gate_config(env, log)


# ---- the key -----------------------------------------------------------------

_PC_CASE_SENSITIVE = 11


def _real(path: str) -> str:
    try:
        return os.path.realpath(path)
    except (OSError, ValueError):
        return path


def _stat_key(path: str) -> str:
    """`<st_dev>:<st_ino>`, since on a case-insensitive disk realpath keeps the typed case;
    a path that cannot be statted keeps its realpath."""
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return _real(path)
    return f"{st.st_dev}:{st.st_ino}"


def _short_read(path: str) -> str | None:
    """A regular file's head, or None: a FIFO at `.git` must not hold the runner."""
    try:
        if not os.path.isfile(path):
            return None
        with open(path, errors="replace") as fh:
            return fh.read(DOT_GIT_MOST)
    except (OSError, ValueError):
        return None


def _common_dir(repo: str) -> str | None:
    """With no git to ask: `<repo>/.git`, or, where that is a file, the common dir its
    `gitdir:` leads to, by the same two reads git makes (`commondir`, relative to the
    gitdir, is absent in a submodule's, which is its own common dir). None for no `.git`,
    or one that leads nowhere."""
    dot = os.path.join(repo, ".git")
    if os.path.isdir(dot):
        return dot
    text = _short_read(dot)
    if text is None or not text.startswith("gitdir:"):
        return None
    gitdir = os.path.join(repo, text[len("gitdir:"):].strip())
    back = (_short_read(os.path.join(gitdir, "commondir")) or "").strip()
    common = os.path.join(gitdir, back) if back else gitdir
    return common if os.path.isdir(common) else None


def _fallback_key(repo: str) -> str:
    """The key with no answer from git, computed as a sibling's was: the common dir's when
    it can be found, else the repo's own."""
    return _stat_key(_common_dir(repo) or repo)


def repo_key(repo: str) -> str:
    """The identity of `git -C <repo> rev-parse --git-common-dir`, so a repo and its
    worktrees are one key; no git tree, or git failing, `_fallback_key`. `GIT_*` in the
    caller's environment would name another tree, so none reaches git. Git takes no bare
    repository it finds by folder: a bare one's own folder has the same key from
    `_fallback_key`, and a folder in the shape of one that a commit brought names no other
    repository's key by its `commondir`. Never raises."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        p = subprocess.run(["git", "-c", "safe.bareRepository=explicit", "-C", repo, "rev-parse",
                            "--git-common-dir"], env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=GIT_WAIT)
        out = p.stdout.rstrip("\n") if p.returncode == 0 else ""
    except (OSError, ValueError, subprocess.SubprocessError):
        out = ""
    return _stat_key(os.path.join(repo, out)) if out else _fallback_key(repo)


def _head(repo: str) -> str | None:
    """`git -C <repo> rev-parse HEAD`, with no `GIT_*` from the caller, under `GIT_WAIT`:
    40 or 64 hex digits, else None (packet FW2, R2). Never raises."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        p = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=GIT_WAIT)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    out = p.stdout.strip() if p.returncode == 0 else ""
    return out if _HEAD.match(out) else None


def _tree(repo: str, rev: str = "HEAD") -> str | None:
    """`git -C <repo> rev-parse HEAD^{tree}`, run as `_head` runs git: the head's tree, or that of
    the commit `rev`, else None (hw1 W2). Never raises."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        p = subprocess.run(["git", "-C", repo, "rev-parse", "-q", "--verify", rev + "^{tree}"],
                           env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=GIT_WAIT)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    out = p.stdout.strip() if p.returncode == 0 else ""
    return out if _HEAD.match(out) else None


def clean_tree(repo: str) -> str | None:
    """The head's tree where the folder is a work tree with no status line, untracked files
    counted; None for a dirty tree or one git cannot read, which is never matched (hw1 W4)."""
    return _tree(repo) if _dirty(repo) == 0 else None


def _branch_name(ref: str) -> str | None:
    """Strip only Git's branch namespace. Abbreviations depend on unrelated tags."""
    if ref.startswith("refs/heads/"):
        return ref.removeprefix("refs/heads/") or None
    return None


def _branch(repo: str) -> str | None:
    """`git -C <repo> symbolic-ref -q HEAD`, run as `_head` runs git: the checked-out
    branch, else None (a detached head, no work tree, git failing; packet rw3, R3). Never
    raises."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        p = subprocess.run(["git", "-C", repo, "symbolic-ref", "-q", "HEAD"],
                           env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=GIT_WAIT)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return _branch_name(p.stdout.removesuffix("\n")) if p.returncode == 0 else None


def top_level(repo: str) -> str:
    """Build 2, S3: a folder's worktree, `git -C <repo> rev-parse --show-toplevel` resolved;
    the resolved folder where it is in no checkout or git fails. Never raises."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        p = subprocess.run(["git", "-C", repo, "rev-parse", "--show-toplevel"], env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=GIT_WAIT)
        out = p.stdout.rstrip("\n") if p.returncode == 0 else ""
    except (OSError, ValueError, subprocess.SubprocessError):
        out = ""
    return _real(out) if out else _real(repo)


def worktree(e: dict):
    """Build 2, S3: the worktree an entry's light-class tests read, its `top` where the entry
    holds one (its folder was below its worktree's top), else its `repo`."""
    t = e.get("top")
    return t if isinstance(t, str) and t else e.get("repo")


def repo_path(path) -> str | None:
    """A folder as `status --repo` compares it (packet rw3, R2): the real path of its absolute
    form, which for a path that does not exist is its absolute, normal form, any parent that
    exists resolved. None for what is not a non-empty string. Never raises."""
    if not isinstance(path, str) or not path:
        return None
    try:
        return os.path.realpath(os.path.abspath(path))
    except (OSError, ValueError):
        return os.path.normpath(path)


def land_branch(command) -> str | None:
    """The branch of a landing's job, a command holding `gate land --in-job` and then four
    words, repo, branch, sha and merge file (packet rw3, R3); else None."""
    if not isinstance(command, list):
        return None
    for i in range(len(command) - 6):
        if tuple(command[i:i + 3]) == LAND_JOB:
            words = command[i + 3:i + 7]
            return words[1] if all(isinstance(w, str) and w for w in words) else None
    return None


def train_branches(command) -> list[str] | None:
    """The branches of a train's job, in order: the command a runner's argv, then `gate train
    --in-job` at once, as `check_worktree` reads its own, then a repo and two or more triples
    of branch, sha and merge file, each a non-empty string (packet sq2a-train, R1; build 2,
    T3); else None, so a command that only holds the words is no train."""
    n = len(self_argv())
    if not isinstance(command, list) or not _runner_argv(command[:n]) \
            or tuple(command[n:n + len(TRAIN_JOB)]) != TRAIN_JOB:
        return None
    words = command[n + len(TRAIN_JOB):]
    if len(words) < 7 or (len(words) - 1) % 3 \
            or not all(isinstance(w, str) and w for w in words):
        return None
    return words[1::3]


def _runner_argv(words) -> bool:
    """Whether `words` are a runner's argv as `self_argv` writes it: an interpreter's absolute
    path, `-I -X pycache_prefix=...`, and a path ending in this plugin's launcher. The paths
    may differ between installs (packet nw5-check-proof, brief 3, R4)."""
    head = self_argv()
    if len(words) != len(head) or not all(isinstance(w, str) and w for w in words):
        return False
    return os.path.isabs(words[0]) and words[1:3] == head[1:3] \
        and words[3].startswith("pycache_prefix=") \
        and os.path.basename(words[4]) == os.path.basename(head[4])


def _check_words(command) -> list[str] | None:
    """What follows a kept check's job, the whole command a runner's argv, then `gate run --check
    --in-job` (packet nw5-check-proof, brief 2, R4 and R5; brief 3, R4): one word, its worktree,
    or three, its worktree, a full sha and the repository's common directory (row
    s2aa-gate-checkout, P2-2); else None."""
    n = len(self_argv())
    if not isinstance(command, list) or not _runner_argv(command[:n]) \
            or tuple(command[n:n + len(CHECK_JOB)]) != CHECK_JOB:
        return None
    words = command[n + len(CHECK_JOB):]
    if len(words) not in (1, 3) or not all(isinstance(w, str) and w for w in words):
        return None
    if len(words) == 3 and not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", words[1]):
        return None
    return words


def check_worktree(command) -> str | None:
    """The worktree of a kept check's job of either form (`_check_words`); else None."""
    words = _check_words(command)
    return None if words is None else words[0]


def commit_check(command) -> tuple[str, str, str] | None:
    """(worktree, sha, common directory) of a kept check's job that runs in a checkout of the
    sha; else None, also for one that runs in its worktree."""
    words = _check_words(command)
    return None if words is None or len(words) != 3 else (words[0], words[1], words[2])


def _check_of(command) -> tuple[str | None, str | None] | None:
    """What makes two kept checks one job (P2-3): the worktree, and the sha of the form that has
    one; None for another command."""
    words = _check_words(command)
    return None if words is None else (repo_path(words[0]), words[1] if len(words) == 3 else None)


def publish_check(command) -> tuple[str, str] | None:
    """(repo, sha) of the check `gate publish` queues where nothing proves main's head (packet
    pp1-publish-proof, R2): a runner's argv, then `gate publish --in-job`, the repo and a full
    sha; else None."""
    n = len(self_argv())
    if not isinstance(command, list) or len(command) != n + len(PUBLISH_CHECK) + 2:
        return None
    if not _runner_argv(command[:n]) or tuple(command[n:n + len(PUBLISH_CHECK)]) != PUBLISH_CHECK:
        return None
    repo, sha = command[-2:]
    if not (isinstance(repo, str) and repo and isinstance(sha, str)
            and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha)):
        return None
    return repo, sha


def _dirty(repo: str) -> int | None:
    """The count of lines of `git -C <repo> --no-optional-locks -c core.fsmonitor=false status
    --porcelain --untracked-files=all`, run as `_head` runs git: no `GIT_*` from the caller,
    under `GIT_WAIT`. None when the folder is in no work tree, git fails or the wait passes
    (packet gl1, R1). Never raises. The read starts no fsmonitor daemon and writes nothing in
    the job's `.git`, whatever the repo's config says (review 1, F2)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        p = subprocess.run(["git", "-C", repo, "--no-optional-locks", "-c",
                            "core.fsmonitor=false", "status", "--porcelain",
                            "--untracked-files=all"], env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=GIT_WAIT)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return sum(1 for x in p.stdout.split(b"\n") if x) if p.returncode == 0 else None


def entry_key(e: dict) -> str:
    """The entry's key; an older queue's entry, with none, computes it from its repo."""
    k = e.get("key")
    if isinstance(k, str) and k:
        return k
    repo = e.get("repo")
    return _fallback_key(repo) if isinstance(repo, str) else ""


def key_name(e: dict) -> str:
    """The name of an entry's key in a `waits on key` line, since a device and an inode
    name no repo: its repo's basename, written beside the key, or read from an older
    entry's repo."""
    n = e.get("key_name")
    if isinstance(n, str) and n:
        return n
    repo = e.get("repo")
    return os.path.basename(repo) if isinstance(repo, str) else ""


def lock_path(path: str) -> str:
    """A lock as an entry stores it and `os.path.exists` tests it: its parent resolved, its
    own name as typed, so a lock that is a symlink is the path named, never its target."""
    parent, name = os.path.split(os.path.abspath(path))
    return os.path.join(_real(parent), name)


def _folds(at: str) -> bool:
    """Whether the volume of the existing directory `at` is case-insensitive. Darwin's
    `_PC_CASE_SENSITIVE`, a number no other OS means the same by: elsewhere, or on a failed
    read, False, so a name compares as typed."""
    if sys.platform != "darwin":
        return False
    try:
        return os.pathconf(at, _PC_CASE_SENSITIVE) == 0
    except (AttributeError, OSError, ValueError):
        return False


def lock_key(path: str) -> str:
    """One lock's identity, for comparing: its parent's realpath's nearest part that exists,
    as device and inode, then the rest of the path by name, in NFC and casefolded on a
    case-insensitive volume. So a lock reads the same however it is spelled and the same
    before and after it exists, as a parent is what is statted, never the lock. Comparing
    only: the stored path keeps its case. Never raises."""
    real = lock_path(path)
    at, rest = os.path.dirname(real), [os.path.basename(real)]
    while True:
        try:
            st = os.stat(at)
        except (OSError, ValueError):
            up = os.path.dirname(at)
            if up == at:
                return real
            at, rest = up, [os.path.basename(at), *rest]
            continue
        tail = "/".join(rest)
        if _folds(at):
            tail = unicodedata.normalize("NFC", tail).casefold()
        return f"{st.st_dev}:{st.st_ino}/{tail}"


# ---- the queue ---------------------------------------------------------------

def resolve_caller(args, env) -> str | None:
    """`--session SID` (checked before any path join), else `$CLAUDE_CODE_SESSION_ID`,
    else none. No cwd match."""
    sid = getattr(args, "session", None)
    if sid is not None:
        if not _SID.match(str(sid)):
            raise GateError(f"--session is not a session id: {str(sid)[:40]!r}")
        return sid
    sid = env.get("CLAUDE_CODE_SESSION_ID") or ""
    return sid if _SID.match(sid) else None


CODEX_PREFIX = "codex:"


def chain_address(name):
    """Legacy names address Claude. The Codex prefix cannot occur in a chain name."""
    return isinstance(name, str) and bool(CHAIN_RE.fullmatch(name.removeprefix(CODEX_PREFIX)))


def environment_chain(env, explicit=None):
    name = explicit or env.get("AGENTIK_CHAIN") or env.get("AGENTIK_CODEX_CHAIN") or env.get(CHAIN_VAR)
    if not isinstance(name, str) or not CHAIN_RE.fullmatch(name):
        return None
    codex = env.get("AGENTIK_CODEX_CHAIN") or env.get("AGENTIK_HOST") == "codex" or (
        env.get("AGENTIK_CHAIN") and env.get("CODEX_THREAD_ID"))
    return CODEX_PREFIX + name if codex else name


def chain_home(root, name: str) -> Path:
    if name.startswith(CODEX_PREFIX) and chain_address(name):
        return Path(root) / "respawn-codex" / name[len(CODEX_PREFIX):]
    return Path(root) / "respawn" / name


def chain_inbox(root, name: str) -> Path:
    return chain_home(root, name) / "inbox"


def sitting_of(root, name: str) -> tuple[bool, str | None]:
    """(whether the chain's home holds `sitting.json`, the session it names or None). A file
    there that does not parse names no session."""
    path = chain_home(root, name) / SITTING
    if not path.exists():
        return False, None
    sid = (_load(path) or {}).get("session")
    return True, sid if isinstance(sid, str) and _SID.match(sid) else None


def write_sitting(root, name: str, sid: str, now, prev: str | None = None,
                  launched=None) -> None:
    """The launcher's word on the sitting it starts (nw2 R2), the one it follows, `from`, at
    a restart (sd1 D3), and its own launch time, `launched` (rj1 A2)."""
    _mkdir(chain_home(root, name))
    doc = {"session": sid, "at": now, **({"from": prev} if prev else {}),
           **({"launched": launched} if launched is not None else {})}
    _write_private(chain_home(root, name) / SITTING, json.dumps(doc) + "\n")


def predecessor(root, name: str, sid: str) -> str | None:
    """sd1 D3: the session `sid` follows in the chain `name`, where the chain home's
    `sitting.json` names `sid` and a `from`; None otherwise."""
    d = _load(chain_home(root, name) / SITTING)
    if not isinstance(d, dict) or d.get("session") != sid:
        return None
    prev = d.get("from")
    return prev if isinstance(prev, str) and _SID.match(prev) and prev != sid else None


def sitting_chain(env) -> str | None:
    """The chain's name where the environment is a chain's sitting or its helper: no depth
    mark and no relay row (`state.main_sitting`, its helper's test aside)."""
    name = environment_chain(env)
    if not name:
        return None
    return name if statefile.main_sitting({**env, "CLAUDE_SESSION_HELPER": ""}) else None


def chain_for(root, env, caller, named: bool = False) -> str | None:
    """design/31 item 8: the chain an entry is addressed to, or None. `named`: `--session`
    was given, which names a session and no chain. With `sitting.json` in the chain's home,
    only the session it names queues for the chain."""
    name = None if named else sitting_chain(env)
    if name is None:
        return None
    there, sid = sitting_of(root, name)
    if there and (sid is None or sid != caller):
        return None
    return name


def chain_taker(root, env, sid) -> str | None:
    """design/31 item 9: the chain whose inbox this main-thread session takes from, or None.
    With `sitting.json`, the session it names; without, the environment's test of item 8,
    no helper, and `lines.taker`'s test of the entrypoint (no `claude -p` or SDK child; a
    session a supervisor marks with its own id is none, rs1 R2)."""
    from . import lines
    name = sitting_chain(env)
    if name is None or not isinstance(sid, str) or not _SID.match(sid):
        return None
    there, named = sitting_of(root, name)
    if there:
        return name if named == sid else None
    if env.get("CLAUDE_SESSION_HELPER") == "1" or lines.child(env, sid):
        return None
    return name


def sitting_closed(root, sid) -> bool:
    """The session's respawn mark is confirmed: `respawn-main.json` holds the sha256 of
    `respawn.json`'s bytes. Any fault reads as open."""
    import hashlib
    if not isinstance(sid, str) or not _SID.match(sid):
        return False
    d = Path(root) / "sessions" / sid
    try:
        raw = (d / MARKER).read_bytes()
    except OSError:
        return False
    conf = _load(d / CONFIRMED)
    return isinstance(conf, dict) and conf.get("marker_sha256") == hashlib.sha256(raw).hexdigest()


def open_jobs(root, name: str, *, strict: bool = False) -> list[dict]:
    """The queued and running entries addressed to the chain, oldest first."""
    return [e for e in entries(root, strict=strict) if e.get("chain") == name]


def chain_count(root, name: str) -> int:
    """The lines the chain's inbox still holds (the launcher's stop line, nw2 R4)."""
    return len(_waiting(chain_inbox(root, name)))


def _label(text, most: int = LABEL_MOST) -> str:
    """A label as a line holds it: one line, each control character and `;` a space (brief
    2, R6: a label adds no field), cut to `most` bytes on a character."""
    t = "".join(" " if c == ";" or unicodedata.category(c) == "Cc" else c
                for c in str(text or ""))
    t = " ".join(t.split())
    return t.encode()[:most].decode("utf-8", "ignore")


def open_line(root, name: str, now, alive=_alive) -> str | None:
    """design/31 item 11: `gate: 2 jobs of this chain are open: <id> <label> running 31 min,
    est 54; <id> <label> queued`, or None with none open."""
    return _open_text(root, open_jobs(root, name), now, alive)


def _open_text(root, es: list[dict], now, alive=_alive) -> str | None:
    """`open_line` of the entries `es`. A chain's entry stands until its line is written, so
    one whose result stands is open still, and says that it ended (s2-gate-import-drift R18)."""
    if not es:
        return None
    running = set(_running_ids(root, alive))
    parts = []
    for e in es[:OPEN_NAMED]:
        head = " ".join(x for x in (e["id"], _label(e.get("label"))) if x)
        if result_path(root, e["id"]).exists():
            parts.append(f"{head} ended, its line to come")
        elif e["id"] in running:
            at = _started_at(root, e["id"])
            mins = "?" if at is None else str(max(0, round((now - at) / 60)))
            got = key_estimates(root, e.get("command")).get(entry_key(e))
            parts.append(f"{head} running {mins} min"
                         + (f", est {round(got[0] / 60)}" if got else ""))
        else:
            parts.append(f"{head} queued")
    n = len(es)
    more = f"; and {n - OPEN_NAMED} more" if n > OPEN_NAMED else ""
    return (f"gate: {n} {'job' if n == 1 else 'jobs'} of this chain "
            f"{'is' if n == 1 else 'are'} open: " + "; ".join(parts) + more)


def gate_words(n: int | None) -> str:
    """design/31 item 13's words for the CHECKPOINT line and the close."""
    if n is None:
        return "gate job count unknown. Check the queue before relying on the handoff"
    return (f"{n} gate {'job is' if n == 1 else 'jobs are'} open and cross to the successor: "
            "do not wait for them")


def chain_status_lines(root, name: str, now, alive=_alive) -> list[str]:
    """`gate status --chain`: the chain's open jobs, then its results of the last 24 hours,
    newest first, each `taken` or `waiting`. The entries are read before the results, so a job
    stands once (s2-gate-import-drift R18); one whose line is not written yet is `waiting`."""
    es = open_jobs(root, name)
    coming, listed, out = {e["id"] for e in es}, set(), []
    box = chain_inbox(root, name)
    for n in _result_names(root):
        r = _load(result_path(root, n))
        if r is None or r.get("chain") != name:
            continue
        ended = r.get("ended")
        if not isinstance(ended, (int, float)) or ended < now - OLD_LINE:
            continue
        listed.add(n)
        out.append(wait_line(r) + ("; waiting" if n in coming or (box / f"{n}.json").exists()
                                   else "; taken"))
    return [_open_text(root, [e for e in es if e["id"] not in listed], now, alive)
            or f"gate: no job of chain {name} is open", *out]


def _a_text(v) -> bool:
    """A job's `id`, `repo` or `label` as R10's JSON takes it: a string, or none, the record
    lacking it (review 2, F1)."""
    return v is None or isinstance(v, str)


def _an_exit(v) -> bool:
    """A job's exit code as R10's JSON takes it: an integer and no bool, or none (F1)."""
    return v is None or (isinstance(v, int) and not isinstance(v, bool))


def _an_end_time(v) -> bool:
    """A job's end time as R10's JSON takes it: an integer or a finite float, no bool,
    above 0 and below END_MOST. The type is read before any call that can raise (F1)."""
    if isinstance(v, bool):
        return False
    if isinstance(v, float):
        return math.isfinite(v) and 0 < v < END_MOST
    return isinstance(v, int) and 0 < v < END_MOST


def chain_status(root, name: str, now, alive=_alive) -> dict:
    """rs2-service-profile R10, `gate status --chain <name> --json`: the chain's open jobs and
    its results of the last 24 hours, as `chain_status_lines` reads them, one object. Each job
    has its id, repo, label and state (`running`, `queued` or `ended`); an ended one its exit
    code and the time it ended. Reads only. Review 2, F1: a job is built only from fields of
    the expected type (`_a_text`, `_an_exit`, `_an_end_time`); one with a field of another
    type is skipped as a cut-short result is, so no value of a record reaches the printer
    that is no strict JSON. A job is `ended` alone once its result stands, the runner's file
    and the queue read before the results (s2-gate-import-drift R18)."""
    running = set(_running_ids(root, alive))
    es, jobs, ended_ids = open_jobs(root, name), [], set()
    for n in _result_names(root):
        r = _load(result_path(root, n))
        if r is None or r.get("chain") != name:
            continue
        gid, repo, label = r.get("id"), r.get("repo"), r.get("label")
        code, ended = r.get("exit"), r.get("ended")
        if not (_a_text(gid) and _a_text(repo) and _a_text(label) and _an_exit(code)
                and _an_end_time(ended)) or ended < now - OLD_LINE:
            continue
        ended_ids.add(n)
        jobs.append({"id": gid, "repo": repo, "label": label,
                     "state": "ended", "exit": code, "ended": ended})
    still = []
    for e in es:
        gid, repo, label = e.get("id"), e.get("repo"), e.get("label")
        if gid not in ended_ids and _a_text(gid) and _a_text(repo) and _a_text(label):
            still.append({"id": gid, "repo": repo, "label": label,
                          "state": "running" if gid in running else "queued"})
    return {"chain": name, "jobs": still + jobs}


def withheld(name, value=None) -> bool:
    """gs1-gate-env, G1: whether a name and its value are withheld from an entry: a name that
    reads as a secret's (`SECRET_SEGMENTS`, `SECRET_PAIRS`, `SECRET_ENDS`, `SECRET_NAMES`,
    `SECRET_START`, or a last segment of `SECRET_SEGMENTS` with digits after it; never one that
    ends as a place's, `PLACE_ENDS`), or, whatever the name, a value of `SECRET_VALUE`'s
    shapes (never one of `LISTS`). With no value the name alone is read."""
    up = str(name).upper()
    segs = up.split("_")
    if not up.endswith(PLACE_ENDS) and (
            not SECRET_SEGMENTS.isdisjoint(segs) or up.endswith(SECRET_ENDS)
            or up in SECRET_NAMES or up.startswith(SECRET_START)
            or segs[-1].rstrip("0123456789") in SECRET_SEGMENTS
            or not SECRET_PAIRS.isdisjoint(zip(segs, segs[1:]))):
        return True
    return name not in LISTS and isinstance(value, str) and SECRET_VALUE.search(value) is not None


def _push_barrier(env, n) -> bool:
    """Whether git's config pair `n` in `env` is one `unattended.push_deny` writes: the key
    `remote.<r>.pushurl`, its ends in any case, the value empty or the refused URL."""
    from . import unattended
    key, value = env.get(f"GIT_CONFIG_KEY_{n}"), env.get(f"GIT_CONFIG_VALUE_{n}")
    return (isinstance(key, str) and value in ("", unattended.DENIED_PUSH_URL)
            and PUSHURL.fullmatch(key) is not None)


def split_env(env) -> tuple[dict, list[str]]:
    """(`env` less what `withheld` names, the names it took out, sorted). Where one of git's
    config pairs (`GIT_PAIR`) loses its key or its value the pair goes, and the counted rest is
    renumbered from 0 in its order, values untouched, so the unattended child's push barrier
    stays; the names taken out are those `env` had. A hole of `env`'s own stays one, and a
    count that is no number stays as it is (review 1, F1; brief 3, R1). A pair that is the push
    barrier's is kept whatever its text looks like (review 2, F1)."""
    out = {k for k, v in env.items() if withheld(k, v)}
    pair = {k: m for k, m in ((k, GIT_PAIR.fullmatch(str(k))) for k in env) if m}
    out -= {k for k in out if k in pair and _push_barrier(env, pair[k].group(2))}
    lost = {int(pair[k].group(2)) for k in out if k in pair}
    out.update(k for k, m in pair.items() if int(m.group(2)) in lost)
    count, names = env.get(GIT_COUNT), {}
    if GIT_COUNT not in out and isinstance(count, str) and GIT_NUMBER.fullmatch(count):
        n = int(count)
        gone = sorted(i for i in lost if i < n)
        if gone:
            left = str(n - len(gone))
            if left == "0":
                out.add(GIT_COUNT)
            names = {k: m.group(1) + str(i - bisect.bisect(gone, i)) for k, m in pair.items()
                     for i in (int(m.group(2)),) if i < n}
            env = {**env, GIT_COUNT: left}
    return ({names.get(k, k): v for k, v in env.items() if k not in out},
            sorted(str(k) for k in out))


def entry_env(env) -> tuple[dict, list[str]]:
    """ss1-...-3 R1: an entry's `env` and its withheld names, for `enqueue` and `_requeue`.
    The push barrier is read once, `land.barrier_pairs(env)`, from the environment given,
    before `split_env` withholds a name by its value's shape. Where `land.barrier_pairs` of
    `split_env`'s output reads the same barrier, the `env` is that output; where not (a count
    `GIT_NUMBER` does not read, beside a pair it withholds or a count of a secret's shape),
    its counted group is replaced by the barrier's: `GIT_CONFIG_COUNT` and every counted pair
    go, `GIT_CONFIG_PARAMETERS` stays, and the barrier's renumbered pairs come in. So the job's
    `land.bare_env` reads the barrier its caller's `check_env` reads. The names are
    `split_env`'s."""
    from . import land
    carried = land.barrier_pairs(env)
    kept, names = split_env(env)
    if land.barrier_pairs(kept) != carried:
        kept = {k: v for k, v in kept.items()
                if k == "GIT_CONFIG_PARAMETERS" or not land.git_config_env(k)}
        kept.update(carried)
    return kept, names


def _write_entry(root, now, build, unless=None) -> dict:
    """Write the entry `build(id)` makes under flock(gate/queue.lock), the counter taken there,
    and return it; where `unless()`, read under the same lock, gives an entry, that one,
    nothing written (hw10 F1)."""
    g = gate_dir(root)
    _mkdir(_queue(root))
    with open(g / "queue.lock", "a+") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        held = unless() if unless is not None else None
        if held is not None:
            return held
        try:
            n = int((g / "counter").read_text().strip()) + 1
        except (OSError, ValueError):
            n = 1 + max((_counter(e["id"]) for e in entries(root)), default=0)
        _write_private(g / "counter", f"{n}\n")
        entry = build(time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + f"-{n}")
        _write_private(_queue(root) / f"{entry['id']}.json", json.dumps(entry, indent=1) + "\n")
    return entry


def enqueue(root, repo, command, env, locks, wall, label, caller, now,
            named: bool = False, tree: str | None = None, priority: bool = False,
            light: bool = False, rerun: bool = False, cpu: int | None = None,
            mem_mb: int | None = None, jvm: bool = False, classes=None,
            reclaim: bool = False, unless=None) -> dict:
    """Write one entry (mode 0600, written then renamed) and return it. The id is
    `YYYYMMDD-HHMMSS-<counter>`, the counter taken under flock(gate/queue.lock). Its
    `chain` is `chain_for`'s (nw2 R1); `named` is a `--session` the caller gave. `tree`, the
    head's tree of a clean folder at the queue, is written last and only where given (hw1
    W4), so an entry queued without one keeps the pin's keys; so are `priority` and `light`
    (hw5 F1, F2), each `true`, after it, and `rerun` (build 2, S1), the `gate run` verb's
    opt-in to one rerun of a load flake, kept as `may_rerun`: no other caller asks for it.
    hw6 B1: the class, `cpu` and `mem_mb` (and `jvm`), after `tree` and `top`, from
    `job_class`. gs1-gate-env, G2: `env` is the caller's less what `withheld` names, and
    `withheld`, last and only where not empty, the names taken out; ss1-...-3 R1: both from
    `entry_env`, so the entry carries the push barrier its caller's check reads. hw10 R1: `reclaim`, kept as `true` after them, marks the reclaim job; F1:
    `unless`, read under the queue's lock, is `_write_entry`'s."""
    real = os.path.realpath(str(repo))
    if not os.path.isdir(real):
        raise GateError(f"no such repo directory: {repo}")
    if not command or not all(isinstance(c, str) and c for c in command):
        raise GateError("a command is wanted after --: gate run <repo> -- <command...>")
    if not isinstance(wall, int) or isinstance(wall, bool) or wall <= 0:
        raise GateError(f"the wall is a positive number of seconds, not {wall!r}")
    if light and reclaim and wall > RECLAIM_WALL:       # sw13 D2: the reclaim job's own cap
        raise GateError(f"the reclaim job's wall is at most {RECLAIM_WALL} seconds, not {wall}")
    if light and not reclaim and wall > LIGHT_WALL:
        raise GateError(f"a light job's wall is at most {LIGHT_WALL} seconds, not {wall}")
    if caller is not None and not _SID.match(str(caller)):
        raise GateError(f"the caller is not a session id: {str(caller)[:40]!r}")
    key = repo_key(real)                # outside the queue's lock: git may take its time
    # Only queued_form's verified path carries this type. A plain command never does.
    from agentik_runner.land import CheckoutCommon
    separate = isinstance(command[-1], CheckoutCommon)
    if separate:
        commit = commit_check(list(command))
        if not commit or commit[0] != real or commit[2].key != key or not commit[2].matches():
            raise GateError("the selected checkout's common directory changed")
        command = [*command[:-1], str(commit[2])]
    top = top_level(real)               # build 2, S3: kept only where it is not `real`
    cls = job_class(root, real, command, classes, cpu, mem_mb, jvm, light)
    kept, names = entry_env(env)
    address = chain_for(root, env, caller, named)
    branch = _branch(real) if address else None
    expected = _head(real) if branch else None
    private = bool(env.get(PRIVATE_MARK))
    # The gate can finish after the private generation has closed. Its
    # automatic retry has no assignment claim and would miss final capture.
    may_rerun = rerun and not private

    def build(gid):
        entry = {"id": gid, "repo": real, "command": list(command), "env": kept,
                 "locks": [lock_path(p) for p in locks], "wall": wall,
                 "label": label or "", "caller": caller, "queued": now, "key": key,
                 "key_name": os.path.basename(real),
                 "chain": address}
        if separate:
            entry["separate_git_dir"] = True
        if expected:
            entry.update(branch=branch, expected_sha=expected)
        if _clean_head(tree):
            entry["tree"] = tree
        if top != real:
            entry["top"] = top
        entry.update(cls)
        entry.update({k: True for k, on in (("priority", priority), ("light", light),
                                            ("may_rerun", may_rerun), ("reclaim", reclaim)) if on})
        if names:
            entry["withheld"] = names
        return entry

    if not private:
        return _write_entry(root, now, build, unless)

    from contextlib import ExitStack
    from . import assignment

    def check_route(publication=None):
        if (not address or not expected or chain_for(root, env, caller, named) != address
                or not assignment.accepts_job(Path(root), real, env, address, publication=publication)):
            raise GateError("Cannot verify the private assignment and job destination.")

    check_route()
    with ExitStack() as publication:
        def private_probe():
            # Recheck after waiting for queue.lock and probing the slot. Keep
            # admission open until the entry is published or the write fails.
            held = unless() if unless is not None else None
            check_route(publication)
            return held

        return _write_entry(root, now, build, private_probe)


def _withheld_names(e: dict) -> list[str]:
    """The names an entry says were withheld; [] for an older one."""
    names = e.get("withheld")
    return sorted(n for n in names if isinstance(n, str)) if isinstance(names, list) else []


def _requeue(root, e: dict, now) -> dict:
    """hw5 F3: the rerun of flake `e`, the same command for the same chain or session, marked
    `rerun_of` its id and `flaked` at `now`. gs1-gate-env, G2: its `env` is withheld from as
    `enqueue`'s is, since an older plugin's entry may hold a value; ss1-...-3 R1: by
    `entry_env`, so the rerun carries the barrier the entry's `env` holds."""
    def build(gid):
        entry = {k: e.get(k) for k in ENTRY_KEYS}
        entry.update({"id": gid, "queued": now})
        entry.update({k: e[k] for k in ("tree", "top", "branch", "expected_sha", "separate_git_dir",
                                        *CLASS_KEYS, "jvm", "priority", "light")
                      if k in e})
        entry.update({"rerun_of": e["id"], "flaked": now})
        names = set(_withheld_names(e))
        if isinstance(entry["env"], dict):
            entry["env"], more = entry_env(entry["env"])
            names.update(more)
        if names:
            entry["withheld"] = sorted(names)
        return entry
    return _write_entry(root, now, build)


def _whole(x) -> bool:
    return isinstance(x, int) and not isinstance(x, bool) and x > 0


def _class_ok(c) -> bool:
    return isinstance(c, dict) and all(_whole(c.get(k)) for k in CLASS_KEYS)


def entry_class(e: dict) -> dict:
    """hw6 B1: the entry's {cpu, mem_mb}; an entry of an older plugin, with none, reads as the
    default, a light one as `machine.LIGHT_CLASS`."""
    if _class_ok(e):
        return {k: e[k] for k in CLASS_KEYS}
    return dict(machine.LIGHT_CLASS if is_light(e) else machine.DEFAULT_CLASS)


def _repo_names(real: str) -> set:
    """What a `gate.classes` item's `repo` pattern is matched against: the folder, its top
    and its main checkout (the common dir's parent), each as a path and a base name."""
    out = {real, os.path.basename(real)}
    top = top_level(real) if os.path.isdir(real) else real
    common = _common_dir(top) if os.path.isdir(top) else None
    for p in (top, os.path.dirname(os.path.normpath(common)) if common else None):  # H4
        if p:
            out |= {p, os.path.basename(p)}
    return out


def _command_forms(command) -> set:
    """A command's words joined by one space, as given and with the path dropped from its
    name, as `helpers.heavy` reads one (hooks._heavy_forms); a check job and a landing's job
    read `make check` (fix 1, A3)."""
    words = [w for w in command or [] if isinstance(w, str)]
    if not words:
        return set()
    out = {" ".join(words), " ".join([os.path.basename(words[0]), *words[1:]])}
    if _check_like(words):
        out.add("make check")
    return out


def _check_like(command) -> bool:
    """Fix 1, A3: a check job's, a landing's or a train's command, each a `make check` of its
    repo (sq2a R11)."""
    return isinstance(command, list) and (check_worktree(command) is not None
                                          or publish_check(command) is not None
                                          or land_branch(command) is not None
                                          or train_branches(command) is not None)


def class_match(classes, real: str, command) -> dict | None:
    """The first item of the profile's `gate.classes` whose `repo` and `command` patterns
    (fnmatch, case kept) match; None for none."""
    names, forms = None, _command_forms(command)
    for c in classes if isinstance(classes, list) else []:
        if not (isinstance(c, dict) and isinstance(c.get("repo"), str)
                and isinstance(c.get("command"), str) and _class_ok(c)):
            continue
        names = _repo_names(real) if names is None else names
        if any(fnmatch.fnmatchcase(n, c["repo"]) for n in names) \
                and any(fnmatch.fnmatchcase(f, c["command"]) for f in forms):
            return {k: c[k] for k in CLASS_KEYS}
    return None


def history_class(root, real: str, command) -> dict:
    """hw6 B1: from the last `HISTORY` results of this folder and command, newest first, the
    largest of their CPU seconds over their run time, rounded up, and the largest peak plus a
    quarter; each part only where a result holds it. Fix 1, A3: a check job's or a landing's
    reads every check job and landing of its repo's key. ss1 R10: a result whose rounded-up CPU
    reading equals its own granted `cpu` (a positive whole number) gives no CPU reading, since it
    says only that the job used all it was given; with no reading left the history gives no `cpu`
    and the default of 4 applies, `mem_mb` unchanged."""
    rows, key = [], repo_key(real) if _check_like(list(command)) else None
    for n in _result_names(root)[:EST_SCAN]:
        r = _load(result_path(root, n))
        if not r:
            continue
        if (r.get("repo") == real and r.get("command") == list(command)) if key is None \
                else (r.get("key") == key and _check_like(r.get("command"))):
            rows.append(r)
            if len(rows) == HISTORY:
                break
    out = {}
    cpus = []
    for r in rows:
        if _number(r.get("cpu_seconds")) and _number(r.get("seconds")) and r["seconds"] > 0:
            raw = math.ceil(r["cpu_seconds"] / r["seconds"])
            if _whole(r.get("cpu")) and raw == r["cpu"]:
                continue
            cpus.append(raw)
    cpu = max(cpus, default=None)
    peak = max((r["peak_mb"] for r in rows if _number(r.get("peak_mb"))), default=None)
    if cpu is not None:
        out["cpu"] = max(1, int(cpu))
    if peak is not None:
        out["mem_mb"] = max(1, math.ceil(peak * MEM_PLUS))
    return out


def job_class(root, real: str, command, classes=None, cpu=None, mem_mb=None, jvm=False,
              light=False) -> dict:
    """hw6 B1, each part in turn: `--cpu` and `--mem` (a JVM's heap, plus a quarter); then a
    light job's own class; else the profile's first `gate.classes` match, the folder's
    history, and the default. `jvm` is kept, `true`, where given."""
    out = {}
    if _whole(cpu):
        out["cpu"] = cpu
    if _whole(mem_mb):
        out["mem_mb"] = math.ceil(mem_mb * MEM_PLUS) if jvm else mem_mb
    sources = [machine.LIGHT_CLASS] if light else [
        lambda: class_match(classes, real, command), lambda: history_class(root, real, command),
        machine.DEFAULT_CLASS]
    for src in sources:
        if len(out) == len(CLASS_KEYS):
            break
        got = src() if callable(src) else src
        for k in CLASS_KEYS:
            if k not in out and _whole((got or {}).get(k)):
                out[k] = got[k]
    out = {k: out[k] for k in CLASS_KEYS}
    if jvm:
        out["jvm"] = True
    return out


def _old(e: dict, now) -> bool:
    q = e.get("queued")
    return _number(q) and _number(now) and now - q >= OLD_ENTRY


def pick_order(es: list[dict], now) -> list[dict]:
    """hw5 F1, the order the runner picks in. Build 2, S6: the mark orders the entries of one
    key alone. Between keys the order is the pin's, first queued first: each key keeps the
    places its entries hold by counter, and fills them in its own order, an entry queued
    `OLD_ENTRY` or more ago first, oldest first, then those marked `priority`, then the rest,
    each first queued first."""
    def rank(e):
        if _old(e, now):
            return (0, 0, e["queued"], _counter(e["id"]))
        return (1, 0 if e.get("priority") is True else 1, 0, _counter(e["id"]))
    fifo = sorted(es, key=lambda e: _counter(e["id"]))
    keys = [entry_key(e) for e in fifo]
    mine: dict = {}
    for k, e in zip(keys, fifo):
        mine.setdefault(k, []).append(e)
    turns = {k: iter(sorted(v, key=rank)) for k, v in mine.items()}
    return [next(turns[k]) for k in keys]


def is_light(e: dict) -> bool:
    return e.get("light") is True


def is_reclaim(e: dict) -> bool:
    """hw10 R1: the reclaim job, which frees disk and never fills it."""
    return e.get("reclaim") is True


def reclaim_open(root) -> dict | None:
    """hw10 R1: the reclaim entry queued or running, else None."""
    return next((e for e in entries(root) if is_reclaim(e) and not is_closed(root, e)), None)


def reclaim_enqueue(root, env, now) -> tuple[dict, str]:
    """hw10 R1, R6: (the reclaim entry, `open`) where one is queued or running, never two;
    else one queued, light, priority and marked `reclaim`, its command this tool's
    `machine reclaim --run`, its folder the state root, no caller and no chain, and
    (it, `queued`). F1: the open entry is read again under the queue's lock, where the
    write is, so two callers at once queue one."""
    e = reclaim_open(root)
    if e is not None:
        return e, "open"
    os.makedirs(root, exist_ok=True)
    env = {k: v for k, v in (env or {}).items() if k not in (CHAIN_VAR, "AGENTIK_CHAIN", "AGENTIK_CODEX_CHAIN", JOB_MARK)}
    found = []

    def unless():
        o = reclaim_open(root)
        if o is not None:
            found.append(o)
        return o
    e = enqueue(root, str(root), [*self_argv(), *RECLAIM_WORDS], env, [], RECLAIM_WALL,
                "reclaim", None, now, priority=True, light=True, reclaim=True, unless=unless)
    return e, "open" if found else "queued"


def _reclaim_ended(root) -> float | None:
    """The newest `ended` of a reclaim job's result among the newest `RECLAIM_READ`, by the
    entry's own `reclaim` mark, which `_marks` carries (F3): a person's `gate run` of the same
    words is refused by R2 and is no reclaim."""
    ends = []
    for name in _result_names(root)[:RECLAIM_READ]:
        r = _load(result_path(root, name))
        ended = r.get("ended") if isinstance(r, dict) else None
        if isinstance(r, dict) and r.get("reclaim") is True and _number(ended):
            ends.append(ended)
    return max(ends, default=None)


_RECLAIM_SAID: dict = {}        # F4: per state root, (the last `not queued` error, when said)


def _reclaim_due(root, fx, cfg: dict, holds: dict, now) -> dict | None:
    """hw10 R6: where the disk guard holds an entry, the owner's list is set, no reclaim
    entry is open and none ended within `RECLAIM_EVERY`, the reclaim entry queued, its line
    in the gate's log; else None. No other trigger. F4: a queue that cannot take it is said
    once for each distinct error, or once an hour."""
    held = next((gid for gid, h in holds.items() if h.get("disk")), None)
    if held is None or not cfg.get("reclaim_unattended") or reclaim_open(root) is not None:
        return None
    last = _reclaim_ended(root)
    if last is not None and _number(now) and now - last < RECLAIM_EVERY:
        return None
    try:
        e, state = reclaim_enqueue(root, fx.env, now)
    except (OSError, GateError) as err:
        said = _RECLAIM_SAID.get(str(root))
        t = now if _number(now) else 0.0
        if said is None or said[0] != str(err) or t - said[1] >= RECLAIM_EVERY:
            _RECLAIM_SAID[str(root)] = (str(err), t)
            fx.log(f"reclaim not queued: {err}")        # F4: once a distinct error, or an hour
        return None
    _RECLAIM_SAID.pop(str(root), None)
    if state == "queued":
        fx.log(f"reclaim queued {e['id']}: the disk guard holds {held}")
    return e


def open_entry(root, repo, command, tree, alive=_alive, to=None,
               locks=()) -> tuple[dict, str] | None:
    """hw1 W4: (the oldest open entry of this folder, its state) whose head's tree at its queue
    is `tree` and whose command is `command`, a check job's matched by its worktree and its sha
    (`_check_of`), since the runner's own argv may differ between installs; None for no tree (a
    dirty folder) or no such entry. The state is `running` or `queued position <n>`. sw12a,
    n426: with `to`, the caller's chain or else its session, only an entry whose result line goes
    there (its chain, else its caller), and only one that holds each of `locks` (`lock_path`'s
    spelling); a label and a wall are the entry's own."""
    if not _clean_head(tree):
        return None
    real = repo_path(repo)
    check = _check_of(command)
    running = _running_ids(root, alive)
    for e in entries(root):
        if e.get("tree") != tree or repo_path(e.get("repo")) != real \
                or result_path(root, e["id"]).exists():
            continue
        if to is not None and (e.get("chain") or e.get("caller")) != to:
            continue                        # n426: its line would reach no inbox of this caller
        held = e.get("locks") if isinstance(e.get("locks"), list) else []
        if any(lk not in held for lk in locks):
            continue                        # n426: a lock the caller asked for is not held
        same = _check_of(e.get("command")) == check if check is not None \
            else e.get("command") == list(command)
        if same:
            state = "running" if e["id"] in running \
                else f"queued position {position(root, e['id'], alive)}"
            return e, state
    return None


def entries(root, strict: bool = False) -> list[dict]:
    """The queue, oldest (lowest counter) first; a file that does not parse is skipped. With
    `strict` (hw6 B6) a queue, a gate folder or an entry file (fix 1, F3) that cannot be read
    or parsed, or a record with an ID different from its filename, raises GateError."""
    out = []
    if strict:
        _listdir(gate_dir(root), strict)
    names = _listdir(_queue(root), strict)
    for name in names:
        stem = name[:-5] if name.endswith(".json") else ""
        if not ID.match(stem):
            continue
        e = _load(_queue(root) / name, strict)
        if e is None:                 # completion can remove the file after the listing
            continue
        if e.get("id") != stem:
            if strict:
                raise GateError(f"gate job {stem}: entry ID does not match its filename. "
                                "Reconcile the queue before retrying")
            continue
        out.append(e)
    return sorted(out, key=lambda e: _counter(e["id"]))


def is_closed(root, e: dict) -> bool:
    """Whether `e`, an entry of no chain, stands beside its own result, as it does until the
    store's row is written (`_finish`): it waits for nothing and holds nothing, so a reader
    takes it as gone (s2-gate-import-drift R24). The result is one that `status` shows."""
    r = None if e.get("chain") else _load(result_path(root, e["id"]))
    return r is not None and r.get("id") == e["id"] and type(r.get("exit")) is int \
        and 0 <= r["exit"] <= 255


def runner_info(root, strict: bool = False) -> dict | None:
    return _load(gate_dir(root) / "runner.json", strict)


def _pairs(r: dict | None) -> list[tuple]:
    """A runner.json's running, as (id, pgid): `running` is a list of {id, pgid}, or the
    old single form, an id with `pgid` beside it, which an alpha.31 runner left. What is no
    id is skipped."""
    run = (r or {}).get("running")
    if isinstance(run, str):
        run = [{"id": run, "pgid": r.get("pgid")}]
    if not isinstance(run, list):
        return []
    return [(x["id"], x.get("pgid")) for x in run
            if isinstance(x, dict) and isinstance(x.get("id"), str) and ID.match(x["id"])]


def running_grants(root, alive=_alive, strict: bool = False) -> list[dict]:
    """Fix 1, A5: each running job's grant, as the live runner's runner.json names it, else
    its entry's class, else the default; [] with no live runner."""
    r = runner_info(root, strict)
    if not (r and alive(r.get("pid"))):
        return []
    run = r.get("running") if isinstance(r.get("running"), list) else []
    grant = {x["id"]: x.get("grant") for x in run if isinstance(x, dict) and "id" in x}
    byid = {e["id"]: e for e in entries(root, strict)}
    out = []
    for gid, _ in _pairs(r):
        g = grant.get(gid)
        out.append({k: g[k] for k in CLASS_KEYS} if _class_ok(g) else entry_class(byid.get(gid, {})))
    return out


def _running_ids(root, alive=_alive, strict: bool = False) -> list[str]:
    r = runner_info(root, strict)
    return [gid for gid, _ in _pairs(r)] if r and alive(r.get("pid")) else []


def position(root, gid: str, alive=_alive, now=None) -> int:
    """The place among the entries not running in the pick's order (1 is next, hw5 F1); 0
    when not queued, as an entry whose result stands is not."""
    run = _running_ids(root, alive)
    now = time.time() if now is None else now
    ids = [e["id"] for e in pick_order([e for e in entries(root) if e["id"] not in run
                                        and not result_path(root, e["id"]).exists()], now)]
    return ids.index(gid) + 1 if gid in ids else 0


def busy_slot(root, key: str, priority: bool, now: float, alive=_alive) -> dict | None:
    """ss1 R7 (hq ADR 154): read under `queue.lock` through `enqueue`'s `unless`: where any
    entry of `key` is queued or running, `{"busy": True, "position": p, "ahead": [ids]}`, `<p>`
    the place `pick_order` would give an entry of this call's priority queued now; else None."""
    es = [e for e in entries(root) if not result_path(root, e["id"]).exists()]
    byid = {e["id"]: e for e in es}
    run_list = _running_ids(root, alive)
    run = set(run_list)
    running_key = [gid for gid in run_list if gid in byid and entry_key(byid[gid]) == key]
    waiting = [e for e in es if e["id"] not in run]
    waiting_key = [e["id"] for e in pick_order(waiting, now) if entry_key(e) == key]
    ahead = running_key + waiting_key
    if not ahead:
        return None
    nxt = 1 + max((_counter(e["id"]) for e in es), default=0)
    probe_id = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + f"-{nxt}"
    probe = {"id": probe_id, "key": key, "queued": now,
             **({"priority": True} if priority else {})}
    pos = [x["id"] for x in pick_order([*waiting, probe], now)].index(probe_id) + 1
    return {"busy": True, "position": pos, "ahead": ahead}


def _started_at(root, gid: str):
    """When an entry started: its result's `started`, where one stands; else its directory's
    mtime, made at the start and touched again only by its result; a directory not there yet
    reads the runner's file."""
    res = _load(result_path(root, gid)) or {}
    if res.get("id") == gid and _number(res.get("started")):
        return res["started"]
    for path in (entry_dir(root, gid), gate_dir(root) / "runner.json"):
        try:
            return path.stat().st_mtime
        except OSError:
            continue
    return None


def _locked(e: dict) -> str | None:
    for p in e.get("locks") or []:
        if isinstance(p, str) and os.path.exists(p):
            return p
    return None


def _locks(e: dict) -> list[str]:
    return [p for p in e.get("locks") or [] if isinstance(p, str)]


def _named(running: list[dict]) -> set[str]:
    """What running entries' locks read as: each `lock_key` and its raw string, so a parent
    made between this read and a later one cannot read the same spelling as free."""
    return {s for x in running for p in _locks(x) for s in (p, lock_key(p))}


def _is_named(path: str, named: set[str]) -> bool:
    return path in named or lock_key(path) in named


def _holds(es: list[dict], running: list[dict]):
    """Rulings 1 to 3 over the entries not running, oldest first: each with what holds it,
    (kind, what) or None. A lock path that exists holds its entry, and so does one a running
    entry names, whatever its key, since that command may not have made it yet. An entry
    holds its key against every younger entry of that key, so a key stays FIFO. A wait on a
    key names the repo of the entry that holds it. Locks compare by `lock_key`, read here
    and not trusted from the entry, so an older entry's spelling compares too.
    hw5 F2: a light entry is held only by an open entry of its key in its own worktree, and
    holds only that worktree of its key against the entries after it. Build 2, S3: a worktree
    is `worktree(e)`, its folder's top, whatever folder the entry named. S4: a light entry is
    held while a landing or a train of its key is queued or running, since each reads and
    removes a worktree of its repo (sq2a R11)."""
    keys, trees, lands = {}, {}, {}
    for x in running:
        keys.setdefault(entry_key(x), key_name(x))
        trees.setdefault((entry_key(x), worktree(x)), key_name(x))
    for x in [*running, *es]:
        if land_branch(x.get("command")) is not None \
                or train_branches(x.get("command")) is not None:
            lands.setdefault(entry_key(x), key_name(x))
    named = _named(running)
    for e in es:
        k = entry_key(e)
        t = (k, worktree(e))
        path = _locked(e) or next((p for p in _locks(e) if _is_named(p, named)), None)
        if path:
            yield e, ("lock", path)
        elif is_light(e) and (t in trees or k in lands):
            yield e, ("key", trees.get(t) or lands[k])
        elif not is_light(e) and (k in keys or t in trees):
            yield e, ("key", keys.get(k) or trees[t])
        else:
            yield e, None
        trees.setdefault(t, key_name(e))
        if not is_light(e):
            keys.setdefault(k, key_name(e))


def _load_read(fx) -> float | None:
    """The 1-minute load average, or None for a read that failed or is no number."""
    try:
        x = fx.load()
    except Exception:                                   # noqa: BLE001 (over the ceiling)
        return None
    if not isinstance(x, (int, float)) or isinstance(x, bool):
        return None
    return float(x) if 0 <= x < float("inf") else None


def _ceiling(cfg: dict, fx) -> float:
    set_ = cfg.get("load_ceiling")
    if set_ is not None:
        return set_
    try:
        cores = fx.cores()
    except Exception:                                   # noqa: BLE001 (one core's share)
        cores = None
    return LOAD_SHARE * (cores if isinstance(cores, int) and cores > 0 else 1)


def _over(cfg: dict, fx, count: int, last, now: float):
    """Ruling 4, with `count` > 0 running: what bars a further start, (kind, ...) or None.
    `last` is the last start. hw6 R5: the load is no longer read here; it is a guard of
    `_admit`, bounded, and binds a first start too."""
    most = cfg.get("max_running", MAX_RUNNING)
    if count >= most:
        return ("running", count, most)
    left = START_SETTLE - (now - last) if isinstance(last, (int, float)) else 0
    return ("settle", left) if left > 0 else None


def _bar(cfg: dict, fx, e: dict, running: list[dict], last, now: float, memo=None):
    """What bars entry `e`, which nothing holds, from starting now, or None. hw5 F3: nothing
    starts beside a running rerun, and a rerun starts only with nothing running. hw5 F2: a
    light entry, and a light one running, are not counted against `max_running`; the settle
    holds every entry and binds only while one runs (the load is `_admit`'s, hw6 R5)."""
    rerun = next((x for x in running if x.get("rerun_of")), None)
    if rerun is not None:
        return ("rerun", rerun.get("id"))
    if not running:
        return None
    if e.get("rerun_of"):
        return ("alone", len(running))
    count = 0 if is_light(e) else sum(1 for x in running if not is_light(x))
    memo = {} if memo is None else memo
    if count not in memo:
        memo[count] = _over(cfg, fx, count, last, now)
    return memo[count]


def self_argv() -> list[str]:
    """This interpreter (never PATH), `-I` and the launcher beside this package, its bytecode
    under the launcher's prefix (design/04 §3): the head of every argv that runs this code."""
    runner = Path(__file__).resolve().parent.parent / "agentik-session"
    cache = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.environ.get("HOME", ""), ".cache")
    # The launcher's expression, never sys.pycache_prefix: Apple's 3.9 sets its own by default.
    prefix = os.path.join(cache, "agentik", "pycache")
    return [sys.executable, "-I", "-X", "pycache_prefix=" + prefix, str(runner)]


def spawn_serve(root, popen=None) -> bool:
    """Start `serve` detached when the queue is not empty: this interpreter (never PATH),
    a new session, close_fds, stdio to gate/runner.log, `-I` and the runner beside this package
    so the runner is this code and its bytecode goes under the launcher's prefix (design/04 §3).
    True when it spawned."""
    if not entries(root):
        return False
    popen = popen or subprocess.Popen
    g = gate_dir(root)
    _mkdir(g)
    argv = [*self_argv(), "gate", "serve", "--root", str(root)]
    with open(g / "runner.log", "ab") as log:
        popen(argv, cwd=str(g), env={**os.environ, **install.parent_record()}, stdin=subprocess.DEVNULL, stdout=log,
              stderr=subprocess.STDOUT, start_new_session=True, close_fds=True)
    return True


# ---- the runner --------------------------------------------------------------

def _default_post(url, data, headers, timeout):
    import urllib.request
    from .resolver import valid_ntfy_url
    if not valid_ntfy_url(url):
        raise ValueError("invalid notification URL")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:      # noqa: S310 (HTTP or HTTPS)
        r.read()


def _log_line(line: str) -> None:
    print(time.strftime("%Y-%m-%d %H:%M:%S ") + line, file=sys.stderr, flush=True)


def _load_avg() -> float:
    return os.getloadavg()[0]


def _snapshot(paths) -> dict:
    """hw6 B3, B4: the machine for a start, the volumes of `paths` read."""
    return machine.snapshot(paths)


def _sample(pgids) -> dict:
    """hw6 B2: {pgid: MB} of each running job's group."""
    return machine.group_rss_mb(pgids)


def _reap_child(proc) -> tuple[int | None, float | None]:
    """One look at a child that never waits (hw1 W2): (its code, as `Popen.poll` gives it, or
    None while it runs; its user plus system seconds from `wait4`, its waited-for descendants
    counted, or None). A child that is no `Popen` of this process, or that something else
    reaped, is polled as before and has no seconds."""
    if not isinstance(proc, subprocess.Popen) or proc.returncode is not None:
        return proc.poll(), None
    try:
        pid, status, usage = os.wait4(proc.pid, os.WNOHANG)
    except ChildProcessError:
        return proc.poll(), None
    if pid == 0:
        return None, None
    proc.returncode = os.waitstatus_to_exitcode(status)
    return proc.returncode, round(usage.ru_utime + usage.ru_stime, 2)

@dataclass
class Fx:
    """The runner's effects, each faked in tests."""
    now: Callable[[], float] = time.time
    sleep: Callable[[float], None] = time.sleep
    popen: Callable = subprocess.Popen
    flock: Callable = fcntl.flock
    killpg: Callable = os.killpg
    post: Callable = _default_post
    log: Callable[[str], None] = _log_line
    load: Callable[[], float] = lambda: _load_avg()     # each read late, so a test sets one
    cores: Callable[[], int | None] = os.cpu_count
    env: dict = field(default_factory=lambda: dict(os.environ))
    idle: float = IDLE
    poll: float = POLL
    grace: float = GRACE
    pid: int = field(default_factory=os.getpid)
    head: Callable[[str], str | None] = _head
    loads: Callable[[], tuple] = os.getloadavg          # the three, for the result (gl1 R3)
    dirty: Callable[[str], int | None] = _dirty
    tree: Callable[[str], str | None] = _tree           # the head's tree at a clean start (hw1)
    reap: Callable = _reap_child                        # (code, cpu seconds) of one look (hw1)
    snapshot: Callable = lambda paths: _snapshot(paths)  # the machine for a start (hw6)
    sample: Callable = lambda pgids: _sample(pgids)      # {pgid: MB} of the running (hw6 B2)



def _take(fh, fx: Fx) -> bool:
    try:
        fx.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


@dataclass
class _Child:
    """One running entry. `term_at` and `kill_at` are the wall cut's steps, so that a cut
    waits out its grace at the poll and never in the way of another child."""
    e: dict
    proc: object
    started: float
    term_at: float | None = None
    kill_at: float | None = None
    cut: str | None = None              # CUT_WALL or CUT_CALLER, once a cut began


@dataclass
class _Set:
    """The runner's memory: its children, the id it is about to spawn, its last start, and
    `seen`, when it first saw each head locked."""
    since: float
    running: list = field(default_factory=list)
    starting: str | None = None
    last_start: float | None = None
    seen: dict = field(default_factory=dict)
    budget_since: dict = field(default_factory=dict)    # hw6 B3: id -> first held by it
    snaps: dict = field(default_factory=dict)           # folder -> (at, snapshot)
    last_sample: float | None = None
    holds: dict | None = None                           # what holds.json was last written as
    load_holds: dict = field(default_factory=dict)      # sq1 I2: id -> its hold for load


def _runner_write(root, fx: Fx, s: _Set) -> None:
    run = [{"id": c.e["id"], "pgid": c.proc.pid, "grant": c.e.get("grant")} for c in s.running]
    if s.starting is not None:
        run.append({"id": s.starting, "pgid": None})
    _write_private(gate_dir(root) / "runner.json",
                   json.dumps({"pid": fx.pid, "since": s.since, "running": run}) + "\n")


def _signal_group(pgid, sig, fx: Fx) -> bool:
    """False when there is no group to signal: gone, not ours, or never a group."""
    if not isinstance(pgid, int) or isinstance(pgid, bool) or pgid <= 1 or pgid == os.getpgrp():
        return False
    try:
        fx.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _kill_group(pgid, fx: Fx) -> bool:
    """SIGTERM to the group, the grace, then SIGKILL; a group already gone ends it. False
    when nothing was signalled, as with no pgid: recovery never guesses a group."""
    if not _signal_group(pgid, signal.SIGTERM, fx):
        return False
    fx.sleep(fx.grace)
    _signal_group(pgid, signal.SIGKILL, fx)
    return True


def _prune(root, now: float) -> None:
    """Results past KEEP leave; so do closed lines past theirs, in this pass (packet in3 R8)."""
    try:
        from . import lines
        lines.prune(root, now)
    except Exception:                                   # noqa: BLE001 - the gate's own pass goes on
        pass
    try:
        names = os.listdir(gate_dir(root))
    except OSError:
        return
    for name in names:
        if ID.match(name):
            r = _load(result_path(root, name))
            ended = (r or {}).get("ended")
            if isinstance(ended, (int, float)) and now - ended > KEEP:
                shutil.rmtree(entry_dir(root, name), ignore_errors=True)


def _open_log(path: Path):
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "ab")


def _clean_head(h) -> str | None:
    return h if isinstance(h, str) and _HEAD.match(h) else None


def _str_or_none(x) -> str | None:
    return x if isinstance(x, str) and x else None


def _loads_read(fx: Fx, gid: str, side: str) -> list | None:
    """The three load averages, each rounded to two places; None for a read that raised (one
    line in the runner's log) or is not three finite numbers of zero or more."""
    try:
        x = fx.loads()
    except Exception as err:                            # noqa: BLE001 (a null, never a job's)
        fx.log(f"gate {gid}: the load at its {side} was not read: {err}")
        return None
    return _three(x)


def _three(x) -> list | None:
    if not isinstance(x, (tuple, list)) or len(x) != 3:
        return None
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool)
               and 0 <= v < float("inf") for v in x):
        return None
    return [round(float(v), 2) for v in x]


def _dirty_read(fx: Fx, gid: str, repo, side: str) -> int | None:
    """The folder's dirty count; None for a read that raised (one line in the runner's log)
    or is no count."""
    try:
        n = fx.dirty(repo)
    except Exception as err:                            # noqa: BLE001 (a null, never a job's)
        fx.log(f"gate {gid}: the dirt at its {side} was not read: {err}")
        return None
    return _count(n)


def _count(n) -> int | None:
    return n if isinstance(n, int) and not isinstance(n, bool) and n >= 0 else None


def _number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and 0 <= x < float("inf")


def _tree_read(fx: Fx, gid: str, repo) -> str | None:
    """The head's tree; None for a read that raised (one line in the runner's log)."""
    try:
        return _clean_head(fx.tree(repo))
    except Exception as err:                            # noqa: BLE001 (a null, never a job's)
        fx.log(f"gate {gid}: the tree at its start was not read: {err}")
        return None


def _target_read(fx: Fx, e: dict) -> None:
    """The repository of job `e` for its store's row, kept on the entry in memory as `target`:
    read once, at its start or, where it never started, before its result is written, since the
    call is git's and nothing after the result waits for git (s2-gate-import-drift R10). The
    store itself is not opened; where none stands git is not asked. None where it was not read."""
    if "target" in e:
        return
    e["target"] = None
    try:
        path = _optional_store(fx.env)
        if path and os.path.isfile(path):
            from agentik_core import state_db
            e["target"] = state_db.gate_target(e.get("repo"))
    except Exception as err:                            # noqa: BLE001 (a null, never a job's)
        fx.log(f"gate {e.get('id')}: the repository of its row was not read: {err}")


def _measures(e: dict) -> dict:
    """hw1 W2: the result's `waited`, `cpu_seconds` and `tree`, from what the runner kept on
    the entry in its memory, each null where it was not read; hw6 R6: `peak_mb`, null where no
    sample was taken, and the class as granted, `cpu` and `mem_mb` (an entry not started,
    its class)."""
    grant = e.get("grant") if _class_ok(e.get("grant")) else entry_class(e)
    return {"waited": e.get("waited") if _number(e.get("waited")) else None,
            "cpu_seconds": e.get("cpu_seconds") if _number(e.get("cpu_seconds")) else None,
            "tree": _clean_head(e.get("start_tree")),
            "peak_mb": e.get("peak_mb") if _number(e.get("peak_mb")) else None,
            "cpu": grant["cpu"], "mem_mb": grant["mem_mb"]}


def _machine(e: dict) -> dict:
    """The result's `load`, `beside` and `dirty` from what the runner read into the entry in
    its memory: each side null where it was not read, `beside` null when it was not."""
    load, dirty = e.get("load"), e.get("dirty")
    load, dirty = (x if isinstance(x, dict) else {} for x in (load, dirty))
    beside = e.get("beside")
    ok = isinstance(beside, list) and all(isinstance(g, str) for g in beside)
    return {"load": {k: _three(load.get(k)) for k in SIDES},
            "beside": list(beside) if ok else None,
            "dirty": {k: _count(dirty.get(k)) for k in SIDES}}


def make_env(env) -> list | None:
    """The names of MAKE_ENV set in `env`, sorted; None where `env` is no mapping."""
    return sorted(k for k in MAKE_ENV if k in env) if isinstance(env, dict) else None


def _marks(e: dict) -> dict:
    """hw5 F3, F4: the result's `rerun_of` and `dropped`, each only where it applies; hw10
    F3: `reclaim`, the reclaim entry's own mark."""
    out = {}
    if isinstance(e.get("rerun_of"), str) and ID.match(e["rerun_of"]):
        out["rerun_of"] = e["rerun_of"]
    if e.get("dropped") is True:
        out["dropped"] = True
    if is_reclaim(e):                                   # hw10 F3: R6 reads it, not the words
        out["reclaim"] = True
    for k in ("over", "guard_unread"):                  # hw6 B4, R6
        if isinstance(e.get(k), str) and e[k]:
            out[k] = e[k]
    w = e.get("would_hold")                             # hw6 B7: `observe`'s
    if isinstance(w, dict) and w:
        out["would_hold"] = dict(w)
    if all(_number(e.get(k)) for k in HOLD_KEYS):       # sq1 I2: only an entry held for load
        out.update({k: e[k] for k in LOAD_KEYS if _number(e.get(k))})
    return out


def _drop_checkout(root, fx: Fx, e: dict, pgid=None) -> None:
    """Remove the checkout that job `e` left (P2-7): the folder of its id below the root that its
    own environment gives, or the runner's where the entry holds none (P2-9). A job that made
    none, or removed its own, costs one look. While the group `pgid` still answers the folder
    stays, and the next start's sweep takes it, where the entry's root is the runner's own: the
    sweep reads no other, so a folder under another cache stays for good, as it does where the
    runner dies before this removal is done. Whatever fails is one log line."""
    gid = e["id"]
    try:
        from agentik_runner import checkout
        env = e.get("env")
        at = checkout.root_for(str(root), env if isinstance(env, dict) else fx.env)
        if not os.path.lexists(os.path.join(at, gid)):
            return
        for _ in range(GROUP_LOOKS):
            if not _signal_group(pgid, 0, fx):
                break
            fx.sleep(GROUP_LOOK)
        else:
            fx.log(f"gate {gid}: checkout: not removed: the job's group {pgid} still runs")
            return
        checkout.remove(at, gid, lambda text: fx.log(f"gate {gid}: {text}"))
    except Exception as err:                            # noqa: BLE001 - no result hangs on it
        fx.log(f"gate {gid}: checkout: not removed: {err}")


def _queued_ids(root) -> set:
    """The id of every entry file in the queue, a running job's among them, whether or not it
    parses; GateError where the queue cannot be read."""
    return {n[:-5] for n in _listdir(_queue(root), strict=True)
            if n.endswith(".json") and ID.match(n[:-5])}


def _makes_checkouts(root) -> bool:
    """Whether a queued job checks a checkout: its command names a commit (`commit_check`), or
    main of its repository holds `gate.checkout: commit`. A key that cannot be read, or that is
    refused, is not on: the job that needs it says so itself. Nor is one that all the reads of
    this start, one after another, do not reach within `GIT_WAIT`: no job starts before."""
    from . import land
    seen, key_on = set(), land.key_reader(GIT_WAIT)
    for e in entries(root):
        if commit_check(e.get("command")):
            return True
        repo = e.get("repo")
        if not isinstance(repo, str) or repo in seen:
            continue
        seen.add(repo)
        try:
            if key_on(repo):
                return True
        except Exception:                               # noqa: BLE001 - see above
            continue
    return False


def _sweep_checkouts(root, fx: Fx) -> None:
    """Remove what a kill left of this state root's checkouts, by the runner's own environment.
    The queue is read once the folders are listed, so an entry queued meanwhile keeps its own.
    Where the cache folder cannot be entered, one line says so while checkouts are made
    (`_makes_checkouts`, read in that case alone), and none while they are not."""
    try:
        from agentik_runner import checkout
        checkout.sweep(checkout.root_for(str(root), fx.env), lambda: _queued_ids(root),
                       lambda text: fx.log(f"gate: {text}"), lambda: _makes_checkouts(root))
    except Exception as err:                            # noqa: BLE001 - the queue runs
        fx.log(f"gate: checkout: not swept: {err}")


def _covered(root, gid) -> dict:
    """What the check that job `gid` ran covers, by its record (`land.COVERAGE`, item 1.4b), for
    its result; {} for a job that kept no record, or none that says so."""
    if not os.path.lexists(entry_dir(root, gid) / "check.json"):
        return {}
    from . import land
    rec = land._regular_record(land.check_path(root, gid))
    return (land.coverage(rec) or {}) if isinstance(rec, dict) else {}


def _finish(root, fx: Fx, cfg: dict, e: dict, rc: int, started, ended, cut,
            note: str | None = None, flake: bool | None = None, pgid=None) -> dict:
    """Write result.json last, atomically, so that a held store delays no waiter; then the
    store's row (`_store_row`); drop the entry, a chain's once its line is written; tell the
    inbox and ntfy, which a store that fails delays by its own timeout at most
    (s2-gate-import-drift R10). A runner that dies at the store has told nobody, and the entry
    is where the next one finds a job that no runner's file names (`_step`, R24). Then the
    checkout that the job left, once its group `pgid` is gone (`_drop_checkout`). hw5 F3: a red
    whose stop line was found (`flake` not None) keeps `RED_KEYS`; a flake's rerun is queued
    before its result is written, which names it, and no line is sent for it."""
    gid = e["id"]
    d = entry_dir(root, gid)
    _mkdir(d)
    if note is not None:
        with _open_log(d / "log") as log:
            log.write(f"gate {gid}: {note}\n".encode())
    seconds = round(ended - started, 1) if isinstance(started, (int, float)) else None
    result = {"id": gid, "repo": e.get("repo"), "command": e.get("command"), "exit": rc,
              "started": started, "ended": ended, "seconds": seconds,
              "log": str(d / "log"), "caller": e.get("caller"), "cut": cut,
              "head": _clean_head(e.get("head")), "key": _str_or_none(e.get("key")),
              **_machine(e), "make_env": make_env(e.get("env"))}
    chain = e.get("chain")
    if chain_address(chain):     # nw2 R1: kept, the pin's keys first
        result.update({"chain": chain, "label": e.get("label") or ""})
        result.update({k: e[k] for k in ("branch", "expected_sha") if k in e})
    result.update(_measures(e))                               # hw1 W2: after every pin's key
    result.update(_covered(root, gid))
    if flake is not None:                     # hw5 F3: a red whose second test was asked
        ceiling, along = e.get("ceiling"), e.get("alongside")
        result.update({"ceiling": ceiling if _number(ceiling) else None,
                       "alongside": [g for g in along if isinstance(g, str)]
                       if isinstance(along, list) else None})
    if flake:
        try:
            rerun = _requeue(root, e, ended)
        except OSError as err:
            fx.log(f"gate {gid}: a load flake, its rerun not queued: {err}")
            flake = False
        else:
            result.update({"flake": FLAKE, "rerun": rerun["id"]})
    result.update(_marks(e))
    if isinstance(e.get("time_factor"), dict):       # row 236, item 1: the factor and the load
        result["time_factor"] = e["time_factor"]
    _target_read(fx, e)                               # the last git call before the result
    _write_private(result_path(root, gid), json.dumps(result, indent=1) + "\n")
    if flake:                                         # its line waits for the rerun's (F3)
        _unlink(_queue(root) / f"{gid}.json")
        _unlink(cancel_path(root, gid))
        _store_row(root, fx, result, e["target"])
        _drop_checkout(root, fx, e, pgid)
        _prune(root, ended)
        return result
    def take():
        _unlink(_queue(root) / f"{gid}.json")
        _unlink(cancel_path(root, gid))
    _store_row(root, fx, result, e["target"])
    _tell(root, fx, cfg, result, take)
    _drop_checkout(root, fx, e, pgid)
    _prune(root, ended)
    return result


def store_path(env) -> str:
    """The machine's store (hq ADR 138), where the `work` verbs resolve it."""
    from agentik_core import state_db          # here, never at import: a hook imports this module
    return state_db.default_path(env)


def _optional_store(env):
    """An unconfigured checkout has no store for a job, status or doctor to consult."""
    from agentik_core import state_db
    try:
        return store_path(env)
    except state_db.Unavailable:
        return None


def store_version(path: str) -> int | None:
    """The schema version of the store at `path`, read and nothing made: 0 for a file that
    holds none, None where no file is. A store that cannot be read raises."""
    from agentik_core import state_db
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            return None
    except (FileNotFoundError, NotADirectoryError):
        return None
    return state_db.version(path)


def _store_row(root, fx: Fx, result: dict, target=None) -> None:
    """The second form of a finished job: its `gate_jobs` row, from the dict its result.json
    was written from, where the store stands already at this module's schema; with no store
    nothing is made or said. `target` is the job's repository as `_target_read` left it: no git
    runs here, and a row whose repository is None has it from the next import. The store never
    changes a job: whatever it raises is one line of the job's log. After activation,
    `gate import-results` mends the row. Its end, failed or not, is the job's `STORE_ENDED` file,
    which `_store_ended` waits for; a runner that dies here leaves none, and the next one tells
    the job (`_tell_untold`)."""
    gid = result["id"]
    try:
        _upsert_row(root, fx, result, target)
    except Exception as err:                            # noqa: BLE001 - R2: no job is changed
        why = " ".join(str(err).split()) or type(err).__name__
        try:
            with _open_log(entry_dir(root, gid) / "log") as log:
                log.write(f"gate {gid}: state.db not written: {why}\n"
                          .encode("utf-8", "replace"))
        except OSError:
            pass
    try:                                                # never in a `finally`: R22
        (entry_dir(root, gid) / STORE_ENDED).touch(mode=0o600)
    except OSError:                                     # a waiter then waits its bound
        pass


def _upsert_row(root, fx: Fx, result: dict, target) -> None:
    path = _optional_store(fx.env)
    if path is None:
        return
    version = store_version(path)
    if version is None:
        return
    from agentik_core import state_db
    if not version:
        raise state_db.Unavailable("the file holds no schema")
    state_db._current(version)
    conn = state_db.open(path)
    try:
        state_db.upsert_gate_result(conn, result, result_path(root, result["id"]),
                                    target=target)
    finally:
        conn.close()


def import_results(root, env) -> int:
    """`gate import-results`: every result.json under `root` upserted into the store; the number
    read. A file that does not read is a line of `import_issues`. GateError, and no store
    made, where there is none."""
    from agentik_core import state_db
    import sqlite3
    path = "store"
    try:
        path = store_path(env)
        if not store_version(path):
            raise GateError(f"no store at {path}; `agentik work import-rows` makes it")
        conn = state_db.open(path)
        try:
            if not gate_dir(root).is_dir():
                return 0
            return state_db.import_results(conn, gate_dir(root))
        finally:
            conn.close()
    except (state_db.StateError, sqlite3.Error, OSError) as err:
        raise GateError(f"{path}: {' '.join(str(err).split())}") from None


DRIFT_LIMIT = 1.0           # s2-gate-import-drift R4: the seconds the count may take, in all
CHECK_LIMIT = 30.0          # R8: the seconds of `import-results --check`, which reads each file
CHECK_SHOWN = 5             # R7: the jobs one line of the check names
CHECK_FIELDS = ("repo", "head", "exit")     # what it compares, by result.json's keys
IMPORT_VERB = "agentik session gate import-results"
STORE_NOT_WRITTEN = "state.db not written: "                  # `_store_row`'s line in a log
STORE_ENDED = "store-ended"         # R10: the empty file beside a result whose store write ended


def _finished(gdir) -> list:
    """The folders of `gdir` that hold a finished job, sorted: a `result.json` that is a file or
    a link to one, the test of `state_db.import_results` (R12)."""
    try:
        names = sorted(os.listdir(gdir))
    except FileNotFoundError:
        return []
    return [n for n in names if os.path.isfile(os.path.join(gdir, n, "result.json"))]


def _drift_count(path: str, gdir: Path) -> int | None:
    """The finished jobs under `gdir` (`_finished`) whose id
    has no `gate_jobs` row in the store at `path`, opened for reading only; None where the
    file holds no store (schema 0)."""
    from agentik_core import state_db
    conn = state_db.open(path, readonly=True)
    try:
        if not state_db.schema_version(conn):
            return None
        have = {r[0] for r in conn.execute("SELECT job_id FROM gate_jobs")}
    finally:
        conn.close()
    return sum(name not in have for name in _finished(gdir))


def _compare(path: str, gdir: Path, opened) -> tuple | None:
    """`import-results --check` (R7): (missing, conflicts, refused). `missing` counts the jobs
    `_drift_count` counts; `conflicts` holds (id, the fields of `CHECK_FIELDS` that differ);
    `refused` holds (folder, why) for a file no import can prove a row by: one the import
    refuses, and one whose id is not its folder's name (the import writes that other id's row).
    Each file goes through the import's own step (`state_db._import_one`) into
    a table in memory made by the store's own statement, so a bound, a refusal or a conversion
    is the import's. The rows are read after the files: a job that ends meanwhile has its row.
    `opened()` is called once the store is open. None where the file holds no store."""
    import sqlite3
    from agentik_core import state_db
    conn = state_db.open(path, readonly=True)
    mem = sqlite3.connect(":memory:", isolation_level=None)
    try:
        opened()
        if not state_db.schema_version(conn):
            return None
        for (made,) in conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' "
                                    "AND name = 'gate_jobs'"):
            mem.execute(made)
        read = "SELECT job_id, repo_path, head_sha, exit_code FROM gate_jobs"
        files, refused = {}, []
        for name in _finished(gdir):
            files[name] = None                      # what stands there, its values not known
            try:
                state_db._import_one(mem, os.path.join(gdir, name, "result.json"))
            except state_db._BadResult as bad:
                refused.append((name, f"{type(bad.err).__name__}: {bad.err}"))
                continue
            got = mem.execute(read).fetchone()
            mem.execute("DELETE FROM gate_jobs")
            if got[0] != name:
                refused.append((name, f"its id is {got[0]!r}"))
                continue
            files[name] = got[1:]
        have = {row[0]: row[1:] for row in conn.execute(read)}
    finally:
        mem.close()
        conn.close()
    conflicts = []
    for name, values in files.items():
        if values is not None and name in have and values != have[name]:
            conflicts.append((name, [f for f, a, b in zip(CHECK_FIELDS, values, have[name])
                                     if a != b]))
    return sum(name not in have for name in files), conflicts, refused


def _read_store(env, limit: float, read, opening: float | None = None) -> tuple | None:
    """`read(path, opened)` over the machine's store: (its value, None); (None, why) where the
    store stands and cannot be read (held, damaged, of a newer schema, a link, or no answer
    inside `limit`, or not open inside `opening`); None where no store stands, or the file
    holds none, as `import_results` reads it. The read runs on a thread that is left, never
    waited past the limit."""
    import threading
    until = time.monotonic() + limit
    try:
        path = _optional_store(env) if opening is None else store_path(env)
        if path is None or not stat.S_ISREG(os.stat(path).st_mode):
            return None
        if os.path.islink(path):
            return None, f"{path} is a link"
    except (FileNotFoundError, NotADirectoryError):
        return None
    except Exception as err:                            # noqa: BLE001 - R4: a line, never a fail
        return None, " ".join(str(err).split()) or type(err).__name__
    box: dict = {}
    opened = threading.Event()

    def run():
        try:
            box["got"] = read(path, opened.set)
        except BaseException as err:                    # noqa: BLE001 - told on the caller's thread
            box["err"] = err
        finally:
            opened.set()
    t = threading.Thread(target=run, name="gate-store-drift", daemon=True)
    t.start()
    if opening is not None and opening < limit and not opened.wait(opening):
        return None, f"no answer inside {opening:g} s"
    t.join(max(0.0, until - time.monotonic()))
    if t.is_alive():
        return None, f"no answer inside {limit:g} s"
    if "err" in box:
        err = box["err"]
        return None, " ".join(str(err).split()) or type(err).__name__
    return None if box["got"] is None else (box["got"], None)


def store_drift(root, env) -> tuple | None:
    """s2-gate-import-drift R1 and R4: (n, None), the finished jobs whose result has no row in
    the machine's store; (None, why) and None as `_read_store` has them, inside `DRIFT_LIMIT`.
    Reads ids alone (R6), never at import (a hook imports this module and never calls this, hq
    ADR 138)."""
    return _read_store(env, DRIFT_LIMIT, lambda path, _: _drift_count(path, gate_dir(root)))


def store_compare(root, env) -> tuple | None:
    """R7 and R8: `_compare`'s value inside `CHECK_LIMIT`, the store itself open inside
    `DRIFT_LIMIT` as for the count: the longer limit is for the files. No other verb calls it."""
    return _read_store(env, CHECK_LIMIT,
                       lambda path, opened: _compare(path, gate_dir(root), opened), DRIFT_LIMIT)


def _jobs_named(pairs) -> str:
    """`<id> (<what>), ...`: `CHECK_SHOWN` at most, then how many more, on one line whatever a
    folder's name or a message holds."""
    def plain(text, most):
        return "".join(c if c.isprintable() else c.encode("unicode_escape").decode()
                       for c in str(text)[:most])
    shown = ", ".join(f"{plain(name, 255)} ({plain(what, 200)})"
                      for name, what in pairs[:CHECK_SHOWN])
    more = len(pairs) - CHECK_SHOWN
    return f"{shown} and {more} more" if more > 0 else shown


def compare_lines(missing: int, conflicts, refused) -> list:
    """The lines of `import-results --check`, one for each count that is not 0 (R7)."""
    lines = [drift_line(missing, None)] if missing else []
    if conflicts:
        n = len(conflicts)
        differ = "s differ from their rows" if n != 1 else " differs from its row"
        lines.append(f"gate: {n} finished job{differ} in the store (state.db): "
                     f"{_jobs_named([(name, ', '.join(fields)) for name, fields in conflicts])}; "
                     f"{IMPORT_VERB}")
    if refused:
        n = len(refused)
        lines.append(f"gate: {n} finished job{'s' if n != 1 else ''} cannot be compared with the "
                     f"store (state.db), and gate import-results mends none of them: "
                     f"{_jobs_named(refused)}")
    return lines


def drift_line(n, why) -> str:
    """The one line of a count (R1) or of a store that cannot be read (R4)."""
    if why is not None:
        return ("gate: the store (state.db) could not be read, so the finished jobs not in it "
                f"are not counted: {why}")
    return (f"gate: {n} finished job{'s are' if n != 1 else ' is'} not in the store (state.db); "
            f"{IMPORT_VERB}")


def drift_status_line(root, env) -> str | None:
    """What `gate status` and `doctor` add (R1): None with no store and at 0, as the base."""
    got = store_drift(root, env)
    if got is None or got == (0, None):
        return None
    return drift_line(*got)


def _store_ended(log) -> None:
    """R10: a result is read while its runner is still at the store write, so wait for that
    write's end, the `STORE_ENDED` file beside the job's `log`: until the result is as old as the
    store's busy timeout and one second, so a runner that died there costs that once, and a
    result from before the mark, or one dated as far ahead, costs nothing."""
    if not isinstance(log, str) or not log:
        return
    d = os.path.dirname(log)
    mark = os.path.join(d, STORE_ENDED)
    if os.path.exists(mark):
        return
    from agentik_core import state_db
    bound = state_db.BUSY_TIMEOUT_MS / 1000 + 1
    try:
        age = time.time() - os.stat(os.path.join(d, "result.json")).st_mtime
    except (OSError, ValueError):
        return
    if abs(age) >= bound:
        return
    left, step = bound - max(0.0, age), 0.02
    until = time.monotonic() + left
    for _ in range(int(left / step) + 1):               # counted too: a clock may stand
        if os.path.exists(mark) or time.monotonic() >= until:
            return
        time.sleep(step)


def store_failed_line(result) -> str | None:
    """R2: the line `_store_row` wrote to this job's log where its own write to the store
    failed, read from the log's tail once that write has ended (`_store_ended`); None where it
    wrote none."""
    if not isinstance(result, dict):
        return None
    _store_ended(result.get("log"))
    mark = f"gate {result.get('id')}: {STORE_NOT_WRITTEN}"
    for ln in reversed(log_lines(result.get("log"))):
        if ln.startswith(mark):
            return ln.rstrip("\n")
    return None


def say_store_failed(result) -> None:
    """R2 and R11: `store_failed_line` on stderr, beside each result line a verb prints."""
    line = store_failed_line(result)
    if line is not None:
        print(line, file=sys.stderr, flush=True)


def _tell(root, fx: Fx, cfg: dict, result: dict, between) -> None:
    """A result's line to its chain's inbox, then `between()`, then to its caller's session's
    inbox where it has no chain, then to ntfy."""
    gid = result["id"]
    caller = result.get("caller")
    if "chain" in result:
        # Brief 2, R2: a chain's line is written while its entry is still queued, so a
        # `wait_chain` that reads no open job then reads the line, and never answers 2 in
        # between. A runner that dies here leaves the entry beside its result and its mark,
        # which the next one only drops (`_recover`, `_step`): the line is not written twice.
        # One that died before the mark told nothing, and the next one does (`_tell_untold`).
        try:
            inbox_write(root, caller, result)
        except OSError as err:
            fx.log(f"gate {gid}: the inbox of chain {result['chain']} was not written: {err}")
    between()
    if "chain" not in result and isinstance(caller, str) and caller:
        try:
            inbox_write(root, caller, result)
        except OSError as err:
            fx.log(f"gate {gid}: the inbox of {caller} was not written: {err}")
    err = notify(result, cfg, fx.post)
    if err:
        fx.log(err)


def _tell_untold(root, fx: Fx, cfg: dict, gid: str) -> None:
    """s2-gate-import-drift R22: a result with no `STORE_ENDED` mark is a runner's that died
    before it told anyone (R10's order), and is told now (`_tell_ended`); the caller takes the
    entry out after. One a live `gate drop` has in hand is left to it, which tells it itself;
    that is read before the job's mark, since the drop lets go only after it. Where that drop
    then dies, the sweep of its own mark tells the job (`_sweep_told`)."""
    if gid not in _sweep_told(root, fx, cfg):
        _tell_ended(root, fx, cfg, gid)


def _sweep_told(root, fx: Fx, cfg: dict) -> set:
    """`_sweep_drops`, each dead drop's job told where the drop had not (R24). A rerun taken
    out is left to `_not_rerun`, which sent the first's line or sends it at the entry."""
    def tell(gid):
        if (_load(result_path(root, gid)) or {}).get("flake") != NOT_RERUN:
            _tell_ended(root, fx, cfg, gid)
    return _sweep_drops(root, tell)


def _tell_ended(root, fx: Fx, cfg: dict, gid: str) -> None:
    """Of a result with no `STORE_ENDED` mark, whose writer is dead: the store's row, then the
    line and the post. The row has no repository until the next import: what the dead runner read
    is gone with it, and no git runs once a result stands. One with its mark is told no second
    time. A flake has its row alone: its
    rerun's line is the one, or `_not_rerun` sent it."""
    result = _load(result_path(root, gid))
    if result is None or result.get("id") != gid \
            or (entry_dir(root, gid) / STORE_ENDED).exists():
        return
    _store_row(root, fx, result)
    if result.get("flake") not in (FLAKE, NOT_RERUN):
        _tell(root, fx, cfg, result, lambda: None)


def _left(root, fx: Fx, e: dict) -> dict | None:
    """Build 2, S2: the result a rerun taken out of the queue leaves under its own id, exit
    130, `flake: load, not rerun` and `rerun_of` the first, so its id is never unknown; a
    reader takes the first's result for it (`resolved`). One already there is kept. The result
    written, or None; its store's row is `_not_rerun`'s, after the waiter is served."""
    gid = e["id"]
    if result_path(root, gid).exists():
        return None
    _mkdir(entry_dir(root, gid))
    result = {"id": gid, "repo": e.get("repo"), "command": e.get("command"),
              "exit": CALLER_EXIT, "started": None, "ended": fx.now(), "seconds": None,
              "log": str(entry_dir(root, gid) / "log"), "caller": e.get("caller"),
              "cut": CUT_CALLER, "head": None, "key": _str_or_none(e.get("key")),
              "flake": NOT_RERUN, "rerun_of": e.get("rerun_of")}
    _target_read(fx, e)
    _write_private(result_path(root, gid), json.dumps(result, indent=1) + "\n")
    return result


def resolved(root, r):
    """Build 2, S2: a result as a wait or a drop answers it: for what a rerun taken out left
    (`_left`), the first's result, where it is still there; else `r`."""
    of = r.get("rerun_of") if isinstance(r, dict) and r.get("flake") == NOT_RERUN else None
    first = _load(result_path(root, of)) if isinstance(of, str) and ID.match(of) else None
    return first if first is not None else r


def _not_rerun(root, fx: Fx, cfg: dict, e: dict) -> dict | None:
    """hw5 F3: rerun `e` has not started `RERUN_WAIT` after its flake, or is dropped (build 2,
    S5): the rerun leaves its result (`_left`, S2) first, then the flake's result reads `flake:
    load, not rerun` as its line is sent and the rerun is taken out of the queue; a pass that
    finds the first still `load` beside that result does it all again (hw5b D1). Last, the
    store's row of the result this call left (`_store_row`), as `_finish` writes its own. The
    first's result, or None. The line told is the first's, whose own row stands (R10)."""
    gid = e["id"]
    of = e.get("rerun_of")
    first = _load(result_path(root, of)) if isinstance(of, str) and ID.match(of) else None
    left = _left(root, fx, e)
    def take():
        _unlink(_queue(root) / f"{gid}.json")
        _unlink(cancel_path(root, gid))
    if first is None or first.get("flake") != FLAKE:
        take()
    else:
        first["flake"] = NOT_RERUN
        def mark():
            _write_private(result_path(root, first["id"]), json.dumps(first, indent=1) + "\n")
            take()
        _tell(root, fx, cfg, first, mark)
    if left is not None:
        _store_row(root, fx, left, e["target"])
    return first


def grant_env(e: dict) -> dict:
    """hw6 B5: the job's environment, its id, and its class as granted: `AGENTIK_CPUS`,
    `AGENTIK_MEM_MB`, and `GOMAXPROCS` where the job's environment holds none. Row
    s2-gate-command-env R1: git's inherited config variables go but the push barrier's pairs,
    by `land.sanitized_git_env`, the rule a check's `land.bare_env` runs `make check` with, so a
    command job (`-- make check` among them) reads what a `--check` job reads; the entry's `env`
    holds the barrier its caller read (`entry_env`). The owner's ruling on update 19, Part 1.2
    (a): the same rule sets GIT_NO_REPLACE_OBJECTS=1 and GIT_GRAFT_FILE /dev/null (with
    GIT_ADVICE=0, so the graft advice /dev/null brings stays quiet: s2-gate-graft-advice) and drops
    GIT_REPLACE_REF_BASE, GIT_OBJECT_DIRECTORY and GIT_ALTERNATE_OBJECT_DIRECTORIES, for every
    job kind (`--check`, a command, `land`, `batch-merge`, `publish`)."""
    from . import land
    g = e.get("grant") if _class_ok(e.get("grant")) else entry_class(e)
    held = e.get("env") or {}
    env = {**land.sanitized_git_env(held, land.barrier_pairs(held)), JOB_MARK: e["id"], "AGENTIK_CPUS": str(g["cpu"]),
           "AGENTIK_MEM_MB": str(g["mem_mb"])}
    env.setdefault("GOMAXPROCS", str(g["cpu"]))
    return env


def factor_of(text) -> float | None:
    """The test time factor `text` gives, as the tests' `_timing.scaled` reads it: a number of
    at least 1, not infinite; None where `scaled` would not take it and uses its default."""
    try:
        factor = float(text)
    except (TypeError, ValueError):
        return None
    return factor if 1 <= factor < float("inf") else None


def factor_compared(text) -> bool:
    """Review 1, F4: whether a test time factor sets two checks apart, one over
    `FACTOR_LOADED`, since some tests assert a bound the factor lengthens; a factor at most it,
    or one that reads as the default, proves the same as the landing's own."""
    factor = factor_of(text)
    return factor is not None and factor > FACTOR_LOADED


def time_factor(e: dict, ceiling) -> dict | None:
    """Row 236, item 1: the test time factor of a check's job (`_check_like`), read at its
    start: the one its caller set, which stands, else `FACTOR_CALM` where the judged load
    (`e["load_judged"]`) is at or under `ceiling` and `FACTOR_LOADED` over it or where the
    load was not read. A typed value that `factor_of` does not take, as `_timing.scaled` would
    not, counts as unset (review 1, F3), and `typed` holds it. {"value", "load", "ceiling",
    "set"[, "typed"]}, `set` "caller" or "gate"; None
    for any other job, which gets no factor. The factor lengthens a test's own time bounds,
    which some tests assert, so a proof compares one over `FACTOR_LOADED` (`land.env_digest`,
    `factor_compared`)."""
    if not _check_like(e.get("command")):
        return None
    judged = e.get("load_judged") if _number(e.get("load_judged")) else None
    top = ceiling if _number(ceiling) else None
    held = e.get("env") if isinstance(e.get("env"), dict) else {}
    typed = held.get(TIME_FACTOR)
    if isinstance(typed, str) and factor_of(typed) is not None:
        return {"value": typed, "load": judged, "ceiling": top, "set": "caller"}
    calm = judged is not None and top is not None and judged <= top
    tf = {"value": FACTOR_CALM if calm else FACTOR_LOADED, "load": judged, "ceiling": top,
          "set": "gate"}
    if isinstance(typed, str):
        tf["typed"] = typed
    return tf


def _factor_line(tf: dict) -> str:
    """The job log's line of `time_factor`'s answer."""
    load = "not read" if tf["load"] is None else tf["load"]
    typed = f"; the typed {tf['typed'][:40]!r} was not a factor" if "typed" in tf else ""
    return (f"{TIME_FACTOR}={tf['value']}, set by the {tf['set']}: judged load {load}, "
            f"ceiling {tf['ceiling']}{typed}")


def _start(root, fx: Fx, cfg: dict, e: dict, s: _Set) -> None:
    """Spawn one entry into the set. Its id goes to runner.json first, its `pgid` null until
    the spawn answers, so a runner that dies in between leaves the entry named and the next
    one closes it, 125, and never runs it twice; with no pgid, `_recover` signals nothing.
    The child holds its log; the runner reopens it at the end. A command that cannot start
    is closed here, 127, and counts as no start. A check in a checkout of its commit
    (`commit_check`) starts in the repository's common directory, and its head and tree are that
    commit's: the folder it was queued for may have moved or gone (design/62, F5), and its dirt
    is none of the check's, so it is not read."""
    gid = e["id"]
    commit = commit_check(e["command"])
    d = entry_dir(root, gid)
    _mkdir(d)
    s.starting = gid
    _runner_write(root, fx, s)
    if not (_queue(root) / f"{gid}.json").exists() or drop_path(root, gid).exists():
        # hw5 F4, build 2 S7: a drop in hand after the pick; not run, and the drop finishes it
        s.starting = None
        _runner_write(root, fx, s)
        return
    # Packet FW2 R2: the head before the spawn, since a queued entry's repo may move while it
    # waits; kept on the entry in memory for `_finish`. A head that raises reads None.
    try:
        e["head"] = _clean_head(commit[1] if commit else fx.head(e["repo"]))
    except Exception:
        e["head"] = None
    _target_read(fx, e)
    # Packet gl1 R1: the machine just before the spawn, the dirt first so that the load is the
    # last read; neither moves `started`. The end sides are read once the child is reaped.
    e["beside"] = [c.e["id"] for c in s.running]
    e["dirty"] = {"start": None if commit else _dirty_read(fx, gid, e["repo"], "start"),
                  "end": None}
    e["load"] = {"start": _loads_read(fx, gid, "start"), "end": None}
    one = e["load"]["start"][0] if isinstance(e["load"]["start"], list) else None
    e["load_judged"] = _judged(one if _number(one) else None, _grants(s))     # sq1 I3
    # hw1 W2: the head's tree where the folder was clean at the start, read after its dirt.
    e["start_tree"] = _tree(commit[2], commit[1]) if commit \
        else _tree_read(fx, gid, e["repo"]) if e["dirty"]["start"] == 0 else None
    started = fx.now()
    q = e.get("queued")
    e["waited"] = round(max(0.0, started - q), 1) if _number(q) and _number(started) else None
    ceiling = _ceiling(cfg, fx)
    tf = time_factor(e, ceiling)                                          # row 236, item 1
    env = grant_env(e)
    if tf is not None:
        e["time_factor"] = tf
        env[TIME_FACTOR] = str(tf["value"])
    with _open_log(d / "log") as log:
        log.write(f"gate {gid}: {e['repo']}: {shlex.join(e['command'])}\n".encode())
        if tf is not None:
            log.write(f"gate {gid}: {_factor_line(tf)}\n".encode())
        log.flush()
        try:
            p = fx.popen(e["command"], cwd=commit[2] if commit else e["repo"], env=env,
                         stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                         start_new_session=True, close_fds=True)
        except (OSError, ValueError, subprocess.SubprocessError) as err:
            log.write(f"gate {gid}: cannot start: {err}\n".encode())
            p = None
    s.starting = None
    if p is None:
        _close(root, fx, cfg, e, 127, started, None, s, reaped=False)
        return
    # hw5 F3: what a flake's second test reads, kept on the entry in memory: the ceiling at
    # the start, and every job that ran beside it, at its start or after.
    e["ceiling"] = ceiling
    e["alongside"] = list(e["beside"])
    for c in s.running:
        c.e.setdefault("alongside", []).append(gid)
    s.running.append(_Child(e, p, started))
    s.last_start = started
    _runner_write(root, fx, s)


def _close(root, fx: Fx, cfg: dict, e: dict, rc: int, started, cut, s: _Set,
           reaped: bool = True, pgid=None) -> None:
    """Close a started entry: the end sides of its load and dirt read after `ended`, when a
    child was reaped (a 127 had none, so its end sides stay null); `pgid` is the child's group."""
    ended = fx.now()
    if reaped:
        e["load"]["end"] = _loads_read(fx, e["id"], "end")
        if commit_check(e["command"]) is None:
            e["dirty"]["end"] = _dirty_read(fx, e["id"], e["repo"], "end")
    with _open_log(entry_dir(root, e["id"]) / "log") as log:
        log.write(f"gate {e['id']}: exit {rc} in {round(ended - started)} s\n".encode())
    flake = is_flake(e, rc, entry_dir(root, e["id"]) / "log") if reaped and cut is None \
        else None
    _finish(root, fx, cfg, e, rc, started, ended, cut, flake=flake, pgid=pgid)
    _runner_write(root, fx, s)


def _tail(path, most: int = FLAKE_TAIL) -> bytes:
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - most))
            return fh.read()
    except (OSError, TypeError, ValueError):
        return b""


def is_flake(e: dict, rc, log) -> bool | None:
    """hw5 F3: whether a red closed by its own exit, not cut, is a load flake; None where the
    first test fails, so the second is not asked. Never a landing's job, never a rerun, and
    never a job the `gate run` verb did not queue (build 2, S1: its red is its result). Its
    log's last `FLAKE_TAIL` bytes hold a time bound's stop line, or its exit is a `timeout`'s
    124, and none of `NOT_FLAKE`; and the 1-minute load at its start was at or over its
    ceiling (ruling 4's word for over), or another job ran beside it."""
    if rc == 0 or not isinstance(rc, int) or isinstance(rc, bool) or e.get("rerun_of") \
            or e.get("may_rerun") is not True or land_branch(e.get("command")) is not None:
        return None
    tail = _tail(log)
    stop = rc == 124 or any(s in tail for s in STOP_LINES) or PYTEST_TIMEOUT.search(tail)
    if not stop or any(s in tail for s in NOT_FLAKE):
        return None
    load = (e.get("load") or {}).get("start") if isinstance(e.get("load"), dict) else None
    one, ceiling = (load[0] if isinstance(load, list) and load else None), e.get("ceiling")
    one = e["load_judged"] if _number(e.get("load_judged")) else one     # sq1 I3: the judged
    loaded = _number(one) and _number(ceiling) and one >= ceiling
    return bool(loaded or e.get("alongside"))


def _cut_reaped(c: _Child, fx: Fx) -> bool:
    """Whether a child the cut signalled is gone, its seconds kept where `wait4` gave them."""
    code, cpu = fx.reap(c.proc)
    if code is not None:
        c.e["cpu_seconds"] = cpu
    return code is not None


def _peaks(fx: Fx, s: _Set) -> None:
    """hw6 B2: every `SAMPLE_EVERY` seconds one sample of the running jobs' groups, each
    job's `peak_mb` the largest sum seen; a sample that fails is skipped, never raised."""
    if not s.running:
        return
    now = fx.now()
    if s.last_sample is not None and now - s.last_sample < SAMPLE_EVERY:
        return
    s.last_sample = now
    try:
        got = fx.sample([getattr(c.proc, "pid", None) for c in s.running])
    except Exception as err:                            # noqa: BLE001 (a sample is skipped)
        fx.log(f"gate: a sample of the running groups failed: {err}")
        return
    for c in s.running:
        mb = got.get(getattr(c.proc, "pid", None)) if isinstance(got, dict) else None
        if _number(mb):
            was = c.e.get("peak_mb")
            c.e["peak_mb"] = max(mb, was) if _number(was) else mb


def _reap(root, fx: Fx, cfg: dict, s: _Set) -> bool:
    """One look at each child, never waiting on any: a finish kills what its group left
    running, since the key frees here and the next of that key would overlap it, and closes
    it with the command's own code; at its wall, the group's SIGTERM, then at the grace SIGKILL (the child is not polled between them, so its
    group's id stays its own), then 124 once it is gone or a second grace has passed. True
    when one closed."""
    closed = False
    _peaks(fx, s)
    for c in list(s.running):
        now, code, cut = fx.now(), None, None
        if c.term_at is None:
            code, c.e["cpu_seconds"] = fx.reap(c.proc)
            if code is not None:
                code = code if code >= 0 else 128 - code
                _signal_group(c.proc.pid, signal.SIGKILL, fx)
            elif cancel_path(root, c.e["id"]).exists() or now - c.started >= (
                    c.e["wall"] if isinstance(c.e.get("wall"), int) else WALL):
                c.cut = CUT_CALLER if cancel_path(root, c.e["id"]).exists() else CUT_WALL
                c.term_at = now
                if not _signal_group(c.proc.pid, signal.SIGTERM, fx):
                    c.kill_at = now
        elif c.kill_at is None:
            if now - c.term_at >= fx.grace:
                _signal_group(c.proc.pid, signal.SIGKILL, fx)
                c.kill_at = now
        elif _cut_reaped(c, fx) or now - c.kill_at >= fx.grace:
            cut = c.cut or CUT_WALL
            code = CALLER_EXIT if cut == CUT_CALLER else 124
        if code is not None:
            s.running.remove(c)
            _close(root, fx, cfg, c.e, code, c.started, cut, s, pgid=c.proc.pid)
            closed = True
    return closed


def _recover(root, fx: Fx, cfg: dict) -> None:
    """A runner.json while this runner holds the flock is a dead runner's: for each entry
    it names, kill the group, when it names one, write 125 unless a result is there, which is
    told where it was not (`_tell_untold`), and remove the checkout the job left; drop the
    file."""
    path = gate_dir(root) / "runner.json"
    r = runner_info(root)
    if r is None:
        _unlink(path)
        return
    for gid, pgid in _pairs(r):
        killed = _kill_group(pgid, fx)
        e = _load(_queue(root) / f"{gid}.json") or {"id": gid}
        e["id"] = gid
        if result_path(root, gid).exists():
            _tell_untold(root, fx, cfg, gid)
            _unlink(_queue(root) / f"{gid}.json")
            _drop_checkout(root, fx, e, pgid)
        else:
            what = "its group was killed" if killed else "no group to kill"
            _finish(root, fx, cfg, e, 125, _started_at(root, gid), fx.now(), CUT_DIED,
                    note=f"the runner (pid {r.get('pid')}) died; {what}", pgid=pgid)
    _unlink(path)
    fx.log(f"gate: a stale runner.json (pid {r.get('pid')}) was recovered")


def _lock_wait(head: dict, running: list[dict]) -> str | None:
    """The lock that alone keeps the head from starting, for the 126 cut. An entry behind
    its own key could not start anyway, and a path a running entry names is held by a
    command with a wall of its own: neither ticks, which is S38's meaning, where the head's
    wall never ran out on the entry in front of it."""
    if entry_key(head) in {entry_key(x) for x in running}:
        return None
    named = _named(running)
    return next((p for p in _locks(head) if not _is_named(p, named) and os.path.exists(p)), None)


def _step(root, fx: Fx, cfg: dict, s: _Set) -> bool:
    """One pass: True when it started or closed an entry. `s.seen` is the runner's memory of
    when it first saw each head locked: the 126 cut counts the wall from there, never from
    `queued`, and a head seen unlocked starts again (Amendment 1, F1). The head is the
    oldest entry not running."""
    if _reap(root, fx, cfg, s):
        return True
    running = [c.e for c in s.running]
    busy = {x["id"] for x in running} | _sweep_told(root, fx, cfg)   # S7: in a drop's hand
    es = [e for e in entries(root) if e["id"] not in busy]
    for e in es:
        if result_path(root, e["id"]).exists():       # a runner died after its result
            if (_load(result_path(root, e["id"])) or {}).get("flake") == NOT_RERUN:
                _not_rerun(root, fx, cfg, e)          # hw5b D1: a take-out cut short
            else:
                _tell_untold(root, fx, cfg, e["id"])
                _unlink(_queue(root) / f"{e['id']}.json")
            return True
    _sweep_marks(root)
    for e in es:                                      # fw5 R4: a marked entry never starts
        if cancel_path(root, e["id"]).exists():
            now = fx.now()
            s.seen.pop(e["id"], None)
            _finish(root, fx, cfg, e, CALLER_EXIT, now, now, CUT_CALLER,
                    note="its caller left the wait; not run")
            return True
    now = fx.now()
    for e in es:                                      # hw5 F3: a rerun not started in time
        if _number(e.get("flaked")) and now - e["flaked"] >= RERUN_WAIT:
            s.seen.pop(e["id"], None)
            _not_rerun(root, fx, cfg, e)
            return True
    es = pick_order(es, now)                          # hw5 F1: the head is the pick's
    if not es:
        return False
    head, seen = es[0], s.seen
    held = _lock_wait(head, running)
    wall = head.get("wall") if isinstance(head.get("wall"), int) else WALL
    for gid in [k for k in seen if k != head["id"] or not held]:
        del seen[gid]
    if held:
        first = seen.setdefault(head["id"], now)
        if now - first > wall:
            del seen[head["id"]]
            _finish(root, fx, cfg, head, 126, first, now, CUT_LOCK,
                    note=f"lock {held} held past the wall ({wall} s); not run")
            return True
    memo: dict = {}                                   # one load read a pass, as at the pin
    _forget(s, {e["id"] for e in es})
    holds, behind = {}, None
    for e, why in _holds(es, running):
        if why is not None or _bar(cfg, fx, e, running, s.last_start, now, memo) is not None:
            _load_pass(s, e["id"], now)
            continue
        if behind is not None and not e.get("rerun_of") and not is_light(e):   # fix 2, H2
            holds[e["id"]] = {"what": f"the budget, behind {behind[0]}", "since": behind[1]}
            _load_pass(s, e["id"], now)
            continue
        held = _admit(root, fx, cfg, e, s, now, memo)
        if held is None:
            _write_holds(root, s, holds)
            _start(root, fx, cfg, e, s)
            return True
        holds[e["id"]] = {"what": "; ".join(w for _, w, _ in held),
                          "since": min(t for _, _, t in held)}
        if any(k == "disk" for k, _, _ in held):      # fix 1, F1: its reader names the largest
            holds[e["id"]]["disk"] = True
        first = next((t for k, _, t in held if k == "budget"), None)
        if first is not None and now - first >= BUDGET_PASS:
            behind = (e["id"], first)
    _write_holds(root, s, holds)
    return _reclaim_due(root, fx, cfg, holds, now) is not None     # hw10 R6


def _forget(s: _Set, ids: set) -> None:
    """The runner's memory of the budget's holds, kept only for the entries still queued; a
    guard keeps none, since its bound counts from the entry's `queued` (fix 1, A1)."""
    for k in [k for k in s.budget_since if k not in ids]:
        del s.budget_since[k]
    for k in [k for k in s.load_holds if k not in ids]:     # sq1 I2
        del s.load_holds[k]


def _load_pass(s: _Set, gid, now, judged=None, *, alone=False) -> None:
    """sq1 I2: one pass's word on entry `gid`'s hold for load. The seconds from a pass that held
    it for load to the next pass are its seconds held; `judged`, the judged load of a pass that
    holds it, else None, which ends the run of holds; the highest judged load is kept."""
    m = s.load_holds.get(gid)
    if m is None:
        if judged is None:
            return
        m = s.load_holds[gid] = {"held": 0.0, "most": judged, "last": None,
                                 "alone": 0.0, "no_jobs": 0.0}
    # Attribute the interval to the previous pass, even when this pass
    # admits the job or finds an earlier reason to wait (a key or lock).
    if _number(m["last"]) and _number(now) and now >= m["last"]:
        elapsed = now - m["last"]
        m["held"] += elapsed
        if m["was_alone"]:
            m["alone"] += elapsed
            if m["was_empty"]:
                m["no_jobs"] += elapsed
    m["last"] = now if judged is not None else None
    if judged is not None:
        m["most"] = max(m["most"], judged)
        m["was_alone"] = alone
        m["was_empty"] = not s.running


def _load_record(m: dict) -> dict:
    """Sampled seconds for this runner only. Never reconstruct gaps from queue age."""
    return {"load_alone": round(m["alone"], 1), "load_alone_no_jobs": round(m["no_jobs"], 1),
            "load_held": round(m["held"], 1), "load_most": round(m["most"], 2)}


def _write_holds(root, s: _Set, holds: dict) -> None:
    """holds.json, what holds each entry the budget or a guard holds and since when, which
    `status` reads; written only when it moved. sq1 I2: an entry's item carries its hold
    for load so far, the runner's own, so no queued entry's file is rewritten."""
    for gid, item in holds.items():
        if gid in s.load_holds:
            item.update(_load_record(s.load_holds[gid]))
    if holds == s.holds:
        return
    try:
        _write_private(gate_dir(root) / HOLDS, json.dumps(holds) + "\n")
    except OSError:                                     # status then names no hold
        return
    s.holds = dict(holds)


def _machine_config(cfg: dict, fx: Fx) -> dict:
    """What `machine.budget` reads of the gate's profile: the gate's own ceiling (`_ceiling`),
    and the reserve and the floor where set (hw6 R2)."""
    out = {"load_ceiling": _ceiling(cfg, fx)}
    out.update({k: cfg[k] for k in ("mem_reserve_mb", "disk_floor_gb") if k in cfg})
    return out


def _snap_for(fx: Fx, s: _Set, folder, now) -> dict:
    """The machine for a start in `folder`, its volume named `job` (R4); one read a folder per
    `SNAP_EVERY`; a read that raises is an empty snapshot, every part then unread."""
    hit = s.snaps.get(folder)
    if hit is not None and 0 <= now - hit[0] < SNAP_EVERY:
        return hit[1]
    try:
        snap = fx.snapshot({"job": folder, "gocache": None})
    except Exception as err:                            # noqa: BLE001 (each part unread)
        fx.log(f"gate: the machine was not read: {err}")
        snap = None
    snap = snap if isinstance(snap, dict) else {}
    s.snaps[folder] = (now, snap)
    return snap


def _grants(s) -> list[dict]:
    """The grants of the running heavy jobs, each its class where it holds none: what the
    budget counts against the cores, and what the judged load subtracts (sq1 I1)."""
    return [c.e.get("grant") if _class_ok(c.e.get("grant")) else entry_class(c.e)
            for c in s.running if not is_light(c.e)]


def _judged(x, grants) -> float | None:
    """sq1 I1: the one-minute load `x` less the cores of `grants`, never under zero; a job
    over its grant still counts for the excess; None where the load was not read."""
    if x is None:
        return None
    return max(0.0, float(x) - sum(float(g["cpu"]) for g in grants))


def _admit(root, fx: Fx, cfg: dict, e: dict, s: _Set, now, memo):
    """hw6 B3, B4, B7: None where `e` may start now, its grant kept on it, else what holds it,
    [(part, why, since)]. The budget (`grant`) holds under `hold` until it fits. Fix 1, A1: a
    guard holds an entry only while less than its bound (`gate.<guard>_hold_max`) has passed
    since the entry's `queued`, then is passed over and named in `over`; the time is on disk,
    so a restart starts no hold over. A part whose reading is a fault holds nothing and is
    named in `guard_unread`. Under `observe` the budget, the pressure and the disk hold
    nothing and `would_hold` names each with its reading at this pass (F6); the load holds
    under both. A rerun is left to hw5's bars by the budget and the load (F2), and a light
    entry by the budget and the load, its grant its own class, and a light job running is
    not counted against another's grant (A2, fix 2 H2). Fix 2: a guard passes over an entry
    whose age is negative, a clock it cannot trust (H1), and the age is tested before
    `observe` names a guard (H3). The grant is the class clamped to the budget (N4). The
    runner reads no disk consumer: the reader that prints the hold does (F1)."""
    gid = e["id"]
    snap = dict(_snap_for(fx, s, e.get("repo"), now))
    if "load" not in memo:
        memo["load"] = _load_read(fx)
    grants = _grants(s)
    x = _judged(memo["load"], grants)                 # sq1 I1: the load others make
    snap["load"] = None if x is None else [x, x, x]
    cls = entry_class(e)
    parts = machine.budget(snap, grants, _machine_config(cfg, fx), cls, volume="job")["parts"]
    mode = cfg.get("budget", "hold")
    q = e.get("queued")
    age = now - q if _number(q) and _number(now) else None
    skip = {"grant", "load"} if e.get("rerun_of") or is_light(e) else set()
    if is_reclaim(e):                                 # hw10 R5: it frees, never fills
        skip |= {"pressure", "disk"}
    held, unread, over, would, judged = [], [], [], {}, None
    for name in machine.PARTS:
        part, word = parts[name], "budget" if name == "grant" else name
        if name in skip:
            continue
        if part["state"] == "unread":
            unread.append(word)
            continue
        if part["state"] != "held":
            continue
        if name == "grant":
            if mode != "hold":
                would[word] = part["why"]
            else:
                held.append((word, part["why"], s.budget_since.setdefault(gid, now)))
            continue
        if age is None or age < 0 or age >= cfg.get(f"{name}_hold_max", HOLD_MAX):
            over.append(word)                         # fix 2: H1 a clock stepped back, H3
            continue
        if name != "load" and mode != "hold":
            would[word] = part["why"]
            continue
        held.append((word, part["why"], q))
        if name == "load" and _number(part.get("reading")):
            judged = part["reading"]
    _load_pass(s, gid, now, judged, alone=len(held) == 1)
    if held:
        return held
    hold = s.load_holds.pop(gid, None)
    if hold is not None:
        e.update(_load_record(hold))
    got = None if is_light(e) else parts["grant"]["reading"]
    e["grant"] = {"cpu": max(1, int(round(got["cpu"]))),
                  "mem_mb": max(1, int(round(got["mem_mb"])))} \
        if isinstance(got, dict) and _number(got.get("cpu")) and _number(got.get("mem_mb")) \
        else cls
    e.update({k: ", ".join(v) for k, v in (("over", over), ("guard_unread", unread)) if v})
    if would:
        e["would_hold"] = would
    return None


def serve(root, fx: Fx | None = None) -> int:
    """The runner. Exits 0 when another holds gate/runner.lock; else closes what a dead runner
    left, sweeps the checkouts no queued entry has (`_sweep_checkouts`) and runs the queue,
    and after `fx.idle` seconds with nothing running or queued removes runner.json, releases
    the lock, rescans, and retakes it when an entry appeared, else exits 0."""
    fx = fx or Fx()
    g = gate_dir(root)
    _mkdir(_queue(root))
    with open(g / "runner.lock", "a+") as fh:
        if not _take(fh, fx):
            return 0
        cfg = _config(fx.env, fx.log)
        _recover(root, fx, cfg)
        _sweep_checkouts(root, fx)
        _prune(root, fx.now())
        while True:
            s = _Set(fx.now())
            _runner_write(root, fx, s)
            idle_at = fx.now()
            while True:
                if _step(root, fx, cfg, s):
                    idle_at = fx.now()
                    continue
                if not s.running and not entries(root) and fx.now() - idle_at >= fx.idle:
                    break
                fx.sleep(fx.poll)
            _unlink(g / "runner.json")
            fx.flock(fh.fileno(), fcntl.LOCK_UN)
            if not entries(root) or not _take(fh, fx):
                return 0


# ---- the reads ---------------------------------------------------------------

def _start_dirt(d):
    v = d.get("start") if isinstance(d, dict) else d
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def mark_text(result: dict) -> str:
    """hw5 F5: `dropped; `, `flake: load; `, `flake: load, not rerun; ` and `rerun of <id>; `,
    each where the result or its inbox line holds it; "" for an older one."""
    out = "dropped; " if result.get("dropped") is True else ""
    flake = result.get("flake")
    out += f"flake: {flake}; " if flake in (FLAKE, NOT_RERUN) else ""
    of = result.get("rerun_of")
    out += f"rerun of {of}; " if isinstance(of, str) and ID.match(of) else ""
    for k, word in (("over", "over"), ("guard_unread", "guard unread")):     # hw6 B4
        v = result.get(k)
        out += f"{word}: {v[:40]}; " if isinstance(v, str) and v else ""
    return out


def wait_line(result: dict) -> str:
    """The pin's line; a chain's (design/31 item 10) adds the head, the dirt when it is not
    0 and the label cut to `LABEL_MOST` bytes, before the log."""
    head = (f"gate {result.get('id')} {result.get('repo')}: exit {result.get('exit')} in "
            f"{_minutes(result.get('seconds'))} min; ")
    if "chain" in result:
        h, dirt, lab = _clean_head(result.get("head")), _start_dirt(result.get("dirty")), \
            _label(result.get("label"))
        head += f"head {h[:7] if h else '?'}; "
        head += f"dirty {dirt}; " if dirt else ""
        head += f"{lab}; " if lab else ""
    head += mark_text(result)                                 # hw5 F5
    x = result.get("exit")
    fail = fail_text(result.get("log"), result.get("id")) if x != 0 or isinstance(x, bool) \
        else None
    head += f"fail {fail}; " if fail else ""                  # hw1 W5
    reached = reached_text(result)                             # p1b change 3
    head += f"reached {reached}; " if reached else ""
    return head + f"log {result.get('log')}"


def log_lines(path) -> list[str]:
    """The lines of a job log's last 64 KiB, the first, maybe cut, dropped where the read did
    not start at the top; [] where it is no regular file or cannot be read. Opened so that a
    FIFO cannot block and a link is not followed, since a hook reads it (hw1 W5)."""
    if not isinstance(path, str) or not path:
        return []
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except (OSError, ValueError):
        return []
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return []
        start = max(0, st.st_size - 65536)
        os.lseek(fd, start, os.SEEK_SET)
        data = store.read_up_to(fd, 65536)
    except OSError:
        return []
    finally:
        os.close(fd)
    lines = data.decode("utf-8", "replace").splitlines()
    return lines[1:] if start and lines else lines


def fail_text(path, gid) -> str | None:
    """hw1 W5: the log's last line that reads as a failure (`FAIL`, `--- FAIL`, `ERROR`, `make:
    ***`, an `AssertionError` or an `Error:` line), the gate's own lines aside, as a label is
    held and cut to `FAIL_MOST` bytes; None where there is none. A line that is not make's own
    is taken before make's, and make's only where there is no other (hw1 review 1, R3)."""
    skip = f"gate {gid}: "
    made = None
    for ln in reversed(log_lines(path)):
        t = ln.strip()
        if t and not t.startswith(skip) and FAIL_LINE.search(t):
            if not MAKE_FAIL.match(t):
                return _json_cut(_label(t, FAIL_MOST), FAIL_MOST) or None
            made = made or t
    return _json_cut(_label(made, FAIL_MOST), FAIL_MOST) or None if made else None


def _json_cut(text: str, most: int) -> str:
    """`text` cut on a character so that its JSON form, the hook's output, adds at most `most`
    bytes: a character JSON escapes counts as its escape (hw1 W5)."""
    out, n = [], 0
    for c in text:
        n += len(json.dumps(c)) - 2
        if n > most:
            break
        out.append(c)
    return "".join(out).rstrip()


MAKES = ("make", "gmake")
SHELLS = ("sh", "bash", "zsh", "dash", "ksh")
MAKE_VALUE = frozenset("CEfIoW")         # make's short options whose value follows
MAKE_NUMBER = frozenset("jl")            # and those whose value, a number, may follow
MAKE_LONG = frozenset(("--directory", "--eval", "--file", "--makefile", "--include-dir",
                       "--old-file", "--assume-old", "--what-if", "--new-file", "--assume-new"))
MAKE_LONG_NUMBER = frozenset(("--jobs", "--load-average", "--max-load"))
_ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
# A make variable's assignment on its command line, in each of GNU make's spellings: `V=x`,
# `V:=x`, `V::=x`, `V:::=x`, `V+=x`, `V?=x`, `V!=x` (nw2 brief 4, R1).
_MAKE_ASSIGN = re.compile(r"[A-Za-z0-9_.-]+(:{1,3}|[+?!])?=")
_NUMBER = re.compile(r"\d+(\.\d+)?$")
_PREFIXES = ("env", "exec", "command", "nohup", "time")


def _make_target(words: list[str]) -> str:
    """make's own target among the words after `make`: the first that is no option, no
    option's value (`-E` and `--eval`'s too) and no variable's assignment in any of make's
    spellings (nw2 brief 2, R3; brief 4, R1); '' with none."""
    i = 0
    while i < len(words):
        w = words[i]
        i += 1
        if w == "--":
            rest = [x for x in words[i:] if not _MAKE_ASSIGN.match(x)]
            return rest[0] if rest else ""
        if w.startswith("--"):
            if w in MAKE_LONG:
                i += 1
            elif w in MAKE_LONG_NUMBER and i < len(words) and _NUMBER.match(words[i]):
                i += 1
            continue
        if w.startswith("-") and len(w) > 1:
            for k, c in enumerate(w[1:], 1):
                if c in MAKE_VALUE or c in MAKE_NUMBER:
                    if k == len(w) - 1 and i < len(words) and (
                            c in MAKE_VALUE or _NUMBER.match(words[i])):
                        i += 1                         # the value is the next word
                    break                              # else the rest of this word is it
            continue
        if not _MAKE_ASSIGN.match(w):
            return w
    return ""


def _simple_commands(argv: list[str]) -> list[list[str]] | None:
    """The argv, or a shell's `-c` string cut at its operators into its simple commands, each
    without its redirections, as the package's one shell reader reads them (`shellreader`'s
    `_commands`; nw2 brief 3, R1); None where that reader cannot read the string (R2).
    Imported here, not at the top: no module of the hooks' path pays for it (R2)."""
    if not (len(argv) >= 3 and os.path.basename(argv[0]) in SHELLS
            and re.fullmatch(r"-[a-z]*c", argv[1])):
        return [argv]
    try:
        from .shellreader import _commands
        return [words for words, outs in _commands(argv[2]) if outs is not None]
    except Exception:                                  # a queued job still gets its entry
        return None


def command_kind(command) -> str:
    """design/31 item 1: an estimate's command. A landing's job is `gate land`, and so is a
    train's (sq2a R11). A command
    word `make` (the argv's first, or a shell `-c` string's, after `;`, `&&`, `|` and the
    like) gives `make <target>`, make's own target, with no option's value taken for it
    (brief 2, R3), or `make` with none: a `/bin/sh -c 'make check > log'`, `make -C repo
    check` and `make check` are one. Else the argv, its words joined by one space."""
    if not isinstance(command, list):
        return ""
    argv = [str(c) for c in command]
    if any(tuple(argv[i:i + 3]) == LAND_JOB for i in range(len(argv) - 2)) \
            or train_branches(command) is not None:
        return "gate land"
    if any(tuple(argv[i:i + 4]) == CHECK_JOB for i in range(len(argv) - 3)):
        return "make check"         # nw5 R3: it is that run, and shares its estimate
    if publish_check(command) is not None:
        return "make check"         # pp1 R2: publish's check is that run too
    for words in _simple_commands(argv) or ():
        while words and (_ASSIGN.match(words[0]) or words[0] in _PREFIXES):
            words = words[1:]
        if words and os.path.basename(words[0]) in MAKES:
            target = _make_target(words[1:])
            return f"make {target}" if target else "make"
    return " ".join(" ".join(argv).split())


def last_line(path, gid: str, prefix: str = "") -> str | None:
    """A job log's last non-empty line that is not the gate's own (`gate <gid>: ...`, which
    `_start`, `_close` and `_finish` write) and starts with `prefix`, read from its last
    64 KiB; None when there is none or the log is unreadable (packet FW4c, R3; `gate land`
    passes `land <name>: `, since a child of the check may write after the land line, F1)."""
    skip = f"gate {gid}: "
    try:
        with open(path, "rb") as fh:
            fh.seek(max(0, os.path.getsize(path) - 65536))
            lines = [ln.strip() for ln in fh.read().decode(errors="replace").splitlines()]
    except (OSError, ValueError, TypeError):
        return None
    lines = [ln for ln in lines if ln and not ln.startswith(skip) and ln.startswith(prefix)]
    return lines[-1] if lines else None


def strict_code(result) -> int:
    """`wait --strict`'s exit (packet FW2, R1): the result's `exit` when it is an int from 0
    to 255 and no bool, else 1."""
    x = result.get("exit") if isinstance(result, dict) else None
    return x if isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= 255 else 1


def _result_names(root, strict: bool = False) -> list[str]:
    """The entry dirs under the gate, newest first by counter."""
    return sorted((n for n in _listdir(gate_dir(root), strict) if ID.match(n)),
                  key=_counter, reverse=True)


def _greens(root, command=None, form=None) -> dict:
    """{key: [seconds]}: each key's newest greens, at most `EST_GREENS`, from at most
    `EST_SCAN` results newest first. A green has `exit` 0, a null `cut`, a finite number of
    `seconds` (`_seconds`) and a string `key`; a result older than FW2 has no key and is not
    counted.
    With `command`, only the greens of its `command_kind` (nw2 R7); with `form`, a predicate
    of a result's command, only the greens it accepts (`_check_form`)."""
    kind = None if command is None else command_kind(command)
    out: dict = {}
    read = 0
    for n in _result_names(root):
        if read >= EST_SCAN:
            break
        r = _load(result_path(root, n))
        if r is None:
            continue
        read += 1
        x, sec, k = r.get("exit"), _seconds(r.get("seconds")), r.get("key")
        if (x == 0 and not isinstance(x, bool) and r.get("cut") is None
                and sec is not None and isinstance(k, str) and k
                and (kind is None or command_kind(r.get("command")) == kind)
                and (form is None or form(r.get("command")))):
            got = out.setdefault(k, [])
            if len(got) < EST_GREENS:
                got.append(sec)
    return out


def _seconds(sec) -> float | None:
    """A result's `seconds` as a finite float; None for a bool, a non-number, a whole number
    `float()` refuses (too large) or a value that is not finite (row p1b-check-guards R7: no
    stored result makes `gate run --check` raise or lengthens a wall)."""
    if not isinstance(sec, (int, float)) or isinstance(sec, bool):
        return None
    try:
        sec = float(sec)
    except (OverflowError, ValueError):
        return None
    return sec if math.isfinite(sec) else None


def key_estimates(root, command=None, form=None) -> dict:
    """{key: (seconds, greens)} (packet FW2, R4): the median of a key's last `EST_LEAST` to
    `EST_GREENS` greens and how many it used; a key with fewer than `EST_LEAST` has none.
    The one source of an estimate: `estimates`, `entry_estimates` and `run`'s line read it."""
    return {k: (statistics.median(v), len(v)) for k, v in _greens(root, command, form).items()
            if len(v) >= EST_LEAST}


def _check_form(command) -> bool:
    """Whether a command is a --check job's own (`check_worktree`), the only
    greens the wall's median takes: a component's `make -C <x> check` and a hand `make check`
    share its command kind but not its length."""
    return check_worktree(command) is not None


def estimates(root) -> dict:
    """{key: seconds}: `key_estimates` without the count."""
    return {k: s for k, (s, _) in key_estimates(root).items()}


def entry_estimates(root) -> dict:
    """{entry id: seconds}: the queued and running entries whose key has an estimate, of
    the entry's own command kind (nw2 R7)."""
    out, by = {}, {}
    for e in entries(root):
        kind = command_kind(e.get("command"))
        if kind not in by:
            by[kind] = {k: s for k, (s, _) in key_estimates(root, e.get("command")).items()}
        if entry_key(e) in by[kind]:
            out[e["id"]] = by[kind][entry_key(e)]
    return out


def est_text(s) -> str:
    return f"{s / 60:.1f}"


def check_wall(root, command, key: str, cfg: dict, load=None, cores=None) -> tuple[int, str]:
    """p1b change 3: (seconds, why) of a --check job's default wall: see CHECK_WALL_FACTOR.
    The median is of greens of the --check job's own command form alone; a command
    of another form gets the configured wall."""
    if not _check_form(command):
        return cfg.get("wall", WALL), "not a --check job: the configured wall"
    got = key_estimates(root, form=_check_form).get(key)
    if got is None:                      # R8: a configured wall below WALL never lowers a check
        return max(WALL, cfg.get("wall", WALL)), "no estimate: the configured wall, at least WALL"
    factor = cfg.get("check_wall_factor", CHECK_WALL_FACTOR)
    floor = max(CHECK_WALL_FLOOR, cfg.get("check_wall_floor", CHECK_WALL_FLOOR),
                cfg.get("wall", WALL))                    # P9: never below a full check's own
    ceiling = cfg.get("check_wall_ceiling", CHECK_WALL_CEILING)
    unread = ""
    if load is None:
        try:
            load = _load_avg()
        except OSError:                  # no load read is load 0
            load, unread = 0.0, " (unread)"
    cores = (os.cpu_count() or 1) if cores is None else cores
    raw = factor * got[0] * (1 + max(0.0, load) / max(1, cores))
    raw = round(raw) if math.isfinite(raw) and raw < ceiling else ceiling   # N3: no overflow
    wall = int(max(floor, min(ceiling, raw)))        # enqueue takes an int alone
    return wall, (f"{factor} x the median of {got[1]} greens, {est_text(got[0])} min, at load "
                  f"{load:.1f}{unread} on {cores} cores, between {floor} and {ceiling} s")


def reached_text(result: dict) -> str | None:
    """p1b change 3: a wall cut's last `check-affected: run i/n <name>` line in its log, read
    backwards a MiB at a time; None for any other result, or with no such line."""
    if result.get("cut") != CUT_WALL or not isinstance(result.get("log"), str):
        return None
    mark = b"\n" + REACHED.encode()
    try:
        with open(result["log"], "rb") as fh:
            end = fh.seek(0, os.SEEK_END)
            tail = b""
            while end > 0:
                start = max(0, end - REACHED_CHUNK)
                fh.seek(start)
                buf = fh.read(end - start) + tail
                # a line starts after a newline, or at the log's start alone (R9 b)
                hay = (b"\n" if start == 0 else b"") + buf
                at = hay.rfind(mark)
                if at >= 0:
                    line = hay[at + 1:].split(b"\n", 1)[0]
                    return line.decode(errors="replace").strip()[:120]
                # carry the line this chunk cut, up to REACHED_LINE bytes, so a line that
                # starts in the next chunk read is whole (R9 b)
                nl = buf.find(b"\n")
                tail, end = buf[:nl if 0 <= nl < REACHED_LINE else REACHED_LINE], start
    except OSError:
        return None
    return None


def followed(root, gid: str) -> str:
    """hw5 F3: the id a wait on `gid` waits on: its rerun's, where `gid`'s result is a load
    flake whose rerun is queued or done; else `gid`."""
    r = _load(result_path(root, gid))
    nxt = r.get("rerun") if isinstance(r, dict) and r.get("flake") == FLAKE else None
    if isinstance(nxt, str) and ID.match(nxt) and nxt != gid and (
            (_queue(root) / f"{nxt}.json").exists() or result_path(root, nxt).exists()):
        return nxt
    return gid


def wait(root, gid: str, poll=None, timeout=None, sleep=None, clock=None, spawn=None,
         alive=_alive, follow: bool = False, observe: bool = False) -> tuple[int, dict | None]:
    """(0, result) once result.json is there; (2, None) for an id neither queued nor
    done; (1, None) past `timeout` seconds. Unless observing, spawns `serve` at the first poll, and again
    only when runner.json names no live pid. `follow` (hw5 F3, `gate wait`): a load flake's
    wait is its rerun's, and the flake's own result once its rerun is taken out. With no `poll`
    it sleeps `WAIT_FIRST` after the first look, then `WAIT_GROWTH` times longer each time, at
    most `WAIT_POLL`, and spawns again only `WAIT_POLL` or more after its last spawn, since a
    runner still writing its name is not yet a live pid; a given `poll` is a fixed interval."""
    sleep, clock = sleep or time.sleep, clock or time.monotonic
    if not isinstance(gid, str) or not ID.match(gid):
        return 2, None
    t0, spawned, nap = clock(), None, WAIT_FIRST if poll is None else poll
    while True:
        cur = followed(root, gid) if follow else gid
        r = _load(result_path(root, cur))
        if r is not None:
            return 0, resolved(root, r)                 # build 2, S2
        if not (_queue(root) / f"{cur}.json").exists():
            r = _load(result_path(root, cur))           # written between the two reads
            if r is None and cur != gid:                # the rerun taken out: the flake's
                r = _load(result_path(root, gid))
            return (0, resolved(root, r)) if r is not None else (2, None)
        if not observe and (spawned is None or not alive((runner_info(root) or {}).get("pid"))):
            now = clock()
            if spawned is None or poll is not None or now - spawned >= WAIT_POLL:
                spawned = now
                (spawn or spawn_serve)(root)
        left = None if timeout is None else timeout - (clock() - t0)
        if left is not None and left <= 0:
            return 1, None
        sleep(nap if left is None else min(nap, left))
        if poll is None:
            nap = min(nap * WAIT_GROWTH, WAIT_POLL)


def drop(root, gid: str, fx: Fx | None = None, alive=_alive) -> tuple[int, str]:
    """hw5 F4, `gate drop <id>`: (0, the result's line) where a queued entry was taken out,
    its result written with exit 130 and `dropped`, or where `gid` already has a result;
    (1, `running <id>: not dropped`) for a running one, untouched; (2, why) for an id the
    queue does not know. Build 2, S7: the drop's mark (`drop_path`) is made and flocked
    before the runner's file is read, and the runner reads the mark after it names its start
    (`_start`), so one of the two sees the other; the entry is never moved, so a waiter reads
    it as open, and a drop that dies leaves its mark unflocked, which the runner's next pass
    sweeps (`_sweep_drops`). S5: a queued rerun is taken out as the 30-minute bound takes it
    (`_not_rerun`), the first's line sent and printed; a drop of a flake whose rerun is
    queued drops that rerun."""
    fx = fx or Fx()
    if not isinstance(gid, str) or not ID.match(gid):
        return 2, f"gate drop: no gate {str(gid)[:40]!r} under {gate_dir(root)}"
    path = _queue(root) / f"{gid}.json"
    r = _load(result_path(root, gid))
    if r is not None:
        nxt = r.get("rerun") if r.get("flake") == FLAKE else None
        if isinstance(nxt, str) and ID.match(nxt) and nxt != gid \
                and (_queue(root) / f"{nxt}.json").exists() \
                and not result_path(root, nxt).exists():
            return drop(root, nxt, fx, alive)               # S5: the flake's queued rerun
        return 0, wait_line(resolved(root, r))               # build 2, S2
    if not path.exists():
        r = _load(result_path(root, gid))                   # it ended between the two reads
        return (0, wait_line(resolved(root, r))) if r is not None \
            else (2, f"gate drop: no gate {gid} under {gate_dir(root)}")
    fh = _hand(root, gid)
    try:
        if gid in _running_ids(root, alive):
            _unlink(drop_path(root, gid))
            return 1, f"running {gid}: not dropped"
        e, r = _load(path), _load(result_path(root, gid))
        if r is not None or e is None:                      # it ended in between
            r = r or _load(result_path(root, gid))
            if r is None or (entry_dir(root, gid) / STORE_ENDED).exists():
                _unlink(drop_path(root, gid))
            # else a drop this one waited on died before it told: the sweep tells it (R24)
            return (0, wait_line(resolved(root, r))) if r is not None \
                else (2, f"gate drop: no gate {gid} under {gate_dir(root)}")
        cfg = _config(fx.env, fx.log)
        if isinstance(e.get("rerun_of"), str) and ID.match(e["rerun_of"]):
            _not_rerun(root, fx, cfg, e)                    # S5: as the 30-minute bound
            out = wait_line(resolved(root, _load(result_path(root, gid))))
        else:
            e.update({"id": gid, "dropped": True})
            now = fx.now()
            out = wait_line(_finish(root, fx, cfg, e, CALLER_EXIT, now, now, CUT_CALLER,
                                    note="dropped by gate drop; not run"))
        _unlink(drop_path(root, gid))
        return 0, out
    finally:
        fh.close()


def show(root, gid: str) -> dict | None:
    """gs1-gate-env, G4, `gate show <id>`: a queued or running entry's keys but `env`, then
    `env_names`, `withheld`, and `head`, read now in its folder; a done job's result; None for
    an id the gate does not know. No value of an environment is in it. A read."""
    if not isinstance(gid, str) or not ID.match(gid):
        return None
    r = _load(result_path(root, gid))
    e = None if r is not None else _load(_queue(root) / f"{gid}.json")
    if e is None:
        r = r or _load(result_path(root, gid))              # it ended between the two reads
        if r is None:
            return None
        return {**{k: v for k, v in r.items() if k != "env"}, **_check_times(root, gid, r)}
    env, repo = e.get("env"), e.get("repo")
    return {**{k: v for k, v in e.items() if k not in ("env", "withheld")},
            "env_names": sorted(env) if isinstance(env, dict) else [],
            "withheld": _withheld_names(e),
            "head": _head(repo) if isinstance(repo, str) and os.path.isabs(repo) else None}


def _check_times(root, gid: str, result: dict) -> dict:
    """Row 236: a done check's `component_seconds`, the longest first, and `not_reached`, from
    its record beside the result; {} for a cut run, no record, an older one, or one not of
    that form."""
    from . import land
    rec = _load(entry_dir(root, gid) / land.CHECK_FILE)
    if result.get("cut") is not None or not isinstance(rec, dict) or rec.get("cut") is not None:
        return {}
    times, left = rec.get("component_seconds"), rec.get("not_reached")
    if not isinstance(times, list) or not isinstance(left, list) or not all(
            isinstance(t, dict) and isinstance(t.get("name"), str)
            and isinstance(t.get("seconds"), (int, float)) for t in times):
        return {}
    return {"component_seconds": sorted(times, key=lambda t: -t["seconds"]),
            "not_reached": [n for n in left if isinstance(n, str)]}


def _wait_text(why) -> str | None:
    if why is None:
        return None
    kind = why[0]
    if kind == "load":
        x = "?" if why[1] is None else f"{round(why[1], 1):g}"
        return f"load {x} over {round(why[2], 1):g}"
    if kind == "running":
        return f"running {why[1]} of {why[2]}"
    if kind == "settle":
        return f"settle {round(why[1])} s"
    if kind == "alone":                                     # hw5 F3
        return f"a rerun, alone: {why[1]} running"
    return f"{kind} {why[1]}"


def _ended_entry(root, gid: str) -> dict:
    """The entry of a running job that the queue holds no more, as its result tells it: its
    folder, key and command, so that what waits on its repository says so while the runner
    writes the store's row (s2-gate-import-drift R19). Its locks and `top` are in no result."""
    res = _load(result_path(root, gid)) or {}
    kept = ("repo", "key", "command") if res.get("id") == gid else ()
    return {"id": gid, **{k: res[k] for k in kept if k in res}}


def status(root, now, alive=_alive, fx: Fx | None = None, repo: str | None = None,
           strict: bool = False, largest=None) -> dict:
    """{running, queued, done, runner}: the entries running, a list; the rest in order, each
    with its key and its wait; the last five results newest first; the live runner or None.
    The wait is the runner's own rule, from `_holds` and `_over`; the load is read only for
    an entry nothing else holds, and only with one running. A `done` item holds `DONE_KEYS`,
    each as the result holds it: `load`, `beside` and `dirty` are null for a result written
    before them (packet gl1, R4); then `head`, the full sha or null, and `land`, a landing's
    branch or null (packet rw3, R6). With `repo` (packet rw3, R2 to R4) the dict opens with
    `repo`, the folder as `repo_path` resolves it, and each list holds the folder's alone:
    an entry or result whose `repo` resolves to it, or a landing's result of the branch the
    folder has checked out on the folder's key; `done` holds every result `KEEP` keeps.
    A `running` or `queued` item ends with the entry's `caller` and `queued`, null where the
    entry holds none (packet su4, R1). hw6 B4: an entry the budget or a guard holds says what
    and since when, from the runner's holds.json. B6: with `strict`, a gate that cannot be
    read raises GateError and never reads as empty. Fix 1, F1 and F4: `largest`, the reader's
    own call of a folder to its volume's largest consumer, names it after a disk hold, once a
    folder."""
    fx = fx or Fx()
    r = runner_info(root, strict)
    live = r if r and alive(r.get("pid")) else None
    run = [gid for gid, _ in _pairs(r)] if live else []
    es = entries(root, strict)
    if not strict:                                      # strict counts keep it, as main's rule
        es = [e for e in es if not is_closed(root, e)]
    names = _result_names(root, strict)
    held = _load(gate_dir(root) / HOLDS) or {}
    byid = {e["id"]: e for e in es}
    running = []
    for gid in run:
        e = byid.get(gid, {})
        at = _started_at(root, gid)
        running.append({"id": gid, "repo": e.get("repo"), "label": e.get("label") or "",
                        "since": at, "seconds": (now - at) if at else None,
                        "caller": e.get("caller"), "queued": e.get("queued")})
    want = repo_path(repo) if repo is not None else None
    seen: dict = {}

    def mine(r) -> bool:
        if want is None:
            return True
        if not isinstance(r, str):
            return False
        if r not in seen:
            seen[r] = repo_path(r) == want
        return seen[r]
    waiting = pick_order([e for e in es if e["id"] not in run], now)     # hw5 F1
    queued, memo, last, cfg, big = [], {}, None, None, {}
    them = [byid.get(g) or _ended_entry(root, g) for g in run]
    for i, (e, why) in enumerate(_holds(waiting, them), 1):
        if why is None and running:
            if last is None:
                last = max((x["since"] for x in running if x["since"]), default=0)
                cfg = _config(fx.env)
            why = _bar(cfg, fx, e, them, last, now, memo)
        wait = _wait_text(why)
        counters = {}
        h = held.get(e["id"]) if why is None else None
        if isinstance(h, dict) and isinstance(h.get("what"), str):        # hw6 B4
            wait = h["what"]
            if h.get("disk") is True and largest is not None:
                folder = e.get("repo")
                if folder not in big:
                    try:
                        big[folder] = largest(folder)
                    except Exception:                   # noqa: BLE001 (the line goes on)
                        big[folder] = None
                wait += f"; {big[folder]}" if big[folder] else ""
            wait += f" since {_hm(h['since'])}" if _number(h.get("since")) else ""
            wait += _held_text(h, "; ")                          # sq1 I2
            counters = {k: h[k] for k in LOAD_KEYS if _number(h.get(k))}
        queued.append({"id": e["id"], "repo": e.get("repo"), "position": i, "lock": _locked(e),
                       "label": e.get("label") or "", "key": entry_key(e),
                       "wait": wait, "caller": e.get("caller"),
                       "queued": e.get("queued"), **counters})
    done, tree = [], {}

    def landed(res: dict, branch) -> bool:
        if branch is None:
            return False
        if "branch" not in tree:      # one git read a call, and only for a landing
            tree["branch"] = _branch(want)
            tree["key"] = repo_key(want) if tree["branch"] else None
        return branch == tree["branch"] and res.get("key") == tree["key"]
    for n in names:
        res = _load(result_path(root, n))
        if res is None or res.get("id") != n or type(res.get("exit")) is not int \
                or not 0 <= res["exit"] <= 255:
            continue
        item = {**{k: res.get(k) for k in DONE_KEYS}, "head": _clean_head(res.get("head")),
                "land": land_branch(res.get("command"))}
        item.update({k: res[k] for k in LOAD_KEYS if _number(res.get(k))})     # sq1 I2
        if want is None:
            done.append(item)
            if len(done) == DONE_SHOWN:
                break
            continue
        ended = res.get("ended")
        if isinstance(ended, (int, float)) and now - ended > KEEP:      # `_prune`'s rule
            continue
        if mine(res.get("repo")) or landed(res, item["land"]):
            done.append(item)
    # _finish publishes a result before removing its entry and refreshing runner.json.
    # Show it once, after calculating waits. Strict machine counts keep both active lists.
    if not strict:
        finished = {x["id"] for x in done}
        running = [x for x in running if x["id"] not in finished]
        queued = [x for x in queued if x["id"] not in finished]
    runner = {"pid": live.get("pid"), "since": live.get("since")} if live else None
    st = {"running": running, "queued": queued, "done": done, "runner": runner}
    if want is None:
        return st
    return {"repo": want, "running": [x for x in running if mine(x.get("repo"))],
            "queued": [x for x in queued if mine(x.get("repo"))], "done": done,
            "runner": runner}


def _repo_done_line(x: dict) -> str:
    """A result's line under `status --repo` (packet rw3, R5)."""
    s = x.get("seconds")
    m = est_text(s) if isinstance(s, (int, float)) and not isinstance(s, bool) else "?"
    line = f"done {x['id']} {x['repo']} exit {x['exit']} {m} min"
    if x.get("head"):
        line += f" head {x['head'][:7]}"
    d = x.get("dirty")
    start = d.get("start") if isinstance(d, dict) else None
    if isinstance(start, (int, float)) and not isinstance(start, bool) and start > 0:
        line += f" dirty {start}"
    if x.get("land"):
        line += f" land {x['land']}"
    return line + _held_text(x, " ")


def _held_text(x: dict, sep: str) -> str:
    """sq1 I2: `held <n> s for load <x>` after `sep`, where `x` holds both of HOLD_KEYS."""
    if not all(_number(x.get(k)) for k in HOLD_KEYS):
        return ""
    return f"{sep}held {round(x['load_held'])} s for load {x['load_most']:.2f}"


def exit_word(x: dict) -> str:
    """Packet ux10 R3: a result's exit as a word: `dropped` (marked so, or its caller's cut),
    `cut` (any other cut), `green` (0), else `red <code>`."""
    if x.get("dropped") is True or x.get("cut") == CUT_CALLER:
        return "dropped"
    if x.get("cut"):
        return "cut"
    code = x.get("exit")
    ok = isinstance(code, int) and not isinstance(code, bool)
    return "green" if ok and code == 0 else f"red {code if ok else '?'}"


def _base(repo) -> str:
    """Packet ux10 R3: a job's folder by its base name; `?` for none."""
    return (os.path.basename(repo.rstrip("/")) or repo) if isinstance(repo, str) and repo else "?"


def status_lines(st: dict, est: dict | None = None, now=None, root=None) -> list[str]:
    """The status as lines (packet ux10 R3): each job's state in words, its folder's base name,
    its label, its age at `now` (the clock's by default), then `; id <id>`; a running or queued
    entry whose id is in `est` adds `; est <m.m> min` (packet FW2, R5) before the id; a result
    reads as `exit_word`, its label, end and mark read from its file under `root` where given.
    A status with `repo` (packet rw3, R5) writes each result by `_repo_done_line`, the first
    `REPO_SHOWN` and then a `MORE_REPO` line, its path quoted for a shell (packet su4, R5), or
    `none for <repo>` when no line names the folder."""
    from . import mod
    est = est or {}
    now = time.time() if now is None else now

    def tail(gid):
        return f"; est {est_text(est[gid])} min" if gid in est else ""

    def ago(ts) -> str | None:
        return mod._ago(max(0.0, now - ts)) if _number(ts) else None

    def who(x, label) -> str:
        return " ".join(t for t in (_base(x.get("repo")), _label(label)) if t)
    out = []
    for x in st.get("running") or []:
        a = ago(x.get("since"))
        out.append(f"running {who(x, x.get('label'))}" + (f", for {a}" if a else "")
                   + tail(x["id"]) + f"; id {x['id']}")
    for x in st.get("queued") or []:
        wait = f", waits on {x['wait']}" if x.get("wait") else ""
        a = ago(x.get("queued"))
        out.append(f"queued {who(x, x.get('label'))}, position {x['position']}{wait}"
                   + (f", for {a}" if a else "") + tail(x["id"]) + f"; id {x['id']}")
    if "repo" in st:
        done = st.get("done") or []
        out.extend(_repo_done_line(x) for x in done[:REPO_SHOWN])
        if len(done) > REPO_SHOWN:
            out.append(MORE_REPO.format(n=len(done) - REPO_SHOWN, path=shlex.quote(st["repo"])))
        if not out:
            out.append(f"none for {st['repo']}")
    else:
        for x in st.get("done") or []:
            res = (_load(result_path(root, x["id"])) if root is not None and ID.match(
                str(x.get("id"))) else None) or {}
            a = ago(res.get("ended"))
            out.append(f"{exit_word({**x, 'dropped': res.get('dropped')})} "
                       f"{who(x, res.get('label'))}, took {_minutes(x['seconds'])} min"
                       + (f", {a} ago" if a else "") + _held_text(x, ", ") + f"; id {x['id']}")
    rn = st.get("runner")
    out.append(f"runner: pid {rn['pid']} since {_hm(rn['since'])}" if rn else "runner: none")
    return out


def render_status(st: dict, est: dict | None = None, now=None, root=None,
                  term_inst=None) -> list[str]:
    """Render gate status lines: machine-pinned plain lines off-TTY, agentik_term Screen
    table/empty_section on TTY."""
    if term_inst is None or term_inst.mode(err=False).surface != term.SURFACE_SCREEN:
        return status_lines(st, est, now=now, root=root)
    from . import mod
    est = est or {}
    now = time.time() if now is None else now
    m = term_inst.mode(err=False)
    env = dict(term_inst.out.env)
    env["COLUMNS"] = str(term_inst.out.width())
    buf = io.StringIO()
    t = term.Term(
        no_color=not m.color,
        env=env,
        out=buf,
        err=io.StringIO(),
        plain=False,
        force_color=m.color,
        ascii_mode=m.ascii,
        tier=m.effective_tier(),
    )
    t.out.tty = True
    t.out.mode = m
    t.out.colour = m.color
    t.out.ascii = m.ascii

    def ago(ts) -> str | None:
        return mod._ago(max(0.0, now - ts)) if _number(ts) else None

    rows = []
    for x in st.get("running") or []:
        a = ago(x.get("since"))
        det = [f"for {a}"] if a else []
        if x["id"] in est:
            det.append(f"est {est_text(est[x['id']])} min")
        rows.append(("transition", [("running", "name"), _base(x.get("repo")),
                                    _label(x.get("label")), ", ".join(det), (x["id"], "path")],
                     None))
    for x in st.get("queued") or []:
        det = [f"pos {x['position']}"]
        if x.get("wait"):
            det.append(str(x["wait"]).replace("; ", ", "))
        a = ago(x.get("queued"))
        if a:
            det.append(f"for {a}")
        if x["id"] in est:
            det.append(f"est {est_text(est[x['id']])} min")
        rows.append(("note", [("queued", "name"), _base(x.get("repo")),
                              _label(x.get("label")), ", ".join(det), (x["id"], "path")], None))
    done = st.get("done") or []
    shown_done = done[:REPO_SHOWN] if "repo" in st else done
    for x in shown_done:
        res = (_load(result_path(root, x["id"])) if root is not None and ID.match(
            str(x.get("id"))) else None) or {}
        ew = exit_word({**x, "dropped": res.get("dropped")})
        st_name = "ok" if ew == "green" else "warn" if ew in ("dropped", "cut") else "fail"
        a = ago(res.get("ended"))
        det = [f"took {_minutes(x.get('seconds'))} min"]
        if a:
            det.append(f"{a} ago")
        held = _held_text(x, "")
        if held:
            det.append(held)
        rows.append((st_name, [(ew, "name"), _base(x.get("repo")),
                               _label(res.get("label")), ", ".join(det), (x["id"], "path")], None))
    if not rows:
        note = f"none for {st['repo']}" if "repo" in st else "no running, queued, or recent jobs"
        t.empty_section("gate", count_note=note)
    else:
        t.table(rows, indent=0)
    if "repo" in st and len(done) > REPO_SHOWN:
        t.out.write(MORE_REPO.format(n=len(done) - REPO_SHOWN, path=shlex.quote(st["repo"])))
    rn = st.get("runner")
    t.out.write(f"runner: pid {rn['pid']} since {_hm(rn['since'])}" if rn else "runner: none")
    return buf.getvalue().splitlines()


# ---- the caller's inbox and ntfy ---------------------------------------------

def inbox_write(root, sid: str, result: dict) -> Path | None:
    """`<state>/sessions/<sid>/inbox/<id>.json` {at, kind, id, repo, exit, seconds, log}; a
    chain's result (nw2 R1) to `<state>/respawn/<chain>/inbox/<id>.json`, whatever `sid`,
    with `chain`, `head`, `dirty` and `label` after those."""
    if not ID.match(str(result.get("id"))):
        return None
    chain = result.get("chain")
    if "chain" in result and not chain_address(chain):
        return None
    if "chain" not in result and (not isinstance(sid, str) or not _SID.match(sid)):
        return None
    d = chain_inbox(root, chain) if "chain" in result else _inbox(root, sid)
    _mkdir(d)
    body = {"at": result.get("ended"), "kind": "gate", "id": result["id"],
            "repo": result.get("repo"), "exit": result.get("exit"),
            "seconds": result.get("seconds"), "log": result.get("log")}
    if "chain" in result:
        body.update({"chain": chain, "head": _clean_head(result.get("head")),
                     "dirty": _start_dirt(result.get("dirty")),
                     "label": _label(result.get("label"))})
    body.update({k: result[k] for k in ("flake", "rerun_of", "dropped") if k in result})  # F5
    path = d / f"{result['id']}.json"
    _write_private(path, json.dumps(body) + "\n")
    return path


def _waiting(d: Path) -> list[Path]:
    try:
        return sorted((p for p in d.iterdir() if p.suffix == ".json" and ID.match(p.stem)),
                      key=lambda p: _counter(p.stem))
    except OSError:
        return []


def _shown(root, sid: str) -> set:
    got = _load(Path(root) / "sessions" / sid / SHOWN) or {}
    ids = got.get("ids") if isinstance(got, dict) else None
    return {i for i in ids if isinstance(i, str)} if isinstance(ids, list) else set()


def _set_aside(d: Path, now: float) -> tuple[int, set]:
    """nw2 R2: the chain's lines older than `OLD_LINE` (by `at`, else the file's mtime)
    renamed into `inbox/old/`; how many, and the ids of those a failed set-aside left where
    they are (brief 2, R9: `old` not made, a rename refused), which stop no take."""
    n, stuck = 0, set()
    for p in _waiting(d):
        at = (_load(p) or {}).get("at")
        if not isinstance(at, (int, float)) or isinstance(at, bool):
            try:
                at = p.stat().st_mtime
            except OSError:
                continue
        if at < now - OLD_LINE:
            try:
                _mkdir(d / "old")
                os.rename(p, d / "old" / p.name)
                n += 1
            except OSError:
                stuck.add(p.stem)
    return n, stuck


def inbox_take(root, sid: str, limit=TAKE, fits=None, chain: str | None = None,
               closed: bool = False, now=None) -> list[str]:
    """At most `limit` inbox files, oldest first, each taken by an atomic rename into
    `inbox/read/` and read as its wait line, then `<n> more: ...` when any remain. `fits`
    (the text so far) stops the take where the hook's output would pass its ceiling.
    `chain` (nw2 R2, `chain_taker`'s): the chain's inbox after the session's own, by the
    same rename under the same bounds; its lines older than `OLD_LINE` set aside first and
    counted in one line, a line whose set-aside fails left where it is. `closed`
    (`sitting_closed`): each chain line is shown once, after CLOSED_WORDS, remembered in
    `sessions/<sid>/gate-shown.json`, and left where it is, a corrupt one too.
    A failure before any rename is no gate lines, and the files wait for the next hook;
    after one, every line already taken is returned (brief 2, R1). A shown record that
    cannot be written is not one: its lines are shown again at the next hook, never moved."""
    if not isinstance(sid, str) or not _SID.match(sid):
        return []
    d = _inbox(root, sid)
    cd = chain_inbox(root, chain) if chain else None
    now = time.time() if now is None else now
    fits = fits or (lambda text: True)
    lines: list[str] = []
    skip: set = set()                                  # the chain's ids this take passes by
    if cd is not None and not closed:
        old, skip = _set_aside(cd, now)
        if old:
            lines.append(f"gate: {old} {'line' if old == 1 else 'lines'} of this chain older "
                         f"than 24 hours set aside in {cd / 'old'}")
    shown = _shown(root, sid) if cd is not None and closed else set()
    skip |= shown

    def waiting() -> list[Path]:
        own = _waiting(d)
        if cd is None:
            return own
        theirs = [p for p in _waiting(cd) if p.stem not in skip]
        return sorted(own + theirs, key=lambda p: _counter(p.stem))
    files, took, moved = waiting(), 0, False
    newly = []
    try:
        for i, p in enumerate(files):
            if took >= limit:
                break
            home = p.parent
            keep = closed and cd is not None and home == cd
            body = _load(p)
            if body is None:                           # unreadable: set aside, unprinted
                if keep:                               # brief 2, R7: a closed sitting's stays
                    skip.add(p.stem)
                    continue
                try:
                    _mkdir(home / "read")
                    os.rename(p, home / "read" / p.name)
                except OSError:
                    pass
                continue
            left = len(files) - i - 1
            line = wait_line(body)
            if keep:
                line = f"{CLOSED_WORDS}: {line}"
            if not fits("\n".join(lines + [line] + ([MORE.format(n=left)] if left else []))):
                break
            if keep:
                newly.append(p.stem)
            else:
                try:
                    _mkdir(home / "read")
                    os.rename(p, home / "read" / p.name)
                except OSError:
                    continue                           # another hook took it first
                moved = True
            lines.append(line)
            took += 1
        skip |= set(newly)
        if newly:
            try:
                _write_private(Path(root) / "sessions" / sid / SHOWN,
                               json.dumps({"ids": sorted(shown | set(newly))}) + "\n")
            except OSError:
                pass                                   # R1: shown again next time, never moved
        rest = len(waiting())
        if rest and fits("\n".join(lines + [MORE.format(n=rest)])):
            lines.append(MORE.format(n=rest))
    except Exception:                                  # noqa: BLE001
        if not moved:
            raise
    return lines


def wait_chain(root, name: str, sid, poll=WAIT_POLL, timeout=None, sleep=None, clock=None,
               spawn=None, alive=_alive) -> tuple[int, int]:
    """design/31 item 12, `gate wait --chain`: (0, n) once the chain's inbox holds `n` lines
    not yet taken; (2, 0) at once with no open job of the chain and no line; (1, 0) past
    `timeout`. From the session's confirmed mark on, no line returns it: it sleeps until its
    timeout, or until the restart ends it. Spawns `serve` as `wait` does."""
    sleep, clock = sleep or time.sleep, clock or time.monotonic
    t0, first = clock(), True
    box = chain_inbox(root, name)
    while True:
        if not sitting_closed(root, sid):
            n = len(_waiting(box))
            if n:
                return 0, n
            if not open_jobs(root, name):
                n = len(_waiting(box))                 # written between the two reads
                return (0, n) if n else (2, 0)
        if first or not alive((runner_info(root) or {}).get("pid")):
            (spawn or spawn_serve)(root)
            first = False
        left = None if timeout is None else timeout - (clock() - t0)
        if left is not None and left <= 0:
            return 1, 0
        sleep(poll if left is None else min(poll, left))


NTFY_TOPIC = re.compile(r"[A-Za-z0-9_-]+")      # what the server takes as a topic


def notify(result: dict, cfg: dict, post=None) -> str | None:
    """POST the wait line to `ntfy_url/ntfy_topic` when both are set; the error as one
    line when it fails, else None. A topic outside the server's alphabet is refused, since
    quoted it would name another topic."""
    url, topic = (cfg or {}).get("ntfy_url"), (cfg or {}).get("ntfy_topic")
    if not (isinstance(url, str) and url and isinstance(topic, str) and topic):
        return None
    from .resolver import valid_ntfy_url
    if not valid_ntfy_url(url):
        return f"gate {result.get('id')}: invalid ntfy destination"
    if not NTFY_TOPIC.fullmatch(topic):
        return (f"gate {result.get('id')}: ntfy: nothing sent: gate.ntfy_topic holds more than "
                "letters, digits, _ and -; set the topic's name alone, with no query or path")
    try:
        target = url.rstrip("/") + "/" + topic
        (post or _default_post)(target, wait_line(result).encode(),
                                {"Title": f"gate {result.get('repo')}: exit {result.get('exit')}"},
                                5)
    except Exception as e:                              # noqa: BLE001
        # Both the target and transport exceptions may contain the private topic.
        return f"gate {result.get('id')}: ntfy failed ({type(e).__name__})"
    return None
