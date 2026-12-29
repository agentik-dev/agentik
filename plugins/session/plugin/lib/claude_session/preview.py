"""Read-only evidence about the default supervised launch. Never probe a host."""
from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

from . import SEMVER, charter, codex_record, records


def _file_state(path):
    """Presence is observable without loading a rule, reading a hook or running a driver."""
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unknown"
    return "present" if stat.S_ISREG(mode) else "unknown"


def delegated_inside_session(env):
    """The delegated launcher and its preview must refuse the same nested starts."""
    from . import codex_chain
    marks = ("AGENTIK_CHAIN", "AGENTIK_SUPERVISOR_PID", "AGENTIK_LAUNCH_ID",
             "AGENTIK_SESSION_ID", "AGENTIK_INTERACTIVE_WRAPPER", "AGENTIK_AUGGIE_LAUNCH",
             "ANTIGRAVITY_CONVERSATION_ID", "AUGGIE_SESSION_ID", "AUGMENT_SESSION_ID")
    return bool(codex_chain.marks(env) or any(env.get(key) for key in marks)
                or env.get("AGENTIK_ROLE") not in (None, "", "driver"))


def _nested(host, env):
    from . import chain, codex_chain
    if host == "claude":
        # With no arguments and a known executable, only session checks remain.
        return chain.refusal([], env) is not None
    if host == "codex":
        return bool(codex_chain.marks(env))
    return delegated_inside_session(env)


def _prompt_problem(host, cwd, env, run):
    """Check automatic arguments without returning any part of the configured prompt."""
    from . import chain, codex_chain
    if host == "codex":
        text = codex_chain.prompt(run["prompt"])
        tag = codex_chain.tag(codex_chain.default_name(cwd, env))
        if "\0" in text or len(text) + 1 + len(tag) > codex_chain.PROMPT_MAX:
            return (f"Check run.prompt for NUL characters or shorten it. The Codex prompt "
                    f"including launch instructions must fit {codex_chain.PROMPT_MAX} characters.")
    elif host == "claude":
        args = ["--model", run["model"]] if run.get("model") else []
        if chain.refusal([*args, run["prompt"]], env, where=False):
            return "Check run.prompt and run.model for a refused Claude argument."
    return None


def _codex_directory(cwd, directory):
    """The checkpoint reader requires a repository-relative path without links."""
    try:
        root = Path(cwd).resolve()
        folder = root / directory
        return (not Path(directory).is_absolute() and folder.resolve() == folder
                and folder.is_relative_to(root))
    except (OSError, RuntimeError, ValueError):
        return False


def inspect(host, cwd, env, profile, directory, starter, *, run=None, brief=None):
    delegated = host in ("agy", "auggie")
    search = env.get("PATH", os.defpath)
    program = host
    if delegated:
        search = os.pathsep.join([search, str(Path.home() / ".local/bin")])
        program = env.get(host.upper() + "_BIN") or host
    binary = shutil.which(program, path=search)
    driver = shutil.which("agentik-harness", path=search) if delegated else None
    blockers = []
    if binary and _nested(host, env):
        blockers.append("Inside an agent session. Start from a plain terminal.")
    if delegated and not driver:
        blockers.append("Install agentik-harness or check PATH.")
    if not binary:
        blockers.append(f"Check the {host} executable and PATH.")
    rotation = "delegated" if delegated else "checkpoint"
    if starter:
        rotation = "disabled"
        blockers.append("Run agentik session setup to select a restarting profile.")
    elif not delegated and brief is None:
        from . import chain, resolver
        problem = _prompt_problem(host, cwd, env, run) if run else None
        if problem:
            blockers.append(problem)
        try:
            if chain.guards(cwd, env, {})["cap"] == 0:
                rotation = "disabled"
                blockers.append("Automatic restarts are disabled. Review respawn.cap before continuing.")
        except resolver.ResolveError:
            rotation = "unknown"
            blockers.append("Check the Session restart settings for this profile.")
    selected = None
    if brief is not None:
        from . import assignment
        try:
            assignment.read_brief(brief)
            valid = True
        except assignment.Refused as exc:
            valid = False
            blockers.insert(0, str(exc))
        blockers.append("Private launches are disabled. No queue task will be selected.")
    elif not delegated:
        answer = records.answer(cwd)
        state = records.state(answer)
        if state in ("unset", "broken"):
            blockers.append(f"Resolve records ({state}) before choosing a charter.")
        elif state == "out" and host == "codex":
            rotation = "disabled"
            blockers.append("Codex checkpointing needs a charter committed in this checkout.")
        elif host == "codex" and not _codex_directory(cwd, directory):
            rotation = "disabled"
            blockers.append("Choose a repository-relative charter directory without symbolic links.")
        else:
            folder = records.folder(answer, directory) if state == "out" else Path(cwd) / directory
            note = charter.newest(folder)
            if note is None:
                blockers.append("No charter found. Check agentik session charter show .")
            elif note.is_symlink():
                blockers.append("Choose a regular charter file instead of a symbolic link.")
            else:
                try:
                    item = charter.read(cwd, note)
                    selected = item["file"]
                    if item["closed"] or item["refusals"] or not item["next_act"]:
                        blockers.append("Check the selected charter and its Next act before starting.")
                except (OSError, ValueError):
                    blockers.append("Cannot read the selected charter.")
        if host == "codex" and selected:
            # The first interactive launch can work where checkpoint cannot.
            from . import resume
            try:
                top = resume._git(cwd, "rev-parse", "--show-toplevel")
                at_root = os.path.samefile(top, cwd)
            except (OSError, ValueError):
                at_root = False
            if not at_root:
                rotation = "disabled"
                blockers.append("Start Codex at the repository root to enable checkpointing.")
    follow = ("Check the installed Harness driver and its rotation settings." if delegated else
              "Run agentik session doctor --host codex --json and review hook trust." if host == "codex"
              else "Review the charter and check agentik session doctor.")
    protections = {"trust": "unknown", "observed": "unknown"}
    if host == "codex":
        folder = codex_record.home(env)
        protections.update(hooks=_file_state(folder / "hooks.json"),
                           policy=_file_state(folder / "rules/agentik.rules"))
    report = {"schema": "agentik.session.preview/1", "host": host,
            "readiness": "blocked" if blockers else "unknown",
            "next": blockers[0] if blockers else follow, "executable": binary,
            "session_version": SEMVER, "protections": protections,
            "driver_version": "unknown" if delegated else SEMVER,
            "driver": driver if delegated else "session", "profile": "starter" if starter else profile,
            "source": "driver" if delegated else "charter", "charter": selected,
            "rotation": rotation,
            "guards": "unknown", "runtime": "unknown", "blockers": blockers}
    if brief is not None:
        report.update(source="brief", rotation="disabled", on_finish="pause",
                      input_valid=valid, launch_supported=False, correlation="unknown",
                      driver_validation="unknown", checkpoint="unavailable")
    return report
