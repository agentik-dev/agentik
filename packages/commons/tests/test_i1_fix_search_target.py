"""Tests for s2-cli-work-repo-search-2: `search` scope, the Markdown scan, read-only search,
git location variables, busy or foreign stores, and `target` stubs (R1 to R7).

Every store, HOME and repository is under a temporary folder; no test reads the live home or
`~/.local/state`. Python 3.9 floor, stdlib only.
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
if str(ROOT / "lib") not in sys.path:
    sys.path.insert(0, str(ROOT / "lib"))

from agentik_core import repo_cli, search_cli, state_db  # noqa: E402

# The repository a finding parked with no import names (schema 2's `park_finding`).
PARKED_BY = state_db.Identity("/made-up/records", "folder")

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
        return state_db.open(str(self.db), create=True)


class TestR1ScopeByCommonDir(Base):
    def test_shared_folder_name_never_leaks_and_linked_worktree_still_reads(self):
        a = self.tmp / "a" / "proj"
        b = self.tmp / "b" / "proj"
        _init_repo(a, {"history/rows/zeb/row.md": _row_md("zeb", "zebraword alpha")})
        _init_repo(b, {"history/rows/gir/row.md": _row_md("gir", "giraffeword alpha")})
        # Schema 2 refuses a second repository under a taken name, so a name held by two
        # repositories comes from a migrated store alone: the schema 1 fixture writes it.
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "state_db_schema1_search_target", str(ROOT / "tests" / "fixtures" / "state_db_schema1.py"))
        schema1 = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(schema1)
        conn = schema1.open(str(self.db))
        try:
            schema1.import_hq(conn, str(a), NOW)
            schema1.import_hq(conn, str(b), NOW + 10)   # ten seconds apart: each run's own second
            # --records-repo is an exact match (parked before the migration holds `proj` shared).
            schema1.park_finding(conn, records_repo="other", ext_id="o1", level="S3",
                                 finding="recordsword other", now=NOW)
            schema1.park_finding(conn, records_repo="proj", ext_id="o2", level="S3",
                                 finding="recordsword proj", now=NOW)
            names = sorted(r[0] for r in conn.execute("SELECT records_repo FROM work_items"))
            self.assertEqual(names, ["proj", "proj"])
        finally:
            conn.close()
        from test_statedb_schema2_store import prepare_legacy
        prepare_legacy(self.db)
        conn = self.new_store()
        try:
            held = conn.execute("SELECT repo_id, held FROM records_names WHERE name = ?",
                                ("proj",)).fetchall()
            self.assertEqual(held, [(None, "shared")])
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
        conn = state_db.open(str(lone), create=True)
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
            state_db.park_finding(conn, records_repo=str(b),
                                  identity=PARKED_BY, ext_id="p1", level="S3",
                                  finding="pathword in b", now=NOW)
            state_db.park_finding(conn, records_repo=str(b / "history"),
                                  identity=PARKED_BY, ext_id="p2", level="S3",
                                  finding="pathword under b", now=NOW)
            # An artifact with no work item: in scope only inside the caller's checkout.
            art = b / "review.md"
            art.write_text("artifactword report\n", encoding="utf-8")
            state_db.add_review_artifact(conn, str(art), None, NOW)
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
        env["AGENTIK_STATE_DB"] = str(home / ".local/state/agentik/state.db")
        return env

    def test_plain_search_writes_nothing_and_says_unindexed(self):
        repo = self.tmp / "proj"
        _init_repo(repo, {"README.md": "# r\n"})
        home = self.tmp / "h1"
        store = home / ".local" / "state" / "agentik" / "state.db"
        store.parent.mkdir(parents=True)
        env = self._home_env(home)
        conn = state_db.open(str(store), create=True)
        try:
            search_cli.index_store(conn)
            state_db.park_finding(conn, records_repo=str(repo),
                                  identity=PARKED_BY, ext_id="n1", level="S3",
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

        holder = state_db.open(db, create=True)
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


class TestR11GitPathsReadAsBytes(Base):
    def test_carriage_return_and_non_utf8_index_paths(self):
        a = self.tmp / "a" / "proj"
        _init_repo(a, {
            "notes.md": "# Notes\nquartz token in tracked notes\n",
            "cr\rname.md": "crtracked here\n",
            "crlf\r\nname.md": "crlftracked here\n",
        })
        # Untracked files at the names a newline translation would read instead.
        (a / "cr\nname.md").write_text("cruntracked here\n", encoding="utf-8")
        (a / "crlf\nname.md").write_text("crlfuntracked here\n", encoding="utf-8")
        self.new_store().close()
        db = str(self.db)

        def md_hits(word):
            return self.search_json(word, "--repo", str(a), "--db", db, "--markdown")["hits"]

        for word in ("crtracked", "crlftracked"):
            hits = md_hits(word)
            self.assertEqual(len(hits), 1, word)
            self.assertIn(word, hits[0]["snippet"])
        for word in ("cruntracked", "crlfuntracked"):
            self.assertEqual(md_hits(word), [], word)
        self.assertEqual(
            sorted(p for p in search_cli._tracked_markdown(str(a)) if p.startswith("cr")),
            ["cr\rname.md", "crlf\r\nname.md"],
        )

        # An index entry whose path is not UTF-8.
        blob = _git(a, "hash-object", "-w", "notes.md")
        subprocess.run(
            [b"git", b"-C", os.fsencode(str(a)), b"update-index", b"--add", b"--cacheinfo",
             b"100644," + blob.encode("ascii") + b",bad\xffname.md"],
            env=_git_env(a.parent), stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
        )
        doc = self.search_json("quartz", "--repo", str(a), "--db", db, "--markdown")
        self.assertIn("notes.md", [h["path"] for h in doc["hits"]])
        rc, out, err = self.search("quartz", "--repo", str(a), "--db", db, "--markdown")
        self.assertEqual(rc, 0, out + err)
        self.assertNotIn("Traceback", out + err)
        out_s, err_s = io.StringIO(), io.StringIO()
        rc = repo_cli.run_repo(["status", str(a), "--db", db, "--json"], out=out_s, err=err_s, env=self.env)
        self.assertEqual(json.loads(out_s.getvalue())["repo"]["is_git"], True, err_s.getvalue())


class TestR12StubValuesMustBeStrings(Base):
    def test_a_non_string_stub_value_is_an_unreadable_stub(self):
        prod = self.tmp / "prod"
        _init_repo(prod, {"README.md": "# p\n"})
        _write_config(prod, "schema: agentik.repo/1\nrole: product\n")
        good = self.tmp / "good-ext"
        _init_repo(good, {"src.py": "x = 1\n"})
        db = str(self.db)

        def target(*argv):
            out, err = io.StringIO(), io.StringIO()
            rc = repo_cli.run_target(list(argv) + ["--product-repo", str(prod), "--json"],
                                     out=out, err=err, env=self.env)
            return rc, json.loads(out.getvalue())

        def repo(*argv):
            out, err = io.StringIO(), io.StringIO()
            rc = repo_cli.run_repo(list(argv) + ["--product-repo", str(prod), "--db", db, "--json"],
                                   out=out, err=err, env=self.env)
            return rc, json.loads(out.getvalue())

        self.assertEqual(target("add", "good", str(good))[0], 0)
        bad = prod / "targets" / "bad"
        bad.mkdir()
        head = "schema: agentik.target/1\n"
        kinds = {
            "list": head + "name: bad\ncheckout_path:\n  - a\n  - b\n",
            "mapping": head + "name: bad\ncheckout_path:\n  k: v\n",
            "int": head + "name: bad\ncheckout_path: 5\n",
            "bool": head + "name: bad\ncheckout_path: true\n",
            "common_dir": head + 'name: bad\ncheckout_path: "%s"\ncommon_dir: 5\n' % good,
            "name": head + 'name:\n  - a\ncheckout_path: "%s"\n' % good,
        }
        for kind, text in kinds.items():
            (bad / "target.yaml").write_text(text, encoding="utf-8")
            rc, doc = target("status")
            self.assertEqual(rc, 1, kind)
            rows = {r["name"]: r for r in doc["targets"]}
            self.assertEqual(sorted(rows), ["bad", "good"], kind)
            self.assertEqual(rows["good"]["state"], "ok", kind)
            self.assertEqual(rows["bad"]["state"], "fail", kind)
            self.assertEqual(rows["bad"]["error"]["code"], "invalid_target_yaml", kind)
            self.assertTrue(rows["bad"]["error"]["reason"], kind)
            self.assertEqual(target("status", "good")[0], 0, kind)
            rc, doc = target("status", "bad")
            self.assertEqual(rc, 2, kind)
            self.assertEqual(doc["error"]["code"], "invalid_target_yaml", kind)
            rc, doc = repo("status", str(good))
            self.assertEqual(doc["repo"]["posture"], "external", kind)
            rc, doc = repo("list", str(good))
            self.assertEqual([r["posture"] for r in doc["repos"]], ["external"], kind)


class TestR13TargetNameReadsBackAsWritten(Base):
    def test_numeric_and_boolean_looking_names(self):
        prod = self.tmp / "prod"
        _init_repo(prod, {"README.md": "# p\n"})
        _write_config(prod, "schema: agentik.repo/1\nrole: product\n")
        ext = self.tmp / "ext"
        _init_repo(ext, {"src.py": "x = 1\n"})

        def target(*argv):
            out, err = io.StringIO(), io.StringIO()
            rc = repo_cli.run_target(list(argv) + ["--product-repo", str(prod), "--json"],
                                     out=out, err=err, env=self.env)
            return rc, json.loads(out.getvalue())

        names = ["007", "1.50", "true"]
        for name in names:
            rc, doc = target("add", name, str(ext))
            self.assertEqual(rc, 0, doc)
            rc, doc = target("status", name)
            self.assertEqual(rc, 0, doc)
            self.assertEqual([r["name"] for r in doc["targets"]], [name])
            self.assertEqual(doc["targets"][0]["state"], "ok")
        rc, doc = target("status")
        self.assertEqual(rc, 0, doc)
        self.assertEqual(sorted(r["name"] for r in doc["targets"]), sorted(names))


class TestR14MarkdownOrder(Base):
    def test_hits_come_in_tracked_paths_byte_order(self):
        a = self.tmp / "a" / "proj"
        _init_repo(a, {
            "notes.md": "orderword in notes\n",
            "docs/a.md": "orderword in docs\n",
            "Zed.md": "orderword in Zed\n",
            "docs/sub/b.md": "orderword in sub\n",
        })
        self.new_store().close()
        db = str(self.db)
        doc = self.search_json("orderword", "--repo", str(a), "--db", db, "--markdown")
        self.assertEqual([h["path"] for h in doc["hits"]],
                         ["Zed.md", "docs/a.md", "docs/sub/b.md", "notes.md"])
        # A folder's files do not come before its subfolders' (the base's walk gave notes.md).
        doc = self.search_json("orderword", "--repo", str(a), "--db", db, "--markdown",
                               "--limit", "2")
        self.assertEqual([h["path"] for h in doc["hits"]], ["Zed.md", "docs/a.md"])
        helps = {a_.dest: a_.help or "" for a_ in search_cli._build_search_parser()._actions}
        self.assertIn("byte order", helps["markdown"])


class _TargetVerbs(Base):
    """The four verbs of R15 to R17 against one product repository, each in JSON."""

    def _product(self, config: str = "schema: agentik.repo/1\nrole: product\n") -> Path:
        self.prod = self.tmp / "prod"
        _init_repo(self.prod, {"README.md": "# p\n"})
        _write_config(self.prod, config)
        return self.prod

    def target(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        rc = repo_cli.run_target(list(argv) + ["--product-repo", str(self.prod), "--json"],
                                 out=out, err=err, env=self.env)
        self.assertNotIn("Traceback", err.getvalue())
        return rc, json.loads(out.getvalue())

    def repo(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        rc = repo_cli.run_repo(list(argv) + ["--product-repo", str(self.prod), "--db", str(self.db),
                                             "--json"], out=out, err=err, env=self.env)
        self.assertNotIn("Traceback", err.getvalue())
        return rc, json.loads(out.getvalue())


class TestR15StubNameAsWritten(_TargetVerbs):
    NAMES = ["42", "0", "00", "1.5", "3.11", "0.0", "false", "007", "1.50", "true"]

    def _listed(self, how: str) -> None:
        rc, doc = self.target("status")
        rows = sorted((r["name"], r["state"]) for r in doc["targets"])
        self.assertEqual((rc, rows), (0, sorted((n, "ok") for n in self.NAMES)), how)

    def _reads_back(self, exts: dict, how: str) -> None:
        self._listed(how)
        for name, ext in exts.items():
            rc, doc = self.target("status", name)
            self.assertEqual(rc, 0, (how, name, doc))
            self.assertEqual([r["name"] for r in doc["targets"]], [name], how)
            rc, doc = self.repo("status", str(ext))
            self.assertEqual((rc, doc["repo"]["posture"], doc["repo"]["target_name"]),
                             (0, "external", name), how)
        rc, doc = self.repo("list", *[str(ext) for ext in exts.values()])
        self.assertEqual([(r["top"], r["posture"], r["target_name"]) for r in doc["repos"]],
                         [(str(ext), "external", name) for name, ext in exts.items()], how)

    def test_a_name_the_base_wrote_unquoted_reads_back_as_given(self):
        self._product()
        template = self.tmp / "ext-template"
        _init_repo(template, {"src.py": "x = 1\n"})
        exts = {}
        for i, name in enumerate(self.NAMES):
            ext = self.tmp / ("ext%d" % i)
            shutil.copytree(str(template), str(ext), symlinks=True)
            exts[name] = ext
            rc, doc = self.target("add", name, str(ext))
            self.assertEqual(rc, 0, doc)
        self._listed("quoted, as the head's add writes it")
        # The base's add wrote `"name: %s" % name`: the same stub with the name unquoted.
        for name in self.NAMES:
            stub = self.prod / "targets" / name / "target.yaml"
            text = stub.read_text(encoding="utf-8")
            self.assertIn('\nname: "%s"\n' % name, text)
            stub.write_text(text.replace('\nname: "%s"\n' % name, "\nname: %s\n" % name),
                            encoding="utf-8")
        self._reads_back(exts, "unquoted, as the base's add wrote it")


class TestR16CheckoutNameWithALineBreak(Base):
    def _repo_status(self, path: Path) -> dict:
        out, err = io.StringIO(), io.StringIO()
        rc = repo_cli.run_repo(["status", str(path), "--db", str(self.db), "--json"],
                               out=out, err=err, env=self.env)
        self.assertNotIn("Traceback", err.getvalue())
        self.assertEqual(rc, 0, err.getvalue())
        return json.loads(out.getvalue())["repo"]

    def _is(self, got: dict, checkout: Path, how) -> None:
        # The JSON writer drops a control byte from a path, so the answer is told by its inode.
        st = os.stat(str(checkout / ".git"))
        self.assertEqual((got["is_git"], got["dev"], got["ino"]), (True, st.st_dev, st.st_ino), how)

    def test_a_checkout_answers_for_itself(self):
        self.new_store().close()
        db = str(self.db)
        for key, ch in (("cr", "\r"), ("lf", "\n"), ("ff", "\f"), ("ls", " ")):
            # The checkout's own name holds the character; then a sibling under the part before it.
            side = self.tmp / ("side-" + key)
            inner = side / ("a" + ch + "b")
            _init_repo(inner, {"inner.md": "innerword here\n"})
            for with_sibling in (False, True):
                if with_sibling:
                    _init_repo(side / "a", {"other.md": "otherword here\n"})
                how = (key, with_sibling)
                got = self._repo_status(inner)
                self._is(got, inner, how)
                hits = self.search_json("innerword", "--repo", str(inner), "--db", db, "--markdown")
                self.assertEqual([h["path"] for h in hits["hits"]], ["inner.md"], how)
                hits = self.search_json("otherword", "--repo", str(inner), "--db", db, "--markdown")
                self.assertEqual(hits["hits"], [], how)
            # A parent folder's name holds the character.
            nested = self.tmp / ("t" + ch + key) / "r"
            _init_repo(nested, {"r.md": "nestedword here\n"})
            got = self._repo_status(nested)
            self._is(got, nested, key)
            hits = self.search_json("nestedword", "--repo", str(nested), "--db", db, "--markdown")
            self.assertEqual([h["path"] for h in hits["hits"]], ["r.md"], key)


class TestR17ConfigTargetPathNotAString(_TargetVerbs):
    def test_a_config_entry_whose_path_is_not_a_string_is_one_fail_row(self):
        head = "schema: agentik.repo/1\nrole: product\ntargets:\n  cfgt:\n"
        kinds = {
            "list": head + "    checkout_path:\n      - a\n      - b\n",
            "mapping": head + "    checkout_path:\n      k: v\n",
            "float": head + "    checkout_path: 1.5\n",
            "path list": head + "    path:\n      - a\n",
            "common_dir mapping": head + '    checkout_path: "/nowhere"\n    common_dir:\n      k: v\n',
        }
        self._product()
        good = self.tmp / "good-ext"
        _init_repo(good, {"src.py": "x = 1\n"})
        other = self.tmp / "other"
        _init_repo(other, {"o.py": "x = 1\n"})
        self.assertEqual(self.target("add", "good", str(good))[0], 0)
        for kind, config in kinds.items():
            _write_config(self.prod, config)
            rc, doc = self.target("status")
            self.assertEqual(rc, 1, (kind, doc))
            rows = {r["name"]: r for r in doc["targets"]}
            self.assertEqual(sorted(rows), ["cfgt", "good"], kind)
            self.assertEqual(rows["good"]["state"], "ok", kind)
            self.assertEqual((rows["cfgt"]["state"], rows["cfgt"]["error"]["code"]),
                             ("fail", "invalid_target_yaml"), kind)
            rc, doc = self.target("status", "cfgt")
            self.assertEqual((rc, doc["error"]["code"]), (2, "invalid_target_yaml"), kind)
            self.assertEqual(self.target("status", "good")[0], 0, kind)
            rc, doc = self.repo("status", str(other))
            self.assertEqual((rc, doc["repo"]["posture"]), (0, "unconfigured"), kind)
            rc, doc = self.repo("status", str(good))
            self.assertEqual((rc, doc["repo"]["posture"]), (0, "external"), kind)
            rc, doc = self.repo("list", str(good), str(other))
            self.assertEqual([r["posture"] for r in doc["repos"]], ["external", "unconfigured"], kind)


class TestR18WorktreeListAsWritten(Base):
    """`repo status` of a checkout whose name or a parent's holds a line break shows the write
    lease of that checkout alone, never the lease of the repository beside it."""

    # (case, the folder above the checkout, the checkout's own name, the sibling's name)
    CASES = [
        ("cr ends the own name", "", "c\r", "c"),
        ("lf inside the own name", "", "a\nb", "a"),
        ("lf ends the own name", "", "c\n", "c"),
        ("lf inside a parent's name", "p\nq", "r", "p"),
        ("lf ends a parent's name", "s\n", "r", "s"),
        ("ff ends the own name", "", "c\f", "c"),
        ("u+2028 ends the own name", "", "c ", "c"),
    ]

    def test_a_checkout_shows_its_own_lease_alone(self):
        template = self.tmp / "template"
        _init_repo(template, {"t.md": "x\n"})
        conn = self.new_store()
        cases = []
        for i, (how, parent, own, sibling) in enumerate(self.CASES):
            base = self.tmp / ("case-%d" % i)
            checkout = (base / parent / own) if parent else (base / own)
            beside = base / sibling
            for path in (checkout, beside):
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(str(template), str(path), symlinks=True)
            self.assertTrue(state_db.take_lease(conn, str(checkout), "own", "build", 600, NOW))
            self.assertTrue(state_db.take_lease(conn, str(beside), "other", "build", 600, NOW))
            cases.append((how, checkout))
        conn.close()
        for how, checkout in cases:
            with self.subTest(case=how):
                out, err = io.StringIO(), io.StringIO()
                rc = repo_cli.run_repo(["status", str(checkout), "--db", str(self.db), "--json"],
                                       out=out, err=err, env=self.env, now=NOW)
                self.assertNotIn("Traceback", err.getvalue())
                self.assertEqual(rc, 0, err.getvalue())
                leases = json.loads(out.getvalue())["repo"]["leases"]
                self.assertEqual([lease["session_id"] for lease in leases], ["own"])


class TestR19StubNameBeyondADouble(TestR15StubNameAsWritten):
    """R15's reading for a name that reads as a float beyond a double's range: the base's
    `add` wrote it unquoted, and the reader refuses that scalar as a float that overflows."""

    NAMES = ["1.5e999", "9.e999", "1.8e308"]


class TestR20OnlyAnOverflowingNameIsReadAgain(_TargetVerbs):
    """R19's second read is taken where the stub's load was refused for its `name:` scalar
    being a float beyond a double's range, and for no other refusal: each stub here is one
    `invalid_target_yaml` row under its folder's name, through the four verbs."""

    TAIL = ['checkout_path: "<ext>"', 'common_dir: "<ext>/.git"', 'branch_policy: "pr"',
            'worktree: "required"']

    def _refused(self, forms, reason_holds=None) -> None:
        """Each form is the stub's lines below its schema line, `<ext>` and `<other>` standing
        for two clean checkouts."""
        self._product()
        ext, other = self.tmp / "ext", self.tmp / "other"
        _init_repo(ext, {"src.py": "x = 1\n"})
        _init_repo(other, {"src.py": "y = 2\n"})
        stub = self.prod / "targets" / "fold"
        stub.mkdir(parents=True)
        for how, lines in forms:
            text = "\n".join(["schema: agentik.target/1"] + lines) + "\n"
            text = text.replace("<ext>", str(ext)).replace("<other>", str(other))
            (stub / "target.yaml").write_bytes(text.encode("utf-8"))
            with self.subTest(form=how):
                rc, doc = self.target("status")
                rows = [(r["name"], r["state"], (r.get("error") or {}).get("code"))
                        for r in doc["targets"]]
                self.assertEqual((rc, rows), (1, [("fold", "fail", "invalid_target_yaml")]))
                if reason_holds:
                    reason = doc["targets"][0]["error"]["reason"]
                    self.assertTrue(any(r in reason for r in reason_holds), reason)
                rc, doc = self.target("status", "fold")
                self.assertEqual((rc, doc["error"]["code"]), (2, "invalid_target_yaml"))
                for checkout in (ext, other):
                    rc, doc = self.repo("status", str(checkout))
                    self.assertEqual((rc, doc["repo"]["posture"]), (0, "unconfigured"))
                rc, doc = self.repo("list", str(ext), str(other))
                self.assertEqual((rc, [r["posture"] for r in doc["repos"]]),
                                 (0, ["unconfigured", "unconfigured"]))

    def test_a_name_line_refused_for_its_comment_stays_refused(self):
        # Review 4's nine forms: the `name:` line is refused for a tab, a control character or
        # a line separator in its comment, before any scalar is read.
        self._refused([
            ("tab in the comment", ["name: abc #\tx"] + self.TAIL),
            ("bel in the comment", ["name: abc # \x07"] + self.TAIL),
            ("u+2028 in the comment", ["name: abc # x\u2028y"] + self.TAIL),
            ("nel in the comment", ["name: abc # x\x85y"] + self.TAIL),
            ("cr in the comment", ["name: abc # x\ry"] + self.TAIL),
            ("ff in the comment", ["name: abc # x\x0cy"] + self.TAIL),
            ("tab in the comment of an overflowing name", ["name: 1.5e999 #\tx"] + self.TAIL),
            ("a u+2028 comment hides a checkout_path",
             ['name: abc # x\u2028checkout_path: "<other>"'] + self.TAIL),
            ("a cr comment hides a checkout_path and a common_dir",
             ['name: abc # x\rcheckout_path: "<other>" # y\rcommon_dir: "<other>/.git"']
             + self.TAIL),
        ], reason_holds=("a tab", "a control character"))

    def test_an_overflowing_name_add_does_not_admit_stays_refused(self):
        # The second read asks for a name `target add` admits (review 4's mutant Y1).
        self._refused([(v, ["name: " + v] + self.TAIL) for v in
                       ("-1.5e999", "+1.5e999", "1.5E999", ".5e999", "[1.5e999]", '"1.5e999')])

    def test_an_overflowing_scalar_under_another_key_stays_refused(self):
        # The second read asks that the refused line be the `name:` line (mutant Y2).
        self._refused([
            ("worktree, no name line", self.TAIL[:3] + ["worktree: 1.5e999"]),
            ("branch_policy, no name line", self.TAIL[:2] + ["branch_policy: 1.5e999"]),
            ("checkout_path beside a good name",
             ["name: abc", "checkout_path: 1.5e999"] + self.TAIL[1:]),
        ])


class TestR20LeaseOnALinkedWorktree(Base):
    def test_the_main_checkout_shows_a_lease_held_on_its_linked_worktree(self):
        # Every record of the NUL-separated worktree list is read, not the first alone
        # (review 4's mutant Y3).
        main = self.tmp / "main"
        _init_repo(main, {"t.md": "x\n"})
        linked = self.tmp / "linked"
        _git(main, "worktree", "add", "-q", "-b", "side", str(linked))
        conn = self.new_store()
        self.assertTrue(state_db.take_lease(conn, str(main), "onmain", "build", 600, NOW))
        self.assertTrue(state_db.take_lease(conn, str(linked), "onlinked", "build", 600, NOW))
        conn.close()
        for checkout in (main, linked):
            out, err = io.StringIO(), io.StringIO()
            rc = repo_cli.run_repo(["status", str(checkout), "--db", str(self.db), "--json"],
                                   out=out, err=err, env=self.env, now=NOW)
            self.assertEqual(rc, 0, err.getvalue())
            leases = json.loads(out.getvalue())["repo"]["leases"]
            self.assertEqual(sorted(lease["session_id"] for lease in leases),
                             ["onlinked", "onmain"], str(checkout))


if __name__ == "__main__":
    unittest.main()
