# Packet s2-issue-discovery-checkpoint

| item | value |
|---|---|
| from | Include the canonical product in default issue discovery. Show a usable minimal state example in help and when recommending a checkpoint. |
| pin | main 9902da8dd, harness 0.5.54 and session 2.0.0-alpha.402, both session environments linked |
| wall | Product worktree only. Temporary homes, stub issue reads, no installation, live service, push or issue action. |
| may touch | Harness issue discovery and session checkpoint instructions, tests, documentation and releases |
| acceptance | Section 3 |
| budget | One builder, bounded local tests one at a time |
| verify | Focused tests on both interpreters, then full check by coordinator after independent review |

## 1. What the source says

With a fake runner returning one issue on the product alone, issues --all --json exits
zero with no rows. Adding --repo for that repository gives one row. Showing its full
reference without the flag exits 2. Checkpoint help lists the four state headings
without the required title format or the last section's path and closing line.

## 2. Rulings

Keep historical mappings, explicit repository selection, issue scrubbing and report
destinations. Read each repository once. Keep state optional for Claude and unsupported
for Codex. Preserve validation, commands, marker shape and bounded hook output.

## 3. Interfaces and acceptance

| Interface | Expected result |
|---|---|
| issues | Include the product by default and support show on its emitted reference. |
| --repo | Read only selected repositories, once each, and preserve legacy references. |
| checkpoint --help | An example can pass unchanged through the state validator. |
| Checkpoint advice | Show the example beside applicable respawn instructions and keep command lines intact. |

## 4. Findings that name this row

The public tool map predates consolidation. The state description alone omits required lines.

## 5. Forbidden reads

No live issue service, host, user account or session state.

## 6. Report

Report the read targets, validated example, tested interpreters and untested paths.
