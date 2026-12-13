# The proof: `trace`, `milestone` and `log`

A spec store says which statements are in force (the page [spec-store.md](spec-store.md)). The
proof says which `.feature` test cites each, and records in the store's log what was proven
when a milestone is accepted. The tool runs no test and no runner: a runner's Cucumber JSON
report is an optional input.

## The tags and the keys that rename them

| tag | what it says | key of `SPEC.md`'s front matter |
|---|---|---|
| `@spec-N.K`, `@spec-N` | the test proves statement N.K, or every statement record N added | `tag-adr` |
| `@reverses-spec-N.K`, `@reverses-spec-N` | the test proves a removed statement no longer holds | `tag-reverses` |
| `@milestone-M` | the test belongs to milestone M, an integer from 0 | `tag-milestone` |
| `@pending` | the test's result is not read | `tag-pending` |
| `@manual` | a person checks the test; `--manual WHO` counts it | `tag-manual` |

The key `features` names the folders read, relative to the store's top, separated by a comma
and a space (default `features`). A store that took a ledger's statements over names
`tag-adr: adr` and `tag-reverses: reverses-adr`; in such a store a `@spec-` or
`@reverses-spec-` tag is passed over: it cites nothing, and no line of `trace --lint` names
it.

## What `trace` prints

Each statement in force is `cited`, `pending` or `uncited`, with the places of the tests that
cite it; with `--results FILE...` it is `proven` when a citing test passed and none failed, and
`contradicted` when one failed, each failed place followed by `failed`. The uncited statements
of a record whose `proof` key is `none` follow `no proof expected:`. Each removed statement
but a reworded or unbuilt one prints `replaced` or `retired by spec record N`, with its
reversing tests or `no reversing test`; each stale test prints `stale: path:line cites N.K`.
`--lint` checks the tags, one `path:line: sentence` each, exit 1 on a problem. `trace`,
`milestone` and `log` take each flag by its whole name: an abbreviation such as `--res` is a
usage error, one line, exit 2.

The lines these verbs print are the ledger tool's, with one change of words: where a sentence
of it names the ledger, the ledger's folder or an ADR as what holds a statement, this tool's
names the store, the store's top or a spec record.

The report is the file godog (`--godog.format=cucumber`), Cucumber.js (`--format json`) and
pytest-bdd (`--cucumberjson`) write, at most 32 MiB (33,554,432 bytes); a file that is no such
report is refused, exit 2.

## The two milestone events

`milestone open M --title T` appends `{"event":"milestone-open","milestone":M,"date":...,
"title":T}` to `spec/log.jsonl`, for an M above every milestone the log holds. `milestone
accept M --source S (--results FILE... | --no-results) [--manual WHO]` appends
`milestone-accept` with the date, S, each folder's commit, one `sha256:` digest over the
`.feature` files read, `log` (the log's length at the acceptance) and the statements proven.
Each write runs in the main working tree on the store's branch, under the store's lock,
after the lint. An acceptance is refused, exit 1, every reason printed and nothing written,
while a test of M that is not `@pending` did not pass, a test is stale, a removal since the
last acceptance has no reversing test that passed, or a `.feature` file read is modified,
staged, untracked or deleted in git. `render --check` names a milestone opened twice or
accepted twice, an accept line no earlier line opens, and a `log` not below its own line.

## A worked example

Start from the store page's worked example, its five files committed in a git checkout:
statements 2.1 and 2.2 are in force, 1.1 is reworded by 2.1 and 1.2 is retired. Add a feature
file and commit it, and put a runner's report beside it.

File `features/diag.feature`:

```gherkin
@milestone-1
Feature: Diagnostics for operators

  @spec-2.1
  Scenario: A dump over the admin socket
    When an administrator requests Diag.Dump on admin.sock
    Then the reply holds the dump

  @reverses-spec-1.2
  Scenario: The UID check is gone
    When UID 502 requests Diag.Dump on admin.sock
    Then the reply holds the dump
```

File `report.json`:

```json
[{"uri": "features/diag.feature", "name": "Diagnostics for operators", "keyword": "Feature",
  "elements": [
    {"type": "scenario", "line": 5, "name": "A dump over the admin socket",
     "keyword": "Scenario", "steps": [{"keyword": "Then ", "name": "the reply holds the dump",
       "line": 7, "result": {"status": "passed", "duration": 1}}]},
    {"type": "scenario", "line": 10, "name": "The UID check is gone",
     "keyword": "Scenario", "steps": [{"keyword": "Then ", "name": "the reply holds the dump",
       "line": 12, "result": {"status": "passed", "duration": 1}}]}]}]
```

Each command runs at the checkout's top with `AGENTIK_SPEC_DATE=2026-12-02`, and prints the
lines below it; `milestone open` adds the store's paths to the gate list on its first write.

```console
$ agentik spec trace
2.1   cited   features/diag.feature:5
2.2   uncited
1.2   retired by spec record 2; reversed by features/diag.feature:10
$ agentik spec milestone open 1 --title "Diagnostics for operators"
milestone 1: Diagnostics for operators, opened 2026-12-02
added since the log's start:
2.1   cited   features/diag.feature:5
2.2   uncited
milestone open: SPEC.md, spec/log.jsonl, spec/[0-9]*.md now on the edit-gates list .claude/edit-gates
$ agentik spec trace --milestone 1
features/diag.feature:5 A dump over the admin socket
features/diag.feature:10 The UID check is gone
2.1   cited   features/diag.feature:5
$ agentik spec trace --results report.json
2.1   proven   features/diag.feature:5
2.2   uncited
1.2   retired by spec record 2; reversed by features/diag.feature:10
$ agentik spec milestone accept 1 --source "the owner" --results report.json
Accepted milestone 1: Diagnostics for operators; 2 tests, 1 statements proven; log 4
$ agentik spec log --milestone 1
2026-12-02 milestone-open 1 Diagnostics for operators
2026-12-02 milestone-accept 1 the owner; log 4
in force at its acceptance:
2.1   proven
2.2   in force
```

The acceptance's line holds `log` 4, the log's length after the open line, and `proven`
`["2.1"]`; 2.2 is in force and no test cites it, which refuses no acceptance.
