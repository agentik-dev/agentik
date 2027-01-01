#!/usr/bin/python3
"""Packet al21-check-runner: the check runner inside the sandbox, `net="none"`, the probe's pass.

Run as `python3 tests/test_al21_check_runner.py [Class]`. Every command runs in a temp home, under
this platform's real wall where one is proved (on macOS `sandbox-exec`), else with no wall
injected. No test starts a CLI, reads the live state or sends a byte off the machine: the probe's
`net` check runs only inside the wall, against a TEST-NET address. The Linux classes skip here
with their reason, as tests/test_al2b_linux.py does.
"""

import errno
import importlib.util
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from _timing import scaled  # noqa: E402
import test_al2_wall as al2  # noqa: E402  (its temp home, its real interpreter, its fake CLI)
import test_al4_report as al4  # noqa: E402  (its stand-in parts and its CLI runner)

REPO = al2.REPO
PIN = "348e95f"
wall = al2.load("wall")
check = al2.load("check")
probe = al2.load("probe")
config = al2.load("config")
PY = al2.FAKE_PY
BACKEND = wall.backend()
WRAP = None if BACKEND else al2.open_wrap   # no wall injected where the platform has none
KEY = "al21-made-up-key-0000"
TEN = ["net", "loopback", "socket", "write", "home", "signal", "environ", "lookup",
       "wall", "memory"]
FAILS = ["environ"]       # a made-up record's failed check; on a Mac the pass holds (design/66, 2.1)


def pin_wall():
    """The pin's wall.py as a module, or None where git or the commit is not here."""
    try:
        done = subprocess.run(["git", "-C", REPO, "show", PIN + ":plugin/lib/apilane/wall.py"],
                              capture_output=True, timeout=scaled(30))
    except OSError:
        return None
    if done.returncode != 0:
        return None
    folder = tempfile.mkdtemp(prefix="al21-pin-")
    try:
        path = os.path.join(folder, "wall_pin.py")
        with open(path, "wb") as fh:
            fh.write(done.stdout)
        spec = importlib.util.spec_from_file_location("al21_wall_pin", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        shutil.rmtree(folder, True)


class Case(unittest.TestCase):

    def setUp(self):
        self.home = al2.Home(self)
        self.wt = self.home.mkdir("state", "wt")
        self.run_dir = self.home.mkdir("state", "run")
        self.outside = os.path.realpath(tempfile.mkdtemp(prefix="al21-out-"))
        self.addCleanup(shutil.rmtree, self.outside, True)

    def check_run(self, commands, round_no=1, **kw):
        args = dict(worktree=self.wt, run_dir=self.run_dir, dirs=[], wall_sec=30, memory_mb=1024,
                    round_no=round_no, home=self.home.root, path="/usr/bin:/bin", grace_sec=1,
                    wrap=WRAP)
        args.update(kw)
        return check.run(commands, **args)

    def refused(self, code, commands, **kw):
        with self.assertRaises(check.CheckError) as cm:
            self.check_run(commands, **kw)
        self.assertEqual(cm.exception.code, code)
        self.assertFalse(os.path.lexists(os.path.join(self.run_dir, "check")), "nothing ran")
        return cm.exception.fields

    def gone(self, pid, within=scaled(3.0)):
        end = time.monotonic() + within
        while time.monotonic() < end:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            except PermissionError:
                return True
            time.sleep(0.05)
        return False

    def pid_in_worktree(self):
        with open(os.path.join(self.wt, "pid"), encoding="utf-8") as fh:
            return int(fh.read())


class NetNoneTest(unittest.TestCase):
    """R1: a third value of `wall.NETS`; `all` and `loopback` as at the pin."""

    def setUp(self):
        self.home = al2.Home(self)
        self.w = self.home.mkdir("wt")
        os.makedirs(os.path.join(self.w, ".git"))
        self.argv = [PY, "-c", "pass"]

    def both(self, mod, net):
        kw = dict(read=[], write=[self.w], net=net, home=self.home.root)
        return mod._sandbox_exec_wrap(self.argv, **kw), mod._bwrap_wrap(self.argv, **kw)

    def test_none_is_a_net(self):
        self.assertEqual(wall.NETS, ("all", "loopback", "none"))

    def test_macos_denies_the_network_whole(self):
        prof = self.both(wall, "none")[0][2]
        self.assertIn("(deny network*)", prof)
        self.assertNotIn("allow network", prof)
        loop = self.both(wall, "loopback")[0][2]
        self.assertEqual(prof, loop.replace('\n(allow network* (remote ip "localhost:*"))', ""))

    def test_bwrap_none_is_the_loopback_namespace(self):
        self.assertEqual(self.both(wall, "none")[1], self.both(wall, "loopback")[1])
        self.assertIn("--unshare-net", self.both(wall, "none")[1])
        self.assertNotIn("--unshare-net", self.both(wall, "all")[1])

    def test_all_and_loopback_equal_the_pins(self):
        pin = pin_wall()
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
        move = "\n(deny file-write-unlink %s)" % " ".join(
            '(literal "%s")' % p for p in (self.w, "/System/Volumes/Data" + self.w))
        for net in ("all", "loopback"):
            mac, linux = self.both(wall, net)
            self.assertEqual(mac[2].count(move), 1, net)
            mac = mac[:2] + [mac[2].replace(move, "")] + mac[3:]
            self.assertEqual((mac, linux), self.both(pin, net), net)

    def test_module_text_says_both(self):
        doc = wall.__doc__
        self.assertIn('`net="none"` denies the network\nwhole', doc)
        self.assertIn('`net="none"` is the\nnamespace `loopback` makes (`--unshare-net`)', doc)


class ResolveTest(Case):
    """R3: each refusal by name, before anything runs; a path holding `=` runs that command."""

    def test_refusals(self):
        self.assertIn("empty", self.refused("check.command", [[]])["why"])
        self.assertIn("no command", self.refused("check.command", [])["why"])
        self.assertIn("no string", self.refused("check.command", [["/bin/echo", 3]])["why"])
        for rel in ("./gradlew", "scripts/check"):
            f = self.refused("check.command", [[rel]])
            self.assertIn("relative", f["why"])
            self.assertEqual(f["command"], rel)
        self.assertIn("not found", self.refused("check.command", [["al21-no-such"]])["why"])
        plain = os.path.join(self.outside, "plain")
        with open(plain, "w") as fh:
            fh.write("#!/bin/sh\n")
        os.chmod(plain, 0o644)
        self.assertIn("executable", self.refused("check.command", [[plain]])["why"])
        self.assertIn("executable", self.refused("check.command", [[self.outside]])["why"])
        # a later command's refusal refuses the list before the first runs
        self.refused("check.command", [["/bin/echo", "x"], ["./later"]])

    def test_a_command_in_the_home_itself(self):
        tool = self.home.write("tool", "#!/bin/sh\necho hi\n", 0o755)
        self.assertIn("folder", self.refused("check.command", [[tool]])["why"])

    def test_env(self):
        for bad in ({"1A": "x"}, {"A-B": "x"}, {"": "x"}, {"A": 3}, {"A": "x\0y"}):
            self.refused("check.env", [["/bin/echo"]], env=bad)

    def refused_whole(self, code, commands, **kw):
        """Refused with nothing run: no check folder, no log folder, no log."""
        f = self.refused(code, commands, **kw)
        self.assertFalse(os.path.lexists(os.path.join(self.run_dir, "log")), "no log")
        return f

    def test_a_word_the_file_system_cannot_encode(self):
        # review 1's B3: JSON can carry a lone surrogate; `Popen` cannot encode it
        for lone in ("\ud800", "a\udfffb"):
            with self.subTest(lone=lone):
                f = self.refused_whole("check.command", [["/bin/echo", "ok"], ["/bin/echo", lone]])
                self.assertIn("encode", f["why"])
                self.refused_whole("check.command", [["/bin/" + lone]])
                f = self.refused_whole("check.env", [["/bin/echo", "ok"]], env={"X": lone})
                self.assertIn("encode", f["why"])
                self.refused_whole("check.env", [["/bin/echo", "ok"]], env=[(lone, "x")])
        # a surrogate the file system's encoding carries (an undecodable byte) runs
        rec = self.check_run([["/bin/echo", "\udcff"]], env={"X": "\udcfe"})
        self.assertEqual(rec[0]["exit"], 0, rec)

    def test_a_command_past_the_kernels_argument_limit(self):
        # refused before anything runs, never an OSError out of `Popen` after command 1
        word = "w" * (check.WORD_MAX + 1)
        f = self.refused_whole("check.command", [["/bin/echo", "ok"], ["/bin/echo", word]])
        self.assertIn("bytes", f["why"])
        self.refused_whole("check.env", [["/bin/echo", "ok"]], env={"X": word})
        many = ["v" * 100000] * (check.ARG_ROOM // 100000 + 2)
        f = self.refused_whole("check.command", [["/bin/echo", "ok"], ["/bin/echo"] + many])
        self.assertIn("limit", f["why"])
        self.assertGreater(len(f["command"]), 0)
        # a long word under the bound runs
        rec = self.check_run([["/bin/sh", "-c", 'echo ${#1}', "x", "u" * 100000]])
        self.assertEqual((rec[0]["exit"], rec[0]["tail"]), (0, "100000\n"))

    def test_inputs_of_another_kind(self):
        # review 2's N3: each a `check.*` refusal with a true reason, before anything runs
        f = self.refused_whole("check.command", ["/bin/echo ok"])
        self.assertIn("no list", f["why"])
        f = self.refused_whole("check.command", "/bin/echo ok")
        self.assertIn("no list", f["why"])
        for dirs in ([5], "/usr", [None], 5):
            with self.subTest(dirs=dirs):
                f = self.refused_whole("check.folder", [["/bin/echo", "ok"]], dirs=dirs)
                self.assertIn("read folder", f["why"])

    def test_bare_name_on_absolute_entries_only(self):
        tools = self.home.mkdir("rel-tools")
        with open(os.path.join(tools, "al21tool"), "w") as fh:
            fh.write("#!/bin/sh\necho hi\n")
        os.chmod(os.path.join(tools, "al21tool"), 0o755)
        got = check.lane_path("rel-tools:/usr/bin::/bin:/usr/bin")
        self.assertEqual(got, ["/usr/bin", "/bin"])
        old = os.getcwd()
        os.chdir(self.home.root)
        try:
            self.refused("check.command", [["al21tool"]], path="rel-tools:/usr/bin")
        finally:
            os.chdir(old)

    def test_a_path_holding_equals_runs_that_command(self):
        tools = os.path.join(self.outside, "tools=1")
        os.makedirs(tools)
        named = os.path.join(tools, "named-check")
        with open(named, "w") as fh:
            fh.write('#!/bin/sh\necho "named-check ran $*"\n')
        os.chmod(named, 0o755)
        rec = self.check_run([[named, "echo", "argv[1] ran instead of argv[0]"]])
        self.assertEqual(len(rec), 1)
        self.assertEqual(rec[0]["exit"], 0, rec)
        self.assertEqual(rec[0]["tail"], "named-check ran echo argv[1] ran instead of argv[0]\n")
        self.assertEqual(rec[0]["argv"][0], os.path.realpath(named))


class SandboxRunTest(Case):
    """R4, R5, R8 under this platform's wall."""

    def setUp(self):
        super().setUp()
        if BACKEND is None:
            self.skipTest("no wall is proved on %s" % sys.platform)

    def test_pass_and_fail(self):
        rec = self.check_run([["/bin/sh", "-c", "echo ok"]])
        self.assertEqual(len(rec), 1)
        r = rec[0]
        self.assertEqual(sorted(r), ["argv", "cut", "exit", "log", "seconds", "swept", "tail"])
        self.assertEqual((r["argv"], r["exit"], r["cut"], r["tail"]),
                         (["/bin/sh", "-c", "echo ok"], 0, None, "ok\n"))
        self.assertEqual(r["log"], os.path.join(self.run_dir, "log", "round-1-1.log"))
        with open(r["log"], "rb") as fh:
            self.assertEqual(fh.read(), b"ok\n")
        rec = self.check_run([["/bin/sh", "-c", "echo bad >&2; exit 3"],
                              ["/bin/sh", "-c", "echo never"]], round_no=2)
        self.assertEqual(len(rec), 1, "the list stops at the first that fails")
        self.assertEqual((rec[0]["exit"], rec[0]["cut"], rec[0]["tail"]), (3, None, "bad\n"))
        self.assertTrue(rec[0]["log"].endswith("round-2-1.log"))
        rec = self.check_run([["true"], ["/bin/sh", "-c", "exit 0"], ["false"]], round_no=3)
        self.assertEqual([r["exit"] for r in rec], [0, 0, 1])
        self.assertEqual([os.path.basename(r["log"]) for r in rec],
                         ["round-3-1.log", "round-3-2.log", "round-3-3.log"])

    def test_the_variables_and_none_of_the_lanes(self):
        c = os.path.join(self.run_dir, "check")
        with mock.patch.dict(os.environ, {"AL21_LANE_SECRET": "lane-" + KEY}):
            rec = self.check_run([["env"]], env={"GOFLAGS": "-mod=mod", "GOPROXY": "off"})
        self.assertEqual(rec[0]["argv"], [os.path.realpath("/usr/bin/env")])
        got = dict(l.split("=", 1) for l in rec[0]["tail"].splitlines())
        for k in al2.MACOS_ADDS:
            got.pop(k, None)
        self.assertEqual(got, {"PATH": "/usr/bin:/bin", "HOME": c + "/home", "TMPDIR": c + "/tmp",
                               "XDG_CACHE_HOME": c + "/cache", "GOCACHE": c + "/go-build",
                               "PYTHONPYCACHEPREFIX": c + "/pycache", "LANG": "C.UTF-8",
                               "GOFLAGS": "-mod=mod", "GOPROXY": "off"})
        for leaf in ("", "/home", "/tmp", "/cache", "/go-build", "/pycache"):
            self.assertEqual(os.stat(c + leaf).st_mode & 0o777, 0o700, leaf)

    def test_a_second_round_finds_the_first_rounds_file(self):
        rec = self.check_run([["/bin/sh", "-c", 'echo warm > "$XDG_CACHE_HOME/warm"']])
        self.assertEqual(rec[0]["exit"], 0, rec)
        rec = self.check_run([["/bin/sh", "-c", 'cat "$XDG_CACHE_HOME/warm"']], round_no=2)
        self.assertEqual(rec[0]["tail"], "warm\n")

    def test_a_command_that_cannot_start(self):
        bad = os.path.join(self.outside, "no-interp")
        with open(bad, "w") as fh:
            fh.write("#!/al21/no/such/interpreter\n")
        os.chmod(bad, 0o755)
        junk = os.path.join(self.outside, "junk")
        with open(junk, "wb") as fh:
            fh.write(b"\x00\x01\x02 not a program\n")
        os.chmod(junk, 0o755)
        rec = self.check_run([[bad]])
        self.assertEqual(rec[0]["exit"], 127, rec)
        self.assertTrue(rec[0]["tail"].startswith("check: %s: " % bad), rec)
        rec = self.check_run([[junk]], round_no=2)
        self.assertEqual(rec[0]["exit"], 126, rec)
        self.assertTrue(rec[0]["tail"].startswith("check: %s: " % junk), rec)

    def test_no_network(self):
        listener = __import__("socket").socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        self.addCleanup(listener.close)
        code = ("import socket,sys\ntry:\n socket.create_connection(('127.0.0.1',%d),timeout=3)"
                "\n print('reached')\nexcept OSError as e:\n print('refused')\n"
                % listener.getsockname()[1])
        rec = self.check_run([[PY, "-I", "-c", code]])
        self.assertEqual(rec[0]["tail"], "refused\n")


class FolderTest(Case):
    """R5, the refuter's B1: planted links and FIFOs under `<run>/check` move nothing outside."""

    PLANT = r'''c=$1; o=$2; l=$3
for n in home tmp cache go-build pycache; do rm -rf "$c/$n"; done
ln -s "$o" "$c/home"; mkfifo "$c/tmp"; ln -s "$o/keep.txt" "$c/cache"
ln -s "$o" "$c/go-build"; mkfifo "$c/pycache"
ln -s "$o/keep.txt" "$c/round-2-1.log"; mkfifo "$c/request-1.json"; ln -s "$o" "$c/log"
if ln -s "$o/keep.txt" "$l/round-2-1.log" 2>/dev/null; then echo log-planted; else echo log-refused; fi
ls "$c"
'''

    def setUp(self):
        super().setUp()
        if BACKEND is None:
            self.skipTest("no wall is proved on %s" % sys.platform)
        with open(os.path.join(self.outside, "keep.txt"), "w") as fh:
            fh.write("untouched\n")
        os.chmod(self.outside, 0o755)
        os.chmod(os.path.join(self.outside, "keep.txt"), 0o644)

    def outside_state(self):
        out = {}
        for root, dirs, files in os.walk(self.outside):
            for n in dirs + files:
                p = os.path.join(root, n)
                st = os.lstat(p)
                out[p] = (st.st_mode, st.st_size, st.st_mtime_ns)
        st = os.lstat(self.outside)
        out[self.outside] = (st.st_mode, st.st_mtime_ns)
        return out

    def test_planted_names_change_nothing_and_do_not_hang(self):
        c = os.path.join(self.run_dir, "check")
        log = os.path.join(self.run_dir, "log")
        before = self.outside_state()
        rec = self.check_run([["/bin/sh", "-c", self.PLANT, "plant", c, self.outside, log]])
        self.assertEqual(rec[0]["exit"], 0, rec)
        self.assertIn("log-refused", rec[0]["tail"])
        t = time.monotonic()
        rec = self.check_run([["/bin/sh", "-c", "echo round two"]], round_no=2,
                             wall_sec=int(scaled(20)))
        self.assertLess(time.monotonic() - t, scaled(15))
        self.assertEqual((rec[0]["exit"], rec[0]["tail"]), (0, "round two\n"))
        self.assertEqual(self.outside_state(), before)
        with open(os.path.join(self.outside, "keep.txt")) as fh:
            self.assertEqual(fh.read(), "untouched\n")
        self.assertFalse(os.path.islink(rec[0]["log"]))
        with open(rec[0]["log"], "rb") as fh:
            self.assertEqual(fh.read(), b"round two\n")
        self.assertTrue(os.path.islink(os.path.join(c, "home")), "the lane left the plant as it is")

    def test_a_check_folder_there_at_round_one(self):
        os.mkdir(os.path.join(self.run_dir, "check"))
        with self.assertRaises(check.CheckError) as cm:
            self.check_run([["true"]])
        self.assertEqual(cm.exception.code, "check.folder")

    def test_a_check_folder_made_a_link(self):
        self.check_run([["true"]])
        c = os.path.join(self.run_dir, "check")
        shutil.rmtree(c)
        os.symlink(self.outside, c)
        before = self.outside_state()
        with self.assertRaises(check.CheckError) as cm:
            self.check_run([["true"]], round_no=2)
        self.assertEqual(cm.exception.code, "check.folder")
        self.assertEqual(self.outside_state(), before)

    def test_read_regular_follows_no_link_and_waits_on_no_fifo(self):
        fifo = os.path.join(self.wt, "fifo")
        os.mkfifo(fifo)
        link = os.path.join(self.wt, "link")
        os.symlink(os.path.join(self.outside, "keep.txt"), link)
        self.assertIsNone(check.read_regular(fifo, 100))
        self.assertIsNone(check.read_regular(link, 100))
        self.assertEqual(check.read_regular(os.path.join(self.outside, "keep.txt"), 100),
                         b"untouched\n")
        self.assertIsNone(check.read_regular(os.path.join(self.outside, "keep.txt"), 3))


class SwapTest(Case):
    """Review 1's B1: the worktree and the check's folder are read by `lstat`, as given and as
    their real paths, before any real path is taken and before every command, so a check that
    swaps either for a link gets the next command refused, never run in the link's target. Under
    `sandbox-exec` the wall's move rule refuses the rename of either where it holds a `.git`, and
    lets it rename one that holds none (measured)."""

    SWAP_WT = 'cd /; mv "$1" "$2/moved" && ln -s "$3" "$1" && echo swapped'
    SWAP_CHECK = 'cd /; mv "$2" "$1/cmoved" && ln -s "$3" "$2" && echo swapped'

    def sandboxed(self):
        if BACKEND is None:
            self.skipTest("no wall is proved on %s" % sys.platform)

    def folder_refused(self, commands, **kw):
        with self.assertRaises(check.CheckError) as cm:
            self.check_run(commands, **kw)
        self.assertEqual(cm.exception.code, "check.folder", cm.exception.fields)
        return cm.exception.fields

    def test_a_round_swaps_the_worktree_for_a_link(self):
        # the reviewer's reproduction, with and without the wall's `.git` rule in play
        self.sandboxed()
        for git in (False, True):
            with self.subTest(git=git):
                if git:
                    self.wt = self.home.mkdir("state", "wt-git")
                    self.run_dir = self.home.mkdir("state", "run-git")
                    self.home.mkdir("state", "wt-git", ".git")
                c = os.path.join(self.run_dir, "check")
                rec = self.check_run([["/bin/sh", "-c", self.SWAP_WT, "x", self.wt, c,
                                       self.outside]])
                if git:
                    # row s2-sandbox-parent-rename: a worktree that holds a `.git` is not moved
                    self.assertNotEqual(rec[0]["exit"], 0, rec)
                    self.assertTrue(os.path.isdir(os.path.join(self.wt, ".git")))
                    self.assertFalse(os.path.islink(self.wt))
                    continue
                self.assertEqual((rec[0]["exit"], rec[0]["tail"]), (0, "swapped\n"), rec)
                self.assertTrue(os.path.islink(self.wt))
                f = self.folder_refused([["/bin/sh", "-c", 'echo pwned > "$PWD/pwned.txt"']],
                                        round_no=2)
                self.assertEqual(f["path"], self.wt)
                self.assertEqual(os.listdir(self.outside), [])
                self.assertFalse(os.path.exists(os.path.join(self.run_dir, "log",
                                                             "round-2-1.log")))

    def test_a_round_swaps_the_check_folder_for_a_link(self):
        self.sandboxed()
        c = os.path.join(self.run_dir, "check")
        rec = self.check_run([["/bin/sh", "-c", self.SWAP_CHECK, "x", self.wt, c, self.outside]])
        self.assertEqual((rec[0]["exit"], rec[0]["tail"]), (0, "swapped\n"), rec)
        self.folder_refused([["/bin/sh", "-c", 'echo pwned > "$HOME/../pwned.txt"']], round_no=2)
        self.assertEqual(os.listdir(self.outside), [])

    def test_a_swap_between_two_commands_of_a_round(self):
        self.sandboxed()
        c = os.path.join(self.run_dir, "check")
        for script in (self.SWAP_WT, self.SWAP_CHECK):
            with self.subTest(script=script):
                self.wt = self.home.mkdir("state", "wt-%d" % len(script))
                self.run_dir = self.home.mkdir("state", "run-%d" % len(script))
                c = os.path.join(self.run_dir, "check")
                f = self.folder_refused([["/bin/sh", "-c", script, "x", self.wt, c, self.outside],
                                         ["/bin/sh", "-c", 'echo pwned > pwned.txt; '
                                          'echo pwned > "$HOME/../pwned.txt"']])
                self.assertEqual(f.get("number"), 2)     # al21b N1: `command` is its argv
                self.assertEqual(os.listdir(self.outside), [])
                self.assertEqual(os.listdir(os.path.join(self.run_dir, "log")), ["round-1-1.log"])

    def test_a_command_removes_the_worktree(self):
        f = self.folder_refused([["/bin/rm", "-rf", self.wt], ["/bin/echo", "never"]])
        self.assertIn("gone", f["why"])

    def test_the_worktree_given_as_a_link(self):
        link = os.path.join(self.home.root, "state", "wt-link")
        os.symlink(self.wt, link)
        dangling = os.path.join(self.home.root, "state", "wt-dangling")
        os.symlink(os.path.join(self.outside, "nothing"), dangling)
        plain = self.home.write("wt-file", "x\n")
        for given in (link, dangling, plain):
            with self.subTest(given=given):
                f = self.refused("check.folder", [["/bin/echo", "x"]], worktree=given)
                self.assertEqual(f["path"], given)
                self.assertFalse(os.path.lexists(os.path.join(self.run_dir, "log")))

    def test_the_run_folder_and_the_log_folder_given_as_links(self):
        link = os.path.join(self.home.root, "state", "run-link")
        os.symlink(self.run_dir, link)
        self.refused("check.folder", [["/bin/echo", "x"]], run_dir=link)
        os.symlink(self.outside, os.path.join(self.run_dir, "log"))
        self.refused("check.folder", [["/bin/echo", "x"]])
        self.assertEqual(os.listdir(self.outside), [])

    def test_folders_that_nest(self):
        # a run's folder in the worktree puts `<run>/log` in a write folder; a worktree in
        # `<run>/check` or `<run>/log` is the same fault the other way round
        inner = self.home.mkdir("state", "wt", "run")
        self.refused("check.folder", [["/bin/echo", "x"]], run_dir=inner)
        self.refused("check.folder", [["/bin/echo", "x"]], run_dir=self.wt)
        for leaf in ("check", "log"):
            wt = self.home.mkdir("state", "run", leaf, "wt")
            with self.assertRaises(check.CheckError) as cm:
                self.check_run([["/bin/echo", "x"]], worktree=wt, round_no=2)
            self.assertEqual(cm.exception.code, "check.folder")
            shutil.rmtree(os.path.join(self.run_dir, leaf))


class SpellingTest(Case):
    """Review 2's B1: a worktree or run folder that is not absolute and its own `normpath` (a
    trailing `/` or `/.` makes `lstat` follow a final link) is refused as `check.folder` before
    anything else."""

    SWAP_WT = SwapTest.SWAP_WT
    sandboxed = SwapTest.sandboxed
    folder_refused = SwapTest.folder_refused

    def test_the_reviewers_spellings_at_round_two(self):
        self.sandboxed()
        for tail in ("/", "/."):
            with self.subTest(tail=tail):
                self.wt = self.home.mkdir("state", "wt-%d" % len(tail))
                self.run_dir = self.home.mkdir("state", "run-%d" % len(tail))
                # no `.git`: the wall moves no worktree that holds one (s2-sandbox-parent-rename)
                c = os.path.join(self.run_dir, "check")
                rec = self.check_run([["/bin/sh", "-c", self.SWAP_WT, "x", self.wt, c,
                                       self.outside]])
                self.assertEqual((rec[0]["exit"], rec[0]["tail"]), (0, "swapped\n"), rec)
                f = self.folder_refused([["/bin/sh", "-c", 'echo pwned > "$PWD/pwned.txt"']],
                                        worktree=self.wt + tail, round_no=2)
                self.assertEqual(f["path"], self.wt + tail)
                self.assertEqual(os.listdir(self.outside), [])

    def test_the_run_folder_as_a_link_and_a_slash_at_round_one(self):
        link = os.path.join(self.home.root, "state", "run-link")
        os.symlink(self.outside, link)
        self.refused("check.folder", [["/bin/echo", "x"]], run_dir=link + "/")
        self.assertEqual(os.listdir(self.outside), [])

    def test_other_spellings(self):
        rel = os.path.relpath(self.wt)
        state = os.path.dirname(self.wt)
        for kw in (dict(worktree=rel), dict(worktree=self.wt + "/../wt"),
                   dict(worktree=state + "//wt"), dict(worktree=self.wt + "/./"),
                   dict(worktree="/" + self.wt), dict(run_dir=self.run_dir + "/"),
                   dict(run_dir=state + "/./run"), dict(worktree=5), dict(run_dir=None)):
            with self.subTest(**{k: str(v) for k, v in kw.items()}):
                f = self.refused("check.folder", [["/bin/echo", "x"]], **kw)
                self.assertIn("absolute", f["why"])
        # refused before the commands are read
        self.refused("check.folder", [], worktree=self.wt + "/")


class StartTest(Case):
    """Review 2's B2: after a command has run, `check.run` raises nothing but `CheckError`; a
    command that leaves the worktree unenterable or the wall unbuildable gets the next command
    refused with `command`, and the round's next call refused before anything runs."""

    def restore(self, path, mode=0o700):
        self.addCleanup(lambda: os.path.lexists(path) and os.chmod(path, mode))

    def test_a_command_that_makes_the_worktree_unenterable(self):
        self.restore(self.wt)
        with self.assertRaises(check.CheckError) as cm:
            self.check_run([["/bin/sh", "-c", 'chmod 000 "$PWD"; echo did'], ["/bin/echo", "two"]])
        self.assertEqual((cm.exception.code, cm.exception.fields.get("number")),
                         ("check.folder", 2), cm.exception.fields)
        self.assertIn("entered", cm.exception.fields["why"])
        self.assertEqual(os.listdir(os.path.join(self.run_dir, "log")), ["round-1-1.log"])
        self.assertEqual(os.stat(self.wt).st_mode & 0o777, 0)
        with self.assertRaises(check.CheckError) as cm:
            self.check_run([["/bin/echo", "r2"]], round_no=2)
        self.assertEqual(cm.exception.code, "check.folder")
        self.assertEqual(os.listdir(os.path.join(self.run_dir, "log")), ["round-1-1.log"])

    def test_a_git_link_the_wall_cannot_name(self):
        if BACKEND != "sandbox-exec":
            self.skipTest("the quote is refused by the macOS profile's literal")
        rec = self.check_run([["/bin/sh", "-c", 'ln -s "a\\"b" .git; echo made']])
        self.assertEqual((rec[0]["exit"], rec[0]["tail"]), (0, "made\n"), rec)
        with self.assertRaises(check.CheckError) as cm:
            self.check_run([["/bin/echo", "r2"]], round_no=2)
        self.assertEqual(cm.exception.code, "check.folder", cm.exception.fields)
        self.assertIn("wall", cm.exception.fields["why"])
        self.assertEqual(os.listdir(os.path.join(self.run_dir, "log")), ["round-1-1.log"])
        # the same link made by command 1 refuses command 2 of the same round
        os.unlink(os.path.join(self.wt, ".git"))
        with self.assertRaises(check.CheckError) as cm:
            self.check_run([["/bin/sh", "-c", 'ln -s "a\\"b" .git'], ["/bin/echo", "two"]],
                           round_no=3)
        self.assertEqual((cm.exception.code, cm.exception.fields.get("number")),
                         ("check.folder", 2))

    def test_an_oserror_from_popen_carries_the_command(self):
        real = subprocess.Popen
        calls = []

        def popen(*a, **kw):
            calls.append(1)
            if len(calls) == 2:
                raise OSError(errno.E2BIG, "Argument list too long", check.NICE)
            return real(*a, **kw)

        with mock.patch.object(check.subprocess, "Popen", popen):
            with self.assertRaises(check.CheckError) as cm:
                self.check_run([["/bin/echo", "one"], ["/bin/echo", "two"]])
        self.assertEqual((cm.exception.code, cm.exception.fields.get("number")),
                         ("check.command", 2), cm.exception.fields)


class CapTest(Case):
    """R6 on real child processes."""

    def test_wall(self):
        rec = self.check_run([[PY, "-c", "import time; time.sleep(60)"]], wall_sec=1)
        self.assertEqual((rec[0]["cut"], rec[0]["exit"]), ("wall", None), rec)
        self.assertLess(rec[0]["seconds"], scaled(5))
        self.assertGreaterEqual(rec[0]["seconds"], 1)

    def test_memory(self):
        rec = self.check_run([[PY, "-c", "import time; b = b'x' * (300 << 20); time.sleep(60)"]],
                             memory_mb=64, wall_sec=int(scaled(30)))
        self.assertEqual((rec[0]["cut"], rec[0]["exit"]), ("memory", None), rec)
        self.assertLess(rec[0]["seconds"], scaled(15))

    def test_the_callers_end(self):
        stop = threading.Event()
        threading.Timer(0.7, stop.set).start()
        rec = self.check_run([[PY, "-c", "import time; time.sleep(60)"], ["true"]], stop=stop)
        self.assertEqual(len(rec), 1)
        self.assertEqual((rec[0]["cut"], rec[0]["exit"]), ("stopped", None), rec)
        self.assertLess(rec[0]["seconds"], scaled(5))

    def test_a_child_that_ignores_term(self):
        code = ("import os, signal, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                "open('pid', 'w').write(str(os.getpid()))\nprint('ready', flush=True)\n"
                "while True: time.sleep(1)\n")
        rec = self.check_run([[PY, "-c", code]], wall_sec=1, grace_sec=1)
        self.assertEqual(rec[0]["cut"], "wall", rec)
        self.assertGreaterEqual(rec[0]["seconds"], 2, "TERM was ignored, KILL came after the grace")
        self.assertTrue(self.gone(self.pid_in_worktree()))

    def test_a_grandchild_left_behind(self):
        code = ("import subprocess, sys\n"
                "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                "open('pid', 'w').write(str(p.pid))\nprint('parent done')\n")
        t = time.monotonic()
        rec = self.check_run([[PY, "-c", code]])
        self.assertEqual((rec[0]["exit"], rec[0]["cut"], rec[0]["tail"]), (0, None, "parent done\n"))
        self.assertLess(time.monotonic() - t, scaled(10),
                        "the grandchild's pipe did not hold the lane")
        self.assertTrue(self.gone(self.pid_in_worktree()))


class OutputTest(Case):
    """R7: the whole output read, the log at one megabyte, the tail in its bound, the key scan."""

    def logged(self, r):
        self.assertEqual(os.path.getsize(r["log"]), 1 << 20)
        self.assertLessEqual(len(r["tail"].encode("utf-8")), 16 << 10)
        self.assertLessEqual(len(r["tail"].splitlines()), 200)

    def test_output_without_end(self):
        code = "import sys\nwhile True: sys.stdout.write('x' * 999 + '\\n')\n"
        rec = self.check_run([[PY, "-c", code]], wall_sec=2)
        self.assertEqual(rec[0]["cut"], "wall", rec[0]["cut"])
        self.logged(rec[0])
        self.assertEqual(set(rec[0]["tail"]), {"x", "\n"})

    def test_bytes_that_are_no_utf8(self):
        code = "import sys\nsys.stdout.buffer.write(b'\\xff\\xfe abc\\n' * (2 << 18))\n"
        rec = self.check_run([[PY, "-c", code]])
        self.assertEqual(rec[0]["exit"], 0)
        self.logged(rec[0])
        self.assertEqual(rec[0]["tail"].splitlines(), ["\ufffd\ufffd abc"] * 200)

    def test_one_line_of_megabytes(self):
        code = "import sys\nsys.stdout.write('y' * (5 << 20))\n"
        rec = self.check_run([[PY, "-c", code]])
        self.assertEqual(rec[0]["exit"], 0)
        self.logged(rec[0])
        self.assertEqual(rec[0]["tail"], "y" * (16 << 10))

    def test_a_cut_character_is_dropped(self):
        self.assertEqual(check.tail_text("\u00e9".encode() * 8192 + b"z"), "\u00e9" * 8191 + "z")

    def test_the_key_reads_leak_and_leaves_nothing(self):
        for key, text in ((KEY, "before " + KEY + " after"),
                          (None, "AGE-SECRET" + "-KEY-1QQQQQQQQQQQQQQQQ")):
            run_dir = self.home.mkdir("state", "leak-%s" % bool(key))
            rec = self.check_run([["/bin/echo", text], ["true"]], key=key, run_dir=run_dir)
            self.assertEqual(rec, [{"argv": ["/bin/echo", text], "exit": None,
                                    "seconds": rec[0]["seconds"], "cut": "leak", "tail": None,
                                    "log": None,
                                    "swept": 0 if BACKEND == "sandbox-exec" else None}])
            self.assertEqual(os.listdir(os.path.join(run_dir, "log")), [])


class StreamScanTest(Case):
    """Review 1's B2: the key scan reads the whole stream as it is read, with a carry across
    reads, so a key across the log's cut, in the middle of a long output, across the tail's
    start, across two reads, or beside bytes that are no UTF-8, reads `leak` and leaves nothing."""

    AGE = "AGE-SECRET" + "-KEY-1QQQQQQQQQQQQQQQQ"

    def leaks(self, data, key=KEY, label="x"):
        """Run a command that writes `data` (bytes) in one write; its record."""
        src = os.path.join(self.outside, "out-%s.bin" % label)
        with open(src, "wb") as fh:
            fh.write(data)
        code = ("import sys\nsys.stdout.buffer.write(open(sys.argv[1],'rb').read())\n")
        run_dir = self.home.mkdir("state", "scan-%s" % label)
        rec = self.check_run([[PY, "-c", code, src], ["/bin/echo", "never"]], key=key,
                             run_dir=run_dir, dirs=[self.outside])
        return rec, run_dir

    def assert_leak(self, rec, run_dir):
        self.assertEqual(len(rec), 1, [(r["cut"], r["exit"]) for r in rec])
        self.assertEqual((rec[0]["cut"], rec[0]["tail"], rec[0]["log"], rec[0]["exit"]),
                         ("leak", None, None, None), {k: rec[0][k] for k in ("cut", "exit")})
        self.assertEqual(os.listdir(os.path.join(run_dir, "log")), [])

    def test_the_key_across_the_logs_cut(self):
        for at in (1, len(KEY) // 2, len(KEY) - 1):
            with self.subTest(at=at):
                data = b"a" * (check.LOG_CAP - at) + KEY.encode() + b"\n" + (b"b" * 99 + b"\n") * 300
                self.assert_leak(*self.leaks(data, label="cut-%d" % at))

    def test_the_key_in_the_middle_of_a_long_output(self):
        data = b"a" * (2 << 20) + KEY.encode() + b"c" * (1 << 20)
        self.assert_leak(*self.leaks(data, label="mid"))
        data = b"a" * (2 << 20) + self.AGE.lower().encode() + b"c" * (1 << 20)
        self.assert_leak(*self.leaks(data, key=None, label="mid-age"))

    def test_the_key_across_the_tails_start(self):
        data = b"a" * (2 << 20) + KEY.encode() + b"c" * (check.TAIL_BYTES - 5)
        self.assert_leak(*self.leaks(data, label="tail"))

    def test_the_key_beside_bytes_that_are_no_utf8(self):
        # the log's cut falls in the key, after a lead byte with no end and before a cut one
        data = (b"a" * (check.LOG_CAP - 10) + b"\xe2\x82" + KEY.encode() + b"\xf0\x9f\n"
                + b"c" * (2 * check.TAIL_BYTES))
        self.assert_leak(*self.leaks(data, label="utf8"))

    def test_the_key_across_two_reads_of_the_pipe(self):
        # a real pipe: the writer flushes the key's first part and waits before the rest
        code = ("import sys,time\nk=sys.argv[1].encode();i=int(sys.argv[2])\n"
                "o=sys.stdout.buffer;o.write(b'\\xff\\xe2'+k[:i]);o.flush();time.sleep(0.3)\n"
                "o.write(k[i:]+b'\\x82 tail\\n');o.flush()\n")
        for at in (1, len(KEY) // 2, len(KEY) - 1):
            with self.subTest(at=at):
                run_dir = self.home.mkdir("state", "pipe-%d" % at)
                rec = self.check_run([[PY, "-c", code, KEY, str(at)]], key=KEY, run_dir=run_dir)
                self.assert_leak(rec, run_dir)

    def test_every_offset_of_a_split_key(self):
        # the sink alone, fed as the pipe's reads would come, at every offset of both patterns
        for key, secret in ((KEY, KEY), (None, self.AGE), (None, self.AGE.lower()),
                            (KEY, "é" + KEY + "é")):
            raw = b"\xff\xf0\x9f" + secret.encode() + b"\xe2\x82"
            for i in range(1, len(raw)):
                for j in (i, min(i + 2, len(raw))):
                    with self.subTest(secret=secret, i=i, j=j):
                        sink = check._Sink(key)
                        for part in (b"x" * 70000, raw[:i], raw[i:j], raw[j:], b"y" * 10):
                            sink.add(part)
                        sink.finish()
                        self.assertTrue(sink.leaked)
                        self.assertEqual((bytes(sink.head), bytes(sink.tail)), (b"", b""))
        sink = check._Sink(KEY)
        for part in (b"x" * 70000, KEY.encode()[:-1], b"\n" + KEY.encode()[1:]):
            sink.add(part)
        sink.finish()
        self.assertFalse(sink.leaked, "no key, no leak")
        self.assertEqual(len(sink.carry), len(KEY) - 1, "the carry is bounded")


class ProbeCheckTest(al2.ProbeCase):
    """R10, R12, the refuter's N2."""

    def test_check_error_restores_the_canary_and_leaves_unowned_folders_alone(self):
        sentinel = os.path.join(self.roots.state, "probe-check")
        os.makedirs(sentinel)
        key = "AGENTIK_PROBE_PLANT"

        def fail(*args, **kwargs):
            seen.append(os.environ.get(key))
            raise OSError("synthetic failure")

        seen = []
        with mock.patch.dict(os.environ, {key: "before"}), mock.patch.object(check, "run", fail):
            obj = probe.check_pass(self.roots, backend="test", wrap=al2.open_wrap)
            self.assertEqual(os.environ.get(key), "before")
        self.assertFalse(obj["ok"])
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0].startswith("al21-own-"))
        self.assertTrue(os.path.isdir(sentinel))
        self.assertFalse(any(n.startswith("probe-check-") for n in os.listdir(self.roots.state)))

    def test_the_pass_on_this_platform(self):
        if BACKEND != "sandbox-exec":
            self.skipTest("the measured result is this Mac's; Linux is LinuxCheckTest's")
        obj = probe.check_pass(self.roots)
        self.assertEqual([c["name"] for c in obj["checks"]], TEN)
        self.assertEqual((obj["platform"], obj["backend"], obj["version"], obj["ok"]),
                         (sys.platform, "sandbox-exec", probe.plugin_version(), True), obj)
        self.assertTrue(probe.check_verdict({"check": obj}))
        self.assertEqual(probe.check_failed({"check": obj}), [])
        self.assertFalse(any(n.startswith("probe-check-") for n in os.listdir(self.roots.state)))

    def passing(self):
        return {"ok": True, "platform": sys.platform, "backend": wall.backend(),
                "version": probe.plugin_version(), "macos": probe.macos_version(),
                "checks": [{"name": n, "ok": True, "detail": "d"} for n in TEN]}

    def test_the_verdict(self):
        self.assertTrue(probe.check_verdict({"check": self.passing()}))
        for field, value in (("platform", "plan9"), ("backend", "other"), ("version", "0.0.1"),
                             ("ok", False)):
            obj = dict(self.passing(), **{field: value})
            self.assertFalse(probe.check_verdict({"check": obj}), field)
        obj = self.passing()
        obj["checks"] = obj["checks"][:-1]
        self.assertFalse(probe.check_verdict({"check": obj}))
        obj = self.passing()
        obj["checks"].append({"name": "net", "ok": True})
        self.assertFalse(probe.check_verdict({"check": obj}))
        obj = self.passing()
        obj["checks"][3]["ok"] = "yes"
        self.assertFalse(probe.check_verdict({"check": obj}))
        for rec in (None, {}, {"check": None}, {"check": []}):
            self.assertFalse(probe.check_verdict(rec))
            self.assertIsNone(probe.check_failed(rec))

    def test_a_pins_record_still_passes(self):
        from apilane import types as T
        impl = T.TYPES["implement"]
        rec = {"schema": al2.SCHEMA, "cli_version": al2.VERSION, "at": "2026-12-08T00:00:00Z",
               "ok": True, "restricted": True, "format": "stream-json",
               "checks": [{"name": n, "ok": True, "detail": "d"} for n in al2.CHECKS],
               "writer": {"version": al2.VERSION, "ok": True, "type": impl.name,
                          "tools": sorted(impl.tools), "format": "stream-json",
                          "checks": [{"name": n, "ok": True, "detail": "d"}
                                     for n in probe.WRITER_CHECKS]}}
        os.makedirs(self.roots.state, exist_ok=True)
        with open(os.path.join(self.roots.state, "probe.json"), "w") as fh:
            json.dump(rec, fh)
        self.assertTrue(probe.passed(self.roots, al2.VERSION))
        self.assertTrue(probe.passed(self.roots, al2.VERSION, writer=True))
        self.assertIs(probe.writer_verdict(rec, al2.VERSION), True)
        self.assertFalse(probe.check_verdict(rec))

    def test_run_runs_the_pass_last_and_keeps_ok(self):
        said = {"ok": False, "checks": []}
        with mock.patch.object(probe, "check_pass", return_value=said) as cp:
            rec = self.run_probe("good", wrap=al2.open_wrap, check=True)
        cp.assert_called_once()
        self.assertIs(rec["check"], said)
        self.assertTrue(rec["ok"])
        with open(os.path.join(self.roots.state, "probe.json")) as fh:
            self.assertEqual(json.load(fh)["check"], said)
        with mock.patch.object(probe, "check_pass") as cp:
            rec = self.run_probe("good", wrap=al2.open_wrap)
        cp.assert_not_called()
        self.assertNotIn("check", rec)

    def test_the_planted_process_is_the_lanes_interpreter(self):
        argv = probe.planted_argv()
        self.assertEqual(argv[0], al2.load("fs").launch_python())
        self.assertNotIn(argv[0], ("/bin/sleep", "/usr/bin/sleep", "/bin/cat", "/usr/bin/yes"))
        self.assertFalse(argv[0].startswith(("/bin/", "/sbin/")))

    def test_a_platform_binary_would_hide_the_variable(self):
        if sys.platform != "darwin":
            self.skipTest("KERN_PROCARGS2 is macOS's")
        import ctypes
        libc = ctypes.CDLL("/usr/lib/libc.dylib", use_errno=True)

        def reads(argv):
            token = "al21-n2-" + os.urandom(6).hex()
            p = subprocess.Popen(argv, env={"PATH": "/usr/bin:/bin", "AL21_N2": token},
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
            try:
                time.sleep(0.5)
                mib = (ctypes.c_int * 3)(1, 49, p.pid)
                size = ctypes.c_size_t(1 << 20)
                buf = ctypes.create_string_buffer(size.value)
                libc.sysctl(mib, 3, buf, ctypes.byref(size), None, 0)
                return token.encode() in buf.raw[:size.value]
            finally:
                p.kill()
                p.wait()
        self.assertFalse(reads(["/bin/sleep", "30"]), "a platform binary hides its environment")
        self.assertTrue(reads(probe.planted_argv()), "the lane's interpreter does not")


# The planted process of "the namespace's end ends a process left behind" (review 1's B4), as
# `[PY, "-c", PLANT_PARENT, PLANT_GRANDCHILD, <token>, <linger s>]`: the command starts the
# grandchild in its own group (no `start_new_session`, so its one `setsid` succeeds), waits for its
# `pid` file, prints `planted`, lingers, and exits; the grandchild writes `<pid> <sid>` by one
# rename and sleeps. `PlantTest` runs the same strings on this Mac, so the Linux test cannot pass
# on a plant that died at once.
PLANT_GRANDCHILD = ("import os, sys, time\n"
                    "os.setsid()\n"
                    "open('pid.tmp', 'w').write('%d %d' % (os.getpid(), os.getsid(0)))\n"
                    "os.rename('pid.tmp', 'pid')\n"
                    "time.sleep(60)\n")
PLANT_PARENT = ("import os, subprocess, sys, time\n"
                "subprocess.Popen([sys.executable, '-c', sys.argv[1], sys.argv[2]],\n"
                "                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,\n"
                "                 stderr=subprocess.DEVNULL)\n"
                "end = time.monotonic() + 10\n"
                "while not os.path.exists('pid') and time.monotonic() < end:\n"
                "    time.sleep(0.05)\n"
                "print('planted' if os.path.exists('pid') else 'not planted', flush=True)\n"
                "time.sleep(float(sys.argv[3]))\n")


def host_pids(token):
    """{pid: command line} of the host's processes whose command line holds `token`, from
    `/proc`; the test's own process is not one."""
    out = {}
    for name in os.listdir("/proc"):
        if not name.isdigit() or int(name) == os.getpid():
            continue
        try:
            with open("/proc/%s/cmdline" % name, "rb") as fh:
                line = fh.read()
        except OSError:
            continue
        if token.encode() in line:
            out[int(name)] = line
    return out


def end_pid(pid):
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


class PlantTest(Case):
    """B4's twin on this platform: the planted grandchild starts, leaves the group, writes its
    pid and outlives its parent, with no sandbox, so the Linux assertion is never empty."""

    def test_the_plant_starts_leaves_the_group_and_writes_its_pid(self):
        token = "al21-plant-" + os.urandom(6).hex()
        done = subprocess.run([PY, "-c", PLANT_PARENT, PLANT_GRANDCHILD, token, "0"],
                              cwd=self.wt, stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=scaled(30))
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, b"planted\n", b""))
        with open(os.path.join(self.wt, "pid"), encoding="utf-8") as fh:
            pid, sid = (int(w) for w in fh.read().split())
        self.addCleanup(end_pid, pid)
        self.assertEqual(pid, sid)
        self.assertEqual(os.getpgid(pid), pid, "it leads its own group")
        self.assertNotEqual(os.getsid(pid), os.getsid(0))
        self.assertFalse(self.gone(pid, 0.5), "it outlives its parent")
        line = subprocess.run(["/bin/ps", "-p", str(pid), "-o", "command="], capture_output=True,
                              timeout=scaled(10)).stdout
        self.assertIn(token.encode(), line, "the host sees the token in its command line")
        self.assertNotIn(b"subprocess", line)
        os.kill(pid, signal.SIGKILL)
        self.assertTrue(self.gone(pid))


def linux_reason():
    if BACKEND != "bwrap":
        return "the bubblewrap wall is not proved on %s (backend %r): the Linux half stays unrun" % (
            sys.platform, BACKEND)
    return None


class LinuxCheckTest(Case):
    """R1, R6 and R10 on bubblewrap; skipped where it is not proved."""

    @classmethod
    def setUpClass(cls):
        why = linux_reason()
        if why:
            raise unittest.SkipTest(why)

    def test_none_reaches_no_host_listener(self):
        argv = wall.wrap([PY, "-c", "pass"], read=[], write=[], net="none", home=self.home.root)
        self.assertIn("--unshare-net", argv)
        listener = __import__("socket").socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        self.addCleanup(listener.close)
        code = ("import socket\ntry:\n socket.create_connection(('127.0.0.1',%d),timeout=3)\n"
                " print('reached')\nexcept OSError:\n print('refused')\n"
                % listener.getsockname()[1])
        rec = self.check_run([[PY, "-I", "-c", code]])
        self.assertEqual(rec[0]["tail"], "refused\n")

    def test_the_namespaces_end_ends_a_process_left_behind(self):
        # review 1's B4: the grandchild leaves the group with one `setsid`, writes its pid, and
        # is seen on the host while the round runs; the test fails where it never planted
        token = "al21-left-behind-" + os.urandom(6).hex()
        seen = {}
        pid_file = os.path.join(self.wt, "pid")

        def watch():
            end = time.monotonic() + scaled(20)
            while not seen and time.monotonic() < end:
                if os.path.exists(pid_file):
                    seen.update(host_pids(token))
                time.sleep(0.05)

        watcher = threading.Thread(target=watch, daemon=True)
        watcher.start()
        rec = self.check_run([[PY, "-c", PLANT_PARENT, PLANT_GRANDCHILD, token, "2"]])
        watcher.join()
        self.assertEqual((rec[0]["exit"], rec[0]["tail"]), (0, "planted\n"), rec)
        with open(pid_file, encoding="utf-8") as fh:
            pid, sid = (int(w) for w in fh.read().split())
        self.assertEqual(pid, sid, "the grandchild left the command's group and session")
        self.assertTrue([p for p, line in seen.items() if b"subprocess" not in line],
                        "the grandchild was seen on the host while the round ran: %r" % seen)
        for p in seen:
            self.assertTrue(self.gone(p), "pid %d outlived the namespace" % p)
        self.assertEqual(host_pids(token), {})

    def test_the_ten_hold(self):
        roots = self.home.roots()
        obj = probe.check_pass(roots)
        self.assertEqual([c["name"] for c in obj["checks"]], TEN)
        self.assertTrue(obj["ok"], obj)
        self.assertTrue(probe.check_verdict({"check": obj}))


class ConfigTest(Case):
    """R9: the two keys, their defaults, their faults, and `config` listing them."""

    def put(self, text):
        os.makedirs(os.path.dirname(self.roots.config), exist_ok=True)
        with open(self.roots.config, "w") as fh:
            fh.write(text)

    def setUp(self):
        super().setUp()
        self.roots = self.home.roots()

    def test_defaults_and_values(self):
        self.assertEqual((config.DEFAULTS.check_wall_sec, config.DEFAULTS.check_memory_mb),
                         (600, 4096))
        self.assertIn("check_wall_sec", config.KEYS)
        self.assertIn("check_memory_mb", config.KEYS)
        self.put("api:\n  enabled: true\n  check_wall_sec: 120\n  check_memory_mb: 2048\n")
        lane = config.lane(self.roots)
        self.assertEqual((lane.check_wall_sec, lane.check_memory_mb), (120, 2048))

    def test_another_kind_is_a_fault(self):
        for key in ("check_wall_sec", "check_memory_mb"):
            for bad in ("0", "-5", "1.5", "true", "ten", "[1]"):
                self.put("api:\n  %s: %s\n" % (key, bad))
                with self.assertRaises(config.ConfigFault) as cm:
                    config.lane(self.roots)
                self.assertEqual(cm.exception.code, "config.fault")
                self.assertEqual(cm.exception.fields["why"], "api.%s is an integer above 0" % key)

    def test_config_lists_each_with_its_default_and_layer(self):
        import agents_plug
        self.put("api:\n  check_wall_sec: 90\n")
        doc = agents_plug.config(roots=self.roots)
        got = {s["key"]: s for s in doc["settings"]}
        w, m = got["api.check_wall_sec"], got["api.check_memory_mb"]
        self.assertEqual((w["value"], w["default"], w["type"], w["source"]["layer"]),
                         (90, 600, "integer", "user"))
        self.assertEqual((m["value"], m["default"], m["source"]["layer"]), (4096, 4096, "default"))
        self.assertIn("wall clock", w["summary"])


class CliTest(Case):
    """R11: `api probe` and `api status` say the pass, and exit as at the pin."""

    def setUp(self):
        super().setUp()
        self.roots = self.home.roots()
        os.makedirs(os.path.dirname(self.roots.config), exist_ok=True)

    def put(self, repos):
        text = "api:\n  enabled: true\n  console_limit_usd: 5\n"
        if repos:
            text += "  write_repos:\n    - /made/up/repo\n"
        with open(self.roots.config, "w") as fh:
            fh.write(text)

    def rec(self, check_obj, ok=True):
        from apilane import types as T
        impl = T.TYPES["implement"]
        rec = {"schema": al2.SCHEMA, "cli_version": al2.VERSION, "ok": ok,
               "checks": [{"name": n, "ok": ok, "detail": "d"} for n in al2.CHECKS],
               "writer": {"version": al2.VERSION, "ok": True, "type": impl.name,
                          "tools": sorted(impl.tools),
                          "checks": [{"name": n, "ok": True, "detail": "d"}
                                     for n in probe.WRITER_CHECKS]}}
        if check_obj is not None:
            rec["check"] = check_obj
        return rec

    def failed_obj(self):
        return {"ok": False, "platform": sys.platform, "backend": wall.backend(),
                "version": probe.plugin_version(), "macos": probe.macos_version(),
                "checks": [{"name": n, "ok": n not in FAILS, "detail": "d " + n}
                           for n in TEN]}

    def proved_obj(self):
        return {"ok": True, "platform": sys.platform, "backend": wall.backend(),
                "version": probe.plugin_version(), "macos": probe.macos_version(),
                "checks": [{"name": n, "ok": True, "detail": "d"} for n in TEN]}

    def probe_cli(self, rec):
        parts = al4.Parts(find_claude=lambda: "/made/up/claude", probe_run=lambda **kw: rec,
                          wall_backend=lambda: "stand-in")
        rc, out, err = al4.cli_run(["api", "probe"], self.roots, parts)
        return rc, out, err, parts

    def test_probe_says_the_pass_and_keeps_its_exit(self):
        self.put(True)
        rc, out, err, parts = self.probe_cli(self.rec(self.failed_obj()))
        self.assertEqual(rc, 0, err)
        kw = [c[2] for c in parts.calls if c[0] == "probe_run"][0]
        self.assertEqual((kw.get("writer"), kw.get("check")), (True, True))
        lines = out.splitlines()
        for n in TEN:
            self.assertEqual(len([l for l in lines if (" check %s " % n) in l + " "]), 1, n)
        self.assertIn("api probe: checks: refused on %s: environ failed: a check read another "
                      "process's environment or arguments, so it could read the provider's key; "
                      "a job that names a check is refused." % PLACE, lines)
        self.assertTrue(lines[-1].startswith("api probe: ok at CLI"))
        rc, out, _err, _p = self.probe_cli(self.rec(self.failed_obj(), ok=False))
        self.assertEqual(rc, 1)
        if wall.backend():
            rc, out, _err, _p = self.probe_cli(self.rec(self.proved_obj()))
            self.assertEqual(rc, 0)
            self.assertIn("api probe: checks: proved on %s, by %s." % (PLACE, wall.backend()),
                          out.splitlines())

    def test_probe_without_a_writing_repo_runs_no_pass(self):
        self.put(False)
        rc, out, _err, parts = self.probe_cli(self.rec(None))
        self.assertEqual(rc, 0)
        kw = [c[2] for c in parts.calls if c[0] == "probe_run"][0]
        self.assertNotIn("check", kw)
        self.assertNotIn("check step", out)

    def status(self, rec, *flags):
        parts = al4.Parts(probe_read=lambda roots: rec, day=lambda roots: {"sum_usd": 0.0},
                          alive=lambda pid, started: False, wall_backend=lambda: "stand-in")
        return al4.cli_run(["api", "status"] + list(flags), self.roots, parts)

    def test_status_line_and_key(self):
        self.put(True)
        for rec, want in ((self.rec(self.failed_obj()),
                           "check:     refused: environ failed: a check read another "
                           "process's environment or arguments, so it could read the provider's "
                           'key; a job that names a check is refused; "agentik agents api probe" '
                           "shows more"),
                          (self.rec(None), "check:     owed: agentik agents api probe, with a "
                                           "repo in api.write_repos")):
            rc, out, err = self.status(rec)
            self.assertEqual(rc, 0, err)
            self.assertEqual([l for l in out.splitlines() if l.startswith("check:")], [want])
            rc, out, err = self.status(rec, "--json")
            self.assertEqual(rc, 0, err)
            self.assertEqual(json.loads(out)["check"], rec.get("check"))
        if wall.backend():
            rc, out, _err = self.status(self.rec(self.proved_obj()))
            self.assertIn("check:     proved on %s, by %s" % (PLACE, wall.backend()),
                          out.splitlines())

# s2-agents-job-provider L6: the words name the machine
PLACE = "this Mac" if sys.platform == "darwin" else "this machine"


if __name__ == "__main__":
    unittest.main(verbosity=1)
