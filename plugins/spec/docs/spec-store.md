# The spec store

A spec store holds a repo's behaviour statements: one sentence each, with one RFC 2119
keyword, that a test of the repo will prove. A statement is added, reworded, replaced or
retired only by a spec record, and a spec record enters the store only by `accept`. The
store's grammar is the ledger tool's operation grammar, copied in behaviour; the two tools
share no library and neither opens the other's files.

## The layout

The store is found from the working folder by a bounded lookup (hq ADR 142's ruling). The
candidates are the folders the git top's `.claude-plugin/marketplace.json` registers (each
plugin's `source` that is a relative path inside the repository, and each of its folders below
the top) and the top itself; nothing else is ever tried. A candidate holds a store where its
listing holds the exact entries `SPEC.md` and `spec`. The store is the deepest candidate that
holds one and is the working folder or above it; where none does, it is the top, where
`propose` makes one. A missing or unreadable marketplace file registers nothing, and so does
one that is no regular file (it is never opened), one larger than 1,048,576 bytes, one that
does not parse or nests too deep, and any entry or source of another form; none is an error.
A candidate contains the working folder by the folder's identity, so a folder typed in another
letter case on a volume that ignores case reads the store it opens. `--repo DIR`, in every verb
`status` among them, names the top of the git working tree `DIR` stands in, and is not looked
up.

| path | what it is |
|---|---|
| `SPEC.md` | the statements in force, generated; never edited by hand |
| `spec/NNNN-<slug>.md` | a spec record, frozen at its acceptance or rejection |
| `spec/proposed/` | the drafts, which any checkout may write |
| `spec/log.jsonl` | one line an accepted or rejected record |

A store exists where the top holds `SPEC.md` whose front matter says `format: spec/1`. A
`SPEC.md` of another form, or a `spec` that is no folder, is refused. The first `propose`
makes the store: `SPEC.md`, and the line `spec/log.jsonl merge=union` in `.gitattributes`, so
that two clones' log lines merge, only where no tracked rule already merges `spec/log.jsonl` by
union (git's answer from the index, with no user or system attributes file and no rule in
`info/attributes`); where one does, its first line says so and no `.gitattributes` is written.
Run from inside a component the root marketplace file registers, a first `propose` without
`--repo` makes no store at the top: it is refused, nothing written, and `--repo` makes the top's
on purpose. It makes the store beside a ledger too, whatever the ledger
folder holds, and opens, lists and writes no file of that folder. The two tools' numbers run
apart: a new store's first draft is spec record 1 whatever numbers the ADRs hold. A store made
from a ledger's statements export is made by `agentik spec adopt`
([spec-adopt.md](spec-adopt.md)); it holds `first-number` in `SPEC.md`'s front matter, and
`propose` gives no number below it.

## The spec record

```markdown
---
spec: 2
title: Dumps are bounded
status: accepted
area: Transport
date: 2026-12-01
source: the owner, in review
---
# Spec record 2: Dumps are bounded

## Statements
- 2.1 `spoold` MUST answer `Diag.Dump` on the Unix socket `admin.sock` alone. (rewords 1.1)
- 2.2 `spoold` SHOULD cut a dump at `dump_max_bytes`.
- retires 1.2
```

The front matter is flat, one `key: value` a line, each key once, in any order:

| key | value |
|---|---|
| `spec` | the record's number, from 1, at most 9 digits |
| `title`, `area` | one line each |
| `status` | `proposed`, `accepted`, `superseded` or `rejected` |
| `date` | a calendar date `YYYY-MM-DD`; `accept` sets it to the day of acceptance |
| `source` | who accepted; `accept` writes it after `date` |
| `adr` | optional: the number of the choice the statements test |
| `proof` | optional: `none`, for statements with no executable form |

No other key is allowed. The heading is `# Spec record N: Title`. The sections are
`## Statements`, then an optional `## Coverage`, and no other; no text stands between the
heading and `## Statements`. A line ends at a line feed and nowhere else. Each line of
`## Statements` is one operation:

| line | effect |
|---|---|
| `- N.K sentence` | adds statement `N.K` |
| `- N.K sentence (rewords A.B)` | adds `N.K` and removes `A.B`; the meaning is kept, and a citation of `A.B` resolves to `N.K` |
| `- N.K sentence (replaces A.B, C.D)` | adds `N.K` and removes each named statement; the meaning changed |
| `- retires A.B` | removes `A.B`; `(unbuilt)` closes the line for a statement never built |
| `- N.0 text` | a whole statement taken over from another place, which only `adopt` writes |

A record adds only its own `N.K`. The digest of a record is `sha256:` over its file's bytes
less its `status:` line, so the status the tool rewrites never moves it. A record's status is
`rejected` from a reject line, `superseded` once it added statements and none is in force,
else `accepted`; only the tool rewrites that line.

`accept` checks each sentence. Code spans and double-quoted text are set aside first. It
refuses a sentence with no keyword (`MUST`, `MUST NOT`, `SHOULD`, `SHOULD NOT`, `MAY`, in
capitals), with more than one, or with a `verified by` clause. It warns, and accepts, where a
sentence has no code span, holds a date, names something shaped like a test, or holds more
than one sentence.

## The log line

```json
{"event":"accept","spec":2,"date":"2026-12-01","digest":"sha256:...","adds":["2.1","2.2"],"retires":["1.1","1.2"],"source":"the owner, in review"}
```

The keys stand in the order `event`, `spec`, `date`, `digest`, `adds`, `retires`, `source`.
An accept line lists under `retires` every statement the record removes, whatever the kind; a
reject line has no `adds` or `retires`, and its `source` is the reason. A line holds no line
break of any kind: the writer escapes every control character and every character a line
break is read at. The reader refuses a line that is no JSON object, gives a key twice, names
an event other than `accept` and `reject`, or lacks its digest, its date or a `spec` number
from 1; a blank line is skipped and is a lint problem.

## The five invariants

`render --check` checks them, and `accept`, `reject` and `render` check them before they
write; `propose` and `propose --renumber` run no lint. Each problem is one line,
`spec record N: ...`, `log.jsonl:L: ...` or `SPEC.md: ...`, sorted.

1. A record in `spec/` has one log line, and its file has that line's digest; the line's
   `adds` and `retires` are what the file adds and removes.
2. Every record file in `spec/` has a log line and every line has its file, named
   `NNNN-<slug>.md` for its number.
3. A number is taken once across `spec/` and `spec/proposed/`; a statement is added once, by
   its own record.
4. A statement is removed at most once, by another record, and was in force when that record
   was accepted.
5. `SPEC.md` equals its render.

The lint also names a `status:` line that differs from the fold's, once the log and the
files agree, and `status: proposed` outside `spec/proposed/`.

## The verbs

Each takes `--repo DIR`. A value that starts with `--` is written with `=`, as
`--source=VALUE`: given as the next word, it is read as another option and the command is
exit 2. Exit 1 is a refused batch or draft, or a problem of `render
--check`; exit 2 is usage, no checkout, no store, the wrong checkout or branch, a held lock,
or a store the lint refuses before a write.

- `agentik spec propose --title T --area A [--adr N]` writes a draft skeleton in
  `spec/proposed/` under the next number: 1 past the highest leading number of a file in
  `spec/` or `spec/proposed/` and each `spec` of the log. Its `## Statements` holds one
  placeholder line to replace; with `--statement` or `--retires` it holds the statements
  instead, and the draft is checked when written (see [The statements on the command
  line](#the-statements-on-the-command-line)). `propose --renumber N` gives draft N the next number, with its
  file name, its `spec` key, its heading and each id it adds; it runs after a merge brought
  in another draft of the same number, and only in the main working tree, on the branch
  `SPEC.md` names, as `accept` does. A draft is written in any checkout.
- `agentik spec accept N [N ...] --source S` accepts the drafts, all or none, each checked
  against the state the ones before it leave. It runs only in the main working tree, on the
  branch `SPEC.md`'s front matter names (`branch:`, `main` where absent), under the lock, after
  the lint. It refuses a number named twice, in the log already or held by a file of `spec/`;
  no such draft; a draft not named for its number; `N.0`; a `## Coverage`; the skeleton's
  placeholder; a record that removes its own statement or one not in force; one that adds
  nothing and removes nothing; a sentence the check refuses. Every refusal comes in one
  message, and nothing is written. On success one step writes each record in `spec/` with its
  `date`, `source` and status, each earlier record the batch leaves superseded (its status line
  alone changed), the log and `SPEC.md`; then the drafts go. `accept --preview` prints the
  batch, its warnings and the diff of `SPEC.md`, and writes nothing. `--except N.K` accepts a
  draft without one of its statements (see [Accepting part of a
  draft](#accepting-part-of-a-draft)).
- `agentik spec reject N --reason R` freezes draft N in `spec/` as `rejected`, its placeholder
  line dropped, with one reject line; its number stays taken. Main working tree only.
- `agentik spec render` writes `SPEC.md` from the fold under the lock, or says it is current;
  `render --check` prints each problem and writes nothing.
- `agentik spec statements --json [--all]` prints one `agentik.spec.statements/1` object:
  `repo` and `statements`, each with `repo`, `id`, `text`, `record`, `area`, `adr` (a number or
  null), and `rewords` and `replaces`, the ids its own operation removed. `--all` adds
  `removed`, each with `by`: the `record`, the `kind` (`rewords`, `replaces`, `retires` or
  `unbuilt`) and the `statement` that took its place, or null. A checkout with no store answers
  empty lists. `--proof [--results FILE]...` gives each statement in force `proof`: `state`, the
  word `trace` prints for it given the same result files (`cited` at best with none),
  `expected`, false where its record's `proof` is `none`, and `tests`, each citing test's
  `path`, `line` and `failed`; the object gains `results`, the count of result files read.
  `--results` without `--proof` is exit 2 (`--results reads with --proof`).
  `allocation --check` reads a list with the proof as one without it, and `status` reads the
  proof ([spec-status.md](spec-status.md)).

The lock is `agentik-spec.lock` in the checkout's common git folder: a live holder is waited
on for 10 s and then named, and a dead holder's lock is taken with one line. One write is
whole or none: each file goes to a temp file beside it, then the renames follow in order, and
a failure gives each replaced file its bytes back. After a write, `accept`, `reject` and
`render` name `SPEC.md`, `spec/log.jsonl` and `spec/[0-9]*.md` once each in the checkout's
`.claude/edit-gates` at its git top, the list the session guard reads, each line the path from
the top (`plugins/a/SPEC.md` for a store in `plugins/a`).

### The allocation's line

Where the records holder has a `requirements/` folder with a key that has an intake log,
`accept` runs the allocation's check ([spec-allocation.md](spec-allocation.md#the-check))
after its write, over each key of the holder and this checkout's store as the batch leaves
it, and prints one line on stderr after its other lines, in one of three forms:

```
accept: allocation: suspect by this batch: <key> <id> <id>, <key> <id>; <n> owed; agentik spec allocation --check
accept: allocation: no id made suspect; <n> owed; agentik spec allocation --check
accept: allocation: not checked: <the reader's words>; agentik spec allocation --check
```

An id is named where its state ([spec-status.md](spec-status.md)) is `suspect` after the
batch and its line in force names a statement of this repo that a record of the batch took out
of force: reworded, replaced, retired or closed unbuilt. An id `suspect` before the batch by
another statement alone is not named, and a statement of another repo is not judged. The keys
come in name order and the ids in file order, at most 20 ids and then `and <k> more`; `<n>`
counts the ids `owed` of every key. A log its reader refuses, a `requirements/` folder that
cannot be listed, or any fault of the check gives the `not checked` line. The line refuses
nothing: the batch is written before the check runs, and `accept`'s exit code, its stdout and
its files are the same with the line as without it. `accept --preview` prints the same line
for the store as the batch would leave it. Where the holder has no key with an intake log, no
line of the allocation is printed. A refused batch prints none. A conversion writes a line
to the successor for each id the line names ([spec-convert.md](spec-convert.md)).

## A worked example

Three records: the first adds two statements; the second rewords one and retires the other,
which leaves the first superseded; the third is a draft rejected. After them the store holds
these files, which pass `render --check`.

The first record, superseded once the second took both its statements.

File `spec/0001-diagnostics-go-through-the-admin-socket.md`:

```markdown
---
spec: 1
title: Diagnostics go through the admin socket
status: superseded
area: Transport
date: 2026-12-01
source: the owner, in review
---
# Spec record 1: Diagnostics go through the admin socket

## Statements
- 1.1 `spoold` MUST serve `Diag.Dump` only on the Unix socket `admin.sock`.
- 1.2 `spoold` MUST refuse a peer whose UID is not in `admin_uids` with `not_admin`.
```

The second record: `2.1` rewords `1.1`, and `1.2` is retired.

File `spec/0002-dumps-are-bounded.md`:

```markdown
---
spec: 2
title: Dumps are bounded
status: accepted
area: Transport
date: 2026-12-01
source: the owner, in review
---
# Spec record 2: Dumps are bounded

## Statements
- 2.1 `spoold` MUST answer `Diag.Dump` on the Unix socket `admin.sock` alone. (rewords 1.1)
- 2.2 `spoold` SHOULD cut a dump at `dump_max_bytes`.
- retires 1.2
```

The third, rejected: its placeholder line dropped, its number kept.

File `spec/0003-dumps-over-tcp.md`:

```markdown
---
spec: 3
title: Dumps over TCP
status: rejected
area: Transport
date: 2026-12-01
---
# Spec record 3: Dumps over TCP

## Statements
```

The log: two accept lines and one reject line.

File `spec/log.jsonl`:

```json
{"event":"accept","spec":1,"date":"2026-12-01","digest":"sha256:1bde88dadd14cf0cf30d5ed431244293efaa15d13ce226aa3442f752065b19fc","adds":["1.1","1.2"],"retires":[],"source":"the owner, in review"}
{"event":"accept","spec":2,"date":"2026-12-01","digest":"sha256:b1df168b698fe4934849a8cd64a8efe31a8d0dab485bea8d9dcf8989750d8954","adds":["2.1","2.2"],"retires":["1.1","1.2"],"source":"the owner, in review"}
{"event":"reject","spec":3,"date":"2026-12-01","digest":"sha256:76af1ce76418d1d9fc42e8de589306b4d9d52b2954a945152f84b9f8a9587ae2","source":"the listener is gone"}
```

The view after the second record, unchanged by the rejection.

File `SPEC.md`:

```markdown
---
format: spec/1
---
# Spec

<!-- Generated from spec/ by `agentik spec render`; never edit this file. -->

## In force

### Transport
- 2.1 `spoold` MUST answer `Diag.Dump` on the Unix socket `admin.sock` alone.
- 2.2 `spoold` SHOULD cut a dump at `dump_max_bytes`.
```

## The statements on the command line

`propose --statement S`, given any number of times with `--title` and `--area`, writes the
draft with its statements in place of the placeholder line: `- N.K S`, K from 1 in the order
given. A statement that takes another's place carries its `(rewords A.B)` or `(replaces A.B)`
inside S, at its end. `--retires A.B`, given any number of times, with or without a
statement, adds one `- retires A.B` line each after the statements; its value may end
` (unbuilt)`. Each value is made one line, its runs of white space one space; an empty value,
or one that still holds a control character, is exit 2. `--renumber` takes neither flag.

With either flag, `propose` reads the text it would write through the record's parser and
through the check `accept` runs, against the store as it stands: the sentence's precision
with the vocabulary's retired terms, and a removal of a statement not in force or of the
record's own. A refusal is exit 1, every sentence in one message, and nothing is written; a
warning goes to stderr and the draft is written. Without either flag `propose` writes the
skeleton as before.

A worked example, run after the three records above: the first draft is refused, the second
is written and accepted unchanged.

```console
$ agentik spec propose --title 'Dumps name their size' --area Transport --statement 'A dump names its size.'
propose: Statement 4.1 is refused: no RFC 2119 keyword (MUST, MUST NOT, SHOULD, SHOULD NOT or MAY, in capitals). Nothing written.
$ agentik spec propose --title 'Dumps name their size' --area Transport --statement '`spoold` SHOULD cut a dump at `dump_max_bytes` and name the cut in `Dump.cut`. (rewords 2.2)' --statement 'A dump MUST name its size.'
propose: wrote spec/proposed/0004-dumps-name-their-size.md, draft spec record 4; its number is provisional until accept or reject logs it
propose: warning: statement 4.2: no code span naming an identifier
```

The draft `spec/proposed/0004-dumps-name-their-size.md` it wrote:

```markdown
---
spec: 4
title: Dumps name their size
status: proposed
area: Transport
date: 2026-12-01
---
# Spec record 4: Dumps name their size

## Statements
- 4.1 `spoold` SHOULD cut a dump at `dump_max_bytes` and name the cut in `Dump.cut`. (rewords 2.2)
- 4.2 A dump MUST name its size.
```

## The vocabulary file

A repo's retired terms are in `.agentik/vocabulary.yaml`, the ledger tool's file, read in its
YAML subset: scalars, inline `[a, b]` lists, indented `- item` lists, and `- key: value`
entries under `retired` and `preferred`; a line the subset does not hold is passed over. The
file is read at `.agentik/vocabulary.yaml` under the checkout's top level, wherever in the
checkout the command runs, and where that is absent at the same path under the checkout's
parent folder; no other folder is searched. A checkout placed directly in the home folder
therefore reads the home folder's `.agentik/vocabulary.yaml`. `AGENTIK_NO_AUTO_VOCAB=1` or the
sibling tool's variable of the same form switches the search off.

- A `retired` entry names a `phrase`, matched as a whole word, or a `pattern`, a regular
  expression; its `fix` is said with the refusal. An entry of a `severity` other than
  `error`, or with `scopes`, is passed over.
- A `preferred` entry of `severity: error` refuses each of its `instead_of` words and names
  its `term`; one of another severity is passed over.
- A match is case-blind unless the entry says `case_sensitive: true`; an entry's
  `exceptions`, regular expressions, clear a match whose sentence one of them matches.
- `rules: no_bare_row_codes_to_owner: true` only warns: `session code X unexpanded`, on
  `accept --preview`'s lines and in the warnings of `accept` and `propose`.

Only the sentence of a statement a record adds is matched, with its code spans and its
double-quoted text set aside. A hit is a refusal of the precision check, `the retired term
'X' (fix)`, wherever that check runs: `accept`, `accept --preview`, `propose` with
`--statement` and the draft `accept --except` writes. `adopt` runs no such check. A file that
is not UTF-8, whose lines end in other than LF or CRLF (a lone CR, a form feed, U+2028 and the
other line ends of Python's `str.splitlines`), or that holds a pattern that is no regular
expression, is exit 2 with one line naming the file, and nothing is written; a store with no
file behaves as it did before the file was read.

A worked example, after the one above, with this file at the checkout's top.

The file `.agentik/vocabulary.yaml`:

```yaml
retired:
  - phrase: "window"
    fix: "name the concrete phase"
```

```console
$ agentik spec propose --title 'Dumps are cut on time' --area Transport --statement '`spoold` MUST close the dump window after `dump_timeout`.'
propose: Statement 5.1 is refused: the retired term 'window' (name the concrete phase). Nothing written.
$ agentik spec propose --title 'Dumps are cut on time' --area Transport --statement '`spoold` MUST close a dump after `dump_timeout`, as the "window" setting said.'
propose: wrote spec/proposed/0005-dumps-are-cut-on-time.md, draft spec record 5; its number is provisional until accept or reject logs it
$ agentik spec accept 4 5 --source 'the owner, in review'
Recorded: spec record 4, spec record 5.
  4.1 added: `spoold` SHOULD cut a dump at `dump_max_bytes` and name the cut in `Dump.cut`.
  4.2 added: A dump MUST name its size.
  2.2 removed: reworded as 4.1
  5.1 added: `spoold` MUST close a dump after `dump_timeout`, as the "window" setting said.
accept: SPEC.md, spec/log.jsonl, spec/[0-9]*.md now on the edit-gates list .claude/edit-gates
accept: warning: statement 4.2: no code span naming an identifier
```

The term inside the quoted text passes; the warning of 4.2 is printed and passes too.

## Accepting part of a draft

`accept N... --except N.K`, given any number of times, with `--source` or `--preview`, accepts
the batch without the statement N.K, which a draft of the batch adds. Its line is cut from the
text that is frozen, every other byte kept; the record's digest and its accept line's `adds`
and `retires` are the cut text's. A statement kept keeps its `(rewords A.B)` or `(replaces
A.B)`; a statement cut takes its own with it. The draft file is not rewritten, and goes after
the write as any accepted draft does. The same id given twice counts once.

The rule of the retirements: where a statement of a record is cut, every `- retires A.B` line
of that record leaves the frozen text with it, since such a line is no kept statement's.

The statements cut from one record go into one new draft, in the same write as the frozen
records: one draft for each record cut in part, in ascending order of the records' numbers,
each under the next number `propose` would give, `spec/proposed/NNNN-<slug>.md` with the
record's slug. It holds the record's `title`, `area` and `adr`, `status: proposed` and the
day's `date`; its `## Statements` holds `- M.1`, `- M.2` in the order cut, each the cut line
after its id, then the retirements moved. Accept prints the sentence that says where the
statements came from, since a spec record has no section for it. The new draft is checked as
`accept` checks a draft, against the state the batch leaves; one it would refuse refuses the
batch.

A record whose every added statement is named leaves the batch: its draft stays as it is, no
new draft is made, and one line says so. A value that is no `N.K` is exit 2. A value that
names no statement a draft of the batch adds, a batch left with no record, and a new draft
that would be refused are exit 1, every refusal in one message, and nothing is written.
`--preview` prints the batch as it would be frozen and one `left in a draft:` line for each
statement and retirement cut, and builds no draft.

A worked example, after the ones above: the third command accepts 6.1 alone, and 6.2 and the
retirement of 4.2 go to draft 7.

```console
$ agentik spec propose --title 'Dumps are logged' --area Transport --statement '`spoold` MUST log each dump to `dumps.log`.' --statement '`spoold` SHOULD rotate `dumps.log` at `log_max_bytes`.' --retires 4.2
propose: wrote spec/proposed/0006-dumps-are-logged.md, draft spec record 6; its number is provisional until accept or reject logs it
$ agentik spec accept 6 --except 6.2 --preview
Accept: 1 spec record, 1 statement.
spec record 6 Dumps are logged (Transport)
  6.1 `spoold` MUST log each dump to `dumps.log`.
left in a draft: 6.2 `spoold` SHOULD rotate `dumps.log` at `log_max_bytes`.
left in a draft: retires 4.2
--- SPEC.md
+++ SPEC.md (after)
@@ -12,3 +12,4 @@
 - 4.1 `spoold` SHOULD cut a dump at `dump_max_bytes` and name the cut in `Dump.cut`.
 - 4.2 A dump MUST name its size.
 - 5.1 `spoold` MUST close a dump after `dump_timeout`, as the "window" setting said.
+- 6.1 `spoold` MUST log each dump to `dumps.log`.
$ agentik spec accept 6 --except 6.2 --source 'the owner, in review'
Recorded: spec record 6.
  6.1 added: `spoold` MUST log each dump to `dumps.log`.
Statement 6.2 was left out of spec record 6 at its acceptance on 2026-12-01.
Left in draft spec record 7: 7.1 (was 6.2) `spoold` SHOULD rotate `dumps.log` at `log_max_bytes`.
Left in draft spec record 7: retires 4.2 (was in spec record 6)
```

The draft `spec/proposed/0007-dumps-are-logged.md` it wrote:

```markdown
---
spec: 7
title: Dumps are logged
status: proposed
area: Transport
date: 2026-12-01
---
# Spec record 7: Dumps are logged

## Statements
- 7.1 `spoold` SHOULD rotate `dumps.log` at `log_max_bytes`.
- retires 4.2
```
