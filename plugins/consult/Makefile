# agentik-consult: the gate and the developer's targets (agentik-commons GUIDE sections 5 to 7).
# The shape is the sibling ledger tool's Makefile, less its pinned test harness: the suite runs from
# the working tree, under the dev interpreter and again under the 3.9 floor.

# The interpreter .python-version names (pyenv 3.12.7), never Apple's python3; resolved once,
# so no recipe line waits on the pyenv shim's rehash lock.
ifndef PY
PY := $(shell pyenv which python3 2>/dev/null || command -v python3)
endif
export PY
# The suite's build conventions: the plugin runs at a 3.9 floor on Apple's /usr/bin/python3.
FLOOR ?= /usr/bin/python3

.PHONY: check check-unlocked test acceptance trace lint doclint hygiene hygiene-range plugin-version-check \
	descriptions validate readme-top ledger doctor install stamp checkers copies

# GUIDE section 5: one gate per tree (.check.lock), a 2520 s wall under the gate's verify limit, held off above load 4 x cores.
# A last stderr line `bounded: stop: lock|load|wall` is unrun, never red.
check:
	@$(PY) scripts/bounded --lock .check.lock --wall 2520 --load 4 -- $(MAKE) check-unlocked

# The hygiene scan runs last, so a red there still shows every other gate.
check-unlocked: copies test acceptance lint doclint plugin-version-check descriptions validate readme-top ledger hygiene

# The suite under both Pythons at once; in turn where the gate gives one CPU (AGENTIK_CPUS=1) or
# there is no floor.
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

ifeq ($(filter 1,$(AGENTIK_CPUS))$(shell [ -x "$(FLOOR)" ] || echo absent),)
test: export SIDE_BY_SIDE := $(SIDE_BY_SIDE)
test:
	@PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=plugin/lib $(PY) -I -c "$$SIDE_BY_SIDE" "$(PY)" "the floor, $(FLOOR)" \
	"$(PY)" "$(FLOOR)" -W error::ResourceWarning -m unittest discover -s tests -t .
else
test:
	@echo "test: $(PY)"
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=plugin/lib $(PY) -W error::ResourceWarning -m unittest discover -s tests -t .
	@[ -x "$(FLOOR)" ] || { printf 'test: minimum-Python check skipped, %s not found. Retry with Python 3.9:\n    make test FLOOR=/path/to/python3.9\n' "$(FLOOR)" >&2; exit 2; }
	@echo "test: the floor, $(FLOOR)"
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=plugin/lib $(FLOOR) -W error::ResourceWarning -m unittest discover -s tests -t .
endif

# The feature files under features/, whose tags cite statements of spec/, run by agentik-commons'
# scripts/gherkin-run under the dev interpreter and again under the floor, as test runs the suite;
# each run writes its Cucumber JSON report to ACCEPTANCE_REPORT.
ACCEPTANCE_REPORT = dist/acceptance-cucumber.json
acceptance:
	@echo "acceptance: $(PY)"
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=plugin/lib $(PY) scripts/gherkin-run --out $(ACCEPTANCE_REPORT) features
	@[ -x "$(FLOOR)" ] || { printf 'acceptance: minimum-Python check skipped, %s not found. Retry with Python 3.9:\n    make acceptance FLOOR=/path/to/python3.9\n' "$(FLOOR)" >&2; exit 2; }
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

# The syntax of every file, compiled in memory so no bytecode is written, then pyflakes over this repo's own code where the interpreter has it.
lint:
	PYTHONDONTWRITEBYTECODE=1 $(PY) -c 'import ast, sys; [ast.parse(open(f, encoding="utf-8").read(), f) for f in sys.argv[1:]]' plugin/lib/agentik-consult scripts/stamp
	PYTHONDONTWRITEBYTECODE=1 $(PY) -c 'import os, sys; [compile(open(os.path.join(d, f), encoding="utf-8").read(), os.path.join(d, f), "exec") for top in sys.argv[1:] for d, _, fs in os.walk(top) for f in fs if f.endswith(".py")]' plugin/lib tests features
	@if $(PY) -m pyflakes --version >/dev/null 2>&1; then \
	echo "lint: pyflakes"; $(PY) -m pyflakes plugin/lib/consult tests features/steps; \
	else echo "lint: pyflakes unrun, not installed for $(PY)"; fi

# Optional developer tools. The floor and the shipped plugin require only the standard library.
.PHONY: ruff mypy
ruff:
	$(PY) -m ruff check plugin/lib/consult tests features/steps

mypy:
	$(PY) -m mypy --check-untyped-defs --no-incremental --cache-dir=/dev/null plugin/lib/consult

# check runs this plugin's own copies of the five script checkers (packet c1-check R4):
# `make checkers` writes them from scripts/, and `copies` fails with one line where one differs.
CHECKER_COPIES = hygiene recordlint readme-top plugin-description-bytes doclint
checkers:
	@mkdir -p plugin/lib/consult/checkers
	@for f in $(CHECKER_COPIES); do cp scripts/$$f plugin/lib/consult/checkers/$$f; done

copies:
	@for f in $(CHECKER_COPIES); do cmp -s scripts/$$f plugin/lib/consult/checkers/$$f || { echo "copies: plugin/lib/consult/checkers/$$f differs from scripts/$$f; run make checkers"; exit 1; }; done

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

# The ledger's rendered blocks are current (the decision-records design, section 6). The ledger is
# this component's own, named, since the git top above it is the whole repository's.
ledger:
	@command -v agentik >/dev/null 2>&1 || { echo "ledger: unrun, no agentik on PATH"; exit 2; }
	agentik decisions render --check --ledger DECISIONS.md

doctor:
	plugin/bin/agentik-consult doctor

# Optional, for developers: the plugin runs with no CLI. It refuses a dirty tree, then runs the
# plugin's own launcher's install-cli, which freezes plugin/lib under
# $(PREFIX)/share/agentik-consult/<hash>/ and writes $(PREFIX)/bin/agentik-consult and the
# `agentik` command. PREFIX defaults to $(HOME)/.local, so HOME or PREFIX aims it at a temp home.
PREFIX ?= $(HOME)/.local
install:
	@if [ -n "$$(git status --porcelain 2>/dev/null)" ] || ! git rev-parse --verify --quiet HEAD >/dev/null; then \
	echo "install: refused, the tree is dirty or has no HEAD; commit first" >&2; exit 2; fi
	plugin/bin/agentik-consult install-cli --prefix "$(PREFIX)"

# The landing's derived line (GUIDE section 7): plugin.json's version, STAMP_VERSION when given,
# else the next patch above the version at STAMP_BASE (main where empty); nothing else.
STAMP_BASE ?= main
stamp:
	$(PY) scripts/stamp --base "$(STAMP_BASE)"$(if $(STAMP_VERSION), --version "$(STAMP_VERSION)")
