"""Shared CLI mode, global-flag, help, JSON, and refusal-card helpers for agentik-agents."""
from __future__ import annotations

import argparse
import json
import os
import sys

_HERE = os.path.dirname(os.path.realpath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from agentik_term import term  # noqa: E402

GLOBAL_FLAG_NAMES = (
    "--plain",
    "--color",
    "--no-color",
    "--ascii",
    "--accessible",
    "--no-input",
)


def parse_flags(argv, env=None):
    """Extract global CLI UX flags and return (flags, rest).

    Raises ValueError when --plain and --json are given together.
    """
    return term.parse_global_flags(argv, env=os.environ if env is None else env)


def make_term(flags=None, out=None, err=None, env=None):
    """Construct a Term configured from parsed global flags."""
    fl = flags or {}
    use_env = os.environ if env is None else env
    return term.Term(
        no_color=bool(fl.get("no_color", False)),
        env=use_env,
        out=out,
        err=err,
        plain=bool(fl.get("plain", False)),
        force_color=bool(fl.get("force_color", False)),
        ascii_mode=bool(fl.get("ascii_mode", False)),
        accessible=bool(fl.get("accessible", False)),
        accessible_env="AGENTIK_AGENTS_ACCESSIBLE",
    )


def refuse(t, label="cli", thing="", state="refused", why="", rows=(), fix="",
           chosen=False, at="", log="", err=True):
    """Render a copy-safe refusal card via agentik_term."""
    t.refusal_card(
        label=label,
        thing=thing,
        state=state,
        chosen=chosen,
        why=why,
        rows=rows,
        fix=fix,
        at=at,
        log=log,
        err=err,
    )
    t.flush()


def _clean_json_str(val):
    return term.JSON_CONTROL.sub("", term.ESCAPE.sub("", val))


def _cleaned_iterative(obj):
    """Iteratively sanitize strings inside nested dicts/lists without blowing recursion limit."""
    if isinstance(obj, str):
        return _clean_json_str(obj)
    if isinstance(obj, dict):
        root = {term.clean(k): v for k, v in obj.items()}
    elif isinstance(obj, (list, tuple)):
        root = list(obj)
    else:
        return obj
    stack = [root]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            for k in list(cur):
                v = cur[k]
                if isinstance(v, str):
                    cur[k] = _clean_json_str(v)
                elif isinstance(v, dict):
                    nv = {term.clean(nk): nv_ for nk, nv_ in v.items()}
                    cur[k] = nv
                    stack.append(nv)
                elif isinstance(v, (list, tuple)):
                    nv = list(v)
                    cur[k] = nv
                    stack.append(nv)
        elif isinstance(cur, list):
            for i in range(len(cur)):
                v = cur[i]
                if isinstance(v, str):
                    cur[i] = _clean_json_str(v)
                elif isinstance(v, dict):
                    nv = {term.clean(nk): nv_ for nk, nv_ in v.items()}
                    cur[i] = nv
                    stack.append(nv)
                elif isinstance(v, (list, tuple)):
                    nv = list(v)
                    cur[i] = nv
                    stack.append(nv)
    return root


def emit_json(t, obj, indent=None):
    """Write clean UTF-8 JSON to t.out without NaN/Infinity or ANSI bytes."""
    if t.out.gone:
        return
    cleaned = _cleaned_iterative(obj)
    text = json.dumps(cleaned, ensure_ascii=False, indent=indent, allow_nan=False)
    t.out.write(text)
    t.out.flush()


def _write_help_lines(lines, out=None):
    if out is not None:
        for ln in lines:
            out.write(ln + "\n")
        out.flush()
        return
    target = sys.stderr if sys.stdout is None else sys.stdout
    for ln in lines:
        target.write(ln + "\n")
    target.flush()


def write_help(t, text, version="", tool_name="agentik agents", out=None):
    """Render Level-2/3 help text via agentik_term; sends to stderr when stdout is closed."""
    stream = t.err if (out is None and sys.stdout is None) else t.out
    lines = term.format_help_page(
        text,
        version=version,
        tool_name=tool_name,
        mode=stream.mode,
        width=stream.width(),
    )
    _write_help_lines(lines, out=out)


def write_help_index(t, out=None, **kwargs):
    """Render Level-1 help index via agentik_term; sends to stderr when stdout is closed."""
    stream = t.err if (out is None and sys.stdout is None) else t.out
    lines = term.format_help_index(
        mode=stream.mode,
        width=stream.width(),
        **kwargs,
    )
    _write_help_lines(lines, out=out)


def plugin_version(here=None):
    """Read plugin version from plugin.json with zero network I/O."""
    base = here or _HERE
    candidates = (
        os.path.join(base, "plugin.json"),
        os.path.join(os.path.dirname(base), ".claude-plugin", "plugin.json"),
    )
    for path in candidates:
        try:
            with open(path, encoding="utf-8") as fh:
                doc = json.load(fh)
            ver = doc.get("version")
            if isinstance(ver, str) and ver:
                return ver
        except (OSError, ValueError):
            continue
    return "0.0.0-unknown"


def closed_pipe(run):
    """Run entry point, returning 141 on broken stdout pipe and handling closed fd 1."""
    try:
        try:
            return run()
        finally:
            if sys.stdout is not None:
                sys.stdout.flush()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 141


class RefusalParser(argparse.ArgumentParser):
    """ArgumentParser that routes help through agentik_term and errors through refusal_card."""

    def __init__(self, *args, term_obj=None, version="", tool_name="agentik agents",
                 fix_cmd=None, **kwargs):
        self._term_obj = term_obj
        self._version = version
        self._tool_name = tool_name
        self._fix_cmd = fix_cmd
        super().__init__(*args, **kwargs)

    def _get_term(self):
        if self._term_obj is not None:
            return self._term_obj
        return make_term()

    def print_help(self, file=None):
        t = self._get_term()
        write_help(t, self.format_help(), version=self._version, tool_name=self._tool_name, out=file)

    def error(self, message):
        t = self._get_term()
        fix = self._fix_cmd or (f"{self.prog} --help" if self.prog else "")
        refuse(
            t,
            label="usage",
            thing=self.prog or "cli",
            state=message,
            fix=fix,
        )
        self.exit(2)


def add_global_flags(parser):
    """Register standard CLI UX flags on an ArgumentParser for help visibility."""
    parser.add_argument("--plain", action="store_true", help="plain unstyled output")
    parser.add_argument("--color", action="store_true", help="force SGR color")
    parser.add_argument("--no-color", action="store_true", help="disable SGR color")
    parser.add_argument("--ascii", action="store_true", help="use 1-column ASCII marks")
    parser.add_argument("--accessible", action="store_true", help="disable live redraws")
    parser.add_argument("--no-input", action="store_true", help="never prompt for input")
