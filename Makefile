PY := /usr/bin/python3
COMPONENTS := $(shell awk -F'\t' '$$1 ~ /^[a-z]/ && NF == 3 {print $$1}' components.tsv)

.PHONY: check check-all test root-lints hygiene hygiene-range build-plugins sync-check copy-check

# The root's proofs, then the check of each component the branch changed (scripts/check-affected).
check:
	$(PY) scripts/import --verify
	$(PY) scripts/root-tests
	$(MAKE) --no-print-directory root-lints
	$(PY) scripts/check-affected --run

# The root's tests, each file in a process of its own, at most 4 at once (AGENTIK_CPUS); red unless
# each test that discover finds in tests/ ran once.
test:
	$(PY) scripts/root-tests

# The root's own files: the edit-gate list is current and holds every active line of main's
# (scripts/root-gates); each plugin's _vendor/ is the build of its sources (scripts/build-plugins);
# each copy commons' sync placed is commons' file; then the root's scan.
root-lints:
	$(PY) scripts/root-gates --check
	$(PY) scripts/build-plugins --check
	$(MAKE) --no-print-directory sync-check
	$(MAKE) --no-print-directory copy-check
	$(MAKE) --no-print-directory hygiene

# Each plugin's vendored bundle, <prefix>/plugin/lib/_vendor/, written from bundles.tsv; the same
# sources give the same bytes. Commit what it writes; root-lints is red where a rebuild changes it.
build-plugins:
	$(PY) scripts/build-plugins

# Every component that holds scripts/vendored.sha256: its copies are commons' files, by commons'
# sync --check (the component's own check holds a copy to its list, never to commons); red at none.
SYNCED := $(patsubst %/scripts/vendored.sha256,%,$(wildcard packages/*/scripts/vendored.sha256 plugins/*/scripts/vendored.sha256))
sync-check:
	@[ -n "$(strip $(SYNCED))" ] || { echo "sync-check: no component holds a pin list (scripts/vendored.sha256): a check of none is no pass"; exit 1; }
	@for p in $(SYNCED); do sh packages/commons/scripts/sync --check $$p >/dev/null || { sh packages/commons/scripts/sync --check $$p; exit 1; }; done; echo "sync-check: $(words $(SYNCED)) components hold commons' copies"

# Standalone copies outside the plugin bundles and commons sync lists.
copy-check:
	cmp plugins/session/plugin/lib/claude_session/guardproc.py plugins/harness/plugin/lib/agentik_harness/guardproc.py
	cmp packages/commons/scripts/recordlint plugins/harness/plugin/lib/scaffold/hq/scripts/recordlint

# The root's hygiene scan: the tree's files outside every component, under the root .hygiene-allow
# (scripts/root-hygiene calls packages/commons/scripts/hygiene; a component's files are its own).
hygiene:
	$(PY) scripts/root-hygiene

# The repo's own commits of a range, RANGE=<a>..<b>: what gate land and gate publish run on a span.
# Each own commit whole: its root paths under the root .hygiene-allow, a component's paths from
# that component's folder under its own, and a merge's own content. An ancestor of a commit
# import.lock pins was scanned in its source and is not scanned again. A change of an edit-gate
# list that main's root list or the branch's gates is red unless it only adds (hq R4).
hygiene-range:
	@[ -n "$(RANGE)" ] || { echo "hygiene-range: RANGE=<a>..<b> names the span"; exit 2; }
	$(PY) scripts/root-hygiene --require-private --range "$(RANGE)"

# Every component's check in turn; stops at the first failure.
check-all:
	@for n in $(COMPONENTS); do $(MAKE) --no-print-directory check-$$n || exit $$?; done

# One component's check: make check-<name>, the name from components.tsv.
check-%:
	@p=$$(awk -F'\t' -v n='$*' '$$1 ~ /^[a-z]/ && $$1 == n {print $$2}' components.tsv); \
	test -n "$$p" || { echo "make: no component named $*" >&2; exit 2; }; \
	$(MAKE) -C "$$p" check
