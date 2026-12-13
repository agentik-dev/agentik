# agentik-runner: the runner core, a standard-library-only package that each
# consumer vendors by commit sha (scripts/vendor). `make check` is the gate.
# Tests and lint run under the floor, /usr/bin/python3 (3.9), and under a
# python3.12 that runs, where one is found (PATH first, then `uv python find`);
# a red under either is the target's red. Records are out (`agentik records`).

FLOOR ?= /usr/bin/python3
# Unset: found once here. Set, even empty (PY312= runs the floor alone): kept as given.
ifeq ($(origin PY312),undefined)
PY312 := $(shell for p in "$$(command -v python3.12 2>/dev/null)" "$$(uv python find 3.12 2>/dev/null)"; do [ -n "$$p" ] && "$$p" -c '' >/dev/null 2>&1 && { echo "$$p"; break; }; done)
endif
# compileall skips a file whose name lacks .py, so scripts/vendor is compiled by name too.
COMPILE_VENDOR = -c 'import sys; compile(open(sys.argv[1]).read(), sys.argv[1], "exec")' scripts/vendor

.PHONY: help check check-unlocked test lint hygiene hygiene-range

help:  ## list the targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | sed 's/:.*## /: /'

check:  ## the gate, one per tree (.check.lock), walled at 600 s
	scripts/bounded --lock .check.lock --wall 600 -- $(MAKE) check-unlocked

check-unlocked: test lint hygiene  ## the gate unbounded: test, lint, hygiene

test:  ## the suite under the floor, then under python3.12 where one runs (each says which ran)
	@echo "test: $(FLOOR)"
	$(FLOOR) -m unittest discover -s tests
	@if [ -n "$(PY312)" ]; then echo "test: $(PY312)"; else echo "test: no python3.12 runs here; the floor alone ran"; fi
	@if [ -n "$(PY312)" ]; then "$(PY312)" -m unittest discover -s tests; fi

lint:  ## byte-compile the package, the vendor script and the tests under both interpreters
	@echo "lint: $(FLOOR)"
	$(FLOOR) -m compileall -q agentik_runner scripts/vendor tests
	$(FLOOR) $(COMPILE_VENDOR)
	@if [ -n "$(PY312)" ]; then echo "lint: $(PY312)"; else echo "lint: no python3.12 runs here; the floor alone ran"; fi
	@if [ -n "$(PY312)" ]; then "$(PY312)" -m compileall -q agentik_runner scripts/vendor tests && "$(PY312)" $(COMPILE_VENDOR); fi

hygiene:  ## the vendored copies' pins, then the public-hygiene scan
	shasum -a 256 -c --status scripts/vendored.sha256 || { shasum -a 256 -c scripts/vendored.sha256; exit 2; }
	scripts/hygiene

hygiene-range:  ## the public-hygiene scan of a commit range, RANGE=<a>..<b>: what gate land and gate publish run on a branch's span and a merge message
	@[ -n "$(RANGE)" ] || { echo "hygiene-range: RANGE=<a>..<b> names the span"; exit 2; }
	scripts/hygiene --require-private --commits "$(RANGE)"
