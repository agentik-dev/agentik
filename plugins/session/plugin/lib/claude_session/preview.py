"""Read-only evidence about the default supervised launch. Never probe a host."""
from __future__ import annotations

import os
import shutil
import stat
from dataclasses import dataclass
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
        return chain.nested_refusal(env) is not None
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
        # The launcher permits options such as --verbose in forwarded arguments.
        # In an automatic prompt or model that same word cannot serve as data.
        for field in ("prompt", "model"):
            value = run.get(field)
            if value and (value.startswith("-") or "\0" in value):
                return f"Set run.{field} to text without an initial dash or a NUL character."
        args = ["--model", run["model"]] if run.get("model") else []
        if chain.refusal([*args, run["prompt"]], env, where=False):
            return "Check run.prompt and run.model for a refused Claude argument."
    return None


def _prompt_points_elsewhere(run, answer, cwd, folder):
    """Only the shipped instruction has a known destination. Custom prose stays opaque."""
    if not run or run["prompt"].strip() != (
            f"Read the newest charter under {charter.DEFAULT_DIR} and act from its Next act."):
        return False
    default = records.folder(answer, charter.DEFAULT_DIR) or Path(cwd) / charter.DEFAULT_DIR
    if Path(folder) == Path(default):
        return False
    try:
        return not os.path.samefile(folder, default)
    except OSError:
        return True


@dataclass(frozen=True)
class CharterFacts:
    selected: str | None = None
    problem: str | None = None
    checkpoint_unavailable: bool = False
    outside_root: bool = False


@dataclass(frozen=True)
class LaunchFacts:
    """Only observations needed for a decision. Never retain prompt or brief contents."""
    host: str
    profile: str | None
    executable: str | None
    driver: str | None
    nested: bool
    starter: bool
    directory_configured: bool
    prompt_problem: str | None
    restart_enabled: bool | None
    charter: CharterFacts
    private: bool
    brief_problem: str | None
    hooks: str
    policy: str
    executable_overridden: bool = False
    restart_hold: str | None = None
    prompt_sent: bool = False       # to Harness, for agy and Auggie, whose charter it reads


def _charter_facts(host, cwd, directory, run, prompt_withheld):
    answer = records.answer(cwd)
    state = records.state(answer)
    if state in ("unset", "broken"):
        return CharterFacts(problem=f"Resolve records ({state}) before choosing a charter.")
    if not isinstance(directory, str) or "\0" in directory:
        return CharterFacts(checkpoint_unavailable=True, problem=(
            "Set session.charter to a mapping with a directory path in session.charter.dir."))
    if state == "out" and host == "codex":
        return CharterFacts(checkpoint_unavailable=True, problem=(
            "Codex checkpointing needs a charter committed in this checkout."))
    if host == "codex" and not charter.codex_directory(cwd, directory):
        return CharterFacts(checkpoint_unavailable=True, problem=(
            "Choose a repository-relative charter directory without symbolic links."))
    folder = records.folder(answer, directory) if state == "out" else Path(cwd) / directory
    note = charter.newest(folder)
    if note is None:
        return CharterFacts(problem="No charter found. Check agentik session charter show .")
    if prompt_withheld:
        return CharterFacts(problem="Start in the Git checkout with the configured charter folder. "
                                    "Claude would start here without the automatic prompt.")
    if _prompt_points_elsewhere(run, answer, cwd, folder):
        return CharterFacts(problem="Align run.prompt with session.charter.dir. The default prompt names "
                                    f"{charter.DEFAULT_DIR}.")
    if note.is_symlink():
        return CharterFacts(problem="Choose a regular charter file instead of a symbolic link.")
    try:
        item = charter.read(cwd, note, strict_utf8=True, action_only=True)
    except UnicodeDecodeError:
        return CharterFacts(problem="Save the selected charter as UTF-8 before starting.")
    except (OSError, ValueError):
        return CharterFacts(problem="Cannot read the selected charter.")
    problem = None
    if item["closed"] or item["refusals"]:
        problem = "Check the selected charter and its Next act before starting."
    elif not item["next_act"]:
        problem = "Add an instruction under Next act outside checklists and examples."
    at_root = True
    if host == "codex" and item["file"]:
        from . import resume
        try:
            top = resume._git(cwd, "rev-parse", "--show-toplevel")
            at_root = os.path.samefile(top, cwd)
        except (OSError, ValueError):
            at_root = False
    return CharterFacts(item["file"], problem, outside_root=not at_root)


def _restart_hold(host, cwd, env, guards):
    """Snapshot the default chain without acquiring its lock or reserving a restart."""
    from . import chain, codex_chain, resolver
    key = (codex_chain.LEDGER_PREFIX + codex_chain.default_name(cwd, env)
           if host == "codex" else chain.default_name(cwd, env))
    fx = chain.Effects()
    budget = chain.RestartBudget(fx, resolver.state_dir(env), key)
    used = budget.read(guards, fx.now(), initial=True)
    if used is None:
        return "ledger"
    return "cap" if used >= budget.limit else None


def inspect(host, cwd, env, profile, directory, starter, *, run=None, brief=None,
            prompt_withheld=False, no_input=False, prompt_sent=False):
    delegated = host in ("agy", "auggie")
    search = env.get("PATH", os.defpath)
    override = None
    if delegated:
        search = os.pathsep.join([search, str(Path.home() / ".local/bin")])
        override = env.get(host.upper() + "_BIN")
    binary = shutil.which(override or host, path=search)
    driver = shutil.which("agentik-harness", path=search) if delegated else None
    nested = _nested(host, env)
    problem = enabled = brief_problem = hold = None
    selection = CharterFacts()
    if brief is not None:
        from . import assignment
        try:
            assignment.read_brief(brief)
        except assignment.Refused as exc:
            brief_problem = str(exc)
    elif not delegated:
        if not starter:
            from . import chain, resolver
            problem = _prompt_problem(host, cwd, env, run) if run else None
            try:
                # Preview describes the next foreground launch, even with JSON redirected.
                guards = chain.run_guards(cwd, env, {}, manual=not no_input)
                enabled = guards["cap"] != 0
                if enabled and not nested:
                    hold = _restart_hold(host, cwd, env, guards)
            except resolver.ResolveError:
                enabled = None
    if brief is None and (prompt_sent or not delegated):
        selection = _charter_facts(host, cwd, directory, run, prompt_withheld)
    hooks = policy = "unknown"
    if host == "codex":
        folder = codex_record.home(env)
        hooks = _file_state(folder / "hooks.json")
        policy = _file_state(folder / "rules/agentik.rules")
    return decide(LaunchFacts(
        host=host, profile=profile, executable=binary, driver=driver, nested=nested,
        starter=starter, directory_configured=directory is not None,
        prompt_problem=problem, restart_enabled=enabled, restart_hold=hold, charter=selection,
        private=brief is not None, brief_problem=brief_problem, hooks=hooks, policy=policy,
        executable_overridden=bool(override), prompt_sent=prompt_sent))


def decide(facts: LaunchFacts) -> dict:
    """Build a fresh preview from observations alone, in the order a user can act on them."""
    host = facts.host
    delegated = host in ("agy", "auggie")
    blockers = []
    if facts.nested:
        blockers.append("Inside an agent session. Start from a plain terminal.")
    if delegated and not facts.driver:
        blockers.append("Install agentik-harness or check PATH.")
    if not facts.executable:
        if delegated and facts.executable_overridden:
            blockers.append(f"Correct {host.upper()}_BIN or unset it to find {host} on PATH.")
        else:
            blockers.append(f"Check the {host} executable and PATH.")
    rotation = "delegated" if delegated else "checkpoint"
    if facts.starter:
        rotation = "disabled"
        if facts.directory_configured:
            blockers.append("Run agentik session setup to select a restarting profile.")
    elif not delegated and not facts.private:
        if facts.prompt_problem:
            blockers.append(facts.prompt_problem)
        if facts.restart_enabled is False:
            rotation = "disabled"
            blockers.append("Automatic restarts are disabled. Review respawn.cap before continuing.")
        elif facts.restart_enabled is None:
            rotation = "unknown"
            blockers.append("Check the Session restart settings for this profile.")
        elif facts.restart_hold == "ledger":
            rotation = "disabled"
            blockers.append("Check the unreadable Session ledger before relying on automatic restarts.")
        elif facts.restart_hold == "cap":
            rotation = "disabled"
            blockers.append("The restart cap is spent. Check the last 24 hours with agentik session report --chains.")
    selected = None
    if facts.private:
        if facts.brief_problem is not None:
            blockers.insert(0, facts.brief_problem)
        blockers.append("Private launches are disabled. No queue task will be selected.")
    elif not delegated:
        selected = facts.charter.selected
        if facts.charter.problem:
            blockers.append(facts.charter.problem)
        if facts.charter.checkpoint_unavailable or facts.charter.outside_root:
            rotation = "disabled"
        if facts.charter.outside_root:
            blockers.append("Start Codex at the repository root to enable checkpointing.")
    sent = delegated and facts.prompt_sent and not facts.private
    if sent:                        # Harness starts all the same, so a problem blocks nothing
        selected = facts.charter.selected
    follow = (facts.charter.problem if sent and facts.charter.problem else
              "Check the installed Harness driver and its rotation settings." if delegated else
              "Run agentik session doctor --host codex --json and review hook trust." if host == "codex"
              else "Review the charter and check agentik session doctor.")
    protections = {"trust": "unknown", "observed": "unknown"}
    if host == "codex":
        protections.update(hooks=facts.hooks, policy=facts.policy)
    report = {
        "schema": "agentik.session.preview/1", "host": host,
        "readiness": "blocked" if blockers else "unknown",
        "next": blockers[0] if blockers else follow, "executable": facts.executable,
        "session_version": SEMVER, "protections": protections,
        "driver_version": "unknown" if delegated else SEMVER,
        "driver": facts.driver if delegated else "session",
        "profile": "starter" if facts.starter else facts.profile,
        "source": "driver" if delegated and not sent else "charter", "charter": selected,
        "rotation": rotation, "guards": "unknown", "runtime": "unknown", "blockers": blockers,
    }
    if facts.private:
        report.update(source="brief", rotation="disabled", on_finish="pause",
                      input_valid=facts.brief_problem is None, launch_supported=False,
                      correlation="unknown", driver_validation="unknown", checkpoint="unavailable")
    return report
