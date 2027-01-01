#!/usr/bin/env python3
"""Packet tw8-live-status: NICE n188, n189, n201, n203, n206, n209, n217, n223, n224, the live
record, `fanout watch`, `fanout status` and the helper's records (al24, al26). Every test spends
nothing: the helpers are stand-ins, the homes are temp folders."""
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al1_run as al1  # noqa: E402
import test_al21b_check_step as al21b  # noqa: E402
import test_al24_progress_events as al24  # noqa: E402
from apilane import cli as CLI  # noqa: E402
from apilane import fanout as F  # noqa: E402
from apilane import job as J  # noqa: E402
from apilane import messages  # noqa: E402
from apilane import progress as PROG  # noqa: E402
from apilane import run as RUN  # noqa: E402
from apilane import runs as RUNS  # noqa: E402
from _timing import scaled  # noqa: E402

READER = {"schema": J.SCHEMA, "id": "c1", "budget_usd": 1.0,
          "shards": [{"label": "look", "type": "explore", "prompt": "look around"}]}


class Base(al24.Job):
    def main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        parts = al1.pytypes.SimpleNamespace(alive=lambda pid, started: True)
        with mock.patch.object(CLI, "agents_cli", None), \
                mock.patch.object(CLI, "session_id", lambda env=None: "sess-1"):
            rc = CLI.main(["fanout"] + list(argv), roots=self.roots, parts=parts, stdout=out,
                          stderr=err)
        return rc, out.getvalue(), err.getvalue()

    def start(self):
        RUNS.write(self.roots, "c1", "start.json", {"id": "c1", "pid": os.getpid(),
                                                    "pid_started": "s", "session": "sess-1"})

    def captured(self, **go):
        """Each live record the lane wrote, and the job's result."""
        caps, orig = [], F._Run.write_live

        def wl(run_self, ended=None):
            orig(run_self, ended)
            caps.append(self.live())
        with mock.patch.object(F._Run, "write_live", wl):
            res = go.pop("call")(**go)
        return caps, res

    def run_json(self, run="c1-01"):
        return RUNS.read_own(os.path.join(self.roots.state, "runs", run, "run.json"))


class WatchReplacedTest(Base):
    def test_n188_a_watch_prints_the_event_of_an_events_file_made_again(self):
        self.start()
        path = os.path.join(RUNS.folder(self.roots, "c1"), PROG.NAME)
        ev = PROG.Events(path)
        for _ in range(3):
            ev.add("plan", plan={"pad": "x" * 40})
        ev.close()
        calls = []

        def sleep(_s):
            calls.append(1)
            if len(calls) == 1:
                os.unlink(path)
                again = PROG.Events(path)
                again.add("done", ok=1)
                again.close()
            else:
                RUNS.write(self.roots, "c1", "fanout.json", {"id": "c1", "rc": 0, "shards": []})
        got = list(RUNS.watch(self.roots, "c1", session="sess-1",
                              alive=lambda pid, started: True, sleep=sleep))
        events = [o["event"] for kind, o in got if kind == "event"]
        self.assertEqual(events, ["plan", "plan", "plan", "done"], got)


    def test_review_1_f1_a_file_made_again_as_the_watch_reads_gives_each_event_once(self):
        self.start()
        path = os.path.join(RUNS.folder(self.roots, "c1"), PROG.NAME)
        ev = PROG.Events(path)
        for _ in range(3):
            ev.add("plan", plan={})
        ev.close()
        seam = "follow" if hasattr(PROG, "follow") else "read"
        orig, calls = getattr(PROG, seam), []

        def replaced(*a, **k):
            calls.append(1)
            if len(calls) == 2:     # the file made again just before this read opens it
                os.unlink(path)
                again = PROG.Events(path)
                for _ in range(6):
                    again.add("done", ok=1)
                again.close()
            return orig(*a, **k)
        sleeps = []

        def sleep(_s):
            sleeps.append(1)
            if len(sleeps) == 2:
                RUNS.write(self.roots, "c1", "fanout.json", {"id": "c1", "rc": 0, "shards": []})
        with mock.patch.object(PROG, seam, replaced):
            got = list(RUNS.watch(self.roots, "c1", session="sess-1",
                                  alive=lambda pid, started: True, sleep=sleep))
        events = [(o["n"], o["event"]) for kind, o in got if kind == "event"]
        self.assertEqual(events, [(1, "plan"), (2, "plan"), (3, "plan")]
                         + [(n, "done") for n in range(1, 7)], events)


class CommitPhaseTest(Base):
    def test_n189_a_writer_with_no_check_shows_commit_with_its_head(self):
        caps, _res = self.captured(call=self.fan, job=self.cjob(None, shards=1),
                                   writes=lambda tree, n, turn: al21b.put(tree, "f.txt"))
        seen = [s for c in caps for s in c["shards"] if s["phase"] == "commit"]
        self.assertTrue(seen, [[s["phase"] for s in c["shards"]] for c in caps])
        self.assertTrue(seen[0]["head"], seen[0])
        self.assertEqual(caps[-1]["shards"][0]["phase"], "done")


class HardLinkTest(Base):
    def test_n201_a_hard_link_in_the_run_folder_is_not_read(self):
        run_dir = os.path.join(self.roots.state, "runs", "c1-01")
        os.makedirs(run_dir)
        outside = os.path.join(self.root, "outside.json")
        with open(outside, "w") as fh:
            json.dump({"result": "OUTSIDE", "turns": 99}, fh)
        os.link(outside, os.path.join(run_dir, "run.json"))
        os.link(outside, os.path.join(run_dir, "events-5.jsonl"))
        self.assertIsNone(RUNS.read_own(os.path.join(run_dir, "run.json")))
        h = RUNS.helper(self.roots, {"run": "c1-01"})
        self.assertIsNone(h["events_path"])
        self.assertIsNone(h["turns"])


class CheckSecTest(Base):
    def test_n203_check_sec_moves_while_a_command_runs(self):
        seen, halt = [], threading.Event()

        def poll():
            while not halt.is_set():
                try:
                    v = self.live()["shards"][0]
                except (OSError, ValueError, KeyError, IndexError):
                    v = {}
                if v.get("phase") == "check" and v.get("check_sec") is not None:
                    seen.append(v["check_sec"])
                time.sleep(0.02)
        th = threading.Thread(target=poll, daemon=True)
        th.start()
        try:
            self.fan(self.cjob({"commands": [al21b.sh("sleep 2.6; test -f ok.txt")]}),
                     writes=lambda tree, n, turn: al21b.put(tree, "ok.txt"))
        finally:
            halt.set()
            th.join(scaled(5))
        self.assertTrue(seen)
        self.assertGreaterEqual(max(seen), 1.0, seen)


class StatusTest(Base):
    def test_named_status_reads_one_record(self):
        self.start()
        for args in (("status", "c1"), ("status", "c1", "--json")):
            with self.subTest(args=args), mock.patch.object(RUNS, "read", wraps=RUNS.read) as read:
                rc, out, err = self.main(*args)
                self.assertEqual(rc, 0, err)
                self.assertTrue(out)
                read.assert_called_once_with(self.roots, "c1")

    def test_recycled_pid_is_lost_even_when_its_number_is_live(self):
        from apilane import proc
        self.start()
        folder = os.path.join(self.roots.state, "live", "sess-1")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "c1.json"), "w") as fh:
            json.dump({"shards": [{"run": "c1-01", "type": "explore"}]}, fh)
        with mock.patch.object(proc, "started", return_value="another start"):
            self.assertEqual(RUNS.helpers_of(self.roots, "c1")[0]["state"], "lost")

    def test_n206_the_plain_status_of_an_ended_job_prints_its_overlap_and_trial(self):
        res = self.go(shards=2)
        end = dict(CLI.result_obj(res, "sess-1"), session="sess-1")
        lines = messages.overlap_lines(end) + messages.trial_lines(end)
        self.assertTrue(lines, end.get("trial"))
        self.start()
        RUNS.write(self.roots, "c1", "fanout.json", end)
        rc, out, err = self.main("status", "c1")
        self.assertEqual(rc, 0, err)
        for line in lines:
            self.assertIn(line, out)

    def test_n206_status_with_no_id_prints_the_running_job_in_its_trial(self):
        self.start()
        os.makedirs(os.path.join(self.roots.state, "live", "sess-1"), exist_ok=True)
        with open(os.path.join(self.roots.state, "live", "sess-1", "c1.json"), "w") as fh:
            json.dump({"fanout": "c1", "budget_usd": 1.0, "spent_usd": 0.1, "queued": 0,
                       "running": [], "shards": [], "phase": "trial", "check": "make test",
                       "check_sec": 1.0}, fh)
        rc, out, err = self.main("status")
        self.assertEqual(rc, 0, err)
        self.assertTrue(out.startswith("c1 running"), out)


class CheckpointDoneTest(Base):
    def test_n209_a_verified_writers_checkpoint_reads_done(self):
        w, _v, _r = self.one({"commands": [al21b.sh("test -f ok.txt")]},
                             lambda tree, n, turn: al21b.put(tree, "ok.txt"))
        self.assertEqual(w["verify"]["proof"], "verified")
        self.assertEqual(self.run_json()["checkpoint"]["phase"], "done")

    def test_n209_the_checkpoint_is_written_through_a_name_of_its_own(self):
        def writes(tree, n, turn):
            al21b.put(tree, "ok.txt")
            os.mkdir(os.path.join(self.roots.state, "runs", "c1-01",
                                  "run.json.tmp.%d" % os.getpid()))
        self.one({"commands": [al21b.sh("test -f ok.txt")]}, writes)
        self.assertEqual(self.run_json()["checkpoint"]["phase"], "done")


class LiveFaultTest(unittest.TestCase):
    def test_n217_a_live_records_fault_on_a_shards_thread_raises_nothing(self):
        root = tempfile.mkdtemp(prefix="tw8-")
        block = os.path.join(root, "block")
        with open(block, "w") as fh:
            fh.write("x")
        state = F._Run.__new__(F._Run)
        state.closed, state.last_write = False, 0.0
        state.job = al1.pytypes.SimpleNamespace(id="c1")
        state.live = os.path.join(block, "sess-1", "c1.json")
        state._record = lambda ended=None: {}
        got = []

        def work():
            try:
                state.write_live()
                got.append("ok")
            except OSError as e:
                got.append(e)
        t = threading.Thread(target=work)
        t.start()
        t.join(scaled(5))
        self.assertEqual(got, ["ok"])
        with self.assertRaises(OSError):    # the lane's own thread keeps today's raise
            state.write_live()


class RewriteLinkTest(unittest.TestCase):
    def test_review_1_note_1_a_link_at_the_temp_name_is_not_written_through(self):
        root = tempfile.mkdtemp(prefix="tw8-")
        run_dir = os.path.join(root, "runs", "c1-01")
        os.makedirs(run_dir)
        path = os.path.join(run_dir, "run.json")
        RUN.write_json(path, {"id": "c1-01"})
        outside = os.path.join(root, "outside.json")
        with open(outside, "w") as fh:
            fh.write("OUTSIDE")
        os.link(outside, "%s.lane.%d.%d" % (path, os.getpid(), threading.get_ident()))
        state = F._Run.__new__(F._Run)
        state.roots = al1.pytypes.SimpleNamespace(state=root)
        state._rewrite_run("c1-01", lambda rec: rec.update(turns_sum=5))
        with open(outside) as fh:
            self.assertEqual(fh.read(), "OUTSIDE")
        self.assertEqual(os.stat(path).st_nlink, 1)
        self.assertEqual(RUNS.read_own(path), {"id": "c1-01", "turns_sum": 5})


class RunningHelperTest(Base):
    def test_default_liveness_requires_the_same_start_time(self):
        from apilane import proc

        self.start()
        view = {"run": "c1-01", "label": "one", "phase": "work", "type": "explore"}
        with mock.patch.object(RUNS, "_live", return_value={"shards": [view]}), \
                mock.patch.object(proc, "started", return_value="later"):
            self.assertEqual(RUNS.helpers_of(self.roots, "c1")[0]["state"], "lost")

            def same(pid, started):
                return pid == os.getpid() and started == "s"

            self.assertEqual(RUNS.helpers_of(self.roots, "c1", alive=same)[0]["state"], "running")


    def test_n223_a_helper_done_in_a_running_job_reads_its_verify_and_commit(self):
        caps, res = self.captured(call=self.go, shards=2,
                                  commands=[al21b.sh("test -f ok.txt")])
        ended = {h["label"]: h for h in RUNS.helpers(self.roots, CLI.result_obj(res, "sess-1"))}
        one = [c for c in caps
               if sorted(v["phase"] == "done" for v in c["shards"]) == [False, True]]
        self.assertTrue(one)
        live = one[0]
        os.makedirs(os.path.join(self.roots.state, "live", "sess-1"), exist_ok=True)
        with open(os.path.join(self.roots.state, "live", "sess-1", "c1.json"), "w") as fh:
            json.dump(live, fh)
        self.start()
        hs = RUNS.helpers_of(self.roots, "c1", alive=lambda pid, started: True)
        done = [h for h in hs if h["phase"] == "done"]
        self.assertEqual(len(done), 1)
        self.assertEqual(done[0]["verify"], ended[done[0]["label"]]["verify"])
        self.assertEqual(done[0]["commit"], ended[done[0]["label"]]["commit"])
        self.assertIsNone([h for h in hs if h["phase"] != "done"][0]["verify"])


class TurnsSumTest(Base):
    def reader(self, before):
        def run_shard(shard, **k):
            run = "%s-%02d" % (k["fanout"], k["number"])
            run_dir = os.path.join(self.roots.state, "runs", run)
            os.makedirs(run_dir, exist_ok=True)
            RUN.write_json(os.path.join(run_dir, "run.json"),
                            {"id": run, "type": shard.type, "turns": 2})
            before(os.path.join(run_dir, "run.json"))
            k["note"](turns=2, last="Read a.py")
            return al1.pytypes.SimpleNamespace(state="ok", cost_usd=0.01, estimated=False,
                                               result_path=None, reason=None, model="m")
        return self.fan(J.from_obj(READER), run_shard=run_shard)

    def test_n224_a_readers_record_is_not_rewritten_at_its_end(self):
        seen = {}
        self.reader(lambda p: seen.update(ino=os.stat(p).st_ino))
        path = os.path.join(self.roots.state, "runs", "c1-01", "run.json")
        self.assertEqual(os.stat(path).st_ino, seen["ino"])

    def test_n224_a_link_at_run_json_is_not_followed(self):
        outside = os.path.join(self.root, "outside.json")
        with open(outside, "w") as fh:
            json.dump({"id": "OUTSIDE", "turns": 1}, fh)

        def link(p):
            os.unlink(p)
            os.symlink(outside, p)
        self.reader(link)
        path = os.path.join(self.roots.state, "runs", "c1-01", "run.json")
        self.assertTrue(os.path.islink(path))


if __name__ == "__main__":
    unittest.main()
