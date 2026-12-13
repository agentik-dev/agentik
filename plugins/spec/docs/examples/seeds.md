---
format: requirements/1
key: seeds
title: The seed library
revision: 2
status: ready
---

## Problem

A community garden lends packets of seed to its members. Volunteers count the packets on a paper sheet, so nobody can tell which seeds are left.

## Requirements

### R1: Packets are lent
Priority: must

- R1.1: When a member takes a packet, the app shall lower that seed's count by one.
- R1.2: When a seed's count reaches zero, the app shall mark the seed as out and keep it in the list members see.

### R2: Volunteers know the stock
Priority: should

- R2.1: When a volunteer opens the stock page, the app shall list each seed with its count.
- R2.2: When a week ends, the app shall send the volunteers the list of seeds that are out.

## Answered

- P1: taken
- P2: taken as R2.2
