"""Activation and rollback with synthetic homes and real schema 2 and 3 stores."""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shlex
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
COMMONS = ROOT / "packages/commons"
sys.path[:0] = [str(COMMONS / "tests/fixtures"), str(COMMONS / "lib")]
import state_db_schema2 as old  # noqa: E402


# A writer that is killed while its rows are not yet in the store's own file.
WRITER = """
import sqlite3, sys, time
c = sqlite3.connect(sys.argv[1], isolation_level=None)
c.execute("INSERT INTO gate_jobs(job_id,state) VALUES ('last','exit')")
c.execute("INSERT INTO schema_version VALUES (4, 'later', 'later')")
print("up", flush=True)
time.sleep(30)
"""


class Killed(BaseException):
    """An interruption that skips the normal exception handler."""


def load():
    loader = importlib.machinery.SourceFileLoader("activate", str(ROOT / "scripts/activate-store"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("activate", loader))
    loader.exec_module(mod)
    return mod


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data)


def files(folder):
    return {p.relative_to(folder): (os.readlink(p) if p.is_symlink() else
                                    (p.read_bytes(), p.stat().st_mode & 0o777))
            for p in folder.rglob("*") if p.is_symlink() or p.is_file()}


class Store(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.fixture(self.root / "home")

    def test_recovery_tracks_the_installer_legacy_name(self):
        self.assertEqual(self.m.activation.LEGACY_SESSION, self.m.session.OLD_NAME)

    def fixture(self, home):
        self.home = home
        home.mkdir()
        self.cfg = home / "config"
        self.bin = home / ".local/bin"
        self.share = home / ".local/share"
        self.db = home / "state/agentik/state.db"
        self.bak = Path(str(self.db) + ".pre-schema3.bak")
        self.journal = home / "state/agentik-activation/journal.json"
        env = {"HOME": str(home), "CLAUDE_CONFIG_DIR": str(self.cfg),
               "PATH": "/usr/bin:/bin", "TMPDIR": str(home), "GIT_CONFIG_NOSYSTEM": "1"}
        for key in ("STATE", "CONFIG", "CACHE", "DATA"):
            env["XDG_" + key + "_HOME"] = str(home / key.lower())
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.m = load()
        git = mock.patch.object(self.m, "git", return_value=b'{"name":"example"}')
        git.start()
        self.addCleanup(git.stop)
        self.a = self.m.Activation(self.db, "example")
        self.old = "1" * 40
        self.new = "2" * 40
        self.market = home / "market/.claude-plugin/marketplace.json"
        self.index = self.cfg / "plugins/installed_plugins.json"
        self.plugin = home / "plugin"
        self.key = "session@example"
        write(self.plugin / "lib/_vendor/agentik_core/state_db.py", "SCHEMA_VERSION = 2\n")
        write(self.market, json.dumps(dict(name="example", plugins=[dict(name="session", source=dict(
            source="git-subdir", url="file:///example", path="plugins/session/plugin", sha=self.old))])))
        write(self.cfg / "plugins/known_marketplaces.json", json.dumps({
            "example": {"source": {"source": "directory"}, "installLocation": str(home / "market")}}))
        self.entry(self.old)
        for tool in ("agentik-session", "agentik-harness"):
            tree = self.share / tool / self.old
            write(tree / tool, "runner")
            write(tree / "_vendor/agentik_core/state_db.py", "SCHEMA_VERSION = 2\n")
            write(self.bin / tool, "VERSION=0.1.0\nTREE=%s\n" % shlex.quote(str(tree)))
            write(home / "state" / tool / "install-needed", "missing")
        (self.bin / self.m.session.OLD_NAME).symlink_to("agentik-session")
        write(self.bin / "agentik", "previous")
        (self.bin / "agentik").chmod(0o711)
        self.calls = []
        self.stub("ancestry_check", return_value=self.new)
        self.stub("idle")
        self.stub("verify_sources")
        self.stub("stage")
        self.stub("migrate", side_effect=self.move)
        self.stub("smoke", side_effect=lambda live: self.calls.append(("smoke", live)))
        self.stub("launch", side_effect=self.launch)
        self.stub("claude", side_effect=self.update)

    def stub(self, method, **kw):
        patch = mock.patch.object(self.a, method, **kw)
        self.addCleanup(patch.stop)
        return patch.start()

    def entry(self, sha):
        write(self.index, json.dumps({"version": 2, "plugins": {self.key: [{
            "installPath": str(self.plugin), "gitCommitSha": sha, "scope": "user",
            "version": "1.0.0" if sha == self.old else "2.0.0"}]}}))

    def update(self, *args):
        if args[0] == "update":
            source = json.loads(self.market.read_text())["plugins"][0]["source"]
            self.entry(source["sha"])

    def make_store(self):
        self.db.parent.mkdir(parents=True)
        with contextlib.closing(old.open(self.db)) as c:
            c.execute("PRAGMA journal_mode = DELETE")
            c.execute("INSERT INTO gate_jobs(job_id,state) VALUES ('initial','exit')")
            self.before = self.m.db.digest(c)

    def move(self):
        self.calls.append("move")
        self.m.db.migrate(self.db, self.m.activation.activation_writer(os.environ, self.db))

    def launch(self):
        self.calls.append("launch")
        for file in self.bin.iterdir():
            if file.is_symlink():
                file.unlink()
            write(file, "new")
            file.chmod(0o755)
        (self.bin / "akt").symlink_to("agentik-session")
        self.m.session._clear_marker(os.environ)
        self.m.harness._clear_marker(os.environ, self.m.harness.names())

    def clients(self):
        return (files(self.bin), self.index.read_bytes(), self.market.read_bytes(),
                {p: p.read_bytes() for p in self.home.glob("state/*/install-needed")})

    def data(self):
        return json.loads(self.journal.read_text())

    def run_table(self, rollback, absent):
        steps = ("store", "launchers", "plugin", "finish") if rollback else range(1, 8)
        for step in steps:
            for edge in ("before", "after"):
                for error in (OSError, Killed):
                    with self.subTest(step=step, edge=edge, error=error):
                        self.fixture(self.root / ("%s-%s-%s" % (step, edge, error.__name__)))
                        if not absent:
                            self.make_store()
                        before = self.clients()
                        if rollback:
                            self.a.forward()
                        mark = self.a.mark

                        def stop(direction, name, when):
                            mark(direction, name, when)
                            if (name, when) == (step, edge):
                                raise error("interrupted")

                        with mock.patch.object(self.a, "mark", side_effect=stop):
                            with self.assertRaises(error):
                                (self.a.rollback if rollback else self.a.forward)()
                        if self.journal.exists():
                            self.a.rollback()
                            self.assertEqual(self.data()["status"], "rolled-back")
                            self.a.rollback()
                        self.assertEqual(self.clients(), before)
                        if absent:
                            self.assertFalse(self.db.parent.exists())
                            self.a.migrate.assert_not_called()
                        else:
                            self.assertEqual(self.m.db.version(self.db), 2)
                            with contextlib.closing(sqlite3.connect(self.db)) as c:
                                self.assertEqual(self.m.db.digest(c), self.before)
                            self.assertFalse(self.bak.exists())

    def test_T5_activation_failures_and_kills(self):
        self.run_table(False, False)

    def test_T6_restore_failures_and_kills(self):
        self.run_table(True, False)

    def test_T7_absent_activation(self):
        self.run_table(False, True)

    def test_T7_absent_restore(self):
        self.run_table(True, True)

    def test_T7_created_later(self):
        self.a.forward()
        self.make_store()
        before = files(self.home)
        with self.assertRaisesRegex(ValueError, "appeared"):
            self.a.rollback()
        self.assertEqual(files(self.home), before)

    def test_T5_order_marks_and_dry_run(self):
        self.make_store()
        before = files(self.home)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(self.m.main(["--dry-run"]), 0)
        self.assertEqual(len(out.getvalue().splitlines()), 7)
        self.assertEqual(before, files(self.home))
        self.a.forward()
        self.assertEqual(self.calls, ["move", ("smoke", False), "launch", ("smoke", True)])
        self.assertEqual(self.data()["status"], "closed")
        self.assertEqual(self.data()["marks"], [["activate", i, side] for i in range(1, 8)
                                                 for side in ("before", "after")])
        self.assertEqual(self.journal.stat().st_mode & 0o777, 0o600)
        self.a.rollback()
        self.assertEqual(self.data()["marks"][-8:], [["rollback", name, side] for name in
                         ("store", "launchers", "plugin", "finish") for side in ("before", "after")])

    def test_T8_write_blocks_restore(self):
        self.make_store()
        self.a.forward()
        with contextlib.closing(sqlite3.connect(self.db, isolation_level=None)) as c:
            c.execute("INSERT INTO gate_jobs(job_id,state) VALUES ('new','exit')")
        before = files(self.home)
        with self.assertRaisesRegex(self.m.db.Unavailable, "gate_jobs"):
            self.a.rollback()
        self.assertEqual(before, files(self.home))

    def test_T8_reindex_and_backup_integrity(self):
        self.make_store()
        self.a.forward()
        with contextlib.closing(sqlite3.connect(self.db, isolation_level=None)) as c:
            c.execute("INSERT INTO search(rowid,title,body) VALUES(1,'one','two')")
        with contextlib.closing(sqlite3.connect(self.bak, isolation_level=None)) as c:
            c.execute("DELETE FROM gate_jobs")
        with self.assertRaisesRegex(self.m.db.Unavailable, "backup"):
            self.a.rollback()
        self.assertEqual(self.m.db.version(self.db), 3)
        with contextlib.closing(sqlite3.connect(self.bak, isolation_level=None)) as c:
            c.execute("INSERT INTO gate_jobs(job_id,state) VALUES ('initial','exit')")
        self.a.rollback()
        self.assertEqual(self.m.db.version(self.db), 2)

    def test_T9_automatic_installers_hold(self):
        m = self.m
        env = os.environ
        env["CLAUDE_PLUGIN_ROOT"] = str(m.SESSION.parent)
        for status in ("open", "rolled-back", None):
            if status:
                write(self.journal, json.dumps({"status": status, "db": str(self.db)}))
            else:
                self.journal.unlink()
                self.make_store()
            before = self.clients()
            probe = mock.patch.object(sqlite3, "connect", side_effect=AssertionError)
            with probe:
                self.assertIn("activation", m.session.refresh() or "")
            # Only an explicit install that finds no record reads the store's own schema.
            with probe if status else contextlib.nullcontext():
                with self.assertRaisesRegex(OSError, "activation"):
                    m.session.install(force=True)
                with self.assertRaisesRegex(OSError, "activation"):
                    m.harness.install(force=True)
                with mock.patch.object(m.deliver, "note") as log:
                    line, rc = self.delivery()
                    self.assertNotEqual(rc, 0)
                    self.assertIn("activation", line + str(log.call_args))
            self.assertEqual(self.clients(), before)

    def test_T9_pins_and_missing_runner(self):
        self.make_store()
        self.a.forward()
        from claude_session import prune
        for module, tool in [(self.m.harness, "agentik-harness"), (prune, "agentik-session")]:
            share = self.share / tool
            (share / self.new).mkdir()
            with mock.patch.object(module, "processes", return_value=("empty", None)):
                rc, lines = module.prune(share, self.new, keep=1)
                self.assertEqual(rc, 0, lines)
            runner = share / self.old / tool
            self.assertTrue(runner.exists())
            runner.unlink()
            before = files(self.home)
            with self.assertRaisesRegex(ValueError, "runner"):
                self.a.rollback()
            self.assertEqual(before, files(self.home))
            write(runner, "runner")

    def test_T5_real_frozen_clients(self):
        # Use generated bundles in an archive. No operation on a real git checkout,
        # active plugin, process table or real state. Only the plugin transport is fake.
        if not (self.m.HARNESS / "_vendor/agentik_core/activation.py").exists():
            self.skipTest("build plugin bundles before integration")
        for exists in (False, True):
            with self.subTest(exists=exists):
                self.fixture(self.root / ("with-store" if exists else "without-store"))
                m = self.m
                checkout = self.home / "release"
                checkout.mkdir()
                subprocess.run(["git", "init", "-q", checkout], check=True, timeout=5)
                a = m.Activation(self.db, "example")
                a.ancestry_check = lambda: self.new
                a.claude = self.update
                a.verify_sources = lambda: None
                if exists:
                    self.make_store()
                    with contextlib.closing(sqlite3.connect(self.db, isolation_level=None)) as c:
                        c.execute("INSERT INTO repositories VALUES(1, ?, 'folder', 'now')",
                                  (str(self.home / "product"),))
                        c.execute("INSERT INTO records_names VALUES('product', 1, NULL, NULL, 'now')")
                write(self.bin / "ps", "#!/bin/sh\nexit 1\n")
                (self.bin / "ps").chmod(0o755)
                write(self.bin / "agentik-spec", '#!/bin/sh\nexec /usr/bin/python3 -IB "' +
                      str(m.SPEC / "agentik-spec") + '" "$@"\n')
                (self.bin / "agentik-spec").chmod(0o755)
                os.environ["PATH"] = str(self.bin) + os.pathsep + os.environ["PATH"]
                before = self.clients()
                outside = {p: files(p) for p in self.root.iterdir() if p != self.home}
                with mock.patch.object(m, "ROOT", checkout), mock.patch.object(
                        tempfile, "tempdir", str(self.home)):
                    a.forward()
                    self.assertEqual(self.data()["status"], "closed")
                    self.assertEqual(self.db.exists(), exists)
                    installer = (COMMONS / "scripts/agentik_install.py").read_bytes()
                    for tree in a.trees.values():
                        self.assertEqual((tree / "agentik_install.py").read_bytes(), installer)
                    if exists:
                        self.assertEqual(m.db.version(self.db), 3)
                        self.assertIsNone(m.activation.hold(os.environ))
                    a.rollback()
                self.assertEqual(self.clients(), before)
                self.assertEqual(outside, {p: files(p) for p in self.root.iterdir() if p != self.home})

    def test_T5_export_must_refuse_other_failures(self):
        a = self.m.Activation(self.db, "example")
        for code in ("store_unavailable", "product_unresolved", "snapshot_too_large"):
            body = json.dumps({"schema": "agentik.snapshot/2", "ok": False, "error": {"code": code}})
            with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess(
                    [], 2, body, "")):
                if code == "product_unresolved":
                    self.assertFalse(a.run(["test"], export=True))
                else:
                    with self.assertRaises(ValueError):
                        a.run(["test"], export=True)

    def test_T10_ancestry_first(self):
        for why in ("final-tag-not-ancestor", "not-ancestor"):
            before = files(self.home)
            with mock.patch.object(self.m.ancestry, "guard", return_value=self.m.ancestry.Guard(
                    True, 1, (why,))), contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(self.m.main(["--db", str(self.db)]), 1)
                self.assertIn(why, err.getvalue())
            self.assertEqual(files(self.home), before)

    def test_T5_preflight(self):
        m = self.m
        real = m.Activation(self.db, "example")
        with mock.patch.object(m.unattended, "status", return_value={"running": {"row": 1}}):
            with self.assertRaisesRegex(ValueError, "unattended"):
                real.idle()
        for state in ("running", "queued"):
            with mock.patch.object(m.gate, "entries", return_value=[{"id": state}]), \
                    mock.patch.object(m.gate, "is_closed", return_value=False):
                with self.assertRaisesRegex(ValueError, "gate"):
                    real.idle()
        with m.activation.exclusive(os.environ):
            with self.assertRaisesRegex(OSError, "delivery"):
                self.a.forward()
        write(self.journal, '{"status":"open"}')
        with self.assertRaisesRegex(ValueError, "open"):
            self.a.forward()
        self.journal.unlink()
        self.make_store()
        self.bak.touch()
        with self.assertRaisesRegex(m.db.BackupRefused, "already"):
            self.a.forward()
        self.bak.unlink()
        subprocess.run(["git", "init", "-q", self.db.parent], check=True, timeout=5)
        with self.assertRaisesRegex(m.db.BackupRefused, "git"):
            self.a.forward()
        self.assertFalse(self.journal.exists())

    def test_T5_mixed_clients_refused(self):
        self.make_store()
        for lib in [self.plugin / "lib", self.share / "agentik-harness" / self.old,
                    self.share / "agentik-session" / self.old]:
            path = lib / "_vendor/agentik_core/state_db.py"
            with self.subTest(path=path):
                write(path, "SCHEMA_VERSION = 3\n")
                with self.assertRaisesRegex(ValueError, "schema 3"):
                    self.a.forward()
                self.assertFalse(self.journal.exists())
                write(path, "SCHEMA_VERSION = 2\n")

    def test_T13_pin_failure_reports_command_and_resume(self):
        self.make_store()
        before = self.clients()
        self.a.forward()
        self.a.claude.side_effect = OSError("offline")
        with mock.patch.object(self.m, "Activation", return_value=self.a), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(self.m.main(["--rollback"]), 1)
        self.assertIn("claude plugin update " + self.key, err.getvalue())
        self.assertEqual(self.m.db.version(self.db), 2)
        self.assertEqual(files(self.bin), before[0])
        self.a.claude.side_effect = self.update
        self.a.rollback()
        self.assertEqual(before, self.clients())

    def test_T5_unattended_between_rows_and_second_check(self):
        m = self.m
        self.a.idle.side_effect = lambda: m.Activation.idle(self.a)
        folder = m.unattended.runs_dir(os.environ)
        ledger = folder / "2026-01-01-1/ledger.jsonl"
        write(ledger, '{"kind":"start","pid":42}\n')
        for case in ("between", "older", "unreadable", "queued later"):
            if case == "older":
                write(folder / "2026-01-01-2/ledger.jsonl", '{"kind":"stop"}\n')
            if case == "unreadable":
                ledger.unlink()
                ledger.mkdir()
            if case == "queued later":
                ledger.rmdir()
                self.a.verify_sources.side_effect = lambda: write(ledger, '{"kind":"start","pid":42}\n')
            with self.subTest(case=case), mock.patch.object(m.gate, "_alive", lambda pid: pid == 42):
                before = files(self.home)
                with self.assertRaisesRegex(ValueError, "unattended"):
                    self.a.forward()
                if case != "queued later":
                    self.assertEqual(before, files(self.home))
                self.assertFalse(self.journal.exists())

    def test_T5_recheck_gate_and_installer(self):
        m = self.m
        self.a.idle.side_effect = lambda: m.Activation.idle(self.a)
        with mock.patch.object(m.gate, "entries", side_effect=[[], [{"id": "queued"}]]), \
                mock.patch.object(m.gate, "is_closed", return_value=False):
            with self.assertRaisesRegex(ValueError, "gate"):
                self.a.forward()
        with m.harness._lock(str(self.share / "agentik-harness")):
            with self.assertRaisesRegex(ValueError, "installer busy"):
                self.a.forward()
        self.assertFalse(self.journal.exists())

    def test_T10_wrong_market_and_changed_rollback_entry(self):
        m = self.m
        repo = self.home / "release"
        subprocess.run(["git", "init", "-q", repo], check=True, timeout=5)
        for market, count in (("other", 0), ("example", 1)):
            comparison = m.ancestry.Ancestry(str(repo), self.index, "HEAD")
            comparison.check_installed(m.ancestry.read_installed(self.index), market, self.new)
            self.assertEqual(comparison.stats["plugins"], count)
            self.assertEqual([r.reason for r in comparison.refusals], ["not-ancestor"] * count)
        before = files(self.home)
        with mock.patch.object(m, "git", return_value=b'{"name":"other"}'):
            with self.assertRaisesRegex(ValueError, "marketplace"):
                self.a.forward()
        self.assertEqual(before, files(self.home))
        self.a.verify_sources.side_effect = lambda: self.entry("3" * 40)
        with self.assertRaisesRegex(ValueError, "changed"):
            self.a.forward()
        self.assertFalse(self.journal.exists())

    def test_T8_interrupted_before_digest(self):
        for mode in ("DELETE", "WAL"):
            for case in ("missing", "empty", "changed", "same"):
                with self.subTest(mode=mode, case=case):
                    self.fixture(self.root / (mode + case))
                    self.make_store()
                    with contextlib.closing(sqlite3.connect(self.db)) as conn:
                        conn.execute("PRAGMA journal_mode = " + mode)
                    with mock.patch.object(self.m.db, "_to_v3", side_effect=Killed):
                        with self.assertRaises(Killed):
                            self.a.forward()
                    self.assertTrue(self.bak.exists())
                    self.assertNotIn("digest", self.data())
                    if case == "same":
                        self.a.rollback()
                        self.assertEqual(self.data()["status"], "rolled-back")
                        self.assertEqual(self.m.db.version(self.db), 2)
                        continue
                    if case in ("missing", "empty"):
                        self.db.unlink()
                        if case == "empty":
                            self.db.touch()
                    else:
                        with contextlib.closing(sqlite3.connect(self.db, isolation_level=None)) as conn:
                            conn.execute("DELETE FROM gate_jobs")
                    before = files(self.home)
                    with self.assertRaisesRegex(self.m.db.StateError,
                                                "gate_jobs" if case != "missing" else "open"):
                        self.a.rollback()
                    self.assertEqual(before, files(self.home))

    def test_T8_invalid_migrated_evidence(self):
        self.make_store()
        self.a.forward()
        original = self.data()
        for bad in ({"digest": None}, {"backup_digest": None}, {"digest": {}},
                    {"digest": {"schema_version": "bad"}}):
            with self.subTest(bad=bad):
                write(self.journal, json.dumps(dict(original, **bad)))
                before = files(self.home)
                with self.assertRaises((self.m.db.StateError, ValueError)):
                    self.a.rollback()
                self.assertEqual(before, files(self.home))

    def test_T8_late_callback_restart(self):
        for mode in ("DELETE", "WAL"):
            self.fixture(self.root / mode)
            self.make_store()
            with contextlib.closing(sqlite3.connect(self.db)) as conn:
                conn.execute("PRAGMA journal_mode = " + mode)
            self.a.forward()
            connect = sqlite3.connect

            class Late(sqlite3.Connection):
                def backup(src, dst, **kw):
                    def step(status, remaining, total):
                        if remaining == 0:
                            raise Killed()
                    super().backup(dst, progress=step)

            with mock.patch.object(sqlite3, "connect", lambda *a, **k: connect(*a, factory=Late, **k)):
                with self.assertRaises(Killed):
                    self.a.rollback()
            self.assertEqual(self.data()["marks"][-1], ["rollback", "store", "before"])
            self.assertEqual(self.m.db.version(self.db), 2)
            self.a.rollback()
            self.assertEqual(self.data()["status"], "rolled-back")

    def test_T13_temporary_pin_and_restarts(self):
        for pinned in (True, False):
            for back in (False, True):
                for edge in ("start", "pinned", "switch", "switched", "restore", "restored", "done"):
                    with self.subTest(pinned=pinned, back=back, edge=edge):
                        self.fixture(self.root / ("%s-%s-%s" % (pinned, back, edge)))
                        data = json.loads(self.market.read_bytes())
                        if not pinned:
                            del data["plugins"][0]["source"]["sha"]
                        write(self.market, json.dumps(data, indent=2))
                        self.market.chmod(0o640)
                        original = self.m.snapshot(self.market)
                        self.a.preflight()
                        if back:
                            self.entry(self.new)
                        replace = self.m.activation.replace
                        events = []

                        def checkpoint(name):
                            events.append(name)
                            if name == edge:
                                raise Killed()

                        def change(*args):
                            first = not events
                            checkpoint("start" if first else "restore")
                            replace(*args)
                            checkpoint("pinned" if first else "restored")

                        def transport(*args):
                            if args[0] == "update":
                                checkpoint("switch")
                                self.update(*args)
                                checkpoint("switched")

                        with mock.patch.object(self.m.activation, "replace", change), \
                                mock.patch.object(self.a, "claude", transport):
                            if edge == "done":
                                self.a.switch(back)
                            else:
                                with self.assertRaises(Killed):
                                    self.a.switch(back)
                        self.a.switch(back)
                        self.assertEqual(self.a.installed()["gitCommitSha"], self.old if back else self.new)
                        self.assertEqual(self.m.snapshot(self.market), original)
                        self.assertEqual(self.a.source()[1].get("sha"), self.old if pinned else None)
                        self.a.switch(back)
                        if edge in ("done", "switched", "restore", "restored"):
                            self.a.claude.assert_not_called()

    def test_T5_export_uses_selected_store(self):
        a = self.m.Activation(self.db, "example")
        tree = self.home / "tree"
        a.trees["agentik-harness"] = tree
        folder = str(self.home / "unregistered")
        for live in (False, True):
            os.environ["AGENTIK_STATE_DB"] = str(self.home / "other.db")
            runner = ["live" if live else "staged"]
            body = dict(schema=self.m.db.SNAPSHOT_SCHEMA, ok=False, error=dict(code="product_unresolved"))
            with mock.patch.object(a, "runner", return_value=runner) as select, \
                    mock.patch.object(subprocess, "run", side_effect=[
                        subprocess.CompletedProcess([], 2, json.dumps(body), ""),
                        subprocess.CompletedProcess([], 0, "", "")]) as run:
                a.export(live, folder, False)
            select.assert_called_once_with("agentik-harness", live)
            first, second = run.call_args_list
            self.assertEqual(first.args[0], runner + ["state", "export", folder, "--db", self.db, "--json"])
            self.assertEqual(second.args[0], [self.m.PYTHON, "-IB", "-c", self.m.EXPORT, tree, self.db, folder])
            for call in (first, second):
                self.assertEqual(call.kwargs["env"]["AGENTIK_STATE_DB"], str(self.db))

    def delivery(self, relevant=True):
        d = self.m.deliver
        name = "session" if relevant else "example"
        comp = (name, "plugins/" + name, "plugins/" + name + "/plugin", name, "agentik", name)
        with mock.patch.object(d.land, "resolve_repo", return_value=str(self.home)), \
                mock.patch.object(d, "main_head", return_value=self.new), \
                mock.patch.object(d, "off_tree", return_value=None), \
                mock.patch.object(d, "hold", return_value=None), \
                mock.patch.object(d, "ancestry", return_value=0), \
                mock.patch.object(d, "components", return_value=[comp]), \
                mock.patch.object(d, "each", return_value=("ok", 0)):
            return d.turn("example", self.home, os.environ, would=True)

    def older_launchers(self):
        for tool in self.m.TOOLS:
            write(self.bin / tool, "VERSION=0.1.0\nTREE=%s\n" % shlex.quote(str(self.share / tool / self.old)))
        os.environ["CLAUDE_PLUGIN_ROOT"] = str(self.m.SESSION.parent)

    def check_update_paths(self, allowed):
        m = self.m
        self.older_launchers()
        with mock.patch.object(sqlite3, "connect", side_effect=AssertionError), \
                mock.patch.object(m.session, "_locked_install", side_effect=AssertionError) as install:
            self.assertIn("install-cli", m.session.refresh() or "")
            install.assert_not_called()
        line, rc = self.delivery()
        self.assertEqual(rc, 0 if allowed else 1, line)
        with mock.patch.object(m.session, "_locked_install", return_value={}) as install, \
                mock.patch.object(m.harness, "_freeze", side_effect=Killed):
            if allowed:
                m.session.install(force=True)
                install.assert_called_once()
                with self.assertRaises(Killed):
                    m.harness.install(force=True)
            else:
                for module in (m.session, m.harness):
                    with self.assertRaisesRegex(OSError, "activation"):
                        module.install(force=True)
                install.assert_not_called()

    def test_T9_closed_in_place_restore(self):
        self.make_store()
        self.a.forward()
        ident = self.db.stat().st_ino
        with mock.patch.object(sqlite3, "connect", side_effect=AssertionError):
            self.assertIsNone(self.m.activation.hold(os.environ))
        self.m.db.restore(self.db, self.bak, self.data()["digest"], backup_digest=self.data()["backup_digest"])
        self.assertEqual(self.db.stat().st_ino, ident)
        self.assertEqual(self.m.db.version(self.db), 2)
        self.check_update_paths(False)
        # The way the refusal names, both steps of it.
        self.assertIn("--rollback, then scripts/activate-store",
                      self.m.activation.hold(os.environ, explicit=True))
        self.a.rollback()
        self.a.record = {"marks": []}
        self.a.forward()
        self.assertEqual(self.m.db.version(self.db), 3)
        self.assertIsNone(self.m.activation.hold(os.environ, explicit=True))

    def test_another_schema_two_store_after_an_activation(self):
        """Not the copy the activation saved: a rollback refuses it, so the words name another way,
        by the clients beside it."""
        self.make_store()
        self.a.forward()
        good = self.journal.read_bytes()
        for name, version in (("another store", 3), ("a row since", 3), ("no backup", 3),
                              ("schema 2 clients", 2)):
            with self.subTest(name):
                self.journal.write_bytes(good)
                for end in ("", "-wal", "-shm"):
                    Path(str(self.db) + end).unlink(missing_ok=True)
                copy = self.bak.read_bytes()
                if name in ("a row since", "no backup"):
                    self.db.write_bytes(copy)
                else:
                    old.open(self.db).close()
                if name == "no backup":
                    self.bak.rename(self.bak.with_suffix(".away"))
                else:
                    with contextlib.closing(old.open(self.db)) as c:
                        c.execute("INSERT INTO gate_jobs(job_id,state) VALUES ('other copy','exit')")
                with contextlib.closing(old.open(self.db)) as c:
                    rows = self.m.db.digest(c)
                self.older_launchers()
                for lib in [self.plugin / "lib"] + [self.share / t / self.old for t in self.m.TOOLS]:
                    write(lib / self.m.LIBRARY, "SCHEMA_VERSION = %d\n" % version)
                    write(lib / "_vendor/agentik_core/activation.py", "")
                words = self.m.activation.hold(os.environ, explicit=True)
                self.assertNotIn("--rollback", words)
                if version == 3:
                    self.assertIn("move %s aside with its -wal and -shm" % self.db, words)
                    moved = str(self.db) + ".aside"
                    for end in ("", "-wal", "-shm"):
                        Path(moved + end).unlink(missing_ok=True)
                        if os.path.lexists(str(self.db) + end):
                            os.replace(str(self.db) + end, moved + end)
                    self.m.activation.require(os.environ, explicit=True)
                    with contextlib.closing(old.open(moved)) as c:
                        self.assertEqual(self.m.db.digest(c), rows)
                    self.m.db.open(self.db, create=True).close()        # the next import's store
                else:
                    self.assertIn("move %s aside" % self.bak, words)
                    self.assertIn("then run scripts/activate-store", words)
                    self.bak.rename(self.bak.with_suffix(".away"))
                    (self.bin / "akt").unlink()     # the fixture's launch makes it anew
                    self.a.record = {"marks": []}
                    self.a.forward()
                    self.assertEqual(self.m.db.version(self.db), 3)
                    self.assertEqual(self.data()["backup_digest"], rows)
                self.assertIsNone(self.m.activation.hold(os.environ, explicit=True))
                away = self.bak.with_suffix(".away")
                if away.exists():
                    away.replace(self.bak)

    def test_another_db_at_schema_two_names_no_move_of_the_environments_store(self):
        """Review 2 of row s2-store-upgrade, F1, as HQ ruled: `--db` on another store at schema 2
        beside schema 3 clients, with a whole schema 3 store in the environment. The words say
        that store stays at schema 2 and name no move of any store; the environment's is kept."""
        self.db.parent.mkdir(parents=True)
        self.m.db.open(self.db, create=True).close()
        self.assertEqual(self.m.db.version(self.db), 3)
        other = self.home / "elsewhere/other.db"
        other.parent.mkdir(parents=True)
        with contextlib.closing(old.open(other)) as c:
            c.execute("PRAGMA journal_mode = DELETE")
            c.execute("INSERT INTO gate_jobs(job_id,state) VALUES ('other','exit')")
        kept = files(self.db.parent)
        self.older_launchers()
        for lib in [self.plugin / "lib"] + [self.share / t / self.old for t in self.m.TOOLS]:
            write(lib / self.m.LIBRARY, "SCHEMA_VERSION = 3\n")
        harness = self.share / "agentik-harness" / self.old / "_vendor/agentik_core/activation.py"
        for vendored in (True, False):                  # the clients past it; a harness to import
            with self.subTest(vendored=vendored):
                if vendored:
                    for t in self.m.TOOLS:
                        write(self.share / t / self.old / "_vendor/agentik_core/activation.py", "")
                else:
                    harness.unlink()
                with self.assertRaisesRegex(ValueError, "schema 3 beside schema 2") as caught:
                    self.m.Activation(other, "example").forward()
                words = str(caught.exception)
                self.assertIn("%s stays at schema 2 beside these clients" % other, words)
                for told in (str(self.db), "aside", "import-rows", "moves it"):
                    self.assertNotIn(told, words)
                self.assertEqual(files(self.db.parent), kept)
                self.assertEqual(self.m.db.version(other), 2)
                self.assertFalse(self.journal.exists())

    TAKES_OVER = "run install-cli, which takes a schema 3 store over"

    def words_at_three(self, db):
        """`activate-store --db db` as the owner runs it: its exit code and what it prints."""
        with mock.patch.object(self.m.Activation, "ancestry_check", return_value=self.new), \
                mock.patch.object(self.m.Activation, "idle"), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            rc = self.m.main(["--db", str(db), "--market", "example"])
        return rc, err.getvalue()

    def standing(self, *stores):
        """The record, each store's folder and the launchers, to the byte. A WAL store's `-shm` is
        SQLite's shared index of it, which any reader writes, and is left out."""
        return ([{k: v for k, v in files(Path(p).parent).items() if not k.name.endswith("-shm")}
                 for p in stores],
                self.journal.read_bytes() if self.journal.exists() else None, self.clients())

    def at_three(self):
        """The environment's store made at schema 3 beside clients at schema 3."""
        self.db.parent.mkdir(parents=True)
        self.m.db.open(self.db, create=True).close()
        for lib in [self.plugin / "lib"] + [self.share / t / self.old for t in self.m.TOOLS]:
            write(lib / self.m.LIBRARY, "SCHEMA_VERSION = 3\n")

    def test_another_store_at_schema_three_has_nothing_to_do(self):
        """Review 1 of batch 0101-2, F1, row 1: `--db` on another store at schema 3, beside the
        environment's activated store, names no record and no install, and changes nothing."""
        self.make_store()
        before = self.clients()
        self.a.forward()
        other = self.home / "elsewhere/other.db"
        other.parent.mkdir(parents=True)
        self.m.db.open(other, create=True).close()
        kept = self.standing(self.db, other)
        rc, words = self.words_at_three(other)
        self.assertEqual(rc, 1, words)
        self.assertIn("%s is at schema 3 already and is not the environment's store, so this script "
                      "has nothing to do for it" % other, words)
        for told in ("install", "journal", "aside", "--rollback"):
            self.assertNotIn(told, words)
        self.assertEqual(self.standing(self.db, other), kept)
        self.a.record = {"marks": []}
        self.a.rollback()                                   # the activation is still its own
        self.assertEqual(self.data()["status"], "rolled-back")
        self.assertEqual(self.m.db.version(self.db), 2)
        with contextlib.closing(sqlite3.connect(self.db)) as c:
            self.assertEqual(self.m.db.digest(c), self.before)
        self.assertEqual(self.clients(), before)

    def test_a_completed_activation_has_nothing_to_do(self):
        """Row 3, by an activation: run again after it closed, its backup beside the store."""
        self.make_store()
        before = self.clients()
        self.a.forward()
        kept = self.standing(self.db)
        for db in (self.db, self.db.parent / "../agentik/state.db"):
            with self.subTest(db=db):
                rc, words = self.words_at_three(db)
                self.assertEqual(rc, 1, words)
                self.assertIn("%s is at schema 3 and its activation is complete, there is nothing "
                              "to do" % Path(db).absolute(), words)
                for told in ("install", "journal", "aside", "--rollback"):
                    self.assertNotIn(told, words)
                self.assertEqual(self.standing(self.db), kept)
        self.a.record = {"marks": []}
        self.a.rollback()
        self.assertEqual(self.m.db.version(self.db), 2)
        self.assertEqual(self.clients(), before)

    def test_a_taken_over_store_has_nothing_to_do(self):
        """Row 3, by an install's takeover; the same store by a hard link is the same store."""
        self.at_three()
        self.m.activation.require(os.environ, explicit=True)
        self.assertEqual(self.data()["marks"], [self.m.activation.TAKEN])
        link = self.home / "elsewhere/state.db"
        link.parent.mkdir(parents=True)
        os.link(self.db, link)
        kept = self.standing(self.db)
        for db in (self.db, link):
            with self.subTest(db=db):
                rc, words = self.words_at_three(db)
                self.assertEqual(rc, 1, words)
                self.assertIn("%s is at schema 3 and its activation is complete, there is nothing "
                              "to do" % db, words)
                for told in ("install", "journal", "aside", "--rollback"):
                    self.assertNotIn(told, words)
                self.assertEqual(self.standing(self.db), kept)
        with self.assertRaisesRegex(ValueError, "no activation to roll back"):
            self.a.rollback()
        self.assertEqual(self.standing(self.db), kept)

    def activate_as(self, db):
        """An activation carried through with `--db db`, the store migrated under that name."""
        act = self.m.Activation(db, "example")
        for name in ("ancestry_check", "idle", "verify_sources", "stage", "smoke", "launch", "claude"):
            setattr(act, name, getattr(self.a, name))
        act.migrate = lambda: self.m.db.migrate(db, self.m.activation.activation_writer(os.environ, db))
        act.forward()
        return act

    def test_an_activation_under_another_name_of_the_store_has_nothing_to_do(self):
        """Review 2 of batch 0101-2, F1: an activation given another name of the environment's
        store is complete at a second run, since its record is asked about its own path."""
        for name in ("folder-link", "case", "env-link"):
            with self.subTest(name):
                self.fixture(self.root / name)
                real, asked = self.db, None
                if name == "folder-link":
                    asked = self.home / "ln/state.db"
                    asked.parent.symlink_to(self.db.parent)
                elif name == "case":
                    asked = Path(str(self.db).replace("/state/agentik", "/STATE/Agentik"))
                else:
                    real = asked = self.home / "disk/agentik/state.db"
                    link = self.home / "link/state.db"
                    link.parent.mkdir(parents=True)
                    link.symlink_to(real)
                    patch = mock.patch.dict(os.environ, AGENTIK_STATE_DB=str(link))
                    patch.start()
                    self.addCleanup(patch.stop)
                real.parent.mkdir(parents=True)
                with contextlib.closing(old.open(real)) as c:
                    c.execute("PRAGMA journal_mode = DELETE")
                    c.execute("INSERT INTO gate_jobs(job_id,state) VALUES ('initial','exit')")
                    rows = self.m.db.digest(c)
                if not asked.exists():
                    self.skipTest("this volume tells case apart")
                self.assertTrue(self.m.activation.same_store(asked, self.m.activation.store_path(os.environ)))
                self.assertNotEqual(str(asked), self.m.activation.store_path(os.environ))
                before = self.clients()
                act = self.activate_as(asked)
                self.assertEqual((self.data()["status"], self.data()["db"]), ("closed", str(asked)))
                kept = self.standing(real)
                rc, words = self.words_at_three(asked)
                self.assertEqual(rc, 1, words)
                self.assertIn("%s is at schema 3 and its activation is complete, there is nothing "
                              "to do" % asked, words)
                for told in ("install", "journal", "aside", "--rollback", str(self.journal)):
                    self.assertNotIn(told, words)
                self.assertEqual(self.standing(real), kept)
                act.record = {"marks": []}
                act.rollback()
                self.assertEqual(self.data()["status"], "rolled-back")
                self.assertEqual(self.m.db.version(real), 2)
                with contextlib.closing(sqlite3.connect(real)) as c:
                    self.assertEqual(self.m.db.digest(c), rows)
                self.assertEqual(self.clients(), before)

    def test_any_other_record_is_moved_aside_for_the_install(self):
        """Row 4: a record that install-cli holds on is named, as before this round."""
        self.at_three()
        self.m.activation.require(os.environ, explicit=True)
        good = self.data()
        other = self.home / "standing/other.db"             # a store that stands is still another
        other.parent.mkdir(parents=True)
        self.m.db.open(other, create=True).close()
        for name, change in (("rolled back", dict(status="rolled-back")),
                             ("another store", dict(db=str(self.home / "elsewhere/other.db"))),
                             ("another store that stands", dict(db=str(other))),
                             ("another home", dict(home=str(self.root))),
                             ("incomplete", dict(marks=[["activate", 6, "after"]]))):
            with self.subTest(name):
                self.journal.write_text(json.dumps(dict(good, **change)))
                self.assertIsNotNone(self.m.activation.hold(os.environ, explicit=True))
                rc, words = self.words_at_three(self.db)
                self.assertEqual(rc, 1, words)
                self.assertIn("at schema 3; %s, after moving any activation record at %s aside"
                              % (self.TAKES_OVER, self.journal), words)

    def test_a_schema_three_store_is_an_installs_to_take_over(self):
        """Row 2: the environment's store at schema 3 with no record names the install alone."""
        self.db.parent.mkdir(parents=True)
        self.m.db.open(self.db, create=True).close()
        with self.assertRaisesRegex(ValueError, "at schema 3; %s$" % self.TAKES_OVER):
            self.a.forward()
        rc, words = self.words_at_three(self.db)
        self.assertEqual(rc, 1, words)
        self.assertNotIn("journal", words)
        self.assertFalse(self.journal.exists())
        for lib in [self.plugin / "lib"] + [self.share / t / self.old for t in self.m.TOOLS]:
            write(lib / self.m.LIBRARY, "SCHEMA_VERSION = 3\n")
        before = self.clients()
        self.m.activation.require(os.environ, explicit=True)
        self.assertEqual(self.data()["status"], "closed")
        record = self.journal.read_bytes()
        with self.assertRaisesRegex(ValueError, "no activation to roll back"):
            self.a.rollback()
        self.assertEqual((self.journal.read_bytes(), self.clients()), (record, before))
        self.assertIsNone(self.m.activation.hold(os.environ))

    def test_a_newer_store_set_aside_as_told_keeps_its_last_rows(self):
        """A killed writer's committed row is in the -wal: a store moved without it loses the row."""
        self.db.parent.mkdir(parents=True)
        self.m.db.open(self.db, create=True).close()
        with subprocess.Popen([sys.executable, "-c", WRITER, str(self.db)],
                              stdout=subprocess.PIPE, text=True) as writer:
            self.assertEqual(writer.stdout.readline().strip(), "up")
            writer.kill()
        self.assertGreater(Path(str(self.db) + "-wal").stat().st_size, 0)
        with self.assertRaises(ValueError) as stopped:
            self.a.forward()
        words = str(stopped.exception)
        self.assertIn("%s is at schema 4; " % self.db, words)
        said = re.search("move (it|%s) aside( with its -wal and -shm)?" % re.escape(str(self.db)), words)
        self.assertIsNotNone(said, words)
        moved = str(self.db) + ".aside"
        for end in ("", "-wal", "-shm") if said[2] else ("",):
            if os.path.lexists(str(self.db) + end):
                os.replace(str(self.db) + end, moved + end)
        self.a.record = {"marks": []}
        self.a.forward()                                    # as the words say, and no store stands
        self.assertEqual(self.data()["status"], "closed")
        self.m.db.open(self.db, create=True).close()        # the next import's store
        with contextlib.closing(sqlite3.connect(moved)) as c:
            self.assertEqual(c.execute("SELECT max(version) FROM schema_version").fetchone(), (4,))
            self.assertEqual(c.execute("SELECT job_id FROM gate_jobs").fetchall(), [("last",)])

    def test_T9_first_creation_and_wal(self):
        self.a.forward()
        self.assertIsNone(self.m.activation.hold(os.environ))
        self.db.parent.mkdir(parents=True)
        with contextlib.closing(self.m.db.open(self.db, create=True)) as c:
            c.execute("INSERT INTO gate_jobs(job_id,state) VALUES ('first','exit')")
            self.check_update_paths(True)
        self.check_update_paths(True)
        with self.assertRaisesRegex(ValueError, "appeared"):
            self.a.rollback()

    def test_T9_schema_three_activity(self):
        self.make_store()
        self.a.forward()
        with contextlib.closing(sqlite3.connect(self.db, isolation_level=None)) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("INSERT INTO gate_jobs(job_id,state) VALUES ('first','exit')")
            self.assertGreater(Path(str(self.db) + "-wal").stat().st_size, 0)
            self.check_update_paths(True)
        self.check_update_paths(True)

    def test_T9_unrelated_clients(self):
        write(self.journal, '{"status":"open"}')
        self.assertEqual(self.delivery(relevant=False), ("ok", 0))
        m = self.m
        conf = dict(m.harness.names(), tool_name="agentik-agents")
        with mock.patch.object(m.harness, "names", return_value=conf), \
                mock.patch.object(m.harness, "_freeze", side_effect=Killed), self.assertRaises(Killed):
            m.harness.install(force=True)

    def test_T9_pin_env(self):
        self.a.forward()
        self.a.rollback()
        from claude_session import prune
        env = dict(os.environ)
        os.environ["XDG_STATE_HOME"] = str(self.home / "other")
        for module, tool in [(self.m.harness, "agentik-harness"), (prune, "agentik-session")]:
            share = self.share / tool
            (share / self.new).mkdir()
            with mock.patch.object(module, "processes", return_value=("empty", None)):
                rc, lines = module.prune(share, self.new, keep=1, env=env)
                self.assertEqual(rc, 0, lines)
            self.assertTrue((share / self.old / tool).exists())

    def test_T13_failed_forward_transport_then_rollback(self):
        for outcome in ("offline", "stale", "lost reply"):
            with self.subTest(outcome=outcome):
                self.fixture(self.root / outcome.replace(" ", "-"))
                data = json.loads(self.market.read_text())
                del data["plugins"][0]["source"]["sha"]
                write(self.market, json.dumps(data, indent=2))
                self.market.chmod(0o640)
                before = self.clients()
                original = self.m.snapshot(self.market)

                def transport(*args):
                    if outcome == "offline":
                        raise OSError("offline")
                    if outcome == "lost reply" and args[0] == "update":
                        self.update(*args)
                        raise OSError("lost reply")

                with mock.patch.object(self.a, "claude", transport):
                    with self.assertRaisesRegex(ValueError, "claude plugin update " + self.key):
                        self.a.forward()
                self.assertEqual(self.data()["status"], "open")
                self.assertEqual(self.a.source()[1]["sha"], self.new)
                self.a.rollback()
                self.assertEqual(before, self.clients())
                self.assertEqual(original, self.m.snapshot(self.market))

    def test_T9_wal_without_main_file_change(self):
        self.make_store()
        with contextlib.closing(sqlite3.connect(self.db, isolation_level=None)) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
        self.a.forward()
        saved = self.data()["evidence"]
        self.assertTrue(saved)
        self.assertIsNone(self.m.activation.hold(os.environ))
        with contextlib.closing(sqlite3.connect(self.db, isolation_level=None)) as conn:
            conn.execute("INSERT INTO gate_jobs(job_id,state) VALUES ('pending','exit')")
            info = self.db.stat()
            self.assertEqual(saved, [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns])
            self.check_update_paths(True)

    def test_T9_open_and_rolled_back_never_probe_standing_store(self):
        self.make_store()
        self.a.forward()
        closed = self.data()
        for status in ("open", "rolled-back"):
            with self.subTest(status=status):
                write(self.journal, json.dumps(dict(closed, status=status)))
                with mock.patch.object(sqlite3, "connect", side_effect=AssertionError):
                    self.check_update_paths(False)

    def test_T6_marker_recovery_after_interruption(self):
        self.marker_recovery(False)

    def test_T6_removed_marker_parent(self):
        self.marker_recovery(True)

    def marker_recovery(self, removed):
        for role in ("current", "legacy"):
            for form in ("absent", "file", "link"):
                with self.subTest(role=role, form=form):
                    self.fixture(self.root / (role + "-" + form + str(removed)))
                    self.make_store()
                    m = self.m
                    state = self.home / "state"
                    current = state / m.config.APP
                    legacy = state / m.config.OLD_APP
                    if role == "legacy":
                        current.rename(legacy)
                    else:
                        write(legacy / "install-needed", "leave me")
                    marker = m.config.state_dir(os.environ) / "install-needed"
                    marker.unlink()
                    if form == "link":
                        marker.symlink_to("../target")
                    if form == "file":
                        marker.write_bytes(b"prior marker\x00")
                        marker.chmod(0o640)
                    harness = state / "agentik-harness/install-needed"
                    harness.chmod(0o600)
                    saved = m.snapshot(marker)
                    other_saved = m.snapshot(harness)
                    # Stop after both installers have cleared the markers.
                    with mock.patch.object(self.a, "switch", side_effect=Killed):
                        with self.assertRaises(Killed):
                            self.a.forward()
                    self.assertIsNone(m.snapshot(marker))
                    self.assertIsNone(m.snapshot(harness))
                    self.assertEqual(self.data()["session_marker"], dict(role=role, saved=saved))
                    if role == "legacy":
                        write(current / "install-needed", "leave me")
                    alternate = (current if role == "legacy" else legacy) / "install-needed"
                    self.assertEqual(m.config.state_dir(os.environ), current)
                    if removed:
                        marker.parent.rmdir()
                        self.assertEqual(m.config.state_dir(os.environ), current if role == "legacy" else legacy)
                    else:
                        write(marker, "replacement")
                    restore = m.restore_file

                    def stop(path, value):
                        restore(path, value)
                        if path == marker:
                            raise Killed()

                    def restart():
                        a = m.Activation()
                        a.claude = self.update
                        a.rollback()

                    with mock.patch.object(m, "restore_file", stop):
                        with self.assertRaises(Killed):
                            restart()
                    restart()
                    self.assertEqual(m.snapshot(marker), saved)
                    if removed:
                        if saved is None:
                            self.assertFalse(marker.parent.exists())
                        else:
                            self.assertEqual(marker.parent.stat().st_mode & 0o777, 0o700)
                    self.assertEqual(m.snapshot(harness), other_saved)
                    self.assertEqual(alternate.read_text(), "leave me")
                    self.assertEqual(self.data()["status"], "rolled-back")

    def test_T6_invalid_recovery_refused_before_store_restore(self):
        self.make_store()
        self.a.forward()
        rec = self.data()
        other = self.home / "unrelated"
        write(other, "unchanged")
        invalid = [{k: v for k, v in rec.items() if k != "session_marker"}]
        for marker in (None, {}, {"role": "current"}, {"role": "unknown", "saved": None},
                       {"role": "legacy", "saved": {"link": ""}},
                       {"role": "current", "saved": {"mode": True, "bytes": ""}},
                       {"role": "current", "saved": {"mode": 0o600, "bytes": "?"}},
                       {"role": "legacy", "saved": None, "path": str(other)}):
            invalid.append(dict(rec, session_marker=marker))
        alternate = self.home / "elsewhere/.claude-plugin/marketplace.json"
        write(alternate, self.market.read_text())
        invalid.extend([dict(rec, market_file=str(other)), dict(rec, market_file=str(alternate)),
                        dict(rec, marks=[]),
                        dict(rec, session_path=str(other)), dict(rec, marks=rec["marks"][:-1])])
        saved = rec["files"]
        invalid.extend(dict(rec, files={k: v for k, v in saved.items() if k != path}) for path in saved)
        invalid.append(dict(rec, files={**saved, str(other): None}))
        invalid.append(dict(rec, files={**saved, str(self.bin / "akt"): {"mode": -1, "bytes": ""}}))
        for n, value in enumerate(invalid):
            with self.subTest(case=n):
                write(self.journal, json.dumps(value))
                before = files(self.home)
                with self.assertRaises(ValueError):
                    self.a.rollback()
                self.assertTrue(files(self.home) == before, "refusal changed files")

    def test_T5_changed_marker_selection_stops_before_launch(self):
        m = self.m
        current = self.home / "state" / m.config.APP
        current.rename(self.home / "state" / m.config.OLD_APP)
        marker = current / "install-needed"
        self.a.smoke.side_effect = lambda live: write(marker, "other")
        with self.assertRaisesRegex(ValueError, "marker"):
            self.a.forward()
        self.a.launch.assert_not_called()
        self.a.rollback()
        self.assertEqual(marker.read_text(), "other")

    def market_fixture(self, pinned, case):
        self.fixture(self.root / ("%s %s" % (pinned, case)))
        data = json.loads(self.market.read_bytes())
        if not pinned:
            del data["plugins"][0]["source"]["sha"]
        write(self.market, json.dumps(data, indent=2))
        self.market.chmod(0o640)
        self.make_store()
        return self.m.snapshot(self.market)

    def edit_market(self, change):
        data = json.loads(self.market.read_bytes())
        if change == "mode":
            self.market.chmod(0o600)
        elif change == "missing":
            self.market.unlink()
        elif change == "registration":
            location = self.home / "other"
            write(location / ".claude-plugin/marketplace.json", self.market.read_text())
            write(self.cfg / "plugins/known_marketplaces.json", json.dumps({
                "example": {"source": {"source": "directory"}, "installLocation": str(location)}}))
        elif change == "revision":
            self.entry("3" * 40)
        else:
            if change == "other":
                data["plugins"].append(dict(name="different", source="./different"))
            elif change == "description":
                data["description"] = "changed"
            else:
                data["plugins"][0]["source"]["sha"] = change
            write(self.market, json.dumps(data))
        return self.m.snapshot(self.market)

    def restart_rollback(self, transport=None):
        move = self.m.Activation()
        move.claude = transport or self.update
        move.rollback()

    def refused_rollback(self):
        before = files(self.home)
        with self.assertRaisesRegex(ValueError, "marketplace|entry"):
            self.restart_rollback()
        self.assertTrue(before == files(self.home), "refusal changed files")

    def test_T13_edit_before_first_switch(self):
        for pinned in (True, False):
            for change in ("description", "mode", self.new, "revision"):
                with self.subTest(pinned=pinned, change=change):
                    self.market_fixture(pinned, change)
                    changed = []
                    self.a.smoke.side_effect = lambda live: changed.append(self.edit_market(change))
                    with self.assertRaisesRegex(ValueError, "marketplace|entry"):
                        self.a.forward()
                    self.a.launch.assert_not_called()
                    self.a.claude.assert_not_called()
                    self.assertEqual(self.m.snapshot(self.market), changed[0])
                    self.refused_rollback()

    def test_T13_edit_before_closed_rollback(self):
        for pinned in (True, False):
            for change in ("other", "mode", "missing", "registration", "revision", self.old, self.new):
                with self.subTest(pinned=pinned, change=change):
                    self.market_fixture(pinned, change)
                    self.a.forward()
                    self.edit_market(change)
                    self.refused_rollback()

    def test_T13_edit_during_transport(self):
        for pinned in (True, False):
            for back in (True, False):
                for stage in ("marketplace", "update", "failed", "original"):
                    with self.subTest(pinned=pinned, back=back, stage=stage):
                        original = self.market_fixture(pinned, "%s-%s" % (back, stage))
                        if back:
                            self.a.forward()
                        changed = []

                        def transport(*args):
                            self.update(*args)
                            if args[0] == "update" and stage == "original":
                                self.m.restore_file(self.market, original)
                            elif args[0] == stage or (stage == "failed" and args[0] == "update"):
                                changed.append(self.edit_market("other"))
                                if stage == "failed":
                                    raise OSError("lost reply")

                        with mock.patch.object(self.a, "claude", side_effect=transport) as run:
                            switch = self.a.rollback if back else self.a.forward
                            if stage == "original":
                                switch()
                                self.assertEqual(self.m.snapshot(self.market), original)
                                self.assertEqual(self.a.installed()["gitCommitSha"], self.old if back else self.new)
                                continue
                            with self.assertRaisesRegex(ValueError, "claude plugin update " + self.key):
                                switch()
                            self.assertEqual(run.call_count, 1 if stage == "marketplace" else 2)
                        self.assertEqual(self.m.snapshot(self.market), changed[0])
                        self.assertEqual(self.data()["status"], "open")
                        self.refused_rollback()

    def test_T13_interrupted_forward_and_rollback(self):
        for pinned in (True, False):
            for edge in ("before", "after", "after-update"):
                with self.subTest(pinned=pinned, edge=edge):
                    original = self.market_fixture(pinned, edge)
                    before = self.clients()

                    def stop(*args):
                        self.update(*args)
                        if args[0] == "update":
                            raise Killed()

                    with mock.patch.object(self.a, "claude", side_effect=stop), self.assertRaises(Killed):
                        self.a.forward()
                    forward_pin = self.m.snapshot(self.market)
                    self.edit_market("description")
                    self.refused_rollback()
                    with self.assertRaisesRegex(ValueError, "marketplace"):
                        self.a.switch()
                    self.m.restore_file(self.market, forward_pin)
                    replace = self.m.activation.replace

                    def interrupt(path, data, mode=0o600):
                        if path == self.market and edge == "before":
                            raise Killed()
                        replace(path, data, mode)
                        if path == self.market and edge == "after":
                            raise Killed()

                    with mock.patch.object(self.m.activation, "replace", interrupt), self.assertRaises(Killed):
                        self.restart_rollback(stop)
                    self.assertEqual(self.data()["marks"][-1], ["rollback", "plugin", "before"])
                    interrupted = self.m.snapshot(self.market)
                    self.assertEqual(self.a.source()[1]["sha"], self.new if edge == "before" else self.old)
                    self.edit_market("mode")
                    self.refused_rollback()
                    self.m.restore_file(self.market, interrupted)
                    self.restart_rollback()
                    self.assertEqual(self.m.snapshot(self.market), original)
                    self.assertEqual(self.clients(), before)
                    self.assertEqual(self.data()["status"], "rolled-back")

    def test_T13_old_pin_after_completed_reverse_switch(self):
        self.market_fixture(False, "closed")
        self.a.forward()
        mark = self.a.mark

        def stop(direction, name, when):
            mark(direction, name, when)
            if name == "plugin" and when == "after":
                raise Killed()

        with mock.patch.object(self.a, "mark", side_effect=stop), self.assertRaises(Killed):
            self.a.rollback()
        self.edit_market(self.old)
        self.refused_rollback()

    def test_T13_edit_at_launcher_boundary(self):
        for back in (False, True):
            with self.subTest(back=back):
                self.market_fixture(False, "late-%s" % back)
                if back:
                    self.a.forward()
                before = files(self.bin)
                mark = self.a.mark
                changed = []

                def edit(direction, name, edge):
                    mark(direction, name, edge)
                    if name == ("launchers" if back else 6) and edge == "before":
                        changed.append(self.edit_market("other"))

                with mock.patch.object(self.a, "mark", side_effect=edit), \
                        self.assertRaisesRegex(ValueError, "marketplace"):
                    (self.a.rollback if back else self.a.forward)()
                self.assertEqual(self.m.snapshot(self.market), changed[0])
                self.assertEqual(files(self.bin), before)
                self.refused_rollback()

    def test_T13_entry_change_during_transport(self):
        for back in (False, True):
            with self.subTest(back=back):
                self.market_fixture(True, "entry-%s" % back)
                if back:
                    self.a.forward()
                with mock.patch.object(self.a, "claude", side_effect=lambda *args: self.entry("3" * 40)) as run:
                    with self.assertRaisesRegex(ValueError, "entry"):
                        (self.a.rollback if back else self.a.forward)()
                    run.assert_called_once_with("marketplace", "update", "example")
                self.assertEqual(self.a.installed()["gitCommitSha"], "3" * 40)
                self.refused_rollback()
