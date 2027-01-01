"""Run the real Spec CLI with a signal when the kernel reports log contention."""

import os
import select
import subprocess
import sys

from tests.test_s2_intake import REQLINT
from tests._timing import scaled


CONTENDER = """
import fcntl, os, runpy, sys
expected = os.stat(sys.argv[1])
flock = fcntl.flock
def observe(fd, flags):
    if flags == fcntl.LOCK_EX and os.path.samestat(expected, os.fstat(fd)):
        try:
            flock(fd, flags | fcntl.LOCK_NB)
        except BlockingIOError:
            print("waiting", flush=True)
        else:
            raise RuntimeError("expected the parent to hold the log lock")
    return flock(fd, flags)
fcntl.flock = observe
sys.argv = sys.argv[2:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def waiting_writer(test, date, *argv):
    """Return only after the child tried to lock the exact file held by the test."""
    runner = os.path.join(os.path.dirname(REQLINT), "agentik-spec")
    child = subprocess.Popen(
        [sys.executable, "-I", "-B", "-c", CONTENDER, test.plog, runner, *argv],
        cwd=test.repo, env=dict(test.env, AGENTIK_SPEC_DATE=date), stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def finish():
        if child.poll() is None:
            child.kill()
        if not child.stdout.closed:
            child.communicate(timeout=scaled(10))

    test.addCleanup(finish)
    test.assertTrue(select.select([child.stdout], [], [], scaled(20))[0], "no lock attempt")
    signal = child.stdout.readline()
    if not signal:
        test.fail(child.communicate(timeout=scaled(10))[1])
    test.assertEqual(signal, b"waiting\n")
    test.assertIsNone(child.poll())
    return child
