"""`agentik session run --host codex`: a Codex sitting that restarts from its charter
(row s2-codex-respawn, rulings R1 to R5).

The launcher is the person's foreground job. Each start runs `codex <the person's codex
arguments> -- <the start prompt>`, the same at every start, with the launcher's environment
less the agent marks (`launch.scrub`, every `CODEX_` name but `CODEX_HOME`, the depth and the
chains' own names) plus `AGENTIK_CODEX_CHAIN`. Codex's screen owns the terminal while it
runs: the child takes the terminal's foreground in a process group of its own, and the
launcher takes it back, and the terminal's modes, only after the child is gone.

The launcher changes nothing of Codex (R1): it reads the record the start made
(`codex_record`), found by its start time and folder and by the tag that ends its start
prompt, for the turn's end and the band. It
restarts only with this generation's committed charter whose Next act opens RESPAWN,
and the turn has ended and stood `settle` seconds, past `floor` and under `cap` and the stop
files (R2); it ends only the Codex it started, its own group, an interrupt first, then TERM,
KILL last (R3). Anything else that ends Codex ends the chain with the reason.

It reuses the Claude Code chain's rules by import (the guards, the RESPAWN rule, the ledger,
the stop line's words) and keeps its lock, `start.json`, `launcher.json` and STOP under a
home of its own, `<state>/respawn-codex/<name>/`, so the two kinds of chain never take each
other's lock or files. The global stop file `<state>/respawn/STOP` stops both.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

from . import (charter, chain, codex_process, codex_record, hooks, ledger, resolver, rules,
               store)
from agentik_runner import launch
from agentik_runner.process import ProcessEffects, _status

from .codex_countdown import Notice
from .resume import HOME, _git, _note, _proof, home

CHAIN_VAR = rules.CODEX_CHAIN
NO_GUARD = "no verified guard on the first turn"
LEDGER_PREFIX = "codex:"   # R8: a Codex chain's ledger lines; a Claude chain's name never holds ":"
MANY = ("more than one Codex record of this folder begun at or after this start holds this "
        "chain's tag; the launcher cannot tell which is its own")
KEEP = ("CODEX_HOME",)              # the one CODEX_ name that is the person's, not a mark
RECORD_WAIT = 60                    # seconds a start's record may take to appear
PROMPT_MAX = 16384
# R3: METER's bound. A new rule replaces an old one in METER or goes in the session rules,
# never on the end of this text.
METER_MAX = 700
METER = ("On an inbox change, check prior replies and handle new requests promptly. "
         "Your charter gives the goal, the limits and the next act: follow it. A limit or a wait in "
         "it covers only the item it names. When the next act cannot move, take the next item of "
         "the build order that can. End the turn only when none can, and name what each one waits "
         "for. The owner authorizes messages between their sessions, and work they ask for within "
         "those limits. Run `agentik session rules` at the start for how sessions work here, and "
         "`agentik session status --host codex` after each item, in a call of its own; do what its "
         "CHECKPOINT or EXIT line says.")
# Fix brief 7, item 4: launch.json's random value of a chain started with --wake-work, of which
# codex_work makes the first value of a charter's `chain` row. Never printed, logged or passed on.
CHAIN_KEY, KEY_FORM = "chain_key", re.compile(r"[0-9a-f]{64}\Z")
# Fix brief 5, item 2, and fix brief 7, item 3: the sentences a launch with --wake-work puts
# first in the work text of each generation, so the session opens the charter that codex_work
# reads and marks ready work as it reads it. In the length limit.
READY_WORK = ('Run `agentik session charter open --continue "<goal>"` first, since only that '
              "charter's Next act can wake this session. "
              "Open the charter's Next act with `READY:`, after any `RESPAWN:`, only where the work "
              "can go on with no answer, no result and no one to wait for; else with `WAITING`, as "
              "`agentik session rules` has it. ")


def marks(env) -> list:
    """The agent marks `env` holds: a sign the launcher runs inside an agent's session."""
    out = [k for k in launch.SCRUB if env.get(k)]
    out += sorted(k for k in env if k.startswith("CODEX_") and k not in KEEP and env.get(k))
    for k in (hooks.CHAIN_VAR, CHAIN_VAR):
        if env.get(k):
            out.append(k)
    d = launch.depth(env)
    if d is None or d >= 1:
        out.append(launch.DEPTH_VAR)
    return out


def refusal(args, env, where=True) -> str | None:
    """The first refusal `args` (codex's arguments) and `env` meet, in one line."""
    if args and not str(args[0]).startswith("-"):
        return (f"{str(args[0])[:40]!r} reads as a Codex subcommand or prompt; give options "
                "alone after --, since the start prompt is the launcher's")
    if not where:
        return None
    m = marks(env)
    if m:
        return (f"inside an agent's session ({', '.join(m[:3])} set); run it from a plain "
                "terminal")
    if shutil.which("codex", path=env.get("PATH")) is None:
        return "no `codex` on PATH; install Codex or add it to PATH"
    return None


AUTO_REVIEW = ("--sandbox", "workspace-write", "--ask-for-approval", "on-request",
               "-c", "approvals_reviewer=auto_review")   # Codex's Auto-review mode (B6)
MODE_KEYS = ("approvals_reviewer", "sandbox_mode", "approval_policy")
_VALUED = {"-s": "--sandbox", "-a": "--ask-for-approval"}


def mode_option(args) -> str | None:
    """The first of the person's Codex options that sets the sandbox, the approval policy
    or the reviewer, as given; None where none does, and the launcher adds AUTO_REVIEW."""
    args = [str(a) for a in args]
    for i, a in enumerate(args):
        if a in ("--dangerously-bypass-approvals-and-sandbox", "--yolo", "--full-auto"):
            return a
        for short, long in _VALUED.items():
            if a in (short, long) or a.startswith(long + "=") or (
                    a.startswith(short) and len(a) > 2):
                return a.split("=")[0] if a.startswith("--") else a[:2]
        value = None
        if a in ("-c", "--config"):
            value = args[i + 1] if i + 1 < len(args) else ""
        elif a.startswith("--config="):
            value = a[len("--config="):]
        elif a.startswith("-c") and len(a) > 2:
            value = a[2:]
        if value is not None and value.partition("=")[0].strip() in MODE_KEYS:
            return f"{'--config' if a.startswith('--config') else '-c'} {value.strip()}"
    return None


def codex_args(args) -> list:
    """The options each start passes Codex: AUTO_REVIEW first unless the person's own set
    one of its three, then the person's options."""
    return ([] if mode_option(args) else list(AUTO_REVIEW)) + [str(a) for a in args]


def default_name(cwd, env) -> str:
    return chain.default_name(cwd, env)[:58] + "-codex"


def stop_file(state, name: str, since: float, *, strict=False) -> bool:
    """The global stop file, or the chain's own, written at or after `since`. With `strict`, a
    stop state that cannot be read raises OSError: only an absent file reads as no stop."""
    for p in (Path(state) / "respawn" / "STOP", Path(state) / HOME / name / "STOP"):
        try:
            info = os.stat(p, follow_symlinks=False) if strict else os.stat(p)
            if strict and not stat.S_ISREG(info.st_mode):
                raise OSError(f"{p} is not a regular file")
            if info.st_mtime >= since:
                return True
        except FileNotFoundError:
            pass
        except OSError:
            if strict:
                raise
    return False


def prompt(start: str) -> str:
    """The start prompt Codex gets first: the profile's `run.prompt`, then the meter's rule."""
    return f"{start.strip()} {METER}"


def child_env(env, name: str, gen: int = 1) -> dict:
    out = {k: v for k, v in launch.scrub(env).items()
           if not (k.startswith("CODEX_") and k not in KEEP)}
    for k in (launch.DEPTH_VAR, "RELAY_ROW", hooks.CHAIN_VAR, "CLAUDE_PROJECT_DIR"):
        out.pop(k, None)
    out.pop("AGENTIK_HANDOFF", None)
    out.update(AGENTIK_HOST="codex", AGENTIK_CHAIN=name, AGENTIK_CHAIN_GEN=str(gen))
    out[CHAIN_VAR] = name
    return out


def tag(name: str) -> str:
    """The chain's tag, last in its start prompt: the launcher takes as its child's only the
    record whose first prompt holds it (review 2, F2). Random per launch."""
    return f"[agentik chain {name} {secrets.token_hex(8)}]"


def command(program: str, args, start_prompt: str) -> list:
    return [program, *[str(a) for a in args], "--", start_prompt]


def _launch(folder, gen, cwd):
    data = chain._json(folder / "launch.json") or {}
    if (type(data.get("gen")) is not int or gen <= 0 or data["gen"] != gen
            or data.get("cwd") != os.path.realpath(cwd)):
        raise ValueError("wrong Codex launch generation or working tree")
    return data


def handoff_path(folder, gen):
    return folder / f"handoff-gen-{gen}.json"


TRANSITION = "transition.lock"
IDLE = "idle-turn.json"            # design/71 section 4: the marker of an idle turn
PROMPT_TURN = "prompt-turn.json"     # the thread and turn the prompt hook last ran for
# What became of one `codex queue` (design/71 section 5), its wait, and the ID it prints.
QUEUED, NOT_QUEUED, UNKNOWN = "queued", "not queued", "unknown"
QUEUE_WAIT = 30
_QUEUED_AS = re.compile(rb"Queued message ([A-Za-z0-9_-]{1,128}) ")


@contextlib.contextmanager
def transition(folder, wait: float = 0.0, unusable=None):
    """The chain's transition lock, taken by a wake's offer and acceptance, a checkpoint's
    handoff write and the supervisor's interrupt decision, each only for a launch that opted in
    (design/71 sections 4 and 7). Raises ValueError where another holder keeps it past `wait`
    seconds; never waits longer. A lock file that is a link, a folder or any other entry but a
    regular file raises OSError, unless `unusable` is given: it is then called with that error
    and the block runs without the lock."""
    path = Path(folder) / TRANSITION
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    except OSError as e:
        if unusable is None or not _not_a_file(path):
            raise
        unusable(e)
        fd = None
    else:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            fd, e = None, OSError(f"{path.name} is not a regular file")
            if unusable is None:
                raise e
            unusable(e)
    if fd is None:
        yield
        return
    try:
        until = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= until:
                    raise ValueError("the chain's transition lock is held") from None
                time.sleep(0.02)
        yield
    finally:
        os.close(fd)


def _not_a_file(path) -> bool:
    try:
        return not stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def verified(folder, gen, cwd):
    launch = _launch(folder, gen, cwd)
    data = chain._json(handoff_path(folder, gen))
    if data is None:
        return None
    if type(data.get("gen")) is not int or data["gen"] != gen:
        raise ValueError("stale handoff generation")
    from . import resume
    resume.validate(data.get("pending_gate_jobs"))
    baseline = None
    if "base" in launch and ("launch_base" not in data or launch["base"] != data["launch_base"]):
        raise ValueError("wrong handoff launch base")
    if launch.get("incoming") or "predecessor_sha" in data:
        if "base" in launch and launch["base"] != data.get("predecessor_sha"):
            raise ValueError("wrong predecessor commit")
        baseline, _ = resume.predecessor(folder, gen, launch["charter_dir"], data.get("predecessor_sha"))
    blob, _ = _proof(cwd, launch, data.get("charter_path"), data.get("commit_sha"), baseline)
    if data.get("blob_sha") != blob:
        raise ValueError("wrong charter blob")
    return data


def checkpoint(env, cwd, paths, rel, commit, requested=()):
    name = env.get("AGENTIK_CHAIN") or env.get(CHAIN_VAR)
    folder = home(resolver.state_dir(env), name)
    gen = int(env.get("AGENTIK_CHAIN_GEN") or "0")
    if not folder or rel not in paths or env.get("CLAUDE_SESSION_HELPER") == "1":
        raise ValueError("name this chain's charter explicitly in --commit and --charter")
    target = handoff_path(folder, gen)
    launch = _launch(folder, gen, cwd)
    raw = _note(cwd, launch, rel)
    if _git(cwd, "rev-parse", "--show-prefix"):
        raise ValueError("run Codex checkpoint at the repository root")
    if target.exists():
        raise ValueError("this generation already has a handoff")
    from agentik_core import continuity
    from . import gate, resume
    root = resolver.state_dir(env)
    carried = []
    predecessor = None
    incoming = env.get("AGENTIK_HANDOFF")
    if "incoming" in launch and launch["incoming"] is not bool(incoming):
        raise ValueError("missing or unexpected predecessor handoff")
    if launch.get("incoming", gen > 1) or incoming:
        previous = handoff_path(folder, gen - 1)
        if not incoming or gen < 2 or Path(incoming) != previous:
            raise ValueError("missing or wrong predecessor handoff")
        predecessor, inherited = resume.predecessor(folder, gen, launch["charter_dir"], launch.get("base"))
        carried = [j for j in inherited if not resume.settled(root, j)]
    try:
        jobs = resume.capture(root, env, requested, carried)
    except gate.GateError as e:
        raise ValueError(str(e)) from e
    continuity.verify(Path(cwd) / rel, raw, base=launch.get("base"),
                      unborn="base" in launch and launch["base"] is None,
                      predecessor=predecessor, require_change=True)
    # design/71 section 7: a launch that opted in to wakes commits and writes its handoff under
    # the lock its wakes are accepted or refused under; one it cannot have leaves no commit.
    wake = launch.get("wake") is True
    with transition(folder, wait=5.0) if wake else contextlib.nullcontext():
        sha = commit()
        blob, committed = _proof(cwd, launch, rel, sha, predecessor)
        if raw != committed:
            raise ValueError("charter changed during checkpoint. Reconcile and retry")
        _launch(folder, gen, cwd)
        doc = {"gen": gen, "charter_path": rel, "commit_sha": sha, "blob_sha": blob,
               "pending_gate_jobs": jobs}
        if "base" in launch:
            doc["launch_base"] = launch["base"]
        if predecessor:
            doc["predecessor_sha"] = predecessor[0]
        if wake and os.path.lexists(target):
            raise ValueError("this generation already has a handoff")
        store.write_private(target, json.dumps(doc) + "\n")
    print(f"checkpoint recorded at {sha} in {target}")


def _restore_foreground() -> None:
    """Take the terminal's foreground back for the launcher's group, where there is one."""
    try:
        if not os.isatty(0):
            return
        old = signal.signal(signal.SIGTTOU, signal.SIG_IGN)
        try:
            os.tcsetpgrp(0, os.getpgrp())
        finally:
            signal.signal(signal.SIGTTOU, old)
    except (OSError, ValueError):
        pass


def _own_group() -> None:                       # runs in the child, before exec
    os.setpgid(0, 0)
    try:
        if os.isatty(0):
            signal.signal(signal.SIGTTOU, signal.SIG_IGN)
            os.tcsetpgrp(0, os.getpgrp())
            signal.signal(signal.SIGTTOU, signal.SIG_DFL)
    except OSError:
        pass


_STOPPED = object()


class Effects(ProcessEffects):
    """The Codex launcher's seam: the child in a group of its own, signalled as a group."""

    log = None

    def say(self, line):
        if self.log is None:
            return super().say(line)
        try:
            flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
            with os.fdopen(os.open(self.log, flags, 0o600), "a") as stream:
                print(line, file=stream)
        except OSError:
            pass  # Never print over a child's TUI.

    def spawn(self, argv, env):
        return subprocess.Popen(list(argv), env=env, preexec_fn=_own_group)

    def wait(self, proc, timeout):
        # Popen.wait consumes exit statuses only. On a tty, own both kinds of
        # status here so an exit racing a stop is never lost to a second waiter.
        if not os.isatty(0):
            return super().wait(proc, timeout)
        until = time.monotonic() + timeout
        while proc.returncode is None:
            pid, status = os.waitpid(proc.pid, os.WNOHANG | os.WUNTRACED)
            if pid:
                if os.WIFSTOPPED(status):
                    return _STOPPED
                proc.returncode = os.waitstatus_to_exitcode(status)
                break
            remaining = until - time.monotonic()
            if remaining <= 0:
                return None
            time.sleep(min(remaining, 0.05))
        return proc.returncode

    def suspend(self, proc, attrs, stopping):
        """Expose the stopped job to the shell and wait for foreground ownership."""
        child_attrs = self.tty_save()
        self.tty_restore(attrs)
        # A non-job-control shell may share our group. Never suspend the shell.
        while not stopping():
            os.kill(os.getpid(), signal.SIGSTOP)
            if os.tcgetpgrp(0) == os.getpgrp():
                super().tty_restore(child_attrs)
                os.tcsetpgrp(0, proc.pid)
                break
            # A background continue is not an invitation to take the tty.
        self.send(proc, signal.SIGCONT)

    def send(self, proc, sig: int) -> bool:
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            return False
        return True

    def queue(self, thread: str, text: str) -> tuple:
        """design/71 section 5: put one prompt on the client's own thread, never a resume. Gives
        (QUEUED, the ID Codex printed or None), (NOT_QUEUED, None) where `codex` could not be
        started, and (UNKNOWN, None) for all else: what it stored before it failed may arrive."""
        try:
            proc = subprocess.Popen(["codex", "queue", "--thread", thread, "--message", text],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL)
        except OSError:
            return NOT_QUEUED, None
        try:
            out, _ = proc.communicate(timeout=QUEUE_WAIT)
        except (OSError, ValueError, subprocess.SubprocessError):
            proc.kill()
            proc.wait()
            return UNKNOWN, None
        finally:
            proc.stdout.close()
        if proc.returncode != 0:
            return UNKNOWN, None
        found = _QUEUED_AS.match(out)
        return QUEUED, found and found[1].decode()

    def input_idle(self) -> float:
        """Seconds since the last keystroke at this terminal, as `w` reads it; infinity with no
        terminal; OSError where there is one and it cannot be asked."""
        try:
            fd = sys.stdin.fileno()
        except (OSError, ValueError, AttributeError):
            return float("inf")
        if not os.isatty(fd):
            return float("inf")
        return max(0.0, time.time() - os.stat(os.ttyname(fd)).st_atime)

    def tty_restore(self, attrs) -> None:
        _restore_foreground()
        super().tty_restore(attrs)

    def append(self, state, entry: dict):
        return ledger.append_chain(state, entry)

    def restarts(self, state, name: str, now: float) -> int:
        return ledger.restarts_in(state, name, now)


class Chain:
    """One Codex chain. `guards` is a mapping or a callable that resolves one (cap, floor,
    settle); `poll`, `grace` (the interrupt's), `kill_grace` (TERM's) and `record_wait` are
    seconds; `charter_dir` is the profile's charter folder, under the working folder."""

    def __init__(self, name, args, start_prompt, state, effects, guards, *, cwd=None,
                 poll=2, grace=10, kill_grace=10, record_wait=RECORD_WAIT,
                 charter_dir=charter.DEFAULT_DIR, argv=None, flags=None, unattended=False,
                 style=None, offer_style=False, wake_work=False, by_hand=False):
        self.style, self.offer_style = style, offer_style
        self.unattended = unattended
        self.wake_work = wake_work   # design/71 section 5, stages 2 and 3: every start opts in
        self.by_hand = by_hand       # fix brief 5, item 5: a new foreground `run`, as cli tells it
        self.name, self.args, self.prompt = name, list(args), start_prompt
        self.key = LEDGER_PREFIX + name      # R8: the ledger's chain field, the host's own
        self.state, self.fx, self._guards = Path(state), effects, guards
        self.cwd = str(cwd or os.getcwd())
        self.poll, self.grace, self.kill_grace = poll, grace, kill_grace
        self.record_wait, self.charter_dir = record_wait, charter_dir
        self.argv = list(argv) if argv else ["agentik", "session", "run", "--host", "codex",
                                             "--chain", name, "--", *self.args]
        self.flags = dict(flags or {})
        self.home = self.state / HOME / name
        self.g = dict(chain.DEFAULTS)
        self.got: list = []
        self.restarts = 0
        self.child_exited = False  # ordinary exit, including nonzero, after the last start
        self.budget = chain.RestartBudget(self.fx, self.state, self.key)
        self.started = 0.0
        self.model = None
        self.limits = None
        self._said: set = set()
        self._kept_said: set = set()    # row 287 R3: the resolve errors said, for the chain's life
        self._taken: set = set()     # the records this chain's starts made
        self.tag = tag(name)
        self.notice = Notice(self.state, name, self.cwd)
        self._issued = None          # design/71: the launch identity of an opted-in launch

    # ---- the start ------------------------------------------------------------------------

    def _options(self, env):
        if not self.unattended:
            return codex_args(self.args)
        from . import codex_ready
        return codex_ready.options(self.args, codex_ready.doctor(env, self.cwd))

    def run(self) -> int:
        from agentik_core import checkout_writer
        try:
            with checkout_writer.hold(self.cwd):
                return self._supervise()
        except checkout_writer.Unavailable as exc:
            return self._cannot(str(exc))

    def _supervise(self) -> int:
        try:
            self.options = self._options(self.fx.environ())
        except ValueError as e:
            return self._cannot(str(e))
        try:
            self.home.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd = os.open(self.home / "lock", os.O_RDWR | os.O_CREAT, 0o600)
        except OSError as e:
            return self._cannot(f"the chain's lock cannot be opened: {e}")
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return self._cannot(f"the chain {self.name} already runs "
                                    f"(its lock {self.home / 'lock'} is held)")
            try:
                self.g = self.guards()
            except resolver.ResolveError as e:
                return self._cannot(str(e))
            old = self._trap()
            try:
                return self._chain()
            finally:
                self._untrap(old)
        finally:
            os.close(fd)

    def guards(self) -> dict:
        g = self._guards() if callable(self._guards) else self._guards
        return {**chain.DEFAULTS, **{k: v for k, v in (g or {}).items()
                                     if k in chain.DEFAULTS or k == "manual_default"}}

    def _cannot(self, why: str) -> int:
        self.fx.say(f"error: agentik-session run: {why}")
        return 2

    def _save(self, name: str, doc: dict) -> None:
        try:
            store.write_private(self.home / name, json.dumps(doc) + "\n")
        except (OSError, TypeError, ValueError) as e:
            self.fx.say(f"{self.name}: {name} was not written ({e})")

    def _band(self) -> str:
        """The band the next start shows: this chain's last record first, else the newest
        record under the Codex home, for the account's use."""
        root = codex_record.sessions(self.env)
        if self.limits is None:
            p = codex_record.newest(root)
            self.limits = codex_record.last_limits(p) if p else None
        model = self.model or codex_record.configured_model(self.env)
        from . import headroom
        return headroom.with_warning(codex_record.band(self.cwd, model, self.limits), self.env)

    def _chain(self) -> int:
        self.env = env = self.fx.environ()
        program = shutil.which("codex", path=env.get("PATH")) or "codex"
        previous = chain._json(self.home / "launch.json")
        gen = 0 if previous is None else previous.get("gen")
        if type(gen) is not int or gen < 0:
            return self._cannot("invalid launch.json generation")
        if self.wake_work:
            # Fix brief 7, item 4: the chain's random value, carried on from its last launch.
            key = previous.get(CHAIN_KEY) if previous else None
            self.secret = key if type(key) is str and KEY_FORM.match(key) else secrets.token_hex(32)
        incoming = None
        if self.style:
            from . import style_args, styles
            if self.unattended:
                return self._cannot("unattended Codex does not accept styles")
            try:
                selected = styles.resolve(self.style, self.cwd, env, offer=self.offer_style, pin=True)
            except styles.StyleError as exc:
                return self._cannot(str(exc))
        self.started = self.fx.now()
        self._save(chain.LAUNCHER, {"pid": os.getpid(), "started": self.started})
        self._save(chain.START, {
            "format": chain.START_FORMAT, "host": "codex", "launched": self.started,
            "cwd": self.cwd, "argv": [str(a) for a in self.argv],
            "args": [str(a) for a in self.args],
            "profile": env.get("CLAUDE_SESSION_PROFILE"), "flags": self.flags})
        attrs = self.fx.tty_save()
        own = mode_option(self.args)
        if own:
            self.fx.say(f"{self.name}: Codex starts with your {own}; the launcher adds no "
                        "Auto-review settings")
        sid, code, seconds = None, 0, 0
        while True:
            # R1: before each launch is prepared, the first one included.
            if reason := self._cancelled():
                return self._stop(sid, reason, 1 if reason == "stop-unreadable" else code, seconds)
            self.fx.say(self._band())
            self.budget.announce(self.name, self.g, self.fx.now(), initial=incoming is None)
            gen += 1
            self.gen = gen
            if handoff_path(self.home, gen).exists():
                return self._cannot("a handoff exists for this launch generation")
            kid = child_env(env, self.name, gen)
            text = self.prompt
            if incoming:
                kid["AGENTIK_HANDOFF"] = str(incoming)
                text = ("Read exactly the handoff at $AGENTIK_HANDOFF and its charter_path. "
                        "Run agentik session resume --inspect before the Next act. " + METER)
            from . import codex_wake
            woken = codex_wake.enabled(env, self.cwd)         # design/71 section 7: the opt-in
            if woken and self.wake_work:
                text = READY_WORK + text
            if self.style:
                try:
                    styles.pinned(selected.name, selected.version, self.cwd, env)
                except styles.StyleError as exc:
                    return self._cannot(str(exc))
                text = style_args.guidance(selected.name, selected.version) + text
            if not self.unattended and len(text) + 1 + len(self.tag) > PROMPT_MAX:
                return self._cannot("Codex prompt exceeds the character limit")
            if self.unattended:
                from . import codex_ready
                if incoming:
                    try:
                        self.options = self._options(env)
                    except ValueError as e:
                        return self._cannot(str(e))
                kid["AGENTIK_CODEX_WORK"] = text
                text = codex_ready.START
            start = self.fx.now()
            from agentik_core import continuity
            try:
                base = self._handoff["commit_sha"] if incoming else continuity.head(self.cwd)
            except ValueError:
                # A first interactive launch outside a repository is still supported.
                # A checkpoint must have a provable repository baseline.
                base = "unknown"
            launch_doc = {"gen": gen, "cwd": os.path.realpath(self.cwd), "base": base,
                          "incoming": bool(incoming), "charter_dir": self.charter_dir, "started": start}
            if self.unattended:
                # R5: the first probe compares both stop files with the chain's first start.
                launch_doc.update(unattended=True, launched=self.started)
            if woken:
                launch_doc.update(wake=True, launched=launch_doc.get("launched", self.started))
                if self.wake_work:
                    launch_doc.update({"wake_work": True, CHAIN_KEY: self.secret})
                    if self.by_hand and not incoming and not self.unattended:
                        launch_doc["by_hand"] = True
            elif self.wake_work:
                self.fx.say(f"{self.name}: --wake-work needs wake.codex: on (and lines.wake); this "
                            "start is not woken")
            self._issued = None
            if launch_doc.get("wake") is True:
                from . import codex_wake
                self._issued = codex_wake.launch_id(self.name, launch_doc)
                kid[codex_wake.LAUNCH_VAR] = self._issued
            try:
                store.write_private(self.home / "launch.json", json.dumps(launch_doc) + "\n")
                # design/71 section 4: a new launch removes any marker it finds, and the
                # turn a prompt hook ran for in the launch before.
                (self.home / IDLE).unlink(missing_ok=True)
                (self.home / PROMPT_TURN).unlink(missing_ok=True)
            except OSError as e:
                return self._cannot(f"cannot advance launch.json: {e}")
            argv = command(program, self.options, f"{text} {self.tag}")
            # R1: the last observation, with the argument list already built.
            if reason := self._cancelled():
                return self._stop(sid, reason, 1 if reason == "stop-unreadable" else code, seconds)
            try:
                proc = self.fx.spawn(argv, kid)
            except OSError as e:
                self.fx.tty_restore(attrs)
                self.fx.say(f"{self.name}: codex did not start ({e})")
                return self._stop(None, "spawn", 1, 0)
            if incoming:
                self.restarts += 1                      # R3: successors really started
            self.fx.log = self.home / "chain.log"
            forced = True
            try:
                with codex_process.awake():
                    rc, ended_by, why, record = self._watch(proc, start, attrs)
                    forced = bool(ended_by) or rc < 0
            except BaseException:
                self.fx.send(proc, signal.SIGKILL)
                self.fx.wait(proc, self.kill_grace)
                raise
            finally:
                self.notice.clear()
                raw = codex_process.left_raw(attrs, self.fx.tty_save())
                self.fx.tty_restore(attrs)
                if forced or raw:
                    alternate = "--no-alt-screen" not in self.options
                    codex_process.restore_screen(raw=raw, alternate=alternate)
                self.fx.log = None
            seconds = round(self.fx.now() - start)
            sid = record.meta.get("id") if record is not None and record.meta else None
            if record is not None:
                self.model = record.model or self.model
                self.limits = record.limits or self.limits
            reason, code = self._decide(rc, ended_by, why)
            if reason is None:
                try:
                    if verified(self.home, gen, self.cwd) != self._handoff:
                        raise ValueError("handoff changed while stopping")
                except (OSError, RuntimeError, ValueError) as e:
                    self.fx.say(f"{self.name}: {e}")
                    return self._stop(sid, "record", 1, seconds)
                incoming = handoff_path(self.home, gen)
                now = self.fx.now()
                count = self.budget.read(self.g, now)
                if count is None or count >= self.budget.limit:
                    return self._stop(sid, "cap", code, seconds)
                entry = {"kind": "restart", "chain": self.key, "seq": self.restarts + 1,
                         "from_session": sid, "to_session": None,
                         "profile": env.get("CLAUDE_SESSION_PROFILE") or None,
                         "repo": Path(self.cwd).name, "charter": str(self._charter or ""),
                         "sitting_seconds": seconds, "ended_by": "launcher",
                         "restarts_24h": count + 1,
                         "cap": self.budget.limit,
                         "model": self.model}
                # R1: before the restart is reserved.
                if reason := self._cancelled():
                    return self._stop(sid, reason, 1 if reason == "stop-unreadable" else code, seconds)
                try:
                    self.fx.append(self.state, entry)
                except (OSError, ledger.LedgerError) as e:
                    self.fx.say(f"{self.name}: the restart line was not written ({e}); "
                                "no successor starts")
                    return self._stop(sid, "cap", code, seconds)
                # R3: a reservation written stays charged, whether or not its successor starts.
                self.budget.tally.append(now)
                continue
            self.child_exited = rc >= 0
            return self._stop(sid, reason, code, seconds)

    # ---- the watch ------------------------------------------------------------------------

    def _once(self, key: str, line: str) -> None:
        if key not in self._said:
            self._said.add(key)
            self.fx.say(f"{self.name}: {line}")

    def _capped(self, now: float) -> bool:
        """R7: an unreadable ledger holds the restart as `cap`, as the Claude chain's does."""
        n = self.budget.read(self.g, now)
        return n is None or n >= self.budget.limit

    def _find(self, start: float):
        """(the record's reader, more than one): the one record of this folder begun at or
        after `start` (R6) whose first prompt holds this chain's tag (F2); a record without
        the tag is never the child's, and where more than one holds it none is taken."""
        found = [p for p in codex_record.started_here(codex_record.sessions(self.env),
                                                      self.cwd, start)
                 if p not in self._taken          # a record an earlier start made is not this one's
                 and codex_record.tagged(p, self.tag) is True]
        if len(found) > 1:
            return None, True
        if found:
            self._taken.add(found[0])
            return codex_record.Reader(found[0]), False
        return None, False

    def _read_record(self, record):
        try:
            record.read()
        except codex_record.Unread as e:
            self.notice.clear()
            why = f"its record cannot be read: {e}"
            self._once("why", f"{why}; this sitting is not restarted")
            return why
        return None

    def _watch(self, proc, start: float, attrs=None):
        """Wait for the child; end it when the restart's conditions hold. Returns (status,
        ended_by, why the chain cannot restart or None, the record's reader or None)."""
        record = why = ended_by = None
        guarded = not self.unattended
        active_since = start
        many = False
        missing = None
        ended_seen = term_at = None
        ended_turn = None
        self._charter = None
        self._said = set()
        from . import codex_wake
        offers = codex_wake.Offers(self._issued, self.wake_work) if self._issued else None
        while True:
            rc = self.fx.wait(proc, self.poll)
            if rc is not None or self._stopping():
                self.notice.clear()
            if rc is _STOPPED:
                if ended_by is not None or self._stopping():
                    self.fx.send(proc, signal.SIGCONT)
                else:
                    before = self.fx.now()
                    self.fx.suspend(proc, attrs, self._stopping)
                    # Keep the original wall-clock launch time for record identity.
                    active_since += max(0, self.fx.now() - before)
                    ended_seen = None
                continue
            if rc is not None:
                if not guarded:
                    return rc, "guard", why or self._guard_hold(record, many), record
                if record is None and why is None:
                    why = MANY if many else missing
                return rc, ended_by, why, record
            now = self.fx.now()
            if self._stopping() and ended_by is None:
                self.fx.send(proc, signal.SIGTERM)          # forwarded; the chain stops
                ended_by, term_at = "signal", now
                continue
            if ended_by is not None:                         # R3: interrupt, TERM, KILL
                if ended_by == "launcher" and now - term_at >= self.grace:
                    self.fx.send(proc, signal.SIGTERM)
                    ended_by, term_at = "term", now
                elif ended_by in ("signal", "term", "guard") and now - term_at >= self.kill_grace:
                    self.fx.send(proc, signal.SIGKILL)
                    ended_by = "guard-kill" if ended_by == "guard" else "kill"
                continue
            if self.unattended and (why or (not guarded and now - active_since >= self.record_wait)):
                why = why or self._guard_hold(record, many)
                self._once("guard", f"unattended hold: {why}")
                self.fx.send(proc, signal.SIGTERM)
                ended_by, term_at = "guard", now
                continue
            if why is not None:
                continue                                     # blind: Codex runs on
            if record is None:
                record, many = self._find(start)
                if record is None:
                    if now - active_since < self.record_wait:
                        continue
                    if many:                         # R6: none taken until one alone qualifies
                        self._once("many", f"{MANY}; no restart until one alone does")
                        continue
                    # A delayed registration can still identify this interactive child.
                    # Keep its exit diagnostic separate from permanent read failures.
                    missing = (f"no Codex record of this folder appeared within "
                               f"{self.record_wait} s of the start with this chain's tag "
                               "in its first prompt")
                    self._once("missing", f"{missing}; still looking while Codex runs")
                    continue
            if offers is not None:
                record.skip = lambda: offers.skipped(self.home)
            why = self._read_record(record)
            if why is not None:
                continue
            if self.unattended:
                from . import codex_ready
                thread = dict(self.env, CODEX_THREAD_ID=record.meta["id"],
                              AGENTIK_CHAIN=self.name, AGENTIK_CHAIN_GEN=str(self.gen))
                guarded = codex_ready.observed(thread, start)
                if not guarded:
                    self.notice.clear()
                    if record.turns_ended:
                        why = NO_GUARD
                    continue
            if record.partial or record.turn_open or record.turns_ended == 0:
                self.notice.clear()
                ended_seen = None
                if offers is not None and (record.partial or record.turn_open):
                    offers.busy()
                continue
            # A resumed turn can start and finish between two reads.
            if ended_seen is None or ended_turn != record.turns_ended:
                ended_seen, ended_turn = now, record.turns_ended
            deadline = max(ended_seen + self.g["settle"], active_since + self.g["floor"])
            try:
                handoff = verified(self.home, self.gen, self.cwd)
            except (OSError, RuntimeError, ValueError) as e:
                self.notice.clear()
                self._once("handoff:" + str(e), f"restart held: {e}")
                continue
            if handoff is None:
                self.notice.clear()
                if offers is not None and self._stop_pending() is False and not self._stopping():
                    if said := offers.poll(self, record, now):
                        self.fx.say(f"{self.name}: {said}")
                continue
            status = (record.meta["id"], self.gen, start, now, deadline)
            pending = self._stop_pending()
            if pending is None:                         # R4: unknown holds this poll
                self.notice.clear()
                continue
            if pending:
                self.notice.show(*status, "stop file")
                self._once("stop", "a stop file is written; the chain ends when Codex does")
                continue
            if now < deadline:
                self.notice.show(*status)
                continue
            try:
                self.g = self.guards()                  # again before each restart
            except (resolver.ResolveError, OSError) as e:   # row 287 R2: the last good read
                err = str(e)                            # never `why`: the record's reason
                if err not in self._kept_said:
                    self._kept_said.add(err)
                    self.fx.say(f"{self.name}: {err}; the restart uses the settings of the "
                                "last good read")
            if self._capped(now):
                self.notice.show(*status, "restart cap")
                self._once("cap", "restart cap reached or ledger unreadable. "
                                  "The chain ends when Codex does")
                continue
            busy = codex_record.other_open(codex_record.sessions(self.env), self.cwd, start,
                                           record.path, now=self.fx.now(),
                                           settle=self.g["settle"])   # F3: again, just before
            if busy is not None:                                   # C2: once per record and reason
                self.notice.show(*status, "another turn" if "has its turn open" in busy
                                 else "unreadable record")
                self._once("busy:" + busy, f"{busy}; no restart until it ends")
                continue
            # Verification and scanning other threads can outlast a new turn.
            why = self._read_record(record)
            if why is not None:
                continue
            self.notice.clear()
            if record.partial or record.turn_open or record.turns_ended != ended_turn:
                ended_seen = None
                continue
            if self._stop_pending() is not False or self._stopping():
                continue
            try:
                taken = self._take(handoff)
            except (OSError, ValueError) as e:
                self._once("take:" + str(e), f"restart held: {e}")
                continue
            if taken is None:
                continue
            if self.fx.send(proc, signal.SIGINT) is False:
                taken()
                self._once("no-interrupt", "restart held: could not interrupt Codex")
                continue
            self._handoff = handoff
            self._charter = Path(self.cwd) / handoff["charter_path"]
            ended_by, term_at = "launcher", now

    def _take(self, handoff):
        """R4: save the interrupt decision in launch.json, then check the stop state again.
        Returns the release of that decision, or None when the check held it (and released
        it). Each write checks before it replaces, so a newer launch's record survives."""
        source = self.home / "launch.json"
        doc = _launch(self.home, self.gen, self.cwd)
        if "interrupting" in doc:
            raise ValueError("this launch already took its handoff")
        claimed = dict(doc, interrupting=handoff["commit_sha"])

        def current(expected):
            try:
                return _launch(self.home, self.gen, self.cwd) == expected
            except (OSError, ValueError):
                return False

        def release():
            if not store.write_private_if(source, json.dumps(doc) + "\n", lambda: current(claimed)):
                self._once("release", "the interrupt decision was not released: launch.json changed")

        def unusable(e):
            # Every other taker of the lock fails closed on the same entry, so no wake is marked,
            # offered or accepted while it stands: the restart is the safe side.
            self._once("take-lock", f"the transition lock cannot be used ({e}); the restart goes "
                                    "ahead without it")

        # design/71 section 7: a launch that opted in decides never while a wake is offered or
        # accepted, and row 278's last checks stay last, inside the lock. A held lock holds this
        # poll alone.
        wake = doc.get("wake") is True
        with transition(self.home, unusable=unusable) if wake else contextlib.nullcontext():
            if not store.write_private_if(source, json.dumps(claimed) + "\n", lambda: current(doc)):
                raise ValueError("launch.json changed before the interrupt")
            if self._stop_pending() is not False or self._stopping():
                release()
                return None
            if not current(claimed):
                return None                             # another launch's record: not ours
            return release

    @staticmethod
    def _guard_hold(record, many):
        if record is None:
            return MANY if many else "no matching Codex thread record"
        return NO_GUARD

    def _decide(self, rc, ended_by, why):
        """(reason, exit code): reason None restarts."""
        code = 0 if ended_by else _status(rc)
        if self._stopping():
            return ("hangup" if signal.SIGHUP in self.got else "terminated"), code
        if ended_by in ("guard", "guard-kill"):
            self.fx.say(f"Unattended launch held: {why}")
            return ("guard" if why == NO_GUARD else "record"), 1
        restart = ended_by in ("launcher", "term", "kill")
        if not restart:
            if why is not None:
                return "record", code
            if rc not in (0, None):
                return "crash", code
        # R2: one strict read for a restart and an ordinary exit alike.
        try:
            if self._stop_file():
                return "stop-file", code
        except OSError:
            return "stop-unreadable", 1
        if restart:
            return None, code
        if "cap" in self._said and self._capped(self.fx.now()):
            return "cap", code
        return "quit", code

    def _stop_file(self) -> bool:
        """Strict: raises OSError when either stop file cannot be read."""
        return stop_file(self.state, self.name, self.started, strict=True)

    def _cancelled(self):
        """R1: a pending signal or a stop file since the launcher's start, else None. Signals
        are read again after a stop check that found nothing, since one can land during it."""
        if self._stopping():
            return "hangup" if signal.SIGHUP in self.got else "terminated"
        try:
            if self._stop_file():
                return "stop-file"
        except OSError:
            return "stop-unreadable"
        if self._stopping():
            return "hangup" if signal.SIGHUP in self.got else "terminated"
        return None

    def _stop_pending(self):
        """R4: the watch's stop check. True or False, or None when it could not be read."""
        try:
            return self._stop_file()
        except OSError:
            self._once("unknown-stop", "restart held: could not check for a stop file")
            return None

    def _stop(self, sid, reason: str, code: int, seconds: int) -> int:
        entry = {"kind": "stop", "chain": self.key, "session": sid,
                 "profile": self.env.get("CLAUDE_SESSION_PROFILE") or None,
                 "repo": Path(self.cwd).name, "reason": reason, "exit_status": code,
                 "sitting_seconds": seconds, "restarts": self.restarts,
                 "launched": self.started}
        quiet = reason == "hangup"
        try:
            self.fx.append(self.state, entry)
        except (OSError, ledger.LedgerError) as e:
            if not quiet:
                self.fx.say(f"{self.name}: the stop line was not written ({e})")
        if not quiet:
            words = {"quit": "Codex was quit", "crash": f"Codex ended with exit {code}",
                     "guard": "first-turn verification failed",
                     "record": "could not identify or read its record",
                     "stop-unreadable": "could not check for a stop file",
                     "stop-file": "a stop file", "cap": "the cap was reached"}
            self.fx.say(f"{self.name}: the chain stopped ({reason}: "
                        f"{words.get(reason, reason)}) after {self.restarts} restart(s); "
                        f"{self._band()}; to start it again:")
            self.fx.say(chain.start_line(self.argv, self.env))
        return code

    # ---- the signals ------------------------------------------------------------------------

    def can_return_to_shell(self) -> bool:
        """Call after run restores the handlers. A signal may arrive during _stop."""
        return self.child_exited and not self._stopping()

    def _stopping(self) -> bool:
        return signal.SIGHUP in self.got or signal.SIGTERM in self.got

    def _trap(self) -> dict:
        def record(signum, frame):
            self.got.append(signum)
        old = {}
        for s in (signal.SIGINT, signal.SIGQUIT, signal.SIGHUP, signal.SIGTERM, signal.SIGTTOU):
            try:
                old[s] = signal.signal(s, signal.SIG_IGN if s == signal.SIGTTOU else record)
            except (OSError, ValueError):
                pass
        return old

    def _untrap(self, old: dict) -> None:
        for s, h in old.items():
            try:
                signal.signal(s, h)
            except (OSError, ValueError, TypeError):
                pass


# ---- the meter (K4) -------------------------------------------------------------------------

EXIT_SHARE = 0.9    # EXIT at 90% of the record's window: Claude Code's 180k of 200k


def readings(r, checkpoint_at, policy=None):
    """One calculation for JSON, text and hooks. Round only the displayed percentage."""
    from decimal import Decimal, ROUND_CEILING
    from . import budget

    def threshold(fraction):
        if r.window:
            return int((Decimal(str(fraction)) * r.window).to_integral_value(rounding=ROUND_CEILING))

    check, end = threshold(checkpoint_at), threshold(EXIT_SHARE)
    used = 100 * r.context / r.window if r.context and r.window else None
    return {"thread_id": r.meta["id"], "observed_at": r.last_at, "model": r.model,
            "context": r.context, "window": r.window, "pct_context": r.pct(),
            "zone": budget.zone_for(used, policy or budget.Policy()),
            "checkpoint_tokens": check, "exit_tokens": end,
            "checkpoint": r.context >= check if used is not None else None,
            "exit": r.context >= end if used is not None else None,
            "five_hour_limit": codex_record.five_hour(r.limits)}


def sittings(env, now, *, observations=False):
    """The same activity window as the Claude sitting list, including resumed threads."""
    seen, rows = set(), []
    for path in reversed(codex_record.recent(codex_record.sessions(env), now - hooks.OPEN_S)):
        try:
            r = codex_record.Reader(path).read()
        except codex_record.Unread:
            continue
        if r.last_at is None or abs(now - r.last_at) > hooks.OPEN_S or r.meta["id"] in seen:
            continue
        seen.add(r.meta["id"])
        rows.append(dict(host="codex", session_id=r.meta["id"], at=r.last_at,
                         pct_context=r.pct(), pct_turns=None, profile=None,
                         zone=readings(r, 0.8)["zone"]))
        if observations:
            from . import codex_countdown
            rows[-1]["observation"] = codex_countdown.observation(env, r.meta["id"], r.meta["cwd"], now)
    return rows


def status(env, cwd, checkpoint_at, policy=None):
    tid = env.get("CODEX_THREAD_ID")
    doc = {"host": "codex", "thread_id": tid, "available": False,
           "chain": env.get("AGENTIK_CHAIN") or env.get(CHAIN_VAR)}
    root = codex_record.sessions(env)
    path = codex_record.by_thread(root, tid) if tid else None
    try:
        if not path:
            raise codex_record.Unread(f"no Codex record of this thread under {root}")
        r = codex_record.Reader(path).read()
        if r.meta["id"] != tid:
            raise codex_record.Unread("the record belongs to another thread")
    except codex_record.Unread as e:
        doc["error"] = f"Codex meter unavailable: {e}"
        return doc, [doc["error"]], 1
    doc.update(readings(r, checkpoint_at, policy))
    doc["band"] = codex_record.band(cwd, r.model, r.limits)
    from .codex_hooks import observed
    seen = observed(env)
    doc["guards"] = seen or None
    out = [doc["band"]]
    guard_line = ("guards: seen " + str(seen["at"]) if seen else
                  "guards: NOT SEEN, trust them in /hooks")
    pct = doc["pct_context"]
    if pct is None:
        doc["error"] = "Codex meter unavailable: no token count or window in the record yet"
        out.append(doc["error"])
        return doc, out, 1
    doc["available"] = True
    out.append(f"context: {pct:g}% ({r.context}/{r.window}) · zone {doc['zone']}")
    out.append(guard_line)
    steps = rules.handoff_steps(env)    # each line holds them all, for a reader of it alone
    if doc["checkpoint"]:
        out.append(f"CHECKPOINT: {pct:g}% context ({r.context}/{r.window}); {steps}")
    if doc["exit"]:
        out.append(f"EXIT: stop the item in flight now; {steps}")
    return doc, out, 0


def status_lines(env, cwd, checkpoint_at: float, policy=None) -> tuple[list, int]:
    _, lines, code = status(env, cwd, checkpoint_at, policy)
    return lines, code


def dry_line(program, args, start_prompt, env, name) -> str:
    prof = env.get("CLAUDE_SESSION_PROFILE")
    names = (f"CLAUDE_SESSION_PROFILE={shlex.quote(prof)} " if prof else "")
    return (f"{names}{CHAIN_VAR}={shlex.quote(name)} "
            + shlex.join(command(program, codex_args(args), f"{start_prompt} {tag(name)}")))
