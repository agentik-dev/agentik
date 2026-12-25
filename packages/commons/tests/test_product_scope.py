"""Every read and write of the store is scoped to its product (row s2-work-cutover, item 1.1).

Two made-up products, Alpha and Beta, hold the same row key, the same branch and the same
finding id in one store. P1: the snapshot, the distillation and the closures carried hold one
product's records, and an identity that does not resolve is refused. P2: a gate job joins by the
repository it ran in and is compared with the tip. P3: `state backup` is the whole store, outside
git. P4: the two products together, and a restore on another machine. P5: a version 2 store.
Every store, `HOME` and repository lives in a temporary folder. Python 3.9 floor.
"""
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import test_state_import as si  # noqa: E402  (its verbs' fixture)

from agentik_core import distill  # noqa: E402

state_db, work_cli = si.state_db, si.work_cli
NOW, DAY, SNAP = si.NOW, si.DAY, si.SNAP
NICE = si.NICE_HEAD


def row(key, title, *, repo="", branch="", done=""):
    cells = [("level", "S2"), ("from", "a plan"), ("repo", repo), ("branch", branch),
             ("done", done)]
    return ("# Row %s: %s\n\n| item | value |\n|---|---|\n" % (key, title)
            + "".join("| %s | %s |\n" % c for c in cells if c[1] or c[0] == "done"))


class ScopeBase(si.VerbBase):
    """Two products in one store; the `prod` folder of `VerbBase` is not used."""

    def head(self, top, ref="HEAD"):
        return subprocess.run([si.s2.GIT, "-C", str(top), "rev-parse", ref], check=True,
                              stdout=subprocess.PIPE, universal_newlines=True).stdout.strip()

    def commit(self, top, name="more"):
        (Path(top) / name).write_text(name + str(time.time()))
        self.git(top, "add", name)
        self.git(top, "commit", "-q", "-m", name)
        return self.head(top)

    def product(self, name, rows, *, nice=("n1",), at=None, more=None) -> Path:
        """A git repository of records: `rows` by key, and a wish list whose findings name it."""
        top = Path(at or self.tmp / name)
        top.mkdir(parents=True)
        self.git(top, "init", "-q", "-b", "main")
        for key, text in rows.items():
            path = top / "history" / "rows" / key / "row.md"
            path.parent.mkdir(parents=True)
            path.write_text(text)
        (top / "NICE_TO_HAVE.md").write_text(NICE + "".join(
            "| %s | S3 | tool | the %s finding %s | none | review 1 |\n" % (n, name, n)
            for n in nice))
        for rel, text in (more or {}).items():
            (top / rel).parent.mkdir(parents=True, exist_ok=True)
            (top / rel).write_text(text)
        self.git(top, "add", ".")
        self.git(top, "commit", "-q", "-m", "records")
        return top

    def both(self):
        """Alpha and Beta, imported: one open item, one closed item and one finding each, all
        under the same keys."""
        tops = []
        for name in ("alpha", "beta"):
            top = self.product(name, {
                "shared": row("shared", "the %s work" % name, repo=name, branch="shared"),
                "old": row("old", "the %s past" % name)}, nice=("n1", "n2"))
            self.ok(self.work("import-rows", str(top)))
            self.ok(self.work("close", "old", "--repo", name))
            tops.append(top)
        self.write("UPDATE findings SET status = 'closed' WHERE ext_id = 'n2'")
        return tops

    def write(self, sql, args=()):
        c = self.raw()
        c.execute(sql, args)
        c.commit()

    def job(self, job_id, repo, head, *, label=None, rc=0, ended=NOW):
        """One gate result, by the writer the gate uses."""
        folder = self.tmp / "results"
        folder.mkdir(exist_ok=True)
        c = self.open()
        state_db.record_gate_result(c, {
            "id": job_id, "repo": str(repo), "head": head, "label": label, "exit": rc,
            "command": ["true"], "started": ended - 60, "ended": ended, "seconds": 60.0,
            "log": None}, str(folder / (job_id + ".json")))
        c.close()

    def show(self, key, *argv):
        return self.ok(self.work("show", key, *argv))["row"]

    def snapshot(self, top):
        return json.loads((Path(top) / SNAP).read_text(encoding="utf-8"))

    def distill(self, top, **kw):
        c = self.open()
        with mock.patch.object(time, "time", return_value=NOW):
            return distill.distill_milestone(c, str(top), 4, **kw)

    def tree(self, top, branch, *, base="HEAD") -> Path:
        path = Path(top) / ".claude" / "worktrees" / branch
        self.git(top, "worktree", "add", "-q", "-b", branch, str(path), base)
        return path


class TestP1Products(ScopeBase):
    def test_a_products_snapshot_holds_no_row_of_another(self):
        alpha, beta = self.both()
        for top, other in ((alpha, "beta"), (beta, "alpha")):
            got = self.ok(self.state("export", str(top)))
            doc = self.snapshot(top)
            self.assertEqual(doc["product_id"], top.name)
            self.assertEqual([r["title"] for r in doc["work_items"]],
                             ["the %s work" % top.name])
            self.assertEqual([r["finding"] for r in doc["findings"]],
                             ["the %s finding n1" % top.name])
            self.assertEqual([r["finding"] for r in doc["closed_findings"]],
                             ["the %s finding n2" % top.name])
            self.assertEqual([(r["records_repo"], r["key"]) for r in doc["closed_tombstones"]],
                             [(top.name, "old")])
            self.assertEqual((got["work_items"], got["findings"], got["closed_tombstones"]),
                             (1, 1, 1))
            self.assertNotIn(other, (top / SNAP).read_text())

    def test_a_distillation_is_one_products_and_its_snapshot_the_exports(self):
        alpha, _beta = self.both()
        got = self.distill(alpha)
        self.assertEqual((got["open_work_items"], got["parked_s3_findings"]), (1, 1))
        for name in ("STATE.md", "DELTA-m4.md", SNAP):
            text = (alpha / name).read_text()
            self.assertIn("alpha", text)
            self.assertNotIn("beta", text)
        first = (alpha / SNAP).read_bytes()
        self.ok(self.state("export", str(alpha)))
        self.assertEqual((alpha / SNAP).read_bytes(), first)

    def test_a_distillation_to_another_folder_is_still_the_product_repositorys(self):
        alpha, _beta = self.both()
        out = self.tmp / "out"
        self.distill(alpha, out_dir=str(out))
        self.assertEqual(self.snapshot(out)["product_id"], "alpha")
        self.assertNotIn("beta", (out / "STATE.md").read_text())

    def test_the_standing_files_closures_of_another_product_are_not_carried(self):
        alpha, beta = self.both()
        self.ok(self.state("export", str(beta)))
        path = alpha / SNAP
        path.parent.mkdir()
        # Beta's own file, then a version 1 file of the whole machine
        shutil.copy(str(beta / SNAP), str(path))
        got = self.ok(self.state("export", str(alpha)))
        self.assertIn("beta", got["standing_snapshot"])
        self.assertNotIn("beta", path.read_text())
        path.write_bytes(si.data_of(si.snap(tombs=[
            si.tomb(90, "gone", "alpha"), si.tomb(91, "gone", "beta")])))
        self.ok(self.state("export", str(alpha)))
        self.assertEqual(sorted((r["records_repo"], r["key"])
                                for r in self.snapshot(alpha)["closed_tombstones"]),
                         [("alpha", "gone"), ("alpha", "old")])

    def test_a_repository_of_no_product_is_refused_and_nothing_written(self):
        self.both()
        other = self.product("gamma", {})
        why = self.refused(self.state("export", str(other)), "product_unresolved")
        self.assertIn(str(other), why)
        with self.assertRaises(state_db.ProductUnresolved):
            self.distill(other)
        self.assertFalse((other / "state").exists())
        self.assertFalse((other / "STATE.md").exists())

    def test_a_worktree_of_the_product_is_the_product(self):
        alpha, _beta = self.both()
        tree = self.tree(alpha, "side")
        self.ok(self.state("export", str(tree)))
        self.assertEqual(self.snapshot(tree)["product_id"], "alpha")

    def test_a_name_that_does_not_resolve_is_refused_by_each_verb(self):
        self.both()
        for got in (self.work("list", "--repo", "nosuch"),
                    self.work("show", "shared", "--repo", "nosuch"),
                    self.work("close", "shared", "--repo", "nosuch"),
                    self.work("order", "--repo", "nosuch"),
                    self.run_verb(work_cli.run_findings, ["list", "--repo", "nosuch"]),
                    self.run_verb(work_cli.run_findings,
                                  ["level", "n1", "S4", "--reason", "x", "--repo", "nosuch"])):
            self.refused(got, "product_unresolved")
        self.assertEqual({r["status"] for r in self.table("work_items") if r["key"] == "shared"},
                         {"open"})

    def test_each_row_is_given_its_product_as_it_is_written(self):
        self.both()
        for table in ("work_items", "findings"):
            self.assertEqual({(r["records_repo"], r["product_id"]) for r in self.table(table)},
                             {("alpha", "alpha"), ("beta", "beta")})

    def test_two_records_names_of_one_repository_are_one_product(self):
        alpha, _beta = self.both()
        self.ok(self.work("import-rows", str(alpha), "--records-repo", "second"))
        self.assertEqual({r["product_id"] for r in self.table("work_items")
                          if r["records_repo"] == "second"}, {"alpha"})
        self.ok(self.state("export", str(alpha)))
        self.assertEqual({r["records_repo"] for r in self.snapshot(alpha)["work_items"]},
                         {"alpha", "second"})

    def test_a_held_names_rows_have_no_product_until_the_name_is_claimed(self):
        alpha, _beta = self.both()
        self.write("INSERT INTO records_names (name, held, held_detail, bound_at) "
                   "VALUES ('lost', 'unknown', 'x', '2025-12-01T00:00:00Z')")
        self.write("INSERT INTO work_items (records_repo, key, status, imported_at) "
                   "VALUES ('lost', 'k', 'open', '2025-12-01T00:00:00Z')")
        self.ok(self.state("export", str(alpha)))
        self.assertNotIn("lost", (alpha / SNAP).read_text())
        self.assertEqual([r["row"] for r in self.ok(
            self.work("list", "--repo", "lost"))["rows"]], ["k"])
        self.ok(self.work("import-rows", str(alpha), "--records-repo", "lost"))
        self.assertEqual(self.items()[("lost", "k")]["product_id"], "alpha")

    def test_a_findings_item_of_another_product_is_not_named(self):
        alpha, _beta = self.both()
        theirs = self.items()[("beta", "shared")]["id"]
        self.write("UPDATE findings SET work_item_id = ? WHERE records_repo = 'alpha'",
                   (theirs,))
        self.ok(self.state("export", str(alpha)))
        doc = self.snapshot(alpha)
        self.assertEqual([r["work_item_id"] for r in doc["findings"] + doc["closed_findings"]],
                         [None, None])

    def test_the_bound_measures_one_products_snapshot(self):
        alpha, beta = self.both()
        self.write("UPDATE work_items SET title = ? WHERE records_repo = 'beta'",
                   ("x" * 20000,))
        with mock.patch.object(state_db, "MAX_SNAPSHOT_BYTES", 10000):
            self.ok(self.state("export", str(alpha)))
            self.refused(self.state("export", str(beta)), "snapshot_too_large")

    def test_a_store_below_schema_3_is_no_products_snapshot(self):
        alpha, _beta = self.both()
        self.db.unlink()
        version_2(self.db, lambda c: bind(c, "alpha", alpha))
        self.refused(self.state("export", str(alpha)), "schema_old")
        self.assertFalse((alpha / "state").exists())


class TestP2GateJobs(ScopeBase):
    def test_a_check_of_the_tip_is_current_and_an_older_one_is_stale(self):
        alpha = self.product("alpha", {"shared": row("shared", "w", branch="shared")})
        self.ok(self.work("import-rows", str(alpha)))
        tree = self.tree(alpha, "shared")
        first = self.head(tree)
        self.job("j1", tree, first, label="shared", rc=1)
        got = self.show("shared")
        self.assertEqual((got["gate"]["id"], got["gate"]["against_tip"], got["gate"]["exit"]),
                         ("j1", "current", 1))
        self.assertEqual(got["next"]["text"], "fix gate j1 exit 1")
        tip = self.commit(tree)
        got = self.show("shared")
        self.assertEqual((got["gate"]["id"], got["gate"]["against_tip"]), ("j1", "stale"))
        # what a stale check says is not the tip's
        self.assertEqual((got["head"], got["tip"], got["next"]["text"]), (tip, tip, ""))

    def test_an_older_check_that_ends_last_does_not_go_before_the_tips(self):
        alpha = self.product("alpha", {"shared": row("shared", "w", branch="shared")})
        self.ok(self.work("import-rows", str(alpha)))
        tree = self.tree(alpha, "shared")
        old = self.head(tree)
        tip = self.commit(tree)
        self.job("tip", tree, tip, label="shared", rc=0, ended=NOW)
        self.job("old", tree, old, label="shared", rc=1, ended=NOW + 900)
        got = self.show("shared")
        self.assertEqual((got["gate"]["id"], got["gate"]["against_tip"], got["head"]),
                         ("tip", "current", tip))

    def test_a_branch_with_no_worktree_has_a_tip(self):
        alpha = self.product("alpha", {"shared": row("shared", "w", branch="shared")})
        self.ok(self.work("import-rows", str(alpha)))
        self.git(alpha, "branch", "shared")
        self.job("j1", alpha, self.head(alpha), label="shared")
        got = self.show("shared")
        self.assertEqual((got["worktree"], got["gate"]["against_tip"]), (None, "current"))

    def test_with_no_tip_the_candidates_are_named_and_none_is_chosen(self):
        alpha = self.product("alpha", {"shared": row("shared", "w")})
        self.ok(self.work("import-rows", str(alpha)))
        self.job("j1", alpha, self.head(alpha), label="shared", rc=1)
        self.job("j2", alpha, None, label="shared", ended=NOW + 5)
        got = self.show("shared")
        self.assertEqual((got["gate"]["id"], got["gate"]["exit"], got["gate"]["against_tip"],
                          got["gate"]["candidates"]), (None, None, "unknown", ["j2", "j1"]))
        self.assertEqual(got["next"]["text"], "")

    def test_a_job_with_no_head_is_unknown(self):
        alpha = self.product("alpha", {"shared": row("shared", "w", branch="shared")})
        self.ok(self.work("import-rows", str(alpha)))
        self.tree(alpha, "shared")
        self.job("j1", alpha, None, label="shared")
        gate = self.show("shared")["gate"]
        self.assertEqual((gate["against_tip"], gate["candidates"]), ("unknown", ["j1"]))

    def test_two_repositories_whose_folders_have_one_name_are_two(self):
        rows = {"shared": row("shared", "w", repo="tool", branch="shared")}
        one, two = self.tmp / "a" / "tool", self.tmp / "b" / "tool"
        for top in (one, two):
            top.mkdir(parents=True)
            self.git(top, "init", "-q")
            self.commit(top)
        alpha = self.product("alpha", rows, more={".claude/agentik/config.yaml": (
            "schema: agentik.repo/1\nrole: product\ntargets:\n  tool:\n    checkout_path: %s\n"
            % json.dumps(str(one)))})
        self.ok(self.work("import-rows", str(alpha)))
        mine, theirs = self.tree(one, "shared"), self.tree(two, "shared")
        self.job("mine", mine, self.head(mine), label="shared")
        self.job("theirs", theirs, self.head(theirs), label="shared", rc=1, ended=NOW + 900)
        got = self.show("shared", "--repo-dir", str(two))
        self.assertEqual((got["worktree"], got["gate"]["id"]), (str(mine), "mine"))

    def test_a_job_of_another_repository_at_the_same_commit_is_not_this_ones(self):
        # Beta is a clone of Alpha, so one commit is the tip of the one branch in both
        alpha = self.product("alpha", {"shared": row("shared", "w", branch="shared")})
        beta = self.tmp / "beta"
        shutil.copytree(str(alpha), str(beta))
        for top in (alpha, beta):
            self.ok(self.work("import-rows", str(top)))
        mine, theirs = self.tree(alpha, "shared"), self.tree(beta, "shared")
        tip = self.head(mine)
        self.assertEqual(tip, self.head(theirs))
        self.job("theirs", theirs, tip, label="shared", rc=1, ended=NOW + 900)
        self.assertIsNone(self.show("shared", "--repo", "alpha")["gate"])
        self.job("mine", mine, tip, label="shared")
        for name, job, rc in (("alpha", "mine", 0), ("beta", "theirs", 1)):
            gate = self.show("shared", "--repo", name)["gate"]
            self.assertEqual((gate["id"], gate["exit"], gate["against_tip"]),
                             (job, rc, "current"))
        self.commit(mine)       # and a stale answer names Alpha's own job, though older
        gate = self.show("shared", "--repo", "alpha")["gate"]
        self.assertEqual((gate["id"], gate["against_tip"]), ("mine", "stale"))

    def test_a_target_no_registry_names_is_unknown(self):
        tool = self.tmp / "tool"
        tool.mkdir()
        self.git(tool, "init", "-q")
        self.commit(tool)
        alpha = self.product("alpha", {"shared": row("shared", "w", repo="`tool` (its lib)",
                                                     branch="shared")})
        self.ok(self.work("import-rows", str(alpha)))
        tree = self.tree(tool, "shared")
        self.job("j1", tree, self.head(tree), label="shared", rc=1)
        got = self.show("shared", "--repo-dir", str(tool))
        self.assertEqual((got["worktree"], got["gate"]["id"], got["gate"]["against_tip"],
                          got["gate"]["candidates"]), (None, None, "unknown", ["j1"]))

    def test_the_candidates_of_one_product_name_no_job_of_another(self):
        tops = {}
        for name in ("alpha", "beta"):      # one key, and a target neither registers
            tops[name] = self.product(name, {"shared": row("shared", "w", repo="nowhere")})
            self.ok(self.work("import-rows", str(tops[name])))
        self.job("beta-job", tops["beta"], self.head(tops["beta"]), label="shared")

        def told():
            return {r["records_repo"]: (r["gate"]["against_tip"], r["gate"]["candidates"])
                    for r in self.ok(self.work("list"))["rows"]}

        self.assertEqual(told(), {"alpha": ("unknown", []), "beta": ("unknown", ["beta-job"])})
        self.job("alpha-job", tops["alpha"], self.head(tops["alpha"]), label="shared")
        self.assertEqual(told(), {"alpha": ("unknown", ["alpha-job"]),
                                  "beta": ("unknown", ["beta-job"])})

    def test_a_bound_records_name_is_a_target(self):
        tool = self.product("tool", {})
        self.ok(self.work("import-rows", str(tool)))
        alpha = self.product("alpha", {"shared": row("shared", "w", repo="tool (its lib)",
                                                     branch="shared")})
        self.ok(self.work("import-rows", str(alpha)))
        tree = self.tree(tool, "shared")
        self.job("j1", tree, self.head(tree), label="other")
        gate = self.show("shared")["gate"]
        self.assertEqual((gate["id"], gate["against_tip"]), ("j1", "current"))

    def test_import_results_gives_each_job_its_repository(self):
        alpha = self.product("alpha", {})
        self.ok(self.work("import-rows", str(alpha)))
        gone = alpha / ".claude" / "worktrees" / "gone"
        root = self.tmp / "gate"
        for job, repo in (("a", alpha), ("b", gone), ("c", self.tmp / "nowhere"), ("d", None)):
            (root / job).mkdir(parents=True)
            (root / job / "result.json").write_text(json.dumps(
                {"id": job, "repo": None if repo is None else str(repo), "exit": 0}))
        c = self.open()
        self.assertEqual(state_db.import_results(c, str(root), now=NOW), 4)
        ids = dict(c.execute("SELECT job_id, target_repo_id FROM gate_jobs"))
        mine = c.execute("SELECT id FROM repositories WHERE product_id = 'alpha'").fetchone()[0]
        self.assertEqual(ids, {"a": mine, "b": mine, "c": None, "d": None})

    def test_a_job_written_again_for_another_repository_moves(self):
        alpha, beta = self.product("alpha", {}), self.product("beta", {})
        self.job("j1", alpha, self.head(alpha))
        self.job("j1", beta, self.head(beta))
        c = self.raw()
        self.assertEqual(c.execute(
            "SELECT r.identity FROM gate_jobs g JOIN repositories r ON r.id = g.target_repo_id"
        ).fetchall(), [(str(beta / ".git"),)])


class TestP3Backup(ScopeBase):
    def test_the_whole_store_is_written_outside_git(self):
        self.both()
        dest = self.tmp / "keep" / "all.db"
        dest.parent.mkdir()
        got = self.ok(self.state("backup", str(dest)))
        self.assertEqual((got["schema"], got["path"], got["bytes"]),
                         ("agentik.state.backup/1", str(dest), dest.stat().st_size))
        self.assertEqual(dest.stat().st_mode & 0o777, 0o600)
        self.assertEqual(os.listdir(str(dest.parent)), ["all.db"])
        copy = sqlite3.connect(str(dest))
        self.addCleanup(copy.close)
        self.assertEqual(list(copy.iterdump()), list(self.raw().iterdump()))
        self.assertEqual({r[0] for r in copy.execute("SELECT product_id FROM work_items")},
                         {"alpha", "beta"})

    def test_a_destination_inside_a_work_tree_is_refused(self):
        alpha, _beta = self.both()
        tree = self.tree(alpha, "side")
        link = self.tmp / "link"
        link.symlink_to(alpha / "history")
        for folder in (alpha, alpha / "history", alpha / ".git", tree, link):
            with self.subTest(folder=str(folder)):
                self.refused(self.state("backup", str(folder / "all.db")), "backup_in_git")
                self.assertFalse((folder / "all.db").exists())

    def test_a_destination_that_stands_or_has_no_folder_is_refused(self):
        self.both()
        dest = self.tmp / "all.db"
        dest.write_text("mine")
        self.refused(self.state("backup", str(dest)), "backup_target_invalid")
        self.assertEqual(dest.read_text(), "mine")
        self.refused(self.state("backup", str(self.tmp / "no" / "all.db")),
                     "backup_target_invalid")
        dangling = self.tmp / "dangling"
        dangling.symlink_to(self.tmp / "alpha" / "all.db")
        self.refused(self.state("backup", str(dangling)), "backup_target_invalid")
        self.assertEqual(self.state("backup", json_mode=False)[0], 2)

    def test_an_older_store_is_backed_up_as_it_is(self):
        version_2(self.db, lambda c: None)
        self.ok(self.state("backup", str(self.tmp / "all.db")))
        for path in (self.db, self.tmp / "all.db"):
            c = sqlite3.connect(str(path))
            self.assertEqual(c.execute("SELECT max(version) FROM schema_version").fetchone()[0], 2)
            c.close()


class TestP4AlphaAndBeta(ScopeBase):
    def test_one_key_one_branch_and_jobs_that_end_in_reversed_order(self):
        alpha, beta = self.both()
        a, b = self.tree(alpha, "shared"), self.tree(beta, "shared")
        a_old, b_old = self.head(a), self.head(b)
        a_tip, b_tip = self.commit(a), self.commit(b)
        # started alpha-old, alpha-tip, beta-old, beta-tip; ended the other way round
        self.job("beta-tip", b, b_tip, label="shared", rc=1, ended=NOW + 100)
        self.job("beta-old", b, b_old, label="shared", rc=0, ended=NOW + 200)
        self.job("alpha-tip", a, a_tip, label="shared", rc=0, ended=NOW + 300)
        self.job("alpha-old", a, a_old, label="shared", rc=1, ended=NOW + 400)
        self.job("beta-last", b, b_old, label="shared", rc=1, ended=NOW + 500)
        for top, tree, tip, rc in ((alpha, a, a_tip, 0), (beta, b, b_tip, 1)):
            name = top.name
            got = self.show("shared", "--repo", name, "--repo-dir", str(alpha),
                            "--repo-dir", str(beta))
            self.assertEqual((got["gate"]["id"], got["gate"]["exit"], got["gate"]["against_tip"],
                              got["head"], got["tip"], got["worktree"]),
                             (name + "-tip", rc, "current", tip, tip, str(tree)))
            text = json.dumps(got)
            other = "beta" if name == "alpha" else "alpha"
            self.assertNotIn(other, text)
        self.ok(self.state("export", str(alpha)))
        self.distill(alpha)
        for name in (SNAP, "STATE.md", "DELTA-m4.md"):
            self.assertNotIn("beta", (alpha / name).read_text())

    def test_the_derived_status_of_one_product_names_nothing_of_the_other(self):
        alpha, beta = self.both()
        trees = {top.name: self.tree(top, "shared") for top in (alpha, beta)}
        for top, rc in ((alpha, 0), (beta, 1)):
            name, tree = top.name, trees[top.name]
            tip = self.commit(tree)
            self.job("%s-tip" % name, tree, tip, label="shared", rc=rc, ended=NOW + 100 * rc)
            (top / "history" / "rows" / "shared" / "build-1.md").write_text(
                "# Build 1\n\n| item | value |\n|---|---|\n| stage | first build |\n"
                "| head | `%s` |\n| gate | `%s-tip` running |\n" % (tip, name))
        for top, rc in ((alpha, 0), (beta, 1)):
            name, other = top.name, "beta" if top == alpha else "alpha"
            doc = self.ok(self.work("status", "--closed", "--repo", name))
            (got,) = doc["rows"]
            self.assertEqual((got["row"], got["records_repo"], got["stage"], got["worktree"]),
                             ("shared", name, "built", str(trees[name])))
            self.assertEqual((got["gate"], got["tip"]),
                             ({"id": name + "-tip", "exit": rc}, self.head(trees[name])))
            self.assertEqual((doc["home"], [r["row"] for r in doc["closed"]], doc["skipped"]),
                             (str(top), ["old"], []))
            self.assertNotIn(other, json.dumps(doc))
            for flags in ((), ("--handbacks",), ("--lines",), ("--check",)):
                out, err = io.StringIO(), io.StringIO()
                rc = work_cli.run_work(["status", "--repo", name] + list(flags), out=out, err=err,
                                       env=self.env, now=NOW, cwd=str(self.tmp))
                self.assertEqual((rc, err.getvalue()), (0, ""), out.getvalue())
                self.assertNotIn(other, out.getvalue(), flags)
        # one name, two products: a repo cell reaches the other only where it names it
        self.assertEqual({r["records_repo"]: r["tip"] for r in self.ok(
            self.work("status"))["rows"]}, {n: self.head(t) for n, t in trees.items()})

    def test_an_import_of_one_product_that_fails_closed_leaves_the_other(self):
        alpha, beta = self.both()
        before = self.whole()
        path = beta / "history" / "rows" / "shared" / "row.md"
        path.write_text(path.read_text().replace("| done |  |\n", ""))
        self.git(beta, "commit", "-q", "-a", "-m", "a row with no done cell")
        text = json.dumps(self.refused(self.work("import-rows", str(beta)), "source_mismatch"))
        self.assertIn("history/rows/shared/row.md", text)
        self.assertNotIn("alpha", text)
        self.assertEqual(self.whole(), before)
        # Alpha's own is read against Alpha's records: Beta's are no `store_only` of it
        got = self.ok(self.work("import-rows", str(alpha)))
        self.assertEqual((got["warnings"], got["sources"]),
                         ([], {"row": 2, "handoff": 0, "nice": 2}))
        self.assertNotIn("beta", json.dumps(got))

    def test_a_restore_on_another_machine_gives_the_records_back(self):
        alpha, _beta = self.both()
        self.ok(self.state("export", str(alpha)))
        kept = (alpha / SNAP).read_bytes()
        was = {k: {c: v for c, v in r.items() if c != "imported_at"}
               for k, r in self.items().items() if k[0] == "alpha" and r["status"] == "open"}
        # the other machine: another store, another path, another folder name
        clone = self.tmp / "machine-2" / "work" / "a-clone"
        clone.parent.mkdir(parents=True)
        shutil.copytree(str(alpha), str(clone))
        self.db = self.tmp / "machine-2" / "state.db"
        self.env["AGENTIK_STATE_DB"] = str(self.db)
        got = self.ok(self.state("import", str(clone)))
        self.assertEqual(got["product_id"], "alpha")
        self.assertEqual(got["names_held"], [])
        now = {k: {c: v for c, v in r.items() if c != "imported_at"}
               for k, r in self.items().items() if r["status"] == "open"}
        self.assertEqual(now, was)
        self.assertEqual({k: r["status"] for k, r in self.items().items()},
                         {("alpha", "shared"): "open", ("alpha", "old"): "closed"})
        self.assertEqual({k: r["status"] for k, r in self.findings().items()},
                         {("alpha", "n1"): "parked", ("alpha", "n2"): "closed"})
        self.assertEqual(self.names()["alpha"][0], str(clone / ".git"))
        (clone / SNAP).unlink()
        self.ok(self.state("export", str(clone)))
        self.assertEqual((clone / SNAP).read_bytes(), kept)
        # the records read again there are the same product's, under the same name
        self.git(clone, "checkout", "-q", "--", ".")
        self.ok(self.work("import-rows", str(clone)))
        self.assertEqual({k[0] for k in self.items()}, {"alpha"})
        self.assertEqual(self.items()[("alpha", "old")]["status"], "closed")

    def test_a_snapshot_of_one_product_is_not_restored_as_another(self):
        alpha, beta = self.both()
        self.ok(self.state("export", str(alpha)))
        (beta / "state").mkdir()
        shutil.copy(str(alpha / SNAP), str(beta / SNAP))
        before = self.whole()
        self.refused(self.state("import", str(beta)), "product_mismatch")
        self.assertEqual(self.whole(), before)
        # nor over the flag, nor into a repository of its own where the product is bound
        self.refused(self.state("import", str(alpha), "--records-repo", "beta"),
                     "product_mismatch")
        other = self.product("gamma", {})
        (other / "state").mkdir()
        shutil.copy(str(alpha / SNAP), str(other / SNAP))
        self.refused(self.state("import", str(other)), "records_repo_taken")
        self.assertEqual(self.whole(), before)


def bind(c, name, top):
    """`name` bound to the repository at `top` in a version 2 store."""
    c.execute("INSERT INTO repositories (identity, kind, first_seen_at) VALUES (?, 'git', ?)",
              (str(Path(top) / ".git"), "2025-12-01T00:00:00Z"))
    c.execute("INSERT INTO records_names (name, repo_id, bound_at) SELECT ?, id, ? FROM "
              "repositories WHERE identity = ?", (name, "2025-12-01T00:00:00Z",
                                                  str(Path(top) / ".git")))


def version_2(db, fill):
    """A version 2 store at `db`, by its own statements, with what `fill` writes."""
    c = sqlite3.connect(str(db), isolation_level=None)
    for stmt in state_db._V1 + state_db._V2 + state_db._V2_TRIGGERS:
        c.execute(stmt)
    for n in (1, 2):
        c.execute("INSERT INTO schema_version VALUES (?, '2025-12-01T00:00:00Z', 'made up')",
                  (n,))
    fill(c)
    c.close()


class TestUnchangedRows(ScopeBase):
    def test_migrated_rows(self):
        self.compare_import(False)

    def test_migrated_rows_with_handoff(self):
        self.compare_import(True)

    def compare_import(self, handoff):
        extra = {}
        if handoff:
            extra["HANDOFF.md"] = (
                "# Project\n\n" + state_db.BUILD_MARKER + "\n\n## Build order\n\n"
                "| # | item | level | repo | where | state |\n|---|---|---|---|---|---|\n"
                "| 7 | work | S1 | alpha | history/rows/shared/row.md | open |\n")
        alpha = self.product("alpha", {
            "shared": row("shared", "work", repo="beta", branch="shared")
            + "| depends on | gamma |\n| statements | beta/4.1 |\n",
            "old": row("old", "past", repo="beta")}, more=extra)
        beta = self.product("beta", {})
        tree = self.tree(beta, "shared")
        tip = self.commit(tree)
        (tree / "dirty").write_text("new")
        for top in (beta, alpha):
            self.ok(self.work("import-rows", str(top)))
        self.ok(self.work("close", "old", "--repo", "alpha"))

        def rows(c):
            return c.execute(
                "SELECT key, target_repo, depends_on, statements, level, status, closed_at, id "
                "FROM work_items ORDER BY key").fetchall()

        def live():
            item, = self.ok(self.work("list", "--repo", "alpha"))["rows"]
            return item["tip"], item["dirty"]

        fresh = self.raw()
        expected = rows(fresh)
        self.assertEqual(live(), (tip, 1))
        self.assertEqual(expected[0][1:6], ("beta", None, None, "S2", "closed"))
        self.assertEqual(expected[1][1:5], ("beta", "gamma", "beta/4.1", "S1" if handoff else "S2"))

        def fill(c):
            # Copy only the old schema's fields, including the actual file digests and closure.
            bind(c, "alpha", alpha)
            bind(c, "beta", beta)
            names = ", ".join(r[1] for r in c.execute("PRAGMA table_info(work_items)"))
            c.execute("ATTACH DATABASE ? AS fresh", (str(self.db),))
            c.execute("INSERT INTO work_items (%s) SELECT %s FROM fresh.work_items" % (names, names))
            c.execute("UPDATE work_items SET level = 'S2'")

        upgraded = self.tmp / "upgrade.db"
        version_2(upgraded, fill)
        self.db = upgraded
        self.env["AGENTIK_STATE_DB"] = str(upgraded)
        c = self.open()
        self.assertEqual(state_db.schema_version(c), 3)
        self.assertEqual(rows(c)[1][1:4], (None, None, None))
        for n in (1, 2):
            self.ok(self.work("import-rows", str(alpha), now=NOW + n))
            self.assertEqual(rows(c), expected)
            self.assertEqual(live(), (tip, 1))
            dates = dict(c.execute("SELECT key, imported_at FROM work_items"))
            if n == 1:
                first = dates
            else:
                self.assertEqual(dates, first)


class TestP5Migration(ScopeBase):
    def fill(self, c):
        at = "2025-12-01T00:00:00Z"
        bind(c, "alpha", self.alpha)
        bind(c, "beta", self.beta)
        c.execute("INSERT INTO records_names (name, repo_id, bound_at) SELECT 'a-second', id, ? "
                  "FROM repositories WHERE identity = ?", (at, str(self.alpha / ".git")))
        c.execute("INSERT INTO records_names (name, held, held_detail, bound_at) "
                  "VALUES ('lost', 'gone', '/made-up', ?)", (at,))
        for name in ("alpha", "beta", "a-second", "lost", "unnamed"):
            c.execute("INSERT INTO work_items (records_repo, key, status, imported_at) "
                      "VALUES (?, 'k', 'open', ?)", (name, at))
            c.execute("INSERT INTO findings (records_repo, ext_id, finding, parked_at) "
                      "VALUES (?, 'n1', 'f', ?)", (name, at))
        for job, path in (("a", self.alpha), ("b", self.beta / ".claude/worktrees/gone"),
                          ("c", self.tmp / "nowhere"), ("d", self.tmp / "nowhere"), ("e", None)):
            c.execute("INSERT INTO gate_jobs (job_id, repo_path, state) VALUES (?, ?, 'exit')",
                      (job, None if path is None else str(path)))

    def setUp(self):
        super().setUp()
        self.alpha, self.beta = self.product("alpha", {}), self.product("beta", {})

    def test_every_row_has_its_product_or_an_issue(self):
        version_2(self.db, self.fill)
        c = self.open()
        self.assertEqual(state_db.schema_version(c), 3)
        for table in ("work_items", "findings"):
            self.assertEqual(dict(c.execute("SELECT records_repo, product_id FROM " + table)),
                             {"alpha": "alpha", "beta": "beta", "a-second": "alpha",
                              "lost": None, "unnamed": None})
        self.assertEqual(dict(c.execute(
            "SELECT job_id, r.product_id FROM gate_jobs LEFT JOIN repositories r "
            "ON r.id = target_repo_id")),
            {"a": "alpha", "b": "beta", "c": None, "d": None, "e": None})
        issues = c.execute("SELECT kind, path FROM import_issues ORDER BY id").fetchall()
        self.assertEqual(sorted(issues), sorted(
            [("product: a row of no product", "%s/%s" % (n, k))
             for n in ("lost", "unnamed") for k in ("k", "n1")]
            + [("gate: a job of no known repository", j) for j in ("c", "d", "e")]))
        missing = c.execute(
            "SELECT (SELECT count(*) FROM work_items WHERE product_id IS NULL) "
            "+ (SELECT count(*) FROM findings WHERE product_id IS NULL) "
            "+ (SELECT count(*) FROM gate_jobs WHERE target_repo_id IS NULL)").fetchone()[0]
        self.assertEqual(missing, len(issues))

    def test_there_is_no_version_4_and_a_whole_store_has_no_issue(self):
        self.assertEqual((state_db.SCHEMA_VERSION, max(state_db._MIGRATIONS)), (3, 3))
        version_2(self.db, lambda c: bind(c, "alpha", self.alpha))
        c = self.open()
        self.assertEqual(c.execute("SELECT count(*) FROM import_runs").fetchone()[0], 0)
        self.assertEqual(c.execute("SELECT product_id FROM repositories").fetchall(),
                         [("alpha",)])

    def test_a_migrated_store_has_a_new_stores_schema(self):
        version_2(self.db, self.fill)
        self.open()
        new = self.tmp / "new.db"
        state_db.open(str(new)).close()

        def shape(path):
            c = sqlite3.connect(str(path))
            self.addCleanup(c.close)
            return sorted(c.execute("SELECT type, name, sql FROM sqlite_master").fetchall(),
                          key=str)
        self.assertEqual(shape(self.db), shape(new))
        for path in (self.db, new):
            self.assertEqual({r[1] for r in shape(path) if r[0] == "index"
                              and r[1].startswith("gate_jobs")},
                             {"gate_jobs_target", "gate_jobs_repo", "gate_jobs_label"})

    def test_what_a_check_covered_has_its_columns_in_both(self):
        version_2(self.db, self.fill)
        c = self.open()
        new = state_db.open(str(self.tmp / "new.db"))
        self.addCleanup(new.close)
        four = ["base_tree", "head_tree", "selection_reason", "completed_components"]
        for conn in (c, new):
            info = [r for r in conn.execute("PRAGMA table_info(gate_jobs)") if r[1] in four]
            self.assertEqual([(r[1], r[2], r[3], r[4]) for r in info],
                             [(name, "TEXT", 0, None) for name in four])
        made = "SELECT sql FROM sqlite_master WHERE name = 'gate_jobs'"
        self.assertEqual(c.execute(made).fetchall(), new.execute(made).fetchall())
        self.assertEqual(set(c.execute("SELECT %s FROM gate_jobs" % ", ".join(four))),
                         {(None,) * 4})

    def test_git_is_never_asked_under_the_lock(self):
        version_2(self.db, self.fill)
        real, seen = state_db.repo_identity, []

        def asked(*args, **kw):
            c = sqlite3.connect(str(self.db), timeout=0, isolation_level=None)
            try:
                c.execute("BEGIN IMMEDIATE")
                c.execute("ROLLBACK")
                seen.append(args[0])
            finally:
                c.close()
            return real(*args, **kw)

        with mock.patch.object(state_db, "repo_identity", asked):
            self.open()
        self.assertEqual(sorted(seen), sorted([str(self.alpha), str(self.beta)]))

    def test_a_failure_leaves_version_2_whole(self):
        version_2(self.db, self.fill)
        before = self.whole()
        with mock.patch.object(state_db, "_issue", side_effect=sqlite3.OperationalError("x")):
            with self.assertRaises(sqlite3.OperationalError):
                state_db.open(str(self.db))
        self.assertEqual(self.whole(), before)


if __name__ == "__main__":
    unittest.main()
