"""Lifecycle hook handlers for Antigravity (`agy`) and Augment Code (`auggie`).

Antigravity (`--host agy`, camelCase `hooks.md` contract):
- Always reads JSON from `stdin` and writes JSON to `stdout` with exit 0.
- `PreToolUse` denies unsafe or gated calls via `{"decision": "deny", "reason": "..."}`.
- `SessionStart` and `PreInvocation` render a zero-token inline status banner via
  `injectSteps[].systemMessage.metadata.user_markdown`, adding a model `systemMessage`
  only when the pacing band or context mark transitions into action.

Auggie (`--host auggie`, `settings.json` hook contract):
- `SessionStart`, `PromptSubmit`, and `Stop` render the unified single-line status
  bar into top-level `systemMessage` (shown directly to the user in zero model tokens),
  appending `hookSpecificOutput.additionalContext` only at `CHECKPOINT` or `RESPAWN`.
  In a supervised session with automatic handover on, the next `PostToolUse` asks for the handover
  too, once. Where `context.auggie_reopen_idle` is on as well, `RESPAWN` is said there alone; where it
  is off, each later prompt repeats the request. A `Stop` blocks nothing, since Auggie ignores that.
  `UserPromptSubmit`, the name an older `sync` registered, is taken as `PromptSubmit`.
- `PreToolUse` blocks edit-gated paths (`DECISIONS.md`, `CLAUDE.md`, `AGENTS.md`) and
  configured `command_guards`.

On both hosts a `PreToolUse` hook that reaches its own deadline, half a second inside the timeout
the host was given, denies the call in the host's form and says the reason on `stderr` too. Auggie's
then exits 2. Antigravity's exits 0, since a non-zero hook exit fails open there.
"""

import json
import math
import os
import re
import shlex
import sys
import time

from . import agy_banner, drivers, guardproc, pretool
from .band import (
    collect_band_snapshot,
    extract_agy_pid,
    extract_launch_id,
    extract_parent_cid,
    format_band_markdown,
    format_meter,
    handover_unattached_minutes,
    is_interactive_wrapper,
    meter_number,
    meter_roster,
    meter_text,
    modify_meter,
    parse_iso_epoch,
    patch_meter,
    read_meter,
    resolve_agy_next_move,
    resolve_hook_workspace as _resolve_hook_workspace,
    session_dir,
    transcript_parent_cid,
    valid_conversation_id,
)
from .conversations_client import (
    agy_resume_line,
    build_handover_prompt,
    ephemeral_handover_path,
    successor_attach_command,
)
from .decisions_bridge import is_gated_path
from .paths import resolve_launcher_cmd
from .session_loop import bind_launch
from .statusline import statusline_with_state
from .vocabulary import check_text, discover_vocabulary, load_vocabulary_spec
from .yaml_lite import load_merged_preferences, preferences_or_defaults, safe_getcwd

__all__ = [
    "build_handover_instruction",
    "cmd_hook",
    "evaluate_stop_handover",
    "handle_auggie_hook_event",
    "handle_hook_event",
    "resolve_handover_target",
    "swarm_names",
]

OWNER_DOC_NAMES = frozenset({"OPEN-QUESTIONS.md", "HANDOFF.md", "NICE_TO_HAVE.md", "README.md"})
_CHARTER_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-(\d+)(?:-([A-Za-z0-9_.-]+))?\.md$")
_SUITE_RUNNER_RE = re.compile(
    r"^\s*(?:make\s+(?:check|test)\b|pytest\b|python3?\s+-m\s+(?:pytest|unittest)\b|go\s+test\b)"
)
READ_GUARD_BYTES = 64 * 1024
READ_GUARD_LINES = 250
HANDOVER_LATCH = "handover.latch"
# Keep normal permission handling for read_file. The general hooks guide says
# that ask respects saved approvals.
PASS_THROUGH = {"decision": "ask"}
# With swarm, agy 1.5.27 prompted on every ask or refused it headlessly.
# That suggests there is no static permission resource for these calls.
SWARM_ALLOW = {"decision": "allow"}


def _hook_contract(resolved, payload, env=None):
    """Derive the normalized `(driver, session_id, role)` hook contract safely."""
    try:
        return drivers.contract_for_hook(resolved, payload, env=env)
    except drivers.ContractError:
        return drivers.Contract(resolved, None, None)


def _save_meter_notifications(conversation_id, band_name, mark_name, env=None):
    if not conversation_id:
        return
    patch_meter(
        conversation_id,
        {"last_notified_band": band_name, "last_notified_mark": mark_name},
        env=env,
        create=False,
    )


def _extract_payload_model(payload):
    m = payload.get("model")
    if isinstance(m, dict):
        return m.get("id") or m.get("display_name") or None
    if isinstance(m, str) and m.strip():
        return m.strip()
    for k in ("modelId", "modelName", "model_id"):
        if isinstance(payload.get(k), str) and payload[k].strip():
            return payload[k].strip()
    return None


def _ctx_thresholds(meter, ctx_cfg):
    """Return `(tokens, ceiling, respawn_tokens, cutoff_tokens, drain_tokens)` for a meter."""
    meter = meter or {}
    ctx_cfg = ctx_cfg or {}
    ceiling = int(meter_number(meter.get("ceiling_tokens")) or ctx_cfg.get("ceiling_tokens", 350000))
    tokens = int(meter_number(meter.get("estimated_tokens")))
    respawn = int(round(ceiling * float(ctx_cfg.get("respawn_pct", 0.90))))
    cutoff = int(round(ceiling * float(ctx_cfg.get("swarm_wave_cutoff_pct", 0.70))))
    drain = int(ctx_cfg.get("swarm_drain_ceiling_tokens", 450000))
    return tokens, ceiling, respawn, cutoff, drain


def _session_mode(env, meter):
    """`interactive` or `unattended`: `$AGENTIK_SESSION_MODE` > meter `session_mode` > interactive."""
    env = os.environ if env is None else env
    raw = str(env.get("AGENTIK_SESSION_MODE") or "").strip().lower()
    if raw in ("interactive", "unattended"):
        return raw
    raw = (meter_text((meter or {}).get("session_mode")) or "").strip().lower()
    return raw if raw in ("interactive", "unattended") else "interactive"


def _live_chains(repo):
    path = os.path.join(repo, ".hygiene-live")
    chains = set()
    try:
        with open(path, encoding="utf-8") as fh:
            for raw in fh:
                line = raw.split("#", 1)[0].strip()
                if line and "/" not in line and len(line.split()) == 1:
                    chains.add("" if line == "-" else line)
    except (OSError, UnicodeDecodeError):
        return set()
    return chains


def has_charter(repo):
    """Whether the workspace contains a charter, independent of its live status."""
    if not repo:
        return False
    try:
        with os.scandir(os.path.join(repo, "history", "sittings")) as entries:
            return any(_CHARTER_RE.fullmatch(e.name) and e.is_file(follow_symlinks=False)
                       for e in entries)
    except OSError:
        return False


def resolve_handover_target(repo, meter=None):
    """Return the live sitting charter for `repo`, or `None` for the ephemeral fallback.

    A charter is `history/sittings/<YYYY-MM-DD>-<n>[-<chain>].md`. It is live when it
    is the newest charter of a chain `.hygiene-live` declares, or when it was modified
    since the conversation's meter started (`started_at_epoch`).
    """
    if not repo:
        return None
    sdir = os.path.join(repo, "history", "sittings")
    try:
        names = os.listdir(sdir)
    except OSError:
        return None
    chains = _live_chains(repo)
    newest = {}
    started = float(meter_number((meter or {}).get("started_at_epoch")))
    fresh = []
    for name in names:
        m = _CHARTER_RE.match(name)
        if not m:
            continue
        path = os.path.join(sdir, name)
        chain = m.group(3) or ""
        key = (m.group(1), int(m.group(2)))
        if chain in chains and (chain not in newest or key > newest[chain][0]):
            newest[chain] = (key, path)
        if started:
            try:
                mtime = os.path.getmtime(path)
            except OSError:
                continue
            if mtime >= started:
                fresh.append((mtime, path))
    candidates = [p for _, p in newest.values()] + [p for _, p in fresh]
    if not candidates:
        return None
    return max(candidates, key=lambda p: (os.path.getmtime(p) if os.path.exists(p) else 0, p))


def _is_child_conversation(cid, payload, meter, env=None):
    """Return `(True, parent_cid)` for child subagents; `(False, None)` otherwise."""
    payload = payload if isinstance(payload, dict) else {}
    meter = meter if isinstance(meter, dict) else {}
    # Any truthy `parent_cid` marks a child, with no `str()` on it (R4: Stop's gates fail closed).
    existing = meter.get("parent_cid")
    if isinstance(existing, str):
        existing = existing.strip()
    if existing:
        return True, existing
    from_payload = extract_parent_cid(payload)
    if from_payload:
        return True, from_payload
    from_transcript = transcript_parent_cid(
        cid, transcript_path=payload.get("transcriptPath"), env=env
    )
    if from_transcript:
        if cid and valid_conversation_id(cid) and cid != "local":
            patch_env = env if (env and ("XDG_STATE_HOME" in env or "HOME" in env)) else None
            patch_meter(cid, {"parent_cid": from_transcript}, env=patch_env)
        return True, from_transcript
    return False, None


_FALSE_WORDS = ("false", "no", "off", "0")


def _handover_opted_out(ctx_cfg, key):
    """True only when `context.<key>` is false, no, off or 0, in any case.

    A missing or `None` key and any other value read as true. Both
    `auto_handover_interactive` and `auto_handover_unattended` are read here.
    """
    val = (ctx_cfg or {}).get(key)
    if val is None:
        return False
    return str(val).strip().lower() in _FALSE_WORDS


def evaluate_stop_handover(payload, meter, ctx_cfg, env=None, charter=None):
    """Apply the `Stop` handover predicates; return `(fire, why)`.

    `why` names the first failing predicate (`child-worker`, `below-respawn`,
    `termination`, `not-idle`, `continuation`, `latched`, `swarm-active`,
    `opt-out`) or, when
    `fire` is true, the trigger: `respawn`, `wave-boundary` for a `/swarm`
    coordinator whose roster is closed (or whose new wave was refused) past the wave
    cutoff, or `drain-cap` when live workers have outlasted the drain ceiling.
    """
    payload = payload or {}
    meter = meter or {}
    ctx_cfg = ctx_cfg or {}
    cid = str(
        payload.get("conversationId")
        or payload.get("conversation_id")
        or meter_text(meter.get("conversation_id"))
        or ""
    )
    is_child, _parent = _is_child_conversation(cid, payload, meter, env=env)
    if is_child or meter.get("swarm_worker"):
        return False, "child-worker"
    tokens, _ceiling, respawn, cutoff, drain = _ctx_thresholds(meter, ctx_cfg)
    swarm_active = bool(meter.get("swarm_active"))
    at_respawn = meter.get("mark") == "RESPAWN" or tokens >= respawn
    coordinator = int(meter_number(meter.get("swarm_waves"))) > 0 or bool(meter.get("swarm_wave_denied"))
    wave_boundary = coordinator and not swarm_active and tokens >= cutoff
    past_drain = swarm_active and tokens >= drain
    if not (at_respawn or wave_boundary):
        return False, "below-respawn"
    if payload.get("terminationReason") != "NO_TOOL_CALL" or payload.get("error"):
        return False, "termination"
    if payload.get("fullyIdle") is not True or int(meter_number(meter.get("running_subagents"))) != 0:
        return False, "not-idle"
    if payload.get("tool_confirmation_pending"):
        return False, "pending-approval"
    if payload.get("continuationActive"):
        return False, "continuation"
    if _handover_latched(meter):
        return False, "latched"
    if swarm_active and not past_drain:
        return False, "swarm-active"
    mode = _session_mode(env, meter)
    if _handover_opted_out(ctx_cfg, "auto_handover_" + mode):
        return False, "opt-out"
    if past_drain:
        return True, "drain-cap"
    return True, ("respawn" if at_respawn else "wave-boundary")


def _take_latch(cid, env=None):
    """Create `sessions/<cid>/handover.latch` exclusively; true only for the first caller."""
    sdir = session_dir(cid, env)
    try:
        os.makedirs(sdir, exist_ok=True)
        fd = os.open(os.path.join(sdir, HANDOVER_LATCH), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError:
        return False
    with os.fdopen(fd, "w") as fh:
        fh.write("%.3f\n" % time.time())
    return True


def build_handover_instruction(cid, meter, ctx_cfg, mode, charter=None, kind="respawn", env=None):
    """The `Stop` continuation `reason`: write the handover, cancel wakeups, run `respawn`."""
    tokens, ceiling, _respawn, cutoff, _drain = _ctx_thresholds(meter, ctx_cfg)
    if kind == "wave-boundary":
        what = "the /swarm wave cutoff (%dk) with no live workers" % int(round(cutoff / 1000.0))
    elif kind == "drain-cap":
        what = "the /swarm drain cap (%dk) with workers still live" % int(round(_drain / 1000.0))
    else:
        what = "RESPAWN"
    lines = [
        "Agentik context meter reached %s (%dk/%dk tokens) as this turn ended. This is the single "
        "automatic handover turn for this conversation: do not compact, do not start new work, and "
        "do not ask the owner anything." % (what, int(round(tokens / 1000.0)), int(round(ceiling / 1000.0)))
    ]
    steps = []
    live = list((meter or {}).get("swarm_worker_names") or [])
    if kind == "drain-cap" and live:
        steps.append(
            "Live workers are still on this board (%s): record each one's branch, last commit, and "
            "state in the handover, post on the board that the coordinator is rotating, and kill "
            "each worker with `swarm` before you run respawn." % ", ".join(live)
        )
    if charter:
        steps.append(
            "Update the sitting charter `%s` (`Done-ness`, `Handover`, `Next act`, under 4,096 B) "
            "and commit it by explicit path if the repo tracks it. Compare committed open work, "
            "waits and retained worktrees first. Preserve each full item or explicitly account "
            "for its completion, cancellation or transfer." % charter
        )
    else:
        steps.append(
            "Write the out-of-tree handover `%s` (under 4,096 B) with exactly the headings "
            "`## Goal`, `## Completed`, `## Working tree and branches`, `## Next act`; never "
            "write a handover inside the repository."
            % os.path.join(session_dir(cid, env), "handover.md")
        )
    state_path = None
    if kind in ("wave-boundary", "drain-cap") or int((meter or {}).get("swarm_waves") or 0) > 0:
        state_path = os.path.join(session_dir(cid, env), "wave-state.json")
        steps.append(
            "Write `%s` as JSON with `epoch`, `completed_waves`, `repo_heads`, `remaining_waves`, "
            "and `open_decisions` for coordinator epoch %d." % (
                state_path, int((meter or {}).get("swarm_waves") or 0) + 1)
        )
    steps.append(
        "Cancel every open `schedule` timer and background task via `manage_task` so nothing "
        "wakes this conversation again."
    )
    cmd = "agentik harness respawn " + (
        "--charter %s" % shlex.quote(charter) if charter else "--ephemeral"
    )
    if state_path:
        cmd += " --state %s" % shlex.quote(state_path)
    cmd += " --mode %s" % mode
    if mode == "interactive":
        steps.append(
            "If the task is finished, write `Wait for the next user request.` under `## Next act`. "
            "Otherwise keep the actual next step. Run `%s`." % cmd
        )
        prompt = build_handover_prompt(
            "interactive",
            charter_path=charter,
            handover_path=None if charter else ephemeral_handover_path(cid, env),
            state_path=state_path,
            predecessor_cid=cid,
        )
        # The paste line respawn prints, with `<repo>` and `<successor>` for the values it fills.
        paste = "cd <repo> && %s" % agy_resume_line("<successor>", prompt)
        if is_interactive_wrapper(env):
            steps.append(
                "Reply with one line telling the owner `Handover ready (<successor8>): type /exit "
                "(or Ctrl+D twice) to switch this terminal tab in place to <successor>` alongside "
                "the fallback attach line it prints, and stop. The fallback reads:\n    %s" % paste
            )
        else:
            steps.append(
                "Reply with the attach line it prints, which opens the successor with its "
                "prompt to execute the handover's `Next act`, and stop. It reads:\n    %s" % paste
            )
    else:
        steps.append(
            "Run `%s`. If zero pending tasks remain on the goal or charter, run "
            "`agentik harness respawn --done` instead so no empty successor conversation is spawned."
            % cmd
        )
        steps.append("Stop; the successor resumes `Next act` on its own.")
    lines.extend("%d. %s" % (i, s) for i, s in enumerate(steps, 1))
    return "\n".join(lines)


def _transcript_tail(transcript_path, limit=65536):
    if not transcript_path or not os.path.isfile(transcript_path):
        return ""
    try:
        size = os.path.getsize(transcript_path)
        with open(transcript_path, "rb") as fh:
            if size > limit:
                fh.seek(size - limit)
            return fh.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


_BOARD_LINE_RE = re.compile(
    r"\A(?:\[Message\] timestamp=\S+ sender=system priority=\S+ content=\[swarm\] new board message #\d+"
    r"|\[board\] the latest message is #\d+ \(you have read up to #\d+\))"
)


def _is_board_message(content):
    """True only for a real swarm board notification, judged by its first envelope line.

    Quoted output inside a task notification (whose first line names a task sender)
    never counts.
    """
    text = str(content or "")
    marker = "<SYSTEM_MESSAGE>\n"
    idx = text.find(marker)
    body = text[idx + len(marker):] if idx >= 0 else text
    for line in body.splitlines():
        if line.strip():
            return bool(_BOARD_LINE_RE.match(line.strip()))
    return False


def _latest_input(transcript_path):
    """Return `(kind, step_index, created_epoch, content)` of the newest input record.

    `kind` is `user` for owner prompts, `system` for system-delivered wakeups
    (scheduled timers, task notifications, board messages), or `None` with no record.
    """
    tail = _transcript_tail(transcript_path)
    for line in reversed(tail.splitlines()):
        s = line.strip()
        if not s.startswith("{"):
            continue
        try:
            rec = json.loads(s)
        except ValueError:
            continue
        rtype = str(rec.get("type") or "")
        source = str(rec.get("source") or "")
        if source == "USER" or rtype.startswith("USER"):
            kind = "user"
        elif rtype == "SYSTEM_MESSAGE" or source == "SYSTEM":
            kind = "system"
        else:
            continue
        return kind, rec.get("step_index"), parse_iso_epoch(rec.get("created_at")), rec.get("content")
    return None, None, None, None


def _invocation_num(payload):
    """The host's `invocationNum` (0 at a turn's first model call), or `None` when the payload
    has none or it is not a whole number: an older host sends none.
    """
    val = (payload or {}).get("invocationNum")
    if isinstance(val, bool) or not isinstance(val, int):
        return None
    return val


def _recorded_pid(meter):
    """The client process id a meter records (`agy_pid`), or `None` where none is recorded.

    Only `type(pid) is int and 1 < pid < 2**31` counts: a `pid_t` is a signed 32-bit integer
    on macOS and Linux, and process 1 always exists and is never a client's. Any other value
    (a string, a fraction, a boolean, a number out of range, infinity) reads as never recorded.
    """
    if not isinstance(meter, dict):
        return None
    pid = meter.get("agy_pid")
    if type(pid) is not int or not 1 < pid < 2 ** 31:
        return None
    return pid


def _successor_gone(successor_cid, env=None):
    """True only where the successor's own meter records a client process id and that process
    is gone, or the caller may not signal it. A successor never attached (no meter, or no
    usable process id) is not gone.

    A handover pointer is followed unless this holds; the state is what the harness already
    writes (`agy_pid` in `sessions/<cid>/meter.json`). It never raises.
    """
    pid = _recorded_pid(read_meter(successor_cid, env=env))
    if pid is None:
        return False
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        # A successor runs under the caller's own user, so a process the caller may not signal
        # is another user's that took the id: gone (hv1 R8; build 1 had followed it).
        return True
    except (OSError, OverflowError):
        # Not provably gone: followed.
        return False
    return False


def _is_swarm_worker(cid, transcript_path, meter, env=None):
    """True for a `/swarm` worker conversation: board wakeups but no roster of its own.

    Sticky once seen (`swarm_worker` in meter.json), since the first board message
    soon leaves the transcript tail.
    """
    meter = meter or {}
    if meter.get("swarm_worker"):
        # A seen worker stays one even after it adds and kills helpers of its own.
        return True
    if meter.get("swarm_waves") or meter.get("swarm_worker_names") or meter.get("swarm_wave_denied"):
        return False
    for line in _transcript_tail(transcript_path).splitlines():
        if '"SYSTEM_MESSAGE"' not in line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("type") == "SYSTEM_MESSAGE" and _is_board_message(rec.get("content")):
            patch_meter(cid, {"swarm_worker": True}, env=env)
            return True
    return False


_UNREADABLE_SUCCESSOR = "a successor whose id is not readable"
_DONE_WAKEUP = (
    "This conversation's handover completed with no successor; Agentik terminated a stale "
    "scheduled or system wakeup."
)


def _handover_latched(doc):
    """Stop's latch predicate: a truthy `handover_state` that is not the `str` `none`, or a truthy
    `successor_cid`, of any type. It calls no `str()` on either (R4)."""
    state = doc.get("handover_state")
    if state and not (isinstance(state, str) and state == "none"):
        return True
    return bool(doc.get("successor_cid"))


def _successor_reading(meter):
    """`(succ, unreadable)` for a pointer's `successor_cid`.

    A non-blank `str` holding no `/`, `\\`, `..` or NUL is the successor's id. `None` or an absent
    key is no successor. Any other value (another type, a blank `str`, a path-like `str`) is a
    successor whose id is not readable: the pointer holds, and the id is never shown, compared or
    joined to the meters folder (R10, R11). It never raises.
    """
    raw = meter.get("successor_cid")
    if raw is None:
        return None, False
    if isinstance(raw, str) and raw.strip() and not any(t in raw for t in ("/", "\\", "..", "\x00")):
        return raw, False
    return None, True


def _handover_callout(meter, workspace, env=None):
    succ, unreadable = _successor_reading(meter)
    if succ:
        ws_target = meter.get("workspace") or workspace or "."
        # `-i` stays until the wrapper has started the successor with it (initial_prompt_consumed).
        paste = successor_attach_command(ws_target, succ, env=env)
        if is_interactive_wrapper(env):
            return (
                "\n\n**Handover ready (`%s`)**: type `/exit` (or `Ctrl+D` twice) to switch this "
                "terminal tab in place to `%s` (fallback: `%s`)."
                % (succ[:8], succ, paste)
            )
        return (
            "\n\n**Handed over** to `%s`; attach this terminal to the successor:\n\n```\n"
            "%s\n```\nNext time start with `agentik session run --host agy`." % (succ, paste)
        )
    if unreadable:
        return "\n\n**Handed over** to %s; do nothing further here." % _UNREADABLE_SUCCESSOR
    fallback = meter_text(meter.get("fallback_command"))
    if meter_text(meter.get("handover_state")) == "written_unspawned" and fallback:
        return (
            "\n\n**Handover written, no successor started**; start it yourself:\n\n```\n%s\n```"
            % fallback
        )
    return ""


def _swarm_notices(cid, meter, ctx_cfg, event, env=None):
    tokens, _ceiling, _respawn, cutoff, drain = _ctx_thresholds(meter, ctx_cfg)
    active = bool(meter.get("swarm_active"))
    waves = int(meter_number(meter.get("swarm_waves")))
    workers = ", ".join(meter_roster(meter.get("swarm_worker_names"))) or "none"
    prev = meter_text(meter.get("last_notified_swarm")) or ""
    notices = []
    state = ""
    if active and tokens >= drain:
        state = "drain"
        notices.append(
            "Agentik /swarm drain cap reached (%dk/%dk tokens): dispatch nothing new; land and kill "
            "the live workers (%s) now. If they are still live when this turn ends idle, Stop hands "
            "over anyway and asks you to record them in the handover."
            % (int(round(tokens / 1000.0)), int(round(drain / 1000.0)), workers)
        )
    elif active and tokens >= cutoff:
        state = "cutoff"
        if prev != "cutoff" or event == "SessionStart":
            notices.append(
                "Agentik /swarm wave cutoff reached (%dk tokens, cutoff %dk): finish and land the "
                "active wave, kill all workers on this board (%s), and rotate to coordinator epoch %d "
                "before spawning the next wave. Stop will not hand over while workers are live "
                "(drain cap %dk)." % (
                    int(round(tokens / 1000.0)), int(round(cutoff / 1000.0)), workers, waves + 1,
                    int(round(drain / 1000.0)))
            )
    elif (
        not active
        and (waves > 0 or meter.get("swarm_wave_denied"))
        and tokens >= cutoff
        and (meter_text(meter.get("handover_state")) or "none") == "none"
    ):
        state = "boundary"
        if prev != "boundary" or event == "SessionStart":
            notices.append(
                "Agentik /swarm wave boundary past the %dk cutoff: start no new wave on this board; "
                "the coordinator hands over to epoch %d when this turn ends idle."
                % (int(round(cutoff / 1000.0)), waves + 1)
            )
    if cid and state != prev:
        patch_meter(cid, {"last_notified_swarm": state or None}, env=env, create=False)
    return notices


def _handover_epoch(pointer, now=None):
    """The time a handover pointer records, or `0.0` where the hook cannot read one.

    `handed_over_at` counts only as an `int` or `float` (not `bool`) that converts to a finite
    float no later than `now`; where it is absent or null, `created_at` is read as an ISO time
    by the same rule. Any other value (a string, a list, `true`, NaN, an infinity, an integer
    too large for a float, a future time) reads as `0.0`: the handover holds for this wakeup,
    as with a well-formed pointer. It never raises.
    """
    now = time.time() if now is None else now
    raw = pointer.get("handed_over_at")
    try:
        if raw is None:
            epoch = parse_iso_epoch(pointer.get("created_at"))
        elif isinstance(raw, bool) or not isinstance(raw, (int, float)):
            return 0.0
        else:
            epoch = float(raw)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    if epoch is None or not math.isfinite(epoch) or epoch > now:
        return 0.0
    return epoch


def _stale_wakeup_steps(pointer):
    """The `[step, created]` keys of the wakeups a pointer has already ended. It never raises.

    A value that is not a list reads as none; a scalar element is a step with no stamp, a
    two-item list is a key, and any other element is skipped.
    """
    raw = pointer.get("stale_wakeup_steps")
    if not isinstance(raw, list):
        return []
    seen = []
    for k in raw:
        if isinstance(k, (list, tuple)):
            if len(k) == 2:
                seen.append(list(k))
        elif k is None or isinstance(k, (str, int, float)):
            seen.append([k, None])
    return seen


def _handle_session_or_pre_invocation(event, payload, env=None):
    env = os.environ if env is None else env
    cwd = _resolve_hook_workspace(payload, env=env)
    contract = _hook_contract("agy", payload, env=env)
    cid = contract.session_id or "local"
    tpath = payload.get("transcriptPath")
    agy_pid = extract_agy_pid(payload)
    launch_id = extract_launch_id(env)
    parent_cid = extract_parent_cid(payload) or transcript_parent_cid(cid, tpath, env=env)
    snap = collect_band_snapshot(
        cwd=cwd,
        refresh=(event == "SessionStart"),
        driver="agy",
        conversation_id=cid,
        transcript_path=tpath,
        env=env,
        model=_extract_payload_model(payload),
        agy_pid=agy_pid,
        launch_id=launch_id,
        parent_cid=parent_cid,
    )
    banner = format_band_markdown(snap)
    band_info = snap["band"]
    ctx_info = snap["context"]
    tokens = int(meter_number(ctx_info.get("estimated_tokens")))
    ceiling = int(meter_number(ctx_info.get("ceiling_tokens")))
    if tokens >= 0 and ceiling > 0:
        banner += " · " + format_meter(tokens, ceiling)
    band_name = band_info["band"]
    mark_name = ctx_info.get("mark", "OK")
    prefs, _ = preferences_or_defaults(cwd=cwd or None, env=env)
    ctx_cfg = prefs.get("context") or {}
    # Sessions that predate 0.2.3 get started_at_epoch here, at their first hook after the
    # upgrade; charters edited earlier in such a session do not count as fresh (a
    # `.hygiene-live` chain still does).
    if cid != "local" and valid_conversation_id(cid):
        meta_patch = {}
        if not ctx_info.get("started_at_epoch"):
            meta_patch["started_at_epoch"] = round(time.time(), 3)
        if agy_pid is not None and ctx_info.get("agy_pid") != agy_pid:
            meta_patch["agy_pid"] = agy_pid
        if launch_id and ctx_info.get("launch_id") != launch_id:
            meta_patch["launch_id"] = launch_id
        if parent_cid and ctx_info.get("parent_cid") != parent_cid:
            meta_patch["parent_cid"] = parent_cid
        if meta_patch:
            ctx_info = patch_meter(cid, meta_patch, env=env, create=True) or ctx_info
    if launch_id:
        bind_launch(cid, workspace=cwd, env=env, agy_pid=agy_pid)

    notices = []
    prev_band = ctx_info.get("last_notified_band", "steady")
    prev_mark = ctx_info.get("last_notified_mark", "OK")
    handover_state = meter_text(ctx_info.get("handover_state")) or "none"
    callout = _handover_callout(ctx_info, cwd, env=env)
    kind, step, created, content = _latest_input(tpath)
    if event == "PreInvocation" and kind == "user" and cid != "local":
        ukey = [step, created]
        if ctx_info.get("last_user_turn") != ukey:
            # Owner turns let `agentik harness session` lift its rotation floor.
            patch_meter(cid, {"last_user_turn": ukey,
                              "user_turns": int(meter_number(ctx_info.get("user_turns"))) + 1},
                        env=env, create=False)

    succ, succ_unreadable = _successor_reading(ctx_info)
    # The pointer holds where the state names a completed handover, or where a successor is
    # recorded whose id the hook cannot read (R10, R11); such an id is never shown or followed.
    # A completed handover with no successor (a done pointer) names none (R12).
    if handover_state == "completed" or succ_unreadable:
        no_successor = not succ and not succ_unreadable
        named = "`%s`" % succ if succ else _UNREADABLE_SUCCESSOR
        handed_at = _handover_epoch(ctx_info)
        key = [step, created]
        seen = _stale_wakeup_steps(ctx_info)
        invocation = _invocation_num(payload)
        if (
            event == "PreInvocation"
            and kind == "system"
            # Only a turn's first model call: a later one follows the turn's own tool round.
            and invocation in (None, 0)
            and not _is_board_message(content)
            and created is not None
            and created >= handed_at
            and key not in seen
            and (not succ or not _successor_gone(succ, env=env))
        ):
            patch_meter(cid, {"stale_wakeup_steps": (seen + [key])[-20:]}, env=env, create=False)
            return {
                "injectSteps": [
                    {
                        "systemMessage": {
                            "systemMessage": (
                                (_DONE_WAKEUP if no_successor else
                                 "This conversation handed over to %s; Agentik terminated a stale "
                                 "scheduled or system wakeup." % named)
                                + " Do nothing further here."
                            ),
                            "metadata": {"user_markdown": banner + callout},
                        }
                    }
                ],
                "terminationBehavior": "terminate",
            }
        if not no_successor:
            notices.append(
                "This conversation already handed over to %s. Answer the owner briefly and point "
                "them to the successor rather than continuing work here." % named
            )
        unattached_mins = (
            handover_unattached_minutes(ctx_info, env=env, now=time.time()) if succ else None
        )
        if unattached_mins is not None:
            callout += (
                "\n\n**Unattached successor (`%s`, %dm > 15m)**: attach to `%s` or clear the "
                "abandoned pointer with `agentik harness handover clear %s`."
                % (succ[:8], unattached_mins, succ, cid)
            )
            notices.append(
                "Successor `%s` has been unattached for %dm (> 15m); attach to it or run "
                "`agentik harness handover clear %s` to clear the abandoned pointer."
                % (succ, unattached_mins, cid)
            )

    if band_name != "steady" and (event == "SessionStart" or band_name != prev_band):
        notices.append(
            "Agentik pacing band is `%s`: %s (build model `%s`, max workers %d)."
            % (band_name, band_info["action"], band_info["build_model"], band_info["max_workers"])
        )
    swarm_active = bool(ctx_info.get("swarm_active"))
    worker = cid != "local" and _is_swarm_worker(cid, tpath, ctx_info, env)
    if cid != "local" and not worker:
        notices.extend(_swarm_notices(cid, ctx_info, ctx_cfg, event, env=env))
    if mark_name == "RESPAWN" and worker:
        wkey = [step, created]
        if ctx_info.get("last_worker_respawn_notice") != wkey or event == "SessionStart":
            patch_meter(cid, {"last_worker_respawn_notice": wkey}, env=env, create=False)
            notices.append(
                "Agentik context meter reached RESPAWN (%dk/%dk tokens) in this /swarm worker. "
                "Workers never hand over on their own: post your state (branch, last commit, what "
                "is left) to the board and ask @coordinator for a fresh replacement."
                % (
                    int(round(meter_number(ctx_info.get("estimated_tokens", 0)) / 1000.0)),
                    int(round(meter_number(ctx_info.get("ceiling_tokens", 350000), 350000) / 1000.0)),
                )
            )
    elif mark_name == "RESPAWN" and handover_state == "none" and not swarm_active:
        setting = "auto_handover_" + _session_mode(env, ctx_info)
        opted_out = _handover_opted_out(ctx_cfg, setting)
        tok_k = int(round(meter_number(ctx_info.get("estimated_tokens", 0)) / 1000.0))
        ceil_k = int(round(meter_number(ctx_info.get("ceiling_tokens", 350000), 350000) / 1000.0))
        if opted_out:
            callout += (
                "\n\nAt %dk ceiling: finish current step, then run 'agentik harness respawn "
                "--ephemeral' or start a fresh 'agentik harness session'." % ceil_k
            )
            notices.append(
                "Agentik context meter reached RESPAWN (%dk/%dk tokens). Do not compact: bring the "
                "sitting charter current (`Done-ness`, `Handover`, `Next act`) or write the out-of-tree "
                "handover, then run `agentik harness respawn --charter <charter.md>` or "
                "`agentik harness respawn --ephemeral`; automatic Stop handover is off here "
                "(`context.%s: false`), so run respawn yourself when ready."
                % (tok_k, ceil_k, setting)
            )
        else:
            notices.append(
                "Agentik context meter reached RESPAWN (%dk/%dk tokens). Do not compact: bring the "
                "sitting charter current (`Done-ness`, `Handover`, `Next act`) or write the out-of-tree "
                "handover, then run `agentik harness respawn --charter <charter.md>` or "
                "`agentik harness respawn --ephemeral`; the Stop hook hands over automatically when a "
                "turn ends idle." % (tok_k, ceil_k)
            )
    elif mark_name == "RESPAWN" and handover_state == "requested":
        notices.append(
            "Agentik handover was requested at RESPAWN but no successor is recorded: finish it with "
            "`agentik harness respawn --ephemeral` (or `--charter <charter.md>`)."
        )
    elif mark_name == "CHECKPOINT" and (event == "SessionStart" or prev_mark == "OK"):
        notices.append(
            "Agentik context meter reached CHECKPOINT (%dk/%dk tokens). Finish the current "
            "unit of work cleanly and prepare the sitting charter for handover before 315k."
            % (
                int(round(meter_number(ctx_info.get("estimated_tokens", 0)) / 1000.0)),
                int(round(meter_number(ctx_info.get("ceiling_tokens", 350000), 350000) / 1000.0)),
            )
        )

    next_mv = resolve_agy_next_move(here=cid, env=env)
    if next_mv.kind != "none" and next_mv.segment:
        details = agy_banner.detail_lines(next_mv)
        callout += "\n\n**%s**" % next_mv.segment
        if details:
            callout += "\n\n```\n%s\n```" % "\n".join(details)

    _save_meter_notifications(cid, band_name, mark_name, env=env)
    sys_text = " ".join(notices)
    return {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": sys_text,
                    "metadata": {"user_markdown": banner + callout},
                }
            }
        ]
    }


def _check_ask_question_args(args, cwd, env):
    prefs, _ = load_merged_preferences(cwd=cwd, env=env)
    ban_em_dash = bool((prefs.get("narrative") or {}).get("ban_em_dash", True))
    vpath = discover_vocabulary(cwd, env=env)
    try:
        spec = load_vocabulary_spec(vpath) if vpath else None
    except (OSError, ValueError) as exc:
        return "Cannot check project vocabulary: %s" % exc

    questions = args.get("questions") or []
    for idx, q in enumerate(questions, 1):
        if not isinstance(q, dict):
            continue
        texts = [str(q.get("question") or "")] + [str(o) for o in (q.get("options") or [])]
        joined = "\n".join(texts)
        if ban_em_dash and "\u2014" in joined:
            return (
                "Question %d contains an em-dash; restate options and prose with plain punctuation "
                "(colon, comma, or period) before calling ask_question." % idx
            )
        if spec is not None:
            hits = [
                h for h in check_text(joined, spec, rel_path="OPEN-QUESTIONS.md", owner_facing=True)
                if h["severity"] == "error"
            ]
            if hits:
                h0 = hits[0]
                return (
                    "Question %d violates project vocabulary on %r (%s); rephrase in project "
                    "terms before asking the owner." % (idx, h0["match"], h0["fix"])
                )
    return None


# The longest command line, in characters, a command guard matches; session's own bound.
LINE_MAX = 262144


def _check_command_guards(cmd_line, cwd, env=None):
    if not cmd_line:
        return None
    prefs, _ = load_merged_preferences(cwd=cwd, env=env)
    for guard in prefs.get("command_guards") or []:
        if not isinstance(guard, dict):
            continue
        pat = guard.get("deny_pattern")
        if not pat:
            continue
        if len(cmd_line) > LINE_MAX:
            return (
                "agentik-harness: this command line is %d characters, past the %d a command guard "
                "reads, so it is refused unread. Put it in a script file and run that."
                % (len(cmd_line), LINE_MAX)
            )
        allow_pat = guard.get("allow_pattern")
        if re.search(str(pat), cmd_line):
            if allow_pat and re.search(str(allow_pat), cmd_line):
                continue
            reason = str(guard.get("reason") or "Command blocked by .agentik/config.yaml guard.")
            return reason
    return None


def _handle_pre_tool_use(payload, env=None):
    env = os.environ if env is None else env
    cwd = payload.get("cwd") or safe_getcwd()
    if not cwd:
        return {"decision": "deny", "reason": "Cannot check tool use without a working directory."}
    tool = payload.get("toolCall") or {}
    name = str(tool.get("name") or "")
    args = tool.get("args") or {}

    if name in ("write_file", "edit_file", "replace_file_content", "multi_replace_file_content"):
        target = args.get("Path") or args.get("TargetFile") or args.get("file_path")
        if target and env.get("AGENTIK_ALLOW_GATED_EDIT") != "1":
            gated, gfile = is_gated_path(target, cwd=cwd)
            if gated:
                return {
                    "decision": "deny",
                    "reason": (
                        "%s is protected by %s; update DECISIONS.md through `agentik decisions` "
                        "and regenerate via `agentik harness render` rather than editing directly."
                        % (os.path.basename(target), gfile)
                    ),
                }

    if name == "ask_question":
        why = _check_ask_question_args(args, cwd, env)
        if why:
            return {"decision": "deny", "reason": why}

    if name == "run_command":
        cmd_line = str(args.get("CommandLine") or "")
        why = _check_command_guards(cmd_line, cwd, env=env)
        if why:
            return {"decision": "deny", "reason": why}
        if _thin_guards_on(cwd, env) and _SUITE_RUNNER_RE.search(cmd_line) and "run-bounded" not in cmd_line:
            return {
                "decision": "allow",
                "overwrite": {
                    "CommandLine": shlex.join([resolve_launcher_cmd(env=env), "run-bounded",
                                               "--", "sh", "-c", cmd_line])
                },
            }

    if name == "read_file" and _thin_guards_on(cwd, env):
        why = _check_read_bounds(args, cwd)
        if why:
            return {"decision": "deny", "reason": why}
        return dict(PASS_THROUGH)

    if name == "swarm":
        return _guard_swarm_call(payload, args, cwd, env)

    if name == "read_file":
        # Matched only when the guards were on at sync time: keep the normal permission flow.
        return dict(PASS_THROUGH)

    return {"decision": "allow"}


def _thin_guards_on(cwd, env):
    prefs, _ = load_merged_preferences(cwd=cwd, env=env)
    return bool((prefs.get("context") or {}).get("thin_orchestrator_guards", False))


def _check_read_bounds(args, cwd):
    """Deny an unbounded `read_file` of a file above 64 KB (opt-in thin-orchestrator guard)."""
    target = args.get("Path") or args.get("AbsolutePath") or args.get("file_path")
    if not target:
        return None
    path = target if os.path.isabs(str(target)) else os.path.join(cwd, str(target))
    try:
        size = os.path.getsize(path)
    except OSError:
        return None
    if size <= READ_GUARD_BYTES:
        return None
    try:
        start = int(args.get("StartLine"))
        end = int(args.get("EndLine"))
    except (TypeError, ValueError):
        start = end = None
    if start is not None and end is not None and 0 <= end - start < READ_GUARD_LINES:
        return None
    return (
        "%s is %d KB; thin_orchestrator_guards needs StartLine and EndLine spanning at most %d "
        "lines, or delegate the whole-file read to a subagent."
        % (os.path.basename(path), size // 1024, READ_GUARD_LINES)
    )


def swarm_names(args):
    """Roster names a `swarm` call names: `<name>`, or `<name>-1..k` for `n` or `tasks`."""
    name = str((args or {}).get("name") or "").strip()
    if not name:
        return []
    tasks = (args or {}).get("tasks")
    count = 0
    if isinstance(tasks, list) and tasks:
        count = len(tasks)
    else:
        try:
            count = int((args or {}).get("n") or 0)
        except (TypeError, ValueError):
            count = 0
    if count > 1 or (isinstance(tasks, list) and tasks):
        return ["%s-%d" % (name, i) for i in range(1, count + 1)]
    return [name]


def _swarm_action(args):
    """The call's action, trimmed and case-folded, so a cased `kill` leaves as a cased `add` enters."""
    return str(args.get("action") or "").strip().casefold()


def _guard_swarm_call(payload, args, cwd, env):
    """PreToolUse on `swarm`: deny a new wave past the cutoff or any add past the drain cap.

    Returns `SWARM_ALLOW` when the call may proceed, never `ask`: since agy 1.5.27 that
    would prompt at every call and deny a headless one. The roster itself is recorded in
    PostToolUse, once the call has succeeded.
    """
    cid = payload.get("conversationId")
    if _swarm_action(args) != "add":
        return dict(SWARM_ALLOW)
    if not isinstance(cid, str) or not valid_conversation_id(cid):
        return {"decision": "deny", "reason": "Cannot identify the conversation for the swarm meter. "
                "Restore the conversation ID before adding workers."}
    meter = read_meter(cid, env) or {}
    tokens = meter_number(meter.get("estimated_tokens"), None)
    if tokens is None or tokens < 0:
        return {"decision": "deny", "reason": "Cannot measure context usage. "
                "Restore the conversation meter before adding workers."}
    # The threshold override applies only to a measured conversation.
    if env.get("AGENTIK_ALLOW_SWARM_WAVE") == "1":
        return dict(SWARM_ALLOW)
    prefs, _ = load_merged_preferences(cwd=cwd, env=env)
    ctx_cfg = prefs.get("context") or {}
    tokens, _ceiling, _respawn, cutoff, drain = _ctx_thresholds(meter, ctx_cfg)
    roster = meter_roster(meter.get("swarm_worker_names"))
    waves = int(meter_number(meter.get("swarm_waves")))
    if tokens >= drain:
        return {
            "decision": "deny",
            "reason": (
                "Agentik /swarm drain cap reached (%dk tokens, cap %dk): add no workers; land and "
                "kill the live wave, then rotate to coordinator epoch %d."
                % (int(round(tokens / 1000.0)), int(round(drain / 1000.0)), waves + 1)
            ),
        }
    if tokens >= cutoff and not roster:
        # Recorded so Stop treats this conversation as a coordinator at a wave boundary.
        patch_meter(cid, {"swarm_wave_denied": True}, env=env)
        return {
            "decision": "deny",
            "reason": (
                "Agentik /swarm wave cutoff reached (%dk tokens, cutoff %dk): start the next wave "
                "from a fresh coordinator. End this turn idle so Stop hands over to epoch %d "
                "(or write wave-state.json and run `agentik harness respawn --state ...`)."
                % (int(round(tokens / 1000.0)), int(round(cutoff / 1000.0)), waves + 1)
            ),
        }
    return dict(SWARM_ALLOW)


def _record_swarm_call(payload, args, env):
    """PostToolUse on `swarm`: apply a successful add or kill to the meter roster."""
    cid = payload.get("conversationId")
    action = _swarm_action(args)
    if payload.get("error") or not cid or not valid_conversation_id(cid) or action not in ("add", "kill"):
        return
    names = swarm_names(args)

    def apply(doc):
        live = meter_roster(doc.get("swarm_worker_names"))
        now = round(time.time(), 3)
        if action == "add":
            if not live and names:
                doc["swarm_waves"] = int(meter_number(doc.get("swarm_waves"))) + 1
                doc["swarm_wave_started_at"] = now
            live.extend(n for n in names if n not in live)
        else:
            live = [n for n in live if n not in names]
            if not live and doc.get("swarm_active"):
                doc["swarm_wave_closed_at"] = now
        doc["swarm_worker_names"] = live
        doc["swarm_active"] = bool(live)
        return doc

    modify_meter(cid, apply, env=env)


def _handle_post_tool_use(payload, env=None):
    # PostToolUse only supports {} or {"overwriteResult": ...}; never clobber tool output.
    env = os.environ if env is None else env
    tool = payload.get("toolCall") or {}
    if str(tool.get("name") or "") == "swarm":
        _record_swarm_call(payload, tool.get("args") or {}, env)
    return {}


def _handle_post_invocation(payload, env=None):
    env = os.environ if env is None else env
    contract = _hook_contract("agy", payload, env=env)
    cid = contract.session_id
    if cid and cid != "local" and valid_conversation_id(cid):
        patch_meter(
            cid,
            {"agent_state": "idle", "tool_confirmation_pending": False},
            env=env,
            create=True,
        )
    return {}


def _stop_idle(cid, env):
    if cid and cid != "local" and valid_conversation_id(cid):
        patch_meter(
            cid,
            {"agent_state": "idle", "tool_confirmation_pending": False},
            env=env,
            create=False,
        )
    return {"decision": "stop"}


def _handle_stop(payload, env=None):
    """Refresh the meter, then return `continue` at most once per conversation at RESPAWN.

    See `evaluate_stop_handover` for the predicates. The persisted latch (an
    exclusive `handover.latch` file plus `handover_state = requested`) is written
    before `continue` is returned, so a model that skips `respawn` never loops.
    """
    env = os.environ if env is None else env
    cwd = _resolve_hook_workspace(payload, env=env)
    contract = _hook_contract("agy", payload, env=env)
    cid = contract.session_id
    tpath = payload.get("transcriptPath")
    if not cid or cid == "local" or not valid_conversation_id(cid):
        return {"decision": "stop"}
    agy_pid = extract_agy_pid(payload)
    launch_id = extract_launch_id(env)
    parent_cid = extract_parent_cid(payload) or transcript_parent_cid(cid, tpath, env=env)
    if tpath:
        collect_band_snapshot(
            cwd=cwd,
            refresh=False,
            driver="agy",
            conversation_id=cid,
            transcript_path=tpath,
            env=env,
            model=_extract_payload_model(payload),
            agy_pid=agy_pid,
            launch_id=launch_id,
            parent_cid=parent_cid,
        )
    else:
        meta_patch = {}
        if agy_pid is not None:
            meta_patch["agy_pid"] = agy_pid
        if launch_id:
            meta_patch["launch_id"] = launch_id
        if parent_cid:
            meta_patch["parent_cid"] = parent_cid
        if meta_patch:
            patch_meter(cid, meta_patch, env=env, create=False)
    if payload.get("tool_confirmation_pending"):
        patch_meter(cid, {"agent_state": "working", "tool_confirmation_pending": True},
                    env=env, create=False)
        return {"decision": "stop"}
    if payload.get("continuationActive"):
        return _stop_idle(cid, env)
    meter = read_meter(cid, env) or {}
    if _is_swarm_worker(cid, tpath, meter, env):
        # Never auto-hand-over a /swarm worker: its board belongs to the coordinator.
        return _stop_idle(cid, env)
    is_child, _ = _is_child_conversation(cid, payload, meter, env=env)
    if is_child:
        return _stop_idle(cid, env)
    prefs, _ = preferences_or_defaults(cwd=cwd or None, env=env)
    ctx_cfg = prefs.get("context") or {}
    charter = resolve_handover_target(cwd, meter)
    fire, why = evaluate_stop_handover(payload, meter, ctx_cfg, env=env, charter=charter)
    if not fire:
        return _stop_idle(cid, env)
    mode = _session_mode(env, meter)
    won = []

    def latch(doc):
        # Compare-and-set inside the meter lock: re-check the latch predicates, then
        # take the lifetime latch file only once the meter is sure to flip.
        if _handover_latched(doc) or (doc.get("swarm_active") and why != "drain-cap"):
            return None
        if not _take_latch(cid, env):
            return None
        doc.update({
            "handover_state": "requested",
            "handover_requested_at": round(time.time(), 3),
            "handover_mode": mode,
            "handover_kind": why,
        })
        won.append(True)
        return doc

    doc = modify_meter(cid, latch, env=env)
    if won and doc is None:
        # The latch file was taken but the meter write failed: give the latch back.
        try:
            os.unlink(os.path.join(session_dir(cid, env), HANDOVER_LATCH))
        except OSError:
            pass
    if doc is None or not won:
        return _stop_idle(cid, env)
    reason = build_handover_instruction(cid, doc, ctx_cfg, mode, charter=charter, kind=why, env=env)
    return {"decision": "continue", "reason": reason}


def _auggie_tool_refusal(payload, cwd, env):
    """Why the edit gates or the command guards refuse this call, or None."""
    tool = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    tname = str(payload.get("tool_name") or tool.get("name") or "").lower()
    tinput = (
        payload.get("tool_input")
        if isinstance(payload.get("tool_input"), dict)
        else (tool.get("args") if isinstance(tool.get("args"), dict) else {})
    )
    if any(k in tname for k in ("write", "edit", "save", "str-replace", "create")):
        target = (
            tinput.get("path")
            or tinput.get("file_path")
            or tinput.get("Path")
            or tinput.get("TargetFile")
        )
        if target and env.get("AGENTIK_ALLOW_GATED_EDIT") != "1":
            gated, gfile = is_gated_path(target, cwd=cwd)
            if gated:
                why = (
                    "%s is protected by %s; update DECISIONS.md through `agentik decisions` "
                    "and regenerate via `agentik harness render` rather than editing directly."
                    % (os.path.basename(str(target)), gfile)
                )
                return why
    if tname in ("bash", "launch-process", "run_command", "shell"):
        cmd_line = str(
            tinput.get("command") or tinput.get("CommandLine") or ""
        )
        why = _check_command_guards(cmd_line, cwd, env=env)
        if why:
            return why
    return None


def handle_auggie_hook_event(event, payload, env=None):
    """Handle Auggie (`settings.json`) lifecycle events and emit the single-line status bar."""
    env = os.environ if env is None else env
    payload = dict(payload or {})
    sent = event
    if event in drivers.AUGGIE_PROMPT_EVENTS:
        # One event under two names; the reply names the one the host sent.
        if payload.get("hook_event_name") in drivers.AUGGIE_PROMPT_EVENTS:
            sent = payload["hook_event_name"]
        event = payload["hook_event_name"] = "PromptSubmit"
    cwd = _resolve_hook_workspace(payload, env=env) or (payload.get("cwd") or safe_getcwd())

    if event == "PreToolUse" and not cwd:
        return pretool.auggie_deny("Cannot check tool use without a working directory.")
    supervised = bool(env.get("AGENTIK_AUGGIE_LAUNCH"))
    if event == "PreToolUse":
        why = _auggie_tool_refusal(payload, cwd, env)
        if supervised:
            from .auggie_session import observe
            # No end is sent for a call that is denied here, so it opens none. The workspace is read
            # as for the other events, since the record refuses an event from a second one.
            workspace = _resolve_hook_workspace(payload, env=env, status=True, host="auggie")
            observe(event, payload, _hook_contract("auggie", payload, env=env).session_id, None, env,
                    workspace, denied=why is not None)
        return {"continue": True} if why is None else pretool.auggie_deny(why)
    if event == "PostToolUse" and not supervised:
        return {"continue": True}

    if event in ("SessionStart", "PromptSubmit", "PreInvocation", "Stop", "PostToolUse"):
        payload.setdefault("hook_event_name", event)
        line, reading = statusline_with_state(payload, color=True, host="auggie", env=env)
        contract = _hook_contract("auggie", payload, env=env)
        mark = reading["mark"]
        opted_out = at_a_tool_alone = False
        if mark == "RESPAWN":
            prefs, _ = preferences_or_defaults(cwd=cwd, env=env)
            opted_out = _handover_opted_out(prefs.get("context"), "auto_handover_interactive")
            if supervised and not opted_out:
                from .auggie_session import launch_state, reopens_idle
                # The reopening stands behind a request that is not followed. Without it, prompts ask too.
                at_a_tool_alone = reopens_idle(prefs.get("context")) and launch_state(
                    payload, contract.session_id, reading["workspace"], env) is not None
        notice = ""
        if mark in ("CHECKPOINT", "RESPAWN") and event in ("SessionStart", "PromptSubmit"):
            tok_k = round(reading["tokens"] / 1000)
            ceil_k = round(reading["ceiling"] / 1000)
            if opted_out:
                notice = (
                    "Agentik context meter reached RESPAWN (%dk/%dk tokens). "
                    "Auggie automatic handover is off. To switch manually, save a handover "
                    "with ## Next act and use agentik harness respawn --handover FILE."
                    % (tok_k, ceil_k)
                )
            elif at_a_tool_alone:
                notice = ""
            elif mark == "RESPAWN":
                notice = (
                    "Agentik context meter reached RESPAWN (%dk/%dk tokens). "
                    "Write a concise handover with ## Next act and run agentik harness respawn "
                    "--handover FILE. When work is finished, write 'Wait for the next user request.' "
                    "as the next act."
                    % (tok_k, ceil_k)
                )
            else:
                notice = (
                    "Agentik context meter reached CHECKPOINT (%dk/%dk tokens). "
                    "Finish the current unit cleanly and prepare handover before %dk."
                    % (tok_k, ceil_k, round(reading["ceiling"] * reading["respawn_pct"] / 1000))
                )
        resp = {"continue": True} if event == "PostToolUse" else {"systemMessage": line, "continue": True}
        if supervised:
            from .auggie_session import observe
            # Still observe idle and pending approvals when automatic handover is disabled.
            resp.update(observe(event, payload, contract.session_id, None if opted_out else mark,
                                env, reading["workspace"]))
        if notice:
            resp["hookSpecificOutput"] = {
                "hookEventName": sent,
                "additionalContext": notice,
            }
        return resp

    return {"continue": True}


def handle_hook_event(event, payload, env=None, host="auto", driver=None):
    resolved = pretool.resolve_host(event, payload, env, driver if driver is not None else host)

    if resolved == "auggie":
        return handle_auggie_hook_event(event, payload, env=env)

    if event in ("SessionStart", "PreInvocation"):
        return _handle_session_or_pre_invocation(event, payload, env=env)
    if event == "PreToolUse":
        return _handle_pre_tool_use(payload, env=env)
    if event == "PostToolUse":
        return _handle_post_tool_use(payload, env=env)
    if event == "PostInvocation":
        return _handle_post_invocation(payload, env=env)
    if event == "Stop":
        return _handle_stop(payload, env=env)
    return {}


def _is_stdout(out):
    """Whether `out` is this process's own standard output, which a host reads."""
    try:
        return out.fileno() == 1
    except (AttributeError, OSError, ValueError):
        return False


def cmd_hook(args, out, err):
    """The hook. A PreToolUse's guards run in a process of their own, whose parent holds the
    deadline and alone answers the host: the runner starts the two before this module is imported,
    and a hook reached another way starts them here. A library call, its `out` no host's, runs
    them in place."""
    env = getattr(args, "_env", None)
    host = getattr(args, "driver", None) or getattr(args, "host", "auto") or "auto"
    if args.event == "PreToolUse" and not guardproc.held() and _is_stdout(out):
        return pretool.run(
            lambda: _run_hook(args.event, env, host, sys.stdout, sys.stderr), env, host)
    return _run_hook(args.event, env, host, out, err)


def _payload(raw):
    """(the payload, None), or ({}, why) where `raw` is no JSON object."""
    try:
        doc = json.loads(raw)
        drivers._check_doc_depth(doc)
    except RecursionError:
        return {}, "is nested too deep"
    except ValueError:
        return {}, "is not JSON" if raw.strip() else "is empty"
    return (doc, None) if isinstance(doc, dict) else ({}, "is no JSON object")


def _run_hook(event, env, host, out, err):
    """Read the payload and answer it. A PreToolUse's exception is a denial, the whole answer
    (R21): both hosts let a call run whose hook ended in a traceback. So is a PreToolUse payload
    that is no JSON object (row s2-spawn-payload-fail-closed R2); another event reads it as {}."""
    payload = {}
    try:
        payload, unread = _payload(sys.stdin.read())
        if event == "PreToolUse":
            pretool.note_call(payload, env, host)
            if unread:
                said, why, code = pretool.denial(
                    pretool.UNREAD, pretool.call_of(payload, env, host), what=unread)
                err.write(why)
                out.write(said)
                return code
        said, code = json.dumps(handle_hook_event(event, payload, env=env, host=host)) + "\n", 0
    except Exception as e:  # noqa: BLE001 - fails closed
        if event != "PreToolUse":
            raise
        call = pretool.call_of(payload, env, host)
        said, why, code = pretool.denial(pretool.RAISED, call, error=type(e).__name__)
        err.write(why)
    out.write(said)
    return code
