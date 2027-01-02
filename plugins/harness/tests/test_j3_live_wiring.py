"""Row s3-auggie-agy-live-wiring (J3): Studio Next Move, Auggie driver sync/quota, Draft 155 handovers, and --auto-rotate respawn fixes."""

import ast
import hashlib
import io
import json
import os
import re
import threading
import unittest
from pathlib import Path
from unittest import mock

from agentik_harness import band, usage_agy, usage_auggie
from agentik_harness import conversations_client as cc
from agentik_harness import doctor
from agentik_harness import drivers
from agentik_harness import hooks
from agentik_harness import sync
from agentik_harness.band import patch_meter, read_meter, session_dir
from agentik_harness.hooks import handle_hook_event
from agentik_harness.statusline import handover_segment, render_statusline
from tests.test_harness import SAMPLE_USAGE, HarnessBase
from tests.test_respawn_handover import FakeLS

SGR_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
CID_A = "conv-j3-alpha-0001"
CID_B = "conv-j3-beta-0002"
SUCC_A = "conv-j3-succ-0009"
SUCC_B = "conv-j3-succ-0010"


def _studio_cid(workspace):
    real_ws = os.path.realpath(workspace)
    return "studio-" + hashlib.sha256(real_ws.encode("utf-8")).hexdigest()[:16]


def _deep_nested_json(depth):
    return ('{"n":' * depth) + '{"leaf":1}' + ("}" * depth)


class StudioNextMoveLiveWiringTest(HarnessBase):
    """R1: $AGENTIK_AGY_NEXT_DIR and ~/.local/state/agentik/agy-next/*.json in statusline, hooks, doctor."""

    def setUp(self):
        super().setUp()
        os.environ["AGENTIK_AGY_USAGE_JSON"] = json.dumps(SAMPLE_USAGE)

    def test_studio_sha16_and_cid_records_render_alongside_malformed_and_300_deep_json(self):
        next_dir = os.path.join(self.tmp, "agy-next-custom")
        os.makedirs(next_dir, exist_ok=True)
        scid = _studio_cid(self.repo)
        studio_rec = {
            "schema": "agentik.agy-next/1",
            "conversation_id": scid,
            "state": "blocked",
            "since": 1796533100,
            "kind": "decision",
            "summary": "Stage 4 seam review pending for sample-key (2/4 pending: R1, R2)",
            "prompt": "Review studio/sample-key/04-fable-seam-review.md (R1, R2 pending) with me.",
            "repo": os.path.realpath(self.repo),
        }
        self.write(os.path.join(next_dir, "%s.json" % scid), json.dumps(studio_rec, indent=2))
        # Malformed and 300-deep JSON files must never crash on Python 3.9 or 3.15;
        # a valid-header record with 300-deep extra nesting must also be rejected by _check_doc_depth.
        self.write(os.path.join(next_dir, "broken.json"), "{not-valid-json")
        deep_with_valid_header = (
            '{"schema":"agentik.agy-next/1","conversation_id":"deep-cid-1",'
            '"state":"stopped","since":1796533100,"extra":'
            + _deep_nested_json(300)
            + "}"
        )
        self.write(os.path.join(next_dir, "deep300.json"), deep_with_valid_header)

        env = dict(os.environ, AGENTIK_AGY_NEXT_DIR=next_dir)
        payload = {
            "cwd": self.repo,
            "conversation_id": CID_A,
            "model": {"id": "gemini-4-carbon-high", "display_name": "Gemini 4 Carbon (High)"},
            "context_window": {"current_usage": {"input_tokens": 42000}},
            "agent_state": "idle",
        }
        line = render_statusline(payload, color=False, env=env, now=1796533200.0)
        self.assertIn("NEXT decision", line)
        self.assertIn(scid[:8], line)
        self.assertIn("Stage 4 seam review pending", line)

        # Hook banner (SessionStart / PreInvocation) renders segment + resume command + prompt
        hook_resp = handle_hook_event(
            "SessionStart",
            {"conversationId": CID_A, "cwd": self.repo},
            env=env,
            host="agy",
        )
        md = hook_resp["injectSteps"][0]["systemMessage"]["metadata"]["user_markdown"]
        self.assertIn("NEXT decision", md)
        self.assertIn("agy -r %s" % scid, md)
        self.assertIn("then send: Review studio/sample-key/04-fable-seam-review.md", md)

        # Current conversation (<cid>.json) blocked renders NEXT here: without agy -r
        here_rec = {
            "schema": "agentik.agy-next/1",
            "conversation_id": CID_A,
            "state": "blocked",
            "since": 1796533150,
            "kind": "question",
            "summary": "Confirm target migration order?",
            "prompt": "Proceed with wave 2 order and run unit checks.",
            "repo": os.path.realpath(self.repo),
        }
        self.write(os.path.join(next_dir, "%s.json" % CID_A), json.dumps(here_rec))
        here_line = render_statusline(payload, color=False, env=env, now=1796533200.0)
        self.assertIn("NEXT here: Confirm target migration order? (+1)", here_line)
        here_hook = handle_hook_event(
            "PreInvocation",
            {"conversationId": CID_A, "cwd": self.repo},
            env=env,
            host="agy",
        )
        here_md = here_hook["injectSteps"][0]["systemMessage"]["metadata"]["user_markdown"]
        self.assertIn("NEXT here: Confirm target migration order? (+1)", here_md)
        self.assertIn("send: Proceed with wave 2 order and run unit checks.", here_md)

        # Doctor reports agy-next health (warn when malformed/deep files exist, ok when clean)
        doc_warn = doctor.run_doctor(cwd=self.repo, env=env)
        by_name = {c["name"]: c for c in doc_warn["checks"]}
        self.assertIn("agy-next", by_name)
        self.assertEqual(by_name["agy-next"]["status"], "warn")
        self.assertIn("2 invalid record(s)", by_name["agy-next"]["detail"])
        os.remove(os.path.join(next_dir, "broken.json"))
        os.remove(os.path.join(next_dir, "deep300.json"))
        doc_ok = doctor.run_doctor(cwd=self.repo, env=env)
        by_name_ok = {c["name"]: c for c in doc_ok["checks"]}
        self.assertEqual(by_name_ok["agy-next"]["status"], "ok")
        self.assertIn("2", by_name_ok["agy-next"]["detail"])

    def test_default_home_state_dir_reads_when_env_override_unset(self):
        default_dir = os.path.join(self.home, ".local", "state", "agentik", "agy-next")
        os.makedirs(default_dir, exist_ok=True)
        scid = _studio_cid(self.repo)
        self.write(
            os.path.join(default_dir, "%s.json" % scid),
            json.dumps({
                "schema": "agentik.agy-next/1",
                "conversation_id": scid,
                "state": "blocked",
                "since": 100,
                "kind": "approval",
                "summary": "Approve release tag?",
                "prompt": "Tag v0.3.2 now.",
                "repo": os.path.realpath(self.repo),
            }),
        )
        env = dict(os.environ)
        env.pop("AGENTIK_AGY_NEXT_DIR", None)
        line = render_statusline(
            {"cwd": self.repo, "conversation_id": CID_B},
            color=False,
            env=env,
            now=1796533200.0,
        )
        self.assertIn("NEXT approval", line)
        self.assertIn("Approve release tag?", line)

        # Transitioning studio-<sha16>.json to state="stopped" clears the Next Move banner
        self.write(
            os.path.join(default_dir, "%s.json" % scid),
            json.dumps({
                "schema": "agentik.agy-next/1",
                "conversation_id": scid,
                "state": "stopped",
                "since": 200,
            }),
        )
        settled_line = render_statusline(
            {"cwd": self.repo, "conversation_id": CID_B},
            color=False,
            env=env,
            now=1796533200.0,
        )
        self.assertNotIn("NEXT ", settled_line)


class AuggieDriverAndQuotaWiringTest(HarnessBase):
    """R2-R3: out-of-tree locked Auggie settings merge, --driver/--host, 0 repo .augment, honest quota."""

    def test_sync_auggie_uses_out_of_tree_lock_preserves_unknown_keys_and_writes_zero_repo_files(self):
        aset = os.path.join(self.home, ".augment", "settings.json")
        self.write(
            aset,
            json.dumps({
                "customTopKey": {"nested": [1, 2, 3]},
                "statusLine": {"type": "command", "command": "/opt/custom/bar"},
                "hooks": {
                    "CustomEvent": [{"hooks": [{"type": "command", "command": "/opt/custom/ev"}]}],
                    "PreToolUse": [{"matcher": "bash", "hooks": [{"type": "command", "command": "/opt/custom/g"}]}],
                },
            }),
        )
        rc, out, err = self.run_cli("sync", "--driver", "auggie", "--json", self.repo)
        self.assertEqual(rc, 0, err)
        self.assertEqual(err, "")
        with open(aset, encoding="utf-8") as fh:
            merged = json.load(fh)
        self.assertEqual(merged["customTopKey"], {"nested": [1, 2, 3]})
        self.assertEqual(merged["statusLine"], {"type": "command", "command": "/opt/custom/bar"})
        self.assertEqual(
            merged["hooks"]["CustomEvent"],
            [{"hooks": [{"type": "command", "command": "/opt/custom/ev"}]}],
        )
        for ev in drivers.AUGGIE_EVENTS:
            self.assertIn(ev, merged["hooks"])

        # Zero .augment/ files in target repo and zero lock files inside ~/.augment/
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".augment")))
        self.assertEqual(os.listdir(os.path.join(self.home, ".augment")), ["settings.json"])
        # Out-of-tree lock created under state_dir/locks
        locks_dir = os.path.join(self.state, "agentik-harness", "locks")
        self.assertTrue(os.path.isdir(locks_dir))
        self.assertTrue(any(fn.endswith(".lock") for fn in os.listdir(locks_dir)))

        # Concurrent sync calls before ~/.augment exists serialize cleanly under out-of-tree lock
        fresh_home = os.path.join(self.tmp, "concurrent-home")
        os.makedirs(fresh_home, exist_ok=True)
        c_env = dict(os.environ, HOME=fresh_home)
        c_env.pop("AGENTIK_AUGGIE_SETTINGS", None)
        errs = []

        def worker():
            try:
                sync.sync_targets(driver="auggie", repos=[self.repo], env=c_env)
            except Exception as exc:  # pragma: no cover
                errs.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(6)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        self.assertEqual(errs, [])
        with open(os.path.join(fresh_home, ".augment", "settings.json"), encoding="utf-8") as fh:
            cdoc = json.load(fh)
        for ev in drivers.AUGGIE_EVENTS:
            self.assertEqual(len(cdoc["hooks"][ev]), 1)

    def test_sync_takes_the_old_prompt_entry_out_once(self):
        aset = os.path.join(self.home, ".augment", "settings.json")
        mine = {"type": "command", "timeout": 8000,
                "command": "/old/bin/agentik-harness hook --host auggie UserPromptSubmit"}
        other = {"type": "command", "command": "/opt/custom/ev"}
        for name, group, kept in (("alone", [mine], None), ("beside another", [other, mine], [other])):
            with self.subTest(case=name):
                self.write(aset, json.dumps({"hooks": {"UserPromptSubmit": [{"hooks": group}]}}))
                self.assertEqual(self.run_cli("sync", "--driver", "auggie", self.repo)[0], 0)
                with open(aset, encoding="utf-8") as fh:
                    first = fh.read()
                hooks = json.loads(first)["hooks"]
                self.assertEqual(hooks.get("UserPromptSubmit"), kept and [{"hooks": kept}])
                self.assertEqual(len(hooks["PromptSubmit"]), 1)
                self.assertEqual(self.run_cli("sync", "--driver", "auggie", self.repo)[0], 0)
                with open(aset, encoding="utf-8") as fh:
                    self.assertEqual(fh.read(), first)

    def test_sync_auggie_malformed_or_deep_json_exits_2(self):
        aset = os.path.join(self.home, ".augment", "settings.json")
        for bad_name, bad_content in (
            ("syntax", "{broken json"),
            ("array_root", "[1, 2, 3]"),
            ("bad_hooks", '{"hooks": "not-an-object"}'),
            ("nan_const", '{"x": NaN}'),
            ("deep_1000", _deep_nested_json(1000)),
        ):
            with self.subTest(case=bad_name):
                self.write(aset, bad_content)
                rc, _, err = self.run_cli("sync", "--driver", "auggie", self.repo)
                self.assertEqual(rc, 2, bad_name)
                self.assertTrue(err.strip())
                # JSON mode writes 0 stderr bytes and exits 2
                rc_j, out_j, err_j = self.run_cli("sync", "--driver", "auggie", "--json", self.repo)
                self.assertEqual(rc_j, 2, bad_name)
                self.assertEqual(err_j, "")
                self.assertFalse(json.loads(out_j)["ok"])

    def test_band_has_zero_js_bundle_or_https_scraping(self):
        for module in (band, usage_agy, usage_auggie):
            with self.subTest(module=module.__name__):
                band_src = Path(module.__file__).read_text(encoding="utf-8")
                tree = ast.parse(band_src)
                imported = set()
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            imported.add(alias.name)
                    elif isinstance(node, ast.ImportFrom) and node.module:
                        imported.add(node.module)
                for forbidden in ("urllib", "urllib.request", "urllib.parse", "urllib.error", "http.client"):
                    self.assertNotIn(forbidden, imported)
                self.assertFalse(hasattr(module, "_discover_auggie_bundle_endpoints"))
                self.assertFalse(hasattr(module, "_probe_auggie_https"))

    def test_honest_auggie_unread_quota_exits_3_for_driver_and_1_for_worker_or_service(self):
        nojson_auggie = os.path.join(self.tmp, "bin", "auggie")
        self.write(
            nojson_auggie,
            "#!/usr/bin/python3\nimport sys\n"
            "if sys.argv[1:] == ['--help']:\n"
            "    print('Commands:\\n  account  Manage account')\n"
            "    sys.exit(0)\n"
            "sys.exit(1)\n",
        )
        os.chmod(nojson_auggie, 0o755)
        base_env = dict(os.environ, AGENTIK_AUGGIE_BIN=nojson_auggie)
        base_env.pop("AGENTIK_AGY_USAGE_JSON", None)

        # 1. Interactive driver caller -> available: false, exit 3, 0 stderr bytes in --json
        drv_env = dict(base_env, AGENTIK_DRIVER="auggie", AGENTIK_ROLE="driver")
        with mock.patch.dict(os.environ, drv_env, clear=True):
            rc_dj, out_dj, err_dj = self.run_cli("quota", "--driver", "auggie", "--refresh", "--json")
            self.assertEqual(rc_dj, 3)
            self.assertEqual(err_dj, "")
            doc_d = json.loads(out_dj)
            self.assertIs(doc_d["available"], False)
            self.assertIs(doc_d["auggie_usage"]["available"], False)

            rc_dt, out_dt, _ = self.run_cli("quota", "--driver", "auggie", "--no-color")
            self.assertEqual(rc_dt, 3)
            self.assertIn("auggie", out_dt)

        # 2. Unattended worker and service callers -> available: false, exit 1, 4-space non-spoofing remediation
        for role in ("worker", "service"):
            w_env = dict(base_env, AGENTIK_DRIVER="auggie", AGENTIK_ROLE=role)
            with mock.patch.dict(os.environ, w_env, clear=True):
                rc_wj, out_wj, err_wj = self.run_cli("quota", "--driver", "auggie", "--refresh", "--json")
                self.assertEqual(rc_wj, 1, role)
                self.assertEqual(err_wj, "", role)
                doc_w = json.loads(out_wj)
                self.assertIs(doc_w["available"], False)
                self.assertIs(doc_w["auggie_usage"]["available"], False)
                self.assertNotIn("AGENTIK_ROLE", out_wj)

                rc_wc, out_wc, _ = self.run_cli("quota", "--driver", "auggie", "--color")
                rc_wn, out_wn, _ = self.run_cli("quota", "--driver", "auggie", "--no-color")
                self.assertEqual((rc_wc, rc_wn), (1, 1))
                # Color and no-color visible layouts are byte-identical
                self.assertEqual(SGR_RE.sub("", out_wc), out_wn)
                # 4-space indented non-spoofing remediation commands
                rem_lines = [ln for ln in out_wn.splitlines() if ln.startswith("    ") and ln.strip()]
                self.assertTrue(rem_lines, out_wn)
                self.assertNotIn("AGENTIK_ROLE", out_wn)

    def test_driver_and_deprecated_host_alias_across_sync_statusline_hook_and_exec(self):
        # 1. sync --driver and --host
        rc_s1, out_s1, _ = self.run_cli("sync", "--driver", "agy", "--dry-run", "--json", self.repo)
        rc_s2, out_s2, _ = self.run_cli("sync", "--host", "agy", "--dry-run", "--json", self.repo)
        self.assertEqual((rc_s1, rc_s2), (0, 0))
        self.assertEqual(json.loads(out_s1)["host"], "agy")
        self.assertEqual(json.loads(out_s2)["host"], "agy")

        # 2. statusline --driver and --host
        payload = json.dumps({"cwd": self.repo, "session_id": "aug:raw/id"})
        with mock.patch("sys.stdin", io.StringIO(payload)):
            rc_sl1, out_sl1, _ = self.run_cli("statusline", "--driver", "auggie", "--no-color")
        with mock.patch("sys.stdin", io.StringIO(payload)):
            rc_sl2, out_sl2, _ = self.run_cli("statusline", "--host", "auggie", "--no-color")
        self.assertEqual((rc_sl1, rc_sl2), (0, 0))
        self.assertEqual(out_sl1, out_sl2)
        self.assertIn("auggie", out_sl1.lower())

        # 3. hook --driver and --host + drivers.contract_for_hook non-colliding SHA-256 session ids
        with mock.patch.dict(
            os.environ,
            {"CLAUDE_CODE_SESSION_ID": "outer-claude", "AGENTIK_DRIVER": "claude", "AGENTIK_ROLE": "driver"},
        ):
            for raw_sid in ("a:b", "a;b"):
                with mock.patch("sys.stdin", io.StringIO(json.dumps({"cwd": self.repo, "session_id": raw_sid}))):
                    rc_h, out_h, _ = self.run_cli("hook", "--driver", "auggie", "SessionStart")
                self.assertEqual(rc_h, 0)
                self.assertTrue(json.loads(out_h)["continue"])
            sline_dir = os.path.join(self.state, "agentik-harness", "statusline")
            files = set(os.listdir(sline_dir))
            # a:b and a;b produce two distinct hashed cache files via contract_for_hook
            self.assertIn(
                "auggie-6783a31eabf68ccc0660f935c0826282bdd2241f3a80a9f2d10d59aea9ebb5d8.json",
                files,
            )
            self.assertIn(
                "auggie-5719af18823567701f70e9f302f75d96e574215493286286a57b0a4959672283.json",
                files,
            )

        # 4. exec --driver and --host
        rc_e1, out_e1, _ = self.run_cli(
            "exec", "--driver", "auggie", "--cwd", self.repo, "--dry-run", "--json", "--", "ping"
        )
        rc_e2, out_e2, _ = self.run_cli(
            "exec", "--host", "auggie", "--cwd", self.repo, "--dry-run", "--json", "--", "ping"
        )
        self.assertEqual((rc_e1, rc_e2), (0, 0))
        self.assertEqual(json.loads(out_e1)["host"], "auggie")
        self.assertEqual(json.loads(out_e2)["host"], "auggie")


class Draft155HandoverMatrixTest(HarnessBase):
    """R4: Draft 155 PID bounds, invocationNum 0 vs >0, dead PID bypass without deletion, >15m notice, handover clear."""

    def setUp(self):
        super().setUp()
        os.environ["AGENTIK_AGY_USAGE_JSON"] = json.dumps(SAMPLE_USAGE)

    def _transcript(self, step=10, stamp="2026-12-16T08:30:00Z", kind="system"):
        path = os.path.join(self.tmp, "t-%d-%s.jsonl" % (step, kind))
        rec = (
            {"step_index": step, "type": "SYSTEM_MESSAGE", "source": "SYSTEM",
             "created_at": stamp, "content": "[scheduled] check status"}
            if kind == "system"
            else {"step_index": step, "type": "USER_INPUT", "source": "USER",
                  "created_at": stamp, "content": "status?"}
        )
        self.write(path, json.dumps(rec) + "\n")
        return path

    def _dead_pid(self):
        pid = 99991
        while True:
            try:
                os.kill(pid, 0)
                pid += 1
            except ProcessLookupError:
                return pid
            except PermissionError:
                pid += 1

    def test_pid_bounds_live_unattached_dead_bypass_invocation_matrix_and_zero_hook_deletion(self):
        patch_meter(CID_A, {
            "handover_state": "completed",
            "successor_cid": SUCC_A,
            "handed_over_at": 1797400000.0,
            "created_at": "2026-12-16T08:00:00Z",
            "workspace": self.repo,
        })

        # 1. Invalid/out-of-range PIDs fail `type(pid) is int and 1 < pid < 2**31`, never raise, never call os.kill
        bad_pids = [True, False, 1, 0, -5, 2 ** 31, 2 ** 100, "1234", 12.5, float("inf"), None]
        for idx, bad_pid in enumerate(bad_pids):
            with self.subTest(bad_pid=repr(bad_pid)):
                with mock.patch("agentik_harness.band.os.getppid", return_value=1):
                    self.assertIsNone(band.extract_agy_pid({"agyPid": bad_pid}))
                patch_meter(SUCC_A, {"agy_pid": bad_pid})
                self.assertIsNone(hooks._recorded_pid(read_meter(SUCC_A)))
                tpath = self._transcript(step=100 + idx)
                with mock.patch.object(hooks.os, "kill") as m_kill:
                    resp0 = handle_hook_event(
                        "PreInvocation",
                        {"conversationId": CID_A, "cwd": self.repo, "transcriptPath": tpath, "invocationNum": 0},
                        host="agy",
                    )
                self.assertEqual(m_kill.call_args_list, [])
                self.assertEqual(resp0.get("terminationBehavior"), "terminate")

        # 2. Live unattached PID (0 user turns): invocationNum == 0 wakeup terminates; invocationNum >= 1 NEVER terminates
        patch_meter(SUCC_A, {"agy_pid": os.getpid(), "user_turns": 0})
        tpath_cont = self._transcript(step=200)
        resp_cont = handle_hook_event(
            "PreInvocation",
            {"conversationId": CID_A, "cwd": self.repo, "transcriptPath": tpath_cont, "invocationNum": 1},
            host="agy",
        )
        self.assertNotIn("terminationBehavior", resp_cont)
        resp_wake = handle_hook_event(
            "PreInvocation",
            {"conversationId": CID_A, "cwd": self.repo, "transcriptPath": tpath_cont, "invocationNum": 0},
            host="agy",
        )
        self.assertEqual(resp_wake.get("terminationBehavior"), "terminate")

        # 3. OverflowError and OSError from os.kill are caught safely without uncaught exit 1
        for err_cls in (OverflowError, OSError):
            tpath_err = self._transcript(step=210 + (0 if err_cls is OverflowError else 1))
            with mock.patch.object(hooks.os, "kill", side_effect=err_cls("boom")):
                resp_e = handle_hook_event(
                    "PreInvocation",
                    {"conversationId": CID_A, "cwd": self.repo, "transcriptPath": tpath_err, "invocationNum": 0},
                    host="agy",
                )
            self.assertEqual(resp_e.get("terminationBehavior"), "terminate")

        # 4. Dead PID bypasses termination WITHOUT deleting the pointer in hooks!
        dead = self._dead_pid()
        patch_meter(SUCC_A, {"agy_pid": dead})
        tpath_dead = self._transcript(step=300)
        resp_dead = handle_hook_event(
            "PreInvocation",
            {"conversationId": CID_A, "cwd": self.repo, "transcriptPath": tpath_dead, "invocationNum": 0},
            host="agy",
        )
        self.assertNotIn("terminationBehavior", resp_dead)
        still_there = read_meter(CID_A)
        self.assertEqual(still_there["handover_state"], "completed")
        self.assertEqual(still_there["successor_cid"], SUCC_A)

    def test_utc_created_at_over_15m_unattached_notice_and_handover_clear_cli(self):
        # Respawn records UTC created_at on predecessor pointer
        os.environ["ANTIGRAVITY_CONVERSATION_ID"] = CID_A
        os.environ["ANTIGRAVITY_LS_ADDRESS"] = "127.0.0.1:9"
        os.environ["ANTIGRAVITY_CSRF_TOKEN"] = "tok"
        hpath = cc.ephemeral_handover_path(CID_A)
        self.write(
            hpath,
            "## Goal\nShip J3.\n\n## Completed\nTests.\n\n## Working tree and branches\nmain\n\n## Next act\nWire.\n",
        )
        with mock.patch.object(cc, "call_conversation_service", FakeLS(new_cid=SUCC_A)):
            rc_r, _, err_r = self.run_cli("respawn", "--ephemeral")
        self.assertEqual(rc_r, 0, err_r)
        pred_m = read_meter(CID_A)
        self.assertRegex(pred_m.get("created_at", ""), r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

        # At 10 minutes (<= 15m): no unattached >15m notice
        base_ep = band.parse_iso_epoch(pred_m["created_at"])
        seg_10m, _ = handover_segment(pred_m, env={}, now=base_ep + 600)
        self.assertNotIn("unattached", seg_10m)

        # At 16 minutes (> 15m) with 0 attached turns: statusline, hook, and status surface notice
        seg_16m, _ = handover_segment(pred_m, env={}, now=base_ep + 960)
        self.assertIn("unattached", seg_16m)
        sline_16m = render_statusline(
            {"cwd": self.repo, "conversation_id": CID_A},
            color=False,
            now=base_ep + 960,
        )
        self.assertIn("unattached", sline_16m)

        with mock.patch("agentik_harness.hooks.time.time", return_value=base_ep + 960):
            hook_16m = handle_hook_event(
                "PreInvocation",
                {"conversationId": CID_A, "cwd": self.repo, "transcriptPath": self._transcript(step=400, kind="user")},
                host="agy",
            )
        hook_blob = json.dumps(hook_16m)
        self.assertIn("unattached", hook_blob)
        self.assertIn("handover clear %s" % CID_A, hook_blob)

        # Seed a second conversation CID_B so we prove `handover clear <CID_A>` clears ONLY CID_A
        patch_meter(CID_B, {
            "handover_state": "completed",
            "successor_cid": SUCC_B,
            "created_at": "2026-12-16T08:00:00Z",
            "workspace": self.repo,
        })
        self.write(os.path.join(session_dir(CID_A), "handover.latch"), "1.0\n")

        rc_c, out_c, err_c = self.run_cli("handover", "clear", CID_A, "--json")
        self.assertEqual(rc_c, 0, err_c)
        self.assertEqual(err_c, "")
        clear_doc = json.loads(out_c)
        self.assertTrue(clear_doc["ok"])
        self.assertEqual(clear_doc["conversation_id"], CID_A)
        self.assertTrue(clear_doc["cleared"])

        after_a = read_meter(CID_A)
        self.assertEqual(after_a["handover_state"], "none")
        self.assertNotIn("successor_cid", after_a)
        self.assertFalse(os.path.exists(os.path.join(session_dir(CID_A), "handover.latch")))

        # CID_B is completely untouched
        after_b = read_meter(CID_B)
        self.assertEqual(after_b["handover_state"], "completed")
        self.assertEqual(after_b["successor_cid"], SUCC_B)

        # Unsafe conversation id exits 2
        rc_bad, _, _ = self.run_cli("handover", "clear", "../escape")
        self.assertEqual(rc_bad, 2)

    def test_post_invocation_and_stop_guard_missing_or_invalid_cid_and_non_dict_stdin(self):
        sessions_root = os.path.join(self.state, "agentik-harness", "sessions")
        before = set(os.listdir(sessions_root)) if os.path.isdir(sessions_root) else set()
        for bad_payload in ({}, {"conversationId": ""}, {"conversationId": "local"}, {"conversationId": "../escape"}):
            self.assertEqual(handle_hook_event("PostInvocation", bad_payload, host="agy"), {})
            self.assertEqual(handle_hook_event("Stop", bad_payload, host="agy"), {"decision": "stop"})
        after = set(os.listdir(sessions_root)) if os.path.isdir(sessions_root) else set()
        self.assertEqual(before, after)

        with mock.patch("sys.stdin", io.StringIO("[1, 2, 3]")):
            rc_h, out_h, err_h = self.run_cli("hook", "--driver", "agy", "SessionStart")
        self.assertEqual(rc_h, 0, err_h)
        self.assertIn("injectSteps", json.loads(out_h))


if __name__ == "__main__":
    unittest.main()
