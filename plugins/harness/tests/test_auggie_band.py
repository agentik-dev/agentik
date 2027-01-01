"""Display only the Auggie hook sample belonging to the current session."""
import hashlib
import io
import json
import os
from pathlib import Path
import time
from unittest import mock

from agentik_harness import band, usage_auggie
from agentik_harness.auggie_session import AuggieAdapter
from agentik_harness.band import format_band_markdown, patch_meter
from agentik_harness.session_loop import SessionSupervisor
from agentik_harness.statusline import render_statusline
from tests.test_harness import HarnessBase


class AuggieBandTest(HarnessBase):
    def setUp(self):
        super().setUp()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        os.environ.update(AGENTIK_AUGGIE_BIN="", AUGGIE_SESSION_ID="parent.1")
        self.state_root = Path(self.state) / "agentik-harness"
        self.cache = self.state_root / "statusline/auggie-parent.1.json"
        self.credit = self.state_root / "auggie-usage.json"
        self.write(str(self.credit), '{"used_ratio":0.25}')

    def hook(self, tokens, sid="parent.1"):
        payload = dict(session_id=sid, cwd=self.repo, model="sonnet")
        if tokens is not None:
            payload["usage"] = {"total_tokens": tokens}
        with mock.patch("sys.stdin", io.StringIO(json.dumps(payload))):
            rc, out, err = self.run_cli("hook", "--host", "auggie", "UserPromptSubmit")
        self.assertEqual(rc, 0, err)
        return json.loads(out)["systemMessage"]

    def launch(self):
        adapter = AuggieAdapter([])
        sup = SessionSupervisor([], adapter=adapter, auto_rotate=True)
        adapter.prepare(sup)
        os.environ.clear()
        os.environ.update(sup.child_env())
        return adapter.key

    def snapshot(self, *flags, code=0):
        rc, out, err = self.run_cli("band", "--json", *flags)
        self.assertEqual(rc, code, err)
        snap = json.loads(out)
        self.assertEqual(snap["host"], "auggie")
        for value in ("parent.1", self.repo, os.environ.get("AGENTIK_AUGGIE_LAUNCH")):
            if value:
                self.assertNotIn(value, json.dumps(snap["context"]))
        return snap

    def absent(self, *flags, code=0):
        snap = self.snapshot(*flags, code=code)
        c = snap["context"]
        for field in ("estimated_tokens", "ratio", "mark"):
            self.assertIsNone(c[field])
        self.assertTrue(c["reason"])
        self.assertIn(c["reason"], format_band_markdown(snap))
        return c["reason"]

    def test_supervised_no_exported_id_and_credit_status(self):
        key = self.launch()
        self.assertNotIn("AUGGIE_SESSION_ID", os.environ)
        self.absent()
        self.assertIn("175000 / 180000 (97%)", self.hook(175000))
        meter = self.state_root / "sessions" / key / "meter.json"
        before = self.cache.read_bytes(), meter.read_bytes()
        for code in (0, 3):
            if code:
                self.credit.unlink()
            snap = self.snapshot(code=code)
            self.assertEqual(snap["available"], code == 0)
            c = snap["context"]
            self.assertEqual((c["estimated_tokens"], c["ceiling_tokens"], c["mark"]),
                             (175000, 180000, "RESPAWN"))
            self.assertEqual(c["ratio"], 175000 / 180000)
            self.assertIn("97% [RESPAWN]", format_band_markdown(snap))
            rc, out, err = self.run_cli("band")
            self.assertEqual(rc, code, err)
            self.assertIn("175k/180k (97% RESPAWN)", out)
        self.assertEqual(before, (self.cache.read_bytes(), meter.read_bytes()))
        with mock.patch.dict(os.environ, AGENTIK_ROLE="worker"):
            self.absent(code=1)

    def test_direct_override_zero_rounding_missing_and_aliases(self):
        self.write(os.path.join(self.repo, ".agentik/config.yaml"), "context:\n  auggie_ceiling_tokens: 140000\n")
        os.environ["AUGMENT_SESSION_ID"] = os.environ.pop("AUGGIE_SESSION_ID")
        self.hook(0)
        c = self.snapshot()["context"]
        self.assertEqual((c["estimated_tokens"], c["mark"], c["ceiling_tokens"]), (0, "OK", 140000))
        self.hook(59500)
        self.assertIn("43%", format_band_markdown(self.snapshot()))
        self.assertIn("43% OK", self.run_cli("quota")[1])
        self.hook(125999)
        self.assertEqual(self.snapshot()["context"]["mark"], "CHECKPOINT")
        self.assertIn("125999/140000 (90% CHECKPOINT)", self.run_cli("band")[1])
        self.hook(None)
        reason = self.absent()
        rc, out, err = self.run_cli("band")
        self.assertEqual(rc, 0, err)
        self.assertIn(reason, out)
        self.assertNotIn("0% OK", out)

    def test_direct_binds_session_workspace_and_host(self):
        self.hook(0)
        self.hook(175000, sid="other")
        patch_meter("foreign", dict(estimated_tokens=555, ceiling_tokens=350000, mark="OK", ratio=0.01))
        os.environ["ANTIGRAVITY_CONVERSATION_ID"] = "foreign"
        self.assertEqual(self.snapshot()["context"]["estimated_tokens"], 0)
        self.absent("--repo", self.home)
        sub = Path(self.repo) / "sub"
        sub.mkdir()
        self.assertEqual(self.snapshot("--repo", str(sub))["context"]["estimated_tokens"], 0)
        os.environ["AUGGIE_SESSION_ID"] = "other"
        self.assertEqual(self.snapshot()["context"]["estimated_tokens"], 175000)
        os.environ.pop("AUGGIE_SESSION_ID")
        self.absent("--driver", "auggie")
        self.assertEqual(json.loads(self.run_cli("band", "--driver", "agy", "--json")[1])
                         ["context"]["estimated_tokens"], 555)

    def test_explicit_driver_cannot_select_foreign_identity(self):
        self.hook(175000)
        os.environ["ANTIGRAVITY_CONVERSATION_ID"] = os.environ.pop("AUGGIE_SESSION_ID")
        self.absent("--driver", "auggie")

    def test_normalized_id_without_native_variable(self):
        self.launch()
        self.hook(1000, sid="native/name")
        self.assertEqual(self.snapshot()["context"]["estimated_tokens"], 1000)

    def test_launch_identity_and_closure(self):
        direct = dict(os.environ)
        key = self.launch()
        self.hook(175000)
        with mock.patch.dict(os.environ, direct, clear=True):
            self.absent()
        with mock.patch.dict(os.environ, AGENTIK_SESSION_ID="parent.1", AUGMENT_SESSION_ID="parent.1"):
            self.assertEqual(self.snapshot()["context"]["mark"], "RESPAWN")
            for name, value in (("AUGGIE_SESSION_ID", "other"), ("AUGMENT_SESSION_ID", "other"),
                                ("AGENTIK_SESSION_ID", "other"), ("AGENTIK_ROLE", "worker"),
                                ("AGENTIK_LAUNCH_ID", "old"), ("AGENTIK_SUPERVISOR_PID", "0")):
                with self.subTest(name=name), mock.patch.dict(os.environ, {name: value}):
                    self.absent()
        patch_meter(key, {"closed": True})
        self.absent()
        old = self.cache.read_bytes()
        self.launch()
        self.hook(0)
        self.cache.write_bytes(old)
        self.absent()

    def test_malformed_stale_or_unrelated_cache(self):
        self.hook(175000)
        source = json.loads(self.cache.read_text())
        for name, value in (("updated_at_epoch", time.time() - 181), ("updated_at_epoch", time.time() + 60),
                            ("updated_at_epoch", float("nan")), ("updated_at_epoch", 10**350),
                            ("workspace", "/bad\0path"), ("workspace", "/bad\ud800"),
                            ("host", "agy"), ("workspace", self.home), ("session_id", "other"),
                            ("estimated_tokens", -1), ("estimated_tokens", True), ("estimated_tokens", 1.5),
                            ("ceiling_tokens", 0), ("mark", "other")):
            with self.subTest(name=name):
                self.cache.write_text(json.dumps(dict(source, **{name: value})))
                self.absent()
        for raw in ("{}", "not json", "[]", json.dumps(source) + " " * 100000):
            self.cache.write_text(raw)
            self.absent()
        self.cache.unlink()
        os.mkfifo(self.cache)
        self.absent()

    def test_alternating_normalized_id_samples(self):
        native = "native/name"
        sid = "auggie-" + hashlib.sha256(native.encode()).hexdigest()
        for supervised in (False, True):
            with mock.patch.dict(os.environ):
                if supervised:
                    self.launch()
                os.environ.update(AGENTIK_DRIVER="auggie", AGENTIK_SESSION_ID=sid, AUGGIE_SESSION_ID=native)
                # Make chronology independent of clock resolution and filesystem ordering.
                start = int(time.time()) - 10
                for index, (payload_id, tokens) in enumerate(((None, 0), (native, 175000),
                                                               (None, 125), (native, None),
                                                               (native, 350), (None, None))):
                    with self.subTest(supervised=supervised, index=index):
                        with mock.patch("time.time", return_value=start + index):
                            self.hook(tokens, sid=payload_id)
                        if tokens is None:
                            self.absent()
                        else:
                            self.assertEqual(self.snapshot()["context"]["estimated_tokens"], tokens)

    def test_ambiguous_sample_times(self):
        native = "native/name"
        sid = "auggie-" + hashlib.sha256(native.encode()).hexdigest()
        os.environ.update(AGENTIK_DRIVER="auggie", AGENTIK_SESSION_ID=sid, AUGGIE_SESSION_ID=native)
        self.hook(0, sid=None)
        self.hook(175000, sid=native)
        first = self.cache.parent / ("auggie-" + sid + ".json")
        second = self.cache.parent / (sid + ".json")
        a, b = json.loads(first.read_text()), json.loads(second.read_text())
        stamp = int(time.time()) - 5
        for invalid in (stamp, None, float("nan"), stamp + 600, "bad"):
            for x, y in ((stamp, invalid), (invalid, stamp)):
                with self.subTest(x=x, y=y):
                    first.write_text(json.dumps(dict(a, updated_at_epoch=x)))
                    second.write_text(json.dumps(dict(b, updated_at_epoch=y)))
                    self.absent()
        first.write_text(json.dumps(dict(a, updated_at_epoch=stamp - 300)))
        second.write_text(json.dumps(dict(b, updated_at_epoch=stamp)))
        self.assertEqual(self.snapshot()["context"]["mark"], "RESPAWN")

    def test_invalid_ratios_do_not_report_credit(self):
        for value in ("nan", float("inf"), 10 ** 500, False):
            with self.subTest(value=value):
                self.assertIsNone(band.normalize_auggie_usage({"usedRatio": value}))

    def test_refresh_reads_only_the_selected_provider(self):
        # Auggie's credit is read for Auggie alone. Every other host keeps the Antigravity usage
        # read, so `band --refresh` under `defaults.host: claude` still refreshes it (hold 4).
        for host in ("claude", "codex", "agy", "auggie"):
            with self.subTest(host=host), \
                    mock.patch.object(band, "read_auggie_usage", return_value={"used_ratio": 0.7}) as aug, \
                    mock.patch.object(band, "read_agy_usage", return_value=(None, "unavailable")) as agy:
                snap = band.collect_band_snapshot(cwd=self.repo, host=host, refresh=True)
                self.assertEqual(aug.call_count, int(host == "auggie"))
                self.assertEqual(agy.call_count, int(host != "auggie"))
                if host != "auggie":
                    self.assertIs(agy.call_args.kwargs["refresh"], True)
                self.assertEqual(snap["probe_attempts"], [])

    def test_statusline_cache_miss_never_probes(self):
        self.credit.unlink()
        env = dict(os.environ, AGY_BIN="absent-agy", AGENTIK_AUGGIE_BIN="absent-auggie")
        env.pop("AGENTIK_AGY_USAGE_JSON", None)
        for host in ("auggie", "agy", "claude"):
            with self.subTest(host=host), \
                    mock.patch("subprocess.run", side_effect=AssertionError("statusline ran a child")), \
                    mock.patch.object(usage_auggie, "_probe_auggie_local_files", side_effect=AssertionError("scanned")):
                line = render_statusline({"cwd": self.repo}, host=host, color=False, env=env)
                if host != "claude":
                    self.assertIn("band unknown", line)

    def test_only_the_selected_host_routes_work(self):
        os.environ.pop("AUGGIE_SESSION_ID")
        os.environ["AGY_BIN"] = os.path.join(self.home, "absent")
        fields = ("band", "design_model", "build_model", "max_workers", "cooldown_seconds")
        agy = json.dumps({"groups": [{"id": "gemini-5h", "remaining_fraction": 0.25}]})
        unknown = ("unknown", "flash_lite", "flash_lite", 0, 0)
        paced = ("paced", "pro", "flash_lite", 1, 90)
        for default in ("auggie", "agy"):
            self.write(os.path.join(self.repo, ".agentik/config.yaml"), "defaults:\n  host: %s\n" % default)
            for usage in ("", agy):
                os.environ["AGENTIK_AGY_USAGE_JSON"] = usage
                for ratio, expected in ((0.05, ("steady", "pro", "flash", 1, 0)),
                                        (0.7, paced),
                                        (0.9, ("conserve", "flash", "flash_lite", 1, 180)),
                                        (0.99, ("reserve", "flash_lite", "flash_lite", 0, 0)),
                                        (None, unknown)):
                    if ratio is None:
                        self.credit.unlink()
                    else:
                        self.write(str(self.credit), json.dumps({"used_ratio": ratio}))
                    for host in ("auggie", "agy"):
                        with self.subTest(default=default, usage=usage, ratio=ratio, host=host):
                            rc, out, err = self.run_cli("band", "--host", host, "--json")
                            self.assertEqual(rc, 3 if host == "auggie" and ratio is None else 0, err)
                            band = json.loads(out)["band"]
                            want = expected if host == "auggie" else (paced if usage else unknown)
                            self.assertEqual(tuple(band[k] for k in fields), want)
                            if host == "auggie":
                                self.assertEqual(band["buckets"], {})
                                payload = dict(session_id="parent.1", cwd=self.repo)
                                with mock.patch("sys.stdin", io.StringIO(json.dumps(payload))):
                                    rc, _, err = self.run_cli("hook", "--host", host, "SessionStart")
                                self.assertEqual(rc, 0, err)
                                self.assertEqual(json.loads(self.cache.read_text())["band"], want[0])
                            else:
                                payload = dict(conversationId="agy-parent", cwd=self.repo)
                                with mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), \
                                        mock.patch("agentik_harness.band.read_auggie_usage",
                                                   return_value={"used_ratio": ratio}):
                                    rc, out, err = self.run_cli("hook", "--host", host, "SessionStart")
                                self.assertEqual(rc, 0, err)
                                message = json.loads(out)["injectSteps"][0]["systemMessage"]
                                self.assertIn("band `%s`" % want[0], message["metadata"]["user_markdown"])
                                self.assertIn("build model `%s`, max workers %d" % want[2:4],
                                              message["systemMessage"])

    def test_ascii_statusline_includes_paced_credits_without_unicode(self):
        payload = dict(session_id="parent.1", cwd=self.repo, usage={"total_tokens": 1000},
                       credits={"used_usd": 140, "monthly_limit_usd": 200})
        for term_name, flag in (("dumb", False), ("xterm", True)):
            with self.subTest(term_name=term_name):
                line = render_statusline(payload, host="auggie", color=False, ascii_mode=flag,
                                         env=dict(os.environ, TERM=term_name))
                self.assertTrue(line.isascii(), line)
                self.assertIn(" | band paced ($140/$200 mo | 70%)", line)
                self.assertIn("ctx --------", line)

    def test_session_start_uses_the_same_credit_thresholds(self):
        self.write(str(self.credit), json.dumps({"used_ratio": 0.7}))
        self.assertEqual(self.snapshot("--host", "auggie")["band"]["band"], "paced")
        for credits in ({}, {"used_percentage": 70}, {"used_usd": 140, "monthly_limit_usd": 200}):
            payload = dict(session_id="parent.1", cwd=self.repo, credits=credits)
            with self.subTest(credits=credits), mock.patch("sys.stdin", io.StringIO(json.dumps(payload))):
                rc, _, err = self.run_cli("hook", "--host", "auggie", "SessionStart")
                self.assertEqual(rc, 0, err)
                self.assertEqual(json.loads(self.cache.read_text())["band"], "paced")

    def test_explicit_agy_hook_with_auggie_default_and_partial_meter(self):
        os.environ.pop("AUGGIE_SESSION_ID")
        self.write(os.path.join(self.repo, ".agentik/config.yaml"), "defaults:\n  host: auggie\n")
        os.environ["AGY_BIN"] = os.path.join(self.home, "absent")
        meter = self.state_root / "sessions/agy-parent/meter.json"
        payload = json.dumps(dict(conversationId="agy-parent", cwd=self.repo))
        for event in ("SessionStart", "PreInvocation"):
            for fields in ({}, {"estimated_tokens": 4321},
                           {"estimated_tokens": 175000, "ceiling_tokens": 350000, "mark": "OK"}):
                with self.subTest(event=event, fields=fields):
                    self.write(str(meter), json.dumps(dict(conversation_id="agy-parent", workspace=self.repo,
                                                         agent_state="working", **fields)))
                    with mock.patch("sys.stdin", io.StringIO(payload)), \
                            mock.patch("agentik_harness.band.read_auggie_usage",
                                       return_value={"used_ratio": 0.05}):
                        rc, out, err = self.run_cli("hook", "--host", "agy", event)
                    self.assertEqual(rc, 0, err)
                    msg = json.loads(out)["injectSteps"][0]["systemMessage"]
                    self.assertIn("band `unknown`", msg["metadata"]["user_markdown"])
                    if event == "SessionStart":
                        self.assertIn("build model `flash_lite`, max workers 0", msg["systemMessage"])

    def test_incomplete_launch_cannot_cross_direct_boundary(self):
        self.hook(175000)
        direct = dict(os.environ)
        self.launch()
        os.environ["AUGGIE_SESSION_ID"] = "parent.1"
        with self.subTest(source="direct"), mock.patch.dict(os.environ):
            os.environ.pop("AGENTIK_AUGGIE_LAUNCH")
            self.absent()
        self.hook(0)
        sample = json.loads(self.cache.read_text())
        del sample["launch"]
        self.cache.write_text(json.dumps(sample))
        with self.subTest(source="supervised"), mock.patch.dict(os.environ, direct, clear=True):
            self.absent()
