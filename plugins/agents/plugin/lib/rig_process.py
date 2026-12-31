"""Own the process group of the rig's Unsloth server, including its llama-server."""
import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from apilane import proc  # noqa: E402
from apilane.fs import atomic_write  # noqa: E402


def launch(record: Path, argv: list) -> None:
    if os.path.lexists(record):
        raise SystemExit("Unsloth already has a run record. Run agentik agents rig down unsloth first.")
    with record.with_suffix(".log").open("ab") as log:
        server = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log,
                                  stderr=subprocess.STDOUT, start_new_session=True)
    try:
        stamp = proc.started(server.pid)
        if not stamp or server.poll() is not None:
            raise SystemExit("Unsloth did not start. See unsloth.log.")
        data = {"pid": server.pid, "started": stamp}
        atomic_write(str(record), json.dumps(data).encode())
    except BaseException:
        if server.poll() is None:
            try:
                os.killpg(server.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        server.wait(timeout=5)
        raise


def wait_group(pid: int, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while True:
        try:
            os.killpg(pid, 0)
        except ProcessLookupError:
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.1)


def stop(record: Path) -> None:
    if not record.exists():
        return
    saved = json.loads(record.read_bytes())
    pid, stamp = saved["pid"], saved["started"]
    if type(pid) is not int or pid <= 1 or pid == os.getpgrp():
        raise SystemExit("Invalid Unsloth group record.")
    if wait_group(pid, 0):
        record.unlink()
        return
    if not proc.alive(pid, stamp) or os.getpgid(pid) != pid:
        raise SystemExit("Cannot confirm the Unsloth process group. Left it alone.")
    try:
        os.killpg(pid, signal.SIGTERM)
        if not wait_group(pid, 5):
            # A parent may exit immediately while its model server stays behind.
            if not proc.alive(pid, stamp) or os.getpgid(pid) != pid:
                raise SystemExit("Cannot confirm the remaining group. Kept its run record.")
            os.killpg(pid, signal.SIGKILL)
            if not wait_group(pid, 5):
                raise SystemExit("Unsloth's group did not exit. Kept its run record.")
    except ProcessLookupError:
        if not wait_group(pid, 0):
            raise SystemExit("Unsloth leader exited with the group still present. Kept its run record.")
    record.unlink()


def main() -> None:
    action, state, *args = sys.argv[1:]
    folder = Path(state)
    with (folder / "unsloth.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        record = folder / "unsloth.group"
        if action == "start":
            launch(record, ["unsloth", "run", *args])
        elif action == "stop":
            stop(record)
        else:
            raise SystemExit("Expected start or stop.")


if __name__ == "__main__":
    main()
