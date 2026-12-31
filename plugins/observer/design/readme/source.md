# agentik-observer

agentik-observer is a stdlib Python tool, `agentik-observer`, plus a Claude Code plugin, `observer@agentik`, that watches your open Claude Code, Antigravity (`agy`) and Auggie sessions.
For each session it will say what it did since you last looked, what it waits on, and whether it is stuck, with your own moves first.
It reads; it never acts on a watched session.

## Why it exists

One owner runs several long Claude Code and Antigravity sessions at once: self-paced `/loop` sittings under agentik-session's respawn launcher, Antigravity CLI tabs under agentik-harness, each with helpers, some driving agentik-relay nights.
Knowing whether each one makes progress took a model session open around the clock, waking every three hours and spending tens of thousands of tokens per check-in.
Most of what that session measured is now on disk: agentik-session stamps every Claude Code session's activity, meter, charter and respawn mark; agentik-harness writes each Antigravity session's `meter.json` and `agy-usage.json` alongside Antigravity's `transcript.jsonl`; `agentik agents status` lists every live seat and helper; the relay publishes each night's status.
No tool joins those facts into one verdict per session.
agentik-observer does, deterministically, with no model and no tokens.

## What it does

The tool has seven verbs.
In version `0.11.3` all seven work, and a band above each session's prompt shows the watch's headline.

| verb | what it does | writes |
|---|---|---|
| `status [--json] [--all]` | one read: a row per live session, its verdict and evidence, helpers under their seat | nothing |
| `report [--peek] [--since T] [--json]` | the twelve-line read, your moves first, each with its paste line (the exact line to feed in, whole) under it; moves the last-look cursor unless `--peek` | the cursor; the record; `headline.json` |
| `watch [--every N]` | draws the live screen every N seconds (default 60) in your own terminal: the headline, YOU with each move's paste line, SESSIONS, CHANGES and TOOLS; appends to the record when a verdict changes, a session leaves or a new tool sighting appears; never moves the cursor | the record; `headline.json` |
| `inspect TARGET [--all] [--json]` | one read: the full, untruncated details of the sessions a sid prefix, a worker name or a repo name matches | nothing |
| `findings [--json] [--since T]` | the record's tool lines: each sighting of a tool it reads misbehaving, for agentik-hq | nothing |
| `doctor [--json]` | the state roots it can read, the tools it finds, the config path | nothing |
| `describe --json` | one `agentik.describe/1` object, what the suite reads of the tool: its version, its verbs and the programs it needs; `describe` alone exits 2 | nothing |

`status`, `report` and `watch` also take two test hooks: `--ps FILE` reads a saved `ps -axo pid,ppid,etime,command` listing instead of running `ps`, and `--now ISO` sets the clock.
`watch` reads the `--ps` file again at every read, starts its clock at `--now` and moves it `--every` seconds per read, and takes a third hook, `--ticks N`, which stops it after N reads.

Each session gets one verdict, the first rule that fires winning, in this order: `gone`, `limited: <error>`, `stuck: <why>` (rules a to f), `waiting on you: <what>`, `waiting on a helper`, `idle`, `busy`, `unknown: <evidence>`.
Each verdict carries its evidence: the file or field, and its age.
A sitting past 80% that still acts and a dirty tree are attributes on its line; an open question in a repo's `OPEN-QUESTIONS.md` is a move on the You line, not a verdict.
The band is one line above every session's prompt, `Observer: 13 sessions; 4 stuck, 1 limited, 3 wait on you, 1 open question; first: alpha/62a565e4`, drawn from `headline.json`, which `watch` writes after each read and `report` on every run (`status` writes nothing).
Past 120 s it carries its age, `Observer (2 min ago): ...`; past the file's `fresh_s` (`watch`: max(180, 3 x `--every`); `report`: 300, or the `fresh_s` on disk while that file is fresh, whoever wrote it) it reads `Observer (47 min ago): stale; is watch running?`; past 24 h, or with no file, it draws nothing; a file it cannot read draws `Observer: headline.json unreadable`.
Each session reads its own login's reset from `band.json`. A login with no five-hour window reads against the week: its limited move says `(week resets 13:00)` and its evidence adds the seven-day figure. A null five-hour figure is never read as 0%.

A session whose newest stamp is an open `AskUserQuestion` call (or an open Antigravity `ask_question` call) reads `waiting on you: a question in the selector (N min)` at once, inside or past the quiet window; a Claude Code You line says to answer it in its terminal with no paste line, while an Antigravity session waiting on you or stalled at `RESPAWN` carries a paste-ready `cd <repo> && agy -r <cid>` line. A session that respawned into a successor (`successor_cid` in `meter.json`, design/46 section 4) is not resumed: its You line reads `handed over at RESPAWN (91%) to <successor>; attach terminal to successor` over `cd <repo> && agy -r <successor_cid>`, and a handover written but never spawned (`handover_state` `written_unspawned`) names `agy -i "Read <handover_path> and continue"`. Once the successor is active the predecessor reads `gone`, superseded: a live `agy` process carries it, or, with no process in the listing, an `unattended` successor stamped more than 120 s after `handed_over_at` or an `interactive` one (the default, so the paste line never vanishes while nobody has attached) holds a second user turn. A predecessor the owner went on using (a user prompt in its transcript more than 120 s after `handed_over_at`, or a tool approval pending; a system wakeup landing on it is not use) reads by the ordinary rules, so a selector or an approval on it is not hidden behind the handover.
Antigravity sessions read live `agy` processes from `ps` (correlating bare TUI tabs via `meter.json` `agy_pid`, `launches/*.json` and `lsof` `cwd`), per-session `meter.json` (`OK`, `CHECKPOINT`, `RESPAWN` context zones, `agent_state`, `tool_confirmation_pending`, `running_subagents`, `handover_state`, `predecessor_cid`, `successor_cid`, `handed_over_at`, `parent_cid`, `swarm_worker_names` and `used_5h`/`used_7d`/`reset_5h`), `agy-usage.json`, `.system_generated/swarm/` (`plan.json`, `members.json`, `board.jsonl`) and the bounded tail of `transcript.jsonl`, nesting `/swarm` workers and subagents under their Coordinator, grouping multi-repo project trees (`project` key) with their Designer first, rendering a multi-bucket `USAGE / QUOTA` block (`gemini`, `claude (agy)`, `claude (code)`) in `watch` and `report`, and feeding the same unified `headline.json` that both Claude Code's band and `agentik harness statusline` display.

## Does it work?

The first three slices and Antigravity session tracking do: the sources, the verdicts, `status`, `report`, the cursor, the record, `findings` and `watch`, over synthesized Claude Code and Antigravity fixtures with one session per verdict, with 389 unittest cases.
`report --peek` over those fixtures, abridged:

```
$ agentik observer report --peek
Observer 12:00 UTC: 13 sessions; 4 stuck, 1 limited, 3 wait on you, 1 waits on a helper, 1 idle, 3 busy
You: alpha/62a565e4 has a Bash call open since 11:10; answer its prompt or end the command in its terminal
You: alpha/7c140b88: its wake did not come; re-enter its loop in its terminal
...
alpha/62a565e4: stuck: (b) a Bash call open since 11:10 (49 min); last commit: act 3, the importer's dry run over the sample set; 3 done; night 2026-10-16-1 running (r1 green, r2 running at turn 12)
...
Tools: 1 sighting: chain alpha-orchestrator stalled at RESPAWN: written 11:20 (39 min), no restart
```

The headline's time carries its zone once (`Observer 12:00 UTC`), as `watch`'s header and `status`'s last line do; every other time is local.
Four moves keep their own You line, or every move that is stuck, limited or waiting on you when those are more, as many as the twelve lines leave room for (seven beside the fold line when the sessions pass one line); the rest fold into the fold line `You: and N more; report --json has them`, from the bottom of the rank, since `report --json` holds each move with its paste.
Each You line is cut at 120 characters with `…`; its paste line stays whole, and `+N more in status` is a line of its own.

`watch` over the same fixtures, abridged:

```
$ agentik observer watch
Observer 12:00 UTC  13 sessions · 4 stuck · 1 limited · 3 wait on you · 1 waits on a helper · 1 idle · 3 busy
                                                                  read 1 · every 60 s · Ctrl-C stops

YOU
 alpha/62a565e4   has a Bash call open since 11:10; answer its prompt or end the command in its ter…
 alpha/e4e589d6   stalled at RESPAWN since 11:20: its launcher reached its cap of 12 restarts in 24…
                  cd /opt/work/alpha && agentik session run --chain alpha-orchestrator -- --model fable '/loop Continue from the Next act of the newest history/sittings/*-orient.md charter. ...'
 beacon           has open question 2. Where the served plan lives; /decisions:ask in beacon
                  /decisions:ask
...

SESSIONS
 alpha/62a565e4   stuck (b)            a Bash call open since 11:10              next: Act 3, the i…
 alpha/e4e589d6   stuck (a)            RESPAWN written 11:20, no restart of ch…  next: Act 3, the i…
...
 beacon/4b132fb9  busy                 turn-ended 8 min

CHANGES
 baseline at 12:00: 13 sessions

TOOLS
 chain alpha-orchestrator stalled at RESPAWN: written 11:20 (39 min), no restart
```

When the header's two parts pass the width, as here on a pipe's 100 columns, `read N · every S s · Ctrl-C stops` goes on the next line, right-aligned; TOOLS prints one line per distinct sighting.
On a TTY the screen is cleared and redrawn, the block names bold, `stuck` red and `waiting on you` yellow; under `NO_COLOR` a TTY still clears and redraws, with no color or bold; on a pipe there are no escapes and a blank line parts the reads.
Every line under a YOU move is its paste line: the exact line to feed in, printed whole and never cut; the `next:` text is cut to the terminal's width (100 on a pipe).
Its first read records the baseline, as `report` does; each later read records only what changed: a verdict, a session gone, a new tool sighting. CHANGES shows this run's lines, newest first, at most eight; `watch` never reads the record.
A `busy`, `idle` or `waiting on a helper` session is recorded when its verdict's name changes; any other when its name or its why does, with the ages the verdict wrote masked (`verdict.AGE_RE`), so the clock alone records nothing while a charter's own `5 min` turned `50 min` does.
It costs no tokens and never moves `report`'s cursor.
`doctor` on a machine with the session plugin's state:

```
$ agentik observer doctor
agentik-observer 0.11.3
root      state                  path
session   readable, 12 sessions  ~/.local/state/agentik-session
relay     readable, 3 nights     ~/.local/state/agentik-relay
harness   readable, 4 sessions   ~/.local/state/agentik-harness
observer  absent, creatable      ~/.local/state/agentik-observer
agents    on PATH                ~/.local/bin/agentik-agents
config    absent: the defaults   ~/.config/agentik/observer/config.yaml
doctor: ok, the session state root is readable
```

It exits 0 when the session or harness state root is readable (reporting `harness` as an optional root alongside `relay`, without failing when absent) and 2 when neither is readable.

## Install

The tool and the `agentik` front door, from a checkout, into `~/.local/bin`:

```
make install
```

The plugin's entry in agentik-commons' `agentik` marketplace is owed; once it lands:

```
claude plugin install observer@agentik
```

Until then, `claude --plugin-dir plugin` loads it from the checkout.
The tool needs Python 3.12 or later and nothing else.

## Commands and skills

| command | runs |
|---|---|
| `/observer:status` | `agentik-observer status $ARGUMENTS`: the table, or `--json`; `--all` adds the gone |
| `/observer:report` | `agentik-observer report $ARGUMENTS`: the twelve lines; `--peek` leaves the cursor, `--since 3h` or `--since 14:00` overrides it once |
| `/observer:findings` | `agentik-observer findings $ARGUMENTS`: the record's tool lines, `--since` a time |
| `/observer:doctor` | `agentik-observer doctor $ARGUMENTS` |

Each command relays the tool's output verbatim, with `allowed-tools: Bash(agentik-observer *)`.
The skill `observer` teaches a session what the verdicts mean, the report's shape, and that a session never runs the report on a loop of its own: continuous watching is `agentik observer watch` in your own terminal.
The plugin's one hooks module, `plugin/hooks/band.tsx`, is the band (band-r1): it hooks `session.start` and `ui.render` alone, reads `headline.json` once at start and every 30 s in an interactive session, keeps the line in its one `$.state` value `observer.band` (typed in `plugin/types/index.d.ts`), runs nothing, writes no file and takes no model turn.
The plugin has no agents and no gating hook, so it cannot refuse, rewrite or start anything in a session.

## The state it reads

| root | where | what |
|---|---|---|
| session | `$AGENTIK_SESSION_STATE`, else `${XDG_STATE_HOME:-~/.local/state}/agentik-session` | per session `sessions/<sid>/`: activity, meter, charter, respawn mark; the ledger of ended sessions |
| relay | `$AGENTIK_RELAY_STATE`, else `${XDG_STATE_HOME:-~/.local/state}/agentik-relay` | `nights/<night>/status.json` |
| harness | `$AGENTIK_HARNESS_STATE`, else `${XDG_STATE_HOME:-~/.local/state}/agentik-harness` | optional: Antigravity per-session `sessions/<cid>/meter.json` (`OK`, `CHECKPOINT`, `RESPAWN`) and `agy-usage.json` |
| observer | `$AGENTIK_OBSERVER_STATE`, else `${XDG_STATE_HOME:-~/.local/state}/agentik-observer` | its own: the cursor `last-look.json`, the record `record.jsonl` and the band's `headline.json` |

The session and relay roots fall back to their folder's name before the agentik rename while only that folder exists.
Beside the roots it reads the live `ps` listing (for `claude` and `agy` processes), each watched repo's charter and `OPEN-QUESTIONS.md`, three git reads (`log` since the cursor on `HEAD`, `status --porcelain`, `worktree list`), a transcript's last 64 KiB for a Claude Code session with no stamp or an Antigravity session under `${AGY_DATA_DIR:-~/.gemini/antigravity-cli}/brain/<cid>/.system_generated/logs/transcript.jsonl`, and `agentik-agents status --json` when it is on PATH.

The record, `record.jsonl`, is append-only and kept for agentik-hq: `report` adds one session line per live session (`{"ts", "kind": "session", "session": {"sid", "chain", "repo"}, "verdict", "why", "level", "evidence": [{"path", "line"}]}`) and one tool line per sighting of a tool misbehaving (`{"ts", "kind": "tool", "tool", "what", "evidence"}`); `status` never writes.
The band's file, `headline.json`, holds six keys, `{"v": 1, "at", "fresh_s", "writer", "line", "waits"}`, and is replaced whole through the guard's write; a failed read writes nothing.
The config is `${XDG_CONFIG_HOME:-~/.config}/agentik/observer/config.yaml`; this slice reports its path and does not read it.

## The guard

The safety contract is code in `observer/guard.py`, and two tests hold it there: a grep of the package and a walk of every other module's syntax tree.
`guard.run` is the only path to a child process: `ps`, `lsof` (`-a -p <pids> -d cwd -Fn`), `git` (`log`, `status` with `--no-optional-locks` and `--porcelain`, `worktree list`, `rev-parse`; no `-c`), `agentik-agents status`, and non-blocking `agentik-harness band --refresh --json` / `agy usage --json` quota refreshes during `watch`, and the spec tool's two reads of a live session's checkout, `agentik-spec status --check --json --repo <dir>` and `agentik-spec status --json --repo <dir>` (an absolute folder), anything else refused before it starts.
`guard.write` is the only path to a write: inside the observer's own state root, a symlink that leads out refused, written to a temporary file and moved into place with `os.replace`.
`guard.read_tail` reads at most the last 64 KiB of a transcript.
Never `claude`, never a relay binary, never `tmux`, never a signal, never a write in a repo, a worktree or another tool's state root.

## Design of record

[`design/observer-r1.md`](https://github.com/agentik-dev/agentik/blob/main/plugins/observer/design/observer-r1.md): the sources, the verdicts and their order, the report, the cursor, the findings, the guard, and the acceptance criteria.
The decisions in force are in [`DECISIONS.md`](https://github.com/agentik-dev/agentik/blob/main/plugins/observer/DECISIONS.md).

## Tests

Stdlib `unittest`, from `tests/`, with no network and no live state:

| file | what it pins |
|---|---|
| `tests/test_guard.py` | the source grep and the syntax-tree walk, the refusals with nothing started, each argv the sources build admitted, `ps` and `git status` run for real, the write's root and symlink refusals and its atomic move, the append's refusals and its write at the end alone, the 64 KiB tail by a counting opener |
| `tests/test_roots.py` | per root: the agentik name over the old one, the old name alone, the override over both, nothing created |
| `tests/test_cli.py` | `--version`, each verb's `--help` and options, no stub left, `doctor`'s exits and JSON, and that `doctor` writes nothing |
| `tests/test_sources.py` | the `ps` parse and the launcher's text after its `--`, the stamps, the ledger, the STOP files, the nights joined by root, the charter, the open questions, the transcript tail under 64 KiB, the agents provider present and absent, the git reads, the live count |
| `tests/test_verdict.py` | one test per verdict and per stuck rule, each move's `paste`, the restart line from its three sources and the launcher's cap in the text, and the proofs of the design's section 7: the order, the quiet window's edge, a STOP older than the sitting, `owner-kill`, a night stopped before the sitting, a spent `limited.json` |
| `tests/test_status.py` | `status --json` over the fixtures: the busy session's facts, the live count, `--all`, the table, and that it writes nothing |
| `tests/test_report.py` | at most twelve lines with the You line second, the cursor moved and left by `--peek`, the folding of busy sessions and of moves, the loop line cut at 120, the paste line whole under its You line and counted with it, `report --json` moves with `paste` |
| `tests/test_headline.py` | the band's line over the fixtures and made-up sessions, the open questions counted, the cut at 160, the six keys `watch` and `report --peek` write, `status` writing none, the file under 1024 bytes, the guard's one write by the syntax tree, the path rule with `~` expanded, the twins `HEADLINE` and `BAND_LINE` read from `plugin/hooks/band.test.tsx` |
| `plugin/hooks/band.test.tsx` | the band under `claude plugin test` on the terminal and the desktop surface: its ages, the stale line, nothing past 24 h or with no file, unreadable, a survey, one read per 30 s and none per render, the row over what is drawn beneath, the path rule, no timer when not interactive |
| `tests/test_cursor.py` | the first look, the next look's commits and Done-ness, `--since` |
| `tests/test_record.py` | a session line's keys, a tool line's keys, `status` writes nothing, `findings`, an append that never truncates, two writers of 200 lines that lose none |
| `tests/test_watch.py` | the ticks and the clock, the baseline, a quiet second read, a verdict's change, a busy session's moving stamp, a session gone, a new sighting, Ctrl-C, a TTY cleared and a pipe not, a failed read mid-run, an out-of-range stamp, a failed first read, the five blocks on a pipe, a paste line whole where the You line is cut, a narrow width, CHANGES from this run alone, `NO_COLOR`, the default of 60, and `screen` pure |
| `tests/test_agy.py` | Antigravity `ps` parsing, `meter.json` and `agy-usage.json`, bounded `transcript.jsonl` tail (`ask_question`, tool approval, subagents, stalled commands vs background tasks, `RESPAWN` stall, handed-over predecessors and their successors, quota limits), mixed Claude Code + Antigravity `status`, `report --peek` with `cd <repo> && agy -r <cid>` pastes, `watch --ticks 1` writing unified `headline.json`, `doctor` with `harness` present and absent, and read-only purity |
| `tests/test_swarm_quota.py` | dotdir/temp workspace filtering, headless brain discovery, `/swarm` and subagent parent nesting, bare `agy` PID correlation (`agy_pid`, `launches/*.json`, `lsof`), `RESPAWN` lineage and headless Coordinator `YOU:` attach commands, project-tree grouping (`project`), multi-bucket `USAGE / QUOTA` (`gemini`, `claude (agy)`, `claude (code)`) and non-blocking `watch` quota refresh |
| `tests/test_hygiene.py` | agentik-commons' own tests of the vendored `scripts/hygiene`, a byte-identical copy: the counts per group, the allowlist, binaries, the exits, the renamed names, a file that cannot be read, the private list read from outside the repo, `--commits` over a range, and no matched text or private regex ever printed |

The tests copy `tests/fixtures/` to a temporary folder per test (`tests/kit.py`), make its two repos git repositories at test time, set the clock to the fixtures' NOW and fake `agentik-agents` on a PATH of their own.

```
python3 tests/run.py
python3 -m unittest tests.test_guard
make check
```

`make check` runs under `scripts/bounded`, in order: `test`, `lint`, `doclint`, `hygiene`, `validate`, `modtest` (the band's tests, `claude plugin test plugin` in a 60 s wall), `decisions`, then the README's freshness by its sidecar.

## Conventions shared with the sibling plugins

This plugin is one of five built to the same conventions, the agentik guide (`GUIDE.md` in agentik-commons).
`scripts/agentik` (the front door), `scripts/hygiene` (the name and path lint), `scripts/bounded`, `scripts/recordlint`, `scripts/plugin-version-check` and `scripts/plugin-description-bytes` are vendored from agentik-commons by its `scripts/sync`, their sha256 pinned in `scripts/vendored.sha256`, which `make check` verifies (it runs `scripts/bounded` and `scripts/hygiene`; `scripts/recordlint NICE_TO_HAVE.md`, run by hand, holds the wish list's table; `scripts/plugin-version-check` and `scripts/plugin-description-bytes` are not in the gate yet); `scripts/doclint` (charters, packets, links) is byte-identical across them, pinned by hash in the Makefile.
`scripts/hygiene` keeps only generic patterns. The private ones (a person, a private repo, a host, a domain) live outside it, in `$AGENTIK_HYGIENE_PRIVATE` or `~/.config/agentik/hygiene-private.tsv`, `group<TAB>regex` rows.
Without it the scan warns once and runs the generic groups; `--require-private` exits 2.
`scripts/bounded` holds `make check` to one run per tree and a 2520 s wall, and holds its start under the load rule of GUIDE.md §5: while the 1-minute load is above 4 per core and the CPU's idle share is 25% or less, `bounded` holds the start, polling every 30 s, and after 600 s or at the wall, whichever comes first, exits 2 without running the command; an idle share above 25% at the first reading lets the command start at any load (two readings in a row once it waits), and an unreadable one leaves the load alone to decide.
Each README is rendered from its source, and the sidecar `design/readme/rendered.sha256` holds the two hashes `make check` reads.

| id | range | role |
|---|---|---|
| `agentik-session` | `>=2.0.0-alpha.1,<3.0.0` | the state root it reads: each session's stamps, meter, charter and respawn mark |
| `agentik-agents` | `^1.2` | the optional provider: `status --json` rows for each helper |
| `agentik-relay` | `^0.1` | the state root it reads: each night's `status.json`; the binary is never run |
| `respeak` | `^0.8` | the renderer this README's source is written for; this version's README is written by hand |

## What can go wrong

- `doctor` exits 2: the session state root is absent or unreadable. Set `AGENTIK_SESSION_STATE`, or install agentik-session.
- `status` or `report` exits 2: the session state root is unreadable, or `--now`, `--since` or `--ps` could not be read; the message names it.
- `watch` holds its terminal until Ctrl-C, which ends it with `watch: stopped at <time> after <n> reads` and exit 0; the test hook `--ticks N` stops it after N reads, and `--ps` and `--now` stand in for `ps` and the clock.
- `watch` exits 2 at once: its first read failed, as `status` would. A later read that fails prints `watch: read N failed: <why>; next in 60 s` on stderr and the loop goes on; the change it missed is recorded at the next read.
- A session reads `waiting on you: no loop armed` while it seems to work: a model stall leaves no sign in the stamp files, and the owner typing looks the same; look in its terminal.
- `make check` stops with `validate: unrun, no claude on PATH`: a machine without `claude` cannot validate the plugin, and the check reads unrun, not green.
- `make check` stops with `bounded: stop: lock`, `load` or `wall`: another check holds the tree, the machine is busy, or the wall passed; rerun later.
- `lint: pyflakes absent, compileall only`: the interpreter lacks pyflakes; the check still passes.
- A `guard.GuardError`: code asked for a child or a write the contract forbids; the message names it.

## Status

Status: version `0.11.3`, watching both Claude Code and Antigravity (`agy`) sessions with headless `/swarm` hierarchy, PID-to-CID correlation, project-tree grouping, multi-bucket `USAGE / QUOTA` gauges, unified verdicts, `cd <repo> && agy -r <cid>` paste lines, and `headline.json` shared with Claude Code's band and `agentik harness statusline`; each Claude Code session reads its own login's reset; slice 5 added the band above every session's prompt; slice 4 completed `status`, `report`, `findings` and `watch` over the fixtures.

| surface | state |
|---|---|
| The command line: seven verbs, `--help`, `--version` | Working |
| `describe --json`: the suite's read of the tool | Working |
| `doctor` and the state-root resolver | Working |
| The guard: children, writes, appends, the transcript tail | Working |
| The sources and the verdicts | Working over the fixtures |
| `status`, `report`, `findings`: the cursor and the record | Working over the fixtures |
| The plugin: four commands and one skill | Working |
| The band: `headline.json` and the Mod that draws it | Working over the fixtures and the engine's test kit |
| `watch`: the live screen, the paste lines, the record's changes | Working over the fixtures |

## Layout

```
.hygiene-allow         the names scripts/hygiene permits, per path
CLAUDE.md              how a session in this repo works
DECISIONS.md           the decisions in force
Makefile               make check, make test, make doctor, make install, make readme
observer/              the package: cli, roots, guard, sources, verdict, report, cursor, record, watch, headline
plugin/                the plugin, self-contained: what an install copies
plugin/commands/       status, report, findings, doctor
plugin/hooks/          the band: hooks.json, band.tsx and its tests
plugin/types/          the band's state contract
plugin/skills/observer the skill: the verdicts, the report, the rule
design/                the design of record and this README's source
docs/sibling.md        the shared conventions paragraph
scripts/               agentik, hygiene, bounded (vendored), doclint
tests/                 the unittest suite, its runner, its kit and its fixtures
history/               the sittings' charters and the session briefs
```

## License

[MIT](/LICENSE).
