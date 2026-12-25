"""One shard: its argv behind the wall, its environment, its process group, its record.

`run_shard` is the one function of this row that starts the CLI, and it starts only the
path it is handed. It prints nothing: it returns a `ShardResult`. The key is asked for once,
at the spawn, and goes into the child's environment alone: never an argument, a file, a
record or a return value. The record is `<state>/runs/<fanout>-<NN>/run.json`, written at
the start and rewritten by one rename at the end; the result and stderr sit beside it.
Folders are 0700 and files 0600.
"""
import collections
import datetime
import json
import math
import os
import queue
import select
import signal
import subprocess
import sys
import threading
import time
import unicodedata

from . import argv as _argv
from . import classify as _classify
from . import env as _env
from . import proc as _proc
from . import runs as _runs
from . import types as _types

# al25 R8: `session_id`, the turn's own where its session was kept; `resumed`, for a turn run
# as `--resume`, whether it read a result line of a turn that started
ShardResult = collections.namedtuple(
    "ShardResult", "label type state cost_usd estimated result_path reason model session_id "
    "resumed", defaults=(None, None))

SCHEMA = "agentik.api.run/1"

# The CLI's ceiling is checked between requests, so the request that crosses it still
# completes: a $0.01 cap spent $0.0117. The grant is deflated by this factor.
OVERSHOOT_FACTOR = 1.35

# A wall's own failure, before the CLI starts, is an exit in the sysexits range with
# nothing on stdout (a profile the kernel refuses exits 65); the CLI always answers an
# `--output-format json` run with an envelope or exits outside that range.
WALL_EXITS = range(64, 79)

# Between TERM and KILL to the shard's process group.
GRACE_SEC = 5

# The child's PATH: the folder of the CLI's resolved path, then the system's own.
SYSTEM_PATH = ("/usr/bin", "/bin", "/usr/sbin", "/sbin")

# al14's watcher: an end of file on its stdin, the fan-out gone, ends the group; a byte, no one.
# S3: before each signal it reads the start time of the process with the group's number, where there
# is one (argv 3, as `proc.started` prints it); another's, it signals nothing. With an empty argv 3
# (the leader had gone before its time was read) it signals only where no process has the number.
WATCHER = ("import os,subprocess,sys,time\ng,s,k=int(sys.argv[1]),float(sys.argv[2]),sys.argv[3]\n"
           "def mine():\n try:r=subprocess.run(['ps','-o','lstart=','-p',str(g)],stdout=subproc"
           "ess.PIPE,stderr=subprocess.DEVNULL,timeout=10,universal_newlines=True,env={'PATH':'/b"
           "in:/usr/bin','LC_ALL':'C','TZ':'UTC'})\n except Exception:return False\n n=' '.join"
           "(r.stdout.split())\n return n==k if r.returncode==0 and n else r.returncode==1 and no"
           "t n\nif not os.read(0,1):\n"
           " try:\n  if not mine():sys.exit()\n  os.killpg(g,15);t=time.time()+s\n"
           "  while time.time()<t:os.killpg(g,0);time.sleep(.1)\n  mine() and os.killpg(g,9)\n"
           " except OSError:pass\n")


# al24: the shard's thread wakes at least this often while a turn runs (the `tick` seam, al22)
WAKE_SEC = 0.2
# a turn's events file holds at most this; later lines are scanned, counted and dropped (N1)
STREAM_CAP = 64 * 1024 * 1024
# a line longer than this reaches the reader in pieces; it is scanned and kept, never parsed
PIECE = 8 * 1024 * 1024
# the record's token counts, and the key of a message's `usage` each adds up
TOKENS = (("input", "input_tokens"), ("cache_read", "cache_read_input_tokens"),
          ("cache_creation", "cache_creation_input_tokens"), ("output", "output_tokens"))
# a tool call's `last`, in bytes (al24 R5)
LAST_MAX = 120


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _mkdir(path):
    os.makedirs(path, mode=0o700, exist_ok=True)
    os.chmod(path, 0o700)


def marked(error):
    """Review 1 B7: a fault of a record's write (`_write`, the events' `_append`) is marked, so
    the turn's reason reads `error:OSError` (al25 R10); any other fault keeps its type's name."""
    try:
        error.record_write = True
    except AttributeError:
        pass
    return error


def _write(path, data):
    """Write `data` to `path` by one rename, mode 0600; a fault is `marked`."""
    tmp = "%s.tmp.%d" % (path, os.getpid())
    try:
        if os.path.lexists(tmp):
            os.unlink(tmp)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, path)
    except OSError as e:
        raise marked(e)


def _append(fd, data, truncate=None):
    """The turn's events write: `data` appended, or the file cut back to `truncate`; a fault is
    `marked`."""
    try:
        if truncate is None:
            os.write(fd, data)
        else:
            os.ftruncate(fd, truncate)
    except OSError as e:
        raise marked(e)


def _write_json(path, obj):
    _write(path, (json.dumps(obj, sort_keys=True) + "\n").encode())


def _envelope(text):
    start = text.find("{")
    if start < 0:
        return None
    try:
        d = json.loads(text[start:], strict=False)
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def tokens(usage):
    """The turn's tokens by kind, from each message's `usage` by its id, as `_highest` left it."""
    return {name: sum(got.get(key, 0) for got in usage.values()) for name, key in TOKENS}


def turn_tokens(usage, envelope):
    """`tokens(usage)`, each count the higher of it and the one on the turn's own `result` line
    (`envelope`, None where it has none): a real server says a message's output there alone."""
    said = envelope.get("usage") if envelope else None
    own = _highest({}, said if isinstance(said, dict) else {})
    return {name: max(n, own.get(key, 0)) for (name, key), n in zip(TOKENS, tokens(usage).values())}


def earlier_counts(path):
    """The turns a helper's run.json counted before this one; none of it that is no count."""
    got = (_runs._read_own(path) or {}).get("tokens_by_turn")
    return [t for t in (got if isinstance(got, list) else []) if isinstance(t, dict) and all(
        isinstance(t.get(k), int) and not isinstance(t.get(k), bool)
        for k in [name for name, _ in TOKENS] + ["turn"])]


def _highest(held, got):
    """A message's `usage` with one more line's: each count the highest a line gave, so an empty
    or a lower one takes nothing back. What is no count above zero is left out."""
    out = dict(held)
    for _, key in TOKENS:
        n = got.get(key)
        if isinstance(n, int) and not isinstance(n, bool) and n > out.get(key, 0):
            out[key] = n
    return out


def _cost(envelope):
    """The envelope's billed cost, or None when it has no usable figure (NaN included)."""
    v = envelope.get("total_cost_usd") if envelope else None
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        v = float(v)
    except OverflowError:   # an int too large for a float has no usable figure (R1-F4)
        return None
    if not math.isfinite(v) or v < 0:
        return None
    return v


def _end_group(child):
    """End the shard's process group: TERM, a grace, then KILL."""
    try:
        os.killpg(child.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return
    try:
        child.wait(GRACE_SEC)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _signal_group(child, sig):
    """`sig` to the shard's process group; False where the group is gone."""
    try:
        os.killpg(child.pid, sig)
        return True
    except (ProcessLookupError, PermissionError):
        return False


def _seconds(n):
    return "%g" % n


# The record's keys a mend turn keeps: round 1's start and grant (al21b N6) and the helper's
# checkpoint (al25 R2)
KEEP = ("started", "grant_usd", "checkpoint")


def run_shard(shard, *, grant_usd, fanout, number, session, roots, lane, claude, dirs,
              timeout_sec, restricted=True, wrap=None, key=None, write=None, turn=None,
              stop=None, keep=None, tick=None, mcp=None, note=None, keep_session=False,
              resume=None, provider=None, began=None, lost=False):
    """Run one shard to its end and return its ShardResult (seams §4). `turn`, 2 on, is a mend
    turn of a writing shard (al21b R6): its result and stderr files take the turn's number;
    `keep`, the record's keys of round 1 it keeps (`started`, `grant_usd`, review 1 N6); and
    `stop`, the run's stop, read once the turn's process is recorded (N8) and at each wake.
    The turn is read as a stream (`_read_turn`, al24). `tick` (al22), called at least every
    WAKE_SEC while the turn's process runs, returns the seconds to add to the turn's deadline;
    `mcp` (al22), the check tool's config file, is spliced by `argv.with_tool`; `note(turns=,
    last=)` (al24) is told each tool call as its line arrives. `keep_session` (al25 R8) keeps
    the turn's session in `<run>/config`, and `resume`, a plain session id, runs the turn as
    `--resume` of it (`argv.with_session`); with neither the argv is main's. `provider`, a
    `provider.Endpoint`, runs the worker on that declared endpoint: its model, its limits and
    its own credential, with `key` never called and no money flag; it costs 0.0, whatever the
    CLI says, its record carries the turn's tokens, and past its `max_total_tokens` the group is
    ended and the state is `ceiling`. None is the lane's own path. `began(child)` is told the
    worker's process, the leader of its group, as soon as it is started. `lost` says that the
    counts of an earlier turn on the endpoint were not written: the record then holds no sum."""
    suffix = "-%d" % turn if isinstance(turn, int) and turn > 1 else ""
    if wrap is None:
        from apilane import wall
        wrap = wall.wrap
    if key is None:
        from apilane import key as _key

        def key():
            return _key.load(roots)

    t = _types.TYPES.get(getattr(shard, "type", None))
    if t is None:
        raise ValueError("type: not one of %s" % ", ".join(sorted(_types.TYPES)))
    dirs = list(dirs)
    model = provider.model if provider is not None else _types.model(
        t.name, getattr(shard, "fable", False) is True, lane=lane)    # al16 T3
    run_id = "%s-%02d" % (fanout, number)
    runs = os.path.join(roots.state, "runs")
    run_dir = os.path.join(runs, run_id)
    for d in (roots.state, runs, run_dir, os.path.join(run_dir, "tmp"),
              os.path.join(run_dir, "config")):
        _mkdir(d)
    common = dict(claude=claude, dirs=dirs, run_dir=run_dir, restricted=restricted)
    if provider is None:
        cmd = _argv.build(shard, ceiling_usd=grant_usd / OVERSHOOT_FACTOR, lane=lane, **common)
    else:
        cmd = _argv.build_endpoint(shard, provider=provider, **common)
    if mcp is not None:     # al22: the check tool's server and name, spliced as given
        cmd = _argv.with_tool(cmd, mcp)
    if keep_session or resume is not None:
        cmd = _argv.with_session(cmd, resume=resume)
    tree = (write or {}).get("worktree")
    # a writing shard writes its run folder and its worktree, and starts in the worktree (B8)
    # a worker whose endpoint is on this machine reaches that one port alone
    net = "all" if provider is None or provider.port is None else "loopback:%d" % provider.port
    walled = wrap(cmd, read=dirs, write=[run_dir] + ([tree] if tree else []), net=net,
                  home=roots.home)
    cwd = _runs.cwd_for((write or {}).get("repo"), dirs)
    record = {"schema": SCHEMA, "id": run_id, "pid": None, "pid_started": None,
              "type": t.name, "model": model, "label": shard.label, "session": session,
              "fanout": fanout, "cwd": cwd, "grant_usd": grant_usd, "started": _now(),
              "state": "running"}
    record.update({k: v for k, v in (keep or {}).items() if k in KEEP})
    if tree:
        record.update({k: write.get(k) for k in ("repo", "worktree", "branch", "from", "from_sha")})
    run_json = os.path.join(run_dir, "run.json")
    usage, last = {}, None      # each message's highest `usage`, by its id; the turn's result line
    # on an endpoint the record counts every turn: `tokens_by_turn`, and `tokens`, their sum
    counts = earlier_counts(run_json) if provider is not None and suffix else []

    def count(turns):
        record["tokens_by_turn"] = turns
        record["tokens"] = None if lost else {
            name: sum(t[name] for t in turns) for name, _ in TOKENS}
    if counts:
        count(counts)

    def finish(state, reason, rc, cost_usd, estimated, result_path, envelope=None):
        ended = _now()
        _unlink(_runs.turn_at(run_dir))
        record.update(state=state, rc=rc, ended=ended, cost_usd=cost_usd)
        if provider is not None:
            count(counts + [dict(turn_tokens(usage, last), turn=turn if suffix else 1)])
        if isinstance(reason, str) and reason:
            record["reason"] = reason
        _write_json(run_json, record)
        if state == "failed" and isinstance(reason, str) and reason:
            try:
                _write_json(os.path.join(roots.state, "last-refusal.json"), {
                    "schema": "agentik.api.refusal/1",
                    "reason": reason,
                    "at": ended,
                    "run": run_id,
                })
            except OSError:
                pass
        sid = resumed = None
        if keep_session or resume is not None:     # al25 R8: the lane's own envelope of the turn
            env = envelope if isinstance(envelope, dict) else {}
            sid = _argv.session_id(env.get("session_id"))
            if resume is not None:
                resumed = bool(env) and "startup_failure_reason" not in env
        return ShardResult(shard.label, t.name, state, cost_usd, estimated, result_path,
                           reason, model, sid, resumed)

    # an endpoint's worker opens no key file; what the scan below looks for is its own
    secret = key() if provider is None else None
    hidden = (secret,) if provider is None else provider.secrets
    child_env = _env.build(key=secret, provider=provider, run_dir=run_dir, home=roots.home,
                           path=os.pathsep.join((os.path.dirname(claude),) + SYSTEM_PATH),
                           proxy=getattr(lane, "proxy", None),
                           ca_file=getattr(lane, "ca_file", None))
    # al24 R2, N16: stderr goes to a file, so no pipe the lane does not read can stall the turn.
    # Review 1 B1: the helper writes its run folder, so the lane makes both of the turn's files
    # itself (`_fresh`) before the process starts; a path it cannot make ends the turn as one
    # whose process cannot be started.
    err_part = os.path.join(run_dir, ".stderr-%d.part" % (turn if suffix else 1))
    events_path = os.path.join(run_dir, "events-%d.jsonl" % (turn if suffix else 1))
    err_fd = events_fd = None
    try:
        err_fd = _fresh(err_part)
        events_fd = _fresh(events_path, os.O_APPEND)
        child = subprocess.Popen(walled, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=err_fd, env=child_env, cwd=tree or run_dir,
                                 start_new_session=True, close_fds=True)
    except OSError:
        for fd, path in ((err_fd, err_part), (events_fd, events_path)):
            if fd is not None:
                os.close(fd)
                _unlink(path)
        # Nothing was executed, so no request was made: zero is a measurement here.
        return finish("wall", "wall:127", 127, 0.0, False, None)
    finally:
        child_env = None
    watch, note_text = None, ""
    try:
        if began is not None:
            began(child)
        record["pid"] = child.pid
        record["pid_started"] = _proc.started(child.pid)
        if record["pid_started"]:   # R41: what a detached stop reads, never run.json
            _write_json(_runs.turn_at(run_dir), {"pid": child.pid,
                                                 "pid_started": record["pid_started"]})
        try:   # outside the wall; it gets the group id and the grace alone (O3)
            watch = subprocess.Popen(
                [sys.executable, "-I", "-c", WATCHER, str(child.pid), _seconds(GRACE_SEC),
                 record["pid_started"] or ""], stdin=subprocess.PIPE, env={},
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as e:   # a soft fault (O3): the shard runs as before, said in stderr.txt
            note_text = "apilane: no watcher on the shard's group: %s\n" % e
        _write_json(run_json, record)
        if stop is not None and stop.is_set():
            # al21b N8: a stop that came before this process was recorded ends its group now
            _end_group(child)
        got = _read_turn(child, shard.prompt.encode(), hidden, timeout_sec, events_fd,
                         tree=tree, tick=tick, note=note, stop=stop, usage=usage,
                         close_fd=False, free=provider is not None,
                         ceiling=provider.max_total_tokens if provider is not None else None)
    except BaseException:
        # Setup can fail before the reader starts, even while writing the first pid record.
        # Reap by handle before the watcher or fanout can consider this turn complete.
        if child.returncode is None:
            _end_group(child)
            child.wait()
        child.stdin.close()
        child.stdout.close()
        _unlink(_runs.turn_at(run_dir))
        raise
    finally:
        try:
            if watch:
                watch.communicate(b"x")
        finally:
            os.close(events_fd)
            errtext = note_text + _take(err_fd, err_part)
    timed_out = got["timed_out"]
    rc = child.returncode
    text = got["result"]
    envelope = None if timed_out else got["envelope"]
    # tw4 n233: a turn cut at its deadline after its own result line keeps the billed figure
    own = got["envelope"] if got.get("own") is True else None
    last = got["last_result"]
    billed = _cost(own or envelope)
    record["stream"] = {"lines": got["lines"], "bad": got["bad"], "dropped": got["dropped"],
                        "turns": got["turns"]}

    if got["leak"] or any(_classify.holds_secret(text + "\n" + errtext, s)
                          for s in hidden or (None,)):
        state, reason = "leak", None
    elif got["ceiling"]:
        state, reason = "ceiling", "ceiling:tokens"
    elif timed_out:
        state, reason = "timeout", "timeout:%s" % _seconds(timeout_sec)
    elif not got["seen"] and rc in WALL_EXITS:
        state, reason = "wall", "wall:%d" % rc
    else:
        state, reason = _classify.verdict(envelope, rc, dirs, t.schema is not None,
                                          raw=text, key=secret)
    secret = hidden = None

    if provider is not None:
        cost_usd, estimated = 0.0, False
    elif billed is None:
        cost_usd, estimated = float(grant_usd), True
        if state == "ok":
            reason = "no-cost"
    else:
        cost_usd, estimated = billed, False

    result_path = None
    if state == "leak":
        # N1: a stream that held the key, or a result line or stderr that held a secret, leaves
        # no events file
        _unlink(events_path)
    else:
        _write(os.path.join(run_dir, "stderr%s.txt" % suffix), errtext.encode())
        if state != "ceiling" and text:
            result_path = os.path.join(run_dir, "result%s.json" % suffix)
            _write(result_path, text.encode())
    return finish(state, reason, rc, cost_usd, estimated, result_path, envelope)


def _unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def _fresh(path, flags=0):
    """A new file at `path` the lane made itself, open for reading and writing, mode 0600
    (review 1 B1). Whatever stands there is removed first: an unlink, which follows no link, or
    the rmdir of an empty folder. The create is exclusive and follows no link, so a link, a FIFO
    or a folder a helper puts back is never opened; that, and any other fault, is an OSError."""
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    except OSError:
        try:
            os.rmdir(path)
        except OSError:
            pass
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | flags, 0o600)
    try:
        os.fchmod(fd, 0o600)
    except OSError:
        os.close(fd)
        raise
    return fd


def _take(fd, path):
    """The stderr file's text, read through the descriptor the lane made it with and never by
    its path (review 1 B1); then the descriptor closed and the entry at the path removed.
    Review 2 B1: the turn's processes share this descriptor's offset, so the lane reads with
    `pread` from its own counter and never moves it, up to the size the file had when the read
    began (the child has exited by then; a process that outlives it writes past that)."""
    chunks = []
    try:
        end, offset = os.fstat(fd).st_size, 0
        while offset < end:
            chunk = os.pread(fd, min(1 << 20, end - offset), offset)
            if not chunk:
                break
            chunks.append(chunk)
            offset += len(chunk)
    except OSError:
        pass
    finally:
        os.close(fd)
    _unlink(path)
    return b"".join(chunks).decode("utf-8", "replace")


# n255: the bidirectional controls and the invisible spaces a shown line escapes (review 1 note 1)
HIDDEN = frozenset([0x061C, 0x200B, 0x200E, 0x200F, 0xFEFF, *range(0x202A, 0x202F),
                    *range(0x2066, 0x206A)])


def shown(text):
    """`text` with each control character as `\\xNN`, a line or paragraph separator as `\\uNNNN`
    (n194), a lone surrogate as `\\udNNN` (n321), a bidirectional control or an invisible space
    (`HIDDEN`) as `\\uNNNN` (n255; the joiners U+200C, U+200D and tag characters stay, as Persian
    text and emoji need them), cut to LAST_MAX bytes on a character's or an escape's bound (al24
    R5)."""
    out, size = [], 0
    for c in str(text):
        o = ord(c)
        if unicodedata.category(c) in ("Cc", "Zl", "Zp", "Cs") or o in HIDDEN:
            c = ("\\x%02x" if o < 0x100 else "\\u%04x") % o
        size += len(c.encode("utf-8"))
        if size > LAST_MAX:
            break
        out.append(c)
    return "".join(out)


def last_of(block, tree=None):
    """A tool call's `last`: its name and the path it names, relative to the worktree where it
    is inside it."""
    name = block.get("name")
    name = name if isinstance(name, str) and name else "?"
    inp = block.get("input") if isinstance(block.get("input"), dict) else {}
    path = next((inp[k] for k in ("file_path", "path", "notebook_path", "pattern")
                 if isinstance(inp.get(k), str) and inp[k]), None)
    if path and tree and os.path.isabs(path):
        root = os.path.realpath(tree)
        real = os.path.normpath(path)
        for base in (root, os.path.normpath(tree)):
            if real == base or real.startswith(base.rstrip("/") + "/"):
                path = os.path.relpath(real, base)
                break
    return shown(name + (" " + path if path else ""))


def read_line(data, box, tree=None):
    """One whole stream line, already scanned: parsed, its top-level `type` tested. A `result`
    line is kept as the envelope; an `assistant` line's tool calls update `turns` and `last`.
    True where `turns` or `last` moved."""
    try:
        obj = json.loads(data.decode("utf-8"), strict=False)
    except ValueError:
        box["bad"] += 1
        return False
    if not isinstance(obj, dict):
        box["bad"] += 1
        return False
    kind = obj.get("type")
    if kind == "result":
        box["envelope"], box["result"] = obj, data.decode("utf-8").strip() + "\n"
        return False
    if kind != "assistant":
        return False
    msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
    moved = False
    mid = msg.get("id")
    key = mid if isinstance(mid, str) and mid else "line-%d" % box["lines"]
    if isinstance(box.get("usage"), dict) and isinstance(msg.get("usage"), dict):
        # a message's lines repeat it: it counts once
        box["usage"][key] = _highest(box["usage"].get(key, {}), msg["usage"])
    if key not in box["ids"]:
        box["ids"].add(key)
        box["turns"] += 1
        moved = True
    for block in msg.get("content") if isinstance(msg.get("content"), list) else []:
        if isinstance(block, dict) and block.get("type") == "tool_use":
            box["last"] = last_of(block, tree)
            moved = True
    return moved


def _pump(fd, q, done):
    """The reader thread: stdout's bytes cut at each newline, a read's lines handed on as one
    list into a bounded queue, so a fast stream waits in its pipe (n187); a line past PIECE is
    handed on in pieces, each marked not whole. Each line carries whether the queue's `late()`
    held when its read ended (R40: a line read out of the pipe before the stop counts, though it
    is handled after it). It leaves once `done` is set (n191)."""
    late = getattr(q, "late", None)
    held, poll = b"", select.poll()
    poll.register(fd, select.POLLIN)

    def put(item):
        while not done.is_set():
            try:
                return q.put(item, timeout=WAKE_SEC)
            except queue.Full:
                pass
    try:
        while not done.is_set():
            try:
                chunk = os.read(fd, 65536) if poll.poll(WAKE_SEC * 1000) else None
            except OSError:
                chunk = b""
            if chunk is None:
                continue
            if not chunk:
                break
            was = bool(late and late())
            held += chunk
            i = held.rfind(b"\n") + 1
            items = [(x + b"\n", True, was) for x in held[:i].split(b"\n")[:-1]]
            held = held[i:]
            if len(held) > PIECE:
                items, held = items + [(held, False, was)], b""
            if items:
                put(items)
    finally:
        if held:
            put([(held, True, bool(late and late()))])
        put(None)


def _feed(stdin, data):
    try:
        stdin.write(data)
    except (BrokenPipeError, OSError, ValueError):
        pass
    try:
        stdin.close()
    except (BrokenPipeError, OSError, ValueError):
        pass


def _read_turn(child, prompt, secrets, timeout_sec, fd, *, tree=None, tick=None,
               note=None, stop=None, usage=None, free=False, ceiling=None, close_fd=True):
    """The turn read as it runs (al24 R2, R3, N1, N16): each stdout line scanned for `secrets`,
    then appended to the events file (`fd`, closed here unless the caller owns it; past STREAM_CAP
    counted and dropped), then parsed.
    The shard's thread wakes on a line or each WAKE_SEC, calls `tick` (the seconds it returns
    move the deadline), and ends the group at the deadline, on a stop or on the key. `usage`
    takes each message's own; past `ceiling` tokens in all the group is ended too, and `free`
    keeps the CLI's figure from `note`."""
    q, done, backlog = queue.Queue(4), threading.Event(), collections.deque()
    cut_at = threading.Event()      # R40: set as the lane ends the turn, read by the reader
    q.late = lambda: cut_at.is_set() or (stop is not None and stop.is_set())
    reader = threading.Thread(target=_pump, args=(child.stdout.fileno(), q, done), daemon=True)
    reader.start()
    feeder = threading.Thread(target=_feed, args=(child.stdin, prompt), daemon=True)
    feeder.start()
    needles = [s.encode() for s in secrets or () if s]
    longest = max((len(n) for n in needles), default=0)
    box = {"lines": 0, "bad": 0, "dropped": 0, "turns": 0, "last": None, "ids": set(),
           "envelope": None, "result": "", "leak": False, "timed_out": False, "seen": False,
           "own": None, "last_result": None, "usage": {} if usage is None else usage,
           "ceiling": False}
    size, carry, part, ended, eof = 0, b"", b"", False, False
    start, cut = 0, False     # the size where the line began; whether it is dropped
    deadline = time.monotonic() + timeout_sec
    last_tick = heard = time.monotonic()
    kill_at = None

    def end():
        # review 1 F1: TERM now, the KILL owed at the grace, read at each wake, so stdout is
        # still drained while the group ends
        cut_at.set()
        return time.monotonic() + GRACE_SEC if _signal_group(child, signal.SIGTERM) else None
    try:
        while True:
            # review 1 B2: each wait ends at the next tick, so `tick` is never late
            wait = max(0.0, min(WAKE_SEC, last_tick + WAKE_SEC - time.monotonic()))
            if eof:
                # review 1 B3: stdout ended, the process may live on; the loop wakes as before
                # (the deadline, the stop, `tick`) until it exits, with no second timeout
                try:
                    child.wait(wait)
                    break
                except subprocess.TimeoutExpired:
                    item = False
            else:
                try:
                    # n187: one read's lines a list, the end of stdout None
                    backlog.extend(() if backlog else q.get(timeout=wait) or [None])
                    item = backlog.popleft()
                except queue.Empty:
                    item = False
            if item is None:
                eof = True
                continue
            heard = time.monotonic() if item else heard
            if item and not box["leak"]:
                data, whole, after = item[0], item[1], len(item) > 2 and item[2]
                if data.strip():
                    box["seen"] = True
                if any(n in carry + data for n in needles):
                    box["leak"] = True      # N1: the line is not written, the turn ends
                    if not ended:
                        kill_at, ended, heard = end(), True, time.monotonic()
                    continue
                carry = data[-longest:] if longest else b""
                box["lines"] += 1 if whole else 0
                # review 1 B4: a line's fate is decided once; a line one of whose pieces does
                # not fit is counted once, and its pieces written before are taken back
                if not cut and size + len(data) <= STREAM_CAP:
                    _append(fd, data)
                    size += len(data)
                elif not cut:
                    cut = True
                    box["dropped"] += 1
                    if size > start:
                        _append(fd, None, truncate=start)
                        size = start
                if whole:
                    cut, start = False, size
                if not whole:
                    part += data if len(part) < PIECE else b""
                    continue
                line, part = (part + data if part else data), b""
                if len(line) > PIECE * 2:   # n198: too long to parse; bad where its ends say so
                    box["bad"] += line.strip()[:1] != b"{" or line.strip()[-1:] != b"}"
                elif line.strip() and read_line(line.strip(), box, tree) and note is not None:
                    try:
                        note(turns=box["turns"], last=box["last"])
                    except Exception:   # noqa: BLE001 -- a view's fault never ends a turn
                        pass
                # R40: a line read out of the pipe after the lane's stop or end counts for
                # nothing; one read before counts, though it is handled after it
                if not after:
                    box["last_result"] = box["envelope"]
                if box["own"] is None and box["envelope"] is not None:
                    # tw4 n233: a result line read before the lane ended the group is the
                    # turn's own end, so its billed figure is all the turn spent
                    box["own"] = not after
                    billed = _cost(box["envelope"]) if box["own"] else None
                    if billed is not None and note is not None and not free:
                        try:
                            note(billed=billed)
                        except Exception:   # noqa: BLE001
                            pass
                if ceiling is not None and not ended \
                        and sum(tokens(box["usage"]).values()) > ceiling:
                    box["ceiling"] = True
                    kill_at, ended, heard = end(), True, time.monotonic()
            now = time.monotonic()
            due = now - last_tick >= WAKE_SEC
            if due and tick is None:
                last_tick = now
            elif due:
                try:
                    extra = tick()
                except Exception:   # noqa: BLE001
                    extra = 0.0
                if isinstance(extra, (int, float)) and not isinstance(extra, bool) \
                        and math.isfinite(extra) and extra > 0:
                    deadline += extra
                last_tick = time.monotonic()
            if ended:
                # F1: the KILL once the child is gone or at the grace, as `_end_group` sends it
                if kill_at is not None and (child.poll() is not None
                                            or time.monotonic() >= kill_at):
                    _signal_group(child, signal.SIGKILL)
                    kill_at, heard = None, time.monotonic()
                # n191: the group is gone; stdout a WAKE_SEC quiet after it is another's
                if item is False and kill_at is None and child.poll() is not None \
                        and time.monotonic() - heard >= WAKE_SEC:
                    break
                continue
            if stop is not None and stop.is_set():
                kill_at, ended, heard = end(), True, time.monotonic()
            elif due and time.monotonic() > deadline:   # n204: just after a tick, a call's in
                box["timed_out"] = True
                kill_at, ended, heard = end(), True, time.monotonic()
    finally:
        done.set()
        if close_fd:
            os.close(fd)
        if kill_at is not None:     # F1: stdout's end came first, or a fault: the grace's rest
            try:
                child.wait(max(0.0, kill_at - time.monotonic()))
            except subprocess.TimeoutExpired:
                pass
            _signal_group(child, signal.SIGKILL)
        try:
            child.wait(None if ended else timeout_sec)
        except subprocess.TimeoutExpired:
            _end_group(child)
            child.wait()
        reader.join(GRACE_SEC)
        feeder.join(GRACE_SEC)
        try:
            child.stdout.close()
        except OSError:
            pass
    return box
