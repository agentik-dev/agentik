"""The PreToolUse hook's deadline: its figure, the denial at it, and the two processes' start (row
s2-hook-timeout-fail-closed). The runner (`lib/agentik-session`) calls `main` before the CLI is
imported, so this module imports little, and the guard's own start is inside the deadline."""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

from . import guardproc

EVENTS = ("PreToolUse", "pre-tool-use")         # the event, as `hooks.HANDLERS` spells it
HOOK_T0 = "AGENTIK_SESSION_HOOK_T0"     # the shim's start, in ns: read here and nowhere else
_T0 = re.compile(r"[0-9]{19}")
UNREAD_WALL = 5             # the wall where its declaration cannot be read
WALL_MAX = 86400            # a declared timeout past a day is no figure to wait by
MARGIN = 0.5                # the hook's own deadline is this far inside its wall
CUT_DEADLINE = 124          # the row's exit for a hook cut at its own deadline
CUT_DENIED = 2              # what that hook exits with, its call denied
CUT_TERM = 143              # SIGTERM: the row's exit and the hook's
_TOKEN = re.compile(r"[^A-Za-z0-9_.:-]")        # hooks._TOKEN's
DENIED = {
    guardproc.DEADLINE: "agentik-session: {tool} denied: the PreToolUse hook reached its deadline "
                        "({limit:g} s, the host's timeout less {margin:g} s) before its guards "
                        "finished, and fails closed. Retry once; if it repeats, report this line.",
    guardproc.DIED: "agentik-session: {tool} denied: the PreToolUse hook's guards ended with no "
                    "whole answer, and the call fails closed. Retry once; if it repeats, report "
                    "this line."}
END: list = []              # the deadline of the hook this process runs, a time.monotonic() value


def declared_wall(path=Path(__file__).resolve().parents[2] / "hooks" / "hooks.json"):
    """R2: the `timeout`, in seconds, this plugin's own hooks.json declares for PreToolUse, the
    least where it names several; UNREAD_WALL where the file or any of its figures cannot be read.
    No variable and no setting is asked (R4). Never raises."""
    try:
        with open(path, encoding="utf-8") as f:
            walls = [h["timeout"] for group in json.load(f)["hooks"]["PreToolUse"]
                     for h in group["hooks"]]
        if all(type(w) in (int, float) and 0 < w <= WALL_MAX for w in walls):
            return min(walls)
    except Exception:       # noqa: BLE001 - absent, malformed or too deep: the figure below
        pass
    return UNREAD_WALL


def take_t0(env) -> str | None:
    """The shim's start, out of the environment, so that nothing a hook spawns inherits it and
    no nested `hook` call writes a row from it. Never raises."""
    try:
        return env.pop(HOOK_T0, None)
    except Exception:       # noqa: BLE001 - a measure never fails a hook
        return None


def measured(t0) -> bool:
    """A start `harness.record_hook` takes: the shim's 19 digits."""
    return isinstance(t0, str) and _T0.fullmatch(t0) is not None


def left(limit, t0) -> float:
    """Seconds from now to a deadline of `limit`, above zero: from the shim's start where that is
    valid (R8), and a start ahead of the clock adds nothing (R4)."""
    if measured(t0):
        limit -= max(time.time_ns() - int(t0), 0) / 1e9
    return max(limit, 0.001)


def run(guard, t0, limit, event="PreToolUse", began=None) -> int:
    """The hook's exit: `guard` run in a process of its own, denied at `limit` seconds from the
    shim's start, or with no valid one from `began`, the runner's first line, or from now."""
    END[:] = [began + limit if began is not None and not measured(t0)
              else time.monotonic() + left(limit, t0)]

    def denied(note, why):
        """(stdout, stderr, exit): the denial as Claude Code reads it on each channel (R9)."""
        tool = note.get("tool")
        tool = (_TOKEN.sub("", tool)[:64] or "?") if tool and isinstance(tool, str) else "unknown tool"
        reason = DENIED[why].format(tool=tool, limit=limit, margin=MARGIN)
        return json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": reason}}) + "\n", reason + "\n", CUT_DENIED

    def row(code, note, cut):
        try:
            from . import harness
        except Exception:  # The host already has its answer. A missing logger cannot change it.
            return
        harness.ROW.clear()
        harness.ROW.update({k: note[k] for k in ("sid", "agent") if k in note})
        harness.record_hook(t0, event, CUT_DEADLINE if code == guardproc.DEADLINE else code,
                            os.environ, flush=not cut)

    def warm():
        from . import harness       # noqa: F401 - the row's module, read while the guard runs

    return guardproc.run(guard, END[0], denied, row, CUT_TERM if measured(t0) else None,
                         warm if measured(t0) else None)


def unavailable():
    """The guard process could not import its handler. Answer without reading stdin."""
    reason = "agentik-session: call denied because the PreToolUse handler could not load."
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny",
        "permissionDecisionReason": reason}}))
    print(reason, file=sys.stderr)
    return CUT_DENIED


def _cli():
    try:
        from .cli import main as program
    except Exception:
        return unavailable()
    return program()


def main(began=None, cli=_cli) -> None:
    """The runner's entry, before the CLI is imported: a PreToolUse hook is run here, its guard
    held, and the process ends; any other command line returns to the runner."""
    if sys.argv[1:2] != ["hook"] or "--help" in sys.argv or "-h" in sys.argv:
        return
    event = next((word for word in sys.argv[2:] if word in EVENTS), None)
    if event is None:
        return
    code = run(cli, take_t0(os.environ), declared_wall() - MARGIN, event, began)
    os._exit(code & 255)        # everything is written: no teardown
