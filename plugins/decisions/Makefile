# The interpreter .python-version names (pyenv 3.12.7; its first line the
# virtualenv agentik-decisions, its second the one before the rename, which pyenv
# takes while the first is absent: agentik-r1 c10), never Apple's python3; resolved
# once, so no recipe line waits on the pyenv shim's rehash lock.
ifndef PY
PY := $(shell pyenv which python3 2>/dev/null || command -v python3)
endif
export PY

# conventions section 5: `check` runs under scripts/bounded, one per tree by the
# lock file .check.lock (a flock), a 3400 s wall (the coordinator's ruling of 2026-12-23,
# as agentik-session has it), held off above load 4 x cores; r6 edge 1: every
# `claude` start is bounded too, and a machine without claude reads unrun.

.PHONY: wheel-smoke ruff mypy check check-unlocked gates test acceptance trace lint doclint hygiene plugin-version-check validate decisions doctor install venv readme

check:
	@$(PY) scripts/bounded --lock .check.lock --wall 3400 --load 4 -- $(MAKE) check-unlocked

check-unlocked: gates test acceptance lint doclint hygiene plugin-version-check validate decisions readme-check

# A truncated sidecar with one valid line can pass shasum -c on its own.
.PHONY: readme-check
readme-check:
	@if [ ! -f design/readme/source.md ]; then echo "readme: refused, absent design/readme/source.md"; exit 2; \
	elif hashes=$$(shasum -a 256 design/readme/source.md README.md) && \
	printf '%s\n' "$$hashes" | cmp -s - design/readme/rendered.sha256; then echo "readme: fresh"; \
	else echo "readme: stale, run make readme"; exit 2; fi

gates:
	@$(BASE) [ -n "$$harness" ] || { echo "$(NO_BASE)" >&2; exit 2; }; \
	$(call HARNESS,tests/gates.py tests/skips.allow) \
	echo "gates: tests/gates.py at $$harness"; \
	$(PY) "$$tmp/tests/gates.py" --skips-allow "$$tmp/tests/skips.allow"

# d25, hq entry 6: the plugin runs at a 3.9 floor on Apple's /usr/bin/python3, so `test`
# runs the suite again under it, each module but tests/test_bounded.py, whose
# scripts/bounded is a dev tool on 3.11's process_group= (design/04 section 6).
# n275 R1: the venv run and the floor run start at the same time, each with its stdout
# and stderr in its own files under $$tmp. After both end, the venv run prints whole,
# then the floor run, each run's stderr before its stdout, so the log never interleaves.
# R2: the exit is the venv run's when it is not 0, else the floor run's; a missing floor
# prints its line after the venv run and counts as a floor run that exits 2.
# Review 1 B1: once both runs start, INT, TERM or HUP kills both runs, waits for them,
# and exits 130, 143 or 129, since a non-interactive sh starts its & jobs with INT ignored.
# N1: on such a signal, or any exit before the output prints, the EXIT trap prints what
# each run wrote so far, in the same order, before it removes $$tmp.
# p1a: tests/run.py runs each test module in its own process, DECISIONS_TEST_JOBS at a time
# in each run (so twice that while both runs go); 1 is the one serial process. main's
# tests/run.py reads it, so a branch's check keeps its base's runner (ADV11-1).
# p1a R5: unset, it follows the gate's AGENTIK_CPUS, min(8, max(1, int(AGENTIK_CPUS)));
# a value int() refuses, or no AGENTIK_CPUS, keeps the default of 8.
ifeq ($(origin DECISIONS_TEST_JOBS),undefined)
ifneq ($(strip $(AGENTIK_CPUS)),)
DECISIONS_TEST_JOBS := $(or $(shell $(PY) -c 'import sys; a = sys.argv[1].strip(); \
	print(min(8, max(1, int(a))) if a.lstrip("+-").isdigit() else 8)' "$(AGENTIK_CPUS)" 2>/dev/null),8)
endif
endif
DECISIONS_TEST_JOBS ?= 8
export DECISIONS_TEST_JOBS
FLOOR ?= /usr/bin/python3
FLOOR_TESTS = $(patsubst %.py,%,$(subst /,.,$(filter-out tests/test_bounded.py,$(wildcard tests/test_*.py))))
test:
	@$(BASE) [ -n "$$harness" ] || { echo "$(NO_BASE)" >&2; exit 2; }; \
	$(call HARNESS,tests/run.py tests/gates.py tests/skips.allow) \
	echo "test: tests/run.py at $$harness"; \
	PYTHONPATH=plugin/lib $(PY) "$$tmp/tests/run.py" --skips-allow "$$tmp/tests/skips.allow" \
	>"$$tmp/venv.out" 2>"$$tmp/venv.err" & venv=$$!; floor=; \
	if [ -x "$(FLOOR)" ]; then PYTHONPATH=plugin/lib $(FLOOR) "$$tmp/tests/run.py" \
	--skips-allow "$$tmp/tests/skips.allow" $(FLOOR_TESTS) >"$$tmp/floor.out" 2>"$$tmp/floor.err" & floor=$$!; fi; \
	shown=; show() { shown=1; cat "$$tmp/venv.err" >&2; cat "$$tmp/venv.out"; \
	if [ -z "$$floor" ]; then echo "test: the floor unrun, no $(FLOOR)" >&2; else \
	echo "test: the floor, $(FLOOR), tests/test_bounded.py excepted"; \
	cat "$$tmp/floor.err" >&2; cat "$$tmp/floor.out"; fi; }; \
	trap '[ -n "$$shown" ] || show; rm -rf "$$tmp"' EXIT; \
	stop() { trap '' INT TERM HUP; kill $$venv $$floor 2>/dev/null; wait; exit $$1; }; \
	trap 'stop 130' INT; trap 'stop 143' TERM; trap 'stop 129' HUP; \
	wait $$venv; code=$$?; fcode=0; [ -z "$$floor" ] || { wait $$floor; fcode=$$?; }; \
	show; [ -n "$$floor" ] || fcode=2; \
	[ $$code -eq 0 ] || exit $$code; exit $$fcode

# The feature files under features/, whose tags cite statements of spec/, run by agentik-commons'
# scripts/gherkin-run under the dev interpreter and again under the floor, as test runs the suite;
# each run writes its Cucumber JSON report to ACCEPTANCE_REPORT. No harness from the base: the
# runner and the steps are the working tree's.
ACCEPTANCE_REPORT = dist/acceptance-cucumber.json
acceptance:
	@echo "acceptance: $(PY)"
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=plugin/lib $(PY) scripts/gherkin-run --out $(ACCEPTANCE_REPORT) features
	@[ -x "$(FLOOR)" ] || { echo "acceptance: the floor unrun, no $(FLOOR)" >&2; exit 2; }
	@echo "acceptance: the floor, $(FLOOR)"
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=plugin/lib $(FLOOR) scripts/gherkin-run --out $(ACCEPTANCE_REPORT) features

# Not in check: acceptance, then the spec tool's reading of its report, a line a statement. The
# report is read even after a red run, so a contradicted line shows; trace is red where the runner
# was, where `agentik spec` is not on PATH, and where a line reads contradicted, since
# `trace --results` itself exits 0 on one.
trace:
	@agentik spec trace --help >/dev/null 2>&1 || { echo "trace: unrun, no agentik spec on PATH" >&2; exit 2; }
	@$(MAKE) --no-print-directory acceptance; rc=$$?; \
	out=$$(agentik spec trace --results $(ACCEPTANCE_REPORT)) || rc=1; printf '%s\n' "$$out"; \
	if printf '%s\n' "$$out" | grep -Eq '^[^ ]+ +contradicted( |$$)'; then \
	echo "trace: a statement reads contradicted" >&2; [ $$rc -ne 0 ] || rc=1; fi; \
	exit $$rc

# Run explicitly with pip, setuptools and wheel available to the build interpreter.
# The installed wheel and the plugin are exercised in temporary directories.
wheel-smoke:
	$(PY) -I -B tests/wheel_smoke.py

ruff:
	ruff check --no-cache src plugin/lib/decisions scripts/readme-render tests

mypy:
	$(PY) -m mypy --cache-dir=/dev/null --ignore-missing-imports plugin/lib/decisions scripts/readme-render

lint:
	@tmp=$$(mktemp -d) && trap 'rm -rf "$$tmp"' EXIT && \
	PYTHONPYCACHEPREFIX="$$tmp" $(PY) -m compileall -q src plugin/lib tests features scripts/readme-render plugin/lib/agentik-decisions

doclint:
	$(PY) scripts/doclint
	$(PY) scripts/recordlint

# The guide section 6: scripts/{agentik,hygiene,bounded} are agentik-commons'
# canonical copies, vendored by its scripts/sync with their sums in
# scripts/vendored.sha256; scripts/doclint stays byte-identical across the repos
# until r2 vendors it. A drifted copy stops the gate.
DOCLINT_SHA = 26eaf2c84aadb822f8d63a0257b063afcc0ba6d9bbcf1d2d856abe4c6388341f
hygiene:
	@shasum -a 256 -c --status scripts/vendored.sha256 || { echo "hygiene: scripts/{agentik,hygiene,bounded} differ from scripts/vendored.sha256; rerun agentik-commons' scripts/sync"; exit 2; }
	@printf '%s  %s\n' $(DOCLINT_SHA) scripts/doclint | shasum -a 256 -c --status || { echo "hygiene: scripts/doclint differs from the canonical copy (the guide section 6)"; exit 2; }
	$(PY) scripts/hygiene

plugin-version-check:
	$(PY) scripts/plugin-version-check

validate:
	@command -v claude >/dev/null 2>&1 || { echo "validate: unrun, no claude on PATH"; exit 2; }
	$(PY) scripts/bounded --wall 60 -- claude plugin validate plugin/

# ADV11-1: `test` and `gates` run the harness (tests/{run.py,gates.py,skips.allow})
# extracted at HARNESS_REV over the working tree: HEAD on main, the merge base with
# main on a branch. ADV10-5 and ADV10-2: no fallback (a missing base is exit 2), and
# `override`, so neither the command line nor the environment moves it. ADV11-2:
# DECISIONS_BASE, the driver's stage-time sha of main, must be a commit in HEAD's
# history, else exit 2; on a branch it replaces the base. Unset, a run by hand.
ifeq ($(shell git rev-parse --abbrev-ref HEAD 2>/dev/null),main)
override HARNESS_REV := $(shell git rev-parse --verify --quiet HEAD^{commit} 2>/dev/null)
override NO_BASE := harness: no HEAD on main
override PIN_HARNESS :=
else
override HARNESS_REV := $(shell git merge-base main HEAD 2>/dev/null)
override NO_BASE := harness: no merge base with main
override PIN_HARNESS := harness=$$pin;
endif
export DECISIONS_BASE
# Sets $$harness, or exits 2 naming a bad pin.
override BASE = harness="$(HARNESS_REV)"; \
	if [ -n "$$DECISIONS_BASE" ]; then \
	pin=$$(git rev-parse --verify --quiet "$$DECISIONS_BASE^{commit}") \
	|| { echo "decisions: DECISIONS_BASE $$DECISIONS_BASE is not a commit" >&2; exit 2; }; \
	git merge-base --is-ancestor "$$pin" HEAD \
	|| { echo "decisions: DECISIONS_BASE $$DECISIONS_BASE is not an ancestor of HEAD" >&2; exit 2; }; \
	$(PIN_HARNESS) fi;
# Extracts the paths $(1) at $$harness into $$tmp, removed on exit. `rev:./path` reads
# the path beside this Makefile, wherever the git top is (mr2-decisions, R2); `git archive`
# run here narrows to this folder and keeps the paths' form.
override HARNESS = tmp=$$(mktemp -d) || exit 2; trap 'rm -rf "$$tmp"' EXIT; \
	for path in $(1); do git cat-file -e "$$harness:./$$path" 2>/dev/null \
	|| { echo "harness: $$path absent at $$harness" >&2; exit 2; }; done; \
	git archive "$$harness" $(1) | tar -x -C "$$tmp" || exit 2;
# The decision-records design section 6: each repo's check runs `agentik decisions render
# --check` over its ledger; this repo keeps no DECISIONS.md, so the step says so.
decisions:
	@if [ -f DECISIONS.md ]; then echo "decisions: render --check"; \
	PYTHONPATH=plugin/lib $(PY) -m decisions render --check; \
	else echo "decisions: no DECISIONS.md, no block to check"; fi

doctor:
	PYTHONPATH=plugin/lib $(PY) -m decisions doctor

# d25 (hq design/04 sections 3 and 6): optional, for developers, since the plugin runs with
# no CLI. It refuses a dirty tree, then runs the plugin's own launcher's install-cli, which
# freezes plugin/lib under $(PREFIX)/share/agentik-decisions/<hash>/ and writes
# $(PREFIX)/bin/agentik-decisions, its `decisions` link (until 2026-12-31) and the `agentik`
# door. PREFIX defaults to $(HOME)/.local, so HOME or PREFIX aims it at a temp home.
PREFIX ?= $(HOME)/.local
install:
	@if [ -n "$$(git status --porcelain 2>/dev/null)" ] || ! git rev-parse --verify --quiet HEAD >/dev/null; then \
	echo "install: refused, the tree is dirty or has no HEAD; commit first" >&2; exit 2; fi
	plugin/bin/agentik-decisions install-cli --prefix "$(PREFIX)"

# The virtualenv .python-version names first, with pyflakes for the gate. No .pth:
# every `-m decisions` line sets PYTHONPATH=plugin/lib, and the installed tool comes from
# install-cli only (d25).
venv:
	@pyenv virtualenvs --bare | grep -qx '3.12.7/envs/agentik-decisions' \
		|| pyenv virtualenv 3.12.7 agentik-decisions
	"$$(pyenv prefix agentik-decisions)/bin/python3" -m pip install --quiet pyflakes
	@echo "venv: agentik-decisions, pyflakes installed"

# conventions sections 5 and 6: README.md is rendered from design/readme/source.md by the
# installed respeak renderer in technical mode under design/readme/contract.txt; edit the
# source, never the README. scripts/readme-render writes the status line, picks the newest
# installed respeak by version tuple (RESPEAK_ROOT overrides), refuses a render inside a
# render (RESPEAK_DEPTH), runs respeak's verifier before the move and writes the two-line
# sidecar design/readme/rendered.sha256 (source, README) that `check` verifies.
# RESPEAK_PYTHON is respeak's virtualenv python (PyYAML), the new name's else the old's
# (agentik-r1 c10); RESPEAK_RENDER_MODEL passes through.
# ADV10-6: the whole render under a 900 s wall; each child inside it has its own timeout.
RESPEAK_PYTHON ?= $(shell { pyenv prefix agentik-respeak || pyenv prefix claude-code-respeak; } 2>/dev/null)/bin/python3
readme:
	PYTHONPATH=plugin/lib $(PY) scripts/bounded --wall 900 -- $(PY) scripts/readme-render --python "$(RESPEAK_PYTHON)" $(if $(RESPEAK_ROOT),--plugin-root "$(RESPEAK_ROOT)")
