"""Tests for I1 (s2-cli-work-repo-search): work, findings, state export, repo, target, search.

All fixtures live inside tempfile.TemporaryDirectory(); zero edits to repo edit-gates paths,
zero access to live ~/.local/state. Python 3.9 floor, stdlib only.
"""
from __future__ import annotations

import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))

from agentik_core import repo_cli, search_cli, state_db, work_cli  # noqa: E402

# The repository a finding parked with no import names (schema 2's `park_finding`).
PARKED_BY = state_db.Identity("/made-up/records", "folder")

NOW = 1765620000.0  # 2025-12-13T10:00:00Z
DAY = 86400.0
SGR_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")

EXPECTED_22_KEYS = (
    "row", "repo", "level", "from", "depends_on", "waits", "state", "stale",
    "branch", "worktree", "tip", "dirty", "past", "record", "head", "gate",
    "ruling", "owed", "next", "cut", "asks", "statements",
)
# Beside the 22: the records name, the stored state and the derived stage (s2-work-cutover, S3).
EXPECTED_KEYS = EXPECTED_22_KEYS + ("records_repo", "lifecycle_status", "stage")

ROW_OPEN_MD = """# Row demo-one: a demo open work item

| item | value |
|---|---|
| repo | demo-tool |
| level | S2 |
| from | demo plan |
| base | `HEAD` |
| branch | demo-one |
| done | |

## The need
Demo open row body about alpha signal.

## Owed
- [ ] build 1
- [x] design note
"""

ROW_CLOSED_MD = """# Row demo-two: a demo closed work item

| item | value |
|---|---|
| repo | demo-tool |
| level | S3 |
| from | demo review |
| base | `HEAD` |
| done | 2025-12-01 `def5678` |

## Owed
- [x] build 1
"""

NICE_MD = """# Demo wish list

## Core area

| id | level | area | finding | evidence | from |
|---|---|---|---|---|---|
| n1 | S4 | cli | trim stale log output | none | review 1 |
| n2 | S4 | cli | tighten timeout hint | none | review 1 |
| n3 | S4 | db | compact index check | none | review 2 |
"""


def _git(repo: Path, *args: str) -> str:
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(repo.parent),
        "GIT_AUTHOR_NAME": "Test Author",
        "GIT_AUTHOR_EMAIL": "test",
        "GIT_COMMITTER_NAME": "Test Author",
        "GIT_COMMITTER_EMAIL": "test",
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    proc = subprocess.run(
        ["git", "-C", str(repo)] + list(args),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_git_repo(path: Path, initial_files: dict | None = None) -> str:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-b", "main")
    files = initial_files or {"README.md": "# Demo\n"}
    for rel, content in files.items():
        fp = path / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(content, encoding="utf-8")
    _git(path, "add", ".")
    _git(path, "commit", "-m", "initial commit")
    return _git(path, "rev-parse", "HEAD")


def _clean_env(home: Path) -> dict:
    return {
        "HOME": str(home),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "TERM": "xterm-256color",
        "XDG_STATE_HOME": str(home / ".local" / "state"),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_CACHE_HOME": str(home / ".cache"),
    }


def _write_config(repo: Path, body: str) -> Path:
    cfg = repo / ".claude" / "agentik" / "config.yaml"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(body, encoding="utf-8")
    return cfg


class BaseI1Test(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.db_path = self.tmp / "state" / "state.db"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.env = _clean_env(self.home)

    def tearDown(self):
        self._tmp.cleanup()


class TestR1WorkCLI(BaseI1Test):
    def _make_hq_repo(self) -> Path:
        hq = self.tmp / "demo-hq"
        _init_git_repo(hq, {
            "history/rows/demo-one/row.md": ROW_OPEN_MD,
            "history/rows/demo-two/row.md": ROW_CLOSED_MD,
            "NICE_TO_HAVE.md": NICE_MD,
        })
        return hq

    def test_import_rows_refuses_dirty_staged_unstaged_and_untracked_history(self):
        hq = self._make_hq_repo()

        # 1. Unstaged edit in history/rows/
        row_file = hq / "history" / "rows" / "demo-one" / "row.md"
        orig = row_file.read_text(encoding="utf-8")
        row_file.write_text(orig + "\nextra\n", encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        rc = work_cli.run_work(
            ["import-rows", str(hq), "--db", str(self.db_path)],
            out=out, err=err, env=self.env, now=NOW,
        )
        self.assertEqual(rc, 2)
        self.assertFalse(self.db_path.exists(), "DB must not be populated on dirty refusal")
        self.assertIn("history/rows/demo-one/row.md", err.getvalue())

        # 2. Staged edit in history/rows/
        _git(hq, "add", "history/rows/demo-one/row.md")
        out2, err2 = io.StringIO(), io.StringIO()
        rc2 = work_cli.run_work(
            ["import-rows", str(hq), "--db", str(self.db_path), "--json"],
            out=out2, err=err2, env=self.env, now=NOW,
        )
        self.assertEqual(rc2, 2)
        self.assertEqual(err2.getvalue(), "", "JSON mode must write 0 bytes to stderr")
        payload = json.loads(out2.getvalue())
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"]["code"], "dirty_history")

        # Clean up staged change, test dirty NICE_TO_HAVE.md
        _git(hq, "reset", "--hard", "HEAD")
        (hq / "NICE_TO_HAVE.md").write_text(NICE_MD + "\n", encoding="utf-8")
        out3, err3 = io.StringIO(), io.StringIO()
        rc3 = work_cli.run_work(
            ["import-rows", str(hq), "--db", str(self.db_path)],
            out=out3, err=err3, env=self.env, now=NOW,
        )
        self.assertEqual(rc3, 2)
        self.assertFalse(self.db_path.exists())

    def test_import_list_status_show_22_key_live_join_and_close(self):
        hq = self._make_hq_repo()
        # Create a code repo with a linked worktree matching branch `demo-one` and dirty files
        code_repo = self.tmp / "demo-tool"
        head = _init_git_repo(code_repo, {"app.py": "print('ok')\n"})
        wt = code_repo / ".claude" / "worktrees" / "demo-one"
        _git(code_repo, "worktree", "add", str(wt), "-b", "demo-one", head)
        (wt / "dirty1.txt").write_text("dirty\n", encoding="utf-8")
        (wt / "dirty2.txt").write_text("dirty2\n", encoding="utf-8")

        # The rows' target is the one the product's own registry names
        _write_config(hq, "schema: agentik.repo/1\nrole: product\ntargets:\n"
                          "  demo-tool:\n    checkout_path: %s\n" % json.dumps(str(code_repo)))

        # Import clean hq rows
        out, err = io.StringIO(), io.StringIO()
        rc = work_cli.run_work(
            ["import-rows", str(hq), "--db", str(self.db_path), "--json"],
            out=out, err=err, env=self.env, now=NOW,
        )
        self.assertEqual(rc, 0, err.getvalue())
        self.assertEqual(err.getvalue(), "")
        imp = json.loads(out.getvalue())
        self.assertTrue(imp["ok"])
        self.assertEqual(imp["counts"]["work_items_added"], 2)
        self.assertEqual(imp["counts"]["findings_added"], 3)

        # Record a gate job in state_db for demo-one
        conn = state_db.open(str(self.db_path), create=True)
        try:
            self.assertEqual(conn.execute("PRAGMA busy_timeout").fetchone()[0], 1500)
            res_path = self.tmp / "gate-result.json"
            state_db.record_gate_result(conn, {
                "id": "20251213-100000-42",
                "repo": str(wt),
                "command": ["make", "test"],
                "exit": 0,
                "started": NOW,
                "ended": NOW + 5.0,
                "seconds": 5.0,
                "log": str(self.tmp / "g.log"),
                "head": head,
                "label": "demo-one",
            }, str(res_path))
        finally:
            conn.close()

        # list --json, status --json, show --json: all emit 22-key agentik.rows/1 JSON
        for sub_argv in (
            ["list", "--db", str(self.db_path), "--repo-dir", str(code_repo), "--json"],
            ["status", "--db", str(self.db_path), "--repo-dir", str(code_repo), "--json"],
            ["show", "demo-one", "--db", str(self.db_path), "--repo-dir", str(code_repo), "--json"],
        ):
            o, e = io.StringIO(), io.StringIO()
            r = work_cli.run_work(sub_argv, out=o, err=e, env=self.env, now=NOW)
            self.assertEqual(r, 0, msg="%r failed: %s" % (sub_argv, e.getvalue()))
            self.assertEqual(e.getvalue(), "")
            doc = json.loads(o.getvalue())
            self.assertEqual(doc["schema"], "agentik.rows/1")
            self.assertTrue(doc["ok"])
            rows = doc["rows"]
            self.assertEqual(len(rows), 1)
            row = rows[0]
            self.assertEqual(tuple(row.keys()), EXPECTED_KEYS)
            self.assertEqual(row["row"], "demo-one")
            self.assertEqual(row["dirty"], 2)
            self.assertIsInstance(row["owed"], int)
            self.assertEqual(row["owed"], 1)
            self.assertEqual(row["tip"], head)
            if sub_argv[0] == "status":     # its gate is the newest build record's, and none is
                self.assertEqual((row["gate"], row["stage"]), (None, "building"))
                continue
            self.assertIsNotNone(row["gate"])
            self.assertEqual(row["gate"]["id"], "20251213-100000-42")
            self.assertEqual(row["gate"]["state"], "exit")
            self.assertEqual(row["gate"]["exit"], 0)
            if sub_argv[0] == "show":
                self.assertEqual(tuple(doc["row"].keys()), EXPECTED_KEYS)

        # Mutate linked worktree after import-rows and insert newer repo_path-keyed gate_jobs row
        (wt / "dirty3.txt").write_text("dirty3\n", encoding="utf-8")
        conn = state_db.open(str(self.db_path), create=True)
        try:
            res_path2 = self.tmp / "gate-result-2.json"
            state_db.record_gate_result(conn, {
                "id": "20251213-100100-01",
                "repo": str(wt),
                "command": ["make", "test"],
                "exit": 1,
                "started": NOW + 60.0,
                "ended": NOW + 65.0,
                "seconds": 5.0,
                "log": str(self.tmp / "g2.log"),
                "head": head,
            }, str(res_path2))
        finally:
            conn.close()

        o_live, e_live = io.StringIO(), io.StringIO()
        rc_live = work_cli.run_work(
            ["list", "--db", str(self.db_path), "--json"],
            out=o_live, err=e_live, env=self.env, now=NOW + 70.0, cwd=str(self.tmp),
        )
        self.assertEqual(rc_live, 0, e_live.getvalue())
        live_row = json.loads(o_live.getvalue())["rows"][0]
        self.assertEqual(live_row["dirty"], 3)
        self.assertEqual(live_row["gate"]["id"], "20251213-100100-01")
        self.assertEqual(live_row["gate"]["exit"], 1)

        # Visible(Screen) == NO_COLOR byte-for-byte
        out_c, err_c = io.StringIO(), io.StringIO()
        out_n, err_n = io.StringIO(), io.StringIO()
        rc_c = work_cli.run_work(
            ["list", "--db", str(self.db_path), "--repo-dir", str(code_repo)],
            out=out_c, err=err_c, env=dict(self.env, FORCE_COLOR="1"), now=NOW,
        )
        rc_n = work_cli.run_work(
            ["list", "--db", str(self.db_path), "--repo-dir", str(code_repo)],
            out=out_n, err=err_n, env=dict(self.env, NO_COLOR="1"), now=NOW,
        )
        self.assertEqual(rc_c, 0)
        self.assertEqual(rc_n, 0)
        self.assertEqual(SGR_RE.sub("", out_c.getvalue()), out_n.getvalue())
        self.assertNotIn("\u2014", out_n.getvalue())

        # close <key> sets UTC closed_at
        out_cl, err_cl = io.StringIO(), io.StringIO()
        rc_cl = work_cli.run_work(
            ["close", "demo-one", "--db", str(self.db_path), "--json"],
            out=out_cl, err=err_cl, env=self.env, now=NOW + 120,
        )
        self.assertEqual(rc_cl, 0, err_cl.getvalue())
        closed_doc = json.loads(out_cl.getvalue())
        self.assertTrue(closed_doc["ok"])
        self.assertEqual(closed_doc["closed_at"], state_db.iso(NOW + 120))

        conn = state_db.open(str(self.db_path), readonly=True)
        try:
            st, cat = conn.execute(
                "SELECT status, closed_at FROM work_items WHERE key = 'demo-one'"
            ).fetchone()
            self.assertEqual(st, "closed")
            self.assertEqual(cat, state_db.iso(NOW + 120))
        finally:
            conn.close()


class TestR2FindingsCLI(BaseI1Test):
    def _seed(self, open_work_items: int = 2) -> None:
        conn = state_db.open(str(self.db_path), create=True)
        try:
            for i in range(open_work_items):
                conn.execute(
                    "INSERT INTO work_items (records_repo, key, title, level, status, imported_at) "
                    "VALUES (?, ?, ?, 'S2', 'open', ?)",
                    ("demo-hq", "w%d" % (i + 1), "work %d" % (i + 1), state_db.iso(NOW)),
                )
            for idx in range(1, 5):
                state_db.park_finding(
                    conn, records_repo="demo-hq", identity=PARKED_BY, ext_id="n%d" % idx, level="S4",
                    finding="finding %d" % idx, evidence="none", area="cli",
                    section="Core", source_path="NICE_TO_HAVE.md", source_line=5 + idx,
                    now=NOW,
                )
        finally:
            conn.close()

    def test_findings_list_backlog_schema_parity(self):
        self._seed()
        out, err = io.StringIO(), io.StringIO()
        rc = work_cli.run_findings(
            ["list", "--db", str(self.db_path), "--json"],
            out=out, err=err, env=self.env, now=NOW,
        )
        self.assertEqual(rc, 0, err.getvalue())
        self.assertEqual(err.getvalue(), "")
        doc = json.loads(out.getvalue())
        self.assertEqual(doc["schema"], "agentik.decisions.backlog/1")
        self.assertTrue(doc["ok"])
        self.assertEqual(len(doc["repos"]), 1)
        repo_obj = doc["repos"][0]
        for k in ("repo", "nice", "handoff", "order", "steps", "items", "closed"):
            self.assertIn(k, repo_obj)
        self.assertEqual(repo_obj["closed"], [])
        self.assertEqual(len(repo_obj["items"]), 4)
        item0 = repo_obj["items"][0]
        for k in ("id", "rank", "line", "title", "level", "placed_as", "level_from", "after_step", "span"):
            self.assertIn(k, item0)
        self.assertEqual(item0["level_from"], "cell")

    def test_findings_level_reproducer_control_chars_and_s3_cap(self):
        # 2 planned open items -> 20% = 0.4 -> floor 1
        self._seed(open_work_items=2)

        # S1 without reproducer -> exit 2
        out, err = io.StringIO(), io.StringIO()
        rc = work_cli.run_findings(
            ["level", "n1", "S1", "--reason", "crashes cli", "--db", str(self.db_path)],
            out=out, err=err, env=self.env, now=NOW,
        )
        self.assertEqual(rc, 2)

        # S2 without reproducer -> exit 2
        out, err = io.StringIO(), io.StringIO()
        rc = work_cli.run_findings(
            ["level", "n1", "S2", "--reason", "wrong exit", "--db", str(self.db_path)],
            out=out, err=err, env=self.env, now=NOW,
        )
        self.assertEqual(rc, 2)

        # Control chars and UTF-16 surrogates in reason or reproducer -> exit 2
        for bad_reason, bad_repro in (
            ("bad\nline", "ok repro"),
            ("bad\x1b[31mred", "ok repro"),
            ("ok reason", "bad\x00repro"),
            ("bidi\u202ehide", "ok repro"),
            ("sep\u2028line", "ok repro"),
            ("surrogate\udcffbyte", "ok repro"),
        ):
            out, err = io.StringIO(), io.StringIO()
            rc = work_cli.run_findings(
                ["level", "n1", "S1", "--reason", bad_reason, "--reproducer", bad_repro,
                 "--db", str(self.db_path)],
                out=out, err=err, env=self.env, now=NOW,
            )
            self.assertEqual(rc, 2, msg="control char should exit 2: %r / %r" % (bad_reason, bad_repro))

        # S1 with reproducer -> exit 0, clears expires_at
        out, err = io.StringIO(), io.StringIO()
        rc = work_cli.run_findings(
            ["level", "n1", "S1", "--reason", "confirmed crash",
             "--reproducer", "agentik work show missing exits 1 instead of 2",
             "--db", str(self.db_path), "--json"],
            out=out, err=err, env=self.env, now=NOW,
        )
        self.assertEqual(rc, 0, err.getvalue())
        res = json.loads(out.getvalue())
        self.assertEqual(res["level"], "S1")
        self.assertIsNone(res["expires_at"])

        # S3 cap with 2 planned -> cap is floor 1: 1st succeeds, 2nd exits 2
        out_s3_1, err_s3_1 = io.StringIO(), io.StringIO()
        rc_s3_1 = work_cli.run_findings(
            ["level", "n2", "S3", "--reason", "worthy polish", "--db", str(self.db_path)],
            out=out_s3_1, err=err_s3_1, env=self.env, now=NOW,
        )
        self.assertEqual(rc_s3_1, 0, err_s3_1.getvalue())

        out_s3_2, err_s3_2 = io.StringIO(), io.StringIO()
        rc_s3_2 = work_cli.run_findings(
            ["level", "n3", "S3", "--reason", "second polish", "--db", str(self.db_path)],
            out=out_s3_2, err=err_s3_2, env=self.env, now=NOW,
        )
        self.assertEqual(rc_s3_2, 2)
        self.assertIn("cap", err_s3_2.getvalue().lower())

        # With --planned 10 -> cap is 2 -> n3 now succeeds, n4 exits 2
        out_s3_3, err_s3_3 = io.StringIO(), io.StringIO()
        rc_s3_3 = work_cli.run_findings(
            ["level", "n3", "S3", "--reason", "second polish", "--planned", "10",
             "--db", str(self.db_path)],
            out=out_s3_3, err=err_s3_3, env=self.env, now=NOW,
        )
        self.assertEqual(rc_s3_3, 0, err_s3_3.getvalue())

        out_s3_4, err_s3_4 = io.StringIO(), io.StringIO()
        rc_s3_4 = work_cli.run_findings(
            ["level", "n4", "S3", "--reason", "third polish", "--planned", "10",
             "--db", str(self.db_path)],
            out=out_s3_4, err=err_s3_4, env=self.env, now=NOW,
        )
        self.assertEqual(rc_s3_4, 2)

        # 0 planned -> cap 0 -> exit 2; 4 planned -> floor 1; admitted findings excluded from denominator
        out_zero, err_zero = io.StringIO(), io.StringIO()
        self.assertEqual(
            work_cli.run_findings(
                ["level", "n4", "S3", "--reason", "zero planned", "--planned", "0",
                 "--db", str(self.db_path)],
                out=out_zero, err=err_zero, env=self.env, now=NOW,
            ),
            2,
        )
        # Add 7 more planned work_items (2 + 7 = 9 planned) plus 1 work_item admitted from finding n1
        conn = state_db.open(str(self.db_path), create=True)
        try:
            for extra_i in range(3, 10):
                conn.execute(
                    "INSERT INTO work_items (records_repo, key, title, level, status, imported_at) "
                    "VALUES ('demo-hq', ?, 'planned row', 'S2', 'open', ?)",
                    ("w%d" % extra_i, state_db.iso(NOW)),
                )
            admitted_wid = conn.execute(
                "INSERT INTO work_items (records_repo, key, title, level, origin, status, imported_at) "
                "VALUES ('demo-hq', 'admitted-n1', 'from finding', 'S1', 'NICE_TO_HAVE.md n1', 'open', ?)",
                (state_db.iso(NOW),),
            ).lastrowid
            conn.execute(
                "UPDATE findings SET status = 'promoted', work_item_id = ? WHERE ext_id = 'n1'",
                (admitted_wid,),
            )
            # Also add an import_hq-style admitted work_item with origin naming NICE_TO_HAVE.md (no work_item_id FK)
            conn.execute(
                "INSERT INTO work_items (records_repo, key, title, level, origin, status, imported_at) "
                "VALUES ('demo-hq', 'admitted-imp', 'imported finding row', 'S3', 'NICE_TO_HAVE.md n99', 'open', ?)",
                (state_db.iso(NOW),),
            )
            # Reset n3 back to S4 so active S3 count is 1 (n2 alone)
            conn.execute("UPDATE findings SET level = 'S4' WHERE ext_id = 'n3'")
        finally:
            conn.close()
        # 9 planned + 1 admitted finding -> denominator must be 9 (cap 1), NOT 10 (cap 2)!
        out_excl, err_excl = io.StringIO(), io.StringIO()
        rc_excl = work_cli.run_findings(
            ["level", "n3", "S3", "--reason", "admitted excluded", "--db", str(self.db_path)],
            out=out_excl, err=err_excl, env=self.env, now=NOW,
        )
        self.assertEqual(rc_excl, 2)


class TestR3StateExportCLI(BaseI1Test):
    def test_state_export_deterministic_with_90_day_tombstones(self):
        product = self.tmp / "demo-product"
        product.mkdir()
        conn = state_db.open(str(self.db_path), create=True)
        try:
            with state_db._immediate(conn):     # the product whose records the rows are
                state_db._bind_name(conn, "demo-hq", state_db.repo_identity(str(product)),
                                    False, NOW)
            conn.execute(
                "INSERT INTO work_items (records_repo, key, title, level, status, imported_at) "
                "VALUES ('demo-hq', 'open-1', 'open row', 'S2', 'open', ?)",
                (state_db.iso(NOW),),
            )
            conn.execute(
                "INSERT INTO work_items (records_repo, key, title, level, status, imported_at, closed_at, done_date) "
                "VALUES ('demo-hq', 'recent-closed', 'recent', 'S2', 'closed', ?, ?, ?)",
                (state_db.iso(NOW - 30 * DAY), state_db.iso(NOW - 10 * DAY), state_db.iso(NOW - 10 * DAY)[:10]),
            )
            conn.execute(
                "INSERT INTO work_items (records_repo, key, title, level, status, imported_at, closed_at, done_date) "
                "VALUES ('demo-hq', 'old-closed', 'old', 'S2', 'closed', ?, ?, ?)",
                (state_db.iso(NOW - 120 * DAY), state_db.iso(NOW - 95 * DAY), state_db.iso(NOW - 95 * DAY)[:10]),
            )
            state_db.park_finding(
                conn, records_repo="demo-hq", identity=state_db.repo_identity(str(product)),
                ext_id="n1", level="S3", finding="parked s3", now=NOW,
            )
        finally:
            conn.close()

        out1, err1 = io.StringIO(), io.StringIO()
        with mock.patch.object(state_db, "export_snapshot", wraps=state_db.export_snapshot) as spy:
            rc1 = work_cli.run_state(
                ["export", str(product), "--db", str(self.db_path), "--json"],
                out=out1, err=err1, env=self.env, now=NOW,
            )
            self.assertEqual(rc1, 0, err1.getvalue())
            self.assertEqual(spy.call_count, 1)

        snap = product / "state" / "snapshot-open.json"
        first_bytes = snap.read_bytes()
        data = json.loads(first_bytes.decode("utf-8"))
        self.assertEqual(data["schema"], "agentik.snapshot/2")
        self.assertEqual([w["key"] for w in data["work_items"]], ["open-1"])
        self.assertEqual([f["ext_id"] for f in data["findings"]], ["n1"])
        self.assertEqual([t["key"] for t in data["closed_tombstones"]], ["recent-closed"])

        # Determinism check: second run yields byte-identical output
        out2, err2 = io.StringIO(), io.StringIO()
        rc2 = work_cli.run_state(
            ["export", str(product), "--db", str(self.db_path)],
            out=out2, err=err2, env=self.env, now=NOW,
        )
        self.assertEqual(rc2, 0)
        self.assertEqual(snap.read_bytes(), first_bytes)

        # Symlinked state/ escaping product repo -> refused exit 2
        escaped_prod = self.tmp / "escaped-product"
        escaped_prod.mkdir()
        outside_state = self.tmp / "outside-state"
        outside_state.mkdir()
        os.symlink(str(outside_state), str(escaped_prod / "state"))
        out_esc, err_esc = io.StringIO(), io.StringIO()
        rc_esc = work_cli.run_state(
            ["export", str(escaped_prod), "--db", str(self.db_path)],
            out=out_esc, err=err_esc, env=self.env, now=NOW,
        )
        self.assertEqual(rc_esc, 2)
        self.assertFalse((outside_state / "snapshot-open.json").exists())


class TestR4RepoCLI(BaseI1Test):
    def test_dedup_postures_leases_and_bad_yaml_exit_2(self):
        # 1. Product repo
        prod = self.tmp / "demo-prod"
        _init_git_repo(prod)
        _write_config(prod, "schema: agentik.repo/1\nrole: product\n")

        # 2. Managed repo with symlink alias + linked worktree + active lease
        managed = self.tmp / "demo-managed"
        head = _init_git_repo(managed)
        _write_config(managed, "schema: agentik.repo/1\nrole: managed\n")
        (managed / "CLAUDE.md").write_text("# Managed\n", encoding="utf-8")
        (managed / "AGENTS.md").write_text("# Managed\n", encoding="utf-8")
        link_managed = self.tmp / "demo-managed-link"
        link_managed.symlink_to(managed)
        wt = managed / ".claude" / "worktrees" / "feat"
        _git(managed, "worktree", "add", str(wt), "-b", "feat", head)

        conn = state_db.open(str(self.db_path), create=True)
        try:
            state_db.take_lease(conn, str(managed), "sess-1", "build", 600, NOW)
        finally:
            conn.close()

        # 3. Content repo
        content = self.tmp / "demo-content"
        _init_git_repo(content)
        _write_config(content, "schema: agentik.repo/1\nrole: content\n")
        (content / "CLAUDE.md").write_text("# Content\n", encoding="utf-8")
        os.symlink("CLAUDE.md", str(content / "AGENTS.md"))

        # 4. External target registered in prod
        ext = self.tmp / "demo-ext"
        _init_git_repo(ext)
        out_add, err_add = io.StringIO(), io.StringIO()
        rc_add = repo_cli.run_target(
            ["add", "ext-one", str(ext), "--product-repo", str(prod), "--json"],
            out=out_add, err=err_add, env=self.env,
        )
        self.assertEqual(rc_add, 0, err_add.getvalue())

        # 5. Unconfigured repo (ceilings-only config, no role:)
        unconf = self.tmp / "demo-unconf"
        _init_git_repo(unconf)
        _write_config(unconf, "session:\n  turns: 50\n")

        out, err = io.StringIO(), io.StringIO()
        rc = repo_cli.run_repo(
            [
                "list",
                str(prod), str(managed), str(link_managed), str(wt),
                str(content), str(ext), str(unconf),
                "--product-repo", str(prod),
                "--db", str(self.db_path),
                "--json",
            ],
            out=out, err=err, env=self.env, now=NOW + 10,
        )
        self.assertEqual(rc, 0, err.getvalue())
        self.assertEqual(err.getvalue(), "")
        doc = json.loads(out.getvalue())
        self.assertTrue(doc["ok"])
        # managed + link_managed + wt deduplicate to 1 entry -> 5 total repos
        self.assertEqual(len(doc["repos"]), 5)
        by_name = {os.path.basename(r["top"]): r for r in doc["repos"]}
        self.assertEqual(by_name["demo-prod"]["posture"], "product")
        self.assertEqual(by_name["demo-managed"]["posture"], "managed")
        self.assertEqual(by_name["demo-content"]["posture"], "content")
        self.assertEqual(by_name["demo-ext"]["posture"], "external")
        self.assertEqual(by_name["demo-unconf"]["posture"], "unconfigured")
        self.assertEqual(len(by_name["demo-managed"]["leases"]), 1)
        self.assertEqual(by_name["demo-managed"]["leases"][0]["session_id"], "sess-1")

        # Passing linked worktree BEFORE main checkout still deduplicates to primary managed checkout
        out_rev, err_rev = io.StringIO(), io.StringIO()
        rc_rev = repo_cli.run_repo(
            ["list", str(wt), str(managed), "--db", str(self.db_path), "--json"],
            out=out_rev, err=err_rev, env=self.env, now=NOW + 10,
        )
        self.assertEqual(rc_rev, 0, err_rev.getvalue())
        rev_repos = json.loads(out_rev.getvalue())["repos"]
        self.assertEqual(len(rev_repos), 1)
        self.assertEqual(rev_repos[0]["posture"], "managed")

        # Flow YAML -> exit 2 (both status and list)
        bad_flow = self.tmp / "demo-flow"
        _init_git_repo(bad_flow)
        _write_config(bad_flow, "schema: agentik.repo/1\nrole: managed\nsession: {turns: 10}\n")
        out_f, err_f = io.StringIO(), io.StringIO()
        rc_f = repo_cli.run_repo(
            ["status", str(bad_flow), "--db", str(self.db_path)],
            out=out_f, err=err_f, env=self.env, now=NOW,
        )
        self.assertEqual(rc_f, 2)
        out_fl, err_fl = io.StringIO(), io.StringIO()
        rc_fl = repo_cli.run_repo(
            ["list", str(prod), str(bad_flow), "--db", str(self.db_path)],
            out=out_fl, err=err_fl, env=self.env, now=NOW,
        )
        self.assertEqual(rc_fl, 2)

        # Unknown key -> exit 2
        bad_key = self.tmp / "demo-unknown-key"
        _init_git_repo(bad_key)
        _write_config(bad_key, "schema: agentik.repo/1\nrole: managed\nbogus_key: 1\n")
        out_k, err_k = io.StringIO(), io.StringIO()
        rc_k = repo_cli.run_repo(
            ["status", str(bad_key), "--db", str(self.db_path), "--json"],
            out=out_k, err=err_k, env=self.env, now=NOW,
        )
        self.assertEqual(rc_k, 2)
        self.assertEqual(err_k.getvalue(), "")

    def test_draft_155_agents_md_symlink_4_condition_matrix(self):
        self.env["AGENTIK_STATE_DB"] = str(self.tmp / "state.db")
        # 1. Allowed: role: content, no DECISIONS.md/decisions/, exact readlink CLAUDE.md, regular CLAUDE.md
        ok_repo = self.tmp / "d155-ok"
        _init_git_repo(ok_repo)
        _write_config(ok_repo, "schema: agentik.repo/1\nrole: content\n")
        (ok_repo / "CLAUDE.md").write_text("# Instructions\n", encoding="utf-8")
        os.symlink("CLAUDE.md", str(ok_repo / "AGENTS.md"))
        out, err = io.StringIO(), io.StringIO()
        rc = repo_cli.run_repo(["status", str(ok_repo), "--json"], out=out, err=err, env=self.env, now=NOW)
        self.assertEqual(rc, 0, out.getvalue() + err.getvalue())
        self.assertTrue(json.loads(out.getvalue())["repo"]["instructions"]["ok"])

        # 2. Fail cond 1: role != content (managed)
        bad_role = self.tmp / "d155-role"
        _init_git_repo(bad_role)
        _write_config(bad_role, "schema: agentik.repo/1\nrole: managed\n")
        (bad_role / "CLAUDE.md").write_text("# Instructions\n", encoding="utf-8")
        os.symlink("CLAUDE.md", str(bad_role / "AGENTS.md"))
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(repo_cli.run_repo(["status", str(bad_role)], out=out, err=err, env=self.env, now=NOW), 1)

        # 3. Fail cond 2a: DECISIONS.md exists (lowercase variant)
        bad_dec_file = self.tmp / "d155-dec-file"
        _init_git_repo(bad_dec_file)
        _write_config(bad_dec_file, "schema: agentik.repo/1\nrole: content\n")
        (bad_dec_file / "CLAUDE.md").write_text("# Instructions\n", encoding="utf-8")
        (bad_dec_file / "decisions.md").write_text("# Ledger\n", encoding="utf-8")
        os.symlink("CLAUDE.md", str(bad_dec_file / "AGENTS.md"))
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(repo_cli.run_repo(["status", str(bad_dec_file)], out=out, err=err, env=self.env, now=NOW), 1)

        # 4. Fail cond 2b: decisions/ exists (uppercase variant)
        bad_dec_dir = self.tmp / "d155-dec-dir"
        _init_git_repo(bad_dec_dir)
        _write_config(bad_dec_dir, "schema: agentik.repo/1\nrole: content\n")
        (bad_dec_dir / "CLAUDE.md").write_text("# Instructions\n", encoding="utf-8")
        (bad_dec_dir / "DECISIONS").mkdir()
        os.symlink("CLAUDE.md", str(bad_dec_dir / "AGENTS.md"))
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(repo_cli.run_repo(["status", str(bad_dec_dir)], out=out, err=err, env=self.env, now=NOW), 1)

        # 5. Fail cond 3: readlink != "CLAUDE.md" (uses "./CLAUDE.md")
        bad_link_text = self.tmp / "d155-link-text"
        _init_git_repo(bad_link_text)
        _write_config(bad_link_text, "schema: agentik.repo/1\nrole: content\n")
        (bad_link_text / "CLAUDE.md").write_text("# Instructions\n", encoding="utf-8")
        os.symlink("./CLAUDE.md", str(bad_link_text / "AGENTS.md"))
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(repo_cli.run_repo(["status", str(bad_link_text)], out=out, err=err, env=self.env, now=NOW), 1)

        # 6. Fail cond 4a: CLAUDE.md is itself a symlink
        bad_chain = self.tmp / "d155-chain"
        _init_git_repo(bad_chain)
        _write_config(bad_chain, "schema: agentik.repo/1\nrole: content\n")
        (bad_chain / "REAL.md").write_text("# Real\n", encoding="utf-8")
        os.symlink("REAL.md", str(bad_chain / "CLAUDE.md"))
        os.symlink("CLAUDE.md", str(bad_chain / "AGENTS.md"))
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(repo_cli.run_repo(["status", str(bad_chain)], out=out, err=err, env=self.env, now=NOW), 1)

        # 7. Fail cond 4b: CLAUDE.md wrong case (only claude.md exists)
        bad_case = self.tmp / "d155-case"
        _init_git_repo(bad_case)
        _write_config(bad_case, "schema: agentik.repo/1\nrole: content\n")
        (bad_case / "claude.md").write_text("# Lowercase\n", encoding="utf-8")
        os.symlink("CLAUDE.md", str(bad_case / "AGENTS.md"))
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(repo_cli.run_repo(["status", str(bad_case)], out=out, err=err, env=self.env, now=NOW), 1)

        # 8. Lowercase symlink claude.md or agents.md on case-insensitive FS must fail (exit 1)
        bad_low_sym = self.tmp / "d155-low-sym"
        _init_git_repo(bad_low_sym)
        _write_config(bad_low_sym, "schema: agentik.repo/1\nrole: managed\n")
        (bad_low_sym / "REAL.md").write_text("# Real\n", encoding="utf-8")
        os.symlink("REAL.md", str(bad_low_sym / "claude.md"))
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(repo_cli.run_repo(["status", str(bad_low_sym)], out=out, err=err, env=self.env, now=NOW), 1)

        # 9. Mixed-case Decisions/ folder and absolute symlink target refused (exit 1)
        bad_mixed_dec = self.tmp / "d155-mixed-dec"
        _init_git_repo(bad_mixed_dec)
        _write_config(bad_mixed_dec, "schema: agentik.repo/1\nrole: content\n")
        (bad_mixed_dec / "CLAUDE.md").write_text("# Instructions\n", encoding="utf-8")
        (bad_mixed_dec / "Decisions").mkdir()
        os.symlink("CLAUDE.md", str(bad_mixed_dec / "AGENTS.md"))
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(repo_cli.run_repo(["status", str(bad_mixed_dec)], out=out, err=err, env=self.env, now=NOW), 1)

        # 10. Unknown git cleanliness probe never exits 0 (grades exit 3)
        with mock.patch.object(repo_cli, "_git_cleanliness", return_value=(None, None)):
            out_u, err_u = io.StringIO(), io.StringIO()
            rc_u = repo_cli.run_repo(["status", str(ok_repo)], out=out_u, err=err_u, env=self.env, now=NOW)
            self.assertEqual(rc_u, 3)
            self.assertIn("?", out_u.getvalue())


class TestR5TargetCLI(BaseI1Test):
    def _make_product(self) -> Path:
        prod = self.tmp / "demo-prod"
        _init_git_repo(prod)
        _write_config(prod, "schema: agentik.repo/1\nrole: product\n")
        return prod

    def test_target_zero_footprint_tolerates_upstream_and_fails_on_claude_augment_untracked_or_unmounted(self):
        prod = self._make_product()
        ext = self.tmp / "corp-upstream"
        # Upstream already tracks CLAUDE.md in HEAD -> tolerated!
        _init_git_repo(ext, {"src.py": "x = 1\n", "CLAUDE.md": "# Upstream doc\n"})
        before_entries = sorted(os.listdir(str(ext)))

        out, err = io.StringIO(), io.StringIO()
        rc = repo_cli.run_target(
            ["add", "corp", str(ext), "--product-repo", str(prod), "--json"],
            out=out, err=err, env=self.env,
        )
        self.assertEqual(rc, 0, err.getvalue())
        self.assertEqual(sorted(os.listdir(str(ext))), before_entries, "0 files written in external checkout")
        self.assertTrue((prod / "targets" / "corp" / "target.yaml").is_file())
        self.assertEqual(_git(ext, "status", "--porcelain"), "")

        # Status clean with HEAD-tracked upstream CLAUDE.md -> exit 0
        out_s, err_s = io.StringIO(), io.StringIO()
        self.assertEqual(
            repo_cli.run_target(["status", "corp", "--product-repo", str(prod)], out=out_s, err=err_s, env=self.env),
            0,
        )

        # Untracked suite file -> exit 1 with non-destructive porcelain remediation only
        (ext / "HANDOFF.md").write_text("# stray\n", encoding="utf-8")
        out_u, err_u = io.StringIO(), io.StringIO()
        rc_u = repo_cli.run_target(
            ["status", "corp", "--product-repo", str(prod)],
            out=out_u, err=err_u, env=self.env,
        )
        self.assertEqual(rc_u, 1)
        combined = out_u.getvalue() + err_u.getvalue()
        self.assertNotIn("rm -", combined)
        self.assertNotIn("git clean", combined)
        self.assertNotIn("git reset", combined)
        self.assertIn("git -C", combined)
        (ext / "HANDOFF.md").unlink()

        # .claude/ folder -> exit 1
        (ext / ".claude").mkdir()
        out_c, err_c = io.StringIO(), io.StringIO()
        self.assertEqual(
            repo_cli.run_target(["status", "corp", "--product-repo", str(prod)], out=out_c, err=err_c, env=self.env),
            1,
        )
        (ext / ".claude").rmdir()

        # .augment/ folder -> exit 1
        (ext / ".augment").mkdir()
        out_a, err_a = io.StringIO(), io.StringIO()
        self.assertEqual(
            repo_cli.run_target(["status", "corp", "--product-repo", str(prod)], out=out_a, err=err_a, env=self.env),
            1,
        )
        (ext / ".augment").rmdir()

        # Unmounted path -> exit 3 (add and status)
        missing_ext = self.tmp / "unmounted-volume" / "repo"
        out_m, err_m = io.StringIO(), io.StringIO()
        rc_m = repo_cli.run_target(
            ["add", "gone", str(missing_ext), "--product-repo", str(prod)],
            out=out_m, err=err_m, env=self.env,
        )
        self.assertEqual(rc_m, 3)

        # Registered target whose directory later disappears -> status exit 3 + '?'
        import shutil
        shutil.rmtree(str(ext))
        out_ms, err_ms = io.StringIO(), io.StringIO()
        rc_ms = repo_cli.run_target(
            ["status", "corp", "--product-repo", str(prod)],
            out=out_ms, err=err_ms, env=self.env,
        )
        self.assertEqual(rc_ms, 3)
        self.assertIn("?", out_ms.getvalue())


class TestR6SearchCLI(BaseI1Test):
    def test_fts5_repo_isolation_ephemeral_markdown_and_malformed_syntax_exit_2(self):
        repo_a = self.tmp / "repo-alpha"
        repo_b = self.tmp / "repo-beta"
        _init_git_repo(repo_a, {"notes.md": "# Alpha Notes\nUnique quartz token in alpha markdown.\n"})
        _init_git_repo(repo_b, {"notes.md": "# Beta Notes\nUnique quartz token in beta markdown.\n"})

        # Seed work_items & findings in both repos with shared search token "cobalt"
        conn = state_db.open(str(self.db_path), create=True)
        try:
            conn.execute(
                "INSERT INTO work_items (records_repo, key, title, level, status, imported_at) "
                "VALUES (?, 'a-1', 'Alpha cobalt parser', 'S2', 'open', ?)",
                (str(repo_a), state_db.iso(NOW)),
            )
            conn.execute(
                "INSERT INTO work_items (records_repo, key, title, level, status, imported_at) "
                "VALUES (?, 'b-1', 'Beta cobalt parser', 'S2', 'open', ?)",
                (str(repo_b), state_db.iso(NOW)),
            )
            state_db.park_finding(
                conn, records_repo=str(repo_a), identity=PARKED_BY, ext_id="n1", level="S3",
                finding="Alpha cobalt finding", now=NOW,
            )
            state_db.park_finding(
                conn, records_repo=str(repo_b), identity=PARKED_BY, ext_id="n1", level="S3",
                finding="Beta cobalt finding", now=NOW,
            )
            search_cli.index_store(conn)
        finally:
            conn.close()

        # Search scoped to repo_a: 0 cross-repo leaks from repo_b!
        out, err = io.StringIO(), io.StringIO()
        rc = search_cli.run_search(
            ["cobalt", "--repo", str(repo_a), "--db", str(self.db_path), "--json"],
            out=out, err=err, env=self.env,
        )
        self.assertEqual(rc, 0, err.getvalue())
        self.assertEqual(err.getvalue(), "")
        doc = json.loads(out.getvalue())
        self.assertTrue(doc["ok"])
        self.assertEqual(len(doc["hits"]), 2)
        for h in doc["hits"]:
            self.assertNotIn("Beta", h["title"])
            self.assertNotIn("Beta", h["snippet"])
            self.assertNotEqual(h["id"], "b-1")

        # Ephemeral Markdown scan scoped to repo_a: finds repo_a markdown, 0 leaks from repo_b
        # Also test symlink escaping repo_a is ignored
        outside_md = self.tmp / "outside-secret.md"
        outside_md.write_text("quartz secret outside repo\n", encoding="utf-8")
        os.symlink(str(outside_md), str(repo_a / "escape.md"))

        out_md, err_md = io.StringIO(), io.StringIO()
        rc_md = search_cli.run_search(
            ["quartz", "--repo", str(repo_a), "--db", str(self.db_path), "--markdown", "--json"],
            out=out_md, err=err_md, env=self.env,
        )
        self.assertEqual(rc_md, 0, err_md.getvalue())
        doc_md = json.loads(out_md.getvalue())
        self.assertTrue(doc_md["markdown_scanned"])
        self.assertEqual(len(doc_md["hits"]), 1)
        self.assertEqual(doc_md["hits"][0]["path"], "notes.md")
        self.assertIn("alpha markdown", doc_md["hits"][0]["snippet"])

        # Malformed FTS5 syntax -> exit 2 (text and JSON, 0 stderr bytes in JSON)
        for bad_q in ('"unterminated', "NEAR/", "AND OR", "cobalt ("):
            o_bad, e_bad = io.StringIO(), io.StringIO()
            rc_bad = search_cli.run_search(
                [bad_q, "--repo", str(repo_a), "--db", str(self.db_path), "--json"],
                out=o_bad, err=e_bad, env=self.env,
            )
            self.assertEqual(rc_bad, 2, msg="bad query %r should exit 2" % bad_q)
            self.assertEqual(e_bad.getvalue(), "")
            self.assertFalse(json.loads(o_bad.getvalue())["ok"])

        # Same-basename distinct repos (private/app vs public/app) must leak 0 rows, and
        # a plain search over unindexed state_db rows says so and writes nothing
        priv_same = self.tmp / "private-zone" / "shared-app"
        pub_same = self.tmp / "public-zone" / "shared-app"
        _init_git_repo(priv_same, {
            "history/rows/priv-1/row.md": (
                "# Row priv-1: classified emerald token\n\n"
                "| item | value |\n|---|---|\n| repo | shared-app |\n| level | S2 |\n| done | |\n"
            ),
        })
        _init_git_repo(pub_same, {"README.md": "# Public\n"})
        o_imp, e_imp = io.StringIO(), io.StringIO()
        self.assertEqual(
            work_cli.run_work(
                ["import-rows", str(priv_same), "--db", str(self.db_path), "--json"],
                out=o_imp, err=e_imp, env=self.env, now=NOW,
            ),
            0,
        )
        o_leak, e_leak = io.StringIO(), io.StringIO()
        rc_leak = search_cli.run_search(
            ["emerald", "--repo", str(pub_same), "--db", str(self.db_path), "--json"],
            out=o_leak, err=e_leak, env=self.env,
        )
        self.assertEqual(rc_leak, 0, e_leak.getvalue())
        self.assertEqual(json.loads(o_leak.getvalue())["hits"], [])

        # Direct state_db seed without prior index_store call: a plain search reads only and
        # says `unindexed`; `--reindex` is the one search that writes, and then finds it
        conn = state_db.open(str(self.db_path), create=True)
        try:
            state_db.park_finding(
                conn, records_repo=str(repo_b), identity=PARKED_BY, ext_id="n99", level="S3",
                finding="Beta sapphire unindexed finding", now=NOW,
            )
            docs_before = conn.execute("SELECT count(*) FROM search_docs").fetchone()[0]
        finally:
            conn.close()
        o_auto, e_auto = io.StringIO(), io.StringIO()
        rc_auto = search_cli.run_search(
            ["sapphire", "--repo", str(repo_b), "--db", str(self.db_path), "--json"],
            out=o_auto, err=e_auto, env=self.env,
        )
        self.assertEqual(rc_auto, 0, e_auto.getvalue())
        doc_auto = json.loads(o_auto.getvalue())
        self.assertEqual(doc_auto["hits"], [])
        self.assertIs(doc_auto["unindexed"], True)
        conn = state_db.open(str(self.db_path), readonly=True)
        try:
            self.assertEqual(conn.execute("SELECT count(*) FROM search_docs").fetchone()[0], docs_before)
        finally:
            conn.close()
        o_re, e_re = io.StringIO(), io.StringIO()
        rc_re = search_cli.run_search(
            ["sapphire", "--repo", str(repo_b), "--db", str(self.db_path), "--reindex", "--json"],
            out=o_re, err=e_re, env=self.env,
        )
        self.assertEqual(rc_re, 0, e_re.getvalue())
        self.assertEqual(len(json.loads(o_re.getvalue())["hits"]), 1)


if __name__ == "__main__":
    unittest.main()
