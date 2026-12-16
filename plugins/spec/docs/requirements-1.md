# The requirements file, format `requirements/1`

A product keeps its requirements in one Markdown file per area of the product. The file says what problem the area solves, what it aims for and leaves out, and, in numbered groups, the sentences a test can prove: each sentence one condition and one response, in a fixed pattern. Each revision a person marks ready is taken into the product's repository, and every sentence keeps its id for good, so a test, a review or a later revision can name it.

`reqlint.py` checks that a file has this form. It is one Python file on the standard library alone (Python 3.9 or later); a product-side repository may carry a copy of it (see [Carrying reqlint.py](#carrying-reqlintpy)). `agentik spec lint` runs the same code. The lint checks form only: whether a requirement is right is the reader's call.

A whole file of this format is [examples/queue.md](examples/queue.md); every file under `docs/examples/` passes the lint, each proposal an answer line names in the log beside the file, `<key>/proposals.jsonl`.

A session writes a file of this format with a person through the skill `author`, as [spec-author.md](spec-author.md) states it.

## The front matter

Line 1 is `---`. Then one `key: value` line for each of these five keys, each once, in any order, then a line `---`.

| key | value |
|---|---|
| `format` | `requirements/1` |
| `key` | the area's short name: a lower-case letter, then lower-case letters, digits and `-`, 32 characters at most |
| `title` | the area's title, not empty |
| `revision` | a whole number from 1 to 999999999, with no sign and no leading zero |
| `status` | `draft` or `ready` |

The lint does not refuse a draft; it checks form. Only blank lines stand between the front matter and the first section, and between one part of the file and the next.

The file is UTF-8 with lines ending in a newline. The lint drops the spaces and tabs at the end of each line before it reads the line, so `Priority: must` and `---` read the same with a space after them. A carriage return at a line's end (a file with CRLF line ends) and a byte-order mark at the file's start are refused: line 1 is then not `---`, the finding says which of the two it holds, and the lint stops there, as it does for an empty file.

## The sections

Each section is a `## ` heading with one of these names, in this order, each at most once. `Problem` and `Requirements` are required; the others may be left out or left empty.

| section | what it holds | one item |
|---|---|---|
| `Problem` | prose, any lines but headings | |
| `Goals` | what the area aims for, each measurable | `- G1: <text>` |
| `Non-goals` | what the area leaves out | `- N1: <text>` |
| `Requirements` | the requirement groups | see [A requirement group](#a-requirement-group) |
| `Qualities` | a measured quality | `- Q1: <name>. Scale: <unit>. Meter: <how measured>. Must: <threshold>.` |
| `Terms` | the area's words | `- **<term>**: <definition>` |
| `Open questions` | a question not yet settled, naming the ids it bears on | `- ?1 (R3.2, Q1): <question>` |
| `Answered` | the answer to a proposal | `- P7: taken`, `- P9: taken as R13.1`, `- P7: answered: <text>`, `- P7: declined: <reason>` |
| `Removed` | an id taken out, with the reason | `- R2.3: <reason>` |

Every section but `Problem` and `Requirements` is a list of one-line items. A `# ` heading, another `## ` name, or a `### ` heading outside `Requirements` is refused.

### Ids

| kind | form | defined by |
|---|---|---|
| goal | `G<n>` | an item of `Goals` |
| non-goal | `N<n>` | an item of `Non-goals` |
| group | `R<n>` | a `### R<n>: <heading>` line in `Requirements` |
| sentence | `R<n>.<k>` | an item of group `R<n>` |
| quality | `Q<n>` | an item of `Qualities` |
| question | `?<n>` | an item of `Open questions` |
| proposal | `P<n>` | named in `Answered`; a proposals log defines it |

`<n>` and `<k>` are whole numbers of 1 or more with no leading zero. Ids need not be in order or without gaps: an id is never renumbered. An id is defined once. An id that leaves the file gets a line under `## Removed`; a group's removed line stands for every sentence the group had. A removed id is never defined again.

A question names ids that the file defines; naming a group names all of its sentences. A `taken as` answer names a sentence that the file defines.

## A requirement group

In this order:

1. the heading `### R<n>: <heading>`;
2. the line `Priority: must`, `Priority: should` or `Priority: could`, the first line under the heading;
3. at most one story line, `As <role>, I want <aim>, so that <benefit>.`;
4. one or more sentences, `- R<n>.<k>: <sentence>`, each of this group;
5. zero or more examples: a line `Example for <id>: <title>`, where the id is the group's or one of its sentences, then indented steps opening `Given`, `When` and `Then`, in that order, each once or more. A step opening `And` or `But` continues the step before it. A blank line ends the example; a blank line between two of its steps is refused.

Any other line in a group is refused: prose that is no story line, a sentence after an example, or an item of another section's form.

## How the lint reads a sentence

A sentence is one EARS sentence. The lint reads its text as its digest reads it (see [Digests](#digests)): each run of white space, a tab or a no-break space among them, is one space, and the ends are trimmed. So two texts of one digest always get one verdict. Then it reads the text in five steps, so a writer can predict the verdict:

1. It ends with one full stop and holds the word `shall` exactly once, in lower case. A `Shall` counts toward the one. An item holds one sentence: a full stop followed by a space anywhere before the last one is refused, while a full stop inside a number or a version, as in `1.5` or `v2.1`, is fine.
2. The text before ` shall ` is split at each comma followed by a space. The last piece is the subject: `the <subject>`, or `then the <subject>` after an `If` clause. The subject holds no comma. The text after `shall` is the response, free text, not empty. A piece, a clause's text after its word, or the response that begins or ends with a comma or a space is refused, so a doubled comma is.
3. A sentence whose text before ` shall ` is the subject alone has no clause. Otherwise each earlier piece that opens with the word `where`, `while`, `when` or `if`, in any letter case, starts a clause, and a piece that opens with another word continues the clause before it. The first earlier piece must open with one of the four words. A clause with no text after its word is refused.
4. The clauses come in this order: at most one `Where`, then any number of `While`, then at most one `When` or one `If`, never both. An `If` clause takes `then` before the subject, and no other clause does.
5. The first clause word is written `Where`, `While`, `When` or `If`, exactly; a later clause's word, `then` and the subject's `the` are in lower case. With no clause, the sentence opens `The`.

| step | passes | refused | as |
|---|---|---|---|
| 1 | `The queue shall keep one log a day.` | `The queue shall keep one log a day and shall rotate it.` | `shall` |
| 1 | `The queue shall keep one log a day.` | `The queue shall keep one log a day` | `pattern` |
| 1 | `The queue shall keep v2.1 of the log for 1.5 days.` | `The queue shall keep one log a day. It rotates at midnight.` | `pattern` |
| 2 | `If the disk is full, then the queue shall stop new checks.` | `When the disk is full, it shall stop new checks.` | `pattern` |
| 2 | `If the disk is full, then the queue shall stop new checks.` | `If the disk is full, the queue shall stop new checks.` | `pattern` |
| 2 | `When a check ends, the queue shall start the clean-up job.` | `When a check ends,, the queue shall start the clean-up job.` | `pattern` |
| 3 | `When a check ends, fails or is cancelled, the queue shall start the clean-up job.` | `Every night, the queue shall start the clean-up job.` | `pattern` |
| 3 | `The queue shall keep one log a day.` | `When , the queue shall start the clean-up job.` | `pattern` |
| 4 | `While a check runs, when the disk passes 80 percent full, the queue shall start the clean-up job.` | `When the disk passes 80 percent full, while a check runs, the queue shall start the clean-up job.` | `clause-order` |
| 4 | `While a check runs, when the disk passes 80 percent full, the queue shall start the clean-up job.` | `When the disk passes 80 percent full,  while a check runs, the queue shall start the clean-up job.` | `clause-order` |
| 5 | `Where a repository keeps no worktrees, the queue shall skip it.` | `Where a repository keeps no worktrees, The queue shall skip it.` | `pattern` |
| 5 | `When a check ends, the queue shall start the clean-up job.` | `WHEN a check ends, the queue shall start the clean-up job.` | `pattern` |

A comma inside a clause is fine, as step 3's passing sentence shows, unless the piece after it opens with one of the four words.

## Phrases

The lint reads goals, non-goals, sentences and qualities for these, as whole words, in any letter case:

| hit | level | why |
|---|---|---|
| `and/or`, `etc` (with or without its full stop), `TBD`, `as appropriate`, `if possible` | refused | each leaves the meaning open |
| `some`, `about`, `fast`, `easy` | warning | a vague word: give a number or a test |
| a backticked span holding `_`, `(`, `/` or `.` | warning | it reads as a name in code; a requirement names behaviour |
| a goal with no digit | warning | a goal is measurable |

## The history input

`reqlint.py <file> --history <log>` also reads an intake log: one JSON object a line, one line for each revision taken in, the oldest first. A line holds:

| field | value |
|---|---|
| `format` | `agentik.spec-intake/1` |
| `key` | the file's key |
| `revision` | the revision's number, a whole number from 1 to 999999999 |
| `date` | the day it was taken in, `YYYY-MM-DD` |
| `ids` | each goal, non-goal, sentence and quality id to its digest |
| `groups` | each group id to its digest |
| `questions` | each question id to the ids it names |
| `removed` | the ids with a `## Removed` line at that revision |
| `answered` | each proposal id to its answer, as written after `- P<n>: ` |

The lint reads `key`, `revision`, `ids`, `groups` and `removed` of every line, and refuses an id of `ids` or `groups` that is neither in the file nor on a removed line (its own or its group's), an id of `removed` whose removed line is gone, and an id of `removed` that the file defines again. So a reworded sentence, a raised priority, a text restored to an earlier wording or a sentence's text moved to a new id all pass; a renumbered group does not. An empty log passes. A log that cannot be read, a blank line inside it, a line that is no object of that format, a line with no `revision` from 1 to 999999999, or a line of another key stops the lint with exit 2, and the message names the line; the newline that ends the last line is no blank line. A line's key is compared with the file's only where the file's key has the right form, so a file with a bad key shows its `key` finding. A `history-missing` or `history-removed-line` finding is placed on the line of `## Removed`, or on the file's last line where it has no such section; a `history-reused` finding is placed on the line that defines the id again. A log's bytes are given under [The log line](#the-log-line). [examples/queue.intake.jsonl](examples/queue.intake.jsonl) is revision 1's line of the example file.

`reqlint.py <file> --proposals <log>`, alone or beside `--history`, also reads the key's proposals log, format `agentik.spec-proposal/1` (see [spec-proposals.md](spec-proposals.md)), and checks each line of `## Answered` against it and against the history input (see [Every rule](#every-rule)). Of each line it reads `format`, `key` and `id`; of a record, `revision`, `against` and `proposed`; of a close, `closed`, `as` and `text`. A line that holds `closed` is a close, any other a record. A log that cannot be read stops the lint with exit 2, and the message names the line, where a line is not UTF-8, is blank, is not JSON, is no object of that format, is of another key (compared as for the intake log), has no id of the form `P<n>`, is a close with a word not of `taken`, `answered`, `declined` and `removed` or with an `as` or `text` that is no text, or is a record whose `revision` is no whole number above 0, whose `against` is no list of ids or whose `proposed` is neither text nor null. The tool's own reader of the log, which its writers use, refuses more. An answer is compared as an intake line holds it, the text after `- P<n>: `. With no proposals log the lint checks an answer line's form alone, and every output is as it was before this input.

## Digests

`--json` prints a digest for each id and each group of a file that passes; the intake writes them in the log and compares them with the log's last line (see [The delta](#the-delta)). The lint compares none of them.

- An id's digest (goal, non-goal, sentence, quality): the SHA-256, in lower-case hex, of the item's text after `- <id>: `, in UTF-8, with each run of white space made one space and the ends trimmed.
- A group's digest: the SHA-256 of its `Priority:` line followed by every line of its examples in file order, joined by newlines, then made one line in the same way. Its heading, its story line and its sentences are not in it, so a group's digest changes with its priority or its examples alone. `Priority: must` alone gives `7f315721ecd96fea0bc676b82b3ace3d420186075f214128e78e9ccfb1072069`.

## Output and exit codes

The plain output is one line a finding, in line order, then one closing line, on stdout, in UTF-8 whatever the locale and with no colour on any terminal. In a finding's text and in its file's path, which is never cut, a control or format character (Unicode categories Cc and Cf) is shown as `?`:

```
refused/clause-order.md:29: clause-order: the clauses are not in the order Where, While, When or If
reqlint: refused/clause-order.md: 1 refused, 0 warned
```

A warning reads `<file>:<line>: warning: <rule>: <message>`. A file that passes closes with `reqlint: <file>: ok, revision <n>, <status>, <count> sentences`, and `, <w> warned` where there are warnings. The lint reports every finding it can in one run: a bad sentence does not hide the next. Where the front matter cannot be read at all (line 1 is not `---`, or no closing `---`), it stops there.

`--json` prints one object and a newline, schema `agentik.reqlint/1`: `schema`, `ok` (true: the lint ran), `tool` (`spec`, the tool that owns this format; a program reading the object of a carried copy reads `schema`), `file`, `key`, `title`, `revision`, `status`, `refused`, `warned`, `findings` (each with `line`, `level` of `refused` or `warning`, `rule`, `id` or null, and `message`), and, where nothing is refused, `ids`, `groups`, `questions`, `removed` and `answered` as a log line holds them.

| exit | meaning |
|---|---|
| 0 | nothing refused; warnings pass |
| 1 | one or more findings refused |
| 2 | usage: a bad argument, or a file or log that cannot be read, or a file that is not UTF-8. One line on stderr; with `--json`, also `{"schema": "agentik.reqlint/1", "ok": false, "tool": "spec", "error": {"code": ..., "message": ..., "remedy": null}}` on stdout, where `code` is `usage` for a bad argument, `bad_file` for a file or log that cannot be opened or a requirements file or intake log that is not UTF-8, and `bad_log` for a log whose text cannot be read as intake lines or as proposals lines |

## Every rule

A rule's name is the name a finding carries.

| rule | level | meaning |
|---|---|---|
| `front-matter` | refused | line 1 is not `---` (an empty file, a carriage return at its end, a byte-order mark before it); no closing `---`; a line that is not `key: value`; a key outside the five; a key missing or given twice |
| `format` | refused | the format is not `requirements/1` |
| `key` | refused | the key is not a lower-case letter then lower-case letters, digits and `-`, 32 at most |
| `title` | refused | the title is empty |
| `revision` | refused | the revision is not a whole number from 1 to 999999999 without a sign or a leading zero |
| `status` | refused | the status is neither `draft` nor `ready` |
| `section-unknown` | refused | a `## ` heading of another name; a `# ` heading; a `### ` heading outside `Requirements` |
| `section-order` | refused | a section out of order or given twice |
| `section-missing` | refused | no `Problem` or it holds no text; no `Requirements` or it holds no group |
| `stray-text` | refused | text before the first section, or a line of a list section that is not an item |
| `id-form` | refused | an id not of its section's form; an item with no text after its id |
| `id-duplicate` | refused | an id defined twice |
| `id-group` | refused | a sentence's `R<n>` is not its group's |
| `priority` | refused | the first line under a group's heading is not a `Priority:` line with one of the three words |
| `story` | refused | a second story line; a line opening `As ` that is not the story's form |
| `group-empty` | refused | a group with no sentence |
| `group-line` | refused | another line in a group: prose, a sentence after an example, an item of another section's form |
| `example` | refused | an example names an id that is neither its group's nor one of its sentences; its steps are out of order, one of the three is missing, or a blank line stands between two of them |
| `shall` | refused | a sentence with no `shall`, or more than one |
| `pattern` | refused | a sentence fails step 1's full stops, step 2, step 3's first word or empty clause, or step 5 |
| `clause-order` | refused | a sentence fails step 4's order |
| `quality` | refused | a quality without its four parts in order, one empty, or no closing full stop; read on its normal form, as a sentence is |
| `term` | refused | a term in another form, with an empty definition, or given twice (letter case ignored) |
| `question` | refused | a question in another form, with no id in its brackets, or a `?<n>` given twice |
| `question-id` | refused | a question names an id that the file does not define, a removed id among them |
| `answered` | refused | an answer in another form, with an empty text or reason, a `P<n>` given twice, or `taken as` an id the file does not define as a sentence; given a proposals log, an answer the log does not allow (below) |
| `removed` | refused | a removed line in another form, with an empty reason, an id given twice, or a `?` or `P` id |
| `removed-present` | refused | a removed id that the file also defines |
| `phrase` | refused | `and/or`, `etc`, `TBD`, `as appropriate` or `if possible` |
| `vague` | warning | `some`, `about`, `fast` or `easy` |
| `identifier` | warning | a backticked span holding `_`, `(`, `/` or `.` |
| `goal-number` | warning | a goal with no digit |
| `history-missing` | refused | an id of the log that is neither in the file nor on a removed line |
| `history-removed-line` | refused | an id the log lists as removed whose removed line is gone |
| `history-reused` | refused | an id the log lists as removed, or a sentence of such a group, defined in the file again |

Given a proposals log, `answered` also refuses an answer line, one finding a line, placed on the line and naming the proposal; a line the rule refused already for `taken as` an id the file does not define gets no second one:

| the line | refused when | the finding says |
|---|---|---|
| any | the log holds no line of the proposal | `` P9 is not in the proposals log `` |
| any | the log holds the proposal closed `removed` | `` P4 is closed `removed`: no answer line is given for it `` |
| any | the log holds it closed, and the line does not give the close's answer: the same word, `as` and `text` | `` P2 is closed `answered` with another answer: give its answer or drop the line `` |
| any | the first line of the history input above the revision of its record that answers it gives another answer; a line at or below that revision is no answer to it | `` P2 is answered at revision 2 by `<answer>`: give that answer or drop the line `` |
| `taken` | the proposal has no proposed sentence | `` P4 has no proposed sentence to take: write `answered` `` |
| `taken` | it names no id | `` P3 names no id to take its sentence: write `taken as <sentence>` for a new sentence, or `answered` `` |
| `taken` | it names an id the file does not define | `` P1 names R1.2, which the file does not define: write `answered` `` |
| `taken` | an id it names has a digest that is not the proposed sentence's | `` R1.2's text is not the proposed sentence of P1: write `answered` `` |
| `taken as S` | the proposal names an id | `` P1 names R1.2, so it is not `taken as` a new sentence: write `taken` or `answered` `` |
| `taken as S` | a line of the history input holds S | `` P3 is taken as R1.1, which revision 1 holds: `taken as` names a new sentence `` |

A line that gives the same answer as the close, or as the first line of the history input that answers the proposal, passes with no other check, so it may stay in the file after the proposal closes. `taken` of a proposal that names one id is the same answer as a close `taken` `as` that id. `answered` and `declined` of an open proposal pass.

## Carrying reqlint.py

A product-side repository may run the lint without this tool. Copy `plugin/lib/reqlint.py` of a release into the repository, and the line of `plugin/lib/reqlint.sha256` beside it, with the path in the line changed to where the copy stands. `shasum -a 256 -c reqlint.sha256` then proves the copy is the release's file, byte for byte; a check can run it before the lint. To move to a later release, copy both files again.

`reqlint.py --version` prints `reqlint requirements/1`: the format the copy reads, not a release number. Two copies are told apart by their sums. The copy imports nothing but the standard library, writes nothing, and runs as `/usr/bin/python3 reqlint.py <file> [--history <log>] [--proposals <log>] [--json]`.

## The intake

`agentik spec intake <file> [--dry-run] [--json]` takes a revision a person marked ready into the repository: it freezes the file as a copy, appends one line to the file's intake log, closes each proposal of the key's proposals log that an intake line answers, and prints the delta against the last revision taken in. It runs no model, no git command but the one that finds the records holder, and commits nothing: the caller commits what it wrote.

### The folder

The folder `requirements/` is at the top of the records holder: the git checkout that holds the repository's working records, which is the checkout itself, or the checkout that holds the folder its local git setting `agentik.records` names.

```
requirements/
  loans.md               the live file of key `loans`; the product side alone writes it
  loans/1.md             the frozen copy of revision 1, the live file's bytes
  loans/2.md             the frozen copy of revision 2
  loans/intake.jsonl     the intake log, one line a revision taken in, the oldest first
  loans/proposals.jsonl  the proposals log, where the key has one (see spec-proposals.md)
```

### What the intake refuses

The checks run in this order, and a refused run writes nothing but the closes the intake log owes (see [The closes](#the-closes)).

| exit | refused when |
|---|---|
| 2 | a bad argument |
| 2 | the folder that holds the file is in no git checkout, or the checkout's records setting is set and does not resolve, or names a folder in no checkout |
| 2 | the file cannot be read or is not UTF-8 |
| 2 | the front matter names no `key`, or one not of lower-case letters, digits and `-`: the place step refuses it, so the lint's finding on `key` is never shown |
| 2 | the file is not `requirements/<key>.md` of that records holder, `<key>` the front matter's: the same file, under that name as the folder lists it, byte for byte, so a name in another case or a hard link under another name is refused; the message names the path expected |
| 2 | the live file, the folder `requirements/<key>/`, the log or the proposals log leads out of the requirements folder through a link, or the frozen copy's path is a link |
| 2 | the log cannot be read as the lint reads a log, or its last line has no newline |
| 2 | the proposals log, where it is present, cannot be read or the store's reader refuses it (a link to no file and a folder among them); the message names the path and the line |
| 2 | the closes the intake log owes cannot be appended: `<key>: the closes of P<n> ... that the intake log owes are not written, and nothing is taken in: <why>` |
| 1 | the lint, run with the log as its history and the proposals log, where present, as its proposals input, refuses the file; its findings are printed as the lint prints them |
| 1 | the status is `draft` |
| 1 | the revision is not above the revision of the log's last line |

A refusal of exit 1 for a draft or a revision prints one line, `intake: <file>: <reason>`, after a `closed:` line for each close it wrote first. A refusal of exit 2 prints one line on stderr; with `--json`, also the error object on stdout, as the lint's.

### What the intake writes

Where nothing is refused, the intake makes the folder `requirements/<key>/` where it is absent, writes the live file's bytes, the same bytes the lint read, as `requirements/<key>/<revision>.md` (a temp file in that folder, then renamed), then appends one line to `requirements/<key>/intake.jsonl` in one write. The line is the last write and the only one that counts: a run stopped after the copy and before the line leaves a copy with no line, and the next run writes the copy again and then the line. Before it writes the copy, it removes the temp files that an earlier run stopped before its rename left in that folder. The live file is only read. No path of the intake leaves the requirements folder: it reads and writes there alone, and a link that would lead it out is refused, as the table says. `--dry-run` runs every check and prints the delta and the closes, and writes nothing.

### The closes

Where the key has a proposals log, the intake reads it by the store's reader (see [spec-proposals.md](spec-proposals.md#reading-the-log)) and gives it to the lint. After its own log line it appends to that log, in one write, the closes the intake log owes, in the proposals' order: each open proposal that the `answered` of an intake line names takes the answer of the earliest such line above the record's revision, with that line's revision and date; else each open proposal with ids, every one of them removed, closes `removed` at the revision of the line that removed the last of them. `taken as S` writes `as` S; `taken` writes `as` where the proposal names one id; `answered` and `declined` write `text`. The closes are read from the intake log alone, so the log line stays the write that counts: every run that is no `--dry-run`, one it then refuses included, first writes the closes the intake log owes, after the log's reads and before the lint, so the same command run again writes them with no new revision, and the next revision's intake writes them too. The append holds the proposals log's exclusive `flock` and reads the log again under it, so no close is written twice. Where the append after the log line fails, the exit is 2 and one line on stderr says that the revision is taken in, names the closes not written and why, and names the command to run again, `agentik spec intake <file>`, which writes them. A key with no proposals log is read and written as before, and its output holds no close.

### The log line

A log is zero bytes, or lines each ended by one newline; the intake never writes a blank line and never appends to a log whose last line has no newline. A line is one JSON object of the fields under [The history input](#the-history-input), its keys in sorted order, no space after a `,` or a `:`, every character outside ASCII written as itself in UTF-8, then one newline. Its `date` is the local date of the intake, and its `ids`, `groups`, `questions`, `removed` and `answered` are what the lint's `--json` prints for the file.

### The delta

The delta reads each id against the log; a digest only tells a reworded id from an unchanged one. Each goal, non-goal, sentence and quality the file defines, in file order, and then each id of a `## Removed` line that no earlier log line holds, has one class, the first of these that applies:

| class | the id |
|---|---|
| `removed` | has a `## Removed` line and is not already removed; a removed group reads `removed` for its own id and for each of its sentences an earlier line's `ids` holds and that is not already removed, in number order after it |
| `added` | is in no log line's `ids` |
| `reworded` | has a digest other than the last line's |
| `group changed` | is a sentence whose group's digest differs from the last line's, as when its priority is raised |
| `held` | is named by an open question, or its group is |
| `released` | was named by a question of the last line, itself or its group, and is named by none now |
| `unchanged` | none of these |

An id reads `removed` at one revision alone: the ids already removed are those of every earlier log line's `removed`, with each sentence an earlier line's `ids` holds of a group among them, so a later `## Removed` line for a sentence of a removed group has no class, and a sentence removed by its own line is not printed again when its group is removed. A group's own id has a class only when it is removed. At a first intake every id the file defines is `added`. A sentence that a question names and that is also reworded reads `reworded`; the `held` list of `--json` names every id a question holds now, whatever its class.

The plain output is one line for each class that has ids, in the order of the table, `<class>: <id> <id> ...`, then one line a close written, `closed: <id> <word>`, then one closing line, `intake: <key> revision <n> taken in (last <m>): <copy>`, with `none` for no last revision and `would be taken in` under `--dry-run`. `<copy>` is relative to the working folder where it lies under it. A passing intake shows none of the lint's warnings, in plain output or in `--json`; `agentik spec lint` shows them. `--json` prints one object, schema `agentik.spec.intake/1`: `schema`, `ok`, `tool`, then `key`, `revision`, `previous` (the last revision, or null), `written` (false under `--dry-run`), `copy` and `log` (absolute paths), `delta` (each of the seven classes to its ids, an empty list where it has none), `held` and `answered`, and, where the key has a proposals log, `closed`: each close written, or under `--dry-run` each it would write, as the log's object. A refusal of exit 1 prints the same object with `written` false, `delta`, `held` and `answered` null, and `refused` (`lint`, `draft` or `revision`), and, for `lint`, the lint's `findings`, and `closed` as above; in plain output the `closed:` lines come before the refusal's lines; where the revision cannot be read, `revision` and `copy` are null too.

### A worked example of three revisions

Revision 1 is [examples/queue.md](examples/queue.md) as it stands, taken in with [the example's proposals log](examples/queue/proposals.jsonl) copied to `requirements/queue/proposals.jsonl`, where the intake reads it, since its `## Answered` line names P3. Every id it defines is `added`, and its removed line, which no earlier log line holds, is `removed`:

```
removed: R11.4
added: G1 G2 N1 N2 R12.1 R12.2 R12.3 Q1
intake: queue revision 1 taken in (last none): requirements/queue/1.md
```

Revision 2 rewords R12.1, adds R12.4, answers the open question on Q1, which leaves `## Open questions`, and drops the answer line of P3, which stays open, as in [spec-allocation.md](spec-allocation.md#a-worked-example-of-three-revisions):

```
added: R12.4
reworded: R12.1
released: Q1
unchanged: G1 G2 N1 N2 R12.2 R12.3
intake: queue revision 2 taken in (last 1): requirements/queue/2.md
```

Revision 3 takes G2 out with the line `- G2: <reason>` under `## Removed`, changes the numbers of R12's example, which changes R12's digest, and asks a new question on N1:

```
removed: G2
group changed: R12.1 R12.2 R12.3 R12.4
held: N1
unchanged: G1 N2 Q1
intake: queue revision 3 taken in (last 2): requirements/queue/3.md
```

A revision 4 that keeps the removed line of G2 shows no class for G2 again.

## Revisions that wait: `status --check`

`agentik spec status --check [--json] [--repo DIR]` finds the records holder from the working folder, or from `DIR` where `--repo DIR` is given, and reads each `requirements/*.md` there, in name order: its front matter up to the closing `---` and no further, and at most 64 KB of the file, and the last line of its intake log. A file whose status is `ready` and whose revision is above the log's last, or that has no log line, is one line:

```
spec: loans revision 2 is ready and not taken in (last 1); run: agentik spec intake requirements/loans.md
```

The path after `run:` is quoted for a shell, as the standard library's `shlex.quote` quotes, where it holds a character outside letters, digits and `/._-`. A draft and a revision already taken in print nothing. A file whose front matter cannot be read or is not closed inside 64 KB, or that is not the file the intake takes for its key, is one line `spec: <path>: front matter unreadable`. A file whose log is not zero bytes and does not end in exactly one newline, or whose last line is blank or no object of the log's format, is one line `spec: <path>: intake log unreadable`: the intake refuses that log too. A folder, or a link that leaves the requirements folder, is skipped. With no records holder or no requirements folder it prints nothing. It writes nothing and exits 0 whatever it prints, so it never fails a caller; `status` without `--check` gives each id's state ([spec-status.md](spec-status.md)). `--json` prints one object, schema `agentik.spec.status-check/1`, with `waiting` (each `key`, `revision`, `last` as a number or null, and `path`) and `unreadable` (the paths), the paths absolute and never quoted. A path in a line is relative to the working folder where it lies under it, else absolute; with `--repo DIR` it is made from `DIR` in place of the working folder, so each line is the one a run inside `DIR` prints. `--repo` given twice or with no value, or a `DIR` that is no folder or in no git checkout, is exit 2 on one line, as [spec-status.md](spec-status.md) states it.
