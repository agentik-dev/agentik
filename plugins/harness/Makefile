# agentik-harness: repository checks and CLI installation (GUIDE section 5, 10).
ifndef PY
PY := $(shell pyenv which python3 2>/dev/null || command -v python3)
endif
export PY
FLOOR ?= /usr/bin/python3
PREFIX ?= $(HOME)/.local
DOCLINT_SHA = 26eaf2c84aadb822f8d63a0257b063afcc0ba6d9bbcf1d2d856abe4c6388341f

.PHONY: check check-unlocked test acceptance trace lint doclint hygiene plugin-version-check descriptions decisions doctor install readme

check:
	@$(PY) scripts/bounded --lock .check.lock --wall 600 --load 4 -- $(MAKE) check-unlocked

check-unlocked: test acceptance lint doclint hygiene plugin-version-check descriptions decisions
	@shasum -a 256 -c --status design/readme/rendered.sha256 || { echo "readme: stale sidecar design/readme/rendered.sha256"; exit 2; }
	@if grep -rn $$(printf '\342\200\224') DECISIONS.md CLAUDE.md AGENTS.md HANDOFF.md NICE_TO_HAVE.md OPEN-QUESTIONS.md README.md setup design/ plugin/lib/agentik_harness/ plugin/lib/agentik_suite/ tests/ >/dev/null 2>&1; then \
	  echo "em-dash: found forbidden em-dash in tracked prose/code"; exit 2; \
	fi

# The suite under the dev interpreter and under the floor, side by side. Each command line is
# printed above its own run's output, and the floor's, held in FLOOR_LOG, is printed whole after
# the other's. Both always finish; the target is red where either is, and one stderr line names
# which. Both are background jobs the shell waits for, so a TERM, an INT or a HUP is acted on at
# once, and the traps end both: a shell starts such a job with INT ignored, so a Ctrl-C alone
# would not. FLOOR_LOG is one file a tree, as the acceptance report is: one `make test` at a time.
UNITTEST = -m unittest discover -s tests -t .
FLOOR_LOG = dist/test-floor.log
test:
	@mkdir -p $(dir $(FLOOR_LOG)) || exit 2; dev=; floor=; \
	stop() { trap '' INT TERM HUP; kill $$dev $$floor 2>/dev/null; wait; exit $$1; }; \
	trap 'stop 130' INT; trap 'stop 143' TERM; trap 'stop 129' HUP; \
	echo "PYTHONPATH=plugin/lib $(FLOOR) $(UNITTEST)" > $(FLOOR_LOG) || exit 2; \
	echo "PYTHONPATH=plugin/lib $(PY) $(UNITTEST)"; \
	PYTHONPATH=plugin/lib $(FLOOR) $(UNITTEST) >> $(FLOOR_LOG) 2>&1 & floor=$$!; \
	PYTHONPATH=plugin/lib $(PY) $(UNITTEST) & dev=$$!; \
	wait $$dev; d=$$?; wait $$floor; f=$$?; cat $(FLOOR_LOG); red=; \
	[ $$d = 0 ] || red=" $(PY), exit $$d"; \
	[ $$f = 0 ] || red="$$red$${red:+;} the floor, $(FLOOR), exit $$f"; \
	[ -z "$$red" ] || { echo "test: red:$$red" >&2; exit 1; }

# The feature files under features/, whose tags cite statements of spec/, run by agentik-commons'
# scripts/gherkin-run under the dev interpreter and again under the floor, as test runs the suite;
# each run writes its Cucumber JSON report to ACCEPTANCE_REPORT.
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

lint:
	sh -n setup
	$(PY) -m compileall -q scripts plugin/lib tests features/steps
	$(PY) scripts/readme-top

doclint:
	$(PY) scripts/doclint
	$(PY) scripts/recordlint

hygiene:
	@shasum -a 256 -c --status scripts/vendored.sha256 || { echo "hygiene: vendored files drifted; rerun agentik-commons scripts/sync"; exit 2; }
	@printf '%s  %s\n' $(DOCLINT_SHA) scripts/doclint | shasum -a 256 -c --status || { echo "hygiene: scripts/doclint differs from canonical copy"; exit 2; }
	$(PY) scripts/hygiene

plugin-version-check:
	$(PY) scripts/plugin-version-check

descriptions:
	$(PY) scripts/plugin-description-bytes plugin

decisions:
	PYTHONPATH=plugin/lib $(PY) -m agentik_harness.cli_entry render --check

doctor:
	PYTHONPATH=plugin/lib $(PY) -m agentik_harness.cli_entry doctor

install:
	@if [ -n "$$(git status --porcelain 2>/dev/null)" ] || ! git rev-parse --verify --quiet HEAD >/dev/null; then \
	  echo "install: refused, the tree is dirty or has no HEAD; commit first" >&2; exit 2; \
	fi
	plugin/bin/agentik-harness install-cli --prefix "$(PREFIX)"

readme:
	bash scripts/readme-render.sh
