---
name: ask
description: >
  Ask the owner a repo's open questions (OPEN-QUESTIONS.md) in one batch through
  AskUserQuestion, then enter each answer with agentik-decisions answer.
allowed-tools: Bash(agentik-decisions *), AskUserQuestion
---

# Ask

The owner is asked once per session, in one batch: when the session blocks on the owner, or at close.
Owner questions keep the voice of a question, as the `decisions` skill states it, and use plain domain
and software-engineering terminology (`session`, `handoff`, `task`, `spec`, `status bar`, `test queue`),
`metaphor_budget: 0` (never coined spatial or architectural metaphors like `window`, `door`, `seat`,
`sitting`), zero bare internal row IDs without plain meaning first, and zero `U+2014` em-dashes.

1. Each block carries a base line under its heading, `<!-- decisions: base ... -->`, which `new` and `ask` write:
   a line whose digest it lacks is the owner's typing, committed or not, so a commit moves nothing; a block with
   none, or two, is the owner's whole. `ask` names such a block in a warning and does not ask it: run
   `agentik-decisions answer N` for it first (`--other`, then `new` when it stays open, for a block with none or two), from that text, which `answer` reads, or, when
   the words ask something back rather than answer, quote them to the owner in this session's ask. A line typed
   above its **Your answer:** line takes `--other`, which keeps those lines in the Answered line. The answer
   line counts too, or text under it. Text that names an option takes `--pick` with that option; `answer`
   refuses any other pick and `--other`. Any other text, a label with a condition or free words, takes
   `--other`, restated; `answer` refuses `--pick` for it and keeps the owner's words in the Answered line. Only
   then run `ask`, or `ask N...` for the ones named: it renders through respeak once each open question not rendered since
   its text changed (stderr says how many first), writes them back and prints a JSON list of AskUserQuestion calls (a warning with exit 0: the text stayed; exit 2: an
   unknown N or a held lock). Commit OPEN-QUESTIONS.md and DECISIONS.md by path, then ask the owner. A question the lint refuses is not asked; its warning names the fault.
2. Pass each call to AskUserQuestion as it stands, back to back in one turn.
   Never reword a question, a label or a description.
3. For each answer, run
   `agentik-decisions answer N (--pick LABEL | --other TEXT) --source S [--text P | --add S] (--area A | --amends M [--shorter] | --no-entry) [--into PATH]`,
   and `--every-turn` after it only on the owner's word.
   `--pick` takes the label chosen. For "Other", `--other` carries the owner's text, restated in plain
   words. `--source` carries the tail's source: the owner's word, where it was given, and the file that
   records it, such as `the owner's word, given in this session and recorded in <session handoff>`.
   `--text` is the entry's body only, never its bold title or its `(date; source)` tail: `answer` writes both,
   and refuses a `--text` that opens with a bold title or ends in a dated tail. `--area` names the area
   of a new entry N: choose it from the ledger's `###` areas, which `agentik-decisions show --area NAME`
   lists, exiting 2, when NAME matches none; name a new one only when none fits. `answer` resolves `--area`
   as `show` does, so a unique prefix reaches the existing area, and two matches are refused; it skips the
   headings below the legacy marker and takes `Every session` only by its whole name. `--amends M` replaces
   the paragraph of entry M, and `--no-entry` enters an answer that changes no entry. With `--amends M`,
   `--text` is the whole paragraph in force after the answer: every sentence of M that stays, with the
   change made, never the change alone; M's title stays, and its tail takes form T2, its first date, a
   count of the older amendments and this one whole (`tail was:` prints a cut). The run prints `replaced:`
   with M's old paragraph; a `--text` that drops a sentence of M is refused unless `--shorter`. `--add S`
   in place of `--text` appends S to M's paragraph as it stands. An answer that makes the block larger under
   `Every session` is refused, since every turn loads it: pass `--every-turn` only on the owner's word.
   A line no part of its block takes, such as text typed off the **Your answer:** line, and a line the
   block's base line lacks, such as words typed into an option, refuse `--pick`: they are the owner's, so
   run `--other`, which keeps them in the Answered line, as it keeps every line of a block with none or
   two. When the ledger's block lives in a CLAUDE.md that is not beside it, pass the same `--into` that
   `agentik-decisions render` uses: the cross-repo ledger's block is in the user-level CLAUDE.md,
   `--into ~/.claude/CLAUDE.md`.
4. A result with `afkTimeoutMs` is no answer: the question stays open, and it is not asked again this session.
5. A session without AskUserQuestion, such as a relay child, runs `agentik-decisions ask` at close for the
   render alone. The owner answers on the **Your answer:** line, and the next attended session enters that
   answer with `agentik-decisions answer`.
6. On a format-2 ledger, whose `DECISIONS.md` opens with `format: 2`, steps 1, 2, 4 and 5 hold, with two changes to step 1: `ask` writes OPEN-QUESTIONS.md alone, so the commit holds that file alone, and an answer to a question with no draft N, `--other` included, names `--area A` or `--no-entry`, since `answer` refuses one with neither. The batch is `ask`'s output passed as it stands: the open questions, then one `Accept` question listing the drafts ready to accept.
   Enter a question's answer with `agentik-decisions answer N (--pick LABEL | --other TEXT) --source S [--area A | --no-entry]`; no other flag of step 3 applies. Then state to the owner, verbatim, the `Recorded:` lines it prints, or the draft it leaves.
   Enter `Accept all` with `agentik-decisions accept N... --source S` for the drafts listed. Enter `Accept all but` with the same, less each ADR the owner named in the answer's note or free text; with none named, record nothing. `Discuss first` records nothing. `accept` runs only in the main working tree, on the ledger's branch: run it there, never in a linked worktree, where it is refused.
   State the `Recorded:` and `Left in draft ADR M:` lines verbatim. A draft not recorded enters the next session's batch and is not asked again in this one.
7. On a format-2 ledger, a `Preference` question asks whether P<n> still holds after two ADRs departed from it. Enter every pick with `agentik-decisions prefer confirm P<n> --source S`, so its count of departures starts again; `Keep P<n>` needs nothing more.
   For `Add the exceptions`, draft P<n>'s paragraph with the departures as cases where it yields, and file it with `agentik-decisions new`, its recommended option that paragraph. For `Reverse P<n>`, draft the reversed paragraph the same way, and name in the question's text the ADRs `agentik-decisions prefs --drawn P<n>` lists.
   A question whose recommended option is a preference's paragraph is entered in two steps. First `agentik-decisions answer N --pick L --source S --no-entry`. Then, for a pick of that option, `agentik-decisions prefer add --section S --title T --text X --source "question N"`, or `prefer reword P<n> --text X --source "question N"`, or `prefer reverse P<n> --title T --text X --source "question N"`. State to the owner the `prefer:` line it prints.
