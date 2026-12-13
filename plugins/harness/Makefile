# agentik-harness: repository checks and CLI installation (GUIDE section 5, 10).
ifndef PY
PY := $(shell pyenv which python3 2>/dev/null || command -v python3)
endif
export PY
FLOOR ?= /usr/bin/python3
PREFIX ?= $(HOME)/.local
DOCLINT_SHA = 26eaf2c84aadb822f8d63a0257b063afcc0ba6d9bbcf1d2d856abe4c6388341f

.PHONY: check check-unlocked test lint doclint hygiene plugin-version-check descriptions decisions doctor install readme

check:
	@$(PY) scripts/bounded --lock .check.lock --wall 600 --load 4 -- $(MAKE) check-unlocked

check-unlocked: test lint doclint hygiene plugin-version-check descriptions decisions
	@shasum -a 256 -c --status design/readme/rendered.sha256 || { echo "readme: stale sidecar design/readme/rendered.sha256"; exit 2; }
	@if grep -rn $$(printf '\342\200\224') DECISIONS.md CLAUDE.md AGENTS.md HANDOFF.md NICE_TO_HAVE.md OPEN-QUESTIONS.md README.md setup design/ plugin/lib/agentik_harness/ plugin/lib/agentik_suite/ tests/ >/dev/null 2>&1; then \
	  echo "em-dash: found forbidden em-dash in tracked prose/code"; exit 2; \
	fi

test:
	PYTHONPATH=plugin/lib $(PY) -m unittest discover -s tests -t .
	PYTHONPATH=plugin/lib $(FLOOR) -m unittest discover -s tests -t .

lint:
	sh -n setup
	$(PY) -m compileall -q scripts plugin/lib tests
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
	PYTHONPATH=plugin/lib $(PY) -m agentik_harness.cli_entry render --check --ledger DECISIONS.md

doctor:
	PYTHONPATH=plugin/lib $(PY) -m agentik_harness.cli_entry doctor

install:
	@if [ -n "$$(git status --porcelain 2>/dev/null)" ] || ! git rev-parse --verify --quiet HEAD >/dev/null; then \
	  echo "install: refused, the tree is dirty or has no HEAD; commit first" >&2; exit 2; \
	fi
	plugin/bin/agentik-harness install-cli --prefix "$(PREFIX)"

readme:
	bash scripts/readme-render.sh
