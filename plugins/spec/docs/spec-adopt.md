# Taking a ledger's statements over: `agentik spec adopt`

A repository whose ADR ledger holds behaviour statements moves them into a spec store
([spec-store.md](spec-store.md)) once. Neither tool opens the other's files: the ledger tool
writes one JSON file, and this tool reads that file alone.

## The three steps of a move

| step | tool | what it does |
|---|---|---|
| 1 | the ledger tool | an export already written, one JSON file of schema `agentik.decisions.statements-export/1`: `tags`, `next`, `adrs`, `log`, `milestones`, `in_force`, `removed`; a ledger already moved needs none, and a new statement is written with `agentik spec propose` |
| 2 | this tool | `agentik spec adopt FILE` makes the spec store from it |
| 3 | the ledger tool | `release` takes the statements out of the ledger, which then holds its choices alone |

Between steps 2 and 3 both tools hold the statements. This tool reads its own store alone, so
`trace`, `milestone` and `statements` answer from the store; the ledger's copy changes nothing
here.

## The verb

`agentik spec adopt FILE [--preview] [--repo DIR]`. It runs only where no store exists (no
`SPEC.md` and no `spec/`), so a second `adopt` is refused and two ledgers never merge. It writes
in the main working tree on the branch `main`, under the store's lock, through the
whole-or-none writer; `--preview` prints the summary and each file it would write, takes no lock,
runs in any checkout and writes nothing. Exit 1 is a difference found by the check below; exit 2
is every other refusal; each leaves the checkout as it was.

FILE is read whole before anything is made: at most 8 MB, UTF-8, one JSON object, no key given
twice, every number of at most 9 digits, and every key of the schema present with its type. An
ADR number given twice, a title, area, source or statement text that holds a line break or a
control character, a statement id that is not `N.K` of its own ADR, a log line of an ADR that
`adrs` lacks, and an ADR with statements and no log line are each refused with the ADR's
number. A log line's `source` is read as an ADR's: one that is no string or null, or that holds
a line break or a control character, is refused with the log line's position.

## What it writes

- **The records.** One spec record for each ADR that is not rejected and that has a statement or
  a retirement, or that a log line adds or retires a statement of, in prose or not, under the
  ADR's number: `spec/NNNN-<slug>.md`, the slug as `propose`
  makes it. Its front matter holds `spec`, `title`, `status` (`accepted`, `superseded` or
  `imported`, as the ledger's fold reads it), `area`, `date`, `source` (the ADR's; where it has
  none, that of its last log line; else `adopted`), `adr: N` and `proof` where the ADR has one.
  `## Statements` holds each statement with its `(rewords ...)` or `(replaces ...)` tail, then
  each `- retires A.B`, with `(unbuilt)` where it was never built; an imported ADR's whole
  statement is written `- N.0 text`. `## Coverage` holds the ADR's coverage text where it has one.
  A rejected ADR, an ADR in prose unless a log line adds or retires a statement of it, and one
  with no statement get no record; the output names them. An ADR converted to no statement,
  which the ledger tool exports in prose and whose log lines add and retire its `N.0`, gets a
  record that holds its coverage alone.
- **The log.** The export's log is replayed in order. An `accept`, `import` or `convert` line of
  an ADR that got a record becomes one `adopt` line; a `reject` line, the import's `migrate`
  line and a line of an ADR with no record become none. A milestone's open and accept lines are
  written with their own keys, but an accept line's `log`, which becomes the number of spec log
  lines written for the export's lines 1 to that `log`.
- **`SPEC.md`**, with `format: spec/1`, `first-number`, the export's `next`, and the five tag
  names under their keys (`tag-adr`, `tag-reverses`, `tag-milestone`, `tag-pending`,
  `tag-manual`), so a feature file's `@adr-9.1` still cites statement 9.1 (ADR 4), and the line
  `spec/log.jsonl merge=union` in `.gitattributes`, only where no tracked rule already merges
  `spec/log.jsonl` by union; where one does, `--preview` lists no `.gitattributes` and none is
  written. As for `propose`, a first store is not made at the top from inside a registered
  component without `--repo`.

An export with no statement makes a store with no record: `SPEC.md` with those keys, an empty
log and, as above, the `.gitattributes` line. A repo whose ledger is all prose needs no export:
its first `propose` makes the store, as in a checkout with no ledger ([spec-store.md](spec-store.md)).

## The `adopt` line

```json
{"event":"adopt","spec":2,"date":"2026-01-02","digest":"sha256:...","adds":["2.0"],"retires":[],"source":"adopted","as":"import"}
```

`date`, `adds` and `retires` are the ledger line's; `source` is the line's where it has one,
else the record's; `digest` is the record file's, as `adopt` writes it; `as` is the ledger
event. The fold reads the line as that event: `accept` as an accept line; `import` adds the
record's `N.0`, and the record reads `imported` while `N.0` is in force; `convert`, after an
import line that adds `N.0` alone, takes the digest over and removes `N.0` as reworded into
every statement the record adds. A converted record thus has two lines, each with the digest of
the one file `adopt` writes. `log --milestone`, `milestone` and `trace --milestone` read a
milestone accepted before the convert line against `N.0`, rebuilt from the coverage rows.
`render --check` names a second `adopt` line of one record that is no conversion and an `as`
outside the three.

## The check of the move

Before any write, `adopt` folds the records and the lines it would write and compares the result
with the export: the statements in force are `in_force`'s, id for id, text byte for byte, each
with its record and area; the removed ones are `removed`'s, each with its `how`, `by` and
`into`; each record's status is the export's; each milestone's lines stand where the replay puts
them; and the store's lint has nothing to say. Each difference is one line, and the run exits 1
with nothing written.

## Numbers

`first-number` is the lowest number `propose` and `propose --renumber` give: they give the larger
of it and 1 past the highest number a file or a log line holds. A store made by `propose` has
no such key and starts at 1. A `first-number` that is no number from 1 is a lint problem, and
`propose` refuses it, exit 2.

## A worked example

The fixture `tests/fixtures/export-one-milestone.json` holds one ADR with five statements, its
accept line on the export log's line 1, and milestone 0 opened and accepted on lines 2 and 3;
the accept line's `log` is 2, so it covers lines 1 and 2.

```console
$ agentik spec adopt export-one-milestone.json
Adopted: 1 spec records, 5 statements in force, 0 removed, 1 milestones; the next number is 2.
No spec record: none.
adopt: SPEC.md, spec/log.jsonl, spec/[0-9]*.md now on the edit-gates list .claude/edit-gates
$ agentik spec log --milestone 0
2026-02-02 milestone-open 0 widget 0.1 as built
2026-02-03 milestone-accept 0 the maintainer; log 2
in force at its acceptance:
1.1   proven
1.2   proven
1.3   proven
1.4   proven
1.5   proven
```

The store holds `spec/0001-the-command-line.md`, three log lines (one `adopt` line and the
milestone's two) and `SPEC.md`, whose next draft is spec record 2.
