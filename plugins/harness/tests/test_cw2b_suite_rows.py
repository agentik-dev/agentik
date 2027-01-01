"""Row cw2b-suite-rows: commons' wish-list rows n322 to n347 built in `plugin/lib/agentik_suite/`."""

import errno
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import types
import unittest
from pathlib import Path
from unittest import mock

from agentik_suite import inbox
from agentik_suite import init as suite_init
from agentik_suite import issues
from agentik_suite.cli import main as suite_main
from tests._timing import scaled

REPO_ROOT = Path(__file__).resolve().parents[1]
LIB = str(REPO_ROOT / "plugin" / "lib")
SYSTEM_PATH = "/usr/bin:/bin"


class Base(unittest.TestCase):

    def setUp(self):
        super().setUp()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="cw2b-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.work = os.path.join(self.tmp, "work")
        for d in (self.home, self.work):
            os.makedirs(d)
        for sig in (signal.SIGINT, signal.SIGTERM):
            self.addCleanup(signal.signal, sig, signal.getsignal(sig))

    def env(self):
        return {
            "HOME": self.home,
            "PATH": SYSTEM_PATH,
            "XDG_CACHE_HOME": os.path.join(self.tmp, "cache"),
            "XDG_STATE_HOME": os.path.join(self.tmp, "state"),
            "XDG_CONFIG_HOME": os.path.join(self.tmp, "config"),
            "AGENTIK_SKIP_SOURCE_PULL": "1",
        }

    def init(self, dest):
        out, err = io.StringIO(), io.StringIO()
        old = os.getcwd()
        os.chdir(self.work)
        try:
            return suite_main(["init", "--kind", "hq", dest, "--yes"], env=self.env(), out=out, err=err)
        finally:
            os.chdir(old)


def once(action):
    """A side effect that runs `action` on its first call alone, then calls through to `real`."""
    box = {"done": False}

    def wrap(real):
        def call(*args, **kwargs):
            if not box["done"] and action(*args):
                box["done"] = True
                os.kill(os.getpid(), signal.SIGTERM)
            return real(*args, **kwargs)
        return call
    return wrap


class InitSignalsTest(Base):
    """n341 to n347: init's stage and its undo under a SIGTERM at each narrow point."""

    def test_n341_sigterm_inside_mkdtemp_leaves_no_stage(self):
        dest = os.path.join(self.work, "hq")
        real = tempfile.mkdtemp

        def mkdtemp(*args, **kwargs):
            made = real(*args, **kwargs)
            os.kill(os.getpid(), signal.SIGTERM)
            return made

        with mock.patch.object(suite_init.tempfile, "mkdtemp", side_effect=mkdtemp):
            with self.assertRaises(SystemExit) as cm:
                self.init(dest)
        self.assertEqual(cm.exception.code, 143)
        self.assertEqual(os.listdir(self.work), [])

    def test_n342_an_ignored_sigterm_stays_ignored(self):
        seen = []
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        with mock.patch.object(suite_init, "_staged", side_effect=lambda *a: seen.append(signal.getsignal(signal.SIGTERM))):
            suite_init._write()
        self.assertEqual(seen, [signal.SIG_IGN])
        self.assertEqual(signal.getsignal(signal.SIGTERM), signal.SIG_IGN)

    def test_n343_the_stage_name_is_cut_by_bytes(self):
        name = suite_init._stage_name(os.path.join(self.work, "é" * 150))
        cut = name[1:name.index(".init-")]
        self.assertLessEqual(len(os.fsencode(cut)), suite_init.NAME_CUT)
        self.assertEqual(cut, "é" * (suite_init.NAME_CUT // 2))

    def test_n345_a_signal_before_the_undo_still_undoes(self):
        dest = os.path.join(self.work, "hq")
        os.makedirs(dest)
        real_rename, calls = os.rename, []

        def rename(a, b):
            calls.append(b)
            if len(calls) == 2:
                raise OSError(errno.EACCES, "refused", b)
            return real_rename(a, b)

        back = once(lambda *a: True)(suite_init._back)
        with mock.patch.object(suite_init.os, "rename", side_effect=rename), \
                mock.patch.object(suite_init, "_back", side_effect=back):
            with self.assertRaises(SystemExit) as cm:
                self.init(dest)
        self.assertEqual(cm.exception.code, 143)
        self.assertEqual(os.listdir(dest), [])
        self.assertEqual(os.listdir(self.work), ["hq"])

    def test_n344_an_undo_after_a_failed_rename_keeps_another_programs_dir(self):
        dest = os.path.join(self.work, "hq")
        real_rename = os.rename

        def rename(a, b):  # another program removes the stage and makes DIR inside the window
            if b == dest:
                shutil.rmtree(a)
                os.makedirs(dest)
                with open(os.path.join(dest, "CLAUDE.md"), "w") as fh:
                    fh.write("the other program's\n")
                raise OSError(errno.ENOENT, "gone", a)
            return real_rename(a, b)

        with mock.patch.object(suite_init.os, "rename", side_effect=rename):
            rc = self.init(dest)
        self.assertEqual(rc, 1)
        with open(os.path.join(dest, "CLAUDE.md")) as fh:
            self.assertEqual(fh.read(), "the other program's\n")
        self.assertEqual(os.listdir(self.work), ["hq"])

    def test_n346_a_signal_after_the_last_move_leaves_no_stage(self):
        dest = os.path.join(self.work, "hq")
        os.makedirs(dest)
        def stage(p, *a):  # the `finally`'s read alone: DIR holds the moved scaffold by then
            return isinstance(p, str) and os.path.basename(p).startswith(".hq.init-") and bool(os.listdir(dest))
        isdir = once(stage)(os.path.isdir)
        with mock.patch.object(suite_init.os.path, "isdir", side_effect=isdir):
            rc = self.init(dest)
        self.assertEqual(rc, 0)
        self.assertEqual(os.listdir(self.work), ["hq"])
        self.assertIn("CLAUDE.md", os.listdir(dest))

    def test_n347_a_signal_as_the_handler_is_set_restores_the_handlers(self):
        before = signal.getsignal(signal.SIGTERM)
        real = signal.signal

        def setting(sig, handler):
            was = real(sig, handler)
            if handler is suite_init._term and sig == signal.SIGTERM:
                suite_init._term(signal.SIGTERM, None)
            return was

        with mock.patch.object(suite_init.signal, "signal", side_effect=setting), \
                mock.patch.object(suite_init, "_staged", side_effect=AssertionError("reached")):
            with self.assertRaises(SystemExit):
                suite_init._write()
        self.assertEqual(signal.getsignal(signal.SIGTERM), before)


class InboxAnswerTest(Base):
    """n322, n323: the writer's held signal, and a sender that floods stdout."""

    def test_n322_a_signal_held_for_a_writer_that_never_starts_ends_the_suite(self):
        probe = textwrap.dedent("""
            import os, signal, sys, types
            from agentik_suite import inbox
            class Refused(Exception):
                def __init__(self, *a, **k):
                    pass
            def popen(*a, **k):
                os.kill(os.getpid(), signal.SIGTERM)
                raise OSError(2, "no such file")
            inbox.subprocess.Popen = popen
            cmd = types.SimpleNamespace(t=types.SimpleNamespace(flush=lambda: None), env={}, Refusal=Refused)
            try:
                inbox._write(cmd, ["/no/such/writer"], "/")
            except Refused:
                sys.exit(2)
            sys.exit(0)
        """)
        p = subprocess.run([sys.executable, "-B", "-c", probe], env=dict(self.env(), PYTHONPATH=LIB),
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=scaled(60))
        self.assertEqual(p.returncode, -signal.SIGTERM, p.stderr)

    def test_n323_a_sender_that_floods_stdout_and_exits_0_has_sent(self):
        sender = os.path.join(self.tmp, "sender")
        with open(sender, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\nhead -c 2000000 /dev/zero\nexit 0\n")
        os.chmod(sender, 0o755)
        cmd = types.SimpleNamespace(env=self.env(), say=lambda *a: "agentik update")
        reads = {"charter": {"verbs": [inbox.SENDER], "exe": sender}}
        self.assertIsNone(inbox._send(cmd, reads, self.work, "3"))


class Refused(Exception):
    def __init__(self, code, mid, remedy=None, exit_code=2, **values):
        super().__init__(mid)
        self.mid, self.exit_code = mid, exit_code


class IssuesCloseTest(unittest.TestCase):
    """n330, n332: a close checks the state first, and says when the text was posted alone."""

    def close(self, state, close_code, close_state="ran"):
        calls = []

        def run(argv, env, data=None, wall=None):
            calls.append(argv[1:3])
            if argv[1:3] == ["issue", "view"]:
                return 0, json.dumps({"state": state}).encode(), "", "ran"
            if argv[1:3] == ["issue", "close"]:
                return close_code, b"", "", close_state
            return 0, b"", "", "ran"

        t = types.SimpleNamespace(line=lambda *a, **k: None, json=lambda *a: None)
        cmd = types.SimpleNamespace(opts={"dry_run": False, "json": False, "close_as": None}, t=t,
                                    env={}, cwd="/", Refusal=Refused, say=lambda *a: "help")
        with mock.patch.object(issues.send, "_run", side_effect=run), \
                mock.patch.object(issues, "_read", return_value="done"), \
                mock.patch.object(issues, "scan", return_value=None), \
                mock.patch.object(issues, "_machine", return_value=None), \
                mock.patch.object(issues, "_beside", return_value=None):
            try:
                return issues._write(cmd, "close", ("demo", "octo/demo", 7), "f", "someone", {}, {}), calls
            except Refused as e:
                return e, calls

    def test_n330_a_failed_close_after_the_comment_says_the_text_was_posted(self):
        got, calls = self.close("OPEN", 1)
        self.assertIsInstance(got, Refused)
        self.assertEqual(got.mid, "err.issues.write.posted")
        self.assertEqual(got.exit_code, 1)

    def test_review1_f1_a_close_past_its_wall_keeps_the_timeout_message(self):
        got, calls = self.close("OPEN", None, "timed out")  # gh may have closed it before it was killed
        self.assertIsInstance(got, Refused)
        self.assertEqual(got.mid, "err.issues.write.timeout")
        self.assertEqual(got.exit_code, 1)

    def test_n332_a_closed_issue_gets_no_comment(self):
        got, calls = self.close("CLOSED", 0)
        self.assertIsInstance(got, Refused)
        self.assertEqual(got.mid, "err.issues.closed")
        self.assertNotIn(["issue", "comment"], calls)

    def test_an_open_issue_is_commented_then_closed(self):
        got, calls = self.close("OPEN", 0)
        self.assertEqual(got, 0)
        self.assertEqual(calls, [["issue", "view"], ["issue", "comment"], ["issue", "close"]])


if __name__ == "__main__":
    unittest.main()
