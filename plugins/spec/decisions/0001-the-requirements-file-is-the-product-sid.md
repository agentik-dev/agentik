---
adr: 1
title: The requirements file is the product side's, and its lint is one file
status: accepted
area: Format
date: 2026-12-10
source: the owner's word, given in agentik-hq session 2026-12-10-14 through the batch and recorded in agentik-hq history/sittings/2026-12-10-14.md
---
# ADR 1: The requirements file is the product side's, and its lint is one file

## Context

A product keeps its requirements in a file of format requirements/1, which the product's people write and own. This tool reads that file and takes ready revisions in; it never edits one. The format's checker, `reqlint.py`, also runs in a product-side repository that does not install this tool, so it travels as one file, told from another copy by its SHA-256, and `agentik spec lint` must give the same verdict as that copy.

## Decision
The requirements file belongs to the product side: no verb of this tool writes a live requirements file. The format's checker, `reqlint`, is one file that imports the standard library alone and runs when it is copied out of this repository with nothing beside it. `agentik spec lint` runs that same file and gives the output and the exit code that `reqlint` gives for the same input.

## Consequences

A product-side check pins its copy of `reqlint.py` by the sum in `plugin/lib/reqlint.sha256`, and `make check` fails where that sum is stale. A change to the format's rules is a change to `reqlint.py` and to its page, `docs/requirements-1.md`, in one release. A verb that would rewrite a requirements file, such as a fixer, is out of scope while this holds.
