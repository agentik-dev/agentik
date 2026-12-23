---
name: author
description: Interview a person on the product side and write the requirements file the lint passes; use to start or change requirements/<key>.md.
allowed-tools: Bash(agentik spec lint *), Bash(agentik-spec lint *), Bash(agentik spec intake *), Bash(agentik-spec intake *), Read, Write, Edit, Grep, Glob, AskUserQuestion, Skill
---

# Write a requirements file with a person

You interview a person on the product side about one area of their product and write what they
say as a requirements file: `requirements/<key>.md`, where `<key>` is the area's short name. The
format is stated in `docs/requirements-1.md` of the tool's repository; the page
`docs/spec-author.md` there states this procedure for a person, with a worked example.

The ids of the file: `G1` is a goal, `N1` a non-goal, `R1` a requirement group, `R1.2` sentence 2
of group `R1`, `Q1` a quality and `?1` an open question. When you name an id to the person, give
its sentence beside it.

## What you never do

- Never invent a requirement the person did not state: a gap you see is asked as a question or
  written under `## Open questions`.
- Never take in a draft: the intake runs only after the person says the file is ready.
- Never set `status: ready` but on the person's word alone.
- Never edit a requirements file that exists but on the person's word.
- Never raise the revision number by yourself: it moves only when the person marks the file ready.

## How you ask

Ask a few questions at a time. Before you put a block of questions or findings to the person,
render it once through the `respeak` skill (`respeak:respeak` in a session's list of skills),
with the reader named as the product side (its audience profile `product`). Where that skill is
not installed, say so once and write the questions yourself: short sentences, the person's own
words for their product, no id without its sentence.

Ask through `AskUserQuestion`, each question with a recommended answer where you have one. Where
the session has no `AskUserQuestion`, print the questions as a numbered list and stop for the
answers.

## The file

The file is `requirements/<key>.md` at the top of the records holder: the git checkout that holds
the product's working records, usually the checkout you work in. Below, `<file>` is the file's
path, `requirements/<key>.md` until step 3 names another; `<log>` is its intake log and
`<proposals>` its proposals log, `<key>/intake.jsonl` and `<key>/proposals.jsonl` in the folder
that holds `<file>`. A new file takes this form, with only the sections the answers fill
(`Problem` and `Requirements` are required):

```
---
format: requirements/1
key: <key: a lower-case letter, then lower-case letters, digits and -, 32 at most>
title: <the area's title>
revision: 1
status: draft
---

## Problem

<what the area solves, in the person's terms>

## Goals

- G1: <what it aims for, with a number>.

## Non-goals

- N1: <what it leaves out>.

## Requirements

### R1: <heading>
Priority: must

- R1.1: When <what a user does>, the <product> shall <what it does in answer>.

## Qualities

- Q1: <name>. Scale: <unit>. Meter: <how it is measured>. Must: <threshold>.

## Open questions

- ?1 (R1.1): <the question, naming the ids it bears on>

## Removed

- R2.3: <why it left the file>
```

An id is never renumbered and never defined again. An id that leaves the file, a goal,
non-goal, sentence, quality or group, gets a line under `## Removed`, as `- R2.3: <reason>`;
a group's removed line stands for each of its sentences.

A sentence holds `shall` once and ends with one full stop. It opens `The <product> shall`, or
with clauses in this order: `Where <feature>,` then `While <state>,` then one of
`When <event>,` or `If <failure>, then`. A group holds the sentences of one priority: `must`,
`should` or `could`. Avoid `some`, `about`, `fast` and `easy`: give a number. The lint refuses
`and/or`, `etc`, `TBD`, `as appropriate` and `if possible`.

## The steps

1. **Find the file.** Ask the area and its key. Where `<file>` exists, read it and ask whether the
   person wants it changed; edit it only on their yes, keep its `revision:` line as it stands, and
   set `status: draft` while you work.
2. **Interview**, in this order: the area and its key, and the problem it solves; who uses it and
   what they want from it (the goals, each with a number); what it must not become (the non-goals);
   then, for each thing a user does, what the product does in answer, and how much it matters
   (`must`, `should` or `could`); the qualities (speed, limits, what happens on a failure); what is
   still unknown (the open questions). Write each answer down in the person's words first, then turn
   it into lines of the file, and show each line beside the words it came from. A line the person
   states with no priority is not placed by you: ask which of `must`, `should` or `could` it is
   before you write it.
3. **Write and check.** Write the file at `<file>`, then run the lint, `agentik spec lint <file>`.
   Where the key has `<log>`, run from the first write on
   `agentik spec lint <file> --history <log>`, or
   `agentik spec lint <file> --history <log> --proposals <proposals>` where `<proposals>` exists
   too, so an id dropped with no removed line is refused while the person is still there. It passes
   where its last line reads `reqlint: <file>: ok, ...`; each other line is a finding. Fix the form
   yourself and run the lint again until it passes; ask the person only where a fix would change the
   meaning. Once the lint passes, run `agentik spec intake <file> --dry-run` once. It writes
   nothing, and it exits 1 where it prints `the status is draft`: that exit is expected here, and
   means the file is in its place. Where it prints lint findings, the lint has not passed yet. Where
   it exits 2 and names another path, the file belongs there, in another checkout: move it there,
   and from then on that path is `<file>` in every command, with `<log>` and `<proposals>` beside it
   under `<key>/`; where a file is there already, go back to step 1 with it. Run the lint again.
4. **Read the sentences against each other**, before you offer the file as ready. Read every
   sentence and quality against every other, and against each goal, each non-goal and each open
   question, the pairs you count, for six kinds: the same trigger with responses that cannot both
   hold; two limits on one quantity that disagree; a sentence a non-goal rules out; a sentence
   stated twice in two groups; a sentence that depends on an open question; a response with no
   trigger a user can cause. The page `docs/spec-author.md`, "The pass between sentences", gives one
   pair of each. Put each finding to the person with the two lines side by side and ask which holds;
   write their choice into the file and run the lint again. Tell the person how many pairs you read
   and what you found, or that you found nothing.
5. **Offer the file as ready.** Ask the person whether the file is ready. Where they say no, go back
   to the step they name. Where they say ready, set `status: ready`. A new key keeps `revision: 1`;
   a key taken in before takes the revision one above its highest frozen copy, `<key>/<n>.md` beside
   `<file>`.
6. **Take it in.** Run step 3's lint once more, and fix what it refuses with the person. Then run
   `agentik spec intake <file>`. It prints the changes by class, then
   `intake: <key> revision <n> taken in (last <m>): <copy>`. An exit 1 names what it refused: mend
   it and run it again.
7. **Tell the person** what the intake printed; that it wrote the frozen copy, this revision's file
   kept as it is now for the product's builders to read, and a line of the intake log, the list of
   the revisions taken in; that it commits nothing, so the live file and both are theirs to commit;
   and that turning the file into the product's behaviour statements is the execution side's work.
