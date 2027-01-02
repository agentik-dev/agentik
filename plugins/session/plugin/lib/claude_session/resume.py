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
    # Compare the stored commits, as the gate does. Replacement objects
    # and legacy grafts can each change ancestry without moving either ref.
    env.update(GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1",
               GIT_GRAFT_FILE=os.devnull, GIT_ADVICE="0")
    return env


def _argv(folder, args) -> list:
    """D1's settings (row s1-git-embedded-bare-repository): git refuses a planted folder of a
    repository's shape (way W1); `_offline_env` already holds no `GIT_*` of the caller's."""
    from agentik_core import gitguard
    return gitguard.git_argv(folder, args)


def _git(cwd, *args) -> str:
    try:
        return subprocess.check_output(_argv(None, args), cwd=cwd, stderr=subprocess.PIPE, env=_offline_env(),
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
    pins = {}
    for job in jobs:
        if not (isinstance(job, dict) and isinstance(job.get("job_id"), str)
                and gate.ID.fullmatch(job["job_id"]) and gate._clean_head(job.get("expected_sha"))
                and isinstance(job.get("repo"), str) and os.path.isabs(job["repo"])
                and isinstance(job.get("branch"), str) and job["branch"]):
            raise ValueError("invalid pending gate job")
        # Capture indexes by ID. Reject conflicting inputs before it can drop
        # a pin or checkpoint can discard one as already settled.
        pin = (job["repo"], job["branch"], job["expected_sha"])
        if pins.setdefault(job["job_id"], pin) != pin:
            raise ValueError("conflicting pending gate job inputs. Reconcile the handoff before continuing")
    return jobs


def capture(root, env, requested=(), inherited=()):
    """Take the queued identities before committing. A completion racing the commit
    stays identifiable by ID. Carried identities never get rebound to a newer HEAD."""
    name = gate.environment_chain(env)
    jobs = {j["job_id"]: j for j in validate(list(inherited))}
    ids = dict.fromkeys(requested)
    # A result can coexist with its queue entry. Keep the inputs observed
    # here even when show() prefers a result or the handoff already pins the ID.
    queued = {}
    if name:
        for entry in gate.entries(root, strict=True):
            gid = entry["id"]
            if entry.get("chain") == name:
                ids[gid] = None
            if gid in ids or gid in jobs:
                queued[gid] = entry
    else:
        # A standalone inspection has no chain to enumerate. Read only the
        # requested and inherited jobs, leaving unrelated queues alone.
        for gid in ids.keys() | jobs.keys():
            if isinstance(gid, str) and gate.ID.fullmatch(gid):
                entry = gate._load(gate._queue(root) / f"{gid}.json", strict=True)
                if entry is not None:
                    queued[gid] = entry
    for gid in ids:
        if gid in jobs:
            continue
        record = gate.show(root, gid)
        if not record or record.get("id") != gid or not isinstance(record.get("repo"), str):
            raise ValueError(f"gate job {gid} unavailable")
        repo = record["repo"]
        jobs[gid] = {"job_id": gid, "repo": repo, "branch": record.get("branch") or gate._branch(repo),
                     "expected_sha": record.get("expected_sha") or record.get("head")}
    for gid, entry in queued.items():
        if not _matches_job(entry, jobs[gid], gid):
            raise ValueError(f"gate job {gid}: queued inputs disagree. Reconcile before continuing")
    return validate(list(jobs.values()))


def _local_tip(repo, ref):
    """Resolve one commit without fetching. A hex-looking name must match its object ID."""
    try:
        # Even a full ref passed to rev-parse can fall back to a similarly
        # named tag or branch. Resolve the exact ref before peeling its object.
        target = _git(repo, "show-ref", "--verify", "--hash", ref) if ref.startswith("refs/") else ref
        tip = _git(repo, "rev-parse", "--verify", target + "^{commit}")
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
        p = subprocess.run(_argv(repo, ["merge-base", "--is-ancestor", candidate, tip]),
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
    keys = ("id", "repo", "branch", "expected_sha", "head", "exit", "dirty", "flake", "rerun", "rerun_of",
            "cut", "started", "dropped")
    return json.dumps({key: record[key] for key in keys if key in record}, sort_keys=True)


def _checkout_head(repo):
    try:
        sha, ref = subprocess.check_output(
            _argv(repo, ["rev-parse", "HEAD", "--symbolic-full-name", "HEAD"]),
            stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True,
            env=_offline_env(), timeout=3).removesuffix("\n").split("\n")
        branch = gate._branch_name(ref)
        return [sha, branch] if branch else [sha]
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def _matches_job(record, job, attempt):
    return (record.get("id") == attempt and record.get("repo") == job["repo"]
            and record.get("branch", job["branch"]) == job["branch"]
            and record.get("expected_sha", job["expected_sha"]) == job["expected_sha"])


def _terminal(record, job):
    code = record.get("exit")
    if record.get("head") != job["expected_sha"] or type(code) is not int or not 0 <= code <= 255:
        return False
    # A queued job dropped before it ran cannot prove any HEAD.
    if record.get("dropped", False) is not False:
        return False
    cut = record.get("cut")
    if cut is None or cut is False:
        return True  # A command can also return a reserved exit code on its own.
    # Only an uncut command can trigger a load retry (gate._close).
    if not isinstance(cut, str) or "flake" in record or "rerun" in record:
        return False
    return code == {gate.CUT_WALL: 124, gate.CUT_DIED: 125, gate.CUT_LOCK: 126,
                    gate.CUT_CALLER: gate.CALLER_EXIT}.get(cut)


def _final_attempt(record, retry):
    """Only a failed original can have a withdrawn retry. A retry cannot spawn another."""
    if "flake" not in record and "rerun" not in record:
        return True
    target = record.get("rerun")
    return (not retry and record.get("flake") == gate.NOT_RERUN
            and type(record.get("exit")) is int and record["exit"] > 0
            and isinstance(target, str) and gate.ID.fullmatch(target) is not None
            and target != record["id"])


def _queue_agrees(root, job, gid, result):
    """A matching queue entry can disappear during normal result delivery."""
    try:
        entry = gate._load(gate._queue(root) / f"{gid}.json", strict=True)
    except (gate.GateError, RecursionError):
        return False
    return entry is None or (_matches_job(entry, job, gid)
                             and entry.get("rerun_of") == result.get("rerun_of"))


def _withdrawn(result):
    """gate._left acknowledges withdrawal before start, without proving a check."""
    return (result is not None and result.get("flake") == gate.NOT_RERUN and "rerun" not in result
            and result.get("cut") == gate.CUT_CALLER and type(result.get("exit")) is int
            and result["exit"] == gate.CALLER_EXIT and result.get("started", False) is None
            and result.get("head", False) is None)


def _withdrawal_evidence(root, job, retry):
    """A withdrawn retry leaves a receipt before its queue entry is removed."""
    try:
        receipt = gate._load(gate.result_path(root, retry), strict=True)
        if receipt is None:
            # A retained original can stand alone, but a pending retry cannot.
            entry = gate._load(gate._queue(root) / f"{retry}.json", strict=True)
            return "absent" if entry is None else "mismatch"
    except (gate.GateError, RecursionError):
        return "mismatch"
    if (_withdrawn(receipt) and _matches_job(receipt, job, retry)
            and receipt.get("rerun_of") == job["job_id"]
            and _queue_agrees(root, job, retry, receipt)):
        return "confirmed"
    return "mismatch"


def _attempt(root, job, *, queued=False):
    """Read both sides of a rerun. The selected ID alone does not prove the link."""
    gid = job["job_id"]
    attempt = gate.followed(root, gid)
    result = gate._load(gate.result_path(root, attempt))
    record = result if result is not None or not queued else gate.show(root, attempt)
    # A checkpoint can capture the retry itself while it is queued. Validate
    # the reverse link even if we did not reach this ID through followed().
    retry = attempt != gid or "rerun_of" in (record or {})
    original = gid if attempt != gid else (record or {}).get("rerun_of")
    parent = None
    if isinstance(original, str) and gate.ID.fullmatch(original) and original != attempt:
        parent = gate._load(gate.result_path(root, original))
    # A result can mask a conflicting entry that appeared after capture.
    # Recheck both IDs for a retry, without pinning unrelated queue changes.
    agrees = ((parent is None or _queue_agrees(root, job, original, parent))
              and (result is None or _queue_agrees(root, job, attempt, result)))
    snapshot = (attempt, _gate_snapshot(parent or {}), _gate_snapshot(record or {}),
                result is not None, agrees)
    matches = bool(agrees and record and _matches_job(record, job, attempt))
    valid = matches and _final_attempt(record, retry) and (
        "exit" not in record if result is None else _terminal(record, job))
    if valid and result is not None and result.get("flake") == gate.NOT_RERUN:
        withdrawal = _withdrawal_evidence(root, job, result["rerun"])
        snapshot += (withdrawal,)
        valid = withdrawal != "mismatch"
    withdrawn_from = None
    if retry:
        linked = bool(matches and parent and _matches_job(parent, job, original) and _terminal(parent, job)
                      and parent["exit"] > 0 and "rerun_of" not in parent
                      and parent.get("rerun") == attempt and record.get("rerun_of") == original)
        valid = valid and linked and parent.get("flake") == gate.FLAKE
        if linked and parent.get("flake") == gate.NOT_RERUN and _withdrawn(result):
            withdrawn_from = original
    return snapshot, record, valid, withdrawn_from


def settled(root, job):
    """Retire an inherited pin only on stable terminal evidence for its candidate."""
    try:
        snapshot, _, valid, _ = _attempt(root, job)
        return valid and _attempt(root, job)[0] == snapshot
    except (OSError, ValueError, RecursionError):
        return False


def _observe(root, job, running, *, snapshots=None):
    gid, repo, sha = job["job_id"], job["repo"], job["expected_sha"]
    snapshot, record, valid, withdrawn_from = _attempt(root, job, queued=True)
    current = snapshot[0]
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
    if _attempt(root, job, queued=True)[0] != snapshot:
        evidence.update(state="mismatch", changed=True)
        return evidence
    if not valid:
        evidence["state"] = "mismatch"
        if withdrawn_from:
            evidence["withdrawn_from"] = withdrawn_from
    elif "exit" in record:
        code = record["exit"]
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
_LAND = re.compile(r"^(?:(?:[-*+]|[0-9]+[.)])\s+)?(?:land|merge|push|publish)\b\s*", re.I)
_TARGET = re.compile(r"[\w][\w./-]*")
_CODE_SPAN = re.compile(r"`[^`]+`")
_CONNECTOR = r"(?:and +(?:then +)?|then +)"
_THEN = re.compile(rf"\s*(?:(?:[,;]|(?<!\.)\.) +{_CONNECTOR}?| +{_CONNECTOR})", re.I)


class _LandingRefs:
    """Mutable names used to select a landing, checked again before reporting."""

    def __init__(self):
        self.repositories = {}
        self.abbreviations = {}

    def same_repository(self, cwd, repo):
        key = gate.repo_key(str(cwd))
        if gate.repo_key(repo) != key:
            return False
        self.repositories.setdefault(str(cwd), key)
        self.repositories.setdefault(repo, key)
        return True

    def matches(self, repo, sha, expected):
        if sha == expected:
            return True
        # A job or branch tip with a matching prefix does not establish
        # which commit Git would select for that abbreviation.
        if not expected or not expected.startswith(sha) or _local_tip(repo, sha) != expected:
            return False
        self.abbreviations.setdefault((repo, sha), expected)
        return True

    def recheck(self):
        for path, key in self.repositories.items():
            if gate.repo_key(path) != key:
                raise ValueError("repository changed during inspection. Inspect the handoff and gate results again")
        for (repo, sha), expected in self.abbreviations.items():
            if _local_tip(repo, sha) != expected:
                raise ValueError("commit changed during inspection. Inspect the handoff and gate results again")


def _completed(target, jobs, cwd, comparisons=None, refs=None):
    """Return True only for the exact target. Do not infer landing proof from exit 0."""
    # A code span may quote a name, a commit, or the pair. Removing arbitrary
    # backticks or a trailing Git range can turn another target into a landed one.
    target = target.removesuffix(".")
    if _CODE_SPAN.fullmatch(target):
        target = target[1:-1]
    names = [n[1:-1] if _CODE_SPAN.fullmatch(n) else n for n in target.split()]
    if not names or len(names) > 2 or any(not _TARGET.fullmatch(n) or n.endswith(".") for n in names):
        return None
    name = names[0]
    sha = names[-1] if _SHA.fullmatch(names[-1]) else None
    if len(names) == 2 and not sha:
        return None
    refs = refs if refs is not None else _LandingRefs()
    matches = [j for j in jobs if name in (j["job_id"], j["branch"])
               or (name == sha and j["expected_sha"].startswith(sha))]
    if matches:
        if len(matches) != 1:
            return None
        job = matches[0]
        if sha and not refs.matches(job["repo"], sha, job["expected_sha"]):
            return None
        # Cross-repository jobs can be named by ID or by branch and commit
        # together. A lone name can also identify work in the current repo.
        if len(names) == 1 and name != job["job_id"]:
            if not refs.same_repository(cwd, job["repo"]):
                return None
        if comparisons is not None and "tracking" in job:
            comparisons.append(job["tracking"])
        if job["state"] not in ("passed", "failed"):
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
    if sha and ref != sha and not refs.matches(cwd, sha, tracking["target_sha"]):
        return None
    return True if _current_ancestry(tracking) is True else None


def _next(text, jobs, cwd, comparisons=None, refs=None):
    from agentik_core import continuity
    for action in charter.instructions(continuity.prose(text)):
        while action:
            verb = _LAND.match(action)
            if not verb:
                return action
            pieces = _THEN.split(action[verb.end():], maxsplit=1)
            result = _completed(pieces[0], jobs, cwd, comparisons, refs)
            if re.search(r"\b(?:push|publish)\b", verb.group(), re.I):
                return f"Reconcile the destination and commit with a fresh remote receipt before {action}"
            if result is False:
                return action
            if result is not True:
                detail = "dirty check" if result == "dirty" else "branch and gate evidence"
                return f"Reconcile {detail} before proceeding with {action}"
            action = pieces[1].strip() if len(pieces) == 2 else ""
    return None


def _recheck_evidence(root, cwd, comparisons, jobs, snapshots, refs):
    """Only recheck inputs consulted to resolve the action. Other jobs may finish."""
    refs.recheck()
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
            snapshot, head = snapshots[job["job_id"]]
            if _checkout_head(repo) != head:
                raise ValueError(changed)
            if _attempt(root, job, queued=True)[0] != snapshot:
                raise ValueError(changed)


def _fresh_charter(root, env, cwd):
    """Use the launch's pinned directory or the standalone default under the same path rules."""
    directory = charter.DEFAULT_DIR
    if env.get("AGENTIK_CHAIN_GEN"):
        from . import codex_chain
        gen = int(env["AGENTIK_CHAIN_GEN"])
        folder = home(root, env.get("AGENTIK_CHAIN"))
        if folder is None:
            raise ValueError("missing Codex chain. Check the launch before resuming")
        launch = codex_chain._launch(folder, gen, cwd)
        if launch.get("incoming", gen > 1) is not False:
            raise ValueError("missing predecessor handoff. Restore AGENTIK_HANDOFF before resuming")
        directory = launch.get("charter_dir")
    if not charter.codex_directory(cwd, directory):
        raise ValueError("check the repository-relative charter directory and remove symbolic links")
    note = charter.newest(Path(cwd) / directory)
    if note is not None and note.is_symlink():
        raise ValueError("choose a regular charter file instead of a symbolic link")
    return note


def inspect(env, cwd, handoff=None, requested=(), *, report=None):
    if env.get(gate.PRIVATE_MARK) and (not handoff or report):
        raise ValueError("Private assignment active. Use its supervisor for progress and the next action.")
    root = config.state_dir(env)
    source = handoff or env.get("AGENTIK_HANDOFF")
    if report and (handoff or requested or not source or not env.get("AGENTIK_CHAIN_GEN")):
        raise ValueError("report only the current successor's handoff without overrides")
    inherited = []
    recovery = dict(committed=None, handoff_published=None, acknowledged=None,
                    first_action=None, stopped=None)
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
        current = not handoff and bool(env.get("AGENTIK_CHAIN_GEN"))
        if current:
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
        note = _fresh_charter(root, env, cwd)
        raw = charter._read_regular(note)[0] if note else b""
        text = raw.decode()
    from agentik_core import continuity
    identities = capture(root, env, requested, inherited)
    running = set(gate._running_ids(root))
    snapshots = {}
    jobs = [_observe(root, j, running, snapshots=snapshots) for j in identities]
    comparisons = []
    refs = _LandingRefs()
    action = _next(text, jobs, cwd, comparisons, refs)
    advice = None
    if source:
        from . import recovery as receipts

        def recheck():
            # Gate comparisons and report reads can outlive the checkpoint.
            # Check the same inputs before showing or extending a receipt.
            _recheck_evidence(root, cwd, comparisons, jobs, snapshots, refs)
            if (_git(cwd, "rev-parse", "HEAD") != data["commit_sha"]
                    or _note(cwd, launch, rel) != raw
                    or receipts._digest(gate._load(path, strict=True)) != receipts._digest(data)):
                raise ValueError("checkpoint changed during inspection. Check HEAD, charter and handoff again")
            # A write verifies the launch under the report lock in observe.
            if current and not report:
                receipts.verify_successor(path.parent, data, cwd)

        recovery.update(receipts.observe(path.parent, data, action, report, env, cwd, recheck=recheck))
        advice = receipts.advice(recovery)
    else:
        # Without a handoff there is no receipt read to trigger the final checks.
        # A newer charter can supersede the one we read even when its bytes match.
        _recheck_evidence(root, cwd, comparisons, jobs, snapshots, refs)
        if (_fresh_charter(root, env, cwd) != note
                or (note is not None and charter._read_regular(note)[0] != raw)):
            raise ValueError("charter changed during inspection. Inspect the current launch again")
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
        if j.get("withdrawn_from"):
            flags += " · retry withdrawn before checking a commit · original " + j["withdrawn_from"]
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
