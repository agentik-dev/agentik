"""The reads of a stored import root on the store's schema 2 (the design record's section 5,
its last item): each read takes `import_runs.source_root` as bytes, so a root that is not
UTF-8 or holds a NUL ends no store verb in a traceback and never reaches `os.path` or `git`
(R12, the stored half); `findings list` reads a run's records name from the column at version
2 and from `counts` on a version 1 store opened read-only (R14).

Stores from before names are written by `tests/fixtures/state_db_schema1.py` in a child
process (`test_statedb_schema2_store`'s helpers); a root that is not text is written with
`UPDATE import_runs SET source_root = CAST(? AS TEXT)`. Every store, `HOME`, repository and
tool lives in a temporary folder; fixtures use made-up names. Python 3.9 floor, standard
library alone.
"""
import io
import json
import os
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import test_statedb_schema2_store as s2  # noqa: E402  (packet a's fixture helpers)

from agentik_core import search_cli  # noqa: E402

state_db, work_cli, NOW = s2.state_db, s2.work_cli, s2.NOW

ROW = ("# Row {key}: a made-up row about lanterns\n\n| item | value |\n|---|---|\n"
       "| repo | demo |\n| level | S2 |\n| done | |\n")

KINDS = ("ff bytes", "a NUL")


class ReadsBase(s2.Base):
    def setUp(self):
        super().setUp()
        self.env = {"HOME": str(self.home), "PATH": s2.BASE_PATH, "TERM": "dumb",
                    "XDG_STATE_HOME": str(self.home / ".local" / "state")}

    def hq(self, path, key="r1", *, repo=True) -> Path:
        """A records folder holding one row `key` and one parked finding `n1`."""
        path = self.records(path, repo=repo)
        (path / "history" / "rows" / key).mkdir(parents=True, exist_ok=True)
        (path / "history" / "rows" / key / "row.md").write_text(ROW.format(key=key))
        return path

    def not_text(self, kind, tail=b"proj") -> bytes:
        base = os.fsencode(str(self.tmp))
        middle = b"\xff\xfe" if kind == "ff bytes" else b"a\x00b"
        return base + b"/x/" + middle + b"/" + tail

    def set_root(self, run_id, value: bytes):
        c = sqlite3.connect(str(self.db))
        try:
            c.execute("UPDATE import_runs SET source_root = CAST(? AS TEXT) WHERE id = ?",
                      (value, run_id))
            c.commit()
        finally:
            c.close()

    def version(self) -> int:
        c = sqlite3.connect(str(self.db))
        try:
            return c.execute("SELECT max(version) FROM schema_version").fetchone()[0]
        finally:
            c.close()

    def migrate(self):
        c = self.open()
        try:
            self.assertEqual(state_db.schema_version(c), 3)
        finally:
            c.close()

    def call(self, fn, argv, cwd, env=None):
        """(exit, all output) of one verb on this store; a traceback fails the test."""
        out, err = io.StringIO(), io.StringIO()
        kw = dict(out=out, err=err, env=self.env if env is None else env, cwd=str(cwd))
        if fn is not search_cli.run_search:
            kw["now"] = NOW + 1000
        try:
            rc = fn(list(argv) + ["--db", str(self.db)], **kw)
        except BaseException as exc:  # noqa: BLE001  (the criterion: never a traceback)
            self.fail("%s %s: traceback %s: %s" % (fn.__name__, argv, type(exc).__name__, exc))
        return rc, out.getvalue() + err.getvalue()

    def answered(self, fn, argv, cwd):
        """Exit 0, never 1 and never an opaque store refusal; its output."""
        rc, text = self.call(fn, argv, cwd)
        self.assertEqual(rc, 0, "%s: %s" % (" ".join(argv), text))
        self.assertNotIn("Traceback", text)
        return text


# ---- R12: every verb on a store whose run holds a root that is not text -----------------------

class TestR12StoredRoot(ReadsBase):
    READS = [
        (work_cli.run_work, ["list"]), (work_cli.run_work, ["list", "--json"]),
        (work_cli.run_work, ["status"]), (work_cli.run_work, ["status", "--json"]),
        (work_cli.run_work, ["show", "r1"]), (work_cli.run_work, ["show", "r1", "--json"]),
        (work_cli.run_findings, ["list"]), (work_cli.run_findings, ["list", "--json"]),
        (search_cli.run_search, ["lanterns"]), (search_cli.run_search, ["lanterns", "--json"]),
    ]
    WRITES = [
        (work_cli.run_work, ["close", "r1", "--json"]),
        (work_cli.run_findings, ["level", "n1", "S4", "--reason", "r", "--json"]),
        (search_cli.run_search, ["lanterns", "--reindex", "--json"]),
        (search_cli.run_search, ["lanterns", "--json"]),      # now indexed: the scope is read
        (search_cli.run_search, ["lanterns"]),
    ]

    def store(self, kind, version) -> Path:
        a = self.hq(self.tmp / "a" / "proj")
        self.schema1([["open"], ["import", str(a), NOW, "proj"]])
        self.set_root(1, self.not_text(kind))
        if version == 2:
            self.migrate()
        self.assertEqual(self.version(), 3 if version == 2 else version)   # migrated: 3
        return a

    def test_r12_each_verb_on_each_root_and_version(self):
        for version in (1, 2):
            for kind in KINDS:
                with self.subTest(version=version, root=kind):
                    self.run_matrix(kind, version)

    def run_matrix(self, kind, version):
        if self.db.exists():
            self.db.unlink()
        a = self.store(kind, version)
        for fn, argv in self.READS:
            if version == 1:
                rc, text = self.call(fn, argv, a)
                self.assertEqual(rc, 2, text)
                self.assertIn("unavailable", text)
                continue
            self.answered(fn, argv, a)
        self.assertEqual(self.version(), 3 if version == 2 else version,
                         "a read-only verb left the version")
        if version == 1:
            self.migrate()
        for fn, argv in self.WRITES:
            self.answered(fn, argv, a)

    def test_r12_a_name_whose_only_writer_root_is_not_text_is_out_of_scope(self):
        for version in (1, 2):
            for kind in KINDS:
                with self.subTest(version=version, root=kind):
                    if self.db.exists():
                        self.db.unlink()
                    w = self.hq(self.tmp / ("w%d" % version) / "beta", "b1")
                    self.schema1([["open"], ["import", str(w), NOW, "beta"]])
                    self.set_root(1, self.not_text(kind, b"beta"))
                    if version == 1:
                        rc, text = self.call(search_cli.run_search, ["lanterns", "--json"], w)
                        self.assertEqual(rc, 2, text)
                    self.migrate()
                    other = self.tmp / "other" / "beta"
                    other.mkdir(parents=True, exist_ok=True)
                    self.git(other, "init", "-q")
                    for argv in (["lanterns", "--reindex", "--json"], ["lanterns", "--json"],
                                 ["finding", "--json"]):
                        doc = json.loads(self.answered(search_cli.run_search, argv, other))
                        self.assertEqual(doc["hits"], [], argv)

    def test_r12_one_writer_root_not_text_puts_the_name_out_of_scope(self):
        """`beta` written by the caller's repository and by a root that is not text whose last
        part is `beta`: out of scope, never in by default."""
        one = self.hq(self.tmp / "one" / "beta", "b1")
        two = self.hq(self.tmp / "two" / "beta", "b2")
        self.schema1([["open"], ["import", str(one), NOW, "beta"],
                      ["import", str(two), NOW + 10, "beta"]])
        self.migrate()
        self.set_root(2, os.fsencode(str(one)))        # the control: both roots the caller's
        doc = json.loads(self.answered(search_cli.run_search,
                                       ["lanterns", "--reindex", "--json"], one))
        self.assertEqual(sorted(h["id"] for h in doc["hits"]), ["b1", "b2"])
        for kind in KINDS:
            with self.subTest(root=kind):
                self.set_root(2, self.not_text(kind, b"beta"))
                doc = json.loads(self.answered(search_cli.run_search, ["lanterns", "--json"],
                                               one))
                self.assertEqual(doc["hits"], [])

    def test_r12_a_root_not_text_is_no_candidate_repository(self):
        """`work show` looks for worktrees in no folder a root that is not text names, not
        even the one its bytes name once replaced."""
        replaced = self.tmp / "x" / "\ufffd\ufffd" / "r1"
        replaced.mkdir(parents=True)
        self.git(replaced, "init", "-q")
        a = self.hq(self.tmp / "a" / "proj")
        self.schema1([["open"], ["import", str(a), NOW, None]])
        self.migrate()
        for kind in KINDS:
            with self.subTest(root=kind):
                self.set_root(1, self.not_text(kind, b"r1"))
                with mock.patch.object(subprocess, "run", wraps=subprocess.run) as run:
                    text = self.answered(work_cli.run_work, ["show", "r1", "--json"], self.tmp)
                asked = [arg for call in run.call_args_list for arg in call[0][0]]
                # by whole parts: the scratch folder's random name may hold "r1"
                self.assertEqual([a for a in asked if {"r1", "x"} & set(Path(str(a)).parts)], [])
                self.assertNotIn("\\ufffd", text)
                self.assertNotIn("\ufffd", text)


# ---- R14: a run's name by the store's version ------------------------------------------------

class TestR14RunName(ReadsBase):
    """A name's root is told by the `handoff` its findings are placed under."""

    def handoffs(self, cwd):
        doc = json.loads(self.answered(work_cli.run_findings, ["list", "--json"], cwd))
        return {r["repo"]: r["handoff"] for r in doc["repos"]}

    def test_r14_version_2_reads_the_column(self):
        a = self.hq(self.tmp / "a" / "proj")
        (a / "HANDOFF.md").write_text("# Open work\n", encoding="utf-8")
        self.git(a, "add", "-A")
        self.git(a, "commit", "-q", "-m", "rows")
        rc, text = self.call(work_cli.run_work, ["import-rows", str(a), "--json"], a)
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.version(), 3)
        c = sqlite3.connect(str(self.db))
        try:
            c.execute("UPDATE import_runs SET counts = ? WHERE records_repo = 'proj'",
                      (json.dumps({"records_repo": "gamma"}),))
            c.commit()
        finally:
            c.close()
        self.assertEqual(self.handoffs(a), {"proj": str(a / "HANDOFF.md")})
        c = state_db.open(str(self.db), readonly=True)
        try:
            self.assertEqual(work_cli._newest_import_roots(c), {"proj": str(a)})
        finally:
            c.close()

    def test_r14_version_2_newest_run_not_text_gives_no_root(self):
        a = self.hq(self.tmp / "a" / "proj")
        self.schema1([["open"], ["import", str(a), NOW, "proj"],
                      ["import", str(a), NOW + 10, "proj"]])
        self.set_root(2, self.not_text("ff bytes"))
        self.migrate()
        self.assertEqual(self.handoffs(a), {"proj": None})

    def test_r14_version_1_refused_and_stays_version_1(self):
        a = self.hq(self.tmp / "a" / "proj")
        b = self.hq(self.tmp / "b" / "other")
        self.schema1([["open"], ["import", str(a), NOW, "proj"],
                      ["import", str(b), NOW + 10, "other"]])
        for root in (a, b):
            (root / "HANDOFF.md").write_text("# Open work\n", encoding="utf-8")
        rc, text = self.call(work_cli.run_findings, ["list", "--json"], a)
        self.assertEqual(rc, 2, text)
        self.assertIn("unavailable", text)
        self.assertEqual(self.version(), 1)


if __name__ == "__main__":
    unittest.main()
