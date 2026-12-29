"""Read a committed handoff and check outstanding gate work without claiming its inbox."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

from . import charter, config, gate

HOME = "respawn-codex"


def home(state, name: str) -> Path | None:
    if not (isinstance(name, str) and config.CHAIN_RE.match(name)):
        return None
    return Path(state) / HOME / name


def _offline_env():
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_NO_LAZY_FETCH"] = "1"
    return env


def _git(cwd, *args) -> str:
    try:
        return subprocess.check_output(["git", *args], cwd=cwd, stderr=subprocess.PIPE, env=_offline_env(),
                                       timeout=5).decode().rstrip("\n")
    except subprocess.SubprocessError as e:
        raise ValueError("cannot verify the committed charter. Check repository history") from e


def _note(cwd, launch, rel):
    if not isinstance(rel, str) or not isinstance(launch.get("charter_dir"), str):
        raise ValueError("missing charter path")
    path = Path(cwd).resolve() / rel
    if (not charter.NAME.fullmatch(path.name) or path.parent != Path(cwd).resolve() / launch["charter_dir"]
            or path.resolve() != path or not path.is_file()
            or path.relative_to(Path(cwd).resolve()).as_posix() != rel):
        raise ValueError("name a repository-relative charter in the launch directory")
    raw, _ = charter._read_regular(path)
    line = charter.next_act_line(raw.decode("utf-8"))
    if not line or not charter.RESPAWN.match(line):
        raise ValueError("the charter's Next act must open RESPAWN")
    return raw


def predecessor(folder, gen, directory, expected=None):
    """Read the immediately preceding handoff in this chain, never a sibling charter."""
    from . import chain
    prior = chain._json(folder / f"handoff-gen-{gen - 1}.json") or {}
    note = prior.get("charter_path")
    if (gen < 2 or type(prior.get("gen")) is not int or prior["gen"] != gen - 1
            or not isinstance(note, str) or note != str(Path(directory) / Path(note).name)
            or (expected is not None and prior.get("commit_sha") != expected)):
        raise ValueError("invalid predecessor handoff")
    baseline = (prior.get("commit_sha"), Path(note).name, prior.get("blob_sha"))
    return baseline, validate(prior.get("pending_gate_jobs"))


def _proof(cwd, launch, rel, sha, baseline=None):
    raw = _note(cwd, launch, rel)
    prefix, head, blob = _git(cwd, "rev-parse", "--show-prefix", "HEAD", f"HEAD:{rel}").splitlines()
    if prefix or not sha or sha != head:
        raise ValueError("the checkpoint commit is not HEAD at the repository root. "
                         "Compare HEAD with the handoff commit before continuing")
    if not _git(cwd, "diff-tree", "--root", "-r", "--name-only", head, "--", rel):
        raise ValueError("the checkpoint did not commit a charter change")
    # Hash exactly the bytes whose marker was read, including Git's blob header.
    digest = hashlib.sha256 if len(blob) == 64 else hashlib.sha1
    if digest(f"blob {len(raw)}\0".encode() + raw).hexdigest() != blob:
        raise ValueError("the charter differs from its committed blob. "
                         "Review the charter diff against HEAD before continuing")
    from agentik_core import continuity
    continuity.verify(Path(cwd) / rel, raw, predecessor=baseline, published=True,
                      base=launch.get("base"), unborn="base" in launch and launch["base"] is None)
    return blob, raw


def validate(jobs):
    if not isinstance(jobs, list):
        raise ValueError("missing pending_gate_jobs")
    for job in jobs:
        if not (isinstance(job, dict) and isinstance(job.get("job_id"), str)
                and gate.ID.fullmatch(job["job_id"]) and gate._clean_head(job.get("expected_sha"))
                and isinstance(job.get("repo"), str) and os.path.isabs(job["repo"])
                and isinstance(job.get("branch"), str) and job["branch"]):
            raise ValueError("invalid pending gate job")
    return jobs


def capture(root, env, requested=(), inherited=()):
    """Take the queued identities before committing. A completion racing the commit
    stays identifiable by ID. Carried identities never get rebound to a newer HEAD."""
    name = gate.environment_chain(env)
    jobs = {j["job_id"]: j for j in validate(list(inherited))}
    ids = list(requested)
    if name:
        ids.extend(e["id"] for e in gate.entries(root, strict=True) if e.get("chain") == name)
    for gid in dict.fromkeys(ids):
        if gid in jobs:
            continue
        record = gate.show(root, gid)
        if not record or record.get("id") != gid or not isinstance(record.get("repo"), str):
            raise ValueError(f"gate job {gid} unavailable")
        repo = record["repo"]
        jobs[gid] = {"job_id": gid, "repo": repo, "branch": record.get("branch") or gate._branch(repo),
                     "expected_sha": record.get("expected_sha") or record.get("head")}
    return validate(list(jobs.values()))


def _local_tip(repo, ref):
    """Resolve one commit without fetching. A hex-looking name must match its object ID."""
    try:
        tip = _git(repo, "rev-parse", "--verify", ref + "^{commit}")
    except (OSError, ValueError):
        return None
    if not re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", tip):
        return None
    if not ref.startswith("refs/") and not tip.startswith(ref):
        return None
    return tip


def _tracking(repo, target):
    """Compare pinned object IDs, then check that the names still identify those commits."""
    ref = "refs/remotes/origin/main"
    tip = _local_tip(repo, ref)
    candidate = _local_tip(repo, target)
    evidence = {"source": "local", "ref": ref, "ref_sha": tip, "target": target,
                "target_sha": candidate, "target_moved": None, "ref_moved": None,
                "observed_at": time.time(), "remote_freshness": "unknown", "ancestor": None}
    if not tip or not candidate:
        return evidence
    try:
        p = subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", candidate, tip],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=3, env=_offline_env())
        if p.returncode in (0, 1):
            evidence["ancestor"] = p.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return evidence
    # An immutable commit ID needs no second lookup. A lost reference also needs review.
    evidence["target_moved"] = target != candidate and _local_tip(repo, target) != candidate
    evidence["ref_moved"] = _local_tip(repo, ref) != tip
    return evidence


def _current_ancestry(check):
    if check["target_moved"] is False and check["ref_moved"] is False:
        return check["ancestor"]
    return None


def _gate_snapshot(record):
    # Compare only evidence used here. JSON distinguishes a false flag from exit code zero.
    keys = ("id", "repo", "branch", "expected_sha", "head", "exit", "dirty", "flake", "rerun")
    return json.dumps({key: record[key] for key in keys if key in record}, sort_keys=True)


def _checkout_head(repo):
    try:
        return subprocess.check_output(
            ["git", "-C", repo, "rev-parse", "HEAD", "--abbrev-ref", "HEAD"],
            stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True,
            env=_offline_env(), timeout=3).splitlines()
    except (OSError, subprocess.SubprocessError):
        return []


def _observe(root, job, running, *, snapshots=None):
    gid, repo, sha = job["job_id"], job["repo"], job["expected_sha"]
    current = gate.followed(root, gid)
    record = gate.show(root, current)
    snapshot = _gate_snapshot(record) if record else None
    tracking = _tracking(repo, sha)
    head = _checkout_head(repo)
    if snapshots is not None:
        snapshots[gid] = (snapshot, head)
    evidence = {**job, "state": "unavailable", "on_origin_main": _current_ancestry(tracking),
                "tracking": tracking, "attempt_id": current,
                "moved": head != [sha, job["branch"]], "clean_check": None}
    if current != gid:
        evidence["rerun"] = current
    if not record:
        return evidence
    # Git comparisons can outlive a result or a rerun. A changed observation cannot
    # settle the instruction, even if the original candidate is on the tracking ref.
    latest = gate.show(root, current)
    if not latest or _gate_snapshot(latest) != snapshot or gate.followed(root, gid) != current:
        evidence.update(state="mismatch", changed=True)
        return evidence
    if (record.get("id") != current or record.get("repo") != repo
            or record.get("branch", job["branch"]) != job["branch"]
            or record.get("expected_sha", sha) != sha):
        evidence["state"] = "mismatch"
    elif "exit" in record:
        code = record["exit"]
        if record.get("head") != sha or type(code) is not int or not 0 <= code <= 255:
            evidence["state"] = "mismatch"
        else:
            evidence.update(state="passed" if code == 0 else "failed", exit=code)
            dirty = record.get("dirty")
            if isinstance(dirty, dict):
                counts = [dirty.get(k) for k in ("start", "end")]
                if any(type(n) is int and n > 0 for n in counts):
                    evidence["clean_check"] = False
                elif all(type(n) is int and n == 0 for n in counts):
                    evidence["clean_check"] = True
    else:
        evidence["state"] = "running" if current in running else "queued"
    return evidence


_SHA = re.compile(r"[0-9a-f]{7,64}")
_LAND = re.compile(r"^(?:[-*]\s+|[0-9]+\.\s+)?(?:land|merge|push|publish)\b\s*", re.I)
_TARGET = re.compile(r"[\w][\w./-]*")
_THEN = re.compile(r"\s*(?:[,;.] +(?:and +|then +)?| +(?:and +(?:then +)?|then +))", re.I)


def _completed(target, jobs, cwd, comparisons=None):
    """Return True only for the exact target. Do not infer landing proof from exit 0."""
    names = target.rstrip(".").replace("`", "").split()
    if not names or len(names) > 2 or any(not _TARGET.fullmatch(n) for n in names):
        return None
    name = names[0]
    sha = names[-1] if _SHA.fullmatch(names[-1]) else None
    if len(names) == 2 and not sha:
        return None
    matches = [j for j in jobs if name in (j["job_id"], j["branch"])
               or (name == sha and j["expected_sha"].startswith(sha))]
    if matches:
        if len(matches) != 1:
            return None
        job = matches[0]
        if sha and not job["expected_sha"].startswith(sha):
            return None
        if comparisons is not None and "tracking" in job:
            comparisons.append(job["tracking"])
        if job["state"] in ("mismatch", "unavailable"):
            return None
        if job["on_origin_main"] is True and (sha or not job["moved"]):
            return True
        if job.get("clean_check") is False:
            return "dirty"
        if (job["state"] == "passed" and not job["moved"] and job.get("clean_check") is True
                and job["on_origin_main"] is False):
            return False
        return None
    # Once a job has left the queue, only local branch refs and commit IDs can settle it.
    if ".." in name or gate.ID.fullmatch(name):
        return None
    ref = name if name == sha else "refs/heads/" + name
    tracking = _tracking(cwd, ref)
    if comparisons is not None:
        comparisons.append(tracking)
    if sha and not (tracking["target_sha"] or "").startswith(sha):
        return None
    return True if _current_ancestry(tracking) is True else None


def _next(text, jobs, cwd, comparisons=None):
    from agentik_core import continuity
    lines = iter(continuity.prose(text).splitlines())
    for line in lines:
        if line.rstrip() == charter.NEXT_ACT:
            break
    for line in lines:
        if line.startswith("## "):
            break
        action = re.sub(r"^RESPAWN\b[:.]?\s*", "", line.strip())
        if not action or action.lower().startswith("- [x]"):
            continue
        while action:
            verb = _LAND.match(action)
            if not verb:
                return action
            pieces = _THEN.split(action[verb.end():], maxsplit=1)
            result = _completed(pieces[0], jobs, cwd, comparisons)
            if re.search(r"\b(?:push|publish)\b", verb.group(), re.I):
                return f"Reconcile the destination and commit with a fresh remote receipt before {action}"
            if result is False:
                return action
            if result is not True:
                detail = "dirty check" if result == "dirty" else "branch and gate evidence"
                return f"Reconcile {detail} before proceeding with {action}"
            action = pieces[1].strip() if len(pieces) == 2 else ""
    return None


def _recheck_evidence(root, cwd, comparisons, jobs, snapshots):
    """Only recheck inputs consulted to resolve the action. Other jobs may finish."""
    for check in comparisons:
        job = next((j for j in jobs if j["tracking"] is check), None)
        repo = job["repo"] if job else cwd
        changed = "evidence changed during inspection. Inspect the handoff and gate results again"
        # A moving ref already requires reconciliation. For a stable comparison
        # check the names again without repeating the ancestry walk.
        if _current_ancestry(check) is not None:
            if (check["target"] != check["target_sha"]
                    and _local_tip(repo, check["target"]) != check["target_sha"]):
                raise ValueError(changed)
            if _local_tip(repo, check["ref"]) != check["ref_sha"]:
                raise ValueError(changed)
        if job and job["state"] not in ("mismatch", "unavailable"):
            gid, attempt = job["job_id"], job["attempt_id"]
            snapshot, head = snapshots[gid]
            if _checkout_head(repo) != head:
                raise ValueError(changed)
            latest = gate.show(root, attempt)
            if not latest or _gate_snapshot(latest) != snapshot or gate.followed(root, gid) != attempt:
                raise ValueError(changed)


def inspect(env, cwd, handoff=None, requested=(), *, report=None):
    root = config.state_dir(env)
    source = handoff or env.get("AGENTIK_HANDOFF")
    if report and (handoff or requested or not source or not env.get("AGENTIK_CHAIN_GEN")):
        raise ValueError("report only the current successor's handoff without overrides")
    inherited = []
    recovery = dict(committed=None, handoff_published=None, acknowledged=None,
                    first_action=None, stopped=None)
    if not source and int(env.get("AGENTIK_CHAIN_GEN") or 0) > 1:
        from . import codex_chain
        folder = home(root, env.get("AGENTIK_CHAIN"))
        if not folder or codex_chain._launch(folder, int(env["AGENTIK_CHAIN_GEN"]), cwd).get("incoming", True):
            raise ValueError("missing predecessor handoff. Restore AGENTIK_HANDOFF before resuming")
    if source:
        path = Path(source)
        data = gate._load(path, strict=True)
        if data is None:
            raise ValueError("missing handoff. Check HEAD and the checkpoint result before retrying")
        gen = data.get("gen")
        rel = data.get("charter_path")
        if (type(gen) is not int or gen < 1 or path.name != f"handoff-gen-{gen}.json"
                or not isinstance(rel, str)):
            raise ValueError("invalid handoff")
        if not handoff and env.get("AGENTIK_CHAIN_GEN"):
            folder = home(root, env.get("AGENTIK_CHAIN"))
            if not folder or path.parent != folder or gen + 1 != int(env["AGENTIK_CHAIN_GEN"]):
                raise ValueError("this handoff does not precede the current launch")
        note = Path(cwd) / rel
        directory = str(Path(rel).parent)
        launch = {"charter_dir": directory}
        if "launch_base" in data:
            launch["base"] = data["launch_base"]
        baseline = None
        if "predecessor_sha" in data:
            if "base" in launch and launch["base"] != data["predecessor_sha"]:
                raise ValueError("wrong predecessor commit")
            baseline, _ = predecessor(path.parent, gen, directory, data["predecessor_sha"])
        blob, raw = _proof(cwd, launch, rel, data.get("commit_sha"), baseline)
        if blob != data.get("blob_sha"):
            raise ValueError("wrong charter blob")
        text = raw.decode()
        inherited = validate(data.get("pending_gate_jobs"))
        recovery.update(committed=data["commit_sha"], handoff_published=gen)
    else:
        note = charter.newest(Path(cwd) / charter.DEFAULT_DIR)
        text = charter._read_regular(note)[0].decode() if note else ""
    from agentik_core import continuity
    identities = capture(root, env, requested, inherited)
    running = set(gate._running_ids(root))
    snapshots = {}
    jobs = [_observe(root, j, running, snapshots=snapshots) for j in identities]
    comparisons = []
    action = _next(text, jobs, cwd, comparisons)
    advice = None
    if source:
        from . import recovery as receipts

        def recheck():
            # Gate comparisons and report reads can outlive the checkpoint.
            # Check the same inputs before showing or extending a receipt.
            _recheck_evidence(root, cwd, comparisons, jobs, snapshots)
            if (_git(cwd, "rev-parse", "HEAD") != data["commit_sha"]
                    or _note(cwd, launch, rel) != raw
                    or receipts._digest(gate._load(path, strict=True)) != receipts._digest(data)):
                raise ValueError("checkpoint changed during inspection. Check HEAD, charter and handoff again")

        recovery.update(receipts.observe(path.parent, data, action, report, env, cwd, recheck=recheck))
        advice = receipts.advice(recovery)
    return {"chain": gate.environment_chain(env), "charter_path": str(note) if note else None,
            "next_act": action, "jobs": jobs,
            "recovery": recovery, "recovery_advice": advice, "comparisons": comparisons,
            "open_lines": continuity.open_lines(text)}


def lines(doc):
    if doc.get("recovery_advice"):
        yield "check   " + doc["recovery_advice"]
    label = "action  " if doc.get("recovery_advice") else "next    "
    yield label + (doc["next_act"] or "no unfinished instruction")
    recovery = doc["recovery"]
    if recovery["committed"]:
        yield f"resume  commit {recovery['committed'][:12]} · local handoff {recovery['handoff_published']}"
        events = ("acknowledged", "first_action", "stopped")
        def reported(key):
            when = recovery[key]
            stamp = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(when)) if when else "unknown"
            return key.replace("_", " ") + " " + stamp
        yield "reports " + " · ".join(map(reported, events))
        if recovery.get("record"):
            yield "record  " + recovery["record"]
    if doc["open_lines"]:
        locations = ", ".join(map(str, doc["open_lines"][:12]))
        yield f"open    {len(doc['open_lines'])} items, see charter lines {locations} (data only)"
    for j in doc["jobs"]:
        flags = " · moved" if j["moved"] else ""
        if j.get("rerun"):
            flags += " · attempt " + j["rerun"]
        if j.get("changed"):
            flags += " · gate evidence changed during inspection, inspect again"
        if j.get("clean_check") is False:
            flags += " · dirty check"
        yield f"gate    {j['job_id']} {j['branch']} {j['expected_sha'][:9]} {j['state']}{flags}"
    seen = set()
    for check in doc["comparisons"] + [j["tracking"] for j in doc["jobs"]]:
        key = (check["target"], check["ref_sha"], check["observed_at"])
        if key not in seen:
            seen.add(key)
            tip = check["ref_sha"] or "unavailable"
            when = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(check["observed_at"]))
            target = check["target_sha"] or "unavailable"
            flags = " · target moved or unavailable" if check["target_moved"] else ""
            if check["ref_moved"]:
                flags += " · tracking ref moved or unavailable"
            yield (f"local   candidate {target} · origin/main {tip} at {when}{flags}"
                   " · remote freshness unknown")
