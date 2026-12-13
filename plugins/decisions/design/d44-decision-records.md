---
status: draft
updated: 2026-12-07
owner: the owner
audience: the owner, agent
---
# d44: decision records, format 2

This design comes before any code and is written for the owner. Section 14 holds his eleven questions and his answers of 2026-12-07; none is open. Section 5 was rewritten on his first reply to question 4. Two refuter rounds are done. The first found eleven blocking findings, and section 15 says how this text resolves each; the second read the rewritten section 5 alone and found seven, resolved in section 16. Every example is made up: `spoold` is an invented print-queue daemon and `spool` its CLI.

## 0. The result

Format 2 splits today's one hand-edited `DECISIONS.md` into three things with one writer each.

- **The decision log** is a directory of architecture decision records (ADRs), one file per decision, frozen when the owner accepts it. No verb compacts it.
- **The live view** is `DECISIONS.md`, generated from the log: the decision statements in force and nothing else. No session and no person edits it.
- **The preferences** are `PREFERENCES.md`: edited prose, one short paragraph per preference, each stating which of two reasonable choices the owner prefers, why, where it applies and where it yields. A session reads the file when it designs. No check enforces it and no review cites it.

A decision statement is one sentence with one RFC 2119 keyword. A statement leaves the live view only when an accepted ADR names it. Acceptance tests are Gherkin `.feature` files that each repo owns; their tags cite statements, and no statement names a test. A ledger opts in with `format: 2` in its front matter, and every other ledger behaves as today.

The claims of sections 3 to 6 run as asserts in a probe, `PROBE-2026-12-07-d44/fold.py` in this repo's working records: claims K1 to K7, and `prefs.py` beside it runs section 5's, K8 to K11. Three reports beside it back sections 6 and 8: a conformance run of the Gherkin reader, a survey of what each runner writes, and a map of where today's code assumes format 1.

## 1. Requirements and terms

The design answers five groups of requirements, cited below by letter.

| group | requirement |
|---|---|
| A | Two layers. Preferences are soft and guide a design; decisions are precise and bind. A remark becomes a decision only when a design turns it into a statement and the owner accepts it. |
| B | Every decision is an ADR. Its decision is stated in RFC 2119 sentences that name the mechanism, and it names no test. |
| C | All history is kept in a log that only grows. Sessions load a small view of what is in force. No edit can lose a decision, and what loads on every turn keeps working. |
| D | Milestones have acceptance tests, written in Gherkin, that cite decisions. For any decision the tool can list the tests that prove it; a reversal reappears as a test of the milestone that follows it; no runner is assumed. |
| E | Wording costs the owner one word per batch. A question may be put in broad terms, and the flow closes by listing the precise statements it recorded. Text for him expands each session code. |

| term | meaning |
|---|---|
| ADR | one decision's record: context, decision, consequences, status. Number `N`. |
| statement | one normative sentence of an ADR's decision, identifier `N.K`. The unit that is in force, cited and removed. |
| decision log | the ADR files and `decisions/log.jsonl`. Append-only. |
| live view | `DECISIONS.md`: a projection of the log, the statements in force by area. |
| preference | one short paragraph of `PREFERENCES.md`: which of two reasonable choices the owner prefers, why, where it applies and where it yields. Identifier `P<n>`. |
| milestone | a numbered project state. Its acceptance tests are the tests tagged with its number. |
| test | a Gherkin scenario, or one examples table of a scenario outline, in a repo's `.feature` files. |

## 2. Files

All but the last sit beside the ledger; for a repo that keeps its working records outside its clone, that is the records folder.

```
DECISIONS.md                    the live view, generated
decisions/0009-admin-socket.md  an ADR that left draft: accepted, superseded, rejected or imported
decisions/proposed/0012-*.md    a draft, edited freely
decisions/log.jsonl             one line per event, with the ADR file's SHA-256
decisions/answered.md           the owner's answers that made no decision, appended
decisions/archive/              a migrated format-1 ledger and its answered lines, verbatim
PREFERENCES.md                  optional, generated; beside the question file
preferences/log.jsonl           one line per `prefer` event, the source of PREFERENCES.md
preferences/candidates.md       preferences inferred once, not yet put to the owner
OPEN-QUESTIONS.md               the question file, as today
features/*.feature              Gherkin, in a repo with acceptance tests; owned by that repo, never written by the tool
```

## 3. The ADR and its statements (group B)

An ADR has flat `key: value` front matter, a title line and three sections: `## Context`, `## Decision` and `## Consequences`. The statuses are `proposed`, `accepted`, `superseded`, `rejected`, and `imported` (section 9).

```markdown
---
adr: 9
title: Diagnostics go through the admin socket
status: accepted
area: Transport
date: 2027-02-14
source: the owner's answer to question 9
drawn-from: P1
---
# ADR 9: Diagnostics go through the admin socket

## Context
ADR 3 allowed an unauthenticated TCP listener for job dumps while the daemon had no
operator identity. The admin socket of ADR 7 now gives one. Options considered: keep the
listener behind a token; move dumps to the admin socket (chosen); drop dumps.

## Decision
- 9.1 `spoold` MUST serve `Diag.Dump` only on the Unix socket `admin.sock`, to a peer whose UID is in `admin_uids`, and refuse any other peer with `not_admin`.
- retires 3.1
- retires 3.2 (unbuilt)

## Consequences
An operator on another host needs a shell on the server to read a dump.
```

Each line of `## Decision` is one operation.

| line | effect |
|---|---|
| `- N.K sentence` | adds statement `N.K` |
| `- N.K sentence (rewords A.B)` | adds `N.K` and removes `A.B`; the meaning is unchanged, and a citation of `A.B` resolves to `N.K` |
| `- N.K sentence (replaces A.B)` | adds `N.K` and removes `A.B`; the meaning changed, and a reversal is owed (section 6) |
| `- retires A.B` | removes `A.B`; a reversal is owed, unless the line ends `(unbuilt)` |

`accept` runs a precision check on each statement. Code spans and quoted text are set aside first, so a statement may name `test_mode` or quote a keyword.

- **Refused:** not exactly one of `MUST`, `MUST NOT`, `SHOULD`, `SHOULD NOT`, `MAY` in capitals; a `verified by` or `verified:` clause; a term the repo's vocabulary file retires.
- **Warned, beside the statement in the batch:** no code-spanned identifier; a date (history belongs in `## Context`, unless the date is the rule's own condition); an identifier shaped like a test name; more than one sentence.

The check removes mechanical failures. It cannot decide that a sentence is precise: "`spoold` SHOULD keep things simple" passes it. The batch of section 7 puts each statement, with its warnings, in front of the owner, and that reading is the gate.

How large an ADR is. An ADR records one decision in one area, and its `## Decision` holds as many statements as that decision needs. The example above holds one. A converted entry of today's ledgers holds more: across the 36 ledgers surveyed, a ledger's median entry runs 2 to 8 sentences and 424 to 1,382 bytes, and the largest entries reach 41 sentences and 6,918 bytes. With its context and consequences a typical ADR is then 1 to 3 KB, a file a reader opens whole. No count is refused. `accept` warns when an ADR passes 12 statements or 4,096 bytes and suggests a split, which is right when its statements answer more than one question; each statement is still cited, reworded and retired by itself, whichever ADR holds it.

An ADR may carry `proof: none` when its statements have no executable form, such as who may push. Its status is derived: `superseded` once none of its statements is in force, and the tool alone rewrites that one front-matter line. The digest covers the whole file but that line, so a change of `area` or `proof` after acceptance fails the lint; an ADR moves to another area by a new ADR that rewords its statements.

## 4. The log and the live view (group C)

`accept N` does three writes under one lock, all or none: it moves the draft out of `proposed/`, appends one line to `decisions/log.jsonl`, and renders.

```
{"event":"accept","adr":9,"date":"2027-02-14","digest":"sha256:5d1c…","adds":["9.1"],"retires":["3.1","3.2"],"source":"the owner's answer to question 9"}
```

The live view is the set of statements added by logged ADRs minus the set they removed. A statement can be removed once, so the result does not depend on read order (claim K1). The file keeps today's headings, `## In force` and one `###` per area, because other tools of the suite look for them. After ADR 9 its `Transport` area reads:

```markdown
### Transport
- 9.1 `spoold` MUST serve `Diag.Dump` only on the Unix socket `admin.sock`, to a peer whose UID is in `admin_uids`, and refuse any other peer with `not_admin`.
```

Nothing about the TCP listener remains. `agentik decisions log 3.1` prints its history on demand: added by ADR 3 with its context, retired by ADR 9 with its context.

The lint holds five invariants of the ledger, in `render --check` and before every write; a sixth, I6, is the preferences file's (section 5):

- **I1.** An ADR outside `proposed/` has one digest in force: that of its `accept` or `reject` line, or of its `import` line until its one `convert` line. Its file has that digest. Any other second digest line for an ADR fails.
- **I2.** Every ADR file outside `proposed/` has such a line, and every such line has its file.
- **I3.** A statement identifier belongs to its ADR and is used once. A number is taken once across the ADRs of every folder, the question file, the answered lines and the archive.
- **I4.** A statement is removed at most once, by another ADR, and was in force when that ADR was accepted. The one exception is `convert`, which removes an imported ADR's own `N.0` (section 9).
- **I5.** `DECISIONS.md` and each generated block equal their render.

What this closes, and what it does not. A hand edit of `DECISIONS.md` fails I5, and the next render overwrites it. An edited, moved or deleted ADR fails I1 or I2, and so does a second log line written to cover an edit (claim K3). The lint cannot see a hand edit that changes an ADR and its own log line together, or deletes both. Those take two coordinated edits of gated files, and git keeps what they remove. Where the edit-gate plugin is installed, it refuses each of these edits at the tool call.

Two checkouts. `accept`, `reject`, `convert`, `milestone accept` and every number allocation run only in the main working tree, on the branch the ledger's front matter names (`branch:`, default `main`); elsewhere they exit 2. A draft may be written anywhere, and `propose --renumber` gives it a free number after a merge. `init` and `migrate` set `decisions/log.jsonl merge=union`, so appends from two clones merge. If two clones still accept the same number, I3 fails after the merge; `renumber N --to M` repairs one of them as a logged event with both digests.

What stays loaded on every turn:

| mechanism | format 2 |
|---|---|
| the generated block in `CLAUDE.md` and `AGENTS.md` | same markers and ceilings. It holds the statements of the area `Every session` verbatim, then one line per other ADR in force, `- N Title (area)`. |
| `render --scope tree` | the same, from the area `Every session of the tree`. |
| `render --check`, `--ceiling` | the same, plus I1 to I5, and I6 of section 5 where a preferences file exists. `render` takes the write lock, since it now writes `DECISIONS.md`. |
| edit gates | `render`, `accept` and `prefer` list `DECISIONS.md`, `decisions/log.jsonl`, `decisions/answered.md`, `PREFERENCES.md`, `preferences/log.jsonl`, and the patterns `decisions/[0-9]*.md` and `decisions/archive/*`. The list writer gains pattern lines; it writes literal paths today. Drafts stay open, and `.feature` files are the repo's. |
| the `instruct` skill | keeps its steps, its preview and its commit subject. One step is added first: classify the owner's word (section 5). An entry change becomes a draft ADR and `accept --preview`. |
| `show`, `find` | `show N` prints ADR N's statements in force and follows each rewording to the statement that took its place; `show --area A` prints an area; `show N --full` adds the other sections; `find --log` reads every ADR and the archive. |

A session never loads history: the block on every turn, `show --area` before it touches an area, and `log` or `show --full` only to learn why.

## 5. Preferences (group A)

`PREFERENCES.md` is optional. It sits where the ledger's question file sits, so for a repo that keeps its working records outside its clone it is in the records folder, with a folder `preferences/` beside it for its own log. `prefs` and `prefer` are format-2 verbs. It is edited prose: it states what the owner prefers as a designer would explain it to a colleague, and holds no quotation and no date of a remark. Two research reports in this repo's working records back this section, one on written formats and one on elicitation; the last paragraph says what they leave open.

```markdown
---
revised: 2027-01-10
---
# Preferences

Guidance for design work, not rules. A design may depart from a paragraph below when its
ADR names the paragraph in `departs-from` and gives the reason. What binds is in
`DECISIONS.md`.

## State and moving parts

**P1. Files before a service.** `spoold` keeps its state in plain files under one
directory, even over an embedded database or a second daemon, because an operator can
read, back up and repair a file with tools already on the host. This covers queue state,
job metadata and history. It yields when several hosts write one queue at once.

**P2. Flags before a configuration language.** A new setting is one flag with a default,
even over a section of a configuration file, because every key becomes an interface to
keep. This covers the daemon and the CLI. It yields when a setting differs per printer
and the printers number in the dozens.
```

The unit is one paragraph, with the identifier `P<n>` and a title. It holds four things, and the tool prints them as a checklist beside every draft:

1. the choice, as "X even over Y", where Y is something a reasonable designer would pick;
2. the reason;
3. where it applies;
4. where it yields, as a concrete case.

A paragraph with no Y or no yielding case excludes nothing, and is not written: "`spoold` stays simple" names no alternative. The paragraphs sit in three to five themed sections. The form follows published practice: tenets and "even over" statements for the choice, architecture principles for the reason and the scope, and guideline identifiers that a record can cite.

The lint, in `prefs --lint` and `render --check`:

- **Refused, by `prefer` before it writes:** a reused identifier; an RFC 2119 keyword in capitals, with code spans and quoted text set aside as in section 3. The last keeps the two layers apart, and model vendors report that emphasis makes a model over-apply a guideline.
- **Warned:** a paragraph past 120 words; one without the words `even over`; a file past 15 preferences or 8 KB. Adherence falls as a file of guidance grows, so a sixteenth preference is a reason to merge or retire one.

The file is generated, as `DECISIONS.md` is. `prefer` appends one line to `preferences/log.jsonl`, on wording the owner confirmed, and renders the file from that log:

```
{"event":"prefer","id":"P1","kind":"add","date":"2027-01-10","section":"State and moving parts","title":"Files before a service","text":"`spoold` keeps its state in plain files …","source":"survey item 1"}
```

| kind | the line holds | effect on the file |
|---|---|---|
| `add` | `section`, `title`, `text`; `replaces` when it takes the place of a preference of a file above | a new paragraph |
| `reword` | any of `section`, `title`, `text`; the choice stands | the paragraph changes, or moves to another section |
| `reverse` | `title`, `text`; the other side now holds | the paragraph changes, and question 5's list is printed |
| `retire` | nothing more | the paragraph goes; its identifier is never issued again |
| `confirm` | nothing more | no paragraph changes; the count of departures starts again |

The owner added `confirm` in an answer of 2026-12-08: an answer that keeps a preference as worded is recorded as its own line. After a `confirm`, a departure counts only when its ADR is dated after the confirm's date; after a line of any other kind, an ADR dated on or after that line's date counts.

The render is fixed: the front matter's `revised:` is the date of the last line, the preamble is the tool's own text, the sections come in the order the log first names them, and the paragraphs in a section come in the order of their identifiers; a section with no paragraph in force is not written. The log therefore holds every earlier wording, in the earlier lines, and no line needs a copy of the text it replaces. A sixth invariant, I6, holds where the file exists: `PREFERENCES.md` equals its render from the log. A hand edit of a paragraph, a heading or the preamble fails it, and the next render overwrites it. `source` is a pointer: a survey item, a question number or a date. The log stores no remark of the owner. A paragraph is short, with a warning past 120 words, so its text in a JSON string stays readable; this is the reverse of question 1's choice for an ADR, whose context is long prose.

Identifiers. Each preferences file numbers its own preferences from `P1`, outside the ledger's numbers (I3 does not count them). A bare `P1` means the file of the ledger where it is written. A preference of a file above is always written with its file: `user:P4` or `tree:P4`, in an ADR's `drawn-from`, in a `replaces` and in prose. Which statements were drawn from a preference is a view, `prefs --drawn P1`, computed from each ADR's `drawn-from` key, so the files cannot drift. The view reads one ledger, the one the command runs on. After a reversal of `user:P4`, `prefs --drawn user:P4` is run in each repo to list that repo's statements; the tool prints that sentence and does not search other repos.

**First capture.** `init` writes no preferences file. The skill `/decisions:preferences` builds one in three steps, about 15 minutes of the person's time. Only the person starts it, by typing its name, and the session it starts does nothing else. That session is an interview: it asks in several rounds, each built on the answers of the one before, and its survey items carry no recommended option, since a recommendation would steer the answer it is there to record. Both depart from rules that hold for every other session: one batch of questions per session (section 7), and the four-part check on a question to the owner, which refuses one with no recommendation (section 11). The owner accepted both in his answer to question 10.

1. **Read what exists.** The session reads, in order of how deliberate each is: decision records that name a rejected alternative, the person's corrections of a session's output, review comments that ask for a change, and free remarks. Only a choice between alternatives counts; an adjective such as "simple" is no evidence. A candidate that is inferred needs two independent occurrences, in different sessions and different weeks. It is worded at the narrowest scope its occurrences support, and an occurrence against it becomes its yielding case. Candidates are ordered by their count of occurrences, never by the session's own confidence, and a pass holds at most eight.
2. **Ask about the axes that are left.** A survey of at most 12 items, one per axis, four to a screen, then a last screen of four. Each item is a concrete situation in the person's own project, with two or three good designs as options and "it depends on" as the last; no item asks for agreement with a sentence or about a value in the abstract. The last screen asks the reason behind two of the answers and repeats two axes in another situation. An axis answered differently the second time is written as a condition, or left out. The axes ship as a file of the plugin that a tree may replace: twelve design choices, such as files or a service, flags or a configuration language, own code or a dependency, stop on failure or continue degraded. They are this design's refinement of the ISO/IEC 25010 quality characteristics, made the way ATAM refines a utility tree into scenarios.
3. **Draft and confirm once.** The session writes one paragraph per axis that has a stable answer and groups them. The person sees the whole draft, four paragraphs to a screen, each with keep (the recommended option), reword, too strong or drop. A candidate of step 1 shows where and when its occurrences were. Only a kept or reworded paragraph is written, and nothing inferred is ever written unconfirmed.

**Later remarks.** The `instruct` skill handles the owner's word in this order, as its first step:

1. **Classify.** A precise, standing rule goes to a draft ADR. A one-off instruction goes to the answered lines. Anything else is a soft remark.
2. **Try to make it precise.** "Startup should feel instant" has been said three times, each time about the daemon. The session drafts `spoold MUST accept a connection on admin.sock within 2 s of start` for the batch. Where his messages do not agree, it puts two or three concrete readings to him in the batch. What cannot be made precise goes on as a preference.
3. **Agrees.** "Don't make me run a server to read history" agrees with P1. The session cites P1 and works on; nothing is written, and repetition does not strengthen a preference.
4. **Refines.** "A cache may live in memory" narrows P1. The session drafts a rewording of P1 with the added scope or yielding case, for the batch.
5. **New.** A stated preference, "operators should not have to learn a configuration language", is drafted as a paragraph for the batch. A preference inferred from one choice is noted in `preferences/candidates.md`, a file any tool may edit, with a pointer to the occurrence. It is put to him at its second occurrence, in another session.
6. **Contradicts.** "Put the job history in SQLite" goes against P1. Before it changes anything, the session names P1 and the statements drawn from it, then asks one question with three options: this case only, P1 with an exception, or the other side now holds. The first gives the ADR that departs the front-matter key `departs-from: P1`, inside its digest as `drawn-from` is, and its context says why; P1 stands. The second is a rewording that adds a yielding case. The third is a reversal: the tool lists the statements in force drawn from P1, each stays in force, and one question offers to keep all or to revisit named ones, each revisit a draft ADR (question 5). One contradiction puts the question and changes nothing by itself.

When two accepted ADRs carry `departs-from: P1` and are dated on or after P1's last log line, the next batch asks about P1 again, as one question with the two departures beside it. The count is this design's judgment. Nothing is asked again on a calendar.

**Use.** A session prints the effective set with `prefs` when it starts a design, and not on every turn: published measurements show a model following a preference less the longer it has sat in context and as the count of instructions rises, and applying a stored preference to tasks it does not concern. No preference binds by itself. It reaches the ledger when a design turns it into a statement and the owner accepts that statement: ADR 4 carries `drawn-from: P1` and the statement `4.1 spoold MUST store each queued job as one file under queue/`. Reviews cite 4.1, never P1. A design may also carry `departs-from`, as above. Where two preferences conflict in a design, whichever files they are in, the design puts the choice to the owner in its batch, and his answer adds a yielding case to one of them (question 11).

The hierarchy: a preferences file may belong to each of three ledgers, the user's, the tree's and the repo's (question 4, answered so). No verb reads more than one ledger today, so `prefs` finds the two above the repo's from files that already name them: the generated block of the user's `CLAUDE.md` names the user's ledger, and the generated block of a parent folder's `CLAUDE.md` names the tree's. `prefs` prints the effective set, each preference with its file. A nearer file adds preferences. It replaces one of a file above only by an `add` whose `replaces` names it, which the render shows in the title line: `**P5. Structured logs (in place of user:P4).**`. Position in the hierarchy settles nothing else: a repo's preference and a user's that conflict, neither naming the other, are a case for question 11.

These mechanisms run as asserts in `prefs.py`, beside the probe of section 0: claims K8 (the render and I6), K9 (the refusals and warnings), K10 (`prefs --drawn` with a bare and a qualified identifier) and K11 (the count of departures).

What the research leaves open. No source compares short paragraphs with labelled fields for a model that reads soft guidance; the paragraph bound is short for that reason, and the owner chose paragraphs in question 9. No source measures how stable one engineer's design preferences are between two askings; the repeated items of step 2 are the only check. The two-occurrence threshold, the cap of 15, the bound of 120 words, the count of 12 items and the count of two departures are judgments.

## 6. Milestones and acceptance tests in Gherkin (group D)

The owner chose Gherkin for the acceptance tests of a milestone. A `.feature` file is executed by a runner in the repo's own language; the tool needs only the file's tags.

| piece | owner |
|---|---|
| the log and the live view | the tool |
| `.feature` files, in a folder the repo names (default `features/`) | the repo |
| step definitions and the test runner | the repo; the tool never runs either |
| a result file from one run | the run; an optional input to the tool |

Six tag forms carry the links. Each name is a setting in the ledger's front matter, with these defaults:

| tag | meaning |
|---|---|
| `@adr-9.1` | the test proves statement 9.1, or the statement that reworded it |
| `@adr-9` | the same, for every statement ADR 9 ever added |
| `@milestone-2` | milestone 2 added the test; the tag is kept afterwards, and the test keeps running as a regression test |
| `@reverses-adr-3.1` | the test shows that what the removed statement 3.1 required no longer happens; `@reverses-adr-3` names every removed statement of ADR 3 |
| `@pending` | decided and not yet built |
| `@manual` | checked by a person |

A test is a plain scenario, keyed by the line of its keyword, or one `Examples` table of an outline, keyed by the line of that keyword. A table carries the tags of its feature, its rule, its outline and itself, and no other table's; it passes when each of its rows passed.

```gherkin
@milestone-2
Feature: Diagnostics for operators

  @adr-9.1
  Rule: Only an administrator's UID reads a job dump

    Scenario: A UID outside the list is refused
      Given spoold runs with admin_uids holding 501
      When UID 502 requests Diag.Dump on admin.sock
      Then the reply is the error "not_admin"

  @adr-9 @reverses-adr-3.1
  Rule: No TCP listener serves diagnostics

    Scenario: A configuration that names the old listener
      When spoold loads a configuration holding debug_listen
      Then it exits 2 and names the key
```

Exit statuses, error codes and messages are stated in the steps, which keeps each statement to one sentence. Unit tests carry no tag.

**Two views**, computed on demand by `agentik decisions trace` and stored nowhere:

- By milestone: milestone M's acceptance tests are the tests tagged `@milestone-M`, and the statements they cite are what M delivers.
- By statement: set beside the live view, the whole suite shows which statements in force have a passing test today.

| a statement is | when |
|---|---|
| `proven` | at least one test citing it passed in the result file, and none failed |
| `contradicted` | a test citing it failed |
| `pending` | every test citing it is `@pending` |
| `uncited` | no test cites it; listed apart when its ADR says `proof: none` |

Without a result file, `proven` and `contradicted` both read `cited`. A test is `anchored` when a citation of it resolves to a statement in force or it reverses a removed one; `stale` when a citation resolves to nothing in force and the test does not reverse it; `free` when it cites nothing.

```
9.1   proven     features/diag.feature:7, :15
4.1   uncited
3.1   retired by ADR 9; reversed by features/diag.feature:15
stale: features/dumps.feature:4 cites 3.1
```

**At a milestone:**

1. `milestone open 2 --title T` logs the milestone, then prints each statement added and each removed since the last acceptance. With `--skeleton` it prints one tagged `Rule` per added statement and per reversal owed. It lists the stale tests; each is removed, or rewritten to show the old behaviour gone and tagged `@reverses-adr-`. A reversed decision reaches the following milestone's tests through this step.
2. `trace --lint PATH` parses and runs nothing; a repo adds it to its own `make check`. It fails on a tag that names no ADR, no statement or no milestone, and on `@reverses-adr-` naming a statement still in force. A stale test is a warning here.
3. `milestone accept 2 --source S [--results FILE...] [--manual WHO]` reads every folder the ledger's `features:` key lists. A ledger that binds several repos is accepted once, over all of them; no member accepts alone. It refuses while:
   - a test of the milestone did not pass, unless it is `@pending`, or `@manual` and `--manual` is given;
   - any test is stale;
   - a statement removed since the previous acceptance has no reversing test that passed, or that is `@manual` under `--manual` (question 3);
   - a `.feature` file it read is modified or untracked in git.

   Then it appends one event: the milestone, the date, each folder's commit, one digest over the files read, and the log's length. From that event, `log` reconstructs what was in force and what was proven when milestone 2 was accepted.

In the example, ADR 9 retired 3.1 after milestone 1. `milestone open 2` listed `features/dumps.feature:4` as stale and printed the second rule's skeleton. Acceptance was refused until that test was deleted and the reversing one passed (claim K5). Statement 3.2 was marked `(unbuilt)` and owed nothing.

A product that already exists starts at milestone 0: features for the behaviour worth agreeing on, citing the imported ADRs on best effort. Removals before the first acceptance owe nothing. In a ledger that binds several repos, each member runs `trace --lint --ledger PATH` on its own folder.

**No runner is assumed:**

- The tool reads a subset of Gherkin with the standard library: English keywords; `Feature` and its synonyms, `Rule`, `Background`, `Scenario` or `Example`, `Scenario Outline` or `Scenario Template`, `Examples` or `Scenarios`; tag lines; comments; the line of each row under `Examples`. It reads no step and no cell, skips a doc string only after a step, and refuses a `# language:` header other than `en` in one line. A reader of about 150 lines was run on the Gherkin project's own test data: each of the 188 test cases the official parser derives from its 46 English files maps to one test with the same tags, and its 5 non-English files are refused (claim K7). An outline with no table is one test, and a table with no row is none, as the official parser has it.
- The first result reader takes the Cucumber JSON report. It is the one format that the three target runners all write: `godog` for Go (`--godog.format=cucumber`), Cucumber.js for TypeScript (`--format json`) and `pytest-bdd` for Python (`--cucumberjson`). None of the Go and Python runners writes Cucumber Messages (NDJSON); a second reader for Messages can serve the JVM, Ruby and .NET runners later. JUnit XML is no fallback: it carries names and no file or line.
- A result names a file and a line. A plain scenario is reported at its keyword's line. An outline row is reported at its own line by `godog` and Cucumber.js, and at the outline's line by `pytest-bdd` (read in its source, not run), in which case all tables of that outline share one result. This is why the reader records row lines.
- With no reader for a runner, `milestone accept --no-results --source S` records an acceptance on a person's word. A reversing test must then exist and not be `@pending`.
- Nothing else in format 2 depends on feature files.

Where this differs from the tag scheme suggested with the ruling, and why:

- A tag may cite a statement (`@adr-9.1`), not only an ADR. An ADR can hold several statements, and one may be removed while the others stand.
- A stale test fails the milestone's acceptance, not the member repo's own check. Accepting an ADR in a ledger that binds several repos would otherwise fail every member's check at once, before any code could follow.
- A reversing test that passed is required for each removal since the previous acceptance, unless the ADR marked it `(unbuilt)`; the suggestion leaves it optional. Question 3 puts both.
- The result format is the Cucumber JSON report, not Cucumber Messages, which `godog` does not write.

## 7. The owner's flow (group E)

The owner is asked once per session, in one batch. The batch has two parts: the open questions, in today's four-part block, and the drafts ready to accept.

- A question's recommended option carries its drafted statements. Picking it records them: `answer N --pick L` accepts draft ADR N. Any other pick leaves draft N, its context filled from the question, for the session to write; it enters the next batch (question 6).
- A draft that needs no question, such as a conversion of section 9, goes straight to the acceptance part.

```
Accept: 2 ADRs, 3 statements.
ADR 9  Diagnostics go through the admin socket (Transport)
  9.1  `spoold` MUST serve `Diag.Dump` only on the Unix socket `admin.sock`, …
  retires 3.1 (a reversal is owed at the next milestone); retires 3.2 (unbuilt)
ADR 10 A full queue has its own exit status (CLI)
  10.1 `spool submit` MUST exit 3 when `spoold` answers `queue_full`.
  10.2 `spool submit` SHOULD print the queue's length on that exit.  [no identifier]
Record these as worded?   Accept all (Recommended) / Accept all but … / Discuss first
```

One word answers it, and the session then states what it recorded. `accept 9 10 --source S` enters them. "All but 10.2" accepts the rest and leaves 10.2 in a draft. `ask` emits the acceptance part as one selector question in the four-part form, so the check on questions to the owner passes it. `accept --preview` runs the check `new` runs today for a session code left unexpanded; simplifying stays with respeak, on request.

## 8. Format version and verbs

The format is read once, from the front matter's `format:` key, where `cli.main` locates the ledger, and it selects one of two verb tables. Reading it inside `ledger.load` alone would miss about twenty call sites that parse the file directly, all of them in verbs that write. Absent or `1`: every verb behaves as today, and the present test suite passes unchanged. `2`: the verbs below. A verb of one format run on the other exits 2 with one line naming the verb to use.

An older installed version is the one hazard. Version 0.25.0 refuses to render, answer or initialise over a format-2 file, but its `new` appends a line to the generated file and reissues a number. So step 0 of the build is a guard released for format 1 before any ledger opts in: every verb exits 2 on a `format:` it does not know.

| verb | in format 2 |
|---|---|
| `show`, `find`, `render` | as in section 4 |
| `ask`, `reply` | unchanged |
| `new` | writes the question and no line in `DECISIONS.md`; takes the next number across I3's four places |
| `answer N` | records the pick; accepts draft N when the pick carried its statements, else leaves the draft; or `--no-entry` |
| `propose --title T --area A` | a draft ADR without a question |
| `accept N... --source S [--preview]` | the owner's acceptance; `--preview` prints the batch, each file's diff and the block's bytes, and writes nothing |
| `reject N --reason R` | freezes a draft as rejected, with its digest; its number stays taken |
| `log [N \| N.K \| --area A]` | the events that touched it, oldest first |
| `prefs`, `prefer` | the effective preferences; a confirmed `add`, `reword`, `reverse` or `retire` (section 5), where an override is an `add` with `replaces` |
| `milestone open\|accept`, `trace` | section 6 |
| `migrate`, `convert`, `renumber` | sections 9 and 4 |

## 9. Migrating a large ledger

The hard case is a large format-1 ledger whose entries other repos cite by number. A survey of the format-1 ledgers on one machine (36 ledgers, 340 entries in force, in this repo's working records) set the shapes this plan must take. Its main result: the import is cheap, and the conversion is a rewrite, since almost no sentence of a format-1 entry holds an RFC 2119 keyword today.

1. **Plan.** `migrate --plan` reads and writes nothing. Per entry in force it prints the bytes, the sentences, the clause markers found, the amendments named in its tail, and a first classification of each sentence as normative, history or evidence. It lists what will not become an ADR: unnumbered superseded lines, proposed lines, text below a legacy marker with its headings, and preamble prose.
2. **Import.** `migrate --import` is mechanical, in one commit.
   - Each entry N in force becomes ADR N with status `imported` and one statement `N.0`, its paragraph verbatim; the precision check does not apply to `N.0`. Its title, first date and source go to the front matter, and its tail goes verbatim into the context. The areas keep their names, `Every session` and `Every session of the tree` among them.
   - A numbered superseded line becomes a superseded ADR with no statement. Proposed lines are dropped, since each repeats a question that stays in the question file.
   - The format-1 file and its answered lines move whole to `decisions/archive/`, with their digests in the import event. `find --log` reads them, and `show N` for a number only the archive holds prints its line there. Text below a legacy marker stays readable by `show --area` and `find`, as today; where its headings use identifiers shaped like `N.K`, they print with the word `legacy` before them.
   - `DECISIONS.md` becomes the format-2 live view, at first no smaller than before: it carries history and evidence until the last conversion.
   - The check: every entry's title, paragraph and tail is found, byte for byte, in its ADR, and the next free number is above every number in the old ledger, the question file, the answered lines and the archive.

   From this commit on, new decisions arrive as ADRs.
3. **Convert**, in batches of about thirty statements: one entry, or a small area. A session drafts ADR N's statements `N.1` to `N.k`, numbered in order. It moves history and evidence to the context. Its draft carries a coverage table: each sentence of `N.0`, and each numbered clause where the entry has them, maps to a statement or a range of statements, to the context, to a proposed preference, or to `dropped` with a reason. `convert N` refuses a sentence left unmapped, and `convert N --preview` prints the dropped sentences first, so dropping one is something the owner accepts by name. This coverage table, not the import, is where a clause could be lost, and it is the check. An entry that is all history converts to an ADR with no statement and leaves the live view. A clause that an earlier hand edit lost, recovered from git, joins the same batch as an added statement.
4. **Burn down.** `render --lint` prints how many imported ADRs remain. The member repos' blocks and `show N` work at every step.

A citation by number keeps resolving: `show N`, and a tag `@adr-N`, follow each rewording of ADR N's statements. A statement that was replaced or retired resolves to nothing, by design. A format-1 clause number is not a statement number: one clause often holds several sentences, and the survey found almost no citation of a clause from outside its ledger. Where the same entries were copied into several ledgers, each is converted once, in the ledger that owns it. Conversion rewrites an imported ADR in place, once; the alternative is in question 2.

## 10. First use: this repo

This repo keeps no ledger. Its first ADRs record this design, accepted as one batch once the first build lands. A draft of the first seven statements:

- 1.1 `agentik decisions` MUST treat a `DECISIONS.md` whose front matter holds `format: 2` as a generated live view.
- 1.2 `agentik decisions` MUST NOT change any verb's behaviour on a ledger without `format: 2`.
- 2.1 `accept` MUST refuse an ADR that removes a statement not in force.
- 2.2 `accept` MUST refuse a statement that holds no RFC 2119 keyword or more than one.
- 3.1 `render --check` MUST exit 1 when an ADR named in `decisions/log.jsonl` is missing or its SHA-256 differs from the logged one.
- 4.1 `agentik decisions` MUST NOT run a test, a step definition or a runner.
- 4.2 `trace` MUST read from a `.feature` file only its keywords, names, tags and line numbers.

## 11. What must change in the suite's ledger first

Four entries of the suite's management ledger describe format 1 as the only shape, and the build contradicts them until they are amended (question 8):

- Entry 9 fixes one file per ledger and at most 25 entries in force. It also fixes that `answer` writes the owner's choice as an entry, the block's form per entry with its cut tail, the tail's form with `--amends` and `--fold-tails`, the legacy marker, and six verbs.
- Entry 28 fixes each tree's edit-gate list at two files.
- Entry 31 names the tools that write the gate lists; `accept` and `prefer` join them.
- Entry 8 calls a decision one concise paragraph.

A fifth, entry 7, is amended as well, since the owner picked a survey in question 10: its four-part check refuses a question with no recommended option, and a survey item has none. The same answer is an exception, for an interview session that the person starts, to any ledger's rule of one batch of questions per session.

## 12. Build order

Each step after the first is one task spec with its own acceptance table, built behind `format: 2`.

0. The guard for older versions (section 8): a small change to format 1, released first.
1. The log and the live view: the ADR parser, the precision check, I1 to I5, `propose`, `accept`, `reject`, `render`, `show`, `find`, `log`, the gates. Then first use here.
2. The question flow: `new` and `answer` in format 2, the `ask` skill's two-part batch, the `instruct` skill's classification.
3. Preferences: the log and the generated file, the lint and I6, `prefs`, `prefer`, the three files of the hierarchy, `departs-from`, the axes file, the skill `/decisions:preferences`.
4. Acceptance tests: the Gherkin reader, `trace`, `milestone`, the Cucumber JSON reader, reversals. First use with `godog`.
5. Migration: `migrate`, `convert`, run first on a mid-sized ledger of the suite.

## 13. Decided here, each reversible

- A milestone is a number and a title in the log, not a file; its tests are found by tag.
- A milestone may be accepted with tests of its own still `@pending`, except a reversing one; the acceptance prints them.
- The tool prints a skeleton and never writes into a repo's feature folder.
- For Python the recommended runner is `pytest-bdd`; the JSON that `behave` writes departs from the common shape.
- One area per ADR. A decision that spans two areas is two ADRs.
- No cap by count. The lint warns when one area of the live view passes 4,096 bytes, the amount `show --area` loads. When the block passes its ceiling, `block: areas` in the front matter lists one line per area in place of one per ADR.
- Drafts live in `decisions/proposed/` and stay open to an edit tool.
- An ADR has no cap on statements. `accept` warns past 12 statements or 4,096 bytes, the same amount as an area of the live view.
- In a public tree, an ADR's `source` names a date and a question number only, and the hygiene scan reads the log and the ADRs like any tracked file.
- The preferences and the acceptance tests are each optional: a format-2 ledger works with neither.
- A preference has the identifier `P<n>`, a sequence of its own in each preferences file, and its title carries the meaning. `PREFERENCES.md` is generated from `preferences/log.jsonl`, which keeps each earlier wording and no remark of the owner.
- A preference inferred from the owner's choices needs two independent occurrences before it is put to him; one he states himself needs one.

## 14. Questions for the owner

Each has the recommended answer first. "Take the recommendations" answers all eight.

1. **How the log is stored.** (a, recommended) One file per ADR, frozen at acceptance, with `decisions/log.jsonl` holding each file's digest. (b) One append-only file holding every ADR in sequence; fewer files, but a file no reader can open whole. (c) `log.jsonl` as the only source, with ADR pages generated; prose context then lives in JSON strings.
2. **Numbers at migration.** (a, recommended) Import entry N as ADR N, then convert it in place once; a citation of N keeps resolving, at the cost of one logged rewrite per imported ADR. (b) Never rewrite: a conversion is a new ADR that rewords `N.0`, so every converted entry takes a new number and `show N` forwards. (c) Convert everything before the cutover; the ledger stays format 1, and takes new entries in format 1, until the last batch.
3. **Reversal tests.** (a, recommended) `milestone accept` refuses while a statement removed by `replaces` or `retires` since the previous acceptance has no reversing test that passed, unless its ADR marked it `(unbuilt)`; a stale test refuses it too. (b) Only a stale test refuses it; a reversing test is offered as a skeleton and never required. (c) Nothing refuses; `trace` reports both.
4. **Where preferences may sit.** (a, recommended) Beside each ledger of the chain: the user's, the tree's, the repo's; the nearest wins. (b) One file per person. (c) Any folder, found by walking up from the working directory; a session then cannot tell which files apply without the walk.
5. **When a preference's meaning changes.** (a, recommended) The tool lists the statements drawn from it, all stay in force, and one question offers to keep all or revisit named ones. (b) The same list and no question; a statement is revisited when a session meets it. (c) Each drawn statement is marked under review in the live view until accepted again; sessions then read rules of uncertain standing.
6. **When a pick records statements.** (a, recommended) The recommended option of a question carries its drafted statements, so picking it records them at once; any other pick leaves a draft for the next batch. (b) Every pick records whatever the session drafts afterwards and prints it; an objection is a rewording ADR. (c) No pick records anything; every draft waits for the next batch.
7. **Where this repo's own log lives.** (a, recommended) In the public tree, as the shipped example; its preferences and question file stay in the private records folder. (b) All of it in the private records folder.
8. **The suite ledger's entries 9, 28, 31 and 8.** (a, recommended) Amend them before code: each binds format-1 ledgers as it reads today and names this design for format 2. (b) Leave them, and build format 2 as a trial that only this repo uses until its first use is judged.

Answers of 2026-12-07, each entered as the owner picked it:

| question | answer |
|---|---|
| 1 | (a), one file per ADR. He asked how large an ADR is and whether it holds several decisions: one decision, several statements; section 3 gives the sizes and the warning. |
| 2 | (a), import entry N as ADR N and convert it in place once. |
| 3 | (a), `milestone accept` refuses without a reversing test that passed, and on a stale test. |
| 4 | first reply: he rejected the first section 5's dated quotations and asked for an edited narrative, with a structure or a survey of taste where research and design support one. Section 5 was rewritten from two research reports, and he answered question 4 with questions 9 to 11, below. |
| 5 | (a), list the drawn statements and ask once. In the rewritten section 5 this is the reversal of a preference. |
| 6 | (a), the recommended option carries its drafted statements. |
| 7 | (a), this repo's log in the public tree; its preferences and question file in the private records folder. |
| 8 | (a), amend the suite ledger's entries 9, 28, 31 and 8 before code. The suite's management session writes the amendment. |

Put after the rewrite of section 5, in a second batch that the owner asked for:

4. **Where preferences may sit** (again). (a, recommended) One file for each of the user's, the tree's and the repo's ledger; a nearer file adds preferences, or replaces one of a file above by naming it. (b) One file per person. (c) Any folder, found by walking up from the working directory.
9. **The form of a preference.** (a, recommended) A short paragraph with an identifier, in themed sections, as section 5 shows. (b) Free prose per theme with no identified unit; it reads best, but no ADR can name the preference it drew from and the list of question 5 cannot be computed. (c) Labelled fields per preference (prefers, why, applies to, yields when); the easiest to check. No source compares it with paragraphs; the formats report judges that it reads as a list of rules.
10. **First capture.** (a, recommended) Read existing records first, then a survey of only the axes they left open, and one confirmation of the draft. This is an interview session that only the person starts; it asks in several rounds, and its survey items carry no recommended option, so it is an exception to the one-batch rule and suite entry 7 is amended for it. (b) The survey alone, on all twelve axes, with the same two exceptions; nothing is inferred from past material. (c) Existing records alone, confirmed in an ordinary batch with keep as the recommended option; no exception is needed, and an axis with no evidence stays empty until a remark fills it.
11. **Two preferences that conflict, in one file or in two.** (a, recommended) No ranking; the design that meets both puts the choice to the owner, and his answer adds a yielding case to one of them. (b) The order of the file is the rank, set by the owner once at confirmation; the earlier paragraph wins without a question.

Answers of 2026-12-07 to the second batch:

| question | answer |
|---|---|
| 4 | (a), one preferences file for each of the user's, the tree's and the repo's ledger; a nearer file adds, or replaces by name. |
| 9 | (a), a short paragraph with an identifier, in themed sections. |
| 10 | (a), existing records first, then a survey of the axes they left open, then one confirmation. He accepted both exceptions: the interview asks in several rounds, and its survey items carry no recommended option, for which suite entry 7 is amended. |
| 11 | (a), no ranking; a design that meets two conflicting preferences puts the choice to him, and his answer adds a yielding case to one. |

## 15. Refuter round 1: what blocked, and the change

The report is `REFUTE-2026-12-07-d44-design-r1.md` in this repo's working records.

| finding | resolved by |
|---|---|
| F1 requirement codes were used unexplained | the table of section 1; the probe's claims are K1 to K7 |
| F2 the owner was asked twice in a session | one batch of two parts (section 7, question 6) |
| F3 `new` wrote into the generated file and reissued numbers | `new` in format 2 and the guard for older versions (section 8); I3 counts four places |
| F4 `convert` broke I1 and I4, and a second log line hid an edit | I1 allows one digest in force; I4 names the exception |
| F5 the front matter was outside the digest | the digest covers the file but its `status` line (section 3) |
| F6 two branches could accept the same number | where `accept` may run, `merge=union`, `renumber` (section 4) |
| F7 the precision check refused precise statements | code spans set aside; dates and test-shaped names warn (section 3) |
| F8 a tag on one examples table reached the whole outline | each table is a test with its own tags and row lines (section 6) |
| F9 a whole-ADR tag neither followed rewordings nor went stale | `@adr-N` covers every statement N ever added (section 6) |
| F10 a reversal was met by a test that never ran | a reversing test must have passed (section 6) |
| F11 the acceptance event did not identify what was proven; several repos | a digest of the files read, a clean folder, one acceptance per ledger (section 6) |

## 16. Refuter round 2, section 5 only: what blocked, and the change

The report is `REFUTE-2026-12-07-d44-design-r2-section5.md` in this repo's working records. It is this record's second and last round.

| finding | resolved by |
|---|---|
| G1 the preferences log and the notes of single occurrences sat beside the public ledger, against answer 7 | the file and its folder `preferences/` sit where the question file sits (sections 2 and 5) |
| G2 the event left `was`, a retirement's digest, a paragraph's bytes and the rest of the file undefined | the file is generated from the log; I6 compares it with its render (section 5) |
| G3 a bare `P1` did not resolve across three files, and "the nearest wins" contradicted question 11 | a sequence per file, `user:` and `tree:` qualifiers, one ledger per `prefs --drawn`; question 4 reworded (sections 5 and 14) |
| G4 first capture asked in three dependent rounds | an interview session only the person starts; the exception is in question 10 |
| G5 a survey item has no recommended option, which the four-part check refuses | the confirmation recommends keep; the survey's exception is in question 10 and section 11 |
| G6 question 9(c) misstated a finding | reworded: no source compares the two forms |
| G7 two departures could not be counted | the key `departs-from`, counted after the preference's last log line (section 5) |
