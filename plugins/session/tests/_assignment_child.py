"""An isolated child that reads one private revision and waits for a test exit code."""
import socket
import subprocess
import sys
from contextlib import contextmanager

STUB = """
import hashlib, os, socket, sys
channel = socket.socket(fileno=int(sys.argv[1]))
mode = sys.argv[2]
if mode == "missing":
    sys.exit(3)
with channel.makefile("rb") as reader:
    payload = reader.read()
    pid = os.getpid() + int(mode == "wrong-child")
    if mode == "omit-progress":
        payload = payload[:20 + int.from_bytes(payload[16:20], "big")]
    if mode == "wrong-revision":
        payload = payload[:-1]
    if mode == "wrong-generation":
        payload = bytes(16) + payload[16:]
    if mode != "silent":
        channel.sendall(hashlib.sha256(pid.to_bytes(8, "big") + payload).digest())
    sys.exit(int(sys.stdin.readline()))
"""


@contextmanager
def stub(mode="ok"):
    with channel_pair() as (parent, child):
        with subprocess.Popen([sys.executable, "-c", STUB, str(child.fileno()), mode],
                              pass_fds=(child.fileno(),), stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            child.close()
            try:
                yield proc, parent
            finally:
                if proc.poll() is None:
                    proc.kill()
                out, err = proc.communicate(timeout=5)
                assert not out and not err


@contextmanager
def channel_pair():
    a, b = socket.socketpair()
    with a, b:
        yield a, b


def exit_child(proc, code=0):
    proc.stdin.write(f"{code}\n".encode())
    proc.stdin.flush()
    assert proc.wait(timeout=5) == code


@contextmanager
def reserved(binding, claim, mode="ok"):
    from contextlib import ExitStack
    with ExitStack() as stack:
        yield binding.reserve(claim, lambda: stack.enter_context(stub(mode)))
