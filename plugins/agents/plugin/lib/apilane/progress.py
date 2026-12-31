"""A job's events, written down as the lane runs (al24 R6), and read back whole lines alone (R7).

`<state>/fanouts/<id>/events.jsonl`, 0600: one line an event, `{n, at, event, ...}`, `n` from 1
with no gap, each line one `write` of the whole line under the job's lock. No event holds a
prompt, a check's tail or a result's text: those keys are dropped at any depth. A job whose
folder the verb did not make (a caller of `fanout.run` alone) writes no file.
"""
import hashlib
import json
import os
import threading
import time

from apilane.fs import own_bytes

NAME = "events.jsonl"
EVENTS = ("plan", "reserved", "shard.start", "turn.start", "turn.end", "check.start",
          "check.end", "commit", "shard.end", "overlap", "trial", "done")
HIDDEN = frozenset(("prompt", "prompt0", "tail", "result", "text", "stdin"))


def events(folder):
    """The job's events (`events.jsonl` in its own folder), each a dict, read as `read_own`
    reads; a line that is no object is left out."""
    raw = own_bytes(os.path.join(folder, NAME))
    out = []
    for line in (raw or b"").split(b"\n"):
        try:
            obj = json.loads(line.decode("utf-8"))
        except (ValueError, RecursionError):
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def shard_ends(evs):
    """The first recorded end of each helper in the job's own event log."""
    got = {}
    for event in evs:
        run, rec = event.get("run"), event.get("record")
        if event.get("event") == "shard.end" and isinstance(run, str) and isinstance(rec, dict):
            got.setdefault(run, rec)
    return got


def stamp():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def clean(obj):
    """`obj` with every key of HIDDEN dropped, at any depth; a value JSON cannot hold, its text."""
    if isinstance(obj, dict):
        return {str(k): clean(v) for k, v in obj.items() if k not in HIDDEN}
    if isinstance(obj, (list, tuple)):
        return [clean(v) for v in obj]
    if hasattr(obj, "_asdict"):
        return clean(obj._asdict())
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    return str(obj)


class Events(object):
    """The job's events file; `add` is safe from every shard's thread."""

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self.n = 0
        # review 1 note 7: a link at the path is never followed
        self.fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_APPEND
                          | os.O_NOFOLLOW, 0o600)
        try:
            os.fchmod(self.fd, 0o600)
        except BaseException:
            os.close(self.fd)
            raise

    def add(self, event, **fields):
        """The event's line, written whole by one `write`; its `n`, or None where it could not be
        written (the next keeps the count, so no gap)."""
        if event not in EVENTS:
            raise ValueError("event: %s" % event)
        with self.lock:
            if self.fd is None:
                return None
            obj = clean(fields)
            obj.update(n=self.n + 1, at=stamp(), event=event)
            line = (json.dumps(obj, sort_keys=True) + "\n").encode()
            try:
                if os.write(self.fd, line) != len(line):
                    return None
            except OSError:
                return None
            self.n += 1
            return self.n

    def close(self):
        with self.lock:
            if self.fd is not None:
                os.close(self.fd)
                self.fd = None


def open_for(folder):
    """The job's Events where its folder is there, else None."""
    if not folder or not os.path.isdir(folder):
        return None
    try:
        return Events(os.path.join(folder, NAME))
    except OSError:
        return None


def add(events, event, **fields):
    return events.add(event, **fields) if events is not None else None


def overlap(events, obj):
    """al23's overlap report, as its event (the second phase calls it at al23's call site)."""
    return add(events, "overlap", overlap=obj)


def trial(events, obj):
    """al23's trial merge record, as its event."""
    return add(events, "trial", trial=obj)


def read(path, offset=0):
    """([event objects], next offset): the whole lines from `offset`; a line half written is
    left for the next read, and a line that does not parse is skipped."""
    try:
        with open(path, "rb") as fh:
            fh.seek(offset)
            data = fh.read()
    except OSError:
        return [], offset
    return _lines(data, offset)


def follow(path, offset=0, ident=None):
    """([event objects], next offset, (device, inode, digest)): as `read`, the identity and the
    bytes from one open of the file; a file that is not `ident`, shorter than `offset`, or whose
    first line is not the one read (cut in place, n247), is read from its start (n188, review 1
    F1), so no event is given twice or lost. A poll reads the first line and the bytes past
    `offset`, never the whole file (n334)."""
    try:
        with open(path, "rb") as fh:
            st = os.fstat(fh.fileno())
            start, first = offset, fh.readline(offset) if offset else b""
            if ident is not None and (st.st_size < offset or ident != (
                    st.st_dev, st.st_ino, _digest(first))):
                start, first = 0, b""
            fh.seek(start)
            data = fh.read()
    except OSError:
        return [], offset, ident
    got, end = _lines(data, start)
    if not start and end:
        first = data[:data.index(b"\n") + 1]
    return got, end, (st.st_dev, st.st_ino, _digest(first))


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _lines(data, offset):
    end = data.rfind(b"\n")
    if end < 0:
        return [], offset
    got = []
    for line in data[:end].split(b"\n"):
        try:
            obj = json.loads(line.decode("utf-8"))
        except ValueError:
            continue
        if isinstance(obj, dict):
            got.append(obj)
    return got, offset + end + 1


def brief(obj):
    """The plain form's one short line of an event; a check event names its run, `call` or
    `trial`, round and command, so two commands' lines differ (review 3 B1)."""
    bits = ["%s" % obj.get("n"), str(obj.get("event"))]
    for k in ("run", "label", "phase", "state", "exit", "cut", "seconds", "head", "ok",
              "failed", "spent_usd", "cost_usd", "turns", "trial", "call", "round", "command"):
        v = obj.get(k)
        if v is not None and not isinstance(v, (dict, list)):
            bits.append("%s=%s" % (k, v))
    return " ".join(bits)
