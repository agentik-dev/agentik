"""Row s2-sessionstart-drift-spools (I3): spool ingestion (R1) and repo_config suite/delegation (R4).

Pure stdlib unittest (Python 3.9, 3.12, 3.15). One process, temp folders only.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))

from agentik_core import repo_config, spools  # noqa: E402


class _Stalled(BaseException):
    pass


def _hb(session_id="sess-1", run_id=None, at=1765620000.5, event="PreToolUse", tool="Bash"):
    return {
        "session_id": session_id,
        "agent_id": None,
        "event": event,
        "tool": tool,
        "at": at,
        "pid": os.getpid(),
        "cwd": "/made/up/repo",
        "run_id": run_id,
    }


class TestIngestSpools(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="i3-spools-")).resolve()
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.spool_root = self.tmp / "spools"
        self.spool_root.mkdir()
        self.tmp_root = self.tmp / "faketmp"
        self.tmp_root.mkdir()
        self.target_dir = self.tmp / "heartbeats"

    def test_ingests_tmp_0700_and_spool_root_run_id(self):
        tmp_spool = Path(spools.make_spool(str(self.tmp_root)))
        spools.write_heartbeat(tmp_spool / "heartbeat.json", _hb(session_id="s-tmp", at=100.0))

        run_spool = self.spool_root / "run-001"
        run_spool.mkdir()
        spools.write_heartbeat(
            run_spool / "heartbeat.json",
            _hb(session_id="s-run", run_id="run-001", at=200.0, event="PostToolUse"),
        )

        fsync_calls = []
        with mock.patch("os.fsync", side_effect=fsync_calls.append), \
                mock.patch.dict(sys.modules, {"sqlite3": None}):
            ingested = spools.ingest_spools(
                str(self.spool_root), str(self.target_dir), tmp_root=str(self.tmp_root)
            )

        self.assertEqual(fsync_calls, [])
        self.assertEqual({h["session_id"] for h in ingested}, {"s-tmp", "s-run"})
        got_tmp = spools.read_heartbeat(self.target_dir / "s-tmp.json")
        got_run = spools.read_heartbeat(self.target_dir / "s-run.json")
        self.assertIsNotNone(got_tmp)
        self.assertIsNotNone(got_run)
        self.assertEqual(got_tmp["at"], 100.0)
        self.assertEqual(got_run["run_id"], "run-001")
        self.assertEqual(stat.S_IMODE((self.target_dir / "s-tmp.json").stat().st_mode), 0o600)

    def test_skips_non_0700_tmp_spool_and_symlinks(self):
        # World/group-readable spool under tmp_root must be skipped
        loose = self.tmp_root / f"{spools.SPOOL_PREFIX}{os.getuid()}-loose"
        loose.mkdir(mode=0o755)
        os.chmod(loose, 0o755)
        spools.write_heartbeat(loose / "heartbeat.json", _hb(session_id="s-loose"))

        # Symlinked spool directory must be skipped
        real_dir = self.tmp / "real-spool"
        real_dir.mkdir(mode=0o700)
        spools.write_heartbeat(real_dir / "heartbeat.json", _hb(session_id="s-linkdir"))
        (self.tmp_root / f"{spools.SPOOL_PREFIX}{os.getuid()}-link").symlink_to(real_dir)
        (self.spool_root / "run-link").symlink_to(real_dir)

        # Symlinked heartbeat.json inside a valid spool must be skipped
        good_spool = Path(spools.make_spool(str(self.tmp_root)))
        real_hb = self.tmp / "outside.json"
        spools.write_heartbeat(real_hb, _hb(session_id="s-linkfile"))
        (good_spool / "heartbeat.json").symlink_to(real_hb)

        # Leading-dot session_id in a tmp spool must not pick `.hidden` as target key;
        # it falls back to the safe `agentik-spool-...` folder name, while a leading-dot
        # run folder under spool_root with leading-dot session_id/run_id is skipped completely.
        dot_run = self.spool_root / ".dot-run"
        dot_run.mkdir(mode=0o700)
        spools.write_heartbeat(
            dot_run / "heartbeat.json",
            _hb(session_id=".hidden", run_id=".dot-run", at=10.0),
        )
        writable_run = self.spool_root / "run-world-writable"
        writable_run.mkdir(mode=0o777)
        os.chmod(writable_run, 0o777)
        spools.write_heartbeat(
            writable_run / "heartbeat.json",
            _hb(session_id="s-world-writable", run_id="run-world-writable", at=11.0),
        )

        ingested = spools.ingest_spools(
            str(self.spool_root), str(self.target_dir), tmp_root=str(self.tmp_root)
        )
        self.assertEqual(ingested, [])

    def test_skips_directory_destination_collision_without_raising(self):
        ok1 = self.spool_root / "run-collision"
        ok2 = self.spool_root / "run-clean"
        ok1.mkdir()
        ok2.mkdir()
        spools.write_heartbeat(ok1 / "heartbeat.json", _hb(session_id="s-collide", at=100.0))
        spools.write_heartbeat(ok2 / "heartbeat.json", _hb(session_id="s-clean", at=200.0))
        (self.target_dir / "s-collide.json").mkdir(parents=True)

        ingested = spools.ingest_spools(
            str(self.spool_root), str(self.target_dir), tmp_root=str(self.tmp_root)
        )
        self.assertEqual([h["session_id"] for h in ingested], ["s-clean"])
        self.assertIsNotNone(spools.read_heartbeat(self.target_dir / "s-clean.json"))

    def test_skips_fifo_oversized_65537_and_deep_json(self):
        # 1. FIFO heartbeat.json: must never block
        fifo_run = self.spool_root / "run-fifo"
        fifo_run.mkdir()
        os.mkfifo(str(fifo_run / "heartbeat.json"), 0o600)

        # 2. Oversized 65,537 B heartbeat.json: must skip before json.loads
        big_run = self.spool_root / "run-big"
        big_run.mkdir()
        prefix = '{"schema":"agentik.heartbeat/1","session_id":"s-big","cwd":"'
        suffix = '"}'
        over = prefix + ("a" * (spools.MAX_BYTES + 1 - len(prefix) - len(suffix))) + suffix
        self.assertEqual(len(over.encode("utf-8")), 65537)
        (big_run / "heartbeat.json").write_text(over, encoding="utf-8")

        # 3. Deeply nested JSON (depth 300 > MAX_JSON_DEPTH=256): must skip on 3.9/3.12/3.15
        deep_run = self.spool_root / "run-deep"
        deep_run.mkdir()
        (deep_run / "heartbeat.json").write_text(
            '{"schema":"agentik.heartbeat/1","session_id":"s-deep","x":' + "[" * 300 + "]" * 300 + "}",
            encoding="utf-8",
        )

        # 4. Valid heartbeat alongside the hostile ones still ingests cleanly
        ok_run = self.spool_root / "run-ok"
        ok_run.mkdir()
        spools.write_heartbeat(ok_run / "heartbeat.json", _hb(session_id="s-ok", run_id="run-ok"))

        def _stalled(_sig, _frame):
            raise _Stalled()

        old = signal.signal(signal.SIGALRM, _stalled)
        signal.alarm(2)
        try:
            ingested = spools.ingest_spools(
                str(self.spool_root), str(self.target_dir), tmp_root=str(self.tmp_root)
            )
        except _Stalled:
            self.fail("ingest_spools blocked on FIFO")
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old)

        self.assertEqual([h["session_id"] for h in ingested], ["s-ok"])
        self.assertIsNotNone(spools.read_heartbeat(self.target_dir / "s-ok.json"))
        self.assertFalse((self.target_dir / "s-big.json").exists())
        self.assertFalse((self.target_dir / "s-deep.json").exists())

    def test_newer_timestamp_wins_for_same_session(self):
        r1 = self.spool_root / "run-a"
        r2 = self.spool_root / "run-b"
        r1.mkdir()
        r2.mkdir()
        spools.write_heartbeat(r1 / "heartbeat.json", _hb(session_id="s-dup", at=500.0, tool="Read"))
        spools.write_heartbeat(r2 / "heartbeat.json", _hb(session_id="s-dup", at=400.0, tool="Edit"))

        spools.ingest_spools(
            str(self.spool_root), str(self.target_dir), tmp_root=str(self.tmp_root)
        )
        got = spools.read_heartbeat(self.target_dir / "s-dup.json")
        self.assertIsNotNone(got)
        self.assertEqual(got["at"], 500.0)
        self.assertEqual(got["tool"], "Read")

    def test_missing_roots_return_empty(self):
        ingested = spools.ingest_spools(
            str(self.tmp / "nope-spools"),
            str(self.target_dir),
            tmp_root=str(self.tmp / "nope-tmp"),
        )
        self.assertEqual(ingested, [])


class TestRepoConfigSuiteAndDelegation(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="i3-rc-")).resolve()
        self.addCleanup(shutil.rmtree, str(self.tmp), True)

    def _write_cfg(self, text: str) -> str:
        p = self.tmp / ".claude" / "agentik" / "config.yaml"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return str(p)

    def test_suite_section_accepted_and_non_mapping_refused(self):
        self.assertIn("suite", repo_config.SECTIONS)
        self._write_cfg(
            "schema: agentik.repo/1\nrole: managed\nsuite:\n  channel: stable\n  checks: 2\n"
        )
        rc = repo_config.read(str(self.tmp))
        self.assertEqual(rc.sections["suite"], {"channel": "stable", "checks": 2})

        self._write_cfg("schema: agentik.repo/1\nrole: managed\nsuite: scalar\n")
        with self.assertRaises(repo_config.RepoConfigError) as cm:
            repo_config.read(str(self.tmp))
        self.assertEqual(cm.exception.line, 3)
        self.assertIn("mapping", cm.exception.reason)

    def test_strict_limits_preserved_with_opt_in_delegation(self):
        # H2 block list of flat block mappings accepted when opted in
        text = (
            "gate:\n"
            "  classes:\n"
            "    - repo: demo\n"
            "      command: \"*\"\n"
            "      cpu: 4\n"
            "    - repo: other\n"
            "      command: make check\n"
            "      cpu: 2\n"
        )
        doc, _where = repo_config.load(
            text, "<test>", allow_flow=True, allow_block_list_mappings=True
        )
        self.assertEqual(
            doc,
            {
                "gate": {
                    "classes": [
                        {"repo": "demo", "command": "*", "cpu": 4},
                        {"repo": "other", "command": "make check", "cpu": 2},
                    ]
                }
            },
        )
        # Strict default still refuses block list of mappings
        with self.assertRaises(repo_config.RepoConfigError):
            repo_config.load(text, "<test>")

        # MAX_DIGITS and C1/NEL/U+2028/U+2029 still refused even with opt-in flags
        with self.assertRaises(repo_config.RepoConfigError) as cm:
            repo_config.load(
                "a: " + "9" * (repo_config.MAX_DIGITS + 1) + "\n",
                "<test>",
                allow_flow=True,
                allow_block_list_mappings=True,
            )
        self.assertIn("digits", cm.exception.reason)

        for ch in ("\x00", "\u0085", "\u2028", "\u2029"):
            with self.assertRaises(repo_config.RepoConfigError):
                repo_config.load(
                    f"a: x{ch}y\n",
                    "<test>",
                    allow_flow=True,
                    allow_block_list_mappings=True,
                )

        # Leading or consecutive commas in flow lists must be refused
        for bad_flow in ("a: [, 1]\n", "a: [1, , 2]\n", "a: [1, ]\n"):
            with self.assertRaises(repo_config.RepoConfigError) as cm_flow:
                repo_config.load(bad_flow, "<test>", allow_flow=True)
            self.assertIn("empty flow item", cm_flow.exception.reason)


if __name__ == "__main__":
    unittest.main()
