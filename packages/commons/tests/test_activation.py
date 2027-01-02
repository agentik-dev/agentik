"""Schema 3 activation. Only fixture stores and disposable paths are used here."""
import base64
import contextlib
import io
import json
import os
import shlex
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))
import state_db_schema1 as one  # noqa: E402
import state_db_schema2 as two  # noqa: E402
from agentik_core import activation, repo_cli, search_cli, state_db as db, work_cli  # noqa: E402

READS = ("work status", "work list", "work show key", "work order", "findings list",
         "search item", "state export", "repo status", "repo list", "state backup out")
WRITES = ("work close key", "findings level n1 S4 --reason why", "search --reindex item")
VERBS = dict(work=work_cli.run_work, findings=work_cli.run_findings, state=work_cli.run_state,
             search=search_cli.run_search, repo=repo_cli.run_repo)


class Activation(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.path = self.tmp / "state.db"
        self.bak = self.tmp / "state.db.pre-schema3.bak"
        env = {"HOME": str(self.home), "CLAUDE_CONFIG_DIR": str(self.home / "cc"),
               "PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1"}
        for key in ("CONFIG", "CACHE", "STATE", "DATA"):
            env["XDG_" + key + "_HOME"] = str(self.home / key)
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def run_verb(self, command, explicit=True):
        name, *args = command.split()
        out = io.StringIO()
        if explicit:
            args.extend(["--db", str(self.path)])
        rc = VERBS[name](args + ["--json"], out=out, err=out, cwd=str(self.tmp))
        return rc, out.getvalue()

    def raw(self, path=None):
        return contextlib.closing(sqlite3.connect(path or self.path, isolation_level=None,
                                                 timeout=0))

    def contents(self, path=None):
        with self.raw(path) as c:
            return db.digest(c)

    def old(self, library=two, mode="wal"):
        with contextlib.closing(library.open(self.path)) as c:
            c.execute("PRAGMA journal_mode = " + mode)
            c.execute("INSERT INTO search(rowid,title,body) VALUES(1,'one','two')")
            c.execute("INSERT INTO gate_jobs(job_id,state) VALUES ('early','exit')")

    def test_T1_no_open_migrates(self):
        for v, fixture in enumerate((one, two), 1):
            for mode in ("delete", "wal"):
                self.path = self.tmp / ("%d-%s.db" % (v, mode))
                self.old(fixture, mode)
                before = self.contents()
                for kw in ({}, {"readonly": True}, {"create": True}):
                    with self.subTest(version=v, mode=mode, kw=kw):
                        with self.assertRaisesRegex(db.SchemaOld, "%d.*3.*activate-store" % v):
                            db.open(self.path, **kw)
                        self.assertEqual(self.contents(), before)
                        with self.raw() as c:
                            self.assertEqual(c.execute("PRAGMA journal_mode").fetchone()[0], mode)
                self.assertEqual(db.version(self.path), v)

    def test_T1_verbs(self):
        self.old()
        for command in READS + WRITES + ("work import-rows",):
            with self.subTest(command=command):
                rc, text = self.run_verb(command)
                self.assertNotEqual(rc, 0, text)
                self.assertIn("unavailable", text)
                self.assertIn("activate-store", text)
        self.assertEqual(db.version(self.path), 2)

    def test_T1_version_and_no_side_files(self):
        db.open(self.path, create=True).close()
        for ext in ("-wal", "-shm"):
            Path(str(self.path) + ext).unlink(missing_ok=True)
        try:
            db.open(self.path, readonly=True).close()
        except db.StateError:
            pass
        with self.raw() as c:
            c.execute("INSERT INTO schema_version VALUES (9,'later','later')")
        self.assertEqual(db.version(self.path), 9)
        with self.assertRaises(db.TooNew):
            db.open(self.path)

    def test_T2_verbs_refuse_uninstalled_code(self):
        for source in (db.__file__, self.tmp / "archive/lib/state_db.py",
                       self.tmp / "plugin/lib/state_db.py"):
            with mock.patch.object(db, "__file__", str(source)):
                for command in READS + WRITES + ("work import-rows", "state import"):
                    with self.subTest(command=command, source=source):
                        rc, text = self.run_verb(command, False)
                        self.assertNotEqual(rc, 0)
                        self.assertIn("AGENTIK_STATE_DB", text)
                        self.assertEqual(list(self.home.iterdir()), [])

    def test_T2_installed_and_explicit_only(self):
        for path in (".local/share/agentik-session", ".local/share/agentik-harness",
                     ".local/share/agentik-agents", "cc/plugins/cache/agentik/harness"):
            file = self.home / path / ("a" * 40) / "_vendor/agentik_core/state_db.py"
            with mock.patch.object(db, "__file__", str(file)):
                self.assertEqual(db.default_path(os.environ), str(self.home / "STATE/agentik/state.db"))
        link = self.home / "cc/plugins/cache/link"
        link.parent.mkdir(parents=True)
        link.symlink_to(self.tmp)
        with mock.patch.object(db, "__file__", str(link / "state_db.py")):
            with self.assertRaises(db.Unavailable):
                db.default_path(os.environ)
        self.assertEqual(db.default_path({"AGENTIK_STATE_DB": str(self.path)}), str(self.path))

    def test_T3_only_imports_create(self):
        for command in READS + WRITES:
            with self.subTest(command=command):
                self.run_verb(command)
                self.assertFalse(self.path.exists())
        with self.assertRaises(db.Unavailable):
            db.open(self.path)
        self.assertFalse(self.path.exists())
        self.path.touch()
        for ro in (True, False):
            with self.assertRaises(db.Unavailable):
                db.open(self.path, readonly=ro)
        self.assertEqual(self.path.stat().st_size, 0)
        self.path.unlink()
        for command in ("work import-rows --dry-run", "work import-rows --replay"):
            with mock.patch.object(db, "open", wraps=db.open) as calls:
                rc, text = self.run_verb(command)
            self.assertEqual(rc, 0, text)
            self.assertFalse(self.path.exists())
            if "replay" in command:
                made = [Path(a[0]).name for a, kw in calls.call_args_list if kw.get("create")]
                self.assertEqual(made, ["first.db", "second.db"])
        for command in ("work import-rows", "state export", "state import"):
            if command == "state import":
                self.path = self.tmp / "new.db"
            rc, text = self.run_verb(command)
            self.assertEqual(rc, 0, text)
            self.assertEqual(db.version(self.path), 3)

    def record(self):
        state = self.home / "STATE"
        tools = ("agentik-session", "agentik-harness")
        files = {str(self.home / ".local/bin" / key): None
                 for key in (*tools, "agentik", "akt", activation.LEGACY_SESSION)}
        files[str(state / tools[1] / "install-needed")] = None
        market = self.home / "market/.claude-plugin/marketplace.json"
        source = dict(source="git-subdir", path="plugins/session/plugin", url="file:///example")
        market.parent.mkdir(parents=True, exist_ok=True)
        market.write_text(json.dumps(dict(name="example", plugins=[dict(name="session", source=source)])))
        return dict(status="open", previous=2, home=str(self.home), db=str(self.path), id="a" * 24,
                    marks=[["activate", i, edge] for i in range(1, 5)
                           for edge in ("before", "after")][:-1],
                    market_file=str(market), market="example", key="session@example",
                    original=dict(mode=0o644, bytes=base64.b64encode(market.read_bytes()).decode()),
                    version="1.0.0", old="1" * 40, commit="2" * 40, files=files, trees={},
                    session_marker=dict(role="current", saved=None))

    def test_T4_primary_snapshots_match_pinned_runners(self):
        def regular(data):
            return dict(mode=0o755, bytes=base64.b64encode(data).decode())

        def check(rec, stage):
            if stage == "migration":
                activation.write(os.environ, rec)
                activation.activation_writer(os.environ, self.path)
            else:
                activation.validate_recovery(os.environ, rec)

        record = self.record()
        stages = (("capture", 5, "open"), ("migration", 7, "open"), ("rollback", 14, "closed"))
        marks = [["activate", i, edge] for i in range(1, 8) for edge in ("before", "after")]
        for tool in activation.CLIENTS:
            path = str(self.home / ".local/bin" / tool)
            share = self.home / ".local/share" / tool
            tree, other, missing, link = (share / name for name in ("one's tree", "two", "gone", "link"))
            for folder in (tree, other):
                folder.mkdir(parents=True)
                (folder / tool).write_text("runner")
            link.symlink_to(tree, target_is_directory=True)
            current = ("TREE=" + shlex.quote(str(tree)) + "\n").encode()
            legacy = ('CODE="' + str(tree) + '"\n').encode()
            primaries = {
                "absent": None, "current": regular(current), "legacy": regular(legacy),
                "link": {"link": str(tree / tool)}, "binary": regular(b"\xff\n" + current),
                "linked": regular(("TREE=" + shlex.quote(str(link)) + "\n").encode()),
                "empty": regular(b""), "mixed": regular(legacy + current),
                "duplicate": regular(current * 2), "malformed": regular(b'TREE="bad\n'),
                "extra": regular(current + b"export TREE=other\n"),
                "unquoted": regular(("TREE=" + str(tree) + "\n").encode()),
                "other": regular(("TREE=" + shlex.quote(str(other)) + "\n").encode()),
            }
            pins = {
                "absent": {}, "exact": {str(tree): tool}, "duplicate": {str(tree): tool, str(other): tool},
                "wrong": {str(tree): next(t for t in activation.CLIENTS if t != tool)},
                "missing": {str(missing): tool}, "linked": {str(link): tool},
            }
            for stage, count, status in stages:
                for primary, saved in primaries.items():
                    for pin, trees in pins.items():
                        with self.subTest(tool=tool, stage=stage, primary=primary, pin=pin):
                            rec = dict(record, files={**record["files"], path: saved}, trees=trees,
                                       marks=marks[:count], status=status)
                            if (primary == pin == "absent"
                                    or (primary in ("current", "legacy") and pin == "exact")):
                                check(rec, stage)
                            else:
                                error = db.Unavailable if stage == "migration" else ValueError
                                with self.assertRaises(error):
                                    check(rec, stage)

    def test_T4_primary_needs_readable_runner_in_its_own_tree(self):
        record = self.record()
        for tool in activation.CLIENTS:
            tree = self.home / ".local/share" / tool / "original"
            tree.mkdir(parents=True)
            runner = tree / tool
            launcher = ("TREE=" + shlex.quote(str(tree)) + "\n").encode()
            saved = dict(mode=0o755, bytes=base64.b64encode(launcher).decode())
            path = str(self.home / ".local/bin" / tool)
            rec = dict(record, files={**record["files"], path: saved}, trees={str(tree): tool})
            with self.subTest(tool=tool):
                with self.assertRaises(ValueError):
                    activation.validate_recovery(os.environ, rec)
                runner.symlink_to(Path(record["market_file"]))
                with self.assertRaises(ValueError):
                    activation.validate_recovery(os.environ, rec)
                runner.unlink()
                runner.write_text("runner")
                with mock.patch.object(os, "access", return_value=False), self.assertRaises(ValueError):
                    activation.validate_recovery(os.environ, rec)

    def test_T4_changed_pin_cannot_authorize_migration(self):
        self.old()
        journal = activation.journal(os.environ)
        record = self.record()
        for tool in activation.CLIENTS:
            share = self.home / ".local/share" / tool
            tree = share / "original"
            moved = share / "renamed"
            moved.mkdir(parents=True)
            (moved / tool).write_text("runner")
            launcher = ("TREE=" + shlex.quote(str(tree)) + "\n").encode()
            saved = dict(mode=0o755, bytes=base64.b64encode(launcher).decode())
            path = str(self.home / ".local/bin" / tool)
            rec = dict(record, files={**record["files"], path: saved}, trees={str(moved): tool})
            activation.write(os.environ, rec)
            with self.subTest(tool=tool):
                rc, text = self.run_verb("state migrate")
                self.assertEqual(rc, 2, text)
                self.assertFalse(self.bak.exists())
                self.assertEqual(db.version(self.path), 2)
                self.assertEqual(json.loads(journal.read_text()), rec)

    def test_T4_incomplete_journal(self):
        self.old()
        journal = self.home / "STATE/agentik-activation/journal.json"
        journal.parent.mkdir(parents=True)
        record = self.record()
        bad = [{k: v for k, v in record.items() if k != field} for field in record]
        bad += [dict(record, marks=record["marks"][-1:]), dict(record, marks=[]),
                dict(record, previous=None), dict(record, files={}), dict(record, original={}),
                dict(record, old="invalid"), dict(record, trees={"missing": "agentik-session"}),
                dict(record, key="session@other"), dict(status="open", db=str(self.path))]
        for marker in (None, {}, {"role": "legacy"}, {"saved": None},
                       {"role": "other", "saved": None}, {"role": "legacy", "saved": {"link": ""}},
                       {"role": "current", "saved": None, "path": "unexpected"}):
            bad.append(dict(record, session_marker=marker))
        files = record["files"]
        bad.append(dict(record, files={**files, str(self.home / "unexpected"): None}))
        bad.extend(dict(record, files={k: v for k, v in files.items() if k != path}) for path in files)
        for n, value in enumerate(bad):
            journal.write_text(json.dumps(value))
            rc, text = self.run_verb("state migrate")
            self.assertEqual(rc, 2, (n, text))
            self.assertFalse(self.bak.exists())
            self.assertEqual(db.version(self.path), 2)
            self.assertEqual(json.loads(journal.read_text()), value)

    def test_T4_last_target_budget(self):
        clock = mock.Mock(side_effect=[0, 29.875, 30.0])
        paths = [str(self.tmp), str(self.home), str(self.tmp)]
        with mock.patch.object(db.time, "monotonic", clock), \
                mock.patch.object(db, "repo_identity", return_value=None) as identify:
            db.resolve_targets(paths, db.MIGRATE_BUDGET)
        self.assertEqual(identify.call_args_list, [mock.call(paths[0], timeout=db.IDENTITY_TIMEOUT),
                                                   mock.call(paths[1], timeout=0.125)])

    def test_T4_migration_requires_open_journal_and_schema_two(self):
        journal = self.home / "STATE/agentik-activation/journal.json"
        journal.parent.mkdir(parents=True)
        for status, name in (("closed", self.path), ("open", self.tmp / "another")):
            journal.write_text(json.dumps({"status": status, "db": str(name)}))
            rc, text = self.run_verb("state migrate")
            self.assertEqual(rc, 2, text)
            self.assertIn("scripts/activate-store", text)
        journal.write_text(json.dumps(self.record()))
        self.assertEqual(self.run_verb("state migrate")[0], 2)
        self.assertFalse(self.path.exists())
        self.path.touch()
        self.assertEqual(self.run_verb("state migrate")[0], 2)
        self.old(one)
        rc, text = self.run_verb("state migrate")
        self.assertEqual(rc, 2, text)
        self.assertIn("schema 2 release", text)
        self.assertEqual(db.version(self.path), 1)
        self.assertFalse(self.bak.exists())

    def test_T4_migrate_journal(self):
        self.old()
        rc, text = self.run_verb("state migrate")
        self.assertEqual(rc, 2)
        self.assertIn("scripts/activate-store", text)
        journal = self.home / "STATE/agentik-activation/journal.json"
        journal.parent.mkdir(parents=True)
        journal.write_text(json.dumps(self.record()))
        for _ in range(2):
            rc, text = self.run_verb("state migrate")
            self.assertEqual(rc, 0, text)
            self.assertEqual(json.loads(journal.read_text())["digest"], self.contents())

    def locked(self):
        with self.raw() as writer, self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
            writer.execute("BEGIN IMMEDIATE")

    def test_T4_copy_and_flush_under_lock(self):
        self.old()
        before = self.contents()
        backup, migrate = db.backup, db._to_v3
        steps = []

        def git(*args):
            with self.raw() as c:
                c.execute("INSERT INTO gate_jobs(job_id,state) VALUES ('late','exit')")
            steps.append("git")
            return {}

        def copy(*args, **kw):
            self.locked()
            steps.append("copy")
            return backup(*args, **kw)

        def move(*args):
            self.locked()
            steps.append("move")
            return migrate(*args)

        def save(digest):
            self.locked()
            self.assertEqual(db.version(self.path), 2)
            steps.append(digest)

        with mock.patch.object(db, "resolve_targets", git), mock.patch.object(db, "backup", copy), \
                mock.patch.object(db, "_to_v3", move):
            db.migrate(self.path, save)
        self.assertEqual(steps, ["git", "copy", "move", self.contents()])
        self.assertNotEqual(before, self.contents(self.bak))
        with self.raw(self.bak) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM gate_jobs").fetchone()[0], 2)
        with self.raw() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM import_issues WHERE path='late'").fetchone()[0], 1)

    def test_T4_failures(self):
        self.old()
        before = self.contents()
        for fault in (mock.patch.object(os, "fsync", side_effect=OSError("disk full")),
                      mock.patch.object(db, "_to_v3", side_effect=OSError("disk full")),
                      contextlib.nullcontext()):
            with fault, self.assertRaises((db.StateError, OSError)):
                db.migrate(self.path, mock.Mock(side_effect=OSError("journal full")))
            self.assertEqual(before, self.contents())
            self.bak.unlink(missing_ok=True)
        self.bak.write_bytes(b"standing")
        with self.assertRaises(db.BackupRefused):
            db.migrate(self.path, self.fail)
        self.assertEqual(self.bak.read_bytes(), b"standing")
        self.assertEqual(before, self.contents())

    def test_T4_bad_integrity_or_digest_cannot_publish(self):
        self.old()
        before = self.contents()
        connect = sqlite3.connect
        for failure in ("integrity", "different"):
            class Damaged(sqlite3.Connection):
                def execute(conn, sql, *args):
                    if sql == "PRAGMA integrity_check":
                        if failure == "integrity":
                            return super().execute("SELECT 'damaged'")
                        super().execute("DELETE FROM gate_jobs")
                    return super().execute(sql, *args)

            with mock.patch.object(sqlite3, "connect", lambda *a, **k: connect(*a, factory=Damaged, **k)):
                with self.assertRaises(db.BackupRefused):
                    db.migrate(self.path, self.fail)
            self.assertEqual(before, self.contents())
            self.assertFalse(self.bak.exists())

    def test_T4_digest_is_logical(self):
        self.old()
        before = self.contents()
        with self.raw() as c:
            c.execute("INSERT INTO search(rowid,title,body) VALUES(2,'three','four')")
            c.execute("INSERT INTO search_docs(kind,ref_id) VALUES('finding',7)")
            c.execute("VACUUM")
            self.assertEqual(before, db.digest(c))
            c.execute("UPDATE gate_jobs SET label = 'changed'")
            self.assertNotEqual(before, db.digest(c))

    def upgraded(self, mode="wal"):
        self.old(mode=mode)
        with self.raw() as c:
            c.execute("UPDATE gate_jobs SET label = zeroblob(65536)")
        db.migrate(self.path, lambda value: None)
        self.backup_digest = self.contents(self.bak)
        return self.contents()

    def test_T11_lock_from_comparison_through_verification(self):
        for mode in ("delete", "wal"):
            self.path = self.tmp / (mode + ".db")
            self.bak = Path(str(self.path) + ".pre-schema3.bak")
            expected = self.upgraded(mode)
            backup = self.contents(self.bak)
            observed = []
            connect = sqlite3.connect

            class Watch(sqlite3.Connection):
                def backup(src, dst, **kw):
                    self.locked()
                    observed.append("before")
                    super().backup(dst, **kw)
                    self.locked()
                    observed.append("after")

            digest = db.digest

            def check(c):
                value = digest(c)
                if value == expected:
                    self.locked()
                    observed.append("compared")
                elif observed and value == backup:
                    self.locked()
                    observed.append("verified")
                return value

            with mock.patch.object(sqlite3, "connect", lambda *a, **k: connect(*a, factory=Watch, **k)), \
                    mock.patch.object(db, "digest", check):
                db.restore(self.path, self.bak, expected, backup_digest=self.backup_digest)
            self.assertEqual(observed, ["compared", "before", "after", "verified"])
            self.assertEqual(self.contents(), backup)
            with self.raw() as c:
                c.execute("BEGIN IMMEDIATE")
                self.assertEqual(c.execute("SELECT count(*) FROM search WHERE search MATCH 'one'").fetchone()[0], 1)

    def test_T11_busy_and_changed_store(self):
        expected = self.upgraded()
        with self.raw() as c, mock.patch.object(db, "RESTORE_SECONDS", 0.05):
            c.execute("BEGIN IMMEDIATE")
            with self.assertRaises(db.StateError):
                db.restore(self.path, self.bak, expected, backup_digest=self.backup_digest)
            c.execute("UPDATE gate_jobs SET label='new'")
            c.execute("COMMIT")
        changed = self.contents()
        with self.assertRaises(db.StateError):
            db.restore(self.path, self.bak, expected, backup_digest=self.backup_digest)
        self.assertEqual(changed, self.contents())

    def test_T11_partial_and_terminal_deadline_and_restart(self):
        expected = self.upgraded()
        connect = sqlite3.connect
        for stop in ("partial", "terminal", "interrupt"):
            clock = mock.Mock(return_value=0)
            seen = []

            class Interrupt(sqlite3.Connection):
                def backup(src, dst, *, progress, **kw):
                    def step(status, remaining, total):
                        if (stop == "partial") == bool(remaining):
                            seen.append(status)
                            if stop == "interrupt":
                                raise KeyboardInterrupt()
                            clock.return_value = 11
                        progress(status, remaining, total)
                    super().backup(dst, pages=2, progress=step)

            with mock.patch.object(sqlite3, "connect", lambda *a, **k: connect(*a, factory=Interrupt, **k)), \
                    mock.patch.object(db.time, "monotonic", clock):
                if stop == "partial":
                    with self.assertRaises(db.StateError):
                        db.restore(self.path, self.bak, expected, backup_digest=self.backup_digest)
                elif stop == "interrupt":
                    with self.assertRaises(KeyboardInterrupt):
                        db.restore(self.path, self.bak, expected, backup_digest=self.backup_digest)
                else:
                    db.restore(self.path, self.bak, expected, backup_digest=self.backup_digest)
            self.assertTrue(seen)
            if stop == "partial":
                self.assertEqual(self.contents(), expected)
            else:
                self.assertEqual(self.contents(), self.contents(self.bak))
                self.assertEqual(db.version(self.path), 2)
                db.restore(self.path, self.bak, expected, backup_digest=self.backup_digest)
                self.assertEqual(self.contents(), self.contents(self.bak))
                if stop == "terminal":
                    self.path, self.bak = self.tmp / "next", self.tmp / "next.pre-schema3.bak"
                    expected = self.upgraded()

    def test_T12_schema_two_client_refuses_schema_three(self):
        expected = self.upgraded()
        for ro in (False, True):
            with self.assertRaises(two.TooNew):
                two.open(self.path, readonly=ro)
            self.assertEqual(expected, self.contents())


class SameStore(unittest.TestCase):
    """Review 1 of batch 0101-2, F2: one store by two spellings is one store, for `old_store_way`
    and for activate-store's schema 3 words alike."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.store = self.tmp / "state/agentik/state.db"
        self.store.parent.mkdir(parents=True)
        self.store.write_bytes(b"")
        env = {"HOME": str(self.tmp / "home"), "AGENTIK_STATE_DB": str(self.store),
               "PATH": os.environ["PATH"]}
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def mine(self, path):
        return "not the environment's store" not in activation.old_store_way(os.environ, path=path)

    def test_another_case_on_a_volume_that_ignores_it(self):
        other = Path(str(self.store).replace("/state/agentik/", "/STATE/Agentik/"))
        if not other.exists():
            self.skipTest("this volume tells case apart")
        self.assertNotEqual(os.path.realpath(other), os.path.realpath(self.store))
        self.assertTrue(activation.same_store(other, self.store))
        self.assertTrue(self.mine(other))

    def test_a_hard_link(self):
        other = self.tmp / "elsewhere/other.db"
        other.parent.mkdir()
        os.link(self.store, other)
        self.assertTrue(activation.same_store(other, self.store))
        self.assertTrue(self.mine(other))
        copy = self.tmp / "elsewhere/copy.db"
        copy.write_bytes(self.store.read_bytes())
        self.assertFalse(activation.same_store(copy, self.store))
        self.assertFalse(self.mine(copy))

    def test_neither_file_there(self):
        self.store.unlink()
        self.assertTrue(activation.same_store(self.store.parent / "../agentik/state.db", self.store))
        link = self.tmp / "ln"
        link.symlink_to(self.store.parent)
        self.assertTrue(activation.same_store(link / "state.db", self.store))
        self.assertFalse(activation.same_store(self.tmp / "other.db", self.store))
        self.assertTrue(self.mine(link / "state.db"))
        self.assertFalse(self.mine(self.tmp / "other.db"))
        self.assertFalse(activation.same_store(self.store, self.store.with_name("state.db-wal")))


if __name__ == "__main__":
    unittest.main()
