---
adr: 8
title: A reproduced bug fix may change a format-1 ledger's verb
status: superseded
area: Ledger format
date: 2026-12-10
source: 2026-12-10, the owner's yes to the draft
---
# ADR 8: A reproduced bug fix may change a format-1 ledger's verb

## Context
1.2 bars any change to a verb's behaviour on a ledger without `format: 2`, so a bug found on format 1 stays there. Cleanup packet c2 fixed the shell quoting of the command `render` prints only on format-2 ledgers for that reason; on format 1, a ledger under a path with a space (row n199) still gets a command that fails with exit 2. Options considered: keep 1.2 as written, so format 1 keeps its bugs; let a fix land where a test reproduces the bug on the unchanged code (chosen, the owner's pick of 2026-12-10). New behaviour on format 1 stays barred.

## Decision
A verb's behaviour on a ledger without `format: 2` changes only to fix a bug that a test reproduces on the code before the fix; new behaviour on format 1 stays barred. ADR 9 widens this for `migrate`.

## Consequences
A citation of 1.2 resolves to 8.1; 1.1 stays in force in ADR 1. Row n199's quoting fix may reach format-1 ledgers in a packet whose test is red before the fix.
