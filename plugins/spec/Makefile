# agentik-spec: the gate and the developer's targets (agentik-commons GUIDE sections 5 to 7).
# The shape is the sibling tools' Makefile: the suite runs from the working tree, under the dev
# interpreter and again under the 3.9 floor.

# The interpreter .python-version names (pyenv 3.12.7), never Apple's python3; resolved once,
# so no recipe line waits on the pyenv shim's rehash lock.
ifndef PY
PY := $(shell pyenv which python3 2>/dev/null || command -v python3)
endif
export PY
# The suite's build conventions: the plugin runs at a 3.9 floor on Apple's /usr/bin/python3.
FLOOR ?= /usr/bin/python3

.PHONY: check check-unlocked test lint doclint hygiene hygiene-range plugin-version-check \
	descriptions validate readme-top ledger doctor install stamp reqlint-sum reqlint-sum-write

# GUIDE section 5: one gate per tree (.check.lock), a 2520 s wall under the gate's verify limit, held off above load 4 x cores.
# A last stderr line `bounded: stop: lock|load|wall` is unrun, never red.
check:
	@$(PY) scripts/bounded --lock .check.lock --wall 2520 --load 4 -- $(MAKE) check-unlocked

# The hygiene scan runs last, so a red there still shows every other gate.
check-unlocked: test lint reqlint-sum doclint plugin-version-check descriptions validate readme-top ledger hygiene

# reqlint.py travels alone, told from another copy by its SHA-256: the sum file beside it holds
# that sum in `shasum -c` form; reqlint-sum-write writes it after a change to reqlint.py.
reqlint-sum:
	@shasum -a 256 -c --status plugin/lib/reqlint.sha256 || { echo "reqlint-sum: plugin/lib/reqlint.py differs from plugin/lib/reqlint.sha256; run make reqlint-sum-write"; exit 1; }

reqlint-sum-write:
	shasum -a 256 plugin/lib/reqlint.py > plugin/lib/reqlint.sha256

# The whole suite under $(PY) and under the floor, each test module in a process of its own,
# TEST_JOBS (else the cores) at a time, so the two runs fit the check's wall (scripts/test-suite).
# The modules that assert on elapsed time run after the rest, alone, one interpreter at a time.
TEST_ALONE = tests.test_s1a_skeleton tests.test_s2_intake tests.test_s4a_allocation_line \
	tests.test_s4c_intake_closes tests.test_sb1_store tests.test_sb2_gherkin_and_results \
	tests.test_sb2_trace
test:
	@[ -x "$(FLOOR)" ] || { printf 'test: minimum-Python check skipped, %s not found. Retry with Python 3.9:\n    make test FLOOR=/path/to/python3.9\n' "$(FLOOR)" >&2; exit 2; }
	@echo "test: $(PY) and the floor, $(FLOOR)"
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=plugin/lib $(PY) scripts/test-suite $(foreach m,$(TEST_ALONE),--alone $(m)) -s tests -t . -- $(PY) $(FLOOR)

# The syntax of every file, compiled in memory so no bytecode is written, then pyflakes over this repo's own code where the interpreter has it.
lint:
	PYTHONDONTWRITEBYTECODE=1 $(PY) -c 'import ast, sys; [ast.parse(open(f, encoding="utf-8").read(), f) for f in sys.argv[1:]]' plugin/lib/agentik-spec scripts/stamp scripts/test-suite
	PYTHONDONTWRITEBYTECODE=1 $(PY) -c 'import os, sys; [compile(open(os.path.join(d, f), encoding="utf-8").read(), os.path.join(d, f), "exec") for top in sys.argv[1:] for d, _, fs in os.walk(top) for f in fs if f.endswith(".py")]' plugin/lib tests
	@if $(PY) -m pyflakes --version >/dev/null 2>&1; then \
	echo "lint: pyflakes"; $(PY) -m pyflakes plugin/lib/spec plugin/lib/reqlint.py tests scripts/stamp scripts/test-suite plugin/lib/agentik-spec; \
	else echo "lint: pyflakes unrun, not installed for $(PY)"; fi

# scripts/doclint stays byte-identical across the repos (GUIDE section 6), held by its sum.
DOCLINT_SHA = 26eaf2c84aadb822f8d63a0257b063afcc0ba6d9bbcf1d2d856abe4c6388341f
doclint:
	@printf '%s  %s\n' $(DOCLINT_SHA) scripts/doclint | shasum -a 256 -c --status || { echo "doclint: scripts/doclint differs from the canonical copy (GUIDE section 6)"; exit 2; }
	$(PY) scripts/doclint

# The vendored copies' sums (agentik-commons' scripts/sync writes them), doclint's sum, then
# the public-hygiene scan; exit 1 on a hit outside .hygiene-allow.
hygiene:
	@shasum -a 256 -c --status scripts/vendored.sha256 || { shasum -a 256 -c scripts/vendored.sha256; echo "hygiene: a vendored copy differs; rerun agentik-commons' scripts/sync"; exit 2; }
	@printf '%s  %s\n' $(DOCLINT_SHA) scripts/doclint | shasum -a 256 -c --status || { echo "hygiene: scripts/doclint differs from the canonical copy (GUIDE section 6)"; exit 2; }
	$(PY) scripts/hygiene

# A commit range's scan, RANGE=<a>..<b>, as a landing runs it (GUIDE section 6).
hygiene-range:
	@[ -n "$(RANGE)" ] || { echo "hygiene-range: RANGE=<a>..<b> names the span"; exit 2; }
	$(PY) scripts/hygiene --require-private --commits "$(RANGE)"

plugin-version-check:
	PYTHONDONTWRITEBYTECODE=1 $(PY) scripts/plugin-version-check

descriptions:
	PYTHONDONTWRITEBYTECODE=1 $(PY) scripts/plugin-description-bytes plugin

validate:
	@command -v claude >/dev/null 2>&1 || { echo "validate: unrun, no claude on PATH"; exit 2; }
	$(PY) scripts/bounded --wall 60 -- claude plugin validate plugin/

readme-top:
	PYTHONDONTWRITEBYTECODE=1 $(PY) scripts/readme-top

# The ledger's rendered blocks are current (the decision-records design, section 6). A lint of
# this component's one named ledger, so it names the file: with no flag the installed tool reads
# the git top's, which holds none (hq ADR 142's ruling page, open points).
ledger:
	@command -v agentik >/dev/null 2>&1 || { echo "ledger: unrun, no agentik on PATH"; exit 2; }
	agentik decisions render --check --ledger DECISIONS.md

doctor:
	plugin/bin/agentik-spec doctor

# Optional, for developers: the plugin runs with no CLI. It refuses a dirty tree, then runs the
# plugin's own launcher's install-cli, which freezes plugin/lib under
# $(PREFIX)/share/agentik-spec/<hash>/ and writes $(PREFIX)/bin/agentik-spec and the
# `agentik` command. PREFIX defaults to $(HOME)/.local, so HOME or PREFIX aims it at a temp home.
PREFIX ?= $(HOME)/.local
install:
	@if [ -n "$$(git status --porcelain 2>/dev/null)" ] || ! git rev-parse --verify --quiet HEAD >/dev/null; then \
	echo "install: refused, the tree is dirty or has no HEAD; commit first" >&2; exit 2; fi
	plugin/bin/agentik-spec install-cli --prefix "$(PREFIX)"

# The landing's derived line (GUIDE section 7): plugin.json's version, STAMP_VERSION when given,
# else the next patch above the version at STAMP_BASE (main where empty); nothing else.
STAMP_BASE ?= main
stamp:
	$(PY) scripts/stamp --base "$(STAMP_BASE)"$(if $(STAMP_VERSION), --version "$(STAMP_VERSION)")
