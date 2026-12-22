"""Tests for the fix row of the cold review of `work`, `findings` and `state export`.

One test class per ruling (R1 to R7): one records name holds one repository, a read creates
no store, git location variables are ignored, `work close` holds, a busy, foreign or missing
target ends in one refusal, the S3 cap is checked inside the write transaction, and
`findings list --json` gives the backlog's values. Every fixture lives in a temporary folder;
no test reads the live home or state, and R7 runs the checkout's decisions tool through a
scratch launcher first on the PATH it passes. Python 3.9 floor, stdlib only.
"""
from __future__ import annotations

import io
import json
import os
import shlex
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
REPO_TOP = Path(__file__).resolve().parents[3]
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))

from agentik_core import state_db, work_cli  # noqa: E402

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_statedb_schema2_store as schema1_fixture  # noqa: E402  (the schema 1 child)

UNNAME = schema1_fixture.UNNAME  # a run's name dropped from its `counts`, as before names


def ident(path) -> str:
    return state_db.repo_identity(str(path)).identity

# The repository a finding parked with no import names (schema 2's `park_finding`).
PARKED_BY = state_db.Identity("/made-up/records", "folder")

NOW = 1765620000.0  # 2025-12-13T10:00:00Z
DAY = 86400.0
GIT_BIN_DIR = os.path.dirname(shutil.which("git") or "/usr/bin/git")
BASE_PATH = os.pathsep.join(dict.fromkeys([GIT_BIN_DIR, "/usr/bin", "/bin"]))
DECISIONS_SRC = REPO_TOP / "plugins" / "decisions" / "src" / "decisions.py"


def _row(key: str, *, done: str = "", branch: str = "", owed: str = "- [ ] build 1") -> str:
    lines = ["# Row %s: the %s item" % (key, key), "", "| item | value |", "|---|---|",
             "| repo | tool |", "| level | S2 |", "| from | plan |", "| base | `HEAD` |"]
    if branch:
        lines.append("| branch | %s |" % branch)
    lines += ["| done | %s |" % done, "", "## Owed", owed, ""]
    return "\n".join(lines)


def _git(repo: Path, *args: str) -> str:
    env = {
        "PATH": BASE_PATH,
        "HOME": str(repo.parent),
        "GIT_AUTHOR_NAME": "Test Author",
        "GIT_AUTHOR_EMAIL": "test",
        "GIT_COMMITTER_NAME": "Test Author",
        "GIT_COMMITTER_EMAIL": "test",
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    proc = subprocess.run(["git", "-C", str(repo)] + list(args), env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True, check=True)
    return proc.stdout.strip()


def _init_repo(path: Path, files: dict) -> str:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q", "-b", "main")
    for rel, content in files.items():
        fp = path / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(content, encoding="utf-8")
    _git(path, "add", ".")
    _git(path, "commit", "-q", "-m", "initial")
    return _git(path, "rev-parse", "HEAD")


def _commit_file(repo: Path, rel: str, content: str) -> None:
    (repo / rel).write_text(content, encoding="utf-8")
    _git(repo, "add", rel)
    _git(repo, "commit", "-q", "-m", "edit " + rel)


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.db = self.tmp / "state" / "state.db"
        self.db.parent.mkdir()
        self.env = {"HOME": str(self.home), "PATH": BASE_PATH, "TERM": "dumb",
                    "XDG_STATE_HOME": str(self.home / ".local" / "state")}

    def tearDown(self):
        self._tmp.cleanup()

    def run_cli(self, fn, argv, *, env=None, now=NOW, db=True):
        out, err = io.StringIO(), io.StringIO()
        args = list(argv) + (["--db", str(self.db)] if db else [])
        rc = fn(args, out=out, err=err, env=self.env if env is None else env, now=now,
                cwd=str(self.tmp))
        return rc, out.getvalue(), err.getvalue()

    def json_of(self, text):
        return json.loads(text)

    def schema1(self, steps):
        """A store from before names: `steps` run by the schema 1 library (the frozen fixture)
        in a child process, each run's second given; a store made before is removed first."""
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(str(self.db) + suffix):
                os.unlink(str(self.db) + suffix)
        proc = subprocess.run([sys.executable, "-c", schema1_fixture.CHILD,
                               str(schema1_fixture.FIXTURE), str(self.db), json.dumps(steps)],
                              env={"HOME": str(self.home), "PATH": BASE_PATH},
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=90)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual([r for r in json.loads(proc.stdout)
                          if isinstance(r, dict) and "error" in r], [])

    def counts(self):
        conn = sqlite3.connect(str(self.db))
        try:
            return tuple(conn.execute("SELECT count(*) FROM %s" % t).fetchone()[0]
                         for t in ("work_items", "findings", "import_runs"))
        finally:
            conn.close()

    def item(self, key):
        conn = sqlite3.connect(str(self.db))
        try:
            return conn.execute("SELECT status, closed_at, done_date FROM work_items "
                                "WHERE key = ?", (key,)).fetchone()
        finally:
            conn.close()


class TestR1OneNameOneRepository(Base):
    def test_a_second_repository_under_a_taken_name_is_refused(self):
        a, b = self.tmp / "a" / "proj", self.tmp / "b" / "proj"
        _init_repo(a, {"history/rows/zeb/row.md": _row("zeb"),
                       "NICE_TO_HAVE.md": "# W\n\n## A\n\n| id | level | area | finding | "
                                          "evidence | from |\n|---|---|---|---|---|---|\n"
                                          "| n1 | S4 | cli | zebra | none | r |\n"})
        _init_repo(b, {"history/rows/gir/row.md": _row("gir")})
        rc, out, err = self.run_cli(work_cli.run_work, ["import-rows", str(a), "--json"])
        self.assertEqual(rc, 0, out + err)
        before = self.counts()
        rc, out, err = self.run_cli(work_cli.run_work, ["import-rows", str(b), "--json"])
        self.assertEqual(rc, 2, out + err)
        doc = self.json_of(out)
        self.assertEqual(doc["error"]["code"], "records_repo_taken")
        self.assertIn("--records-repo", doc["error"]["remedy"])
        self.assertEqual(self.counts(), before)
        rc, out, err = self.run_cli(work_cli.run_work, ["import-rows", str(b)])
        self.assertEqual(rc, 2)
        self.assertIn("--records-repo", err)
        # A linked worktree of `a/proj`, also named `proj`, is the same repository.
        (self.tmp / "c").mkdir()
        _git(a, "worktree", "add", "-q", str(self.tmp / "c" / "proj"), "-b", "side")
        rc, out, err = self.run_cli(work_cli.run_work,
                                    ["import-rows", str(self.tmp / "c" / "proj"), "--json"])
        self.assertEqual(rc, 0, out + err)
        # Under a name of its own, `b/proj` imports.
        rc, out, err = self.run_cli(work_cli.run_work,
                                    ["import-rows", str(b), "--records-repo", "proj-b", "--json"])
        self.assertEqual(rc, 0, out + err)


class TestR2ReadsCreateNothing(Base):
    def test_reads_without_a_store_answer_empty_and_create_nothing(self):
        env = {"HOME": str(self.home), "PATH": BASE_PATH, "TERM": "dumb"}
        for verb in ("list", "status"):
            rc, out, err = self.run_cli(work_cli.run_work, [verb, "--json"], env=env, db=False)
            self.assertEqual(rc, 0, out + err)
            self.assertEqual(self.json_of(out)["rows"], [])
        rc, out, err = self.run_cli(work_cli.run_work, ["list"], env=env, db=False)
        self.assertEqual(rc, 0, out + err)
        rc, out, err = self.run_cli(work_cli.run_work, ["show", "one", "--json"], env=env,
                                    db=False)
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(self.json_of(out)["error"]["code"], "not_found")
        rc, out, err = self.run_cli(work_cli.run_findings, ["list", "--json"], env=env, db=False)
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.json_of(out)["repos"], [])
        self.assertFalse((self.home / ".local" / "state" / "agentik").exists())
        self.assertEqual(os.listdir(str(self.home)), [])


class TestR3GitLocationVariables(Base):
    def _records(self):
        root = self.tmp / "recs"
        _init_repo(root, {"history/rows/one/row.md": _row("one", branch="one")})
        return root

    def test_inherited_git_variables_are_ignored(self):
        root = self._records()
        other = self.tmp / "other"
        _init_repo(other, {"README.md": "other\n", "history/rows/x/row.md": "x\n"})
        tool = self.tmp / "tool"
        head = _init_repo(tool, {"app.py": "print(1)\n"})
        _git(tool, "worktree", "add", "-q", str(tool / ".claude" / "worktrees" / "one"),
             "-b", "one", head)
        # the row's target, by the product's own registry
        (root / ".claude" / "agentik").mkdir(parents=True)
        (root / ".claude" / "agentik" / "config.yaml").write_text(
            "schema: agentik.repo/1\nrole: product\ntargets:\n  tool:\n    checkout_path: %s\n"
            % json.dumps(str(tool)), encoding="utf-8")
        env = dict(self.env, GIT_DIR=str(other / ".git"))
        rc, out, err = self.run_cli(work_cli.run_work, ["import-rows", str(root), "--json"],
                                    env=env)
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.json_of(out)["counts"]["work_items_added"], 1)
        self.assertEqual(env["GIT_DIR"], str(other / ".git"))
        rc, out, err = self.run_cli(work_cli.run_work,
                                    ["list", "--repo-dir", str(tool), "--json"], env=env)
        self.assertEqual(rc, 0, out + err)
        rows = self.json_of(out)["rows"]
        self.assertEqual([r["row"] for r in rows], ["one"])
        self.assertEqual(rows[0]["dirty"], 0)
        # The four variables are left out of git's environment; the caller's map is unchanged.
        four = dict(self.env, GIT_DIR=str(other / ".git"), GIT_WORK_TREE=str(other),
                    GIT_COMMON_DIR=str(other / ".git"),
                    GIT_INDEX_FILE=str(self.tmp / "no-such-index"))
        kept = dict(four)
        rc, top, _ = work_cli._git_run(str(root), ["rev-parse", "--show-toplevel"], env=four)
        self.assertEqual((rc, os.path.realpath(top.strip())), (0, os.path.realpath(str(root))))
        self.assertEqual(work_cli._dirty_historical_paths(str(root), env=four), [])
        self.assertEqual(four, kept)

    def test_an_untracked_history_file_is_refused(self):
        root = self._records()
        (root / "history" / "rows" / "one" / "notes.md").write_text("new\n", encoding="utf-8")
        rc, out, err = self.run_cli(work_cli.run_work, ["import-rows", str(root), "--json"])
        self.assertEqual(rc, 2, out + err)
        doc = self.json_of(out)
        self.assertEqual(doc["error"]["code"], "dirty_history")
        self.assertIn("history/rows/one/notes.md", doc["error"]["paths"])
        self.assertFalse(self.db.exists())

    def test_a_failing_git_status_is_refused(self):
        root = self._records()
        (root / ".git" / "index").write_bytes(b"not an index")
        rc, out, err = self.run_cli(work_cli.run_work, ["import-rows", str(root), "--json"])
        self.assertEqual(rc, 2, out + err)
        doc = self.json_of(out)
        self.assertEqual(doc["error"]["code"], "dirty_history")
        self.assertEqual(doc["error"]["paths"], ["<git status failed>"])
        self.assertFalse(self.db.exists())


class TestR4CloseHolds(Base):
    def test_close_holds_across_a_second_close_and_an_import(self):
        root = self.tmp / "recs"
        _init_repo(root, {"history/rows/one/row.md": _row("one"),
                          "history/rows/two/row.md": _row("two", done="2025-12-01 `abc1234`")})
        rc, out, err = self.run_cli(work_cli.run_work, ["import-rows", str(root), "--json"])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.item("two")[0], "closed")
        for word in ("open", "unknown"):
            rc, out, err = self.run_cli(work_cli.run_work,
                                        ["close", "one", "--status", word, "--json"])
            self.assertEqual(rc, 2, out + err)
            self.assertEqual(self.json_of(out)["error"]["code"], "invalid_status")
            self.assertEqual(self.item("one")[0], "open")
        rc, out, err = self.run_cli(work_cli.run_work,
                                    ["close", "one", "--status", "landed", "--json"])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.item("one"), ("landed", state_db.iso(NOW), state_db.iso(NOW)[:10]))
        rc, out, err = self.run_cli(work_cli.run_work,
                                    ["close", "one", "--status", "withdrawn", "--json"],
                                    now=NOW + 200 * DAY)
        self.assertEqual(rc, 2, out + err)
        doc = self.json_of(out)
        self.assertEqual(doc["error"]["code"], "already_closed")
        self.assertIn("landed", doc["error"]["message"])
        self.assertIn(state_db.iso(NOW), doc["error"]["message"])
        self.assertEqual(self.item("one")[:2], ("landed", state_db.iso(NOW)))
        rc, out, err = self.run_cli(work_cli.run_work,
                                    ["close", "one", "--status", "landed", "--json"],
                                    now=NOW + 300 * DAY)
        self.assertEqual(rc, 0, out + err)
        doc = self.json_of(out)
        self.assertTrue(doc["ok"])
        self.assertTrue(doc["unchanged"])
        self.assertEqual(self.item("one")[:2], ("landed", state_db.iso(NOW)))
        rc, out, err = self.run_cli(work_cli.run_work, ["close", "one", "--status", "landed"],
                                    now=NOW + 300 * DAY)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("unchanged", out)
        # A ticked box in the row file does not reopen a closure the store made.
        _commit_file(root, "history/rows/one/row.md", _row("one", owed="- [x] build 1"))
        # The row file closed `two`; emptying its done cell reopens it.
        _commit_file(root, "history/rows/two/row.md", _row("two"))
        rc, out, err = self.run_cli(work_cli.run_work, ["import-rows", str(root), "--json"],
                                    now=NOW + DAY)
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.item("one"), ("landed", state_db.iso(NOW), state_db.iso(NOW)[:10]))
        self.assertEqual(self.item("two"), ("open", None, None))


class TestR5OneRefusal(Base):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "recs"
        _init_repo(self.root, {
            "history/rows/one/row.md": _row("one"),
            "NICE_TO_HAVE.md": "# W\n\n## A\n\n| id | level | area | finding | evidence | from |\n"
                               "|---|---|---|---|---|---|\n| n1 | S4 | cli | first | none | r |\n"
                               "| n2 | S4 | cli | second | none | r |\n"
                               "| n3 | S4 | cli | third | none | r |\n"})
        rc, out, err = self.run_cli(work_cli.run_work, ["import-rows", str(self.root), "--json"])
        self.assertEqual(rc, 0, out + err)

    def assert_refusal(self, rc, out, err, code, exit_code):
        self.assertEqual(rc, exit_code, out + err)
        self.assertNotIn("Traceback", err)
        doc = json.loads(out)
        self.assertFalse(doc["ok"])
        self.assertEqual(doc["error"]["code"], code)

    def test_busy_foreign_and_missing_targets_refuse_once(self):
        # (a) a write lock held elsewhere past the busy timeout
        holder = sqlite3.connect(str(self.db), isolation_level=None)
        try:
            holder.execute("BEGIN IMMEDIATE")
            with mock.patch.object(state_db, "BUSY_TIMEOUT_MS", 50):
                for fn, argv in (
                    (work_cli.run_work, ["close", "one", "--json"]),
                    (work_cli.run_work, ["import-rows", str(self.root), "--json"]),
                    (work_cli.run_findings, ["level", "n1", "S3", "--planned", "5",
                                             "--reason", "r", "--json"]),
                ):
                    rc, out, err = self.run_cli(fn, argv)
                    self.assert_refusal(rc, out, err, "store_busy", 3)
                rc, out, err = self.run_cli(work_cli.run_work, ["close", "one"])
                self.assertEqual(rc, 3, out + err)
                self.assertNotIn("Traceback", err)
                self.assertIn("unknown", err)
        finally:
            holder.execute("ROLLBACK")
            holder.close()
        self.assertEqual(self.item("one")[0], "open")
        # (b) an id of non-ASCII digits or of 19 digits; `٣` changes no row
        for fid in ("²", "٣", "1" * 19):
            rc, out, err = self.run_cli(work_cli.run_findings,
                                        ["level", fid, "S3", "--planned", "5", "--reason", "r",
                                         "--json"])
            self.assert_refusal(rc, out, err, "not_found", 2)
        conn = sqlite3.connect(str(self.db))
        try:
            self.assertEqual(conn.execute("SELECT count(*) FROM findings WHERE level = 'S4'")
                             .fetchone()[0], 3)
        finally:
            conn.close()
        # (c) a --db that is no store
        empty, text = self.tmp / "empty.db", self.tmp / "text.db"
        empty.write_bytes(b"")
        text.write_text("not a store\n" * 100, encoding="utf-8")
        product = self.tmp / "product"
        product.mkdir()
        reads = [(work_cli.run_work, ["list", "--json"]), (work_cli.run_work, ["status", "--json"]),
                 (work_cli.run_work, ["show", "one", "--json"]),
                 (work_cli.run_findings, ["list", "--json"])]
        writes = [(work_cli.run_work, ["import-rows", str(self.root), "--json"]),
                  (work_cli.run_work, ["close", "one", "--json"]),
                  (work_cli.run_findings, ["level", "n1", "S4", "--reason", "r", "--json"]),
                  (work_cli.run_state, ["export", str(product), "--json"])]
        for path, verbs in ((empty, reads), (text, reads + writes)):
            for fn, argv in verbs:
                rc, out, err = self.run_cli(fn, argv + ["--db", str(path)], db=False)
                self.assert_refusal(rc, out, err, "store_unavailable", 2)
        self.assertEqual(text.read_text(encoding="utf-8"), "not a store\n" * 100)
        self.assertFalse((product / "state").exists())
        # (d) an export target that is a file, a folder, or a link
        plain = self.tmp / "plain"
        plain.mkdir()
        (plain / "state").write_text("a file\n", encoding="utf-8")
        rc, out, err = self.run_cli(work_cli.run_state, ["export", str(plain), "--json"])
        self.assert_refusal(rc, out, err, "export_target_invalid", 2)
        self.assertEqual((plain / "state").read_text(encoding="utf-8"), "a file\n")
        folder = self.tmp / "folder"
        (folder / "state" / "snapshot-open.json").mkdir(parents=True)
        rc, out, err = self.run_cli(work_cli.run_state, ["export", str(folder), "--json"])
        self.assert_refusal(rc, out, err, "export_target_invalid", 2)
        self.assertEqual(os.listdir(str(folder / "state")), ["snapshot-open.json"])
        self.assertEqual(os.listdir(str(folder / "state" / "snapshot-open.json")), [])
        linked = self.tmp / "linked"
        (linked / "state").mkdir(parents=True)
        outside = self.tmp / "outside.json"
        outside.write_text("{}\n", encoding="utf-8")
        os.symlink(str(outside), str(linked / "state" / "snapshot-open.json"))
        rc, out, err = self.run_cli(work_cli.run_state, ["export", str(linked), "--json"])
        self.assert_refusal(rc, out, err, "symlink_escape", 2)
        self.assertEqual(outside.read_text(encoding="utf-8"), "{}\n")


class TestR6CapInsideTheTransaction(Base):
    def setUp(self):
        super().setUp()
        conn = state_db.open(str(self.db))
        try:
            for fid in ("n1", "n2", "n3"):
                state_db.park_finding(conn, records_repo="proj", identity=PARKED_BY, ext_id=fid, level="S4",
                                      finding="finding " + fid, now=NOW)
        finally:
            conn.close()

    def s3(self):
        conn = sqlite3.connect(str(self.db))
        try:
            return [r[0] for r in conn.execute(
                "SELECT ext_id FROM findings WHERE level = 'S3' ORDER BY ext_id")]
        finally:
            conn.close()

    def test_a_second_admitter_waits_for_the_first(self):
        real_cap = work_cli.s3_milestone_cap
        armed, inner = [True], []

        def cap_with_a_rival(planned):
            if armed[0]:
                armed[0] = False
                inner.append(self.run_cli(work_cli.run_findings,
                                          ["level", "n2", "S3", "--planned", "5", "--reason", "r",
                                           "--json"]))
            return real_cap(planned)

        with mock.patch.object(work_cli, "s3_milestone_cap", side_effect=cap_with_a_rival), \
                mock.patch.object(state_db, "BUSY_TIMEOUT_MS", 50):
            rc, out, err = self.run_cli(work_cli.run_findings,
                                        ["level", "n1", "S3", "--planned", "5", "--reason", "r",
                                         "--json"])
        self.assertEqual(len(inner), 1)
        self.assertEqual(inner[0][0], 3, inner[0][1] + inner[0][2])
        self.assertEqual(json.loads(inner[0][1])["error"]["code"], "store_busy")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.s3(), ["n1"])

    def test_placeholder_reproducers_and_promoted_findings(self):
        for word in ("N/A", "TBD", "None"):
            rc, out, err = self.run_cli(work_cli.run_findings,
                                        ["level", "n1", "S1", "--reason", "r", "--reproducer",
                                         word, "--json"])
            self.assertEqual(rc, 2, out + err)
            self.assertEqual(json.loads(out)["error"]["code"], "reproducer_required")
        conn = sqlite3.connect(str(self.db), isolation_level=None)
        try:
            conn.execute("UPDATE findings SET level = 'S3', status = 'promoted' "
                         "WHERE ext_id = 'n2'")
        finally:
            conn.close()
        rc, out, err = self.run_cli(work_cli.run_findings,
                                    ["level", "n1", "S3", "--planned", "5", "--reason", "r",
                                     "--json"])
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(json.loads(out)["error"]["code"], "s3_cap_exceeded")
        self.assertEqual(self.s3(), ["n2"])


HANDOFF_MD = """# Handoff

## Build order

1. **Step one** builds `src/a.py`.
2. **Step two** builds `src/b.py`.
"""

NICE_R7 = """# Wish list

## Polish

- A loose polish idea with no table row.

| id | level | area | finding | evidence | from |
|---|---|---|---|---|---|
| n1 | S1 | cli | an urgent crash in the reader | steps | review |
| n2 | S3 | `src/b.py` | a slow path in the second step | none | review |
| n3 | S3 | cli | a stale hint with no span | none | review |
| n4 | S4 | cli | a long tail polish | none | review |
"""


class LauncherBase(Base):
    """A scratch `agentik-decisions` first on the PATH of `tool_env`: the checkout's decisions
    tool by default, or a shell body of the test's own."""

    def setUp(self):
        super().setUp()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.launcher("exec '%s' '%s' \"$@\"" % (sys.executable, DECISIONS_SRC))
        self.tool_env = dict(self.env, PATH=str(self.bin) + os.pathsep + BASE_PATH)

    def launcher(self, body):
        path = self.bin / "agentik-decisions"
        path.write_text("#!/bin/sh\n%s\n" % body, encoding="utf-8")
        path.chmod(0o755)

    def backlog(self, root):
        proc = subprocess.run([str(self.bin / "agentik-decisions"), "backlog", "--json",
                               str(root)], env=self.tool_env, cwd=str(self.tmp),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)["repos"][0]


class TestR7BacklogValues(LauncherBase):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "proj"
        _init_repo(self.root, {"HANDOFF.md": HANDOFF_MD, "NICE_TO_HAVE.md": NICE_R7,
                               "src/a.py": "", "src/b.py": ""})
        rc, out, err = self.run_cli(work_cli.run_work, ["import-rows", str(self.root), "--json"])
        self.assertEqual(rc, 0, out + err)

    def test_findings_list_takes_rank_and_steps_from_the_backlog(self):
        backlog = self.backlog(self.root)
        by_id = {i["id"]: i for i in backlog["items"] if "id" in i}
        self.assertEqual(sorted(by_id), ["n1", "n2", "n3", "n4"])
        rc, out, err = self.run_cli(work_cli.run_findings, ["list", "--json"], env=self.tool_env)
        self.assertEqual(rc, 0, out + err)
        repo = json.loads(out)["repos"][0]
        self.assertEqual(repo["repo"], "proj")
        self.assertEqual(repo["steps"], backlog["steps"])
        self.assertEqual(repo["order"], backlog["order"])
        self.assertEqual(repo["handoff"], backlog["handoff"])
        for item in repo["items"]:
            want = by_id[item["id"]]
            for key in ("rank", "placed_as", "after_step", "span", "title", "level"):
                self.assertEqual(item[key], want[key], "%s %s" % (item["id"], key))
        self.assertEqual([i["id"] for i in repo["items"]], ["n1", "n2", "n3", "n4"])
        self.assertEqual([i["rank"] for i in repo["items"]], [1, 2, 3, 5])
        self.assertEqual(repo["items"][1]["after_step"], 2)
        self.assertEqual(repo["items"][1]["span"], "src/b.py")
        # With no such tool on the PATH, no rank of the store's own.
        rc, out, err = self.run_cli(work_cli.run_findings, ["list", "--json"])
        self.assertEqual(rc, 0, out + err)
        repo = json.loads(out)["repos"][0]
        self.assertEqual([i["rank"] for i in repo["items"]], [None] * 4)
        self.assertEqual([i["after_step"] for i in repo["items"]], [None] * 4)
        self.assertEqual((repo["steps"], repo["order"], repo["handoff"]), ([], None, None))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("agentik-decisions", err)


def _nice(*rows) -> str:
    return ("# Wish list\n\n## Polish\n\n| id | level | area | finding | evidence | from |\n"
            "|---|---|---|---|---|---|\n"
            + "".join("| %s | %s | cli | %s | none | review |\n" % r for r in rows))


class TestR11ANameReadsItsOwnRuns(LauncherBase):
    """R11: a records name's import roots are those of the runs that wrote under that name."""

    def setUp(self):
        super().setUp()
        self.a, self.b = self.tmp / "a" / "proj", self.tmp / "b" / "proj"
        _init_repo(self.a, {"history/rows/zeb/row.md": _row("zeb"),
                            "NICE_TO_HAVE.md": _nice(("n1", "S4", "alpha first finding"),
                                                     ("n2", "S1", "alpha second finding"))})
        _init_repo(self.b, {"history/rows/gir/row.md": _row("gir"),
                            "NICE_TO_HAVE.md": _nice(("n1", "S1", "beta first finding"),
                                                     ("n2", "S4", "beta second finding"))})

    def import_rows(self, root, *extra):
        rc, out, err = self.run_cli(work_cli.run_work,
                                    ["import-rows", str(root), "--json"] + list(extra))
        return rc, (json.loads(out)["error"]["code"] if rc else "ok"), out + err

    def test_a_name_given_by_records_repo_takes_its_own_root(self):
        self.assertEqual(self.import_rows(self.a)[:2], (0, "ok"))
        self.assertEqual(self.import_rows(self.b)[:2], (2, "records_repo_taken"))
        self.assertEqual(self.import_rows(self.b, "--records-repo", "beta")[:2], (0, "ok"))
        rc, out, err = self.run_cli(work_cli.run_findings, ["list", "--json"], env=self.tool_env)
        self.assertEqual(rc, 0, out + err)
        repos = {r["repo"]: r for r in json.loads(out)["repos"]}
        self.assertEqual(sorted(repos), ["beta", "proj"])
        for name, root, word in (("proj", self.a, "alpha"), ("beta", self.b, "beta")):
            want = {i["id"]: i for i in self.backlog(root)["items"] if "id" in i}
            for item in repos[name]["items"]:
                self.assertTrue(item["title"].startswith(word), (name, item))
                for key in ("rank", "title", "placed_as", "after_step", "span"):
                    self.assertEqual(item[key], want[item["id"]][key], (name, item["id"], key))
        self.assertEqual([i["rank"] for i in repos["proj"]["items"]], [1, 2])
        self.assertEqual([i["id"] for i in repos["proj"]["items"]], ["n2", "n1"])
        self.assertEqual([i["id"] for i in repos["beta"]["items"]], ["n1", "n2"])
        # The refusal's own fix leaves the first repository's plain import open, the second's shut.
        rc, code, text = self.import_rows(self.a)
        self.assertEqual((rc, code), (0, "ok"), text)
        rc, code, text = self.import_rows(self.b)
        self.assertEqual((rc, code), (2, "records_repo_taken"), text)
        self.assertIn(str(self.a), text)

    def test_a_run_made_outside_import_rows_is_named_by_its_column(self):
        # At version 2 a run made outside `work import-rows` carries its records name in its
        # column (R14 of the store's schema 2): its root is told.
        conn = state_db.open(str(self.db))
        try:
            state_db.import_hq(conn, str(self.a), NOW)
        finally:
            conn.close()
        rc, out, err = self.run_cli(work_cli.run_findings, ["list", "--json"], env=self.tool_env)
        self.assertEqual(rc, 0, out + err)
        repo = json.loads(out)["repos"][0]
        self.assertEqual(repo["repo"], "proj")
        self.assertEqual([i["rank"] for i in repo["items"]], [1, 2])


def _folds_case(folder: Path) -> bool:
    probe = folder / "case-probe"
    probe.mkdir()
    try:
        return (folder / "CASE-PROBE").exists()
    finally:
        probe.rmdir()


class TestR12OneSpellingOfTheName(Base):
    """R12: the name the check reads is the name the import writes, as the disk spells it."""

    def setUp(self):
        super().setUp()
        if not _folds_case(self.tmp):
            self.skipTest("this volume tells letter case apart: no second spelling reaches a folder")
        self.a, self.b = self.tmp / "a" / "proj", self.tmp / "b" / "proj"
        _init_repo(self.a, {"history/rows/zeb/row.md": _row("zeb")})
        _init_repo(self.b, {"history/rows/gir/row.md": _row("gir")})

    def names(self):
        conn = sqlite3.connect(str(self.db))
        try:
            return sorted(r[0] for r in conn.execute(
                "SELECT DISTINCT records_repo FROM work_items"))
        finally:
            conn.close()

    def test_a_second_repository_through_another_case_is_refused(self):
        rc, out, err = self.run_cli(work_cli.run_work,
                                    ["import-rows", str(self.tmp / "a" / "PROJ"), "--json"])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.names(), ["proj"])
        before = self.counts()
        rc, out, err = self.run_cli(work_cli.run_work,
                                    ["import-rows", str(self.tmp / "b" / "PROJ"), "--json"])
        self.assertEqual(rc, 2, out + err)
        error = json.loads(out)["error"]
        self.assertEqual((error["code"], error["bound_to"], error["identity"]),
                         ("records_repo_taken", ident(self.a), ident(self.b)))
        self.assertEqual(self.counts(), before)

    def test_one_repository_through_two_spellings_keeps_one_name(self):
        for spelling in ("proj", "PROJ"):
            rc, out, err = self.run_cli(work_cli.run_work,
                                        ["import-rows", str(self.tmp / "a" / spelling), "--json"])
            self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.names(), ["proj"])


class TestR13AnyChildOutputEndsInNullRanks(LauncherBase):
    """R13: whatever the decisions tool prints, null ranks and one line on stderr."""

    def setUp(self):
        super().setUp()
        self.root = self.tmp / "proj"
        _init_repo(self.root, {"NICE_TO_HAVE.md": _nice(("n1", "S4", "first finding"),
                                                         ("n2", "S1", "second finding"))})
        rc, out, err = self.run_cli(work_cli.run_work, ["import-rows", str(self.root), "--json"])
        self.assertEqual(rc, 0, out + err)

    def printing(self, doc_text):
        printed = self.tmp / "printed.json"
        printed.write_text(doc_text, encoding="utf-8")
        self.launcher("cat '%s'" % printed)

    def test_odd_shapes_give_null_ranks(self):
        item = {"id": "n1", "line": 7, "title": "from the tool", "level": "S4",
                "placed_as": "S4", "level_from": "cell", "after_step": None, "span": None}

        def view(**over):
            repo = {"repo": "proj", "nice": "NICE_TO_HAVE.md", "handoff": None, "order": None,
                    "steps": [], "items": [dict(item, rank=1)], "closed": []}
            repo.update(over)
            return json.dumps({"schema": "backlog", "ok": True, "repos": [repo]})

        cases = (
            ("steps 5", view(steps=5)),
            ("200,000 nested lists", "[" * 200000 + "]" * 200000),
            ("rank true", view(items=[dict(item, rank=True)])),
            ("rank -1", view(items=[dict(item, rank=-1)])),
        )
        for label, text in cases:
            with self.subTest(label):
                self.printing(text)
                rc, out, err = self.run_cli(work_cli.run_findings, ["list", "--json"],
                                            env=self.tool_env)
                self.assertEqual(rc, 0, out + err)
                self.assertNotIn("Traceback", err)
                repo = json.loads(out)["repos"][0]
                self.assertEqual([i["rank"] for i in repo["items"]], [None, None])
                self.assertEqual([i["title"] for i in repo["items"]],
                                 ["second finding", "first finding"])
                self.assertEqual((repo["steps"], repo["order"], repo["handoff"]), ([], None, None))
                self.assertEqual(len(err.splitlines()), 1, err)
        # The same view with a sound rank is taken: the cases above fail on their shape alone.
        self.printing(view())
        rc, out, err = self.run_cli(work_cli.run_findings, ["list", "--json"], env=self.tool_env)
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(err, "")
        repo = json.loads(out)["repos"][0]
        self.assertEqual([(i["id"], i["rank"]) for i in repo["items"]], [("n1", 1), ("n2", None)])


# A child process that runs `work import-rows` and, once its import has returned, waits until
# the other importers of the round have returned too: every import of the round commits
# before any of them goes on. argv: lib, db, root, barrier folder, tag, importers, now, extra.
CHILD_IMPORT = r"""
import os, sys, time
sys.path.insert(0, sys.argv[1])
from agentik_core import state_db, work_cli
db, root, barrier, tag, n, now = sys.argv[2:8]
real = state_db.import_hq
def import_then_wait(*args, **kwargs):
    got = real(*args, **kwargs)
    open(os.path.join(barrier, tag), "w").close()
    deadline = time.time() + 10
    while len(os.listdir(barrier)) < int(n) and time.time() < deadline:
        time.sleep(0.01)
    return got
state_db.import_hq = import_then_wait
env = {"HOME": os.environ["HOME"], "PATH": os.environ["PATH"]}
sys.exit(work_cli.run_work(["import-rows", root, "--json", "--db", db] + sys.argv[8:],
                           env=env, now=float(now), cwd=root))
"""

# A child process that takes the store's write lock, says so on stdout and holds it 2 s.
CHILD_HOLD = r"""
import sqlite3, sys, time
conn = sqlite3.connect(sys.argv[1], isolation_level=None)
conn.execute("BEGIN IMMEDIATE")
print("held", flush=True)
time.sleep(2.0)
conn.execute("ROLLBACK")
"""


class RunNames(Base):
    def setUp(self):
        super().setUp()
        self.a, self.b, self.c = (self.tmp / "a" / "proj", self.tmp / "b" / "proj",
                                  self.tmp / "c" / "beta")
        for root, key in ((self.a, "ax"), (self.b, "bx"), (self.c, "cx")):
            _init_repo(root, {"history/rows/%s/row.md" % key: _row(key),
                              "NICE_TO_HAVE.md": _nice(("n1", "S4", "finding of " + key))})
        self.child_env = {"HOME": str(self.home), "PATH": BASE_PATH,
                          "PYTHONDONTWRITEBYTECODE": "1"}
        state_db.open(str(self.db)).close()  # made once, before any process imports

    def import_rows(self, root, *extra):
        rc, out, err = self.run_cli(work_cli.run_work,
                                    ["import-rows", str(root), "--json"] + list(extra))
        return rc, (json.loads(out)["error"]["code"] if rc else "ok"), out + err

    def at_once(self, *imports):
        """Run each (root, extra...) as its own process, every import committed before any
        process goes on; each exit code and output."""
        barrier = self.tmp / ("barrier-%d" % len(list(self.tmp.glob("barrier-*"))))
        barrier.mkdir()
        procs = [subprocess.Popen(
            [sys.executable, "-c", CHILD_IMPORT, str(ROOT / "lib"), str(self.db), str(root),
             str(barrier), "p%d" % i, str(len(imports)), repr(NOW)] + list(extra),
            env=self.child_env, cwd=str(self.tmp), stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, universal_newlines=True)
            for i, (root, *extra) in enumerate(imports)]
        return [(p.wait(timeout=60), p.stdout.read() + p.stderr.read()) for p in procs]

    def run_names(self):
        conn = sqlite3.connect(str(self.db))
        try:
            return [work_cli._run_name(c) for (c,) in
                    conn.execute("SELECT counts FROM import_runs ORDER BY id")]
        finally:
            conn.close()

    def rows_under(self, name):
        conn = sqlite3.connect(str(self.db))
        try:
            return sorted(k for (k,) in conn.execute(
                "SELECT key FROM work_items WHERE records_repo = ?", (name,)))
        finally:
            conn.close()


class TestR15TheNameIsWrittenWithItsRun(RunNames):
    """R15: the records name is written in the transaction that writes the run."""

    def test_two_processes_importing_one_root_in_one_second_name_their_own_runs(self):
        self.assertEqual(self.import_rows(self.a)[:2], (0, "ok"))
        for rc, text in self.at_once((self.b, "--records-repo", "beta"),
                                     (self.b, "--records-repo", "beta")):
            self.assertEqual(rc, 0, text)
        self.assertEqual(self.run_names(), ["proj", "beta", "beta"])
        rc, code, text = self.import_rows(self.a)
        self.assertEqual((rc, code), (0, "ok"), text)
        self.assertEqual(self.rows_under("proj"), ["ax"])

    def test_a_third_repository_never_joins_a_name_without_the_refusal(self):
        for rc, text in self.at_once((self.a,), (self.a, "--records-repo", "beta")):
            self.assertEqual(rc, 0, text)
        self.assertEqual(sorted(self.run_names(), key=str), ["beta", "proj"])
        rc, code, text = self.import_rows(self.c)
        self.assertEqual((rc, code), (2, "records_repo_taken"), text)
        error = json.JSONDecoder().raw_decode(text)[0]["error"]
        self.assertEqual((error["bound_to"], error["identity"]), (ident(self.a), ident(self.c)))
        self.assertEqual(self.rows_under("beta"), ["ax"])

    def hold(self):
        """A second process holding the store's write lock; its pid, recorded."""
        proc = subprocess.Popen([sys.executable, "-c", CHILD_HOLD, str(self.db)],
                                env=self.child_env, stdout=subprocess.PIPE,
                                universal_newlines=True)
        self.addCleanup(self.end, proc)
        self.assertEqual(proc.stdout.readline().strip(), "held")
        return proc

    def end(self, proc):
        if proc.poll() is None:
            os.kill(proc.pid, signal.SIGTERM)
        proc.wait(timeout=10)
        proc.stdout.close()

    def test_a_writer_holding_the_store_at_the_import(self):
        self.assertEqual(self.import_rows(self.a)[:2], (0, "ok"))
        before = self.counts()
        # Held before the import starts: exit 3, and neither rows nor a run are written.
        rival = self.hold()
        with mock.patch.object(state_db, "BUSY_TIMEOUT_MS", 100):
            rc, out, err = self.run_cli(work_cli.run_work,
                                        ["import-rows", str(self.b), "--json",
                                         "--records-repo", "beta"])
        self.end(rival)
        self.assertEqual(rc, 3, out + err)
        self.assertEqual(json.loads(out)["error"]["code"], "store_busy")
        self.assertIn("nothing written", out)
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.run_names(), ["proj"])
        # Held once the import has committed: exit 0 with the rows and the named run, and the
        # answer says what was not done rather than "nothing written".
        real_index = work_cli.search_cli.index_store
        held = []

        def index_after_a_rival(conn, **kwargs):
            held.append(self.hold())
            return real_index(conn, **kwargs)

        with mock.patch.object(state_db, "BUSY_TIMEOUT_MS", 100), \
                mock.patch.object(work_cli.search_cli, "index_store", index_after_a_rival):
            rc, out, err = self.run_cli(work_cli.run_work,
                                        ["import-rows", str(self.b), "--json",
                                         "--records-repo", "beta"])
        self.end(held[0])
        self.assertEqual(rc, 0, out + err)
        self.assertNotIn("nothing written", out + err)
        doc = json.loads(out)
        self.assertTrue(doc["ok"])
        self.assertIn("not refreshed", doc["search_index"])
        self.assertEqual(self.run_names(), ["proj", "beta"])
        self.assertEqual(self.rows_under("beta"), ["bx"])
        rc, code, text = self.import_rows(self.a)
        self.assertEqual((rc, code), (0, "ok"), text)


class TestR16AnyCountsIsRead(LauncherBase):
    """R16: a `counts` value of any content leaves its run unnamed, read on the safe side."""

    def setUp(self):
        super().setUp()
        self.a, self.b = self.tmp / "a" / "proj", self.tmp / "b" / "proj"
        _init_repo(self.a, {"history/rows/ax/row.md": _row("ax"),
                            "NICE_TO_HAVE.md": _nice(("n1", "S4", "alpha finding"))})
        _init_repo(self.b, {"history/rows/bx/row.md": _row("bx"),
                            "NICE_TO_HAVE.md": _nice(("n1", "S4", "beta finding"))})
        for root, extra in ((self.a, []), (self.b, ["--records-repo", "beta"])):
            rc, out, err = self.run_cli(work_cli.run_work,
                                        ["import-rows", str(root), "--json"] + extra)
            self.assertEqual(rc, 0, out + err)

    def test_counts_of_any_content_leave_the_run_unnamed(self):
        values = (
            ("no object", "[1, 2]"),
            ("a name that is a number", '{"records_repo": 5}'),
            ("a name that is a list", '{"records_repo": ["beta"]}'),
            ("990 nested lists", "[" * 990 + "]" * 990),
            ("200,000 nested lists", "[" * 200000 + "]" * 200000),
            ("a name nested past the depth",
             '{"records_repo": ' + "[" * 200000 + "]" * 200000 + "}"),
        )
        for label, value in values:
            with self.subTest(label):
                conn = sqlite3.connect(str(self.db))
                try:
                    conn.execute("UPDATE import_runs SET counts = ? WHERE id = 2", (value,))
                    conn.commit()
                finally:
                    conn.close()
                rc, out, err = self.run_cli(work_cli.run_findings, ["list", "--json"],
                                            env=self.tool_env)
                self.assertEqual(rc, 0, out + err)
                self.assertNotIn("Traceback", err)
                repos = {r["repo"]: r for r in json.loads(out)["repos"]}
                # At version 2 the run's name is its column's, whatever `counts` holds (R14).
                self.assertEqual([i["rank"] for i in repos["beta"]["items"]], [1])
                self.assertEqual([i["rank"] for i in repos["proj"]["items"]], [1])
                self.assertEqual(repos["proj"]["items"][0]["title"], "alpha finding")
                # Schema 2: the name's binding decides a plain import, never `counts`:
                # `proj` is `a/proj`'s, and `b/proj` is refused by it.
                rc, out, err = self.run_cli(work_cli.run_work,
                                            ["import-rows", str(self.a), "--json"])
                self.assertEqual(rc, 0, out + err)
                rc, out, err = self.run_cli(work_cli.run_work,
                                            ["import-rows", str(self.b), "--json"])
                self.assertEqual(rc, 2, out + err)
                error = json.loads(out)["error"]
                self.assertEqual((error["code"], error["bound_to"]),
                                 ("records_repo_taken", ident(self.a)))


def _nested(depth: int) -> str:
    return "[" * depth + "]" * depth


class TestR17NestingInsideAcceptedFields(LauncherBase):
    """R17: nesting inside `order` or a step, at any depth, ends in null ranks."""

    def setUp(self):
        super().setUp()
        self.root = self.tmp / "proj"
        _init_repo(self.root, {"NICE_TO_HAVE.md": _nice(("n1", "S4", "first finding"),
                                                         ("n2", "S1", "second finding"))})
        rc, out, err = self.run_cli(work_cli.run_work, ["import-rows", str(self.root), "--json"])
        self.assertEqual(rc, 0, out + err)

    printing = TestR13AnyChildOutputEndsInNullRanks.printing

    def test_nesting_in_order_or_a_step_gives_null_ranks(self):
        view = json.dumps({"schema": "backlog", "ok": True, "repos": [{
            "repo": "proj", "nice": "NICE_TO_HAVE.md", "handoff": None,
            "order": "ORDER", "steps": ["STEP"],
            "items": [{"id": "n1", "line": 7, "title": "from the tool", "level": "S4",
                       "placed_as": "S4", "level_from": "cell", "after_step": None,
                       "span": None, "rank": 1}], "closed": []}]})
        sound = {'"ORDER"': '{"a": [[1]]}', '"STEP"': '{"a": [2]}'}

        def nested_at(mark, depth):
            text = view
            for at, value in sound.items():
                text = text.replace(at, '{"a": %s}' % _nested(depth) if at == mark else value)
            return text

        for depth in (500, 1000, 5000):
            for where, mark in (("order", '"ORDER"'), ("a step", '"STEP"')):
                with self.subTest(where=where, depth=depth):
                    self.printing(nested_at(mark, depth))
                    rc, out, err = self.run_cli(work_cli.run_findings, ["list", "--json"],
                                                env=self.tool_env)
                    self.assertEqual(rc, 0, out + err)
                    self.assertNotIn("Traceback", err)
                    repo = json.loads(out)["repos"][0]
                    self.assertEqual([i["rank"] for i in repo["items"]], [None, None])
                    self.assertEqual((repo["steps"], repo["order"]), ([], None))
                    self.assertEqual(len(err.splitlines()), 1, err)
        # A shallow value in the same places is taken.
        self.printing(nested_at(None, 0))
        rc, out, err = self.run_cli(work_cli.run_findings, ["list", "--json"], env=self.tool_env)
        self.assertEqual((rc, err), (0, ""), out)
        repo = json.loads(out)["repos"][0]
        self.assertEqual((repo["order"], repo["steps"]), ({"a": [[1]]}, [{"a": [2]}]))


class TestR18AStoreFromBeforeNames(RunNames):
    """R18: the refusal for a run that recorded no name names a way out that works."""

    def test_a_store_from_before_names_binds_each_name_to_its_writer(self):
        # `a/proj` plain and `b/proj` under `beta`, neither run naming its name: the move to
        # schema 2 binds each name by the second of its rows, so the plain import passes.
        self.schema1([["open"], ["import", str(self.a), NOW, None],
                      ["import", str(self.b), NOW + 10, "beta"], ["sql", UNNAME, [2]]])
        rc, out, err = self.run_cli(work_cli.run_work, ["import-rows", str(self.a), "--json"])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.rows_under("proj"), ["ax"])
        self.assertEqual(self.rows_under("beta"), ["bx"])
        rc, out, err = self.run_cli(work_cli.run_work, ["import-rows", str(self.b), "--json"])
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(json.loads(out)["error"]["bound_to"], ident(self.a))
        rc, out, err = self.run_cli(work_cli.run_work, ["import-rows", str(self.b),
                                                        "--records-repo", "beta", "--json"])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.rows_under("beta"), ["bx"])


class TestR19CountsOfAnyBytes(LauncherBase):
    """R19: a `counts` value of any bytes is read; one that is not UTF-8 leaves its run
    unnamed, never a name holding a replacement character."""

    def setUp(self):
        super().setUp()
        self.a, self.b = self.tmp / "a" / "proj", self.tmp / "b" / "proj"
        _init_repo(self.a, {"history/rows/ax/row.md": _row("ax"),
                            "NICE_TO_HAVE.md": _nice(("n1", "S4", "alpha finding"))})
        _init_repo(self.b, {"history/rows/bx/row.md": _row("bx"),
                            "NICE_TO_HAVE.md": _nice(("n1", "S4", "beta finding"))})
        for root, extra in ((self.a, []), (self.b, ["--records-repo", "beta"])):
            rc, out, err = self.run_cli(work_cli.run_work,
                                        ["import-rows", str(root), "--json"] + extra)
            self.assertEqual(rc, 0, out + err)

    def test_counts_that_are_not_utf8_leave_the_run_unnamed(self):
        values = (
            ("ff 7b", b"\xff\x7b"),
            ("a name that is not UTF-8", b'{"records_repo": "\xffbeta"}'),
        )
        for label, value in values:
            with self.subTest(label):
                conn = sqlite3.connect(str(self.db))
                try:
                    conn.execute("UPDATE import_runs SET counts = CAST(? AS TEXT) WHERE id = 2",
                                 (value,))
                    conn.commit()
                finally:
                    conn.close()
                rc, out, err = self.run_cli(work_cli.run_findings, ["list", "--json"],
                                            env=self.tool_env)
                self.assertEqual(rc, 0, out + err)
                repos = {r["repo"]: r for r in json.loads(out)["repos"]}
                # At version 2 the run's name is its column's, whatever `counts` holds (R14).
                self.assertEqual([i["rank"] for i in repos["beta"]["items"]], [1])
                self.assertEqual([i["rank"] for i in repos["proj"]["items"]], [1])
                conn = state_db.open(str(self.db), readonly=True)
                try:
                    self.assertEqual(work_cli._newest_import_roots(conn),
                                     {"proj": str(self.a), "beta": str(self.b)})
                finally:
                    conn.close()
                # Schema 2: the name's binding decides a plain import, never `counts`:
                # `proj` is `a/proj`'s, and `b/proj` is refused by it.
                rc, out, err = self.run_cli(work_cli.run_work,
                                            ["import-rows", str(self.a), "--json"])
                self.assertEqual(rc, 0, out + err)
                rc, out, err = self.run_cli(work_cli.run_work,
                                            ["import-rows", str(self.b), "--json"])
                self.assertEqual(rc, 2, out + err)
                error = json.loads(out)["error"]
                self.assertEqual((error["code"], error["bound_to"]),
                                 ("records_repo_taken", ident(self.a)))
                self.assertNotIn("\ufffd", out)


class TestR20APlaceholderForARunWithNoName(RunNames):
    """R20: where the blocking run recorded no name, the remedy is no command that can run."""

    def test_the_remedy_of_a_name_bound_to_another_repository_imports_nothing(self):
        # A store from before names whose one run, `b/proj`'s, named nothing: the move to
        # schema 2 binds `proj` to `b/proj`.
        self.schema1([["open"], ["import", str(self.b), NOW, None]])
        state_db.open(str(self.db)).close()
        before = self.counts()
        rc, out, err = self.run_cli(work_cli.run_work, ["import-rows", str(self.a), "--json"])
        self.assertEqual(rc, 2, out + err)
        error = json.loads(out)["error"]
        self.assertEqual((error["code"], error["bound_to"], error["identity"], error["held"]),
                         ("records_repo_taken", ident(self.b), ident(self.a), None))
        self.assertIn("is bound to the repository at %s" % ident(self.b), error["message"])
        self.assertIn("--records-repo <another name>", error["remedy"])
        argv = shlex.split(error["remedy"])
        self.assertEqual(argv[:3], ["agentik", "work", "import-rows"])
        rc, out, err = self.run_cli(work_cli.run_work, argv[2:] + ["--json"])
        self.assertNotEqual(rc, 0, out + err)
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.rows_under("proj"), ["bx"])
        # The plain refusal on stderr gives the same placeholder.
        rc, out, err = self.run_cli(work_cli.run_work, ["import-rows", str(self.a)])
        self.assertEqual(rc, 2)
        self.assertIn("--records-repo <another name>", err)


# A child process that waits until every importer of the round is ready, then runs a plain
# `work import-rows`: the imports start at one instant. argv: lib, db, root, barrier, tag, n.
CHILD_AT_ONCE = r"""
import os, sys, time
sys.path.insert(0, sys.argv[1])
from agentik_core import work_cli
db, root, barrier, tag, n = sys.argv[2:7]
open(os.path.join(barrier, tag), "w").close()
deadline = time.time() + 10
while len(os.listdir(barrier)) < int(n) and time.time() < deadline:
    pass
env = {"HOME": os.environ["HOME"], "PATH": os.environ["PATH"]}
sys.exit(work_cli.run_work(["import-rows", root, "--json", "--db", db], env=env, cwd=root))
"""


class TestR21TheCheckInsideTheWrite(RunNames):
    """R21: the name check runs inside the write transaction that writes the run."""

    def test_an_import_between_the_binding_and_the_write_is_held_off(self):
        real = state_db._bind_name
        inner, calls = [], []

        def bind_then_import_another(conn, name, *args, **kwargs):
            got = real(conn, name, *args, **kwargs)
            calls.append(name)
            if len(calls) == 1:  # the outer import's binding: the inner import runs whole here
                with mock.patch.object(state_db, "BUSY_TIMEOUT_MS", 50):
                    inner.append(self.run_cli(work_cli.run_work,
                                              ["import-rows", str(self.b), "--json"]))
            return got

        with mock.patch.object(state_db, "_bind_name", bind_then_import_another):
            rc, out, err = self.run_cli(work_cli.run_work, ["import-rows", str(self.a), "--json"])
        self.assertEqual(len(inner), 1)
        inner_rc, inner_out, inner_err = inner[0]
        self.assertFalse(rc == 0 and inner_rc == 0, out + err + inner_out + inner_err)
        self.assertEqual((rc, inner_rc), (0, 3), out + err + inner_out + inner_err)
        self.assertEqual(json.loads(inner_out)["error"]["code"], "store_busy")
        self.assertEqual(self.rows_under("proj"), ["ax"])
        self.assertEqual(self.run_names(), ["proj"])
        self.assertEqual(self.import_rows(self.b)[:2], (2, "records_repo_taken"))

    def test_two_plain_imports_at_one_instant_never_both_pass(self):
        for n in range(8):
            db = self.tmp / ("round-%d.db" % n)
            state_db.open(str(db)).close()  # made and empty
            barrier = self.tmp / ("start-%d" % n)
            barrier.mkdir()
            procs = [subprocess.Popen(
                [sys.executable, "-c", CHILD_AT_ONCE, str(ROOT / "lib"), str(db), str(root),
                 str(barrier), "p%d" % i, "2"],
                env=self.child_env, cwd=str(self.tmp), stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, universal_newlines=True)
                for i, root in enumerate((self.a, self.b))]
            got = [(p.wait(timeout=60), p.stdout.read() + p.stderr.read()) for p in procs]
            for p in procs:
                p.stdout.close()
                p.stderr.close()
            codes = sorted(rc for rc, _ in got)
            with self.subTest(round=n):
                self.assertNotEqual(codes, [0, 0], got)
                self.assertEqual(codes[0], 0, got)
                self.assertIn(codes[1], (2, 3), got)
                conn = sqlite3.connect(str(db))
                try:
                    keys = sorted(k for (k,) in conn.execute(
                        "SELECT key FROM work_items WHERE records_repo = 'proj'"))
                finally:
                    conn.close()
                self.assertIn(keys, (["ax"], ["bx"]), got)


class TestR22ANameNoRunTells(RunNames):
    """R22: a plain import under a name that holds rows no run read under it tells is refused."""

    def test_a_flag_run_from_before_names_binds_its_name(self):
        # `b/proj` wrote under `beta` by flag before names: the move binds `beta` to it, so
        # `c/beta` is refused by the binding and `a/proj` imports plain.
        self.schema1([["open"], ["import", str(self.a), NOW, None],
                      ["import", str(self.b), NOW + 10, "beta"], ["sql", UNNAME, [2]]])
        state_db.open(str(self.db)).close()
        before = self.counts()
        rc, out, err = self.run_cli(work_cli.run_work, ["import-rows", str(self.c), "--json"])
        self.assertEqual(rc, 2, out + err)
        error = json.loads(out)["error"]
        self.assertEqual((error["code"], error["bound_to"]), ("records_repo_taken", ident(self.b)))
        self.assertIn("--records-repo <another name>", error["remedy"])
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.rows_under("beta"), ["bx"])
        rc, out, err = self.run_cli(work_cli.run_work, ["import-rows", str(self.a), "--json"])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.rows_under("proj"), ["ax"])

    def test_a_name_whose_runs_meet_another_repositorys_unnamed_run_imports_plain(self):
        other = self.tmp / "b" / "other"
        _init_repo(other, {"history/rows/ox/row.md": _row("ox")})
        self.schema1([["open"], ["import", str(self.a), NOW, None],
                      ["import", str(other), NOW + 10, "beta"], ["sql", UNNAME, [2]]])
        self.assertEqual(self.import_rows(self.c)[:2], (2, "records_repo_taken"))
        # J1's shape: `proj`'s run is unnamed and `b/other`'s unnamed run is of another
        # repository; the move binds `proj` by its rows' second, so the plain import passes
        # and the flag import of its own name too.
        self.assertEqual(self.import_rows(self.a)[:2], (0, "ok"))
        self.assertEqual(self.import_rows(self.a, "--records-repo", "proj")[:2], (0, "ok"))
        self.assertEqual(self.import_rows(self.a)[:2], (0, "ok"))
        self.assertEqual(self.rows_under("proj"), ["ax"])
        self.assertEqual(self.rows_under("beta"), ["ox"])


class TestR23RootsAsTheDiskSpellsThem(Base):
    """R23: two roots are compared as the disk spells them, so one repository whose run
    recorded its root in another letter case is its own."""

    def setUp(self):
        super().setUp()
        if not _folds_case(self.tmp):
            self.skipTest("this volume tells letter case apart: no second spelling reaches a folder")
        self.root = self.tmp / "ca" / "proj"
        _init_repo(self.root, {"history/rows/ax/row.md": _row("ax")})
        # A store from before names: its one run recorded the root as `ca/PROJ`, no name.
        self.schema1([["open"], ["import", str(self.tmp / "ca" / "PROJ"), NOW, None]])

    def test_a_run_recorded_in_another_letter_case_is_the_same_repository(self):
        for attempt in ("first", "again"):
            rc, out, err = self.run_cli(work_cli.run_work,
                                        ["import-rows", str(self.root), "--json"])
            self.assertEqual(rc, 0, (attempt, out + err))
            self.assertTrue(json.loads(out)["ok"])


class TestR24UnnamedRunsOfTwoRepositories(RunNames):
    """R24: a run with no name accounts for a name's rows only where the store holds no
    unnamed run of another repository."""

    def findings_under(self, name):
        conn = sqlite3.connect(str(self.db))
        try:
            return sorted(conn.execute("SELECT ext_id, finding FROM findings WHERE records_repo = ?",
                                       (name,)).fetchall())
        finally:
            conn.close()

    def assert_refused_and_unwritten(self, root):
        before = self.counts()
        rc, out, err = self.run_cli(work_cli.run_work, ["import-rows", str(root), "--json"])
        self.assertEqual(rc, 2, out + err)
        error = json.loads(out)["error"]
        self.assertEqual(error["code"], "records_repo_taken")
        self.assertIn("--records-repo <another name>", error["remedy"])
        self.assertEqual(error["bound_to"], ident(self.b))
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.rows_under("beta"), ["bx"])
        self.assertEqual(self.findings_under("beta"), [("n1", "finding of bx")])
        return error

    def test_j1_a_flag_named_root_and_another_repository_both_unnamed(self):
        # `c/beta` wrote under `gamma` and `b/proj` under `beta`, both before names: the
        # move binds `beta` to `b/proj`, and `c/beta` is refused by it, each time.
        self.schema1([["open"], ["import", str(self.c), NOW, "gamma"], ["sql", UNNAME, [1]],
                      ["import", str(self.b), NOW + 10, "beta"], ["sql", UNNAME, [2]]])
        state_db.open(str(self.db)).close()
        error = self.assert_refused_and_unwritten(self.c)
        self.assertEqual(error["identity"], ident(self.c))
        self.assert_refused_and_unwritten(self.c)
        self.assertEqual(self.import_rows(self.c, "--records-repo", "gamma")[:2], (0, "ok"))

    def test_j2_a_root_whose_own_unnamed_run_wrote_nothing(self):
        d = self.tmp / "d" / "beta"
        _init_repo(d, {"README.md": "nothing yet\n"})
        self.assertEqual(self.import_rows(d)[:2], (0, "ok"))  # no row and no finding yet
        # Schema 2: that import bound `beta` to `d` although it wrote nothing, so the flag
        # import of another repository under `beta` is the store's refusal, nothing written,
        # and `d`'s later rows are imported under its name.
        before = self.counts()
        self.assertEqual(self.import_rows(self.b, "--records-repo", "beta")[:2],
                         (2, "records_repo_taken"))
        self.assertEqual(self.counts(), before)
        _commit_file(d, "NICE_TO_HAVE.md", _nice(("n1", "S4", "finding of dx")))
        (d / "history" / "rows" / "dx").mkdir(parents=True)
        _commit_file(d, "history/rows/dx/row.md", _row("dx"))
        self.assertEqual(self.import_rows(d)[:2], (0, "ok"))
        self.assertEqual(self.rows_under("beta"), ["dx"])
        self.assertEqual(self.findings_under("beta"), [("n1", "finding of dx")])

    def test_f2_runs_whose_counts_are_not_utf8(self):
        self.schema1([["open"], ["import", str(self.c), NOW, "gamma"],
                      ["import", str(self.b), NOW + 10, "beta"],
                      ["sql", "UPDATE import_runs SET counts = ?", ["hex:ff7b"]]])
        state_db.open(str(self.db)).close()
        self.assert_refused_and_unwritten(self.c)

    def test_a_store_of_one_repository_imports_plain_as_before(self):
        self.schema1([["open"], ["import", str(self.a), NOW, None]])
        for attempt in ("first", "again"):
            rc, code, text = self.import_rows(self.a)
            self.assertEqual((rc, code), (0, "ok"), (attempt, text))
        self.assertEqual(self.rows_under("proj"), ["ax"])


if __name__ == "__main__":
    unittest.main()
