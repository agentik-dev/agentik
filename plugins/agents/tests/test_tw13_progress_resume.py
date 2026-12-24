#!/usr/bin/python3
"""Row tw13-progress-resume: the cases al24's, al25's and al26's reviews did not run (NICE n200,
n218, n225), each run here where it can run on this Mac.

n200: lines and the events' bound at their real sizes, non-UTF-8, NUL and CRLF lines, the check's
`log/` paths planted, a watch's SIGINT, `wait --json` of a stopped and a lost job. n218: `fanout
resume` of a stopped job, beside a `-r2` that reads lost, over the old job's files as links, FIFOs
and 100 MB of valid JSON, and after a kill in a resumed mend turn. n225: the skill's lines in
order, `--detach --yes`, `watch`, `diff`, `status --json` of three helpers and of a stopped, a
killed and a resumed job, a record in main's shape, and `probes` of a failed pass.

Run as `python3 tests/test_tw13_progress_resume.py [Class]`. No test starts the real claude: each
turn is the suites' fake CLI or a stand-in, each key made up, each home a temp folder; the one
child process a detached start makes is this file, run with `--child`. Stdlib, 3.9.
"""
import io
import json
import os
import select
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from _timing import scaled  # noqa: E402
import test_al1_run as al1  # noqa: E402
import test_al21_check_runner as al21  # noqa: E402  (the check runner's world)
import test_al21b_check_step as al21b  # noqa: E402  (the writers' world)
import test_al24_progress_events as al24  # noqa: E402  (the stream's world)
import test_al25_checkpoint_resume as al25  # noqa: E402  (the resume's world)
from apilane import cli as CLI  # noqa: E402
from apilane import fanout as F  # noqa: E402
from apilane import job as J  # noqa: E402
from apilane import probe as P  # noqa: E402
from apilane import progress as PROG  # noqa: E402
from apilane import run as RUN  # noqa: E402
from apilane import runs as RUNS  # noqa: E402
from apilane import wall as WALL  # noqa: E402

put, sh, KEY = al21b.put, al21b.sh, al21b.al9b.KEY
SKILL = os.path.join(os.path.dirname(HERE), "plugin", "skills", "api-lane", "SKILL.md")
MIB = 1024 * 1024


def until(cond, sec=20.0, step=0.05):
    """Wait on `cond()` up to `sec`; its last value."""
    end = time.monotonic() + sec
    got = cond()
    while not got and time.monotonic() < end:
        time.sleep(step)
        got = cond()
    return got


# -- the stand-in lane a job runs on, in this process or in the detached child -------------------

def stand_parts(roots, alive=None, stop_in=None):
    """The CLI's parts with every turn a stand-in: helper `s2` of a first job writes what the
    check refuses, every other turn writes `ok.txt`; `stop_in` names a helper whose turn sends the
    lane SIGTERM and waits for the stop, as `fanout stop` does to a running job."""
    p = CLI.Parts()
    p.alive = alive or (lambda pid, started: False)
    p.wall_backend = lambda: "test"
    p.find_claude = lambda: "/bin/false"
    p.started = lambda pid: "s"
    p.probe_ensure = lambda **k: {"ok": True, "restricted": None}

    def run_shard(shard, **k):
        n, turn, fid = k["number"], k.get("turn") or 1, k["fanout"]
        run = "%s-%02d" % (fid, n)
        run_dir = os.path.join(roots.state, "runs", run)
        os.makedirs(run_dir, exist_ok=True)
        RUN._write_json(os.path.join(run_dir, "run.json"), dict(
            {"id": run, "type": shard.type, "state": "running"},
            **{x: y for x, y in (k.get("keep") or {}).items() if x in RUN.KEEP}))
        if k.get("note"):
            k["note"](turns=1, last="Read a.py")
        if shard.label == stop_in:
            os.kill(os.getpid(), signal.SIGTERM)
            stop = k.get("stop")
            until(lambda: stop is None or stop.is_set(), 10)
            return al21b.al9b.ShardResult(shard.label, shard.type, "failed", 0.01, False, None,
                                          None, "m")
        first = "-r" not in fid
        put(k["write"]["worktree"], "b.txt" if first and shard.label == "s2" else "ok.txt")
        return al21b.al9b.ShardResult(shard.label, shard.type, "ok", 0.01, False, None, None, "m")

    def run(job, **k):
        k.update(run_shard=run_shard, wrap=lambda a, **kk: list(a), key=lambda: KEY,
                 ensure_probe=lambda c: {"ok": True, "restricted": None},
                 started=lambda pid: "s",
                 check_dirs=lambda d, home: [os.path.realpath(x) for x in d],
                 check_probe=lambda r, wrap: [])
        return F.run(job, **k)
    p.run = run
    return p


def cli(argv, roots, lane, parts, stdin=None, child=None):
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.object(CLI, "agents_cli", None), \
            mock.patch("apilane.config.lane", lambda *a, **k: lane), \
            mock.patch.object(CLI, "session_id", lambda env=None: "sess-1"):
        rc = CLI.main(list(argv), roots=roots, parts=parts, stdout=out, stderr=err,
                      stdin=stdin if stdin is not None else io.StringIO(),
                      **({"child": child} if child else {}))
    return rc, out.getvalue(), err.getvalue()


def marked_sleep(spec_path):
    """A verb's `sleep` that writes the file `watch-waits` beside the spec first, so that
    `WatchSigintTest.interrupted` knows the child has reached its wait."""
    waits = os.path.join(os.path.dirname(spec_path), "watch-waits")

    def wait(sec):
        open(waits, "w").close()
        time.sleep(sec)
    return wait


def child_main(spec_path, argv):
    """`--child SPEC ARGS`: the CLI on the spec's roots and lane, the stand-in parts."""
    import types
    with open(spec_path) as fh:
        spec = json.load(fh)
    roots = types.SimpleNamespace(**spec["roots"])
    lane = types.SimpleNamespace(**dict(spec["lane"], write_repos=tuple(spec["lane"]["write_repos"])))
    parts = stand_parts(roots, alive=(lambda pid, started: True) if spec.get("alive") else None)
    with mock.patch.object(CLI, "agents_cli", None), \
            mock.patch("apilane.config.lane", lambda *a, **k: lane), \
            mock.patch.dict(RUNS.watch.__kwdefaults__, sleep=marked_sleep(spec_path)), \
            mock.patch.object(CLI, "session_id", lambda env=None: "sess-1"):
        return CLI.main(list(argv), roots=roots, parts=parts)


def pid_alive(pid, _started=None):
    try:
        os.kill(pid, 0)
    except (OSError, TypeError):
        return False
    try:
        done, _st = os.waitpid(pid, os.WNOHANG)     # a child of ours that ended is reaped here
        return done == 0
    except ChildProcessError:
        return True


class Fg(al21b.Checks):
    """al21b's writers' world, each job run through the CLI's own verbs on the stand-in lane."""

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.dirname(self.roots.store), exist_ok=True)
        with open(self.roots.store, "w") as fh:
            fh.write("stand-in\n")

    def jobfile(self, shards=2, jobs=4, rounds=1, fid="c1"):
        o = al21b.obj({"commands": [sh("test -f ok.txt")], "rounds": rounds},
                      shards=shards, repo=self.repo, jobs=jobs, id=fid)
        path = os.path.join(self.root, "job.json")
        with open(path, "w") as fh:
            json.dump(o, fh)
        return path

    def main(self, *argv, alive=False, stop_in=None, child=None):
        parts = stand_parts(self.roots, alive=alive if callable(alive) else
                            (lambda pid, started: alive), stop_in=stop_in)
        return cli(["fanout"] + list(argv), self.roots, self.lane(), parts, child=child)

    def one(self, *argv, **kw):
        rc, out, err = self.main(*argv, **kw)
        lines = out.splitlines()
        self.assertEqual(len(lines), 1, (argv, out, err))
        return rc, json.loads(lines[0]), err

    def lose(self, fid="c1", run="c1-02"):
        """The records a SIGKILL of the lane in helper `run`'s turn leaves: no fanout.json, no
        `shard.end` of it nor any later event, its run.json `running`."""
        os.unlink(os.path.join(RUNS.folder(self.roots, fid), "fanout.json"))
        path = os.path.join(RUNS.folder(self.roots, fid), PROG.NAME)
        with open(path) as fh:
            evs = [json.loads(x) for x in fh if x.strip()]
        cut = next(i for i, e in enumerate(evs) if e.get("run") == run and
                   e["event"] in ("shard.end", "write.end", "check.start"))
        with open(path, "w") as fh:
            fh.write("".join(json.dumps(e) + "\n" for e in evs[:cut]))
        rp = os.path.join(self.roots.state, "runs", run, "run.json")
        rec = RUNS._read_own(rp)
        rec.update(state="running", grant_usd=1.0)
        rec.pop("cost_usd", None)
        RUN._write_json(rp, rec)

    def ended_keys(self, fid="c1"):
        rc, row, err = self.one("status", fid, "--json")
        return set(row["runs"][0]["helpers"][0])


# == n200: the progress events (al24) ==============================================================

class BoundTest(al24.Stream):
    """The stream's bound at its real sizes: PIECE (8 MiB) and STREAM_CAP (64 MiB)."""

    def test_a_9_mib_tool_line_is_one_turn_written_whole(self):
        line = json.dumps({"type": "assistant", "message": {"id": "m1", "content": [
            {"type": "tool_use", "id": "t1", "name": "Read",
             "input": {"file_path": "a.py", "pad": "x" * (9 * MIB)}}]}})
        self.assertGreater(len(line), RUN.PIECE)
        r = self.turn([line, al24.result()])
        self.assertEqual(r.state, "ok")
        # the fake's `init` line, then the two
        self.assertEqual(self.run_rec()["stream"], {"lines": 3, "bad": 0, "dropped": 0,
                                                    "turns": 1})
        self.assertEqual(self.job_events()[1:], [line.encode(), al24.result().encode()])

    def test_past_64_mib_each_line_is_counted_and_dropped_the_result_still_read(self):
        r = self.turn(["repeat 70 " + "x" * (MIB - 1), al24.result()])
        self.assertEqual(r.state, "ok", r.reason)
        st = self.run_rec()["stream"]
        size = os.path.getsize(os.path.join(self.run_dir, "events-1.jsonl"))
        self.assertLessEqual(size, RUN.STREAM_CAP)
        init = len(self.job_events()[0]) + 1
        # note 7: the result line, which fits under the bound past the dropped ones, is written
        res = len(al24.result()) + 1
        self.assertEqual(size, init + (70 - st["dropped"]) * MIB + res)
        with open(os.path.join(self.run_dir, "events-1.jsonl"), "rb") as fh:
            fh.seek(size - res)
            self.assertEqual(fh.read(), al24.result().encode() + b"\n")
        self.assertEqual((st["lines"], st["bad"], st["dropped"]), (72, 70, 7))
        self.assertTrue(os.path.exists(r.result_path))

    def test_a_100_mb_line_is_dropped_whole_and_a_later_line_is_written(self):
        r = self.turn(["x" * (100 * 1000 * 1000), al24.result()])
        self.assertEqual(r.state, "ok", r.reason)
        st = self.run_rec()["stream"]
        self.assertEqual((st["lines"], st["bad"], st["dropped"]), (3, 1, 1))
        self.assertEqual(self.job_events()[1:], [al24.result().encode()])

    def assert_leak(self, off, cut=None):
        r = self.turn(["x" * off + al1.KEY + "x" * 70000, "sleep 120", al24.result()])
        self.assertEqual(r.state, "leak", (off, cut))
        self.assertLess(self.took, scaled(15), (off, cut))
        for name in os.listdir(self.run_dir):
            p = os.path.join(self.run_dir, name)
            if os.path.isfile(p):
                with open(p, "rb") as fh:
                    self.assertNotIn(al1.KEY.encode(), fh.read(), (off, cut, name))

    def test_the_key_across_an_8_mib_piece_ends_the_turn_leak(self):
        """The cut falls on the pipe's reads; the key is placed across 8 MiB at four offsets."""
        for off in (RUN.PIECE - len(al1.KEY) // 2, RUN.PIECE + 1, RUN.PIECE + 40000,
                    RUN.PIECE + 65530):
            self.assert_leak(off)

    def test_the_key_cut_at_each_place_by_a_fed_reader_ends_the_turn_leak(self):
        """n266: the reader fed directly, so the piece's cut falls inside the key at a place the
        test names, whatever the pipe's read size: its first byte, its middle, its last."""
        off = RUN.PIECE + 100
        for cut in (off + 1, off + len(al1.KEY) // 2, off + len(al1.KEY) - 1):
            def pump(fd, q, done, cut=cut):
                held = b""
                for chunk in iter(lambda: os.read(fd, 65536), b""):
                    held += chunk
                    while b"\n" in held:
                        line, held = held.split(b"\n", 1)
                        items = [(line[:cut], False), (line[cut:] + b"\n", True)] \
                            if len(line) > cut else [(line + b"\n", True)]
                        for item in items:
                            while not done.is_set():
                                try:
                                    q.put([item], timeout=0.1)
                                    break
                                except RUN.queue.Full:
                                    pass
                q.put(None)
            with self.subTest(cut=cut), mock.patch.object(RUN, "_pump", pump):
                self.assert_leak(off, cut)


class BytesTest(unittest.TestCase):
    """Non-UTF-8, NUL and CRLF lines through the lane's own read loop, from a child that writes
    them byte for byte (the suites' fake CLI writes text)."""

    def setUp(self):
        import tempfile
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="tw13-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def turn(self, data):
        src = os.path.join(self.tmp, "out.bin")
        with open(src, "wb") as fh:
            fh.write(data)
        child = subprocess.Popen(
            [sys.executable, "-c", "import sys; sys.stdin.buffer.read(); "
             "sys.stdout.buffer.write(open(sys.argv[1], 'rb').read())", src],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, start_new_session=True)
        path = os.path.join(self.tmp, "events.jsonl")
        if os.path.exists(path):
            os.unlink(path)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        box = RUN._read_turn(child, b"", None, 30, fd)
        with open(path, "rb") as fh:
            return box, fh.read()

    def test_each_odd_line_is_kept_counted_and_never_ends_the_turn(self):
        tool = al24.tool("Read", "a.py", "m1").encode()
        nul = al24.tool("Read", "b\x00c.py", "m2").encode().replace(b"\\u0000", b"\x00")
        res = al24.result().encode()
        data = b"".join([b"\xff\xfe not utf-8\n", b"\x00\n", tool + b"\r\n",
                         tool.replace(b"a.py", b"\xe9.py").replace(b"m1", b"m3") + b"\n",
                         nul + b"\n", b"\r\n", res + b"\r\n"])
        box, kept = self.turn(data)
        self.assertEqual(kept, data, "the events file holds the bytes as they came")
        self.assertEqual((box["lines"], box["bad"], box["dropped"]), (7, 3, 0))
        self.assertEqual((box["turns"], box["last"]), (2, "Read b\\x00c.py"))
        self.assertEqual(box["envelope"], json.loads(al24.result()))
        self.assertEqual(box["result"], al24.result() + "\n")
        self.assertFalse(box["leak"] or box["timed_out"])


class CheckLogTest(al21.Case):
    """The check's `log/` folder and the log a `check.end` event names, planted before a check."""

    def outside_file(self):
        path = os.path.join(self.outside, "keep.txt")
        with open(path, "w") as fh:
            fh.write("OUTSIDE\n")
        return path

    def test_a_link_or_fifo_at_the_log_folder_is_refused_and_nothing_runs(self):
        log = os.path.join(self.run_dir, "log")
        for plant in (lambda: os.symlink(self.outside, log), lambda: os.mkfifo(log)):
            plant()
            fields = self.refused("check.folder", [sh("echo hi > made.txt")])
            self.assertEqual(fields["path"], log)
            self.assertEqual(os.listdir(self.outside), [])
            self.assertFalse(os.path.exists(os.path.join(self.wt, "made.txt")))
            os.unlink(log)

    def test_a_link_fifo_or_folder_at_the_commands_log_is_replaced_never_followed(self):
        log = os.path.join(self.run_dir, "log")
        os.mkdir(log, 0o700)
        target = os.path.join(log, "round-1-1.log")
        outside = self.outside_file()
        for n, plant in enumerate((lambda: os.symlink(outside, target),
                                   lambda: os.mkfifo(target))):
            plant()
            got = al25.bounded(self, lambda: self.check_run([sh("echo said-%d" % n)]),
                               al25.poke(target), sec=20)
            self.assertIsInstance(got, list, got)
            self.assertEqual(got[0]["log"], target)
            st = os.lstat(target)
            self.assertTrue(stat.S_ISREG(st.st_mode))
            self.assertEqual(st.st_mode & 0o777, 0o600)
            with open(target) as fh:
                self.assertEqual(fh.read(), "said-%d\n" % n)
            with open(outside) as fh:
                self.assertEqual(fh.read(), "OUTSIDE\n")
            os.unlink(target)
            shutil.rmtree(os.path.join(self.run_dir, "check"), True)


class WatchSigintTest(Fg):
    """`fanout watch` of a running job, a SIGINT to it as a terminal's ^C sends."""

    def interrupted(self, argv):
        """`argv` started in a session of its own, its stdout's first line read and its wait for
        the next reached, then SIGINT to its process group as a terminal's ^C sends
        it: (returncode, stdout after, stderr).
        SIGINT starts at its default, as from a terminal: a suite run as a shell's background
        job (make test's halves and floor) starts every child with it ignored, and a program
        keeps an inherited ignore, as `nohup` relies on."""
        waits = os.path.join(self.root, "watch-waits")
        if os.path.exists(waits):
            os.unlink(waits)
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, start_new_session=True,
                                preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
        ready = until(lambda: select.select([proc.stdout], [], [], 0)[0], scaled(20))
        self.assertTrue(ready, "the watch printed nothing")
        proc.stdout.readline()
        # the watch is past its first line, in its wait for the next
        self.assertTrue(until(lambda: os.path.exists(waits), scaled(20)), "the watch never waited")
        os.killpg(proc.pid, signal.SIGINT)
        try:
            out, err = proc.communicate(timeout=scaled(20))
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
            self.fail("the watch lived on past a SIGINT")
        return proc.returncode, out, err.decode(errors="replace")

    def test_a_sigint_ends_the_watch_by_the_signal_with_no_traceback(self):
        rc, _o, err = self.main(self.jobfile(), "--yes")
        self.assertIn(rc, (0, 1), err)
        os.unlink(os.path.join(RUNS.folder(self.roots, "c1"), "fanout.json"))
        watch = child_prefix(self, alive=True) + ["fanout", "watch", "c1", "--json"]
        rc, _out, err = self.interrupted(watch)
        self.assertNotIn("Traceback", err)
        self.assertEqual(rc, -signal.SIGINT, err)     # killed by it, as main is
        # review 1 F1: a script that runs the watch stops at the ^C, as at main
        rc, out, err = self.interrupted(["/bin/sh", "-c", '"$@"; echo AFTER', "sh"] + watch)
        self.assertNotIn("Traceback", err)
        self.assertNotIn(b"AFTER", out)
        self.assertEqual(rc, -signal.SIGINT, err)

def spawn_child(test, argv, alive=False, **popen):
    """This file as the CLI's process on the test's roots and lane."""
    return subprocess.Popen(child_prefix(test, alive) + argv, stdin=subprocess.DEVNULL, **popen)


def child_prefix(test, alive=False):
    """The argv that runs this file as the CLI on the test's roots and lane (`--child`)."""
    spec = os.path.join(test.root, "spec.json")
    roots = test.roots._asdict() if hasattr(test.roots, "_asdict") else vars(test.roots)
    lane = dict(vars(test.lane()))
    lane["write_repos"] = list(lane["write_repos"])
    with open(spec, "w") as fh:
        json.dump({"roots": roots, "lane": lane, "alive": alive}, fh)
    return [sys.executable, os.path.realpath(__file__), "--child", spec]


class WaitJsonTest(Fg):
    """`wait --json` of a stopped job and of a lost one: one object each, every helper named."""

    def test_a_stopped_job_waits_ended_one_object_each_helper_named(self):
        rc, _o, err = self.main(self.jobfile(jobs=1), "--yes", stop_in="s1")
        self.assertEqual(rc, 1, err)
        rc, obj, err = self.one("wait", "c1", "--json")
        self.assertEqual(rc, 1, err)
        self.assertEqual([h["label"] for h in obj["helpers"]], ["s1", "s2"])
        self.assertEqual([h["state"] for h in obj["helpers"]], ["failed", "skipped"])
        self.assertEqual(obj["rc"], 1)

    def test_a_lost_job_waits_lost_one_object_each_helper_named(self):
        self.main(self.jobfile(), "--yes")
        self.lose()
        rc, obj, err = self.one("wait", "c1", "--json")
        self.assertEqual(rc, 1, err)
        self.assertEqual(obj["state"], "lost")
        self.assertEqual([h["label"] for h in obj["helpers"]], ["s1", "s2"])
        self.assertIn("c1", err)


# == n218: fanout resume (al25) ====================================================================

class StoppedResumeTest(Fg):
    def test_a_stopped_job_resumes_its_helpers_not_kept(self):
        rc, _o, err = self.main(self.jobfile(jobs=1), "--yes", stop_in="s1")
        self.assertEqual(rc, 1, err)
        rc, plan, err = self.one("resume", "c1", "--dry-run", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual((plan["plan"]["id"], plan["plan"]["resume"]["kept"]), ("c1-r2", []))
        self.assertEqual([s["label"] for s in plan["plan"]["shards"]], ["s1", "s2"])
        rc, end, err = self.one("resume", "c1", "--yes", "--json")
        self.assertEqual(rc, 0, err)
        self.assertEqual((end["id"], [s["state"] for s in end["shards"]]), ("c1-r2", ["ok", "ok"]))


class LostR2Test(al25.Resume):
    def test_a_lost_r2_is_no_live_resume_and_the_next_is_r3(self):
        self.first(ended=True)
        new, _i = self.plan()
        self.assertEqual(new["id"], "c1-r2")
        self.lost("c1-r2", job=new)
        self.assertEqual(self.plan()[0]["id"], "c1-r3")
        again, _i = self.plan("c1-r2")
        self.assertEqual(again["id"], "c1-r3")
        self.assertEqual(again["resume"]["from"], "c1-r2")


class LinkResumeTest(al25.Resume):
    """The old job's files as links to files outside that say otherwise: never followed."""

    def outside(self, name, obj):
        path = os.path.join(self.root, "outside-" + name)
        with open(path, "w") as fh:
            fh.write(obj if isinstance(obj, str) else json.dumps(obj))
        return path

    def swap(self, name, target):
        path = os.path.join(RUNS.folder(self.roots, "c1"), name)
        if os.path.lexists(path):
            os.unlink(path)
        os.symlink(target, path)

    def labels(self, new, info):
        return [s["label"] for s in new["shards"]], [k["label"] for k in info["kept"]]

    def test_fanout_json_and_events_as_links_keep_no_one_on_their_word(self):
        self.first()
        base = self.labels(*self.plan())
        self.assertEqual(base, (["s2"], ["s1"]))
        verified = {"id": "c1", "rc": 0, "shards": [
            {"label": s, "state": "ok", "write": {"state": "ok", "commit": "ok",
                                                  "verify": {"proof": "verified"}}}
            for s in ("s1", "s2")]}
        self.swap("fanout.json", self.outside("fanout.json", verified))
        self.assertEqual(self.labels(*self.plan()), base)
        evs = "".join(json.dumps({"n": i, "event": "shard.end", "run": "c1-0%d" % i,
                                  "record": verified["shards"][i - 1]}) + "\n" for i in (1, 2))
        self.swap("events.jsonl", self.outside("events.jsonl", evs))
        new, info = self.plan()
        self.assertIn("s2", self.labels(new, info)[0])
        self.assertNotIn("s2", self.labels(new, info)[1])

    def test_start_json_as_a_link_is_no_start_of_the_job(self):
        self.first(ended=True)
        self.swap("start.json", self.outside("start.json", {
            "schema": RUNS.START_SCHEMA, "id": "c1", "pid": os.getpid(), "pid_started": "x",
            "budget_usd": 999.0}))
        got = al25.bounded(self, lambda: self.plan(alive=lambda pid, started: True),
                           lambda: None, sec=5)
        # n268: the one outcome the code gives: a plan for c1-r2, the link's word not taken
        self.assertNotIsInstance(got, Exception, got)
        self.assertEqual(got[0]["id"], "c1-r2")
        self.assertNotEqual(got[0].get("budget_usd"), 999.0)

    def test_a_checks_log_as_a_link_or_fifo_is_read_never_followed(self):
        new, _i = al25.KillTest.killed(self)
        self.assertIn("NO-CHECK-SAID", new["shards"][0]["prompt"])
        log = os.path.join(self.roots.state, "runs", "c1-02", "log", "round-1-1.log")
        self.assertTrue(os.path.isfile(log))
        secret = self.outside("log", "OUTSIDE-LOG-SAID\n")
        os.unlink(log)
        os.symlink(secret, log)
        p = self.plan()[0]["shards"][0]["prompt"]
        self.assertNotIn("OUTSIDE-LOG-SAID", p)
        self.assertIn("The last check failed", p)
        os.unlink(log)
        os.mkfifo(log)
        got = al25.bounded(self, self.plan, al25.poke(log), sec=5)
        self.assertIsInstance(got, tuple, got)


class BigJsonTest(al25.Resume):
    """Valid JSON of 100 MB at the old job's records: past the reader's 64 MiB, read as none."""

    def big(self, name, text):
        path = os.path.join(RUNS.folder(self.roots, "c1"), name)
        with open(path, "w") as fh:
            fh.write(text)
        self.assertGreater(os.path.getsize(path), 100 * 1000 * 1000)

    def test_a_100_mb_fanout_json_or_events_file_is_answered_and_its_word_not_taken(self):
        """Review 1 F2: each big file says every helper is verified, so a reader that took it
        whole would keep s2 (or refuse `resume.done`); read as absent, s2 is resumed."""
        self.first(ended=True)
        ends = [{"label": s, "state": "ok", "write": {"state": "ok", "commit": "ok",
                                                      "verify": {"proof": "verified"}}}
                for s in ("s1", "s2")]
        pad = "x" * (100 * 1000 * 1000)
        self.big("fanout.json", json.dumps({"id": "c1", "rc": 0, "pad": pad, "shards": ends}))
        t0 = time.monotonic()
        new, info = self.plan()
        self.assertEqual(([s["label"] for s in new["shards"]], [k["label"] for k in info["kept"]]),
                         (["s2"], ["s1"]))
        line = json.dumps({"n": 1, "event": "plan", "pad": "y" * 1000}) + "\n"
        said = "".join(json.dumps({"n": 2 + i, "event": "shard.end", "run": "c1-0%d" % (i + 1),
                                   "record": e}) + "\n" for i, e in enumerate(ends))
        self.big("events.jsonl", line * (100 * 1000 + 10) + said)
        new, info = self.plan()
        self.assertEqual(info["kept"], [])
        self.assertEqual(sorted(s["label"] for s in new["shards"]), ["s1", "s2"])
        self.assertLess(time.monotonic() - t0, 30)

class ResumedKillTest(al25.Resume):
    """A kill in a resumed job's mend turn, then `fanout resume` of the resumed job."""

    def test_a_kill_in_a_resumed_mend_turn_resumes_from_its_round(self):
        new, _i = al25.KillTest.killed(self)
        self.assertEqual(new["id"], "c1-r2")
        RUNS.make(self.roots, "c1-r2")
        RUNS.write(self.roots, "c1-r2", "start.json", {
            "schema": RUNS.START_SCHEMA, "id": "c1-r2", "pid": 1, "pid_started": "x",
            "budget_usd": 3.0, "resumed_from": "c1"})
        self.fan(J.from_obj(new), writes=lambda t, n, k: put(t, "still-%d.txt" % k))
        run = "c1-r2-01"
        cut = {}

        def go(e):
            if e.get("run") == run and "n" in cut or e["event"] in ("trial", "done"):
                return None
            if (e["event"], e.get("run")) == ("check.end", run):
                cut["n"] = e["n"]
            return e
        self.events_edit(go, fid="c1-r2")
        self.assertIn("n", cut, "round 1's check of the resumed helper")
        path = os.path.join(self.roots.state, "runs", run, "run.json")
        rec = self.run_json(run)
        for k in ("verify", "cost_usd"):
            rec.pop(k, None)
        rec.update(state="running", grant_usd=1.0, checkpoint=dict(
            rec["checkpoint"], phase="turn", round=2))
        al21b.RUN._write_json(path, rec)
        again, info = self.plan("c1-r2")
        self.assertEqual(again["id"], "c1-r3")
        s = again["shards"][0]
        self.assertEqual(s["label"], "s2")
        self.assertEqual(s["from"], rec["checkpoint"]["head"])
        self.assertIn("The last check failed", s["prompt"])
        self.assertIn("NO-CHECK-SAID", s["prompt"].split("The last check failed")[1])
        # s1, kept by c1, stays kept: the resume key accumulates; c1-r2 kept no one of its own
        self.assertEqual((again["resume"]["kept"], info["kept"]), (["c1-01"], []))


# == n225: fanout's harness surface (al26) ========================================================

class ShapeTest(Fg):
    def test_three_helpers_each_hold_the_ended_helpers_keys(self):
        rc, _o, err = self.main(self.jobfile(shards=3), "--yes")
        self.assertEqual(rc, 1, err)
        rc, row, err = self.one("status", "c1", "--json")
        hs = row["runs"][0]["helpers"]
        self.assertEqual([h["label"] for h in hs], ["s1", "s2", "s3"])
        self.assertEqual([h["state"] for h in hs], ["ok", "ok", "ok"])
        self.assertEqual([h["verify"]["proof"] for h in hs], ["verified", "unverified", "verified"])
        self.assertEqual(len({frozenset(h) for h in hs}), 1)

    def test_a_stopped_and_a_killed_jobs_helpers_hold_the_same_keys(self):
        self.main(self.jobfile(), "--yes")
        keys = self.ended_keys()
        self.main(self.jobfile(jobs=1, fid="c2"), "--yes", stop_in="s1")
        rc, row, err = self.one("status", "c2", "--json")
        self.assertEqual(row["runs"][0]["state"], "ended")
        s1, s2 = row["runs"][0]["helpers"]
        self.assertEqual((s1["state"], set(s1)), ("failed", keys))
        # the helper the stop left unstarted: its write record is a skipped one's, with no
        # `check` and two keys of its own (said in the row's hand-back)
        self.assertEqual(s2["state"], "skipped")
        self.assertEqual(set(s2) ^ keys, {"check", "branch_left", "error"})
        self.main(self.jobfile(fid="c3"), "--yes")
        self.lose("c3", "c3-02")
        rc, row, err = self.one("status", "c3", "--json")
        self.assertEqual(row["runs"][0]["state"], "lost")
        for h in row["runs"][0]["helpers"]:
            self.assertEqual(keys - set(h), set(), h["label"])     # the cut one adds its phase

    def test_an_r2_with_a_kept_helper_reads_both(self):
        self.main(self.jobfile(), "--yes")
        keys = self.ended_keys()
        rc, end, err = self.one("resume", "c1", "--yes", "--json")
        rc, row, err = self.one("status", "c1-r2", "--json")
        self.assertEqual(rc, 0, err)
        hs = row["runs"][0]["helpers"]
        self.assertEqual([(h["label"], h["state"]) for h in hs], [("s2", "ok")])
        self.assertEqual(set(h for h in keys) - set(hs[0]), set())
        rc, obj, err = self.one("wait", "c1-r2", "--json")
        self.assertEqual((rc, obj["resumed_from"], obj["trial"]["merged"]), (0, "c1", ["c1-01", "c1-r2"]))

    def test_a_record_in_mains_shape_is_read_by_each_verb(self):
        """The keys al24 to al26 added taken out of every record, `job.json` and the events gone:
        a job a build before them ran."""
        self.main(self.jobfile(), "--yes")
        keys = self.ended_keys()
        folder = RUNS.folder(self.roots, "c1")
        for name in (PROG.NAME, "job.json"):
            os.unlink(os.path.join(folder, name))
        end = RUNS._read_own(os.path.join(folder, "fanout.json"))
        for k in ("overlap", "trial", "resumed_from", "resumed_as"):
            end.pop(k, None)
        RUNS.write(self.roots, "c1", "fanout.json", end)
        for run in ("c1-01", "c1-02"):
            path = os.path.join(self.roots.state, "runs", run, "run.json")
            rec = RUNS._read_own(path)
            for k in ("stream", "checkpoint", "turns_sum", "from", "from_sha", "base_sha",
                      "session_id"):
                rec.pop(k, None)
            RUN._write_json(path, rec)
        for argv in (["status", "c1", "--json"], ["wait", "c1", "--json"]):
            rc, obj, err = self.one(*argv)
            self.assertEqual(rc, 1 if argv[0] == "wait" else 0, (argv, err))
            hs = obj["helpers"] if argv[0] == "wait" else obj["runs"][0]["helpers"]
            self.assertEqual([set(h) for h in hs], [keys, keys])
        rc, out, err = self.main("watch", "c1", "--json")
        self.assertEqual((rc, out), (1, ""), err)
        rc, plan, err = self.one("resume", "c1", "--dry-run", "--json")
        self.assertEqual(rc, 2, err)
        self.assertEqual(plan["code"], "run.path")


class ProbesTest(Fg):
    """`plan --json`'s `probes` where the record's writer's or check's pass failed."""

    def record(self, **parts):
        os.makedirs(self.roots.state, exist_ok=True)
        with open(os.path.join(self.roots.state, "probe.json"), "w") as fh:
            json.dump(dict(dict(schema=P.SCHEMA, format=P.FORMAT, cli_version="9.9.9",
                                ok=True), **parts), fh)

    def probes(self):
        rc, obj, err = self.one("plan", self.jobfile(), "--json")
        return obj["plan"]["probes"]

    def test_a_failed_writer_pass_and_a_failed_check_pass_read_failed(self):
        from apilane import types as T
        wt = T.TYPES["implement"]
        checks = [{"name": n, "ok": n != "write"} for n in P.WRITER_CHECKS]
        self.record(writer={"version": "9.9.9", "type": wt.name, "tools": sorted(wt.tools),
                            "format": P.FORMAT, "checks": checks, "ok": False})
        self.assertEqual(self.probes()["writer"], "failed")
        self.record(check={"platform": sys.platform, "backend": WALL.backend(),
                           "version": P.plugin_version(), "ok": False,
                           "macos": P.macos_version(),
                           "checks": [{"name": n, "ok": n != "net"} for n in P.CHECK_CHECKS]})
        got = self.probes()
        self.assertEqual((got["check"], got["writer"]), ("failed", "owed"))


class SkillOrderTest(Fg):
    """The skill's command lines in order, each run as written on a temp home: the start a real
    detached child (this file), the rest in this process on the stand-in lane."""

    def test_the_skills_lines_run_in_order(self):
        with open(SKILL) as fh:
            lines = __import__("test_al26_harness_surface").skill_lines(fh.read())
        job = self.jobfile()
        prompt = os.path.join(self.root, "brief.txt")
        put_file(prompt, "the next step\n")
        words = {"JOB": job, "ID": "c1", "TYPE": "implement", "LABEL": "s2", "N": "5",
                 "FILE": prompt, "SEC": "60"}
        prefix = child_prefix(self)
        got = []
        for line in lines:
            argv = [words.get(w, w) for w in shlex.split(line)][2:]
            if argv[1:2] == ["wait"]:
                argv = [a if a != "540" else "60" for a in argv]
            rc, out, err = self.main(*argv[1:], alive=pid_alive, child=prefix)
            got.append((argv[1] if argv[1] != job else "start", rc))
            if argv[1] == job:
                until(lambda: os.path.exists(os.path.join(RUNS.folder(self.roots, "c1"),
                                                          "fanout.json")), 60)
            for ln in out.splitlines() if "--json" in argv else ():
                json.loads(ln)
        self.assertEqual(got, [("example", 0), ("plan", 0), ("start", 0), ("wait", 1),
                               ("watch", 1), ("status", 0), ("resume", 0), ("resume", 0),
                               ("diff", 0)])
        first = RUNS.read(self.roots, "c1")
        self.assertNotEqual(first["start"]["pid"], os.getpid(), "the job ran in the child")
        self.assertTrue(until(lambda: not pid_alive(first["start"]["pid"]), 30), "the child ended")
        import gc
        import warnings
        with warnings.catch_warnings():     # the verb's own handle on the child it detached
            warnings.simplefilter("ignore", ResourceWarning)
            gc.collect()
        self.assertEqual([s["label"] for s in first["end"]["shards"]], ["s1", "s2"])
        rc, obj, err = self.one("wait", "c1-r2", "--json")
        self.assertEqual((rc, [h["label"] for h in obj["helpers"]]), (0, ["s2"]), err)


def put_file(path, text):
    with open(path, "w") as fh:
        fh.write(text)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        sys.exit(child_main(sys.argv[2], sys.argv[3:]))
    unittest.main()
