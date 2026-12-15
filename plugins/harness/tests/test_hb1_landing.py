"""Row hb1-banner-usage, its landing (L2 to L5): `sync` rewrites a settings file only when it
must, and then keeps its mode and its link under a lock; the status line ties a band figure to
this session's login and to a reading newer than its own."""

import fcntl
import json
import os
import stat
import threading

from agentik_harness.statusline import render_statusline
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

    def band_entry(self, P=80.0, resets=FIVE_RESET, P7=60.0, week=WEEK_RESET, at=NOW - 120):
        return {"P": P, "resetsAt": _iso(resets), "until": _iso(resets), "bound": "five_hour",
                "P7": P7, "week_resets": None if week is None else _iso(week),
                "window": "five_hour", "at": _iso(at)}

    def render(self, five=(14, FIVE_RESET), week=(22, WEEK_RESET)):
        seven = {"used_percentage": week[0]}
        if week[1] is not None:
            seven["resets_at"] = week[1]
        payload = {
            "hook_event_name": "Status", "session_id": SID, "cwd": self.repo,
            "model": {"id": "claude-opus-5-5", "display_name": "Opus"},
            "rate_limits": {"five_hour": {"used_percentage": five[0], "resets_at": five[1]},
                            "seven_day": seven},
        }
        return render_statusline(payload, color=False, now=NOW)


class BandLoginTest(_Band, HarnessBase):
    """L3 (review B6): a band figure replaces the payload's only for this session's login, whose
    identity is the seven-day reset (the writer's account key): both known and the same."""

    def test_mapped_login_without_a_week_reset_keeps_the_payload(self):
        # Probe r12: sessions[sid] names A, and A's entry has no seven-day reset.
        a = self.band_entry(P7=None, week=None)
        self.write_band(dict(a, accounts={"a": a}, sessions={SID: "a"}))
        self.assertIn("(5h 14% · wk 22%, 3h00m)", self.render())

    def test_band_without_a_week_reset_keeps_the_payload(self):
        # Probe r13: no accounts map, and the band has no seven-day reset.
        self.write_band(self.band_entry(P7=None, week=None))
        self.assertIn("(5h 14% · wk 22%, 3h00m)", self.render())

    def test_payload_without_a_week_reset_keeps_its_figure(self):
        # Probe r14: the payload's seven-day figure has no reset; the band is of another week.
        self.write_band(self.band_entry(week=WEEK_RESET + 2 * 86400))
        self.assertIn("(5h 14% · wk 22%, 3h00m)", self.render(week=(22, None)))

    def test_the_same_login_still_replaces(self):
        # Both seven-day resets known and the same: the larger band figure of one window wins.
        self.write_band(self.band_entry())
        self.assertIn("(5h 80% · wk 60%, 3h00m)", self.render())


class GuardTest(_Band, HarnessBase):
    """L5 (wish n125): a payload percent that is no number is no figure, and `sync` reads a
    deeply nested `settings.json` as unreadable; neither raises."""

    def test_a_payload_percent_that_is_no_number_is_no_figure(self):
        for bad in ("many", "", [50], {"v": 50}, True, float("nan"), float("inf"), float("-inf"),
                    10 ** 400):
            with self.subTest(bad=repr(bad)[:20]):
                self.assertIn("band steady (wk 22%, 5d0h)", self.render(five=(bad, FIVE_RESET)))
                line = self.render(week=(bad, WEEK_RESET))
                self.assertIn("(5h 14%, 3h00m)", line)
        # A number in a string is read as before.
        self.assertIn("(5h 50% · wk 22%, 3h00m)", self.render(five=("50", FIVE_RESET)))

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
        self.assertIn("(5h 14% · wk 22%, 3h00m)", self.render())
        self.write_band(self.band_entry(P=14.0, P7=22.0))
        self.assertIn("(5h 14% · wk 22%, 3h00m)", self.render())

    def test_a_negative_band_percent_is_no_figure(self):
        # With no payload figure the band fills the line: a negative percent is no figure.
        self.write_band(self.band_entry(P=-5.0, P7=30.0))
        line = render_statusline({"hook_event_name": "Status", "session_id": SID, "cwd": self.repo},
                                 color=False, now=NOW)
        self.assertIn("(wk 30%,", line)
        self.assertNotIn("5h", line.rsplit("band", 1)[1])

    def test_an_epoch_past_the_upper_bound_is_no_time(self):
        from agentik_harness.statusline import EPOCH_MAX, _parse_reset_epoch
        self.assertEqual(_parse_reset_epoch(EPOCH_MAX), EPOCH_MAX)
        for val in (EPOCH_MAX + 1, str(int(EPOCH_MAX) + 1), "9999-12-31T23:59:59-23:59"):
            with self.subTest(val=val):
                self.assertIsNone(_parse_reset_epoch(val))
