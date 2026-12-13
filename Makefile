PY := /usr/bin/python3
COMPONENTS := $(shell awk -F'\t' '$$1 ~ /^[a-z]/ && NF == 3 {print $$1}' components.tsv)

.PHONY: check check-all test

# The root's proofs, then the check of each component the branch changed (scripts/check-affected).
check:
	$(PY) scripts/import --verify
	$(PY) -m unittest discover -s tests
	$(PY) scripts/check-affected --run

test:
	$(PY) -m unittest discover -s tests

# Every component's check in turn; stops at the first failure.
check-all:
	@for n in $(COMPONENTS); do $(MAKE) --no-print-directory check-$$n || exit $$?; done

# One component's check: make check-<name>, the name from components.tsv.
check-%:
	@p=$$(awk -F'\t' -v n='$*' '$$1 ~ /^[a-z]/ && $$1 == n {print $$2}' components.tsv); \
	test -n "$$p" || { echo "make: no component named $*" >&2; exit 2; }; \
	$(MAKE) -C "$$p" check
