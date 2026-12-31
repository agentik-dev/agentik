"""The derived stage and honest reads (row s2-work-cutover, packet 3).

Each test class names the acceptance line it proves (S1 to S7). One fixture of records and
repository, `Tree`, holds a row for every stage word. Every store, `HOME`, state folder, record
and repository is made up, in a temporary folder. Python 3.9 floor.
"""
import copy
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

HERE = Path(__file__).resolve().parent
if str(HERE.parent / "lib") not in sys.path:
    sys.path.insert(0, str(HERE.parent / "lib"))

from agentik_core import state_db, work_cli  # noqa: E402

NOW = 1765620000.0  # 2025-12-13T10:00:00Z
TRAIN_TOOL = "agentik-session"
GIT_DIR = os.path.dirname(shutil.which("git") or "/usr/bin/git")
BASE_PATH = os.pathsep.join(dict.fromkeys([GIT_DIR, "/usr/bin", "/bin"]))
WORDS = {"waits", "briefed", "building", "built", "to rule", "to fix", "reviewed", "ready",
         "landed", "pushed"}
STAGES = {
    "r-after": "briefed", "r-batch": "pushed", "r-briefed": "briefed", "r-building": "building",
    "r-built": "built", "r-dirt": "reviewed", "r-empty": "building", "r-fix": "to fix",
    "r-flake": "built", "r-gone": "built", "r-landed": "landed", "r-level": "briefed",
    "r-owes": "pushed", "r-pushed": "pushed", "r-ready": "ready", "r-ready2": "ready",
    "r-red": "reviewed", "r-reviewed": "reviewed", "r-rule": "to rule", "r-side": "building",
    "r-waits": "waits", "r-wish": "briefed"}
JOBS = {"run": "20251213-090000-11", "flake": "20251213-090000-12",
        "again": "20251213-090000-13", "ready": "20251213-090000-14",
        "ready2": "20251213-090000-15", "dirt": "20251213-090000-16",
        "red": "20251213-090000-17"}


def git(repo, *args, when="2025-12-10T10:00:00Z"):
    env = {"PATH": BASE_PATH, "HOME": str(Path(repo).parent), "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_AUTHOR_NAME": "Test Author", "GIT_AUTHOR_EMAIL": "test",
           "GIT_COMMITTER_NAME": "Test Author", "GIT_COMMITTER_EMAIL": "test",
           "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
    return subprocess.run(["git", "-C", str(repo)] + list(args), env=env, check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True).stdout.strip()


def init(repo):
    """A repository whose commits start no `git maintenance run --auto --detach`: a detached
    one can still write in .git while a test removes its folder."""
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "maintenance.auto", "false")


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def cells(**items):
    return "| item | value |\n|---|---|\n" + "".join(
        "| %s | %s |\n" % (k, v) for k, v in items.items())


class Tree:
    """`<tmp>/orchard-hq`, the records, and `<tmp>/pear`, the repository their rows target."""

    def __init__(self, tmp):
        self.tmp = Path(tmp).resolve()
        self.hq, self.pear = self.tmp / "orchard-hq", self.tmp / "pear"
        self.home = self.tmp / "home"
        self.scratch = self.bin = self.tmp / "bin"
        self.db = self.tmp / "store" / "state.db"
        self.db.parent.mkdir()
        self.bin.mkdir()
        self.state = self.home / ".local" / "state"
        self.gate = self.state / TRAIN_TOOL / "gate"
        self.gate.mkdir(parents=True)
        self.env = {"HOME": str(self.home), "PATH": BASE_PATH, "TERM": "dumb", "NO_COLOR": "1",
                    "XDG_STATE_HOME": str(self.state),
                    "XDG_CACHE_HOME": str(self.home / ".cache")}
        self.rows = {}
        self.pear.mkdir()
        self.hq.mkdir()
        self.code()
        self.records()

    # -- the repository

    def commit(self, name, text="x\n", when="2025-12-10T10:00:00Z", message=None):
        put(self.pear / name, text)
        git(self.pear, "add", name)
        git(self.pear, "commit", "-q", "-m", message or "add " + name, when=when)
        return git(self.pear, "rev-parse", "HEAD")

    def branch(self, name, commits=1):
        git(self.pear, "checkout", "-q", "-b", name, "main")
        heads = [self.commit("%s-%d.txt" % (name, n)) for n in range(commits)]
        git(self.pear, "checkout", "-q", "main")
        return heads

    def join(self, name, into="main"):
        git(self.pear, "checkout", "-q", into)
        git(self.pear, "merge", "-q", "--no-ff", "-m", "merge " + name, name)
        got = git(self.pear, "rev-parse", "HEAD")
        git(self.pear, "checkout", "-q", "main")
        return got

    def code(self):
        init(self.pear)
        self.commit("Makefile", "stamp:\n\ttrue\n")
        self.head = {n: self.branch(n) for n in (
            "r-pushed", "r-owes", "r-landed", "r-batch", "r-gone", "r-done")}
        self.done = self.join("r-done")
        self.join("r-pushed")
        self.join("r-owes")
        git(self.pear, "checkout", "-q", "-b", "batch-1", "main")
        self.join("r-batch", into="batch-1")
        git(self.pear, "branch", "-q", "side", "main")     # no commit, and main goes on
        self.join("batch-1")
        git(self.pear, "update-ref", "refs/remotes/origin/main", "main")
        self.join("r-landed")
        git(self.pear, "branch", "-q", "-D", "r-gone")
        for name, commits in (("r-built", 1), ("r-rule", 1), ("r-fix", 2), ("r-reviewed", 1),
                              ("r-ready", 1), ("r-ready2", 1), ("r-dirt", 1), ("r-flake", 1),
                              ("r-red", 1)):
            self.head[name] = self.branch(name, commits)
        self.base = git(self.pear, "rev-parse", "main")
        git(self.pear, "checkout", "-q", "-b", "r-building", "main")
        put(self.pear / "history" / "sittings" / "2025-12-11-1.md",
            "# Page\n\n## Done-ness\n- [x] one\n- [ ] two\n\n## Next act\nwrite the second\n")
        git(self.pear, "add", "history")
        git(self.pear, "commit", "-q", "-m", "page")
        git(self.pear, "checkout", "-q", "main")
        git(self.pear, "branch", "-q", "r-empty", "main")   # a branch with no commit
        self.tree = self.pear / ".claude" / "worktrees" / "r-building"
        git(self.pear, "worktree", "add", "-q", str(self.tree), "r-building")
        put(self.tree / "loose one.txt", "x\n")
        put(self.tree / "loose2.txt", "x\n")

    # -- the records

    def row(self, name, builds=(), reviews=(), merge=False, owed=(), done="", **more):
        folder = self.hq / "history" / "rows" / name
        items = dict({"repo": "`pear`", "level": "S2", "from": "a plan", "base": "`main`"}, **more)
        put(folder / "row.md", "# Row %s: a made-up row about %s\n\n%s\n## Owed\n%s" % (
            name, name, cells(**dict(items, done=done)), "".join("- %s\n" % b for b in owed)))
        for n, build in enumerate(builds, 1):
            put(folder / ("build-%d.md" % n), "# Build %d of %s\n\n%s\n## Findings\n### F1 a title\n"
                % (n, name, cells(**build)))
        for n, review in enumerate(reviews, 1):
            put(folder / ("review-%d.md" % n), "# Review %d of %s\n\n%s\n## Findings\n\n"
                "**F1 (block).** a sentence\n```\n### no title\n```\n### F2 other\n"
                % (n, name, cells(**review)))
        if merge:
            put(folder / "merge.txt", "merge %s\n" % name)

    def build(self, name, gate="none: not asked", stage="first build"):
        return {"stage": stage, "head": "`%s`" % self.head[name][-1], "gate": gate}

    def review(self, name, ruling, end=-1):
        return {"slice": "%s..%s" % (self.base, self.head[name][end]), "blocks": "1",
                "ruling": ruling}

    def result(self, job, **more):
        put(self.gate / JOBS[job] / "result.json", json.dumps(dict({
            "id": JOBS[job], "repo": str(self.pear), "command": ["make", "check"], "exit": 0,
            "started": NOW, "ended": NOW + 5, "seconds": 5.0}, **more)))

    def records(self):
        init(self.hq)
        # The rows' targets are those the product's own registry names, never a folder's name.
        put(self.hq / ".claude" / "agentik" / "config.yaml",
            "schema: agentik.repo/1\nrole: product\ntargets:\n" + "".join(
                "  %s:\n    checkout_path: %s\n" % (n, json.dumps(str(self.tmp / n)))
                for n in ("pear", "plum")))
        ok = lambda job: "`%s` exit 0" % JOBS[job]     # noqa: E731
        self.row("r-briefed", statements="pear/1.2, `pear/3.4`, not-one")
        self.row("r-waits", depends_on="r-briefed, r-pushed and nothing-known (a word)")
        self.row("r-after", depends_on="r-batch")
        self.row("r-building", branch="r-building")
        self.row("r-empty")
        self.row("r-side", branch="side")
        self.row("r-built", [self.build("r-built", "`%s` running" % JOBS["run"])])
        self.row("r-flake", [self.build("r-flake", "`%s` running" % JOBS["flake"])])
        self.row("r-rule", [self.build("r-rule")], [self.review("r-rule", "")])
        self.row("r-fix", [self.build("r-fix")], [self.review("r-fix", "fix", end=0)])
        put(self.hq / "history" / "rows" / "r-fix" / "build-1.md", "# Build 1 of r-fix\n\n" + cells(
            stage="first build", head=self.head["r-fix"][0], gate="none"))
        self.row("r-reviewed", [self.build("r-reviewed", ok("ready"))],
                 [self.review("r-reviewed", "closed")])
        self.row("r-ready", [self.build("r-ready", ok("ready"))],
                 [self.review("r-ready", "closed")], merge=True)
        self.row("r-ready2", [self.build("r-ready2", "`%s` running" % JOBS["ready2"])],
                 [self.review("r-ready2", "closed")], merge=True)
        self.row("r-dirt", [self.build("r-dirt", ok("dirt"))],
                 [self.review("r-dirt", "closed")], merge=True)
        self.row("r-red", [self.build("r-red", "`%s` running" % JOBS["red"])],
                 [self.review("r-red", "closed")], merge=True)
        for name in ("r-landed", "r-pushed", "r-batch"):
            self.row(name, [self.build(name)], [self.review(name, "closed")],
                     statements="pear/9.1")
        self.row("r-owes", [self.build("r-owes")], owed=("[ ] a word of thanks", "[x] b", "[ ] c"))
        self.row("r-gone", [self.build("r-gone")])
        self.row("r-level", level="S3", **{"from": "HANDOFF 1"})
        self.row("r-wish", level="S2", **{"from": "hq n1, n2"})
        self.row("r-absent", repo="quince")
        self.row("r-done", done="2025-12-10 " + self.done[:7], statements="pear/5.6")
        self.row("r-false", done="2025-12-10 abcdef1", statements="pear/7.8")
        self.row("r-dropped", done="dropped, no need", statements="pear/8.8")
        self.row("r-withdrawn", done="withdrawn: a reason", statements="pear/6.6")
        put(self.hq / "HANDOFF.md", "# Orchard: open work\n\n" + state_db.BUILD_MARKER
            + "\n\n## Build order\n\n| # | item | level | repo | where | state |\n"
            "|---|---|---|---|---|---|\n"
            "| 1 | the level row | S1 | pear | `history/rows/r-level/row.md` | open |\n"
            "| 2 | no folder, `src/b.py` | S2 | pear | the plan | waiting: the owner: a word |\n"
            "| 3 | later | S3 | pear | - | waiting: row 2; soon |\n")
        put(self.hq / "NICE_TO_HAVE.md", "# Wish list\n\n## Polish\n\n"
            "| id | level | area | finding | evidence | from |\n|---|---|---|---|---|---|\n"
            "| n1 | S4 | cli | trim the log. More | none | review |\n"
            "| n2 | S3 | cli | tidy | `src/b.py:4` | review |\n"
            "| n3 | S1 | cli | a crash | none | review |\n"
            "| n4 | S3 | cli | tidy more | none | review |\n")
        asks = self.hq / "history" / "sessions"
        put(asks / "DESK-2025-12-10-a.md", "# Ask\n\n" + cells(
            kind="ruling", level="S2", row="r-rule", answer=""))
        put(asks / "DESK-2025-12-10-b.md", "# Ask\n\n" + cells(
            kind="ruling", level="S1", row="none", answer="yes"))
        put(asks / "DESK-2025-12-10-c.md", "no table\n")
        self.result("run")
        self.result("flake", exit=1, flake="load", rerun=JOBS["again"])
        self.result("again")
        self.result("ready", head=self.head["r-ready"][-1], dirty={"start": 0})
        self.result("ready2", head=self.head["r-ready2"][-1], dirty={"start": 0})
        self.result("dirt", dirty={"start": 2})
        self.result("red", exit=2)
        git(self.hq, "add", ".")
        git(self.hq, "commit", "-q", "-m", "records")

    def tool(self, name, body):
        path = self.bin / name
        path.write_text("#!/bin/sh\n%s\n" % body, encoding="utf-8")
        path.chmod(0o755)
        self.env["PATH"] = str(self.bin) + os.pathsep + BASE_PATH

    # -- the reader

    def new(self, *argv, fn=None, now=NOW):
        out, err = io.StringIO(), io.StringIO()
        code = (fn or work_cli.run_work)(list(argv) + ["--db", str(self.db)], out=out, err=err,
                                         env=self.env, now=now, cwd=str(self.tmp))
        return code, out.getvalue(), err.getvalue()

    def load(self):
        code, out, err = self.new("import-rows", str(self.hq), "--json")
        assert code == 0, out + err
        # A row torn after the import, since the import refuses the records that hold one.
        torn = self.hq / "history" / "rows" / "r-torn" / "row.md"
        torn.parent.mkdir()
        torn.write_bytes(b"# Row r-torn: a \xff row\n")
        git(self.hq, "add", ".")
        git(self.hq, "commit", "-q", "-m", "a torn row")


ONE = {}


def setUpModule():
    ONE["tmp"] = tempfile.TemporaryDirectory()
    ONE["tree"] = Tree(ONE["tmp"].name)
    ONE["tree"].load()


def tearDownModule():
    ONE["tmp"].cleanup()


class Shared(unittest.TestCase):
    """The module's one fixture, for tests that write nothing to its records or repository;
    each has a copy of the store, a folder and a PATH of its own."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tree = copy.copy(ONE["tree"])
        self.tree.env = dict(self.tree.env)
        self.tree.scratch = self.tree.bin = Path(tmp.name).resolve()
        self.tree.db = self.tree.scratch / "state.db"
        for end in ("", "-wal"):
            if os.path.exists(str(ONE["tree"].db) + end):
                shutil.copy(str(ONE["tree"].db) + end, str(self.tree.db) + end)

    def json(self, got):
        self.assertEqual(got[0], 0, got[1] + got[2])
        return json.loads(got[1])

class Own(Shared):
    """A fixture for each test, for those that write to it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tree = Tree(tmp.name)
        self.tree.load()


class TestS1TheStage(Shared):
    def rows(self):
        doc = self.json(self.tree.new("status", "--json"))
        return doc, {r["row"]: r for r in doc["rows"]}

    def test_each_stage_word(self):
        doc, rows = self.rows()
        self.assertEqual({n: r["stage"] for n, r in rows.items()}, STAGES)
        self.assertEqual(set(STAGES.values()), WORDS)
        self.assertEqual(doc["skipped"], [
            {"repo": "quince", "why": "absent", "rows": ["r-absent"]},
            {"repo": None, "why": "unreadable", "rows": ["r-torn"]},
            {"repo": None, "why": "unreadable ask", "rows": ["DESK-2025-12-10-c.md"]}])

    def test_the_fields_beside_it(self):
        doc, rows = self.rows()
        head = self.tree.head
        hq = str(self.tree.hq / "history")
        self.assertEqual((doc["root"], doc["home"]), (hq + "/rows", str(self.tree.hq)))
        self.assertEqual({n: rows["r-waits"][n] for n in ("repo", "record", "waits", "next")}, {
            "repo": "pear", "record": "row.md", "waits": ["r-briefed"],
            "next": {"text": "r-briefed", "command": None}})
        self.assertEqual((rows["r-built"]["head"], rows["r-built"]["tip"], rows["r-built"]["past"]),
                         (head["r-built"][0], head["r-built"][0], 0))
        self.assertEqual(rows["r-built"]["gate"], {"id": JOBS["run"], "exit": 0})
        self.assertEqual(rows["r-flake"]["gate"], {"id": JOBS["again"], "exit": 0})
        self.assertEqual((rows["r-fix"]["past"], rows["r-fix"]["ruling"], [
            c["subject"] for c in rows["r-fix"]["cut"]["commits"]]), (
                1, "fix", ["add r-fix-1.txt"]))
        cut = rows["r-building"]["cut"]
        self.assertEqual((cut["charter"], cut["unchecked"], cut["next_act"], cut["paths"]),
                         ("history/sittings/2025-12-11-1.md", ["- [ ] two"], "write the second",
                          ["loose one.txt", "loose2.txt"]))
        self.assertEqual((rows["r-building"]["dirty"], rows["r-building"]["worktree"]),
                         (2, str(self.tree.tree)))
        self.assertEqual(rows["r-owes"]["next"]["text"], "owed: a word of thanks (+1)")
        self.assertEqual(rows["r-pushed"]["next"]["text"], "agentik work close r-pushed")
        self.assertEqual(rows["r-dirt"]["next"]["text"],
                         "check %s started dirty 2" % JOBS["dirt"])
        self.assertEqual(rows["r-red"]["next"]["text"], "check %s exit 2, not green" % JOBS["red"])
        self.assertEqual(rows["r-rule"]["asks"], [hq + "/sessions/DESK-2025-12-10-a.md"])
        self.assertEqual([a["row"] for a in doc["asks"]], ["r-rule"])
        self.assertEqual({n: r["stale"] for n, r in rows.items() if r["stale"]}, {
            "r-briefed": ["statements cell: `not-one` is not <repo>/<N.K>"],
            "r-gone": ["branch r-gone is gone and no merge names it"],
            "r-level": ["level S3 differs from HANDOFF 1's S1"],
            "r-wish": ["level S2 differs from hq n1, n2's S3"]})

    def test_the_batch_landing_and_the_empty_branch(self):
        rows = self.rows()[1]
        self.assertEqual((rows["r-batch"]["stage"], rows["r-batch"]["next"]["text"]),
                         ("pushed", "agentik work close r-batch"))
        self.assertEqual((rows["r-after"]["stage"], rows["r-after"]["waits"]), ("briefed", []))
        # A branch with no commit has its tip on main and is no landing.
        self.assertEqual((rows["r-empty"]["stage"], rows["r-side"]["stage"]), ("building",) * 2)

    def test_an_item_with_no_folder_is_named(self):
        self.assertEqual(len(self.rows()[0]["no_folder"]), 2)
        self.assertEqual(self.tree.new("status")[1].count("no record folder"), 1)


class TestS1TheGateJob(Own):
    def test_the_store_answers_where_the_result_file_is_gone(self):
        before = {r["row"]: r for r in self.json(self.tree.new("status", "--json"))["rows"]}
        conn = state_db.open(str(self.tree.db), create=True)
        try:
            state_db.import_results(conn, str(self.tree.gate), now=NOW)
        finally:
            conn.close()
        self.assertEqual(before, {r["row"]: r for r in self.json(
            self.tree.new("status", "--json"))["rows"]})
        os.unlink(str(self.tree.gate / JOBS["ready2"] / "result.json"))
        os.unlink(str(self.tree.gate / JOBS["red"] / "result.json"))
        after = {r["row"]: r for r in self.json(self.tree.new("status", "--json"))["rows"]}
        self.assertEqual(after["r-ready2"]["stage"], "ready")
        self.assertEqual(after["r-red"]["next"], before["r-red"]["next"])


class TestS2TheFlags(Shared):
    HELP = "usage: x gate train [-h] [--push] CHECKOUT\n\noptions:\n  --push   send it\n"

    def test_handbacks(self):
        code, out, err = self.tree.new("status", "--handbacks")
        self.assertEqual((code, err), (0, ""))
        folder = str(self.tree.hq / "history" / "rows")
        self.assertIn("r-rule  to rule  %s/r-rule/review-1.md\n  slice: %s..%s\n  blocks: 1\n"
                      "  ruling:\n  F1 (block). a sentence\n  F2 other\n"
                      % (folder, self.tree.base, self.tree.head["r-rule"][0]), out)
        self.assertEqual([line.split()[0] for line in out.splitlines() if folder in line],
                         ["r-built", "r-flake", "r-gone", "r-rule"])
        self.assertIn("skipped (absent): quince: r-absent\n", out)

    def test_lines(self):
        folder, tree = str(self.tree.hq / "history" / "rows"), self.tree
        part = "%s %s " + folder + "/%s/merge.txt"
        parts = [part % (n, tree.head[n][0], n) for n in ("r-ready", "r-ready2")]
        tail = " --push --install\n"
        self.assertEqual(tree.new("status", "--lines"), (0, "".join(
            "agentik session gate land %s %s%s" % (tree.pear, p, tail) for p in parts), ""))
        tree.tool(TRAIN_TOOL, "cat <<'EOF'\n%sEOF" % self.HELP)
        self.assertEqual(tree.new("status", "--lines"), (
            0, "agentik session gate train %s %s%s" % (tree.pear, " ".join(parts), tail), ""))

    def test_check_names_each_contradiction(self):
        code, out, err = self.tree.new("status", "--check")
        self.assertEqual((code, err), (1, ""))
        self.assertEqual([line.split("  ")[0] for line in out.splitlines() if "  stale: " in line],
                         ["r-briefed", "r-false", "r-gone", "r-level", "r-wish"])
        self.assertIn("r-false  stale: done abcdef1 is not on main's first-parent line\n", out)
        self.assertRegex(out.splitlines()[-1], r"^checked 2[0-9] rows under .*: 5 stale$")
        code, out, err = self.tree.new("status", "--check", "--json")
        doc = json.loads(out)
        self.assertEqual((code, len(doc["stale"]), doc["checked"]), (1, 5, 25))

    def test_closed_lists_each_closing_but_a_withdrawn_one(self):
        doc = self.json(self.tree.new("status", "--closed", "--json"))
        self.assertEqual(doc["closed"], [
            {"row": "r-done", "repo": "pear", "statements": ["pear/5.6"],
             "done": {"date": "2025-12-10", "sha": self.tree.done[:7]}},
            {"row": "r-dropped", "repo": "pear", "statements": ["pear/8.8"],
             "done": {"date": None, "sha": None}},
            {"row": "r-false", "repo": "pear", "statements": ["pear/7.8"],
             "done": {"date": "2025-12-10", "sha": "abcdef1"}}])

    def test_flags_that_do_not_go_together(self):
        for argv in (["--handbacks", "--lines"], ["--handbacks", "--json"], ["--closed"],
                     ["--check", "--closed", "--json"], ["--check", "--lines"],
                     ["--status", "closed"]):
            code, out, err = self.tree.new("status", *argv)
            self.assertEqual(code, 2, argv)
        self.assertEqual(json.loads(self.tree.new("status", "--lines", "--json")[1])["error"]["code"],
                         "usage")
        # `--all`, as before this packet, answers: the closed items are beside the open ones.
        self.assertEqual(len(self.json(self.tree.new("status", "--all", "--json"))["closed"]), 3)
        self.assertIn("closed: 3, ", self.tree.new("status", "--all")[1])


class TestS3TwoFields(Shared):
    def test_the_stored_state_and_the_derived_stage(self):
        rows = self.json(self.tree.new("status", "--json"))["rows"]
        self.assertEqual({r["lifecycle_status"] for r in rows}, {"open"})
        self.assertEqual({r["stage"] for r in rows}, WORDS)
        for row in rows:
            self.assertEqual(row["state"], row["stage"])
        listed = self.json(self.tree.new("list", "--all", "--json"))["rows"]
        self.assertEqual({r["lifecycle_status"] for r in listed},
                         {"open", "closed", "dropped", "withdrawn"})
        shown = self.json(self.tree.new("show", "r-built", "--json"))["row"]
        for row in listed + [shown]:
            self.assertEqual((row["state"], row["stage"], row["waits"]), (None, None, None))

    def test_statements_and_dependencies_are_filled(self):
        for verb in ("list", "status"):
            rows = {r["row"]: r for r in self.json(self.tree.new(verb, "--json"))["rows"]}
            self.assertEqual(rows["r-briefed"]["statements"], ["pear/1.2", "pear/3.4"], verb)
            self.assertEqual(rows["r-waits"]["depends_on"],
                             ["r-briefed", "r-pushed", "nothing-known"], verb)


class TestS4Unavailable(unittest.TestCase):
    READS = ((work_cli.run_work, ["list"]), (work_cli.run_work, ["status"]),
             (work_cli.run_work, ["status", "--check"]),
             (work_cli.run_work, ["show", "one"]), (work_cli.run_work, ["order"]),
             (work_cli.run_findings, ["list"]))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.env = {"HOME": str(self.tmp), "PATH": BASE_PATH, "TERM": "dumb"}

    def call(self, fn, argv, db):
        out, err = io.StringIO(), io.StringIO()
        code = fn(argv + ["--db", str(db)], out=out, err=err, env=self.env, now=NOW,
                  cwd=str(self.tmp))
        return code, out.getvalue(), err.getvalue()

    def test_a_missing_or_unreadable_store_is_unavailable(self):
        torn, empty = self.tmp / "torn.db", self.tmp / "empty.db"
        torn.write_bytes(b"no store at all\n" * 80)
        empty.write_bytes(b"")
        for db in (self.tmp / "none.db", self.tmp / "no" / "folder.db", torn, empty):
            for fn, argv in self.READS:
                with self.subTest(db=db.name, argv=argv):
                    code, out, err = self.call(fn, argv + ["--json"], db)
                    doc = json.loads(out)
                    self.assertNotEqual(code, 0)
                    self.assertEqual((doc["ok"], doc["error"]["code"], doc["error"]["state"]),
                                     (False, "store_unavailable", "unavailable"))
                    self.assertNotIn("rows", doc)
                    code, out, err = self.call(fn, argv, db)
                    self.assertNotEqual(code, 0)
                    self.assertEqual(out, "")
                    self.assertIn("unavailable", err)
        self.assertEqual(sorted(os.listdir(str(self.tmp))), ["empty.db", "torn.db"])

    def test_a_healthy_empty_store_is_an_empty_list(self):
        db = self.tmp / "state.db"
        state_db.open(str(db), create=True).close()
        for fn, argv in self.READS:
            if argv[0] == "show":
                continue
            with self.subTest(argv=argv):
                code, out, err = self.call(fn, argv + ["--json"], db)
                self.assertEqual(code, 0, out + err)
                doc = json.loads(out)
                self.assertEqual(doc.get("rows", doc.get("steps", doc.get("repos"))), [])


class TestS5OneQuery(Shared):
    def fill(self, count=150):
        """`count` open items over two target repositories, and 3,000 finished jobs."""
        plum = self.tree.tmp / "plum"
        plum.mkdir()
        self.addCleanup(shutil.rmtree, str(plum))
        init(plum)
        git(plum, "commit", "-q", "--allow-empty", "-m", "one")
        git(plum, "branch", "-q", "k-1")        # it has a tip, and each job checked another commit
        conn = state_db.open(str(self.tree.db), create=True)
        try:
            conn.execute("BEGIN")
            conn.execute("UPDATE work_items SET status = 'closed' WHERE key <> 'r-building'")
            conn.executemany(
                "INSERT INTO work_items (records_repo, key, title, level, branch, status, "
                "target_repo, imported_at) VALUES ('orchard-hq', ?, 't', 'S2', ?, 'open', ?, 'x')",
                [("k-%d" % n, "k-%d" % n, "plum" if n % 2 else "pear")
                 for n in range(count - 1)])
            conn.executemany(
                "INSERT INTO gate_jobs (job_id, repo_path, head_sha, label, state, exit_code, "
                "started_at) VALUES (?, ?, 'an older one', ?, 'exit', 0, ?)",
                [("j-%05d" % n, str(plum if n % 2 else self.tree.pear), "k-%d" % (n % 400),
                  "2025-12-01T00:00:%02dZ" % (n % 60)) for n in range(3000)])
            conn.execute("INSERT INTO gate_jobs (job_id, repo_path, head_sha, state, exit_code, "
                         "started_at) VALUES ('in-tree', ?, ?, 'exit', 3, '2025-12-02T00:00:00Z')",
                         (str(self.tree.tree), git(self.tree.tree, "rev-parse", "HEAD")))
            state_db._set_targets(conn, {str(p): state_db.gate_target(str(p)) for p in (
                self.tree.pear, plum, self.tree.tree)}, NOW)
            conn.execute("COMMIT")
        finally:
            conn.close()

    def spied(self, *argv):
        """(the answer, each statement on `gate_jobs`, each git argv)."""
        said, asked = [], []
        real_open, real_run = work_cli.state_db.open, subprocess.run

        def opened(*a, **k):
            conn = real_open(*a, **k)
            conn.set_trace_callback(lambda sql: said.append(sql) if "gate_jobs" in sql else None)
            return conn

        def run(argv_, *a, **k):
            if argv_[0] == "git":
                asked.append(list(argv_))
            return real_run(argv_, *a, **k)

        with mock.patch.object(work_cli.state_db, "open", opened), \
                mock.patch.object(subprocess, "run", run):
            doc = self.json(self.tree.new(*argv))
        return doc, said, asked

    def test_one_indexed_query_a_target_repository(self):
        self.fill()
        doc, said, asked = self.spied("list", "--json")
        rows = {r["row"]: r for r in doc["rows"]}
        self.assertEqual(len(rows), 150)
        self.assertEqual(len(said), 2, said)                # pear and plum
        self.assertEqual((rows["r-building"]["gate"]["id"], rows["r-building"]["gate"]["exit"]),
                         ("in-tree", 3))
        # The newest of a label's jobs: the latest start, then the last one written.
        self.assertEqual(rows["k-1"]["gate"]["id"], "j-02801")
        self.assertEqual((rows["r-building"]["dirty"], rows["r-building"]["past"]), (2, 1))
        conn = sqlite3.connect(str(self.tree.db))
        try:
            plan = " ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + said[0]))
        finally:
            conn.close()
        self.assertIn("gate_jobs_label", plan)
        self.assertIn("gate_jobs_repo", plan)
        self.assertNotIn("SCAN gate_jobs", plan)

    def test_one_query_for_all_items_whose_target_does_not_resolve(self):
        self.fill()
        conn = state_db.open(str(self.tree.db), create=True)
        try:
            conn.execute("UPDATE work_items SET target_repo = 'nowhere-' || key "
                         "WHERE key IN ('k-1', 'k-2', 'k-3', 'k-4')")
            conn.execute("INSERT INTO gate_jobs (job_id, label, state, exit_code, started_at) "
                         "VALUES ('of-none', 'k-3', 'exit', 1, '2025-12-03T00:00:00Z')")
            conn.execute("UPDATE gate_jobs SET label = 'k-900' WHERE label = 'k-4'")
        finally:
            conn.close()
        doc, said, _ = self.spied("list", "--json")
        self.assertEqual(len(said), 3, said)                # pear, plum, and the four at once
        gates = {r["row"]: r["gate"] for r in doc["rows"]}
        self.assertIsNone(gates["k-4"])
        for key, first, count in (("k-1", "j-02801", 8), ("k-2", "j-02802", 8),
                                  ("k-3", "of-none", 9)):
            gate = gates[key]
            self.assertEqual((gate["against_tip"], gate["id"], gate["exit"]),
                             ("unknown", None, None))
            self.assertEqual((gate["candidates"][0], len(gate["candidates"])), (first, count))
        conn = sqlite3.connect(str(self.tree.db))
        try:
            for sql in said:
                plan = " ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + sql))
                self.assertIn("gate_jobs_label", plan)
                self.assertNotIn("SCAN gate_jobs", plan)
        finally:
            conn.close()

    def test_git_is_asked_for_open_items_alone(self):
        self.fill()
        _, _, asked = self.spied("list", "--json")
        # The two targets' worktree lists and branch tips, then one worktree's status and count.
        self.assertEqual(len(asked), 6, asked)
        conn = state_db.open(str(self.tree.db), create=True)
        conn.execute("UPDATE work_items SET status = 'closed'")
        conn.close()
        for argv in (["list", "--json"], ["list", "--all", "--json"]):
            _, said, asked = self.spied(*argv)
            self.assertEqual((said, asked), ([], []), argv)
        doc, said, asked = self.spied("status", "--closed", "--json")
        self.assertEqual((said, len(doc["closed"]) > 150), ([], True))
        self.assertFalse([a for a in asked if str(self.tree.pear) in a], asked)

    def test_status_asks_one_query_a_target_repository(self):
        _, said, _ = self.spied("status", "--json")
        self.assertEqual(len(said), 1, said)


class TestS6WhatIsWritten(Own):
    def test_a_closed_row_leaves_the_open_ones(self):
        before = {r["row"]: r for r in self.json(self.tree.new("status", "--json"))["rows"]}
        code, out, err = self.tree.new("close", "r-pushed", "--json")
        self.assertEqual(code, 0, out + err)
        doc = self.json(self.tree.new("status", "--json", "--closed"))
        self.assertEqual({r["row"]: r for r in doc["rows"]},
                         {n: r for n, r in before.items() if n != "r-pushed"})
        self.assertIn({"row": "r-pushed", "repo": "pear", "statements": ["pear/9.1"],
                       "done": {"date": "2025-12-13", "sha": None}}, doc["closed"])

    def test_a_failed_read_is_no_empty_answer(self):
        shutil.rmtree(str(self.tree.hq / "history" / "rows"))
        doc = self.json(self.tree.new("status", "--json"))
        self.assertEqual((doc["rows"], "r-pushed" in doc["no_folder"]), ([], True))
        os.unlink(str(self.tree.db))
        self.assertEqual(self.tree.new("status", "--json")[0], 2)

    def test_a_folder_no_import_has_read_is_named(self):
        self.tree.row("r-new")
        doc = self.json(self.tree.new("status", "--json"))
        self.assertIn({"repo": None, "why": "not in the store", "rows": ["r-new"]}, doc["skipped"])


class TestS7Ranks(Shared):
    def test_each_finding_keeps_its_rank_and_no_tool_is_asked(self):
        with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("a child")):
            code, out, err = self.tree.new("list", "--json", fn=work_cli.run_findings)
        self.assertEqual((code, err), (0, ""), out)
        repo = json.loads(out)["repos"][0]
        self.assertEqual([(i["id"], i["rank"], i["after_step"], i["span"], i["title"])
                          for i in repo["items"]],
                         [("n3", 1, None, None, "a crash"), ("n2", 2, 2, "src/b.py", "tidy"),
                          ("n4", 3, None, None, "tidy more"),
                          ("n1", 4, None, None, "trim the log")])
        self.assertEqual([(s["n"], s["done"], s["state"]["on"], s["state"]["n"])
                          for s in repo["steps"]],
                         [(1, False, None, None), (2, False, "the owner", None),
                          (3, False, "row", 2)])


if __name__ == "__main__":
    unittest.main()
