"""scripts/bounded: the exits, the lifeline, the lock, the wall, the load rule, the stop line.

This component owns the script and the sync copies it, so its cases live here; the command's own
group on every Python is test_cw6_bounded_floor.py's. A process is followed by the pid it wrote,
never by a name over every process, and no case reads the machine's load or runs its `top`.
"""
import fcntl
import json
import os
import runpy
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests._timing import scaled

# A wait for an event takes scaled(scaled(n)): n seconds at factor 1, nine times n at the default 3.
SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "bounded"
# a 1-minute load ten times --load 1's line, no higher: with ten cores or more, a line that counts
# them twice is not under it, and the refusals below are red
HIGH = str(10.0 * (os.cpu_count() or 1))
NOT_CONFIRMED = "is not confirmed"

# The two programs below load the script, then change what it reads of the machine: the load is
# far above any line, and the platform is the one whose idle share comes from `top`.
LOADED = """
import os, runpy, sys
names = runpy.run_path(sys.argv[1], run_name="bounded")
sys.platform = "darwin"
turns = [0]
def load():
    turns[0] += 1
    return (100000.0,) * 3
os.getloadavg = load
"""
# bounded's main with the arguments after the first two; how often it read the load, one a turn of
# the wait's loop, goes to the file argument 2 names
MAIN = LOADED + """
try:
    code = names["main"](["bounded"] + sys.argv[3:])
finally:
    with open(sys.argv[2], "w") as fh:
        fh.write(str(turns[0]))
sys.exit(code)
"""
OS_IDLE = LOADED + """
import json
json.dump(names["os_idle"](), sys.stdout)
"""


def dead_pid():
    p = subprocess.Popen(["true"])
    p.wait()
    return p.pid


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait_for(pred, seconds):
    deadline = time.monotonic() + seconds
    while not pred() and time.monotonic() < deadline:
        time.sleep(0.02)
    return pred()


def lock_free(path):
    fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False
    finally:
        os.close(fd)


def pid_in(path):
    """The pid a file starts with, 0 while there is none."""
    try:
        return int(path.read_text().split()[0])
    except (OSError, IndexError, ValueError):
        return 0


class BoundedCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def env(self, **extra):
        """The caller's environment at depth 0 and outside a gate job: a check's own bounded sets
        BOUNDED_DEPTH, and in a gate job bounded skips its load rule."""
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("BOUNDED_") and k != "CLAUDE_SESSION_GATE_JOB"}
        env.update(HOME=str(self.tmp), BOUNDED_GRACE="0.5")
        env.update(extra)
        return env

    def bounded(self, *args, **env):
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True,
                              text=True, env=self.env(**env), timeout=scaled(20))

    def start(self, *args, **env):
        """bounded beside the test, its stderr piped; ended with the test."""
        p = subprocess.Popen([sys.executable, str(SCRIPT), *args], env=self.env(**env),
                             stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.end, p)
        return p

    def end(self, p):
        if p.poll() is None:
            p.terminate()
            p.wait(timeout=scaled(scaled(5)))
        p.stderr.close()

    def end_pid(self, path):
        """Only on a failure: the process this test's command started, by the pid it wrote."""
        pid = pid_in(path)
        if pid and alive(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    def assert_stop(self, p, reason, code):
        self.assertEqual(p.returncode, code, p.stderr)
        self.assertEqual(p.stderr.splitlines()[-1], "bounded: stop: %s" % reason)


class Exits(BoundedCase):
    def test_bad_test_load_is_a_refusal(self):
        for value in ("not-a-number", "inf", "nan", "-1"):
            with self.subTest(value=value):
                p = self.bounded("--wall", "1", "--load", "4", "--", "true", BOUNDED_LOADAVG=value)
                self.assertEqual(p.returncode, 2)
                self.assertIn("BOUNDED_LOADAVG", p.stderr)
                self.assertNotIn("Traceback", p.stderr)
                self.assertTrue(p.stderr.endswith("bounded: stop: load\n"))

    def test_guardian_start_failure_closes_both_pipes(self):
        main = runpy.run_path(str(SCRIPT))["main"]
        pipes = [os.pipe(), os.pipe()]
        with mock.patch.object(os, "pipe", side_effect=pipes), \
                mock.patch.object(signal, "signal"), mock.patch.object(sys, "stderr") as err, \
                mock.patch.object(subprocess, "Popen", side_effect=OSError("no process")):
            self.assertEqual(main(["bounded", "--", "true"]), 127)
            self.assertIn("cannot start guardian", err.write.call_args[0][0])
        for pair in pipes:
            for fd in pair:
                with self.assertRaises(OSError):
                    os.fstat(fd)

    def test_second_pipe_failure_closes_the_first_pair(self):
        main = runpy.run_path(str(SCRIPT))["main"]
        pair = os.pipe()
        with mock.patch.object(os, "pipe", side_effect=[pair, OSError("no descriptors")]), \
                mock.patch.object(signal, "signal"), mock.patch.object(sys, "stderr") as err:
            self.assertEqual(main(["bounded", "--", "true"]), 127)
            self.assertIn("no descriptors", err.write.call_args[0][0])
        for fd in pair:
            with self.assertRaises(OSError):
                os.fstat(fd)

    def test_usage_is_1(self):
        for args in ([], ["--"], ["true"], ["--wall", "x", "--", "true"],
                     ["--bogus", "--", "true"], ["--lock", "--", "true"]):
            with self.subTest(args=args):
                p = self.bounded(*args)
                self.assertEqual(p.returncode, 1, p.stderr)
                self.assertIn("usage", p.stderr)

    def test_a_number_that_is_not_finite_is_usage(self):
        # ADV11-10: a wall or load that is not finite is no wall and no breaker
        for value in ("nan", "inf", "-inf"):
            for flag in ("--wall", "--load"):
                with self.subTest(flag=flag, value=value):
                    p = self.bounded(flag, value, "--", "true")
                    self.assertEqual(p.returncode, 1, p.stderr)
                    self.assertIn("usage", p.stderr)

    def test_the_commands_own_exit_passes_through(self):
        lock = str(self.tmp / "lock")
        self.assertEqual(self.bounded("--lock", lock, "--", "sh", "-c", "exit 7").returncode, 7)
        # the lock's file stays, and the next run takes it
        self.assertEqual(self.bounded("--lock", lock, "--wall", "10", "--", "true").returncode, 0)
        # a load under the ceiling runs the command and keeps its exit
        p = self.bounded("--load", "4", "--", "sh", "-c", "exit 3", BOUNDED_LOADAVG="0")
        self.assertEqual((p.returncode, p.stderr), (3, ""))


class Lifeline(BoundedCase):
    def test_a_kill_of_the_callers_group_reaches_the_command(self):
        # ADV10-1: the relay SIGKILLs the verify line's group; the suite under it must die too.
        # ADV10-2: with no --lock as well, since the guardian is then handed other descriptors
        lock = self.tmp / "lock"
        for name, head in (("locked", ("--lock", str(lock))), ("no lock", ())):
            with self.subTest(name):
                pidfile = self.tmp / name
                self.addCleanup(self.end_pid, pidfile)
                inner = "echo $$ > %s; exec sleep 120" % shlex.quote(str(pidfile))
                line = " ".join(shlex.quote(w) for w in (
                    sys.executable, str(SCRIPT), *head, "--wall", "600", "--",
                    "sh", "-c", inner)) + "; true"
                caller = subprocess.Popen(["sh", "-c", line], start_new_session=True,
                                          env=self.env())
                try:
                    self.assertTrue(wait_for(lambda: pid_in(pidfile), scaled(10)))
                    suite = pid_in(pidfile)
                    self.assertTrue(alive(suite))
                finally:
                    os.killpg(caller.pid, signal.SIGKILL)
                    caller.wait(timeout=scaled(scaled(5)))
                self.assertTrue(wait_for(lambda: not alive(suite), scaled(scaled(2))),
                                "the suite outlived its caller")
                if head:
                    self.assertTrue(wait_for(lambda: lock_free(lock), scaled(scaled(2))),
                                    "the lock outlived the suite")

    def test_a_term_without_a_wall_ends_the_command(self):
        # d12: the handler never waits under the main thread's waitpid lock; 128+15, no traceback
        pidfile = self.tmp / "pid"
        self.addCleanup(self.end_pid, pidfile)
        p = self.start("--", "sh", "-c", 'echo $$ > "$0"; exec sleep 120', str(pidfile))
        self.assertTrue(wait_for(lambda: pid_in(pidfile), scaled(scaled(5))))
        p.send_signal(signal.SIGTERM)
        _, err = p.communicate(timeout=scaled(10))
        self.assertEqual((p.returncode, err), (143, ""))
        self.assertTrue(wait_for(lambda: not alive(pid_in(pidfile)), scaled(scaled(2))))

    def test_a_second_signal_never_enters_the_cut_again(self):
        # S13b: TERM, then INT and HUP inside the grace, give one cut: the first signal's exit
        pidfile = self.tmp / "pid"
        self.addCleanup(self.end_pid, pidfile)
        p = self.start("--wall", "20", "--", "sh", "-c",
                       'trap "" TERM; echo $$ > "$0"; exec sleep 32', str(pidfile),
                       BOUNDED_GRACE="2")
        self.assertTrue(wait_for(lambda: pid_in(pidfile), scaled(scaled(5))))
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            p.send_signal(sig)
            time.sleep(0.2)
        _, err = p.communicate(timeout=scaled(10))
        self.assertEqual((p.returncode, err), (143, ""))
        self.assertTrue(wait_for(lambda: not alive(pid_in(pidfile)), scaled(3)))

    def test_a_stopped_guardian_does_not_leak_the_command(self):
        # ADV11-1: the fallback kills the reported group, never the guardian alone
        pidfile, lock = self.tmp / "suite", self.tmp / "lock"
        self.addCleanup(self.end_pid, pidfile)
        p = self.start("--lock", str(lock), "--wall", str(scaled(3)), "--",
                       "sh", "-c", 'echo $$ > "$0"; exec sleep 77.7', str(pidfile),
                       BOUNDED_GRACE="1")
        self.assertTrue(wait_for(lambda: pid_in(pidfile), scaled(scaled(5))))

        # bounded writes the guardian's pid over its own once the group is reported
        def owner():
            words = lock.read_text().split()
            return int(words[0]) if len(words) == 2 else p.pid
        self.assertTrue(wait_for(lambda: owner() != p.pid, scaled(scaled(5))), "no guardian in the lock file")
        guardian = owner()
        os.kill(guardian, signal.SIGSTOP)
        try:
            _, err = p.communicate(timeout=scaled(15))
            left = alive(pid_in(pidfile))
        finally:
            for sig in (signal.SIGKILL, signal.SIGCONT):
                try:
                    os.kill(guardian, sig)
                except ProcessLookupError:
                    pass
        self.assertEqual(p.returncode, 124, err)
        self.assertFalse(left, "the suite outlived bounded")
        self.assertTrue(lock_free(lock))

    def test_the_guardian_runs_with_B(self):
        # the guardian is bounded run again as a script; -B keeps it from writing bytecode
        p = self.bounded("--wall", "10", "--", "sh", "-c", "ps -o args= -p $PPID")
        self.assertEqual(p.returncode, 0, p.stderr)
        args = p.stdout.split()
        self.assertIn("--guard", args)
        self.assertIn("-B", args[:args.index("--guard")])

    def test_no_test_here_looks_for_a_process_by_its_name(self):
        # ADV11-4: a sibling worktree's run of the same suite would be counted
        self.assertEqual([p.name for p in Path(__file__).resolve().parent.rglob("*.py")
                          if "pg" "rep" in p.read_text(encoding="utf-8")], [])


class Lock(BoundedCase):
    def test_one_of_four_takes_a_dead_holders_lock(self):
        # ADV10-2, ADV10-5: contenders over one lock with a dead holder's leftover line
        lock, held = self.tmp / "lock", self.tmp / "held"
        lock.write_text("%d %d\n" % (dead_pid(), int(time.time()) - 5000))
        cmd = "echo $$ >> %s; sleep 2" % shlex.quote(str(held))
        procs = [self.start("--lock", str(lock), "--", "sh", "-c", cmd) for _ in range(4)]
        self.assertEqual(sorted(p.wait(timeout=20) for p in procs), [0, 2, 2, 2])
        self.assertEqual(len(held.read_text().split()), 1)
        self.assertTrue(lock_free(lock))

    def test_a_live_holder_refuses_at_any_age(self):
        lock, ran = self.tmp / "lock", self.tmp / "ran"
        holder = self.start("--lock", str(lock), "--", "sleep", "120")
        self.assertTrue(wait_for(lambda: pid_in(lock) not in (0, holder.pid), scaled(10)))
        # the owner line only feeds the message: an ancient start changes nothing
        lock.write_text("%d %d\n" % (holder.pid, int(time.time()) - 100000))
        p = self.bounded("--lock", str(lock), "--", "touch", str(ran))
        self.assert_stop(p, "lock", 2)
        self.assertIn("held by pid %d" % holder.pid, p.stderr)
        self.assertFalse(ran.exists())
        holder.terminate()
        holder.wait(timeout=scaled(scaled(5)))
        self.assertTrue(wait_for(lambda: lock_free(lock), scaled(scaled(2))))

    def test_a_lock_folder_is_its_live_owners_alone(self):
        # a mkdir-era lock folder: a live owner refuses at any age, a dead one's is removed
        legacy, ran = self.tmp / "legacy", self.tmp / "ran"
        legacy.mkdir()
        (legacy / "owner").write_text("%d %d\n" % (os.getpid(), int(time.time()) - 100000))
        p = self.bounded("--lock", str(legacy), "--", "touch", str(ran))
        self.assert_stop(p, "lock", 2)
        self.assertTrue(legacy.is_dir())
        self.assertFalse(ran.exists())
        (legacy / "owner").write_text("%d %d\n" % (dead_pid(), int(time.time())))
        p = self.bounded("--lock", str(legacy), "--", "touch", str(ran))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(ran.exists())
        self.assertFalse(legacy.is_dir())


class Wall(BoundedCase):
    def test_the_wall_ends_a_grandchild_that_ignores_term(self):
        # only the group's SIGKILL after the grace ends it; ADV10-3: the last line names the wall
        pidfile = self.tmp / "grandchild"
        self.addCleanup(self.end_pid, pidfile)
        script = "sh -c 'trap \"\" TERM; sleep 30' & echo $! > \"$0\"; wait"
        t0 = time.monotonic()
        p = self.bounded("--wall", str(scaled(1)), "--", "sh", "-c", script, str(pidfile))
        self.assertLess(time.monotonic() - t0, scaled(5))
        self.assert_stop(p, "wall", 124)
        self.assertTrue(wait_for(lambda: not alive(pid_in(pidfile)), scaled(3)))

    def test_the_wall_counts_the_load_wait(self):
        # ADV10-1: the load wait spends the wall; it never adds to it
        t0 = time.monotonic()
        p = self.bounded("--wall", "1", "--load", "1", "--", "true", BOUNDED_LOADAVG=HIGH,
                         BOUNDED_LOAD_POLL="0.05", BOUNDED_LOAD_MAX="600")
        self.assertLess(time.monotonic() - t0, scaled(3))
        self.assert_stop(p, "load", 2)

    def test_a_nested_stop_line_is_not_the_gates(self):
        # ADV11-2: an inner wall is a plain red; only the outermost stop reads unrun
        p = self.bounded("--", sys.executable, str(SCRIPT), "--wall", "1", "--", "sleep", "5")
        self.assertEqual(p.returncode, 124, p.stderr)
        self.assertIn("bounded: nested stop: wall", p.stderr.splitlines())
        self.assertEqual([l for l in p.stderr.splitlines() if l.startswith("bounded: stop:")], [])


class LoadRule(BoundedCase):
    """S18: --load is held only when the CPU's idle share confirms it (the relay's rule)."""

    def loaded(self, *args, **env):
        """bounded --load 1 under a fake high load; env adds BOUNDED_IDLE and the rest."""
        e = {"BOUNDED_LOADAVG": HIGH, "BOUNDED_LOAD_POLL": "0.1", "BOUNDED_LOAD_MAX": "0.5"}
        e.update(env)
        return self.bounded("--load", "1", *args, **e)

    def assert_load_stop(self, p):
        self.assert_stop(p, "load", 2)
        self.assertNotIn(NOT_CONFIRMED, p.stderr)

    def test_a_load_refusal_runs_nothing_and_frees_the_lock(self):
        lock, ran = self.tmp / "lock", self.tmp / "ran"
        t0 = time.monotonic()
        p = self.loaded("--lock", str(lock), "--", "touch", str(ran), BOUNDED_LOAD_MAX="0.3")
        self.assertLess(time.monotonic() - t0, scaled(5))
        self.assert_load_stop(p)
        self.assertFalse(ran.exists())
        self.assertTrue(lock_free(lock))

    def test_a_high_idle_share_runs_at_once(self):
        t0 = time.monotonic()
        p = self.loaded("--", "true", BOUNDED_IDLE="70", BOUNDED_LOAD_MAX="60")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertLess(time.monotonic() - t0, scaled(4), "a share above the floor never waits")
        self.assertEqual(len(p.stderr.splitlines()), 1, p.stderr)
        self.assertIn(NOT_CONFIRMED, p.stderr)
        self.assertIn("idle 70%", p.stderr)

    def test_a_low_idle_share_waits_and_stops(self):
        p = self.loaded("--", "true", BOUNDED_IDLE="10")
        self.assert_load_stop(p)
        self.assertIn("idle 10% at or under the floor 25%", p.stderr.splitlines()[0])

    def test_two_high_polls_in_a_row_end_the_wait(self):
        p = self.loaded("--", "sh", "-c", "exit 3", BOUNDED_IDLE="10,60,60", BOUNDED_LOAD_MAX="3")
        self.assertEqual(p.returncode, 3, p.stderr)
        lines = p.stderr.splitlines()
        self.assertIn("waiting up to", lines[0])
        self.assertIn(NOT_CONFIRMED, lines[-1])
        # one high poll inside a wait does not end it, and a low one starts the count again
        for shares in ("10,60,10", "10,60,10,60,10"):
            with self.subTest(shares=shares):
                self.assert_load_stop(self.loaded("--", "true", BOUNDED_IDLE=shares,
                                                  BOUNDED_LOAD_MAX="0.7"))

    def test_a_fake_load_without_a_share_runs_no_top(self):
        # no BOUNDED_IDLE beside a fake load reads no share: the load alone decides
        marker = self.tmp / "top-ran"
        path = self.fake_top("touch %s\nexit 1" % shlex.quote(str(marker)))
        p = self.loaded("--", "true", PATH=path + os.pathsep + os.environ.get("PATH", os.defpath))
        self.assert_load_stop(p)
        self.assertIn("; waiting up to", p.stderr.splitlines()[0])
        self.assertNotIn("idle", p.stderr)
        self.assertFalse(marker.exists(), "a faked load ran `top`")

    def test_an_unreadable_share_leaves_the_load_to_decide(self):
        for share in ("nan", "x", "101", "-70", "inf"):
            with self.subTest(share=share):
                p = self.loaded("--", "true", BOUNDED_IDLE=share, BOUNDED_LOAD_MAX="0.3")
                self.assert_load_stop(p)
                self.assertNotIn("idle", p.stderr)

    def test_the_idle_floor_takes_a_float(self):
        for floor in ("80.5", "+80.5", "8.05e1"):
            with self.subTest(floor=floor):
                p = self.loaded("--", "true", BOUNDED_IDLE="70", BOUNDED_IDLE_FLOOR=floor)
                self.assert_load_stop(p)
                self.assertIn("floor 80.5%", p.stderr.splitlines()[0])
        p = self.loaded("--", "true", BOUNDED_IDLE="25.75", BOUNDED_IDLE_FLOOR="25.5")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(NOT_CONFIRMED, p.stderr)
        # a floor that is no number in 0 to 100 leaves the default, 25%
        for bad in ("nan", "inf", "150", "-0.5", "x"):
            with self.subTest(floor=bad):
                p = self.loaded("--", "true", BOUNDED_IDLE="26", BOUNDED_IDLE_FLOOR=bad)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertIn("floor 25%", p.stderr)

    def fake_top(self, body):
        """A folder that holds a made-up `top` and nothing else."""
        folder = Path(tempfile.mkdtemp(dir=str(self.tmp)))
        (folder / "top").write_text("#!/bin/sh\n%s\n" % body)
        (folder / "top").chmod(0o755)
        return str(folder)

    def main_args(self, turns, *head):
        return [sys.executable, "-B", "-c", MAIN, str(SCRIPT), str(turns), *head,
                "--load", "4", "--", "/bin/sh", "-c", "exit 0"]

    def test_a_poll_that_is_not_positive_never_spins(self):
        # it is the default, 30 s: over a limit of 0.4 s the loop turns twice
        for poll in ("-1", "0", "nan"):
            with self.subTest(poll=poll):
                turns = self.tmp / "turns"
                p = subprocess.run(self.main_args(turns), capture_output=True, text=True,
                                   timeout=scaled(10), env=self.env(
                                       PATH=self.fake_top("exit 1"), BOUNDED_IDLE="10",
                                       BOUNDED_LOAD_MAX="0.4", BOUNDED_LOAD_POLL=poll))
                self.assert_load_stop(p)
                self.assertIn(int(turns.read_text()), range(1, 6))

    def test_a_term_during_the_read_ends_top(self):
        pidfile = self.tmp / "top-pid"
        self.addCleanup(self.end_pid, pidfile)
        path = self.fake_top("echo $$ > %s\nexec /bin/sleep 120" % shlex.quote(str(pidfile)))
        p = subprocess.Popen(self.main_args(self.tmp / "turns"), env=self.env(PATH=path),
                             stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.end, p)
        self.assertTrue(wait_for(lambda: pid_in(pidfile), scaled(scaled(5))), "bounded never ran `top`")
        p.send_signal(signal.SIGTERM)
        # its exit alone: a `top` that outlives it is not waited for through the pipe
        self.assertEqual(p.wait(timeout=scaled(10)), 143)
        self.assertTrue(wait_for(lambda: not alive(pid_in(pidfile)), scaled(scaled(2))), "`top` outlived bounded")
        self.assertEqual(p.stderr.read(), "")

    def os_idle(self, path):
        p = subprocess.run([sys.executable, "-B", "-c", OS_IDLE, str(SCRIPT)], capture_output=True,
                           text=True, timeout=10, env=self.env(PATH=path))
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        return json.loads(p.stdout)

    def test_the_reader_takes_the_second_sample_of_top(self):
        args, body = self.tmp / "args", "echo 'CPU usage: 12.50% user, 15.25% sys, 72.25% idle'"
        self.assertEqual(self.os_idle(self.fake_top(
            "echo \"$@\" > %s\necho 'CPU usage: 3.10%% user, 4.90%% sys, 92.0%% idle'\n%s"
            % (shlex.quote(str(args)), body))), 72.25)
        self.assertEqual(args.read_text(), "-l 2 -n 0 -s 1\n")
        self.assertIsNone(self.os_idle(self.fake_top(body + "\nexit 1")), "a `top` that fails")
        self.assertIsNone(self.os_idle(str(self.tmp / "empty")), "no `top` on PATH")


class IdleText(unittest.TestCase):
    """The two pure parsers: a text that is no idle share is unreadable, never misread."""

    @classmethod
    def setUpClass(cls):
        cls.names = runpy.run_path(str(SCRIPT), run_name="bounded")

    def test_top(self):
        first = "3.10% user, 4.90% sys, 92.0% idle"
        for what, lines, want in (
                ("two lines: the last", (first, "12.50% user, 15.25% sys, 72.25% idle"), 72.25),
                ("a whole number", ("50% user, 50% sys, 0% idle",), 0),
                ("all idle", ("0.0% user, 0.0% sys, 100.0% idle",), 100),
                ("no idle share", ("12.50% user, 15.25% sys",), None),
                ("none on the last line", (first, "12.50% user, 15.25% sys"), None),
                ("a NaN", ("12.50% user, 15.25% sys, nan% idle",), None),
                ("an inf", ("12.50% user, 15.25% sys, inf% idle",), None),
                ("a comma decimal", ("12,50% user, 15,25% sys, 72,25% idle",), None),
                ("above 100", ("12.50% user, 15.25% sys, 172.25% idle",), None),
                ("below 0", ("12.50% user, 15.25% sys, -72.25% idle",), None),
                ("an exponent", ("12.50% user, 15.25% sys, 7e1% idle",), None),
                ("no line", (), None)):
            with self.subTest(what):
                text = "Processes: 612 total, 3 running\nLoad Avg: 72.34, 61.02, 48.77\n%s\n" % (
                    "\nSharedLibs: 812M resident\n\nProcesses: 612 total\n".join(
                        "CPU usage: " + line for line in lines))
                self.assertEqual(self.names["parse_top_idle"](text), want)
        self.assertIsNone(self.names["parse_top_idle"](""))

    def test_proc_stat(self):
        def stat(line):
            return line + "\ncpu0 1 2 3 4 5 6 7 8 9 10\nintr 99\n"
        start = "cpu  100 0 100 700 100 0 0 0"
        for what, before, after, want in (
                ("two reads", start + " 0 0", "cpu  150 0 150 1300 200 0 0 0 0 0", 87.5),
                ("no idle time passed", start, "cpu  200 0 200 700 100 0 0 0", 0),
                ("no time passed", start, start, None),
                ("time ran back", "cpu  150 0 150 1300 200 0 0 0", start, None),
                ("a time that is no count", start, "cpu  150 0 150 nan 200 0 0 0", None),
                ("no cpu line", "intr 99", "intr 100", None),
                ("a short cpu line", "cpu 1 2 3", "cpu 2 3 4", None)):
            with self.subTest(what):
                self.assertEqual(self.names["parse_stat_idle"](stat(before), stat(after)), want)


if __name__ == "__main__":
    unittest.main()
