# From the execution side back to the product side: `agentik spec raise`

A proposal is the one record the execution side writes back to the product side: a requirement
it cannot convert, cannot build as worded, or that the product no longer meets, behaviour no
requirement names, or a person's remark. It is raised against the ids of one requirements file
and stays open until the product side answers it in a new revision of that file.

`agentik spec raise` appends one record to the key's proposals log. The allocation line that
sends an id to the proposal is written by `agentik spec allocation <key> <id>... --proposal P<n>`
(see [spec-allocation.md](spec-allocation.md)), so each log has one writer.

## The log

`requirements/<key>/proposals.jsonl` sits in the records holder beside the intake log and the
allocation log. It is append-only. Each line is one JSON object by the intake log's byte rules:
keys sorted, no space, UTF-8 as itself, one newline at the end. Every line holds `format`
(`agentik.spec-proposal/1`), `key`, `id` (`P<n>`), `revision` (the last revision taken in when
it was written) and `date`.

A **record** raises a proposal. It adds:

| field | holds |
|---|---|
| `kind` | one of the five kinds below |
| `against` | the ids it names, sentences and qualities alone, in the order given; it may be empty for `uncovered` and `remark` |
| `from` | where it arose, one line: the conversion, a row, an ADR, a statement, a failed test, or a person |
| `reason` | one paragraph, in the product's terms, with the evidence, kept on one line |
| `proposed` | one requirement sentence the lint's sentence check passes, or null |

Records are numbered per key, `P1` first and each one above the record before it; a number is
never used twice.

A **close** ends a proposal. It adds `closed`, one of `taken`, `answered`, `declined` or
`removed`, and may add `as` (a sentence's id, with `taken`) or `text` (with `answered` and
`declined`). The intake writes each close, as [How a proposal closes](#how-a-proposal-closes)
says; no other verb writes one.

| answer line in the requirements file | close |
|---|---|
| `- P7: taken` | `closed` `taken` |
| `- P9: taken as R13.1` | `closed` `taken`, `as` `R13.1` |
| `- P7: answered: <text>` | `closed` `answered`, `text` |
| `- P7: declined: <reason>` | `closed` `declined`, `text` |
| (every id it names has a `## Removed` line) | `closed` `removed` |

### The five kinds

| kind | means | ids |
|---|---|---|
| `question` | the requirement is ambiguous, or contradicts another | one or more |
| `cannot-meet` | it cannot be built as worded; the reason says why | one or more |
| `diverged` | the product now does otherwise, by an accepted choice or a landed change | one or more |
| `uncovered` | behaviour exists that no requirement names; the proposed sentence describes it | none or more, and a proposed sentence |
| `remark` | a person's direction given in a session | none or more |

### Reading the log

A missing log is an empty one. The reader refuses the whole log, naming the path and the line,
when a line is:

- not UTF-8, blank, not JSON, a JSON object with a key twice, or the last line with no newline;
- of another `format` (`line <n> is of format ...`) or `key`, or with an unknown field;
- with an `id` not of the form `P<n>` (`P0`, `p1` and `P01` are not), a `revision` not a whole
  number from 1 or below the line before it (`line <n>'s revision <r> is below line <m>'s, <s>`),
  or no date of the form `YYYY-MM-DD`;
- both a record and a close (`line <n> holds both \`kind\` and \`closed\``), or neither;
- a record out of number (`line <n>'s record is P3, and the next record is P2`), with a field
  missing or a close's field, a kind not of the five, an `against` that is no list or names an id
  that is no sentence or quality or one id twice, an empty or broken `from` or `reason`
  (`line <n>'s \`reason\` is not one line of text`), or a `proposed` that is neither one line of
  text nor null;
- a close with a word not of the four, `as` with any word but `taken`
  (`line <n> has \`as\` with \`declined\``), `as` that is no sentence's id, `text` with `taken` or
  `removed`, a record's field, or of a proposal no record raised
  (`line <n> closes P4, which no record of the log raised`) or one already closed
  (`line <n> closes P1, closed at line <m>`).

The writers of both logs, the intake, and `allocation --check`, refuse a log the reader refuses
with exit 2.

## The verb

```
agentik spec raise <key> --kind K (--against <id>)... --from <text> --reason <text> [--proposed <sentence>] [--dry-run] [--json]
```

It finds the records holder from the working folder, takes the intake log's last revision and
the date (the variable `AGENTIK_SPEC_DATE` where it is set) and appends one record in one write,
as the allocation's writer does. Its id is one above the log's last record, `P1` in a new log.
Every refusal that needs no proposals log is made first, so a refused call makes nothing. The
write then opens the log to append (making it where it is absent), takes an exclusive `flock` on
the log itself, reads the log again under that lock, numbers the record from its last record and
appends and syncs it; the close of the log releases the lock. A second call at the same moment
waits for the lock and numbers itself after the first, so two calls never give one id, and the
wait is never a refusal. No lock file is made. A log the reader refuses under the lock is exit 2
with nothing written, and a log the call made a moment before is removed again when it refuses
or fails.
An id given twice counts once. `--reason` is collapsed to one line: each of its lines trimmed of
spaces, the empty ones dropped, the rest joined by one space. `--proposed` is stored as the
lint reads a sentence, each run of blanks made one space and the ends trimmed, so its digest is
the one the lint gives the same sentence in a requirements file; it is checked by the
lint's own reading of a requirement sentence, its five steps and its phrases; a finding the lint
refuses refuses the record, and a warning is printed on stderr and the record is written. A
proposed sentence names at most one id, since `taken` reads that id's text against it.

The plain output is one line:

```
raise: queue revision 1: P1 appended to requirements/queue/proposals.jsonl
```

with `would be appended` under `--dry-run`, which runs every check, takes no lock and writes
nothing: the id it names is the next one as the log stood, and a write by another call may take
it first. `--json`
prints one object, schema `agentik.spec.raise/1`: `schema`, `ok`, `tool`, `key`, `revision`,
`written` (false under `--dry-run`), `log` (the absolute path) and `record`, the record as an
object.

### What `raise` refuses

| exit | refused when |
|---|---|
| 2 | a bad argument: no key or a second word (`raise takes one key, and ... is a second word`), an unknown option, an option given twice, a value missing |
| 2 | `--kind` missing (`give --kind`) or not of the five (`--kind ... is none of question, cannot-meet, diverged, uncovered, remark`) |
| 2 | `--from` or `--reason` missing (`give --from <text>`, `give --reason <text>`) |
| 2 | an empty or control-character value: `--from takes one line, not empty, with no control character, no byte that is not UTF-8 and no line or paragraph separator`, `--reason takes text that collapses to one line, ...`, `--proposed takes a sentence of one line, ...`, `--against takes an id of one line, ...` |
| 2 | `--kind question names one or more ids: give --against <id>`, and so for `cannot-meet` and `diverged` |
| 2 | `--kind uncovered needs --proposed <sentence>, the behaviour it describes` |
| 2 | `--proposed names at most one id, and 2 are given with --against` |
| 2 | the places, as the allocation's writer has them: a date variable that is no date, a key that is no key or has no folder, no git checkout, a folder or log that leads out of `requirements/` through a link (the proposals log among them) |
| 2 | a log the reader refuses; `<key>: the proposals log's last line is at revision <n>, above the intake log's last revision, <m>; nothing written`; a log that `cannot append to the proposals log`, a link inside the folder whose target does not exist among them, which is left as it is |
| 1 | `raise: <key>: no revision of this key is taken in` |
| 1 | `raise: <key>: <id>: not in revision <n>, the last taken in` |
| 1 | `raise: <key>: <id>: not of the form of a sentence or a quality` (a goal, a non-goal, a group, a question) |
| 1 | `raise: <key>: the proposed sentence: <rule>: <the lint's message>`, for a sentence the lint refuses, such as one with no `shall` or two |

A warning of the lint is one line on stderr, `raise: <key>: warning: the proposed sentence:
<rule>: <message>`. A refusal of exit 1 prints one line a cause on stdout; with `--json`, the
object above with `written` false, `record` null and `refused` (each `id`, or null, with its
`reason`). A refusal of exit 2 prints one line on stderr; with `--json`, also the error object on
stdout. A refused run leaves every file as it was.

## A line to a proposal, and the check

`allocation <key> <id>... --proposal P<n>` takes the place of `--to`, `--choice` and `--defer`.
The proposal must be in the log, open, and name each id given; else each id is refused, exit 1,
and nothing is written: `P<n> is not in the proposals log`, `P<n> is closed (<word>)`,
`P<n> does not name it`.

`allocation --check` reads each checked key's proposals log. A line in force to an open
proposal accounts for its id. One finding is added, exit 1: `allocation: <key>: <id>: no
proposal: P<n>, not in the proposals log`, or `no proposal: P<n> does not name <id>`. Its `--json`
holds, for each key, `proposals`: each open proposal's `id`, `kind` and `against`.

## A worked example

The key is `queue`, from [examples/queue.md](examples/queue.md), with revision 1 taken in. Its
proposals log, [examples/queue/proposals.jsonl](examples/queue/proposals.jsonl), holds P1 to P3
from before it, so the lint finds P3, which the file's `## Answered` line names. The
conversion reads R12.2 two ways and raises a question with the reading it took; a maintainer's
remark in a session is raised with no id; R12.2 is sent to the question, and R12.1, which the
question does not name, is refused:

```
$ agentik spec raise queue --kind question --against R12.2 --from conversion --reason "R12.2 does not say whether the count includes the worktree in progress when the limit passes." --proposed "When the clean-up job passes its time limit, the queue shall stop it and report how many worktrees remain, the one in progress among them."
raise: queue revision 1: P4 appended to requirements/queue/proposals.jsonl
$ agentik spec raise queue --kind remark --from "a maintainer, in a session" --reason "The report says how long the clean-up job ran."
raise: queue revision 1: P5 appended to requirements/queue/proposals.jsonl
$ agentik spec allocation queue R12.2 --proposal P4
allocation: queue revision 1: R12.2 appended to requirements/queue/allocation.jsonl
$ agentik spec allocation queue R12.1 --proposal P4
allocation: queue: R12.1: P4 does not name it
$ agentik spec allocation queue R12.1 R12.3 --defer "waits for the disk survey"
allocation: queue revision 1: R12.1 R12.3 appended to requirements/queue/allocation.jsonl
$ agentik spec allocation --check queue
allocation: queue revision 1: 0 allocated, 0 by choices alone, 2 deferred, 1 to a proposal, 1 held, 0 owed
```

## How a proposal closes

The product side answers a proposal by a line of `## Answered` in a new revision of the file. The
lint, given this log with `--proposals`, refuses a line the log does not allow (see
[Every rule](requirements-1.md#every-rule)); the intake gives it this log. After its own log
line, the intake appends the closes, in the proposals' order, in one write:

- each open proposal that the `answered` of an intake line names takes the answer of the
  earliest such line above the record's revision, with that line's revision and date: `taken`
  writes `as` where the line names a sentence, or where the proposal names one id; `answered`
  and `declined` write `text`;
- else each open proposal with ids, every one of them removed by its own `## Removed` line or
  its group's, closes `removed` at the revision of the line that removed the last of them.

The closes are read from the intake log alone, so the intake line stays the write that counts.
A run that stopped between the two writes loses nothing: every later run of `intake` on the key
that is no `--dry-run`, one it then refuses included, first writes the closes the intake log
owes, so the same command run again writes them with no new revision, and so does the next
revision's intake. The append holds the log's exclusive `flock` and reads the log again under it,
as `raise` does, so a `raise` at the same moment loses no line and no close is written twice. A
close is never written below the log's last line: its revision is raised to that line's, which
only a log written before the intake wrote closes needs, and a close written late is recorded
at the log's last revision with the date of that revision's intake line.

A line dropped from the file before any intake saw it leaves its proposal open, to be answered
again. A line that stays in the file after its close passes the lint, since it gives the close's
answer, and closes nothing again. A proposal closed `removed` passes no line.

Each id a closed proposal names is `owed` until a line at the close's revision or a later one
sends it somewhere (see [spec-allocation.md](spec-allocation.md#the-due-revision)).

Revision 2 of the worked example's file replaces its line `- P3: taken as R12.3` under
`## Answered` with two lines, `- P4: answered: The count includes the worktree in progress.` and
`- P5: declined: The report keeps to the worktrees it removed.`; it is taken in on 2026-12-08.
R12.2 is then owed, since P4 named it, and a deferral at revision 2 accounts for it:

```
$ agentik spec intake requirements/queue.md
held: Q1
unchanged: G1 G2 N1 N2 R12.1 R12.2 R12.3
closed: P4 answered
closed: P5 declined
intake: queue revision 2 taken in (last 1): requirements/queue/2.md
$ agentik spec allocation --check queue
allocation: queue: R12.2: owed since revision 2: P4 closed answered
allocation: queue revision 2: 0 allocated, 0 by choices alone, 2 deferred, 0 to a proposal, 1 held, 1 owed
$ agentik spec allocation queue R12.2 --defer "waits for the disk survey"
allocation: queue revision 2: R12.2 appended to requirements/queue/allocation.jsonl
$ agentik spec allocation --check queue
allocation: queue revision 2: 0 allocated, 0 by choices alone, 3 deferred, 0 to a proposal, 1 held, 0 owed
```

The proposals log then ends with the two closes:

```
{"closed":"answered","date":"2026-12-08","format":"agentik.spec-proposal/1","id":"P4","key":"queue","revision":2,"text":"The count includes the worktree in progress."}
{"closed":"declined","date":"2026-12-08","format":"agentik.spec-proposal/1","id":"P5","key":"queue","revision":2,"text":"The report keeps to the worktrees it removed."}
```

A session puts a key's open proposals to a person on the product side, in one batch, and writes
each answer as a line of `## Answered` with the skill `merge` ([spec-merge.md](spec-merge.md)). The
states `question` and `diverged`, `stale` and the generated status page are `status`'s
([spec-status.md](spec-status.md)).
