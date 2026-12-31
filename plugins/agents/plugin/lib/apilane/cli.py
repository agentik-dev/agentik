"""The API lane's verbs (design/21 items 10 to 17), behind `agentik agents fanout` and `api`.

    fanout JOB | <the short form> [--dry-run] [--yes] [--detach] [--json]
    fanout wait [ID] [--timeout SEC] [--json] | fanout status [ID | --all] [--json] | fanout stop [ID]
    fanout diff [ID] [--json] | fanout watch [ID] [--since N] [--json]
    api status [--json] | api models [--json] | api probe | api key set [--recipient R] | api key remove

and three the dispatcher alone calls: `unwalled` (exit 2 with one line where the file says on or
is refused, 0 in silence where it says off), `help-lines` and `doctor-block` (printed only while
the file says on). Offline model discovery needs no account or configuration. The lane must be enabled
and its wall proved to run a job. `wait`, `status`, `stop` (packet al7) and `diff` (al19
D1) are answered
before the file is read, since they spend and start nothing. Every other row is reached through one `parts`
object, imported here when none is handed in.
"""
import getpass
import json
import math
import os
import platform
import re
import selectors
import shlex
import signal
import subprocess
import sys
import threading
import time
import types

_LIB = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
if _LIB not in sys.path:
    sys.path.insert(0, _LIB)

try:
    from agentik_term import term  # noqa: E402
    import agents_cli  # noqa: E402
except ImportError:
    term = None
    agents_cli = None

SESSION = re.compile(r"[A-Za-z0-9-]{1,128}\Z")
SESSION_ENV = ("CLAUDE_CODE_SESSION_ID", "AGENTIK_PARENT_SID", "ANTIGRAVITY_CONVERSATION_ID")
VERB_FLAGS = ("--dry-run", "--yes", "--json")
DETACH = "--detach"
RUN_VERBS = ("wait", "status", "stop", "diff", "watch")
ERROR_SCHEMA = "agentik.fanout.error/1"
FIXES = {"run.unknown": "agentik agents fanout status --all",
         "run.none": "agentik agents fanout status --all",
         "run.two": "agentik agents fanout status",
         "run.starting": "agentik agents fanout status",     # n374: `stop`'s as `--detach`'s
         "yes.need": "add --yes to run the job",
         "resume.from": "agentik agents fanout plan JOB"}     # n253: a new job, from a branch


def error_obj(code, fields=None, text=None, fix=None):
    """al24 R9's error object as a dict: `schema`, `code`, `fields`, `text`, `fix`."""
    from apilane import messages
    fields = {k: v if isinstance(v, (str, int, float, bool)) or v is None else str(v)
              for k, v in (fields or {}).items()}
    return {"schema": ERROR_SCHEMA, "code": code, "fields": fields,
            "text": text if text is not None else messages.say(code, **fields),
            "fix": fix or FIXES.get(code, "agentik agents fanout --help")}


def say_fix(err, code):
    """n391: a refusal's last line in text mode, the `fix` its `--json` object carries."""
    from apilane import messages
    err(messages.say("fix.line", fix=error_obj(code)["fix"]))


def fanout_error(stdout, code, fields=None, text=None, fix=None):
    """al24 R9: a fan-out verb's refusal under `--json`, one object on stdout."""
    try:
        stdout.write(json.dumps(error_obj(code, fields, text, fix), sort_keys=True) + "\n")
        stdout.flush()
    except (OSError, ValueError):
        pass
RUNS_SCHEMA = "agentik.agents.fanout/1"
PARTS = {
    "parse": ("job", "parse"), "plan": ("fanout", "plan"), "run": ("fanout", "run"),
    "day": ("ledger", "day"), "find_claude": ("argv", "find_claude"), "build_argv": ("argv", "build"),
    "build_env": ("env", "build"), "started": ("proc", "started"), "alive": ("proc", "alive"),
    "wall_backend": ("wall", "backend"), "wrap": ("wall", "wrap"), "check_dirs": ("wall", "check_dirs"),
    "key_load": ("key", "load"), "key_store": ("key", "store"), "key_remove": ("key", "remove"),
    "key_present": ("key", "present"), "probe_run": ("probe", "run"),
    "probe_ensure": ("probe", "ensure"), "probe_read": ("probe", "read"),
    "probe_passed": ("probe", "passed"), "cli_version": ("probe", "cli_version"),
}


class Parts:
    """The other rows' functions, each imported on first use."""

    def __getattr__(self, name):
        if name not in PARTS:
            raise AttributeError(name)
        import importlib
        module, attr = PARTS[name]
        fn = getattr(importlib.import_module("apilane." + module), attr)
        setattr(self, name, fn)
        return fn


class Shut:
    """stdout where fd 1 was closed at start (`>&-`), which Python leaves None, and stderr where
    fd 2 was (`2>&-`, al19 S2): each write goes nowhere, so a verb ends with its own code, and
    `--help` goes to stderr, where Python sends a help while `sys.stdout` is None (packet
    ab1-brokenpipe R1, its F1)."""

    def write(self, text):
        return len(text)

    def flush(self):
        pass


class Usage(Exception):
    pass


def session_id(env=None):
    """First valid session id across host env vars (at most 128 letters, digits, dashes), else `none`."""
    source = os.environ if env is None else env
    for name in SESSION_ENV:
        value = source.get(name, "")
        if isinstance(value, str) and value and SESSION.match(value):
            return value
    return "none"


def api_models(as_json):
    """List the locally supported models without touching account state or the API."""
    from apilane import types as t
    opus = [name for name, spec in t.TYPES.items() if spec.model == t.OPUS]
    sonnet = [name for name, spec in t.TYPES.items() if spec.model == t.SONNET]
    fable = [name for name in t.TYPES if name not in t.NO_FABLE]
    if as_json:
        return json.dumps({
            "schema": "agentik.api.models/1", "account_availability": "unknown",
            "api.opus_model": {"default": t.OPUS, "choices": t.OPUS_MODELS, "types": opus},
            "sonnet": {"model": t.SONNET, "types": sonnet},
            "fable": {"model": t.FABLE, "types": fable},
        })
    return "\n".join([
        "Locally supported models. Account availability is unknown.",
        "Set api.opus_model in ~/.config/agentik/agents/config.yaml for " + ", ".join(opus) + ".",
        *["  " + model + (" (default)" if model == t.OPUS else "") for model in t.OPUS_MODELS],
        "These types always use %s — %s." % (t.SONNET, ", ".join(sonnet)),
        'With "fable": true, %s use %s instead.' % (", ".join(fable), t.FABLE),
    ])


def verb_words(argv):
    words = [argv[0]]
    if argv[0] == "api" and len(argv) > 1 and argv[1] in ("status", "probe", "key"):
        words.append(argv[1])
        if argv[1] == "key" and len(argv) > 2 and argv[2] in ("set", "remove"):
            words.append(argv[2])
    return " ".join(words)


def main(argv, *, roots=None, parts=None, stdin=None, stdout=None, stderr=None, child=None):
    stdin = sys.stdin if stdin is None else stdin
    raw_stdout = sys.stdout if stdout is None else stdout
    stdout = Shut() if raw_stdout is None else raw_stdout
    raw_stderr = sys.stderr if stderr is None else stderr
    # al19 S2 (n117): fd 2 closed at start (`2>&-`) leaves `sys.stderr` None, and a stream may go
    # later: each line is then dropped and the verb ends with its own code, no traceback
    stderr = Shut() if raw_stderr is None else raw_stderr
    from apilane import config, messages, paths

    def err(text):
        try:
            stderr.write(text + "\n")
            stderr.flush()
        except (OSError, ValueError):
            pass

    def _refuse_usage(label="usage", thing="agentik agents", state="invalid arguments",
                      why="", fix="agentik agents fanout --help"):
        if agents_cli is not None and t is not None:
            agents_cli.refuse(t, label=label, thing=thing, state=state, why=why, fix=fix)
        else:
            err(why or messages.say("lane.usage"))

    if agents_cli is not None:
        try:
            flags, rest = agents_cli.parse_flags(list(argv))
        except ValueError as exc:
            t_err = agents_cli.make_term(out=None if isinstance(stdout, Shut) else stdout,
                                         err=None if isinstance(stderr, Shut) else stderr)
            agents_cli.refuse(t_err, label="surface", thing="--plain and --json", state="cannot be combined",
                              why=str(exc), fix="agentik agents fanout status --json")
            return 2
        t = agents_cli.make_term(flags, out=None if isinstance(stdout, Shut) else stdout,
                                 err=None if isinstance(stderr, Shut) else stderr)
        argv = list(rest) + (["--json"] if flags.get("json_mode") else [])
    else:
        t = None
        argv = list(argv)

    if argv in (["--help"], ["-h"], ["help"]):
        help_text = messages.say("fanout.help")
        if isinstance(stdout, Shut):
            err(help_text)
        elif agents_cli is not None and t is not None:
            agents_cli.write_help(t, help_text, version=agents_cli.plugin_version(_LIB),
                                  tool_name="agentik agents fanout", out=stdout)
        else:
            stdout.write(help_text + "\n")
        return 0
    if argv in (["--version"], ["version"]):
        ver = agents_cli.plugin_version(_LIB) if agents_cli is not None else "0.0.0"
        stdout.write(ver + "\n")
        stdout.flush()
        return 0
    if not argv or argv[0] not in ("fanout", "api", "unwalled", "help-lines", "doctor-block"):
        _refuse_usage(state="invalid lane verb", why=messages.say("lane.usage"))
        return 2
    verb, quiet = argv[0], argv[0] in ("help-lines", "doctor-block")
    if verb == "api" and argv[1:] in (["--help"], ["-h"], ["help"]):
        api_help = ("usage: agentik agents api status [--json] | models [--json] | probe | "
                    "key set [--recipient R] | key remove\n"
                    "Use api models to list supported api.opus_model values offline.")
        if isinstance(stdout, Shut):
            err(api_help)
        elif agents_cli is not None and t is not None:
            agents_cli.write_help(t, api_help, version=agents_cli.plugin_version(_LIB),
                                  tool_name="agentik agents api", out=stdout)
        else:
            stdout.write(api_help + "\n")
        return 0
    if argv in (["api", "models"], ["api", "models", "--json"]):
        stdout.write(api_models("--json" in argv) + "\n")
        return 0
    if argv[:1] == ["fanout"]:     # al26 R2: text, read with the lane off
        i = next((k for k, a in enumerate(argv[1:], 1) if a != "--json"), None)
        if i is not None and argv[i] == "example":   # tw4 n221: `--json` before the verb too
            return example(argv[1:i] + argv[i + 1:], stdout, err)
    if roots is None:
        try:
            roots = paths.account()
        except paths.HomeError as e:
            if quiet:
                return 0
            err(messages.say(e.code, **e.fields))
            return 2
    picked = run_verb(argv[1:]) if verb == "fanout" else None
    fan_json = verb == "fanout" and "--json" in argv
    if picked is not None:
        try:
            return run_verbs(picked, roots, Parts() if parts is None else parts, stdout, err)
        except Usage:
            if fan_json:
                fanout_error(stdout, "lane.usage")
            _refuse_usage(thing="agentik agents fanout", why=messages.say("lane.usage"))
            return 2
    try:
        lane = config.lane(roots)
    except config.ConfigFault as e:
        if quiet:
            return 0
        err(messages.say(e.code, **e.fields))
        return 2
    if quiet:
        if lane.enabled:
            parts = Parts() if parts is None else parts
            text = help_lines() if verb == "help-lines" else doctor_block(roots, lane, parts)
            stdout.write(text + "\n")
        return 0
    if verb == "unwalled":
        if not lane.enabled:
            return 0
        err(messages.say("wall.platform", platform=platform.system()))
        return 2
    if not lane.enabled and not (verb == "fanout" and _endpoints(roots)):
        if fan_json:
            fanout_error(stdout, "off", {"verb": verb_words(argv),
                                         "config": paths.tilde(roots.config, roots.home)},
                         fix="agentik agents api status")
        err(messages.say("off", verb=verb_words(argv), config=paths.tilde(roots.config, roots.home)))
        if argv == ["api", "status"]:
            _live_rows(roots, Parts() if parts is None else parts, stdout)
        return 2
    parts = Parts() if parts is None else parts
    try:
        try:
            backend = parts.wall_backend()
        except ImportError:
            backend = None
        if backend is None:
            err(messages.say("wall.platform", platform=platform.system()))
            return 2
        if verb == "fanout":
            return fanout(argv[1:], roots, lane, parts, stdin, stdout, err, child, t=t)
        return api(argv[1:], roots, lane, parts, stdin, stdout, err, t=t)
    except Usage:
        if fan_json:
            fanout_error(stdout, "lane.usage")
        _refuse_usage(thing="agentik agents " + verb, why=messages.say("lane.usage"))
        return 2
    except ImportError as e:
        err(messages.say("module.missing", name=getattr(e, "name", None) or "a module"))
        return 2
    except Exception as e:   # noqa: BLE001 -- an error a user may see carries a code
        code = getattr(e, "code", None)
        if not isinstance(code, str):
            raise
        if fan_json:
            fanout_error(stdout, code, getattr(e, "fields", None) or {})
        err(messages.say(code, **(getattr(e, "fields", None) or {})))
        return 1 if code == "probe.fail" and argv[:2] == ["api", "probe"] else 2


def _endpoints(roots):
    """True where the user's file declares an endpoint: a job may then be planned with the lane
    off, and the plan refuses it as off where its shards are key-billed all the same."""
    from apilane import choose
    return choose.endpoints(roots)


EXAMPLE_PATH = "/path/to/your/repo"


def example_obj(kind):
    """al26 R2: `{"job": ..., "notes": ...}`, a whole job of the type with every key it takes (a
    writing type's with `check` and two shards) and a note a key, keyed like the job. The job
    passes `job.from_obj` as it is; `dirs` and `repo` name a path the caller replaces."""
    from apilane import job as _job, types as _types
    writes = _job.writes(kind)
    n = 2 if writes else 1
    floor = max(_types.floor(kind), 1.0)     # a table with its floors at 0 (a test's) still parses
    shard = {"label": "part-1", "type": kind, "prompt": "What this helper is to do, in full.",
             "fable": False}
    job = {"schema": _job.SCHEMA, "id": "example-" + kind, "tag": "example",
           "provider": "anthropic",
           "budget_usd": round(floor * n, 2), "max_shard_usd": floor, "jobs": n,
           "timeout_sec": _job.DEFAULT_TIMEOUT_SEC, "dirs": [] if writes else [EXAMPLE_PATH]}
    notes = {
        "schema": "the job's schema, as it is",
        "id": "the job's id: letters, digits and dashes, at most 64; omitted, one is made",
        "tag": "an optional word that groups jobs in fanout status",
        "provider": "optional: anthropic, the key-billed models, or a provider the user's file "
                    "declares; omitted, the repository's file may name one, else anthropic",
        "budget_usd": "the most the whole job spends; under the types' floors it is raised to them",
        "max_shard_usd": "the most one helper spends; optional",
        "jobs": "how many helpers run at once",
        "timeout_sec": "the most one turn of a helper runs, in seconds",
        "dirs": ("the folders a reading helper reads: replace the path" if not writes else
                 "more folders the helpers may read; none here"),
        "shards": {"label": "the helper's name in every record and line",
                   "type": "one of the types: %s" % ", ".join(sorted(_types.ROLES)),
                   "prompt": "the helper's whole task; it sees nothing else",
                   "fable": "true runs the helper on Fable, for work that is really complex "
                            "(never on explore or mend)"}}
    if writes:
        shards = [dict(shard, label="part-%d" % k, **{"from": _job.DEFAULT_FROM})
                  for k in range(1, n + 1)]
        shards[0]["check"] = {"commands": [["make", "lint"]]}
        job.update({"repo": EXAMPLE_PATH, "from": _job.DEFAULT_FROM, "shards": shards,
                    "check": {"commands": [["make", "test"]], "env": {"CI": "1"},
                              "read": {}, "wall_sec": 600, "memory_mb": 4096,
                              "rounds": _job.DEFAULT_ROUNDS, "jobs": 1}})
        notes["shards"].update({
            "from": "the branch or commit this helper starts at; the job's from by default",
            "check": "this helper's own check commands, in place of the job's"})
        notes.update({
            "repo": "the repository the helpers edit, one listed in api.write_repos: replace "
                    "the path",
            "from": "the branch or commit the helpers start at",
            "check": {"commands": "each command's argv, run in the worktree after each turn, "
                                  "no network",
                      "env": "variables the commands get",
                      "read": "folders the commands read and do not write, such as a module "
                              "cache, each under the variable that names it",
                      "wall_sec": "the most one command runs, in seconds",
                      "memory_mb": "the most memory one command takes",
                      "rounds": "turns a helper gets to make the check pass, 1 to 5",
                      "jobs": "how many checks run at once, at most the job's jobs"}})
    else:
        job["shards"] = [shard]
    return {"job": job, "notes": notes}


def example(args, stdout, err):
    """`fanout example [TYPE] [--json]`: one JSON object, read with no config and no key."""
    from apilane import messages, types as _types
    as_json = "--json" in args
    rest = [a for a in args if a != "--json"]
    if rest in (["--help"], ["-h"]):    # tw4 n221: its usage line, asked for, exits 0
        stdout.write("usage: agentik agents fanout example [TYPE] [--json]\n")
        stdout.flush()
        return 0
    if len(rest) > 1 or any(a.startswith("-") for a in rest):
        if as_json:
            fanout_error(stdout, "lane.usage")
        err(messages.say("lane.usage"))
        return 2
    kind = rest[0] if rest else "review"
    if kind not in _types.ROLES:
        fields = {"type": kind, "types": ", ".join(sorted(_types.ROLES))}
        if as_json:
            fanout_error(stdout, "example.type", fields,
                         fix="agentik agents fanout example " + sorted(_types.ROLES)[0])
        err(messages.say("example.type", **fields))
        return 2
    stdout.write(json.dumps(example_obj(kind), indent=None if as_json else 2) + "\n")
    stdout.flush()
    return 0


def help_lines():
    from apilane import messages
    return messages.say("help.fanout") + "\n" + messages.say("help.api")


def _as_dict(r):
    return dict(r._asdict()) if hasattr(r, "_asdict") else dict(vars(r))


def _stamp():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def fanout(rest, roots, lane, parts, stdin, stdout, err, child=None, t=None):
    from apilane import messages, report, runs
    if rest[:1] in (["--help"], ["-h"], ["help"]):
        if isinstance(stdout, Shut):
            err(messages.say("fanout.help"))
        elif t is not None:
            agents_cli.write_help(t, messages.say("fanout.help"), version=agents_cli.plugin_version(_LIB),
                                  tool_name="agentik agents fanout", out=stdout)
        else:
            stdout.write(messages.say("fanout.help") + "\n")
        return 0
    dry, yes, as_json = (f in rest for f in VERB_FLAGS)
    detach = DETACH in rest
    args = [a for a in rest if a not in VERB_FLAGS and a != DETACH]
    if not args:
        raise Usage()
    if args[0] == "resume":
        return fanout_resume(args[1:], roots, lane, parts, stdin, stdout, err, child, dry, yes,
                             as_json, detach)
    if args[0] == "plan":       # al26 R1: today's --dry-run as a verb; a job file `./plan`
        args, dry = args[1:], True
        if not args:
            raise Usage()
    try:
        job = parts.parse(args, stdin=stdin)
    except Exception as e:      # noqa: BLE001 -- only a coded refusal is the plan's
        code = getattr(e, "code", None)
        if not (dry and as_json and isinstance(code, str)):
            raise
        # settled: a job that does not parse is the plan's one refusal, nothing after it known
        obj = error_obj(code, getattr(e, "fields", None) or {})
        stdout.write(json.dumps({"schema": PLAN_SCHEMA, "plan": None, "refusals": [obj]}) + "\n")
        stdout.flush()
        err(obj["text"])
        return 2
    return _run_job(job, roots, lane, parts, stdin, stdout, err, child, dry, yes, as_json, detach,
                    words=args)


RESUME_VALUED = ("--budget-usd", "--only", "--prompt-file")
PLAN_SCHEMA = "agentik.fanout/1"


def _takes(fn, name):
    """fn takes a keyword `name` (a stand-in plan of a test may not)."""
    import inspect
    try:
        ps = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return name in ps or any(p.kind == p.VAR_KEYWORD for p in ps.values())


def _ends(job, lane, plan, rounds, sec):
    """The `ends.by` line of a detached job, its bound counted as the run counts it."""
    from apilane import messages, runs
    at = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(time.time() + sec))
    more = ", its waits for a place not counted" if (plan or {}).get("kind") == "endpoint" else ""
    if (plan or {}).get("check") is not None:    # al21b R9: the bound counts the checks
        return messages.say("ends.by.check", id=job.id, rounds=rounds, at=at,
                            helper=runs.secs(runs.helper_sec(job, lane))) + more
    return messages.say("ends.by", id=job.id, rounds=rounds, timeout=runs.secs(job.timeout_sec),
                        at=at) + more


def plan_json(job, roots, lane, parts, stdout, err, detach, resumed=None):
    """al26 R1: `fanout plan JOB --json` and `fanout JOB --dry-run --json`, one object: the plan,
    with `probes` and `bound`, and `refusals`, every refusal the run would make in the order it
    meets them, each al24's error object (a missing key is `key.none`, and the plan's `key`; a
    used id is `id.taken` or `id.used`, review 1 B1). A job on an endpoint uses no key and writes
    no line of the day's log, so neither is asked: its `key` is `unneeded`. Nothing is reserved, run or written. Exit 0
    with no refusal, else the first's (2)."""
    from apilane import fanout as _fanout, job as _jobs, key as _key, messages, runs
    refs = []
    try:
        plan = (parts.plan(job, lane=lane, roots=roots, refusals=refs)
                if _takes(parts.plan, "refusals") else parts.plan(job, lane=lane, roots=roots))
    except Exception as e:      # noqa: BLE001 -- a coded refusal is listed, any other raised
        if not isinstance(getattr(e, "code", None), str):
            raise
        refs.append(e)
        plan = None
    if plan is not None and resumed is not None:
        plan = dict(plan, resume=resumed)
    owed = False
    check = _jobs.has_check(job)
    if check:
        failed = _fanout.check_on_file(roots)
        if failed:
            refs.append(_fanout.FanoutError("check.unproved", failed=", ".join(failed)))
        owed = failed is None
    bound = ends = None
    try:
        rounds, sec = runs.check_bound(_fanout.capped(job, lane), lane)     # tw4 n219
        bound = {"rounds": rounds, "sec": sec, "ends_by": time.strftime(
            "%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + sec))}
        if detach:
            ends = _ends(job, lane, plan, rounds, sec)
    except runs.RunError as e:
        if detach and e.code not in [getattr(r, "code", None) for r in refs]:
            refs.append(e)
    # al26 review 1 B1: a used id where the run meets it: a folder of that id at `runs.make`,
    # before the key; the day's log's reservation at `ledger.reserve`, after it. Review 2 B1: a
    # folder the foreground run's sweep removes first is none; `--detach` makes it with no sweep
    taken = runs.used(roots, job.id, alive=getattr(parts, "alive", None), detach=detach)
    if taken is not None:
        refs.append(taken)
    # al26 build 2: the run refuses with no key, so the plan lists it; `key` stays
    billed = not (plan or {}).get("kind")
    missing = billed and _key.missing(roots)
    if missing:
        refs.append(_key.KeyStoreError("key.none", store=roots.store))
    logged = None if taken is not None else (runs.logged if billed else runs.begun)(roots, job.id)
    if logged is not None:
        refs.append(logged)
    if plan is not None:
        plan = dict(plan, probes=_fanout.probes_on_file(roots, job, check), bound=bound,
                    key="unneeded" if not billed else "missing" if missing else "present")
    objs = [error_obj(r.code, getattr(r, "fields", None) or {}) for r in refs]
    stdout.write(json.dumps({"schema": PLAN_SCHEMA, "plan": plan, "refusals": objs}) + "\n")
    stdout.flush()
    if ends is not None:
        err(ends)
    if owed:
        err(messages.say("check.owed"))
    for o in objs:
        err(o["text"])
    return 2 if objs else 0


def fanout_resume(args, roots, lane, parts, stdin, stdout, err, child, dry, yes, as_json, detach):
    """al25 R4: `fanout resume <id> [--budget-usd N] [--only LABEL] [--prompt-file FILE]`, a new
    job built from the old one's file and records, run as any job is."""
    from apilane import job as _jobs, messages, resume as _resume
    word, got = None, {}
    i = 0
    while i < len(args):
        a = args[i]
        if a in RESUME_VALUED:
            if i + 1 >= len(args) or a in got:
                raise Usage()
            got[a], i = args[i + 1], i + 2
            continue
        if a.startswith("-") or word is not None:
            raise Usage()
        word, i = a, i + 1
    if word is None or ("--prompt-file" in got) != ("--only" in got):
        raise Usage()
    budget = None
    if "--budget-usd" in got:
        budget = _jobs._value("--budget-usd", got["--budget-usd"], float)
        if budget <= 0:
            raise _jobs.JobError("job.shape", field="budget_usd", why="range")
    prompt = None
    if "--prompt-file" in got:
        prompt = _prompt_file(got["--prompt-file"])
        if prompt is None:
            raise _jobs.JobError("job.shape", field="--prompt-file", why="read")
        if not prompt.strip():
            raise _jobs.JobError("job.shape", field="--prompt-file", why="empty")
    try:
        new, info = _resume.plan(roots, word, alive=parts.alive, budget_usd=budget,
                                 only=got.get("--only"), prompt=prompt)
    except _resume.ResumeError as e:
        if e.code != "resume.done":
            raise
        if not (dry or yes) and any(isinstance(g, dict) and g.get("state") == "running"
                                    for g in e.fields.get("checks_left") or ()):
            # n368: a group to signal is asked for first, as a run is (no terminal: refused)
            if as_json:
                return _yes_refusal(stdout, err, args, detach, e.fields["id"])
            err(messages.say(e.code, **e.fields))
            if not (hasattr(stdin, "isatty") and stdin.isatty()):
                err(messages.say("yes.need"))
                return 2
            err(messages.say("ask.end").rstrip("\n"))
            if stdin.readline().strip().lower() not in ("y", "yes"):
                err(messages.say("no.end", id=e.fields["id"]))
                return 1
        if e.fields.get("checks_left") and not dry:     # review 1 F1: no lane starts to end it
            from apilane import runs as _runs
            try:
                e.fields["checks_left"] = _runs.left_checks(roots, e.fields["id"], parts.alive)
            except Exception:   # noqa: BLE001 -- n367: said as not ended, never as the plan's
                # review 1 F1: only a group the plan read as `running` was to be ended
                e.fields["checks_left"] = [
                    dict(g, state="unended") if g.get("state") == "running" else g
                    for g in e.fields["checks_left"] if isinstance(g, dict)]
        text = messages.say(e.code, **e.fields)
        if as_json:
            obj = error_obj(e.code, e.fields, text)     # n366: `checks_left` a string, as al24 R9
            try:
                stdout.write(json.dumps(obj, sort_keys=True) + "\n")
                stdout.flush()
            except (OSError, ValueError):
                pass
        err(text)
        return 0
    job = _jobs.from_obj(new)
    return _run_job(job, roots, lane, parts, stdin, stdout, err, child, dry, yes, as_json, detach,
                    resumed=info, words=args)


def _resume_lines(info):
    lines = ["resume: from job %s (first %s), base %s, %s (spent $%.2f before)" % (
        info["from"], info["first"], (info["base"] or "")[:12],
        "no budget" if info["budget_usd"] is None else "budget $%.2f" % info["budget_usd"],
        info["spent_usd"])]
    if info["kept"]:
        lines.append("  kept: " + ", ".join("%s (%s)" % (k["label"], k["branch"])
                                            for k in info["kept"]))
    for n in info["notes"]:
        lines.append("  %s: %s" % (n["label"], n["note"])
                     + (", the cut turn had touched %s" % ", ".join(n["cut"]) if n["cut"] else ""))
    return lines


def _run_job(job, roots, lane, parts, stdin, stdout, err, child, dry, yes, as_json, detach,
             resumed=None, words=None):
    from apilane import messages, report, runs  # noqa: F401 -- as `fanout` imported them
    if getattr(job, "providers", None) is None and (
            resumed is not None or runs.adopted(roots, job.id, stdout)):
        # R27: the parent that showed this job, or the run it resumes, named no provider
        job = job._replace(providers=("anthropic",) * len(job.shards),
                           kinds=("anthropic",) * len(job.shards))
    if dry and as_json:
        return plan_json(job, roots, lane, parts, stdout, err, detach, resumed)
    plan = parts.plan(job, lane=lane, roots=roots)
    from apilane import fanout as _fanout
    # R27: what is shown here is what runs, in this process or in the detached child
    rows = plan.get("shards") or []
    if len(rows) == len(job.shards):
        job = job._replace(providers=tuple(s.get("provider", "anthropic") for s in rows),
                           kinds=(plan.get("kind") or "anthropic",) * len(rows))
    if resumed is not None:
        plan = dict(plan, resume=resumed)
    # al21b review 1 N4, N5: the probe record's verdict on the check pass, read and never run, is
    # judged here, so the dry run and a detached job's parent refuse as the run would; where the
    # record holds no pass, the run makes it first
    owed = False
    if plan.get("check") is not None:
        failed = _fanout.check_on_file(roots)
        if failed:
            raise _fanout.FanoutError("check.unproved", failed=", ".join(failed))
        owed = failed is None
    # the job as asked runs and is handed to a detached child: its plan raises it to its floors and
    # judges the hard bounds on what it asked (al17 B1, review 1 F1)
    ends = None
    if detach:
        rounds, sec = runs.check_bound(job, lane)
        ends = _ends(job, lane, plan, rounds, sec)
    if as_json and not (dry or yes):
        return _yes_refusal(stdout, err, words, detach, resumed["from"] if resumed else None)
    if as_json:
        if dry or not yes:
            stdout.write(json.dumps({"schema": "agentik.fanout/1", "plan": plan}) + "\n")
    elif dry or not yes:
        stdout.write(messages.plan(plan, lane) + "\n")
        for line in _resume_lines(resumed) if resumed else ():
            stdout.write(line + "\n")
    else:                       # running: stdout is one line a shard, the plan is progress
        err(messages.plan(plan, lane))
        for line in _resume_lines(resumed) if resumed else ():
            err(line)
    if ends is not None:
        if as_json or (yes and not dry):
            err(ends)
        else:
            stdout.write(ends + "\n")
    stdout.flush()
    if dry and owed:
        err(messages.say("check.owed"))
    if dry:
        from apilane import key as _key
        if not plan.get("kind") and _key.missing(roots):
            err(messages.say("dry.key", none=messages.say("key.none", store=roots.store)))
        return 0
    if not yes:
        if not (hasattr(stdin, "isatty") and stdin.isatty()):
            if as_json:
                fanout_error(stdout, "yes.need")
            err(messages.say("yes.need"))
            return 2
        err(messages.say("ask").rstrip("\n"))
        if stdin.readline().strip().lower() not in ("y", "yes"):
            err(messages.say("no.answer"))
            return 1
    from apilane.types import OPUS_MODELS
    opus = None if plan.get("kind") else next(      # an endpoint's model is not the user's Opus
        (s["model"] for s in plan.get("shards", []) if s.get("model") in OPUS_MODELS), None)
    if detach:
        return detach_run(job, roots, stdout, err, as_json, child, parts.started,
                          notes=dict(_fanout.notices(plan), **_fanout.provider_of(plan)),
                          free=plan.get("kind") == "endpoint", opus=opus)
    runs.sweep(roots, alive=parts.alive)
    # the run's folder by one exclusive mkdir, as --detach takes it, unless this is the detached
    # child of the folder's maker (its stdout is the folder's log.txt): one run a folder (R1-F2, F3)
    made = None
    if not runs.adopted(roots, job.id, stdout):
        made = runs.make(roots, job.id, alive=parts.alive)[1]
    elif opus is not None:
        # The parent writes its choice before it sends the job on stdin. Only the user
        # file selects a model. A different or unverifiable parent plan cannot spend.
        record = runs.read(roots, job.id, own=True) or {}
        if (record.get("child") or {}).get("opus_model") != opus:
            err(messages.say("detach.model"))
            return 2
    try:
        runs.claim(roots, job.id, os.getpid(), parts.started)   # seen before it spends (R2-F1)
        return _foreground(job, roots, lane, parts, stdout, err, as_json)
    finally:
        if made is not None:
            runs.drop(roots, job.id, made)


def _yes_refusal(stdout, err, words, detach, resumed=None):
    """al26 R7 (n214): under --json the verb never asks; the refusal is its one object. `resumed`
    is the id of a resume's old job, else None."""
    from apilane import messages
    # the caller's words where they join to at most 200 bytes, else JOB (a long prompt)
    # review 1 note 7: `--detach` kept where the caller gave it; a job on stdin is JOB
    # review 2 B2: a resume's line is the caller's own resume words, over 200 bytes its id
    # and OPTIONS; note 7: only a job argument `-` alone is JOB, a prompt word `-` stays
    words = list(words or ())
    said = "JOB" if words == ["-"] and resumed is None else " ".join(
        shlex.quote(a) for a in words)
    short = said and len(said.encode("utf-8")) <= 200
    tail = " --detach --json" if detach else " --json"
    seen = (("agentik agents fanout resume %s --dry-run" % (
                said if short else shlex.quote(resumed) + " OPTIONS"))
            if resumed is not None else "agentik agents fanout plan %s" % (
                said if short else "JOB")) + tail
    text = messages.say("yes.need.json", plan=seen)
    fanout_error(stdout, "yes.need", text=text,
                 fix="add --yes to run the job; %s shows what it would run" % seen)
    err(text)
    return 2


def _prompt_file(path):
    """`--prompt-file`'s text (al25 review 1 B3): a link to a regular file is the caller's and is
    followed; a FIFO, a folder or any file not regular is None at once, never a wait; at most
    `runs.OWN_MAX` bytes of UTF-8."""
    import stat
    from apilane import runs
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except (OSError, TypeError, ValueError):
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > runs.OWN_MAX:
            return None
        with os.fdopen(os.dup(fd), "rb") as fh:
            raw = fh.read(runs.OWN_MAX + 1)
        return raw.decode("utf-8") if len(raw) <= runs.OWN_MAX else None
    except (OSError, ValueError):
        return None
    finally:
        os.close(fd)


def _mark(roots, job):
    """al25 R7, review 1 B2: a resumed job's reservation, where its start.json is written (a
    detached child's own), gives the old job's record `resumed_as`; a refusal or an end before
    it leaves the old record as it was. Where the mark cannot be written the job runs on, and
    `resume.live` still reads this job's folder as running (note 9)."""
    res = getattr(job, "resume", None)
    if res:
        from apilane import resume as _resume, runs
        try:
            _resume.mark(roots, res["from"], job.id)
        except (runs.RunError, OSError):
            pass


def _resumed(job):
    """A resumed job's records name the job it came from and the first job (al25 R7)."""
    res = getattr(job, "resume", None)
    return {"resumed_from": res["from"], "first": res["first"]} if res else {}


def _raised_usd(job):
    """The budget the job runs with, raised to its floors (al17 B1); None where it names none."""
    from apilane import fanout as _fanout
    return None if job.budget_usd is None else _fanout.floored(job)[0].budget_usd


def _foreground(job, roots, lane, parts, stdout, err, as_json):
    # bound here, before any closure reads them: `ensure_probe` asks `_fanout` (al20 review 1 B1)
    from apilane import fanout as _fanout, messages, report, runs, write as _write
    session = session_id()
    held = {}
    claude = parts.find_claude()

    def free():
        return (held.get("plan") or {}).get("kind") == "endpoint"

    def record_start(rec):
        try:
            runs.write(roots, job.id, "start.json", rec)
        except runs.RunError as e:
            if free():      # no reservation counts against the day
                e.fields["free"] = True
            raise

    def emit(event, **fields):
        if event == "plan":
            held["plan"] = fields.get("plan") or {}
        elif event in ("reserved", "started"):      # `started`: no price, so nothing is reserved
            held["late"] = fields.get("late") or []
            pid = os.getpid()
            plan = held.get("plan") or {}
            # one record a shard for several writers, one record for one (al20 review 1 B2)
            repo = ((_fanout.writes_of(plan) or [{}])[0].get("repo")
                    or getattr(job, "repo", None))
            dirs = plan.get("dirs") or getattr(job, "dirs", None)
            record_start({
                "schema": runs.START_SCHEMA, "id": job.id, "pid": pid,
                "pid_started": parts.started(pid), "session": session if session else "none",
                "tag": getattr(job, "tag", None), "at": _stamp(),
                "budget_usd": None if free() else _raised_usd(job), **_fanout.provider_of(plan),
                "cwd": runs.cwd_for(repo, dirs), "writing": _write.writing(job),
                **_resumed(job),
                **({"warn": fields["warn"]} if fields.get("warn") else {})})
            _mark(roots, job)
            for w in fields.get("late") or []:     # review 1 F3: the day's warning at the reserve
                err(messages.say(w["code"], **{k: v for k, v in w.items() if k != "code"}))
            err(messages.say(event, **fields))
        elif event in ("shard.start", "shard.end"):
            line = report.line(session, roots, alive=parts.alive,   # the shard starting counts (ab1 R3)
                               starting=fields.get("run") if event == "shard.start" else None)
            if line:
                err(line)
        elif event == "counts.none":
            held["uncounted"] = True
            err(messages.say(event, **fields))
        elif event == "done":
            # from the run's return to the write of fanout.json a settled run keeps its record
            if threading.current_thread() is threading.main_thread():
                held["term"] = signal.signal(signal.SIGTERM, signal.SIG_IGN)
            held["exclude"] = fields.get("exclude")
            err(messages.say("done", free=free(), **fields))

    def ensure_probe(path):
        if getattr(job, "repo", None):   # a writing job waits on a writer's pass (design/32 C12),
            from apilane import types as _types     # one a writing type it holds (al20 R7)
            rec = None
            for name in _fanout.writer_types(job):
                rec = parts.probe_ensure(claude=path, roots=roots, build_argv=parts.build_argv,
                                         build_env=parts.build_env, wrap=parts.wrap, emit=emit,
                                         writer=True, writer_type=_types.TYPES[name])
            return rec
        return parts.probe_ensure(claude=path, roots=roots, build_argv=parts.build_argv,
                                  build_env=parts.build_env, wrap=parts.wrap, emit=emit)

    result = parts.run(job, lane=lane, roots=roots, session=session, claude=claude, wrap=parts.wrap,
                       key=lambda: parts.key_load(roots), ensure_probe=ensure_probe,
                       started=parts.started, emit=emit, **({"mark": False} if as_json else {}))
    shards = list(result.shards or [])
    obj = dict(result_obj(result, session), **_fanout.provider_of(held.get("plan")))
    if free():
        # a sum without a helper's counts would read as less than the job used
        obj["tokens"] = None if held.get("uncounted") else runs.add_tokens(
            getattr(s, "tokens", None) for s in shards)
    wrecs = getattr(result, "write", None) or [None] * len(shards)
    try:
        # the done line's note rides in the record too, so a detached run's `wait` says it (ab1 R2)
        note = {"exclude": held["exclude"]} if held.get("exclude") else {}
        runs.write(roots, result.id, "fanout.json", dict(obj, tag=getattr(job, "tag", None),
                                                          ended=_stamp(), **note,
                                                          **_resumed(job)))
    except runs.RunError:
        pass
    finally:
        if "term" in held:
            signal.signal(signal.SIGTERM, held.pop("term"))
    if as_json:
        # review 1 F4: the JSON carries every notice the plain plan prints, and the month's are
        # marked said for the day only once it is written
        from apilane import month as _month
        stdout.write(json.dumps(dict(obj, **_fanout.notices(held.get("plan"), held.get("late")))) + "\n")
        stdout.flush()
        _month.mark(roots, _fanout.levels(held.get("plan") or {}))
    else:
        for s, w in zip(shards, wrecs):
            stdout.write(messages.shard(s, w) + "\n")
        for line in messages.overlap_lines(obj) + messages.trial_lines(obj):    # al23 R2, R6
            stdout.write(line + "\n")
    stdout.flush()
    return result.rc


def result_obj(result, session):
    """The fan-out's record, fanout.json's and `--json`'s: each writing shard carries its own
    `write` record (al20 R6); `overlap` and `trial` are a several-writer job's, else null (al23)."""
    obj = {"schema": "agentik.fanout/1", "id": result.id, "rc": result.rc,
           "session": session, "spent_usd": result.spent_usd,
           "budget_usd": result.budget_usd, "shards": [_as_dict(s) for s in result.shards or []],
           "overlap": getattr(result, "overlap", None), "trial": getattr(result, "trial", None)}
    for s, w in zip(obj["shards"], getattr(result, "write", None) or []):
        if w is not None:
            s["write"] = w
    return obj


def default_child(env=None):
    """The detached child's prefix: the interpreter and flags of the dispatcher's lane_py, with
    this file's real path (R2)."""
    env = os.environ if env is None else env
    cache = env.get("XDG_CACHE_HOME") or (env.get("HOME", "") + "/.cache")
    return [sys.executable, "-I", "-X", "pycache_prefix=%s/agentik/pycache" % cache,
            os.path.realpath(__file__)]


def job_obj(job):
    """The parsed job as its JSON form, its id and tag fixed: the child's stdin, `job.to_obj`
    (al25 R3). A job's and a shard's `check` ride with it (al21b R1)."""
    from apilane import job as _jobs
    return _jobs.to_obj(job)


def _text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def _feed_job(pipe, data: bytes, deadline: float) -> None:
    """Send a complete job or close stdin within the child's startup window."""
    with pipe, selectors.DefaultSelector() as ready:
        fd = pipe.fileno()
        os.set_blocking(fd, False)
        ready.register(fd, selectors.EVENT_WRITE)
        pending = memoryview(data)
        while pending:
            left = deadline - time.monotonic()
            if left <= 0 or not ready.select(left):
                return
            try:
                sent = os.write(fd, pending[:65536])
            except BlockingIOError:
                continue
            if sent <= 0:
                raise OSError("detached job write made no progress")
            pending = pending[sent:]


def detach_run(job, roots, stdout, err, as_json, child=None, started=None, notes=None, free=False,
               opus=None):
    """--detach: start `fanout - --yes` in a session of its own, then poll, never signal, until
    its start.json holds its pid (0), it is gone (1 reserved, else its own exit), or 120 s (124).
    It records the child's pid, start time and any planned Opus version in child.json.
    It removes only the folder it made
    while that holds no start.json (R1-F2, F4). Its --json line carries `notes`, the plan's notices
    (review 1 F4); the child, run with --yes, prints them to its log and marks the month's. It
    carries `start_path` too, the absolute path of the run's start.json (al19 S1, n64). Under
    --json a child that ends before its start.json is one error object, a plain job's as
    `fanout resume`'s (n213, n245): `detach.lost`, else `detach.ended`; one still starting at
    120 s is `run.starting` (n336). `free`, for a job on an endpoint: nothing is reserved, so what
    says that it started is its start record alone, and a child that is gone with no end record
    after that one reads `detach.lost`."""
    from apilane import messages, proc, runs
    budget = None if free else _raised_usd(job)
    data = json.dumps(job_obj(job)).encode()
    path, made = runs.make(roots, job.id)
    err(messages.say("detach.starting", id=job.id))
    log = os.path.join(path, "log.txt")
    try:
        fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND, 0o600)
    except OSError:
        runs.drop(roots, job.id, made)
        raise
    try:
        kid = subprocess.Popen(list(child or default_child()) + ["fanout", "-", "--yes"],
                               stdin=subprocess.PIPE, stdout=fd, stderr=fd,
                               start_new_session=True, close_fds=True)
    except OSError:
        os.close(fd)
        runs.drop(roots, job.id, made)
        raise
    os.close(fd)
    deadline = time.monotonic() + runs.START_SEC
    try:
        record = {"pid": kid.pid, "pid_started": (started or proc.started)(kid.pid)}
        if opus is not None:
            record["opus_model"] = opus
        runs.write(roots, job.id, "child.json", record)
    except runs.RunError:
        pass
    try:
        _feed_job(kid.stdin, data, deadline)
    except OSError:
        pass
    while True:
        done = kid.poll() is not None
        seen = runs.read(roots, job.id) or {}
        start = seen.get("start") or {}
        lost = free and done and start.get("pid") == kid.pid and not seen.get("end")
        if start.get("pid") == kid.pid and not lost:
            if as_json:
                stdout.write(json.dumps({"schema": "agentik.fanout/1", "id": job.id, "pid": kid.pid,
                                         "session": start.get("session"), "tag": getattr(job, "tag", None),
                                         "budget_usd": budget,
                                         "start_path": os.path.abspath(os.path.join(path, "start.json")),
                                         **(notes or {})}) + "\n")
            else:
                stdout.write(job.id + "\n")
            stdout.flush()
            err(messages.say("detach.done", id=job.id, pid=kid.pid, budget_usd=budget, free=free))
            return 0
        if done:
            text = _text(log).rstrip("\n")
            if lost or any(l.get("kind") == "reserve" and l.get("pid") == kid.pid
                   for l in runs.usage(roots, job.id)):
                said = messages.say("detach.lost", id=job.id, budget_usd=budget, free=free)
                err(said)
                if text:
                    err(text)
                if as_json:
                    fanout_error(stdout, "detach.lost", {"id": job.id, "budget_usd": budget}, said)
                else:
                    say_fix(err, "detach.lost")
                return 1
            if text:
                err(text)
            runs.drop(roots, job.id, made)
            rc = kid.returncode
            if as_json:     # n213: the child's last line is what it said; n375: `exit` is the
                # child's return code here, not the verb's, which is 2 for 0, else 128 - rc below 0
                # (n392: above 0 the verb returns rc itself, so the two agree)
                said = ([l for l in text.split("\n") if l.strip()] or [""])[-1]
                fanout_error(stdout, "detach.ended", {"id": job.id, "exit": rc}, text=(
                    "fan-out %s: its process ended (exit %s) before its start record; nothing is "
                    "reserved.%s" % (job.id, rc, " It said: " + said if said else "")))
            else:
                say_fix(err, "detach.ended")
            return 2 if rc == 0 else (rc if rc > 0 else 128 - rc)
        if time.monotonic() >= deadline:
            if as_json:     # n336: one error object, as an early end's
                fanout_error(stdout, "run.starting", {"id": job.id, "exit": 124}, text=(
                    "fan-out %s: still starting after %s s, no pid yet; its log: %s" % (
                        job.id, runs.START_SEC, log)))
                return 124
            stdout.write(job.id + "\n")
            stdout.flush()
            say_fix(err, "run.starting")
            return 124
        time.sleep(0.05)


def run_verb(rest):
    """(verb, its words, --json) when the first word left once the verb's flags are dropped is
    wait, status or stop; a job file of that name is ./wait."""
    words = [a for a in rest if a not in VERB_FLAGS and a != DETACH]
    if words and words[0] in RUN_VERBS:
        return words[0], words[1:], "--json" in rest
    return None


def _types_text(names):
    counts = {}
    for n in names:
        counts[n] = counts.get(n, 0) + 1
    return ", ".join("%d %s" % (c, n) for n, c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def _running_text(row):
    from apilane import report
    names = [x["type"] for x in row["running"]]
    return "%d running" % len(names) + (" (%s)" % _types_text(names) if names else "") + (
        ", " + report.waiting_text(row["waiting"]) if row.get("waiting") else "")


def _when(at, now):
    """A start: local `HH:MM` today, else `Mon DD HH:MM`; `-` where there is none."""
    if at is None:
        return "-"
    try:
        t, today = time.localtime(at), time.localtime(now)
    except (OverflowError, OSError, ValueError):
        return "-"
    return time.strftime("%H:%M" if t[:3] == today[:3] else "%b %d %H:%M", t)


def _took(s):
    """A duration as the status tool writes an age: `40s`, `4m`, `1h02m`, `2d03h`."""
    if s is None or not math.isfinite(s):
        return "-"
    s = max(0, int(s))
    if s < 60:
        return "%ds" % s
    if s < 3600:
        return "%dm" % (s // 60)
    if s < 86400:
        return "%dh%02dm" % (s // 3600, s % 3600 // 60)
    return "%dd%02dh" % (s // 86400, s % 86400 // 3600)


def _fields(row, now):
    """S4: the start, shards `done/total` and the duration, each `-` where the record lacks it."""
    from apilane import runs
    began = runs.start_at(row.get("started"), now)
    ended = runs.end_at(row.get("ended"), began, now)
    done, total = row.get("shards_done"), row.get("shards_total")
    shards = "-" if done is None or total is None else "%d/%d" % (done, total)
    if began is None:
        took = None
    elif row["state"] == "ended":
        took = None if ended is None else ended - began
    else:
        took = now - began if row["state"] in ("running", "starting") else None
    return "%s  %s  %s" % (_when(began, now), shards, _took(took))


def status_line(row, now=None):
    from apilane import messages
    now = time.time() if now is None else now
    text = _running_text(row) + (", %d queued" % row["queued"] if row["queued"] else "")
    text = "" if row["state"] == "ended" else text + "  "   # an ended run drops `0 running`
    spent = "%s of %s" % (messages.cents(row["spent_usd"]), messages.cents(row["budget_usd"]))
    if row.get("provider"):     # on an endpoint there is no price to show
        spent = "%sprovider %s" % ("" if row.get("kind") == "endpoint" else spent + "  ",
                                   row["provider"])
    line = "%s %s  %s  %s%s  session %s  tag %s" % (
        row["id"], row["state"], _fields(row, now), text, spent,
        (row["session"] or "-")[:8], row["tag"] or "-")
    if row.get("write"):
        line = "\n".join([line] + _write_lost_lines(row["write"]))
    return line


def _founds(found):
    """A lost run's found records: one, or a list for several writers (al20 R6)."""
    return found if isinstance(found, list) else [found] if found else []


def _shard(s):
    return types.SimpleNamespace(state=s.get("state"), cost_usd=s.get("cost_usd"),
                                 estimated=s.get("estimated"), result_path=s.get("result_path"),
                                 label=s.get("label"), reason=s.get("reason"))


def _write_lost_lines(found):
    """A lost writing run's worktrees, each one's changed paths and the lines a person runs
    (F19), for each writing shard (al20 R6)."""
    from apilane import messages
    out = []
    for f in _founds(found):
        out += [messages.say("write.left", worktree=f["worktree"],
                             paths=", ".join(f["paths"]) or "none")] + [
            "  " + line for line in f["lines"]]
    return out


def run_verbs(picked, roots, parts, stdout, err):
    """`fanout wait`, `status`, `stop` (R3 to R5) and `diff` (al19 D1), answered whatever the
    lane's file says."""
    from apilane import messages, runs
    verb, args, as_json = picked
    word, timeout, every, since = None, float(runs.WAIT_SEC), False, 0
    i = 0
    while i < len(args):
        a = args[i]
        i += 1
        if verb == "wait" and (a == "--timeout" or a.startswith("--timeout=")):
            if a == "--timeout":
                if i >= len(args):
                    raise Usage()
                value, i = args[i], i + 1
            else:
                value = a.split("=", 1)[1]
            try:
                timeout = float(value)
            except ValueError:
                raise Usage()
            if not math.isfinite(timeout) or timeout < 0:
                raise Usage()
        elif verb == "status" and a == "--all" and not every:
            every = True
        elif verb == "watch" and (a == "--since" or a.startswith("--since=")):
            if a == "--since":
                if i >= len(args):
                    raise Usage()
                value, i = args[i], i + 1
            else:
                value = a.split("=", 1)[1]
            if not (value.isascii() and value.isdigit()):   # review 1 B5
                raise Usage()
            since = int(value)
        elif a.startswith("--") or word is not None:
            raise Usage()
        else:
            word = a
    if verb == "status" and every and word is not None:
        raise Usage()
    session = session_id()
    if verb == "diff":
        return show_diff(roots, word, session, as_json, stdout, err)
    if verb == "watch":
        return watch(roots, word, since, session, as_json, parts, stdout, err)
    try:
        if verb == "status":
            rows = runs.status(roots, word, every_run=every, session=session, alive=parts.alive)
            if word is not None:    # al24 R5, R8: each helper of the job named
                for r in rows:
                    r["helpers"] = runs.helpers_of(roots, r["id"], alive=parts.alive)
                    # phase 2: an ended job's `overlap` and `trial` (al23), where it holds them
                    end = (runs.read(roots, r["id"]) or {}).get("end") or {}
                    r.update((k, end[k]) for k in ("overlap", "trial") if k in end)
            if as_json:
                stdout.write(json.dumps({"schema": RUNS_SCHEMA, "ok": True, "tool": "agents",
                                         "running": sum(len(r["running"]) for r in rows),
                                         "by_type": runs.by_type(rows), "runs": rows}) + "\n")
            else:
                for r in rows:
                    stdout.write(status_line(r) + "\n")
                    if word is not None and r["state"] != "ended":
                        for h in r.get("helpers") or []:
                            stdout.write("  " + helper_line(h) + "\n")
                        if r.get("phase") == "trial":
                            stdout.write("  " + trial_line(r) + "\n")
                    if word is not None and r["state"] == "ended":     # n206, as `wait` says
                        for line in messages.overlap_lines(r) + messages.trial_lines(r):
                            stdout.write("  " + line + "\n")
                    if word is not None:
                        run_rec = runs.read(roots, r["id"])
                        for s in (runs.failed_shards(roots, run_rec) if run_rec else []):
                            stdout.write("  " + messages.shard(_shard(s), s.get("write")) + "\n")
            stdout.flush()
            return 0
        if verb == "wait":
            try:
                res = runs.wait(roots, word, session=session, timeout=timeout, alive=parts.alive)
            except KeyboardInterrupt:
                # n267: a ^C ends the wait as it ends `watch`: by the signal, no traceback
                try:
                    signal.signal(signal.SIGINT, signal.SIG_DFL)
                    os.kill(os.getpid(), signal.SIGINT)
                except (OSError, ValueError):   # not the main thread: the code the shell reads
                    pass
                return 130
        else:
            res = runs.stop(roots, word, session=session, alive=parts.alive)
    except runs.RunError as e:
        text = messages.say(e.code, **e.fields)
        if as_json:     # al24 R9: one object, a refusal included
            fanout_error(stdout, e.code, e.fields, text)
        if not (verb == "status" and as_json):
            err(text)
        if verb == "stop" and not as_json:
            say_fix(err, e.code)
        return 124 if e.code == "run.starting" else 2
    return show(verb, res, as_json, timeout, stdout, err, roots=roots)


def helper_line(h):
    """`fanout status <id>`'s line of one helper (al24 R5)."""
    doing = h.get("phase") or h.get("state")
    if doing == "place":
        doing = "waits for a place on %s" % h.get("waits")
    bits = ["%s (%s): %s" % (h.get("label"), h.get("type"), doing)]
    if h.get("rounds") and h.get("round") is not None:  # tw16 F2: an ended helper has none
        bits.append("round %s of %s" % (h.get("round"), h.get("rounds")))
    if h.get("check"):
        bits.append("check %s, %ss" % (h.get("check"), h.get("check_sec")))
    bits.append("%s turns, $%.4f" % (h.get("turns") or 0, float(h.get("cost_usd") or 0.0)))
    if h.get("last"):
        bits.append("last %s" % h["last"])
    if h.get("head"):
        bits.append("head %s" % str(h["head"])[:12])
    return ", ".join(bits)


def trial_line(row):
    """`fanout status <id>`'s line of the job's trial merge while it runs (al24, phase 2)."""
    if row.get("check"):
        return "trial merge: check %s, %ss" % (row["check"], row.get("check_sec"))
    return "trial merge: running"


def _line_out(stdout, text):
    """N267: `text` and its newline in one write, flushed; a ^C between the two is held and
    raised once the line is out, so no reader gets half a line."""
    held = []
    previous = held     # not the main thread: written as before, with no signal call (n354)
    if threading.current_thread() is threading.main_thread():
        try:
            previous = signal.signal(signal.SIGINT, lambda signum, _frame: held.append(signum))
        except ValueError:
            pass
    try:
        stdout.write(text + "\n")
        stdout.flush()
    finally:
        if previous is not held:    # None: a handler set outside Python, read as the default
            signal.signal(signal.SIGINT, signal.SIG_DFL if previous is None else previous)
        if held:    # review 1 F1: the ^C wins over a write that failed after it
            signal.raise_signal(signal.SIGINT)


def watch(roots, word, since, session, as_json, parts, stdout, err):
    """`fanout watch` (al24 R7): one line an event, flushed; `wait`'s exit codes at the end."""
    from apilane import messages, progress, runs
    try:
        for kind, obj in runs.watch(roots, word, session=session, since=since,
                                    alive=parts.alive):
            if kind == "event":
                _line_out(stdout, json.dumps(obj, sort_keys=True) if as_json
                          else progress.brief(obj))
                continue
            if kind == "wait":
                _line_out(stdout, json.dumps(obj, sort_keys=True) if as_json else
                          "- place.wait run=%s label=%s: waits for a place on %s" % (
                              obj.get("run"), obj.get("label"), obj.get("provider")))
                continue
            run, end_kind, row = obj["run"], obj["kind"], obj["row"]
            if end_kind == "ended":
                rc = run["end"].get("rc")
                return rc if rc in (0, 1) else 1
            if end_kind == "lost":
                err(messages.say("run.lost", id=run["id"], budget_usd=row["budget_usd"],
                                 free=row.get("kind") == "endpoint",
                                 log_text="; its log: %s" % run["log"] if run["log"] else ""))
            elif end_kind == "gone":
                err(messages.say("run.gone", id=run["id"], spent_usd=obj.get("spent_usd"),
                                 budget_usd=row["budget_usd"]))
            elif end_kind == "never":
                err(messages.say("run.never", id=run["id"],
                                 log_text="; its log: %s" % run["log"] if run["log"] else ""))
            return 1
    except runs.RunError as e:
        text = messages.say(e.code, **e.fields)
        if as_json:
            fanout_error(stdout, e.code, e.fields, text)
        err(text)
        return 124 if e.code == "run.starting" else 2
    except KeyboardInterrupt:
        # tw13 n200: a ^C ends the watch, which only reads, with no traceback, and by the signal
        # as before (review 1 F1), so a calling shell script stops at it too
        try:
            stdout.flush()
        except (OSError, ValueError):
            pass
        try:
            signal.signal(signal.SIGINT, signal.SIG_DFL)
            os.kill(os.getpid(), signal.SIGINT)
        except (OSError, ValueError):   # not the main thread: the code the shell would read
            pass
        return 130
    return 1


def show_diff(roots, word, session, as_json, stdout, err):
    """`fanout diff` (al19 D1): 0 with each writing shard's diff, 1 where a shard's commit is not
    ok (each shard still listed where another committed, al20 review 2 B2), 2 where no run or no
    writing shard is named or git cannot diff."""
    from apilane import messages, runs
    try:
        fid, shards = runs.diff(roots, word, session=session)
    except runs.RunError as e:
        if as_json:
            fanout_error(stdout, e.code, e.fields)
        err(messages.say(e.code, **e.fields))
        return 1 if e.code == "diff.commit" else 2
    rc = 0 if all(s["commit"] == "ok" for s in shards) else 1
    if as_json:
        stdout.write(json.dumps({"schema": RUNS_SCHEMA, "ok": True, "tool": "agents", "id": fid,
                                 "shards": shards}) + "\n")
    else:
        for s in shards:
            stdout.write("%s %s (%s): %s, branch %s, %s..%s, state %s, commit %s\n" % (
                fid, s["label"], s["type"], s["worktree"], s["branch"], str(s["base"])[:12],
                str(s["head"])[:12], s["state"], s["commit"]))
            for line in s["stat"]:
                stdout.write(line + "\n")
            if s["inspect_before_check"]:
                stdout.write("inspect_before_check: %s\n" % ", ".join(s["inspect_before_check"]))
            if s["commit"] != "ok":
                why = ("none: the shard's commit is %s, not ok; nothing of it was committed to "
                       "check" % s["commit"])
            else:
                why = "none: the shard ended %s, not ok; read its branch before any check" % (
                    s["state"])
            stdout.write("gate: %s\n" % (s["gate"] or why))
    stdout.flush()
    return rc


def _live_rows(roots, parts, stdout):
    """`api status` off: the runs `fanout status --all` lists that are live, `running` or
    `starting`, one status line each; none, nothing (ab1 R4)."""
    from apilane import runs
    try:
        rows = runs.status(roots, None, every_run=True, session=session_id(), alive=parts.alive)
    except runs.RunError:
        return
    for r in rows:
        if r["state"] in ("running", "starting"):
            stdout.write(status_line(r) + "\n")
    stdout.flush()


def show(verb, res, as_json, timeout, stdout, err, roots=None):
    """What `wait` and `stop` print: the id first, then the run's end or its state."""
    from apilane import messages, runs
    run, kind, row = res["run"], res["kind"], res["row"]
    fid, free = run["id"], row.get("kind") == "endpoint"
    if res.get("sent"):
        err(messages.say("run.sent", id=fid, pid=res["sent"]))
    if kind == "ended":
        end = run["end"]
        if as_json:     # al24 R8: each helper as a harness reads it, beside the record's keys
            stdout.write(json.dumps(dict(end, helpers=runs.helpers(roots, end)) if roots is not None
                                    and verb == "wait" else end) + "\n")
        else:
            stdout.write(fid + "\n")
            for s in end.get("shards") or []:
                if isinstance(s, dict):
                    stdout.write(messages.shard(_shard(s), s.get("write")) + "\n")
            for line in messages.overlap_lines(end) + messages.trial_lines(end):  # al23 R6
                stdout.write(line + "\n")
        err(messages.say("done", fanout=fid, ok=row["shards_ok"], failed=row["shards_failed"],
                         spent_usd=end.get("spent_usd"), budget_usd=end.get("budget_usd"), free=free,
                         exclude=end.get("exclude")))
        rc = end.get("rc") if end.get("rc") in (0, 1) else 1
    else:
        if as_json and verb == "wait" and roots is not None:     # al26 R8: each helper
            row = dict(row, helpers=runs.helpers_of(       # tw16 B5: the lane as `wait` judged it
                roots, fid, alive=lambda _p, _a: kind == "running"))
        stdout.write((json.dumps(row) if as_json else fid) + "\n")
        groups = res.get("groups", 0)
        if kind == "lost":
            err(messages.say("run.lost", id=fid, budget_usd=row["budget_usd"], free=free,
                             log_text="; its log: %s" % run["log"] if run["log"] else ""))
            for line in _write_lost_lines(row["write"]) if row.get("write") else []:
                err(line)
            rc = 1
        elif kind == "gone":
            err(messages.say("run.gone", id=fid, spent_usd=res.get("spent_usd"),
                             budget_usd=row["budget_usd"]))
            rc = 1
        elif kind == "running":
            err(messages.say("run.still", id=fid, after=runs.secs(timeout), free=free,
                             running_text=_running_text(row),
                             queued_text=", %d queued" % row["queued"] if row["queued"] else "",
                             spent_usd=row["spent_usd"], budget_usd=row["budget_usd"]))
            rc = 124
        elif kind == "never":
            err(messages.say("run.never", id=fid,
                             log_text="; its log: %s" % run["log"] if run["log"] else ""))
            rc = 1
        elif kind == "deaf":
            err(messages.say("run.deaf", id=fid, after=runs.secs(round(res.get("waited", runs.STOP_SEC))),
                             groups=groups,
                             s="" if groups == 1 else "s"))
            rc = 124
        else:
            err(messages.say("run.orphans", id=fid, free=free, groups=groups, s="" if groups == 1 else "s",
                             budget_usd=row["budget_usd"]))
            rc = 0
    stdout.flush()
    if verb == "stop" and kind in ("ended", "never", "lost", "gone"):
        rc = 0
    return rc


def api(rest, roots, lane, parts, stdin, stdout, err, t=None):
    from apilane import messages
    sub = rest[0] if rest else None
    if sub == "status" and rest[1:] in ([], ["--json"]):
        stdout.write(status(roots, lane, parts, as_json=rest[1:] == ["--json"]) + "\n")
        return 0
    if sub == "probe" and len(rest) == 1:
        claude = parts.find_claude()
        writer = {"writer": True, "check": True} if getattr(lane, "write_repos", ()) else {}   # R7, al21
        rec = parts.probe_run(claude=claude, roots=roots, build_argv=parts.build_argv,
                              build_env=parts.build_env, wrap=parts.wrap, **writer) or {}
        if term is not None:
            g = term.glyphs_for(t.out.mode if t is not None else False)
            ok_mark, bad_mark = g.ok, g.broken
        else:
            ok_mark, bad_mark = "ok", "fail"
        for c in rec.get("checks") or []:
            stdout.write(messages.say("probe.check", mark=ok_mark if c.get("ok") else bad_mark,
                                      name=c.get("name"), detail=c.get("detail") or "") + "\n")
        ok = bool(rec.get("ok"))
        if writer:
            w = rec.get("writer") if isinstance(rec.get("writer"), dict) else {}
            for c in w.get("checks") or []:
                stdout.write(messages.say("probe.check", mark=ok_mark if c.get("ok") else bad_mark,
                                          name="writer " + str(c.get("name")),
                                          detail=c.get("detail") or "") + "\n")
            ok = ok and w.get("ok") is True
        if isinstance(rec.get("check"), dict):     # al21 R11: said, never counted in `ok`
            for c in rec["check"].get("checks") or []:
                stdout.write(messages.say("probe.check", mark=ok_mark if c.get("ok") is True
                                          else bad_mark, name="check " + str(c.get("name")),
                                          detail=c.get("detail") or "") + "\n")
            stdout.write(_check_said(rec, "probe") + "\n")
        stdout.write(messages.say("probe.ok" if ok else "probe.bad", version=rec.get("cli_version")) + "\n")
        return 0 if ok else 1
    if sub == "key" and rest[1:2] == ["set"]:
        extra = rest[2:]
        recipient = None
        if extra:
            if len(extra) != 2 or extra[0] != "--recipient":
                raise Usage()
            recipient = extra[1]
        if not (hasattr(stdin, "isatty") and stdin.isatty()):
            err(messages.say("tty.need", verb="api key set"))
            return 2
        first = getpass.getpass("API key: ")
        second = getpass.getpass("API key, again: ")
        if first != second:
            err(messages.say("key.differ"))
            return 2
        if not first.strip():
            err(messages.say("key.empty"))
            return 2
        parts.key_store(first.strip(), roots=roots, recipient=recipient)
        stdout.write(messages.say("key.set", store=roots.store) + "\n")
        return 0
    if sub == "key" and rest[1:] == ["remove"]:
        gone = parts.key_remove(roots)
        stdout.write(messages.say("key.removed" if gone else "key.absent", store=roots.store) + "\n")
        return 0
    raise Usage()


def _gated(roots):
    path = os.path.join(roots.home, ".claude", "edit-gates")
    try:
        with open(path, encoding="utf-8") as fh:
            lines = [l.strip() for l in fh]
    except (OSError, UnicodeDecodeError):
        return False, path
    shown = "~" + roots.config[len(roots.home.rstrip("/")):]
    return roots.config in lines or shown in lines, path


def _live(roots):
    from apilane import report
    base = os.path.join(roots.state, "live")
    found = []
    try:
        sessions = sorted(os.listdir(base))
    except OSError:
        return found
    for s in sessions:
        for _path, rec in report._records(os.path.join(base, s)):
            if not rec.get("ended"):
                found.append({"fanout": rec.get("fanout"), "pid": rec.get("pid"), "session": s})
    return found


def status(roots, lane, parts, *, as_json=False):
    """`api status`: the steps left, then the lane's places, key, probe, limits, day and runs."""
    from apilane import messages, report
    key = bool(parts.key_present(roots))
    probe = parts.probe_read(roots)
    try:
        day, day_fault = parts.day(roots), None
    except Exception as e:   # noqa: BLE001 -- the log's fault is shown, the rest still prints
        if not isinstance(getattr(e, "code", None), str):
            raise
        day, day_fault = None, messages.say(e.code, **(getattr(e, "fields", None) or {}))
    month_ceiling_usd = getattr(lane, "max_month_usd", None)
    if month_ceiling_usd is not None:
        month_ceiling_usd = float(month_ceiling_usd)
    spent_month_usd = None
    month = None        # al17 B3: the month against its key, said each time here, never marked
    if not day_fault:
        from apilane import ledger, month as _month
        try:
            spent_month_usd = round(float(ledger.month(roots)["sum_usd"]), 6)
        except ledger.LedgerError:
            spent_month_usd = None
        if month_ceiling_usd is not None and spent_month_usd is not None:
            month = _month.standing(spent_month_usd, month_ceiling_usd)
    last_refusal = report.last_refusal(roots)
    gated, gates = _gated(roots)
    running = len(report.rows(roots, alive=parts.alive))
    live = _live(roots)
    from apilane import probe as _probe
    # al24 R4: a record of a pass made in another output format than the lane reads is owed
    old_format = bool(probe and probe.get("ok") and probe.get("format") != _probe.FORMAT)
    probe_ok = bool(probe and probe.get("ok")) and not old_format
    steps = []
    if lane.console_limit_usd is None:
        steps.append(messages.say("step.limit", config=roots.config))
    if not gated:
        steps.append(messages.say("step.gates", config=roots.config, gates=gates))
    if not key:
        steps.append(messages.say("step.key"))
    if not probe_ok:
        steps.append(messages.say("step.probe"))
    elif getattr(lane, "write_repos", ()) and not _writer_ok(probe):
        steps.append(messages.say("step.writer"))
    old = old_forward()
    if old:
        steps.append(messages.say("step.old", path=old))
    if as_json:
        return json.dumps({"schema": "agentik.api.status/1", "enabled": lane.enabled,
                           "config": roots.config, "state": roots.state, "store": roots.store,
                           "key": key, "probe": probe, "console_limit_usd": lane.console_limit_usd,
                           "max_fanout_usd": lane.max_fanout_usd, "max_day_usd": lane.max_day_usd,
                           "day": day, "day_fault": day_fault, "running": running, "live": live,
                           "gated": gated, "steps_left": len(steps), "month": month,
                           "spent_month_usd": spent_month_usd,
                           "month_ceiling_usd": month_ceiling_usd,
                           "last_refusal": last_refusal,
                           "check": probe.get("check") if isinstance(probe, dict) else None})
    out = []
    if steps:
        out += [messages.say("first.run"), "Steps left:"] + steps
    out.append(messages.say("status.head", running=running, s="" if running == 1 else "s"))
    out += ["config:    " + roots.config, "state:     " + roots.state, "key store: " + roots.store,
            "key:       " + ("set" if key else "not set")]
    if probe_ok:
        out.append("probe:     ok at CLI %s" % probe.get("cli_version"))
    elif old_format:
        out.append("probe:     owed again: the record at CLI %s is of the %s format, the lane "
                   "reads %s; owed: agentik agents api probe" % (
                       probe.get("cli_version"), probe.get("format") or "json", _probe.FORMAT))
    elif probe:
        out.append("probe:     failed at CLI %s; owed: agentik agents api probe" % probe.get("cli_version"))
    else:
        out.append("probe:     owed: agentik agents api probe")
    out.append(_check_said(probe, "status"))
    if lane.console_limit_usd is None:
        out.append(messages.say("limit.none"))
    else:
        out.append(messages.say("limit.stated", limit=messages.money(lane.console_limit_usd)))
    out.append("ceilings:  %s a fan-out, %s a day" % (messages.cents(lane.max_fanout_usd),
                                                     messages.cents(lane.max_day_usd)))
    if day_fault:
        out.append(day_fault)
    else:
        out.append("%s of %s today" % (messages.cents((day or {}).get("sum_usd", 0.0)),
                                       messages.cents(lane.max_day_usd)))
        for u in (day or {}).get("unsettled") or []:
            out.append("reserved, no settle: %s %s, pid %s" % (
                u.get("fanout"), messages.cents(u.get("budget_usd")), u.get("pid")))
    if month:
        out.append("month:     %s of %s; its pace today %s%s" % (
            messages.cents(month["spent_usd"]), messages.cents(month["max_month_usd"]),
            messages.cents(month["pace_usd"]), ", over its pace" if month["over_pace"] else ""))
    for f in live:
        out.append("live fan-out: %s, pid %s" % (f["fanout"], f["pid"]))
    if last_refusal:
        out.append("last refusal: %s at %s" % (last_refusal["reason"], last_refusal["at"]))
    if not gated:
        out.append(messages.say("gates.note", config=roots.config, gates=gates))
    return "\n".join(out)


def check_row(rec):
    """The check step's one row in the status and the doctor (al21 R11; design/66 2.7): proved on
    this machine by its backend, owed with the command that pays it, or refused with each failed
    test in plain words."""
    from apilane import messages, probe as _probe
    rec = rec if isinstance(rec, dict) else {}
    if _probe.check_verdict(rec):
        return "proved", messages.say("check.proved", place=_place(),
                                      backend=rec["check"].get("backend"))
    failed = _probe.check_failed(rec)
    if failed is None:
        return "owed", messages.say("check.owed_row")
    return "refused", messages.say("check.refused", failed=failed or ["the pass"])


def _place():
    return "this Mac" if sys.platform == "darwin" else "this machine"


def _check_said(rec, where):
    """The probe's check line, or the status's row."""
    from apilane import messages, probe as _probe
    state, row = check_row(rec)
    if where == "status":
        return "check:     " + row
    if state == "proved":
        return messages.say("probe.check_proved", place=_place(),
                            backend=rec["check"].get("backend"))
    return messages.say("probe.check_unproved", place=_place(),
                        failed=_probe.check_failed(rec) or ["the pass"])


def _writer_verdict(probe):
    """The writer's pass in the probe's record for the CLI it proved, by the lane's own rule
    (`probe.writer_verdict`, of the writing type the pass is of, `implement` or `mend`;
    design/32 C12, al9c X1, al19 M3)."""
    from apilane import probe as _probe
    if not isinstance(probe, dict):
        return None
    return _probe.writer_verdict(probe, probe.get("cli_version"))


def _writer_ok(probe):
    """The probe's record holds a writer's pass the lane would let a writing job run on."""
    return _writer_verdict(probe) is True


def _writer_said(probe, reader_ok):
    """The doctor's word on the writer's pass while `api.write_repos` lists a repo (al9c W6,
    X1): `ok` where the lane counts it passed, `failed at <check>` for a pass of this CLI, type,
    tools and checks that did not, its first failed check but `restricted`, else owed."""
    said = _writer_verdict(probe) if reader_ok else None
    if said is True:
        return "ok"
    if said is not None:
        return "failed at %s" % said
    return "owed: agentik agents api probe" if reader_ok else "owed"


def write_check(roots, lane):
    """The doctor's `api write` rows: each listed repo and its state, then each worktree a
    writing run left uncommitted, from the lane's own records (design/32 A3, F19)."""
    from apilane import messages, runs, write
    words = {"ok": "ok", "missing": "missing", "not-top": "not a repo top"}
    out = []
    for path in lane.write_repos:
        out.append(messages.say("doctor.row", name="api write" if not out else "",
                                value="%s %s" % (path, words[write.repo_state(path)])))
    for found in runs.left(roots, home=roots.home):
        for n, line in enumerate(_write_lost_lines(found)):
            out.append(messages.say("doctor.row", name="", value=line.strip() if n else line))
    return out


def old_forward(path=None):
    """A claude-fanout on PATH that is not this tool's forward (packet al6, R4), or None. Its
    forward is the file beside this lane, or the dispatcher there, which install-cli links it to
    (packet ih1-held-links R2)."""
    import shutil
    found = shutil.which("claude-fanout", path=path)
    if not found:
        return None
    lib = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    mine = {os.path.realpath(os.path.join(lib, n)) for n in ("claude-fanout", "agentik-agents")}
    return None if os.path.realpath(found) in mine else found


def doctor_block(roots, lane, parts):
    """The lane's block in `doctor`, while the file says on. It reads files and PATH only."""
    from apilane import messages

    def row(name, fn):
        try:
            value = fn()
        except ImportError:
            value = "not in this install"
        except Exception as e:   # noqa: BLE001 -- doctor reports, it does not gate
            value = messages.say(e.code, **e.fields) if isinstance(getattr(e, "code", None), str) else "unreadable"
        return messages.say("doctor.row", name=name, value=value)

    def wall():
        name = parts.wall_backend()
        return name or "none proved on %s: the lane cannot turn on here" % platform.system()

    def probe():
        rec = parts.probe_read(roots)
        if rec and rec.get("ok"):
            said = "ok at CLI %s" % rec.get("cli_version")
        else:
            said = "owed: agentik agents api probe"
        if not getattr(lane, "write_repos", ()):
            return said
        return "%s; writer %s" % (said, _writer_said(rec, said.startswith("ok")))

    limit = (messages.say("limit.stated", limit=messages.money(lane.console_limit_usd))
             if lane.console_limit_usd is not None else messages.say("limit.none"))
    return "\n".join([
        messages.say("doctor.head"),
        messages.say("doctor.row", name="switch", value="on, in " + roots.config),
        row("wall", wall),
        row("key", lambda: "set" if parts.key_present(roots) else "not set: agentik agents api key set"),
        row("probe", probe),
    ] + ([row("check", lambda: check_row(parts.probe_read(roots))[1])]
         if getattr(lane, "write_repos", ()) else []) + [
        messages.say("doctor.row", name="limit", value=limit),
    ] + (write_check(roots, lane) if getattr(lane, "write_repos", ()) else []) + (
        [messages.say("doctor.row", name="old name",
                       value=messages.say("doctor.old", path=old_forward()))]
         if old_forward() else []))


def _closed_pipe(run):
    """`run()`'s code, or 141, the shell's code for a closed pipe, where stdout's reader has left
    (packet ux12-agents-verbs R3): stdout then points at the null device, so the exit's flush
    says nothing. A stdout closed at start (`>&-`) is None, left as Python leaves it, so the
    entry's own code stands (review 1's F1). No traceback; SIGPIPE keeps Python's ignore, so a
    socket's closed peer stays an exception."""
    try:
        try:
            return run()
        finally:
            if sys.stdout is not None:      # None where fd 1 was closed at start (`>&-`)
                sys.stdout.flush()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 141


def entry(argv):
    """The dispatcher's way in: `main` under the closed-pipe catch."""
    return _closed_pipe(lambda: main(argv))


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    sys.exit(entry(sys.argv[1:]))
