"""Shared `agentik_term.term` construction and refusal helpers for `agentik_harness`."""

import os
import sys

from agentik_term import term

__all__ = ["make_term", "refuse", "term_from_args"]


def make_term(out=None, err=None, env=None, plain=False, json_mode=False,
              no_color=False, force_color=False, ascii_mode=False, accessible=False):
    """Build a `term.Term` from explicit flags and environment."""
    env_map = os.environ if env is None else env
    return term.Term(
        no_color=bool(no_color),
        quiet=bool(json_mode),
        env=env_map,
        out=sys.stdout if out is None else out,
        err=sys.stderr if err is None else err,
        plain=bool(plain),
        force_color=bool(force_color),
        ascii_mode=bool(ascii_mode),
        accessible=bool(accessible),
        accessible_env="AGENTIK_ACCESSIBLE",
    )


def term_from_args(args, out=None, err=None, env=None):
    """Build a `term.Term` from parsed `argparse` or mock `args` objects safely."""
    env_map = getattr(args, "_env", None) if env is None else env
    if env_map is None:
        env_map = os.environ
    flags = getattr(args, "_global_flags", None)
    if not isinstance(flags, dict):
        flags = {}
    plain = bool(getattr(args, "plain", flags.get("plain", False)))
    json_mode = bool(getattr(args, "json", flags.get("json_mode", False)))
    no_color = bool(getattr(args, "no_color", flags.get("no_color", False)))
    force_color = bool(getattr(args, "color", flags.get("force_color", False)))
    ascii_mode = bool(getattr(args, "ascii", flags.get("ascii_mode", False)))
    accessible = bool(getattr(args, "accessible", flags.get("accessible", False)))
    return make_term(
        out=out,
        err=err,
        env=env_map,
        plain=plain,
        json_mode=json_mode,
        no_color=no_color,
        force_color=force_color,
        ascii_mode=ascii_mode,
        accessible=accessible,
    )


def refuse(t, label, why, fix="", rows=(), state="refused", exit_code=2):
    """Render a copy-safe refusal card on `stderr` and return `exit_code`."""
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
