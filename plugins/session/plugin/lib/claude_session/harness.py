"""What the harness costs a session (packet S49): `hooks.jsonl` and `claude_md_bytes`.

`plugin/hooks/run` exports the start in HOOK_T0 and `exec`s the tool as ever; `cli.cmd_hook`
pops it on entry and ends with `record_hook`, which appends `{"event","ms","exit"}` to
`<state>/hooks.jsonl`, and since row hk1-hook-log `sid` (the payload's id-shaped `session_id`,
else null), a helper's `agent`, and on PreCompact `trigger` and `blocked`, which `dispatch` notes
in ROW; no time, path, prompt or tool input (Amendment 1). `exit` is the tool's own, and `ms` runs from the shim's `date` to just before the append, so
interpreter teardown is not in it. Lost, and absent rather than wrong: a CLI older than the
plugin, an argparse refusal before the handler, an interpreter failure, a SIGKILL. A hook cut
at its wall says so (packet hk1): on SIGTERM its row reads exit 143, and at its own deadline,
HOOK_DEADLINE, half a second inside the wall, exit 124: a PreToolUse call is then denied (row
s2-hook-timeout-fail-closed), and any other event passes with no output.
`hooks.dispatch` calls `rotate` on every hook: at HOOKS_CAP or more the file becomes
`hooks.jsonl.1`, replacing the last, so the two hold at most twice the cap plus any line racing
the rename. `report --hooks` reads both. Nothing that decides reads any of this, and no failure
here ever reaches a hook.
"""
from __future__ import annotations

import functools
import json
import math
import os
import re
import stat
import sys
import time
from collections import deque
from pathlib import Path

from . import config
from .ledger import _columns

HOOKS = "hooks.jsonl"
HOOK_T0 = "AGENTIK_SESSION_HOOK_T0"     # the shim's start, in ns: read here and nowhere else
_T0 = re.compile(r"[0-9]{19}")
_EVENT = re.compile(r"[A-Za-z]+")
HOOKS_CAP = 1048576
# Row hk1-hook-log: what `hooks.dispatch` learns of the call for its row, cleared as each
# dispatch starts: `sid` and `agent` (id-shaped, else absent), on PreCompact `trigger` and
# `blocked`. `record_hook` reads it; a row with no note reads `"sid": null`.
ROW: dict = {}
_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")     # hooks._SID's shape: the session folders' names
PRE_TOOL = ("PreToolUse", "pre-tool-use")       # the event, as `hooks.HANDLERS` spells it
UNREAD_WALL = 5             # PreToolUse's wall where its declaration cannot be read
WALL_MAX = 86400            # a declared timeout past a day is no figure a timer is set by


def _declared_wall(path=Path(__file__).resolve().parents[2] / "hooks" / "hooks.json"):
    """Row s2-hook-timeout-fail-closed R2: the `timeout`, in seconds, this plugin's own hooks.json
    declares for PreToolUse, the least where it names several; UNREAD_WALL where the file or any
    of its figures cannot be read. No variable and no setting is asked (R4). Never raises."""
    try:
        with open(path, encoding="utf-8") as f:
            walls = [h["timeout"] for group in json.load(f)["hooks"]["PreToolUse"]
                     for h in group["hooks"]]
        if all(type(w) in (int, float) and 0 < w <= WALL_MAX for w in walls):
            return min(walls)
    except Exception:       # noqa: BLE001 - absent, malformed or too deep: the figure below
        pass
    return UNREAD_WALL


# Packet hk1 R1: each hook's wall, in seconds, as `plugin/hooks/hooks.json` gives its `timeout`
# (PreToolUse's is read from it; a test holds the rest equal), and the hook's own deadline, half
# a second inside it.
HOOK_WALL = {"SessionStart": 10, "PreToolUse": _declared_wall(), "PostToolUse": 5,
             "PostToolUseFailure": 5, "PostToolBatch": 5, "UserPromptSubmit": 5, "Stop": 5,
             "StopFailure": 5, "SessionEnd": 15, "PreCompact": 5, "PostModelSwitch": 5,
             "InstructionsLoaded": 5, "SubagentStop": 5, "SubagentStart": 5}
HOOK_MARGIN = 0.5
HOOK_DEADLINE = {e: w - HOOK_MARGIN for e, w in HOOK_WALL.items()}
CUT_DEADLINE = 124          # the hook's own deadline fired: the row's exit; the hook exits 0,
CUT_DENIED = 2              # but a PreToolUse hook denies the call and exits 2
CUT_GRACE = 0.25            # seconds a denial may take to write before the hook leaves without it
CUT_TERM = 143              # SIGTERM: the row's exit and the hook's
PROJECT_FILES = ("CLAUDE.md", os.path.join(".claude", "CLAUDE.md"), "CLAUDE.local.md")
MD_HOPS = 5                 # an import chain's depth, as Claude Code documents it
MD_MAX_FILES = 64           # a floor past this: the walk stops counting
MD_MAX_QUEUE = 1024         # imports queued, each path once: past this the figure is a floor
MD_READ_CAP = 1048576       # a file past this counts by its size and is not scanned
MD_SCAN_CAP = 2097152       # bytes scanned in all: past this a file counts by its size alone
_FENCE = re.compile(r"^\s*(```|~~~)")
_SPAN = re.compile(r"`[^`\n]*`")
_IMPORT = re.compile(r"(?:^|(?<=\s))@(\S+)")


def rotate(state) -> None:
    """Past the cap, the regular file becomes the one generation kept. Silent: never raises."""
    try:
        p = os.path.join(state, HOOKS)
        st = os.lstat(p)
        if stat.S_ISREG(st.st_mode) and st.st_size >= HOOKS_CAP:
            os.replace(p, p + ".1")
    except Exception:       # noqa: BLE001 - a measure never fails a hook
        pass


def take_t0(env) -> str | None:
    """The shim's start, out of the environment, so that nothing a hook spawns inherits it and
    no nested `hook` call writes a row from it. Never raises."""
    try:
        return env.pop(HOOK_T0, None)
    except Exception:       # noqa: BLE001 - a measure never fails a hook
        return None


def exit_status(code) -> int:
    """What Python exits with for `SystemExit(code)`: None is 0, an int is itself, the rest 1
    (and their text on stderr, which is Python's to print)."""
    if code is None:
        return 0
    return int(code) if isinstance(code, int) else 1


def _id(v):
    return v if isinstance(v, str) and _ID.fullmatch(v) else None


def note_call(event, payload) -> None:
    """Row hk1-hook-log: the call's ids, and a PreCompact's trigger with `blocked` false until
    its block is printed; a PreToolUse's `tool`, for a cut's denial alone and never in the row.
    ROW starts empty; never raises."""
    try:
        ROW.clear()
        ROW["sid"] = _id(payload.get("session_id"))
        if _id(payload.get("agent_id")):
            ROW["agent"] = payload["agent_id"]
        if event == "PreCompact":
            ROW["trigger"] = _id(payload.get("trigger"))
            ROW["blocked"] = False
        if event in PRE_TOOL:
            ROW["tool"] = payload.get("tool_name")
    except Exception:       # noqa: BLE001 - a measure never fails a hook
        pass


def note_blocked() -> None:
    """A PreCompact's block was printed; never raises."""
    try:
        if "blocked" in ROW:
            ROW["blocked"] = True
    except Exception:       # noqa: BLE001 - a measure never fails a hook
        pass


def _tail(flush) -> bytes:
    """The row's fields after `exit`: `,"sid":...` and the rest ROW holds. A cut row
    (`flush=False`) reads `blocked` false, since nothing it buffered is printed."""
    extra = {"sid": ROW.get("sid")}
    if ROW.get("agent") is not None:
        extra["agent"] = ROW["agent"]
    if "blocked" in ROW:
        extra["trigger"] = ROW.get("trigger")
        extra["blocked"] = bool(ROW["blocked"]) and flush
    return json.dumps(extra, separators=(",", ":"))[1:-1].encode()


def deadline(event) -> float:
    """The hook's own deadline in seconds; an event not in the map takes PreToolUse's."""
    return HOOK_DEADLINE.get(event, HOOK_DEADLINE["PreToolUse"])


def measured(t0) -> bool:
    """A start `record_hook` takes: the shim's 19 digits."""
    return isinstance(t0, str) and _T0.fullmatch(t0) is not None


def remaining(event, t0) -> float:
    """Seconds from now to the hook's own deadline, above zero. A PreToolUse's runs from the
    shim's start where that is valid (row s2-hook-timeout-fail-closed R8), and a start ahead of
    the clock adds nothing to it (R4); every other's runs from now."""
    left = deadline(event)
    if event in PRE_TOOL and measured(t0):
        left -= max(time.time_ns() - int(t0), 0) / 1e9
    return max(left, 0.001)


def record_hook(t0, event, code, env, flush=True) -> None:
    """The hook's row, the last thing on its path. Nothing here moves the exit, stdout or stderr,
    or raises; any failure writes nothing and says nothing. No row for a start that is not 19
    ASCII digits or reads ahead of the clock, an event that is not letters, or a code no exit
    status can hold. Stdout is flushed first: teardown's flush of a closed stdout turns the exit
    into 120, so a flush that fails here writes no row, and teardown fails as it would have.
    Regular files only, and no link followed (`lstat`'s semantics, race-free): a dangling link,
    a link to a file, a FIFO, a directory or an absent state folder write nothing, make nothing.
    A cut hook (hk1) passes `flush=False`: what it had buffered is never printed."""
    try:
        if not (measured(t0)
                and isinstance(event, str) and _EVENT.fullmatch(event)
                and type(code) is int and 0 <= code <= 255):
            return
        if flush and sys.stdout is not None:
            sys.stdout.flush()
        ms = (time.time_ns() - int(t0)) // 1000000
        if ms < 0:
            return
        fd = os.open(os.path.join(config.state_dir(env), HOOKS),
                     os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
                     | os.O_CLOEXEC, 0o600)
        try:
            if stat.S_ISREG(os.fstat(fd).st_mode):
                os.write(fd, b'{"event":"%s","ms":%d,"exit":%d,%s}\n'
                         % (event.encode(), ms, code, _tail(flush)))
        finally:
            os.close(fd)
    except Exception:       # noqa: BLE001 - a measure never fails a hook
        pass
    finally:
        ROW.clear()         # hk1-hook-log: one call's note, never the next's


def _whole(v) -> bool:
    return type(v) is int


def _read_regular(path, flags=0) -> bytes | None:
    """A regular file's bytes, else None: gone, denied, a directory, a FIFO (never blocks on
    one). Never raises for any of these."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC | flags)
    except (OSError, ValueError):
        return None
    try:
        with os.fdopen(fd, "rb") as f:
            return f.read() if stat.S_ISREG(os.fstat(fd).st_mode) else None
    except OSError:
        return None


def read_hooks(state) -> list[dict]:
    """The rows of both generations, oldest first, from regular files and through no link;
    anything that is not a row is skipped, a line too deep to parse among them."""
    out = []
    for name in (HOOKS + ".1", HOOKS):
        data = _read_regular(os.path.join(state, name), os.O_NOFOLLOW)
        if data is None:
            continue
        for raw in data.decode(errors="replace").splitlines():
            try:
                d = json.loads(raw)
            except (ValueError, RecursionError):
                continue
            if (isinstance(d, dict) and isinstance(d.get("event"), str) and d["event"]
                    and _whole(d.get("ms")) and d["ms"] >= 0 and _whole(d.get("exit"))):
                out.append({"event": d["event"], "ms": d["ms"], "exit": d["exit"]})
    return out


def _rank(ordered: list, q: float):
    """The nearest-rank percentile of a sorted list."""
    return ordered[max(math.ceil(q * len(ordered)), 1) - 1]


def hook_stats(rows: list[dict]) -> dict:
    """`{event: {count, p50, p95, nonzero}}`, events in name order, in whole ms."""
    by = {}
    for r in rows:
        by.setdefault(r["event"], []).append(r)
    out = {}
    for event in sorted(by):
        ms = sorted(r["ms"] for r in by[event])
        out[event] = {"count": len(ms), "p50": _rank(ms, .50), "p95": _rank(ms, .95),
                      "nonzero": sum(r["exit"] != 0 for r in by[event])}
    return out


def hooks_table(stats: dict) -> str:
    if not stats:
        return "hooks.jsonl: no rows"
    return _columns(("event", "count", "p50_ms", "p95_ms", "nonzero"),
                    [(e, str(s["count"]), str(s["p50"]), str(s["p95"]), str(s["nonzero"]))
                     for e, s in stats.items()])


def cut_stats(rows: list[dict]) -> dict:
    """Packet hk1 R2: `{event: {"124": n, "143": n}}` for each event with a cut row, in name
    order: 124 its own deadline, 143 SIGTERM."""
    out = {}
    for r in rows:
        if r["exit"] in (CUT_DEADLINE, CUT_TERM):
            c = out.setdefault(r["event"], {str(CUT_DEADLINE): 0, str(CUT_TERM): 0})
            c[str(r["exit"])] += 1
    return {e: out[e] for e in sorted(out)}


def cut_line(cut: dict) -> str | None:
    """The one line `report --hooks` prints after its table when a hook was cut, else None."""
    if not cut:
        return None
    return "cut: " + "; ".join(f"{e} {c['124']} at the deadline (124), {c['143']} by TERM (143)"
                               for e, c in cut.items())


def claude_md_stats(rows: list[dict]) -> dict | None:
    """Over the ledger rows that carry `claude_md_bytes`: the newest, its session, p50, max,
    how many. None when none does (a row before S49, or a null)."""
    have = [r for r in rows if _whole(r.get("claude_md_bytes"))]
    if not have:
        return None
    sizes = sorted(r["claude_md_bytes"] for r in have)
    return {"newest": have[-1]["claude_md_bytes"], "session": have[-1].get("session"),
            "p50": _rank(sizes, .50), "max": sizes[-1], "rows": len(have)}


def claude_md_line(rows: list[dict], since=None) -> str:
    """Over the rows `since` left: a period with no row is not a period whose rows lack the key."""
    s = claude_md_stats(rows)
    within = f" since {since}" if since else ""
    if s is None:
        if not rows:
            return f"claude_md_bytes: no ledger row{within}"
        return (f"claude_md_bytes: no row{within} carries it, of {len(rows)}" if since
                else "claude_md_bytes: no row carries it")
    return (f"claude_md_bytes{within}: newest {s['newest']} ({str(s['session'] or '')[:8]}), "
            f"p50 {s['p50']}, max {s['max']}, {s['rows']} rows")


def _imports(path: str, text: str, home: str):
    """The `@` targets of one file, outside code spans and fences, resolved: `~/` from home,
    an absolute path as it stands, any other from the importing file's directory."""
    base, fenced = os.path.dirname(path), False
    for line in text.splitlines():
        if _FENCE.match(line):
            fenced = not fenced
            continue
        if fenced or "@" not in line:
            continue
        for t in _IMPORT.findall(_SPAN.sub("", line)):
            yield os.path.join(home, t[2:]) if t.startswith("~/") else os.path.join(base, t)


def _walk(cwd: str, env) -> int:
    """Breadth first, so a path's first hop is its least and queuing it once loses nothing. The
    caps are the floor's: past MD_MAX_FILES, MD_MAX_QUEUE or MD_SCAN_CAP the figure undercounts,
    as it does for a file it cannot read, which Claude Code cannot load either. The caps hold a
    tree's worst far inside SessionEnd's 15 s (packet S49, Amendment 1)."""
    home = env.get("HOME") or str(Path.home())
    roots = [os.path.join(env.get("CLAUDE_CONFIG_DIR") or os.path.join(home, ".claude"), "CLAUDE.md")]
    d = os.path.abspath(cwd)
    while True:
        roots += [os.path.join(d, name) for name in PROJECT_FILES]
        up = os.path.dirname(d)
        if up == d:
            break
        d = up
    queue, queued = deque((p, 0) for p in roots), set(roots)
    seen, imported, scanned = {}, 0, 0
    while queue and len(seen) < MD_MAX_FILES:
        path, hop = queue.popleft()
        real = os.path.realpath(path)
        if real in seen or not os.path.isfile(real):       # a FIFO is never opened
            continue
        size = os.stat(real).st_size
        if size > MD_READ_CAP or scanned + size > MD_SCAN_CAP:
            seen[real] = size
            continue
        data = _read_regular(real)
        if data is None or b"\0" in data:                  # denied, or not text: none loads
            continue
        seen[real] = size
        scanned += size
        if hop >= MD_HOPS:
            continue
        for t in _imports(path, data.decode(errors="replace"), home):
            if imported >= MD_MAX_QUEUE:
                break
            if t not in queued:
                queued.add(t)
                imported += 1
                queue.append((t, hop + 1))
    return sum(seen.values())


def stated_limits(sdir) -> tuple[list | None, str | None]:
    """The ledger's `rate_limits` and `rate_limits_at`, by measure's own reader: a copy, which
    nothing that decides reads, so hooks.py still names no measure (M2's criterion 3, mod-r1
    §7.3's amendment). Imported here: measure imports hooks, which imports this module."""
    from . import measure
    return measure.stated_limits(sdir)


def claude_md_bytes(cwd, env) -> int | None:
    """The on-disk bytes of the CLAUDE.md files a session at `cwd` loads, each once by real
    path, as they stand at the call: the user's (under CLAUDE_CONFIG_DIR, else ~/.claude); each
    of PROJECT_FILES in `cwd` and every ancestor; their `@` imports, to MD_HOPS hops. Not
    counted: managed policy, `.claude/rules/`, a subdirectory's file that loads on demand, auto
    memory, `--add-dir`, a plugin's or a hook's context, or a file it cannot read: the rest still
    count. None with no usable `cwd` or on any other failure; it never raises."""
    try:
        if not isinstance(cwd, str) or not os.path.isabs(cwd) or not os.path.isdir(cwd):
            return None
        return _walk(cwd, env)
    except Exception:       # noqa: BLE001 - a measure never loses the ledger's row
        return None


# Packet b1 R7: the session's effort for its ledger row. The launch line's `--effort` (`flag`),
# read from the nearest `claude` ancestor's argv; else the settings' `modelSettings[<model>]
# .effortLevel`, local, project then user, else their top-level `effortLevel` (`settings`);
# else (None, None). A value outside EFFORTS is no value. A mid-session `/effort` is not seen.
EFFORTS = ("low", "medium", "high", "xhigh", "max")
ANCESTOR_HOPS = 8           # the hook's parents to the claude process: a shell or two
PS = "/bin/ps"              # by full path: no PATH entry chooses what reads the tree
PS_WALL = 2.0               # seconds for the whole walk


def _ps(pid: int) -> tuple[int, str] | None:
    """(ppid, args) of one process, None when ps cannot say."""
    import subprocess
    try:
        p = subprocess.run([PS, "-o", "ppid=", "-o", "args=", "-p", str(int(pid))],
                           capture_output=True, text=True, timeout=PS_WALL)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    parts = p.stdout.strip().split(None, 1) if p.returncode == 0 else []
    if not parts or not parts[0].isdigit():
        return None
    return int(parts[0]), parts[1] if len(parts) > 1 else ""


def claude_argv(ps=None, pid=None) -> list[str] | None:
    """The nearest ancestor whose argv[0] is named `claude`, its argv split on whitespace;
    None past ANCESTOR_HOPS, at pid 1, on a loop, after PS_WALL, or when ps cannot say."""
    got = _claude(ps, pid)
    return None if got is None else got[1]


def claude_process(ps=None, pid=None) -> int | None:
    """lr3 A1: that ancestor's process id, or None."""
    got = _claude(ps, pid)
    return None if got is None else got[0]


ABOVE_HOPS = 64             # rs2 R4: a walk to pid 1 from the session's claude; past it, unread


def claude_above(pid, ps=None) -> bool | None:
    """rs2-service-profile R4: whether a process named `claude` is among the ancestors of
    `pid`, the session's own `claude`: True at the first met, False at pid 1 with none met,
    None where the table cannot be read (ps cannot say, a loop, past ABOVE_HOPS or PS_WALL)."""
    if ps is None and _WALK is not None:
        key = ("above", pid)
        if key not in _WALK:
            _WALK[key] = _above(_ps, pid)
        return _WALK[key]
    return _above(ps or _ps, pid)


def _above(ps, pid) -> bool | None:
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
        return None
    seen, began = {pid}, time.monotonic()
    got = ps(pid)
    if not got:
        return None
    pid = got[0]
    for _ in range(ABOVE_HOPS):
        if not isinstance(pid, int) or isinstance(pid, bool) or pid < 0:
            return None
        if pid <= 1:
            return False
        if pid in seen or time.monotonic() - began > PS_WALL:
            return None
        seen.add(pid)
        got = ps(pid)
        if not got:
            return None
        ppid, args = got
        argv = str(args).split()
        if argv and os.path.basename(argv[0]) == "claude":
            return True
        pid = ppid
    return None


_WALK = None                # one hook run's memo: the walk under "claude", a start time by its pid


def one_walk(fn):
    """rj1's review 1, F2: the process tree is read once while `fn`, a hook's handler, runs:
    the nearest `claude` and each process's start time are kept for that run alone."""
    @functools.wraps(fn)
    def run(*a, **kw):
        global _WALK
        was, _WALK = _WALK, {} if _WALK is None else _WALK
        try:
            return fn(*a, **kw)
        finally:
            _WALK = was
    return run


def _claude(ps, pid) -> tuple[int, list[str]] | None:
    if ps is None and pid is None and _WALK is not None:
        if "claude" not in _WALK:
            _WALK["claude"] = _climb(ps, pid)
        return _WALK["claude"]
    return _climb(ps, pid)


def _climb(ps, pid) -> tuple[int, list[str]] | None:
    ps = ps or _ps
    pid = os.getppid() if pid is None else pid
    seen, began = set(), time.monotonic()
    for _ in range(ANCESTOR_HOPS):
        if not isinstance(pid, int) or pid <= 1 or pid in seen:
            return None
        if time.monotonic() - began > PS_WALL:
            return None
        seen.add(pid)
        got = ps(pid)
        if not got:
            return None
        ppid, args = got
        argv = str(args).split()
        if argv and os.path.basename(argv[0]) == "claude":
            return pid, argv
        pid = ppid
    return None


# r1 F2: what claude reads after an option before `--effort` (as chain.py's tables): nothing
# after a bare one, one word after a valued one, one not starting with `-` after an optional
# one, every non-option word after a list. ps joins argv with spaces, so a multi-word value or
# the launch prompt arrives as several words; the first positional word ends the walk.
_BARE_OPTS = frozenset({
    "-p", "--print", "-c", "--continue", "--fork-session", "--verbose", "--strict-mcp-config",
    "--dangerously-skip-permissions", "--allow-dangerously-skip-permissions",
    "--include-partial-messages", "--replay-user-messages", "--no-session-persistence",
    "--ide", "--disable-slash-commands", "--chrome", "--no-chrome", "--mcp-debug",
    "-v", "--version", "-h", "--help"})
_VALUED_OPTS = frozenset({
    "--model", "--fallback-model", "--permission-mode", "--settings", "--setting-sources",
    "--session-id", "--append-system-prompt", "--append-system-prompt-file", "--system-prompt",
    "--system-prompt-file", "--system-prompt-snapshot", "--name", "--output-format",
    "--input-format", "--json-schema", "--max-budget-usd", "--max-turns", "--agent", "--agents",
    "--permission-prompt-tool", "--plugin-dir"})
_OPTIONAL_OPTS = frozenset({"-r", "--resume", "-d", "--debug", "-w", "--worktree", "--from-pr"})
_LIST_OPTS = frozenset({"--tools", "--allowedTools", "--allowed-tools", "--disallowedTools",
                        "--disallowed-tools", "--add-dir", "--mcp-config", "--betas"})


def flag_effort(argv) -> str | None:
    """The last `--effort X` or `--effort=X` among the options of argv (argv[0] the
    program), before the first positional word, as claude takes it (r2: `launch.build` puts
    the config's flag first and the caller's after it). None when there is none, when any
    `--effort` has no level, or where the walk cannot tell an option's words from the prompt's
    (an option not in the tables above; a second word after a list option), even after a valid
    one, since a later flag may sit past the point it cannot read."""
    words = [str(a) for a in (argv or [])[1:]]
    i, seen, lst = 0, None, False
    while i < len(words):
        a = words[i]
        after_list, lst = lst, False
        if a == "--effort":
            if not (i + 1 < len(words) and words[i + 1] in EFFORTS):
                return None
            seen, i = words[i + 1], i + 2
            continue
        if a.startswith("--effort="):
            seen = a.split("=", 1)[1]
            if seen not in EFFORTS:
                return None
            i += 1
            continue
        if a == "--" or not a.startswith("-") or a == "-":
            return None if after_list else seen    # positional; a list's second word: no telling
        if a.startswith("--") and "=" in a:
            pass                        # its value is its own
        elif a in _BARE_OPTS:
            pass
        elif a in _VALUED_OPTS:
            i += 1
        elif a in _OPTIONAL_OPTS:
            i += 1 if i + 1 < len(words) and not words[i + 1].startswith("-") else 0
        elif a in _LIST_OPTS:
            i, lst = i + 1, True        # its first word; a second ends the walk above
        else:
            return None                 # an option the walk cannot read
        i += 1
    return seen


def settings_effort(cwd, env, model) -> str | None:
    """The settings' effort for `model`, else their top-level one; None when neither is set."""
    from . import rules
    here = cwd if isinstance(cwd, str) and os.path.isabs(cwd) else None
    docs = rules._settings(env, here)
    names = [m for m in (model, str(model or "").split("[", 1)[0]) if isinstance(m, str) and m]
    for _, doc in docs:
        ms = doc.get("modelSettings")
        for name in names if isinstance(ms, dict) else ():
            v = ms.get(name).get("effortLevel") if isinstance(ms.get(name), dict) else None
            if v in EFFORTS:
                return v
    for _, doc in docs:
        if doc.get("effortLevel") in EFFORTS:
            return doc["effortLevel"]
    return None


def session_effort(cwd, env, model, ps=None) -> tuple[str | None, str | None]:
    """(effort, effort_from): `flag`, `settings`, or (None, None). Never raises."""
    try:
        v = flag_effort(claude_argv(ps))
        if v:
            return v, "flag"
        v = settings_effort(cwd, env, model)
        return (v, "settings") if v else (None, None)
    except Exception:       # noqa: BLE001 - a measure never loses the ledger's row
        return None, None
