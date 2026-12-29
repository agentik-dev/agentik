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


def inspect(host, cwd, env, profile, directory, starter, *, brief=None):
    delegated = host in ("agy", "auggie")
    search = env.get("PATH", os.defpath)
    program = host
    if delegated:
        search = os.pathsep.join([search, str(Path.home() / ".local/bin")])
        program = env.get(host.upper() + "_BIN") or host
    binary = shutil.which(program, path=search)
    driver = shutil.which("agentik-harness", path=search) if delegated else None
    blockers = []
    if delegated and not driver:
        blockers.append("Install agentik-harness or check PATH.")
    if not binary:
        blockers.append(f"Check the {host} executable and PATH.")
    if starter:
        blockers.append("Run agentik session setup to select a restarting profile.")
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
            blockers.append("Codex checkpointing needs a charter committed in this checkout.")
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
    follow = ("Check the installed Harness driver and its rotation settings." if delegated else
              "Run agentik session doctor --host codex --json and review hook trust." if host == "codex"
              else "Review the charter and check agentik session doctor.")
    protections = {"trust": "unknown", "observed": "unknown"}
    if host == "codex":
        folder = codex_record.home(env)
        protections.update(hooks=_file_state(folder / "hooks.json"),
                           policy=_file_state(folder / "rules/agentik.rules"))
    report = {"schema": "agentik.session.preview/1", "host": host, "executable": binary,
            "session_version": SEMVER, "protections": protections,
            "driver_version": "unknown" if delegated else SEMVER,
            "driver": driver if delegated else "session", "profile": "starter" if starter else profile,
            "source": "driver" if delegated else "charter", "charter": selected,
            "rotation": "delegated" if delegated else "disabled" if starter else "checkpoint",
            "guards": "unknown", "runtime": "unknown", "blockers": blockers,
            "next": blockers[0] if blockers else follow}
    if brief is not None:
        report.update(source="brief", rotation="disabled", on_finish="pause",
                      input_valid=valid, launch_supported=False, correlation="unknown",
                      driver_validation="unknown", checkpoint="unavailable")
    return report
