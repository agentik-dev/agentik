"""agentik_core.state_db: the machine's operational store (hq ADR 138), on temp folders only.

One process, no thread, an injected `now`, made-up rows; no test reads a real home or records
repository. Python 3.9 floor.
"""
import hashlib
import json
import os
import sqlite3
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))

from agentik_core import state_db  # noqa: E402

NOW = 1765620000.0                      # 2025-12-13T10:00:00Z
DAY = 86400.0

TABLES = {"schema_version", "work_items", "findings", "gate_jobs", "checkout_leases",
          "ask_batches", "review_artifacts", "import_runs", "import_issues", "search_docs",
          "search", "repositories", "records_names"}
FTS_SHADOWS = {"search_data", "search_idx", "search_config", "search_docsize", "search_content"}
COLUMNS = {
    "work_items": {"id", "records_repo", "key", "title", "level", "level_raw", "origin", "base",
                   "branch", "shape", "status", "done_date", "done_raw", "ruling", "has_row_file",
                   "source_path", "source_sha256", "imported_at", "closed_at"},
    "findings": {"id", "records_repo", "ext_id", "level", "area", "section", "finding",
                 "evidence", "origin", "status", "work_item_id", "source_path", "source_line",
                 "parked_at", "expires_at"},
    "gate_jobs": {"job_id", "repo_path", "head_sha", "label", "command", "state", "exit_code",
                  "started_at", "ended_at", "seconds", "log_path", "result_json",
                  "land_on_green", "caller"},
    "checkout_leases": {"checkout_path", "session_id", "purpose", "acquired_at", "expires_at"},
    "ask_batches": {"id", "nonce_sha256", "session_id", "created_at", "expires_at",
                    "consumed_at", "questions"},
    "review_artifacts": {"id", "work_item_id", "path", "sha256", "bytes", "keep_until",
                         "created_at"},
    "schema_version": {"version", "applied_at", "note"},
    "import_runs": {"id", "started_at", "finished_at", "source_root", "dry_run", "counts",
                    "kind", "records_repo", "repo_id"},
    "repositories": {"id", "identity", "kind", "first_seen_at"},
    "records_names": {"name", "repo_id", "held", "held_detail", "bound_at"},
    "import_issues": {"id", "run_id", "kind", "path", "detail"},
    "search_docs": {"id", "kind", "ref_id"},
}


def iso(t):
    import time
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.db = self.tmp / "state.db"
        self.conns = []
        # `import_hq` reads the root's repository with git: no real home is read.
        patcher = mock.patch.dict(os.environ, {"HOME": str(self.tmp), "GIT_CONFIG_NOSYSTEM": "1",
                                               "XDG_CONFIG_HOME": str(self.tmp / ".config")})
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        for c in self.conns:
            try:
                c.close()
            except sqlite3.Error:
                pass
        self._tmp.cleanup()

    def open(self, **kw):
        c = state_db.open(str(self.db), **kw)
        self.conns.append(c)
        return c


# ---- R1: open --------------------------------------------------------------------------------

class TestOpen(Base):
    def test_r1_pragmas_on_every_connection(self):
        c = self.open()
        self.assertEqual(c.execute("PRAGMA journal_mode").fetchone()[0], "wal")
        self.assertEqual(c.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        self.assertEqual(c.execute("PRAGMA busy_timeout").fetchone()[0], 1500)

    def test_r1_creates_each_version_once(self):
        self.open().close()
        c = self.open()
        rows = c.execute("SELECT version FROM schema_version").fetchall()
        self.assertEqual(rows, [(1,), (2,), (3,)])
        self.assertEqual(state_db.SCHEMA_VERSION, 3)

    def test_r1_schema_in_one_transaction(self):
        """A statement that fails part-way leaves no table: the version is made in one
        BEGIN IMMEDIATE, never statement by statement."""
        saved = state_db._V1
        state_db._V1 = saved + ("CREATE TABLE broken (",)
        try:
            with self.assertRaises(sqlite3.Error):
                self.open()
        finally:
            state_db._V1 = saved
        c = sqlite3.connect(str(self.db))
        try:
            names = [r[0] for r in c.execute("SELECT name FROM sqlite_master")]
        finally:
            c.close()
        self.assertEqual(names, [])

    def test_r1_too_new_raises(self):
        c = self.open()
        c.execute("INSERT INTO schema_version (version, applied_at, note) VALUES (4, 'x', 'y')")
        c.close()
        with self.assertRaises(state_db.TooNew):
            self.open()
        with self.assertRaises(state_db.TooNew):
            self.open(readonly=True)
        self.assertTrue(issubclass(state_db.TooNew, state_db.StateError))

    def test_r1_readonly_never_migrates_and_refuses_writes(self):
        sqlite3.connect(str(self.db)).close()              # an empty file: version 0
        c = self.open(readonly=True)
        names = [r[0] for r in c.execute("SELECT name FROM sqlite_master")]
        self.assertEqual(names, [])
        c.close()
        self.open().close()
        c = self.open(readonly=True)
        self.assertEqual(c.execute("SELECT max(version) FROM schema_version").fetchone()[0], 3)
        self.assertEqual(c.execute("PRAGMA busy_timeout").fetchone()[0], 1500)
        with self.assertRaises(sqlite3.OperationalError):
            c.execute("INSERT INTO import_runs (started_at, source_root, dry_run) "
                      "VALUES ('x', 'y', 0)")

    def test_r1_readonly_of_an_absent_file_creates_nothing(self):
        with self.assertRaises(state_db.Unavailable):
            self.open(readonly=True)
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_r1_old_sqlite_refused_with_its_reason(self):
        with self.assertRaises(state_db.Unavailable) as cm:
            self.open(probe=lambda: ((3, 53, 9), True))
        self.assertIn("3.53.9", cm.exception.reason)
        self.assertIn("3.54.0", cm.exception.reason)
        self.assertFalse(self.db.exists())

    def test_r1_no_fts5_refused(self):
        with self.assertRaises(state_db.Unavailable) as cm:
            self.open(probe=lambda: ((3, 54, 0), False))
        self.assertIn("FTS5", cm.exception.reason)
        self.assertFalse(self.db.exists())

    def test_r1_default_probe_reads_this_sqlite(self):
        version, fts5 = state_db.probe()
        self.assertEqual(version, sqlite3.sqlite_version_info)
        self.assertIsInstance(fts5, bool)

    def test_r1_no_folder_is_created(self):
        deep = self.tmp / "absent" / "state.db"
        with self.assertRaises(state_db.Unavailable):
            state_db.open(str(deep))
        self.assertFalse((self.tmp / "absent").exists())


# ---- R2: version 1's tables -------------------------------------------------------------------

class TestSchema(Base):
    def test_r2_the_owners_tables_and_no_other(self):
        c = self.open()
        names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertEqual(names - FTS_SHADOWS, TABLES)

    def test_r2_columns(self):
        c = self.open()
        for table, want in COLUMNS.items():
            got = {r[1] for r in c.execute("PRAGMA table_info(%s)" % table)}
            self.assertTrue(want <= got, "%s lacks %s" % (table, sorted(want - got)))

    def test_r2_records_repo_is_text(self):
        c = self.open()
        for table in ("work_items", "findings"):
            types = {r[1]: r[2] for r in c.execute("PRAGMA table_info(%s)" % table)}
            self.assertEqual(types["records_repo"], "TEXT", table)

    def test_r2_search_is_contentless_fts5(self):
        c = self.open()
        sql = c.execute("SELECT sql FROM sqlite_master WHERE name = 'search'").fetchone()[0]
        self.assertIn("fts5", sql.lower())
        c.execute("INSERT INTO search (rowid, title, body) VALUES (7, 'made up', 'a body')")
        row = c.execute("SELECT rowid, title FROM search WHERE search MATCH 'body'").fetchone()
        self.assertEqual(row, (7, None))


# ---- R3: findings -----------------------------------------------------------------------------

class TestFindings(Base):
    def park(self, c, ext_id, level, now=NOW):
        return state_db.park_finding(c, records_repo="made-up-hq", ext_id=ext_id, level=level,
                                     identity=state_db.Identity("/made-up/hq", "folder"),
                                     finding="a made-up finding", now=now)

    def test_r3_s4_alone_expires_30_days_on(self):
        c = self.open()
        self.park(c, "n1", "S4")
        self.park(c, "n2", "S3")
        rows = dict(c.execute("SELECT ext_id, expires_at FROM findings").fetchall())
        self.assertEqual(rows["n1"], iso(NOW + 30 * DAY))
        self.assertIsNone(rows["n2"])
        parked = c.execute("SELECT parked_at FROM findings WHERE ext_id = 'n1'").fetchone()[0]
        self.assertEqual(parked, iso(NOW))

    def test_r3_expire_marks_and_keeps(self):
        c = self.open()
        a = self.park(c, "n1", "S4")
        self.park(c, "n2", "S4", now=NOW + 10 * DAY)
        self.park(c, "n3", "S3")
        self.assertEqual(state_db.expire_findings(c, NOW + 29 * DAY), [])
        self.assertEqual(state_db.expire_findings(c, NOW + 30 * DAY), [a])
        self.assertEqual(state_db.expire_findings(c, NOW + 30 * DAY), [])
        status = dict(c.execute("SELECT ext_id, status FROM findings").fetchall())
        self.assertEqual(status, {"n1": "expired", "n2": "parked", "n3": "parked"})
        self.assertEqual(c.execute("SELECT count(*) FROM findings").fetchone()[0], 3)


# ---- R4: gate jobs, written twice ------------------------------------------------------------

def result(gid="20251213-100000-4242", rc=0, cut=None):
    """A result.json as the session's gate writes it (made-up values)."""
    return {"id": gid, "repo": "/made/up/repo", "command": ["make", "check"], "exit": rc,
            "started": NOW, "ended": NOW + 61.5, "seconds": 61.5, "log": "/made/up/log",
            "caller": "made-up-session", "cut": cut, "head": "a" * 40, "key": None,
            "make_env": {}, "label": "made-up-row"}


class TestGate(Base):
    def test_r4_file_then_row(self):
        c = self.open()
        d = self.tmp / "gate" / "j1"
        d.mkdir(parents=True)
        p = d / "result.json"
        state_db.record_gate_result(c, result(), str(p))
        self.assertEqual(json.loads(p.read_text()), result())
        self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
        self.assertEqual(os.listdir(str(d)), ["result.json"])
        row = c.execute("SELECT job_id, repo_path, head_sha, label, command, state, exit_code, "
                        "started_at, ended_at, seconds, log_path, result_json, caller "
                        "FROM gate_jobs").fetchall()
        self.assertEqual(row, [("20251213-100000-4242", "/made/up/repo", "a" * 40,
                                "made-up-row", '["make", "check"]', "exit", 0, iso(NOW),
                                iso(NOW + 61.5), 61.5, "/made/up/log", str(p),
                                "made-up-session")])

    def test_r4_cut_state(self):
        c = self.open()
        p = self.tmp / "result.json"
        state_db.record_gate_result(c, result(rc=125, cut="died"), str(p))
        self.assertEqual(c.execute("SELECT state, exit_code FROM gate_jobs").fetchone(),
                         ("cut", 125))

    def test_r4_database_failure_raises_after_the_file(self):
        c = self.open()
        c.execute("DROP TABLE gate_jobs")
        p = self.tmp / "result.json"
        with self.assertRaises(sqlite3.Error):
            state_db.record_gate_result(c, result(), str(p))
        self.assertEqual(json.loads(p.read_text())["id"], "20251213-100000-4242")

    def test_r4_import_results_twice_one_row_and_issues(self):
        c = self.open()
        root = self.tmp / "gate"
        for gid in ("20251213-100000-1", "20251213-100000-2"):
            (root / gid).mkdir(parents=True)
            (root / gid / "result.json").write_text(json.dumps(result(gid)))
        (root / "20251213-100000-3").mkdir()
        (root / "20251213-100000-3" / "result.json").write_text("{not json")
        (root / "20251213-100000-4").mkdir()                   # queued: no result yet
        self.assertEqual(state_db.import_results(c, str(root), now=NOW), 2)
        self.assertEqual(state_db.import_results(c, str(root), now=NOW), 2)
        self.assertEqual(c.execute("SELECT count(*) FROM gate_jobs").fetchone()[0], 2)
        issues = c.execute("SELECT kind, path FROM import_issues").fetchall()
        bad = str(root / "20251213-100000-3" / "result.json")
        self.assertEqual([p for _k, p in issues], [bad, bad])

    def test_r10_one_bad_number_never_rolls_back_the_others(self):
        good_id = "20251213-100000-1"
        cases = {"infinity": '"started": Infinity', "nan": '"started": NaN',
                 "1e300": '"started": 1e300', "exit_beyond_64_bits":
                 '"exit": 99999999999999999999999'}
        for name, member in cases.items():
            with self.subTest(name):
                root = self.tmp / ("gate-" + name)
                (root / good_id).mkdir(parents=True)
                (root / good_id / "result.json").write_text(json.dumps(result(good_id)))
                (root / "20251213-100000-2").mkdir()
                bad = root / "20251213-100000-2" / "result.json"
                bad.write_text('{"id": "20251213-100000-2", %s}' % member)
                c = state_db.open(str(self.tmp / ("state-%s.db" % name)))
                self.conns.append(c)
                try:
                    n = state_db.import_results(c, str(root), now=NOW)
                except Exception as err:            # noqa: BLE001 - the red run's reason
                    self.fail("import_results raised %r" % err)
                self.assertEqual(n, 1)
                self.assertEqual(c.execute("SELECT job_id FROM gate_jobs").fetchall(),
                                 [(good_id,)])
                issues = c.execute("SELECT path, detail FROM import_issues").fetchall()
                self.assertEqual([p for p, _d in issues], [str(bad)])
                self.assertTrue(issues[0][1])

    def test_r13_a_deep_file_is_its_own_issue_line(self):
        good_id = "20251213-100000-1"
        root = self.tmp / "gate"
        (root / good_id).mkdir(parents=True)
        (root / good_id / "result.json").write_text(json.dumps(result(good_id)))
        (root / "20251213-100000-2").mkdir()
        bad = root / "20251213-100000-2" / "result.json"
        depth = 30000                                   # past C recursion & MAX_JSON_DEPTH, <= 64 KiB
        bad.write_text('{"id": "20251213-100000-2", "a": %s%s}' % ("[" * depth, "]" * depth))
        c = self.open()
        try:
            n = state_db.import_results(c, str(root), now=NOW)
        except BaseException as err:                    # noqa: BLE001 - the red run's reason
            self.fail("import_results raised %r" % err)
        self.assertEqual(n, 1)
        self.assertEqual(c.execute("SELECT job_id FROM gate_jobs").fetchall(), [(good_id,)])
        issues = c.execute("SELECT path, detail FROM import_issues").fetchall()
        self.assertEqual([p for p, _d in issues], [str(bad)])
        self.assertTrue(issues[0][1].startswith("RecursionError"), issues[0][1])
        self.assertEqual(c.execute("SELECT count(*) FROM import_runs WHERE finished_at "
                                   "IS NOT NULL").fetchone()[0], 1)

    def test_r13_the_depth_bound_is_the_same_on_every_3x(self):
        """A result nested 64 or 256 deep imports; 257 deep is a RecursionError issue line."""
        for depth, imported in ((64, True), (state_db.MAX_JSON_DEPTH, True),
                                (state_db.MAX_JSON_DEPTH + 1, False)):
            with self.subTest(depth=depth):
                job_id = "20251213-100000-%d" % depth
                root = self.tmp / ("gate-%d" % depth)
                (root / job_id).mkdir(parents=True)
                body = json.dumps(result(job_id))
                inner = depth - 1                       # the result object is one level itself
                (root / job_id / "result.json").write_text(
                    body[:-1] + ', "s": "]]]\\"}}", "a": %s%s}' % ("[" * inner, "]" * inner))
                c = state_db.open(str(self.tmp / ("state-%d.db" % depth)))
                self.conns.append(c)
                n = state_db.import_results(c, str(root), now=NOW)
                issues = c.execute("SELECT path, detail FROM import_issues").fetchall()
                if imported:
                    self.assertEqual(n, 1)
                    self.assertEqual(issues, [])
                else:
                    self.assertEqual(n, 0)
                    self.assertEqual(len(issues), 1)
                    self.assertTrue(issues[0][1].startswith("RecursionError"), issues[0][1])

    def test_r13_an_error_of_the_store_still_ends_the_run(self):
        root = self.tmp / "gate"
        (root / "20251213-100000-1").mkdir(parents=True)
        (root / "20251213-100000-1" / "result.json").write_text(
            json.dumps(result("20251213-100000-1")))
        c = self.open()
        c.execute("DROP TABLE gate_jobs")
        with self.assertRaises(sqlite3.OperationalError):
            state_db.import_results(c, str(root), now=NOW)
        self.assertEqual(c.execute("SELECT count(*) FROM import_runs").fetchone()[0], 0)
        self.assertEqual(c.execute("SELECT count(*) FROM import_issues").fetchone()[0], 0)


    def test_r5_bounded_read_at_65536_bytes_without_json_loads(self):
        c = self.open()
        exact_root = self.tmp / "gate-exact"
        (exact_root / "20251213-100000-1").mkdir(parents=True)
        base_doc = result("20251213-100000-1")
        base_doc["label"] = ""
        overhead = len(json.dumps(base_doc).encode("utf-8"))
        base_doc["label"] = "x" * (65536 - overhead)
        exact_bytes = json.dumps(base_doc).encode("utf-8")
        self.assertEqual(len(exact_bytes), 65536)
        (exact_root / "20251213-100000-1" / "result.json").write_bytes(exact_bytes)
        self.assertEqual(state_db.import_results(c, str(exact_root), now=NOW), 1)
        self.assertEqual(c.execute("SELECT count(*) FROM import_issues").fetchone()[0], 0)

        over_root = self.tmp / "gate-over"
        (over_root / "20251213-100000-2").mkdir(parents=True)
        base_doc["label"] = "x" * (65537 - overhead)
        over_bytes = json.dumps(base_doc).encode("utf-8")
        self.assertEqual(len(over_bytes), 65537)
        over_path = over_root / "20251213-100000-2" / "result.json"
        over_path.write_bytes(over_bytes)
        c2 = state_db.open(str(self.tmp / "state-over.db"))
        self.conns.append(c2)
        loads_calls = []
        with mock.patch.object(state_db.json, "loads", side_effect=loads_calls.append):
            self.assertEqual(state_db.import_results(c2, str(over_root), now=NOW), 0)
        self.assertEqual(loads_calls, [])
        issues = c2.execute("SELECT kind, path, detail FROM import_issues").fetchall()
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0][0], "gate: unreadable result.json")
        self.assertEqual(issues[0][1], str(over_path))
        self.assertIn("65536", issues[0][2])

        # A huge file is read only up to 65,537 bytes, never whole.
        huge_root = self.tmp / "gate-huge"
        (huge_root / "20251213-100000-3").mkdir(parents=True)
        huge_path = huge_root / "20251213-100000-3" / "result.json"
        huge_path.write_bytes(b'{"id":"x","label":"' + (b"y" * 200000) + b'"}')
        read_sizes = []
        real_open = open

        def tracking_open(file, *args, **kw):
            fh = real_open(file, *args, **kw)
            if str(file) == str(huge_path):
                real_read = fh.read

                def tracked_read(n=-1):
                    data = real_read(n)
                    read_sizes.append((n, len(data)))
                    return data

                fh.read = tracked_read
            return fh

        with mock.patch("builtins.open", side_effect=tracking_open):
            self.assertEqual(state_db.import_results(c2, str(huge_root), now=NOW), 0)
        self.assertEqual(read_sizes, [(65537, 65537)])

    def test_r5_when_checks_finite_and_years_1_to_9999_without_overflow(self):
        self.assertEqual(
            state_db._ROW_REFUSED,
            (sqlite3.IntegrityError, sqlite3.DataError, sqlite3.InterfaceError,
             OverflowError, ValueError, TypeError),
        )
        self.assertEqual(state_db._when(-62135596800), "0001-01-01T00:00:00Z")
        self.assertEqual(state_db._when(253402300799), "9999-12-31T23:59:59Z")
        for bad in (-62135596801, 253402300800, -62135596800.1, float("inf"), float("-inf"),
                    float("nan"), 1e300, 10 ** 400, -(10 ** 400)):
            with self.subTest(bad=bad):
                try:
                    got = state_db._when(bad)
                except ValueError:
                    continue
                except OverflowError as err:
                    self.fail("_when(%r) raised OverflowError instead of ValueError: %s"
                              % (bad, err))
                self.fail("_when(%r) returned %r instead of raising ValueError" % (bad, got))

        c = self.open()
        root = self.tmp / "gate-bounds"
        (root / "20251213-100000-good").mkdir(parents=True)
        good_doc = dict(result("20251213-100000-good"),
                        started=-62135596800, ended=253402300799)
        (root / "20251213-100000-good" / "result.json").write_text(json.dumps(good_doc))
        for idx, raw_t in enumerate(("-62135596801", "253402300800", "1" + "0" * 350)):
            jid = "20251213-100000-bad%d" % idx
            (root / jid).mkdir(parents=True)
            (root / jid / "result.json").write_text(
                '{"id": "%s", "started": %s}' % (jid, raw_t))
        self.assertEqual(state_db.import_results(c, str(root), now=NOW), 1)
        row = c.execute("SELECT started_at, ended_at FROM gate_jobs").fetchone()
        self.assertEqual(row, ("0001-01-01T00:00:00Z", "9999-12-31T23:59:59Z"))
        details = [r[0] for r in c.execute("SELECT detail FROM import_issues ORDER BY id")]
        self.assertEqual(len(details), 3)
        for d in details:
            self.assertTrue(d.startswith("ValueError:"), d)

    def test_r5_programming_error_propagates_and_rolls_back(self):
        root = self.tmp / "gate-rollback"
        for gid in ("20251213-100000-1", "20251213-100000-2"):
            (root / gid).mkdir(parents=True)
            (root / gid / "result.json").write_text(json.dumps(result(gid)))
        real_gate_row = state_db._gate_row
        calls = []

        def boom_on_second(data, p):
            calls.append(p)
            if len(calls) == 2:
                raise KeyError("simulated conversion bug")
            return real_gate_row(data, p)

        c = self.open()
        with mock.patch.object(state_db, "_gate_row", side_effect=boom_on_second):
            with self.assertRaises(KeyError):
                state_db.import_results(c, str(root), now=NOW)
        self.assertEqual(len(calls), 2)
        self.assertEqual(c.execute("SELECT count(*) FROM gate_jobs").fetchone()[0], 0)
        self.assertEqual(c.execute("SELECT count(*) FROM import_runs").fetchone()[0], 0)
        self.assertEqual(c.execute("SELECT count(*) FROM import_issues").fetchone()[0], 0)

        for err_cls in (TypeError, AttributeError):
            with self.subTest(err=err_cls.__name__):
                with mock.patch.object(state_db.json, "loads", side_effect=err_cls("bug")):
                    with self.assertRaises(err_cls):
                        state_db.import_results(c, str(root), now=NOW)
                self.assertEqual(c.execute("SELECT count(*) FROM import_runs").fetchone()[0], 0)

    def test_r5_unterminated_escaped_quotes_scan_linearly(self):
        import time
        c = self.open()
        root = self.tmp / "gate-redos"
        for idx, suffix in enumerate((b"", b"\\", b"\n")):
            d = root / ("20251213-100000-r%d" % idx)
            d.mkdir(parents=True)
            (d / "result.json").write_bytes(b'"' + b'\\"' * 32000 + suffix)
        t0 = time.monotonic()
        self.assertEqual(state_db.import_results(c, str(root), now=NOW), 0)
        self.assertLess(time.monotonic() - t0, 0.5)
        self.assertEqual(c.execute("SELECT count(*) FROM import_issues").fetchone()[0], 3)


# ---- R10 for `exit` and `seconds`: a value the store cannot hold as the gate means it ----------

GOOD_A, BAD, GOOD_B = "20251213-100000-0001", "20251213-100000-0002", "20251213-100000-0003"
SPAN = 253402300800 - -62135596800          # the clock's span, TIME_MAX - TIME_MIN
ABSENT = object()

# `exit` as the file spells it: refused (each an issue line), kept (state `exit`), or no exit.
EXIT_REFUSED = {
    "Infinity": "float", "-Infinity": "float", "NaN": "float", "1e300": "float",
    "1e400": "float", "1.5": "float", "0.0": "float", "1e2": "float", "true": "bool",
    "false": "bool", '"0"': "str", "[]": "list", "{}": "dict",
    "9223372036854775808": "int", "18446744073709551616": "int",
    "-9223372036854775809": "int", "9" * 1000: "int"}
EXIT_KEPT = {"0": 0, "1": 1, "-15": -15, "9223372036854775807": 2 ** 63 - 1,
             "-9223372036854775808": -2 ** 63}
EXIT_LOST = ("null", ABSENT)

# `seconds` as the file spells it: refused, kept with the stored value, or stored NULL.
SECONDS_REFUSED = {
    "Infinity": "float", "-Infinity": "float", "NaN": "float", "1e300": "float",
    "1e400": "float", "9223372036854775807": "int", "9223372036854775808": "int",
    "-18446744073709551616": "int", str(SPAN + 1): "int", "%.1f" % (SPAN + 1): "float"}
SECONDS_KEPT = {"1.5": 1.5, "0.0": 0.0, "0": 0, "61.5": 61.5, "-3.5": -3.5,
                str(SPAN): SPAN, str(-SPAN): -SPAN}
SECONDS_NULL = ("null", ABSENT, "true", "false", '"0"', "[]", "{}")


def result_bytes(gid, field, token):
    """`result(gid)` as json.dumps writes it, with `field`'s value replaced by the raw `token`
    (or the key dropped, for `ABSENT`): the bytes the importer reads."""
    doc = result(gid)
    if token is ABSENT:
        del doc[field]
        return json.dumps(doc)
    marker = "__%s_token__" % field
    doc[field] = marker
    body = json.dumps(doc)
    assert body.count('"%s"' % marker) == 1
    return body.replace('"%s"' % marker, token)


class TestResultValues(Base):
    def store(self, name):
        c = state_db.open(str(self.tmp / ("state-%s.db" % name)))
        self.conns.append(c)
        return c

    def folder(self, name, field, token):
        """Jobs GOOD_A and GOOD_B good, BAD with `field` spelt `token`; BAD's path."""
        root = self.tmp / ("gate-%s" % name)
        for gid in (GOOD_A, GOOD_B):
            (root / gid).mkdir(parents=True)
            (root / gid / "result.json").write_text(json.dumps(result(gid)))
        (root / BAD).mkdir()
        bad = root / BAD / "result.json"
        bad.write_text(result_bytes(BAD, field, token))
        return root, bad

    def import_once(self, c, root):
        try:
            return state_db.import_results(c, str(root), now=NOW)
        except Exception as err:                    # noqa: BLE001 - the red run's reason
            self.fail("import_results raised %r" % err)

    def assert_refused(self, field, cases):
        for i, (token, type_name) in enumerate(cases.items()):
            with self.subTest(field=field, token=token[:40]):
                c = self.store("%s-r%d" % (field, i))
                root, bad = self.folder("%s-r%d" % (field, i), field, token)
                self.assertEqual(self.import_once(c, root), 2)
                self.assertEqual(c.execute("SELECT job_id, state FROM gate_jobs ORDER BY job_id")
                                 .fetchall(), [(GOOD_A, "exit"), (GOOD_B, "exit")])
                issues = c.execute("SELECT kind, path, detail FROM import_issues").fetchall()
                self.assertEqual([(k, p) for k, p, _d in issues],
                                 [("gate: unreadable result.json", str(bad))])
                detail = issues[0][2]
                self.assertTrue(detail.startswith("ValueError"), detail)
                self.assertIn(field, detail)
                self.assertIn(type_name, detail)
                self.assertLessEqual(len(detail), 200)

    def kept_row(self, field, token, name):
        c = self.store(name)
        root, _bad = self.folder(name, field, token)
        self.assertEqual(self.import_once(c, root), 3)
        self.assertEqual(c.execute("SELECT count(*) FROM import_issues").fetchone()[0], 0)
        return c.execute("SELECT state, exit_code, seconds FROM gate_jobs WHERE job_id = ?",
                         (BAD,)).fetchone()

    # R1
    def test_r1_exit_refused_unless_a_64_bit_integer(self):
        self.assert_refused("exit", EXIT_REFUSED)

    def test_r1_exit_kept_as_a_64_bit_integer(self):
        for i, (token, rc) in enumerate(EXIT_KEPT.items()):
            with self.subTest(token=token):
                state, exit_code, _s = self.kept_row("exit", token, "exit-k%d" % i)
                self.assertEqual((state, exit_code), ("exit", rc))

    def test_r1_exit_null_or_absent_is_lost(self):
        for i, token in enumerate(EXIT_LOST):
            with self.subTest(token="absent" if token is ABSENT else token):
                state, exit_code, _s = self.kept_row("exit", token, "exit-l%d" % i)
                self.assertEqual((state, exit_code), ("lost", None))

    # R2
    def test_r2_seconds_refused_unless_finite_inside_the_span(self):
        self.assert_refused("seconds", SECONDS_REFUSED)

    def test_r2_seconds_kept_inside_the_span(self):
        for i, (token, s) in enumerate(SECONDS_KEPT.items()):
            with self.subTest(token=token):
                state, _rc, seconds = self.kept_row("seconds", token, "sec-k%d" % i)
                self.assertEqual(state, "exit")
                self.assertEqual(seconds, s)

    def test_r2_seconds_no_number_is_null(self):
        for i, token in enumerate(SECONDS_NULL):
            with self.subTest(token="absent" if token is ABSENT else token):
                state, _rc, seconds = self.kept_row("seconds", token, "sec-n%d" % i)
                self.assertEqual((state, seconds), ("exit", None))

    # R3
    def run_twice(self, token):
        c = self.store("r3-" + token)
        root, bad = self.folder("r3-" + token, "exit", token)
        self.assertEqual(self.import_once(c, root), 2)
        rows = c.execute("SELECT * FROM gate_jobs ORDER BY job_id").fetchall()
        self.assertEqual([r[0] for r in rows], [GOOD_A, GOOD_B])
        self.assertEqual(c.execute("SELECT path FROM import_issues").fetchall(), [(str(bad),)])
        self.assertEqual(self.import_once(c, root), 2)
        self.assertEqual(c.execute("SELECT * FROM gate_jobs ORDER BY job_id").fetchall(), rows)
        runs = [r[0] for r in c.execute("SELECT id FROM import_runs WHERE finished_at IS NOT NULL "
                                        "ORDER BY id")]
        self.assertEqual(len(runs), 2)
        self.assertEqual(c.execute("SELECT path FROM import_issues WHERE run_id = ?",
                                   (runs[1],)).fetchall(), [(str(bad),)])
        self.assertEqual(c.execute("SELECT count(*) FROM import_issues").fetchone()[0], 2)
        return c

    def test_r3_one_refused_file_one_line_per_run(self):
        for token in ("Infinity", "NaN", "1e300"):
            with self.subTest(token=token):
                self.run_twice(token)

    # R4
    def test_r4a_no_lost_row_for_a_refused_file(self):
        for token in ("Infinity", "NaN", "1e300"):
            with self.subTest(token=token):
                c = self.run_twice(token)
                self.assertEqual(c.execute("SELECT count(*) FROM gate_jobs WHERE state = 'lost'")
                                 .fetchone()[0], 0)

    def test_r4b_a_row_stands_when_its_file_is_later_refused(self):
        c = self.store("r4b")
        root, bad = self.folder("r4b", "exit", "0")
        self.assertEqual(self.import_once(c, root), 3)
        before = c.execute("SELECT * FROM gate_jobs ORDER BY job_id").fetchall()
        self.assertEqual(c.execute("SELECT state, exit_code FROM gate_jobs WHERE job_id = ?",
                                   (BAD,)).fetchone(), ("exit", 0))
        bad.write_text(result_bytes(BAD, "exit", "NaN"))
        self.assertEqual(self.import_once(c, root), 2)
        self.assertEqual(c.execute("SELECT * FROM gate_jobs ORDER BY job_id").fetchall(), before)
        runs = [r[0] for r in c.execute("SELECT id FROM import_runs ORDER BY id")]
        self.assertEqual(c.execute("SELECT run_id, path FROM import_issues").fetchall(),
                         [(runs[1], str(bad))])

    def test_r4c_record_gate_result_refuses_before_it_writes(self):
        for name, field, value in (("exit-inf", "exit", float("inf")),
                                   ("seconds-nan", "seconds", float("nan"))):
            with self.subTest(name):
                c = self.store("r4c-" + name)
                d = self.tmp / ("gate-r4c-" + name) / BAD
                d.mkdir(parents=True)
                doc = result(BAD)
                doc[field] = value
                with self.assertRaises(ValueError) as cm:
                    state_db.record_gate_result(c, doc, str(d / "result.json"))
                self.assertIn(field, str(cm.exception))
                self.assertEqual(os.listdir(str(d)), [])
                self.assertEqual(c.execute("SELECT count(*) FROM gate_jobs").fetchone()[0], 0)


# ---- R5: leases, asks, review artifacts -------------------------------------------------------

# ---- What a check covered (row s2-work-cutover, brief 7: V1 to V6) ----------------------------

COVERAGE = ("base_tree", "head_tree", "selection_reason", "completed_components")
WHOLE = {"base_tree": "b" * 40, "head_tree": "c" * 40, "selection_reason": "over main's newest",
         "completed_components": ["commons", "session"]}
STORED = ("b" * 40, "c" * 40, "over main's newest", '["commons", "session"]')
NONE = (None,) * 4
UNKEPT = "gate: what the check covered is not kept"


def lacking(*keys):
    return {k: v for k, v in WHOLE.items() if k not in keys}


class TestCoverage(Base):
    """Each result is stored both ways: by the import of its file, and by the gate's own write."""

    WRONG = {
        "no base": lacking("base_tree"), "no head": lacking("head_tree"),
        "no reason": lacking("selection_reason"), "no list": lacking("completed_components"),
        "one alone": {"head_tree": "c" * 40}, "a null base alone": {"base_tree": None},
        "four nulls": dict.fromkeys(COVERAGE),
        "a head of null": dict(WHOLE, head_tree=None),
        "a head of 39": dict(WHOLE, head_tree="c" * 39),
        "a head of capitals": dict(WHOLE, head_tree="C" * 40),
        "a head and a line end": dict(WHOLE, head_tree="c" * 40 + "\n"),
        "an empty base": dict(WHOLE, base_tree=""),
        "a base of a name": dict(WHOLE, base_tree="main"),
        "a base of false": dict(WHOLE, base_tree=False),
        "a reason of null": dict(WHOLE, selection_reason=None),
        "a reason of a list": dict(WHOLE, selection_reason=["x"]),
        "a list of null": dict(WHOLE, completed_components=None),
        "a list of one text": dict(WHOLE, completed_components="commons"),
        "a list with a number": dict(WHOLE, completed_components=["commons", 1]),
        "a list of lists": dict(WHOLE, completed_components=[["commons"]]),
        "a reason no UTF-8 holds": dict(WHOLE, selection_reason="x\ud800"),
        "a name no UTF-8 holds": dict(WHOLE, completed_components=["commons", "x\udc80"]),
        "a name with a NUL": dict(WHOLE, completed_components=["com\0mons"]),
    }

    def stores(self, more, gid=None):
        """(how, the store, the result's path) for a result that holds `more` too."""
        gid = gid or result()["id"]
        doc = dict(result(gid), **more)
        n = len(self.conns)
        for how in ("import", "record"):
            c = state_db.open(str(self.tmp / ("%d-%s.db" % (n, how))))
            self.conns.append(c)
            path = self.tmp / ("%d-%s" % (n, how)) / gid / "result.json"
            path.parent.mkdir(parents=True)
            if how == "import":
                path.write_text(json.dumps(doc))
                self.assertEqual(state_db.import_results(c, str(path.parents[1]), now=NOW), 1)
            else:
                state_db.record_gate_result(c, doc, str(path))
                self.assertEqual(json.loads(path.read_text()), doc)
            yield how, c, path

    def four(self, c):
        return c.execute("SELECT %s FROM gate_jobs" % ", ".join(COVERAGE)).fetchone()

    def issues(self, c):
        return c.execute("SELECT kind, path, detail FROM import_issues ORDER BY id").fetchall()

    def test_v2_the_four_of_a_whole_record(self):
        cases = {"whole": (WHOLE, STORED),
                 "64 digits": (dict(WHOLE, base_tree="b" * 64, head_tree="c" * 64),
                               ("b" * 64, "c" * 64) + STORED[2:]),
                 "nothing completed": (dict(WHOLE, completed_components=[]), STORED[:3] + ("[]",)),
                 "every component selected": (dict(WHOLE, base_tree=None), (None,) + STORED[1:])}
        for name, (more, want) in cases.items():
            for how, c, _path in self.stores(more):
                with self.subTest(name, how=how):
                    self.assertEqual(self.four(c), want)
                    self.assertEqual(self.issues(c), [])
                    self.assertIsNotNone(c.execute("SELECT head_tree FROM gate_jobs").fetchone()[0])

    def test_v2_a_result_from_before_them_is_four_nulls_and_no_issue(self):
        for how, c, _path in self.stores({}):
            with self.subTest(how=how):
                self.assertEqual(self.four(c), NONE)
                self.assertEqual(self.issues(c), [])
                self.assertEqual(c.execute("SELECT count(*) FROM import_runs").fetchone()[0],
                                 1 if how == "import" else 0)

    def test_v3_a_partial_or_wrong_record_is_four_nulls_and_one_issue(self):
        others = "SELECT job_id, repo_path, head_sha, label, command, state, exit_code, " \
                 "started_at, ended_at, seconds, log_path, caller FROM gate_jobs"
        want = ("20251213-100000-4242", "/made/up/repo", "a" * 40, "made-up-row",
                '["make", "check"]', "exit", 0, iso(NOW), iso(NOW + 61.5), 61.5, "/made/up/log",
                "made-up-session")
        for name, more in self.WRONG.items():
            for how, c, path in self.stores(more):
                with self.subTest(name, how=how):
                    self.assertEqual(self.four(c), NONE)
                    self.assertEqual(c.execute(others).fetchall(), [want])
                    issues = self.issues(c)
                    self.assertEqual([i[:2] for i in issues], [(UNKEPT, str(path))])
                    self.assertTrue(issues[0][2].startswith("20251213-100000-4242: "), issues)
                    self.assertLessEqual(len(issues[0][2]), 200)
                    self.assertEqual(c.execute("SELECT kind, counts FROM import_runs").fetchall(),
                                     [("results", '{"gate_jobs": 1}')])

    def test_v5_the_file_is_the_record(self):
        c = self.open()
        root = self.tmp / "gate"
        for gid, more in (("j1", WHOLE), ("j2", dict(WHOLE, base_tree=None)), ("j3", {})):
            (root / gid).mkdir(parents=True)
            (root / gid / "result.json").write_text(json.dumps(dict(result(gid), **more)))

        def read(gid, more=None):
            if more is not None:
                (root / gid / "result.json").write_text(json.dumps(dict(result(gid), **more)))
            self.assertEqual(state_db.import_results(c, str(root), now=NOW), 3)
            return c.execute("SELECT * FROM gate_jobs ORDER BY job_id").fetchall(), c.execute(
                "SELECT %s FROM gate_jobs WHERE job_id = ?" % ", ".join(COVERAGE),
                (gid,)).fetchone()
        first, four = read("j1")
        self.assertEqual(four, STORED)
        self.assertEqual(read("j2"), (first, (None,) + STORED[1:]))
        self.assertEqual(read("j1", {})[1], NONE)                   # it lost its four
        self.assertEqual(self.issues(c), [])
        self.assertEqual(read("j2", lacking("head_tree"))[1], NONE)
        self.assertEqual(len(self.issues(c)), 1)
        self.assertEqual(read("j3", WHOLE)[1], STORED)              # one takes them later

    def test_v5_the_gates_own_write_over_a_row_that_holds_them(self):
        c = self.open()
        path = str(self.tmp / "result.json")
        for more, want in ((WHOLE, STORED), ({}, NONE), (WHOLE, STORED),
                           (lacking("base_tree"), NONE)):
            state_db.record_gate_result(c, dict(result(), **more), path)
            self.assertEqual(self.four(c), want)

    def test_v6_ten_thousand_names_are_kept_by_their_bytes(self):
        """The stored text of the four is `MAX_RESULT_BYTES` at most; no count of names is."""
        names = ["c"] * 10000
        self.assertEqual(state_db.MAX_RESULT_BYTES, 65536)
        for how, c, _path in self.stores(dict(WHOLE, completed_components=names)):
            if how == "import":
                self.assertEqual(json.loads(self.four(c)[3]), names)
                self.assertEqual(self.issues(c), [])
        c = self.open()
        room = 65536 - 80 - len(json.dumps(["", "c"]))
        path = self.tmp / "gate" / "j1" / "result.json"
        path.parent.mkdir(parents=True)
        for more, kept in (({"completed_components": names}, True),
                           ({"completed_components": ["c%05d" % i for i in range(10000)]}, False),
                           ({"completed_components": ["x" * room, "c"], "selection_reason": ""},
                            True),
                           ({"completed_components": ["x" * room, "c"], "selection_reason": "r"},
                            False),
                           ({"selection_reason": "\u00e9" * 32768}, False)):
            state_db.record_gate_result(c, dict(result("j1"), **dict(WHOLE, **more)), str(path))
            self.assertEqual(self.four(c) != NONE, kept, str(more)[:60])
        self.assertEqual([i[0] for i in self.issues(c)], [UNKEPT] * 3)
        # A file over the bound is refused whole, and the row it had stands, as before.
        path.write_text(json.dumps(dict(result("j1"), **dict(
            WHOLE, completed_components=["c%05d" % i for i in range(10000)]))))
        self.assertEqual(state_db.import_results(c, str(path.parents[1]), now=NOW), 0)
        self.assertEqual(self.issues(c)[-1][:2], ("gate: unreadable result.json", str(path)))

    def test_v6_a_list_nested_past_the_bound_is_the_files_own_issue(self):
        c = self.open()
        path = self.tmp / "gate" / BAD / "result.json"
        path.parent.mkdir(parents=True)
        deep = "[" * 300 + "]" * 300
        doc = json.dumps(dict(result(BAD), **dict(WHOLE, completed_components="__deep__")))
        path.write_text(doc.replace('"__deep__"', deep))
        self.assertEqual(state_db.import_results(c, str(path.parents[1]), now=NOW), 0)
        self.assertEqual([i[0] for i in self.issues(c)], ["gate: unreadable result.json"])

    def test_one_files_step_needs_the_jobs_table_alone(self):
        """A reader gives `_import_one` a table in memory made by the store's own statement."""
        made = self.open().execute("SELECT sql FROM sqlite_master WHERE name = 'gate_jobs'")
        mem = sqlite3.connect(":memory:", isolation_level=None)
        self.conns.append(mem)
        mem.execute(made.fetchone()[0])
        for more, want in ((WHOLE, STORED), (lacking("head_tree"), NONE)):
            path = self.tmp / "result.json"
            path.write_text(json.dumps(dict(result(), **more)))
            state_db._import_one(mem, str(path))
            self.assertEqual(self.four(mem), want)
        row = state_db._gate_row(dict(result(), **WHOLE), "/made/up/result.json")
        self.assertEqual((type(row), row[:3], row[11], row[13:]),
                         (tuple, ("20251213-100000-4242", "/made/up/repo", "a" * 40),
                          "/made/up/result.json", ("made-up-session",) + STORED))


class TestLeases(Base):
    def test_r5_one_holder_keyed_by_realpath(self):
        c = self.open()
        real = self.tmp / "checkout"
        real.mkdir()
        link = self.tmp / "link"
        link.symlink_to(real)
        self.assertTrue(state_db.take_lease(c, str(real), "s1", "land", 60, NOW))
        self.assertFalse(state_db.take_lease(c, str(link), "s2", "land", 60, NOW + 1))
        h = state_db.holder(c, str(link), NOW + 1)
        self.assertEqual((h["session_id"], h["checkout_path"]), ("s1", os.path.realpath(real)))

    def test_r12_the_key_is_the_disks_spelling(self):
        (self.tmp / "Top").mkdir()
        if not (self.tmp / "top").exists():
            self.skipTest("this disk tells case apart: Top and top are two folders")
        c = self.open()
        self.assertTrue(state_db.take_lease(c, str(self.tmp / "Top"), "s1", "land", 60, NOW))
        self.assertFalse(state_db.take_lease(c, str(self.tmp / "top"), "s2", "land", 60,
                                             NOW + 1))
        self.assertFalse(state_db.take_lease(c, str(self.tmp / "TOP"), "s2", "land", 60,
                                             NOW + 1))
        h = state_db.holder(c, str(self.tmp / "tOp"), NOW + 1)
        self.assertEqual((h["session_id"], h["checkout_path"]), ("s1", str(self.tmp / "Top")))
        self.assertEqual(c.execute("SELECT count(*) FROM checkout_leases").fetchone()[0], 1)
        self.assertFalse(state_db.release(c, str(self.tmp / "top"), "s2"))
        self.assertTrue(state_db.release(c, str(self.tmp / "top"), "s1"))

    def test_r5_expired_lease_taken_over(self):
        c = self.open()
        self.assertTrue(state_db.take_lease(c, str(self.tmp), "s1", "land", 60, NOW))
        self.assertTrue(state_db.take_lease(c, str(self.tmp), "s2", "edit", 60, NOW + 60))
        self.assertEqual(state_db.holder(c, str(self.tmp), NOW + 61)["session_id"], "s2")
        self.assertIsNone(state_db.holder(c, str(self.tmp), NOW + 120))

    def test_r5_release_by_its_holder_alone(self):
        c = self.open()
        state_db.take_lease(c, str(self.tmp), "s1", "land", 60, NOW)
        self.assertFalse(state_db.release(c, str(self.tmp), "s2"))
        self.assertTrue(state_db.release(c, str(self.tmp), "s1"))
        self.assertIsNone(state_db.holder(c, str(self.tmp), NOW))
        self.assertTrue(state_db.take_lease(c, str(self.tmp), "s2", "land", 60, NOW))


class TestAsks(Base):
    def test_r5_code_stored_as_its_digest_alone(self):
        c = self.open()
        aid, code = state_db.create_ask(c, "s1", ["made-up question?"], 600, NOW)
        stored = c.execute("SELECT nonce_sha256, questions FROM ask_batches WHERE id = ?",
                           (aid,)).fetchone()
        self.assertEqual(stored[0], hashlib.sha256(code.encode()).hexdigest())
        self.assertEqual(json.loads(stored[1]), ["made-up question?"])
        dump = "\n".join(c.iterdump())
        self.assertNotIn(code, dump)

    def test_r5_redeem_single_use(self):
        c = self.open()
        aid, code = state_db.create_ask(c, "s1", ["q"], 600, NOW)
        self.assertIsNone(state_db.redeem_ask(c, "WRONG", NOW + 1))
        self.assertEqual(state_db.redeem_ask(c, code, NOW + 1), aid)
        self.assertIsNone(state_db.redeem_ask(c, code, NOW + 2))

    def test_r5_redeem_refuses_expired(self):
        c = self.open()
        _aid, code = state_db.create_ask(c, "s1", ["q"], 600, NOW)
        self.assertIsNone(state_db.redeem_ask(c, code, NOW + 600))


class TestArtifacts(Base):
    def test_r5_real_path_digest_bytes_and_90_days(self):
        c = self.open()
        f = self.tmp / "review-1.md"
        f.write_bytes(b"made-up review\n")
        link = self.tmp / "via-link.md"
        link.symlink_to(f)
        aid = state_db.add_review_artifact(c, str(link), None, NOW)
        row = c.execute("SELECT path, sha256, bytes, keep_until, created_at "
                        "FROM review_artifacts WHERE id = ?", (aid,)).fetchone()
        self.assertEqual(row, (os.path.realpath(f), hashlib.sha256(b"made-up review\n")
                               .hexdigest(), 15, iso(NOW + 90 * DAY), iso(NOW)))

    def test_r5_due_lists_and_deletes_nothing(self):
        c = self.open()
        f = self.tmp / "review-1.md"
        f.write_bytes(b"x")
        state_db.add_review_artifact(c, str(f), None, NOW)
        self.assertEqual(state_db.due_artifacts(c, NOW + 89 * DAY), [])
        self.assertEqual(state_db.due_artifacts(c, NOW + 90 * DAY), [os.path.realpath(f)])
        self.assertTrue(f.exists())
        self.assertEqual(c.execute("SELECT count(*) FROM review_artifacts").fetchone()[0], 1)


# ---- R6: snapshot and importer ----------------------------------------------------------------

ROW_OPEN = """# Row made-up-one: a made-up open row

| item | value |
|---|---|
| repo | made-up-tool |
| level | S2 |
| from | a made-up message |
| base | `abc1234` |
| depends_on | none |
| done | |

## The need
Made-up text.

## Owed
- [ ] build 1
- [x] the cut
"""

ROW_CLOSED = """# Row made-up-two: a made-up landed row

| item | value |
|---|---|
| repo | made-up-tool |
| level | S3 |
| from | a made-up review |
| base | `abc1234` |
| done | 2025-12-01 `def5678` |

## Owed
- [x] build 1
"""

ROW_BAD = """A row with no title and no table.
"""

NICE = """# Made-up wish list

## One area

| id | level | area | finding | evidence | from |
|---|---|---|---|---|---|
| n1 | S3 | tool | a made-up S3 finding | `a/b.py` l.1 | review 1 |
| n2 | S4 | tool | a made-up S4 finding | none | review 1 |
| n3 | S9 | tool | a bad level | none | review 1 |

## Another area

| id | level | area | finding | evidence | from |
|---|---|---|---|---|---|
| n4 | S3 | other | a second S3 finding, with `a|b` | none | review 2 |
| n5 | S3 | short row |
"""


class TestImport(Base):
    def make_root(self):
        root = self.tmp / "made-up-hq"
        for key, text in (("made-up-one", ROW_OPEN), ("made-up-two", ROW_CLOSED),
                          ("made-up-bad", ROW_BAD)):
            (root / "history" / "rows" / key).mkdir(parents=True)
            (root / "history" / "rows" / key / "row.md").write_text(text)
        (root / "NICE_TO_HAVE.md").write_text(NICE)
        return root

    def test_r6_rows_and_findings(self):
        c = self.open()
        root = self.make_root()
        state_db.import_hq(c, str(root), NOW)
        rows = c.execute("SELECT key, title, level, status, done_date, records_repo, "
                         "source_path, source_sha256 FROM work_items ORDER BY key").fetchall()
        one = (root / "history/rows/made-up-one/row.md").read_bytes()
        self.assertEqual(rows[0][:4], ("made-up-one", "a made-up open row", "S2", "open"))
        self.assertEqual(rows[1][:5], ("made-up-two", "a made-up landed row", "S3", "closed",
                                       "2025-12-01"))
        self.assertEqual(rows[0][5], "made-up-hq")
        self.assertEqual(rows[0][6], "history/rows/made-up-one/row.md")
        self.assertEqual(rows[0][7], hashlib.sha256(one).hexdigest())
        self.assertEqual(len(rows), 2)
        owed = c.execute("SELECT owed FROM work_items WHERE key = 'made-up-one'").fetchone()[0]
        self.assertEqual(json.loads(owed), [{"done": False, "text": "build 1"},
                                            {"done": True, "text": "the cut"}])
        f = c.execute("SELECT ext_id, level, section, status, source_path, source_line, "
                      "source_sha256, finding FROM findings ORDER BY ext_id").fetchall()
        self.assertEqual([r[0] for r in f], ["n1", "n2", "n4"])
        self.assertEqual(f[0][1:6], ("S3", "One area", "parked", "NICE_TO_HAVE.md", 7))
        self.assertEqual(f[0][6], hashlib.sha256(NICE.encode()).hexdigest())
        self.assertEqual(f[2][7], "a second S3 finding, with `a|b`")
        issues = c.execute("SELECT path FROM import_issues ORDER BY id").fetchall()
        self.assertEqual([p for (p,) in issues], ["history/rows/made-up-bad/row.md",
                                                  "NICE_TO_HAVE.md:9", "NICE_TO_HAVE.md:16"])

    def test_r6_second_run_adds_nothing(self):
        c = self.open()
        root = self.make_root()
        state_db.import_hq(c, str(root), NOW)
        before = [c.execute("SELECT * FROM %s ORDER BY 1" % t).fetchall()
                  for t in ("work_items", "findings")]
        state_db.import_hq(c, str(root), NOW + DAY)
        after = [c.execute("SELECT * FROM %s ORDER BY 1" % t).fetchall()
                 for t in ("work_items", "findings")]
        self.assertEqual(before, after)

    def test_a_run_records_the_name_it_was_given_as_it_is_written(self):
        c = self.open()
        root = self.make_root()
        first = state_db.import_hq(c, str(root), NOW)
        second = state_db.import_hq(c, str(root), NOW, records_repo="made-up-name")
        self.assertNotIn("records_repo", first)
        self.assertNotIn("records_repo", second)
        runs = [json.loads(counts) for (counts,) in
                c.execute("SELECT counts FROM import_runs ORDER BY id")]
        self.assertNotIn("records_repo", runs[0])
        self.assertEqual(runs[1]["records_repo"], "made-up-name")
        self.assertEqual({k: v for k, v in runs[1].items() if k != "records_repo"}, second)

    def test_r6_snapshot_open_items_and_parked_s3(self):
        c = self.open()
        root = self.make_root()
        state_db.import_hq(c, str(root), NOW)
        product = root          # the repository that holds the records is the product
        path = state_db.export_snapshot(c, str(product))
        snap = product / "state" / "snapshot-open.json"
        self.assertEqual(path, str(snap))
        first = snap.read_bytes()
        state_db.export_snapshot(c, str(product))
        self.assertEqual(snap.read_bytes(), first)
        self.assertEqual(sorted(os.listdir(str(product / "state"))), ["snapshot-open.json"])
        data = json.loads(first)
        self.assertEqual(data["schema"], "agentik.snapshot/2")
        self.assertEqual([w["key"] for w in data["work_items"]], ["made-up-one"])
        self.assertEqual([f["ext_id"] for f in data["findings"]], ["n1", "n4"])
        self.assertEqual(first.decode(), json.dumps(data, indent=1, sort_keys=True) + "\n")
        ids = [f["id"] for f in data["findings"]]
        self.assertEqual(ids, sorted(ids))


if __name__ == "__main__":
    unittest.main()
