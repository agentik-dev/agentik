# From a requirement to its statements: `agentik spec allocation`

A requirements file ([requirements-1.md](requirements-1.md)) says what the product side wants;
a spec store ([spec-store.md](spec-store.md)) holds the behaviour statements that serve it. The
allocation log is the one place the link between the two is stored: a line sends one product id,
at one revision taken in, to statements and choices, to a deferral with its reason, or to a
proposal. A statement's text and id never change when the requirement it serves is revised, or
when it comes to serve another one: a new line says so. The procedure by which a session
writes a key's lines is [spec-convert.md](spec-convert.md).

## The log

The log of key `<key>` is `requirements/<key>/allocation.jsonl` in the records holder, beside
the intake log ([The folder](requirements-1.md#the-folder)). It is append-only, the oldest line
first; the caller commits what the writer appends.

```
requirements/
  loans.md                 the live file
  loans/1.md               the frozen copy of revision 1
  loans/intake.jsonl       the intake log, one line a revision taken in
  loans/allocation.jsonl   the allocation log, one line an id sent somewhere
```

## The line

A line is one JSON object written by the intake log's byte rules
([The log line](requirements-1.md#the-log-line)): its keys in sorted order, no space after a
`,` or a `:`, every character outside ASCII written as itself in UTF-8, then one newline.

| field | value |
|---|---|
| `format` | `agentik.spec-allocation/1` |
| `key` | the file's key |
| `id` | a sentence `R<n>.<k>` or a quality `Q<n>`; a goal, a non-goal and a group take no line |
| `revision` | the revision taken in that the line answers, a whole number from 1 to 999999999 |
| `date` | the day the line was written, `YYYY-MM-DD` |

and one target:

| target | value |
|---|---|
| `statements` | a list of `<repo>/<N.K>`, a statement's id as the store reads it after the `repo` value of that repo's `agentik spec statements --json` |
| `choices` | a list of `<repo>/<N>`, a choice in force by its number; beside `statements` or in its place |
| `deferred` | the reason, one line of visible text, not empty: no control character (Unicode category `Cc`: a tab, ESC, NEL and the other C0 and C1 controls), no U+2028 and no U+2029; a space, a no-break space and a letter outside ASCII are written as themselves |
| `proposal` | `P<n>`, a proposal of the return path |

Each list holds one value or more, in the order given, no value twice. `statements` and
`choices` may stand together; `deferred` and `proposal` each stand alone.

```
{"date":"2026-12-01","format":"agentik.spec-allocation/1","id":"R1.1","key":"loans","revision":1,"statements":["counter/3.1","shelf/2.4"]}
{"date":"2026-12-01","deferred":"waits for the kiosk's screen","format":"agentik.spec-allocation/1","id":"Q1","key":"loans","revision":1}
```

The newest line of an id is the one that holds; an earlier one is history.

### Reading the log

A missing log is an empty one. A log is zero bytes, or lines each ended by one newline. A line
is split on the newline alone. The reader refuses the whole log, naming the first line it
cannot take, where:

- the bytes are not UTF-8, a line is blank, or the last line has no newline;
- a line is not JSON, names a field twice, or is no object of format
  `agentik.spec-allocation/1`;
- a line has a field the table does not name, another `key`, an `id` that is no sentence or
  quality, or a date not of the form `YYYY-MM-DD`;
- its `revision` is no whole number from 1 to 999999999 (`"1"`, `1.0` and `true` are none) or
  falls below the line before it;
- it has no target, `deferred` or `proposal` beside another target, an empty list, a value
  twice in one list, a value not of its list's form, a `deferred` that is not one line of visible text,
  or a `proposal` not of the form `P<n>` (`P0` and `P01` are not).

A command that reads a log the reader refuses exits 2.

## The writer

```
agentik spec allocation <key> <id>... (--to <repo>/<N.K>)... (--choice <repo>/<N>)... [--dry-run] [--json]
agentik spec allocation <key> <id>... --defer <reason> [--dry-run] [--json]
agentik spec allocation <key> <id>... --proposal P<n> [--dry-run] [--json]
```

It finds the records holder from the working folder, as `status --check` does, reads the intake
log of `<key>` and its allocation log, and appends one line for each id, in the order given:
the statements of each `--to` and the choices of each `--choice` in the order given, the
reason of `--defer`, or the proposal of `--proposal`, a record of the key's proposals log that
`agentik spec raise` wrote (see [spec-proposals.md](spec-proposals.md)). Every line takes the revision of the intake log's last line and the date as
the intake reads it (the variable `AGENTIK_SPEC_DATE` where it is set, else the local date). So
the writer writes at the newest revision alone, and a log's revisions never fall. An option's
value is the next word, or the part after `=` in `--to=VALUE`; a next word that starts with
`--` is refused.

The lines are appended in one write, or none: a write cut short is undone, and a log whose last
line has no newline is never appended to. An id given twice counts once. An id whose newest line
has the same revision and the same target, its lists in the same order, is left out, and one line
says so; a run that leaves every id out writes nothing and exits 0. The same id sent to another
target at the same revision is written, and that newer line holds. The writer checks no
statement against a store: `allocation --check` does. It commits nothing.

The plain output is the line of the ids left out, where there are any, then one closing line:

```
allocation: loans: left out, its newest line already says this at revision 1: R1.1
allocation: loans revision 1: R1.2 R1.3 appended to requirements/loans/allocation.jsonl
```

with `would be appended` under `--dry-run`, which runs every check and writes nothing, and
`nothing to write` where no line is left. The path is relative to the working folder where it
lies under it. `--json` prints one object, schema `agentik.spec.allocation-write/1`: `schema`,
`ok`, `tool`, `key`, `revision`, `written` (false under `--dry-run` and where no line is left),
`log` (the absolute path), `lines` (each line written, or that would be, as an object) and
`same` (the ids left out).

### What the writer refuses

The usage and the places come first; then each id is read, and where any is refused, nothing is
written.

| exit | refused when |
|---|---|
| 2 | a bad argument: no key or no id, an unknown option, no target, `--defer` beside `--to` or `--choice`, a value of `--to` or `--choice` not of the line's form or given twice, a reason that is not one line of visible text (a byte that is not UTF-8 is none), `--proposal` beside another target (`--proposal takes the place of --to, --choice and --defer, never beside them`) or not of the form `P<n>` |
| 2 | the date variable is set and is no date of the form `YYYY-MM-DD` |
| 2 | the key is not of lower-case letters, digits and `-`, a letter first |
| 2 | the working folder is in no git checkout, or the checkout's records setting is set and does not resolve |
| 2 | the key has no folder `requirements/<key>/` |
| 2 | that folder, the intake log or the allocation log leads out of `requirements/` through a link |
| 2 | the intake log or the allocation log cannot be read, or cannot be written; under `--proposal`, a proposals log the reader refuses |
| 2 | the allocation log's last line is at a revision above the intake log's last revision, so a line written now would fall below it: the line names the key and both revisions |
| 2 | the intake log holds no revision and the allocation log holds a line: `<key>: line <n> of the allocation log is at revision <r>, and the intake log holds no revision; nothing written` |
| 1 | no revision of the key is taken in |
| 1 | an id is a goal, a non-goal or a group |
| 1 | an id was removed, itself or by its group, at a revision taken in |
| 1 | an id is not among the ids of the last revision taken in |
| 1 | an open question of the last revision names the id, itself or by its group |
| 1 | under `--proposal`: `P<n> is not in the proposals log`, `P<n> is closed (<word>)`, or `P<n> does not name it` |

A refusal of exit 1 prints one line for each refused id, `allocation: <key>: <id>: <reason>`;
with `--json`, the object above with `written` false, `lines` and `same` empty, and `refused`
(each `id` with its `reason`). A refusal of exit 2 prints one line on stderr; with `--json`,
also the error object on stdout, as the intake's. A refused run leaves every file as it was.

## The due revision

Each sentence and each quality of the last revision taken in has a due revision: the newest
revision at which the intake's delta classed it `added`, `reworded`, `group changed` or
`released`. The delta is the intake's own ([The delta](requirements-1.md#the-delta)), worked
again over the intake log one line after another, so an id added at revision 1 and unchanged
since is due at 1, and one reworded at 3 is due at 3. A question that holds an id and is
answered later releases it: it is due again at the revision that answered the question.

An id is accounted for when a line for it has its due revision or a later one; the newest such
line is its line in force. A line below the due revision is history, and so is a line for an id
the file no longer holds, removed by its own line under `## Removed` or by its group's. A goal
and a non-goal take no line. An id that an open question of the last revision names, itself or
by its group, is held, whatever its lines say.

So a requirement that changes is owed until a line at the new revision sends it somewhere. Where
the statements still serve it, that line names the same statements, and nothing else is written.

A closed proposal owes its ids too. The due revision of an id is not below the revision of any
close of a proposal whose `against` holds it, but a close `removed`, which owes nothing: so the
id is owed until a line at the close's revision or a later one accounts for it, whatever its line
in force named, statements, a deferral or the proposal. A line that names a closed proposal
accounts for nothing, at any revision: where the newest line for an id names one, of any close
word, the id is owed, and an older line never comes back in its place. After `declined` on a `diverged` proposal, the line names
the statements the code comes back to; after an answer to a `question`, the line is written with
the answer in hand. The close is the intake's (see
[spec-proposals.md](spec-proposals.md#how-a-proposal-closes)).

## The check

```
agentik spec allocation --check [<key>] [--statements FILE]... [--json]
agentik spec allocation --check [<key>] [--statements FILE]... --rows FILE [--json]
```

The check reads and never writes. It finds the records holder from the working folder, as the
writer does, and checks `<key>`, or with no key each key of the holder that has an intake log,
in name order; with no `requirements/` folder it prints nothing and exits 0. Each `FILE` holds
one object of `agentik spec statements --json` (schema `agentik.spec.statements/1`), run in the
repo whose statements it lists, with or without `--all`; `-` is standard input, read once. With
no `--statements`, the working checkout's own spec store is read, where it has one. A statement
in a line is `<repo>/<N.K>`, and `<repo>` is the `repo` value of that object.

Each id that is not held has one of three findings, each one line on stdout that names the key
and the id; any finding is exit 1:

| finding | when |
|---|---|
| `allocation: <key>: <id>: owed since revision <n>` | no line accounts for the id; where a close set its due revision, the line ends `: P<n> closed <word>`, and where none did but its newest line names a closed proposal, `: its line names P<n>, closed <word>` |
| `allocation: <key>: <id>: not in force: <repo>/<N.K>, <what took its place>` | its line in force names a statement its repo's list lacks; under `--all` the list's `removed` says what took its place (`reworded as`, `replaced by`, `retired by spec record <n>`, or for a statement closed unbuilt `closed unbuilt by spec record <n>`), else the line says `not in <repo>'s list` |
| `allocation: <key>: <id>: unread: <repo>/<N.K>, no list of <repo> given` | its line in force names a statement of a repo with no list |
| `allocation: <key>: <id>: no proposal: P<n>, not in the proposals log` | its line in force names a proposal the key's proposals log lacks; `no proposal: P<n> does not name <id>` where the proposal does not name the id |

A line in force to a deferral, or to a proposal in the log that names its id, accounts for its
id. A line of choices alone
accounts for its id and is counted apart; a choice is not checked, since no list of the choices
in force is read yet.

The check then lists, whatever its exit, each spec record of the lists given with statements
that no line in force of any key of the holder names, one line a record, by repo and number.
With a key given the findings and the closing line are that key's alone, and this list still
reads the lines in force of every key of the holder that has an intake log:

```
unallocated: <repo>/<N>: <repo>/<N.K> ...
```

and ends with one line a key, its last revision and how many ids are in each state:

```
allocation: <key> revision <n>: <a> allocated, <c> by choices alone, <d> deferred, <p> to a proposal, <h> held, <o> owed
```

With `--rows FILE` the check also lists each statement in force that a line in force of a
checked key names, that its repo's list holds, and that no build row names: one line a
statement, each once, after the `unallocated:` lines and before the closing lines, in their
order (repo, record, statement):

```
no row: <repo>/<N.K>
```

`FILE` holds one object of schema `agentik.rows/1`, the JSON in which the tool that holds the
build rows prints them, by `agentik decisions rows --json --closed`; `-` is standard input, read
once, so it is never given to `--rows` and to a `--statements` both. The check reads `rows`, a
list of objects, each with its `statements`, a list of `<repo>/<N.K>` strings, and, where the
object has it, `closed`, the rows done, a list of objects of the same rule; it reads no other
key. A statement any row of either list names, whatever the row's state, is not listed; a row's
statement that no list holds, or that is not in force, says nothing. Where the file has no
`closed` key and a statement is listed, one line goes before the `no row:` lines, since a
statement built by a row since closed then lists too:

```
no row: closed rows not read, the file has no closed list
```

In the checkout that holds the build rows, the check reads them from a pipe:

```
agentik decisions rows --json --closed | agentik spec allocation --check --rows -
```

That command reads the folder of row folders of the checkout it runs in, or the one its
`--root DIR` names, so a session in another checkout gives the check a file that command wrote.
Where the command finds no such folder, its object has `ok` false, and the check refuses it at
exit 2: `allocation: standard input is no agentik.rows/1 object`.

A statement the check reads `not in force` or `unread` is not listed: its finding names it. The
listing is never a finding, so the exit is the exit without `--rows`: a row is cut after the
conversion's accept. With no `--rows` none of this is printed. The writer's forms do not take the
option (``no option `--rows` here``).

`--json` prints one object, schema `agentik.spec.allocation/1`: `schema`, `ok`, `tool`, `keys`
(each `key` with its `revision`, its `counts` by state, and its `ids` in file order, each with
`id`, `due`, `state` (`allocated`, `choices`, `deferred`, `proposal`, `held` or `owed`), `line`,
the line in force as an object or null, `held`, the questions that hold it, and `closed`, the
close that set its due revision as `proposal` and `closed`, or null), `lists` (the
repos read), `findings` (each `key`, `id`, `finding`, `statement` and `said`, the plain line's
words), `unallocated` (each `repo`, `record` and `statements`), and in each key, `proposals`:
each open proposal of its log with its `id`, `kind` and `against`. With `--rows`, the object also has
`no_row`, the statements listed `no row:` in their order, `[]` where none, and `closed_rows`,
`true` where the file has its `closed` key and `false` where not; with no `--rows` it has
neither key.

| exit | when |
|---|---|
| 0 | no finding |
| 1 | a finding: an id owed, a statement not in force, a statement unread, or no proposal |
| 2 | a bad argument, a second key, `-` twice, or two lists of one repo; a key that is no key, has no folder or no intake log; no git checkout; a log the reader refuses, of any key of the holder, with a key given or none: a line whose revision falls below the line before it, or a line of the allocation log at a revision above the intake log's last revision (`<key>: line <n> of the allocation log is at revision <r>, above the intake log's last revision, <m>`; where the intake log holds no revision, `..., and the intake log holds no revision`), a line the writer never writes and that would otherwise stand as the line in force for each later change of its id; or a proposals log of a checked key the reader refuses; a list that cannot be read, is not JSON, or is no `agentik.spec.statements/1` object: one whose `ok` is not `true`, or with a `removed` entry whose `by` is no object of a whole `record`, a `kind` (`rewords`, `replaces`, `retires` or `unbuilt`) and a `statement` that is a string or null, each key present, is none; `--rows` given twice (`--rows is given twice`), with no value (`--rows needs a value`), or `-` beside `--statements -` (`--rows - and --statements - read standard input once, and it is given to both`); a rows file that cannot be read (`<FILE>: cannot read the rows file (<why>)`), is not JSON (`<FILE> is not JSON`), or is no `agentik.rows/1` object whose `ok` is `true` (`<FILE> is no agentik.rows/1 object`); `rows` or `closed` no list (``<FILE>: `rows` is no list``), a row no object (``<FILE>: row <n> of `rows` is no object``), a row with no `statements` key, refused and never read as a row that names none (``<FILE>: row `<row>` of `rows` has no `statements` key``), a `statements` no list (``...: `statements` is no list``) or with a value no `<repo>/<N.K>` string (``...: `<value>` is not of the form <repo>/<N.K>``); a row is named by its `row` value, else by its place |

Exit 2 prints one line on stderr; with `--json`, also the error object on stdout.

`accept` runs this check too, after its write, over each key of the holder and its own spec
store as the batch leaves it, and prints one line of it on stderr: the ids the batch makes
`suspect` and the count of ids owed, or `not checked` where a log cannot be read. It refuses
nothing; this check, run by the holder's `make check`, which gives it `--rows` by the pipe above
where its checkout holds the rows, stays the one that refuses
([spec-store.md](spec-store.md#the-allocations-line)).

## A worked example of three revisions

The key is `queue`, from [examples/queue.md](examples/queue.md); its statements are in a made-up
repo, `queue-runner`, whose list `runner.json` is `agentik spec statements --json --all` run
there. At first it holds 4.1, 4.2 and 4.3 of spec record 4 and 5.1 of spec record 5.

Revision 1 is the example file as it stands; its open question holds Q1:

```
$ agentik spec allocation queue R12.1 R12.2 --to queue-runner/4.1
allocation: queue revision 1: R12.1 R12.2 appended to requirements/queue/allocation.jsonl
$ agentik spec allocation queue R12.3 --to queue-runner/4.2 --to queue-runner/4.3
allocation: queue revision 1: R12.3 appended to requirements/queue/allocation.jsonl
$ agentik spec allocation --check queue --statements runner.json
unallocated: queue-runner/5: queue-runner/5.1
allocation: queue revision 1: 3 allocated, 0 by choices alone, 0 deferred, 0 to a proposal, 1 held, 0 owed
```

Revision 2 rewords R12.1, adds R12.4, answers the question on Q1 and drops the answer line of
P3, a proposal of [the example's log](examples/queue/proposals.jsonl) that stays open. R12.1,
R12.4 and Q1 are owed; R12.1's line goes on naming the same statement, and Q1 is deferred:

```
$ agentik spec allocation --check queue --statements runner.json
allocation: queue: R12.1: owed since revision 2
allocation: queue: R12.4: owed since revision 2
allocation: queue: Q1: owed since revision 2
unallocated: queue-runner/5: queue-runner/5.1
allocation: queue revision 2: 2 allocated, 0 by choices alone, 0 deferred, 0 to a proposal, 0 held, 3 owed
$ agentik spec allocation queue R12.1 --to queue-runner/4.1
allocation: queue revision 2: R12.1 appended to requirements/queue/allocation.jsonl
$ agentik spec allocation queue R12.4 --to queue-runner/5.1
allocation: queue revision 2: R12.4 appended to requirements/queue/allocation.jsonl
$ agentik spec allocation queue Q1 --defer "measured once the queue's log keeps a week"
allocation: queue revision 2: Q1 appended to requirements/queue/allocation.jsonl
$ agentik spec allocation --check queue --statements runner.json
allocation: queue revision 2: 4 allocated, 0 by choices alone, 1 deferred, 0 to a proposal, 0 held, 0 owed
```

Revision 3 changes the numbers of R12's example, which changes R12's digest, so each of its
sentences is owed again (`group changed`); the lines of revision 2 are history, and the list's
statements are named by no line in force. Q1, unchanged, is still accounted for by its deferral.
Meanwhile `queue-runner` accepted spec record 6, which rewords 4.2 as 6.1, and `runner.json` is
made again. The lines at revision 3 name the same statements as before, and the check finds the
one that left its list; a new line names its successor:

```
$ agentik spec allocation --check queue --statements runner.json
allocation: queue: R12.1: owed since revision 3
allocation: queue: R12.2: owed since revision 3
allocation: queue: R12.3: owed since revision 3
allocation: queue: R12.4: owed since revision 3
unallocated: queue-runner/4: queue-runner/4.1 queue-runner/4.3
unallocated: queue-runner/5: queue-runner/5.1
unallocated: queue-runner/6: queue-runner/6.1
allocation: queue revision 3: 0 allocated, 0 by choices alone, 1 deferred, 0 to a proposal, 0 held, 4 owed
$ agentik spec allocation queue R12.1 R12.2 --to queue-runner/4.1
allocation: queue revision 3: R12.1 R12.2 appended to requirements/queue/allocation.jsonl
$ agentik spec allocation queue R12.3 --to queue-runner/4.2 --to queue-runner/4.3
allocation: queue revision 3: R12.3 appended to requirements/queue/allocation.jsonl
$ agentik spec allocation queue R12.4 --to queue-runner/5.1
allocation: queue revision 3: R12.4 appended to requirements/queue/allocation.jsonl
$ agentik spec allocation --check queue --statements runner.json
allocation: queue: R12.3: not in force: queue-runner/4.2, reworded as queue-runner/6.1
unallocated: queue-runner/6: queue-runner/6.1
allocation: queue revision 3: 4 allocated, 0 by choices alone, 1 deferred, 0 to a proposal, 0 held, 0 owed
$ agentik spec allocation queue R12.3 --to queue-runner/6.1 --to queue-runner/4.3
allocation: queue revision 3: R12.3 appended to requirements/queue/allocation.jsonl
$ agentik spec allocation --check queue --statements runner.json
allocation: queue revision 3: 4 allocated, 0 by choices alone, 1 deferred, 0 to a proposal, 0 held, 0 owed
```

The second, the fourth and the fifth check exit 1, each for its findings; the others exit 0.

## Not built yet

- A check of the choices a line names.
