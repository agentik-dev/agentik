"""Row cw6-bounded-floor: bounded starts its command in the command's own group on every
Python from 3.9 (Popen's process_group came with 3.11; below it, preexec_fn=os.setpgrp)."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tests._timing import scaled

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "bounded"
PIDS = ("import os; "
        "print(os.getpid(), os.getpgrp(), os.getsid(0), os.getsid(os.getppid()), flush=True)")
TREE = ("import os, subprocess, sys, time; "
        "g = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
        "print(os.getpid(), g.pid, flush=True); time.sleep(30)")


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class BoundedFloor(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.env = dict(os.environ, HOME=str(self.tmp), BOUNDED_GRACE="0.5")
        for name in ("BOUNDED_DEPTH", "CLAUDE_SESSION_GATE_JOB"):
            self.env.pop(name, None)

    def run_bounded(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), "--lock", str(self.tmp / "lock"), *args],
                              env=self.env, cwd=str(self.tmp), capture_output=True, text=True,
                              timeout=scaled(20))

    def test_the_command_leads_its_own_group(self):
        done = self.run_bounded("--", sys.executable, "-c", PIDS)
        self.assertEqual(done.returncode, 0, done.stderr)
        pid, pgrp, sid, parent_sid = (int(n) for n in done.stdout.split())
        self.assertEqual(pid, pgrp)
        self.assertNotEqual(pgrp, os.getpgrp())
        self.assertEqual(sid, parent_sid)  # its own group, never its own session

    def test_the_wall_ends_the_command_and_its_child(self):
        done = self.run_bounded("--wall", str(scaled(1)), "--", sys.executable, "-c", TREE)
        pids = [int(n) for n in done.stdout.split()]
        self.addCleanup(self.stop, pids)
        self.assertEqual(done.returncode, 124, done.stderr)
        self.assertEqual(len(pids), 2, done.stdout + done.stderr)
        deadline = time.monotonic() + scaled(scaled(1))
        while any(alive(p) for p in pids) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual([p for p in pids if alive(p)], [])

    def stop(self, pids):
        """Only on a failure: the two processes this test's command started, by pid."""
        for pid in pids:
            if alive(pid):
                try:
                    os.kill(pid, 9)
                except OSError:
                    pass


if __name__ == "__main__":
    unittest.main()
