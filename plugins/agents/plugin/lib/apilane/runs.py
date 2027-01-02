"""A fan-out's own folder, and the verbs that read or end a run by its id (design/21 §10, packet al7).

`<state>/fanouts/<id>/`, 0700: `start.json`, written by the verb at the reservation; `fanout.json`,
the object `--json` prints plus `tag` and `ended`, written when the run returns; and a detached
run's `log.txt`; and `child.json`, the pid and start time of the process that will write
`start.json`, written by the detached parent and by that process itself; and a writing run's
`worktree-<nn>.json`, the identity of each worktree the lane made (`tree_at`). Each file
is 0600 and written by one rename. Every run, foreground or detached, takes its folder by one
exclusive mkdir under the folder's lock, so no run starts in a folder that holds another's record. `wait`, `status` and `stop` match an
ID against the job's id pattern before they join it to a path. The sweep prunes old folders and
records once at a fan-out's start. Nothing here prints: a verb returns what its caller prints, or
raises a RunError with a `code` (`run.unknown`, `run.none`, `run.two`, `run.path`, `run.starting`,
`run.record`, `job.long`, `id.used`, `id.taken`, `run.unseen`, and `diff`'s four, `diff.none`,
`diff.read`, `diff.commit`, `diff.git`), whose sentence is `messages.py`'s.
"""
import calendar
import contextlib
import fcntl
import io
import json
import math
import os
import re
import shlex
import shutil
import signal
import stat
import time

from apilane import job as _job
from apilane.fs import FANOUT_FOLDER, OWN_MAX as OWN_MAX, atomic_write, own_bytes as own_bytes, read_own

FOLDER = FANOUT_FOLDER
START_SCHEMA = "agentik.fanout.start/1"
BOUND_SEC = 86400     # a detached job's latest end, a constant and no setting (A2-5)
WAIT_SEC = 540
START_SEC = 120       # the parent's wait for the child's reservation
STOP_SEC = 10
KILL_SEC = 2
WEEK = 7 * 86400
DAY = 86400


class RunError(Exception):
    def __init__(self, code, **fields):
        Exception.__init__(self, code)
        self.code = code
        self.fields = fields

    def __str__(self):
        return self.code


def _alive(alive):
    if alive is None:
        from apilane import proc
        alive = proc.alive
    return alive


def secs(v):
    v = float(v)
    return "%d" % v if v.is_integer() else "%g" % v


def check(word):
    """The id itself, or `run.path`: nothing is joined to a path before this holds."""
    if not isinstance(word, str) or not _job.ID_RE.match(word):
        raise RunError("run.path", word=json.dumps(word) if isinstance(word, str) else repr(word))
    return word


def folder(roots, fid):
    return os.path.join(roots.state, FOLDER, check(fid))


def bound(job, lane=None):
    """(rounds, seconds): the most a job can run, ceil(shards / jobs) x a helper's most. A helper
    of a job with no check is `timeout_sec`; with one (al21b R9, the refuter's B3) it is
    `rounds * (timeout_sec + commands * wall_sec * (1 + waits))` and one more check run, the
    run on a tree a passing check changed, where `waits` is the checks of the helpers running
    beside it that `check.jobs` makes it wait for; and the trial's check (al23 R7)."""
    rounds = int(math.ceil(len(job.shards) / float(job.jobs)))
    return rounds, rounds * helper_sec(job, lane) + trial_sec(job, lane)


def trial_sec(job, lane=None):
    """The trial merge's check (al23 R7, R B3): `commands * wall_sec` of the job-level check of a
    job of several shards, else 0."""
    c = getattr(job, "check", None) or {}
    if len(job.shards) < 2 or not c.get("commands"):
        return 0
    return len(c["commands"]) * check_caps(job, lane)[1]


def check_caps(job, lane=None):
    """(rounds, wall_sec, memory_mb, jobs) of a job's check: the job's, else the user file's."""
    c = getattr(job, "check", None) or {}
    wall = c.get("wall_sec") or getattr(lane, "check_wall_sec", None) or 600
    memory = c.get("memory_mb") or getattr(lane, "check_memory_mb", None) or 4096
    return (c.get("rounds", _job.DEFAULT_ROUNDS), wall, memory,
            c.get("jobs", _job.DEFAULT_CHECK_JOBS))


def helper_sec(job, lane=None):
    """The most one helper of the job can run, its checks and their waits included."""
    if not _job.has_check(job):
        return job.timeout_sec
    rounds, wall, _m, cjobs = check_caps(job, lane)
    commands = max(len(_job.shard_check(job, s) or ()) for s in job.shards)
    beside = min(job.jobs, len(job.shards))
    waits = int(math.ceil(max(0, beside - cjobs) / float(cjobs)))
    run = commands * wall * (1 + waits)
    return rounds * (job.timeout_sec + run) + run


def check_bound(job, lane=None):
    rounds, sec = bound(job, lane)
    if sec > BOUND_SEC:
        if _job.has_check(job):
            n, wall, _m, _j = check_caps(job, lane)
            raise RunError("job.long.check", id=job.id, rounds=rounds, turns=n,
                           timeout=secs(job.timeout_sec), wall=secs(wall),
                           helper=secs(helper_sec(job, lane)), bound=secs(sec),
                           trial=secs(trial_sec(job, lane)))     # al23 review 1 note 3
        raise RunError("job.long", id=job.id, rounds=rounds, timeout=secs(job.timeout_sec),
                       bound=secs(sec))
    return rounds, sec


def _dirs(roots):
    for d in (roots.state, os.path.join(roots.state, FOLDER)):
        os.makedirs(d, mode=0o700, exist_ok=True)
        os.chmod(d, 0o700)


@contextlib.contextmanager
def _locked(roots):
    """The folder's own lock, held while a run's folder is made, cleared or removed."""
    fd = os.open(os.path.join(roots.state, FOLDER, ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _taken(roots, fid):
    """`id.used` with the log's day where the log holds the id's reservation, else `id.taken`."""
    days = [row.get("day") for row in usage(roots, fid) if row.get("kind") == "reserve"]
    if days and isinstance(days[0], str):
        return RunError("id.used", id=fid, day=days[0])
    return RunError("id.taken", id=fid, path=folder(roots, fid))


def used(roots, fid, *, alive=None, now=None, detach=False):
    """al26 review 1 B1: the refusal `make` would raise for this id, judged as it judges, with no
    mkdir, no lock and no write (`fanout plan`); None where `make` would take the folder. Review 2
    B1: None too where the foreground run's `sweep` removes the folder before `make` (`_swept`);
    under `--detach` no sweep runs first, so the folder stands."""
    path = folder(roots, fid)
    if not os.path.lexists(path):
        return None
    if not detach and _swept(path, "start.json", _alive(alive),
                             time.time() if now is None else now):
        return None
    run = read(roots, fid)
    if run is None or state(run, _alive(alive), now) != "never":
        return _taken(roots, fid)
    return None


def logged(roots, fid):
    """al26 review 1 B1: the `id.used` refusal `ledger.reserve` would raise where the day's log
    holds this id's reservation, read leniently with no lock and no write (`fanout plan`)."""
    from apilane import ledger
    days = [row.get("day") for row in usage(roots, fid) if row.get("kind") == "reserve"]
    return ledger.LedgerError("id.used", id=fid, day=days[0]) if days else None


def begun(roots, fid):
    """The `id.used` refusal of a job with no reservation, read from its own records (its provider
    has no price): its start record, else a run record of one of its shards; None where it has
    neither. Nothing is written."""
    from apilane import ledger
    recs = [_read(os.path.join(folder(roots, fid), "start.json"))]
    try:
        names = sorted(os.listdir(os.path.join(roots.state, "runs")))
    except OSError:
        names = []
    recs += [_read(os.path.join(roots.state, "runs", n, "run.json")) for n in names
             if n.startswith(fid + "-") and n[len(fid) + 1:].isdigit()]
    for rec in recs:
        if rec is not None:
            at = rec.get("at") or rec.get("started")
            return ledger.LedgerError("id.used", id=fid, day=str(at or "an unknown day")[:10])
    return None


def add_tokens(counts):
    """Several token counts by kind as one, or None where there is none."""
    counts = [c for c in counts if isinstance(c, dict)]
    return {k: sum(_count(c.get(k)) for c in counts) for k in counts[0]} if counts else None


def _count(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0


def make(roots, fid, *, alive=None, now=None):
    """The run's folder, made by an exclusive mkdir under the lock; returns (path, inode). A folder
    already there is a used id, but for one that never started (R1-F4), which is removed first."""
    path = folder(roots, fid)
    _dirs(roots)
    with _locked(roots):
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:
            run = read(roots, fid)
            if run is None or state(run, _alive(alive), now) != "never":
                raise _taken(roots, fid)
            shutil.rmtree(path, True)
            try:
                os.mkdir(path, 0o700)
            except FileExistsError:
                raise _taken(roots, fid)
        os.chmod(path, 0o700)
        return path, os.stat(path).st_ino


def adopted(roots, fid, out):
    """True when `out` is the folder's `log.txt`: this process is the detached child the folder's
    maker started, and the folder is its own."""
    try:
        mine = os.fstat(out.fileno())
        log = os.stat(os.path.join(folder(roots, fid), "log.txt"))
    except (OSError, AttributeError, ValueError, io.UnsupportedOperation):
        return False
    return (mine.st_dev, mine.st_ino) == (log.st_dev, log.st_ino)


def claim(roots, fid, pid, started):
    """The process that will write `start.json` names itself in `child.json` when it takes or
    adopts the folder, unless the file already does, so `state` reads `starting` while it lives
    (R2-F1). `run.unseen` when it cannot: a run no verb can see does not start."""
    known = _read(os.path.join(folder(roots, fid), "child.json")) or {}
    if known.get("pid") == pid and known.get("pid_started"):
        return
    try:
        write(roots, fid, "child.json", {"pid": pid, "pid_started": started(pid)})
    except RunError as e:
        raise RunError("run.unseen", id=fid, path=e.fields.get("path"), why=e.fields.get("why"))


def drop(roots, fid, ino):
    """Remove the folder its maker made, only while it is that folder and holds no `start.json`:
    a refused run never removes another run's record (R1-F2). True when it went."""
    path = folder(roots, fid)
    try:
        with _locked(roots):
            if os.lstat(path).st_ino != ino or os.path.lexists(os.path.join(path, "start.json")):
                return False
            shutil.rmtree(path, True)
    except OSError:
        return False
    return True


def write(roots, fid, name, obj):
    """One file of the run's folder, 0600, by one rename; `run.record` when it cannot be."""
    path = folder(roots, fid)
    target = os.path.join(path, name)
    try:
        if not os.path.isdir(path):
            _dirs(roots)
            os.makedirs(path, mode=0o700, exist_ok=True)
        atomic_write(target, json.dumps(obj, sort_keys=True).encode())
    except OSError as e:
        raise RunError("run.record", id=fid, path=target, why=e.strerror or type(e).__name__) from e
    return target


def tree_at(roots, run):
    """Where the identity of the worktree of `run` (`<id>-<nn>`) is kept past the run: a file of
    its own in the job's folder, which neither a helper's turn nor its check can write. A turn does
    write its own folder under `runs`, and the `run.json` there."""
    fid, _dash, number = run.rpartition("-")
    return os.path.join(folder(roots, fid), "worktree-%s.json" % number)


def keep_tree(roots, run, w):
    """The identity `write.make` recorded in `w`, written to `tree_at` before any worker's code
    starts. Where there is no folder or it cannot be written the job runs, and a later reader finds
    no record and does not read the worktree."""
    from apilane import write as _write
    got, path = _write.kept(w), tree_at(roots, run)
    if got is None or not os.path.isdir(os.path.dirname(path)):
        return
    try:
        write(roots, run.rpartition("-")[0], os.path.basename(path), got)
    except RunError:
        pass


def known(roots, run, rec):
    """`rec`, the record of `run`, with the identity the lane kept of its worktree and no other,
    for `write.same` (`write.known`)."""
    from apilane import write as _write
    try:
        return _write.known(rec, read_own(tree_at(roots, run)))
    except RunError:        # the run's name holds no job's id
        return _write.bare(rec)


def _read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            obj = json.load(fh)
    except (OSError, ValueError):
        return None
    return obj if isinstance(obj, dict) else None


def _mtime(path):
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return None


def _own_name(roots, fid):
    """The run folder's own name for `fid`: on a volume that folds case `W1` opens the folder
    `w1`, whose records are keyed by `w1` (al20 review 2 B3). An exact name wins; else the one
    entry that differs only by case; else `fid` as it is."""
    try:
        here = os.listdir(os.path.join(roots.state, FOLDER))
    except OSError:
        return fid
    if fid in here:
        return fid
    same = [n for n in here if n.lower() == fid.lower()]
    return same[0] if len(same) == 1 else fid


def read(roots, fid, own=False):
    """{id, folder, start, end, child, log} of a run, or None where it has no folder. An end older
    than the start is an earlier run's and no end of this one (R1-F3). With `own` each record is
    read as `read_own` reads (al25 review 1 B3: `resume`)."""
    fid = _own_name(roots, check(fid))
    path = folder(roots, fid)
    if not os.path.isdir(path):
        return None
    log = os.path.join(path, "log.txt")
    start_path, end_path = os.path.join(path, "start.json"), os.path.join(path, "fanout.json")
    rd = read_own if own else _read
    start, end = rd(start_path), rd(end_path)
    if start is not None and end is not None:
        began, ended = _mtime(start_path), _mtime(end_path)
        if began is not None and ended is not None and ended < began:
            end = None
    return {"id": fid, "folder": path, "start": start, "end": end,
            "child": rd(os.path.join(path, "child.json")),
            "log": log if os.path.exists(log) else None}


def every(roots):
    base = os.path.join(roots.state, FOLDER)
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return []
    found = []
    for name in names:
        if _job.ID_RE.match(name):
            run = read(roots, name)
            if run is not None:
                found.append(run)
    return found


def state(run, alive, now=None):
    """`ended`, `starting`, `never` (no start past the start window, no child alive: read as
    ended, R1-F4), `running` or `lost`."""
    if run["end"]:
        return "ended"
    start = run["start"]
    if not start:
        child = run.get("child") or {}
        if child and alive(child.get("pid"), child.get("pid_started")):
            return "starting"
        if _age(run["folder"], time.time() if now is None else now) <= START_SEC:
            return "starting"
        return "never"
    return "running" if alive(start.get("pid"), start.get("pid_started")) else "lost"


def usage(roots, fid):
    """The day's log's lines for this fan-out, any day, read leniently."""
    found = []
    try:
        with open(os.path.join(roots.state, "usage.jsonl"), encoding="utf-8") as fh:
            for line in fh:
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict) and obj.get("fanout") == fid:
                    found.append(obj)
    except OSError:
        pass
    return found


def _session(run):
    return (run["start"] or {}).get("session") or (run["end"] or {}).get("session")


def _live(roots, run):
    from apilane import report
    session = _session(run)
    if not isinstance(session, str) or not report.SESSION.match(session):
        return {}
    return _read(os.path.join(roots.state, "live", session, run["id"] + ".json")) or {}


def _money(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0


def cwd_for(repo=None, dirs=None):
    """Workspace cwd for an API-lane run: `repo`, else `dirs[0]`, else `os.getcwd()`."""
    if isinstance(repo, str) and repo:
        return repo
    if dirs:
        first = next((d for d in dirs if isinstance(d, str) and d), None)
        if first:
            return first
    try:
        return os.getcwd()
    except OSError:
        return None


def failed_shards(roots, run):
    """Failed shard dicts for `run` (from `fanout.json`, else `runs/<fid>-*/run.json`)."""
    end = run.get("end")
    if isinstance(end, dict) and isinstance(end.get("shards"), list):
        return [s for s in end["shards"] if isinstance(s, dict) and s.get("state") == "failed"]
    fid = run["id"]
    base = os.path.join(roots.state, "runs")
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return []
    out = []
    for name in names:
        if not name.startswith(fid + "-") or not _job.ID_RE.match(name):
            continue
        rec = _read(os.path.join(base, name, "run.json"))
        if not isinstance(rec, dict) or rec.get("fanout") != fid or rec.get("state") != "failed":
            continue
        out.append({"label": rec.get("label") or name, "type": rec.get("type"),
                    "state": rec.get("state"), "cost_usd": rec.get("cost_usd"),
                    "estimated": False, "result_path": None, "reason": rec.get("reason"),
                    "model": rec.get("model")})
    return out


def row(roots, run, alive, *, detailed=False):
    """A run's status row (R4)."""
    from apilane import report
    st = state(run, alive)
    start, end = run["start"] or {}, run["end"] or {}
    live = {} if st == "ended" else _live(roots, run)
    shards = report.running_helpers(roots, live, alive) if live else []
    if end:
        done = [s for s in end.get("shards") or [] if isinstance(s, dict)]
        ok = sum(1 for s in done if s.get("state") == "ok")
        failed, spent = len(done) - ok, _money(end.get("spent_usd"))
        total = len(done) if isinstance(end.get("shards"), list) else None
    else:
        ok, failed = report.count(live.get("ok")), report.count(live.get("failed"))
        spent = _money(live.get("spent_usd"))
        listed = live.get("running")
        total = (ok + failed + report.count(live.get("queued")) + len(listed) + len(_waiting(live))
                 if live and isinstance(listed, list) else None)
    out = {"id": run["id"], "state": "ended" if st == "never" else st,
            "tag": start.get("tag", end.get("tag")), "session": _session(run), "pid": start.get("pid"), "started": start.get("at"),
            "ended": end.get("ended"), "rc": end.get("rc"),
            "cwd": start.get("cwd") or end.get("cwd"),
            "budget_usd": _money(start.get("budget_usd", end.get("budget_usd"))),
            "spent_usd": spent,
            "queued": report.count(live.get("queued")) if st == "running" else 0,
            "running": [dict({"run": r, "type": t}, **_phase(live, r)) for r, t, _j in shards],
            "shards_ok": ok, "shards_failed": failed,
            "shards_done": None if total is None else ok + failed, "shards_total": total}
    # a job that names a provider: its name, and on an endpoint its kind, the shards that wait for
    # a place, and the tokens so far; a record without the name reads as before
    for rec in (end, start):
        if isinstance(rec.get("provider"), str) and "provider" not in out:
            out["provider"] = rec["provider"]
            if rec.get("kind") == "endpoint":
                out.update(kind="endpoint", waiting=_waiting(live) if st == "running" else [],
                           tokens=end.get("tokens") if end else add_tokens(
                               r.get("tokens") for r in _run_recs(roots, run["id"])))
    if st == "running" and live.get("phase") == "trial":
        # al24, phase 2: the job's own phase while al23's trial merge runs, and its check's
        out.update(phase="trial", check=live.get("check"), check_sec=live.get("check_sec"))
    if st == "lost":
        from apilane import write as _write
        found = [f for f in (_write.lost(known(roots, name, rec), home=roots.home)
                             for name, rec in _run_named(roots, run["id"])
                             if rec.get("worktree")) if f]
        if found:   # al20 R6: the one record as it was, a list for several writers
            out["write"] = found[0] if len(found) == 1 else found
    if detailed:
        out["helpers"] = _helper_views(roots, run, st, live)
        out.update((k, end[k]) for k in ("overlap", "trial") if k in end)
    return out


def _waiting(live):
    """The shards of a live record that wait for a place: {run, type, label, provider} each."""
    got = live.get("waiting")
    return [w for w in (got if isinstance(got, list) else []) if isinstance(w, dict)]


def _write_recs(roots, fid):
    """Each writing shard's run.json of a fan-out, in shard order; none for a read run."""
    return [rec for rec in _run_recs(roots, fid) if rec.get("worktree")]


def _run_recs(roots, fid):
    """Each shard's run.json of a fan-out, in shard order."""
    return [rec for _name, rec in _run_named(roots, fid)]


def _run_named(roots, fid):
    """(the run folder's own name, its run.json) of each shard of a fan-out, in shard order."""
    out = []
    try:
        names = sorted(n for n in os.listdir(os.path.join(roots.state, "runs"))
                       if n.startswith(fid + "-") and n[len(fid) + 1:].isdigit())
    except OSError:
        return out
    for name in names:
        rec = _read(os.path.join(roots.state, "runs", name, "run.json"))
        if isinstance(rec, dict):
            out.append((name, rec))
    return out


def left(roots, home=None, alive=None):
    """Each worktree a writing run left uncommitted (design/32 F19), from the lane's own run
    records while the state folder holds them: a `commit` that is not `ok`, or none at all. A
    run whose fan-out reads `running` or `starting`, by `row`'s liveness, is skipped: only an
    ended or a lost run has left its worktree. A record whose fan-out folder is gone is read as
    ended. A worktree that is no longer the one the lane made, or that an older lane kept no
    identity of, is named with `unread` and never read as clean (`write.lost`)."""
    from apilane import write as _write
    alive = _alive(alive)
    out = []
    try:
        names = sorted(os.listdir(os.path.join(roots.state, "runs")))
    except OSError:
        return out
    for name in names:
        rec = _read(os.path.join(roots.state, "runs", name, "run.json"))
        if not isinstance(rec, dict) or not rec.get("worktree") or rec.get("commit") == "ok":
            continue
        fid = name.rsplit("-", 1)[0]
        run = read(roots, fid) if _job.ID_RE.match(fid) else None
        if run is not None and state(run, alive) in ("running", "starting"):
            continue
        found = _write.lost(known(roots, name, rec), home=home)
        if found and (found["paths"] or found.get("unread")):
            out.append(dict(found, run=name))
    return out


def by_type(rows):
    counts = {}
    for r in rows:
        for item in r["running"]:
            counts[item["type"]] = counts.get(item["type"], 0) + 1
    return counts


# al19 D1: the paths a reviewer reads before running a check on a lane's branch, since the check
# runs them outside the wall (docs/landing.md item 6): a build file by its name, or anything in a
# folder of scripts, hooks or tool settings.
INSPECT_NAMES = ("Makefile", "setup")
INSPECT_DIRS = ("scripts", "hooks", ".claude", ".github")


def inspect(path):
    """True where `path`, relative to the worktree, is one to read before a check runs it."""
    parts = path.split("/")
    name = parts[-1]
    return (name in INSPECT_NAMES or name.startswith("setup.")
            or any(p in INSPECT_DIRS for p in parts[:-1]))


def _write_shards(roots, run):
    """[(label, type, write record, the shard's run name)] of a run's writing shards: its end's,
    each named by its place in the job (`<id>-<nn>`, as the lane names it), else its shard's
    run.json while the run has none."""
    out = [(s.get("label"), s.get("type"), dict(s["write"], state=s.get("state")),
            "%s-%02d" % (run["id"], n))
           for n, s in enumerate((run["end"] or {}).get("shards") or [], 1)
           if isinstance(s, dict) and isinstance(s.get("write"), dict)]
    if not out and not run["end"]:
        out = [(rec.get("label"), rec.get("type"), rec, name)
               for name, rec in _run_named(roots, run["id"]) if rec.get("worktree")]
    return out


def diff(roots, word, *, session, alive=None):
    """`fanout diff` (al19 D1): each writing shard of the run `word` names, else of this session's
    newest run that has one: its base and head, the files it changed, the `git diff --stat` lines,
    those of them to read before a check, and the gate's command. A shard whose `commit` is not
    `ok` is listed with its commit, no files, `ready` false and no gate (al20 review 2 B2);
    `diff.commit` is raised only where no shard of the run committed, so one writer's is as it
    was."""
    from apilane import write as _write
    if word is not None:
        run = read(roots, check(word))
        if run is None:
            raise RunError("run.unknown", id=word)
    else:
        mine = [r for r in every(roots) if _session(r) == session and _write_shards(roots, r)]
        if not mine:
            raise RunError("diff.none")
        order = _settles(roots)
        run = max(mine, key=lambda r: _ending(r, order))
    shards = _write_shards(roots, run)
    if not shards:
        raise RunError("diff.read", id=run["id"])
    if not any(w.get("commit") == "ok" for _label, _kind, w, _name in shards):
        label, _kind, w, _name = next(s for s in shards if s[2].get("commit") != "ok")
        raise RunError("diff.commit", id=run["id"], label=label or "-",
                       commit=w.get("commit") or "none")
    out = []
    for label, kind, w, name in shards:
        tree, base, head = w.get("worktree"), w.get("from_sha"), w.get("head")
        state = w.get("state") if isinstance(w.get("state"), str) else "unknown"
        if w.get("commit") != "ok":
            out.append({"label": label, "type": kind, "worktree": tree, "branch": w.get("branch"),
                        "base": base, "head": head, "files": [], "stat": [],
                        "inspect_before_check": [], "state": state,
                        "commit": w.get("commit") or "none", "ready": False, "gate": None})
            continue
        where = tree if isinstance(tree, str) and os.path.isdir(tree) else w.get("repo")
        unread = _unread(roots, name, w) if where == tree else None
        if unread:      # review 7: a worker's code may have had it, so no git starts there
            out.append({"label": label, "type": kind, "worktree": tree, "branch": w.get("branch"),
                        "base": base, "head": head, "files": [], "stat": [],
                        "inspect_before_check": [], "state": state, "commit": w.get("commit"),
                        "ready": False, "gate": None, "unread": unread})
            continue
        span = "%s..%s" % (base, head)
        if not isinstance(where, str) or not isinstance(base, str) or not isinstance(head, str):
            raise RunError("diff.git", base=base, head=head, path=tree, why="the record names none")
        rc, names, why = _write.git(where, "diff", "--no-ext-diff", "--no-textconv",
                                     "--name-only", "-z", span)
        rc2, stat, why2 = (rc, b"", why) if rc else _write.git(
            where, "diff", "--no-ext-diff", "--no-textconv", "--stat", span)
        if rc or rc2:
            raise RunError("diff.git", base=base, head=head, path=where,
                           why=_write.first_line(why or why2) or "exit %d" % (rc or rc2))
        files = [n for n in names.decode("utf-8", "replace").split("\0") if n]
        # al20 R11: the lane's own list of the paths a check runs joins this one, and a shard
        # that did not end ok is not offered to the gate
        lanes = set(_write.check_paths(files, []))
        ready = state == "ok"
        out.append({"label": label, "type": kind, "worktree": tree, "branch": w.get("branch"),
                    "base": base, "head": head, "files": files,
                    "stat": stat.decode("utf-8", "replace").splitlines(),
                    "inspect_before_check": [f for f in files if inspect(f) or f in lanes],
                    "state": state, "commit": w.get("commit"), "ready": ready,
                    "gate": "agentik session gate run %s --check" % shlex.quote(tree)
                    if ready else None})
    return run["id"], out


def _unread(roots, name, w):
    """Why the worktree of run `name`, its record `w`, is not read, in `write.lost`'s words;
    None where it is still the one the lane made."""
    from apilane import write as _write
    rec = known(roots, name, w)
    why = _write.same(rec)
    if not why:
        return None
    ours = rec.get(_write.IDENT) is None or _write._ours(rec[_write.IDENT])
    return "%s. %s" % (why, _write.hands_off(rec, ours))


def _settles(roots):
    """{fan-out id: the place of its last settle in the day's log}: the order runs ended in."""
    order = {}
    try:
        with open(os.path.join(roots.state, "usage.jsonl"), encoding="utf-8") as fh:
            for i, line in enumerate(fh):
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict) and obj.get("kind") == "settle":
                    order[obj.get("fanout")] = i
    except OSError:
        pass
    return order


def _newest_ns(path):
    newest = _mtime(path) or 0
    for root, _d, files in os.walk(path):
        for f in files:
            newest = max(newest, _mtime(os.path.join(root, f)) or 0)
    return newest


def _ending(run, order):
    """When a run ended, finer than a second: its `fanout.json`'s mtime in ns (a lost run's newest
    file's), then its settle's place in the log where two still tie (R1-F1). Never its name."""
    if run["end"]:
        at = _mtime(os.path.join(run["folder"], "fanout.json")) or 0
    else:
        at = _newest_ns(run["folder"])
    return at, order.get(run["id"], -1)


def resolve(roots, word, session, alive, verb):
    """The run an ID names, or with none this session's one live run, else its newest ended."""
    if word is not None:
        run = read(roots, check(word))
        if run is None:
            raise RunError("run.unknown", id=word)
        return run
    mine = [r for r in every(roots) if _session(r) == session]
    live = [r for r in mine if state(r, alive) == "running"]
    if len(live) > 1:
        raise RunError("run.two", ids=", ".join(r["id"] for r in live))
    if live:
        return live[0]
    rest = [r for r in mine if state(r, alive) in ("ended", "lost")]
    if verb == "stop" or not rest:
        raise RunError("run.none")
    order = _settles(roots)
    return max(rest, key=lambda r: _ending(r, order))


def named_status(roots, word, *, session, alive=None):
    """The detailed status row and the same record for failure reporting."""
    alive = _alive(alive)
    run = resolve(roots, word, session, alive, "status")
    return row(roots, run, alive, detailed=True), run


def status(roots, word, *, every_run=False, session, alive=None):
    alive = _alive(alive)
    if word is not None:
        runs = [resolve(roots, word, session, alive, "status")]
    elif every_run:
        runs = every(roots)
    else:
        runs = [r for r in every(roots) if _session(r) == session]
    rows = [row(roots, r, alive) for r in runs]
    if every_run:
        now = time.time()
        rows.sort(key=lambda r: _newest(r, now))
    return rows


def _at(v):
    """A record's time in finite epoch seconds, else None: the one guard where `--all` and the
    status line first read a start or an end (review 2, F1). Any value a JSON record can hold
    comes back None or a float, an integer no float can hold included, and never raises."""
    from apilane import report
    try:
        at = report.epoch(v)
    except (OverflowError, ValueError, TypeError):
        return None
    return at if at is not None and math.isfinite(at) else None


def start_at(v, now):
    """A record's start in epoch seconds, or None where it has none it can show (review 1, F1
    and F4): no time, not a finite number, more than a day past `now`, or one `localtime` cannot
    take."""
    at = _at(v)
    if at is None or at > now + 86400:
        return None
    try:
        time.localtime(at)
    except (OverflowError, OSError, ValueError):
        return None
    return at


def end_at(v, began, now):
    """A record's end in epoch seconds, or None (review 2, F2): no finite time, no start, before
    its start, or more than a day past `now`."""
    at = _at(v)
    if at is None or began is None or at < began or at > now + 86400:
        return None
    return at


def _newest(r, now):
    """`--all`'s order (packet al15ab-lane-sight, S4): running and starting runs first, then
    newest first by start; a run with no start (`start_at`) last, by id."""
    at = start_at(r.get("started"), now)
    return (r["state"] not in ("running", "starting"), at is None, -(at or 0.0), r["id"])


def wait(roots, word, *, session, timeout=WAIT_SEC, alive=None, clock=time.monotonic,
         sleep=time.sleep):
    """{kind, run, row}: kind `ended`, `never` (it never started, R1-F4), `lost` (no settle),
    `gone` (a settle, no record) or `running` (past the timeout). It writes, signals and removes
    nothing."""
    alive = _alive(alive)
    run = resolve(roots, word, session, alive, "wait")
    fid = run["id"]
    deadline = clock() + timeout
    while True:
        run = read(roots, fid) or run
        if run["end"]:
            return {"kind": "ended", "run": run, "row": row(roots, run, alive)}
        start = run["start"]
        if not start and state(run, alive) == "never":
            return {"kind": "never", "run": run, "row": row(roots, run, alive)}
        if start and not alive(start.get("pid"), start.get("pid_started")):
            run = read(roots, fid) or run
            if run["end"]:
                return {"kind": "ended", "run": run, "row": row(roots, run, alive)}
            settles = [row for row in usage(roots, fid) if row.get("kind") == "settle"]
            out = {"kind": "gone" if settles else "lost", "run": run, "row": row(roots, run, alive)}
            if settles:
                out["spent_usd"] = _money(settles[-1].get("spent_usd"))
            return out
        if clock() >= deadline:
            return {"kind": "running", "run": run, "row": row(roots, run, alive)}
        sleep(max(0.0, min(0.2, deadline - clock())))


def turn_at(run_dir):
    """R41: the lane's record of `run_dir`'s running turn, its process's pid and start time,
    beside the run's folder in the folder that holds it, which a turn and its check never write
    (as `check.group_at`). The lane writes it as the turn's process starts and removes it at the
    turn's end; a detached stop and a resume read it, never a pid in `run.json`."""
    return os.path.join(os.path.dirname(run_dir), ".%s.turn.json" % os.path.basename(run_dir))


def running_runs(roots, fid, alive, own=False):
    """The `run.json` of each run of this fan-out whose turn's process, as the lane's own record
    of it names it (`turn_at`, R41), lives with its start time, its `pid` and `pid_started` that
    record's: the runs `end_groups` ends, and `fanout resume` waits for (adv-cli B4), that one
    read as `read_own` reads (`own`)."""
    base = os.path.join(roots.state, "runs")
    try:
        names = sorted(os.listdir(base))
    except OSError:
        names = []
    found = []
    for name in names:
        # this job's own helpers, `<id>-<NN>` whole: `a-r2-01` and `a-b-01` are other jobs' of `a`
        if not (name.startswith(fid + "-") and name[len(fid) + 1:].isdigit()
                and _job.ID_RE.match(name)):
            continue
        turn = read_own(turn_at(os.path.join(base, name))) or {}
        pid, known = turn.get("pid"), turn.get("pid_started")
        if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1 or not known \
                or not alive(pid, known):
            continue
        rec = (read_own if own else _read)(os.path.join(base, name, "run.json")) or {}
        rec = dict(rec if isinstance(rec, dict) else {}, pid=pid, pid_started=known)
        rec.setdefault("id", name)
        found.append(rec)
    return found


def end_groups(roots, fid, alive, *, killpg=os.killpg, sleep=time.sleep, clock=time.monotonic):
    """End the process group of each run of this fan-out that reads running and lives with its
    start time: SIGTERM, then SIGKILL after 2 s. Returns how many there were."""
    found = running_runs(roots, fid, alive)
    for rec in found:
        try:
            killpg(rec["pid"], signal.SIGTERM)
        except OSError:
            pass
    deadline = clock() + KILL_SEC
    while found and clock() < deadline and any(
            alive(r["pid"], r.get("pid_started")) for r in found):
        sleep(0.05)
    for rec in found:
        if alive(rec["pid"], rec.get("pid_started")):
            try:
                killpg(rec["pid"], signal.SIGKILL)
            except OSError:
                pass
    return len(found)


def _began(started, pid, at, by=None):
    """n210: `ps` dates `pid`'s start (whole seconds, UTC) from `at`'s second to `by`'s, the clock
    read before the check's start and after it (n369), or to `at`'s next second where the record
    has no `by`: none before `at`'s second (review 1 F2). None where `pid` is not alive."""
    text = started(pid)
    if text is None:
        return None
    try:
        when = calendar.timegm(time.strptime(text, "%a %b %d %H:%M:%S %Y"))
        last = math.floor(float(at)) + 1 if by is None else math.floor(float(by))
        return math.floor(float(at)) <= when <= max(last, math.floor(float(at)) + 1)
    except (TypeError, ValueError, OverflowError):
        return False


def left_checks(roots, fid, alive, *, end=True, started=None, killpg=os.killpg,
                getpgid=os.getpgid, sleep=time.sleep, clock=time.monotonic):
    """n210: each check command's group a killed lane of job `fid` left, from the record
    `check._one` keeps beside a helper's folder while the command runs (n361: never one in the
    folder, which the helper writes): [{run, pid, state}], `state` `ended` (alive with its start
    time and a group of its own: SIGTERM, then SIGKILL after `KILL_SEC`), `running` (the same
    where `end` is False), `gone` (n394, n412: alive with another start time, a leader out of its
    own group, `getpgid` raising, an `at` or `by` that does not read, the start-time read raising
    OSError or a `ps` start text that does not parse: named, never signalled) or
    `leaderless` (n363: its leader exited, its members run: named, never signalled); a group
    with nothing left is not named. With `end` each record but a group's still running is
    removed (n362). [] while the job's lane lives."""
    from apilane import check as _check
    if started is None:
        from apilane.proc import started
    run = read(roots, fid, own=True)
    if run is None or state(run, alive) in ("running", "starting"):
        return []
    base = os.path.join(roots.state, "runs")
    try:
        names = sorted(n for n in os.listdir(base)
                       if re.match(re.escape(fid) + r"-([0-9]{2,}|trial)\Z", n))
    except OSError:
        names = []
    out, live, done = [], [], []
    for name in names:
        path = _check.group_at(os.path.join(base, name))
        rec = read_own(path) or {}
        pid, at = rec.get("pid"), rec.get("at")
        if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
            continue
        try:
            mine = _began(started, pid, at, rec.get("by"))
            mine = mine and getpgid(pid) == pid
        except OSError:
            mine = False
        if mine is None:    # no leader: its members, where any, run on unsignalled
            if not _held(killpg, pid):
                done.append(path)
                continue
            out.append({"run": name, "pid": pid, "state": "leaderless"})
            continue
        out.append({"run": name, "pid": pid, "state": "gone"})
        if mine:
            out[-1]["state"] = "ended" if end else "running"
            live += [pid] if end else []
        done.append(path)
    for pid in live:
        try:
            killpg(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = clock() + KILL_SEC
    while clock() < deadline and any(_held(killpg, pid) for pid in live):
        sleep(0.05)
    for pid in live:
        if _held(killpg, pid):
            try:
                killpg(pid, signal.SIGKILL)
            except OSError:
                pass
    for path in done if end else ():
        try:
            os.unlink(path)
        except OSError:
            pass
    return out


def _held(killpg, pg):
    """The group lives on past its leader; its pid is not reused while it does."""
    try:
        killpg(pg, 0)
    except OSError:     # EPERM on macOS for a group of zombies alone
        return False
    return True


def stop(roots, word, *, session, alive=None, kill=os.kill, killpg=os.killpg, wait_sec=None,
         clock=time.monotonic, sleep=time.sleep):
    """{kind, run, ...}: SIGTERM then SIGCONT to a live run, then as `wait` for `STOP_SEC`, and
    for a run with a writing shard as long again as the lane's commit waits on git's held lock
    (al21b R10); `deaf` when it still runs then, its shards' groups ended, `waited` the seconds
    it waited; `orphans` when its process was gone. It appends nothing to the day's log."""
    alive = _alive(alive)
    run = resolve(roots, word, session, alive, "stop")
    fid = run["id"]
    if run["end"]:
        return {"kind": "ended", "run": run, "row": row(roots, run, alive), "sent": None}
    start = run["start"]
    if not start and state(run, alive) == "never":
        return {"kind": "never", "run": run, "row": row(roots, run, alive), "sent": None}
    if not start:
        raise RunError("run.starting", id=fid, exit=124)    # n355: `--detach`'s field set
    pid, at = start.get("pid"), start.get("pid_started")
    if isinstance(pid, int) and alive(pid, at):
        for sig in (signal.SIGTERM, signal.SIGCONT):
            try:
                kill(pid, sig)
            except OSError:
                pass
        if wait_sec is None:
            from apilane import write as _write
            # review 2 note 4: judged by the job's own record, `start.json`, which a stop always
            # reads; one that does not say `writing` false gets the longer wait
            wait_sec = STOP_SEC + (0 if start.get("writing") is False else _write.LOCK_RETRY_SEC)
        t0 = clock()
        out = wait(roots, fid, session=session, timeout=wait_sec, alive=alive, clock=clock,
                   sleep=sleep)
        out["sent"] = pid
        out["waited"] = max(0.0, clock() - t0)
        if out["kind"] == "running":
            out["kind"] = "deaf"
            out["groups"] = end_groups(roots, fid, alive, killpg=killpg, sleep=sleep, clock=clock)
        return out
    n = end_groups(roots, fid, alive, killpg=killpg, sleep=sleep, clock=clock)
    return {"kind": "orphans", "run": run, "row": row(roots, run, alive), "sent": None,
            "groups": n}


def _age(path, now):
    newest = None
    try:
        newest = os.stat(path).st_mtime
        for root, _dirs, files in os.walk(path):
            for f in files:
                try:
                    t = os.stat(os.path.join(root, f)).st_mtime
                except OSError:
                    continue
                newest = t if newest is None else max(newest, t)
    except OSError:
        return 0.0
    return now - newest


def sweep(roots, *, alive=None, now=None):
    """Prune, once at a fan-out's start; it never raises (R9)."""
    try:
        _sweep(roots, _alive(alive), time.time() if now is None else now)
    except Exception:   # noqa: BLE001 -- a prune never stops a fan-out
        pass


def _swept(path, name, alive, now):
    """True where `_sweep` removes this run's folder: a directory, not a link, older than the week,
    its record's (`name`) pid not alive. `used` asks the same (al26 review 2 B1)."""
    if not os.path.isdir(path) or os.path.islink(path):
        return False
    rec = _read(os.path.join(path, name)) or {}
    return _age(path, now) > WEEK and not alive(rec.get("pid"), rec.get("pid_started"))


def _sweep(roots, alive, now):
    from apilane import check as _check, proc, report
    for kind, name in ((FOLDER, "start.json"), ("runs", "run.json")):
        base = os.path.join(roots.state, kind)
        try:
            names = os.listdir(base)
        except OSError:
            continue
        for n in names:
            path = os.path.join(base, n)
            if not n.startswith(".") and _swept(path, name, alive, now):
                shutil.rmtree(path, True)
        for n in names if kind == "runs" else ():
            # n377: a check's group record beside a run folder goes once that folder is gone and
            # the record is a week old; a live run writes and removes it while its check runs.
            # n409: its temporary names (`_write_log`'s, `_unmark`'s), regular files only, go once
            # `ps` names no process at their writer's pid, whatever their age; a read that fails
            # is never "dead" (review 1 F1): `ps` must run and name no process (n418); nothing is
            # signalled
            m = re.match(r"\.(.+)\.%s(?:\.(?:tmp|unmark)\.([0-9]+)\.[0-9]+)?\Z"
                         % re.escape(_check.GROUP), n)
            path = os.path.join(base, n)
            if m and m.group(2):
                try:
                    reg = stat.S_ISREG(os.lstat(path).st_mode)
                except OSError:
                    reg = False
                if reg and int(m.group(2)) != os.getpid() and proc.presence(m.group(2)) == "absent":
                    _unlink(path)
                continue
            try:
                old = m and now - os.lstat(path).st_mtime > WEEK
            except OSError:
                old = False
            if old and not os.path.lexists(os.path.join(base, m.group(1))):
                _unlink(path)
    base = os.path.join(roots.state, "live")
    try:
        sessions = os.listdir(base)
    except OSError:
        return
    for s in sessions:
        d = os.path.join(base, s)
        if os.path.islink(d) or not os.path.isdir(d):
            continue
        for path, rec in report.records(d):
            if rec.get("ended"):
                at = report.epoch(rec.get("ended"))
                if at is not None and now - at > DAY:
                    _unlink(path)
                continue
            if alive(rec.get("pid"), rec.get("pid_started")):
                continue
            if report.running_helpers(roots, rec, alive):
                continue
            beat = report.epoch(rec.get("beat"))
            if _age(path, now) > DAY and (beat is None or now - beat > DAY):
                _unlink(path)
        try:
            os.rmdir(d)
        except OSError:
            pass


def _unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


# -- al24: the job's events followed (R7), and the result a harness reads (R8) -------------------

def watch(roots, word, *, session, since=0, alive=None, clock=time.monotonic, sleep=time.sleep):
    """Yield ("event", obj) for each event of the job after `since`, whole lines alone, until
    the job ends; ("wait", obj) once each time a shard of it begins to wait for a place of its
    provider's, read from the live record and no line of the events file, so it has no `n`; then ("end", what `wait` gives at that moment). A job that ended yields its
    events and ends; a lost one ends when `state` reads it lost."""
    from apilane import progress as _progress
    alive = _alive(alive)
    run = resolve(roots, word, session, alive, "watch")
    fid = run["id"]
    path = os.path.join(run["folder"], _progress.NAME)
    offset, ident, waits = 0, None, set()
    while True:
        run = read(roots, fid) or run
        st = state(run, alive)
        # n188: an events file made again, or cut, is read from its start
        got, offset, ident = _progress.follow(path, offset, ident)
        for obj in got:
            n = obj.get("n")
            if isinstance(n, int) and not isinstance(n, bool) and n > since:
                yield "event", obj
        if st == "running" and (run["start"] or {}).get("kind") == "endpoint":
            here = _waiting(_live(roots, run))
            for w in here:
                if w.get("run") not in waits:
                    yield "wait", dict(w, event="place.wait")
            waits = {w.get("run") for w in here}
        if st in ("ended", "lost", "never"):
            yield "end", wait(roots, fid, session=session, timeout=0, alive=alive)
            return
        sleep(0.2)


RESULT_MAX = 16 * 1024


def _regular(path):
    try:
        st = os.lstat(path)
        return stat.S_ISREG(st.st_mode) and st.st_nlink == 1    # n201
    except OSError:
        return False


def _cut(text, limit=RESULT_MAX):
    raw = text.encode("utf-8")
    return raw[:limit].decode("utf-8", "ignore") if len(raw) > limit else text


def _result_text(path):
    """The helper's last message: the result object's `result`, or None."""
    obj = read_own(path) if isinstance(path, str) else None
    text = (obj or {}).get("result")
    return text if isinstance(text, str) else None


def _secs(a, b):
    from apilane import report
    try:
        x, y = report.epoch(a), report.epoch(b)
    except (OverflowError, ValueError, TypeError):
        return None
    return round(y - x, 1) if x is not None and y is not None and y >= x else None


def helper(roots, shard, repo=None):
    """One helper's object for a harness (al24 R8): every key the record holds, carried, then
    `state`, `verify`, `commit`, `branch`, `head`, `from_sha`, `paths`, `rounds`, `turns`,
    `cost_usd`, `seconds`, `result` (cut to 16 KB on a byte bound), `result_path`,
    `events_path`, `logs` and `next`."""
    s = dict(shard) if isinstance(shard, dict) else {}
    w = s.get("write") if isinstance(s.get("write"), dict) else {}
    run_id = s.get("run") or w.get("id")
    rec = {}
    run_dir = None
    if isinstance(run_id, str) and run_id not in ("", ".", "..") and "/" not in run_id:
        run_dir = os.path.join(roots.state, "runs", run_id)
        rec = read_own(os.path.join(run_dir, "run.json")) or {}
    out = dict(w)
    out.update({k: v for k, v in s.items() if k != "write"})
    v = w.get("verify") if isinstance(w.get("verify"), dict) else None
    text = _result_text(s.get("result_path"))
    events = sorted(n for n in (os.listdir(run_dir) if run_dir and os.path.isdir(run_dir)
                                else []) if n.startswith("events-") and n.endswith(".jsonl")
                    and _regular(os.path.join(run_dir, n)))
    out.update({
        "state": s.get("state", w.get("state")), "verify": v, "commit": w.get("commit"),
        "branch": w.get("branch"), "head": w.get("head"), "from_sha": w.get("from_sha"),
        "paths": w.get("paths"), "rounds": (v or {}).get("rounds"),
        "turns": rec.get("turns_sum", rec.get("turns", (rec.get("stream") or {}).get("turns"))),
        "cost_usd": s.get("cost_usd", rec.get("cost_usd")),
        "seconds": _secs(rec.get("started"), rec.get("ended")),
        "result": None if text is None else _cut(text), "result_path": s.get("result_path"),
        "events_path": [os.path.join(run_dir, n) for n in events] if events else None,
        "logs": [c.get("log") for c in (v or {}).get("commands") or []
                 if isinstance(c, dict) and c.get("log")]})
    # an endpoint's helper: the sum of its turns, as the job's own record has it once it ended
    counts = s["tokens"] if "tokens" in s else rec.get("tokens")
    if isinstance(counts, dict):
        out["tokens"] = counts
    nxt = []
    repo = w.get("repo") or repo
    # al25 R11: a writing helper that is not kept by `fanout resume`'s rule is resumed with it,
    # and is given that line alone: no merge of failing work, no removal of the branch the
    # resume starts from (adv-cli B1)
    fid = rec.get("fanout") or s.get("fanout") or (
        re.sub(r"-[0-9]{2}\Z", "", run_id) if isinstance(run_id, str) else None)
    keep = _kept(out, v)
    if w.get("branch") and repo and fid and not keep:
        nxt.append("agentik agents fanout resume %s" % shlex.quote(fid))
    else:
        if w.get("branch") and repo and w.get("commit") == "ok" and keep:
            nxt.append("git -C %s merge --no-ff %s" % (shlex.quote(repo),
                                                       shlex.quote(w["branch"])))
        if w.get("worktree") and repo:
            nxt.append("git -C %s worktree remove %s" % (shlex.quote(repo),
                                                         shlex.quote(w["worktree"])))
        if w.get("branch") and repo:
            nxt.append("git -C %s branch -D %s" % (shlex.quote(repo), shlex.quote(w["branch"])))
    out["next"] = nxt
    return out


def _kept(out, v):
    """`fanout resume`'s rule (al25 R4): verified where the helper had a check, else `ok` with
    commit `ok`; a `verify` that reads `no-check` is no check (adv-cli B3, B6)."""
    if v is not None and v.get("why") != "no-check":
        return v.get("proof") == "verified" and out.get("state") == "ok"
    return out.get("state") == "ok" and out.get("commit") == "ok"


def helpers(roots, end):
    """Each shard of an ended job's record as `helper` gives it."""
    shards = end.get("shards") if isinstance(end, dict) else None
    out = []
    for n, s in enumerate(shards if isinstance(shards, list) else [], start=1):
        if isinstance(s, dict):
            s = dict(s)
            s.setdefault("run", "%s-%02d" % (end.get("id"), n))
            out.append(helper(roots, s))
    return held(out)


def held(out):
    """`out`, where a helper's `next` names `fanout resume`, with each `branch -D` line left out
    of the others': the resume keeps their branches by name (review 1 N2)."""
    if any(x.startswith("agentik agents fanout resume ") for h in out for x in h.get("next") or []):
        for h in out:
            h["next"] = [x for x in h.get("next") or [] if not _branch_d(x)]
    return out


def _branch_d(line):
    """True for a `git -C REPO branch -D BRANCH` line as `helper` writes it, read as its words
    (n283): a quoted path that holds " branch -D " is one word, and its line stays."""
    try:
        argv = shlex.split(line)
    except ValueError:
        return False
    return len(argv) == 6 and argv[:2] == ["git", "-C"] and argv[3:5] == ["branch", "-D"]


def _phase(live, run_id):
    """al24 R5: a running helper's phase from the live record, where it says one."""
    for v in live.get("shards") or [] if isinstance(live, dict) else []:
        if isinstance(v, dict) and v.get("run") == run_id and isinstance(v.get("phase"), str):
            return {"phase": v["phase"]}
    return {}


def helpers_of(roots, fid, alive=None):
    """Each helper of a job: `helper`'s objects once it ended, else the live record's views. In
    a job neither running nor starting (lost), a helper with a `shard.end` reads as `helper`
    gives it, one with none reads the job's state and `next` names `fanout resume ID` for a
    writer, a queued one too (adv-cli B5, n287 N5). The default liveness check compares the
    start time too, so a recycled pid cannot keep a helper running."""
    run = read(roots, fid)
    if run is None:
        return []
    st = state(run, _alive(alive))
    return _helper_views(roots, run, st, {} if st == "ended" else _live(roots, run))


def _helper_views(roots, run, st, live):
    if run["end"]:
        return helpers(roots, run["end"])
    fid = run["id"]
    views = [v for v in live.get("shards") or [] if isinstance(v, dict)]
    if st in ("running", "starting"):
        return [running_helper(roots, fid, v) for v in views]
    from apilane.progress import events, shard_ends
    got = shard_ends(events(run["folder"]))
    out = []
    for v in views:
        rid = v.get("run")
        if isinstance(rid, str) and rid in got:
            out.append(helper(roots, dict(got[rid], run=rid)))
            continue
        h = running_helper(roots, fid, v)
        h["state"] = st
        h["next"] = ["agentik agents fanout resume %s" % shlex.quote(fid)] if (
            h.get("worktree") or h.get("branch") or _job.writes(h.get("type"))) else []
        out.append(h)
    return held(out)


ENDED_KEYS = ("state", "verify", "commit", "branch", "head", "from_sha", "paths", "rounds",
              "turns", "cost_usd", "seconds", "result", "result_path", "events_path", "logs",
              "next")
# review 1 B2: the shard record's and the write record's own keys, None until the job ends but
# for the ones the live view holds (`worktree`, `repo`, `from`, `model`)
RECORD_KEYS = ("worktree", "repo", "from", "model", "estimated", "reason", "refused", "ignored")


def running_helper(roots, fid, view):
    """al26 R8 (n193): a running helper's live view with every key of an ended one's beside it:
    what is known so far holds its value (the view's own keys keep theirs; `events_path` and
    `logs` as `helper` reads the folder), what is not known yet is None, and `next` the watch
    and wait lines. A helper done inside the running job reads its own end state (review 1 B4)."""
    run_id = view.get("run")
    known = helper(roots, {"run": run_id}) if isinstance(run_id, str) else {}
    out = {k: None for k in ENDED_KEYS + RECORD_KEYS}
    out.update((k, known.get(k)) for k in ("turns", "cost_usd", "events_path", "logs")
               + (("tokens",) if "tokens" in known else ()))
    if view.get("phase") == "done" and isinstance(run_id, str) and "/" not in run_id:
        # n223: a helper done in a running job reads the proof and commit its record holds
        rec = read_own(os.path.join(roots.state, "runs", run_id, "run.json")) or {}
        out.update((k, rec[k]) for k, kind in (("verify", dict), ("commit", str))
                   if isinstance(rec.get(k), kind))
    out.update(view)
    if out.get("state") is None:
        out["state"] = "running"
    out["next"] = ["agentik agents fanout watch %s" % shlex.quote(fid),
                   "agentik agents fanout wait %s" % shlex.quote(fid)]
    return out
