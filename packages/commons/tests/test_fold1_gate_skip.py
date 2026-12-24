"""Row fold1-bounded-gate-skip: in a gate job bounded skips its load rule; the load is faked."""
import os
import subprocess
import sys
import unittest
from pathlib import Path

from tests._timing import scaled

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "bounded"
SKIP = "bounded: load rule skipped: gate job"


def run(job, *opts):
    env = dict(os.environ, BOUNDED_LOADAVG="100000", BOUNDED_IDLE="5", BOUNDED_LOAD_POLL="0.1",
               BOUNDED_LOAD_MAX="0.3", BOUNDED_GRACE="0.5")
    for name in ("BOUNDED_DEPTH", "BOUNDED_IDLE_FLOOR", "CLAUDE_SESSION_GATE_JOB"):
        env.pop(name, None)
    env.update({} if job is None else {"CLAUDE_SESSION_GATE_JOB": job})
    done = subprocess.run([sys.executable, str(SCRIPT), *opts, "--", "true"], env=env,
                          capture_output=True, text=True, timeout=scaled(10))
    return done.returncode, done.stderr.splitlines()


class GateSkip(unittest.TestCase):
    def test_gate_job_skips_the_load_rule(self):
        self.assertEqual(run("20261128-101500-1", "--load", "4"), (0, [SKIP + " 20261128-101500-1"]))

    def test_an_id_out_of_shape_ends_the_line_at_gate_job(self):
        for job in ("a b", "x/y", "j" * 65):
            self.assertEqual(run(job, "--load", "4"), (0, [SKIP]))

    def test_unset_or_empty_stops_on_load(self):
        for job in (None, ""):
            code, lines = run(job, "--load", "4")
            self.assertEqual((code, lines[-1]), (2, "bounded: stop: load"))
            self.assertFalse([l for l in lines if "skipped" in l])

    def test_no_load_flag_prints_nothing(self):
        self.assertEqual(run("20261128-101500-1"), (0, []))
