---
description: Lint the ledger, then write or check its generated block in CLAUDE.md
argument-hint: "[--scope tree] [--into <path>] [--check | --lint | --fold-tails | --repair] [--ceiling]"
allowed-tools: Bash(agentik-decisions *)
disable-model-invocation: true
---

Run `agentik-decisions render $ARGUMENTS` and relay its output verbatim. Exit 1 means a
lint problem, each printed as `file:line: message`, or with `--check` a stale
block. It rewrites a block that is there and never adds one: a file that holds none, or
is absent, exits 2 with nothing written; for the CLAUDE.md beside the ledger the line names
`agentik decisions init` (here `/decisions:init`), which adds it. `--fold-tails` first writes each tail in force in form T2, `(FIRST; amended K
times, A to B; amended DATE, source)`, and exits 2 unless git's HEAD holds the
ledger as it stands, so git keeps every tail it cuts whole. The block is loaded on
every turn: a write names its growth, `X B to Y B, +D B`, and a clean `--lint`
prints its size. `--scope tree` writes the ledger's `Every session of the tree`
alone, the whole file, into the CLAUDE.md of the folder that holds the repo; it
never replaces a file it did not write, and `--check` fails when that file is
absent or stale. Without `--into` it refuses a folder that holds another tree's folder of
checkouts, since a file there would load in that tree too, but not a folder of worktrees
of the folder's own checkouts; a plain `--into` never
replaces a tree's file. `--check` and `--lint` print the file's loaded bytes beside its
ceiling, and `--ceiling` exits 1 when it is over. `--lint` warns on an `Every
session` title outside the ten behaviours and on a rule word in a hand-written
line; a warning never changes the exit. On a format-2 ledger, `--repair` completes a
stopped write from `.new.journal`, sweeps stray temp files at least 60 s old, drops
duplicate `adr` lines and blank lines from `decisions/log.jsonl`, and renders; it acts
only on the ledger's own files, keeps a journal naming any other file or an edit-gates
list, and asks for a code at your own terminal before it changes an edit-gated file.
