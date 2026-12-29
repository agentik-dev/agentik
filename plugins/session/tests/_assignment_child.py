"""An isolated child that reads one private revision and waits for a test exit code."""
import socket
import subprocess
import sys
from contextlib import contextmanager

STUB = """
import fcntl, hashlib, os, socket, sys
channel = socket.socket(fileno=int(sys.argv[1]))
mode = sys.argv[2]
writer = int(sys.argv[3])
os.set_inheritable(writer, False)
fcntl.flock(writer, fcntl.LOCK_EX | fcntl.LOCK_NB)
info = os.fstat(writer)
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
        inode = info.st_ino + int(mode == "wrong-checkout")
        owner = f"{pid}:{info.st_dev}:{inode}:".encode("ascii")
        channel.sendall(hashlib.sha256(owner + payload).digest())
    code = int(sys.stdin.readline())
    if mode == "enqueue":
        from claude_session import gate, resolver
        root = resolver.state_dir(os.environ)
        assert str(root) == sys.argv[4]
        gate.enqueue(root, os.getcwd(), ["fixture"], dict(os.environ), [], 60,
                     "", None, 1800000000)
    sys.exit(code)
"""


@contextmanager
def stub(writer, mode="ok", *, env=None, state=None):
    with channel_pair() as (parent, child):
        args = [sys.executable, "-B", "-c", STUB, str(child.fileno()), mode, str(writer)]
        if state is not None:
            args.append(str(state))
        with subprocess.Popen(args, env=env,
                              pass_fds=(child.fileno(), writer), stdin=subprocess.PIPE,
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
        yield binding.reserve(claim, lambda writer: stack.enter_context(stub(writer, mode)))
