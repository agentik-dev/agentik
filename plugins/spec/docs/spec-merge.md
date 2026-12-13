# Answering proposals: the `merge` skill

The execution side sends a requirement back to the product side as a proposal
([spec-proposals.md](spec-proposals.md)), which `status` lists as open until the intake of a
revision whose `## Answered` holds its line takes that revision in; a line in a draft closes
nothing. The skill `merge` puts
every open proposal of a key to a person on the product side in one batch, writes each answer
into the live file `requirements/<key>.md`, checks the file with the lint, and takes it in when
the person says it is ready. A session runs it through the file `plugin/skills/merge/SKILL.md` of
the plugin; this page states the same procedure for a person.

The ids on this page: `R1.2` is sentence 2 of requirement group `R1` of the requirements file,
and `P1` is proposal 1 of the key's proposals log, `requirements/<key>/proposals.jsonl`.

## What the session reads

The session runs `agentik spec status <key> --json`, or `agentik spec status --json` for every
key. For each key it reads `revision`, the last revision taken in, and `proposals`: each open
proposal's `id`, `kind`, `against` (the ids it names), `from`, `reason`, `proposed` (its proposed
sentence, or null) and `stale`. A proposal is `stale` where an id it names was reworded at a
revision above the proposal's own. Then it reads the live file, for each named id's sentence as
it stands and for the file's open questions. It reads nothing of the execution side's code.

## The batch

Each open proposal is one question, and every question is put in one batch, never one at a time
and never with a proposal left out. A question says what was asked for and why, in plain words,
from the proposal's reason; it shows the sentence as it stands and, where one is proposed, the
proposed sentence, side by side; it offers the choices the proposal allows (see
[The choices by kind](#the-choices-by-kind));
and it recommends a choice, with its reason, where the records give one. A proposal with a
proposed sentence recommends taking it, since its reason says why it is needed. A `stale`
proposal recommends reading the sentence as it stands now first, since the proposal was written
against an older wording. A proposal with no proposed sentence recommends nothing: its answer is
the person's.

Where the session has no `AskUserQuestion`, it prints the batch as a numbered list and stops
for the answers: each question numbered, its parts in the order above, its choices lettered
`a.`, `b.`, `c.`, the recommended one first and marked `(recommended)` with its reason, as the
worked example shows it. The choices follow from what the proposal holds, whatever its kind.

Each block the session puts to the person (the batch, a second batch that asks for the words a
choice needs, the question of the group a new sentence goes in, the file's difference, the
question on ready and the report, and anything else the session tells or asks the person, such as
that a key has no open proposal, a warning of the lint, a question on a fix and what the intake
refused) goes once through the suite's plain-language skill, for a reader on the product side.
Where that skill is not installed, the session says so once, to the person at the head of the
first block, and writes every block itself, in short plain sentences, in the person's own words
for their product, with no id without its sentence.

The session never answers for the person. A proposal the person leaves unanswered stays open,
nothing is written for it, and it is in the next batch.

## The choices by kind

The choices follow from what a proposal holds: whether it names ids, and whether it proposes a
sentence. `raise` allows the shapes below and no other; a proposed sentence names at most one id.
Each column is one form of the line under `## Answered`; a cell names the choice the session
offers, `refused` where the lint with the proposals log refuses that form for the proposal, and
`not offered` where the lint passes it and the session does not offer it, since there is no
sentence to take.

| kind | ids | proposed | `taken` | `taken as <id>` | `answered: <text>` | `declined: <reason>` |
|---|---|---|---|---|---|---|
| `question` | one | a sentence | take it | refused | write my own | decline |
| `question` | one or more | none | refused | refused | answer | decline |
| `cannot-meet` | one | a sentence | take it | refused | write my own | decline |
| `cannot-meet` | one or more | none | refused | refused | answer | decline |
| `diverged` | one | a sentence | take it | refused | write my own | decline |
| `diverged` | one or more | none | refused | refused | answer | decline |
| `uncovered` | one | a sentence | take it | refused | write my own | decline |
| `uncovered` | none | a sentence | refused | take it as a new sentence | answer | decline |
| `remark` | one | a sentence | take it | refused | write my own | decline |
| `remark` | one or more | none | refused | refused | answer | decline |
| `remark` | none | a sentence | refused | take it as a new sentence | answer | decline |
| `remark` | none | none | refused | not offered | answer | decline |

`taken` passes only once the named id's sentence is the proposed sentence word for word, so
taking it is the edit and the line together.

## What each answer writes

Each answer is one line under `## Answered`, in the form [spec-proposals.md](spec-proposals.md)
gives, and the edits it needs:

| the person's choice | the sentences | the line under `## Answered` |
|---|---|---|
| take it | the named id's sentence is replaced by the proposed sentence, word for word | `- P1: taken` |
| take it as a new sentence | the proposed sentence is added under the group the person names, with the next number that group has never used | `- P2: taken as R2.2` |
| write my own | the named id's sentence is replaced by the person's sentence | `- P1: answered: <the person's answer>` |
| answer | no sentence changes but the ones the person asks for | `- P3: answered: <the person's answer>` |
| decline | no sentence changes | `- P4: declined: <the person's reason>` |

Then, once for the whole batch, `revision:` is set to one above the last revision taken in, and
`status:` stays `draft`. The lint runs with the intake log and the proposals log:
`agentik spec lint requirements/<key>.md --history requirements/<key>/intake.jsonl --proposals requirements/<key>/proposals.jsonl`.
Its last line reads `reqlint: requirements/<key>.md: ok, ...` where it passes; each other line
is a finding. A line `<file>:<line>: warning: <rule>: <message>` is a warning, and the last line
then ends `<n> warned`: a warning does not fail the lint. The session tells the person of each
warning and never rewords a sentence the person took word for word to end one; each other
finding it mends, and runs the lint again. Then it shows the person the
file's difference.

## Ready

The session sets `status: ready` on the person's word alone. Then it runs the lint once more and
`agentik spec intake requirements/<key>.md`, which takes the revision in and closes each
proposal a line under `## Answered` answers, one line `closed: P<n> <word>` each. Each id a
closed proposal names, and each new sentence, is then `owed`: the session says so, and that
converting them to behaviour statements is the execution side's work
([spec-convert.md](spec-convert.md)). The intake commits nothing.

## A worked example

The key is `seeds`, a community garden's seed library, with revision 1 taken in. The checkout is
made by the script [tests/merge_fixture.py](../tests/merge_fixture.py), run on an empty folder as
`/usr/bin/python3 tests/merge_fixture.py <folder>`, which writes revision 1, takes it in and
raises two proposals:

```
$ agentik spec raise seeds --kind question --against R1.2 --from conversion --reason "R1.2 does not say whether a seed marked as out stays in the list members see." --proposed "When a seed's count reaches zero, the app shall mark the seed as out and keep it in the list members see."
raise: seeds revision 1: P1 appended to requirements/seeds/proposals.jsonl
$ agentik spec raise seeds --kind uncovered --from conversion --reason "The app already sends the volunteers the seeds that are out at the end of each week, and no requirement names it." --proposed "When a week ends, the app shall send the volunteers the list of seeds that are out."
raise: seeds revision 1: P2 appended to requirements/seeds/proposals.jsonl
```

The session reads both from `agentik spec status seeds --json` and puts them to the person in one
batch:

```
1. P1: a question from the conversion about R1.2.
   Why: R1.2 does not say whether a seed marked as out stays in the list members see.
   R1.2 now:      When a seed's count reaches zero, the app shall mark the seed as out.
   R1.2 proposed: When a seed's count reaches zero, the app shall mark the seed as out and keep it in the list members see.
   a. Take it (recommended): the proposed sentence keeps R1.2 and says what the question asks.
   b. Write my own.
   c. Decline.
2. P2: behaviour the app has that no requirement names, found by the conversion.
   Why: The app already sends the volunteers the seeds that are out at the end of each week, and no requirement names it.
   Proposed new sentence: When a week ends, the app shall send the volunteers the list of seeds that are out.
   a. Take it as a new sentence (recommended): the app already does it.
   b. Answer.
   c. Decline.
```

The person answers, as the scripted person of
[tests/merge_script.md](../tests/merge_script.md) does:

> 1. Take it.
> 2. Take it as well. It belongs with the stock for the volunteers, and a should is right.

The session replaces R1.2's sentence with the proposed one, adds the proposed sentence of P2 to
group `R2`, the `should` group the person named, as R2.2, writes the two lines under
`## Answered`, sets `revision: 2` and keeps `status: draft`. The file's difference, each line
taken out marked `-` and each line put in marked `+`, blank lines left out:

```
-revision: 1
-status: ready
+revision: 2
+status: draft
-- R1.2: When a seed's count reaches zero, the app shall mark the seed as out.
+- R1.2: When a seed's count reaches zero, the app shall mark the seed as out and keep it in the list members see.
+- R2.2: When a week ends, the app shall send the volunteers the list of seeds that are out.
+## Answered
+- P1: taken
+- P2: taken as R2.2
```

The lint passes with both inputs:

```
$ agentik spec lint requirements/seeds.md --history requirements/seeds/intake.jsonl --proposals requirements/seeds/proposals.jsonl
reqlint: requirements/seeds.md: ok, revision 2, draft, 4 sentences
```

The person says ready. The session sets `status: ready`, which gives the file
[examples/seeds.md](examples/seeds.md), and takes it in:

```
$ agentik spec intake requirements/seeds.md
added: R2.2
reworded: R1.2
unchanged: R1.1 R2.1
closed: P1 taken
closed: P2 taken
intake: seeds revision 2 taken in (last 1): requirements/seeds/2.md
```

Both proposals are closed, P2 as R2.2. The reworded R1.2 and the new R2.2 are owed, as the two
ids of revision 1 that no line sends anywhere are:

```
$ agentik spec status seeds
<!-- agentik.spec-status/1: generated by agentik spec status --write; do not edit -->

# seeds: The seed library, revision 2

removed 0, held 0, question 0, diverged 0, owed 4, deferred 0, suspect 0, contradicted 0, specified 0, proven 0

## States

| id | state | reason |
|---|---|---|
| R1.1 | owed | owed since revision 1 |
| R1.2 | owed | owed since revision 2; P1 (question) closed: taken |
| R2.1 | owed | owed since revision 1 |
| R2.2 | owed | owed since revision 2 |

## Closed proposals

| proposal | kind | closed | revision | answer |
|---|---|---|---|---|
| P1 | question | taken | 2 | as R1.2 |
| P2 | uncovered | taken | 2 | as R2.2 |
```

The intake wrote `requirements/seeds/2.md`, a line of `requirements/seeds/intake.jsonl` and the
two closes of `requirements/seeds/proposals.jsonl`; the person commits them with the live file.
