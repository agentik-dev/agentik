# Review of observer-r1 (refuter round 1, 2026-10-16)

Verdict: 4 blocking, 12 non-blocking. Facts read live, read-only; `<state>` is the session plugin's root (old name), `<relay>` the relay's.

## Blocking

**F1 (§3.3 stuck b).** "activity.json newer than meter.json's ts by more than the quiet window" cannot detect an open call. meter.json is written only on the main thread's PostToolUse (session `hooks.py post_tool_use`, ts in whole seconds), so activity.at minus meter.ts is the pause *before* the open call, not its age. Over 861 dirs: 160 have activity.at > meter.ts, median 0.27 s; all five over 200 s are `UserPromptSubmit` (a wake or prompt after idle), one 2363 s with no turn end. So (b) never fires on a hung call and does fire at a wake after a sleep over 30 min. A model stall leaves meter.ts >= activity.at: not computable from these fields. Fix: event PreToolUse, activity.at > meter.ts + 1 s, turn end older, now - activity.at > quiet. BLOCKS

**F2 (§3.3 gone; §3.2 "less the sessions the ledger says have ended").** A resumed session keeps its sid. `<state>/ledger.jsonl`: 9 sids have two session rows with one `started` and ends hours apart (00:58, then 11:37). `claude --resume <id>` is the relay's own resume door and carries no `--session-id`, so the ps parse misses it too. A resumed, busy session reads `gone`; §7's proof pins the misfire. Fix: a row ends a session only when its `ended` is newer than every stamp; parse `--resume <sid>`. BLOCKS

**F3 (§3.3 stuck e).** `<relay>/nights/*/status.json` states include `owner-kill` (2), `usage-limit` (5), `gate-failed-dependency` (16), `budget`. owner-kill is the owner's own stop and usage-limit is a wait, yet both read stuck S2. (e) has no age bound and outranks busy, so a busy session in a repo whose newest night, of any age, ended so reads stuck until the next night. Fix: exclude owner-kill, give usage-limit the limit verdict, count only nights stopped since the session started. BLOCKS

**F4 (§3.1 exit codes).** "1 ... `report` with a stuck session when `--strict`" contradicts portfolio entry 25 ("a read ... exits 0 whatever the record's state; the state belongs in the output") and GUIDE §10. Fix: drop `--strict`. BLOCKS

## Non-blocking

**F5 (§3.9, §8).** `limited.json` is not owed: StopFailure writes it `{at, error}` and no turn end (S34, alpha.17, registered in the installed hooks.json). That state matches no row of §3.3, and the table has no fallback. Read it in r1; add a last row, `unknown: <evidence>`.

**F6 (§3.2.1 chain).** ps: the parent is `<venv>/python -P -m claude_session run [--chain N]`, not `agentik-session run`; 1 of 4 live launchers has no `--chain` (default `<cwd name>-<profile or none>`); chain is not the glob's suffix (chain `agentik-hq`, glob `*-hq.md`). `respawn.json` carries `chain`: read it there. The launcher also honours `<state>/respawn/STOP`, and counts a STOP only when its mtime is at or after the chain's start.

**F7 (§3.2.4 repo = cwd).** The retired observer's session ran with cwd `~/code` (`git rev-parse`: not a repository) and an absolute loop glob into repo C. `charter.json` is written only by `charter open` (3 of 5 live dirs). Expand the glob as written; take the repo from the charter's path.

**F8 (§3.3 waiting on you, open question).** This repo's OPEN-QUESTIONS.md holds open question 4 while its session waits on a helper: it would read "waiting on you". Questions are batched (portfolio entry 15): make it a You-line move, not a verdict above busy. Count `## N.` blocks with an empty `**Your answer:**`, never the preamble (here: "No decision is open.").

**F9 (§3.2.5).** meter.json `builders` lists every helper the sitting ran (3 and 5 in two live dirs with `calls/` empty). Use `calls/` and helper-activity's age.

**F10 (§3.8 allowlist).** `git status --no-optional-locks --porcelain` exits 129 (unknown option); it is a global option, as §3.2 writes it. The guard must parse `-C` and global options. `log ... main` hard-codes a branch (a portfolio repo uses master); a charter read "on main" needs `git show`, not allowed.

**F11 (§3.8 grep test).** findings.jsonl and reports are appends (`open(..., "a")`), missed by a grep for `"w"`; so are `write_text`, `os.open`, `os.system`, `os.popen`, `os.kill`. Use an AST walk outside guard.py.

**F12 (§3.1 vs §3.6).** status "writes nothing", yet a defect "is appended": name the verbs that append.

**F13 (§3.6 S3).** "a live session with no state directory" fires falsely for every `claude --resume` or bare `claude`. Match argv[0] `claude` only: helper shells whose text holds `claude --session-id` show in ps.

**F14 (signals of record).** "a loop past 80%" became wind-down (90%) and silent: a sitting past notice that keeps going is unflagged (portfolio entry 17). (a) needs floor and settle, from resolved.json `session.respawn`, absent from §3.2; (a) should yield to a STOP file; (d)'s "no stamp": main or helper?

**F15 (§3.5 You line).** Live loop lines run 280 to 581 chars; several moves on one line are unreadable, and folding busy rows cannot fit twelve non-busy sessions. Say how moves fold.

**F16 (§5, §6.8).** Synthesize the ps fixture (a live line names the home dir, private repos and prompt paths); keep the Act 3 proof's raw output out of the committed charter. Minor: relay rows say `cost_usd`; a `running` night with a dead `pid` reads busy; `ai-title` is another untimed type.
