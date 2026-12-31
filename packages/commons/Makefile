# agentik-commons: shared base library, linters, conventions, front door, and
# marketplace for the agentik suite (hq design/45). It ships no plugin or
# installer of its own; agentik-harness owns ./setup and the multi-host control
# plane. `make install` places the `agentik` door (never downgrading a newer
# copy) and a compatibility shim at `agentik-suite` forwarding to
# `agentik-harness` (ends 2026-12-31). `make help` lists the targets. No
# marketplace entry holds a `version`: each plugin.json is the one pin, so
# nothing compares them.

REPO := $(patsubst %/,%,$(dir $(abspath $(lastword $(MAKEFILE_LIST)))))
# the suite's one marketplace file, at the repository's root (row mr3-build R25)
PUBLISHED := $(abspath $(REPO)/../..)/.claude-plugin/marketplace.json
# the repo's top, whose components.tsv gives each tool's `<prefix>/plugin` (row mr2-commons);
# set by hand, it must be the top of a git repository that holds import.lock at HEAD, or
# local-marketplace refuses it (hq ADR 163)
AGENTIK_CODE ?= $(shell git -C "$(REPO)" rev-parse --show-toplevel 2>/dev/null)
AGENTIK_MARKETPLACE_DIR ?= $(HOME)/.local/share/agentik/marketplace
AGENTIK_MARKETPLACE_OVERLAY ?= $(HOME)/.config/agentik/marketplace-local.json
PREFIX ?= $(HOME)/.local
PYTHON ?= python3
FLOOR ?= /usr/bin/python3
FRONT_DOOR_MAX_LINES := 120
# The files that take the longest, slowest first; the runner starts them first. A name that is gone
# costs time and nothing else.
SLOW_TESTS := test_settle.py test_records_cut.py test_door_probe.py test_lc1_line_corpus.py \
	test_i1_fix_search_target.py

.PHONY: check test lint hygiene recordlint marketplace-check voice voice-check surface-check local-marketplace install help

check: test lint hygiene recordlint marketplace-check voice-check surface-check

# Each file in a process of its own, at most 4 at once (AGENTIK_CPUS), red unless each test that
# the plain command finds ran once; the plain command itself where there is no such runner (a
# copy or a checkout of this folder with no repository around it). The shell looks for it, by a path
# from this folder: make's own functions split a path at a space.
test:
	@runner=../../scripts/root-tests; \
	if [ -f "$$runner" ]; then \
		set -x; exec $(PYTHON) "$$runner" --first $(SLOW_TESTS); \
	fi; \
	echo 'commons: no scripts/root-tests above this folder: its tests run in one process'; \
	set -x; exec $(PYTHON) -m unittest discover -s tests

lint:
	sh -n bin/agentik
	sh -n scripts/sync
	sh -n scripts/plugin-launcher
	$(PYTHON) -I scripts/lint-python
	scripts/readme-top
	@n=$$(wc -l < bin/agentik); [ "$$n" -lt $(FRONT_DOOR_MAX_LINES) ] || \
		{ echo "bin/agentik: $$n lines, the bound is under $(FRONT_DOOR_MAX_LINES)" >&2; exit 1; }

hygiene:
	scripts/hygiene

# HANDOFF.md and NICE_TO_HAVE.md held to their tables (hq design/05 §4); a file
# without its canonical header, or absent, prints skip and passes.
recordlint:
	scripts/recordlint

marketplace-check:
	scripts/marketplace-check

# The base catalogue against its voice (packet ak1a R5, hq design/45): `voice`
# runs the voice scanner (scripts/voice says where it finds one) and, on its
# pass, writes design/voice/checked.sha256; `check` runs `voice-check`, a
# stdlib compare of lib/agentik_term/messages.md with that line.
voice:
	$(PYTHON) scripts/voice

voice-check:
	$(PYTHON) scripts/voice --check

surface-check:
	@if [ -x "$(FLOOR)" ]; then $(FLOOR) -m unittest tests/test_term.py tests/test_cli_style.py tests/test_cw6_bounded_floor.py tests/test_gr1_gherkin_run.py tests/test_gr2_gherkin_run.py tests/test_bounded.py tests/test_doclint.py; fi
	@$(PYTHON) -I -c 'import json, pathlib, subprocess, sys, tempfile; sys.path.insert(0, "lib"); from agentik_term import term; vec = json.loads(pathlib.Path("tests/surface-vectors.json").read_text(encoding="utf-8")); rv = dict(vec["reading"]["input"]); w = rv.pop("width"); lines = term.format_reading(mode=term.Mode(surface=term.SURFACE_SCREEN, color=True, tier=term.ColorTrue), width=w, **rv); tf = tempfile.NamedTemporaryFile("w", suffix=".txt", encoding="utf-8", delete=False); tf.write("\n".join(lines) + "\n"); tf.close(); rc = subprocess.run([sys.executable, "-I", "scripts/screenlines", "check", "--corpus", "templates/screen.yaml", tf.name], check=False).returncode; pathlib.Path(tf.name).unlink(); raise SystemExit(rc)'
	@$(PYTHON) -I -c 'import pathlib, sys; bad = [str(p) for p in [*pathlib.Path("lib/agentik_term").rglob("*.py"), pathlib.Path("tests/test_term.py"), pathlib.Path("tests/test_cli_style.py")] if "\u2014" in p.read_text(encoding="utf-8")]; sys.exit("em-dash found: " + ", ".join(bad) if bad else 0)'

# The root's marketplace, its nine plugins on file:// urls, each tool's plugin in its component of
# $(AGENTIK_CODE), plus the entries of the owner's overlay, kept outside every
# repo, for a plugin whose repo is not public (absent: none), written into
# $(AGENTIK_MARKETPLACE_DIR) (agentik-r1 D1). Its first line is the guard of hq ADR 146, before
# any write: it stops make where $(AGENTIK_CODE) is no repository's top (hq ADR 163), or holds an
# import.lock and a final tag or an installed plugin's commit is not in the import. Its second line
# stops make where that repository holds no import.lock at HEAD, so is no import, or where its
# components.tsv on the disk, which the third line reads, is not the one at HEAD.
local-marketplace:
	@$(PYTHON) -I -B lib/agentik_core/ancestry.py --guard "$(abspath $(AGENTIK_CODE))" \
		"$${CLAUDE_CONFIG_DIR:-$$HOME/.claude}/plugins/installed_plugins.json" --bindir "$(PREFIX)/bin"
	@$(PYTHON) -I -B scripts/cutover-import "$(abspath $(AGENTIK_CODE))"
	$(PYTHON) scripts/local-marketplace "$(PUBLISHED)" "$(abspath $(AGENTIK_CODE))" \
		"$(AGENTIK_MARKETPLACE_OVERLAY)" "$(AGENTIK_MARKETPLACE_DIR)/.claude-plugin/marketplace.json"
	scripts/marketplace-check --local "$(AGENTIK_MARKETPLACE_DIR)/.claude-plugin/marketplace.json"

# Places `agentik` (forward-only, never downgrading a newer door) and a POSIX
# `sh` compatibility shim at `agentik-suite` forwarding to `agentik-harness`
# (ends 2026-12-31) under $(PREFIX)/bin.
install:
	@if [ -d "$(PREFIX)/bin/agentik-suite" ]; then echo "install: expected a file at $(PREFIX)/bin/agentik-suite" >&2; exit 2; fi
	@mkdir -p "$(PREFIX)/bin"
	@$(PYTHON) -c 'import os, sys; sys.path.insert(0, "scripts"); import agentik_install as a; dst = os.path.join(sys.argv[1], "bin", "agentik"); note = a._door(dst, "bin/agentik"); note and print(note)' "$(PREFIX)"
	@set -e; tmp=$$(mktemp "$(PREFIX)/bin/.agentik-suite.XXXXXXXX"); \
		trap 'rm -f "$$tmp"' EXIT; trap 'exit 1' HUP INT TERM; \
		printf '%s\n' \
			'#!/bin/sh' \
			'# agentik-suite compatibility shim (ends 2026-12-31): forwards to agentik-harness.' \
			'case $$0 in -*/*) h=./$${0%/*}/agentik-harness ;; */*) h=$${0%/*}/agentik-harness ;; *) h= ;; esac' \
			'[ -n "$$h" ] && [ -f "$$h" ] && [ -x "$$h" ] && exec "$$h" "$$@"' \
			'exec agentik-harness "$$@"' \
			> "$$tmp"; chmod 755 "$$tmp"; mv -f "$$tmp" "$(PREFIX)/bin/agentik-suite"

help:
	@echo 'make check              test, lint, hygiene, recordlint, marketplace-check and voice-check'
	@echo 'make test               the stdlib unittest suite, each file in a process of its own'
	@echo 'make lint               shell syntax, Python 3.9 syntax, the front door line bound, the README top'
	@echo 'make hygiene            the hygiene scan of this repo'
	@echo 'make recordlint         HANDOFF.md and NICE_TO_HAVE.md against their tables'
	@echo 'make marketplace-check  the shape of the root'"'"'s .claude-plugin/marketplace.json, the nine plugins'
	@echo 'make voice              the base catalogue through the voice scanner, then its sidecar'
	@echo 'make voice-check        the base catalogue against design/voice/checked.sha256 (in check)'
	@echo 'make local-marketplace  the root'"'"'s marketplace, its nine plugins on file:// urls, into'
	@echo '                        AGENTIK_MARKETPLACE_DIR, plus the entries of AGENTIK_MARKETPLACE_OVERLAY when present'
	@echo 'make install            the agentik front door (forward-only) and agentik-suite compatibility shim,'
	@echo '                        under PREFIX (default ~/.local)'
