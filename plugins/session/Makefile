.PHONY: help test test-floor venv-floor venv doctor install skill lint clean check check-unlocked tree-note doclint hygiene hygiene-range plugin-version-check validate readme stamp descriptions acceptance trace
# The virtualenv first: `python3` and the scripts' shebangs resolve to it, never Apple's.
export PATH := $(CURDIR)/.venv/bin:$(PATH)
# The newest installed respeak renderer, under either marketplace name.
RESPEAK_RENDER ?= $(shell for f in $(HOME)/.claude/plugins/cache/*/respeak/*/scripts/respeak-render.sh; do \
	v=$${f%/scripts/*}; echo "$${v\#\#*/} $$f"; done | sort -V | tail -1 | cut -d' ' -f2-)
export RESPEAK_PYTHON ?= $(CURDIR)/.venv/bin/python
help:
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | sed -e 's/:.*## /\t/' \
	  -e 's|\$$(WORKERS)|$(WORKERS)|g' -e 's|\$$(VENV_PYTHON)|$(VENV_PYTHON)|g'
# The workers (ck2): each pass runs on $(WORKERS) pytest-xdist workers where its venv holds the
# runner, else in one process as before, and says `workers: absent in <venv>` after it. A fixed
# number, measured (design/packets/ck2-test-workers.md): two passes share the cores and the gate
# holds a job above a load of 12, so never `auto`. `make test WORKERS=6` overrides it; a WORKERS
# in the caller's environment does not (a plain `=`, review 1's L1).
WORKERS = 4
test:  ## run the suite (no quota, fake claude), under .venv and .venv-floor side by side, each on $(WORKERS) workers where it holds pytest-xdist, test_bounded.py excepted in the floor (design/04 §6)
	@w=$$(./.venv/bin/python -c 'import xdist' >/dev/null 2>&1 && echo "-n $(WORKERS)"); \
	if [ ! -x .venv-floor/bin/python ]; then ./.venv/bin/python -m pytest -q $$w; main=$$?; \
	  [ -n "$$w" ] || echo "workers: absent in .venv"; [ $$main = 0 ] && echo "floor: absent"; exit $$main; fi; \
	log=$$(mktemp -t agentik-floor) || exit 2; \
	$(MAKE) --no-print-directory test-floor > "$$log" 2>&1 & floor=$$!; \
	./.venv/bin/python -m pytest -q $$w; main=$$?; [ -n "$$w" ] || echo "workers: absent in .venv"; \
	wait $$floor; fl=$$?; cat "$$log"; rm -f "$$log"; \
	[ $$main = 0 ] || echo "test: the .venv pass failed, exit $$main" >&2; \
	[ $$fl = 0 ] || echo "test: the .venv-floor pass failed, exit $$fl" >&2; \
	[ $$main = 0 ] && [ $$fl = 0 ]
# The floor (hq entry 6, design/04): .venv-floor is the suite's venv under the one interpreter
# a fresh Mac and this one share. It is built once in the main checkout, and a worktree links
# it there, as with .venv. `make test` runs it when it is there (sc2 ruling 9).
FLOOR_PYTHON ?= /usr/bin/python3
# The runner (ck2 R1): pytest-xdist, installed where a venv holds pytest and not the runner.
RUNNER ?= pytest-xdist>=3
venv-floor:  ## build .venv-floor under /usr/bin/python3 in the main checkout (pytest and pytest-xdist from pip), add pytest-xdist where it holds pytest alone, and link it from a worktree
	@set -e; main=$$(git worktree list --porcelain | sed -n '1s/^worktree //p'); \
	pre=$$(git rev-parse --show-prefix); main=$$main$${pre:+/$${pre%/}}; \
	if [ ! -x "$$main/.venv-floor/bin/pytest" ]; then \
	  $(FLOOR_PYTHON) -m venv "$$main/.venv-floor"; \
	  "$$main/.venv-floor/bin/python" -m pip install -q --disable-pip-version-check 'pytest>=8' '$(RUNNER)'; \
	elif ! "$$main/.venv-floor/bin/python" -c 'import xdist' >/dev/null 2>&1; then \
	  "$$main/.venv-floor/bin/python" -m pip install -q --disable-pip-version-check '$(RUNNER)'; fi; \
	if [ "$$main" != "$(CURDIR)" ] && [ ! -e .venv-floor ]; then ln -s "$$main/.venv-floor" .venv-floor; fi; \
	echo "venv-floor: $$main/.venv-floor, $$("$$main/.venv-floor/bin/python" --version)"
# .venv, the same shape: built once in the main checkout under $(VENV_PYTHON) where it is absent.
VENV_PYTHON ?= python3.12
venv:  ## build .venv under $(VENV_PYTHON) in the main checkout (pytest and pytest-xdist from pip), add pytest-xdist where it holds pytest alone, and link it from a worktree
	@set -e; main=$$(git worktree list --porcelain | sed -n '1s/^worktree //p'); \
	pre=$$(git rev-parse --show-prefix); main=$$main$${pre:+/$${pre%/}}; \
	if [ ! -x "$$main/.venv/bin/pytest" ]; then \
	  $(VENV_PYTHON) -m venv "$$main/.venv"; \
	  "$$main/.venv/bin/python" -m pip install -q --disable-pip-version-check 'pytest>=8' '$(RUNNER)'; \
	elif ! "$$main/.venv/bin/python" -c 'import xdist' >/dev/null 2>&1; then \
	  "$$main/.venv/bin/python" -m pip install -q --disable-pip-version-check '$(RUNNER)'; fi; \
	if [ "$$main" != "$(CURDIR)" ] && [ ! -e .venv ]; then ln -s "$$main/.venv" .venv; fi; \
	echo "venv: $$main/.venv, $$("$$main/.venv/bin/python" --version)"
test-floor:  ## run the suite under .venv-floor, on $(WORKERS) workers where it holds pytest-xdist, test_bounded.py excepted (scripts/bounded is a 3.11 dev tool, never run time); no .pytest_cache, which the .venv pass beside it writes
	@[ -x .venv-floor/bin/python ] || { echo "test-floor: no .venv-floor; run make venv-floor" >&2; exit 2; }
	@w=$$(./.venv-floor/bin/python -c 'import xdist' >/dev/null 2>&1 && echo "-n $(WORKERS)"); \
	echo "PATH=\"$(CURDIR)/.venv-floor/bin:\$$PATH\" ./.venv-floor/bin/python -m pytest -q -p no:cacheprovider --ignore=tests/test_bounded.py $$w"; \
	PATH="$(CURDIR)/.venv-floor/bin:$$PATH" ./.venv-floor/bin/python -m pytest -q -p no:cacheprovider --ignore=tests/test_bounded.py $$w; \
	fl=$$?; [ -n "$$w" ] || echo "workers: absent in .venv-floor"; exit $$fl
# The feature files under features/, whose tags cite statements of spec/, run by agentik-commons'
# scripts/gherkin-run under .venv and again under .venv-floor, as test runs the suite; each run
# writes its Cucumber JSON report to ACCEPTANCE_REPORT.
ACCEPTANCE_REPORT = dist/acceptance-cucumber.json
acceptance:  ## the feature files under features/, run by scripts/gherkin-run under .venv, then .venv-floor; the report in dist/acceptance-cucumber.json
	@echo "acceptance: .venv"
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=plugin/lib ./.venv/bin/python scripts/gherkin-run --out $(ACCEPTANCE_REPORT) features
	@[ -x .venv-floor/bin/python ] || { echo "acceptance: the floor unrun, no .venv-floor" >&2; exit 2; }
	@echo "acceptance: the floor, .venv-floor"
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=plugin/lib ./.venv-floor/bin/python scripts/gherkin-run --out $(ACCEPTANCE_REPORT) features
# Not in check: acceptance, then the spec tool's reading of its report, a line a statement. The
# report is read even after a red run, so a contradicted line shows; trace is red where the runner
# was, where `agentik spec` is not on PATH, and where a line reads contradicted, since
# `trace --results` itself exits 0 on one.
trace:  ## acceptance, then agentik spec trace over its report, a line a statement; red on a contradicted line (not in check)
	@agentik spec trace --help >/dev/null 2>&1 || { echo "trace: unrun, no agentik spec on PATH" >&2; exit 2; }
	@$(MAKE) --no-print-directory acceptance; rc=$$?; \
	out=$$(agentik spec trace --results $(ACCEPTANCE_REPORT)) || rc=1; printf '%s\n' "$$out"; \
	if printf '%s\n' "$$out" | grep -Eq '^[^ ]+ +contradicted( |$$)'; then \
	echo "trace: a statement reads contradicted" >&2; [ $$rc -ne 0 ] || rc=1; fi; \
	exit $$rc
doctor:  ## check the tool, the plugin and its dependencies on this machine
	PYTHONPATH=plugin/lib:plugin/lib/_vendor python3 -m claude_session doctor
# The install's destination; a test overrides HOME or PREFIX. For a developer: the one guard a
# clone can give, then the plugin's own verb, which holds the launcher's template and writes the
# frozen tree, the launcher, its old-name link and the door (design/04 §6).
PREFIX ?= $(HOME)/.local
PYTHON ?= $(CURDIR)/.venv/bin/python
DOCTOR ?= 1
install:  ## refuse a dirty plugin tree, then the plugin's install-cli: freeze under $(PREFIX)/share/agentik-session/<hash>, launcher agentik-session in $(PREFIX)/bin
	@if [ -n "$$(git status --porcelain --ignored=matching -- plugin/lib plugin/bin/agentik plugin/.claude-plugin/plugin.json | grep -vE '/(__pycache__/|\.DS_Store)$$|\.pyc$$')" ]; then \
	  echo "install: plugin/lib, plugin.json or the door is dirty; commit it first (the install is one committed tree)" >&2; exit 2; fi
	@plugin/bin/agentik-session install-cli --prefix "$(PREFIX)"
	@[ "$(DOCTOR)" = 0 ] || { "$(PREFIX)/bin/agentik-session" doctor >/dev/null 2>&1 && echo "doctor: ok" || echo "run: agentik session doctor"; }

skill:  ## symlink the plugin's skill into ~/.claude/skills (without installing the plugin)
	mkdir -p ~/.claude/skills && ln -sfn "$(PWD)/plugin/skills/session" ~/.claude/skills/agentik-session
lint:  ## byte-compile everything, then the README's top (GUIDE §10)
	python3 -m compileall -q plugin/lib/claude_session plugin/lib/_vendor features/steps
	scripts/readme-top
check:  ## the gate, one per tree (.check.lock), walled at 3400 s (the coordinator's ruling of 2026-12-23; a relay row's own wall, relay.verify_seconds in .claude/agentik/config.yaml, must allow it), held off above load 4 x cores
	scripts/bounded --lock .check.lock --wall 3400 --load 4 -- $(MAKE) check-unlocked
tree-note:
	@[ -z "$$(git status --porcelain)" ] || echo "check: note: the tree is dirty; this result is not a function of HEAD (R6 E1)"
check-unlocked: tree-note test acceptance lint doclint hygiene plugin-version-check validate descriptions  ## the gate unbounded: test, acceptance, lint, doclint, hygiene, plugin-version-check, validate, descriptions, the mod's tests, README freshness
	scripts/bounded --wall 60 -- claude plugin test plugin
	@if [ ! -f design/readme/source.md ]; then echo "readme: skipped, absent design/readme/source.md"; \
	elif shasum -c --status design/readme/rendered.sha256 2>/dev/null; then echo "readme: fresh"; \
	else echo "readme: stale, run make readme"; exit 2; fi
readme:  ## render README.md from design/readme/source.md through respeak, technical mode (scripts/readme-render, walled at 2900 s: its budget)
	RESPEAK_RENDER="$(RESPEAK_RENDER)" scripts/bounded --wall 2900 --load 4 -- scripts/readme-render
doclint:  ## the doc gate (conventions §5), then HANDOFF.md and NICE_TO_HAVE.md against their tables (hq design/05 §4)
	scripts/doclint
	scripts/recordlint
hygiene:  ## the vendored copies' pins, then the public-hygiene scan (conventions §5, §6)
	shasum -a 256 -c --status scripts/vendored.sha256 || { shasum -a 256 -c scripts/vendored.sha256; exit 2; }
	cd plugin/lib/_vendor && { shasum -a 256 -c --status MANIFEST.sha256 || { shasum -a 256 -c MANIFEST.sha256; exit 2; }; }
	scripts/hygiene
hygiene-range:  ## the public-hygiene scan of a commit range, RANGE=<a>..<b>: what gate land and gate publish run on a branch's span and a merge message (packet lh1-land-hygiene)
	@[ -n "$(RANGE)" ] || { echo "hygiene-range: RANGE=<a>..<b> names the span"; exit 2; }
	scripts/hygiene --require-private --commits "$(RANGE)"
plugin-version-check:  ## a change under plugin/ fails until plugin.json's version moves (GUIDE §7)
	$(PYTHON) scripts/plugin-version-check
# The landing's derived lines, after a branch merges main (hq design/19's land3); check never calls it.
STAMP_BASE ?= main
stamp:  ## after merging $(STAMP_BASE): plugin.json's version, the README's count, the sidecar, NICE rows past the bound; reds a merge whose count lost a test (STAMP_VERSION= names the version)
	$(PYTHON) scripts/stamp --base "$(STAMP_BASE)"$(if $(STAMP_VERSION), --version "$(STAMP_VERSION)")
descriptions:  ## the plugin's loaded description bytes, one line each and the sum: exit 1 over 1,024 B (GUIDE §1); scripts/plugin-description-bytes vendored from agentik-commons
	$(PYTHON) scripts/plugin-description-bytes plugin
validate:  ## claude plugin validate on the plugin (the marketplace is agentik-commons')
	scripts/bounded --wall 60 -- claude plugin validate plugin/
clean:
	rm -rf .pytest_cache **/__pycache__
