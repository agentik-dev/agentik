"""Shared terminal banner, with temporary homes and synthetic host readings."""

import json
import os

from agentik_term import term
from agentik_harness.statusline import render_statusline
from tests.test_harness import HarnessBase


class BannerUsageTest(HarnessBase):
    def render(self, **payload):
        return render_statusline(dict(payload, cwd=self.repo), force_color=True)

    def test_weekly_rounding_and_color_do_not_follow_policy(self):
        for used, integer, color in (
            (0, 0, term.GREEN), (19, 19, term.GREEN), (80.49, 80, term.GREEN),
            (80.5, 81, term.YELLOW), (94.49, 94, term.YELLOW),
            (94.5, 95, term.RED), (100, 100, term.RED),
        ):
            with self.subTest(used=used):
                line = self.render(rate_limits={
                    "five_hour": {"used_percentage": 100},
                    "seven_day": {"used_percentage": used},
                })
                self.assertIn(term.RED + "reserve" + term.RESET, line)
                self.assertIn(color + "7d %d%% used" % integer + term.RESET, line)

    def test_remaining_inverted_once_and_absent_window_is_neutral(self):
        for remaining, expected, color in (
            (0.81, 19, term.GREEN), (0.195, 81, term.YELLOW), (0.055, 95, term.RED),
        ):
            line = self.render(quota={"gemini-weekly": {"remaining_fraction": remaining}})
            self.assertIn("gemini 5h ? · " + color + "7d %d%% used" % expected + term.RESET, line)
            self.assertNotIn("now", line)
        for weekly in ({}, {"remaining_fraction": None}, {"remaining_fraction": "bad"}):
            line = self.render(quota={"3p-5h": {"remaining_fraction": 1.0}, "3p-weekly": weekly})
            self.assertIn("claude 5h 0% · 7d ?", line)
            self.assertNotIn("7d 0%", line)

    def test_queue_includes_running_and_queued_jobs_across_repositories(self):
        gate = os.path.join(self.state, "agentik-session", "gate")
        for i in (1, 2):
            gid = "20260101-120000-%d" % i
            self.write(os.path.join(gate, "queue", gid + ".json"),
                       json.dumps({"id": gid, "repo": "project-%d" % i}))
        self.write(os.path.join(gate, gid, "check.json"), "{}")
        self.write(os.path.join(gate, "old", "job.json"), "{}")
        self.write(os.path.join(gate, "queue", "20260101-120000-3.json"), '{"id":"other"}')
        self.write(os.path.join(gate, "queue", "20260101-120000-4.json"), "{")
        self.write(os.path.join(gate, "queue", "junk.json"), '{"id":"junk"}')
        self.assertIn("machine gates 2 open", self.render(rate_limits={}))
