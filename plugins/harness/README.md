# agentik-harness

<img src="assets/icon.svg" alt="" width="56" align="left">

agentik-harness is the multi-host bootstrap entry point and control plane of the agentik suite. `./setup` and `agentik` manage plugins, launchers, status, doctor, config, and preferences across Antigravity, Claude Code, and Auggie.
Use it when one owner works across Antigravity Ultra, Claude Code Ultra, and Auggie. You get one bootstrap and control plane without wrapping each host in a lowest-common-denominator shell.

Bootstrap the suite from this checkout, then inspect cross-tool and Antigravity status:

```sh
./setup
agentik status
```

It needs git and the system's Python at 3.9 or newer, auto-detects installed host CLIs (`claude`, `agy`, `auggie`), and installs no external package.
Part of [agentik](https://github.com/agentik-dev): the other tools, and how to leave.

## Why it exists

One owner runs 12-hour and multi-day sittings across three Claude Code Ultra accounts, an Antigravity Ultra account, and an Auggie work seat capped at $200 a month.
The sibling plugins (`session`, `decisions`, `respeak`, `observer`, `agents`) hold their domain logic in stdlib Python, while their manifests, TypeScript banners, and `AskUserQuestion` payloads speak Claude Code's native format.
Antigravity and Auggie wire the same concerns differently. Antigravity loads root `hooks.json` files that must exit `0` with JSON verdicts and injects zero-token UI banners through `metadata.user_markdown`. It paces batch work through `run_workflow` and `schedule` and starts fresh conversations over `ConversationService`. Auggie reads `AGENTS.md` and `.augment/rules/*.md`.

`agentik-harness` is a compiler and bridge, not a wrapper around `claude` or `agy`.
You keep starting each host the native way. `agentik harness sync` translates one set of YAML preferences, project vocabulary rules, and `DECISIONS.md` entries into the exact files each host loads at startup.

## Codex and the setup hosts

Session can launch Codex through `agentik session run --harness codex`. Preview host integration with `agentik harness sync --host codex --dry-run`. Check readiness with `agentik session doctor --host codex --json`. The setup host selector below has a different scope. See the [Codex guide](https://github.com/agentik-dev/agentik/blob/main/plugins/session/CODEX.md).

### How the three setup hosts fit together

| Host | How you start a session | What runs natively | What `agentik-harness` provides |
| --- | --- | --- | --- |
| Claude Code (`claude`) | `claude` or `agentik session start` / `run` as before | `session@agentik`, `decisions@agentik`, `respeak@agentik`, `observer@agentik`, `agents@agentik` | Preserves your installed Claude setup, wires the unified single-line `statusLine` bar into `~/.claude/settings.json`, and shares `~/.config/agentik/preferences.yaml`, `.agentik/vocabulary.yaml`, and dual-rendered `CLAUDE.md` + `AGENTS.md` |
| Antigravity (`agy`) | `agentik harness session` (in-tab `RESPAWN`), `agy`, or the editor | `~/.gemini/config/plugins/agentik-agy/` (`plugin.json`, root `hooks.json`, `rules/AGENTS.md`, five skills) | Hook dispatcher (`hook`), unified single-line `statusline`, live 5h/weekly quota pacing (`band`), 350K context metering, `ask --format agy`, and non-compacting charter `respawn` |
| Auggie (`auggie`) | `auggie` directly in the repository | `AGENTS.md`, `.augment/rules/agentik.md`, `.augment/commands/agentik-*.md`, and `~/.augment/settings.json` | Compiles `<2 KB` `auggie_work` rules, wires zero-token single-line status hooks (`SessionStart`, `PromptSubmit`, `Stop`) and edit guards (`PreToolUse`), asks for the handover at `RESPAWN` (`PostToolUse`), and meters the context against a ceiling for the model's window |

Nothing requires two hosts to run in the same checkout at the same time.
Shared project files carry instructions and decisions across hosts. Check which files the target host loads and verify the next action before switching. A host conversation and its restart state belong to its launcher.

## Install

Bootstrap the Agentik suite across your installed hosts (`--host claude|agy|auggie|all`, auto-detected from `PATH` by default):

```sh
./setup --dry-run
./setup
agentik doctor
```

On an Antigravity-only or Auggie-only machine without `claude` on `PATH`, `./setup` freezes `plugin/lib/` under `~/.local/share/agentik-harness/<hash>/`, places `~/.local/bin/agentik-harness` and `~/.local/bin/agentik`, and compiles the host targets (`agentik-agy` or `.augment/rules/agentik.md`). On a machine with `claude`, `./setup` also configures the `agentik` marketplace and default Claude Code plugins (`session`, `decisions`, `agents`).

## The tool

Both top-level `agentik <verb>` (for suite control-plane verbs) and `agentik harness <verb>` run on `/usr/bin/python3` (`-I`, stdlib only). They answer the `GUIDE.md` §11 plug (`describe --json`, `describe config --json`, `doctor --json`).

| verb | what it does | writes |
| --- | --- | --- |
| `setup [PLUGIN...] [--host claude\|agy\|auggie\|all] [--dry-run] [--yes]` | bootstraps marketplace plugins, CLI launchers, `agentik` front door, and host targets across installed hosts | `~/.local/{bin,share}/`, host target files, `setup.jsonl` (nothing under `--dry-run`) |
| `update [NAME...] [--host claude\|agy\|auggie\|all] [--dry-run] [--yes]` | updates installed plugins, CLI launchers, and host targets while holding if an unattended run is live | updated plugin cache, launchers, host targets (nothing under `--dry-run`) |
| `remove [PLUGIN...] [--all] [--host claude\|agy\|auggie\|all] [--dry-run] [--yes]` | uninstalls chosen plugins or the full suite while keeping user config and state folders | removes launchers/plugins, logs to `setup.jsonl` (nothing under `--dry-run`) |
| `status [PATH...] [--check] [--all] [--json]` | joins cross-tool watchers, sessions, gate, backlog, runs, rows, and owner waits with Antigravity sessions | `suite/` describe cache only |
| `doctor [--host claude\|agy\|auggie\|all] [--all] [--json]` | checks Python floor, `agentik` door, launchers, preferences, `agentik-agy`, vocabulary, and sibling tools | nothing |
| `config [TOOL[.KEY]] [--changed] [--user-files] [--pick] [--json]` | lists, searches, and inspects active configuration settings and layer origins across tools | `suite/` describe cache only |
| `inbox [REPO...] [N...] \| inbox answer REPO N --pick L\|--say T` | aggregates open owner questions, charter waits, and backlog handoffs across checkouts | delegates `inbox answer` to `reply` |
| `issue / issues / send / scrub` | drafts, scrubs, inspects, and sends privacy-checked public issue reports from a terminal | `issues/` state folder on draft/send; `scrub` writes nothing |
| `issues [--all] [--repo OWNER/NAME]` | reads the product and historical repositories once each. Repeat `--repo` to replace the list. Use `issues show agentik-dev/agentik#1` for the product. Tool references keep their historical targets. | nothing |
| `init --kind hq DIR \| records [DIR] \| completion zsh\|bash` | initializes a fresh `hq` repository, resolves `agentik.records/1`, or prints shell tab-completion | `init` writes `DIR` (unless `--dry-run`); `records` and `completion` write nothing |
| `sync [--host agy\|claude\|auggie\|all] [--plugin-dir DIR] [--dry-run] [--check] [REPO...]` | compiles merged preferences into `agentik-agy`, `.augment/rules/agentik.md`, `.augment/commands/`, and dual-rendered `AGENTS.md`; `--check` writes nothing and exits `1` when a target would change or fails; a `REPO` whose settings cannot be read is listed as `unreadable`, the rest is synced, and the exit is `2` | target plugin/rule/command files and `AGENTS.md` (unless `--dry-run` or `--check`) |
| `band [--repo DIR] [--model M] [--host H] [--refresh] [--json]` | reads cached `agy usage --json` (180 s TTL) and session `meter.json`, selects the active `gemini` or `claude` (`3p`) quota bucket, and prints the one-line status banner | `agy-usage.json` when refreshed |
| `quota [--repo DIR] [--model M] [--host H] [--refresh] [--json]` | runs `agentik harness band` with the same flags, output and exit codes; `quota` is the standard term for `band` | as `band` |
| `tasks [ARGS...]` | runs `agentik decisions rows [ARGS...]`, every argument (`--help` included) passed through and the exit code the target's | nothing itself |
| `message [ARGS...]` | runs `agentik session line [ARGS...]`, every argument passed through and the exit code the target's | nothing itself |
| `check-queue [ARGS...]` | runs `agentik session gate [ARGS...]`, every argument passed through and the exit code the target's | nothing itself |
| `batch-merge [ARGS...]` | runs `agentik session gate train [ARGS...]`, every argument passed through and the exit code the target's | nothing itself |
| `vocabulary check [FILE...] [--repo DIR] [--vocabulary V] [--json]` | scans prose outside code fences and backticks against `.agentik/vocabulary.yaml` in zero tokens | nothing |
| `render [--repo DIR] [--check] [--agents-md]` | runs `agentik decisions render` when installed and keeps `AGENTS.md` and `.claude/edit-gates` synchronized with `CLAUDE.md` | `CLAUDE.md`, `AGENTS.md`, `.claude/edit-gates` (nothing under `--check`) |
| `ask [N...] [--repo DIR] [--format agy\|claude]` | formats open questions from `OPEN-QUESTIONS.md` into 4-question Antigravity `ask_question` batches or Claude `AskUserQuestion` JSON | nothing in standalone `agy` mode |
| `spawn [PROMPT] [-p TEXT] [-f FILE] [--title T] [--model M] [--dry-run]` | creates a new Antigravity conversation in the active project via `ConversationService/CreateConversation` | new local conversation (nothing under `--dry-run`) |
| `respawn (--charter FILE \| --ephemeral \| --handover FILE) [--mode interactive\|unattended] [--state FILE] [--archive] [--force] [--dry-run] [--json]` | starts a successor conversation via `ConversationService/CreateConversation` (a prompt that summarizes, then runs `Next act`, pausing only on an owner's decision, or the unattended `Next act` prompt), tags the predecessor `handed-over`, and links both in `meter.json`; an unreachable server keeps the handover and prints a fallback launch line | new local conversation and `sessions/<cid>/meter.json` (nothing under `--dry-run`) |
| `run-bounded [--max-bytes N] [--head N] [--tail N] [--label L] -- CMD...` | runs a noisy command, spills its merged output to a log, and prints at most 4,096 B, keeping the command's exit code | `sessions/<cid>/logs/<step>-<slug>.log` (0600) |
| `session [--host auto\|agy\|claude\|auggie] [--exec] [--auto-rotate] [--headless] [--quiet-seconds N] [--max-rotations N] [--agy BIN] [--reopen CONVERSATION] [-- HOST-ARGS]` | launches the configured host session (`--host`, `$AGENTIK_HOST`, or `defaults.host`); on `agy`, re-attaches in the same tab to `agy -r <successor_cid>` after a `RESPAWN` handover (`/exit`, `--auto-rotate`, or `--exec`), and on `claude` delegates to `agentik-session run` or `claude`; `--reopen` supervises an Auggie conversation again and asks it for its handover, or sends no text where its last reopening showed a waiting message | `launches/<launch_id>.json` |
| `statusline [--host auto\|agy\|claude\|auggie] [--no-color]` | renders the unified single-line TUI status bar across Antigravity, Claude Code, and Auggie from `stdin` JSON | `sessions/<cid>/meter.json` (`agy`) or `statusline/` (`auggie`) |
| `hook [--host auto\|agy\|auggie] <SessionStart\|PromptSubmit\|UserPromptSubmit\|PreInvocation\|PostInvocation\|PreToolUse\|PostToolUse\|Stop>` | native Antigravity and Auggie lifecycle hook handler reading JSON on `stdin` and emitting JSON on `stdout`; `UserPromptSubmit` is read as Auggie's `PromptSubmit` | `sessions/<cid>/meter.json` or `statusline/` |
| `describe --json \| describe config --json [KEY] \| describe sources --json` | emits `agentik.describe/1`, `agentik.config/1`, or `agentik.sources/1` | nothing |
| `install-cli [--prefix P] [--force]` | freezes `plugin/lib/` and writes `agentik-harness` and `agentik` under `P/bin` (default `~/.local`) | `P/share/agentik-harness/` and `P/bin/` |

Exit codes follow the suite convention:

| code | meaning |
| --- | --- |
| `0` | done; also every Antigravity `hook` call, including `{"decision": "deny"}` blocks |
| `1` | a check said no (`vocabulary check` found an `error` hit, or `render --check` found a stale block) |
| `2` | usage, an unknown verb, a missing charter, an unreadable file, or a failed `doctor` check |
| `3` | launcher invoked when its frozen tree or Python interpreter is missing |

One example per common workflow:

```sh
agentik harness sync --host agy /opt/work/my-repo    # sync agentik-agy and dual-render AGENTS.md
agentik harness sync --host auggie --dry-run .       # preview .augment/rules/agentik.md, .augment/commands/ and AGENTS.md
agentik harness band --refresh                       # refresh 5h/weekly quota and print the banner
agentik harness vocabulary check OPEN-QUESTIONS.md   # catch retired words and bare row ids in 0 tokens
agentik harness ask --format agy                     # emit Antigravity ask_question JSON batches
agentik harness render --check                       # verify CLAUDE.md and AGENTS.md are both fresh
agentik harness spawn --title "Orientation" -f brief.md
agentik harness respawn --charter history/sittings/2026-12-05-1.md
agentik harness respawn --ephemeral --mode interactive  # hand over from $XDG_STATE_HOME/.../handover.md
agentik harness run-bounded -- make check              # 4 KB summary, full log on disk
agentik harness session --model pro                    # launch configured host (defaults.host) with in-tab RESPAWN
# inside any agy CLI session, turn on the live bottom banner:
#   /statusline ~/.local/bin/agentik-harness statusline
```

The first field identifies the harness on Agentik's status line. Claude Code
shows `ak-cc`, Antigravity shows `ak-agy` and Auggie shows `ak-aug`. A Claude
model in Antigravity still shows `ak-agy`. The full model name stays visible
even on narrow displays. The prefix does not confirm supervision,
trusted hooks, readiness or permissions.

## Interactive handoffs

For `respawn --charter FILE`, compare the committed charter with the draft
before committing. Preserve each unchecked item and owner wait. For every
retained worktree include its path, branch, head, reason and next action.
On an open work refusal restore the complete original item, mark it
`- [x]` with evidence of completion or write, for example,
`- [x] original text => transferred: issue 12`. Retry with the reconciled
charter. The check covers the previous committed version even after further
draft edits. Put the authorized Next act in its own paragraph. Checklists
and their continuations stay out of the action sent to a successor. The separate ephemeral and handover files have no Git baseline.
Checklists describe state and never authorize new work.

Run `agentik session run --harness agy` or `agentik session run --harness auggie` in a terminal with
the harness and the host's hooks installed. Each command opts into automatic rotation
after a completed, idle handoff. Each starts on Session's `run.prompt`, which reads the newest
charter, where the repository has a charter folder. Your own prompt, or an option that resumes a
conversation, goes alone, and a successor gets its handover's text. The direct
`agentik harness session` command retains its own defaults. Pass native arguments after `--`. If an unfamiliar option precedes
a positional request, use `--option=value` for a value or `--switch -- PROMPT` for a switch
followed by the initial request.

To select collaboration guidance, start with
`agentik session run --harness agy --style execution -- -p "Read README.md and summarize setup."`
or choose `--style design` for an interactive discussion. The supervisor verifies
the selected version before each start. Keep the same `agentik` command and
session state available on rotation. See [Session styles](../session/RUNBOOK.md#session-styles)
for optional project focus and supported modes.

A supervised Auggie session with automatic handover on is asked for its handover at `RESPAWN`, with
the end of a tool call. A second request is off unless `context.auggie_reopen_idle` is on: if the
session then stands idle with no handover, the supervisor says so in one line, ends the client and
starts it again in the same conversation with the same request. It does that once, and only after five
minutes with no open turn or tool call, no growth of the session log and no key at the terminal. A
draft that was not sent is lost. A client that ends within 30 seconds of that signal is started again
even where a prompt came between. Where that key is off, each later prompt repeats the request.
`context.auto_handover_interactive: off` turns both requests off. If the
reopened session ends without an answer, the supervisor prints the line that starts one on that
conversation again, `agentik harness session --host auggie --reopen CONVERSATION`. A handover's successor is always a new session.

A waiting message from another session reopens an idle supervised Auggie session in the same way,
in the same conversation, with Session's text that names the message IDs. Session judges the
message under the launch's profile: `lines.wake` and `wake.auggie` must both be on, `wake.auggie`
ships off, and it does not depend on `context.auggie_reopen_idle`. The supervisor asks at most once
in 30 seconds, under the same conditions, never at `RESPAWN` and never in a linked worktree. A
message that is not shown, since the reopened client does not start or ends before its prompt, or
the old client goes on after the signal, is given back to the inbox, and the supervisor prints the
`--reopen CONVERSATION` line, which after a message sends no handover request.

With pending work, record the next step in `## Next act`. Otherwise write
`Wait for the next user request.` to keep the terminal ready. Use `agentik harness respawn --done`
to end deliberately. For a bare agy launch, copy the entire printed attach command,
including its `-i` prompt. Check for a running successor before retrying a failed transfer.

## Declarative layers and vocabulary

Preferences resolve across five layers from lowest to highest, and the layer nearest the working directory wins:

| Layer | Path | Travels with repo | Typical use |
| --- | --- | --- | --- |
| `default` | `DEFAULT_PREFERENCES` in `yaml_lite.py` | yes (code) | 350K ceiling, S3 cutoff, 80% reversible confidence, smooth pacing marks |
| `user` | `~/.config/agentik/config.yaml` / `preferences.yaml` | no | personal defaults (`defaults.host`, pacing, ceilings) across every tree and host |
| `tree` | `<tree>/.agentik/config.yaml` | no | shared rules and `command_guards` across a multi-repo organisation folder |
| `repo` | `<repo>/.agentik/config.yaml` | yes | repository-committed overrides and device guards |
| `local` | `<repo>/.agentik/config.local.yaml` | no (gitignored) | temporary per-checkout overrides |

Project vocabulary lives in `<tree_or_repo>/.agentik/vocabulary.yaml` and runs deterministically in Python with zero model tokens. Set `AGENTIK_NO_AUTO_VOCAB=1` or `RESPEAK_NO_AUTO_VOCAB=1` to disable auto-discovery.
It enforces preferred domain terms, retires coined metaphors with regex `exceptions` and path `scopes`, and forbids em-dashes when `no_em_dash: true`. It also refuses bare internal row codes (such as `p8c` or `nm13`) in owner-facing questions unless wrapped in backticks (`k8s`, `p2p`, and `c2c` are excluded):

```yaml
version: 1
domain: "appliance platform, stages, API gateway, and mTLS seats"
rules:
  no_bare_row_codes_to_owner: true
  no_em_dash: true
preferred:
  - term: "API gateway"
    instead_of: ["hub", "the hub"]
    severity: error
    exceptions: ["GitHub", "Docker Hub"]
retired:
  - phrase: "window"
    severity: error
    exceptions: ["usage window", "context window", "stop window"]
    fix: "retired metaphor; name the concrete state, lease, or stage"
  - phrase: "source"
    severity: error
    scopes: ["*chores*/*.md", "OPEN-QUESTIONS.md"]
    exceptions: ["open source", "source code", "--source"]
    fix: "use 'backend' behind the API gateway, or 'reader' in chores"
```

## Pacing bands and context ceiling

`agentik harness band` caches `agy usage --json` under `~/.local/state/agentik-harness/agy-usage.json` for 180 seconds so `PreInvocation` reads in under 2 ms.
It evaluates both `gemini-5h`/`gemini-weekly` and `3p-5h`/`3p-weekly` (`claude`) buckets. Routing by the active session model and comparing weekly usage against linear 7-day elapsed time from `reset_time`, it classifies each turn into one of four smooth bands:

| Band | Trigger | Max builders | Model routing (`agy`) | Unattended behaviour |
| --- | --- | --- | --- | --- |
| `steady` | 5h < 65% and weekly within +8% of linear pace | 1 (2 on disjoint sessionless repos) | `pro` design/review, `flash` builds | normal S1-S3 `HANDOFF.md` execution |
| `paced` | 5h 65-82% or weekly +8% to +15% ahead of pace | 1 serial | `pro` design/review, `flash_lite` builds | 90 s cooldown between completed packets |
| `conserve` | 5h 82-92% or weekly >= 85% | 1 serial | `flash` design/review, `flash_lite` builds | pauses new frontier forks; pivots to routine implementation and `NICE_TO_HAVE.md` items |
| `reserve` | 5h >= 92% or weekly >= 95% | 0 | none spawned | finishes atomic commit, updates charter, arms Antigravity `schedule` until `reset_time + 60s` at zero token cost |

On 1M Antigravity context windows, `agentik-harness` enforces a `350,000`-token ceiling rather than waiting for engine compaction:

- **`OK` (< 280K tokens / 80%):** `SessionStart` and `PreInvocation` emit the inline UI banner via `metadata.user_markdown` (`**Agentik** · band \`steady\` (5h 10% · wk 3%, reset 3h01m) · ctx \`42k/350k\` (12%) · gate \`0 open\` · decisions \`0 open\``) with an empty model `systemMessage`, costing zero prompt tokens.
- **`CHECKPOINT` (280K tokens / 80%):** injects a concise model notice to finish the current packet and update `Done-ness`, `Handover`, and `Next act` in the sitting charter.
- **`RESPAWN` (315K tokens / 90%):** when a non-swarm turn ends idle, `Stop` returns `continue` once (latched in `meter.json`) so the agent updates the sitting charter, or writes `$XDG_STATE_HOME/agentik-harness/sessions/<cid>/handover.md` when there is none, and runs `agentik harness respawn`; interactive successors print a readiness summary, then run `Next act`, pausing only where the handover names an owner's decision that blocks it; unattended ones run `Next act`, and the statusline shows `HANDED -> agy -r <successor>`.
- **`/swarm` coordinators:** past 245K tokens a new wave is refused and the coordinator hands over at the wave boundary; while workers are live, `Stop` waits up to a 450K drain cap. Worker conversations never hand over on their own.

## What sync writes for Antigravity and Auggie

`agentik harness sync --host agy` populates `~/.gemini/config/plugins/agentik-agy/`:

- `plugin.json` and `assets/logo.svg`: native Antigravity plugin manifest validated by `agy plugin validate --strict`.
- `hooks.json` (placed at the plugin root, as Antigravity requires for native plugins): wires `SessionStart`, `PreInvocation`, `PreToolUse`, `PostToolUse` (`swarm` roster), and `Stop` to `~/.local/bin/agentik-harness hook <Event>`. Because non-zero hook exits fail open in Antigravity, `PreToolUse` always exits `0` and emits `{"decision": "deny", "reason": "..."}`. It blocks direct edits to `.claude/edit-gates` files (`DECISIONS.md`, `CLAUDE.md`, `AGENTS.md`), `ask_question` calls that violate `.agentik/vocabulary.yaml` or contain em-dashes, and `run_command` lines matching `command_guards`.
- `rules/AGENTS.md`: the concise operating contract compiled from your active `preferences.yaml` numbers.
- `skills/{cli-ux,decisions,respeak,session,unattended}/SKILL.md` and `skills/unattended/scripts/orchestrate.py`: progressive-disclosure runbooks plus a `run_workflow` script that checks `agentik-harness band --json --refresh` before each packet.

For repositories with a `DECISIONS.md`, `sync` also writes `AGENTS.md` beside `CLAUDE.md`, keeping the generated block synchronized and listed in `.claude/edit-gates`. Under `--host auggie`, it writes `.augment/rules/agentik.md` and the `.augment/commands/agentik-*.md` slash commands. The harness owns these files: `sync` rewrites an edited copy. `sync` registers Auggie's hooks in `~/.augment/settings.json`, the prompt's under `PromptSubmit`, and takes out its own entry under `UserPromptSubmit`, which Auggie never runs. Entries of others stay as they are.

Auggie's hook payload holds no token count. The `ctx` field takes it from the newest valid `message.usage.totalTokens` of the conversation's log in `~/.augment/sessions-v2/`. With no reading, the field names the reason, such as `missing session log` or `more than one session log`. The ceiling follows the log's `message.detailedContextUsage.maxContextTokens`: 180,000 tokens below a window of one million, 400,000 from there on, and never above nine tenths of the window. `context.auggie_ceiling_tokens` overrides it. Where the log states no window, the model's name gives it, and 140,000 holds for an unknown model.

## Tests

Stdlib `unittest`, run under both Python 3.12 and macOS `/usr/bin/python3` (3.9 floor) with a cleared environment and temp `HOME`, `XDG_CONFIG_HOME`, and `XDG_STATE_HOME`:

| Class in [tests/](https://github.com/agentik-dev/agentik/tree/main/plugins/harness/tests) | What it pins |
| --- | --- |
| `YamlAndLayersTest` | nested maps, lists, multiline `>-` blocks, and five-layer preference precedence |
| `BandAndMeterTest` | `steady`, `paced`, `conserve`, and `reserve` transitions, `claude` (`3p-*`) vs `gemini` model bucket routing, live nested `buckets[]` schema, sleep math, and `OK` / `CHECKPOINT` / `RESPAWN` marks |
| `VocabularyScannerTest` | retired metaphors, preferred replacements, path-scoped globs, backticked row ids, `k8s`/`p2p`/`c2c` exemptions, `AGENTIK_NO_AUTO_VOCAB=1` / `RESPEAK_NO_AUTO_VOCAB=1`, and em-dash refusals |
| `HooksContractTest` | zero-token `user_markdown` banner in `steady`, exit-0 JSON `deny` on `edit-gates`, `ask_question` vocabulary refusals, `command_guards`, and `Stop` loop prevention |
| `SyncDualRenderAndPlugTest` | `sync --host all`, dual `AGENTS.md` block sync, standalone `ask --format agy`, `respawn --dry-run`, and `agentik.{describe,config,doctor}/1` schemas |
| `HostDetectionAndSetupTest` | `./setup --dry-run` and `--yes` on Antigravity-only, Auggie-only, and Claude Code hosts without requiring `claude` on `PATH` |
| `StatusConfigDoctorInboxAndVerbsTest` | unified cross-tool + Antigravity `status`, `config`, `inbox`, `init`, `records`, `scrub`, `completion`, and top-level `agentik` dispatch |
| `RespawnHandoverTest` | `--charter`, `--ephemeral`, and `--handover` sources, `--mode` resolution, mocked `ConversationService`, unreachable-server fallback, safe ids, locked meter writes, and the `HANDED` statusline |
| `StopHandoverTest`, `SwarmWaveGuardTest`, `StaleWakeupTest`, `SwarmWorkerTest`, `ThinGuardsTest` | every `Stop` predicate, the at-most-once latch, roster tracking, 245K and 450K guards, stale-wakeup termination, worker exemption, and opt-in guards |
| `RunBoundedTest` | spill fidelity, the byte cap, and exit-code preservation |
| `SessionLoopTest` | host resolution (`defaults.host`, `$AGENTIK_HOST`, `--host`), `claude`/`auggie` dispatch, `agy` launch binding, `--exec` reattach, `termios` restore on `SIGTERM`, auto-rotate, and the 24 h cap |

`make check` runs under `scripts/bounded`, in order: `test` (3.12 and 3.9 floor), `lint` (`compileall` and `scripts/readme-top`), `doclint` (`scripts/doclint` and `scripts/recordlint`), `hygiene` (`vendored.sha256`, `doclint` sha256, and `scripts/hygiene`), `plugin-version-check`, `descriptions`, `decisions` (`render --check` on both `CLAUDE.md` and `AGENTS.md`), `rendered.sha256` freshness, and the tracked em-dash check.

`make acceptance`, which `make check` runs after `test`, runs the feature files under `features/` through `scripts/gherkin-run` on Python 3.12 and the 3.9 floor and writes a Cucumber JSON report to `dist/acceptance-cucumber.json`; `make trace` runs it, then `agentik spec trace --results` on that report, and fails where a statement reads `contradicted`.

## Conventions shared with the sibling plugins

This tool is built to the same conventions as its siblings, the agentik guide (`GUIDE.md` in agentik-commons).
`scripts/agentik` (the front door), `scripts/hygiene` (the name and path lint), `scripts/recordlint`, `scripts/readme-top`, `scripts/bounded`, `scripts/plugin-version-check`, and `scripts/plugin-description-bytes` are vendored from agentik-commons, with their sha256 pinned in `scripts/vendored.sha256` and verified by `make check`. `scripts/doclint` (charters, packets, links) is byte-identical across siblings and pinned by hash in the [Makefile](https://github.com/agentik-dev/agentik/blob/main/plugins/harness/Makefile).
`scripts/hygiene` keeps only generic patterns. The private ones (a person, a private repo, a host, a domain) live outside it, in `$AGENTIK_HYGIENE_PRIVATE` or `~/.config/agentik/hygiene-private.tsv`, `group<TAB>regex` rows.
Without it the scan warns once and runs the generic groups; `--require-private` exits 2.
Each README is rendered from its source, and the sidecar `design/readme/rendered.sha256` holds the two hashes `make check` reads.

| id | range | role |
| --- | --- | --- |
| `decisions@agentik` | `>=0.23.0,<1.0.0` | optional CLI that `render` and `ask --format claude` delegate to when on `PATH` |
| `respeak@agentik` | `>=0.15.0,<1.0.0` | renders this README via `make readme` (`RESPEAK_RUNNER=agy` or `claude`) |
| `observer@agentik` | `>=0.5.0,<1.0.0` | optional CLI whose live Claude Code session table `status` joins |

## Status

Status: version `0.5.75`, rendered `2026-12-26`, `1145` unittest cases.

| Surface | State |
| --- | --- |
| Multi-host `./setup`, `update`, `remove`, `status`, `doctor`, `config`, `inbox` | Working |
| Multi-host `sync` (`agy`, `auggie`, `claude`) and dual `AGENTS.md` render | Working |
| Smooth 5h + weekly pacing (`band`) and 350K context meter | Working |
| Zero-token project vocabulary check (`vocabulary`) | Working |
| Native Antigravity lifecycle hooks (`hook`) and `ConversationService` `respawn` | Working |
| At-most-once `Stop` handover, `/swarm` wave guard, and `run-bounded` | Working |
| Same-pane terminal supervisor (`session`) | Working |
| Suite plug (`describe`, `describe config`, `doctor`, `install-cli`) | Working |

The decisions in force are in [DECISIONS.md](https://github.com/agentik-dev/agentik/blob/main/plugins/harness/DECISIONS.md), rendered into [CLAUDE.md](https://github.com/agentik-dev/agentik/blob/main/plugins/harness/CLAUDE.md) and [AGENTS.md](https://github.com/agentik-dev/agentik/blob/main/plugins/harness/AGENTS.md).

## Layout

```text
.claude/edit-gates             guarded files (DECISIONS.md, CLAUDE.md, AGENTS.md)
.claude/respeak/config.yaml    this repo's respeak style check configuration
.hygiene-allow                 per-path allowlist for scripts/hygiene
AGENTS.md                      dual-rendered agent contract for Antigravity and Auggie
CLAUDE.md                      rendered agent contract for Claude Code
DECISIONS.md                   the decisions in force for this repo
HANDOFF.md                     the build order, held by scripts/recordlint
Makefile                       make check, make readme, make doctor, make install
NICE_TO_HAVE.md                deferred S4 items, held by scripts/recordlint
OPEN-QUESTIONS.md              open owner questions and reversible log
assets/icon.svg                64-box monoline currentColor icon
design/readme/                 source.md, contract.txt, and rendered.sha256
history/sittings/              one charter per working session
plugin/.claude-plugin/         plugin manifest (version pin)
plugin/bin/                    vendored plugin-launcher and agentik front door
plugin/lib/agentik_harness/    stdlib Python 3.9 multi-host driver package
plugin/lib/agentik_suite/      stdlib Python 3.9 suite control-plane package
plugin/skills/                 Claude skill wrappers (harness, cli-ux)
scripts/                       vendored commons linters and readme-render.sh
setup                          front-door POSIX sh bootstrap across installed hosts
tests/                         hermetic stdlib unittest suites (3.12 and 3.9 floor)
```

`make readme` renders this README from `design/readme/source.md` in technical mode; `make check` refuses a README whose hashes drift from `design/readme/rendered.sha256`.

## License

[MIT](/LICENSE); LICENSE names the copyright holder.
