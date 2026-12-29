"""Private brief snapshots for a single uninterrupted supervisor lifetime.

Only the supervisor advances a binding. There is deliberately no operation
to reclaim a crashed supervisor's child or substitute a queue handoff.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import socket
import stat
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from agentik_core import checkout_writer

from . import resolver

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
def _directory(path, *, checkout=None):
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
                if checkout is None:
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


class Binding:
    """One supervisor holds the writer lock, the pinned revision and current claim."""

    def __init__(self, directory, name, cwd, identity, host, data):
        self._lock = threading.Lock()
        self._directory = directory
        self._cwd = cwd
        self._identity = identity
        self._host = host
        self._revision = hashlib.sha256(data).hexdigest()
        self._claim = None
        self._record = None
        self._child = None
        _publish(directory, "brief", data)
        self._advance(Claim(name, 1, secrets.token_hex(16)), "bound")

    def _advance(self, claim, status):
        record = json.dumps(dict(schema="agentik.assignment/1", checkout=self._identity,
                                 host=self._host, revision=self._revision, on_finish="pause",
                                 id=claim.assignment, generation=claim.generation,
                                 nonce=claim.nonce, status=status,
                                 pid=self._child.pid if self._child else None), sort_keys=True).encode()
        self._claim = None  # an uncertain write or directory sync disarms the supervisor
        _publish(self._directory, "binding.json", record)
        self._record = record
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
            return self._resolve(claim)

    def _resolve(self, claim):
        if self.claim != claim:
            raise Refused("Stale private assignment.")
        try:
            if (self._identity != _identity(self._cwd)
                    or _read(self._directory, "binding.json") != self._record):
                raise Refused("Private binding changed.")
            data = _read(self._directory, "brief")
            if hashlib.sha256(data).hexdigest() != self._revision:
                raise Refused("Private brief changed.")
            return data.decode("utf-8")
        except (OSError, ValueError, checkout_writer.Unavailable):
            raise Refused("Cannot verify private assignment.") from None

    def _require(self, claim, status):
        text = self._resolve(claim)
        if self._status != status:
            raise Refused("Private assignment is in another phase.")
        return text

    def reserve(self, claim):
        """Spend this generation's single start before the adapter starts a child."""
        with self._lock:
            self._require(claim, "bound")
            self._advance(claim, "starting")

    def acknowledge(self, claim, child, channel, *, timeout=5):
        """The adapter owns the Popen handle and its dedicated inherited socket.

        A receipt binds the exact bytes, fresh generation nonce and expected PID.
        It proves a read by the cooperating adapter, never that work has begun.
        """
        with self._lock:
            text = self._require(claim, "starting")
            self._child = child
            payload = bytes.fromhex(claim.nonce) + text.encode("utf-8")
            expected = hashlib.sha256(child.pid.to_bytes(8, "big") + payload).digest()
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
            self._advance(claim, "acknowledged")

    def checkpoint(self, claim):
        """A checkpoint records intent to rotate. It cannot start the next child."""
        with self._lock:
            self._require(claim, "acknowledged")
            if self._child.poll() is not None:
                raise Refused("Cannot checkpoint an exited child.")
            self._advance(claim, "checkpoint")

    def _exited(self):
        if self._child.poll() != 0:
            raise Refused("Private child has no verified successful exit.")

    def rotate(self, claim):
        with self._lock:
            self._require(claim, "checkpoint")
            self._exited()
            self._child = None
            self._advance(Claim(claim.assignment, claim.generation + 1, secrets.token_hex(16)), "bound")
            return self.claim

    def finish(self, claim):
        with self._lock:
            self._require(claim, "acknowledged")
            self._exited()
            self._advance(claim, "complete")


@contextmanager
def bind(cwd, env, host, source):
    """Bind under checkout exclusion. No child or source path in persisted metadata."""
    if host not in ("claude", "codex"):
        raise Refused("Unsupported private assignment host.")
    with checkout_writer.hold(cwd):
        identity = _identity(cwd)
        data = read_brief(source)
        root = resolver.state_dir(env) / "assignments"
        with _directory(root, checkout=identity) as parent:
            name = secrets.token_hex(16)
            os.mkdir(name, 0o700, dir_fd=parent)
            os.fsync(parent)
            directory = os.open(name, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)
            try:
                binding = Binding(directory, name, cwd, identity, host, data)
                try:
                    yield binding
                finally:
                    with binding._lock:
                        binding._claim = None
            finally:
                os.close(directory)
