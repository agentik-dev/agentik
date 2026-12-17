---
format: spec/1
first-number: 2
tag-adr: adr
tag-reverses: reverses-adr
tag-milestone: milestone
tag-pending: pending
tag-manual: manual
---
# Spec

<!-- Generated from spec/ by `agentik spec render`; never edit this file. -->

## In force

### Surface
- 1.1 A verb MUST leave every file of the repo it reads unchanged.
- 1.2 `check` MUST get an existing rule's verdict by running the tool that owns the rule.
- 1.3 `check` MUST NOT hold a copy of a rule another tool owns.
- 1.4 `check` MUST NOT start a model.
- 1.5 `review` MUST start only on a person's command, never from a hook, a schedule or another tool.
- 1.6 `review` MUST write a proposed rewrite outside the repo under review.
- 2.1 `check` MUST verify, in an external-mode repository, by a live uncached `git status --porcelain`, that no tracked or untracked suite or Augment file is in it.
