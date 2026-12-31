---
status: draft
updated: 2026-10-17
---
# agentik-observer: the band above every session's prompt (band r1)

r1, 2026-10-17, for the refuter round an architecture change owes (portfolio entry 15). It carries out entry 6: one line above each session's prompt, the watch's headline in short, no model turn, no act on a session. It amends observer-r1 §3.1 and §3.7 for the band alone. Examples use the made-up repos `alpha` and `beacon`.

## §1 What the band shows
```
Observer: 3 sessions; 1 waits on you; first: beacon
Observer: 13 sessions; 4 stuck, 1 limited, 3 wait on you, 1 open question; first: alpha/62a565e4
Observer: 3 sessions; nothing waits on you
```
The counts are `report.phrases` cut to the owner's ranks (stuck, limited, waiting on you), then the live repos' open questions, each repo once, since entry 6 asks what waits on the owner. `first:` names the session (or a question's repo) of the report's first You line; nothing else private.
- Past 120 s, up to `fresh_s`: `Observer (2 min ago): ...`, as agentik-session's band ages.
- Past `fresh_s`, up to 24 h: `Observer (47 min ago): stale; is watch running?`. Stale counts would mislead.
- Past 24 h, no file, no path, or any error: nothing drawn (`next(e)`); a day-old file means the owner stopped watching.
- Not JSON, `v` not 1, over 4096 characters or a key missing: `Observer: headline.json unreadable`, so a skew is loud.
- Dim unless `waits`; cut to `bodyColumns`; yields while `hasSurvey`.

## §2 Where its facts come from
(a) Each band computes the verdicts through a verb (`ps`, `agentik-agents status`, `git status` per repo, every state dir): six sessions refreshing twice a minute make twelve reads where the watch makes one, and a slow `ps` stalls the hooks worker all Mods share. (b) `watch` and `report`, which already make the read, write a small file; the band reads only that. Picked: (b), on cost (one small read, no child process), and because with no watch the band says so (entry 4).

`<state>/headline.json`, in the observer's own root; not `band.json`, which the session plugin's `admission/band.json` holds.

| key | value |
|---|---|
| `v` | 1 |
| `at` | the read's time, epoch seconds |
| `fresh_s` | `watch`: max(180, 3 x `--every`); `report`: 300 |
| `writer` | `watch` or `report` |
| `line` | `report.band_line(...)`, the text after `Observer: `, cut at 160 |
| `waits` | true when a move ranks stuck, limited, waiting on you or question |

`watch` writes it after each read's record append, `report` on every run; `status` still writes nothing. `guard.write` moves a temporary file over it (`os.replace`): no half file. A failed read writes nothing.

## §3 The Mod
Under `plugin/`:
- `hooks/hooks.json`: `{"modules": ["./band.tsx"]}`.
- `hooks/band.tsx`. `session.start` reads `AGENTIK_OBSERVER_STATE`, `XDG_STATE_HOME`, `HOME` once (`$.env.get`), resolves the path as `roots.resolve_observer` does, and arms `$.clock.after(0, refresh)` and `$.clock.every(30_000, refresh)`. `refresh`: one `$.clock.now()`, one `$.fs.read`, §1's text into the one `$.state` value `observer.band` (`{text, waits}`) when it changed. `ui.render` on `AbovePrompt` reads that value, awaits `next(e)` and draws a column: its `Text`, then what the plugins beneath drew unless it is the engine's own (`type: 'engine'`), so it composes with agentik-session's band in either order. Each `.catch` answers `next(e)`.
- `types/index.d.ts`: `ObserverBand = {text: string; waits: boolean}` under `PluginState.observer`, named in `plugin.json`.
- `hooks/band.test.tsx`, run by `claude plugin test plugin`.

It trails the watch by a tick and 30 s at most. A hook has the engine's 10 s, `$` calls not counted; it never sleeps, waits on one capped read, writes only its `$.state` value and takes no model turn. It ships in `observer@agentik` 0.5.0 (`claude plugin update`, `/reload-plugins`).

## §4 What it never does
observer-r1 §3.8 stands and gains: the module calls none of the nouns §6 line 11 greps for and hooks no gating event, so it cannot refuse, rewrite or start anything; it runs nothing, so the guard's table is unchanged. The one new Python write, `headline.json`, goes through `guard.write`. No network, model or tokens.

## §5 Where it lands (for the packet's drafter)
- `observer/report.py`: `band_line(sessions, verdict_by_sid, moves)`, pure. `observer/headline.py` (new): `path()`, `facts(...)`, `write(...)`, called from `watch.tick` and `cli.report_verb`, whose error line names it.
- `Makefile`: `modtest` (`scripts/bounded --wall 60 -- claude plugin test plugin`) in `check-unlocked`, unrun without `claude` as `validate`.
- `tests/test_headline.py`; twins as in agentik-session: both tests read the headline and band from `plugin/hooks/fixtures/headline.mjs`.
- 0.5.0 in `observer/__init__.py`, `pyproject.toml`, `plugin.json`, `tests/test_cli.py`.
- `design/readme/source.md` (the band in What it does, Commands and skills, The state it reads, Tests, Status, Layout); `README.md` its byte copy; the sidecar re-summed.
- `SKILL.md`, The rule: `stale` means the owner's watch is off; a session never starts `watch` to clear it.
- observer-r1 §3.1, §3.7 and `DESIGN.md` point here; `NICE_TO_HAVE.md` drops its band line.

## §6 Acceptance criteria
Fixture runs: the kit (`TZ=UTC`, a fresh `AGENTIK_OBSERVER_STATE`, the fixture `--ps`), `--now 2026-10-16T12:00:00Z`.
1. `band_line` over the 13 live sessions is `13 sessions; 4 stuck, 1 limited, 3 wait on you, 1 open question; first: alpha/62a565e4`; busy alone with no question, `N sessions; nothing waits on you`; `python3 -m unittest tests.test_headline`.
2. `watch --ticks 1` writes exactly six keys: `v` 1, `at` 1792152000, `fresh_s` 180, `writer` `watch`, line 1's text, `waits` true; `--every 300` gives `fresh_s` 900.
3. `report --peek` writes `writer` `report`, `fresh_s` 300; `status` and `status --json` leave no file.
4. A failed second read leaves the file byte for byte.
5. The file is under 1024 bytes; `grep -c "guard.write" observer/headline.py` prints 1; the AST test passes.
6. The fixture's `line` equals `HEADLINE`'s.
7. On `terminal` and `desktop`, `timeoutMs: 1000` each: 60 s old draws `Observer: ` and the line; 150 s `Observer (2 min ago): `; 181 s (`fresh_s` 180) `Observer (3 min ago): stale; is watch running?`; 25 h and missing (`fs.read` throws) nothing; not JSON, `v` 2, 5000 characters `Observer: headline.json unreadable`; `hasSurvey` passes; no hook skipped.
8. The file changed, the mock clock moved 30 s: the new line shows; `fs.read` counts one per period, none per render.
9. A `Text` drawn beneath follows the band's row; the engine's own beneath gives the row alone.
10. The path: `<AGENTIK_OBSERVER_STATE>/headline.json`, else `<XDG_STATE_HOME>/agentik-observer/`, else `<HOME>/.local/state/agentik-observer/`.
11. `grep -cE '\$\.(process|http|model|prompt|agent|tool|command|session|store)\b|\$\.fs\.write|\$\.env\.set' plugin/hooks/band.tsx` prints 0; `grep -oE "on\('[a-z.]+'" plugin/hooks/band.tsx | sort -u` names `session.start`, `session.end` and `ui.render` alone. The end observer only cancels timers and invalidates outstanding reads.
12. `make validate` green, no `gating hook` line; `make modtest` green in its wall.
13. `make check` green, hygiene clean, 0.5.0 in four places, `readme: fresh`.
14. Live, by hand, read-only: `watch` running, two sessions draw its line within 90 s; stopped, the stale line within `fresh_s` + 30 s; agentik-session's band still drawn. The charter records counts only.

## §7 Proofs owed and the open fork
Owed: an installed plugin loads a hooks module beside commands and a skill, and `$.fs.read` outside the session's directory asks no permission. agentik-session's plugin does both; line 14 proves it.

The fork, user experience so the owner's: the band while no watch runs. (a) `stale; is watch running?` for 24 h, then nothing; recommended: it says why, and stops once the owner stopped watching. (b) Nothing once stale. (c) The last counts with their age. The packet builds (a) unless the owner says otherwise.

Settled, 2026-10-17: the owner chose (a) through the selector, the recommended answer. The refuter round found nothing blocking and nine non-blocking findings (`design/review-band-r1.md`); the packet folds them in where cheap, F1 first (a `report` run never makes a running watch's band read stale).
