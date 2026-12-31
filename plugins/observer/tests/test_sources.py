"""The sources (observer-r1 sections 3.2 and 7; criterion 5)."""
import json
import os
import unittest
from unittest import mock

from observer import guard, sources
from tests import kit

NOW = kit.NOW


class TestProcesses(kit.FixtureCase):
    def rows(self):
        return {row["pid"]: row for row in sources.processes(self.ps_text)}

    def test_sids_from_session_id_and_resume(self):
        rows = self.rows()
        self.assertEqual(rows[5121]["sid"], kit.sid("busy"))
        self.assertEqual(rows[5780]["sid"], kit.sid("resumed"))
        self.assertTrue(rows[5780]["resumed"])
        self.assertEqual(rows[5560]["model"], "opus")

    def test_a_shell_holding_the_text_is_not_a_claude(self):
        rows = self.rows()
        self.assertFalse(rows[6230]["claude"])
        self.assertFalse(rows[1964]["claude"])
        claudes = [r for r in rows.values() if r["claude"]]
        self.assertEqual(sum(1 for r in claudes if not r["sid"]), 1)
        self.assertNotIn(kit.sid("gone"), {r["sid"] for r in claudes})

    def test_the_launcher_and_its_chain(self):
        rows = self.rows()
        self.assertEqual(rows[5121]["launcher"]["chain"], "alpha-orchestrator")
        self.assertEqual(rows[5121]["launcher"]["pid"], 5120)
        self.assertEqual(rows[5341]["launcher"]["chain"], None)
        self.assertEqual(rows[5670]["launcher"]["pid"], 5669)
        self.assertIsNone(rows[5560]["launcher"])
        self.assertEqual(rows[5121]["glob"], "history/sittings/*-orient.md")
        self.assertTrue(rows[5121]["loop"].startswith("/loop Continue"))

    def test_the_launcher_keeps_the_text_after_its_double_dash(self):
        rows = self.rows()
        args = rows[5670]["launcher"]["args"]
        self.assertTrue(args.startswith("--model fable /loop Continue from the Next act"), args)
        self.assertEqual(args, "--model fable " + rows[5670]["loop"])
        self.assertTrue(rows[5341]["launcher"]["args"].startswith("--model sonnet /loop"))
        bare = self.ps_text.replace("--chain alpha-orchestrator -- --model fable", "--chain alpha-orchestrator", 1)
        rows = {row["pid"]: row for row in sources.processes(bare)}
        self.assertIsNone(rows[5121]["launcher"]["args"])

    def test_elapsed(self):
        self.assertEqual(sources.etime_seconds("15-22:51:12"), 15 * 86400 + 22 * 3600 + 51 * 60 + 12)
        self.assertEqual(sources.etime_seconds("45:02"), 45 * 60 + 2)
        self.assertIsNone(sources.etime_seconds("x"))


class TestSessionDir(kit.FixtureCase):
    def test_stamps_as_epoch_floats(self):
        files = sources.session_dir(self.session_root, kit.sid("waiting-helper"))
        self.assertTrue(files["readable"])
        for key in ("activity", "helper_activity", "turn_ended"):
            self.assertIsInstance(files[key]["at"], float, key)
        self.assertEqual(len(files["calls"]), 1)
        self.assertIsInstance(files["meter"]["ts_at"], float)
        self.assertIsInstance(files["meter"]["started_at"], float)
        self.assertIsNone(files["limited"])
        self.assertEqual(files["errors"], [])

    def test_born_is_the_earliest_time_of_a_stampless_dir(self):
        # nice-1 ruling 2: a stampless directory's age is read from it; a stamped one carries none.
        folder = self.session_dir("nostamps")
        times = {"meter.json": NOW - 900, "request.json": NOW - 300}
        for name, at in times.items():
            os.utime(os.path.join(folder, name), (at, at))
        os.utime(folder, (NOW - 200, NOW - 200))
        self.assertEqual(sources.session_dir(self.session_root, kit.sid("nostamps"))["born"], NOW - 900)
        self.assertIsNone(sources.session_dir(self.session_root, kit.sid("busy"))["born"])

    def test_a_misshapen_stamp_is_noted(self):
        path = os.path.join(self.session_dir("busy"), "turn-ended.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write('{"at": "soon"}')
        files = sources.session_dir(self.session_root, kit.sid("busy"))
        self.assertIsNone(files["turn_ended"])
        self.assertEqual([e["path"] for e in files["errors"]], [path])

    def test_an_out_of_range_epoch_is_misshapen(self):
        activity = os.path.join(self.session_dir("busy"), "activity.json")
        turn_ended = os.path.join(self.session_dir("busy"), "turn-ended.json")
        with open(activity, "w", encoding="utf-8") as fh:
            json.dump({"event": "PreToolUse", "tool": "Bash", "at": kit.NOW * 1000 + 60000}, fh)
        with open(turn_ended, "w", encoding="utf-8") as fh:
            fh.write('{"at": 1e300}')
        files = sources.session_dir(self.session_root, kit.sid("busy"))
        self.assertIsNone(files["activity"])
        self.assertIsNone(files["turn_ended"])
        self.assertEqual(sorted((e["path"], e["what"]) for e in files["errors"]),
                         [(activity, "misshapen: no epoch at"), (turn_ended, "misshapen: no epoch at")])
        for value in (kit.NOW * 1000, 1e300, 10 ** 400, -1, float("nan"), True):
            self.assertIsNone(sources.epoch(value), value)
            self.assertIsNone(sources.iso(value), value)
        self.assertEqual(sources.iso(sources.EPOCH_MAX), "9999-12-31T23:59:59Z")

    def test_an_absent_directory(self):
        files = sources.session_dir(self.session_root, "00000000-0000-4000-8000-000000000000")
        self.assertFalse(files["exists"])


class TestLedgerAndStops(kit.FixtureCase):
    def test_session_rows_and_chain_lines(self):
        led = sources.ledger(self.session_root)
        self.assertIn(kit.sid("resumed"), led["sessions"])
        self.assertIn(kit.sid("gone"), led["sessions"])
        kinds = sorted((c["kind"], c["chain"]) for c in led["chains"])
        self.assertEqual(kinds, [("restart", "alpha-orchestrator")] * 2 + [("stop", "gamma")])

    def test_unicode_separators_in_strings_preserve_ledger_rows_and_line_numbers(self):
        for sep in ("\u0085", "\u2028", "\u2029"):
            with self.subTest(sep=sep):
                label = "first" + sep + "last"
                rows = [{"session": "s1", "ended": "2026-01-01T00:00:00Z", "project": label},
                        {"kind": "stop", "chain": "sample", "repo": label}]
                text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
                with mock.patch.object(sources, "_read_text", return_value=text + "torn\n"):
                    led = sources.ledger(self.session_root)
                self.assertIn("s1", led["sessions"])
                self.assertEqual([(c["repo"], c["line"]) for c in led["chains"]], [(label, 2)])
                self.assertEqual([e["what"] for e in led["errors"]], ["misshapen: line 3 not JSON"])

    def test_unreadable_ledger_entries_leave_later_chain_evidence_intact(self):
        for broken in ('{"kind":"restart","kind":"stop","chain":"one"}',
                       '{"kind":"stop","chain":"one","chain":"two"}',
                       '{"session":"a","session":"b","ended":"2026-01-01T00:00:00Z"}',
                       '[' * 10000 + '0' + ']' * 10000):
            with self.subTest(prefix=broken[:40]):
                text = broken + '\n{"kind":"restart","chain":"kept"}\n'
                with mock.patch.object(sources, "_read_text", return_value=text):
                    led = sources.ledger(self.session_root)
                self.assertEqual(led["sessions"], {})
                self.assertEqual([(c["chain"], c["line"]) for c in led["chains"]], [("kept", 2)])
                self.assertEqual([e["what"] for e in led["errors"]], ["misshapen: line 1 not JSON"])

    def test_a_chain_line_keeps_the_launchers_counts(self):
        led = sources.ledger(self.session_root)
        cap = [c for c in led["chains"] if c["kind"] == "restart" and c["to_session"] == kit.sid("stuck-respawn-stall")]
        self.assertEqual(len(cap), 1)
        self.assertEqual((cap[0]["restarts_24h"], cap[0]["cap"], cap[0]["start_model"], cap[0]["repo"]),
                         (12, 12, "fable", "alpha"))
        stop = [c for c in led["chains"] if c["kind"] == "stop"][0]
        self.assertEqual((stop["restarts_24h"], stop["cap"], stop["start_model"]), (None, None, None))

    def test_stop_files_by_chain(self):
        stops = sources.stop_files(self.session_root)
        self.assertEqual(list(stops), ["beacon"])
        self.assertEqual(stops["beacon"], sources.parse_iso("2026-10-16T11:40:00+00:00"))


class TestNights(kit.FixtureCase):
    def test_the_newest_night_by_name_joins_its_repo_by_root(self):
        nights = sources.nights(self.relay_root)
        alpha = os.path.realpath(os.path.join(self.repos, "alpha"))
        self.assertEqual(list(nights), [alpha])
        self.assertEqual(nights[alpha]["night"], "2026-10-16-1")
        self.assertEqual(nights[alpha]["state"], "running")
        self.assertEqual(nights[alpha]["mtime"], sources.parse_iso("2026-10-16T11:59:00+00:00"))

    def test_a_night_without_root_is_ignored(self):
        folder = os.path.join(self.relay_root, "nights", "2026-10-16-9")
        os.makedirs(folder)
        with open(os.path.join(folder, "status.json"), "w", encoding="utf-8") as fh:
            json.dump({"night": "2026-10-16-9", "state": "running", "pid": 1}, fh)
        alpha = os.path.realpath(os.path.join(self.repos, "alpha"))
        self.assertEqual(sources.nights(self.relay_root)[alpha]["night"], "2026-10-16-1")

    def test_natural_order(self):
        self.assertGreater(sources.natural("2026-10-16-10"), sources.natural("2026-10-16-9"))


class TestRepo(kit.FixtureCase):
    def test_charter(self):
        path = os.path.join(self.repos, "alpha", "history", "sittings", "2026-10-16-1-orient.md")
        charter = sources.charter(path)
        self.assertTrue(charter["next_act"].startswith("Act 3, the importer's dry run"))
        self.assertEqual(charter["done"], 3)
        self.assertTrue(charter["agents"].startswith("2 ("))

    def test_open_questions_read_the_blocks_not_the_preamble(self):
        self.assertEqual(sources.open_questions(os.path.join(self.repos, "beacon")),
                         ["2. Where the served plan lives"])
        self.assertEqual(sources.open_questions(os.path.join(self.repos, "alpha")), [])

    def test_the_charter_from_the_loop_glob(self):
        beacon = os.path.join(self.repos, "beacon")
        newest = sources.newest_charter(beacon, "history/sittings/*-beacon.md")
        self.assertTrue(newest.endswith("2026-10-16-3-beacon.md"))

    def test_git_reads_through_the_guard(self):
        alpha = os.path.join(self.repos, "alpha")
        since = sources.git_log_since(alpha, sources.parse_iso("2026-10-16T11:00:00+00:00"))
        self.assertEqual([c[1] for c in since], ["act 3, the importer's dry run over the sample set"])
        self.assertEqual(len(sources.git_log_since(alpha)), 1)
        self.assertFalse(sources.git_dirty(alpha))
        with open(os.path.join(alpha, "scratch.txt"), "w", encoding="utf-8") as fh:
            fh.write("x")
        self.assertTrue(sources.git_dirty(alpha))
        self.assertEqual([os.path.realpath(p) for p in sources.git_worktrees(alpha)], [os.path.realpath(alpha)])
        self.assertIsNone(sources.git_log_since(self.tmp))


class TestWakeStopped(kit.FixtureCase):
    def put(self, *inputs):
        path = os.path.join(self.tmp, "wake.jsonl")
        with open(path, "w", encoding="utf-8") as fh:
            for i, given in enumerate(inputs):
                call = {"type": "tool_use", "name": "ScheduleWakeup", "input": given}
                fh.write(json.dumps({"type": "assistant", "timestamp": "2026-10-16T11:%02d:00Z" % (10 + i),
                                     "message": {"content": [call]}}) + "\n")
                fh.write(json.dumps({"type": "system", "subtype": "turn_duration"}) + "\n")
        return path

    def test_the_last_call_a_stop(self):
        path = self.put({"delaySeconds": 1800}, {"stop": True})
        self.assertEqual(sources.wake_stopped(path), sources.parse_iso("2026-10-16T11:11:00Z"))

    def test_the_last_call_an_armed_wake(self):
        self.assertIsNone(sources.wake_stopped(self.put({"stop": True}, {"delaySeconds": 1800})))

    def test_no_call_or_no_file(self):
        self.assertIsNone(sources.wake_stopped(self.put()))
        self.assertIsNone(sources.wake_stopped(os.path.join(self.tmp, "absent.jsonl")))


class TestWakeStoppedPastTheTail(kit.FixtureCase):
    """A stop call 70 KiB and more from the end, read backward from the wake's own time (sitting 10, tick 18)."""
    CALL = sources.parse_iso("2026-10-16T11:19:58Z")

    def since(self):
        with open(os.path.join(self.session_dir("idle"), "activity.json"), encoding="utf-8") as fh:
            return json.load(fh)["at"]

    def test_a_stop_behind_a_big_row_reads_stopped(self):
        path = self.put_stop_shape({"stop": True, "reason": "the work is done"})
        self.assertFalse(any("ScheduleWakeup" in line for line in guard.read_tail(path)))
        self.assertGreater(os.path.getsize(path), 70000 + 10000)
        self.assertEqual(sources.wake_stopped(path, self.since()), self.CALL)
        # no `now` bounds it: the same answer however long ago the loop stopped
        self.assertEqual(sources.wake_stopped(path), self.CALL)

    def test_an_armed_delay_behind_a_big_row_reads_none(self):
        path = self.put_stop_shape({"delaySeconds": 1800}, earlier={"stop": True})
        self.assertFalse(any("ScheduleWakeup" in line for line in guard.read_tail(path)))
        self.assertIsNone(sources.wake_stopped(path, self.since()))

    def test_the_floor_is_the_stamp_less_the_slack(self):
        path = self.put_stop_shape({"stop": True})
        self.assertEqual(sources.wake_stopped(path, self.CALL + sources.WAKE_SLACK), self.CALL)
        self.assertIsNone(sources.wake_stopped(path, self.CALL + sources.WAKE_SLACK + 1))

    def test_one_read_per_file_state(self):
        path = self.put_stop_shape({"stop": True})
        self.assertEqual(sources.wake_stopped(path, self.since()), self.CALL)
        counted, patch = TestWakePending.counting(self)
        with patch:
            self.assertEqual(sources.wake_stopped(path, self.since()), self.CALL)
        self.assertEqual(counted, [])

    def test_explicit_cache_clear_forces_a_new_read(self):
        path = self.put_stop_shape({"stop": True})
        self.assertEqual(sources.wake_stopped(path, self.since()), self.CALL)
        sources.clear_wake_cache()
        counted, patch = TestWakePending.counting(self)
        with patch:
            self.assertEqual(sources.wake_stopped(path, self.since()), self.CALL)
        self.assertTrue(counted)

    def test_gather_passes_the_wake_stamps_time(self):
        path = self.put_stop_shape({"stop": True})
        seen = []
        real = sources.wake_stopped

        def spy(*args):
            seen.append(args)
            return real(*args)
        with mock.patch.object(sources, "wake_stopped", side_effect=spy):
            sessions, _meta = self.gather()
        self.assertIn((path, self.since()), seen)
        self.assertEqual(sessions[kit.sid("idle")]["wake_stop"], self.CALL)


class TestWakePending(kit.FixtureCase):
    """The newest wake call, read backward and bounded by time (sitting 9, tick 13)."""

    def put(self, *rows, name="pending.jsonl"):
        """rows: (minutes before NOW, wake input or None, padding rows of 1000 bytes after it)."""
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8") as fh:
            for ago, given, pad in rows:
                at = sources.iso(NOW - ago * 60)
                content = [{"type": "tool_use", "name": "ScheduleWakeup", "input": given}] if given is not None \
                    else "step"
                fh.write(json.dumps({"type": "assistant", "timestamp": at, "message": {"content": content}}) + "\n")
                fh.write(json.dumps({"type": "system", "subtype": "turn_duration"}) + "\n")
                for _ in range(pad):
                    fh.write(json.dumps({"type": "user", "timestamp": at, "message": {"content": "x" * 1000}}) + "\n")
        return path

    def counting(self):
        counted, real_open = [], guard._open

        class Counting:
            def __init__(self, fh):
                self._fh = fh

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self._fh.close()

            def read(self, n=-1):
                data = self._fh.read(n)
                counted.append(len(data))
                return data

            def seek(self, *args):
                return self._fh.seek(*args)

            def tell(self):
                return self._fh.tell()

        return counted, mock.patch.object(guard, "_open", side_effect=lambda *a, **k: Counting(real_open(*a, **k)))

    def test_an_armed_wake_beyond_the_tail_cap(self):
        path = self.put((40, {"delaySeconds": 3180}, 700), (20, None, 0))
        self.assertFalse(any("ScheduleWakeup" in line for line in guard.read_tail(path)))
        got = sources.wake_pending(path, NOW)
        self.assertEqual(got, {"at": NOW - 40 * 60, "due": NOW - 40 * 60 + 3180, "path": path})

    def test_the_newest_call_wins_and_a_stop_reads_none(self):
        self.assertIsNone(sources.wake_pending(self.put((40, {"delaySeconds": 3600}, 0), (30, {"stop": True}, 0)),
                                               NOW))
        got = sources.wake_pending(self.put((40, {"stop": True}, 0), (30, {"delaySeconds": 3600}, 0), name="b"), NOW)
        self.assertEqual(got["at"], NOW - 30 * 60)

    def test_the_delay_is_clamped(self):
        self.assertEqual(sources.wake_pending(self.put((0.5, {"delaySeconds": 5}, 0)), NOW)["due"], NOW - 30 + 60)
        got = sources.wake_pending(self.put((50, {"delaySeconds": 86400}, 0), name="b"), NOW)
        self.assertEqual(got["due"], NOW - 50 * 60 + 3600)

    def test_a_wake_due_before_the_turn_ended_is_spent(self):
        # nice-1 ruling 5: the second argument is the turn's end; a wake due by then ran its own turn
        path = self.put((40, {"delaySeconds": 1800}, 0))
        self.assertIsNotNone(sources.wake_pending(path, NOW - 40 * 60 + 1800 - 1))
        self.assertIsNone(sources.wake_pending(path, NOW - 40 * 60 + 1800))

    def test_no_delay_no_call_or_no_file_reads_none(self):
        self.assertIsNone(sources.wake_pending(self.put((10, {"reason": "no delay"}, 0)), NOW))
        self.assertIsNone(sources.wake_pending(self.put((10, None, 0), name="b"), NOW))
        self.assertIsNone(sources.wake_pending(os.path.join(self.tmp, "absent.jsonl"), NOW))
        self.assertIsNone(sources.wake_pending(None, NOW))

    def test_a_wake_older_than_the_hour_and_its_grace_is_not_scanned_for(self):
        # An old wake behind a MiB of rows past the bound: the read stops at the first of them.
        path = self.put((70, {"delaySeconds": 3600}, 0), (66, None, 1100), (10, None, 5))
        self.assertGreater(os.path.getsize(path), 1024 * 1024)
        counted, patch = self.counting()
        with patch:
            self.assertIsNone(sources.wake_pending(path, NOW))
        self.assertLessEqual(sum(counted), 2 * guard.TAIL_CAP)

    def test_the_ceiling_bounds_the_read(self):
        path = self.put((40, {"delaySeconds": 3600}, 2100), (30, None, 0))
        counted, patch = self.counting()
        with patch:
            self.assertIsNone(sources.wake_pending(path, NOW, ceiling=1024 * 1024))
        self.assertLessEqual(sum(counted), 1024 * 1024)
        self.assertIsNotNone(sources.wake_pending(path, NOW))

    def test_one_read_per_file_state(self):
        path = self.put((40, {"delaySeconds": 3600}, 0))
        first = sources.wake_pending(path, NOW)
        counted, patch = self.counting()
        with patch:
            self.assertEqual(sources.wake_pending(path, NOW + 60), first)
        self.assertEqual(counted, [])
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "assistant", "timestamp": sources.iso(NOW),
                                 "message": {"content": [{"type": "tool_use", "name": "ScheduleWakeup",
                                                          "input": {"stop": True}}]}}) + "\n")
        self.assertIsNone(sources.wake_pending(path, NOW + 60))

    def test_gather_reads_it_only_where_no_loop_would_read(self):
        seen = []
        real = sources.wake_pending

        def spy(path, now, *args):
            seen.append(path)
            return real(path, now, *args)
        with mock.patch.object(sources, "wake_pending", side_effect=spy):
            sessions, _meta = self.gather()
        names = {os.path.basename(p or "") for p in seen}
        self.assertIn(kit.sid("waiting-you-noloop") + ".jsonl", names)
        for label in ("idle", "stuck-nowake", "busy"):
            self.assertNotIn(kit.sid(label) + ".jsonl", names, label)
        self.assertIsNone(sessions[kit.sid("waiting-you-noloop")]["wake_pending"])


class TestCallReturned(kit.FixtureCase):
    """nice-1 ruling 4: the newest call of a tool has its result, read backward from the end."""

    def test_open_returned_and_unknown(self):
        from tests.test_verdict import put_call
        at = NOW - 600
        path = put_call(os.path.join(self.tmp, "open.jsonl"), at)
        self.assertIs(sources.call_returned(path, at, "Bash"), False)
        path = put_call(os.path.join(self.tmp, "returned.jsonl"), at, returned=True)
        self.assertIs(sources.call_returned(path, at, "Bash"), True)
        self.assertIsNone(sources.call_returned(path, at, "Read"))
        self.assertIsNone(sources.call_returned(path, at + sources.WAKE_SLACK + 60, "Bash"))
        self.assertIsNone(sources.call_returned(os.path.join(self.tmp, "absent.jsonl"), at, "Bash"))
        self.assertIsNone(sources.call_returned(None, at, "Bash"))


class TestTranscriptTail(kit.FixtureCase):
    def test_the_untimed_lines_and_the_nested_timestamp_ignored(self):
        path = self.put_tail()
        self.assertEqual(sources.transcript_tail(path), sources.parse_iso("2026-10-16T11:55:00Z"))

    def test_reads_at_most_64_kib_of_a_1_mib_file(self):
        path = os.path.join(self.tmp, "big.jsonl")
        line = json.dumps({"type": "assistant", "timestamp": "2026-10-16T11:00:00Z", "body": "x" * 200})
        with open(path, "w", encoding="utf-8") as fh:
            while fh.tell() < 1024 * 1024:
                fh.write(line + "\n")
        counted = []
        real_open = guard._open

        class Counting:
            def __init__(self, fh):
                self._fh = fh

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self._fh.close()

            def read(self, n=-1):
                data = self._fh.read(n)
                counted.append(len(data))
                return data

            def seek(self, *args):
                return self._fh.seek(*args)

            def tell(self):
                return self._fh.tell()

        with mock.patch.object(guard, "_open", side_effect=lambda *a, **k: Counting(real_open(*a, **k))):
            at = sources.transcript_tail(path)
        self.assertEqual(at, sources.parse_iso("2026-10-16T11:00:00Z"))
        self.assertGreater(os.path.getsize(path), 1024 * 1024 - 1)
        self.assertLessEqual(sum(counted), 65536)


class TestAgents(kit.FixtureCase):
    def test_present(self):
        value = sources.agents_status()
        self.assertEqual(len(value["agents"]), 9)
        sessions, meta = self.gather(agents=value)
        self.assertTrue(meta["agents"])
        helpers = sessions[kit.sid("waiting-helper")]["helpers"]
        self.assertEqual(sorted(h["state"] for h in helpers), ["busy", "done"])

    def test_absent(self):
        os.remove(os.path.join(self.bin, "agentik-agents"))
        self.assertIsNone(sources.agents_status())
        sessions, meta = self.gather(agents=None)
        self.assertFalse(meta["agents"])
        self.assertEqual(sessions[kit.sid("waiting-helper")]["helpers"], [])


class TestGather(kit.FixtureCase):
    def live(self, sessions):
        from observer import verdict
        return [s for s in sessions.values() if verdict.decide(s, NOW).name != "gone"]

    def test_the_live_count_without_the_tail(self):
        sessions, meta = self.gather()
        self.assertEqual(len(sessions), 15)
        self.assertEqual(len(self.live(sessions)), 13)
        self.assertEqual(meta["anonymous"], 1)

    def test_the_live_count_with_the_tail(self):
        self.put_tail()
        sessions, _meta = self.gather()
        self.assertEqual(len(self.live(sessions)), 14)

    def test_the_chain_names(self):
        sessions, _meta = self.gather()
        self.assertEqual(sessions[kit.sid("busy")]["chain"], "alpha-orchestrator")
        self.assertEqual(sessions[kit.sid("idle")]["chain"], "beacon-orchestrator")
        self.assertEqual(sessions[kit.sid("waiting-you-respawn-stop")]["chain"], "beacon")
        self.assertEqual(sessions[kit.sid("stuck-respawn-stall")]["chain"], "alpha-orchestrator")

    def test_the_repo_from_the_charter_else_the_cwd(self):
        sessions, _meta = self.gather()
        self.assertEqual(sessions[kit.sid("busy")]["repo_name"], "alpha")
        self.assertEqual(sessions[kit.sid("waiting-you-question")]["repo_name"], "beacon")
        self.assertIsNone(sessions[kit.sid("waiting-you-question")]["charter"])


class TestSessionBandDemand(unittest.TestCase):
    """An old band.json entry that still carries the busy-hours `demand` reads as before for every other
    key and never errs; the result holds no `demand` and no `at`."""
    WEEK = "2026-10-22T13:00:00+00:00"
    OLD = ({"band": "best", "until": "2026-10-16T20:00:00+00:00", "next": {}}, "best", None,
           {"band": "\ud800", "until": "not a time"}, {"until": 5}, [], 7)

    def read(self, demand):
        entry = {"P": None, "P7": 62.0, "resetsAt": self.WEEK, "until": self.WEEK, "window": "none",
                 "at": "2026-10-16T10:30:00+00:00", "demand": demand}
        value = dict(entry, accounts={"k-none": entry}, sessions={"s1": "k-none"})
        return sources.session_band({"path": "/state/band.json", "value": value}, "s1")

    def test_each_old_demand_shape_loads_without_it(self):
        want = {"path": "/state/band.json", "resets_at": sources.parse_iso(self.WEEK), "window": "none", "p7": 62.0}
        for demand in self.OLD:
            self.assertEqual(self.read(demand), want, demand)



class TestDeeplyNestedJson(kit.FixtureCase):
    """Valid JSON nested past the parser's recursion limit reads as misshapen, never a crash."""

    DEEP = "[" * 10 ** 6 + "]" * 10 ** 6

    def test_a_state_file_reads_as_misshapen(self):
        path = os.path.join(self.tmp, "deep.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(self.DEEP)
        errors = []
        self.assertIsNone(sources.read_json(path, errors))
        self.assertEqual(errors, [{"path": path, "what": "misshapen: not JSON"}])

    def test_a_transcript_line_or_tool_result_is_skipped(self):
        self.assertIsNone(sources._row(self.DEEP))
        self.assertEqual(sources._unquote_arg(self.DEEP), self.DEEP)
        self.assertEqual(sources._extract_generic_json_objects("{" + self.DEEP + "}"), [])
        path = os.path.join(self.tmp, "transcript.jsonl")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "user", "timestamp": "2026-01-02T03:04:05Z"}) + "\n")
            fh.write(self.DEEP + "\n")
        self.assertIsNotNone(sources.transcript_tail(path, cap=10 ** 7))


if __name__ == "__main__":
    unittest.main()
