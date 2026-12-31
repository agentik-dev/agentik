"""Command names and descriptions shared by dispatch, help and completion."""

HARNESS_ONLY_SUMMARIES = {
    "sync": "compile preferences into Antigravity, Claude Code, and Auggie targets",
    "band": "compute usage-window pacing band and context meter banner",
    "quota": "runs agentik harness band: the quota tier and context meter banner",
    "vocabulary": "check files against .agentik/vocabulary.yaml in zero tokens",
    "render": "lint DECISIONS.md and synchronize CLAUDE.md and AGENTS.md",
    "ask": "emit open owner questions as Antigravity ask_question or Claude JSON",
    "spawn": "start a new Antigravity conversation via ConversationService",
    "respawn": "start a successor conversation from a sitting charter or an out-of-tree handover",
    "handover": "clear an abandoned conversation handover pointer",
    "statusline": "render the unified single-line Agentik TUI status bar for Antigravity, Claude Code, and Auggie",
    "hook": "handle Antigravity and Auggie lifecycle hooks",
    "run-bounded": "run a noisy command, spill full output under XDG state, print at most 4 KB",
    "session": "launch the configured host session (agy, claude, or auggie) with in-tab handover reattachment",
    "exec": "run one non-interactive prompt via subscription, api, or local lane",
    "milestone": "atomically distill milestone STATE.md, DELTA-m<M>.md, and snapshot-open.json",
    "holdouts": "run blind post-build holdout features in a registered target checkout",
    "tasks": "runs agentik decisions rows, arguments passed through",
    "message": "runs agentik session line, arguments passed through",
    "check-queue": "runs agentik session gate, arguments passed through",
    "batch-merge": "runs agentik session gate train, arguments passed through",
    "work": "import, list, inspect, and close SQLite-backed work items",
    "findings": "list and update severity levels on SQLite-backed findings",
    "state": "export the SQLite operational state's snapshot, or restore it with import",
    "repo": "list and verify repository postures, instruction files, and leases",
    "target": "register and verify external target stubs with zero target footprint",
    "search": "search repo-scoped SQLite FTS5 records and optional Markdown",
}

# design/48 section 1.1 (row mh1b R2): a standard-term verb that hands every word after it,
# untouched, to the agentik command as `agentik <tool> <words...>`; the exit is the target's.
EXEC_ALIASES = {
    "tasks": ("decisions", ("rows",)),
    "message": ("session", ("line",)),
    "check-queue": ("session", ("gate",)),
    "batch-merge": ("session", ("gate", "train")),
}

# Row mh1b R3: each standard-term verb and the command it runs, for the help index.
ALIAS_RUNS = [("quota", "agentik harness band")] + [
    (verb, " ".join(("agentik", tool) + words)) for verb, (tool, words) in EXEC_ALIASES.items()
]

SUITE_VERB_SUMMARIES = {
    "setup": "bootstrap plugins, launchers, and host targets across installed hosts",
    "update": "bring installed plugins, launchers, and host targets current",
    "remove": "uninstall chosen plugins or the full suite while keeping user state",
    "status": "show cross-tool suite status and Antigravity sessions on one screen",
    "doctor": "check Python floor, launchers, preferences, host targets, and sibling tools",
    "config": "inspect and search active configuration settings across tools",
    "inbox": "list open owner questions, charter waits, and backlog handoffs",
    "issue": "draft and scrub an issue report locally before terminal approval",
    "issues": "list, view, reply to, close, or label open public issues",
    "init": "initialize a fresh coordinating hq repository from the suite scaffold",
    "records": "resolve where a repository keeps its working records",
    "scrub": "scrub private paths, hosts, emails, and secrets from text",
    "send": "review and send a waiting issue draft from a terminal",
    "completion": "emit zsh or bash tab-completion scripts and completion words",
    "help": "list verbs, tools on PATH, and per-verb examples",
    "version": "print the installed agentik-harness version",
    "describe": "print the suite plug metadata, active configuration, or sources",
    "install-cli": "freeze plugin/lib and install agentik-harness and agentik on PATH",
}

TOP_VERBS = frozenset({
    "setup",
    "update",
    "remove",
    "status",
    "doctor",
    "config",
    "inbox",
    "issue",
    "issues",
    "init",
    "records",
    "scrub",
    "send",
    "completion",
    "help",
    "version",
})

ALL_VERB_SUMMARIES = {}
ALL_VERB_SUMMARIES.update(SUITE_VERB_SUMMARIES)
ALL_VERB_SUMMARIES.update(HARNESS_ONLY_SUMMARIES)
VERB_SUMMARIES = dict(ALL_VERB_SUMMARIES)
