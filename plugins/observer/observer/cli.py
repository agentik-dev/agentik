"""agentik-observer: the command line (observer-r1 section 3.1).

    agentik-observer [--version] <verb> [options]

The verbs are `status`, `report`, `watch`, `inspect`, `findings`, `doctor` and `describe`;
`watch` lives in `observer/watch.py`, and `describe --json` is the suite's fixed read (the
guide's section 11.3). Exit codes report the task: 0 OK/warn, 1 check or
write failure, 2 usage or bad arguments, 3 unknown/unreadable state root probe.

`status`, `report` and `watch` take two test hooks, `--ps <file>` (a saved `ps
-axo pid,ppid,etime,command` listing in place of running `ps`) and `--now <iso>`
(the clock); without them the CLI runs `ps` through the guard and reads the
clock. `watch` takes a third, `--ticks N`, which stops it after N reads.
"""
import argparse
import datetime
import os
import re
import shutil
import sys
import time

from observer import __version__, cursor, guard, headline, record, report, resources, roots, sources, verdict
from observer.agentik_term import term

PROG = "agentik-observer"
# each first-level verb and help's line for it, in help's order; `describe --json` keeps both
VERB_LINES = (
    ("status", "one read: table of live sessions, verdicts, and evidence"),
    ("report", "twelve-line read, your moves first"),
    ("watch", "live terminal screen, redraws every N seconds"),
    ("inspect", "untruncated diagnostic block for matching sessions"),
    ("findings", "tool sighting lines from the record"),
    ("doctor", "state roots, tools, and config check"),
    ("describe", "what the suite reads of the tool, as JSON"),
)
VERBS = tuple(name for name, _line in VERB_LINES)
SUMMARY = "Tells which open agent sessions make progress, wait on you, or are stuck."
# why the observer runs each program of guard.PROGRAMS; `ps` alone is needed to read at all
NEEDS_WHY = {
    "ps": "lists the live sessions' processes",
    "git": "reads each session's checkout: its commits and status",
    "agentik-agents": "lists each live seat and helper",
    "lsof": "finds each session process's working folder",
    "agentik-harness": "refreshes the Antigravity band",
    "agy": "reads Antigravity's usage",
    "df": "reads the free space of the disks it watches",
    "agentik-session": "reads recent Codex activity for status --attention",
    "agentik-spec": "reads each checkout's waiting requirements as moves",
}
AGENTS = "agentik-agents"
SPEC = "agentik-spec"
_COMMAND_OPENINGS = ("agentik-observer ", "agentik ")


class UsageError(Exception):
    """A value or flag the user gave that the CLI cannot accept; exit 2."""


class _ObserverParser(argparse.ArgumentParser):
    """ArgumentParser that raises UsageError instead of printing raw argparse prose."""

    def error(self, message):
        raise UsageError(message)


def _add_global_flags(parser):
    parser.add_argument("--plain", action="store_true", help="plain text surface, zero escapes")
    parser.add_argument("--color", action="store_true", help="force tiered ANSI color")
    parser.add_argument("--no-color", action="store_true", help="disable ANSI color")
    parser.add_argument("--ascii", action="store_true", help="use 1-column ASCII glyphs")
    parser.add_argument("--accessible", action="store_true", help="static screen-reader output, no redraw")
    parser.add_argument("--no-input", action="store_true", help="disable interactive key handling")


def resolve_mode(flags=None, args=None):
    """Resolve Mode from parsed global flags, TTY state, and environment."""
    if flags is None:
        flags = {
            "plain": bool(getattr(args, "plain", False)),
            "json_mode": bool(getattr(args, "json", False)),
            "no_color": bool(getattr(args, "no_color", False)),
            "force_color": bool(getattr(args, "force_color", False)),
            "ascii_mode": bool(getattr(args, "ascii", False)),
            "accessible": bool(getattr(args, "accessible", False)),
            "no_input": bool(getattr(args, "no_input", False)),
        }
    return term.choose_mode(
        plain=flags["plain"],
        json_mode=flags["json_mode"],
        no_color=flags["no_color"],
        force_color=flags["force_color"],
        ascii_mode=flags["ascii_mode"],
        accessible=flags["accessible"],
        no_input=flags["no_input"],
        stdout_tty=sys.stdout.isatty(),
        stdin_tty=sys.stdin.isatty(),
        env=os.environ,
        accessible_env="AGENTIK_OBSERVER_ACCESSIBLE",
    )


def make_term(flags=None, args=None):
    """Build a zero-I/O Term writer configured from flags and environment."""
    if flags is None:
        flags = {
            "plain": bool(getattr(args, "plain", False)),
            "json_mode": bool(getattr(args, "json", False)),
            "no_color": bool(getattr(args, "no_color", False)),
            "force_color": bool(getattr(args, "force_color", False)),
            "ascii_mode": bool(getattr(args, "ascii", False)),
            "accessible": bool(getattr(args, "accessible", False)),
            "no_input": bool(getattr(args, "no_input", False)),
        }
    return term.Term(
        no_color=flags["no_color"],
        env=os.environ,
        messages={},
        plain=flags["plain"],
        force_color=flags["force_color"],
        ascii_mode=flags["ascii_mode"],
        accessible=flags["accessible"],
        accessible_env="AGENTIK_OBSERVER_ACCESSIBLE",
    )


def refusal(label="observer", state="", thing="", why="", rows=(), fix="", args=None, mode=None, t=None):
    """Emit a copy-safe refusal card on stderr."""
    writer = t or (getattr(args, "term", None) if args is not None else None) or make_term(args=args)
    writer.refusal_card(
        label=label,
        state=state,
        thing=thing,
        why=why,
        rows=rows,
        fix=fix,
        err=True,
        command_openings=_COMMAND_OPENINGS,
    )


def _every(value):
    try:
        n = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("not a whole number of seconds: %r" % value)
    if n < 1:
        raise argparse.ArgumentTypeError("at least 1 second: %r" % value)
    return n


def _ticks(value):
    try:
        n = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("not a whole number of reads: %r" % value)
    if n < 1:
        raise argparse.ArgumentTypeError("at least 1 read: %r" % value)
    return n


def _hooks(parser):
    parser.add_argument("--ps", metavar="FILE",
                        help="test hook: read this saved `ps -axo pid,ppid,etime,command` listing "
                             "instead of running ps")
    parser.add_argument("--now", metavar="ISO",
                        help="test hook: the clock, an ISO 8601 time (2026-10-16T12:00:00Z), "
                             "instead of the system's")
    parser.add_argument("--agents-root", metavar="DIR",
                        help="override the agentik-agents state directory")


def build_parser():
    parser = _ObserverParser(
        prog=PROG,
        description="A lightweight watcher over open Claude Code and Antigravity sessions: what each did, "
                    "what it waits on, and whether it is stuck. It reads; it never acts "
                    "on a watched session.")
    parser.add_argument("--version", action="version", version="%(prog)s " + __version__)
    _add_global_flags(parser)
    sub = parser.add_subparsers(dest="verb", metavar="<verb>")

    status = sub.add_parser("status", help="one read: a row per live session, its verdict and evidence",
                            description="One read: a table with one row per live session, its "
                                        "verdict and evidence, helpers under their seat. Writes nothing.")
    status.add_argument("--json", action="store_true", help="the same facts as JSON")
    status.add_argument("--attention", action="store_true",
                        help="show where you need to respond, evidence ages and recent Codex activity")
    status.add_argument("--all", action="store_true", help="every session in the state root, the gone ones too")
    status.add_argument("--collapsed", action="store_true",
                        help="collapse child subagent and worker trees unless a child needs attention")
    _add_global_flags(status)
    _hooks(status)

    report = sub.add_parser("report", help="the twelve-line read, your moves first",
                            description="The twelve-line read, the owner's moves first; moves the "
                                        "last-look cursor unless --peek, and appends one session "
                                        "line per session and one tool line per sighting to the record.")
    report.add_argument("--peek", action="store_true", help="read without moving the cursor")
    report.add_argument("--since", metavar="T", help="override the cursor once: 3h, 90m, 14:00 or an ISO time")
    report.add_argument("--json", action="store_true", help="the same facts as one JSON object")
    _add_global_flags(report)
    _hooks(report)

    watch = sub.add_parser("watch", help="redraw the live screen every N seconds; record a verdict's change",
                           description="A foreground process in your own terminal: redraws the live "
                                       "screen (the headline, YOU with each line to paste, SESSIONS, "
                                       "CHANGES, TOOLS) every N seconds and appends to the record whenever a verdict "
                                       "changes, a session leaves or a new tool sighting appears; "
                                       "never moves the cursor. Ctrl-C stops it. With --now the clock "
                                       "starts there and moves N seconds per read; --ps is re-read "
                                       "at every read.")
    watch.add_argument("--every", metavar="N", type=_every, default=60,
                       help="seconds between redraws (default 60)")
    watch.add_argument("--ticks", metavar="N", type=_ticks,
                       help="test hook: stop after N reads instead of running until Ctrl-C")
    watch.add_argument("--collapsed", action="store_true",
                       help="start with child subagent and worker trees collapsed")
    _add_global_flags(watch)
    _hooks(watch)

    inspect_p = sub.add_parser("inspect", help="one read: full untruncated diagnostic block for matching sessions",
                               description="One read: full untruncated details for sessions matching a sid "
                                           "prefix, worker name, or repo name. Writes nothing.")
    inspect_p.add_argument("target", help="sid prefix, worker name, or repo name")
    inspect_p.add_argument("--all", action="store_true", help="include gone sessions too")
    inspect_p.add_argument("--json", action="store_true", help="the same facts as JSON")
    _add_global_flags(inspect_p)
    _hooks(inspect_p)

    findings = sub.add_parser("findings", help="the tool lines of the record, for agentik-hq",
                              description="The record's tool lines: each sighting of a tool the "
                                          "observer reads misbehaving, one line per sighting. Writes nothing.")
    findings.add_argument("--json", action="store_true", help="the lines as JSON")
    findings.add_argument("--since", metavar="T", help="from a time: 3h, 90m, 14:00 or an ISO time")
    _add_global_flags(findings)

    doctor = sub.add_parser("doctor", help="the state roots it can read and the tools it finds",
                            description="The state roots it can read, the tools it finds and the "
                                        "config path it resolved. Writes nothing. Exits 0 when ok, "
                                        "1 on check fail, 3 when state roots are absent.")
    doctor.add_argument("--json", action="store_true", help="the same facts as JSON")
    doctor.add_argument("--agents-root", metavar="DIR",
                        help="override the agentik-agents state directory")
    _add_global_flags(doctor)

    describe = sub.add_parser("describe", help="what the suite reads of the tool, as JSON",
                              description="One agentik.describe/1 object: the tool, its version, "
                                          "its verbs and the programs it needs. Writes nothing; "
                                          "runs only as `describe --json`.")
    describe.add_argument("--json", action="store_true", help="the object; needed")
    _add_global_flags(describe)
    return parser


def describe_answer():
    """The guide's section 11.3: the one object the suite reads of the tool. `reads` names no
    read: the observer has no config read and its `doctor --json` is not section 11.5's
    object, so the suite asks `doctor --json`, then `doctor`, as it does with none named."""
    return {
        "schema": "agentik.describe/1", "ok": True, "tool": "observer", "version": __version__,
        "summary": SUMMARY,
        "repo": "agentik-dev/agentik-observer", "plugin": "observer@agentik",
        "needs": [{"name": name, "kind": "program", "why": NEEDS_WHY[name],
                   "optional": name != "ps"} for name in guard.PROGRAMS],
        "verbs": [{"name": name, "summary": line, "top": False} for name, line in VERB_LINES],
        "reads": [],
    }


def config_path():
    """`${XDG_CONFIG_HOME:-~/.config}/agentik/observer/config.yaml` (observer-r1 section 4)."""
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(os.path.expanduser(base), "agentik", "observer", "config.yaml")


def _readable(path):
    if not os.path.isdir(path) or not os.access(path, os.R_OK | os.X_OK):
        return False
    try:
        os.listdir(path)
    except OSError:
        return False
    return True


def _count_dirs(path):
    """The folders directly under path; 0 when it is absent or unreadable."""
    try:
        with os.scandir(path) as entries:
            return sum(1 for entry in entries if entry.is_dir())
    except OSError:
        return 0


def _creatable(path):
    """Whether path is a writable folder, or its nearest existing parent is."""
    probe = path
    while not os.path.exists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            return False
        probe = parent
    return os.path.isdir(probe) and os.access(probe, os.W_OK | os.X_OK)


def _read_root(resolved, child):
    path, how = resolved
    readable = _readable(path)
    return {"path": path, "found_by": how, "exists": os.path.exists(path), "readable": readable,
            child: _count_dirs(os.path.join(path, child)) if readable else 0}


def doctor_facts(agents_root=None):
    agent_path, agent_how = roots.resolve_agents(agents_root)
    session = _read_root(roots.resolve_session(), "sessions")
    relay = _read_root(roots.resolve_relay(), "nights")
    harness = _read_root(roots.resolve_harness(), "sessions")
    observer_path, observer_how = roots.resolve_observer()
    agents = shutil.which(AGENTS)
    spec = shutil.which(SPEC)
    config = config_path()
    return {
        "version": __version__,
        "ok": session["readable"] or harness["readable"],
        "session": session,
        "relay": relay,
        "harness": harness,
        "observer": {"path": observer_path, "found_by": observer_how,
                     "exists": os.path.isdir(observer_path),
                     "writable": _creatable(observer_path)},
        "agents": {"name": AGENTS, "on_path": agents is not None, "path": agents,
                   "root": {"path": agent_path, "found_by": agent_how, "exists": os.path.exists(agent_path),
                            "readable": _readable(agent_path)}},
        "spec": {"name": SPEC, "on_path": spec is not None, "path": spec},
        "config": {"path": config, "exists": os.path.isfile(config)},
    }


def _how(found_by):
    """How a root was found, shown when it was not by its agentik name."""
    return " (%s)" % found_by if found_by in (roots.BY_ENV, roots.BY_OLD_NAME) else ""


def _root_state(facts, child):
    if not facts["exists"]:
        state = "absent"
    elif not facts["readable"]:
        state = "unreadable"
    else:
        state = "readable, %d %s" % (facts[child], child)
    return state + _how(facts["found_by"])


def _tilde(path):
    """A path under the home folder as `~/...`, for the table; JSON keeps it whole."""
    home = os.path.expanduser("~")
    if home not in ("", "/", "~") and (path == home or path.startswith(home + os.sep)):
        return "~" + path[len(home):]
    return path


def doctor_checks(facts):
    """Classify each doctor probe as (state, label, detail, path) for grade_exit and rendering."""
    session = facts["session"]
    harness = facts["harness"]
    relay = facts["relay"]
    obs = facts["observer"]
    agents = facts["agents"]
    state = agents["root"]
    state_text = "readable" if state["readable"] else ("unreadable" if state["exists"] else "absent")
    spec = facts.get("spec") or {"name": SPEC, "on_path": False, "path": None}
    config = facts["config"]

    def _primary_state(root_facts, other_readable):
        if root_facts["readable"]:
            return "ok"
        if root_facts["exists"]:
            return "fail"
        return "note" if other_readable else "unknown"

    sess_outcome = _primary_state(session, harness["readable"])
    harn_outcome = _primary_state(harness, session["readable"])
    relay_outcome = "ok" if relay["readable"] else ("warn" if relay["exists"] else "note")
    obs_outcome = "ok" if obs["writable"] else "fail"
    agents_outcome = "ok" if agents["on_path"] else "note"
    cfg_outcome = "ok" if config["exists"] else "note"

    if obs["exists"]:
        observer_state = "writable" if obs["writable"] else "not writable"
    else:
        observer_state = "absent, creatable" if obs["writable"] else "absent, not creatable"

    return [
        (sess_outcome, "session", _root_state(session, "sessions"), session["path"]),
        (relay_outcome, "relay", _root_state(relay, "nights"), relay["path"]),
        (harn_outcome, "harness", _root_state(harness, "sessions"), harness["path"]),
        (obs_outcome, "observer", observer_state + _how(obs["found_by"]), obs["path"]),
        ("ok" if state["readable"] else "note", "agents state",
         state_text + _how(state["found_by"]), state["path"]),
        (agents_outcome, "agents",
         "on PATH" if agents["on_path"] else "not on PATH: helpers as a count",
         agents["path"] or agents["name"]),
        ("ok" if spec["on_path"] else "note", "spec",
         "on PATH" if spec["on_path"] else "not on PATH: no requirements moves",
         spec["path"] or spec["name"]),
        (cfg_outcome, "config",
         "present, read in a later slice" if config["exists"] else "absent: the defaults",
         config["path"]),
    ]


def doctor_table(facts, mode=None):
    m = mode if isinstance(mode, term.Mode) else term.Mode(surface=term.SURFACE_PLAIN, color=False)
    g = term.glyphs_for(m)
    checks = doctor_checks(facts)
    rows = [("", "root", "state", "path")]
    for st, name, detail, path in checks:
        rows.append((st, name, detail, _tilde(path)))
    widths = [max(len(row[1]) for row in rows), max(len(row[2]) for row in rows)]
    lines = [term.paint_token("%s %s" % (PROG, facts["version"]), term.TokenTitle, m)]
    for idx, (st, name, detail, path) in enumerate(rows):
        if idx == 0:
            mark_col = " "
            name_txt = term.paint_token(name.ljust(widths[0]), term.TokenMuted, m)
            det_txt = term.paint_token(detail.ljust(widths[1]), term.TokenMuted, m)
            path_txt = term.paint_token(path, term.TokenMuted, m)
        else:
            raw_mark = g.mark(st)
            sgr = term.state_color_escape(st, m)
            mark_col = (sgr + raw_mark + term.RESET) if (m.color and sgr) else raw_mark
            name_txt = name.ljust(widths[0])
            det_txt = detail.ljust(widths[1])
            path_txt = path
        lines.append("%s  %s  %s  %s" % (mark_col, name_txt, det_txt, path_txt))
    if facts["ok"]:
        if facts["session"]["readable"]:
            msg = "doctor: ok, the session state root is readable"
        else:
            msg = "doctor: ok, the harness state root is readable"
        lines.append(term.paint_token(msg, term.TokenOK, m))
    return "\n".join(lines)


def doctor(args):
    facts = doctor_facts(getattr(args, "agents_root", None))
    checks = doctor_checks(facts)
    code = term.grade_exit([c[0] for c in checks])
    t = getattr(args, "term", None) or make_term(args=args)
    mode = getattr(args, "mode", None) or resolve_mode(args=args)
    if args.json:
        # the spec row is the table's alone: the JSON keeps its keys (packet ob8-spec-moves R6)
        t.json({k: v for k, v in facts.items() if k != "spec"})
    else:
        t.verbatim(doctor_table(facts, mode=mode))
    if code != term.EXIT_OK:
        if not facts["ok"]:
            refusal(
                label="doctor",
                state="the session state root is not readable",
                thing=facts["session"]["path"],
                why="neither session nor harness state root is readable",
                fix="agentik-observer doctor --json",
                args=args,
                t=t,
            )
        elif not facts["observer"]["writable"]:
            refusal(
                label="doctor",
                state="the observer state root is not writable",
                thing=facts["observer"]["path"],
                fix="agentik-observer doctor --json",
                args=args,
                t=t,
            )
    return code


def parse_now(value):
    """`--now`'s ISO time as an epoch; the system clock without it."""
    if value is None:
        return time.time()
    at = sources.parse_iso(value)
    if at is None:
        raise UsageError("--now: not an ISO 8601 time: %r" % value)
    return at


RELATIVE = re.compile(r"^(\d+)\s*([mhd])$")


def parse_since(value, now):
    """`--since`: `3h`, `90m`, `2d` before now; `14:00`, the last such local time; or an ISO time."""
    match = RELATIVE.match(value.strip())
    if match:
        # Bound the conversion even on interpreters without a digit limit.
        amount = match.group(1).lstrip("0") or "0"
        if len(amount) <= len(str(sources.EPOCH_MAX)):
            at = now - int(amount) * {"m": 60, "h": 3600, "d": 86400}[match.group(2)]
            if sources.epoch(at) is not None:
                return at
        raise UsageError("--since: duration is outside the supported time range")
    clock = re.match(r"^(\d{1,2}):(\d{2})$", value.strip())
    if clock:
        hour, minute = int(clock.group(1)), int(clock.group(2))
        if hour > 23 or minute > 59:
            raise UsageError("--since: not a time of day: %r" % value)
        today = datetime.datetime.fromtimestamp(now).replace(hour=hour, minute=minute, second=0, microsecond=0)
        at = today.timestamp()
        return at - 86400 if at > now else at
    at = sources.parse_iso(value)
    if at is None:
        raise UsageError("--since: not 3h, 90m, 14:00 or an ISO time: %r" % value)
    return at


def _ps_text(args):
    if args.ps is None:
        return sources.ps_listing()
    try:
        with open(args.ps, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError as exc:
        raise UsageError("--ps: cannot read %s: %s" % (args.ps, exc.strerror or exc))


def look(args, now, spec=True):
    """One read of every source: (sessions, verdicts by sid, meta); None when no session root is readable.
    `spec=False` starts no `agentik-spec` read: `inspect` shows none of its moves (ob8-spec-moves R9)."""
    session_root = roots.session_root()
    harness_root = roots.harness_root()
    agents_root = roots.agents_root(getattr(args, "agents_root", None))
    have_roots = _readable(session_root) or _readable(harness_root)
    if not have_roots and not getattr(args, "attention", False):
        refusal(
            label="observer",
            state="the session state root is not readable",
            thing=session_root,
            rows=[("session", session_root), ("harness", harness_root)],
            fix="agentik-observer doctor",
            args=args,
        )
        return None
    cfg = verdict.config()
    ps_text = _ps_text(args)
    agents = sources.agents_status(cfg["quiet"] // 60)
    sessions, meta = sources.gather(
        session_root, roots.relay_root(), ps_text, now, cfg["horizon"], agents,
        harness_root=harness_root, agy_data_dir=roots.agy_data_dir(),
        agents_root=agents_root, allow_lsof=(args.ps is None),
    )
    if getattr(args, "attention", False):
        meta["roots"] = "ok" if have_roots else "unavailable"
        meta["processes"] = "ok" if meta["process_count"] else "unavailable"
        if args.ps is not None and meta["process_count"]:
            meta["processes"] = "saved"
    dirty = {}
    for s in sessions:
        if s.get("repo"):
            if s["repo"] not in dirty:
                dirty[s["repo"]] = sources.git_dirty(s["repo"])
            s["dirty"] = dirty[s["repo"]]

    by_sid = {s["sid"]: s for s in sessions}
    verdicts = {}
    for s in sessions:
        if s.get("parent_cid") is not None:
            verdicts[s["sid"]] = verdict.decide(s, now, cfg)
    for s in sessions:
        if s.get("parent_cid") is None:
            continue
        cv = verdicts[s["sid"]]
        if cv.name == "gone":
            continue
        anc = report._top_ancestor(s, by_sid)
        parent = by_sid.get(anc) if anc else None
        if parent is not None:
            parent["has_active_children"] = True
            if cv.name in ("busy", "waiting on a helper", "stuck", "waiting on you"):
                parent["working_children_count"] = (parent.get("working_children_count") or 0) + 1
    for s in sessions:
        if s["sid"] not in verdicts:
            verdicts[s["sid"]] = verdict.decide(s, now, cfg)
    for s in sessions:
        pcid = s.get("parent_cid")
        if pcid is None or s.get("worker_role") != "subagent" or s.get("process") is not None:
            continue
        if verdicts[s["sid"]].name == "gone":
            continue
        anc = report._top_ancestor(s, by_sid)
        parent = by_sid.get(anc) if anc else by_sid.get(pcid)
        if parent is not None and verdicts[parent["sid"]].name == "gone":
            s["parent_gone"] = True
            verdicts[s["sid"]] = verdict.decide(s, now, cfg)

    meta["quotas"] = sources.quotas(harness_root, roots.session_roots(), now,
                                    observer_root=roots.observer_root(),
                                    agents_root=agents_root, agents_data=agents)
    continuous = getattr(args, "verb", None) == "watch" and getattr(args, "ticks", None) is None
    meta["resources"] = resources.snapshot(now, sessions=sessions, allow_bg=continuous) if args.ps is None else None
    meta["spec"] = sources.spec_reads(_checkouts(sessions, verdicts)) if args.ps is None and spec else None
    return sessions, verdicts, meta


def _checkouts(sessions, verdicts):
    """`(top, name)` of each distinct checkout of a live top-level session, in the sessions' order."""
    live = [s for s in sessions if verdicts[s["sid"]].name != "gone"]
    top_live, _kids, _counts = report.hierarchy(live, verdicts)
    out, seen = [], set()
    for s in top_live:
        top = s.get("repo")
        if isinstance(top, str) and top.startswith("/") and top not in seen:
            seen.add(top)
            out.append((top, s.get("repo_name") or os.path.basename(top)))
    return out


def _moves(live, verdicts, now=None, copy_safe=False, spec=None):
    top_live, _kids, _counts = report.hierarchy(live, verdicts)
    top_names = report.names(top_live)
    all_names = report.names(live)
    out = []
    for s in live:
        label = top_names.get(s["sid"]) or all_names.get(s["sid"])
        out.extend(verdict.moves(s, verdicts[s["sid"]], label, now))
    return out + verdict.question_moves(top_live, copy_safe=copy_safe) + verdict.spec_moves(spec)


def footer(live, sessions, now, meta):
    """`status`'s last line, which `watch` prints under each table too."""
    text = "status: %d live of %d known at %s; %d claude process%s without a sid" % (
        len(live), len(sessions), report.clock(now), meta["anonymous"], "" if meta["anonymous"] == 1 else "es")
    agys = meta.get("anonymous_agys") or 0
    if agys:
        text += "; %d agy process%s without a cid" % (agys, "" if agys == 1 else "es")
    augs = meta.get("anonymous_auggies") or 0
    if augs:
        text += "; %d auggie process%s without a sid" % (augs, "" if augs == 1 else "es")
    return text


def status(args):
    t = getattr(args, "term", None) or make_term(args=args)
    mode = getattr(args, "mode", None) or resolve_mode(args=args)
    try:
        now = parse_now(args.now)
        seen = look(args, now)
    except UsageError as exc:
        refusal(label="usage", state=str(exc), fix="agentik-observer status --help", args=args, t=t)
        return term.EXIT_USAGE
    if seen is None:
        return term.EXIT_UNKNOWN
    sessions, verdicts, meta = seen
    live = [s for s in sessions if verdicts[s["sid"]].name != "gone"]
    if getattr(args, "attention", False):
        from observer import attention
        # Without ps, a missing process is not evidence of a stalled session.
        native = [s for s in live if (s.get("activity") or {}).get("host") != "codex"]
        if meta["processes"] == "unavailable":
            moves = verdict.question_moves(sessions) + verdict.spec_moves(meta.get("spec"))
        else:
            moves = _moves(native, verdicts, now, spec=meta.get("spec"))
        moves.extend(resources.resource_moves(meta.get("resources")))
        data = attention.snapshot(now, sessions, moves, meta, args.ps is not None, fixed=args.now is not None)
        if args.json:
            t.json(data)
        else:
            for line in attention.lines(data):
                t.verbatim(line)
        return term.EXIT_OK
    top_all, _all_kids, _all_counts = report.hierarchy(sessions, verdicts, all_sessions=sessions, show_all=True)
    top_live, _live_kids, _live_counts = report.hierarchy(live, verdicts, all_sessions=sessions)
    shown = sessions if args.all else live
    top_shown, kids_map, counts_map = report.hierarchy(
        shown, verdicts, all_sessions=sessions, show_all=args.all,
    )
    if args.json:
        all_moves = _moves(live, verdicts, now, spec=meta.get("spec")) + resources.resource_moves(meta.get("resources"))
        out = {"now": sources.iso(now),
               "quotas": meta.get("quotas") or [],
               "resources": meta.get("resources"),
               "gate_jobs": meta.get("gate_jobs") or [],
               "projects": report.projects_json(top_shown, verdicts, kids_map, counts_map),
               "sessions": [report.session_json(s, verdicts[s["sid"]], now,
                                                children=kids_map.get(s["sid"]),
                                                verdict_by_sid=verdicts,
                                                child_counts_val=counts_map.get(s["sid"]))
                            for s in top_shown],
               "moves": [{k: m[k] for k in m if k != "paste"}  # status --json unchanged (slice 3 ruling 2)
                         for m in sorted(all_moves, key=lambda m: m["rank"])],
               "tools": record.sightings(live, verdicts, now),
               "known": len(top_all), "anonymous_claudes": meta["anonymous"],
               "anonymous_agys": meta.get("anonymous_agys", 0), "agents": meta["agents"]}
        t.json(out)
        return term.EXIT_OK
    for line in report.table(shown, verdicts, now, meta["agents"], all_sessions=sessions,
                             show_all=args.all, collapsed=getattr(args, "collapsed", False),
                             color=mode.color, mode=mode):
        t.verbatim(line)
    t.verbatim(footer(top_live, top_all, now, meta))
    return term.EXIT_OK


def report_verb(args):
    t = getattr(args, "term", None) or make_term(args=args)
    try:
        now = parse_now(args.now)
        override = parse_since(args.since, now) if args.since else None
        seen = look(args, now)
    except UsageError as exc:
        refusal(label="usage", state=str(exc), fix="agentik-observer report --help", args=args, t=t)
        return term.EXIT_USAGE
    if seen is None:
        return term.EXIT_UNKNOWN
    sessions, verdicts, meta = seen
    live = [s for s in sessions if verdicts[s["sid"]].name != "gone"]
    top_live, _kids, _counts = report.hierarchy(live, verdicts, all_sessions=sessions)
    last = cursor.read()
    logs = {}
    for s in live:
        at, entry = cursor.since(last, s)
        s["seen"] = entry
        s["since"] = override if override is not None else at
        if s.get("repo"):
            key = (s["repo"], s["since"])
            if key not in logs:
                logs[key] = sources.git_log_since(s["repo"], s["since"])
            s["commits"] = logs[key]
    since = override if override is not None else last.get("at")
    moves = _moves(live, verdicts, now, spec=meta.get("spec"))
    tools = record.sightings(live, verdicts, now)
    quotas = meta.get("quotas") or ()
    if args.json:
        t.json(report.render_json(live, verdicts, moves, since, now, tools,
                                  quotas=quotas, all_sessions=sessions))
    else:
        for line in report.lines(live, verdicts, moves, since, now, tools, quotas=quotas):
            t.verbatim(line)
    code = term.EXIT_OK
    try:  # every run, --peek included; a fresh file keeps its fresh_s, whoever wrote it (ruling 1b; review F2)
        headline.write(headline.facts(top_live, verdicts, moves, now, "report", headline.report_fresh_s(now)))
    except (guard.GuardError, OSError, ValueError) as exc:
        refusal(label="report", state="headline.json was not written", why=str(exc),
                fix="agentik-observer doctor", args=args, t=t)
        code = term.EXIT_FAIL
    try:
        record.append([record.session_line(s, verdicts[s["sid"]], now) for s in top_live] + tools)
        if not args.peek:
            per = {}
            for s in top_live:
                charter = s.get("charter") or {}
                commits = s.get("commits") or []
                old = s.get("seen") or {}
                per[s["sid"]] = {"done": charter.get("done"), "next": charter.get("next_act"),
                                 "commit": commits[0][0] if commits else old.get("commit")}
            cursor.write(now, per)
    except (guard.GuardError, OSError) as exc:
        refusal(label="report", state="the record or the cursor was not written", why=str(exc),
                fix="agentik-observer doctor", args=args, t=t)
        return term.EXIT_FAIL
    return code


def _matches_target(s, query):
    q = query.strip().lower()
    if not q:
        return False
    sid = (s.get("sid") or "").lower()
    if sid.startswith(q):
        return True
    q_worker = q.lstrip("@")
    wname = (s.get("worker_name") or "").lower()
    if wname and (wname == q_worker or wname.startswith(q_worker)):
        return True
    rname = (s.get("repo_name") or "").lower()
    return bool(rname and rname == q)


def inspect_cmd(args):
    t = getattr(args, "term", None) or make_term(args=args)
    query = (args.target or "").strip()
    if not query:
        refusal(label="usage", state="inspect: target must not be empty",
                fix="agentik-observer inspect --help", args=args, t=t)
        return term.EXIT_USAGE
    try:
        now = parse_now(args.now)
        seen = look(args, now, spec=False)
    except UsageError as exc:
        refusal(label="usage", state=str(exc), fix="agentik-observer inspect --help", args=args, t=t)
        return term.EXIT_USAGE
    if seen is None:
        return term.EXIT_UNKNOWN
    sessions, verdicts, _meta = seen
    live = [s for s in sessions if verdicts[s["sid"]].name != "gone"]
    pool = sessions if args.all else live
    matches = [s for s in pool if _matches_target(s, query)]
    _top, kids_map, counts_map = report.hierarchy(
        pool, verdicts, all_sessions=sessions, show_all=args.all,
    )
    all_names = report.names(pool)
    moves_by_sid = {}
    for s in matches:
        smoves = verdict.moves(s, verdicts[s["sid"]], all_names.get(s["sid"]), now)
        if s.get("open_questions") and s.get("parent_cid") is None:
            smoves.extend(verdict.question_moves([s], copy_safe=True))
        moves_by_sid[s["sid"]] = smoves

    if args.json:
        t.json(report.inspect_json(matches, verdicts, kids_map, counts_map, moves_by_sid, query, now))
        return term.EXIT_OK if matches else term.EXIT_FAIL

    if not matches:
        gone_matches = [s for s in sessions if verdicts[s["sid"]].name == "gone" and _matches_target(s, query)]
        if gone_matches and not args.all:
            refusal(
                label="inspect",
                state="no live session matched %r" % query,
                why="%d gone" % len(gone_matches),
                fix="agentik-observer inspect %s --all" % query,
                args=args,
                t=t,
            )
        else:
            refusal(
                label="inspect",
                state="no session matched %r" % query,
                fix="agentik-observer status --all",
                args=args,
                t=t,
            )
        return term.EXIT_FAIL

    for line in report.inspect_lines(matches, verdicts, kids_map, moves_by_sid, now):
        t.verbatim(line)
    return term.EXIT_OK


def findings(args):
    t = getattr(args, "term", None) or make_term(args=args)
    try:
        since = parse_since(args.since, time.time()) if args.since else None
    except UsageError as exc:
        refusal(label="usage", state=str(exc), fix="agentik-observer findings --help", args=args, t=t)
        return term.EXIT_USAGE
    rows = record.read(since=since, kind="tool")
    if args.json:
        t.json(rows)
        return term.EXIT_OK
    if not rows:
        t.verbatim("findings: none in %s" % record.path())
        return term.EXIT_OK
    for row in rows:
        paths = ", ".join(e.get("path") or "?" for e in row.get("evidence") or [])
        t.verbatim("%s %s: %s (%s)" % (row.get("ts"), row.get("tool"), row.get("what"), paths))
    return term.EXIT_OK


def _help_index_text():
    return "\n".join([
        "%s: watch open Claude Code, Antigravity, and Auggie sessions" % PROG,
        "",
        "usage: %s <verb> [options]" % PROG,
        "",
        "verbs:",
    ] + ["  %-11s%s" % (name, line) for name, line in VERB_LINES] + [
        "",
        "global:",
        "  --plain       plain text surface, zero ANSI escapes",
        "  --color       force tiered ANSI color",
        "  --no-color    disable ANSI color",
        "  --ascii       1-column ASCII glyphs",
        "  --accessible  static screen-reader output, no redraw",
        "  --no-input    disable interactive prompts and keys",
        "  --json        machine-readable UTF-8 JSON on stdout",
        "  --version     print version and exit",
        "",
        "exit codes:",
        "  0  ok (warnings pass)",
        "  1  check or action failed",
        "  2  bad CLI usage or flag conflict",
        "  3  unknown or unreadable state root probe",
        "",
        "help:",
        "  %s <verb> --help   options for one verb" % PROG,
        "  %s help <verb>     same as <verb> --help" % PROG,
        "  %s help flags      global flags and exit codes" % PROG,
    ])


def _help_flags_text():
    return "\n".join([
        "%s: global flags and exit codes" % PROG,
        "",
        "global:",
        "  --plain       plain text surface, zero ANSI escapes (conflicts with --json)",
        "  --color       force tiered ANSI color on TTY or pipe",
        "  --no-color    disable ANSI color while keeping screen layout",
        "  --ascii       use 1-column ASCII marks instead of UTF-8",
        "  --accessible  disable live redraws for screen readers ($AGENTIK_OBSERVER_ACCESSIBLE, $CLI_ACCESSIBLE)",
        "  --no-input    disable interactive tty input in watch",
        "  --json        UTF-8 JSON on stdout; preserves 0/1/2/3 exit codes",
        "",
        "exit codes:",
        "  0  ok (warnings pass)",
        "  1  check or action failed",
        "  2  bad CLI usage or flag conflict",
        "  3  unknown or unreadable state root probe",
    ])


def _subparser_map(parser):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action.choices
    return {}


def _describe_form(raw_argv):
    """Judge `describe` on the raw argv; the exit code, or None where the verb is not `describe`
    or the argv is `describe --json`.

    The form is judged before the global flags are taken out, so a global flag before or after
    the verb is another word (the guide's 11.3, "the one fixed argv"). Help wins first: `--help`
    or `-h` anywhere beside the verb prints the verb's help with exit 0, before any global-flag
    conflict is judged; every other argv exits 2 on one line naming `describe --json`.
    """
    verb = next((word for word in raw_argv if not word.startswith("-")), None)
    if verb != "describe" or raw_argv == ["describe", "--json"]:
        return None
    try:
        flags, _rest = term.parse_global_flags(raw_argv, env=os.environ)
        writer = make_term(flags=flags)
    except ValueError:
        writer = make_term()
    if any(word in ("-h", "--help") for word in raw_argv):
        writer.help_page(_subparser_map(build_parser())["describe"].format_help(),
                         version=__version__, tool_name=PROG, command_openings=_COMMAND_OPENINGS)
        return term.EXIT_OK
    refusal(label="usage", state="describe runs only as: %s describe --json" % PROG, t=writer)
    return term.EXIT_USAGE


def main(argv=None):
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    judged = _describe_form(raw_argv)
    if judged is not None:
        return judged
    try:
        flags, rest = term.parse_global_flags(raw_argv, env=os.environ)
    except ValueError as exc:
        writer = make_term()
        refusal(label="usage", state=str(exc), fix="%s help" % PROG, t=writer)
        return term.EXIT_USAGE

    t = make_term(flags=flags)
    mode = resolve_mode(flags=flags)

    # Zero-I/O version and help paths before constructing state probes.
    if rest in (["--version"], ["version"]):
        if flags["json_mode"]:
            t.json({"name": PROG, "version": __version__})
        else:
            t.verbatim("%s %s" % (PROG, __version__))
        return term.EXIT_OK

    if rest in (["--help"], ["-h"], ["help"]):
        t.help_page(_help_index_text(), version=__version__, tool_name=PROG,
                    command_openings=_COMMAND_OPENINGS)
        return term.EXIT_OK

    if len(rest) == 2 and rest[0] == "help":
        topic = rest[1]
        if topic == "flags":
            t.help_page(_help_flags_text(), version=__version__, tool_name=PROG,
                        command_openings=_COMMAND_OPENINGS)
            return term.EXIT_OK
        if topic == "all":
            parser = build_parser()
            subs = _subparser_map(parser)
            pages = [_help_index_text()]
            for v in VERBS:
                pages.extend(["", subs[v].format_help().rstrip()])
            t.help_page("\n".join(pages), version=__version__, tool_name=PROG,
                        command_openings=_COMMAND_OPENINGS)
            return term.EXIT_OK
        if topic in VERBS:
            rest = [topic, "--help"]
        else:
            refusal(label="usage", state="unknown help topic", thing=topic,
                    fix="%s help" % PROG, t=t)
            return term.EXIT_USAGE

    if not rest:
        if flags["json_mode"]:
            refusal(label="usage", state="a verb is needed", fix="%s help" % PROG, t=t)
            return term.EXIT_USAGE
        t.welcome(
            name=PROG,
            version=__version__,
            state="waiting",
            summary="usage: %s <verb> [options]" % PROG,
            commands=[
                ("status", "live session table"),
                ("report", "twelve-line read"),
                ("watch", "live terminal screen"),
                ("doctor", "probe state roots"),
            ],
            footers=[("Every command", "%s help" % PROG)],
            err=True,
        )
        return term.EXIT_USAGE

    parser = build_parser()
    subs = _subparser_map(parser)
    if len(rest) >= 2 and rest[0] in subs and any(h in ("-h", "--help") for h in rest[1:]):
        t.help_page(subs[rest[0]].format_help(), version=__version__, tool_name=PROG,
                    command_openings=_COMMAND_OPENINGS)
        return term.EXIT_OK

    if rest[0] == "describe":
        # the one fixed argv, read before any state root is probed (the guide's section 11.3)
        if rest != ["describe"] or not flags["json_mode"]:
            refusal(label="usage", state="describe runs only as: %s describe --json" % PROG, t=t)
            return term.EXIT_USAGE
        t.json(describe_answer())
        return term.EXIT_OK

    try:
        args = parser.parse_args(rest)
    except UsageError as exc:
        verb = rest[0] if rest and rest[0] in VERBS else ""
        fix_cmd = "%s %s --help" % (PROG, verb) if verb else "%s help" % PROG
        refusal(label="usage", state=str(exc), fix=fix_cmd, t=t)
        return term.EXIT_USAGE

    args.plain = flags["plain"]
    args.force_color = flags["force_color"]
    args.no_color = flags["no_color"]
    args.ascii = flags["ascii_mode"]
    args.accessible = flags["accessible"]
    args.no_input = flags["no_input"]
    args.json = flags["json_mode"] or bool(getattr(args, "json", False))
    args.mode = mode
    args.term = t

    if args.verb is None:
        refusal(label="usage", state="a verb is needed", fix="%s help" % PROG, args=args, t=t)
        return term.EXIT_USAGE
    if args.verb == "watch" and args.json:
        refusal(label="watch", state="--json is not supported on watch",
                fix="%s status --json" % PROG, args=args, t=t)
        return term.EXIT_USAGE
    if args.verb == "doctor":
        return doctor(args)
    if args.verb == "status":
        return status(args)
    if args.verb == "report":
        return report_verb(args)
    if args.verb == "inspect":
        return inspect_cmd(args)
    if args.verb == "findings":
        return findings(args)
    from observer import watch  # here, not at the top: watch reads through this module
    return watch.run(args)


if __name__ == "__main__":
    sys.exit(main())
