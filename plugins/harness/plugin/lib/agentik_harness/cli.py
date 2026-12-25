"""Unified command-line entry point for `agentik-harness` and the `agentik` suite front door."""

import argparse
import contextlib
import io
import json
import os
import shlex
import shutil
import sys

from agentik_term import term

from . import VERSION
from .band import cmd_band
from .conversations_client import cmd_handover, cmd_respawn, cmd_spawn
from .decisions_bridge import cmd_ask, cmd_render
from .exec_run import cmd_exec
from .hooks import cmd_hook
from .plug import cmd_describe
from .run_bounded import cmd_run_bounded
from .session_loop import cmd_session
from .statusline import cmd_statusline
from .sync import cmd_sync
from .term_io import make_term, refuse, term_from_args
from .vocabulary import cmd_vocabulary

__all__ = [
    "ALL_VERB_SUMMARIES",
    "HARNESS_ONLY_SUMMARIES",
    "HARNESS_ONLY_VERBS",
    "TOP_VERBS",
    "VERBS",
    "VERB_SUMMARIES",
    "build_parser",
    "main",
]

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


def _suite_verb(verb):
    def _runner(args, out, err):
        from agentik_suite import cli as suite_cli
        raw = getattr(args, "_raw_argv", [verb])
        return suite_cli.main(raw, out=out, err=err)
    return _runner


def _runnable(path):
    return os.path.isfile(path) and os.access(path, os.X_OK)


def _alias_exec(verb):
    """Row mh1b R2: replace this process with `agentik <tool> <words> <args>`. The tool is found
    as the door finds it, `agentik-<tool>` on PATH or beside the door; a missing door or tool is
    refused exit 2 with the line that installs it."""
    tool, words = EXEC_ALIASES[verb]

    def _runner(args, out, err):
        env_map = os.environ if getattr(args, "_env", None) is None else args._env
        after = getattr(args, "_alias_words", ([], list(getattr(args, "words", []) or [])))[1]
        path = env_map.get("PATH", "")
        t = make_term(out=out, err=err, env=env_map)
        door = shutil.which("agentik", path=path)
        if not door:
            return refuse(t, verb, "the agentik command is not on PATH",
                          fix="agentik-harness install-cli")
        exe = "agentik-" + tool
        if not (shutil.which(exe, path=path) or _runnable(os.path.join(os.path.dirname(door), exe))):
            return refuse(t, verb, "%s is not installed" % exe, fix="agentik setup %s" % tool)
        argv = [door, tool] + list(words) + list(after)
        for stream in (out, err):
            with contextlib.suppress(Exception):
                stream.flush()
        try:
            os.execve(door, argv, dict(env_map))
        except OSError as exc:
            return refuse(t, verb, "%s cannot run: %s" % (door, exc.strerror or exc),
                          fix="agentik-harness install-cli")
        return 2  # pragma: no cover, execve returns only by raising

    return _runner


def _alias_split(argv):
    """(words before the verb, verb, words after it) where the first word is a verb of
    EXEC_ALIASES, or `help` and one such verb (its `--help` then goes to the target); else None."""
    first = _first_positional(argv)
    if first in EXEC_ALIASES:
        at = argv.index(first)
        return argv[:at], first, argv[at + 1:]
    if first == "help":
        at = argv.index(first)
        if len(argv[at + 1:]) == 1 and argv[at + 1] in EXEC_ALIASES:
            return argv[:at], argv[at + 1], ["--help"]
    return None


def _load_agentik_core():
    """Import vendored or PYTHONPATH `agentik_core` (`distill`, `holdouts`, `state_db`)."""
    vendor_dir = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "_vendor",
    )
    if os.path.isdir(vendor_dir) and vendor_dir not in sys.path:
        sys.path.append(vendor_dir)
    from agentik_core import distill, holdouts, state_db
    return distill, holdouts, state_db


def _default_state_db_path(repo, explicit_db, env_map):
    if explicit_db:
        return os.path.expanduser(explicit_db)
    if env_map.get("AGENTIK_STATE_DB"):
        return os.path.expanduser(env_map["AGENTIK_STATE_DB"])
    repo_db = os.path.join(repo, "state", "state.db")
    if os.path.isfile(repo_db):
        return repo_db
    state_home = env_map.get("XDG_STATE_HOME")
    if not state_home:
        home = env_map.get("HOME") or os.path.expanduser("~")
        state_home = os.path.join(home, ".local", "state")
    xdg_db = os.path.join(state_home, "agentik", "state.db")
    if os.path.isfile(xdg_db) or os.path.isdir(os.path.dirname(xdg_db)):
        return xdg_db
    return repo_db


def cmd_milestone(args, out, err):
    """Handle `agentik milestone distill <M>`."""
    t = term_from_args(args, out=out, err=err)
    gflags = getattr(args, "_global_flags", None) or {}
    json_mode = bool(getattr(args, "json", False) or gflags.get("json_mode", False))
    action = getattr(args, "milestone_action", None)
    if action != "distill":
        if json_mode:
            t.json({"ok": False, "error": "missing subcommand: distill"})
            return 2
        return refuse(
            t, "milestone", "missing subcommand: distill", fix="agentik milestone distill --help"
        )

    env_map = os.environ if getattr(args, "_env", None) is None else args._env
    repo = args.repo or os.getcwd()
    db_path = _default_state_db_path(repo, args.db, env_map)

    distill, _holdouts, state_db = _load_agentik_core()

    items = None
    raw_items = []
    if args.items_file:
        try:
            with open(args.items_file, "rb") as fh:
                raw_text = fh.read().decode("utf-8")
            state_db._check_json_depth(raw_text)
            loaded = json.loads(raw_text)
            if not isinstance(loaded, list):
                raise ValueError("--items-file must hold a JSON array")
            raw_items.extend(loaded)
        except (OSError, UnicodeDecodeError, RecursionError, ValueError) as exc:
            if json_mode:
                t.json({"ok": False, "error": str(exc)})
                return 2
            return refuse(t, "milestone distill", str(exc))
    if args.items:
        raw_items.extend(args.items)
    if args.items_file or args.items:
        items = raw_items

    conn = None
    try:
        conn = state_db.open(db_path)
        result = distill.distill_milestone(
            conn, repo, args.milestone, items=items, out_dir=args.out_dir
        )
    except (distill.DistillError, state_db.StateError, OSError) as exc:
        if json_mode:
            t.json({"ok": False, "error": str(exc)})
            return 2
        return refuse(t, "milestone distill", str(exc))
    finally:
        if conn is not None:
            with contextlib.suppress(Exception):
                conn.close()

    payload = dict(result)
    payload["ok"] = True
    if json_mode:
        t.json(payload)
        return 0
    t.reading(
        header="agentik milestone distill m%s" % result["milestone"],
        grade="healthy",
        rows=[
            {"state": "ok", "label": "STATE.md", "finding": result["state_path"]},
            {"state": "ok", "label": "DELTA", "finding": result["delta_path"]},
            {"state": "ok", "label": "snapshot", "finding": result["snapshot_path"]},
            {
                "state": "ok",
                "label": "counts",
                "finding": "%d delta, %d open work items, %d parked S3 findings"
                % (
                    result["delta_count"],
                    result["open_work_items"],
                    result["parked_s3_findings"],
                ),
            },
        ]
        + (
            # R5: the line `state export` prints where the snapshot that stood was replaced unread
            [{"state": "warn", "label": "standing_snapshot",
              "finding": distill.work_cli.STANDING_REPLACED + result["standing_snapshot"]}]
            if result.get("standing_snapshot")
            else []
        ),
        passed=4,
        all_rows=True,
    )
    return 0


def cmd_holdouts(args, out, err):
    """Handle `agentik holdouts run <target>` without leaking assertion diffs or scenario text."""
    t = term_from_args(args, out=out, err=err)
    gflags = getattr(args, "_global_flags", None) or {}
    json_mode = bool(getattr(args, "json", False) or gflags.get("json_mode", False))
    action = getattr(args, "holdouts_action", None)
    if action != "run":
        if json_mode:
            t.json({"ok": False, "error": "missing subcommand: run"})
            return 2
        return refuse(
            t, "holdouts", "missing subcommand: run", fix="agentik holdouts run --help"
        )

    env_map = os.environ if getattr(args, "_env", None) is None else args._env
    repo = args.repo or os.getcwd()
    explicit_db = args.db or env_map.get("AGENTIK_STATE_DB")
    if explicit_db:
        db_path = os.path.expanduser(explicit_db)
    else:
        cand = _default_state_db_path(repo, None, env_map)
        db_path = cand if os.path.isfile(cand) else None

    _distill, holdouts, state_db = _load_agentik_core()

    conn = None
    try:
        if db_path is not None:
            conn = state_db.open(db_path, readonly=True)
        result = holdouts.run_holdouts(
            repo,
            args.target,
            conn=conn,
            retries=args.retries,
            gherkin_run=args.gherkin_run,
            env=env_map,
        )
    except holdouts.HoldoutError as exc:
        rc = getattr(exc, "exit_code", 1)
        if json_mode:
            t.json({"ok": False, "target": args.target, "error": str(exc)})
            return rc
        return refuse(t, "holdouts run", str(exc), state="failed", exit_code=rc)
    except (state_db.StateError, ValueError) as exc:
        if json_mode:
            t.json({"ok": False, "target": args.target, "error": str(exc)})
            return 2
        return refuse(t, "holdouts run", str(exc), exit_code=2)
    finally:
        if conn is not None:
            with contextlib.suppress(Exception):
                conn.close()

    rc = 0 if result["ok"] else 1
    if json_mode:
        t.json(result)
        return rc
    rows = [
        {
            "state": "ok" if result["ok"] else "fail",
            "label": result["target"],
            "finding": "%d passed, %d failed, %d total (attempts: %d)"
            % (result["passed"], result["failed"], result["total"], result["attempts"]),
        }
    ]
    if result["failed_tags"]:
        rows.append(
            {
                "state": "fail",
                "label": "failed_tags",
                "finding": ", ".join(result["failed_tags"]),
            }
        )
    t.reading(
        header="agentik holdouts run %s" % result["target"],
        grade="healthy" if result["ok"] else "unhealthy",
        rows=rows,
        passed=result["passed"],
        need=result["failed"],
        all_rows=True,
    )
    return rc


def _core_verb(mod_name, fn_name):
    def _runner(args, out, err):
        import importlib
        mod = importlib.import_module("agentik_core." + mod_name)
        return getattr(mod, fn_name)(args, out, err)
    return _runner


def _work_verb(args, out, err):
    """`agentik work`, with the records resolver this plugin carries handed in: the core
    imports none."""
    import agentik_records
    args._resolver = agentik_records
    return _core_verb("work_cli", "cmd_work")(args, out, err)


_I1_REFUSAL_SCHEMAS = {
    "work": "agentik.rows/1",
    "findings": "agentik.decisions.backlog/1",
    "state": "agentik.snapshot/1",
    "repo": "agentik.repo/1",
    "target": "agentik.target/1",
    "search": "agentik.search/1",
}

HARNESS_ONLY_VERBS = {
    "sync": cmd_sync,
    "band": cmd_band,
    "quota": cmd_band,
    "vocabulary": cmd_vocabulary,
    "render": cmd_render,
    "ask": cmd_ask,
    "spawn": cmd_spawn,
    "respawn": cmd_respawn,
    "handover": cmd_handover,
    "statusline": cmd_statusline,
    "hook": cmd_hook,
    "run-bounded": cmd_run_bounded,
    "session": cmd_session,
    "start": cmd_session,
    "exec": cmd_exec,
    "milestone": cmd_milestone,
    "holdouts": cmd_holdouts,
    "work": _work_verb,
    "findings": _core_verb("work_cli", "cmd_findings"),
    "state": _core_verb("work_cli", "cmd_state"),
    "repo": _core_verb("repo_cli", "cmd_repo"),
    "target": _core_verb("repo_cli", "cmd_target"),
    "search": _core_verb("search_cli", "cmd_search"),
}
for _alias in EXEC_ALIASES:
    HARNESS_ONLY_VERBS[_alias] = _alias_exec(_alias)

VERBS = dict(HARNESS_ONLY_VERBS)
VERBS["describe"] = cmd_describe
for _v in SUITE_VERB_SUMMARIES:
    if _v not in VERBS:
        VERBS[_v] = _suite_verb(_v)


class _DriverFlagAction(argparse.Action):
    """Store both `driver` and `host` attributes so `--driver` and deprecated `--host` alias cleanly."""

    def __call__(self, _parser, namespace, values, _option_string=None):
        setattr(namespace, "driver", values)
        setattr(namespace, "host", values)


def _add_driver_flag(subparser, choices, default, help_text=None):
    subparser.add_argument(
        "--driver",
        "--host",
        dest="host",
        action=_DriverFlagAction,
        choices=choices,
        default=default,
        help=help_text,
    )
    subparser.set_defaults(driver=default, host=default)


def build_parser():
    parser = argparse.ArgumentParser(
        prog="agentik harness",
        description="Declarative multi-host bootstrap and control plane for Antigravity, Claude Code, and Auggie.",
    )
    parser.add_argument("--version", action="version", version="agentik-harness %s" % VERSION)
    subs = parser.add_subparsers(dest="verb", metavar="<verb>")

    p_sync = subs.add_parser("sync", help=HARNESS_ONLY_SUMMARIES["sync"])
    _add_driver_flag(p_sync, choices=("agy", "claude", "auggie", "codex", "all"), default="all")
    p_sync.add_argument("--instructions", action="store_true")
    p_sync.add_argument("--plugin-dir", default=None, help="override Antigravity plugin destination")
    p_sync.add_argument("--dry-run", action="store_true")
    p_sync.add_argument("--check", action="store_true",
                        help="report every target without writing; exit 1 when any would be written")
    p_sync.add_argument("--force", action="store_true", help="overwrite custom statusLine instead of preserving")
    p_sync.add_argument("--json", action="store_true")
    p_sync.add_argument("repos", nargs="*", metavar="REPO")

    # `quota` (design/48 section 1.1, row mh1b R1) is the standard term for `band`: one flag set.
    for band_verb in ("band", "quota"):
        p_band = subs.add_parser(
            band_verb, help=HARNESS_ONLY_SUMMARIES[band_verb],
            description="Show credit usage and context. Auggie displays the current session's "
                        "latest matching hook measurement for up to 180 seconds. Missing or stale "
                        "context shows a reason. Credit availability determines the exit status.",
        )
        p_band.add_argument("--repo", default=None)
        p_band.add_argument("--model", default=None)
        _add_driver_flag(p_band, choices=("auto", "agy", "claude", "auggie"), default=None)
        p_band.add_argument("--refresh", action="store_true")
        p_band.add_argument("--json", action="store_true")

    p_vocab = subs.add_parser("vocabulary", help=HARNESS_ONLY_SUMMARIES["vocabulary"])
    p_vocab.add_argument("action", nargs="?", choices=("check",), default="check")
    p_vocab.add_argument("files", nargs="*", metavar="FILE")
    p_vocab.add_argument("--repo", default=None)
    p_vocab.add_argument("--vocabulary", default=None, help="explicit vocabulary.yaml path")
    p_vocab.add_argument("--json", action="store_true")

    p_render = subs.add_parser("render", help=HARNESS_ONLY_SUMMARIES["render"])
    p_render.add_argument("--repo", default=None)
    p_render.add_argument("--check", action="store_true")
    p_render.add_argument("--agents-md", action="store_true", default=True)

    p_ask = subs.add_parser("ask", help=HARNESS_ONLY_SUMMARIES["ask"])
    p_ask.add_argument("numbers", nargs="*", type=int, metavar="N")
    p_ask.add_argument("--repo", default=None)
    p_ask.add_argument("--format", choices=("agy", "claude"), default="agy")

    p_spawn = subs.add_parser("spawn", help=HARNESS_ONLY_SUMMARIES["spawn"])
    p_spawn.add_argument("prompt_words", nargs="*", metavar="PROMPT")
    p_spawn.add_argument("-p", "--prompt", default=None)
    p_spawn.add_argument("-f", "--prompt-file", default=None)
    p_spawn.add_argument("-t", "--title", default=None)
    p_spawn.add_argument("-m", "--model", default="pro")
    p_spawn.add_argument("--project-id", default=None)
    p_spawn.add_argument("--environment-id", default=None)
    p_spawn.add_argument("--tag", action="append", dest="tags", default=None)
    p_spawn.add_argument("--dry-run", action="store_true")
    p_spawn.add_argument("--json", action="store_true")

    p_respawn = subs.add_parser(
        "respawn",
        help=HARNESS_ONLY_SUMMARIES["respawn"],
        description=(
            "Start a successor conversation via ConversationService. Pass exactly one source: "
            "--charter (repo sitting charter), --ephemeral ($XDG_STATE_HOME/agentik-harness/"
            "sessions/<cid>/handover.md, no git noise), or --handover FILE. Exit 0 started, "
            "2 refused or ConversationService unavailable (handover kept, fallback line printed)."
        ),
    )
    p_src = p_respawn.add_mutually_exclusive_group()
    p_src.add_argument("--charter", default=None, metavar="FILE", help="sitting charter to resume from")
    p_src.add_argument(
        "--ephemeral", action="store_true",
        help="resume from the out-of-tree handover.md under $XDG_STATE_HOME for this conversation",
    )
    p_src.add_argument("--handover", default=None, metavar="FILE", help="explicit handover file")
    p_respawn.add_argument(
        "--mode", choices=("interactive", "unattended"), default=None,
        help=("interactive: successor prints a readiness summary, then runs Next act, pausing "
              "only on an owner's decision; unattended: successor runs Next act "
              "(default: $AGENTIK_SESSION_MODE, then the predecessor meter's session_mode, then "
              "the charter's Mode line, else unattended for charters and interactive for handovers)"),
    )
    p_respawn.add_argument("--state", default=None, metavar="FILE", help="structured state (wave-state.json)")
    p_respawn.add_argument("--conversation-id", default=None, metavar="CID",
                           help="predecessor id (default: $ANTIGRAVITY_CONVERSATION_ID)")
    p_respawn.add_argument("--repo", default=None, metavar="DIR", help="repo for the attach line")
    p_respawn.add_argument("--title", default=None)
    p_respawn.add_argument("--model", default=None, help="successor model (default: pro)")
    p_respawn.add_argument("--project-id", default=None)
    p_respawn.add_argument("--environment-id", default=None)
    p_respawn.add_argument("--archive", action="store_true", help="also archive the predecessor")
    p_respawn.add_argument("--done", action="store_true",
                           help="end the session deliberately, without creating a successor")
    p_respawn.add_argument("--force", action="store_true",
                           help="start a successor even if one is recorded or Next act looks done")
    p_respawn.add_argument("--dry-run", action="store_true")
    p_respawn.add_argument("--json", action="store_true")

    p_ho = subs.add_parser(
        "handover",
        help=HARNESS_ONLY_SUMMARIES["handover"],
        description="Explicit Draft 155 cleanup verb for an abandoned conversation handover pointer.",
    )
    p_ho.add_argument("action", choices=("clear",), help="handover pointer action")
    p_ho.add_argument("conversation_id", metavar="CID", help="conversation id whose pointer to clear")
    p_ho.add_argument("--json", action="store_true")

    p_sline = subs.add_parser("statusline", help=HARNESS_ONLY_SUMMARIES["statusline"])
    _add_driver_flag(p_sline, choices=("auto", "agy", "claude", "auggie"), default="auto")
    p_sline.add_argument("--no-color", action="store_true")

    p_hook = subs.add_parser("hook", help=HARNESS_ONLY_SUMMARIES["hook"])
    _add_driver_flag(p_hook, choices=("auto", "agy", "auggie"), default="auto")
    p_hook.add_argument(
        "event",
        choices=(
            "SessionStart",
            "UserPromptSubmit",
            "PreInvocation",
            "PostInvocation",
            "PreToolUse",
            "PostToolUse",
            "Stop",
        ),
    )

    p_rb = subs.add_parser(
        "run-bounded",
        help=HARNESS_ONLY_SUMMARIES["run-bounded"],
        description=(
            "Run CMD with stdout and stderr merged into $XDG_STATE_HOME/agentik-harness/sessions/"
            "<cid>/logs/<step>-<slug>.log and print a bounded summary (exit, wall time, totals, "
            "first and last lines, failure lines, log path). Exits with CMD's exit code."
        ),
    )
    p_rb.add_argument("--max-bytes", type=int, default=None, metavar="N",
                      help="stdout cap (default: $AGENTIK_BOUNDED_MAX_BYTES, then "
                           "context.bounded_output_max_bytes, else 4096)")
    p_rb.add_argument("--head", type=int, default=15, metavar="N", help="first lines kept (15)")
    p_rb.add_argument("--tail", type=int, default=35, metavar="N", help="last lines kept (35)")
    p_rb.add_argument("--label", default=None, help="log file slug (default: from CMD)")
    p_rb.add_argument("--conversation-id", default=None, metavar="CID",
                      help="log under this session (default: $ANTIGRAVITY_CONVERSATION_ID or local)")
    p_rb.add_argument("argv", nargs=argparse.REMAINDER, metavar="-- CMD")

    p_sess = subs.add_parser(
        "session",
        aliases=["start"],
        help=HARNESS_ONLY_SUMMARIES["session"],
        description=(
            "Launch an interactive session for the resolved host (--host > $AGENTIK_HOST > "
            "defaults.host in config > auto). On Antigravity, runs on this terminal with "
            "AGENTIK_INTERACTIVE_WRAPPER=1 and re-attaches in place to `agy -r <successor_cid>` "
            "after a 315K RESPAWN handover (/exit, --auto-rotate, or --exec). On Claude Code, "
            "delegates to `agentik-session run` or `claude`; on Auggie, runs `auggie`. "
            "For automatic handoffs, use agentik session run --host agy or "
            "agentik session run --host auggie."
        ),
    )
    _add_driver_flag(
        p_sess,
        choices=("auto", "agy", "claude", "auggie"),
        default=None,
        help_text="target driver (default: $AGENTIK_DRIVER, $AGENTIK_HOST, defaults.host in config, else auto)",
    )
    p_sess.add_argument(
        "--profile", default=None, metavar="NAME",
        help="session profile for claude (for example orchestrator-opus)",
    )
    p_sess.add_argument(
        "-m", "--model", default=None, metavar="MODEL",
        help="model override passed cleanly to the target host",
    )
    p_sess.add_argument(
        "-i", "--prompt", default=None, metavar="PROMPT",
        help="initial interactive prompt passed cleanly to the target host",
    )
    p_sess.add_argument(
        "--park", action="store_true",
        help="on claude orchestrator profiles without an explicit prompt, summarize branch/HANDOFF and wait",
    )
    p_sess.add_argument(
        "--exec", dest="exec_reattach", action="store_true",
        help="replace this wrapper process via execvp when starting or reattaching",
    )
    p_sess.add_argument(
        "--harness-help", action="help",
        help="show wrapper options and exit (pass -- --help for the host CLI's own help)",
    )
    p_sess.add_argument("--handover", "--charter", metavar="FILE",
                        help="start fresh Auggie work from a handover's Next act")
    p_sess.add_argument("--session-style", help=argparse.SUPPRESS)
    p_sess.add_argument("--auto-rotate", action="store_true",
                        help="also switch hands-free after the handover sits idle (default: "
                             "context.auto_rotate_tui)")
    p_sess.add_argument("--headless", action="store_true",
                        help="print-mode loop: hop to the successor after each clean exit")
    p_sess.add_argument("--quiet-seconds", type=float, default=None, metavar="N",
                        help="idle settle before an automatic switch (default 30)")
    p_sess.add_argument("--max-rotations", type=int, default=None, metavar="N",
                        help="rotations allowed per 24 h (default 12)")
    p_sess.add_argument("--agy", default=None, metavar="BIN", help="agy binary (default: $AGY_BIN or PATH)")
    p_sess.add_argument("agy_args", nargs=argparse.REMAINDER, metavar="-- HOST-ARGS")

    p_exec = subs.add_parser(
        "exec",
        help=HARNESS_ONLY_SUMMARIES["exec"],
        description=(
            "Run one prompt in non-interactive mode across subscription (`claude -p`, "
            "`agy -p` or `auggie --print`), `api` (`agentik-agents fanout`), or `local` (`agentik-agents local`), "
            "stamping `<state_root>/runs/<run_id>.json` for `agentik observer`."
        ),
    )
    _add_driver_flag(
        p_exec,
        choices=("auto", "claude", "agy", "auggie"),
        default=None,
        help_text="target driver for subscription lane (default: $AGENTIK_DRIVER > $AGENTIK_HOST > defaults.host > auto)",
    )
    p_exec.add_argument(
        "--lane", choices=("subscription", "api", "local"), default=None,
        help="execution lane (default: $AGENTIK_LANE > subscription)",
    )
    p_exec.add_argument("--label", default=None, help="short label for run record and observer")
    p_exec.add_argument("--cwd", default=None, help="working directory (default: current directory)")
    p_exec.add_argument("--model", default=None, help="model override for subscription or local host")
    p_exec.add_argument("--profile", default=None, help="agentik-agents shard type for --lane api (default: review)")
    p_exec.add_argument("--budget-usd", type=float, default=None, metavar="USD",
                        help="budget ceiling in USD for --lane api (default: 1.0)")
    p_exec.add_argument("--dry-run", action="store_true",
                        help="validate inputs and print resolved plan without spawning or writing state")
    p_exec.add_argument("--json", action="store_true", help="emit structured JSON output or plan")
    p_exec.add_argument("prompt_words", nargs="*", metavar="[--] PROMPT")

    p_ms = subs.add_parser(
        "milestone",
        help=HARNESS_ONLY_SUMMARIES["milestone"],
        description="Atomically distill milestone STATE.md, DELTA-m<M>.md, and state/snapshot-open.json.",
    )
    p_ms.add_argument("--json", action="store_true", help="emit structured JSON output")
    ms_subs = p_ms.add_subparsers(dest="milestone_action", metavar="<action>")
    p_ms_distill = ms_subs.add_parser(
        "distill",
        help="write STATE.md, DELTA-m<M>.md, and state/snapshot-open.json atomically",
    )
    p_ms_distill.add_argument("milestone", metavar="M", help="milestone identifier (for example 4)")
    p_ms_distill.add_argument("--repo", default=None, metavar="DIR", help="product repository root")
    p_ms_distill.add_argument("--db", default=None, metavar="FILE", help="state.db path")
    p_ms_distill.add_argument("--out-dir", default=None, metavar="DIR", help="output directory override")
    p_ms_distill.add_argument(
        "--item", action="append", dest="items", default=None, metavar="TEXT",
        help="delta item text carrying <key>:R<n>.<k> or [non-spec] (repeatable)",
    )
    p_ms_distill.add_argument(
        "--items-file", default=None, metavar="FILE",
        help="JSON file holding an array of delta items",
    )
    p_ms_distill.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                              help="emit structured JSON output")

    p_ho = subs.add_parser(
        "holdouts",
        help=HARNESS_ONLY_SUMMARIES["holdouts"],
        description="Run blind post-build holdout features in a registered target checkout.",
    )
    p_ho.add_argument("--json", action="store_true", help="emit structured JSON output")
    ho_subs = p_ho.add_subparsers(dest="holdouts_action", metavar="<action>")
    p_ho_run = ho_subs.add_parser(
        "run",
        help="execute holdouts/<target>/*.feature and report counts and failed tags only",
    )
    p_ho_run.add_argument("target", metavar="TARGET", help="registered holdout target name")
    p_ho_run.add_argument("--repo", default=None, metavar="DIR", help="product repository root")
    p_ho_run.add_argument("--db", default=None, metavar="FILE", help="state.db path")
    p_ho_run.add_argument("--retries", type=int, default=0, metavar="N",
                          help="automatic retries on failure (capped at 1)")
    p_ho_run.add_argument("--gherkin-run", default=None, metavar="PATH",
                          help="explicit gherkin-run script path")
    p_ho_run.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                          help="emit structured JSON output")

    for alias in EXEC_ALIASES:  # row mh1b R2: every word after the verb goes to the target
        p_alias = subs.add_parser(alias, help=HARNESS_ONLY_SUMMARIES[alias], add_help=False)
        p_alias.add_argument("words", nargs=argparse.REMAINDER, metavar="ARGS")

    p_work = subs.add_parser("work", help=HARNESS_ONLY_SUMMARIES["work"])
    p_work.add_argument("--json", action="store_true", default=False)
    wsubs = p_work.add_subparsers(dest="work_cmd", metavar="<subcommand>")
    p_wimp = wsubs.add_parser("import-rows", help="import clean historical rows and findings into state.db")
    p_wimp.add_argument("root", nargs="?", default=None)
    p_wimp.add_argument("--db", default=None)
    p_wimp.add_argument("--records-repo", default=None)
    p_wimp.add_argument("--dry-run", action="store_true", default=False,
                        help="run the import into a copy of the store and write nothing")
    p_wimp.add_argument("--replay", action="store_true", default=False,
                        help="import, export, restore and import again in throwaway stores")
    p_wimp.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    for wsub in ("list", "status"):
        p_wls = wsubs.add_parser(wsub, help="show SQLite work items joined with live worktrees and gate_jobs")
        p_wls.add_argument("--all", action="store_true", default=False)
        p_wls.add_argument("--status", default=None,
                           help=argparse.SUPPRESS if wsub == "status" else None)
        p_wls.add_argument("--repo", default=None)
        p_wls.add_argument("--repo-dir", action="append", dest="repo_dirs", default=None)
        p_wls.add_argument("--db", default=None)
        p_wls.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        if wsub == "status":
            for flag, words in (("--handbacks", "the hand-backs that wait for a ruling"),
                                ("--lines", "the landing line of each ready row"),
                                ("--check", "exit 1 where a row's records contradict git"),
                                ("--closed", "with --json, the closed rows too")):
                p_wls.add_argument(flag, action="store_true", default=False, help=words)
    p_wshow = wsubs.add_parser("show", help="inspect one work item by key")
    p_wshow.add_argument("key")
    p_wshow.add_argument("--repo", default=None)
    p_wshow.add_argument("--repo-dir", action="append", dest="repo_dirs", default=None)
    p_wshow.add_argument("--db", default=None)
    p_wshow.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    p_word = wsubs.add_parser("order", help="print the build order the store holds")
    p_word.add_argument("--markdown", action="store_true", default=False,
                        help="print it as HANDOFF.md's table")
    p_word.add_argument("--repo", default=None)
    p_word.add_argument("--db", default=None)
    p_word.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    p_wclose = wsubs.add_parser("close", help="close a work item and record UTC closed_at")
    p_wclose.add_argument("key")
    p_wclose.add_argument("--status", default="closed")
    p_wclose.add_argument("--repo", default=None)
    p_wclose.add_argument("--db", default=None)
    p_wclose.add_argument("--json", action="store_true", default=argparse.SUPPRESS)

    p_find = subs.add_parser("findings", help=HARNESS_ONLY_SUMMARIES["findings"])
    p_find.add_argument("--json", action="store_true", default=False)
    fsubs = p_find.add_subparsers(dest="findings_cmd", metavar="<subcommand>")
    p_fls = fsubs.add_parser("list", help="list findings in backlog-compatible JSON or screen format")
    p_fls.add_argument("--repo", default=None)
    p_fls.add_argument("--level", default=None)
    p_fls.add_argument("--status", default=None)
    p_fls.add_argument("--all", action="store_true", default=False)
    p_fls.add_argument("--db", default=None)
    p_fls.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    p_flvl = fsubs.add_parser("level", help="update finding severity level (S1..S4) with guardrails")
    p_flvl.add_argument("finding_id")
    p_flvl.add_argument("level")
    p_flvl.add_argument("--reason", required=True)
    p_flvl.add_argument("--reproducer", default=None)
    p_flvl.add_argument("--planned", type=int, default=None)
    p_flvl.add_argument("--repo", default=None)
    p_flvl.add_argument("--db", default=None)
    p_flvl.add_argument("--json", action="store_true", default=argparse.SUPPRESS)

    p_state = subs.add_parser("state", help=HARNESS_ONLY_SUMMARIES["state"])
    p_state.add_argument("--json", action="store_true", default=False)
    ssubs = p_state.add_subparsers(dest="state_cmd", metavar="<subcommand>")
    p_sexp = ssubs.add_parser("export", help="export deterministic state/snapshot-open.json")
    p_sexp.add_argument("product_repo", nargs="?", default=None)
    p_sexp.add_argument("--db", default=None)
    p_sexp.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    p_simp = ssubs.add_parser("import", help="restore state/snapshot-open.json into the store; reopens nothing")
    p_simp.add_argument("product_repo", nargs="?", default=None)
    p_simp.add_argument("--records-repo", default=None,
                        help="the product repository's records name (default: its folder's name)")
    p_simp.add_argument("--db", default=None)
    p_simp.add_argument("--json", action="store_true", default=argparse.SUPPRESS)

    p_sbak = ssubs.add_parser("backup", help="write the whole store, every product's records, to a new file outside git")
    p_sbak.add_argument("dest")
    p_sbak.add_argument("--db", default=None)
    p_sbak.add_argument("--json", action="store_true", default=argparse.SUPPRESS)

    p_repo = subs.add_parser("repo", help=HARNESS_ONLY_SUMMARIES["repo"])
    p_repo.add_argument("--json", action="store_true", default=False)
    rsubs = p_repo.add_subparsers(dest="repo_cmd", metavar="<subcommand>")
    p_rls = rsubs.add_parser("list", help="list deduplicated repositories with posture and lease status")
    p_rls.add_argument("paths", nargs="*")
    p_rls.add_argument("--product-repo", action="append", dest="product_repos", default=None)
    p_rls.add_argument("--db", default=None)
    p_rls.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    p_rst = rsubs.add_parser("status", help="check posture, Draft 155 instruction files, leases, and cleanliness")
    p_rst.add_argument("path", nargs="?", default=None)
    p_rst.add_argument("--product-repo", action="append", dest="product_repos", default=None)
    p_rst.add_argument("--db", default=None)
    p_rst.add_argument("--json", action="store_true", default=argparse.SUPPRESS)

    p_tgt = subs.add_parser("target", help=HARNESS_ONLY_SUMMARIES["target"])
    p_tgt.add_argument("--json", action="store_true", default=False)
    tsubs = p_tgt.add_subparsers(dest="target_cmd", metavar="<subcommand>")
    p_tadd = tsubs.add_parser("add", help="register an external target stub under <product-repo>/targets/<name>/")
    p_tadd.add_argument("name")
    p_tadd.add_argument("checkout_path")
    p_tadd.add_argument("--product-repo", default=None)
    p_tadd.add_argument("--branch-policy", default="pr")
    p_tadd.add_argument("--worktree", default="required")
    p_tadd.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    p_tst = tsubs.add_parser("status", help="verify external target stubs and checkouts")
    p_tst.add_argument("name", nargs="?", default=None)
    p_tst.add_argument("--product-repo", default=None)
    p_tst.add_argument("--json", action="store_true", default=argparse.SUPPRESS)

    p_srch = subs.add_parser("search", help=HARNESS_ONLY_SUMMARIES["search"])
    p_srch.add_argument("query", nargs="*")
    p_srch.add_argument("--repo", default=None)
    p_srch.add_argument("--records-repo", default=None)
    p_srch.add_argument("--db", default=None)
    p_srch.add_argument("--markdown", action="store_true", default=False)
    p_srch.add_argument("--reindex", action="store_true", default=False)
    p_srch.add_argument("--limit", type=int, default=20)
    p_srch.add_argument("--json", action="store_true", default=False)

    p_desc = subs.add_parser("describe", help=SUITE_VERB_SUMMARIES["describe"])
    p_desc.add_argument("words", nargs="*")
    p_desc.add_argument("--json", action="store_true")

    return parser


def _first_positional(argv):
    for arg in argv:
        if arg == "--":
            break
        if not arg.startswith("-") or arg == "-":
            return arg
    return None


def _insert_passthrough_separator(argv):
    """For `session` (`start`) and `run-bounded`, put `--` before the first host/command word.

    So `agentik harness session --mode plan` passes `--mode plan` to the host CLI rather
    than failing as an unknown wrapper option.
    """
    sess_own = (
        {"--auto-rotate", "--headless", "--exec", "--harness-help", "--park", "-h", "--help"},
        {"--driver", "--host", "--session-style", "--handover", "--charter", "--quiet-seconds", "--max-rotations", "--agy", "--profile", "-m", "--model", "-i", "--prompt"},
    )
    own = {
        "session": sess_own,
        "start": sess_own,
        "run-bounded": ({"-h", "--help"},
                        {"--max-bytes", "--head", "--tail", "--label", "--conversation-id"}),
    }
    try:
        idx = argv.index(_first_positional(argv))
    except ValueError:
        return argv
    verb = argv[idx]
    if verb not in own or "--" in argv[idx + 1:]:
        return argv
    bare, valued = own[verb]
    i = idx + 1
    while i < len(argv):
        word = argv[i]
        if word in bare:
            i += 1
        elif word in valued:
            i += 2
        elif any(word.startswith(v + "=") for v in valued):
            i += 1
        else:
            break
    if i >= len(argv):
        return argv
    return argv[:i] + ["--"] + argv[i:]


def main(argv=None, out=None, err=None, env=None):
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    if argv is None:
        with contextlib.suppress(ImportError):
            import agentik_install
            agentik_install.restore_parent_env()
        argv = sys.argv[1:]
    argv = list(argv)
    env_map = os.environ if env is None else env

    split = _alias_split(argv)
    if split is not None:  # row mh1b R2: before the global flags are read, so all pass through
        before, verb, after = split
        if before:  # review 1 F1: a harness flag before the verb is refused, never passed or read
            tool, words = EXEC_ALIASES[verb]
            moved = " ".join(shlex.quote(w) for w in ["agentik", "harness", verb] + before + after)
            t = make_term(out=out, err=err, env=env_map)
            why = ("%s goes after %s: every word after it reaches agentik %s"  # row hw1 n14: quoted
                   % (" ".join(shlex.quote(w) for w in before), verb, " ".join((tool,) + words)))
            if _first_positional(argv) == "help":  # row hw2 n12: the fix line keeps the help form
                moved = "agentik harness help %s" % verb
                why = ("%s is not read before help %s: it shows agentik %s --help"
                       % (" ".join(shlex.quote(w) for w in before), verb, " ".join((tool,) + words)))
            if "--json" in before:  # row hw1 n11: the suite's `agentik.usage/1` refusal object
                t.json({"schema": "agentik.usage/1", "ok": False,
                        "error": {"code": "usage", "message": why, "remedy": moved}})
                return 2
            return refuse(t, verb, why, fix=moved)
        ns = argparse.Namespace(verb=verb, words=after, _env=env, _alias_words=([], after),
                                _global_flags={})
        return VERBS[verb](ns, out, err)

    try:
        gflags, rest = term.parse_global_flags(argv, env=env_map)
    except ValueError as exc:
        t = make_term(out=out, err=err, env=env_map)
        return refuse(t, "harness", str(exc), fix="agentik harness help")

    # `help <harness-verb>` delegates to the harness parser's `--help`
    if len(rest) == 2 and rest[0] == "help" and rest[1] in HARNESS_ONLY_VERBS:
        rest = [rest[1], "--help"]

    first = _first_positional(rest)
    if first in ("session", "start", "run-bounded"):
        rest = _insert_passthrough_separator(rest)
    if first in HARNESS_ONLY_VERBS or first == "describe":
        if first == "describe" and rest[1:2] == ["sources"]:
            from agentik_suite import cli as suite_cli
            return suite_cli.main(argv, env=env, out=out, err=err)
        if gflags.get("plain") and gflags.get("json_mode"):
            t = make_term(out=out, err=err, env=env_map)
            return refuse(t, first, "--json and --plain name two surfaces: give one")
        if gflags.get("json_mode"):
            before_dd = rest[:rest.index("--")] if "--" in rest else rest
            if "--json" not in before_dd:
                v_idx = rest.index(first)
                rest = rest[:v_idx + 1] + ["--json"] + rest[v_idx + 1:]
        parser = build_parser()
        cap_out, cap_err = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(cap_out), contextlib.redirect_stderr(cap_err):
                args, extra = parser.parse_known_args(rest)
                if args.verb == "describe" and extra and not any(w.startswith("-") for w in extra):
                    args.words = list(args.words or []) + extra
                elif extra:
                    parser.error("unrecognized arguments: %s" % " ".join(extra))
        except SystemExit as exc:
            t = make_term(
                out=out,
                err=err,
                env=env_map,
                plain=gflags.get("plain", False),
                json_mode=gflags.get("json_mode", False),
                no_color=gflags.get("no_color", False),
                force_color=gflags.get("force_color", False),
                ascii_mode=gflags.get("ascii_mode", False),
                accessible=gflags.get("accessible", False),
            )
            if exc.code:
                msg = cap_err.getvalue().strip() or "invalid usage"
                last_ln = msg.splitlines()[-1] if msg else "invalid usage"
                fix_cmd = "agentik harness %s --help" % first
                if gflags.get("json_mode") and first in _I1_REFUSAL_SCHEMAS:
                    t.json({
                        "schema": _I1_REFUSAL_SCHEMAS[first],
                        "ok": False,
                        "error": {"code": "usage", "message": last_ln, "remedy": fix_cmd},
                    })
                    return 2
                return refuse(t, first, last_ln, fix=fix_cmd)
            htext = cap_out.getvalue()
            if htext:
                if "--version" in rest:
                    t.out.put(htext)
                else:
                    t.help_page(htext, version=VERSION, tool_name="agentik harness")
            return 0
        args._env = env
        args._global_flags = gflags
        return VERBS[args.verb](args, out, err)

    from agentik_suite import cli as suite_cli
    return suite_cli.main(argv, env=env, out=out, err=err)
