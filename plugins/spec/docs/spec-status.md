# Where each requirement stands: `agentik spec status`

A requirements file ([requirements-1.md](requirements-1.md)) is taken in by `intake`, sent to
statements by the allocation ([spec-allocation.md](spec-allocation.md)), questioned by proposals
([spec-proposals.md](spec-proposals.md)) and proved by tests ([spec-proof.md](spec-proof.md)).
`status` reads those records and gives each sentence and quality of a key its state, computed
each time and never stored.

    agentik spec status [<key>] [--statements FILE]... [--json | --write] [--repo DIR]
    agentik spec status --check [--json] [--repo DIR]
    agentik spec status --check --send CHECKOUT [--repo DIR]

`status --check` is its own form, unchanged: the one-line notice of each revision that waits
for an intake ([requirements-1.md](requirements-1.md#revisions-that-wait-status---check)).
`--check` beside a key, `--statements` or `--write` is exit 2; `--check` beside `--repo` is
allowed.

`--repo DIR`, in either form, reads from `DIR` in place of the working folder, as the store's
verbs read their `--repo` ([spec-store.md](spec-store.md)): the records holder is found from
`DIR`, and, where no `--statements` is given, the own spec store of the checkout `DIR` stands
in, the one at its top, not looked up. `DIR` may be relative, end in a slash or be a folder
below the checkout's top. Each form then gives the bytes and the exit it gives when run inside
`DIR` with no option, where the store found from `DIR` is the one at the top: a path it
prints, in the `--check` form's lines among them, is made from `DIR` and never from the working
folder, and `--write` writes inside the holder `DIR` finds alone. A `--statements FILE` is a
path as given, read from the working folder as any path of the command line is. With no
`--repo` the working folder is read, as before.

A usage error is exit 2 and one line on standard error, `status: ` and its words, with the
error object on standard output under `--json`: two keys (`status takes one key or none`);
`--json` beside `--write` (`--json and --write are two forms; give one`); an option it does
not know (``no option `X` ``); `--statements` with no value, in the words `allocation --check`
has; `--statements -` twice (`--statements - reads standard input once, and it is given
twice`); in the `--check` form any other word (``status takes no word `X` ``, or `status takes
no such word` where the word is not plain); in either form `--repo` given twice (`--repo is
given twice`) or with no value, in the words the store's verbs have, or with an empty one
(`--repo=` or `--repo ''`), in their words for no value (`--repo needs a value`), and a `DIR`
that is no folder (`<DIR> is no folder`) or in no git checkout (`<DIR> is in no git checkout,
so it has no records holder`). A key with no intake log is ``key `<key>` has no intake log
<path>``, and a working checkout's own store that its reader refuses, where no
`--statements` is given, is `the working checkout's spec store cannot be read: <why>`.

## Sending a line: `--send CHECKOUT`

`status --check --send CHECKOUT` asks the service session of the checkout `CHECKOUT` for an
intake with no person (hq's design/55, section 4.3). It prints the check's lines, then, only where
the records holder's setting `spec.accept` is `intake`, writes for each revision that waits one
file, `history/sessions/spec-intake-<key>-<revision>.md` of the records folder (the clone's top
where the records are in), and sends it with `agentik session line send --file <file> CHECKOUT`,
run from the clone's main checkout; one line a revision says where it went. The file holds the
requirements file by its absolute path, the revision, the sentence that the intake is one command
run by itself, the command `agentik spec intake <path>`, and the two closes of the line
(`--as done` with the intake's last line, `--as declined` with the refusal's), each note one
argument in single quotes. The file is made by an exclusive create: a revision whose file is
there, made before or by another `--send` a moment ago, was sent before: nothing is sent, its
line says `the line was sent before`, and the exit is 0.

Under `notice`, the default, nothing is written or sent, and one line says
`spec.accept is notice, so no line is sent`. The reading is closed: where a layer's file is there
and its reader cannot take it whole (any line but a blank, a comment, and a plain `key: value`
or `key:`: a document marker `---`, a key that opens with a quote, holds a backslash or is `<<`,
a value that opens with `{`, `[`, `&`, `*`, `!`, `|` or `>`, a tab in an indent, a file that is
no YAML, or the key `spec` or `accept` where the reader does not take it), the value is `notice` whatever the other layers say, nothing is
written or sent, and one line says `spec.accept cannot be read whole from <file> (line <n>), so
no line is sent`. Exit 3, nothing written: no `agentik` with an `agentik-session` on PATH
(`no `agentik session` on PATH, so no line is sent`), checked before the revisions that wait, or
a send that fails in any way, a non-zero exit, an exec that fails, the time limit or an interrupt,
whose file and the folders made for it are then removed, so the next `--send` sends (`the line
for <key> revision <n> was not sent`, or `no line sent: <why>`). Exit 2, on one line: `--send`
with no value (`--send needs a checkout`), given twice (`--send is given twice`) or beside
`--json` (`--send takes no --json`); a value of `spec.accept` refused (`convert`, not in this
version, or a value not one of `notice` and `intake`); and, before any file is written, a waiting
file whose path `<path> holds a character outside letters, digits, `.`, `_`, `-` and `/`, so no
line names it; nothing is sent`, or a `history/sessions` whose real path is not under the records
folder's: `<folder> leads out of the records folder <records> through a link, so no line is
written there; nothing is sent`.

The setting is read from the user's `~/.config/agentik/spec/config.yaml` (`accept: VALUE`) and,
above it, the records holder's `.claude/agentik/config.yaml` (`spec:` then `  accept: VALUE`);
`agentik spec describe config --json` prints it, with an `unreadable` warning and the value
`notice` from that layer where a file is closed as above; `describe --json` names that read.
Where `CLAUDE_SESSION_SERVICE` is set, `intake` runs only under `intake`, and refuses, naming the
file, where a layer's file is closed; so a line can ask for an intake and cannot grant one.

## The inputs

`status` finds the records holder from the working folder (or `DIR`), as `allocation --check`
does, and
reads for each key its intake log, its allocation log and its proposals log, and the title of
the frozen copy of its last revision. With a key it gives that key; with none, each key of the
holder that has an intake log, in name order. Either way it reads the intake and allocation
logs of every key of the holder, as `allocation --check` does, so that a log its reader refuses,
of any key, is exit 2 in every form, nothing written. `--statements FILE`, given once a repo, is a
statements list as `allocation --check` reads it (`-` reads standard input once); the list
`statements --json --all --proof [--results FILE]...` prints ([spec-store.md](spec-store.md))
holds each statement's proof. With no `--statements` it reads the working checkout's own spec
store with its proof and no result file. It starts no process but the resolver's and the
store's, and exits 0 whatever the states; a usage error, or a log or list its reader refuses,
is exit 2 in the words `allocation --check` has for it. A line of an allocation log at a
revision above its key's intake log's last revision is such a refusal (`<key>: line <n> of the
allocation log is at revision <r>, above the intake log's last revision, <m>`), as is any line
of a key whose intake log holds no revision; `--write` then writes nothing, and `--check`,
which reads no allocation log, is unchanged.

## The states, in order

An id has the first state whose rule applies. A goal and a non-goal have no state.

| state | rule |
|---|---|
| `removed` | a `## Removed` line names it; listed with the statements of its newest line |
| `held` | an open question of the last revision holds it |
| `question` | an open `question` or `cannot-meet` proposal holds it in its `against`, or its line in force names an open proposal of kind `uncovered` or `remark` |
| `diverged` | an open `diverged` proposal holds it |
| `owed` | `allocation --check`'s owed, a closed proposal's included |
| `deferred` | its line in force is a deferral |
| `suspect` | its line names a statement that the list of its repo lacks |
| `contradicted` | a statement its line names has the proof `contradicted` |
| `specified` | a statement its line names expects a proof and is not `proven`, or its line holds choices alone |
| `proven` | every statement its line names is `proven` or expects no proof |

A line of choices alone reads `specified`: a choice is not read in force, so no test can prove
it. A statement of a record whose `proof` is `none` expects no proof, and an id whose every
statement is such reads `proven` with no test; its reason says so.

## A repo not read

A statement of a repo whose list is not given, or whose list holds no `proof`, is read as in
force with no passing test, and its repo is named under `unread` and in the file's `## Not
read`. `--write` refuses a line in force that names a repo with no list given; a list with no
`proof` is allowed.

## `stale`

An open proposal one of whose ids was reworded at a revision above the proposal's is marked
`stale`. The mark is not a state: it changes no id's state, and the proposal stays open until
the product side answers it.

## The JSON

`--json` prints one object, schema `agentik.spec.status/1`: `keys`, each with `key`,
`revision`, `counts` (the ten states in the order above), `ids` (each `id`, `state`, `due`,
`line`, `held`, the open `proposals` that hold it, its `statements`, each with `statement`,
`in_force`, `proof` and `left`, and `reason`, the reason as values), `removed`, `questions`,
`proposals` (each open one with the log's fields and `stale`) and `closed` (each with `id`,
`kind`, `against`, its word as `closed`, `revision`, `as` and `text`); then `lists`, the repos
read, and `unread`. A refusal prints the error object of that schema.

## The file

`STATUS.md` sits at `requirements/<key>/STATUS.md`, for a reader with no agentik. With neither
`--json` nor `--write`, `status` prints each key's file and writes nothing; `--write` writes it,
whole or not at all (a temp file in its folder, then a rename), and only where its bytes
differ, so a second run changes neither the file nor its time. It holds no date and no path of
the machine: the same records give the same bytes. Its parts, in order, each after the first
two left out where empty:

1. A comment that names the format `agentik.spec-status/1` and says the file is generated;
   then `# <key>: <title>, revision <n>`.
2. One line of the ten counts, in the order of the states.
3. `## States`: each id, its state and its reason: the statements as `<repo>/<N.K>` each with
   its proof word, `no proof expected` where its record expects none and `not read` where its
   list is not read; `choices ..., not read in force`; `deferred: <the reason>`; a proposal as
   `P<n> (<kind>)`; `owed since revision <n>`; for `suspect`, the words `allocation --check`
   has for the statement that left; `held by ?<n>`; `removed at revision <n>`.
4. `## Open questions`, as the intake log holds them.
5. `## Open proposals`: kind, ids, `from`, reason, proposed sentence, `stale`.
6. `## Closed proposals`: kind, word, revision, answer.
7. `## Removed`, with each id's last statements.
8. `## Not read`: each repo, and whether no list was given or its list holds no proof.

Each cell is the record's text made harmless: a backslash, `|` and a backquote are escaped with
a backslash, `<` is written `&lt;`, and each line break is a space: a line feed, a carriage
return, and each other character a reader may split lines on (U+000B, U+000C, U+001C to U+001E,
U+0085, U+2028 and U+2029). So no record's text closes
a cell, opens a code span or a comment, or starts a line such as `## `.

`--write` is exit 2, one line, and writes nothing for any key where one key is refused: a line
in force that names a repo with no list given (`key `<key>`: a line in force names the repo
`<repo>`, and no list of it is given; give it with --statements`); a `STATUS.md` that is a link
(`requirements/<key>/STATUS.md is a link; status writes a file of its own there`) or no file
(`... is not a file`); a folder that cannot be written (`cannot write
requirements/<key>/STATUS.md: its folder cannot be written`); a file that would change, or its
folder, flagged immutable or append-only, read from its flags without a write (`cannot write
requirements/<key>/STATUS.md: it is flagged immutable or append-only`, or `its folder is`).
Then every key's temp file is written, and only when all of them stand are they renamed; a temp
file that cannot be made or written is `cannot write requirements/<key>/STATUS.md (<why>)`,
removes the temp files already made, and writes no key. Only a rename that fails after an
earlier rename can leave that earlier key written, and a second run completes it.
Each key written prints `status: wrote requirements/<key>/STATUS.md`, and each left as it was
`status: requirements/<key>/STATUS.md is current`.

## A worked example

The key `bakery` has two revisions taken in; revision 2 removes R1.1, holds R1.2 by a question,
and its lines send the rest to the statements of the repo `oven-app`, whose list holds the
proof of one run. Each id below meets two rules and reads the first:

```
$ agentik spec status bakery --statements statements-oven-app.json
<!-- agentik.spec-status/1: generated by agentik spec status --write; do not edit -->

# bakery: The cake orders, revision 2

removed 1, held 1, question 1, diverged 1, owed 0, deferred 0, suspect 1, contradicted 1, specified 0, proven 0

## States

| id | state | reason |
|---|---|---|
| R1.1 | removed | removed at revision 2; oven-app/1.1 (proven) |
| R1.2 | held | held by ?1 |
| R1.3 | question | P1 (question) |
| R2.1 | diverged | P2 (diverged) |
| R2.2 | contradicted | oven-app/1.3 (contradicted), oven-app/1.2 (cited) |
| Q1 | suspect | not in force: oven-app/2.1, retired by spec record 3 |

## Open questions

| question | ids |
|---|---|
| ?1 | R1.2 |

## Open proposals

| proposal | kind | ids | from | reason | proposed | stale |
|---|---|---|---|---|---|---|
| P1 | question | R1.1, R1.3 | a row | The question reads two ways. |  |  |
| P2 | diverged | R2.1 | a row | The diverged reads two ways. |  |  |

## Removed

| id | revision | statements |
|---|---|---|
| R1.1 | 2 | oven-app/1.1 (proven) |
```
