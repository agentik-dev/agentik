#!/usr/bin/python3
"""Row tw30-run-followups: wave 8's open run rows n245, n247 and n294's two notes.

n245: a plain job's `--detach --json` whose child ends before its start.json prints one error
object, `detach.ended` or `detach.lost`, as `fanout resume` does; its normal detach is unchanged.
n247: `fanout watch` reads a file cut in place and grown past its offset from its start. n294
(tw28 review 1 notes 1, 2): the run keeps a passing check start only from `check_plan`'s call,
and a start that returned None is never kept.

Run as `python3 tests/test_tw30_run_followups.py [Class]`. No test starts the real claude: every
turn and detached child is a stand-in, every home and state root a temp folder. Stdlib, 3.9.
"""
import io
import json
import os
import shutil
import sys
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al25_checkpoint_resume as al25  # noqa: E402  (its world and stand-ins)
import test_al28_check_start as al28  # noqa: E402  (its made-up commands and stand-in wall)
import test_tw8_live_status as tw8  # noqa: E402
from apilane import check as C  # noqa: E402
from apilane import cli as CLI  # noqa: E402
from apilane import fanout as F  # noqa: E402
from apilane import progress as PROG  # noqa: E402
from apilane import runs as RUNS  # noqa: E402

# the start record a stand-in child writes, as the real child does once it has reserved
CHILD = (r"""import json, os, sys
sys.stdin.read()
p = sys.argv[1]
with open(p + ".tmp", "w") as fh:
    json.dump({"pid": os.getpid(), "session": "s-made-up"}, fh)
os.rename(p + ".tmp", p)
""")


# -- n245: a plain job's detach under --json ------------------------------------------------------
class PlainDetachTest(al25.Resume):
    """`fanout JOB --yes --detach --json` for a plain job (no resume)."""

    def job_file(self):
        path = os.path.join(os.path.dirname(self.roots.home), "p1.json")
        with open(path, "w") as fh:
            json.dump(al25.obj({"commands": [al25.sh("true")], "rounds": 1}, id="p1",
                               repo=self.repo), fh)
        return path

    def main(self, *flags, child):
        out, err = io.StringIO(), io.StringIO()
        parts = CLI.Parts()
        parts.alive, parts.wall_backend = (lambda pid, started: False), (lambda: "test")
        with mock.patch.object(CLI, "agents_cli", None), \
                mock.patch("apilane.config.lane", lambda *a, **k: self.lane()):
            rc = CLI.main(["fanout", self.job_file(), "--yes", "--detach"] + list(flags),
                          roots=self.roots, parts=parts, stdout=out, stderr=err, child=child)
        return rc, out.getvalue(), err.getvalue()

    def test_a_child_that_ends_first_answers_one_detach_ended(self):
        for code, rc_want in ((0, 2), (3, 3)):
            child = ["/bin/sh", "-c", "cat >/dev/null; echo the child said no; exit %d" % code]
            rc, out, err = self.main("--json", child=child)
            lines = out.splitlines()
            self.assertEqual((rc, len(lines)), (rc_want, 1), (out, err))
            got = json.loads(lines[0])
            self.assertEqual((got["schema"], got["code"]), (CLI.ERROR_SCHEMA, "detach.ended"))
            self.assertEqual((got["fields"]["id"], got["fields"]["exit"]), ("p1", code))
            self.assertIn("the child said no", got["text"])
            self.assertIn("fan-out p1: starting", err)
            self.assertFalse(os.path.isdir(RUNS.folder(self.roots, "p1")))

    def test_a_child_that_reserves_then_ends_answers_one_detach_lost(self):
        line = '{"fanout": "p1", "kind": "reserve", "pid": %s}'
        child = ["/bin/sh", "-c", "cat >/dev/null; printf '%s\\n' \"$(printf '" + line
                 + "' $$)\" >> \"$1\"; echo the child reserved", "child",
                 os.path.join(self.roots.state, "usage.jsonl")]
        rc, out, err = self.main("--json", child=child)
        lines = out.splitlines()
        self.assertEqual((rc, len(lines)), (1, 1), (out, err))
        got = json.loads(lines[0])
        self.assertEqual((got["schema"], got["code"], sorted(got["fields"])),
                         (CLI.ERROR_SCHEMA, "detach.lost", ["budget_usd", "id"]), got)
        self.assertIn("the child reserved", err)
        self.assertTrue(os.path.isdir(RUNS.folder(self.roots, "p1")))

    def test_without_json_a_child_that_ends_first_prints_nothing(self):
        rc, out, _err = self.main(child=["/bin/sh", "-c", "cat >/dev/null; exit 0"])
        self.assertEqual((rc, out), (2, ""))

    def started(self, *flags):
        start = os.path.join(RUNS.folder(self.roots, "p1"), "start.json")
        rc, out, err = self.main(*flags, child=[sys.executable, "-I", "-c", CHILD, start])
        self.assertEqual(rc, 0, err)
        with open(start) as fh:
            pid = json.load(fh)["pid"]
        shutil.rmtree(RUNS.folder(self.roots, "p1"))
        return out.replace(str(pid), "PID").replace(start, "START"), err.replace(str(pid), "PID")

    def test_the_normal_detach_prints_what_it_printed_at_the_pin(self):
        """Byte for byte as at the pin (main 80fae33 with tw-wave8), the pid and path replaced."""
        out, err = self.started("--json")
        self.assertEqual(out, '{"schema": "agentik.fanout/1", "id": "p1", "pid": PID, '
                              '"session": "s-made-up", "tag": null, "budget_usd": 3.0, '
                              '"start_path": "START", "warn": [{"code": "soft.fanout", '
                              '"budget_usd": 3.0, "max_fanout_usd": 2.0, "hard_usd": 3.0}]}\n')
        self.assertTrue(err.endswith("fan-out p1: starting\nfan-out p1: detached, pid PID, $3.00 "
                                     "reserved; wait: agentik agents fanout wait p1\n"), err)
        out, _err = self.started()
        self.assertEqual(out, "p1\n")


# -- n247: a file cut in place and grown past the offset -----------------------------------------
class WatchRegrownTest(tw8.Base):
    def watched(self, first, then):
        self.start()
        path = os.path.join(RUNS.folder(self.roots, "c1"), PROG.NAME)
        ev = PROG.Events(path)
        for _ in range(first):
            ev.add("plan", plan={"pad": "x" * 40})
        ev.close()
        calls = []

        def sleep(_s):
            calls.append(1)
            if len(calls) == 1:     # the same inode, cut by the writer's own O_TRUNC, then grown
                again = PROG.Events(path)
                for _ in range(then):
                    again.add("done", ok=1)
                again.close()
            else:
                RUNS.write(self.roots, "c1", "fanout.json", {"id": "c1", "rc": 0, "shards": []})
        got = list(RUNS.watch(self.roots, "c1", session="sess-1",
                              alive=lambda pid, started: True, sleep=sleep))
        return [(o["n"], o["event"]) for kind, o in got if kind == "event"]

    def test_a_file_cut_in_place_and_grown_past_the_offset_gives_every_new_event(self):
        self.assertEqual(self.watched(3, 6), [(n, "plan") for n in (1, 2, 3)]
                         + [(n, "done") for n in range(1, 7)])

    def test_a_file_that_only_grew_gives_each_event_once(self):
        self.start()
        path = os.path.join(RUNS.folder(self.roots, "c1"), PROG.NAME)
        ev = PROG.Events(path)
        ev.add("plan", plan={})
        calls = []

        def sleep(_s):
            calls.append(1)
            if len(calls) < 3:
                ev.add("done", ok=len(calls))
            else:
                ev.close()
                RUNS.write(self.roots, "c1", "fanout.json", {"id": "c1", "rc": 0, "shards": []})
        got = list(RUNS.watch(self.roots, "c1", session="sess-1",
                              alive=lambda pid, started: True, sleep=sleep))
        self.assertEqual([(o["n"], o["event"]) for kind, o in got if kind == "event"],
                         [(1, "plan"), (2, "done"), (3, "done")])


# -- n294: which start pass the run keeps --------------------------------------------------------
class KeptStartTest(al28.Bin, al28.al21b.Checks):
    """tw28 review 1 notes 1, 2."""

    def setUp(self):
        super().setUp()
        self.make_bin()
        self.started = []
        patch = mock.patch.object(F, "check_on_file", return_value=[])
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(lambda: getattr(F, "_STARTED", {}).clear())

    def start(self, argv, **k):
        self.started.append(list(argv))
        return C.start(argv, wrap=al28.open_wrap, **k)

    def test_a_run_with_no_plan_before_it_keeps_nothing(self):
        job = self.cjob({"commands": [[al28.SH, "-c", "exit 0"]]})
        self.fan(job, check_start=self.start)
        self.assertEqual(F._STARTED, {})
        self.fan(self.cjob({"commands": [[al28.SH, "-c", "exit 0"]]}, id="c2"),
                 check_start=self.start)
        self.assertEqual(len(self.started), 2, "the second run starts its command again")

    def test_a_start_that_returned_none_is_not_kept(self):
        job = self.cjob({"commands": [[al28.SH, "-c", "exit 0"]]})

        def refused(argv, **k):
            self.started.append(list(argv))
            return None
        F.plan(job, lane=self.lane(), roots=self.roots, check_dirs=lambda d, home: list(d),
               start=refused)
        self.assertEqual((len(self.started), F._STARTED), (1, {}))
        self.fan(job, check_start=refused)
        self.assertEqual(len(self.started), 2, "the run tries the start again")


if __name__ == "__main__":
    unittest.main()
