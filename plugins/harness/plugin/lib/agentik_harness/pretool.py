"""The PreToolUse hook's deadline on agy and Auggie: the denial at it, at an exception the guards
raise and at a payload they cannot read, in each host's form, and the two processes' start (row s2-hook-timeout-fail-closed). The runner (`lib/agentik-harness`) calls
`main` before the CLI is imported, so the guard's own start is inside the deadline."""

import json
import os
import re
import sys
import time

from . import drivers, guardproc

MARGIN = 0.5  # the hook's own deadline is this far inside the host's timeout
_TOOL_RE = re.compile(r"[^A-Za-z0-9_.:-]+")
RAISED = "raised"  # why a call is denied, beside guardproc's two
UNREAD = "unread"
WHY = {
    guardproc.DEADLINE: (
        "agentik-harness: %(tool)s denied: the PreToolUse hook reached its deadline (%(limit)g s, "
        "the host's timeout less %(margin)g s) before its guards finished, and fails closed. Retry "
        "once; if it repeats, report this line."
    ),
    guardproc.DIED: (
        "agentik-harness: %(tool)s denied: the PreToolUse hook's guards ended with no whole "
        "answer, and the call fails closed. Retry once; if it repeats, report this line."
    ),
    RAISED: (
        "agentik-harness: %(tool)s denied: the PreToolUse hook's guards raised an exception "
        "(%(error)s), and the call fails closed. Retry once; if it repeats, report this line."
    ),
    UNREAD: (
        "agentik-harness: %(tool)s denied: the PreToolUse hook's payload %(what)s, so its guards "
        "cannot judge the call, which fails closed. Retry once; if it repeats, report this line."
    ),
}


def auggie_deny(why):
    """Auggie's denial of a `PreToolUse` call, `why` its reason."""
    return {
        "continue": False,
        "stopReason": why,
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": why,
        },
    }


def resolve_host(event, payload, env, host):
    """`host`, or for `auto` the one the payload's fields or the driver contract name, else agy."""
    if host != "auto":
        return host
    if event in drivers.AUGGIE_PROMPT_EVENTS or (
        isinstance(payload, dict)
        and ("tool_input" in payload or "hook_event_name" in payload)
        and "conversationId" not in payload
    ):
        return "auggie"
    try:
        inferred = drivers.read_contract(env).driver
    except drivers.ContractError:
        inferred = None
    return inferred if inferred in ("agy", "auggie") else "agy"


def call_of(payload, env, host):
    """Whose call this is and how its host reads a denial: `tool`, None where none is named, `host`."""
    tool = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    name = payload.get("tool_name") or tool.get("name")
    return {
        "tool": name[:200] if isinstance(name, str) else None,
        "host": resolve_host("PreToolUse", payload, env, host),
    }


def note_call(payload, env, host):
    """Tell the process that holds the deadline what `call_of` says of this call."""
    guardproc.tell(call_of(payload, env, host))


def denial(why, call, **words):
    """(stdout, stderr, exit) of the denial of `call`, as `call_of` gives it, in its host's form."""
    name = _TOOL_RE.sub("", str(call.get("tool") or ""))[:64] or "unknown tool"
    text = WHY[why] % dict(words, tool=name)
    if call["host"] == "auggie":
        return json.dumps(auggie_deny(text)) + "\n", text + "\n", 2
    # agy reads the JSON only on exit 0: "non-zero hook exits fail open in Antigravity" (README)
    return json.dumps({"decision": "deny", "reason": text}) + "\n", text + "\n", 0


def run(guard, env, host, began=None):
    """The hook's exit: `guard` run in a process of its own, denied half a second inside the
    host's timeout, counted from `began`, the runner's first line, or from now."""
    limit = max(drivers.PRE_TOOL_TIMEOUT_SEC - MARGIN, 0.001)
    end = (time.monotonic() if began is None else began) + limit

    def denied(note, why):
        call = note if note.get("host") else call_of({}, env, host)
        return denial(why, call, limit=limit, margin=MARGIN)

    return guardproc.run(guard, end, denied)


def _named_host(words):
    """The host the command line names, as `cli`'s parser reads it, else `auto`."""
    named = {}
    for at, word in enumerate(words):
        flag, eq, value = word.partition("=")
        if flag in ("--host", "--driver"):
            named[flag] = value if eq else (words[at + 1:at + 2] or ["auto"])[0]
    return named.get("--driver") or named.get("--host") or "auto"


def _cli():
    from .cli import main as program
    return program()


def main(began=None, cli=_cli):
    """The runner's entry, before the CLI is imported: a PreToolUse hook is run here, its guard
    held, and the process ends; any other command line returns to the runner."""
    if sys.argv[1:2] != ["hook"] or "PreToolUse" not in sys.argv[2:]:
        return
    code = run(cli, os.environ, _named_host(sys.argv[2:]), began)
    os._exit(code & 255)  # everything is written: no teardown
