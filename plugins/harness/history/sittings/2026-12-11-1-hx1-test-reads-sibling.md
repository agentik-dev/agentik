# Sitting 2026-12-11-1: hx1-test-reads-sibling, a test that read the checkout beside the repo

| item | value |
|---|---|
| goal | the observer HTTPS update test passes whether or not a checkout of agentik-observer sits beside the repo |
| budget | builder, about 90 tool calls |
| pin | main `9799b0d` |
| window | 1000k |
| agents | 0 |

## Done-ness
- [x] the sitting's page written at open: this file
- [x] reproduced in a scratch layout (a copy named agentik-harness beside an agentik-observer clone with an upstream): step 4 ran `git -C <scratch>/agentik-observer pull --ff-only` and `uv tool install --force <scratch>/agentik-observer`, not the HTTPS install
- [x] the fix, test only: `plugin_copy()` runs the launcher from a copy of `plugin/` in the test's temp folder, which is no git checkout, so the update records no source checkout outside it; both tests that ran an update with the source pull on use it
- [x] no version step: `plugin/` is unchanged
- [x] the coordinator's second item: the spec store's files (`SPEC.md`, `spec/*.md`, `spec/log.jsonl`) in `.hygiene-allow` as `sibling`, after the ledger's rows; the tree scan holds 0 hits outside the allowlist
- [x] the full check queued through the gate after the last commit (first job 20261211-060504-6985 on c1b3997)

## Handover
- A small change (suite entry 17): no packet; the record is the coordinator's.

## Waits on the owner
- none

## Next act
The check's result; then the review or the landing.

## Exit
closed: the test isolated from the folder layout, red then green in the scratch layout; the full check queued through the gate
