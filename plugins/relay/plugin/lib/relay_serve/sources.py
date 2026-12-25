"""The `work` callable of a service session (R4, R5): the owner's messages, lines and gate
results, each looked at no more often than `look` seconds, held back after an error turn.
Standard library only; Python 3.9."""

import json
import os
import re
import signal
import subprocess
import time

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


def private_dir(path):
    if os.path.islink(path):
        raise OSError("%s: a symbolic link, refused" % path)
    os.makedirs(path, mode=0o700, exist_ok=True)
    os.chmod(path, 0o700)


def write_private(path, data):
    """The file for the user alone, by a temporary file and a rename."""
    tmp = os.path.join(os.path.dirname(path), ".%s.%d.tmp" % (os.path.basename(path), os.getpid()))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, data)
    finally:
        os.close(fd)
    os.replace(tmp, path)


def append_private(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, data)
    finally:
        os.close(fd)


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def owner_text(text):
    return OWNER_HEAD + "\n" + text


def say_names(home):
    try:
        names = os.listdir(os.path.join(home, SAY))
    except OSError:
        return []
    return sorted(n for n in names if not n.startswith("."))


class SourceError(Exception):
    pass


def run_json(argv, cwd, env, wall):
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


class Sources:
    """The `work` callable. `clock` is the time; `started` this supervisor's start."""

    def __init__(self, home, checkout, chain, keys, env=None, clock=time.time, wall=WALL):
        self.home, self.checkout, self.chain = home, checkout, chain
        self.look, self.again = keys["look"], keys["again"]
        self.env = dict(os.environ if env is None else env)
        self.clock, self.wall = clock, wall
        self.started = clock()
        self.given = []                       # say/ files given at the last ask
        self.looked = {}                      # source: the time it was last looked at
        self.errors = {}                      # source: its error now, None when it answered
        self.lines_open = 0
        self.record_at = 0                    # bytes of record.jsonl read
        self.error_turns = 0
        self.held_until = None
        self.ann = read_json(os.path.join(home, ANNOUNCED)) or {}
        if not isinstance(self.ann.get("lines"), dict):
            self.ann["lines"] = {}
        if not isinstance(self.ann.get("jobs"), list):
            self.ann["jobs"] = []
        self.first_gate = True

    # ---- the record's error turns (R5) ----------------------------------------------------

    def _turns(self):
        path = os.path.join(self.home, sv.RECORD)
        try:
            with open(path, "rb") as f:
                f.seek(self.record_at)
                data = f.read()
        except OSError:
            return
        end = data.rfind(b"\n") + 1
        self.record_at += end
        for raw in data[:end].splitlines():
            try:
                o = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(o, dict) or o.get("kind") != "turn_end":
                continue
            at = o.get("at") if isinstance(o.get("at"), (int, float)) else self.clock()
            if o.get("is_error") is True:
                self.error_turns += 1
                self.held_until = at + min(BACKOFF_FIRST * 2 ** (self.error_turns - 1), BACKOFF_MOST)
            else:
                self.error_turns, self.held_until = 0, None

    def backoff(self):
        """The time the back-off ends, or None."""
        self._turns()
        if self.held_until is not None and self.clock() >= self.held_until:
            return None
        return self.held_until

    # ---- the log ---------------------------------------------------------------------------

    def _failed(self, source, error):
        if self.errors.get(source) != error:
            self.errors[source] = error
            if error is not None:
                line = json.dumps({"at": self.clock(), "source": source, "error": error}) + "\n"
                try:
                    append_private(os.path.join(self.home, LOG), line.encode("ascii"))
                except OSError:
                    pass

    def _due(self, source, now):
        last = self.looked.get(source)
        if last is not None and now - last < self.look:
            return False
        self.looked[source] = now
        return True

    # ---- the sources -----------------------------------------------------------------------

    def _owner(self):
        texts, size = [], 0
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

    def _lines(self, now):
        try:
            obj = run_json(["agentik", "session", "line", "list", "--json"], self.checkout, self.env, self.wall)
            to = obj.get("to")
            if not isinstance(to, list):
                raise SourceError("no list under to")
        except SourceError as e:
            self._failed("lines", str(e))
            return []
        waiting = [e.get("id") for e in to if isinstance(e, dict) and e.get("state") == "waiting"]
        bad = [i for i in waiting if not (isinstance(i, str) and LINE_ID.fullmatch(i))]
        self._failed("lines", "%d waiting id%s not in the tool's form, left out" % (len(bad), "" if len(bad) == 1 else "s")
                     if bad else None)
        waiting = [i for i in waiting if i not in bad]
        self.lines_open = len(waiting)
        seen = self.ann["lines"]
        due = [i for i in waiting if i not in seen or now - seen[i] >= self.again]
        self.ann["lines"] = {i: (now if i in due else seen[i]) for i in waiting}
        return due

    def _gates(self):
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
    def announcement(lines, jobs):
        parts = []
        if lines:
            parts.append("%d line%s wait%s at this checkout: %s" % (
                len(lines), "" if len(lines) == 1 else "s", "s" if len(lines) == 1 else "", ", ".join(lines)))
        if jobs:
            parts.append("gate job%s %s ended" % ("" if len(jobs) == 1 else "s", ", ".join(jobs)))
        return SUPERVISOR_HEAD + " " + "; ".join(parts) + ".\n" + WHOSE

    def status(self):
        """What `ps` reads of this supervisor."""
        return {"pid": os.getpid(), "checkout": self.checkout, "lines_open": self.lines_open,
                "backoff_until": self.held_until}

    def save(self):
        try:
            write_private(os.path.join(self.home, ANNOUNCED), (json.dumps(self.ann, sort_keys=True) + "\n").encode())
            write_private(os.path.join(self.home, STATUS), (json.dumps(self.status()) + "\n").encode())
        except OSError:
            pass

    def __call__(self):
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
