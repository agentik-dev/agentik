---
name: decisions
description: >
  Read, cite and draft a repo's DECISIONS.md entries: before touching a decided
  area, when a question needs the owner, or when cutting a packet or brief.
allowed-tools: Bash(agentik-decisions *)
---

# Decisions

A repo keeps its decisions in one `DECISIONS.md` at its root. This skill
holds the conventions for reading and drafting them with the `agentik-decisions` tool,
and it carries no data.

## 1. The ledger

- `## In force` holds `### Every session` first when present, then one
  `### <area>` per area. Each entry is one line:
  `N. **Title.** paragraph (date; source)`. The tail opens with the date, and
  a title that ends in `?` or `!` takes no period.
- `## Proposed` holds one line per open question:
  `N. **Title.** one sentence (proposed YYYY-MM-DD; OPEN-QUESTIONS.md)`.
- `## Superseded` holds one line per retired entry, naming its replacement.
- Numbers are unique across the three sections and never reused. At most 25
  entries are in force. An hq's ledger may also hold `### Every session of the
  tree`, whose entries bind every session in every repo of its tree.
- An older ledger in another shape puts an empty `## In force` and the line
  `<!-- decisions: legacy below -->` above its old text, then takes new
  entries in this shape. The text below that line is read by `show` and
  `find`, and the lint passes over it.
- A repo with no ledger gets one from `agentik-decisions init`, which writes it
  empty with its block in CLAUDE.md; over a ledger whose CLAUDE.md holds no block
  it adds the block alone. The owner runs it as `/decisions:init`.
- The owner audits a hand-kept CLAUDE.md by typing `/decisions:audit-claude-md`.
- A ledger that opens with `format: 2` is a live view: `agentik-decisions render`
  generates `DECISIONS.md` from the ADR files, and nobody edits it by hand. A decision
  is an ADR file, `NNNN-slug.md`, in the `decisions` folder beside the ledger, and a
  draft is one in that folder's `proposed` folder. An ADR's `## Decision` is prose, and
  an ADR is cited as `ADR N`. Statements, the numbered rules `N.K`, and their proof
  belong to agentik-spec.

## 2. Reading

- The `Every session` entries arrive in the CLAUDE.md block that
  `agentik-decisions render` writes, with one line for each other entry in force;
  the tree's entries arrive in the CLAUDE.md of the folder that holds the tree.
- Before touching an area, read it: `agentik-decisions show --area <name>` prints the
  whole area, and `agentik-decisions show <n>...` prints the entries named.
- `agentik-decisions find <word>` lists the entries that mention a word.
- Read by entry or by area, and never read the ledger whole.
- On a format-2 ledger, `agentik-decisions show N` and `show --area <name>` print the
  ADRs in force, `show N --full` prints ADR N's file whole, and `agentik-decisions log
  N` prints ADR N's events, oldest first.

## 3. Handing decisions to another agent

A packet or a sub-agent brief carries a `Decisions:` line naming the areas and
the entry numbers the task touches, for example `relay; 12`. Paste the output
of `agentik-decisions show` under it verbatim, so the builder reads no ledger. Never
paraphrase or trim an entry: a paraphrase is new, undecided text.

## 4. Drafting

- Only the owner's answer moves an entry into `## In force` or out of it. An
  answer enters the ledger through `agentik-decisions answer`, and an agent edits an
  entry in force only by `agentik-decisions answer --amends`, on the owner's answer.
  Its `--text` is the whole paragraph in force after the answer: every
  sentence that stays, with the change made. In every answer `--text` is the
  body only: `answer` writes the bold title and the `(date; source)` tail, and
  refuses a `--text` that opens with a bold title or ends in a dated tail.
  `answer` tells the owner's lines by the base line `new` and `ask` write under
  question N's heading, so a commit moves nothing. A block with none, or with more
  than one, is the owner's line by line: `--pick` exits 2, `ask` does not ask it, and
  `answer N --other` keeps its every line, then `new` puts it again when it stays
  open. A block the owner typed into is answered first, as the `ask` skill's step 1 says.
- Put a question with `agentik-decisions new`, in four parts: where things stand, the
  choice, what each answer sets in motion, and the recommendation. Two to four
  `--option "Label: effect"` flags name the answers, the first the recommended
  one. It writes the question into OPEN-QUESTIONS.md and a Proposed line into
  the ledger, both under the same new number.
- **The voice of a question.** The question, each option's label and effect, and the
  recommendation are written in the third person. The two parties are `the owner` and
  `the session`, each with its verb: `the owner types the answer`, `the session writes
  the draft`. Each option's label names an outcome, what happens when it is picked; it
  is no sentence the owner would be asserting and no instruction whose speaker is
  unclear. No first- or second-person word stands in any of them, possessives included,
  since such a word reads as either party's once the owner picks the option.
- On a format-2 ledger, `agentik-decisions propose --title T --area A` writes a draft
  ADR, and `agentik-decisions new` writes the question when the owner must choose. Only
  `agentik-decisions accept N... --source S`, on the owner's yes, or an `answer` that
  picks the first option over draft N, puts an ADR in force.
- Ask the owner once per session, in one batch: the ask skill runs
  `agentik-decisions ask` and puts the open questions through AskUserQuestion.
- `agentik-decisions reply N` is the owner's, at a terminal: it types his answer onto
  question N's answer line and enters nothing. A session never runs it; it enters
  the answer it finds there with `agentik-decisions answer N`.
- Settle a reversible choice inside the design, and log it
  under `## Decided without asking` in OPEN-QUESTIONS.md.
- Before taking S4 work, run `agentik-decisions backlog`, which places each item of
  NICE_TO_HAVE.md against the build order in HANDOFF.md. `agentik-decisions backlog
  --check --order HANDOFF.md <repos>` holds each row's state cell against git and exits 1
  on a stale one; `--check --write` moves a landed `building` row to
  history/handoff-done.md.
- Close a NICE_TO_HAVE.md item by opening its `finding`, or its bullet, with
  `Closed YYYY-MM-DD <sha, history file or void>: ` and then its lead, shortened so the
  row fits. `agentik-decisions expire` then lists it, with the open S4 items
  older than 14 days on no open step; it is dry, and `expire --write`, in a commit of
  its own, moves them to history/NICE-overflow.md.
- Write an entry in plain present-tense English using standard software-engineering
  terminology and zero coined metaphors. Its first sentence states the decision whole,
  and its closing parenthetical names the date and the source.
- A standing change to how sessions behave, whether an entry, a CLAUDE.md line, a
  setting or prompt text, goes through the `instruct` skill, never a hand edit: it
  places the change, shows the owner its cost and commits it as `instruct:`.

## 5. Keeping the block fresh

After the ledger changes, `agentik-decisions render` rewrites the block in the
CLAUDE.md beside it, and on its tree flag (`render --help`) the folder's file. It never
adds a block to a file that holds none: it says so, exits 2 and names `init`. `agentik-decisions
render --check` prints the diff and exits 1 when the file is stale, and a lint
problem exits 1 in every mode. `--check` and `--lint` print the file's loaded bytes
beside its ceiling; `--ceiling` makes the excess fail.

## 6. Preferences

A format-2 ledger may have a `PREFERENCES.md` beside its question file: paragraphs `P<n>`
that guide design work and bind nothing.

- Run `agentik-decisions prefs` once when a design starts, never on every turn: a
  preference left in context is followed less as the context grows.
- A design turns a preference into an ADR that names it in `drawn-from`, which
  `agentik-decisions propose --title T --area A --drawn-from P<n>` writes. Once the
  owner accepts the ADR, a review cites the ADR, `ADR N`, never the preference.
- A design may depart from a preference: its ADR names it in `departs-from`, which
  `agentik-decisions propose --title T --area A --departs-from P<n>` writes, and its
  context gives the reason.
- When two preferences conflict in a design, put the choice to the owner in the batch;
  the answer adds a yielding case to one of them.
