# Cross-Project CLI Style Guide

This guide defines the shared terminal surface, degraded-mode behavior, exit contract, copy-safety invariants, and screen-prose rules for command-line tools across Go, Python, and POSIX `sh`.

| Runtime | Shared implementation | Quick start |
|---|---|---|
| Go (`1.27+`, stdlib only) | `github.com/agentik-dev/cli-base` (`term`, `render`, `live`, `prompt`, `cli`, `buildinfo`, `cliguard`, `clitest`) | `go run github.com/agentik-dev/cli-base/cmd/cli-new@latest init nodectl --module example.org/nodectl --env-prefix NODECTL` |
| Python (`3.9+`, stdlib only) | `agentik_term` in `github.com/agentik-dev/agentik-commons` (`lib/agentik_term/term.py`, vendored via `scripts/sync <repo>`) | `from agentik_term import term` |
| POSIX `sh` (`< 120` lines) | Thin front doors (`bin/agentik`) | Exec target binary on `PATH`; emit plain stderr lines with zero ANSI escapes |

---

## 1. Truth, Streams, and Exit Codes

### 1.1 Unknown is never a pass

Health and verification measure conformance of observed state to declared intent, never mere reachability. Every check classifies into one of four outcomes:

1. **`ok` (`done`)**: observed state matches intent and every check ran.
2. **`warn` (`attention` / `drift` / `held`)**: degraded, approaching a threshold, past a time budget, or waiting on human action.
3. **`fail` (`broken` / `refused`)**: check failed or action was refused.
4. **`unknown` (`unread` / `unchecked`)**: a probe timed out, a source could not be read, or verification was skipped.

An `unknown` outcome never wears `✓`, never paints green or amber, never spins or shimmers as if work is advancing, and never exits `0`. It wears `?` in its own violet/magenta token (`TokenUnknown`).

### 1.2 Standard exit table (`0 / 1 / 2 / 3`)

Exit codes report the outcome of the task deterministically:

| Exit | Name | Meaning |
|---|---|---|
| `0` | `OK` | Task completed with zero `fail` rows and zero `unknown` rows (warnings pass) |
| `1` | `Fail` | At least one row graded `fail` or `broken` |
| `2` | `Usage` / `Tool` | Bad arguments, unknown verb, unreadable input/config, or unattended write refused before execution |
| `3` | `Unknown` / `NotInstalled` | At least one row graded `unknown` and zero rows `fail` (`Fail` strictly outranks `Unknown`); in POSIX front doors, target tool or runtime tree absent |

`Fail` outranks `Unknown` (`cli.Grade(fail, unknown)`): when a run contains both a broken check and an unread check, fixing the broken check comes before re-probing the unread one.

### 1.3 Stream separation and `--json` parity

- **`stdout` owns the primary result**: static tables, readings, or the `--json` document.
- **`--json` changes the rendering, never the verdict**: a command that exits `1` or `3` on a terminal exits with the exact same code under `--json`. Every `--json` payload is valid UTF-8 JSON terminated by `\n` with zero ANSI escape bytes and control characters stripped (`\x00-\x1f`, `\x7f-\x9f` outside `\n`).
- **`stderr` owns out-of-band guidance**: interactive confirmation prompts, `next: <command>` hints, and tool-level refusals when `stdout` is machine-read.
- **Screen vs diagnostic log**: the terminal shows only facts a person can act on. Verbose wire payloads, stack traces, hashes, and probe timings go to a structured state log (`~/.local/state/<tool>/...`), referenced at most once in a dim `log` row.

### 1.4 Zero-connection help, version, and knob precedence

- **Help and version cost zero I/O**: `-h`, `--help`, `help`, `<verb> --help`, `--version`, and `version` answer from static binary/script metadata before opening any socket, reading credentials, or dialing the network.
- **Knob rule (`flag > $ENV > default`)**: every configurable path or target resolves in strict order: explicit CLI flag, non-empty environment variable, then documented relative default. When a required file or directory is missing, the refusal names both `--flag` and `$ENV`, states which source supplied the bad value, and unwraps the underlying OS path error.

---

## 2. Sealed Marks and 4-Tier Semantic Color Palette

### 2.1 Sealed glyph table (UTF-8 and 1-column ASCII fallback)

Application code never types status runes, spinner frames, or box-drawing characters inline. Every glyph is selected through the active `Mode` (`term.Glyphs.For(m)` in Go, `term.glyphs_for(m)` in Python) so `--ascii`, `TERM=dumb`, and non-UTF-8 locales render cleanly without column drift.

| Role | UTF-8 | ASCII | Width | Semantic Token | When used |
|---|---|---|---|---|---|
| `ok` / `done` | `✓` | `+` | `1` | `TokenOK` (`TokenMuted` when collapsed) | Passing check, completed step |
| `fail` / `broken` / `refused` | `✗` | `x` | `1` | `TokenBroken` | Failed check, refused action |
| `warn` / `attention` / `held` | `!` | `!` | `1` | `TokenWarn` | Drift, warning, over-budget step, human turn |
| `unknown` / `unchecked` | `?` | `?` | `1` | `TokenUnknown` | Unread fact, skipped verification |
| `question` (prompt) | `?` | `?` | `1` | `Bold + TokenAccent` | Interactive menu heading (never on an `unknown` line) |
| `note` / `waiting` / `skipped` | `·` | `.` | `1` | `TokenMuted` / `TokenInfo` | Not reached, skipped step, frozen step, quiet note |
| `transition` | `→` | `>` | `1` | `TokenAccent` | Active step when redraw is off; state handoff |
| `light_on` | `●` | `*` | `1` | `TokenOK` / `TokenWarn` / `TokenBroken` | Top-line reading grade (`healthy`, `degraded`, `unhealthy`) |
| `light_off` | `○` | `o` | `1` | `TokenMuted` | Top-line reading grade when overall state is `unknown` |
| `cursor` | `❯` | `>` | `1` | `TokenAccent` | Highlighted row in an interactive `Menu` |
| `spinner` (100ms cadence) | `⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏` | `\| / - \` | `1` | `TokenAccent` | Live step in flight (never emitted in `Plain` or `!Redraw`) |
| `bar_done` / `bar_left` | `━` / `─` | `#` / `-` | `1` | `TokenAccent` / `TokenMuted` | Bounded progress bar and timeline spans |
| `rule` | `─` | `-` | `1` | `TokenRule` | Section dividers and `Screen` table header underlines |
| `accent` | `│` | `\|` | `1` | `TokenBroken` | Left vertical rail on `Screen` refusal cards |
| `tree_branch` / `last` / `stem` | `├─` / `└─` / `│ ` | `\|-` / `` `- `` / `\| ` | `2` | `TokenRule` | Hierarchical execution trees |

Emoji and retired symbols (`✔`, `⚠`, `█`, `░`, `←`, `↔`, `≤`, en-dash `U+2013`, em-dash `U+2014`) are forbidden in CLI source literals.

### 2.2 Color-tier detection and semantic palette

Color capability resolves across four tiers (`ColorNone`, `Color16`, `Color256`, `ColorTrue`) from injected environment variables (never direct global `os.Getenv` inside renderers):

1. **`ColorNone`**: `--plain`, `--json`, `--no-color`, non-TTY `stdout` without `--color`, `TERM=dumb`, or `NO_COLOR != ""` without `--color`.
2. **`ColorTrue` (24-bit RGB)**: `COLORTERM` contains `truecolor` or `24bit` (case-insensitive), or `TERM` contains `kitty`, `ghostty`, `wezterm`, `alacritty`, `iterm`, or `rio`.
3. **`Color256` (ANSI 256)**: `TERM` contains `256color`.
4. **`Color16` (ANSI 16 SGR)**: fallback whenever color is enabled.

| Token | Role | `ColorTrue` (`38;2;R;G;B`) | `Color256` (`38;5;N`) | `Color16` (SGR) | `ColorNone` |
|---|---|---|---|---|---|
| `TokenAccent` | Active spinner, transition, cursor | `rgb(56, 189, 248)` | `81` | `36` (Cyan) | `""` |
| `TokenOK` | Healthy, done, passing | `rgb(52, 211, 153)` | `78` | `32` (Green) | `""` |
| `TokenWarn` | Drift, warning, held, past budget | `rgb(251, 191, 36)` | `214` | `33` (Yellow) | `""` |
| `TokenBroken` | Broken, failed, refused, rail | `rgb(248, 113, 113)` | `203` | `31` (Red) | `""` |
| `TokenUnknown` | Unread / unknown state | `rgb(192, 132, 252)` | `177` | `35` (Magenta) | `""` |
| `TokenInfo` | Waiting, secondary active note | `rgb(125, 211, 252)` | `117` | `36` (Cyan) | `""` |
| `TokenMuted` | Headers, elapsed, collapsed rows | `rgb(148, 163, 184)` | `245` | `2` (Dim) | `""` |
| `TokenRule` | Dividers, table underlines, tree stems | `rgb(71, 85, 105)` | `240` | `2` (Dim) | `""` |
| `TokenTitle` | Banner titles and section labels | `Bold + rgb(241, 245, 249)` | `Bold + 255` | `1` (Bold) | `""` |

**Color truth invariant**: stripping ANSI escape sequences from any static colored `Screen` output yields the exact byte-for-byte `NO_COLOR` output (`Visible(Screen) == NO_COLOR`). Color reinforces marks and words; it never carries exclusive information.

---

## 3. Degraded Environment and Accessibility Matrix

Every CLI resolves one `Mode` (`Surface`, `Tier`, `Color`, `Redraw`, `Prompt`, `ASCII`) once at startup:

| Condition | `Surface` | `Color` / `Tier` | `Redraw` | `Prompt` | `ASCII` | Behavior |
|---|---|---|---|---|---|---|
| Interactive UTF-8 TTY | `Screen` | `ColorTrue`/`256`/`16` | `true` | `true` | `false` | Full tiered color, width refit, DEC 2026 live region |
| Pipe / file `stdout`, or `--plain` | `Plain` | `ColorNone` | `false` | `false` | locale | Zero escapes, zero decorative rules, natural column widths, nothing cut |
| `--plain` + `--json` together | error | - | - | - | - | Refused (`exit 2`): `--json` and `--plain` name two surfaces |
| `NO_COLOR != ""` on TTY | `Screen` | `ColorNone` | `true` | `true` | locale | SGR escapes off; width refit, marks, and live region remain |
| `--color` on a pipe | `Plain` | `ColorTrue`/`256`/`16` | `false` | `false` | locale | SGR color emitted for pagers (`less -R`); never enables redraw |
| `TERM=dumb` | `Screen`/`Plain` | `ColorNone` | `false` | TTY | `true` | 1-col ASCII marks, zero escapes, zero cursor movement |
| `CI != ""` | `Screen`/`Plain` | per `NO_COLOR` | `false` | TTY | locale | Suppresses live redraw, spinner, and shimmer in CI logs |
| `--accessible`, `<TOOL>_ACCESSIBLE`, or `CLI_ACCESSIBLE` | `Screen`/`Plain` | per `NO_COLOR` | `false` | TTY | locale | Screen-reader mode: one static line per state change, no redraw |
| `--ascii` or non-UTF-8 `LC_ALL`/`LC_CTYPE`/`LANG` | per TTY | per `NO_COLOR` | per TTY | TTY | `true` | Uses 1-column ASCII marks (`+`, `x`, `!`, `?`, `.`, `>`, `*`, `o`) |
| `--no-input` | per TTY | per `NO_COLOR` | per TTY | `false` | locale | Menus list CLI flags for each choice and exit `0` |

---

## 4. Layout, Live Motion, Prompts, and Copy-Safety

### 4.1 Scrollback discipline and width ladder

- **Scrollback is the permanent record**: standard verbs never enter the alternate screen buffer (`\033[?1049h`) or clear the screen (`\033[2J`). When a command finishes or is interrupted, its final state remains readable in scrollback. Only dedicated full-window monitoring loops (`watch`) may use full-screen mode.
- **Width ladder**: `COLUMNS` (integer `>= 40`) overrides; else `TIOCGWINSZ` on `stdout` (`>= 40`); else `80`. Re-read terminal width on each live draw rather than caching at startup.
- **Column measurement (`wcwidth`)**: ANSI CSI/OSC sequences measure `0` columns; Unicode combining and format characters (`Mn`, `Me`, `Cf`) measure `0`; East Asian Wide and Fullwidth (`W`, `F`) measure `2`; all other runes measure `1`.
- **Prose cap and uncut tokens**: standalone prose lines wrap at `min(width, 120)`. Standalone runnable commands, file paths, URLs, and hex digests are never truncated or split mid-token.

### 4.2 Priority width-refitting tables

Every multi-column roster, plan, or conformance view uses a priority-aware table (`render.Table` in Go, `Term.table` in Python):

- Columns sit two spaces apart (`  `), left-aligned by default (numeric counts/durations right-aligned).
- Each column declares `Priority` (`1` is never dropped), `Least` width, and `Cut`:
  - `Whole`: copyable identifiers, handles, paths, and commands; never shrunk or ellipsized.
  - `Wrap`: prose detail/summary column; wraps onto continuation lines within its column.
  - `Head`: short metadata; shrinks down to `Least` with a trailing `…` (`...` in ASCII) when space runs out.
- **Narrow-screen fit**: when natural widths plus gutters exceed terminal width:
  1. Shrink `Wrap` down to `Least`.
  2. Shrink `Head` columns from lowest priority (`3`, `2`, ...) toward `Least`.
  3. Drop lowest-priority columns (`Priority > 1`) into indented `label: value` lines beneath the row so zero facts disappear at `60` or `80` columns.
- **Header underlines**: tables with `>= 3` columns print muted uppercase column labels and a per-column `─` (`-`) rule on `Screen` only; `Plain` omits decorative rules so line-oriented Unix pipelines parse clean rows.

### 4.3 Quiet-by-default readings and empty sections

Status, health, and verification commands (`render.Reading` in Go, `Term.reading` in Python) surface what needs attention first:

```text
nodectl status · prod-east
────────────────────────────────────────────────────────────────────────────────
● degraded   1 check needs you · 1 unknown · 42 pass                        0.4s

  ! tls       certificate for dash.example.org expires in 5 days
              fix: nodectl --context prod-east renew-cert --service edge
  ? backup    vault-01 probe timed out
              fix: nodectl --context prod-east verify --only backup

  more: nodectl --context prod-east status --all
```

- Passing rows (`ok` / `done`) fold into the top count by default and list individually only under `--all`.
- When a capability section has zero configured items, show availability scaffolding rather than omitting the section or printing a summary paragraph that picks the user's next move:

```text
· services    none yet
    start     nodectl catalog
    guide     https://example.org/docs/deploy
```

### 4.4 DEC Mode 2026 live regions, shimmer, and bounded progress

- **Atomic redraws**: every in-place update of a live region (`live.Live`) is bracketed in `\033[?2026h` ... `\033[?2026l` (DEC private mode 2026 synchronized output) in a single buffered write to eliminate tearing. Terminals that do not implement DEC 2026 ignore the private mode cleanly.
- **Cursor restoration**: `\033[?25l` hides the cursor before the first live draw; `\033[?25h` restores it on `Close`, `Clear`, error paths, and `SIGINT`/`SIGTERM` handlers. Leaving a hidden cursor after exit is a defect.
- **Traveling character shimmer**: active labels in live redraws on color `Screen` sweep a smooth C1 raised-cosine highlight bell (`Radius: 5` cols, `Rest: 10` dwell cols) across grapheme clusters with run-length SGR coalescing.
  - `Visible(Shimmer(s, frame, m)) == s` and `Measure(Shimmer(s, frame, m)) == Measure(s)` always hold.
  - Shimmer and spinners stop immediately when `Redraw` is false, on closed rows, on `? unknown` rows, and on stale reads (`Stale == true` freezes step rows on static `·` while only the reconnect wait line spins).
- **Bounded vs unbounded progress**:
  - Draw a progress bar (`━━━━━━━━━━━━────── 42.6 MB of 64.0 MB, 14.2 MB/s, 1s left`) **only** when a positive byte or item total is known; show ETA only after `>= 2s` of settled transfer.
  - Unbounded waits show elapsed time (`18.4 MB, 3.7 MB/s  5s`), never a fabricated percentage bar.
  - Time budgets are deadlines, not progress: render `<elapsed> of <budget>` (`6s of 30s`), turning to `!` (`TokenWarn`) if elapsed exceeds budget.

### 4.5 Interactive menus and `/dev/tty` write confirmations

- **Questions are menus (`prompt.Menu` / `prompt.Selector`)**: present numbered options (`? <question>`, `  ❯ 1. <default>`) navigated by Up/Down (`j`/`k`), digits `1-9`, or `Enter`, collapsing to `✓ <label>   <answer>` once chosen. Off a TTY or under `--no-input`, print `Menu.Listed` with the exact CLI flag per option and exit `0`.
- **Deliberate write confirmation (`cli.ConfirmWrite` / `cli.ConfirmWriteTTY`)**: mutating human commands display what will change (`CoverLines`, marking irreversible rows with `!`), verify an attended TTY (`ConfirmWriteTTY` opens `/dev/tty` directly when `stdin` carries piped payload data), and require typing the target's exact name (for example `prod-east`, never `y/N`). Never add a `-y` or `--yes` bypass flag to interactive destructive verbs.

### 4.6 Copy-safe left-rail refusal cards

On `Screen`, refusals (`render.Refusal.Card` in Go, `Term.refusal_card` in Python) draw a red left vertical rail (`│`, ASCII `|`) with **zero right-hand border** and unprefixed command lines:

```text
✗ service     "auth-api" crash-looping
│             exited 1 three times in 45s after config reload
│ blocking    edge-proxy
│ changed     nothing changed on prod-east
│ fix
    nodectl --context prod-east logs auth-api -n 100
    nodectl --context prod-east restart auth-api
│ at          prod-east (192.0.2.20)
│ log         ~/.local/state/nodectl/apply-20261206.jsonl
```

Every runnable command (`fix`, `then`, `ways`) and any standalone wrapped path stands on its own 4-space-indented line (`    <command>`) with **no `│` rail and no right border**, so triple-clicking copies a clean shell line that runs as printed. Off-TTY (`Plain`), `Refusal.Lines` emits the same structure without rail characters or SGR escapes.

### 4.7 Front-door welcome and three-level help

Multi-verb CLIs avoid dumping hundreds of lines of reference prose when invoked bare (`render.RenderWelcome`, `render.RenderHelpIndex`, and `render.StyleHelpPage` in Go):

1. **Bare `<tool>` (front-door welcome, `stderr`, exit `2`)**:
   - Reads local state only (such as configured contexts on this workstation, never dialing the network), fits `<= 12` lines at `60` to `100` columns, and exits `2` on `stderr` so scripts invoking `<tool>` with missing arguments still observe a usage refusal.
   - Marks local state via `Glyphs.For(m)` (`●` in `TokenOK` with bold target names when configured, `·` in `TokenMuted` with a numbered quick-start walk when none exist yet, `?` in `TokenUnknown` when the local store cannot be read), keeps runnable commands uncut in `TokenAccent`, and ends with `Every command: <tool> help`.
2. **Three-level help on `stdout`, exit `0` (cut from one canonical usage text)**:
   - **Level 1 (`<tool> help`, `-h`, `--help`)**: scannable `<= 28`-line index opening with a banner rule, a `start here` walk, one `<tool> help <group>` row per command group listing its verbs, and pointers to `help flags`, `help all`, and `<tool> <command> --help`.
   - **Level 2 (`<tool> help <group>` and `<tool> help flags`)**: the group's titled section rule followed by each verb's head and first description sentence verbatim, or the full `global` flags and `exit codes` reference.
   - **Level 3 (`<tool> <verb> --help` and `<tool> help all`)**: one verb's complete stanza answered locally with zero socket/network I/O, or the complete unclipped reference manual (`help all`).
3. **`Screen` vs `Plain` degradation**:
   - Interactive `Screen` terminals render a bold `TokenTitle` banner with right-aligned `TokenMuted` version, `─` (`-` in `--ascii`) section rules, `TokenAccent` commands, `TokenInfo` flags, `TokenWarn` `<placeholders>`, and semantically tinted exit codes (`0` `TokenOK`, `1` `TokenBroken`, `2` `TokenWarn`, `3` `TokenUnknown`), obeying `Visible(Screen) == NO_COLOR` byte-for-byte.
   - Non-TTY pipes (`<tool> help all | less`, `<tool> help | grep ...`) and `--plain` emit unornamented `Plain` text with zero rule chrome and zero ANSI escapes (`<tool> --color help all | less -R` opts into color explicitly).

---

## 5. Screen Prose Rules and Verification Gates

### 5.1 Screen prose rules (`templates/screen.yaml` and `scripts/screenlines`)

Both `--corpus` and `--overlay` accept the two-space YAML subset in the template or UTF-8 JSON with the same fields. Use JSON for generated rules or strings that need escaping. A version 1 document has a `categories` object. Each category has an `entries` array. Give each rule a unique `id`, a `pattern` or literal `phrase`, and a `severity` of `error` or `warn`. Optional `exceptions` list regular expressions that exempt a whole line.

Every line printed to a human terminal obeys seven conciseness rules:

1. **One fact per row (`point1_two_facts`)**: no `; ` chains and no `, and` / `, but` / `, so` compound clauses; split two facts into two labeled rows.
2. **State words, not sentences (`point2_sentence`)**: prefer `daemon   running` and `not ready` over finite-verb prose (`is`, `was`, `has`, `cannot`), contractions (`isn't`, `can't`), or trailing periods on row fragments.
3. **Outcomes over internal mechanics (`point4_mechanism`)**: name the user-observable state rather than internal state-machine jargon.
4. **Standard action labels (`point5_next_act`)**: label runnable follow-ups with `fix`, `next`, `more`, `start`, or `guide` rather than prose imperatives (`run again`, `picks up here`, `Recovery:`).
5. **Marks carry status (`point6_marks`)**: never shout status in 4+ uppercase letters (`FAILED`, `WARNING`); use the sealed mark and lowercase state word (`✗ failed`, `! degraded`). Standard acronyms (`HTTP`, `HTTPS`, `JSON`, `YAML`, `SHA256`, `UUID`, `TLS`, `SSH`, `UTF8`, `ASCII`) are exempt.
6. **Zero hedges or empty reassurances (`point7_one_reading`)**: ban `may`, `might`, `probably`, `perhaps`, `should`, and filler reassurances (`no action is needed`, `changes nothing`).
7. **Zero em-dashes or internal tracking codes (`typography`)**: never emit em-dashes (`U+2014`), en-dashes (`U+2013`), section signs (`U+00A7`), or internal bug/row identifiers on a user screen.

### 5.2 Automated gates in `make check`

Every CLI repository enforces this guide mechanically in `make check`:

- **Go (`github.com/agentik-dev/cli-base/cliguard` + `clitest`)**:
  - `cliguard.StdlibOnly` (or `DirectRequires`): zero unplanned module dependencies.
  - `cliguard.GofmtClean`: every Go directory formatted.
  - `cliguard.NoRetiredGlyphs` & `cliguard.MarksRoute`: zero em-dashes, retired symbols, or inline mark/spinner/connector literals outside `term`.
  - `cliguard.HermeticEnv`: every production `os.Getenv` / `os.UserHomeDir` declared and neutralized in `TestMain`.
  - `clitest.AssertColorCarriesNoFact` (`Visible(Screen) == NO_COLOR`), `AssertPlainClean`, `AssertSyncBalanced`, and multi-width (`60, 80, 120, 160`) goldens.
- **Cross-language (`github.com/agentik-dev/agentik-commons`)**:
  - `scripts/hygiene`: zero private paths, LAN addresses, personal data, or secrets.
  - `scripts/screenlines check --corpus templates/screen.yaml <screen-dumps...>`: zero screen-prose `error` hits (or `ratchet` against baseline).
  - `tests/surface-vectors.json`: shared test vectors verifying identical mode selection, color-tier detection, column widths, reading headers, and copy-safe refusal cards across Go (`cli-base`) and Python (`agentik_term`).
