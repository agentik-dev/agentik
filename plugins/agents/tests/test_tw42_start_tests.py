#!/usr/bin/python3
"""Row tw42-start-tests: the start's folder in flight and the test harness rows, n352, n359, n360
(n351 is al28's real-start test).

n352: a process ended by SIGKILL, or by a default SIGTERM, while a start runs leaves its
`apilane-start-` folder; the next start, in any process, removes each such folder whose owner pid
is gone and whose recorded group has ended (n387), so after it none is left. n359: tw31's
`quiet` is `Server.quiet`, so a line `hear` holds, whole or partial, is not quiet. n360:
`stray_lines` flags a quote with no space after its `>` and a backticked bare line in the front
matter.

Run as `python3 tests/test_tw42_start_tests.py [Class]`. No test starts the real claude: the
starts run `/bin/sh` under a list's copy for a wall, in a temp folder of their own. Stdlib, 3.9.
"""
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
import test_al26_harness_surface as al26  # noqa: E402  (its `stray_lines`)
import test_tw31_checktool_calls as tw31  # noqa: E402  (its server's world)
from apilane import check as C, fanout as F, proc, runs as RUNS  # noqa: E402
from _timing import scaled  # noqa: E402

LIB = os.path.dirname(os.path.dirname(os.path.realpath(F.__file__)))

# tw35 review 1's `child_kill.py`: two commands, the second ends this process (argv[3]) while its
# start is in flight; with no argv[3] the one command exits 0 and the process returns
CHILD = r"""import os, sys, types
sys.path.insert(0, sys.argv[1])
from apilane import check as C, fanout as F
F._start_base = lambda job, shard: "made-up-base"
F._start_tree = lambda job, base: [("100755", "scripts/check"), ("100644", "README")]
job = types.SimpleNamespace(shards=[object()], dirs=[], check={})
roots = types.SimpleNamespace(home=sys.argv[2])
cmds = [["/bin/sh", "-c", "exit 0"]]
if len(sys.argv) > 3:
    cmds.append(["/bin/sh", "-c", "kill -%s %d; sleep 5" % (sys.argv[3], os.getpid())])
start = lambda argv, **k: C.start(argv, wrap=lambda a, **_k: list(a), **k)
F.check_starts(job, roots, {"shards": [cmds]}, start=start)
"""


class KilledStartTest(unittest.TestCase):
    """n352: a start ended in flight leaves its folder until the next start, which removes it;
    n387: once the group its command left running, here `sleep 5`, is ended, so none is left."""

    def child(self, tmp, *sig):
        env = dict(os.environ, TMPDIR=tmp)
        return subprocess.run([sys.executable, "-I", "-c", CHILD, LIB, tmp] + list(sig), env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=scaled(60))

    def left(self, tmp):
        return sorted(n for n in os.listdir(tmp) if n.startswith("apilane-start-"))

    def end_group(self, tmp, name):
        """n387: the group the killed start recorded ended, and waited for until it is gone;
        n399: killed once, then waited for by signal 0, so a pgid taken again is not killed;
        n419: the one SIGKILL only where `ps` dates the leader within the record's `at` to `by`."""
        with open(C.group_at(os.path.join(tmp, name, "run")), "rb") as f:
            rec = json.loads(f.read())
        pg = rec["pid"]
        same = RUNS._began(proc.started, pg, rec["at"], rec.get("by")) is True
        deadline, sig = time.monotonic() + scaled(10), signal.SIGKILL if same else 0
        while time.monotonic() < deadline:
            try:
                os.killpg(pg, sig)
            except ProcessLookupError:
                return
            except OSError:
                pass
            sig = 0
            time.sleep(0.02)
        self.fail("group %d still runs" % pg)

    def test_kill_and_term_in_flight_leave_none_after_the_next_start(self):
        for sig in ("KILL", "TERM"):
            tmp = os.path.realpath(tempfile.mkdtemp(prefix="tw42-"))
            self.addCleanup(shutil.rmtree, tmp, True)
            p = self.child(tmp, sig)
            self.assertEqual(p.returncode, -getattr(signal, "SIG" + sig), p.stderr)
            self.assertEqual(len(self.left(tmp)), 1, "the start in flight left its folder")
            self.end_group(tmp, self.left(tmp)[0])
            p = self.child(tmp)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(self.left(tmp), [], sig)

    def test_a_live_owners_folder_and_another_name_stay(self):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="tw42-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        keep = ["apilane-start-%d-made" % os.getpid(), "apilane-start-made", "apilane-start-1"]
        for name in keep:
            os.mkdir(os.path.join(tmp, name))
        p = self.child(tmp)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.left(tmp), sorted(keep))


class QuietTest(tw31._Server):
    """n359: tw31's `quiet` is the server's, which counts a line `hear` holds, whole or partial."""

    def test_a_held_line_whole_or_partial_is_not_quiet(self):
        self.assertTrue(self.quiet(0.2))
        for held in (b'{"jsonrpc":"2.0","id":7}\n', b'{"jsonrpc":"2.0","id":7'):
            self.srv.buf = held
            self.assertEqual((self.quiet(0.2), self.srv.quiet(0.2)), (False, False), held)
        self.srv.buf = b""
        self.assertTrue(self.quiet(0.2))


class StrayLinesTest(unittest.TestCase):
    """n360: a planted file's quote with no space and its backticked bare front-matter line."""

    def test_a_tight_quote_and_a_backticked_bare_line_are_flagged(self):
        text = ("---\nname: made-up\n`agentik agents fanout JOB`\n---\n\n"
                ">agentik agents fanout JOB --json\n\nA sentence of prose.\n")
        got = " ".join(str(x) for x in al26.stray_lines(text))
        self.assertIn("`agentik agents fanout JOB`", got)
        self.assertIn(">agentik agents fanout JOB --json", got)


if __name__ == "__main__":
    unittest.main(verbosity=2)
