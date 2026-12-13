---
format: requirements/1
key: tool-loans
title: Tool loans
revision: 1
status: draft
---

## Problem

The neighbourhood tool library lends drills, ladders and saws from a shed. Volunteers at the counter write each loan on a paper card, so a member cannot tell whether a tool is in before they walk over, and a tool that is not brought back is noticed weeks later.

## Goals

- G1: Fewer than 2 tools a year are lost.
- G2: A member learns whether a tool is in within 1 minute, without coming to the shed.

## Non-goals

- N1: Taking payment for a loan.
- N2: Delivering tools to a member's home.

## Requirements

### R1: Lending and return
Priority: must

- R1.1: When a member borrows a tool, the app shall mark the tool as out.
- R1.2: When a member borrows a tool, the app shall set the loan's due date 14 days after the day of the loan.
- R1.3: When a volunteer records a tool's return, the app shall mark the tool as in.
- R1.4: If a member returns a tool after its due date, then the app shall charge the member a late fee of 1 euro for each day late.
- R1.5: If the counter loses its network connection, then the app shall let the volunteer record loans and returns and send them when the connection is back.

### R2: Reminders
Priority: should

- R2.1: When a loan is 1 day from its due date, the app shall send the member a text message that names the tool and the due date.

### R3: Reservations
Priority: could

- R3.1: While a tool is out, when a member reserves it, the app shall hold the tool for that member for 2 days after its return.

## Qualities

- Q1: Lookup time. Scale: seconds from the check whether a tool is in to its answer. Meter: the app's log over one week. Must: 2 or less.

## Open questions

- ?1 (R1.1): May a member under 18 borrow a power tool?
