#!/usr/bin/env python3
"""Shared `agentik_term` helpers for `agentik-respeak` CLI scripts (Python 3.9+ stdlib)."""
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from agentik_term import term  # noqa: E402


def manifest_version(plugin_root=None):
    """Read plugin version from local plugin.json with zero network I/O."""
    base = plugin_root or os.environ.get("CLAUDE_PLUGIN_ROOT") or ROOT
    path = os.path.join(base, ".claude-plugin", "plugin.json")
    try:
        with open(path, encoding="utf-8") as fh:
            return str(json.load(fh).get("version") or "unknown")
    except (OSError, ValueError):
        return "unknown"


def make_term(flags=None, env=None, out=None, err=None):
    """Build a `term.Term` from parsed global flags and environment."""
    f = flags or {}
    env_map = os.environ if env is None else env
    return term.Term(
        no_color=bool(f.get("no_color", False)),
        quiet=bool(f.get("json_mode", False)),
        env=env_map,
        out=sys.stdout if out is None else out,
        err=sys.stderr if err is None else err,
        plain=bool(f.get("plain", False)),
        force_color=bool(f.get("force_color", False)),
        ascii_mode=bool(f.get("ascii_mode", False)),
        accessible=bool(f.get("accessible", False)),
        accessible_env="RESPEAK_ACCESSIBLE",
    )


def capture(mode: term.Mode):
    """Render to memory with a caller's screen, color and character choices."""
    class Output(io.StringIO):
        def isatty(self):
            return mode.surface == term.SURFACE_SCREEN

    out = Output()
    renderer = term.Term(out=out, err=io.StringIO(), env={"LANG": "C.UTF-8"},
                         accessible=not mode.redraw, ascii_mode=mode.ascii,
                         force_color=mode.color, no_color=not mode.color, tier=mode.tier)
    return renderer, out


def refuse(t, label, why, fix="", rows=(), state="refused", exit_code=2):
    """Render a copy-safe left-rail refusal card on stderr and return exit_code."""
    t.refusal_card(
        label=label,
        state=state,
        why=why,
        rows=rows,
        fix=fix,
        next_command=bool(fix),
        err=True,
    )
    return exit_code


def parse_flags(argv, env=None, tool_label="respeak", help_cmd="agentik-respeak --help"):
    """Extract global CLI flags via `term.parse_global_flags`; refuse conflicts with exit 2."""
    env_map = os.environ if env is None else env
    try:
        flags, rest = term.parse_global_flags(argv, env=env_map)
        return flags, rest, None
    except ValueError as exc:
        # Build a non-json Term so refusal_card renders cleanly on stderr.
        fallback_flags = {
            "plain": "--plain" in argv,
            "json_mode": False,
            "no_color": "--no-color" in argv or bool(env_map.get("NO_COLOR")),
            "force_color": "--color" in argv and "--plain" not in argv,
            "ascii_mode": "--ascii" in argv,
            "accessible": "--accessible" in argv,
        }
        t = make_term(fallback_flags, env=env_map)
        refuse(t, tool_label, str(exc), fix=help_cmd, exit_code=term.EXIT_USAGE)
        return None, [], term.EXIT_USAGE


def _grade_for_checks(checks):
    failed = sum(1 for c in checks if c.get("status") == "fail")
    unknown = sum(1 for c in checks if c.get("status") == "unknown")
    warned = sum(1 for c in checks if c.get("status") == "warn")
    if failed:
        return "unhealthy"
    if unknown:
        return "unknown"
    if warned:
        return "degraded"
    return "healthy"


def render_doctor_reading(checks, all_rows=False, flags=None, header="agentik-respeak doctor"):
    """Render doctor checks via `term.reading` and return `term.grade_exit` (0/1/3)."""
    t = make_term(flags)
    failed = sum(1 for c in checks if c.get("status") == "fail")
    warned = sum(1 for c in checks if c.get("status") == "warn")
    unknown = sum(1 for c in checks if c.get("status") == "unknown")
    passed = sum(1 for c in checks if c.get("status") == "ok")
    rows = [
        {
            "state": c.get("status", "unknown"),
            "label": c.get("name", ""),
            "finding": c.get("detail", ""),
            "fix": (c.get("remedy") or "") if c.get("status") != "ok" else "",
        }
        for c in checks
    ]
    more = "" if (all_rows or passed == 0) else "agentik-respeak doctor --all"
    g = term.glyphs_for(t.out.mode)
    need_total = failed + warned
    say_parts = []
    if need_total > 0:
        say_parts.append("1 check needs you" if need_total == 1 else "%d checks need you" % need_total)
    if unknown > 0:
        if need_total > 0:
            say_parts.append("%d unknown" % unknown)
        else:
            say_parts.append("1 check could not be read" if unknown == 1 else "%d checks could not be read" % unknown)
    say_parts.append("%d pass" % passed)
    t.reading(
        header=header,
        grade=_grade_for_checks(checks),
        rows=rows,
        say=(" %s " % g.note).join(say_parts),
        more=more,
        all_rows=bool(all_rows),
    )
    return term.grade_exit(checks)


def _cli(argv):
    """Small subcommand interface for bash wrappers (`doctor-reading`, `refuse`, `help`, `json`)."""
    if not argv:
        return 2
    cmd = argv[0]
    rest = argv[1:]
    flags, tail, err_rc = parse_flags(rest)
    if err_rc is not None:
        return err_rc
    t = make_term(flags)

    if cmd == "refuse":
        label = tail[0] if len(tail) > 0 else "respeak"
        why = tail[1] if len(tail) > 1 else "refused"
        fix = tail[2] if len(tail) > 2 else ""
        return refuse(t, label, why, fix=fix, exit_code=term.EXIT_USAGE)

    if cmd == "help":
        tool_name = tail[0] if len(tail) > 0 else "agentik-respeak"
        text = sys.stdin.read()
        t.help_page(text, version=manifest_version(), tool_name=tool_name)
        return 0

    if cmd == "doctor-reading":
        all_rows = "--all" in tail
        raw_lines = [ln for ln in sys.stdin.read().splitlines() if ln.strip()]
        checks = []
        for ln in raw_lines:
            try:
                checks.append(json.loads(ln))
            except ValueError:
                name, _, detail = ln.partition(":")
                checks.append({"name": name.strip(), "status": "unknown", "detail": detail.strip(), "remedy": None})
        return render_doctor_reading(checks, all_rows=all_rows, flags=flags)

    if cmd == "json":
        obj = json.loads(sys.stdin.read())
        t.json(obj)
        return 0

    return refuse(t, "respeak", "unknown helper command %r" % cmd)


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
