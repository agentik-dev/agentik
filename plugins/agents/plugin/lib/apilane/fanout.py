"""The fan-out: its plan (the dry run) and its run, in one order, always.

design/21 items 18, 20, 24 to 26. The order: the plan (the job, both
ceilings, the dirs), the probe, the key, the reservation, synced, and only
then the first shard. A writing job (design/32 B6) makes its worktree after the reservation and
before its one shard, and the lane's commit runs once that shard's process has ended. A fan-out that dies after its reservation has already
counted whole for its day; a stop's handler only makes the figure smaller.
Nothing here prints: it calls the `emit` it was handed, returns a value, or
raises an error with a `code` (seams section 2). Another row's function is a
keyword argument whose default, None, imports the real one inside the call.
"""
import collections
import json
import math
import os
import re
import signal
import threading
import time

from apilane import job as _job
from apilane import ledger
from apilane import pool as pools
from apilane import progress as _progress
from apilane import runs as _runs

LIVE_SCHEMA = "agentik.api.live/1"
BEAT_SEC = 10
CHECK_BEAT_SEC = 1    # n203: the live record's rewrite while a helper's check command runs
STOP_GRACE_SEC = 2
# How long the end of a job on an endpoint waits, over all its helpers, for a turn that a stop ended
# to write its counts. With the stop's own two graces it stays inside `runs.STOP_SEC`.
COUNTS_SEC = 4
SESSION_RE = re.compile(r"^[A-Za-z0-9-]{1,128}\Z")
STOP_SIGNALS = ("SIGINT", "SIGTERM", "SIGHUP")

FanoutResult = collections.namedtuple(
    "FanoutResult", "id rc spent_usd budget_usd shards write overlap trial",
    defaults=(None, None, None))
ShardResult = collections.namedtuple(
    "ShardResult", "label type state cost_usd estimated result_path reason model")
# a shard's result in a job that names a provider: its name, and on an endpoint the sum of its
# turns' tokens, by kind
ProviderResult = collections.namedtuple(
    "ProviderResult", ShardResult._fields + ("provider", "tokens"), defaults=(None, None))


class FanoutError(Exception):
    def __init__(self, code, **fields):
        Exception.__init__(self, code)
        self.code = code
        self.fields = fields

    def __str__(self):
        return self.code


def _quiet(*_a, **_k):
    return None


def session_name(session):
    """The session as the records name it: the id when it is at most 128
    letters, digits and dashes, else `none`."""
    if isinstance(session, str) and SESSION_RE.match(session):
        return session
    return "none"


def _floors(job):
    from apilane import types as _types
    return [_types.floor(s.type, getattr(s, "fable", False)) for s in job.shards]


def floored(job):
    """(job, raised): the job raised to its floors (al17 B1), `budget_usd` to the sum of its
    shards' floors and a given `max_shard_usd` to the largest; `raised` is None when nothing
    moved, else {key: [from, to]} of what did. A job is never refused for its floors."""
    floors = _floors(job)
    if not floors:
        return job, None
    raised = {}
    need = round(sum(floors), 6)
    if job.budget_usd < need - 1e-9:
        raised["budget_usd"] = [job.budget_usd, need]
    top = max(floors)
    if job.max_shard_usd is not None and job.max_shard_usd < top - 1e-9:
        raised["max_shard_usd"] = [job.max_shard_usd, top]
    if not raised:
        return job, None
    return job._replace(**{k: v[1] for k, v in raised.items()}), raised


def asked_usd(job, raised):
    """The budget the job asked, before its raise to its floors (review 1 F1)."""
    return (raised or {}).get("budget_usd", [job.budget_usd])[0]


def day_warn(budget, asked, day_sum, max_day, hard):
    """[the day's warning] or []: `raise.day` where the raise alone takes the day past its hard
    bound, else `soft.day` past its ceiling (al17 B2, review 1 F1)."""
    fields = {"budget_usd": budget, "asked_usd": asked, "day_sum_usd": day_sum,
              "max_day_usd": max_day, "hard_usd": hard}
    if budget + day_sum > hard + 1e-9:
        return [dict(fields, code="raise.day")]
    if budget + day_sum > max_day + 1e-9:
        fields.pop("asked_usd")
        return [dict(fields, code="soft.day")]
    return []


def levels(p):
    """The month's levels a plan says (al17 B3), to mark once shown."""
    return [m["level"] for m in p.get("month") or [] if "level" in m]


def notices(p, late=None):
    """A plan's notices as a JSON's fields (review 1 F4): `raised`, `warn` (with a day warning
    first said at the reserve) and `month`, each only when there is one."""
    p = p or {}
    out = {}
    if p.get("raised"):
        out["raised"] = p["raised"]
    warn = list(p.get("warn") or []) + list(late or [])
    if warn:
        out["warn"] = warn
    if p.get("month"):
        out["month"] = p["month"]
    return out

def _collect(refusals, fn, default=None):
    """fn(), or with a list for `refusals` (al26 R1) its coded refusal appended and `default`
    returned, so the plan goes on to the next; without one the refusal is raised, as at 1.25.0."""
    if refusals is None:
        return fn()
    try:
        return fn()
    except Exception as e:      # noqa: BLE001 -- only a refusal with its code is collected
        if not isinstance(getattr(e, "code", None), str):
            raise
        _refuse(refusals, e)
        return default


def provider_of(p):
    """What a job's records say of its provider, from its plan `p`: {} where nothing named one;
    else `provider`, the name (several joined by a comma), and on an endpoint `kind`."""
    names = [s["provider"] for s in (p or {}).get("shards") or [] if s.get("provider")]
    if not names:
        return {}
    return dict({"provider": ", ".join(dict.fromkeys(names))},
                **({"kind": "endpoint"} if p.get("kind") == "endpoint" else {}))


def _refuse(refusals, e):
    """Tw4 n219: a refusal equal to one listed, by code and fields, is one fault, listed once."""
    if refusals is None:
        raise e
    if not any(getattr(r, "code", None) == e.code
               and getattr(r, "fields", None) == getattr(e, "fields", None) for r in refusals):
        refusals.append(e)


def capped(job, lane):
    """Tw4 n219: the job with each check cap it asks past (`check.cap`) at the user file's, so
    the bound is judged as it holds once that one fault is mended, never listed a second time."""
    c = getattr(job, "check", None) or {}
    over = {}
    for key, setting, default in (("wall_sec", "check_wall_sec", 600),
                                  ("memory_mb", "check_memory_mb", 4096)):
        cap = getattr(lane, setting, None) or default
        if isinstance(c, dict) and c.get(key) is not None and c[key] > cap:
            over[key] = cap
    return job._replace(check=dict(c, **over)) if over else job


def plan(job, *, lane, roots, models=None, check_dirs=None, now=None, refusals=None, start=None,
         keep=None):
    """The dry run: refuse in R6's order, or return what would run. It opens no key, runs no
    probe, writes no file and makes no folder; it starts the check's commands once each, where
    the probe record holds a proved check pass, and nothing else (al28; `start` as `check_plan`
    takes it). With a list for `refusals` (al26 R1) every refusal is appended in that order and
    the plan is returned.

    Each shard's provider is chosen first (`choose.choices`). Shards that are all key-billed are
    planned as before, under `api.enabled` and the ceilings; on an endpoint, which has no price,
    the plan reads no day's and no month's sum, applies no floor and shows no grant, and its `kind`
    is `endpoint` (`mixed`, or `unknown` where a choice was refused, beside the refusals alone).
    `keep`, a list, takes the choices: the run starts its workers on them, never on a second read."""
    from apilane import choose as _choose
    off = FanoutError("lane.off", config=roots.config)
    if lane.enabled is not True and not _choose.endpoints(roots):
        raise off
    chosen = _choose.choices(job, roots=roots, refuse=lambda e: _refuse(refusals, e))
    if keep is not None:
        keep.extend(chosen)
    kinds = {c.kind for c in chosen}
    if {"anthropic", "endpoint"} <= kinds:
        _refuse(refusals, FanoutError("provider.kinds", **{
            k: ", ".join(sorted({c.name for c in chosen if c.kind == k}))
            for k in ("anthropic", "endpoint")}))
    if "anthropic" in kinds and lane.enabled is not True:
        raise off
    billed = kinds == {"anthropic"}
    kind = None if billed else "endpoint" if kinds == {"endpoint"} else \
        "unknown" if None in kinds else "mixed"
    raised = None
    if billed and job.budget_usd is None:
        _refuse(refusals, _job.JobError("job.shape", field="budget_usd", why="missing"))
        billed = False
    if billed:
        job, raised = floored(job)
    w = None
    from apilane import write as _write
    if _write.writing(job):
        # write.* before the money checks (design/32 A4)
        w = _collect(refusals, lambda: _write.plan(job, lane, roots))
        if w is not None:
            w = w[0] if len(w) == 1 else w        # al20 R4: one record a shard, the one as it was
    if check_dirs is None:
        from apilane import wall
        check_dirs = wall.check_dirs
    dirs = _collect(refusals, lambda: list(check_dirs(list(job.dirs), home=roots.home)),
                    list(job.dirs))
    # al21b R2, R3, R9: before the money checks
    ck = check_plan(job, lane, roots, refusals=refusals, start=start)
    if models is None:
        from apilane import types as _types
        models = {name: _types.model(name, lane=lane) for name in _types.TYPES}
    out = {"id": job.id}
    warn, said = [], None
    if billed:
        spend, grants, warn = _money(job, raised, lane, roots, now, refusals)
        out.update(spend)
    out["dirs"] = dirs
    out["shards"] = [_shard_plan(s, c, models) for s, c in zip(job.shards, chosen)]
    if billed:
        for row, grant in zip(out["shards"], grants):
            row.update(grant)
    if any(c.by != _choose.DEFAULT for c in chosen):
        for row, c in zip(out["shards"], chosen):
            row.update(provider=c.name, chosen_by=c.by)
    if kind is not None:
        out["kind"] = kind
        unused = {k: getattr(job, k) for k in ("budget_usd", "max_shard_usd")
                  if getattr(job, k) is not None}
        if unused and kind == "endpoint":
            out["unused"] = unused
    elif any(c.idle for c in chosen):       # R29: today's models and limits stand
        out["unused"] = {c.name: list(c.idle) for c in chosen if c.idle}
    if w is not None:
        out["write"] = w
    if ck is not None:
        out["check"] = ck
    if raised:
        out["raised"] = raised
    if warn:
        out["warn"] = warn
    if billed:
        from apilane import month as _month
        said = _month.notices(roots, lane, now=now)     # al17 B3: read here, marked by a run
    if said:
        out["month"] = [dict(f, code=c) for c, f in said]
    return out


def _shard_plan(shard, choice, models):
    """A shard's line of the plan, its money and its provider aside: on an endpoint the model and
    the tokens a turn that `provider.make` gives, else the type's model, or Fable where asked."""
    row = {"label": shard.label, "type": shard.type}
    if choice.kind == "endpoint":
        row["model"] = choice.endpoint.model
        if choice.endpoint.max_total_tokens is not None:
            row["max_total_tokens"] = choice.endpoint.max_total_tokens
    elif choice.kind is None:
        row["model"] = None
    else:
        row["model"] = models.get(shard.type)
        if getattr(shard, "fable", False) is True:      # al16 T3: the shard asked for Fable
            from apilane import types as _types
            row["model"] = _types.FABLE
    return row


def _money(job, raised, lane, roots, now, refusals):
    """(the plan's sums, each shard's grant and ceiling, its warnings) of a key-billed job."""
    from apilane.config import SOFT
    asked = asked_usd(job, raised)
    warn = []       # al17 B2: past a ceiling warns, past SOFT times it refuses
    # review 1 F1: the hard bounds judge the budget as asked; a raise past one warns and runs
    hard = round(lane.max_fanout_usd * SOFT, 6)
    if asked > hard + 1e-9:
        _refuse(refusals, FanoutError("budget.fanout", budget_usd=asked,
                                      max_fanout_usd=lane.max_fanout_usd, hard_usd=hard))
    elif job.budget_usd > hard + 1e-9:
        warn.append({"code": "raise.fanout", "budget_usd": job.budget_usd, "asked_usd": asked,
                     "max_fanout_usd": lane.max_fanout_usd, "hard_usd": hard})
    elif job.budget_usd > lane.max_fanout_usd + 1e-9:
        warn.append({"code": "soft.fanout", "budget_usd": job.budget_usd,
                     "max_fanout_usd": lane.max_fanout_usd, "hard_usd": hard})
    day_sum = ledger.day(roots, now=now)["sum_usd"]
    hard = round(lane.max_day_usd * SOFT, 6)
    if asked + day_sum > hard + 1e-9:
        _refuse(refusals, FanoutError("budget.day", budget_usd=asked, day_sum_usd=day_sum,
                                      max_day_usd=lane.max_day_usd, hard_usd=hard))
    else:
        warn.extend(day_warn(job.budget_usd, asked, day_sum, lane.max_day_usd, hard))
    worst = pools.BudgetPool(job.budget_usd)
    floors = _floors(job)
    asks = pools.wants(job.max_shard_usd, job.budget_usd, floors)
    grants = []
    for n, asked in enumerate(asks):
        grant = worst.reserve(pools.capped(asked, worst.available, sum(floors[n + 1:]), floors[n]))
        worst.settle(grant, grant)
        grants.append({"grant_usd": round(grant, 6),
                       "ceiling_usd": round(grant / pools.OVERSHOOT, 6)})
    return ({"budget_usd": job.budget_usd, "day_sum_usd": day_sum,
             "worst_usd": round(worst.settled, 6)}, grants, warn)


def check_plan(job, lane, roots, refusals=None, start=None):
    """A job's check as the plan holds it, or None where no shard has one (al21b R2, R3, R9):
    the caps judged against the user file's (`check.cap`), each shard's commands resolved as the
    runner resolves them (`check.command`), and the job's bound (`job.long.check`). Al28: where
    the probe record holds a proved check pass, each command is then started once
    (`check_starts`, `check.start`); where the pass failed or is owed nothing is started, so
    `check.unproved` stays first. `start` is a callable of `check.start`'s shape, None for it,
    False to hold the start back (the run starts after its own `check_probe`)."""
    from apilane import check as _check, job as _job
    if not _job.has_check(job):
        return None
    c = getattr(job, "check", None) or {}
    for key, setting, default in (("wall_sec", "check_wall_sec", 600),
                                  ("memory_mb", "check_memory_mb", 4096)):
        cap = getattr(lane, setting, None) or default
        if c.get(key) is not None and c[key] > cap:
            _refuse(refusals, FanoutError("check.cap", key=key, value=c[key], cap=cap,
                                          setting="api." + setting))
    rounds, wall, memory, cjobs = _runs.check_caps(job, lane)
    entries = _check.lane_path()
    # al21b review 1 B2: what `check.run` would refuse from the job's own words is refused here,
    # before anything is reserved: each variable (`check.env`), each command (`check.command`),
    # and a command whose argv and variables alone pass the system's limit
    reads, env = _job.check_view(job)
    extra = _collect(refusals, lambda: _check.pairs(env), [])
    if c.get("read"):       # refused as a job's folder is, and before anything is reserved
        from apilane import wall as _wall
        _collect(refusals, lambda: _wall.check_dirs(list(c["read"].values()), home=roots.home),
                 None)
    from apilane import probe as _probe
    py = _probe._launch_python()
    shards = []
    for n, s in enumerate(job.shards, 1):
        cmds = _job.shard_check(job, s)
        got = []
        # review 2 note 2: counted as the run counts it, by the one function, with the shard's
        # own check folder and the wall's words held back
        check_dir = os.path.join(os.path.realpath(os.path.join(
            roots.state, "runs", "%s-%02d" % (job.id, n))), _check.CHECK)
        words = [x for pair in _check.variables(check_dir, entries, extra) for x in pair]
        for a in cmds or ():
            argv = _collect(refusals, lambda: _command(reads, roots, a, entries, words, py))
            if argv is not None:
                got.append(argv)
        shards.append(got if cmds else None)
    n, sec = _collect(refusals, lambda: _runs.check_bound(capped(job, lane), lane), (None, None))
    out = {"wall_sec": wall, "memory_mb": memory, "rounds": rounds, "jobs": cjobs,
           "env": sorted((c.get("env") or {}).keys()), "bound_sec": sec, "shards": shards}
    if c.get("read"):
        out["read"] = {k: env[k] for k in c["read"]}
    if start is not False and check_on_file(roots) == []:
        check_starts(job, roots, out, refusals=refusals, start=start, keep=True)
    return out


_STARTED = {}     # n294, n335: the plan's starts that passed, each the job it was planned for


def check_starts(job, roots, ck, *, refusals=None, start=None, keep=False):
    """Al28: each distinct resolved command of `ck`, the plan's `check`, started once in the
    runner's sandbox (`check.start`: the platform's own wall, never a stand-in a run was given,
    a temporary folder that holds an empty placeholder for each path tracked at the shard's base,
    cut at `check.START_SEC`, its output discarded); an exit of 126 or 127 with no cut is
    `check.start`, the command could not start there. Any other exit, a cut and a refusal of the
    runner pass. Where the base is not read, or tracks more than `check.START_PATHS` paths, its
    shards' commands are not started: the plan passes, as where nothing is proved. N294: with
    `keep` (`check_plan`'s call alone, tw28 review 1 note 1) a start that passed is kept in
    `_STARTED` for the next call in this process with the same start, command, base and caps (the
    CLI's run after its plan), which takes it in place of a second start; a refused start, or one
    that returned None (note 2), is never kept. N335: a plan's call drops what an earlier one
    kept, and a run's takes a pass only for an equal job and drops every other. N343: the start's
    kept placeholder folder is removed on return, as no later call reuses it."""
    from apilane import check as _check
    if start is None:
        start = _check.start
    if keep:
        _STARTED.clear()
    try:
        _starts(job, roots, ck, refusals, start, keep)
    finally:
        if not keep:
            _STARTED.clear()
        _check._drop_kept()


def _starts(job, roots, ck, refusals, start, keep):
    from apilane import check as _check
    dirs, env = _job.check_view(job)
    seen, trees = [], {}
    if getattr(job, "providers", None) is not None:     # what the plan showed, no part of the job
        job = job._replace(providers=None, kinds=None)
    for shard, got in zip(job.shards, ck.get("shards") or ()):
        base = _start_base(job, shard) if got else None
        if base is None:
            continue
        if base not in trees:
            trees[base] = _start_tree(job, base)
        if trees[base] is None:
            continue
        for argv in got:
            if (argv, base) in seen:
                continue
            seen.append((argv, base))
            key = (start, repr((argv, base, dirs, sorted(env.items()), ck.get("memory_mb"),
                                roots.home)))
            if not keep and _STARTED.pop(key, None) == job:
                continue
            rec = start(list(argv), dirs=dirs, env=env, memory_mb=ck.get("memory_mb") or 4096,
                        home=roots.home, tree=trees[base])
            if isinstance(rec, dict) and not rec.get("cut") and rec.get("exit") in (126, 127):
                _refuse(refusals, FanoutError("check.start", command=_check.shown_bytes(argv),
                                              exit=rec["exit"]))
            elif keep and rec is not None:
                _STARTED[key] = job


def _start_base(job, shard):
    """Al28 build 2: the commit a shard's worktree starts at, as `write.plan` resolves it (the
    shard's own `from`, a resumed job's base, else the job's `from` branch), or None."""
    from apilane import write as _write
    repo = getattr(job, "repo", None)
    if not isinstance(repo, str) or not repo:
        return None
    real = os.path.realpath(repo)
    ref, res = getattr(shard, "from_ref", None), getattr(job, "resume", None)
    if ref is not None:
        return _write.resolve(real, ref)
    if res:
        return _write.resolve(real, res["base"])
    return _write._local_branch(real, job.from_branch)


def _start_tree(job, sha):
    """Al28 build 2: the `(mode, path)` of each path tracked at `sha` in the job's repo
    (`git ls-tree -r --full-tree`), or None where git fails or past `check.START_PATHS` paths."""
    from apilane import check as _check, write as _write
    rc, out, _err = _write.git(os.path.realpath(job.repo), "ls-tree", "-r", "-z", "--full-tree",
                               sha)
    if rc != 0:
        return None
    tree = []
    for item in out.split(b"\0"):
        head, tab, rel = item.partition(b"\t")
        if not tab:
            continue
        tree.append((head.split(b" ", 1)[0].decode("ascii", "replace"), os.fsdecode(rel)))
        if len(tree) > _check.START_PATHS:
            return None
    return tree


def _command(reads, roots, a, entries, words, py):
    """One check command resolved as the runner resolves it, or its `check.command` refusal."""
    from apilane import check as _check
    argv, folder = _check.resolve(list(a), entries, roots.home)
    size = _check.exec_bytes(argv, words=words, python=py, entries=entries,
                             reads=list(reads) + [folder])
    if size > _check.ARG_ROOM:
        raise _check.CheckError(
            "check.command", command=_check._shown(list(a))[:200],
            why="%d bytes of argv and variables, past the system's limit of %d"
            % (size, _check.ARG_ROOM))
    return argv


def probes_on_file(roots, job, check):
    """al26 R1: whether the probe's passes the job needs hold, read from its record and running
    nothing: `held`, `owed` (the run makes the pass first), `failed` (the record's pass failed;
    a reader's or writer's is made again by the run, a check's refuses) or `unneeded`; and the
    record's `cli_version`, the one each pass is judged for, since the plan runs no CLI."""
    from apilane import probe, types as _types
    rec = probe.read(roots) or {}
    version = rec.get("cli_version") if isinstance(rec.get("cli_version"), str) else None
    # review 1 B3: a record of this schema, format and version whose pass failed reads `failed`
    ours = (rec.get("schema") == probe.SCHEMA and rec.get("format") == probe.FORMAT
            and version is not None)
    out = {"cli_version": version,
           "reader": "held" if probe._passes(rec, version)
           else "failed" if ours and rec.get("ok") is False else "owed"}
    names = writer_types(job) if getattr(job, "repo", None) else []
    got = [probe.writer_verdict(rec, version, _types.TYPES[n]) for n in names]
    out["writer"] = ("unneeded" if not names else "held" if all(g is True for g in got)
                     else "failed" if any(isinstance(g, str) for g in got) else "owed")
    if not check:
        out["check"] = "unneeded"
    else:
        failed = check_on_file(roots)
        out["check"] = "owed" if failed is None else "failed" if failed else "held"
    return out


def check_on_file(roots):
    """What the probe record says of the check pass, running nothing (al21b review 1 N4, N5):
    None where a pass is owed (`probe.check_owed`; the run makes it first), else the names that
    failed, empty where it is proved."""
    from apilane import probe
    rec = probe.read(roots) or {}
    if probe.check_owed(rec):
        return None
    if probe.check_verdict(rec):
        return []
    return probe.check_failed(rec) or ["the pass"]


def check_probe(roots, wrap):
    """The names of the probe's check pass that failed, empty where it is proved (al21b R3). The
    pass is run where one is owed (`probe.check_owed`), and kept in the record where there is one. Tw4 n239: an owed pass is made under the probe's
    lock, after a second read under it, so jobs started together make it once, whatever the
    record held before (n243)."""
    from apilane import probe
    rec = probe.read(roots) or {}
    if probe.check_owed(rec):
        with probe.locked(roots):
            rec = probe.read(roots) or {}
            if probe.check_owed(rec):
                rec = dict(rec, check=probe.check_pass(roots, wrap=wrap))
                # n243: a missing record, or one of another schema, keeps the pass alone
                kept = rec if rec.get("schema") == probe.SCHEMA else {"check": rec["check"]}
                try:
                    probe._write_private(os.path.join(roots.state, "probe.json"), kept)
                except OSError:
                    pass
    if probe.check_verdict(rec):
        return []
    return list(probe.check_failed(rec) or []) or ["the pass"]


def writes_of(p):
    """A plan's write records as a list in shard order, or None for a reading job (al20 R4)."""
    w = p.get("write")
    if w is None:
        return None
    return list(w) if isinstance(w, list) else [w]


def writer_types(job):
    """The job's writing types, each once, in the order its shards name them (al20 R7)."""
    from apilane import job as _job
    out = []
    for s in job.shards:
        if _job.writes(s.type) and s.type not in out:
            out.append(s.type)
    return out


def _why(error):
    """A raised turn's reason: `error:<its code>`, else `error:OSError` for a fault of a record's
    write, a full disk's included (al25 R10, `run.marked`), else its type's name, as at main
    (review 1 B7)."""
    code = getattr(error, "code", None)
    if code is None:
        code = "OSError" if getattr(error, "record_write", False) else type(error).__name__
    return "error:%s" % code


def _state(raw, error):
    return "failed" if error is not None else (getattr(raw, "state", None) or "failed")


class _NoMoney(object):
    """The pool of a job whose providers have no price: it grants, holds and counts nothing."""

    available = settled = 0.0

    def reserve(self, _want):
        return 0.0

    def settle(self, _grant, _actual):
        return None


def _no_key():
    raise RuntimeError("a job on an endpoint asked for the lane's key")


class _Slot(object):
    def __init__(self, number, shard, run, model):
        self.number = number
        self.shard = shard
        self.run = run
        self.model = model
        self.grant = 0.0
        self.state = "queued"   # queued, running, done
        self.booked = False
        self.counted = False    # its grant is settled in the pool (review 3)
        self.result = None
        self.signalled = None
        self.thread = None
        self.why = None
        self.w = None           # a writing shard's record of its worktree and branch (al20)
        self.held = False       # its branch was made at the reservation
        self.exclude = None
        self.wrec = None        # its settled record
        self.settling = False
        self.settled = threading.Event()    # set once its record is in `wrec` (review 1 B3)
        self.hold_why = None
        self.turns_base = 0     # al26 R8: the turns of its rounds before this one
        self.made = False       # the lane's `worktree add` made its worktree
        self.roots_state = None
        self.cmds = None        # its check's commands (al21b)
        self.turn = None        # (raw, error) of its turns so far
        self.check_t0 = None    # when its check began (al24 R5)
        self.billed = None      # tw4 n233: its turn's billed figure, read before any end
        self.begun = False      # n290: its thread passed its stop check and runs its turn
        self.choice = None      # its provider (`choose.Choice`), where the job names one
        self.child = None       # on an endpoint, the process of its turn, while it holds a place
        self.waiting = False    # its turn waits for a place of its provider's, or a stop ended that
        self.place = None       # the place its first turn holds
        # on an endpoint: False from a turn's start until its record, its counts with it, is written
        self.whole = None
        # on an endpoint: a turn that started a worker raised, so its counts are in no record and
        # no later turn's sum is whole (R40)
        self.lost = False
        self.view = {"label": shard.label, "type": shard.type, "run": run, "phase": "queued",
                     "round": 0, "rounds": None, "check": None, "check_sec": None, "turns": 0,
                     "cost_usd": 0.0, "last": None, "branch": None, "head": None,
                     "changed": ledger.stamp(ledger.utcnow()), "model": model}


class _Run(object):
    free = False        # every provider of the job is an endpoint, so it has no price (R19)
    provider = {}       # `provider_of` its plan, in each record the run writes
    places = None       # an endpoint job's `places.Places`
    waits = 0           # how many of its turns wait for a place, since when, and the time
    waits_t0 = None     # already waited, which the job's bound does not count (R20)
    waited = 0.0

    def __init__(self, job, lane, roots, session, emit, now, started, pid_started, cwd=None,
                 free=False):
        self.free = free
        self.job = job
        self.lane = lane
        self.roots = roots
        self.session = session
        self.emit = emit
        self.now = now
        self.started = started
        self.pid = os.getpid()
        self.pid_started = pid_started
        self.cwd = (cwd if cwd is not None
                    else _runs.cwd_for(getattr(job, "repo", None), getattr(job, "dirs", None)))
        self.pool = _NoMoney() if free else pools.BudgetPool(job.budget_usd)
        self.cond = threading.Condition()
        self.stop = threading.Event()
        self.signame = None
        self.closed = False
        self.last_write = 0.0
        self.last_beat = time.time()    # n246: the beat's own clock, apart from any rewrite
        self.bound_hit = False  # the run passed its bound (al21b R9)
        self.bound_sec = None   # a job with a check: its run ends past this, as a stop ends it
        self.t0 = time.monotonic()
        self.prepare = None     # a writing job's worktree step: None when made, else a reason
        self.settle_one = None  # a writing shard's screen and commit, on its own thread (al20 R5)
        self.events = None      # the job's events file (al24 R6)
        self.job_view = None    # the job's own phase while the trial runs (al24, phase 2)
        self.job_t0 = None      # when the trial's check command started
        self.slots = []
        folder = os.path.join(roots.state, "live", session)
        self.live = os.path.join(folder, job.id + ".json")

    # -- the live record --------------------------------------------------
    def _record(self, ended=None):
        slots = self.slots
        return {"schema": LIVE_SCHEMA, "fanout": self.job.id, "pid": self.pid,
                "pid_started": self.pid_started, "session": self.session,
                "cwd": self.cwd,
                "budget_usd": self.job.budget_usd,
                "spent_usd": round(self.pool.settled, 6),
                "queued": sum(1 for s in slots if s.state == "queued"),
                "running": [{"run": s.run, "type": s.shard.type}
                            for s in slots if s.state == "running"
                            and not getattr(s, "waiting", False)],
                "ok": sum(1 for s in slots if s.state == "done"
                          and s.result.state == "ok"),
                "failed": sum(1 for s in slots if s.state == "done"
                              and s.result.state != "ok"),
                "beat": ledger.stamp(ledger.utcnow()), "ended": ended,
                "shards": [self._view(s) for s in slots], **self._job_view(), **self.provider,
                **({"waiting": [{"run": s.run, "type": s.shard.type, "label": s.shard.label,
                                 "provider": s.choice.name}
                                for s in slots if s.waiting and s.state == "running"]}
                   if self.free else {})}

    def _job_view(self):
        """The job-level phase, only while the trial merge runs: `phase` `trial`, the trial's
        check command running (`check`) and its seconds (`check_sec`), else no key."""
        if not self.job_view:
            return {}
        v = dict(self.job_view)
        if self.job_t0 is not None:
            v["check_sec"] = round(time.monotonic() - self.job_t0, 1)
        return v

    def trial_phase(self, phase, check=None):
        """al24, phase 2: the job's own phase, `trial` while al23's trial merge and its check
        run (`check` the command running), None once it ended; the live record rewritten."""
        with self.cond:
            self.job_view = ({"phase": phase, "check": check, "check_sec": None}
                             if phase else None)
            self.job_t0 = time.monotonic() if phase and check else None
            self.write_live()

    def _view(self, slot):
        v = dict(slot.view)
        if slot.check_t0 is not None and v.get("check"):
            v["check_sec"] = round(time.monotonic() - slot.check_t0, 1)
        return v

    def phase(self, slot, **fields):
        """al24 R5: the helper's view moved, and the live record rewritten by one rename. A
        `check` with no `phase` is a tool call's command, its seconds counted while the phase
        stays; `slot` None is the job's own view, the trial's (phase 2)."""
        if slot is None:
            return self.trial_phase(fields.get("phase") or "trial", check=fields.get("check"))
        with self.cond:
            if fields.get("phase") == "check" or ("phase" not in fields and fields.get("check")):
                slot.check_t0 = time.monotonic()
            elif "phase" not in fields and "check" in fields:
                slot.check_t0 = None
                fields.setdefault("check_sec", None)
            elif "phase" in fields:
                slot.check_t0 = None
                fields.setdefault("check", None)
                fields.setdefault("check_sec", None)
            if "phase" in fields:
                # al26 review 1 B4: a helper that is done reads its own end state, one that
                # works none (`running` to a reader of the live record)
                if fields["phase"] == "done" and slot.result is not None:
                    fields["state"] = slot.result.state
                else:
                    slot.view.pop("state", None)
            slot.view.update(fields)
            slot.view["changed"] = ledger.stamp(ledger.utcnow())
            self.write_live()
            if "phase" in fields:
                self.checkpoint(slot)

    def checkpoint(self, slot):
        """al25 R2: a writer's `run.json` names its phase, its round, the head the lane last
        committed and the money spent so far, rewritten by one rename at each phase change where
        the turn has written it. A fault here leaves the record as it was."""
        if getattr(slot, "w", None) is None or not getattr(slot, "cmds", None):
            return      # R12: a writer with no check makes one round, and its record is main's
        v = slot.view
        slot.checkpoint = self._checkpoint_of(slot)
        self._rewrite_run(slot.run, lambda rec: rec.update(checkpoint=slot.checkpoint))

    @staticmethod
    def _checkpoint_of(slot):
        v = slot.view
        # a turn that waits for its place has not run: to a resume it is a turn that was cut
        phase = "turn" if v.get("phase") == "place" else v.get("phase")
        return {"phase": phase, "round": v.get("round") or 0, "head": v.get("head"),
                "cost_usd": v.get("cost_usd") or 0.0, "at": v.get("changed")}

    def _rewrite_run(self, run, change):
        """n209, n224: `run.json` read as `runs._read_own` reads it (no link followed, no wait on
        a FIFO), `change(rec)` applied, then written by one rename through a name of the lane's
        own, never the turn's `.tmp.<pid>`; where `change` gives False, or on a fault, untouched."""
        if not isinstance(run, str) or "/" in run:
            return
        path = os.path.join(self.roots.state, "runs", run, "run.json")
        rec = _runs._read_own(path)
        if rec is None or change(rec) is False:
            return
        tmp = "%s.lane.%d.%d" % (path, os.getpid(), threading.get_ident())
        try:
            if os.path.lexists(tmp):    # review 1 note 1: a link there is never written through
                os.unlink(tmp)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                os.write(fd, (json.dumps(rec, sort_keys=True) + "\n").encode())
                os.fsync(fd)
            finally:
                os.close(fd)
            os.replace(tmp, path)
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass

    def unrun(self, slot, error):
        """al25 R10: a turn that raised (a full disk at one of its records, a fault of its events'
        write) leaves no `run.json` reading `running`: it reads `failed`, reason `error:<type>`,
        written by one rename through a name of its own, so a folder at the turn's `.tmp.<pid>`
        name does not stop it. Where nothing can be written the record stays as it was."""
        path = os.path.join(self.roots.state, "runs", slot.run, "run.json")
        tmp = "%s.end.%d" % (path, os.getpid())
        try:
            with open(path) as fh:
                rec = json.load(fh)
            if not isinstance(rec, dict) or rec.get("state") != "running":
                return
            rec.update(state="failed", reason=_why(error), ended=ledger.stamp(ledger.utcnow()))
            if os.path.lexists(tmp):    # n249: a link there is never written through
                os.unlink(tmp)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                os.write(fd, (json.dumps(rec, sort_keys=True) + "\n").encode())
            finally:
                os.close(fd)
            os.replace(tmp, path)
        except (OSError, ValueError):
            try:
                os.unlink(tmp)
            except OSError:
                pass

    def event(self, name, **fields):
        _progress.add(self.events, name, **fields)

    def shard_end(self, slot):
        """The shard's `shard.end` event, once: its result and, for a writer, its record."""
        with self.cond:
            if getattr(slot, "ended_event", False) or slot.result is None:
                return
            slot.ended_event = True
        # a stopped helper's result was made before its turn wrote its counts
        rec = dict((self._named(slot, slot.result) if self.free else slot.result)._asdict())
        if slot.wrec is not None:
            rec["write"] = slot.wrec
        self.turns_sum(slot)
        self.event("shard.end", run=slot.run, record=rec)

    def turns_sum(self, slot):
        """al26 R8: run.json's `turns_sum` is the helper's stream turns summed over its rounds,
        the slot's last live `turns`; run.json's own `turns` keeps its meaning. The helper's one
        rewrite at its end, on its own thread once its turns ended: where a reader of the record
        reads that count already, no key is added (n224); a writer with a check that is done
        has its checkpoint read `done` (n209)."""
        view = getattr(slot, "view", None) or {}
        t = view.get("turns")
        t = t if isinstance(t, int) and not isinstance(t, bool) and t else None
        done = (view.get("phase") == "done" and getattr(slot, "w", None) is not None
                and getattr(slot, "cmds", None))

        def put(rec):
            moved = False
            if done and rec.get("checkpoint") != self._checkpoint_of(slot):
                slot.checkpoint = rec["checkpoint"] = self._checkpoint_of(slot)
                moved = True
            if t is not None and rec.get("turns_sum", rec.get(
                    "turns", (rec.get("stream") or {}).get("turns"))) != t:
                rec["turns_sum"] = t
                moved = True
            return moved
        if t is not None or done:
            self._rewrite_run(getattr(slot, "run", None), put)

    def write_live(self, ended=None):
        """One rename; the caller holds self.cond. n217: on a shard's thread a fault of the write
        raises nothing, its temp file removed and the record left as it was; the lane's own
        thread, the one `go` runs on (n249), main or not, keeps the raise."""
        if self.closed:
            return
        folder = os.path.dirname(self.live)
        tmp = os.path.join(folder, "." + self.job.id + ".json.tmp")
        try:
            for d in (os.path.dirname(folder), folder):
                os.makedirs(d, mode=0o700, exist_ok=True)
                os.chmod(d, 0o700)
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                os.fchmod(fd, 0o600)
                os.write(fd, json.dumps(self._record(ended), sort_keys=True).encode())
            finally:
                os.close(fd)
            os.replace(tmp, self.live)
        except OSError:
            if threading.current_thread() is getattr(self, "lane_thread", threading.main_thread()):
                raise
            try:
                os.unlink(tmp)
            except OSError:
                pass
            return
        self.last_write = time.time()

    def close_live(self):
        with self.cond:
            if self.session != "none":
                self.write_live(ended=ledger.stamp(ledger.utcnow()))
            else:
                try:
                    os.unlink(self.live)
                except FileNotFoundError:
                    pass
            self.closed = True

    # -- booking ----------------------------------------------------------
    def _at_grant(self, slot):
        """(cost, estimated) of a shard that told no cost: its grant, or 0 with no price."""
        return (0.0, False) if self.free else (slot.grant, True)

    def _named(self, slot, result):
        """The result with its provider's name, where the job names one, and the tokens its
        run.json holds, where that is an endpoint: None while a turn has not written its own there,
        never what the turns before it add up to (R40)."""
        if getattr(slot, "choice", None) is None:
            return result
        rec = _runs._read_own(os.path.join(self.roots.state, "runs", slot.run, "run.json")) or {}
        return ProviderResult(*result[:len(ShardResult._fields)], provider=slot.choice.name,
                              tokens=rec.get("tokens") if self.free and
                              getattr(slot, "whole", None) is not False else None)

    def final_counts(self, slots):
        """On an endpoint, each helper's result with the counts its record ends with. A stop gives
        a helper its result while the turn still writes that record, so its thread is waited for
        first, `COUNTS_SEC` in all; a turn whose counts are not written then, or whose write
        failed, has none, and `counts.none` says so."""
        end = time.monotonic() + COUNTS_SEC
        for slot in slots:
            if slot.thread is not None:
                slot.thread.join(max(0.0, end - time.monotonic()))
            slot.result = self._named(slot, slot.result)
            if slot.thread is not None and not slot.thread.is_alive():
                self.shard_end(slot)    # one that ended before the stop gave it a result said none
            if slot.whole is not None and slot.result.tokens is None:
                self.emit("counts.none", run=slot.run, label=slot.shard.label)

    def _book(self, slot, result):
        if self.free:       # R19: no line of the day's log, and no pool
            slot.counted = True
            return
        r = result
        try:
            ledger.book(self.roots, fanout=self.job.id, run=slot.run, type=r.type,
                        model=r.model, state=r.state, cost_usd=r.cost_usd,
                        estimated=r.estimated, now=self.now)
        except Exception:
            pass  # the reservation already counts this shard whole
        self.pool.settle(slot.grant, r.cost_usd)
        slot.counted = True

    def _end(self, slot, result, phase="done"):
        result = self._named(slot, result)
        with self.cond:
            if slot.view.get("waits"):
                slot.view["waits"] = None
            slot.result = result
            slot.state = "done"
            slot.view.update(phase=phase, check=None, check_sec=None, state=result.state,
                             changed=ledger.stamp(ledger.utcnow()))
            slot.check_t0 = None
            self.write_live()
            self.cond.notify_all()
        self.emit("shard.end", run=slot.run, **result._asdict())
        if slot.thread is None:     # never started: its end is here (al24 R6)
            self.shard_end(slot)
        if not slot.begun and getattr(slot, "serve", None) is not None:
            slot.serve.close()      # n291: a helper that never began its turn closes its tool

    def finish(self, slot, raw, error, phase="done"):
        """A shard's own end, on its worker thread; `phase` is the view's next (n248)."""
        with self.cond:
            if slot.booked:     # a stop booked it at its grant already
                slot.state = "done" if slot.result else slot.state
                self.cond.notify_all()
                return
            slot.booked = True
        cost = getattr(raw, "cost_usd", None)
        estimated = bool(getattr(raw, "estimated", False))
        if (not isinstance(cost, (int, float)) or isinstance(cost, bool)
                or not math.isfinite(cost) or cost < 0):
            cost, estimated = self._at_grant(slot)
        state = getattr(raw, "state", None) or "failed"
        reason = getattr(raw, "reason", None)
        if error is not None:
            state, reason = "failed", _why(error)
        result = ShardResult(slot.shard.label, slot.shard.type, state, cost, estimated,
                             getattr(raw, "result_path", None), reason,
                             getattr(raw, "model", None) or slot.model)
        self._book(slot, result)
        self._end(slot, result, phase)

    # -- a stop -----------------------------------------------------------
    def _group(self, slot):
        """The process group of the slot's last turn, or None: that of the child the lane started,
        known by its handle, for either kind of provider (R41), never what run.json names, which
        the worker or its check may write. The child is kept after its turn (S4): once it is
        reaped, `group_of` names its group only while no process has its number, so a stop
        reaches what it left in its group and never another's."""
        from apilane import places as _places
        child = slot.child
        return _places.group_of(child) if child is not None else None

    @staticmethod
    def _alive(group):
        try:
            os.killpg(group, 0)
            return True
        except OSError:
            return False

    def _billed(self, s):
        c = s.billed
        if (s.cmds or _job.shard_check(self.job, s.shard) or not isinstance(c, (int, float))
                or isinstance(c, bool) or not math.isfinite(c) or c < 0):
            return None
        return float(c)

    def stop_all(self):
        """TERM each running shard's group, KILL it 2 s later, book each at
        its grant, estimated. No new shard starts once this is called. Tw4 n233: a helper with
        no check runs one turn; where its result line was read before any end of its group, the
        figure the CLI billed is booked, measured, since nothing runs after it; else the grant,
        since a turn ended mid-request may have spent what its stream does not show."""
        with self.cond:
            running = [s for s in self.slots if s.state == "running" and not s.booked
                       and s.begun]     # n290: one not begun skips itself at 0
            for s in running:
                s.booked = True
            spent = [self._billed(s) for s in running]     # read before any TERM of ours
        reason = "signal:%s" % (self.signame or "stop")
        end = time.time() + STOP_GRACE_SEC
        while True:
            for s in running:
                if s.signalled is None:
                    group = self._group(s)
                    if group is not None:
                        s.signalled = group
                        try:
                            os.killpg(group, signal.SIGTERM)
                        except OSError:
                            pass
            if time.time() >= end or not any(
                    s.signalled is None and not getattr(s, "waiting", False)
                    or s.signalled is not None and self._alive(s.signalled) for s in running):
                break
            time.sleep(0.05)
        for s in running:
            if s.signalled is not None and self._alive(s.signalled):
                try:
                    os.killpg(s.signalled, signal.SIGKILL)
                except OSError:
                    pass
        results = [ShardResult(s.shard.label, s.shard.type, "failed",
                               *(self._at_grant(s) if c is None else (c, False)), None, reason,
                               s.model) for s, c in zip(running, spent)]
        for s, result in zip(running, results):   # each booked before any line (review 3 B1)
            self._book(s, result)
        for s, result in zip(running, results):
            self._end(s, result)

    def halt(self):
        """A raise after the reservation (al20 review 2 B1): stop every running shard as a stop
        does, wait inside the stop's own bound for each to end and settle its tree, so the pool's
        `settled` is what was spent or may still be. A shard that was never started frees its
        grant; one the stop books keeps its whole grant counted, ended or not. The lines said
        here never raise: the first fault is the one that goes up."""
        slots = getattr(self, "slots", None)
        if not slots:
            return
        say = self.emit

        def quiet(*a, **k):
            try:
                say(*a, **k)
            except BaseException:   # noqa: BLE001 -- a second interrupt ends no stop (review 3)
                pass
        self.emit = quiet
        self.stop.set()
        with self.cond:
            unstarted = [s for s in slots
                         if s.state == "running" and s.thread is None and not s.booked]
            for s in unstarted:
                s.booked = True
        for s in unstarted:     # marked running, its start line raised: nothing was launched
            self.pool.settle(s.grant, 0.0)
            s.counted = True
            self._end(s, ShardResult(s.shard.label, s.shard.type, "skipped", 0.0, False, None,
                                     "stopped", s.model))
        self.stop_all()
        end = time.time() + STOP_GRACE_SEC
        for s in slots:
            if s.thread is not None:
                s.thread.join(max(0.0, end - time.time()))
        if self.settle_one is not None:
            for s in slots:     # a worker that ended without its settle: this thread settles it
                if (s.w is not None and s.result is not None and s.result.state != "skipped"
                        and s.thread is not None and not s.thread.is_alive()
                        and not s.settled.is_set()):
                    self.settle_one(s, s.result.state)

    def floor(self):
        """What a settle after a raise counts (review 3): the pool's `settled` plus the whole
        grant of every shard whose grant no booking has settled, running or marked `booked`,
        whether or not `halt` finished. The grants are read first, so a booking that lands
        between the two reads is counted twice, never missed."""
        out = sum(s.grant for s in list(getattr(self, "slots", None) or ())
                  if s.grant and not s.counted)
        return self.pool.settled + out

    # -- a named provider ---------------------------------------------------
    def take(self, slot):
        """A place of the slot's provider for one turn (`places.Places.take`), None on a stop.
        While it waits the helper's phase is `place`, and its view's `waits` the provider."""
        from apilane import places as _places

        def waiting():
            with self.cond:
                slot.waiting = True
                if not self.waits:
                    self.waits_t0 = time.monotonic()
                self.waits += 1
            self.phase(slot, phase="place", waits=slot.choice.name)
        got = None
        try:
            got = self.places.take(
                _places.server(slot.choice.endpoint), slot.choice.places, stop=self.stop,
                waiting=waiting)
        finally:
            with self.cond:
                waited = slot.waiting
                # one a stop ended stays marked: it has no process for the stop to wait on
                slot.waiting = waited and got is None and self.stop.is_set()
                if waited:
                    self.waits -= 1
                    if not self.waits:
                        self.waited += time.monotonic() - self.waits_t0
        if waited and got is not None:
            self.phase(slot, phase="turn", waits=None)
        return got

    def elapsed(self):
        """The seconds the job ran, less those in which a turn of it waited for a place."""
        with self.cond:
            now = time.monotonic()
            return now - self.t0 - self.waited - (now - self.waits_t0 if self.waits else 0.0)

    def turn(self, slot, place, run_shard, shard, kwargs):
        """One turn of a shard whose job names a provider: on an endpoint its own value, no
        grant, and `place` given back once the turn's process group has ended. run.json names the
        provider from the first wake of the turn on."""
        inner, named = kwargs.get("tick"), []

        def name():
            self._rewrite_run(slot.run, lambda rec: False if rec.get("provider") ==
                              slot.choice.name else rec.update(provider=slot.choice.name))

        def tick():
            if not named:
                named.append(name())
            return inner() if inner is not None else 0.0
        kwargs = dict(kwargs, tick=tick)
        spent = []

        def began(child):
            slot.child = child
            spent.append(True)
            if place is not None:
                place.began(child)
        if self.free:
            kwargs.update(provider=slot.choice.endpoint, grant_usd=0.0)
            if slot.lost:
                kwargs.update(lost=True)
            slot.whole = False
        kwargs.update(began=began)      # R41: the lane knows the turn's process by its handle
        try:
            raw = run_shard(shard, **kwargs)
            if self.free:
                slot.whole = not slot.lost
            return raw
        except Exception:
            if self.free:       # its own counts are lost, and the earlier turns' alone are too few
                slot.lost = slot.lost or bool(spent)
                self._rewrite_run(slot.run, lambda rec: rec.update(tokens=None))
            raise
        finally:
            if place is not None:
                place.free()
            name()

    @staticmethod
    def _own_turn(slot, run_shard, shard, kwargs):
        """A turn with no provider (R41): the lane knows its process by its handle, for a stop;
        its command line, environment and profile are as before."""
        def began(child):
            slot.child = child
        return run_shard(shard, **dict(kwargs, began=began))

    def mend(self, run_shard):
        """`run_shard` for a helper's later turns, each known by its handle as the first is (R41)
        and, on an endpoint, with a place of its own; a stop in the wait for one starts no process
        and the turn reads `failed`, `stopped`."""
        def go(shard, **kwargs):
            slot = self.slots[kwargs["number"] - 1]
            if slot.choice is None:
                return self._own_turn(slot, run_shard, shard, kwargs)
            place = self.take(slot) if self.free else None
            if self.free and place is None:
                return ShardResult(shard.label, shard.type, "failed", 0.0, False, None, "stopped",
                                   slot.model)
            return self.turn(slot, place, run_shard, shard, kwargs)
        return go

    # -- the loop ---------------------------------------------------------
    def wait(self, ready):
        """Wait until ready() or a stop; beat at least every BEAT_SEC."""
        while True:
            if (self.bound_sec is not None and not self.stop.is_set()
                    and self.elapsed() > self.bound_sec):
                self.bound_hit, self.signame = True, "bound"     # al21b R9, the refuter's B3
                self.stop.set()
            with self.cond:
                if self.stop.is_set() or ready():
                    return
                if time.time() - self.last_beat >= BEAT_SEC:
                    self.write_live()
                    self.last_beat, beat = self.last_write, True
                else:
                    beat = False
                    if (time.time() - self.last_write >= CHECK_BEAT_SEC and any(
                            s.check_t0 is not None for s in self.slots)):
                        self.write_live()   # n203: a command's `check_sec` moves by the second
                self.cond.wait(min(0.2, BEAT_SEC))
            if beat:
                self.emit("beat")

    def go(self, slots, run_shard, kwargs):
        self.slots = slots
        job = self.job
        floors = [] if self.free else _floors(job)
        asks = [None] * len(slots) if self.free else pools.wants(job.max_shard_usd,
                                                                 job.budget_usd, floors)
        self.lane_thread = threading.current_thread()     # n249: write_live's raise is this one's
        with self.cond:
            self.write_live()
        for n, (slot, asked) in enumerate(zip(slots, asks)):
            self.wait(lambda: sum(1 for s in slots if s.state == "running") < job.jobs)
            if self.stop.is_set():
                break
            free = self.pool.available
            # the shards after this one keep their floors (review 1 F2)
            grant = 0.0 if self.free else self.pool.reserve(
                pools.capped(asked, free, sum(floors[n + 1:]), floors[n]))
            if not grant and not self.free:
                result = ShardResult(slot.shard.label, slot.shard.type, "skipped", 0.0,
                                     False, None, pools.skip_reason(asked, free),
                                     slot.model)
                slot.booked = True
                self._end(slot, result)
                continue
            slot.grant = grant
            if self.prepare is not None:
                self.phase(slot, phase="worktree")
                why = self.prepare(slot)
                if why:
                    self.pool.settle(grant, 0.0)
                    slot.booked, slot.why, slot.counted = True, why, True
                    self._end(slot, ShardResult(slot.shard.label, slot.shard.type, "skipped",
                                                0.0, False, None, "worktree", slot.model))
                    continue
            if self.stop.is_set():
                # tw17 B2: a stop during the worktree step starts no turn; skipped at 0
                self.pool.settle(grant, 0.0)
                slot.booked, slot.counted = True, True
                self._end(slot, ShardResult(slot.shard.label, slot.shard.type, "skipped",
                                            0.0, False, None, "stopped", slot.model))
                break
            with self.cond:
                slot.state = "running"
            self.phase(slot, phase="turn", round=1)
            self.emit("shard.start", run=slot.run, type=slot.shard.type,
                      label=slot.shard.label)
            self.event("shard.start", run=slot.run, type=slot.shard.type,
                       label=slot.shard.label)
            t = threading.Thread(target=self._work, args=(slot, run_shard, kwargs),
                                 name="shard-" + slot.run)
            t.daemon = True
            slot.thread = t
            try:
                t.start()
            except BaseException:
                slot.thread = None   # review 1 B1: halt's path for an unstarted slot books it
                raise
        self.wait(lambda: not any(s.state == "running" for s in slots))
        if self.stop.is_set():
            self.stop_all()
            with self.cond:     # a shard whose own end raced the stop books itself
                self.cond.wait_for(lambda: all(s.result for s in slots
                                               if s.state != "queued"),
                                   timeout=STOP_GRACE_SEC)
                # under the lock, as the late thread's guard reads it (review 1 B1): one end
                late = []
                for slot in slots:
                    if slot.state != "queued" and slot.result is None:
                        slot.result = self._named(slot, ShardResult(
                            slot.shard.label, slot.shard.type, "failed", *self._at_grant(slot),
                            None, "signal:%s" % self.signame, slot.model))
                        if not slot.booked:
                            slot.booked = True
                            late.append(slot)
            for slot in late:   # n320: booked at its grant, its grant released, and its end said
                self._book(slot, slot.result)
                self.emit("shard.end", run=slot.run, **slot.result._asdict())
                self.shard_end(slot)
            for slot in slots:
                if slot.state == "queued":
                    slot.booked = True
                    self._end(slot, ShardResult(slot.shard.label, slot.shard.type,
                                                "skipped", 0.0, False, None,
                                                "stopped", slot.model))

    def _work(self, slot, run_shard, kwargs):
        try:
            self._work_steps(slot, run_shard, kwargs)
        finally:
            if slot.place is not None:      # a stop between the place and its turn
                slot.place.free()
            self.shard_end(slot)

    def turn_end(self, slot, raw, turn=1):
        """The turn's end: its event and the view's cost."""
        cost = getattr(raw, "cost_usd", None)
        cost = cost if isinstance(cost, (int, float)) and not isinstance(cost, bool) \
            and math.isfinite(cost) else 0.0
        self.phase(slot, cost_usd=round(float(slot.view.get("cost_usd") or 0.0) + cost, 6))
        t = slot.view.get("turns")
        slot.turns_base = t if isinstance(t, int) and not isinstance(t, bool) else slot.turns_base
        self.event("turn.end", run=slot.run, round=turn,
                   state=getattr(raw, "state", None) or "failed", cost_usd=cost,
                   turns=slot.view.get("turns"))

    def _work_steps(self, slot, run_shard, kwargs):
        raw = error = None
        if self.free and slot.result is None:
            try:            # a stop while it waits gives none, and the turn is skipped below
                slot.place = self.take(slot)
            except Exception as e:  # noqa: BLE001 -- no safe place: a failed shard, no worker
                error = e
        with self.cond:     # n290: a stop that came before this thread starts no turn
            if slot.result is not None:     # n305: the stop's bound ended it; ended once only
                return
            skip = self.stop.is_set() and not slot.booked
            slot.booked, slot.begun = slot.booked or skip, not skip
        if skip:
            self.pool.settle(slot.grant, 0.0)
            slot.counted = True
            self._end(slot, ShardResult(slot.shard.label, slot.shard.type, "skipped", 0.0,
                                        False, None, "stopped", slot.model))
            return
        def note(**f):
            if "billed" in f:   # tw4 n233: what a stop books, never a key of the view
                slot.billed = f.pop("billed")
                if not f:
                    return
            # al26 R8 (n190): `turns` is summed over the helper's rounds, never down at a mend turn
            t = f.get("turns")
            if isinstance(t, int) and not isinstance(t, bool):
                f = dict(f, turns=slot.turns_base + t)
            self.phase(slot, **f)
        slot.note = note
        kwargs = dict(kwargs, note=slot.note, stop=self.stop)  # tw17 B2: as a mend turn's
        if slot.w is not None:
            kwargs = dict(kwargs, write=slot.w)
            if slot.cmds and getattr(getattr(self, "ctx", None), "resume", False):
                # al25 R8: a writer with a check keeps its session for a mend turn's resume
                kwargs["keep_session"] = True
        serve = getattr(slot, "serve", None)
        if serve is not None:   # al22: the first turn's check tool
            from apilane import verify as _verify
            got = _verify.tool_turn(serve)
            kwargs = dict(kwargs, **got)
            if not got:     # review 1 N8: no tool set up, so the prompt names the lane's run alone
                slot.shard = slot.shard._replace(prompt=_verify.first_prompt(
                    slot.prompt0, slot.cmds, self.ctx.rounds, tool=False))
        self.event("turn.start", run=slot.run, round=1)
        try:
            if error is not None:
                raise error
            kwargs = dict(kwargs, grant_usd=slot.grant, fanout=self.job.id, number=slot.number)
            raw = (self._own_turn(slot, run_shard, slot.shard, kwargs) if slot.choice is None
                   else self.turn(slot, slot.place, run_shard, slot.shard, kwargs))
        except Exception as e:  # a shard that raises is a failed shard
            error = e
        finally:
            if serve is not None:   # a call still running when the turn ended is ended
                serve.close()
        if error is not None:
            self.unrun(slot, error)
        self.turn_end(slot, raw)
        with self.cond:
            stopped = slot.booked           # a stop booked it failed, as a single stop does
        if slot.w is not None and self.settle_one is not None and slot.cmds:
            # al21b R4: the check's steps, mend turns included, before the shard is booked, so
            # every turn's cost is its own
            slot.turn = (raw, error)
            self.settle_one(slot, "failed" if stopped else _state(raw, error))
            raw, error = slot.turn
            self.finish(slot, raw, error)
            return
        screen = slot.w is not None and self.settle_one is not None
        self.finish(slot, raw, error, "screen" if screen else "done")   # n248: no early `done`
        if screen:
            # al20 R5: the screen and the commit on this shard's own thread, once its process
            # has ended; the record's `empty` or `leak` reaches the result at the job's end
            self.phase(slot, phase="screen")
            try:
                self.settle_one(slot, "failed" if stopped else _state(raw, error))
                rec = slot.wrec or {}
                if rec.get("commit") == "ok":     # n189: `commit`, as a writer with a check
                    self.phase(slot, phase="commit", head=rec.get("head"))
                    self.event("commit", run=slot.run, head=rec.get("head"),
                               paths=rec.get("paths") or [])
            finally:    # review 3 note 1: the helper's last word is `done`, its head kept
                self.phase(slot, phase="done")

    def on_signal(self, signum, _frame):
        try:
            self.signame = signal.Signals(signum).name
        except ValueError:
            self.signame = str(signum)
        self.stop.set()
        with self.cond:
            self.cond.notify_all()


def _hold_signals():
    """{signal: its handler} after each stop signal is set ignored; none off the main thread."""
    held = {}
    if threading.current_thread() is threading.main_thread():
        for name in STOP_SIGNALS:
            sig = getattr(signal, name)
            try:
                held[sig] = signal.signal(sig, signal.SIG_IGN)
            except (OSError, ValueError):
                pass
    return held


def _catch_signals(handler):
    """{signal: the caller's handler} after each stop signal is set to `handler`; none off the
    main thread (tw17 B3)."""
    previous = {}
    if threading.current_thread() is threading.main_thread():
        for name in STOP_SIGNALS:
            sig = getattr(signal, name)
            previous[sig] = signal.signal(sig, handler)
    return previous


def _restore_signals(previous):
    for sig, handler in previous.items():
        signal.signal(sig, handler)


def _write_end(slot, settle_one):
    """A writing shard's record once the fan-out is over (R10, R11, al20 R5, R6): the one its
    own thread settled; for a shard that never started, the base it was given and whether the
    lane made its branch or its worktree, which it leaves."""
    from apilane import run as _run
    path = os.path.join(slot.roots_state, "runs", slot.run, "run.json")
    w = slot.w
    if slot.result is None or slot.result.state == "skipped":
        rec = dict(w, head=w["from_sha"], paths=[], ignored=[], commit="none", refused=[],
                   state="skipped", error=slot.why)
        from apilane import verify as _verify       # al21b R7: what was proven, here nothing
        rec["verify"] = _verify.no_check() if not slot.cmds else {
            "proof": "unverified", "why": "state:skipped", "rounds": 0, "commands": []}
        if slot.made:
            # The worktree step refused after `worktree add` made it (the wall's check, or a
            # `.git` that is no regular file): the record names the worktree and the branch
            # left, and the lane removes neither.
            rec["left"] = True
            try:
                os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
                _run._write_json(path, dict(rec, id=slot.run, type=slot.shard.type))
            except OSError:
                pass
        if slot.held:
            rec["branch_left"] = True       # made at the reservation, at the base (al20 R4)
        return rec
    if slot.thread is not None:
        slot.thread.join(60)
    # a thread that did not settle in time: this one does, or waits on the settle in flight
    # (review 1 B3), so the record is never None
    settle_one(slot, slot.result.state)
    rec = slot.wrec
    if rec["state"] != slot.result.state:
        slot.result = slot.result._replace(state=rec["state"])
    return rec


def _sent(run_shard, key):
    """`run_shard` whose shard's prompt, the text a turn hands the model, first and mend turns
    alike, goes through `messages.to_model` just before it is sent."""
    from apilane import messages as _messages

    def send(shard, **kw):
        return run_shard(shard._replace(prompt=_messages.to_model(shard.prompt, key)), **kw)
    return send


def run(job, *, lane, roots, session, claude, run_shard=None, wrap=None, key=None,
        ensure_probe=None, started=None, emit=None, now=None, check_dirs=None,
        models=None, settle_write=None, mark=True, check_probe=None, bound_sec=None,
        check_start=None):
    """Plan, probe, key, reserve, then the shards; settle at the end. A job on an endpoint asks for
    no key and touches no money record: where the others reserve it refuses a used id and says
    `started`, and each turn takes a place of its provider (`places`). `mark` False leaves the
    month's notices unmarked, for a caller that marks them once it has shown them (review 1 F4)."""
    told = emit or _quiet
    session = session_name(session)
    events = _progress.open_for(_runs.folder(roots, job.id)) if _job.ID_RE.match(
        str(getattr(job, "id", ""))) else None

    def emit(event, **fields):
        """al24 R6: the events a harness follows are written down, then told as before."""
        if event in ("plan", "reserved", "done"):
            _progress.add(events, event, **fields)
        told(event, **fields)
    chosen = []
    p = plan(job, lane=lane, roots=roots, models=models, check_dirs=check_dirs, now=now,
             start=False, keep=chosen)
    job = job._replace(providers=tuple(c.name for c in chosen), kinds=tuple(c.kind for c in chosen))
    free = p.get("kind") == "endpoint"
    if events is not None:
        # al25 R3: the job as it was read, before its floors and the reservation, kept for a
        # resume; where it cannot be written the job runs, and `resume` reads `run.path`
        try:
            _runs.write(roots, job.id, "job.json", _job.to_obj(job))
        except _runs.RunError:
            pass
    if not free:                # the plan's job, raised to its floors (al17 B1)
        job = floored(job)[0]
    emit("plan", plan=p)
    if wrap is None:
        from apilane import wall
        wrap = wall.wrap
    if p.get("check") is not None:
        # al21b R3: a check runs only where the probe proved the sandbox, judged before any key,
        # reservation or turn
        failed = (check_probe or globals()["check_probe"])(roots, wrap)
        if failed:
            raise FanoutError("check.unproved", failed=", ".join(failed))
        # al28, n293: on the pass this call returned, each command is started once under the
        # platform's own wall, before the key and the reservation
        check_starts(job, roots, p["check"], start=check_start)
    if free:                    # it has no price, so no budget of it is read from here on
        job = job._replace(budget_usd=None, max_shard_usd=None)
    ws = writes_of(p)
    if ensure_probe is None:
        from apilane import probe

        def ensure_probe(c):
            if ws is not None:    # a writing job spends nothing before a writer's pass (C12),
                from apilane import types as _types     # one a writing type it holds (al20 R7)
                rec = None
                for name in writer_types(job):
                    rec = probe.ensure(claude=c, roots=roots, wrap=wrap, emit=emit, writer=True,
                                       writer_type=_types.TYPES[name])
                return rec
            return probe.ensure(claude=c, roots=roots, wrap=wrap, emit=emit)
    record = ensure_probe(claude) or {}
    restricted = record.get("restricted") is not None
    if key is None:
        from apilane import key as _key

        def key():
            return _key.load(roots)
    # an endpoint's worker has no lane key: what no commit and no output may hold is each value
    # the job's providers send (R21)
    value = key() if not free else tuple(sorted(
        {s for c in chosen for s in c.endpoint.secrets}, key=len, reverse=True))
    if started is None:
        from apilane import proc
        started = proc.started
    if run_shard is None:
        from apilane import run as _run
        run_shard = _run.run_shard
    run_shard = _sent(run_shard, value)     # design/66 2.6: each turn's text, scanned at one place
    pid_started = started(os.getpid())
    from apilane.config import SOFT
    planned = [w["code"] for w in p.get("warn") or []]
    asked = asked_usd(job, p.get("raised"))
    places = None
    if free:
        from apilane import places as _places
        was = _runs.begun(roots, job.id)
        if was is not None:
            raise was
        places = _places.Places(roots.state)
        places.check({_places.server(c.endpoint) for c in chosen})
    # tw17 B3: a stop signal from the reservation on is caught, kept until the run's own
    # handler is set, and the caller's handlers are back at every way out
    early = []
    previous = _catch_signals(lambda signum, _frame: early.append(signum))
    try:
        held = {"warn": []} if free else ledger.reserve(
            roots, fanout=job.id, budget_usd=job.budget_usd, asked_usd=asked,
            max_day_usd=lane.max_day_usd, session=session, pid=os.getpid(),
            pid_started=pid_started, now=now, soft=SOFT, warn=planned,
            max_month_usd=getattr(lane, "max_month_usd", None))
    except BaseException:
        _restore_signals(previous)
        raise
    # al20 review 1 B2: from here a raise, in a caller's line or the lane's own code, settles the
    # reservation with what was booked before it goes on up, so no day holds a job's whole budget;
    # review 2 B1: first it stops the shards still running and counts each one's grant (`halt`)
    booked = [lambda: 0.0]
    halt = [None]
    try:
        warned = held["warn"]
        # review 1 F3: a day warning the plan did not print, said at the reserve, before any shard
        late = [] if free else [w for w in day_warn(job.budget_usd, asked, held["day_sum_usd"], lane.max_day_usd,
                                    held["hard_usd"]) if w["code"] in warned and w["code"] not in planned]
        from apilane import month as _month
        if mark and not free:
            _month.mark(roots, levels(p), now=now)
        # n210: the check groups the killed lane of the job this one resumes left, ended here
        from apilane import proc as _proc
        was = (getattr(job, "resume", None) or {}).get("from")
        try:
            left = _runs.left_checks(roots, was, _proc.alive) if _job.ID_RE.match(str(was)) else []
        except Exception:   # noqa: BLE001 -- a fault here never stops the job
            left = []
        if free:
            emit("started", fanout=job.id, **({"checks_left": left} if left else {}))
        else:
            emit("reserved", fanout=job.id, budget_usd=job.budget_usd,
                 day_sum_usd=ledger.day(roots, now=now)["sum_usd"],
                 **({"warn": warned} if warned else {}), **({"late": late} if late else {}),
                 **({"checks_left": left} if left else {}))

        cwd = _runs.cwd_for((ws or [{}])[0].get("repo") or getattr(job, "repo", None),
                            p.get("dirs") or getattr(job, "dirs", None))
        state = _Run(job, lane, roots, session, emit, now, started, pid_started, cwd=cwd,
                     free=free)
        state.events, state.places, state.provider = events, places, provider_of(p)
        for sig in previous:
            signal.signal(sig, state.on_signal)
        if early:   # a stop at the reservation: no shard starts, the job settles what it spent
            state.on_signal(early[0], None)
        if p.get("check") is not None:
            state.bound_sec = _runs.BOUND_SEC if bound_sec is None else bound_sec
        booked[0], halt[0] = state.floor, state.halt
        slots =[_Slot(n, s, "%s-%02d" % (job.id, n), p["shards"][n - 1]["model"])
                 for n, s in enumerate(job.shards, start=1)]
        kwargs = dict(session=session, roots=roots, lane=lane, claude=claude,
                      dirs=p["dirs"], timeout_sec=job.timeout_sec, restricted=restricted,
                      wrap=wrap, key=_no_key if free else lambda: value)
        for slot, choice in zip(slots, chosen if state.provider else ()):
            slot.choice = choice
            slot.view.update(provider=choice.name, **({"waits": None} if free else {}))
        wrecs = excl = over = tried = None
        if ws is not None:
            from apilane import run as _run, write as _write
            if check_dirs is None:
                from apilane import wall
                check_dirs = wall.check_dirs
            settle_write = settle_write or _write.settle
            lock = threading.Lock()     # every git call that writes in the repo (al20 R5)
            from apilane import job as _jobmod, verify as _verify
            ctx = _verify.Context(job=job, lane=lane, roots=roots, key=value, wrap=wrap,
                                  lock=lock, stop=state.stop, kwargs=kwargs, free=free,
                                  run_shard=state.mend(run_shard),
                                  settle=settle_write, bounded=lambda: state.bound_hit, emit=emit,
                                  progress=state.phase, events=state.event)
            state.ctx = ctx
            from apilane import probe as _probe
            ctx.tool = _probe.checktool_verdict(record) is True     # al22 R7
            ctx.resume = _probe.resume_verdict(record) is True      # al25 R8
            for slot, w in zip(slots, ws):
                slot.w, slot.roots_state = w, roots.state
                slot.view.update(branch=w.get("branch"), head=w.get("from_sha"),
                                 from_sha=w.get("from_sha"), worktree=w.get("worktree"),
                                 repo=w.get("repo"), **{"from": w.get("from")})  # review 1 B2
                slot.cmds = _jobmod.shard_check(job, slot.shard)
                slot.view["rounds"] = ctx.rounds if slot.cmds else None
                if slot.cmds:   # R4 a: the first turn's prompt names the commands
                    slot.prompt0 = slot.shard.prompt
                    slot.shard = slot.shard._replace(prompt=_verify.first_prompt(
                        slot.shard.prompt, slot.cmds, ctx.rounds, tool=ctx.tool))
                    if ctx.tool:
                        slot.serve = _verify.serve_for(ctx, slot)
                if state.stop.is_set():     # n288: a stop caught at the reservation holds none
                    continue
                why = _write.hold(w, lock)      # each branch held from the reservation (al20 R4)
                slot.held, slot.hold_why = why is None, why

            def prepare(slot):
                if slot.hold_why:
                    return slot.hold_why
                before = os.path.lexists(slot.w["worktree"])
                why = _write.make(slot.w, check_dirs, roots.home, lock=lock, held=True)
                slot.made = not before and os.path.lexists(slot.w["worktree"])
                slot.exclude = slot.w.pop("exclude", None)  # the done line's, never a record's (al9e)
                return why

            def settle_one(slot, shard_state):
                """Settle the shard once; a second caller waits on the settle in flight, so a
                record is there when this returns (review 1 B3)."""
                with state.cond:
                    mine = not slot.settling
                    slot.settling = True
                if not mine:
                    slot.settled.wait()
                    return

                def failed(why):
                    return dict(slot.w, head=slot.w["from_sha"], paths=[], ignored=[],
                                commit="refused:git", refused=[], state=shard_state, error=why)
                try:
                    try:
                        if slot.cmds:
                            rec = _verify.steps(ctx, slot, shard_state)
                        else:
                            # n189: `commit` once the screen has passed, before the commit
                            rec = settle_write(slot.w, state=shard_state, label=slot.shard.label,
                                               run=slot.run, key=value, home=roots.home,
                                               kind=slot.shard.type, lock=lock,
                                               before_commit=lambda _p: state.phase(
                                                   slot, phase="commit"))
                    except Exception as e:   # noqa: BLE001 -- the record says it; the others go on
                        rec = failed("error:%s" % type(e).__name__)
                    if not isinstance(rec, dict) or not rec.get("commit"):
                        rec = failed("error:record")
                    if not slot.cmds and rec.get("commit") == "refused:git" and (
                            _write.gone_line(rec.get("error")) or _verify._gone(slot.w)):
                        # R10, review 2 B2: a worktree or branch gone or moved under the helper
                        rec.update(state="failed", verify={
                            "proof": "unverified", "why": "state:failed", "rounds": 0,
                            "commands": []})
                    # al21b R7: every writing shard's record says what was proven
                    rec.setdefault("verify", _verify.no_check() if not slot.cmds else {
                        "proof": "unverified", "why": "state:failed", "rounds": 0,
                        "commands": []})
                    slot.wrec = rec
                    path = os.path.join(roots.state, "runs", slot.run, "run.json")
                    try:
                        with open(path) as fh:
                            run_rec = json.load(fh)
                        run_rec.update(rec)
                        _run._write_json(path, run_rec)
                    except (OSError, ValueError):
                        pass
                finally:
                    if slot.wrec is None:   # a BaseException in the settle: still a record
                        slot.wrec = failed("error:interrupted")
                    slot.settled.set()
                state.emit("write.end", run=slot.run, write=slot.wrec)

            state.prepare, state.settle_one = prepare, settle_one
        try:
            state.go(slots, run_shard, kwargs)
            if ws is not None:
                wrecs = [_write_end(slot, settle_one) for slot in slots]
                excl = next((s.exclude for s in slots if s.exclude), None)
                # al23 R1: a job of two or more committed helpers, once the last has settled, on
                # this thread: the overlap report, then the trial merge, each one call
                done = [(s, r) for s, r in zip(slots, wrecs) if r.get("commit") == "ok"]
                # al25 R6: a resumed job's kept helpers count toward its trial
                if len(done) + len(_kept(job)) >= 2:
                    try:
                        base = _base(job, ws[0])
                    except Exception:   # noqa: BLE001 -- n244: the trial's record says it
                        base = None
                    over = _overlap_of(ws[0], done, base)
                    _progress.overlap(events, over)     # al24 R6, phase 2: each its event
                    state.trial_phase("trial")
                    try:
                        tried = _trial_of(job, ws[0], done, ctx, lock, roots, value, state,
                                          p.get("check") is not None)
                    except Exception as e:  # noqa: BLE001 -- n244: as a raise in it (n202)
                        try:    # n319: in `_merges`' order, as the trial takes them
                            helpers = _merges(job, done)
                        except Exception:   # noqa: BLE001 -- n304: the kept, then the committed
                            helpers = [{"branch": b} for _l, b in _kept(job)] + [
                                {"branch": r["branch"]} for _s, r in done]
                        tried = _trial_error(job, ws[0], base or ws[0]["from_sha"], helpers, e)
                    finally:
                        state.trial_phase(None)
                    _progress.trial(events, tried)
            if free:
                state.final_counts(slots)
            spent = round(state.pool.settled, 6)
            booked[0] = None     # the settle below is the one; a raise in it is not settled twice
            if not free:
                ledger.settle(roots, fanout=job.id, spent_usd=spent, now=now,
                              max_month_usd=getattr(lane, "max_month_usd", None))
            state.close_live()
        finally:
            _restore_signals(previous)
    except BaseException:
        if booked[0] is not None:
            # review 3 B2: a second Ctrl-C or stop ends neither the stop nor the settle; the
            # signals are held ignored for their length, then restored
            held_sigs = _hold_signals()
            try:
                if halt[0] is not None:
                    try:
                        halt[0]()
                    except BaseException:   # noqa: BLE001 -- the settle below still runs
                        pass
                try:
                    if not free:
                        ledger.settle(roots, fanout=job.id, spent_usd=round(booked[0](), 6),
                                      now=now, max_month_usd=getattr(lane, "max_month_usd", None))
                except BaseException:   # noqa: BLE001 -- the first fault is the one that goes up
                    pass
            finally:
                for sig, handler in held_sigs.items():
                    signal.signal(sig, handler)
        _restore_signals(previous)      # tw17 B3: a raise before the run's own try, too
        raise
    shards = [s.result for s in slots]
    ok = sum(1 for r in shards if r.state == "ok")
    emit("done", fanout=job.id, ok=ok, failed=len(shards) - ok, spent_usd=spent,
         budget_usd=job.budget_usd, **({"exclude": excl} if excl else {}))
    # al20 R6: 0 only where every shard ended ok and every commit is ok; al21b R8: and every
    # shard that had a check is verified
    from apilane import verify as _verify
    rc = 0 if ok == len(shards) and all(r["commit"] == "ok" for r in wrecs or []) and all(
        _verify.verified(r) for r, s in zip(wrecs or [], slots) if s.cmds) else 1
    return FanoutResult(job.id, rc, spent, job.budget_usd, shards, wrecs, over, tried)


def _base(job, w):
    """The commit a job's overlap and trial are taken against: a resumed job's first base (al25
    R6), else the job's `from_sha`."""
    res = getattr(job, "resume", None)
    return (w.get("base_sha") or res["base"]) if res else w["from_sha"]


def _kept(job):
    """[(label, branch)] of a resumed job's kept helpers (al25 R6), else []."""
    res = getattr(job, "resume", None) or {}
    kept = list(res.get("kept") or [])
    labels = list(res.get("labels") or [])
    if len(labels) != len(kept):
        labels = [None] * len(kept)
    return list(zip(labels, kept))


def _merges(job, done):
    """The trial's helpers, each `{branch}`: the kept and the committed, in the first job's shard
    order where the job's `resume` names it, the kept first where it does not (al25 R6)."""
    got = [(lab, b) for lab, b in _kept(job)] + [(s.shard.label, r["branch"]) for s, r in done]
    order = list((getattr(job, "resume", None) or {}).get("order") or [])
    if order:
        place = {lab: i for i, lab in enumerate(order)}
        got = sorted(got, key=lambda g: place.get(g[0], len(order)))    # stable: the rest last
    return [{"branch": b} for _lab, b in got]


def _overlap_of(w, done, base=None):
    """The record's `overlap` (al23 R2) of the committed helpers `done`, (slot, record) pairs in
    shard order, against `base` (al25 R6) or `from_sha`; a raise in it reads as its `error`, and
    the job goes on."""
    from apilane import trial as _trial
    try:
        return _trial.overlap(w["repo"], base or w["from_sha"], [
            {"branch": r["branch"], "head": r.get("head"), "paths": r.get("paths")}
            for _s, r in done])
    except Exception as e:  # noqa: BLE001 -- the record says it
        return {"helpers": [r["branch"] for _s, r in done], "files": [],
                "error": "error:%s" % type(e).__name__}


def _trial_error(job, w, base, helpers, e):
    """The trial's record of a raise `e` before or in its merges: nothing merged or tried."""
    from apilane import trial as _trial
    why = "error:%s" % type(e).__name__
    return {"worktree": os.path.join(w["repo"], ".claude", "worktrees", job.id + _trial.SUFFIX),
            "branch": job.id + _trial.SUFFIX, "from_sha": base, "head": None,
            "merged": [], "conflicts": [], "untried": [h["branch"] for h in helpers],
            "error": why, "verify": {"proof": "unverified", "why": why, "rounds": 0,
                                     "commands": []}}


def _trial_of(job, w, done, ctx, lock, roots, key, state, proved):
    """The record's `trial` (al23 R3 to R6): the committed helpers' branches merged in shard
    order; the job-level check run on the result where the probe proved the check (R5). A raise
    in it reads as the trial's error (n202); one that is no `Exception` goes on once the trial's
    record, `left` with it, is its `trial` event (n174)."""
    from apilane import trial as _trial
    base, helpers, kept = w.get("from_sha"), [], []
    try:
        c = getattr(job, "check", None) or {}
        base = _base(job, w)    # n258: kept where `_merges` then raises
        helpers = _merges(job, done)
        return _trial.run(
            job=job, repo=w["repo"], from_sha=base,
            helpers=helpers, lock=lock, home=roots.home,
            key=key, ctx=ctx, check=c.get("commands") if proved else None,
            stopped=state.stop.is_set,
            bounded=lambda: state.bound_hit or (state.bound_sec is not None and
                                                state.elapsed() > state.bound_sec),
            run_dir=os.path.realpath(os.path.join(roots.state, "runs", job.id + _trial.SUFFIX)),
            kept=kept)
    except Exception as e:  # noqa: BLE001 -- the record says it; the exit code reads no trial
        return _trial_error(job, w, base, helpers, e)  # review 1 B2: `trial.run` keeps its own
    except BaseException:
        try:
            if kept:
                _progress.trial(state.events, kept[0])
        except Exception:   # noqa: BLE001 -- the first fault is the one that goes up
            pass
        raise
