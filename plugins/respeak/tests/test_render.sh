#!/bin/bash
# Tests for the bounded spawns: plugin/scripts/respeak-deadline.sh, the
# renderer's breakers (plugin/scripts/respeak-render.sh), and
# scripts/readme-render.sh. A fake `claude` (and, for the load breaker, a
# fake `sysctl`) sits first on PATH; nothing here starts a real runner or
# touches the real checkout. Bash 3.2 compatible.
#
# Run: bash tests/test_render.sh
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$HERE/.." && pwd)"
DEADLINE="$REPO_ROOT/plugin/scripts/respeak-deadline.sh"
RENDER="$REPO_ROOT/plugin/scripts/respeak-render.sh"
README_RENDER="$REPO_ROOT/scripts/readme-render.sh"
# Every bound on elapsed time and every wait's ceiling below is a number times this, tests/_timing.py's
# factor: 1 runs the suite under the numbers it is written with, and what is no whole number over 0 is 3.
F="${AGENTIK_TEST_TIME_FACTOR:-3}"
case "$F" in ''|0*|*[!0-9]*) F=3 ;; esac
pass=0; fail=0
ok() { pass=$((pass + 1)); echo "ok   - $1"; }
bad() { fail=$((fail + 1)); echo "FAIL - $1"; }
check() { if [ "$2" -eq "$3" ]; then ok "$1"; else bad "$1 (expected exit $2, got $3)"; fi; }
check_out() { if printf '%s' "$3" | grep -q -- "$2"; then ok "$1"; else bad "$1 (expected '$2' in: $3)"; fi; }
no_runner() { if [ ! -s "$FAKE_LOG" ]; then ok "$1"; else bad "$1 (the runner ran: $(cat "$FAKE_LOG"))"; fi; }
# survivors CMDLINE: a process whose whole command line is CMDLINE is alive.
# Every marker carries this run's pid and is matched whole (pgrep -fx), so a
# sibling worktree running this suite is never counted (review ADV11-4).
survivors() { pgrep -fx "$1" >/dev/null 2>&1 && echo yes || echo no; }
m47="sleep 47.$$"; m45="sleep 45.$$"; m44="sleep 44.$$"; m46="sleep 46.$$"
m43="bash $DEADLINE 43$$ true"    # the watchdog, which owns the deadline's timer
# gone CMDLINE: waits up to 5 s, times F, for every process matching CMDLINE to exit.
gone() { i=0; while [ "$i" -lt $((50 * F)) ] && [ "$(survivors "$1")" = yes ]; do sleep 0.1; i=$((i + 1)); done
  [ "$(survivors "$1")" = no ]; }
# killpg_after CMD [ARGS...]: CMD starts as the leader of a new session (the
# way a caller's `bounded` or a relay starts it), and its whole group is
# SIGKILLed 2 s later: nothing gets a chance to clean up.
killpg_after() {
  python3 - "$@" <<'PY'
import os, signal, sys, time
pid = os.fork()
if pid == 0:
    os.setsid()
    fd = os.open(os.devnull, os.O_RDWR)
    for i in (0, 1, 2):
        os.dup2(fd, i)
    os.execvp(sys.argv[1], sys.argv[1:])
time.sleep(2)
os.killpg(pid, signal.SIGKILL)
os.waitpid(pid, 0)
PY
}

base="$(CDPATH= cd -- "${TMPDIR:-/tmp}" && pwd -P)" || exit 1
work="$(mktemp -d "$base/agentik.XXXXXXXXXX")" || exit 1
[[ $work == "$base"/agentik.?????????? && -d $work && ! -L $work && -O $work ]] || exit 1
[[ "$(CDPATH= cd -- "$work" && pwd -P)" == "$work" ]] || exit 1
# Decoys an unanchored pattern would count: each marker with a digit appended.
decoys=""
trap 'kill $decoys 2>/dev/null; for m in "$m47" "$m45" "$m44" "$m46"; do pkill -fx "$m" 2>/dev/null; done; rm -rf "${work:?}"' EXIT
for m in "$m47" "$m45" "$m44" "$m46" "$m43"; do perl -e 'sleep 900' -- ${m}7 & decoys="$decoys $!"; disown $!; done
export RESPEAK_CACHE_DIR="$work/cache"
export CLAUDE_CONFIG_DIR="$work/no-user-config"; mkdir -p "$CLAUDE_CONFIG_DIR"
export CLAUDE_PLUGIN_ROOT="$REPO_ROOT/plugin"
unset RESPEAK_RENDER_DEPTH RESPEAK_RENDER_CMD RESPEAK_RENDER_WALL RESPEAK_RENDER_MAX_TURNS RESPEAK_CONFIG \
  CLAUDE_PROJECT_DIR CLAUDE_CODE_SESSION_ID XDG_STATE_HOME \
  CLAUDE_SESSION_DEPTH CLAUDE_SESSION_HELPER CLAUDE_SESSION_MAX_TURNS RELAY_ROW 2>/dev/null || true
export RESPEAK_LOAD_MAX=100000        # only the load test below looks at the real breaker
export FAKE_LOG="$work/runner.log"
export FAKE_SLEEP="${m46#sleep }"

# The fake runner: logs its flags and depth, then answers by FAKE_MODE.
mkdir -p "$work/bin" "$work/loadbin"
cat > "$work/bin/claude" <<'SH'
#!/bin/bash
{ echo "args: $*"; echo "depth: ${RESPEAK_RENDER_DEPTH:-}"
  echo "session: depth=${CLAUDE_SESSION_DEPTH:-} helper=${CLAUDE_SESSION_HELPER:-} row=${RELAY_ROW:-} turns=${CLAUDE_SESSION_MAX_TURNS:-}"; } >> "$FAKE_LOG"
prompt="$(cat)"
[ -n "${FAKE_PROMPTS:-}" ] && printf '=====PROMPT=====\n%s\n' "$prompt" >> "$FAKE_PROMPTS"
case "${FAKE_MODE:-echo}" in
  sleep) sleep "$FAKE_SLEEP" ;;
  banned) printf '%s\n' '{"result": "# Fixture\n\nThis design is load-bearing for the release.\n"}' ;;
  limit) printf '%s\n' '{"type": "result", "subtype": "success", "is_error": true, "result": "Claude AI usage limit reached|1790000000\nsecond line"}' ;;
  iserr) printf '%s\n' '{"type": "result", "subtype": "success", "is_error": true, "result": "# Fixture\n\nSomething broke.\n"}' ;;
  maxturns) printf '%s\n' '{"type": "result", "subtype": "error_max_turns", "is_error": false, "result": "# Fixture\n\nPartial.\n"}' ;;
  result) python3 -c 'import json, os; print(json.dumps({"type": "result", "subtype": "success", "is_error": True, "result": os.environ["FAKE_RESULT"]}))' ;;
  said) python3 -c 'import json, os; print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": os.environ["FAKE_RESULT"]}))' ;;
  text) printf '%s\n' "$FAKE_TEXT"; exit 1 ;;
  login) echo "Invalid API key · Please run /login" >&2; exit 1 ;;
  crash) echo "segfault in the runner" >&2; exit 1 ;;
  nonl) printf '%s\n' '{"result": "# Fixture\n\nThe cache is warm."}' ;;
  *) printf '%s\n' "$prompt" | python3 -c '
import json, sys
t = sys.stdin.read()
i = t.index("--- source material")
print(json.dumps({"result": t[t.index("\n", i) + 1:]}))' ;;
esac
SH
cat > "$work/loadbin/sysctl" <<'SH'
#!/bin/sh
case "$2" in vm.loadavg) echo "{ 999.00 999.00 999.00 }" ;; hw.ncpu) echo 16 ;; esac
SH
chmod +x "$work/bin/claude" "$work/loadbin/sysctl"
export PATH="$work/bin:$PATH"

# A fixture repository with a README source, its status line, a manifest,
# and the real contract.
fx="$work/fx"; mkdir -p "$fx/design/readme" "$fx/plugin/.claude-plugin"
printf '# Fixture\n\nThe cache is warm, and the build runs in 3 steps.\n\n## Status\n\nStatus: version `0.0.0`, rendered `2000-01-01`, `0` unittest cases and `0` bash suites.\n' > "$fx/design/readme/source.md"
printf '{"name": "fixture", "version": "9.8.7"}\n' > "$fx/plugin/.claude-plugin/plugin.json"
cp "$REPO_ROOT/design/readme/contract.txt" "$fx/design/readme/contract.txt"
printf '# Fixture\n\nThe old text.\n' > "$fx/README.md"
src="$fx/design/readme/source.md"; out="$work/out.md"

# Both entrypoints must use a private scratch directory under the selected
# temporary root. An unrelated path from mktemp never becomes a cleanup target.
scratch_base="$work/custom temp"
mkdir -p "$scratch_base/other" "$work/scratch-bin"
mkdir -p "$work/check/.claude/respeak"
printf 'version: 3\ngate: {enabled: true, include: ["**/*.md"]}\n' > "$work/check/.claude/respeak/config.yaml"
printf '# Guide\n\nThe release ships on Friday.\n' > "$work/check/guide.md"
(cd "$work/check" && git init -q && git add .claude/respeak/config.yaml guide.md) || exit 1
printf 'keep\n' > "$scratch_base/other/report"
cat > "$work/scratch-bin/mktemp" <<'SH'
#!/bin/bash
if [[ $1 == -d && ${2:-} == "$TMPDIR/respeak-$ENTRY.XXXXXXXXXX" ]]; then
  echo called >> "$TMPDIR/calls"
  case "$CREATION" in
    fail) echo "$TMPDIR/other"; exit 1 ;;
    unrelated) echo "$TMPDIR/other"; exit 0 ;;
    link) ln -s other "$TMPDIR/respeak-$ENTRY.0123456789"
          echo "$TMPDIR/respeak-$ENTRY.0123456789"; exit 0 ;;
  esac
fi
exec "$REAL_MKTEMP" "$@"
SH
chmod +x "$work/scratch-bin/mktemp"
for entry in check render; do
  if [ "$entry" = check ]; then
    call=(bash "$REPO_ROOT/plugin/scripts/respeak-check.sh" "$work/check/guide.md")
  else
    call=(bash "$RENDER" --mode technical --source "$src" --out "$work/custom.md")
  fi
  for creation in ok fail unrelated link; do
    : > "$scratch_base/calls"; : > "$FAKE_LOG"
    (cd "$work" && REAL_MKTEMP="$(command -v mktemp)" PATH="$work/scratch-bin:$PATH" \
      TMPDIR="$scratch_base" ENTRY="$entry" CREATION="$creation" FAKE_MODE=echo "${call[@]}") \
      >"$work/scratch.log" 2>&1
    rc=$?
    check_out "$entry $creation uses custom temporary root" called "$(cat "$scratch_base/calls")"
    if [ "$creation" = ok ]; then
      check "$entry succeeds in custom temporary root" 0 "$rc"
      check "$entry cleaned its scratch" 0 "$(find "$scratch_base" -name "respeak-$entry.*" | wc -l)"
    else
      check "$entry refuses $creation" 2 "$rc"
      check_out "$entry reports $creation" 'mktemp failed' "$(cat "$work/scratch.log")"
      no_runner "$entry $creation never starts the runner"
    fi
    check_out "$entry $creation leaves unrelated files" keep "$(cat "$scratch_base/other/report")"
  done
done

# --- the helper alone ------------------------------------------------------
start=$(date +%s)
bash "$DEADLINE" 1 $m47 2>"$work/dl.err"; rc=$?
took=$(( $(date +%s) - start ))
check "deadline: sleep past 1 s exits 124" 124 "$rc"
if [ "$took" -lt $((7 * F)) ] && [ "$(survivors "$m47")" = no ]; then ok "...inside $((7 * F)) s, with no survivor"
else bad "...inside $((7 * F)) s, with no survivor (took $took s, survivor $(survivors "$m47"))"; fi
check_out "...and says so" 'respeak-deadline: sleep killed after 1 s' "$(cat "$work/dl.err")"
got="$(echo hi | bash "$DEADLINE" 5 cat)"; rc=$?
if [ "$rc" -eq 0 ] && [ "$got" = hi ]; then ok "deadline: stdin and stdout pass through"; else bad "deadline: stdin and stdout pass through (rc $rc, '$got')"; fi
bash "$DEADLINE" 5 sh -c 'exit 7'; check "deadline: the command's own exit passes through" 7 "$?"

# --- ADV10-2: a SIGKILL to the caller's group still stops CMD's group -------
killpg_after bash "$DEADLINE" 30 $m45
if gone "$m45"; then ok "deadline: a killpg of the caller's group leaves no survivor"
else bad "deadline: a killpg of the caller's group leaves no survivor ($m45 is alive)"; fi
: > "$FAKE_LOG"
FAKE_MODE=sleep FAKE_SLEEP="${m44#sleep }" RESPEAK_RENDER_WALL=60 killpg_after bash "$RENDER" --mode technical --source "$src" --out "$out"
if gone "$m44"; then ok "render: a killpg of the caller's group leaves no runner"
else bad "render: a killpg of the caller's group leaves no runner ($m44 is alive)"; fi
# ADV10-7: the watchdog's timer does not outlive a run that ends first.
for n in 1 2 3; do bash "$DEADLINE" 43$$ true; done
if gone "$m43"; then ok "deadline: three quick runs leave no watchdog behind"
else bad "deadline: three quick runs leave no watchdog behind"; fi

# --- the renderer's breakers: exit 2, no runner started ----------------------
: > "$FAKE_LOG"
err="$(RESPEAK_RENDER_DEPTH=1 bash "$RENDER" --mode technical --source "$src" --out "$out" 2>&1)"; rc=$?
check "render: RESPEAK_RENDER_DEPTH set refuses (exit 2)" 2 "$rc"
check_out "...naming the cause" 'RESPEAK_RENDER_DEPTH' "$err"
no_runner "...before any runner starts"
err="$(env -u RESPEAK_LOAD_MAX PATH="$work/loadbin:$PATH" bash "$RENDER" --mode technical --source "$src" --out "$out" 2>&1)"; rc=$?
check "render: a load of 999 over 4 x 16 cores refuses (exit 2)" 2 "$rc"
check_out "...naming the load" 'load 999.00 is over RESPEAK_LOAD_MAX=64' "$err"
no_runner "...before any runner starts"
for bad_rounds in x 0 9; do
  bash "$RENDER" --mode technical --source "$src" --out "$out" --max-rounds "$bad_rounds" 2>/dev/null
  check "render: --max-rounds $bad_rounds refuses (exit 2)" 2 "$?"
done
no_runner "...before any runner starts"

# --- ADV6-5: a runner that hangs dies with its group at the wall clock ------
: > "$FAKE_LOG"
start=$(date +%s)
FAKE_MODE=sleep RESPEAK_RENDER_WALL=1 bash "$RENDER" --mode technical --source "$src" --out "$out" 2>"$work/wall.err"; rc=$?
took=$(( $(date +%s) - start ))
check "render: a hung runner exits 2 at the wall clock" 2 "$rc"
if [ "$took" -lt $((8 * F)) ] && [ "$(survivors "$m46")" = no ]; then ok "...inside $((8 * F)) s, with no survivor in its group"
else bad "...inside $((8 * F)) s, with no survivor in its group (took $took s, survivor $(survivors "$m46"))"; fi
check_out "...naming the wall clock" 'RESPEAK_RENDER_WALL' "$(cat "$work/wall.err")"
FAKE_MODE=sleep RESPEAK_RENDER_WALL=60 bash "$RENDER" --mode technical --source "$src" --out "$out" 2>/dev/null &
rpid=$!
i=0; while [ "$i" -lt $((50 * F)) ] && [ "$(survivors "$m46")" = no ]; do sleep 0.1; i=$((i + 1)); done
kill -TERM "$rpid"; wait "$rpid" 2>/dev/null
i=0; while [ "$i" -lt $((70 * F)) ] && [ "$(survivors "$m46")" = yes ]; do sleep 0.1; i=$((i + 1)); done
if [ "$(survivors "$m46")" = no ]; then ok "render: a TERM to the renderer leaves no orphan runner"
else bad "render: a TERM to the renderer leaves no orphan runner"; fi
check_out "render: the runner gets --tools and --max-turns" '--tools Read Grep Glob --allowedTools Read Grep Glob --max-turns 8' "$(cat "$FAKE_LOG")"
check_out "render: the runner sees RESPEAK_RENDER_DEPTH" 'depth: 1' "$(cat "$FAKE_LOG")"

# --- a rendered file holds the narrative alone (r19 amendment 1) --------------
said='📣 respeak · technical
# Fixture

The cache is warm.

gate: 2 banned terms removed from source
config: approximated from files (no resolved block)
'
rm -f "$out"; FAKE_MODE=said FAKE_RESULT="$said" bash "$RENDER" --mode technical --source "$src" --out "$out" >/dev/null 2>&1; rc=$?
check "render: a reply with the agent's closing lines still renders" 0 "$rc"
if [ "$(cat "$out")" = "$(printf '# Fixture\n\nThe cache is warm.')" ]; then ok "render: the file holds the narrative alone"
else bad "render: the file holds the narrative alone (got: $(cat "$out"))"; fi
said='# Fixture

gate: 1 banned term removed from source

The cache is warm.
'
rm -f "$out"; FAKE_MODE=said FAKE_RESULT="$said" bash "$RENDER" --mode technical --source "$src" --out "$out" >/dev/null 2>&1
check_out "render: such a line inside the narrative stays" 'gate: 1 banned term removed from source' "$(cat "$out")"
# --- n22: the edit report never reaches the file; a fence keeps its bytes ---
printf '# Fence\n\nThe tree has one icon.\n\n```text\nassets/\n            icon.svg\n```\n' > "$work/fence.md"
said="$(printf '📣 respeak · technical\n# Fence\n\nThe tree has one icon.\n\n```text\nassets/\n             icon.svg\n```\n\n---\n\nEdit report (reply only, not part of the rendered file): no prose changed.\n\nEditorial report: buried-lede test passes.\nconfig: approximated from files (no resolved block)\n')"
rm -f "$out"; err="$(FAKE_MODE=said FAKE_RESULT="$said" bash "$RENDER" --mode technical --source "$work/fence.md" --out "$out" 2>&1 >/dev/null)"; rc=$?
check "n22: a reply with an edit report renders (exit 0)" 0 "$rc"
cmp -s "$out" "$work/fence.md" && ok "...the file is the source byte for byte: no report, the fence's spaces as the source has them" \
  || bad "...the file is the source byte for byte (got: $(cat "$out"))"
check_out "...the report goes to stderr" 'Edit report (reply only' "$err"
said2="$(printf '# Fence\n\nThe tree has one icon.\n\n```text\nassets/\n  icon.png\n```\n')"
rm -f "$out"; FAKE_MODE=said FAKE_RESULT="$said2" bash "$RENDER" --mode technical --source "$work/fence.md" --out "$out" >/dev/null 2>&1
check_out "n22: a fence whose text changed is left as the runner wrote it" '  icon.png' "$(cat "$out")"
said3="$(printf '# Fence\n\nThe tree has one icon.\n\n```text\nassets/\n  icon.svg\n```\n')"
rm -f "$out"; FAKE_MODE=said FAKE_RESULT="$said3" bash "$RENDER" --mode bluf --source "$work/fence.md" --out "$out" >/dev/null 2>&1
check_out "n22: outside technical mode a fence is left as the runner wrote it" '^  icon.svg' "$(cat "$out")"
# Review 1 F1: only a trailing report below a thematic break, in technical
# mode, leaves the file; a report line elsewhere is narrative and stays.
printf '# Tools\n\nThe tool writes an edit report for each run. It also lists the files it changed.\n' > "$work/tools.md"
said="$(printf '# Tools\n\n**Edit report:** the tool writes one for each run.\n\nIt also lists the files it changed.\n')"
for m in bluf technical; do
  rm -f "$out"; FAKE_MODE=said FAKE_RESULT="$said" bash "$RENDER" --mode "$m" --source "$work/tools.md" --out "$out" >/dev/null 2>&1; rc=$?
  [ "$rc" -eq 0 ] && [ "$(cat "$out")" = "$said" ] && ok "n22 ($m): a report line with no break above it is narrative and stays" \
    || bad "n22 ($m): a report line with no break above it is narrative and stays (rc $rc, got: $(cat "$out" 2>/dev/null))"
done
said="$(printf '# Tools\n\nThe tool runs.\n\n---\n\nEdit report: the next section covers the files.\n\n## Files\n\nIt lists the files it changed.\n')"
rm -f "$out"; FAKE_MODE=said FAKE_RESULT="$said" bash "$RENDER" --mode technical --source "$work/tools.md" --out "$out" >/dev/null 2>&1; rc=$?
[ "$rc" -eq 0 ] && [ "$(cat "$out")" = "$said" ] && ok "n22: a break and a report line with a heading below them stay" \
  || bad "n22: a break and a report line with a heading below them stay (rc $rc, got: $(cat "$out" 2>/dev/null))"
said="$(printf '# Tools\n\nThe tool runs.\n\n---\n\nEdit report: no prose changed.\n')"
rm -f "$out"; FAKE_MODE=said FAKE_RESULT="$said" bash "$RENDER" --mode bluf --source "$work/tools.md" --out "$out" >/dev/null 2>&1; rc=$?
[ "$rc" -eq 0 ] && [ "$(cat "$out")" = "$said" ] && ok "n22: outside technical mode a trailing report stays, as at 0.17.0" \
  || bad "n22: outside technical mode a trailing report stays, as at 0.17.0 (rc $rc, got: $(cat "$out" 2>/dev/null))"
# Review 1 F2: a reply that opens with its report is narrative unless a break
# is above it, and a strip that leaves nothing fails (exit 2), as an empty
# reply does.
printf 'Notes: the tool runs each night and lists the files it changed.\n' > "$work/nightly.md"
said="$(printf 'Editorial report: tightened one sentence.\n\nNotes: the tool runs each night and lists the files it changed.\n')"
for m in eli5 technical; do
  rm -f "$out"; FAKE_MODE=said FAKE_RESULT="$said" bash "$RENDER" --mode "$m" --source "$work/nightly.md" --out "$out" >/dev/null 2>&1; rc=$?
  [ "$rc" -eq 0 ] && [ "$(cat "$out")" = "$said" ] && ok "n22 ($m): a reply that opens with a report line keeps it" \
    || bad "n22 ($m): a reply that opens with a report line keeps it (rc $rc, got: $(cat "$out" 2>/dev/null))"
done
said="$(printf '%s\n\n---\n\nEdit report: nothing to change.\n' '📣 respeak · technical')"
rm -f "$out"; err="$(FAKE_MODE=said FAKE_RESULT="$said" bash "$RENDER" --mode technical --source "$work/nightly.md" --out "$out" 2>&1 >/dev/null)"; rc=$?
check "n22: a reply that is only a report fails (exit 2)" 2 "$rc"
[ ! -e "$out" ] && ok "...and writes no file" || bad "...and writes no file (got: $(cat "$out"))"
# Review 2 F1: a setext heading (a title underlined with --- or ===) after the
# report line is a heading too, so the section below it stays.
printf '# Tools\n\nThe tool runs.\n\n---\n\nThe tool writes an edit report for each run.\n\nUsage\n-----\n\nRun it each night.\n' > "$work/usage.md"
for u in ----- =====; do
  said="$(printf '# Tools\n\nThe tool runs.\n\n---\n\n**Edit report:** the tool writes one for each run.\n\nUsage\n%s\n\nRun it each night.\n' "$u")"
  rm -f "$out"; FAKE_MODE=said FAKE_RESULT="$said" bash "$RENDER" --mode technical --source "$work/usage.md" --out "$out" >/dev/null 2>&1; rc=$?
  [ "$rc" -eq 0 ] && [ "$(cat "$out")" = "$said" ] && ok "n22: a report line with a setext heading ($u) below it stays" \
    || bad "n22: a report line with a setext heading ($u) below it stays (rc $rc, got: $(cat "$out" 2>/dev/null))"
done
# Review 2 F2: a front matter's closing --- is never the break, so a body that
# opens with a report line keeps it; a trailing report below a real break in
# such a file still leaves it.
printf -- '---\nstatus: current\n---\n\nThe cache is warm.\n' > "$work/front.md"
said="$(printf -- '---\nstatus: current\n---\n\nEditorial report: tightened.\n\nThe cache is warm.\n')"
rm -f "$out"; FAKE_MODE=said FAKE_RESULT="$said" bash "$RENDER" --mode technical --source "$work/front.md" --out "$out" >/dev/null 2>&1; rc=$?
[ "$rc" -eq 0 ] && [ "$(cat "$out")" = "$said" ] && ok "n22: a front matter's closing --- is not the break: the body's report line stays" \
  || bad "n22: a front matter's closing --- is not the break: the body's report line stays (rc $rc, got: $(cat "$out" 2>/dev/null))"
said="$(printf -- '---\nstatus: current\n---\n\nThe cache is warm.\n\n---\n\nEdit report: no change.\n')"
rm -f "$out"; FAKE_MODE=said FAKE_RESULT="$said" bash "$RENDER" --mode technical --source "$work/front.md" --out "$out" >/dev/null 2>&1; rc=$?
[ "$rc" -eq 0 ] && cmp -s "$out" "$work/front.md" && ok "n22: below a front matter a trailing report after a break still leaves the file" \
  || bad "n22: below a front matter a trailing report after a break still leaves the file (rc $rc, got: $(cat "$out" 2>/dev/null))"
# Review 2 F3: CRLF line ends are stripped as LF ones.
printf '# T\r\n\r\nThe cache is warm.\r\n' > "$work/crlf.md"
said="$(printf '# T\r\n\r\nThe cache is warm.\r\n\r\n---\r\n\r\nEdit report: no change.\r\n')"
rm -f "$out"; FAKE_MODE=said FAKE_RESULT="$said" bash "$RENDER" --mode technical --source "$work/crlf.md" --out "$out" >/dev/null 2>&1; rc=$?
[ "$rc" -eq 0 ] && cmp -s "$out" "$work/crlf.md" && ok "n22: with CRLF line ends the trailing report leaves the file" \
  || bad "n22: with CRLF line ends the trailing report leaves the file (rc $rc, got: $(od -c "$out" 2>/dev/null | tail -3))"
said="$(printf -- '---\r\n\r\nEdit report: nothing to change.\r\n')"
rm -f "$out"; FAKE_MODE=said FAKE_RESULT="$said" bash "$RENDER" --mode technical --source "$work/nightly.md" --out "$out" >/dev/null 2>&1; rc=$?
check "n22: with CRLF line ends a reply that is only a report fails (exit 2)" 2 "$rc"
[ ! -e "$out" ] && ok "...and writes no file" || bad "...and writes no file (got: $(cat "$out"))"
# --- a narrative keeps its lead; an --out that is the source is refused ------
printf 'cutover notes: 3 of 3 checks pass; approve by Friday\n' | tee "$work/notes.txt" > "$work/notes.before"
said='📣 respeak · bluf
The cutover is ready: 3 of 3 checks pass.
Decision needed by Friday: approve the cutover.
```sh
# verify before approving
```
'
rm -f "$out"; FAKE_MODE=said FAKE_RESULT="$said" bash "$RENDER" --mode bluf --source "$work/notes.txt" --out "$out" >/dev/null 2>&1; rc=$?
check "render: a prose-led narrative with a fenced comment renders" 0 "$rc"
[ "$(cat "$out")" = "$(printf '%s' "$said" | sed 1d)" ] && ok "...keeping every line below the marker" || bad "...keeping every line below the marker (got: $(cat "$out"))"
# The marker counts only as the first non-blank line: one quoted mid-narrative
# is narrative, and a preamble above a top marker costs nothing below it.
body='The narrator opened twice in one session.
Decision needed by Friday: keep one opening.
📣 respeak · eli5
and nothing followed it.'
for k in mid pre; do
  [ "$k" = mid ] && said2="$body" || said2="$(printf 'Here is the narrative:\n📣 respeak · bluf\n%s' "$body")"
  rm -f "$out"; FAKE_MODE=said FAKE_RESULT="$said2" bash "$RENDER" --mode bluf --source "$work/notes.txt" --out "$out" >/dev/null 2>&1; rc=$?; got="$(cat "$out" 2>/dev/null)"
  [ "$rc" -eq 0 ] && [ "${got%"$body"}" != "$got" ] && ok "render: a marker past the first line ($k) loses nothing of the narrative" || bad "render: a marker past the first line ($k) loses nothing of the narrative (rc $rc, got: $got)"
done
ln -s notes.txt "$work/notes-link.md"; ln -s . "$work/here"
for o in "$work/notes.txt" ./notes.txt "$work/notes-link.md" "$work/here/notes.txt"; do
  : > "$FAKE_LOG"; cp "$work/notes.before" "$work/notes.txt"; err="$(cd "$work" && FAKE_MODE=said FAKE_RESULT="$said" bash "$RENDER" --mode bluf --source "$work/notes.txt" --out "$o" 2>&1 >/dev/null)"; rc=$?
  check "render: --out $o, the source, refuses (exit 2)" 2 "$rc"
  [ "$(printf '%s\n' "$err" | grep -c .)" -eq 1 ] && cmp -s "$work/notes.txt" "$work/notes.before" && ok "...in one stderr line, the source byte-identical" || bad "...in one stderr line, the source byte-identical (stderr: $err)"
  no_runner "...before any runner starts"
done

# --- ADV10-3: an account failure is exit 4, and nothing reaches --out -------
rm -f "$out"
err="$(FAKE_MODE=limit bash "$RENDER" --mode technical --source "$src" --out "$out" 2>&1 >/dev/null)"; rc=$?
check "render: is_error with a usage-limit result exits 4" 4 "$rc"
check_out "...with the account-failure line" 'respeak-render: account failure: Claude AI usage limit reached|1790000000$' "$err"
if [ ! -e "$out" ]; then ok "...and writes no --out"; else bad "...and writes no --out"; fi
rm -f "$out"; err="$(FAKE_MODE=iserr bash "$RENDER" --mode technical --source "$src" --out "$out" 2>&1 >/dev/null)"; rc=$?
check "render: is_error with any other result exits 2" 2 "$rc"
if [ ! -e "$out" ]; then ok "...and writes no --out"; else bad "...and writes no --out"; fi
rm -f "$out"; FAKE_MODE=maxturns bash "$RENDER" --mode technical --source "$src" --out "$out" >/dev/null 2>&1; rc=$?
check "render: a subtype other than success exits 2" 2 "$rc"
if [ ! -e "$out" ]; then ok "...and writes no --out"; else bad "...and writes no --out"; fi
err="$(FAKE_MODE=login bash "$RENDER" --mode technical --source "$src" --out "$out" 2>&1 >/dev/null)"; rc=$?
check "render: a runner exiting 1 with /login on stderr exits 4" 4 "$rc"
check_out "...with the account-failure line" 'respeak-render: account failure: Invalid API key' "$err"
FAKE_MODE=crash bash "$RENDER" --mode technical --source "$src" --out "$out" >/dev/null 2>&1; rc=$?
check "render: any other runner error stays exit 2" 2 "$rc"
# ADV11-5: every measured phrasing is an account failure, and so is one
# printed as plain text outside JSON; the guard against the pattern drifting.
for phrase in '5-hour limit reached ∙ resets 3pm' 'Weekly limit reached ∙ resets Mon 9am' 'API Error: 429 rate_limit_error'; do
  rm -f "$out"; FAKE_MODE=result FAKE_RESULT="$phrase" bash "$RENDER" --mode technical --source "$src" --out "$out" >/dev/null 2>&1; rc=$?
  check "render: is_error result '$phrase' exits 4" 4 "$rc"
done
err="$(FAKE_MODE=text FAKE_TEXT='Claude AI usage limit reached|1790000000' bash "$RENDER" --mode technical --source "$src" --out "$out" 2>&1 >/dev/null)"; rc=$?
check "render: a plain-text usage limit on stdout with exit 1 exits 4" 4 "$rc"
check_out "...with that line" 'respeak-render: account failure: Claude AI usage limit reached|1790000000$' "$err"
FAKE_MODE=text FAKE_TEXT=boom bash "$RENDER" --mode technical --source "$src" --out "$out" >/dev/null 2>&1; rc=$?
check "render: a plain-text boom with exit 1 stays exit 2" 2 "$rc"
cp "$fx/README.md" "$work/README.before"
FAKE_MODE=login bash "$README_RENDER" --repo "$fx" >/dev/null 2>&1; rc=$?
check "readme-render: an account failure passes through as exit 4" 4 "$rc"
if cmp -s "$fx/README.md" "$work/README.before"; then ok "...and leaves README.md untouched"
else bad "...and leaves README.md untouched"; fi

# --- ADV10-6: a failed render leaves the source byte-identical --------------
sed 's/^Status: version .*/Status: version `0.0.0`, rendered `2000-01-01`, `0` unittest cases and `0` bash suites./' "$src" > "$work/source.before"
cp "$work/source.before" "$src"
(cd "$fx" && git init -q && git add -A && git -c user.name=t -c user.email=t@t commit -qm fixture)
FAKE_MODE=crash bash "$README_RENDER" --repo "$fx" >/dev/null 2>&1; rc=$?
check "readme-render: a runner exiting 1 exits 2" 2 "$rc"
if cmp -s "$src" "$work/source.before" && [ -z "$(git -C "$fx" status --short)" ]; then
  ok "...and leaves the source byte-identical, git status empty"
else bad "...and leaves the source byte-identical, git status empty ($(git -C "$fx" status --short | tr '\n' ' '))"; fi
rm -rf "$fx/.git"

# --- ruling 10: the renderer keeps the source's final newline ---------------
rm -f "$out"
FAKE_MODE=nonl bash "$RENDER" --mode technical --source "$src" --out "$out" >/dev/null 2>&1; rc=$?
check "render: a result without a final newline, from a source with one (exit 0)" 0 "$rc"
if [ "$(tail -c 1 "$out" | od -An -c | tr -d ' ')" = '\n' ] && [ "$(tail -c 2 "$out" | od -An -c | tr -d ' ')" != '\n\n' ]; then
  ok "...writes an output ending in exactly one newline"
else bad "...writes an output ending in exactly one newline"; fi
printf '%s' "$(cat "$src")" > "$work/nonl-src.md"
bash "$RENDER" --mode technical --source "$work/nonl-src.md" --out "$out" >/dev/null 2>&1; rc=$?
if [ "$rc" -eq 0 ] && [ "$(tail -c 1 "$out" | od -An -c | tr -d ' ')" != '\n' ]; then
  ok "render: a source without a final newline gives an output without one"
else bad "render: a source without a final newline gives an output without one (rc $rc)"; fi

# --- ADV6-6: readme-render.sh writes and stamps only a verified render ------
cp "$fx/README.md" "$work/README.before"
FAKE_MODE=banned bash "$README_RENDER" --repo "$fx" >/dev/null 2>&1; rc=$?
check "readme-render: a render that fails the gate exits 1" 1 "$rc"
if cmp -s "$fx/README.md" "$work/README.before" && [ ! -f "$fx/design/readme/rendered.sha256" ]; then
  ok "...and leaves README.md byte-identical, unstamped"
else bad "...and leaves README.md byte-identical, unstamped"; fi
bash "$README_RENDER" --repo "$fx" >/dev/null 2>&1; rc=$?
check "readme-render: a verified render writes and stamps (exit 0)" 0 "$rc"
if cmp -s "$fx/README.md" "$src" && bash "$REPO_ROOT/scripts/readme-fresh.sh" --repo "$fx" >/dev/null; then
  ok "...and readme-fresh reads it fresh"
else bad "...and readme-fresh reads it fresh"; fi
if ls -d "$fx"/.readme-render.* >/dev/null 2>&1; then bad "readme-render: no temp directory is left behind"
else ok "readme-render: no temp directory is left behind"; fi

# --- R9: the status step writes the manifest's version; no line, no render --
today="$(date +%Y-%m-%d)"
if grep -q -x "Status: version \`9.8.7\`, rendered \`$today\`, \`0\` unittest cases and \`0\` bash suites." "$fx/README.md"; then
  ok "readme-render: the README's status line names the manifest's version"
else bad "readme-render: the README's status line names the manifest's version ($(grep '^Status' "$fx/README.md"))"; fi
grep -v '^Status: version' "$src" > "$work/nostatus.md" && cp "$work/nostatus.md" "$src"
cp "$fx/README.md" "$work/README.before"; : > "$FAKE_LOG"
err="$(bash "$README_RENDER" --repo "$fx" 2>&1 >/dev/null)"; rc=$?
check "readme-render: a source without a status line exits 2" 2 "$rc"
check_out "...and says so" "readme-render: no status line in design/readme/source.md" "$err"
if cmp -s "$fx/README.md" "$work/README.before"; then ok "...and leaves README.md untouched"
else bad "...and leaves README.md untouched"; fi
no_runner "...and starts no runner"

# --- R15: the render runs as a marked helper, refused past depth 2 --------
# relay-r1 section 10: the runner sees CLAUDE_SESSION_DEPTH one deeper and
# CLAUDE_SESSION_HELPER=1, with RELAY_ROW and CLAUDE_SESSION_MAX_TURNS as
# given; at depth 2 (or a depth that is not an integer) nothing runs or is
# written. HOME and the XDG homes are temp dirs here, so the python that
# carries PyYAML is resolved first, under the caller's HOME.
py_real="${PYTHON:-$(python3 -c 'import sys; print(sys.executable)')}"
cp "$work/source.before" "$src"; printf '# Fixture\n\nThe old text.\n' > "$fx/README.md"
rm -f "$fx/design/readme/rendered.sha256"
snap() { (cd "$fx" && find . -exec ls -ld {} + 2>/dev/null | awk '{print $1, $5, $NF}'; find . -type f -exec cksum {} +) | sort; }
mkdir -p "$work/home" "$work/xdg-config" "$work/xdg-state"
helper() { HOME="$work/home" XDG_CONFIG_HOME="$work/xdg-config" XDG_STATE_HOME="$work/xdg-state" \
  PYTHON="$py_real" RESPEAK_PYTHON="${RESPEAK_PYTHON:-$py_real}" "$@"; }
: > "$FAKE_LOG"
helper env CLAUDE_SESSION_DEPTH=1 RELAY_ROW=r15-case CLAUDE_SESSION_MAX_TURNS=7 FAKE_MODE=crash \
  bash "$README_RENDER" --repo "$fx" >/dev/null 2>&1; rc=$?
check "readme-render: at CLAUDE_SESSION_DEPTH=1 the runner runs (a crash here, exit 2)" 2 "$rc"
check_out "...and sees depth 2, CLAUDE_SESSION_HELPER=1, RELAY_ROW and CLAUDE_SESSION_MAX_TURNS as given" \
  'session: depth=2 helper=1 row=r15-case turns=7' "$(cat "$FAKE_LOG")"
for depth in 2 x1; do
  : > "$FAKE_LOG"; before="$(snap)"
  err="$(helper env CLAUDE_SESSION_DEPTH=$depth RELAY_ROW=r15-case bash "$README_RENDER" --repo "$fx" 2>&1 >/dev/null)"; rc=$?
  check "readme-render: CLAUDE_SESSION_DEPTH=$depth is refused (exit 2)" 2 "$rc"
  check_out "...and says why" "readme-render: CLAUDE_SESSION_DEPTH=$depth" "$err"
  no_runner "...and starts no runner"
  if [ "$(snap)" = "$before" ]; then ok "...and writes nothing"
  else bad "...and writes nothing"; fi
done

alive=0; for d in $decoys; do kill -0 "$d" 2>/dev/null && alive=$((alive + 1)); done
check "the survivor cases passed with all five decoys alive (ADV11-4)" 5 "$alive"

# --- design/41 (the refuter's F2): the retry never orders a suggest reword --
rroot="$work/plugin-sg"; cp -R "$REPO_ROOT/plugin" "$rroot"
cat > "$rroot/corpus/packs/agentik-house/suggestions.yaml" <<'YAML'
version: 1
categories:
  ledger_idiom:
    entries:
      - pattern: '\bheld (by|for)\b'
        severity: suggest
        fix: '"waits for"'
        provenance: owner-preference
YAML
: > "$work/prompts.txt"
rm -f "$out"; FAKE_PROMPTS="$work/prompts.txt" FAKE_MODE=said \
  FAKE_RESULT="$(printf '# Fixture\n\nThis design is load-bearing, and the fix is held for the owner.\n')" \
  CLAUDE_PLUGIN_ROOT="$rroot" bash "$RENDER" --mode technical --source "$src" --out "$out" --max-rounds 2 >/dev/null 2>"$work/sg.err"; rc=$?
check "render: an error hit with a suggest hit still fails after 2 rounds (exit 1)" 1 "$rc"
check_out "...the round's report on stderr lists the candidate" 'held for: "This design is load-bearing' "$(cat "$work/sg.err")"
retry="$(awk 'f; /^=====PROMPT=====$/ {n++; f = (n == 2)}' "$work/prompts.txt")"
check_out "...the retry's header names error-severity hits alone" 'rewrite to clear every error-severity hit below ---' "$retry"
check_out "...the retry's report keeps the error hit" 'load-bearing' "$(printf '%s' "$retry" | sed -n '/previous attempt failed/,$p')"
if printf '%s\n' "$retry" | grep -q '^suggest:\|held for: "'; then bad "...the retry's appended report holds no suggest block"
else ok "...the retry's appended report holds no suggest block"; fi

# --- ag1-vocabulary: RESPEAK_RUNNER=agy (auto-detected from agy command) -----
cat > "$work/bin/agy" <<'SH'
#!/bin/bash
echo "agy-args: $*" >> "$FAKE_LOG"
prompt=""
prev=""
for a in "$@"; do
  if [ "$prev" = "-p" ]; then prompt="$a"; fi
  prev="$a"
done
[ -z "$prompt" ] && prompt="$(cat)"
[ -n "${FAKE_PROMPTS:-}" ] && printf '=====AGY_PROMPT=====\n%s\n' "$prompt" >> "$FAKE_PROMPTS"
case "${FAKE_MODE:-ok}" in
  quota) printf '%s\n' '{"status": "ERROR", "response": "Quota exceeded: resource_exhausted"}' ; exit 1 ;;
  *) printf '%s\n' '{"conversation_id": "c1", "status": "SUCCESS", "response": "📣 respeak · technical\n# Fixture\n\nThe cache is warm.\n"}' ;;
esac
SH
chmod +x "$work/bin/agy"
: > "$FAKE_LOG"; : > "$work/agy-prompts.txt"; rm -f "$out"
FAKE_PROMPTS="$work/agy-prompts.txt" RESPEAK_RENDER_CMD="$work/bin/agy" \
  bash "$RENDER" --mode technical --source "$src" --out "$out" >/dev/null 2>&1; rc=$?
check "render: agy runner succeeds and writes clean narrative (exit 0)" 0 "$rc"
check_out "...passes --mode plan and --output-format json" '--mode plan --disable-slash-commands --output-format json' "$(cat "$FAKE_LOG")"
check_out "...inlines system_instructions in prompt" '<system_instructions>' "$(cat "$work/agy-prompts.txt")"
rm -f "$out"
err="$(FAKE_MODE=quota RESPEAK_RENDER_CMD="$work/bin/agy" bash "$RENDER" --mode technical --source "$src" --out "$out" 2>&1 >/dev/null)"; rc=$?
check "render: agy quota error exits 4" 4 "$rc"
check_out "...with account failure message" 'respeak-render: account failure: Quota exceeded' "$err"

: > "$FAKE_LOG"
for opt in --mode --source --out --contract --max-rounds; do
  err="$(bash "$RENDER" "$opt" 2>&1)"; rc=$?
  check "render: missing $opt value" 2 "$rc"
  check_out "...names $opt" "$opt requires a value" "$err"
done
err="$(bash "$RENDER" --mode invalid --source "$src" --out "$out" 2>&1)"
check "render: invalid mode" 2 "$?"
check_out "...names the mode" "--mode must be" "$err"
err="$(bash "$RENDER" --mode technical --source "$src" --out "$out" --contract "$work/missing" 2>&1)"
check "render: missing contract" 2 "$?"
check_out "...names the contract" "contract not found" "$err"
no_runner "bad options never start the runner"
python3 -c 'print("x" * 122881)' > "$work/large.md"
err="$(RESPEAK_RENDER_CMD="$work/bin/agy" bash "$RENDER" --mode technical --source "$work/large.md" --out "$out" 2>&1)"; rc=$?
check "render: oversized agy prompt" 2 "$rc"
check_out "...names the prompt limit" "agy prompt exceeds" "$err"
no_runner "...never starts the runner"

echo; echo "$pass passed, $fail failed"; [ "$fail" -eq 0 ]
