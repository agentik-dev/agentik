# Glossary

One meaning per term, as the agentik repositories and this site use it. Field and Claude Code terms come first, followed by suite terms. Command forms use `agentik <tool> <verb>` through the shared CLI wrapper. Each tool page lists the installed command names at the commit it read.

## The field

**Context window**. The tokens a model processes in one request. This includes the system prompt, history, tool definitions, tool output, and model output with thinking. As of October 2026, current Claude models list 1,000,000 tokens; 4.5 and older list 200,000. See [Length and compaction](field/length-and-compaction.md).
{ #context-window }

**Context rot**. The drop in accuracy and recall as context fills. Anthropic's documentation uses this name. Studies in [the field](field/index.md) measure the effect across models.
{ #context-rot }

**Compaction**. Claude Code's replacement of prior conversation with a summary. Auto-compaction runs near the limit, manual compaction runs via `/compact`, and idle compaction runs after a long pause above a token threshold.
{ #compaction }

**Handoff**. A written record of the goal, decisions, ruled-out paths, and next step so a fresh session can continue. A charter is the agentik format for this record.
{ #handoff }

**Headless, or print mode**. Running `claude -p` without an interactive terminal. Permission prompts resolve to deny, JSON output returns structured messages, and `--max-turns` and `--max-budget-usd` apply.
{ #headless }

**Hook**. A command Claude Code runs at an event such as PreToolUse, PostToolUse, Stop, or PreCompact. A PreToolUse hook exiting 2 denies the call. One that times out fails open unless configured to block.
{ #hook }

**Subagent**. A helper the main session launches with its own context window. It starts without parent history unless forked and returns a summary. Its tokens count toward the same usage limits.
{ #subagent }

**Worktree**. A second checkout of the same git repository with its own files, index, and branch. It shares refs and objects with the main checkout.
{ #worktree }

**Usage window**. On a subscription, the rolling five-hour usage limit shared across models and chat. A weekly limit applies above it.
{ #usage-window }

**Evidence levels**. Measured, documented, reported, our use, and conjecture. The [method](method.md#the-evidence-levels) page defines each level.
{ #evidence-levels }

## The suite

**Sitting**. Legacy repository term for one metered Claude Code session with a profile, budget, and charter from start to exit. Long work chains multiple metered sessions.
{ #sitting }

**Charter**. One file per metered session, under 4 KB, recording the goal, budget, finished work, pending work, and next step. A fresh session reads the newest charter and continues.
{ #charter }

**Checkpoint**. The state where a session is handoff-ready: the charter is current and work is committed. agentik-session prompts for one at 80 percent of either ceiling.
{ #checkpoint }

**Meter**. agentik-session's transcript reader that runs after every tool call. It compares context tokens and turns against the profile's two ceilings.
{ #meter }

**Profile**. In agentik-session, a named launch preset: model, window size, two ceilings, checkpoint threshold, and respawn guards. agentik-agents uses this term for a delegate's read-only tool set. agentik-respeak uses it for a reader type (`exec`, `peer-engineer`, `author`).
{ #profile }

**Zone**. A meter band: clear, notice at 80 percent, wind-down at 90, reserve at 92, and exhausted at 100.
{ #zone }

**Respawn**. Ending a session deliberately and starting a fresh one from the charter instead of compacting. The launcher runs the restart; the charter's next step starts with `RESPAWN`.
{ #respawn }

**Launcher**. `agentik session run` starts a session. Choose a harness with `--harness` (alias `--host`). The choices are `claude` (Claude Code, the default), `codex`, `agy` (Antigravity) and `auggie`. Claude Code and Codex restart after a requested handoff, within a restart cap and minimum interval. For agy and Auggie, the harness switches to the next session after the current one becomes idle.
{ #launcher }

**Night**. One `agentik relay run`: a plan followed by a queue loop that ends with a stop reason. It runs unattended.
{ #night }

**Queue and row**. A repository file listing unattended work items. Each row names a packet and a budget.
{ #queue-and-row }

**Packet**. A scope file under 9,216 bytes. It names the sender, base commit ([pin](#pin)), scope boundary ([wall](#wall)), allowed paths, acceptance checks, budget, and six sections. Each packet targets one session.
{ #packet }

**Pin**. Repository term for a fixed commit reference. On 2026-10-14 this site locked each repository to that day's head commit; [method](method.md) lists them. In a relay packet header, this field names a branch or commit, and the queue row's base takes precedence.
{ #pin }

**Child**. The `claude -p` process that relay starts for one row, inside that row's worktree, with the packet on stdin.
{ #child }

**Gate**. Relay's deterministic check after a child exits. It requires an error-free result, a commit, a clean tree, an unmoved origin, and no orphan processes. Every modified path must match the packet's allowlist. It re-runs acceptance and verify commands in a fresh clone. Under `merge-on-green` it merges; under the default `branch-only` policy it keeps the branch for review. An unreadable gate counts as unrun and never passes.
{ #gate }

**Stop reason**. One of thirty named reasons an unattended run ends, including an empty queue, a budget cap, an owner stop, or a failed session. A row's own outcome is separate: red continues unless stalled twice, while failed stops the run.
{ #stop-reason }

**Cap and ceiling**. A cap limits spend or count, such as `--max-budget-usd`, `--max-usd`, or twelve respawns per 24 hours. In agentik-session and agentik-relay, a ceiling limits context or turns. In agentik-agents, a ceiling is a delegate's spend cap.
{ #cap-and-ceiling }

**Watchdog**. Relay's external check on a child every 60 seconds: HEAD, newest file timestamp, and process-group CPU seconds. No change for 2,700 seconds counts as a stall.
{ #watchdog }

**Breaker**. Relay's load check before spawning a child. It opens above load 4 per core when CPU confirms load, and closes below 2.
{ #breaker }

**Ledger (decisions)**. One `DECISIONS.md` per repository holding active entries, proposed questions, and superseded lines. It allows at most 25 active entries and 7 rendered every session.
{ #ledger }

**Entry**. One numbered item in the ledger with a bold title, a paragraph, and a dated source tail. Numbers are never reused.
{ #entry }

**In force, proposed, superseded**. The three sections of the ledger. Only the owner's answer moves a question into force. A retired entry becomes one line under superseded.
{ #in-force-proposed-superseded }

**Every session**. The ledger section rendered in full into the CLAUDE.md block so every turn loads it. It holds at most seven entries.
{ #every-session }

**Backlog**. `agentik decisions backlog`, a read-only view of each repository's open items with blocking items first.
{ #backlog }

**Lane (respeak)**. Legacy term for a text's target audience. Agent-to-agent text covers notes, packets, and tool output. Human text covers replies, READMEs, and site pages.
{ #lane-respeak }

**Mode**. The output register for human text in agentik-respeak: `eli5` for newcomers, `bluf` for managers, and `technical` for peer engineers.
{ #mode }

**Lexicon**. The list of shorthand tokens agents may use with each other, ratified by a person by default. Everything else is written in full.
{ #lexicon }

**Gate (respeak)**. The hook and check that scan human-facing files for banned phrases and length budgets. They block error-severity hits.
{ #gate-respeak }

**Verifier**. A script checking that an editorial pass changed prose only. Headings, link targets, fenced code, block counts, inline code, and number multisets must stay unchanged. It does not check facts: an appended false paragraph passes.
{ #verifier }

**Include file**. A static file of at most 1,500 bytes rendering writing rules for CLAUDE.md to import. Readers without the plugin still get the rules.
{ #include-file }

**Lane (agents)**. Legacy term for where delegated work is billed: API key, subscription plan, or local model.
{ #lane-agents }

**Route**. `agentik agents route`, the loopback router that forwards requests to the API or a local backend based on model name.
{ #route }

**Fan-out**. `agentik agents fanout`, which runs headless delegates under one pooled budget. Each delegate reserves funds before starting and settles actual cost at exit.
{ #fan-out }

**Rig**. `agentik agents rig`, the manager for local model backends.
{ #rig }

**Delegate**. A run handed off by the main session. Under API billing, it is a headless run with a read-only profile, spend cap, and structured result. Locally, it runs a local agent, some of which may edit files and run commands.
{ #delegate }

**Front door**. Legacy term for `agentik <tool> <verb>`, the shell wrapper in agentik-commons that locates and runs `agentik-<tool>` on `PATH`.
{ #front-door }

**Bounded**. The commons wrapper that runs every repository's check under one lock per tree, a [wall](#wall), and a load check. A refusal counts as unrun.
{ #bounded }

**Wall**. In agentik-commons `bounded`, the runtime limit counted from start including load wait. At the limit, the process group gets SIGTERM, then SIGKILL after a grace period, and `bounded` exits 124. Its final line, `bounded: stop: wall`, counts as unrun, never red. Each component's check has its own limit, set in its Makefile: 3,400 seconds in agentik-session and agentik-decisions, 2,520 in the agents, consult, observer, relay, respeak and spec components, and 1,800 in the harness and the runner; commons' own check has none. A repository may raise its limit while it stays under the relay gate's verify limit. In a relay packet header, this field is a scope line containing "this repo only" or a repository name.
{ #wall }

**Hygiene**. The commons scanner for private strings in public repositories: home paths, private addresses, sibling tool names, secrets, emails, and old tool names. It prints counts only and never echoes matches.
{ #hygiene }
