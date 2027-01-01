#!/usr/bin/python3
"""Fill row tw44-start-sweep: the start's folder sweep after tw42, n386, n387, n389, n390.

n386: a dead start's folder the sweep cannot remove gets no stderr line from a start that does
not own it; a start's own folder that is not removed still says so. n387: the sweep keeps a dead
start's folder while the command group it recorded (`check.group_at`) still runs, and removes it
at the first start after that group ends. n389: a folder whose pid is taken by a live process
stays until that process ends, and the next start then removes it. n390: no line of `probe.py`'s
module docstring is over 100 characters.

Run as `python3 tests/test_tw44_start_sweep.py [Class]`. No test starts the real claude: the
starts run `/bin/sh` under a list's copy for a wall, in a temp folder of their own, and each
group a test leaves is ended in its cleanup. Stdlib, 3.9.
"""
import ast
import contextlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_tw42_start_tests as tw42  # noqa: E402  (its child that starts, or is killed in one)
from apilane import check as C, proc  # noqa: E402
from _timing import scaled  # noqa: E402

PROBE = os.path.join(tw42.LIB, "apilane", "probe.py")


def child(tmp, *sig):
    env = dict(os.environ, TMPDIR=tmp)
    return subprocess.run([sys.executable, "-I", "-c", tw42.CHILD, tw42.LIB, tmp] + list(sig),
                          env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          timeout=scaled(60))


def left(tmp):
    return sorted(n for n in os.listdir(tmp) if n.startswith("apilane-start-"))


def recorded_group(tmp, name):
    with open(C.group_at(os.path.join(tmp, name, "run")), "rb") as f:
        return json.loads(f.read())["pid"]


def end_group(pg, born, within=10.0):
    """The group `pg` killed, then waited for until no process of it is left; n399: killed once,
    then waited for by signal 0, so a pgid taken again while it waits is not killed. n419: the
    one SIGKILL only where `ps` still reads `born` for the leader, the start time the test read
    when it learnt `pg`; else none, and the group is waited for."""
    same = born is not None and proc.started(pg) == born
    deadline, sig = time.monotonic() + within, signal.SIGKILL if same else 0
    while time.monotonic() < deadline:
        try:
            os.killpg(pg, sig)
        except ProcessLookupError:
            return True
        except OSError:
            pass
        sig = 0
        time.sleep(0.02)
    return False


def dead_pid():
    p = subprocess.Popen(["/usr/bin/true"])
    p.wait()
    return p.pid


class StuckTest(unittest.TestCase):
    """n386: a folder the sweep cannot remove is not reported by a start that does not own it."""

    def setUp(self):
        if not shutil.which("chflags"):
            self.skipTest("no chflags")
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="tw44-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def stuck(self, name):
        path = os.path.join(self.tmp, name)
        os.mkdir(path)
        f = os.path.join(path, "f")
        open(f, "w").close()
        subprocess.run(["chflags", "uchg", f], check=True)
        self.addCleanup(subprocess.run, ["chflags", "nouchg", f])
        return path

    def test_a_dead_starts_stuck_folder_gets_no_line_from_later_starts(self):
        self.stuck("apilane-start-%d-stuck" % dead_pid())
        for _ in range(2):
            p = child(self.tmp)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertNotIn("was not removed", p.stderr)
        self.assertEqual(len(left(self.tmp)), 1)

    def test_an_own_folder_not_removed_still_says_so(self):
        path = self.stuck("apilane-start-%d-own" % os.getpid())
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            C._remove(path)
        self.assertIn("the start's temporary folder %s was not removed" % path, err.getvalue())


class OrphanTest(unittest.TestCase):
    """n387: a killed start's folder stays while its command's group runs, and goes after."""

    def test_the_folder_stays_while_the_recorded_group_runs(self):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="tw44-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        p = child(tmp, "KILL")
        self.assertEqual(p.returncode, -signal.SIGKILL, p.stderr)
        (name,) = left(tmp)
        pg = recorded_group(tmp, name)
        born = proc.started(pg)
        self.addCleanup(end_group, pg, born)
        os.killpg(pg, 0)        # its `sleep 5` still runs in the folder
        p = child(tmp)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(left(tmp), [name], "the folder of a running group was removed")
        self.assertTrue(end_group(pg, born))
        p = child(tmp)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(left(tmp), [])


class ReusedPidTest(unittest.TestCase):
    """n389: a folder whose pid a live process holds stays until that process ends."""

    def test_the_folder_goes_at_the_first_start_after_the_process_ends(self):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="tw44-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        live = subprocess.Popen(["/bin/sleep", "30"])
        self.addCleanup(live.wait)
        self.addCleanup(live.kill)
        name = "apilane-start-%d-reused" % live.pid
        os.mkdir(os.path.join(tmp, name))
        p = child(tmp)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(left(tmp), [name])
        live.kill()
        live.wait()
        p = child(tmp)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(left(tmp), [])


class ProbeDocTest(unittest.TestCase):
    """n390: `probe.py`'s module docstring holds no line over 100 characters."""

    def test_no_docstring_line_over_100(self):
        with open(PROBE, encoding="utf-8") as f:
            doc = ast.get_docstring(ast.parse(f.read()), clean=False)
        long_ = [(n, len(x)) for n, x in enumerate(doc.splitlines(), 1) if len(x) > 100]
        self.assertEqual(long_, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
