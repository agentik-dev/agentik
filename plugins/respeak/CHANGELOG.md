# Changelog

Versions follow `.claude-plugin/plugin.json`. Dates are commit dates.

## 0.19.1 (2026-12-15)

- The committed check reads `style.packs` and `style.extra_corpora` from the plugin and the committed project file alone, as it reads `gate.*`. It ignores an inherited `RESPEAK_PACKS`, an ignored local file and the user's `extra_corpora`, and names each dropped key. `respeak-check.sh --packs a,b` changes the packs for one run.
- A selection that names no pack is exit 2 in the launcher, the measure and the check: `--packs ''`, `--packs ,`, `style.packs: []` or `null` with no extra corpora. Before, the measure read no rules and passed.
- `respeak-render.sh` loads the selected packs once before its first narrator round. An unknown pack, a selection of no pack or one entry in two packs is exit 2 with no runner started, never a style failure after two rounds.

## 0.19.0 (2026-12-15)

- The corpus is two packs under `plugin/corpus/packs/`. `core-clarity` holds 41 plain-language rules in 5,358 bytes: pleasantries, hedging, self-narration, summary openers, unsourced attribution and knowledge-cutoff disclaimers. `agentik-house` holds every other entry and the other three files. No entry's text changed. Joined in that order, the two packs equal the corpus of 0.18.6, and the measure reports the same hits over them.
- `style.packs` names the packs to read, in order; the default is `[core-clarity, agentik-house]`, so every render and every check reads what it read before. Only a project file sets it. `style.extra_corpora` lists pack folders read after them; the user's list comes first, then the project's. An entry in two packs stops the measure with exit 2 and names both.
- `respeak-measure.py` takes `--packs a,b` and `--suggestions <file>`; `--corpus <file>` still reads one file and its sibling. `respeak-check.sh` passes a project's `.claude/respeak/suggestions.yaml` as `--suggestions`, so it replaces the packs' joined file as before.
- `agentik-respeak render`, `check` and `measure` run the three scripts. Each takes `--packs a,b` in place of `style.packs`.
- The narrator's description states the default's size: 48,523 bytes.

## 0.18.5 (2026-12-12)

- `/respeak:include` takes a folder below the git top as its root only where that folder's `.claude/respeak/config.yaml` is a regular file, a link to one included. A dangling link, a folder of that name or a link to a folder is no config: the search goes on to the parent, and with none found the root is the git top.

## 0.18.4 (2026-12-12)

- `respeak-check.sh --help` prints its whole header again, the exit-code paragraph included. It now ends the help at the line before `# bash 3.2 compatible.`, found by that text, not at a fixed line 42.
- `respeak-check.sh --verify REF` no longer prints an `unverified` line for a file that REF does not hold. Such a file is gated and not verified, and the output and the exit are those of 0.18.1. Each path is still read at REF from the current directory.

## 0.18.3 (2026-12-12)

- `respeak-check.sh --verify REF` reads each file at REF from the current directory. Run from a project nested in a larger repo, it compares the project's own files, so a changed number is reported and the exit is 1, the same as at a repo's top. Before, it read the path from the repo's top: it compared another file at the same relative path, or found none and passed the file without a word.
- A file that REF does not hold is named `unverified`, never passed in silence. Its exit is unchanged.

## 0.18.2 (2026-12-12)

- `/respeak:include` serves the nearest folder, from the current directory up to the git top, that holds `.claude/respeak/config.yaml`; with none below the top it serves the git top. A project nested in a larger repo gets its include file in its own folder. A repo with one project config at its top is served as before.

## 0.18.1 (2026-12-11)

- A fourth shipped profile, `product`, for the reader on the product side: the person who decides what the product does and reads no code. It sets `tech_level: 2`, `reading_level_grade: 9`, `default_mode: bluf` and `address: you`. `--profile product` selects it; the skill picks it when you name a product owner or a product manager, or the author of a requirements file.
- The default profile stays `peer-engineer`. A config that names no profile resolves as before, apart from the new entry in the resolved `profiles:` table.
- The include template gains a reader line for `product`, so a rendered include file reads stale until `/respeak:include write` runs again.

## 0.15.1 (2026-12-03)

- The plugin's description, the text `/plugin` shows, now matches the agentik marketplace's: "Explains agent work in plain language: a translator agent and one skill write it up simply (ELI5), bottom line first (BLUF) or in technical detail."

## 0.15.0 (2026-12-01)

- Twelve `warn` phrases, in eleven entries, move to `corpus/suggestions.yaml` as `suggest` entries: from `copula_avoidance`, `serves as`, `stands as`, `functions as`, `operates as`, `represents a` and `refers to`; from `vague_association`, `in connection with`, `in association with` and `associated with`; from `hedging`, `arguably`, `somewhat` and `tend to`. Each has a plain sense that is often right, and its `keep:` names it.
- For adopters at `--fail-on warn` or `gate.fail_on: warn`: these phrases no longer fail a check. They show in the suggestion list and count toward no budget, no density figure and no baseline. Every other `warn` entry still fails there.
- `hedging` keeps `essentially`, `generally speaking` and `to some extent` at `warn`, in a pattern without `arguably`. A `gate.allow` regex written against the old pattern needs the new one.
- The narrator's *Subject* test: a reword names only an actor the source names. "The hotfix is held for the release manager" becomes "the hotfix waits for the release manager", or keeps the word. It never makes the release manager the one who holds the hotfix.
- `corpus/replacements.yaml` drops its pairs for seven of the moved phrases: `serves as`, `stands as`, `functions as`, `represents a`, `refers to`, `associated with` and `in connection with`. The narrator applied them before it asked the question, so a `keep:` never acted. `associated with`'s fix now reads `used for / part of`, never a cause.
- The `held` fix names a holder, and the `stays with` fix a decider, only where the source names one. `belongs to` leaves the `held` fix.

## 0.14.0 (2026-12-01)

- A third severity, `suggest`, beside `error` and `warn`. A suggest hit is a question for the narrator, never a ban: can a plain verb say this without losing the meaning, the subject or the precision? The narrator rewords only when all three survive, and keeps the word when unsure.
- The new `corpus/suggestions.yaml` holds the suggest entries. `respeak-measure.py` loads it next to the corpus it is given, with no flag. A suggest entry with `tier: density`, or any other severity in that file, is a setup error (exit 2). An empty or comment-only file turns suggestions off.
- The scanner lists each suggest hit with its sentence after the density line, at most 12, then `and N more`. JSON gains `suggest_hits` and `detail.suggest`. A suggestion never counts: not for `--fail-on`, a budget, density or `--baseline`.
- `respeak-check.sh` prints a file's candidates under its line, and none under `--quiet`. Its summary adds `N suggestions in M files`. Exit codes do not change.
- The retry in `respeak-render.sh` sends back the report without the suggest block, and asks to clear error-severity hits alone.
- The first entries, `ledger_idiom`, name a bookkeeping register in agent prose: `held by` and its kin, `pays`, `owes`, `rides`, `lands`, `stays with`, `reads as` and `carries`. An exception made of the hit's own words, such as `paid off` or `reads as follows`, excuses only the hit it overlaps. `research/sources/ledger-idiom.md` gives the measurement.
- Each narrator call reads about 48 KB of corpus, 3 KB more than before.

## 0.13.4 (2026-11-19)

- In `agentik-respeak describe config --json`, a setting a `scopes:` entry sets gets a `change.block` inside that entry, named by its `paths`. Before, the block sat at the file's top level, where the scope still wins.

## 0.13.3 (2026-11-13)

- `respeak-doctor.sh` names the installed plugin whose folder it runs from, whatever the marketplace, such as `respeak@acme-tools`. Before, an install from another marketplace read `plugin: not installed`.
- Outside an install, such as a checkout, the doctor looks up `respeak@agentik` and then the old id, as before.
- In `agentik-respeak doctor --json`, an install from another marketplace reads `installed from another source` with its version. Its id, marketplace and folder are under the check's `source` key.

## 0.13.2 (2026-11-13)

- `agentik-respeak`, in the plugin's `bin/`, answers the agentik suite's reads: `describe --json`, `doctor --json` and `describe config --json [KEY]`.
- The config read lists each setting with its value, its default, and the layer, file and line that set it.
- `config <verb>` and `doctor` run `respeak-config.sh` and `respeak-doctor.sh` unchanged.
- Every verb keeps Python's bytecode and the interpreter cache under `${XDG_CACHE_HOME:-~/.cache}/agentik/`, under Apple's `/usr/bin/python3` too.
- A file key spelt with a dot, such as `tone.formality:` under `narrative:`, sets nothing. The config read warns it `unknown` at its line; write the key nested.
- Seven settings' summaries in the config read say what the value means, such as `style.person` and `data.table_over_prose_threshold`.

## 0.12.6 (2026-11-11)

- The narrator agent's description says when to call it and what a call costs, and no longer says "use proactively". The agent runs at `effort: medium`.

## 0.12.5 (2026-11-10)

- `respeak-render.sh` keeps a narrative's lead. It cuts above the marker line, or, with no marker, above the first `---` or `#` line only when the source opens with one. Before, a prose lead above a fenced `# comment` was cut at exit 0.
- `respeak-render.sh` refuses an `--out` that is the source, by any path, with exit 2 before a runner starts. Before, it overwrote the source.

## 0.12.3 (2026-10-31)

The installed 0.11.0 passed the same command, rc 0, `num_turns` 19, with five Bash denials absorbed: the Agent tool is not refused under `--allowedTools 'Read Write'`, and a subagent's turns do not count against `--max-turns 8`. The rule of 0.12.1 and 0.12.2, that a contract naming a file works inline, was the regression, and both turn counts rested on it.

- `/respeak:respeak` hands every render to the `respeak:respeak` agent again, a contract's too, with the source minus the `;`, the contract text and the path it names. The agent writes the file, the narrative alone.
- A denied tool is never retried: a denied resolve or measure is skipped, and the render goes on unmeasured.
- Inline is only for a real refusal of the Agent tool: the reads in one message, one Write, one short line, no measure and no verifier.

## 0.12.2 (2026-10-31)

A real render under `--allowedTools 'Read Write' --max-turns 8` ended `error_max_turns` at 9 turns: five calls denied. The seven turns 0.12.1 states assumed Bash, and they were wrong.

- `/respeak:respeak` gains a Read-and-Write path, taken when a contract names a file or a Bash or Agent call is denied: the reads in one message, one Write, one short line, three turns by its text. It runs no measure and no verifier, and says so. Where Bash works, the fuller path stands.

## 0.12.1 (2026-10-31)

The refuter's round on the cut.

- A rendered file holds the narrative alone. `respeak-render.sh` strips the agent's closing `gate:` and `config:` lines as it strips the marker, and the skill and the agent say the same for a file they write; the marker, those lines and a still-failing report go in the answer.
- `/respeak:respeak` with a contract that names a file renders in its own session in seven turns, inside a caller's `--max-turns 8`: no try at the agent, and the reads in one message.
- `respeak-config.py` loses the unreachable `fmt_statusline` branch.
- Back in the suites: `validate` on a config with the removed keys, and the `.mdx`, upper-case and non-Markdown cases of the check.

## 0.12.0 (2026-10-31)

The machine lane, the gate hook and the lexicon tooling leave, on the owner's word of 2026-10-31. This is breaking; `0.x` may break on a minor.

- No hooks ship: the PostToolUse style gate on every Write and Edit, the SessionStart lexicon note and the Stop narrative nudge are gone, with `hooks/hooks.json`, `respeak-gate.sh`, `lexicon-status.sh` and `stop-narrative.sh`.
- The lexicon is gone: `respeak-lexicon.py`, `render-lexicon-digest.sh`, `corpus/lexicon.yaml`, the digest import, `/respeak:audit`.
- With nothing left to silence or seed: `/respeak:on`, `/respeak:off`, `respeak-override.sh`, `respeak-session.sh`, `RESPEAK_HOOKS`, `RESPEAK_GATE`; `/respeak:init`, `project-seed.yaml`, `respeak-include.py propose`; `statusline.sh` and `--format statusline`. `/respeak:report` and `report-env.sh` leave too; no caller used them.
- Keys with no reader: `shorthand.*`, `hooks.*`, `gate.block_on`, `narrative.auto_narrative`, `narrative.lexicon_access`, the userConfig `auto_narrative`.
- `never_compress` is a top-level project-only key, without `reserved-metawords`. The agent and the skill both state the rule.
- `/respeak:respeak` is one page, 55 lines. It keeps `arguments: [mode, source]` and names the `; <contract>` form callers use. Where the agent tool is refused, it follows the agent's file itself.
- `respeak-check.sh` keeps its verdict and its exits, with the committed gate inside it. `respeak-render.sh`, `respeak-verify-edit.py`, `respeak-measure.py`, `respeak-config.sh`, `respeak-include.py` and `/respeak:include` stay for their callers. The include template moves to version 3, so a rendered include file reads stale until its author rewrites it.

## 0.11.0 (2026-10-17)

- The repair channel: `shorthand.reserved_metawords` (CORRECTION,
  SAY-AGAIN, UNVERIFIED) returns to the shipped config. `check` names a
  ratified term nearer one than `min_token_edit_distance`, and `ratify`
  makes such a proposal not eligible; both exit 2 on a word with whitespace
  or a shell character. The translator passes each word verbatim; the
  `never_compress` class `reserved-metawords` is this list.
- `shorthand.register_marker` (`required`): the translator ends its marker
  line ` · shorthand` when the narrative keeps a ratified term unexpanded.
  `check` exits 2 on a value other than `required` or `optional`.
- The triggers: `shorthand.readback_required_for` and
  `shorthand.decompress_on`, read and checked by `use` each call. `use --for
  CLASS` refuses a class not listed, or a clean use without `--readback`,
  and records `for`. With `repeated-fidelity-failure` listed, a term with 2
  failure uses gets a `decompress:` line, which the respeak skill relays.
  The translator decompresses in each listed case, whatever
  `lexicon_access` says, and states an item it could not read back in
  full, flagged `not read back`.
- `respeak-lexicon.py audit` reads a fresh decoder's `<term>: <decoding>`
  lines for today's sample on stdin. A term is decoded when each word of
  its expansion begins a word of the decoding; an empty decoding is
  missed. It writes the lexicon's `audited:` line by rename, then appends
  a record a term to `.claude/respeak/audits.jsonl`, and exits 0 whatever
  is decoded; it refuses the seed, a symlink, a term outside the sample
  and a term twice, writing nothing. The new skill
  `/respeak:audit` runs `due`, gives the sample to a fresh agent, and
  passes its lines to `audit`.
- An empty `--root` exits 2. `.gitattributes`, now also `audits.jsonl
  merge=union`, is written whenever it is absent, not only when `use`
  creates the record. `due` reads `reviewed:` on ratified entries only.

## 0.10.0 (2026-10-16)

- `plugin/scripts/respeak-lexicon.py due` reads the lexicon's three clocks
  and writes nothing. An entry is due to retire after 180 days with no
  clean use, counted from the later of its newest clean use and its
  `ratified_by` date. It is due for review every 90 days from its `reviewed:` date, else
  `ratified_by`. The fresh-decoder audit falls due 30 days after the
  lexicon's top-level `audited:` date and names a sample of 10 ratified
  terms, chosen by the day. A person writes `reviewed:` and `audited:`.
  `due` exits 0 whatever is due, and 2 on a bad value.
- `retire_after_days_unused`, `review_cadence_days` and `legibility_audit`
  return to the shipped config, tagged with their reader; only `due` checks
  them.
- The translator, when the caller asks, ends with a `uses:` line naming
  each lexicon term the source used, clean or a failure, with readback. The
  respeak skill asks for it, drops it before the gate and the relay, and
  runs `respeak-lexicon.py use` for each term. `respeak-render.sh` never
  asks. The translator still has no Bash.
- `use`, when it creates `.claude/respeak/uses.jsonl`, also writes
  `.claude/respeak/.gitattributes` with `uses.jsonl merge=union` if there is
  none, so two branches that each record a use merge cleanly.
- Without `--root`, every verb works on the top of the git work tree that
  holds the current directory, else the current directory. Run from a
  subdirectory, it reads the project's files, not the seed.
- A lexicon date out of range, such as `2026-13-01`, exits 2 with one line
  instead of a traceback, as does an audit date past 9999-12-31.
- Every verb refuses a lexicon term that holds whitespace or a shell
  character (`` ` `` `$` `;` `|` `&` `<` `>` `"` `'` `\`), since the skill
  passes each term to `use` on a command line, in single quotes. The seed's
  terms pass.
- `respeak-lexicon.py` writes no `__pycache__` for the modules it loads.

## 0.9.0 (2026-10-16)

- `plugin/scripts/respeak-lexicon.py check` holds the ratified entries to
  `shorthand.max_entries` (150) and `shorthand.min_token_edit_distance` (2,
  Levenshtein over case-folded terms, each ratified pair). It prints a line
  per problem, then one `lexicon:` line, and exits 0, 1 on a problem, or 2
  on a bad value or lexicon.
- `respeak-lexicon.py use TERM --outcome clean|failure` appends one JSON
  line to `.claude/respeak/uses.jsonl`, committed beside the lexicon:
  `term`, `date`, `outcome`, `readback`, then `source`. The date is UTC
  today or `RESPEAK_TODAY`. It refuses a term the lexicon lacks or has
  retired. Nothing calls it yet.
- `respeak-lexicon.py ratify` judges each proposed entry by `shorthand.auto`
  (`uses: 5`, `fidelity_failures_allowed: 0`, `readback_evidence: true`),
  the distance, the cap and `legibility_floor`, and prints each verdict with
  its reasons. It exits 0 whatever the verdicts and writes nothing: a person
  ratifies.
- The three keys return to the shipped config, each tagged with its
  reader, and the script reads them from the plugin defaults and the
  project file only. As with `/respeak:include`, the project file counts
  only when git tracks it as a regular file inside the project. The seed
  lexicon's `uses:` field is not read; its header points at the use record.

## 0.8.1 (2026-10-14)

- The shipped config drops the ten `shorthand.*` keys nothing read:
  `auto`, `max_entries`, `min_token_edit_distance`,
  `retire_after_days_unused`, `review_cadence_days`, `legibility_audit`,
  `register_marker`, `reserved_metawords`, `readback_required_for` and
  `decompress_on`. A project file that still sets one resolves and
  validates as before, with no default under it; `NICE_TO_HAVE.md` holds
  the plan.
- The translator states that work is done, fixed, passing or green only
  when the source holds the tool result that shows it. Otherwise it renders
  the claim as claimed and not verified, with what would verify it. The
  include template, now v2, carries the rule in one sentence and shortens
  two others to stay under the cap. Every rendered include reads stale
  until `/respeak:include write` runs again.
- `scripts/hygiene` keeps only the generic groups (`home`, `lan`,
  `sibling`, `secret`, `email`). It reads the terms private to one owner from
  a private list outside the repo: `$AGENTIK_HYGIENE_PRIVATE`, else
  `${XDG_CONFIG_HOME:-$HOME/.config}/agentik/hygiene-private.tsv`, one
  `group<TAB>regex` per line. With no list it prints one stderr line and scans
  the generic groups; `--require-private` exits 2 instead. It never prints a
  regex from the list.
- The repo names nothing private: records name other repos by stand-ins
  (`example-app`, `example-mac`, `example-site`), the marketplace's owner is
  `agentik-dev`, and `.hygiene-allow` allows no private group outside
  `LICENSE` and the plugin manifest's author.

## 0.8.0 (2026-10-12)

- `/respeak:init` proposes `gate.include` through `respeak-include.py
  propose`: the human-lane files present at the root, or `["**/*.md"]`. With
  consent it seeds that list and `narrative.profile: peer-engineer`, renders
  the include file and offers `@.claude/respeak/include.md`.
- `hooks.session_start`, default `false`, any layer, turns the SessionStart
  lexicon note on; `validate` refuses a non-boolean. This repo sets it. A
  repo with `.claude/respeak/` loses the note until it sets the key `true`.
- `/respeak:init` offers the `lexicon-active.md` import only when the repo
  has its own `.claude/respeak/lexicon.yaml`.
- `include write` names a tracked config or lexicon digest that differs from
  HEAD on stderr; the exit stays 0. The wrapper is `scripts/py`;
  `respeak-py.sh` execs it.

## 0.7.0 (2026-10-11)

- `/respeak:include` writes or checks a repo's static include file
  (design/include-r1.md): the repo's default writing rules, at most 1,500
  bytes, rendered by `plugin/scripts/respeak-include.py` from
  `plugin/config/include.md.tmpl`, the plugin defaults and the repo's
  git-tracked `.claude/respeak/config.yaml` only. The repo ships the file
  and imports it with an `@` line, so a reader without respeak gets the
  rules. `write` exits 2 over the cap and writes nothing; `check` exits 0
  when current, 1 on drift and 2 on a usage error. No model runs.
- `scripts/readme-render.sh` runs the renderer as a marked helper
  (relay-r1 §10): its `claude -p` gets `CLAUDE_SESSION_DEPTH` one deeper and
  `CLAUDE_SESSION_HELPER=1`, and `RELAY_ROW` and `CLAUDE_SESSION_MAX_TURNS`
  pass through as given, so Stop and `start.json` skip it instead of reading
  it as a sitting. A `CLAUDE_SESSION_DEPTH` that is not a plain non-negative
  integer, or a helper past depth 2, exits 2 before anything is written.
- `scripts/hygiene`, `scripts/doclint` and `scripts/bounded` are re-synced
  to claude-code-session `db648f3`, and `make hygiene` now pins `bounded` by
  hash with the other two. Hygiene reads a file over 4 MiB in chunks instead
  of by its path only. `bounded` kills the command's reported process group
  when its guardian stalls (ADV11-1), and a nested run prints
  `bounded: nested stop:` (ADV11-2). doclint fails closed on runner words
  (ADV11-4), and its spent list mirrors agent-relay's. `make check` runs
  `tests/test_bounded.sh` inside `bounded`, so its three stop-line cases now
  run at depth 0.
- `respeak-check` reads a project file only from the work tree whose index
  holds the target (review ADV11-1). A nested repository could commit a
  project file at `fail_on: none` in its own index, hide it from the outer
  repository with `.git/info/exclude`, and turn a block into a pass while the
  outer `git status` stayed clean. That file is now skipped and named in
  `dropped` as an untracked project file.
- A git failure under `respeak-check` now exits 2 and prints its
  `respeak-config: git failed` line (review ADV11-2). Before, a git call that
  failed or timed out read as "untracked", the root project file was dropped,
  and a blocked doc was reported as skipped with rc 0. The run stops at the
  first failure. `RESPEAK_GIT_TIMEOUT` sets the per-call limit (10 s by
  default).
- `respeak-render` reports more account failures as exit 4 (review
  ADV11-5). The pattern now matches `limit reached` and `rate_limit`, so a
  5-hour limit, a weekly limit and an API 429 stop the run. A limit line that
  the runner prints as plain text on stdout is found as well; before, it read
  as a runner failure, rc 2. The relay owns the canonical pattern; a test per
  measured phrasing guards this copy until a re-sync.
- The survivor tests in `tests/test_bounded.sh` and `tests/test_render.sh`
  count only this run's processes (review ADV11-4). Each marker carries the
  run's pid and is matched whole with `pgrep -fx`, so a sibling worktree
  running the same suite no longer turns a pass into a fail. Decoys that an
  unanchored pattern would count stay alive through every survivor case.
- The Makefile comment on `make check` now says the gate reads the last
  `bounded: stop:` line anywhere in stderr (review ADV11-3). make prints its
  own `Error 2` line after that line, so the last stderr line was never
  bounded's. `make readme`'s account failure is likewise its
  `respeak-render: account failure` line, not the exit.
- `scripts/hygiene`, `scripts/doclint` and `scripts/bounded` are re-synced
  to claude-code-session `35b5870`. Hygiene now scans binary files: a secret
  or a home path inside a binary is a hit, a UTF-16 file is read as text, and
  a file over 4 MiB is scanned by its path only. `bounded` cuts the command
  once: after the first TERM, INT or HUP it ignores the other two, so it exits
  128 plus the first signal's number. `tests/test_bounded.sh` covers TERM,
  INT and HUP in turn; the old copy exited 129.
- `scripts/hygiene`, `scripts/doclint` and `scripts/bounded` are re-synced
  to claude-code-session `330bded`. `make check` runs under an 840 s wall. A
  refusal or the wall ends stderr with `bounded: stop: lock|load|wall`, which
  means the suite did not run, not that it failed. Every packet has a `verify`
  row. `tests/test_bounded.sh` covers review ADV10-2, 4 and 5: the stop lines,
  one runner per lock at any lock age, and no process left behind when the
  runner's group is killed.

- `README.md` is rendered again by `make readme` and now ends in a
  newline, as its source does (ruling 11).
- `readme-render.sh` writes the status line into a copy of
  `design/readme/source.md` in its temp directory, renders and verifies the
  copy, and moves the copy over the source and the render over `README.md`
  only after the verifier passes. The renderer keeps the source's final
  newline: a source ending in one gives an output ending in exactly one. The
  failures: a failed `make readme` rewrote the source's status line, and a
  rendered `README.md` lost its final newline (review ADV10-6, ruling 10).
- The renderer treats a runner result with `is_error` true, or a `subtype`
  other than `success`, as a failure, and writes nothing to `--out`: the
  narrative goes to a temp name and moves over `--out` only on success. An
  account failure (usage limit, `/login`, not logged in, invalid API key,
  credit balance, OAuth token expired) exits 4 with one stderr line,
  `respeak-render: account failure: <first line>`; `readme-render.sh`
  passes 4 through. The failure: the renderer wrote a usage-limit message
  to `--out` as the narrative (review ADV10-3).
- `respeak-deadline.sh` starts its watchdog in a process group of its own.
  The watchdog ticks once a second, and when the script is gone or the wall
  has passed it stops the command's group: TERM, then KILL after
  `RESPEAK_DEADLINE_GRACE` seconds (default 2, was 5). The renderer and
  `readme-render.sh` run under it. When the command ends first, the script
  kills the watchdog's group, so no timer outlives a run. The failure: a
  SIGKILL to the caller's group killed the watchdog but left the runner
  alive, and every run left a `sleep` of the wall's length behind (review
  ADV10-2, ADV10-7).
- `gate --committed` reads the project file only when git tracks it, and
  reads it from the index. An untracked or ignored project file is skipped
  and named in `dropped`; outside a git work tree the resolver exits 2 and
  `respeak-gate.sh --committed` exits 3. The failure: an ignored nested
  `.claude/respeak/config.yaml` at `fail_on: none` let `respeak-check`
  pass a blocked file (review ADV10-1).
- The README source is rewritten as the public document: why respeak
  exists, install with `make install` and `make doctor`, every command and
  skill, the tests by file, and the conventions shared with the sibling
  plugins. The references move to `docs/references.md`, and the icon moves
  to `assets/icon.svg`. `scripts/readme-render.sh` writes a status line
  (version, render date, unittest cases, bash suites) before each render
  and exits 2 without one. The failure: the README's status was hand-kept,
  and the source failed its own sentence budget.
- `scripts/hygiene` and `scripts/doclint` are re-synced to the session's
  canonical copies, and the relay rows name their packet by a repo-relative
  path. `make check` runs under `scripts/bounded`: one run per tree by the
  lock `.check.lock`, a 900 s wall, and a hold above load 4 x cores. The
  failure: two checks in one tree ran at once, a hung check had no wall,
  and a rows file named the owner's home.
- Six notes from review R6 move into the files they govern. `CLAUDE.md`
  says a change under about ten lines is gated, not passed; README links
  are `/`-rooted; the README source has a 24,576-byte ceiling.
  config-layers records that Apple's python stays a hook-time candidate
  and names `--committed` for CI. The Makefile names where the pinned
  scripts are copied from, and the renderer says why the icon line sits
  under the title. The failure: these rules lived only in sitting notes.
- `respeak-check.sh` is hermetic. It gates each file with
  `respeak-gate.sh --committed`, which reads `gate.*` from the plugin
  defaults and the committed project file only and names each key it
  dropped. It also unsets `RESPEAK_CONFIG`, `CLAUDE_CODE_SESSION_ID` and
  `XDG_STATE_HOME`. A file the gate cannot judge exits 3 and counts as an
  error. The failure: a folder file, an ignored local file, the
  environment, or the session provider could turn the check green.
- `scripts/readme-fresh.sh` runs `respeak-verify-edit.py` over the source
  and the README once the hashes match, and `--stamp` refuses a README
  the verifier rejects. A stamp without its source is stale, and a source
  over 24,576 bytes is its own verdict. The failure: a README edited by
  hand and re-stamped read fresh, and deleting the source read skipped.
- Every spawn has a bound. The new `respeak-deadline.sh` runs a command in
  its own process group and kills the whole group at its wall clock (exit
  124). The renderer refuses before it starts a runner when
  `RESPEAK_RENDER_DEPTH` is set, when the load is over `RESPEAK_LOAD_MAX`,
  or when `--max-rounds` is not 1 to 5. The runner gets `--tools` and
  `--max-turns` and a 600 s wall clock. `make readme` calls
  `scripts/readme-render.sh`, which writes `README.md` only after the
  verifier passes. The gate blocks a file over 2 MB as too large to gate
  and gives measure 15 s. `validate` and each suite run under the helper.
  The failure: a hung runner, a large file, or a render inside a render
  had no bound, and a failed render was left in `README.md`.
- The Makefile finds the virtualenv's `python3` by path, with no process,
  and exports its bin dir first on `PATH`, so no recipe or hook goes
  through the pyenv shim. `CLAUDE ?= claude` names the CLI that `install`
  and `validate` run, and `install` exits 2 when it is missing. The
  failure: the shim's lock stalled every make under load, and the install
  suite relied on a fake `claude` staying first on `PATH`.
- The suites stay off the real checkout. `tests/test_check.sh` no longer
  gates this repository's own docs, because `make doclint` does, and
  `tests/test_report_env.sh` runs a fake `claude` in every case. The
  failure: every `make check` scanned the same 36 docs twice and ran the
  real `claude --version`.

- `scripts/hygiene` and `scripts/doclint` are re-synced to the canonical
  copies (conventions section 6), and the Makefile pins move in the same
  commit. Hygiene no longer checks charters under `history/sittings/` for
  a person's name, so that allow row drops `person`. Doclint now checks
  the plugin's agents and commands. The failure: the pins lagged the
  canonical copies, so `make hygiene` read red between the copy and the
  pin.
- The five skill descriptions are 200 characters or fewer, the ceiling
  the re-synced doclint enforces (conventions section 1). The four
  user-invoked skills keep their menu line short, and `respeak` keeps
  three of its quoted asks as its trigger; the agent keeps the full list.
  Hygiene no longer checks charters for sibling repository names, so that
  allow row drops `sibling`. The failure: the five descriptions ran from
  206 to 333 characters, so doclint refused all five.

## 0.6.1 (2026-09-22)

What the first conventions pass on this repository found. Each bullet
names the failure behind it.

- A tone file written by the `claude-code-session` plugin is a layer: the
  `respeak` section of its resolved file, when `provider.version` has major
  2, sits between the folder files and the environment and may set tone keys
  only. Before this, a session's chosen tone never reached the gate or the
  renderer. `respeak-config.sh explain` names the provider it read.
- The marketplace is named `claude-code-respeak`, after the repository, so
  the install line is `respeak@claude-code-respeak`: one marketplace per
  repository, named for it. The old name, `respeak`, was the plugin's.
  Anyone who added the marketplace under that name runs
  `claude plugin marketplace remove respeak`, then the two install lines in
  the README.
- `make check` runs the unit and bash suites, lint, `scripts/doclint`,
  `scripts/hygiene`, the README freshness check, and `claude plugin
  validate`. Before this, the checks were separate commands, and nothing
  checked relative links or names in the docs.
- The checks run under the pyenv virtualenv `.python-version` declares
  (3.12, PyYAML). Before this, a shell's `python3` could be Apple's 3.9
  or a pyenv shim without PyYAML, and the suites passed or failed by
  accident of PATH.
- `README.md` is rendered by `make readme` from `design/readme/source.md`,
  proved prose-only by `respeak-verify-edit.py`, and stamped in
  `design/readme/rendered.sha256`; `make check` refuses a stale README.
  Before this, the README was edited by hand and had grown to 40,089 bytes.
- `tests/test_overrides.sh` and `tests/test_gate_hook.sh` run
  `"${PYTHON:-python3}"` for their own JSON. Before this, they passed only
  when PATH put a PyYAML-capable `python3` first.
- The session id is read from `CLAUDE_CODE_SESSION_ID` only. Before this,
  `/respeak:off` refused in a real session and `respeak-session.sh status`
  printed `session: unknown`: both read `CLAUDE_SESSION_ID`, which Claude
  Code does not set.
- `scripts/hygiene` and `scripts/doclint` are byte-identical to the
  canonical copies in `claude-code-session` again. Before this, both had
  drifted from them in their first line, and nothing noticed: `make hygiene`
  now checks their sha256 pins before it scans.
- `scripts/doclint` carries the canonical copy's own ceiling for
  `design/conventions*.md`, 8,192 bytes, and its pin moves with it. Before
  this, the copy here checked those files against the 6,144-byte record
  ceiling and differed from the canonical copy by that one rule.
- The plugin is the `plugin/` subtree, and the marketplace's source is
  `./plugin`: the manifest, `agents/`, `config/`, `corpus/`, `hooks/`,
  `skills/`, the sixteen shipped scripts, and `docs/config-layers.md`, which
  the skills and the agent name as the contract. Before this, the source was
  the repository root, so an install copied all 100 tracked files into the
  plugin cache, research, tests and history included. A checkout now loads
  with `claude --plugin-dir "$RESPEAK_SRC/plugin"`; paths under
  `${CLAUDE_PLUGIN_ROOT}` do not change.
- `make doctor` runs `plugin/scripts/respeak-doctor.sh`: one line each for
  the python and PyYAML, `claude`, the marketplace and its source, the
  installed and manifest versions, the session provider, and unknown config
  keys. It exits 2 only when no python3 imports PyYAML. Before this, a hook
  with no PyYAML python exited 0 without a word, and nothing showed which
  source or version a session had loaded.
- `make install` installs the plugin from this checkout: it adds the
  marketplace when none is named `claude-code-respeak`, updates both when
  that marketplace is this checkout, and for any other source prints the
  source and the commands to switch, then exits 2. It never removes a
  registration. Before this, a local install was four hand-typed commands,
  and the marketplace on this Mac still came from GitHub.

## 0.6.0 (2026-09-21)

What a ten-agent editorial pass over nine household sites found on
2026-09-21, across about 2,000 edited files. Each bullet names the field
failure behind it.

- The style gate blocks on what a write introduced, not on every hit the
  file already held. The new key `gate.block_on: introduced | any`
  defaults to `introduced` and hands the scanner a baseline: the committed
  version of the file, else the pre-edit text rebuilt from the `Edit`
  call's own strings, else an empty file. Each step falls through on
  failure, so the hook still fails open. Before this, one error-severity
  hit the pass could not reach, a banned term inside a heading that
  `respeak-verify-edit.py` holds byte-identical, shut the file to every
  later edit. `block_on: any` restores the whole-file verdict, at any
  layer that may set `fail_on`.
- A write that adds nothing passes with a note rather than in silence. The
  hook prints one line of PostToolUse
  `hookSpecificOutput.additionalContext` naming the pre-existing hits that
  sit at or above the resolved `fail_on`, which is what `block_on: any`
  would have blocked on. Density-tier tells stay out of that line: on one
  real page they ran to 79 hits, mostly dashes, and naming them invites
  the layout edits an editorial pass is told not to make.
- `scripts/respeak-gate.sh --file` gains a new `--baseline-ref REF` flag,
  which asks what changed since REF for a build that gates a branch on its
  own diff. Otherwise it keeps whole-file semantics whatever `block_on`
  says, because the CI form has no edit to measure against.
- `respeak-measure.py DOC --baseline BASE` scans BASE with the same corpus
  and configuration, then splits DOC's hits per rule into `introduced` and
  `baseline`. Under a baseline, `--fail-on` sees only introduced hits and
  budgets that got worse, and the text report tags each rule line
  `[new N, pre-existing M]`. This is the mechanism `gate.block_on` runs
  on.
- HTML comments are exempt from the scan, as fenced code and blockquotes
  already were. Nothing inside a `<!-- ... -->` banner reaches the
  rendered page. Its words, its dashes and its phrases still counted
  against the page's budgets. Vendored banners alone put several published
  pages over the dash density.
- A URL is an address, not prose. A bare URL, an autolink, and the target
  of an inline link are dropped before the word and sentence counts, the
  way link targets already were. An address has no words to read and no
  sentence punctuation, so it inflated the word count and joined the lines
  around it into one long sentence. The link's label still counts.
- The sentence splitter reads Markdown structure. Cutting only at `.!?`
  read a bullet list as a single sentence. One site measured an average
  sentence of 68.9 words, and the pass reported bullet lists as long
  sentences on all nine. Prose is now cut into blocks at blank lines, and
  a list item or a table row opens a new unit. The list marker is not
  counted as a word, and each unit is then split at sentence punctuation.
  This repository's README drops from an 89-word longest sentence to 27,
  and from 15.1 to 13.0 average, with no prose changed. Every
  `avg_sentence_words` and `max_sentence_words` figure quoted from a
  pre-0.6.0 run is stale.
- A corpus entry may declare `case_sensitive: true`: its pattern and its
  exceptions then compile without `re.I`. That is what a placeholder-name
  rule needs, so `\b(Lyra|Eira|Jaxon|Elias)\b` now carries it and the LYRA
  pencil brand in a household catalog stops reading as an invented
  character. Matching stays case-insensitive without the key, and a value
  that is neither `true` nor `false` is a setup error.
- `respeak-measure.py --config` is documented in the module docstring and
  in `--help`. A run without it reads neither the project's `gate.allow`
  nor its `style.budgets`. A hand audit then over-counts any project that
  has tuned either: on one site's baseline, 36 reported errors against 13
  real ones. The help text names the `respeak-config.sh resolve` command
  that writes the file to pass.
- The verifier counts every line MkDocs would render as a heading. The old
  rule needed a space after the hashes, so a hard-wrapped line beginning
  `#33256` published as an H1 while the verifier passed the edit. A
  heading is now any line matching `^ {0,3}#{1,6}` outside fences, plus
  setext headings; a backslash-escaped `\#` is not one, which is the fix
  for a wrap that has to keep a number at the line start.
- New Markdown failure class, `block structure changed: <kind> N -> M`.
  Outside fences the verifier counts blockquote lines, bullet items,
  ordered items, thematic breaks, table rows, and definition lines, and
  reports each kind whose count moved. Ordered items count anywhere for
  `1.` or `1)` and only at a block start otherwise, because only `1.` can
  interrupt a paragraph. `--allow-restructure` reports the class as a
  warning instead.
- `--allow-strings` verifies an editorial pass over a page generator,
  whose display text lives in string literals. Both `.py` files are parsed
  with `ast` and every string constant is masked, so the two trees must
  still dump identically: a new dict entry, a changed call, a moved
  statement, or a changed number fails. Paired strings may then differ
  only with their numbers, `%` placeholders, `{}` fields, URLs, link
  targets, and inline code spans intact, and a docstring carrying `>>>`
  stays byte-identical.
- `--prose-keys KEYS` opens the display prose in Markdown front matter and
  in `.yaml` catalogs. KEYS is a comma-separated list of leaf key names,
  or `*` for every string leaf. Structure, key order, every unlisted
  value, and each scalar's quoting style stay invariant, and a listed
  string keeps its numbers, URLs, inline code spans, and link targets. For
  Markdown this replaces the whole-front-matter failure; the body is
  checked as before.
- `--dirs BEFORE AFTER` verifies two rendered trees, which is how an edit
  to a generator is proved at the level the reader sees. Every file both
  trees hold whose bytes differ is verified by its extension, and a type
  with no policy is SKIP rather than FAIL. A file on one side only is
  ADDED or REMOVED, and identical bytes are UNCHANGED. The output is one
  line per file plus a summary, or `--json` for the rows as a list, and
  exit 1 if any file fails.
- Eight corpus entries gain exceptions for the literal sense that tripped
  a real family page. `\bsymphony of\b` clears a Castlevania title,
  printed on 21 pages of a game catalog; `\bshowcas(e|es|ed|ing)\b` an
  in-game panel named that; `\bseamless(ly)?\b` a named fan project.
  `\bjourney\b` clears a Dragon Quest subtitle, `\bindelible( mark)?\b` an
  event name. `\bunderscor(e|es|ed|ing)\b` clears the literal character,
  and a sentence naming another separator or a filename beside it.
  `tapestry` clears the horticultural senses, `crisp` the food, texture
  and weather senses. Each exception is tested against the sentence window
  around the hit, so the cliche still flags.
- `^-{3,}$` (thematic break) and `[“”]` (curly quotes) move to
  `tier: density`. A generator or a vendored footer emits one per page, so
  per-occurrence counting made them the top warn on every site. 539 of one
  site's 565 break hits were the catalog card rule. 296 of another's quote
  hits sat inside publisher blurbs the pass must not reword. A
  density-tier hit no longer counts toward `warn_hits`; it counts toward
  `density_hits` and the `warn_phrases_per_1000_words` budget.
  `--fail-on warn` still trips on one, so a page whose own prose is
  littered with them still fails.
- New `tests/test_corpus.py`, 11 tests that scan the shipped corpus with
  the sentences the site pass met. For each exempted entry the literal
  sense passes and the cliche still flags; both retiered rules land in the
  density bucket; the stock-name entry matches with case.
- `agents/respeak.md` gains editorial-pass rules 5 to 12, the behaviors
  the field run showed the contract did not forbid. Never add, delete or
  correct a factual claim; report it instead. Rewrap without starting a
  line with `#` or `>`. Prose-to-list and list-to-prose count as
  restructure. Template and generator layout is advisory-only. A UI label
  gets the minimal compliant edit, never a rename. A generator edit
  changes string-literal content only, proved with `--dirs` and
  `--allow-strings`. Third-party text is never reworded, only reported
  with a proposed attribution. A banned term inside a heading needs
  `restructure: apply`.
- `scripts/respeak-check.sh --verify` reads each changed file's resolved
  `editorial_pass` and passes the verifier what it allows. `restructure:
  apply` becomes `--allow-restructure`, the new `verify.prose_keys` becomes
  `--prose-keys`, and `verify.allow_strings` becomes `--allow-strings`.
  `verify.paths` (git pathspecs) names the page generators and data files
  the check verifies as well, though never gates. The same three flags on
  the command line apply to one run. A `--prose-keys` violation is its own
  failure class, `front matter prose`, so it stays hard when
  `--allow-restructure` relaxes an unnamed front-matter change.
- The installed copy under `~/.claude/plugins/cache` is a snapshot, so run
  `claude plugin update respeak` to pick up the new gate behavior and the
  corpus changes.

## 0.5.2 (2026-09-15)

- The README status section is rewritten through the translator itself: a
  table of surfaces and their state, the unenforced config keys as a list,
  and version history delegated to this file. Its former heading announced
  honesty instead of showing it, and its first sentence ran 136 words.
- `scripts/respeak-check.sh`: the CI form of the gate. It runs the hook's
  verdict over every Markdown file git knows about, ignores session overrides on
  purpose, and with `--verify <ref>` requires each edit since that ref to be
  meaning-invariant. 16 checks in tests/test_check.sh, one of which is
  this repository's own docs passing its own gate.
- The repository configures respeak on itself: `.claude/respeak/config.yaml`
  names the human lane (README, CHANGELOG, CLAUDE.md, docs/) as a scope in
  technical mode for a peer engineer with structure advised, never applied;
  `CLAUDE.md` states how a session edits and checks those files and imports
  the lexicon digest generated from the corpus.
- The whole README went through the translator's editorial pass in
  technical mode: sentences over 25 words split, em-dashes removed from
  prose, walls of text broken at their seams. Every heading, link, code
  block, code span, and number is byte-identical to before, as checked by
  `respeak-verify-edit.py`. Average sentence length fell from 23 to 15
  words.
- The corpus rule for "the honest (assessment|take|answer|read)" now also
  catches "honest (status|update|summary|look)", with or without an
  article. Same category, same severity; the phrase count is unchanged.

## 0.5.1 (2026-09-15)

- `/respeak:report` runs a privacy pass on every report: identifying
  details (names, addresses, usernames, hosts, home paths, organizations,
  identifiers, anything token-shaped) are replaced with neutral
  placeholders, and the user confirms nothing privileged remains before the
  post. The environment footer shows a python under the home directory as
  `~/...`.
- A black-and-white megaphone icon at `assets/respeak-icon.svg`, shown at
  the top of the README.
- Every translation opens with a `📣 respeak · <mode>` marker line (the
  translator emits it, the skill relays it, the Stop-hook nudge asks for
  it), so a reader can tell the translator's voice from the agent's own.
  The headless renderer strips it from output files.

## 0.5.0 (2026-09-15)

- The PostToolUse style gate hook is registered again in `hooks/hooks.json`.
  A follow-up to 0.4.3 had removed it for one person's convenience, which
  made every documented gate knob a no-op for every installer. A test now
  pins the manifest's event list.
- Session overrides, above every configuration layer: `/respeak:off [gate]`
  and `/respeak:on [gate]` write a per-session marker; `RESPEAK_HOOKS=off`
  and `RESPEAK_GATE=off|on` do the same for one launch. Precedence is
  marker, environment, then configuration. `respeak-config.sh explain`
  ends with the override in force. Contract: docs/config-layers.md.
- `/respeak:report` files a GitHub issue against this repository through
  the GitHub CLI, with an environment footer and nothing from the project
  unless the user opts in and confirms.
- The SessionStart hook speaks only in projects with `.claude/respeak/`,
  uses the found interpreter, and reports counts correctly.
- The Stop hook whitelists the mode, profile, and tech level it puts into
  the model's context.
- The headless renderer drives Claude Code's print mode (`claude -p`);
  `RESPEAK_RENDER_CMD` and `RESPEAK_RENDER_MODEL` substitute a runner or
  model. `--budget-usd` is gone; `--max-rounds` bounds the spend.
- MIT license, with attributions for the condensed Wikipedia catalog
  (CC BY-SA 4.0) and the antislop-sampler influence (Apache-2.0). The
  manifest carries `license`, `author`, `homepage`, and `repository`.
- Documentation clean-room: install instructions use the GitHub
  marketplace form, example paths are placeholders, wording is neutral,
  and the research primer on Claude Code extension surfaces is rewritten
  for readers outside the project. The unpublishable field-test source
  documents are removed; the README keeps the measured numbers as sizing
  evidence.

## 0.4.3 (2026-09-04)

- Paths compare by key: symlink-resolved, case- and NFC-folded on macOS and
  Windows; a symlinked user config directory can no longer become the
  project root; in-project symlinks pointing outside are still gated.
- The interpreter cache moves to a trust-bounded directory under
  `${XDG_CACHE_HOME:-~/.cache}/respeak`; a tampered cache can at worst pick
  another known interpreter.
- `--set` reads boolean spellings on boolean keys; the statusline survives
  spaces in paths; skill commands are quoted; the scanner reads stdin.
- Follow-ups: the spaced-plugin-path limit is documented and announced at
  session start; this repo's own layered tone config is added.

## 0.4.2 (2026-09-04)

- Every measure setup error exits 2, so the gate fails open on a corrupt
  corpus, an invalid `gate.allow` regex, or a non-UTF-8 document instead of
  blocking with a traceback.

## 0.4.1 (2026-09-04)

- One project-root rule for every consumer; the user file is never promoted
  to project grade; symlink-safe path comparison; hooks fail open on setup
  errors; a Markdown-only gate contract; `allowed-tools` on the skills so
  the preamble runs under default permissions.

## 0.4.0 (2026-09-04)

- Layered configuration, nearest to the target wins: plugin defaults,
  install-time userConfig, user file, ancestor folder files, project file
  and gitignored local file, `scopes:`, folder files, `RESPEAK_CONFIG`,
  invocation flags. `scripts/respeak-config.py` resolves it; every hook,
  the skill, the statusline, and the headless renderer read through it.
- Governance keys are project-only. Audience profiles are expanded by the
  resolver. `/respeak:init` seeds a sparse project file.

## 0.3.0 (2026-09-02)

- Enforcement instead of instruction: `respeak-measure.py` gains
  `--fail-on`, budgets, `gate.allow`, per-entry exceptions, and JSON
  output; the PostToolUse gate hook blocks a failing Markdown write with the
  report; the skill verifies before relaying; the agent gates its input.

## 0.2 (2026-09-01)

- First release: governed shorthand lexicon with human ratification, the
  translator subagent with eli5, bluf, and technical modes, the banned-phrase
  corpus with provenance and density tiers, the style scanner, the
  format-aware edit-safety verifier, the lexicon digest renderer, and the
  statusline segment.
