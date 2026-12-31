#!/usr/bin/python3
"""Packet al18: multi-host session_id, workspace cwd attribution, provider refusal sight (n45,
n46), and scribe merge header (n77).

Runs against temp homes and stand-ins; starts no real claude and spends nothing. Stdlib, 3.9.
"""
from __future__ import annotations

import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import time
import types as pytypes
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
LIB = os.path.join(REPO, "plugin", "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from apilane import cli, fanout, job as jobmod, ledger, messages, report, run as runmod, runs  # noqa: E402
from apilane import types as _types  # noqa: E402

FAKE_CLAUDE = os.path.join(HERE, "fake-claude")


def roots_in(home):
    return pytypes.SimpleNamespace(
        home=home,
        config=os.path.join(home, ".config", "agentik", "agents", "config.yaml"),
        state=os.path.join(home, ".local", "state", "agentik-agents", "api"),
        store=os.path.join(home, ".config", "agentik", "agents", "secrets", "k.sops.yaml"),
    )


def load_status_tool(name="claude_agents_al18"):
    path = os.path.join(LIB, "claude-agents")
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class SessionIdTest(unittest.TestCase):
    def test_precedence_and_fallback(self):
        self.assertEqual(cli.session_id({}), "none")
        self.assertEqual(cli.session_id({
            "CLAUDE_CODE_SESSION_ID": "cc-1",
            "AGENTIK_PARENT_SID": "ag-1",
            "ANTIGRAVITY_CONVERSATION_ID": "agy-1",
        }), "cc-1")
        self.assertEqual(cli.session_id({
            "CLAUDE_CODE_SESSION_ID": "",
            "AGENTIK_PARENT_SID": "ag-1",
            "ANTIGRAVITY_CONVERSATION_ID": "agy-1",
        }), "ag-1")
        self.assertEqual(cli.session_id({
            "CLAUDE_CODE_SESSION_ID": "bad/sid",
            "AGENTIK_PARENT_SID": "ag-2",
            "ANTIGRAVITY_CONVERSATION_ID": "agy-1",
        }), "ag-2")
        self.assertEqual(cli.session_id({
            "AGENTIK_PARENT_SID": "",
            "ANTIGRAVITY_CONVERSATION_ID": "agy-1",
        }), "agy-1")
        self.assertEqual(cli.session_id({
            "CLAUDE_CODE_SESSION_ID": "bad/1",
            "AGENTIK_PARENT_SID": "bad/2",
            "ANTIGRAVITY_CONVERSATION_ID": "a" * 129,
        }), "none")


class CwdAttributionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="al18-cwd-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.work = os.path.join(self.tmp, "work")
        self.repo = os.path.join(self.tmp, "repo")
        self.cwd_dir = os.path.join(self.tmp, "cwd")
        for d in (self.home, self.work, self.repo, self.cwd_dir):
            os.makedirs(d)
        self.roots = roots_in(self.home)
        os.makedirs(os.path.dirname(self.roots.config), exist_ok=True)
        with open(self.roots.config, "w") as fh:
            fh.write("api:\n  enabled: true\n  max_day_usd: 100\n")
        self.lane = pytypes.SimpleNamespace(
            enabled=True, max_fanout_usd=50.0, max_day_usd=100.0,
            console_limit_usd=25.0, proxy=None, ca_file=None, write_repos=(),
            max_month_usd=None,
        )

    def test_cwd_precedence_helper(self):
        orig = os.getcwd()
        os.chdir(self.cwd_dir)
        self.addCleanup(os.chdir, orig)
        self.assertEqual(runs.cwd_for(self.repo, [self.work]), self.repo)
        self.assertEqual(runs.cwd_for(None, [self.work]), self.work)
        self.assertEqual(runs.cwd_for(None, []), self.cwd_dir)

    def test_records_carry_cwd_and_status_fields_unchanged(self):
        orig = os.getcwd()
        os.chdir(self.cwd_dir)
        self.addCleanup(os.chdir, orig)

        live_seen = []
        bin_dir = os.path.join(self.tmp, "bin")
        os.makedirs(bin_dir)
        claude = os.path.join(bin_dir, "claude")
        os.symlink(FAKE_CLAUDE, claude)
        rec_file = os.path.join(self.tmp, "fake-rec.json")
        with open(os.path.join(self.work, "a.py"), "w") as fh:
            fh.write("x = 1\n")

        def run_job(fid, dirs):
            prompt = "fake-mode: cost\nfake-record: %s\n" % rec_file
            j = jobmod.Job(fid, 5.0, tuple(dirs), (jobmod.Shard("a", "explore", prompt),),
                           None, 1, 30)

            def real_run(job, **kw):
                orig_emit = kw["emit"]

                def spy_emit(ev, **f):
                    if ev == "shard.start":
                        live_path = os.path.join(self.roots.state, "live", kw["session"], fid + ".json")
                        if os.path.exists(live_path):
                            with open(live_path) as fh:
                                live_seen.append((fid, json.load(fh)))
                    return orig_emit(ev, **f)

                kw.update(
                    emit=spy_emit,
                    wrap=lambda argv, **_w: list(argv),
                    run_shard=lambda shard, **skw: runmod.run_shard(shard, **skw),
                    key=lambda: "made-up-key-0000",
                    ensure_probe=lambda _c: {"ok": True, "restricted": False},
                    started=lambda _p: "t0",
                    check_dirs=lambda ds, home: list(ds),
                )
                return fanout.run(job, **kw)

            parts = pytypes.SimpleNamespace(
                wall_backend=lambda: "stand-in",
                parse=cli.Parts().parse,
                plan=lambda j2, lane, roots: fanout.plan(
                    j2, lane=lane, roots=roots, check_dirs=lambda ds, home: list(ds)
                ),
                find_claude=lambda: FAKE_CLAUDE,
                run=real_run,
                wrap=lambda argv, **_w: list(argv),
                key_load=lambda _r: "made-up-key-0000",
                probe_ensure=lambda **_k: {"ok": True},
                build_argv=None,
                build_env=None,
                started=lambda _p: "t0",
                alive=lambda p, _s=None: p == os.getpid(),
            )
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "",
                                              "AGENTIK_PARENT_SID": "",
                                              "ANTIGRAVITY_CONVERSATION_ID": "agy-s1"}):
                rc = cli.main(
                    ["fanout", "-", "--yes"],
                    roots=self.roots, parts=parts,
                    stdin=io.StringIO(json.dumps({
                        "schema": jobmod.SCHEMA, "id": fid, "budget_usd": 5.0,
                        "dirs": list(dirs),
                        "shards": [{"label": "a", "type": "explore", "prompt": prompt}],
                    })),
                    stdout=out, stderr=err,
                )
            self.assertEqual(rc, 0, err.getvalue())

        run_job("f-dirs", [self.work])
        run_job("f-cwd", [])

        for fid, want_cwd in (("f-dirs", self.work), ("f-cwd", self.cwd_dir)):
            with open(os.path.join(self.roots.state, "fanouts", fid, "start.json")) as fh:
                start = json.load(fh)
            with open(os.path.join(self.roots.state, "runs", fid + "-01", "run.json")) as fh:
                runj = json.load(fh)
            live = next(rec for rec_fid, rec in live_seen if rec_fid == fid)
            self.assertEqual(start["cwd"], want_cwd)
            self.assertEqual(live["cwd"], want_cwd)
            self.assertEqual(runj["cwd"], want_cwd)
            row = runs.row(self.roots, runs.read(self.roots, fid), lambda _p, _s=None: False)
            self.assertEqual(row["cwd"], want_cwd)

        # status agents rows keep exact 16 FIELDS
        mod = load_status_tool("claude_agents_al18_fields")
        live_rec = {
            "schema": "agentik.api.live/1", "fanout": "f-live", "pid": 100, "pid_started": "t0",
            "session": "agy-s1", "cwd": self.work, "budget_usd": 5.0, "spent_usd": 0.0,
            "queued": 0, "running": [{"run": "f-live-01", "type": "explore"}],
            "ok": 0, "failed": 0, "beat": "2026-12-07T00:00:00Z", "ended": None,
        }
        os.makedirs(os.path.join(self.roots.state, "live", "agy-s1"), exist_ok=True)
        with open(os.path.join(self.roots.state, "live", "agy-s1", "f-live.json"), "w") as fh:
            json.dump(live_rec, fh)
        os.makedirs(os.path.join(self.roots.state, "runs", "f-live-01"), exist_ok=True)
        with open(os.path.join(self.roots.state, "runs", "f-live-01", "run.json"), "w") as fh:
            json.dump({
                "schema": "agentik.api.run/1", "id": "f-live-01", "pid": 101, "pid_started": "t1",
                "type": "explore", "model": "claude-sonnet-5-5", "label": "a", "session": "agy-s1",
                "fanout": "f-live", "cwd": self.work, "started": "2026-12-07T00:00:00Z",
                "state": "running",
            }, fh)
        rows = mod.api_rows(roots=self.roots, alive=lambda p, s=None: p in (100, 101))
        self.assertEqual(len(rows), 1)
        self.assertEqual(tuple(rows[0]), mod.FIELDS)


class RefusalSightN45Test(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="al18-n45-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.roots = roots_in(self.tmp)
        os.makedirs(os.path.dirname(self.roots.config), exist_ok=True)
        with open(self.roots.config, "w") as fh:
            fh.write("api:\n  enabled: true\n  console_limit_usd: 25\n")

    def test_messages_shard_renders_reason_only_on_failed(self):
        for reason in ("provider_refused", "usage_limit", "auth", "http_400", "timeout"):
            r = pytypes.SimpleNamespace(state="failed", cost_usd=0.0, estimated=False,
                                        result_path=None, label="s1", reason=reason)
            self.assertIn("failed (%s)" % reason, messages.shard(r))
        bare = pytypes.SimpleNamespace(state="failed", cost_usd=0.0, estimated=False,
                                       result_path=None, label="s2", reason=None)
        self.assertTrue(messages.shard(bare).startswith("failed "))
        self.assertNotIn("failed (", messages.shard(bare))
        ok = pytypes.SimpleNamespace(state="ok", cost_usd=0.1, estimated=True,
                                     result_path="/tmp/r.json", label="s3", reason="no-cost")
        self.assertNotIn("(", messages.shard(ok))

    def test_completion_wait_and_status_id_show_reason(self):
        # 1. fanout completion
        def fake_run(job, **kw):
            kw["emit"]("reserved", fanout=job.id, budget_usd=5.0, day_sum_usd=0.0)
            return pytypes.SimpleNamespace(
                id=job.id, rc=1, spent_usd=0.0, budget_usd=5.0,
                shards=[
                    fanout.ShardResult("a", "explore", "failed", 0.0, False, None,
                                       "provider_refused", "claude-sonnet-5-5"),
                    fanout.ShardResult("b", "explore", "failed", 0.0, False, None,
                                       None, "claude-sonnet-5-5"),
                ],
            )
        parts = pytypes.SimpleNamespace(
            wall_backend=lambda: "stand-in",
            parse=cli.Parts().parse,
            plan=lambda j, lane, roots: {
                "id": j.id, "budget_usd": 5.0, "day_sum_usd": 0.0, "worst_usd": 5.0,
                "dirs": [], "shards": [
                    {"label": "a", "type": "explore", "model": "claude-sonnet-5-5",
                     "grant_usd": 2.5, "ceiling_usd": 1.85},
                    {"label": "b", "type": "explore", "model": "claude-sonnet-5-5",
                     "grant_usd": 2.5, "ceiling_usd": 1.85},
                ],
            },
            find_claude=lambda: "/x/claude",
            run=fake_run,
            wrap=None,
            key_load=lambda _r: "k",
            probe_ensure=lambda **_k: {"ok": True},
            build_argv=None,
            build_env=None,
            started=lambda _p: "t0",
            alive=lambda _p, _s=None: False,
        )
        out, err = io.StringIO(), io.StringIO()
        job_json = json.dumps({
            "schema": jobmod.SCHEMA, "id": "rf1", "budget_usd": 5.0,
            "shards": [{"label": "a", "type": "explore", "prompt": "p1"},
                       {"label": "b", "type": "explore", "prompt": "p2"}],
        })
        rc = cli.main(["fanout", "-", "--yes"], roots=self.roots, parts=parts,
                      stdin=io.StringIO(job_json), stdout=out, stderr=err)
        self.assertEqual(rc, 1)
        lines = out.getvalue().splitlines()
        self.assertIn("failed (provider_refused)", lines[0])
        self.assertNotIn("failed (", lines[1])

        # 2. fanout wait rf1
        w_out, w_err = io.StringIO(), io.StringIO()
        w_rc = cli.main(["fanout", "wait", "rf1"], roots=self.roots, parts=parts,
                        stdout=w_out, stderr=w_err)
        self.assertEqual(w_rc, 1)
        self.assertIn("failed (provider_refused)", w_out.getvalue().splitlines()[1])

        # 3. fanout status rf1
        s_out, s_err = io.StringIO(), io.StringIO()
        s_rc = cli.main(["fanout", "status", "rf1"], roots=self.roots, parts=parts,
                        stdout=s_out, stderr=s_err)
        self.assertEqual(s_rc, 0)
        self.assertIn("failed (provider_refused)", s_out.getvalue())

        # 4. fanout status <id> fallback to runs/<fid>-01/run.json when fanout.json is absent
        d2 = os.path.join(self.roots.state, "fanouts", "rf2")
        os.makedirs(d2, exist_ok=True)
        with open(os.path.join(d2, "start.json"), "w") as fh:
            json.dump({"schema": runs.START_SCHEMA, "id": "rf2", "pid": 999999,
                       "pid_started": "t0", "session": "s1", "tag": None, "budget_usd": 5.0,
                       "at": "2026-12-07T00:00:00Z"}, fh)
        r2 = os.path.join(self.roots.state, "runs", "rf2-01")
        os.makedirs(r2, exist_ok=True)
        with open(os.path.join(r2, "run.json"), "w") as fh:
            json.dump({"schema": "agentik.api.run/1", "id": "rf2-01", "fanout": "rf2",
                       "type": "explore", "label": "a", "state": "failed",
                       "reason": "usage_limit", "cost_usd": 0.0}, fh)
        s2_out, s2_err = io.StringIO(), io.StringIO()
        s2_rc = cli.main(["fanout", "status", "rf2"], roots=self.roots, parts=parts,
                         stdout=s2_out, stderr=s2_err)
        self.assertEqual(s2_rc, 0)
        self.assertIn("failed (usage_limit)", s2_out.getvalue())


class RefusalSightN46Test(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="al18-n46-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.work = os.path.join(self.tmp, "work")
        self.bin = os.path.join(self.tmp, "bin")
        for d in (self.home, self.work, self.bin):
            os.makedirs(d)
        os.symlink(FAKE_CLAUDE, os.path.join(self.bin, "claude"))
        self.roots = roots_in(self.home)
        os.makedirs(os.path.dirname(self.roots.config), exist_ok=True)
        with open(self.roots.config, "w") as fh:
            fh.write("api:\n  enabled: true\n  console_limit_usd: 25\n  max_month_usd: 200\n")

    def test_run_shard_writes_last_refusal_and_fallback_scan(self):
        self.assertIsNone(report.last_refusal(self.roots))
        rec = os.path.join(self.tmp, "rec.json")
        lane = pytypes.SimpleNamespace(enabled=True, max_fanout_usd=20.0, max_day_usd=50.0,
                                       console_limit_usd=25.0, proxy=None, ca_file=None)
        shard = pytypes.SimpleNamespace(
            label="err", type="explore",
            prompt="fake-mode: error\nfake-record: %s\n" % rec,
        )
        res = runmod.run_shard(
            shard, grant_usd=1.0, fanout="f1", number=1, session="s1",
            roots=self.roots, lane=lane, claude=FAKE_CLAUDE, dirs=[self.work],
            timeout_sec=30, wrap=lambda argv, **_k: list(argv), key=lambda: "made-up-key",
        )
        self.assertEqual((res.state, res.reason), ("failed", "exit:1"))
        ref_path = os.path.join(self.roots.state, "last-refusal.json")
        self.assertTrue(os.path.exists(ref_path))
        self.assertEqual(stat.S_IMODE(os.stat(ref_path).st_mode), 0o600)
        got = report.last_refusal(self.roots)
        self.assertEqual((got["reason"], got["run"]), ("exit:1", "f1-01"))
        self.assertTrue(got["at"].endswith("Z"))

        # fallback scan of runs/*/run.json when last-refusal.json is absent or older
        os.unlink(ref_path)
        got2 = report.last_refusal(self.roots)
        self.assertEqual((got2["reason"], got2["run"]), ("exit:1", "f1-01"))

        # newer failure in runs/*/run.json beats older last-refusal.json
        now = time.time()
        older_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 86400))
        newer_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + 60))
        with open(ref_path, "w") as fh:
            json.dump({"reason": "old", "at": older_at, "run": "old-01"}, fh)
        os.makedirs(os.path.join(self.roots.state, "runs", "f2-01"), exist_ok=True)
        with open(os.path.join(self.roots.state, "runs", "f2-01", "run.json"), "w") as fh:
            json.dump({"id": "f2-01", "state": "failed", "reason": "provider_refused",
                       "ended": newer_at}, fh)
        got3 = report.last_refusal(self.roots)
        self.assertEqual(got3, {"reason": "provider_refused", "at": newer_at,
                                "run": "f2-01"})

    def test_redraw_reads_only_summary_and_changed_runs(self):
        summary = os.path.join(self.roots.state, "last-refusal.json")
        path = os.path.join(self.roots.state, "runs", "a-01", "run.json")
        os.makedirs(os.path.dirname(path))
        old = {"reason": "old", "run": "b-01", "at": "2026-01-01T00:00:00Z"}
        with open(summary, "w") as fh:
            json.dump(old, fh)
        with open(path, "w") as fh:
            json.dump({"state": "running"}, fh)
        self.assertEqual(report.last_refusal(self.roots), old)
        with mock.patch.object(report, "_read", wraps=report._read) as read:
            self.assertEqual(report.last_refusal(self.roots), old)
            read.assert_called_once_with(summary)
        with open(path + ".new", "w") as fh:
            json.dump({"state": "failed", "ended": "2026-01-02T00:00:00Z", "reason": "new"}, fh)
        os.replace(path + ".new", path)
        self.assertEqual(report.last_refusal(self.roots)["reason"], "new")
        os.unlink(path)
        self.assertEqual(report.last_refusal(self.roots), old)

    def test_api_status_and_claude_agents_surface_refusal_and_month(self):
        ledger.reserve(self.roots, fanout="f1", budget_usd=12.5, max_day_usd=50.0,
                       session="s1", pid=1, pid_started="t1")
        ledger.settle(self.roots, fanout="f1", spent_usd=12.5)

        parts = pytypes.SimpleNamespace(
            wall_backend=lambda: "stand-in",
            key_present=lambda _r: True,
            probe_read=lambda _r: {"ok": True, "cli_version": "9.9.9"},
            day=lambda r: ledger.day(r),
            alive=lambda _p, _s=None: False,
        )
        nobin = os.path.join(self.tmp, "nobin")
        os.makedirs(nobin)

        # without refusal
        with mock.patch.dict(os.environ, {"PATH": nobin}):
            out_j, err_j = io.StringIO(), io.StringIO()
            self.assertEqual(cli.main(["api", "status", "--json"], roots=self.roots, parts=parts,
                                      stdout=out_j, stderr=err_j), 0)
            doc = json.loads(out_j.getvalue())
            self.assertEqual(doc["spent_month_usd"], 12.5)
            self.assertEqual(doc["month_ceiling_usd"], 200.0)
            self.assertIsNone(doc["last_refusal"])

            out_t, err_t = io.StringIO(), io.StringIO()
            self.assertEqual(cli.main(["api", "status"], roots=self.roots, parts=parts,
                                      stdout=out_t, stderr=err_t), 0)
            self.assertNotIn("last refusal:", out_t.getvalue())

        # with refusal recorded
        ref = {"reason": "provider_refused", "at": "2026-12-07T02:00:00Z", "run": "f2-01"}
        with open(os.path.join(self.roots.state, "last-refusal.json"), "w") as fh:
            json.dump(ref, fh)

        with mock.patch.dict(os.environ, {"PATH": nobin}):
            out_j, err_j = io.StringIO(), io.StringIO()
            self.assertEqual(cli.main(["api", "status", "--json"], roots=self.roots, parts=parts,
                                      stdout=out_j, stderr=err_j), 0)
            doc = json.loads(out_j.getvalue())
            self.assertEqual(doc["last_refusal"], ref)
            self.assertEqual(doc["spent_month_usd"], 12.5)
            self.assertEqual(doc["month_ceiling_usd"], 200.0)

            out_t, err_t = io.StringIO(), io.StringIO()
            self.assertEqual(cli.main(["api", "status"], roots=self.roots, parts=parts,
                                      stdout=out_t, stderr=err_t), 0)
            self.assertIn("last refusal: provider_refused at 2026-12-07T02:00:00Z",
                          out_t.getvalue())

        # claude-agents api_lane()
        mod = load_status_tool("claude_agents_al18_n46")
        lane_doc = mod.api_lane([], roots=self.roots)
        self.assertEqual(lane_doc["spent_month_usd"], 12.5)
        self.assertEqual(lane_doc["month_ceiling_usd"], 200.0)
        self.assertEqual(lane_doc["last_refusal"], ref)


class ScribeHeaderN77Test(unittest.TestCase):
    def test_scribe_merge_header(self):
        with open(os.path.join(REPO, "plugin", "agents", "scribe.md"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertNotIn("\u2014", text)
        self.assertNotIn("merge <row>:", text)
        self.assertIn("Merge <branch>: <what landed>", text)
        self.assertIn("blank second line before the body facts", text)


if __name__ == "__main__":
    unittest.main()
