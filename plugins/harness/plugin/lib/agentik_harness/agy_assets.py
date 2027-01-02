"""Templates compiled by `agentik harness sync` for Antigravity (`agentik-agy`) and Auggie."""

import json

from . import VERSION, drivers
from .auggie_meter import FALLBACK, STANDARD, WIDE

__all__ = [
    "auggie_rules_markdown",
    "render_agy_plugin_files",
]

LOGO_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64" role="img" aria-label="agentik-agy">
<title>agentik-agy</title>
<g fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round">
<circle cx="32" cy="16" r="6" fill="#fff"/>
<circle cx="16" cy="46" r="6" fill="#fff"/>
<circle cx="48" cy="46" r="6" fill="#fff"/>
<path d="M32 22 V32 M32 32 L19 41 M32 32 L45 41"/>
</g>
</svg>
"""


# The three skills the auggie command files share with the agy plugin (row hw1 n10: read
# without rendering the whole plugin set).

_DECISIONS_SKILL = """---
name: decisions
description: Consult DECISIONS.md, draft owner questions in project vocabulary, present Antigravity ask_question batches, record answers, and dual-render CLAUDE.md and AGENTS.md.
---

# Agentik Decisions (Antigravity)

1. **Read before changing a decided area.** Run `agentik decisions show <N>` or `agentik decisions show --area <name>` before modifying architecture, workflows, or guarded files. Never edit `DECISIONS.md`, `CLAUDE.md`, or `AGENTS.md` directly.
2. **Drafting an owner question.** When an architectural or irreversible choice arises, draft it with `agentik decisions new --title T --stands S --choice C --option "Label: Effect" ... --recommend R`. Ensure every line passes `agentik harness vocabulary check OPEN-QUESTIONS.md` with zero bare row codes and zero em-dashes.
3. **Asking interactively in Antigravity.** Run `agentik harness ask --format agy` to produce `ask_question` batches (up to 4 questions per call, `(Recommended)` prefix on the first option). Pass each batch directly to Antigravity's `ask_question` tool.
4. **Recording answers and dual rendering.** Record each owner answer via `agentik decisions answer <N> (--pick L | --other T) --source "owner sitting" ...`, then run `agentik harness render --agents-md` so both `CLAUDE.md` and `AGENTS.md` stay synchronized.
"""

_SESSION_SKILL = """---
name: session
description: Manage Agentik session handoffs, status bar context metering under the 350K ceiling, and in-tab RESPAWN reattachment via agentik harness session.
---

# Agentik Session & Context Management

1. **Launch in-tab with `agentik harness session`.** Start interactive sessions via `agentik harness session [flags]` (configured through `defaults.host` in `~/.config/agentik/config.yaml` or `.agentik/config.yaml`, `$AGENTIK_HOST`, or `--host agy|claude|auggie`) so the status bar tracks context and quota in real time. Use `--profile <name>` (on Claude Code, passes `--profile <name>` to `agentik-session run`), `-m`/`--model <model>`, `-i`/`--prompt <prompt>`, and `--park` (for `orchestrator-opus` / `orchestrator`, summarizes the current branch and `HANDOFF.md` and waits at the prompt instead of auto-executing `Next act`):
   ```sh
   agentik session run --host agy
   agentik session run --host auggie
   agentik harness session
   agentik harness session --host claude --profile orchestrator-opus --park
   agentik harness session --host agy --model pro
   ```
   On Antigravity, any `315K` `RESPAWN` handoff re-attaches automatically to `agy -r <successor_cid>` in the same terminal tab when you type `/exit` (or `Ctrl+D` twice; `--auto-rotate` switches after 30 s idle, and `--exec` replaces the wrapper process via `execvp`). On Claude Code, `agentik harness session` delegates to `agentik-session run` or `claude`. In an unwrapped `agy` tab, copy the full attach line including `-i` and its prompt when present.
2. **Non-interactive tasks and live monitoring.** Run one-shot tasks across subscription, API, or local lanes with `agentik harness exec`, and monitor all active sessions and quota windows with `agentik observer`:
   ```sh
   agentik harness exec --host claude --model opus -- "<prompt>"
   agentik observer watch
   agentik observer inspect
   ```
3. **One Designer/Coordinator per project tree.** Keep one top-level Designer/Planner or Coordinator session per project tree (for example, one Coordinator for `agentik` and another for a separate project tree), delegating parallel implementation tasks to child `/swarm` workers or a `run_workflow` pipeline rather than opening competing uncoordinated peer build tabs in the same tree.
4. **Keep Coordinator turns thin (`< 3K` tokens).** Delegate large file reads, multi-file diffs, and test queue runs (`agentik harness run-bounded -- make check`) to workers or subagents, read `/swarm` boards strictly via `since=<last_seen_seq>`, and cap worker hand-backs under `250` words so Coordinator turns stay below `3,000` tokens.
5. **Maintain a concise session handoff.** Open structured sessions with `history/sittings/<YYYY-MM-DD>-<n>.md` (< 4,096 B) covering `Done-ness`, `Handover`, `Waits on the owner`, and `Next act`, and check `agentik harness band` against the active spec and task list (`HANDOFF.md`).
6. **Rotate cleanly without compaction.** At `CHECKPOINT` (280K tokens), finish the active task cleanly and refresh the session handoff. At `RESPAWN` (315K tokens), the `Stop` hook runs one latched handoff turn: cancel open `schedule` timers, commit any tracked handoff file by explicit path, and run:
   ```sh
   agentik harness respawn --charter history/sittings/<YYYY-MM-DD>-<n>.md --mode interactive
   ```
   When no tracked handoff file exists, write `$XDG_STATE_HOME/agentik-harness/sessions/<cid>/handover.md` (`## Goal`, `## Completed`, `## Working tree and branches`, `## Next act`, under 4,096 B) and run `agentik harness respawn --ephemeral` (`--mode unattended` for autonomous loops). When interactive work is finished, put `Wait for the next user request.` in `Next act`. End the session with `--done` only for an intentional finish. A successor started from a handover reads it and executes its `Next act` without waiting for confirmation, pausing only where the handover names an owner's decision that blocks the act.
"""

_CLI_UX_SKILL = """---
name: cli-ux
description: Design, scaffold, and verify modern CLI surfaces in Go (cli-base), Python (agentik_term), and POSIX sh under the Cross-Project CLI Style Guide.
---

# Cross-Project CLI Style Guide (`cli-ux`)

Use this skill whenever building or modifying any CLI verb, flag, prompt, table, live progress region, or refusal message (`docs/CLI-STYLE-GUIDE.md` in `agentik-commons`):

1. **Shared runtimes and scaffolding.**
   - Go (`1.27+`, stdlib only): use `github.com/agentik-dev/cli-base` (`term`, `render`, `live`, `prompt`, `cli`, `buildinfo`, `cliguard`, `clitest`). Scaffold new CLIs with `go run github.com/agentik-dev/cli-base/cmd/cli-new@latest init <name> --module <mod> --env-prefix <PFX>` and preview scenes with `clidemo --static --width=80`.
   - Python (`3.9+`, stdlib only): use `from agentik_term import term` (`choose_mode`, `reading`, `empty_section`, `refusal_card`, `table`, `json`).
   - POSIX `sh` (`< 120` lines): thin escape-free front doors only (`bin/agentik`).
2. **Truth, streams, and exit codes (`0 / 1 / 2 / 3`).**
   - `unknown` is never a pass: render `?` in distinct violet `TokenUnknown`, never spin or shimmer `unknown` rows, and exit `3` (`Fail` `1` outranks `Unknown` `3`; `2` is usage/tool refusal).
   - `--json` emits clean UTF-8 JSON on `stdout` and never changes the exit code. Answer `--help` and `version` with zero network/socket I/O. Resolve knobs as `flag > $ENV > default`.
3. **Palette, degraded matrix, and motion.**
   - Route every glyph through `Glyphs.For(m)` / `glyphs_for(m)` (6 sealed marks `✓/+`, `✗/x`, `!/!`, `?/?`, `·/.`, `→/>`, lights `●/○`, cursor `❯/>`, 10-frame Braille spinner, `━/─` bars, and `─`, `│`, `├─`, `└─` chrome). Zero emoji and zero `U+2014` em-dashes.
   - Degrade `ColorTrue` -> `Color256` -> `Color16` -> `ColorNone` (`Visible(Screen) == NO_COLOR` byte-for-byte). Stop redraws/spinners/shimmer on pipes, `--plain`, `TERM=dumb`, `CI`, and `--accessible` / `*_ACCESSIBLE` / `CLI_ACCESSIBLE`.
   - Keep standard verbs scrollback-only (never `\\033[?1049h`), bracket live redraws in DEC Mode 2026 (`\\033[?2026h`..`\\033[?2026l`), restore `\\033[?25h` on signals, and draw bars strictly on bounded totals.
4. **Copy-safety, confirmations, and gates.**
   - Render `Screen` refusals with a red left `│` rail, zero right border, and standalone unprefixed `    <cmd>` lines so triple-click copies cleanly. Gate destructive writes behind `/dev/tty` target-name confirmation (`ConfirmWriteTTY`, no `-y` bypass).
   - Verify `cliguard` + `clitest` (Go), `scripts/screenlines check`, and `scripts/hygiene` pass before committing.
"""


def render_agy_plugin_files(prefs, launcher_cmd="~/.local/bin/agentik-harness"):
    """Return `{rel_path: content}` for `~/.gemini/config/plugins/agentik-agy/`."""
    ctx = prefs.get("context") or {}
    align = prefs.get("alignment") or {}
    pacing = prefs.get("pacing") or {}
    models = (prefs.get("models") or {}).get("agy") or {}

    ceiling = int(ctx.get("ceiling_tokens", 350000))
    cp_tokens = int(round(ceiling * float(ctx.get("checkpoint_pct", 0.80))))
    rs_tokens = int(round(ceiling * float(ctx.get("respawn_pct", 0.90))))
    conf_pct = int(round(float(align.get("autonomous_reversible_confidence", 0.80)) * 100))
    cutoff = str(align.get("cutoff_severity", "S3"))
    wave_tokens = int(round(ceiling * float(ctx.get("swarm_wave_cutoff_pct", 0.70))))
    drain_tokens = int(ctx.get("swarm_drain_ceiling_tokens", 450000))
    pre_tool_matcher = "write_file|edit_file|replace_file_content|multi_replace_file_content|ask_question|run_command|swarm"
    if ctx.get("thin_orchestrator_guards"):
        pre_tool_matcher += "|read_file"

    manifest = {
        "name": "agentik-agy",
        "version": VERSION,
        "description": "Agentik multi-day unattended pacing, narrative vocabulary, and decision workflows for Antigravity.",
        "logo": "assets/logo.svg",
        "author": {"name": "Agentik"},
        "homepage": "https://github.com/agentik-dev",
        "repository": "https://github.com/agentik-dev/agentik-harness",
    }

    hooks_doc = {
        "agentik-harness": {
            "enabled": True,
            "SessionStart": [
                {
                    "type": "command",
                    "command": "%s hook SessionStart" % launcher_cmd,
                    "timeout": 10,
                }
            ],
            "PreInvocation": [
                {
                    "type": "command",
                    "command": "%s hook PreInvocation" % launcher_cmd,
                    "timeout": 8,
                }
            ],
            "PreToolUse": [
                {
                    "matcher": pre_tool_matcher,
                    "hooks": [
                        {
                            "type": "command",
                            "command": "%s hook PreToolUse" % launcher_cmd,
                            "timeout": drivers.PRE_TOOL_TIMEOUT_SEC,
                        }
                    ],
                }
            ],
            "PostToolUse": [
                {
                    "matcher": "swarm",
                    "hooks": [
                        {
                            "type": "command",
                            "command": "%s hook PostToolUse" % launcher_cmd,
                            "timeout": 8,
                        }
                    ],
                }
            ],
            "Stop": [
                {
                    "type": "command",
                    "command": "%s hook Stop" % launcher_cmd,
                    "timeout": 8,
                }
            ],
        }
    }

    rules_md = """# Agentik Operating Contract (Antigravity)

- **One Designer/Coordinator per project tree.** Run one top-level Designer/Planner or Coordinator session per project tree (for example, one Coordinator for `agentik` and another for a separate project tree), owning child `/swarm` workers or a Python `run_workflow` pipeline rather than opening competing uncoordinated peer build tabs inside the same project tree on the same 5h quota bucket. Run at most %d active builder subagent by default (up to %d only across disjoint repos with no live session), and verify each task on the test queue (`make check`) before starting the next dependent step.
- **Thin-Coordinator discipline (`< 3K` tokens per turn).** Keep Coordinator turns under `3,000` tokens: delegate large file reads, multi-file diffs, and test runs (`agentik harness run-bounded -- <cmd>`, 4 KB summary with full log on disk) to workers or subagents, read `/swarm` boards strictly via `since=<last_seen_seq>`, and cap worker hand-backs under `250` words.
- **Narrative and owner questions.** Write in concise technical prose: conclusion first, active voice, clickable `file://` links, and zero em-dashes. Pose owner questions in project vocabulary, never AI shorthand or bare internal row identifiers; wrap any code or task identifier in backticks after stating its plain meaning.
- **Decisions, specs, and scope cutoff.** Treat `DECISIONS.md` (rendered into `CLAUDE.md` and `AGENTS.md`) and approved specs as binding, with `%s` as the build cutoff: execute S1 to %s tasks on the active build order (`HANDOFF.md`), and file S4 discoveries in `NICE_TO_HAVE.md` rather than churning on them mid-session.
- **Autonomous reversible choices.** During unattended sessions, resolve reversible implementation choices autonomously at >= %d%% confidence and log them under `## Decided without asking` or the session handoff; park irreversible or architectural forks in `OPEN-QUESTIONS.md` via `agentik decisions new` and move to the next unblocked task.
- **Context ceiling and in-tab `RESPAWN`.** Start interactive sessions via `agentik harness session` (configured with `defaults.host` in `~/.config/agentik/config.yaml` or `--host agy|claude`) so the status bar tracks context under the `%s`-token ceiling and `RESPAWN` handoffs re-attach automatically in the same terminal tab on `/exit`. Prepare the handoff at `%s` tokens (`CHECKPOINT`). At `%s` tokens (`RESPAWN`) the `Stop` hook runs one handoff turn: update the session handoff (`history/sittings/<date>-<n>.md`) and run `agentik harness respawn --charter <charter.md>`, or with no tracked handoff write the out-of-tree handoff under `$XDG_STATE_HOME` and run `agentik harness respawn --ephemeral`; never compact. When interactive work is finished, put `Wait for the next user request.` in `Next act`. End the session with `--done` only for an intentional finish. A successor started from a handover reads it and executes its `Next act` without waiting for confirmation, pausing only where the handover names an owner's decision that blocks the act.
- **`/swarm` waves.** Never rotate while workers are live (drain cap `%s` tokens); past `%s` tokens finish, land, and kill the active wave, then hand off to a fresh Coordinator before starting the next wave.
- **Smooth usage-window pacing.** Follow `agentik harness band` and the status bar: in `paced` (%d%%+ 5h), run 1 serial builder on `%s` with a %ds pause between tasks; in `conserve` (%d%%+ 5h or %d%%+ weekly), pivot to routine well-scoped tasks and `NICE_TO_HAVE.md` items; in `reserve` (%d%%+ 5h or %d%%+ weekly), commit clean state, update the session handoff, and arm `schedule` until `reset_time + %ds`; in `unknown` (no usage figure read), launch no parallel builders, take routine work only, and run `agentik harness band --refresh` before the next task.
- **CLI surfaces and terminal UX.** When designing, scaffolding, or modifying any CLI command, flag, prompt, table, progress region, or refusal message, load the `cli-ux` skill and conform to the Cross-Project CLI Style Guide (`github.com/agentik-dev/cli-base` for Go, `agentik_term` for Python, `unknown` never exiting `0`, `Visible(Screen) == NO_COLOR`, and unprefixed copy-safe `fix` commands).
""" % (
        int(align.get("max_parallel_workers", 1)),
        int(align.get("max_parallel_disjoint_repos", 2)),
        cutoff,
        cutoff,
        conf_pct,
        "{:,}".format(ceiling),
        "{:,}".format(cp_tokens),
        "{:,}".format(rs_tokens),
        "{:,}".format(drain_tokens),
        "{:,}".format(wave_tokens),
        int(round(float(pacing.get("steady_max_5h", 0.65)) * 100)),
        models.get("workhorse_fast", "flash_lite"),
        int(pacing.get("paced_cooldown_seconds", 90)),
        int(round(float(pacing.get("paced_max_5h", 0.82)) * 100)),
        int(round(float(pacing.get("conserve_max_7d", 0.85)) * 100)),
        int(round(float(pacing.get("reserve_5h", 0.92)) * 100)),
        int(round(float(pacing.get("reserve_7d", 0.95)) * 100)),
        int(pacing.get("reset_buffer_seconds", 60)),
    )

    decisions_skill = _DECISIONS_SKILL

    respeak_skill = """---
name: respeak
description: Enforce the owner's narrative register and project vocabulary (.agentik/vocabulary.yaml) across reports, READMEs, charters, and owner questions.
---

# Agentik Respeak & Project Vocabulary

1. **Register.** Lead with the outcome, evidence (`file://` path and command exit), and any remaining decision. Avoid AI filler, promotional adjectives, and em-dashes.
2. **Project vocabulary.** Before presenting a report, charter, or `OPEN-QUESTIONS.md` batch in a repository with `.agentik/vocabulary.yaml`, run:
   ```sh
   agentik harness vocabulary check <file>...
   ```
   Fix every `error` hit before presenting text to the owner.
3. **Headless narrative renders.** When rendering a README or report through `respeak-render.sh` under Antigravity, set `RESPEAK_RUNNER=agy`.
"""

    session_skill = _SESSION_SKILL

    unattended_skill = """---
name: unattended
description: Coordinate one project-level Planner or Coordinator per tree with <3K-token turns, /swarm or run_workflow tasks, 5h/weekly pacing, and reserve sleep.
---

# Agentik Unattended Orchestration

Use this skill when running a multi-hour or multi-day unattended session:

1. **One Coordinator per project tree.** Run one top-level Designer/Planner or Coordinator session per project tree (for example, one Coordinator for `agentik` and another for a separate project tree). Drive parallel or staged tasks through child `/swarm` workers or `skills/unattended/scripts/orchestrate.py` via `run_workflow` rather than opening competing uncoordinated peer build tabs inside the same project tree burning the same 5h quota bucket.
2. **Thin-Coordinator loop (`< 3K` tokens per turn).** Keep every Coordinator turn under `3,000` tokens: delegate large file reads, multi-file diffs, and test queue runs (`agentik harness run-bounded -- <cmd>`) to workers or subagents, poll `/swarm` boards strictly via `since=<last_seen_seq>`, and require worker hand-backs under `250` words.
3. **Preflight and task selection.** Run `agentik harness band --refresh` and inspect the status bar, active spec, `HANDOFF.md`, `OPEN-QUESTIONS.md`, and `NICE_TO_HAVE.md` before dispatching tasks (`model=band.build_model`: `flash` in `steady`, `flash_lite` in `paced`, `conserve` or `unknown`).
4. **Pacing transitions:**
   - `steady`: execute S1-S3 `HANDOFF.md` tasks (`pro` spec/review, `flash` builds) and verify each task on the test queue before landing.
   - `paced`: run 1 serial worker on `flash_lite` with a 90 s cooldown between completed tasks.
   - `conserve`: pause new frontier spec forks; pivot to routine well-scoped tasks and `NICE_TO_HAVE.md` items.
   - `reserve`: launch zero subagents; commit clean state by explicit path, update the session handoff, call `schedule(DurationSeconds=<sleep_seconds>, Prompt="Quota window reset: run agentik harness band --refresh and resume Next act")`, and end your turn so zero tokens are spent until reset.
   - `unknown`: no usage figure was read; launch zero subagents, take routine work only, and run `agentik harness band --refresh` until it reads a figure. The workflow script halts before its next packet.
"""

    cli_ux_skill = _CLI_UX_SKILL

    orchestrate_py = '''"""Antigravity `run_workflow` helper for paced serial Agentik packet execution.

Invoke via `run_workflow(ScriptPath=..., Args={"packets": [...], "repo": "..."})`.
Each packet must be an object with a nonblank string brief. An invalid packet
leaves the entire list pending before any usage read or agent call.
Queries `agentik-harness band --json --refresh` before each packet so the loop
automatically steps down models in `paced`/`conserve`, halts cleanly before
quota exhaustion in `reserve`, and halts before a packet where usage is unread
(`unknown`: `band` failed, timed out, printed no JSON object, or read no figure).
"""

import json
import subprocess
import time


BANDS = ("steady", "paced", "conserve", "reserve")


def read_band(repo):
    """The band's object, or None where usage is unread: `band` could not start, exited
    non-zero, timed out, printed no JSON object (or bytes that are not UTF-8), or named no
    known band (`unknown` among them)."""
    try:
        proc = subprocess.run(
            ["agentik-harness", "band", "--json", "--refresh", "--repo", repo],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, ValueError, subprocess.SubprocessError):  # ValueError: output not UTF-8
        return None
    if proc.returncode != 0:
        return None
    try:
        snap = json.loads(proc.stdout)
    except (ValueError, RecursionError):
        return None
    b = snap.get("band") if isinstance(snap, dict) else None
    return b if isinstance(b, dict) and b.get("band") in BANDS else None


packets = args.get("packets", [])
if not isinstance(packets, list):
    return json.dumps({"completed": [], "halted": {"reason": "invalid_packets", "remaining_packets": []}})
for idx, pkt in enumerate(packets):
    brief = pkt.get("brief") if isinstance(pkt, dict) else None
    if not isinstance(brief, str) or not brief.strip():
        return json.dumps({"completed": [], "halted": {
            "reason": "invalid_packet", "index": idx, "remaining_packets": packets,
        }})

repo = str(args.get("repo") or ".")
completed = []
halted = None

for idx, pkt in enumerate(packets):
    b = read_band(repo)
    if b is None:
        halted = {"reason": "usage_unreadable", "remaining_packets": packets[idx:]}
        break
    mode = b["band"]
    if mode == "reserve":
        halted = {
            "reason": "reserve",
            "sleep_seconds": b.get("sleep_seconds", 900),
            "remaining_packets": packets[idx:],
        }
        break
    if mode == "conserve" and pkt.get("kind") == "architecture":
        continue

    with phase("Packet %d: %s (%s)" % (idx + 1, pkt.get("name", "packet"), mode)):
        build_res = agent(
            pkt["brief"],
            role="Packet Builder",
            model=b.get("build_model", "flash"),
            workspace="branch",
        )
        review_model = b.get("design_model", "pro")
        review_res = agent(
            "Review the builder's changes and check exit status:\\n\\n%s" % build_res,
            role="Diff Reviewer",
            model=review_model,
        )
        completed.append({
            "name": pkt.get("name", "packet"),
            "band": mode,
            "build": str(build_res),
            "review": str(review_res),
        })

    cooldown = int(b.get("cooldown_seconds") or 0)
    if cooldown > 0 and idx + 1 < len(packets):
        time.sleep(min(cooldown, 180))

return json.dumps({"completed": completed, "halted": halted}, indent=2)
'''

    return {
        "plugin.json": json.dumps(manifest, indent=2) + "\n",
        "assets/logo.svg": LOGO_SVG,
        "hooks.json": json.dumps(hooks_doc, indent=2) + "\n",
        "rules/AGENTS.md": rules_md,
        "skills/cli-ux/SKILL.md": cli_ux_skill,
        "skills/decisions/SKILL.md": decisions_skill,
        "skills/respeak/SKILL.md": respeak_skill,
        "skills/session/SKILL.md": session_skill,
        "skills/unattended/SKILL.md": unattended_skill,
        "skills/unattended/scripts/orchestrate.py": orchestrate_py,
    }


AUGGIE_COMMANDS = ("cli-ux", "decisions", "session")

_AUGGIE_SKILLS = {"cli-ux": _CLI_UX_SKILL, "decisions": _DECISIONS_SKILL, "session": _SESSION_SKILL}

# Row hw1 n4: Antigravity-only text the auggie copies drop, as (old, new) pairs per skill.
_AUGGIE_EDITS = {
    "decisions": (
        ("present Antigravity ask_question batches, ", ""),
        ("# Agentik Decisions (Antigravity)", "# Agentik Decisions"),
        ("3. **Asking interactively in Antigravity.** Run `agentik harness ask --format agy` to produce"
         " `ask_question` batches (up to 4 questions per call, `(Recommended)` prefix on the first"
         " option). Pass each batch directly to Antigravity's `ask_question` tool.\n", ""),
        ("4. **Recording answers", "3. **Recording answers"),
    ),
    "session": (
        ("agentik harness respawn --ephemeral", "agentik harness respawn --handover FILE"),
        ("   On Antigravity, any `315K` `RESPAWN` handoff re-attaches automatically to `agy -r <successor_cid>`"
         " in the same terminal tab when you type `/exit` (or `Ctrl+D` twice; `--auto-rotate` switches after"
         " 30 s idle, and `--exec` replaces the wrapper process via `execvp`). On Claude Code, `agentik harness"
         " session` delegates to `agentik-session run` or `claude`. In an unwrapped `agy` tab, copy the full"
         " attach line including `-i` and its prompt when present.\n", ""),
    ),
}


def auggie_command_files(prefs):
    """Portable `.augment/commands/agentik-<name>.md` slash commands from the shared skill set.

    Each is the skill's body under a front matter holding only `description`, which Auggie reads,
    with the Antigravity-only lines dropped. The skills hold no preference, so `prefs` is unread.
    """
    files = {}
    for name in AUGGIE_COMMANDS:
        text = _AUGGIE_SKILLS[name]
        for old, new in _AUGGIE_EDITS.get(name, ()):
            if old not in text:
                raise ValueError("auggie command %s: the skill no longer holds %r" % (name, old[:40]))
            text = text.replace(old, new, 1)
        _, head, body = text.split("---", 2)
        description = ""
        for line in head.splitlines():
            if line.startswith("description:"):
                description = line[len("description:"):].strip()
        files["agentik-%s.md" % name] = "---\ndescription: %s\n---\n\n%s" % (description, body.lstrip("\n"))
    return files


def auggie_rules_markdown(prefs):
    """Compact <2 KB `.augment/rules/agentik.md` rule sheet for the $200/month Auggie tier."""
    models = (prefs.get("models") or {}).get("auggie") or {}
    budget = int(models.get("monthly_budget_usd", 200))
    ctx = (prefs.get("context") or {}).get("auggie_ceiling_tokens")
    limit = (
        "Use the configured limit of {:,} tokens.".format(ctx)
        if type(ctx) is int and ctx > 0 else
        "The model's window, as the session log states it, sets the token limit "
        "({:,} below 1M, {:,} from 1M, {:,} where it is unknown).".format(STANDARD, WIDE, FALLBACK)
    )
    return """# Agentik Work Profile (`auggie_work`, $%d/month cap)

- **Credit discipline.** Operate single-threaded with zero unsolicited subagent fan-out. Prefer targeted file reads (`read_file` line ranges and symbol search) over broad directory dumps.
- **Narrative and vocabulary.** Lead with the conclusion and exact file paths. Never use em-dashes or bare internal row identifiers; follow `.agentik/vocabulary.yaml` when present.
- **CLI style contract.** Build Go CLIs on `github.com/agentik-dev/cli-base` and Python CLIs on `agentik_term`: `unknown` never exits `0`, `--json` never alters exit codes, `Visible(Screen) == NO_COLOR`, and runnable `fix` commands stand unprefixed on their own lines.
- **Decisions and scope.** Read `AGENTS.md` / `DECISIONS.md` before changing a decided area. Execute S1-S3 items on `HANDOFF.md` and log S4 ideas in `NICE_TO_HAVE.md`. Never edit `DECISIONS.md`, `CLAUDE.md`, or `AGENTS.md` directly.
- **Context ceiling.** %s Write a concise handover in `history/sittings/` before starting a fresh session rather than compacting. When a `RESPAWN` request comes, do what it says in that turn. The `ctx` field of the `ak-aug` line is the count in Auggie's own session log; a reason there in place of numbers means that nothing is metered.
""" % (budget, limit)
