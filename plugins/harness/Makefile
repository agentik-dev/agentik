# agentik-harness: repository checks and CLI installation (GUIDE section 5, 10).
ifndef PY
PY := $(shell pyenv which python3 2>/dev/null || command -v python3)
endif
export PY
FLOOR ?= /usr/bin/python3
PREFIX ?= $(HOME)/.local
DOCLINT_SHA = 26eaf2c84aadb822f8d63a0257b063afcc0ba6d9bbcf1d2d856abe4c6388341f

.PHONY: check check-unlocked test test-suites test-green test-report test-dev test-floor acceptance trace lint doclint hygiene plugin-version-check descriptions decisions doctor install readme

check:
	@$(PY) scripts/bounded --lock .check.lock --wall 1800 --load 4 -- $(MAKE) check-unlocked

check-unlocked: test acceptance lint doclint hygiene plugin-version-check descriptions decisions
	@shasum -a 256 -c --status design/readme/rendered.sha256 || { echo "readme: stale sidecar design/readme/rendered.sha256"; exit 2; }
	@if grep -rn $$(printf '\342\200\224') DECISIONS.md CLAUDE.md AGENTS.md HANDOFF.md NICE_TO_HAVE.md OPEN-QUESTIONS.md README.md setup design/ plugin/lib/agentik_harness/ plugin/lib/agentik_suite/ tests/ >/dev/null 2>&1; then \
	  echo "em-dash: found forbidden em-dash in tracked prose/code"; exit 2; \
	fi

# The suite under the dev interpreter and under the floor, side by side: two jobs of a make of
# their own, which goes on where one is red. No shell holds them, so a signal to the group reaches
# each suite and what its tests started, and a TERM to make alone is handed down to both. Each
# command line is printed above its own run's output, and the floor's output, held in FLOOR_LOG, is
# printed whole after the other's.
# The verdict is the exit of the make that ran the suites, and nothing else. The DONE files, which
# start out red and which a green suite makes green, only tell the one stderr line of a red run
# which side to name. They and the log are files of the tree, as the acceptance report is: a second
# `make test` in it at the same time can garble the log and that name, never the verdict.
UNITTEST = -m unittest discover -s tests -t .
FLOOR_LOG = dist/test-floor.log
DEV_DONE = dist/test-dev.done
FLOOR_DONE = dist/test-floor.done
# Its own flags and two jobs, whatever the make above was given: MAKEFLAGS is emptied, since a job
# server from above would turn the two jobs off with a warning. The recipe calls this by its name,
# so `make -n` prints the line and runs no suite.
OWN_MAKE = env MAKEFLAGS= $(MAKE) --no-print-directory -k PY='$(PY)' FLOOR='$(FLOOR)' UNITTEST='$(UNITTEST)'
# Set by test-green, in the one make that then runs test-report.
SUITES_GREEN =
# A suite sees none of that make's flags and variables.
SUITE_ENV = env -u MAKEFLAGS -u MFLAGS -u FLOOR -u UNITTEST PYTHONPATH=plugin/lib
test:
	@mkdir -p dist && echo red > $(DEV_DONE) && echo red > $(FLOOR_DONE) && \
	echo "PYTHONPATH=plugin/lib $(FLOOR) $(UNITTEST)" > $(FLOOR_LOG)
	@echo "test: the floor's output is in $(FLOOR_LOG) until both runs end"
	@echo "PYTHONPATH=plugin/lib $(PY) $(UNITTEST)"
	@exec $(OWN_MAKE) test-green test-report

# The two steps of `test`, which alone calls them, in a make whose -k goes on to the report where
# the suites were red and then ends red itself: their exit is kept with no shell to hold them.
test-suites:
	@exec $(OWN_MAKE) -j2 test-dev test-floor
test-green: test-suites
	@:$(eval SUITES_GREEN = yes)
test-report:
	@cat $(FLOOR_LOG); [ -z "$(SUITES_GREEN)" ] || exit 0; red=; \
	[ "$$(cat $(DEV_DONE))" = green ] || red=" $(PY)"; \
	[ "$$(cat $(FLOOR_DONE))" = green ] || red="$$red$${red:+;} the floor, $(FLOOR)"; \
	echo "test: red:$${red:- a suite of this run, and another run wrote in this tree meanwhile}" >&2

# The two jobs of `test-suites`.
test-dev:
	@exec $(SUITE_ENV) $(PY) $(UNITTEST)
	@echo green > $(DEV_DONE)
test-floor:
	@exec $(SUITE_ENV) $(FLOOR) $(UNITTEST) >> $(FLOOR_LOG) 2>&1
	@echo green > $(FLOOR_DONE)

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
