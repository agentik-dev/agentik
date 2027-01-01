# agentik-consult

agentik-consult is a Claude Code plugin that checks the files agents load and keep (CLAUDE.md, AGENTS.md, skills, agent definitions, decision ledgers) with the suite's own checkers, one report a repository, and never edits them.
Use it when the instructions your sessions read have grown and you want each checked by the tool that owns its rules.

Install it in a terminal, then type the second line in a new Claude Code session:

```
claude plugin marketplace add agentik-dev/agentik; claude plugin install consult@agentik
/consult:doctor
```

Needs Claude Code and Python 3.9 or newer, on the standard library alone.
One of the agentik tools: [github.com/agentik-dev](https://github.com/agentik-dev).

## Status

Status: version `0.7.21`. It has:

- `agentik consult check [PATH...] [--components] [--json]`: the suite's own checkers over each repository, one report (below);
- `agentik consult review [PATH...] [--json] [--out DIR] [--dry-run] [--yes]`: a model's review of each instruction file and a proposed rewrite, and of a format-2 decision ledger with its proposals proved by the ledger tool, written outside the repository, on a person's command (below);
- `agentik consult --help`, `--version` and `version`;
- `agentik consult describe --json`, the one object the suite's own commands read;
- `agentik consult doctor [--json]`: the interpreter at the 3.9 floor, the command on PATH, the marketplace and the plugin as `claude plugin` lists them, the three suite tools whose checkers `check` runs, and `agentik-harness exec`, which `review` runs; a row that cannot be read is unknown and exits 3;
- `agentik consult install-cli [--prefix P] [--force]`, which places the command on the terminal's PATH.

## What check reads

Each PATH (`.` by default) answers the top of its git working tree, a linked worktree its own; a folder whose direct children are checkouts answers each of them. The files are what `git ls-files -co --exclude-standard` lists there, and in the repository's records folder where its records are kept outside the clone. Each file gets one kind by its path, one of fourteen: `claude-md`, `agents-md`, `rule`, `ledger`, `requirements` (`requirements/<key>.md` at the top), `spec` (`SPEC.md` at the top and the files under `spec/`), `backlog`, `charter`, `packet`, `design`, `skill`, `agent`, `command` or `readme`. A file of the records folder is never of the kinds `requirements` or `spec`.

Use `agentik consult check --components . --json` for a checkout with
an indexed `components.tsv` (name, directory, source, separated by tabs).
Hygiene uses the indexed root allowlist and each component's local allowlist.
The deepest declared directory owns a file. A missing or malformed manifest
adds an unknown result and a repository-wide scan. A component without a
verdict stays unchecked. Other tools retain their normal scope.
If the private list is missing, unreadable or empty, a note names the
scopes checked with generic rules only. The note leaves the exit code unchanged.
This is a working-tree content check. The repository gate still owns
Git metadata, edit guards and history. No review is submitted.

Each kind is read by the checker that owns its rules, and `check` holds none of those rules: the ledger tool's `render --lint --ceiling`, `render --check` and `audit` for the ledger and the CLAUDE.md beside it; its `backlog --check` for `HANDOFF.md`; the session tool's `charter check` for the newest charter; the spec tool's `lint --json` for each requirements file, with `--history` and `--proposals` naming the logs beside it where they exist, and its `render --check` once for a repository whose top holds `SPEC.md` or `spec/`; and the suite's scripts `recordlint`, `doclint`, `plugin-description-bytes`, `readme-top` and the public-hygiene scan, run in `check`'s own process from this plugin's copies of them: each one's own function is called and its verdict read as data, or its `main` where the verdict is reached only there (`plugin-description-bytes` and the hygiene scan), and one that raises is a single `fail` row naming it and the exception's class. A row's status is its checker's verdict; a checker that gives none, or whose command is not installed, is `unknown`, and a design record, which no checker reads, is a `note`. Nothing is written, and no model is started.

`check` adds its own rules, under the checker name `consult`, for what no checker of the suite covers in the files a host loads (`claude-md`, `agents-md`, `rule`, `skill`, `agent` and `command`); they stand beside the owning checkers' rows and never override them:

- an `AGENTS.md` at any depth over 3,000 B is a `fail`: a host loads it every turn, as it does a `CLAUDE.md`;
- each inline code span outside a fenced block that names a path or an `agentik` command is a reference: a path that does not exist from the file's folder, the repository's top, its records folder, the end of a listed file's path or the home folder, or a verb its tool's own `describe --json` does not list, is a `warn`, never a `fail`, since a public repository's examples use made-up names. A tool that is not installed, or whose describe gives no verdict, is one `note`;
- each file's bytes and an estimate of its tokens, the bytes divided by 4 (no tokenizer is run), are counted; the counting line carries their totals, and `--json` each file's.

```
/work/widgets
  ✗  recordlint HANDOFF.md      HANDOFF.md:7: level: S9 is not S1 to S4
  !  consult CLAUDE.md          CLAUDE.md:12: reference `docs/setup.md` does not resolve
/work/widgets: 48 files (1 claude-md, 1 agents-md, 2 ledger, 1 backlog, 1 readme; 4,210 B, ~1,054 tokens in claude-md, agents-md); 9 checkers run; 1 fail, 1 warn, 8 ok
```

A clean repository prints its counting line alone, and the text form cuts a row's detail at 300 characters. A child of a folder of checkouts that cannot be read is one `unknown` row. The exit is 1 on a fail, else 3 on an unknown, else 0; 2 is a PATH in no repository. `--json` prints one `agentik.doctor/1` object with every row and every file, whole, and keeps the exit.

In the JSON report, each file’s `checkers` list names the checks that returned a verdict for it, including findings. A skipped check adds neither a name nor a row. A failed read gets an `unknown` row, or a `fail` row if a script raises, and adds no name. A clean check gets an `ok` row. Hygiene scans the working tree and leaves external records to their own checkers.

## What review does

Start with one file, for example `agentik consult review --dry-run CLAUDE.md`.
The plan shows the number of selected files and the Harness executable.
It flags a missing executable or one inside a folder under review.
Harness selects the host and model when it runs. The JSON plan reports
`file_count` and `destination`, with both host and model marked `unknown`.
A dry run sends no file to a model. The JSON review report includes the
same fields. Compare `file_count` with the length of `checks` to see whether
review stopped before processing every selected file. An empty selection
returns zero and an empty list of checks without creating an output folder.

`review` reads the files of four kinds, `claude-md`, `agents-md`, `skill` and `agent`, found as `check` finds them: a PATH that is a repository or a folder of checkouts gives each of its files of those kinds, and a file PATH gives that file. A repository's format-2 ledger file is one of its files, of the kind `ledger` (below); a ledger of another format is left out with one line naming the ledger tool's `migrate --plan`. A file PATH naming the top's `SPEC.md` gives it as the kind `spec`: the rubric `rubrics/spec-md.md` reads it statement by statement, by statement id, for statements to process, merge, shorten, retire or clarify; its rewrite is always null, each finding names the proposal to make with the spec tool's `agentik spec propose`, and review starts no spec tool. A file of another kind is refused, and so is a run of more than 10 files.

It starts only from a terminal or with `--yes`, never from a hook, a schedule or another tool; the `/consult:review` command passes `--yes` and no model can start it by itself. For each file it builds one prompt: this tool's rubric for the kind (`plugin/lib/consult/rubrics/`), the file's path and kind, `check`'s rows for the file, so the model judges only what a script cannot, and the file's text whole. The prompt runs as `agentik-harness exec --json` in a new empty temp folder, with a wall of 600 s; the harness's own defaults choose the lane, the host and the model. A prompt longer than one command word can hold here (the system's `ARG_MAX` less the command and the environment, and on Linux at most 128 KiB) is not started, and its row is `unknown` and says so, since `agentik-harness exec` takes its prompt only as a command word. `--dry-run` prints each file's kind, rubric, prompt size and command, and starts nothing but a ledger's read-only audit.

The model answers one JSON object: its findings, each the item's lines and first words, a name from the rubric, the test it fails, what is wrong and what to do, and the whole file as rewritten, or null. Each file's results go to the output folder, `--out DIR` or `$XDG_STATE_HOME/agentik/consult/reviews/<UTC time>/` (`~/.local/state` where it is unset), which may not be inside a repository under review: `<repo>/<path>.review.md`, a table with a row a finding and the file's bytes and estimated tokens before and after, and `<repo>/<path>.proposed`, the rewrite. For a `CLAUDE.md` in a repository with a ledger, the ledger tool's own `render --lint --draft` line measures the proposal.

Every file of the repository that git lists is hashed before and after each file's run; a difference is a `fail` row naming the changed files, and the run stops. A reply that does not parse, or names a finding outside its rubric, is an `unknown` row, and the raw reply is kept beside the others. The report is one row a file, as `check`'s, and names the output folder once; `--json` prints one `agentik.doctor/1` object. The exit is 0 when every file was reviewed, 1 on a fail, 3 on an unknown, and 2 on a usage error, with nothing run.

Review keeps reports and proposals until you remove them. Use a fresh output folder for each run. Reusing `--out` can replace matching files and leave earlier files alongside them. The folder must also be outside every external records folder under review. Dry runs create no output folder.

A harness reply over 1 MiB or with invalid UTF-8 gets an `unknown` row. The adjacent `.reply.txt` keeps the first 1 MiB of stdout. For a nonzero exit it keeps up to 1 MiB each of stdout and stderr, in that order. A ledger audit over 1 MiB is marked incomplete and contributes only the prefix through the last complete character within that limit.

## A ledger's review

A format-2 ledger file gets one prompt: the rubric `rubrics/ledger.md`, the ledger's path, `check`'s rows for the ledger's files, the output of the ledger tool's `audit --json` passed as text (or one line, `audit: <its sentence>`, where audit refuses or is missing), the questions of `OPEN-QUESTIONS.md` still open, and the ledger whole. The rubric reads each ADR in force, one paragraph of prose under its `ADR N: Title` heading, and judges only what the audit leaves to a reader: an ADR about process rather than the product, two ADRs that say one thing, an ADR that holds in fewer words, one to retire, and one a reader cannot act on; a released ledger's statements are in its spec store and are not reviewed here. The reply holds findings and proposals, each a question in four parts (a title, where things stand, the choice, its options and the recommended one) that the ledger tool's `new` proves, and never a rewrite: the rendered ledger is never rewritten, and the owner's answer, not this tool, drafts the ADR. A PATH under the records' folder, or `OPEN-QUESTIONS.md` or `PREFERENCES.md`, is refused naming the ledger file's path; a format-1 file PATH is refused with the line naming `migrate --plan`.

Each proposal becomes one command of the ledger tool's `new`, and that tool proves it: review runs each proposal in its own temp copy, a new git repository in the system's temp folder, outside the output folder, holding the ledger's files and the `CLAUDE.md` beside it, so no proposal's answer changes another's, and runs `render --lint` in that copy after each proposal `new` accepts. The copy is built file by file and holds no symlink: a symlink among the ledger's files stops the proposals as an `unknown` row naming it, and a linked `CLAUDE.md` is copied by its content. Nothing runs in the repository under review, and each copy is removed when its proposal is done; a `.ledger-*` folder an older run left in the output folder is named on stderr and in the JSON's `stale`, never removed. Under the output folder, `<repo>/<ledger>.review.md` holds the findings, then each proposal's verdict, warnings, the kept files' paths, its `render --lint` line and the command to run at the repository's top; `<repo>/<ledger>.proposals/<n>/` keeps what proposal n's `new` changed: the draft record whole, and of each file it changed, such as `OPEN-QUESTIONS.md`, a unified diff against the copy's original that `git apply` takes; `<repo>/<ledger>.proposals.txt` lists the accepted commands, one a line, for a person to run. A proposal `new` refuses is a `refused` finding with its sentence. The row reads, for example, `3 findings, 2 proposals, 1 refused`; `--dry-run` adds the audit's command and whether that audit, which it runs and which writes nothing, answers for this format-2 ledger.

## Commands

The `check` skill runs the suite’s checkers and helps you read the report before a commit.

| command | what it does |
|---|---|
| `/consult:check` | runs `agentik-consult check` over the current repo and reports the rows that are not ok |
| `/consult:review` | runs `agentik-consult review --yes` over the current repo, or the paths given, and reports each file's row and the output folder |
| `/consult:doctor` | runs `agentik-consult doctor` from the plugin's own folder and reports the rows that are not ok |
| `/consult:install-cli` | freezes the plugin's code and writes `~/.local/bin/agentik-consult` |

## Tests

`make check` first compares the bundled checker copies with their sources (`copies`). It then runs the suite under the dev interpreter and again under `/usr/bin/python3`, the lint, the doc gate, the plugin's version and description checks, `claude plugin validate`, this README's top, the ledger's rendered blocks, and the hygiene scan. The tests use a temp home and a stub `claude`, and reach no network. `make acceptance`, in the check, runs the feature files of `features/` under both interpreters into a Cucumber JSON report in `dist/`; `make trace` has `agentik spec trace` read it, and fails where a statement reads `contradicted`.

## Layout

- `plugin/`: the plugin; `plugin/lib/consult/` is the tool, on the Python standard library at a 3.9 floor, and `plugin/lib/consult/checkers/` its copies of the five script checkers, which `make checkers` writes from `scripts/`.
- `scripts/`: the gate's scripts, most of them copies kept by agentik-commons' `scripts/sync`.
- `tests/`: the suite.
- The ledger at the top and its folder: the repository's own recorded choices, kept by the agentik ledger tool.

## License

MIT; see `LICENSE`.
