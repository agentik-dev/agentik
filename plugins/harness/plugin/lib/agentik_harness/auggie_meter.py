"""Auggie model and usage policy for the standalone harness."""
import errno
import json
import os
import re
import stat
import time
from collections import namedtuple

from ._auggie_windows import STANDARD, WIDE, WINDOWS
from .band import valid_conversation_id


FALLBACK = 140000
TAILS = (262144, 4194304)   # bytes of a session log's end: the first read, and the second where it finds no count
# `path` and `mtime` are those of the one plain file that holds the conversation, else None.
Log = namedtuple("Log", "tokens reason window path mtime")
_MARKER = re.compile(r"\[1m\]\s*$", re.IGNORECASE)


def parent_event(payload, env):
    """Only the main session can share its readings and model across events."""
    return (not payload.get("agent_id") and not payload.get("parent_session_id")
            and env.get("AGENTIK_ROLE") in (None, "", "driver"))


def model_id(payload):
    model = payload.get("model")
    raw = model.get("id") if isinstance(model, dict) else model
    for value in (raw, payload.get("modelName")):
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _ceiling_of(window):
    return WIDE if window >= 1000000 else STANDARD


def ceiling_for(model, context, window=None):
    """Match session models.window_of and window_class, with a separate unknown default.
    `window` is the one that the host's log states, and comes before the model's name."""
    override = context.get("auggie_ceiling_tokens")
    if type(override) is int and override > 0:
        return override
    if window:
        return min(_ceiling_of(window), window * 9 // 10)
    if isinstance(model, str):
        marked = _MARKER.search(model)
        for family in re.split(r"[^a-z0-9]+", _MARKER.sub("", model.strip().lower())):
            if family in WINDOWS:
                window = WINDOWS.get(family + "-1m", WINDOWS[family]) if marked else WINDOWS[family]
                return _ceiling_of(window)
    return FALLBACK


def _count(usage):
    """Reject an invalid reading as a unit. JSON counts must be exact integers."""
    if not isinstance(usage, dict):
        return None
    fields = ("input_tokens", "output_tokens", "cache_read_tokens",
              "cache_read_input_tokens", "cache_creation_input_tokens", "total_tokens")
    counts = {k: usage[k] for k in fields if k in usage}
    if not counts or any(type(n) is not int or not 0 <= n <= 2**53 for n in counts.values()):
        return None
    if "total_tokens" in counts:
        return counts["total_tokens"]
    if "cache_read_tokens" in counts:
        counts.pop("cache_read_input_tokens", None)
    total = sum(counts.values())
    return total if total <= 2**53 else None


def payload_tokens(payload):
    window = payload.get("context_window")
    if isinstance(window, dict):
        current = _count(window.get("current_usage"))
        if current is not None:
            return current
    return _count(payload.get("usage"))


def _line_count(doc):
    """One line's count: `message.usage.totalTokens`, as Auggie 1.3.1 writes it, else the older shapes.
    `message.detailedContextUsage` is an estimate by part and never the count."""
    message = doc.get("message")
    usage = message.get("usage") if isinstance(message, dict) else None
    total = usage.get("totalTokens") if isinstance(usage, dict) else None
    if type(total) is int and 0 <= total <= 2**53:
        return total
    return _count(doc.get("usage"))


def _line_window(doc):
    message = doc.get("message")
    detail = message.get("detailedContextUsage") if isinstance(message, dict) else None
    window = detail.get("maxContextTokens") if isinstance(detail, dict) else None
    return window if type(window) is int and 1 < window <= 2**53 else None


def _tail_reading(tail):
    """The newest count in `tail`, or None and why there is none, and the newest valid window. A count
    that is there and is no count makes the log invalid; lines that hold none yet, such as a first
    prompt, do not."""
    parsed = wrong = False
    tokens = window = None
    for raw in reversed(tail.split(b"\n")):
        try:
            doc = json.loads(raw)
        except (ValueError, RecursionError, OverflowError):
            continue
        if isinstance(doc, dict):
            tokens = _line_count(doc) if tokens is None else tokens
            window = _line_window(doc) if window is None else window
            if tokens is not None and window is not None:
                break
            message = doc.get("message")
            parsed = True
            wrong = wrong or bool(doc.get("usage") or isinstance(message, dict) and message.get("usage"))
    reason = None if tokens is not None else "no count yet" if parsed and not wrong else "invalid session log"
    return tokens, reason, window


def _open_log(root, folder, name):
    """`name` in one folder of the open folder `root`. A folder that is a link, or whose name no file
    system takes, counts as absent; a log that is a link raises another error."""
    try:
        at = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root)
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR, errno.ENAMETOOLONG):
            raise FileNotFoundError(errno.ENOENT, "no such session folder") from None
        raise
    try:
        return os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=at)
    finally:
        os.close(at)


def _folders_with(root, name):
    """The folders directly in `root` that hold a regular file `name`, two at most. No link counts."""
    found = []
    with os.scandir(root) as entries:
        for entry in entries:
            try:
                if (entry.is_dir(follow_symlinks=False) and stat.S_ISREG(os.stat(
                        os.path.join(entry.name, name), dir_fd=root, follow_symlinks=False).st_mode)):
                    found.append(entry.name)
            except OSError:
                continue
            if len(found) > 1:
                break
    return found


def log_reading(workspace, sid, env):
    """Newest valid usage and an absence reason."""
    return read_log(workspace, sid, env)[:2]


def read_log(workspace, sid, env):
    """The conversation's log: its newest valid usage or an absence reason, its newest valid window,
    its path and the time of its last write. Read the last 256 KiB plus a delimiter and, where they
    hold no count, the last 4 MiB: one line, such as a tool's result, can be longer than the first.

    Auggie 1.3.1 names a session's folder by its workspace: `--`, the path without its first `/` and
    with `-` for each other one, `--`. How it writes any other character, and which spelling of the
    path it takes, is not known, so the one folder that holds this conversation's log is next."""
    if not workspace or not isinstance(sid, str) or not valid_conversation_id(sid):
        return Log(None, "session path unavailable", None, None, None)
    folder = "--%s--" % os.path.abspath(workspace)[1:].replace(os.sep, "-")
    path = os.path.join(env.get("HOME") or os.path.expanduser("~"), ".augment", "sessions-v2")
    name = sid + ".jsonl"
    try:
        root = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            try:
                fd = _open_log(root, folder, name)
            except FileNotFoundError:
                found = _folders_with(root, name)
                if len(found) > 1:
                    return Log(None, "more than one session log", None, None, None)
                if not found:
                    raise
                folder = found[0]
                fd = _open_log(root, folder, name)
        finally:
            os.close(root)
        with os.fdopen(fd, "rb") as f:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                return Log(None, "invalid session log", None, None, None)
            for limit in TAILS:
                whole = st.st_size <= limit
                f.seek(0 if whole else st.st_size - limit - 1)
                tail = f.read(limit if whole else limit + 1)
                tokens, reason, window = _tail_reading(tail if whole else tail.partition(b"\n")[2])
                if tokens is not None or whole:
                    break
    except FileNotFoundError:
        return Log(None, "missing session log", None, None, None)
    except (OSError, ValueError):
        return Log(None, "unreadable session log", None, None, None)
    if not st.st_size:
        reason = "empty session log"
    elif tokens is None and not whole:
        reason = "no count in the last 4 MiB"
    return Log(tokens, reason, window, os.path.join(path, folder, name), st.st_mtime)


def read_snapshot(path):
    """A launch record or display sample should fit comfortably within 64 KiB."""
    limit = 65536
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return {}
            raw = f.read(limit + 1)
        doc = json.loads(raw) if len(raw) <= limit else None
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError, RecursionError, OverflowError):
        return {}


def unavailable(reason):
    return dict(estimated_tokens=None, ceiling_tokens=None, ratio=None, mark=None, reason=reason)


def display_context(matches):
    """Display the latest hook decision for at most three minutes. Never used by Stop."""
    if not matches:
        return unavailable("no matching hook sample")
    # Native and normalized IDs can alternate. Order before checking usage so
    # a newer unmeasured turn also supersedes the previous measurement.
    now = round(time.time(), 3)
    stamps = [sample.get("updated_at_epoch") for sample in matches]
    if any(type(t) not in (int, float) or not 0 < t <= now for t in stamps):
        return unavailable("invalid hook time")
    latest = max(stamps)
    if latest < now - 180:
        return unavailable("stale hook measurement")
    if stamps.count(latest) != 1:
        return unavailable("ambiguous hook time")
    sample = matches[stamps.index(latest)]
    tokens = sample.get("estimated_tokens")
    ceiling = sample.get("ceiling_tokens")
    mark = sample.get("mark")
    if tokens is None:
        return unavailable("no hook measurement")
    if (type(tokens) is not int or not 0 <= tokens <= 2**53
            or type(ceiling) is not int or not 0 < ceiling <= 2**53
            or mark not in ("OK", "CHECKPOINT", "RESPAWN")):
        return unavailable("invalid hook measurement")
    return dict(estimated_tokens=tokens, ceiling_tokens=ceiling, ratio=tokens / ceiling, mark=mark)
