# Packet ob9-observer-describe: `describe --json` answers the suite, the wish list holds its table, and the README states today's tool

| item | value |
|---|---|
| from | hq's row ob9-observer-describe (the suite's `describe --json` read gets a usage refusal from the observer, which reads as `unreadable`); this repo's `NICE_TO_HAVE.md` row on `scripts/recordlint` |
| pin | main `c937c10` (0.11.1) |
| wall | this worktree only, under `plugins/observer/`; no push, no install; temp HOME and temp `XDG_CACHE_HOME` in every test; no live `~`; nothing under `plugin/` or `scripts/`, so no version move; `Makefile` unchanged (R5 struck) |
| may touch | `observer/cli.py`, `tests/test_ob9_describe.py` (new), `tests/test_cli.py` where it lists the verbs, `NICE_TO_HAVE.md`, `README.md` with `design/readme/source.md` and `design/readme/rendered.sha256`, this packet, `history/sittings/<date>-<n>-ob9-observer-describe.md` |
| acceptance | the table in section 3; `scripts/doclint` prints nothing; `scripts/recordlint NICE_TO_HAVE.md` prints `held: 20 rows`; `scripts/hygiene --require-private --commits main..HEAD` exits 0 |
| budget | one builder, about 90 tool calls |
| verify | `make check` through the gate |

## 1. What the source says

- The suite's guide, section 11.3: `describe --json` is the one fixed argv; it prints one
  `agentik.describe/1` object with `tool`, `version`, `summary` (one sentence under 80
  characters), `repo`, `plugin`, `needs`, `verbs` (every first-level verb in help's order) and
  `reads`; `describe` with no `--json` exits 2 with one line naming `describe --json`, and an
  unknown word after `describe` exits 2. Section 11.7 items 1 and 8: exit 0, one object, no
  escape byte, under 1 s, and nothing written outside `$XDG_CACHE_HOME/agentik/`.
- At the pin the observer has six verbs and no `describe`; the wish list is a bullet list that
  `scripts/recordlint` skips (no canonical header); the README says five verbs and 0.6.0.

## 2. Rulings

- R1: `agentik-observer describe --json` prints one `agentik.describe/1` object: `tool`
  `observer`, `version` `__version__`, a one-sentence `summary`, `repo`
  `agentik-dev/agentik-observer`, `plugin` `observer@agentik`, `verbs` every first-level verb
  in help's order, `describe` included, each `top: false`; `needs` one `program` row for each of
  `guard.PROGRAMS`, `ps` alone `optional: false`. Exit 0, under 1 s, no escape byte, no write.
- R2: `reads` is `[]`: the observer has no config read and its `doctor --json` is not section
  11.5's object, so the suite keeps asking `doctor --json`, then plain `doctor`, as now.
- R3: `describe` alone, or with another word than `--json`, exits 2 with one line naming
  `describe --json`; `--help` lists `describe`.
- R4: `NICE_TO_HAVE.md` takes the canonical table `| id | level | area | finding | evidence |
  from |` under a `##` heading; ids `n1` upward in file order, `level` `S4`; the row on
  `scripts/recordlint` leaves, since this row fixes it; each row under 400 characters with
  every repro and source kept.
- R5: struck; no `make` target changes.
- R6: the README states the tree as it is: the version `observer/__init__.py` holds, seven
  verbs with `inspect` and `describe` in the table, the `doctor` sample's version, and the
  vendored scripts' line as the gate runs them. Source and README alike; the sidecar rewritten
  by `shasum -a 256 design/readme/source.md README.md`.
- R7: tests first, each seen red.

## 3. Interfaces and acceptance

| line | proof |
|---|---|
| A1 | `describe --json` in a child with a temp HOME: exit 0, stdout one JSON object and a newline, every key of section 11.3 of the right type, `schema` `agentik.describe/1`, `ok` true, `tool` `observer`; red at the pin |
| A2 | `verbs`' names equal `cli.VERBS` and the help index's order, `describe` in them, each `top` false; `needs` names `guard.PROGRAMS` in order, `ps` alone required |
| A3 | `reads` is an empty list; `summary` one sentence under 80 characters |
| A4 | the child ends inside 1 s, stdout holds no ESC byte, and the temp HOME holds after the read the files it held before, byte for byte |
| A5 | `describe`, `describe extra`, `describe --json extra`: exit 2, stdout empty, one stderr line naming `describe --json`; `--help` and `help` list `describe`; red at the pin |
| A6 | `scripts/recordlint NICE_TO_HAVE.md` prints `NICE_TO_HAVE.md: held: 20 rows` (skip at the pin) |
| A7 | `cmp README.md design/readme/source.md` and `shasum -c design/readme/rendered.sha256` pass; the README names 0.11.1 and seven verbs |
| A8 | `git diff --stat main..HEAD` names the may-touch files alone |

## 4. Findings that name this row

- the wish list's row on `scripts/recordlint` (it leaves with R4)

## 5. Forbidden reads

- live state under `~/.local/state` and `~/.claude`; any checkout beside this repo.

## 6. Report

The builder's record, one table of acceptance lines, the branch and head.
