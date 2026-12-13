# Packet hr1-spec-revisions: the spec tool's waiting revisions in `status` and `status --check`

| item | value |
|---|---|
| from | hq `design/55` section 4.3, section 7's row for agentik-harness, section 10 step 8 and section 15's F1; hq `design/18`, the amendment of 2026-12-11 |
| pin | main `6efe13f` (0.4.9) |
| wall | this worktree only; no push, no install; temp HOME, XDG_STATE_HOME and XDG_CONFIG_HOME in every test; no live `~`; no real `agentik-spec`, only stubs on a temp `PATH` |
| may touch | `plugin/lib/public.json`, `plugin/lib/agentik_suite/{status,status_read,status_screen}.py`, `plugin/lib/agentik_term/messages.md`, `plugin/.claude-plugin/plugin.json` and what `make plugin-version-check` names, `tests/test_hr1_spec_revisions.py` (new), `NICE_TO_HAVE.md`, `HANDOFF.md`, this packet, `history/sittings/<date>-<n>-hr1-spec-revisions.md` |
| acceptance | the table in section 3; `scripts/doclint` prints nothing; `scripts/hygiene --require-private --commits main..HEAD` exits 0 |
| budget | one builder, about 90 tool calls |
| verify | `make check` through the gate |

## 1. What the source says

- design/55: a requirements file placed by any tool starts nothing by itself. A person is told by
  a notice: the harness's `status --check`, which a session's start already shows, reads
  `agentik spec status --check` as one more of its sources, listed under `reads` in `public.json`,
  inside the 2 s the session's hook gives the check. The notice is one line among the check's
  lines; the session shows the first with a count of the rest and names `agentik status`.
- `agentik spec status --check --json` (agentik-spec 0.10.1, `docs/requirements-1.md`) prints one
  object and exits 0 whatever it finds: `{"schema": "agentik.spec.status-check/1", "ok": true,
  "tool": "spec", "waiting": [{"key", "revision", "last", "path"}], "unreadable": [path]}`,
  `revision` a number, `last` a number or null, each path absolute and never quoted. It reads the
  working folder's records holder and takes no path. Measured in agentik-hq: 0.07 s, three runs.
- At the pin `status --check` (`status.py`) reads the user file's watchers, one `ps` and each beat
  file, and runs no tool. The full read (`status_read.py`) runs each read a tool's `describe`
  declares with kind `status` and a name `READS` maps to a part; `public.json`'s `reads` names a
  tool's reads so that a tool with no file that runs reads `not installed`. `public.json` names
  `spec` among `tools` and holds no `spec` key under `reads`. The `owner` part is
  `{state, hands, steps}`.
- agentik-spec's `describe` does not declare the read yet. Its session is asked by a session
  line; this packet's tests use a stub and wait for nothing.

## 2. Rulings

- R1: `public.json`'s `reads` gains `"spec": ["revisions"]`.
- R2, the full read: `READS` gains `"revisions": "owner"`. The `owner` part gains the key
  `revisions`: the number of `waiting` entries of the read's answer, or null where no such read
  ran or a pin failed. The pins: `waiting` a list, `unreadable` a list, and in each waiting entry
  `key` text, `revision` a number, `path` text. `_owner` takes the charter's sources and the
  revisions' sources apart by name. Each waiting entry adds one line to the object's list for the
  person's hand: part `owner`, kind `revision_waiting`, the key as its name, the remedy
  `agentik spec intake <path>`; each unreadable path adds one of kind `revision_unreadable` with
  the remedy `agentik spec status --check`. The read runs in the working folder and takes no
  checkout argument.
- R3, the screen: the owner line draws the revisions count only where it is above 0, and draws it
  as not counted where a `revisions` source ran and its count is null. An object without the key
  draws as at the pin.
- R4, the check form: where the finder gives a file that runs for `spec`, `status --check` runs
  that file with `status --check --json` in the working folder, started beside `ps`, under a
  1 s wall, its process group killed at the wall. The argv is fixed in the harness beside the
  read's name. The check runs no `describe` and reads no cached answer. Where no file runs for
  `spec`, the check's text, its `--json` object and its exit code are the pin's.
- R5, the check's lines: after the watchers' lines, one line for each waiting entry (the key,
  the revision and `run: agentik spec intake <path>`) and one for each unreadable path, graded
  as a watcher that is not running, so either gives exit 1. At most 8 such lines, then one line
  with the count of the rest and `agentik spec status --check`. A read that timed out, exited
  non-zero, printed no JSON object or failed a pin prints no line and does not change the exit
  code.
- R6, the check's object: with `--json`, the object gains `revisions`, held only where a file
  runs for `spec`: `{"state", "ms", "waiting": [{"key", "revision", "path"}], "unreadable":
  [path]}`, the state one of `ok`, `timed out`, `unreadable`, `changed`.
- R7, text from the answer: a key goes through the reader's cleaning (control characters
  removed, cut at its bound). A path is printed, quoted for a shell as `shlex.quote` quotes, only
  where it holds no control character; otherwise the line's remedy is
  `agentik spec status --check`.
- R8, the catalogue: the new lines are entries of `messages.md`, in the form of
  `status.missing` and `status.owner.steps` (with `.one` and `.uncounted`).
- R9, the wish list: two rows after the highest, from row hn9-agy-lane's review 1. N1:
  `plugin/lib/agentik_harness/exec_run.py`, a subscription-only host named by `AGENTIK_HOST=agy`
  or `defaults.host: agy` with lane `api` or `local` still runs on that lane, exit 0, the
  journal's host `api` or `claude`; S4. N2: the same file's local-lane guard
  `local lane runs via claude (cannot use --host %s)` can no longer be reached from the command
  line; keep it as a guard or drop it; S4.
- R10: version 0.5.0 by hand (no `stamp` target), alone in the last commit under `plugin/`; one
  HANDOFF row after the highest.

## 3. Interfaces and acceptance

| line | proof |
|---|---|
| A1 | `public.json`'s `reads` holds `"spec": ["revisions"]` |
| A2 | full read, a stub `agentik-spec` whose `describe --json` declares the read and whose answer holds two waiting entries and one unreadable path: `status --json` gives `owner.revisions` 2, three hand lines of part `owner` with their remedies, and the source `revisions` `ok`; red at the pin |
| A3 | full read, the stub's `describe` without the read: `owner.revisions` is null, the screen's owner line is the pin's |
| A4 | full read, an answer whose `waiting` is no list: the source reads `changed`, the count is null, the screen says not counted |
| A5 | full read, no file that runs for `spec`: the source `revisions` reads `not installed` |
| A6 | check form, no watcher declared, the stub answers one waiting entry: one line, exit 1; `--json` holds `revisions` with state `ok`; red at the pin |
| A7 | check form, one declared watcher missing, the stub sleeps 5 s: the call returns inside 2 s, prints the watcher's line alone, exits 1, and no process of the stub is left |
| A8 | check form, the stub exits 2, prints text that is no JSON, or answers `waiting` as text: no line, the exit code the watchers' alone; `--json` names the state |
| A9 | check form: the stub writes each argv it is started with to a file; after `status --check` the file holds `status --check --json` alone |
| A10 | check form, no file that runs for `spec`: stdout, the `--json` object and the exit code are the pin's, byte for byte |
| A11 | a key and a path holding `\x1b[31m` and a newline: no control character reaches stdout in either form, and the path's line names `agentik spec status --check` |
| A12 | check form, 11 waiting entries: 8 lines, then the line that counts 3 more |
| A13 | `NICE_TO_HAVE.md` gains R9's two rows after the highest, and no other row moves |
| A14 | the new tests green under `/usr/bin/python3` (3.9) and under 3.12; no existing test edited, except one that pins `public.json`'s `reads`, named in the record |
| A15 | `git diff --stat main..HEAD` names the may-touch files alone; 0.5.0 in the last commit |

## 4. Findings that name this row

- none

## 5. Forbidden reads

- live state under `~/.local/state` and `~/.claude`; the real `agentik-spec`; any checkout beside
  this repo (the hx1 fault: a test that reads the folder beside the repo).

## 6. Report

The builder's record, one table of acceptance lines, the branch and head.
