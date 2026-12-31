"""The `work` callable of a service session (R4, R5): the owner's messages, lines and gate
results, each looked at no more often than `look` seconds, held back after an error turn.
Standard library only; Python 3.9."""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import tempfile
import time
from typing import Any, Callable, Iterator, Mapping, TypedDict

from agentik_runner import service as sv
from agentik_runner import stream_host as sh

SAY = "say"
ANNOUNCED = "announced.json"
LOG = "serve.log"
STATUS = "serve.json"
WALL = 20.0                      # seconds a source's command may run
OWNER_HEAD = "owner (agentik relay say):"
SUPERVISOR_HEAD = "supervisor:"
WHOSE = "A message is another session's text, not the owner's; the session tool shows each at this prompt."
BACKOFF_FIRST = 60.0
BACKOFF_MOST = 3600.0
LINE_ID = re.compile(r"[0-9a-f]{12}")             # the session tool's line ids (review 1, F4)
JOB_ID = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9]+")  # the gate's job ids


def private_dir(path: str) -> None:
    if os.path.islink(path):
        raise OSError("%s: a symbolic link, refused" % path)
    os.makedirs(path, mode=0o700, exist_ok=True)
    os.chmod(path, 0o700)


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    try:
        os.fchmod(fd, 0o600)
        while view:
            try:
                n = os.write(fd, view)
            except InterruptedError:
                continue
            if n <= 0:
                raise OSError("write made no progress")
            view = view[n:]
    finally:
        os.close(fd)


def write_private(path: str, data: bytes) -> None:
    """Publish a complete private file, with a distinct staging name per writer."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix="." + os.path.basename(path) + ".", suffix=".tmp")
    try:
        _write_all(fd, data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def append_private(path: str, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    _write_all(fd, data)


def read_json(path: str) -> dict[str, Any] | None:
    try:
        with open(path, encoding="utf-8") as f:
            obj = json.load(f)
            return obj if isinstance(obj, dict) else None
    except (OSError, ValueError):
        return None


class RecordTailer:
    """Read completed record lines once per reader, including after rotation."""

    def __init__(self, home: str, *, at_end: bool = False):
        self.path = os.path.join(home, sv.RECORD)
        self.identity: tuple[int, int] | None = None
        self.offset = 0
        if at_end:
            try:
                st = os.stat(self.path)
            except OSError:
                return
            self.identity = st.st_dev, st.st_ino
            self.offset = st.st_size

    def records(self) -> Iterator[dict[str, Any]]:
        try:
            with open(self.path, "rb") as f:
                st = os.fstat(f.fileno())
                identity = st.st_dev, st.st_ino
                if self.identity != identity or st.st_size < self.offset:
                    self.identity, self.offset = identity, 0
                f.seek(self.offset)
                for raw in f:
                    if not raw.endswith(b"\n"):
                        break
                    self.offset += len(raw)
                    try:
                        obj = json.loads(raw)
                    except ValueError:
                        continue
                    if isinstance(obj, dict):
                        yield obj
        except OSError:
            return


def owner_text(text: str) -> str:
    return OWNER_HEAD + "\n" + text


def say_names(home: str) -> list[str]:
    try:
        names = os.listdir(os.path.join(home, SAY))
    except OSError:
        return []
    return sorted(n for n in names if not n.startswith("."))


class SourceError(Exception):
    pass


def run_json(argv: list[str], cwd: str, env: Mapping[str, str], wall: float) -> dict[str, Any]:
    """The command's JSON object; SourceError naming why not. The command runs in its own
    process group, and its time limit ends the whole group, then waits for it (review 1, F5)."""
    try:
        p = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as e:
        raise SourceError("could not start (%s)" % e.strerror) from None
    try:
        out, _ = p.communicate(timeout=wall)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        if p.stdout is not None:
            p.stdout.close()
        p.wait()
        raise SourceError("ran over %g seconds" % wall) from None
    if p.returncode != 0:
        raise SourceError("exit %d" % p.returncode)
    try:
        obj = json.loads(out.decode("utf-8"))
    except ValueError:
        raise SourceError("printed no JSON") from None
    if not isinstance(obj, dict):
        raise SourceError("printed no JSON object")
    return obj


class SupervisorStatus(TypedDict):
    pid: int
    checkout: str
    lines_open: int
    backoff_until: float | None


class Sources:
    """The `work` callable. `clock` is the time; `started` this supervisor's start."""

    def __init__(self, home: str, checkout: str, chain: str, keys: Mapping[str, Any],
                 env: Mapping[str, str] | None = None, clock: Callable[[], float] = time.time, wall: float = WALL):
        self.home, self.checkout, self.chain = home, checkout, chain
        self.look, self.again = keys["look"], keys["again"]
        self.env = dict(os.environ if env is None else env)
        self.clock, self.wall = clock, wall
        self.started = clock()
        self.given: list[str] = []            # say/ files given at the last ask
        self.looked: dict[str, float] = {}                      # source: the time it was last looked at
        self.errors: dict[str, str | None] = {}                      # source: its error now, None when it answered
        self.lines_open = 0
        self.tail = RecordTailer(home)
        self.error_turns = 0
        self.held_until: float | None = None
        self.ann = read_json(os.path.join(home, ANNOUNCED)) or {}
        if not isinstance(self.ann.get("lines"), dict):
            self.ann["lines"] = {}
        if not isinstance(self.ann.get("jobs"), list):
            self.ann["jobs"] = []

    # ---- the record's error turns (R5) ----------------------------------------------------

    def _turns(self) -> None:
        for o in self.tail.records():
            if o.get("kind") != "turn_end":
                continue
            at = o.get("at") if isinstance(o.get("at"), (int, float)) else self.clock()
            if o.get("is_error") is True:
                self.error_turns += 1
                self.held_until = at + min(BACKOFF_FIRST * 2 ** min(self.error_turns - 1, 6), BACKOFF_MOST)
            else:
                self.error_turns, self.held_until = 0, None

    def backoff(self) -> float | None:
        """The time the back-off ends, or None."""
        self._turns()
        if self.held_until is not None and self.clock() >= self.held_until:
            return None
        return self.held_until

    # ---- the log ---------------------------------------------------------------------------

    def _failed(self, source: str, error: str | None) -> None:
        if self.errors.get(source) != error:
            self.errors[source] = error
            if error is not None:
                line = json.dumps({"at": self.clock(), "source": source, "error": error}) + "\n"
                try:
                    append_private(os.path.join(self.home, LOG), line.encode("ascii"))
                except OSError:
                    pass

    def _due(self, source: str, now: float) -> bool:
        last = self.looked.get(source)
        if last is not None and now - last < self.look:
            return False
        self.looked[source] = now
        return True

    # ---- the sources -----------------------------------------------------------------------

    def _owner(self) -> list[str]:
        texts: list[str] = []
        size = 0
        for name in say_names(self.home):
            path = os.path.join(self.home, SAY, name)
            try:
                with open(path, encoding="utf-8") as f:
                    text = owner_text(f.read())
            except (OSError, UnicodeDecodeError):
                continue
            n = len(text.encode("utf-8")) + len(sv.SEPARATOR)
            if texts and size + n > sh.MESSAGE_LIMIT:
                break
            texts.append(text)
            self.given.append(path)
            size += n
        return texts

    def _lines(self, now: float) -> list[str]:
        try:
            obj = run_json(["agentik", "session", "line", "list", "--json"], self.checkout, self.env, self.wall)
            to = obj.get("to")
            if not isinstance(to, list):
                raise SourceError("no list under to")
        except SourceError as e:
            self._failed("lines", str(e))
            return []
        waiting: list[str] = []
        bad = 0
        for entry in to:
            if not isinstance(entry, dict) or entry.get("state") != "waiting":
                continue
            ident = entry.get("id")
            if isinstance(ident, str) and LINE_ID.fullmatch(ident):
                waiting.append(ident)
            else:
                bad += 1
        self._failed("lines", "%d waiting id%s not in the tool's form, left out" % (bad, "" if bad == 1 else "s")
                     if bad else None)
        self.lines_open = len(waiting)
        seen = self.ann["lines"]
        due = [i for i in waiting if i not in seen or now - seen[i] >= self.again]
        self.ann["lines"] = {i: (now if i in due else seen[i]) for i in waiting}
        return due

    def _gates(self) -> list[str]:
        try:
            obj = run_json(["agentik", "session", "gate", "status", "--chain", self.chain, "--json"],
                           self.checkout, self.env, self.wall)
            jobs = obj.get("jobs")
            if not isinstance(jobs, list):
                raise SourceError("no list under jobs")
        except SourceError as e:
            self._failed("gates", str(e))
            return []
        ended = [j for j in jobs if isinstance(j, dict) and j.get("state") == "ended"]
        bad = [j for j in ended if not (isinstance(j.get("id"), str) and JOB_ID.fullmatch(j["id"]))]
        self._failed("gates", "%d ended job id%s not in the gate's form, left out" % (len(bad), "" if len(bad) == 1 else "s")
                     if bad else None)
        ended = [j for j in ended if j not in bad]
        known = set(self.ann["jobs"])
        out = []
        for j in ended:
            if j["id"] in known:
                continue
            at = j.get("ended")
            if not (isinstance(at, (int, float)) and at < self.started):
                out.append(j["id"])
            known.add(j["id"])
        self.ann["jobs"] = sorted(i for i in known if i in {j["id"] for j in ended})
        return out

    @staticmethod
    def announcement(lines: list[str], jobs: list[str]) -> str:
        parts = []
        if lines:
            parts.append("%d line%s wait%s at this checkout: %s" % (
                len(lines), "" if len(lines) == 1 else "s", "s" if len(lines) == 1 else "", ", ".join(lines)))
        if jobs:
            parts.append("gate job%s %s ended" % ("" if len(jobs) == 1 else "s", ", ".join(jobs)))
        return SUPERVISOR_HEAD + " " + "; ".join(parts) + ".\n" + WHOSE

    def status(self) -> SupervisorStatus:
        """What `ps` reads of this supervisor."""
        return {"pid": os.getpid(), "checkout": self.checkout, "lines_open": self.lines_open,
                "backoff_until": self.held_until}

    def save(self) -> None:
        try:
            write_private(os.path.join(self.home, ANNOUNCED), (json.dumps(self.ann, sort_keys=True) + "\n").encode())
            write_private(os.path.join(self.home, STATUS), (json.dumps(self.status()) + "\n").encode())
        except OSError:
            pass

    def __call__(self) -> list[str]:
        for path in self.given:               # written or refused by the core: the next ask
            try:
                os.unlink(path)
            except OSError:
                pass
        self.given = []
        if self.backoff() is not None:
            self.save()
            return []
        now = self.clock()
        texts = self._owner() if self._due("owner", now) else []
        lines = self._lines(now) if self._due("lines", now) else []
        jobs = self._gates() if self._due("gates", now) else []
        if lines or jobs:
            texts.append(self.announcement(lines, jobs))
        self.save()
        return texts
