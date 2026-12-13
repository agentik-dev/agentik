# Packet slice-1: the first slice of agentik-observer, one session watched end to end

| item | value |
|---|---|
| from | `design/observer-r1.md` §3.1 to §3.6, §3.8, §6, §7, §9, §10; agentik-hq's ask of 2026-10-16 (its record, §3.6); `tests/fixtures/README.md` and `sessions.json` |
| pin | this repo's `main` at 97aa944 (the scaffold merged); worktree `.claude/worktrees/slice-1`, branch `slice-1` |
| wall | this repo only; no push, `--amend`, rebase or merge; never `claude` except `claude plugin validate plugin/`; never a relay verb that changes state (`run`, `plan`, `gate`, `stop`, `kill`, `clean`, `resume`), never a relay binary; never a signal; never a write under `~/.local/state` except a temporary `AGENTIK_OBSERVER_STATE`; never a transcript whole; no person, email, hostname, owner path or private repo name in any file; one `make check` on this Mac at a time (`pgrep -fl 'make (check\|check-unlocked\|test)'` first) |
| may touch | `observer/sources.py`, `observer/verdict.py`, `observer/report.py`, `observer/cursor.py`, `observer/record.py`, `observer/cli.py`, `observer/guard.py` (option allowlists only), `tests/test_sources.py`, `tests/test_verdict.py`, `tests/test_report.py`, `tests/test_cursor.py`, `tests/test_record.py`, `tests/test_guard.py`, `tests/test_cli.py`, `tests/fixtures/README.md` (additions), `plugin/skills/observer/SKILL.md` (the verdict list), `design/readme/source.md`, `README.md`, `design/readme/rendered.sha256`, `history/sittings/*.md`, `history/sessions/NEXT` |
| acceptance | A1 `python3 -m unittest -v tests.test_status -k busy 2>&1 \| grep -c ' \.\.\. ok$'` reads 1 or more. A2 `python3 -m unittest -v tests.test_verdict -k test_ 2>&1 \| grep -c ' \.\.\. ok$'` reads 16 or more. A3 `python3 -m unittest -v tests.test_report -k test_ 2>&1 \| grep -c ' \.\.\. ok$'` reads 5 or more. A4 `python3 -m unittest -v tests.test_guard -k test_ 2>&1 \| grep -c ' \.\.\. ok$'` reads 4 or more. A5 `python3 -m unittest -v tests.test_sources -k test_ 2>&1 \| grep -c ' \.\.\. ok$'` reads 8 or more. A6 and A7 are the CLI proofs of ruling 8, run by hand and reported. A8 `grep -c subprocess observer/sources.py observer/verdict.py observer/report.py observer/cursor.py observer/record.py observer/cli.py \| grep -vc ':0$'` reads 0. A9 `python3 -m unittest -v tests.test_record -k test_ 2>&1 \| grep -c ' \.\.\. ok$'` reads 3 or more. Baselines on main: A1 to A5 and A9 read 0, A8 reads 0 |
| budget | 60 turns, `claude-opus-5-5`; one commit per item; the charter under 4 KB |
| verify | `make check` on the branch, once, when no other make runs; the coordinator runs it again on main before the merge |

## 1. What the source says (quoted)
- §3.1: `status` "writes nothing"; `report` "moves the last-look cursor unless `--peek`" and writes "the cursor; the record"; `findings` prints "the record's tool lines"; "Exit codes report the task, not the content".
- §3.3: "the first rule that fires wins, and every verdict carries its evidence"; the order gone, limited, stuck (a to f), waiting on you, idle, waiting on a helper, busy, unknown (§10 moved idle above busy).
- §3.5: "at most twelve lines, the owner's moves first"; the folding paragraph.
- §3.6: "`report` and `watch` append to it, `status` never writes"; the two line shapes; "no deduplication, no level".
- §3.8: "`guard.run(argv)` is the only path to a subprocess"; the AST walk.
- The fixtures: "NOW = 2026-10-16T12:00:00Z (epoch 1792152000)"; "a test sets the mtimes with os.utime after copying".

## 2. Rulings
1. `--ps <file>` and `--now <iso>` are test hooks on `status` and `report`, named as such in `--help`; without them the CLI runs `ps` through the guard and reads the clock. Every time comparison takes `now`.
2. The verdict order is §3.3's as amended; each rule is one function named by its letter or word; an open question is a move on the You line, never a verdict.
3. `report` appends one session line per session and one tool line per sighting to `<state>/record.jsonl` through `guard.write`; `status` writes nothing; `findings` reads the record only.
4. The guard's per-verb option allowlists grow only for the forms §3.2 names: `git -C <repo> log --since=<t> --format=%h%x09%s HEAD`, `git -C <repo> --no-optional-locks status --porcelain`, `git -C <repo> worktree list --porcelain`, `agentik-agents status --json --since <n>`; each admitted form has a test; the AST walk replaces the grep test if weaker.
5. Tests copy the fixtures to a temp dir, set the mtimes `sessions.json` lists, point every root at the copy, and fake `agentik-agents` with a script on a temporary PATH that prints `tests/fixtures/agents-status.json`.
6. The README's source gains the live verbs and the status line; `README.md` is its byte copy; the sidecar is rewritten.
7. The builder records each choice in its charter's Handover with its consumer, and names at most one open fork for the owner.
8. The CLI proofs, run by hand with the roots pointed at the fixtures (`AGENTIK_SESSION_STATE=tests/fixtures/state/session`, `AGENTIK_RELAY_STATE=tests/fixtures/state/relay`, `AGENTIK_OBSERVER_STATE` a temp dir) and the test hooks `--ps tests/fixtures/ps.txt --now 2026-10-16T12:00:00Z`: A6, `status --json` lists as many sessions as `sessions.json` calls live, each with its verdict; A7, `report --peek` prints 12 lines or fewer, the You line second, and leaves the cursor unwritten.

## 3. Interfaces (signatures, not prose)
`sources.processes(ps_text) -> list[Process]`; `sources.session_dir(root, sid) -> SessionFiles`; `sources.ledger(root) -> Ledger`; `sources.stop_files(root) -> dict[chain, mtime]`; `sources.nights(relay_root) -> dict[repo_root, Night]`; `sources.charter(path) -> Charter(next_act, done, agents)`; `sources.open_questions(repo) -> list[str]`; `sources.transcript_tail(path, cap=65536) -> float | None`; `sources.agents_status() -> dict | None`; `sources.git_log_since(repo, since)`, `git_dirty(repo)`, `git_worktrees(repo)`; `verdict.decide(session, now, config) -> Verdict(name, why, level, evidence, attributes)`; `cursor.read() -> dict`, `cursor.write(now, per_session)`; `record.append(lines)`, `record.read(since=None) -> list[dict]`; `report.lines(sessions, verdicts, moves, since, now) -> list[str]`, `report.render_json(...) -> dict`; `cli.main(argv=None) -> int`.

## 4. Findings that name this row
None open; `design/review-r1.md` is folded into the record (§10).

## 5. Forbidden reads
A transcript beyond its last 64 KiB; any subagent transcript; the live state roots under `~/.local/state` from a test; other repos' files beyond agentik-commons' `GUIDE.md`; the owner's private context (it lives in agentik-hq and is not this builder's).

## 6. Report (capped)
At most six lines: the branch head sha, pass or fail per acceptance id, the test count, and the one open fork if any.
