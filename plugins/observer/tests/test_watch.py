"""watch: the live screen, the record its log (observer-r1 sections 3.6 and 3.7; slice 2 ruling 8; slice 3).

Each test runs the verb in process with `--ticks` and `watch.sleep` patched; a
mutation between two reads happens in the patched sleep, on the fixture copy.
"""
import contextlib
import gc
import io
import json
import os
import re
import shlex
import shutil
import tracemalloc
import unittest
from unittest import mock

from observer import cli, guard, record, report, verdict, watch
from observer.agentik_term import term
from tests import kit


class Terminal(io.StringIO):
    def isatty(self):
        return True


def screens(out):
    """The reads a pipe printed, each screen's lines; a screen opens on its header."""
    return [("" if n == 0 else "Observer ") + part for n, part in enumerate(out.split("\n\nObserver "))]


def header(screen):
    """A screen's header, its one or two lines joined by a space (slice 4 ruling 4b)."""
    return " ".join(screen.split("\n\n", 1)[0].split("\n"))


def block(screen, title):
    """The lines of one block of a screen, its title excluded."""
    lines = screen.splitlines()
    start = lines.index(title) + 1
    end = lines.index("", start) if "" in lines[start:] else len(lines)
    return lines[start:end]


class TestInteractiveInput(unittest.TestCase):
    def test_closed_pipe_ends_after_one_read_and_restores_terminal(self):
        args = cli.build_parser().parse_args(["watch", "--every", "60"])
        fd, writer = os.pipe()
        os.close(writer)
        attrs = ["saved"]
        out = Terminal()
        real_read = os.read
        reads = []

        def read(handle, count):
            if handle == fd:
                reads.append(handle)
                self.assertEqual(len(reads), 1, "repeated read after EOF")
            return real_read(handle, count)

        def tick(args, now, previous, state):
            state["cursor_hidden"] = True
            return {}, [], []

        with os.fdopen(fd, "rb") as pipe, \
             mock.patch("sys.stdin", pipe), \
             contextlib.redirect_stdout(out), \
             mock.patch.object(watch, "resolve_mode", return_value=mock.Mock(prompt=True)), \
             mock.patch.object(watch, "tick", side_effect=tick) as sample, \
             mock.patch.object(watch.termios, "tcgetattr", return_value=attrs), \
             mock.patch.object(watch.termios, "tcsetattr") as restore, \
             mock.patch.object(watch.tty, "setcbreak"), \
             mock.patch.object(watch.os, "read", side_effect=read):
            self.assertEqual(watch.run(args), 0)
        self.assertEqual(reads, [fd])
        sample.assert_called_once()
        restore.assert_called_once_with(fd, watch.termios.TCSADRAIN, attrs)
        self.assertEqual(out.getvalue(), watch.SHOW_CURSOR)

    def test_incomplete_escape_and_arrow_keys(self):
        for raw, key in ((b"\x1b[A", "\x1b[A"), (b"\x1bOB", "\x1bOB"), (b"\x1b", None), (b"\x1b[", None)):
            with self.subTest(raw=raw):
                fd, writer = os.pipe()
                with os.fdopen(fd, "rb"), os.fdopen(writer, "wb") as send:
                    send.write(raw)
                    send.close()
                    if key:
                        self.assertEqual(watch._read_tty_key(fd), key)
                    else:
                        with self.assertRaises(EOFError):
                            watch._read_tty_key(fd)

    def test_failed_cbreak_restores_terminal_before_noninteractive_tick(self):
        args = cli.build_parser().parse_args(["watch"])
        master, slave = os.openpty()
        with os.fdopen(master, "wb"), os.fdopen(slave, "rb") as tty:
            def settings():
                attrs = watch.termios.tcgetattr(slave)
                # BSD sets PENDIN when canonical mode resumes without flushing.
                attrs[3] &= ~getattr(watch.termios, "PENDIN", 0)
                return attrs

            before = settings()
            setcbreak = watch.tty.setcbreak

            def fail(fd):
                setcbreak(fd)
                raise OSError("interrupted")

            def tick(args, now, previous, state):
                self.assertEqual(settings(), before)
                self.assertFalse(state["interactive"])
                self.assertFalse(state["view"].interactive)
                return {}, [], []

            with mock.patch("sys.stdin", tty), contextlib.redirect_stdout(Terminal()), \
                    mock.patch.object(watch, "resolve_mode", return_value=mock.Mock(prompt=True)), \
                    mock.patch.object(watch.tty, "setcbreak", side_effect=fail), \
                    mock.patch.object(watch, "tick", side_effect=tick), \
                    mock.patch.object(watch, "sleep", side_effect=KeyboardInterrupt) as sleep:
                self.assertEqual(watch.run(args), 0)
            sleep.assert_called_once_with(args.every)
            self.assertEqual(settings(), before)

    def test_idle_timeout_waits_for_next_tick(self):
        args = cli.build_parser().parse_args(["watch", "--ticks", "2"])
        with mock.patch.object(watch, "tick", return_value=({}, [], [])) as tick, \
                mock.patch.object(watch, "sleep") as sleep:
            self.assertEqual(watch.run(args, read_key=lambda remaining: None), 0)
        self.assertEqual(tick.call_count, 2)
        sleep.assert_called_once()

    def test_quit_does_not_wait(self):
        args = cli.build_parser().parse_args(["watch", "--ticks", "2"])
        with mock.patch.object(watch, "tick", return_value=({}, [], [])) as tick, \
                mock.patch.object(watch, "sleep") as sleep:
            self.assertEqual(watch.run(args, read_key=lambda remaining: "q"), 0)
        tick.assert_called_once()
        sleep.assert_not_called()


class TestWatch(kit.FixtureCase):
    def watch(self, *argv, between=None, ticks=2):
        """Run `watch --ticks N` with the fixture hooks; `between`, one step or a list, runs at the sleeps."""
        calls = []

        steps = between if isinstance(between, (list, tuple)) else [between] if between else []

        def fake_sleep(seconds):
            calls.append(seconds)
            if len(calls) <= len(steps):
                steps[len(calls) - 1]()

        with mock.patch.object(watch, "sleep", side_effect=fake_sleep):
            code, out, err = self.cli("watch", "--ticks", str(ticks), *(list(argv) + self.hooks()))
        return code, out, err, calls

    def lines(self):
        path = os.path.join(self.observer_state, "record.jsonl")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh]

    def baseline(self):
        sessions = [line for line in self.lines() if line["kind"] == "session"]
        tools = [line for line in self.lines() if line["kind"] == "tool"]
        return sessions, tools

    def test_the_ticks_stop_and_the_clock_advances(self):
        code, out, err, calls = self.watch("--every", "60", ticks=3)
        self.assertEqual(code, 0, err)
        self.assertEqual(calls, [60, 60])
        reads = screens(out)
        self.assertEqual(len(reads), 3)
        for n, screen in enumerate(reads):
            self.assertTrue(screen.startswith("Observer %s UTC  13 sessions" % verdict.hhmm(kit.NOW + 60 * n)), screen)
            self.assertIn("read %d \u00b7 every 60 s \u00b7 Ctrl-C stops" % (n + 1), header(screen))

    def test_the_first_read_is_the_baseline(self):
        code, out, err, calls = self.watch(ticks=1)
        self.assertEqual(code, 0, err)
        self.assertEqual(calls, [])
        sessions, tools = self.baseline()
        self.assertEqual((len(sessions), len(tools)), (13, 1))
        dot = "\u00b7" if report.unicode_ok() else "."
        self.assertEqual(block(out, "CHANGES"), [" %s baseline at 12:00: 13 sessions" % dot])
        self.assertFalse(os.path.exists(os.path.join(self.observer_state, "last-look.json")))

    def test_a_second_read_with_nothing_changed_appends_nothing(self):
        code, out, err, _calls = self.watch()
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.lines()), 14)
        second = screens(out)[1]
        self.assertTrue(second.startswith("Observer 12:01 UTC  13 sessions"), second)
        self.assertIn("read 2 \u00b7 every 60 s", second)
        dot = "\u00b7" if report.unicode_ok() else "."
        self.assertEqual(block(second, "CHANGES"), [" %s baseline at 12:00: 13 sessions" % dot])

    def test_a_verdict_change_appends_that_sessions_line_only(self):
        def limit():
            with open(os.path.join(self.session_dir("busy"), "limited.json"), "w", encoding="utf-8") as fh:
                json.dump({"at": kit.NOW + 60, "error": "rate_limit"}, fh)

        code, out, err, _calls = self.watch("--every", "300", between=limit)
        self.assertEqual(code, 0, err)
        added = self.lines()[14:]
        self.assertEqual([(a["session"]["sid"], a["verdict"]) for a in added], [(kit.sid("busy"), "limited")])
        uok = report.unicode_ok()
        dot = "\u00b7" if uok else "."
        glyph = report.host_badge({"host": "claude"}, unicode_ok=uok)[0]
        self.assertEqual([" ".join(line.split()) for line in block(screens(out)[1], "CHANGES")],
                         ["%s 12:05 %s alpha/7f58567f busy \u2192 limited: rate_limit" % (dot, glyph),
                          "%s baseline at 12:00: 13 sessions" % dot])

    def test_a_busy_session_whose_newest_stamp_moves_appends_nothing(self):
        def stamp(name, value):
            def step():
                with open(os.path.join(self.session_dir("busy"), name), "w", encoding="utf-8") as fh:
                    json.dump(value, fh)
            return step

        code, out, err, _calls = self.watch("--every", "120",
                                            between=[stamp("turn-ended.json", {"at": kit.NOW + 100}),
                                                     stamp("activity.json", {"event": "PreToolUse", "tool": "Bash",
                                                                             "at": kit.NOW + 200})], ticks=3)
        self.assertEqual(code, 0, err)
        reads = screens(out)
        rows = [[line for line in block(screen, "SESSIONS") if " alpha/7f58567f " in line][0]
                for screen in reads]
        self.assertEqual([row.split("alpha/7f58567f", 1)[1].split()[0] for row in rows], ["busy", "busy", "busy"])
        self.assertIn("turn-ended 0 min", rows[1])
        self.assertEqual([(a["session"]["sid"][:8], a["why"]) for a in self.lines()[14:]], [])
        self.assertIn("read 3 \u00b7 every 120 s", reads[2])
        dot = "\u00b7" if report.unicode_ok() else "."
        self.assertEqual(block(reads[2], "CHANGES"), [" %s baseline at 12:00: 13 sessions" % dot])

    def test_a_session_that_leaves_gets_a_gone_line(self):
        def drop():
            with open(self.ps_path, "w", encoding="utf-8") as fh:
                fh.write("".join(line for line in self.ps_text.splitlines(True) if " 5892 " not in line))

        code, out, err, _calls = self.watch("--every", "300", between=drop)
        self.assertEqual(code, 0, err)
        added = self.lines()[14:]
        self.assertEqual([(a["kind"], a["session"]["sid"], a["verdict"]) for a in added],
                         [("session", kit.sid("stuck-nowake"), "gone")])
        second = screens(out)[1]
        self.assertTrue(second.startswith("Observer 12:05 UTC  12 sessions"), second)
        uok = report.unicode_ok()
        dot = "\u00b7" if uok else "."
        glyph = report.host_badge({"host": "claude"}, unicode_ok=uok)[0]
        self.assertEqual(" ".join(block(second, "CHANGES")[0].split()),
                         "%s 12:05 %s alpha/7c140b88 stuck: missed wake \u2192 gone" % (dot, glyph))

    def spy_runs(self, *argv, between=None, ticks=5):
        """Run watch with `watch.tick` spied on; returns the run's state after each read, and the output."""
        real_tick = watch.tick
        held = []

        def spy(args, now, previous, run=None):
            out = real_tick(args, now, previous, run)
            held.append({"hosts": dict(run.get("hosts") or {}), "snapshot": run.get("snapshot")})
            return out

        with mock.patch.object(watch, "tick", spy):
            code, out, err, _calls = self.watch(*argv, between=between, ticks=ticks)
        self.assertEqual(code, 0, err)
        return held, out

    def test_a_reads_snapshot_never_holds_the_one_before_it(self):
        """mem1: `shown` copied the whole run, its earlier snapshot too, a chain as long as the run."""
        held, _out = self.spy_runs(ticks=5)
        self.assertEqual(len(held), 5)
        for state in held:
            self.assertNotIn("snapshot", state["snapshot"]["shown"])

    def test_the_host_map_forgets_a_session_a_read_after_it_left(self):
        """mem1: the map held every sid since the start; now this read's and the previous read's."""
        gone = kit.sid("stuck-nowake")

        def vanish():
            with open(self.ps_path, "w", encoding="utf-8") as fh:
                fh.write("".join(line for line in self.ps_text.splitlines(True) if " 5892 " not in line))
            shutil.rmtree(self.session_dir("stuck-nowake"))

        held, out = self.spy_runs("--every", "300", between=[vanish, lambda: None], ticks=3)
        self.assertIn(gone, held[0]["hosts"])
        self.assertIn(gone, held[1]["hosts"], "the previous read's sid, for this read's gone line")
        self.assertNotIn(gone, held[2]["hosts"])
        self.assertNotIn(gone, [s["sid"] for s in held[1]["snapshot"]["shown"]["all_sessions"]])
        uok = report.unicode_ok()
        dot = "·" if uok else "."
        glyph = report.host_badge({"host": "claude"}, unicode_ok=uok)[0]
        self.assertEqual(" ".join(block(screens(out)[1], "CHANGES")[0].split()),
                         "%s 12:05 %s alpha/7c140b88 stuck: missed wake → gone" % (dot, glyph))

    def test_the_memory_a_run_keeps_stays_flat(self):
        """mem1: from read 10 to read 30 the run keeps under 512 KB more.

        Measured on these fixtures: before the chain was cut, about 214 KB a
        read, 4.08 MB across these 20 reads; after it, 24 to 28 KB across
        them, caches settling. Each measure follows a `gc.collect()`, so garbage
        not yet collected is not counted, and the screens go to a sink that
        keeps nothing, so the captured output is not counted either.
        """
        class Sink(io.StringIO):
            def write(self, text):
                return len(text)

        real_tick = watch.tick
        traced = []

        def spy(args, now, previous, run=None):
            out = real_tick(args, now, previous, run)
            gc.collect()
            traced.append(tracemalloc.get_traced_memory()[0])
            return out

        tracemalloc.start()
        try:
            with mock.patch.object(watch, "tick", spy), mock.patch.object(watch, "sleep", lambda _s: None), \
                    contextlib.redirect_stdout(Sink()), contextlib.redirect_stderr(Sink()):
                code = cli.main(["watch", "--ticks", "30"] + self.hooks())
        finally:
            tracemalloc.stop()
        self.assertEqual(code, 0)
        self.assertEqual(len(traced), 30)
        kept = traced[29] - traced[9]
        self.assertLess(kept, 512 * 1024, "read 10 to read 30 kept %.1f KB" % (kept / 1024))

    def test_a_tool_sighting_is_appended_only_when_new(self):
        def misshape():
            with open(os.path.join(self.session_dir("busy"), "turn-ended.json"), "w", encoding="utf-8") as fh:
                fh.write("[]")

        code, _out, err, _calls = self.watch(between=misshape)
        self.assertEqual(code, 0, err)
        added = self.lines()[14:]
        self.assertEqual([a["kind"] for a in added], ["tool"])
        self.assertTrue(added[0]["what"].startswith("turn-ended.json misshapen"), added[0]["what"])
        tools = [line["what"] for line in self.lines() if line["kind"] == "tool"]
        self.assertEqual(sum(1 for what in tools if "stalled at RESPAWN" in what), 1)

    def test_a_second_sessions_identical_sighting_is_its_own_line(self):
        def misshape(label):
            with open(os.path.join(self.session_dir(label), "turn-ended.json"), "w", encoding="utf-8") as fh:
                fh.write("[]")

        misshape("busy")
        code, _out, err, _calls = self.watch(between=lambda: misshape("idle"))
        self.assertEqual(code, 0, err)
        tools = [line for line in self.lines() if line["kind"] == "tool"]
        self.assertEqual(len(tools), 3)
        self.assertEqual(sorted(os.path.basename(os.path.dirname(t["evidence"][0]["path"]))[:8]
                                for t in tools if t["what"].startswith("turn-ended.json misshapen")),
                         [kit.sid("idle")[:8], kit.sid("busy")[:8]])

    def test_ctrl_c_exits_0_with_the_stopped_line(self):
        with mock.patch.object(watch, "sleep", side_effect=KeyboardInterrupt):
            code, out, err = self.cli("watch", "--ticks", "5", *self.hooks())
        self.assertEqual(code, 0, err)
        self.assertEqual(out.splitlines()[-1], "watch: stopped at 12:00 after 1 read")
        self.assertEqual(err, "")

    def test_a_tty_clears_and_a_pipe_does_not(self):
        tty_env = {"TERM": "xterm-256color", "COLORTERM": "", "CI": "",
                   "CLI_ACCESSIBLE": "", "AGENTIK_OBSERVER_ACCESSIBLE": ""}
        with mock.patch.dict(os.environ, tty_env):
            os.environ.pop("NO_COLOR", None)
            screen = Terminal()
            with mock.patch.object(watch, "sleep"), contextlib.redirect_stdout(screen):
                code = cli.main(["watch", "--ticks", "2"] + self.hooks())
            self.assertEqual(code, 0)
            val = screen.getvalue()
            self.assertEqual(val.count(watch.CLEAR), 2)
            self.assertEqual(val.count(watch.SYNC_BEGIN), 2)
            self.assertEqual(val.count(watch.SYNC_END), 2)
            self.assertTrue(val.startswith(watch.HIDE_CURSOR + watch.SYNC_BEGIN + watch.CLEAR))
            self.assertTrue(val.endswith(watch.SHOW_CURSOR))

            # Stop redraws on --plain, TERM=dumb, CI, and --accessible even on a TTY
            for extra_env, extra_args in (
                ({}, ["--plain"]),
                ({"TERM": "dumb"}, []),
                ({"CI": "1"}, []),
                ({}, ["--accessible"]),
            ):
                scr = Terminal()
                with mock.patch.dict(os.environ, extra_env), \
                        mock.patch.object(watch, "sleep"), contextlib.redirect_stdout(scr):
                    c = cli.main(["watch", "--ticks", "2"] + extra_args + self.hooks())
                self.assertEqual(c, 0)
                self.assertNotIn(watch.SYNC_BEGIN, scr.getvalue(), (extra_env, extra_args))
                self.assertNotIn(watch.CLEAR, scr.getvalue(), (extra_env, extra_args))
                self.assertNotIn(watch.HIDE_CURSOR, scr.getvalue(), (extra_env, extra_args))

            # Cursor restored on KeyboardInterrupt
            scr_int = Terminal()
            with mock.patch.object(watch, "sleep", side_effect=KeyboardInterrupt), \
                    contextlib.redirect_stdout(scr_int):
                c_int = cli.main(["watch", "--ticks", "5"] + self.hooks())
            self.assertEqual(c_int, 0)
            self.assertIn(watch.HIDE_CURSOR, scr_int.getvalue())
            self.assertIn(watch.SHOW_CURSOR, scr_int.getvalue())

        code, out, err, _calls = self.watch()
        self.assertEqual(code, 0, err)
        self.assertNotIn("\x1b", out)
        first, second = screens(out)
        self.assertIn("read 1 \u00b7", header(first))
        self.assertIn("read 2 \u00b7", header(second))

    def test_a_failed_read_mid_run_continues(self):
        away = self.session_root + ".away"
        moves = [(self.session_root, away), (away, self.session_root)]

        def fake_sleep(_seconds):
            os.rename(*moves.pop(0))

        with mock.patch.object(watch, "sleep", side_effect=fake_sleep):
            code, out, err = self.cli("watch", "--every", "60", "--ticks", "3", *self.hooks())
        self.assertEqual(code, 0, err)
        self.assertEqual(err.splitlines(), ["watch: read 2 failed: the session state root is not readable: %s; "
                                            "next in 60 s" % self.session_root])
        self.assertNotIn("read 2 \u00b7", out)
        self.assertEqual(len(screens(out)), 2)
        self.assertIn("read 3 \u00b7 every 60 s", header(screens(out)[1]))
        dot = "\u00b7" if report.unicode_ok() else "."
        self.assertEqual(block(screens(out)[1], "CHANGES"), [" %s baseline at 12:00: 13 sessions" % dot])
        self.assertEqual(len(self.lines()), 14)

    def test_an_out_of_range_stamp_mid_run_is_a_sighting_not_a_crash(self):
        activity = os.path.join(self.session_dir("busy"), "activity.json")

        def millis():
            with open(activity, "w", encoding="utf-8") as fh:
                json.dump({"event": "PreToolUse", "tool": "Bash", "at": kit.NOW * 1000 + 60000}, fh)

        code, out, err, calls = self.watch(between=millis, ticks=3)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(calls), 2)
        self.assertTrue(screens(out)[-1].startswith("Observer 12:02 "), out[-300:])
        self.assertIn("read 3 \u00b7", header(screens(out)[-1]))
        self.assertNotIn("Traceback", out + err)
        tools = [line for line in self.lines()[14:] if line["kind"] == "tool"]
        self.assertEqual([(t["what"], t["evidence"][0]["path"]) for t in tools],
                         [("activity.json misshapen: no epoch at", activity)])

    def test_a_later_read_that_raises_anything_continues(self):
        real = watch.record.sightings
        raised = []

        def once(*args):
            if len(raised) == 0 and watch.sleep.call_count == 1:
                raised.append(1)
                raise ValueError("year must be in 1..9999")
            return real(*args)

        with mock.patch.object(watch, "sleep"), \
                mock.patch.object(watch.record, "sightings", side_effect=once):
            code, out, err = self.cli("watch", "--every", "60", "--ticks", "3", *self.hooks())
        self.assertEqual(code, 0, err)
        self.assertEqual(err.splitlines(), ["watch: read 2 failed: ValueError: year must be in 1..9999; next in 60 s"])
        self.assertTrue(screens(out)[-1].startswith("Observer 12:02 "), out[-300:])
        self.assertIn("read 3 \u00b7", header(screens(out)[-1]))

    def test_first_record_failure_exits_one_with_doctor_remedy(self):
        for error in (guard.GuardError("outside"), OSError("full")):
            with self.subTest(error=error), mock.patch.object(record, "append", side_effect=error):
                code, out, err, calls = self.watch()
                self.assertEqual((code, out, calls), (1, "", []))
                self.assertIn("agentik-observer doctor", err)

    def test_first_usage_error_exits_two(self):
        with mock.patch.object(watch, "tick", side_effect=cli.UsageError("bad input")):
            code, out, err, calls = self.watch()
        self.assertEqual((code, out, calls), (2, "", []))
        self.assertIn("agentik-observer watch --help", err)

    def test_a_first_read_that_fails_exits_3(self):
        os.rename(self.session_root, self.session_root + ".away")
        code, out, err, calls = self.watch()
        self.assertEqual((code, out, calls), (3, "", []))
        self.assertIn("the session state root is not readable", err)
        self.assertEqual(self.lines(), [])


    # ---- slice 3: the live screen ----------------------------------------------

    def test_the_five_blocks_render_from_the_fixtures_on_a_pipe(self):
        code, out, err, _calls = self.watch(ticks=1)
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("Observer 12:00 UTC  13 sessions \u00b7 4 stuck \u00b7 1 limited"), lines[0])
        self.assertEqual(lines[1], "read 1 \u00b7 every 60 s \u00b7 Ctrl-C stops".rjust(watch.WIDTH))
        self.assertEqual([line for line in lines if line in watch.BLOCKS], list(watch.BLOCKS))
        rows = block(out, "SESSIONS")
        self.assertTrue(rows[-1].startswith(" hosts: "))
        data_rows = rows[:-1]
        uok = report.unicode_ok()
        conns = (report.tree_conn(False, unicode_ok=uok), report.tree_conn(True, unicode_ok=uok))
        top_rows = [r for r in data_rows if not r.lstrip().startswith(conns)]
        self.assertEqual(len(top_rows), 13)
        self.assertEqual(len(data_rows), 14)
        for r in top_rows[:4]:
            self.assertIn(" stuck: ", r)
        self.assertIn(" limited ", top_rows[4])
        self.assertIn(" busy ", top_rows[-1])
        self.assertTrue(any("next: " in row for row in top_rows), top_rows)
        dot = "\u00b7" if report.unicode_ok() else "."
        self.assertEqual(block(out, "CHANGES"), [" %s baseline at 12:00: 13 sessions" % dot])
        self.assertEqual(len(block(out, "TOOLS")), 1)
        self.assertIn("stalled at RESPAWN", block(out, "TOOLS")[0])
        self.assertEqual(block(out, "TOOLS")[0].count("RESPAWN"), 1, block(out, "TOOLS"))
        self.assertEqual(block(out, "TOOLS")[0].count("alpha-orchestrator"), 1, block(out, "TOOLS"))
        self.assertTrue(all(len(line) <= watch.WIDTH for line in rows), rows)

    def test_a_paste_line_is_whole_where_the_you_line_is_cut(self):
        code, out, err, _calls = self.watch(ticks=1)
        self.assertEqual(code, 0, err)
        you = block(out, "YOU")
        at = [n for n, line in enumerate(you) if "stalled at RESPAWN" in line][0]
        self.assertEqual(len(you[at]), watch.WIDTH)
        self.assertTrue(you[at].endswith("\u2026"), you[at])
        paste = you[at + 1].strip()
        self.assertTrue(paste.startswith("cd ") and " && agentik session run --chain alpha-orchestrator -- " in paste)
        self.assertTrue(shlex.split(paste)[-1].startswith("/loop ") and paste.endswith("and the act named.'"), paste)
        self.assertGreater(len(you[at + 1]), watch.WIDTH)
        ask_cmd = "agentik " + "decis" + "ions ask 2"
        self.assertTrue(any(line.strip().endswith("&& " + ask_cmd) for line in you), you)

    def test_a_narrow_width_cuts_next_and_never_the_paste_line(self):
        for width in (72, 240):
            with mock.patch.object(watch, "width", return_value=width):
                code, out, err, _calls = self.watch(ticks=1)
            self.assertEqual(code, 0, err)
            rows = block(out, "SESSIONS")
            self.assertTrue(all(len(row) <= width for row in rows), (width, rows))
            pastes = [line.strip() for line in block(out, "YOU") if line.startswith(" " * 4)]
            self.assertTrue(any(p.startswith("/loop ") and p.endswith("and the act named.") for p in pastes), pastes)
            self.assertTrue(any(len(p) > width or width > 200 for p in pastes))
            if width > 200:
                self.assertTrue(any("next: Act 3, the importer's dry run" in row for row in rows), rows)
            else:
                self.assertFalse(any("next: Act 3, the importer's dry run" in row for row in rows), rows)

    def test_changes_holds_this_runs_lines_newest_first_the_baseline_first(self):
        def limit():
            with open(os.path.join(self.session_dir("busy"), "limited.json"), "w", encoding="utf-8") as fh:
                json.dump({"at": kit.NOW + 60, "error": "rate_limit"}, fh)

        os.makedirs(self.observer_state)
        with open(os.path.join(self.observer_state, "record.jsonl"), "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": "2026-10-16T11:00:00+00:00", "kind": "tool", "tool": "earlier",
                                 "what": "a line of an earlier run", "evidence": []}) + "\n")
        with mock.patch.object(record, "read", side_effect=AssertionError("watch read the record")):
            code, out, err, _calls = self.watch("--every", "300", between=[limit, lambda: None], ticks=3)
        self.assertEqual(code, 0, err)
        reads = [[" ".join(line.split()) for line in block(screen, "CHANGES")] for screen in screens(out)]
        uok = report.unicode_ok()
        dot = "\u00b7" if uok else "."
        glyph = report.host_badge({"host": "claude"}, unicode_ok=uok)[0]
        self.assertEqual(reads[0], ["%s baseline at 12:00: 13 sessions" % dot])
        self.assertEqual(reads[1], ["%s 12:05 %s alpha/7f58567f busy \u2192 limited: rate_limit" % (dot, glyph),
                                    "%s baseline at 12:00: 13 sessions" % dot])
        self.assertEqual(reads[2], reads[1])
        self.assertNotIn("a line of an earlier run", out)

    def test_no_color_strips_the_escapes(self):
        def run(env, extra=()):
            base = {"TERM": "xterm", "COLORTERM": "", "CI": "",
                    "CLI_ACCESSIBLE": "", "AGENTIK_OBSERVER_ACCESSIBLE": ""}
            base.update(env)
            screen = Terminal()
            with mock.patch.dict(os.environ, base), mock.patch.object(watch, "sleep"), \
                    contextlib.redirect_stdout(screen):
                os.environ.pop("NO_COLOR", None)
                os.environ.update({k: v for k, v in env.items() if k == "NO_COLOR"})
                code = cli.main(["watch", "--ticks", "2"] + list(extra) + self.hooks())
            self.assertEqual(code, 0)
            return screen.getvalue()

        painted = run({})
        self.assertTrue(painted.startswith(watch.HIDE_CURSOR + watch.SYNC_BEGIN + watch.CLEAR), painted[:30])
        self.assertIn(watch.BOLD + "YOU" + watch.RESET, painted)
        self.assertIn(watch.RED + "stuck: respawn" + watch.RESET, painted)
        self.assertIn(watch.YELLOW + "waiting on you" + watch.RESET, painted)

        nc = run({"NO_COLOR": "1"})
        self.assertIsNone(re.search(r"\x1b\[[0-9;]*m", nc))
        self.assertEqual(term.visible(painted), term.visible(nc))

        plain = run({}, extra=("--plain",))
        self.assertNotIn("\x1b", plain)
        self.assertEqual(plain.count("\nYOU\n"), 2)
        self.assertTrue(plain.startswith("Observer "), plain[:20])
        self.assertEqual(plain.count("\n\nObserver "), 1)

    def test_every_defaults_to_60(self):
        self.assertEqual(cli.build_parser().parse_args(["watch"]).every, 60)
        _code, out, _err = self.cli("watch", "--help")
        self.assertIn("(default 60)", out)


class TestMeterLag(kit.FixtureCase):
    def test_a_growing_meter_lag_is_one_sighting(self):
        # the refuter's F3: a busy session whose meter falls further behind each read records it once
        sessions, _meta = self.gather()
        s = sessions[kit.sid("busy")]
        start = s["activity"]["at"]
        s["meter"] = dict(s.get("meter") or {}, ts_at=start - 690)
        previous, appended = None, []
        for read in range(3):
            now = kit.NOW + read * 60
            s["activity"] = dict(s["activity"], at=start + read * 60)
            v = verdict.decide(s, now)
            self.assertEqual(v.name, "busy", v)
            lines = {s["sid"]: record.session_line(s, v, now)}
            seen = record.sightings([s], {s["sid"]: v}, now)
            self.assertEqual(len(seen), 1, seen)
            out = watch.changes(previous, (lines, seen), [s], now)
            appended.append([o["what"] for o in out if o.get("kind") == "tool"])
            previous = (lines, seen)
        self.assertEqual(len(appended[0]), 1, appended)
        self.assertTrue(watch.METER_LAG.match(appended[0][0]), appended[0][0])
        self.assertEqual(appended[1:], [[], []])


class TestScreen(unittest.TestCase):
    def test_the_screen_is_pure_and_names_nothing_when_quiet(self):
        sessions = [{"sid": "%08d-0000-4000-8000-000000000000" % n, "repo_name": name,
                     "charter": {"next_act": "Act %d, the next step" % n}, "helpers": []}
                    for n, name in ((1, "gamma"), (2, "delta"))]
        verdicts = {sessions[0]["sid"]: verdict.Verdict("busy", "activity 1 min", "", [], []),
                    sessions[1]["sid"]: verdict.Verdict("busy", "activity 2 min", "", [], ["past 80%"])}
        meta = {"reads": 1, "every": 60, "tools": [], "earlier": []}
        out = watch.screen(sessions, verdicts, [], [], None, kit.NOW, meta, 100, False)
        self.assertEqual(out, watch.screen(sessions, verdicts, [], [], None, kit.NOW, meta, 100, False))
        at = verdict.hhmm(kit.NOW)
        self.assertTrue(out[0].startswith("Observer %s  2 sessions \u00b7 2 busy \u00b7 nothing stuck" % report.clock(kit.NOW)), out[0])
        self.assertEqual(len(out[0]), 100)
        self.assertEqual(out[2:5], ["YOU", " nothing", ""])
        badge = report.format_badge({"host": "claude"}, unicode_ok=report.unicode_ok())
        self.assertEqual([" ".join(line.split()) for line in out[6:8]],
                         ["%s delta busy 80%% activity 2 min next: Act 2, the next step" % badge,
                          "%s gamma busy activity 1 min next: Act 1, the next step" % badge])
        dot = "\u00b7" if report.unicode_ok() else "."
        self.assertEqual(out[-5:], ["CHANGES", " %s baseline at %s: 2 sessions" % (dot, at), "", "TOOLS", " none"])

    def test_the_header_folds_its_right_part_only_when_the_two_pass_the_width(self):
        sessions = [{"sid": "%08d-0000-4000-8000-000000000000" % n, "repo_name": "repo%d" % n, "helpers": []}
                    for n in range(3)]
        verdicts = {s["sid"]: verdict.Verdict(name, "", "", [], [])
                    for s, name in zip(sessions, ("stuck", "waiting on a helper", "idle"))}
        meta = {"reads": 12, "every": 60, "tools": [], "earlier": []}
        wide = watch.screen(sessions, verdicts, [], [], None, kit.NOW, meta, 160, False)
        self.assertEqual(len(wide[0]), 160)
        self.assertTrue(wide[0].endswith("read 12 \u00b7 every 60 s \u00b7 Ctrl-C stops"), wide[0])
        self.assertEqual(wide[1], "")
        narrow = watch.screen(sessions, verdicts, [], [], None, kit.NOW, meta, 80, False)
        left = wide[0].split("  read 12")[0].rstrip()
        self.assertEqual(narrow[:2], [left, "read 12 \u00b7 every 60 s \u00b7 Ctrl-C stops".rjust(80)])
        self.assertEqual(narrow[2:], wide[1:])  # no other line changes

    def test_tools_prints_one_line_per_distinct_tool_and_what(self):
        stall = {"kind": "tool", "tool": "agentik-session", "what": "chain gamma stalled at RESPAWN: "
                 "RESPAWN written 11:20 (39 min), no restart of chain gamma"}
        meta = {"reads": 1, "every": 60, "tools": [stall, dict(stall)], "earlier": []}
        out = watch.screen([], {}, [], [], None, kit.NOW, meta, 100, False)
        self.assertEqual(out[out.index("TOOLS") + 1:], [" chain gamma stalled at RESPAWN: written 11:20 (39 min), no restart"])

    def test_on_one_surface_a_colored_screen_stripped_is_the_no_color_screen_header_included(self):
        # The header's form follows the surface (a TTY, the interactive view), never color.
        sessions = [{"sid": "%08d-0000-4000-8000-000000000000" % n, "repo_name": "repo%d" % n, "helpers": []}
                    for n in range(3)]
        verdicts = {s["sid"]: verdict.Verdict(name, "", "", [], [])
                    for s, name in zip(sessions, ("stuck", "waiting on you", "busy"))}
        ansi = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
        surfaces = (("pipe", io.StringIO(), False), ("tty", Terminal(), False), ("interactive", io.StringIO(), True))
        heads = {}
        for name, stdout, interactive in surfaces:
            meta = {"reads": 1, "every": 60, "tools": [], "earlier": [], "unicode_ok": True,
                    "interactive": interactive}
            with self.subTest(surface=name), mock.patch.object(watch.sys, "stdout", stdout):
                colored = watch.screen(sessions, verdicts, [], [], None, kit.NOW, meta, 100, True)
                plain = watch.screen(sessions, verdicts, [], [], None, kit.NOW, meta, 100, False)
                self.assertNotEqual(colored, plain)  # the colored screen carries escapes
                self.assertEqual([ansi.sub("", line) for line in colored], plain)
                heads[name] = plain[0]
        self.assertIn("3 sessions", heads["pipe"])
        self.assertNotIn("3 sessions", heads["tty"])  # a TTY takes the compact glyph summary
        self.assertNotIn("3 sessions", heads["interactive"])

    def test_an_empty_live_set_keeps_the_headers_dot(self):
        head = watch.screen([], {}, [], [], None, kit.NOW, {"reads": 1, "every": 60}, 100, False)[0]
        self.assertIn("0 sessions \u00b7 nothing stuck", head)
        self.assertTrue(head.startswith("Observer %s  0 sessions \u00b7 nothing stuck " % report.clock(kit.NOW)), head)


class TestChanges(unittest.TestCase):
    def test_a_count_a_rule_letter_and_a_chain_are_recorded_and_busy_by_its_name(self):
        pairs = {"w": ("waiting on you", "WAITING 2: the served plan", "WAITING 3: the served plan"),
                 "r": ("stuck", "(a) RESPAWN written 11:20 (40 min), no restart of chain alpha",
                       "(b) a Bash call open since 11:10 (49 min)"),
                 "c": ("stuck", "(a) RESPAWN written 11:20 (40 min), no restart of chain alpha",
                       "(a) RESPAWN written 11:20 (45 min), no restart of chain beacon"),
                 "a": ("stuck", "(a) RESPAWN written 11:20 (40 min), no restart of chain alpha",
                       "(a) RESPAWN written 11:20 (45 min), no restart of chain alpha"),
                 "b": ("busy", "turn-ended 1 min", "night 7 running row 4"),
                 "h": ("waiting on a helper", "2 open calls", "3 open calls"),
                 "i": ("idle", "asleep since 11:20, wake due by 12:00", "asleep since 11:50, wake due by 12:30")}
        before = {sid: self.line(sid, name, old) for sid, (name, old, _new) in pairs.items()}
        after = {sid: self.line(sid, name, new) for sid, (name, _old, new) in pairs.items()}
        out = watch.changes((before, []), (after, []), [{"sid": sid} for sid in sorted(pairs)], kit.NOW)
        self.assertEqual([o["session"]["sid"] for o in out], ["c", "r", "w"])

    def line(self, sid, name, why):
        return {"ts": "t0", "kind": "session", "session": {"sid": sid, "chain": "c", "repo": "r"},
                "verdict": name, "why": why, "level": "", "evidence": []}

    def test_only_the_ages_verdict_writes_are_masked(self):
        for minutes in list(range(0, 300)) + [1440, 6000]:
            written = verdict.age(kit.NOW, kit.NOW - minutes * 60)
            self.assertTrue(verdict.AGE_RE.fullmatch("(%s)" % written), written)
            self.assertEqual(verdict.AGE_RE.sub("N", "quiet %s" % written), "quiet N")
        for other in ("(120 min)", "(1 h)", "(05 min)", "5 min", "50 min", "2 h"):
            self.assertIsNone(verdict.AGE_RE.fullmatch(other), other)
        self.assertFalse(hasattr(watch, "AGE") or hasattr(watch, "AGE_PAREN"))
        pairs = {"w": ("waiting on you", "WAITING 3: rerun after 5 min", "WAITING 3: rerun after 50 min"),
                 "b": ("stuck", "(b) a Bash call open since 11:10 (49 min)", "(b) a Bash call open since 11:10 (50 min)"),
                 "c": ("stuck", "(c) wind-down at 91.0% and quiet 43 min", "(c) wind-down at 91.0% and quiet 2 h"),
                 "q": ("waiting on you", "a question in the selector (1 min)", "a question in the selector (3 min)")}
        before = {sid: self.line(sid, name, old) for sid, (name, old, _new) in pairs.items()}
        after = {sid: self.line(sid, name, new) for sid, (name, _old, new) in pairs.items()}
        out = watch.changes((before, []), (after, []), [{"sid": sid} for sid in sorted(pairs)], kit.NOW)
        self.assertEqual([o["session"]["sid"] for o in out], ["w"])

    def test_changes_masks_the_ages_and_ends_a_vanished_session(self):
        before = {"a": self.line("a", "busy", "activity 2 min"), "b": self.line("b", "idle", "asleep since 11:20")}
        after = {"a": self.line("a", "busy", "activity 7 min")}
        out = watch.changes((before, []), (after, []), [{"sid": "a"}], kit.NOW)
        self.assertEqual([(o["session"]["sid"], o["verdict"], o["why"]) for o in out],
                         [("b", "gone", watch.VANISHED)])
        self.assertEqual(out[0]["session"], {"sid": "b", "chain": "c", "repo": "r"})



class TestWatchHeadline(kit.FixtureCase):
    """band-r1 §2 and §6 lines 2 and 4; F8 and F9: watch writes headline.json after each read's append."""

    def headline(self):
        with open(os.path.join(self.observer_state, "headline.json"), encoding="utf-8") as fh:
            return fh.read()

    def run_watch(self, steps, ticks=2):
        def fake_sleep(_seconds):
            if steps:
                steps.pop(0)()

        with mock.patch.object(watch, "sleep", side_effect=fake_sleep):
            return self.cli("watch", "--every", "60", "--ticks", str(ticks), *self.hooks())

    def test_each_read_writes_the_headline(self):
        seen = []
        code, _out, err = self.run_watch([lambda: seen.append(json.loads(self.headline()))])
        self.assertEqual(code, 0, err)
        self.assertEqual([seen[0]["at"], json.loads(self.headline())["at"]], [kit.NOW, kit.NOW + 60])
        self.assertEqual(json.loads(self.headline())["writer"], "watch")

    def test_a_failed_second_read_leaves_the_file_byte_for_byte(self):
        kept = []
        away = self.session_root + ".away"

        def first():
            kept.append(self.headline())
            os.rename(self.session_root, away)

        code, _out, err = self.run_watch([first])
        self.assertEqual(code, 0, err)
        self.assertIn("watch: read 2 failed", err)
        self.assertEqual(self.headline(), kept[0])

    def test_a_headline_error_prints_its_line_and_the_read_counts(self):
        real = watch.headline.write
        calls = []

        def flaky(facts):
            calls.append(facts)
            if len(calls) == 1:
                raise OSError("disk full")
            real(facts)

        with mock.patch.object(watch.headline, "write", side_effect=flaky):
            code, out, err = self.run_watch([], ticks=2)
        self.assertEqual(code, 0, err)
        self.assertEqual(err.splitlines(), ["watch: headline.json was not written: disk full"])
        self.assertIn("read 2 \u00b7 every 60 s", out)
        with open(os.path.join(self.observer_state, "record.jsonl"), encoding="utf-8") as fh:
            self.assertEqual(len(fh.readlines()), 14, "the baseline once; no record line repeats")
        self.assertEqual(json.loads(self.headline())["at"], kit.NOW + 60)

    def test_on_a_tty_the_headline_error_line_follows_the_screen(self):
        """slice-5 review F1: the clear never wipes it; stdout and stderr share one terminal, as on a pty."""
        tty_env = {"TERM": "xterm-256color", "COLORTERM": "", "CI": "",
                   "CLI_ACCESSIBLE": "", "AGENTIK_OBSERVER_ACCESSIBLE": ""}
        term_buf = Terminal()
        with mock.patch.dict(os.environ, tty_env), \
                mock.patch.object(watch, "sleep"), \
                mock.patch.object(watch.headline, "write", side_effect=OSError("disk full")), \
                contextlib.redirect_stdout(term_buf), contextlib.redirect_stderr(term_buf):
            os.environ.pop("NO_COLOR", None)
            code = cli.main(["watch", "--every", "60", "--ticks", "2"] + self.hooks())
        self.assertEqual(code, 0)
        cleaned = (term_buf.getvalue()
                   .replace(watch.SYNC_BEGIN, "")
                   .replace(watch.SYNC_END, "")
                   .replace(watch.SHOW_CURSOR, ""))
        shown = cleaned.split(watch.CLEAR)
        self.assertEqual(len(shown), 3, "two cleared screens")
        for screen in shown[1:]:
            self.assertTrue(screen.startswith("Observer "), "each clear opens a screen")
            self.assertEqual(screen.splitlines()[-1], "watch: headline.json was not written: disk full")


class TestHeapMove(kit.FixtureCase):
    """mem1: past `HEAP_GROWTH` times read 5's allocated blocks, YOU carries a restart move."""

    def run_watch(self, blocks, ticks=7):
        """Run watch, `sys.getallocatedblocks` giving `blocks[n]` at read n + 1; the YOU blocks, record and headline."""
        counts = iter(blocks)
        with mock.patch.object(watch.sys, "getallocatedblocks", side_effect=lambda: next(counts)), \
                mock.patch.object(watch, "sleep", lambda _s: None):
            code, out, err = self.cli("watch", "--every", "60", "--ticks", str(ticks), *self.hooks())
        self.assertEqual(code, 0, err)
        state = {}
        for name in ("record.jsonl", "headline.json"):
            path = os.path.join(self.observer_state, name)
            with open(path, encoding="utf-8") as fh:
                state[name] = fh.read()
            os.remove(path)
        return [block(screen, "YOU") for screen in screens(out)], state

    def test_the_move_comes_past_the_multiple(self):
        grown, grown_state = self.run_watch([900, 950, 1000, 1000, 1000, 3999, 4100])
        moves = [[line for line in you if "heap" in line] for you in grown]
        self.assertEqual(moves[:6], [[]] * 6, "read 5 sets the baseline; 3999 is under 4 times it")
        self.assertEqual(len(moves[6]), 1)
        self.assertIn("own heap grew 4.1x since read 5 - restart: Ctrl-C, then the line below",
                      " ".join(moves[6][0].split()))
        self.assertTrue(moves[6][0].split()[1] == "watch", moves[6][0])
        paste = grown[6][grown[6].index(moves[6][0]) + 1]
        self.assertEqual(paste.strip(), "agentik-observer watch")

        _flat, flat_state = self.run_watch([1000] * 7)
        self.assertEqual(grown_state, flat_state, "neither the record nor headline.json carries the move")

    def test_the_move_stays_for_the_rest_of_the_run(self):
        you, _state = self.run_watch([1000] * 5 + [5000, 1000, 1000], ticks=8)
        self.assertEqual([any("heap grew 5.0x" in line for line in block_) for block_ in you],
                         [False] * 5 + [True] * 3)

    def test_no_move_while_the_heap_stays_under_the_multiple(self):
        you, _state = self.run_watch([1000] * 4 + [1000 + 100 * n for n in range(26)], ticks=30)
        self.assertEqual(len(you), 30)
        self.assertFalse(any("heap" in line for block_ in you for line in block_))


if __name__ == "__main__":
    unittest.main()
