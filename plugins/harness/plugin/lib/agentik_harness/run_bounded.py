"""`agentik harness run-bounded`: run a noisy command, spill its full output, print a bounded summary.

The child's stdout and stderr go, merged and unaltered, to
`$XDG_STATE_HOME/agentik-harness/sessions/<cid>/logs/<step>-<slug>.log` (mode 0600), and
at most `--max-bytes` (default 4,096) reach stdout: one header line (exit code, wall
time, line and byte totals), the first and last lines, failure lines from the elided
middle, and the log path on its own copy-safe line. The child's exit code is returned
unchanged (`128 + N` when signal N ended it; 127 and 126 when the command is missing or
not executable, as a shell reports them).
"""

import os
import re
import subprocess
import time
from collections import deque

from .band import session_dir, valid_conversation_id
from .yaml_lite import load_merged_preferences

__all__ = ["DEFAULT_MAX_BYTES", "cmd_run_bounded", "run_bounded", "summarize"]

DEFAULT_MAX_BYTES = 4096
MIN_MAX_BYTES = 512
LINE_CLIP = 240
_SLUG_RE = re.compile(r"[^A-Za-z0-9]+")
_FAIL_RE = re.compile(
    r"(\bFAIL(?:ED|URE)?\b|\bERROR\b|Error:|Traceback \(most recent call last\)|"
    r"\bpanic:|\bfailed\b|AssertionError|\*\*\* )"
)


def _slug(argv, label=None):
    words = list(argv)
    if len(words) >= 3 and os.path.basename(words[0]) in ("sh", "bash", "zsh") and words[1] == "-c":
        words = words[2].split()
    raw = label or " ".join(os.path.basename(a) if i == 0 else a for i, a in enumerate(words[:2]))
    slug = _SLUG_RE.sub("-", raw).strip("-").lower()
    return (slug or "command")[:40]


def _log_path(cid, slug, env):
    ldir = os.path.join(session_dir(cid, env), "logs")
    os.makedirs(ldir, mode=0o700, exist_ok=True)
    step = time.strftime("%Y%m%d-%H%M%S", time.localtime())
    for n in range(1000):
        name = "%s-%s.log" % (step, slug) if n == 0 else "%s-%d-%s.log" % (step, n, slug)
        path = os.path.join(ldir, name)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue
        return path, fd
    raise OSError("no free log name under %s" % ldir)


def _clip(line):
    return line if len(line) <= LINE_CLIP else line[: LINE_CLIP - 3] + "..."


def _fmt_bytes(n):
    return "{:,} B".format(n)


_LINE_BREAK = re.compile(r"[\n\v\f\x1c-\x1e\x85\u2028\u2029]")


def _log_lines(stream):
    """Match splitlines after universal newline decoding, even for giant records."""
    pending = ""
    for chunk in iter(lambda: stream.read(65536), ""):
        start = 0
        for end in _LINE_BREAK.finditer(chunk):
            yield pending + chunk[start:min(end.start(), start + LINE_CLIP + 1 - len(pending))]
            pending = ""
            start = end.end()
        pending += chunk[start:start + LINE_CLIP + 1 - len(pending)]
    if pending:
        yield pending


def summarize(lines, total_bytes, rc, elapsed, display, log_path, max_bytes=DEFAULT_MAX_BYTES,
              head=15, tail=35, fail_max=10):
    """Return the bounded summary text (always at most `max_bytes` UTF-8 bytes)."""
    max_bytes = max(MIN_MAX_BYTES, int(max_bytes))
    if min(head, tail, fail_max) < 0:
        raise ValueError("line counts must be non-negative")
    head, tail = min(head, max_bytes), min(tail, max_bytes)
    first, last, failures = [], deque(maxlen=tail), []
    count = 0
    for count, line in enumerate(lines, start=1):
        clipped = _clip(line)
        if count <= head:
            first.append(clipped)
        elif rc and len(failures) < fail_max and _FAIL_RE.search(clipped):
            failures.append((count, clipped))
        last.append(clipped)
    last = list(last)
    header = "run-bounded: exit %d in %.1fs, %d line%s, %s: %s" % (
        rc, elapsed, count, "" if count == 1 else "s", _fmt_bytes(total_bytes), display)
    footer = "full log:\n    %s" % log_path

    def build(h, t, f):
        body = []
        if count <= h + t:
            body.extend(first[:h])
            if count > h:
                body.extend(last[-(count - h):])
        else:
            body.append("--- first %d lines ---" % h)
            body.extend(first[:h])
            # Failure rows are shed before either edge shrinks.
            fails = [line for number, line in failures[:f] if number <= count - t]
            note = "--- %d lines elided" % (count - h - t)
            body.append(note + ("; failure lines: ---" if fails else " ---"))
            body.extend(fails)
            if t:
                body.append("--- last %d lines ---" % t)
                body.extend(last[-t:])
        return "\n".join([_clip(header)] + body + [footer]) + "\n"

    h, t, f = head, tail, fail_max
    text = build(h, t, f)
    while len(text.encode("utf-8")) > max_bytes and (h or t or f):
        # Shed failure lines first, then the head, keeping the tail longest.
        if f:
            f -= 1
        elif h > 3 and h * 2 >= t:
            h -= 1
        elif t:
            t -= 1
        elif h:
            h -= 1
        text = build(h, t, f)
    if len(text.encode("utf-8")) > max_bytes:
        text = text.encode("utf-8")[: max_bytes - 1].decode("utf-8", "ignore") + "\n"
    return text


def _resolve_max_bytes(flag, env, cwd):
    if flag is not None:
        return int(flag)
    raw = env.get("AGENTIK_BOUNDED_MAX_BYTES")
    if raw and raw.strip().isdigit():
        return int(raw.strip())
    prefs, _ = load_merged_preferences(cwd=cwd, env=env)
    return int((prefs.get("context") or {}).get("bounded_output_max_bytes", DEFAULT_MAX_BYTES))


def run_bounded(argv, env=None, cid=None, label=None, max_bytes=None, cwd=None, head=15, tail=35):
    """Run `argv`, spill its merged output, and return `(rc, summary_text, log_path)`."""
    env = os.environ if env is None else env
    cwd = cwd or os.getcwd()
    cid = cid or env.get("ANTIGRAVITY_CONVERSATION_ID") or "local"
    limit = _resolve_max_bytes(max_bytes, env, cwd)
    log_path, fd = _log_path(cid, _slug(argv, label), env)
    display = " ".join(argv)
    start = time.monotonic()
    with os.fdopen(fd, "wb") as logf:
        try:
            proc = subprocess.Popen(argv, stdout=logf, stderr=subprocess.STDOUT, cwd=cwd, env=dict(env))
        except FileNotFoundError:
            logf.write(("run-bounded: command not found: %s\n" % argv[0]).encode("utf-8"))
            rc = 127
        except OSError as exc:
            logf.write(("run-bounded: cannot execute %s: %s\n" % (argv[0], exc)).encode("utf-8", "replace"))
            rc = 126
        else:
            try:
                rc = proc.wait()
            except KeyboardInterrupt:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                rc = 130
    if rc < 0:
        rc = 128 + (-rc)
    elapsed = time.monotonic() - start
    with open(log_path, encoding="utf-8", errors="replace") as fh:
        total_bytes = os.fstat(fh.fileno()).st_size
        text = summarize(_log_lines(fh), total_bytes, rc, elapsed, display, log_path,
                         max_bytes=limit, head=head, tail=tail)
    return rc, text, log_path


def cmd_run_bounded(args, out, err):
    env = getattr(args, "_env", None)
    env = os.environ if env is None else env
    argv = list(args.argv or [])
    if argv and argv[0] == "--":
        argv = argv[1:]
    if not argv:
        err.write("run-bounded: name a command to run, for example:\n")
        err.write("    agentik harness run-bounded -- make check\n")
        return 2
    if args.head < 0 or args.tail < 0:
        err.write("run-bounded: --head and --tail must be non-negative\n")
        return 2
    if args.max_bytes is not None and args.max_bytes < MIN_MAX_BYTES:
        err.write("run-bounded: --max-bytes must be at least %d\n" % MIN_MAX_BYTES)
        return 2
    cid = args.conversation_id or env.get("ANTIGRAVITY_CONVERSATION_ID") or "local"
    if not valid_conversation_id(cid):
        err.write(
            "run-bounded: conversation id %r is not a safe id (letters, digits, `_`, `.`, `-`; "
            "no `..`)\n" % cid
        )
        return 2
    try:
        rc, text, _ = run_bounded(
            argv, env=env, cid=cid, label=args.label, max_bytes=args.max_bytes,
            head=args.head, tail=args.tail,
        )
    except OSError as exc:
        err.write("run-bounded: cannot write the log: %s\n" % exc)
        return 2
    out.write(text)
    return rc
