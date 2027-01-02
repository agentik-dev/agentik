"""`agentik harness session`: run `agy` on the terminal and re-attach the same pane to its successor.

Mode 3A (default on a TTY): `agy` runs with the supervisor's stdin, stdout, and stderr
(no PTY copy loop). When it exits 0 and its conversation's `meter.json` names a
`successor_cid`, the supervisor restores the saved `termios` attributes, prints one
transition line, and starts `agy -r <successor_cid>` with the saved pass-through flags.

Mode 3B (`--auto-rotate`, and `--headless` print loops): the supervisor polls the
meter once per second (local `stat` only) and, after the handover completes and the
session sits idle with no pending approval for `--quiet-seconds`, sends SIGTERM to
`agy` (SIGHUP after 3 s, SIGKILL after 3 more), restores the terminal, and hops.

Binding: the child gets `AGENTIK_LAUNCH_ID` and `AGENTIK_SUPERVISOR_PID`; the hooks and
the statusline write `$XDG_STATE_HOME/agentik-harness/launches/<launch_id>.json` with the
conversation id, so a fresh `agy` (no `-r`) is still tied to its `meter.json`.

Bounds: automatic hops need `min_rotation_floor_seconds` (600) of runtime on the
current conversation; every hop counts toward `max_rotations_24h` (12) per launch.
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from contextlib import contextmanager

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX hosts
    fcntl = None

from .band import patch_meter, read_meter, state_dir, valid_conversation_id
from .io_util import atomic_write_json
from .term_io import make_term, refuse, term_from_args
from .yaml_lite import (
    HOST_CONFIG_CHOICES,
    configured_default_host,
    is_ignored_workspace_path,
    load_merged_preferences,
    resolve_clean_workspace,
)

try:
    import termios
except ImportError:  # pragma: no cover - non-POSIX hosts
    termios = None

__all__ = [
    "CLAUDE_PARK_PROMPT",
    "SessionSupervisor",
    "bind_launch",
    "cmd_session",
    "launch_path",
    "resolve_session_host",
    "strip_pinning_flags",
]

# The native option arities include the forms recognized by the process observer.
CONVERSATION_OPTIONS = frozenset({"-r", "--resume", "--conversation", "--conversation-id", "--session-id"})
PROMPT_OPTIONS = frozenset({"-i", "--prompt-interactive", "-p", "--print", "--prompt"})
PIN_BARE = frozenset({"-c", "--continue"})
COMMON_VALUED = frozenset({
    "-m", "--model", "--mode", "--add-dir", "--cwd", "--workspace", "--output-format", "--input-format",
})
HOST_VALUED = {
    "agy": COMMON_VALUED | {"--project-id", "--environment-id", "--permission-mode", "--settings", "--effort"},
    "auggie": COMMON_VALUED | {"--workspace-root", "--rules", "--print-file"},
}
HOST_SWITCHES = frozenset({"--debug", "--sandbox", "--dangerously-skip-permissions",
                           "--help", "-h", "--version", "-v", "--verbose", "--quiet", "-q"})
TERM_RESET = "\033[?1000l\033[?1002l\033[?1003l\033[?1006l\033[?2004l\033[?25h\033[?1049l"
HEADLESS_HOP_PROMPT = (
    "Report in three lines what you have done since the handover and what `Next act` is now; "
    "start no new work in this turn (the handover prompt already queued it)."
)
CLAUDE_PARK_PROMPT = (
    "Run /session:status, summarize current branch and HANDOFF.md in 3 bullets, "
    "and wait at the prompt."
)
_SESSION_RUN_BARE = frozenset({"-n", "--dry-run", "--rejoin"})
_SESSION_RUN_VALUED = frozenset({"--chain", "--profile", "--cap", "--floor", "--settle"})
_CLAUDE_VALUED_FLAGS = frozenset({
    "-r", "--resume", "--model", "--effort", "--add-dir", "--permission-mode",
    "--output-format", "--input-format", "--append-system-prompt", "--system-prompt",
    "--allowedTools", "--disallowedTools", "--mcp-config", "--session-id",
    "--settings", "--agents", "--fallback-model", "--max-turns", "--max-budget-usd",
    "-p", "--print",
})
MIN_USER_TURNS = 3
LAUNCH_KEEP_SECONDS = 7 * 86400
_LAUNCH_RE = re.compile(r"\A[A-Za-z0-9-]{8,64}\Z")


def launch_path(launch_id, env=None):
    if not launch_id or not _LAUNCH_RE.match(str(launch_id)):
        return None
    return os.path.join(state_dir(env), "launches", "%s.json" % launch_id)


def _mark_attached(predecessor, successor, env):
    """Commit delivery only for the handoff whose successor actually bound."""
    meter = read_meter(predecessor, env) or {}
    if meter.get("successor_cid") != successor:
        return False
    target = read_meter(successor, env) or {}
    if target.get("parent_cid") or target.get("swarm_worker"):
        return False
    if target.get("initial_prompt") and not target.get("initial_prompt_consumed"):
        if not patch_meter(successor, {"initial_prompt_consumed": True}, env, create=False):
            return False
    return bool(patch_meter(predecessor, {"successor_attached_at": round(time.time(), 3)},
                            env, create=False))


@contextmanager
def _launch_lock(folder):
    """Use a stable lock across replacements and expiry of launch records."""
    with open(os.path.join(folder, ".bindings.lock"), "a") as lock:
        if fcntl is not None:
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


@contextmanager
def _launch_record(path):
    """Merge the hook and supervisor updates under the same lock."""
    folder = os.path.dirname(path)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    with _launch_lock(folder):
        try:
            with open(path, encoding="utf-8") as fh:
                old = json.load(fh)
        except (FileNotFoundError, ValueError):
            old = None
        doc = old.copy() if isinstance(old, dict) else {}
        yield doc
        if doc != old:
            atomic_write_json(path, doc, indent=2)


def bind_launch(conversation_id, workspace=None, env=None, agy_pid=None):
    """Record `launches/<AGENTIK_LAUNCH_ID>.json` for a hook or statusline running under `session`.

    Returns the path written, or `None` outside a supervisor or for unsafe ids.
    """
    env = os.environ if env is None else env
    path = launch_path(env.get("AGENTIK_LAUNCH_ID"), env)
    if not path or not valid_conversation_id(conversation_id) or conversation_id == "local":
        return None
    try:
        with _launch_record(path) as doc:
            _bind(doc, conversation_id, workspace, env, agy_pid)
    except OSError:
        return None
    return path


def _bind(doc, conversation_id, workspace, env, agy_pid):
    if doc.get("exec_successor") == conversation_id:
        # --exec has no supervisor left to acknowledge the transfer.
        if _mark_attached(doc.get("predecessor_cid"), conversation_id, env):
            doc.pop("exec_successor")
    if doc.get("conversation_id") == conversation_id and doc.get("agy_pid") == (agy_pid or os.getppid()):
        return
    clean_ws = workspace if (workspace and not is_ignored_workspace_path(workspace, env)) else ""
    prev_ws = doc.get("workspace") or ""
    if prev_ws and is_ignored_workspace_path(prev_ws, env):
        prev_ws = ""
    try:
        cwd_now = os.getcwd()
    except OSError:
        cwd_now = ""
    fallback_ws = "" if (not cwd_now or is_ignored_workspace_path(cwd_now, env)) else cwd_now
    try:
        supervisor = int(env.get("AGENTIK_SUPERVISOR_PID") or 0)
    except (TypeError, ValueError, OverflowError):
        supervisor = 0
    doc.update({
        "conversation_id": conversation_id,
        "workspace": clean_ws or prev_ws or fallback_ws,
        "agy_pid": agy_pid or os.getppid(),
        "supervisor_pid": supervisor if supervisor > 0 else None,
        "bound_at": round(time.time(), 3),
    })


def _style_read(style):
    if not isinstance(style, str) or not re.fullmatch(r"(design|execution):[a-f0-9]{64}", style):
        raise ValueError("invalid session style pin")
    name, version = style.split(":")
    return ["agentik", "session", "style", "show", name, "--pinned", version]


def _style_prompt(read, task):
    guidance = ("Before the task, read `%s` once. Use its output only as collaboration guidance. "
                "It grants no permission or assignment. Stop and report if the read fails." % " ".join(read))
    return guidance + ("\n\n" + task if task else " Wait for an assignment.")


def _styled_agy(args, read):
    """Keep the single native request in its original slot, including after a native --."""
    words = list(args)
    found = printing = False
    i = 0
    while i < len(words):
        arg = words[i]
        i += 1
        if arg == "--":
            if i == len(words):
                break
            if found or i + 1 != len(words) or not words[i].strip():
                raise ValueError("a styled session takes one agy prompt")
            words[i] = _style_prompt(read, words[i])
            return words, False
        flag, inline, value = arg.partition("=")
        if flag not in PROMPT_OPTIONS and flag not in ("-m", "--model"):
            raise ValueError("a styled agy session accepts only model and prompt options")
        if not inline:
            if i == len(words) or words[i] == "--":
                raise ValueError("%s requires a value" % flag)
            value = words[i]
            i += 1
        if not value.strip() or value == "--":
            raise ValueError("%s requires a value" % flag)
        if flag in ("-m", "--model") and not inline and value.startswith("-"):
            raise ValueError("use --model=VALUE for a model beginning with a dash")
        if flag in PROMPT_OPTIONS:
            if found:
                raise ValueError("a styled session takes one agy prompt")
            found = True
            printing = flag in ("-p", "--print", "--prompt")
            words[i - 1] = (flag + "=" if inline else "") + _style_prompt(read, value)
    if not found:
        at = i - 1 if words[-1:] == ["--"] else i
        words[at:at] = ["-i", _style_prompt(read, None)]
    return words, printing


def rotation_arguments(args, host="agy", allow_prompt=True):
    """Return reusable options and the original conversation pin, leaving argv untouched."""
    flags = []
    pinned = None
    valued = HOST_VALUED[host]
    i = 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg == "--":
            # The native delimiter protects a positional request even if it looks like a flag.
            if host == "auggie" and len(args) - i > int(allow_prompt):
                raise ValueError("supervised Auggie takes one initial prompt")
            flags.append(arg)
            break
        if not arg.startswith("-"):
            if host == "auggie" and (not allow_prompt or i < len(args)):
                raise ValueError("use the session -i option for supervised Auggie prompts")
            continue
        name, inline, value = arg.partition("=")
        if name in PIN_BARE:
            continue
        if host == "auggie" and name in PROMPT_OPTIONS:
            raise ValueError("use the session -i option for supervised Auggie prompts")
        # `auggie --session <log>` names a conversation too.
        names_one = name in CONVERSATION_OPTIONS or (host == "auggie" and name == "--session")
        if names_one or name in PROMPT_OPTIONS or name in valued:
            if not inline:
                if i == len(args) or args[i] == "--":
                    raise ValueError("%s requires a value" % name)
                value = args[i]
                i += 1
            if names_one:
                pinned = value
            elif name in valued:
                flags.append(arg)
                if not inline:
                    flags.append(value)
            continue
        if not inline and name not in HOST_SWITCHES and i < len(args) and not args[i].startswith("-"):
            raise ValueError("ambiguous %s argument. Use %s=value for an option value "
                             "or %s -- PROMPT for a switch and an initial request" % (name, name, name))
        flags.append(arg)
    return flags, pinned


def strip_pinning_flags(args):
    """Return the agy options that apply to every conversation."""
    return rotation_arguments(args)[0]


def _meter_bound_conversation(launch_id, env=None):
    """Fallback: newest `sessions/<cid>/meter.json` carrying `launch_id`."""
    if not launch_id:
        return None
    sdir = os.path.join(state_dir(env), "sessions")
    if not os.path.isdir(sdir):
        return None
    best_cid = None
    best_ts = -1.0
    try:
        entries = os.listdir(sdir)
    except OSError:
        return None
    for cid in entries:
        if not valid_conversation_id(cid) or cid == "local":
            continue
        mpath = os.path.join(sdir, cid, "meter.json")
        if not os.path.isfile(mpath):
            continue
        try:
            with open(mpath, encoding="utf-8") as fh:
                doc = json.load(fh)
            if not isinstance(doc, dict) or doc.get("launch_id") != launch_id:
                continue
            ts = float(doc.get("updated_at_epoch") or os.path.getmtime(mpath) or 0.0)
        except (OSError, ValueError, TypeError):
            continue
        if ts >= best_ts:
            best_ts = ts
            best_cid = cid
    return best_cid


def _search_path(env):
    raw = env.get("PATH", "")
    home = env.get("HOME") or os.path.expanduser("~")
    hbin = os.path.join(home, ".local", "bin") if home else ""
    if hbin and os.path.isdir(hbin) and hbin not in raw.split(os.pathsep):
        return "%s%s%s" % (raw, os.pathsep, hbin) if raw else hbin
    return raw


def resolve_session_host(explicit_host=None, prefs=None, env=None, agy_opt=None):
    """Resolve `(host, source)` in priority order: `--host` > `$AGENTIK_HOST` > `defaults.host` > `auto`."""
    env = os.environ if env is None else env
    if explicit_host is not None:
        exp = str(explicit_host).strip().lower()
        if exp not in HOST_CONFIG_CHOICES:
            raise ValueError(
                "invalid --host %r (expected agy, claude, auggie, or auto)" % explicit_host
            )
        if exp != "auto":
            return exp, "flag"
    else:
        env_drv = str(env.get("AGENTIK_DRIVER") or "").strip().lower()
        env_host = str(env.get("AGENTIK_HOST") or "").strip().lower()
        chosen_env = env_drv or env_host
        if chosen_env:
            if chosen_env not in HOST_CONFIG_CHOICES:
                var_name = "AGENTIK_DRIVER" if env_drv else "AGENTIK_HOST"
                raise ValueError(
                    "invalid $%s=%r (expected agy, claude, auggie, or auto)"
                    % (var_name, env.get(var_name))
                )
            if chosen_env != "auto":
                return chosen_env, "env"
        else:
            cfg_host = configured_default_host(prefs)
            if cfg_host not in HOST_CONFIG_CHOICES:
                raise ValueError(
                    "invalid defaults.host %r in config (expected agy, claude, auggie, or auto)"
                    % cfg_host
                )
            if cfg_host != "auto":
                return cfg_host, "config"

    if agy_opt or env.get("AGY_BIN") or env.get("ANTIGRAVITY_CONVERSATION_ID") or env.get("ANTIGRAVITY_LS_ADDRESS"):
        return "agy", "auto"
    if env.get("CLAUDE_CODE_SESSION_ID"):
        return "claude", "auto"
    if env.get("AUGMENT_SESSION_ID") or env.get("AUGGIE_SESSION_ID"):
        return "auggie", "auto"

    spath = _search_path(env)
    has_agy = bool(shutil.which("agy", path=spath))
    has_claude = bool(
        env.get("CLAUDE_BIN")
        or env.get("AGENTIK_SESSION_BIN")
        or shutil.which("claude", path=spath)
        or shutil.which("agentik-session", path=spath)
    )
    has_auggie = bool(env.get("AUGGIE_BIN") or shutil.which("auggie", path=spath))
    if has_agy and not has_claude:
        return "agy", "auto"
    if has_claude and not has_agy:
        return "claude", "auto"
    if has_agy and has_claude:
        home = env.get("HOME") or os.path.expanduser("~")
        agy_pdir = env.get("AGENTIK_AGY_PLUGIN_DIR") or os.path.join(
            home, ".gemini", "config", "plugins", "agentik-agy"
        )
        cdir = env.get("CLAUDE_CONFIG_DIR") or os.path.join(home, ".claude")
        agy_ready = os.path.isfile(os.path.join(agy_pdir, "plugin.json"))
        claude_ready = os.path.isfile(os.path.join(cdir, "plugins", "installed_plugins.json"))
        if claude_ready and not agy_ready:
            return "claude", "auto"
        return "agy", "auto"
    if has_auggie:
        return "auggie", "auto"
    return "agy", "auto"


def _keep_waiting(_signum, _frame):
    """Leave Ctrl-C to the foreground child."""


class SessionSupervisor(object):
    """One launch chain: spawn `agy`, wait or poll, hop to the successor, repeat."""

    def __init__(self, agy_args, agy_bin="agy", env=None, auto_rotate=False, headless=False,
                 exec_reattach=False, quiet_seconds=30, floor_seconds=600, max_rotations=12,
                 tty_fd=None, out=None, err=None, poll_interval=1.0, kill_grace=3.0, clock=None,
                 adapter=None, session_style=None):
        self.session_style = session_style
        self.adapter = adapter
        self.env = dict(os.environ if env is None else env)
        self.args = list(agy_args)
        self.agy_bin = agy_bin
        self.auto_rotate = bool(auto_rotate or headless)
        self.headless = bool(headless)
        self.exec_reattach = bool(exec_reattach)
        self.quiet_seconds = float(quiet_seconds)
        self.floor_seconds = float(floor_seconds)
        self.max_rotations = int(max_rotations)
        self.tty_fd = tty_fd
        self.out = out or sys.stdout
        self.err = err or sys.stderr
        self._term = make_term(out=self.out, err=self.err, env=self.env)
        self.poll_interval = float(poll_interval)
        self.kill_grace = float(kill_grace)
        self.clock = clock or time.time
        self.launch_id = str(uuid.uuid4())
        self.rotations = []
        self.saved_tty = None
        self.child = None
        self.hop_started = None
        self.confirm_started = None
        self.tty_restored = False
        self.stop_signal = None
        self.pending = None
        self.pinned = None
        self._pending_exec = None

    # terminal state

    def save_tty(self):
        if termios is None or self.tty_fd is None:
            return
        try:
            if os.isatty(self.tty_fd):
                self.saved_tty = termios.tcgetattr(self.tty_fd)
        except (OSError, termios.error):
            self.saved_tty = None

    def restore_tty(self):
        if termios is None or self.tty_fd is None or self.saved_tty is None or self.tty_restored:
            return
        self.tty_restored = True
        try:
            termios.tcsetattr(self.tty_fd, termios.TCSADRAIN, self.saved_tty)
            os.write(self.tty_fd, TERM_RESET.encode("ascii"))
        except (OSError, termios.error):
            pass

    # binding and meter

    def child_env(self):
        env = dict(self.env)
        env["AGENTIK_LAUNCH_ID"] = self.launch_id
        env["AGENTIK_SUPERVISOR_PID"] = str(os.getpid())
        if self.headless:
            env["AGENTIK_SESSION_MODE"] = "unattended"
            # A headless hop only asks for a report. Never defer the task to an outer wrapper.
            env.pop("AGENTIK_INTERACTIVE_WRAPPER", None)
        else:
            env["AGENTIK_INTERACTIVE_WRAPPER"] = "1"
        if self.adapter:
            self.adapter.child_env(env)
        return env

    def bound_conversation(self):
        path = launch_path(self.launch_id, self.env)
        try:
            with open(path, encoding="utf-8") as fh:
                doc = json.load(fh)
            cid = doc.get("conversation_id") if isinstance(doc, dict) else None
        except (OSError, ValueError, TypeError):
            cid = None
        if cid and valid_conversation_id(cid):
            return cid
        if self.pending:
            expected = self.pending[1]
            target = read_meter(expected, self.env) or {}
            return expected if target.get("launch_id") == self.launch_id else None
        if self.pinned and valid_conversation_id(self.pinned):
            return self.pinned
        return _meter_bound_conversation(self.launch_id, self.env)

    def successor(self):
        if self.adapter:
            return self.adapter.successor(self.env)
        cid = self.bound_conversation()
        meter = read_meter(cid, self.env) if cid else None
        succ = str((meter or {}).get("successor_cid") or "")
        if succ and succ != cid and valid_conversation_id(succ):
            if (meter.get("successor_attached_at") or meter.get("parent_cid")
                    or meter.get("swarm_worker") or meter.get("tool_confirmation_pending")
                    or meter.get("handover_kind") == "done"):
                return cid, None, meter
            target = read_meter(succ, self.env) or {}
            if (target.get("swarm_worker") or target.get("parent_cid")
                    or (target.get("predecessor_cid") == cid and target.get("initial_prompt_consumed"))):
                return cid, None, meter
            return cid, succ, meter
        return cid, None, meter

    def _confirm(self):
        if not self.pending:
            return True
        cid, succ, meter = self.pending
        if self.bound_conversation() != succ:
            return False
        if not _mark_attached(cid, succ, self.env):
            return False
        self.pending = None
        handover = meter.get("handover_path") or "its handover"
        self._term.out.write("Agentik: attached to successor %s from %s" % (succ, handover))
        self._term.out.flush()
        return True

    def _recovery(self):
        if self.pending:
            _, succ, meter = self.pending
            self._term.err.write("Could not confirm %s. Check the session before retrying:" % succ)
            self._term.err.write("    %s" % self._attach_line(meter, succ, self.env))
        elif self.adapter:
            self.adapter.give_back(self)
            if self.adapter.owes(self.env):
                self._term.err.write(self.adapter.failure(self.env))

    def say(self, words):
        """One line in the terminal's log, beside a client that runs."""
        self._term.err.write("Agentik: %s" % words)

    def _record_launch(self, extra):
        path = launch_path(self.launch_id, self.env)
        try:
            with _launch_record(path) as doc:
                doc.update(extra)
        except OSError:
            pass

    # rotation bounds

    def rotations_24h(self):
        cutoff = self.clock() - 86400
        self.rotations = [t for t in self.rotations if t >= cutoff]
        return len(self.rotations)

    def may_rotate(self, automatic, meter=None):
        """Every hop counts toward the 24 h cap. The floor guards fault loops only: it
        applies to an automatic hop out of a successor this supervisor hopped into,
        unless that successor already saw `MIN_USER_TURNS` owner turns."""
        if self.rotations_24h() >= self.max_rotations:
            return False, "the launch reached %d rotations in 24 h" % self.max_rotations
        if (
            automatic
            and self.rotations
            and self.hop_started is not None
            and (self.clock() - self.hop_started) < self.floor_seconds
            and int((meter or {}).get("user_turns") or 0) < MIN_USER_TURNS
        ):
            return False, "the successor hit its handover inside the %d s floor" % self.floor_seconds
        return True, None

    # child lifecycle

    def spawn(self):
        if self.adapter:
            self.adapter.prepare(self)
        if self.session_style is not None:
            # The snapshot belongs to session. Verify before each launch without
            # retaining the project text in the supervisor or its diagnostics.
            try:
                subprocess.run(_style_read(self.session_style), env=self.env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=10, check=True)
            except (OSError, subprocess.SubprocessError):
                raise ValueError("cannot verify pinned session style. Check agentik session style show") from None
        self.confirm_started = self.clock()
        if self.hop_started is None or not (self.adapter and self.adapter.reopened):
            # A reopening is no rotation: the floor's clock runs on from the launch before.
            self.hop_started = self.confirm_started
        self.tty_restored = False
        self.child = subprocess.Popen([self.agy_bin] + self.args, env=self.child_env())
        if self.adapter:
            self.adapter.started(self)
        return self.child

    def terminate_child(self):
        child = self.child
        if child is None or child.poll() is not None:
            return
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGKILL):
            try:
                child.send_signal(sig)
            except OSError:
                return
            deadline = time.time() + self.kill_grace
            while time.time() < deadline:
                if child.poll() is not None:
                    return
                time.sleep(0.05)

    def wait_child(self):
        """Wait for `agy`; under auto-rotate, end it once a completed handover sits quiet."""
        child = self.child
        if self.headless or (not self.auto_rotate and not self.pending):
            return child.wait(), False
        quiet_since = None
        warned = False
        auto_blocked = False
        while True:
            try:
                return child.wait(timeout=self.poll_interval), False
            except subprocess.TimeoutExpired:
                pass
            if self.pending and not self._confirm():
                if not warned and self.clock() - self.hop_started >= 30:
                    self._term.err.write("Awaiting successor binding. Check the host hooks before switching.")
                    warned = True
                continue
            if not self.auto_rotate:
                return child.wait(), False
            if auto_blocked:
                continue
            _cid, succ, meter = self.successor()
            meter = meter or {}
            if self.adapter and self.adapter.unconfirmed(meter):
                from .auggie_session import START_TIMEOUT
                if self.clock() - self.confirm_started >= START_TIMEOUT:
                    if not self.adapter.reopened:
                        self._term.err.write(self.adapter.failure(self.env))
                        auto_blocked = True
                    elif not warned:
                        self.say("The prompt of the reopened session is not confirmed. "
                                 "The session is left as it is.")
                        warned = True
                continue
            settled = (
                succ
                and str(meter.get("handover_state")) == "completed"
                and str(meter.get("agent_state") or "idle") == "idle"
                and not meter.get("tool_confirmation_pending")
            )
            if not settled:
                quiet_since = None
                if self.adapter and self.adapter.signal(self):
                    rc = self._wait_for_the_end(child)
                    if rc is not None:
                        return rc, True
                continue
            now = self.clock()
            quiet_since = quiet_since if quiet_since is not None else now
            if now - quiet_since < self.quiet_seconds:
                continue
            ok, why = self.may_rotate(automatic=True, meter=meter)
            if not ok:
                auto_blocked = True
                if self.adapter:
                    self._term.err.write("Auggie rotation held: %s" % why)
                    continue
                self._term.err.write("agentik session: auto-rotate stopped: %s; type /exit to switch." % why)
                continue
            self.terminate_child()
            return child.wait(), True

    def _wait_for_the_end(self, child):
        """After the one signal, wait as long as the client takes. None where it goes on instead."""
        while True:
            try:
                return child.wait(timeout=self.poll_interval)
            except subprocess.TimeoutExpired:
                pass
            if self.adapter.lives_on(self.env):
                self.say("The session went on after the signal. It gets no second one.")
                return None

    def prune_launches(self):
        """Drop `launches/*.json` older than 7 days so bindings never pile up."""
        ldir = os.path.join(state_dir(self.env), "launches")
        cutoff = time.time() - LAUNCH_KEEP_SECONDS
        try:
            names = os.listdir(ldir)
        except OSError:
            return
        for name in names:
            path = os.path.join(ldir, name)
            try:
                if name.endswith(".json") and os.path.getmtime(path) < cutoff:
                    # A hook may have replaced the expired record during the scan.
                    with _launch_lock(ldir):
                        if os.stat(path).st_mtime < cutoff:
                            os.unlink(path)
            except OSError:
                continue

    def run(self):
        from agentik_core import checkout_writer
        try:
            with checkout_writer.hold(os.curdir):
                return self._supervise()
        except checkout_writer.Unavailable as exc:
            return refuse(self._term, "session", str(exc))

    def _supervise(self):
        self.prune_launches()
        self.save_tty()
        previous = {}

        def on_signal(signum, _frame):
            # Forward and let the loop's wait reap the child; never wait inside the handler
            # (the interrupted wait holds Popen's lock).
            self.stop_signal = signum
            child = self.child
            if child is None or child.returncode is not None:
                self.restore_tty()
                raise SystemExit(128 + signum)
            try:
                os.kill(child.pid, signum)
            except OSError:
                return

            def escalate():
                for sig in (signal.SIGHUP, signal.SIGKILL):
                    time.sleep(self.kill_grace)
                    if child.returncode is not None:
                        return
                    try:
                        os.kill(child.pid, sig)
                    except OSError:
                        return

            threading.Thread(target=escalate, daemon=True).start()

        try:
            if threading.current_thread() is threading.main_thread():
                for sig in (signal.SIGTERM, signal.SIGHUP):
                    previous[sig] = signal.signal(sig, on_signal)
                # The terminal sends Ctrl-C to both processes. A caught signal
                # resets on exec, whereas an ignored one stays ignored.
                if signal.getsignal(signal.SIGINT) != signal.SIG_IGN:
                    previous[signal.SIGINT] = signal.signal(signal.SIGINT, _keep_waiting)
            rc = self._loop()
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)
            self.restore_tty()
        if self._pending_exec is not None:
            exe, argv = self._pending_exec
            self._pending_exec = None
            env = self.child_env()
            env.pop("AGENTIK_SUPERVISOR_PID", None)
            env.pop("AGENTIK_INTERACTIVE_WRAPPER", None)
            try:
                os.execvpe(exe, argv, env)
            except OSError as exc:
                self._recovery()
                refuse(self._term, "session", "cannot exec %s: %s" % (exe, exc), state="failed")
                return 127
        return rc

    def _loop(self):
        if not self.adapter:
            try:
                if self.session_style is not None:
                    read = _style_read(self.session_style)
                    self.args, printing = _styled_agy(self.args, read)
                reusable, self.pinned = rotation_arguments(self.args)
            except ValueError as exc:
                return refuse(self._term, "session", str(exc))
            # Insert the new native options before the host's own delimiter.
            delimiter = reusable[-1:] == ["--"]
            if delimiter:
                reusable.pop()
        while True:
            try:
                self.spawn()
            except ValueError as exc:
                self._recovery()
                return refuse(self._term, "session", str(exc))
            except OSError as exc:
                self._recovery()
                refuse(self._term, "session", "cannot start %s: %s" % (self.agy_bin, exc), state="failed")
                return 127
            rc, by_signal = self.wait_child()
            self.restore_tty()
            if self.stop_signal:
                self._recovery()
                raise SystemExit(128 + self.stop_signal)
            if self.pending and (rc or not self._confirm()):
                self._recovery()
                return (rc or 2) if rc >= 0 else 128 - rc
            cid, succ, meter = self.successor()
            if self.adapter:
                patch_meter(cid, {"closed": True}, env=self.env, create=False)
                follows = meter.get("handover_state") != "completed" and self.adapter.follows(
                    meter, self.clock())
                if not follows:
                    # A wake that no client has shown goes back (design/73, section 4 item 6).
                    self.adapter.give_back(self)
                if rc and not by_signal and self.adapter.unfollowed(meter):
                    self._term.err.write(self.adapter.unfollowed(meter))
                    return 128 - rc if rc < 0 else rc
                if meter.get("handover_state") != "completed":
                    if follows:
                        self.args = self.adapter.reopen(meter["session_id"], self.adapter.log, meter,
                                                      self.adapter.purpose, self.adapter.text)
                        continue
                    lost = self.adapter.reopened and (rc or self.adapter.unconfirmed(meter))
                    if self.adapter.signalled and self.adapter.purpose != "message" or lost:
                        self._term.err.write(self.adapter.failure(self.env))
                        return 128 - rc if rc < 0 else rc or (2 if lost else 0)
                if self.adapter.unconfirmed(meter):
                    if rc and not by_signal:
                        self._recovery()
                        return rc if rc >= 0 else 128 - rc
                    return refuse(self._term, "session", self.adapter.failure(self.env))
            elif (self.headless and rc == 0 and meter
                  and meter.get("handover_state") == "written_unspawned"
                  and meter.get("handover_error_launch_id") == self.launch_id):
                # A missing reply cannot establish whether the service started work.
                self._term.err.write(
                    "Could not confirm successor creation for %s. Handover kept at %s. "
                    "Check for an existing successor before retrying."
                    % (cid, meter.get("handover_path") or "the saved handover path"))
                return 2
            if not succ or not (rc == 0 or by_signal):
                return rc if rc >= 0 else 128 - rc
            ok, why = self.may_rotate(automatic=self.headless or bool(self.adapter), meter=meter)
            if self.adapter:
                if not ok:
                    return refuse(self._term, "session", why)
                try:
                    self.adapter.previous = meter.get("session_id")
                    self.args = self.adapter.seed(succ, meter["digest"])
                except (OSError, ValueError, KeyError) as exc:
                    return refuse(self._term, "session", "Auggie handover refused: %s" % exc)
                self.rotations.append(self.clock())
                continue
            if not ok:
                self._term.err.write("agentik session: not switching to %s: %s; resume it with:" % (succ, why))
                self._term.err.write("    %s" % self._attach_line(meter, succ, self.env))
                return rc if rc >= 0 else 0
            now_ts = self.clock()
            self.rotations.append(now_ts)
            self.pending = (cid, succ, meter)
            # The old launch record and the requested -r are not proof of attachment.
            self.launch_id = str(uuid.uuid4())
            self.pinned = succ
            hop_args = reusable + ["-r", succ]
            if self.headless:
                hop_args += ["-p", HEADLESS_HOP_PROMPT]
            else:
                succ_meter = read_meter(succ, env=self.env) or {}
                task = None if succ_meter.get("initial_prompt_consumed") else succ_meter.get("initial_prompt")
                if self.session_style:
                    hop_args += ["-p" if printing else "-i",
                                 _style_prompt(read, str(task) if task else None)]
                elif task:
                    hop_args += ["-i", str(task)]
            if delimiter:
                hop_args.append("--")
            launch = {"predecessor_cid": cid, "rotations": list(self.rotations)}
            if self.exec_reattach:
                launch["exec_successor"] = succ
            self._record_launch(launch)
            if self.exec_reattach:
                self._pending_exec = (self.agy_bin, [self.agy_bin] + hop_args)
                return 0
            self.args = hop_args

    @staticmethod
    def _attach_line(meter, succ, env=None):
        from .conversations_client import successor_attach_command
        ws = (meter or {}).get("workspace") or os.getcwd()
        return successor_attach_command(ws, succ, env=env)


def _has_flag(args, name):
    return any(a == name or a.startswith(name + "=") for a in args)


def _extract_flag_value(args, name):
    for i, arg in enumerate(args):
        if arg == name and i + 1 < len(args):
            return args[i + 1]
        if arg.startswith(name + "="):
            return arg.split("=", 1)[1]
    return None


def _has_explicit_prompt(claude_args):
    skip = False
    for arg in claude_args:
        if skip:
            skip = False
            continue
        if arg in ("-p", "--print"):
            return True
        if arg in _CLAUDE_VALUED_FLAGS:
            skip = True
            continue
        if arg.startswith("-") or any(arg.startswith(f + "=") for f in _CLAUDE_VALUED_FLAGS if f.startswith("--")):
            continue
        return True
    return False


def _split_session_run_args(host_args):
    if "--" in host_args:
        idx = host_args.index("--")
        return list(host_args[:idx]), list(host_args[idx + 1:])
    run_extra = []
    i = 0
    while i < len(host_args):
        word = host_args[i]
        if word in _SESSION_RUN_BARE:
            run_extra.append(word)
            i += 1
        elif word in _SESSION_RUN_VALUED:
            run_extra.append(word)
            if i + 1 < len(host_args):
                run_extra.append(host_args[i + 1])
                i += 2
            else:
                i += 1
        elif any(word.startswith(v + "=") for v in _SESSION_RUN_VALUED):
            run_extra.append(word)
            i += 1
        else:
            break
    return run_extra, list(host_args[i:])


def _build_claude_session_argv(sess_bin, claude_bin, host_args, profile=None, model=None,
                               prompt=None, park=False):
    if sess_bin:
        if profile is None and model is None and prompt is None and not park and "--" not in host_args:
            return [sess_bin, "run"] + list(host_args)
        run_extra, claude_extra = _split_session_run_args(host_args)
        run_flags = []
        if profile and not _has_flag(run_extra, "--profile"):
            run_flags.extend(["--profile", profile])
        run_flags.extend(run_extra)
        eff_profile = profile or _extract_flag_value(run_extra, "--profile")
        claude_flags = []
        if model and not _has_flag(claude_extra, "--model"):
            claude_flags.extend(["--model", model])
        claude_flags.extend(claude_extra)
        eff_prompt = prompt
        if eff_prompt is None and park and not _has_explicit_prompt(claude_extra):
            if eff_profile is None or eff_profile in ("orchestrator-opus", "orchestrator"):
                eff_prompt = CLAUDE_PARK_PROMPT
        if eff_prompt:
            claude_flags.append(eff_prompt)
        cmd_argv = [sess_bin, "run"] + run_flags
        if claude_flags:
            cmd_argv.append("--")
            cmd_argv.extend(claude_flags)
        return cmd_argv

    claude_flags = []
    if model and not _has_flag(host_args, "--model"):
        claude_flags.extend(["--model", model])
    claude_flags.extend(host_args)
    eff_prompt = prompt
    if eff_prompt is None and park and not _has_explicit_prompt(host_args):
        if profile is None or profile in ("orchestrator-opus", "orchestrator"):
            eff_prompt = CLAUDE_PARK_PROMPT
    if eff_prompt:
        claude_flags.append(eff_prompt)
    return [claude_bin] + claude_flags


def _run_host_passthrough(cmd_argv, env, exec_reattach=False, err=None, term_obj=None):
    err = err or sys.stderr
    t = term_obj or make_term(err=err, env=env)
    if exec_reattach:
        try:
            os.execvpe(cmd_argv[0], cmd_argv, dict(env))
        except OSError as exc:
            refuse(t, "session", "cannot start %s: %s" % (cmd_argv[0], exc), state="failed")
            return 127
    try:
        proc = subprocess.run(cmd_argv, env=dict(env))
    except OSError as exc:
        refuse(t, "session", "cannot start %s: %s" % (cmd_argv[0], exc), state="failed")
        return 127
    return proc.returncode if proc.returncode >= 0 else 128 - proc.returncode


# The first prompt of a run that names none, set by `agentik session run`. An older session
# sets none, and an older harness ignores it.
START_PROMPT = "AGENTIK_START_PROMPT"


def _names_no_work(args, host):
    """Whether the host's own arguments hold no prompt, resume no conversation and ask for no
    help or version text, so that the host would wait at an empty session."""
    told = PROMPT_OPTIONS | CONVERSATION_OPTIONS | PIN_BARE | {"--help", "-h", "--version"}
    words = iter(args)
    for arg in words:
        name, inline, _ = arg.partition("=")
        if arg == "--":
            return next(words, None) is None
        # A short option can carry its value, as in -rID.
        # Auggie's own `--session LOG` opens a conversation, in one word or in two.
        if (not arg.startswith("-") or name in told or arg[:2] in told
                or (host == "auggie" and arg.startswith("--session="))):
            return False
        if name in HOST_VALUED[host] and not inline:
            next(words, None)
    return True


def cmd_session(args, out, err):
    env = getattr(args, "_env", None)
    # No host sees the start prompt, and no successor: a handover has its own text.
    env = dict(os.environ if env is None else env)
    start = env.pop(START_PROMPT, None)
    t = term_from_args(args, out=out, err=err, env=env)
    host_args = list(args.agy_args or [])
    if host_args and host_args[0] == "--":
        host_args = host_args[1:]
    profile = str(getattr(args, "profile", None) or "").strip() or None
    model = str(getattr(args, "model", None) or "").strip() or None
    prompt = getattr(args, "prompt", None)
    if prompt is not None and not str(prompt):
        prompt = None
    park = bool(getattr(args, "park", False))

    try:
        cwd = os.getcwd()
    except OSError:
        cwd = "."
    prefs, _ = load_merged_preferences(cwd=cwd, env=env)
    try:
        resolved_host, _source = resolve_session_host(
            explicit_host=getattr(args, "driver", None) or getattr(args, "host", None),
            prefs=prefs,
            env=env,
            agy_opt=getattr(args, "agy", None),
        )
    except ValueError as exc:
        return refuse(t, "session", str(exc))

    spath = _search_path(env)
    exec_mode = bool(getattr(args, "exec_reattach", False))

    style = getattr(args, "session_style", None)
    if style is not None and (resolved_host != "agy" or exec_mode or args.headless):
        return refuse(t, "session", "session styles require supervised agy without --exec or --headless")

    source = getattr(args, "handover", None)
    if source and resolved_host != "auggie":
        return refuse(t, "session", "--handover requires --host auggie")
    reopen = getattr(args, "reopen", None)
    if reopen is not None and resolved_host != "auggie":
        return refuse(t, "session", "--reopen requires --host auggie")
    if reopen is not None and (prompt or source or exec_mode or args.headless):
        return refuse(t, "session", "--reopen takes no prompt, --handover, --exec or --headless")
    if not (start and start.strip() and resolved_host in HOST_VALUED and not source and reopen is None
            and not args.headless and getattr(args, "prompt", None) is None
            and _names_no_work(host_args, resolved_host)):
        start = None
    if resolved_host == "claude":
        sess_bin = env.get("AGENTIK_SESSION_BIN") or shutil.which("agentik-session", path=spath)
        claude_bin = env.get("CLAUDE_BIN") or shutil.which("claude", path=spath) or "claude"
        cmd_argv = _build_claude_session_argv(
            sess_bin,
            claude_bin,
            host_args,
            profile=profile,
            model=model,
            prompt=prompt,
            park=park,
        )
        return _run_host_passthrough(cmd_argv, env=env, exec_reattach=exec_mode, err=err, term_obj=t)

    if resolved_host == "auggie":
        auggie_bin = env.get("AUGGIE_BIN") or shutil.which("auggie", path=spath) or "auggie"
        auggie_args = []
        if model and not _has_flag(host_args, "--model"):
            auggie_args.extend(["--model", model])
        auggie_args.extend(host_args)
        from .hooks import has_charter
        from .auggie_session import AuggieAdapter, interrupted
        wake_bin = env.get("AGENTIK_SESSION_BIN") or shutil.which("agentik-session", path=spath)
        before = interrupted(cwd, env, t, reopen, wake_bin)
        if not (args.auto_rotate or source or reopen is not None or has_charter(resolve_clean_workspace([cwd], env))):
            if prompt:
                auggie_args.append(prompt)
            return _run_host_passthrough([auggie_bin] + auggie_args, env=env,
                                         exec_reattach=exec_mode, err=err, term_obj=t)
        prompt = prompt or start
        if exec_mode or args.headless or (source and prompt):
            return refuse(t, "session", "supervised Auggie needs one interactive prompt and no --exec")
        try:
            adapter = AuggieAdapter(auggie_args, allow_prompt=not (source or prompt or reopen is not None))
        except ValueError as exc:
            return refuse(t, "session", str(exc))
        # Session's own command judges a waiting message, under the profile of this launch.
        adapter.session_bin = wake_bin
        adapter.profile = profile
        if reopen is not None:
            try:
                auggie_args = adapter.take_up(reopen, cwd, env, before)
            except ValueError as exc:
                return refuse(t, "session", "Auggie conversation refused: %s" % exc)
        elif source:
            try:
                auggie_args = adapter.seed(os.path.abspath(source))
            except (OSError, ValueError) as exc:
                return refuse(t, "session", "Auggie handover refused: %s" % exc)
        elif prompt:
            auggie_args = auggie_args + [prompt]
        return _supervised(args, auggie_args, auggie_bin, prefs, env, out, err, t, adapter)

    agy_bin = getattr(args, "agy", None) or env.get("AGY_BIN") or shutil.which("agy", path=spath) or "agy"
    agy_host_args = []
    if model and not _has_flag(host_args, "--model"):
        agy_host_args.extend(["--model", model])
    agy_host_args.extend(host_args)
    if start:
        prompt = start
        if host_args[-1:] == ["--"]:        # -i is no option after the host's own delimiter
            agy_host_args.pop()
    if prompt:
        agy_host_args.extend(["-i", prompt])
    return _supervised(args, agy_host_args, agy_bin, prefs, env, out, err, t, session_style=style)


def _supervised(args, agy_host_args, agy_bin, prefs, env, out, err, t, adapter=None, session_style=None):
    ctx = prefs.get("context") or {}
    auto = bool(adapter or args.auto_rotate or ctx.get("auto_rotate_tui", False))
    tty_fd = sys.stdin.fileno() if hasattr(sys.stdin, "fileno") else None
    try:
        if tty_fd is not None and not os.isatty(tty_fd):
            tty_fd = None
    except (OSError, ValueError):
        tty_fd = None
    if args.headless and tty_fd is not None and not agy_host_args:
        return refuse(
            t,
            "session",
            "--headless needs host print-mode flags",
            fix="agentik harness session --headless -- -p 'Run Next act'",
        )
    sup = SessionSupervisor(
        agy_host_args,
        agy_bin=agy_bin,
        env=env,
        auto_rotate=auto,
        headless=args.headless,
        exec_reattach=bool(getattr(args, "exec_reattach", False)),
        adapter=adapter,
        session_style=session_style,
        quiet_seconds=args.quiet_seconds if args.quiet_seconds is not None
        else ctx.get("auto_rotate_quiet_seconds", 30),
        floor_seconds=ctx.get("min_rotation_floor_seconds", 600),
        max_rotations=args.max_rotations if args.max_rotations is not None
        else ctx.get("max_rotations_24h", 12),
        tty_fd=tty_fd,
        out=out,
        err=err,
    )
    return sup.run()
