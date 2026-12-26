"""`agentik session codex-statusline`: the band in Codex's own footer (row s2-codex-respawn
K7 c), as a status line provider, the form Codex 0.178.0 and later take: a stdio MCP server
whose tool advertises a `statusline` entrypoint, and whose resource Codex reads with the
displayed thread's snapshot in `params._meta["com.openai/codex-statusline-state"]`, answered
with one JSON UI tree. The suite writes no Codex configuration: the person adds the server
to `~/.codex/config.toml` and picks it in `/statusline` (the README gives the lines).

The footer shows the project (the folder's repository name), the model, the context's use
and weekly consumption. A five-hour field appears only with a measured allowance.
The supervisor can supply an advisory restart countdown for this exact thread.
"""

from __future__ import annotations

import json
import os
from decimal import Decimal, ROUND_HALF_UP
import sys
import time

from . import codex_countdown, codex_record, resolver

URI = "ui://agentik-session/band"
STATE_KEY = "com.openai/codex-statusline-state"
TOOL = {
    "name": "band",
    "title": "agentik band",
    "description": "The project, model, context and 5-hour and weekly use in the Codex footer.",
    "inputSchema": {"type": "object", "properties": {}},
    "_meta": {"openai/ui": {"entrypoints": [{"type": "statusline", "resourceUri": URI}]}},
}


def _obj(value):
    return value if isinstance(value, dict) else {}


def _number(value):
    return type(value) in (int, float) and 0 <= value <= sys.maxsize


def _round(value):
    return int(Decimal(str(value)).to_integral_value(rounding=ROUND_HALF_UP))


def _windows(state):
    limits = _obj(state.get("account")).get("rate_limits")
    if not isinstance(limits, list):
        return {}
    # An older snapshot can lack the limit ID. Never borrow a named, unrelated quota.
    legacy = {}
    for limit in limits:
        if not isinstance(limit, dict):
            continue
        if limit.get("limit_id") == "codex":
            break
        if limit.get("limit_id") is None and not legacy:
            legacy = limit
    else:
        limit = legacy
    return codex_record.windows({"primary": limit.get("primary_limit"),
                                 "secondary": limit.get("secondary_limit")})


def _quota(window, now, weekly):
    label = "7d" if weekly else "5h"
    if window.get("unlimited") is True:
        return f"{label} unlimited", None
    value = window.get("used_percent")
    if not _number(value):
        return f"{label} unknown", None
    used = _round(value)
    word = f"{label} {used}% used"
    when = window.get("resets_at")
    if when is not None:
        at = codex_record.reset_time(when)
        if at is None:
            word += " (resets unknown)"
        elif when > now:
            word += " (resets " + at.strftime("%a %H:%M" if weekly else "%H:%M") + ")"
    color = "green" if used <= 80 else "yellow" if used < 95 else "red"
    return word, color if weekly else None


def _k(tokens):
    return f"{_round(Decimal(tokens) / 100) / 10:.1f}K"


def _context(context, cwd):
    from . import cli, codex_chain

    used, window = context.get("used_tokens"), context.get("context_window_size")
    counts = ""
    if (type(used) is int and 0 <= used <= sys.maxsize
            and type(window) is int and 0 < window <= sys.maxsize):
        pct = Decimal(used) * 100 / window
        counts = f" ({_k(used)}/{_k(window)})"
    else:
        value = context.get("used_percentage")
        if not _number(value):
            return "ctx unknown", None
        pct = Decimal(str(value))
    word = f"ctx {_round(pct)}%"
    if pct >= Decimal(str(codex_chain.EXIT_SHARE)) * 100:
        return word + " EXIT" + counts, "red"
    try:
        session = cli._codex_session(cwd, dict(os.environ)) if cwd and os.path.isabs(cwd) else {}
    except (OSError, ValueError, resolver.ResolveError):
        session = {}
    if pct >= Decimal(str(session.get("checkpoint_at") or 0.8)) * 100:
        return word + " CHECKPOINT" + counts, "yellow"
    return word + counts, None


def render(state, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    state = _obj(state)
    th = _obj(state.get("thread"))
    cwd = _obj(th.get("workspace")).get("cwd")
    if not isinstance(cwd, str) or not cwd or "\0" in cwd:
        cwd = None
    model = _obj(th.get("model"))
    name = model.get("display_name") or model.get("id")
    fields = [("ak-cod", None)]
    if _obj(th.get("agent")).get("state") in (None, "ready"):
        notice = codex_countdown.current(os.environ, th.get("id"), cwd, now)
        if notice:
            fields.append(notice)
    if cwd and os.path.isabs(cwd):
        from . import line_inbox
        inbox = line_inbox.summary(os.environ, cwd, th.get("id"), compact=True)
        if inbox:
            fields.append((inbox, "yellow"))
    fields.append(_context(_obj(_obj(th.get("usage")).get("context")), cwd))
    windows = _windows(state)
    five = windows.get(codex_record.FIVE_HOURS, {})
    if five.get("unlimited") is not True and _number(five.get("used_percent")):
        fields.append(_quota(five, now, False))
    fields.append(_quota(windows.get(codex_record.WEEK, {}), now, True))
    fields.append((codex_record.project(cwd) if cwd else "project unknown", None))
    fields.append((codex_record.clean(name) if isinstance(name, str) and name else "model unknown",
                   None))
    return {"type": "row", "props": {"gap": 1, "rowGap": 0, "wrap": "wrap"},
            "children": [{"type": "text", "props": {"color": color or "primary"},
                          "children": [word]} for word, color in fields]}


def text(state, now: float | None = None) -> str:
    """The plain text of the same structured snapshot."""
    return " · ".join(field["children"][0] for field in render(state, now)["children"])


def respond(method: str, params: dict):
    if method == "initialize":
        return {"protocolVersion": "2025-06-18",
                "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": "agentik-session-band", "version": "1"}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [TOOL]}
    if method == "tools/call":
        if params.get("name") != TOOL["name"]:
            raise ValueError("unknown tool")
        return {"content": [{"type": "text", "text": f"The band's resource is {URI}."}]}
    if method == "resources/list":
        return {"resources": [{"name": "band", "uri": URI, "mimeType": "application/json"}]}
    if method == "resources/templates/list":
        return {"resourceTemplates": []}
    if method == "resources/read":
        if params.get("uri") != URI:
            raise ValueError("unknown resource")
        meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
        return {"contents": [{"uri": URI, "mimeType": "application/json",
                              "text": json.dumps(render(meta.get(STATE_KEY) or {}, time.time()),
                                                 ensure_ascii=False)}]}
    raise KeyError(method)


def serve(inp=None, out=None) -> int:
    """Newline-delimited JSON-RPC over stdio until stdin closes."""
    inp = inp or sys.stdin.buffer
    out = out or sys.stdout
    for line in inp:
        reply = {"jsonrpc": "2.0", "id": None}
        try:
            req = json.loads(line)
            if not isinstance(req, dict) or not isinstance(req.get("method"), str):
                reply["error"] = {"code": -32600, "message": "Invalid request"}
            elif "id" not in req:
                continue
            else:
                reply["id"] = req["id"]
                p = req.get("params")
                reply["result"] = respond(req["method"], p if isinstance(p, dict) else {})
        except ValueError as e:
            reply["error"] = ({"code": -32700, "message": "Parse error"}
                              if isinstance(e, json.JSONDecodeError)
                              else {"code": -32602, "message": "Invalid parameters"})
        except KeyError:
            reply["error"] = {"code": -32601, "message": "Method not found"}
        except (TypeError, AttributeError):
            reply["error"] = {"code": -32602, "message": "Invalid parameters"}
        except RecursionError:              # review 2, F1: nesting past the decoder's depth
            reply["error"] = ({"code": -32700, "message": "Parse error"} if reply["id"] is None
                              else {"code": -32603, "message": "Internal error"})
        except Exception:                   # any other bad line: answer it, serve the next
            reply["error"] = {"code": -32603, "message": "Internal error"}
        try:
            text = json.dumps(reply)
        except Exception:
            text = json.dumps({"jsonrpc": "2.0", "id": None,
                               "error": {"code": -32603, "message": "Internal error"}})
        print(text, file=out, flush=True)
    return 0
