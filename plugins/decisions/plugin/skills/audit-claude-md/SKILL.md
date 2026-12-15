---
name: audit-claude-md
description: >
  Go through a CLAUDE.md with its owner: what its hand-written lines cost on
  every turn, which are rules for the ledger, and which can leave.
argument-hint: "[<file>]"
disable-model-invocation: true
allowed-tools: Bash(agentik decisions *), Bash(agentik-decisions *), Bash(agentik session gates*), Bash(agentik consult review *)
---

# Audit a CLAUDE.md

Every line of a CLAUDE.md is loaded on every turn of every session started under its
folder. A line earns that only when a session would act differently without it. The
owner typed this command, so the owner's word is present; the owner still says yes
before anything is written.

The file is `$ARGUMENTS`, or the `CLAUDE.md` at the repo's top. You audit its
hand-written lines. The block between the GENERATED markers is the ledger's text, and
`agentik decisions audit` reads that.

- If `agentik consult` is not found, say so and stop: its review gives the findings,
  and this skill applies no rubric of its own.
- If step 1 says there is no ledger, stop: `/decisions:init` starts one, and a rule you
  find needs a ledger to move into. If `agentik` is not found, `/decisions:install-cli`.
- If the file is outside this repo, go as far as step 4 and write nothing.

## The steps

1. **Measure.** Run `agentik decisions render --lint`, with `--into <file>` when the
   file is not the `CLAUDE.md` beside the ledger. Keep its line that says what the file
   loads, and each warning about a hand-written line. Read what a session here loads
   beside this file: the `CLAUDE.md` in the home folder's `.claude`, each `CLAUDE.md`
   in a folder above the repo, and each file an `@path` line imports.
2. **Review.** Run `agentik consult review --yes --json <file>`. It prints JSON in the
   shape of `agentik.doctor/1`: a `checks` list with one row for the file. A row whose
   status is not `ok` holds no review. Say its `detail` and its `remedy`, and stop. A row
   at `ok` gives in `findings` how many findings there are, and names two files:
   `output`, the review page, and `proposed`, the file as consult rewrites it, or null
   when it proposes no rewrite. The page's table has a row for each finding, in the
   columns lines | first words | name | test | detail | action. Take the findings as
   they are; add none and drop none. A finding that a line is a rule names the ledger
   entry it would be.
3. **Draft** from the row's `proposed` file: copy it to a new file outside the repo, and
   put back the block between the GENERATED markers as the file has it. With no
   `proposed` file, the draft is a copy of the file. Run `agentik decisions render
   --lint --draft <draft>`, with `--into <file>` as in step 1, and keep its line too.
4. **Show** one table, a row a finding: its lines, its first words, its name and its
   action, as the page gives them. Under it give what the file loads now and as
   drafted, each figure copied from the tool's line and never counted by you. Then give
   each rule as the entry it would be. List apart any "never" that would leave or narrow; propose that
   only when the owner asks for it.
5. **Ask once**: all of it; the moves and removals without the ledger entries; some,
   which the owner names; or nothing. On nothing, delete the draft and stop.
6. **Write through the `decisions:instruct` skill's flow**, the owner's pick standing as
   the owner's word. `agentik consult` never writes a file of the repo. Entries first:
   each rule by `agentik decisions new`, your draft its recommended option, then the
   owner's answer. A rule's line leaves the file only once `agentik decisions show N`
   prints its entry. Then the new pages. Then the hand text: when an edit-gates list
   names the file, by `agentik session gates write <file> --from <draft> --preview`, its
   diff shown. A gated file that is no list always asks: the hash alone never writes it,
   so the owner runs the preview's `on the owner's yes:` line in a terminal of their own.
   When none names it, the list first, since auto mode refuses an ordinary edit. With
   `<repo>` the repo's top level (`git rev-parse --show-toplevel`), make its `.claude/`
   folder when it is missing (`mkdir -p <repo>/.claude`), then run `agentik session gates
   write <repo>/.claude/edit-gates --from <list draft> --preview`, the draft the list with
   the file's line added, its diff shown. Read the preview's last line, whole, never a
   substring of the preview: where it is `asks: nothing; the draft only adds to the
   list`, run it again with `--expect <hash>`; on any other last line the owner runs its
   `on the owner's yes:` line in a terminal of their own. Then `agentik session gates
   write <file> --from <draft> --preview`, and the owner runs its `--expect <hash>` line
   as above. If the gate refuses and that command is not installed, print the diff for
   the owner to apply.
7. **Check and say.** `agentik decisions render --check` is clean. Say the two figures,
   what moved where, and that sessions started from now on load the new text. Offer
   the commit by explicit path, its subject `instruct: audit: <file>`.

## What you never do

- Write inside the generated block, edit a ledger by hand, or change an edit-gates
  list other than by step 6's lane.
- Reword a line that keeps, or shorten a rule on its way to the ledger: a rule cut for
  size loses its reason.
- Add a line. An audit moves and removes.
- Apply a rubric of your own, or add a finding the review did not return.
- Write before the owner's yes, or write what the owner did not pick.
