#!/bin/bash
# Tests for scripts/bounded (the runner `make check` goes through): the wall, the lock, the load
# breaker, the exit, and ADV10-2, 4 and 5. Bash 3.2 compatible.
#
# Run: bash tests/test_bounded.sh   (BOUNDED=<path> runs the suite against another copy)
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
BOUNDED="${BOUNDED:-$(cd "$HERE/.." && pwd)/scripts/bounded}"
# Every bound on elapsed time and every wait's ceiling below is a number times this, tests/_timing.py's
# factor: 1 runs the suite under the numbers it is written with, and what is no whole number over 0 is 3.
F="${AGENTIK_TEST_TIME_FACTOR:-3}"
case "$F" in ''|0*|*[!0-9]*) F=3 ;; esac
pass=0; fail=0
check() { if [ "$2" = "$3" ]; then pass=$((pass + 1)); echo "ok   - $1"; else fail=$((fail + 1)); echo "FAIL - $1 (expected $2, got $3)"; fi; }

# running CMDLINE: how many processes have CMDLINE as their whole command line.
running() { pgrep -fx "$1" | wc -l | tr -d ' '; }
# gone CMDLINE: waits up to 3 s, times F, for every process matching CMDLINE to exit.
gone() { i=0; while [ "$i" -lt $((30 * F)) ] && [ "$(running "$1")" != 0 ]; do sleep 0.1; i=$((i + 1)); done; }
last() { tail -1 "$1" 2>/dev/null; }

# Survivor markers carry this run's pid and are matched whole (pgrep -fx), so a sibling worktree
# running this suite is never counted (review ADV11-4). The decoys are what an unanchored pattern
# would count: each marker with a digit appended, alive through every survivor case.
m353="sleep 353.$$"; m32="sleep 32.$$"
decoys=""
base="$(CDPATH= cd -- "${TMPDIR:-/tmp}" && pwd -P)" || exit 1
work="$(mktemp -d "$base/agentik.XXXXXXXXXX")" || exit 1
[[ $work == "$base"/agentik.?????????? && -d $work && ! -L $work && -O $work ]] || exit 1
[[ "$(CDPATH= cd -- "$work" && pwd -P)" == "$work" ]] || exit 1
trap 'kill $decoys 2>/dev/null; pkill -fx "$m353" 2>/dev/null; pkill -fx "$m32" 2>/dev/null; rm -rf "${work:?}"' EXIT
for m in "$m353" "$m32"; do perl -e 'sleep 900' -- ${m}7 & decoys="$decoys $!"; disown $!; done

# The three stop-line cases run bounded at depth 0 (env -u BOUNDED_DEPTH): under make check this
# suite runs inside bounded, where a stop reads `bounded: nested stop: <why>` (ADV11-2).
# The wall: the whole group dies, the runner exits 124 well inside the command's own 30 s.
t0=$(date +%s)
BOUNDED_GRACE=1 env -u BOUNDED_DEPTH python3 "$BOUNDED" --wall 1 -- sh -c 'echo $$ > "$1"; exec sleep 30' sh "$work/pid" 2>"$work/wall.err"
rc=$?; elapsed=$(( $(date +%s) - t0 ))
check "the wall exits 124" 124 "$rc"
check "...in under $((5 * F)) s" yes "$([ "$elapsed" -lt $((5 * F)) ] && echo yes || echo "no ($elapsed s)")"
check "...with no survivor" dead "$(kill -0 "$(cat "$work/pid")" 2>/dev/null && echo alive || echo dead)"
check "...and its last stderr line is the wall stop (ADV10-4)" "bounded: stop: wall" "$(last "$work/wall.err")"

# The lock: a live holder (this shell) refuses the second runner with 2, and the command never runs.
mkdir "$work/lock"; echo "$$ $(date +%s)" > "$work/lock/owner"
env -u BOUNDED_DEPTH python3 "$BOUNDED" --lock "$work/lock" -- touch "$work/ran" 2>"$work/lock.err"
check "a lock held by a live pid refuses with 2" 2 "$?"
check "...and the command does not run" absent "$([ -e "$work/ran" ] && echo present || echo absent)"
check "...and its last stderr line is the lock stop (ADV10-4)" "bounded: stop: lock" "$(last "$work/lock.err")"
rm -rf "$work/lock"

# The command's own exit passes through, and the lock (a flock file kept after the run) is free again.
python3 "$BOUNDED" --lock "$work/lock" -- sh -c 'exit 7'
check "the command's own exit passes through" 7 "$?"
python3 "$BOUNDED" --lock "$work/lock" -- true
check "a second run after the first takes the lock and runs" 0 "$?"

# ADV10-4: a load refusal exits 2 before the command runs, and says so on its last stderr line.
# Inside a gate job bounded skips its load rule, so this case drops the job's name too.
BOUNDED_LOADAVG=1000 BOUNDED_LOAD_MAX=1 BOUNDED_LOAD_POLL=1 \
  env -u BOUNDED_DEPTH -u CLAUDE_SESSION_GATE_JOB python3 "$BOUNDED" --load 4 -- touch "$work/loaded" 2>"$work/load.err"
check "a load refusal exits 2" 2 "$?"
check "...its last stderr line is the load stop" "bounded: stop: load" "$(last "$work/load.err")"
check "...and the command does not run" absent "$([ -e "$work/loaded" ] && echo present || echo absent)"

# ADV10-5: two runners started together on one lock file; exactly one runs, the other exits 2. The
# command holds the lock until the other runner's exit is on disk, however late that one started.
mkdir "$work/race" "$work/race.ended"
race() {
  python3 "$BOUNDED" --lock "$work/race.lock" -- sh -c 'touch "$1/$$"
    i=0; while [ "$i" -lt "$2" ] && [ -z "$(ls "$1.ended")" ]; do sleep 0.1; i=$((i + 1)); done' \
    sh "$work/race" $((100 * F)) 2>"$work/race$1.err"
  rc=$?; touch "$work/race.ended/$1"; return "$rc"
}
race 1 & r1=$!
race 2 & r2=$!
wait "$r1"; rc1=$?; wait "$r2"; rc2=$?
check "two runners on one lock: exactly one marker (ADV10-5)" 1 "$(ls "$work/race" | wc -l | tr -d ' ')"
check "...and one runner exits 2" 1 "$( { [ "$rc1" = 2 ] && echo x; [ "$rc2" = 2 ] && echo x; } | wc -l | tr -d ' ')"

# ADV10-5: a leftover mkdir-era lock directory whose owner pid is dead is removed, and the run goes ahead.
sh -c 'exit 0' & dead=$!; wait "$dead"
mkdir "$work/old.lock"; echo "$dead $(date +%s)" > "$work/old.lock/owner"
python3 "$BOUNDED" --lock "$work/old.lock" -- true 2>/dev/null
check "a lock directory with a dead owner is removed and the run goes ahead (ADV10-5)" 0 "$?"

# ADV10-5: a live holder is never taken over, at any age (the old copy took a lock older than 900 s).
mkdir "$work/aged.lock"; echo "$$ $(( $(date +%s) - 1000 ))" > "$work/aged.lock/owner"
python3 "$BOUNDED" --lock "$work/aged.lock" -- touch "$work/aged" 2>/dev/null
check "a live holder 1000 s old still refuses with 2 (ADV10-5)" 2 "$?"
check "...and the command does not run" absent "$([ -e "$work/aged" ] && echo present || echo absent)"

# ADV10-2: bounded's whole group SIGKILLed once its command runs leaves no survivor of the command.
# STARTED waits for the command's process, sys.argv[-2], for at most sys.argv[-1] s.
STARTED='
def started():
    end = time.monotonic() + float(sys.argv[-1])
    while subprocess.run(["pgrep", "-fx", sys.argv[-2]], stdout=subprocess.DEVNULL).returncode:
        if time.monotonic() > end:
            sys.exit("the command never started: " + sys.argv[-2])
        time.sleep(0.05)
'
said=$(BOUNDED_GRACE=1 python3 -c "import os, signal, subprocess, sys, time$STARTED"'
p = subprocess.Popen([sys.executable, sys.argv[1], "--wall", "20", "--"] + sys.argv[2].split(),
                     preexec_fn=os.setsid, stderr=subprocess.DEVNULL)
started()
os.killpg(p.pid, signal.SIGKILL)
p.wait()
print("killed")
' "$BOUNDED" "$m353" $((10 * F)))
gone "$m353"
check "a SIGKILLed group leaves no $m353 behind (ADV10-2)" "killed 0" "$said $(running "$m353")"

# S13b: TERM, then INT and HUP 0.2 s apart, give one cut: the first signal's 143, no traceback,
# no survivor (the old copy re-entered the cut on the last signal and exited 129).
rc=$(BOUNDED_GRACE=2 python3 -c "import signal, subprocess, sys, time$STARTED"'
p = subprocess.Popen([sys.executable, sys.argv[1], "--wall", "20", "--",
                      "sh", "-c", "trap \"\" TERM; " + sys.argv[3]], stderr=open(sys.argv[2], "w"))
started()
for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
    p.send_signal(s); time.sleep(0.2)
print(p.wait())
' "$BOUNDED" "$work/cut.err" "$m32" $((10 * F)))
gone "$m32"
check "TERM, INT, HUP give one cut: 143, no traceback, no survivor (S13b)" "143 0 0" \
  "$rc $(grep -c Traceback "$work/cut.err") $(running "$m32")"

alive=0; for d in $decoys; do kill -0 "$d" 2>/dev/null && alive=$((alive + 1)); done
check "the survivor cases passed with both decoys alive (ADV11-4)" 2 "$alive"

echo "$pass passed, $fail failed"
[ "$fail" -eq 0 ]
