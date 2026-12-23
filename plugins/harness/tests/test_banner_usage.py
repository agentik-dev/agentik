"""Shared terminal banner, with temporary homes and synthetic host readings."""

import json
import os
import tempfile

from agentik_term import term
from agentik_harness.band import read_meter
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

    def test_active_family_is_visible_when_pacing_uses_the_other_family(self):
        for model, active, other, key, remaining, expected in (
            ("claude-opus-5-5", "claude", "gemini", "gemini-weekly", 0.81, 19),
            ("gemini-4-carbon-high", "gemini", "claude", "3p-weekly", 1.0, 0),
        ):
            for width in (100, 150):
                with self.subTest(model=model, width=width):
                    line = self.render(conversation_id=model, model={"id": model}, terminal_width=width,
                                       quota={key: {"remaining_fraction": remaining}})
                    self.assertEqual(read_meter(model)["quota_bucket"], other)
                    self.assertIn("(" + active + " 5h ? · 7d ?", line)
                    if width == 100:
                        self.assertNotIn(other, line)
                    else:
                        self.assertIn(other + " " + term.GREEN + "7d %d%% used" % expected + term.RESET, line)

    def test_wide_fallback_keeps_a_measured_five_hour_zero(self):
        line = self.render(model={"id": "claude-opus-5-5"}, terminal_width=150,
                           quota={"gemini-5h": {"remaining_fraction": 1.0}})
        self.assertIn("(claude 5h ? · 7d ? · gemini 5h 0% · 7d ?)", line)

    def test_context_rounds_half_up_but_marks_follow_raw_usage(self):
        for tokens, expected in (
            (319999, "80% OK"), (320000, "80% CHECKPOINT"),
            (321999, "80% CHECKPOINT"), (322000, "81% CHECKPOINT"), (322001, "81% CHECKPOINT"),
            (359999, "90% CHECKPOINT"), (360000, "90% RESPAWN"),
        ):
            with self.subTest(tokens=tokens):
                line = self.render(rate_limits={}, context_window={
                    "context_window_size": 1000000, "current_usage": {"input_tokens": tokens},
                })
                self.assertIn("(" + expected + ")", line)

    def test_agy_context_rounds_once_with_and_without_a_meter(self):
        for persist in (False, True):
            for tokens, percent in ((281749, 80), (281750, 81), (281751, 81)):
                with self.subTest(persist=persist, tokens=tokens), tempfile.TemporaryDirectory(dir=self.tmp) as home:
                    env = {"HOME": home, "XDG_STATE_HOME": os.path.join(home, "state")}
                    payload = {"cwd": self.repo, "context_window": {"current_usage": {"input_tokens": tokens}}}
                    if persist:
                        payload["conversation_id"] = "conv-round"
                    line = render_statusline(payload, env=env, plain=True)
                    if persist:
                        meter = read_meter("conv-round", env=env)
                        self.assertEqual(meter["estimated_tokens"], tokens)
                        self.assertEqual(meter["ratio"], 0.805)
                    self.assertIn("(%d%% CHECKPOINT)" % percent, line)

    def test_queue_uses_the_session_state_root_even_before_its_first_gate(self):
        def populate(root, count):
            for i in range(1, count + 1):
                gid = "20260101-120000-%d" % i
                self.write(os.path.join(root, "gate", "queue", gid + ".json"), json.dumps({"id": gid}))

        legacy = os.path.join(self.state, "-".join(("claude", "code", "session")))
        current = os.path.join(self.state, "agentik-session")
        populate(legacy, 1)
        self.assertIn("machine gates 1 open", self.render(rate_limits={}))
        os.makedirs(os.path.join(current, "sessions"))
        self.assertNotIn("machine gates", self.render(rate_limits={}))
        populate(current, 2)
        self.assertIn("machine gates 2 open", self.render(rate_limits={}))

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
