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
import shutil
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
                state_db.park_finding(conn, records_repo="proj", ext_id=fid, level="S4",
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

    def test_a_run_that_recorded_no_name_gives_null_ranks(self):
        # An import run made outside `work import-rows` records no name: its root is not told.
        conn = state_db.open(str(self.db))
        try:
            state_db.import_hq(conn, str(self.a), NOW)
        finally:
            conn.close()
        rc, out, err = self.run_cli(work_cli.run_findings, ["list", "--json"], env=self.tool_env)
        self.assertEqual(rc, 0, out + err)
        repo = json.loads(out)["repos"][0]
        self.assertEqual(repo["repo"], "proj")
        self.assertEqual([i["rank"] for i in repo["items"]], [None, None])
        self.assertEqual(repo["steps"], [])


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
        self.assertEqual(json.loads(out)["error"]["code"], "records_repo_taken")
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


if __name__ == "__main__":
    unittest.main()
