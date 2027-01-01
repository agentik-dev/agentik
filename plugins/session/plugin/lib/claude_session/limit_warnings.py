"""Advisory charter checks. No missing evidence is a refusal or a release."""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

from agentik_core import continuity

from . import charter, records, rules


def _answer(args, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return {}
    try:
        run = subprocess.run(["agentik", *args, "--json"], capture_output=True,
                             stdin=subprocess.DEVNULL, timeout=remaining)
        doc = json.loads(run.stdout) if run.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError, RecursionError):
        return {}
    return doc if isinstance(doc, dict) and doc.get("ok") is True else {}


def order(root):
    """Use the records repository's order only. Both calls share five seconds."""
    root = Path(root).resolve()
    deadline = time.monotonic() + 5
    data = _answer(["work", "order", "--repo", root.name], deadline)
    steps = data.get("steps")
    if (data.get("schema") == "agentik.work.order/1" and data.get("records_repo") == root.name
            and isinstance(steps, list) and steps):
        return steps
    # The backlog and row commands share a provider and schema namespace.
    from .schedule import ROWS_TOOL
    provider = ROWS_TOOL.removeprefix("agentik-")
    data = _answer([provider, "backlog", str(root)], deadline)
    repos = data.get("repos")
    if data.get("schema") == f"agentik.{provider}.backlog/1" and isinstance(repos, list):
        for repo in repos:
            if (isinstance(repo, dict) and repo.get("repo") == str(root) and repo.get("order")
                    and isinstance(repo.get("steps"), list)):
                return repo["steps"]
    return []


def stopped(raw, root):
    text = raw.decode("utf-8", "replace")
    act = charter.next_act_line(text) or ""
    if not re.match(r"^(STALLED|WAITING|STOPPED)(?:[:.\s]|$)", act):
        return []
    if charter._table(text.splitlines()).get("goal", "").startswith("BOUNDED:"):
        return []
    scopes = set()
    broad = []
    for _, line in charter.limits(raw) or []:
        try:
            _, scope = charter.limit_fields(line)
        except ValueError:
            continue
        scopes.add(scope)
        if scope.startswith("repo "):
            broad.append(line)
    ready = []
    answer = records.answer(root)
    if records.state(answer) in ("broken", "unset"):
        return []
    for step in order((answer or {}).get("records") or root):
        if not isinstance(step, dict):
            continue
        number, state = step.get("n"), step.get("state")
        if (type(number) is int and number > 0 and step.get("level") in ("S1", "S2", "S3")
                and isinstance(state, dict) and state.get("word") == "open"
                and not step.get("done") and f"row {number}" not in scopes):
            ready.append(str(number))
    if not ready:
        return []
    warning = f"Next act stops beside {len(ready)} open rows including " + ", ".join(ready[:3])
    return [" ".join([warning, *broad])]


def _previous(folder, name, rev, latest, raw):
    if latest and latest[2] != raw:
        return latest
    if latest:
        rev, change = continuity._before_last_change(folder, rev, name)
        if not rev:
            return None
        prior = continuity._snapshot(folder, rev, name)
        if prior:
            return prior
        removed = continuity._rolled_from(folder, rev, change, name)
        if removed:
            return continuity._snapshot(folder, rev, removed)
    candidate = continuity._snapshot(folder, rev, name, fallback=True)
    if not candidate:
        return None
    group, key = continuity._key(Path(name))
    if continuity._key(Path(candidate[0]))[1] >= key:
        return None
    # Two open siblings give no reliable predecessor without a chain pin.
    entries = continuity._git(folder, "ls-tree", "-z", "--name-only", rev, "--", ".")
    others = [os.fsdecode(p) for p in entries.split(b"\0") if p]
    siblings = [p for p in others if continuity._NAME.fullmatch(p)
                and continuity._key(Path(p))[0] == group and p != candidate[0]]
    if len(siblings) > 32:
        return None
    for sibling in siblings:
        prior = continuity._snapshot(folder, rev, sibling)
        if prior and not any(line.startswith(charter.EXIT_MARK.encode()) for line in prior[2].splitlines()):
            return None
    return candidate


def dropped(path, raw, pin):
    path = Path(path).absolute()
    if not continuity._NAME.fullmatch(path.name):
        return []
    folder = path.parent
    rev = continuity.head(folder)
    if not rev:
        return []
    latest = continuity._snapshot(folder, rev, path.name)
    if pin:
        sha, name, blob = pin
        if (not continuity._SHA.fullmatch(sha) or not continuity._NAME.fullmatch(name)
                or continuity._key(Path(name))[0] != continuity._key(Path(path.name))[0]):
            return []
        source = continuity._snapshot(folder, sha, name)
        if not source or source[1] != blob:
            return []
        sources = [source, latest]
    else:
        sources = [_previous(folder, path.name, rev, latest, raw)]
    held = {line for _, line in charter.limits(raw) or []}
    ended = set()
    for part in charter._sections(raw, "## Handover"):
        for _, line in part:
            match = re.fullmatch(r"- limit ended: ([^;]+); (.*\S)\s*", line)
            if match:
                ended.add(match[1].strip())
    result = []
    for prior in sources:
        if prior:
            for _, line in charter.limits(prior[2]) or []:
                if line not in held and line.partition(";")[0].removeprefix("- ").strip() not in ended:
                    result.append("Limits dropped without an ending record: " + line)
                    held.add(line)
    return result


def _pin(root, path):
    if not os.environ.get("AGENTIK_HANDOFF"):
        return None
    from . import codex_chain, resolver, resume
    env = os.environ
    name = env.get("AGENTIK_CHAIN") or env.get(codex_chain.CHAIN_VAR)
    folder = resume.home(resolver.state_dir(env), name)
    gen = int(env["AGENTIK_CHAIN_GEN"])
    launch = codex_chain._launch(folder, gen, root)
    directory = launch["charter_dir"]
    if (Path(env["AGENTIK_HANDOFF"]) != codex_chain.handoff_path(folder, gen - 1)
            or Path(path).resolve().parent != (Path(root) / directory).resolve()):
        raise ValueError("unrelated handoff")
    return resume.predecessor(folder, gen, directory, launch.get("base"))[0]


def advise(path, raw, section, root):
    if not rules.parts(section)[0]["enabled"]:
        return []
    warnings = []
    try:
        warnings.extend(dropped(path, raw, _pin(root, path)))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        pass
    try:
        warnings.extend(stopped(raw, root))
    except (OSError, ValueError, RuntimeError):
        pass
    return warnings
