# agentik-spec

You get a lint that holds a product requirements file to one format, requirements/1, and that also runs as one copied file in the product's own repository.
Use it when a product's requirements live in one Markdown file and you want each sentence in a form a test can prove.
Type the first line in a terminal, then the second in a new Claude Code session:

```
claude plugin marketplace add agentik-dev/agentik-commons; claude plugin install spec@agentik
/spec:doctor
```

Needs Claude Code and Python 3.9 or later; nothing else of the suite.
Part of the agentik suite: [github.com/agentik-dev](https://github.com/agentik-dev).

## Why it exists

A requirements file and the tests of a product drift apart: a requirement is changed and no test follows, or a test proves a behaviour no requirement asks for. agentik-spec holds the file to one format, [requirements/1](docs/requirements-1.md), takes each revision a person marks ready into the repository as a frozen copy and a line of its intake log, and later releases will report each requirement with the behaviour statements and the tests that cover it.

## What it does

Version 0.4 has the format, its lint, the intake, and the spec store:

- the page [docs/requirements-1.md](docs/requirements-1.md), which states the format for a product-side reader: the front matter, the sections, a requirement group, how a sentence is read, every rule by name, and a whole example file;
- `plugin/lib/reqlint.py`, the lint: one file on the standard library alone, which a product's repository may carry, pinned by its SHA-256 in `plugin/lib/reqlint.sha256`;
- `agentik spec lint <file> [--history <log>] [--proposals <log>] [--json]`, which runs that lint and prints its findings and its exit code byte for byte; with no `--proposals` it reads the key's log, `<key>/proposals.jsonl` in the file's folder (for a frozen revision `<key>/<N>.md`, the `proposals.jsonl` beside it), an absent one as an empty log, and prints what `reqlint.py --proposals <log> <file>` prints, so an `## Answered` line names a proposal the log holds or is refused;
- `agentik spec intake <file> [--dry-run] [--json]`, which takes a ready revision of `requirements/<key>.md` in: the lint with the file's intake log as history and its proposals log, an absent one read as an empty log, so an `## Answered` line that names a proposal the log does not hold refuses the revision, then the frozen copy `requirements/<key>/<revision>.md` and one line appended to `requirements/<key>/intake.jsonl`, and the delta of each id against the last revision (removed, added, reworded, group changed, held, released or unchanged); where `CLAUDE_SESSION_SERVICE` is set it runs only where the setting `spec.accept` is `intake`;
- `agentik spec status --check [--json]`, which prints one line for each requirements file whose ready revision waits for an intake, writes nothing and exits 0; with `--send CHECKOUT`, under `spec.accept: intake`, it also sends that checkout's service session one session line a revision that asks for the intake;
- the setting `spec.accept`, `notice` (the default) or `intake`, in the user's `~/.config/agentik/spec/config.yaml` or the repo's `.claude/agentik/config.yaml` under `spec:`, which `agentik spec describe config --json` prints;
- since 0.11, `agentik spec status [<key>] [--statements FILE]... [--json | --write]`, as the page [docs/spec-status.md](docs/spec-status.md) states it: each sentence and quality's state, the first of ten that applies, its open and closed proposals and `stale`, as JSON, or as `requirements/<key>/STATUS.md` for a reader with no agentik; and `statements --json --proof [--results FILE]...`, each statement's proof in the list;
- the spec store, as the page [docs/spec-store.md](docs/spec-store.md) states it: `SPEC.md`, the spec records under `spec/` and their log `spec/log.jsonl`, with `agentik spec propose`, which writes a draft spec record and makes the store where there is none; `accept`, which takes drafts in, all or none, in the main working tree after the lint; `reject`; `render [--check]`, which writes `SPEC.md` or checks the store's five invariants; and `statements --json [--all]`, the statements in force as one object. Its `repo` is the store's id: the name of the main checkout's folder, `<repo>`, for a store at the top or in a repository with no `.claude-plugin/marketplace.json`, and `<repo>-<name>` for a component store at `plugins/<name>/` that the root marketplace file registers, `<name>` as the folder's listing gives it, so a statement of the harness component of a repository named `agentik` is `agentik-harness/1.1`; `allocation`, `status` and `accept`'s allocation line take and print the same id;
- since 0.5, the proof, as the page [docs/spec-proof.md](docs/spec-proof.md) states it: `trace`, which tests cite each statement in force, read against a runner's Cucumber JSON report; `milestone open` and `milestone accept`, a milestone's two lines in the log; and `log`, the store's events;
- since 0.6, `adopt FILE`, as the page [docs/spec-adopt.md](docs/spec-adopt.md) states it: the store made from a ledger's statements export, each ADR with statements a spec record under its number, the ledger's log replayed as `adopt` lines with each event kept in `as`, `SPEC.md` with the ledger's tag names and its next number, and a check of the move before any write;
- since 0.7, `propose --statement S` and `--retires A.B`, a draft written with its statements and checked as `accept` checks it; `accept --except N.K`, a batch accepted without a statement, which goes with its record's retirements into a new draft in the same write; and the retired terms of `.agentik/vocabulary.yaml` in the precision check, as the page [docs/spec-store.md](docs/spec-store.md) states them;
- since 0.8, the allocation, as the page [docs/spec-allocation.md](docs/spec-allocation.md) states it: `requirements/<key>/allocation.jsonl`, the one place a requirement is linked to the statements that serve it; `allocation <key> <id>... --to <repo>/<N.K>`, which appends a line for each id at the last revision taken in, or `--choice` or `--defer <reason>`; and `allocation --check`, which names each id owed or sent to a statement that is no longer in force, and lists the statements no line names, and since 0.17 with `--rows FILE`, an `agentik.rows/1` object of the build rows, each statement a line names and no row names (`no row: <repo>/<N.K>`);
- since 0.9, proposals, as the page [docs/spec-proposals.md](docs/spec-proposals.md) states it: `requirements/<key>/proposals.jsonl`, the records the execution side puts to the product side; `raise <key> --kind K --against <id> --from TEXT --reason TEXT [--proposed SENTENCE]`, which appends one and prints its id; `allocation <key> <id>... --proposal P<n>`, which sends ids to an open proposal; and the check's `no proposal` finding;
- the plugin `spec` with two commands, `/spec:doctor` and `/spec:install-cli`, and `describe --json`, `doctor [--json]` and `install-cli`.

Not built yet: a check of the choices a line names, and `accept` running the allocation check first. Each comes with a later release.

## Does it work?

`agentik spec lint docs/examples/queue.md` passes the page's example file and exits 0; a file with a refused finding exits 1. The page's worked example takes that file in as three revisions and shows each delta; `agentik spec intake <file> --dry-run` prints a delta and writes nothing. `agentik spec doctor` checks the interpreter, the command on PATH, the `agentik` marketplace and the plugin, one row each, and exits 0 when none failed and none could not be read.

## Install

The two lines at the top install the plugin, which runs without the terminal command. To put `agentik-spec` on the terminal's PATH as well, type `/spec:install-cli` in a session; it freezes the plugin's code under `~/.local/share/agentik-spec/` and writes `~/.local/bin/agentik-spec`.

## Commands and skills

| command | what it does |
|---|---|
| `agentik spec --help` | lists the verbs and the exit codes |
| `agentik spec lint <file> [--history <log>] [--proposals <log>] [--json]` | checks a requirements file's form, one line a finding |
| `agentik spec intake <file> [--dry-run] [--json]` | takes a ready revision in and prints its delta |
| `agentik spec status --check [--json] [--repo DIR]` | lists the ready revisions that wait for an intake |
| `agentik spec status --check --send CHECKOUT [--repo DIR]` | under `spec.accept: intake`, sends CHECKOUT one session line a waiting revision, once |
| `agentik spec status [<key>] [--statements FILE]... [--json \| --write] [--repo DIR]` | gives each id's state; `--write` writes `requirements/<key>/STATUS.md`; `--repo DIR` reads from `DIR` in place of the working folder |
| `agentik spec propose --title T --area A [--adr N]` | writes a draft spec record; `--renumber N` gives a draft the next number |
| `agentik spec accept N [N ...] --source S` | accepts drafts into the spec store; `--preview` prints the batch and writes nothing |
| `agentik spec reject N --reason R` | freezes a draft as rejected, its number kept |
| `agentik spec statements --json [--all] [--proof [--results FILE]...]` | prints the statements in force, and with `--all` the removed ones; `--proof` adds each one's proof |
| `agentik spec render [--check]` | writes `SPEC.md`, or checks the store and lists each problem |
| `agentik spec --version` | prints `agentik-spec` and the version `plugin.json` holds |
| `agentik spec describe --json` | prints what the suite reads of the tool, one `agentik.describe/1` object |
| `agentik spec describe config --json [KEY]` | prints the setting `spec.accept`, one `agentik.config/1` object |
| `agentik spec doctor [--json]` | checks this machine for the tool, one row a check |
| `agentik spec install-cli [--prefix P]` | places the command on PATH |
| the skill `convert` | the procedure a session follows to convert one key's newest delta to statements in force, new statements, deferrals and proposals, as the page [docs/spec-convert.md](docs/spec-convert.md) states it |
| the skill `author` | the interview a session holds with a person on the product side, which ends in a requirements file the lint passes, read sentence against sentence, and taken in when the person says it is ready, as the page [docs/spec-author.md](docs/spec-author.md) states it |
| the skill `merge` | the batch a session puts to a person on the product side, one question for each open proposal of a key, whose answers it writes into the requirements file, checks with the lint and takes in when the person says it is ready, as the page [docs/spec-merge.md](docs/spec-merge.md) states it |
| the skill `spec` | how a builder or a reviewer reads the statements in force in `SPEC.md` and their history, cites one from a test by the tags of [docs/spec-proof.md](docs/spec-proof.md), sees what is proven and what a requirement's ids wait for, and tells its coordinator where the code and a statement disagree; it runs only verbs that write nothing |

No agent or hook.

Exit codes: 0 done, 1 a check failed (for `lint`, a finding refused; for `intake`, a refused revision; for `accept` and `reject`, a refused batch or draft; for `render --check`, a problem), 2 usage (an unknown verb or option, or a file that cannot be read; for the store's verbs also no checkout, no store, the wrong checkout or branch, a held lock, or a store the lint refuses before a write), 3 a check that could not be read.

## Design of record

The suite's design record for this tool sets its place in the suite and its build order; this repository's own rules are its ADR ledger at the repository's top, which the suite's ledger tool renders. Its accepted ADRs are in force, and a draft waits there until it is accepted or rejected.

## Tests

`make check` runs the tests under the dev interpreter and again under `/usr/bin/python3`, the lint, the check of `reqlint.py` against its sum, the plugin's validation and the hygiene scan. The lint's cases are one table, `tests/fixtures/requirements/cases.json`, which names each fixture, its exit and its findings. The tests use the standard library's `unittest`, a temporary home and a stub `claude`, and never reach the network.

## Conventions shared with the sibling plugins

The repository follows the suite's layout: the plugin under `plugin/`, its code in `plugin/lib/` on the standard library at a floor of Python 3.9, the shared scripts copied from agentik-commons and held by their sums in `scripts/vendored.sha256`, and one command surface across the tools.

## What can go wrong

- `agentik-spec` not on PATH: `doctor` warns and names `/spec:install-cli`.
- The marketplace does not list `spec` yet: `doctor` warns on the plugin row and names the install line.
- `claude` prints a list that cannot be read: that row is unknown and `doctor` exits 3.
- `lint` on a file that is missing or not UTF-8 exits 2 with one line on stderr.
- `accept` or `reject` in a linked worktree, or on a branch other than the one `SPEC.md` names, exits 2 and writes nothing; `propose` writes a draft there.
- A hand edit of a frozen spec record, of `spec/log.jsonl` or of `SPEC.md` is named by `render --check`, and every write is refused until it is undone.
- `intake` of a file that is not `requirements/<key>.md` of the records holder exits 2 and names the path it expected.

## Status

Status: version 0.7. The format, its page, its lint, the intake, `status --check`, the spec store with its five verbs, the proof (`trace`, `milestone`, `log`), `adopt`, and the statements on the command line with the vocabulary's retired terms; the tests that prove each statement come next.

## Layout

```
plugin/                 the plugin: .claude-plugin/plugin.json, commands/, bin/, lib/
plugin/lib/spec/        the command's code
plugin/lib/reqlint.py   the lint, one file, and reqlint.sha256 its sum
docs/                   the format's page, the pages of the spec store, the proof, adopt and the allocation, and the example files
scripts/                the shared scripts and scripts/stamp
tests/                  the test suite
CLAUDE.md               the ledger's rendered block
```

## License

MIT; see `LICENSE`.
