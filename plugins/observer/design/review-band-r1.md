# Refuter round: design/band-r1.md (agentik-observer, main at d5e9bfe)

Counts: 0 BLOCKING, 9 NON-BLOCKING. There is no contradiction with DECISIONS.md entries 1, 2, 4, 5 or 6, and every claim the design rests on held when checked.

## What was checked and held

1. The Mod API (Claude Code 2.1.302). The Skill tool was not available to this helper. I read the same build's extracted skill instead, at <scratch> (reference.md, types/claude-code.d.ts, examples/band.tsx). Each API band-r1 §3 names exists and behaves as the design says:
   - `$.clock.after`, `$.clock.every`: `TimerCall = (ms, fn) => Timer` (d.ts 13265). They are cancelled on reload (d.ts 3500-3548).
   - `$.clock.now`: resolves ms since the epoch (d.ts 3511-3517). The band must divide by 1000 against `at`, which is in seconds.
   - `$.env.get(name)`: d.ts 3681.
   - `$.fs.read`: rejects when the file is missing or over 4 MiB (d.ts 3306-3325). So "one capped read" holds.
   - `$.state.get` and `$.state.set` (d.ts 3467-3497):
     - A get while drawing subscribes the drawing, and a set redraws its readers, so no invalidate is needed (reference.md:143).
     - A set is refused only while drawing, so a write from a timer is allowed.
     - `plugin` and `key` must be literals.
   - `ui.render` on `AbovePrompt`: the engine passes the props `hasSurvey`, `isWorking`, `maxRows`, `bodyColumns`, `scroll` and `view` (binary, the `TD("AbovePrompt", ...)` site; reference.md:142).
   - `{type: "engine", ref}` is core's own drawing (d.ts 4633, 10108).
   - `.catch` handler: Registration, d.ts 9739-9750.
   - `hooks/hooks.json` `modules`: reference.md:13-14. `.tsx` is a legal module name.
   - `types` in plugin.json: it is a manifest key, and the PluginState contract must be declared in it (reference.md:66; the loader's message "the manifest's types contract must name it in interface PluginState").
   - `claude plugin test` runs `*.test.ts` and `*.test.tsx` (d.ts header).
   - The test kit: TestOptions takes `timeoutMs` (d.ts 16659), the mock clock has `advance` (d.ts 16232), and `fs.read` is a hookable event, so a test can count reads (d.ts 7205).
   - The 10 s limit: `HookBudget.ms: 10_000`. The clock stops while `next` or a `$` call is in flight, except a `$.clock` wait (d.ts 5230-5250).
   - `session.start` is "Observe" and fires again on enable, worker respawn or reload, so the timers are re-armed (d.ts 4436-4441).
   - The worked example, ~/.claude/plugins/cache/agentik/session/2.0.0-alpha.18/hooks/session.ts:334-363, shows `hasSurvey`, `bodyColumns`, `next(e)`, `below.type !== 'engine'` and `$.fs.read` outside the session's cwd. It also has commands and skills beside a modules hooks.json, which bears out band-r1 §7.
2. Writes:
   - `report` already writes in the observer's root through the guard: `record.append` goes through `guard.append` (record.py:50) and `cursor.write` through `guard.write` (cursor.py:42).
   - Probe (kit fixtures, fresh AGENTIK_OBSERVER_STATE, HOME, XDG and TMPDIR under the scratchpad):
     - `status`, `status --json` and `status --all` each print `rc 0 state exists: False`.
     - `report --peek` gives `files: ['record.jsonl']`.
     - `report` gives `['last-look.json', 'record.jsonl']`.
   - `guard.write` writes a mkstemp file in the target's own folder, fsyncs it, then `os.replace`s it over the target, and unlinks the temp file on failure (guard.py:196-222). The replace is atomic, as §2 says.
3. The §1 and §6 line 1 fixture line holds.
   - Command: `report --peek --ps <kit ps.txt> --now 2026-10-16T12:00:00Z` under TZ=UTC, PATH=/usr/bin:/bin with no agentik-agents, and a fresh state, HOME and XDG.
   - Headline printed: `Observer 12:00 UTC: 13 sessions; 4 stuck, 1 limited, 3 wait on you, 1 waits on a helper, 1 idle, 3 busy`.
   - The first You line is `alpha/62a565e4`. `--json` shows exactly one rank-3 move (beacon's question).
   - band_line, modelled from `report.phrases`, `cli._moves` and `report.names`, gives `13 sessions; 4 stuck, 1 limited, 3 wait on you, 1 open question; first: alpha/62a565e4`. The result is the same with the kit's fake agentik-agents on PATH and without it.
   - `at`: `calendar.timegm(2026-10-16T12:00:00)` gives 1792152000.
4. Entry 2: `scripts/hygiene` reports "hits outside allowlist: 0", `scripts/doclint` is silent, and the tree is clean.
5. The DECISIONS entries:
   - Entry 6 amends entry 4's "nothing installed in a session" for the band alone.
   - The new write goes through `guard.write` inside `<state>`, as §3.8 requires.
   - There is no model turn and no `$` noun that acts on a session.
   - Entry 5's screen and the record are unchanged.

## Findings

F1 NON-BLOCKING (§2 table, §1, §5 SKILL rule). `report`'s fixed `fresh_s` 300 can make the band say "stale; is watch running?" while a watch is running.
- `report` replaces headline.json on every run (§2 line 36).
- With `watch --every 600` (fresh_s 1800), a `/observer:report` at t0+10 rewrites the file with fresh_s 300. The band then says "stale; is watch running?" from t0+311 until the watch's next write at t0+600.
- So the SKILL rule "`stale` means the owner's watch is off" (§5) is false there. At the default `--every 60` (fresh_s 180) this cannot happen.
- Fix: while a watch-written file is still fresh, `report` keeps its `fresh_s` (or does not replace it).

F2 NON-BLOCKING (§6 line 5). `grep -c "guard.write" observer/headline.py` prints 1 only if no docstring or comment names guard.write.
- The house style does name it there: `grep -c "guard.write" observer/cursor.py` prints `2` (its docstring at cursor.py:7 and its call at :42).
- Fix: count calls (`grep -c 'guard\.write('`) or assert it in the AST test.

F3 NON-BLOCKING (§6 line 11, second grep). `grep -oE "on\('[a-z.]+'"` sees only single-quoted registrations.
- Probe file with `on('session.start'`, `on('ui.render'` and `on("tool.call", x)`: the grep prints only the first two, so a double-quoted gating hook passes. Line 12's validate run is the backstop.
- Fix: `grep -oE "on\(['\"][a-z.*]+['\"]"`.

F4 NON-BLOCKING (§1 line 15, "each repo once"). `N open question(s)` counts repos, not questions.
- `verdict.question_moves` makes one move per repo however many questions are open (verdict.py:678-691; the text reads "has open question X and N more").
- So a repo with three open questions reads "1 open question". The fixture has one question, so it cannot show the difference.
- Fix: count `len(open_questions)` over the repos, or word it as repos.

F5 NON-BLOCKING (§3 "resolves the path as `roots.resolve_observer` does", §6 line 10). Python expands `~` in both overrides.
- `env -i HOME=/nonexistent/h AGENTIK_OBSERVER_STATE='~/obs' python3 -c 'from observer import roots; print(roots.resolve_observer())'` prints `('/nonexistent/h/obs', 'env')`.
- With `XDG_STATE_HOME='~/xdg'` it prints `('/nonexistent/h/xdg/agentik-observer', 'name, absent')` (roots.py:33-46).
- A Mod built to §6 line 10 would read a literal `~/obs/headline.json` and draw nothing.
- Fix: expand a leading `~/` with HOME in the Mod, and add the case to line 10.

F6 NON-BLOCKING (§1 lines 16-18). There is no rule for a negative age.
- `report` or `watch` with `--now <future>` against the live root (no AGENTIK_OBSERVER_STATE) writes a future `at`. The band then draws it as fresh until the file is next replaced.
- `cli.parse_now` accepts any ISO time (cli.py:241-248).
- Fix: treat an age below -60 s as unreadable.

F7 NON-BLOCKING (§3). The band's timers also run where nothing draws.
- `session.start` fires "once per process for each loaded plugin" (d.ts 4436), `-p` runs and SDK hosts included (`SessionStartInput.isInteractive` false, d.ts 12156-12175).
- So a headless child reads headline.json every 30 s and has no surface to draw on.
- Fix: arm the timers only when `e.isInteractive`.

F8 NON-BLOCKING (§2 "watch writes it after each read's record append", §5 interface). A headline write that fails after the append could duplicate record lines.
- If `headline.write` raises inside `watch.tick` after `record.append` (watch.py:284-285), `run` takes the except branch and does not advance `previous` (watch.py:309-325).
- The next read then appends the same change lines to the record again.
- Fix: catch the headline's error inside tick with its own stderr line, or write the headline before the append.

F9 NON-BLOCKING (§6 lines 4 and 14).
- Line 4 names no verb. It is checkable through test_watch's `between` hook, which runs at the sleeps (tests/test_watch.py:43), not as a single command.
- Line 14 is a live check done by hand, not a command. It carries §7's owed proofs.
- Fix: name `watch --ticks 2` in line 4, and mark line 14 as the live proof outside `make check`.

## Observations (unfinished or not reproduced)

- Unfinished: `make validate` and `claude plugin test` were not run (no claude in the probe); no `gating hook` line for `session.start` and `ui.render` rests on the d.ts and agentik-session's module.
- Not reproduced: §2 (a)'s "a slow `ps` stalls the hooks worker all Mods share"; `$.process.run` is async through the host (d.ts 3570). It argues only for the rejected (a).
- Not checked: desktop's `Text` and `dimColor`; §6 line 7 would catch it.
