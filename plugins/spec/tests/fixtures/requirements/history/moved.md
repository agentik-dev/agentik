---
format: requirements/1
key: queue
title: The build queue
revision: 2
status: ready
---

## Problem

A repository's checks run one at a time on a shared build machine. Merged worktrees pile up while a long check runs, and the disk fills before the clean-up job gets a turn.

## Goals

- G1: The disk stays under 90 percent full while a check runs.
- G2: A maintainer removes 0 merged worktrees by hand in a month.

## Non-goals

- N1: Cleaning worktrees whose branch is not merged.
- N2: Spreading checks over more than one build machine.

## Requirements

### R12: Disk is freed while a check runs
Priority: must
As a maintainer, I want merged worktrees removed without waiting for a build, so that a long check never fills the disk.

- R12.1: While a check runs, the queue shall start the clean-up job beside it.
- R12.2: When the clean-up job passes its time limit, the queue shall stop it and report how many worktrees remain.
- R12.3: If the clean-up job is stopped, then the queue shall report the worktrees it left.
- R12.4: If the clean-up job is stopped, then the queue shall resume from the first worktree not yet removed at its next run.

Example for R12.2: a backlog larger than one run
  Given 600 merged worktrees and a limit that covers 500
  When the clean-up job runs
  Then it stops at its limit and reports 100 remaining

## Qualities

- Q1: Clean-up lag. Scale: minutes from a merge to the removal of its worktree. Meter: the queue's log over one week. Must: 30 or less.

## Terms

- **worktree**: a checkout of one branch beside the repository's main checkout.
- **clean-up job**: the queue's job that removes the worktrees of merged branches.

## Open questions

- ?1 (Q1): Is 30 minutes short enough for a build machine with a small disk?

## Answered

- P3: taken as R12.3

## Removed

- R11.4: the queue no longer holds a check back while the clean-up job runs.
