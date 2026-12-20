"""`agentik session codex-statusline`: the band in Codex's own footer (row s2-codex-respawn
K7 c), as a status line provider, the form Codex 0.178.0 and later take: a stdio MCP server
whose tool advertises a `statusline` entrypoint, and whose resource Codex reads with the
displayed thread's snapshot in `params._meta["com.openai/codex-statusline-state"]`, answered
with one JSON UI tree. The suite writes no Codex configuration: the person adds the server
to `~/.codex/config.toml` and picks it in `/statusline` (the README gives the lines).

The footer shows the project (the folder's repository name), the model, the context's use
and Codex's 5-hour and weekly use with the weekly reset, from the snapshot; a use the
snapshot lacks reads `unknown`, never 0.
"""

from __future__ import annotations

import json
import sys
import time

from . import codex_record

URI = "ui://agentik-session/band"
STATE_KEY = "com.openai/codex-statusline-state"
TOOL = {
    "name": "band",
    "title": "agentik band",
    "description": "The project, model, context and 5-hour and weekly use in the Codex footer.",
    "inputSchema": {"type": "object", "properties": {}},
    "_meta": {"openai/ui": {"entrypoints": [{"type": "statusline", "resourceUri": URI}]}},
}


def _limits(state: dict) -> dict:
    """The snapshot's rate limits in the record's shape (`primary`, `secondary`)."""
    acct = state.get("account") if isinstance(state.get("account"), dict) else {}
    snaps = acct.get("rate_limits") if isinstance(acct.get("rate_limits"), list) else []
    for s in snaps:
        if isinstance(s, dict):
            return {"primary": s.get("primary_limit"), "secondary": s.get("secondary_limit")}
    return {}


def text(state, now: float | None = None) -> str:
    """The footer's words for one snapshot."""
    state = state if isinstance(state, dict) else {}
    th = state.get("thread") if isinstance(state.get("thread"), dict) else {}
    ws = th.get("workspace") if isinstance(th.get("workspace"), dict) else {}
    model = th.get("model") if isinstance(th.get("model"), dict) else {}
    usage = th.get("usage") if isinstance(th.get("usage"), dict) else {}
    ctx = usage.get("context") if isinstance(usage.get("context"), dict) else {}
    band = codex_record.band(ws.get("cwd") or ".", model.get("display_name") or model.get("id"),
                             _limits(state), now)
    pct = ctx.get("used_percentage")
    used = (f"{pct:.0f}%" if isinstance(pct, (int, float)) and not isinstance(pct, bool)
            else "unknown")
    head, _, rest = band[len("band: "):].partition(" · 5h ")
    return f"{head} · ctx {used} · 5h {rest}"


def render(state, now: float | None = None) -> dict:
    return {"type": "row", "props": {"gap": 1, "rowGap": 0, "wrap": "wrap"},
            "children": [{"type": "text", "props": {"color": "status-model"},
                          "children": [text(state, now)]}]}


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
