"""Command output and interactive stream selection."""

import os

from agentik_term import term


def term_of(args, out, err) -> term.Term:
    """Return the active Term, honoring injected streams and flags."""
    existing = getattr(args, "_term", None)
    if existing is not None:
        return existing
    flags = getattr(args, "_flags", None) or {}
    return term.Term(
        no_color=bool(flags.get("no_color")),
        env=os.environ,
        out=out,
        err=err,
        plain=bool(flags.get("plain")),
        force_color=bool(flags.get("force_color")),
        ascii_mode=bool(flags.get("ascii_mode")),
        accessible=bool(flags.get("accessible")),
    )


def is_tty(stream) -> bool:
    try:
        return bool(stream.isatty())
    except (AttributeError, ValueError, OSError):
        return False
