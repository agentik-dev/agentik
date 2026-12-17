---
spec: 15
title: One preview and one confirmed write accept a batch across ledgers
status: proposed
area: Batch acceptance
date: 2026-12-16
---
# Spec record 15: One preview and one confirmed write accept a batch across ledgers

## Statements
- 15.1 `agentik decisions accept --preview` with no ledger named MUST take every ledger of the component prefixes the repository registers and of the product repository that encloses it.
- 15.2 `agentik decisions accept --preview` MUST take explicit ledger files, each with a range of ADR numbers.
- 15.3 `agentik decisions accept --preview` MUST fold every ledger of the batch in memory and write no file.
- 15.4 `agentik decisions accept --preview` MUST refuse a batch after which a loaded instruction file passes its scope's ceiling in `tree.CEILINGS`: 4096 bytes for an hq's file, 3072 for a repo's, 6144 for the global file and 2048 for a tree's file.
- 15.5 `agentik decisions accept --preview` MUST read a superseding draft's clause mappings from the draft file itself when no manifest is given.
- 15.6 `agentik decisions accept --preview` MUST refuse a manifest entry for any ADR but a component ADR that the batch affirms or retires and that no draft of the batch changes.
- 15.7 `agentik decisions accept --preview` MUST print a SHA-256 digest of the batch over every draft file, the head of each ledger's log and the manifest file.
- 15.8 `TerminalChallenge` MUST read one 6-character code from `/dev/tty` and refuse after one wrong attempt.
- 15.9 `agentik decisions accept` MUST refuse, before it prompts, when an agent's environment variable is set.
- 15.10 `agentik decisions accept` MUST refuse, before it prompts, when an agent process is among its ancestors.
- 15.11 `agentik decisions accept` MUST refuse, before it prompts, when a live agent process is attached to its terminal session.
- 15.12 `agentik decisions accept` MUST NOT refuse a terminal multiplexer or a terminal emulator among its ancestors when no agent process is attached to it.
- 15.13 `agentik decisions accept` MUST take, in place of the terminal code, a batch code at most 30 minutes old and unused, whose SHA-256 equals the stored token and whose batch digest equals the preview's.
- 15.14 `agentik decisions` MUST NOT print a batch code to an agent's standard output.
- 15.15 `agentik decisions accept` MUST stage each replacement file in the folder of the ledger it replaces.
- 15.16 `agentik decisions accept` MUST write each ledger file's pre-image to a journal and fsync a commit marker before it marks a batch code used.
- 15.17 `decisions.recover` MUST restore the pre-images and leave the batch code unused after a crash before the commit marker.
- 15.18 `decisions.recover` MUST finish the batch's draft clean-up after a crash after the commit marker.
- 15.19 `decisions.recover` MUST leave every ledger of a batch either all as before or all as accepted after a kill at any point of `accept`.
