---
description: Enter the owner's answer to open question N in the ledger
argument-hint: "N (--pick L | --other T) --source S [--text P | --add S] (--area A | --amends M [--shorter] [--title T] [--move-to A] | --no-entry) [--into PATH] [--every-turn] [--preview]; format 2: N (--pick L | --other T) --source S [--area A | --no-entry] [--preview]"
allowed-tools: Bash(agentik-decisions *)
disable-model-invocation: true
---

Run `agentik-decisions answer $ARGUMENTS` and relay its output verbatim. Run it only on
the owner's answer: a pick from AskUserQuestion, or the text on the question's
**Your answer:** line. `answer` reads the question's **Your answer:** line and the
text under it: text that names an option takes only `--pick` of it, and any other
text only `--other`, whose Answered line keeps the owner's words. `--text` is the entry's body only, never its bold title
or its `(date; source)` tail, which `answer` writes; a `--text` holding either
is refused. It is needed except with `--no-entry`; with `--amends M` it is the
whole paragraph in force after the answer, every sentence that stays with the
change made: one that drops a sentence is refused unless `--shorter`, and
`--add S` in its place appends S to the paragraph as it stands. `--title T`, with `--amends M` alone, replaces M's bold title with T, on the owner's word to retitle, and prints the old one as `retitled:`. `--amends M`
writes M's tail in form T2, its first date, a count of the older amendments and
this one whole, and prints the tail it cut as `tail was:`. A line no part of its
block takes, and a line whose digest the block's base line lacks (the `<!-- decisions: base ... -->` line `new` and `ask` write under its heading), refuse `--pick`; `--other` keeps them in the Answered line, and a commit moves nothing. A block with no base line, or more than one, is the owner's line by line: `--pick` exits 2, naming no line, and `--other` keeps every line of it in the Answered line; then `new` puts the question again when it stays open. `answer` runs no git.
One of `--area`, `--amends` and `--no-entry` is required. `--area A` resolves
as `agentik-decisions show --area A` does, a unique prefix included, but among the
headings above the legacy marker only, and `Every session` and `Every session of the tree` only by their whole names; the output names the heading it matched,
and a name no heading matches makes a new area. `--move-to A`, with `--amends M` alone, moves the amended entry last under A, resolved as `--area` is.
`--into` names the CLAUDE.md that holds the ledger's block when
it is not the one beside the ledger; pass the same `--into` that
`agentik-decisions render` uses. The block is loaded on every turn: its line
names its growth, and growth under `Every session`, or of the tree's file under `Every session of the tree`, is refused, exit 2, unless `--every-turn`, passed
only on the owner's word. `--preview` makes every check, prints the entry, each file's diff and its bytes beside the ceiling, and writes nothing. On a format-2 ledger the decision is draft ADR N, so `--amends`, `--text`, `--add`, `--shorter`, `--title`, `--move-to`, `--every-turn` and `--into` are refused. A pick of the first option over draft N accepts the draft as `accept` does, with `--source` after the question's number. Any other pick appends the answered line to `decisions/answered.md` and leaves draft N for the next batch, or, with no draft, writes one under `--area A`. `--no-entry` writes the answered line alone, and is refused beside a draft: `reject N --reason R` first.
