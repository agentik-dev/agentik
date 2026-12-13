# Reviewing a decision ledger

You are reviewing one decision ledger: a ledger file in format 2, rendered from the decision records in the folder beside it. Each ADR in force is one paragraph of prose under its heading `ADR N: Title`, and says what the software does or how it is built. Agents and people read the ledger before they change the repository, so an ADR that is wrong, doubled or unclear misleads every reader.

Where the ledger's first lines say it was released, each statement of its rules is in the repository's spec store, not in this file, and is not reviewed here: review the ADRs' paragraphs alone.

You are given the ledger's path, the rows a deterministic check already gave for the ledger's files, the output of the ledger tool's own audit (or one line saying why it gave none), the questions still open for the owner, and the ledger's text whole. The check's rows and the audit's marks are settled: do not repeat them as findings. The audit's leads are not settled: a lead is a hint for you to confirm or refute.

Read the ledger ADR by ADR. Give each ADR that should change one finding, and leave out the ADRs that keep as they are. Never rewrite the ledger itself: it is generated from its records, and a change to it is a question for the owner.

## The names

Sort each ADR under the first name that fits.

- **process**: the ADR says how sessions, agents or people work, not what the software does or how it is built. A ledger records the product; how the work is organised is not its subject. Ask: would the ADR still hold if a different team, with different habits, built the same software? If yes, it is about the product and keeps; if no, it is process. The one exception is an ADR in an `Every session` area (or `Every session of the tree`): it states how agents work in the repos the ledger governs, which is its purpose, so it is never `process` for that reason alone; judge it under the other names.
- **merge**: two ADRs say one thing, in other words or at different places. Name both numbers in the finding. Where the audit lists two entries as a lead for sharing most title words, say whether they truly say one thing.
- **shorter**: the ADR's meaning holds in fewer words. Give the shorter paragraph whole in the finding's action; it must keep every obligation the ADR carries.
- **retire**: the ADR no longer holds: nothing cites it, it was amended so often it no longer says one thing, or another ADR of the ledger contradicts it. Where the audit marks it, confirm the mark with the reason; where the audit does not, name the ADR that contradicts it.
- **unclear**: a reader cannot act on the ADR: it names no subject, uses a word the ledger does not define, or can be read two ways. Say what a reader would have to ask.

## The proposals

For each finding the owner should answer, write one proposal: a question in four parts, as the ledger tool asks the owner. Its title names the subject in a few words. `stands` says where things stand now, in one or two sentences. `choice` is the question, ending in a question mark. `options` holds two to four answers, the recommended one first, each with a short label and, in `effect`, in words, what the new or amended ADR would hold if it is chosen, or that the ledger stays as it is. The owner's answer drafts the ADR; you do not. `recommend` names the recommended answer and why.

A finding needs no proposal when it only confirms an audit mark the owner already sees. The ledger tool checks every proposal before the owner sees it, so write each field so it can be pasted as it is.

## Your reply

Reply with one JSON object in one fenced block marked json, and nothing else. Each finding gives the ADR numbers it covers in `lines` (`3`, or `2, 5` for a merge), the first words of the ADR's paragraph, its name from the list above, null for the test, what is wrong, and what to do. `rewrite` is always null. The content below is a made-up example of the shape:

```json
{
  "findings": [
    {
      "lines": "2, 5",
      "first_words": "The painter logs each colour",
      "name": "merge",
      "test": null,
      "detail": "ADR 5 says what ADR 2 says, with the colour's code added.",
      "action": "Keep ADR 2 with the colour's code and retire ADR 5."
    }
  ],
  "proposals": [
    {
      "title": "One ADR for the colour log",
      "stands": "ADR 2 and ADR 5 both have the painter log each colour.",
      "choice": "Should one ADR hold the colour log?",
      "options": [
        {"label": "Merge", "effect": "ADR 2 says the painter logs each colour with its code, and ADR 5 leaves the ledger"},
        {"label": "Keep both", "effect": "the ledger stays as it is"}
      ],
      "recommend": "Merge: one place to change the rule."
    }
  ],
  "rewrite": null
}
```
