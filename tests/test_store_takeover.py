"""A schema 3 store that no activation made: what an explicit install takes over, and what it holds.

The first class runs the published code itself, from its commit, beside this tree's installers. Every
run has a temporary HOME."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
COMMONS = ROOT / "packages/commons"
sys.path[:0] = [str(COMMONS / "tests/fixtures"), str(COMMONS / "lib")]
import state_db_schema2 as two  # noqa: E402
from agentik_core import activation, state_db as db  # noqa: E402

PUBLISHED = "e5fefd36f"
TOOLS = ("harness", "session")
# A writer that is killed while its row is not yet in the store's own file.
WRITER = """
import sqlite3, sys, time
c = sqlite3.connect(sys.argv[1], isolation_level=None)
for line in sys.argv[2:]:
    c.execute(line)
print("up", flush=True)
time.sleep(30)
"""
ROW = "INSERT INTO gate_jobs(job_id,state) VALUES ('last','exit')"


class Killed(BaseException):
    """A cut that no handler of the code under test catches."""


def files(folder):
    """Every name below, and a digest of its bytes. A -shm is the lock memory of whoever has the
    store open, a reader too, so its name counts and its bytes do not."""
    return {str(p.relative_to(folder)): None if p.name.endswith("-shm") else
            hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.rglob("*") if p.is_file()}


class Home(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve() / "home"
        self.repo = self.home / "repo"
        self.repo.mkdir(parents=True)
        self.env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1",
                    "PYTHONDONTWRITEBYTECODE": "1"}
        self.store = self.home / ".local/state/agentik/state.db"
        self.journal = self.home / ".local/state/agentik-activation/journal.json"
        self.index = self.home / ".claude/plugins/installed_plugins.json"

    def record(self):
        return json.loads(self.journal.read_text())

    def aside(self, path, ends=("", "-wal", "-shm")):
        """What the words "move ... aside" ask for, side files included."""
        for end in ends:
            if os.path.lexists(str(path) + end):
                os.replace(str(path) + end, str(path) + ".aside" + end)

    def aside_as_told(self, text):
        """Move the store as the words say, and no other file; where it then is."""
        said = re.search("move %s aside( with its -wal and -shm)?" % re.escape(str(self.store)),
                         " ".join(text.split()))
        self.assertIsNotNone(said, text)
        self.aside(self.store, ("", "-wal", "-shm") if said[1] else ("",))
        return str(self.store) + ".aside"

    def killed(self, *lines):
        """A writer of these lines, killed."""
        with subprocess.Popen([sys.executable, "-c", WRITER, str(self.store), *lines],
                              stdout=subprocess.PIPE, text=True) as writer:
            self.assertEqual(writer.stdout.readline().strip(), "up")
            writer.kill()


class Histories(Home):
    """Both histories from the published code, through the installers a person runs."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.published = Path(folder.name)
        data = subprocess.run(["git", "-C", str(ROOT), "archive", PUBLISHED, "plugins/harness/plugin",
                               "plugins/session/plugin"], check=True, capture_output=True).stdout
        subprocess.run(["tar", "-x", "-C", folder.name], input=data, check=True)

    def setUp(self):
        super().setUp()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True, env=self.env)

    def run_tool(self, *argv):
        got = subprocess.run([str(a) for a in argv], cwd=self.repo, env=self.env, capture_output=True,
                             text=True, timeout=60)
        return got.returncode, got.stdout + got.stderr

    def install(self, root, tool):
        return self.run_tool(root / "plugins" / tool / "plugin/bin" / ("agentik-" + tool), "install-cli")

    def both(self, root):
        for tool in TOOLS:
            rc, text = self.install(root, tool)
            self.assertEqual(rc, 0, text)

    def rows(self):
        rc, text = self.run_tool(self.home / ".local/bin/agentik", "work", "import-rows")
        self.assertEqual(rc, 0, text)

    def taken(self):
        before = self.store.read_bytes()
        self.assertEqual(db.version(self.store), 3)
        self.assertFalse(self.journal.exists())
        self.both(ROOT)
        self.assertEqual(self.store.read_bytes(), before)
        rec = self.record()
        self.assertEqual((rec["status"], rec["previous"], rec["schema"], rec["db"]),
                         ("closed", 3, 3, str(self.store)))
        first = self.journal.stat().st_ino
        self.both(ROOT)
        self.assertEqual(self.journal.stat().st_ino, first)

    def test_store_made_before_any_install_of_this_version(self):
        self.both(self.published)
        self.rows()
        self.taken()
        # The published plugin runs on beside the new one: a schema 3 store is its own too.
        old = self.published / "plugins/harness/plugin/bin/agentik-harness"
        rc, text = self.run_tool(old, "work", "import-rows")
        self.assertEqual(rc, 0, text)
        self.both(ROOT)
        self.rows()

    def test_store_made_after_an_install_with_none(self):
        self.both(ROOT)
        self.rows()
        self.taken()

    def test_schema_two_beside_a_published_client_names_the_way_that_works(self):
        self.both(self.published)
        self.store.parent.mkdir(parents=True)
        two.open(self.store).close()
        for tool in TOOLS:
            rc, text = self.install(ROOT, tool)
            self.assertEqual(rc, 1, text)
            self.assertIn("agentik work import-rows", " ".join(text.split()))
        self.assertEqual(db.version(self.store), 2)
        self.rows()
        self.taken()

    def test_a_store_set_aside_as_told_keeps_its_last_rows(self):
        """A killed writer's committed row is in the -wal: a store moved without it loses the row
        at the next import."""
        later = "INSERT INTO schema_version VALUES (4, 'later', 'later')"
        self.both(ROOT)
        for make, lines, versions in ((two.open, (ROW,), [1, 2]),
                                      (lambda p: db.open(p, create=True), (ROW, later), [1, 2, 3, 4])):
            with self.subTest(versions=versions):
                self.store.parent.mkdir(parents=True, exist_ok=True)
                make(self.store).close()
                self.killed(*lines)
                self.assertGreater(Path(str(self.store) + "-wal").stat().st_size, 0)
                rc, text = self.install(ROOT, "harness")
                self.assertEqual(rc, 1, text)
                moved = self.aside_as_told(text)
                self.both(ROOT)
                self.rows()
                with contextlib.closing(sqlite3.connect(moved)) as c:
                    self.assertEqual([v for v, in c.execute(
                        "SELECT version FROM schema_version ORDER BY version")], versions)
                    self.assertEqual(c.execute("SELECT job_id FROM gate_jobs").fetchall(), [("last",)])
                shutil.rmtree(self.store.parent)

    def test_a_cut_rollback_journal_goes_by_the_verb_named(self):
        """Killed before its first sync a writer leaves a zeroed header, which no reader clears."""
        spill = ("PRAGMA cache_size = 1", "PRAGMA cache_spill = 1",
                 "UPDATE gate_jobs SET log_path = 'cut' || log_path")
        left = Path(str(self.store) + "-journal")
        self.both(ROOT)
        for name, lines in (("zeroed", (ROW,)), ("whole", spill)):
            with self.subTest(name):
                self.store.parent.mkdir(parents=True)
                with contextlib.closing(db.open(self.store, create=True)) as c:
                    c.executemany("INSERT INTO gate_jobs(job_id,state,log_path) VALUES (?,'exit',?)",
                                  [(str(i), "x" * 3000) for i in range(300)])
                    before = db.digest(c)
                    c.execute("PRAGMA journal_mode = DELETE")
                self.killed(*lines[:-1], "BEGIN IMMEDIATE", lines[-1])
                self.assertEqual(any(left.read_bytes()[:8]), name == "whole")
                rc, text = self.install(ROOT, "harness")
                self.assertEqual(rc, 1, text)
                verb, = re.findall("state.db-journal .*run `(agentik [^`]+)`", " ".join(text.split()))
                rc, text = self.run_tool(self.home / ".local/bin/agentik", *verb.split()[1:])
                self.assertEqual(rc, 0, text)
                self.assertFalse(left.exists() and left.stat().st_size)
                self.both(ROOT)
                self.assertEqual(self.record()["status"], "closed")
                with contextlib.closing(sqlite3.connect(self.store)) as c:
                    self.assertEqual(db.digest(c)["gate_jobs"], before["gate_jobs"])
                self.journal.unlink()
                shutil.rmtree(self.store.parent)


class Takeover(Home):
    def setUp(self):
        super().setUp()
        self.store.parent.mkdir(parents=True)

    def make(self, mode=None, path=None):
        with contextlib.closing(db.open(path or self.store, create=True)) as c:
            c.execute("INSERT INTO gate_jobs(job_id,state) VALUES ('first','exit')")
            if mode:
                c.execute("PRAGMA journal_mode = " + mode)

    def sql(self, *lines, path=None):
        with contextlib.closing(sqlite3.connect(path or self.store, isolation_level=None)) as c:
            for line in lines:
                c.execute(line)

    def require(self, explicit=True):
        activation.require(self.env, explicit=explicit)

    def held(self, pattern):
        """An explicit install stops, names a way, and has written nothing; the preview says the same."""
        before = files(self.home)
        shown = activation.preview(self.env)
        with self.assertRaisesRegex(OSError, pattern) as got:
            self.require()
        self.assertEqual(files(self.home), before)
        self.assertEqual(shown, "held: " + str(got.exception))
        with self.assertRaises(OSError):
            self.require(explicit=False)
        self.assertEqual(files(self.home), before)
        return str(got.exception)

    def passes(self):
        self.require()
        self.assertEqual(self.record()["status"], "closed")
        self.require()

    def launcher(self, tool, schema=3, text=None):
        tree = self.home / ".local/share" / tool / ("v%s" % schema)
        bundle = tree / "_vendor/agentik_core/state_db.py"
        bundle.parent.mkdir(parents=True, exist_ok=True)
        bundle.write_text("SCHEMA_VERSION = %s\n" % schema)
        path = self.home / ".local/bin" / tool
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("TREE=%s\n" % shlex.quote(str(tree)) if text is None else text)
        return path

    def plugin(self, schema):
        lib = self.home / "cache/session" / str(schema)
        bundle = lib / "lib/_vendor/agentik_core/state_db.py"
        bundle.parent.mkdir(parents=True, exist_ok=True)
        bundle.write_text("SCHEMA_VERSION = %s\n" % schema)
        self.index.parent.mkdir(parents=True, exist_ok=True)
        self.index.write_text(json.dumps({"version": 2, "plugins": {"session@example": [
            {"scope": "user", "installPath": str(lib), "version": "1.0.0"}]}}))

    # ---- the takeover

    def test_it_writes_the_record_and_nothing_else(self):
        for name in ("sides", "no sides", "delete", "live"):
            with self.subTest(name):
                self.journal.unlink(missing_ok=True)
                for end in ("", "-wal", "-shm"):
                    Path(str(self.store) + end).unlink(missing_ok=True)
                self.make("DELETE" if name == "delete" else None)
                if name == "no sides":
                    for end in ("-wal", "-shm"):
                        Path(str(self.store) + end).unlink(missing_ok=True)
                writer = sqlite3.connect(self.store, isolation_level=None)
                self.addCleanup(writer.close)
                if name == "live":
                    writer.execute("INSERT INTO gate_jobs(job_id,state) VALUES ('second','exit')")
                    self.assertGreater(Path(str(self.store) + "-wal").stat().st_size, 0)
                folder = self.store.parent
                before = files(folder)
                with mock.patch.object(db, "_writable", side_effect=AssertionError):
                    self.assertRegex(activation.preview(self.env), "^takeover: .*schema 3")
                    self.assertFalse(self.journal.exists())
                    self.require()
                self.assertEqual(files(folder), before)
                self.assertEqual(self.journal.stat().st_mode & 0o777, 0o600)
                self.assertEqual(os.listdir(self.journal.parent), ["journal.json"])
                self.assertIsNone(activation.preview(self.env))
                if name != "live":     # an unchanged store also lets the hook's refresh pass
                    with mock.patch.object(sqlite3, "connect", side_effect=AssertionError):
                        self.require(explicit=False)
                writer.close()

    def test_a_hook_never_does_it(self):
        self.make()
        before = files(self.home)
        with mock.patch.object(sqlite3, "connect", side_effect=AssertionError):
            with self.assertRaisesRegex(OSError, "activation record.*run install-cli"):
                self.require(explicit=False)
        self.assertEqual(files(self.home), before)

    def test_two_at_once_write_one_record(self):
        self.make()
        link, seen = os.link, []

        def second_first(src, dst, **kw):
            with mock.patch.object(os, "link", link):
                self.require()
            seen.append(self.record()["id"])
            return link(src, dst, **kw)

        with mock.patch.object(os, "link", second_first):
            self.require()
        self.assertEqual([self.record()["id"]], seen)
        self.assertEqual(os.listdir(self.journal.parent), ["journal.json"])
        # The second writer of the record can also be an activation: its open record holds.
        self.journal.unlink()

        def opened(src, dst, **kw):
            self.journal.write_text('{"status":"open"}')
            return link(src, dst, **kw)

        with mock.patch.object(os, "link", opened), self.assertRaisesRegex(OSError, "is open"):
            self.require()
        self.assertEqual(self.journal.read_text(), '{"status":"open"}')

    def test_threads_at_once(self):
        self.make()
        start, failed, ids = threading.Barrier(4), [], set()

        def one():
            try:
                start.wait(10)
                self.require()
                ids.add(self.record()["id"])
            except BaseException as err:  # noqa: BLE001
                failed.append(err)

        each = [threading.Thread(target=one) for _ in range(4)]
        [t.start() for t in each]
        [t.join(30) for t in each]
        self.assertEqual(failed, [])
        self.assertEqual(len(ids), 1)

    def test_a_cut_before_the_record_leaves_the_next_install_able(self):
        self.make()
        for name in ("link", "fsync"):
            with self.subTest(name):
                self.journal.unlink(missing_ok=True)
                before = self.store.read_bytes()
                with mock.patch.object(activation.os, name, side_effect=Killed), self.assertRaises(Killed):
                    self.require()
                self.assertFalse(self.journal.exists())
                self.assertEqual(self.store.read_bytes(), before)
                self.passes()

    def test_a_store_replaced_during_the_check_is_not_recorded(self):
        self.make()
        other = self.home / "other.db"
        self.make("DELETE", other)
        check = db.check

        def swap(path):
            check(path)
            self.aside(self.store)
            os.replace(other, self.store)

        with mock.patch.object(db, "check", swap), self.assertRaisesRegex(OSError, "changed.*again"):
            self.require()
        self.assertFalse(self.journal.exists())
        self.passes()

    def test_a_write_during_the_check_is_not_recorded(self):
        self.make("DELETE")

        @contextlib.contextmanager
        def meanwhile(conn):
            yield conn
            self.sql("INSERT INTO gate_jobs(job_id,state) VALUES ('meanwhile','exit')")

        with mock.patch.object(db, "_one_moment", meanwhile):
            with self.assertRaisesRegex(OSError, "changed during the check; stop its writer"):
                self.require()
        self.assertFalse(self.journal.exists())
        self.passes()

    def test_evidence_that_changed_during_the_check_is_not_kept(self):
        """A hook trusts the record's evidence without SQLite, so it is of the store as checked."""
        self.make("DELETE")
        check = db.check

        def then_a_write(path):
            check(path)
            self.sql("INSERT INTO gate_jobs(job_id,state) VALUES ('since','exit')")

        with mock.patch.object(db, "check", then_a_write):
            self.require()
        self.assertIsNone(self.record()["evidence"])
        with self.assertRaisesRegex(OSError, "current schema check, run install-cli"):
            self.require(explicit=False)

    def test_clients_of_an_older_schema(self):
        self.make()
        for tool in ("agentik-session", "agentik-harness", "agentik-agents"):
            path = self.launcher(tool, 2)
            words = self.held("schema 2.*move %s aside" % path)
            self.assertIn("install-cli", words)
            self.launcher(tool, 3)
        self.plugin(2)
        self.held("claude plugin update session@example")
        self.plugin(3)
        unknown = self.launcher("agentik-session", text="#!/bin/sh\n")
        self.held("which store client.*move %s aside" % unknown)
        self.aside(unknown)
        gone = self.launcher("agentik-session")
        shutil.rmtree(self.home / ".local/share/agentik-session")   # a tree that is gone writes nothing
        self.assertTrue(gone.exists())
        text = self.index.read_text()
        self.index.write_text("{")
        self.held("installed_plugins.json")
        self.index.write_text(text)
        self.passes()

    # ---- what still holds, and the way each names

    def test_schema_two(self):
        two.open(self.store).close()
        self.held("schema 2.*scripts/activate-store")
        self.assertEqual(db.version(self.store), 2)

    def test_open_and_rolled_back(self):
        self.make()
        self.journal.parent.mkdir(parents=True)
        self.journal.write_text(json.dumps({"status": "open", "db": str(self.store)}))
        self.held("is open.*scripts/activate-store --rollback")
        self.journal.write_text(json.dumps({"status": "rolled-back", "db": str(self.store)}))
        with mock.patch.object(sqlite3, "connect", side_effect=AssertionError):
            self.held("is rolled-back.*schema 3.*move %s aside" % self.journal)
        self.aside(self.journal)
        self.passes()

    def test_a_record_for_another_store_or_home_or_cut_short(self):
        self.make()
        self.passes()
        good = self.record()
        for change, words in (({"db": "/elsewhere/state.db"}, "for the store /elsewhere/state.db"),
                              ({"home": "/elsewhere"}, "for the home /elsewhere"),
                              ({"marks": []}, "incomplete"), ({"marks": None}, "incomplete")):
            with self.subTest(change):
                self.journal.write_text(json.dumps(dict(good, **change)))
                self.held("activation record.*%s.*move %s aside" % (words, self.journal))
        for text in ("{", "[]", '{"status":"other"}'):
            self.journal.write_text(text)
            self.held("activation record.*cannot be read.*move %s aside" % self.journal)
        self.aside(self.journal)
        self.passes()

    def test_a_link(self):
        real = self.home / "real.db"
        self.make(path=real)
        self.store.symlink_to(real)
        self.held("is a link.*AGENTIK_STATE_DB=%s" % real)
        self.env["AGENTIK_STATE_DB"] = str(real)
        self.passes()

    def test_damaged(self):
        def text():
            self.store.write_text("no database at all, only these words")

        def page():
            self.make("DELETE")
            data = bytearray(self.store.read_bytes())
            root = self.root_page("gate_jobs")
            data[(root - 1) * 4096:root * 4096] = b"\x55" * 4096
            self.store.write_bytes(data)

        def table():
            self.make()
            self.sql("DROP TABLE checkout_leases")

        def column():
            self.make()
            self.sql("ALTER TABLE work_items ADD COLUMN other TEXT")

        def trigger():
            self.make()
            self.sql("DROP TRIGGER findings_product")

        def extra():
            self.make()
            self.sql("CREATE TABLE other (id INTEGER)")

        def value():
            self.make()
            self.sql("PRAGMA ignore_check_constraints = ON",
                     "INSERT INTO gate_jobs(job_id,state) VALUES ('odd','none')")

        for spoil, words in ((text, "cannot be read"), (page, "integrity check"), (value, "integrity check"),
                             (table, "checkout_leases"), (column, "work_items"),
                             (trigger, "findings_product"), (extra, "other"),
                             (self.store.touch, "holds no store")):
            with self.subTest(getattr(spoil, "__name__", "empty")):
                spoil()
                self.held("%s.*move %s aside" % (words, self.store))
                self.assertFalse(self.journal.exists())
                self.aside(self.store)
                self.require()          # with the store aside, nothing holds
                self.assertFalse(self.journal.exists())

    def root_page(self, name):
        with contextlib.closing(sqlite3.connect(self.store)) as c:
            self.assertEqual(c.execute("PRAGMA page_size").fetchone()[0], 4096)
            return c.execute("SELECT rootpage FROM sqlite_master WHERE name = ?", (name,)).fetchone()[0]

    def test_newer(self):
        self.make()
        self.sql("INSERT INTO schema_version VALUES (4, 'later', 'later')")
        self.held("schema 4, newer.*release")

    def test_a_cut_write_is_taken_in_first(self):
        self.make()
        with contextlib.closing(sqlite3.connect(self.store, isolation_level=None)) as c:
            c.execute("INSERT INTO gate_jobs(job_id,state) VALUES ('second','exit')")
            data = {end: Path(str(self.store) + end).read_bytes() for end in ("", "-wal")}
        self.aside(self.store)
        for end, content in data.items():
            Path(str(self.store) + end).write_bytes(content)
        self.assertGreater(len(data["-wal"]), 0)
        self.held("-wal is not yet in the store; run `agentik work status`")
        # A reader that may make side files, as that verb's is, then reads the row.
        with contextlib.closing(db.open(self.store, readonly=True)) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM gate_jobs").fetchone()[0], 2)
        self.passes()

    @unittest.skipIf(os.geteuid() == 0, "root reads every file")
    def test_unreadable(self):
        self.make()
        self.store.chmod(0)
        before = self.store.lstat().st_mtime_ns
        for explicit in (True, False):
            with self.assertRaisesRegex(OSError, "chmod u\\+rw" if explicit else "activation"):
                self.require(explicit)
        self.assertEqual(self.store.lstat().st_mtime_ns, before)
        self.assertFalse(self.journal.exists())
        self.store.chmod(0o600)
        self.passes()

    def test_closed_record_whose_store_went_back(self):
        """The record stands and the store no longer is at schema 3."""
        self.make()
        self.passes()
        self.aside(self.store)
        two.open(self.store).close()
        self.held("schema 2")
        self.aside(self.store)
        self.store.write_text("not a store")
        self.held("move %s aside" % self.store)


if __name__ == "__main__":
    unittest.main()
