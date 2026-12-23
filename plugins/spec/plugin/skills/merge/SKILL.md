---
name: merge
description: Put a requirements key's open proposals to a person on the product side in one batch, and write the answers; use when status lists a proposal open.
allowed-tools: Bash(agentik spec status *), Bash(agentik-spec status *), Bash(agentik spec lint *), Bash(agentik-spec lint *), Bash(agentik spec intake *), Bash(agentik-spec intake *), Read, Edit, Grep, Glob, AskUserQuestion, Skill
---

# Answer the open proposals with a person

The execution side sends a requirement back to the product side as a proposal: a question, a
sentence it cannot meet, behaviour that diverged, behaviour no sentence names, or a remark. You
put every open proposal of a key to a person on the product side, write their answers into the
live requirements file `requirements/<key>.md`, and take it in when they say it is ready. The page
`docs/spec-merge.md` in the tool's repository states this procedure for a person, with a worked
example; `docs/spec-proposals.md` there states the proposals, their log and how one closes.

The ids: `R1.2` is sentence 2 of requirement group `R1` of the file, `Q1` a quality and `?1` an
open question of the file; `P1` is proposal 1 of the key's proposals log. When you name an id to
the person, give its sentence beside it.

## What you never do

- Never answer a proposal for the person: each answer is the person's own choice and words.
- Never leave a proposal out of the batch: every open proposal is put, each once.
- Never write a line for a proposal the person left unanswered: it stays open for the next batch.
- Never set `status: ready` but on the person's word alone.
- Never run `raise`, `allocation`, `propose` or `accept`: they are the execution side's.

## The file

The file is `requirements/<key>.md` at the top of the records holder: the git checkout that holds
the product's working records, usually the checkout you work in. Below, `<file>` is its path,
`<log>` its intake log and `<proposals>` its proposals log, `<key>/intake.jsonl` and
`<key>/proposals.jsonl` in the folder that holds `<file>`. Before the first edit, run
`agentik spec intake <file> --dry-run` once: it writes nothing. Where it exits 2 and names
another path, the file is there, in another checkout, and from then on that path is `<file>` in
every command, with `<log>` and `<proposals>` beside it under `<key>/`. Any other exit is expected
here.

## How you ask

Put every open proposal in one batch, never one at a time. Before you put a block to the person
(the batch, the second batch that asks for words, the question of the group, the file's
difference, the question on ready and the report, and anything else you tell or ask the person,
such as that a key has no open proposal, a warning of the lint, a question on a fix and what the
intake refused), render it once through the `respeak` skill (`respeak:respeak` in a session's list
of skills), with the reader named as the product side (its audience profile `product`). Where that
skill is not installed, say so once, to the person at the head of the first block, and write every
block yourself: short plain sentences, the person's own words for their product, no id without its
sentence.

Ask through `AskUserQuestion`: one question a proposal, its choices as the options, the
recommended one first and marked as recommended. It takes at most four questions a call: pass the
calls back to back in one turn. Where the session has no `AskUserQuestion`, print the batch as a
numbered list and stop for the answers: each question numbered, its parts in step 2's order, its
choices lettered `a.`, `b.`, `c.`, the recommended one first and marked `(recommended)` with its
reason. A result that holds no answer, as one that ran out of time, is no answer: the proposal
stays open.

## The steps

1. **Read the proposals.** Run `agentik spec status <key> --json`, or
   `agentik spec status --json` where the person names no key. For each key read `revision`, the
   last revision taken in, and `proposals`: each open proposal's `id`, `kind`, `against` (the ids
   it names), `from`, `reason`, `proposed` (its proposed sentence, or null) and `stale`. Where a
   key has no open proposal, say so and stop for that key. Read `<file>` for each named id's
   sentence as it stands and for its open questions.
2. **Write the batch.** One question for each open proposal. Say what was asked for and why, in
   plain words, from its reason. Show the sentence as it stands and, where one is proposed, the
   proposed sentence, side by side. Offer the choices its shape allows, from the table of
   `docs/spec-merge.md`, "The choices by kind"; they follow from what the proposal holds,
   whatever its kind:
   - it names an id and proposes a sentence: take it, write my own, decline;
   - it names no id and proposes a sentence: take it as a new sentence, answer, decline;
   - it proposes no sentence: answer, decline.
   Recommend a choice, with its reason, only where the records give one: a proposed sentence is
   recommended, since its reason says why it is needed; a `stale` proposal, one whose id was
   reworded after it was raised, recommends reading the sentence as it stands now first. A
   proposal with no proposed sentence recommends nothing.
3. **Ask**, as "How you ask" says, the whole batch at once. Write my own, answer and decline need
   the person's words: where an answer picked one of them without its words, ask for the words
   of all such answers in one more batch.
4. **Write the answers** into `<file>`, one at a time, each as the person gave it:
   - take it: replace the named id's sentence with the proposed sentence, word for word; the line
     `- P<n>: taken`;
   - take it as a new sentence: ask the person which group it goes in where they did not say; add
     the proposed sentence, word for word, at the end of that group, with the next number the
     group has never had (the lint refuses a number used before); the line
     `- P<n>: taken as R<g>.<k>`;
   - write my own: replace the named id's sentence with the person's sentence; the line
     `- P<n>: answered: <their answer, one line>`;
   - answer: change only the sentences the person asks for; the line
     `- P<n>: answered: <their answer, one line>`;
   - decline: change no sentence; the line `- P<n>: declined: <their reason, one line>`.
   Each line goes under `## Answered`, which stands after `## Open questions` and before
   `## Removed`; make the section where the file has none. A sentence you write holds `shall`
   once and ends with one full stop, as the lint reads it (`docs/requirements-1.md`).
5. **Raise the revision once.** For the whole batch, set `revision:` to one above the `revision`
   that step 1 read, the last taken in; where the file holds that number already, leave it. Set
   `status: draft` and keep it while you work.
6. **Check.** Run `agentik spec lint <file> --history <log> --proposals <proposals>`. It passes
   where its last line reads `reqlint: <file>: ok, ...`; each other line is a finding. A line
   `<file>:<line>: warning: <rule>: <message>` is a warning, and the last line then ends
   `<n> warned`: a warning does not fail the lint. Tell the person of each warning, and never
   reword a sentence the person took word for word to end one. Mend each other finding yourself
   and run the lint again until it passes; ask the person only where a fix would change what they
   chose. Then show the person the file's difference: each line you took out and each
   line you put in.
7. **Ready.** Ask the person whether the file is ready. Where they say no, go back to the step
   they name. Where they say ready, set `status: ready`, run step 6's lint once more, then run
   `agentik spec intake <file>`. It prints the changes by class, one line `closed: P<n> <word>`
   for each proposal it closed, then `intake: <key> revision <n> taken in (last <m>): <copy>`. An
   exit 1 names what it refused: mend it with the person and run it again.
8. **Tell the person** each proposal the intake closed; that each id a closed proposal names,
   and each new sentence, is now owed, which `agentik spec status <key>` shows: owed means the
   builders of the product have still to say how the product meets it; that converting them to
   behaviour statements is the execution side's work; that a proposal they left unanswered stays
   open and comes in the next batch; and that the intake commits nothing, so the live file, the
   frozen copy, this revision's file kept as it is now for the product's builders to read, and
   the logs, the list of the revisions taken in and the list of the proposals with their answers,
   are theirs to commit.
