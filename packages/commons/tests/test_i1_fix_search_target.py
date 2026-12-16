"""Tests for s2-cli-work-repo-search-2: `search` scope, the Markdown scan, read-only search,
git location variables, busy or foreign stores, and `target` stubs (R1 to R7).

Every store, HOME and repository is under a temporary folder; no test reads the live home or
`~/.local/state`. Python 3.9 floor, stdlib only.
"""
from __future__ import annotations

import io
import json
import os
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

from agentik_core import repo_cli, search_cli, state_db  # noqa: E402

NOW = 1765620000.0  # 2025-12-13T10:00:00Z


def _row_md(key: str, title: str) -> str:
    return (
        "# Row %s: %s\n\n| item | value |\n|---|---|\n| repo | demo |\n| level | S2 |\n"
        "| done | |\n" % (key, title)
    )


def _git_env(home: Path) -> dict:
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(home),
        "GIT_AUTHOR_NAME": "Test Author",
        "GIT_AUTHOR_EMAIL": "test",
        "GIT_COMMITTER_NAME": "Test Author",
        "GIT_COMMITTER_EMAIL": "test",
        "GIT_CONFIG_NOSYSTEM": "1",
    }


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-c", "protocol.file.allow=always", "-C", str(repo)] + list(args),
        env=_git_env(repo.parent),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_repo(path: Path, files: dict) -> None:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q", "-b", "main")
    for rel, content in files.items():
        fp = path / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(content, encoding="utf-8")
    _git(path, "add", ".")
    _git(path, "commit", "-q", "-m", "initial commit")


def _clean_env(home: Path) -> dict:
    return {
        "HOME": str(home),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "TERM": "dumb",
    }


def _write_config(repo: Path, body: str) -> None:
    cfg = repo / ".claude" / "agentik" / "config.yaml"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(body, encoding="utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.db = self.tmp / "store" / "state.db"
        self.db.parent.mkdir()
        self.env = _clean_env(self.home)

    def tearDown(self):
        self._tmp.cleanup()

    def search(self, *argv, env=None):
        out, err = io.StringIO(), io.StringIO()
        rc = search_cli.run_search(list(argv), out=out, err=err,
                                   env=self.env if env is None else env)
        return rc, out.getvalue(), err.getvalue()

    def search_json(self, *argv, env=None):
        rc, out, err = self.search(*(list(argv) + ["--json"]), env=env)
        self.assertEqual(rc, 0, err + out)
        return json.loads(out)

    def ids(self, doc) -> list:
        return sorted(h["id"] for h in doc["hits"])

    def new_store(self) -> sqlite3.Connection:
        return state_db.open(str(self.db))


class TestR1ScopeByCommonDir(Base):
    def test_shared_folder_name_never_leaks_and_linked_worktree_still_reads(self):
        a = self.tmp / "a" / "proj"
        b = self.tmp / "b" / "proj"
        _init_repo(a, {"history/rows/zeb/row.md": _row_md("zeb", "zebraword alpha")})
        _init_repo(b, {"history/rows/gir/row.md": _row_md("gir", "giraffeword alpha")})
        conn = self.new_store()
        try:
            state_db.import_hq(conn, str(a), NOW)
            state_db.import_hq(conn, str(b), NOW)
            names = sorted(r[0] for r in conn.execute("SELECT records_repo FROM work_items"))
            self.assertEqual(names, ["proj", "proj"])
            search_cli.index_store(conn)
        finally:
            conn.close()

        db = str(self.db)
        self.assertEqual(self.search_json("zebraword", "--repo", str(b), "--db", db)["hits"], [])
        self.assertEqual(self.search_json("giraffeword", "--repo", str(a), "--db", db)["hits"], [])
        self.assertNotIn("zeb", self.ids(self.search_json("alpha", "--repo", str(b), "--db", db)))
        self.assertNotIn("gir", self.ids(self.search_json("alpha", "--repo", str(a), "--db", db)))

        # A store holding a/proj alone: a linked worktree of a/proj reads `zeb`.
        lone = self.tmp / "lone" / "state.db"
        lone.parent.mkdir()
        conn = state_db.open(str(lone))
        try:
            state_db.import_hq(conn, str(a), NOW)
            search_cli.index_store(conn)
        finally:
            conn.close()
        wt = self.tmp / "a-linked"
        _git(a, "worktree", "add", "-q", str(wt), "-b", "side")
        self.assertEqual(self.ids(self.search_json("zebraword", "--repo", str(wt), "--db", str(lone))),
                         ["zeb"])
        self.assertEqual(self.ids(self.search_json("zebraword", "--repo", str(a), "--db", str(lone))),
                         ["zeb"])
        self.assertEqual(self.search_json("zebraword", "--repo", str(b), "--db", str(lone))["hits"], [])

        # A row whose records_repo is a path: in scope by that path's common git directory alone.
        conn = self.new_store()
        try:
            state_db.park_finding(conn, records_repo=str(b), ext_id="p1", level="S3",
                                  finding="pathword in b", now=NOW)
            state_db.park_finding(conn, records_repo=str(b / "history"), ext_id="p2", level="S3",
                                  finding="pathword under b", now=NOW)
            # An artifact with no work item: in scope only inside the caller's checkout.
            art = b / "review.md"
            art.write_text("artifactword report\n", encoding="utf-8")
            state_db.add_review_artifact(conn, str(art), None, NOW)
            # --records-repo is an exact match.
            state_db.park_finding(conn, records_repo="other", ext_id="o1", level="S3",
                                  finding="recordsword other", now=NOW)
            state_db.park_finding(conn, records_repo="proj", ext_id="o2", level="S3",
                                  finding="recordsword proj", now=NOW)
            search_cli.index_store(conn)
        finally:
            conn.close()
        self.assertEqual(self.search_json("pathword", "--repo", str(a), "--db", db)["hits"], [])
        self.assertEqual(self.ids(self.search_json("pathword", "--repo", str(b), "--db", db)), ["p1", "p2"])
        self.assertEqual(self.search_json("artifactword", "--repo", str(a), "--db", db)["hits"], [])
        self.assertEqual(len(self.search_json("artifactword", "--repo", str(b), "--db", db)["hits"]), 1)
        self.assertEqual(
            self.ids(self.search_json("recordsword", "--records-repo", "proj", "--repo", str(a), "--db", db)),
            ["o2"])
        # The bare name `proj` names two repositories: out of scope for both.
        self.assertEqual(self.search_json("recordsword", "--repo", str(a), "--db", db)["hits"], [])


class TestR2MarkdownTrackedTree(Base):
    def test_scan_reads_tracked_regular_files_only_and_follows_no_link(self):
        a = self.tmp / "a" / "proj"
        _init_repo(a, {
            "notes.md": "# Notes\nquartz token in tracked notes\n",
            "notes/deep.md": "deepword in the tracked deep file\n",
            ".gitignore": "ignored.md\n",
        })
        inner = a / "vendor" / "inner"
        _init_repo(inner, {"inner.md": "nestedsecret inside\n"})
        os.symlink(os.path.join(".git", "config"), str(a / "gitcfg.md"))
        out_dir = self.tmp / "outside"
        out_dir.mkdir()
        (out_dir / "out.md").write_text("outsidesecret here\n", encoding="utf-8")
        os.symlink(str(out_dir / "out.md"), str(a / "outside.md"))
        (a / "ignored.md").write_text("ignoredword here\n", encoding="utf-8")
        self.new_store().close()
        db = str(self.db)

        def md(term_, repo=a):
            return [h["path"] for h in self.search_json(term_, "--repo", str(repo), "--db", db,
                                                         "--markdown")["hits"]]

        secrets = ("nestedsecret", "repositoryformatversion", "outsidesecret", "ignoredword")
        for word in secrets:
            self.assertEqual(md(word), [], word)
        self.assertEqual(md("quartz"), ["notes.md"])
        self.assertEqual(md("deepword"), ["notes/deep.md"])

        # Tracked: the nested repository as a gitlink, both links as index links.
        _git(a, "add", "vendor/inner", "gitcfg.md", "outside.md")
        _git(a, "commit", "-q", "-m", "links and gitlink")
        staged = _git(a, "ls-files", "-s", "vendor/inner", "gitcfg.md", "outside.md")
        self.assertIn("160000", staged)
        self.assertIn("120000", staged)
        for word in secrets:
            self.assertEqual(md(word), [], word)

        # `notes` replaced by a link to a folder holding a deep.md: the index entry stays, the
        # file is not read through the link.
        moved = self.tmp / "moved-notes"
        os.rename(str(a / "notes"), str(moved))
        (moved / "deep.md").write_text("deepword linked copy\n", encoding="utf-8")
        os.symlink(str(moved), str(a / "notes"))
        self.assertEqual(md("deepword"), [])
        self.assertEqual(md("quartz"), ["notes.md"])

        # A folder that is no git checkout gets no Markdown scan.
        plain = self.tmp / "plain"
        plain.mkdir()
        (plain / "x.md").write_text("plainword here\n", encoding="utf-8")
        self.assertEqual(md("plainword", plain), [])


class TestR3SearchReadsOnly(Base):
    def _home_env(self, home: Path) -> dict:
        env = _clean_env(home)
        self.assertNotIn("AGENTIK_STATE_DB", env)
        self.assertNotIn("XDG_STATE_HOME", env)
        return env

    def test_plain_search_writes_nothing_and_says_unindexed(self):
        repo = self.tmp / "proj"
        _init_repo(repo, {"README.md": "# r\n"})
        home = self.tmp / "h1"
        store = home / ".local" / "state" / "agentik" / "state.db"
        store.parent.mkdir(parents=True)
        env = self._home_env(home)
        conn = state_db.open(str(store))
        try:
            search_cli.index_store(conn)
            state_db.park_finding(conn, records_repo=str(repo), ext_id="n1", level="S3",
                                  finding="alpha parked finding", now=NOW)
        finally:
            conn.close()

        def docs() -> int:
            c = sqlite3.connect(str(store))
            try:
                return c.execute("SELECT count(*) FROM search_docs").fetchone()[0]
            finally:
                c.close()

        before = docs()
        doc = self.search_json("alpha", "--repo", str(repo), env=env)
        self.assertEqual(docs(), before)
        self.assertEqual(doc["hits"], [])
        self.assertIs(doc["unindexed"], True)
        rc, out, err = self.search("alpha", "--repo", str(repo), env=env)
        self.assertEqual(rc, 0, err)
        self.assertEqual(docs(), before)
        lines = [ln for ln in err.splitlines() if ln.strip()]
        self.assertEqual(len(lines), 1, err)
        self.assertIn("agentik search --reindex", lines[0])

        doc = self.search_json("alpha", "--repo", str(repo), "--reindex", env=env)
        self.assertEqual(self.ids(doc), ["n1"])
        self.assertIs(doc["unindexed"], False)
        self.assertGreater(docs(), before)

    def test_absent_store_answers_empty_and_creates_nothing(self):
        repo = self.tmp / "proj"
        _init_repo(repo, {"README.md": "# r\n"})
        home = self.tmp / "h2"
        home.mkdir()
        env = self._home_env(home)
        doc = self.search_json("alpha", "--repo", str(repo), env=env)
        self.assertEqual(doc["hits"], [])
        self.assertIs(doc["unindexed"], False)
        rc, out, err = self.search("alpha", "--repo", str(repo), env=env)
        self.assertEqual(rc, 0, err)
        self.assertFalse((home / ".local" / "state" / "agentik").exists())
        self.assertEqual(sorted(os.listdir(str(home))), [])


class TestR4GitLocationVariables(Base):
    def test_inherited_git_variables_never_move_the_answer(self):
        aaa = self.tmp / "aaa"
        bbb = self.tmp / "bbb"
        _init_repo(aaa, {"history/rows/zeb/row.md": _row_md("zeb", "zebraword alpha")})
        _init_repo(bbb, {"history/rows/gir/row.md": _row_md("gir", "giraffeword alpha")})
        conn = self.new_store()
        try:
            state_db.import_hq(conn, str(aaa), NOW, records_repo=str(aaa))
            state_db.import_hq(conn, str(bbb), NOW, records_repo=str(bbb))
            search_cli.index_store(conn)
        finally:
            conn.close()
        db = str(self.db)
        env = dict(self.env, GIT_DIR=str(aaa / ".git"))
        snapshot = dict(env)

        doc = self.search_json("alpha", "--repo", str(bbb), "--db", db, env=env)
        self.assertEqual(doc["repo_id"], str(bbb / ".git"))
        self.assertEqual(self.ids(doc), ["gir"])
        self.assertEqual(env, snapshot)

        out, err = io.StringIO(), io.StringIO()
        repo_cli.run_repo(["status", str(bbb), "--db", db, "--json"], out=out, err=err, env=env)
        self.assertEqual(json.loads(out.getvalue())["repo"]["id"], str(bbb / ".git"), err.getvalue())

        out, err = io.StringIO(), io.StringIO()
        repo_cli.run_repo(["list", str(aaa), str(bbb), "--db", db, "--json"], out=out, err=err, env=env)
        self.assertEqual(sorted(r["top"] for r in json.loads(out.getvalue())["repos"]),
                         [str(aaa), str(bbb)], err.getvalue())

        prod = self.tmp / "prod"
        _init_repo(prod, {"README.md": "# p\n"})
        _write_config(prod, "schema: agentik.repo/1\nrole: product\n")
        ext = self.tmp / "ext"
        _init_repo(ext, {"src.py": "x = 1\n"})
        out, err = io.StringIO(), io.StringIO()
        rc = repo_cli.run_target(["add", "ext", str(ext), "--product-repo", str(prod), "--json"],
                                 out=out, err=err, env=env)
        self.assertEqual(rc, 0, out.getvalue() + err.getvalue())
        self.assertEqual(env, snapshot)

        # GIT_INDEX_FILE naming another checkout's index: `repo status` still reads bbb's.
        env_idx = dict(self.env, GIT_INDEX_FILE=str(aaa / ".git" / "index"))
        out, err = io.StringIO(), io.StringIO()
        repo_cli.run_repo(["status", str(bbb), "--db", db, "--json"], out=out, err=err, env=env_idx)
        info = json.loads(out.getvalue())["repo"]
        self.assertEqual(info["id"], str(bbb / ".git"))
        self.assertIs(info["clean"], True, info)
        self.assertEqual(info["dirty_count"], 0)


class TestR5BusyOrForeignStore(Base):
    def test_one_refusal_never_a_traceback(self):
        repo = self.tmp / "proj"
        _init_repo(repo, {"README.md": "# r\n"})
        conn = self.new_store()
        conn.close()
        db = str(self.db)

        holder = state_db.open(db)
        try:
            holder.execute("BEGIN IMMEDIATE")
            with mock.patch.object(state_db, "BUSY_TIMEOUT_MS", 50):
                for json_mode in (True, False):
                    argv = ["alpha", "--repo", str(repo), "--db", db, "--reindex"]
                    rc, out, err = self.search(*(argv + (["--json"] if json_mode else [])))
                    self.assertEqual(rc, 3, out + err)
                    self.assertNotIn("Traceback", err)
                    if json_mode:
                        self.assertEqual(json.loads(out)["error"]["code"], "store_busy")
                        self.assertEqual(err, "")
                    else:
                        self.assertEqual(out, "")
                        self.assertIn("store", err)
        finally:
            holder.execute("ROLLBACK")
            holder.close()

        empty = self.tmp / "empty.db"
        empty.write_bytes(b"")
        text = self.tmp / "text.db"
        text.write_text("this is no store\n" * 20, encoding="utf-8")
        for bad in (empty, text):
            before = bad.read_bytes()
            for extra in ([], ["--reindex"]):
                rc, out, err = self.search("alpha", "--repo", str(repo), "--db", str(bad), "--json", *extra)
                self.assertEqual(rc, 2, out + err)
                self.assertEqual(json.loads(out)["error"]["code"], "store_unavailable")
                self.assertEqual(err, "")
                rc, out, err = self.search("alpha", "--repo", str(repo), "--db", str(bad), *extra)
                self.assertEqual(rc, 2, out + err)
                self.assertEqual(out, "")
                self.assertTrue(err.strip())
            self.assertEqual(bad.read_bytes(), before)
            for argv in (["status", str(repo)], ["list", str(repo)]):
                out, err = io.StringIO(), io.StringIO()
                repo_cli.run_repo(argv + ["--db", str(bad), "--json"], out=out, err=err, env=self.env)
                doc = json.loads(out.getvalue())
                info = doc["repo"] if "repo" in doc else doc["repos"][0]
                self.assertIs(info["leases_unknown"], True)

        rc, out, err = self.search('"unterminated', "--repo", str(repo), "--db", db, "--json")
        self.assertEqual(rc, 2)
        self.assertEqual(json.loads(out)["error"]["code"], "invalid_fts5_query")


class TestR6TargetAddRoundTrip(Base):
    def _product(self, name: str = "prod") -> Path:
        prod = self.tmp / name
        _init_repo(prod, {"README.md": "# p\n"})
        _write_config(prod, "schema: agentik.repo/1\nrole: product\n")
        return prod

    def _add(self, prod: Path, name: str, ext: Path, *extra: str):
        out, err = io.StringIO(), io.StringIO()
        rc = repo_cli.run_target(["add", name, str(ext), "--product-repo", str(prod), "--json"] + list(extra),
                                 out=out, err=err, env=self.env)
        return rc, out.getvalue(), err.getvalue()

    def test_refuses_control_characters_and_round_trips_the_rest(self):
        prod = self._product()
        ext = self.tmp / "ext"
        _init_repo(ext, {"src.py": "x = 1\n"})

        for flag, value in (("--branch-policy", "pr\nworktree: none"), ("--worktree", "a\tb"),
                            ("--branch-policy", "a\u2028b"), ("--worktree", "x\u2029"),
                            ("--branch-policy", "a\x85b"), ("--worktree", "a\x7fb")):
            rc, out, err = self._add(prod, "bad", ext, flag, value)
            self.assertEqual(rc, 2, out + err)
            self.assertEqual(json.loads(out)["error"]["code"], "invalid_value")
            self.assertFalse((prod / "targets" / "bad").exists())
        rc, out, err = self._add(prod, "bad", self.tmp / "ext\x01path")
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(json.loads(out)["error"]["code"], "invalid_value")
        self.assertFalse((prod / "targets").exists())

        for i, value in enumerate(('a"b', "a\\b", "# x", "k: v", " lead", "trail ", "\u00e9", "", "null")):
            name = "v%d" % i
            rc, out, err = self._add(prod, name, ext, "--branch-policy", value, "--worktree", value)
            self.assertEqual(rc, 0, out + err)
            stub = repo_cli._read_target_stub(str(prod / "targets" / name), name)
            self.assertEqual(stub["branch_policy"], value)
            self.assertEqual(stub["worktree"], value)

        # A linked targets/ folder (inside or outside the product repo) and a linked
        # targets/<name> are refused; a repository that is no product repo is refused.
        for where in ("inside", "outside"):
            p = self._product("prod-" + where)
            dest = (p / "elsewhere") if where == "inside" else (self.tmp / ("dest-" + where))
            dest.mkdir()
            os.symlink(str(dest), str(p / "targets"))
            rc, out, err = self._add(p, "one", ext)
            self.assertEqual(rc, 2, out + err)
            self.assertEqual(json.loads(out)["error"]["code"], "symlink_escape")
            self.assertEqual(os.listdir(str(dest)), [])
            q = self._product("prod-name-" + where)
            (q / "targets").mkdir()
            ndest = (q / "other") if where == "inside" else (self.tmp / ("ndest-" + where))
            ndest.mkdir()
            os.symlink(str(ndest), str(q / "targets" / "one"))
            rc, out, err = self._add(q, "one", ext)
            self.assertEqual(rc, 2, out + err)
            self.assertEqual(json.loads(out)["error"]["code"], "symlink_escape")
            self.assertEqual(os.listdir(str(ndest)), [])
        managed = self.tmp / "managed"
        _init_repo(managed, {"README.md": "# m\n"})
        _write_config(managed, "schema: agentik.repo/1\nrole: managed\n")
        rc, out, err = self._add(managed, "one", ext)
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(json.loads(out)["error"]["code"], "not_product_repo")
        self.assertFalse((managed / "targets").exists())


class TestR7OneBadTargetStub(Base):
    def test_status_reads_past_an_unreadable_stub(self):
        prod = self.tmp / "prod"
        _init_repo(prod, {"README.md": "# p\n"})
        _write_config(prod, "schema: agentik.repo/1\nrole: product\n")
        good = self.tmp / "good-ext"
        _init_repo(good, {"src.py": "x = 1\n"})

        def target(*argv):
            out, err = io.StringIO(), io.StringIO()
            rc = repo_cli.run_target(list(argv) + ["--product-repo", str(prod), "--json"],
                                     out=out, err=err, env=self.env)
            return rc, json.loads(out.getvalue())

        rc, _ = target("add", "good", str(good))
        self.assertEqual(rc, 0)
        bad = prod / "targets" / "bad"
        bad.mkdir()
        (bad / "target.yaml").write_text(
            'schema: agentik.target/1\nname: bad\ncheckout_path: "%s"\nbranch_policy: "pr\nx"\n'
            'worktree: "required"\n' % good, encoding="utf-8")
        binary = prod / "targets" / "bin"
        binary.mkdir()
        (binary / "target.yaml").write_bytes(b"schema: agentik.target/1\nname: \xff\n")

        found = repo_cli.discover_targets(str(prod))
        self.assertEqual(sorted(found), ["bad", "bin", "good"])
        self.assertTrue(found["bad"].get("error"))
        self.assertTrue(found["bin"].get("error"))

        rc, doc = target("status")
        self.assertEqual(rc, 1)
        rows = {r["name"]: r for r in doc["targets"]}
        self.assertEqual(rows["good"]["state"], "ok")
        for name in ("bad", "bin"):
            self.assertEqual(rows[name]["state"], "fail")
            self.assertEqual(rows[name]["error"]["code"], "invalid_target_yaml")
            self.assertTrue(rows[name]["error"]["reason"])
        rc, doc = target("status", "good")
        self.assertEqual(rc, 0)
        rc, doc = target("status", "bad")
        self.assertEqual(rc, 2)
        self.assertEqual(doc["error"]["code"], "invalid_target_yaml")

        out, err = io.StringIO(), io.StringIO()
        repo_cli.run_repo(["status", str(good), "--product-repo", str(prod), "--db", str(self.db), "--json"],
                          out=out, err=err, env=self.env)
        self.assertEqual(json.loads(out.getvalue())["repo"]["posture"], "external", err.getvalue())

        # Text mode: the unreadable stub is a fail row naming the code.
        out, err = io.StringIO(), io.StringIO()
        rc = repo_cli.run_target(["status", "--product-repo", str(prod)], out=out, err=err, env=self.env)
        self.assertEqual(rc, 1)
        self.assertIn("invalid_target_yaml", out.getvalue() + err.getvalue())


if __name__ == "__main__":
    unittest.main()
