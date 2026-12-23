---
name: convert
description: Convert one requirements key's newest delta to spec statements, deferrals and proposals; use after an intake, or when status reads an id owed.
allowed-tools: Bash(agentik spec statements *), Bash(agentik-spec statements *), Bash(agentik spec status *), Bash(agentik-spec status *), Bash(agentik spec intake *), Bash(agentik-spec intake *), Bash(agentik spec raise *), Bash(agentik-spec raise *), Bash(agentik spec allocation *), Bash(agentik-spec allocation *), Bash(agentik spec propose *), Bash(agentik-spec propose *), Bash(agentik spec accept *), Bash(agentik-spec accept *), Bash(agentik decisions propose *), Read, Grep, Glob
---

# Convert a requirements delta

You convert the newest delta of one requirements key: each id it owes goes to statements in
force, to new statements in a draft spec record, to a deferral, or back to the product side as a
proposal. Work in the git checkout that holds the spec store, on its main branch. The page
`docs/spec-convert.md` in the tool's repository states this procedure for a person, with a worked
example.

An area whose statements are in more than one code repo of one records holder is converted from
the checkout of one of them, each other one named with `--repo DIR`, its checkout. Before step 1,
and for a repo again after each `accept` in it, as a list is its store as it stood, write one
list a repo, the working one too, to a folder outside every checkout, so that none gains an
untracked file: `agentik spec statements --json --all --proof --repo DIR > FILE`. With `--proof`,
`STATUS.md` gives each statement the proof a run in its own repo gives; without it, `not read`.
Give every list, `--statements FILE` once a repo, to each `status <key>` and `allocation --check`:
a repo with no list is `unread: <repo>/<N.K>, no list of <repo> given`, and `--write` refuses.

The ids: `R1.1` is sentence 1 of requirement group `R1` of the requirements file, `Q1` a quality,
`G1` a goal and `N1` a non-goal; `?1` is an open question of the file; `P1` is a proposal of the
key's proposals log; `1.1` is statement 1 of spec record 1, written `<repo>/1.1` in a line, where
`<repo>` is the `repo` value that `agentik spec statements --json` prints.

## What you never do

- Never edit the live requirements file, `requirements/<key>.md`: the product side alone writes it.
- Never answer a product question yourself: an unclear id is sent back with `agentik spec raise`.
- Never write a statement for a goal or a non-goal: they take no line.
- Never name a product id inside a statement or a spec record of a public repo: the allocation
  log holds the link.
- Never accept an ADR draft: the owner does.

## The steps

1. **Read the delta.** Run `agentik spec status --check`. A line `spec: <key> revision <n> is
   ready and not taken in (last <m>); run: agentik spec intake requirements/<key>.md` means a
   revision waits: run that intake, which prints the delta, one line a class (`added`,
   `reworded`, `group changed`, `released`, `held`, ...). Then, or where nothing waits, run
   `agentik spec status <key>`: its `## States` table gives each id's state. The ids `owed` are
   yours to convert. An id `held` (an open question `?n` holds it) is passed over: list it in your
   report. The states are in `docs/spec-status.md`, "The states, in order".
2. **Decide each id owed**, in file order. Where no id is owed, go to step 5 and then to step 7,
   and run neither `propose` nor `accept`. Read the id's sentence and its group's `Priority:` line
   in the frozen copy `requirements/<key>/<n>.md`, where `<n>` is the revision that
   `status <key>` names in its heading, and the statements in force with
   `agentik spec statements --json`, and of each other repo of the area with
   `agentik spec statements --json --repo DIR`. Then one of four:
   - Statements in force already do it, with a keyword no weaker than the id's priority:
     `agentik spec allocation <key> <id> --to <repo>/<N.K>`, one `--to` a statement.
   - New or reworded statements are needed: note them for step 3.
   - It cannot or should not be built now, as an id of a `could` group not scheduled:
     `agentik spec allocation <key> <id> --defer "<one-line reason>"`. An id is scheduled where
     your own task names it, or its group, as one to build now; where the task names none, a
     `could` id is deferred. A deferral is for an id whose sentence is clear.
   - It cannot be met, contradicts another id or a choice in force, or is unclear, whatever its
     group's priority:
     `agentik spec raise <key> --kind question --against <id> --from conversion --reason "<why>"`
     (`cannot-meet` where it cannot be built as worded, `diverged` where a choice in force does
     otherwise; `docs/spec-proposals.md`, "The five kinds"). It prints
     `raise: <key> revision <n>: P<n> appended to ...`; then
     `agentik spec allocation <key> <id> --proposal P<n>`.
   Each write prints `allocation: <key> revision <n>: <id> appended to ...`. An exit 1 prints
   `allocation: <key>: <id>: <reason>` and writes nothing: read the reason, mend the call
   (`docs/spec-allocation.md`, "What the writer refuses").
3. **Draft the new statements**, one spec record by area, an area the statements in force already
   use (`statements --json` gives each statement's `area`) or a new one for a new subject:
   `agentik spec propose --title "<title>" --area <area> --statement "<sentence>"`, one
   `--statement` each. Each sentence has one keyword, a code span naming what it is about, and no
   product id. The keyword comes from the table in `docs/spec-convert.md`, "Priority to keyword":
   - `must` group: `MUST` or `MUST NOT`; `should` group: `SHOULD` or `SHOULD NOT`; a scheduled
     `could` id: `SHOULD` or `SHOULD NOT`.
   - `MAY` only beside another statement of the id, never as its only one.
   - A statement that serves several ids takes the strongest priority's keyword among them.
   - A statement in force weaker than the id's priority is reworded, never edited: end the new
     sentence with `(rewords A.B)`. One stronger serves as it is.
   It prints `propose: wrote spec/proposed/NNNN-<slug>.md, draft spec record N; its number is
   provisional until accept or reject logs it`; an exit 1 names each sentence refused and writes
   nothing: mend it and run again. Then write each id's line with the draft's ids:
   `agentik spec allocation <key> <id> --to <repo>/<N.K>`. These lines read `suspect` in `status`
   until `accept`. Where `accept` refuses with `spec record N: one number names ...`, a merge
   brought in a record of the draft's number: run `agentik spec propose --renumber N`, then
   write the draft's lines again with its new number. A record of another repo of the area takes
   `--repo DIR`: `agentik spec propose --repo DIR --title "<title>" --area <area> --statement
   "<sentence>"`, and `agentik spec propose --renumber N --repo DIR`.
4. **A choice of mechanism.** A real one, costly to undo, met on the way is drafted as an ADR
   with `agentik decisions propose` (its `--help` gives the form); then stop, leave the lines of
   step 3 as they are, and say so in your report with the draft for the owner. A reversible one
   you decide, and say in the record's statements.
5. **Check.** Run `agentik spec allocation --check <key>`, every list given. Each finding is one
   line (`docs/spec-allocation.md`, "The check"); clear each one by step 2 or 3, but
   `allocation: <key>: <id>: not in force: <repo>/<N.K>, not in <repo>'s list` for a statement of
   your draft, in whichever repo, which accept clears. The check exits 1 while that finding
   stands; that exit is expected at this step alone. The last line counts the ids:
   `allocation: <key> revision <n>: <a> allocated, ..., <o> owed`.
6. **Accept.** Run `agentik spec accept N --preview`: it prints the batch and the diff of
   `SPEC.md`, writes nothing, and ends on stderr with `accept: allocation: ...`. The session that
   coordinates the repository's build, or a maintainer, accepts, never the repository's owner: a
   conversion session that is not that session stops after `accept --preview` and reports the
   draft. That session runs `agentik spec accept N --source "<on whose word, from which record>"`:
   `--source` is written into the record, so it names no product id, as
   `--source "the kiosk's build session, from its task list for the receipts"`. Its stderr line
   (`docs/spec-store.md`, "The allocation's line") is one of:
   - `no id made suspect; <n> owed`: nothing more.
   - `suspect by this batch: <key> <id> ..., <key> <id>; <n> owed`: your record took a statement
     out of force. For each id named, in every key named, read its line in force, `line` in
     `agentik spec status <key> --json`, and write it again whole, as a line replaces the one
     before: the successor, whose `(rewords A.B)` names the old statement, in its place, and each
     other statement and choice, one `--to` or `--choice` each:
     `agentik spec allocation <key> <id> --to <repo>/<N.K>`.
   - `not checked: <why>`: run the check of the next step and read its exit 2.
   Where `accept --except` left a statement in a new draft, write its ids' lines again when that
   draft is accepted. In another repo of the area: `agentik spec accept N --preview --repo DIR`
   and `agentik spec accept N --source "<...>" --repo DIR`; each accept's line reads the store of
   its repo alone and names no statement of another. Then run `agentik spec allocation --check`
   with no key, every list given and each made after its repo's accept, as one made before reads
   its statements `not in force`: it must give no finding of this key, nor one your record caused.
7. **Report.** Run `agentik spec status <key> --write`, every list given; it prints
   `status: wrote requirements/<key>/STATUS.md` or `... is current`. Report: the ids converted,
   deferred and sent back (each `P<n>`), the ids passed over, each ADR draft, the statements the
   check lists as `unallocated:`, and as `no row:` where the session gave it `--rows FILE`.
