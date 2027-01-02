"""The launcher that restarts a RESPAWN sitting (respawn-r1 §3), as `agentik session run`
and `agentik session start` (packet rs2-start-launcher) use it.

The launcher is the owner's foreground job. Each start runs `claude --session-id <U>
<the owner's arguments>`, byte for byte the same every time except `--model`, which
follows the model the sitting ended on (its `meter.json`; OPEN-QUESTIONS 7, packet S34),
with the launcher's own environment minus `launch.scrub`'s list plus `CLAUDE_SESSION_CHAIN`. It restarts a
sitting only on a RESPAWN close the main thread confirmed, after the turn has ended
and stood `settle` seconds, under the cap, the floor and the stop files; it never
compacts, detaches or reads a transcript, and resumes only as `run --rejoin`'s one first
start (the last paragraph). Under `start`, each restart sends
`run.prompt` in place of the person's first prompt, and each start has the profile's names.
Where `run` left its own `run.prompt` out, the repo having no charter folder, each restart
looks again and sends it once the folder is there (row s2-run-restart-sends-prompt).

A sitting that closed on a confirmed RESPAWN and exits 0 by itself before the floor is
restarted too: the launcher waits out the rest of the floor in the grace, then judges the
checks again (the same row).

A gate job's result follows the chain (packet nw2-chain-inbox, design/31 items 9, 11 and 13):
before each start the launcher writes the sitting's id into the chain home's `sitting.json`,
which names the one session that takes the chain's inbox, and starts the gate's runner where
the queue holds an entry; `_ready` waits for nothing of the gate; the stop line says how many
lines the chain's inbox still holds.

The start is saved (packet rj1-start-saved, design/43 items 1, 2 and 10): with the lock held
and the guards resolved the launcher writes `launcher.json`, its own process, and `start.json`,
how it was started, in the chain's home, both the user's alone; its launch time goes into
`start.json`, `sitting.json` and the stop line. No verb prints a value of `start.json` but the
launcher's own words.

`run --rejoin` (packet rj2-rejoin, design/43 items 4 to 9) reads what was saved, takes the
chain's lock and makes one first start `claude --resume <the sitting's id>`, with no prompt,
under the saved profile, names and options; from the next restart on the chain runs as above.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from . import charter, gate, harness, hooks, ledger, meter, models, resolver, store
from . import state as statefile
from agentik_runner import launch
from agentik_runner import process
from agentik_runner.claude_args import (
    ALLOWED as ALLOWED, FORBIDDEN as FORBIDDEN, _BARE as _BARE, _COMPACT as _COMPACT,
    _EVERY as _EVERY, _LISTS as _LISTS, _LOOP as _LOOP, _MINUTES as _MINUTES, _PRINT as _PRINT,
    _scan as _scan, long_loop as long_loop, options as options, prints as prints,
    prompt_gap as prompt_gap,
)
from agentik_runner.process import (
    _lstart as _lstart, _status as _status, on_tty as on_tty, termios as termios,
)

DEFAULTS = {"cap": 40, "floor": 600, "settle": 60}
HOLD_MAX = "hold_max"                # nw6b H1: the held respawn's ceiling, run_guards' fourth key
LAUNCHER_GUARDS = "guards.json"      # nw6b H4: the launcher's resolved settle and hold_max
LAUNCHER = "launcher.json"           # rj1 A1: the launcher's process, `{pid, started}`
START = "start.json"                 # rj1 A1: how the chain was started (saved_start)
START_FORMAT = 1
UNSENT = "unsent_prompt"             # its key where `run` left run.prompt out: that prompt
REJOIN_STOPS = ("hangup", "terminated", "crash")    # rj2 A2: the stops a bare --rejoin takes
REJOIN_AGE = 86400                                  # and how old one may be
AT_ONCE = 10                         # rj2 A4: a resume that ends inside this is said
HELD = "held.json"                   # the chain home's word on a hold (S37 ruling 2)
# sd1-draft-hold D2: the mod's word on the prompt box, `{at, length, text}` in the session's
# folder; a draft with text written inside `draft_quiet` seconds holds the signal.
DRAFT = "draft.json"
DRAFT_QUIET = "draft_quiet"
DRAFT_QUIET_S = 120
DRAFT_HOLD = "draft"                 # held.json's reason while a draft holds (S37 ruling 2)
HELPERS = "helpers"                  # nw6 R3: held.json's reason while the helpers hold it
# u1 R1: a helper call open this long, and no helper stamp as recent, is stale: a rejected
# call fires no Post, so its file would hold the launcher forever. Bash's ceiling is 600 s.
STALE_CALL = 1200
# The fold of u1's round 1: a call's `at` is its opening only when it is a finite time not
# after now and not before this floor (2001-09-09): one before it is in another unit, or no
# stamp of the hooks', which write time.time(). Any other call file is aged from first sight.
AT_FLOOR = 1e9
_GUARD_SESSION = "respawn-chain"     # the id the guards resolve under; no overlay is read
# Packet R2: the reconciler's pass at a respawn close is cut at this many seconds, the
# launcher's own `kill_grace`, so a successor never waits on it longer.
RECONCILE_WAIT = 30
# R2's review fold, F1: while the pass runs, the launcher's stops are read this often, so a
# Ctrl-C, SIGTERM or STOP file ends the pass's process within a second.
RECONCILE_POLL = 0.2
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")    # C0, DEL and C1: never to the owner's tty


def nested_refusal(env) -> str | None:
    """Check the session markers independently of arguments and executable lookup."""
    if env.get(hooks.CHAIN_VAR):
        return (f"already inside a chain ({hooks.CHAIN_VAR} is set); "
                "run akt from a plain terminal")
    if env.get("CLAUDECODE"):
        return ("inside a Claude Code session (CLAUDECODE is set); "
                "run akt at a terminal")
    d = launch.depth(env)
    if d is None or d >= 1:
        return (f"inside a started session or relay child "
                f"({launch.DEPTH_VAR}={str(env.get(launch.DEPTH_VAR))[:20]!r}); "
                "run akt from a plain terminal")
    return None


def refusal(args, env, where=True) -> str | None:
    """The first of §3.1's refusals that `args` (claude's arguments) and `env` meet, as
    one line; None when the chain may start. The TTY, the chain's name and its lock are
    checked by the caller and by `Chain.run`. `where` off (packet akt-run R3, the dry run)
    skips what is checked of where it runs: a chain, Claude Code, a depth, `claude` on PATH."""
    if where:
        nested = nested_refusal(env)
        if nested:
            return nested
    prev = None
    for a in args:
        a = str(a)
        if _COMPACT.search(a):
            return "/compact is refused; every start is a fresh context"
        if not a.startswith("-"):
            prev = None
            continue
        flag = a.split("=", 1)[0]
        if flag not in ALLOWED:
            if prev is not None:
                return f"{a[:80]!r} after {prev} reads as a flag; write {prev}={a[:80]}"
            why = ("it resumes, forks, detaches or prints" if flag in FORBIDDEN
                   else "it is not on the launcher's allowlist")
            return f"the flag {flag[:80]} is refused; {why}"
        prev = flag if "=" not in a and flag not in _BARE else None
    if where and shutil.which("claude", path=env.get("PATH")) is None:
        return "no `claude` on PATH; install Claude Code or add it to PATH"
    return None


def start_line(argv, env) -> str:
    """The launcher's own argv re-quoted, with the profile when it is set: a line that runs
    as printed (§3.4). A `run` line carries it as `--profile NAME` after the verb, where its
    own words before `--` name none (packet ux3-run-starter R3); any other, as the prefix."""
    words = [str(a) for a in argv]
    line = shlex.join(words)
    prof = env.get("CLAUDE_SESSION_PROFILE")
    if not prof:
        return line
    at = (2 if words[:3] == ["agentik", "session", "run"] else
          1 if words[1:2] == ["run"] and words[0].rsplit("/", 1)[-1] in (
              "agentik-session", "claude-session") else None)
    if at is None:
        return f"CLAUDE_SESSION_PROFILE={shlex.quote(prof)} {line}"
    own = words[at + 1:words.index("--")] if "--" in words[at + 1:] else words[at + 1:]
    if any(w == "--profile" or w.startswith("--profile=") for w in own):
        return line
    return shlex.join(words[:at + 1] + ["--profile", prof] + words[at + 1:])


def named_env(env, resolved) -> dict:
    """The env a printed start line reads: without the profile where the launch named none
    and the resolution chose it (review 1's B1 of ux3-run-starter), so the line resolves it
    again and starts the same chain."""
    return ({k: v for k, v in env.items() if k != "CLAUDE_SESSION_PROFILE"} if resolved
            else env)


def default_name(cwd, env) -> str:
    """`<cwd basename>-<profile or none>`, cut to the chain-name alphabet and 64."""
    raw = f"{Path(cwd).name}-{env.get('CLAUDE_SESSION_PROFILE') or 'none'}"
    return re.sub(r"[^A-Za-z0-9._-]", "-", raw)[:64] or "chain"


def run_guards(cwd, env, flags, manual=False) -> dict:
    """The resolved `respawn` (§4: the profiles, the repo's config.yaml, then
    config.local.yaml) with `run`'s flags over it, `hold_max` included (nw6b H1; 0 where
    no layer names it, main's rule): what the launcher reads. Raises
    resolver.ResolveError."""
    # The launcher resolves before it sets the child's chain marker. Use the
    # same profile fallback as the launch prompt, even on the first guard read.
    r = resolver.resolve(cwd, _GUARD_SESSION, env,
                         profile=env.get("CLAUDE_SESSION_PROFILE") or None, overlay={},
                         chain=True)
    out = {**DEFAULTS, HOLD_MAX: 0, DRAFT_QUIET: DRAFT_QUIET_S,
           **(r.sections["session"].get("respawn") or {})}
    for k, v in flags.items():
        if k not in out or not isinstance(v, int) or isinstance(v, bool) or v < 0:
            raise resolver.ResolveError(f"respawn.{k} must be a non-negative integer")
        if v > resolver.RESPAWN_MAX:                                     # nw6c G1
            raise resolver.ResolveError(f"respawn.{k} must be a non-negative integer "
                                        f"at most {resolver.RESPAWN_MAX}")
        out[k] = v
    if manual:
        from . import styles
        if styles.eligible(env, r.sections["session"]["profile"]):
            out["manual_default"] = ("cap" not in flags and not r.explicit_restart_cap
                                     and out["cap"] == DEFAULTS["cap"])
    return out


def guards(cwd, env, flags) -> dict:
    """run_guards' three guards of respawn-r1 §4, `cap`, `floor` and `settle`."""
    return {k: v for k, v in run_guards(cwd, env, flags).items()
            if k not in (HOLD_MAX, DRAFT_QUIET)}


def model_table(cwd, env) -> dict:
    """The models table the resolver builds (shipped plus the user's `models:`), resolved
    as the guards are. Raises resolver.ResolveError."""
    r = resolver.resolve(cwd, _GUARD_SESSION, env,
                         profile=env.get("CLAUDE_SESSION_PROFILE") or None, overlay={})
    table = r.sections["session"].get("models")
    return table if isinstance(table, dict) else {}


def _model_at(args) -> tuple[int, bool] | None:
    """(index, joined) of the last `--model X` (the value's index) or `--model=X` (the
    token's) in the owner's arguments; None without one. A value never begins with '-'
    (`refusal`), so a `--model` token is always the flag."""
    at = None
    for i, a in enumerate(args):
        a = str(a)
        if a == "--model" and i + 1 < len(args):
            at = (i + 1, False)
        elif a.startswith("--model="):
            at = (i, True)
    return at


def carry(args, read, table) -> tuple[list, str | None, str | None]:
    """(the successor's arguments, the carried model or None, the start line's model or
    None) for a sitting whose meter read `read` (S34 rulings 1 and 2). Nothing carries
    without a start `--model`, a read model whose family the table knows, or with one of
    the start line's family; else that one value is replaced in its own position and form,
    with `[1m]` when the start line's window is 1M or more and the table has the read
    family's `-1m` entry."""
    args = [str(a) for a in args]
    at = _model_at(args)
    if at is None:
        return args, None, None
    i, joined = at
    start = args[i][len("--model="):] if joined else args[i]
    if not isinstance(table, dict) or not isinstance(read, str):
        return args, None, start
    fam = models.family(read, table)
    if fam is None or read == meter.SYNTHETIC or fam == models.family(start, table):
        return args, None, start
    one_m = (models.window_of(start, table) or 0) >= models.ONE_M
    value = (f"{read}[1m]" if one_m and f"{fam}{models.SUFFIX}" in table
             and not models.marked(read) else read)
    out = list(args)
    out[i] = f"--model={value}" if joined else value
    return out, value, start


def reconcile_argv() -> list:
    """The close's pass (packet R2): this interpreter and this tree's launcher, as
    `gate.spawn_serve` runs its runner, then the verb with no `--force`."""
    runner = Path(__file__).resolve().parent.parent / "agentik-session"
    cache = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.environ.get("HOME", ""), ".cache")
    prefix = os.path.join(cache, "agentik", "pycache")
    return [sys.executable, "-I", "-X", "pycache_prefix=" + prefix, str(runner), "reconcile"]


def _clean(line: str) -> str:
    """One line of the pass's output for the owner's terminal: control characters dropped,
    whitespace folded (R2's review fold, F7)."""
    return " ".join(_CONTROL.sub("", line).split())


def home(state, name: str) -> Path | None:
    """The chain `name`'s home, `<state>/respawn/<name>/` (its lock, STOP, held.json and,
    since S39, state.md with state.json); None for a name that is not a chain's."""
    if not (isinstance(name, str) and hooks.CHAIN_RE.match(name)):
        return None
    return Path(state) / "respawn" / name


def held_line(state, name: str, sid: str) -> str | None:
    """S37 ruling 2: `respawn held: <reason> since <HH:MM>` when the chain `name`'s home
    holds held.json naming the session `sid`; None otherwise, or for a name that is not a
    chain's (hooks.CHAIN_RE)."""
    where = home(state, name)
    if not (sid and where):
        return None
    d = _json(where / HELD) or {}
    reason, since = d.get("reason"), d.get("since")
    if (d.get("session") != sid or not isinstance(reason, str) or not reason
            or reason == HELPERS):               # nw6: the helpers' hold is held_by's
        return None
    try:
        at = time.strftime("%H:%M", time.localtime(since)) if _num(since) else "?"
    except (OverflowError, OSError, ValueError):
        at = "?"
    return f"respawn held: {reason} since {at}"


def proc_started(pid) -> float | None:
    """nw6 Z3: the process `pid`'s start time in whole seconds since the epoch, as `ps -o
    lstart=` says it; None for no process, or when ps cannot say. Never raises."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return None
    memo = harness._WALK                # one read in a hook's run (harness.one_walk)
    if memo is None:
        return _lstart(pid)
    if pid not in memo:
        memo[pid] = _lstart(pid)
    return memo[pid]


def launcher_alive(pid, started) -> bool:
    """nw6 Z3: the launcher that wrote a record is alive: its `pid` is a live process
    (gate._alive) whose start time is the record's `started`. A pid reused by another
    process, or a record with no start time, is stale."""
    return bool(_num(started) and gate._alive(pid) and proc_started(pid) == started)


def launcher_gone(state, name: str) -> bool:
    """rj1 A4: the chain `name`'s launcher.json names a process that is gone: not alive, or its
    start time another's. A file that is absent, cannot be read or names no process says
    nothing (review 1, F1: an older install's launcher writes none, and a write can fail), and
    a start time that cannot be said is no gone launcher. The lock is never read: testing it
    takes it."""
    d = store.small_json(Path(state) / "respawn" / name / LAUNCHER) or {}
    pid, started = d.get("pid"), d.get("started")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if not gate._alive(pid):
        return True
    now = proc_started(pid) if _num(started) else None
    return now is not None and abs(now - started) > 1


def saved_start(state, name: str) -> dict | None:
    """rj1 A1: the chain's start.json where this install reads it: format START_FORMAT and
    each field of its kind; None otherwise. Never waits and never raises."""
    try:
        d = json.loads(store.read_regular(Path(state) / "respawn" / name / START))
    except (OSError, ValueError, RecursionError):
        return None

    def words(v):
        return isinstance(v, list) and all(isinstance(a, str) for a in v)
    if not isinstance(d, dict) or d.get("format") is True or d.get("format") != START_FORMAT:
        return None
    ok = (_num(d.get("launched")) and isinstance(d.get("cwd"), str)
          and all(words(d.get(k)) for k in ("argv", "argv_again", "args", "args_again"))
          and all(isinstance(d.get(k), dict) for k in ("names", "flags"))
          and all(d.get(k) is None or isinstance(d[k], str) for k in ("profile", "config_dir"))
          and isinstance(d.get("profile_resolved", False), bool)
          and isinstance(d.get(UNSENT, ""), str))
    return d if ok else None


def chain_names(state) -> list:
    """The names of the chains' homes under the state root."""
    try:
        return sorted(n for n in os.listdir(Path(state) / "respawn") if hooks.CHAIN_RE.match(n))
    except OSError:
        return []


def holding(state, sid: str) -> str | None:
    """Row s2-fable-reviews-under-opus: the one chain whose sitting.json names the session `sid`,
    its launcher running or gone; None where none or more than one does. Never raises."""
    root = Path(state) / "respawn"
    got = [n for n in chain_names(state)
           if (store.small_json(root / n / gate.SITTING) or {}).get("session") == sid]
    return got[0] if len(got) == 1 else None


def left(state, sid: str) -> str | None:
    """rj1 A4: the chain whose sitting.json names the session `sid` and the launch it belongs to
    (an older install's names none: review 1, F1), and whose launcher is gone, or None. A read
    of each chain's home; a home that cannot be read names none."""
    root = Path(state) / "respawn"
    for name in chain_names(state):
        d = store.small_json(root / name / gate.SITTING)
        if (d is not None and d.get("session") == sid and _num(d.get("launched"))
                and launcher_gone(state, name)):
            return name
    return None


class Refused(ValueError):
    """Why a rejoin starts nothing, as the line `run` ends on (rj2)."""


def stop_words(stop, now) -> str:
    """rj2 A2, A5: a stop line's reason and age, or that there is none."""
    if stop is None:
        return "no stop line"
    at = ledger._epoch(stop.get("at"))
    return (f"stopped by {_clean(str(stop.get('reason')))[:40]} "
            + ("at no time it says" if at is None else _age(now - at)))


def _age(seconds) -> str:
    m = max(0, int(seconds)) // 60
    if m < 60:
        return f"{m} min ago" if m else "under a minute ago"
    return f"{m // 60} h {m % 60} min ago" if m < 2880 else f"{m // 1440} days ago"


def record_open(d) -> bool:
    """rj2 A3: a process record (hooks.PROCESSES) names a process that is alive: one of its id,
    whose start time is the record's or cannot be said."""
    if not isinstance(d, dict) or not gate._alive(d.get("pid")):
        return False
    now = proc_started(d["pid"])
    return now is None or (_num(d.get("started")) and abs(now - d["started"]) <= 1)


def openers(sdir: Path) -> list:
    """Review 1, F1: the ids of the live processes that have the session open, by the records
    of processes/, where a gone process's is dropped, and an older install's one record, which
    its own process alone removes. Raises OSError where they cannot be listed."""
    live, d = [], Path(sdir) / hooks.PROCESSES
    try:
        names = sorted(n for n in os.listdir(d) if re.match(r"[0-9]+\.json\Z", n))
    except FileNotFoundError:
        names = []
    for n in names:
        rec = store.small_json(d / n)
        if record_open(rec):
            live.append(rec["pid"])
        elif rec is not None:
            try:
                os.unlink(d / n)
            except OSError:
                pass
    old = store.small_json(Path(sdir) / hooks.PROCESS)
    return live + ([old["pid"]] if record_open(old) else [])


class Rejoin:
    """Packet rj2-rejoin (design/43 items 5 to 7): the chain `name` as its home's files stand,
    for one resume of the sitting they name. Each test returns the refusal's words or None;
    `Chain._begin` reads a new one under the lock."""

    def __init__(self, state, name: str, rows=None):
        self.state, self.name = Path(state), name
        self.sit = store.small_json(self.state / "respawn" / name / gate.SITTING) or {}
        self.sid = self.sit.get("session")
        self.start = saved_start(self.state, name)
        self._rows, self.processes = rows, None

    @property
    def rows(self) -> list:
        """The chain's lines of the ledger, read once."""
        if self._rows is None:
            self._rows = ledger.read_chains(self.state)
        return [r for r in self._rows if r.get("chain") == self.name]

    @property
    def stop(self):
        """The newest stop line of this sitting by the launcher that wrote sitting.json."""
        return next((r for r in reversed(self.rows) if r.get("kind") == "stop"
                     and r.get("session") == self.sid and _num(r.get("launched"))
                     and r["launched"] == self.sit.get("launched")), None)

    @property
    def restart(self) -> dict:
        """The chain's newest restart line, or {}."""
        return next((r for r in reversed(self.rows) if r.get("kind") == "restart"), {})

    @property
    def restarts(self) -> int:
        """The count the chain goes on from: its newest restart line's, where that line names
        this sitting; an older launch's names another, and is no count of this one's."""
        new = self.restart
        seq = new.get("seq")
        mine = self.sid in (new.get("to_session"), new.get("from_session"))
        return seq if mine and isinstance(seq, int) and not isinstance(seq, bool) else 0

    @property
    def prev(self):
        return gate.predecessor(self.state, self.name, self.sid)

    @property
    def sdir(self) -> Path:
        return resolver.session_dir(self.state, self.sid)

    def env(self, env) -> dict:
        """`env` with the saved profile, or with none where none was saved."""
        out = {k: v for k, v in env.items() if k != "CLAUDE_SESSION_PROFILE"}
        if self.start["profile"] is not None:
            out["CLAUDE_SESSION_PROFILE"] = self.start["profile"]
        return out

    def began(self) -> float:
        """Item 9: the sitting's own first start, its meter's, else sitting.json's."""
        at = (meter.load(self.sdir) or {}).get("started")   # a transcript's time, its Z read here
        t = ledger._epoch(re.sub(r"Z\Z", "+00:00", at) if isinstance(at, str) else None)
        return self.sit["at"] if t is None else t

    def tied(self) -> str | None:
        """start.json is readable by this install and of sitting.json's launch."""
        if self.start is None:
            return "how it was started is not saved, or not in a form this install reads"
        if (not isinstance(self.sid, str) or not hooks._SID.match(self.sid)
                or not all(_num(self.sit.get(k)) and 0 <= self.sit[k] <= 1e11
                           for k in ("at", "launched"))
                or self.start["launched"] != self.sit["launched"]):
            return "the start it saved is another launch's"
        return None

    def here(self, cwd, env) -> str | None:
        """Item 4: the saved folder and CLAUDE_CONFIG_DIR. Neither's value is printed."""
        if self.start["cwd"] != str(cwd):
            return "it was started in another folder; run the rejoin there"
        if self.start["config_dir"] != env.get("CLAUDE_CONFIG_DIR"):
            return "it was started under another CLAUDE_CONFIG_DIR"
        return None

    def launcher(self) -> str | None:
        """No launcher is alive: launcher.json's process; where that cannot be said the lock
        decides."""
        d = store.small_json(self.state / "respawn" / self.name / LAUNCHER) or {}
        at = d.get("started")
        now = proc_started(d.get("pid")) if gate._alive(d.get("pid")) and _num(at) else None
        if now is not None and abs(now - at) <= 1:
            return f"its launcher is running (process {d['pid']})"
        return None

    def files(self, env, now) -> str | None:
        """The transcript, then the launcher's own checks (item 6): the tests the hook's line
        reads too (rj2 A6)."""
        tp = (resolver.load_request(self.sdir) or {}).get("transcript_path")
        if not (isinstance(tp, str) and os.path.isfile(tp)):
            return "the sitting's transcript is not where its request.json says"
        if self.closed(env, now):
            argv = self.start["argv_again" if self.restarts else "argv"]
            return ("the sitting had closed, so the chain goes on with a fresh start: "
                    + start_line(argv, named_env(self.env(env),
                                                 self.start.get("profile_resolved") is True)))
        return None

    def closed(self, env, now) -> bool:
        """The launcher's checks (a) to (e) would have restarted the sitting: (a) to (c) as the
        files stand, (d) and (e) at its stop line's moment, else now, under the saved profile,
        folder and flags. It did restart it where the newest restart line is from it, its
        successor never started (review 1, F2). Raises resolver.ResolveError."""
        if self.restart.get("from_session") == self.sid:
            return True
        if (file_checks(self.sdir, self.sid, self.began(), "ab")
                or stop_file(self.state, self.name, self.sit["launched"])):
            return False
        g = run_guards(self.start["cwd"], self.env(env), self.start["flags"])
        stop = self.stop or {}
        at, ran = ledger._epoch(stop.get("at")), stop.get("sitting_seconds")
        at = now if at is None else at
        try:
            count = ledger.restarts_in(self.state, self.name, at)
        except ledger.LedgerError:
            return False                                    # the launcher's `cap`
        return count < g["cap"] and (ran if _num(ran) else at - self.sit["at"]) >= g["floor"]

    def open_in(self, effects) -> str | None:
        """No process has the sitting open: the live processes' records, then the process list,
        where this process and its ancestors are passed over by their ids.
        Claude Code refuses no second resume, so a list that cannot be read refuses."""
        for pid in openers(self.sdir):
            return f"process {pid} has the sitting open; exit it first"
        rows = self.processes = effects.processes()
        if rows is None:
            return "the process list cannot be read, so nothing says that the sitting is not open"
        up, parent = os.getpid(), {pid: ppid for pid, ppid, _ in rows}
        mine = set()
        while up is not None and up not in mine:
            mine.add(up)
            up = parent.get(up)
        for pid, _, line in rows:
            if self.sid in line and pid not in mine:
                return f"process {pid} names the sitting on its command line; exit it first"
        return None

    def early(self, cwd, env) -> str | None:
        """The tests before the lock, in their order, the first that fails."""
        return self.tied() or self.here(cwd, env) or self.launcher()

    def late(self, env, effects) -> str | None:
        """The tests after the lock."""
        try:
            return self.files(env, effects.now()) or self.open_in(effects)
        except (resolver.ResolveError, OSError) as e:
            return str(e)

    def under_lock(self, cwd, env, effects):
        """(the chain as its files stand now that the lock is held, the refusal or None)."""
        new = Rejoin(self.state, self.name)
        if new.sid != self.sid or new.start != self.start:
            return new, "the chain has started again since"
        return new, new.tied() or new.here(cwd, env) or new.late(env, effects)

    def args(self, table) -> list:
        """Item 7: the saved first start's options less their positional words, behind the
        model the sitting last ran on: never the start line's, and none where neither the
        meter nor model.json names one of the table."""
        model = rejoin_model(self.sdir, table)
        return (["--model", model] if model else []) + [
            a for a, part, flag in _scan(self.start["args"])
            if part != "word" and flag != "--model"]

    def clear(self) -> None:
        """What the closed window left: the calls/ files, and each jobs/ record whose task no
        line of the process list names (a record holds no process, and the sitting's is gone).
        A fault leaves the file."""
        gone = []
        try:
            gone = list((self.sdir / hooks.CALLS).iterdir())
        except OSError:
            pass
        lines = [line for _, _, line in self.processes or ()]
        try:
            gone += [p for p, rec in hooks._jobs_open(self.sdir)
                     if not (isinstance(rec.get("task"), str) and rec["task"]
                             and any(rec["task"] in line for line in lines))]
        except OSError:
            pass
        for p in gone:
            try:
                p.unlink()
            except OSError:
                pass

    def line(self, now) -> str:
        """Item 8: what is said before the resume."""
        n = (meter.load(self.sdir) or {}).get("context")
        size = f"{n:,} tokens" if isinstance(n, int) and not isinstance(n, bool) else "not known"
        return (f"{self.name}: rejoining the sitting {self.sid} ({stop_words(self.stop, now)}); "
                f"the context the resume reads: {size}")


def rejoin_model(sdir: Path, table) -> str | None:
    """Item 7's `--model`: the meter's, else model.json's, the first the table knows. `[1m]` is
    put on where the meter's window is 1M and the table has the family's, as in `carry`: a
    transcript names a model without its mark."""
    m = meter.load(sdir) or {}
    for doc in (m, store.small_json(Path(sdir) / hooks.MODEL_REC) or {}):
        v = doc.get("model")
        fam = models.family(v, table) if isinstance(v, str) and v != meter.SYNTHETIC else None
        if fam is not None:
            one_m = _num(m.get("window")) and m["window"] >= models.ONE_M
            return (f"{v}[1m]" if one_m and f"{fam}{models.SUFFIX}" in table
                    and not models.marked(v) else v)
    return None


def rejoin_find(state, sid, cwd, env, effects) -> Rejoin:
    """Item 5: the chain to rejoin, its tests before the lock passed; `Chain._begin` makes the
    rest under it. With `sid`, the one whose sitting.json names it. With None, of the chains
    saved from `cwd` that every test but the lock passes, the one whose newest line is a stop by
    a closed window, a signal or a crash under 24 hours old, the newest of those. Raises
    Refused."""
    state = Path(state)
    rows = ledger.read_chains(state)
    every = [Rejoin(state, n, rows) for n in chain_names(state)]
    if sid is not None:
        if not hooks._SID.match(sid):
            raise Refused(f"{sid[:80]!r} is not a session id")
        got = next((r for r in every if r.sid == sid), None)
        if got is None:
            past = next((r for r in reversed(rows) if r.get("kind") == "stop"
                         and r.get("session") == sid), None)
            if past is None:
                raise Refused(f"no chain's sitting is {sid}")
            now = next((r.sid for r in every if r.name == past.get("chain")), None)
            raise Refused(f"the chain {past.get('chain')} has started again since {sid}; its "
                          f"sitting now is {now if isinstance(now, str) else 'not known'}")
        why = got.early(cwd, env)
        if why:
            raise Refused(f"the chain {got.name} cannot be rejoined: {why}")
        return got
    can = [r for r in every if (r.early(cwd, env) or r.late(env, effects)) is None]
    now, stopped = effects.now(), []
    for r in can:
        last = r.rows[-1] if r.rows else None
        at = ledger._epoch(last.get("at")) if last is not None and last is r.stop else None
        if at is not None and last.get("reason") in REJOIN_STOPS and now - at < REJOIN_AGE:
            stopped.append((at, r.name, r))
    if stopped:
        return max(stopped, key=lambda s: s[:2])[2]
    if not can:
        raise Refused("no chain started in this folder can be rejoined; with a session id the "
                      "reason is said: agentik session run --rejoin <session id>")
    raise Refused("\n  ".join(
        ["no chain started in this folder stopped by hangup, terminated or crash in the last 24 "
         "hours; these can be rejoined:"]
        + [f"{r.name}: {stop_words(r.stop, now)}: agentik session run --rejoin {r.sid}"
           for r in can]))


def rejoinable(state, name: str, sid: str, env=None, now=None) -> bool:
    """rj1 A4, rj2 A6: the file tests of design/43 item 6, the verb's own (`Rejoin.tied` and
    `Rejoin.files`): start.json is of sitting.json's launch, the transcript is there, and the
    launcher's checks would not have restarted the sitting. Any fault is False."""
    try:
        r = Rejoin(state, name)
        return (r.sid == sid and r.tied() is None
                and r.files(os.environ if env is None else env,
                            time.time() if now is None else now) is None)
    except Exception:                                   # noqa: BLE001 - a read
        return False


def file_checks(sdir: Path, sid: str, start: float, which: str = "ab") -> str | None:
    """The first of the launcher's checks (a) and (b), which read the sitting's files alone,
    that holds the sitting, by its reason."""
    try:
        raw = (sdir / hooks.MARKER).read_bytes()
        marker = json.loads(raw)
    except (OSError, ValueError):
        raw, marker = b"", None
    if "a" in which:
        conf = _json(sdir / hooks.CONFIRMED) or {}
        if (not isinstance(marker, dict) or marker.get("session") != sid
                or conf.get("marker_sha256") != hashlib.sha256(raw).hexdigest()):
            return "not-main"
    if "b" in which:
        path = marker.get("charter") if isinstance(marker, dict) else None
        try:
            st = os.stat(path)
            contents = Path(path).read_bytes()
            if ("charter_sha256" in marker and
                    marker["charter_sha256"] != hashlib.sha256(contents).hexdigest()):
                return "not-respawn"
            line = charter.next_act_line(contents.decode("utf-8", "replace"))
        except (OSError, TypeError, ValueError):
            return "not-respawn"
        if line is None or not charter.RESPAWN.match(line) or st.st_mtime < start:
            return "not-respawn"
    return None


def stop_file(state, name: str, since: float) -> bool:
    """A stop file counts when its mtime is at or after the chain's start (§3.5)."""
    root = Path(state) / "respawn"
    for p in (root / "STOP", root / name / "STOP"):
        try:
            if os.stat(p).st_mtime >= since:
                return True
        except OSError:
            pass
    return False


def held_by(state, name: str, sid: str, now: float, alive=None) -> dict | None:
    """nw6 R2, R3: the helpers' hold of `sid`'s marked respawn, from the chain home's
    held.json as the launcher wrote it, `{marked, since, held_minutes, by}`: None when the
    record is no helpers' hold naming `sid`, its launcher is not alive under the record's
    start time (`alive(pid, started)`, launcher_alive by default: a stale record), or
    `sid` has no marker. The hold counts from the later of the mark and the record's
    `since` (Z3); each label prints in printable ASCII (Z4). A read; never raises."""
    from . import room
    try:
        where = home(state, name)
        if not (sid and where):
            return None
        d = _json(where / HELD) or {}
        since, by = d.get("since"), d.get("by")
        if (d.get("reason") != HELPERS or d.get("session") != sid or not _num(since)
                or not isinstance(by, list) or not by
                or not all(isinstance(b, str) and b for b in by)):
            return None
        if not (alive or launcher_alive)(d.get("pid"), d.get("started")):
            return None
        mk = _json(resolver.session_dir(state, sid) / hooks.MARKER) or {}
        marked = mk.get("written")
        if mk.get("session") != sid or not _num(marked):
            return None
        out = {"marked": marked, "since": since,
               "held_minutes": max(0, int((now - max(since, marked)) // 60)),
               "by": [room.printable(b) for b in by]}
        if _num(d.get("until")):                        # nw6b H3: only under a ceiling
            out["until"] = d["until"]
        return out
    except Exception:                                   # noqa: BLE001 - a read, no line
        return None


TELL = "tell them to commit and hand back, or stop them"   # nw6b H3, from half the ceiling


def _hhmm(t) -> str:
    try:
        return time.strftime("%H:%M", time.localtime(t))
    except (OverflowError, OSError, ValueError, TypeError):
        return "?"


PAST_CEILING = "the restart comes once this turn has ended"   # nw6b Y2: `until` is past


def when_words(until) -> str:
    """nw6b H3: how the lines that say a hold end while a ceiling is set."""
    return f"or at {_hhmm(until)} whatever is out"


def past_until(until, now) -> bool:
    """nw6b Y2: the ceiling's moment has come, so no line names it."""
    return bool(_num(until) and _num(now) and now >= until)


def held_words(d: dict, tell: bool = False, now=None) -> str:
    """nw6 R2: the clause the prompt's line and `status` say while the helpers hold; under
    a ceiling (nw6b H3) it ends with when_words, and `tell` (the prompt's line, from half
    the ceiling on) puts TELL before that. Once `now` is at or past `until` (Y2) it ends
    PAST_CEILING instead, with no TELL."""
    n = len(d["by"])
    out = (f"respawn marked at {_hhmm(d['marked'])}, held {d['held_minutes']} min by {n} "
           f"helper{'' if n == 1 else 's'}: " + ", ".join(f'"{b}"' for b in d["by"]))
    if "until" not in d:
        return out
    if past_until(d["until"], now):
        return f"{out}; {PAST_CEILING}"
    return (out + (f"; {TELL}" if tell else "")
            + f"; the restart comes once they are quiet, {when_words(d['until'])}")


def past_half(state, sid: str, d: dict, now: float) -> bool:
    """nw6b H3: `now` is at or past half the ceiling, counted from the sitting's first
    confirmed mark (first_mark) to held.json's `until`. A read; never raises."""
    try:
        until = d.get("until")
        first = first_mark(resolver.session_dir(state, sid))
        return _num(until) and first is not None and 2 * now >= first + until
    except Exception:                                   # noqa: BLE001
        return False


def helper_hold(sdir: Path, now: float, mono: float, first: dict, settle, stale_call,
                held_calls: list | None = None):
    """§3.3 step 3's helper clause (ruling 2, u1 R1), the one reading of what the launcher
    waits on, for `_ready`, for held.json and for the respawn mark (nw6 Z1, Z2): (open,
    stamp, stale). `open` holds the agent id (None where the file names none) of each call
    that holds: open under `stale_call` seconds, or any open call while a helper stamp is
    that recent. `stamp` is True while the helpers' stamp holds: malformed, or under
    `settle` seconds old. `stale` holds the calls an end would pass, `{"id", "age"}`.
    A call whose `at` is no time (`_opened`) is aged from its first sight, `first[path]` on
    `mono`, which this sets; its age is then None (u1's fold). `held_calls`, where given,
    gains `{"id", "age"}` for each call that holds (nw6b Y3: what a ceiling goes past).
    hw4 build 2 T4: a helper with a park record (hooks.parks) holds as a helper not yet ended,
    named in `open` while the record stands, under `_ready`'s ceiling as a call is; it adds
    no entry to `held_calls`."""
    # calls/ first, then the stamp: a helper's Post stamps before it closes (B-F1), so a
    # close between the two reads leaves a fresh stamp, never a gap.
    try:
        paths = sorted(p for p in (sdir / hooks.CALLS).iterdir() if not p.name.startswith("."))
    except FileNotFoundError:
        paths = []
    except OSError:
        paths = [sdir / hooks.CALLS]     # calls/ will not list: aged from first sight
    calls = []                           # (id, age in seconds, from `at` or not, agent)
    for p in paths:
        try:
            doc = _json(p) or {}
            at, aid = doc.get("at"), doc.get("agent_id")
        except Exception:                # one file's error holds a poll at most (fold)
            at = aid = None
        seen = first.get(str(p))
        if _opened(at, now) and (seen is None or now - at >= mono - seen):
            calls.append((p.name, now - at, True, aid))
        else:                            # the older of `at` and first sight counts
            seen = first.setdefault(str(p), mono)
            calls.append((p.name, mono - seen, False, aid))
    helper = _json(sdir / hooks.HELPER_ACTIVITY)
    bad = helper is not None and not _num(helper.get("at"))     # a malformed stamp holds
    # u1 R1: a call is stale once it and every helper stamp are `stale_call` old.
    # A stamp that is no time (`_opened`) counts for neither bound, as NaN always read.
    h = helper["at"] if helper is not None and not bad and _opened(helper["at"], now) else None
    recent = h is not None and h > now - stale_call
    holds = [c for c in calls if c[1] < stale_call or (recent and not bad)]
    if held_calls is not None:
        held_calls.extend({"id": cid, "age": int(age) if timed else None}
                          for cid, age, timed, _ in holds)
    holding = [aid if isinstance(aid, str) else None for _, _, _, aid in holds]
    holding += sorted(set(hooks.parks(sdir)) - set(holding))    # hw4 build 2 T4: a park holds
    if bad:
        return holding, True, []
    stale = [] if holding else [{"id": cid, "age": int(age) if timed else None}
                                for cid, age, timed, _ in calls]
    return holding, h is not None and h > now - settle, stale


def draft_holds(sdir: Path, now: float, quiet) -> bool:
    """sd1 D2: the session's `draft.json` has text (`length` a number above 0) and its `at`
    lies within `quiet` seconds of now, either side; compared, never subtracted. A file
    that does not parse, or a stamp outside that span, holds nothing."""
    d = _json(Path(sdir) / DRAFT)
    if not isinstance(d, dict):
        return False
    at, n = d.get("at"), d.get("length")
    return (_num(n) and n > 0 and _num(at) and _num(quiet) and AT_FLOOR <= at
            and now - quiet < at <= now + quiet)


def first_mark_holds(d, sid: str, key: str = "at") -> bool:
    """nw6c K3: the one test of a moment file, for first_mark and hooks._confirm alike: a
    mapping naming session `sid` whose `key` is a number from AT_FLOOR to the year 5000.
    A first-mark file that fails it is spoilt, and the hook writes it again."""
    if not isinstance(d, dict) or d.get("session") != sid:
        return False
    at = d.get(key)
    return _num(at) and AT_FLOOR <= at <= 1e11


def first_mark(sdir: Path) -> float | None:
    """nw6b H2: the moment the held respawn's ceiling counts from, the `written` of the
    sitting's first confirmed mark, from `respawn-first.json` (hooks._confirm writes it
    once); else the marker's own `written`, for a confirm older than that file; None for
    neither. A file that fails first_mark_holds is none. A read; never raises."""
    try:
        for name, key in ((hooks.FIRST_MARK, "at"), (hooks.MARKER, "written")):
            d = _json(sdir / name) or {}
            if first_mark_holds(d, sdir.name, key):
                return d[key]
    except Exception:                                   # noqa: BLE001 - no moment
        pass
    return None


def labelled(adir, ids: list) -> list:
    """nw6 R1, R3: the labels of the helpers whose agent ids hold (helper_hold's `open`),
    each read from its spawn line in the ledger under `adir` (room.labels), room.ANY for a
    miss or a call that names no agent; in agent id order, each label once."""
    from . import room
    want = sorted({i for i in ids if isinstance(i, str)})
    got = room.labels(adir, want) if want else {}
    out = [got.get(i, room.ANY) for i in want] + ([room.ANY] if None in ids else [])
    return list(dict.fromkeys(out))


def _stamp_helper(sdir: Path) -> str | None:
    """nw6b H5, Y1: the id-shaped agent id the helpers' stamp names, None where it names
    none, or names a helper whose end (hooks.ENDED, its SubagentStop) is recorded at or
    after the stamp: an ended helper is never named. A read; never raises."""
    try:
        d = _json(sdir / hooks.HELPER_ACTIVITY) or {}
        aid, at = d.get("agent_id"), d.get("at")
        if not (isinstance(aid, str) and hooks._SID.match(aid)):
            return None
        end = _json(sdir / hooks.ENDED / f"{aid}.json")
        if end is not None and not (_num(end.get("at")) and _num(at) and at > end["at"]):
            return None                  # ended after its stamp, or a record unread as time
        return aid
    except Exception:                                   # noqa: BLE001 - name none
        return None


def launcher_guards(state, name: str, sid: str) -> dict | None:
    """nw6b H4: the `settle` and `hold_max` the launcher of the chain `name` resolved for
    the sitting `sid`, from guards.json beside sitting.json; None where it names another
    sitting, or holds no whole number of 0 or more for either. A read; never raises."""
    try:
        where = home(state, name)
        d = (_json(where / LAUNCHER_GUARDS) or {}) if where and sid else {}
        if d.get("session") != sid or not all(
                isinstance(d.get(k), int) and not isinstance(d.get(k), bool) and d[k] >= 0
                for k in ("settle", HOLD_MAX)):
            return None
        return {k: d[k] for k in ("settle", HOLD_MAX, "floor_until") if k in d}    # fl1 G2
    except Exception:                                   # noqa: BLE001
        return None


def mark_holders(state, sid: str, env, cwd=None) -> list | None:
    """nw6 Z2: at the respawn mark, the labels of what the launcher's rule would wait on now
    (helper_hold under STALE_CALL): the session's open helper calls by agent id, labelled
    from the ledger. A valid stamp alone lapses inside the turn's own settle time.
    With settle zero only a malformed stamp holds. Return [] for no hold and None
    for unknown activity. A known hold survives failure to read its label."""
    from . import admission, room
    try:
        ids, stamp, _ = helper_hold(resolver.session_dir(state, sid), time.time(),
                                    time.monotonic(), {}, 0, STALE_CALL)
    except Exception:                                   # noqa: BLE001 - the mark is written
        return None
    if not ids:
        return None if stamp else []
    try:
        return labelled(admission.directory(env), ids) or [room.ANY]
    except Exception:                                   # noqa: BLE001 - the hold is known
        return [room.ANY]


def mark_until(state, sid: str, env, cwd=None):
    """nw6b H3: at the respawn mark, when the ceiling ends the hold: the sitting's first
    confirmed mark (this one where none was confirmed before) plus `hold_max`, the
    launcher's alone (H4, Y4: guards.json naming this sitting; a launcher that wrote none
    acts on no ceiling); None with no ceiling, no moment, or on a fault."""
    try:
        got = launcher_guards(state, env.get(hooks.CHAIN_VAR) or "", sid)
        hm = got[HOLD_MAX] if got is not None else 0
        first = first_mark(resolver.session_dir(state, sid))
        return first + hm if _num(hm) and hm > 0 and first is not None else None
    except Exception:                                   # noqa: BLE001 - the mark is written
        return None


def floor_time(state, sid: str, env, now) -> str | None:
    """fl1 G3: the HH:MM, rounded up, at which the launcher's floor lets the sitting go;
    None unless that moment is known and later than `now`. Never raises."""
    at = (launcher_guards(state, env.get(hooks.CHAIN_VAR) or "", sid) or {}).get("floor_until")
    ahead = _num(at) and now < at <= now + resolver.RESPAWN_MAX     # past it, no floor of ours
    return _hhmm(-(-at // 60) * 60) if ahead else None


def _json(path: Path):
    """The file's JSON object; None when it is absent; {} when it is not an object."""
    try:
        d = json.loads(path.read_bytes(), object_pairs_hook=gate.unique_object)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError):    # too deep to parse (round 1's F3)
        return {}
    return d if isinstance(d, dict) else {}


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _opened(at, now: float) -> bool:
    """u1's fold: a call file's `at` is when it opened only as a finite time from
    AT_FLOOR to now; NaN, an infinity, a future stamp or another unit is not. Compared,
    never subtracted: a JSON integer too large for a float compares exactly."""
    return _num(at) and AT_FLOOR <= at <= now


class Effects(process.ProcessEffects):
    """The launcher's seam (packet S20 ruling 1): `ProcessEffects`' clock, child,
    signals, terminal and lines, and here the gate's runner and the ledger."""

    def gate_start(self, state: Path) -> None:
        """nw2 R4: the gate's runner, as `gate status` starts it, where the queue holds an
        entry, so a job whose runner died is run or closed with 125 between two sittings."""
        if gate.entries(state):
            gate.spawn_serve(state)

    def append(self, state: Path, entry: dict) -> Path:
        return ledger.append_chain(state, entry)

    halt = None     # R2's review fold, F1: the chain's stop check, read while the pass runs

    def reconcile(self, cwd, timeout: float) -> tuple:
        """(the pass's exit, its last line): stdin /dev/null, output captured, cut at
        `timeout`; the exit is None when the pass was cut, stopped or did not start. Every
        RECONCILE_POLL seconds `halt` is read: a stop kills the pass (R2's review fold, F1).
        The line is decoded with replacement and holds no control character (F7)."""
        halt = self.halt or (lambda: None)
        try:
            proc = subprocess.Popen(reconcile_argv(), cwd=str(cwd), stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as e:
            return None, f"did not start ({e})"
        end = time.monotonic() + timeout
        with proc:
            while True:
                left = end - time.monotonic()
                try:
                    out, err = proc.communicate(timeout=max(0.0, min(RECONCILE_POLL, left)))
                    break
                except subprocess.TimeoutExpired:
                    pass
                why = "stopped" if halt() else (f"cut after {timeout:g} s"
                                                if time.monotonic() >= end else None)
                if why is not None:
                    proc.kill()
                    proc.wait()
                    return None, why
        lines = [l for l in map(_clean, out.decode("utf-8", "replace").splitlines()) if l] or \
                [l for l in map(_clean, err.decode("utf-8", "replace").splitlines()) if l]
        return proc.returncode, lines[-1][:300] if lines else ""

    def restarts(self, state: Path, chain: str, now: float) -> int:
        return ledger.restarts_in(state, chain, now)

    def processes(self) -> list | None:
        """rj2 A3: every process as (id, its parent's, its command line); None where `ps`
        cannot say."""
        try:
            r = subprocess.run([harness.PS, "-axww", "-o", "pid=", "-o", "ppid=", "-o", "args="],
                               capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return None
        rows = []
        for raw in r.stdout.decode("utf-8", "replace").split("\n"):
            part = raw.split(None, 2)
            if len(part) > 1 and part[0].isdigit() and part[1].isdigit():
                rows.append((int(part[0]), int(part[1]), part[2] if len(part) > 2 else ""))
        return rows if r.returncode == 0 and rows else None


class RestartBudget:
    """One launch, shared policy for both hosts. Never save the extension for replay."""

    def __init__(self, fx, state, key):
        self.fx, self.state, self.key = fx, state, key
        self.tally: list[float] = []
        self.prior = 0
        self.limit = DEFAULTS["cap"]

    def read(self, guards, now, *, initial=False):
        """Count every restart. Only prior usage at launch can extend the default.
        As prior rows expire, the extra allowance expires with them. Even a removed
        ledger cannot let this launcher spend more than its own rolling allowance.
        """
        self.limit = guards["cap"]
        try:
            recorded = self.fx.restarts(self.state, self.key, now)
        except ledger.LedgerError:
            return None
        local = sum(t >= now - 86400 for t in self.tally)
        count = max(recorded, local)
        if guards.get("manual_default"):
            if initial:
                self.prior = count
            self.limit += min(self.prior, count - local)
        return count

    def announce(self, name, guards, now, *, initial):
        """Called under the chain lock before each child. Capture the baseline once."""
        if "manual_default" not in guards:
            return
        count = self.read(guards, now, initial=initial)
        if count is None:
            self.fx.say(f"{name}: restart ledger unreadable, restarts held")
        else:
            left = max(0, self.limit - count)
            self.fx.say(f"{name}: {left} restarts remaining ({count} of {self.limit} in 24 h)")


class Chain:
    """One chain: start, watch, end on a confirmed RESPAWN, restart (respawn-r1 §3.3 to
    §3.7). `guards` is a mapping, or a callable that resolves one, called at the start and
    again before each restart; `poll`, `grace` and `kill_grace` are seconds. Packet
    rs2-start-launcher R1, for `start` alone: `names` are laid over each child's
    environment, after the scrub; `again` is (claude's arguments at each restart, this
    launcher's argv once one was made), in place of `args` and `argv`; `unheld` answers a
    failure before the first spawn (Z1): it takes the reason and returns `run`'s code.
    Packet rj1 A1, for start.json alone: `flags`, the respawn flags given on the line, and
    `added`, the names the caller put in the launcher's own environment for the start.
    Packet rj2-rejoin: `rejoin`, the chain's `Rejoin`, makes the first start its resume.
    Row s2-run-restart-sends-prompt R1: `unsent`, the `run.prompt` that `run` left out of
    `args` because the repo had no charter folder, and `look`, whether it has one now.
    `writes` False: the session writes nothing in the checkout, so it takes no lock on it."""

    def __init__(self, name, args, state, effects, guards, *, poll=2, grace=10,
                 kill_grace=30, argv=None, warnings=(), stale_call=STALE_CALL,
                 names=None, again=None, unheld=None, flags=None, added=None,
                 rejoin=None, resolved=False, unsent=None, look=None, writes=True):
        self.writes = writes
        self.name, self.args, self.state, self.fx = name, list(args), Path(state), effects
        self.warnings = list(warnings)  # said once, after the lock and the guards hold
        self._guards = guards
        self.poll, self.grace, self.kill_grace = poll, grace, kill_grace
        self.stale_call = stale_call    # u1 R1: seconds before an open helper call is stale
        self._stale: list[dict] = []    # the stale calls the last ready read went past
        self._first: dict[str, float] = {}  # a call file's first sight, on fx.monotonic()
        self.went_past: list[dict] = []     # and those of the child the launcher ended
        self.argv = list(argv) if argv else ["agentik", "session", "run", "--chain", name,
                                             "--", *self.args]
        self.names, self.unheld = dict(names or {}), unheld
        self.flags, self.added = dict(flags or {}), dict(added or {})
        self.rejoin = rejoin
        self.resolved = bool(resolved)  # B1: the profile was the resolution's, not named
        self._first_start: dict[str, float] = {}    # rj2 A5: the rejoined sitting's first start
        self.again, self.argv_again = map(list, again or (self.args, self.argv))
        self.unsent, self.look = unsent, look
        self.home = self.state / "respawn" / name
        self.got: list[int] = []        # the signals the launcher took, in order
        self.restarts = 0               # the restarts this launcher made
        self.budget = RestartBudget(self.fx, self.state, self.name)
        self.g = dict(DEFAULTS)
        self.started = 0.0
        self._kept_said: set = set()    # row 287 R3: the failed reads' texts said, by their text
        self._kept_err: str | None = None   # the last read's error; a read that succeeds clears it
        self._said: str | None = None   # the reason held.json names; "" before a watch (S37)
        self._by: list = []             # nw6 R3: the labels held.json names for the helpers
        self._since = None              # and since when they hold
        self._until_said = None         # nw6b H3: and the `until` it said
        self._sid = self._guards_said = None    # nw6b H4: the sitting, and guards.json's doc
        self._began = 0.0               # fl1 G1: and the `start` that check (e) tests
        self._ids = None                # the ids those labels were last read for (Z4)
        self._want = None               # and the ids of this poll's read
        self._pid_started = None        # this launcher's start time, beside its pid (Z3)

    # ---- the start, saved (rj1 A1) -------------------------------------------------------

    def _save(self, name: str, doc) -> None:
        """One file of the chain's home, 0600: a write that fails removes the old one and is
        said in one line, and the launch goes on."""
        path = self.home / name
        try:
            store.write_private(path, json.dumps(doc()) + "\n")
        except (OSError, TypeError, ValueError) as e:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass                        # its launch is not sitting.json's, so it is not used
            self.fx.say(f"{self.name}: {name} was not written ({e})")

    def _save_start(self, env) -> None:
        """launcher.json, this process, and start.json, how the chain was started: a restart's
        words beside the first's, an absent profile or configuration folder as null. A rejoin's
        sitting.json goes with it, before anything is said: where it is not written, both stay
        the old launch's (review 1, F3)."""
        if self._pid_started is None:
            self._pid_started = proc_started(os.getpid()) or 0
        self._save(LAUNCHER, lambda: {"pid": os.getpid(), "started": self._pid_started or None})
        back = self.rejoin
        if back is not None and not self._write_sitting(back.sid, back.prev):
            return
        self._save(START, lambda: {
            "format": START_FORMAT, "launched": self.started, "cwd": os.getcwd(),
            "argv": [str(a) for a in self.argv],
            "argv_again": [str(a) for a in self.argv_again],
            "args": [str(a) for a in self.args], "args_again": [str(a) for a in self.again],
            "names": {**self.added, **self.names},
            "profile": env.get("CLAUDE_SESSION_PROFILE"),
            "config_dir": env.get("CLAUDE_CONFIG_DIR"), "flags": self.flags,
            **({"profile_resolved": True} if self.resolved else {}),    # B1: only then
            **({UNSENT: self.unsent} if self.unsent is not None else {})})

    # ---- the run -----------------------------------------------------------------------

    def _hand_state(self, prev, sid) -> None:
        """S39 Amendment 1, before each start: the state the session that just ended
        copied here is stamped for `sid`; any other (an earlier chain's or sitting's) is
        deleted."""
        try:
            statefile.hand(self.home, prev, sid)
        except OSError as e:
            self.fx.say(f"{self.name}: the successor's state was not handed on ({e})")

    def _hand_fill(self, prev, sid) -> None:
        """Packet FW1b R5, before each start: the fill word the session that just ended
        held, its time still ahead, goes into `sid`'s overlay and is said; any other copy
        in the chain home (an earlier chain's, a passed one) is removed."""
        from datetime import datetime, timezone
        from . import fill
        try:
            now = datetime.fromtimestamp(self.fx.now(), timezone.utc)
            v = fill.hand(self.home, self.state, prev, sid, now)
        except OSError as e:
            self.fx.say(f"{self.name}: the fill word was not handed on ({e})")
            return
        if v:
            self.fx.say(f"{self.name}: fill {v['word']} to {fill.wall(fill.when(v['until']))} "
                        "goes to the successor")

    def _hand_cap(self, prev, sid) -> None:
        """Packet mt1 R4, as `_hand_fill`: the cap the ending session held, its time still
        ahead, goes into `sid`'s overlay and is said; any other copy is removed."""
        from datetime import datetime, timezone
        from . import tiers
        try:
            now = datetime.fromtimestamp(self.fx.now(), timezone.utc)
            v = tiers.hand(self.home, self.state, prev, sid, now)
        except OSError as e:
            self.fx.say(f"{self.name}: the cap was not handed on ({e})")
            return
        if v:
            self.fx.say(f"{self.name}: cap {v['model']} to {tiers.wall(tiers.when(v['until']))} "
                        "goes to the successor")

    def run(self) -> int:
        from agentik_core import checkout_writer
        if not self.writes:
            return self._supervise()
        try:
            with checkout_writer.hold(os.curdir):
                return self._supervise()
        except checkout_writer.Unavailable as exc:
            return self._cannot(str(exc))       # `start` gives way; any other start refuses

    def _supervise(self) -> int:
        try:
            self.home.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd = os.open(self.home / "lock", os.O_RDWR | os.O_CREAT, 0o600)
        except OSError as e:
            return self._cannot(f"the chain's lock cannot be opened: {e}")
        try:
            why = self._begin(fd)
            if why is None:
                for line in self.warnings:      # a refusal stays one line (§3.1)
                    self.fx.say(line)
                old = self._trap()
                try:
                    return self._chain()
                finally:
                    self._untrap(old)
        finally:
            os.close(fd)
        return self._cannot(why)

    def _begin(self, fd: int) -> str | None:
        """Take the lock and resolve the guards: why the chain cannot begin, or None."""
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return (f"the chain {self.name} already runs "
                    f"(its lock {self.home / 'lock'} is held)")
        if self.rejoin is not None:             # rj2 A3: the tests after the lock, under it
            try:
                self.rejoin, why = self.rejoin.under_lock(os.getcwd(), self.fx.environ(), self.fx)
            except OSError as e:
                why = str(e)
            if why:
                return f"the chain {self.name} cannot be rejoined: {why}"
        try:
            self.g = self.guards()
        except resolver.ResolveError as e:
            return str(e)
        except OSError as e:
            if self.unheld is None:
                raise
            return str(e)
        return None

    def _cannot(self, why: str) -> int:
        """A failure before the first spawn, the lock closed: `start`'s to answer (packet
        rs2-start-launcher Z1), any other start's refusal."""
        if self.unheld is not None:
            return self.unheld(why)
        self.fx.say(f"error: agentik-session run: {why}")
        return 2

    def guards(self) -> dict:
        g = self._guards() if callable(self._guards) else self._guards
        return {**DEFAULTS, **(g or {})}

    def _chain(self) -> int:
        env = self.fx.environ()
        self.env = env
        program = shutil.which("claude", path=env.get("PATH")) or "claude"
        child_env = launch.scrub(env)
        for k in (launch.DEPTH_VAR, "RELAY_ROW"):          # §3.8: never a relay sitting
            child_env.pop(k, None)
        child_env.update(self.names)                       # rs2 R1: the scrub would take some
        child_env[hooks.CHAIN_VAR] = self.name
        self.started = self.fx.now()
        back = self.rejoin                       # rj2: the first start resumes, and no other
        if back is not None:
            why = self._rejoined(back, env)
            if why is not None:
                return self._cannot(why)
        self._save_start(env)
        attrs = self.fx.tty_save()
        sid, n, args = self.fx.uuid(), 0, list(self.args)
        prev = None                              # the session that just ended, if any
        if back is not None:
            sid, prev, args = back.sid, back.prev, self._resume_args(back, env)
            back.clear()
            self.fx.say(back.line(self.started))
        while True:
            n += 1
            start = self.fx.now()
            self._began = start
            self.budget.announce(self.name, self.g, start, initial=n == 1)
            if back is None:                     # rj2 A4: a resume is handed nothing
                self._hand_state(prev, sid)
                self._hand_fill(prev, sid)
                self._hand_cap(prev, sid)
            self._sitting(sid, prev, again=back is not None)
            how = "--session-id" if back is None else "--resume"
            try:
                proc = self.fx.spawn([program, how, sid, *args], child_env)
            except OSError as e:                 # A-F6: a stop line, never a traceback
                self.fx.tty_restore(attrs)
                self.fx.say(f"{self.name}: claude did not start ({e})")
                self._stop(sid, "spawn", 1, 0)
                return 1
            rc, ended_by, held = self._watch(proc, sid, start)
            cut = len(self.got)                  # the signals taken while the child ran
            self.fx.tty_restore(attrs)                     # §3.7: before anything prints
            for what, past in (("a stale helper call", [s for s in self.went_past
                                                        if not s.get("ceiling")]),
                               ("a helper call at the ceiling",      # nw6b Y3
                                [s for s in self.went_past if s.get("ceiling")])):
                if past:                         # u1 R1's word, before the grace line
                    self.fx.say(f"{self.name}: went on past {what}: " + "; ".join(
                        f"{s['id']} open {'?' if s['age'] is None else s['age'] // 60} min"
                        for s in past))
            seconds = round(self.fx.now() - start)
            if (back is not None and not ended_by and seconds < AT_ONCE
                    and not self._stopping()):   # rj2 A4: said, and never made again
                self.fx.say(f"{self.name}: the resume ended after {seconds} s, exit "
                            f"{_status(rc)}: claude may have refused it or a saved option; it "
                            "is not made again")
            reason, code, marker, count = self._decide(sid, start, rc, ended_by, held)
            if marker is not None and reason in (None, "floor"):
                reason, marker, count = self._before(n, sid, start, reason, marker, count, cut)
            if reason is None:
                # The ledger may have changed during shutdown or the grace period.
                count = self.budget.read(self.g, self.fx.now())
                if count is None or count >= self.budget.limit:
                    reason = "cap"
            if reason is None:
                nxt = self.fx.uuid()
                again, word = self._restart_args()
                succ, carried, start_model = self._carry(sid, again)
                entry = {"kind": "restart", "chain": self.name, "seq": self.restarts + 1,
                         "from_session": sid, "to_session": nxt,
                         "profile": env.get("CLAUDE_SESSION_PROFILE") or None,
                         "repo": Path.cwd().name, "charter": marker.get("charter"),
                         "charter_sha256": marker.get("charter_sha256"),
                         "sitting_seconds": seconds, "ended_by": ended_by or "exit",
                         "restarts_24h": count + 1, "cap": self.budget.limit,
                         "model": carried, "start_model": start_model,      # S34 ruling 4
                         "stale_calls": list(self.went_past) or None}       # u1 R1
                try:
                    self.fx.append(self.state, entry)       # §3.5: before the successor
                except (OSError, ledger.LedgerError) as e:
                    self.fx.say(f"{self.name}: the restart line was not written ({e}); "
                                "no successor starts")
                    reason = "cap"
                else:
                    self.restarts += 1
                    self.budget.tally.append(self.fx.now())
                    if carried is not None:                   # S34 ruling 4
                        self.fx.say(f"{self.name}: the successor runs on --model {carried}, "
                                    "the model the sitting ended on; the start line says "
                                    f"--model {start_model}")
                    if word is not None:
                        self.fx.say(f"{self.name}: {word}")
                    self._reconcile()             # R2: after the restart line, before the successor
                    reason = self._halted()       # R2's review fold, F1: a stop in the pass
                    if reason is None:
                        self._say_kept()          # row 287 R3: at the restart itself alone
                        prev, sid, args, back = sid, nxt, succ, None
                        continue
            self._stop(sid, reason, code, seconds)
            return code

    def _rejoined(self, back, env) -> str | None:
        """rj2 A4: the ledger's `rejoin` line, before anything is written or started: why it
        was not, or None. The count goes on, and check (b) counts from the sitting's own first
        start (A5)."""
        stop = back.stop or {}
        try:
            self.fx.append(self.state, {
                "kind": "rejoin", "chain": self.name, "session": back.sid,
                "profile": env.get("CLAUDE_SESSION_PROFILE") or None, "repo": Path.cwd().name,
                "stop": stop.get("reason"), "stop_at": stop.get("at"),
                "launched": self.started})
        except (OSError, ledger.LedgerError) as e:
            return f"the rejoin line was not written ({e}); nothing starts"
        self.restarts, self._first_start = back.restarts, {back.sid: back.began()}
        return None

    def _resume_args(self, back, env) -> list:
        try:
            table = model_table(Path.cwd(), env)
        except (resolver.ResolveError, OSError):
            table = {}
        return back.args(table)

    def _reconcile(self) -> None:
        """Packet R2, the close: the reconciler's pass when the repo sets `session.reconcile`
        (the verb's `every` decides whether it runs the detectors). One line said, cut at
        RECONCILE_WAIT; nothing here stops or holds the successor past that bound."""
        try:
            from .reconcile import runner
            cwd = Path.cwd()
            if not runner.wanted(cwd, getattr(self, "env", None) or {}):
                return
            self.fx.halt = self._halted          # F1: read by the pass while it runs
            try:
                rc, line = self.fx.reconcile(cwd, RECONCILE_WAIT)
            finally:
                self.fx.halt = None
        except Exception as e:                   # noqa: BLE001  (a pass never stops a chain)
            rc, line = None, f"did not run ({e})"
        what = "reconcile" if rc is None else f"reconcile exit {rc}"
        self.fx.say(f"{self.name}: {what}: {line}" if line else f"{self.name}: {what}")

    def _restart_args(self) -> tuple[list, str | None]:
        """Row s2-run-restart-sends-prompt R1, R3: (what this restart sends, the line that says
        it). The saved restart arguments as they are, with no line, but where `run` left its
        `run.prompt` out: then that prompt last where the repo has a charter folder now. A look
        that fails finds none and stops nothing."""
        if self.unsent is None or self.look is None:
            return self.again, None
        try:
            here = bool(self.look())
        except Exception:                        # noqa: BLE001
            here = False
        if here:
            return [*self.again, self.unsent], ("this repo has a charter folder now, so the "
                                                "successor starts with run.prompt")
        return self.again, ("still no charter folder here, so the successor starts with no "
                            "first prompt")

    def _carry(self, sid: str, again: list) -> tuple[list, str | None, str | None]:
        """`carry` for the ending sitting, always against the start line (S34 ruling 3) or,
        under `start`, against what a restart sends (rs2 R1), `again`: its `meter.json`'s model,
        under the table resolved now; a resolve failure or an unreadable meter carries
        nothing."""
        doc = _json(resolver.session_dir(self.state, sid) / meter.METER) or {}
        try:
            table = model_table(Path.cwd(), getattr(self, "env", {}))
        except (resolver.ResolveError, OSError):
            table = None
        return carry(again, doc.get("model"), table)

    # ---- the watch (§3.3) -------------------------------------------------------------

    def _watch(self, proc, sid, start):
        """Wait for the child; end it only when a confirmed marker passes the checks and
        the turn has ended and stood. A hold is re-checked every poll and said in the
        chain home's held.json, which goes when the child ends (S37). Returns (status,
        ended_by, held reason)."""
        sdir = resolver.session_dir(self.state, sid)
        held = ended_by = term_at = seen = None
        forwarded = False
        self.went_past = []                  # u1 R1: the stale calls this child's end passed
        self._first = {}                     # and the first sights of its odd call files
        self._said = ""                      # a file a past watch left goes at the first say
        self._draft_hold = False             # sd1 D2: a draft held this poll's `_ready`
        try:
            while True:
                rc = self.fx.wait(proc, self.poll)
                if rc is not None:
                    return rc, ended_by, held
                if signal.SIGTERM in self.got and not forwarded:
                    self.fx.send(proc, signal.SIGTERM)      # §3.7: forwarded, the chain stops
                    forwarded = True
                now = self.fx.now()
                if term_at is not None:          # §3.3 step 5 holds through a hang-up (A-F4)
                    if ended_by == "launcher" and now - term_at >= self.kill_grace:
                        self.fx.send(proc, signal.SIGKILL)
                        ended_by = "kill"
                    continue
                if self._stopping():
                    continue
                conf = _json(sdir / hooks.CONFIRMED)
                if conf is None:
                    if held is None:             # rc2 R1: said, never signalled
                        self._say_held("not-main" if self._unconfirmed(sdir, sid, now)
                                       else None, sid, now)
                    continue
                held, seen, end = self._step(sdir, sid, start, now, conf, seen, held)
                if held is None and not end:     # nw6 Z1: who holds, read at every poll
                    by = self._holders(sdir, now)
                    if by is not None:           # sd1 fix 1: the draft's hold is said there too
                        self._say_held(HELPERS if by else DRAFT_HOLD if self._draft_hold
                                       else None, sid, now, by)
                else:
                    self._say_held(held, sid, now)
                if end:
                    self.fx.send(proc, signal.SIGTERM)
                    term_at, ended_by = now, "launcher"
        finally:
            self._say_held(None, sid, None)          # the child ended: the file goes

    def _unconfirmed(self, sdir: Path, sid: str, now: float) -> bool:
        """rc2 R1: no confirm, and the marker parses, names this sitting and was `written`
        at least `settle` ago: the hold `not-main` is said in held.json. The watch's own
        `held` stays None, so `_step` and `_decide` read the confirm as at the pin. A
        marker that does not parse, names another session or is younger says nothing."""
        marker = _json(sdir / hooks.MARKER) or {}
        written = marker.get("written")
        return (marker.get("session") == sid and _num(written)
                and written <= now - self.g["settle"])

    def _step(self, sdir, sid, start, now, conf, seen, held):
        """One poll past a confirmed marker: (held, seen, end the child). A new marker or
        a hold runs the checks again, `None` clearing the hold (S37 ruling 1); a held
        `not-respawn` waits for a new confirmed marker, and a hold re-resolves the guards
        first (Amendment 1, F1 and F4). Then the ready condition, the guards re-resolved
        and the checks right before the signal."""
        fresh, seen = conf != seen, conf
        if held == "not-respawn" and not fresh:
            return held, seen, False             # F1: only the main thread's confirm lifts it
        if held is not None:
            if self._resolve():                  # F4: a config edit counts on a hold
                self._say_guards()
        if fresh or held is not None:
            held = self._checks(sdir, sid, start, now)
            if held:
                return held, seen, False
        if not self._ready(sdir, now):
            return None, seen, False
        if self._resolve():                      # §4: a config edit counts before the signal
            self._say_guards()
        held = self._checks(sdir, sid, start, now)           # N4: again, right before
        if held is None:
            self.went_past = list(self._stale)       # u1 R1: said once the terminal is back
        return held, seen, held is None

    def _say_guards(self) -> None:
        """nw6b H4: guards.json beside sitting.json, `{session, settle, hold_max}`, the
        values this launcher resolved, for the mark to read; written at each sitting's start
        and when a resolve changes them. A failed write is tried at the next change."""
        sid = self._sid
        doc = {"session": sid, "settle": self.g.get("settle"), HOLD_MAX: self.g.get(HOLD_MAX, 0)}
        doc["floor_until"] = self._began + self.g["floor"]      # fl1 G1: the floor holds to it
        if sid is None or doc == self._guards_said:
            return
        try:
            gate._write_private(self.home / LAUNCHER_GUARDS, json.dumps(doc) + "\n")
        except OSError:
            return
        self._guards_said = doc

    def _resolve(self) -> bool:
        """The guards resolved again (§4); False where the read failed. Row 287 R2: a later
        read that raises ResolveError or OSError keeps the guards of the last read that
        succeeded; its text is kept for `_say_kept`, and a read that succeeds clears it."""
        try:
            g = self.guards()
        except (resolver.ResolveError, OSError) as e:
            self._kept_err = str(e)
            return False
        self.g, self._kept_err = g, None
        return True

    def _say_kept(self) -> None:
        """Row 287 R3: at the restart itself, after the last check that could still stop the
        chain, the last read's error if it failed: once for each text in the chain's life.
        A hang-up, a stop or a mended file says nothing (review 1, F2 and F3)."""
        why = self._kept_err
        if why is not None and why not in self._kept_said:
            self._kept_said.add(why)
            self.fx.say(f"{self.name}: {why}; the restart uses the settings of the last good read")

    def _holders(self, sdir, now) -> list | None:
        """nw6 Z1: what holds the respawn on this poll, by label, read as `_ready`'s helper
        clause reads it (helper_hold, on a copy of the first sights, so the ready condition
        ages no call earlier than at the pin): the open calls' helpers, else [room.ANY] for
        the helpers' stamp alone, else []; None on a fault, which leaves the record as it
        is. Z4: the labels are read again whenever the ids change or one is a miss, so each
        write names what the ledger says at that write."""
        from . import admission, room
        try:
            ids, stamp, _ = helper_hold(sdir, now, self.fx.monotonic(), dict(self._first),
                                        self.g["settle"], self.stale_call)
            aid = _stamp_helper(sdir) if stamp and not ids else None
            if aid is not None:
                ids = [aid]                  # nw6b H5: the stamp names its helper, Y1: a live one
            if not ids:
                self._want = None
                return [room.ANY] if stamp else []
            self._want = (sorted({i for i in ids if isinstance(i, str)}), None in ids)
            if self._said != HELPERS or self._want != self._ids or room.ANY in self._by:
                return labelled(self.state / admission.DIR, ids)
            return self._by
        except Exception:                                   # noqa: BLE001 - said next poll
            return None

    def _say_held(self, reason, sid, now, by=None):
        """S37 ruling 2: a hold is said through the state, never the terminal (§3.7). The
        chain home's held.json, `{reason, since, session}`, is written when a hold begins
        or its reason changes and removed when it clears or the child ends. A write that
        fails is tried again at the next poll; the hold holds either way. nw6 R3: the
        helpers' hold adds `by`, the launcher's `pid` and its start time `started` (Z3),
        rewritten when `by` changes with its first `since` kept; a write or a removal that
        fails changes nothing but the file. nw6b H3: under a ceiling it adds `until`, the
        first mark plus `hold_max`, wall-clock."""
        until = (self._until(resolver.session_dir(self.state, sid))
                 if reason == HELPERS else None)        # nw6b H3: the ceiling's moment
        if reason == self._said and (reason != HELPERS or (by == self._by
                                                           and until == self._until_said)):
            return
        if reason == HELPERS and self._said == HELPERS:
            now = self._since
        path = self.home / HELD
        try:
            if reason is None:
                path.unlink(missing_ok=True)
            else:
                tmp = path.with_name(f".{HELD}.{os.getpid()}")
                try:
                    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                    doc = {"reason": reason, "since": now, "session": sid}
                    if reason == HELPERS:
                        if self._pid_started is None:
                            self._pid_started = proc_started(os.getpid()) or 0
                        doc.update(by=by, pid=os.getpid(), started=self._pid_started or None)
                        if until is not None:
                            doc["until"] = until
                    with os.fdopen(fd, "w", encoding="utf-8") as f:
                        json.dump(doc, f)
                    os.replace(tmp, path)
                finally:
                    tmp.unlink(missing_ok=True)     # a failed replace leaves nothing behind
        except OSError:
            return
        self._said = reason
        if reason == HELPERS:
            self._by, self._since, self._ids = by, now, self._want
            self._until_said = until

    def _write_sitting(self, sid: str, prev: str | None) -> bool:
        try:
            gate.write_sitting(self.state, self.name, sid, self.fx.now(), prev=prev,
                               launched=self.started)
        except OSError as e:
            self.fx.say(f"{self.name}: sitting.json was not written ({e})")
            return False
        return True

    def _sitting(self, sid: str, prev: str | None = None, again: bool = False) -> None:
        """nw2 R2, R4: `sitting.json` names the sitting about to start, and (sd1 D3) the one
        it follows, then the runner's start; a fault in either is no stop (the chain's lines
        then wait in its inbox). A rejoin's was written beside start.json."""
        if not again:
            self._write_sitting(sid, prev)
        self._sid, self._guards_said = sid, None
        self._say_guards()
        start = getattr(self.fx, "gate_start", None)
        try:
            if start is not None:
                start(self.state)
        except Exception as e:                           # noqa: BLE001 - never a stop
            self.fx.say(f"{self.name}: the gate's runner did not start ({e})")

    def _ready(self, sdir: Path, now: float, mono: float | None = None) -> bool:
        """§3.3 step 3 and ruling 2: the turn ended after the marker, nothing ran since,
        the end has stood `settle`, the helpers are quiet `settle` and none has a call open,
        but a stale one (u1 R1): open `stale_call` seconds with no helper stamp since; the
        helpers no longer hold past the first mark plus `hold_max` (nw6b H2). A True
        keeps the stale calls in `_stale`, `[{"id", "age"}]`, the age in whole seconds.
        A call whose `at` is no time (`_opened`) is aged from the launcher's first sight of
        its name on `mono`, `fx.monotonic()` by default, and its age is None (u1's fold)."""
        mono = self.fx.monotonic() if mono is None else mono
        settle = self.g["settle"]
        self._draft_hold = False
        marker, te = _json(sdir / hooks.MARKER) or {}, _json(sdir / hooks.TURN_ENDED) or {}
        written, ended = marker.get("written"), te.get("at")
        # Compared, never subtracted, as `_opened` (NICE n56): a JSON integer past a float's
        # range, in a file the hooks did not write, reads as not ready and never raises; an
        # `ended` below AT_FLOOR (negative, -inf, huge negative) is no time (round 1's F2).
        if (not (_num(written) and _num(ended)) or not AT_FLOOR <= ended
                or ended <= written or not ended <= now - settle):
            return False
        act = _json(sdir / hooks.ACTIVITY)
        if act is not None and not (_num(act.get("at")) and act["at"] <= ended):
            return False
        cut: list = []
        held, stamp, stale = helper_hold(sdir, now, mono, self._first, settle, self.stale_call,
                                         cut)
        if held or stamp:                    # a call open, or the stamp under `settle`
            if not self._past_ceiling(sdir, now):
                return False
            stale = stale + [{**c, "ceiling": True} for c in cut]   # nw6b Y3: what it cut
        quiet = self.g.get(DRAFT_QUIET, DRAFT_QUIET_S)
        if draft_holds(sdir, now, quiet) and not self._past_ceiling(sdir, now):
            self._draft_hold = True          # sd1 fix 1: said in held.json, never the terminal
            return False
        self._stale = stale
        return True

    def _until(self, sdir: Path):
        """nw6b H2: the first confirmed mark plus `hold_max`, a wall-clock time; None with
        no ceiling (0, or a guards mapping that names none) or no moment."""
        hm = self.g.get(HOLD_MAX, 0)
        if not (_num(hm) and hm > 0):
            return None
        first = first_mark(sdir)
        return None if first is None else first + hm

    def _past_ceiling(self, sdir: Path, now: float) -> bool:
        """nw6b H2: past the ceiling the helper clause of `_ready` no longer holds."""
        until = self._until(sdir)
        return until is not None and now >= until

    # ---- the checks (§3.4, §3.5) --------------------------------------------------------

    def _checks(self, sdir: Path, sid: str, start: float, now: float,
                which: str = "abcde") -> str | None:
        """The first of checks (a) to (e) that holds the sitting, by its reason."""
        why = file_checks(sdir, sid, self._first_start.get(sid, start), which)
        if why is not None:
            return why
        if "c" in which and self._stop_file():
            return "stop-file"
        if "d" in which:
            count = self.budget.read(self.g, now)
            if count is None or count >= self.budget.limit:
                return "cap"
        if "e" in which and now - start < self.g["floor"]:
            return "floor"
        return None

    def _stop_file(self) -> bool:
        """A stop file counts when its mtime is at or after the chain's start (§3.5)."""
        return stop_file(self.state, self.name, self.started)

    def _decide(self, sid, start, rc, ended_by, held):
        """(reason, exit code, marker, count) at the child's exit; reason None restarts, and so
        does `floor` with a marker, once the floor has passed (`_before`)."""
        sdir = resolver.session_dir(self.state, sid)
        code = 0 if ended_by else _status(rc)
        if self._stopping():
            return ("hangup" if signal.SIGHUP in self.got else "terminated"), code, None, 0
        marker = _json(sdir / hooks.MARKER)
        if marker is None:
            return "no-marker", code, None, 0
        if not ended_by and rc != 0:
            return "crash", code, None, 0
        if held and held != "floor":         # as the last poll saw it; the floor is judged again
            return held, code, None, 0
        # Recheck the restart count even after our own signal.
        reason, marker, count = self._judge(sid, start, "bc" if ended_by else "abcde")
        return reason, code, marker, count

    def _judge(self, sid, start, which="abcde"):
        """(reason, marker, count) as the files, the guards and the clock stand now; the marker
        is None where the chain stops whatever the clock does. No helper's record and no draft
        is read: they hold the launcher's own end of a live sitting (`_ready`), and this one
        has exited."""
        sdir = resolver.session_dir(self.state, sid)
        if "e" in which:                     # the launcher's own end resolved before it
            self._resolve()                                  # §4: again before each restart
        marker = _json(sdir / hooks.MARKER)
        now = self.fx.now()
        reason = self._checks(sdir, sid, start, now, which)
        if reason not in (None, "floor"):
            return reason, None, 0
        count = self.budget.read(self.g, now)
        if count is None or count >= self.budget.limit:
            return "cap", None, 0
        return reason, marker, count

    # ---- the grace, the stop, the signals (§3.4, §3.7) ---------------------------------

    def _before(self, n: int, sid, start, reason, marker, count, cut: int):
        """(reason, marker, count) once the wait before a restart is over; reason None
        restarts. The grace, or under `floor` the rest of the floor (row
        s2-run-restart-sends-prompt R6 to R8), after which everything is judged again: a floor
        raised meanwhile is waited for too."""
        while True:
            until = start + self.g["floor"] if reason == "floor" else None
            reason = self._grace(n, marker["charter"], count + 1, cut, until)
            if reason is not None or until is None:
                return reason, marker, count
            cut = 0
            reason, marker, count = self._judge(sid, start)
            if reason != "floor" or marker is None:
                return reason, marker, count

    def _grace(self, n: int, charter_path, k: int, cut: int, until=None) -> str | None:
        # A Ctrl-C the child took is dropped; one after the child's exit ends the chain.
        self.got = ([s for s in self.got[:cut] if s not in (signal.SIGINT, signal.SIGQUIT)]
                    + self.got[cut:])
        now = self.fx.now()
        end, when = now + self.grace, f"in {self.grace:g} s"
        if until is not None:
            end = max(end, until)
            when = (f"at {_hhmm(end)}, in {math.ceil(end - now)} s, since no sitting restarts "
                    f"before the floor, {self.g['floor']:g} s from its start")
        self.fx.say(f"{self.name}: sitting {n} ended on RESPAWN ({charter_path}); restart {k} "
                    f"of {self.budget.limit} in 24 h {when}; touch "
                    f"{self.home / 'STOP'} or press Ctrl-C to end the chain")
        while True:
            took = self._halted()
            if took is not None:
                return took
            left = end - self.fx.now()
            if left <= 0:
                return None
            self.fx.sleep(min(self.poll, left))

    def _signalled(self) -> str | None:
        """The grace's stop by a signal: `interrupted`, `hangup` or `terminated`, or None."""
        if signal.SIGINT in self.got or signal.SIGQUIT in self.got:
            return "interrupted"
        if self._stopping():
            return "hangup" if signal.SIGHUP in self.got else "terminated"
        return None

    def _halted(self) -> str | None:
        """The grace's checks and reasons, read at each of its polls, and again during and
        right after the close's pass (R2's review fold, F1): a signal, else the stop file,
        else None."""
        return self._signalled() or ("stop-file" if self._stop_file() else None)

    def _stop(self, sid: str, reason: str, code: int, seconds: int) -> None:
        env = getattr(self, "env", {})
        entry = {"kind": "stop", "chain": self.name, "session": sid,
                 "profile": env.get("CLAUDE_SESSION_PROFILE") or None,
                 "repo": Path.cwd().name, "reason": reason, "exit_status": code,
                 "sitting_seconds": seconds, "restarts": self.restarts,
                 "launched": self.started}                   # rj1 A2
        quiet = reason == "hangup"                           # §3.7: nothing more to the tty
        try:
            self.fx.append(self.state, entry)
        except (OSError, ledger.LedgerError) as e:
            if not quiet:
                self.fx.say(f"{self.name}: the stop line was not written ({e})")
        if not quiet:
            try:
                left = gate.chain_count(self.state, self.name)
            except Exception:                            # noqa: BLE001
                left = 0
            if left:                                     # nw2 R4: no sitting takes them now
                self.fx.say(f"{self.name}: the chain's inbox still holds {left} gate "
                            f"{'line' if left == 1 else 'lines'}: "
                            f"{gate.chain_inbox(self.state, self.name)}")
            self.fx.say(f"{self.name}: the chain stopped ({reason}) after {self.restarts} "
                        "restart(s); to start it again:")
            self.fx.say(start_line(self.argv_again if self.restarts else self.argv,
                                   named_env(env, self.resolved)))

    def _stopping(self) -> bool:
        return signal.SIGHUP in self.got or signal.SIGTERM in self.got

    def _trap(self) -> dict:
        """§3.7: SIGINT and SIGQUIT only recorded (never SIG_IGN, which exec would pass
        on); SIGHUP and SIGTERM recorded and acted on."""
        def record(signum, frame):
            self.got.append(signum)
        old = {}
        for s in (signal.SIGINT, signal.SIGQUIT, signal.SIGHUP, signal.SIGTERM):
            try:
                old[s] = signal.signal(s, record)
            except (OSError, ValueError):                   # not the main thread
                pass
        return old

    def _untrap(self, old: dict) -> None:
        for s, h in old.items():
            try:
                signal.signal(s, h)
            except (OSError, ValueError, TypeError):
                pass
