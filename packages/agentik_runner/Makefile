# agentik-runner: the runner core, a standard-library-only package that each
# consumer takes as a bundle the root's `make build-plugins` writes. `make check` is the gate.
# Tests and lint run under the floor, /usr/bin/python3 (3.9), and under a
# python3.12 that runs, where one is found (PATH first, then `uv python find`);
# a red under either is the target's red. Records are out (`agentik records`).

FLOOR ?= /usr/bin/python3
# Unset: found once here. Set, even empty (PY312= runs the floor alone): kept as given.
ifeq ($(origin PY312),undefined)
PY312 := $(shell for p in "$$(command -v python3.12 2>/dev/null)" "$$(uv python find 3.12 2>/dev/null)"; do [ -n "$$p" ] && "$$p" -c '' >/dev/null 2>&1 && { echo "$$p"; break; }; done)
endif

.PHONY: help check check-unlocked test lint hygiene hygiene-range

help:  ## list the targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | sed 's/:.*## /: /'

check:  ## the gate, one per tree (.check.lock), walled at 1800 s
	scripts/bounded --lock .check.lock --wall 1800 -- $(MAKE) check-unlocked

check-unlocked: test lint hygiene  ## the gate unbounded: test, lint, hygiene

# Both at once; in turn where the gate gives one CPU (AGENTIK_CPUS=1) or there is one Python.
# The driver of the two passes. It is no shell: a stop is only noted until both have started, and an
# INT, which a shell's background jobs ignore, reaches both and what their tests started. The first
# pass's output comes as it is written; the second's is held and printed whole once both have ended.
# Each pass has a temporary folder of its own under one that goes at every end, a stop included.
# A pass still there 2 s after a Ctrl-C gets a TERM, and 2 s after a TERM a KILL, inside the 5 s
# that scripts/bounded gives.
define SIDE_BY_SIDE
import contextlib, os, shutil, signal, subprocess, sys, tempfile, time

names, pythons, suite = sys.argv[1:3], sys.argv[3:5], sys.argv[5:]
env = {k: v for k, v in os.environ.items() if k != "SIDE_BY_SIDE"}
stops, runs = [], []
caught = [number for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
          if signal.getsignal(number) != signal.SIG_IGN]
for number in caught:
    signal.signal(number, lambda got, frame: stops.append(got))


def as_given():  # in a pass, before its Python starts: a stop that came meanwhile ends it
    for number in caught:
        signal.signal(number, signal.SIG_DFL)
    signal.pthread_sigmask(signal.SIG_SETMASK, mask)


def wait(seconds, heed_stops=False):
    end = time.monotonic() + seconds
    while any(run.poll() is None for run in runs) and time.monotonic() < end:
        if heed_stops and stops:
            return
        time.sleep(0.05)


top = tempfile.mkdtemp(prefix="passes-")
held = open(os.path.join(top, "held"), "a+b")
mask = signal.pthread_sigmask(signal.SIG_BLOCK, caught)
try:
    for name, python, log in zip(names, pythons, (sys.stdout.buffer, held)):
        log.write("test: {}\n{}\n".format(name, " ".join([python] + suite)).encode())
        log.flush()
        runs.append(subprocess.Popen(
            [python] + suite, env=dict(env, TMPDIR=tempfile.mkdtemp(dir=top)),
            stdout=None if len(runs) == 0 else held,
            stderr=None if len(runs) == 0 else subprocess.STDOUT, preexec_fn=as_given))
    signal.pthread_sigmask(signal.SIG_SETMASK, mask)
    for run in runs if stops else []:  # a stop from before a pass was there did not reach it
        run.send_signal(stops[0])
    wait(float("inf"), heed_stops=True)
    if stops and stops[0] == signal.SIGINT:
        wait(2)
finally:
    for number in (signal.SIGTERM, signal.SIGKILL):
        for run in runs:
            if run.poll() is None:
                run.send_signal(number)
        wait(2)
    for _ in range(5):
        shutil.rmtree(top, ignore_errors=True)
        if not os.path.exists(top):
            break
        for path, folders, _ in os.walk(top):  # a test cut short may have shut one
            for folder in folders:
                if not os.path.islink(os.path.join(path, folder)):
                    with contextlib.suppress(OSError):
                        os.chmod(os.path.join(path, folder), 0o700)
held.seek(0)
shutil.copyfileobj(held, sys.stdout.buffer)
sys.stdout.flush()
red = [(name, run.returncode) for name, run in zip(names, runs) if run.returncode]
for name, code in red:
    print("test: {}: the suite is red, exit {}".format(name, code), file=sys.stderr)
sys.exit(128 + stops[0] if stops else bool(red))
endef

.PHONY: test-boundary-runtime
test-boundary-runtime: test  ## the complete suite under the runtime import guard

ifeq ($(filter 1,$(AGENTIK_CPUS))$(if $(PY312),,absent),)
test: export SIDE_BY_SIDE := $(SIDE_BY_SIDE)
test:  ## the suite under the floor and under python3.12 where one runs (each says which ran)
	@PYTHONDONTWRITEBYTECODE=1 $(FLOOR) -I -c "$$SIDE_BY_SIDE" "$(FLOOR)" "$(PY312)" \
	"$(FLOOR)" "$(PY312)" -W error::ResourceWarning tests/guard.py
else
test:
	@echo "test: $(FLOOR)"
	PYTHONDONTWRITEBYTECODE=1 $(FLOOR) -W error::ResourceWarning tests/guard.py
	@if [ -n "$(PY312)" ]; then echo "test: $(PY312)"; else echo "test: no python3.12 runs here; the floor alone ran"; fi
	@if [ -n "$(PY312)" ]; then PYTHONDONTWRITEBYTECODE=1 "$(PY312)" -W error::ResourceWarning tests/guard.py; fi
endif

lint:  ## byte-compile the package and the tests under both interpreters
	@echo "lint: $(FLOOR)"
	$(FLOOR) -m compileall -q agentik_runner tests
	@if [ -n "$(PY312)" ]; then echo "lint: $(PY312)"; else echo "lint: no python3.12 runs here; the floor alone ran"; fi
	@if [ -n "$(PY312)" ]; then "$(PY312)" -m compileall -q agentik_runner tests; fi

hygiene:  ## the vendored copies' pins, then the public-hygiene scan
	shasum -a 256 -c --status scripts/vendored.sha256 || { shasum -a 256 -c scripts/vendored.sha256; exit 2; }
	scripts/hygiene

hygiene-range:  ## the public-hygiene scan of a commit range, RANGE=<a>..<b>: what gate land and gate publish run on a branch's span and a merge message
	@[ -n "$(RANGE)" ] || { echo "hygiene-range: RANGE=<a>..<b> names the span"; exit 2; }
	scripts/hygiene --require-private --commits "$(RANGE)"
