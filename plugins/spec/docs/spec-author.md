# Writing a requirements file: the `author` skill

The skill `author` leads a person on the product side from what they want to a requirements file
([requirements-1.md](requirements-1.md)) that `agentik spec lint` passes. It interviews the
person, writes each answer down in their words first and as sentences of the format second,
reads the sentences against each other before it offers the file as ready, and takes the file in
when the person says it is ready. A session runs it through the file
`plugin/skills/author/SKILL.md` of the plugin; this page states the same procedure for a person.

The ids on this page: `G1` is a goal, `N1` a non-goal, `R1` a requirement group and `R1.2`
sentence 2 of that group, `Q1` a quality and `?1` an open question of the file.

## The interview

The session asks in this order, a few questions at a time:

1. the area and its key, the short name of the file, as `tool-loans`: a lower-case letter, then
   lower-case letters, digits and `-`, 32 characters at most;
2. who uses it and what they want from it: the goals, each with a number;
3. what it must not become: the non-goals;
4. for each thing a user does, what the product does in answer, and how much it matters:
   `must`, `should` or `could`, the priority of the sentence's group;
5. the qualities: speed, limits, and what happens on a failure;
6. what is still unknown: the open questions.

It never invents a requirement the person did not state. A gap it sees is asked as a question,
or written under `## Open questions` naming the ids it bears on. A line the person states with no
priority is not placed by the session: it asks which of `must`, `should` or `could` it is before
it writes the line.

The file is `requirements/<key>.md` at the top of the records holder, the git checkout that holds
the product's working records, with `status: draft` and `revision: 1` for a new key. After each
write the session runs `agentik spec lint requirements/<key>.md` until it passes, fixing the
form itself and asking the person only where a fix would change the meaning. Once the file is
written and the lint passes, `agentik spec intake requirements/<key>.md --dry-run` shows the place
is right: it writes nothing and exits 1, printing `the status is draft`, an exit expected there.
Where it prints lint findings in place of that line, the lint has not passed yet. Where the file
is elsewhere it
exits 2 and names the path the file belongs at, in the checkout the records setting names. The
file moves there, and every later command takes that path in place of `requirements/<key>.md`,
with the intake log and the proposals log beside it under `<key>/`. A file that exists is edited only on the
person's word, and its revision number stays as it is until the person marks it ready.

Where the key has an intake log, the lint reads it from the first write on,
`agentik spec lint requirements/<key>.md --history requirements/<key>/intake.jsonl`, with
`--proposals` added where the key has a proposals log, so a change that would be refused at the
intake is refused while the person is still there. An id is never renumbered and never defined
again. An id that leaves the file gets a line under `## Removed`, as `- R2.3: <reason>`, and a
group's removed line stands for each of its sentences ([requirements-1.md](requirements-1.md#ids)).

## How an answer becomes a sentence

The session shows each line it writes beside the words it came from. The words are the
person's, from [the scripted person](../tests/author_script.md); the lines are those of
[examples/tool-loans.md](examples/tool-loans.md).

| the person's words | the line of the file |
|---|---|
| Call it tool-loans, and the title is Tool loans. | `key: tool-loans` |
| We want fewer than 2 tools a year lost. | `- G1: Fewer than 2 tools a year are lost.` |
| a member should find out whether a tool is in within 1 minute, without coming to the shed. | `- G2: A member learns whether a tool is in within 1 minute, without coming to the shed.` |
| we never take payment for a loan. | `- N1: Taking payment for a loan.` |
| we don't deliver tools to anyone's home. | `- N2: Delivering tools to a member's home.` |
| When a member borrows a tool, the app marks it as out | `- R1.1: When a member borrows a tool, the app shall mark the tool as out.` |
| the tool is due back two weeks after the day of the loan. | `- R1.2: When a member borrows a tool, the app shall set the loan's due date 14 days after the day of the loan.` |
| When a volunteer records a tool coming back, it's in again. Those are musts. | `- R1.3: When a volunteer records a tool's return, the app shall mark the tool as in.` |
| Instead, while a member has a loan past its due date, they can't borrow anything new. That's a must too. | `- R1.4: While a member has a loan past its due date, the app shall refuse that member a new loan.` |
| If the counter loses its network connection, the volunteer must still be able to record loans and returns, and the app sends them when the connection is back. | `- R1.5: If the counter loses its network connection, then the app shall let the volunteer record loans and returns and send them when the connection is back.` |
| A day before a loan is due, send the member a text that names the tool and the due date; that one is a should. | `- R2.1: When a loan is 1 day from its due date, the app shall send the member a text message that names the tool and the due date.` |
| It would be nice if a member could reserve a tool that is out, and we'd hold it for them for 2 days after it comes back: a could. | `- R3.1: While a tool is out, when a member reserves it, the app shall hold the tool for that member for 2 days after its return.` |
| The check whether a tool is in has to answer in 2 seconds or less, measured from the app's log over a week. | `- Q1: Lookup time. Scale: seconds from the check whether a tool is in to its answer. Meter: the app's log over one week. Must: 2 or less.` |
| We haven't settled whether a member under 18 may borrow a power tool. | `- ?1 (R1.1): May a member under 18 borrow a power tool?` |

A priority belongs to a group, so the sentences the person rates alike share one group: the
three musts are `R1`, the should is `R2` and the could is `R3`. A failure the person names as a
must joins the must group. The open question names `R1.1`, the sentence its answer would change.

## The pass between sentences

Before it offers the file as ready, the session reads every sentence and quality against every
other, and each of them against each goal, each non-goal and each open question, for the six
kinds below; those are the pairs it counts. The lint checks form
alone: each line of this table passes it. Each finding is put to the person with the two lines
side by side, and the person's choice is written into the file. The session reports how many
pairs it read and what it found, and says so where it found nothing.

| kind | one line | the other line | what the person is asked |
|---|---|---|---|
| the same trigger, with responses that cannot both hold | `R4.1: When a member reserves a tool that is out, the app shall add the member to the tool's waiting list.` | `R4.2: When a member reserves a tool that is out, the app shall refuse the reservation.` | When a member reserves a tool that is out, is the member put on the waiting list or refused? |
| two limits on one quantity that disagree | `R1.2: When a member borrows a tool, the app shall set the loan's due date 14 days after the day of the loan.` | `Q2: Loan length. Scale: days from a loan to its due date. Meter: the loans of one month. Must: 7 or less.` | Is a loan 14 days long, or 7 days at most? |
| a sentence a non-goal rules out | `N1: Taking payment for a loan.` | `R1.4: If a member returns a tool after its due date, then the app shall charge the member a late fee of 1 euro for each day late.` | The app never takes payment, yet charges a late fee: which holds? |
| a sentence stated twice in two groups | `R1.3: When a volunteer records a tool's return, the app shall mark the tool as in.` | `R5.2: When a volunteer records a tool's return, the app shall show the tool as in.` | These say the same thing: which group keeps it? |
| a sentence that depends on an open question | `?1 (R1.1): May a member under 18 borrow a power tool?` | `R6.1: When a member under 18 borrows a power tool, the app shall ask a volunteer to confirm the loan.` | R6.1 assumes the answer to the open question: is the question settled, or does it name R6.1 too? |
| a response with no trigger a user can cause | `R7.1: When a tool is repaired, the app shall mark the tool as in.` | `R1.3: When a volunteer records a tool's return, the app shall mark the tool as in.` | Nothing in the file lets anyone tell the app a tool is repaired: who records a repair, and how? |

## Ready

The session sets `status: ready` on the person's word alone, never because the pass found
nothing. A new key keeps `revision: 1`; a key taken in before takes the revision one above the
last it was taken in at, the highest `<n>` of its frozen copies `requirements/<key>/<n>.md`. Then:

1. Where the key has an intake log, the lint reads it as history:
   `agentik spec lint requirements/<key>.md --history requirements/<key>/intake.jsonl`; where
   the key also has a proposals log, the lint reads both:
   `agentik spec lint requirements/<key>.md --history requirements/<key>/intake.jsonl --proposals requirements/<key>/proposals.jsonl`.
2. The intake takes the revision in: `agentik spec intake requirements/<key>.md`. It writes the
   frozen copy, the file of this revision kept as it is now for the product's builders to read, and
   one line of the intake log, the list of the revisions taken in; it prints the delta, and
   commits nothing.
3. The session tells the person what the intake printed, and that turning the file into the
   product's behaviour statements is the execution side's work ([spec-convert.md](spec-convert.md)).

A draft is never taken in: the intake refuses it, and the session does not run it on one but
with `--dry-run`, to check the place.

## A worked example

The scripted person's answers are [tests/author_script.md](../tests/author_script.md), in eight parts. Answer 4
holds a late fee of 1 euro for each day late, beside answer 3's "we never take payment for a
loan". The first draft, [examples/tool-loans-contradiction.md](examples/tool-loans-contradiction.md),
passes the lint with both:

```
reqlint: requirements/tool-loans.md: ok, revision 1, draft, 7 sentences
```

The pass reads the file's 7 sentences and 1 quality against each other, 28 pairs, and each of
those 8 against its 2 goals, 2 non-goals and 1 open question, 40 pairs: 68 pairs in all. It finds
one: a sentence a non-goal rules out. It puts the two lines side by side:

> N1: Taking payment for a loan.
>
> R1.4: If a member returns a tool after its due date, then the app shall charge the member a
> late fee of 1 euro for each day late.
>
> The app never takes payment, yet charges a late fee: which holds?

The person answers, in answer 7, "Drop the fee. Instead, while a member has a loan past its due
date, they can't borrow anything new. That's a must too." R1.4 is written again from those
words, in the `must` group the person named, and the file is
[examples/tool-loans.md](examples/tool-loans.md). The person says ready; the session sets
`status: ready`, and with no intake log the intake runs alone:

```
$ agentik spec intake requirements/tool-loans.md
added: G1 G2 N1 N2 R1.1 R1.2 R1.3 R1.4 R1.5 R2.1 R3.1 Q1
intake: tool-loans revision 1 taken in (last none): requirements/tool-loans/1.md
```

At a first intake every id is `added`. The intake wrote `requirements/tool-loans/1.md` and
`requirements/tool-loans/intake.jsonl`; the person commits them with the live file.
