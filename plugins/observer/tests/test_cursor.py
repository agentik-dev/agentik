"""Since you last looked (observer-r1 sections 3.4 and 7)."""
import os
import unittest

from observer import cli, cursor
from tests import kit

NOW = kit.NOW
LATER = "2026-10-16T13:00:00Z"


class TestCursor(kit.FixtureCase):
    def report(self, now=kit.NOW_ISO, *extra):
        code, out, err = self.cli("report", "--ps", self.ps_path, "--now", now, *extra)
        self.assertEqual(code, 0, err)
        return out.splitlines()

    def test_the_first_look_shows_the_whole_doneness_and_the_last_commit(self):
        self.assertEqual(cursor.read(), {"at": None, "sessions": {}})
        lines = self.report()
        stuck = next(line for line in lines if line.startswith("alpha/62a565e4"))
        self.assertIn("last commit: act 3, the importer's dry run", stuck)
        self.assertIn("3 done", stuck)
        self.assertIn("next: Act 3", stuck)

    def test_the_next_look_shows_what_moved_since(self):
        self.report()
        alpha = os.path.join(self.repos, "alpha")
        with open(os.path.join(alpha, "log.txt"), "a", encoding="utf-8") as fh:
            fh.write("act 4\n")
        kit._git(alpha, "commit", "-q", "-am", "act 4, the merge", when="2026-10-16T12:30:00+00:00")
        charter = os.path.join(alpha, "history", "sittings", "2026-10-16-1-orient.md")
        with open(charter, encoding="utf-8") as fh:
            text = fh.read()
        with open(charter, "w", encoding="utf-8") as fh:
            fh.write(text.replace("## Handover", "- [x] Act 3 (12:00 to 12:30): the dry run.\n\n## Handover"))
        stuck = next(line for line in self.report(LATER) if line.startswith("alpha/62a565e4"))
        self.assertIn("1 commit since 12:00 (newest: act 4, the merge)", stuck)
        self.assertIn("+1 done", stuck)
        self.assertNotIn("next:", stuck)

    def test_since_overrides_the_cursor_once(self):
        self.report()
        lines = self.report(kit.NOW_ISO, "--since", "3h", "--peek")
        stuck = next(line for line in lines if line.startswith("alpha/62a565e4"))
        self.assertIn("2 commits since 09:00", stuck)
        self.assertEqual(cursor.read()["at"], NOW)

    def test_a_misshapen_cursor_reads_as_no_look(self):
        os.makedirs(self.observer_state)
        with open(cursor.path(), "w", encoding="utf-8") as fh:
            fh.write("[1, 2")
        self.assertEqual(cursor.read(), {"at": None, "sessions": {}})

    def test_invalid_time_cannot_reuse_prior_session_entries(self):
        for value in (True, False, -1, float("nan"), float("inf"), 1e300, 10 ** 500):
            with self.subTest(value=value):
                cursor.write(value, {"old": {"done": 1}})
                self.assertEqual(cursor.read(), {"at": None, "sessions": {}})
        self.assertIn("last commit: act 3", "\n".join(self.report()))

    def test_malformed_count_affects_only_its_session(self):
        self.report()
        sessions = cursor.read()["sessions"]
        sid = next(key for key in sessions if key.startswith("62a565e4"))
        sessions[sid]["done"] = "three"
        cursor.write(NOW, sessions)
        stuck = next(line for line in self.report(LATER) if line.startswith("alpha/62a565e4"))
        self.assertIn("3 done", stuck)
        self.assertIn("last commit: act 3", stuck)

    def test_relative_since_outside_epoch_is_a_usage_error(self):
        for value in ("999999d", "9" * 5000 + "h"):
            with self.subTest(length=len(value)), self.assertRaises(cli.UsageError):
                cli.parse_since(value, NOW)

    def test_since_forms(self):
        self.assertEqual(cli.parse_since("3h", NOW), NOW - 3 * 3600)
        self.assertEqual(cli.parse_since("90m", NOW), NOW - 90 * 60)
        self.assertEqual(cli.parse_since("11:00", NOW), NOW - 3600)
        self.assertEqual(cli.parse_since("13:00", NOW), NOW - 23 * 3600)
        self.assertEqual(cli.parse_since("2026-10-16T10:00:00Z", NOW), NOW - 7200)
        with self.assertRaises(cli.UsageError):
            cli.parse_since("soon", NOW)


if __name__ == "__main__":
    unittest.main()
