---
name: preferences
description: Build a ledger's first preferences file with the person who started this skill, from the records that exist, a survey of the design axes they leave open, and one confirmed draft.
disable-model-invocation: true
allowed-tools: Bash(agentik decisions *), Bash(agentik-decisions *), AskUserQuestion
---

# Preferences: the first capture

Only the person starts this skill, by typing its name. It builds a first preferences file
in three steps, about 15 minutes of the person's time. The session is an interview, and the
suite's ledger allows it two exceptions: it asks in several rounds, each built on the
answers before it, and its survey items carry no recommended option, since a recommendation
would bias the answer the survey is there to record.

## Before

The session does this and nothing else. Run `agentik decisions prefs`, which prints the
preferences in force in the user's, the tree's and the repo's files, then
`agentik decisions prefs --axes`, which prints the design axes in effect. With no preference
yet, `prefs` says so and exits 0; the session goes on. On a format-1 ledger both exit 2:
state the tool's sentence to the person and end the session. A folder with no ledger also
exits 2 and ends the session the same way.

## 1. Read what exists

Read, in order of how deliberate each is:

1. The ADR files in `decisions/`, those no longer in force too, that
   name a rejected alternative.
2. The answers in `decisions/answered.md` that did not take the recommended option, and
   each draft such an answer left in `decisions/proposed/`.
3. `preferences/candidates.md` in the ledger's records folder.
4. Review records and handoffs the person names.

Only a choice between alternatives counts; an adjective such as "simple" is no evidence. A
candidate you infer needs two occurrences, in different sessions and in different weeks.
Word it at the narrowest scope its occurrences support, and take an occurrence against it
as its yielding case. Order the candidates by their count of occurrences, never by your own
confidence, and keep at most eight. An axis that a candidate or a preference in force
already answers leaves the survey.

## 2. The survey

Ask one item per axis left, at most 12, four items to an `AskUserQuestion` call. Each item
is a concrete situation in this project, taken from the axis's `Shows in:` line. Its
options are the axis's designs as they would look in that situation, then `It depends on`
last, which the person completes in free text. No survey option is marked as recommended.
No item asks for agreement with a sentence, or about a value in the abstract.

The last call holds four items: the reason behind two of the answers, and two axes asked
again in another situation. An axis answered differently the second time is written with
that difference as its yielding case, or left out.

## 3. Draft and confirm once

Draft one paragraph per axis with a stable answer and one per candidate, grouped in three
to five sections. The draft holds at most 15 paragraphs, the count past which the tool warns;
with more, leave out the candidates with the fewest occurrences, and name them at the end.
A paragraph names the choice, what it wins "even over", the reason, where it applies, and its
yielding case. Nothing inferred is written before the person confirms it. Run each through
`agentik decisions prefer add --section S --title T --text X --source "survey item N" --preview`
first, where S is the section, T the title, X the paragraph and N the survey item's
number, so that a refusal or a warning is met before the person sees the draft. The preview
writes nothing.

Show the person the whole draft, four paragraphs to an `AskUserQuestion` call, each with the
options `Keep (Recommended)`, `Reword`, `Too strong` and `Drop`, in that order. A
candidate's question says where and when its occurrences were.

- Keep: the paragraph is written as drafted.
- Reword: the paragraph is written in the person's wording. When `prefer` refuses that
  wording, ask about it once more, with the refusal.
- Too strong: no preference is written; the paragraph becomes a line of
  `preferences/candidates.md`, with the date. That line is the session's one file edit, and
  the person is asked to allow it.
- Drop: nothing is written.

## Write

For each paragraph kept or reworded, run
`agentik decisions prefer add --section S --title T --text X --source "survey item N"`.
For a candidate, `--source` is the pointer to its first occurrence, such as an ADR number,
a question number or a date. Then run `agentik decisions prefs --lint` and
`agentik decisions prefs`. When `prefs --lint` prints a warning, state it to the person.
State to the person each `prefer:` line the tool printed and
each paragraph left out, and end the session.
