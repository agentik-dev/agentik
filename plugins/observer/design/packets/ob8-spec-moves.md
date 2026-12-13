# Packet ob8-spec-moves: the spec tool's waiting revisions, held ids and open proposals as moves

| item | value |
|---|---|
| from | hq `design/55` section 4.3, section 7's row for agentik-observer and section 10 step 8; hq `history/sessions/NOTE-2026-12-11-step-8-observer-read.md` |
| starts | when agentik-spec 0.11.3 (`fx4-status-repo`: `status` takes `--repo DIR`) is installed |
| pin | main `d087aba` (0.10.3) |
| wall | this worktree only; no push, no install; temp HOME and temp state roots in every test; no live `~`; no real `agentik-spec` in a test, only stubs on a temp `PATH` |
| may touch | `observer/{guard,sources,verdict,cli,watch,report}.py`, `README.md` with `design/readme/source.md` and `design/readme/rendered.sha256`, `observer/__init__.py` and `tests/test_cli.py` for the version alone, `plugin/commands/*.md` and `plugin/skills/observer/` where they list the moves or the programs, `pyproject.toml`, `plugin/.claude-plugin/plugin.json` and what `scripts/plugin-version-check` names, `tests/test_ob8_spec_moves.py` (new), `tests/test_guard.py` where it pins the programs, `NICE_TO_HAVE.md`, `HANDOFF.md`, this packet, `history/sittings/<date>-<n>-ob8-spec-moves.md` |
| acceptance | the table in section 3; `scripts/doclint` prints nothing; `scripts/hygiene --require-private --commits main..HEAD` exits 0 |
| budget | one builder, about 90 tool calls |
| verify | `make check` through the gate |

## 1. What the source says

- design/55: a requirements file placed by any tool starts nothing by itself; a person is told.
  The observer shows it as a move for the person, and with it a held id and an open proposal.
- agentik-spec 0.11.3, two reads that write nothing, each exit 0 whatever it finds in a git
  checkout and exit 2 on one line where `DIR` is no folder or is in no git checkout:
  `agentik-spec status --check --json --repo DIR` prints `{"schema":
  "agentik.spec.status-check/1", "waiting": [{"key", "revision", "last", "path"}],
  "unreadable": [path]}`; `agentik-spec status --json --repo DIR` prints `{"schema":
  "agentik.spec.status/1", "keys": [{"key", "revision", "counts", "ids", "questions",
  "proposals", ...}], "lists", "unread"}`, `counts` an object of the ten states by name (`held`
  among them), `proposals` the open ones, each with `stale`. Each took 0.09 s here at 0.11.1,
  run inside a checkout with no key, where `waiting` and `keys` are empty lists.
- At the pin a move is `{rank, sid, repo, text, paste}` (`verdict._move`). `cli._moves` joins
  each session's moves and `verdict.question_moves`, for `status --json`, `report` and `watch`;
  `resources.resource_moves` joins beside it. `RANK["question"]` is 3.
- `guard.run` is the only path to a child. It allows seven programs and, for all but git, only
  the exact argv forms of `ALLOWED_ARGV`, with the placeholders `<minutes>`, `<pids>` and
  `<mount>`; it gives a child no working folder. Statement 1.3 of `SPEC.md` holds it to
  `guard.PROGRAMS`. The gather step reads the machine's resources only where `--ps` is absent.

## 2. Rulings

- R1, the guard: `PROGRAMS` gains `agentik-spec`, with two forms: `agentik-spec status --check
  --json --repo <dir>` and `agentik-spec status --json --repo <dir>`. `<dir>` is a new
  placeholder: an absolute path with no control character. The module's first comment and
  `README.md`'s paragraph on the guard name both forms.
- R2, the read: once a look, in the gather step and only where `--ps` is absent, for each
  distinct checkout top of a live top-level session, in the sessions' order: the first form,
  then the second, each under a 2 s wall. At most 12 checkouts a look, and no checkout is
  started once 4 s of the look have gone to these reads. Exit 127 from the first child of a
  look ends the reads of that look. A read that timed out, exited non-zero, printed no JSON
  object, named another schema or failed a pin gives no move and changes no exit code. The
  pins: `waiting`, `unreadable` and `keys` lists; in a waiting entry `key` text, `revision` a
  number, `path` text; in a key `key` text, `counts` an object, `proposals` a list.
- R3, the moves, each of rank `RANK["question"]` with no sid, the repo the session's name for
  its checkout, joined after the question moves wherever `cli._moves` is read; `inspect` gains
  none. One text serves `copy_safe` and its absence.
  - a waiting entry: `<repo>  requirements <key> revision <n> waits for its intake`; the paste
    `agentik spec intake <path>`, the path quoted as `shlex.quote` quotes.
  - a key whose `counts.held` is above 0: `<repo>  requirements <key>: <n> held by an open
    question`; the paste `cd <top> && agentik spec status <key>`.
  - a key with open proposals: `<repo>  requirements <key>: <n> open proposals`, `(<m> stale)`
    after it where `m` is above 0; the same paste.
  - unreadable paths of a checkout: one move, `<repo>  <n> requirements files cannot be read`;
    the paste `cd <top> && agentik spec status --check`.
  A count of 1 is said in the singular. A move whose kind, key, revision and counts equal an
  earlier move's of the look is left out (two checkouts with one records holder). At most 6
  such moves a look, then one that counts the rest, its paste `agentik spec status`.
- R4, text from an answer: a key goes through `verdict.cut` with control characters removed.
  A path, or a key, that holds a control character is never printed: that entry's paste is
  `cd <top> && agentik spec status --check`.
- R5: the headline and the band count these moves as they count a question's move; no rank is
  added, and the record gains no line.
- R6, `doctor`: one row for `agentik-spec`, found or not, in the form of its row for
  `agentik-agents`; absent is no failure.
- R7: where no checkout has a key, a file that cannot be read or the tool, the bytes of
  `status`, `status --json`, `report` and the watch's screen are the pin's.
- R8: version 0.11.0, alone in the last commit, in each place `scripts/plugin-version-check`
  names; one HANDOFF row after the highest.
- After review 1 (B1; N1, N4, N5, N8). R5a: `report.band_line` and `compact_glyph_summary` add
  each question-rank move with no sid that is no question move to the open questions' count,
  and `first:` names the first of them all. R9: a key goes through `term.clean`; `inspect`
  starts no spec read. R10: 0.11.1 in place of R8's 0.11.0.

## 3. Interfaces and acceptance

| line | proof |
|---|---|
| A1 | `guard.check` passes both forms with an absolute folder; refuses a third form, an extra argument, a relative folder and a folder holding a newline; red at the pin |
| A2 | a stub answering one waiting entry: `report --json`'s `moves` holds the move of R3 with its paste, rank 3, and `status --json`'s holds it with no paste, as every move there; red at the pin |
| A3 | a stub answering one key with `held` 2 and three open proposals, one stale: two moves, their texts and pastes R3's |
| A4 | the stub writes each argv it is started with to a file: after one look over two sessions of one checkout and one of another, the file holds the two forms once for each checkout, each with its `--repo` |
| A5 | two checkouts whose stubbed answers are equal: one move of each kind, not two |
| A6 | no `agentik-spec` on the `PATH`: no move, `status`, `status --json` and `report` byte for byte the pin's over the same fixture; `doctor` holds the row |
| A7 | the stub sleeps 5 s: the look returns inside 6 s with no spec move, and no process of the stub is left |
| A8 | the stub exits 2, prints text that is no JSON, names another schema, or answers `waiting` as text: no move, the exit code unchanged |
| A9 | a key and a path holding `\x1b[31m` and a newline: no control character in `status`, `status --json`, `report` or a watch frame, and that move's paste names `status --check` |
| A10 | 9 waiting entries: 6 moves, then the move that counts 3 more |
| A11 | with `--ps FILE`: the stub is never started |
| A12 | by the builder, once, outside the tests: the installed `agentik-spec` (0.11.3) through `guard.run` with both forms over a temp git repo holding one ready requirements file: the first answer's `waiting` holds its key |
| A13 | the new tests green under `/usr/bin/python3` (3.9) and under 3.12; no existing test edited but one that pins the guard's programs or the version, named in the record |
| A14 | `git diff --stat main..HEAD` names the may-touch files alone; the version alone in the last commit |
| A15 | one spec move and no open question: the band's line says `1 open question; first: <repo>`; one open question and two spec moves: the band and the glyph count 3; red at `5274843` |
| A16 | A9's key holds no `[31m` and a key's U+202E reaches no output; `inspect` over a stub's fixture never starts it; red at `5274843` |

## 4. Findings that name this row

- none

## 5. Forbidden reads

- live state under `~/.local/state` and `~/.claude`; any checkout beside this repo; the real
  `agentik-spec` in any test (A12 alone runs it, over a temp repo and a temp HOME).

## 6. Report

The builder's record, one table of acceptance lines, the branch and head.
