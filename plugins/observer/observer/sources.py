"""The sources, all read-only (observer-r1 section 3.2).

Pure readers: each takes paths or text and returns dicts, and none decides a
verdict. Every child goes through `guard.run`, every transcript read through
`guard.read_tail` or, for the newest wake call, `guard.read_back`;
nothing here writes. `gather` joins the readers into one dict
per session, the input `verdict.decide` reads.

Times are epoch floats. A file that is absent reads None; a file that is present
but unreadable or misshapen reads None and adds `{path, what}` to the session's
`errors`, which the verdict and the record name.
"""
from collections import deque
import datetime
import glob
import json
import math
import os
import re
import threading
import time

from observer import guard, roots

ZONES = ("clear", "notice", "wind-down", "reserve", "exhausted")
STAMPS = ("activity.json", "helper-activity.json", "turn-ended.json")
UNTIMED = ("api-request-blob", "last-prompt", "mode", "permission-mode", "atis-latch",
           "file-history-snapshot", "ai-title", "cost-state")
AGENTS = "agentik-agents"
LSOF = "lsof"
HARNESS = "agentik-harness"
PS_ARGV = ["ps", "-axo", "pid,ppid,etime,command"]
PS_TTY_ARGV = ["ps", "-axo", "pid,tty"]
PS_CPU_ARGV = ["ps", "-axo", "pid,ppid,%cpu,comm"]
HARNESS_REFRESH_ARGV = ["agentik-harness", "band", "--refresh", "--json"]
AGY_USAGE_ARGV = ["agy", "usage", "--json"]
LSOF_TIMEOUT = 0.5
USAGE_REFRESH_TIMEOUT = 8
SEVEN_DAYS_SECONDS = 7 * 86400
# the spec tool's two reads of a checkout, each `--repo <top>` (packet ob8-spec-moves R2)
SPEC = "agentik-spec"
SPEC_CHECK_ARGV = [SPEC, "status", "--check", "--json", "--repo"]
SPEC_STATUS_ARGV = [SPEC, "status", "--json", "--repo"]
SPEC_CHECK_SCHEMA = "agentik.spec.status-check/1"
SPEC_STATUS_SCHEMA = "agentik.spec.status/1"
SPEC_TIMEOUT = 2
SPEC_LOOK_S = 4
SPEC_CHECKOUTS = 12

# claude's options that take the next word as their value; any other option is a flag
CLAUDE_VALUED = ("--session-id", "--resume", "-r", "--model", "--permission-mode", "--settings",
                 "--add-dir", "--plugin-dir", "--append-system-prompt", "--system-prompt",
                 "--mcp-config", "--allowedTools", "--allowed-tools", "--disallowedTools",
                 "--disallowed-tools", "--agents", "--agent", "--fallback-model",
                 "--output-format", "--input-format", "--max-turns", "--setting-sources",
                 "--betas", "--name")
AGY_VALUED = ("--resume", "-r", "--conversation-id", "--session-id", "--model", "-m",
              "--add-dir", "--cwd", "--workspace", "--project-id", "--environment-id",
              "--output-format", "--input-format", "--permission-mode", "--settings")
AUGGIE_VALUED = ("--session-id", "--conversation-id", "--resume", "-r", "--model", "-m",
                 "--workspace", "--workspace-root", "--cwd", "--add-dir",
                 "--output-format", "--input-format", "--print-file")
AUGGIE_NON_SESSION_FLAGS = frozenset({"--version", "-v", "--help", "-h"})
AUGGIE_NON_SESSION_SUBCMDS = frozenset({"login", "logout", "mcp"})
# Auggie ships as a Node script, so `ps` shows `node [node flags] <path>/auggie ...`.
NODE_PROG = re.compile(r"^node(js|\d+)?$")
# A node flag whose value is the next word: the search for the script ends at it.
NODE_VALUED_FLAGS = frozenset({"-e", "--eval", "-p", "--print", "-r", "--require", "--import",
                               "--loader", "-C", "--conditions"})
AUGGIE_PACKAGE_PART = "/@augmentcode/auggie/"
AGY_MARKS = ("OK", "CHECKPOINT", "RESPAWN")
AGY_WAITING_STATUSES = ("WAITING", "WAITING_FOR_USER", "WAITING_APPROVAL", "PENDING_APPROVAL", "PENDING")
AGY_APPROVAL_STATUSES = ("WAITING_FOR_USER", "WAITING_APPROVAL", "PENDING_APPROVAL")
AGY_RATE_LIMIT_RE = re.compile(r"rate[_\s-]?limit|quota|429|resource[_\s-]?exhausted|usage[_\s-]?limit",
                               re.IGNORECASE)
AGY_CLAUDE_BUCKET_RE = re.compile(r"claude|opus|sonnet|haiku|gpt|3p|\bo[134](?:-|\b)", re.IGNORECASE)
SID = re.compile(r"^[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$")
GLOB_WORD = re.compile(r"\S*\*\S*")
CLAUDE_NON_SESSION_FLAGS = frozenset({"--chrome-native-host", "--version", "-v", "--help", "-h"})
CLAUDE_NON_SESSION_SUBCMDS = frozenset({"mcp", "plugin", "auth", "update", "doctor"})
GATE_ID_RE = re.compile(r"^\d{8}-\d{6}-[1-9]\d{0,11}$")


# ---- time ------------------------------------------------------------------

EPOCH_MAX = 253402300799  # 9999-12-31T23:59:59Z, the last second `iso` can write


def epoch(value):
    """A finite number within 0 to EPOCH_MAX as an epoch float; None otherwise.

    An `at` or `ts` outside that range (a millisecond epoch, `1e300`) is
    misshapen: read as absent, it can never reach `iso` or `hhmm`.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except OverflowError:
        return None
    if value != value or not 0 <= value <= EPOCH_MAX:
        return None
    return value


def parse_iso(text):
    """An ISO 8601 time as an epoch float; None when it is not one. A time
    without a zone is read as UTC."""
    if not isinstance(text, str) or not text:
        return None
    try:
        when = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (ValueError, RecursionError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=datetime.timezone.utc)
    return epoch(when.timestamp())


def iso(at):
    """An epoch as `YYYY-MM-DDTHH:MM:SSZ`, UTC; None for None or an epoch out of range."""
    at = epoch(at)
    if at is None:
        return None
    when = datetime.datetime.fromtimestamp(at, datetime.timezone.utc)
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def etime_seconds(text):
    """`ps`'s elapsed time, `[[dd-]hh:]mm:ss`, in seconds; None when misshapen."""
    days = 0
    if "-" in text:
        head, text = text.split("-", 1)
        if not head.isdigit():
            return None
        days = int(head)
    parts = text.split(":")
    if not 2 <= len(parts) <= 3 or not all(p.isdigit() for p in parts):
        return None
    seconds = 0
    for part in parts:
        seconds = seconds * 60 + int(part)
    return days * 86400 + seconds


def natural(name):
    """A sort key that orders `2026-10-16-10` after `2026-10-16-9`."""
    return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.split(r"(\d+)", name)]


# ---- files -----------------------------------------------------------------

def _read_text(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def read_json(path, errors=None):
    """A JSON file's value; None when absent, or unreadable or misshapen (noted)."""
    try:
        text = _read_text(path)
    except FileNotFoundError:
        return None
    except OSError as exc:
        if errors is not None:
            errors.append({"path": path, "what": "unreadable: %s" % (exc.strerror or exc)})
        return None
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        if errors is not None:
            errors.append({"path": path, "what": "misshapen: not JSON"})
        return None


def _mtime(path):
    try:
        return os.stat(path).st_mtime
    except OSError:
        return None


def _born(path, names):
    """The earliest time a state directory shows: its birth time where the platform keeps one, and
    the mtimes of the directory and its entries. A stampless directory's age is read from it (nice-1
    ruling 2); None when nothing can be stat'ed."""
    times = []
    for target in [path] + [os.path.join(path, n) for n in names]:
        try:
            st = os.lstat(target)
        except OSError:
            continue
        times.append(st.st_mtime)
        if target == path and getattr(st, "st_birthtime", None):
            times.append(st.st_birthtime)
    return min(times) if times else None


def _stamp(path, errors, keys=("at",)):
    """A one-line stamp `{..., "at": <epoch float>}`; None when absent or misshapen."""
    value = read_json(path, errors)
    if value is None:
        return None
    if not isinstance(value, dict) or not all(epoch(value.get(k)) is not None for k in keys):
        errors.append({"path": path, "what": "misshapen: no epoch %s" % "/".join(keys)})
        return None
    return value


# ---- processes -------------------------------------------------------------

def _node_auggie(words):
    """The arguments after the script when `words` (a `node` process's, its program dropped) run Auggie, else None."""
    for i, word in enumerate(words):
        if word in NODE_VALUED_FLAGS:
            return None
        if word.startswith("-"):
            continue
        if os.path.basename(word) == "auggie" or AUGGIE_PACKAGE_PART in word:
            return words[i + 1:]
        return None
    return None


def _cli_args(words, valued):
    """(options, prompt) of a claude or agy command line after its program word."""
    options, i = {}, 0
    while i < len(words):
        word = words[i]
        if not word.startswith("-") or word == "-":
            break
        if "=" in word and word.startswith("--"):
            name, value = word.split("=", 1)
            options[name] = value
            i += 1
        elif word in valued and i + 1 < len(words):
            value = words[i + 1]
            if word in ("--resume", "-r") and not SID.match(value):
                options[word] = None
                i += 1
            else:
                options[word] = value
                i += 2
        else:
            options[word] = True
            i += 1
    return options, " ".join(words[i:])


def _claude_args(words):
    """(options, prompt) of a claude command line after its program word."""
    return _cli_args(words, CLAUDE_VALUED)


def _launcher(words):
    """The respawn launcher's facts when the command is one: its form, `--chain`, `--profile`
    and `args`, the text after its `--` (claude's own words; None without any)."""
    names = [os.path.basename(w) for w in words]
    form = None
    for i, name in enumerate(names):
        if name == "agentik-session" and "run" in names[i + 1:i + 2]:
            form, rest = "agentik-session run", words[i + 2:]
            break
        if name == "-m" and words[i + 1:i + 3] == ["claude_session", "run"]:
            form, rest = "python -m claude_session run", words[i + 3:]
            break
    if form is None:
        return None
    chain, profile, args = None, None, None
    for i, word in enumerate(rest):
        if word == "--":
            args = " ".join(rest[i + 1:]) or None
            break
        if word == "--chain" and i + 1 < len(rest):
            chain = rest[i + 1]
        elif word.startswith("--chain="):
            chain = word.split("=", 1)[1]
        elif word == "--profile" and i + 1 < len(rest):
            profile = rest[i + 1]
    return {"form": form, "chain": chain, "profile": profile, "args": args}


def loop_glob(prompt):
    """The charter glob a `/loop` prompt names, as written; None without one."""
    if not prompt or not prompt.startswith("/loop"):
        return None
    for word in GLOB_WORD.findall(prompt):
        word = word.strip("`'\".,;:()")
        if word.endswith(".md"):
            return word
    return None


def processes(ps_text):
    """The `ps -axo pid,ppid,etime,command` listing, read: one dict per process.

    Each: `pid`, `ppid`, `elapsed` (seconds), `command`, and `claude` (whether its
    program is `claude`; a shell whose text merely holds `claude --session-id` is
    not one). A claude process also has `sid` (from `--session-id` or `--resume`,
    None without one), `model`, `resumed`, `prompt` (the first prompt), `loop`
    (the prompt when it is a `/loop` line), `glob` (the charter glob it names)
    and `launcher` (the respawn launcher's facts when it is the parent: `pid`,
    `form`, `chain`, `profile`, `args`).
    """
    rows = []
    for line in ps_text.splitlines():
        parts = line.split(None, 3)
        if len(parts) < 4 or not parts[0].isdigit() or not parts[1].isdigit():
            continue
        rows.append({"pid": int(parts[0]), "ppid": int(parts[1]),
                     "elapsed": etime_seconds(parts[2]), "command": parts[3],
                     "claude": False, "agy": False, "auggie": False})
    by_pid = {row["pid"]: row for row in rows}
    for row in rows:
        words = row["command"].split()
        prog = os.path.basename(words[0])
        args = words[1:]
        if NODE_PROG.match(prog):
            node_args = _node_auggie(args)
            if node_args is not None:
                prog, args = "auggie", node_args
        if prog == "claude":
            options, prompt = _claude_args(words[1:])
            first_word = prompt.split()[0] if prompt else ""
            if any(flag in options for flag in CLAUDE_NON_SESSION_FLAGS):
                continue
            if (first_word in CLAUDE_NON_SESSION_SUBCMDS
                    and "-p" not in options and "--print" not in options
                    and not any(k in options for k in ("--session-id", "--resume", "-r"))):
                continue
            sid = options.get("--session-id") or options.get("--resume") or options.get("-r")
            parent = by_pid.get(row["ppid"])
            launcher = _launcher(parent["command"].split()) if parent else None
            if launcher:
                launcher["pid"] = parent["pid"]
            model = options.get("--model")
            add_dir = options.get("--add-dir")
            row.update({"claude": True, "sid": sid if isinstance(sid, str) and SID.match(sid) else None,
                        "model": model if isinstance(model, str) else None,
                        "bare": "--bare" in options,
                        "add_dir": add_dir if isinstance(add_dir, str) and add_dir else None,
                        "resumed": "--resume" in options or "-r" in options,
                        "prompt": prompt, "loop": prompt if prompt.startswith("/loop") else None,
                        "glob": loop_glob(prompt), "launcher": launcher})
        elif prog == "agy":
            options, prompt = _cli_args(words[1:], AGY_VALUED)
            sid = (options.get("--conversation-id") or options.get("--session-id")
                   or options.get("--resume") or options.get("-r"))
            model = options.get("--model") or options.get("-m")
            proc_cwd = options.get("--cwd") or options.get("--workspace") or options.get("--add-dir")
            row.update({"agy": True, "sid": sid if isinstance(sid, str) and SID.match(sid) else None,
                        "model": model if isinstance(model, str) else None,
                        "cwd": proc_cwd if isinstance(proc_cwd, str) and proc_cwd else None,
                        "resumed": "--resume" in options or "-r" in options,
                        "prompt": prompt, "loop": None, "glob": None, "launcher": None})
        elif prog == "auggie":
            options, prompt = _cli_args(args, AUGGIE_VALUED)
            first_word = prompt.split()[0] if prompt else ""
            if any(flag in options for flag in AUGGIE_NON_SESSION_FLAGS):
                continue
            if (first_word in AUGGIE_NON_SESSION_SUBCMDS
                    and "-p" not in options and "--print" not in options
                    and not any(k in options for k in ("--session-id", "--conversation-id", "--resume", "-r"))):
                continue
            sid = (options.get("--session-id") or options.get("--conversation-id")
                   or options.get("--resume") or options.get("-r"))
            model = options.get("--model") or options.get("-m")
            proc_cwd = (options.get("--workspace") or options.get("--workspace-root")
                        or options.get("--cwd") or options.get("--add-dir"))
            row.update({"auggie": True,
                        "sid": sid if isinstance(sid, str) and sid and "/" not in sid else None,
                        "model": model if isinstance(model, str) else None,
                        "cwd": proc_cwd if isinstance(proc_cwd, str) and proc_cwd else None,
                        "resumed": "--resume" in options or "-r" in options,
                        "prompt": prompt, "loop": None, "glob": None, "launcher": None})
    return rows


# ---- the session plugin's root ---------------------------------------------

def session_dir(root, sid):
    """One session's state directory, every stamp as an epoch float or None.

    Keys: `dir`, `exists`, `readable`, `errors`, `activity`, `helper_activity`,
    `turn_ended`, `calls` (one `{path, at, agent, description}` per open helper call), `limited`,
    `respawn`, `charter_path`, `meter` (with `ts_at` and `started_at`),
    `request`, `respawn_config` (`resolved.json`'s `session.respawn`), and `born` (`_born`, the
    directory's earliest time) when it holds no stamp file.
    """
    path = os.path.join(root, "sessions", sid)
    out = {"sid": sid, "dir": path, "exists": os.path.isdir(path), "readable": False,
           "errors": [], "activity": None, "helper_activity": None, "turn_ended": None,
           "calls": [], "limited": None, "respawn": None, "charter_path": None, "meter": None,
           "request": None, "respawn_config": None, "born": None}
    if not out["exists"]:
        return out
    try:
        names = os.listdir(path)
    except OSError as exc:
        out["errors"].append({"path": path, "what": "unreadable: %s" % (exc.strerror or exc)})
        return out
    out["readable"] = True
    errors = out["errors"]
    join = lambda name: os.path.join(path, name)  # noqa: E731
    out["activity"] = _stamp(join("activity.json"), errors)
    out["helper_activity"] = _stamp(join("helper-activity.json"), errors)
    out["turn_ended"] = _stamp(join("turn-ended.json"), errors)
    out["limited"] = _stamp(join("limited.json"), errors)
    out["respawn"] = _stamp(join("respawn.json"), errors, keys=("written",))
    if not (out["activity"] or out["helper_activity"] or out["turn_ended"]):
        out["born"] = _born(path, names)
    charter = read_json(join("charter.json"), errors)
    if isinstance(charter, dict) and isinstance(charter.get("path"), str):
        out["charter_path"] = charter["path"]
    elif charter is not None:
        errors.append({"path": join("charter.json"), "what": "misshapen: no path"})
    meter = read_json(join("meter.json"), errors)
    if isinstance(meter, dict):
        meter["ts_at"] = parse_iso(meter.get("ts"))
        meter["started_at"] = parse_iso(meter.get("started"))
        out["meter"] = meter
    elif meter is not None:
        errors.append({"path": join("meter.json"), "what": "misshapen: not an object"})
    request = read_json(join("request.json"), errors)
    if isinstance(request, dict):
        out["request"] = request
    resolved = read_json(join("resolved.json"), errors)
    if isinstance(resolved, dict):
        respawn = (resolved.get("session") or {}).get("respawn")
        if isinstance(respawn, dict):
            out["respawn_config"] = respawn
    if "calls" in names:
        calls_dir = join("calls")
        try:
            call_names = sorted(os.listdir(calls_dir))
        except OSError:
            call_names = []
        for name in call_names:
            call_path = os.path.join(calls_dir, name)
            value = read_json(call_path, errors)
            at = value.get("at") if isinstance(value, dict) else None
            if epoch(at) is None:
                at = _mtime(call_path)
            agent, description = _call_names(value)
            out["calls"].append({"path": call_path, "at": at, "agent": agent, "description": description})
    return out


def _call_names(value):
    """`(agent type, description)` a helper call's file carries, at its top level or under `tool_input`;
    None for each it does not (slice 4 ruling 2f)."""
    agent = description = None
    top = value if isinstance(value, dict) else {}
    for where in (top, top.get("tool_input")):
        if not isinstance(where, dict):
            continue
        for key in ("subagent_type", "agent_type"):
            if agent is None and isinstance(where.get(key), str) and where[key].strip():
                agent = where[key].strip()
        if description is None and isinstance(where.get("description"), str) and where["description"].strip():
            description = where["description"].strip()
    return agent, description


def session_ids(root):
    """The sids with a state directory, sorted."""
    try:
        return sorted(n for n in os.listdir(os.path.join(root, "sessions"))
                      if os.path.isdir(os.path.join(root, "sessions", n)))
    except OSError:
        return []


def _ledger_fields(pairs):
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError("duplicate ledger field")
    return row


def ledger(root):
    """`ledger.jsonl`: `{"sessions": {sid: [ended, ...]}, "chains": [...], "errors": [...]}`.

    A session row has no `kind` and an `ended`; a chain line is `restart` or
    `stop`, with `chain`, `at`, `from_session` and `to_session`, and the launcher's
    `restarts_24h`, `cap`, `start_model` and `repo` as written (None when absent).
    """
    path = os.path.join(root, "ledger.jsonl")
    out = {"path": path, "sessions": {}, "chains": [], "errors": []}
    try:
        text = _read_text(path)
    except FileNotFoundError:
        return out
    except OSError as exc:
        out["errors"].append({"path": path, "what": "unreadable: %s" % (exc.strerror or exc)})
        return out
    for n, line in enumerate(text.split("\n"), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line, object_pairs_hook=_ledger_fields)
        except (ValueError, RecursionError):
            out["errors"].append({"path": path, "what": "misshapen: line %d not JSON" % n})
            continue
        if not isinstance(row, dict):
            continue
        kind = row.get("kind")
        if kind in ("restart", "stop"):
            out["chains"].append({"kind": kind, "chain": row.get("chain"), "at": parse_iso(row.get("at")),
                                  "from_session": row.get("from_session") or row.get("session"),
                                  "to_session": row.get("to_session"), "line": n,
                                  "restarts_24h": row.get("restarts_24h"), "cap": row.get("cap"),
                                  "start_model": row.get("start_model"), "repo": row.get("repo")})
        elif kind is None and isinstance(row.get("session"), str):
            ended = parse_iso(row.get("ended"))
            if ended is not None:
                out["sessions"].setdefault(row["session"], []).append(ended)
    return out


ALL_CHAINS = "*"


def stop_path(root, chain):
    """`respawn/<chain>/STOP`, or `respawn/STOP` for every chain."""
    if chain == ALL_CHAINS:
        return os.path.join(root, "respawn", "STOP")
    return os.path.join(root, "respawn", chain, "STOP")


def stop_files(root):
    """The owner's holds, `{chain: mtime}`; `respawn/STOP`, which holds every chain, is `*`."""
    base = os.path.join(root, "respawn")
    out = {}
    if os.path.isfile(stop_path(root, ALL_CHAINS)):
        out[ALL_CHAINS] = _mtime(stop_path(root, ALL_CHAINS))
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return out
    for name in names:
        if os.path.isfile(stop_path(root, name)):
            out[name] = _mtime(stop_path(root, name))
    return out


NO_WINDOW = "none"  # band.json's `window` on a login with no five-hour window


def band(root):
    """`admission/band.json` as `{path, value}`; None when absent or not an object."""
    path = os.path.join(root, "admission", "band.json")
    value = read_json(path)
    if not isinstance(value, dict):
        return None
    return {"path": path, "value": value}


def _figure(value):
    """A finite number a float holds, else None: a band's figure never reaches the verdict otherwise."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return value if math.isfinite(value) else None
    except OverflowError:
        return None


def _printable(text):
    """Whether a string encodes, since a lone surrogate from JSON would stop the report's print."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def session_band(bnd, sid):
    """The band one session reads, `{path, resets_at}`; None with no band file. `accounts[sessions[sid]]`
    when both are there and it is an object, else the top level, as the session plugin's `session_band`
    reads it. An entry with no reset shows none: the top level is another login's. A `none` entry also
    carries `window` and `p7`, and its `until` comes first as on the session line; its `P`, `peak` and
    `room` are null, and its `at` and any key an older session tool wrote, nothing here reads."""
    if bnd is None:
        return None
    value = bnd["value"]
    of, accounts = value.get("sessions"), value.get("accounts")
    key = of.get(sid) if isinstance(of, dict) else None
    entry = accounts.get(key) if isinstance(accounts, dict) and isinstance(key, str) else None
    if not isinstance(entry, dict):
        entry = value
    out = {"path": bnd["path"], "resets_at": parse_iso(entry.get("resetsAt"))}
    if entry.get("window") == NO_WINDOW:
        until = parse_iso(entry.get("until"))
        out.update({"window": NO_WINDOW, "resets_at": until if until is not None else out["resets_at"],
                    "p7": _figure(entry.get("P7"))})
    return out


# ---- the relay's root ------------------------------------------------------

def _night_reason(status):
    reason = status.get("reason") or ""
    state = status.get("state") or ""
    if not reason and ":" in state:
        reason = state.split(":", 1)[1]
    return reason


def nights(relay_root):
    """The newest night per repo root: `{realpath(root): {...}}`.

    Newest by name, in natural order. A night without `root` joins no repo and is
    ignored. Each: `night`, `path`, `state`, `reason`, `pid`, `mtime` (its stop
    time, the relay's last write), `rows`, `resume`, `root`.
    """
    base = os.path.join(relay_root, "nights")
    try:
        names = sorted(os.listdir(base), key=natural)
    except OSError:
        return {}
    out = {}
    for name in names:
        path = os.path.join(base, name, "status.json")
        status = read_json(path)
        if not isinstance(status, dict) or not isinstance(status.get("root"), str):
            continue
        rows = [r for r in status.get("rows") or [] if isinstance(r, dict)]
        resume = [r for r in status.get("resume") or [] if isinstance(r, str)]
        out[os.path.realpath(status["root"])] = {
            "night": status.get("night") or name, "path": path, "state": status.get("state") or "",
            "reason": _night_reason(status), "pid": status.get("pid"), "mtime": _mtime(path),
            "rows": rows, "resume": resume, "root": status["root"]}
    return out


# ---- the watched repo ------------------------------------------------------

def charter(path):
    """A charter's `## Next act` first line, its Done-ness lines and its agents row.

    `{path, next_act, done, done_lines, agents}`; None when the file cannot be read.
    """
    try:
        text = _read_text(path)
    except OSError:
        return None
    part, next_act, done_lines, agents = None, None, [], None
    for line in text.splitlines():
        stripped = line.strip()
        if line.startswith("## "):
            part = line[3:].strip().lower()
            continue
        if part is None and stripped.startswith("|"):
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if len(cells) >= 2 and cells[0] == "agents":
                agents = cells[1]
        elif part == "done-ness" and stripped.startswith("- [x]"):
            done_lines.append(stripped[5:].strip())
        elif part == "next act" and next_act is None and stripped:
            next_act = stripped
    return {"path": path, "next_act": next_act, "done": len(done_lines),
            "done_lines": done_lines, "agents": agents}


def newest_charter(cwd, pattern):
    """The newest file the loop line's glob matches, relative to the cwd."""
    if not cwd or not pattern:
        return None
    matches = [p for p in glob.glob(os.path.join(cwd, pattern)) if os.path.isfile(p)]
    if not matches:
        return None
    return max(matches, key=lambda p: (natural(os.path.basename(p)), _mtime(p) or 0))


_WORKTREE_MARK = os.sep + ".claude" + os.sep + "worktrees" + os.sep
_DOT_IGNORE_SEGMENTS = frozenset({".gemini", ".claude", ".local", ".config"})
_TEMP_PREFIXES = ("/tmp", "/private/tmp", "/var/tmp", "/var/folders", "/private/var/folders")
_GENERIC_TREE_DIRS = frozenset({"", "/", "repos", "code", "src", "work", "git",
                                "workspace", "workspaces", "home", "Users", "tmp",
                                "var", "private", "opt", "f", "T"})


def _strip_worktree_suffix(path):
    """Strip `<repo>/.claude/worktrees/<branch>[/...]` back to `<repo>` when `<repo>` is not home."""
    if _WORKTREE_MARK not in path:
        return path
    prefix = path.split(_WORKTREE_MARK, 1)[0]
    home = os.path.abspath(os.path.expanduser("~"))
    if prefix and prefix != home and prefix != os.path.realpath(home):
        return prefix
    return path


def _under_any(path, prefixes):
    for p in prefixes:
        if not p:
            continue
        if path == p or path.startswith(p + os.sep):
            return p
    return None


def _test_sandbox_roots(state_roots):
    """Hermetic temp sandbox roots inferred from state roots inside `/tmp` or `/var/folders`."""
    sandboxes = []
    for sr in state_roots:
        if not sr:
            continue
        for cand in (os.path.abspath(sr), os.path.realpath(os.path.abspath(sr))):
            if not _under_any(cand, _TEMP_PREFIXES):
                continue
            parts = cand.split(os.sep)
            for idx, part in enumerate(parts):
                if part in ("f", "harness", "harness-absent", "agy-data", "agy-data-absent",
                            "agents", "agents-absent", "agentik-agents",
                            "state", "session", "sessions", "observer"):
                    root = os.sep.join(parts[:idx])
                    if root and root not in _TEMP_PREFIXES and os.path.basename(root) != "T":
                        if root not in sandboxes:
                            sandboxes.append(root)
                    break
            else:
                parent = os.path.dirname(cand)
                if parent and parent not in _TEMP_PREFIXES and os.path.basename(parent) != "T":
                    if parent not in sandboxes:
                        sandboxes.append(parent)
    return tuple(sandboxes)


def is_ignored_workspace(path, allowed_sandboxes=(), state_roots=()):
    """True when `path` sits inside dot-config directories, state roots, or scratch temp folders."""
    if not isinstance(path, str) or not path or not path.startswith("/") or not _printable(path):
        return True
    norm = os.path.abspath(os.path.expanduser(path))
    real = os.path.realpath(norm)
    norm_base = _strip_worktree_suffix(norm)
    real_base = _strip_worktree_suffix(real)

    expanded_states = []
    for sr in state_roots:
        if sr:
            a = os.path.abspath(os.path.expanduser(sr))
            expanded_states.append(a)
            expanded_states.append(os.path.realpath(a))
    if _under_any(norm, expanded_states) or _under_any(real, expanded_states):
        return True

    for probe in (norm_base, real_base):
        segs = set(probe.split(os.sep))
        if segs & _DOT_IGNORE_SEGMENTS:
            return True

    if _under_any(norm_base, _TEMP_PREFIXES) or _under_any(real_base, _TEMP_PREFIXES):
        if norm_base in _TEMP_PREFIXES or real_base in _TEMP_PREFIXES:
            return True
        matched_sb = _under_any(norm_base, allowed_sandboxes) or _under_any(real_base, allowed_sandboxes)
        if not matched_sb:
            return True
        sb_real = os.path.realpath(matched_sb)
        try:
            rel = os.path.relpath(real_base, sb_real)
        except ValueError:
            return True
        if rel in ("", ".") or rel.startswith("..") or rel.split(os.sep)[0] in ("tmp", "var", "private"):
            return True
    return False


def find_repo(path):
    """The nearest ancestor of path (itself included) holding `.git`; None without one.

    A `<repo>/.claude/worktrees/<branch>` worktree resolves to `<repo>` when `<repo>` holds `.git`.
    """
    if not path:
        return None
    probe = _strip_worktree_suffix(os.path.abspath(path))
    if not os.path.isdir(probe):
        probe = os.path.dirname(probe)
    while True:
        if os.path.exists(os.path.join(probe, ".git")):
            return probe
        parent = os.path.dirname(probe)
        if parent == probe:
            return None
        probe = parent


def derive_project(workspace, repo=None, cache=None):
    """Deterministically derive `(project, is_project_tree)` from `workspace` / `repo`.

    If `<repo>` sits inside `<code>/<tree>/<repo>` where `<tree>` holds `CLAUDE.md`, `AGENTS.md`,
    a sibling `*-hq` directory, or multiple sibling git repos (under a non-generic `<tree>`),
    returns `(<tree>, True)`; otherwise `(os.path.basename(target), False)` or `("unassigned", False)`.
    """
    target = repo or workspace
    if not isinstance(target, str) or not target:
        return "unassigned", False
    target = _strip_worktree_suffix(os.path.abspath(target))
    base_name = os.path.basename(os.path.normpath(target))
    if not base_name or base_name == os.sep:
        return "unassigned", False

    home = os.path.abspath(os.path.expanduser("~"))
    home_real = os.path.realpath(home)

    def _inspect_dir(dpath):
        if cache is not None and dpath in cache:
            return cache[dpath]
        has_marker = (os.path.isfile(os.path.join(dpath, "CLAUDE.md"))
                      or os.path.isfile(os.path.join(dpath, "AGENTS.md")))
        has_hq = False
        git_children = 0
        try:
            with os.scandir(dpath) as it:
                for entry in it:
                    if not entry.is_dir():
                        continue
                    if entry.name.endswith("-hq"):
                        has_hq = True
                    if git_children < 2 and os.path.exists(os.path.join(entry.path, ".git")):
                        git_children += 1
        except OSError:
            pass
        info = (has_marker, has_hq, git_children)
        if cache is not None:
            cache[dpath] = info
        return info

    # When `workspace` itself is a tree container (no `.git` of its own, holds `*-hq` or >=2 git repos)
    if not os.path.exists(os.path.join(target, ".git")) and os.path.isdir(target):
        t_marker, t_hq, t_git = _inspect_dir(target)
        if t_marker or t_hq or t_git >= 2:
            return base_name, True

    tree_dir = os.path.dirname(target)
    tree_name = os.path.basename(tree_dir)
    if tree_dir and tree_dir not in ("/", home, home_real) and tree_name:
        has_marker, has_hq, git_children = _inspect_dir(tree_dir)
        if has_marker or has_hq:
            return tree_name, True
        if tree_name not in _GENERIC_TREE_DIRS:
            code_dir = os.path.dirname(tree_dir)
            code_name = os.path.basename(code_dir)
            if code_name in ("code", "projects", "trees") or git_children >= 2:
                return tree_name, True
    return base_name, False


QUESTION = re.compile(r"^## (\d+)\.\s*(.*)$")
ANSWER = "**Your answer:**"


def open_questions(repo):
    """`OPEN-QUESTIONS.md`'s `## N.` blocks whose `**Your answer:**` line is empty, as `N. title`."""
    try:
        text = _read_text(os.path.join(repo, "OPEN-QUESTIONS.md"))
    except OSError:
        return []
    out, block = [], None
    for line in text.splitlines():
        if line.startswith("## "):
            match = QUESTION.match(line)
            block = "%s. %s" % (match.group(1), match.group(2).strip()) if match else None
            continue
        if block is not None and line.strip().startswith(ANSWER):
            if not line.strip()[len(ANSWER):].strip():
                out.append(block)
            block = None
    return out


def transcript_tail(path, cap=guard.TAIL_CAP):
    """The time of the last timestamped `assistant` or `user` line in the transcript's last 64 KiB.

    An epoch float; None when the file is absent or holds none. Only a
    top-level `timestamp` counts; the untimed line types are skipped.
    """
    if not path:
        return None
    try:
        lines = guard.read_tail(path, cap)
    except OSError:
        return None
    for line in reversed(lines):
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(row, dict) or row.get("type") in UNTIMED:
            continue
        if row.get("type") not in ("assistant", "user"):
            continue
        at = parse_iso(row.get("timestamp"))
        if at is not None:
            return at
    return None


WAKE_TOOL = "ScheduleWakeup"


def wake_stopped(path, since=None, ceiling=guard.BACK_CEILING):
    """The time of the transcript's newest ScheduleWakeup call when it was `stop: true`.

    A sleeping sitting and a stopped loop leave the same stamp, the wake tool's
    name; only the call's input tells them apart. `since` is that stamp's time,
    the hook's record of the call. The read goes backward through
    `guard.read_back`, under the `ceiling`, and stops at the first row older than
    `since - WAKE_SLACK`: the slack because the transcript stamps the call's row
    when the model's message is written, before the hook stamps its use. The
    bound is the call's own time, not `now`, so a loop stopped hours ago still
    reads stopped; and not the 64 KiB tail, which the rows after a stop call (a
    70 KB `api-request` row, hook attachments, the turn's system rows) outgrow.
    With no `since` only the ceiling bounds it. None when the file is absent,
    holds no such call above the floor or within the ceiling, or the newest one
    armed a wake. It shares wake_pending's one read per file state.
    """
    if not path:
        return None
    since = epoch(since)
    at, given = _newest_wake_cached(path, float("-inf") if since is None else since - WAKE_SLACK, ceiling)
    if at is None or given.get("stop") is not True:
        return None
    return at


def _row(line):
    """A transcript line as a dict; None when it is not a JSON object."""
    try:
        row = json.loads(line)
    except (ValueError, RecursionError):
        return None
    return row if isinstance(row, dict) else None


def _wake_input(row):
    """The input of an `assistant` row's last ScheduleWakeup call, `{}` when it has none; None when
    the row holds no such call."""
    if not row or row.get("type") != "assistant":
        return None
    message = row.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    calls = [b for b in content if isinstance(b, dict) and b.get("type") == "tool_use"
             and b.get("name") == WAKE_TOOL] if isinstance(content, list) else []
    if not calls:
        return None
    given = calls[-1].get("input")
    return given if isinstance(given, dict) else {}


# The runtime clamps a wake's delaySeconds to [WAKE_MIN, WAKE_MAX]. A wake may fire a
# little late: it stays pending WAKE_GRACE past its due, the 5 min the wake ceiling
# (65 min) adds to the clamp's hour. So no row older than WAKE_MAX + WAKE_GRACE can
# hold a pending wake, and the backward read stops at the first such row.
WAKE_MIN, WAKE_MAX, WAKE_GRACE = 60, 3600, 300
# A call's transcript row is stamped when the model's message is written, and the hook stamps
# the call's use after it, seconds later as a rule: the stop reader looks back WAKE_SLACK, 5 min,
# before the hook's stamp for the call's row.
WAKE_SLACK = 300
_WAKE_LOCK = threading.Lock()
_WAKE_CACHE = {}
WAKE_CACHE_CAP = 64


def clear_wake_cache():
    """Forget earlier transcript reads when changing observation roots."""
    with _WAKE_LOCK:
        _WAKE_CACHE.clear()


def _newest_wake(path, floor, ceiling):
    """`(at, input)` of the transcript's newest ScheduleWakeup call no older than `floor`;
    `(None, None)` when there is none, or the call's row has no timestamp.

    Read backward through `guard.read_back`, at most `ceiling` bytes; it stops at
    the first row whose timestamp is older than `floor`. OSError passes up.
    """
    lines = guard.read_back(path, ceiling)
    try:
        for line in lines:
            row = _row(line)
            if row is None:
                continue
            at = parse_iso(row.get("timestamp"))
            if at is not None and at < floor:
                return None, None
            given = _wake_input(row)
            if given is not None:
                return (at, given) if at is not None else (None, None)
    finally:
        lines.close()
    return None, None


def _newest_wake_cached(path, floor, ceiling):
    """`_newest_wake`, one read per (path, inode, size, mtime, ceiling) serving every floor no older
    than the read's; a call older than `floor` reads as none, and an absent file `(None, None)`."""
    try:
        st = os.stat(path)
    except OSError:
        return None, None
    key = (path, st.st_ino, st.st_size, st.st_mtime_ns, ceiling)
    with _WAKE_LOCK:
        cached = _WAKE_CACHE.get(key)
    if cached is not None and cached[0] <= floor:
        at, given = cached[1]
    else:
        try:
            at, given = _newest_wake(path, floor, ceiling)
        except OSError:
            return None, None
        with _WAKE_LOCK:
            if len(_WAKE_CACHE) >= WAKE_CACHE_CAP:
                _WAKE_CACHE.clear()
            _WAKE_CACHE[key] = (floor, (at, given))
    if at is None or at < floor:
        return None, None
    return at, given


# The meter's `ts` is written to the second on the main thread's PostToolUse, so a PreToolUse within
# a second of it may be a call that returned in that second or the next call, opened just after the
# last one returned (nice-1 ruling 4): inside that band the transcript tells them apart.
CALL_BAND = 1


def call_returned(path, since, tool, ceiling=guard.BACK_CEILING):
    """Whether the transcript's newest `tool` call has its result: True when a `tool_result` row for its
    `tool_use` id follows it, False when none does, None when the file is absent or the read meets no
    such call before a row older than `since - WAKE_SLACK` (`since` the PreToolUse stamp's time; the
    call's row is stamped before the hook's) or the `ceiling`. Read backward through `guard.read_back`.
    """
    since = epoch(since)
    if not path or since is None:
        return None
    floor, results = since - WAKE_SLACK, set()
    lines = guard.read_back(path, ceiling)
    try:
        for line in lines:
            row = _row(line)
            if row is None:
                continue
            at = parse_iso(row.get("timestamp"))
            if at is not None and at < floor:
                return None
            message = row.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            if not isinstance(content, list):
                continue
            blocks = [b for b in content if isinstance(b, dict)]
            if row.get("type") == "user":
                results.update(b.get("tool_use_id") for b in blocks if b.get("type") == "tool_result")
            elif row.get("type") == "assistant":
                uses = [b for b in blocks if b.get("type") == "tool_use" and b.get("name") == tool]
                if uses:
                    return uses[-1].get("id") in results
    except OSError:
        return None
    finally:
        lines.close()
    return None


def wake_pending(path, ended, ceiling=guard.BACK_CEILING):
    """The wake the transcript's newest ScheduleWakeup call armed, when it was still to come at `ended`,
    the turn's end.

    `{"at": W, "due": W + D, "path": path}`, D the call's `delaySeconds` clamped
    to [WAKE_MIN, WAKE_MAX], while `W + D > ended`: a wake that came due before
    the turn ended was spent, its own turn run (nice-1 ruling 5). None when the
    file is absent, holds no such call within WAKE_MAX + WAKE_GRACE seconds
    before `ended` or the `ceiling` bytes, or the newest one was `stop: true` or
    carries no numeric delay. The stamps hold no wake record, so a wake armed in
    a turn before the newest is read from the transcript, which may hold hundreds
    of KiB after it: the read is bounded by the turn's end, as `wake_stopped`'s
    is by its stamp, not by `now` or the 64 KiB tail, so a wake overdue by hours
    is still found and the verdict reads it stuck (d). One read per (path,
    inode, size, mtime) serves every later turn end.
    """
    ended = epoch(ended)
    if not path or ended is None:
        return None
    at, given = _newest_wake_cached(path, ended - WAKE_MAX - WAKE_GRACE, ceiling)
    if at is None or given.get("stop") is True:
        return None
    delay = epoch(given.get("delaySeconds"))
    if delay is None:
        return None
    due = at + min(max(delay, WAKE_MIN), WAKE_MAX)
    if due <= ended:
        return None
    return {"at": at, "due": due, "path": path}


def agents_status(since_minutes=30):
    """`agentik-agents status --json --since <minutes>`, parsed; None when the tool is absent.

    A run that fails or prints no JSON object gives `{"agents": [], "error": ...}`.
    """
    result = guard.run([AGENTS, "status", "--json", "--since", str(int(since_minutes))])
    if result.code in (126, 127):
        return None
    if result.code != 0:
        return {"agents": [], "error": "exit %d" % result.code}
    try:
        value = json.loads(result.out)
    except ValueError:
        return {"agents": [], "error": "not JSON"}
    if not isinstance(value, dict):
        return {"agents": [], "error": "not an object"}
    value["agents"] = [r for r in value.get("agents") or [] if isinstance(r, dict)]
    return value


def git_log_since(repo, since=None):
    """`[(sha, subject, epoch)]` on HEAD since an epoch; the last commit alone for a missing or invalid epoch.

    None when git says no (not a repository, no commit).
    """
    argv = ["git", "-C", repo, "log", "--format=%h%x09%s%x09%ct"]
    timestamp = iso(since)
    if timestamp is None:
        argv.append("--max-count=1")
    else:
        argv.append("--since=%s" % timestamp.replace("Z", "+00:00"))
    argv.append("HEAD")
    result = guard.run(argv)
    if result.code != 0:
        return None
    out = []
    for line in result.out.splitlines():
        parts = line.split("\t")
        if len(parts) >= 3 and parts[-1].isdigit():
            out.append((parts[0], "\t".join(parts[1:-1]), float(parts[-1])))
    return out


def git_dirty(repo):
    """Whether the tree has changes; None when git says no."""
    result = guard.run(["git", "-C", repo, "--no-optional-locks", "status", "--porcelain"])
    if result.code != 0:
        return None
    return bool(result.out.strip())


def git_worktrees(repo):
    """The worktrees' paths; None when git says no."""
    result = guard.run(["git", "-C", repo, "worktree", "list", "--porcelain"])
    if result.code != 0:
        return None
    return [line[len("worktree "):] for line in result.out.splitlines() if line.startswith("worktree ")]


def ps_listing():
    """The live process listing's text, through the guard."""
    result = guard.run(PS_ARGV)
    return result.out if result.code == 0 else ""


def parse_ps_ttys(tty_text):
    """Parse `ps -axo pid,tty` output into `{pid: tty}`, ignoring `?`, `??`, and `-`."""
    out = {}
    for line in (tty_text or "").splitlines():
        parts = line.split()
        if len(parts) < 2 or not parts[0].isdigit():
            continue
        tty = parts[1].strip()
        if tty and tty not in ("?", "??", "-"):
            out[int(parts[0])] = tty
    return out


def ps_ttys():
    """Live `{pid: tty}` map from `ps -axo pid,tty` through the guard."""
    result = guard.run(PS_TTY_ARGV)
    return parse_ps_ttys(result.out) if result.code == 0 else {}


def parse_ps_cpu(cpu_text):
    """Parse `ps -axo pid,ppid,%cpu,comm` output into `[{pid, ppid, cpu, comm}, ...]`."""
    rows = []
    for line in (cpu_text or "").splitlines():
        parts = line.split(None, 3)
        if len(parts) < 4 or not parts[0].isdigit() or not parts[1].isdigit():
            continue
        try:
            cpu_val = float(parts[2].replace(",", "."))
        except ValueError:
            continue
        rows.append({
            "pid": int(parts[0]),
            "ppid": int(parts[1]),
            "cpu": cpu_val,
            "comm": parts[3].strip(),
        })
    return rows


def ps_cpu():
    """Live process CPU rows from `ps -axo pid,ppid,%cpu,comm` through the guard."""
    result = guard.run(PS_CPU_ARGV)
    return parse_ps_cpu(result.out) if result.code == 0 else []


def lsof_cwds(pids, timeout=LSOF_TIMEOUT):
    """Map `{pid: cwd}` for `pids` via `lsof -a -p <pids> -d cwd -Fn`; `{}` on timeout or absence."""
    clean = sorted({int(p) for p in (pids or ()) if isinstance(p, int) and not isinstance(p, bool) and p > 0})
    if not clean:
        return {}
    result = guard.run([LSOF, "-a", "-p", ",".join(str(p) for p in clean), "-d", "cwd", "-Fn"],
                       timeout=timeout)
    if result.code != 0 or not result.out:
        return {}
    out = {}
    cur_pid = None
    for raw in result.out.splitlines():
        if raw.startswith("p") and raw[1:].isdigit():
            cur_pid = int(raw[1:])
        elif raw.startswith("n") and cur_pid is not None and raw[1:].startswith("/"):
            out[cur_pid] = raw[1:]
    return out


# ---- antigravity (agentik-harness) -----------------------------------------

def agy_session_ids(harness_root):
    """The conversation IDs with a state directory under `<harness_root>/sessions`, sorted."""
    if not harness_root:
        return []
    try:
        return sorted(n for n in os.listdir(os.path.join(harness_root, "sessions"))
                      if os.path.isdir(os.path.join(harness_root, "sessions", n)))
    except OSError:
        return []


def agy_brain_ids(data_dir):
    """Conversation IDs under `<data_dir>/brain/<cid>` holding transcript or swarm state."""
    if not data_dir:
        return []
    brain = os.path.join(data_dir, "brain")
    out = []
    try:
        entries = list(os.scandir(brain))
    except OSError:
        return []
    for entry in entries:
        if not entry.is_dir() or not SID.match(entry.name):
            continue
        sys_dir = os.path.join(entry.path, ".system_generated")
        if (os.path.isfile(os.path.join(sys_dir, "logs", "transcript.jsonl"))
                or os.path.isdir(os.path.join(sys_dir, "swarm"))):
            out.append(entry.name)
    return sorted(out)


def agy_launches(harness_root):
    """Read `<harness_root>/launches/*.json` bindings from `agentik harness session`/`agy`."""
    by_cid, by_pid, by_sup = {}, {}, {}
    if not harness_root:
        return by_cid, by_pid, by_sup
    ldir = os.path.join(harness_root, "launches")
    try:
        names = sorted(os.listdir(ldir))
    except OSError:
        return by_cid, by_pid, by_sup
    for name in names:
        if not name.endswith(".json"):
            continue
        doc = read_json(os.path.join(ldir, name))
        if not isinstance(doc, dict):
            continue
        cid = doc.get("conversation_id")
        if not isinstance(cid, str) or not SID.match(cid):
            continue
        bound_at = _figure(doc.get("bound_at")) or 0.0
        prev = by_cid.get(cid)
        if prev is None or bound_at >= (prev.get("bound_at") or 0.0):
            by_cid[cid] = dict(doc, bound_at=bound_at)
        agy_pid = doc.get("agy_pid")
        if isinstance(agy_pid, int) and not isinstance(agy_pid, bool) and agy_pid > 0:
            by_pid[agy_pid] = cid
        sup_pid = doc.get("supervisor_pid")
        if isinstance(sup_pid, int) and not isinstance(sup_pid, bool) and sup_pid > 0:
            by_sup[sup_pid] = cid
    return by_cid, by_pid, by_sup


def agy_bucket_for_model(model):
    """Which Antigravity quota bucket a model draws from: `claude` (`3p-*`) or `gemini` (`gemini-*`)."""
    if isinstance(model, str) and AGY_CLAUDE_BUCKET_RE.search(model):
        return "claude"
    return "gemini"


def _parse_agy_usage_bucket(by_id, id_5h, id_7d):
    g5, gw = by_id.get(id_5h), by_id.get(id_7d)
    if not g5 and not gw:
        return None
    rem_5h = _figure(g5.get("remaining_fraction")) if g5 else None
    rem_7d = _figure(gw.get("remaining_fraction")) if gw else None
    used_5h = round(max(0.0, min(1.0, 1.0 - rem_5h)), 4) if rem_5h is not None else None
    used_7d = round(max(0.0, min(1.0, 1.0 - rem_7d)), 4) if rem_7d is not None else None
    reset_5h = parse_iso(g5.get("reset_time")) if g5 else None
    reset_7d = parse_iso(gw.get("reset_time")) if gw else None
    if reset_5h is not None and reset_5h <= 0:
        reset_5h = None
    if reset_7d is not None and reset_7d <= 0:
        reset_7d = None
    return {"used_5h": used_5h, "used_7d": used_7d, "reset_5h": reset_5h, "reset_7d": reset_7d}


def agy_usage(harness_root, observer_root=None):
    """`<harness_root>/agy-usage.json` (or fresher observer fallback), normalized per bucket; None when absent."""
    candidates = []
    if harness_root:
        candidates.append(os.path.join(harness_root, "agy-usage.json"))
    if observer_root:
        candidates.append(os.path.join(observer_root, "agy-usage.json"))
    present = [(p, _mtime(p) or 0.0) for p in candidates if os.path.isfile(p)]
    if not present:
        return None
    path, mtime = max(present, key=lambda item: item[1])
    value = read_json(path)
    if not isinstance(value, dict):
        return None
    cmd = value.get("command")
    data = cmd.get("data") if isinstance(cmd, dict) else value.get("data", value)
    groups = data.get("groups") if isinstance(data, dict) else []
    by_id = {}
    for g in groups or []:
        if not isinstance(g, dict):
            continue
        if g.get("id"):
            by_id[str(g["id"])] = g
        for b in g.get("buckets") or []:
            if isinstance(b, dict) and b.get("id"):
                by_id[str(b["id"])] = b
    buckets = {}
    gem = _parse_agy_usage_bucket(by_id, "gemini-5h", "gemini-weekly")
    if gem is not None:
        buckets["gemini"] = gem
    cl = _parse_agy_usage_bucket(by_id, "3p-5h", "3p-weekly")
    if cl is not None:
        buckets["claude"] = cl
    if not buckets:
        return None
    default = buckets.get("gemini") or buckets.get("claude")
    return {"path": path, "mtime": mtime, "buckets": buckets,
            "used_5h": default["used_5h"], "used_7d": default["used_7d"],
            "reset_5h": default["reset_5h"], "reset_7d": default["reset_7d"]}


def spec_reads(checkouts, clock=time.monotonic):
    """The spec tool's two reads of each checkout `(top, name)`, in the order given (packet ob8 R2).

    `[{"top", "repo", "check", "status"}]`, `check` and `status` each the answer's JSON object, or
    None where the read timed out, exited non-zero, printed no JSON object, named another schema or
    failed a pin. Each read has a 2 s wall; at most 12 checkouts, and none is started once 4 s have
    gone to these reads. Exit 127 from the first child ends the reads: the tool is not on PATH.
    """
    out, spent, first = [], 0.0, True
    for top, name in checkouts[:SPEC_CHECKOUTS]:
        if spent >= SPEC_LOOK_S:
            break
        if not guard.valid_dir(top):
            continue
        start = clock()
        check = guard.run(SPEC_CHECK_ARGV + [top], timeout=SPEC_TIMEOUT)
        if first and check.code == 127:
            break
        first = False
        status = guard.run(SPEC_STATUS_ARGV + [top], timeout=SPEC_TIMEOUT)
        spent += clock() - start
        out.append({"top": top, "repo": name,
                    "check": _spec_answer(check, SPEC_CHECK_SCHEMA, _spec_check_pins),
                    "status": _spec_answer(status, SPEC_STATUS_SCHEMA, _spec_status_pins)})
    return out


def _spec_answer(res, schema, pins):
    """The answer's JSON object when the read exited 0 with the schema and its pins; else None."""
    if res.code != 0:
        return None
    try:
        doc = json.loads(res.out)
    except ValueError:
        return None
    if not isinstance(doc, dict) or doc.get("schema") != schema or not pins(doc):
        return None
    return doc


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _spec_check_pins(doc):
    """`waiting` and `unreadable` lists; each waiting entry `key` text, `revision` a number, `path` text."""
    waiting, unreadable = doc.get("waiting"), doc.get("unreadable")
    if not isinstance(waiting, list) or not isinstance(unreadable, list):
        return False
    return all(isinstance(w, dict) and isinstance(w.get("key"), str) and _number(w.get("revision"))
               and isinstance(w.get("path"), str) for w in waiting)


def _spec_status_pins(doc):
    """A `keys` list; each key `key` text, `counts` an object, `proposals` a list."""
    keys = doc.get("keys")
    if not isinstance(keys, list):
        return False
    return all(isinstance(k, dict) and isinstance(k.get("key"), str) and isinstance(k.get("counts"), dict)
               and isinstance(k.get("proposals"), list) for k in keys)


def refresh_agy_usage(harness_root=None):
    """Refresh Antigravity quota snapshot via `agentik-harness` (or `agy usage --json` into observer state)."""
    res = guard.run(HARNESS_REFRESH_ARGV, timeout=USAGE_REFRESH_TIMEOUT)
    if res.code == 0:
        return True
    res2 = guard.run(AGY_USAGE_ARGV, timeout=USAGE_REFRESH_TIMEOUT)
    if res2.code != 0 or not res2.out.strip():
        return False
    try:
        doc = json.loads(res2.out)
    except ValueError:
        return False
    if not isinstance(doc, dict):
        return False
    try:
        guard.write(os.path.join(roots.observer_root(), "agy-usage.json"), json.dumps(doc) + "\n")
    except (guard.GuardError, OSError):
        return False
    return True


def fmt_countdown(seconds):
    """Compact countdown string (`1h00m`, `2d4h`, `15m`, `now`); None when `seconds` is None."""
    if seconds is None:
        return None
    if seconds <= 0:
        return "now"
    sec = int(seconds)
    days, rem = divmod(sec, 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    if days > 0:
        return "%dd%dh" % (days, hours)
    if hours > 0:
        return "%dh%02dm" % (hours, mins)
    return "%dm" % max(1, mins)


def _quota_band(short=0.0, weekly=0.0, pace=0.0, *, credits=0.0):
    """Ratios. Credit thresholds follow the week but also have a paced band."""
    long_term = max(weekly, credits)
    if short >= 0.92 or long_term >= 0.95:
        return "reserve"
    if short >= 0.82 or long_term >= 0.85 or pace >= 0.15:
        return "conserve"
    if short >= 0.65 or credits >= 0.65 or pace >= 0.08:
        return "paced"
    return "steady"


def classify_quota_bucket(bucket_id, label, used_5h, reset_5h, used_7d, reset_7d, now,
                          source_path=None, window=None):
    """Build one normalized multi-bucket quota entry (`band`, `5h`, `reset_in`, `7d`, `pace_delta`)."""
    active_5h = used_5h is not None and (reset_5h is None or reset_5h > now)
    active_7d = used_7d is not None and (reset_7d is None or reset_7d > now)
    eff_5h = used_5h if active_5h else (None if window == NO_WINDOW or used_5h is None else 0.0)
    eff_7d = used_7d if active_7d else (None if used_7d is None else 0.0)

    pace_delta = None
    if eff_7d is not None and reset_7d is not None and reset_7d > now:
        rem_sec = max(0.0, min(float(SEVEN_DAYS_SECONDS), reset_7d - now))
        elapsed = 1.0 - (rem_sec / float(SEVEN_DAYS_SECONDS))
        pace_delta = round(eff_7d - elapsed, 4)

    u5 = eff_5h if eff_5h is not None else 0.0
    u7 = eff_7d if eff_7d is not None else 0.0
    pd = pace_delta if pace_delta is not None else 0.0
    band_name = _quota_band(u5, u7, pd)

    return {
        "id": bucket_id,
        "label": label,
        "band": band_name,
        "window": window,
        "used_5h": eff_5h,
        "used_5h_pct": round(eff_5h * 100.0, 1) if eff_5h is not None else None,
        "reset_5h": iso(reset_5h) if reset_5h is not None else None,
        "reset_5h_in": fmt_countdown((reset_5h - now) if reset_5h is not None else None),
        "used_7d": eff_7d,
        "used_7d_pct": round(eff_7d * 100.0, 1) if eff_7d is not None else None,
        "reset_7d": iso(reset_7d) if reset_7d is not None else None,
        "reset_7d_in": fmt_countdown((reset_7d - now) if reset_7d is not None else None),
        "pace_delta_7d": pace_delta,
        "pace_delta_7d_pct": round(pace_delta * 100.0, 1) if pace_delta is not None else None,
        "source": source_path,
    }


def _parse_measure_rate_limits(doc, path, now):
    """Extract `{at, used_5h, reset_5h, used_7d, reset_7d, path}` from a Claude `measure.json`."""
    if not isinstance(doc, dict):
        return None
    rl = doc.get("rateLimits")
    if rl is None:
        return None
    at = parse_iso(doc.get("at"))
    if at is None:
        at = epoch(doc.get("at")) or _mtime(path)
    used_5h = reset_5h = used_7d = reset_7d = None

    def _pct_to_frac(val):
        num = _figure(val)
        if num is None:
            return None
        return round(max(0.0, min(1.0, num / 100.0)), 4)

    if isinstance(rl, list):
        for item in rl:
            if not isinstance(item, dict):
                continue
            kind = str(item.get("kind") or "").lower()
            pct = item.get("percentUsed")
            frac = _pct_to_frac(pct) if pct is not None else _figure(item.get("used"))
            res = parse_iso(item.get("resetsAt") or item.get("reset_time"))
            if kind in ("five_hour", "5h", "fivehour"):
                used_5h, reset_5h = frac, res
            elif kind in ("seven_day", "7d", "sevenday", "weekly"):
                used_7d, reset_7d = frac, res
    elif isinstance(rl, dict):
        for key, target in (("five_hour", "5h"), ("fiveHour", "5h"), ("5h", "5h"),
                            ("seven_day", "7d"), ("sevenDay", "7d"), ("7d", "7d")):
            sub = rl.get(key)
            if not isinstance(sub, dict):
                continue
            pct = sub.get("percentUsed")
            frac = _pct_to_frac(pct) if pct is not None else _figure(sub.get("used"))
            res = parse_iso(sub.get("resetsAt") or sub.get("reset_time"))
            if target == "5h" and used_5h is None:
                used_5h, reset_5h = frac, res
            elif target == "7d" and used_7d is None:
                used_7d, reset_7d = frac, res

    if used_5h is None and used_7d is None:
        return None
    # Drop historical measure snapshots whose windows all expired and whose write is past 7 days.
    future_reset = any(r is not None and r > now for r in (reset_5h, reset_7d))
    if not future_reset and at is not None and now - at > SEVEN_DAYS_SECONDS:
        return None
    return {"at": at or 0.0, "used_5h": used_5h, "reset_5h": reset_5h,
            "used_7d": used_7d, "reset_7d": reset_7d, "path": path, "window": None}


def _parse_band_quota(doc, path, now):
    """Extract `{at, used_5h, reset_5h, used_7d, reset_7d, path, window}` from `band.json`."""
    if not isinstance(doc, dict):
        return None
    at = parse_iso(doc.get("at")) or epoch(doc.get("at")) or _mtime(path)
    p5 = _figure(doc.get("P"))
    p7 = _figure(doc.get("P7"))
    if p5 is None and p7 is None:
        return None
    window = doc.get("window") if isinstance(doc.get("window"), str) else None
    bound = str(doc.get("bound") or "")
    resets_at = parse_iso(doc.get("resetsAt")) or parse_iso(doc.get("until"))
    used_5h = round(max(0.0, min(1.0, p5 / 100.0)), 4) if p5 is not None and window != NO_WINDOW else None
    used_7d = round(max(0.0, min(1.0, p7 / 100.0)), 4) if p7 is not None else None
    if window == NO_WINDOW or bound == "seven_day":
        reset_5h, reset_7d = None, resets_at
    else:
        reset_5h, reset_7d = resets_at, None
    future_reset = any(r is not None and r > now for r in (reset_5h, reset_7d))
    if not future_reset and at is not None and now - at > SEVEN_DAYS_SECONDS:
        return None
    return {"at": at or 0.0, "used_5h": used_5h, "reset_5h": reset_5h,
            "used_7d": used_7d, "reset_7d": reset_7d, "path": path, "window": window}


def claude_code_quota(session_roots_list, now):
    """Freshest standalone Claude Code quota snapshot across `session_roots_list`; None when absent."""
    measures = []
    bands = []
    for sroot in session_roots_list or ():
        if not sroot or not os.path.isdir(sroot):
            continue
        for rel in (os.path.join("admission", "band.json"), "band.json"):
            bpath = os.path.join(sroot, rel)
            if os.path.isfile(bpath):
                parsed = _parse_band_quota(read_json(bpath), bpath, now)
                if parsed is not None:
                    bands.append(parsed)
        sdir = os.path.join(sroot, "sessions")
        try:
            entries = list(os.scandir(sdir))
        except OSError:
            entries = []
        for entry in entries:
            if not entry.is_dir():
                continue
            mpath = os.path.join(entry.path, "measure.json")
            if not os.path.isfile(mpath):
                continue
            parsed = _parse_measure_rate_limits(read_json(mpath), mpath, now)
            if parsed is not None:
                measures.append(parsed)

    best_m = max(measures, key=lambda x: x["at"]) if measures else None
    best_b = max(bands, key=lambda x: x["at"]) if bands else None
    if best_m is None and best_b is None:
        return None
    if best_m is not None and (best_b is None or best_m["at"] >= best_b["at"] - 300):
        chosen = dict(best_m)
        if best_b is not None and abs(best_b["at"] - best_m["at"]) <= SEVEN_DAYS_SECONDS:
            if chosen["used_5h"] is None and best_b["window"] != NO_WINDOW:
                chosen["used_5h"] = best_b["used_5h"]
            if chosen["reset_5h"] is None:
                chosen["reset_5h"] = best_b["reset_5h"]
            if chosen["used_7d"] is None:
                chosen["used_7d"] = best_b["used_7d"]
            if chosen["reset_7d"] is None:
                chosen["reset_7d"] = best_b["reset_7d"]
        return chosen
    chosen = dict(best_b)
    if best_m is not None and abs(best_b["at"] - best_m["at"]) <= SEVEN_DAYS_SECONDS:
        if chosen["reset_7d"] is None and best_m["reset_7d"] is not None and best_m["reset_7d"] > now:
            chosen["reset_7d"] = best_m["reset_7d"]
        if chosen["used_7d"] is None:
            chosen["used_7d"] = best_m["used_7d"]
    return chosen


def _count_live_api_shards(agents_root):
    """Count running API-lane shards directly from `<agents_root>/api/live/*/*.json`."""
    if not agents_root:
        return 0
    base = os.path.join(agents_root, "api", "live")
    total = 0
    try:
        sessions = os.listdir(base)
    except OSError:
        return 0
    for session in sessions:
        sdir = os.path.join(base, session)
        if not os.path.isdir(sdir):
            continue
        try:
            names = os.listdir(sdir)
        except OSError:
            continue
        for name in names:
            if not name.endswith(".json") or name.startswith("."):
                continue
            rec = read_json(os.path.join(sdir, name))
            if isinstance(rec, dict) and not rec.get("ended"):
                total += len([r for r in (rec.get("running") or []) if isinstance(r, dict)])
    return total


def _api_lane_quota(agents_root, agents_data, now):
    """Build normalized `api_lane` USD quota dict, or None when unconfigured."""
    spend_path = os.path.join(agents_root, "api", "spend.json") if agents_root else None
    spend = read_json(spend_path) if spend_path and os.path.isfile(spend_path) else None
    if not isinstance(spend, dict):
        spend = None
    refusal_path = os.path.join(agents_root, "api", "last-refusal.json") if agents_root else None
    last_ref_doc = read_json(refusal_path) if refusal_path and os.path.isfile(refusal_path) else None
    api_lane_data = (agents_data or {}).get("api_lane")
    if not isinstance(api_lane_data, dict):
        api_lane_data = None
    if spend is None and api_lane_data is None:
        return None

    dt = datetime.datetime.fromtimestamp(now, datetime.timezone.utc)
    today_str = dt.strftime("%Y-%m-%d")
    month_str = dt.strftime("%Y-%m")

    day_usd = _figure((api_lane_data or {}).get("spent_today_usd"))
    if day_usd is None:
        if spend and spend.get("day") == today_str:
            day_usd = _figure(spend.get("day_usd"))
        elif spend:
            day_usd = 0.0
    if day_usd is None:
        day_usd = 0.0

    month_usd = _figure((api_lane_data or {}).get("spent_month_usd"))
    if month_usd is None:
        if spend and spend.get("month") == month_str:
            month_usd = _figure(spend.get("month_usd"))
        elif spend:
            month_usd = 0.0
    if month_usd is None:
        month_usd = 0.0

    day_cap = (
        _figure((api_lane_data or {}).get("day_ceiling_usd"))
        or _figure((api_lane_data or {}).get("day_cap_usd"))
        or _figure((spend or {}).get("max_day_usd"))
        or _figure((spend or {}).get("day_cap_usd"))
    )
    month_cap = (
        _figure((api_lane_data or {}).get("month_ceiling_usd"))
        or _figure((api_lane_data or {}).get("month_cap_usd"))
        or _figure((spend or {}).get("max_month_usd"))
        or _figure((spend or {}).get("month_cap_usd"))
    )

    running = (api_lane_data or {}).get("running")
    if isinstance(running, bool) or not isinstance(running, int) or running < 0:
        running = _count_live_api_shards(agents_root)

    last_refusal = (
        (api_lane_data or {}).get("last_refusal")
        or (spend or {}).get("last_refusal")
        or (last_ref_doc if isinstance(last_ref_doc, dict) else None)
    )

    day_pct = (day_usd / day_cap * 100.0) if (day_cap and day_cap > 0) else 0.0
    month_pct = (month_usd / month_cap * 100.0) if (month_cap and month_cap > 0) else 0.0
    peak_pct = max(day_pct, month_pct)
    band_name = _quota_band(short=peak_pct / 100.0)

    return {
        "id": "api_lane",
        "label": "api-lane",
        "kind": "usd",
        "band": band_name,
        "day_usd": round(day_usd, 2),
        "day_cap_usd": round(day_cap, 2) if day_cap is not None else None,
        "day_pct": round(day_pct, 1) if day_cap is not None else None,
        "month_usd": round(month_usd, 2),
        "month_cap_usd": round(month_cap, 2) if month_cap is not None else None,
        "month_pct": round(month_pct, 1) if month_cap is not None else None,
        "running": int(running),
        "last_refusal": last_refusal,
        "source": spend_path if spend is not None else None,
    }


def _local_lane_quota(agents_root, agents_data, now):
    """Build normalized `local_lane` quota dict from `route/requests.jsonl` and active local helpers."""
    req_path = os.path.join(agents_root, "route", "requests.jsonl") if agents_root else None
    recent_30m = 0
    if req_path and os.path.isfile(req_path):
        try:
            lines = guard.read_tail(req_path, cap=256 * 1024)
        except OSError:
            lines = []
        for raw in lines:
            row = _row(raw)
            if row is None:
                continue
            ts = epoch(row.get("ts"))
            if ts is None:
                ts = parse_iso(row.get("iso"))
            if ts is not None and -60 <= now - ts <= 1800:
                recent_30m += 1

    active_local = sum(
        1 for r in ((agents_data or {}).get("agents") or [])
        if isinstance(r, dict) and r.get("lane") == "local" and r.get("state") in ("busy", "running")
    )
    if recent_30m == 0 and active_local == 0:
        return None
    return {
        "id": "local_lane",
        "label": "local-lane",
        "kind": "local",
        "band": "steady",
        "active": active_local,
        "reqs_30m": recent_30m,
        "source": req_path if (req_path and os.path.isfile(req_path)) else None,
    }


def auggie_usage(harness_root):
    """Read `<harness_root>/auggie-usage.json` written by `agentik-harness`; None when absent/invalid."""
    if not harness_root:
        return None
    path = os.path.join(harness_root, "auggie-usage.json")
    if not os.path.isfile(path):
        return None
    value = read_json(path)
    if not isinstance(value, dict):
        return None
    mtime = _mtime(path) or 0.0
    reset_at = parse_iso(value.get("reset_at")) or epoch(value.get("reset_at"))
    used_ratio = _figure(value.get("used_ratio"))
    if used_ratio is not None:
        used_ratio = round(max(0.0, min(1.0, used_ratio)), 4)
    credits_used = _figure(value.get("credits_used"))
    credits_ceiling = _figure(value.get("credits_ceiling"))
    credits_remaining = _figure(value.get("credits_remaining"))
    if used_ratio is None and credits_used is not None and credits_ceiling and credits_ceiling > 0:
        used_ratio = round(max(0.0, min(1.0, credits_used / credits_ceiling)), 4)
    elif used_ratio is None and credits_ceiling and credits_ceiling > 0 and credits_remaining is not None:
        used_ratio = round(max(0.0, min(1.0, (credits_ceiling - credits_remaining) / credits_ceiling)), 4)
    parsed = bool(value.get("parsed")) or (used_ratio is not None)
    return {
        "path": path,
        "mtime": mtime,
        "available": bool(value.get("available", True)),
        "parsed": parsed,
        "credits_used": credits_used,
        "credits_ceiling": credits_ceiling,
        "credits_remaining": credits_remaining,
        "used_ratio": used_ratio,
        "reset_at": reset_at,
    }


def _auggie_quota(harness_root, now):
    """Build normalized `auggie` quota row from `<harness_root>/auggie-usage.json`, or None when absent."""
    aug = auggie_usage(harness_root)
    if aug is None:
        return None
    ratio = aug.get("used_ratio")
    if not aug.get("parsed") or ratio is None:
        return {
            "id": "auggie",
            "label": "auggie",
            "kind": "auggie",
            "band": "?",
            "parsed": False,
            "used_ratio": None,
            "used_pct": None,
            "credits_used": aug.get("credits_used"),
            "credits_ceiling": aug.get("credits_ceiling"),
            "credits_remaining": aug.get("credits_remaining"),
            "reset_at": None,
            "reset_in": None,
            "source": aug["path"],
        }
    band_name = _quota_band(credits=ratio)
    reset_at = aug.get("reset_at")
    return {
        "id": "auggie",
        "label": "auggie",
        "kind": "auggie",
        "band": band_name,
        "parsed": True,
        "used_ratio": ratio,
        "used_pct": round(ratio * 100.0, 1),
        "credits_used": aug.get("credits_used"),
        "credits_ceiling": aug.get("credits_ceiling"),
        "credits_remaining": aug.get("credits_remaining"),
        "reset_at": iso(reset_at) if reset_at is not None else None,
        "reset_in": fmt_countdown((reset_at - now) if reset_at is not None else None),
        "source": aug["path"],
    }


def quotas(harness_root, session_roots_list, now, observer_root=None, include_standalone=False,
           agents_root=None, agents_data=None):
    """Normalized multi-bucket quota rows (`gemini`, `claude (agy)`, `claude (code)`, `auggie`, `api-lane`, `local-lane`); `[]` when unconfigured."""
    usage = agy_usage(harness_root, observer_root=observer_root)
    harness_present = bool(harness_root and os.path.isdir(harness_root))
    agents_present = bool(agents_root and os.path.isdir(agents_root))
    has_api_data = bool((agents_data or {}).get("api_lane"))
    multi_roots = len(session_roots_list or ()) > 1
    env_forced = os.environ.get("AGENTIK_OBSERVER_QUOTAS") == "1"
    if not (usage or harness_present or agents_present or has_api_data or multi_roots or include_standalone or env_forced):
        return []

    out = []
    buckets = (usage or {}).get("buckets") or {}
    agy_mtime = (usage or {}).get("mtime") or 0.0
    if "gemini" in buckets:
        g = buckets["gemini"]
        out.append(classify_quota_bucket(
            "gemini", "gemini", g["used_5h"], g["reset_5h"], g["used_7d"], g["reset_7d"],
            now, source_path=usage["path"],
        ))
    cl_agy = buckets.get("claude")
    if cl_agy is not None:
        out.append(classify_quota_bucket(
            "claude_agy", "claude (agy)", cl_agy["used_5h"], cl_agy["reset_5h"],
            cl_agy["used_7d"], cl_agy["reset_7d"], now, source_path=usage["path"],
        ))

    cc = claude_code_quota(session_roots_list, now)
    if cc is not None:
        show_cc = cl_agy is None
        if not show_cc:
            fresher = cc["at"] > agy_mtime + 5
            distinct = (
                cc.get("window") == NO_WINDOW
                or abs((cc["used_5h"] if cc["used_5h"] is not None else -1.0)
                       - (cl_agy["used_5h"] if cl_agy["used_5h"] is not None else -1.0)) >= 0.01
                or abs((cc["used_7d"] if cc["used_7d"] is not None else -1.0)
                       - (cl_agy["used_7d"] if cl_agy["used_7d"] is not None else -1.0)) >= 0.01
            )
            show_cc = fresher or distinct
        if show_cc:
            out.append(classify_quota_bucket(
                "claude_code", "claude (code)", cc["used_5h"], cc["reset_5h"],
                cc["used_7d"], cc["reset_7d"], now, source_path=cc["path"],
                window=cc.get("window"),
            ))

    api_row = _api_lane_quota(agents_root, agents_data, now)
    if api_row is not None:
        out.append(api_row)
    local_row = _local_lane_quota(agents_root, agents_data, now)
    if local_row is not None:
        out.append(local_row)
    aug_row = _auggie_quota(harness_root, now)
    if aug_row is not None:
        out.append(aug_row)
    return out


def _agy_mark(mark, ratio):
    if isinstance(mark, str) and mark in AGY_MARKS:
        return mark
    if ratio is not None:
        if ratio >= 0.90:
            return "RESPAWN"
        if ratio >= 0.80:
            return "CHECKPOINT"
    return "OK"


def _cid(value, own):
    """A conversation id of the sid shape other than the session's own; None otherwise."""
    if isinstance(value, str) and SID.match(value) and value != own:
        return value
    return None


def _mode(value):
    """`interactive` or `unattended`; None otherwise."""
    return value if value in ("interactive", "unattended") else None


def _abs_path(value):
    """An absolute path string that prints; None otherwise."""
    if isinstance(value, str) and value.startswith("/") and _printable(value):
        return value
    return None


def _pos_int(value):
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


def _str_list(value):
    if not isinstance(value, list):
        return []
    return [s.strip() for s in value if isinstance(s, str) and s.strip() and _printable(s)]


def agy_session_dir(harness_root, cid):
    """One Antigravity session's harness state directory (`meter.json`), read-only."""
    path = os.path.join(harness_root, "sessions", cid) if harness_root else ""
    out = {"sid": cid, "host": "agy", "dir": path, "exists": bool(path) and os.path.isdir(path),
           "readable": False, "errors": [], "activity": None, "helper_activity": None,
           "turn_ended": None, "calls": [], "limited": None, "respawn": None,
           "charter_path": None, "meter": None, "request": None, "respawn_config": None,
           "born": None}
    if not out["exists"]:
        return out
    try:
        names = os.listdir(path)
    except OSError as exc:
        out["errors"].append({"path": path, "what": "unreadable: %s" % (exc.strerror or exc)})
        return out
    out["readable"] = True
    errors = out["errors"]
    meter_path = os.path.join(path, "meter.json")
    raw = read_json(meter_path, errors)
    if isinstance(raw, dict):
        tokens = _figure(raw.get("estimated_tokens"))
        if tokens is None:
            tokens = _figure(raw.get("tokens"))
        ceiling = _figure(raw.get("ceiling_tokens"))
        ratio = _figure(raw.get("ratio"))
        if ratio is None and tokens is not None and ceiling is not None and ceiling > 0:
            ratio = round(tokens / float(ceiling), 4)
        pct = round(ratio * 100.0, 1) if ratio is not None else _figure(raw.get("pct_context"))
        mark = _agy_mark(raw.get("mark"), ratio)
        ts_at = (epoch(raw.get("updated_at_epoch"))
                 or parse_iso(raw.get("updated_at"))
                 or parse_iso(raw.get("ts"))
                 or _mtime(meter_path))
        started_at = (epoch(raw.get("started_at_epoch"))
                      or parse_iso(raw.get("started_at"))
                      or parse_iso(raw.get("started")))
        running_sub = raw.get("running_subagents")
        if isinstance(running_sub, bool) or not isinstance(running_sub, int) or running_sub < 0:
            running_sub = 0
        swarm_waves = raw.get("swarm_waves")
        if isinstance(swarm_waves, bool) or not isinstance(swarm_waves, int) or swarm_waves < 0:
            swarm_waves = 0
        reset_5h = parse_iso(raw.get("reset_5h"))
        if reset_5h is None:
            reset_5h = epoch(raw.get("reset_5h"))
        cwd = None
        for key in ("cwd", "workspace", "repo"):
            val = raw.get(key)
            if isinstance(val, str) and val:
                cwd = val
                break
        parent_cid = (_cid(raw.get("parent_cid"), cid)
                      or _cid(raw.get("parentConversationId"), cid))
        out["meter"] = {
            "handover_state": raw.get("handover_state") if isinstance(raw.get("handover_state"), str) else None,
            "handover_kind": raw.get("handover_kind") if isinstance(raw.get("handover_kind"), str) else None,
            "successor_cid": _cid(raw.get("successor_cid"), cid),
            "predecessor_cid": _cid(raw.get("predecessor_cid"), cid),
            "parent_cid": parent_cid,
            "handover_path": _abs_path(raw.get("handover_path")),
            "handed_over_at": epoch(raw.get("handed_over_at")),
            "handover_requested_at": epoch(raw.get("handover_requested_at")),
            "handover_mode": _mode(raw.get("handover_mode")),
            "session_mode": _mode(raw.get("session_mode")),
            "tags": _str_list(raw.get("tags")),
            "swarm_worker_names": _str_list(raw.get("swarm_worker_names")),
            "swarm_active": bool(raw.get("swarm_active", False)),
            "swarm_waves": swarm_waves,
            "swarm_worker": bool(raw.get("swarm_worker", False)),
            "worker_name": raw.get("worker_name") if isinstance(raw.get("worker_name"), str) and raw["worker_name"] else None,
            "worker_role": raw.get("worker_role") if isinstance(raw.get("worker_role"), str) and raw["worker_role"] else None,
            "agy_pid": _pos_int(raw.get("agy_pid")),
            "client_pid": _pos_int(raw.get("client_pid")),
            "conversation_id": raw.get("conversation_id") or cid,
            "conversation_title": raw.get("conversation_title") if isinstance(raw.get("conversation_title"), str) else None,
            "workspace": raw.get("workspace") if isinstance(raw.get("workspace"), str) else None,
            "repo": raw.get("repo") if isinstance(raw.get("repo"), str) else None,
            "cwd": cwd,
            "model": raw.get("model") if isinstance(raw.get("model"), str) else None,
            "agent_state": raw.get("agent_state") if isinstance(raw.get("agent_state"), str) else None,
            "tool_confirmation_pending": bool(raw.get("tool_confirmation_pending", False)),
            "running_subagents": running_sub,
            "estimated_tokens": int(tokens) if tokens is not None else None,
            "ceiling_tokens": int(ceiling) if ceiling is not None else None,
            "ratio": ratio,
            "pct_context": pct,
            "mark": mark,
            "zone": mark,
            "band": raw.get("band") if isinstance(raw.get("band"), str) else None,
            "quota_bucket": raw.get("quota_bucket") if raw.get("quota_bucket") in ("claude", "gemini") else None,
            "used_5h": _figure(raw.get("used_5h")),
            "used_7d": _figure(raw.get("used_7d")),
            "reset_5h_at": reset_5h,
            "started_at": started_at,
            "ts_at": ts_at,
        }
    elif raw is not None:
        errors.append({"path": meter_path, "what": "misshapen: not an object"})
    if out["meter"] is None:
        out["born"] = _born(path, names)
    return out


def agy_swarm(data_dir, cid):
    """Read `<data_dir>/brain/<cid>/.system_generated/swarm/` (`plan.json`, `members.json`, `board.jsonl`)."""
    if not data_dir or not cid:
        return None
    sdir = os.path.join(data_dir, "brain", cid, ".system_generated", "swarm")
    if not os.path.isdir(sdir):
        return None
    plan = read_json(os.path.join(sdir, "plan.json"))
    members_doc = read_json(os.path.join(sdir, "members.json"))
    swarm_doc = read_json(os.path.join(sdir, "swarm.json"))
    board_path = os.path.join(sdir, "board.jsonl")
    last_board_at = _mtime(board_path) if os.path.isfile(board_path) else None
    if os.path.isfile(board_path):
        try:
            blines = guard.read_tail(board_path, 16384)
        except OSError:
            blines = []
        for bline in reversed(blines):
            brow = _row(bline)
            if brow is None:
                continue
            bat = parse_iso(brow.get("created_at") or brow.get("time"))
            if bat is not None:
                last_board_at = bat
                break

    if not any((isinstance(plan, dict), isinstance(members_doc, dict),
                isinstance(swarm_doc, dict), last_board_at is not None)):
        return None

    goal = (plan.get("goal") if isinstance(plan, dict) else None) or {}
    tasks = (plan.get("tasks") if isinstance(plan, dict) and isinstance(plan.get("tasks"), dict) else {})
    title = (goal.get("title") if isinstance(goal, dict) and isinstance(goal.get("title"), str) else None)
    if not title and isinstance(members_doc, dict) and isinstance(members_doc.get("title"), str):
        title = members_doc["title"]
    goal_line = goal.get("line") if isinstance(goal, dict) and isinstance(goal.get("line"), str) else None

    workers = {}
    raw_members = members_doc.get("members") if isinstance(members_doc, dict) else None
    if isinstance(raw_members, dict):
        for name, info in sorted(raw_members.items()):
            if not isinstance(info, dict):
                continue
            role = str(info.get("role") or "worker")
            wcid = _cid(info.get("conversation_id") or info.get("conversationId"), cid)
            if role == "coordinator" or name == "coordinator":
                continue
            phase = str(info.get("phase") or info.get("desired_state") or "").upper()
            desired = str(info.get("desired_state") or "").upper()
            killed = bool(info.get("killed")) or phase == "KILLED" or desired == "KILLED"
            workers[name] = {
                "name": name,
                "cid": wcid,
                "role": "swarm_worker",
                "phase": phase or "UNKNOWN",
                "killed": killed,
                "model": info.get("model") or info.get("applied_model") or info.get("desired_model"),
                "task": tasks.get(name) if isinstance(tasks.get(name), str) else None,
            }
    for tname, tdesc in sorted(tasks.items()):
        if isinstance(tname, str) and tname not in workers and tname != "coordinator":
            workers[tname] = {
                "name": tname,
                "cid": None,
                "role": "swarm_worker",
                "phase": "PLANNED",
                "killed": False,
                "model": None,
                "task": tdesc if isinstance(tdesc, str) else None,
            }

    return {
        "path": sdir,
        "title": title,
        "goal_line": goal_line,
        "tasks": {k: v for k, v in tasks.items() if isinstance(k, str) and isinstance(v, str)},
        "workers": workers,
        "active_names": [w["name"] for w in workers.values() if not w["killed"]],
        "killed_names": [w["name"] for w in workers.values() if w["killed"]],
        "last_board_at": last_board_at,
    }


def agy_transcript_path(data_dir, cid):
    """`<data_dir>/brain/<cid>/.system_generated/logs/transcript.jsonl`; None when inputs empty."""
    if not data_dir or not cid:
        return None
    return os.path.join(data_dir, "brain", cid, ".system_generated", "logs", "transcript.jsonl")


_SENDER_CID_RE = re.compile(r"\bsender=([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})\b")
_CALLER_CID_RE = re.compile(
    r'invoked by a caller agent \(name: "[^"]*", id: "([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})"\)'
)
_ROOT_CID_RE = re.compile(
    r'rootConversationId(?:\\?["\s:=])+([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})'
)
_SUBAGENT_JSON_RE = re.compile(r"\{[^{}]*\"conversationId\"\s*:\s*\"[0-9a-fA-F-]{36}\"[^{}]*\}", re.DOTALL)
_FILE_URI_RE = re.compile(r"file://(/[^\"\s<>]+)")
_GIT_C_RE = re.compile(r"\bgit\s+-C\s+([^\s\"';&|]+)")
_CD_PATH_RE = re.compile(r"(?:^|&&|;)\s*cd\s+['\"]?(/[^'\"\s;&|]+)")
_GOAL_CMD_RE = re.compile(r"(?:^|\s|<USER_REQUEST>\s*)/goal(?:\s|$|\n)|/goal is a \[Slash Command\]")
_SWARM_CMD_RE = re.compile(r"(?:^|\s|<USER_REQUEST>\s*)/swarm(?:\s|$|\n)|/swarm is a \[Slash Command\]")
_NEGATED_PATH_LINE_RE = re.compile(
    r"\b(?:never|do\s+not|don't|must\s+not|avoid)\s+(?:touch|edit|modify|write|read|use)\b",
    re.IGNORECASE,
)
_SERVER_RESTART_RE = re.compile(r"stopped due to server restart", re.IGNORECASE)
_CANCELED_STATUSES = ("CANCELED", "CANCELLED")


def _unquote_arg(value):
    """Unwrap JSON-encoded tool_calls arg values (`'\"foo\"'` -> `'foo'`)."""
    if isinstance(value, str) and len(value) >= 2 and value[0] in ('"', "[", "{"):
        try:
            return json.loads(value)
        except (ValueError, RecursionError):
            return value
    return value


def _extract_generic_json_objects(content):
    """Parse JSON objects embedded in a GENERIC tool result string."""
    if not isinstance(content, str) or "{" not in content:
        return []
    objs = []
    for line in content.splitlines():
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                parsed = json.loads(s)
                if isinstance(parsed, dict):
                    objs.append(parsed)
            except (ValueError, RecursionError):
                pass
    if not objs:
        idx = content.find("{")
        ridx = content.rfind("}")
        if 0 <= idx < ridx:
            try:
                parsed = json.loads(content[idx:ridx + 1])
                if isinstance(parsed, dict):
                    objs.append(parsed)
            except (ValueError, RecursionError):
                pass
    for match in _SUBAGENT_JSON_RE.finditer(content):
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, dict) and parsed not in objs:
                objs.append(parsed)
        except (ValueError, RecursionError):
            pass
    return objs


def _cid_from_transcript_path(path):
    """Extract `<cid>` from `.../brain/<cid>/.system_generated/logs/transcript.jsonl`, or None."""
    parts = os.path.normpath(path).split(os.sep)
    if len(parts) >= 5 and parts[-5] == "brain" and parts[-3:] == [".system_generated", "logs", "transcript.jsonl"]:
        cand = parts[-4]
        if SID.match(cand):
            return cand
    return None


def _call_id(row):
    for key in ("tool_call_id", "toolCallId", "call_id", "callId"):
        value = row.get(key)
        if isinstance(value, str) and value:
            return value
    return None


class _PendingRoles:
    """Use call identity across planner steps and order only for legacy unkeyed pairs."""

    def __init__(self):
        self.keyed = {}
        self.legacy = deque()

    def add(self, call, args):
        role = _unquote_arg(args.get("Role")) or _unquote_arg(args.get("TypeName"))
        model = _unquote_arg(args.get("Model"))
        pair = (role if isinstance(role, str) else "subagent",
                model if isinstance(model, str) and model != "inherit" else None)
        key = _call_id(call) or call.get("id")
        if isinstance(key, str) and key:
            self.keyed[key] = pair
        else:
            self.legacy.append(pair)

    def take(self, row, result):
        key = _call_id(result) or _call_id(row)
        if key:
            return self.keyed.pop(key, ("subagent", None))
        return self.legacy.popleft() if self.legacy else ("subagent", None)


def agy_transcript(path, cap=guard.TAIL_CAP):
    """Structured turn state from an Antigravity `transcript.jsonl`'s last `cap` bytes.

    Read strictly through `guard.read_tail` (and `guard.read_head_line` for `step_index == 0`
    when the tail begins past step 0). Returns None when the file is absent, unreadable, or
    holds no JSON objects.
    """
    if not path:
        return None
    try:
        lines = guard.read_tail(path, cap)
    except OSError:
        return None
    parsed_rows = [(line, r) for line in lines for r in (_row(line),) if r is not None]
    if not parsed_rows:
        return None
    rows = [r for _line, r in parsed_rows]
    own_cid = _cid_from_transcript_path(path)

    last_at = None
    model = None
    tokens = None
    last_planner = None  # (idx, at, status, calls)
    last_user_idx = -1
    user_turns = 0  # USER_INPUT rows within the tail: a lower bound on a long transcript
    seen_user_explicit = False
    last_user_at = None  # the newest USER_INPUT's time: the owner's own input, never a system wakeup
    last_system_idx = -1
    generic_done = 0
    generic_running = []
    generic_waiting = []
    direct_ask = None
    direct_approval = None
    last_error = None
    canceled = False
    canceled_at = None

    is_goal = False
    is_swarm_coordinator = False
    is_swarm_worker = False
    caller_cid = None
    fallback_root_cid = None
    roles = _PendingRoles()
    spawned_by_cid = {}
    killed_names = set()
    killed_cids = set()
    kill_all_subagents = False
    tool_hints = []
    prose_hints = []

    if rows[0].get("step_index") != 0:
        try:
            head_line = guard.read_head_line(path)
        except OSError:
            head_line = ""
        head_row = _row(head_line) if head_line else None
        if head_row is not None and head_row.get("step_index") == 0:
            head_type = head_row.get("type") or ""
            head_content = str(head_row.get("content") or "")
            if head_type == "SYSTEM_MESSAGE":
                if "[swarm]" in head_content or "[board]" in head_content:
                    is_swarm_worker = True
                m_call = _CALLER_CID_RE.search(head_content) or _SENDER_CID_RE.search(head_content)
                if m_call and SID.match(m_call.group(1)) and m_call.group(1) != own_cid:
                    caller_cid = m_call.group(1)
            elif head_type == "USER_INPUT" or head_row.get("source") == "USER_EXPLICIT":
                seen_user_explicit = True
                if _GOAL_CMD_RE.search(head_content):
                    is_goal = True
                if _SWARM_CMD_RE.search(head_content):
                    is_swarm_coordinator = True

    def _add_hint(bucket, cand):
        if isinstance(cand, str) and cand.startswith("/") and _printable(cand):
            if cand in bucket:
                bucket.remove(cand)
            bucket.append(cand)

    def _add_prose_uris(text):
        for line in text.splitlines():
            if _NEGATED_PATH_LINE_RE.search(line):
                continue
            for m in _FILE_URI_RE.finditer(line):
                _add_hint(prose_hints, m.group(1))

    for i, (raw_line, row) in enumerate(parsed_rows):
        at = parse_iso(row.get("created_at") or row.get("timestamp"))
        if at is None:
            at = epoch(row.get("at"))
        if at is not None:
            last_at = at
        rtype = row.get("type") or ""
        status = str(row.get("status") or "").upper()
        content_str = str(row.get("content") or "")
        if fallback_root_cid is None and (
                "ANTIGRAVITY_SOURCE_METADATA" in content_str
                or "ANTIGRAVITY_SOURCE_METADATA" in raw_line):
            m_root = _ROOT_CID_RE.search(content_str) or _ROOT_CID_RE.search(raw_line)
            if m_root and SID.match(m_root.group(1)) and m_root.group(1) != own_cid:
                fallback_root_cid = m_root.group(1)

        if rtype == "PLANNER_RESPONSE":
            if isinstance(row.get("model"), str) and row["model"]:
                model = row["model"]
            if "input_tokens" in row:
                inp = _figure(row.get("input_tokens")) or 0
                cread = _figure(row.get("cache_read_tokens")) or 0
                outp = _figure(row.get("output_tokens")) or 0
                exact = int(inp + cread + outp)
                if exact > 0:
                    tokens = exact
            calls = [c for c in (row.get("tool_calls") or [])
                     if isinstance(c, dict) and isinstance(c.get("name"), str)]
            roles.legacy.clear()
            for call in calls:
                cname = call["name"]
                cargs = call.get("args") if isinstance(call.get("args"), dict) else {}
                if cname == "swarm":
                    act = _unquote_arg(cargs.get("action"))
                    if act in ("add", "title", "status"):
                        is_swarm_coordinator = True
                    elif act == "kill":
                        kname = _unquote_arg(cargs.get("name"))
                        if isinstance(kname, str) and kname:
                            killed_names.add(kname)
                elif cname == "invoke_subagent":
                    roles.add(call, cargs)
                elif cname == "manage_subagents":
                    act = _unquote_arg(cargs.get("Action"))
                    if act == "kill_all":
                        kill_all_subagents = True
                    elif act == "kill":
                        cids_arg = _unquote_arg(cargs.get("ConversationIds"))
                        if isinstance(cids_arg, list):
                            for kcid in cids_arg:
                                if isinstance(kcid, str) and SID.match(kcid):
                                    killed_cids.add(kcid)
                elif cname in ("read_file", "edit_file", "write_file", "run_workflow"):
                    for pkey in ("Path", "Cwd", "ScriptPath"):
                        pval = _unquote_arg(cargs.get(pkey))
                        if isinstance(pval, str) and pval.startswith("/"):
                            _add_hint(tool_hints, pval)
                elif cname == "run_command":
                    cmdline = _unquote_arg(cargs.get("CommandLine"))
                    if isinstance(cmdline, str):
                        for m in _GIT_C_RE.finditer(cmdline):
                            _add_hint(tool_hints, m.group(1))
                        for m in _CD_PATH_RE.finditer(cmdline):
                            _add_hint(tool_hints, m.group(1))
            last_planner = (i, at or last_at, status, calls)
            generic_done = 0
            generic_running = []
            generic_waiting = []
            direct_ask = None
            direct_approval = None
            if status in _CANCELED_STATUSES:
                canceled = True
                canceled_at = at or last_at
            else:
                canceled = False
                canceled_at = None
            if status == "DONE":
                last_error = None
            elif status == "ERROR":
                msg = str(row.get("content") or row.get("error") or "")
                last_error = {"at": at or last_at, "message": msg[:120],
                              "rate_limit": bool(AGY_RATE_LIMIT_RE.search(msg))}
        elif rtype == "USER_INPUT" or row.get("source") == "USER_EXPLICIT":
            user_turns += 1
            seen_user_explicit = True
            if at is not None:
                last_user_at = at
            if _GOAL_CMD_RE.search(content_str):
                is_goal = True
            if _SWARM_CMD_RE.search(content_str):
                is_swarm_coordinator = True
            _add_prose_uris(content_str)
            last_user_idx = i
            last_error = None
            direct_ask = None
            direct_approval = None
            canceled = False
            canceled_at = None
        elif rtype == "SYSTEM_MESSAGE":
            last_system_idx = i
            if "[swarm]" in content_str or "[board]" in content_str:
                if not is_swarm_coordinator:
                    is_swarm_worker = True
            if (row.get("step_index") == 0 or not seen_user_explicit) and caller_cid is None:
                m_call = _CALLER_CID_RE.search(content_str) or _SENDER_CID_RE.search(content_str)
                if m_call and SID.match(m_call.group(1)) and m_call.group(1) != own_cid:
                    caller_cid = m_call.group(1)
            if _SERVER_RESTART_RE.search(content_str):
                canceled = True
                canceled_at = at or last_at
                generic_running = []
                generic_waiting = []
                direct_ask = None
                direct_approval = None
            _add_prose_uris(content_str)
        elif rtype == "ASK_QUESTION":
            direct_ask = (at or last_at) if status not in ("DONE",) + _CANCELED_STATUSES else None
        elif rtype == "GENERIC":
            _add_prose_uris(content_str)
            for obj in _extract_generic_json_objects(content_str):
                # `invoke_subagent` output: `{"conversationId": "...", "workspaceUris": [...]}`
                sub_cid = obj.get("conversationId")
                if isinstance(sub_cid, str) and SID.match(sub_cid):
                    role_label, sub_model = roles.take(row, obj)
                    ws_uris = obj.get("workspaceUris") if isinstance(obj.get("workspaceUris"), list) else []
                    ws_first = None
                    for uri in ws_uris:
                        if isinstance(uri, str) and uri.startswith("file:///"):
                            ws_first = uri[len("file://"):]
                            _add_hint(tool_hints, ws_first)
                            break
                    spawned_by_cid[sub_cid] = {
                        "cid": sub_cid,
                        "kind": "subagent",
                        "name": role_label,
                        "model": sub_model,
                        "workspace": ws_first,
                        "killed": False,
                    }
                # `swarm` `add` output: `{"status": "added", "name": "...", "conversation_id": "..."}`
                sw_cid = obj.get("conversation_id")
                if isinstance(sw_cid, str) and SID.match(sw_cid) and obj.get("name"):
                    is_swarm_coordinator = True
                    wname = str(obj["name"])
                    killed_names.discard(wname)
                    spawned_by_cid[sw_cid] = {
                        "cid": sw_cid,
                        "kind": "swarm",
                        "name": wname,
                        "model": obj.get("model") or obj.get("model_display_name"),
                        "workspace": None,
                        "killed": obj.get("status") == "killed",
                    }
                if isinstance(obj.get("workers"), list):
                    is_swarm_coordinator = True
                    for wobj in obj["workers"]:
                        if isinstance(wobj, dict) and isinstance(wobj.get("conversation_id"), str) and SID.match(wobj["conversation_id"]):
                            wname = str(wobj.get("name") or wobj["conversation_id"][:8])
                            killed_names.discard(wname)
                            spawned_by_cid[wobj["conversation_id"]] = {
                                "cid": wobj["conversation_id"],
                                "kind": "swarm",
                                "name": wname,
                                "model": wobj.get("model") or wobj.get("model_display_name"),
                                "workspace": None,
                                "killed": wobj.get("status") == "killed",
                            }
            if row.get("tool_confirmation_pending") is True or status in AGY_WAITING_STATUSES:
                generic_waiting.append((at or last_at, status, content_str))
            elif status == "RUNNING":
                generic_running.append((at or last_at, content_str))
            elif status == "DONE":
                generic_done += 1
            elif status in _CANCELED_STATUSES:
                generic_done += 1
                canceled = True
                canceled_at = at or last_at
                generic_running = []
                generic_waiting = []
                direct_ask = None
                direct_approval = None
            elif status == "ERROR":
                generic_done += 1
                msg = str(row.get("content") or row.get("error") or "")
                last_error = {"at": at or last_at, "message": msg[:120],
                              "rate_limit": bool(AGY_RATE_LIMIT_RE.search(msg))}
        if row.get("tool_confirmation_pending") is True:
            tool_name = row.get("tool") if isinstance(row.get("tool"), str) else None
            direct_approval = {"tool": tool_name, "at": at or last_at}

    if caller_cid is None and fallback_root_cid is not None:
        caller_cid = fallback_root_cid

    for entry in spawned_by_cid.values():
        if entry["cid"] in killed_cids or entry["name"] in killed_names:
            entry["killed"] = True
        elif kill_all_subagents and entry["kind"] == "subagent":
            entry["killed"] = True

    active_planner = last_planner is not None and last_planner[0] > last_user_idx
    open_ask_question = None
    pending_approval = None
    open_subagents = None
    swarm_waiting = None
    open_command = None
    turn_ended_at = None

    if direct_ask is not None:
        open_ask_question = direct_ask
    elif active_planner:
        p_idx, p_at, p_status, p_calls = last_planner
        ask_calls = [c for c in p_calls if c["name"] == "ask_question"]
        if ask_calls and (generic_waiting or generic_done < len(p_calls)):
            open_ask_question = (generic_waiting[-1][0] if generic_waiting else None) or p_at or last_at

    if open_ask_question is None:
        if direct_approval is not None:
            pending_approval = direct_approval
        elif active_planner:
            p_idx, p_at, p_status, p_calls = last_planner
            approvals = [w for w in generic_waiting if w[1] in AGY_APPROVAL_STATUSES]
            if approvals:
                tool_name = p_calls[-1]["name"] if p_calls else None
                pending_approval = {"tool": tool_name, "at": approvals[-1][0] or p_at or last_at}

    if active_planner and open_ask_question is None and pending_approval is None:
        p_idx, p_at, p_status, p_calls = last_planner
        sub_calls = [c for c in p_calls if c["name"] == "invoke_subagent"]
        if sub_calls and (generic_done < len(p_calls) or generic_running):
            open_subagents = {"count": len(sub_calls), "at": p_at or last_at}
        wait_calls = [c for c in p_calls if c["name"] in ("swarm_wait", "schedule")]
        if open_subagents is None and last_system_idx < p_idx and wait_calls and (
                generic_done < len(p_calls) or generic_running or generic_waiting):
            swarm_waiting = p_at or last_at
        if open_subagents is None and swarm_waiting is None:
            cmd_calls = [c for c in p_calls
                         if c["name"] not in ("ask_question", "invoke_subagent", "swarm_wait", "schedule")]
            if cmd_calls and (generic_done < len(p_calls) or generic_running):
                chosen = next((c for c in reversed(cmd_calls) if c["name"] == "run_command"), cmd_calls[-1])
                args = chosen.get("args") if isinstance(chosen.get("args"), dict) else {}
                cmd_str = _unquote_arg(args.get("CommandLine"))
                cmd_str = cmd_str if isinstance(cmd_str, str) else None
                cmd_at = (generic_running[-1][0] if generic_running else None) or p_at or last_at
                open_command = {"tool": chosen["name"], "command": cmd_str, "at": cmd_at}
        if not p_calls and p_status == "DONE" and last_error is None and last_system_idx < p_idx:
            turn_ended_at = p_at or last_at

    if canceled:
        open_ask_question = None
        pending_approval = None
        open_subagents = None
        swarm_waiting = None
        open_command = None

    merged_hints = list(reversed(tool_hints))
    for hint in reversed(prose_hints):
        if hint not in merged_hints:
            merged_hints.append(hint)

    return {
        "path": path,
        "at": last_at,
        "model": model,
        "tokens": tokens,
        "open_ask_question": open_ask_question,
        "pending_approval": pending_approval,
        "open_subagents": open_subagents,
        "swarm_waiting": swarm_waiting,
        "open_command": open_command,
        "turn_ended_at": turn_ended_at,
        "canceled": canceled,
        "canceled_at": canceled_at,
        "error": last_error,
        "user_turns": user_turns,
        "last_user_at": last_user_at,
        "is_goal": is_goal,
        "is_swarm_coordinator": is_swarm_coordinator,
        "is_swarm_worker": is_swarm_worker and not is_swarm_coordinator,
        "caller_cid": caller_cid,
        "spawned_children": list(spawned_by_cid.values()),
        "workspace_hints": merged_hints,
    }


# ---- the join --------------------------------------------------------------

def _chain(files, process, request, cwd):
    respawn = files.get("respawn") or {}
    if isinstance(respawn.get("chain"), str) and respawn["chain"]:
        return respawn["chain"]
    launcher = (process or {}).get("launcher")
    if not launcher:
        return None
    if launcher.get("chain"):
        return launcher["chain"]
    profile = launcher.get("profile") or request.get("profile")
    if cwd and profile:
        return "%s-%s" % (os.path.basename(os.path.normpath(cwd)), profile)
    return None


def _has_stamp_files(files):
    return any(files.get(k) for k in ("activity", "helper_activity", "turn_ended"))


def _ended_after_activity(files):
    """The turn ended at or after the newest activity stamp, as `verdict.turn_ended_after_activity`
    reads it: the case the wake reader serves."""
    ended, act = (files.get("turn_ended") or {}).get("at"), (files.get("activity") or {}).get("at")
    return ended is not None and (act is None or ended >= act)


def _recent(files, now, horizon):
    """Whether the meter or the request was written within the horizon."""
    for name in ("meter.json", "request.json"):
        mtime = _mtime(os.path.join(files["dir"], name))
        if mtime is not None and now - mtime <= horizon:
            return True
    return False


def _agy_band(meter, usage, files, model=None):
    """Merge per-session `meter.json` quota fields with the model's bucket in `<harness_root>/agy-usage.json`."""
    bucket_name = meter.get("quota_bucket") or agy_bucket_for_model(model)
    u = None
    if usage:
        buckets = usage.get("buckets")
        if isinstance(buckets, dict):
            u = buckets.get(bucket_name)
        else:
            u = usage
    used_5h = meter.get("used_5h") if meter.get("used_5h") is not None else (u or {}).get("used_5h")
    used_7d = meter.get("used_7d") if meter.get("used_7d") is not None else (u or {}).get("used_7d")
    reset_5h = meter.get("reset_5h_at") if meter.get("reset_5h_at") is not None else (u or {}).get("reset_5h")
    reset_7d = (u or {}).get("reset_7d")
    band_name = meter.get("band")
    if all(v is None for v in (used_5h, used_7d, reset_5h, reset_7d, band_name)):
        return None
    meter_path = os.path.join(files["dir"], "meter.json") if files.get("meter") and files.get("dir") else None
    path = (usage or {}).get("path") if u else (meter_path or (usage or {}).get("path"))
    return {"path": path, "bucket": bucket_name,
            "resets_at": reset_5h if reset_5h is not None else reset_7d,
            "reset_5h": reset_5h, "reset_7d": reset_7d,
            "used_5h": used_5h, "used_7d": used_7d, "band": band_name}


# An unattended successor's own stamp counts as use only this long after the handover, and the owner's
# step in a predecessor only this long after it: the handover turn's tail (design/46 section 4, ~15 s)
# writes the first stamps of both.
SUCCESSOR_SETTLE = 120


def _newest_at(session):
    """The newest meter or transcript stamp of a joined session dict; None without one."""
    if not session:
        return None
    times = [t for t in ((session.get("meter") or {}).get("ts_at"),
                         (session.get("agy_transcript") or {}).get("at")) if t is not None]
    return max(times) if times else None


def _link_lineage_and_parents(raw_by_cid):
    """Link `predecessor_cid <-> successor_cid` lineage and `/swarm` / subagent `parent_cid`."""
    # 1. Reverse successor -> predecessor linkage & handover_path inheritance
    for cid, rec in sorted(raw_by_cid.items()):
        meter = rec["meter"]
        succ_cid = meter.get("successor_cid")
        if succ_cid and succ_cid in raw_by_cid and succ_cid != cid:
            succ_rec = raw_by_cid[succ_cid]
            if not succ_rec["meter"].get("predecessor_cid"):
                succ_rec["meter"]["predecessor_cid"] = cid
            if not succ_rec["meter"].get("handover_path") and meter.get("handover_path"):
                succ_rec["meter"]["handover_path"] = meter["handover_path"]

    for cid, rec in sorted(raw_by_cid.items()):
        chain = [cid]
        seen = {cid}
        cur = rec["meter"].get("predecessor_cid")
        handover_path = rec["meter"].get("handover_path")
        while cur and cur not in seen and len(chain) < 16:
            seen.add(cur)
            chain.insert(0, cur)
            prev_rec = raw_by_cid.get(cur)
            if not prev_rec:
                break
            if not handover_path and prev_rec["meter"].get("handover_path"):
                handover_path = prev_rec["meter"]["handover_path"]
            cur = prev_rec["meter"].get("predecessor_cid")
        rec["predecessor_cid"] = rec["meter"].get("predecessor_cid")
        if len(chain) > 1:
            hname = os.path.basename(handover_path) if handover_path else None
            rec["lineage"] = {
                "chain": chain,
                "predecessor_cid": rec["predecessor_cid"],
                "successor_cid": rec["meter"].get("successor_cid"),
                "label": " -> ".join(c[:8] for c in chain),
                "handover_path": handover_path,
                "handover_name": hname,
            }
        else:
            rec["lineage"] = None

    # 2. Link `/swarm` workers and `invoke_subagent` subagents to parent Coordinator
    for cid, rec in sorted(raw_by_cid.items()):
        meter = rec["meter"]
        if meter.get("parent_cid") and meter["parent_cid"] != cid:
            rec["parent_cid"] = meter["parent_cid"]
            rec["worker_name"] = meter.get("worker_name")
            rec["worker_role"] = meter.get("worker_role") or ("swarm_worker" if meter.get("swarm_worker") else "subagent")

    for pcid, prec in sorted(raw_by_cid.items()):
        swarm = prec.get("swarm")
        if swarm:
            for wname, winfo in sorted(swarm["workers"].items()):
                wcid = winfo.get("cid")
                if not wcid or wcid == pcid or wcid not in raw_by_cid:
                    continue
                child = raw_by_cid[wcid]
                if not child.get("parent_cid"):
                    child["parent_cid"] = pcid
                if child.get("parent_cid") == pcid:
                    child["worker_name"] = child.get("worker_name") or wname
                    child["worker_role"] = "swarm_worker"
                    child["worker_killed"] = bool(child.get("worker_killed") or winfo.get("killed"))
                    child["worker_task"] = child.get("worker_task") or winfo.get("task")
                    if not child["meter"].get("model") and winfo.get("model"):
                        child["swarm_model"] = winfo["model"]

        tx = prec.get("tx") or {}
        for spawned in tx.get("spawned_children") or []:
            scid = spawned.get("cid")
            if not scid or scid == pcid or scid not in raw_by_cid:
                continue
            child = raw_by_cid[scid]
            if not child.get("parent_cid"):
                child["parent_cid"] = pcid
            if child.get("parent_cid") == pcid:
                child["worker_name"] = child.get("worker_name") or spawned.get("name")
                child["worker_role"] = (child.get("worker_role")
                                        or ("swarm_worker" if spawned.get("kind") == "swarm" else "subagent"))
                child["worker_killed"] = bool(child.get("worker_killed") or spawned.get("killed"))
                if spawned.get("workspace") and not child.get("spawned_workspace"):
                    child["spawned_workspace"] = spawned["workspace"]
                if spawned.get("model") and not child.get("swarm_model"):
                    child["swarm_model"] = spawned["model"]

    for cid, rec in sorted(raw_by_cid.items()):
        if rec.get("parent_cid"):
            continue
        tx = rec.get("tx") or {}
        caller = _cid(tx.get("caller_cid"), cid)
        if caller and (caller not in raw_by_cid or raw_by_cid[caller].get("parent_cid") != cid):
            rec["parent_cid"] = caller
            rec["worker_role"] = rec.get("worker_role") or ("swarm_worker" if tx.get("is_swarm_worker") else "subagent")

    # Break any accidental parent cycles deterministically
    for cid, rec in sorted(raw_by_cid.items()):
        seen = {cid}
        cur = rec.get("parent_cid")
        while cur:
            if cur in seen:
                rec["parent_cid"] = None
                break
            seen.add(cur)
            cur = (raw_by_cid.get(cur) or {}).get("parent_cid")


def _resolve_agy_workspaces(raw_by_cid, allowed_sandboxes, state_roots):
    """Resolve each Antigravity session's workspace strictly in order (a) -> (b) -> (c) -> (d)."""
    resolved = {}

    def _clean(cand):
        if not cand or is_ignored_workspace(cand, allowed_sandboxes=allowed_sandboxes, state_roots=state_roots):
            return None
        repo = find_repo(cand)
        if repo and not is_ignored_workspace(repo, allowed_sandboxes=allowed_sandboxes, state_roots=state_roots):
            return cand if os.path.isdir(cand) else repo
        if os.path.isdir(cand):
            return cand
        return cand

    # Pass (a): direct meter workspace / cwd / repo / handover_path git root
    for cid, rec in sorted(raw_by_cid.items()):
        meter = rec["meter"]
        launch = rec.get("launch") or {}
        ws = None
        for cand in (meter.get("workspace"), meter.get("cwd"),
                     meter.get("repo") if isinstance(meter.get("repo"), str) and meter["repo"].startswith("/") else None,
                     launch.get("workspace")):
            ws = _clean(cand)
            if ws:
                break
        if not ws and meter.get("handover_path"):
            hpath = meter["handover_path"]
            if not is_ignored_workspace(hpath, allowed_sandboxes=allowed_sandboxes, state_roots=state_roots):
                hrepo = find_repo(hpath)
                ws = _clean(hrepo)
        if ws:
            resolved[cid] = ws

    # Pass (b): RESPAWN predecessor's workspace
    for cid, rec in sorted(raw_by_cid.items()):
        if cid in resolved:
            continue
        seen = {cid}
        cur = rec.get("predecessor_cid")
        while cur and cur not in seen:
            seen.add(cur)
            if cur in resolved:
                resolved[cid] = resolved[cur]
                break
            cur = (raw_by_cid.get(cur) or {}).get("predecessor_cid")

    # Pass (c): Parent Coordinator's workspace (including spawned workspaceUris)
    for cid, rec in sorted(raw_by_cid.items()):
        if cid in resolved:
            continue
        sws = _clean(rec.get("spawned_workspace"))
        if sws:
            resolved[cid] = sws
            continue
        seen = {cid}
        cur = rec.get("parent_cid")
        while cur and cur not in seen:
            seen.add(cur)
            if cur in resolved:
                resolved[cid] = resolved[cur]
                break
            cur = (raw_by_cid.get(cur) or {}).get("parent_cid")

    # Pass (d): Non-dotdir repository paths in transcript.jsonl
    for cid, rec in sorted(raw_by_cid.items()):
        if cid in resolved:
            continue
        tx = rec.get("tx") or {}
        hints = tx.get("workspace_hints") or []
        best_dir = None
        for hint in hints:
            if is_ignored_workspace(hint, allowed_sandboxes=allowed_sandboxes, state_roots=state_roots):
                continue
            repo = find_repo(hint)
            if repo and not is_ignored_workspace(repo, allowed_sandboxes=allowed_sandboxes, state_roots=state_roots):
                resolved[cid] = repo
                break
            if best_dir is None and os.path.isdir(hint):
                best_dir = hint
        if cid not in resolved and best_dir:
            resolved[cid] = best_dir

    return resolved


def _link_successors(out, bound_cids, now, horizon):
    """Set each session's `successor`: None without a `successor_cid`, else `{cid, exists, attached, active, at}`."""
    by_cid = {s["sid"]: s for s in out}
    for session in out:
        session["successor"] = None
        session["parked_for_predecessor"] = False
        session["successor_visited"] = False
    for session in out:
        meter = session.get("meter") or {}
        cid = meter.get("successor_cid")
        if not cid:
            continue
        other = by_cid.get(cid)
        other_meter = (other or {}).get("meter") or {}
        other_tx = (other or {}).get("agy_transcript") or {}
        at = _newest_at(other)
        handed = meter.get("handed_over_at")
        attached = cid in bound_cids
        mode = other_meter.get("session_mode") or meter.get("handover_mode")
        turns = other_tx.get("user_turns") or 0
        if mode == "unattended":
            used = at is not None and handed is not None and at > handed + SUCCESSOR_SETTLE
        else:
            other_pid = other_meter.get("agy_pid")
            pid_visited = bool(other_pid) and other_pid != meter.get("agy_pid")
            other_updated = other_meter.get("ts_at") or other_meter.get("updated_at")
            other_turn_ended = other_tx.get("turn_ended_at")
            anchor = other_turn_ended if other_turn_ended is not None else handed
            stamp_visited = (other_updated is not None and anchor is not None
                             and other_updated > anchor + SUCCESSOR_SETTLE)
            used = turns >= 2 or pid_visited or stamp_visited
        if other is not None and (used or attached):
            other["successor_visited"] = True
        active = attached or used
        session["successor"] = {"cid": cid, "exists": other is not None, "attached": attached,
                                "active": active, "at": at, "mode": mode or "interactive",
                                "turns": turns}
        # While the predecessor is still within horizon and pointing the owner at an unattached
        # interactive successor, suppress duplicate standalone display of the parked stub.
        pred_basis = [t for t in (handed, _newest_at(session)) if t is not None]
        pred_within_horizon = bool(pred_basis) and (now - max(pred_basis) <= horizon)
        if other is not None and not active and (mode or "interactive") == "interactive" and pred_within_horizon:
            other["parked_for_predecessor"] = True


def _correlate_bare_agys(unbound_rows, out, bound_cids, launches_by_pid, launches_by_sup,
                         procs, now, horizon, allow_lsof, allowed_sandboxes, state_roots):
    """Bind bare `agy` processes (no `-r <cid>` on argv) to active `agy` conversations; return unmatched count."""
    if not unbound_rows:
        return 0
    by_cid = {s["sid"]: s for s in out}
    children_of_pid = {}
    for p in procs:
        children_of_pid.setdefault(p["ppid"], []).append(p["pid"])

    remaining = []
    # Pass 1: exact PID / client_pid / launches/*.json correlation
    for row in unbound_rows:
        pid = row["pid"]
        matched_cid = launches_by_pid.get(pid) or launches_by_sup.get(row["ppid"])
        if not matched_cid or matched_cid in bound_cids or matched_cid not in by_cid:
            matched_cid = None
            desc_pids = {pid} | set(children_of_pid.get(pid, ()))
            cands = []
            for s in out:
                if s["sid"] in bound_cids or s.get("process") is not None:
                    continue
                m = s.get("meter") or {}
                if m.get("agy_pid") in desc_pids or m.get("client_pid") in desc_pids:
                    cands.append(s)
            if cands:
                cands.sort(key=lambda s: (-(_newest_at(s) or 0.0), s["sid"]))
                matched_cid = cands[0]["sid"]
        if matched_cid and matched_cid in by_cid and matched_cid not in bound_cids:
            target = by_cid[matched_cid]
            target["process"] = row
            if not target.get("model") or target["model"] == "auto":
                target["model"] = row.get("model") or target.get("model")
            bound_cids.add(matched_cid)
        else:
            remaining.append(row)

    if not remaining:
        return 0

    # Pass 2: workspace / cwd correlation (`--cwd`/`--add-dir` on argv, or bounded `lsof` when live)
    need_lsof = [r["pid"] for r in remaining if not r.get("cwd")] if allow_lsof else []
    lsof_map = lsof_cwds(need_lsof) if need_lsof else {}

    still_unmatched = 0
    for row in remaining:
        raw_cwd = row.get("cwd") or lsof_map.get(row["pid"])
        if not raw_cwd or is_ignored_workspace(raw_cwd, allowed_sandboxes=allowed_sandboxes, state_roots=state_roots):
            still_unmatched += 1
            continue
        row_repo = find_repo(raw_cwd)
        row_target = os.path.realpath(row_repo or os.path.abspath(raw_cwd))
        row_started = (now - row["elapsed"]) if row.get("elapsed") is not None else None

        cands = []
        for s in out:
            if s["sid"] in bound_cids or s.get("process") is not None or s.get("parent_cid") is not None:
                continue
            s_loc = s.get("repo") or s.get("cwd")
            if not s_loc or os.path.realpath(s_loc) != row_target:
                continue
            newest_stamp = _newest_at(s)
            if newest_stamp is not None and now - newest_stamp > horizon:
                continue
            # Do not bind an older TUI tab by cwd heuristic to a fresh unattached interactive successor
            m = s.get("meter") or {}
            tx = s.get("agy_transcript") or {}
            if (s.get("predecessor_cid")
                    and (m.get("session_mode") or "interactive") != "unattended"
                    and (tx.get("user_turns") or 0) < 2):
                pred = by_cid.get(s["predecessor_cid"])
                if pred is not None:
                    continue
                s_born = m.get("started_at") or newest_stamp
                if row_started is not None and s_born is not None and row_started + 5 < s_born:
                    continue
            handed = 1 if m.get("successor_cid") else 0
            cands.append((handed, -(newest_stamp or 0.0), s["sid"], s))

        if cands:
            cands.sort(key=lambda item: item[:3])
            chosen = cands[0][3]
            chosen["process"] = row
            if not chosen.get("model") or chosen["model"] == "auto":
                chosen["model"] = row.get("model") or chosen.get("model")
            bound_cids.add(chosen["sid"])
        else:
            still_unmatched += 1
    return still_unmatched


def _gather_agy(harness_root, agy_data_dir, agys, unbound_agy_rows, procs, seen_sids, live_pids,
                nts, questions, now, horizon, allow_lsof, allowed_sandboxes, state_roots, project_cache):
    """Build joined session dicts for Antigravity (`agy`) sessions."""
    usage = agy_usage(harness_root) if harness_root else None
    harness_exists = bool(harness_root and os.path.isdir(harness_root))
    launches_by_cid, launches_by_pid, launches_by_sup = agy_launches(harness_root)
    cids = (set(agy_session_ids(harness_root))
            | set(agy_brain_ids(agy_data_dir))
            | set(agys)
            | set(launches_by_cid)) - seen_sids

    raw_by_cid = {}
    for cid in sorted(cids):
        files = agy_session_dir(harness_root, cid)
        meter = dict(files["meter"]) if files.get("meter") else {}
        tx_path = agy_transcript_path(agy_data_dir, cid) if agy_data_dir else None
        tx = agy_transcript(tx_path) if tx_path and os.path.isfile(tx_path) else None
        swarm = agy_swarm(agy_data_dir, cid) if agy_data_dir else None
        if tx and tx.get("tokens") is not None and meter.get("estimated_tokens") is None:
            ceiling = meter.get("ceiling_tokens") or 350000
            ratio = round(tx["tokens"] / float(ceiling), 4) if ceiling > 0 else 0.0
            mark = _agy_mark(meter.get("mark"), ratio)
            meter.update({"estimated_tokens": tx["tokens"], "ceiling_tokens": int(ceiling),
                          "ratio": ratio, "pct_context": round(ratio * 100.0, 1),
                          "mark": mark, "zone": mark})
        raw_by_cid[cid] = {
            "files": files,
            "meter": meter,
            "tx": tx,
            "swarm": swarm,
            "launch": launches_by_cid.get(cid),
            "parent_cid": None,
            "predecessor_cid": None,
            "lineage": None,
            "worker_name": None,
            "worker_role": None,
            "worker_killed": False,
            "worker_task": None,
            "spawned_workspace": None,
            "swarm_model": None,
        }

    _link_lineage_and_parents(raw_by_cid)
    resolved_ws = _resolve_agy_workspaces(raw_by_cid, allowed_sandboxes, state_roots)

    out = []
    for cid in sorted(raw_by_cid):
        rec = raw_by_cid[cid]
        files = rec["files"]
        meter = rec["meter"]
        tx = rec["tx"]
        swarm = rec["swarm"]
        process = agys.get(cid)
        ws = resolved_ws.get(cid)
        repo = find_repo(ws) if ws else None
        if repo and is_ignored_workspace(repo, allowed_sandboxes=allowed_sandboxes, state_roots=state_roots):
            repo = None
        cwd = ws or repo
        bare_repo_name = None
        if (not cwd and isinstance(meter.get("repo"), str) and meter["repo"]
                and not meter["repo"].startswith("/") and meter["repo"] != "agentik-agy"):
            bare_repo_name = meter["repo"]
        repo_name = (os.path.basename(repo) if repo
                     else (os.path.basename(os.path.normpath(cwd)) if cwd else bare_repo_name))
        project, project_tree = derive_project(cwd, repo=repo, cache=project_cache)

        started = None
        if process and process.get("elapsed") is not None:
            started = now - process["elapsed"]
        elif meter.get("started_at") is not None:
            started = meter["started_at"]
        elif meter.get("ts_at") is not None:
            started = meter["ts_at"]
        elif tx and tx.get("at") is not None:
            started = tx["at"]

        model = meter.get("model")
        if not model or model == "auto":
            model = (tx or {}).get("model") or rec.get("swarm_model") or (process or {}).get("model") or model

        night = nts.get(os.path.realpath(repo)) if repo else None
        if repo and repo not in questions:
            questions[repo] = open_questions(repo)

        tags = list(meter.get("tags") or [])
        is_goal = bool((tx or {}).get("is_goal") or "goal" in tags)
        is_swarm_coord = bool(swarm is not None
                              or (tx or {}).get("is_swarm_coordinator")
                              or meter.get("swarm_active")
                              or (meter.get("swarm_waves") or 0) > 0
                              or meter.get("swarm_worker_names"))

        # Check live charter if handover_path points into repo's history/sittings
        charter_path = None
        hpath = (rec.get("lineage") or {}).get("handover_path") or meter.get("handover_path")
        if hpath and os.path.isfile(hpath) and not is_ignored_workspace(
                hpath, allowed_sandboxes=allowed_sandboxes, state_roots=state_roots):
            charter_path = hpath

        session = dict(files)
        session.update({
            "sid": cid, "host": "agy", "root_exists": harness_exists,
            "process": process, "cwd": cwd, "profile": None, "model": model,
            "meter": meter or None, "chain": None,
            "charter_path": charter_path, "charter": charter(charter_path) if charter_path else None,
            "repo": repo, "repo_name": repo_name,
            "project": project, "project_tree": project_tree,
            "started": started,
            "transcript": {"path": tx["path"], "at": tx["at"]} if tx and tx.get("at") is not None else None,
            "agy_transcript": tx, "swarm": swarm,
            "parent_cid": rec.get("parent_cid"),
            "predecessor_cid": rec.get("predecessor_cid"),
            "lineage": rec.get("lineage"),
            "worker_name": rec.get("worker_name"),
            "worker_role": rec.get("worker_role"),
            "worker_killed": rec.get("worker_killed", False),
            "worker_task": rec.get("worker_task"),
            "is_goal": is_goal,
            "is_swarm_coordinator": is_swarm_coord,
            "wake_stop": None, "wake_pending": None, "call_returned": None,
            "ledger_rows": [], "ledger_path": None, "chain_lines": [],
            "stops": [], "night": night,
            "night_pid_alive": (night["pid"] in live_pids) if night and isinstance(night.get("pid"), int) else None,
            "band": _agy_band(meter, usage, files, model=model),
            "open_questions": questions.get(repo, []) if repo else [],
            "seat": None, "helpers": [], "dirty": None,
        })
        out.append(session)

    bound_cids = set(agys)
    unmatched_agys = _correlate_bare_agys(
        unbound_agy_rows, out, bound_cids, launches_by_pid, launches_by_sup,
        procs, now, horizon, allow_lsof, allowed_sandboxes, state_roots,
    )
    _link_successors(out, bound_cids, now, horizon)
    return out, unmatched_agys


def _synthetic_session(sid, host="claude", **fields):
    """Build a normalized session dict with default absent stamps for helper/API/script rows."""
    base = {
        "sid": sid, "host": host, "dir": "", "exists": False, "readable": False, "errors": [],
        "activity": None, "helper_activity": None, "turn_ended": None, "calls": [], "limited": None,
        "respawn": None, "charter_path": None, "charter": None, "meter": None, "request": None,
        "respawn_config": None, "born": None, "root_exists": True, "process": None,
        "cwd": None, "profile": None, "model": None, "chain": None,
        "repo": None, "repo_name": None, "project": "unassigned", "project_tree": False,
        "parent_cid": None, "predecessor_cid": None, "lineage": None,
        "started": None, "ended": None, "transcript": None,
        "wake_stop": None, "wake_pending": None, "call_returned": None,
        "ledger_rows": [], "ledger_path": None, "chain_lines": [],
        "stops": [], "night": None, "night_pid_alive": None, "band": None,
        "open_questions": [], "seat": None, "helpers": [], "dirty": None, "gate_jobs": [],
        "is_helper": False, "is_script": False, "worker_name": None, "worker_role": None,
        "script": None, "cost_usd": None, "what": None, "state": None, "reason": None,
        "last_tool": None, "last_tool_at": None, "source_path": None,
    }
    base.update(fields)
    return base


def _resolve_ws_location(cands, allowed_sandboxes, state_roots, project_cache):
    """Resolve `(cwd, repo, repo_name, project, project_tree)` from ordered workspace candidates."""
    cwd = None
    bare_repo_name = None
    for cand in cands:
        if not isinstance(cand, str) or not cand.strip():
            continue
        cand = cand.strip()
        if cand.startswith("/"):
            if not is_ignored_workspace(cand, allowed_sandboxes=allowed_sandboxes, state_roots=state_roots):
                cwd = cand
                break
        elif bare_repo_name is None:
            bare_repo_name = cand
    repo = find_repo(cwd) if cwd else None
    if repo and is_ignored_workspace(repo, allowed_sandboxes=allowed_sandboxes, state_roots=state_roots):
        repo = None
    repo_name = (
        os.path.basename(repo) if repo
        else (os.path.basename(os.path.normpath(cwd)) if cwd else bare_repo_name)
    )
    project, project_tree = derive_project(cwd, repo=repo, cache=project_cache)
    return cwd, repo, repo_name, project, project_tree


def _helper_worker_name(row):
    """Compact display label for a Claude/local/API helper row from `agents_status`."""
    if isinstance(row.get("worker_name"), str) and row["worker_name"].strip():
        return row["worker_name"].strip()
    what = (row.get("what") or "").strip() if isinstance(row.get("what"), str) else ""
    agent_type = (row.get("agent_type") or row.get("type") or "").strip()
    if row.get("lane") == "api" and what.startswith("api "):
        return what[4:].strip() or what
    if agent_type and what and not what.startswith(agent_type):
        return ("%s: %s" % (agent_type, what))[:40]
    return what or agent_type or str(row.get("id") or "?")[:8]


def _pid_is_live(pid, live_pids):
    """True when `pid` is alive in `live_pids`, or when no `ps` listing was supplied."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if not live_pids:
        return True
    return pid in live_pids


def _gather_api_lane(agents_root, by_sid, live_pids, nts, questions, now, horizon,
                     allowed_sandboxes, state_roots, project_cache):
    """Read `<agents_root>/api/` (`live/`, `fanouts/`, `runs/`) for attached children and parentless runs."""
    out = []
    claimed_pids = set()
    by_id = {}
    if not agents_root:
        return out, by_id, claimed_pids
    api_dir = os.path.join(agents_root, "api")
    if not os.path.isdir(api_dir):
        return out, by_id, claimed_pids

    runs_by_id = {}
    runs_by_fanout = {}
    runs_dir = os.path.join(api_dir, "runs")
    try:
        run_names = sorted(os.listdir(runs_dir))
    except OSError:
        run_names = []
    for rname in run_names:
        rpath = os.path.join(runs_dir, rname, "run.json")
        if not os.path.isfile(rpath):
            continue
        doc = read_json(rpath)
        if not isinstance(doc, dict):
            continue
        rid = doc.get("id") or rname
        doc = dict(doc, _path=rpath, id=rid)
        runs_by_id[rid] = doc
        fid = doc.get("fanout")
        if isinstance(fid, str) and fid:
            runs_by_fanout.setdefault(fid, []).append(doc)
        rpid = doc.get("pid")
        if doc.get("ended") is None and doc.get("state") in (None, "running") and _pid_is_live(rpid, live_pids):
            if isinstance(rpid, int) and not isinstance(rpid, bool) and rpid > 0:
                claimed_pids.add(rpid)

    fanouts = {}
    fdir = os.path.join(api_dir, "fanouts")
    try:
        fnames = sorted(os.listdir(fdir))
    except OSError:
        fnames = []
    for fid in fnames:
        sub = os.path.join(fdir, fid)
        if not os.path.isdir(sub):
            continue
        start_doc = read_json(os.path.join(sub, "start.json"))
        end_doc = read_json(os.path.join(sub, "fanout.json"))
        if isinstance(start_doc, dict) or isinstance(end_doc, dict):
            fanouts[fid] = {
                "start": start_doc if isinstance(start_doc, dict) else None,
                "end": end_doc if isinstance(end_doc, dict) else None,
                "start_path": os.path.join(sub, "start.json"),
                "end_path": os.path.join(sub, "fanout.json"),
            }
            if isinstance(start_doc, dict) and not end_doc:
                spid = start_doc.get("pid")
                if _pid_is_live(spid, live_pids) and isinstance(spid, int) and spid > 0:
                    claimed_pids.add(spid)

    live_by_fanout = {}
    live_dir = os.path.join(api_dir, "live")
    try:
        sess_names = sorted(os.listdir(live_dir))
    except OSError:
        sess_names = []
    for sess in sess_names:
        spath = os.path.join(live_dir, sess)
        if not os.path.isdir(spath):
            continue
        try:
            lnames = sorted(n for n in os.listdir(spath) if n.endswith(".json") and not n.startswith("."))
        except OSError:
            lnames = []
        for lname in lnames:
            lpath = os.path.join(spath, lname)
            rec = read_json(lpath)
            if not isinstance(rec, dict):
                continue
            fid = rec.get("fanout") or lname[:-5]
            rec = dict(rec, _path=lpath, _dir_session=sess, fanout=fid)
            live_by_fanout[fid] = rec
            if not rec.get("ended"):
                lpid = rec.get("pid")
                if _pid_is_live(lpid, live_pids) and isinstance(lpid, int) and lpid > 0:
                    claimed_pids.add(lpid)

    def _add_session(obj):
        out.append(obj)
        by_id[obj["sid"]] = obj

    def _make_shard_child(run_id, kind, run_doc, parent_sid, fallback_rec=None, src_path=None):
        run_doc = run_doc or {}
        fallback_rec = fallback_rec or {}
        label = run_doc.get("label") or ""
        wname = ("%s: %s" % (kind, label)) if label else kind
        started = parse_iso(run_doc.get("started")) or parse_iso(fallback_rec.get("beat"))
        ended = parse_iso(run_doc.get("ended"))
        cost = _figure(run_doc.get("cost_usd"))
        if cost is None:
            cost = _figure(fallback_rec.get("spent_usd"))
        parent_obj = by_sid.get(parent_sid) or by_id.get(parent_sid)
        cands = [run_doc.get("cwd"), run_doc.get("worktree"), run_doc.get("repo"), fallback_rec.get("cwd")]
        dirs = run_doc.get("dirs")
        if isinstance(dirs, list) and dirs:
            cands.append(dirs[0])
        cwd, repo, repo_name, project, project_tree = _resolve_ws_location(
            cands, allowed_sandboxes, state_roots, project_cache,
        )
        if not cwd and parent_obj:
            cwd = parent_obj.get("cwd")
            repo = parent_obj.get("repo")
            repo_name = parent_obj.get("repo_name")
            project = parent_obj.get("project") or project
            project_tree = parent_obj.get("project_tree") or project_tree
        state = run_doc.get("state") or "running"
        return _synthetic_session(
            run_id, host="api", parent_cid=parent_sid, is_helper=True,
            worker_name=wname, worker_role="api_shard",
            model=run_doc.get("model"),
            started=started, ended=ended,
            last_tool_at=ended or parse_iso(fallback_rec.get("beat")) or started,
            cost_usd=cost,
            what=("api %s: %s" % (kind, label)) if label else ("api %s" % kind),
            state=state, reason=run_doc.get("reason"),
            cwd=cwd, repo=repo, repo_name=repo_name, project=project, project_tree=project_tree,
            source_path=run_doc.get("_path") or src_path,
        )

    handled_runs = set()
    all_fids = sorted(set(live_by_fanout) | set(fanouts))
    for fid in all_fids:
        lrec = live_by_fanout.get(fid)
        finfo = fanouts.get(fid) or {}
        sdoc = finfo.get("start") or {}
        edoc = finfo.get("end") or {}
        f_runs = runs_by_fanout.get(fid) or []
        sess = (lrec or {}).get("session") or edoc.get("session") or sdoc.get("session") or (lrec or {}).get("_dir_session") or "none"
        attached = isinstance(sess, str) and sess != "none" and sess in by_sid

        if attached:
            if lrec and not lrec.get("ended"):
                beat = parse_iso(lrec.get("beat"))
                running_items = [r for r in (lrec.get("running") or []) if isinstance(r, dict) and r.get("run")]
                lpid = lrec.get("pid")
                rec_live = (
                    not live_pids
                    or (isinstance(lpid, int) and lpid in live_pids)
                    or any((runs_by_id.get(r["run"]) or {}).get("pid") in live_pids for r in running_items)
                    or (beat is not None and now - beat <= 120)
                )
                if rec_live:
                    if running_items:
                        for item in running_items:
                            rid = item["run"]
                            if rid in by_sid or rid in by_id:
                                continue
                            handled_runs.add(rid)
                            kind = item.get("type") or (runs_by_id.get(rid) or {}).get("type") or "api"
                            _add_session(_make_shard_child(
                                rid, kind, runs_by_id.get(rid), sess, fallback_rec=lrec, src_path=lrec["_path"],
                            ))
                            by_sid[sess]["has_helper_children"] = True
                    elif (lrec.get("queued") or 0) > 0 and fid not in by_sid and fid not in by_id:
                        pobj = by_sid[sess]
                        _add_session(_synthetic_session(
                            fid, host="api", parent_cid=sess, is_helper=True,
                            worker_name="api %s" % fid[:8], worker_role="api_shard",
                            started=parse_iso(sdoc.get("at")) or beat, last_tool_at=beat,
                            cost_usd=_figure(lrec.get("spent_usd")),
                            what="api fanout (%d queued)" % lrec["queued"], state="running",
                            cwd=pobj.get("cwd"), repo=pobj.get("repo"), repo_name=pobj.get("repo_name"),
                            project=pobj.get("project") or "unassigned", project_tree=pobj.get("project_tree", False),
                            source_path=lrec["_path"],
                        ))
                        by_sid[sess]["has_helper_children"] = True
            for rdoc in f_runs:
                handled_runs.add(rdoc["id"])
            continue

        # Parentless API-lane fanout (`session == "none"` or parent session unknown)
        if fid in by_sid or fid in by_id:
            continue
        beat = parse_iso((lrec or {}).get("beat"))
        started = parse_iso(sdoc.get("at")) or parse_iso(edoc.get("started")) or beat
        ended = parse_iso(edoc.get("ended")) or parse_iso((lrec or {}).get("ended"))
        running_items = [r for r in ((lrec or {}).get("running") or []) if isinstance(r, dict) and r.get("run")]
        live_flag = False
        if lrec and not lrec.get("ended"):
            lpid = lrec.get("pid")
            live_flag = (
                not live_pids
                or (isinstance(lpid, int) and lpid in live_pids)
                or any((runs_by_id.get(r["run"]) or {}).get("pid") in live_pids for r in running_items)
                or (beat is not None and now - beat <= 120)
            )
        elif not edoc and sdoc:
            spid = sdoc.get("pid")
            live_flag = (
                (isinstance(spid, int) and (not live_pids or spid in live_pids))
                or any(_pid_is_live(r.get("pid"), live_pids) and r.get("ended") is None for r in f_runs)
            )

        if not live_flag:
            ref_at = ended or beat or started
            if ref_at is None or now - ref_at > horizon:
                for rdoc in f_runs:
                    handled_runs.add(rdoc["id"])
                continue

        shards = edoc.get("shards") if isinstance(edoc.get("shards"), list) else []
        failed_shards = [sh for sh in shards if isinstance(sh, dict) and sh.get("state") not in ("ok", "skipped")]
        if not failed_shards:
            failed_shards = [r for r in f_runs if r.get("state") not in (None, "running", "ok", "skipped")]
        reason = next((sh.get("reason") for sh in failed_shards if sh.get("reason")), None)

        if live_flag:
            state = "running"
        elif edoc:
            state = "failed" if ((edoc.get("failed") or 0) > 0 or failed_shards) else "ok"
        elif failed_shards:
            state = "failed"
        elif f_runs and all(r.get("state") == "ok" for r in f_runs):
            state = "ok"
        else:
            state = "failed" if reason else "ok"

        cost = _figure(edoc.get("spent_usd"))
        if cost is None and lrec:
            cost = _figure(lrec.get("spent_usd"))
        if cost is None and f_runs:
            costs = [_figure(r.get("cost_usd")) for r in f_runs if _figure(r.get("cost_usd")) is not None]
            cost = round(sum(costs), 6) if costs else None

        model = None
        label = edoc.get("tag") or sdoc.get("tag")
        if len(shards) == 1 and isinstance(shards[0], dict):
            model = shards[0].get("model")
            label = label or shards[0].get("label") or shards[0].get("type")
        elif len(f_runs) == 1:
            model = f_runs[0].get("model")
            label = label or f_runs[0].get("label") or f_runs[0].get("type")
        elif len(running_items) == 1:
            r0 = runs_by_id.get(running_items[0]["run"]) or {}
            model = r0.get("model")
            label = label or r0.get("label") or running_items[0].get("type")

        cands = [
            edoc.get("cwd"), sdoc.get("cwd"), (lrec or {}).get("cwd"),
            edoc.get("repo"), sdoc.get("repo"),
        ]
        for container in (edoc, sdoc, lrec or {}):
            dirs = container.get("dirs")
            if isinstance(dirs, list) and dirs:
                cands.append(dirs[0])
        for rdoc in f_runs:
            cands.extend([rdoc.get("cwd"), rdoc.get("worktree"), rdoc.get("repo")])
            if isinstance(rdoc.get("dirs"), list) and rdoc["dirs"]:
                cands.append(rdoc["dirs"][0])

        cwd, repo, repo_name, project, project_tree = _resolve_ws_location(
            cands, allowed_sandboxes, state_roots, project_cache,
        )
        night = nts.get(os.path.realpath(repo)) if repo else None
        if repo and repo not in questions:
            questions[repo] = open_questions(repo)

        src_path = (finfo.get("end_path") if edoc else None) or (lrec or {}).get("_path") or (finfo.get("start_path") if sdoc else None)
        _add_session(_synthetic_session(
            fid, host="api", parent_cid=None, is_helper=False,
            worker_name=label or fid, model=model,
            started=started, ended=ended, last_tool_at=ended or beat or started,
            cost_usd=cost, what=label or "api fanout", state=state, reason=reason,
            cwd=cwd, repo=repo, repo_name=repo_name, project=project, project_tree=project_tree,
            night=night, open_questions=questions.get(repo, []) if repo else [],
            source_path=src_path,
        ))
        if live_flag and len(running_items) > 1:
            for item in running_items:
                rid = item["run"]
                if rid in by_sid or rid in by_id:
                    continue
                handled_runs.add(rid)
                kind = item.get("type") or (runs_by_id.get(rid) or {}).get("type") or "api"
                _add_session(_make_shard_child(
                    rid, kind, runs_by_id.get(rid), fid, fallback_rec=lrec, src_path=(lrec or {}).get("_path"),
                ))
        for rdoc in f_runs:
            handled_runs.add(rdoc["id"])

    # Standalone runs in `<agents_root>/api/runs/*/run.json` without a fanout/live record
    for rid, rdoc in sorted(runs_by_id.items()):
        if rid in handled_runs or rid in by_sid or rid in by_id:
            continue
        sess = rdoc.get("session")
        attached = isinstance(sess, str) and sess != "none" and sess in by_sid
        started = parse_iso(rdoc.get("started"))
        ended = parse_iso(rdoc.get("ended"))
        state = rdoc.get("state") or "running"
        rpid = rdoc.get("pid")
        is_live = state == "running" and ended is None and (
            _pid_is_live(rpid, live_pids) or (started is not None and now - started <= 120)
        )
        if attached and not is_live:
            continue
        if not is_live:
            ref_at = ended or started
            if ref_at is None or now - ref_at > horizon:
                continue
        if attached:
            kind = rdoc.get("type") or "api"
            _add_session(_make_shard_child(rid, kind, rdoc, sess, src_path=rdoc["_path"]))
            by_sid[sess]["has_helper_children"] = True
            continue
        cands = [rdoc.get("cwd"), rdoc.get("worktree"), rdoc.get("repo")]
        if isinstance(rdoc.get("dirs"), list) and rdoc["dirs"]:
            cands.append(rdoc["dirs"][0])
        cwd, repo, repo_name, project, project_tree = _resolve_ws_location(
            cands, allowed_sandboxes, state_roots, project_cache,
        )
        night = nts.get(os.path.realpath(repo)) if repo else None
        if repo and repo not in questions:
            questions[repo] = open_questions(repo)
        label = rdoc.get("label") or rdoc.get("type") or rid
        _add_session(_synthetic_session(
            rid, host="api", parent_cid=None, is_helper=False,
            worker_name=label, model=rdoc.get("model"),
            started=started, ended=ended, last_tool_at=ended or started,
            cost_usd=_figure(rdoc.get("cost_usd")), what="api %s" % label,
            state="running" if is_live else (state if state != "running" else "failed"),
            reason=rdoc.get("reason") or ("process gone" if (not is_live and state == "running") else None),
            cwd=cwd, repo=repo, repo_name=repo_name, project=project, project_tree=project_tree,
            night=night, open_questions=questions.get(repo, []) if repo else [],
            source_path=rdoc["_path"],
        ))
    return out, by_id, claimed_pids


def _attach_agents_helpers(agents, by_sid, api_by_id, nts, questions, now,
                           allowed_sandboxes, state_roots, project_cache):
    """Turn attached `agents_status` helpers/shards into nested child session dicts."""
    out = []
    for row in (agents or {}).get("agents") or []:
        if not isinstance(row, dict):
            continue
        lane = row.get("lane") or "helper"
        if lane == "seat":
            continue
        cid = row.get("id") or row.get("agent_id")
        if not isinstance(cid, str) or not cid:
            continue
        parent_sid = row.get("parent")
        if not parent_sid and lane == "api" and row.get("session_id") not in (None, "none"):
            parent_sid = row.get("session_id")

        started = parse_iso(row.get("started"))
        if started is None and _figure(row.get("elapsed_s")) is not None:
            started = now - float(row["elapsed_s"])
        last_tool_at = parse_iso(row.get("last_tool_at"))
        cost = _figure(row.get("cost_usd"))

        if cid in api_by_id:
            existing = api_by_id[cid]
            if not existing.get("model") and row.get("model"):
                existing["model"] = row["model"]
            if existing.get("cost_usd") is None and cost is not None:
                existing["cost_usd"] = cost
            if not existing.get("last_tool") and row.get("last_tool"):
                existing["last_tool"] = row["last_tool"]
            if existing.get("last_tool_at") is None and last_tool_at is not None:
                existing["last_tool_at"] = last_tool_at
            if not existing.get("what") and row.get("what"):
                existing["what"] = row["what"]
            continue

        if isinstance(parent_sid, str) and parent_sid in by_sid and cid not in by_sid:
            pobj = by_sid[parent_sid]
            host = "api" if lane == "api" else ("local" if lane == "local" else "claude")
            child = _synthetic_session(
                cid, host=host, parent_cid=parent_sid, is_helper=True,
                worker_name=_helper_worker_name(row), worker_role=lane,
                model=row.get("model"), started=started,
                last_tool=row.get("last_tool"), last_tool_at=last_tool_at or started,
                cost_usd=cost, what=row.get("what"), state=row.get("state") or "busy",
                cwd=pobj.get("cwd"), repo=pobj.get("repo"), repo_name=pobj.get("repo_name"),
                project=pobj.get("project") or "unassigned", project_tree=pobj.get("project_tree", False),
                source_path=pobj.get("dir") or None,
            )
            pobj["has_helper_children"] = True
            out.append(child)
            by_sid[cid] = child
        elif lane == "api" and cid not in by_sid and row.get("state") in ("running", "busy", "orphan"):
            cwd, repo, repo_name, project, project_tree = _resolve_ws_location(
                [row.get("cwd"), row.get("repo")], allowed_sandboxes, state_roots, project_cache,
            )
            night = nts.get(os.path.realpath(repo)) if repo else None
            if repo and repo not in questions:
                questions[repo] = open_questions(repo)
            top = _synthetic_session(
                cid, host="api", parent_cid=None, is_helper=False,
                worker_name=_helper_worker_name(row), model=row.get("model"),
                started=started, last_tool=row.get("last_tool"),
                last_tool_at=last_tool_at or started, cost_usd=cost,
                what=row.get("what"), state=row.get("state") or "running",
                cwd=cwd, repo=repo, repo_name=repo_name, project=project, project_tree=project_tree,
                night=night, open_questions=questions.get(repo, []) if repo else [],
            )
            out.append(top)
            by_sid[cid] = top
    return out


def _gather_harness_runs(harness_root, by_sid, claimed_pids, live_pids, nts, questions,
                         now, horizon, allowed_sandboxes, state_roots, project_cache):
    """Read `<harness_root>/runs/*.json` (`agentik.harness.run/1`) script and exec runs."""
    out = []
    if not harness_root:
        return out
    rdir = os.path.join(harness_root, "runs")
    try:
        names = sorted(n for n in os.listdir(rdir) if n.endswith(".json") and not n.startswith("."))
    except OSError:
        return out
    for name in names:
        rpath = os.path.join(rdir, name)
        doc = read_json(rpath)
        if not isinstance(doc, dict) or doc.get("schema") != "agentik.harness.run/1":
            continue
        rid = doc.get("run_id") or name[:-5]
        if not isinstance(rid, str) or not rid or rid in by_sid:
            continue
        pid = doc.get("pid")
        started = parse_iso(doc.get("started_at")) or epoch(doc.get("started_at"))
        ended = parse_iso(doc.get("ended_at")) or epoch(doc.get("ended_at"))
        exit_code = doc.get("exit_code")
        doc_state = doc.get("state").lower() if isinstance(doc.get("state"), str) else ""
        pid_alive = _pid_is_live(pid, live_pids)
        is_running = (
            ended is None and exit_code is None
            and doc_state not in ("done", "ok", "completed", "ended", "failed", "error", "timeout", "wall", "killed", "canceled")
            and pid_alive
        )
        if is_running and isinstance(pid, int) and not isinstance(pid, bool) and pid > 0:
            claimed_pids.add(pid)
        if not is_running:
            ref_at = ended or started
            if ref_at is None or now - ref_at > horizon:
                continue

        lane = doc.get("lane")
        host = "api" if lane == "api" else ("local" if lane == "local" else (doc.get("host") or "claude"))
        parent_sid = doc.get("parent_sid")
        attached = isinstance(parent_sid, str) and parent_sid in by_sid
        cwd, repo, repo_name, project, project_tree = _resolve_ws_location(
            [doc.get("cwd"), doc.get("repo")], allowed_sandboxes, state_roots, project_cache,
        )
        if not cwd and attached:
            pobj = by_sid[parent_sid]
            cwd = pobj.get("cwd")
            repo = pobj.get("repo")
            repo_name = pobj.get("repo_name")
            project = pobj.get("project") or project
            project_tree = pobj.get("project_tree") or project_tree
        night = nts.get(os.path.realpath(repo)) if repo else None
        if repo and repo not in questions:
            questions[repo] = open_questions(repo)

        if is_running:
            state = "running"
            reason = None
        elif exit_code == 0 or (exit_code is None and doc_state in ("done", "ok", "completed", "ended")):
            state = "done"
            reason = None
        elif exit_code not in (None, 0):
            state = "failed"
            reason = doc.get("reason") or ("exit %d" % exit_code)
        elif doc_state in ("failed", "wall", "timeout", "leak", "ceiling", "error"):
            state = doc_state
            reason = doc.get("reason") or doc_state
        elif ended is not None:
            state = "done"
            reason = None
        else:
            state = "failed"
            reason = doc.get("reason") or "pid gone"
        label = doc.get("label") or doc.get("script") or rid
        proc_obj = {"pid": pid} if (is_running and isinstance(pid, int) and not isinstance(pid, bool) and pid > 0) else None
        obj = _synthetic_session(
            rid, host=host, parent_cid=parent_sid if attached else None,
            is_helper=attached, is_script=not attached,
            worker_name=label, worker_role="script" if not attached else "exec",
            script=doc.get("script"), model=doc.get("model"),
            process=proc_obj, schema="agentik.harness.run/1", exit_code=exit_code,
            started=started, ended=ended, last_tool_at=ended or started,
            cost_usd=_figure(doc.get("cost_usd")),
            what=label, state=state, reason=reason,
            cwd=cwd, repo=repo, repo_name=repo_name, project=project, project_tree=project_tree,
            night=night, open_questions=questions.get(repo, []) if repo else [],
            source_path=rpath,
        )
        if attached:
            by_sid[parent_sid]["has_helper_children"] = True
        out.append(obj)
        by_sid[rid] = obj
    return out


_SHELL_PROGS = frozenset({"sh", "bash", "zsh", "dash", "ksh"})
_SHELL_VALUED = frozenset({"-o", "+o"})


def _script_name_from_cmd(command):
    """Extract launching script/make name from an ancestor `ps` command line; None for interactive shells."""
    words = (command or "").split()
    if not words:
        return None
    raw0 = words[0]
    if raw0.startswith("-"):  # login shell (`-zsh`, `-bash`)
        return None
    prog = os.path.basename(raw0)
    if prog.endswith(".sh") or prog.endswith(".py"):
        return prog
    if prog in ("make", "gmake"):
        target = None
        i = 1
        while i < len(words):
            w = words[i]
            if w in ("-C", "-f", "-I", "-o", "-W"):
                i += 2
                continue
            if w.startswith("-") or "=" in w:
                i += 1
                continue
            target = w
            break
        return ("make %s" % target) if target else "make"
    if prog in _SHELL_PROGS:
        i = 1
        while i < len(words):
            w = words[i]
            if w in _SHELL_VALUED:
                i += 2
                continue
            if w in ("-c", "-lc", "-ic"):
                if i + 1 < len(words):
                    sub = _script_name_from_cmd(" ".join(words[i + 1:]))
                    if sub:
                        return sub
                return None
            if w.startswith("-") or w.startswith("+"):
                i += 1
                continue
            return os.path.basename(w)
        return None
    if prog.startswith("python"):
        i = 1
        while i < len(words):
            w = words[i]
            if w in ("-X", "-W", "-Q"):
                i += 2
                continue
            if w == "-m" and i + 1 < len(words):
                mod = words[i + 1]
                if mod == "claude_session":
                    return None
                return mod
            if w == "-c":
                return None
            if w.startswith("-"):
                i += 1
                continue
            return os.path.basename(w)
        return None
    return None


def auggie_meters(harness_root):
    """Read `<harness_root>/statusline/auggie-*.json` meter snapshots."""
    out = {}
    if not harness_root:
        return out
    sdir = os.path.join(harness_root, "statusline")
    try:
        names = sorted(n for n in os.listdir(sdir)
                       if n.startswith("auggie-") and n.endswith(".json") and not n.startswith("."))
    except OSError:
        return out
    for name in names:
        mpath = os.path.join(sdir, name)
        errors = []
        raw = read_json(mpath, errors)
        fallback_sid = name[len("auggie-"):-len(".json")]
        if not isinstance(raw, dict):
            if errors:
                out[fallback_sid] = {"sid": fallback_sid, "path": mpath, "errors": errors, "meter": None}
            continue
        sid = str(raw.get("session_id") or raw.get("conversation_id") or fallback_sid).strip() or fallback_sid
        tokens = _figure(raw.get("estimated_tokens"))
        if tokens is None:
            tokens = _figure(raw.get("tokens"))
        ceiling = _figure(raw.get("ceiling_tokens"))
        ratio = _figure(raw.get("ratio"))
        if ratio is None and tokens is not None and ceiling is not None and ceiling > 0:
            ratio = round(tokens / float(ceiling), 4)
        pct = _figure(raw.get("pct_context"))
        if pct is None and ratio is not None:
            pct = round(ratio * 100.0, 1)
        mark = _agy_mark(raw.get("zone") or raw.get("mark"), ratio)
        ts_at = (epoch(raw.get("updated_at_epoch"))
                 or parse_iso(raw.get("updated_at"))
                 or parse_iso(raw.get("ts"))
                 or _mtime(mpath))
        ws = None
        for key in ("workspace", "cwd", "repo"):
            val = raw.get(key)
            if isinstance(val, str) and val:
                ws = val
                break
        meter = {
            "conversation_id": sid,
            "workspace": raw.get("workspace") if isinstance(raw.get("workspace"), str) else None,
            "cwd": ws,
            "model": raw.get("model") if isinstance(raw.get("model"), str) else None,
            "agent_state": raw.get("agent_state") if isinstance(raw.get("agent_state"), str) else None,
            "tool_confirmation_pending": bool(raw.get("tool_confirmation_pending", False)),
            "estimated_tokens": int(tokens) if tokens is not None else None,
            "ceiling_tokens": int(ceiling) if ceiling is not None else None,
            "ratio": ratio,
            "pct_context": pct,
            "mark": mark,
            "zone": mark,
            "band": raw.get("band") if isinstance(raw.get("band"), str) else None,
            "ts_at": ts_at,
        }
        out[sid] = {"sid": sid, "path": mpath, "errors": errors, "meter": meter}
    return out


def _gather_auggie(harness_root, procs, by_sid, claimed_pids, nts, questions,
                   now, horizon, allow_lsof, allowed_sandboxes, state_roots, project_cache):
    """Build session dicts for `auggie` processes and `<harness_root>/statusline/auggie-*.json` meters."""
    by_pid = {p["pid"]: p for p in procs}
    auggie_procs = []
    for row in procs:
        if not row.get("auggie"):
            continue
        cur = row["pid"]
        claimed = False
        for _ in range(4):
            if cur in claimed_pids:
                claimed = True
                break
            pnode = by_pid.get(cur)
            if not pnode or pnode["ppid"] == cur or pnode["ppid"] <= 0:
                break
            cur = pnode["ppid"]
        if not claimed:
            auggie_procs.append(row)

    meters = auggie_meters(harness_root)
    if not auggie_procs and not meters:
        return [], 0

    need_lsof = [r["pid"] for r in auggie_procs if not r.get("cwd")] if (allow_lsof and auggie_procs) else []
    lsof_map = lsof_cwds(need_lsof) if need_lsof else {}

    bound_procs = {}
    unbound_procs = []
    for row in auggie_procs:
        cwd, repo, repo_name, project, project_tree = _resolve_ws_location(
            [row.get("cwd"), lsof_map.get(row["pid"])], allowed_sandboxes, state_roots, project_cache,
        )
        loc = (cwd, repo, repo_name, project, project_tree)
        rsid = row.get("sid")
        if rsid and rsid not in bound_procs:
            bound_procs[rsid] = (row, loc)
        else:
            unbound_procs.append((row, loc))

    out = []
    used_unbound = set()

    for msid in sorted(meters):
        mrec = meters[msid]
        meter = mrec["meter"]
        ws_cand = (meter or {}).get("cwd")
        cwd, repo, repo_name, project, project_tree = _resolve_ws_location(
            [ws_cand], allowed_sandboxes, state_roots, project_cache,
        )
        proc = None
        if msid in bound_procs:
            proc, ploc = bound_procs.pop(msid)
            if not cwd:
                cwd, repo, repo_name, project, project_tree = ploc
        else:
            for idx, (row, ploc) in enumerate(unbound_procs):
                if idx in used_unbound:
                    continue
                pcwd, prepo, prepo_name, _pproj, _ppt = ploc
                if ((repo and prepo and repo == prepo)
                        or (cwd and pcwd and cwd == pcwd)
                        or (prepo_name and prepo_name == msid)):
                    proc = row
                    used_unbound.add(idx)
                    if not cwd:
                        cwd, repo, repo_name, project, project_tree = ploc
                    break

        ts_at = (meter or {}).get("ts_at")
        if proc is None and (ts_at is None or now - ts_at > horizon) and not mrec["errors"]:
            continue

        sid = ("auggie:%s" % msid) if msid in by_sid else msid
        night = nts.get(os.path.realpath(repo)) if repo else None
        if repo and repo not in questions:
            questions[repo] = open_questions(repo)
        started = ((now - proc["elapsed"]) if (proc and proc.get("elapsed") is not None) else ts_at)
        model = (meter or {}).get("model") or (proc or {}).get("model")
        obj = _synthetic_session(
            sid, host="auggie", dir=os.path.dirname(mrec["path"]),
            exists=True, readable=True, errors=list(mrec["errors"]),
            meter=meter, process=proc, model=model, started=started,
            cwd=cwd, repo=repo, repo_name=repo_name, project=project, project_tree=project_tree,
            night=night, open_questions=questions.get(repo, []) if repo else [],
            source_path=mrec["path"],
        )
        out.append(obj)
        by_sid[sid] = obj

    remaining = list(bound_procs.values()) + [
        item for idx, item in enumerate(unbound_procs) if idx not in used_unbound
    ]
    anonymous_auggies = 0
    for row, loc in remaining:
        cwd, repo, repo_name, project, project_tree = loc
        if not row.get("sid") and not cwd:
            anonymous_auggies += 1
            continue
        raw_sid = row.get("sid") or ("auggie-%d" % row["pid"])
        sid = ("auggie:%s" % raw_sid) if raw_sid in by_sid else raw_sid
        night = nts.get(os.path.realpath(repo)) if repo else None
        if repo and repo not in questions:
            questions[repo] = open_questions(repo)
        started = (now - row["elapsed"]) if row.get("elapsed") is not None else None
        obj = _synthetic_session(
            sid, host="auggie", process=row, model=row.get("model"), started=started,
            cwd=cwd, repo=repo, repo_name=repo_name, project=project, project_tree=project_tree,
            night=night, open_questions=questions.get(repo, []) if repo else [],
        )
        out.append(obj)
        by_sid[sid] = obj

    return out, anonymous_auggies


def _correlate_unbound_claudes(unbound_rows, procs, out, by_sid, claimed_pids, nts, questions,
                               now, allow_lsof, allowed_sandboxes, state_roots, project_cache):
    """Attribute unbound `claude` processes via 6-hop `ps` ancestry and batched `lsof` cwd."""
    if not unbound_rows:
        return [], 0
    by_pid = {p["pid"]: p for p in procs}
    pid_to_sid = {}
    for s in out:
        proc = s.get("process")
        if proc and proc.get("pid"):
            pid_to_sid[proc["pid"]] = s["sid"]
            launcher_pid = (proc.get("launcher") or {}).get("pid")
            if launcher_pid:
                pid_to_sid[launcher_pid] = s["sid"]
        meter = s.get("meter") or {}
        for k in ("agy_pid", "client_pid"):
            if meter.get(k):
                pid_to_sid[meter[k]] = s["sid"]

    candidates = []
    anonymous = 0
    for row in unbound_rows:
        pid = row["pid"]
        # Check if claimed by an already-tracked `<harness_root>/runs` or `<agents_root>/api/runs` PID
        cur = pid
        claimed = False
        for _ in range(4):
            if cur in claimed_pids:
                claimed = True
                break
            pnode = by_pid.get(cur)
            if not pnode or pnode["ppid"] == cur or pnode["ppid"] <= 0:
                break
            cur = pnode["ppid"]
        if claimed:
            continue

        parent_cid = None
        script_name = None
        cur = row["ppid"]
        for _ in range(6):
            if cur <= 1 or cur not in by_pid:
                break
            if parent_cid is None and cur in pid_to_sid:
                parent_cid = pid_to_sid[cur]
            pnode = by_pid[cur]
            if script_name is None:
                script_name = _script_name_from_cmd(pnode["command"])
            if parent_cid is not None and script_name is not None:
                break
            if pnode["ppid"] == cur:
                break
            cur = pnode["ppid"]
        candidates.append((row, parent_cid, script_name))

    need_lsof = [r["pid"] for r, _pcid, _scr in candidates] if (allow_lsof and candidates) else []
    lsof_map = lsof_cwds(need_lsof) if need_lsof else {}

    extra = []
    for row, parent_cid, script_name in candidates:
        pid = row["pid"]
        cwd, repo, repo_name, project, project_tree = _resolve_ws_location(
            [lsof_map.get(pid), row.get("add_dir")], allowed_sandboxes, state_roots, project_cache,
        )
        if parent_cid is None and script_name is None and cwd is None:
            anonymous += 1
            continue
        if not cwd and parent_cid and parent_cid in by_sid:
            pobj = by_sid[parent_cid]
            cwd = pobj.get("cwd")
            repo = pobj.get("repo")
            repo_name = pobj.get("repo_name")
            project = pobj.get("project") or project
            project_tree = pobj.get("project_tree") or project_tree
        night = nts.get(os.path.realpath(repo)) if repo else None
        if repo and repo not in questions:
            questions[repo] = open_questions(repo)
        host = "api" if row.get("bare") else "claude"
        started = (now - row["elapsed"]) if row.get("elapsed") is not None else None
        wname = script_name or ("claude --bare" if row.get("bare") else ("claude -p" if row.get("prompt") else "claude"))
        sid = "pid-%d" % pid
        obj = _synthetic_session(
            sid, host=host, parent_cid=parent_cid,
            is_helper=bool(parent_cid), is_script=bool(script_name and not parent_cid),
            worker_name=wname, worker_role="helper" if parent_cid else "script",
            script=script_name, model=row.get("model"), process=row,
            started=started, last_tool_at=now,
            what=wname, state="running",
            cwd=cwd, repo=repo, repo_name=repo_name, project=project, project_tree=project_tree,
            night=night, open_questions=questions.get(repo, []) if repo else [],
        )
        if parent_cid and parent_cid in by_sid:
            by_sid[parent_cid]["has_helper_children"] = True
        extra.append(obj)
        by_sid[sid] = obj
    return extra, anonymous


def _gate_command_kind(command, label=""):
    """Classify a queued gate entry's command passively (no child commands)."""
    if not isinstance(command, list):
        return label or "gate job"
    words = [str(c) for c in command]
    for i in range(len(words) - 2):
        if tuple(words[i:i + 3]) == ("gate", "land", "--in-job"):
            return "gate land"
        if tuple(words[i:i + 3]) == ("gate", "train", "--in-job"):
            return "gate land"
    for i in range(len(words) - 3):
        if tuple(words[i:i + 4]) == ("gate", "run", "--check", "--in-job"):
            return "make check"
    for i in range(len(words) - 2):
        if tuple(words[i:i + 3]) == ("gate", "publish", "--in-job"):
            return "make check"
    for i, w in enumerate(words):
        if os.path.basename(w) in ("make", "gmake"):
            target = next((x for x in words[i + 1:] if not x.startswith("-") and "=" not in x), "")
            return ("make %s" % target) if target else "make"
    for w in words:
        if "make check" in w:
            return "make check"
    return label or " ".join(words)[:40]


def _read_gate_jobs(session_root, live_pids, now, horizon):
    """Passively read `<session_root>/gate/` (`runner.json`, `queue/*.json`, `*/check.json`)."""
    if not session_root:
        return []
    gdir = os.path.join(session_root, "gate")
    if not os.path.isdir(gdir):
        return []
    runner = read_json(os.path.join(gdir, "runner.json"))
    running_ids = set()
    if isinstance(runner, dict) and _pid_is_live(runner.get("pid"), live_pids):
        raw_run = runner.get("running")
        if isinstance(raw_run, str) and GATE_ID_RE.match(raw_run):
            running_ids.add(raw_run)
        elif isinstance(raw_run, list):
            for item in raw_run:
                if isinstance(item, dict) and isinstance(item.get("id"), str) and GATE_ID_RE.match(item["id"]):
                    running_ids.add(item["id"])

    jobs = {}
    qdir = os.path.join(gdir, "queue")
    try:
        qnames = sorted(n for n in os.listdir(qdir) if n.endswith(".json") and GATE_ID_RE.match(n[:-5]))
    except OSError:
        qnames = []
    for name in qnames:
        gid = name[:-5]
        entry = read_json(os.path.join(qdir, name))
        if not isinstance(entry, dict):
            continue
        repo_raw = entry.get("top") or entry.get("repo")
        jobs[gid] = {
            "id": gid,
            "state": "running" if gid in running_ids else "queued",
            "kind": _gate_command_kind(entry.get("command"), entry.get("label") or ""),
            "repo": repo_raw,
            "caller": entry.get("caller"),
            "chain": entry.get("chain"),
        }

    try:
        gnames = sorted(n for n in os.listdir(gdir) if GATE_ID_RE.match(n))
    except OSError:
        gnames = []
    for gid in gnames:
        cpath = os.path.join(gdir, gid, "check.json")
        if not os.path.isfile(cpath):
            continue
        rec = read_json(cpath)
        if not isinstance(rec, dict):
            continue
        if rec.get("exit") is not None or rec.get("ended") is not None:
            continue
        if os.path.isfile(os.path.join(gdir, gid, "result.json")) and gid not in running_ids:
            continue
        started = epoch(rec.get("started"))
        if gid not in running_ids and started is not None and now - started > horizon:
            continue
        if gid in jobs:
            jobs[gid]["state"] = "running"
            jobs[gid]["kind"] = "make check"
            if not jobs[gid].get("repo") and rec.get("worktree"):
                jobs[gid]["repo"] = rec["worktree"]
        else:
            jobs[gid] = {
                "id": gid,
                "state": "running",
                "kind": "make check",
                "repo": rec.get("worktree"),
                "caller": None,
                "chain": None,
            }
    return [jobs[k] for k in sorted(jobs)]


def _norm_repo_key(path):
    if not isinstance(path, str) or not path.startswith("/"):
        return None
    base = _strip_worktree_suffix(os.path.abspath(path))
    try:
        return os.path.realpath(base)
    except OSError:
        return base


def _attach_gate_jobs(sessions, gate_jobs):
    """Attach matching `gate_jobs` to sessions and return top-level active summary list."""
    if not gate_jobs:
        return []
    prepared = []
    for job in gate_jobs:
        pub = {"id": job["id"], "state": job["state"], "kind": job["kind"], "repo": job.get("repo")}
        prepared.append((pub, _norm_repo_key(job.get("repo")), job.get("caller"), job.get("chain")))
    for s in sessions:
        s_repo = _norm_repo_key(s.get("repo") or s.get("cwd"))
        s_sid = s.get("sid")
        s_chain = s.get("chain")
        matched = []
        for pub, j_repo, j_caller, j_chain in prepared:
            if (j_caller and j_caller == s_sid) or (j_chain and s_chain and j_chain == s_chain) or (
                    j_repo and s_repo and j_repo == s_repo):
                matched.append(dict(pub))
        s["gate_jobs"] = matched
    return [pub for pub, _jr, _jc, _jch in prepared]


def gather(session_root, relay_root, ps_text, now, horizon=6 * 3600, agents=None,
           harness_root=None, agy_data_dir=None, agents_root=None, allow_lsof=False,
           ps_ttys_map=None, ps_cpu_rows=None):
    """Every session the sources know of, joined: one dict per sid, sorted by sid.

    The universe is the union of the claude processes with a sid, the session
    state directories, the agy processes with a cid, the harness session
    directories, Antigravity brain conversations, API-lane runs, and
    attributed script runs; `verdict.decide` says which are gone. `agents` is
    `agents_status()`'s object, or None when the tool is absent. No git read
    happens here. Returns `(sessions, meta)`.
    """
    procs = processes(ps_text)
    tty_map = ps_ttys_map if ps_ttys_map is not None else (ps_ttys() if allow_lsof else {})
    if tty_map:
        for row in procs:
            tty = tty_map.get(row["pid"])
            if tty:
                row["tty"] = tty
    claudes = {}
    agys = {}
    unbound_claude_rows = []
    unbound_agy_rows = []
    for row in procs:
        if row["claude"]:
            if row["sid"] and row["sid"] not in claudes:
                claudes[row["sid"]] = row
            elif not row["sid"]:
                unbound_claude_rows.append(row)
        elif row["agy"]:
            if row["sid"] and row["sid"] not in agys:
                agys[row["sid"]] = row
            elif not row["sid"]:
                unbound_agy_rows.append(row)
    anonymous_agys = len(unbound_agy_rows)
    live_pids = {row["pid"] for row in procs}
    led = ledger(session_root)
    stops = stop_files(session_root)
    nts = nights(relay_root)
    bnd = band(session_root)
    rows = (agents or {}).get("agents") or []
    root_exists = os.path.isdir(session_root)
    state_roots = tuple(
        r for r in (session_root, relay_root, harness_root, agy_data_dir, agents_root, roots.observer_root()) if r
    )
    allowed_sandboxes = _test_sandbox_roots(state_roots)
    project_cache = {}
    questions = {}
    out = []
    seen_sids = set()
    for sid in sorted(set(session_ids(session_root)) | set(claudes)):
        seen_sids.add(sid)
        files = session_dir(session_root, sid)
        process = claudes.get(sid)
        request = files.get("request") or {}
        meter = files.get("meter") or {}
        cwd = request.get("cwd")
        charter_path = files.get("charter_path")
        if not charter_path and process:
            charter_path = newest_charter(cwd, process.get("glob"))
        repo = find_repo(charter_path) or find_repo(cwd)
        repo_name = os.path.basename(repo) if repo else (os.path.basename(os.path.normpath(cwd)) if cwd else None)
        project, project_tree = derive_project(cwd, repo=repo, cache=project_cache)
        chain = _chain(files, process, request, cwd)
        started = meter.get("started_at")
        if started is None and process and process.get("elapsed") is not None:
            started = now - process["elapsed"]
        transcript = None
        if not _has_stamp_files(files) and files["exists"] and (process or _recent(files, now, horizon)):
            path = (meter.get("transcript") or {}).get("path") or request.get("transcript_path")
            at = transcript_tail(path)
            transcript = {"path": path, "at": at} if at is not None else None
        wake_stop = pending = None
        transcript_path = (meter.get("transcript") or {}).get("path") or request.get("transcript_path")
        if (files.get("activity") or {}).get("tool") == WAKE_TOOL:
            wake_stop = wake_stopped(transcript_path, files["activity"].get("at"))
        elif _ended_after_activity(files):
            pending = wake_pending(transcript_path, files["turn_ended"]["at"])
        returned = None
        activity, ts = files.get("activity") or {}, meter.get("ts_at")
        ended = (files.get("turn_ended") or {}).get("at")
        if activity.get("event") == "PreToolUse" and ts is not None and epoch(activity.get("at")) is not None \
                and abs(activity["at"] - ts) <= CALL_BAND and (ended is None or ended < activity["at"]):
            returned = call_returned(transcript_path, activity["at"], activity.get("tool"))
        night = nts.get(os.path.realpath(repo)) if repo else None
        if repo and repo not in questions:
            questions[repo] = open_questions(repo)
        holds = [{"path": stop_path(session_root, c), "mtime": stops[c]}
                 for c in (ALL_CHAINS, chain) if c and c in stops]
        model = meter.get("model") or request.get("model") or (process or {}).get("model")
        session = dict(files)
        session.update({
            "sid": sid, "host": "claude", "root_exists": root_exists, "process": process, "cwd": cwd,
            "profile": request.get("profile"), "model": model, "chain": chain,
            "charter_path": charter_path, "charter": charter(charter_path) if charter_path else None,
            "repo": repo, "repo_name": repo_name,
            "project": project, "project_tree": project_tree,
            "parent_cid": None, "predecessor_cid": None, "lineage": None,
            "started": started, "transcript": transcript, "wake_stop": wake_stop,
            "wake_pending": pending, "call_returned": returned,
            "ledger_rows": led["sessions"].get(sid, []), "ledger_path": led["path"],
            "chain_lines": [c for c in led["chains"] if chain and c["chain"] == chain],
            "stops": holds, "night": night,
            "night_pid_alive": (night["pid"] in live_pids) if night and isinstance(night.get("pid"), int) else None,
            "band": session_band(bnd, sid), "open_questions": questions.get(repo, []) if repo else [],
            "seat": next((r for r in rows if r.get("id") == sid and not r.get("parent")), None),
            "helpers": [r for r in rows if r.get("parent") == sid], "dirty": None, "gate_jobs": [],
        })
        out.append(session)
    if harness_root is not None or agy_data_dir is not None or agys or unbound_agy_rows:
        agy_out, anonymous_agys = _gather_agy(
            harness_root, agy_data_dir, agys, unbound_agy_rows, procs, seen_sids, live_pids,
            nts, questions, now, horizon, allow_lsof, allowed_sandboxes, state_roots, project_cache,
        )
        for item in agy_out:
            item.setdefault("gate_jobs", [])
        out.extend(agy_out)

    by_sid = {s["sid"]: s for s in out}
    api_out, api_by_id, claimed_pids = _gather_api_lane(
        agents_root, by_sid, live_pids, nts, questions, now, horizon,
        allowed_sandboxes, state_roots, project_cache,
    )
    out.extend(api_out)
    by_sid.update(api_by_id)

    helper_out = _attach_agents_helpers(
        agents, by_sid, api_by_id, nts, questions, now,
        allowed_sandboxes, state_roots, project_cache,
    )
    out.extend(helper_out)

    harness_out = _gather_harness_runs(
        harness_root, by_sid, claimed_pids, live_pids, nts, questions,
        now, horizon, allowed_sandboxes, state_roots, project_cache,
    )
    out.extend(harness_out)

    auggie_out, anonymous_auggies = _gather_auggie(
        harness_root, procs, by_sid, claimed_pids, nts, questions,
        now, horizon, allow_lsof, allowed_sandboxes, state_roots, project_cache,
    )
    out.extend(auggie_out)

    unbound_out, anonymous = _correlate_unbound_claudes(
        unbound_claude_rows, procs, out, by_sid, claimed_pids, nts, questions,
        now, allow_lsof, allowed_sandboxes, state_roots, project_cache,
    )
    out.extend(unbound_out)

    gate_jobs = _read_gate_jobs(session_root, live_pids, now, horizon)
    gate_summary = _attach_gate_jobs(out, gate_jobs)

    cpu_rows = ps_cpu_rows if ps_cpu_rows is not None else (ps_cpu() if allow_lsof else None)
    if cpu_rows:
        from observer import resources
        out = resources.with_session_cpu(out, cpu_rows)

    out.sort(key=lambda s: s["sid"])
    return out, {"process_count": len(procs), "anonymous": anonymous, "anonymous_agys": anonymous_agys,
                 "anonymous_auggies": anonymous_auggies, "ledger_errors": led["errors"],
                 "agents": agents is not None, "root_exists": root_exists, "gate_jobs": gate_summary}
