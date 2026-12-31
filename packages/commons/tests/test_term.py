"""Unit tests for agentik_term primitives, LiveRegion DEC 2026, three-level help,
surface-vectors parity, and observer/plugin-scripts scripts/sync shapes (Python 3.9+ floor).
"""
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))

from agentik_term import term  # noqa: E402

SYNC = ROOT / "scripts" / "sync"
WRITER = ROOT / "lib" / "agentik_term"
VECTORS = ROOT / "tests" / "surface-vectors.json"
SCREENLINES = ROOT / "scripts" / "screenlines"
CORPUS = ROOT / "templates" / "screen.yaml"


class FakeStream(io.StringIO):
    def __init__(self, tty=True, encoding="utf-8"):
        super().__init__()
        self._tty = tty
        self._enc = encoding
        self.writes = []

    def isatty(self):
        return self._tty

    @property
    def encoding(self):
        return self._enc

    def write(self, s):
        self.writes.append(s)
        return super().write(s)


class ExitAndFlagsTest(unittest.TestCase):
    def test_table_lines_match_output_without_writing(self):
        for tty in (True, False):
            with self.subTest(tty=tty):
                out = FakeStream(tty)
                t = term.Term(out=out, env={"COLUMNS": "40", "TERM": "xterm"})
                rows = [("ok", [term.name("two words"), term.cut("long " * 20)], "after")]
                lines = list(t.table_lines(rows, indent=0))
                self.assertTrue(lines)
                self.assertEqual(out.getvalue(), "")
                t.table(rows, indent=0)
                self.assertEqual(out.getvalue().splitlines(), lines)

    def test_public_json_and_accessibility_helpers(self):
        self.assertEqual(term.clean_json({"a": ["x\x1b[0m"]}), {"a": ["x"]})
        env = {"TOOL_ACCESSIBLE": "1"}
        self.assertTrue(term.accessible_env_set(env, "TOOL_ACCESSIBLE"))
        self.assertFalse(term.accessible_env_set(env, "OTHER_ACCESSIBLE"))

    def test_exit_constants_and_grade_exit(self):
        self.assertEqual(term.EXIT_OK, 0)
        self.assertEqual(term.EXIT_FAIL, 1)
        self.assertEqual(term.EXIT_USAGE, 2)
        self.assertEqual(term.EXIT_UNKNOWN, 3)

        self.assertEqual(term.grade_exit([]), 0)
        self.assertEqual(term.grade_exit(["ok", "warn", "done", "skipped"]), 0)
        self.assertEqual(term.grade_exit(["ok", "unknown"]), 3)
        self.assertEqual(term.grade_exit(["unknown", "fail"]), 1)
        self.assertEqual(term.grade_exit(["broken", "unread"]), 1)
        self.assertEqual(term.grade_exit([{"state": "ok"}, {"state": "unknown"}]), 3)
        self.assertEqual(term.grade_exit([("warn", "a"), ("refused", "b")]), 1)
        self.assertEqual(term.grade_exit([0, 3]), 3)
        self.assertEqual(term.grade_exit([3, 1]), 1)

    def test_parse_global_flags(self):
        flags, rest = term.parse_global_flags(
            ["--plain", "--ascii", "--no-input", "doctor", "--verbose"]
        )
        self.assertEqual(
            flags,
            {
                "plain": True,
                "json_mode": False,
                "no_color": False,
                "force_color": False,
                "ascii_mode": True,
                "accessible": False,
                "no_input": True,
            },
        )
        self.assertEqual(rest, ["doctor", "--verbose"])

        # --color overrides NO_COLOR from env
        flags2, rest2 = term.parse_global_flags(
            ["--color", "status"], env={"NO_COLOR": "1", "CLI_ACCESSIBLE": "1"}
        )
        self.assertTrue(flags2["force_color"])
        self.assertFalse(flags2["no_color"])
        self.assertTrue(flags2["accessible"])
        self.assertEqual(rest2, ["status"])
        mode = term.choose_mode(stdout_tty=False, env={"NO_COLOR": "1"}, **flags2)
        self.assertTrue(mode.color)
        self.assertFalse(mode.redraw)

        # -- stops global flag parsing
        flags3, rest3 = term.parse_global_flags(["--plain", "run", "--", "--json"])
        self.assertTrue(flags3["plain"])
        self.assertFalse(flags3["json_mode"])
        self.assertEqual(rest3, ["run", "--", "--json"])

        # --plain + --json together raises ValueError (usage refusal exit 2)
        for parse in (lambda: term.parse_global_flags(["--plain", "--json", "status"]),
                      lambda: term.choose_mode(plain=True, json_mode=True)):
            with self.assertRaisesRegex(ValueError, "--json and --plain cannot be used together"):
                parse()
        with self.assertRaises(ValueError):
            term.parse_global_flags(["--plain=true", "--json=1"])


class StreamAndJsonTest(unittest.TestCase):
    def test_stream_width_respects_columns_off_tty(self):
        pipe = FakeStream(tty=False)
        s = term._Stream(pipe, False, env={"COLUMNS": "120"})
        self.assertEqual(s.width(), 120)
        s_small = term._Stream(pipe, False, env={"COLUMNS": "39"})
        self.assertEqual(s_small.width(), 80)

    def test_legacy_stream_mark_never_shouts_fail(self):
        for tty in (False, True):
            stream = term._Stream(FakeStream(tty=tty), False, env={"TERM": "xterm"})
            for st in ("ok", "warn", "fail", "note", "unknown", "transition"):
                shown, painted = stream.mark(st)
                self.assertNotIn("FAIL", shown)
                self.assertNotIn("FAIL", term.visible(painted))
                self.assertEqual(shown, term.GLYPHS_UTF8.mark(st))

        ascii_stream = term._Stream(FakeStream(tty=True), True, ascii_mode=True)
        self.assertEqual(ascii_stream.mark("fail"), ("x", "x"))
        self.assertEqual(ascii_stream.mark("ok"), ("+", "+"))

    def test_term_json_utf8_and_control_sanitization(self):
        out = io.StringIO()
        t = term.Term(out=out, err=io.StringIO(), env={"LANG": "en_US.UTF-8"}, messages={"err.next": "next: {command}"})
        payload = {
            "mark": "\u2713",
            "title": "cafe\u0301",
            "msg": "\x1b[31mbroken\x1b[0m\x07\nline2\tok",
        }
        t.json(payload)
        raw = out.getvalue()
        self.assertTrue(raw.endswith("\n"))
        self.assertNotIn("\x1b", raw)
        self.assertNotIn("\x07", raw)
        self.assertIn("\u2713", raw)
        parsed = json.loads(raw)
        self.assertEqual(parsed["mark"], "\u2713")
        self.assertEqual(parsed["msg"], "broken\nline2\tok")


class LiveRegionTest(unittest.TestCase):
    def test_dec_2026_balance_cursor_hide_restore_and_single_write(self):
        stream = FakeStream(tty=True)
        mode = term.Mode(surface=term.SURFACE_SCREEN, redraw=True, color=True, tier=term.Color16)
        with term.LiveRegion(stream, mode=mode, width=80) as live:
            live.update("building", done=1, total=4)
            live.update("building", done=2, total=4)
            live.close(["\u2713 built 4/4"])

        output = stream.getvalue()
        self.assertEqual(output.count(term.SYNC_BEGIN), output.count(term.SYNC_END))
        self.assertGreaterEqual(output.count(term.SYNC_BEGIN), 3)
        self.assertEqual(output.count(term.HIDE_CURSOR), 1)
        self.assertEqual(output.count(term.SHOW_CURSOR), 1)
        # First draw includes HIDE_CURSOR + SYNC_BEGIN..SYNC_END in a single write
        self.assertIn(term.HIDE_CURSOR, stream.writes[0])
        self.assertIn(term.SYNC_BEGIN, stream.writes[0])
        self.assertIn(term.SYNC_END, stream.writes[0])
        # Spinner frames come from GLYPHS_UTF8.spinner (10-frame Braille)
        self.assertIn(term.SPINNER_UTF8[0], stream.writes[0])
        self.assertIn(term.SPINNER_UTF8[1], stream.writes[1])
        self.assertLess(output.index(term.HIDE_CURSOR), output.index(term.SHOW_CURSOR))

    def test_cursor_restored_on_exception_and_clear(self):
        stream = FakeStream(tty=True)
        mode = term.Mode(surface=term.SURFACE_SCREEN, redraw=True, color=False)
        with self.assertRaises(RuntimeError):
            with term.LiveRegion(stream, mode=mode, width=80) as live:
                live.update("probing")
                raise RuntimeError("boom")
        output = stream.getvalue()
        self.assertEqual(output.count(term.HIDE_CURSOR), 1)
        self.assertEqual(output.count(term.SHOW_CURSOR), 1)

        stream2 = FakeStream(tty=True)
        live2 = term.LiveRegion(stream2, mode=mode, width=80)
        live2.update("working")
        live2.clear()
        self.assertEqual(stream2.getvalue().count(term.SHOW_CURSOR), 1)
        live2.close()
        # Idempotent close does not emit duplicate SHOW_CURSOR
        self.assertEqual(stream2.getvalue().count(term.SHOW_CURSOR), 1)

    def test_signal_hook_install_and_restore_on_main_thread(self):
        stream = FakeStream(tty=True)
        mode = term.Mode(surface=term.SURFACE_SCREEN, redraw=True, color=False)
        prev_int = signal.getsignal(signal.SIGINT)
        prev_term = signal.getsignal(signal.SIGTERM)
        self.addCleanup(signal.signal, signal.SIGINT, prev_int)
        self.addCleanup(signal.signal, signal.SIGTERM, prev_term)

        # Normal close() restores original handlers
        live = term.LiveRegion(stream, mode=mode, width=80, install_signals=True)
        live.update("waiting")
        self.assertNotEqual(signal.getsignal(signal.SIGINT), prev_int)
        live.close()
        self.assertEqual(signal.getsignal(signal.SIGINT), prev_int)
        self.assertEqual(signal.getsignal(signal.SIGTERM), prev_term)

        # Signal callback restores cursor and chains to previous handler
        stream2 = FakeStream(tty=True)
        live2 = term.LiveRegion(stream2, mode=mode, width=80, install_signals=True)
        live2.update("waiting")
        called = []
        live2._saved_handlers[signal.SIGTERM] = lambda s, f: called.append(s)
        live2._on_term_signal(signal.SIGTERM, None)
        self.assertEqual(called, [signal.SIGTERM])
        self.assertIn(term.SHOW_CURSOR, stream2.getvalue())

    def test_signal_hook_safe_off_main_thread(self):
        stream = FakeStream(tty=True)
        mode = term.Mode(surface=term.SURFACE_SCREEN, redraw=True, color=False)
        errors = []

        def worker():
            try:
                with term.LiveRegion(stream, mode=mode, width=80, install_signals=True) as live:
                    live.update("worker")
            except Exception as exc:
                errors.append(exc)

        t = threading.Thread(target=worker)
        t.start()
        t.join()
        self.assertEqual(errors, [])
        self.assertIn(term.SHOW_CURSOR, stream.getvalue())

    def test_progress_bar_drawn_strictly_when_total_positive(self):
        m_utf = term.Mode(surface=term.SURFACE_SCREEN, redraw=True, color=False, ascii=False)
        m_ascii = term.Mode(surface=term.SURFACE_SCREEN, redraw=True, color=False, ascii=True)
        self.assertEqual(term.format_progress_bar(5, 0, 20, m_utf), "")
        self.assertEqual(term.format_progress_bar(5, -1, 20, m_utf), "")
        self.assertEqual(term.format_progress_bar(5, 0, 20, m_utf, nums="5 items"), "5 items")
        bar_utf = term.format_progress_bar(5, 10, 10, m_utf)
        self.assertEqual(bar_utf, ("\u2501" * 5) + ("\u2500" * 5))
        bar_ascii = term.format_progress_bar(5, 10, 10, m_ascii)
        self.assertEqual(bar_ascii, ("#" * 5) + ("-" * 5))

    def test_non_redraw_static_fallback_for_pipe_plain_dumb_ci_accessible(self):
        cases = [
            term.choose_mode(stdout_tty=False, env={}),
            term.choose_mode(plain=True, stdout_tty=True, env={}),
            term.choose_mode(stdout_tty=True, env={"TERM": "dumb"}),
            term.choose_mode(stdout_tty=True, env={"CI": "1", "TERM": "xterm"}),
            term.choose_mode(accessible=True, stdout_tty=True, env={"TERM": "xterm"}),
        ]
        for mode in cases:
            self.assertFalse(mode.redraw)
            stream = FakeStream(tty=False)
            with term.LiveRegion(stream, mode=mode, width=80) as live:
                live.update("syncing", done=1, total=2)
                live.update("syncing", done=1, total=2)  # deduplicated
                live.update("syncing", done=2, total=2)
            out = stream.getvalue()
            self.assertNotIn(term.SYNC_BEGIN, out)
            self.assertNotIn(term.SYNC_END, out)
            self.assertNotIn(term.HIDE_CURSOR, out)
            self.assertNotIn(term.SHOW_CURSOR, out)
            for sp in term.SPINNER_UTF8:
                self.assertNotIn(sp, out)
            lines = out.splitlines()
            self.assertEqual(len(lines), 2)
            self.assertTrue(term.visible(lines[0]).startswith(term.glyphs_for(mode).transition + " "))


class ThreeLevelHelpAndWelcomeTest(unittest.TestCase):
    def test_welcome_lines_and_color_invariant(self):
        kwargs = {
            "name": "nodectl",
            "version": "1.2.0",
            "state": "ok",
            "summary": "2 contexts ready: ",
            "targets": ["prod-east", "staging"],
            "commands": [
                ("nodectl status", "check live health"),
                ("nodectl apply", "roll out changes"),
            ],
        }
        m_no_color = term.Mode(surface=term.SURFACE_SCREEN, color=False, tier=term.ColorNone)
        baseline = term.format_welcome(mode=m_no_color, width=80, **kwargs)
        self.assertLessEqual(len(baseline), 12)
        self.assertTrue(any("\u25cf" in ln for ln in baseline))
        self.assertTrue(any("Every command: nodectl help" in ln for ln in baseline))
        for tier in (term.ColorTrue, term.Color256, term.Color16):
            m_col = term.Mode(surface=term.SURFACE_SCREEN, color=True, tier=tier)
            colored = term.format_welcome(mode=m_col, width=80, **kwargs)
            self.assertEqual([term.visible(ln) for ln in colored], baseline, tier)
            self.assertNotIn("\u2014", "\n".join(colored))

        m_plain = term.Mode(surface=term.SURFACE_PLAIN, color=False)
        plain = term.format_welcome(mode=m_plain, width=80, **kwargs)
        self.assertNotIn("\x1b", "\n".join(plain))
        self.assertNotIn("\u2500", "\n".join(plain))

    def test_help_index_and_help_page_three_levels(self):
        idx_kwargs = {
            "name": "nodectl",
            "tagline": "Manage edge clusters",
            "version": "1.2.0",
            "start_walk": [
                ("1. nodectl init", "enroll first context"),
                ("2. nodectl status", "read cluster state"),
            ],
            "groups": [
                ("inspect", "status, doctor, logs"),
                ("change", "apply, rollback"),
            ],
            "pointers": [
                ("nodectl help flags", "global flags and exit codes"),
                ("nodectl help all", "full command reference"),
            ],
        }
        m_no_color = term.Mode(surface=term.SURFACE_SCREEN, color=False, tier=term.ColorNone)
        base_idx = term.format_help_index(mode=m_no_color, width=80, **idx_kwargs)
        self.assertLessEqual(len(base_idx), 28)
        for tier in (term.ColorTrue, term.Color256, term.Color16):
            m_col = term.Mode(surface=term.SURFACE_SCREEN, color=True, tier=tier)
            col_idx = term.format_help_index(mode=m_col, width=80, **idx_kwargs)
            self.assertEqual([term.visible(ln) for ln in col_idx], base_idx, tier)

        page_text = "\n".join([
            "nodectl: Manage edge clusters",
            "",
            "usage: nodectl <command> [flags]",
            "",
            "inspect:",
            "  status [--all]     Show cluster reading.",
            "    nodectl status --all",
            "",
            "global:",
            "  --plain            Emit plain text without escapes.",
            "  $NO_COLOR          Disable ANSI color output.",
            "",
            "exit codes:",
            "  0  all checks ok",
            "  1  one or more checks failed",
            "  2  usage or precondition refusal",
            "  3  probe unread or unknown",
        ])
        base_page = term.format_help_page(page_text, version="1.2.0", tool_name="nodectl", mode=m_no_color, width=80)
        for tier in (term.ColorTrue, term.Color256, term.Color16):
            m_col = term.Mode(surface=term.SURFACE_SCREEN, color=True, tier=tier)
            col_page = term.format_help_page(page_text, version="1.2.0", tool_name="nodectl", mode=m_col, width=80)
            self.assertTrue(any("\x1b[" in ln for ln in col_page))
            self.assertEqual([term.visible(ln) for ln in col_page], base_page, tier)
            self.assertNotIn("\u2014", "\n".join(col_page))

        m_plain = term.Mode(surface=term.SURFACE_PLAIN, color=False)
        plain_page = term.format_help_page(page_text, version="1.2.0", tool_name="nodectl", mode=m_plain, width=80)
        self.assertEqual(plain_page, page_text.splitlines())

        # Term methods write welcome to stderr and help_index/help_page to stdout
        out_tty, err_tty = FakeStream(tty=True), FakeStream(tty=True)
        t = term.Term(out=out_tty, err=err_tty, env={"TERM": "xterm-256color"}, messages={"err.next": "next: {command}"})
        t.welcome(name="nodectl", version="1.2.0", state="unknown", summary="store unreadable")
        t.help_index(**idx_kwargs)
        t.help_page(page_text, version="1.2.0", tool_name="nodectl")
        self.assertIn("nodectl", term.visible(err_tty.getvalue()))
        self.assertIn("Every command: nodectl help", term.visible(err_tty.getvalue()))
        self.assertIn("nodectl help inspect", term.visible(out_tty.getvalue()))
        self.assertIn("exit codes", term.visible(out_tty.getvalue()))

    def test_screenlines_clean_on_rendered_welcome_and_help(self):
        m = term.Mode(surface=term.SURFACE_SCREEN, color=True, tier=term.ColorTrue)
        lines = term.format_welcome(
            name="nodectl",
            version="1.2.0",
            state="ok",
            summary="contexts: ",
            targets=["prod-east"],
            commands=[("nodectl status", "check live health")],
            mode=m,
            width=80,
        )
        with tempfile.TemporaryDirectory() as tmp:
            dump = Path(tmp) / "screen.txt"
            dump.write_text("\n".join(lines) + "\n", encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(SCREENLINES), "check", "--corpus", str(CORPUS), str(dump)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


class SyncObserverAndScriptsTest(unittest.TestCase):
    def _init_repo(self, path):
        path.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "-C", str(path), "init", "-q"], check=True)

    def _verify_sha(self, repo):
        p = subprocess.run(
            ["shasum", "-a", "256", "-c", "scripts/vendored.sha256"],
            cwd=str(repo),
            capture_output=True,
            text=True,
        )
        return p.returncode, p.stdout + p.stderr

    def test_sync_vendors_into_observer_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(os.path.realpath(tmp)) / "agentik-observer"
            self._init_repo(repo)
            (repo / "observer").mkdir()
            (repo / "observer" / "__init__.py").write_text("", encoding="utf-8")

            p = subprocess.run([str(SYNC), str(repo)], capture_output=True, text=True)
            self.assertEqual((p.returncode, p.stderr), (0, ""))
            self.assertIn("observer/agentik_term", p.stdout)

            dest = repo / "observer" / "agentik_term"
            self.assertTrue((dest / "__init__.py").is_file())
            self.assertEqual((dest / "term.py").read_bytes(), (WRITER / "term.py").read_bytes())
            self.assertEqual((dest / "catalogue.py").read_bytes(), (WRITER / "catalogue.py").read_bytes())
            self.assertTrue((dest / "messages.md").is_file())

            rc, out = self._verify_sha(repo)
            self.assertEqual(rc, 0, out)
            sha_text = (repo / "scripts" / "vendored.sha256").read_text(encoding="utf-8")
            self.assertIn("observer/agentik_term/__init__.py", sha_text)
            self.assertIn("observer/agentik_term/term.py", sha_text)
            self.assertIn("observer/agentik_term/catalogue.py", sha_text)
            self.assertNotIn("messages.md", sha_text)
            self.assertFalse((repo / "plugin").exists())

            chk = subprocess.run([str(SYNC), "--check", str(repo)], capture_output=True, text=True)
            self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)

            # Mutating term.py fails --check and shasum, and second sync restores without overwriting messages.md
            own_msg = dest / "messages.md"
            own_msg.write_text(own_msg.read_text(encoding="utf-8") + "- `obs.ok`: ok\n", encoding="utf-8")
            kept = own_msg.read_bytes()
            (dest / "term.py").write_bytes(b"drifted\n")
            chk_bad = subprocess.run([str(SYNC), "--check", str(repo)], capture_output=True, text=True)
            self.assertEqual(chk_bad.returncode, 1)
            self.assertIn("behind observer/agentik_term/term.py", chk_bad.stdout)
            self.assertEqual(subprocess.run([str(SYNC), str(repo)], capture_output=True).returncode, 0)
            self.assertEqual(own_msg.read_bytes(), kept)
            self.assertEqual(subprocess.run([str(SYNC), "--check", str(repo)], capture_output=True).returncode, 0)

    def test_sync_vendors_into_plugin_scripts_without_lib(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(os.path.realpath(tmp)) / "agentik-scripts-tool"
            self._init_repo(repo)
            scripts_dir = repo / "plugin" / "scripts"
            scripts_dir.mkdir(parents=True)
            (scripts_dir / "tool-python.sh").write_text("#!/bin/sh\n", encoding="utf-8")

            p = subprocess.run([str(SYNC), str(repo)], capture_output=True, text=True)
            self.assertEqual((p.returncode, p.stderr), (0, ""))
            self.assertIn("plugin/scripts/agentik_term", p.stdout)

            dest = scripts_dir / "agentik_term"
            self.assertTrue((dest / "__init__.py").is_file())
            self.assertEqual((dest / "term.py").read_bytes(), (WRITER / "term.py").read_bytes())
            self.assertEqual((dest / "catalogue.py").read_bytes(), (WRITER / "catalogue.py").read_bytes())
            self.assertTrue((dest / "messages.md").is_file())
            self.assertFalse((repo / "plugin" / "lib").exists())

            rc, out = self._verify_sha(repo)
            self.assertEqual(rc, 0, out)
            sha_text = (repo / "scripts" / "vendored.sha256").read_text(encoding="utf-8")
            self.assertIn("plugin/scripts/agentik_term/__init__.py", sha_text)
            self.assertIn("plugin/scripts/agentik_term/term.py", sha_text)
            self.assertIn("plugin/scripts/agentik_term/catalogue.py", sha_text)

            chk = subprocess.run([str(SYNC), "--check", str(repo)], capture_output=True, text=True)
            self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)

    def test_surface_vectors_json_valid(self):
        data = json.loads(VECTORS.read_text(encoding="utf-8"))
        self.assertEqual(data["schema"], "agentik.surface-vectors/1")
        for key in ("width_ladder", "color_tiers", "choose_mode", "measure_columns",
                    "glyph_marks", "palette_tokens", "reading", "refusal_card"):
            self.assertIn(key, data)


if __name__ == "__main__":
    unittest.main()
