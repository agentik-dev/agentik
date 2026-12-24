# The interpreter, resolved once: PY when given, else python3 on PATH.
ifndef PY
PY := $(shell command -v python3)
endif
export PY
# The suite's floor: the tool runs on Apple's /usr/bin/python3 at 3.9.
FLOOR ?= /usr/bin/python3
# A run from the checkout leaves no compiled copies beside the source: the guard's
# test greps the package folder (observer-r1 section 3.8).
export PYTHONDONTWRITEBYTECODE := 1

# The guide section 5: `check` runs under scripts/bounded, one per tree by the lock
# file .check.lock, a 2520 s wall, held off above a load of 4 per core.

.PHONY: check check-unlocked test acceptance trace lint doclint hygiene validate modtest decisions doctor install readme

check:
	@$(PY) scripts/bounded --lock .check.lock --wall 2520 --load 4 -- $(MAKE) check-unlocked

check-unlocked: test acceptance lint doclint hygiene validate modtest decisions
	@if [ ! -f design/readme/source.md ]; then echo "readme: refused, absent design/readme/source.md"; exit 2; \
	elif shasum -c --status design/readme/rendered.sha256 2>/dev/null; then echo "readme: fresh"; \
	else echo "readme: stale, run make readme"; exit 2; fi

test:
	$(PY) tests/run.py

# The feature files under features/, whose tags cite statements of spec/, run by agentik-commons'
# scripts/gherkin-run under PY and again under the floor where that is another interpreter, with
# the import path the tests use; each run writes its Cucumber JSON report to ACCEPTANCE_REPORT.
ACCEPTANCE_REPORT = dist/acceptance-cucumber.json
acceptance:
	@echo "acceptance: $(PY)"
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. $(PY) scripts/gherkin-run --out $(ACCEPTANCE_REPORT) features
	@[ -x "$(FLOOR)" ] || { echo "acceptance: the floor unrun, no $(FLOOR)" >&2; exit 2; }
	@if [ "$$(realpath "$(PY)")" = "$$(realpath "$(FLOOR)")" ]; then echo "acceptance: the floor is PY, run once"; \
	else echo "acceptance: the floor, $(FLOOR)"; \
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. $(FLOOR) scripts/gherkin-run --out $(ACCEPTANCE_REPORT) features; fi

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

# compileall into a throwaway cache, so the tree stays free of compiled copies;
# pyflakes when the interpreter has it.
lint:
	@tmp=$$(mktemp -d) || exit 2; trap 'rm -rf "$$tmp"' EXIT; \
	PYTHONPYCACHEPREFIX="$$tmp" $(PY) -m compileall -q observer tests features || exit 1; \
	if $(PY) -c 'import pyflakes' 2>/dev/null; then $(PY) -m pyflakes observer tests features/steps; \
	else echo "lint: pyflakes absent, compileall only"; fi

doclint:
	$(PY) scripts/doclint

# The guide section 6: scripts/{agentik,hygiene,bounded,recordlint,plugin-version-check,
# plugin-description-bytes} are agentik-commons' canonical copies, vendored by its
# scripts/sync with their sums in scripts/vendored.sha256; scripts/doclint stays byte-identical across the repos
# until r2 vendors it. A drifted copy stops the gate.
DOCLINT_SHA = 26eaf2c84aadb822f8d63a0257b063afcc0ba6d9bbcf1d2d856abe4c6388341f
hygiene:
	@shasum -a 256 -c --status scripts/vendored.sha256 || { echo "hygiene: a vendored script differs from scripts/vendored.sha256; rerun agentik-commons' scripts/sync"; exit 2; }
	@printf '%s  %s\n' $(DOCLINT_SHA) scripts/doclint | shasum -a 256 -c --status || { echo "hygiene: scripts/doclint differs from the canonical copy (the guide section 6)"; exit 2; }
	$(PY) scripts/hygiene

# A machine without claude reads unrun, never green.
validate:
	@command -v claude >/dev/null 2>&1 || { echo "validate: unrun, no claude on PATH"; exit 2; }
	$(PY) scripts/bounded --wall 60 -- claude plugin validate plugin/

# The band's offline tests (band-r1 section 5): plugin/hooks/band.test.tsx under the
# engine's test kit, no model run; unrun without claude, as validate.
modtest:
	@command -v claude >/dev/null 2>&1 || { echo "modtest: unrun, no claude on PATH"; exit 2; }
	$(PY) scripts/bounded --wall 60 -- claude plugin test plugin

# The ledger's generated block in CLAUDE.md, checked by agentik-decisions when it
# is on PATH.
decisions:
	@if command -v agentik-decisions >/dev/null 2>&1; then echo "decisions: render --check"; \
	agentik-decisions render --check --ledger DECISIONS.md; \
	else echo "decisions: agentik-decisions not on PATH, the block unchecked"; fi

doctor:
	$(PY) -m observer doctor

# The tool as a uv tool, then the `agentik` front door from its vendored copy.
# The plugin comes from agentik-commons' `agentik` marketplace.
BINDIR ?= $(HOME)/.local/bin
install:
	uv tool install .
	install -m 755 scripts/agentik $(BINDIR)/agentik

# The guide section 6: README.md is rendered from design/readme/source.md in
# respeak's technical mode, and the sidecar design/readme/rendered.sha256 holds the
# two sums `check` verifies. This repo carries no renderer yet.
readme:
	@echo "readme: no renderer in this repo yet. Edit design/readme/source.md, render README.md"; \
	echo "from it in respeak's technical mode (or by hand, in the technical lane), then write the sidecar:"; \
	echo "  shasum -a 256 design/readme/source.md README.md > design/readme/rendered.sha256"; \
	exit 2
