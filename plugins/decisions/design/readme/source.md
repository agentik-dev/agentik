# agentik-decisions

<img src="assets/icon.svg" alt="" width="56" align="left">

agentik-decisions is a Claude Code plugin that keeps what a repository has settled in one short `DECISIONS.md`, and copies the few rules every session must follow into `CLAUDE.md`.
Use it when sessions keep deciding again what you already ruled.

Install it in a terminal, then type the second line in a new Claude Code session, in your repository:

```
claude plugin marketplace add agentik-dev/agentik-commons; claude plugin install decisions@agentik
/decisions:init
```

It needs Claude Code and the system's Python at 3.9 or newer, and it works alone. From then on a session changes those two files through `/decisions:instruct`, never by its own edit.
Part of [agentik](https://github.com/agentik-dev): the other tools, and how to leave.

## Why it exists

One owner runs several Claude Code plugins in unattended relay runs, where one session hands its work to the next.
An agent reads the ledger by number or by area, and a packet carries the entries it touches verbatim.
Agents draft questions; only the owner moves an entry into force.

## The ledger

`DECISIONS.md` sits at the repository root.
`format: 2` with `decisions/` beside it makes the ledger a view of its ADR files: `render` writes it; `show`, `find`, `log` read them; `propose`, `accept`, `reject`, `new`, `answer` write them; `ask` asks; `audit` reads them; `init` adds the block to a `CLAUDE.md` beside it that holds no markers; other verbs exit 2. `show --json` prints each ADR's status and whether it is in force; its keys are in `design/adrs-json.md`. Any other but `1` makes each verb that reads the ledger (`show`, `find`, `log`, `new`, `ask`, `answer`, `reply`, `render`, `init`, `migrate`, `audit`, `propose`, `accept`, `reject`, `prefer`, `prefs`) exit 2 and write nothing, `doctor` fail and `questions` skip its dates: `format <value> is not read by agentik-decisions <version>`. A ledger that cannot be opened or decoded makes `reply` exit 2 and write nothing too, and `render --into` refuses a `DECISIONS.md` of another format.
Front matter, a title and prose may come first; then three sections, in this order:

```
## In force

### Every session

1. **Plain words.** Every entry reads as plain present-tense English. (2026-09-01; the source)

### Build

3. **One interpreter.** The tool runs under Python 3.12. (2026-09-03; the source)

## Proposed

8. **A second interpreter.** The tool also runs under Python 3.13. (proposed 2026-09-08; OPEN-QUESTIONS.md)

## Superseded

- The old gate named by hand: replaced by make (entry 5), 2026-09-05.
```

- `## In force` holds `### Every session` first when present, then one `### <area>` per area; every entry in force sits in one.
- An entry in force is one line: its number, its title in bold ending with a period, or with `?` or `!` and no period, one paragraph, and a closing parenthetical that opens with a date, then a `;` or a `,` and its source.
- A Proposed line is one sentence ending in `(proposed YYYY-MM-DD; OPEN-QUESTIONS.md)`; only the owner's answer moves it into force.
- A Superseded line holds a date and names its fate: `replaced by`, `merged into` or `lapsed with`, in any case; unnumbered lines are legal.
- Numbers are unique across the three sections and never reused.
- At most 25 entries are in force. An hq's ledger may also hold `### Every session of the tree`.
- The line `<!-- decisions: legacy below -->` ends the parsed part. An older ledger in another shape puts an empty `## In force` and that line above its old text, then takes new entries in this shape. `show --area` and `find` read below it; the lint passes over it.

## Install

The tool and the `agentik` CLI entrypoint, from a checkout:

```
make install
```

Development runs under the pyenv virtualenv `agentik-decisions` on Python 3.12, the first line of `.python-version`; `make venv` creates it, and `make doctor` checks the machine and the repository.

## The tool

`decisions@agentik` runs `agentik-decisions`, stdlib Python.

`agentik decisions [--ledger PATH] <verb>` (`decisions` is an alias until 2026-12-31); the ledger is `--ledger PATH`, before or after the verb, else `DECISIONS.md` at the git top level of the working directory, or in the deepest folder above it that a plugin's `source` in the top's `.claude-plugin/marketplace.json` registers and that holds both `DECISIONS.md` and `decisions/` (the bounded lookup); `backlog`, `expire`, `questions` and `audit` with no REPO named take the same folder.

| verb | what it does |
|---|---|
| `show <n>...` | each entry verbatim, under its section heading |
| `show --area NAME` | a whole `###` subsection; NAME is a case-insensitive prefix of its heading, an exact name wins, and a leading `The ` may be left out |
| `find WORD` | `N Title (area or section)` for each entry holding the word, ignoring case; `L<line> <heading> (legacy)` for each block below the legacy line that holds it |
| `new --title T --stands S --choice C --option "L: E" ... --recommend R [--report P]` | the four-part question in `OPEN-QUESTIONS.md`, with 2 to 4 options, the first recommended, and its Proposed line in the ledger |
| `ask [N...] [--format claude\|agy]` | the open questions, rendered once through respeak and written back, as AskUserQuestion or `ask_question` JSON |
| `answer N (--pick L \| --other T) --source S [--text P \| --add S] (--area A \| --amends M [--shorter] [--title T] [--move-to A] \| --no-entry) [--into PATH] [--every-turn] [--preview]` | the owner's answer: entry N, an amendment of entry M, or no entry; the question and its Proposed line leave, an Answered line stays; `--preview` prints the entry, each file's diff and its bytes, and writes nothing |
| `reply N (--pick L \| --say T) [--dry-run] [--yes]` | the owner's answer at a terminal, on N's answer line alone; `answer N` enters it |
| `render [--scope tree] [--into PATH] [--agents-md] [--check] [--ceiling]` | the lint, then the block in `CLAUDE.md` (and `AGENTS.md`), or PATH |
| `render --lint [--draft D]` | the lint alone, over the ledger and the `OPEN-QUESTIONS.md` beside it; clean, it prints the block's size, the loaded bytes (and D's) and its warnings |
| `render --fold-tails` | the lint, then each tail in force in form T2, as `answer --amends` writes it, then the block; HEAD must hold the ledger |
| `render --repair` | on a format-2 ledger, complete a stopped write from `.new.journal`, sweep stray temp files 60 s old or older and drop duplicate `adr` lines and blank lines from `decisions/log.jsonl`, then render; it acts only on the ledger's own files and asks at the terminal before it changes a file |
| `init [--agents-md]` | an empty ledger and its block in `CLAUDE.md` (plus `AGENTS.md`), or the block alone |
| `doctor [--json]` | the interpreter (pyenv's, or the one `install-cli` sets up), the tool and its version, the plugin, the provider, the ledger and respeak (optional: absent is a note) |
| `backlog [REPO...] [--order FILE] [--check [--write]] [--json]` | `NICE_TO_HAVE.md`'s items against `HANDOFF.md`'s build order, or FILE's steps for the repo or `suite`: S1, S2, each open step, its items, S3, S4; `S4?` unlevelled; a closed item only counts; `--check`: state vs git, 1 if stale; only `--write` writes |
| `expire [REPO...] [--order FILE] [--days N] [--write] [--json]` | closed items, and S4 or `S4?` ones over N (14) days old on no open step; dry; `--write`, once HEAD holds `NICE_TO_HAVE.md`, in a commit of its own, moves their lines to `history/NICE-overflow.md` |
| `analyze [churn] [REPO...] [--since Nd\|YYYY-MM-DD] [--until YYYY-MM-DD] [--json]` | churn from git, 14 days by default: the share of lines in charters, designs and the backlog, commits touching only those a landing, commits a charter, `NICE_TO_HAVE.md`'s rows filed and closed, the block's bytes; `not measured:` where it cannot; writes nothing |
| `audit [REPO...] [--tree FILE] [--json]` | retire and rewrite candidates, every `Every session` entry first with its block bytes; writes nothing |
| `audit --edits C [REPO]` | each commit after C that touches instruction text without an `instruct:` subject |
| `--version` | `agentik-decisions 0.55.10`, the version `doctor` compares with the one on PATH |

Over a hand-kept `CLAUDE.md`, `init` and `render` say what its own lines load; `/decisions:audit-claude-md` audits them.

The verbs that write a format-2 ledger:

| verb | what it does |
|---|---|
| `init --format 2` | `DECISIONS.md` with `format: 2`, `decisions/proposed/`, an empty `decisions/log.jsonl`, the block, and `decisions/log.jsonl merge=union` in `.gitattributes` (`render --repair` drops any identical `adr` line a union merge wrote twice) |
| `propose --title T --area A` | a draft ADR in `decisions/proposed/` under the next free number; `--renumber N` gives draft N a free one |
| `accept N... --source S [--preview]` | the drafts, all or none: each moves to `decisions/` with one log line and its digest, and `DECISIONS.md` and the block are rendered; `--preview` prints the batch and the diffs and writes nothing |
| `accept LEDGER:N[,N...]... [--preview]` | the batch form, from any folder: each target a format-2 ledger's file and its drafts. Each ledger's batch is printed in the order given, then `batch: sha256 <hex>` over each named draft and each ledger's `decisions/log.jsonl`, in that order; `--preview` writes nothing. Else, with every lock held and the digest computed again, the batch is written, all ledgers or none, only on a code shown at `/dev/tty` and typed back there; it is refused in an agent's session (an agent's variable or ancestor process). Each ADR's `source` names the terminal and the digest's first 12 characters. No bare `N`, `--ledger` or `--source`; each ledger, and each folder its lock is in, named once |
| `reject N --reason R` | draft N frozen as rejected and logged; its number stays taken |
| `new ...` | question N in `OPEN-QUESTIONS.md`, as format 1 writes it, under the next free number, and no line in `DECISIONS.md` |
| `answer N (--pick L \| --other T) --source S [--area A \| --no-entry] [--preview]` | the owner's answer; question N leaves. A pick of the first option over draft N accepts the draft as `accept` does. Any other pick appends `- N. Title: LABEL (DATE; S)` to `decisions/answered.md` and leaves draft N, its decision moved into its context, for the next batch; with no draft, `--area A` writes one. `--no-entry` writes the answered line alone |
| `ask [N...]` | the open questions, writing `OPEN-QUESTIONS.md` alone, then an `Accept` question over the drafts ready to accept |

`accept`, `reject`, `answer` and `propose --renumber` run only in the main working tree, on the branch the front matter's `branch:` names (`main` by default). `answer` refuses format 1's `--amends`, `--text`, `--add`, `--shorter`, `--title`, `--move-to`, `--every-turn` and `--into`, since on a format-2 ledger the decision is draft ADR N.

An ADR's decision is prose. Statements, the numbered rules `N.K`, and their proof belong to agentik-spec (ADR 10), and `agentik spec propose` writes one. `accept` refuses a draft whose `## Decision` holds a line `- N.K ...` or `- retires A.B`. A log written before 0.52.0 still reads: the fold passes over its `adds` and `retires`.

### Preferences

A preference is one paragraph of `PREFERENCES.md`: the choice the owner prefers, as "X even over Y", why, where it applies and where it yields. It guides a design and binds nothing.

| verb | what it does |
|---|---|
| `prefer add --section S --title T --text X [--replaces user:P<n>\|tree:P<n>]`, `prefer reword P<n> [--section S] [--title T] [--text X]`, `prefer reverse P<n> --title T --text X`, `prefer retire P<n>`, `prefer confirm P<n>`; each `--source S [--preview]` | one line on `preferences/log.jsonl`, and `PREFERENCES.md` rendered from it, beside the question file; `add` issues the next `P<n>`; `confirm` keeps `P<n>` as worded and starts its count of departures again; a reused `P<n>` or a capital RFC 2119 keyword is refused; `--preview` prints the line, the checklist but for `retire` and `confirm`, each warning and the diff |
| `prefs [ID...] [--lint]`, `prefs --drawn ID`, `prefs --departs ID`, `prefs --axes` | `P<n> Title (section)` and its paragraph, each in force or named; `--lint`: each problem, exit 1; `--drawn`, `--departs` and `--axes`: below |

```
$ agentik decisions prefer add --section 'State and moving parts' --title 'Files before a service' --text '`spoold` keeps its state in plain files under one directory, even over an embedded database or a second daemon, because an operator can read, back up and repair a file with tools already on the host. This covers queue state, job metadata and history. It yields when several hosts write one queue at once.' --source 'survey item 1'
prefer: P1 add, Files before a service; PREFERENCES.md 594 B
```

I6: `PREFERENCES.md`, where it exists, equals its render from the log; `render` writes it, and `render --check` names a hand edit's line.

Three files may hold preferences. The user's file sits beside the ledger that the generated block of `~/.claude/CLAUDE.md` names. The tree's file sits beside the ledger that the block of the `CLAUDE.md` in the folder above the repo's checkout names. The third is the repo's own file. `prefs` prints the set in force, the user's file first, each preference as `user:P<n>`, `tree:P<n>` or `P<n>`. A repo's `add --replaces user:P4` leaves `user:P4` out of that set. `render` reads no file above.

An ADR names preferences in two front-matter keys, which `propose --drawn-from ID` and `--departs-from ID` write; the design's ADR 9 carries `drawn-from: P1`. `prefs --drawn P1` lists this ledger's ADRs in force drawn from `P1`, and `prefer reverse P1` prints the same list. `prefs --departs P1` counts the accepted ADRs that depart from `P1` since its last change.

At a count of two, `ask` puts a `Preference` question on `P1` between the open questions and `Accept`: `Add the exceptions` (recommended), `Keep P1` or `Reverse P1`. A batch holds at most four, and `ask P1` asks one alone. The `ask` skill enters each pick with `prefer confirm P1`, and files a drafted rewording or reversal as a new question.

A session keeps `preferences/candidates.md` by hand, one line per preference inferred from one choice; no verb reads or writes it, and `prefs --lint` does not look at it.

`prefs --axes` prints the design axes file in effect, twelve design choices that a preferences survey asks about, and names on stderr its path, or `the plugin` for the shipped file. An `axes.md` in `preferences/` beside the question file of the repo's, the tree's or the user's ledger replaces the plugin's file whole, the nearest first; that file is beside the ledger unless the repo keeps it outside its clone. A file with a problem exits 2 and prints each as `<path>:<line>: <sentence>`.

First capture: `init` writes no preferences file, and the skill `/decisions:preferences`, which only a person starts by typing its name, builds the first one in about 15 minutes. It reads the ADRs and answered questions for choices between alternatives, then runs a survey of the axes left open, with no option marked as recommended. It runs each drafted paragraph through `prefer add --preview`, and the person confirms the draft once: keep, reword, too strong or drop. A kept or reworded paragraph is written with `prefer add`; a too strong one becomes a line of `preferences/candidates.md`.

### Milestones

A log may hold `milestone-open` and `milestone-accept` lines, which an earlier version of the tool wrote. `log` prints them, the lint reads past them, and no verb writes one. Acceptance tests and milestones are agentik-spec's.

### Migration

`migrate --plan` prints what an import of a format-1 ledger as format 2 would do: for each entry in force its bytes, sentences, clause markers, amendments and sentences by class, then what would not become an ADR with a statement, the next free number and the lint problems that block the import. It writes nothing and takes no lock, so it runs in any checkout, on any branch or outside git. A sentence is `evidence` when it holds a commit hash, a test's name or the word `verified`, `history` when it holds a date or a word such as `measured`, and `normative` otherwise. `migrate --import` makes each entry in force an ADR in prose, its paragraph verbatim as its decision. It moves the old file and the Answered lines beside it to `decisions/archive/`. It runs in a linked worktree too and commits nothing. It refuses a format-2 ledger, a lint problem of the ledger or its question file, a `decisions/` folder that holds a file, an entry numbered 0, an entry whose tail holds no date and an `--into` file with no block. A ledger imported before 0.47.0 holds ADRs with one statement `N.0` each, and a `convert` line rewrote some of them in place. Both still fold and lint, and since 0.52.0 no verb writes either. After the import, `show N` for a number only the archive holds prints `N is no ADR; the archive holds it:`, then each of its lines in `decisions/archive/` as `path:line (where): text`. `show --area` and `find` also read the archive's legacy text, with `legacy` before a heading shaped like `N.K`, as in `### legacy 02.1 Old`.

### ADRs in prose

An ADR's `## Decision` is a decision in prose. An ADR in prose names the ADRs in prose it replaces as `supersedes: N` or `supersedes: N, M` in its front matter; once it is accepted, each is superseded. `migrate --import` (0.47.0) makes each entry in force of a format-1 ledger an ADR in prose. A ledger that `release` (0.49.0 to 0.51.0) put in prose keeps its `release` lines, which still read, and its view's head line names agentik-spec.

### Examples

One example per verb:

```
agentik decisions show 4                # entry 4 under its heading
agentik decisions show --area relay     # the whole Relay area
agentik decisions find interpreter      # the title line of each entry that names it
agentik decisions new --title "Pin the interpreter" --stands "It runs under 3.12." --choice "Pin 3.12, or follow the newest?" --option "Pin: Keeps one interpreter." --option "Follow: Tracks releases." --recommend "Pin 3.12."
agentik decisions ask                   # the open questions as AskUserQuestion calls
agentik decisions answer 9 --pick pin --source "this session" --text "Pin 3.12." --area build
agentik decisions render                # write the block into the CLAUDE.md beside the ledger
agentik decisions render --check        # exit 1 and the diff when the block is stale
agentik decisions backlog               # this repository's backlog against its build order
agentik decisions audit --edits HEAD~20  # instruction text changed outside the lane
```

`new` appends `## N. T` to the `OPEN-QUESTIONS.md` beside the ledger, before `## Decided without asking` when that heading exists, with or without text after it:

```
## 9. Pin the interpreter

**Where things stand.** It runs under 3.12.

**The choice.** Pin 3.12, or follow the newest?

**What each answer sets in motion.**

- **Pin (Recommended).** Keeps one interpreter.
- **Follow.** Tracks releases.

**Recommendation.** Pin 3.12.

**Your answer:**
```

An optional **Report.** paragraph comes before the answer line.
`new` also appends the Proposed line for N, the recommendation's first sentence, which runs past `e.g.`, `i.e.`, `etc.` and `vs.`, and creates `## Proposed` before `## Superseded` when it is absent.
N is one more than the highest number in the ledger and in `OPEN-QUESTIONS.md`, so an answered question keeps its number as an entry.
When `OPEN-QUESTIONS.md` is absent, `new` creates it with a `# Decisions for the owner` heading and an empty `## Decided without asking`.
The read, the number and both writes run under `.new.lock` beside the ledger, so parallel runs take distinct numbers, and both files are written or neither is.
An empty part, or a title the ledger's lint cannot take, exits 2 and writes nothing; a title may hold a single `*`, as in a backticked `*.md`, but not `**`.
So does an option count outside 2 to 4, a label over five words or holding `(Recommended)`, a choice that does not end in `?`, or a sixth open question.
The first label holds at most four words, since ` (Recommended)` follows it, and no label is `Other` in any case, since AskUserQuestion adds that option itself.

`ask` skips, with one warning each, a block with text on or under its **Your answer:** line, which `answer N` enters first, and a block the lint refuses.
It puts the other open blocks through respeak's renderer once, with a contract that keeps headings, numbers, bold labels, option labels and ` (Recommended)` and rewrites only prose.
It writes the rendered blocks back under `.new.lock`, both files or neither, keeping any block that lost a label, emptied a part, gained prose outside its parts, or was edited during the render, and refreshes each Proposed line.
It prints one call per four questions: header `Decision N`, question from where things stand and the choice, and each option's label and effect.
With respeak absent, a failed render, or an unwritable directory, the text stays, stderr warns once, and exit is 0; a failed render names the first error line.
A session without AskUserQuestion runs `ask` for the render alone; the owner answers on the **Your answer:** line.

`answer` takes the owner's answer to question N: `--pick` a label, ignoring case and ` (Recommended)`, or `--other` the owner's text restated.
`answer` reads the owner's text on the **Your answer:** line and under it: text that names an option takes only `--pick` of it; other text, a line no part of the block takes and a line its base line (`new` and `ask` write it) lacks refuse `--pick` and stay in the Answered line under `--other`, as `Other: X; the owner's line: T`, never in the ledger; a block with none or two is all the owner's; `ask` skips it.
One of `--area`, `--amends` and `--no-entry` is required.
It writes entry N under the `###` area `--area` names, as `N. **Title.** P (DATE; the owner's answer to decision N, S)`, with no period after a title ending in `?` or `!`.
`--area` resolves as `show --area` does, a unique prefix included, and the output names the heading matched; two matches exit 2, and an unmatched name makes a new area.
`--amends M` replaces entry M's paragraph and writes its tail in form T2, `(FIRST; amended K times, A to B; amended DATE, source)`; the tail it cut prints as `tail was:`, and git keeps the whole tail. It exits 2 when M's tail is missing or does not open with a date; `--no-entry` changes no entry.
`--text` is the body only: `answer` writes the bold title and the tail, and a `--text` holding either exits 2.
With `--amends M`, `--text` is the whole paragraph in force after the answer; the old one prints as `replaced:`, and a `--text` that drops a sentence of it exits 2 unless `--shorter`; `--add S` in its place appends S to the paragraph as it stands. `--title T` retitles M and prints the old title as `retitled:`.
The block is loaded on every turn: `answer` and `render` name its growth, `X B to Y B, +D B`, and an answer that makes it larger under `Every session` exits 2 and writes nothing, naming the tail note's share when that grows; an entry outside `Every session`, listed by title only, or `--every-turn` lets it through.
`--move-to A` with `--amends M` moves the amended entry under A; the tree's section answers to its whole name, and growth of the tree's file needs `--every-turn`.
At 25 entries in force, `--area` exits 2 first and names the ways out: a line under `## Superseded`, `--amends M` or `--no-entry`.
Every run removes question N and its Proposed line and adds `- N. Title: LABEL (DATE; S)` under `## Answered`, under `.new.lock`, both files or neither; it then rewrites the `CLAUDE.md` block when that file holds the markers.
A `--into` target that is the ledger itself exits 2 before anything is written.
Once both files are written the answer stands: when the block cannot be written, one warning on stderr names the `agentik decisions render` command, with the `--ledger` and `--into` the answer used, and the exit is 0.

`render` lints first in every mode: the section shape, the entry shape, unique numbers and the cap.
An entry's tail opens with its date and names a source after it, where `amended DATE` and `amended K times, A to B` name none; its body is more than its tail; its bold title and its tail each appear once; a Proposed line's tail names `OPEN-QUESTIONS.md`; and a Superseded line holds a date and names its fate.
After an unknown `## ` heading no entry belongs to the section or the area before it.
When an `OPEN-QUESTIONS.md` sits beside the ledger, its first heading starts `# Decisions for the owner`, at most five questions are open, each block holds the four labels in order, 2 to 4 options with the first alone recommended and no two labels equal ignoring case, and an answer line, no two blocks share a number, and each question has its Proposed line; front matter and a `## ` line inside a code fence are skipped.
Lines under `## Decided without asking` are `- ` bullets after an optional paragraph, and each line under `## Answered` ends in `(DATE; source)`.
Each problem prints `file:line: message`, and the exit is 1.
Otherwise it rewrites the block between `<!-- BEGIN GENERATED: decisions -->` and `<!-- END GENERATED: decisions -->` in place; a file without them gets nothing, exit 2, and where that file is the `CLAUDE.md` beside the ledger, `init` adds it on either format; where the `CLAUDE.md` beside the ledger is absent, `render` writes it holding the block alone, on either format.
`--check` writes nothing: it prints a unified diff and exits 1 when the block is stale, 0 when it is fresh.
`--check` and `--lint` print the file's loaded bytes, comments aside and imports included, beside its ceiling; `--ceiling` exits 1 over it.
`--lint` warns, its exit unchanged, on an `Every session` title outside the ten behaviours and on a hand-written line holding `never`, `always`, `must` or `only`.
The block holds a line naming its source and the command that regenerates it, the `Every session` entries word for word, in the ten behaviours' order, but each tail cut to its first date and a count of its amendments, and one line per other entry in force, `- N Title (area)`, under a sentence naming `show N`.
Proposed, Superseded and tree entries stay out.
`render --scope tree` writes `### Every session of the tree` alone, the whole file, into the `CLAUDE.md` of the folder that holds the repo's main checkout; `--check` fails when it is absent or stale.
`render` refuses a target whose block came from another ledger, and `--scope tree` a file it did not write.
Away from a ledger, as in `~/.claude/CLAUDE.md`, the block names the ledger whole and carries `--ledger`.
A target that is the ledger itself (path, link, hard link or case) exits 2 and writes nothing.
Writes keep CRLF or LF and follow symlinks; a broken target directory exits 2.
On a format-2 ledger, every write stages its temp files and writes `.new.journal` beside `.new.lock` before replacing targets and removing drafts.
While `.new.journal` is present, other format-2 writes exit 2 and `render --check` and `render --lint` exit 1 naming it.
`render --repair` checks every journal entry before acting: a journal naming any file other than one a write of this ledger makes, or an edit-gates list, is refused whole and kept, with nothing written; it asks at the terminal before it changes a file, a draft and `OPEN-QUESTIONS.md` included, and goes on only on a code shown and typed at your own terminal, never inside an agent's session; then it completes the write, sweeps stray temp files at least 60 s old, drops identical duplicate `adr` lines and blank lines from `decisions/log.jsonl`, and renders; on format 1 it exits 2 and writes nothing.

Exit codes:

| code | meaning |
|---|---|
| 0 | the answer; `find` with no match too; `backlog` whenever its files could be read; `analyze`, `audit` and `expire` whenever a view printed or a move was made; `answer` whose block write failed after both files were written, with its warning |
| 1 | `render`: a lint problem, with `--check` a stale block or an absent tree's file, or under `--ceiling` a file over its ceiling |
| 2 | usage, an unknown verb, entry or area, an unreadable ledger or file, a `new`, `answer` or `expire` refusal, a `render` target that is the ledger or holds another ledger's block, a `--scope tree` file it did not write or ledger with no tree section, a `--fold-tails` whose ledger HEAD does not hold, an `ask` for an unknown N or under a held lock, a failed `doctor` check, a REPO not a directory, or an `analyze` window or argument it cannot read; a `warn` never changes the exit |

## The plugin

The plugin has conventions and no data; a repository owns its ledger. Only the owner types a command; the model runs the tool.

A question put to the owner leaves no doubt about who acts.
The question, each option and the recommendation are written in the third person, and the two parties are `the owner` and `the session`.
Each option's label names an outcome, what happens when the owner picks it.
The `decisions` skill holds this rule, and the contract `ask` gives respeak keeps it.
Before: `--option "Let me review it first: you wait until I have read it"`.
After: `--option "Owner review before merge: the session waits until the owner has read the diff"`.

On a format-2 ledger the block's first line names the ADR folder `decisions/` as its source and `agentik decisions propose` as the command that changes a rule.

| part | name | what it does |
|---|---|---|
| skill | `decisions` | consult, cite and draft entries before touching a decided area |
| skill | `/decisions:ask` | ask the open questions in one batch through AskUserQuestion, then enter each answer |
| skill | `/decisions:instruct [<change> \| adopt <file> \| where]` | change how sessions behave through the ledger; `where` prints where each thing is set |
| command | `/decisions:show <n>...` | entries by number, or one area with `--area <name>` |
| command | `/decisions:find <word>` | the title line of each entry that holds the word |
| command | `/decisions:new --title T --stands S --choice C --option "L: E" ... --recommend R` | the four-part question and its Proposed line |
| command | `/decisions:answer N --pick L --source S --text P --area A` | the owner's answer, entered in the ledger |
| command | `/decisions:render [--check]` | the lint, then the block in `CLAUDE.md` |
| command | `/decisions:backlog [REPO...]` | the backlog, placed against the build order; the skill runs it before S4 work |
| command | `/decisions:analyze [churn] [REPO...]` | churn from git, read only |
| command | `/decisions:expire [REPO...]` | closed and old S4 items, dry |
| command | `/decisions:audit [REPO...]` | retire and rewrite candidates, read only |

One example each:

```
/decisions:show --area relay
/decisions:find interpreter
/decisions:ask
/decisions:render --check
/decisions:instruct where
```

Or say it: "which decisions cover the relay?" reaches the skill.

## Configuration

The tool reads no configuration file of its own: the ledger is `--ledger`, or `DECISIONS.md` in the folder the bounded lookup finds from the git top level and its marketplace file.

## Design

- The portfolio's ledger decides where decisions live and names the six verbs.
- `design/d29-churn.md`: `analyze`, and the block's short tails.
- `design/d23-backlog-view.md`: the backlog view, and respeak kept optional.
- `design/d18-one-flow.md`: one flow from a fork to an entry; its packet is in `design/packets/`.
- `history/`: older designs and packets, and one charter per session.

## Tests

Each file runs alone in seconds:

| File | What it pins |
|---|---|
| `tests/test_ledger.py` | the parser and the lint: each shape, unique numbers, the cap, the tail, the fate, the questions file, the legacy line |
| `tests/test_lookup.py` | `show` and `find` over the sample ledger, and below the legacy line |
| `tests/test_new.py` | `new`: a fresh file, an existing one, the insert point, the options, an empty part |
| `tests/test_answer.py` | `answer`: a pick, an amendment, no entry, both files or neither, the block |
| `tests/test_ask.py` | `ask` under a stub renderer: the calls, the write-back, the skipped blocks, no respeak |
| `tests/test_render.py` | `render`, `--check` and `--lint`, with the file's hash before and after |
| `tests/test_agy_and_dual.py` | `ask --format agy`, dual `CLAUDE.md` and `AGENTS.md` blocks, and `.agentik/vocabulary.yaml` checks |
| `tests/test_cli.py` | every verb, the dropped ones, and where the ledger is found |
| `tests/test_common.py` | the bounded child, the git top and the one-rename write |
| `tests/test_doctor.py` | `doctor` under a fake `pyenv` and a temp home |
| `tests/test_backlog.py` | `backlog` over trimmed real files: the levels, the placement, the exits, no write |
| `tests/test_analyze.py` | `analyze` over fixture repos: the ratios, the exits, no write |
| `tests/test_audit.py` | `audit`: the marks, the order, no write, the exits |
| `tests/test_expire.py` | `expire`: the items, dry, the move, a stop |
| `tests/test_plugin.py` | the plugin subtree: the commands, the skills, one version |
| `tests/test_instruct.py` | `answer --preview`, `audit --edits`, the `instruct` skill |
| `tests/test_makefile.py` | the harness `make test` runs, and the `decisions` step |
| `tests/test_hermetic.py` | the suite reads no live state |
| `tests/test_gates.py` | a skip is a gate that did not run, never a pass |
| `tests/test_bounded.py` | the exits, the lock, the wall-clock limit and the load breaker of `scripts/bounded` |
| `tests/test_hygiene.py` | `scripts/hygiene` |
| `tests/test_doclint.py` | `scripts/doclint` |
| `tests/test_readme.py` | this README: the icon, the render path, the status line and the shape |

```
PYTHONPATH=plugin/lib python3 -m unittest tests.test_ledger
make check
```

`make check` runs under `scripts/bounded`, in order: `gates`, `test`, `lint`, `doclint`, `hygiene`, `validate`, `decisions` (`render --check` when the repository keeps a `DECISIONS.md`), then the README's freshness by its sidecar.
`tests/skips.allow` lists the skips allowed, none; any other skip exits 1.

## Conventions shared with the sibling plugins

`scripts/{hygiene,bounded,agentik}` come from agentik-commons via `scripts/vendored.sha256`; `scripts/doclint` is pinned in the Makefile.
`scripts/hygiene` keeps generic patterns; private ones live in `$AGENTIK_HYGIENE_PRIVATE` or `~/.config/agentik/hygiene-private.tsv` (`group<TAB>regex`).
Without it the scan warns once and runs the generic groups; `--require-private` exits 2.
`scripts/bounded` holds `make check` to one run per tree, a 3,400 s wall-clock limit, no start above a load of 4 per core.
Each README is rendered from its source, and the sidecar `design/readme/rendered.sha256` holds the two hashes `make check` reads.

| id | range | role |
|---|---|---|
| `respeak` | `^0.6` | renders this README, and the questions `ask` puts when it is installed |
| `agentik-session` | `>=2.0.0-alpha.1,<3.0.0` | the optional provider that `doctor` reports |

## Status

Status: version `0.55.10`, rendered `2026-12-14`, `2037` unittest cases.

| Surface | State |
|---|---|
| Every verb above | Working |
| The lint | Working |
| The plugin | Working |
| The session provider in `doctor` | Working |

## Layout

```
.hygiene-allow             the names scripts/hygiene permits, per path
.python-version            the pyenv virtualenv the checks run under (3.12)
CLAUDE.md                  how a session in this repo works and checks
Makefile                   make check, make readme, make doctor, make venv, make install
assets/icon.svg            the project icon
plugin/                    the plugin, self-contained: what an install copies
plugin/skills/decisions/   the skill that consults and drafts
plugin/skills/ask/         the skill that asks the owner: /decisions:ask
plugin/skills/instruct/    the lane for a change of instruction text
plugin/commands/           show, find, new, answer, render, backlog, expire, analyze, audit
plugin/respeak-include.md  respeak's include file: how to write here; CLAUDE.md imports it
src/decisions.py           the runner
plugin/lib/decisions/     the package, each module under a thousand lines
design/                    the current design, its packet and this README's source
scripts/                   readme-render, hygiene, doclint, bounded, the agentik entrypoint
tests/                     unittest suites and the sample ledger
history/                   the old designs and packets, and one charter per session
```

`make readme` renders this README from `design/readme/source.md` in technical mode; `make check` refuses a README older than its source.

## License

[MIT](/LICENSE); LICENSE holds the copyright line.
