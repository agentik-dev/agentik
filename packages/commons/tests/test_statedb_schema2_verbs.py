"""`agentik work import-rows` on the store's schema 2 (the design record's sections 4 and 5):
the name bound exactly, each refusal in its own words, the lock held for the binding alone.

Stores from before names are written by `tests/fixtures/state_db_schema1.py` in a child
process with each run's second given (`test_statedb_schema2_store`'s helpers). Every store,
`HOME`, repository and `git` wrapper lives in a temporary folder; fixtures use made-up names.
Python 3.9 floor, standard library alone.
"""
import io
import json
import os
import shlex
import shutil
import sqlite3
import statistics
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import test_statedb_schema2_store as s2  # noqa: E402  (packet a's fixture helpers)

state_db, work_cli = s2.state_db, s2.work_cli
NOW, NICE, UNNAME, ident = s2.NOW, s2.NICE, s2.UNNAME, s2.ident
HARNESS_LIB = str(HERE.parents[2] / "plugins" / "harness" / "plugin" / "lib")
TABLES = ("work_items", "findings", "import_runs", "records_names", "repositories")

# Two of these start at one instant: argv is lib, db, root, barrier, tag; it prints its JSON.
CHILD_AT_ONCE = r"""
import io, os, sys, time
sys.path.insert(0, sys.argv[1])
from agentik_core import work_cli
db, root, barrier, tag = sys.argv[2:6]
open(os.path.join(barrier, tag), "w").close()
end = time.time() + 20
while len(os.listdir(barrier)) < 2 and time.time() < end:
    pass
env = {"HOME": os.environ["HOME"], "PATH": os.environ["PATH"]}
sys.exit(work_cli.run_work(["import-rows", root, "--json", "--db", db], env=env, cwd=root))
"""

# A `git` first on PATH that logs each call with whether the store's write lock is held.
COUNTING_GIT = """#!%(py)s
import os, sqlite3, sys
state = "free"
try:
    c = sqlite3.connect(%(db)r, timeout=0, isolation_level=None)
    c.execute("BEGIN IMMEDIATE")
    c.execute("ROLLBACK")
    c.close()
except sqlite3.OperationalError:
    state = "locked"
with open(%(log)r, "a") as f:
    f.write(state + "\\t" + "\\t".join(sys.argv[1:]) + "\\n")
os.execv(%(git)r, [%(git)r] + sys.argv[1:])
"""


class VerbBase(s2.Base):
    def setUp(self):
        super().setUp()
        self.env = {"HOME": str(self.home), "PATH": s2.BASE_PATH, "TERM": "dumb",
                    "XDG_STATE_HOME": str(self.home / ".local" / "state")}

    def work(self, *argv, env=None, json_mode=True):
        """`agentik work <argv>` on this store: (exit, the JSON or None, all output)."""
        if self.db.exists():
            s2.prepare_legacy(self.db)
        out, err = io.StringIO(), io.StringIO()
        args = list(argv) + (["--json"] if json_mode else []) + ["--db", str(self.db)]
        rc = work_cli.run_work(args, out=out, err=err, env=self.env if env is None else env,
                               now=NOW + 1000, cwd=str(self.tmp))
        text = out.getvalue()
        doc = json.loads(text) if json_mode and text.strip() else None
        return rc, doc, text + err.getvalue()

    def ok(self, *argv):
        rc, _, text = self.work(*argv)
        self.assertEqual(rc, 0, text)

    def refused(self, *argv, code="records_repo_taken"):
        """The import refused with `code`, exit 2, nothing written; its error object. A store
        from before names is explicitly upgraded before exercising the verb."""
        if self.db.exists():
            try:
                s2.prepare_legacy(self.db)
            except state_db.StateError:
                pass
        before = self.tables()
        rc, doc, text = self.work(*argv)
        self.assertEqual(rc, 2, text)
        self.assertFalse(doc["ok"])
        self.assertEqual(doc["error"]["code"], code, text)
        self.assertEqual(self.tables(), before)
        return doc["error"]

    def tables(self):
        if not self.db.exists():
            return None
        c = sqlite3.connect(str(self.db))
        try:
            got = {t for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            return tuple(c.execute("SELECT count(*) FROM %s" % t).fetchone()[0]
                         if t in got else None for t in TABLES)
        finally:
            c.close()

    def repo(self, path, *, nice=True) -> Path:
        """A git repository holding a committed `NICE_TO_HAVE.md` (one parked finding)."""
        path = self.records(path) if nice else Path(path)
        path.mkdir(parents=True, exist_ok=True)
        self.git(path, "init", "-q")
        self.commit(path)
        return path

    def commit(self, path):
        self.git(path, "add", "-A")
        self.git(path, "commit", "-q", "--allow-empty", "-m", "made-up")

    def run_remedy(self, error):
        argv = shlex.split(error["remedy"])
        self.assertEqual(argv[:3], ["agentik", "work", "import-rows"])
        return self.work(*argv[2:])

    def bound(self, msg_root_a, msg_root_b, error, name):
        """A `records_repo_taken` of a name bound to another repository, in its words."""
        a, b = ident(msg_root_a), ident(msg_root_b)
        self.assertEqual({k: error[k] for k in ("records_repo", "bound_to", "identity", "held",
                                                "held_detail")},
                         {"records_repo": name, "bound_to": a, "identity": b, "held": None,
                          "held_detail": None})
        self.assertIn("the records name %s is bound to the repository at %s" % (name, a),
                      error["message"])
        self.assertIn("this root's is %s" % b, error["message"])
        self.assertEqual(error["remedy"], "agentik work import-rows %s --records-repo "
                         "<another name>" % shlex.quote(str(msg_root_b)))


# ---- R1: a plain import binds a name holding no row; another repository is refused ----------

class TestR1Binding(VerbBase):
    def test_r1_a_plain_import_binds_and_another_repository_is_refused(self):
        a = self.repo(self.tmp / "a" / "proj")
        b = self.repo(self.tmp / "b" / "proj")
        self.ok("import-rows", str(a))
        self.assertEqual(self.names()["proj"], (ident(a), None, None))
        self.bound(a, b, self.refused("import-rows", str(b)), "proj")
        self.bound(a, b, self.refused("import-rows", str(b), "--records-repo", "proj"), "proj")
        w = self.tmp / "w" / "proj"
        self.git(a, "worktree", "add", "-q", str(w))
        self.ok("import-rows", str(w))
        self.ok("import-rows", str(a))

    def test_r1_two_processes_at_one_instant_32_rounds(self):
        a = self.records(self.tmp / "a" / "proj")
        b = self.records(self.tmp / "b" / "proj")
        ids = {str(a): ident(a), str(b): ident(b)}
        env = {"HOME": str(self.home), "PATH": s2.BASE_PATH, "PYTHONDONTWRITEBYTECODE": "1"}
        for n in range(32):
            db = self.tmp / ("round-%d.db" % n)
            state_db.open(str(db), create=True).close()   # made and empty
            barrier = self.tmp / ("start-%d" % n)
            barrier.mkdir()
            procs = [subprocess.Popen([sys.executable, "-c", CHILD_AT_ONCE, str(s2.LIB), str(db),
                                       str(root), str(barrier), "p%d" % i],
                                      env=env, cwd=str(self.tmp), stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, universal_newlines=True)
                     for i, root in enumerate((a, b))]
            got = []
            for root, p in zip((a, b), procs):
                out, err = p.communicate(timeout=60)
                got.append((p.returncode, str(root), out, err))
            codes = sorted(g[0] for g in got)
            with self.subTest(round=n):
                self.assertNotEqual(codes, [0, 0], got)
                self.assertEqual(codes[0], 0, got)
                winner = [g for g in got if g[0] == 0][0][1]
                for rc, root, out, err in got:
                    if rc == 2:
                        error = json.loads(out)["error"]
                        self.assertEqual((error["code"], error["bound_to"], error["identity"]),
                                         ("records_repo_taken", ids[winner], ids[root]), got)
                    elif rc != 0:
                        self.assertEqual(rc, 3, got)
                c = sqlite3.connect(str(db))
                try:
                    self.assertEqual(c.execute(
                        "SELECT r.identity FROM records_names n JOIN repositories r "
                        "ON r.id = n.repo_id WHERE n.name = 'proj'").fetchall(), [(ids[winner],)])
                    self.assertEqual(c.execute("SELECT count(DISTINCT repo_id) FROM import_runs "
                                               "WHERE records_repo = 'proj'").fetchone()[0], 1)
                finally:
                    c.close()

    def test_r1_e1_a_name_holding_no_row_is_bound_by_its_first_import(self):
        d = self.tmp / "e1" / "d" / "beta"
        d.mkdir(parents=True)
        c = self.records(self.tmp / "e1" / "c" / "beta")
        self.ok("import-rows", str(d))
        self.bound(d, c, self.refused("import-rows", str(c)), "beta")
        self.refused("import-rows", str(c))
        (d / "NICE_TO_HAVE.md").write_text(NICE + s2.MORE)
        self.ok("import-rows", str(d))
        self.ok("import-rows", str(d))
        self.bound(d, c, self.refused("import-rows", str(c)), "beta")

    def test_r1_e2_a_flag_run_from_before_names(self):
        a = self.records(self.tmp / "e2" / "a" / "proj")
        b = self.records(self.tmp / "e2" / "b" / "proj")
        self.schema1([["open"], ["import", str(a), NOW, "gamma"], ["sql", UNNAME, [1]]])
        self.ok("import-rows", str(b))
        self.ok("import-rows", str(b))
        self.bound(b, a, self.refused("import-rows", str(a)), "proj")
        self.ok("import-rows", str(a), "--records-repo", "gamma")
        self.assertEqual(self.names()["gamma"], (ident(a), None, None))

    def e3(self):
        d = self.tmp / "e3" / "d" / "beta"
        d.mkdir(parents=True)
        b = self.records(self.tmp / "e3" / "b" / "proj")
        return d, b

    def test_r1_e3_a_flag_run_into_a_name_that_held_no_row(self):
        d, b = self.e3()
        self.schema1([["open"], ["import", str(d), NOW, "beta"],
                      ["import", str(b), NOW + 10, "beta"], ["sql", UNNAME, [2]]])
        (d / "NICE_TO_HAVE.md").write_text(NICE + s2.MORE)
        self.bound(b, d, self.refused("import-rows", str(d)), "beta")
        self.ok("import-rows", str(b), "--records-repo", "beta")
        # A schema 1 library after the migration writes nothing (packet a's R13).
        late = self.schema1([["open"]], check=False)
        self.assertEqual(late[0]["error"], "TooNew")
        self.bound(b, d, self.refused("import-rows", str(d)), "beta")

    def test_r1_e4_counts_of_ff_7b(self):
        d, b = self.e3()
        self.schema1([["open"], ["import", str(d), NOW, "beta"],
                      ["import", str(b), NOW + 10, "beta"],
                      ["sql", "UPDATE import_runs SET counts = ? WHERE id = 2", ["hex:ff7b"]]])
        (d / "NICE_TO_HAVE.md").write_text(NICE + s2.MORE)
        self.bound(b, d, self.refused("import-rows", str(d)), "beta")
        self.ok("import-rows", str(b), "--records-repo", "beta")

    def j(self, first, name):
        b = self.records(self.tmp / "j" / "b" / "proj")
        self.schema1([["open"], ["import", str(first), NOW, name], ["sql", UNNAME, [1]],
                      ["import", str(b), NOW + 10, "beta"], ["sql", UNNAME, [2]]])
        return b

    def test_r1_j1_two_flag_runs_from_before_names(self):
        c = self.records(self.tmp / "j" / "c" / "beta")
        b = self.j(c, "gamma")
        self.bound(b, c, self.refused("import-rows", str(c)), "beta")
        self.refused("import-rows", str(c))
        self.ok("import-rows", str(c), "--records-repo", "gamma")
        self.ok("import-rows", str(b), "--records-repo", "beta")

    def test_r1_j2_an_unnamed_run_that_wrote_nothing(self):
        d = self.tmp / "j" / "d" / "beta"
        d.mkdir(parents=True)
        b = self.j(d, "beta")
        (d / "NICE_TO_HAVE.md").write_text(NICE + s2.MORE)
        self.bound(b, d, self.refused("import-rows", str(d)), "beta")
        self.ok("import-rows", str(b), "--records-repo", "beta")

    def test_r1_a_named_run_beside_unnamed_runs_of_another_repository(self):
        """`a/proj`'s two unnamed runs and `b/proj`'s run named `proj` started in one second:
        the named run does not bind the name to its repository."""
        a = self.records(self.tmp / "n" / "a" / "proj")
        b = self.records(self.tmp / "n" / "b" / "proj")
        self.schema1([["open"], ["import", str(a), NOW, None], ["import", str(a), NOW, None],
                      ["import", str(b), NOW, "proj"]])
        for root in (b, a):
            error = self.refused("import-rows", str(root))
            self.assertEqual(error["held"], "unknown")


# ---- R9: a held name --------------------------------------------------------------------------

class TestR9Held(VerbBase):
    def claimed(self, root, error, name):
        self.assertEqual(error["remedy"], "agentik work import-rows %s --records-repo=%s"
                         % (shlex.quote(str(root)), shlex.quote(name)))
        self.assertIn("where the rows are this root's", error["message"])
        rc, _, text = self.run_remedy(error)
        self.assertEqual(rc, 0, text)
        self.ok("import-rows", str(root))
        self.assertEqual(self.names()[name], (ident(root), None, None))

    def test_r9_gone_names_the_removed_folder(self):
        c = self.records(self.tmp / "j" / "c" / "beta")
        b = self.records(self.tmp / "j" / "b" / "proj")
        self.schema1([["open"], ["import", str(c), NOW, "gamma"], ["sql", UNNAME, [1]],
                      ["import", str(b), NOW + 10, "beta"], ["sql", UNNAME, [2]]])
        shutil.rmtree(str(b))
        error = self.refused("import-rows", str(c))
        self.assertEqual((error["records_repo"], error["held"], error["held_detail"],
                          error["bound_to"], error["identity"]),
                         ("beta", "gone", str(b), None, ident(c)))
        self.assertIn(str(b), error["message"])
        self.assertIn("no longer exists", error["message"])
        self.assertIn("a removed worktree, or a moved or deleted repository", error["message"])
        self.claimed(c, error, "beta")

    def test_r9_shared_names_both_repositories(self):
        a = self.records(self.tmp / "sh" / "a" / "proj")
        b = self.records(self.tmp / "sh" / "b" / "proj")
        (b / "NICE_TO_HAVE.md").write_text(NICE + s2.MORE)   # its own row, n2
        self.schema1([["open"], ["import", str(a), NOW, "proj"],
                      ["import", str(b), NOW + 10, "proj"]])
        error = self.refused("import-rows", str(a))
        self.assertEqual(error["held"], "shared")
        self.assertEqual(error["held_detail"].split("\n"), sorted([ident(a), ident(b)]))
        self.assertIn("rows of two repositories", error["message"])
        self.assertIn(ident(a), error["message"])
        self.assertIn(ident(b), error["message"])
        self.claimed(a, error, "proj")

    def test_r9_unknown_where_no_run_started_in_the_rows_second(self):
        a = self.records(self.tmp / "un" / "a" / "proj")
        self.schema1([["open"], ["import", str(a), NOW, "proj"],
                      ["sql", "UPDATE import_runs SET started_at = ?", [state_db.iso(NOW + 5)]]])
        error = self.refused("import-rows", str(a))
        self.assertEqual(error["held"], "unknown")
        self.assertIn("no import run tells which repository wrote them", error["message"])
        self.assertIn(state_db.iso(NOW), error["message"])
        self.claimed(a, error, "proj")

    def test_r9_unknown_names_two_runs_of_one_second(self):
        one = self.records(self.tmp / "c" / "one")
        two = self.records(self.tmp / "d" / "two")
        self.schema1([["open"], ["import", str(one), NOW, None], ["import", str(two), NOW, None]])
        error = self.refused("import-rows", str(one))
        self.assertEqual(error["held"], "unknown")
        self.assertIn("no import run tells which repository wrote them", error["message"])
        for part in (str(one), str(two), state_db.iso(NOW)):
            self.assertIn(part, error["message"])
        self.claimed(one, error, "one")


# ---- R10: review 5's S2, S4 and S7 -------------------------------------------------------------

class TestR9RemedyAsPrinted(VerbBase):
    """R9's held remedy, run as printed, claims the name through `run_work` and through the
    `agentik` CLI (the harness parser and `cmd_work`), for a name a shell or argparse reads
    as more than one word: one starting with `-`, one holding a space."""

    def shared(self, name):
        a = self.records(self.tmp / "sh" / "a" / name)
        b = self.records(self.tmp / "sh" / "b" / name)
        (b / "NICE_TO_HAVE.md").write_text(NICE + s2.MORE)   # its own row, n2
        self.schema1([["open"], ["import", str(a), NOW, name],
                      ["import", str(b), NOW + 10, name]])
        error = self.refused("import-rows", str(a))
        self.assertEqual(error["held"], "shared")
        self.assertEqual(error["remedy"], "agentik work import-rows %s --records-repo=%s"
                         % (shlex.quote(str(a)), shlex.quote(name)))
        self.assertIn("with --records-repo=%s, which claims" % shlex.quote(name),
                      error["message"])
        return a, error

    def cli(self, *argv):
        """`agentik <argv>` through the harness CLI: (exit, all output)."""
        if HARNESS_LIB not in sys.path:
            sys.path.append(HARNESS_LIB)
        from agentik_harness import cli
        out, err = io.StringIO(), io.StringIO()
        try:
            rc = cli.main(list(argv), out=out, err=err, env=self.env)
        except SystemExit as exc:
            rc = exc.code
        return rc, out.getvalue() + err.getvalue()

    def test_r9_the_remedy_as_printed_through_run_work(self):
        for i, name in enumerate(("-proj", "made up")):
            with self.subTest(name=name):
                self.db = self.tmp / ("state-%d.db" % i)
                a, error = self.shared(name)
                rc, _, text = self.run_remedy(error)
                self.assertEqual(rc, 0, text)
                self.assertEqual(self.names()[name], (ident(a), None, None))
                self.ok("import-rows", str(a))

    def test_r9_the_remedy_as_printed_through_the_agentik_cli(self):
        for i, name in enumerate(("-proj", "made up")):
            with self.subTest(name=name):
                self.db = self.tmp / ("state-%d.db" % i)
                a, error = self.shared(name)
                argv = shlex.split(error["remedy"])
                self.assertEqual(argv[0], "agentik")
                rc, text = self.cli(*(argv[1:] + ["--db", str(self.db), "--json"]))
                self.assertEqual(rc, 0, text)
                self.assertEqual(self.names()[name], (ident(a), None, None))


class TestPrinted(unittest.TestCase):
    def test_a_nul_prints_as_its_escape(self):
        self.assertEqual(work_cli._printed("/a/b\0c"), "/a/b\\x00c")
        self.assertEqual(work_cli._printed(b"/a/b\0c"), "/a/b\\x00c")

    def test_a_lone_surrogate_prints_as_its_byte(self):
        self.assertEqual(work_cli._printed("/a/\udcff"), "/a/\\xff")
        self.assertEqual(work_cli._printed(b"/a/\xff"), "/a/\\xff")


class TestR10Stores(VerbBase):
    def s2(self, wt_at):
        a = self.repo(self.tmp / "s2" / "a" / "proj")
        w = self.tmp / "s2" / "w" / "feature"
        self.git(a, "worktree", "add", "-q", str(w))
        self.schema1([["open"], ["import", str(a), NOW, None], ["import", str(w), wt_at, None]])
        self.git(a, "worktree", "remove", "--force", str(w))
        return a, w

    def test_r10_s2_a_removed_worktree_one_second_apart(self):
        a, w = self.s2(NOW + 1)
        self.ok("import-rows", str(a))
        self.ok("import-rows", str(a))
        self.assertEqual(self.names()["feature"], (None, "gone", str(w)))

    def test_r10_s2_a_removed_worktree_in_one_second(self):
        a, w = self.s2(NOW)
        error = self.refused("import-rows", str(a))
        self.assertEqual((error["held"], error["held_detail"]), ("gone", str(w)))
        self.assertIn("two import runs that recorded no name started in one second (%s)"
                      % state_db.iso(NOW), error["message"])
        self.assertIn(str(a), error["message"])
        self.assertIn(str(w), error["message"])
        self.ok("import-rows", str(a), "--records-repo", "proj")
        self.ok("import-rows", str(a))
        self.ok("import-rows", str(a))

    def test_r10_s4_a_deleted_other_repository(self):
        k = self.repo(self.tmp / "s4" / "k" / "proj")
        scratch = self.repo(self.tmp / "s4" / "k" / "scratch")
        self.schema1([["open"], ["import", str(k), NOW, None],
                      ["import", str(scratch), NOW + 10, None]])
        shutil.rmtree(str(scratch))
        self.ok("import-rows", str(k))
        self.ok("import-rows", str(k))
        self.assertEqual(self.names()["scratch"], (None, "gone", str(scratch)))

    def test_r10_s7_three_record_roots_in_one_repository(self):
        mono = self.records(self.tmp / "s7" / "mono")
        x = self.records(mono / "x" / "proj")
        y = self.records(mono / "y" / "other")
        self.repo(mono, nice=False)
        self.schema1([["open"], ["import", str(x), NOW, None],
                      ["import", str(mono), NOW + 10, None], ["import", str(y), NOW + 20, None]])
        self.git(mono, "rm", "-r", "-q", "y")
        self.commit(mono)
        self.assertFalse(y.exists())
        for root in (x, mono, x, mono):
            self.ok("import-rows", str(root))
        self.assertEqual(self.names()["other"], (None, "gone", str(y)))


# ---- R11: nothing but SQL under the lock -------------------------------------------------------

class TestR11Lock(VerbBase):
    def test_r11_no_git_under_the_lock_and_one_identity_read(self):
        a = self.repo(self.tmp / "a" / "proj")
        self.ok("import-rows", str(a))
        w = self.tmp / "w" / "proj"
        self.git(a, "worktree", "add", "-q", str(w))
        bin_dir, log = self.tmp / "bin", self.tmp / "git.log"
        bin_dir.mkdir()
        (bin_dir / "git").write_text(COUNTING_GIT % {"py": sys.executable, "db": str(self.db),
                                                     "log": str(log), "git": s2.GIT})
        (bin_dir / "git").chmod(0o755)
        env = dict(self.env, PATH=os.pathsep.join([str(bin_dir), s2.BASE_PATH]))
        os.environ["PATH"] = env["PATH"]   # a read that dropped the verb's env is counted too
        self.git(self.tmp, "init", "-q", "--bare", str(a / "inner" / ".git"))
        child = self.records(a / "inner" / "records")
        rc, _, text = self.work("import-rows", str(w), env=env)
        self.assertEqual(rc, 0, text)
        rc, doc, text = self.work("import-rows", str(child), env=env)
        self.assertEqual(rc, 2, text)
        self.assertEqual(doc["error"]["code"], "repo_unreadable")
        calls = [line.split("\t") for line in log.read_text().splitlines()]
        self.assertEqual([c for c in calls if c[0] != "free"], [])
        common = [c for c in calls if "--git-common-dir" in c]
        options = ["--no-lazy-fetch", "-c", "safe.bareRepository=explicit",
                   "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
                   "-c", "commit.gpgSign=false", "-c", "log.showSignature=false", "rev-parse"]
        self.assertEqual(common, [
            ["free", "--no-optional-locks", "-C", str(w), *options, "--git-common-dir"],
            ["free", "--no-optional-locks", "-C", str(child), *options,
             "--is-bare-repository", "--git-common-dir"]])

    def test_r11_the_binding_at_10000_runs_and_1000_names(self):
        c = self.open()
        stamp = state_db.iso(NOW)
        with state_db._immediate(c):
            c.executemany("INSERT INTO repositories (id, identity, kind, first_seen_at) "
                          "VALUES (?, ?, 'folder', ?)",
                          [(i, "/made-up/r%d" % i, stamp) for i in range(1, 1001)])
            c.executemany("INSERT INTO records_names (name, repo_id, bound_at) VALUES (?, ?, ?)",
                          [("n%d" % i, i, stamp) for i in range(1, 1001)])
            c.executemany("INSERT INTO import_runs (started_at, source_root, dry_run, kind, "
                          "records_repo, repo_id) VALUES (?, ?, 0, 'rows', ?, ?)",
                          [(state_db.iso(NOW + j), "/made-up/r%d" % (j % 1000 + 1),
                            "n%d" % (j % 1000 + 1), j % 1000 + 1) for j in range(10000)])
        who = state_db.Identity("/made-up/r500", "folder")
        took = []
        for _ in range(20):
            c.execute("BEGIN IMMEDIATE")
            start = time.process_time()   # the query's own work, not the machine's load
            state_db._bind_name(c, "n500", who, False, NOW)
            took.append(time.process_time() - start)
            c.execute("ROLLBACK")
        self.assertLess(statistics.median(took), 0.005, took)


# ---- R12: the given root is text --------------------------------------------------------------

class TestR12Encoding(VerbBase):
    def test_r12_a_real_path_with_a_surrogate_or_a_nul(self):
        a = self.records(self.tmp / "a" / "proj")
        real = os.path.realpath
        for bad in ("\udcff", "\0"):
            def realpath(p, *args, **kwargs):
                got = real(p, *args, **kwargs)
                return got + bad if got == str(a) else got
            with mock.patch.object(work_cli.os.path, "realpath", realpath):
                error = self.refused("import-rows", str(a), code="invalid_encoding")
                rc, _, text = self.work("import-rows", str(a), json_mode=False)
            self.assertIn("rename the folder", error["remedy"])
            self.assertIn("UTF-8", error["message"])
            self.assertNotIn(bad, json.dumps(error, ensure_ascii=False))
            self.assertEqual(rc, 2, text)
            self.assertNotIn("Traceback", text)
            self.assertNotIn(bad, text)
            self.assertIsNone(self.tables())

    def test_r12_a_git_that_prints_ff_bytes(self):
        a = self.records(self.tmp / "a" / "proj")
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        (bin_dir / "git").write_text("#!/bin/sh\nprintf 'x\\377y\\n'\nexit 0\n")
        (bin_dir / "git").chmod(0o755)
        env = dict(self.env, PATH=os.pathsep.join([str(bin_dir), s2.BASE_PATH]))
        rc, doc, text = self.work("import-rows", str(a), env=env)
        self.assertEqual(rc, 2, text)
        self.assertEqual(doc["error"]["code"], "invalid_encoding")
        self.assertIn("rename the folder", doc["error"]["remedy"])
        self.assertIsNone(self.tables())


# ---- P1: each refusal's own words ---------------------------------------------------------------

class TestP1Texts(VerbBase):
    def test_p1_a_bound_repository_that_is_no_folder(self):
        a = self.records(self.tmp / "m" / "a" / "proj")
        self.ok("import-rows", str(a))
        os.rename(str(a), str(self.tmp / "m" / "a" / "moved"))
        b = self.records(self.tmp / "m" / "b" / "proj")
        error = self.refused("import-rows", str(b))
        self.assertIn("the repository at %s, which no longer exists: moved, renamed or "
                      "deleted" % a, error["message"])
        self.assertEqual(error["bound_to"], str(a))
        self.assertIn("--records-repo <another name>", error["remedy"])

    def test_p1_a_bound_repository_that_is_a_folder_says_nothing_of_it(self):
        a = self.records(self.tmp / "m" / "a" / "proj")
        b = self.records(self.tmp / "m" / "b" / "proj")
        self.ok("import-rows", str(a))
        error = self.refused("import-rows", str(b))
        self.assertNotIn("no longer exists", error["message"])
        self.assertNotIn("became a git repository", error["message"])

    def test_p1_a_folder_that_became_a_git_repository(self):
        a = self.records(self.tmp / "o4" / "proj")
        self.ok("import-rows", str(a))
        self.repo(a, nice=False)
        error = self.refused("import-rows", str(a))
        self.assertEqual((error["bound_to"], error["identity"]), (str(a), str(a / ".git")))
        self.assertIn("became a git repository after its first import", error["message"])

    def test_p1_repo_unreadable_names_the_git_command(self):
        a = self.records(self.tmp / "u" / "proj")
        (a / ".git").write_text("gitdir: %s\n" % (self.tmp / "missing"))
        error = self.refused("import-rows", str(a), code="repo_unreadable")
        self.assertEqual(error["remedy"], "git -C %s rev-parse --git-common-dir"
                         % shlex.quote(str(a)))
        self.assertIn(str(a), error["message"])

    def test_p1_repo_unreadable_remedy_quotes_a_root_with_a_space(self):
        a = self.records(self.tmp / "made up" / "proj")
        (a / ".git").write_text("gitdir: %s\n" % (self.tmp / "missing"))
        error = self.refused("import-rows", str(a), code="repo_unreadable")
        self.assertEqual(shlex.split(error["remedy"]),
                         ["git", "-C", os.path.realpath(str(a)), "rev-parse",
                          "--git-common-dir"])

    def test_p1_a_plain_refusal_is_one_line_on_stderr(self):
        a = self.records(self.tmp / "t" / "a" / "proj")
        b = self.records(self.tmp / "t" / "b" / "proj")
        self.ok("import-rows", str(a))
        rc, _, text = self.work("import-rows", str(b), json_mode=False)
        self.assertEqual(rc, 2, text)
        self.assertIn("is bound to the repository at %s" % ident(a), text)
        self.assertIn("--records-repo <another name>", text)

    def test_p1_a_store_too_new_is_store_unavailable(self):
        a = self.records(self.tmp / "v" / "proj")
        c = self.open()
        c.execute("INSERT INTO schema_version (version, applied_at, note) VALUES (4, 'x', 'x')")
        c.close()
        self.refused("import-rows", str(a), code="store_unavailable")


if __name__ == "__main__":
    unittest.main()
