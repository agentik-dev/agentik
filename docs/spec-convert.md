# Converting requirements to statements: the `convert` skill

A conversion takes the newest delta of one requirements file ([requirements-1.md](requirements-1.md))
and sends each id it owes somewhere: to behaviour statements in force, to new statements in a
draft spec record ([spec-store.md](spec-store.md)), to a deferral with its reason, or back to the
product side as a proposal ([spec-proposals.md](spec-proposals.md)). The link is the allocation
log ([spec-allocation.md](spec-allocation.md)); the conversion ends when `allocation --check`
gives no finding for the key.

It runs after `intake` took a revision in, or when `status --check` says a ready revision waits,
or when `status <key>` reads an id `owed`. A session runs it through the skill `convert`, the file
`plugin/skills/convert/SKILL.md` of the plugin; this page states the same procedure for a person.

The ids on this page: `R1.1` is sentence 1 of requirement group `R1` of the requirements file, and
`Q1` a quality; `?1` is an open question of the file; `P1` is a proposal of the key's proposals
log; `1.1` is statement 1 of spec record 1, written `kettle-app/1.1` with the name of the repo that
holds it.

## The procedure

Where the area's statements are in more than one code repo of one records holder, each step takes
the additions under [An area in more than one repo](#an-area-in-more-than-one-repo).

1. **Read the delta.** `agentik spec status --check` lists each revision that waits; run the
   `agentik spec intake requirements/<key>.md` it names, which prints the delta. Where nothing
   waits, `agentik spec status <key>` gives each id's state, and the ids `owed` are the ones to
   convert. An id that an open question holds (`held`) is passed over and listed in the report;
   the rest of the delta is converted.
2. **Decide each id**, in file order, as one of the four outcomes below, from its sentence and
   its group's `Priority:` line in the frozen copy `requirements/<key>/<n>.md`, where `<n>` is the
   revision that `status <key>` names in its heading. An id that is unclear is sent back with
   `raise` whatever its group's priority; a deferral is for an id whose sentence is clear. A
   `could` id is scheduled where the session's own task names it, or its group, as one to build
   now; where the task names none, it is deferred. Where no id is owed, the session goes to step 5
   and then to step 7, and runs neither `propose` nor `accept`.
3. **Draft the new statements**: one spec record by area, with `agentik spec propose --title T
   --area A --statement S`, each statement's keyword by the table under
   [Priority to keyword](#priority-to-keyword). The area is one the statements in force already
   use (`statements --json` gives each statement's `area`), or a new one for a new subject. A
   statement that takes the place of one in force ends `(rewords A.B)` or `(replaces A.B)`.
   `propose` prints the draft's number and ends `; its number is provisional until accept or
   reject logs it`. Then the line of each id the draft serves:
   `agentik spec allocation <key> <id>... --to <repo>/<N.K>`, named by the draft's own ids. These
   lines read `suspect` in `status` until `accept`. Where `accept` refuses with
   `spec record N: one number names ...`, a merge brought in a record of the draft's number:
   `agentik spec propose --renumber N` gives the draft the next number, and its lines are
   written again with it.
4. **A choice of mechanism**: a real one met on the way is drafted as an ADR with
   `agentik decisions propose`, and the session stops there for the owner, leaves the lines of
   step 3 as they are and says so in its report; a reversible one is decided, and noted in the
   spec record's title or statements.
5. **Check**: `agentik spec allocation --check <key>`, and clear every finding but
   `not in force: <repo>/<N.K>, not in <repo>'s list` for a statement of the draft. The check
   exits 1 while that finding stands; the exit is expected at this step alone.
6. **Accept**: `agentik spec accept N --preview`, then `agentik spec accept N --source S`. The
   session that coordinates the repository's build, or a maintainer, accepts, not the
   repository's owner ([ADR 3](../decisions/0003-who-accepts-a-spec-record-and-where.md)); a
   conversion session that is not that session stops after `accept --preview` and reports the
   draft. `S` names on whose word and from which record of the work the statements come; it is
   written into the record, so it names no product id, as
   `--source "the kiosk's build session, from its task list for the receipts"`. Where
   the record took a statement in force out of force, `accept` names on stderr each id it made
   `suspect` ([The allocation's line](spec-store.md#the-allocations-line)), in every key of the
   records holder; each gets its line in force, `line` of `agentik spec status <key> --json`,
   written again whole, as a line replaces the one before: the successor in the old statement's
   place, and each other statement and choice the line names. Where `accept --except` or
   `propose --renumber` gave a statement another id, its lines are written again with that id.
   Then `agentik spec allocation --check`, with no key, gives no finding of this key and none the
   record caused in another.
7. **Report**: `agentik spec status <key> --write`, then the ids converted, deferred and sent back,
   the ids passed over, the statements that the check lists as `unallocated`, and, where the
   session gave the check `--rows FILE`, the statements it lists as `no row:`, which no build row
   names: a build row is cut for each.

## An area in more than one repo

The records holder of several code repos is one checkout, and one id may be met by statements of
two of them. The session works in the checkout of one of them and names each other one with
`--repo DIR`, its checkout.

- **The lists.** Before step 1, one list for each repo of the area, the working one too, written
  to a folder outside every checkout so that none gains an untracked file:
  `agentik spec statements --json --all --proof --repo DIR > FILE`. A list is its repo's store as
  it stood, so a repo's list is made again after each `accept` in it. With `--proof`, `STATUS.md`
  gives each statement the proof a run in its own repo gives; a list without it reads `not read`.
  Every list, `--statements FILE` once a repo, is given to each `status <key>` and each
  `allocation --check`: a repo with no list reads `unread: <repo>/<N.K>, no list of <repo> given`,
  and `status <key> --write` refuses.
- **Step 2** reads another repo's statements with `agentik spec statements --json --repo DIR`.
- **Step 3** drafts a record of another repo with
  `agentik spec propose --repo DIR --title T --area A --statement S`, and renumbers it with
  `agentik spec propose --renumber N --repo DIR`.
- **Step 5**: the check, every list given, prints `not in force: <repo>/<N.K>, not in <repo>'s
  list` for each statement of a draft, in whichever repo, until its accept.
- **Step 6**: in another repo, `agentik spec accept N --preview --repo DIR` and
  `agentik spec accept N --source S --repo DIR`. The allocation's line of an accept reads the
  store of its own repo alone and names no statement of another. A list made before its repo's
  accept still reads the new statements `not in force`; with each made again,
  `agentik spec allocation --check`, every list given, gives no finding of the key.
- **Step 7**: `agentik spec status <key> --write`, every list given, writes `STATUS.md`, whose row
  of each id names its statements in each repo.

## The four outcomes of an id

| outcome | when | command |
|---|---|---|
| statements in force | statements in force already do what the id asks | `agentik spec allocation <key> <id> --to <repo>/<N.K>` |
| new statements | new or reworded statements are needed | `agentik spec propose ... --statement S`, then `agentik spec allocation <key> <id> --to <repo>/<N.K>` |
| deferred | it cannot or should not be built now | `agentik spec allocation <key> <id> --defer <reason>` |
| sent back | it cannot be met, contradicts another id or a choice in force, or is unclear | `agentik spec raise <key> --kind K --against <id> --from conversion --reason R`, then `agentik spec allocation <key> <id> --proposal P<n>` |

The kind of a proposal sent back is `question` where the id is unclear or contradicts another,
`cannot-meet` where it cannot be built as worded, and `diverged` where the product does otherwise
by a choice in force ([The five kinds](spec-proposals.md#the-five-kinds)).

## Priority to keyword

A group's priority (`Priority: must`, `should` or `could`) gives the keyword of the statements
written for its ids. The tool checks only that a statement has one keyword; the conversion holds
this table.

| case | keyword | example |
|---|---|---|
| an id of a `must` group | `MUST` or `MUST NOT` | `kettle-app` MUST print a receipt when an order is paid. |
| an id of a `should` group | `SHOULD` or `SHOULD NOT` | `kettle-app` SHOULD show the number of each ready order on the screen. |
| an id of a `could` group | deferred with its reason; where the session's task schedules it, `SHOULD` or `SHOULD NOT` | `kettle-app` SHOULD add a stamp to the loyalty card of a paid order. |
| conduct a requirement permits and the code need not have | `MAY`, beside another statement of the id, never its only one | `kettle-app` MAY print a second receipt when the customer asks. |
| a statement that serves several ids | the keyword of the strongest priority among them | `kettle-app` MUST name the order's number on each receipt and screen. |
| a statement in force weaker than a new id's priority | reworded by the conversion's record, `(rewords A.B)`, never edited: the keyword of the new id's priority, `MUST` for a `must` id | `kettle-app` MUST show the number of each ready order on the screen. (rewords 1.1) |
| a statement in force stronger than a new id's priority | serves as it is | `kettle-app` MUST print a receipt when an order is paid. |
| a group whose priority changes | its ids are in the delta as `group changed`, and the table is applied again | `Priority: should` raised to `Priority: must` |

A rewording takes a statement out of force, so every id whose line named it reads `suspect`, in
this key and in any other: `accept` names them, and each gets its line written again whole, the
successor in the old statement's place and each other statement and choice kept, since a line
replaces the one before.

## What the session never does

- It never edits the live requirements file: the product side alone writes it.
- It never answers a product question itself: an unclear id is sent back as a proposal.
- It never writes a statement for a goal or a non-goal; they take no line.
- It never names a product id (`R1.1`, `Q1`) inside a statement or a spec record of a public
  repo: the allocation log holds the link.
- It never accepts an ADR draft: the owner does.

## A worked example

The fixture is made by `tests/convert_fixture.py` of this repo, run as
`/usr/bin/python3 tests/convert_fixture.py <folder>/kettle-app`: a git checkout on `main` that is
its own records holder. The key `orders` is taken in at revision 1 with four ids: R1.1 of a
`must` group, R2.1 of a `should` group, and R3.1 and R3.2 of a `could` group. Spec record 1 is
in force; its statement 1.1 prints a receipt when an order is paid, which is what R1.1 asks. The
repo's name in a statement's id is the folder's, `kettle-app`.

Step 1: no revision waits, and the four ids are owed.

```
$ agentik spec status --check
$ agentik spec status orders
<!-- agentik.spec-status/1: generated by agentik spec status --write; do not edit -->

# orders: The tea orders, revision 1

removed 0, held 0, question 0, diverged 0, owed 4, deferred 0, suspect 0, contradicted 0, specified 0, proven 0

## States

| id | state | reason |
|---|---|---|
| R1.1 | owed | owed since revision 1 |
| R2.1 | owed | owed since revision 1 |
| R3.1 | owed | owed since revision 1 |
| R3.2 | owed | owed since revision 1 |
```

Step 2: R1.1 goes to the statement in force; R3.1, of a `could` group, is deferred; R3.2 does not
say when an order is late, so it is sent back as a `question`.

```
$ agentik spec allocation orders R1.1 --to kettle-app/1.1
allocation: orders revision 1: R1.1 appended to requirements/orders/allocation.jsonl
$ agentik spec allocation orders R3.1 --defer "a loyalty card waits for the card reader the kiosk lacks"
allocation: orders revision 1: R3.1 appended to requirements/orders/allocation.jsonl
$ agentik spec raise orders --kind question --against R3.2 --from conversion --reason "R3.2 does not say when an order is late, nor how large the discount is."
raise: orders revision 1: P1 appended to requirements/orders/proposals.jsonl
$ agentik spec allocation orders R3.2 --proposal P1
allocation: orders revision 1: R3.2 appended to requirements/orders/allocation.jsonl
```

Step 3: R2.1, of a `should` group, needs a new statement, which takes `SHOULD`; its line names
the draft's statement 2.1. Step 4 meets no choice of mechanism.

```
$ agentik spec propose --title "Ready orders are shown" --area Orders --statement '`kettle-app` SHOULD show the number of each ready order on the screen.'
propose: wrote spec/proposed/0002-ready-orders-are-shown.md, draft spec record 2; its number is provisional until accept or reject logs it
$ agentik spec allocation orders R2.1 --to kettle-app/2.1
allocation: orders revision 1: R2.1 appended to requirements/orders/allocation.jsonl
```

Step 5: the one finding is the draft's own statement, which is not in force yet; the check exits 1.

```
$ agentik spec allocation --check orders
allocation: orders: R2.1: not in force: kettle-app/2.1, not in kettle-app's list
allocation: orders revision 1: 2 allocated, 0 by choices alone, 1 deferred, 1 to a proposal, 0 held, 0 owed
```

Step 6: the preview, then the acceptance; each prints its lines on stdout, then the allocation's
line on stderr. The record rewords nothing, so no id is made suspect, and the check with no key
gives no finding.

```
$ agentik spec accept 2 --preview
Accept: 1 spec record, 1 statement.
spec record 2 Ready orders are shown (Orders)
  2.1 `kettle-app` SHOULD show the number of each ready order on the screen.
--- SPEC.md
+++ SPEC.md (after)
@@ -9,3 +9,4 @@
 
 ### Orders
 - 1.1 `kettle-app` MUST print a receipt that names the order's number when an order is paid.
+- 2.1 `kettle-app` SHOULD show the number of each ready order on the screen.
accept: allocation: no id made suspect; 0 owed; agentik spec allocation --check
$ agentik spec accept 2 --source "the product side"
Recorded: spec record 2.
  2.1 added: `kettle-app` SHOULD show the number of each ready order on the screen.
accept: allocation: no id made suspect; 0 owed; agentik spec allocation --check
$ agentik spec allocation --check
allocation: orders revision 1: 2 allocated, 0 by choices alone, 1 deferred, 1 to a proposal, 0 held, 0 owed
```

Step 7: the status file is written, and the four ids read `specified`, `specified`, `deferred`
and `question`.

```
$ agentik spec status orders --write
status: wrote requirements/orders/STATUS.md
$ agentik spec status orders
<!-- agentik.spec-status/1: generated by agentik spec status --write; do not edit -->

# orders: The tea orders, revision 1

removed 0, held 0, question 1, diverged 0, owed 0, deferred 1, suspect 0, contradicted 0, specified 2, proven 0

## States

| id | state | reason |
|---|---|---|
| R1.1 | specified | kettle-app/1.1 (uncited) |
| R2.1 | specified | kettle-app/2.1 (uncited) |
| R3.1 | deferred | deferred: a loyalty card waits for the card reader the kiosk lacks |
| R3.2 | question | P1 (question) |

## Open proposals

| proposal | kind | ids | from | reason | proposed | stale |
|---|---|---|---|---|---|---|
| P1 | question | R3.2 | conversion | R3.2 does not say when an order is late, nor how large the discount is. |  |  |
```

The report: R1.1 and R2.1 converted, R3.1 deferred, R3.2 sent back as P1; no id passed over, and
no statement unallocated.
