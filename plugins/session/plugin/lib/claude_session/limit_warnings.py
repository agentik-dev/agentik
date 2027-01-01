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


def goal(text):
    """The goal row of the charter's header alone: its lines before the first part heading,
    fenced examples left out, so a goal quoted in a task, a later table or an example is none."""
    hidden: set = set()
    for _ in continuity._items(text, hidden):
        pass
    header = []
    for n, line in enumerate(text.splitlines(), 1):
        if n in hidden:
            continue
        if re.match(r"^ {0,3}##(?:[ \t]|$)", line):
            break
        header.append(line)
    return charter._table(header).get("goal", "")


def stopped(raw, root):
    """Row 263 L3.3: the Next act stops beside open work. The act is the one inspection
    selects, behind the restart marker and past checklists and examples."""
    text = raw.decode("utf-8", "replace")
    act = next(charter.instructions(continuity.prose(text)), None) or ""
    if not re.match(r"^(STALLED|WAITING|STOPPED)(?:[:.\s]|$)", act):
        return []
    if goal(text).startswith("BOUNDED:"):
        return []
    held = charter.limits(raw)
    if held is None:               # design L1: a charter without the part warns nothing
        return []
    scopes = set()
    broad = []
    for _, line in held:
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
    noun = "row" if len(ready) == 1 else "rows"                 # n862: one row, one noun
    warning = f"Next act stops beside {len(ready)} open {noun} including " + ", ".join(ready[:3])
    return [" ".join([warning, *broad])]


def _previous(folder, name, rev, latest, raw):
    """The ordinary history lookup, where no chain pins the predecessor. A fixed name (not
    `<date>-<n>.md`) reads its own path alone, never another root document."""
    dated = continuity._NAME.fullmatch(name)
    if latest and latest[2] != raw:
        return latest
    if latest:
        rev, change = continuity._before_last_change(folder, rev, name)
        if not rev:
            return None
        prior = continuity._snapshot(folder, rev, name)
        if prior:
            return prior
        removed = continuity._rolled_from(folder, rev, change, name) if dated else None
        if removed:
            return continuity._snapshot(folder, rev, removed)
    if not dated:
        return None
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


ENDED = "- limit ended: "


def ending(line: str):
    """B2: `(restriction, scope)` of a Handover line `- limit ended: <what>; <evidence>` (scope
    None) or `- limit ended: <what>; covers <scope>; <evidence>`; None without evidence."""
    line = line.rstrip()
    if not line.startswith(ENDED):
        return None
    what, *rest = line[len(ENDED):].split(";")
    scope = None
    if rest and re.match(r"covers(?:\s|$)", rest[0].strip()):
        scope = rest.pop(0).strip()[len("covers"):].strip()
        if not scope:
            return None
    if not what.strip() or not ";".join(rest).strip():
        return None
    return what.strip(), scope


def endings(raw):
    """Every ending recorded in the charter's Handover."""
    return [found for part in charter._sections(raw, "## Handover") for _, line in part
            for found in (ending(line),) if found]


def _restriction(line):
    try:
        return charter.limit_fields(line)
    except ValueError:
        return line.partition(";")[0].removeprefix("- ").strip(), None


def _same_charter(name, selected):
    """A pin names the selected charter: the same fixed name, or a dated one of its group."""
    if not continuity._NAME.fullmatch(selected):
        return name == selected
    return (bool(continuity._NAME.fullmatch(name))
            and continuity._key(Path(name))[0] == continuity._key(Path(selected))[0])


def dropped(path, raw, pin):
    """Row 263 L3.2: each predecessor limit that is neither held nor ended. With a pin (the
    chain's predecessor handoff, or the launch's own commit on a first generation) both the
    pinned blob and the last commit of the selected file count; else the ordinary history."""
    path = Path(path).absolute()
    folder = path.parent
    rev = continuity.head(folder)
    if not rev:
        return []
    latest = continuity._snapshot(folder, rev, path.name)
    if pin:
        sha, name, blob = pin
        if not continuity._SHA.fullmatch(sha) or not _same_charter(name, path.name):
            return []
        source = continuity._snapshot(folder, sha, name)
        if not source or source[1] != blob:
            return []
        sources = [source, latest]
    else:
        sources = [_previous(folder, path.name, rev, latest, raw)]
    priors = []                    # B2: distinct prior lines across the pin and the last commit
    for prior in sources:
        for _, line in (charter.limits(prior[2]) or []) if prior else ():
            if line not in priors:
                priors.append(line)
    keyed = [(line, *_restriction(line)) for line in priors]
    excused = set()
    for what, scope in endings(raw):
        # A short ending ends a restriction that is unique; a scoped one names its line. An
        # ending that still matches several lines ends none of them.
        found = [line for line, name, covers in keyed
                 if name == what and (scope is None or covers == scope)]
        if len(found) == 1:
            excused.add(found[0])
    held = {line for _, line in charter.limits(raw) or []}
    return ["Limits dropped without an ending record: " + line
            for line in priors if line not in held and line not in excused]


def _launch_pin(folder, gen, root, path):
    """B1: before the first handoff, the launch's own commit of the selected file, or None
    where the launch names no commit or the file was not there at it."""
    from . import codex_chain
    try:
        launch = codex_chain._launch(folder, gen, root)
    except (OSError, ValueError):
        return None
    path = Path(path).absolute()
    base, directory = launch.get("base"), launch.get("charter_dir")
    selected = launch.get("charter_file")
    if (not isinstance(base, str) or not continuity._SHA.fullmatch(base)
            or not isinstance(directory, str)
            or path.resolve().parent != (Path(root) / directory).resolve()
            or (selected is not None and (not isinstance(selected, str)
                                          or Path(selected).name != path.name))):
        return None
    source = continuity._snapshot(path.parent, base, path.name)
    return (base, path.name, source[1]) if source else None


def _pin(root, path):
    from . import codex_chain, resolver, resume
    env = os.environ
    name = env.get("AGENTIK_CHAIN") or env.get(codex_chain.CHAIN_VAR)
    if not env.get("AGENTIK_HANDOFF"):
        if not name or not (env.get("AGENTIK_CHAIN_GEN") or "").isdigit():
            return None
        folder = resume.home(resolver.state_dir(env), name)
        return _launch_pin(folder, int(env["AGENTIK_CHAIN_GEN"]), root, path) if folder else None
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
