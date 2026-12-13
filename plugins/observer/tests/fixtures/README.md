# The observer's fixtures

A fixture state root that mirrors, shape for shape, the files the live tools write, with every value made up. The tests read it with a fixed clock.

## The clock

NOW is `2026-10-16T12:00:00Z`, epoch `1792152000`. Every age below is measured from NOW. (`1792238400` is a day later, 2026-10-17; it is not used.) `sessions.json` holds NOW, each fixture's label, sid, repo and verdict, and the mtimes a test must set.

## Paths

- `/opt/work/<repo>` stands for `repos/<repo>` here: `request.json`'s `cwd`, `charter.json`'s `path`, `respawn.json`'s `charter` and a night's `root` all use the `/opt/work` form. A test copies this tree to a temp dir and maps the prefix, or rewrites it.
- Transcript paths are `/opt/work/.claude/projects/-opt-work-<repo>/<sid>.jsonl`. None exists; a test copies `transcript-tail.jsonl` to the `nostamps` session's path, and `transcript-wake.jsonl` to the `waiting-you-noloop` session's; `kit.put_stop_shape` writes the `idle` session's at test time, its 70 KB `api-request` row too big to keep here.
- `state/session/` is the session plugin's root, `state/relay/` the relay's, `state/relay-stopped/` a second relay root holding only the lock-moved night.
- `repos/` holds no `.git`: tests run `git init` at runtime.

## The sessions

One directory per row under `state/session/sessions/<sid>/`. Ages are minutes before NOW. "Charter" is what `charter.json` names; the repo is the charter's, else the cwd's. Every session has `request.json`, `meter.json` (the full live key set) and, except `nostamps`, `activity.json` and `measure.json`.

| label | sid | repo | verdict | rule | files and ages |
|---|---|---|---|---|---|
| busy | `7f58567f` | alpha | busy | a main stamp within the quiet window | activity 2 (PreToolUse Bash), meter.ts 2 (3 s before the stamp: the call is open), turn-ended 3; charter alpha `2026-10-16-1-orient.md`; chain `alpha-orchestrator`, launcher pid 5120; the chain's `restart` line (3 h) names it `to_session`; started 3 h |
| idle | `15f05168` | beacon | idle | ScheduleWakeup, the turn ended, the wake still due | activity 40 (ScheduleWakeup), turn-ended 39, meter.ts 40; charter beacon `2026-10-16-1-docs.md`; launcher pid 5340 has no `--chain`, so the chain is `beacon-orchestrator`; started 45 |
| waiting-helper | `f8090714` | alpha | waiting on a helper | a file in `calls/`; helper-activity newer than activity | activity 25 (PreToolUse Agent), turn-ended 26, meter.ts 25, helper-activity 3, `calls/` one file at 3; `meter.builders` two; charter alpha orient; no process; started 90 |
| waiting-you-waiting3 | `f8520364` | beacon | waiting on you | the Next act opens `WAITING 3` | activity 40 (Bash), turn-ended 39, meter.ts 40; charter beacon `2026-10-16-3-beacon.md`; chain `beacon`, launcher pid 5230; started 70 |
| waiting-you-question | `4b132fb9` | beacon | busy | a main stamp within the quiet window | activity 10 (Bash), turn-ended 9, meter.ts 10; no charter, so the repo is the cwd's; beacon's open question 2 is a move on the You line, not a verdict; started 30 |
| waiting-you-noloop | `460de640` | alpha | waiting on you | the turn ended, the last tool not ScheduleWakeup, nothing for the quiet window | activity 45 (Bash), turn-ended 44, meter.ts 45; charter alpha orient; process pid 5890; started 120 |
| waiting-you-respawn-stop | `35bb716b` | beacon | waiting on you | the Next act opens `RESPAWN:` and a STOP file holds the chain | respawn.json written 15 (chain `beacon`), activity 15, turn-ended 14, meter.ts 15; charter beacon `2026-10-16-2-beacon.md`; `respawn/beacon/STOP`; started 50 |
| stuck-respawn-stall | `e4e589d6` | alpha | stuck (a) | RESPAWN written 40 min ago, past 600 + 60 + 600 s; alive; no restart from it | respawn.json written 40 (chain `alpha-orchestrator`), activity 40, turn-ended 39, meter.ts 40; process pid 5670 under launcher pid 5669 (`--chain alpha-orchestrator`, the same `/loop` text), so its restart line reads from the launcher; the chain's `restart` lines are from other sids, the newest (160) the cap row that started it; no STOP for the chain; no `resolved.json`, so the defaults hold; started 160 |
| stuck-open-call | `62a565e4` | alpha | stuck (b) | a PreToolUse newer than meter.ts, the turn end older, the stamp past the quiet window | activity 50 (PreToolUse Bash), meter.ts 95, turn-ended 100; process pid 5560; started 130 |
| stuck-winddown | `fd599371` | beacon | stuck (c) | zone `wind-down`, no stamp within the quiet window | `pct_context` 91.0, activity 45 (Bash), turn-ended 44, meter.ts 45; charter beacon docs; process pid 5891; it also meets the no-loop rule and shows stuck, the earlier; started 150 |
| stuck-nowake | `7c140b88` | alpha | stuck (d) | ScheduleWakeup, the turn ended, no main stamp past the wake ceiling | activity 70 (ScheduleWakeup), turn-ended 69, meter.ts 70; process pid 5892; started 200 |
| gone | `16ab789f` | alpha | gone | a ledger row whose `ended` is newer than every stamp | activity 120, turn-ended 119, meter.ts 120; ledger row ended 90; no process (one ps line only mentions its sid) |
| nostamps | `92cd321b` | beacon | busy | the transcript tail's last assistant line, 5 min | `request.json` and `meter.json` (ts 180) only; no process; without the tail in place it has no stamp and reads gone |
| resumed | `fca18e93` | alpha | busy | a main stamp within the quiet window | activity 5 (PreToolUse Bash), meter.ts 5 (3 s before), turn-ended 6; a ledger row for the same sid ended 180, older than its stamps, with the meter's `started` (400); process `claude --resume`, pid 5780 |
| limited | `9f8e7a6e` | beacon | limited: rate_limit | `limited.json` newer than turn-ended and every stamp | limited 10, activity 11 (PreToolUse Bash), meter.ts 11, turn-ended 12; started 60 |

With the relay root at `state/relay-stopped/` (alpha's newest night `stopped:lock-moved`, its stop at 10:20), `busy`, `waiting-you-noloop` and `resumed` read stuck (e). `waiting-helper` keeps its verdict: its sitting started at 10:30, after the stop. The stuck ones keep their earlier letter.

The count: 15 state directories. The ledger ends one (`gone`). `nostamps` has no stamp until a test puts the transcript tail in place, so 13 sessions are live without the tail and 14 with it. `ps.txt` also has two `claude` lines without a sid: an interactive `claude` and a `--chrome-native-host` bridge.

## Mtimes a test sets

A night's stop time is its `status.json` mtime, and a STOP file holds a chain only from its mtime on. Git keeps neither, so a test copies the fixtures to a temp dir and sets them with `os.utime`; `sessions.json` lists them.

| file | mtime | why |
|---|---|---|
| `state/relay/nights/2026-10-16-1/status.json` | 11:59 | the running night's last write |
| `state/relay/nights/2026-10-15-9/status.json` | 10:20 | the lock-moved night's stop, older than the running night |
| `state/relay-stopped/nights/2026-10-15-9/status.json` | 10:20 | the same night alone: rule (e) fires for alpha |
| `state/relay/nights/2026-10-14-2/status.json` | 2026-10-15 01:40 | the owner-kill night, the oldest |
| `state/session/respawn/beacon/STOP` | 11:40 | after `waiting-you-respawn-stop` started (11:10) |

## The other files

- `ps.txt`: a `ps -axo pid,ppid,etime,command` listing; ps prints no quotes. The launcher is the live module form, `<venv>/bin/python -P -m claude_session run --chain <chain> -- --model <alias> /loop ...`; of the four launchers (pids 5120, 5230, 5340 and 5669), the third (pid 5340) has no `--chain`. A test drops pid 5669 to read the stall's restart line from its own `claude` line, and rewrites pid 5670 to a bare `claude --session-id <sid>` to read it from the ledger's `start_model`. `claude` lines appear by full path and bare, with `--session-id`, with `--resume <sid>` and with no sid. The relay's process is pid 6001, the running night's `pid`; the lock-moved (5990) and owner-kill (4800) nights' pids are absent. Pids 5890 to 5892 carry the sids of `waiting-you-noloop`, `stuck-winddown` and `stuck-nowake`: their stamps are past the quiet window, and a session no process carries reads gone after it. Pid 6230 is a shell whose text holds `claude --session-id <gone's sid>`: not a claude process.
- `agents-status.json`: the `--json` shape, `since_min` 30. A seat's `id` is its sid and its `what` the repo name; the two helpers under `waiting-helper` (one busy, one done) carry `agent_id` as `id` and the seat's sid as `parent`; their ids match `meter.builders`.
- `state/session/ledger.jsonl`: session rows carry no `kind`; chain lines carry `restart` or `stop`, and their `repo` is a name, not a path. Lines: the gamma chain's `stop` (200 min), `resumed`'s first row (ended 182), alpha-orchestrator's `restart` (180), `gone`'s row (ended 90), and alpha-orchestrator's cap row (seq 4, 160 min, `to_session` the stall's sid, `restarts_24h` 12 of `cap` 12, `start_model` fable): the stall's launcher reached its cap.
- `state/session/admission/band.json`: the band and its two `accounts`, `resetsAt` with a local offset (13:00 UTC), and every fixture sid in `sessions`.
- `state/relay/nights/2026-10-16-1`: `running`, rows `r1` green and `r2` running at turn 12, `resume` empty. `2026-10-15-9`: `stopped:lock-moved`, row `q3` red with `agentik relay resume q3`. `2026-10-14-2`: `stopped:owner-kill`; the killed row is `failed` with reason `owner-kill` (the live shape), the row after it `skipped`.
- `repos/alpha/OPEN-QUESTIONS.md` has no open question; `repos/beacon/OPEN-QUESTIONS.md` has one, question 2, whose `**Your answer:**` is empty. Both keep the preamble's "No decision is open." sentence, which is never read.
- `repos/*/history/sittings/`: alpha's orient charter (a normal act); beacon's `-3-` (`WAITING 3`), `-2-` (`RESPAWN:`), `-1-` (`STOPPED:`), and `2026-10-16-1-docs.md` (a normal act, for sessions in beacon that must not read as waiting).
- `transcript-tail.jsonl`: 40 lines. `assistant`, `user` and `attachment` carry a top-level `timestamp`; `api-request-blob`, `last-prompt`, `mode`, `permission-mode`, `atis-latch`, `ai-title` and `file-history-snapshot` do not. The last timestamped line is an assistant line at 11:55; the last line is a `file-history-snapshot` whose nested `snapshot.timestamp` (11:59) must be ignored. Bodies are one word.
- `transcript-wake.jsonl`: 14 lines, the live case of sitting 9's tick 13 laid on `waiting-you-noloop`'s stamps. An assistant line at 11:02 calls `ScheduleWakeup` with `delaySeconds` 3180 (due 11:55) and the turn ends; the owner's prompt at 11:05 runs a Bash call at 11:15, and that turn ends at 11:16 on text, with no wake call. Read at the turn's end plus 31 minutes (11:47) the session is idle, asleep since 11:02, wake due by 11:55; past 12:00 (the due and the 5 min grace) it waits on you, no loop armed. `tests/test_verdict.py::TestWakePending` places it, and pads it to put the wake call past the 64 KiB tail.

## Shapes worth knowing

- `limited.json` is `{"at": <epoch float>, "error": "rate_limit"}`: the StopFailure hook writes `time.time()` and the payload's error code, and the session plugin's band matches `error` against `rate_limit`.
- A night's `started` is a ctime string in the machine's local time with no zone (`Fri Oct 16 11:00:00 2026`; local is UTC here). Rows carry `cost_usd`, not `cost`.
- `meter.json`: `ts` in whole seconds with `+00:00`, written on the main thread's PostToolUse; `started` in milliseconds with `Z`.
- Stamps (`activity.json`, `helper-activity.json`, `turn-ended.json`, `calls/*`, `limited.json`) are one line with no newline; `request.json` and `meter.json` are indented; `charter.json`, `respawn.json` and `measure.json` are one line with a newline.

## Anonymization

Every value is made up: paths under `/opt/work` and `/opt/tools`, repos `alpha`, `beacon` and `gamma`, fresh UUID4 sids, agent ids of 17 hex characters, hashes drawn at random, round costs and turns. The only model ids are `claude-fable-5-1`, `claude-opus-5-5` and `claude-sonnet-5-5`. No person, email, host or address appears. Nothing is copied from a live file but its keys.

## How the tests use them

`tests/kit.py` builds the tree once per run into a template whose `repos/alpha` and `repos/beacon` are git repositories (three dated commits, 10:30, 11:45 and 11:15), copies the template to a temporary folder per test, rewrites `/opt/work` to the copy's `repos/` in every state file, sets the mtimes above, points `AGENTIK_SESSION_STATE`, `AGENTIK_RELAY_STATE` (`state/relay/` or `state/relay-stopped/`) and `AGENTIK_OBSERVER_STATE` (an empty folder in the copy) at it, runs on UTC, and puts a fake `agentik-agents` that prints `agents-status.json` first on a PATH of its own. A test that needs the tail calls `put_tail()`.

A hand run on this tree in place, with no tail placed and without the kit's mapping (`FixtureCase._map_prefix`, which rewrites `/opt/work` to the copy's `repos/` in every `.json` and `.jsonl` file under `state/`), reads 13 live and not the kit's 14 with the tail, and `waiting-you-respawn-stop`, the RESPAWN under a STOP file, reads busy: its charter, like every charter, sits under the unmapped prefix and is unread, so `waiting-you-waiting3` reads waiting on you by its turn end and no open question is a move. The tests read the mapped run; `design/packets/slice-4.md` (slice-1 review F3) names this.

`tests/test_watch.py` changes the copy between two reads, from its patched `watch.sleep`, and never the fixtures: it writes a `limited.json` into `busy` newer than its stamps (it reads `limited`), drops `ps.txt`'s line for pid 5892 (`stuck-nowake` reads gone), writes `[]` into `busy`'s `turn-ended.json` (a new tool sighting), or moves the session root away and back (a failed read). Its clock moves `--every` seconds per read. Read at 12:15, 15 minutes after NOW, `waiting-helper`'s Agent call is 40 minutes open and the session still waits on its helper, since rule (b) yields to a helper stamp within the quiet window. The clock alone changes no verdict before 12:17, when `waiting-you-respawn-stop` reads gone, so a test that needs nothing to change reads at most at 12:16.
