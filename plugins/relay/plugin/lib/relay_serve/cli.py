"""agentik-relay-serve: `serve <checkout> --profile service --foreground`, `ps [--json]`,
`say <chain> TEXT`, `stop <chain> [--now] [--wait[=SECONDS]]`, `describe config --json [KEY]`, `doctor [--json]`,
`install-cli`.
The Go binary passes the four verbs here unchanged. Standard library only; Python 3.9."""

from __future__ import annotations

import errno
import fcntl
import json
import math
import os
import re
import sys
import time
import uuid
from typing import Callable, Mapping, TypedDict

from agentik_runner import service as sv
from agentik_runner import stream_host as sh
from agentik_term import term

from . import config, sources
from .sources import SourceError, read_json, run_json

PROMPT = ("Read the newest charter under history/sittings and act from its Next act; "
          "with no act there, wait for a message.")
CHAIN = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*\Z")
CHAIN_MOST = 64                # characters of a chain's name
STOP = "stop"
SUPERVISOR_LOCK = "supervisor.lock"
POLL = 0.5                     # the core's poll interval, seconds
# R6: the exit codes. 0 a stop that was asked or a trapped signal; 2 a refused start or usage.
OK, REFUSED = 0, 2
CODES = {"ended": 10, "crash": 11, "stalled": 12, "input_closed": 13, "spawn": 14}
USAGE = ("usage: agentik-relay-serve serve <checkout> --profile service --foreground [--chain NAME] "
         "[--prompt TEXT] | ps [--json] | say <chain> TEXT | stop <chain> [--now] [--wait[=SECONDS]] | "
         "describe config --json [KEY] | doctor [--json] | install-cli [--prefix P] | --version")


class Refused(Exception):
    pass


Env = Mapping[str, str]
Clock = Callable[[], float]


class StatusRow(TypedDict):
    chain: str
    state: str
    session_id: str | None
    pid: int | None
    started: float | None
    unanswered: int | None
    last_event_age: float | None
    cost_usd: float | None
    lines_open: int | None
    backoff_until: float | None


def state_root(env: Env) -> str:
    xdg = env.get("XDG_STATE_HOME") or "~/.local/state"
    if xdg == "~" or xdg.startswith("~/"):
        xdg = os.path.join(env.get("HOME", ""), xdg[2:])
    return os.path.join(xdg, "agentik-relay", "serve")


def home_of(env: Env, chain: str) -> str:
    return os.path.join(state_root(env), chain)


def plain_chain(name: str) -> bool:
    return isinstance(name, str) and len(name) <= CHAIN_MOST and bool(CHAIN.match(name))


def held_by_other(path: str) -> bool:
    """Whether another process holds the lock file's flock; an absent file is held by none."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return True
    finally:
        os.close(fd)
    return False


def alive(pid: object) -> bool:
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


# ---- R13 and the profile ------------------------------------------------------------------

def allow_rules(checkout: str, env: Env) -> None:
    """Refused where any of the three files holds an entry under permissions.allow. The user's
    file is under CLAUDE_CONFIG_DIR where that is set (review 1, N4)."""
    user = env.get("CLAUDE_CONFIG_DIR") or os.path.join(env.get("HOME", ""), ".claude")
    for path in (os.path.join(user, "settings.json"),
                 os.path.join(checkout, ".claude", "settings.json"),
                 os.path.join(checkout, ".claude", "settings.local.json")):
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            raise Refused("%s: not JSON; serve reads its permissions.allow and refuses the start" % path)
        if not isinstance(doc, dict):
            raise Refused("%s: not a settings object; serve refuses the start" % path)
        perms = doc.get("permissions")
        allow = perms.get("allow") if isinstance(perms, dict) else None
        if isinstance(allow, list) and allow:
            raise Refused("%s: %d entr%s under permissions.allow; a service session runs on its "
                          "profile's list alone" % (path, len(allow), "y" if len(allow) == 1 else "ies"))


def profile(checkout: str, env: Env, keys: config.Settings):
    try:
        p = run_json(["agentik", "session", "profile", "service", "--json"], checkout, env, sources.WALL)
    except SourceError as e:
        raise Refused("agentik session profile service --json: %s" % e)
    mode = p.get("permission_mode")
    if mode != "dontAsk":
        raise Refused("the service profile's permission mode is %r; serve runs dontAsk alone" % (mode,))
    tools = {}
    for k in ("allowed_tools", "disallowed_tools"):
        v = p.get(k)
        if v is not None and not (isinstance(v, list) and all(isinstance(t, str) for t in v)):
            raise Refused("the service profile's %s is not a list of texts" % k)
        tools[k] = v
    model = p.get("model") if isinstance(p.get("model"), str) and p.get("model") else keys["model"]
    if not model:
        raise Refused("the service profile names no model, and serve.model is not set in the user's layer")
    effort = p.get("effort") if isinstance(p.get("effort"), str) and p.get("effort") else keys["effort"]
    return model, effort, tools


# ---- the stop callable (R6, R8) -----------------------------------------------------------

class Stopper:
    def __init__(self, home: str, keys: config.Settings, clock: Clock):
        self.home, self.keys, self.clock = home, keys, clock
        self.first: str | None = None                 # this Service's first session
        self.sids: set[str] = set()                 # the sessions this Service started; a stale state is not stuck
        self.tail = sources.RecordTailer(home)

    @property
    def sid(self) -> str | None:
        return self.first

    @sid.setter
    def sid(self, first: str) -> None:
        """A Service's first session: the core's own restarts after it follow from the record."""
        self.first, self.sids = first, {first}
        self.tail = sources.RecordTailer(self.home, at_end=True)

    def _follow(self) -> None:
        """Only a successor to one of our sessions belongs to this supervisor."""
        for o in self.tail.records():
            prev = o.get("predecessor")
            if (o.get("kind") == "start" and isinstance(prev, str) and prev in self.sids
                    and isinstance(o.get("session_id"), str)):
                self.sids.add(o["session_id"])

    def __call__(self) -> str | None:
        self._follow()
        st = read_json(os.path.join(self.home, sv.STATE)) or {}
        req = read_json(os.path.join(self.home, STOP))
        now = self.clock()
        if isinstance(req, dict):
            at = req.get("at")
            if not isinstance(at, (int, float)):
                at = now
            if (req.get("now") is True or now - at >= self.keys["stop_wait"]
                    or (st.get("state") == "idle" and st.get("unanswered") == 0)):
                return "asked"
        unanswered = st.get("unanswered")
        since = st.get("last_event") if isinstance(st.get("last_event"), (int, float)) else st.get("started")
        sid = st.get("session_id")
        if (isinstance(sid, str) and sid in self.sids and st.get("state") != "stopped"
                and isinstance(unanswered, int) and unanswered > 0 and isinstance(since, (int, float))
                and now - since >= self.keys["stuck"]):
            return "stuck"
        return None


# ---- serve (R2, R3, R6) -------------------------------------------------------------------

def serve(args: list[str], env: Env, program: str, effects: sv.ServiceEffects | None, clock: Clock) -> int:
    if "--foreground" not in args:
        term.Term(env=env).refusal_card(
            label="serve",
            state="the keep-alive form is not in this version",
            fix="agentik relay serve <checkout> --profile service --foreground",
            next_command=True,
        )
        return REFUSED
    checkout, chain, prompt, prof, rest = None, None, PROMPT, None, list(args)
    while rest:
        a = rest.pop(0)
        if a in ("--chain", "--prompt", "--profile") and rest:
            v = rest.pop(0)
            chain, prompt, prof = (v, prompt, prof) if a == "--chain" else (chain, v, prof) if a == "--prompt" \
                else (chain, prompt, v)
        elif a == "--foreground":
            pass
        elif checkout is None and not a.startswith("-"):
            checkout = a
        else:
            print(USAGE, file=sys.stderr)
            return REFUSED
    if checkout is None or prof != "service":
        print(USAGE, file=sys.stderr)
        return REFUSED
    checkout = os.path.realpath(checkout)
    chain = chain or os.path.basename(checkout)
    if not plain_chain(chain):
        print("serve: chain %r is not a plain name (lowercase letters, digits, dashes; at most %d); pass "
              "--chain NAME" % (chain[:CHAIN_MOST + 1], CHAIN_MOST), file=sys.stderr)
        return REFUSED
    try:
        ignored: list[tuple[str, str]] = []
        keys, where = config.load(checkout, env.get("HOME", ""), ignored)
        if not keys["enabled"]:
            raise Refused("this checkout is not served: set `serve: on` in the relay section of %s"
                          % config.layers(checkout, env.get("HOME", ""))[1][1])
        config.floors(keys, where)
        if ignored:
            print("serve: %s ignored: a checkout's file never sets them; they are read from the user's layer "
                  "alone (%s)" % (", ".join("serve.%s in %s" % kp for kp in ignored),
                                  config.layers(checkout, env.get("HOME", ""))[0][1]), file=sys.stderr)
        home = home_of(env, chain)
        if held_by_other(os.path.join(home, SUPERVISOR_LOCK)):
            raise Refused("%s: its lock is held by another process" % home)
        return _serve_locked(checkout, chain, prompt, keys, home, env, program, effects, clock)
    except (Refused, config.ConfigError, sv.ServiceError, sh.StreamHostError) as e:
        print("serve: refused: %s" % e, file=sys.stderr)
        return REFUSED


def _serve_locked(checkout: str, chain: str, prompt: str, keys: config.Settings, home: str, env: Env,
                  program: str, effects: sv.ServiceEffects | None, clock: Clock) -> int:
    try:                                              # F6 of review 1: an OSError here is a refusal
        sources.private_dir(os.path.dirname(os.path.dirname(home)))
        sources.private_dir(os.path.dirname(home))
        sources.private_dir(home)
        fd = os.open(os.path.join(home, SUPERVISOR_LOCK), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    except OSError as e:
        raise Refused(str(e))
    try:
        try:
            os.fchmod(fd, 0o600)
        except OSError as e:
            raise Refused(str(e))
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Refused("%s: its lock is held by another process" % home)
        try:
            os.unlink(os.path.join(home, STOP))       # a request an earlier supervisor left
        except OSError as e:
            if e.errno != errno.ENOENT:
                raise Refused(str(e))
        try:
            sources.private_dir(os.path.join(home, sources.SAY))
        except OSError as e:
            raise Refused(str(e))
        work = sources.Sources(home, checkout, chain, keys, env=env, clock=clock)
        stop = Stopper(home, keys, clock)
        while True:
            allow_rules(checkout, env)
            model, effort, tools = profile(checkout, env, keys)
            host = sh.ServiceConfig(session_id=str(uuid.uuid4()), model=model, permission_mode="dontAsk",
                                    allowed_tools=tools["allowed_tools"], disallowed_tools=tools["disallowed_tools"],
                                    effort=effort, chain=chain, profile="service")
            settings = sv.ServiceSettings(host=host, cwd=checkout, home=home, prompt=prompt, program=program, poll=POLL,
                                          settle=keys["settle"], floor=keys["floor"], cap=keys["cap"],
                                          hold_max=keys["hold_max"], grace=keys["grace"], init_wait=keys["init_wait"])
            stop.sid = host.session_id
            out = sv.Service(settings, work, stop=stop, effects=effects, trap=True).run()
            work.save()
            if out.reason == "stuck":
                continue                              # the core's floor and cap hold the next start
            if out.reason == "asked":
                try:
                    os.unlink(os.path.join(home, STOP))
                except OSError:
                    pass
                return OK
            if out.reason in CODES:
                print("serve: the loop returned %s" % out.reason, file=sys.stderr)
                return CODES[out.reason]
            return OK                                 # a trapped signal
    finally:
        os.close(fd)


# ---- ps (R7) ------------------------------------------------------------------------------

def rows(env: Env, clock: Clock) -> list[StatusRow]:
    root = state_root(env)
    try:
        chains = sorted(os.listdir(root))
    except OSError:
        return []
    out: list[StatusRow] = []
    for chain in chains:
        home = os.path.join(root, chain)
        if not os.path.isdir(home) or os.path.islink(home):
            continue
        st = read_json(os.path.join(home, sv.STATE)) or {}
        sup = read_json(os.path.join(home, sources.STATUS)) or {}
        state = st.get("state") or "none"
        pid = st.get("pid")
        if state != "stopped" and ((pid is not None and not alive(pid))
                                   or ("pid" in sup and not alive(sup.get("pid")))):
            state = "gone"
        elif state == "held":
            state = "held (%s)" % st.get("reason")
        last = st.get("last_event")
        b = sup.get("backoff_until")
        out.append({"chain": chain, "state": state, "session_id": st.get("session_id"), "pid": pid,
                    "started": st.get("started"),
                    "unanswered": st.get("unanswered"),
                    "last_event_age": round(clock() - last, 1) if isinstance(last, (int, float)) else None,
                    "cost_usd": st.get("cost_usd"), "lines_open": sup.get("lines_open"),
                    "backoff_until": b if isinstance(b, (int, float)) and b > clock() else None})
    return out


def ps(args: list[str], env: Env, clock: Clock) -> int:
    if args not in ([], ["--json"]):
        print(USAGE, file=sys.stderr)
        return REFUSED
    rs = rows(env, clock)
    if args:
        print(json.dumps({"schema": "agentik.relay.serve.ps/1", "chains": rs}))
        return OK
    if not rs:
        print("ps: no chain has a home under %s" % state_root(env))
    for r in rs:
        print("%s  %s  session %s  pid %s  started %s  unanswered %s  last event %ss ago  cost $%s  "
              "lines %s%s" % (r["chain"], r["state"], r["session_id"], r["pid"], r["started"], r["unanswered"],
                              r["last_event_age"], r["cost_usd"], r["lines_open"],
                              "  back-off until %s" % r["backoff_until"] if r["backoff_until"] else ""))
    return OK


# ---- say and stop (R8) --------------------------------------------------------------------

def _home_or_refuse(env: Env, chain: str, verb: str) -> str | None:
    if not plain_chain(chain):
        print("%s: %r is not a chain's name" % (verb, chain), file=sys.stderr)
        return None
    home = home_of(env, chain)
    if not os.path.isdir(home) or os.path.islink(home):
        print("%s: chain %s has no home under %s" % (verb, chain, state_root(env)), file=sys.stderr)
        return None
    return home


def say(args: list[str], env: Env, clock: Clock) -> int:
    if len(args) != 2:
        print(USAGE, file=sys.stderr)
        return REFUSED
    chain, text = args
    if not text.strip():
        print("say: the text is empty", file=sys.stderr)
        return REFUSED
    if "\x00" in text:
        print("say: the text holds a NUL", file=sys.stderr)
        return REFUSED
    try:
        data = text.encode("utf-8")
    except UnicodeEncodeError:
        print("say: text must be valid UTF-8", file=sys.stderr)
        return REFUSED
    size = len(sources.owner_text("").encode("utf-8")) + len(data)
    if size > sh.MESSAGE_LIMIT:
        print("say: %d bytes with its first line, over the bound of %d" % (size, sh.MESSAGE_LIMIT), file=sys.stderr)
        return REFUSED
    home = _home_or_refuse(env, chain, "say")
    if home is None:
        return REFUSED
    folder = os.path.join(home, sources.SAY)
    sources.private_dir(folder)
    name = "%020d-%d.txt" % (int(clock() * 1e9), os.getpid())
    sources.write_private(os.path.join(folder, name), data)
    print(name)
    if not held_by_other(os.path.join(home, SUPERVISOR_LOCK)):
        print("say: no supervisor holds %s's lock; the text waits for the next start" % chain)
    return OK


def stop(args: list[str], env: Env, clock: Clock, sleep: Callable[[float], None]) -> int:
    waits = [a for a in args if a == "--wait" or a.startswith("--wait=")]
    rest = [a for a in args if a != "--now" and a not in waits]
    if len(rest) != 1 or len(waits) > 1 or args.count("--now") > 1:
        print(USAGE, file=sys.stderr)
        return REFUSED
    deadline = None
    if waits and waits[0] != "--wait":
        try:
            limit = float(waits[0].split("=", 1)[1])
            if not math.isfinite(limit) or limit <= 0:
                raise ValueError
        except ValueError:
            print("stop: --wait needs a positive number of seconds", file=sys.stderr)
            return REFUSED
        deadline = time.monotonic() + limit
    home = _home_or_refuse(env, rest[0], "stop")
    if home is None:
        return REFUSED
    req = {"at": clock(), "now": "--now" in args}
    sources.write_private(os.path.join(home, STOP), (json.dumps(req) + "\n").encode())
    print("stop: asked %s to stop%s" % (rest[0], " now" if req["now"] else ""))
    if not waits:
        return OK
    while True:
        st = read_json(os.path.join(home, sv.STATE)) or {}
        if st.get("state") == "stopped" or not held_by_other(os.path.join(home, SUPERVISOR_LOCK)):
            print("stop: %s stopped" % rest[0])
            return OK
        remaining = 0.5 if deadline is None else deadline - time.monotonic()
        if remaining <= 0:
            print("stop: timed out waiting for %s, request sent" % rest[0], file=sys.stderr)
            return 1
        sleep(min(remaining, 0.5))


# ---- the entry --------------------------------------------------------------------------

def main(argv=None, env=None, program="claude", effects=None, clock=None, sleep=time.sleep):
    argv = sys.argv[1:] if argv is None else list(argv)
    env = dict(os.environ if env is None else env)
    clock = clock or time.time
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(USAGE)
        return OK if argv else REFUSED
    verb, args = argv[0], argv[1:]
    if verb == "--version":
        import agentik_install
        print("agentik-relay-serve %s" % agentik_install.version())
        return OK
    if verb == "serve":
        return serve(args, env, program, effects, clock)
    if verb == "ps":
        return ps(args, env, clock)
    if verb in ("say", "stop"):
        try:
            return say(args, env, clock) if verb == "say" else stop(args, env, clock, sleep)
        except OSError as e:
            print("%s: could not write request: %s" % (verb, e), file=sys.stderr)
            return REFUSED
    if verb == "describe" and args[:2] == ["config", "--json"] and len(args) in (2, 3):
        try:
            print(json.dumps(config.describe(os.getcwd(), env.get("HOME", ""), args[2] if len(args) == 3 else None)))
        except config.ConfigError as e:
            print(json.dumps({"schema": "agentik.config/1", "ok": False, "tool": "relay-serve",
                              "error": {"code": "bad_file", "message": " ".join(str(e).split()), "remedy": None}}))
            return REFUSED
        return OK
    if verb == "doctor":
        from . import doctor
        return doctor.run(args, env, USAGE)
    if verb == "install-cli":
        import agentik_install
        prefix = args[1] if args[:1] == ["--prefix"] and len(args) == 2 else None
        if args and prefix is None:
            print(USAGE, file=sys.stderr)
            return REFUSED
        return agentik_install.install_cli(prefix)
    print(USAGE, file=sys.stderr)
    return REFUSED
