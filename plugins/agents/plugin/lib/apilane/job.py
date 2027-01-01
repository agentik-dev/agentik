"""A fan-out's job: the JSON form, the short form, and the pick between them.

design/21 item 10. Nothing here prints; a refusal is a JobError with a `code`
and `fields` (seams section 2): job.shape, job.id, job.flag, job.type, job.tag, job.fable. A tag (packet
al7) has the id's pattern, which ends at the text's end, and may repeat across runs.
"""
import binascii
import collections
import json
import math
import os
import re
import sys
import time

SCHEMA = "agentik.fanout.job/1"
DEFAULT_JOBS = 4
DEFAULT_TIMEOUT_SEC = 900
DEFAULT_PROFILE = "review"
LABEL_MAX = 80
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,63}\Z")
KEYS = ("schema", "id", "budget_usd", "dirs", "shards", "max_shard_usd", "jobs",
        "timeout_sec", "tag", "repo", "from", "check", "resume", "provider")
# The keys the lane alone writes: `providers`, the provider each shard was shown on, in shard order,
# and `kinds`, the kind each had, null where no record says (`choose.choices` refuses a job that
# would now run on another of either). A caller's job needs none.
LANE_KEYS = ("providers", "kinds")
PROVIDER_KINDS = ("anthropic", "endpoint")
# The keys only a writing job holds (design/32 A4); `from` is `from_branch` on the Job.
WRITE_KEYS = ("repo", "from")
WRITERS_ID_MAX = 55     # al20 R3: a job of several writers names `<id>-NN` branches
WRITERS_ID_WHY = (" is too long for a job of several writers, which names its branches <id>-NN: "
                  "its id is at most %d characters in all" % WRITERS_ID_MAX)
DEFAULT_FROM = "main"
SHARD_KEYS = ("label", "type", "prompt", "fable", "check", "from")
# al21b R1: a writing job's `check`; a shard's `check` holds `commands` alone
CHECK_KEYS = ("commands", "env", "read", "wall_sec", "memory_mb", "rounds", "jobs")
CHECK_ROUNDS = (1, 5)
DEFAULT_ROUNDS = 3
DEFAULT_CHECK_JOBS = 1
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
# The old fan-out's flags that the lane does not take, each refused by name.
REFUSED = ("--model", "--out", "--claude-arg", "--phase", "--stagger-sec")
VALUED = ("--budget-usd", "--profile", "--tasks", "--add-dir", "-j", "--jobs",
          "--max-shard-usd", "--timeout-sec", "--id", "--tag")

# al25 R5: a writing shard's own `from`, a branch or a commit of the job's repo; None is the job's
Shard = collections.namedtuple("Shard", "label type prompt fable check from_ref",
                               defaults=(False, None, None))
Job = collections.namedtuple(
    "Job", "id budget_usd dirs shards max_shard_usd jobs timeout_sec tag repo from_branch check "
    "resume provider providers kinds", defaults=(None,) * 8)
# `provider`: the name of a provider the user's file declares (`choose.choices`), None where the
# job names none. Such a job may leave `budget_usd` out: it is then None, and a plan whose shards
# are key-billed all the same refuses it.
# al25 R4, R6: a resumed job's `resume`, {from, first, base, kept}: the job it came from, the first
# job's id, the first job's `from_sha` and the kept helpers' branches
RESUME_KEYS = ("from", "first", "base", "kept", "labels", "order")
RESUME_ID_WHY = (" is too long to resume, which names the new job <id>-rN: "
                 "at most %d characters" % 55)
SHA_RE = re.compile(r"^[0-9a-f]{40}\Z")


class JobError(Exception):
    def __init__(self, code, **fields):
        Exception.__init__(self, code)
        self.code = code
        self.fields = fields

    def __str__(self):
        return self.code


def _shape(field, why):
    return JobError("job.shape", field=field, why=why)


def _types(types):
    if types is None:
        from apilane import types as _t
        types = _t.TYPES
    return set(types)


def _number(value):
    """A finite int or float; an int too large for a float is none (review 1, R1-F4)."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _positive(obj, key, default):
    if obj.get(key) is None:
        return default
    value = obj[key]
    if not _number(value):
        raise _shape(key, "kind")
    if value <= 0:
        raise _shape(key, "range")
    return value


def _no_fable():
    from apilane import types as _t
    return _t.NO_FABLE


def writes(kind):
    """True when the type of this name is a writing type (design/32 A4)."""
    from apilane import types as _t
    return bool(getattr(_t.TYPES.get(kind), "writes", False))


def _commands(value, where):
    """A non-empty list of commands, each a non-empty list of strings (al21b R1): a tuple of lists."""
    if not isinstance(value, list):
        raise _shape(where, "kind")
    if not value:
        raise _shape(where, "empty")
    for n, argv in enumerate(value):
        if (not isinstance(argv, list) or not argv
                or not all(isinstance(a, str) and a for a in argv[:1])
                or not all(isinstance(a, str) for a in argv)):
            raise _shape("%s[%d]" % (where, n), "kind")
    return tuple(list(a) for a in value)


def check_options(value, jobs):
    """The job's `check` object as a dict: `commands`, `env`, the caps where given, `rounds` and
    `jobs` with their defaults (al21b R1, R2). The caps are judged against the user file at the
    plan."""
    if not isinstance(value, dict):
        raise _shape("check", "kind")
    for key in value:
        if key not in CHECK_KEYS:
            raise _shape("check.%s" % key, "unknown")
    if "commands" not in value:
        raise _shape("check.commands", "missing")
    out = {"commands": _commands(value["commands"], "check.commands")}
    env = value.get("env", {})
    if not isinstance(env, dict) or not all(
            isinstance(k, str) and ENV_NAME.match(k) and isinstance(v, str) and "\0" not in v
            for k, v in env.items()):
        raise _shape("check.env", "kind")
    out["env"] = dict(env)
    # folders the check alone reads and nothing of it writes, each under the variable that names it
    read = value.get("read", {})
    if not isinstance(read, dict) or not all(
            isinstance(k, str) and ENV_NAME.match(k) and isinstance(v, str) and v and "\0" not in v
            for k, v in read.items()):
        raise _shape("check.read", "kind")
    for name in read:
        if name in env:
            raise _shape("check.read.%s" % name, "twice")
    if read:
        out["read"] = dict(read)
    for key in ("wall_sec", "memory_mb"):
        if value.get(key) is not None:
            v = value[key]
            if not isinstance(v, int) or isinstance(v, bool):
                raise _shape("check." + key, "kind")
            if v < 1:
                raise _shape("check." + key, "range")
            out[key] = v
    for key, default, top in (("rounds", DEFAULT_ROUNDS, CHECK_ROUNDS[1]),
                              ("jobs", DEFAULT_CHECK_JOBS, jobs)):
        v = value.get(key, default)
        if not isinstance(v, int) or isinstance(v, bool):
            raise _shape("check." + key, "kind")
        if not 1 <= v <= top:
            raise _shape("check." + key, "range")
        out[key] = v
    return out


def shard_check(job, shard):
    """The commands a writing shard's check runs, or None (al21b R1): the shard's own list
    replaces the job's."""
    own = getattr(shard, "check", None)
    if own:
        return own
    c = getattr(job, "check", None)
    return c["commands"] if c else None


def check_view(job):
    """(the folders the job's check reads, its variables): the job's `dirs` and `env`, then each
    folder of `check.read` and the variable that names it, by its real path, which is the one the
    sandbox opens. The helpers' own turns are handed `dirs` alone."""
    c = getattr(job, "check", None) or {}
    read = {k: os.path.realpath(v) for k, v in (c.get("read") or {}).items()}
    return (list(getattr(job, "dirs", ()) or ()) + list(read.values()),
            dict(c.get("env") or {}, **read))


def has_check(job):
    """True where any shard of the job runs a check."""
    return any(shard_check(job, s) for s in job.shards)


def check_obj(c):
    """A job's check as its JSON form, as `from_obj` reads it back (a detached child's)."""
    if not c:
        return None
    return {k: ([list(a) for a in v] if k == "commands" else (dict(v) if k in ("env", "read") else v))
            for k, v in c.items()}


def new_id(now=None):
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now))
    return "f-%s-%s" % (stamp, binascii.hexlify(os.urandom(2)).decode())


def from_obj(obj, *, types=None):
    """Validate a decoded job object; return the Job."""
    known = _types(types)
    if not isinstance(obj, dict):
        raise _shape("job", "object")
    for key in obj:
        if key not in KEYS + LANE_KEYS:
            raise _shape(key, "unknown")
    if "schema" in obj and obj["schema"] != SCHEMA:
        raise _shape("schema", "value")
    jid = obj.get("id")
    if jid is None:
        jid = new_id()
    elif not isinstance(jid, str):
        raise _shape("id", "kind")
    elif not ID_RE.match(jid):
        raise JobError("job.id", id=jid)
    tag = obj.get("tag")
    if tag is not None and (not isinstance(tag, str) or not ID_RE.match(tag)):
        raise JobError("job.tag", tag=tag)
    provider = obj.get("provider")
    if "provider" in obj and not isinstance(provider, str):
        raise _shape("provider", "kind")
    if provider == "":
        raise _shape("provider", "empty")
    if obj.get("budget_usd") is None and provider is None:
        raise _shape("budget_usd", "missing")
    budget = _positive(obj, "budget_usd", None)
    budget = None if budget is None else float(budget)
    dirs = obj.get("dirs", [])
    if not isinstance(dirs, list) or not all(isinstance(d, str) and d for d in dirs):
        raise _shape("dirs", "kind")
    raw = obj.get("shards")
    if not isinstance(raw, list):
        raise _shape("shards", "kind" if "shards" in obj else "missing")
    if not raw:
        raise _shape("shards", "empty")
    shards = []
    for n, item in enumerate(raw):
        where = "shards[%d]" % n
        if not isinstance(item, dict):
            raise _shape(where, "kind")
        for key in item:
            if key not in SHARD_KEYS:
                raise _shape("%s.%s" % (where, key), "unknown")
        label = item.get("label")
        if label is None:
            label = "s%d" % (n + 1)
        elif (not isinstance(label, str) or not label or len(label) > LABEL_MAX
              or not label.isprintable()):
            raise _shape(where + ".label", "label")
        kind = item.get("type")
        if not isinstance(kind, str):
            raise _shape(where + ".type", "kind" if "type" in item else "missing")
        if kind not in known:
            raise JobError("job.type", type=kind)
        prompt = item.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            raise _shape(where + ".prompt", "kind" if "prompt" in item else "missing")
        fable = item.get("fable", False)
        if not isinstance(fable, bool):       # true or false, nothing else (al16 T3)
            raise _shape(where + ".fable", "kind")
        if fable and kind in _no_fable():
            raise JobError("job.fable", type=kind)
        own = None
        if "check" in item:
            c = item["check"]
            if not isinstance(c, dict):
                raise _shape(where + ".check", "kind")
            for key in c:
                if key != "commands":
                    raise _shape("%s.check.%s" % (where, key), "unknown")
            if "commands" not in c:
                raise _shape(where + ".check.commands", "missing")
            own = _commands(c["commands"], where + ".check.commands")
        ref = item.get("from")
        if "from" in item and (not isinstance(ref, str) or not ref):
            raise _shape(where + ".from", "kind")
        shards.append(Shard(label, kind, prompt, fable, own, ref))
    repo = from_branch = None
    if any(writes(s.type) for s in shards):
        # al20 R2, R3: one or more shards, every one of a writing type; several writers name
        # their branches `<id>-NN`, so the id leaves room for the suffix
        readers = [s.type for s in shards if not writes(s.type)]
        if readers:
            raise JobError("write.shape", shards=len(shards), type=readers[0])
        if len(shards) > 1 and len(named(jid, obj.get("resume"))) > WRITERS_ID_MAX:
            raise JobError("job.id", id=jid, writers=WRITERS_ID_WHY)
        repo = obj.get("repo")
        if not isinstance(repo, str) or not repo:
            raise _shape("repo", "kind" if "repo" in obj else "missing")
        from_branch = obj.get("from", DEFAULT_FROM)
        if not isinstance(from_branch, str) or not from_branch:
            raise _shape("from", "kind")
    else:
        for key in WRITE_KEYS:
            if key in obj:
                raise _shape(key, "unknown")
        # al21b R1: a reading job holds no check, at the job or at a shard
        if "check" in obj:
            raise _shape("check", "unknown")
        for n, s in enumerate(shards):
            if s.check is not None:
                raise _shape("shards[%d].check" % n, "unknown")
            if s.from_ref is not None:     # al25 R5: a reader starts at no commit
                raise _shape("shards[%d].from" % n, "unknown")
    max_shard = _positive(obj, "max_shard_usd", None)
    jobs = obj.get("jobs", DEFAULT_JOBS)
    if not isinstance(jobs, int) or isinstance(jobs, bool):
        raise _shape("jobs", "kind")
    if jobs < 1:
        raise _shape("jobs", "range")
    timeout = _positive(obj, "timeout_sec", DEFAULT_TIMEOUT_SEC)
    if isinstance(timeout, float) and timeout.is_integer():
        timeout = int(timeout)
    check = check_options(obj["check"], jobs) if "check" in obj else None
    resume = _resume(obj["resume"], repo) if obj.get("resume") is not None else None
    return Job(jid, budget, tuple(dirs), tuple(shards),
               None if max_shard is None else float(max_shard), jobs, timeout, tag, repo,
               from_branch, check, resume, provider, _providers(obj, len(shards)),
               _kinds(obj, len(shards)))


def _providers(obj, count):
    """The names of `providers`, one a shard, or None where the job has none."""
    got = obj.get("providers")
    if "providers" in obj and not (isinstance(got, list) and len(got) == count
                                   and all(isinstance(n, str) and n for n in got)):
        raise _shape("providers", "kind")
    return tuple(got) if got else None


def _kinds(obj, count):
    """The kinds of `kinds`, one a shard, or None where the job has none, as one written before
    the key was."""
    got = obj.get("kinds")
    if "kinds" in obj and not (isinstance(got, list) and len(got) == count
                               and all(k is None or k in PROVIDER_KINDS for k in got)):
        raise _shape("kinds", "kind")
    return tuple(got) if got else None


def named(jid, resume):
    """The id a job's length rule reads: a resumed job's first id (al25 R9), else its own."""
    first = resume.get("first") if isinstance(resume, dict) else None
    return first if isinstance(first, str) and jid.startswith(first + "-r") else jid


def _resume(value, repo):
    """A resumed job's `resume` (al25 R4): two job ids, a commit's 40 hex digits and a list of
    branch names; a reading job holds none."""
    if repo is None:
        raise _shape("resume", "unknown")
    if not isinstance(value, dict):
        raise _shape("resume", "kind")
    for key in value:
        if key not in RESUME_KEYS:
            raise _shape("resume.%s" % key, "unknown")
    for key in ("from", "first"):
        if not isinstance(value.get(key), str) or not ID_RE.match(value[key]):
            raise _shape("resume.%s" % key, "kind")
    if not isinstance(value.get("base"), str) or not SHA_RE.match(value["base"]):
        raise _shape("resume.base", "kind")
    kept = value.get("kept", [])
    if not isinstance(kept, list) or not all(isinstance(k, str) and k for k in kept):
        raise _shape("resume.kept", "kind")
    out = {"from": value["from"], "first": value["first"], "base": value["base"],
           "kept": list(kept)}
    # al25 R6, build 2: `labels` names each kept branch's helper, `order` the first job's labels in
    # its shard order, so the trial merges kept and new helpers in that order
    for key in ("labels", "order"):
        if key in value:
            got = value[key]
            if not isinstance(got, list) or not all(isinstance(k, str) and k for k in got):
                raise _shape("resume.%s" % key, "kind")
            out[key] = list(got)
    if "labels" in out and len(out["labels"]) != len(out["kept"]):
        raise _shape("resume.labels", "kind")
    return out


def to_obj(job):
    """The job as its JSON form, the object `from_obj` takes, each prompt whole, its id and tag
    fixed: a detached run's stdin and every run's `job.json` (al25 R3). A job's and a shard's
    `check` and a shard's `from` ride with it. Its `providers` and their `kinds` do where one is
    another than `anthropic`, so a job that is key-billed as ever reads as it did."""
    shown = any(n != "anthropic" for n in getattr(job, "providers", None) or ())
    return {"schema": SCHEMA, "id": job.id, "tag": getattr(job, "tag", None),
            "budget_usd": job.budget_usd, "dirs": list(job.dirs),
            "shards": [dict({"label": s.label, "type": s.type, "prompt": s.prompt},
                            **({"fable": True} if getattr(s, "fable", False) is True else {}),
                            **({"check": {"commands": [list(a) for a in s.check]}}
                               if getattr(s, "check", None) else {}),
                            **({"from": s.from_ref} if getattr(s, "from_ref", None) else {}))
                       for s in job.shards],
            "max_shard_usd": job.max_shard_usd, "jobs": job.jobs, "timeout_sec": job.timeout_sec,
            **({"repo": job.repo, "from": job.from_branch} if getattr(job, "repo", None) else {}),
            **({"check": check_obj(job.check)} if getattr(job, "check", None) else {}),
            **({"resume": dict(job.resume)} if getattr(job, "resume", None) else {}),
            **({"provider": job.provider} if getattr(job, "provider", None) else {}),
            **({"providers": list(job.providers)} if shown else {}),
            **({"kinds": list(job.kinds)} if shown and getattr(job, "kinds", None) else {})}


def _decode(text):
    try:
        return json.loads(text)
    except ValueError:
        raise _shape("job", "json")


def load(source, *, types=None, stdin=None):
    """Read a job from a JSON file, or from stdin when `source` is `-`."""
    if source == "-":
        text = (stdin or sys.stdin).read()
    else:
        try:
            with open(source) as f:
                text = f.read()
        except (OSError, UnicodeDecodeError):
            raise _shape("job", "unreadable")
    return from_obj(_decode(text), types=types)


def _tasks(path):
    """The old fan-out's --tasks: a JSON array, JSON lines or plain lines."""
    try:
        with open(path) as f:
            raw = f.read()
    except (OSError, UnicodeDecodeError):
        raise _shape("tasks", "unreadable")
    try:
        data = json.loads(raw)
    except ValueError:
        data = None
        items = []
        for line in raw.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line[0] in "{\"":
                try:
                    line = json.loads(line)
                except ValueError:
                    pass
            items.append(line)
    else:
        if isinstance(data, dict):
            data = data.get("tasks")
        if not isinstance(data, list):
            raise _shape("tasks", "kind")
        items = data
    out = []
    for item in items:
        if isinstance(item, str):
            out.append({"prompt": item})
        elif isinstance(item, dict):
            for key in item:
                if key not in ("label", "prompt"):
                    raise _shape("tasks.%s" % key, "unknown")
            out.append(dict(item))
        else:
            raise _shape("tasks", "kind")
    return out


def option_value(flag, text, kind):
    try:
        value = kind(text)
    except (ValueError, OverflowError):
        raise _shape(flag.lstrip("-").replace("-", "_"), "kind")
    if kind is float and not math.isfinite(value):
        raise _shape(flag.lstrip("-").replace("-", "_"), "kind")
    return value


def from_argv(argv, *, types=None):
    """The short form, made into the job its JSON twin would be."""
    opts = {"--add-dir": []}
    prompts = []
    args = list(argv)
    i = 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg == "--":
            prompts.extend(args[i:])
            break
        if not arg.startswith("-") or arg == "-":
            prompts.append(arg)
            continue
        name, eq, inline = arg.partition("=")
        if name in REFUSED:
            raise JobError("job.flag", flag=name)
        if name not in VALUED:
            raise JobError("job.flag", flag=name)
        if eq:
            value = inline
        elif i < len(args):
            value = args[i]
            i += 1
        else:
            raise _shape(name.lstrip("-").replace("-", "_"), "value")
        if name == "--add-dir":
            opts[name].append(value)
        else:
            opts["--jobs" if name == "-j" else name] = value
    obj = {"schema": SCHEMA}
    if "--budget-usd" not in opts:
        raise _shape("budget_usd", "missing")
    obj["budget_usd"] = option_value("--budget-usd", opts["--budget-usd"], float)
    profile = opts.get("--profile", DEFAULT_PROFILE)
    if writes(profile):
        raise JobError("write.short", profile=profile)
    tasks = _tasks(opts["--tasks"]) if "--tasks" in opts else []
    tasks.extend({"prompt": p} for p in prompts)
    for task in tasks:
        task["type"] = profile
    obj["shards"] = tasks
    obj["dirs"] = opts["--add-dir"]
    if "--id" in opts:
        obj["id"] = opts["--id"]
    if "--tag" in opts:
        obj["tag"] = opts["--tag"]
    if "--jobs" in opts:
        obj["jobs"] = option_value("--jobs", opts["--jobs"], int)
    if "--max-shard-usd" in opts:
        obj["max_shard_usd"] = option_value("--max-shard-usd", opts["--max-shard-usd"], float)
    if "--timeout-sec" in opts:
        obj["timeout_sec"] = option_value("--timeout-sec", opts["--timeout-sec"], float)
    return from_obj(obj, types=types)


def parse(argv, *, types=None, stdin=None):
    """The short form when --budget-usd is given, else one JOB argument."""
    argv = list(argv)
    if any(a == "--budget-usd" or a.startswith("--budget-usd=") for a in argv):
        return from_argv(argv, types=types)
    if len(argv) != 1:
        raise _shape("JOB", "count")
    return load(argv[0], types=types, stdin=stdin)
