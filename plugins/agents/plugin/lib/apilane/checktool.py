#!/usr/bin/python3
"""The check tool a writing helper calls inside its turn (row al22, design B11).

Two halves. `SERVER` is the body of a Model Context Protocol server over stdio, standard library
alone, passed by `-c` to the launcher's interpreter (`<python> -I -c SERVER <tool dir> <own
deadline ms> <about>`), so no file under the hidden home is read. It offers one tool, `check`,
which the CLI names `mcp__lane__check`; its input is `commands`, a list of indexes into the
shard's named commands (none: all). It runs nothing: it writes `<tool dir>/request-<n>.json` by
one rename, `{n, nonce, commands}`, and waits for `response-<n>.json` holding its own `n` and
`nonce`, whose `text` it returns. A response that lacks the nonce is passed over, so a helper's
forged one never reaches the model; the lane's, written by one rename, replaces it. A request
it does not know it answers with -32601 at once (the CLI's `server/discover`), one with an `id`
(null too, n313) and no `method` with -32600, and a response of the client's not at all (n257),
in a call's wait as outside one (n314). On a
`notifications/cancelled` for its call it writes `cancel-<n>.json`, `{n, nonce}`, by one rename:
the lane ends that call unanswered, or never runs a request it has not read (n179).

`Serve` is the lane's half, run by the shard's own thread through `tick` (run.run_shard's
seam). `turn()` clears `<run>/tool/` before each turn, writes the config file and returns the
keyword arguments of the turn; `tick()` reads the requests and returns the seconds the turn's
clock does not count; `close()` ends a call still running when the turn ended, which is never
answered. Every open in `<run>/tool/` is `O_NOFOLLOW|O_NONBLOCK` relative to the folder's own
descriptor, then `fstat` must say a regular file under `CAP`; every write is a new name and one
rename. The request holds indexes only: the commands are the lane's own (`work`).
"""

import json
import os
import shutil
import stat
import threading
import time

from apilane.fs import atomic_write

NAME = "check"
TOOL_NAME = "mcp__lane__check"
SERVER_NAME = "lane"
CALLS = 20              # calls a turn; one past it is answered `refused: bound`
BUSY_SEC = 120          # a call that cannot start within it is answered `refused: busy`
LIMIT_SEC = 540         # the longest call the installed CLI was measured to leave whole (probe 3)
MARGIN_SEC = 15         # the config's timeout past the call's caps, for the answer's write
CAP = 4096              # the largest request the lane reads
ABOUT = 1024            # the tool's description, in bytes at most
FOLDER = "tool"
CONFIG = "mcp.json"
WINDOW = CALLS          # n178: the request numbers a tick reads, past the one the lane expects

SERVER = r'''
import json, os, select, stat, sys, time, secrets
d, own, about = sys.argv[1], int(sys.argv[2]) / 1000.0, sys.argv[3]
CAP = @CAP@
SCHEMA = {"type": "object", "additionalProperties": False, "properties": {"commands": {
    "type": "array", "items": {"type": "integer", "minimum": 0},
    "description": "indexes of the commands to run, from 0; omit it to run them all"}}}
buf, held, n = [b""], [], [0]
def write_all(fd, data):
    view = memoryview(data)
    while view:
        count = os.write(fd, view)
        if count <= 0:
            raise OSError("no write progress")
        view = view[count:]
def send(o):
    write_all(1, (json.dumps(o) + "\n").encode())
def feed(block):
    r, _w, _x = select.select([0], [], [], block)
    if not r:
        return True
    data = os.read(0, 65536)
    if not data:
        return False
    buf[0] += data
    while b"\n" in buf[0]:
        line, buf[0] = buf[0].split(b"\n", 1)
        try:
            m = json.loads(line.decode("utf-8", "replace"))
        except ValueError:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
            continue
        if isinstance(m, dict):
            held.append(m)
        else:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32600,
                                                          "message": "invalid request"}})
    return True
def put(name, body):
    tmp = os.path.join(d, ".%s-%s" % (name, body["nonce"]))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        try:
            write_all(fd, json.dumps(body).encode())
        finally:
            os.close(fd)
        os.rename(tmp, os.path.join(d, name))
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise
def text(t, err):
    return {"content": [{"type": "text", "text": t}], "isError": bool(err)}
def answer(rid, nonce, k):
    p = os.path.join(d, "response-%d.json" % k)
    try:
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > 1 << 20:
            return None
        data = bytearray()
        while len(data) <= 1 << 20:
            part = os.read(fd, min(65536, (1 << 20) + 1 - len(data)))
            if not part:
                break
            data.extend(part)
        if len(data) > 1 << 20:
            return None
        got = json.loads(data.decode("utf-8", "replace"))
    except (OSError, ValueError):
        return None
    finally:
        os.close(fd)
    if not isinstance(got, dict) or got.get("n") != k or got.get("nonce") != nonce:
        return None
    return text(str(got.get("text")), got.get("error"))
def call(rid, args):
    k, nonce = n[0] + 1, secrets.token_hex(16)
    body = {"n": k, "nonce": nonce, "commands": args.get("commands")}
    if len(json.dumps(body).encode()) > CAP:    # the lane reads no more: refused here at once
        return send({"jsonrpc": "2.0", "id": rid, "result": text(
            "refused: request: over %d bytes; nothing ran" % CAP, True)})
    try:
        os.unlink(os.path.join(d, "response-%d.json" % k))
    except OSError:
        pass
    try:
        put("request-%d.json" % k, body)
    except OSError as e:    # no request written, so its number is not taken
        return send({"jsonrpc": "2.0", "id": rid, "result": text(
            "refused: the lane's folder: %s" % e.strerror, True)})
    n[0] = k
    end = time.time() + own if own > 0 else None
    while True:
        got = answer(rid, nonce, k)
        if got is not None:
            return send({"jsonrpc": "2.0", "id": rid, "result": got})
        if end is not None and time.time() > end:
            return send({"jsonrpc": "2.0", "id": rid, "result": text(
                "refused: the lane did not answer in time; call again", True)})
        if not feed(0.05):
            sys.exit(0)
        for m in list(held):
            if m.get("method") == "notifications/cancelled" and (
                    (m.get("params") or {}).get("requestId") == rid):
                held.remove(m)
                try:    # n179: the lane ends the call, or never runs it
                    put("cancel-%d.json" % k, {"n": k, "nonce": nonce})
                except OSError:
                    pass
                return None
            if m.get("method") == "ping" and "id" in m:
                held.remove(m)
                send({"jsonrpc": "2.0", "id": m["id"], "result": {}})
def one(m):
    method, rid = m.get("method"), m.get("id")
    if rid is None and not ("id" in m and "method" not in m):   # n313: `{"id":null}` is answered
        return
    if "method" not in m:   # n257: a response of the client's is never answered
        if "result" not in m and "error" not in m:
            send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32600,
                                                         "message": "invalid request"}})
    elif method == "initialize":
        v = (m.get("params") or {}).get("protocolVersion")
        send({"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": v if isinstance(v, str) else "2025-06-18",
            "capabilities": {"tools": {}}, "serverInfo": {"name": "lane", "version": "1"}}})
    elif method == "ping":
        send({"jsonrpc": "2.0", "id": rid, "result": {}})
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": rid, "result": {"tools": [
            {"name": "check", "description": about, "inputSchema": SCHEMA}]}})
    elif method == "tools/call":
        p = m.get("params") or {}
        args = p.get("arguments") if isinstance(p.get("arguments"), dict) else {}
        if p.get("name") != "check":
            send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "no such tool"}})
        else:
            call(rid, args)
    else:
        send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "method not found"}})
while True:
    while held:
        one(held.pop(0))
    if not feed(None):
        break
'''.replace("@CAP@", str(CAP))


def about(shown):
    """The tool's description: what it does, then each command by its index, cut to `ABOUT`."""
    head = ("Run this job's check commands in your worktree now, inside the lane's sandbox with "
            "the network cut, and read each command's exit code and last lines. `commands`: "
            "indexes from 0; omit it to run them all. At most %d calls a turn. Only the lane's "
            "own run after your turn decides the result. The commands:" % CALLS)
    text = head
    for i, s in enumerate(shown):
        more = " %d `%s`;" % (i, s)
        if len((text + more).encode()) > ABOUT - 4:
            return text + " ..."
        text += more
    return text


def timeout_ms(cap_sec=None, count=None):
    """The config's `timeout`, a constant (review 1 B1): one call, from its request to its
    answer, fits in `LIMIT_SEC`, the wait for a place included; then the margin."""
    return int((LIMIT_SEC + MARGIN_SEC) * 1000)


def config(*, python, tool_dir, shown, cap_sec, own_ms=None):
    """The `--mcp-config` file's object: the one server, its body by `-c`, its `timeout`."""
    total = timeout_ms()
    own = total - MARGIN_SEC * 500 if own_ms is None else own_ms
    return {"mcpServers": {SERVER_NAME: {
        "type": "stdio", "command": python,
        "args": ["-I", "-c", SERVER, tool_dir, str(int(own)), about(shown)],
        "env": {}, "timeout": total}}}


def valid(commands, count):
    """The indexes a request names, all where it names none, else None (ruling 4)."""
    if commands is None:
        return list(range(count))
    if not isinstance(commands, list) or not commands:
        return None
    if any(isinstance(c, bool) or not isinstance(c, int) or not 0 <= c < count for c in commands):
        return None
    return list(commands)


def read_at(fd, name, cap=CAP):
    """The bytes of `name` in the folder `fd`, where it is a regular file of at most `cap`."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        f = os.open(name, flags, dir_fd=fd)
    except OSError:
        return None
    try:
        st = os.fstat(f)
        if not stat.S_ISREG(st.st_mode) or st.st_size > cap:
            return None
        with os.fdopen(f, "rb", closefd=False) as stream:
            data = stream.read(cap + 1)
        return data if len(data) <= cap else None
    except OSError:
        return None
    finally:
        os.close(f)


def write_at(fd, name, data):
    """`data` to `name` in the folder `fd` by a new name and one rename."""
    atomic_write(name, data, dir_fd=fd, sync=False)


class _Either(object):
    """A stop that holds where either event is set (check.run reads `is_set` alone)."""

    def __init__(self, *events):
        self.events = events

    def is_set(self):
        return any(e is not None and e.is_set() for e in self.events)


class Serve(object):
    """The lane's side of one shard's tool, across its turns. `work(indexes, stop, n, deadline)` runs
    on a thread of its own, `deadline` the call's end on `time.monotonic`, and returns `(text, error)`, or None where the call was ended unanswered."""

    def __init__(self, *, run_dir, shown, cap_sec, work, python, stop=None, clock=time.monotonic):
        self.run_dir, self.shown, self.cap_sec, self.work = run_dir, list(shown), cap_sec, work
        self.python, self.stop, self.clock = python, stop, clock
        self.dir = os.path.join(run_dir, FOLDER)
        self.fd = None
        self.lock = threading.Lock()
        self.total = 0          # every call the lane counted, all turns (`verify.tool_calls`)
        self.calls = 0
        self.expected = 1
        self.seen = set()
        self.thread = None
        self.running = None     # (n, nonce, the call's own end) of the call last started
        self.ended = None
        self.active = None      # when the running call began, or None
        self.banked = 0.0
        self.last = self.prev = clock()     # this tick's time and the one before it

    def turn(self):
        """Before a turn: `<run>/tool/` cleared and made again, the config file written; the
        turn's keyword arguments (`tick`, `mcp`)."""
        self.close()
        if os.path.lexists(self.dir):
            if os.path.isdir(self.dir) and not os.path.islink(self.dir):
                shutil.rmtree(self.dir)
            else:
                os.unlink(self.dir)
        os.mkdir(self.dir, 0o700)
        fd = os.open(self.dir, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
                     | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        try:
            if not stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError("the tool's folder is no folder")
            from apilane import run as _run
            path = os.path.join(self.run_dir, CONFIG)
            _run._write_json(path, config(python=self.python, tool_dir=os.path.realpath(self.dir),
                                          shown=self.shown, cap_sec=self.cap_sec))
            with self.lock:
                self.calls, self.expected, self.seen = 0, 1, set()
                self.ended, self.active, self.banked = threading.Event(), None, 0.0
                self.prev = self.last = self.clock()
                self.fd = fd
        except BaseException:
            os.close(fd)
            raise
        return {"tick": self.tick, "mcp": path}

    def tick(self):
        """The shard's thread, at least every 0.2 s of the turn: a request read where none runs;
        the seconds since the last tick a call was waiting or running."""
        now = self.clock()
        with self.lock:
            spent = 0.0
            if self.active is not None:
                spent += now - max(self.active, self.last)
            self.prev, self.last = self.last, now
        if self.fd is not None and self.ended is not None and not self.ended.is_set():
            self._scan()
        with self.lock:     # review 1 F1: after the scan, so a pickup's wait moves this deadline
            spent, self.banked = spent + self.banked, 0.0
        return max(0.0, spent)

    def _answer(self, n, nonce, text, error=True):
        if self.fd is None:
            return
        body = {"n": n, "nonce": nonce if isinstance(nonce, str) else None, "text": text,
                "error": bool(error)}
        try:
            write_at(self.fd, "response-%d.json" % n, (json.dumps(body) + "\n").encode())
        except OSError:
            pass

    def _cancelled(self, n, nonce):
        """Whether the server wrote `cancel-<n>.json` holding `nonce` (n179)."""
        raw = read_at(self.fd, "cancel-%d.json" % n)
        try:
            got = json.loads(raw.decode("utf-8", "replace")) if raw is not None else None
        except ValueError:
            return False
        return isinstance(got, dict) and got.get("n") == n and isinstance(nonce, str) and \
            got.get("nonce") == nonce

    def _scan(self):
        r = self.running
        if r is not None and self.thread is not None and self.thread.is_alive() and \
                not r[2].is_set() and self._cancelled(r[0], r[1]):
            r[2].set()
        for n in range(self.expected, self.expected + WINDOW + 1):  # n178: never the whole list
            name = "request-%d.json" % n
            if n in self.seen:
                continue
            try:
                st = os.stat(name, dir_fd=self.fd, follow_symlinks=False)
            except OSError:
                continue
            self.seen.add(n)
            busy = self.thread is not None and self.thread.is_alive()
            raw = read_at(self.fd, name)
            try:
                req = json.loads(raw.decode("utf-8", "replace")) if raw is not None else None
            except ValueError:
                req = None
            if not isinstance(req, dict) or type(req.get("n")) is not int or req["n"] != n:
                self._answer(n, None, "refused: request: not a regular file of the lane's "
                             "shape under %d bytes" % CAP)
                continue
            nonce = req.get("nonce")
            if n != self.expected:
                self._answer(n, nonce, "refused: number: the lane expects request %d"
                             % self.expected)
                continue
            self.expected += 1
            if self._cancelled(n, nonce):     # n179: never read by the lane, so never run
                continue
            if busy and self.running is not None and self.running[2].is_set():
                self._answer(n, nonce, "refused: busy: a cancelled check of yours is being "
                             "ended; call again shortly")
                continue
            if busy:    # review 1 B3: answered at once, its number taken, not one of the 20
                self._answer(n, nonce, "refused: busy: a check of yours is running; call again "
                             "when it has answered")
                continue
            idx = valid(req.get("commands"), len(self.shown))
            if idx is not None and len(set(idx)) != len(idx):   # n184: not one of the 20
                self._answer(n, nonce, "refused: request: an index repeats; nothing ran")
                continue
            self.calls += 1
            self.total += 1
            if self.calls > CALLS:
                self._answer(n, nonce, "refused: bound: %d calls a turn" % CALLS)
                continue
            if idx is None:
                self._answer(n, nonce, "refused: commands: a list of indexes from 0 to %d, or "
                             "none for all" % (len(self.shown) - 1))
                continue
            self._start(n, nonce, idx, st.st_mtime)

    def _start(self, n, nonce, idx, mtime=None):
        ended, cancel = self.ended, threading.Event()
        deadline = time.monotonic() + LIMIT_SEC     # B1: the call's whole time, from its arrival
        self.running = (n, nonce, cancel)
        with self.lock:     # n204: dated from its pickup, and the wait before it is banked
            self.active = self.last
            if mtime is not None:   # from the request's write, never before the tick before
                self.banked += min(max(0.0, time.time() - mtime), self.last - self.prev)

        def go():
            got = None
            try:
                got = self.work(idx, _Either(ended, self.stop, cancel), n, deadline)
            except Exception as e:   # noqa: BLE001 -- the call is answered, the turn goes on
                got = ("refused: the lane: %s" % type(e).__name__, True)
            finally:
                now = self.clock()
                with self.lock:
                    if self.active is not None:
                        self.banked += now - max(self.active, self.last)
                    self.active = None
            if got is not None and not ended.is_set() and not cancel.is_set():
                self._answer(n, nonce, got[0], got[1])

        self.thread = threading.Thread(target=go, name="checktool-%d" % n, daemon=True)
        self.thread.start()

    def close(self):
        """After a turn: a call still running is ended and never answered (ruling 5)."""
        if self.ended is not None:
            self.ended.set()
        t = self.thread
        if t is not None:
            t.join()
        self.thread, self.running = None, None
        with self.lock:
            self.active = None
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None
