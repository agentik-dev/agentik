#!/usr/bin/python3
"""Packet mc2-macos-hardening: the check's macOS profile keeps signals and process reads in its own
sandbox, and a sweep ends a process that left the check's group (`swept`).

Run as `python3 tests/test_mc2_macos_hardening.py [Class]`. Every command runs in a temp home under
this platform's real wall; the classes that need sandbox-exec skip elsewhere with their reason. No
test starts a CLI, reads the live state or sends a byte off the machine.
"""

import importlib.util
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from _timing import scaled  # noqa: E402
import test_al2_wall as al2  # noqa: E402  (its temp home and its real interpreter)

REPO = al2.REPO
PIN = "25cd679"     # main at the cut; its wall.py is 0cb9cfc's, the design record's base
wall = al2.load("wall")
check = al2.load("check")
probe = al2.load("probe")
PY = al2.FAKE_PY
BACKEND = wall.backend()
MAC = BACKEND == "sandbox-exec"


def pin_module(name):
    """The pin's `apilane/<name>.py` as a module, or None where git or the commit is not here."""
    try:
        done = subprocess.run(["git", "-C", REPO, "show", "%s:plugin/lib/apilane/%s.py" % (PIN, name)],
                              capture_output=True, timeout=scaled(30))
    except OSError:
        return None
    if done.returncode != 0:
        return None
    folder = tempfile.mkdtemp(prefix="mc2-pin-")
    try:
        path = os.path.join(folder, "%s_pin.py" % name)
        with open(path, "wb") as fh:
            fh.write(done.stdout)
        spec = importlib.util.spec_from_file_location("mc2_%s_pin" % name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        shutil.rmtree(folder, True)


class ProfileTest(unittest.TestCase):
    """Lines 6 and 7: the CLI's profiles as at the pin; `contain` adds four rules on sandbox-exec
    and nothing on bwrap."""

    def setUp(self):
        self.home = al2.Home(self)
        self.w = self.home.mkdir("wt")
        self.r = self.home.mkdir("ro")
        os.makedirs(os.path.join(self.w, ".git"))
        self.tag = os.path.join(self.home.mkdir("run", "check-tag"), "a" * 32)
        self.argv = [PY, "-c", "pass"]

    def kw(self, net):
        return dict(read=[self.r], write=[self.w], net=net, home=self.home.root)

    def test_without_contain_each_profile_equals_the_pins(self):
        pin = pin_module("wall")
        if pin is None:
            self.skipTest("the pin %s is not in this checkout" % PIN)
        # the secret roots grew since the pin (test_jp1_worker.py holds the new ones): under the
        # pin's own list every other line is the pin's
        for name in ("SECRET_ROOTS", "_BWRAP_SECRET_ROOTS"):
            patched = mock.patch.object(wall, name, getattr(pin, name))
            patched.start()
            self.addCleanup(patched.stop)
        # row s2-sandbox-parent-rename added one line since the pin, the move rule of the
        # worktree that holds a `.git`: with it taken out every other line is the pin's
        moves = ["(deny file-write-unlink %s)" % " ".join(
            '(literal "%s")' % p for p in (self.w, "/System/Volumes/Data" + self.w))]

        def less(cmd):
            lines = cmd[cmd.index("-p") + 1].splitlines() if "-p" in cmd else None
            if lines is None:
                return cmd
            self.assertEqual([x for x in lines if x.startswith("(deny file-write-unlink ")],
                             moves)
            kept = "\n".join(x for x in lines if x not in moves)
            return cmd[:cmd.index("-p") + 1] + [kept] + cmd[cmd.index("-p") + 2:]
        for net in wall.NETS:
            self.assertEqual(less(wall._sandbox_exec_wrap(self.argv, **self.kw(net))),
                             pin._sandbox_exec_wrap(self.argv, **self.kw(net)), net)
            self.assertEqual(wall._bwrap_wrap(self.argv, **self.kw(net)),
                             pin._bwrap_wrap(self.argv, **self.kw(net)), net)
            if BACKEND:
                self.assertEqual(less(wall.wrap(self.argv, **self.kw(net))),
                                 pin.wrap(self.argv, **self.kw(net)), net)

    def test_contain_adds_its_six_rules_after_the_secret_roots(self):
        plain = wall._sandbox_exec_wrap(self.argv, **self.kw("none"))
        tagged = wall._sandbox_exec_wrap(self.argv, contain=self.tag, **self.kw("none"))
        self.assertEqual(plain[0:2], tagged[0:2])
        self.assertEqual(plain[3:], tagged[3:])
        lines = tagged[2].split("\n")
        folder = os.path.dirname(self.tag)
        added = ["(deny signal process-info*)",
                 "(allow signal process-info* (target same-sandbox))",
                 # design/66 2.1 and 2.4: another process's values, and the system's services
                 '(deny sysctl-read (sysctl-name-prefix "kern.procargs"))',
                 "(deny mach-lookup)",
                 '(allow mach-lookup (global-name "com.apple.system.opendirectoryd.libinfo") '
                 '(global-name "com.apple.system.opendirectoryd.membership"))',
                 '(deny file-read* (subpath "%s") (subpath "/System/Volumes/Data%s"))'
                 % (folder, folder),
                 '(allow file-read* (literal "%s") (literal "/System/Volumes/Data%s"))'
                 % (self.tag, self.tag)]
        i = lines.index(added[0])
        self.assertEqual(lines[i:i + len(added)], added)
        self.assertIn("(deny file-read* file-write*", lines[i - 1], "after the secret roots")
        self.assertEqual([x for x in lines if x not in added], plain[2].split("\n"))

    def test_bwrap_argv_is_unchanged_by_contain(self):
        for net in wall.NETS:
            self.assertEqual(wall._bwrap_wrap(self.argv, contain=self.tag, **self.kw(net)),
                             wall._bwrap_wrap(self.argv, **self.kw(net)), net)

    def test_contain_is_an_absolute_normal_path(self):
        if not BACKEND:
            self.skipTest("no wall is proved on this platform")
        for bad in ("rel/tag", self.tag + "/", "/x/../y", 3):
            with self.assertRaises(ValueError):
                wall.wrap(self.argv, contain=bad, **self.kw("none"))


def run_one(case, code, *args, run_dir=None, wt=None, **kw):
    """One command, `PY -I -S -c code args`, through `check.run` under the platform's own wall."""
    a = dict(worktree=wt or case.wt, run_dir=run_dir or case.run_dir, dirs=[], wall_sec=30,
             memory_mb=1024, round_no=1, home=case.home.root, path="/usr/bin:/bin", grace_sec=1)
    a.update(kw)
    return check.run([[PY, "-I", "-S", "-c", code] + [str(x) for x in args]], **a)[0]


def gone_within(pid, sec):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.02)
    return False


class MacCase(unittest.TestCase):

    def setUp(self):
        if not MAC:
            self.skipTest("sandbox-exec alone carries the tag; bwrap's namespace ends a check")
        self.home = al2.Home(self)
        self.wt = self.home.mkdir("state", "wt")
        self.run_dir = self.home.mkdir("state", "run")


SIGNALS = r"""
import os, signal, subprocess, sys, time
c = subprocess.Popen([sys.executable, "-I", "-S", "-c", "import time; time.sleep(30)"],
                     start_new_session=True)
time.sleep(0.3)
os.kill(c.pid, signal.SIGTERM)
print("child", c.wait(timeout=10))
try:
    os.kill(int(sys.argv[1]), 0)
    print("lane landed")
except OSError as e:
    print("lane errno", e.errno)
"""

TWO = r"""
import os, sys, time
mine, theirs = sys.argv[1], sys.argv[2]
with open("pid.tmp", "w") as fh:
    fh.write(str(os.getpid()))
os.rename("pid.tmp", "pid")
end = time.time() + 20
while not os.path.exists(os.path.join(theirs, "pid")) and time.time() < end:
    time.sleep(0.05)
other = int(open(os.path.join(theirs, "pid")).read())
try:
    os.kill(other, 0)
    print("other landed")
except OSError as e:
    print("other errno", e.errno)
time.sleep(1.5)
"""


class SignalTest(MacCase):
    """Lines 2 and 3: a check signals its own new-session child, not the lane, not another check."""

    def test_own_child_in_a_new_session_and_not_the_lane(self):
        rec = run_one(self, SIGNALS, os.getpid())
        self.assertEqual((rec["exit"], rec["cut"]), (0, None), rec)
        self.assertIn("child -15", rec["tail"])
        self.assertIn("lane errno 1", rec["tail"], "EPERM")

    def test_two_checks_at_once_cannot_signal_each_other(self):
        wts = [self.home.mkdir("state", "wt-%d" % i) for i in (0, 1)]
        runs = [self.home.mkdir("state", "run-%d" % i) for i in (0, 1)]
        out = [None, None]

        def one(i):
            out[i] = run_one(self, TWO, wts[i], wts[1 - i], wt=wts[i], run_dir=runs[i],
                             dirs=[wts[1 - i]])

        threads = [threading.Thread(target=one, args=(i,)) for i in (0, 1)]
        for th in threads:
            th.start()
        for th in threads:
            th.join(scaled(60))
        for rec in out:
            self.assertEqual(rec["exit"], 0, rec)
            self.assertIn("other errno 1", rec["tail"], rec)


ESCAPE = r"""
import subprocess, sys, time
subprocess.Popen([sys.executable, "-I", "-S", "-c",
                  "import os, time; os.setpgid(0, 0); open('pid.txt', 'w').write(str(os.getpid())); "
                  "time.sleep(8); open('late.txt', 'w').write('late')"],
                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(0.5)
print("parent done")
"""


class SweepTest(MacCase):
    """Lines 4, 5 and 8 under the real wall."""

    def test_a_grandchild_that_left_the_group_is_swept_and_the_lane_kept(self):
        planted = subprocess.Popen(probe.planted_argv(), stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   start_new_session=True)
        self.addCleanup(planted.wait)
        self.addCleanup(planted.kill)
        rec = run_one(self, ESCAPE)
        self.assertEqual((rec["exit"], rec["cut"], rec["swept"]), (0, None, 1), rec)
        with open(os.path.join(self.wt, "pid.txt"), encoding="utf-8") as fh:
            pid = int(fh.read())
        self.assertTrue(gone_within(pid, scaled(1.0)), "gone within a second of the round's end")
        time.sleep(8)
        self.assertFalse(os.path.exists(os.path.join(self.wt, "late.txt")), "never written")
        self.assertIsNone(planted.poll(), "the lane's own process lives through the sweep")
        self.assertEqual(os.listdir(os.path.join(self.run_dir, check.TAG)), [check.OTHER])

    def test_a_command_that_leaves_nothing_reads_zero(self):
        rec = run_one(self, "print('x')")
        self.assertEqual((rec["exit"], rec["swept"]), (0, 0), rec)

    def test_a_failing_sandbox_check_reads_null_and_the_record_as_at_the_pin(self):
        pin = pin_module("check")
        if pin is None:
            self.skipTest("the pin %s is not in this checkout" % PIN)
        with mock.patch.object(check, "_says_default", lambda: (lambda pid, path: -1)):
            rec = run_one(self, "print('same')")
        self.assertIsNone(rec["swept"])
        run_dir = self.home.mkdir("state", "run-pin")
        old = pin.run([[PY, "-I", "-S", "-c", "print('same')"]], worktree=self.wt, run_dir=run_dir,
                      dirs=[], wall_sec=30, memory_mb=1024, round_no=1, home=self.home.root,
                      path="/usr/bin:/bin", grace_sec=1, python=probe.launch_python())[0]
        self.assertEqual(sorted(rec), sorted(list(old) + ["swept"]))
        for k in old:
            if k == "log":
                self.assertEqual(os.path.basename(rec[k]), os.path.basename(old[k]))
            elif k != "seconds":
                self.assertEqual(rec[k], old[k], k)


class PlantedTagTest(MacCase):
    """Review 1 B1: a planted tag folder or `other` gives no sweep and `swept` null, never a
    raw OSError or a refusal (ruling 4)."""

    def go(self, plant):
        tagdir = os.path.join(self.run_dir, check.TAG)
        plant(tagdir)
        rec = run_one(self, "print('x')")
        self.assertEqual(rec["exit"], 0)
        self.assertIsNone(rec["swept"])

    def test_other_as_a_link(self):
        target = os.path.join(self.home.root, "elsewhere")
        self.go(lambda d: (os.mkdir(d, 0o700), os.symlink(target, os.path.join(d, check.OTHER))))

    def test_other_as_a_folder(self):
        self.go(lambda d: (os.mkdir(d, 0o700), os.mkdir(os.path.join(d, check.OTHER))))

    def test_the_tag_folder_as_a_link(self):
        target = os.path.join(self.home.root, "elsewhere")
        os.mkdir(target)
        self.go(lambda d: os.symlink(target, d))


class Stub:
    """A stand-in for a ctypes function: it keeps what it was called with."""

    def __init__(self, ret=0):
        self.calls, self.ret, self.argtypes, self.restype = [], ret, None, None

    def __call__(self, *a):
        self.calls.append(a)
        return self.ret


class SweepUnitTest(unittest.TestCase):
    """N4, N5: the bound, a short scan, a failed recheck, the two call shapes; no real process."""

    def setUp(self):
        self.tag = "/made/up/check-tag/" + "b" * 32
        self.other = "/made/up/check-tag/other"
        self.sent = []

    def kill(self, pid, sig):
        self.sent.append((pid, sig))

    def says_ours(self, pids, *, late=()):
        """`says` where each pid in `pids` is the check's, but those in `late` at the recheck."""
        seen = {}

        def says(pid, path):
            if pid == os.getpid():
                return 0
            if pid not in pids:
                return 0
            if path == self.tag:
                seen[pid] = seen.get(pid, 0) + 1
                return 1 if (pid in late and seen[pid] > 1) else 0
            return 1
        return says

    def test_ten_scans_at_most(self):
        scans = []

        def pids():
            scans.append(1)
            return [1000 + len(scans)]      # a new match each scan: one that keeps forking
        n = check.sweep(self.tag, says=self.says_ours(range(1000, 1100)), pids=pids,
                        kill=self.kill)
        self.assertEqual(len(scans), check.SWEEP_SCANS)
        self.assertEqual(n, 10)
        self.assertEqual([s for _p, s in self.sent],
                         [signal.SIGSTOP] * 10 + [signal.SIGKILL] * 10)

    def test_a_short_scan_reads_null_and_continues_what_it_stopped(self):
        lists = [[2001], []]
        n = check.sweep(self.tag, says=self.says_ours([2001]), pids=lambda: lists.pop(0),
                        kill=self.kill)
        self.assertIsNone(n)
        self.assertEqual(self.sent, [(2001, signal.SIGSTOP), (2001, signal.SIGCONT)])

    def test_a_pid_that_fails_the_recheck_gets_sigcont(self):
        n = check.sweep(self.tag, says=self.says_ours([3001, 3002], late=[3002]),
                        pids=lambda: [3001, 3002, os.getpid()], kill=self.kill)
        self.assertEqual(n, 1)
        self.assertEqual(self.sent, [(3001, signal.SIGSTOP), (3002, signal.SIGSTOP),
                                     (3001, signal.SIGKILL), (3002, signal.SIGCONT)])

    def test_a_failed_call_or_self_test_reads_null_and_sends_nothing(self):
        for says in (lambda pid, path: -1, lambda pid, path: 1):
            self.assertIsNone(check.sweep(self.tag, says=says, pids=lambda: [4001],
                                          kill=self.kill))
        with mock.patch.object(check, "_says_default", lambda: None):
            self.assertIsNone(check.sweep(self.tag, pids=lambda: [4001], kill=self.kill))
        self.assertEqual(self.sent, [])

    def test_the_call_shape_by_machine(self):
        for machine, n_args in (("arm64", 9), ("x86_64", 4)):
            fn = Stub()
            says = check._says_for(fn, machine)
            self.assertEqual(says(42, self.tag), 0)
            self.assertEqual(len(fn.argtypes), n_args, machine)
            self.assertEqual(len(fn.calls[0]), n_args, machine)
            self.assertEqual(fn.calls[0][:3], (42, b"file-read-data", 1))
            self.assertEqual(fn.calls[0][-1], self.tag.encode())
            if machine == "arm64":
                self.assertEqual(fn.calls[0][3:8], (0,) * 5)
        self.assertIsNone(check._says_for(Stub(), "ppc"))

    def test_the_sweep_runs_on_x86_64_alike(self):
        fn = Stub(ret=0)
        with mock.patch.object(check.platform, "machine", lambda: "x86_64"), \
                mock.patch.object(check, "_says_default",
                                  lambda: check._says_for(fn, check.platform.machine())):
            n = check.sweep(self.tag, pids=lambda: [5001], kill=self.kill)
        self.assertEqual(n, 0, "the stand-in answers 0 for `other`: nothing is the check's")
        self.assertTrue(fn.calls and all(len(c) == 4 for c in fn.calls))


if __name__ == "__main__":
    unittest.main()
