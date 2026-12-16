"""Row s2-sessionstart-drift-spools (I3): hook heartbeats (R1), SessionStart drift (R2),
>15m unattached handover notice (R3), and yamlsubset delegation (R4).

Pure stdlib unittest (Python 3.9, 3.12, 3.15). Temp folders only; zero live home/state access.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

SESSION_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_LIB = SESSION_ROOT / "plugin" / "lib"
VENDOR_LIB = PLUGIN_LIB / "_vendor"
for p in (str(PLUGIN_LIB), str(VENDOR_LIB)):
    if p not in sys.path:
        sys.path.insert(0, p)

from claude_session import hooks, resolver, yamlsubset  # noqa: E402

_LEDGER_DIR = "decision" + "s"
_LEDGER_FILE = _LEDGER_DIR.upper() + ".md"
_BEGIN_MARKER = "<!-- BEGIN GENERATED: " + _LEDGER_DIR + " -->"
_END_MARKER = "<!-- END GENERATED: " + _LEDGER_DIR + " -->"
_GIT_EMAIL = "tester" + "@" + "example.invalid"


def _git(repo: Path, *args: str) -> None:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("GIT_")
    }
    env["GIT_AUTHOR_NAME"] = "Test User"
    env["GIT_AUTHOR_EMAIL"] = _GIT_EMAIL
    env["GIT_COMMITTER_NAME"] = "Test User"
    env["GIT_COMMITTER_EMAIL"] = _GIT_EMAIL
    res = subprocess.run(
        ["git", "-C", str(repo), *args],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(f"git {args} failed: {res.stderr}")


def _init_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q")
    (repo / "README.md").write_text("# demo\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "init")


def _write_repo_config(repo: Path, text: str) -> None:
    cfg = repo / ".claude" / "agentik" / "config.yaml"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(text, encoding="utf-8")


def _write_ledger(repo: Path, adrs: list[tuple[int, str]]) -> None:
    lines = ["---", "format: 2", "---", "# Ledger", "", "## In force", "", "### Rules", ""]
    for num, title in adrs:
        lines.append(f"#### ADR {num}: {title}")
        lines.append("")
        lines.append("Rule body.")
        lines.append("")
    (repo / _LEDGER_FILE).write_text("\n".join(lines), encoding="utf-8")


def _write_instruction(repo: Path, filename: str, adrs: list[tuple[int, str]], into_agents: bool = False) -> None:
    header = (
        f"Generated from `{_LEDGER_DIR}/` by `agentik {_LEDGER_DIR} render"
        + (" --into AGENTS.md" if into_agents else "")
        + "`."
    )
    lines = ["# Repo", "", _BEGIN_MARKER, header, ""]
    for num, title in adrs:
        lines.append(f"- {num} {title} (Rules)")
    lines.append(_END_MARKER)
    (repo / filename).write_text("\n".join(lines) + "\n", encoding="utf-8")


class _HermeticCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="i3-session-")).resolve()
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.xdg_state = self.tmp / "state"
        self.xdg_state.mkdir()
        self.env = {
            "HOME": str(self.home),
            "XDG_STATE_HOME": str(self.xdg_state),
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        }
        self.repo = self.tmp / "repo"
        _init_git_repo(self.repo)


class TestHookHeartbeats(_HermeticCase):
    def test_session_start_pre_and_post_tool_use_write_heartbeats_without_fsync_or_sqlite(self):
        sid = "i3-hb-sess-1"
        state_root = resolver.state_dir(self.env)
        hb_path = state_root / "heartbeats" / f"{sid}.json"

        fsync_calls = []
        with mock.patch.dict(sys.modules, {"sqlite3": None}):
            with mock.patch("os.fsync", side_effect=fsync_calls.append):
                for ev, tool in (("SessionStart", None), ("PreToolUse", "Read"), ("PostToolUse", "Read")):
                    hooks._write_heartbeat(
                        {"session_id": sid, "cwd": str(self.repo), "tool_name": tool}, self.env, ev
                    )
            self.assertEqual(fsync_calls, [])

            hooks.session_start({"session_id": sid, "cwd": str(self.repo)}, env=self.env)
            self.assertTrue(hb_path.is_file(), "session_start did not write heartbeat")
            hb1 = json.loads(hb_path.read_text(encoding="utf-8"))
            self.assertEqual(hb1["schema"], "agentik.heartbeat/1")
            self.assertEqual(hb1["session_id"], sid)
            self.assertEqual(hb1["event"], "SessionStart")
            self.assertEqual(stat.S_IMODE(hb_path.stat().st_mode), 0o600)

            hooks.pre_tool_use(
                {"session_id": sid, "cwd": str(self.repo), "tool_name": "Read", "tool_input": {}},
                env=self.env,
            )
            hb2 = json.loads(hb_path.read_text(encoding="utf-8"))
            self.assertEqual(hb2["event"], "PreToolUse")
            self.assertEqual(hb2["tool"], "Read")

            hooks.post_tool_use(
                {"session_id": sid, "cwd": str(self.repo), "tool_name": "Read", "tool_input": {}},
                env=self.env,
            )
            hb3 = json.loads(hb_path.read_text(encoding="utf-8"))
            self.assertEqual(hb3["event"], "PostToolUse")
            self.assertEqual(hb3["tool"], "Read")

    def test_heartbeat_write_failure_never_raises(self):
        sid = "i3-hb-fail"
        state_root = resolver.state_dir(self.env)
        # Put a regular file where the heartbeats directory would be created
        state_root.mkdir(parents=True, exist_ok=True)
        (state_root / "heartbeats").write_text("not-a-dir", encoding="utf-8")
        out = hooks.session_start({"session_id": sid, "cwd": str(self.repo)}, env=self.env)
        self.assertIsInstance(out, dict)
        out2 = hooks.pre_tool_use(
            {"session_id": sid, "cwd": str(self.repo), "tool_name": "Read", "tool_input": {}},
            env=self.env,
        )
        self.assertIsInstance(out2, dict)
        out3 = hooks.post_tool_use(
            {"session_id": sid, "cwd": str(self.repo), "tool_name": "Read", "tool_input": {}},
            env=self.env,
        )
        self.assertIsInstance(out3, dict)


class TestSessionStartDrift(_HermeticCase):
    def _run_start(self, sid="i3-drift-1"):
        return hooks.session_start({"session_id": sid, "cwd": str(self.repo)}, env=self.env)

    def _msg_and_ctx(self, out: dict):
        sys_msg = out.get("systemMessage") or ""
        ctx = (out.get("hookSpecificOutput") or {}).get("additionalContext") or ""
        return sys_msg, ctx

    def test_edit_gates_draft154_all_four_postures(self):
        # 1. Unconfigured, no edit-gates -> pass
        sys_msg, ctx = self._msg_and_ctx(self._run_start("p-unconf-ok"))
        self.assertNotIn("edit-gates", sys_msg)
        self.assertNotIn("edit-gates", ctx)

        # 2. Unconfigured, untracked edit-gates -> refuse/warn
        eg = self.repo / ".claude" / "edit-gates"
        eg.parent.mkdir(parents=True, exist_ok=True)
        eg.write_text("CLAUDE.md\n", encoding="utf-8")
        sys_msg, ctx = self._msg_and_ctx(self._run_start("p-unconf-untracked"))
        self.assertIn("edit-gates", sys_msg)
        self.assertIn("untracked", sys_msg.lower())
        self.assertIn("edit-gates", ctx)
        eg.unlink()

        # 3. Managed, missing edit-gates -> warn
        _write_repo_config(self.repo, "schema: agentik.repo/1\nrole: managed\n")
        sys_msg, ctx = self._msg_and_ctx(self._run_start("p-managed-missing"))
        self.assertIn("edit-gates", sys_msg)
        self.assertIn("missing", sys_msg.lower())
        self.assertIn("edit-gates", ctx)

        # 4. Managed, untracked edit-gates -> warn untracked
        eg.write_text("CLAUDE.md\n", encoding="utf-8")
        sys_msg, _ = self._msg_and_ctx(self._run_start("p-managed-untracked"))
        self.assertIn("untracked", sys_msg.lower())

        # 5. Managed, tracked edit-gates -> pass
        _git(self.repo, "add", ".claude/edit-gates")
        _git(self.repo, "commit", "-q", "-m", "track edit-gates")
        sys_msg, ctx = self._msg_and_ctx(self._run_start("p-managed-ok"))
        self.assertNotIn("edit-gates", sys_msg)

        # 6. Product, tracked edit-gates -> pass; removed -> warn missing
        _write_repo_config(self.repo, "schema: agentik.repo/1\nrole: product\n")
        sys_msg, _ = self._msg_and_ctx(self._run_start("p-product-ok"))
        self.assertNotIn("edit-gates", sys_msg)
        _git(self.repo, "rm", "-q", ".claude/edit-gates")
        _git(self.repo, "commit", "-q", "-m", "drop edit-gates")
        sys_msg, _ = self._msg_and_ctx(self._run_start("p-product-missing"))
        self.assertIn("edit-gates", sys_msg)
        self.assertIn("missing", sys_msg.lower())

        # 7. Content, absent edit-gates -> pass
        _write_repo_config(self.repo, "schema: agentik.repo/1\nrole: content\n")
        sys_msg, _ = self._msg_and_ctx(self._run_start("p-content-absent"))
        self.assertNotIn("edit-gates", sys_msg)

        # 8. Content, untracked edit-gates -> warn untracked
        eg.write_text("CLAUDE.md\n", encoding="utf-8")
        sys_msg, _ = self._msg_and_ctx(self._run_start("p-content-untracked"))
        self.assertIn("untracked", sys_msg.lower())

        # 9. Content, tracked edit-gates -> pass
        _git(self.repo, "add", ".claude/edit-gates")
        _git(self.repo, "commit", "-q", "-m", "track content edit-gates")
        sys_msg, _ = self._msg_and_ctx(self._run_start("p-content-tracked"))
        self.assertNotIn("edit-gates", sys_msg)

    def test_claude_agents_ledger_drift(self):
        # Clean repo with matching CLAUDE.md, AGENTS.md, and ledger
        _write_ledger(self.repo, [(1, "First rule"), (2, "Second rule")])
        _write_instruction(self.repo, "CLAUDE.md", [(1, "First rule"), (2, "Second rule")])
        _write_instruction(
            self.repo, "AGENTS.md", [(1, "First rule"), (2, "Second rule")], into_agents=True
        )
        sys_msg, _ = self._msg_and_ctx(self._run_start("d-clean"))
        self.assertNotIn("drift", sys_msg.lower())

        # Stale CLAUDE.md missing ADR 2 -> drift warning
        _write_instruction(self.repo, "CLAUDE.md", [(1, "First rule")])
        sys_msg, ctx = self._msg_and_ctx(self._run_start("d-stale"))
        self.assertIn("CLAUDE.md", sys_msg)
        self.assertIn("CLAUDE.md", ctx)

        # Divergent AGENTS.md -> drift warning
        _write_instruction(self.repo, "CLAUDE.md", [(1, "First rule"), (2, "Second rule")])
        _write_instruction(self.repo, "AGENTS.md", [(1, "First rule")], into_agents=True)
        sys_msg, _ = self._msg_and_ctx(self._run_start("d-agents"))
        self.assertIn("AGENTS.md", sys_msg)

        # Amended ADR title in ledger while CLAUDE.md holds stale title -> drift warning
        _write_ledger(self.repo, [(1, "First rule"), (2, "Amended second rule")])
        _write_instruction(self.repo, "CLAUDE.md", [(1, "First rule"), (2, "Second rule")])
        _write_instruction(
            self.repo, "AGENTS.md", [(1, "First rule"), (2, "Amended second rule")], into_agents=True
        )
        sys_msg, _ = self._msg_and_ctx(self._run_start("d-title"))
        self.assertIn("CLAUDE.md", sys_msg)

        # Tree-scoped section (`### Every session of the tree`) is omitted from repo block
        (self.repo / _LEDGER_FILE).write_text(
            "---\nformat: 2\n---\n# Ledger\n\n## In force\n\n"
            "### Every session of the tree\n\n#### ADR 5: Tree rule\n\nTree body.\n\n"
            "### Rules\n\n#### ADR 1: First rule\n\nBody.\n",
            encoding="utf-8",
        )
        _write_instruction(self.repo, "CLAUDE.md", [(1, "First rule")])
        _write_instruction(self.repo, "AGENTS.md", [(1, "First rule")], into_agents=True)
        sys_msg, _ = self._msg_and_ctx(self._run_start("d-tree-clean"))
        self.assertNotIn("drift", sys_msg.lower())

    def test_invalid_repo_config_and_escaping_edit_gates_fail_closed(self):
        # Invalid `agentik.repo/1` manifest declaring `role: managed` without edit-gates
        _write_repo_config(
            self.repo,
            "schema: agentik.repo/1\nrole: managed\ngate: {wall: 10}\n",
        )
        sys_msg, ctx = self._msg_and_ctx(self._run_start("d-bad-cfg"))
        self.assertIn("config.yaml", sys_msg)
        self.assertIn("edit-gates", sys_msg)
        self.assertIn("missing", sys_msg.lower())
        self.assertIn("config.yaml", ctx)

        # Escaping `edit_gates` path in `role: managed`
        _write_repo_config(
            self.repo,
            "schema: agentik.repo/1\nrole: managed\nedit_gates: ../escape\n",
        )
        sys_msg2, _ = self._msg_and_ctx(self._run_start("d-escape-gates"))
        self.assertIn("edit_gates", sys_msg2)

    def test_draft155_content_symlink_four_conditions(self):
        # Allowed case: role: content, no ledger file/dir, AGENTS.md -> CLAUDE.md, regular CLAUDE.md
        _write_repo_config(self.repo, "schema: agentik.repo/1\nrole: content\n")
        (self.repo / "CLAUDE.md").write_text("# Content instructions\n", encoding="utf-8")
        os.symlink("CLAUDE.md", str(self.repo / "AGENTS.md"))
        sys_msg, _ = self._msg_and_ctx(self._run_start("s155-ok"))
        self.assertNotIn("AGENTS.md", sys_msg)

        # Fail condition 1: non-content role (managed)
        _write_repo_config(self.repo, "schema: agentik.repo/1\nrole: managed\n")
        (self.repo / ".claude" / "edit-gates").write_text("CLAUDE.md\n", encoding="utf-8")
        _git(self.repo, "add", ".claude/edit-gates")
        _git(self.repo, "commit", "-q", "-m", "gates")
        sys_msg, _ = self._msg_and_ctx(self._run_start("s155-role"))
        self.assertIn("AGENTS.md", sys_msg)

        # Fail condition 2: ledger directory present in content repo
        _write_repo_config(self.repo, "schema: agentik.repo/1\nrole: content\n")
        (self.repo / _LEDGER_DIR).mkdir()
        sys_msg, _ = self._msg_and_ctx(self._run_start("s155-ledger"))
        self.assertIn("AGENTS.md", sys_msg)
        (self.repo / _LEDGER_DIR).rmdir()

        # Fail condition 3: link target is ./CLAUDE.md instead of exact CLAUDE.md
        (self.repo / "AGENTS.md").unlink()
        os.symlink("./CLAUDE.md", str(self.repo / "AGENTS.md"))
        sys_msg, _ = self._msg_and_ctx(self._run_start("s155-target"))
        self.assertIn("AGENTS.md", sys_msg)

        # Fail condition 4: CLAUDE.md itself is a symlink
        (self.repo / "AGENTS.md").unlink()
        os.symlink("CLAUDE.md", str(self.repo / "AGENTS.md"))
        (self.repo / "CLAUDE.md").unlink()
        (self.repo / "REAL.md").write_text("# real\n", encoding="utf-8")
        os.symlink("REAL.md", str(self.repo / "CLAUDE.md"))
        sys_msg, _ = self._msg_and_ctx(self._run_start("s155-chain"))
        self.assertIn("CLAUDE.md", sys_msg)


class TestUnattachedHandoverNotice(_HermeticCase):
    def _write_pointer(self, sid: str, doc: dict) -> Path:
        p = resolver.state_dir(self.env) / "sessions" / sid / "handover.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(doc), encoding="utf-8")
        return p

    def test_over_15m_unattached_emits_notice_and_never_modifies_pointer(self):
        old_ts = (datetime.now(timezone.utc) - timedelta(seconds=1000)).strftime("%Y-%m-%dT%H:%M:%SZ")
        ptr_doc = {
            "handover_state": "completed",
            "successor_cid": "succ-abc-999",
            "created_at": old_ts,
            "cwd": str(self.repo),
        }
        ptr = self._write_pointer("pred-1", ptr_doc)
        before_bytes = ptr.read_bytes()

        out = hooks.session_start({"session_id": "cur-1", "cwd": str(self.repo)}, env=self.env)
        sys_msg = out.get("systemMessage") or ""
        ctx = (out.get("hookSpecificOutput") or {}).get("additionalContext") or ""
        self.assertIn("succ-abc-999", sys_msg)
        self.assertIn("succ-abc-999", ctx)
        self.assertTrue(ptr.exists())
        self.assertEqual(ptr.read_bytes(), before_bytes)

    def test_under_15m_or_attached_or_incomplete_emits_no_notice(self):
        recent_ts = (datetime.now(timezone.utc) - timedelta(seconds=300)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self._write_pointer(
            "pred-recent",
            {
                "handover_state": "completed",
                "successor_cid": "succ-recent",
                "created_at": recent_ts,
                "cwd": str(self.repo),
            },
        )
        old_ts = (datetime.now(timezone.utc) - timedelta(seconds=1200)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self._write_pointer(
            "pred-req",
            {
                "handover_state": "requested",
                "successor_cid": "succ-requested",
                "created_at": old_ts,
                "cwd": str(self.repo),
            },
        )
        self._write_pointer(
            "pred-attached",
            {
                "handover_state": "completed",
                "successor_cid": "succ-attached",
                "created_at": old_ts,
                "cwd": str(self.repo),
            },
        )
        # Successor has 1 attached turn in its meter.json
        succ_meter = resolver.state_dir(self.env) / "sessions" / "succ-attached" / "meter.json"
        succ_meter.parent.mkdir(parents=True, exist_ok=True)
        succ_meter.write_text(json.dumps({"turns": 1, "user_turns": 1}), encoding="utf-8")

        out = hooks.session_start({"session_id": "cur-2", "cwd": str(self.repo)}, env=self.env)
        sys_msg = out.get("systemMessage") or ""
        self.assertNotIn("succ-recent", sys_msg)
        self.assertNotIn("succ-requested", sys_msg)
        self.assertNotIn("succ-attached", sys_msg)

    def test_exact_15m_boundary_harness_state_dir_and_nano_timestamps(self):
        # 14m59s ago (899s) -> no notice; 15m01s ago (901s) in sibling agentik-harness state dir
        # with dotted CID and 9-digit RFC3339 fractional seconds -> notice shown; pointer untouched.
        ts_899 = (datetime.now(timezone.utc) - timedelta(seconds=899)).strftime(
            "%Y-%m-%dT%H:%M:%S.123456789Z"
        )
        ts_901 = (datetime.now(timezone.utc) - timedelta(seconds=901)).strftime(
            "%Y-%m-%dT%H:%M:%S.123456789Z"
        )
        h_sessions = self.xdg_state / "agentik-harness" / "sessions"
        p_under = h_sessions / "pred.under" / "meter.json"
        p_over = h_sessions / "pred.over" / "meter.json"
        p_att = h_sessions / "pred.att" / "meter.json"
        for p, doc in (
            (
                p_under,
                {
                    "handover_state": "completed",
                    "successor_cid": "succ.899",
                    "created_at": ts_899,
                    "workspace": str(self.repo),
                },
            ),
            (
                p_over,
                {
                    "handover_state": "completed",
                    "successor_cid": "succ.901",
                    "created_at": ts_901,
                    "workspace": str(self.repo),
                },
            ),
            (
                p_att,
                {
                    "handover_state": "completed",
                    "successor_cid": "succ.att",
                    "successor_attached_at": ts_899,
                    "created_at": ts_901,
                    "workspace": str(self.repo),
                },
            ),
        ):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(doc), encoding="utf-8")

        before_over = p_over.read_bytes()
        out = hooks.session_start({"session_id": "cur-3", "cwd": str(self.repo)}, env=self.env)
        sys_msg = out.get("systemMessage") or ""
        self.assertNotIn("succ.899", sys_msg)
        self.assertNotIn("succ.att", sys_msg)
        self.assertIn("succ.901", sys_msg)
        self.assertEqual(p_over.read_bytes(), before_over)


class TestYamlsubsetDelegation(unittest.TestCase):
    def test_delegates_to_agentik_core_repo_config_load(self):
        from agentik_core import repo_config

        with mock.patch.object(repo_config, "load", wraps=repo_config.load) as spy:
            doc = yamlsubset.load("a: 1\nb: [x, y]\n")
        self.assertEqual(doc, {"a": 1, "b": ["x", "y"]})
        self.assertEqual(spy.call_count, 1)

    def test_translates_repo_config_error_and_enforces_strict_limits(self):
        with self.assertRaises(yamlsubset.YAMLSubsetError) as cm:
            yamlsubset.load("a: 1\nb: 2\nb: 3\n")
        self.assertEqual(cm.exception.line, 3)
        self.assertIn("duplicate key", cm.exception.reason)

        with self.assertRaises(yamlsubset.YAMLSubsetError) as cm2:
            yamlsubset.load("a: x\u2028y\n")
        self.assertEqual(cm2.exception.line, 1)

        with self.assertRaises(yamlsubset.YAMLSubsetError) as cm3:
            yamlsubset.load("a: " + "9" * 4001 + "\n")
        self.assertEqual(cm3.exception.line, 1)
        self.assertIn("digits", cm3.exception.reason)

    def test_preserves_h2_gate_classes_block_list_mappings(self):
        text = (
            "gate:\n"
            "  classes:\n"
            "    - repo: demo\n"
            "      command: \"*\"\n"
            "      cpu: 4\n"
            "      mem_mb: 4096\n"
        )
        self.assertEqual(
            yamlsubset.load(text),
            {"gate": {"classes": [{"repo": "demo", "command": "*", "cpu": 4, "mem_mb": 4096}]}},
        )
        with self.assertRaises(yamlsubset.YAMLSubsetError) as cm:
            yamlsubset.load("a:\n  - k:\n      sub: 1\n")
        self.assertEqual(cm.exception.line, 3)
        self.assertIn("nested block", cm.exception.reason)

    def test_loads_shipped_profiles_and_local_repo_configs(self):
        repo_top = SESSION_ROOT.parents[1]
        for path in (
            PLUGIN_LIB / "claude_session" / "profiles.yaml",
            repo_top / ".claude" / "agentik" / "config.yaml",
            SESSION_ROOT / ".claude" / "agentik" / "config.yaml",
        ):
            self.assertTrue(path.is_file(), str(path))
            doc = yamlsubset.load(path.read_text(encoding="utf-8"))
            self.assertIsInstance(doc, dict)


if __name__ == "__main__":
    unittest.main()
