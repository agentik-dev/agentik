"""Row hb1-banner-usage, its landing (L2 to L5): `sync` rewrites a settings file only when it
must, and then keeps its mode and its link under a lock; the status line ties a band figure to
this session's login and to a reading newer than its own."""

import fcntl
import json
import os
import stat
import subprocess
import sys
import threading
from pathlib import Path

from agentik_harness.statusline import _band_is_own_and_fresh, render_statusline
from tests.test_harness import HarnessBase
from tests.test_hb1_banner_usage import FIVE_RESET, NOW, SID, WEEK_RESET, _iso


class SyncWriteTest(HarnessBase):
    """L2: a synced `settings.json` is left alone; a rewrite keeps 0600, a link and the lock."""

    def setUp(self):
        super().setUp()
        self.cset = os.path.join(self.tmp, "claude-settings.json")
        self.sync_env = dict(os.environ, AGENTIK_CLAUDE_SETTINGS=self.cset)
        launcher = os.path.join(os.path.abspath(self.home), ".local", "bin", "agentik-harness")
        self.cmd = "%s statusline --host claude" % launcher
        # The statusLine the base's sync left: type and command, no refreshInterval.
        self.base_synced = {"env": {"A": "1"}, "statusLine": {"type": "command", "command": self.cmd}}

    def sync(self, path=None):
        from agentik_harness.sync import sync_targets
        env = self.sync_env if path is None else dict(self.sync_env, AGENTIK_CLAUDE_SETTINGS=path)
        res = sync_targets(host="claude", repos=[self.repo], env=env)
        self.assertTrue(res["ok"])
        return res["actions"][0]["status"]

    def load(self, path):
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def test_a_synced_file_is_not_rewritten(self):
        doc = dict(self.base_synced)
        doc["statusLine"] = dict(doc["statusLine"], refreshInterval=60)
        # Not the bytes sync would write (one line, no indent): a rewrite would show.
        self.write(self.cset, json.dumps(doc))
        before = os.stat(self.cset)
        with open(self.cset, "rb") as fh:
            raw = fh.read()
        self.assertEqual(self.sync(), "fresh")
        after = os.stat(self.cset)
        self.assertEqual((after.st_ino, after.st_mtime_ns), (before.st_ino, before.st_mtime_ns))
        with open(self.cset, "rb") as fh:
            self.assertEqual(fh.read(), raw)
        self.assertEqual(sorted(os.listdir(self.tmp)), sorted(["home", "config", "state", "workspace",
                                                                "claude-settings.json"]))

    def test_a_rewrite_keeps_the_files_mode(self):
        # Review B5, probe c01: a 0600 file the base's sync left came back 0644.
        self.write(self.cset, json.dumps(self.base_synced))
        os.chmod(self.cset, 0o600)
        self.assertEqual(self.sync(), "wrote")
        self.assertEqual(stat.S_IMODE(os.stat(self.cset).st_mode), 0o600)
        self.assertEqual(self.load(self.cset)["statusLine"]["refreshInterval"], 60)
        self.assertEqual(self.load(self.cset)["env"], {"A": "1"})
        self.assertEqual(self.sync(), "fresh")

    def test_a_rewrite_keeps_a_symbolic_link_a_link(self):
        # Review B5, probe c02: the link became a regular file and its target kept the old text.
        real_dir = os.path.join(self.tmp, "dotfiles")
        target = os.path.join(real_dir, "settings.json")
        self.write(target, json.dumps(self.base_synced))
        os.chmod(target, 0o600)
        os.symlink(target, self.cset)
        self.assertEqual(self.sync(), "wrote")
        self.assertTrue(os.path.islink(self.cset))
        self.assertEqual(os.readlink(self.cset), target)
        self.assertEqual(self.load(target)["statusLine"]["refreshInterval"], 60)
        self.assertEqual(stat.S_IMODE(os.stat(target).st_mode), 0o600)
        self.assertEqual(os.listdir(real_dir), ["settings.json"])
        self.assertEqual(self.sync(), "fresh")

    def test_a_rewrite_holds_the_advisory_lock(self):
        # Another sync holds the lock on the folder the file is replaced in: this one waits.
        self.write(self.cset, json.dumps(self.base_synced))
        fd = os.open(self.tmp, os.O_RDONLY)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        got = []
        worker = threading.Thread(target=lambda: got.append(self.sync()))
        worker.start()
        worker.join(0.5)
        try:
            self.assertTrue(worker.is_alive(), "sync wrote while another held the lock")
            self.assertNotIn("refreshInterval", self.load(self.cset)["statusLine"])
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            worker.join(10)
        self.assertEqual(got, ["wrote"])
        self.assertEqual(self.load(self.cset)["statusLine"]["refreshInterval"], 60)


class _Band:
    """A band.json entry and a Claude payload for the status line tests below."""

    def write_band(self, entry):
        adir = os.path.join(self.state, "-".join(("claude", "code", "session")), "admission")
        self.write(os.path.join(adir, "band.json"), json.dumps(entry))

    def band_entry(self, P=80.0, resets=FIVE_RESET, P7=60.0, week=WEEK_RESET, at=NOW - 120,
                   read_at=int(NOW) - 130, week_read_at="read_at", read_keyed=True):
        entry = {"P": P, "resetsAt": _iso(resets), "until": _iso(resets), "bound": "five_hour",
                 "P7": P7, "week_resets": None if week is None else _iso(week),
                 "window": "five_hour", "at": _iso(at)}
        if read_at is not None:        # landing L7: the entry's newest reading's time
            entry["read_at"] = read_at
        if week_read_at == "read_at":  # landing L14: by default the week's reading is the same
            week_read_at = read_at
        if week_read_at is not None:
            entry["week_read_at"] = week_read_at
        if read_keyed is not None:     # landing L17: that reading carried the login's week
            entry["read_keyed"] = read_keyed
        return entry

    def payload(self, five=(14, FIVE_RESET), week=(22, WEEK_RESET)):
        seven = {"used_percentage": week[0]}
        if week[1] is not None:
            seven["resets_at"] = week[1]
        payload = {
            "hook_event_name": "Status", "session_id": SID, "cwd": self.repo,
            "model": {"id": "claude-opus-5-5", "display_name": "Opus"},
            "rate_limits": {"five_hour": {"used_percentage": five[0], "resets_at": five[1]},
                            "seven_day": seven},
        }
        return payload

    def render(self, five=(14, FIVE_RESET), week=(22, WEEK_RESET), seen=NOW - 600, now=NOW):
        """The line at `now`, the session having first seen this payload at `seen` (L7)."""
        payload = self.payload(five, week)
        if seen is not None:
            render_statusline(payload, color=False, now=seen)
        return render_statusline(payload, color=False, now=now)


class BandLoginTest(_Band, HarnessBase):
    """L3 (review B6): a band figure replaces the payload's only for this session's login, whose
    identity is the seven-day reset (the writer's account key): both known and the same."""

    def test_mapped_login_without_a_week_reset_keeps_the_payload(self):
        # Probe r12: sessions[sid] names A, and A's entry has no seven-day reset.
        a = self.band_entry(P7=None, week=None)
        self.write_band(dict(a, accounts={"a": a}, sessions={SID: "a"}))
        self.assertIn("(5h 14%, 3h00m · 7d 22% used, 5d0h)", self.render())

    def test_band_without_a_week_reset_keeps_the_payload(self):
        # Probe r13: no accounts map, and the band has no seven-day reset.
        self.write_band(self.band_entry(P7=None, week=None))
        self.assertIn("(5h 14%, 3h00m · 7d 22% used, 5d0h)", self.render())

    def test_payload_without_a_week_reset_keeps_its_figure(self):
        # Probe r14: the payload's seven-day figure has no reset; the band is of another week.
        self.write_band(self.band_entry(week=WEEK_RESET + 2 * 86400))
        self.assertIn("(5h 14%, 3h00m · 7d 22% used)", self.render(week=(22, None)))

    def test_the_same_login_still_replaces(self):
        # Both seven-day resets known and the same: the larger band figure of one window wins.
        self.write_band(self.band_entry())
        self.assertIn("(5h 80%, 3h00m · 7d 60% used, 5d0h)", self.render())


class GuardTest(_Band, HarnessBase):
    """L5 (wish n125): a payload percent that is no number is no figure, and `sync` reads a
    deeply nested `settings.json` as unreadable; neither raises."""

    def test_a_payload_percent_that_is_no_number_is_no_figure(self):
        for bad in ("many", "", [50], {"v": 50}, True, float("nan"), float("inf"), float("-inf"),
                    10 ** 400):
            with self.subTest(bad=repr(bad)[:20]):
                self.assertIn("band steady (7d 22% used, 5d0h)", self.render(five=(bad, FIVE_RESET)))
                line = self.render(week=(bad, WEEK_RESET))
                self.assertIn("(5h 14%, 3h00m)", line)
        # A number in a string is read as before.
        self.assertIn("(5h 50%, 3h00m · 7d 22% used, 5d0h)", self.render(five=("50", FIVE_RESET)))

    def test_a_deeply_nested_settings_file_is_unreadable(self):
        from agentik_harness.sync import sync_targets
        cset = os.path.join(self.tmp, "claude-settings.json")
        deep = '{"a": ' * 100000 + "1" + "}" * 100000
        self.write(cset, deep)
        res = sync_targets(host="claude", repos=[self.repo],
                           env=dict(os.environ, AGENTIK_CLAUDE_SETTINGS=cset))
        self.assertEqual(res["actions"][0]["status"], "unreadable")
        with open(cset, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), deep)


class BandGuardTest(_Band, HarnessBase):
    """Row R6 (review 2 F1, F2): the guards whose code was present get tests that a mutation of
    each turns red."""

    def test_a_band_figure_wins_only_when_it_is_larger(self):
        # The same login and the same windows: a lower band figure never replaces the payload's.
        self.write_band(self.band_entry(P=10.0, P7=5.0))
        self.assertIn("(5h 14%, 3h00m · 7d 22% used, 5d0h)", self.render())
        self.write_band(self.band_entry(P=14.0, P7=22.0))
        self.assertIn("(5h 14%, 3h00m · 7d 22% used, 5d0h)", self.render())

    def test_a_negative_band_percent_is_no_figure(self):
        # With no payload figure the band fills the line: a negative percent is no figure.
        # L12: the band ties its entry to this session, as only a tied entry fills.
        entry = self.band_entry(P=-5.0, P7=30.0)
        self.write_band(dict(entry, accounts={"a": entry}, sessions={SID: "a"}))
        line = render_statusline({"hook_event_name": "Status", "session_id": SID, "cwd": self.repo},
                                 color=False, now=NOW)
        self.assertIn("(7d 30% used,", line)
        self.assertNotIn("5h", line.rsplit("band", 1)[1])

    def test_an_epoch_past_the_upper_bound_is_no_time(self):
        from agentik_harness.statusline import EPOCH_MAX, _parse_reset_epoch
        self.assertEqual(_parse_reset_epoch(EPOCH_MAX), EPOCH_MAX)
        for val in (EPOCH_MAX + 1, str(int(EPOCH_MAX) + 1), "9999-12-31T23:59:59-23:59"):
            with self.subTest(val=val):
                self.assertIsNone(_parse_reset_epoch(val))


class ReadAtTest(_Band, HarnessBase):
    """Landing L7 (b) and L8: a band figure replaces the payload's only where the entry's
    `read_at` is later than the time this session first saw its payload's (percent, reset)
    pair; each time is whole UTC epoch seconds, and one missing on disk reads as 0."""

    def seen_file(self):
        return os.path.join(self.state, "agentik-harness", "statusline", SID + ".json")

    def test_b7_an_older_higher_band_figure_never_replaces_a_newer_lower_one(self):
        # Review B7, probe r20: usage fell inside the window (payload 5, seen after the band's
        # newest reading); the band still holds the older 60 with the same resets.
        self.write_band(self.band_entry(P=40.0, P7=60.0, read_at=int(NOW) - 300))
        line = self.render(five=(40, FIVE_RESET), week=(5, WEEK_RESET), seen=NOW - 200)
        self.assertIn("band steady (5h 40%, 3h00m · 7d 5% used, 5d0h)", line)
        # A reading after that sighting is newer than the payload's, so it replaces.
        self.write_band(self.band_entry(P=40.0, P7=60.0, read_at=int(NOW) - 100))
        line = self.render(five=(40, FIVE_RESET), week=(5, WEEK_RESET), seen=None)
        self.assertIn("(5h 40%, 3h00m · 7d 60% used, 5d0h)", line)

    def test_a_reading_at_the_sighting_s_own_second_is_not_later(self):
        self.write_band(self.band_entry(read_at=int(NOW) - 300))
        self.assertIn("(5h 14%, 3h00m · 7d 22% used, 5d0h)", self.render(seen=NOW - 300))
        self.write_band(self.band_entry(read_at=int(NOW) - 299))
        self.assertIn("(5h 80%, 3h00m · 7d 60% used, 5d0h)", self.render(seen=None))

    def test_an_entry_with_no_read_at_never_replaces(self):
        for read_at in (None, 0, -5, "soon", True, [1], 10 ** 400):
            with self.subTest(read_at=str(read_at)[:20]):
                self.write_band(self.band_entry(read_at=read_at))
                self.assertIn("(5h 14%, 3h00m · 7d 22% used, 5d0h)", self.render())
        # A window the payload lacks is still filled from such an entry (R4) that band.json
        # ties to this session (L12).
        entry = self.band_entry(read_at=None)
        self.write_band(dict(entry, accounts={"a": entry}, sessions={SID: "a"}))
        line = render_statusline({"hook_event_name": "Status", "session_id": SID, "cwd": self.repo},
                                 color=False, now=NOW)
        self.assertIn("(5h 80%, 3h00m · 7d 60% used, 5d0h)", line)

    def test_the_sighting_is_written_only_when_its_pair_changes(self):
        self.render(seen=None, now=NOW - 600)
        self.render(seen=None, now=NOW - 150)           # the same pair: no new sighting
        self.write_band(self.band_entry(read_at=int(NOW) - 200))
        self.assertIn("(5h 80%, 3h00m · 7d 60% used, 5d0h)", self.render(seen=None))
        # The five-hour pair changes after the band's reading; the week's does not.
        self.render(five=(20, FIVE_RESET), seen=None, now=NOW - 50)
        self.assertIn("(5h 20%, 3h00m · 7d 60% used, 5d0h)", self.render(five=(20, FIVE_RESET), seen=None))

    def test_the_sighting_is_whole_utc_epoch_seconds(self):
        # L8: never a float, a local time or a formatted one.
        self.render(seen=None, now=NOW + 0.75)
        with open(self.seen_file(), encoding="utf-8") as fh:
            doc = json.load(fh)
        for window in ("five_hour", "seven_day"):
            with self.subTest(window=window):
                seen_at = doc[window]["seen_at"]
                self.assertIs(type(seen_at), int)
                self.assertEqual(seen_at, int(NOW))

    def test_a_sighting_with_no_time_on_disk_reads_as_0(self):
        # L8: a record with the same pair and no `seen_at` is a sighting at 0, so the first
        # stamped band reading wins, and the record is not rewritten for it.
        body = json.dumps({"five_hour": {"used": 0.14, "resets": FIVE_RESET},
                           "seven_day": {"used": 0.22, "resets": WEEK_RESET}})
        self.write(self.seen_file(), body)
        self.write_band(self.band_entry(read_at=1700000000))
        self.assertIn("(5h 80%, 3h00m · 7d 60% used, 5d0h)", self.render(seen=None))
        with open(self.seen_file(), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), body)
        # An entry with no `read_at` reads as 0 too, and 0 is not later than 0.
        self.write_band(self.band_entry(read_at=None))
        self.assertIn("(5h 14%, 3h00m · 7d 22% used, 5d0h)", self.render(seen=None))


class FillTieTest(_Band, HarnessBase):
    """Landing L12 (review 3 N1; L3 governs over R4's last clause): the band fills a window
    the payload lacks only where band.json ties the entry to this session (its id in the
    file's own `sessions` map); otherwise the window stays empty."""

    def bare(self, five=None, week=None):
        payload = {"hook_event_name": "Status", "session_id": SID, "cwd": self.repo,
                   "model": {"id": "claude-opus-5-5", "display_name": "Opus"}}
        rl = {}
        if five is not None:
            rl["five_hour"] = {"used_percentage": five[0], "resets_at": five[1]}
        if week is not None:
            rl["seven_day"] = {"used_percentage": week[0], "resets_at": week[1]}
        if rl:
            payload["rate_limits"] = rl
        return render_statusline(payload, color=False, now=NOW)

    def test_weekly_only_band_never_supplies_a_five_hour_reset(self):
        # Session still reports window=five_hour before the first fresh five-hour reading.
        week = _iso(WEEK_RESET)
        for window in ("five_hour", "none"):
            with self.subTest(window=window):
                self.write_band({"window": window, "P": None, "P7": 30.0, "bound": "seven_day",
                                 "resetsAt": week, "until": week, "at": _iso(NOW - 120),
                                 "sessions": {SID: week}})
                self.assertIn("(5h 14% · 7d 30% used, 5d0h)", self.bare(five=(14, None)))
                self.assertIn("(5h 14%, 3h00m · 7d 30% used, 5d0h)", self.bare(five=(14, FIVE_RESET)))

    def test_a_weekly_bound_can_still_have_a_separate_five_hour_reset(self):
        entry = dict(self.band_entry(P=0, P7=30), bound="seven_day", until=_iso(WEEK_RESET),
                     sessions={SID: _iso(WEEK_RESET)})
        self.write_band(entry)
        self.assertIn("(5h 14%, 3h00m · 7d 30% used, 5d0h)", self.bare(five=(14, None)))

    def test_c1b_a_login_without_a_week_never_shows_another_login_s_week(self):
        # The band the session's writer builds from review 3's two ledger rows (L11): login A's
        # entry alone, with no `sessions` map. Login B's payload has no seven-day figure.
        self.write_band(self.band_entry(P=14.0, P7=22.0, read_at=int(NOW) - 1200))
        line = self.bare(five=(80, FIVE_RESET + 20))
        self.assertIn("(5h 80%, 3h00m)", line)
        self.assertNotIn("7d", line.rsplit("band", 1)[1])

    def test_c7_an_untied_entry_fills_no_window(self):
        self.write_band(self.band_entry(P=80.0, P7=60.0, read_at=int(NOW) - 60))
        line = self.bare(five=(14, FIVE_RESET + 3600))
        self.assertIn("(5h 14%, 4h00m)", line)
        # With no payload figure at all, the untied entry fills neither window.
        line = self.bare()
        self.assertNotIn("5h", line.rsplit("band", 1)[1])
        self.assertNotIn("7d", line.rsplit("band", 1)[1])

    def test_an_entry_of_a_map_that_does_not_name_the_session_fills_nothing(self):
        other = self.band_entry(P=80.0, P7=60.0)
        self.write_band(dict(other, accounts={"a": other}, sessions={"cc-other": "a"}))
        self.assertNotIn("7d", self.bare(five=(14, FIVE_RESET)).rsplit("band", 1)[1])

    def test_the_session_s_own_mapped_entry_still_fills(self):
        other, mine = self.band_entry(P=80.0, P7=60.0), self.band_entry(P=40.0, P7=30.0)
        self.write_band(dict(other, accounts={"a": other, "b": mine}, sessions={SID: "b"}))
        self.assertIn("(5h 14%, 3h00m · 7d 30% used, 5d0h)", self.bare(five=(14, FIVE_RESET)))
        self.assertIn("(5h 40%, 3h00m · 7d 30% used, 5d0h)", self.bare())

    # Landing L16 (it completes L12): the writer maps its sessions in a single-login band too.
    # The band below is the shape the session's writer builds for one login: its entry at the
    # top level, no `accounts`, and `sessions` {sid: the login's key}.

    def test_l16_a_session_a_single_login_band_names_is_filled(self):
        self.write_band(dict(self.band_entry(P=40.0, P7=30.0),
                             sessions={SID: "2026-12-11T05:00Z"}))
        self.assertIn("(5h 40%, 3h00m · 7d 30% used, 5d0h)", self.bare())
        self.assertIn("(5h 14%, 3h00m · 7d 30% used, 5d0h)", self.bare(five=(14, FIVE_RESET)))

    def test_l16_a_session_a_single_login_band_does_not_name_is_not_filled(self):
        self.write_band(dict(self.band_entry(P=40.0, P7=30.0),
                             sessions={"cc-other": "2026-12-11T05:00Z"}))
        self.assertNotIn("5h", self.bare().rsplit("band", 1)[1])
        self.assertNotIn("7d", self.bare(five=(14, FIVE_RESET)).rsplit("band", 1)[1])

    def test_l16_a_map_value_that_is_no_key_ties_nothing(self):
        for value in (None, 7, "", ["2026-12-11T05:00Z"]):
            with self.subTest(value=value):
                self.write_band(dict(self.band_entry(P=40.0, P7=30.0), sessions={SID: value}))
                self.assertNotIn("7d", self.bare().rsplit("band", 1)[1])


class ClockTest(_Band, HarnessBase):
    """Landing L13 (review 3 N2): a band entry stamped later than the reader's own clock is
    not used, so after the clock is set back an older, higher figure never replaces."""

    def test_c6_after_a_clock_set_back_the_older_higher_figure_is_not_used(self):
        # A reading of 60 stamped NOW-100; the clock goes back 300 s; the session first sees its
        # fallen 5 at NOW-300; a rebuild after the set-back stamps `at` NOW-290.
        self.write_band(self.band_entry(P=60.0, P7=30.0, at=NOW - 290, read_at=int(NOW) - 100))
        line = self.render(five=(5, FIVE_RESET), seen=NOW - 300, now=NOW - 280)
        self.assertIn("(5h 5%, 3h04m · 7d 22% used,", line)

    def test_an_at_ahead_of_the_clock_is_not_used(self):
        self.write_band(self.band_entry(at=NOW + 30))
        self.assertIn("(5h 14%, 3h00m · 7d 22% used, 5d0h)", self.render())
        # Stamped at the reader's own second, the entry is used.
        self.write_band(self.band_entry(at=NOW))
        self.assertIn("(5h 80%, 3h00m · 7d 60% used, 5d0h)", self.render(seen=None))

    def test_a_tied_entry_stamped_ahead_fills_nothing(self):
        entry = self.band_entry(read_at=int(NOW) + 100)
        self.write_band(dict(entry, accounts={"a": entry}, sessions={SID: "a"}))
        line = render_statusline({"hook_event_name": "Status", "session_id": SID, "cwd": self.repo},
                                 color=False, now=NOW)
        self.assertNotIn("5h", line.rsplit("band", 1)[1])
        self.assertNotIn("7d", line.rsplit("band", 1)[1])


class WeekReadAtTest(_Band, HarnessBase):
    """Landing L14 (review 3 N3; L4 holds for the week too): a band's week figure replaces the
    payload's only where the entry's `week_read_at`, the time of its newest reading with a
    seven-day part, is later than this session's first sighting of its week; never without it."""

    def test_c8_a_week_from_an_older_reading_never_replaces_a_newer_lower_one(self):
        # The band the writer builds when the newest reading carries no seven-day part: its
        # five-hour reading is a minute old, its week's 70 fifty minutes old. The session first
        # saw its week fall to 30 ten minutes ago.
        self.write_band(self.band_entry(P=12.0, P7=70.0, read_at=int(NOW) - 60,
                                        week_read_at=int(NOW) - 3000))
        line = self.render(five=(12, FIVE_RESET), week=(30, WEEK_RESET), seen=NOW - 600)
        self.assertIn("(5h 12%, 3h00m · 7d 30% used, 5d0h)", line)
        # A week's reading after that sighting is newer than the payload's, so it replaces.
        self.write_band(self.band_entry(P=12.0, P7=70.0, read_at=int(NOW) - 60,
                                        week_read_at=int(NOW) - 300))
        line = self.render(five=(12, FIVE_RESET), week=(30, WEEK_RESET), seen=None)
        self.assertIn("(5h 12%, 3h00m · 7d 70% used, 5d0h)", line)

    def test_an_entry_without_week_read_at_never_replaces_the_week(self):
        for val in (None, 0, "soon", True, 10 ** 400):
            with self.subTest(week_read_at=str(val)[:20]):
                self.write_band(self.band_entry(week_read_at=val))
                # the five-hour figure, gated by read_at, still replaces
                self.assertIn("(5h 80%, 3h00m · 7d 22% used, 5d0h)", self.render())

    def test_a_week_read_at_ahead_of_the_clock_is_not_used(self):
        # L13 holds for the week's stamp too.
        self.write_band(self.band_entry(week_read_at=int(NOW) + 60))
        self.assertIn("(5h 14%, 3h00m · 7d 22% used, 5d0h)", self.render())


# Session's own writer, run from this tree: argv is its lib folder and the time now, stdin the
# ledger's rows, stdout the band.json it would write.
WRITER = """
import json, sys
from datetime import datetime, timezone
sys.path.insert(0, sys.argv[1])
from claude_session import admission, rules
now = datetime.fromtimestamp(int(sys.argv[2]), timezone.utc)
print(json.dumps(admission.bands(json.load(sys.stdin), now, rules.admission({}), tz=timezone.utc)))
"""


class IdleWeekWithNoFiveHourTest(_Band, HarnessBase):
    """Row s4-statusline-idle-week: on a login with no five-hour window an idle session draws the
    login's newest weekly figure, from the band.json session's own writer builds."""

    def band(self):
        lib = Path(__file__).resolve().parents[2] / "session" / "plugin" / "lib"
        if not (lib / "claude_session" / "admission.py").is_file():
            self.skipTest("requires the suite checkout")
        # This session read 22 fifty minutes ago and is idle since; another session of the same
        # login took the week from 58 to 60, the last reading two minutes ago.
        rows = [{"ts": _iso(NOW - ago), "session": sid, "kind": "reading",
                 "rateLimits": [{"kind": "seven_day", "percentUsed": pct, "resetsAt": _iso(WEEK_RESET)}]}
                for ago, sid, pct in ((3000, SID, 22), (2400, "cc-busy", 58), (120, "cc-busy", 60))]
        done = subprocess.run([sys.executable, "-B", "-c", WRITER, str(lib), str(int(NOW))],
                              input=json.dumps(rows), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def idle(self, week=(22, WEEK_RESET)):
        """The line now, of a session that first saw its payload's week fifty minutes ago."""
        payload = self.payload(week=week)
        del payload["rate_limits"]["five_hour"]
        render_statusline(payload, color=False, now=NOW - 3000)
        return render_statusline(payload, color=False, now=NOW)

    def test_an_idle_session_draws_the_logins_newest_week(self):
        band = self.band()
        self.assertEqual((band["window"], band["P7"]), ("none", 60))
        self.write_band(band)
        self.assertIn("(7d 60% used, 5d0h)", self.idle())

    def test_the_other_conditions_stand(self):
        band = self.band()
        key = band["sessions"][SID]

        def changed(**kw):
            return dict(band, accounts={key: dict(band["accounts"][key], **kw)})
        for name, doc, week in (
                ("not this session's login", dict(band, sessions={}), (22, WEEK_RESET)),
                ("over 15 minutes old", changed(at=_iso(NOW - 901)), (22, WEEK_RESET)),
                ("another seven-day reset", band, (22, WEEK_RESET + 86400)),
                ("a smaller figure", band, (61, WEEK_RESET)),
                ("no stamp", changed(week_read_at=None), (22, WEEK_RESET))):
            with self.subTest(name):
                self.write_band(doc)
                self.assertIn("(7d %d%% used," % week[0], self.idle(week))


class ReadKeyedTest(_Band, HarnessBase):
    """Landing L17 (review 4 B1): a band's five-hour figure replaces the payload's only where
    the writer stamped `read_keyed` true, so the reading behind `read_at` carried the login's
    seven-day reset; never from an entry without the stamp."""

    def test_switch_login_a_s_other_session_shows_its_own_figure(self):
        # Review 4's case `switch`, the band the session's writer builds from its three ledger
        # rows: session S read login A (5h 15, week 22) ten minutes ago, then, after a switch to
        # a login with no seven-day reset, 5h 80 two minutes ago, its five-hour reset 20 s after
        # A's. Both sessions are mapped to A. Login A's other session first saw its 14 twenty
        # minutes ago.
        key = "2026-12-11T05:00Z"
        entry = self.band_entry(P=80.0, resets=FIVE_RESET + 20, P7=22.0, at=NOW,
                                read_at=int(NOW) - 120, week_read_at=int(NOW) - 600,
                                read_keyed=False)
        self.write_band(dict(entry, sessions={SID: key, "cc-switch": key}))
        self.assertIn("(5h 14%, 3h00m · 7d 22% used, 5d0h)", self.render(seen=NOW - 1200))

    def test_an_entry_without_the_stamp_never_replaces_the_five_hour_figure(self):
        for val in (None, False, 1, "true", [True], {"x": True}):
            with self.subTest(read_keyed=str(val)):
                entry = self.band_entry(read_keyed=val)
                if val is None:
                    entry.pop("read_keyed", None)        # an older session component's entry
                self.write_band(entry)
                # the week, gated by week_read_at alone, still replaces (L14)
                self.assertIn("(5h 14%, 3h00m · 7d 60% used, 5d0h)", self.render())
        self.write_band(self.band_entry(read_keyed=True))
        self.assertIn("(5h 80%, 3h00m · 7d 60% used, 5d0h)", self.render(seen=None))

    def test_the_fill_of_a_window_the_payload_lacks_is_unchanged(self):
        entry = self.band_entry(P=40.0, P7=30.0, read_keyed=False)
        self.write_band(dict(entry, sessions={SID: "2026-12-11T05:00Z"}))
        line = render_statusline({"hook_event_name": "Status", "session_id": SID, "cwd": self.repo},
                                 color=False, now=NOW)
        self.assertIn("(5h 40%, 3h00m · 7d 30% used, 5d0h)", line)


class GuardEachTest(_Band, HarnessBase):
    """Landing L18 (review 4 N4): one test for each of four guards that no test held alone."""

    def test_h1b_a_read_at_ahead_of_the_clock_is_not_used(self):
        # `read_at` one second ahead, `week_read_at` behind: only `read_at` says ahead.
        self.write_band(self.band_entry(read_at=int(NOW) + 1, week_read_at=int(NOW) - 600))
        self.assertIn("(5h 14%, 3h00m · 7d 22% used, 5d0h)", self.render(seen=NOW - 1200))

    def test_h1d_a_tied_entry_with_at_ahead_of_the_clock_fills_nothing(self):
        # The fill path: `at` one second ahead, both reading times behind.
        entry = self.band_entry(at=NOW + 1)
        self.write_band(dict(entry, accounts={"a": entry}, sessions={SID: "a"}))
        line = render_statusline({"hook_event_name": "Status", "session_id": SID, "cwd": self.repo},
                                 color=False, now=NOW)
        self.assertNotIn("5h", line.rsplit("band", 1)[1])
        self.assertNotIn("7d", line.rsplit("band", 1)[1])

    def test_h2_an_entry_whose_at_is_ahead_is_not_own_and_fresh(self):
        for ahead in (1, 30, 59):
            with self.subTest(ahead=ahead):
                entry = self.band_entry(at=NOW + ahead)
                self.assertFalse(_band_is_own_and_fresh(entry, entry, SID, NOW))
        entry = self.band_entry(at=NOW)
        self.assertTrue(_band_is_own_and_fresh(entry, entry, SID, NOW))

    def test_h3d_a_session_mapped_to_an_account_the_band_does_not_hold_fills_nothing(self):
        entry = self.band_entry(P=40.0, P7=30.0)
        self.write_band(dict(entry, accounts={"a": entry}, sessions={SID: "b"}))
        line = render_statusline({"hook_event_name": "Status", "session_id": SID, "cwd": self.repo},
                                 color=False, now=NOW)
        self.assertNotIn("5h", line.rsplit("band", 1)[1])
        self.assertNotIn("7d", line.rsplit("band", 1)[1])
