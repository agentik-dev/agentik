"""`agentik harness exec`: host-configurable single-run wrapper for shell scripts."""

import json
import math
import os
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import unicodedata
import uuid

from . import drivers
from .band import state_dir
from .session_loop import _search_path, resolve_session_host
from .term_io import refuse, term_from_args
from .yaml_lite import HOST_CONFIG_CHOICES, load_merged_preferences
from agentik_core.external_target import (
    ExternalTargetError,
    resolve_external_target,
    verify_external_clean,
)

__all__ = [
    "EXEC_SCHEMA",
    "LANE_CHOICES",
    "RUN_SCHEMA",
    "cmd_exec",
    "default_label",
    "resolve_lane",
    "resolve_parent_sid",
    "resolve_repo",
    "resolve_script",
    "runs_dir",
]

RUN_SCHEMA = "agentik.harness.run/1"
EXEC_SCHEMA = "agentik.harness.exec/1"
LANE_CHOICES = ("subscription", "api", "local")
# Command-line clients with no api or local mode: --host <one> off the
# subscription lane is refused, never run as another host.
SUBSCRIPTION_ONLY_HOSTS = ("agy", "auggie")
DEFAULT_API_PROFILE = "review"
DEFAULT_API_BUDGET_USD = 1.0
LABEL_MAX_CHARS = 48

_PARENT_SID_VARS = (
    "AGENTIK_PARENT_SID",
    "AGENTIK_SESSION_ID",
    "CLAUDE_CODE_SESSION_ID",
    "ANTIGRAVITY_CONVERSATION_ID",
    "AUGMENT_SESSION_ID",
    "AUGGIE_SESSION_ID",
)
_SHELL_PROGS = frozenset({"sh", "bash", "zsh", "dash", "ksh"})
_SHELL_VALUED = frozenset({"-o", "+o"})


def _utc_iso(ts=None):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def _new_run_id(now=None):
    ts = time.time() if now is None else float(now)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(ts))
    usec = int((ts % 1.0) * 1000000)
    return "exec-%s-%06d-%s" % (stamp, usec, uuid.uuid4().hex[:4])


def runs_dir(env=None):
    """Return `$XDG_STATE_HOME/agentik-harness/runs` (never created here)."""
    return os.path.join(state_dir(env), "runs")


def resolve_lane(explicit_lane=None, env=None):
    """Resolve execution lane as `--lane` > `$AGENTIK_LANE` > `subscription`."""
    env = os.environ if env is None else env
    if explicit_lane is not None:
        raw = str(explicit_lane).strip().lower()
        if raw not in LANE_CHOICES:
            raise ValueError(
                "invalid --lane %r (expected subscription, api, or local)" % explicit_lane
            )
        return raw, "flag"
    env_lane = str(env.get("AGENTIK_LANE") or "").strip().lower()
    if env_lane:
        if env_lane not in LANE_CHOICES:
            raise ValueError(
                "invalid $AGENTIK_LANE=%r (expected subscription, api, or local)"
                % env.get("AGENTIK_LANE")
            )
        return env_lane, "env"
    return "subscription", "default"


def resolve_parent_sid(env=None):
    """Resolve parent session id across Agentik, Claude Code, and Antigravity env vars."""
    env = os.environ if env is None else env
    for name in _PARENT_SID_VARS:
        val = str(env.get(name) or "").strip()
        if val:
            return val
    return None


def _script_from_cmd(command):
    """Extract script or `make <target>` name from a `ps` command line, else None."""
    words = (command or "").split()
    if not words:
        return None
    raw0 = words[0]
    if raw0.startswith("-"):
        return None
    prog = os.path.basename(raw0)
    if prog.endswith(".sh") or prog.endswith(".py"):
        return prog
    if prog in ("make", "gmake"):
        target = None
        i = 1
        while i < len(words):
            w = words[i]
            if w in ("-C", "-f", "-I", "-o", "-W"):
                i += 2
                continue
            if w.startswith("-") or "=" in w:
                i += 1
                continue
            target = w
            break
        return ("make %s" % target) if target else "make"
    if prog in _SHELL_PROGS:
        i = 1
        while i < len(words):
            w = words[i]
            if w in _SHELL_VALUED:
                i += 2
                continue
            if w in ("-c", "-lc", "-ic"):
                if i + 1 < len(words):
                    return _script_from_cmd(" ".join(words[i + 1:]))
                return None
            if w.startswith("-") or w.startswith("+"):
                i += 1
                continue
            return os.path.basename(w)
        return None
    return None


def resolve_script(env=None, ppid=None):
    """Resolve launching script from `$AGENTIK_SCRIPT` or parent process ancestry."""
    env = os.environ if env is None else env
    explicit = str(env.get("AGENTIK_SCRIPT") or "").strip()
    if explicit:
        return explicit
    cur = os.getppid() if ppid is None else ppid
    for _ in range(5):
        if not isinstance(cur, int) or cur <= 1:
            break
        try:
            proc = subprocess.run(
                ["ps", "-o", "ppid=,command=", "-p", str(cur)],
                capture_output=True,
                text=True,
                timeout=1.0,
            )
        except (OSError, subprocess.SubprocessError):
            break
        if proc.returncode != 0:
            break
        line = proc.stdout.strip()
        if not line:
            break
        parts = line.split(None, 1)
        if not parts or not parts[0].isdigit():
            break
        next_pid = int(parts[0])
        cmd = parts[1] if len(parts) > 1 else ""
        found = _script_from_cmd(cmd)
        if found:
            return found
        if next_pid == cur:
            break
        cur = next_pid
    return None


def default_label(explicit_label, script, prompt):
    """Return `--label`, else `script`, else a collapsed truncated prompt summary."""
    if explicit_label is not None and str(explicit_label).strip():
        return " ".join(str(explicit_label).split())
    if script:
        return script
    collapsed = " ".join(str(prompt or "").split())
    if len(collapsed) <= LABEL_MAX_CHARS:
        return collapsed or "exec"
    return collapsed[: LABEL_MAX_CHARS - 3].rstrip() + "..."


def resolve_repo(cwd):
    """Return git top-level directory for `cwd` (`git rev-parse --show-toplevel`), else None."""
    clean_env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")
    }
    try:
        proc = subprocess.run(
            ["git", "-C", cwd, "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            env=clean_env,
            timeout=2.0,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    top = proc.stdout.strip()
    return os.path.abspath(top) if top else None


def _write_run_record(path, record):
    parent = os.path.dirname(path)
    os.makedirs(parent, mode=0o700, exist_ok=True)
    with _suppress_oserror():
        os.chmod(parent, 0o700)
    tmp = os.path.join(parent, ".%s.tmp.%d" % (os.path.basename(path), os.getpid()))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(record, fh, indent=2)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        with _suppress_oserror():
            os.unlink(tmp)
        raise


class _suppress_oserror(object):
    def __enter__(self):
        return self

    def __exit__(self, exc_type, _exc, _tb):
        return exc_type is not None and issubclass(exc_type, OSError)


def _find_binary(name, env, explicit=None):
    if explicit:
        return explicit
    spath = _search_path(env)
    found = shutil.which(name, path=spath)
    if found:
        return found
    home = env.get("HOME") or os.path.expanduser("~")
    if home:
        cand = os.path.join(home, ".local", "bin", name)
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


def _figure(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _parse_json_tail(text):
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        doc = json.loads(raw)
        if isinstance(doc, dict):
            return doc
    except ValueError:
        pass
    for line in reversed(raw.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                doc = json.loads(line)
                if isinstance(doc, dict):
                    return doc
            except ValueError:
                continue
    return None


def _extract_cost(doc):
    if not isinstance(doc, dict):
        return None
    for key in ("total_cost_usd", "cost_usd", "spent_usd"):
        fig = _figure(doc.get(key))
        if fig is not None:
            return fig
    shards = doc.get("shards")
    if isinstance(shards, list):
        total = 0.0
        seen = False
        for shard in shards:
            if isinstance(shard, dict):
                fig = _figure(shard.get("cost_usd"))
                if fig is not None:
                    total += fig
                    seen = True
        if seen:
            return round(total, 6)
    return None


def _extract_api_details(text):
    doc = _parse_json_tail(text)
    if not doc:
        return None, None, None, []
    cost_usd = _extract_cost(doc)
    model = None
    refusals = []
    shards = doc.get("shards")
    if isinstance(shards, list):
        for shard in shards:
            if not isinstance(shard, dict):
                continue
            if model is None and isinstance(shard.get("model"), str) and shard["model"].strip():
                model = shard["model"].strip()
            state = shard.get("state")
            reason = shard.get("reason")
            if (state and state != "ok") or reason:
                refusals.append({
                    "label": shard.get("label"),
                    "state": state,
                    "reason": reason,
                })
    return doc, cost_usd, model, refusals


def _build_dispatch(
    lane,
    host,
    prompt,
    cwd,
    model,
    profile,
    budget_usd,
    parent_sid,
    env,
    append_system_prompt=None,
):
    child_env = dict(env)
    if child_env.get("AGENTIK_AUGGIE_LAUNCH"):
        # Keep the parent id for accounting, never its interactive launch binding.
        for name in ("AGENTIK_AUGGIE_LAUNCH", "AGENTIK_LAUNCH_ID", "AGENTIK_SUPERVISOR_PID",
                     "AGENTIK_INTERACTIVE_WRAPPER", "AUGMENT_SESSION_ID", "AUGGIE_SESSION_ID"):
            child_env.pop(name, None)
    if parent_sid:
        child_env["AGENTIK_PARENT_SID"] = parent_sid
    env_overrides = {}
    if parent_sid:
        env_overrides["AGENTIK_PARENT_SID"] = parent_sid

    if lane == "api":
        agents_bin = _find_binary(
            "agentik-agents", env, explicit=env.get("AGENTIK_AGENTS_BIN")
        ) or "agentik-agents"
        eff_profile = profile or DEFAULT_API_PROFILE
        eff_budget = budget_usd if budget_usd is not None else DEFAULT_API_BUDGET_USD
        cmd_argv = [
            agents_bin,
            "fanout",
            "--profile",
            eff_profile,
            "--budget-usd",
            ("%g" % eff_budget),
            "--add-dir",
            cwd,
            "--yes",
            "--json",
        ]
        if append_system_prompt:
            cmd_argv.extend(["--append-system-prompt", append_system_prompt])
        cmd_argv.extend(["--", prompt])
        return cmd_argv, child_env, env_overrides

    if lane == "local":
        for cred_var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
            child_env.pop(cred_var, None)
        listen = env.get("AGENTROUTE_LISTEN") or "127.0.0.1:8787"
        base_url = env.get("ANTHROPIC_BASE_URL") or ("http://%s" % listen)
        local_env = {
            "ANTHROPIC_BASE_URL": base_url,
            "CLAUDE_CODE_ATTRIBUTION_HEADER": "0",
            "CLAUDE_CODE_ALWAYS_ENABLE_EFFORT": "1",
            "API_TIMEOUT_MS": str(env.get("API_TIMEOUT_MS") or "1800000"),
        }
        child_env.update(local_env)
        env_overrides.update(local_env)

        agents_bin = _find_binary("agentik-agents", env, explicit=env.get("AGENTIK_AGENTS_BIN"))
        if agents_bin:
            cmd_argv = [agents_bin, "local", "-p", prompt]
        else:
            claude_bin = _find_binary("claude", env, explicit=env.get("CLAUDE_BIN")) or "claude"
            cmd_argv = [claude_bin, "-p", prompt]
        if model:
            cmd_argv.extend(["--model", model])
        if append_system_prompt:
            cmd_argv.extend(["--append-system-prompt", append_system_prompt])
        return cmd_argv, child_env, env_overrides

    # Subscription lane
    eff_role = env.get("AGENTIK_ROLE") if env.get("AGENTIK_ROLE") in ("worker", "service") else "worker"
    if host in drivers.DRIVERS:
        child_env = drivers.apply_contract(drivers.Contract(host, None, eff_role), child_env)
    if host == "claude":
        claude_bin = _find_binary("claude", env, explicit=env.get("CLAUDE_BIN")) or "claude"
        cmd_argv = [claude_bin, "-p", prompt]
        if model:
            cmd_argv.extend(["--model", model])
        if append_system_prompt:
            cmd_argv.extend(["--append-system-prompt", append_system_prompt])
        return cmd_argv, child_env, env_overrides

    if host == "auggie":
        auggie_bin = _find_binary("auggie", env, explicit=env.get("AUGGIE_BIN")) or "auggie"
        cmd_argv = [auggie_bin, "--print", prompt]
        if model:
            cmd_argv.extend(["--model", model])
        if append_system_prompt:
            cmd_argv.extend(["--append-system-prompt", append_system_prompt])
        return cmd_argv, child_env, env_overrides

    agy_bin = _find_binary("agy", env, explicit=env.get("AGY_BIN")) or "agy"
    cmd_argv = [agy_bin, "-p", prompt]
    if model:
        cmd_argv.extend(["-m", model])
    if append_system_prompt:
        cmd_argv.extend(["--append-system-prompt", append_system_prompt])
    return cmd_argv, child_env, env_overrides


_BASH_ESCAPES = {"\\": "\\\\", "'": "\\'", "\n": "\\n", "\t": "\\t", "\r": "\\r"}


def _shell_word(text):
    """`shlex.quote`, or bash's `$'...'` where the text holds a character the terminal layer
    strips or breaks on (row hw1 n8; review 1 F1): a C0 or C1 control, a line or paragraph
    separator, a direction or zero-width control (Unicode categories Cc, Cf, Zl and Zp).

    The refusal card prints a `fix` line on one line, so such a character would be flattened or
    dropped and the command printed would not carry the same prompt. Past ASCII the character
    goes as its UTF-8 bytes in `\\xHH` form, which bash 3.2 and zsh read alike.
    """
    if not any(_unprintable(ch) for ch in text):
        return shlex.quote(text)
    parts = []
    for ch in text:
        if ch in _BASH_ESCAPES:
            parts.append(_BASH_ESCAPES[ch])
        elif _unprintable(ch):
            parts.append("".join("\\x%02x" % byte for byte in bytearray(ch.encode("utf-8"))))
        else:
            parts.append(ch)
    return "$'%s'" % "".join(parts)


def _unprintable(ch):
    return unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp")


def _emit_refusal(message, remedy=None, as_json=False, out=None, err=None, term_obj=None):
    if term_obj is not None:
        refuse(term_obj, "exec", message, fix=remedy or "")
        if as_json:
            term_obj.json({
                "schema": EXEC_SCHEMA,
                "ok": False,
                "error": message,
                "remedy": remedy,
            })
        return 2
    if err is not None:
        err.write("exec: %s\n" % message)
        if remedy:
            err.write("    %s\n" % remedy)
    if as_json and out is not None:
        out.write(json.dumps({
            "schema": EXEC_SCHEMA,
            "ok": False,
            "error": message,
            "remedy": remedy,
        }) + "\n")
    return 2


def _pump_stream(stream, logf, log_lock, chunks, mirror_stream=None):
    try:
        while True:
            data = stream.read(4096)
            if not data:
                break
            text = data.decode("utf-8", errors="replace")
            chunks.append(text)
            with log_lock:
                logf.write(data)
                logf.flush()
            if mirror_stream is not None:
                mirror_stream.write(text)
                mirror_stream.flush()
    finally:
        with _suppress_oserror():
            stream.close()


def _format_api_human(doc, stdout_text, refusals):
    if not doc:
        return stdout_text
    lines = []
    shards = doc.get("shards") if isinstance(doc.get("shards"), list) else []
    for shard in shards:
        if not isinstance(shard, dict):
            continue
        label = shard.get("label") or "shard"
        state = shard.get("state") or "unknown"
        cost = _figure(shard.get("cost_usd"))
        cost_part = (" $%.4f" % cost) if cost is not None else ""
        reason = shard.get("reason")
        reason_part = (" (%s)" % reason) if reason else ""
        lines.append("%s: %s%s%s" % (label, state, cost_part, reason_part))
    if not lines:
        for ref in refusals:
            lines.append("%s: %s (%s)" % (
                ref.get("label") or "shard",
                ref.get("state") or "failed",
                ref.get("reason") or "refused",
            ))
    if not lines:
        return stdout_text
    return "\n".join(lines) + "\n"


def _install_signal_handlers(proc_ref, sig_state):
    if threading.current_thread() is not threading.main_thread():
        return {}
    previous = {}

    def on_signal(signum, _frame):
        sig_state["signum"] = int(signum)
        proc = proc_ref[0]
        if proc is None or proc.poll() is not None:
            return
        with _suppress_oserror():
            proc.send_signal(signum)

        def escalate():
            for sig in (signal.SIGTERM, signal.SIGKILL):
                time.sleep(2.0)
                if proc.poll() is not None:
                    return
                with _suppress_oserror():
                    proc.send_signal(sig)

        threading.Thread(target=escalate, daemon=True).start()

    for sig in (signal.SIGINT, signal.SIGTERM):
        previous[sig] = signal.signal(sig, on_signal)
    return previous


def cmd_exec(args, out, err):
    env = getattr(args, "_env", None)
    env = os.environ if env is None else env
    t = term_from_args(args, out=out, err=err, env=env)
    as_json = bool(getattr(args, "json", False))
    dry_run = bool(getattr(args, "dry_run", False))
    if getattr(args, "plain", False) and as_json:
        return refuse(t, "exec", "--json and --plain name two surfaces: give one")

    words = list(getattr(args, "prompt_words", None) or [])
    if words and words[0] == "--":
        words = words[1:]
    prompt = " ".join(words).strip() if len(words) > 1 else (words[0].strip() if words else "")
    if not prompt:
        return _emit_refusal(
            "missing prompt; pass -- <prompt>",
            remedy='agentik harness exec -- "summarize the diff"',
            as_json=as_json,
            out=out,
            err=err,
            term_obj=t,
        )

    cwd_arg = getattr(args, "cwd", None)
    if cwd_arg:
        cwd = os.path.abspath(os.path.expanduser(cwd_arg))
        if not os.path.isdir(cwd):
            return _emit_refusal(
                "cwd does not exist or is not a directory: %s" % cwd,
                as_json=as_json,
                out=out,
                err=err,
                term_obj=t,
            )
    else:
        try:
            cwd = os.path.abspath(os.getcwd())
        except OSError as exc:
            return _emit_refusal(
                "cannot resolve current working directory: %s" % exc,
                as_json=as_json,
                out=out,
                err=err,
                term_obj=t,
            )

    try:
        lane, lane_source = resolve_lane(getattr(args, "lane", None), env=env)
    except ValueError as exc:
        return _emit_refusal(str(exc), as_json=as_json, out=out, err=err, term_obj=t)

    budget_usd = getattr(args, "budget_usd", None)
    if budget_usd is not None:
        if not math.isfinite(budget_usd) or budget_usd <= 0:
            return _emit_refusal(
                "--budget-usd must be a positive finite number",
                as_json=as_json,
                out=out,
                err=err,
                term_obj=t,
            )

    profile = getattr(args, "profile", None)
    if profile is not None and not str(profile).strip():
        return _emit_refusal(
            "--profile must not be empty",
            as_json=as_json,
            out=out,
            err=err,
            term_obj=t,
        )

    prefs, _ = load_merged_preferences(cwd=cwd, env=env)
    explicit_host = getattr(args, "driver", None) or getattr(args, "host", None)
    if lane != "subscription" and explicit_host in SUBSCRIPTION_ONLY_HOSTS:
        return _emit_refusal(
            "%s runs on the subscription lane only (cannot use --lane %s)" % (explicit_host, lane),
            remedy="agentik harness exec --host %s --lane subscription -- %s"
            % (explicit_host, _shell_word(prompt)),
            as_json=as_json,
            out=out,
            err=err,
            term_obj=t,
        )
    if lane == "subscription":
        try:
            host, host_source = resolve_session_host(
                explicit_host=explicit_host,
                prefs=prefs,
                env=env,
            )
        except ValueError as exc:
            return _emit_refusal(str(exc), as_json=as_json, out=out, err=err, term_obj=t)
        if host not in ("claude", "agy", "auggie"):
            return _emit_refusal(
                "subscription lane supports claude, agy or auggie (resolved host: %s)" % host,
                remedy="agentik harness exec --host claude -- %s" % _shell_word(prompt),
                as_json=as_json,
                out=out,
                err=err,
                term_obj=t,
            )
    elif lane == "local":
        if explicit_host and explicit_host not in ("auto", "claude"):
            return _emit_refusal(
                "local lane runs via claude (cannot use --host %s)" % explicit_host,
                as_json=as_json,
                out=out,
                err=err,
                term_obj=t,
            )
        host = "claude"
        host_source = "lane"
    else:
        if explicit_host and explicit_host not in HOST_CONFIG_CHOICES:
            return _emit_refusal(
                "invalid --host %r" % explicit_host,
                as_json=as_json,
                out=out,
                err=err,
                term_obj=t,
            )
        host = "api"
        host_source = "lane"

    model = getattr(args, "model", None)
    if model is not None:
        model = model.strip() or None
    parent_sid = resolve_parent_sid(env=env)
    script = resolve_script(env=env)
    label = default_label(getattr(args, "label", None), script, prompt)
    repo = resolve_repo(cwd)
    try:
        ext_target = resolve_external_target(cwd, env=env)
    except ExternalTargetError as exc:
        return _emit_refusal(str(exc), as_json=as_json, out=out, err=err, term_obj=t)

    append_system_prompt = None
    if ext_target is not None:
        try:
            clean_res = verify_external_clean(cwd, env=env)
        except ExternalTargetError as exc:
            return _emit_refusal(str(exc), as_json=as_json, out=out, err=err, term_obj=t)
        if not clean_res.clean:
            return _emit_refusal(
                "external target %r is not clean: found suite/augment files: %s"
                % (ext_target.name, ", ".join(clean_res.offending_paths)),
                as_json=as_json,
                out=out,
                err=err,
                term_obj=t,
            )
        if ext_target.prompt_text:
            append_system_prompt = ext_target.prompt_text

    eff_profile = (profile.strip() if profile else DEFAULT_API_PROFILE) if lane == "api" else None
    eff_budget = (
        (budget_usd if budget_usd is not None else DEFAULT_API_BUDGET_USD)
        if lane == "api"
        else None
    )

    cmd_argv, child_env, env_overrides = _build_dispatch(
        lane=lane,
        host=host,
        prompt=prompt,
        cwd=cwd,
        model=model,
        profile=eff_profile,
        budget_usd=eff_budget,
        parent_sid=parent_sid,
        env=env,
        append_system_prompt=append_system_prompt,
    )

    if dry_run:
        plan = {
            "schema": EXEC_SCHEMA,
            "ok": True,
            "dry_run": True,
            "host": host,
            "host_source": host_source,
            "lane": lane,
            "lane_source": lane_source,
            "label": label,
            "script": script,
            "cwd": cwd,
            "repo": repo,
            "model": model,
            "profile": eff_profile,
            "budget_usd": eff_budget,
            "parent_sid": parent_sid,
            "command": cmd_argv,
            "env_overrides": env_overrides,
        }
        if ext_target is not None:
            plan["external_target"] = {
                "name": ext_target.name,
                "product_root": ext_target.product_root,
                "target_dir": ext_target.target_dir,
                "prompt_path": ext_target.prompt_path,
            }
        if as_json:
            t.json(plan)
        else:
            t.out.write("host: %s (%s)" % (host, host_source))
            t.out.write("lane: %s (%s)" % (lane, lane_source))
            t.out.write("label: %s" % label)
            t.out.write("cwd: %s" % cwd)
            if repo:
                t.out.write("repo: %s" % repo)
            if ext_target is not None:
                t.out.write("external_target: %s (%s)" % (ext_target.name, ext_target.target_dir))
            if parent_sid:
                t.out.write("parent_sid: %s" % parent_sid)
            t.out.write("command: %s" % " ".join(shlex.quote(a) for a in cmd_argv))
        return 0

    run_id = _new_run_id()
    rdir = runs_dir(env)
    os.makedirs(rdir, mode=0o700, exist_ok=True)
    record_path = os.path.join(rdir, "%s.json" % run_id)
    log_path = os.path.join(rdir, "%s.log" % run_id)
    started_at = _utc_iso()

    record = {
        "schema": RUN_SCHEMA,
        "run_id": run_id,
        "pid": None,
        "ppid": os.getpid(),
        "script": script,
        "label": label,
        "cwd": cwd,
        "repo": repo,
        "host": host,
        "lane": lane,
        "model": model,
        "parent_sid": parent_sid,
        "log_path": log_path,
        "started_at": started_at,
        "ended_at": None,
        "state": "running",
        "exit_code": None,
        "cost_usd": None,
    }

    log_fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    log_lock = threading.Lock()
    proc_ref = [None]
    sig_state = {"signum": None}
    previous_signals = {}
    stdout_chunks = []
    stderr_chunks = []
    exit_code = 1
    api_doc = None
    refusals = []

    try:
        with os.fdopen(log_fd, "wb") as logf:
            try:
                proc = subprocess.Popen(
                    cmd_argv,
                    cwd=cwd,
                    env=child_env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            except FileNotFoundError:
                msg = "command not found: %s" % cmd_argv[0]
                logf.write(("exec: %s\n" % msg).encode("utf-8"))
                exit_code = 127
                if not as_json:
                    refuse(t, "exec", msg, state="failed")
            except PermissionError:
                msg = "permission denied: %s" % cmd_argv[0]
                logf.write(("exec: %s\n" % msg).encode("utf-8"))
                exit_code = 126
                if not as_json:
                    refuse(t, "exec", msg, state="failed")
            except OSError as exc:
                msg = "cannot start %s: %s" % (cmd_argv[0], exc)
                logf.write(("exec: %s\n" % msg).encode("utf-8"))
                exit_code = 127
                if not as_json:
                    refuse(t, "exec", msg, state="failed")
            else:
                proc_ref[0] = proc
                record["pid"] = proc.pid
                _write_run_record(record_path, record)
                previous_signals = _install_signal_handlers(proc_ref, sig_state)

                mirror_out = None if (as_json or lane == "api") else out
                mirror_err = None if as_json else err
                t_out = threading.Thread(
                    target=_pump_stream,
                    args=(proc.stdout, logf, log_lock, stdout_chunks, mirror_out),
                )
                t_err = threading.Thread(
                    target=_pump_stream,
                    args=(proc.stderr, logf, log_lock, stderr_chunks, mirror_err),
                )
                t_out.start()
                t_err.start()
                raw_rc = proc.wait()
                t_out.join()
                t_err.join()

                if raw_rc < 0:
                    exit_code = 128 + (-raw_rc)
                elif sig_state["signum"] is not None and raw_rc == 0:
                    exit_code = 128 + sig_state["signum"]
                else:
                    exit_code = int(raw_rc)
    finally:
        for sig, handler in previous_signals.items():
            signal.signal(sig, handler)

        stdout_text = "".join(stdout_chunks)
        stderr_text = "".join(stderr_chunks)
        cost_usd = None
        if lane == "api":
            api_doc, cost_usd, detected_model, refusals = _extract_api_details(stdout_text)
            if record["model"] is None and detected_model:
                record["model"] = detected_model
        else:
            parsed = _parse_json_tail(stdout_text)
            if parsed:
                cost_usd = _extract_cost(parsed)

        record["ended_at"] = _utc_iso()
        record["exit_code"] = exit_code
        record["state"] = "done" if exit_code == 0 else "failed"
        record["cost_usd"] = cost_usd
        _write_run_record(record_path, record)

    if as_json:
        envelope = dict(record)
        envelope["schema"] = EXEC_SCHEMA
        envelope["ok"] = exit_code == 0
        envelope["output"] = stdout_text
        if stderr_text:
            envelope["stderr"] = stderr_text
        if refusals:
            envelope["refusals"] = refusals
        if api_doc is not None:
            envelope["fanout"] = api_doc
        t.json(envelope)
    elif lane == "api":
        rendered = _format_api_human(api_doc, stdout_text, refusals)
        if rendered:
            t.out.put(rendered)

    return exit_code
