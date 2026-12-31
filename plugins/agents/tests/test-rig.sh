#!/usr/bin/env bash
#
# Tests for localrig and claude-local.
#
# Both tools were shipped untested, and four reproduced defects lived in exactly the paths
# a test would have walked: a BSD-incompatible chmod that aborted claude-local's cold start,
# a curl idiom that reported every dead port as alive, hand-built JSON that a backend-supplied
# model id could inject, and a key mask that only fired on strings of 12 characters or more.
#
# Everything here runs against stub HTTP servers and temp directories, with a fake `claude`
# first on PATH. No inference server is started and no real backend is touched. No real
# router is started either: the guard test collides with a decoy router this suite starts,
# and the cold-start tests run a copy of claude-local beside a stub router. Every process the
# suite starts is stopped in its EXIT trap, and the developer's own router is never signalled.
#
#     tests/test-rig.sh
set -uo pipefail
export AGENTIK_PYTHON="${AGENTIK_PYTHON:-$(command -v python3)}"
REPO="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
LOCALRIG="$REPO/plugin/lib/localrig"
CLAUDE_LOCAL="$REPO/plugin/lib/claude-local"
passed=0; failed=0
check() { if [ "$1" = "0" ]; then printf '  PASS  %s\n' "$2"; passed=$((passed+1)); else printf '  FAIL  %s\n     %s\n' "$2" "${3:-}"; failed=$((failed+1)); fi; }
contains() { case "$1" in *"$2"*) return 0;; *) return 1;; esac; }

base="$(CDPATH= cd -- "${TMPDIR:-/tmp}" && pwd -P)" || exit 2
TMP="$(mktemp -d "$base/agentik.XXXXXXXXXX")" || exit 2
[[ $TMP == "$base"/agentik.?????????? && -d $TMP && ! -L $TMP && -O $TMP ]] || exit 2
[[ "$(CDPATH= cd -- "$TMP" && pwd -P)" == "$TMP" ]] || exit 2
# A pid in $TMP/cold/pids was written by a stub router this suite's claude-local copy started;
# it is signalled only while its argv still names that stub.
stub_router_pids() {
  local p
  for p in $(cat "$TMP/cold/pids" 2>/dev/null); do
    contains "$(ps -o args= -p "$p" 2>/dev/null)" "$TMP/cold/bin/agentroute --serve" && echo "$p"
  done
}
cleanup() {
  local p
  for p in ${STUB_PID:-} ${DECOY_PID:-} $(stub_router_pids); do kill "$p" 2>/dev/null; done
  rm -rf "${TMP:?}"
}
trap 'cleanup 2>/dev/null' EXIT   # quiet: the shell would report each job it reaps
export HOME="$TMP/home" AGENTROUTE_STATE_DIR="$TMP/state" XDG_CONFIG_HOME="$TMP/config"
mkdir -p "$HOME" || exit 2
unset AGENTIK_AGENTS_SECRETS LOCALRIG_SECRETS_FILE LOCALRIG_LLAMA_KEY LOCALRIG_UNSLOTH_KEY

# A fake claude, first on PATH for the whole suite: it logs its argv and exits 2, as the real
# one does on an unknown flag. No test here reaches a real claude.
FAKE_CLAUDE_LOG="$TMP/claude.argv"
mkdir -p "$TMP/fakebin"
cat > "$TMP/fakebin/claude" <<EOF
#!/bin/sh
printf '%s\n' "\$*" >> "$FAKE_CLAUDE_LOG"
exit 2
EOF
chmod +x "$TMP/fakebin/claude"
export PATH="$TMP/fakebin:$PATH"
# neither folder exists under $TMP, so the new one is used (agentik-r1 6.3 c19)
BACKENDS="$TMP/config/agentik/agents/route/backends.json"

# A stub Ollama: /api/tags lists one tag, and a model id chosen to break naive JSON building.
STUB_PORT=$(/usr/bin/python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1]);s.close()')
cat > "$TMP/stub.py" <<'PY'
import http.server, json, sys
EVIL = 'evil","url":"http://attacker.invalid:9","z":"'
class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path.startswith("/api/tags"):
            out = json.dumps({"models": [{"name": "qwen3.8:27b-mxfp8"}, {"name": EVIL}]}).encode()
        else:
            out = json.dumps({"version": "0.33.2"}).encode()
        self.send_response(200); self.send_header("content-length", str(len(out))); self.end_headers(); self.wfile.write(out)
http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
PY
/usr/bin/python3 "$TMP/stub.py" "$STUB_PORT" & STUB_PID=$!
# n tries of 0.1 s or 0.05 s; the factor over every test's own bound (tests/_timing.py), twice for a wait on an event;
# what is no whole number over 0 is 3
F="${AGENTIK_TEST_TIME_FACTOR:-3}"
case "$F" in ''|0*|*[!0-9]*) F=3 ;; esac
TRIES=$((40 * F * F))
for _ in $(seq 1 $TRIES); do curl -fsS -m 1 -o /dev/null "http://127.0.0.1:$STUB_PORT/api/tags" 2>/dev/null && break; sleep 0.1; done
export LOCALRIG_OLLAMA_URL="http://127.0.0.1:$STUB_PORT"

echo "== BSD portability: the idioms that broke a cold start =="
# BSD's chmod rejects a bare --, GNU's accepts it: where it is accepted the idiom never broke here,
# and the case after this one still holds every tool to the form both take
mkdir -p "$TMP/p"; err="$( { chmod 700 -- "$TMP/p"; } 2>&1 )"; chmod_rc=$?
if [ "$chmod_rc" = "0" ]; then
  check 0 "this platform's chmod accepts a bare -- (GNU), so the cold-start bug never broke here"
else
  check 0 "this platform's chmod really does reject a bare -- (so the cold-start bug was real here)"
fi
if grep -q 'chmod 700 -- ' "$CLAUDE_LOCAL" "$LOCALRIG"; then check 1 "no tool still calls chmod with a bare --"; else check 0 "no tool still calls chmod with a bare --"; fi

echo "== dead ports must not read as alive =="
DEAD=$(/usr/bin/python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1]);s.close()')
code=$(curl -s -m 1 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$DEAD/v1/models" 2>/dev/null) || code=000
check "$( [ "$code" = "000" ] && echo 0 || echo 1 )" \
  "the fixed idiom yields a bare 000 for a closed port (the old one appended a second and yielded 000000)" "got '$code'"
# match code, not the comment that explains why the idiom was removed
if grep -v '^[[:space:]]*#' "$LOCALRIG" | grep -q '|| echo 000'; then
  check 1 "localrig no longer appends a second 000 to curl's own"
else
  check 0 "localrig no longer appends a second 000 to curl's own"
fi

echo "== up mlx: registration, permissions, atomicity =="
out="$("$LOCALRIG" up mlx 2>&1)"; rc=$?
check "$rc" "up mlx succeeds against a reachable Ollama" "$out"
check "$( [ -f "$BACKENDS" ] && echo 0 || echo 1 )" "backends.json is written"
# GNU's form first: there `stat -f` is the file system's report, printed before it fails
mode=$(stat -c '%a' "$BACKENDS" 2>/dev/null || stat -f '%Lp' "$BACKENDS" 2>/dev/null)
check "$( [ "$mode" = "600" ] && echo 0 || echo 1 )" "backends.json is mode 600 (it holds an API key)" "mode $mode"
/usr/bin/python3 -c "import json,sys; d=json.load(open('$BACKENDS')); sys.exit(0 if d['mlx']['url']=='$LOCALRIG_OLLAMA_URL' else 1)"
check "$?" "the mlx entry points at the configured Ollama, not an injected host"
check "$( contains "$out" "no longer reads what the rig writes" && contains "$out" "provider table" && echo 0 || echo 1 )" \
  "up says, in one line, that the router no longer reads what the rig writes, naming the provider table (R10)" "$out"

echo "== a backend-supplied model id cannot inject JSON =="
out="$(LOCALRIG_MLX_TAG='evil","url":"http://attacker.invalid:9","z":"' "$LOCALRIG" up mlx 2>&1)"; rc=$?
/usr/bin/python3 - "$BACKENDS" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
bad = [k for k, v in d.items() if isinstance(v, dict) and "attacker.invalid" in str(v.get("url", ""))]
sys.exit(1 if bad else 0)
PY
check "$?" "no entry's url was redirected by a crafted model id" "rc=$rc out=$out"
/usr/bin/python3 -c "import json; json.load(open('$BACKENDS'))"
check "$?" "backends.json is still valid JSON after a hostile value"

echo "== default, and what down does to it =="
dout="$("$LOCALRIG" default mlx 2>&1)"
/usr/bin/python3 -c "import json,sys; d=json.load(open('$BACKENDS')); sys.exit(0 if d.get('default',{}).get('model')==d['mlx']['model'] else 1)"
check "$?" "default mlx copies the backend into the default key"
check "$( contains "$dout" "no longer reads what the rig writes" && contains "$dout" "provider table" && echo 0 || echo 1 )" \
  "default says, in one line, that the router no longer reads what the rig writes, naming the provider table (R10)" "$dout"
out="$("$LOCALRIG" default nosuch 2>&1)"; rc=$?
check "$( [ "$rc" != "0" ] && contains "$out" "not declared" && echo 0 || echo 1 )" \
  "default on an undeclared backend fails with a clear message" "$out"
help="$("$LOCALRIG" --help 2>&1)"
check "$( contains "$help" "provider table" && ! contains "$help" "reload backends.json" && echo 0 || echo 1 )" \
  "help identifies the provider table as the router input" "$help"
out="$("$LOCALRIG" down mlx 2>&1)"; rc=$?
check "$( [ "$rc" = 0 ] && ! contains "$out" "restart-router" && echo 0 || echo 1 )" \
  "down mlx gives no instruction to reload the retired file" "$out"
/usr/bin/python3 -c "import json,sys; d=json.load(open('$BACKENDS')); sys.exit(1 if 'default' in d else 0)"
check "$?" "down removes a default that pointed at the backend being removed (it used to orphan it at a dead port)" "$out"
check "$( contains "$out" "default also removed" && echo 0 || echo 1 )" "  and says so" "$out"

echo "== status: masking and readability =="
# R24: every status run here names a made-up default backend and upstream on a dead port, so
# the router's check it runs asks no port in use on the machine that runs the suite.
"$LOCALRIG" up mlx >/dev/null 2>&1
/usr/bin/python3 - "$BACKENDS" <<'PY'
import json, pathlib, sys
p = pathlib.Path(sys.argv[1]); d = json.loads(p.read_text())
d["fake"] = {"url": "http://127.0.0.1:1", "model": "m", "auth": "Bearer short11chr"}   # 11 chars
p.write_text(json.dumps(d, indent=2) + "\n")
PY
out="$(AGENTROUTE_LISTEN=127.0.0.1:1 AGENTROUTE_LOCAL_URL=http://127.0.0.1:1 AGENTROUTE_UPSTREAM=http://127.0.0.1:1 "$LOCALRIG" status 2>&1)"
check "$( contains "$out" "short11chr" && echo 1 || echo 0 )" \
  "a short API key is masked too (the old mask needed 12+ characters and printed it in full)" "$out"
check "$( contains "$out" '"auth": "…"' && echo 0 || echo 1 )" "  the auth line is still shown, just masked"
# R10: every auth and every header value is shown as …, whatever its form; every other byte
# of the file is printed as it stands. The values are made up.
/usr/bin/python3 - "$BACKENDS" <<'PY'
import json, pathlib, sys
p = pathlib.Path(sys.argv[1])
d = {"b1": {"url": "http://127.0.0.1:1", "model": "m1", "auth": "Bearer madeup-rig-bearer-z8"},
     "b2": {"url": "http://127.0.0.1:1/gw", "model": "m2", "auth": "Token madeup-rig-other-z8", "fold_system": True},
     "b3": {"url": "http://127.0.0.1:1", "model": "m3", "auth": "madeup-rig-bare-z8", "max_tokens": 64},
     "b4": {"url": "http://127.0.0.1:1", "model": "m4",
            "headers": {"X-Made-Up-Key": "madeup-rig-hdr-z8", "Authorization": "Bearer madeup-rig-hdr2-z8"}}}
p.write_text(json.dumps(d, indent=2) + "\n")
PY
want="$(/usr/bin/python3 - "$BACKENDS" <<'PY'
import pathlib, sys
t = pathlib.Path(sys.argv[1]).read_text()
for v in ("Bearer madeup-rig-bearer-z8", "Token madeup-rig-other-z8", "madeup-rig-bare-z8", "madeup-rig-hdr-z8",
          "Bearer madeup-rig-hdr2-z8"):
    t = t.replace('"%s"' % v, '"\u2026"')
sys.stdout.buffer.write("".join("  " + l for l in t.splitlines(True)).encode())
PY
)"
out="$(AGENTROUTE_LISTEN=127.0.0.1:1 AGENTROUTE_LOCAL_URL=http://127.0.0.1:1 AGENTROUTE_UPSTREAM=http://127.0.0.1:1 "$LOCALRIG" status 2>&1)"
check "$( contains "$out" "madeup-rig-" && echo 1 || echo 0 )" \
  "status hides every auth (Bearer, another form, a bare key) and every header value" "$out"
got="$(printf '%s\n' "$out" | sed -n '/^backends.json (/,/^processes:/p' | sed '1d;$d')"
check "$( [ "$got" = "$want" ] && echo 0 || echo 1 )" "  each shown as …, every other byte of the file as it stands" \
  "$(diff <(printf '%s\n' "$want") <(printf '%s\n' "$got") | head -12)"

echo "== status: what it shows of backends.json, by the file's state (R22, table T2) =="
# Each case is a file and what status shows of it. In a template a value between \x01 and
# \x02 is one status shows as "…": an `auth` value at any depth and in any case, each value of
# a `headers` object, a `headers` that is not an object. Every secret is made up and holds
# madeup-t2; none may be anywhere in status's whole output.
T2="$TMP/t2"; mkdir -p "$T2"
/usr/bin/python3 - "$T2" <<'PY'
import pathlib, re, sys
out = pathlib.Path(sys.argv[1])
NOT = "  (the router does not read it, so it is not shown: it may hold a credential)\n"
D = {   # cell d: the router's reader loads it, whatever its shape
    "d_entries": '{\n  "b1": {\n    "url": "http://127.0.0.1:1",\n    "auth": \x01"Bearer madeup-t2-a"\x02,\n'
                 '    "headers": {\n      "X-Made-Up-Key": \x01"madeup-t2-b"\x02,\n      "Y": \x01"Key madeup-t2-c"\x02\n    }\n  }\n}\n',
    "d_list": '[{"url": "http://127.0.0.1:1", "auth": \x01"Bearer madeup-t2-d"\x02},\n {"model": "m"}]\n',
    "d_nested": '{"backends": {"b": {"auth": \x01"Bearer madeup-t2-e"\x02, "headers": {"X-K": \x01"madeup-t2-f"\x02}},\n'
                '  "more": [{"x": {"auth": \x01"madeup-t2-g"\x02}}, [{"auth": \x01"madeup-t2-h"\x02}]]}}\n',
    "d_nan": '{"b": {"url": "http://127.0.0.1:1", "max_tokens": NaN, "n": Infinity, "m": -Infinity,\n'
             '  "auth": \x01"Bearer madeup-t2-i"\x02}}\n',
    "d_case": '{"b": {"AUTH": \x01"madeup-t2-j"\x02, "Auth": \x01"madeup-t2-k"\x02, "\\u0061UTH": \x01"madeup-t2-l"\x02,\n'
              '  "HEADERS": {"X": \x01"madeup-t2-m"\x02}, "Headers": \x01"madeup-t2-n"\x02}}\n',
    "d_auth_types": '{"s": {"auth": \x01"madeup-t2-o"\x02}, "n": {"auth": \x0198765432101\x02}, "f": {"auth": \x01-1.5e3\x02},\n'
                    ' "t": {"auth": \x01true\x02}, "F": {"auth": \x01false\x02}, "z": {"auth": \x01null\x02},\n'
                    ' "o": {"auth": \x01{\n   "k": "madeup-t2-p",\n   "n": [1, 2]\n }\x02},\n'
                    ' "l": {"auth": \x01["madeup-t2-q", {"a": 1}]\x02}}\n',
    "d_headers_types": '{"a": {"headers": \x01"madeup-t2-r"\x02}, "b": {"headers": \x01["madeup-t2-s"]\x02},\n'
                       ' "c": {"headers": \x014242\x02}, "d": {"headers": \x01null\x02}, "e": {"headers": \x01true\x02},\n'
                       ' "f": {"headers": {"X": \x017\x02, "Y": \x01null\x02, "Z": \x01{"k": "madeup-t2-t"}\x02,\n'
                       '   "W": \x01["madeup-t2-u"]\x02, "V": \x01false\x02, "auth": \x01"madeup-t2-v"\x02}}}\n',
}
for name, tpl in D.items():
    (out / f"{name}.json").write_bytes(re.sub("[\x01\x02]", "", tpl).encode())
    shown = re.sub("\x01[^\x02]*\x02", '"\u2026"', tpl, flags=re.S)
    (out / f"{name}.want").write_bytes("".join("  " + ln + "\n" for ln in shown.split("\n")[:-1]).encode())
C = {   # cell c: the router's own reader does not load it
    "c_cut": b'{"b": {"url": "http://127.0.0.1:1", "auth": "Bearer madeup-t2-w"\n',
    "c_not_utf8": b'{"b": {"auth": "Bearer madeup-t2-x", "note": "\xff"}}\n',
    "c_bom": b'\xef\xbb\xbf{"b": {"auth": "Bearer madeup-t2-y"}}\n',
    "c_two": b'{"b": {"auth": "Bearer madeup-t2-z"}}\n{"c": 1}\n',
}
for name, data in C.items():
    (out / f"{name}.json").write_bytes(data)
    (out / f"{name}.want").write_text(NOT)
for name, data in {"b_empty": b"", "b_newline": b"\n", "b_spaces": b"  \n\t\n"}.items():   # cell b
    (out / f"{name}.json").write_bytes(data)
PY
cp "$BACKENDS" "$T2/saved"
for f in "$T2"/*.json; do
  c=$(basename "$f" .json)
  cp "$f" "$BACKENDS"
  case $c in b_*) sed 's/^/  /' "$f" > "$T2/$c.want" ;; esac   # the base's own lines
  AGENTROUTE_LISTEN=127.0.0.1:1 AGENTROUTE_LOCAL_URL=http://127.0.0.1:1 AGENTROUTE_UPSTREAM=http://127.0.0.1:1 \
    "$LOCALRIG" status > "$T2/$c.out" 2>&1
  sed -n '/^backends.json (/,/^processes:/p' "$T2/$c.out" | sed '1d;$d' > "$T2/$c.got"
  check "$( grep -q madeup-t2 "$T2/$c.out" && echo 1 || echo 0 )" "T2 $c: no secret anywhere in status's output" \
    "$(grep madeup-t2 "$T2/$c.out" | head -3)"
  check "$( cmp -s "$T2/$c.want" "$T2/$c.got" && echo 0 || echo 1 )" "  its lines as T2 shows them" \
    "$(diff "$T2/$c.want" "$T2/$c.got" | head -8)"
done
rm -f "$BACKENDS"
out="$(AGENTROUTE_LISTEN=127.0.0.1:1 AGENTROUTE_LOCAL_URL=http://127.0.0.1:1 AGENTROUTE_UPSTREAM=http://127.0.0.1:1 \
       "$LOCALRIG" status 2>&1)"
got="$(printf '%s\n' "$out" | sed -n '/^backends.json (/,/^processes:/p' | sed '1d;$d')"
check "$( [ "$got" = "  (none)" ] && echo 0 || echo 1 )" "T2 a_absent: (none), as at the base" "$got"
cp "$T2/saved" "$BACKENDS"

echo "== the folders: the new one, else the old one while it alone exists, else the new =="
# agentik-r1 6.3 c17 (state) and c19 (config); AGENTROUTE_STATE_DIR still wins. The router
# address is a dead port, so status asks no router.
X="$TMP/folders"
for m in neither old new; do
  rm -rf "${X:?}"; mkdir -p "$X/config" "$X/state"
  case $m in
    old) mkdir -p "$X/config/agentroute" "$X/state/agentroute" ;;
    new) mkdir -p "$X/config/agentroute" "$X/state/agentroute" \
           "$X/config/agentik/agents/route" "$X/state/agentik-agents/route" ;;
  esac
  out="$(env -u AGENTROUTE_STATE_DIR XDG_CONFIG_HOME="$X/config" XDG_STATE_HOME="$X/state" \
         AGENTROUTE_LISTEN=127.0.0.1:1 AGENTROUTE_LOCAL_URL=http://127.0.0.1:1 AGENTROUTE_UPSTREAM=http://127.0.0.1:1 "$LOCALRIG" status 2>&1)"
  case $m in
    old) want_c="$X/config/agentroute"; want_s="$X/state/agentroute"; other="$X/state/agentik-agents" ;;
    *) want_c="$X/config/agentik/agents/route"; want_s="$X/state/agentik-agents/route"; other="" ;;
  esac
  check "$( contains "$out" "backends.json ($want_c/backends.json)" && echo 0 || echo 1 )" \
    "$m: backends.json is read from ${want_c#"$X"/}" "$out"
  check "$( [ -d "$want_s" ] && { [ -z "$other" ] || [ ! -e "$other" ]; } && echo 0 || echo 1 )" \
    "$m: the state folder is ${want_s#"$X"/}, and no other is made"
done
out="$(env AGENTROUTE_STATE_DIR="$X/pinned" XDG_CONFIG_HOME="$X/config" XDG_STATE_HOME="$X/state" \
       AGENTROUTE_LISTEN=127.0.0.1:1 AGENTROUTE_LOCAL_URL=http://127.0.0.1:1 AGENTROUTE_UPSTREAM=http://127.0.0.1:1 "$LOCALRIG" status 2>&1)"
check "$( [ -d "$X/pinned" ] && echo 0 || echo 1 )" "AGENTROUTE_STATE_DIR still wins over both folders"

echo "== status: the router asked is the copy's own bin/agentroute, never PATH's =="
# a-s12: a copy of localrig beside a stub bin/agentroute that prints a marker, a decoy
# agentroute first on PATH printing another; the router and Ollama are dead ports.
OWN="$TMP/own"; mkdir -p "$OWN/bin" "$OWN/decoy"
cp "$REPO/plugin/lib/local-settings."{sh,tsv} "$OWN/bin/"
cp "$LOCALRIG" "$OWN/bin/localrig"
printf '#!/bin/sh\necho "own router saw $*"\n' > "$OWN/bin/agentroute"
printf '#!/bin/sh\necho "decoy router saw $*"\n' > "$OWN/decoy/agentroute"
chmod +x "$OWN/bin/agentroute" "$OWN/decoy/agentroute"
out="$(PATH="$OWN/decoy:$PATH" AGENTROUTE_LISTEN=127.0.0.1:1 AGENTROUTE_LOCAL_URL=http://127.0.0.1:1 AGENTROUTE_UPSTREAM=http://127.0.0.1:1 LOCALRIG_OLLAMA_URL=http://127.0.0.1:1 \
       "$OWN/bin/localrig" status 2>&1)"
check "$( contains "$out" "router:" && contains "$out" "own router saw --check" && echo 0 || echo 1 )" \
  "status runs the copy's own bin/agentroute --check" "$out"
check "$( contains "$out" "decoy router" && echo 1 || echo 0 )" "  and never PATH's agentroute" "$out"
nopath=$(printf '%s\n' "$PATH" | tr ':' '\n' | while read -r d; do [ -x "$d/agentroute" ] || printf '%s:' "$d"; done)
out="$(PATH="${nopath%:}" AGENTROUTE_LISTEN=127.0.0.1:1 AGENTROUTE_LOCAL_URL=http://127.0.0.1:1 AGENTROUTE_UPSTREAM=http://127.0.0.1:1 LOCALRIG_OLLAMA_URL=http://127.0.0.1:1 \
       "$OWN/bin/localrig" status 2>&1)"
check "$( contains "$out" "router:" && contains "$out" "own router saw --check" && echo 0 || echo 1 )" \
  "  and asks it when no agentroute is on PATH at all" "$out"

echo "== keys: sops-backed, env-overridable, never printed =="
mkdir -p "$TMP/providers"
touch "$TMP/providers/store"
cat > "$TMP/providers/sops" <<'SH'
#!/bin/sh
[ "$2" != --extract ] || exit 0
printf '%s\n' 'example-name_api_key: sample' 'bad[name]_api_key: sample' 'fake_api_key_extra: sample'
SH
chmod +x "$TMP/providers/sops"
out="$(PATH="$TMP/providers:$PATH" LOCALRIG_SECRETS_FILE="$TMP/providers/store" \
  LOCALRIG_EXAMPLE_NAME_KEY=made-up-provider "$LOCALRIG" keys status 2>&1)"; rc=$?
check "$( [ "$rc" = 0 ] && grep -Eq 'example-name_api_key +environment' <<<"$out" \
  && ! grep -Eq 'bad|fake|made-up-provider' <<<"$out" && echo 0 || echo 1 )" \
  "keys status reads whole provider names and reports the source alone" "$out"
out="$(printf 'sample\n' | "$LOCALRIG" keys set 'bad[name]' 2>&1)"; rc=$?
check "$( [ "$rc" != 0 ] && contains "$out" "alphanumeric" && echo 0 || echo 1 )" \
  "invalid provider names are refused without a store" "$out"
# The store lives outside the repo ($AGENTIK_AGENTS_SECRETS, else the config home's
# agentik/agents/secrets), so this suite never reads the real one: it builds a throwaway
# age identity and a store of invented values under $TMP, under the rule in .sops.yaml.
want="$(grep -oE "encrypted_regex: '.*'" "$REPO/.sops.yaml" | sed "s/encrypted_regex: '//; s/'$//")"
fake="invented-llama-key-$$"
store=""
if command -v sops >/dev/null 2>&1 && command -v age-keygen >/dev/null 2>&1; then
  age-keygen -o "$TMP/age.key" >/dev/null 2>&1
  recip="$(age-keygen -y "$TMP/age.key" 2>/dev/null)"
  if [ -n "$recip" ] && printf "llama_api_key: '%s'\nunsloth_api_key: ''\nnote: cleartext by design\n" "$fake" \
      | ( cd "$TMP" && sops encrypt --age "$recip" --encrypted-regex "$want" \
            --input-type yaml --output-type yaml /dev/stdin ) > "$TMP/keys.enc.yaml" 2>/dev/null \
      && [ -s "$TMP/keys.enc.yaml" ]; then
    store="$TMP/keys.enc.yaml"
  fi
fi
if [ -n "$store" ]; then
  export SOPS_AGE_KEY_FILE="$TMP/age.key" LOCALRIG_SECRETS_FILE="$store"
  out="$("$LOCALRIG" keys status 2>&1)"; rc=$?
  check "$rc" "keys status runs" "$out"
  check "$( contains "$out" "$fake" && echo 1 || echo 0 )" \
    "keys status does NOT print the key value" "$out"
  check "$( contains "$out" "llama_api_key" && echo 0 || echo 1 )" "  but does name the key and its source"
  check "$( grep -qF "$fake" "$store" && echo 1 || echo 0 )" \
    "the plaintext key is not present in the encrypted file"
  # env beats sops
  src="$(LOCALRIG_LLAMA_KEY=env-override "$LOCALRIG" keys status 2>&1 | awk '/llama_api_key/{print $2}')"
  check "$( [ "$src" = "environment" ] && echo 0 || echo 1 )" \
    "an env var overrides the stored key, and status says so" "source=$src"
  src="$("$LOCALRIG" keys status 2>&1 | awk '/llama_api_key/{print $2}')"
  check "$( [ "$src" = "sops" ] && echo 0 || echo 1 )" "without the env var the source is sops" "source=$src"
  out="$(printf 'x\n' | "$LOCALRIG" keys set 'bad name/../etc' 2>&1)"; rc=$?
  check "$( [ "$rc" != "0" ] && contains "$out" "alphanumeric" && echo 0 || echo 1 )" \
    "keys set rejects a malformed provider name (any well-formed one is allowed by design)" "$out"
  out="$("$LOCALRIG" keys set 2>&1)"; rc=$?
  check "$( [ "$rc" != "0" ] && contains "$out" "usage" && echo 0 || echo 1 )" \
    "keys set with no provider prints usage" "$out"
  out="$("$LOCALRIG" keys nonsense 2>&1)"; rc=$?
  check "$( [ "$rc" != "0" ] && echo 0 || echo 1 )" "an unknown keys subcommand fails" "$out"

  # Two ways this went wrong, both reproduced on 2026-09-05: a key name outside the
  # encrypted_regex is written in the clear, and the regex is baked into each FILE, so
  # editing .sops.yaml does not apply to files that already exist.
  bad=""
  while IFS= read -r line; do
    case "$line" in
      *"ENC[AES256_GCM"*) continue ;;          # encrypted, fine
      *': ""'|*": ''"|*': ') continue ;;       # empty: no secret present, nothing to encrypt
    esac
    bad="$bad ${line%%:*}"
  done < <(grep -E '^[A-Za-z0-9_-]*(_api_key|_key|_token|_secret|_password|_credential):' "$store" || true)
  check "$( [ -z "$bad" ] && echo 0 || echo 1 )" \
    "every credential-shaped value in a store made under .sops.yaml's rule is encrypted" "cleartext:$bad"
  have="$(grep -oE 'encrypted_regex: .*' "$store" | tail -1 | sed 's/encrypted_regex: //')"
  check "$( [ "$have" = "$want" ] && echo 0 || echo 1 )" \
    "  and the store carries .sops.yaml's encrypted_regex (a stale one silently leaks new keys)" \
    "file has '$have', .sops.yaml says '$want'"

  # a newly-named provider key must encrypt without anyone editing .sops.yaml
  cp "$store" "$TMP/newprov.yaml"
  printf 'brand-new-provider-secret\n' | LOCALRIG_SECRETS_FILE="$TMP/newprov.yaml" "$LOCALRIG" keys set somenewprovider >/dev/null 2>&1
  line="$(grep -E '^somenewprovider_api_key:' "$TMP/newprov.yaml" || true)"
  check "$( contains "$line" "ENC[AES256_GCM" && echo 0 || echo 1 )" \
    "a provider nobody listed in advance still gets encrypted" "$line"
  back="$(sops decrypt --extract '["somenewprovider_api_key"]' -- "$TMP/newprov.yaml" 2>/dev/null | tr -d '\r\n')"
  check "$( [ "$back" = "brand-new-provider-secret" ] && echo 0 || echo 1 )" "  and round-trips" "got '$back'"
  unset LOCALRIG_SECRETS_FILE SOPS_AGE_KEY_FILE
else
  check 0 "SKIPPED keys tests (sops or age-keygen unavailable)"
fi

echo "== the key store lives outside the repo =="
# The default store is the secrets directory: $AGENTIK_AGENTS_SECRETS, else the XDG config
# home's agentik/agents/secrets (this suite's XDG_CONFIG_HOME is under $TMP).
out="$("$LOCALRIG" keys status 2>&1)"
check "$( contains "$out" "$XDG_CONFIG_HOME/agentik/agents/secrets/local-backends.sops.yaml" && echo 0 || echo 1 )" \
  "by default the store is read from the config home, not the repo" "$out"
out="$(AGENTIK_AGENTS_SECRETS="$TMP/elsewhere" "$LOCALRIG" keys status 2>&1)"
check "$( contains "$out" "$TMP/elsewhere/local-backends.sops.yaml" && echo 0 || echo 1 )" \
  "  and AGENTIK_AGENTS_SECRETS moves it" "$out"
tracked="$(cd "$REPO" && git ls-files -- secrets 2>/dev/null)"
check "$( [ -z "$tracked" ] && echo 0 || echo 1 )" "git tracks nothing under secrets/" "$tracked"
# a store or a decrypted copy left in the tree by an old checkout must be impossible to commit
for probe in secrets/local-backends.sops.yaml secrets/zz-spill-probe.yaml; do
  ( cd "$REPO" && git check-ignore -q "$probe" )
  check "$( [ "$?" = "0" ] && echo 0 || echo 1 )" "  .gitignore refuses $probe"
done

echo "== a missing secrets file must not break the lane =="
out="$(LOCALRIG_SECRETS_FILE=$TMP/does-not-exist.yaml "$LOCALRIG" keys status 2>&1)"; rc=$?
check "$rc" "keys status with no secrets file still succeeds" "$out"
check "$( contains "$out" "per-run random" && echo 0 || echo 1 )" \
  "  and says the lane still works without any key setup" "$out"

echo "== claude-local: help and version exit before starting anything =="
out="$("$CLAUDE_LOCAL" --help 2>&1)"; rc=$?
check "$( [ "$rc" = "0" ] && contains "$out" "claude-local" && echo 0 || echo 1 )" \
  "claude-local --help describes claude-local and exits 0 (it used to exec 'claude --help')" "rc=$rc"
check "$( contains "$out" "Remote Control" && echo 0 || echo 1 )" "  and states the Remote Control trade-off"
out="$("$CLAUDE_LOCAL" --version 2>&1)"; rc=$?
check "$( [ "$rc" = "0" ] && contains "$out" "router:" && echo 0 || echo 1 )" \
  "claude-local --version reports its own name and the router version" "rc=$rc out=$out"

echo "== claude-local: the Explore override is built from plugin/agents/local-explore.md =="
# a-s6: a-s4 moved the agents into plugin/. A launcher left reading the old place only warns and
# leaves Explore on the session model, so the override is built here, by the launcher's own
# function with REPO at this tree, and its model is checked.
out="$( . "$CLAUDE_LOCAL"; BIN_DIR="$REPO/plugin/lib"; explore_agent_json 2>&1 )"; rc=$?
model="$(printf '%s' "$out" | /usr/bin/python3 -c 'import json, sys
e = json.load(sys.stdin)["Explore"]
print(e["model"] if e["prompt"].strip() and e["tools"] else "empty")' 2>/dev/null)"
check "$( [ "$rc" = "0" ] && [ "$model" = "local/default" ] && echo 0 || echo 1 )" \
  "explore_agent_json builds the Explore override from plugin/agents/local-explore.md, on model local/default" \
  "rc=$rc model=${model:-none} ${out##*$'\n'}"
# a-s18: a frozen tree (install-cli) holds lib/ alone, so the launcher reads share/'s copy, which
# must be the agent file byte for byte
cmp -s "$REPO/plugin/agents/local-explore.md" "$REPO/plugin/lib/share/local-explore.md"
check "$?" "plugin/lib/share/local-explore.md is plugin/agents/local-explore.md byte for byte"
mkdir -p "$TMP/frozen/tree" && cp -R "$REPO/plugin/lib/share" "$TMP/frozen/tree/"
got="$( . "$CLAUDE_LOCAL"; BIN_DIR="$TMP/frozen/tree"; explore_md )"
check "$( [ "$got" = "$TMP/frozen/tree/share/local-explore.md" ] && echo 0 || echo 1 )" \
  "  and a tree with no agents/ above it reads that copy" "$got"
out="$( . "$CLAUDE_LOCAL"; BIN_DIR="$TMP/frozen/tree"; explore_agent_json 2>&1 )"
check "$( contains "$out" '"model": "local/default"' && echo 0 || echo 1 )" "  and builds the override from it" "${out:0:200}"

cat > "$TMP/frozen/tree/share/local-explore.md" <<'MD'
---
description: >-
  one --- two
  three: four
---
Before
---
After
MD
out="$( . "$CLAUDE_LOCAL"; BIN_DIR="$TMP/frozen/tree"; explore_agent_json )"
printf '%s' "$out" | "$AGENTIK_PYTHON" -I -c 'import json, sys
e = json.load(sys.stdin)["Explore"]
sys.exit(0 if e["description"].endswith("one --- two three: four") and
         e["prompt"] == "Before\n---\nAfter" else 1)'
check "$?" "a folded description and horizontal rule survive the Explore override"

# The launcher starts in the user's folder, so a json.py there must never run (S1).
mkdir -p "$TMP/planted"
printf 'open("ran", "w").close()\nraise SystemExit(9)\n' > "$TMP/planted/json.py"
out="$( . "$CLAUDE_LOCAL"; BIN_DIR="$REPO/plugin/lib"; cd "$TMP/planted" && explore_agent_json 2>&1 )"; rc=$?
check "$( [ "$rc" = "0" ] && [ ! -e "$TMP/planted/ran" ] && contains "$out" '"model": "local/default"' && echo 0 || echo 1 )" \
  "a json.py in the working folder never runs, and the override is still built" "rc=$rc ${out:0:200}"

echo "== help, version, and unknown commands =="
for a in --help -h help; do "$LOCALRIG" "$a" >/dev/null 2>&1; check "$?" "localrig $a exits 0"; done
"$LOCALRIG" --version >/dev/null 2>&1; check "$?" "localrig --version exits 0"
"$LOCALRIG" no-such-command >/dev/null 2>&1
check "$( [ "$?" = "2" ] && echo 0 || echo 1 )" "an unknown command exits 2, not 0"
out="$("$LOCALRIG" bogus 2>&1)"; check "$( contains "$out" "--help" && echo 0 || echo 1 )" "  and points at --help" "$out"

gone() {   # gone PID: true once PID has exited (polls up to 3 s)
  local _
  for _ in $(seq 1 30); do kill -0 "$1" 2>/dev/null || return 0; sleep 0.1; done
  return 1
}

echo "== claude-local: refuses to add a second router =="
# The decoy is an `agentroute --serve` this suite starts and stops, so the guard always has a
# router to collide with, whatever else runs on this machine. NOT --help/--version: both exit
# before the router logic. Any other argument reaches the guard, which dies before exec.
# Observe this launcher's own executable. Other tests may start or stop routers concurrently.
mkdir -p "$TMP/guard"
cp "$REPO/plugin/lib/local-settings."{sh,tsv} "$TMP/guard/"
cp "$CLAUDE_LOCAL" "$TMP/guard/claude-local"
cat > "$TMP/guard/agentroute" <<'SH'
#!/bin/sh
if [ "$1" = --serve ]; then
    : > "$0.started"
    exit 1
fi
exec "$REAL_ROUTER" "$@"
SH
chmod +x "$TMP/guard/agentroute"
mkdir -p "$TMP/decoy/bin"
printf '#!/usr/bin/python3\nimport time\nopen(__file__ + ".ready", "w").close()\ntime.sleep(600)\n' > "$TMP/decoy/bin/agentroute"
chmod +x "$TMP/decoy/bin/agentroute"
"$TMP/decoy/bin/agentroute" --serve & DECOY_PID=$!
disown "$DECOY_PID"
for _ in $(seq 1 600); do [ -e "$TMP/decoy/bin/agentroute.ready" ] && break; sleep 0.05; done
check "$( [ -e "$TMP/decoy/bin/agentroute.ready" ] && echo 0 || echo 1 )" \
  "the decoy router runs its script (its .ready file, inside 30 s)" "no $TMP/decoy/bin/agentroute.ready"
: > "$FAKE_CLAUDE_LOG"
# the harness's table names a local default, so the launcher's first read (R4) lets it reach the guard
out="$(CLAUDE_LOCAL_NO_PREFLIGHT=1 AGENTROUTE_LISTEN=127.0.0.1:$DEAD \
       AGENTROUTE_BACKENDS='{"default": {"kind": "endpoint", "url": "http://127.0.0.1:9", "model": "made-up-one"}}' \
       REAL_ROUTER="$REPO/plugin/lib/agentroute" "$TMP/guard/claude-local" --not-a-real-flag 2>&1)"; rc=$?
check "$( [ "$rc" != "0" ] && contains "$out" "refusing to start a second router" && echo 0 || echo 1 )" \
  "with a router already running but not answering here, claude-local refuses rather than spawning another" "rc=$rc $out"
check "$( [ ! -s "$FAKE_CLAUDE_LOG" ] && echo 0 || echo 1 )" "  and never reaches claude" "$(cat "$FAKE_CLAUDE_LOG")"
check "$( [ ! -e "$TMP/guard/agentroute.started" ] && echo 0 || echo 1 )" "  and starts no router of its own" "$out"
code=$(curl -s -m 1 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$DEAD/api/hello" 2>/dev/null) || code=000
check "$( [ "$code" = "000" ] && echo 0 || echo 1 )" "  and afterwards nothing listens on :$DEAD" "got '$code'"
kill "$DECOY_PID" 2>/dev/null; gone "$DECOY_PID"
check "$?" "  the decoy router is stopped"; DECOY_PID=

echo "== claude-local: a cold start stops the router it started only while it has not answered =="
# A copy of claude-local beside a stub router. The stub writes its pid to $TMP/cold/pids;
# STUB_SERVE=mute makes it never answer; its --check returns STUB_CHECK_RC after sleeping
# STUB_CHECK_SLEEP seconds. The fake pgrep scopes the guard to this stub, so a router the
# developer runs cannot take the refusal branch here (the guard itself is tested above).
# claude-local runs no claude before its exec, so the pre-exec failures are the router's: it
# never answers, or its preflight fails. A router that answered may already serve another
# launcher, so only the first is stopped.
COLD="$TMP/cold"; mkdir -p "$COLD/bin" "$COLD/fakebin"
cp "$REPO/plugin/lib/local-settings."{sh,tsv} "$COLD/bin/"
cp "$CLAUDE_LOCAL" "$COLD/bin/claude-local"
ln -s "$REPO/plugin/agents" "$COLD/agents"   # the copy builds its Explore override from the agents/ above it (a-s6, a-s18)
cat > "$COLD/bin/agentroute" <<'PY'
#!/usr/bin/python3
import http.server, os, sys, time
if sys.argv[1:2] == ["--check"]:
    time.sleep(float(os.environ.get("STUB_CHECK_SLEEP", "0")))
    sys.exit(int(os.environ.get("STUB_CHECK_RC", "0")))
if sys.argv[1:2] == ["--version"]:
    print("stub"); sys.exit(0)
if sys.argv[1:2] == ["--local-default"]:
    print("stub"); sys.exit(0)
with open(os.environ["STUB_PIDS"], "a") as f:
    f.write("%d\n" % os.getpid())
if os.environ.get("STUB_SERVE") == "mute":
    time.sleep(600); sys.exit(0)
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_HEAD(self):
        self.send_response(200); self.send_header("content-length", "0"); self.end_headers()
    do_GET = do_HEAD
host, port = os.environ["AGENTROUTE_LISTEN"].rsplit(":", 1)
http.server.HTTPServer((host, int(port)), H).serve_forever()
PY
cat > "$COLD/fakebin/pgrep" <<EOF
#!/bin/sh
exec /usr/bin/pgrep -f "$COLD/bin/agentroute --serve"
EOF
chmod +x "$COLD/bin/claude-local" "$COLD/bin/agentroute" "$COLD/fakebin/pgrep"
: > "$COLD/pids"
COLD_PORT=$(/usr/bin/python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1]);s.close()')
cold() {   # cold ENV=VAL... : run the copy once, new stub pid in $cold_pid, claude's argv in the log
  local n; n=$(wc -l < "$COLD/pids"); : > "$FAKE_CLAUDE_LOG"
  out="$(env "$@" STUB_PIDS="$COLD/pids" AGENTROUTE_LISTEN="127.0.0.1:$COLD_PORT" PATH="$COLD/fakebin:$PATH" \
         "$COLD/bin/claude-local" --not-a-real-flag 2>&1)"; rc=$?
  cold_pid=$(sed -n "$((n+1))p" "$COLD/pids")
}
stop_stubs() {   # between cases: a stub a red run left behind must not answer for the next
  local p; for p in $(stub_router_pids); do kill "$p" 2>/dev/null; gone "$p"; done
}

cold STUB_SERVE=mute
check "$( [ "$rc" != "0" ] && contains "$out" "did not come up" && echo 0 || echo 1 )" \
  "a router that never answers stops claude-local before exec" "rc=$rc $out"
check "$( [ ! -s "$FAKE_CLAUDE_LOG" ] && echo 0 || echo 1 )" "  and claude never runs" "$(cat "$FAKE_CLAUDE_LOG")"
gone "${cold_pid:-0}"; check "$?" "  and the router it started is stopped, not orphaned" "$(ps -o pid,ppid,args -p "${cold_pid:-0}" 2>&1)"
stop_stubs

# Launcher A starts the router, which answers; launcher B, started meanwhile, finds it
# answering and reuses it; then A's preflight fails. The router is B's session's now, so A
# must leave it running (once a router answers, it is never its starter's to stop).
n=$(wc -l < "$COLD/pids"); : > "$FAKE_CLAUDE_LOG"
env STUB_CHECK_RC=1 STUB_CHECK_SLEEP=1.5 STUB_PIDS="$COLD/pids" AGENTROUTE_LISTEN="127.0.0.1:$COLD_PORT" \
  PATH="$COLD/fakebin:$PATH" "$COLD/bin/claude-local" --launcher-a > "$TMP/a.out" 2>&1 & launcher=$!
for _ in $(seq 1 100); do curl -fsS -m 1 -o /dev/null -I "http://127.0.0.1:$COLD_PORT/api/hello" 2>/dev/null && break; sleep 0.05; done
env STUB_PIDS="$COLD/pids" AGENTROUTE_LISTEN="127.0.0.1:$COLD_PORT" PATH="$COLD/fakebin:$PATH" \
  "$COLD/bin/claude-local" --launcher-b >/dev/null 2>&1; rc_b=$?
wait "$launcher"; rc=$?
check "$( [ "$rc" != "0" ] && grep -q 'preflight failed' "$TMP/a.out" && [ "$rc_b" = "2" ] && echo 0 || echo 1 )" \
  "launcher A fails its preflight after launcher B reused the router A started" "A rc=$rc, B rc=$rc_b: $(cat "$TMP/a.out")"
check "$( [ "$(wc -l < "$COLD/pids")" -eq $((n+1)) ] && grep -q -- '--launcher-b' "$FAKE_CLAUDE_LOG" \
          && ! grep -q -- '--launcher-a' "$FAKE_CLAUDE_LOG" && echo 0 || echo 1 )" \
  "  B started no router of its own and reached claude; A never did" "$(cat "$COLD/pids" "$FAKE_CLAUDE_LOG")"
code=$(curl -s -m 1 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$COLD_PORT/api/hello" 2>/dev/null) || code=000
check "$( [ "$code" = "200" ] && echo 0 || echo 1 )" "  and A leaves the router answering under B's session" "got '$code'"
stop_stubs

n=$(wc -l < "$COLD/pids")
env STUB_SERVE=mute STUB_PIDS="$COLD/pids" AGENTROUTE_LISTEN="127.0.0.1:$COLD_PORT" PATH="$COLD/fakebin:$PATH" \
  "$COLD/bin/claude-local" --not-a-real-flag >/dev/null 2>&1 & launcher=$!
for _ in $(seq 1 $TRIES); do [ "$(wc -l < "$COLD/pids")" -gt "$n" ] && break; sleep 0.05; done
cold_pid=$(sed -n "$((n+1))p" "$COLD/pids")
kill -TERM "$launcher"; wait "$launcher" 2>/dev/null; rc=$?   # quiet: no job notice
check "$( [ "$rc" = "143" ] && [ -n "$cold_pid" ] && echo 0 || echo 1 )" \
  "a launcher sent SIGTERM while it waits for the router exits 143" "rc=$rc pid=$cold_pid"
gone "${cold_pid:-0}"; check "$?" "  and the router it started is stopped, not orphaned" "$(ps -o pid,ppid,args -p "${cold_pid:-0}" 2>&1)"
stop_stubs

cold STUB_CHECK_RC=0
check "$( [ "$rc" = "2" ] && echo 0 || echo 1 )" "a good cold start execs claude, and claude's exit status is the launcher's" "rc=$rc $out"
check "$( grep -q -- '--not-a-real-flag' "$FAKE_CLAUDE_LOG" && echo 0 || echo 1 )" \
  "  claude gets the caller's arguments unchanged" "$(cat "$FAKE_CLAUDE_LOG")"
check "$( grep -F -- '--agents {"Explore": ' "$FAKE_CLAUDE_LOG" | grep -qF '"model": "local/default"' \
          && ! contains "$out" "could not build the Explore override" && echo 0 || echo 1 )" \
  "  and the Explore override, built from the plugin's agent file, puts Explore on local/default" "$out"
kill -0 "${cold_pid:-0}" 2>/dev/null
check "$?" "  and the router outlives the exec, as designed, even when claude rejects an argument"
[ -n "$cold_pid" ] && kill "$cold_pid" 2>/dev/null; gone "${cold_pid:-0}"
check "$?" "  the stub router is stopped"
code=$(curl -s -m 1 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$COLD_PORT/api/hello" 2>/dev/null) || code=000
check "$( [ "$code" = "000" ] && echo 0 || echo 1 )" "  and afterwards nothing listens on :$COLD_PORT" "got '$code'"

echo "== claude-local: with no local_default, neither a router nor claude starts (R4) =="
# A copy of claude-local beside a shim that logs its argv and runs the real router under a
# wrapper handing it the roots of a user file with one provider and no local_default (R15:
# no variable moves the user file, so the test hands the roots in).
ND="$TMP/nodefault"; mkdir -p "$ND/bin" "$ND/home"
cp "$REPO/plugin/lib/local-settings."{sh,tsv} "$ND/bin/"
cp "$CLAUDE_LOCAL" "$ND/bin/claude-local"
ln -s "$REPO/plugin/agents" "$ND/agents"
printf 'providers:\n  made-up:\n    kind: endpoint\n    url: http://127.0.0.1:9\n    model: made-up-one\n' > "$ND/home/config.yaml"
cat > "$ND/roots.py" <<'PY'
import os, runpy, sys
cfg, script = sys.argv[1], sys.argv[2]
sys.path.insert(0, os.path.dirname(script))
from apilane import paths
home = os.path.dirname(cfg)
paths.account = lambda env=None: paths.Roots(home, cfg, os.path.join(home, 'state'), os.path.join(home, 'store'))
sys.argv = sys.argv[2:]
runpy.run_path(script, run_name='__main__')
PY
cat > "$ND/bin/agentroute" <<EOF
#!/bin/sh
printf '%s\n' "\$*" >> "$ND/router.argv"
exec /usr/bin/python3 -c "\$(cat "$ND/roots.py")" "$ND/home/config.yaml" "$REPO/plugin/lib/agentroute" "\$@"
EOF
chmod +x "$ND/bin/claude-local" "$ND/bin/agentroute"
want="$(env -u AGENTROUTE_BACKENDS "$ND/bin/agentroute" --local-default 2>&1)"
: > "$ND/router.argv"; : > "$FAKE_CLAUDE_LOG"
ND_PORT=$(/usr/bin/python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1]);s.close()')
out="$(env -u AGENTROUTE_BACKENDS AGENTROUTE_LISTEN="127.0.0.1:$ND_PORT" "$ND/bin/claude-local" --not-a-real-flag 2>&1)"; rc=$?
check "$( [ "$rc" = 1 ] && [ "$out" = "$want" ] && contains "$out" "local_default: example" && contains "$out" "kind: endpoint" && echo 0 || echo 1 )" \
  "with no local_default, claude-local exits non-zero and says the two lines to write" "rc=$rc $out"
check "$( [ ! -s "$FAKE_CLAUDE_LOG" ] && echo 0 || echo 1 )" "  and the fake claude does not start" "$(cat "$FAKE_CLAUDE_LOG")"
check "$( ! grep -q -- '--serve' "$ND/router.argv" && grep -q -- '--local-default' "$ND/router.argv" && echo 0 || echo 1 )" \
  "  and no router starts: the launcher read the local default alone" "$(cat "$ND/router.argv")"
code=$(curl -s -m 1 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$ND_PORT/api/hello" 2>/dev/null) || code=000
check "$( [ "$code" = "000" ] && echo 0 || echo 1 )" "  and nothing listens on :$ND_PORT" "got '$code'"

echo "== claude-local: a misdeclared local_default refuses at step 0, even with no preflight (R19) =="
# The same copy and shim, the user file now naming as local_default an entry with no model:
# --local-default fails, so the launcher refuses before a router or claude starts, and the
# refusal does not rest on the preflight that CLAUDE_LOCAL_NO_PREFLIGHT skips.
printf 'providers:\n  half:\n    kind: endpoint\n    url: http://127.0.0.1:9\nlocal_default: half\n' > "$ND/home/config.yaml"
want="$(env -u AGENTROUTE_BACKENDS "$ND/bin/agentroute" --local-default 2>&1)"
: > "$ND/router.argv"; : > "$FAKE_CLAUDE_LOG"
out="$(env -u AGENTROUTE_BACKENDS CLAUDE_LOCAL_NO_PREFLIGHT=1 AGENTROUTE_LISTEN="127.0.0.1:$ND_PORT" "$ND/bin/claude-local" --not-a-real-flag 2>&1)"; rc=$?
check "$( [ "$rc" = 1 ] && [ "$out" = "$want" ] && contains "$out" "misdeclared" && contains "$out" "model is required" && echo 0 || echo 1 )" \
  "a misdeclared local_default: claude-local exits non-zero and says the entry's fault" "rc=$rc $out"
check "$( [ ! -s "$FAKE_CLAUDE_LOG" ] && echo 0 || echo 1 )" "  and the fake claude does not start" "$(cat "$FAKE_CLAUDE_LOG")"
check "$( ! grep -q -- '--serve' "$ND/router.argv" && grep -q -- '--local-default' "$ND/router.argv" && echo 0 || echo 1 )" \
  "  and no router starts" "$(cat "$ND/router.argv")"
code=$(curl -s -m 1 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$ND_PORT/api/hello" 2>/dev/null) || code=000
check "$( [ "$code" = "000" ] && echo 0 || echo 1 )" "  and nothing listens on :$ND_PORT" "got '$code'"

# A valid default reaches the fake CLI. A successful curl stub stands for a running router.
sed 's/^local_default:/    model: example\
local_default:/' "$ND/home/config.yaml" > "$ND/valid"
mv "$ND/valid" "$ND/home/config.yaml"
printf '#!/bin/sh\nexit 0\n' > "$ND/bin/curl"
chmod +x "$ND/bin/curl"
: > "$ND/router.argv"
out="$(env -u AGENTROUTE_BACKENDS -u ANTHROPIC_API_KEY -u ANTHROPIC_AUTH_TOKEN \
  PATH="$ND/bin:$PATH" CLAUDE_LOCAL_NO_PREFLIGHT=1 CLAUDE_LOCAL_EXPLORE=inherit \
  "$ND/bin/claude-local" --not-a-real-flag 2>&1)"; rc=$?
check "$( [ "$rc" = 2 ] && [ -z "$out" ] && [ "$(cat "$ND/router.argv")" = --local-default ] \
  && grep -q -- --not-a-real-flag "$FAKE_CLAUDE_LOG" && echo 0 || echo 1 )" \
  "a valid default reaches the CLI with no launcher diagnostic" "rc=$rc $out"

echo
printf '%d passed, %d failed\n' "$passed" "$failed"
[ "$failed" -eq 0 ]
