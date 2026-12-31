"""Private brief snapshots for a single uninterrupted supervisor lifetime.

Only the supervisor advances a binding. There is deliberately no operation
to reclaim a crashed supervisor's child or substitute a queue handoff.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import secrets
import select
import socket
import stat
import termios
import threading
import time
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path

from agentik_core import checkout_writer

from . import gate, resolver, state

LIMIT = 65536


class Refused(Exception):
    """Safe to show without disclosing the source path or private content."""


def _check_parent(fd, checkout):
    info = os.fstat(fd)
    if info.st_uid not in (0, os.getuid()):
        raise Refused("Unsafe private state parent.")
    if (info.st_dev, info.st_ino) == checkout:
        raise Refused("Private state must be outside the checkout.")
    try:
        os.stat(".git", dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return info
    raise Refused("Private state must be outside Git.")


@contextmanager
def _directory(path, *, checkout=None, create=False):
    """Walk existing directories by descriptor. Create only for private state."""
    if not path.is_absolute() or ".." in path.parts:
        raise Refused("Use an absolute location without parent traversal.")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(path.anchor, flags)
    try:
        for part in path.parts[1:]:
            if checkout is not None:
                parent = _check_parent(fd, checkout)
            try:
                child = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError:
                if checkout is None or not create:
                    raise
                if parent.st_mode & 0o022 and not parent.st_mode & stat.S_ISVTX:
                    raise Refused("Unsafe private state parent.")
                os.mkdir(part, 0o700, dir_fd=fd)
                os.fsync(fd)
                child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        if checkout is not None:
            info = _check_parent(fd, checkout)
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise Refused("Private state requires an owner-only directory.")
        yield fd
    finally:
        os.close(fd)


def _read(directory, name, limit=LIMIT):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_nlink != 1):
            raise Refused("Use an owner-only regular file without links.")
        data = stream.read(limit + 1)
        after = os.fstat(fd)
        if (len(data) > limit or len(data) != info.st_size
                or info.st_ctime_ns != after.st_ctime_ns):
            raise Refused("Private input was too large or changed during the read.")
        return data


def read_brief(path):
    """Validate one bounded plain-text source. Preview never creates private state."""
    try:
        source = Path(path).absolute()
        with _directory(source.parent) as directory:
            data = _read(directory, source.name)
        if not data.decode("utf-8").strip() or b"\0" in data:
            raise Refused("Provide a non-empty UTF-8 brief without NUL bytes.")
        return data
    except (OSError, ValueError):
        raise Refused("Cannot read the private brief. Check its path and UTF-8 text.") from None


def _publish(directory, name, data):
    temp = "." + secrets.token_hex(16)
    fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, name, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        try:
            os.unlink(temp, dir_fd=directory)
        except FileNotFoundError:
            pass


@dataclass(frozen=True)
class Claim:
    assignment: str
    generation: int
    nonce: str


def _identity(cwd):
    info = checkout_writer._root(cwd).stat()
    return info.st_dev, info.st_ino


@contextmanager
def _private_writer(cwd):
    """Use the queue's directory lock, with an explicit descriptor for a cooperating child.

    checkout_writer.hold keeps its descriptor private. Here the child must retain a
    copy until exit. Never explicitly unlock the shared open file description.
    """
    try:
        root = checkout_writer._root(cwd)
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except (OSError, RuntimeError) as exc:
        raise checkout_writer.Unavailable("Cannot verify the checkout.") from exc
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            info = os.fstat(fd)
            identity = info.st_dev, info.st_ino
            if identity != _identity(cwd):
                raise checkout_writer.Unavailable("Checkout changed during binding.")
        except (OSError, RuntimeError) as exc:
            raise checkout_writer.Unavailable("Cannot acquire the checkout writer lock.") from exc
        yield fd, identity
    finally:
        os.close(fd)


class _Terminal:
    """Borrow the adapter's input descriptor and check it at launch boundaries."""

    def __init__(self, fd):
        self.fd = fd
        self.original = self._snapshot()

    def _snapshot(self):
        try:
            info = os.fstat(self.fd)
            attrs = termios.tcgetattr(self.fd)
            # A hung-up PTY can still answer both isatty and tcgetattr.
            poller = select.poll()
            poller.register(self.fd, select.POLLIN)
            if not any(mask & (select.POLLHUP | select.POLLERR | select.POLLNVAL)
                       for _, mask in poller.poll(0)):
                return info.st_dev, info.st_ino, info.st_rdev, attrs
        except (OSError, ValueError, termios.error):
            pass
        raise Refused("Cannot verify the private terminal.")

    def verify(self, *, child_active=False):
        original, self.original = self.original, None
        # A running child may change terminal settings until it exits. The
        # device must still be the one borrowed at launch, without a hangup.
        current = self._snapshot()
        if original is None or current[:3] != original[:3] or (
                not child_active and current[3] != original[3]):
            raise Refused("The private terminal or its settings changed.")
        self.original = original


def _finished_attempt(result, expected_sha):
    """Private jobs have exactly one attempt. A dropped job never ran."""
    code = result.get("exit")
    if (result.get("head") != expected_sha or type(code) is not int or not 0 <= code <= 255
            or result.get("dropped", False) is not False
            or any(key in result for key in ("flake", "rerun", "rerun_of"))):
        return False
    cut = result.get("cut")
    if cut is None or cut is False:
        return True  # The command itself may return a reserved exit code.
    exits = {gate.CUT_WALL: 124, gate.CUT_DIED: 125, gate.CUT_LOCK: 126,
             gate.CUT_CALLER: gate.CALLER_EXIT}
    return isinstance(cut, str) and exits.get(cut) == code


def _job_path(repo):
    # The binding stores no working directory name. A subdirectory can share
    # the checkout lock but its jobs do not match the supervisor's exact path.
    return hashlib.sha256(os.fsencode(repo)).hexdigest()


def _inputs(directory, revision, checkpoint):
    """Read the snapshots pinned by a supervisor or validated job record."""
    data = _read(directory, "brief")
    if hashlib.sha256(data).hexdigest() != revision:
        raise Refused("Private brief changed.")
    progress = b""
    if checkpoint is not None:
        progress = _read(directory, "progress-%d" % checkpoint["generation"])
        if hashlib.sha256(progress).hexdigest() != checkpoint.get("digest"):
            raise Refused("Private checkpoint changed.")
    return data, progress


def _job_inputs(fd, record):
    # Before checkpoint a child uses the prior generation's progress, if any.
    generation = record["generation"]
    if record["status"] == "acknowledged":
        generation -= 1
    if "progress" not in record:
        return False
    checkpoint = record["progress"]
    if generation:
        if (not isinstance(checkpoint, dict) or type(checkpoint.get("generation")) is not int
                or checkpoint["generation"] != generation):
            return False
    elif checkpoint is not None:
        return False
    _inputs(fd, record.get("revision"), checkpoint)
    return True


def _marker_file(parent, marker):
    fd = os.open(marker, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    return os.fdopen(fd, "rb")


def _supervised(parent, checkout, name):
    """Check the supervisor's exclusive lock without contending with other readers."""
    with _directory(parent, checkout=checkout) as directory, \
            _marker_file(directory, "active-%d-%d" % checkout) as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_nlink != 1
                or stream.read(33) != name.encode("ascii")):
            return False
        try:
            fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        return False


def _binding_object(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise Refused("Ambiguous private binding.")
    return record


def accepts_job(root, repo, env, address, *, publication=None):
    """Check routing for a cooperating child. A marker alone grants no access."""
    host = env.get("AGENTIK_HOST")
    if host not in ("claude", "codex") or root != resolver.state_dir(env):
        return False
    try:
        checkout = _identity(repo)
        parent = root / "assignments"
        with _directory(parent, checkout=checkout) as fd:
            name = _read(fd, "active-%d-%d" % checkout, 32).decode("ascii")
        prefix = gate.CODEX_PREFIX if host == "codex" else ""
        if not re.fullmatch("[a-f0-9]{32}", name) or address != prefix + "private-" + name:
            return False
        with ExitStack() as probe:
            # Only the last check under queue.lock keeps the descriptor until
            # publication. Never wait for the supervisor while holding that lock.
            scope = probe if publication is None else publication
            fd = scope.enter_context(_directory(parent / name, checkout=checkout))
            if publication is not None:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            raw = _read(fd, "binding.json")
            record = json.loads(raw, object_pairs_hook=_binding_object)
            return (isinstance(record, dict) and record.get("schema") == "agentik.assignment/1"
                    and record.get("id") == name and record.get("host") == host
                    and record.get("checkout") == list(checkout)
                    and record.get("job_path") == _job_path(repo)
                    and type(record.get("generation")) is int and record["generation"] > 0
                    and str(record["generation"]) == env.get("AGENTIK_CHAIN_GEN")
                    and record.get("on_finish") == "pause"
                    and record.get("status") in ("acknowledged", "checkpoint")
                    and _job_inputs(fd, record)
                    and _read(fd, "binding.json") == raw
                    and _supervised(parent, checkout, name))
    except (OSError, ValueError, RecursionError, Refused, checkout_writer.Unavailable):
        return False


class Binding:
    """One supervisor holds the writer lock, the pinned revision and current claim."""

    def __init__(self, directory, name, cwd, identity, host, data, state, parent, marker, writer,
                 terminal):
        self._lock = threading.Lock()
        self._terminal = terminal
        self._writer = writer
        self._directory = directory
        self._name = name
        self._cwd = cwd
        self._identity = identity
        self._host = host
        self._state = state
        self._parent = parent
        self._marker = marker
        self._admission = None
        self._jobs = {}
        self._progress = None
        prefix = gate.CODEX_PREFIX if host == "codex" else ""
        self._address = prefix + "private-" + name
        self._revision = hashlib.sha256(data).hexdigest()
        self._claim = None
        self._record = None
        self._channel = None
        self._stopping = None
        self._child = None
        _publish(directory, "brief", data)
        self._advance(Claim(name, 1, secrets.token_hex(16)), "bound")

    def _end_admission(self):
        # The durable record may still allow jobs after a failed write.
        # Drop only the supervisor lock. Keep the marker and checkout lease.
        if self._admission is not None:
            self._admission.close()
            self._admission = None

    def _advance(self, claim, status, *, jobs=None, after_exit=False, progress=None):
        self._claim = None
        try:
            if progress is not None:
                _publish(self._directory, "progress-%d" % claim.generation, progress)
                self._progress = dict(generation=claim.generation,
                                      digest=hashlib.sha256(progress).hexdigest())
            self._save(claim, status, self._jobs if jobs is None else jobs, after_exit)
        finally:
            if self._claim is None:
                self._end_admission()

    def _save(self, claim, status, jobs, after_exit):
        record = json.dumps(dict(schema="agentik.assignment/1", checkout=self._identity,
                                 host=self._host, revision=self._revision, on_finish="pause",
                                 job_path=_job_path(self._cwd),
                                 id=claim.assignment, generation=claim.generation,
                                 nonce=claim.nonce, status=status,
                                 pid=self._child.pid if self._child else None,
                                 jobs=list(jobs.values()), progress=self._progress),
                            sort_keys=True).encode()
        if len(record) > LIMIT:
            raise Refused("Private job record exceeds the snapshot limit.")
        # A spawn, receipt, or gate read can outlive the snapshot checked
        # at entry. Never replace a binding that changed during that work.
        if self._record is not None:
            self._verify()
        _publish(self._directory, "binding.json", record)
        self._jobs = jobs
        self._record = record
        # The durable writes can outlast both the terminal and the child.
        # A clean exit still allows completion or rotation. A failed exit
        # must revoke admission before returning a usable claim.
        if status in ("acknowledged", "checkpoint"):
            self._poll_child(claim)
        elif after_exit:
            self._terminal_or_stop(claim)
        self._status = status
        if status in ("bound", "starting", "acknowledged", "checkpoint"):
            self._claim = claim

    @property
    def claim(self):
        if self._claim is None:
            raise Refused("Private assignment is inactive.")
        return self._claim

    def context(self, claim):
        """Resolve only the current private generation, including before each launch."""
        with self._lock:
            return self._resolve(claim)[0].decode("utf-8")

    def progress(self, claim):
        """The prior private checkpoint, separate from the pinned brief."""
        with self._lock:
            data = self._resolve(claim)[1]
            return data.decode("utf-8") if data else None

    def _resolve(self, claim):
        if self.claim != claim:
            raise Refused("Stale private assignment.")
        return self._verify()

    def _verify(self):
        """Verify the named state even after stop has revoked the launch claim."""
        try:
            # A descriptor survives a rename, but job routing and crash recovery
            # use the configured path. A check must never recreate missing state.
            with _directory(self._state / "assignments", checkout=self._identity) as parent:
                if not os.path.samestat(os.fstat(self._parent), os.fstat(parent)):
                    raise Refused("Private state changed.")
                info = _check_parent(self._directory, self._identity)
                if (info.st_uid != os.getuid() or info.st_mode & 0o077
                        or not os.path.samestat(info, os.stat(
                            self._name, dir_fd=parent, follow_symlinks=False))
                        or self._identity != _identity(self._cwd)
                        or _read(parent, self._marker) != self._name.encode()
                        or _read(self._directory, "binding.json") != self._record):
                    raise Refused("Private binding changed.")
            return _inputs(self._directory, self._revision, self._progress)
        except (OSError, ValueError, checkout_writer.Unavailable):
            raise Refused("Cannot verify private assignment.") from None

    def _require(self, claim, status):
        try:
            snapshot = self._resolve(claim)
            if self._status != status:
                raise Refused("Private assignment is in another phase.")
            return snapshot
        except Refused:
            # Restoring the snapshot can make the saved record routable again.
            # Check for loss even when the transition failed before capture.
            if (self._claim is not None and self._claim == claim
                    and self._status in ("acknowledged", "checkpoint")):
                self._poll_child(claim)
            raise

    def _begin_stop(self, claim):
        self._advance(claim, "stopping")
        self._stopping = claim

    def _poll_child(self, claim):
        """Close admission on failure or terminal loss, including on retry paths."""
        code = self._child.poll()
        if code is not None and code != 0:
            self._begin_stop(claim)
            raise Refused("Private child exited unsuccessfully. Stop the assignment.")
        self._terminal_or_stop(claim, child_active=code is None)
        return code

    def _terminal_or_stop(self, claim, *, child_active=False):
        """On terminal loss allow only shutdown, including reaping a live child."""
        if self._terminal:
            try:
                self._terminal.verify(child_active=child_active)
            except Refused:
                self._begin_stop(claim)
                raise

    def reserve(self, claim, spawn):
        """The adapter passes the borrowed writer descriptor to this child only."""
        with self._lock:
            self._require(claim, "bound")
            if self._terminal:
                self._terminal.verify()
            self._advance(claim, "starting")
            # A failed spawn may have created a child. Keep the checkout marker.
            self._claim = None
            self._verify()
            self._terminal_or_stop(claim)
            self._child, self._channel = spawn(self._writer)
            self._advance(claim, "starting")
            return self._child, self._channel

    def acknowledge(self, claim, child, channel, *, timeout=5):
        """The adapter owns the Popen handle and its dedicated inherited socket.

        A receipt binds the exact bytes, fresh generation nonce and expected PID.
        It proves a read by the cooperating adapter, never that work has begun.
        """
        with self._lock:
            brief, progress = self._require(claim, "starting")
            if child is not self._child or channel is not self._channel:
                raise Refused("Wrong private child or channel.")
            # Fixed nonce, length-prefixed authority, then optional progress to EOF.
            payload = bytes.fromhex(claim.nonce) + len(brief).to_bytes(4, "big") + brief + progress
            device, inode = self._identity
            owner = f"{child.pid}:{device}:{inode}:".encode("ascii")
            expected = hashlib.sha256(owner + payload).digest()
            self._terminal_or_stop(claim, child_active=True)
            deadline = time.monotonic() + timeout
            receipt = bytearray()
            try:
                if child.poll() is not None:
                    raise Refused("Private child already exited.")
                channel.settimeout(timeout)
                channel.sendall(payload)
                channel.shutdown(socket.SHUT_WR)
                while len(receipt) < len(expected):
                    channel.settimeout(max(0, deadline - time.monotonic()))
                    part = channel.recv(len(expected) - len(receipt))
                    if not part:
                        break
                    receipt.extend(part)
                if receipt != expected or child.poll() is not None:
                    raise Refused("Private child did not confirm its assignment.")
                self._resolve(claim)
            except (OSError, Refused):
                self._advance(claim, "unconfirmed")
                raise Refused("Private child acknowledgment failed.") from None
            self._terminal_or_stop(claim, child_active=True)
            self._advance(claim, "acknowledged")

    @property
    def job_address(self):
        """Stable private gate destination independent of any inherited queue chain."""
        return self._address

    def job_environment(self, claim, env):
        """Prepare gate routing for a cooperating child before reserving its start."""
        from agentik_runner import launch

        with self._lock:
            self._require(claim, "bound")
            if resolver.state_dir(env) != self._state or not state.main_sitting(env):
                raise Refused("Cannot route private jobs from this environment.")
            name = self._address.removeprefix(gate.CODEX_PREFIX)
            child = dict(env)
            for key in (gate.JOB_MARK, "AGENTIK_HANDOFF", "AGENTIK_CODEX_WORK",
                        "AGENTIK_CODEX_CHAIN", "CODEX_THREAD_ID", "AGENTIK_CHAIN"):
                child.pop(key, None)
            if self._host == "codex":
                from . import codex_chain
                child = codex_chain.child_env(child, name, claim.generation)
            else:
                child = launch.scrub(child)
                child[gate.CHAIN_VAR] = name
                child.update(AGENTIK_HOST="claude", AGENTIK_CHAIN_GEN=str(claim.generation))
            # A private gate address alone looks like an ordinary queue chain.
            # Mark both hosts after their launch environment has been scrubbed.
            child[gate.PRIVATE_MARK] = "1"
            if gate.chain_for(self._state, child, None) != self._address:
                raise Refused("Cannot verify the private gate destination.")
            return child

    def _pin_job(self, gid, entry):
        if (not entry or entry.get("id") != gid or entry.get("chain") != self._address
                or entry.get("repo") != str(self._cwd)
                or not gate._clean_head(entry.get("expected_sha"))
                or not isinstance(entry.get("branch"), str) or not entry["branch"]):
            raise Refused("Cannot verify a private gate job and its inputs.")
        return dict(job_id=gid, branch=entry["branch"], expected_sha=entry["expected_sha"])

    def _delivered(self, known):
        """Find fast jobs without consuming the private chain's result notices."""
        inbox = gate.chain_inbox(self._state, self._address)
        for name in sorted(gate._listdir(inbox, strict=True)):
            if not name.endswith(".json"):
                continue
            gid = name[:-5]
            if gid in known or not gate.ID.fullmatch(gid):
                continue
            notice = gate._load(inbox / name, strict=True)
            result = gate._load(gate.result_path(self._state, gid), strict=True)
            if (not notice or not result or notice.get("kind") != "gate"
                    or any(notice.get(k) != result.get(k)
                           for k in ("id", "chain", "repo", "head", "exit"))
                    or type(notice.get("exit")) is not int or type(result.get("exit")) is not int
                    or not 0 <= result["exit"] <= 255):
                raise Refused("Cannot verify a delivered private job.")
            yield gid, self._pin_job(gid, result)

    def _capture(self, requested=()):
        """Stage pins for the next record. A refused transition must not expose them."""
        jobs = self._jobs.copy()
        try:
            # Gate writes the notice before removing the queue entry. Read the
            # queue first so a completion cannot fall between the two reads.
            # Keep other chains for comparison only. A delivered or requested
            # job may have the same ID as one of their entries.
            entries = {e["id"]: e for e in gate.entries(self._state, strict=True)}
            queued = {gid: e for gid, e in entries.items() if e.get("chain") == self._address}
            delivered = dict(self._delivered(jobs))
            # Keep jobs still in the queue in submission order during delivery.
            jobs.update((gid, pin) for gid, pin in delivered.items() if gid not in queued)
            for gid in [*queued, *requested]:
                if not isinstance(gid, str) or not gate.ID.fullmatch(gid):
                    raise Refused("Invalid private gate job identifier.")
                if gid in delivered:
                    jobs[gid] = delivered[gid]
                elif gid not in jobs:
                    # A result can be present before its notice is published.
                    result = gate._load(gate.result_path(self._state, gid), strict=True)
                    jobs[gid] = self._pin_job(gid, result if result is not None else entries.get(gid))
            for gid, pin in jobs.items():
                if gid in entries and self._pin_job(gid, entries[gid]) != pin:
                    raise Refused("Queued inputs disagree with a private gate job.")
        except (gate.GateError, ValueError, RecursionError):
            raise Refused("Cannot read private gate jobs.") from None
        return jobs

    def _job_status(self, gid, pin):
        try:
            # The result and queue entry can coexist during delivery.
            entry = gate._load(gate._queue(self._state) / (gid + ".json"), strict=True)
            if entry is not None and self._pin_job(gid, entry) != pin:
                return dict(state="mismatch")
            result = gate._load(gate.result_path(self._state, gid), strict=True)
            if result is None:
                return dict(state="pending" if entry is not None else "unavailable")
            if (self._pin_job(gid, result) != pin
                    or not _finished_attempt(result, pin["expected_sha"])):
                return dict(state="mismatch")
            return dict(state="finished", exit=result["exit"])
        except Refused:
            return dict(state="mismatch")
        except (gate.GateError, ValueError, RecursionError):
            return dict(state="unavailable")

    def job_evidence(self, claim):
        """Report results only for the original attempt and its exact inputs.

        A finished job is historical evidence. It never authorizes a different HEAD.
        """
        with self._lock:
            self._resolve(claim)
            # A result can change while reading a later job. Compare only the
            # reported fields of pinned jobs, leaving unrelated work alone.
            observed = {gid: self._job_status(gid, pin) for gid, pin in self._jobs.items()}
            evidence = []
            for gid, pin in self._jobs.items():
                status = observed[gid]
                if self._job_status(gid, pin) != status:
                    status = dict(state="unavailable")
                evidence.append(dict(pin, **status))
            self._resolve(claim)
            return evidence

    def checkpoint(self, claim, *, progress, jobs=()):
        """A checkpoint records intent to rotate. It cannot start the next child."""
        with self._lock:
            self._require(claim, "acknowledged")
            if self._poll_child(claim) is not None:
                raise Refused("Cannot checkpoint an exited child.")
            try:
                data = progress.encode("utf-8") if isinstance(progress, str) else b""
            except UnicodeError:
                raise Refused("Private progress requires UTF-8 text.") from None
            if not data or len(data) > LIMIT or b"\0" in data or not progress.strip():
                raise Refused("Provide bounded non-empty private progress.")
            try:
                captured = self._capture(jobs)
                self._verify()
            finally:
                # A failed queue read is retryable only while the child and
                # terminal still permit work. Revoke admission on either loss.
                code = self._poll_child(claim)
            if code is not None:
                raise Refused("Cannot checkpoint an exited child.")
            # The prior binding stays authoritative until both writes are durable.
            self._advance(claim, "checkpoint", jobs=captured, progress=data)

    @contextmanager
    def _final_capture(self, claim=None):
        """Exclude new jobs from the final queue read through the binding write."""
        try:
            fcntl.flock(self._directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            # An admitted job may finish publishing, but a failed child or a
            # lost terminal must not admit another one. Stop already revoked
            # admission and has no active claim to check.
            if claim is not None:
                self._poll_child(claim)
            raise Refused("Cannot close private job admission. Retry after publication.") from None
        try:
            yield
        finally:
            fcntl.flock(self._directory, fcntl.LOCK_UN)

    def _capture_after_exit(self, claim):
        if self._poll_child(claim) is None:
            raise Refused("Private child has no verified successful exit.")
        # Recheck the terminal even if the queue read itself needs a retry.
        try:
            return self._capture()
        finally:
            self._terminal_or_stop(claim)

    def rotate(self, claim):
        with self._lock:
            self._require(claim, "checkpoint")
            with self._final_capture(claim):
                jobs = self._capture_after_exit(claim)
                self._child = self._channel = None
                successor = Claim(claim.assignment, claim.generation + 1, secrets.token_hex(16))
                self._advance(successor, "bound", jobs=jobs, after_exit=True)
                return self.claim

    def stop(self):
        """Revoke all starts. Return the exact live handle for adapter shutdown.

        The adapter must call again after reaping it. Never infer exit from a PID.
        """
        with self._lock:
            if self._status in ("complete", "stopped"):
                return None
            if self._stopping is None:
                # Even a failed publication must leave the adapter able to reap
                # its child. The marker stays for reconciliation in that case.
                try:
                    claim = self.claim
                    self._resolve(claim)
                    self._begin_stop(claim)
                except (Refused, OSError):
                    if self._child is not None and self._child.poll() is None:
                        return self._child
                    raise
                finally:
                    self._claim = None
                    self._end_admission()
            if self._child is not None and self._child.poll() is None:
                return self._child
            # Keep the stopping claim for a retry if publication is still in flight.
            with self._final_capture():
                stopping, self._stopping = self._stopping, None
                self._verify()
                self._advance(stopping, "stopped", jobs=self._capture())
            return None

    def finish(self, claim):
        with self._lock:
            self._require(claim, "acknowledged")
            with self._final_capture(claim):
                jobs = self._capture_after_exit(claim)
                self._advance(claim, "complete", jobs=jobs, after_exit=True)


@contextmanager
def bind(cwd, env, host, source, *, terminal_fd=None):
    """Bind under checkout exclusion. No child or source path in persisted metadata."""
    if host not in ("claude", "codex"):
        raise Refused("Unsupported private assignment host.")
    terminal = _Terminal(terminal_fd) if terminal_fd is not None else None
    with _private_writer(cwd) as (writer, identity):
        data = read_brief(source)
        root = resolver.state_dir(env) / "assignments"
        with _directory(root, checkout=identity, create=True) as parent:
            active = "active-%d-%d" % identity
            try:
                os.stat(active, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise Refused("An earlier private assignment exists. Check its child and reconcile first.")
            name = secrets.token_hex(16)
            os.mkdir(name, 0o700, dir_fd=parent)
            os.fsync(parent)
            directory = os.open(name, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)
            try:
                binding = Binding(directory, name, Path(cwd).resolve(), identity, host,
                                  data, root.parent, parent, active, writer, terminal)
                # The marker also survives a crash before spawning or after child exit.
                _publish(parent, active, name.encode())
                # Only the supervisor keeps this descriptor. The checkout writer
                # can outlive it in a child, and the marker survives both.
                with _marker_file(parent, active) as marker:
                    fcntl.flock(marker, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    binding._admission = marker
                    try:
                        binding._verify()
                        yield binding
                    finally:
                        with binding._lock:
                            binding._claim = binding._stopping = None
                            if binding._status in ("complete", "stopped"):
                                binding._verify()
                                os.unlink(active, dir_fd=parent)
                                os.fsync(parent)
            finally:
                os.close(directory)
