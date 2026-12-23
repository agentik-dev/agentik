---
name: cli-ux
description: Design, scaffold, and verify modern CLI surfaces in Go (cli-base), Python (agentik_term), and POSIX sh under the Cross-Project CLI Style Guide.
allowed-tools: Read, Grep, Glob, Edit, Write, Bash
---

# Cross-Project CLI Style Guide (`cli-ux`)

Apply this skill whenever you design, scaffold, implement, or review a command-line interface, subcommand, flag, prompt, table, live progress region, or refusal message. Canonical specification: `packages/commons/docs/CLI-STYLE-GUIDE.md` in `github.com/agentik-dev/agentik`.

## 1. Choose the Right Runtime Base

- **Go (`1.27+`, 100% stdlib)**: build on `github.com/agentik-dev/cli-base` (`term`, `render`, `live`, `prompt`, `cli`, `buildinfo`, `cliguard`, `clitest`).
  - Scaffold a new Go CLI repository in seconds:
    ```sh
    go run github.com/agentik-dev/cli-base/cmd/cli-new@latest init nodectl --module example.org/nodectl --env-prefix NODECTL
    ```
  - Preview all interactive and degraded visual components locally:
    ```sh
    go run github.com/agentik-dev/cli-base/cmd/clidemo@latest --static --width=80
    ```
- **Python (`3.9+`, 100% stdlib)**: use `agentik_term` (`from agentik_term import term`), synced into `plugin/lib/agentik_term/` via `agentik-commons/scripts/sync <repo>`.
- **POSIX `sh` (`< 120` lines)**: use only for thin front-door dispatchers (`bin/agentik`). Emit zero ANSI escapes; delegate rich output to the underlying Go or Python binary.

## 2. Non-Negotiable Truth, Stream, and Exit Laws

1. **Unknown is never a pass**:
   - Every grading verb (`status`, `verify`, `doctor`, `plan`) distinguishes `ok`, `warn`, `fail`, and `unknown`.
   - `unknown` wears `?` in its own violet token (`TokenUnknown`, never green or amber), never spins or shimmers as if active, and never exits `0`.
2. **Exit table (`0 / 1 / 2 / 3`)**:
   - `0` (`OK`): completed with zero `fail` and zero `unknown` rows.
   - `1` (`Fail`): at least one `fail`/`broken` row.
   - `2` (`Usage` / `Tool`): invalid flags, unknown verb, unreadable config, or unattended write refused before execution.
   - `3` (`Unknown` / `NotInstalled`): at least one `unknown` row and zero `fail` rows (`Fail` strictly outranks `Unknown`); in front-door launchers, binary or runtime tree missing.
3. **`--json` changes rendering, never the exit code**:
   - Emit valid UTF-8 JSON on `stdout` ending with `\n` and zero ANSI escapes (`cli.EmitJSON` / `Term.json`).
   - Route prompts, `next:` hints, and refusals to `stderr` when `stdout` carries structured output.
   - Keep verbose diagnostics out of terminal output; write structured logs under `~/.local/state/<tool>/` and name the path once in a dim `log` row.
4. **Zero-connection `help` and `version`**:
   - Answer `-h`, `--help`, `help`, `<verb> --help`, `--version`, and `version` from static metadata before dialing any socket, reading secrets, or touching the network.
5. **Knob precedence (`flag > $ENV > default`)**:
   - Resolve every configurable path or target via `cli.Knob` (`flag` overrides non-empty `$ENV`, which overrides relative `default`). Refusals must name both `--flag` and `$ENV` and unwrap `*fs.PathError`.

## 3. Sealed Glyphs, 4-Tier Palette, and Degraded Matrix

Never type status runes, spinner frames, or box-drawing characters inline in command packages; route every mark through `term.Glyphs.For(m)` (Go) or `term.glyphs_for(m)` (Python).

| Role | UTF-8 | ASCII (`--ascii` / `TERM=dumb` / C locale) | Token |
|---|---|---|---|
| `ok` / `done` | `✓` | `+` | `TokenOK` |
| `fail` / `broken` / `refused` | `✗` | `x` | `TokenBroken` |
| `warn` / `drift` / `held` | `!` | `!` | `TokenWarn` |
| `unknown` / `unchecked` | `?` | `?` | `TokenUnknown` (violet: `rgb(192,132,252)` / `256:177` / `35`) |
| `question` (menu prompt) | `?` | `?` | `Bold + TokenAccent` (never on an `unknown` row) |
| `note` / `waiting` / `skipped` | `·` | `.` | `TokenMuted` / `TokenInfo` |
| `transition` | `→` | `>` | `TokenAccent` |
| `light_on` / `light_off` | `●` / `○` | `*` / `o` | `TokenOK` / `TokenWarn` / `TokenBroken` / `TokenMuted` |
| `cursor` | `❯` | `>` | `TokenAccent` |
| `spinner` (100ms) | `⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏` | `\| / - \` | `TokenAccent` |
| `bar_done` / `bar_left` | `━` / `─` | `#` / `-` | `TokenAccent` / `TokenMuted` |
| `rule` / `accent` / `tree` | `─` / `│` / `├─` `└─` `│ ` | `-` / `\|` / `\|-` `` `- `` `\| ` | `TokenRule` / `TokenBroken` |

- **Color tiers (`ColorTrue` -> `Color256` -> `Color16` -> `ColorNone`)**:
  - `ColorTrue` when `COLORTERM` contains `truecolor`/`24bit` or `TERM` matches `kitty`, `ghostty`, `wezterm`, `alacritty`, `iterm`, `rio`; `Color256` when `TERM` contains `256color`; `Color16` fallback; `ColorNone` on pipes (unless `--color`), `--plain`, `--json`, `--no-color`, `TERM=dumb`, or `NO_COLOR != ""`.
  - **Truth invariant**: `Visible(Screen) == NO_COLOR` byte-for-byte on static frames.
- **Redraw suppression**: disable in-place redraws, spinners, and shimmer whenever `stdout` is not a TTY, `--plain`, `TERM=dumb`, `CI != ""`, `--accessible`, `<TOOL>_ACCESSIBLE != ""`, or `CLI_ACCESSIBLE != ""`.
- **Forbidden characters**: zero emoji, zero retired glyphs (`✔`, `⚠`, `█`, `░`), zero en-dashes (`U+2013`), and zero em-dashes (`U+2014`).

## 4. Layout, Live Motion, Prompts, and Copy-Safety

- **Scrollback-only**: never emit `\033[?1049h` (alternate screen) in normal verbs.
- **Width ladder**: `COLUMNS` (`>= 40`) -> `TIOCGWINSZ` (`>= 40`) -> `80`. Re-read width per draw.
- **Priority tables (`render.Table` / `Term.table`)**:
  - Mark copyable IDs, handles, paths, and commands `Cut: Whole` so they are never truncated.
  - On narrow widths (`60` or `80` cols), shrink `Wrap` -> shrink `Head` -> drop lower-priority columns into indented `label: value` detail lines beneath the row. Draw header `─` rules on `Screen` only, never on `Plain`.
- **Quiet-by-default readings (`render.Reading` / `Term.reading`)**:
  - Lead with `● <grade>   <counts>` and right-aligned elapsed duration. Show only `warn`, `fail`, and `unknown` rows by default (`--all` shows `ok` rows).
  - Render empty capability sections via `EmptySection` / `empty_section` (`· <name>   none yet`, `start   <cmd>`, `guide   <url>`); never write prose summary paragraphs or "do this first" directives.
- **Live regions (`live.Live`)**:
  - Bracket every in-place update in DEC Mode 2026 (`\033[?2026h` ... `\033[?2026l`) and guarantee `\033[?25h` cursor restoration on all exit and signal paths (`cli.SignalContext`).
  - Use `Shimmer` only on active `Screen` rows; freeze rows on static `·` during stale reads and never shimmer `? unknown` or closed rows.
  - Render progress bars **only** when a positive byte/item total is known (`<elapsed> of <budget>` for deadlines, elapsed alone for unbounded waits).
- **Menus & confirmations**:
  - Use `prompt.Menu` / `Selector` for choices (listing CLI flags and exiting `0` when `!Prompt`).
  - Gate mutating human verbs behind `cli.ConfirmWrite` or `cli.ConfirmWriteTTY` (`/dev/tty`), requiring the target's exact name with no `-y`/`--yes` bypass.
- **Copy-safe refusal cards (`render.Refusal.Card` / `Term.refusal_card`)**:
  - Draw `✗ <kind>   <state>` on row 0 and a red left `│` (`|`) rail on metadata rows with **zero right-hand border**.
  - Place every runnable `fix` command, continuation command, or wrapped standalone path on its own **unprefixed** 4-space indented line (`    nodectl ...`) so triple-click copies a clean shell command.

## 5. Pre-Commit Verification Checklist

Before finishing any CLI change, verify all applicable gates pass offline:

1. **Go CLIs**: `cliguard.StdlibOnly` (or `DirectRequires`), `cliguard.GofmtClean`, `cliguard.NoRetiredGlyphs`, `cliguard.MarksRoute`, `cliguard.HermeticEnv`, `clitest.AssertColorCarriesNoFact`, `clitest.AssertPlainClean`, `clitest.AssertSyncBalanced`, and width goldens (`60, 80, 120, 160`).
2. **Screen prose & hygiene**:
   ```sh
   scripts/screenlines check <golden-or-screen-dumps...>
   scripts/hygiene
   ```
   Ensure zero `error` hits (no `; ` chains, contractions, trailing periods on fragments, hedges, reassurances, or `U+2014` em-dashes).
