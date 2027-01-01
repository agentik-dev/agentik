# The interpreter for the stdlib scripts, resolved once (the owner's ruling 2026-09-23 14:55 (5)).
PY := $(shell pyenv which python3 2>/dev/null || command -v python3)
# make through a variable: a literal $(MAKE) in check's line would run it under
# `make -n check` (the relay's verify probe), taking the lock or waiting on load.
UNLOCKED := $(MAKE)
DOCLINT_SHA := 26eaf2c84aadb822f8d63a0257b063afcc0ba6d9bbcf1d2d856abe4c6388341f
BINDIR ?= $(HOME)/.local/bin
# The Python side's prefix (rl1-serve R10): install-cli writes $(PREFIX)/bin/agentik-relay-serve.
PREFIX ?= $(HOME)/.local
# The Python side's floor and the python3.12 its tests also run under, where one runs (rl1-serve R11).
FLOOR := /usr/bin/python3
ifeq ($(origin PY312),undefined)
PY312 := $(shell for p in "$$(command -v python3.12 2>/dev/null)" "$$(uv python find 3.12 2>/dev/null)"; do [ -n "$$p" ] && "$$p" -c '' >/dev/null 2>&1 && { echo "$$p"; break; }; done)
endif
# The plugin's version, the one read of plugin.json (readme-status's), and the
# stamp build and install give the binary (RV1 R1); a bare go build says unstamped.
PLUGIN_VERSION := $(shell sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' plugin/.claude-plugin/plugin.json)
STAMP := -X main.version=$(PLUGIN_VERSION)
NIGHT := github.com/agentik-dev/agentik-relay/internal/night
# rl3 R1: go test's -p follows the gate's AGENTIK_CPUS, min(8, max(1, int(AGENTIK_CPUS))), as
# decisions' p1a R5 computes it; unset, empty or a value int() refuses, no -p (go's default).
GOTEST_P := $(if $(strip $(AGENTIK_CPUS)),$(shell $(PY) -B -c 'import sys; a = sys.argv[1].strip(); \
	print("-p %d" % min(8, max(1, int(a))) if a.lstrip("+-").isdigit() else "")' "$(AGENTIK_CPUS)" 2>/dev/null))
GOTEST := go test $(strip -race $(GOTEST_P) -timeout 45m)

JAVA ?= $(shell test -x /opt/homebrew/opt/openjdk/bin/java && echo /opt/homebrew/opt/openjdk/bin/java || command -v java)
TLA_JAR = design/tla/.tools/tla2tools.jar

.PHONY: help check check-unlocked test py-test acceptance trace vet fmt lint lint-extra doclint hygiene descriptions validate binary-version-check build install doctor readme readme-status readme-stamp clean tla tla-tools
help:
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | sed 's/:.*## /\t/'
check:  ## the gate, bounded (conventions §5): one per tree (.check.lock), a 2520 s wall, held above load 4 x cores only when the CPU confirms the load
	$(PY) -B scripts/bounded --lock .check.lock --wall 2520 --load 4 -- $(UNLOCKED) check-unlocked
check-unlocked: test py-test acceptance vet fmt doclint hygiene plugin-version-check binary-version-check descriptions validate  ## the gate's body: test, vet, fmt, doclint, hygiene, the binary's stamp, descriptions, validate, README freshness
	@if [ ! -f design/readme/source.md ]; then echo "readme: skipped, absent design/readme/source.md"; \
	elif shasum -c --status design/readme/rendered.sha256; then echo "readme: fresh"; \
	else echo "readme: stale, run make readme"; exit 2; fi
# Rechecking millions of file accesses for cached night results can take longer
# than running the shards. Use -count=1 to skip result caching and keep the build cache.
test:  ## go test (no network, no quota): every package but internal/night and internal/gate in one go test, beside one go test of each of those per line of its testdata/shards.txt, all at once, non-zero when any is (AR84, rl3 R2); -p from AGENTIK_CPUS, 1 to 8 (rl3 R1); the 45 min package timeout a ceiling
	for s in internal/night/testdata/shards.txt internal/gate/testdata/shards.txt; do test -s $$s || { echo "test: $$s is missing or empty, so no test of its package would run"; exit 2; }; done; \
	pids=; $(GOTEST) $$(go list ./... | grep -vE '/internal/(night|gate)$$') & pids=$$!; \
	while read -r p; do $(GOTEST) -count=1 -run "$$p" ./internal/night & pids="$$pids $$!"; done < internal/night/testdata/shards.txt; \
	while read -r p; do $(GOTEST) -run "$$p" ./internal/gate & pids="$$pids $$!"; done < internal/gate/testdata/shards.txt; \
	rc=0; for p in $$pids; do wait $$p || rc=$$?; done; exit $$rc
py-test:  ## the Python side's tests (rl1-serve R11) under the floor, then under python3.12 where one runs (each says which ran)
	$(FLOOR) -B -m unittest discover -s tests/serve
	@if [ -n "$(PY312)" ]; then echo "py-test: $(PY312)"; "$(PY312)" -B -m unittest discover -s tests/serve; else echo "py-test: no python3.12 runs here; the floor alone ran"; fi
# The feature files under features/, whose tags cite statements of spec/, run by agentik-commons'
# scripts/gherkin-run under py-test's interpreters, the floor, then python3.12 where one runs (each
# says which ran); each run writes its Cucumber JSON report to ACCEPTANCE_REPORT.
ACCEPTANCE_REPORT = dist/acceptance-cucumber.json
acceptance:  ## the feature files (features/) under the floor, then under python3.12 where one runs (each says which ran), the report at dist/
	@echo "acceptance: the floor, $(FLOOR)"
	PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=plugin/lib $(FLOOR) scripts/gherkin-run --out $(ACCEPTANCE_REPORT) features
	@if [ -n "$(PY312)" ]; then echo "acceptance: $(PY312)"; PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=plugin/lib "$(PY312)" scripts/gherkin-run --out $(ACCEPTANCE_REPORT) features; else echo "acceptance: no python3.12 runs here; the floor alone ran"; fi
# Not in check: acceptance, then the spec tool's reading of its report, a line a statement. The
# report is read even after a red run, so a contradicted line shows; trace is red where the runner
# was, where `agentik spec` is not on PATH, and where a line reads contradicted, since
# `trace --results` itself exits 0 on one.
trace:  ## acceptance, then agentik spec trace over its report: red on a contradicted line (not in check)
	@agentik spec trace --help >/dev/null 2>&1 || { echo "trace: unrun, no agentik spec on PATH" >&2; exit 2; }
	@$(UNLOCKED) --no-print-directory acceptance; rc=$$?; \
	out=$$(agentik spec trace --results $(ACCEPTANCE_REPORT)) || rc=1; printf '%s\n' "$$out"; \
	if printf '%s\n' "$$out" | grep -Eq '^[^ ]+ +contradicted( |$$)'; then \
	echo "trace: a statement reads contradicted" >&2; [ $$rc -ne 0 ] || rc=1; fi; \
	exit $$rc
vet:  ## go vet, then the README's top (GUIDE §10)
	go vet ./...
	$(PY) -B scripts/readme-top
fmt:  ## gofmt: exit 2 naming the files it would change
	@files=$$(gofmt -l cmd internal); if [ -n "$$files" ]; then echo "fmt: gofmt would change:"; echo "$$files"; exit 2; fi
lint: vet  ## conventions §5 name for vet
.PHONY: staticcheck ruff mypy
lint-extra: lint staticcheck ruff mypy  ## optional local analyzers, with preinstalled tools
staticcheck:
	staticcheck ./...
ruff:
	ruff check --no-cache plugin/lib/relay_serve tests/serve
mypy:
	MYPYPATH=plugin/lib/_vendor mypy plugin/lib/relay_serve
doclint:  ## the doc gate (conventions §5), its bytes pinned (conventions §6), then scripts/recordlint on HANDOFF.md and NICE_TO_HAVE.md (hq design/05 §4)
	@echo "$(DOCLINT_SHA)  scripts/doclint" | shasum -a 256 -c --status || { echo "doclint: scripts/doclint is not conventions §6's copy"; exit 2; }
	$(PY) -B scripts/doclint
	$(PY) -B scripts/recordlint
hygiene:  ## the public-hygiene scan (conventions §6); scripts/{agentik,hygiene,bounded} pinned by scripts/vendored.sha256 (agentik-commons scripts/sync)
	@shasum -a 256 -c --status scripts/vendored.sha256 || { echo "hygiene: scripts/{agentik,hygiene,bounded} are not agentik-commons' copies (scripts/vendored.sha256; run its scripts/sync)"; exit 2; }
	$(PY) -B scripts/hygiene
plugin-version-check:  ## the plugin's version check (agentik-commons GUIDE §7): red when a file under plugin/ changed after the commit that last set its version
	$(PY) -B scripts/plugin-version-check
binary-version-check:  ## the stamp (RV1 R2): build's flags into a temp folder, the pid home and lock port linked there as the tests link them; --version says the plugin's version; the binary and its folder removed
	@d=$$(mktemp -d) && trap 'rm -f "$$d/agentik-relay"; rmdir "$$d"' EXIT && \
	port=$$($(PY) -B -c 'import socket; s=socket.socket(); s.bind(("", 0)); print(s.getsockname()[1])') && \
	go build -ldflags "$(STAMP) -X $(NIGHT).PidHomeLink=$$d -X $(NIGHT).LockPortLink=$$port" -o "$$d/agentik-relay" ./cmd/agentik-relay && \
	got=$$("$$d/agentik-relay" --version) && \
	if [ -n "$(PLUGIN_VERSION)" ] && [ "$$got" = "relay $(PLUGIN_VERSION)" ]; then echo "binary-version: $$got, the plugin's"; \
	else echo "binary-version: --version says '$$got', want 'relay $(PLUGIN_VERSION)'"; exit 2; fi
descriptions:  ## the plugin's loaded description bytes (hq design/09 §2, packet P1): one line each and the sum, red over 1,024 B; scripts/plugin-description-bytes vendored from agentik-commons
	$(PY) -B scripts/plugin-description-bytes plugin
validate:  ## claude plugin validate plugin/ (doclint's plugin rule runs in check's doclint step)
	$(PY) -B scripts/bounded --wall 60 -- claude plugin validate plugin/
build:  ## bin/agentik-relay, stamped with the plugin's version
	go build -ldflags "$(STAMP)" -o bin/agentik-relay ./cmd/agentik-relay
install:  ## agentik-relay into BINDIR, then the Python side's install-cli into PREFIX behind the clean-tree guard (rl1-serve R10); relay a link to it (until 2026-12-31), the agentik front door beside it where none or an older one is there (scripts/install-door, DW1R); GOPATH's relay relinked when it exists (agentik-r1 §4.1, D3)
	mkdir -p $(BINDIR)
	go build -ldflags "$(STAMP)" -o $(BINDIR)/agentik-relay ./cmd/agentik-relay
	ln -sf agentik-relay $(BINDIR)/relay
	sh scripts/install-door scripts/agentik $(BINDIR)/agentik
	g="$$(go env GOPATH)/bin/relay"; if [ -e "$$g" ] || [ -L "$$g" ]; then ln -sf $(BINDIR)/agentik-relay "$$g"; fi
	@if [ -n "$$(git status --porcelain --ignored=matching -- plugin/lib plugin/bin plugin/.claude-plugin/plugin.json | grep -vE '/(__pycache__/|\.DS_Store)$$|\.pyc$$')" ]; then \
	  echo "install: plugin/lib, plugin/bin or plugin.json is dirty; commit it first (the Python side installs one committed tree)" >&2; exit 2; fi
	plugin/bin/agentik-relay-serve install-cli --prefix "$(PREFIX)"
doctor:  ## claude, git, tmux on PATH
	go run ./cmd/agentik-relay doctor
readme-status:  ## rewrite the source's one Status: line (plugin version, today, the Go test count); idempotent
	@v=$(PLUGIN_VERSION); \
	n=$$(grep -rhc '^func Test' internal cmd | paste -sd+ - | bc); d=$$(date +%F); \
	sed "s/^Status: .*/Status: version \`$$v\`, rendered \`$$d\`, \`$$n\` Go tests./" design/readme/source.md > design/readme/source.md.tmp && \
	mv design/readme/source.md.tmp design/readme/source.md
readme-stamp:  ## write the two-line sidecar design/readme/rendered.sha256 (source, README)
	shasum -a 256 design/readme/source.md README.md > design/readme/rendered.sha256
readme: readme-status  ## render README.md from the source through respeak under design/readme/contract.txt, then stamp (spawns claude; never run by check)
	claude -p "/respeak:respeak technical design/readme/source.md; $$(cat design/readme/contract.txt)" --allowedTools 'Read Write' --max-turns 8
	@$(UNLOCKED) readme-stamp
tla:  ## TLC over design/tla (relay-r1 §16): the night clean, the two storms found; never fetches, never in check
	@JAVA="$(JAVA)" TLA_JAR="$(TLA_JAR)" design/tla/check.sh
e2e:  ## the night end to end (relay-r1 §11): nine cases over a fixture repo and the fake claude, about 3 minutes; never in check
	go test -tags e2e ./cmd/agentik-relay -run 'TestE2E_' -count=1 -v -timeout 12m
tla-tools: $(TLA_JAR)  ## fetch tla2tools.jar once into the gitignored design/tla/.tools/ (the network)
$(TLA_JAR):
	mkdir -p $(dir $(TLA_JAR))
	curl -fsSL -o $@ https://github.com/tlaplus/tlaplus/releases/latest/download/tla2tools.jar
clean:
	rm -rf bin
