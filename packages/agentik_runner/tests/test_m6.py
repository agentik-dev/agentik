"""The fixes and tests ruled to M6 (brief M6 of r1-runner-core), each its own commit: a fix's
test red at the commit before it, a test-only ruling's red under a break never committed."""

import io
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from pathlib import Path

from agentik_runner import claude_args, land, launch, process


class FakeChild:
    """A child whose `wait` returns at the wait numbered `exits_at` (0 the first) and times
    out at every other; each call is kept in order."""

    pid = 4242

    def __init__(self, exits_at=None):
        self.calls = []
        self.exits_at = exits_at

    def wait(self, timeout=None):
        self.calls.append(("wait", timeout))
        if self.exits_at == sum(1 for c in self.calls if c[0] == "wait") - 1:
            return 0
        raise subprocess.TimeoutExpired("child", timeout)

    def terminate(self):
        self.calls.append(("terminate",))

    def kill(self):
        self.calls.append(("kill",))


class SettleGrace(unittest.TestCase):
    """M6-R1 (M5-N1): a cut gives the child a second before any push."""

    def test_the_first_act_is_a_one_second_wait(self):
        child = FakeChild(exits_at=1)
        land.settle(child)
        self.assertEqual(child.calls, [("wait", 1), ("terminate",), ("wait", 1)])

    def test_a_child_gone_inside_the_grace_gets_no_signal(self):
        child = FakeChild(exits_at=0)
        land.settle(child)
        self.assertEqual(child.calls, [("wait", 1)])


class SettleBound(unittest.TestCase):
    """M6-R2 (F14): the wait after the kill is bounded at 2 s, then one note and a return."""

    def test_a_child_that_never_exits_is_left_after_the_kill(self):
        child = FakeChild()
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            land.settle(child)
        self.assertEqual(child.calls, [("wait", 1), ("terminate",), ("wait", 1), ("kill",),
                                       ("wait", 2)])
        self.assertNotIn(("wait", None), child.calls)
        self.assertEqual(err.getvalue(), "land-step: cut: pid 4242 still runs 2 s after its "
                                         "kill; not waited for\n")

    def test_a_child_gone_after_the_kill_writes_no_note(self):
        child = FakeChild(exits_at=2)
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            land.settle(child)
        self.assertEqual(child.calls, [("wait", 1), ("terminate",), ("wait", 1), ("kill",),
                                       ("wait", 2)])
        self.assertEqual(err.getvalue(), "")


class Makefiles(unittest.TestCase):
    """M6-R3 (F10): `stamps()` reads the makefile make reads, as `has_target` does, and a
    variable assignment is no target."""

    def tree(self, files):
        d = tempfile.mkdtemp(prefix="m6-make-")
        self.addCleanup(shutil.rmtree, d)
        for name, text in files.items():
            with open(os.path.join(d, name), "w") as fh:
                fh.write(text)
        return d

    def test_a_gnumakefile_s_stamp_target_stamps(self):
        self.assertTrue(land.stamps(self.tree({"GNUmakefile": "stamp:\n\techo hi\n"})))

    def test_the_makefile_make_reads_first_decides(self):
        tree = self.tree({"GNUmakefile": "check:\n", "Makefile": "stamp:\n"})
        self.assertFalse(land.stamps(tree))

    def test_an_assignment_is_no_target(self):
        for line in ("stamp:=x", "stamp::=x", "stamp:::=x", "stamp ?= x", "stamp = x",
                     "stamp := x"):
            with self.subTest(line=line):
                tree = self.tree({"Makefile": line + "\n"})
                self.assertFalse(land.has_target(tree, "stamp", rules_only=True))
                self.assertFalse(land.stamps(tree))

    def test_an_assignment_is_still_a_target_for_every_other_caller(self):
        """M6-R3b (B2): the assignment rule is the stamp's alone; the hygiene road and
        session's publish read `hygiene:=x` as a target, as at the core's main."""
        for line in ("hygiene:=x", "hygiene::=x", "hygiene:::=x"):
            with self.subTest(line=line):
                tree = self.tree({"Makefile": ".PHONY: check hygiene\n" + line + "\n"})
                self.assertTrue(land.has_target(tree, "hygiene"))
                self.assertFalse(land.has_target(tree, "hygiene", rules_only=True))

    def test_a_rule_is_a_target(self):
        for line in ("stamp:", "stamp: dep", "stamp:dep", "stamp:: dep"):
            with self.subTest(line=line):
                tree = self.tree({"Makefile": line + "\n"})
                self.assertTrue(land.has_target(tree, "stamp"))
                self.assertTrue(land.stamps(tree))


class FindCheckout(unittest.TestCase):
    """M6-R4 (F8): the one lookup of a name in a code folder, else one checkout a folder below;
    each caller's rule is its `direct` argument."""

    def setUp(self):
        self.root = Path(os.path.realpath(tempfile.mkdtemp(prefix="m6-find-")))
        self.addCleanup(shutil.rmtree, str(self.root))
        self.a, self.b = self.root / "a", self.root / "b"

    def mk(self, path, git=False):
        path.mkdir(parents=True)
        if git:
            (path / ".git").mkdir()
        return path

    @staticmethod
    def plugin_rule(base, name):     # resolve_plugin's: any folder of the name, as it stands
        return base / name if (base / name).is_dir() else None

    @staticmethod
    def repo_rule(base, name):       # resolve_repo's: a checkout alone, by its real path
        path = os.path.join(base, name)
        return os.path.realpath(path) if land.is_checkout(path) else None

    def test_the_plugin_rule_names_first_then_folders(self):
        self.mk(self.b / "x")
        self.mk(self.a / "y")
        self.assertEqual(launch.find_checkout([self.a, self.b], ["x", "y"], self.plugin_rule),
                         (self.b / "x", None, []))

    def test_below_the_first_folder_alone(self):
        self.mk(self.a / "tree" / "x", git=True)
        self.mk(self.b / "tree" / "z", git=True)
        self.mk(self.a / "plain" / "w")                  # no .git: no checkout
        find = launch.find_checkout
        self.assertEqual(find([self.a, self.b], ["z"], self.plugin_rule), (None, None, []))
        self.assertEqual(find([self.a, self.b], ["w"], self.plugin_rule), (None, None, []))
        self.assertEqual(find([self.a, self.b], ["x"], self.plugin_rule),
                         (None, (self.a, "x"), [str(self.a / "tree" / "x")]))

    def test_the_first_name_with_a_checkout_below_gives_all_of_its_checkouts(self):
        self.mk(self.a / "t2" / "x", git=True)
        self.mk(self.a / "t1" / "x", git=True)
        self.mk(self.a / "t3" / "y", git=True)
        self.assertEqual(launch.find_checkout([self.a], ["v", "x", "y"], self.plugin_rule),
                         (None, (self.a, "x"),
                          [str(self.a / "t1" / "x"), str(self.a / "t2" / "x")]))

    def test_a_name_with_a_separator_is_not_read_below(self):
        self.mk(self.a / "q" / "t1" / "x", git=True)
        self.assertEqual(launch.find_checkout([self.a], ["t1/x"], lambda base, name: None),
                         (None, None, []))

    def test_the_repo_rule_takes_a_checkout_alone_directly(self):
        self.mk(self.a / "x")                            # a folder, no checkout
        self.mk(self.a / "tree" / "x", git=True)
        self.mk(self.a / "y", git=True)
        code = str(self.a)
        self.assertEqual(launch.find_checkout([code], ["x"], self.repo_rule),
                         (None, (code, "x"), [str(self.a / "tree" / "x")]))
        self.assertEqual(launch.find_checkout([code], ["y"], self.repo_rule),
                         (str(self.a / "y"), None, []))

    def test_no_folder_finds_nothing(self):
        self.assertEqual(launch.find_checkout([], ["x"], self.plugin_rule), (None, None, []))


class EffectsPinned(unittest.TestCase):
    """M6-R6 (M3-N2): three readings of ProcessEffects no test held."""

    def setUp(self):
        self.fx = process.ProcessEffects()

    def test_monotonic_is_not_the_wall_clock(self):
        with mock.patch("time.monotonic", return_value=123.0), \
                mock.patch("time.time", return_value=999.0):
            self.assertEqual(self.fx.monotonic(), 123.0)

    def test_say_flushes_after_its_line(self):
        class Stream:
            def __init__(self):
                self.events = []

            def write(self, text):
                self.events.append(("write", text))

            def flush(self):
                self.events.append(("flush",))

        err = Stream()
        with mock.patch("sys.stderr", err):
            self.fx.say("one line")
        self.assertEqual(err.events[-1], ("flush",))
        self.assertEqual("".join(e[1] for e in err.events if e[0] == "write"), "one line\n")

    def test_tty_restore_waits_for_output_to_drain(self):
        fake = mock.Mock(TCSADRAIN=1, TCSANOW=0, TCSAFLUSH=2, error=OSError)
        with mock.patch.object(process, "termios", fake):
            self.fx.tty_restore(["attrs"])
        fake.tcsetattr.assert_called_once_with(0, 1, ["attrs"])


class TtyRestoreWithoutTermios(unittest.TestCase):
    """M6-R7 (M3-N3): with no termios, modes given are no error."""

    def test_attrs_given_and_no_termios_returns(self):
        with mock.patch.object(process, "termios", None):
            self.assertIsNone(process.ProcessEffects().tty_restore(["attrs"]))


class ArgsAsToday(unittest.TestCase):
    """M6-R8 (M3-N4): two readings that predate R1, pinned as they are; a fix is a row of its
    own (session's wish list)."""

    def test_print_with_a_value_is_no_print_mode(self):
        # records today's reading: `--print=1` is not `--print`, so it asks for no print mode
        self.assertIs(claude_args.prints(["--print=1"]), False)

    def test_an_option_s_value_last_reads_as_the_loop(self):
        # records today's reading: the last argument is read as the loop, an option's value too
        self.assertEqual(claude_args.long_loop(["--append-system-prompt", "/loop 2h"]), 120)


if __name__ == "__main__":
    unittest.main()
