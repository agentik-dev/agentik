"""agentik_core.state_db schema 2: a records name bound to one repository (the design record's
sections 2 to 6), on temp folders only.

Stores from before names are written by `tests/fixtures/state_db_schema1.py`, the schema 1
library byte for byte, run in a child process. Every store, `HOME`, repository and `git`
wrapper lives in a temporary folder; fixtures use made-up names. Python 3.9 floor.
"""
import contextlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from agentik_core import state_db, work_cli  # noqa: E402
from tests._timing import scaled  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "state_db_schema1.py"
NOW = 1765620000.0                      # 2025-12-13T10:00:00Z
GIT = shutil.which("git") or "/usr/bin/git"
BASE_PATH = os.pathsep.join(dict.fromkeys([os.path.dirname(GIT), "/usr/bin", "/bin"]))
LOCATION_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
                 "GIT_CEILING_DIRECTORIES", "GIT_DISCOVERY_ACROSS_FILESYSTEM", "GIT_NAMESPACE")

NICE = """# Made-up wish list

## One area

| id | level | area | finding | evidence | from |
|---|---|---|---|---|---|
| n1 | S3 | tool | a made-up S3 finding | none | review 1 |
"""

# The schema 1 library in a child: argv is the fixture, the store, and a JSON list of steps.
# A step's error is its result ({"error": <type>}); the rest go on. "hex:<hex>" is bytes.
CHILD = r"""
import importlib.util, json, os, sys, time
spec = importlib.util.spec_from_file_location("state_db_schema1", sys.argv[1])
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
db = sys.argv[2]
def arg(x):
    return bytes.fromhex(x[4:]) if isinstance(x, str) and x.startswith("hex:") else x
c = None
out = []
for st in json.loads(sys.argv[3]):
    op = st[0]
    try:
        if op == "open":
            c = S.open(db); out.append("open")
        elif op == "open_ro":
            S.open(db, readonly=True).close(); out.append("open_ro")
        elif op == "import":
            out.append(S.import_hq(c, st[1], st[2], records_repo=st[3]))
        elif op == "results":
            out.append(S.import_results(c, st[1], now=st[2]))
        elif op == "sql":
            out.append(c.execute(st[1], [arg(x) for x in st[2]]).rowcount)
        elif op == "touch":
            open(st[1], "w").close(); out.append("touch")
        elif op == "await":
            end = time.time() + 60
            while not os.path.exists(st[1]) and time.time() < end:
                time.sleep(0.005)
            out.append("await")
    except Exception as e:
        out.append({"error": type(e).__name__, "msg": str(e)})
print(json.dumps(out))
"""

def prepare_legacy(path):
    """Run the historical schema 1 fixture upgrade explicitly, never via open."""
    with contextlib.closing(sqlite3.connect(path, isolation_level=None)) as conn:
        if state_db.schema_version(conn) != 1:
            return
        roots = state_db._distinct_roots(conn)
        deadline = time.monotonic() + state_db.MIGRATE_BUDGET
        if roots:
            sys.stderr.write("agentik store: moving to schema 2; reading %d import roots with git "
                             "(at most %d s, once)\n" % (len(roots), int(state_db.MIGRATE_BUDGET)))
        resolved = state_db._resolve_roots(roots, deadline)
        for lock in range(1, state_db.MIGRATE_LOCKS + 1):
            with state_db._immediate(conn):
                v = state_db.schema_version(conn)
                if v != 1:
                    state_db._current(v)
                    return
                missing = [r for r in state_db._distinct_roots(conn) if r not in resolved]
                if not missing or lock == state_db.MIGRATE_LOCKS:
                    resolved.update(dict.fromkeys(missing, "unreadable"))
                    state_db._to_v2(conn, resolved)
                    state_db._to_v3(conn, {})
                    return
            resolved.update(state_db._resolve_roots(missing, deadline))


# The schema 2 library in a child: open the store (the migration), print the version.
CHILD_V2 = r"""
import os, sys, time
sys.path.insert(0, sys.argv[1])
from agentik_core import state_db
end = time.time() + 60
while not os.path.exists(sys.argv[3]) and time.time() < end:
    time.sleep(0.001)
try:
    sys.path.insert(0, os.path.join(os.path.dirname(sys.argv[1]), "tests"))
    from test_statedb_schema2_store import prepare_legacy
    prepare_legacy(sys.argv[2])
    c = state_db.open(sys.argv[2])
    print(state_db.schema_version(c))
except Exception as e:
    print(type(e).__name__)
"""


def _folds_case(folder: Path) -> bool:
    probe = folder / "CaseProbe"
    probe.mkdir()
    try:
        return (folder / "caseprobe").exists()
    finally:
        probe.rmdir()


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        # Some subtests call setUp again. Keep each directory and its connections paired.
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.db = self.tmp / "state.db"
        self.conns = []
        self.addCleanup(self._close_connections, self.conns)
        env = {"HOME": str(self.home), "GIT_CONFIG_NOSYSTEM": "1",
               "XDG_CONFIG_HOME": str(self.home / ".config")}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        for k in LOCATION_VARS:
            os.environ.pop(k, None)

    @staticmethod
    def _close_connections(conns):
        for c in conns:
            try:
                c.close()
            except sqlite3.Error:
                pass

    def open(self, **kw):
        if self.db.exists() and not kw.get("readonly"):
            if state_db.version(self.db) == 1:
                prepare_legacy(self.db)
            elif state_db.version(self.db) == 2:
                state_db.migrate(self.db, lambda value: None)
        c = state_db.open(str(self.db), create=not kw.get("readonly"), **kw)
        self.conns.append(c)
        return c

    def git(self, cwd, *args):
        env = {"PATH": BASE_PATH, "HOME": str(self.home), "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t",
               # each repository the fixture makes starts no background repack
               "GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "maintenance.auto", "GIT_CONFIG_VALUE_0": "false",
               "GIT_CONFIG_KEY_1": "gc.auto", "GIT_CONFIG_VALUE_1": "0"}
        subprocess.run([GIT, "-C", str(cwd)] + list(args), env=env, check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def records(self, path, *, repo=False) -> Path:
        """A records folder with one parked finding (`NICE_TO_HAVE.md`), a git repository
        where `repo`."""
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)
        (path / "NICE_TO_HAVE.md").write_text(NICE)
        if repo:
            self.git(path, "init", "-q")
        return path

    def schema1(self, steps, *, check=True):
        """Run `steps` with the schema 1 library in a child; its results."""
        proc = subprocess.run([sys.executable, "-c", CHILD, str(FIXTURE), str(self.db),
                               json.dumps(steps)], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True, timeout=90)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        if check:
            errors = [r for r in out if isinstance(r, dict) and "error" in r]
            self.assertEqual(errors, [])
        return out

    def raw(self):
        c = sqlite3.connect(str(self.db))
        self.addCleanup(c.close)
        return c

    def names(self, c=None):
        c = c or self.raw()
        return {r[0]: r[1:] for r in c.execute(
            "SELECT n.name, r.identity, n.held, n.held_detail FROM records_names n "
            "LEFT JOIN repositories r ON r.id = n.repo_id")}

    def dump(self, c):
        return list(c.iterdump())


def ident(path) -> str:
    return state_db.repo_identity(str(path)).identity


# ---- R2: the DDL and the run trigger ---------------------------------------------------------

class TestR2Ddl(Base):
    def test_r2_each_statement_runs_on_a_version_1_store_holding_rows(self):
        a = self.records(self.tmp / "a" / "proj")
        self.schema1([["open"], ["import", str(a), NOW, None]])
        c = sqlite3.connect(str(self.db), isolation_level=None)
        self.addCleanup(c.close)
        c.execute("BEGIN IMMEDIATE")
        for stmt in state_db._V2 + state_db._V2_TRIGGERS:
            c.execute(stmt)
        c.execute("ROLLBACK")
        self.assertEqual(state_db.SCHEMA_VERSION, 3)
        self.assertEqual(len(state_db._V2_TRIGGERS), 5)

    def bound_store(self):
        c = self.open()
        c.execute("INSERT INTO repositories (identity, kind, first_seen_at) VALUES "
                  "('/x/a', 'folder', 't'), ('/x/b', 'folder', 't')")
        c.execute("INSERT INTO records_names (name, repo_id, bound_at) VALUES ('proj', 1, 't')")
        c.execute("INSERT INTO records_names (name, held, held_detail, bound_at) "
                  "VALUES ('old', 'unknown', 'no run', 't')")
        c.execute("INSERT INTO import_runs (started_at, source_root, dry_run, kind, "
                  "records_repo, repo_id) VALUES ('t', '/x/a', 0, 'rows', 'proj', 1)")
        return c

    def test_r2_a_rows_run_needs_its_name_bound_to_its_repository(self):
        c = self.bound_store()
        ins = ("INSERT INTO import_runs (started_at, source_root, dry_run, kind, records_repo, "
               "repo_id) VALUES ('t', 'r', 0, ?, ?, ?)")
        for bad in (("rows", "proj", 2), ("rows", "nobody", 1), ("rows", None, None),
                    ("rows", "old", None), ("results", "proj", None), ("results", None, 1)):
            with self.subTest(bad=bad), self.assertRaises(sqlite3.IntegrityError):
                c.execute(ins, bad)
        c.execute(ins, ("rows", "proj", 1))
        c.execute(ins, ("results", None, None))
        with self.assertRaises(sqlite3.IntegrityError):  # a schema 1 statement: kind 'rows'
            c.execute("INSERT INTO import_runs (started_at, source_root, dry_run) "
                      "VALUES ('t', 'r', 0)")

    def test_r2_the_checks(self):
        c = self.bound_store()
        for sql in ("INSERT INTO records_names (name, held, bound_at) VALUES ('', 'gone', 't')",
                    "INSERT INTO records_names (name, held, bound_at) "
                    "VALUES (X'70726f', 'gone', 't')",
                    "INSERT INTO repositories (identity, kind, first_seen_at) "
                    "VALUES ('/x/c' || char(0) || 'd', 'git', 't')",
                    "INSERT INTO repositories (identity, kind, first_seen_at) "
                    "VALUES ('', 'git', 't')",
                    "INSERT INTO records_names (name, repo_id, held_detail, bound_at) "
                    "VALUES ('beta', 1, 'x', 't')",
                    "INSERT INTO records_names (name, repo_id, held, bound_at) "
                    "VALUES ('beta', 1, 'gone', 't')",
                    "INSERT INTO records_names (name, bound_at) VALUES ('beta', 't')"):
            with self.subTest(sql=sql), self.assertRaises(sqlite3.IntegrityError):
                c.execute(sql)


# ---- R15: a binding does not change -----------------------------------------------------------

class TestR15Fixed(TestR2Ddl):
    def test_r15_each_change_refused_and_the_claim_passes(self):
        c = self.bound_store()
        before = self.dump(c)
        for sql in ("INSERT INTO records_names (name, repo_id, bound_at) VALUES ('proj', 2, 't')",
                    "INSERT OR REPLACE INTO records_names (name, repo_id, bound_at) "
                    "VALUES ('proj', 2, 't')",
                    "INSERT OR REPLACE INTO records_names (name, repo_id, bound_at) "
                    "VALUES ('old', 2, 't')",
                    "UPDATE records_names SET repo_id = 2 WHERE name = 'proj'",
                    "UPDATE records_names SET name = 'proj2' WHERE name = 'proj'",
                    "UPDATE records_names SET name = 'old2' WHERE name = 'old'",
                    "DELETE FROM records_names WHERE name = 'proj'",
                    "UPDATE import_runs SET kind = 'results'",
                    "UPDATE import_runs SET records_repo = 'old'",
                    "UPDATE import_runs SET repo_id = 2"):
            with self.subTest(sql=sql), self.assertRaises(sqlite3.IntegrityError):
                c.execute(sql)
            self.assertEqual(self.dump(c), before)
        c.execute("UPDATE records_names SET repo_id = 2, held = NULL, held_detail = NULL "
                  "WHERE name = 'old'")
        self.assertEqual(self.names(c)["old"], ("/x/b", None, None))


# ---- R3, R4: repo_identity --------------------------------------------------------------------

FAKE_GIT = """#!/bin/sh
case "$FAKE_GIT" in
  exit1) echo "fatal: made-up failure" >&2; exit 1;;
  sleep) exec sleep 60;;
  bytes) printf '/made-up/\\377bad\\n'; exit 0;;
  nul) printf '/made-up/a\\000b\\n'; exit 0;;
  notrepo) echo "fatal: not a git repository (or any of the parent directories): .git" >&2
           exit 128;;
esac
exit 3
"""


class TestR3Identity(Base):
    def identities(self, path, expected, refusal="enclosing repository"):
        for setting in ("default", "explicit"):
            env = {"PATH": BASE_PATH, "HOME": str(self.home), "GIT_CONFIG_NOSYSTEM": "1"}
            if setting == "explicit":
                env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="safe.bareRepository",
                           GIT_CONFIG_VALUE_0="explicit")
            before = env.copy()
            with self.subTest(path=path, setting=setting):
                if expected is None:
                    with self.assertRaisesRegex(state_db.RepoUnreadable, refusal):
                        state_db.repo_identity(path, env=env)
                else:
                    self.assertEqual(state_db.repo_identity(path, env=env), expected)
                self.assertEqual(env, before)

    def test_r3_bare_selection_with_and_without_an_enclosing_repository(self):
        self.git(self.home, "init", "-q")
        plain = self.records(self.tmp / "plain")
        self.identities(plain, state_db.Identity(str(plain), "folder"))
        for fmt in ("sha1", "sha256"):
            for suffix in ("", ".git"):
                name = fmt + suffix
                for parent in (self.tmp, self.home):
                    bare = parent / name
                    self.git(parent, "init", "-q", "--bare", "--object-format=" + fmt, name)
                    want = state_db.Identity(str(bare), "git") if parent == self.tmp else None
                    self.identities(bare, want)

    def test_r3_literal_git_keeps_checkout_metadata_and_refuses_enclosed_bare(self):
        self.git(self.home, "init", "-q")
        folds = _folds_case(self.tmp)
        for fmt in ("sha1", "sha256"):
            for parent in (self.tmp, self.home):
                for kind in ("bare", "checkout"):
                    for label, stored in (("lower", ".git"), ("upper", ".GIT")):
                        main = parent / (fmt + "-" + kind + "-" + label)
                        metadata = main / stored
                        option = "--object-format=" + fmt
                        if kind == "bare":
                            self.git(parent, "init", "-q", "--bare", option, str(metadata))
                        else:
                            self.git(parent, "init", "-q", option, str(main))
                            if stored != ".git":
                                (main / ".git").rename(metadata)
                        self.assertIn(stored, os.listdir(main))
                        literal = folds or stored == ".git"
                        want = state_db.Identity(str(metadata), "git")
                        if parent == self.home and (kind == "bare" or not literal):
                            want = None
                        refusal = ("enclosing repository.*bare source" if literal else
                                   "enclosing repository.*metadata.*working checkout")
                        for spelling in ((".git", ".GIT") if folds else (stored,)):
                            self.identities(main / spelling, want, refusal)

                        child = main / "sub"
                        child.mkdir()
                        for path in (main, child):
                            if literal:
                                self.identities(path, want, refusal)
                            elif parent == self.home:
                                # A distinct .GIT is invisible to working path discovery.
                                self.identities(path, state_db.Identity(str(parent / ".git"), "git"))
                            else:
                                self.identities(path, state_db.Identity(str(path), "folder"))

    def test_r3_refused_working_paths_stay_unbound(self):
        self.git(self.home, "init", "-q")
        top = self.home / "embedded"
        self.git(self.home, "init", "-q", "--bare", str(top / ".git"))
        child = self.records(top / "records")
        conn = self.open()
        before = self.dump(conn)
        for root in (top, child):
            with self.subTest(root=root, caller="import"):
                with self.assertRaisesRegex(state_db.RepoUnreadable, "enclosing repository"):
                    state_db.import_hq(conn, root, NOW)
                self.assertEqual(self.dump(conn), before)
            with self.subTest(root=root, caller="gate"):
                self.assertIsNone(state_db.gate_target(str(root)))
            with self.subTest(root=root, caller="backup"):
                dest = root / "backup.db"
                with mock.patch.object(tempfile, "mkstemp") as create:
                    with self.assertRaisesRegex(state_db.BackupRefused, "enclosing repository"):
                        state_db.backup(conn, dest)
                    create.assert_not_called()
                self.assertFalse(dest.exists())

    def test_r3_enclosed_metadata_uses_one_read_and_keeps_path_bytes(self):
        self.git(self.home, "init", "-q")
        main = self.records(self.home / "nested", repo=True)
        common = self.tmp / "line\nbreak\n"
        common.symlink_to(main / ".git", target_is_directory=True)
        answer = b"false\n" + os.fsencode(common) + b"\n"
        child = main / "sub"
        child.mkdir()
        for path, cwd in ((main / ".git", main), (main, main), (child, child)):
            with self.subTest(path=path):
                result = subprocess.CompletedProcess([], 0, answer)
                with mock.patch.object(subprocess, "run", return_value=result) as run:
                    self.assertEqual(state_db.repo_identity(path, timeout=2),
                                     state_db.Identity(str(main / ".git"), "git"))
                run.assert_called_once()
                args, kwargs = run.call_args
                self.assertEqual(args[0][args[0].index("-C") + 1], str(cwd))
                self.assertEqual(args[0][-3:], ["rev-parse", "--is-bare-repository",
                                                "--git-common-dir"])
                self.assertFalse(any(word.startswith("--git-dir") for word in args[0]))
                self.assertLessEqual(kwargs["timeout"], 2)

            other = os.fsencode(self.home / ".git")
            for output, error in ((b"false\n" + other + b"\n", state_db.RepoUnreadable),
                                  (b"unknown\n.\n", state_db.RepoUnreadable),
                                  (b"false\n\xff\n", state_db.InvalidEncoding)):
                result = subprocess.CompletedProcess([], 0, output)
                with self.subTest(path=path, output=output):
                    with mock.patch.object(subprocess, "run", return_value=result):
                        with self.assertRaises(error):
                            state_db.repo_identity(path)

    def test_r3_a_bare_source_inside_another_bare_repository(self):
        self.git(self.tmp, "init", "-q", "--bare", "outside")
        outside = self.tmp / "outside"
        self.git(self.tmp, "init", "-q", "--bare", "outside/inside")
        self.identities(outside / "inside", None)

    def test_r3_clones_and_linked_worktrees_under_a_home_checkout(self):
        self.git(self.home, "init", "-q")
        for fmt in ("sha1", "sha256"):
            source = self.tmp / fmt
            self.git(self.tmp, "init", "-q", "--object-format=" + fmt, fmt)
            self.git(source, "commit", "-q", "--allow-empty", "-m", "fixture")
            for separate in (False, True):
                name = fmt + ("-separate" if separate else "-ordinary")
                main, linked = self.home / name, self.home / (name + "-linked")
                common = self.home / (name + "-meta") if separate else main / ".git"
                args = ["--separate-git-dir=" + str(common)] if separate else []
                self.git(self.home, "clone", "-q", *args, str(source), str(main))
                self.git(main, "worktree", "add", "-q", "--detach", str(linked))
                want = state_db.Identity(str(common), "git")
                if separate:
                    self.identities(common, None, "enclosing repository.*metadata.*working checkout")
                else:
                    self.identities(common, want)
                for top in (main, linked):
                    (top / "sub").mkdir()
                    self.identities(top, want)
                    self.identities(top / "sub", want)

    def test_r3_one_identity_in_any_case_and_normal_form(self):
        name = unicodedata.normalize("NFC", "Caf\u00e9 Proj")
        repo = self.records(self.tmp / name, repo=True)
        want = ident(repo)
        self.assertEqual(want, os.path.join(str(self.tmp), name, ".git"))
        nfd = self.tmp / unicodedata.normalize("NFD", name)
        if not nfd.exists():
            self.skipTest("the volume tells normal forms apart")
        self.assertEqual(ident(nfd), want)
        if not _folds_case(self.tmp):
            self.skipTest("the volume tells case apart")
        self.assertEqual(ident(self.tmp / name.upper()), want)
        self.assertEqual(state_db.repo_identity(str(self.tmp / name.lower())).kind, "git")

    def test_r3_a_folder_in_another_case_is_one_identity(self):
        if not _folds_case(self.tmp):
            self.skipTest("the volume tells case apart")
        folder = self.records(self.tmp / "Proj")
        self.assertEqual(state_db.repo_identity(str(self.tmp / "proj")),
                         state_db.Identity(str(folder), "folder"))

    def test_r3_a_linked_worktree_gives_its_main_repository(self):
        main = self.records(self.tmp / "main" / "proj", repo=True)
        self.git(main, "commit", "-q", "--allow-empty", "-m", "made-up")
        self.git(main, "worktree", "add", "-q", str(self.tmp / "wt" / "proj-wt"))
        self.assertEqual(ident(self.tmp / "wt" / "proj-wt"), str(main / ".git"))
        self.assertEqual(ident(main), str(main / ".git"))

    def test_r3_a_bare_repository_and_a_plain_folder(self):
        bare = self.tmp / "bare.git"
        bare.mkdir()
        self.git(bare, "init", "-q", "--bare")
        self.assertEqual(state_db.repo_identity(str(bare)),
                         state_db.Identity(str(bare), "git"))
        plain = self.records(self.tmp / "plain")
        self.assertEqual(state_db.repo_identity(str(plain)),
                         state_db.Identity(str(plain), "folder"))


class TestR4Unreadable(Base):
    def fake(self, mode):
        b = self.tmp / "fakebin"
        b.mkdir(exist_ok=True)
        (b / "git").write_text(FAKE_GIT)
        (b / "git").chmod(0o755)
        return {"PATH": str(b) + os.pathsep + "/usr/bin:/bin", "FAKE_GIT": mode,
                "HOME": str(self.home)}

    def test_r4_a_dot_git_with_no_repository_is_unreadable(self):
        a = self.records(self.tmp / "a")
        (a / ".git").write_text("gitdir: %s\n" % (self.tmp / "missing"))
        with self.assertRaises(state_db.RepoUnreadable) as cm:
            state_db.repo_identity(str(a))
        self.assertEqual(cm.exception.code, "repo_unreadable")
        self.assertTrue(issubclass(state_db.RepoUnreadable, state_db.StateError))
        sub = a / "sub"
        sub.mkdir()
        with self.assertRaises(state_db.RepoUnreadable):
            state_db.repo_identity(str(sub))

    def test_r4_a_worktree_whose_main_checkout_moved(self):
        main = self.records(self.tmp / "main" / "proj", repo=True)
        self.git(main, "commit", "-q", "--allow-empty", "-m", "made-up")
        self.git(main, "worktree", "add", "-q", str(self.tmp / "wt"))
        os.rename(str(self.tmp / "main"), str(self.tmp / "moved"))
        with self.assertRaises(state_db.RepoUnreadable):
            state_db.repo_identity(str(self.tmp / "wt"))

    def test_r4_exit_sleep_no_git_and_128_beside_a_dot_git(self):
        a = self.records(self.tmp / "a")
        with self.assertRaises(state_db.RepoUnreadable):
            state_db.repo_identity(str(a), env=self.fake("exit1"))
        with mock.patch.object(state_db, "IDENTITY_TIMEOUT", 0.3):
            t0 = time.monotonic()
            with self.assertRaises(state_db.RepoUnreadable):
                state_db.repo_identity(str(a), env=self.fake("sleep"))
            self.assertLess(time.monotonic() - t0, scaled(4))
        empty = self.tmp / "empty"
        empty.mkdir()
        with self.assertRaises(state_db.RepoUnreadable):
            state_db.repo_identity(str(a), env={"PATH": str(empty)})
        self.assertEqual(state_db.repo_identity(str(a), env=self.fake("notrepo")).kind,
                         "folder")
        (a / ".git").mkdir()
        with self.assertRaises(state_db.RepoUnreadable):
            state_db.repo_identity(str(a), env=self.fake("notrepo"))

    def test_r4_bytes_that_are_not_text(self):
        a = self.records(self.tmp / "a")
        for mode in ("bytes", "nul"):
            with self.subTest(mode=mode), self.assertRaises(state_db.InvalidEncoding) as cm:
                state_db.repo_identity(str(a), env=self.fake(mode))
            self.assertEqual(cm.exception.code, "invalid_encoding")
        for root in (os.fsencode(str(self.tmp)) + b"/\xff", str(self.tmp) + "/a\0b",
                     str(self.tmp) + "/\udcff"):
            with self.subTest(root=root), self.assertRaises(state_db.InvalidEncoding):
                state_db.repo_identity(root, env=self.fake("exit1"))

    def test_r4_a_root_with_a_nul_and_a_lone_surrogate(self):
        root = str(self.tmp) + "/\udcff\0x"
        with self.assertRaises(state_db.InvalidEncoding) as cm:
            state_db.repo_identity(root, env=self.fake("exit1"))
        self.assertEqual(cm.exception.code, "invalid_encoding")
        self.assertIn("holds a NUL", str(cm.exception))
        self.assertIn("\\xff\\x00x", str(cm.exception))

    def test_r4_a_root_with_any_lone_surrogate(self):
        # Every lone surrogate, high or low, inside surrogateescape's U+DC80..U+DCFF or
        # outside it, alone and beside a NUL: InvalidEncoding, never UnicodeEncodeError, and
        # a message that is itself text.
        for ch in ("\ud800", "\udbff", "\udc00", "\udc7f", "\udc80", "\udfff"):
            for tail, why in (("x", "is not UTF-8"), ("\0x", "holds a NUL")):
                root = str(self.tmp) + "/" + ch + tail
                with self.subTest(ch="U+%04X" % ord(ch), nul="\0" in tail):
                    with self.assertRaises(state_db.InvalidEncoding) as cm:
                        state_db.repo_identity(root, env=self.fake("exit1"))
                    self.assertEqual(cm.exception.code, "invalid_encoding")
                    self.assertIn(why, str(cm.exception))
                    str(cm.exception).encode("utf-8")

    def test_r4_a_root_that_is_text_still_passes(self):
        folder = self.records(self.tmp / "caf\u00e9 \u00fcber")
        ident = state_db.repo_identity(str(folder), env=self.fake("notrepo"))
        self.assertEqual(ident.kind, "folder")
        self.assertTrue(os.path.samefile(ident.identity, str(folder)))

    def test_r4_location_variables_change_no_identity(self):
        repo = self.records(self.tmp / "top" / "proj", repo=True)
        (repo / "sub").mkdir()
        other = self.records(self.tmp / "other", repo=True)
        want = ident(repo)
        values = {"GIT_DIR": str(other / ".git"), "GIT_WORK_TREE": str(other),
                  "GIT_COMMON_DIR": str(other / ".git"),
                  "GIT_INDEX_FILE": str(other / ".git" / "index"),
                  "GIT_CEILING_DIRECTORIES": str(repo),
                  "GIT_DISCOVERY_ACROSS_FILESYSTEM": "0", "GIT_NAMESPACE": "other",
                  "GIT_OBJECT_DIRECTORY": str(other / "missing")}
        for var, value in values.items():
            env = dict(os.environ, **{var: value})
            kept = dict(env)
            with self.subTest(var=var):
                self.assertEqual(state_db.repo_identity(str(repo / "sub"), env=env).identity,
                                 want)
                self.assertEqual(env, kept)


# ---- P1, R16: the write path ------------------------------------------------------------------

class TestP1ImportBinds(Base):
    TABLES = ("import_runs", "work_items", "findings", "import_issues", "records_names",
              "repositories")

    def counts(self, c):
        return [c.execute("SELECT count(*) FROM %s" % t).fetchone()[0] for t in self.TABLES]

    def test_p1_each_case(self):
        c = self.open()
        a = self.records(self.tmp / "a" / "proj", repo=True)
        b = self.records(self.tmp / "b" / "proj")
        state_db.import_hq(c, str(a), NOW)                       # no record: bound
        self.assertEqual(self.names(c)["proj"], (str(a / ".git"), None, None))
        run = c.execute("SELECT kind, records_repo, repo_id FROM import_runs").fetchone()
        self.assertEqual(run, ("rows", "proj", 1))
        state_db.import_hq(c, str(a), NOW + 1)                   # bound to it: passes
        before = self.counts(c)
        for claim in (False, True):                              # another: refused
            with self.subTest(claim=claim), self.assertRaises(state_db.RecordsNameTaken) as cm:
                state_db.import_hq(c, str(b), NOW + 2, claim=claim)
            err = cm.exception
            self.assertEqual((err.code, err.name, err.bound_identity, err.held, err.identity),
                             ("records_repo_taken", "proj", str(a / ".git"), None, str(b)))
            self.assertFalse(c.in_transaction)
            self.assertEqual(self.counts(c), before)
        c.execute("INSERT INTO records_names (name, held, held_detail, bound_at) "
                  "VALUES ('beta', 'unknown', 'no run', 't')")
        before = self.counts(c)
        with self.assertRaises(state_db.RecordsNameTaken) as cm:  # held, plain: refused
            state_db.import_hq(c, str(b), NOW + 3, records_repo="beta")
        self.assertEqual((cm.exception.held, cm.exception.held_detail), ("unknown", "no run"))
        self.assertEqual(str(cm.exception), "the records name beta is held (unknown): no run")
        self.assertFalse(c.in_transaction)
        self.assertEqual(self.counts(c), before)
        state_db.import_hq(c, str(b), NOW + 4, records_repo="beta", claim=True)  # claimed
        self.assertEqual(self.names(c)["beta"], (str(b), None, None))

    def test_p1_the_identity_given_is_used(self):
        c = self.open()
        a = self.records(self.tmp / "a" / "proj")
        given = state_db.Identity("/made-up/elsewhere", "folder")
        state_db.import_hq(c, str(a), NOW, identity=given)
        self.assertEqual(self.names(c)["proj"], ("/made-up/elsewhere", None, None))

    def test_r16_park_finding_binds_and_refuses_another_repository(self):
        c = self.open()
        one = state_db.Identity("/made-up/one", "git")
        two = state_db.Identity("/made-up/two", "git")
        state_db.park_finding(c, records_repo="proj", identity=one, ext_id="n1", level="S3",
                              finding="a made-up finding", now=NOW)
        before = self.dump(c)
        with self.assertRaises(state_db.RecordsNameTaken):
            state_db.park_finding(c, records_repo="proj", identity=two, ext_id="n2",
                                  level="S3", finding="another", now=NOW)
        self.assertFalse(c.in_transaction)
        self.assertEqual(self.dump(c), before)
        state_db.park_finding(c, records_repo="proj", identity=one, ext_id="n2", level="S3",
                              finding="another", now=NOW)
        self.assertEqual(c.execute("SELECT count(*) FROM findings").fetchone()[0], 2)

    def test_r2_import_results_writes_a_results_run(self):
        c = self.open()
        gate = self.tmp / "gate"
        gate.mkdir()
        state_db.import_results(c, str(gate), now=NOW)
        self.assertEqual(c.execute("SELECT kind, records_repo, repo_id FROM import_runs")
                         .fetchall(), [("results", None, None)])


class TestP3Verb(Base):
    def run_work(self, argv):
        out, err = io.StringIO(), io.StringIO()
        env = {"HOME": str(self.home), "PATH": BASE_PATH, "TERM": "dumb",
               "XDG_STATE_HOME": str(self.home / ".local" / "state")}
        rc = work_cli.run_work(list(argv) + ["--db", str(self.db)], out=out, err=err,
                               env=env, now=NOW, cwd=str(self.tmp))
        return rc, out.getvalue(), err.getvalue()

    def test_p3_the_store_refusal_is_a_worded_exit_2(self):
        a = self.records(self.tmp / "a" / "proj")
        b = self.records(self.tmp / "b" / "beta")
        rc, out, err = self.run_work(["import-rows", str(a), "--records-repo", "beta",
                                      "--json"])
        self.assertEqual(rc, 0, out + err)
        c = self.raw()
        before = self.dump(c)
        rc, out, err = self.run_work(["import-rows", str(b), "--records-repo", "beta",
                                      "--json"])
        self.assertEqual(rc, 2, out + err)
        self.assertFalse(json.loads(out)["ok"])
        self.assertIn('"records_repo_taken"', out)
        self.assertEqual(self.dump(c), before)
        bad = self.records(self.tmp / "c" / "gamma")
        (bad / ".git").write_text("gitdir: %s\n" % (self.tmp / "missing"))
        rc, out, err = self.run_work(["import-rows", str(bad), "--json"])
        self.assertEqual(rc, 2, out + err)
        self.assertIn("repo_unreadable", out)
        self.assertEqual(self.dump(c), before)

    def test_p3_a_root_with_no_folder_name_is_refused(self):
        """The root `/` gives an empty records name: a `StateError`, exit 2, nothing written."""
        c = self.open()
        before = self.dump(c)
        with self.assertRaises(state_db.RecordsNameEmpty) as cm:
            state_db.import_hq(c, "/", NOW)
        self.assertEqual(cm.exception.code, "records_repo_empty")
        self.assertEqual(self.dump(c), before)
        rc, out, err = self.run_work(["import-rows", "/", "--json"])
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(json.loads(out)["error"]["code"], "records_repo_empty")
        self.assertEqual(self.dump(c), before)

    def test_p3_the_flag_import_claims_a_held_name(self):
        """Two unnamed runs of two repositories in one second hold both names; the import
        with `--records-repo` claims its name, and the plain import then passes."""
        one = self.records(self.tmp / "c" / "one")
        two = self.records(self.tmp / "d" / "two")
        self.schema1([["open"], ["import", str(one), NOW, None], ["import", str(two), NOW, None]])
        prepare_legacy(self.db)
        rc, out, err = self.run_work(["import-rows", str(one), "--json"])
        self.assertEqual(rc, 2, out + err)
        self.assertIn('"records_repo_taken"', out)
        self.assertEqual(json.loads(out)["error"]["held"], "unknown")
        # and the refused import moved nothing after fixture preparation
        self.assertEqual(self.raw().execute("SELECT max(version) FROM schema_version")
                         .fetchone()[0], 3)
        rc, out, err = self.run_work(["import-rows", str(one), "--records-repo", "one", "--json"])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.names()["one"], (ident(one), None, None))
        rc, out, err = self.run_work(["import-rows", str(one), "--json"])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.names()["two"][1], "unknown")


# ---- P2, P4: the read-only open and the one line ---------------------------------------------

class TestP2P4Open(Base):
    def test_p2_a_read_only_open_never_migrates(self):
        a = self.records(self.tmp / "a" / "proj")
        self.schema1([["open"], ["import", str(a), NOW, None]])
        with self.assertRaises(state_db.SchemaOld):
            self.open(readonly=True)
        self.assertEqual(self.raw().execute("SELECT max(version) FROM schema_version")
                         .fetchone()[0], 1)

    def test_p4_one_line_while_phase_a_waits(self):
        a = self.records(self.tmp / "a" / "proj")
        self.schema1([["open"], ["import", str(a), NOW, None]])
        for want in (1, 0):
            err = io.StringIO()
            with mock.patch("sys.stderr", err):
                self.open().close()
            lines = err.getvalue().splitlines()
            self.assertEqual(lines, ["agentik store: moving to schema 2; reading 1 import "
                                     "roots with git (at most 30 s, once)"][:want])
        self.db = self.tmp / "new.db"
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            self.open().close()
        self.assertEqual(err.getvalue(), "")


# ---- R5, R6: what the migration writes ---------------------------------------------------------

class TestR5Runs(Base):
    def test_r5_each_run_marked_and_named_counts_unchanged(self):
        a = self.records(self.tmp / "a" / "proj")
        b = self.records(self.tmp / "b" / "beta")
        one = self.records(self.tmp / "c" / "one")
        two = self.records(self.tmp / "d" / "two")
        g = self.records(self.tmp / "e" / "gamma")
        gate = self.tmp / "gate"
        (gate / "j1").mkdir(parents=True)
        (gate / "j1" / "result.json").write_text("{not json")
        ins = ("INSERT INTO import_runs (started_at, finished_at, source_root, dry_run, counts) "
               "VALUES (?, ?, ?, 0, ?)")
        self.schema1([
            ["open"],
            ["import", str(a), NOW, None],                     # 1 unnamed: proj
            ["import", str(b), NOW + 10, "beta"],              # 2 named: beta
            ["import", str(one), NOW + 20, None],              # 3, 4: one second
            ["import", str(two), NOW + 20, None],
            ["import", str(g), NOW + 30, None],                # 5 unnamed, beside 6
            ["results", str(gate), NOW + 30],                  # 6 a gate run
            ["sql", ins, [state_db.iso(NOW + 40), "x", str(a), "hex:ff7b"]],   # 7
            ["sql", ins, [state_db.iso(NOW + 50), "x", str(a), "not json"]],   # 8
            ["sql", ins, [state_db.iso(NOW + 60), None, str(gate), None]],      # 9
            ["sql", "INSERT INTO import_issues (run_id, kind, path) VALUES (9, ?, 'p')",
             [state_db.GATE_ISSUE]],
            ["sql", ins, [state_db.iso(NOW + 70), "x", str(a), '{"records_repo": "beta"}']],
        ])
        before = self.raw().execute("SELECT id, CAST(counts AS BLOB) FROM import_runs "
                                    "ORDER BY id").fetchall()
        self.open()
        c = self.raw()
        # schema 3's own run, after them, names the rows and jobs it could give no product
        self.assertEqual(c.execute("SELECT id, CAST(counts AS BLOB) FROM import_runs "
                                   "WHERE id <= 10 ORDER BY id").fetchall(), before)
        got = c.execute("SELECT kind, records_repo FROM import_runs WHERE id <= 10 "
                        "ORDER BY id").fetchall()
        self.assertEqual(got, [("rows", "proj"), ("rows", "beta"), ("rows", None),
                               ("rows", None), ("rows", "gamma"), ("results", None),
                               ("rows", None), ("rows", None), ("results", None),
                               ("rows", "beta")])


class TestR6Names(Base):
    def test_r6_bound_shared_gone_unknown_and_none(self):
        main = self.records(self.tmp / "m" / "proj", repo=True)
        self.git(main, "commit", "-q", "--allow-empty", "-m", "made-up")
        wt = self.tmp / "w" / "proj-wt"
        self.git(main, "worktree", "add", "-q", str(wt))
        (wt / "NICE_TO_HAVE.md").write_text(NICE)
        other = self.records(self.tmp / "o" / "proj")           # another repository, 'proj'
        one = self.records(self.tmp / "c" / "one")
        two = self.records(self.tmp / "d" / "two")
        lone = self.records(self.tmp / "e" / "lone")
        empty = self.tmp / "f" / "empty"
        empty.mkdir(parents=True)
        self.schema1([
            ["open"],
            ["import", str(main), NOW, None],                   # proj: the main repository
            ["import", str(wt), NOW + 10, None],                # proj-wt: the worktree
            ["import", str(one), NOW + 20, None],               # one second, two runs
            ["import", str(two), NOW + 20, None],
            ["import", str(lone), NOW + 30, None],
            ["import", str(other), NOW + 40, "shared-name"],
        ])
        with (lone / "NICE_TO_HAVE.md").open("a") as f:      # a row only lone writes
            f.write("| n2 | S3 | tool | another made-up finding | none | review 1 |\n")
        self.schema1([
            ["open"],
            ["import", str(lone), NOW + 50, "shared-name"],
            ["import", str(empty), NOW + 60, "no-rows"],
            ["sql", "INSERT INTO findings (records_repo, ext_id, finding, parked_at) "
                    "VALUES ('orphan', 'x', 'f', ?)", [state_db.iso(NOW + 70)]],
            ["sql", "INSERT INTO import_runs (started_at, source_root, dry_run, counts) "
                    "VALUES (?, ?, 0, ?)", [state_db.iso(NOW + 80),
                                            "hex:" + (os.fsencode(str(self.tmp)) + b"/\xff").hex(),
                                            '{"records_repo": "weird"}']],
            ["sql", "INSERT INTO findings (records_repo, ext_id, finding, parked_at) "
                    "VALUES ('weird', 'x', 'f', ?)", [state_db.iso(NOW + 80)]],
        ])
        shutil.rmtree(str(wt))                                  # the worktree removed
        self.open()
        n = self.names()
        self.assertEqual(n["proj"], (str(main / ".git"), None, None))
        self.assertEqual(n["proj-wt"], (None, "gone", str(wt)))
        self.assertEqual(n["lone"], (str(lone), None, None))
        self.assertEqual(n["shared-name"][:2], (None, "shared"))
        self.assertEqual(sorted(n["shared-name"][2].split("\n")), sorted([str(other), str(lone)]))
        for name in ("one", "two"):
            self.assertEqual(n[name][1], "unknown")
            self.assertIn(str(one), n[name][2])
            self.assertIn(str(two), n[name][2])
            self.assertIn(state_db.iso(NOW + 20), n[name][2])
        self.assertEqual(n["orphan"][1], "unknown")
        self.assertNotIn("no-rows", n)
        self.assertEqual(n["weird"][:2], (None, "gone"))
        self.assertEqual(n["weird"][2], str(self.tmp) + "/\\xff")
        c = self.raw()
        self.assertEqual(c.execute("SELECT typeof(held_detail) FROM records_names "
                                   "WHERE name = 'weird'").fetchone()[0], "text")
        # a name with no record binds on its first import; a bound one refuses another
        v2 = self.open()
        state_db.import_hq(v2, str(empty), NOW + 90, records_repo="no-rows")
        with self.assertRaises(state_db.RecordsNameTaken):
            state_db.import_hq(v2, str(other), NOW + 91)

    def test_r6_a_worktree_in_its_main_repositorys_second_holds_both(self):
        main = self.records(self.tmp / "m" / "proj", repo=True)
        self.git(main, "commit", "-q", "--allow-empty", "-m", "made-up")
        wt = self.tmp / "w" / "proj-wt"
        self.git(main, "worktree", "add", "-q", str(wt))
        (wt / "NICE_TO_HAVE.md").write_text(NICE)
        self.schema1([["open"], ["import", str(main), NOW, None],
                      ["import", str(wt), NOW, None]])
        shutil.rmtree(str(wt))
        self.open()
        n = self.names()
        self.assertEqual((n["proj"][1], n["proj-wt"][1]), ("gone", "gone"))


UNNAME = "UPDATE import_runs SET counts = json_remove(counts, '$.records_repo') WHERE id = ?"
MORE = "| n2 | S3 | tool | another made-up finding | none | review 1 |\n"


class TestR6Stores(Base):
    """R6 on the stores of the earlier reviews (review 5's E1 to E4, S2, S4, S7; review 4's J1
    and J2), each written by the schema 1 library from that review's inputs. A run the review
    made "by an earlier library" or with `--records-repo` before names were recorded is a
    named fixture import whose name is then removed from its `counts` (`UNNAME`)."""

    def migrate(self):
        v2 = self.open()
        return v2, self.names()

    def refused(self, v2, root, at, **kw):
        with self.assertRaises(state_db.RecordsNameTaken):
            state_db.import_hq(v2, str(root), at, **kw)

    def test_r6_e1_two_named_runs_one_without_rows(self):
        d = self.tmp / "e1" / "d" / "beta"
        d.mkdir(parents=True)
        c = self.records(self.tmp / "e1" / "c" / "beta")
        self.schema1([["open"], ["import", str(d), NOW, "beta"],
                      ["import", str(c), NOW + 10, "beta"]])
        v2, n = self.migrate()
        self.assertEqual(n, {"beta": (str(c), None, None)})
        (d / "NICE_TO_HAVE.md").write_text(NICE + MORE)
        self.refused(v2, d, NOW + 20)

    def test_r6_e2_a_flag_run_from_before_names_and_a_named_run(self):
        a = self.records(self.tmp / "e2" / "a" / "proj")
        b = self.records(self.tmp / "e2" / "b" / "proj")
        self.schema1([["open"], ["import", str(a), NOW, "gamma"], ["sql", UNNAME, [1]],
                      ["import", str(b), NOW + 10, "proj"]])
        v2, n = self.migrate()
        self.assertEqual(n, {"gamma": (str(a), None, None), "proj": (str(b), None, None)})
        self.refused(v2, a, NOW + 20)
        state_db.import_hq(v2, str(b), NOW + 30)

    def e3(self, counts_step):
        d = self.tmp / "e3" / "d" / "beta"
        d.mkdir(parents=True)
        b = self.records(self.tmp / "e3" / "b" / "proj")
        self.schema1([["open"], ["import", str(d), NOW, "beta"],
                      ["import", str(b), NOW + 10, "beta"], counts_step])
        return d, b

    def test_r6_e3_before_the_join_the_name_is_the_flag_runs(self):
        d, b = self.e3(["sql", UNNAME, [2]])
        v2, n = self.migrate()
        self.assertEqual(n, {"beta": (str(b), None, None)})
        (d / "NICE_TO_HAVE.md").write_text(NICE + MORE)
        self.refused(v2, d, NOW + 20)

    def test_r6_e3_after_the_join_the_name_is_shared(self):
        d, b = self.e3(["sql", UNNAME, [2]])
        (d / "NICE_TO_HAVE.md").write_text(NICE + MORE)
        self.schema1([["open"], ["import", str(d), NOW + 20, "beta"]])   # the join
        _, n = self.migrate()
        self.assertEqual(n["beta"][:2], (None, "shared"))
        self.assertEqual(n["beta"][2].split("\n"), sorted([str(b), str(d)]))

    def test_r6_e4_counts_of_ff_7b(self):
        d, b = self.e3(["sql", "UPDATE import_runs SET counts = ? WHERE id = 2", ["hex:ff7b"]])
        v2, n = self.migrate()
        self.assertEqual(self.raw().execute("SELECT records_repo FROM import_runs ORDER BY id")
                         .fetchall(), [("beta",), ("beta",)])
        self.assertEqual(n, {"beta": (str(b), None, None)})
        (d / "NICE_TO_HAVE.md").write_text(NICE + MORE)
        self.refused(v2, d, NOW + 20)

    def j(self, first):
        b = self.records(self.tmp / "j" / "b" / "proj")
        self.schema1([["open"], ["import", str(first), NOW, first.parent.name == "c" and "gamma"
                                 or "beta"], ["sql", UNNAME, [1]],
                      ["import", str(b), NOW + 10, "beta"], ["sql", UNNAME, [2]]])
        return b

    def test_r6_j1_two_flag_runs_from_before_names(self):
        c = self.records(self.tmp / "j" / "c" / "beta")
        b = self.j(c)
        v2, n = self.migrate()
        self.assertEqual(n, {"gamma": (str(c), None, None), "beta": (str(b), None, None)})
        self.refused(v2, c, NOW + 20)

    def test_r6_j2_an_unnamed_run_that_wrote_nothing(self):
        d = self.tmp / "j" / "d" / "beta"
        d.mkdir(parents=True)
        b = self.j(d)
        v2, n = self.migrate()
        self.assertEqual(n, {"beta": (str(b), None, None)})
        self.assertEqual(self.raw().execute("SELECT records_repo FROM import_runs ORDER BY id")
                         .fetchall(), [(None,), ("beta",)])
        (d / "NICE_TO_HAVE.md").write_text(NICE + MORE)
        self.refused(v2, d, NOW + 20)

    def s2(self, wt_at):
        a = self.records(self.tmp / "s2" / "a" / "proj", repo=True)
        self.git(a, "commit", "-q", "--allow-empty", "-m", "made-up")
        w = self.tmp / "s2" / "w" / "feature"
        self.git(a, "worktree", "add", "-q", str(w))
        (w / "NICE_TO_HAVE.md").write_text(NICE)
        self.schema1([["open"], ["import", str(a), NOW, None],
                      ["import", str(w), wt_at, None]])
        self.git(a, "worktree", "remove", "--force", str(w))
        return a, w

    def test_r6_s2_a_removed_worktree_one_second_apart(self):
        a, w = self.s2(NOW + 1)
        v2, n = self.migrate()
        self.assertEqual(n, {"proj": (str(a / ".git"), None, None),
                             "feature": (None, "gone", str(w))})
        state_db.import_hq(v2, str(a), NOW + 20)
        state_db.import_hq(v2, str(a), NOW + 21)

    def test_r6_s2_a_removed_worktree_in_one_second(self):
        a, w = self.s2(NOW)
        v2, n = self.migrate()
        self.assertEqual(n, {"proj": (None, "gone", str(w)), "feature": (None, "gone", str(w))})
        self.refused(v2, a, NOW + 20)
        state_db.import_hq(v2, str(a), NOW + 21, records_repo="proj", claim=True)
        state_db.import_hq(v2, str(a), NOW + 22)
        self.assertEqual(self.names()["proj"], (str(a / ".git"), None, None))

    def test_r6_s4_a_renamed_folder(self):
        p = self.records(self.tmp / "s4" / "n" / "proj")
        self.schema1([["open"], ["import", str(p), NOW, None]])
        os.rename(str(p), str(self.tmp / "s4" / "n" / "renamed"))
        _, n = self.migrate()
        self.assertEqual(n, {"proj": (None, "gone", str(p))})

    def test_r6_s4_a_deleted_other_repository(self):
        k = self.records(self.tmp / "s4" / "k" / "proj", repo=True)
        scratch = self.records(self.tmp / "s4" / "k" / "scratch", repo=True)
        self.schema1([["open"], ["import", str(k), NOW, None],
                      ["import", str(scratch), NOW + 10, None]])
        shutil.rmtree(str(scratch))
        v2, n = self.migrate()
        self.assertEqual(n, {"proj": (str(k / ".git"), None, None),
                             "scratch": (None, "gone", str(scratch))})
        state_db.import_hq(v2, str(k), NOW + 20)

    def test_r6_s7_three_record_roots_in_one_repository(self):
        mono = self.records(self.tmp / "s7" / "mono", repo=True)
        x = self.records(mono / "x" / "proj")
        y = self.records(mono / "y" / "other")
        self.schema1([["open"], ["import", str(x), NOW, None],
                      ["import", str(mono), NOW + 10, None],
                      ["import", str(y), NOW + 20, None]])
        shutil.rmtree(str(mono / "y"))
        v2, n = self.migrate()
        g = str(mono / ".git")
        self.assertEqual(n, {"proj": (g, None, None), "mono": (g, None, None),
                             "other": (None, "gone", str(y))})
        state_db.import_hq(v2, str(x), NOW + 30)
        state_db.import_hq(v2, str(mono), NOW + 31)


# ---- R7, R8: two phases, git once per root and never under the lock --------------------------

COUNTING_GIT = """#!%(py)s
import os, sqlite3, subprocess, sys
state = "free"
try:
    c = sqlite3.connect(%(db)r, timeout=0, isolation_level=None)
    c.execute("BEGIN IMMEDIATE")
    c.execute("ROLLBACK")
    c.close()
except sqlite3.OperationalError:
    state = "locked"
with open(%(log)r, "a") as f:
    f.write("%%s %%s\\n" %% (state, sys.argv[3] if len(sys.argv) > 3 else ""))
if os.environ.get("COUNTING_GIT_FAIL"):
    sys.exit(1)
os.execv(%(git)r, [%(git)r] + sys.argv[1:])
"""


class TestR7R8Migration(Base):
    def store(self, n=2):
        roots = [self.records(self.tmp / ("r%d" % i) / ("p%d" % i)) for i in range(n)]
        steps = [["open"]]
        for i, r in enumerate(roots):
            steps += [["import", str(r), NOW + 10 * i, None],
                      ["import", str(r), NOW + 10 * i + 5, None]]
        self.schema1(steps)
        return roots

    def counting(self, fail=False):
        b = self.tmp / "countbin"
        b.mkdir()
        log = self.tmp / "git.log"
        (b / "git").write_text(COUNTING_GIT % {"py": sys.executable, "db": str(self.db),
                                               "log": str(log), "git": GIT})
        (b / "git").chmod(0o755)
        os.environ["PATH"] = str(b) + os.pathsep + BASE_PATH
        if fail:
            os.environ["COUNTING_GIT_FAIL"] = "1"
        return log

    def test_r7_a_failed_statement_leaves_version_1_whole(self):
        self.store(1)
        before = self.dump(self.raw())
        with mock.patch.object(state_db, "_V2_TRIGGERS",
                               state_db._V2_TRIGGERS + ("CREATE TRIGGER broken (",)):
            with self.assertRaises(sqlite3.Error):
                self.open()
        self.assertEqual(self.dump(self.raw()), before)
        self.open()
        c = self.raw()
        after = self.dump(c)
        self.open().close()
        self.assertEqual(self.dump(c), after)
        self.assertEqual([r[0] for r in c.execute("SELECT version FROM schema_version")], [1, 2, 3])

    def test_r8_git_once_per_root_never_under_the_lock(self):
        roots = self.store(3)
        log = self.counting()
        self.open()
        lines = log.read_text().splitlines()
        self.assertEqual(sorted(lines), sorted("free %s" % r for r in roots))
        self.assertEqual(set(self.names()), {"p0", "p1", "p2"})
        self.assertTrue(all(v[0] for v in self.names().values()))

    def test_r8_a_failing_git_and_a_spent_budget_hold_names(self):
        self.store(1)
        self.counting(fail=True)
        c = self.open()
        self.assertEqual(state_db.schema_version(c), 3)
        self.assertEqual(self.names()["p0"][1], "unknown")
        self.db = self.tmp / "second.db"
        self.store(1)
        log = self.tmp / "git.log"
        log.unlink()
        with mock.patch.object(state_db, "MIGRATE_BUDGET", 0):
            self.open()
        self.assertFalse(log.exists())
        self.assertEqual(self.names()["p0"][1], "unknown")

    def test_r8_a_slow_git_ends_within_the_budget(self):
        """One call's timeout is what is left of the budget, and no call starts after it."""
        self.store(2)
        b = self.tmp / "slowbin"
        b.mkdir()
        log = self.tmp / "slow.log"
        (b / "git").write_text("#!/bin/sh\necho call >> '%s'\nexec sleep 60\n" % log)
        (b / "git").chmod(0o755)
        os.environ["PATH"] = str(b) + os.pathsep + BASE_PATH
        with mock.patch.object(state_db, "MIGRATE_BUDGET", scaled(1.0)), \
                mock.patch.object(state_db, "IDENTITY_TIMEOUT", scaled(3)):
            t0 = time.monotonic()
            c = self.open()
            spent = time.monotonic() - t0
        self.assertEqual(state_db.schema_version(c), 3)
        self.assertLess(spent, scaled(1.5))
        self.assertEqual(log.read_text().splitlines(), ["call"])
        self.assertEqual({v[1] for v in self.names().values()}, {"unknown"})

    def test_r7_b1_an_import_between_phase_a_and_the_lock(self):
        a = self.records(self.tmp / "a" / "proj")
        b = self.records(self.tmp / "b" / "proj")
        c2 = self.records(self.tmp / "c" / "proj")
        self.schema1([["open"], ["import", str(a), NOW, None]])
        real = state_db._resolve_roots
        calls = []

        def resolve(roots, deadline, env=None):
            out = real(roots, deadline, env)
            calls.append(sorted(roots))
            if len(calls) == 1:
                self.schema1([["open"], ["import", str(b), NOW + 10, "beta"]])
            return out

        with mock.patch.object(state_db, "_resolve_roots", resolve):
            v2 = self.open()
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.names()["beta"], (str(b), None, None))
        with self.assertRaises(state_db.RecordsNameTaken):
            state_db.import_hq(v2, str(c2), NOW + 20, records_repo="beta")

    def test_r7_a_store_moved_above_2_between_phase_a_and_the_lock(self):
        a = self.records(self.tmp / "a" / "proj")
        self.schema1([["open"], ["import", str(a), NOW, None]])
        real = state_db._resolve_roots

        def resolve(roots, deadline, env=None):
            out = real(roots, deadline, env)
            other = sqlite3.connect(str(self.db))
            with other:
                other.execute("INSERT INTO schema_version (version, applied_at, note) "
                              "VALUES (4, 't', 'a later library')")
            other.close()
            return out

        with mock.patch.object(state_db, "_resolve_roots", resolve), \
                self.assertRaises(state_db.TooNew):
            self.open()
        versions = [r[0] for r in self.raw().execute(
            "SELECT version FROM schema_version ORDER BY version")]
        self.assertEqual(versions, [1, 4])
        tables = {r[0] for r in self.raw().execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertNotIn("records_names", tables)

    def test_r7_a_new_root_after_each_phase_a_is_unreadable_at_the_last_lock(self):
        self.schema1([["open"], ["import", str(self.records(self.tmp / "a" / "proj")),
                                 NOW, None]])
        real = state_db._resolve_roots
        calls = []

        def resolve(roots, deadline, env=None):
            out = real(roots, deadline, env)
            calls.append(1)
            w = self.records(self.tmp / ("w%d" % len(calls)) / "x")
            self.schema1([["open"], ["import", str(w), NOW + 10 * len(calls),
                                     "w%d" % len(calls)]])
            return out

        with mock.patch.object(state_db, "_resolve_roots", resolve):
            self.open()
        self.assertEqual(len(calls), state_db.MIGRATE_LOCKS)
        n = self.names()
        self.assertEqual([n["w%d" % i][1] for i in range(1, 4)], [None, None, "unknown"])
        self.assertIn(str(self.tmp / "w3" / "x"), n["w3"][2])

    def test_r7_three_processes_at_one_instant(self):
        roots = self.store(2)
        last = self.raw().execute("SELECT max(id) FROM import_runs").fetchone()[0]
        go = self.tmp / "go"
        late = self.records(self.tmp / "late" / "p9")
        procs = [subprocess.Popen([sys.executable, "-c", CHILD_V2, str(LIB), str(self.db),
                                   str(go)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  universal_newlines=True) for _ in range(2)]
        procs.append(subprocess.Popen(
            [sys.executable, "-c", CHILD, str(FIXTURE), str(self.db),
             json.dumps([["await", str(go)], ["open"], ["import", str(late), NOW + 100, None]])],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True))
        time.sleep(0.3)
        go.touch()
        outs = [p.communicate(timeout=90) for p in procs]
        for p, (out, err) in zip(procs, outs):
            self.assertEqual(p.returncode, 0, err)
        self.assertTrue(all(o.strip() in ("3", "OperationalError") for o, _ in outs[:2]), outs)
        c = self.raw()
        self.assertEqual([r[0] for r in c.execute("SELECT version FROM schema_version")], [1, 2, 3])
        self.assertEqual(c.execute("SELECT count(*) FROM import_runs WHERE kind = 'rows' "
                                   "AND records_repo IS NULL AND id > ?", (last,)).fetchone()[0], 0)
        n = self.names()
        self.assertNotIn("shared", [v[1] for v in n.values()])
        self.assertEqual(n["p1"], (str(roots[1]), None, None))


# ---- R13: a schema 1 library on a version 2 store ----------------------------------------------

class TestR13OldLibrary(Base):
    def test_r13_open_refused_and_an_earlier_connection_cannot_import(self):
        a = self.records(self.tmp / "a" / "proj")
        (a / "history" / "rows" / "r1").mkdir(parents=True)     # one work item, id 1
        (a / "history" / "rows" / "r1" / "row.md").write_text(
            "# Row r1: a made-up row\n\n| item | value |\n|---|---|\n| repo | demo |\n"
            "| level | S2 |\n| done | |\n")
        gate = self.tmp / "gate"
        gate.mkdir()
        self.schema1([["open"], ["import", str(a), NOW, None]])
        ready, go = self.tmp / "ready", self.tmp / "go"
        child = subprocess.Popen(
            [sys.executable, "-c", CHILD, str(FIXTURE), str(self.db), json.dumps([
                ["open"], ["touch", str(ready)], ["await", str(go)],
                ["import", str(a), NOW + 10, None], ["results", str(gate), NOW + 10],
                ["sql", "UPDATE work_items SET title = 'x' WHERE id = 1", []],
                ["sql", "UPDATE findings SET finding = 'changed' WHERE id = 1", []]])],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        end = time.time() + 60
        while not ready.exists() and time.time() < end:
            time.sleep(0.01)
        self.open().close()
        before = self.raw().execute("SELECT count(*) FROM import_runs").fetchone()[0]
        go.touch()
        out, err = child.communicate(timeout=90)
        res = json.loads(out)
        self.assertEqual([r.get("error") if isinstance(r, dict) else None for r in res[3:5]],
                         ["IntegrityError", "IntegrityError"], err)
        self.assertEqual(res[5:7], [1, 1])
        c = self.raw()
        self.assertEqual(c.execute("SELECT title FROM work_items WHERE id = 1").fetchone()[0], "x")
        self.assertEqual(c.execute("SELECT count(*) FROM import_runs").fetchone()[0], before)
        self.assertEqual(c.execute("SELECT finding FROM findings").fetchone()[0], "changed")
        res = self.schema1([["open"], ["open_ro"]], check=False)
        self.assertEqual([r["error"] for r in res], ["TooNew", "TooNew"])


if __name__ == "__main__":
    unittest.main()
