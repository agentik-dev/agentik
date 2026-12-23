"""Row hb1-banner-usage: the Claude status line shows a login's freshest usage (R1, narrowed by R4), and
`sync` writes `statusLine.refreshInterval` 60 while keeping a value the user set (R2)."""

import datetime
import json
import os

from agentik_harness.statusline import render_statusline
from tests.test_harness import HarnessBase

NOW = 1796533200.0                     # 2026-12-06T05:00:00Z
FIVE_RESET = 1796544000                # 2026-12-06T08:00:00Z
WEEK_RESET = 1796965200                # 2026-12-11T05:00:00Z
SID = "cc-hb1-sid"


def _iso(epoch):
    return datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).isoformat(timespec="seconds")


class FreshestUsageTest(HarnessBase):
    """R1: per window, the payload's and band.json's figures are compared; the freshest wins."""

    def write_band(self, entry):
        adir = os.path.join(self.state, "-".join(("claude", "code", "session")), "admission")
        self.write(os.path.join(adir, "band.json"), json.dumps(entry))

    def band_entry(self, P=40.0, resets=FIVE_RESET + 30, P7=30.0, week=WEEK_RESET, at=NOW - 120,
                   read_at=NOW - 130, week_read_at="read_at", read_keyed=True):
        # `read_at` (landing L7): the entry's newest reading, later than the session's first
        # sighting of its payload (`render`'s `seen`), so the band may replace as R1 rules.
        entry = {
            "P": P,
            "resetsAt": _iso(resets),
            "until": _iso(resets),
            "bound": "five_hour",
            "P7": P7,
            "week_resets": _iso(week),
            "window": "five_hour",
            "at": _iso(at),
        }
        if read_at is not None:
            entry["read_at"] = int(read_at)
        if week_read_at == "read_at":  # landing L14: by default the week's reading is the same
            week_read_at = read_at
        if week_read_at is not None:
            entry["week_read_at"] = int(week_read_at)
        if read_keyed is not None:     # landing L17: that reading carried the login's week
            entry["read_keyed"] = read_keyed
        return entry

    def render(self, five=(14, FIVE_RESET), week=(22, WEEK_RESET), rate_limits=True, seen=NOW - 600):
        payload = {
            "hook_event_name": "Status",
            "session_id": SID,
            "cwd": self.repo,
            "model": {"id": "claude-opus-5-5", "display_name": "Opus"},
        }
        if rate_limits:
            payload["rate_limits"] = {
                "five_hour": {"used_percentage": five[0], "resets_at": five[1]},
                "seven_day": {"used_percentage": week[0], "resets_at": week[1]},
            }
        if seen is not None:           # the session first sees its payload's figures (L7)
            render_statusline(payload, color=False, now=seen)
        return render_statusline(payload, color=False, now=NOW)

    def test_idle_session_lower_payload_loses_to_band_for_same_reset(self):
        self.write_band(self.band_entry())
        line = self.render()
        self.assertIn("(5h 40%, 3h00m · 7d 30% used,", line)

    def test_a_different_reset_keeps_the_payload_figure(self):
        # The payload is in a new five-hour window; band.json still holds the old one's 90%.
        self.write_band(self.band_entry(P=90.0, resets=NOW - 60))
        line = self.render(five=(5, FIVE_RESET + 7200))
        self.assertIn("(5h 5%,", line)
        self.assertIn(", 5h00m ·", line)
        # Review 1 F1 (R4): a band reset that differs from the payload's never replaces the
        # payload's figure, even a later one, since it may be another login's window.
        self.write_band(self.band_entry(P=10.0, resets=FIVE_RESET + 3600, P7=4.0, week=WEEK_RESET + 7 * 86400))
        line = self.render(five=(70, NOW - 1800), week=(95, NOW - 600))
        self.assertIn("(5h 70%, now · 7d 95% used,", line)

    def test_band_of_another_login_single_form_does_not_override(self):
        # Review 1 F1, probe c01: band.json holds login A alone (no `accounts` map); the
        # session's payload is login B's, whose resets differ from A's.
        self.write_band(self.band_entry(P=80.0, resets=FIVE_RESET + 3600, P7=60.0, week=WEEK_RESET + 2 * 86400))
        self.assertIn("band steady (5h 14%, 3h00m · 7d 22% used, 5d0h)", self.render())

    def test_band_after_a_login_switch_does_not_override(self):
        # Review 1 F1, probe c02: `sessions` still maps the session to A after /login to B.
        a = self.band_entry(P=80.0, resets=FIVE_RESET + 3600, P7=60.0, week=WEEK_RESET + 2 * 86400)
        self.write_band(dict(a, accounts={"A": a}, sessions={SID: "A"}))
        self.assertIn("band steady (5h 14%, 3h00m · 7d 22% used, 5d0h)", self.render())

    def test_five_hour_override_needs_the_same_week_reset(self):
        # Two logins may share a five-hour reset (both on the hour); the seven-day reset is the
        # writer's account key, so a different one keeps the payload's five-hour figure too.
        self.write_band(self.band_entry(P=80.0, resets=FIVE_RESET, P7=60.0, week=WEEK_RESET + 2 * 86400))
        self.assertIn("(5h 14%, 3h00m · 7d 22% used, 5d0h)", self.render())
        # With no seven-day reset in the band, nothing ties it to this login (landing L3).
        entry = self.band_entry(P=80.0, resets=FIVE_RESET, P7=None)
        entry["week_resets"] = None
        self.write_band(entry)
        self.assertIn("(5h 14%, 3h00m · 7d 22% used, 5d0h)", self.render())

    def test_stale_band_is_ignored(self):
        self.write_band(self.band_entry(at=NOW - 16 * 60))
        line = self.render()
        self.assertIn("band steady (5h 14%, 3h00m · 7d 22% used, 5d0h)", line)
        # No `at` at all is no proof of freshness either.
        entry = self.band_entry()
        del entry["at"]
        self.write_band(entry)
        self.assertIn("(5h 14%, 3h00m · 7d 22% used, 5d0h)", self.render())

    def test_no_band_leaves_todays_behaviour(self):
        line = self.render()
        self.assertIn("band steady (5h 14%, 3h00m · 7d 22% used, 5d0h)", line)

    def test_band_of_another_login_does_not_override(self):
        other = self.band_entry(P=80.0, P7=60.0)
        mine = self.band_entry(P=20.0, P7=25.0)
        self.write_band(dict(other, accounts={"a": other, "b": mine}, sessions={SID: "b"}))
        self.assertIn("(5h 20%, 3h00m · 7d 25% used,", self.render())
        # The session is not in `sessions`: the top level may be another login's, so no override.
        self.write_band(dict(other, accounts={"a": other, "b": mine}, sessions={"cc-other": "a"}))
        self.assertIn("(5h 14%, 3h00m · 7d 22% used,", self.render())

    def test_band_still_fills_a_window_the_payload_lacks(self):
        # Landing L12: band.json ties the entry to this session, as only a tied entry fills.
        entry = self.band_entry(P=40.0, P7=30.0)
        self.write_band(dict(entry, accounts={"a": entry}, sessions={SID: "a"}))
        line = self.render(rate_limits=False)
        self.assertIn("(5h 40%, 3h00m · 7d 30% used,", line)

    def test_resets_within_60_seconds_are_one_window(self):
        # Review 1 F3: 30 s apart either way is the same window, so the larger band figure
        # wins; 90 s apart either way is not, so the payload's stays.
        for delta in (-30, 30):
            with self.subTest(delta=delta):
                self.write_band(self.band_entry(P=40.0, resets=FIVE_RESET + delta, P7=None))
                reset = "2h59m" if delta < 0 else "3h00m"
                self.assertIn("(5h 40%, " + reset + " · 7d 22% used,", self.render())
        for delta in (-90, 90):
            with self.subTest(delta=delta):
                self.write_band(self.band_entry(P=40.0, resets=FIVE_RESET + delta, P7=None))
                self.assertIn("(5h 14%, 3h00m · 7d 22% used, 5d0h)", self.render())

    def test_corrupt_band_numbers_are_no_figure_and_never_raise(self):
        # Review 1 F2 (probes c03 to c06) and N1, N2: a number of band.json that is not finite
        # and in range is no figure. The intact entry below would replace both windows.
        huge = 10 ** 400
        cases = [
            (dict(at="9" * 400), "(5h 14%, 3h00m · 7d 22% used, 5d0h)"),
            (dict(at=huge), "(5h 14%, 3h00m · 7d 22% used, 5d0h)"),
            (dict(at=float("nan")), "(5h 14%, 3h00m · 7d 22% used, 5d0h)"),
            (dict(at=float("-inf")), "(5h 14%, 3h00m · 7d 22% used, 5d0h)"),
            (dict(at="²"), "(5h 14%, 3h00m · 7d 22% used, 5d0h)"),
            (dict(at=True), "(5h 14%, 3h00m · 7d 22% used, 5d0h)"),
            (dict(at=_iso(NOW + 365 * 86400)), "(5h 14%, 3h00m · 7d 22% used, 5d0h)"),
            (dict(P=huge), "(5h 14%, 3h00m · 7d 30% used, 5d0h)"),
            (dict(P=float("nan")), "(5h 14%, 3h00m · 7d 30% used, 5d0h)"),
            (dict(P=float("inf")), "(5h 14%, 3h00m · 7d 30% used, 5d0h)"),
            (dict(P=-5.0), "(5h 14%, 3h00m · 7d 30% used, 5d0h)"),
            (dict(P7=huge), "(5h 40%, 3h00m · 7d 22% used, 5d0h)"),
            (dict(P7=float("nan")), "(5h 40%, 3h00m · 7d 22% used, 5d0h)"),
            (dict(resetsAt=huge), "(5h 14%, 3h00m · 7d 30% used, 5d0h)"),
            (dict(resetsAt="9" * 400), "(5h 14%, 3h00m · 7d 30% used, 5d0h)"),
            (dict(resetsAt=float("inf")), "(5h 14%, 3h00m · 7d 30% used, 5d0h)"),
            (dict(resetsAt="9999-12-31T23:59:59-23:59"), "(5h 14%, 3h00m · 7d 30% used, 5d0h)"),
            # A seven-day reset that is no figure ties the entry to no login (landing L3).
            (dict(week_resets=huge), "(5h 14%, 3h00m · 7d 22% used, 5d0h)"),
            (dict(week_resets="9" * 400), "(5h 14%, 3h00m · 7d 22% used, 5d0h)"),
        ]
        for fields, want in cases:
            with self.subTest(fields=str(fields)[:40]):
                entry = self.band_entry(P=40.0, resets=FIVE_RESET + 30, P7=30.0)
                entry.update(fields)
                self.write_band(entry)
                self.assertIn(want, self.render())
                # With no payload figure the line still never raises; an entry that fills no
                # window leaves no band segment (qa2-harness-sanitization R6).
                self.assertIn("ctx ", self.render(rate_limits=False))

    def test_odd_band_shapes_never_raise(self):
        entry = self.band_entry()
        for doc in [
            dict(entry, accounts={"A": entry}, sessions={SID: ["A"]}),
            dict(entry, running=float("inf")),
            dict(entry, running=10 ** 400),
            dict(entry, accounts=[1], sessions={SID: "A"}),
        ]:
            with self.subTest(doc=str(doc)[-40:]):
                self.write_band(doc)
                self.assertIn("band ", self.render())
                self.assertIn("ctx ", self.render(rate_limits=False))  # qa2 R6: no band segment
        adir = os.path.join(self.state, "-".join(("claude", "code", "session")), "admission")
        self.write(os.path.join(adir, "band.json"), "[" * 100000 + "]" * 100000)
        self.assertIn("(5h 14%, 3h00m · 7d 22% used, 5d0h)", self.render())


class SyncRefreshIntervalTest(HarnessBase):
    """R2: `sync` writes `statusLine.refreshInterval` 60 and keeps a value the user set."""

    def setUp(self):
        super().setUp()
        self.cset = os.path.join(self.tmp, "claude-settings.json")
        self.sync_env = dict(os.environ, AGENTIK_CLAUDE_SETTINGS=self.cset)
        launcher = os.path.join(os.path.abspath(self.home), ".local", "bin", "agentik-harness")
        self.cmd = "%s statusline --host claude" % launcher

    def sync(self):
        from agentik_harness.sync import sync_targets
        res = sync_targets(host="claude", repos=[self.repo], env=self.sync_env)
        self.assertTrue(res["ok"])
        return res["actions"][0]["status"]

    def saved(self):
        with open(self.cset, encoding="utf-8") as fh:
            return json.load(fh)

    def test_new_status_line_gets_refresh_interval_60(self):
        self.write(self.cset, json.dumps({"model": "opus"}))
        self.assertEqual(self.sync(), "wrote")
        self.assertEqual(
            self.saved()["statusLine"],
            {"type": "command", "command": self.cmd, "refreshInterval": 60},
        )
        self.assertEqual(self.saved()["model"], "opus")
        self.assertEqual(self.sync(), "fresh")

    def test_agentik_status_line_without_interval_gains_60(self):
        self.write(self.cset, json.dumps({"statusLine": {"type": "command", "command": self.cmd}}))
        self.assertEqual(self.sync(), "wrote")
        self.assertEqual(self.saved()["statusLine"]["refreshInterval"], 60)

    def test_user_interval_is_kept_and_fresh(self):
        doc = {"statusLine": {"type": "command", "command": self.cmd, "refreshInterval": 5}}
        self.write(self.cset, json.dumps(doc))
        self.assertEqual(self.sync(), "fresh")
        self.assertEqual(self.saved(), doc)

    def test_user_interval_survives_a_command_rewrite(self):
        legacy = "~/.local/bin/agentik-harness statusline --host claude"
        self.write(self.cset, json.dumps(
            {"statusLine": {"type": "command", "command": legacy, "refreshInterval": 30}}
        ))
        self.assertEqual(self.sync(), "wrote")
        self.assertEqual(
            self.saved()["statusLine"],
            {"type": "command", "command": self.cmd, "refreshInterval": 30},
        )

    def test_other_status_line_keys_are_kept_and_fresh(self):
        # Review 1 F4 (R4): keys besides type and command stay; matching type and command
        # with an interval of at least 1 is fresh.
        doc = {"statusLine": {"type": "command", "command": self.cmd, "refreshInterval": 60, "padding": 2}}
        self.write(self.cset, json.dumps(doc))
        self.assertEqual(self.sync(), "fresh")
        self.assertEqual(self.saved(), doc)

    def test_other_status_line_keys_survive_a_command_rewrite(self):
        legacy = "~/.local/bin/agentik-harness statusline --host claude"
        self.write(self.cset, json.dumps({"statusLine": {"type": "command", "command": legacy, "padding": 2}}))
        self.assertEqual(self.sync(), "wrote")
        self.assertEqual(
            self.saved()["statusLine"],
            {"type": "command", "command": self.cmd, "padding": 2, "refreshInterval": 60},
        )
        self.assertEqual(self.sync(), "fresh")

    def test_interval_below_one_or_not_a_finite_number_becomes_60(self):
        # Review 1 N8 and N9: 0, 0.5, a string, a bool, Infinity, NaN and an int too large
        # for a float are no interval.
        for bad in (0, 0.5, "30", True, float("inf"), float("nan"), 10 ** 400):
            with self.subTest(bad=bad):
                self.write(self.cset, json.dumps(
                    {"statusLine": {"type": "command", "command": self.cmd, "refreshInterval": bad, "padding": 1}}
                ))
                self.assertEqual(self.sync(), "wrote")
                self.assertEqual(
                    self.saved()["statusLine"],
                    {"type": "command", "command": self.cmd, "refreshInterval": 60, "padding": 1},
                )
