"""agentik_runner.stream_host: a Claude Code session held with streamed input and output.

The host adapter for `claude -p --input-format stream-json --output-format stream-json`
(design/53 section 9): the argument list, the child's environment, the one line a user
message is on standard input, and a reader of the output stream that yields a closed set of
events. Every piece is pure: nothing here starts a process, reads a clock or writes a file;
the process that uses them is the caller's.
"""

from __future__ import annotations

import json
import re
from collections import Counter, OrderedDict
from dataclasses import dataclass
from typing import NamedTuple


class StreamHostError(ValueError):
    """A configuration or a message refused; the text names the value."""


# --- the argument list (R2) ------------------------------------------------------------

_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
# The modes a service session runs, by exact match: every other value is refused, so no other
# spelling of `bypassPermissions` (asks nothing at all) or `auto` (passes what its classifier
# passes, whatever the allowlist holds; design/53 section 9, the spike's b2) gets through.
ALLOWED_MODES = ("dontAsk", "acceptEdits", "plan", "manual")
# Each option that takes one value is one argument, `--flag=value`, so a value that starts
# with `-` cannot be read as an option of its own.
HEAD = ("-p", "--input-format=stream-json", "--output-format=stream-json", "--verbose",
        "--include-hook-events")


@dataclass(frozen=True)
class ServiceConfig:
    """What the argument list and the environment read. A tool list is a sequence of texts,
    joined with commas as `claude` takes it (`["Read", "Grep", "Bash(git log *)"]`); one
    string is refused, since an entry such as `Bash(git log *)` holds spaces and cannot be
    split (R7 of rr2). None, or an empty sequence, leaves the option out."""
    session_id: str
    model: str
    permission_mode: str = "dontAsk"
    allowed_tools: object = None
    disallowed_tools: object = None
    settings: str | None = None
    effort: str | None = None
    max_turns: int | None = None
    append_system_prompt: str | None = None
    chain: str | None = None
    profile: str | None = None


def _text(name, value):
    """N6 (review 2): an optional text is None or a string with no NUL, else refused."""
    if value is not None and (not isinstance(value, str) or "\x00" in value):
        raise StreamHostError(f"{name} {value!r}: not a text without a NUL")


def _tools(value):
    if value is None:
        items = []
    elif isinstance(value, str):
        raise StreamHostError(f"tool list {value!r}: one string; a tool list is a sequence of texts")
    elif isinstance(value, (bytes, bytearray, dict)) or not hasattr(value, "__iter__"):
        raise StreamHostError(f"tool list {value!r}: not a sequence of texts")
    else:
        items = list(value)
    for item in items:
        _text("tool list item", item)
        if item and item.lstrip().startswith("-"):
            raise StreamHostError(f"tool list item {item!r}: starts with `-`")
    return ",".join(i for i in items if i) or None


def check(cfg: ServiceConfig) -> None:
    """Raise StreamHostError, naming the value, for a configuration a service session refuses."""
    sid = cfg.session_id
    if not isinstance(sid, str) or not _UUID.fullmatch(sid):
        raise StreamHostError(f"session id {sid!r}: not a UUID (8-4-4-4-12 hex digits)")
    if not isinstance(cfg.model, str) or not cfg.model.strip():
        raise StreamHostError(f"model {cfg.model!r}: empty; a service session names its model")
    for name in ("model", "settings", "effort", "append_system_prompt", "chain", "profile"):
        _text(name.replace("_", " "), getattr(cfg, name))
    mode = cfg.permission_mode
    if not isinstance(mode, str) or mode not in ALLOWED_MODES:
        raise StreamHostError(f"permission mode {mode!r}: refused for a service session, "
                              f"which runs one of {', '.join(ALLOWED_MODES)}")
    _tools(cfg.allowed_tools)
    _tools(cfg.disallowed_tools)
    turns = cfg.max_turns
    if turns is not None and (isinstance(turns, bool) or not isinstance(turns, int) or turns < 1):
        raise StreamHostError(f"max turns {turns!r}: not a positive whole number")


def argv(cfg: ServiceConfig, program: str = "claude") -> list:
    """The child's argument list, the program first."""
    check(cfg)
    out = [program, *HEAD, "--session-id=" + cfg.session_id, "--model=" + cfg.model,
           "--permission-mode=" + cfg.permission_mode, "--permission-prompts=none"]
    for flag, value in (("--allowedTools", _tools(cfg.allowed_tools)),
                        ("--disallowedTools", _tools(cfg.disallowed_tools)),
                        ("--settings", cfg.settings), ("--effort", cfg.effort),
                        ("--max-turns", None if cfg.max_turns is None else str(cfg.max_turns)),
                        ("--append-system-prompt", cfg.append_system_prompt)):
        if value:
            out.append(flag + "=" + value)
    return out


# --- the environment (R3) --------------------------------------------------------------

# The service mark (the session plugin's test of a supervised main thread), and the two
# names a configuration may set. The plugin's variables are written whole, as the boundary
# test masks them.
SERVICE_VAR = "CLAUDE_SESSION_SERVICE"
CHAIN_VAR = "CLAUDE_SESSION_CHAIN"
PROFILE_VAR = "CLAUDE_SESSION_PROFILE"
# The starter's own session: Claude Code's marks, and the plugin's names that would make
# the child read as the starter's helper, at its depth, under its profile, config or chain,
# or bound by its turn limit and model (as `launch.SCRUB` drops them for a launched child),
# and the relay's row name, which would make the child read as that row's worker (R2 of rr2).
# The chain and the profile are set again where the configuration names them.
DROPPED_PREFIX = "CLAUDE_CODE_"
DROPPED = frozenset({"CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT",
                     "CLAUDE_SESSION_HELPER", "CLAUDE_SESSION_DEPTH",
                     "CLAUDE_SESSION_PROFILE", "CLAUDE_SESSION_CONFIG",
                     "CLAUDE_SESSION_CHAIN",
                     "CLAUDE_SESSION_MAX_TURNS",
                     "CLAUDE_SESSION_MODEL",
                     "RELAY_ROW"})


def environment(starter, cfg: ServiceConfig) -> dict:
    """The child's environment from the starter's (a mapping, not read here)."""
    check(cfg)
    env = {k: v for k, v in starter.items() if k not in DROPPED and not k.startswith(DROPPED_PREFIX)}
    env[SERVICE_VAR] = cfg.session_id
    if cfg.chain:
        env[CHAIN_VAR] = cfg.chain
    if cfg.profile:
        env[PROFILE_VAR] = cfg.profile
    return env


# --- the message (R4) ------------------------------------------------------------------

MESSAGE_LIMIT = 256 * 1024     # the text's bytes in UTF-8


def message(text: str) -> str:
    """The one line a user message is on standard input, its line feed included. Every
    character outside ASCII is escaped, so no separator `claude` might split on is left
    in the line."""
    if not isinstance(text, str):
        raise StreamHostError(f"message {text!r}: not text but {type(text).__name__}")
    if not text.strip():
        raise StreamHostError(f"message {text!r}: empty")
    size = len(text.encode("utf-8", "surrogatepass"))
    if size > MESSAGE_LIMIT:
        raise StreamHostError(f"message of {size} bytes: over the bound of {MESSAGE_LIMIT}")
    obj = {"type": "user", "message": {"role": "user", "content": text},
           "parent_tool_use_id": None, "session_id": ""}
    return json.dumps(obj, ensure_ascii=True, separators=(",", ":")) + "\n"


# --- the reader (R5) -------------------------------------------------------------------

# The heads of the session plugin's meter lines, copied from agentik-session's `hooks.py`:
# the meter's `CHECKPOINT: <pct>% context ...`, the burst's `BURST_HEAD`, and `EXIT_RULE` and
# `PLAIN_EXIT`, which open `EXIT:`. A line of a hook's response that starts with one is
# the signal; the same words inside a line are not.
CHECKPOINT_HEADS = ("CHECKPOINT:", "CHECKPOINT at a burst's end")
EXIT_HEAD = "EXIT:"
KINDS = ("init", "turn_end", "denied", "checkpoint", "exit", "hook", "rate_limit")
LINE_LIMIT = 16 * 1024 * 1024  # bytes; a result is a few kilobytes, a tool's output more
SUMMARY = 200                  # characters of a tool input's summary
HELD_CALLS = 256               # tool calls held by id for `denied`, the oldest let go first
ID_LIMIT = 256                 # characters of a held call's id; a longer one is not held (N3)


class Event(NamedTuple):
    kind: str       # one of KINDS
    data: dict


def _str(v):
    return v if isinstance(v, str) else None


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def summary(tool_input) -> str:
    """A tool call's input in one short line: its command, path or pattern, else its JSON."""
    if isinstance(tool_input, dict):
        for k in ("command", "file_path", "path", "pattern", "url", "prompt"):
            if isinstance(tool_input.get(k), str):
                text = tool_input[k]
                break
        else:
            text = json.dumps(tool_input, sort_keys=True, default=str)
    else:
        text = "" if tool_input is None else str(tool_input)
    text = " ".join(text.split())
    return text if len(text) <= SUMMARY else text[:SUMMARY - 3] + "..."


def _texts(output: str):
    """A hook's own text in its response: `systemMessage` and `hookSpecificOutput`'s
    `additionalContext` where the response is JSON, else the raw text. No other key is read:
    `updatedInput` and `permissionDecisionReason` carry text the model wrote."""
    try:
        obj = json.loads(output)
    except (ValueError, RecursionError):
        return [output]
    if not isinstance(obj, dict):
        return []
    spec = obj.get("hookSpecificOutput")
    found = [obj.get("systemMessage"), spec.get("additionalContext") if isinstance(spec, dict) else None]
    return [t for t in found if isinstance(t, str)]


def _lines(text: str):
    """The lines of a text, split at a line feed alone, one trailing carriage return taken off:
    no other separator (U+2028, a form feed, U+0085, a lone carriage return) opens a line."""
    for line in text.split("\n"):
        yield line[:-1] if line.endswith("\r") else line


class StreamReader:
    """Fed the output stream's bytes as they arrive, in pieces of any size; `feed` and
    `close` return the events each completed line gives. Never raises on input: what it
    cannot read it counts, by type in `dropped` and by fault in `faults` (`not_json`,
    `no_type`, `cut`, `over_long`, and `unreadable` for an event its handler could not read,
    such as one nested past the recursion limit). It holds at most one partial line, and the
    last `HELD_CALLS` tool calls' summaries by id, so `denied` names the call it denies."""

    def __init__(self, line_limit: int = LINE_LIMIT):
        self.line_limit = line_limit
        self.dropped = Counter()
        self.faults = Counter()
        self._buf = bytearray()
        self._skipping = False
        self._held = OrderedDict()   # tool_use id -> its input's summary
        self._wake = None            # (command uuid, source) of a wake, until its turn or its command ends

    def feed(self, data) -> list:
        if isinstance(data, str):
            data = data.encode("utf-8", "surrogatepass")
        data = bytes(data)
        out = []
        start = 0
        while start <= len(data):
            nl = data.find(b"\n", start)
            piece = data[start:] if nl < 0 else data[start:nl]
            if not self._skipping:
                if len(self._buf) + len(piece) > self.line_limit:
                    self._buf = bytearray()
                    self._skipping = True
                    self.faults["over_long"] += 1
                else:
                    self._buf += piece
            if nl < 0:
                break
            if not self._skipping:
                self._line(bytes(self._buf), out)
            self._buf = bytearray()
            self._skipping = False
            start = nl + 1
        return out

    def close(self) -> list:
        """End of input: a partial line left is cut, counted and dropped."""
        if self._buf.strip() and not self._skipping:
            self.faults["cut"] += 1
        self._buf = bytearray()
        self._skipping = False
        return []

    def _line(self, raw: bytes, out: list) -> None:
        if not raw.strip():
            return
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            self.faults["not_json"] += 1
            return
        if not isinstance(obj, dict) or not isinstance(obj.get("type"), str):
            self.faults["no_type"] += 1
            return
        kind = obj["type"]
        if kind == "system":
            sub = obj.get("subtype")
            handler = {"init": self._init, "hook_started": self._hook,
                       "hook_response": self._hook_response,
                       "permission_denied": self._denied}.get(sub) if isinstance(sub, str) else None
            name = "system/%s" % (sub if isinstance(sub, str) else "?")
        else:
            handler = {"result": self._result, "rate_limit_event": self._rate_limit,
                       "assistant": self._assistant, "command_lifecycle": self._lifecycle}.get(kind)
            name = kind
        try:
            events = handler(obj) if handler else []
        except Exception:  # noqa: BLE001 - never raise on input (B1): a fault is counted
            self.faults["unreadable"] += 1
            return
        if events:
            out.extend(events)
        else:
            self.dropped[name] += 1

    def _init(self, o):
        return [Event("init", {"session_id": _str(o.get("session_id")), "model": _str(o.get("model")),
                               "permission_mode": _str(o.get("permissionMode"))})]

    def _hook(self, o):
        return [Event("hook", {"event": _str(o.get("hook_event")), "name": _str(o.get("hook_name"))})]

    def _hook_response(self, o):
        text = o.get("output") if isinstance(o.get("output"), str) and o.get("output") else o.get("stdout")
        if not isinstance(text, str):
            return []
        event = _str(o.get("hook_event"))
        out = []
        for t in _texts(text):
            for line in _lines(t):
                if line.startswith(CHECKPOINT_HEADS):
                    out.append(Event("checkpoint", {"line": line, "hook_event": event}))
                elif line.startswith(EXIT_HEAD):
                    out.append(Event("exit", {"line": line, "hook_event": event}))
        return out

    def _assistant(self, o):
        """Holds each tool call's summary by id; yields nothing (the type is counted dropped)."""
        msg = o.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        for block in content if isinstance(content, list) else []:
            if (isinstance(block, dict) and block.get("type") == "tool_use" and isinstance(block.get("id"), str)
                    and len(block["id"]) <= ID_LIMIT):
                self._held.pop(block["id"], None)
                self._held[block["id"]] = summary(block.get("input"))
                while len(self._held) > HELD_CALLS:
                    self._held.popitem(last=False)
        return []

    def _lifecycle(self, o):
        """A wake's start marks the turn it starts as self-started; the same command in any
        other state clears the mark, so a wake that ends with no turn marks no later turn
        (B3, review 2); yields nothing."""
        source = o.get("wakeup_source")
        state = o.get("state")
        uuid = _str(o.get("command_uuid"))
        if state == "started":
            if isinstance(source, str) and source:
                self._wake = (uuid, source)
        elif self._wake is not None and self._wake[0] == uuid:
            self._wake = None
        return []

    def _denied(self, o):
        uid = _str(o.get("tool_use_id"))
        if uid is not None and uid in self._held:
            text = self._held[uid]
        else:
            given = o.get("tool_input")
            text = summary(given if given is not None else o.get("message"))
        return [Event("denied", {"tool": _str(o.get("tool_name")), "tool_use_id": uid,
                                 "reason": _str(o.get("decision_reason_type")), "summary": text})]

    def _result(self, o):
        wake, self._wake = self._wake, None   # cleared first, so a fault below leaves no mark (N4)
        denials = o.get("permission_denials")
        denials = [{"tool": _str(d.get("tool_name")), "tool_use_id": _str(d.get("tool_use_id")),
                    "summary": summary(d.get("tool_input"))}
                   for d in (denials if isinstance(denials, list) else []) if isinstance(d, dict)]
        origin = o.get("origin")
        source = None
        if isinstance(origin, dict):
            source = _str(origin.get("kind")) or _str(origin.get("producer")) or "unknown"
        elif origin is not None:
            source = "unknown"
        elif wake is not None:
            source = wake[1]
        usage = o.get("model_usage_since_last_result")
        return [Event("turn_end", {
            "session_id": _str(o.get("session_id")), "subtype": _str(o.get("subtype")),
            "is_error": o.get("is_error") is True, "num_turns": _num(o.get("num_turns")),
            "stop_reason": _str(o.get("stop_reason")),
            "usage": usage if isinstance(usage, dict) else None,
            "cost_usd": _num(o.get("total_cost_usd")), "denials": denials,
            "self_started": source is not None, "origin": source})]

    def _rate_limit(self, o):
        info = o.get("rate_limit_info")
        return [Event("rate_limit", dict(info) if isinstance(info, dict) else {})]
