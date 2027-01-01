#!/usr/bin/env python3
"""Tests for agentroute.

Runs the real router as a subprocess against two stub backends (an "upstream" and a
"local" one) on loopback, so routing, header policy, the local-only adjustments,
streaming pass-through, pings, count_tokens, the ledger, and --check are all exercised
with no network, no key, and no model.

    tests/test-route.py
"""
from __future__ import annotations

import http.client
import http.server
import json
import os
import pathlib
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

from _timing import scaled  # noqa: E402
REPO = pathlib.Path(__file__).resolve().parent.parent
ROUTER = REPO / "plugin" / "lib" / "agentroute"
# the router runs under this suite's interpreter: the pin under make (a-s9)
PY = sys.executable

# Every router this suite starts with Popen is listed here and stopped in the finally around
# main(), so a check that raises mid-suite cannot leave one running, and a SIGTERM (which would
# skip a finally) is turned into SystemExit first. The `--serve` calls made with
# subprocess.run need no entry: run() kills its child on a timeout or an exception.
ROUTERS: list[subprocess.Popen] = []


def stop_routers() -> None:
    for proc in ROUTERS:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=scaled(5))
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

passed = failed = 0


def check(cond: bool, desc: str, detail: str = "") -> None:
    global passed, failed
    if cond:
        print(f"  PASS  {desc}")
        passed += 1
    else:
        print(f"  FAIL  {desc}\n     {detail}")
        failed += 1


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# --------------------------------------------------------------------------- the provider table
# The branch's tests declared entries in the retired form (`auth`, `headers`, `max_tokens`,
# `concurrency`, and AGENTROUTE_LOCAL_URL/_MODEL/_AUTH for the default). as_providers moves an
# environment of that form onto the provider table's (design/64 R2), in this one place, at each
# router's launch: each entry gets `kind: endpoint`; `max_tokens` becomes `max_output_tokens`
# with a `context_tokens` above it; `concurrency` becomes `max_concurrency`; an `auth` string
# goes into a variable that `credential_env` names, and each `headers` string into one that
# `headers_env` names; the three retired variables become the entry named `default`, which is
# the harness's local default. A value of a form no variable can hold is left as written, so
# the entry stays misdeclared. The harness's two effort defaults keep the values they had.
RETIRED = ("AGENTROUTE_LOCAL_URL", "AGENTROUTE_LOCAL_MODEL", "AGENTROUTE_LOCAL_AUTH",
           "AGENTROUTE_BACKENDS_FILE")


# R15: the user file is found by apilane.paths.account alone, and no variable of the production
# code moves it. A whole process is handed its roots by this wrapper: it puts the script's folder
# first on sys.path, replaces apilane.paths.account with one that returns roots around the given
# config.yaml, and runs the script as __main__. argv: config.yaml, the script, the script's args.
ROOTS_WRAPPER = "\n".join((
    "import os, runpy, sys",
    "cfg, script = sys.argv[1], sys.argv[2]",
    "sys.path.insert(0, os.path.dirname(script))",
    "from apilane import paths",
    "home = os.path.dirname(cfg)",
    "paths.account = lambda env=None: paths.Roots(home, cfg, os.path.join(home, 'state'), os.path.join(home, 'store'))",
    "sys.argv = sys.argv[2:]",
    "runpy.run_path(script, run_name='__main__')"))


def router_cmd(e: dict, *args) -> tuple:
    """(argv, env) for the router: under the roots wrapper where the test's own key
    T_ROOTS_CONFIG names a user file (the key is taken out before the launch)."""
    e = as_providers(e)
    cfg = e.pop("T_ROOTS_CONFIG", None)
    if cfg:
        return [PY, "-c", ROOTS_WRAPPER, cfg, str(ROUTER), *args], e
    return [PY, str(ROUTER), *args], e


def as_providers(e: dict) -> dict:
    e = dict(e)
    if e.get("T_PROVIDER_FORM"):          # a test that writes the new form itself
        return e
    url, model, auth = (e.pop(k, None) for k in RETIRED[:3])
    e.pop("AGENTROUTE_BACKENDS_FILE", None)
    try:
        found = json.loads(e.get("AGENTROUTE_BACKENDS") or "{}")
    except ValueError:
        return e                                    # an unreadable value stays as it is
    if not isinstance(found, dict):
        return e
    if "default" not in found and (url or model or "AGENTROUTE_BACKENDS" not in e):
        found["default"] = {"url": url or "http://127.0.0.1:9", "model": model or "made-up-one",
                            "auth": auth or ""}
    n = 0
    out = {}
    for name, b in found.items():
        if not isinstance(b, dict):
            out[name] = b
            continue
        b = dict(b)
        if "kind" in b or "credential_env" in b or "headers_env" in b:
            out[name] = b
            continue
        nb = {"kind": "endpoint"}
        nb["url"] = b.pop("url", None) or url or "http://127.0.0.1:9"
        nb["model"] = b.pop("model", None) or model or "made-up-one"
        if "max_tokens" in b:
            nb["max_output_tokens"] = b.pop("max_tokens")
            nb["context_tokens"] = 1000000000
        if "concurrency" in b:
            nb["max_concurrency"] = b.pop("concurrency")
        a = b.pop("auth", None)
        if isinstance(a, str) and a and "\0" not in a:
            n += 1
            e["T_PROVIDER_VAR_%d" % n] = a
            nb["credential_env"] = "T_PROVIDER_VAR_%d" % n
        elif a not in (None, ""):
            nb["auth"] = a
        h = b.pop("headers", None)
        if isinstance(h, dict) and all(isinstance(v, str) and v and "\0" not in v for v in h.values()):
            he = {}
            for hn, hv in h.items():
                n += 1
                e["T_PROVIDER_VAR_%d" % n] = hv
                he[hn] = "T_PROVIDER_VAR_%d" % n
            nb["headers_env"] = he
        elif h is not None:
            nb["headers"] = h
        nb.update(b)
        out[name] = nb
    e["AGENTROUTE_BACKENDS"] = json.dumps(out)
    e.setdefault("AGENTROUTE_LOCAL_DEFAULT_EFFORT", "low")
    e.setdefault("AGENTROUTE_LOCAL_MAX_EFFORT", "medium")
    return e


# --------------------------------------------------------------------------- stubs
SSE = (b'event: message_start\ndata: {"type":"message_start","message":{"id":"msg_1","type":"message","role":"assistant",'
       b'"model":"MODEL","content":[],"usage":{"input_tokens":100,"cache_read_input_tokens":50,"cache_creation_input_tokens":0,"output_tokens":0}}}\n\n'
       b'event: content_block_start\ndata: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":""}}\n\n'
       b'event: content_block_delta\ndata: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"OK"}}\n\n'
       b'event: content_block_stop\ndata: {"type":"content_block_stop","index":0}\n\n'
       b'event: message_delta\ndata: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":7}}\n\n'
       b'event: message_stop\ndata: {"type":"message_stop"}\n\n')


class Stub(http.server.BaseHTTPRequestHandler):
    """Records every request on the class; answers like an Anthropic-format backend."""
    protocol_version = "HTTP/1.1"
    seen: list = []
    name = "stub"
    models = ["stub:q8", "other:tag"]

    def log_message(self, *a):
        pass

    def _record(self, body):
        type(self).seen.append({"method": self.command, "path": self.path,
                                "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body})

    def do_HEAD(self):
        self._record(None)
        self.send_response(200); self.send_header("content-length", "0"); self.end_headers()

    def do_GET(self):
        self._record(None)
        if self.path.startswith("/api/version"):
            out = json.dumps({"version": "0.33.2"}).encode()
        elif self.path.startswith("/api/tags"):
            out = json.dumps({"models": [{"name": m} for m in type(self).models]}).encode()
        elif self.path.startswith("/v1/models"):
            out = json.dumps({"data": [{"id": m} for m in type(self).models]}).encode()
        else:
            out = b"{}"
        self.send_response(200); self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(out))); self.end_headers(); self.wfile.write(out)

    def do_POST(self):
        n = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(n)
        body = json.loads(raw) if raw else {}
        self._record(body)
        delay = float(body.get("stub_delay") or self.headers.get("x-stub-delay") or 0)
        if delay:
            time.sleep(delay)
        if body.get("model") == "err:model":
            out = json.dumps({"type": "error", "error": {"type": "invalid_request_error", "message": "nope"}}).encode()
            self.send_response(400); self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(out))); self.end_headers(); self.wfile.write(out); return
        if body.get("stream"):
            die_after = int(body.get("stub_die_after") or self.headers.get("x-stub-die-after") or 0)
            self.send_response(200); self.send_header("content-type", "text/event-stream")
            self.send_header("transfer-encoding", "chunked"); self.end_headers()
            for i, part in enumerate(SSE.replace(b"MODEL", body.get("model", "?").encode()).split(b"\n\n")):
                if not part:
                    continue
                if die_after and i >= die_after:      # simulate an OOM / model eviction
                    # a half-written chunk header, then a hard close: what a dying
                    # inference server actually leaves on the wire
                    try:
                        self.wfile.write(b"ff\r\n"); self.wfile.flush()
                        self.connection.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    try:
                        self.connection.close()
                    except OSError:
                        pass
                    self.close_connection = True
                    return
                chunk = part + b"\n\n"
                self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk)); self.wfile.flush()
            self.wfile.write(b"0\r\n\r\n"); self.wfile.flush(); return
        out = json.dumps({"id": "msg_1", "type": "message", "role": "assistant", "model": body.get("model"),
                          "content": [{"type": "text", "text": "OK"}], "stop_reason": "end_turn",
                          "usage": {"input_tokens": 100, "output_tokens": 7}}).encode()
        self.send_response(200); self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(out))); self.end_headers(); self.wfile.write(out)


class UpstreamStub(Stub):
    seen = []
    name = "upstream"


class LocalStub(Stub):
    seen = []
    name = "local"


class MlxStub(Stub):
    """A second local backend (non-Ollama shape: /v1/models only)."""
    seen = []
    name = "mlx"
    models = ["qwen-mlx-8bit"]

    def do_GET(self):
        self._record(None)
        if self.path.startswith("/api/"):
            self.send_response(404); self.send_header("content-length", "0"); self.end_headers(); return
        out = json.dumps({"data": [{"id": m} for m in type(self).models]}).encode()
        self.send_response(200); self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(out))); self.end_headers(); self.wfile.write(out)


def start(handler, port):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def request(port, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=scaled(30))
    h = {"content-type": "application/json"}
    h.update(headers or {})
    raw = json.dumps(body).encode() if body is not None else None
    c.request(method, path, body=raw, headers=h)
    r = c.getresponse()
    data = r.read()
    hdrs = {k.lower(): v for k, v in r.getheaders()}
    c.close()
    return r.status, hdrs, data


def wait_port(port, secs=scaled(scaled(5.0))) -> bool:
    end = time.time() + secs
    while time.time() < end:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                return True
        except OSError:
            time.sleep(0.05)
    return False


def main() -> int:
    up_port, loc_port, rt_port, mlx_port = free_port(), free_port(), free_port(), free_port()
    start(UpstreamStub, up_port)
    start(LocalStub, loc_port)
    start(MlxStub, mlx_port)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="agentroute-test-"))
    env = dict(os.environ,
               AGENTROUTE_LISTEN=f"127.0.0.1:{rt_port}",
               AGENTROUTE_UPSTREAM=f"http://127.0.0.1:{up_port}",
               AGENTROUTE_LOCAL_URL=f"http://127.0.0.1:{loc_port}",
               AGENTROUTE_LOCAL_MODEL="stub:q8",
               AGENTROUTE_LOCAL_AUTH="Bearer test-local-key",
               AGENTROUTE_BACKENDS=json.dumps({"mlx": {"url": f"http://127.0.0.1:{mlx_port}", "model": "qwen-mlx-8bit", "auth": "Bearer mlx-key"},
                                               "llama": {"url": f"http://127.0.0.1:{mlx_port}", "model": "qwen-mlx-8bit", "fold_system": True}}),
               AGENTROUTE_LOCAL_MAX_TOKENS="100",
               AGENTROUTE_PING_AFTER_S="0.5", AGENTROUTE_PING_EVERY_S="0.3",
               AGENTROUTE_STATE_DIR=str(tmp), AGENTROUTE_LOG=str(tmp / "requests.jsonl"),
               XDG_CONFIG_HOME=str(tmp / "config"))
    proc = subprocess.Popen([PY, str(ROUTER), "--serve"], env=as_providers(env), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    ROUTERS.append(proc)
    check(wait_port(rt_port), "router comes up on its loopback port")

    def ledger(min_rows: int | None = None, timeout: float = scaled(3.0)):
        """Rows so far. The server appends AFTER the last chunk reaches the client, so a
        read straight after a request can race the write; pass min_rows to wait for it."""
        p = tmp / "requests.jsonl"
        end = time.time() + timeout
        while True:
            rows = [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []
            if min_rows is None or len(rows) >= min_rows or time.time() > end:
                return rows
            time.sleep(0.02)

    # The server appends its ledger row AFTER the last byte reaches the client, so a read
    # straight after a response can return the PREVIOUS request's row. row_after() takes the
    # count from BEFORE the request; waiting for "the length I just read" is a no-op, and it
    # produced a load-dependent flake that reported the wrong backend.
    def row_after(n_before, timeout=scaled(5.0)):
        rows = ledger(min_rows=n_before + 1, timeout=timeout)
        assert len(rows) > n_before, f"no ledger row appeared within {timeout}s"
        return rows[-1]

    # Every request records how many rows existed before it was sent, so last_row() can wait
    # for a row that belongs to THAT request. Without this, a read straight after a response
    # returns the previous request's row whenever the machine is busy, which is why the suite
    # flaked only under `make test` and never in isolation.
    _send = globals()["request"]   # the local `def request` below shadows the name for the
    _pre = {"n": 0}                # whole function, so take the module-level one explicitly

    def request(*a, **kw):                     # noqa: F811 - deliberate local shadow
        _pre["n"] = len(ledger())
        return _send(*a, **kw)

    def last_row(timeout=scaled(5.0)):
        return row_after(_pre["n"], timeout=timeout)

    SECRET = "sk-an" "t-oat01-THISISASEATTOKEN-abcdefghijklmnop"  # split: the hygiene secret group
    base_body = {"model": "claude-opus-5", "max_tokens": 32000, "stream": False,
                 "system": [{"type": "text", "text": "sys", "cache_control": {"type": "ephemeral"}}],
                 "messages": [{"role": "user", "content": "hi"},
                              {"role": "system", "content": [{"type": "text", "text": "<total_tokens>999 tokens left</total_tokens>"}]}]}

    print("== upstream: verbatim pass-through keeps the seat ==")
    UpstreamStub.seen.clear()
    st, hd, data = request(rt_port, "POST", "/v1/messages?beta=true", base_body,
                           {"Authorization": f"Bearer {SECRET}", "anthropic-beta": "oauth-2025-04-20,claude-code-20250219",
                            "anthropic-version": "2023-06-01", "x-claude-code-session-id": "sess-1"})
    seen = UpstreamStub.seen[-1]
    check(st == 200 and json.loads(data)["content"][0]["text"] == "OK", "upstream response relayed", f"{st} {data[:80]!r}")
    check(seen["path"] == "/v1/messages?beta=true", "path and query forwarded", seen["path"])
    check(seen["headers"].get("authorization") == f"Bearer {SECRET}", "Authorization forwarded byte-for-byte")
    check(seen["headers"].get("anthropic-beta") == "oauth-2025-04-20,claude-code-20250219", "anthropic-beta forwarded verbatim")
    check(seen["body"] == base_body, "upstream body untouched (reminder kept, max_tokens kept, no effort injected)",
          json.dumps(seen["body"])[:200])
    rows = ledger(min_rows=1)
    check(rows and rows[-1]["route"] == "upstream" and rows[-1]["session_id"] == "sess-1", "ledger row: route=upstream with session id",
          json.dumps(rows[-1:])[:200])
    check(SECRET not in (tmp / "requests.jsonl").read_text() and rows[-1]["auth_prefix"] == f"Bearer {SECRET}"[:12],
          "ledger never holds the credential (12-char prefix only)")
    check(rows[-1].get("usage", {}).get("input_tokens") == 100, "usage parsed from a non-streaming upstream body", str(rows[-1].get("usage")))

    print("== local: routing by model name ==")
    for model, want in (("stub:q8", "stub:q8"), ("local/default", "stub:q8"), ("local/other:tag", "other:tag")):
        LocalStub.seen.clear()
        b = dict(base_body, model=model)
        st, hd, data = request(rt_port, "POST", "/v1/messages?beta=true", b, {"Authorization": f"Bearer {SECRET}", "x-api-key": "k"})
        seen = LocalStub.seen[-1] if LocalStub.seen else {"body": {}, "headers": {}}
        check(st == 200 and seen["body"].get("model") == want, f"{model} -> local backend as {want}", f"{st} got {seen['body'].get('model')}")
    check("authorization" not in seen["headers"] and seen["headers"].get("x-api-key") == "Bearer test-local-key",
          "seat credential NOT forwarded to the local provider; its credential_env key arrives as x-api-key instead",
          str(seen["headers"].get("authorization")))
    check(seen["headers"].get("x-api-key") != "k", "the session's x-api-key is stripped on local routes")

    print("== local: an UNDECLARED backend name is an error, not the default ==")
    LocalStub.seen.clear(); MlxStub.seen.clear()
    st, hd, data = request(rt_port, "POST", "/v1/messages", dict(base_body, model="local/typo"))
    body_txt = data.decode("utf-8", "replace")
    check(st == 404 and not LocalStub.seen and not MlxStub.seen,
          "local/<undeclared> returns 404 and reaches NO backend (silently serving the default "
          "made a whole measurement run report the wrong model)", f"{st} local={len(LocalStub.seen)} mlx={len(MlxStub.seen)}")
    check("typo" in body_txt and "under providers" in body_txt and "default" in body_txt,
          "  the 404 names the bad backend, what IS declared, and how to add it", body_txt[:200])
    check(last_row()["route"] == "local-unknown-backend" and last_row()["status"] == 404,
          "  ledger records the rejection", json.dumps(last_row())[:160])

    print("== routing: Claude model ids that contain a colon stay upstream ==")
    for model in ("anthropic.claude-3-5-sonnet-20241022-v2:0", "claude-sonnet-4-5:beta"):
        UpstreamStub.seen.clear(); LocalStub.seen.clear()
        request(rt_port, "POST", "/v1/messages", dict(base_body, model=model), {"Authorization": f"Bearer {SECRET}"})
        check(len(UpstreamStub.seen) == 1 and not LocalStub.seen,
              f"{model} -> upstream (a colon does not make it local)",
              f"upstream={len(UpstreamStub.seen)} local={len(LocalStub.seen)}")

    print("== local headers: allow-list, so a NEW credential header cannot leak ==")
    LocalStub.seen.clear()
    request(rt_port, "POST", "/v1/messages", dict(base_body, model="stub:q8"),
            {"Authorization": f"Bearer {SECRET}", "x-api-key": "k", "Cookie": f"sessionKey={SECRET}",
             "x-gateway-token": "gw-secret", "anthropic-auth-token": "future-oat-token",
             "anthropic-beta": "oauth-2025-04-20", "x-claude-code-agent-id": "agent-9"})
    hdrs = LocalStub.seen[-1]["headers"]
    leaked = [k for k in ("cookie", "x-gateway-token", "anthropic-auth-token", "authorization") if k in hdrs]
    check(not leaked, "no unlisted header reaches the local backend (Cookie / custom / future auth)", f"leaked: {leaked}")
    check(hdrs.get("x-api-key") == "Bearer test-local-key" and hdrs.get("anthropic-beta") == "oauth-2025-04-20"
          and hdrs.get("x-claude-code-agent-id") == "agent-9",
          "  the provider's own key and the allow-listed headers still arrive", str(hdrs.get("x-api-key")))
    check(SECRET not in json.dumps(hdrs), "  the seat token appears nowhere in what the backend saw")
    check(seen["path"] == "/v1/messages", "local path normalised to /v1/messages (no ?beta)", seen["path"])
    check(not UpstreamStub.seen or all("stub:q8" not in json.dumps(s["body"]) for s in UpstreamStub.seen),
          "local requests never reach the upstream")

    print("== rig: multiple local backends by model name ==")
    for model, want_backend, want_model, want_auth in (
            ("local/mlx", MlxStub, "qwen-mlx-8bit", "Bearer mlx-key"),
            ("local/mlx/other-8bit", MlxStub, "other-8bit", "Bearer mlx-key"),
            ("local/llama", MlxStub, "qwen-mlx-8bit", None),
            ("local/default", LocalStub, "stub:q8", "Bearer test-local-key"),
            ("local/stub:q8", LocalStub, "stub:q8", "Bearer test-local-key")):
        LocalStub.seen.clear(); MlxStub.seen.clear()
        st, hd, data = request(rt_port, "POST", "/v1/messages", dict(base_body, model=model), {"Authorization": f"Bearer {SECRET}"})
        got = want_backend.seen[-1] if want_backend.seen else {"body": {}, "headers": {}}
        other = LocalStub if want_backend is MlxStub else MlxStub
        check(st == 200 and got["body"].get("model") == want_model and not other.seen,
              f"{model} -> {want_backend.name} as {want_model}", f"{st} {got['body'].get('model')} other_seen={len(other.seen)}")
        check(got["headers"].get("x-api-key") == want_auth and "authorization" not in got["headers"],
              f"  key for {model} = {want_auth}, as x-api-key", str(got["headers"].get("x-api-key")))
        expected_backend = ("mlx" if model.startswith("local/mlx")
                            else "llama" if model == "local/llama" else "default")
        row = last_row()
        check(row.get("backend") == expected_backend,
              f"  ledger backend field for {model}", f"got {row.get('backend')!r}, want {expected_backend!r}")

    print("== fold_system: non-leading system messages folded for backends that need it ==")
    MlxStub.seen.clear()
    b = dict(base_body, model="local/llama")
    b["messages"] = [{"role": "user", "content": "hi"},
                     {"role": "system", "content": [{"type": "text", "text": "SessionStart hook additional context: x"}]},
                     {"role": "assistant", "content": [{"type": "text", "text": "ok"}]},
                     {"role": "user", "content": "more"},
                     {"role": "system", "content": [{"type": "text", "text": "<total_tokens>5 tokens left</total_tokens>"}]}]
    request(rt_port, "POST", "/v1/messages", b)
    got = MlxStub.seen[-1]["body"]
    check(all(m.get("role") != "system" for m in got["messages"]) and len(got["messages"]) == 3,
          "llama backend: every non-leading system message removed from messages", json.dumps(got["messages"])[:200])
    check(got["system"][-1] == {"type": "text", "text": "SessionStart hook additional context: x"} and len(got["system"]) == 2,
          "  hook context folded into the top-level system array; reminder stripped, not folded", json.dumps(got["system"])[:200])
    row = last_row()
    check(row.get("folded_system") == 1 and row.get("stripped_reminders") == 1, "  ledger: folded_system=1 stripped_reminders=1", json.dumps(row)[:200])
    LocalStub.seen.clear()
    b["model"] = "local/default"
    request(rt_port, "POST", "/v1/messages", b)
    got = LocalStub.seen[-1]["body"]
    check(sum(1 for m in got["messages"] if m.get("role") == "system") == 1 and "folded_system" not in last_row(),
          "default (Ollama) backend: non-leading system messages kept, only the reminder stripped", json.dumps(got["messages"])[:200])

    print("== local: the four adjustments ==")
    body = seen["body"]
    check(all(m.get("role") != "system" for m in body["messages"]), "<total_tokens> reminder system message stripped",
          json.dumps(body["messages"])[:200])
    check(body["system"] == base_body["system"], "top-level system array kept intact")
    check(body.get("output_config", {}).get("effort") == "low", "effort injected as low when absent", str(body.get("output_config")))
    check(body["max_tokens"] == 100, "max_tokens clamped to AGENTROUTE_LOCAL_MAX_TOKENS", str(body["max_tokens"]))
    for eff_in, eff_out in (("xhigh", "medium"), ("max", "medium"), ("medium", "medium"), ("low", "low")):
        LocalStub.seen.clear()
        b = dict(base_body, model="stub:q8", output_config={"effort": eff_in}, max_tokens=50)
        request(rt_port, "POST", "/v1/messages", b)
        got = LocalStub.seen[-1]["body"]
        check(got["output_config"]["effort"] == eff_out, f"effort {eff_in} -> {eff_out}", str(got["output_config"]))
    check(got["max_tokens"] == 50, "max_tokens below the clamp is left alone")
    # a real mid-conversation system message that is NOT the reminder must survive
    LocalStub.seen.clear()
    b = dict(base_body, model="stub:q8")
    b["messages"] = [{"role": "user", "content": "hi"}, {"role": "system", "content": "SessionStart hook additional context: x"}]
    request(rt_port, "POST", "/v1/messages", b)
    check(any(m.get("role") == "system" for m in LocalStub.seen[-1]["body"]["messages"]),
          "non-reminder system messages are kept")
    row = last_row()
    check(row["route"] == "local" and row["model_in"] == "stub:q8" and row["effort_out"] == "low" and row["stripped_reminders"] == 0,
          "ledger row carries model/effort/stripped fields", json.dumps(row)[:240])

    print("== local: count_tokens estimate ==")
    st, hd, data = request(rt_port, "POST", "/v1/messages/count_tokens?beta=true", dict(base_body, model="stub:q8"))
    check(st == 200 and isinstance(json.loads(data).get("input_tokens"), int) and json.loads(data)["input_tokens"] > 0,
          "count_tokens answered locally with an integer estimate", f"{st} {data[:80]!r}")
    check(last_row()["route"] == "local-count-estimate", "ledger row: local-count-estimate")

    print("== streaming pass-through ==")
    LocalStub.seen.clear()
    st, hd, data = request(rt_port, "POST", "/v1/messages", dict(base_body, model="stub:q8", stream=True),
                           {"x-claude-code-agent-id": "agent-7", "x-claude-code-parent-agent-id": "main-1"})
    check(st == 200 and hd.get("content-type", "").startswith("text/event-stream"), "SSE status and content-type relayed", f"{st} {hd}")
    check(data == SSE.replace(b"MODEL", b"stub:q8"), "SSE body relayed byte-exact", repr(data[:120]))
    row = last_row()
    check(row.get("usage") == {"input_tokens": 100, "output_tokens": 7, "cache_read_input_tokens": 50, "cache_creation_input_tokens": 0},
          "usage parsed from message_start + message_delta", str(row.get("usage")))
    check(row.get("agent_id") == "agent-7" and row.get("parent_agent_id") == "main-1", "agent ids recorded", json.dumps(row)[:200])
    # Timing-sensitive: under load (make test runs suites back to back) even a "fast"
    # response can cross PING_AFTER_S, and a ping then is correct behaviour, not a defect.
    fast_enough = (row.get("ttfb_s") or 0) < float(env["AGENTROUTE_PING_AFTER_S"])
    check(row.get("ttfb_s") is not None and (row.get("pinged") == 0 or not fast_enough),
          "fast response: ttfb recorded, and pings only if it actually crossed the ping threshold",
          str(row))

    print("== pings during a silent prefill ==")
    st, hd, data = request(rt_port, "POST", "/v1/messages", dict(base_body, model="stub:q8", stream=True, stub_delay=1.4))
    check(st == 200 and data.startswith(b"event: ping\n"), "router committed 200/SSE and sent ping events before the backend answered",
          repr(data[:80]))
    check(data.count(b"event: ping") >= 1 and data.endswith(SSE.replace(b"MODEL", b"stub:q8")[-40:]),
          "pings precede an otherwise intact stream", repr(data[-60:]))
    check(last_row().get("pinged", 0) >= 1, "ledger counts the pings", str(last_row().get("pinged")))

    print("== a backend that dies MID-STREAM terminates the response and is logged ==")
    st, hd, data = request(rt_port, "POST", "/v1/messages", dict(base_body, model="stub:q8", stream=True, stub_die_after=1))
    check(b"event: error" in data and b"mid-response" in data,
          "client gets an SSE error instead of a stream that never ends", repr(data[-200:]))
    row = last_row()
    check(row.get("truncated") is True and "mid-response" in (row.get("error") or ""),
          "  the ledger records the truncation (it used to record nothing at all)", json.dumps(row)[:200])

    print("== hostile bodies do not kill the request or the server ==")
    for label, b in (("tools is an int", dict(base_body, model="stub:q8", tools=5)),
                     ("messages is a string", dict(base_body, model="stub:q8", messages="hi")),
                     ("system is an int", dict(base_body, model="stub:q8", system=3))):
        try:
            st, hd, data = request(rt_port, "POST", "/v1/messages", b)
            ok = st in (200, 400, 500)
        except Exception as exc:
            ok = False; st = repr(exc)
        check(ok, f"{label}: answered rather than dropping the connection", str(st))
    st, _, _ = request(rt_port, "POST", "/v1/messages", dict(base_body, model="stub:q8"))
    check(st == 200, "  the server still serves after hostile bodies")

    print("== a chunked request body is refused, not silently dropped ==")
    c = http.client.HTTPConnection("127.0.0.1", rt_port, timeout=scaled(10))
    c.putrequest("POST", "/v1/messages"); c.putheader("content-type", "application/json")
    c.putheader("transfer-encoding", "chunked"); c.endheaders()
    payload = json.dumps({"model": "stub:q8", "messages": [{"role": "user", "content": "hi"}]}).encode()
    c.send(b"%x\r\n%s\r\n0\r\n\r\n" % (len(payload), payload))
    r = c.getresponse(); body = r.read(); c.close()
    check(r.status == 411 and b"Content-Length" in body,
          "chunked body -> 411 (it used to drop the prompt and relay upstream on the seat token)",
          f"{r.status} {body[:120]!r}")

    print("== HEAD and 204 are not framed as chunked ==")
    c = http.client.HTTPConnection("127.0.0.1", rt_port, timeout=scaled(10))
    c.request("HEAD", "/v1/messages", headers={"content-length": "0"})
    r = c.getresponse(); r.read(); te = r.getheader("transfer-encoding"); c.close()
    check(te is None, "HEAD carries no transfer-encoding", str(te))

    print("== malformed config is survivable ==")
    for label, extra in (("backend value is a string", {"AGENTROUTE_BACKENDS": '{"mlx": "http://127.0.0.1:9"}'}),
                         ("backend value is null", {"AGENTROUTE_BACKENDS": '{"mlx": null}'}),
                         ("max_tokens is not a number", {"AGENTROUTE_LOCAL_MAX_TOKENS": "lots"}),
                         ("ping interval is not a number", {"AGENTROUTE_PING_AFTER_S": "soon"})):
        r = subprocess.run([PY, str(ROUTER), "--check"], env=as_providers(dict(env, **extra)), capture_output=True, text=True)
        check("Traceback" not in r.stderr and r.returncode in (0, 1),
              f"{label}: --check reports instead of crashing at import", (r.stderr or r.stdout)[:200])
    r = subprocess.run([PY, str(ROUTER), "--serve"], env=as_providers(dict(env, AGENTROUTE_LISTEN="127.0.0.1")),
                       capture_output=True, text=True, timeout=scaled(10))
    check(r.returncode == 2 and "host:port" in r.stderr, "LISTEN without a port is refused clearly", r.stderr[:160])

    print("== backend error relayed ==")
    st, hd, data = request(rt_port, "POST", "/v1/messages", dict(base_body, model="err:model"))
    check(st == 400 and b"invalid_request_error" in data, "non-200 backend status and body relayed when not yet committed", f"{st} {data[:80]!r}")
    check(last_row()["status"] == 400 and "nope" in last_row().get("error", ""), "ledger row records the error")
    # committed (pinging) then error: the client gets an SSE error event, not a hang
    st, hd, data = request(rt_port, "POST", "/v1/messages", dict(base_body, model="err:model", stream=True, stub_delay=0.9))
    check(st == 200 and b"event: error" in data and b"backend 400" in data, "error after commit arrives as an SSE error event", repr(data[-160:]))

    print("== /api/hello answered locally ==")
    UpstreamStub.seen.clear()
    st, hd, data = request(rt_port, "HEAD", "/api/hello")
    check(st == 200 and not UpstreamStub.seen, "HEAD /api/hello -> 200 without touching the upstream", f"{st} {len(UpstreamStub.seen)}")

    print("== --check ==")
    r = subprocess.run([PY, str(ROUTER), "--check"], env=as_providers(env), capture_output=True, text=True)
    probes = [s["path"] for s in LocalStub.seen if s["method"] == "GET"]
    check(r.returncode == 0 and "provider default" in r.stdout and "provider mlx" in r.stdout
          and "qwen-mlx-8bit present on mlx" in r.stdout and "stub:q8 present on default" in r.stdout
          and "/v1/models" in probes and not any(x.startswith("/api/") for x in probes),
          "--check passes against healthy stubs and reads each provider's list at /v1/models alone (R5)",
          r.stdout + r.stderr + str(probes))
    r2 = subprocess.run([PY, str(ROUTER), "--check"], env=as_providers(dict(env, AGENTROUTE_LOCAL_MODEL="missing:model")), capture_output=True, text=True)
    check(r2.returncode == 1 and "missing on default: missing:model" in r2.stdout, "--check fails closed when the model is not served", r2.stdout)
    dead = json.dumps({"mlx": {"url": f"http://127.0.0.1:{free_port()}", "model": "x"}})
    r4 = subprocess.run([PY, str(ROUTER), "--check"], env=as_providers(dict(env, AGENTROUTE_BACKENDS=dead)), capture_output=True, text=True)
    check(r4.returncode == 0 and "! provider mlx" in r4.stdout and "optional provider" in r4.stdout,
          "--check only warns when a NON-default backend is down", r4.stdout)
    # R7: a backends file is not read; the user file's local_default is local/default
    bf = tmp / "backends.json"
    bf.write_text(json.dumps({"default": {"url": "http://127.0.0.1:9", "model": "made-up-other"}}))
    ucfg = tmp / "user" / "config.yaml"
    ucfg.parent.mkdir()
    ucfg.write_text(f"providers:\n  d:\n    kind: endpoint\n    url: http://127.0.0.1:{mlx_port}\n"
                    "    model: qwen-mlx-8bit\nlocal_default: d\n")
    env_file = {k: v for k, v in env.items() if not k.startswith(("AGENTROUTE_BACKENDS", "AGENTROUTE_LOCAL_"))}
    env_file.update(T_PROVIDER_FORM="1", T_ROOTS_CONFIG=str(ucfg), AGENTROUTE_BACKENDS_FILE=str(bf))
    argv5, env5 = router_cmd(env_file, "--check")
    r5 = subprocess.run(argv5, env=env5, capture_output=True, text=True)
    check(r5.returncode == 0 and "qwen-mlx-8bit present on d" in r5.stdout and "made-up-other" not in r5.stdout
          and "AGENTROUTE_BACKENDS_FILE is not read" in r5.stdout,
          "a backends file is not read: the user file's local_default is local/default (R7)", r5.stdout)

    print("== bind policy ==")
    r3 = subprocess.run([PY, str(ROUTER), "--serve"], env=as_providers(dict(env, AGENTROUTE_LISTEN=f"0.0.0.0:{free_port()}")),
                        capture_output=True, text=True, timeout=scaled(10))
    check(r3.returncode == 2 and "loopback" in r3.stderr, "refuses to bind a non-loopback address", r3.stderr)

    proc.terminate()
    try:
        proc.wait(timeout=scaled(5))
    except subprocess.TimeoutExpired:
        proc.kill()
    check(not (tmp / "agentroute.pid").exists(), "pidfile removed on SIGTERM")

    print("== the folders: the new one, else the old one while it alone exists, else the new ==")
    # agentik-r1 6.3 c17 (state) and c19 (config), read on startup; AGENTROUTE_STATE_DIR wins.
    probe = ("import runpy; g = runpy.run_path(%r, run_name='probe'); "
             "print(g['configure']().settings.state_dir); print('BACKENDS_FILE' in g)" % str(ROUTER))
    with tempfile.TemporaryDirectory() as fd:
        x = pathlib.Path(fd)
        base = {k: v for k, v in os.environ.items()
                if not k.startswith("AGENTROUTE_") and not k.startswith("XDG_")}
        base.update(XDG_STATE_HOME=str(x / "state"), XDG_CONFIG_HOME=str(x / "config"),
                    AGENTROUTE_BACKENDS="{}")   # no place is resolved under the harness (R15)

        def folders(extra=None) -> list[str]:
            out = subprocess.run([PY, "-c", probe], env=dict(base, **(extra or {})),
                                 capture_output=True, text=True, timeout=scaled(30)).stdout
            got = out.split()
            return [os.path.relpath(got[0], fd)] + got[1:] if got else []
        new = ["state/agentik-agents/route", "False"]
        old = ["state/agentroute", "False"]
        check(folders() == new, "neither folder: the new ones", str(folders()))
        (x / "state" / "agentroute").mkdir(parents=True)
        (x / "config" / "agentroute").mkdir(parents=True)
        check(folders() == old, "only the old folders: the old ones", str(folders()))
        (x / "state" / "agentik-agents" / "route").mkdir(parents=True)
        (x / "config" / "agentik" / "agents" / "route").mkdir(parents=True)
        check(folders() == new, "both: the new ones", str(folders()))
        check(folders({"AGENTROUTE_STATE_DIR": str(x / "pinned")})[0] == "pinned",
              "AGENTROUTE_STATE_DIR still wins")
        check(not (x / "pinned").exists(), "importing the router makes no folder")

    reach_checks()
    fix_checks()
    fix3_checks()
    provider_checks()
    fix4_checks()
    fix5_checks()
    fix9_checks()
    fix11_checks()
    fix12_checks()
    fix13_checks()
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


# --------------------------------------------------------------------------- reach
# Row s2-local-backend-reach: any server that speaks the Messages API form, wherever its url
# points (a path), with its limits, its turn, its model list and its headers declared per
# backend. Every name, model and value below is made up; every router gets its own state
# folder, its own stubs and its own ports.
AUTH_SECRET = "Bearer madeup-auth-value-q7"
HDR_SECRET = "madeup-header-value-q7"
GRACE = 1.0          # the time a wrong router gets to show an overlap; never the proof itself
REACH_SSE = (
    b'event: message_start\ndata: {"type":"message_start","message":{"id":"msg_r","type":"message","role":"assistant",'
    b'"model":"made-up-one","content":[],"stop_reason":"max_tokens","usage":{"input_tokens":3,"output_tokens":0}}}\n\n'
    b'event: content_block_start\ndata: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":""}}\n\n'
    b'event: content_block_delta\ndata: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"OK"}}\n\n'
    b'event: content_block_stop\ndata: {"type":"content_block_stop","index":0}\n\n'
    b'event: message_delta\ndata: {"type":"message_delta","delta":{"stop_reason":"tool_use"},"usage":{"output_tokens":2}}\n\n'
    b'event: message_stop\ndata: {"type":"message_stop"}\n\n')


class Hold:
    """Held requests: each stays inside its stub until the test releases it. An arrival
    records how many requests each stub held at that moment; that record is the proof."""

    def __init__(self):
        self.cond = threading.Condition()
        self.arrivals: list = []
        self.inside: dict = {}

    def arrive(self, stub: str, path: str) -> None:
        with self.cond:
            a = {"stub": stub, "path": path, "inside": dict(self.inside), "go": threading.Event()}
            self.inside[stub] = self.inside.get(stub, 0) + 1
            self.arrivals.append(a)
            self.cond.notify_all()
        a["go"].wait(scaled(60))
        with self.cond:                  # counted out before the answer is written
            self.inside[stub] -= 1
            self.cond.notify_all()

    def count(self, n: int, timeout: float) -> bool:
        with self.cond:
            return self.cond.wait_for(lambda: len(self.arrivals) >= n, timeout)

    def release(self, i: int) -> None:
        self.arrivals[i]["go"].set()

    def reset(self) -> None:
        with self.cond:
            for a in self.arrivals:
                a["go"].set()
            self.cond.wait_for(lambda: not any(self.inside.values()), 2)
            self.arrivals = []


HOLD = Hold()


def held_stub(name: str):
    class Held(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _answer(self):
            n = int(self.headers.get("content-length") or 0)
            if n:
                self.rfile.read(n)
            HOLD.arrive(name, self.path)
            out = json.dumps({"id": "msg_h", "type": "message", "role": "assistant", "model": "made-up-one",
                              "content": [{"type": "text", "text": "OK"}], "stop_reason": "end_turn",
                              "usage": {"input_tokens": 1, "output_tokens": 1}}).encode()
            self.send_response(200); self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(out))); self.end_headers(); self.wfile.write(out)

        do_POST = _answer
    return Held


def reach_stub(name: str, lists: dict | None = None):
    """Records each request (its raw header lines too); GET answers from `lists` by path,
    else 404; POST answers in the Messages API form, a stream when asked."""
    class Reach(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        seen: list = []

        def log_message(self, *a):
            pass

        def _rec(self, body):
            Reach.seen.append({"method": self.command, "path": self.path, "body": body,
                               "headers": {k.lower(): v for k, v in self.headers.items()},
                               "raw": [(k.lower(), v) for k, v in self.headers.items()]})

        def _send(self, status, out):
            self.send_response(status); self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(out))); self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(out)

        def do_HEAD(self):
            self._rec(None); self._send(200, b"")

        def do_GET(self):
            self._rec(None)
            hit = (lists or {}).get(self.path.split("?")[0])
            self._send(*(hit or (404, b'{"error":"not found"}')))

        def do_POST(self):
            n = int(self.headers.get("content-length") or 0)
            raw = self.rfile.read(n) if n else b""
            body = json.loads(raw) if raw else {}
            self._rec(body)
            if body.get("stream"):
                self.send_response(200); self.send_header("content-type", "text/event-stream")
                self.send_header("transfer-encoding", "chunked"); self.end_headers()
                self.wfile.write(b"%x\r\n%s\r\n0\r\n\r\n" % (len(REACH_SSE), REACH_SSE)); self.wfile.flush()
                return
            msg = {"id": "msg_r", "type": "message", "role": "assistant", "model": body.get("model"),
                   "content": [{"type": "text", "text": "OK"}], "usage": {"input_tokens": 3, "output_tokens": 2}}
            if body.get("stub_stop") != "none":
                msg["stop_reason"] = body.get("stub_stop") or "end_turn"
            self._send(200, json.dumps(msg).encode())
    Reach.name = name
    return Reach


def reach_env(backends: dict, **extra) -> dict:
    """A router's own environment: its port, state folder and backends; nothing inherited
    from AGENTROUTE_* and no backends file read."""
    state = pathlib.Path(tempfile.mkdtemp(prefix="agentroute-reach-"))
    e = {k: v for k, v in os.environ.items() if not k.startswith("AGENTROUTE_")}
    e.update(AGENTROUTE_LISTEN=f"127.0.0.1:{free_port()}", AGENTROUTE_LOCAL_MODEL="made-up-one",
             AGENTROUTE_BACKENDS=json.dumps(backends), AGENTROUTE_BACKENDS_FILE=str(state / "none.json"),
             AGENTROUTE_LOCAL_MAX_TOKENS="100", AGENTROUTE_LOCAL_CONCURRENCY="1", AGENTROUTE_PING_AFTER_S="0",
             AGENTROUTE_STATE_DIR=str(state), AGENTROUTE_LOG=str(state / "requests.jsonl"))
    e.update(extra)
    return e


def reach_serve(e: dict):
    argv, env = router_cmd(e, "--serve")
    proc = subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    ROUTERS.append(proc)
    port = int(e["AGENTROUTE_LISTEN"].rsplit(":", 1)[1])
    check(wait_port(port), f"a router comes up on its own port ({len(ROUTERS)})")
    return proc, port


def reach_stop(proc) -> str:
    proc.terminate()
    try:
        out, err = proc.communicate(timeout=scaled(10))
    except subprocess.TimeoutExpired:
        proc.kill()
        out, err = proc.communicate()
    return (out or b"").decode("utf-8", "replace") + (err or b"").decode("utf-8", "replace")


def reach_rows(e: dict, n: int | None = None, timeout: float = scaled(5.0)) -> list:
    p = pathlib.Path(e["AGENTROUTE_LOG"])
    end = time.time() + timeout
    while True:
        rows = [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []
        if n is None or len(rows) >= n or time.time() > end:
            return rows
        time.sleep(0.02)


def reach_post(port: int, model: str, path: str = "/v1/messages", headers=None, **extra):
    body = dict({"model": model, "max_tokens": 32000, "stream": False,
                 "messages": [{"role": "user", "content": "hi"}]}, **extra)
    return request(port, "POST", path, body, headers)


def reach_check(e: dict, as_json: bool = False):
    argv, env = router_cmd(e, "--check", *(["--json"] if as_json else []))
    return subprocess.run(argv, env=env, capture_output=True, text=True, timeout=scaled(60))


def plain_rows(stdout: str, words: str) -> list:
    """Each plain row whose text holds `words`, its wrapped lines joined into one."""
    rows: list = []
    for line in stdout.splitlines():
        if rows and line.startswith("     ") and line.strip():
            rows[-1] += " " + line.strip()
        else:
            rows.append(line.strip())
    return [r for r in rows if words in r]


def json_rows(r) -> list:
    try:
        return json.loads(r.stdout).get("rows", [])
    except ValueError:
        return []


def reach_checks() -> None:
    models_list = (200, json.dumps({"data": [{"id": "made-up-one"}, {"id": "made-up-three"}]}).encode())
    P = reach_stub("P", {"/v1/models": models_list})
    Q = reach_stub("Q")
    L = reach_stub("L", {"/v1/models": models_list, "/lists/one": models_list,
                         "/lists/two": (200, json.dumps({"models": [{"name": "made-up-two"}]}).encode()),
                         "/lists/text": (200, b"this is not json")})
    U = reach_stub("U")
    ports = {s: free_port() for s in ("P", "Q", "L", "U", "X", "Y", "UH")}
    for s, h in (("P", P), ("Q", Q), ("L", L), ("U", U), ("X", held_stub("X")), ("Y", held_stub("Y")),
                 ("UH", held_stub("U"))):
        start(h, ports[s])
    url = {s: f"http://127.0.0.1:{p}" for s, p in ports.items()}
    dead = f"http://127.0.0.1:{free_port()}"
    one = "made-up-one"

    print("== reach R1: a url keeps its path ==")
    e = reach_env({"pa": {"url": url["P"] + "/a/b", "model": one},
                   "ps": {"url": url["P"] + "/a/b/", "model": one},
                   "lim": {"url": url["P"], "model": one, "max_tokens": 64, "default_effort": "medium", "max_effort": "high"},
                   "plain": {"url": url["P"], "model": one},
                   "low": {"url": url["P"], "model": one, "default_effort": "high", "max_effort": "medium"},
                   "hd": {"url": url["P"], "model": one, "auth": AUTH_SECRET,
                          "headers": {"X-Made-Up-Key": HDR_SECRET, "Anthropic-Version": "2099-01-01"}},
                   "hdbad": {"url": url["P"], "model": one, "auth": AUTH_SECRET, "headers": {"Host": HDR_SECRET}},
                   "hddead": {"url": dead, "model": one, "auth": AUTH_SECRET, "headers": {"X-Made-Up-Key": HDR_SECRET}}},
                  AGENTROUTE_LOCAL_URL=url["P"], AGENTROUTE_UPSTREAM=url["U"])
    proc, port = reach_serve(e)
    for model, want in (("local/pa", "/a/b/v1/messages"), ("local/ps", "/a/b/v1/messages"),
                        ("local/default", "/v1/messages")):
        P.seen.clear()
        st, _, _ = reach_post(port, model)
        got = P.seen[-1]["path"] if P.seen else None
        check(st == 200 and got == want, f"{model} reaches POST {want}", f"{st} {got}")
    P.seen.clear()
    n0 = len(reach_rows(e))
    st, _, data = reach_post(port, "local/pa", "/v1/messages/count_tokens?beta=true")
    rows = reach_rows(e, n0 + 1)
    check(st == 200 and isinstance(json.loads(data).get("input_tokens"), int) and not P.seen
          and rows[-1]["route"] == "local-count-estimate",
          "  count_tokens on a backend with a path is still the router's own answer", f"{st} {data[:80]!r} {len(P.seen)}")

    print("== reach R1: the upstream's url keeps its path ==")
    eg = dict(e, AGENTROUTE_LISTEN=f"127.0.0.1:{free_port()}", AGENTROUTE_UPSTREAM=url["U"] + "/gw")
    proc_g, port_g = reach_serve(eg)
    hdrs = {"Authorization": "Bearer made-up-seat", "anthropic-beta": "made-up-beta", "anthropic-version": "2023-06-01"}
    seen = {}
    for name, p in (("gw", port_g), ("plain", port)):
        U.seen.clear()
        reach_post(p, "claude-made-up", "/v1/messages?beta=true", hdrs)
        request(p, "GET", "/v1/models", None, {"Authorization": "Bearer made-up-seat"})
        c = http.client.HTTPConnection("127.0.0.1", p, timeout=scaled(10))
        c.request("HEAD", "/v1/models", headers={"content-length": "0"}); c.getresponse().read(); c.close()
        seen[name] = [dict(s) for s in U.seen]
    paths = {k: [s["path"] for s in v] for k, v in seen.items()}
    check(paths["gw"] == ["/gw/v1/messages?beta=true", "/gw/v1/models", "/gw/v1/models"],
          "upstream url /gw: POST with its query, GET and HEAD all keep the prefix", str(paths["gw"]))
    check(paths["plain"] == ["/v1/messages?beta=true", "/v1/models", "/v1/models"],
          "  an upstream url with no path gives the base's request lines", str(paths["plain"]))
    check(len(seen["gw"]) == 3 and len(seen["plain"]) == 3 and seen["gw"][0]["raw"] == seen["plain"][0]["raw"]
          and seen["gw"][0]["body"] == seen["plain"][0]["body"],
          "  the headers and body are the base's", f"{seen['gw'][:1]} {seen['plain'][:1]}"[:300])
    reach_stop(proc_g)

    print("== reach R2: limits per backend ==")
    for model, extra, want_mt, want_eff in (
            ("local/lim", {}, 64, "medium"),
            ("local/lim/made-up-two", {"output_config": {"effort": "max"}}, 64, "high"),
            ("local/plain", {}, 100, "low"),
            ("local/plain", {"output_config": {"effort": "xhigh"}}, 100, "medium"),
            ("local/low", {}, 100, "medium")):
        P.seen.clear()
        n0 = len(reach_rows(e))
        st, _, _ = reach_post(port, model, **extra)
        body = P.seen[-1]["body"] if P.seen else {}
        row = reach_rows(e, n0 + 1)[-1]
        check(st == 200 and body.get("max_tokens") == want_mt and body.get("output_config", {}).get("effort") == want_eff
              and row.get("max_tokens_out") == want_mt and row.get("effort_out") == want_eff,
              f"{model} {extra or ''}: max_tokens {want_mt}, effort {want_eff}, and the ledger says so",
              f"{st} {body.get('max_tokens')} {body.get('output_config')} {row.get('max_tokens_out')} {row.get('effort_out')}")

    print("== reach R6: declared headers ==")
    P.seen.clear()
    reach_post(port, "local/hd", headers={"anthropic-version": "2023-06-01"})
    got = P.seen[-1] if P.seen else {"headers": {}, "raw": []}
    av = [v for k, v in got["raw"] if k == "anthropic-version"]
    check(got["headers"].get("x-made-up-key") == HDR_SECRET and got["headers"].get("x-api-key") == AUTH_SECRET
          and "authorization" not in got["headers"],
          "the backend receives each declared header, and its key as x-api-key alone (R8)", str(sorted(got["headers"])))
    check(av == ["2099-01-01"], "  a declared header wins over a forwarded one of the same name", str(av))
    P.seen.clear()
    st_bad, _, bad_body = reach_post(port, "local/hdbad")
    st_dead, _, dead_body = reach_post(port, "local/hddead")
    check(st_bad == 400 and not P.seen and st_dead == 502, "  a refused header name is a 400; a dead server a 502",
          f"{st_bad} {st_dead} {len(P.seen)}")

    print("== reach R7: stop_reason in the ledger ==")
    for label, model, extra, want in (
            ("a stream: the last message_delta's", "local/plain", {"stream": True}, "tool_use"),
            ("a body: the body's", "local/plain", {"stub_stop": "stop_sequence"}, "stop_sequence"),
            ("an answer naming none: no key", "local/plain", {"stub_stop": "none"}, None),
            ("an upstream row: no key", "claude-made-up", {}, None)):
        n0 = len(reach_rows(e))
        reach_post(port, model, **extra)
        row = reach_rows(e, n0 + 1)[-1]
        check(row.get("stop_reason") == want and (want is not None or "stop_reason" not in row),
              f"{label}", json.dumps(row)[:200])

    print("== reach R8: a backend's own limits in --check ==")
    r, rj = reach_check(e), reach_check(e, True)
    lim_line = plain_rows(r.stdout, "limits on lim")
    jl = [x for x in json_rows(rj) if x.get("what") == "provider lim" and "limits on lim" in x.get("detail", "")]
    want_lim = ("limits on lim: context_tokens=1000000000; max_output_tokens=64; default_effort=medium; "
                "max_effort=high; max_concurrency=1 (none declared)")
    check(lim_line and want_lim in lim_line[0] and jl and jl[0]["detail"] == want_lim and jl[0]["state"] == "ok",
          "--check shows the limits of the backend that names them, plain and --json", r.stdout[-600:])
    pl = [x for x in json_rows(rj) if x.get("what") == "provider plain" and "limits on plain" in x.get("detail", "")]
    check(pl and "context_tokens=none declared" in pl[0]["detail"] and "(none declared)" in pl[0]["detail"],
          "  a provider that names no limit shows none declared (R6)", json.dumps(pl)[:300])
    out = reach_stop(proc)
    ledger_txt = pathlib.Path(e["AGENTROUTE_LOG"]).read_text()
    for where, txt in (("the ledger", ledger_txt), ("--check plain", r.stdout + r.stderr),
                       ("--check --json", rj.stdout + rj.stderr), ("the router's stdout and stderr", out),
                       ("the 400", bad_body.decode("utf-8", "replace")), ("the 502", dead_body.decode("utf-8", "replace"))):
        check(HDR_SECRET not in txt and AUTH_SECRET not in txt and "madeup-auth-value" not in txt,
              f"  no header value and no auth in {where}", txt[:200])

    print("== reach R3: a misdeclared entry is not served ==")
    count = "integer of 1 or more"
    efforts = "low, medium, high, xhigh, max"
    cases = [("max_output_tokens", "100", count), ("max_output_tokens", 0, count), ("max_output_tokens", -5, count),
             ("max_output_tokens", True, count), ("max_output_tokens", 2.5, count), ("max_output_tokens", None, count),
             ("max_output_tokens", 1000000000, "below context_tokens"), ("context_tokens", 5000, "named together"),
             ("max_concurrency", "2", count), ("max_concurrency", 0, count), ("max_concurrency", -1, count),
             ("max_concurrency", False, count), ("max_concurrency", 1.5, count),
             ("max_turns", 0, count), ("max_total_tokens", "lots", count),
             ("stream_idle_sec", 60, "300 to 1800"), ("fold_system", "yes", "true or false"),
             ("compat_proxy", 1, "true or false"), ("models", ["a"], "mapping of job type"),
             ("default_effort", "turbo", efforts), ("default_effort", 3, efforts),
             ("max_effort", "extreme", efforts), ("max_effort", True, efforts),
             ("models_url", "ftp://made-up.invalid/x", "http or https"), ("models_url", "not a url", "http or https"),
             ("models_url", 5, "http or https"), ("url", "ftp://made-up.invalid", "http or https"),
             ("kind", "server", "endpoint or anthropic"), ("max_tokens", 100, "not a key"),
             ("auth", "Bearer made-up", "credential_env"), ("headers", {"X-A": "b"}, "headers_env"),
             ("credential_env", 5, "name of an environment variable"),
             ("credential_env", "T_MADE_UP_UNSET", "T_MADE_UP_UNSET, which is not set"),
             ("headers_env", ["X-A"], "mapping"), ("headers_env", "X-A: b", "mapping"),
             ("headers_env", {"X-A": 5}, "name of an environment variable"),
             ("headers_env", {"X-A": "T_MADE_UP_UNSET"}, "T_MADE_UP_UNSET, which is not set"),
             ("headers_env", {"Host": "T_MADE_UP_SET"}, "not allowed"),
             ("headers_env", {"Content-Length": "T_MADE_UP_SET"}, "not allowed"),
             ("headers_env", {"Connection": "T_MADE_UP_SET"}, "not allowed"),
             ("headers_env", {"Transfer-Encoding": "T_MADE_UP_SET"}, "not allowed")]
    # review 1, B4 and N2 (brief 4, F4): a port outside 1 to 65535, whitespace or a control
    # character in a url, a float or a boolean under an integer key, stream_idle_sec out of range
    port_words, space_words = "port must be from 1 to 65535", "no whitespace and no control character"
    cases += [("url", "http://127.0.0.1:0", port_words), ("url", "http://127.0.0.1:65536", port_words),
              ("url", "http://bad host:9", space_words), ("url", "http://127.0.0.1:9/a b", space_words),
              ("url", "http://127.0.0.1:9/a\x01b", space_words), ("url", "http://127.0.0.1:9/a\tb", space_words),
              ("url", "http://bad\x7fhost:9", space_words),
              ("models_url", "http://127.0.0.1:0/v1/models", "http or https"),
              ("models_url", "http://127.0.0.1:9/a b", "http or https"),
              ("max_concurrency", 2.0, count), ("max_output_tokens", 2.0, count), ("context_tokens", 2.0, count),
              ("max_turns", 2.0, count), ("max_total_tokens", 2.0, count), ("max_turns", True, count),
              ("max_total_tokens", False, count),
              ("stream_idle_sec", 300.0, "300 to 1800"), ("stream_idle_sec", True, "300 to 1800"),
              ("stream_idle_sec", 299, "300 to 1800"), ("stream_idle_sec", 1801, "300 to 1800")]

    def entry(k, v):
        """An endpoint entry with one wrong value; max_output_tokens beside a context_tokens."""
        b = {"kind": "endpoint", "url": url["P"], "model": one}
        if k == "max_output_tokens":
            b["context_tokens"] = 1000000000
        b[k] = v
        return b
    names = [f"bad{i:02d}x" for i in range(len(cases))]
    bk = {"ok": {"url": url["P"], "model": one}}
    for n, (k, v, _) in zip(names, cases):
        bk[n] = entry(k, v)
    e = reach_env(bk, AGENTROUTE_LOCAL_URL=url["P"], AGENTROUTE_UPSTREAM=url["U"], T_MADE_UP_SET="made-up")
    proc, port = reach_serve(e)
    P.seen.clear()
    for n, (k, v, allowed) in zip(names, cases):
        n0 = len(reach_rows(e))
        st, _, data = reach_post(port, f"local/{n}")
        try:
            msg = json.loads(data)["error"]["message"]
        except (ValueError, KeyError, TypeError):
            msg = data.decode("utf-8", "replace")
        rows = reach_rows(e, n0 + 1, timeout=scaled(3))
        check(st == 400 and n in msg and k in msg and allowed in msg and len(rows) == n0 + 1
              and rows[-1].get("status") == 400 and rows[-1].get("backend") == n,
              f"{k}={v!r}: 400 naming the entry, the key and what is allowed; one ledger row", f"{st} {msg[:200]}")
    check(not P.seen, "  no misdeclared entry's request reached its server", str([s["path"] for s in P.seen]))
    st, _, _ = reach_post(port, "local/ok")
    check(st == 200 and len(P.seen) == 1, "  another backend in the same router answers 200", f"{st} {len(P.seen)}")
    r, rj = reach_check(e), reach_check(e, True)
    jr = {x.get("what"): x for x in json_rows(rj) if x.get("what", "").startswith("provider bad")}
    for n, (k, v, allowed) in zip(names, cases):
        line = plain_rows(r.stdout, f"provider {n}")
        x = jr.get(f"provider {n}", {})
        check(line and line[0].lstrip().startswith("!") and k in line[0] and allowed in line[0]
              and x.get("state") == "warn" and k in x.get("detail", "") and allowed in x.get("detail", ""),
              f"  --check: {n} ({k}={v!r}) is warn, plain and --json", (line[:1] or [r.stdout[-300:]])[0])
    check(r.returncode == 0 and rj.returncode == 0, "  warn rows alone: --check exits 0", f"{r.returncode} {rj.returncode}")
    live = e["AGENTROUTE_LISTEN"]
    for k, v, allowed in cases:
        ed = reach_env({"default": entry(k, v)}, AGENTROUTE_LISTEN=live, AGENTROUTE_UPSTREAM=url["U"],
                       T_MADE_UP_SET="made-up")
        r, rj = reach_check(ed), reach_check(ed, True)
        x = [y for y in json_rows(rj) if y.get("what") == "provider default"]
        line = plain_rows(r.stdout, "provider default")
        check(r.returncode == 1 and rj.returncode == 1 and line and k in line[0] and allowed in line[0]
              and x and x[0]["state"] == "fail" and k in x[0]["detail"],
              f"  --check: default with {k}={v!r} is fail, exit 1, plain and --json", r.stdout[-300:])
    reach_stop(proc)
    ed = reach_env({"default": {"url": url["P"], "model": one, "max_tokens": 0}, "ok": {"url": url["P"], "model": one}},
                   AGENTROUTE_UPSTREAM=url["U"])
    proc, port = reach_serve(ed)
    P.seen.clear()
    st_d, _, _ = reach_post(port, "local/default")
    st_o, _, _ = reach_post(port, "local/ok")
    check(st_d == 400 and st_o == 200 and len(P.seen) == 1, "a misdeclared default is a 400 and another backend still answers",
          f"{st_d} {st_o} {len(P.seen)}")
    reach_stop(proc)

    print("== reach R5: models_url ==")
    Q.seen.clear(); L.seen.clear()
    em = reach_env({"ml1": {"url": url["Q"] + "/srv", "model": one, "models_url": url["L"] + "/lists/one"},
                    "ml2": {"url": url["Q"] + "/srv", "model": "made-up-two", "models_url": url["L"] + "/lists/two"},
                    "ml3": {"url": url["Q"] + "/srv", "model": "made-up-absent", "models_url": url["L"] + "/lists/one"},
                    "ml4": {"url": url["L"] + "/srv", "model": one, "models_url": url["L"] + "/lists/one?for=4",
                            "auth": AUTH_SECRET, "headers": {"X-Made-Up-Key": HDR_SECRET}},
                    "ml5": {"url": url["Q"], "model": one, "models_url": url["L"] + "/lists/one?for=5",
                            "auth": AUTH_SECRET, "headers": {"X-Made-Up-Key": HDR_SECRET}},
                    "ml404": {"url": url["Q"], "model": one, "models_url": url["L"] + "/lists/none"},
                    "mltext": {"url": url["Q"], "model": one, "models_url": url["L"] + "/lists/text"},
                    "nolist": {"url": url["L"] + "/deep/path", "model": one}},
                   AGENTROUTE_LOCAL_URL=url["P"], AGENTROUTE_UPSTREAM=url["U"])
    proc, port = reach_serve(em)
    r, rj = reach_check(em), reach_check(em, True)
    for want in ("made-up-one present on ml1", "made-up-two present on ml2", "missing on ml3: made-up-absent"):
        check(want in r.stdout and any(want in x.get("detail", "") for x in json_rows(rj)),
              f"models_url read in its form: {want}", r.stdout[-500:])
    check(not Q.seen, "  the server at url gets no probe at all when models_url is named", str([s["path"] for s in Q.seen]))
    by = {s["path"]: s["headers"] for s in L.seen}
    h4, h5 = by.get("/lists/one?for=4", {}), by.get("/lists/one?for=5", {})
    check(h4.get("x-api-key") == AUTH_SECRET and h4.get("x-made-up-key") == HDR_SECRET and "authorization" not in h4,
          "  the key (as x-api-key, R8) and headers reach a models_url on the url's own server", str(sorted(h4)))
    check(h5 and "authorization" not in h5 and "x-api-key" not in h5 and "x-made-up-key" not in h5,
          "  and never a models_url on another server", str(sorted(h5)))
    jr = {x.get("what"): x for x in json_rows(rj)}
    for name, state, words in (("ml404", "warn", "status 404"), ("mltext", "warn", "could not list models"),
                               ("nolist", "warn", "models_url")):
        x = jr.get(f"provider {name}", {})
        check(x.get("state") == state and words in x.get("detail", ""), f"  {name}: {state}, '{words}'", json.dumps(x))
    check(HDR_SECRET not in r.stdout + rj.stdout and AUTH_SECRET not in r.stdout + rj.stdout,
          "  no header value and no auth in --check")
    silent = socket.socket()
    silent.bind(("127.0.0.1", 0)); silent.listen(8)
    try:
        et = reach_env({"default": {"url": url["P"], "model": one,
                                    "models_url": "http://127.0.0.1:%d/lists" % silent.getsockname()[1]}},
                       AGENTROUTE_LISTEN=em["AGENTROUTE_LISTEN"], AGENTROUTE_UPSTREAM=url["U"])
        rj = reach_check(et, True)
        x = [y for y in json_rows(rj) if y.get("what") == "provider default"
             and not y.get("detail", "").startswith("limits on default:")]     # R6's row comes first
        check(rj.returncode == 3 and x and x[0]["state"] == "unknown" and "could not list models" in x[0]["detail"],
              "  a models_url that answers nothing in time: unknown, as the base's own list probe", rj.stdout[-300:])
    finally:
        silent.close()
    reach_stop(proc)

    print("== reach R4: whose turn it is ==")
    xu, yu = url["X"], url["Y"]

    def fire(p, model):
        def send():
            try:
                reach_post(p, model)
            except (OSError, http.client.HTTPException):
                pass                     # a red state stops its router under a held request
        th = threading.Thread(target=send, daemon=True)
        th.start()
        return th

    def state(label, backends, steps, **extra):
        HOLD.reset()
        es = reach_env(backends, **dict({"AGENTROUTE_LOCAL_URL": dead, "AGENTROUTE_UPSTREAM": url["U"]}, **extra))
        pr, p = reach_serve(es)
        try:
            ok, why = steps(p)
        except (IndexError, KeyError) as exc:
            ok, why = False, repr(exc)
        check(ok, label, why + " " + str([(a["stub"], a["inside"]) for a in HOLD.arrivals]))
        HOLD.reset()
        reach_stop(pr)                   # a request still queued in the router ends with it
        HOLD.reset()

    def s1(p):
        fire(p, "local/default")
        HOLD.count(1, 5)
        fire(p, "local/y")
        HOLD.count(2, 5)
        a = HOLD.arrivals
        HOLD.release(0)
        return a[0]["stub"] == "X" and a[1]["stub"] == "Y" and a[1]["inside"].get("X", 0) == 1, "S1"
    state("S1 no entry names concurrency, two servers: Y's request does not wait for X's (R16)",
          {"y": {"url": yu, "model": one}}, s1, AGENTROUTE_LOCAL_URL=xu)

    def s1b(p):
        fire(p, "local/default")
        HOLD.count(1, 5)
        fire(p, "local/x2")
        early = HOLD.count(2, GRACE)
        HOLD.release(0)
        HOLD.count(2, 5)
        a = HOLD.arrivals
        return not early and a[1]["stub"] == "X" and a[1]["inside"].get("X", 0) == 0, "S1b"
    state("S1b two providers on one server, none names concurrency: the second waits for the first (R16)",
          {"x2": {"url": xu, "model": one}}, s1b, AGENTROUTE_LOCAL_URL=xu)

    def s2(p):
        fire(p, "local/x"); fire(p, "local/x")
        both = HOLD.count(2, 5) and HOLD.arrivals[1]["inside"].get("X") == 1
        fire(p, "local/x")
        HOLD.count(3, GRACE)
        HOLD.release(0)
        HOLD.count(3, 5)
        return both and HOLD.arrivals[2]["inside"].get("X") == 1, f"S2 both={both}"
    state("S2 X names 2: two at once on X, a third after one ends",
          {"x": {"url": xu, "model": one, "concurrency": 2}}, s2)

    def s3(p):
        fire(p, "local/y")
        HOLD.count(1, 5)
        fire(p, "local/x")
        first = HOLD.count(2, 5) and HOLD.arrivals[1]["stub"] == "X" and HOLD.arrivals[1]["inside"].get("Y") == 1
        HOLD.reset()
        fire(p, "local/x"); fire(p, "local/x")
        HOLD.count(2, 5)
        fire(p, "local/y")
        second = HOLD.count(3, 5) and HOLD.arrivals[2]["stub"] == "Y" and HOLD.arrivals[2]["inside"].get("X") == 2
        return first and second, f"S3 first={first} second={second}"
    state("S3 X names 2, Y nothing: neither waits on the other",
          {"x": {"url": xu, "model": one, "concurrency": 2}, "y": {"url": yu, "model": one}}, s3)

    def s4(p):
        fire(p, "local/x3")
        HOLD.count(1, 5)
        fire(p, "local/x1")
        HOLD.count(2, GRACE)
        HOLD.release(0)
        HOLD.count(2, 5)
        return HOLD.arrivals[1]["inside"].get("X", 0) == 0, "S4"
    state("S4 two entries on X naming 3 and 1: one at a time on X across both",
          {"x3": {"url": xu, "model": one, "concurrency": 3}, "x1": {"url": xu, "model": one, "concurrency": 1}}, s4)

    def s56(other):
        def steps(p):
            fire(p, "local/x2"); fire(p, other)
            both = HOLD.count(2, 5) and HOLD.arrivals[1]["inside"].get("X") == 1
            fire(p, "local/y")
            y_free = HOLD.count(3, 5) and HOLD.arrivals[2]["stub"] == "Y" and HOLD.arrivals[2]["inside"].get("X") == 2
            HOLD.release(2)
            fire(p, "local/x2")
            HOLD.count(4, GRACE)
            HOLD.release(0)
            HOLD.count(4, 5)
            third = HOLD.arrivals[3]["stub"] == "X" and HOLD.arrivals[3]["inside"].get("X") == 1
            return both and y_free and third, f"both={both} y_free={y_free} third={third}"
        return steps
    state("S5 two entries on X, one naming 2: two at once on X, a third waits, Y is not delayed",
          {"x2": {"url": xu, "model": one, "concurrency": 2}, "xn": {"url": xu, "model": one},
           "y": {"url": yu, "model": one}}, s56("local/xn"))
    state("S6 the environment's default on X and an entry on X naming 2: as S5",
          {"x2": {"url": xu, "model": one, "concurrency": 2}, "y": {"url": yu, "model": one}},
          s56("local/default"), AGENTROUTE_LOCAL_URL=xu)

    def s7(p):
        fire(p, "local/default")
        HOLD.count(1, 5)
        fire(p, "claude-made-up")
        ok = HOLD.count(2, 5) and HOLD.arrivals[1]["stub"] == "U" and HOLD.arrivals[1]["inside"].get("X") == 1
        return ok, "S7"
    state("S7 a request on the upstream route waits on nothing (the base)", {}, s7,
          AGENTROUTE_LOCAL_URL=xu, AGENTROUTE_UPSTREAM=url["UH"])


# --------------------------------------------------------------------------- reach, build 2
# The fix of review 1 (R14 to R20, and a test for the check's lowered default). Every name,
# secret and model below is made up; every router gets its own state folder, stubs and ports.
FIX_AUTH = "madeup-fix-auth-k3"
FIX_HDR = "madeup-fix-hdr-k3"
ELLIPSIS = "\u2026"


def fix_sse(events: list) -> bytes:
    return b"".join(b"event: %s\ndata: %s\n\n" % (ev["type"].encode(), json.dumps(ev).encode()) for ev in events)


FIX_STREAM = [
    {"type": "message_start", "message": {"id": "msg_f", "type": "message", "role": "assistant", "model": "made-up-one",
                                          "content": [], "stop_reason": None, "usage": {"input_tokens": 3, "output_tokens": 0}}},
    {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
    {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "OK"}},
    {"type": "content_block_stop", "index": 0},
    {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 2}},
    {"type": "message_stop"}]


def echo_stub():
    """POST: an answer that echoes the request's headers, as the body's `stub_mode` asks:
    401 or 500 with them in a JSON error, or a 200 whose chunked body breaks off after them.
    A streamed request is answered late, after the router has committed its own 200."""
    class Echo(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        seen: list = []

        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            Echo.seen.append(self.path)
            echoed = {k: v for k, v in self.headers.items()}
            mode = body.get("stub_mode", "401")
            if body.get("stream") and mode != "break":
                time.sleep(0.6)                      # past the router's ping commit
            if mode in ("401", "500"):
                out = json.dumps({"error": "made-up refusal", "received_headers": echoed}).encode()
                self.send_response(int(mode)); self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(out))); self.end_headers(); self.wfile.write(out)
                return
            first = json.dumps({"received_headers": echoed}).encode()
            self.send_response(200)
            self.send_header("content-type", "text/event-stream" if body.get("stream") else "application/json")
            self.send_header("transfer-encoding", "chunked"); self.send_header("connection", "close"); self.end_headers()
            self.wfile.write(b"%x\r\n%s\r\n" % (len(first), first))
            self.wfile.write(("zz " + self.headers.get("authorization", "") + " " + FIX_HDR + "\r\n").encode())
            self.wfile.flush()
            self.close_connection = True
    return Echo


def cfg_stub(table: dict):
    """GET answers from `table` (path -> (status, body, content type)), else 404 text;
    POST answers from `table["POST " + model]` the same way. Records each request's headers."""
    class Cfg(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        seen: list = []

        def log_message(self, *a):
            pass

        def _send(self, hit):
            st, out, ct = hit
            self.send_response(st); self.send_header("content-type", ct)
            self.send_header("content-length", str(len(out))); self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(out)

        def do_GET(self):
            Cfg.seen.append({"method": "GET", "path": self.path, "raw": [(k.lower(), v) for k, v in self.headers.items()]})
            self._send(table.get(self.path, (404, b"no", "text/plain")))

        def do_POST(self):
            n = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            Cfg.seen.append({"method": "POST", "path": self.path, "raw": [(k.lower(), v) for k, v in self.headers.items()]})
            self._send(table.get("POST " + str(body.get("model")), (200, json.dumps(
                {"id": "m", "type": "message", "role": "assistant", "content": [], "stop_reason": "end_turn",
                 "usage": {"input_tokens": 1, "output_tokens": 1}}).encode(), "application/json")))
    return Cfg


def raw_line(port: int, line: str) -> str:
    s = socket.create_connection(("127.0.0.1", port), 10)
    s.sendall(line.encode() + b"\r\nHost: made-up.invalid\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
    data = b""
    try:
        while True:
            c = s.recv(65536)
            if not c:
                break
            data += c
    except OSError:
        pass
    s.close()
    return data.split(b"\r\n")[0].decode("utf-8", "replace")


def stubbed_send_router(e: dict):
    """The router, loaded as a module in its own process, with a send that raises."""
    code = ("import importlib.machinery, importlib.util, sys, urllib.parse\n"
            "ld = importlib.machinery.SourceFileLoader('agentroute_stubbed', sys.argv[1])\n"
            "m = importlib.util.module_from_spec(importlib.util.spec_from_loader(ld.name, ld)); ld.exec_module(m); m.configure()\n"
            "class Boom:\n"
            "    def request(self, *a, **k): raise RuntimeError('made-up failure at the send')\n"
            "    def close(self): pass\n"
            "m.connect = lambda base: (Boom(), urllib.parse.urlsplit(base))\n"
            "h, p = m.runtime.listen.rsplit(':', 1)\n"
            "m.Server((h, int(p)), m.Handler).serve_forever()\n")
    proc = subprocess.Popen([PY, "-c", code, str(ROUTER)], env=as_providers(e), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    ROUTERS.append(proc)
    port = int(e["AGENTROUTE_LISTEN"].rsplit(":", 1)[1])
    check(wait_port(port), "a router with a stubbed send comes up")
    return proc, port


def fix_checks() -> None:
    one = "made-up-one"
    dead = f"http://127.0.0.1:{free_port()}"
    E = echo_stub()
    ports = {s: free_port() for s in ("E", "U", "C", "X", "K")}
    U = reach_stub("U2")
    Ctab: dict = {}
    C = cfg_stub(Ctab)
    Ktab: dict = {}
    K = cfg_stub(Ktab)
    for s, h in (("E", E), ("U", U), ("C", C), ("X", held_stub("X")), ("K", K)):
        start(h, ports[s])
    url = {s: f"http://127.0.0.1:{p}" for s, p in ports.items()}

    print("== fix R14: what the router writes holds no credential ==")
    e = reach_env({"e": {"url": url["E"], "model": one, "auth": "Bearer " + FIX_AUTH, "headers": {"X-Made-Up-Key": FIX_HDR}}},
                  AGENTROUTE_LOCAL_URL=dead, AGENTROUTE_UPSTREAM=url["U"], AGENTROUTE_PING_AFTER_S="0.2",
                  AGENTROUTE_PING_EVERY_S="5")
    proc, port = reach_serve(e)
    for mode in ("401", "500", "break"):
        for stream in (False, True):
            n0 = len(reach_rows(e))
            st, _, data = reach_post(port, "local/e", stub_mode=mode, stream=stream)
            rows = reach_rows(e, n0 + 1)
            row = rows[-1] if len(rows) > n0 else {}
            txt = data.decode("utf-8", "replace")
            # what the backend sent is relayed as sent; what the router composes is cleaned
            relayed = (mode == "break") or not stream
            composed = txt.split("event: error", 1)[1] if "event: error" in txt else ("" if relayed else txt)
            row_txt = json.dumps(row, ensure_ascii=False)
            check(len(rows) == n0 + 1 and FIX_AUTH not in row_txt and FIX_HDR not in row_txt
                  and (mode == "break" or ELLIPSIS in row.get("error", "")),
                  f"{mode}, {'streamed' if stream else 'not streamed'}: the ledger row holds no auth and no header value",
                  row_txt[-300:])
            check(FIX_AUTH not in composed and FIX_HDR not in composed
                  and (not composed or mode == "break" or ELLIPSIS in composed or "\\u2026" in composed),
                  "  and no error the router composes holds them", composed[-300:])
            if relayed:
                check(FIX_AUTH in txt and FIX_HDR in txt, "  the backend's own bytes reach the client as sent", txt[:200])
    out = reach_stop(proc)
    led = pathlib.Path(e["AGENTROUTE_LOG"]).read_text()
    check(FIX_AUTH not in led + out and FIX_HDR not in led + out, "  nowhere in the ledger file or the router's output")

    print("== fix R15: stop_reason is parsed, never matched ==")
    tool = {"type": "tool_use", "id": "t1", "name": "made_up_tool", "input": {"stop_reason": "from_content", "n": 1}}
    big = {"type": "text", "text": "a" * 70000}
    head_first = {"id": "m", "type": "message", "role": "assistant", "model": "x", "stop_reason": "tool_use",
                  "usage": {"input_tokens": 3, "output_tokens": 4}}
    names_it = {"type": "content_block_start", "index": 0,
                "content_block": {"type": "tool_use", "id": "t1", "name": "n",
                                  "input": {"kind": "message_delta", "stop_reason": "from_content"}}}
    in_text = {"type": "content_block_delta", "index": 0,
               "delta": {"type": "text_delta", "text": 'data: {"type":"message_delta","delta":{"stop_reason":"from_text"}}\n'}}
    cases = {
        "body-small-content-last": (json.dumps(dict(head_first, content=[tool])).encode(), "application/json", ("tool_use",)),
        "body-70k-content-last": (json.dumps(dict(head_first, content=[big, tool])).encode(), "application/json",
                                  (None, "tool_use")),
        "stream-tool-input-names-it": (fix_sse([FIX_STREAM[0], names_it, FIX_STREAM[5]]), "text/event-stream", (None,)),
        "stream-names-it-then-real": (fix_sse(FIX_STREAM[:1] + [names_it, in_text] + FIX_STREAM[3:]), "text/event-stream",
                                      ("end_turn",)),
        "stream-as-octets": (fix_sse(FIX_STREAM), "application/octet-stream", ("end_turn",)),
        "stream-as-mixed-case": (fix_sse(FIX_STREAM), "Text/Event-Stream", ("end_turn",)),
        "stream-as-usual": (fix_sse(FIX_STREAM), "text/event-stream", ("end_turn",)),
    }
    for name, (out_b, ct, _) in cases.items():
        Ctab["POST " + name] = (200, out_b, ct)
    e = reach_env({"c": {"url": url["C"], "model": one}}, AGENTROUTE_LOCAL_URL=dead, AGENTROUTE_UPSTREAM=url["U"])
    proc, port = reach_serve(e)
    for name, (_, _, want) in cases.items():
        n0 = len(reach_rows(e))
        st, _, _ = reach_post(port, f"local/c/{name}", stream=name.startswith("stream"))
        row = reach_rows(e, n0 + 1)[-1]
        got = row.get("stop_reason")
        check(st == 200 and got in want and (got is not None or "stop_reason" not in row),
              f"{name}: stop_reason {got!r}, one of {want}", json.dumps(row)[:200])
    reach_stop(proc)

    print("== fix R16: no request ends without an answer and a ledger row ==")
    C.seen.clear()
    bad = {"hv": {"url": url["C"], "model": one, "headers": {"X-Note": "caf\u20ac"}},
           "hn": {"url": url["C"], "model": one, "headers": {"X-Caf\u00e9": "made-up"}},
           "au": {"url": url["C"], "model": one, "auth": "Bearer caf\u20ac-made-up"},
           "pa": {"url": url["C"] + "/caf\u00e9", "model": one}}
    e = reach_env(dict(bad, ok={"url": url["C"], "model": one}), AGENTROUTE_LOCAL_URL=dead, AGENTROUTE_UPSTREAM=url["U"])
    proc, port = reach_serve(e)
    for n in bad:
        n0 = len(reach_rows(e))
        try:
            st, _, data = reach_post(port, f"local/{n}")
        except (OSError, http.client.HTTPException) as exc:
            st, data = repr(exc), b""
        rows = reach_rows(e, n0 + 1, timeout=scaled(3))
        check(st == 400 and n in data.decode("utf-8", "replace") and len(rows) == n0 + 1 and rows[-1].get("status") == 400,
              f"local/{n}: a 400 naming the entry, and a ledger row", f"{st} {data[:200]!r}")
    check(not C.seen, "  nothing reached the server", str([s["path"] for s in C.seen]))
    st, _, _ = reach_post(port, "local/ok")
    check(st == 200, "  another entry of the same router answers", str(st))
    rj = reach_check(e, True)
    jr = {x.get("what"): x for x in json_rows(rj)}
    for n in bad:
        x = jr.get(f"provider {n}", {})
        check(x.get("state") == "warn" and "misdeclared" in x.get("detail", ""), f"  --check: {n} is a misdeclared warn row",
              json.dumps(x)[:200])
    reach_stop(proc)
    es = reach_env({}, AGENTROUTE_LOCAL_URL=url["C"], AGENTROUTE_UPSTREAM=url["U"])
    proc, port = stubbed_send_router(es)
    for model, route in (("local/default", "local"), ("claude-made-up", "upstream")):
        n0 = len(reach_rows(es))
        try:
            st, _, data = reach_post(port, model)
        except (OSError, http.client.HTTPException) as exc:
            st, data = repr(exc), b""
        rows = reach_rows(es, n0 + 1, timeout=scaled(3))
        check(st == 502 and len(rows) == n0 + 1 and rows[-1].get("status") == 502 and rows[-1].get("route") == route,
              f"an error raised at the send ({route}): a 502 and its row", f"{st} {data[:200]!r} {rows[-1:]}")
    reach_stop(proc)

    print("== fix R17: a misdeclared entry's concurrency sizes its server ==")
    xu = url["X"]

    def one_at_a_time(label, backends):
        HOLD.reset()
        es = reach_env(backends, AGENTROUTE_LOCAL_URL=dead, AGENTROUTE_UPSTREAM=url["U"], AGENTROUTE_LOCAL_CONCURRENCY="5")
        pr, p = reach_serve(es)
        ths = []
        for _ in range(2):
            th = threading.Thread(target=lambda: _quiet_post(p, "local/b"), daemon=True)
            th.start(); ths.append(th)
            HOLD.count(len(ths), 5 if len(ths) == 1 else GRACE)
        HOLD.release(0)
        HOLD.count(2, 5)
        a = HOLD.arrivals
        ok = len(a) == 2 and a[1]["inside"].get("X", 0) == 0
        check(ok, label, str([(x["stub"], x["inside"]) for x in a]))
        HOLD.reset()
        r = reach_check(es)
        reach_stop(pr)
        HOLD.reset()
        return r
    one_at_a_time("a names 1 with a wrong max_tokens, b names 2, one server: one at a time",
                  {"a": {"url": xu, "model": one, "concurrency": 1, "max_tokens": "lots"},
                   "b": {"url": xu, "model": one, "concurrency": 2}})
    r = one_at_a_time("a names a wrong concurrency, b names 3, one server: one at a time",
                      {"a": {"url": xu, "model": one, "concurrency": "many"},
                       "b": {"url": xu, "model": one, "concurrency": 3}})
    line = plain_rows(r.stdout, "limits on b")
    check(line and "concurrency=1" in line[0], "  the check's limits row shows the size in force", (line or [r.stdout[-300:]])[0])

    print("== fix R18: the check asks as a request does ==")
    Ktab.clear()
    Ktab["/v1/models"] = (200, json.dumps({"data": [{"id": one}]}).encode(), "application/json")
    for auth_name, ua_name in (("AUTHORIZATION", "user-agent"), ("authorization", "USER-AGENT"), ("Authorization", "User-Agent")):
        K.seen.clear()
        e = reach_env({"k": {"url": url["K"], "model": one, "auth": "Bearer from-auth-made-up",
                             "headers": {auth_name: "Bearer from-headers-made-up", ua_name: "declared-made-up/1"}}},
                      AGENTROUTE_LOCAL_URL=dead, AGENTROUTE_UPSTREAM=url["U"])
        proc, port = reach_serve(e)
        reach_post(port, "local/k", headers={"User-Agent": "client-made-up/1"})
        reach_check(e)
        reach_stop(proc)
        sent = {(s["method"], s["path"]): s["raw"] for s in K.seen}
        post = sent.get(("POST", "/v1/messages"), [])
        want = ([v for k, v in post if k == "authorization"], [v for k, v in post if k == "user-agent"])
        gets = [(p, [v for k, v in raw if k == "authorization"], [v for k, v in raw if k == "user-agent"])
                for (m, p), raw in sent.items() if m == "GET"]
        check(want == (["Bearer from-headers-made-up"], ["declared-made-up/1"]) and len(gets) >= 1
              and all((a, u) == want for _, a, u in gets),
              f"--check with {auth_name} and {ua_name} declared: one of each, the ones a request carries",
              f"{want} {gets}")

    print("== fix R19: the check's words on a url with a path ==")
    def check_rows(backends, **extra):
        ex = reach_env(backends, **dict({"AGENTROUTE_LOCAL_URL": dead, "AGENTROUTE_UPSTREAM": url["U"],
                                         "AGENTROUTE_LISTEN": f"127.0.0.1:{free_port()}"}, **extra))
        r = reach_check(ex, True)
        return r, json_rows(r)
    cells = {"version 200 text": {"/gw/api/version": (200, b"<html>made up</html>", "text/html")},
             "version 200 JSON with no version": {"/gw/api/version": (200, b"{}", "application/json")},
             "version 404, models 200 JSON with no data": {"/gw/v1/models": (200, b"{}", "application/json")}}
    for label, table in cells.items():
        for name in ("k", "default"):
            Ktab.clear(); Ktab.update(table)
            r, rows = check_rows({name: {"url": url["K"] + "/gw", "model": "made-up-two"}})
            mine = [x for x in rows if (x.get("what") == f"provider {name}"
                                        and not x.get("detail", "").startswith(f"limits on {name}:"))
                    or (x.get("what") == "model" and f" on {name}" in x.get("detail", ""))]
            check(mine and all("models_url" in x.get("detail", "") for x in mine) and "Traceback" not in r.stderr,
                  f"{label} [{name}]: every row of the url names models_url", json.dumps(mine)[:300])
    for label, answer in (("a JSON list", b"[]"), ("a JSON string", b'"made-up"'), ("a JSON number", b"7")):
        for name in ("k", "default"):
            Ktab.clear(); Ktab["/api/version"] = (200, answer, "application/json")
            r, rows = check_rows({name: {"url": url["K"], "model": "made-up-two"}})
            states = [x.get("state") for x in rows]
            want_rc = 1 if "fail" in states else (3 if "unknown" in states else 0)
            check(rows and any(x.get("what") == f"provider {name}" for x in rows) and r.returncode == want_rc
                  and "Traceback" not in r.stderr,
                  f"a version probe answering {label} [{name}]: a row, exit {want_rc}, no traceback",
                  f"rc={r.returncode} {r.stderr[-200:]} {json.dumps(rows)[:200]}")
    Ktab.clear()
    Ktab["/v1/v1/models"] = (200, json.dumps({"data": [{"id": one}]}).encode(), "application/json")
    for name in ("k", "default"):
        r, rows = check_rows({name: {"url": url["K"] + "/v1", "model": one}})
        w = [x for x in rows if x.get("what") == f"provider {name}" and x.get("state") == "warn"
             and "/v1/v1/messages" in x.get("detail", "")]
        check(len(w) == 1 and "Traceback" not in r.stderr, f"a url ending /v1 [{name}]: a warn row naming /v1/v1/messages",
              json.dumps(rows)[:400])
    r, rows = check_rows({}, AGENTROUTE_UPSTREAM=url["U"] + "/v1")
    w = [x for x in rows if x.get("what") == "upstream" and x.get("state") == "warn" and "/v1/v1/messages" in x.get("detail", "")]
    check(len(w) == 1, "an upstream url ending /v1: a warn row naming /v1/v1/messages", json.dumps(rows)[:400])
    r, rows = check_rows({"k": {"url": url["K"], "model": one}})
    check(not any("/v1/v1/" in x.get("detail", "") for x in rows), "  a url with no path gets no such row",
          json.dumps(rows)[:300])

    print("== fix R20: three more refusals ==")
    for gw in ("/gw", ""):
        U.seen.clear()
        e = reach_env({}, AGENTROUTE_LOCAL_URL=dead, AGENTROUTE_UPSTREAM=url["U"] + gw)
        proc, port = reach_serve(e)
        lines = {t: raw_line(port, f"GET {t} HTTP/1.1") for t in ("v1/models", "-admin/x", "http://other.invalid/x")}
        reach_stop(proc)
        if gw:
            check(all(" 400 " in l for l in lines.values()) and not U.seen,
                  "with an upstream path, a target not opening with / is a 400 and reaches no server",
                  f"{lines} {[s['path'] for s in U.seen]}")
        else:
            check(sorted(s["path"] for s in U.seen) == sorted(lines) and all(" 404 " in l for l in lines.values()),
                  "  with no upstream path, they are forwarded as at the base", f"{lines} {[s['path'] for s in U.seen]}")
    C.seen.clear()
    pw = "pw-made-up-r20"
    ui = {"ui1": {"url": url["C"].replace("http://", f"http://someone:{pw}@"), "model": one},
          "ui2": {"url": url["C"], "model": one, "models_url": url["C"].replace("http://", f"http://someone:{pw}@") + "/list"},
          "k1": {"url": url["C"], "model": one, "max_token": 5},
          "k2": {"url": url["C"], "model": one, "Concurrency": 2},
          "k3": {"url": url["C"], "model": one, "note": "made up"}}
    e = reach_env(ui, AGENTROUTE_LOCAL_URL=dead, AGENTROUTE_UPSTREAM=url["U"])
    proc, port = reach_serve(e)
    bodies = ""
    for n in ui:
        n0 = len(reach_rows(e))
        st, _, data = reach_post(port, f"local/{n}")
        rows = reach_rows(e, n0 + 1, timeout=scaled(3))
        msg = data.decode("utf-8", "replace")
        bodies += msg
        extra = {"k1": "max_token", "k2": "Concurrency", "k3": "note"}.get(n)
        check(st == 400 and len(rows) == n0 + 1 and n in msg
              and (extra is None or (extra in msg and "max_output_tokens" in msg and "models_url" in msg and "headers_env" in msg)),
              f"local/{n}: misdeclared, a 400" + (f" naming {extra!r} and the known keys" if extra else ""), msg[:300])
    check(not C.seen, "  nothing reached the server", str([s["path"] for s in C.seen]))
    r, rj = reach_check(e), reach_check(e, True)
    out = reach_stop(proc)
    jr = {x.get("what"): x for x in json_rows(rj)}
    check(all(jr.get(f"provider {n}", {}).get("state") == "warn" for n in ui), "  --check: each is a warn row",
          json.dumps(jr)[:300])
    led = pathlib.Path(e["AGENTROUTE_LOG"]).read_text()
    check(pw not in r.stdout + r.stderr + rj.stdout + rj.stderr + out + led + bodies,
          "  the user information is in no output", "")

    print("== fix N7: the check's limits row lowers a default above the maximum ==")
    r, rows = check_rows({"lo": {"url": url["K"], "model": one, "default_effort": "high", "max_effort": "medium"}})
    x = [y for y in rows if "limits on lo" in y.get("detail", "")]
    check(x and "default_effort=medium; max_effort=medium" in x[0]["detail"], "the limits row shows the default lowered to the maximum",
          json.dumps(x))


# --------------------------------------------------------------------------- reach, build 3
# The fix of review 2: R21 (table T1: a credential's declared form is closed) and R25 (a test
# for each line no test held: m1 to m5). Every name, secret and model below is made up.
T1_AUTH = 'Bearer madeup-t1"au\\th-\u00e9-k5'
T1_HDR = 'Key madeup-t1"hd\\x-\u00e9-k5'


def t1_forms(v: str) -> list:
    """The three forms the router hides: as written, as JSON writes it, and the part after a
    scheme word (with that part's own JSON forms)."""
    after = v.split(" ", 1)[1]
    return [v, json.dumps(v)[1:-1], json.dumps(v, ensure_ascii=False)[1:-1],
            after, json.dumps(after)[1:-1], json.dumps(after, ensure_ascii=False)[1:-1]]


def trim_echo_stub():
    """POST: a 401 whose body echoes the values of `authorization` and `x-made-up-key`, each
    trimmed as a server trims a field value (RFC 9110 5.5): as written, as JSON writes it, and
    the part after a scheme word. A streamed request is answered after the router's ping commit."""
    class Trim(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        seen: list = []

        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            got = {k.lower(): v.strip(" \t") for k, v in self.headers.items()}
            Trim.seen.append(got)
            if body.get("stream"):
                time.sleep(0.6)
            parts = [f"{k}={got[k]} j={json.dumps(got[k])[1:-1]} u={json.dumps(got[k], ensure_ascii=False)[1:-1]} "
                     f"t={got[k].split(' ', 1)[-1]}" for k in ("authorization", "x-api-key", "x-made-up-key") if got.get(k)]
            out = ("made-up refusal " + " ".join(parts)).encode("utf-8")
            self.send_response(401); self.send_header("content-type", "text/plain; charset=utf-8")
            self.send_header("content-length", str(len(out))); self.end_headers(); self.wfile.write(out)
    return Trim


def raising_send_router(e: dict):
    """The router, loaded as a module in its own process, with a send that raises an error
    whose words hold the headers it was given."""
    code = ("import importlib.machinery, importlib.util, sys, urllib.parse\n"
            "ld = importlib.machinery.SourceFileLoader('agentroute_raising', sys.argv[1])\n"
            "m = importlib.util.module_from_spec(importlib.util.spec_from_loader(ld.name, ld)); ld.exec_module(m); m.configure()\n"
            "class Boom:\n"
            "    def request(self, method, path, body=None, headers=None):\n"
            "        raise RuntimeError('made-up failure with ' + repr(headers))\n"
            "    def close(self): pass\n"
            "m.connect = lambda base: (Boom(), urllib.parse.urlsplit(base))\n"
            "h, p = m.runtime.listen.rsplit(':', 1)\n"
            "m.Server((h, int(p)), m.Handler).serve_forever()\n")
    proc = subprocess.Popen([PY, "-c", code, str(ROUTER)], env=as_providers(e), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    ROUTERS.append(proc)
    port = int(e["AGENTROUTE_LISTEN"].rsplit(":", 1)[1])
    check(wait_port(port), "a router with a raising send comes up")
    return proc, port



# --------------------------------------------------------------------------- design/64 step 1
def redirect_stub(to: str):
    """Answers every request with a 302 to `to`."""
    class Redirect(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        seen: list = []

        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("content-length") or 0)
            self.rfile.read(n)
            Redirect.seen.append(self.path)
            self.send_response(302); self.send_header("location", to)
            self.send_header("content-length", "0"); self.end_headers()
    return Redirect


def provider_checks() -> None:
    xdg = pathlib.Path(tempfile.mkdtemp(prefix="agentroute-prov-"))
    conf = xdg / "agentik" / "agents"
    conf.mkdir(parents=True)
    cfg = conf / "config.yaml"
    V = reach_stub("V", {"/v1/models": (200, json.dumps({"data": [{"id": "made-up-one"}]}).encode())})
    W2 = reach_stub("W2")
    vp, w2p, up = free_port(), free_port(), free_port()
    start(V, vp); start(W2, w2p); start(UpstreamStub, up)
    wp = free_port()
    start(redirect_stub(f"http://127.0.0.1:{w2p}/v1/messages"), wp)
    vurl = f"http://127.0.0.1:{vp}"
    state = pathlib.Path(tempfile.mkdtemp(prefix="agentroute-prov-state-"))
    base = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTROUTE_", "XDG_CONFIG_HOME"))}
    # the user file is handed in through the roots wrapper (R15); XDG_CONFIG_HOME is where the
    # base's retired files are still looked for (R7)
    base.update(T_PROVIDER_FORM="1", T_ROOTS_CONFIG=str(cfg), XDG_CONFIG_HOME=str(xdg),
                AGENTROUTE_UPSTREAM=f"http://127.0.0.1:{up}",
                AGENTROUTE_PING_AFTER_S="0", AGENTROUTE_STATE_DIR=str(state), AGENTROUTE_LOG=str(state / "requests.jsonl"))

    def env(**extra):
        return dict(base, AGENTROUTE_LISTEN=f"127.0.0.1:{free_port()}", **extra)

    def write(text):
        cfg.write_text(text)

    good = (f"providers:\n  v:\n    kind: endpoint\n    url: {vurl}\n    model: made-up-one\n"
            f"  w:\n    kind: endpoint\n    url: http://127.0.0.1:{wp}\n    model: made-up-one\n"
            "  cloud:\n    kind: anthropic\nlocal_default: v\n")

    print("== providers A1: the table is the user file's; a fault of its form stops the router ==")
    for label, text, line in (("a tab", good.replace("    model: made-up-one\n  w", "\tmodel: made-up-one\n  w", 1), 5),
                              ("a key given twice", good.replace("local_default: v\n", "local_default: v\nlocal_default: w\n"), 13),
                              ("a list where a mapping belongs", "providers:\n  v:\n    - kind\nlocal_default: v\n", 2)):
        write(text)
        r = reach_check(env(), True)
        argv, es = router_cmd(env(), "--serve")
        s = subprocess.run(argv, env=es, capture_output=True, text=True, timeout=scaled(20))
        where = f"{cfg}:{line}"
        rows = [x for x in json_rows(r) if x.get("what") == "providers"]
        check(r.returncode == 1 and rows and rows[0]["state"] == "fail" and rows[0]["detail"].startswith(where),
              f"{label}: route --check fails naming {where}", json.dumps(rows)[:300])
        check(s.returncode == 2 and str(cfg) in (s.stdout + s.stderr) and f":{line}" in (s.stdout + s.stderr),
              f"{label}: route --serve stops, naming the file and the line", (s.stdout + s.stderr)[-300:])
    router_text = ROUTER.read_text()
    check(not any(w in router_text for w in ("def parse(", "_uncomment", "def entry_faults", "must be an integer",
                                             "COUNT_ALLOWED", "credential_form")),
          "agentroute holds no parser and no copy of an entry's checks")

    print("== providers A4: names ==")
    write(good)
    e = env()
    proc, port = reach_serve(e)
    for model, want in (("local/v", "made-up-one"), ("local/v/made-up-two", "made-up-two"),
                        ("local/default", "made-up-one"), ("made-up:tag", "made-up:tag"), ("local/made-up:tag", "made-up:tag")):
        V.seen.clear()
        st, _, _ = reach_post(port, model)
        got = V.seen[-1]["body"].get("model") if V.seen else None
        check(st == 200 and got == want, f"{model} -> the provider v as {want}", f"{st} {got}")
    st, _, data = reach_post(port, "local/cloud")
    check(st == 400 and b"cloud" in data and b"anthropic" in data, "local/<an anthropic provider>: a 400 naming it", data[:200])

    print("== providers A6: a limit not declared is not applied ==")
    V.seen.clear()
    st, _, _ = reach_post(port, "local/v", output_config={"effort": "xhigh"})
    b = V.seen[-1]["body"] if V.seen else {}
    check(st == 200 and b.get("max_tokens") == 32000 and b.get("output_config") == {"effort": "xhigh"},
          "no limit declared: the request's own max_tokens and effort reach the server unchanged", json.dumps(b)[:200])
    V.seen.clear()
    st, _, _ = reach_post(port, "local/v")
    b = V.seen[-1]["body"] if V.seen else {}
    check(st == 200 and "output_config" not in b, "no effort declared and none asked: none is set", json.dumps(b)[:200])
    r, rj = reach_check(e), reach_check(e, True)
    lim = [x for x in json_rows(rj) if "limits on v" in x.get("detail", "")]
    check("none declared" in "".join(plain_rows(r.stdout, "limits on v")) and lim and "none declared" in lim[0]["detail"],
          "route --check shows `none declared`, plain and --json", r.stdout[-300:])
    reach_stop(proc)

    for label, text in (("no local_default", good.replace("local_default: v\n", "")),
                        ("a local_default naming an anthropic entry", good.replace("local_default: v", "local_default: cloud")),
                        ("a local_default naming no entry", good.replace("local_default: v", "local_default: nosuch"))):
        write(text)
        e = env()
        proc, port = reach_serve(e)
        st, _, data = reach_post(port, "local/default")
        msg = data.decode("utf-8", "replace")
        check(st == 404 and "local_default: example" in msg and "kind: endpoint" in msg and "providers" in msg,
              f"{label}: local/default is refused with the two lines to write", msg[:300])
        st, _, _ = reach_post(port, "made-up:tag")
        check(st == 404, f"{label}: a :tag model is refused as well", str(st))
        r = reach_check(e, True)
        rows = [x for x in json_rows(r) if x.get("what") == "local default"]
        check(r.returncode == 1 and rows and rows[0]["state"] == "fail",
              f"{label}: route --check fails (so `agentik agents local` refuses to start)", json.dumps(rows)[:300])
        reach_stop(proc)

    print("== providers R15: the user file is the account's, found by apilane.paths alone ==")
    sys.path.insert(0, str(ROUTER.parent))
    import agents_providers as prov
    from apilane import paths as apaths
    write(good)
    acct = apaths.account({})
    got = prov.user_file({"XDG_CONFIG_HOME": str(xdg)})
    check(got == acct.config and not got.startswith(str(xdg)),
          "with XDG_CONFIG_HOME naming a folder that holds a valid user file, the reader's path is the account's",
          f"{got} {acct.config}")
    other = tempfile.mkdtemp(prefix="agentroute-home-")
    t = prov.load({"HOME": other, "XDG_CONFIG_HOME": str(xdg)})
    f = t.fault
    check(isinstance(f, prov.HomeFault) and f.code == "home.differs" and not t.providers and t.path is None
          and other in f.why and acct.home in f.why,
          "with HOME naming another folder: home.differs with the two homes, and no table", repr(f))
    real = apaths.account

    def no_home(env=None):
        raise apaths.HomeError("home.none")
    try:
        apaths.account = no_home
        t = prov.load({"HOME": other})
        check(isinstance(t.fault, prov.HomeFault) and t.fault.code == "home.none" and not t.providers
              and other in t.fault.why, "no absolute home for the account: home.none, and no table", repr(t.fault))
        t = prov.load({"AGENTROUTE_BACKENDS": json.dumps({"default": {"kind": "endpoint", "url": vurl,
                                                                      "model": "made-up-one"}})})
        check(t.fault is None and t.harness and "default" in t.providers,
              "under AGENTROUTE_BACKENDS no place is resolved", repr(t.fault))
    finally:
        apaths.account = real
    eh = env(HOME=other)
    eh.pop("T_ROOTS_CONFIG")
    r = reach_check(eh, True)
    rows = [x for x in json_rows(r) if x.get("what") == "providers"]
    check(r.returncode == 1 and rows and rows[0]["state"] == "fail" and rows[0]["detail"].startswith("home.differs: ")
          and other in rows[0]["detail"] and acct.home in rows[0]["detail"],
          "HOME naming another folder: route --check fails with home.differs and the two homes", json.dumps(rows)[:300])
    argv, es = router_cmd(eh, "--serve")
    s = subprocess.run(argv, env=es, capture_output=True, text=True, timeout=scaled(20))
    check(s.returncode == 2 and "home.differs" in s.stdout + s.stderr and other in s.stdout + s.stderr,
          "HOME naming another folder: route --serve stops with home.differs", (s.stdout + s.stderr)[-300:])
    shutil.rmtree(other, True)

    print("== providers A7: the retired inputs are not read, and said once ==")
    write(good)
    for p in (xdg / "agentik" / "agents" / "route" / "backends.json", xdg / "agentroute" / "backends.json"):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"default": {"url": "http://127.0.0.1:9", "model": "made-up-other"}}))
    retired_env = {"AGENTROUTE_LOCAL_URL": "http://127.0.0.1:9", "AGENTROUTE_LOCAL_MODEL": "made-up-other",
                   "AGENTROUTE_LOCAL_AUTH": "Bearer made-up-retired", "AGENTROUTE_BACKENDS_FILE": str(xdg / "x.json")}
    e = env(**retired_env)
    r = reach_check(e, True)
    rows = [x for x in json_rows(r) if x.get("what") == "retired"]
    check(len(rows) == 1 and all(k in rows[0]["detail"] for k in list(retired_env)[:4]) and "backends.json" in rows[0]["detail"]
          and "provider table" in rows[0]["detail"], "one row says each retired input is not read and names the provider table",
          json.dumps(rows)[:400])
    prow = [x for x in json_rows(r) if x.get("what") == "providers"]
    check(prow and "3 declared" in prow[0]["detail"] and "made-up-retired" not in r.stdout,
          "the table is the file's, unchanged by them", json.dumps(prow)[:200])
    proc, port = reach_serve(e)
    V.seen.clear()
    st, _, _ = reach_post(port, "local/default")
    check(st == 200 and V.seen and V.seen[-1]["body"].get("model") == "made-up-one", "local/default still goes to the file's v")
    reach_stop(proc)
    write(good.replace("    model", "\tmodel"))
    r = reach_check(env(AGENTROUTE_BACKENDS=json.dumps({"default": {"kind": "endpoint", "url": vurl, "model": "made-up-one"}})), True)
    rows = [x for x in json_rows(r) if x.get("what") == "providers"]
    check(rows and "no file is read" in rows[0]["detail"] and str(cfg) not in r.stdout,
          "with AGENTROUTE_BACKENDS set no file is read", r.stdout[-300:])
    for p in (xdg / "agentik" / "agents" / "route" / "backends.json", xdg / "agentroute" / "backends.json"):
        p.unlink()

    print("== providers A8: the key goes as x-api-key; none of the session's values reach a provider ==")
    key, hval = "made-up-provider-key-7f3", "made-up-header-value-9q2"
    write(good.replace("    model: made-up-one\n  w", "    model: made-up-one\n    credential_env: T_PROV_KEY\n"
                       "    headers_env:\n      X-Made-Up: T_PROV_HDR\n  w", 1))
    e = env(T_PROV_KEY=key, T_PROV_HDR=hval)
    proc, port = reach_serve(e)
    V.seen.clear()
    st, _, _ = reach_post(port, "local/v")
    raw = V.seen[-1]["raw"] if V.seen else []
    check(st == 200 and [v for k, v in raw if k == "x-api-key"] == [key] and [k for k, v in raw if key in v] == ["x-api-key"]
          and ("x-made-up", hval) in raw, "the key arrives as x-api-key and under no other header; the declared header arrives", str(raw))
    for name in ("Authorization", "x-api-key", "Cookie", "Proxy-Authorization"):
        seat = f"made-up-session-{name.lower()}-value"
        V.seen.clear()
        st, _, _ = reach_post(port, "local/v", headers={name: seat})
        raw = V.seen[-1]["raw"] if V.seen else [("none", seat)]
        check(st == 200 and not any(seat in v for _, v in raw), f"the session's {name} reaches no provider", str(raw))
    W2.seen.clear()
    st, hd, _ = reach_post(port, "local/w")
    check(st == 302 and not W2.seen, "a 302 from a provider is relayed, never followed", f"{st} {len(W2.seen)}")
    st, _, _ = reach_post(port, "local/nosuch")
    out = reach_stop(proc)
    r, rj = reach_check(e), reach_check(e, True)
    led = pathlib.Path(e["AGENTROUTE_LOG"]).read_text()
    for where, txt in (("the ledger", led), ("--check plain", r.stdout + r.stderr), ("--check --json", rj.stdout + rj.stderr),
                       ("the router's output", out)):
        check(key not in txt and hval not in txt, f"no credential or header value in {where}", txt[-200:])

def fix3_checks() -> None:
    one = "made-up-one"
    dead = f"http://127.0.0.1:{free_port()}"
    T = trim_echo_stub()
    Ctab: dict = {}
    C = cfg_stub(Ctab)
    ports = {s: free_port() for s in ("T", "C", "U")}
    for s, h in (("T", T), ("C", C), ("U", reach_stub("U3"))):
        start(h, ports[s])
    url = {s: f"http://127.0.0.1:{p}" for s, p in ports.items()}

    print("== fix R21, T1 a: no credential declared, served with none ==")
    C.seen.clear()
    cell_a = {"a_absent": {"url": url["C"], "model": one}, "a_null": {"url": url["C"], "model": one, "auth": None},
              "a_empty": {"url": url["C"], "model": one, "auth": ""},
              "a_noheader": {"url": url["C"], "model": one, "headers": {}}}
    e = reach_env(cell_a, AGENTROUTE_LOCAL_URL=dead, AGENTROUTE_UPSTREAM=url["U"])
    proc, port = reach_serve(e)
    for n in cell_a:
        n0 = len(C.seen)
        st, _, data = reach_post(port, f"local/{n}")
        sent = dict(C.seen[n0]["raw"]) if len(C.seen) > n0 else {}
        check(st == 200 and len(C.seen) == n0 + 1 and "authorization" not in sent and "x-made-up-key" not in sent,
              f"{n}: served, with no credential from it", f"{st} {data[:200]!r} {sent}")
    reach_stop(proc)

    print("== fix R21, T1 b: a credential on one line, no whitespace at either end: hidden in its three forms ==")
    cell_b = {"b_auth": ({"url": url["T"], "model": one, "auth": T1_AUTH}, T1_AUTH),
              "b_header": ({"url": url["T"], "model": one, "headers": {"X-Made-Up-Key": T1_HDR}}, T1_HDR)}
    e = reach_env({n: b for n, (b, _) in cell_b.items()}, AGENTROUTE_LOCAL_URL=dead, AGENTROUTE_UPSTREAM=url["U"],
                  AGENTROUTE_PING_AFTER_S="0.2", AGENTROUTE_PING_EVERY_S="5")
    proc, port = reach_serve(e)
    for n, (_, v) in cell_b.items():
        forms = t1_forms(v)
        for stream in (False, True):
            n0 = len(reach_rows(e))
            st, _, data = reach_post(port, f"local/{n}", stream=stream)
            rows = reach_rows(e, n0 + 1)
            row = rows[-1] if len(rows) > n0 else {}
            txt = data.decode("utf-8", "replace")
            how = "streamed" if stream else "not streamed"
            if not stream:
                check(st == 401 and all(f in txt for f in forms), f"{n}, {how}: the stub echoed all three forms",
                      txt[:300])
            composed = txt.split("event: error", 1)[1] if stream and "event: error" in txt else ""
            check(not stream or (st == 200 and "\\u2026" in composed and not any(f in composed for f in forms)),
                  f"{n}, {how}: no form of it in the error the router composes", composed[-300:])
            err = row.get("error", "")
            line = json.dumps(row)
            check(len(rows) == n0 + 1 and ELLIPSIS in err and not any(f in err or f in line for f in forms),
                  f"{n}, {how}: no form of it in the ledger row", err[-300:])
    out = reach_stop(proc)
    led = pathlib.Path(e["AGENTROUTE_LOG"]).read_text()
    check(not any(f in led + out for _, v in cell_b.values() for f in t1_forms(v)),
          "  nowhere in the ledger file or the router's output")

    print("== fix R21, T1 c and d: whitespace at either end, or not a string: misdeclared (R3) ==")
    C.seen.clear()
    auth_bad = {"c_lead": " Bearer madeup-t1c-1", "c_trail": "Bearer madeup-t1c-2 ", "c_tab": "Bearer madeup-t1c-3\t",
                "d_number": 4242424241, "d_true": True, "d_false": False, "d_object": {"k": "madeup-t1d-1"},
                "d_list": ["madeup-t1d-2"]}
    hdr_bad = {"c_lead": " madeup-t1c-4", "c_trail": "madeup-t1c-5 ", "c_tab": "\tmadeup-t1c-6",
               "d_number": 4242424242, "d_true": True, "d_false": False, "d_object": {"k": "madeup-t1d-3"},
               "d_list": ["madeup-t1d-4"], "d_null": None, "d_empty": ""}
    m5 = {"m5_cr": "Bearer made\rup-t1m-1", "m5_lf": "Bearer made\nup-t1m-2", "m5_nul": "Bearer made\0up-t1m-3"}
    bad = {f"auth_{k}": {"url": url["C"], "model": one, "auth": v} for k, v in dict(auth_bad, **m5).items()}
    bad.update({f"hdr_{k}": {"url": url["C"], "model": one, "headers": {"X-Made-Up-Key": v}} for k, v in hdr_bad.items()})
    e = reach_env(dict(bad, ok={"url": url["C"], "model": one}), AGENTROUTE_LOCAL_URL=dead, AGENTROUTE_UPSTREAM=url["U"])
    proc, port = reach_serve(e)
    bodies = ""
    for n in bad:
        n0 = len(reach_rows(e))
        try:
            st, _, data = reach_post(port, f"local/{n}")
        except (OSError, http.client.HTTPException) as exc:
            st, data = repr(exc), b""
        rows = reach_rows(e, n0 + 1, timeout=scaled(3))
        msg = data.decode("utf-8", "replace")
        bodies += msg
        key = "auth" if n.startswith("auth_") else ("headers_env" if n.startswith("hdr_d_") else "X-Made-Up-Key")
        check(st == 400 and n in msg and key in msg and "misdeclared" in msg and len(rows) == n0 + 1
              and rows[-1].get("status") == 400, f"local/{n}: a 400 naming the entry and the key, and a ledger row",
              f"{st} {msg[:200]!r}")
    check(not C.seen, "  nothing reached the server", str([s["path"] for s in C.seen]))
    st, _, _ = reach_post(port, "local/ok")
    check(st == 200, "  another entry of the same router answers", str(st))
    rj = reach_check(e, True)
    jr = {x.get("what"): x for x in json_rows(rj)}
    for n in bad:
        x = jr.get(f"provider {n}", {})
        check(x.get("state") == "warn" and "misdeclared" in x.get("detail", ""), f"  --check: {n} is a misdeclared warn row",
              json.dumps(x)[:200])
    out = reach_stop(proc)
    led = pathlib.Path(e["AGENTROUTE_LOG"]).read_text()
    check("madeup-t1" not in led + out + bodies + rj.stdout + rj.stderr, "  no value of them in any output")

    print("== fix R25 m1: a credential across the kept tail's cut is hidden before the cut ==")
    cut = "madeup-cut-k5q8w2"
    Ctab["POST cut"] = (401, ("x" * 400 + cut + "y" * 290).encode(), "text/plain")
    e = reach_env({"k": {"url": url["C"], "model": one, "auth": "Bearer " + cut}},
                  AGENTROUTE_LOCAL_URL=dead, AGENTROUTE_UPSTREAM=url["U"])
    proc, port = reach_serve(e)
    n0 = len(reach_rows(e))
    st, _, _ = reach_post(port, "local/k/cut")
    rows = reach_rows(e, n0 + 1)
    err = rows[-1].get("error", "") if len(rows) > n0 else ""
    check(st == 401 and ELLIPSIS in err and not any(cut[i:i + 6] in err for i in range(len(cut) - 5)),
          "a 401 whose credential crosses the row's cut: no piece of it in the row", err[:80])
    reach_stop(proc)

    print("== fix R25 m3: the 502 of a send that raises holds no credential ==")
    es = reach_env({"r": {"url": url["C"], "model": one, "auth": "Bearer madeup-m3-auth-k5",
                          "headers": {"X-Made-Up-Key": "madeup-m3-hdr-k5"}}},
                   AGENTROUTE_LOCAL_URL=dead, AGENTROUTE_UPSTREAM=url["U"])
    proc, port = raising_send_router(es)
    n0 = len(reach_rows(es))
    st, _, data = reach_post(port, "local/r")
    rows = reach_rows(es, n0 + 1, timeout=scaled(3))
    seen = data.decode("utf-8", "replace") + json.dumps(rows[n0:])
    check(st == 502 and len(rows) == n0 + 1 and "RuntimeError" in seen and "made-up failure" not in seen and "madeup-m3" not in seen,
          "a 502 and its row, with neither credential in their words: the router's, and the error's kind (brief 13 U3)", seen[:300])
    reach_stop(proc)

    print("== fix R25 m4: the first kept line of a cut tail is never parsed ==")
    forged = b'data: {"type":"message_delta","delta":{"stop_reason":"forged_by_cut"}}'
    end = b"\nevent: message_stop\ndata: {\"type\":\"message_stop\"}\n\n"
    pad = 65536 - len(forged) - len(end) - 3
    Ctab["POST cutline"] = (200, fix_sse(FIX_STREAM[:4]) + b": " + b"a" * 70000 + forged
                            + b"\n: " + b"b" * pad + b"\n" + end[1:], "text/event-stream")
    assert len(forged + b"\n: " + b"b" * pad + b"\n" + end[1:]) == 65536
    e = reach_env({"k": {"url": url["C"], "model": one}}, AGENTROUTE_LOCAL_URL=dead, AGENTROUTE_UPSTREAM=url["U"])
    proc, port = reach_serve(e)
    n0 = len(reach_rows(e))
    st, _, _ = reach_post(port, "local/k/cutline")
    rows = reach_rows(e, n0 + 1)
    row = rows[-1] if len(rows) > n0 else {}
    check(st == 200 and len(rows) == n0 + 1 and "stop_reason" not in row,
          "a stream whose cut first kept line reads as a message_delta: no stop_reason", json.dumps(row)[:200])
    reach_stop(proc)


# --------------------------------------------------------------------------- design/64 step 1, review 1
def key_echo_stub(key_seen: list):
    """A provider whose model list answers with the x-api-key it was sent among its names."""
    class Echo(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_GET(self):
            k = self.headers.get("x-api-key") or ""
            key_seen.append(k)
            out = json.dumps({"data": [{"id": "made-up-one"}, {"id": k}]}).encode()
            self.send_response(200); self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(out))); self.end_headers()
            self.wfile.write(out)
    return Echo


def raw_post(port: int, head: str, body: dict, path: str = "/v1/messages", enc: str = "utf-8") -> tuple:
    """(status, body) of a POST to a path whose header lines are written as given (in `enc`)."""
    raw = json.dumps(body).encode()
    s = socket.create_connection(("127.0.0.1", port), 10)
    s.sendall(b"POST " + path.encode() + b" HTTP/1.1\r\nHost: made-up.invalid\r\nContent-Type: application/json\r\n"
              + head.encode(enc) + b"Content-Length: %d\r\nConnection: close\r\n\r\n" % len(raw) + raw)
    data = b""
    try:
        while True:
            c = s.recv(65536)
            if not c:
                break
            data += c
    except OSError:
        pass
    s.close()
    first, _, rest = data.partition(b"\r\n")
    try:
        st = int(first.split()[1])
    except (IndexError, ValueError):
        st = 0
    return st, rest.partition(b"\r\n\r\n")[2]


def fix4_checks() -> None:
    xdg = pathlib.Path(tempfile.mkdtemp(prefix="agentroute-fix4-"))
    conf = xdg / "agentik" / "agents"
    conf.mkdir(parents=True)
    cfg = conf / "config.yaml"
    V = reach_stub("V4", {"/v1/models": (200, json.dumps({"data": [{"id": "made-up-one"}]}).encode())})
    key_seen: list = []
    vp, kp, up = free_port(), free_port(), free_port()
    start(V, vp); start(key_echo_stub(key_seen), kp); start(UpstreamStub, up)
    vurl, kurl = f"http://127.0.0.1:{vp}", f"http://127.0.0.1:{kp}"
    state = pathlib.Path(tempfile.mkdtemp(prefix="agentroute-fix4-state-"))
    base = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTROUTE_", "XDG_CONFIG_HOME"))}
    base.update(T_PROVIDER_FORM="1", T_ROOTS_CONFIG=str(cfg), XDG_CONFIG_HOME=str(xdg),
                AGENTROUTE_UPSTREAM=f"http://127.0.0.1:{up}", AGENTROUTE_PING_AFTER_S="0",
                AGENTROUTE_STATE_DIR=str(state), AGENTROUTE_LOG=str(state / "requests.jsonl"))

    def env(**extra):
        return dict(base, AGENTROUTE_LISTEN=f"127.0.0.1:{free_port()}", **extra)

    def run(e, *args, timeout=scaled(20)):
        argv, es = router_cmd(e, *args)
        try:
            return subprocess.run(argv, env=es, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(argv, "timeout", "", f"still running after {timeout} s")

    v_entry = f"  v:\n    kind: endpoint\n    url: {vurl}\n    model: made-up-one\n"

    print("== fix4 F1: a url urlsplit refuses is that entry's fault; every other provider is served ==")
    words = "url must be an http or https url with a host and a numeric port"
    for label, bad in (("an open bracket", "http://[::1"), ("a host NFKC refuses", "http://exa\u2100mple.test")):
        for ld in ("v", "bad"):
            cfg.write_text(f"providers:\n{v_entry}  bad:\n    kind: endpoint\n    url: \"{bad}\"\n"
                           f"    model: made-up-one\nlocal_default: {ld}\n", encoding="utf-8")
            rd, rj = run(env(), "--local-default"), run(env(), "--check", "--json")
            out = rd.stdout + rd.stderr + rj.stdout + rj.stderr
            x = [r for r in json_rows(rj) if r.get("what") == "provider bad"]
            check("Traceback" not in out and x and words in x[0].get("detail", "")
                  and x[0].get("state") == ("fail" if ld == "bad" else "warn"),
                  f"{label}, local_default {ld}: no traceback; --check names the entry's fault", out[-300:])
            if ld == "v":
                check(rd.returncode == 0 and rd.stdout.strip() == "v", f"{label}: --local-default still prints v",
                      out[-200:])
            else:
                check(rd.returncode == 1 and "misdeclared" in rd.stdout + rd.stderr and words in rd.stdout + rd.stderr,
                      f"{label}: --local-default naming it exits 1 with its fault", out[-300:])
        cfg.write_text(f"providers:\n{v_entry}  bad:\n    kind: endpoint\n    url: \"{bad}\"\n"
                       "    model: made-up-one\nlocal_default: v\n", encoding="utf-8")
        e = env()
        proc, port = reach_serve(e)
        V.seen.clear()
        try:
            st, _, _ = reach_post(port, "local/v")
            st2, _, data = reach_post(port, "local/bad")
        except (OSError, http.client.HTTPException) as exc:
            st = st2 = repr(exc); data = b""
        check(st == 200 and len(V.seen) == 1 and st2 == 400 and words.encode() in data,
              f"{label}: the router serves v and refuses bad with R3's words", f"{st} {st2} {data[:200]!r}")
        reach_stop(proc)
    e = env(AGENTROUTE_BACKENDS=json.dumps({"default": {"kind": "endpoint", "url": "http://[::1", "model": "m"}}))
    r = run(e, "--local-default")
    check(r.returncode == 1 and "Traceback" not in r.stdout + r.stderr and words in r.stdout + r.stderr,
          "the review's reproduction under AGENTROUTE_BACKENDS: exit 1 with the fault, no traceback",
          (r.stdout + r.stderr)[-300:])

    print("== fix4 F2: the names a model list answers pass through the entry's secrets filter ==")
    key = "provider-key-made-up-0002"
    cfg.write_text(f"providers:\n{v_entry}  lister:\n    kind: endpoint\n    url: {kurl}\n    model: made-up-one\n"
                   "    credential_env: T_FIX4_KEY\nlocal_default: v\n")
    del key_seen[:]
    r, rj = run(env(T_FIX4_KEY=key), "--check"), run(env(T_FIX4_KEY=key), "--check", "--json")
    rows = plain_rows(r.stdout, "models listed at " + kurl)
    check(key in key_seen and rows and "made-up-one" in rows[0] and key not in r.stdout + r.stderr + rj.stdout + rj.stderr,
          "a list that echoes the key: the key is in no output, plain or --json", (rows[:1] or [r.stdout[-300:]])[0])

    print("== fix4 F3: a user file that is a FIFO is a fault of the file, without blocking ==")
    cfg.unlink()
    os.mkfifo(cfg)
    reader = ("import sys; sys.path.insert(0, sys.argv[1]); import agents_providers as p; from apilane import paths; "
              "t = p.load(roots=paths.Roots(sys.argv[2], sys.argv[3], sys.argv[2], sys.argv[2])); "
              "print(t.fault.why if t.fault else 'no fault', len(t.providers))")
    for label, res in (("the reader", None), ("--check --json", ("--check", "--json")), ("--local-default", ("--local-default",))):
        t0 = time.time()
        if res is None:
            try:
                r = subprocess.run([PY, "-c", reader, str(ROUTER.parent), str(xdg), str(cfg)], capture_output=True,
                                   text=True, timeout=3)
            except subprocess.TimeoutExpired:
                r = subprocess.CompletedProcess([], "timeout", "", "still blocked after 3 s")
        else:
            r = run(env(), *res, timeout=3)
        took = time.time() - t0
        out = r.stdout + r.stderr
        check(took < 3 and "not a regular file" in out and "Traceback" not in out
              and (res is None or r.returncode == 1), f"{label}: a fault of the file inside 3 s ({took:.1f} s)", out[-300:])
    cfg.unlink()

    print("== fix4 F8: the four limit variables beside a user file govern nothing ==")
    cfg.write_text(f"providers:\n{v_entry}local_default: v\n")
    lim = dict(AGENTROUTE_LOCAL_MAX_TOKENS="5", AGENTROUTE_LOCAL_CONCURRENCY="9",
               AGENTROUTE_LOCAL_DEFAULT_EFFORT="low", AGENTROUTE_LOCAL_MAX_EFFORT="low")
    e = env(**lim)
    proc, port = reach_serve(e)
    V.seen.clear()
    st, _, _ = reach_post(port, "local/v", max_tokens=9999, output_config={"effort": "max"})
    b1 = V.seen[-1]["body"] if V.seen else {}
    st2, _, _ = reach_post(port, "local/v", max_tokens=8888)
    b2 = V.seen[-1]["body"] if len(V.seen) > 1 else {}
    check(st == st2 == 200 and b1.get("max_tokens") == 9999 and b1.get("output_config") == {"effort": "max"}
          and b2.get("max_tokens") == 8888 and "output_config" not in b2,
          "the provider gets the request's own max_tokens and effort, none set where none was sent",
          json.dumps([b1, b2])[:300])
    reach_stop(proc)
    rj = run(env(**lim), "--check", "--json")
    x = [r for r in json_rows(rj) if "limits on v" in r.get("detail", "")]
    check(x and "max_concurrency=1" in x[0]["detail"] and "max_output_tokens=none" in x[0]["detail"],
          "  and the server's size is 1, its limits none declared", json.dumps(x)[:300])

    print("== fix4 F9: --local-default fails where the entry local_default names is misdeclared ==")
    cfg.write_text(f"providers:\n{v_entry}  half:\n    kind: endpoint\n    url: {vurl}\nlocal_default: half\n")
    r = run(env(), "--local-default")
    out = r.stdout + r.stderr
    check(r.returncode == 1 and "half" in out and "misdeclared" in out and "model is required" in out
          and "Traceback" not in out, "a misdeclared local_default: exit 1 naming the entry and its fault", out[-300:])

    print("== fix4 F10: local/<undeclared>/<rest> is a 404 whatever <rest> holds ==")
    cfg.write_text(f"providers:\n{v_entry}local_default: v\n")
    e = env(AGENTROUTE_LOCAL_MODELS="listed-one")
    proc, port = reach_serve(e)
    for model in ("local/typo/some:tag", "local/typo/x", "local/typo/a/b:c", "local/typo/listed-one"):
        V.seen.clear()
        st, _, data = reach_post(port, model)
        check(st == 404 and b"typo" in data and not V.seen, f"{model}: a 404 naming typo, no server request",
              f"{st} {len(V.seen)} {data[:200]!r}")
    for model, want in (("local/v", "made-up-one"), ("local/v/made-up-two", "made-up-two"),
                        ("local/v/some:tag", "some:tag"), ("local/default", "made-up-one"),
                        ("local/default/made-up-two", "made-up-two"), ("made-up:tag", "made-up:tag"),
                        ("local/made-up:tag", "made-up:tag"), ("listed-one", "listed-one"),
                        ("local/listed-one", "listed-one")):
        V.seen.clear()
        st, _, _ = reach_post(port, model)
        got = V.seen[-1]["body"].get("model") if V.seen else None
        check(st == 200 and got == want, f"{model}: still served as {want} (R4)", f"{st} {got}")

    print("== fix4 F11: a session header whose value holds a line break is never relayed ==")
    body = {"model": "local/v", "max_tokens": 10, "messages": [{"role": "user", "content": "hi"}]}
    V.seen.clear()
    st, data = raw_post(port, "User-Agent: ua/1\r\n Authorization: Bearer made-up-folded-0011\r\n", body)
    check(st == 400 and b"user-agent" in data.lower() and not V.seen,
          "Authorization folded under User-Agent: a 400 naming the header, no request to the provider",
          f"{st} {len(V.seen)} {data[:200]!r}")
    V.seen.clear()
    st, data = raw_post(port, "User-Agent: ua/1\r\nAuthorization: Bearer made-up-plain-0011\r\n", body)
    sent = V.seen[-1]["headers"] if V.seen else {}
    check(st == 200 and len(V.seen) == 1 and sent.get("user-agent") == "ua/1" and "authorization" not in sent,
          "  the same headers unfolded: served, User-Agent relayed, Authorization not", f"{st} {sent}")
    reach_stop(proc)


def fix5_checks() -> None:
    xdg = pathlib.Path(tempfile.mkdtemp(prefix="agentroute-fix5-"))
    conf = xdg / "agentik" / "agents"
    conf.mkdir(parents=True)
    cfg = conf / "config.yaml"
    V = reach_stub("V5", {"/v1/models": (200, json.dumps({"data": [{"id": "made-up-one"}]}).encode())})
    B = reach_stub("B5", {"/v1/models": (200, json.dumps({"data": [{"id": "made-up-one"}]}).encode())})
    vp, bp, up = free_port(), free_port(), free_port()
    start(V, vp); start(B, bp); start(UpstreamStub, up)
    vurl, burl = f"http://127.0.0.1:{vp}", f"http://127.0.0.1:{bp}"
    state = pathlib.Path(tempfile.mkdtemp(prefix="agentroute-fix5-state-"))
    base = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTROUTE_", "XDG_CONFIG_HOME"))}
    base.update(T_PROVIDER_FORM="1", T_ROOTS_CONFIG=str(cfg), XDG_CONFIG_HOME=str(xdg),
                AGENTROUTE_UPSTREAM=f"http://127.0.0.1:{up}", AGENTROUTE_PING_AFTER_S="0",
                AGENTROUTE_STATE_DIR=str(state), AGENTROUTE_LOG=str(state / "requests.jsonl"))

    def env(**extra):
        return dict(base, AGENTROUTE_LISTEN=f"127.0.0.1:{free_port()}", **extra)

    def run(e, *args, timeout=scaled(20)):
        argv, es = router_cmd(e, *args)
        try:
            return subprocess.run(argv, env=es, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(argv, "timeout", "", f"still running after {timeout} s")

    v_entry = f"  v:\n    kind: endpoint\n    url: {vurl}\n    model: made-up-one\n"
    plug = ROUTER.parent / "agents_plug.py"

    print("== fix5 G1: a url's host part with a second colon or an empty port is that entry's fault ==")
    numeric = "a host and a numeric port"
    forms = (("a second port", "http://127.0.0.1:80:%d" % bp), ("a trailing colon", "http://127.0.0.1:%d:" % bp),
             ("a doubled colon", "http://127.0.0.1::%d" % bp), ("a bracketed host, two ports", "http://[::1]:80:%d" % bp),
             ("an empty port", "http://127.0.0.1:"))
    for label, bad in forms:
        for key in ("url", "models_url"):
            bad_entry = (f"    url: \"{bad}\"\n" if key == "url" else f"    url: {burl}\n    models_url: \"{bad}\"\n")
            allowed = numeric if key == "url" else "http or https"
            for ld in ("v", "bad"):
                cfg.write_text(f"providers:\n{v_entry}  bad:\n    kind: endpoint\n{bad_entry}"
                               f"    model: made-up-one\nlocal_default: {ld}\n", encoding="utf-8")
                rd, rc, rj = run(env(), "--local-default"), run(env(), "--check"), run(env(), "--check", "--json")
                rp = subprocess.run([PY, "-c", ROOTS_WRAPPER, str(cfg), str(plug), "0.0.0-test", "describe", "config", "--json"],
                                    capture_output=True, text=True, timeout=scaled(20))
                out = rd.stdout + rd.stderr + rc.stdout + rc.stderr + rj.stdout + rj.stderr + rp.stdout + rp.stderr
                x = [r for r in json_rows(rj) if r.get("what") == "provider bad"]
                line = plain_rows(rc.stdout, "provider bad")
                check("Traceback" not in out and rp.returncode == 0 and x and key in x[0].get("detail", "")
                      and allowed in x[0].get("detail", "") and line and allowed in line[0]
                      and x[0].get("state") == ("fail" if ld == "bad" else "warn")
                      and rd.returncode == (1 if ld == "bad" else 0),
                      f"{key} {label}, local_default {ld}: no traceback; --check, --local-default and describe "
                      "config name the entry's fault", out[-300:])
            cfg.write_text(f"providers:\n{v_entry}  bad:\n    kind: endpoint\n{bad_entry}"
                           "    model: made-up-one\nlocal_default: v\n", encoding="utf-8")
            proc, port = reach_serve(env())
            V.seen.clear(); B.seen.clear()
            try:
                st, _, _ = reach_post(port, "local/v")
                st2, _, data = reach_post(port, "local/bad")
            except (OSError, http.client.HTTPException) as exc:
                st = st2 = repr(exc); data = b""
            check(st == 200 and len(V.seen) == 1 and st2 == 400 and b"bad" in data and key.encode() in data
                  and allowed.encode() in data and not B.seen,
                  f"{key} {label}: v is served, bad is a 400 with R3's words, its server gets none",
                  f"{st} {st2} {len(B.seen)} {data[:200]!r}")
            reach_stop(proc)

    print("== fix5 G2: under local/, a rest that is whole a listed model goes to the default ==")
    cfg.write_text(f"providers:\n{v_entry}local_default: v\n", encoding="utf-8")
    proc, port = reach_serve(env(AGENTROUTE_LOCAL_MODELS="listed-model,org/listed"))
    for model, want in (("local/org/listed", "org/listed"), ("local/v", "made-up-one"), ("local/v/other", "other"),
                        ("local/v/a/b", "a/b"), ("local/v/x:tag", "x:tag"), ("local/default", "made-up-one"),
                        ("local/default/other", "other"), ("local/default/x:tag", "x:tag"),
                        ("listed-model", "listed-model"), ("org/listed", "org/listed"), ("some:tag", "some:tag"),
                        ("local/some:tag", "some:tag"), ("local/listed-model", "listed-model"),
                        ("hf.co/org/m:Q4", "hf.co/org/m:Q4"), ("local/default/org/listed", "org/listed")):
        V.seen.clear()
        st, _, _ = reach_post(port, model)
        got = V.seen[-1]["body"].get("model") if V.seen else None
        check(st == 200 and got == want, f"{model}: served at the default as {want}", f"{st} {got}")
    for model in ("local/typo/x", "local/org/other", "local/hf.co/org/m:Q4"):
        V.seen.clear()
        st, _, data = reach_post(port, model)
        check(st == 404 and not V.seen and b"local/default/<model id>" in data,
              f"{model}: a 404 whose words name local/default/<model id>", f"{st} {len(V.seen)} {data[:300]!r}")

    print("== fix5 G3: a session header with a control character other than a tab is never relayed ==")
    body = {"model": "local/v", "max_tokens": 10, "messages": [{"role": "user", "content": "hi"}]}
    for c in ("\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x7f", "\x85", "\u2028", "\u2029"):
        V.seen.clear()
        st, data = raw_post(port, f"User-Agent: ua/1{c} Authorization: Bearer made-up-ctl-0012\r\n", body)
        check(st == 400 and b"user-agent" in data.lower() and not V.seen,
              f"Authorization after {c!r} under User-Agent: a 400, no request to the provider",
              f"{st} {len(V.seen)} {data[:200]!r}")
    V.seen.clear()
    st, data = raw_post(port, "User-Agent: ua/1\tmade-up\r\n", body)
    check(st == 200 and len(V.seen) == 1 and V.seen[-1]["headers"].get("user-agent") == "ua/1\tmade-up",
          "  a tab in a value: served and relayed", f"{st} {len(V.seen)}")

    print("== fix5 G4: a folded header for a Claude model goes upstream as the base relays it ==")
    UpstreamStub.seen.clear(); V.seen.clear()
    st, data = raw_post(port, "User-Agent: ua/1\r\n Authorization: Bearer made-up-folded-0013\r\n",
                        dict(body, model="claude-opus-4"))
    ua = UpstreamStub.seen[-1]["headers"].get("user-agent", "") if UpstreamStub.seen else ""
    check(st == 200 and len(UpstreamStub.seen) == 1 and not V.seen and "made-up-folded-0013" in ua,
          "a folded Authorization under User-Agent for a Claude model: a 200, the upstream gets the fold",
          f"{st} {len(UpstreamStub.seen)} {ua!r} {data[:200]!r}")
    reach_stop(proc)


# One process loads the router once per case, in process, with the case's environment, and
# reads what it built: each provider's faults, the connection object connect() builds for a url
# (nothing is dialled), the servers and their sizes, and, for a Claude model's request, the
# connection object the relay asked for: the probe's own connect() hands back an object that
# sends nothing, so no request leaves the probe whatever the url says.
FIX9_PROBE = r'''
import http.client, importlib.machinery, importlib.util, json, os, sys, threading
router, cases = sys.argv[1], json.loads(sys.argv[2])
saved = dict(os.environ)
out = []
for n, case in enumerate(cases):
    os.environ.clear(); os.environ.update(saved); os.environ.update(case["env"])
    ld = importlib.machinery.SourceFileLoader("agentroute_fix9_%d" % n, router)
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader(ld.name, ld)); ld.exec_module(m)
    m.configure()
    got = {"faults": {k: list(p.faults) for k, p in m.runtime.providers.items()}, "conn": {}}
    for url in case.get("connect", []):
        try:
            c, _ = m.connect(url)
            got["conn"][url] = [c.host, c.port, type(c).__name__]
        except Exception as exc:
            got["conn"][url] = ["raised", type(exc).__name__]
    if case.get("sizes"):
        got["servers"] = [list(m.server_of(m.runtime.providers[k].url)) for k in case["sizes"]]
        got["sizes"] = [m.runtime.sizes.get(m.server_of(m.runtime.providers[k].url)) for k in case["sizes"]]
    if case.get("claude"):
        seen, real = [], m.connect
        class Held:
            def request(self, *a, **k): raise RuntimeError("made-up: the probe sends nothing")
            def close(self): pass
        def held(base, real=real, seen=seen, Held=Held):
            try:
                c, u = real(base)
            except Exception as exc:
                seen.append(["raised", type(exc).__name__])
                raise
            seen.append([c.host, c.port, type(c).__name__])
            return Held(), u
        m.connect = held
        h, p = m.runtime.listen.rsplit(":", 1)
        srv = m.Server((h, int(p)), m.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        k = http.client.HTTPConnection(h, int(p), timeout=10)
        k.request("POST", "/v1/messages", body=json.dumps({"model": "claude-opus-4", "max_tokens": 8,
                  "messages": [{"role": "user", "content": "hi"}]}),
                  headers={"Content-Type": "application/json", "Authorization": "Bearer made-up-session-0019"})
        r = k.getresponse()
        got["status"], got["body"] = r.status, r.read().decode("utf-8", "replace")[:300]
        got["built"] = seen
        srv.shutdown(); srv.server_close()
    out.append(got)
print(json.dumps(out))
'''


def fix9_probe(cases: list) -> list:
    """FIX9_PROBE's answer for each case; each case's env has its own state folder and port."""
    for c in cases:
        state = tempfile.mkdtemp(prefix="agentroute-fix9-")
        c["env"] = dict({"AGENTROUTE_STATE_DIR": state, "AGENTROUTE_LOG": state + "/requests.jsonl",
                         "AGENTROUTE_PING_AFTER_S": "0", "AGENTROUTE_LISTEN": f"127.0.0.1:{free_port()}",
                         "AGENTROUTE_UPSTREAM": f"http://127.0.0.1:{free_port()}"}, **c["env"])
    e = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTROUTE_", "XDG_CONFIG_HOME"))}
    r = subprocess.run([PY, "-c", FIX9_PROBE, str(ROUTER), json.dumps(cases)], env=e,
                       capture_output=True, text=True, timeout=scaled(60))
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        print("  probe: " + (r.stdout + r.stderr)[-600:])
        return [{} for _ in cases]


def fix9_checks() -> None:
    xdg = pathlib.Path(tempfile.mkdtemp(prefix="agentroute-fix9-"))
    conf = xdg / "agentik" / "agents"
    conf.mkdir(parents=True)
    cfg = conf / "config.yaml"
    V = reach_stub("V9", {"/v1/models": (200, json.dumps({"data": [{"id": "made-up-one"}]}).encode())})
    B = reach_stub("B9", {"/v1/models": (200, json.dumps({"data": [{"id": "made-up-one"}]}).encode())})
    vp, bp, up = free_port(), free_port(), free_port()
    start(V, vp); start(B, bp); start(UpstreamStub, up)
    vurl, burl = f"http://127.0.0.1:{vp}", f"http://127.0.0.1:{bp}"
    state = pathlib.Path(tempfile.mkdtemp(prefix="agentroute-fix9-state-"))
    base = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTROUTE_", "XDG_CONFIG_HOME"))}
    base.update(T_PROVIDER_FORM="1", T_ROOTS_CONFIG=str(cfg), XDG_CONFIG_HOME=str(xdg),
                AGENTROUTE_UPSTREAM=f"http://127.0.0.1:{up}", AGENTROUTE_PING_AFTER_S="0",
                AGENTROUTE_STATE_DIR=str(state), AGENTROUTE_LOG=str(state / "requests.jsonl"))

    def env(**extra):
        return dict(base, AGENTROUTE_LISTEN=f"127.0.0.1:{free_port()}", **extra)

    def run(e, *args, timeout=scaled(20)):
        argv, es = router_cmd(e, *args)
        try:
            return subprocess.run(argv, env=es, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(argv, "timeout", "", f"still running after {timeout} s")

    v_entry = f"  v:\n    kind: endpoint\n    url: {vurl}\n    model: made-up-one\n"
    plug = ROUTER.parent / "agents_plug.py"
    table = json.dumps({"default": {"kind": "endpoint", "url": vurl, "model": "made-up-one"}})

    print("== fix9 L1: the upstream's url is no table entry; an empty port is the scheme's, any other wrong port dials nothing ==")
    # The empty port would dial port 80 or 443 of the loopback address: the object is read, nothing is sent.
    empties = ("http://127.0.0.1:", "https://127.0.0.1:")
    wrongs = ("http://127.0.0.1:99999", "http://127.0.0.1:0", "http://127.0.0.1:x", "http://127.0.0.1:80:9")
    got = fix9_probe([{"env": {"AGENTROUTE_UPSTREAM": u, "AGENTROUTE_BACKENDS": table}, "claude": True}
                      for u in empties + wrongs])
    for u, g, want in zip(empties, got, (["127.0.0.1", 80, "HTTPConnection"], ["127.0.0.1", 443, "HTTPSConnection"])):
        check(g.get("built") == [want] and g.get("status") == 502,
              f"upstream {u}: a Claude model's request builds its connection to {want[0]} port {want[1]} "
              "(read from the object, nothing sent)", str(g)[:300])
    for u, g in zip(wrongs, got[len(empties):]):
        check(g.get("built") == [["raised", "NotDialled"]] and g.get("status") == 502 and "unreachable" in g.get("body", ""),
              f"upstream {u}: a Claude model's request is a 502 with no connection object built", str(g)[:300])
        e = env(AGENTROUTE_UPSTREAM=u, AGENTROUTE_BACKENDS=table)
        rc, rj = run(e, "--check"), run(e, "--check", "--json")
        out = rc.stdout + rc.stderr + rj.stdout + rj.stderr
        x = [r for r in json_rows(rj) if r.get("what") == "upstream"]
        line = plain_rows(rc.stdout, "AGENTROUTE_UPSTREAM")
        check("Traceback" not in out and u not in out and x and x[0].get("state") == "fail" and "cannot reach" in x[0].get("detail", "")
              and line and "cannot reach" in line[0] and rc.returncode == 1 and rj.returncode == 1,
              f"upstream {u}: --check and --check --json end with no traceback; an upstream it cannot reach",
              out[-300:])

    print("== fix9 L2: in a table entry a bracketed host is followed by nothing or by a colon and digits ==")
    p = free_port()
    misdeclared = (("a ']' after the port", "http://[::1]:%d]" % bp), ("a ']' and text after the port", "http://[::1]:%d]x" % bp),
                   ("a second bracket and port", "http://[::1]:9]:%d" % bp), ("two bracketed hosts", "http://[::1][::2]:%d" % bp),
                   ("text after the bracket", "http://[::1]x:%d" % bp), ("digits straight after the bracket", "http://[::1]5"))
    ranges = tuple((f"port {n} after {h}", f"http://{h}:{n}") for h in ("127.0.0.1", "[::1]") for n in (0, 65536, 99999))
    loads = (("a bracketed host, no port", "http://[::1]", 80), ("a bracketed host and a port", "http://[::1]:%d" % p, p))
    rows = [(key, label, s) for label, s in misdeclared + ranges + tuple(x[:2] for x in loads) for key in ("url", "models_url")]
    cases = [{"env": {"AGENTROUTE_BACKENDS": json.dumps({
        "default": {"kind": "endpoint", "url": vurl, "model": "made-up-one"},
        "bad": dict({"kind": "endpoint", "url": burl, "model": "made-up-one"}, **{key: s})})},
        "connect": [s] if key == "url" else []} for key, _, s in rows]
    got = dict(zip(((key, s) for key, _, s in rows), fix9_probe(cases)))
    faulted = set()
    for key, label, s in rows:
        g = got[(key, s)]
        f = g.get("faults", {}).get("bad")
        if s in dict((a, b) for _, a, b in loads):
            want = dict((a, b) for _, a, b in loads)[s]
            check(f == [] and not g["faults"].get("default") and (key != "url" or g["conn"].get(s) == ["::1", want, "HTTPConnection"]),
                  f"{key} {s}: loads; the connection object's port is {want}", str(g)[:300])
            continue
        check(bool(f) and any(key in w for w in f) and not g.get("faults", {}).get("default"),
              f"{key} {label} ({s}): that entry's fault, every other provider loads", str(g)[:300])
        if f:
            faulted.add((key, s))
    for label, bad in misdeclared:
        for key in ("url", "models_url"):
            if (key, bad) not in faulted:
                # it loads: a request or a --check would dial a port its url does not write
                check(False, f"{key} {label}: not run, the entry loads (it would dial a port the url does not write)")
                continue
            allowed = "a host and a numeric port" if key == "url" else "http or https"
            bad_entry = (f"    url: \"{bad}\"\n" if key == "url" else f"    url: {burl}\n    models_url: \"{bad}\"\n")
            cfg.write_text(f"providers:\n{v_entry}  bad:\n    kind: endpoint\n{bad_entry}"
                           "    model: made-up-one\nlocal_default: v\n", encoding="utf-8")
            rd, rc, rj = run(env(), "--local-default"), run(env(), "--check"), run(env(), "--check", "--json")
            rp = subprocess.run([PY, "-c", ROOTS_WRAPPER, str(cfg), str(plug), "0.0.0-test", "describe", "config", "--json"],
                                capture_output=True, text=True, timeout=scaled(20))
            out = rd.stdout + rd.stderr + rc.stdout + rc.stderr + rj.stdout + rj.stderr + rp.stdout + rp.stderr
            x = [r for r in json_rows(rj) if r.get("what") == "provider bad"]
            check("Traceback" not in out and rp.returncode == 0 and rd.returncode == 0 and x
                  and key in x[0].get("detail", "") and allowed in x[0].get("detail", ""),
                  f"{key} {label}: --check, --local-default and describe config raise nothing; --check names the fault",
                  out[-300:])
            proc, port = reach_serve(env())
            V.seen.clear(); B.seen.clear()
            try:
                st, _, _ = reach_post(port, "local/v")
                st2, _, data = reach_post(port, "local/bad")
            except (OSError, http.client.HTTPException) as exc:
                st = st2 = repr(exc); data = b""
            check(st == 200 and len(V.seen) == 1 and st2 == 400 and key.encode() in data and not B.seen,
                  f"{key} {label}: v is served, bad is a 400 with R3's words, its server gets none",
                  f"{st} {st2} {len(B.seen)} {data[:200]!r}")
            reach_stop(proc)

    print("== fix9 L3: a local route refuses the bytes RFC 9110 bars or a parser reads as a line end, and no other ==")
    cfg.write_text(f"providers:\n{v_entry}local_default: v\n", encoding="utf-8")
    proc, port = reach_serve(env())
    body = {"model": "local/v", "max_tokens": 10, "messages": [{"role": "user", "content": "hi"}]}
    for value, enc in (("ua/1 a \u2013 b", "utf-8"), ("ua/1 it\u2019s", "utf-8"), ("ua/1 \U0001f642", "utf-8"),
                       ("ua/1 \u4e16\u754c", "utf-8"), ("ua/1 caf\u00e9", "utf-8"), ("ua/1 caf\u00e9", "latin-1")):
        V.seen.clear()
        st, data = raw_post(port, f"User-Agent: {value}\r\n", body, enc=enc)
        want = value.encode(enc).decode("latin-1")
        got_ua = V.seen[-1]["headers"].get("user-agent") if V.seen else None
        check(st == 200 and len(V.seen) == 1 and got_ua == want,
              f"User-Agent {value.encode(enc)!r}: a 200, the provider receives the value intact", f"{st} {got_ua!r} {data[:200]!r}")
    for path in ("/v1/messages", "/v1/messages/count_tokens"):
        V.seen.clear()
        st, data = raw_post(port, "X-Title: a \u2013 b\r\n", body, path=path)
        check(st == 200, f"X-Title with an en dash on {path} (a header that is not relayed): a 200", f"{st} {data[:200]!r}")
        for head, named in (("User-Agent: ua/1 \u00c5ngstrom\r\n", b"0x85"), ("X-Title: a\u2028b\r\n", b"e2 80 a8"),
                            ("X-Title: a\u2029b\r\n", b"e2 80 a9"), ("X-Title: a\x7fb\r\n", b"0x7f")):
            V.seen.clear()
            st, data = raw_post(port, head, body, path=path)
            check(st == 400 and named in data and not V.seen,
                  f"{head.strip()!r} on {path}: a 400 that names {named.decode()}, no request to the provider",
                  f"{st} {len(V.seen)} {data[:200]!r}")
    reach_stop(proc)

    print("== fix9 L5: urls that differ in the case of the scheme or host alone are one server ==")
    p = free_port()
    g = fix9_probe([{"env": {"AGENTROUTE_BACKENDS": json.dumps({
        "a": {"kind": "endpoint", "url": f"HTTP://LOCALHOST:{p}", "model": "made-up-one", "max_concurrency": 3},
        "b": {"kind": "endpoint", "url": f"http://localhost:{p}", "model": "made-up-one", "max_concurrency": 2}})},
        "sizes": ["a", "b"]}])[0]
    check(not any(g.get("faults", {"x": 1}).values()) and g.get("servers") == [["http", "localhost", p]] * 2
          and g.get("sizes") == [2, 2],
          "HTTP://LOCALHOST:<p> and http://localhost:<p>: one server, its limit the smaller max_concurrency", str(g)[:300])


# One process runs the router, in process, once per case, with every dial held: the connection
# object's connect() is replaced, so a dial is recorded (class, host, port) and refused before a
# socket is opened, but where the case allows that port (one the system gave a stub). It reads
# what a Claude model's request gets, and what each command line does when the script runs as
# __main__: its exit, its output and the exception it let out, if any.
FIX11_PROBE = r"""
import contextlib, errno, http.client, importlib.machinery, importlib.util, io, json, os, runpy, signal, socket, ssl, sys, threading, traceback
router, cases = sys.argv[1], json.loads(sys.argv[2])
saved, real, dials, allowed, fault = dict(os.environ), http.client.HTTPConnection.connect, [], set(), ["", ""]
def made(kind, plant):
    # a library's own error, as it would come, with the planted text in its words
    if kind == "refused":
        return ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused " + plant)
    if kind == "name":
        return socket.gaierror(socket.EAI_NONAME, "nodename nor servname provided " + plant)
    if kind == "cert":
        e = ssl.SSLCertVerificationError(1, "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed " + plant)
        e.verify_code, e.reason, e.verify_message = 62, "CERTIFICATE_VERIFY_FAILED", "Hostname mismatch " + plant
        return e
    return http.client.BadStatusLine(plant)
def held(self):
    dials.append([type(self).__name__, self.host, self.port])
    if self.port in allowed:
        return real(self)
    if fault[0]:
        raise made(*fault)
    raise ConnectionRefusedError("made-up: held, nothing dialled")
http.client.HTTPConnection.connect = held
asked, opens, puts = [], http.client.HTTPConnection.putrequest, http.client.HTTPConnection.putheader
def putrequest(self, method, url, *a, **k):
    asked.append([self.port, method, url, ""])
    return opens(self, method, url, *a, **k)
def putheader(self, name, *v):
    if name.lower() == "host":
        asked[-1][3] = v[0]
    return puts(self, name, *v)
http.client.HTTPConnection.putrequest, http.client.HTTPConnection.putheader = putrequest, putheader
class Own(http.client.HTTPConnection):        # the probe's own request to the router
    connect, putrequest, putheader = real, opens, puts
def run(argv):
    (o, e), raised = [io.TextIOWrapper(io.BytesIO(), "utf-8") for _ in range(2)], ""
    sys.argv = [router] + argv
    del dials[:], asked[:]
    end = threading.Timer(5, os.kill, (os.getpid(), signal.SIGTERM))    # a --serve that starts where it must refuse ends here
    if "--serve" in argv:
        end.start()
    with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
        try:
            rc = runpy.run_path(router, run_name="__main__") and None
        except SystemExit as exc:
            rc = exc.code
        except BaseException as exc:
            rc, raised = "raised", "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-400:]
    end.cancel()
    for f in (o, e):
        f.flush()
    return {"rc": rc, "raised": raised, "dials": [d for d in dials if d[2] not in own],
            "asked": [a[1:] for a in asked if a[0] not in own],
            "out": o.buffer.getvalue().decode("utf-8", "replace"), "err": e.buffer.getvalue().decode("utf-8", "replace")}
out = []
for n, case in enumerate(cases):
    os.environ.clear(); os.environ.update(saved); os.environ.update(case["env"])
    allowed.clear(); allowed.update(case.get("allow", []))
    fault[:] = [case.get("raise", ""), case.get("plant", "")]
    if case.get("verbs"):
        own = [case["provider"]]
        out.append({" ".join(v): run(v) for v in case["verbs"]})
        continue
    own = [int(case["env"]["AGENTROUTE_LISTEN"].rsplit(":", 1)[1]), case["provider"]]    # no upstream's
    got = {" ".join(v): run(v) for v in (["--check"], ["--check", "--json"], ["--local-default"], ["--version"])}
    ld = importlib.machinery.SourceFileLoader("agentroute_fix11_%d" % n, router)
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader(ld.name, ld))
    try:
        ld.exec_module(m)
        m.configure()
    except Exception as exc:
        out.append(dict(got, load=repr(exc)))
        continue
    h, p = m.runtime.listen.rsplit(":", 1)
    srv = m.Server((h, int(p)), m.Handler)
    threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True).start()    # its shutdown waits one poll
    del dials[:], asked[:]
    k = Own(h, int(p), timeout=10)
    k.request("POST", "/v1/messages", body=json.dumps({"model": case.get("model", "claude-opus-4"), "max_tokens": 8,
              "messages": [{"role": "user", "content": "hi"}]}),
              headers={"Content-Type": "application/json", "Authorization": "Bearer made-up-session-0023"})
    r = k.getresponse()
    got.update(load="", status=r.status, body=r.read().decode("utf-8", "replace")[:300], dials=list(dials), asked=[a[1:] for a in asked])
    srv.shutdown(); srv.server_close()
    out.append(got)
print(json.dumps(out))
"""


def fix11_checks() -> None:
    pp = free_port()
    table = json.dumps({"default": {"kind": "endpoint", "url": f"http://127.0.0.1:{pp}", "model": "made-up-one"}})
    verbs = ("--check", "--check --json", "--local-default", "--version")

    def up(u, **kw):
        return dict({"env": {"AGENTROUTE_UPSTREAM": u, "AGENTROUTE_BACKENDS": table}, "provider": pp}, **kw)

    def fail_row(g, words):
        """Both forms of --check: exit 1, no exception, and the upstream's one row a fail that holds `words`."""
        c, j = g.get("--check", {}), g.get("--check --json", {})
        try:
            x = [r for r in json.loads(j.get("out", "")).get("rows", []) if r.get("what") == "upstream"]
        except ValueError:
            return False
        line = plain_rows(c.get("out", "").replace("\n    ", " "), "upstream")
        return (c.get("rc") == 1 and j.get("rc") == 1 and not c.get("raised") and not j.get("raised")
                and "Traceback" not in c["out"] + c["err"] + j["out"] + j["err"]
                and len(x) == 1 and x[0].get("state") == "fail" and words in x[0].get("detail", "")
                and bool(line) and words in " ".join(line[0].split()))

    def ran(g):
        """No verb ended at import or let an exception out."""
        return g.get("load") == "" and all(v in g and not g[v]["raised"] for v in verbs)

    print("== fix11 T1, T3: an upstream's empty port is the scheme's, whatever its host's name; --check asks for the same ==")
    H, S = "HTTPConnection", "HTTPSConnection"
    empties = (("http://p:", [H, "p", 80]), ("http://http:", [H, "http", 80]), ("https://s:", [S, "s", 443]),
               ("https://https:", [S, "https", 443]), ("http://proxy:", [H, "proxy", 80]),
               ("http://127.0.0.1:/base", [H, "127.0.0.1", 80]), ("http://[::1]:", [H, "::1", 80]),
               ("http://127.0.0.1:", [H, "127.0.0.1", 80]))
    for (u, want), g in zip(empties, fix11_probe([up(u) for u, _ in empties])):
        check(ran(g) and g.get("dials") == [want] and g.get("status") == 502,
              f"upstream {u!r}: loads; a Claude model's request asks for {want[1]} port {want[2]} (held, nothing dialled)", str(g)[-500:])
        check(all(g.get(v, {}).get("dials") == [want] for v in verbs[:2]) and fail_row(g, "unreachable"),
              f"upstream {u!r}: --check and --check --json ask for {want[1]} port {want[2]} (held) and end with no traceback",
              str(g)[:500])

    print("== fix11 T2: --check ends in no traceback for any upstream; one it cannot ask is a fail row and dials nothing ==")
    p = free_port()
    wrongs = ("http://[::1", "http://", "http://:", "https://:", "127.0.0.1:9", "localhost:9", f"//127.0.0.1:{p}", "/",
              f"http://127.0.0.1:{p}/a b", f"http://127.0.0.1:{p}/a\x7fb", f"http://127.0.0.1:{p}/caf\u00e9", f"http://127.0.0.1:{p}/a\udcff",
              f"http://a b:{p}", f"http://\u4e16\u754c\udcff:{p}", f"http://[::1]x:{p}", "http://[::1?x",
              # a mistyped scheme is never dialled as plain http: the session's credential would go out in clear
              f"htps://127.0.0.1:{p}", f"ftp://127.0.0.1:{p}", f"httpss://127.0.0.1:{p}",
              "http://127.0.0.1:99999", "http://127.0.0.1:0", "http://127.0.0.1:x", "http://127.0.0.1:80:9",
              # urlsplit drops a tab and a line break; the one accepted form has neither (R35)
              "http://127.0.\t0.1:", "http://pro\nxy:", "http://pro\r\nxy:/ba\tse", "http://127.0.0.1:\n")
    for u, g in zip(wrongs, fix11_probe([up(u) for u in wrongs])):
        check(ran(g) and fail_row(g, "cannot reach") and not g["--check"]["dials"] and not g["--check --json"]["dials"],
              f"upstream {u!r}: every verb runs; --check, plain and --json, is a fail row and dials nothing", str(g)[:500])
        check(g.get("status") == 502 and g.get("dials") == [] and "unreachable" in g.get("body", ""),
              f"upstream {u!r}: a Claude model's request is a 502 that dials nothing", str(g)[-400:])
    g = fix11_probe([up("")])[0]
    want = [S, "api.anthropic.com", 443]
    check(ran(g) and fail_row(g, "unreachable") and [g[v]["dials"] for v in verbs[:2]] == [[want]] * 2 and g.get("dials") == [want],
          "upstream '': the default, asked for by --check and a request (held), no traceback", str(g)[:500])
    # a server that answers, and not in HTTP: no word of the url is wrong
    s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(8)

    def rubbish():
        while True:
            try:
                c, _ = s.accept()
            except OSError:
                return
            with c:
                c.recv(65536)
                c.sendall(b"made-up: not http\r\n")

    threading.Thread(target=rubbish, daemon=True).start()
    sp = s.getsockname()[1]
    g = fix11_probe([up(f"http://127.0.0.1:{sp}", allow=[sp])])[0]
    check(ran(g) and fail_row(g, "gave no HTTP answer") and g.get("status") == 502,
          "an upstream that answers and speaks no HTTP: --check is a fail row with no traceback", str(g)[:500])
    s.close()
    # the real process: the router serves, as with a wrong port, and a Claude model's request is a 502
    state = tempfile.mkdtemp(prefix="agentroute-fix11-")
    e = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTROUTE_", "XDG_CONFIG_HOME"))}
    e.update(AGENTROUTE_STATE_DIR=state, AGENTROUTE_LOG=state + "/requests.jsonl", AGENTROUTE_PING_AFTER_S="0",
             AGENTROUTE_BACKENDS=table, AGENTROUTE_UPSTREAM="http://[::1", AGENTROUTE_LISTEN=f"127.0.0.1:{free_port()}")
    proc, port = reach_serve(e)
    try:
        st, _, data = reach_post(port, "claude-opus-4")
    except (OSError, http.client.HTTPException) as exc:
        st, data = repr(exc), b""
    reach_stop(proc)
    check(st == 502 and b"unreachable" in data, "upstream 'http://[::1': --serve serves, a Claude model's request is a 502",
          f"{st} {data[:200]!r}")


def fix11_probe(cases: list) -> list:
    """FIX11_PROBE's answer for each case; each case's env has its own state folder and port."""
    for c in cases:
        state = tempfile.mkdtemp(prefix="agentroute-fix11-")
        c["env"] = dict({"AGENTROUTE_STATE_DIR": state, "AGENTROUTE_LOG": state + "/requests.jsonl",
                         "AGENTROUTE_PING_AFTER_S": "0", "AGENTROUTE_LISTEN": f"127.0.0.1:{free_port()}"}, **c["env"])
    e = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTROUTE_", "XDG_CONFIG_HOME"))}
    r = subprocess.run([PY, "-c", FIX11_PROBE, str(ROUTER), json.dumps(cases)], env=e,
                       capture_output=True, text=True, timeout=scaled(60))
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        print("  probe: " + (r.stdout + r.stderr)[-600:])
        return [{} for _ in cases]


def host_echo_stub():
    """An upstream that answers 200, or a 400 whose body repeats the `host` header it was sent."""
    class HostEcho(Stub):
        seen: list = []

        def do_POST(self):
            self.rfile.read(int(self.headers.get("content-length") or 0))
            host = self.headers.get("host")
            type(self).seen.append((self.path, host, self.headers.get("authorization")))
            bad = "made-up-echo" in self.path
            data = json.dumps({"type": "error", "error": {"type": "invalid_request_error", "message": f"for {host}"}}
                              if bad else {"ok": True}).encode()
            self.send_response(400 if bad else 200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_HEAD(self):
            type(self).seen.append((self.path, self.headers.get("host"), self.headers.get("authorization")))
            self.send_response(200)
            self.send_header("content-length", "0")
            self.end_headers()

    return HostEcho


def fix12_checks() -> None:
    pp, sp = free_port(), free_port()
    table = json.dumps({"default": {"kind": "endpoint", "url": f"http://127.0.0.1:{pp}", "model": "made-up-one"}})
    stub = host_echo_stub()
    start(stub, sp)
    H, S, secret = "HTTPConnection", "HTTPSConnection", "made-up-pw-77"
    both = ("--check", "--check --json")

    def up(u, **env):
        return {"env": dict({"AGENTROUTE_UPSTREAM": u, "AGENTROUTE_BACKENDS": table}, **env), "provider": pp, "allow": [sp]}

    def ran(g):
        return (g.get("load") == "" and all(v in g and not g[v]["raised"] and "Traceback" not in g[v]["out"] + g[v]["err"]
                                            for v in both + ("--local-default", "--version")))

    def rows_of(g, what):
        """The state and words of the rows named `what`: --check --json's, where the plain form has the same words."""
        try:
            x = [r for r in json.loads(g["--check --json"]["out"])["rows"] if r["what"] == what]
        except (ValueError, KeyError):
            return []
        flat = "".join(g["--check"]["out"].split())
        return [(r["state"], r["detail"]) for r in x if "".join(r["detail"].split()) in flat]

    def said(c, g):
        """All the router wrote: both forms of --check, the answer and the ledger."""
        log = pathlib.Path(c["env"]["AGENTROUTE_LOG"])
        return "".join(g.get(v, {}).get(k, "") for v in both for k in ("out", "err")) + g.get("body", "") + (
            log.read_text(encoding="utf-8") if log.exists() else "")

    def serve_once(u, drop=(), **env):
        """--serve as a whole process, with one Claude model's request: (status, body, its output, pid file left, the ledger)."""
        state = pathlib.Path(tempfile.mkdtemp(prefix="agentroute-fix12-"))
        e = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTROUTE_", "XDG_CONFIG_HOME")) and k not in drop}
        e.update(AGENTROUTE_STATE_DIR=str(state), AGENTROUTE_LOG=str(state / "requests.jsonl"), AGENTROUTE_PING_AFTER_S="0",
                 AGENTROUTE_BACKENDS=table, AGENTROUTE_UPSTREAM=u, AGENTROUTE_LISTEN=f"127.0.0.1:{free_port()}")
        e.update(env)
        proc, port = reach_serve(e)
        try:
            st, _, data = reach_post(port, "claude-opus-4", headers={"Authorization": "Bearer made-up-session-0041"})
        except (OSError, http.client.HTTPException) as exc:
            st, data = repr(exc), b""
        out = reach_stop(proc)
        log = state / "requests.jsonl"
        return st, data.decode("utf-8", "replace"), out, (state / "agentroute.pid").exists(), log.read_text() if log.exists() else ""

    print("== fix12 Y1: the upstream's address has one form; any other is refused, and nothing is dialled ==")
    q = sp
    none = (  # a kind, and an address of it
        ("no host, a doubled separator", f"http://://127.0.0.1:{q}"), ("the same, https", "https://://h"),
        ("no host, a user name's @", "http://@:1"), ("no host, a path", "http:///h"), ("no host, three slashes", f"http:///127.0.0.1:{q}"),
        ("no host, a port", f"http://:{q}"), ("a port of 0", "http://127.0.0.1:0"), ("a port of 00", "http://127.0.0.1:00"),
        ("a port of 65536", "http://127.0.0.1:65536"), ("a port of letters", "http://127.0.0.1:x"),
        ("a port with letters after it", f"http://127.0.0.1:{q}x"), ("a port with a +", f"http://127.0.0.1:+{q}"),
        ("a port with a -", f"http://127.0.0.1:-{q}"), ("a port with a space before it", f"http://127.0.0.1: {q}"),
        ("a port with a space after it", f"http://127.0.0.1:{q} "), ("a port with a _", f"http://127.0.0.1:{q}_0"),
        ("a doubled colon", f"http://127.0.0.1::{q}"), ("two ports", f"http://127.0.0.1:{q}:9"),
        ("a port in other digits", "http://127.0.0.1:\u0661"), ("a host with a space", f"http://127.0.0.1 :{q}"),
        ("a host that is not ASCII", "http://\u4e16\u754c.invalid"), ("a host with a %", "http://%31"),
        ("an empty bracket", "http://[]"), ("a bracket that holds no IPv6 address", f"http://[127.0.0.1]:{q}"),
        ("a bracket with a zone", f"http://[::1%lo0]:{q}"), ("text after a bracket", f"http://[::1]x:{q}"),
        ("a doubled @", f"http://a@b@127.0.0.1:{q}"), ("a \\ before the @", f"http://x.invalid\\@127.0.0.1:{q}"),
        ("a \\ after the port", f"http://127.0.0.1:{q}\\@x.invalid"), ("a user name left empty", f"http://:x@127.0.0.1:{q}"),
        ("a scheme whose s is not ASCII", f"http\u017f://127.0.0.1:{q}"), ("a line end after the path", f"http://127.0.0.1:{q}/a\n"),
        # the rest of review 8's odd ones
        ("odd", f"https://://127.0.0.1:{q}"), ("odd", f"http://://127.0.0.1:{q}/v"), ("odd", f"http://:///127.0.0.1:{q}"),
        ("odd", "https://://gateway.invalid"), ("odd", "http://:/x"), ("odd", "http://u:pw@:"), ("odd", "http://u@"), ("odd", "http:"),
        ("odd", "http:/"), ("odd", "https:///x"), ("odd", "https"), ("odd", "://h"), ("odd", ":"), ("odd", f"https+x://127.0.0.1:{q}"),
        ("odd", f"ws://127.0.0.1:{q}"), ("odd", f"http s://127.0.0.1:{q}"), ("odd", f" http://127.0.0.1:{q}"),
        ("odd", f"\thttp://127.0.0.1:{q}"), ("odd", f"ht\ntp://127.0.0.1:{q}"), ("odd", f"\u00a0http://127.0.0.1:{q}"),
        ("odd", f"http;//127.0.0.1:{q}"), ("odd", f"http:/127.0.0.1:{q}"), ("odd", f"http:\\\\127.0.0.1:{q}"),
        ("odd", "http://[::1]]"), ("odd", "http://]"), ("odd", "http://[]:"), ("odd", "http://\u2100.invalid"),
        ("odd", f"http://127.0.0.1:{q}/\x01"), ("odd", f"http://127.0.0.1:{q}/\x85"), ("odd", f"http://127.0.0.1:{q}/\u2028"),
        ("odd", f"http://u\udcff@127.0.0.1:{q}"), ("odd", "http://127.0.0.1:" + "9" * 5000))
    stub.seen.clear()
    for (kind, u), g in zip(none, fix11_probe([up(u) for _, u in none])):
        x = rows_of(g, "upstream")
        check(ran(g) and all(g[v]["rc"] == 1 and not g[v]["dials"] for v in both) and len(x) == 1 and x[0][0] == "fail"
              and "cannot reach" in x[0][1] and "AGENTROUTE_UPSTREAM" in x[0][1] and g.get("status") == 502 and g.get("dials") == []
              and "AGENTROUTE_UPSTREAM" in g.get("body", ""),
              f"upstream {u[:60]!r} ({kind}): a fail row and a 502 that name the variable, and nothing is dialled", str(g)[:400])
    check(not stub.seen, "the stub those addresses name got no request and no session credential", str(stub.seen)[:300])

    print("== fix12 Y1, Y5: an accepted address is dialled at the host and port it writes, under its scheme ==")
    p6 = free_port()
    good = (  # the address, the connection, the path and the host header of a request
        (f"http://http://127.0.0.1:{q}", [H, "http", 80], f"//127.0.0.1:{q}", "http"),
        ("http://h//h2", [H, "h", 80], "//h2", "h"), ("http://gw.invalid://x", [H, "gw.invalid", 80], "//x", "gw.invalid"),
        ("http://a..invalid", [H, "a..invalid", 80], "", "a..invalid"),
        (f"http://127.0.0.1:0{q}", [H, "127.0.0.1", q], "", f"127.0.0.1:0{q}"),
        (f"http://127.0.0.1:{q}/a:9/a@b/a%20b;v=1//", [H, "127.0.0.1", q], "/a:9/a@b/a%20b;v=1", f"127.0.0.1:{q}"),
        (f"HTTP://127.0.0.1:{q}", [H, "127.0.0.1", q], "", f"127.0.0.1:{q}"),
        (f"HtTp://LOCALHOST:{q}/CaSe/", [H, "localhost", q], "/CaSe", f"LOCALHOST:{q}"),
        ("http://127.0.0.1:/base", [H, "127.0.0.1", 80], "/base", "127.0.0.1"),
        ("HTTPS://API.example.invalid/gw/", [S, "api.example.invalid", 443], "/gw", "API.example.invalid"),
        ("HTTPS://GW.invalid:", [S, "gw.invalid", 443], "", "GW.invalid"), ("HtTpS://gw.invalid:65535", [S, "gw.invalid", 65535], "", "gw.invalid:65535"),
        ("https://[2001:DB8::1]:/x", [S, "2001:db8::1", 443], "/x", "[2001:DB8::1]"), (f"http://[::1]:{p6}/", [H, "::1", p6], "", f"[::1]:{p6}"))
    for (u, want, path, host), g in zip(good, fix11_probe([up(u) for u, *_ in good])):
        check(ran(g) and [g[v]["dials"] for v in both] == [[want]] * 2 and g.get("dials") == [want],
              f"upstream {u!r}: --check and a request ask {want[0]} for {want[1]} port {want[2]}, and no other", str(g)[:500])
        check([g[v].get("asked") for v in both] == [[["HEAD", path + "/api/hello", host]]] * 2 and
              g.get("asked") == [["POST", path + "/v1/messages", host]],
              f"upstream {u!r}: --check asks for {path}/api/hello, a request for {path}/v1/messages, the host header {host}",
              str([g.get(v, {}).get("asked") for v in both] + [g.get("asked")])[:400])
        if want[2] == q:
            check(g.get("status") == 200 and rows_of(g, "upstream")[:1] and rows_of(g, "upstream")[0][0] == "ok",
                  f"upstream {u!r}: served, a 200", str(g)[:400])

    print("== fix12 Y2: --serve comes up and answers for an upstream with a byte that is not UTF-8 ==")
    for label, drop, loc in (("LANG=en_US.UTF-8", (), {"LANG": "en_US.UTF-8"}), ("no locale", ("LANG",), {})):
        stub.seen.clear()
        st, body, out, left, _ = serve_once(f"http://127.0.0.1:{q}/a\udcff", drop=drop + ("LC_ALL", "LC_CTYPE"), **loc)
        check(st == 502 and "AGENTROUTE_UPSTREAM" in body and "Traceback" not in out and "agentroute 0" in out and not left and not stub.seen,
              f"{label}: the whole process serves, a Claude model's request is a 502, and no pid file stays", f"{st} {body[:200]} {left} {out[-400:]}")

    # an end in the start line itself (a log path this output cannot encode, as that upstream once was)
    state = pathlib.Path(tempfile.mkdtemp(prefix="agentroute-fix12-"))
    e = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTROUTE_", "XDG_CONFIG_HOME"))}
    e.update(AGENTROUTE_STATE_DIR=str(state), AGENTROUTE_LOG=str(state / "log-\u4e16"), AGENTROUTE_BACKENDS=table, PYTHONIOENCODING="ascii",
             AGENTROUTE_UPSTREAM=f"http://127.0.0.1:{q}", AGENTROUTE_LISTEN=f"127.0.0.1:{free_port()}")
    argv, e = router_cmd(e, "--serve")
    r = subprocess.run(argv, env=e, capture_output=True, text=True, timeout=scaled(10))
    check(r.returncode == 1 and not (state / "agentroute.pid").exists(), "a --serve that ends at its start line leaves no pid file", r.stderr[-300:])

    print("== fix12 Y3: nothing the router writes holds a password of the upstream ==")
    refused = (f"u:{secret}@127.0.0.1:{q}", f"http:/u:{secret}@127.0.0.1:{q}", f"htps://u:{secret}@127.0.0.1:{q}",
               f"//u:{secret}@127.0.0.1:{q}", f"http://u:{secret}@127.0.0.1:99999", f"http://u:{secret}@[::1", f"http://u:{secret}@:",
               f"http://u:{secret}@", f"http://u:{secret}", f"http://u:a@{secret}@127.0.0.1:{q}", f"http://u:a/{secret}@127.0.0.1:{q}",
               f"http://u:{secret} @127.0.0.1:{q}", f"http://u:{secret}@127.0.0.1:{q}/a b", f"http://u:{secret}\\@127.0.0.1:{q}",
               f"http://u:{secret}@127.0.0.1:{q}?q=1", f"http://u:a?{secret}@127.0.0.1:{q}", f"http://u:a#{secret}@127.0.0.1:{q}")
    cases = [up(u) for u in refused]
    for u, c, g in zip(refused, cases, fix11_probe(cases)):
        words = said(c, g)
        check(ran(g) and g.get("status") == 502 and g.get("dials") == [] and secret not in words and "127.0.0.1:%d" % q not in words
              and "AGENTROUTE_UPSTREAM" in words,
              f"upstream {u!r}: refused; --check, its --json, the 502 and the ledger name the variable, no part of the address", words[-500:])
    for u in (f"htps://u:{secret}@127.0.0.1:{q}", f"http://u:{secret}@127.0.0.1:{q}/p"):
        st, body, out, _, log = serve_once(u)
        check(st == 502 and secret not in body + out + log and "upstream=refused (AGENTROUTE_UPSTREAM" in out and f"127.0.0.1:{q}" not in out,
              f"upstream {u!r}, --serve: refused; the start line, the 502 and the ledger hold no part of it", f"{st} {out[-400:]} {log}")
    g = fix11_probe([dict(up(u, AGENTROUTE_LISTEN=f"127.0.0.1:{free_port()}"), verbs=[["--serve"]])
                     for u in (f"http://127.0.0.1:{q}/?k={secret}",)])[0].get("--serve", {})
    check(g.get("rc") == 2 and "query or a fragment" in g.get("err", "") and secret not in g["out"] + g["err"],
          "an upstream with a query: --serve refuses, exit 2, without the query", str(g)[:400])

    print("== fix12 Y4: a listen address with no host, no port or a wrong port ==")
    p = free_port()
    bad = (f":{p}", "127.0.0.1", "127.0.0.1:", "127.0.0.1:x", "127.0.0.1:65536", "[::1", "[::1]", "127.0.0.1:-1", f"http://127.0.0.1:{p}",
           f"\u4e16:{p}", f"127.0.0.1\udcff:{p}", ":", f"127.0.0.1:{p}:",
           # brief 13 U4: IPv6 is refused before a socket is made; a port is ASCII digits alone
           f"[::1]:{p}", f"::1:{p}", f"127.0.0.1:\u0660{p}", f"127.0.0.1: {p}", f"127.0.0.1:+{p}", f"127.0.0.1:{p}\n", f"127.0.0.1:{p} ")
    verbs = [["--check"], ["--check", "--json"], ["--serve"]]
    for a, g in zip(bad, fix11_probe([dict(up(f"http://127.0.0.1:{q}", AGENTROUTE_LISTEN=a), verbs=verbs) for a in bad])):
        x, s = rows_of(g, "router"), g.get("--serve", {})
        fault = x[0][1].partition("AGENTROUTE_LISTEN ")[2] if x else ""
        check(all(g.get(v, {}).get("rc") == 1 and not g[v]["raised"] for v in both) and len(x) == 1 and x[0][0] == "fail"
              and "Traceback" not in str(g) and all(g[v]["dials"] == [[H, "127.0.0.1", q]] for v in both),
              f"AGENTROUTE_LISTEN={a!r}: --check, plain and --json, is a fail row with no traceback, and asks no router", str(g)[:500])
        check(s.get("rc") == 2 and not s["raised"] and bool(fault) and "".join(fault.split()) in "".join(s["err"].split()),
              f"AGENTROUTE_LISTEN={a!r}: --serve refuses with the same words, exit 2", f"{fault!r} {s}"[:500])
    wide = (f"0.0.0.0:{p}", f"[::]:{p}", f"*:{p}", f"gw.invalid:{p}")
    for a, g in zip(wide, fix11_probe([dict(up(f"http://127.0.0.1:{q}", AGENTROUTE_LISTEN=a), verbs=verbs[2:]) for a in wide])):
        check(g.get("--serve", {}).get("rc") == 2, f"AGENTROUTE_LISTEN={a!r}: --serve never opens there, exit 2", str(g)[:400])
    asks = ((f"localhost:{p}", [H, "127.0.0.1", p]), (f"LocalHost:{p}", [H, "127.0.0.1", p]), ("127.0.0.1:0", None))
    for (a, want), g in zip(asks, fix11_probe([dict(up(f"http://127.0.0.1:{q}", AGENTROUTE_LISTEN=a), verbs=verbs[:2]) for a, _ in asks])):
        x = rows_of(g, "router")
        check(all(g.get(v, {}).get("dials") == ([want] if want else []) + [[H, "127.0.0.1", q]] and not g[v]["raised"] for v in both)
              and len(x) == 1 and x[0][0] == "fail",
              f"AGENTROUTE_LISTEN={a!r}: --check asks for {want and want[1:]}, a fail row while nothing answers", str(g)[:500])
    # a name the resolver cannot encode: it raises before anything is asked of the network
    e = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTROUTE_", "XDG_CONFIG_HOME"))}
    e.update(AGENTROUTE_STATE_DIR=tempfile.mkdtemp(prefix="agentroute-fix12-"), AGENTROUTE_BACKENDS=table,
             AGENTROUTE_UPSTREAM=f"http://a..invalid:{p}", AGENTROUTE_LISTEN=f"a..invalid:{p}")
    for r in (reach_check(e), reach_check(e, as_json=True)):
        check(r.returncode == 1 and "Traceback" not in r.stderr and secret not in r.stdout + r.stderr
              and "".join(r.stdout.split()).count("cannotreachhttp://a..invalid:%d:" % p) == 2,
              "a listen address and an upstream whose name has an empty label: two fail rows, no traceback", (r.stdout + r.stderr)[-500:])
    st, _, out, _, _ = serve_once(f"http://127.0.0.1:{q}", AGENTROUTE_LISTEN=f"localhost:{free_port()}")
    check(st == 200 and "on http://127.0.0.1:" in out, "AGENTROUTE_LISTEN=localhost:<port>: --serve serves, and opens 127.0.0.1", f"{st} {out[-300:]}")
    e = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTROUTE_", "XDG_CONFIG_HOME"))}
    state = tempfile.mkdtemp(prefix="agentroute-fix12-")
    e.update(AGENTROUTE_STATE_DIR=state, AGENTROUTE_LOG=state + "/requests.jsonl", AGENTROUTE_BACKENDS=table,
             AGENTROUTE_UPSTREAM=f"http://127.0.0.1:{q}", AGENTROUTE_LISTEN="127.0.0.1:0")
    argv, e = router_cmd(e, "--serve")
    proc = subprocess.Popen(argv, env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    ROUTERS.append(proc)
    line = proc.stdout.readline().decode("utf-8", "replace")
    check("on http://127.0.0.1:0 " in line and proc.poll() is None, "AGENTROUTE_LISTEN=127.0.0.1:0: --serve takes a port of the system's, as today", line)
    reach_stop(proc)

def fix13_checks() -> None:
    """Brief 13: no login in an address (U1), no query behind any host (U2), no library's own words
    (U3), an address that ends in a line break or a space (U5); the listen address (U4) is fix12's Y4."""
    pp, q, at = free_port(), free_port(), "@"
    pw, name, key, hdr = "made" + "-up-pw-13", "made" + "-up-name-13", "made" + "-up-key-13", "made" + "-up-hdr-13"
    table = json.dumps({"default": {"kind": "endpoint", "url": f"http://127.0.0.1:{pp}", "model": "made-up-one"}})
    verbs = ("--check", "--check --json")

    def login(who, rest):           # built from parts: no text of this file reads as an address
        return who + at + rest

    def up(u, **env):
        return {"env": dict({"AGENTROUTE_UPSTREAM": u, "AGENTROUTE_BACKENDS": table}, **env), "provider": pp}

    def ran(g):
        return g.get("load") == "" and "Traceback" not in json.dumps(g) and all(v in g and not g[v]["raised"] for v in verbs)

    def said(c, g):
        log = pathlib.Path(c["env"]["AGENTROUTE_LOG"])
        return "".join(g.get(v, {}).get(k, "") for v in verbs for k in ("out", "err")) + g.get("body", "") + (
            log.read_text(encoding="utf-8") if log.exists() else "")

    def upstream_row(g):
        try:
            return [r["detail"] for r in json.loads(g["--check --json"]["out"])["rows"] if r["what"] == "upstream"]
        except (ValueError, KeyError):
            return []

    print("== fix13 U1: an upstream with a login is refused; the words say why and repeat none of it ==")
    hp = f"127.0.0.1:{q}"
    logins = (("a name and a password", login(name + ":" + pw, hp)), ("a name alone", login(name, hp)),
              ("a password alone", login(":" + pw, hp)), ("an empty password", login(name + ":", hp)),
              ("an empty login", login("", hp)), ("an empty name and password", login(":", hp)),
              ("a password with a quote", login(name + ":" + pw + '"x', hp)), ("a password with %40", login(name + ":" + pw + "%40x", hp)),
              ("a password with a raw @", login(name + ":" + pw, login("x", hp))))
    texts = [(k, "http://" + w + "/p") for k, w in logins] + [("https and a name", "https://" + login(name + ":" + pw, "gw.invalid"))]
    cases = [up(u) for _, u in texts]
    for (kind, u), c, g in zip(texts, cases, fix11_probe(cases)):
        words, rows = said(c, g), upstream_row(g)
        check(ran(g) and g.get("status") == 502 and g.get("dials") == [] and all(not g[v]["dials"] for v in verbs)
              and len(rows) == 1 and "a login does not belong in the address" in rows[0]
              and "a login does not belong in the address" in g.get("body", "")
              and not any(x in words for x in (pw, name, hp, "gw.invalid")),
              f"upstream with {kind}: a fail row and a 502 that say a login does not belong there, nothing dialled, no part repeated", words[-500:])

    print("== fix13 U1: a provider's url with a login is a misdeclared entry that names credential_env ==")
    urls = ["http://" + login(name + ":" + pw, f"127.0.0.1:{pp}"), "http://" + login(name, f"127.0.0.1:{pp}/p"),
            "http://" + login(":" + pw, "h.invalid"), "https://" + login("", "h.invalid"), "http://" + login(name + ":" + pw, "127.0.0.1:x"),
            "http://" + login(name + ":" + pw, "127.0.0.1:99999"), "http://" + login(name + ":" + pw, "[::1"),
            "http://" + login(name + ":" + pw, "127.0.0.1:1/a b")]
    reader = ("import json, sys; sys.path.insert(0, sys.argv[1]); import agents_providers as p; "
              "print(json.dumps([p.entry_faults({'kind': 'endpoint', 'url': u, 'model': 'm'}, {}) for u in json.loads(sys.argv[2])]))")
    r = subprocess.run([PY, "-c", reader, str(ROUTER.parent), json.dumps(urls + ["http://u:99/x" + at + "h.invalid"])],
                       capture_output=True, text=True, timeout=scaled(30))
    try:
        got = json.loads(r.stdout)
    except ValueError:
        got = [[]] * (len(urls) + 1)
    for u, f in zip(urls, got):
        check(any("credential_env" in x and "user information" in x for x in f) and not any(pw in x or name in x for x in f),
              f"provider url {u.replace(pw, '<pw>').replace(name, '<name>')!r}: misdeclared, the words name credential_env", str(f) + r.stderr[-300:])
    check(not any("credential_env" in x for x in got[-1]), "a url whose @ is in its path holds no login", str(got[-1]))

    print("== fix13 U2, U5: no query behind any host, and an end of a line or a space, under each interpreter ==")
    reader = ("import importlib.machinery, importlib.util, json, sys; "
              "l = importlib.machinery.SourceFileLoader('r13', sys.argv[1]); "
              "m = importlib.util.module_from_spec(importlib.util.spec_from_loader('r13', l)); l.exec_module(m); "
              "print(json.dumps([m.route_config.read_upstream(t).fault for t in json.loads(sys.argv[2])]))")
    queries = ["http://[::ffff:127.0.0.01]:8080/a?q=1", "http://[00001::]/a#f", "http://[::1]/a?q=1", "http://h.invalid/a?"]
    ends = ["http://127.0.0.1:8080\n", "http://127.0.0.1:8080/\n", "http://127.0.0.1:8080 ", "http://h.invalid/a\r\n", "https://h.invalid/ "]
    pys = [PY] + sorted({str(x) for x in [shutil.which("python3.12")] + sorted(pathlib.Path.home().glob(
        ".local/share/uv/python/cpython-3.12*/bin/python3.12")) if x})[:1]
    e = {k: v for k, v in os.environ.items() if not k.startswith(("AGENTROUTE_", "XDG_CONFIG_HOME"))}
    e.update(AGENTROUTE_STATE_DIR=tempfile.mkdtemp(prefix="agentroute-fix13-"), AGENTROUTE_BACKENDS=table)
    for py in pys:
        r = subprocess.run([py, "-c", reader, str(ROUTER), json.dumps(queries + ends)], env=e, capture_output=True, text=True, timeout=scaled(30))
        try:
            got = json.loads(r.stdout)
        except ValueError:
            got = [""] * (len(queries) + len(ends))
        for t, f in zip(queries, got):
            check(bool(f), f"{os.path.basename(py)}: upstream {t!r} is refused", repr(f) + r.stderr[-300:])
        for t, f in zip(ends, got[len(queries):]):
            check("ends in a line break or a space" in f, f"{os.path.basename(py)}: upstream {t!r} is refused, and the words say it ends so", repr(f))

    print("== fix13 U3: no library's own words reach a client, the ledger or --check ==")
    ptable = json.dumps({"default": {"kind": "endpoint", "url": f"http://127.0.0.1:{pp}", "model": "made-up-one",
                                     "credential_env": "T13_KEY", "headers_env": {"x-made-up": "T13_HDR"}}})
    plant = f"{key} {hdr} planted.invalid made-up-library-words"
    kinds = (("refused", "ConnectionRefusedError", "ECONNREFUSED"), ("name", "gaierror", "EAI_NONAME"),
             ("cert", "SSLCertVerificationError", "verify code 62"), ("answer", "BadStatusLine", "BadStatusLine"))
    rows = [(k, kind, code, target, model) for k, kind, code in kinds
            for target, model in (("upstream", "claude-opus-4"), ("provider", "local/default"))]
    cases = [dict(up(f"http://127.0.0.1:{q}", AGENTROUTE_BACKENDS=ptable, T13_KEY=key, T13_HDR=hdr), model=model, plant=plant, **{"raise": k})
             for k, _, _, _, model in rows]
    raw = socket.socket()
    raw.bind(("127.0.0.1", 0))
    raw.listen(16)
    rp = raw.getsockname()[1]

    def answer():
        while True:
            try:
                c, _ = raw.accept()
            except OSError:
                return
            with c:
                try:
                    c.recv(65536)
                    c.sendall(f"{key} {hdr} made-up-not-http\r\n\r\n".encode())
                except OSError:
                    pass
    threading.Thread(target=answer, daemon=True).start()
    real = json.dumps({"default": {"kind": "endpoint", "url": f"http://127.0.0.1:{rp}", "model": "made-up-one",
                                   "credential_env": "T13_KEY", "headers_env": {"x-made-up": "T13_HDR"}}})
    rows += [("a real answer", "BadStatusLine", "BadStatusLine", "upstream", "claude-opus-4"),
             ("a real answer", "BadStatusLine", "BadStatusLine", "provider", "local/default")]
    cases += [dict(up(f"http://127.0.0.1:{rp}", T13_KEY=key, T13_HDR=hdr), allow=[rp]),
              dict(up(f"http://127.0.0.1:{q}", AGENTROUTE_BACKENDS=real, T13_KEY=key, T13_HDR=hdr), provider=rp, allow=[rp], model="local/default")]
    for (k, kind, code, target, _), c, g in zip(rows, cases, fix11_probe(cases)):
        words = said(c, g)
        check(ran(g) and g.get("status") == 502 and kind in g.get("body", "") and code in g.get("body", "")
              and kind in words and code in g.get("--check", {}).get("out", "")
              and not any(x in words for x in (key, hdr, "planted.invalid", "made-up-library-words", "made-up-not-http")),
              f"{k}, at the {target}: the 502, the ledger and --check give the router's words, {kind} and {code}, and none of the library's",
              words[-600:])
    raw.close()


def _quiet_post(p, model):
    try:
        reach_post(p, model)
    except (OSError, http.client.HTTPException):
        pass


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(128 + signal.SIGTERM))
    try:
        rc = main()
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)   # a second TERM must not cut the cleanup short
        stop_routers()
    sys.exit(rc)
