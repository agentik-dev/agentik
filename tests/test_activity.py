"""Exercise both installed layouts through disposable terminals and offline reads."""
import errno
import importlib.util
import io
import json
import os
from pathlib import Path
import pty
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
HARNESS = ROOT / "plugins/harness/plugin/lib"
CONSULT = ROOT / "plugins/consult/plugin/lib"
DEMO = ROOT / "scripts/demo-activity"


def run(case, *flags, stdout=True, stderr=True, **env):
    master, slave = pty.openpty()
    tty = bytearray()

    def drain():
        with os.fdopen(master, "rb") as stream:
            try:
                while True:
                    data = stream.read1(4096)
                    if not data:
                        break
                    tty.extend(data)
            except OSError as exc:
                if exc.errno != errno.EIO:
                    raise

    reader = threading.Thread(target=drain)
    reader.start()
    try:
        result = subprocess.run([sys.executable, "-B", str(DEMO), case, *flags],
                                stdout=slave if stdout else subprocess.PIPE,
                                stderr=slave if stderr else subprocess.PIPE,
                                env=dict(TERM="xterm-256color", LANG="en_US.UTF-8", **env),
                                timeout=12)
    finally:
        os.close(slave)
        reader.join()
    if result.returncode:
        raise AssertionError((tty, result.stderr))
    return bytes(tty).replace(b"\r", b""), result


class LiveCommands(unittest.TestCase):
    def test_standalone_copies_match(self):
        self.assertEqual((HARNESS / "agentik_suite/activity.py").read_bytes(),
                         (CONSULT / "consult/activity.py").read_bytes())

    def test_tty_replacement_before_results(self):
        for case, progress, final in (
                ("suite", b"Tool checks complete", b"healthy"),
                ("doctor", b"Checking dependencies", b"healthy"),
                ("check", b"Checking repository 2/2", b"sample"),
                ("review", b"Reviewing file 2/2", b"No edits suggested")):
            with self.subTest(case=case):
                tty, _ = run(case)
                self.assertIn(progress, tty)
                if case == "suite":
                    self.assertIn(b"Tool checks complete  2/3", tty)
                    self.assertNotIn(b"4/3", tty)
                    self.assertIn(b"its doctor passed", tty)
                self.assertGreater(tty.count(b"\x1b[?2026h"), 2)
                self.assertEqual(tty.count(b"\x1b[?2026h"), tty.count(b"\x1b[?2026l"))
                self.assertNotIn(b"\x1b[?25l", tty)
                self.assertLess(tty.rindex(b"\x1b[?2026l"), tty.index(final))

    def test_json_even_on_a_terminal(self):
        for case in ("suite", "doctor", "check", "review"):
            tty, _ = run(case, "--json")
            self.assertEqual(json.loads(tty)["schema"], "agentik.doctor/1")

    def test_one_redirected_stream_suppresses_redraw(self):
        for stdout in (True, False):
            tty, result = run("doctor", stdout=stdout, stderr=not stdout)
            self.assertNotIn(b"\x1b[?2026", tty)
            self.assertNotIn(b"\x1b", result.stderr if stdout else result.stdout)

    def test_static_modes(self):
        for flag in ("--quiet", "--plain", "--accessible"):
            tty, _ = run("suite", flag)
            self.assertNotIn(b"\x1b[?2026", tty)
        for env in (dict(CI="1"), dict(CLI_ACCESSIBLE="1")):
            tty, _ = run("doctor", **env)
            self.assertNotIn(b"\x1b[?2026", tty)


class Painter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("activity", CONSULT / "consult/activity.py")
        cls.display = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules), patch.object(sys, "path", [str(CONSULT)] + sys.path):
            spec.loader.exec_module(cls.display)

    def test_eight_positions_nine_dots_no_color_or_overflow(self):
        term = self.display.term
        for ascii_mode in (False, True):
            mode = term.Mode(ascii=ascii_mode, color=False)
            frames = set()
            for tick in range(8):
                lines = self.display.frame(mode, tick, "title", "界" * 20, 65, 18)
                self.assertTrue(all(term.columns(line) < 18 for line in lines))
                cells = "".join(line[:5:2] for line in lines)
                self.assertEqual(len(cells), 9)
                self.assertEqual(cells.count("*" if ascii_mode else "●"), 1)
                self.assertTrue(lines[-1].endswith("1:05"))
                frames.add(cells)
            self.assertEqual(len(frames), 8)

    def test_color_carries_no_fact(self):
        term = self.display.term
        for width in (40, 60, 80, 120, 160):
            args = (7, "agentik doctor", "Checking host setup", 122, width)
            plain = self.display.frame(term.Mode(color=False), *args)
            for tier in (term.Color16, term.Color256, term.ColorTrue):
                lines = self.display.frame(term.Mode(tier=tier), *args)
                self.assertEqual([term.visible(line) for line in lines], plain)

    def test_quick_read_has_no_frame(self):
        class Screen(io.StringIO):
            def isatty(self):
                return True

        err = Screen()
        t = self.display.term.Term(out=Screen(), err=err, env={}, messages={"a": "test"})
        with patch.object(self.display, "TICK", 60):
            with self.display.activity(t, "a", "a", False) as phase:
                phase("a")
        self.assertEqual(err.getvalue(), "")

    def test_interrupt_after_first_frame(self):
        drawn = threading.Event()

        class Screen(io.StringIO):
            def isatty(self):
                return True

            def flush(self):
                drawn.set()

        term = self.display.term
        err = Screen()
        t = term.Term(out=Screen(), err=err, env={}, messages={"a": "test"})
        with self.assertRaises(KeyboardInterrupt):
            with self.display.activity(t, "a", "a", False):
                self.assertTrue(drawn.wait(2))
                raise KeyboardInterrupt
        self.assertTrue(err.getvalue().endswith(term.SYNC_END))
        self.assertIn("\x1b[3A", err.getvalue())
        self.assertFalse(any(w.name == "agentik-activity" for w in threading.enumerate()))


if __name__ == "__main__":
    unittest.main()
