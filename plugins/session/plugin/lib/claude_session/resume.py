"""Read a committed handoff and check outstanding gate work without claiming its inbox."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from . import chain, charter, gate, resolver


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


def _ancestor(repo, sha):
    """Check the local remote-tracking ref only. Missing history is unknown."""
    try:
        p = subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", sha,
                            "refs/remotes/origin/main"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3,
                           env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
    except (OSError, subprocess.SubprocessError):
        return None
    return p.returncode == 0 if p.returncode in (0, 1) else None


def _observe(root, job, running):
    gid, repo, sha = job["job_id"], job["repo"], job["expected_sha"]
    current = gate.followed(root, gid)
    record = gate.show(root, current)
    try:
        head = subprocess.check_output(
            ["git", "-C", repo, "rev-parse", "HEAD", "--abbrev-ref", "HEAD"],
            stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3, text=True,
            env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")}).splitlines()
    except (OSError, subprocess.SubprocessError):
        head = []
    evidence = {**job, "state": "unavailable", "on_origin_main": _ancestor(repo, sha),
                "moved": head != [sha, job["branch"]]}
    if current != gid:
        evidence["rerun"] = current
    if not record:
        return evidence
    if (record.get("id") != current or record.get("repo") != repo
            or record.get("branch", job["branch"]) != job["branch"]
            or record.get("expected_sha", sha) != sha):
        evidence["state"] = "mismatch"
    elif "exit" in record:
        code = record["exit"]
        if record.get("head") != sha or type(code) is not int:
            evidence["state"] = "mismatch"
        else:
            evidence.update(state="passed" if code == 0 else "failed", exit=code)
    else:
        evidence["state"] = "running" if current in running else "queued"
    return evidence


_SHA = re.compile(r"\b[0-9a-f]{7,40}\b")
_LAND = re.compile(r"\b(?:land|merge|push|publish)\b", re.I)


def _next(text, jobs, cwd):
    lines = iter(text.splitlines())
    for line in lines:
        if line.rstrip() == charter.NEXT_ACT:
            break
    for line in lines:
        if line.startswith("## "):
            break
        action = re.sub(r"^RESPAWN\b[:.]?\s*", "", line.strip())
        if not action or action.lower().startswith("- [x]"):
            continue
        if _LAND.search(action):
            refs = _SHA.findall(action)
            matches = [j for j in jobs if j["job_id"] in action
                       or any(j["expected_sha"].startswith(ref) for ref in refs)
                       or (not refs and j["branch"] in action)]
            if matches and all(j["on_origin_main"] is True for j in matches):
                continue
            if not matches and refs and all(_ancestor(cwd, ref) is True for ref in refs):
                continue
            if any(j["moved"] or j["state"] != "passed" for j in matches):
                return "Reconcile branch and gate evidence before landing"
        return action
    return None


def inspect(env, cwd, handoff=None, requested=()):
    from . import codex_chain
    root = resolver.state_dir(env)
    source = handoff or env.get("AGENTIK_HANDOFF")
    inherited = []
    if source:
        path = Path(source)
        data = chain._json(path) or {}
        gen = data.get("gen")
        rel = data.get("charter_path")
        if (type(gen) is not int or gen < 1 or path.name != f"handoff-gen-{gen}.json"
                or not isinstance(rel, str)):
            raise ValueError("invalid handoff")
        if not handoff and env.get("AGENTIK_CHAIN_GEN"):
            folder = codex_chain.home(root, env.get("AGENTIK_CHAIN"))
            if not folder or path.parent != folder or gen + 1 != int(env["AGENTIK_CHAIN_GEN"]):
                raise ValueError("this handoff does not precede the current launch")
        note = Path(cwd) / rel
        blob, raw = codex_chain._proof(cwd, {"charter_dir": str(Path(rel).parent)},
                                      rel, data.get("commit_sha"))
        if blob != data.get("blob_sha"):
            raise ValueError("wrong charter blob")
        text = raw.decode()
        inherited = validate(data.get("pending_gate_jobs"))
    else:
        note = charter.newest(Path(cwd) / charter.DEFAULT_DIR)
        text = charter._read_regular(note)[0].decode() if note else ""
    identities = capture(root, env, requested, inherited)
    running = set(gate._running_ids(root))
    jobs = [_observe(root, j, running) for j in identities]
    return {"chain": gate.environment_chain(env), "charter_path": str(note) if note else None,
            "next_act": _next(text, jobs, cwd), "jobs": jobs}


def lines(doc):
    yield "next    " + (doc["next_act"] or "no unfinished instruction")
    for j in doc["jobs"]:
        flags = (" · moved" if j["moved"] else "") + (" · on origin/main" if j["on_origin_main"] else "")
        yield f"gate    {j['job_id']} {j['branch']} {j['expected_sha'][:9]} {j['state']}{flags}"
