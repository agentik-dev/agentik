"""Schema 3, the build-order reader and `agentik work order` (packet `s2wc-order-import`).

Each test names the acceptance line it proves (A1 to A9). Every store, `HOME`, records folder,
`HANDOFF.md` and `history/handoff-done.md` is made up, in a temporary folder; the names are
made up. Python 3.9 floor, standard library alone.
"""
import io
import json
import os
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import test_statedb_schema2_store as s2  # noqa: E402  (its temp-folder fixture)

state_db, work_cli = s2.state_db, s2.work_cli
NOW, DAY = s2.NOW, 86400.0
RECORDLINT = HERE.parent / "scripts" / "recordlint"
NEW_COLUMNS = {"number", "position", "parent_number", "target_repo", "where_ref", "state_note",
               "depends_on", "statements", "landed_sha", "close_reason", "handoff_item",
               "handoff_level", "handoff_repo"}

HEAD = ("# Made-up project: open work\n\nThe build order, one row per item.\n\n"
        + state_db.BUILD_MARKER + "\n\n## Build order\n\n"
        "| # | item | level | repo | where | state |\n|---|---|---|---|---|---|\n")
# 14 rows in file order; 4 name their folder exactly (9, 3, 7, 12), 10 do not.
ROWS = [
    (9, "the eps item", "S1", "tool", "`history/rows/eps/row.md`", "waiting: the owner: a word"),
    (3, "the alpha item", "S2", "tool", "`history/rows/alpha/row.md`", "open"),
    (5, "a loose item", "S3", "tool", "the plan's section 2", "waiting: row 3"),
    (7, "the gamma item", "S2", "tool", "history/rows/gamma/row.md", "open"),
    (8, "a note", "S4", "site", "history/rows/alpha/build-1.md", "watch: the logs"),
    (10, "ten", "S2", "tool", "-", "open"),
    (11, "eleven", "S3", "site", "the notes", "waiting: tool some-branch"),
    (12, "the zeta item", "S2", "tool", "`history/rows/zeta/row.md`", "building zeta-1"),
    (13, "thirteen", "S4", "tool", "-", "watch: a flake"),
    (14, "fourteen", "S2", "tool", "-", "open"),
    (15, "fifteen", "S3", "tool", "-", "waiting: owner 2"),
    (16, "sixteen", "S2", "site", "-", "open"),
    (17, "seventeen", "S4", "tool", "-", "watch: the meter"),
    (20, "twenty", "S2", "tool", "-", "open"),
]
JOINED = {9: "eps", 3: "alpha", 7: "gamma", 12: "zeta"}
ORDER = ["eps", "alpha", "handoff-5", "gamma", "handoff-8", "handoff-10", "handoff-11", "zeta",
         "handoff-13", "handoff-14", "handoff-15", "handoff-16", "handoff-17", "handoff-20"]
DONE_LINES = """# Made-up done items

One line per item done.

- 41 linedone: the line's item, done 2025-10-01 abcdef1
dropme: the dropped item, dropped 2025-10-02 too big
- withd, withdrawn 2025-10-03 not needed
nosha: the item with no sha, done 2025-10-04
- ghost: no folder has this key, done 2025-10-05 1234567
- 2025-11-12 off the build order: prose that names no key
"""
NICE = ("# Made-up wish list\n\n## One area\n\n"
        "| id | level | area | finding | evidence | from |\n|---|---|---|---|---|---|\n"
        "| n1 | S4 | tool | a dated finding | none | review 2, 2025-11-02 |\n"
        "| n2 | S4 | tool | an undated finding | none | a plan |\n"
        "| n3 | S3 | tool | an S3 finding | none | review 1 2025-09-30 |\n")


def table(rows):
    return "".join("| %d | %s | %s | %s | %s | %s |\n" % r for r in rows)


def row_md(key, *, level="S2", origin="a plan", done="", extra=""):
    return ("# Row %s: the folder's %s\n\n| item | value |\n|---|---|\n| level | %s |\n"
            "| from | %s |\n%s| done | %s |\n\n## Owed\n- [ ] build it\n"
            % (key, key, level, origin, extra, done))


class Fixture(s2.Base):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "proj"
        rows = self.root / "history" / "rows"
        folders = {
            "alpha": row_md("alpha", extra="| repo | tool |\n| depends on | gamma |\n"
                                          "| statements | 4.1, 4.2 |\n"),
            "gamma": row_md("gamma"),
            "eps": row_md("eps", level="S3"),
            "zeta": row_md("zeta"),
            "child1": row_md("child1", origin="HANDOFF 3"),
            "child2": row_md("child2", origin="a split of row 7b", level="S1"),
            "child3": row_md("child3", origin="rows 3, 7"),
            "child4": row_md("child4", origin="HANDOFF row 99"),
            "child5": row_md("child5", origin="HANDOFF row 9"),
            "old": row_md("old", done="2025-09-01 1111111"),
            "linedone": row_md("linedone"),
            "dropme": row_md("dropme"),
            "withd": row_md("withd"),
            "nosha": row_md("nosha"),
        }
        for key, text in folders.items():
            (rows / key).mkdir(parents=True)
            (rows / key / "row.md").write_text(text)
        self.write_handoff(ROWS)
        (self.root / "history" / "handoff-done.md").write_text(DONE_LINES)
        (self.root / "NICE_TO_HAVE.md").write_text(NICE)
        self.ident = state_db.Identity(str(self.root), "folder")

    def write_handoff(self, rows):
        (self.root / "HANDOFF.md").write_text(HEAD + table(rows))

    def imp(self, now=NOW, c=None):
        c = c or self.open()
        return state_db.import_hq(c, str(self.root), now, identity=self.ident)

    def items(self, c=None):
        c = c or self.raw()
        cur = c.execute("SELECT * FROM work_items ORDER BY id")
        names = [d[0] for d in cur.description]
        return {r[names.index("key")]: dict(zip(names, r)) for r in cur.fetchall()}

    def issues(self, c=None):
        c = c or self.raw()
        return [r[0] + " " + (r[1] or "") for r in c.execute(
            "SELECT kind, detail FROM import_issues ORDER BY id")]

    def work(self, *argv, cwd=None):
        out, err = io.StringIO(), io.StringIO()
        rc = work_cli.run_work(list(argv) + ["--db", str(self.db)], out=out, err=err,
                               env=dict(os.environ), now=NOW, cwd=str(cwd or self.root))
        return rc, out.getvalue(), err.getvalue()

    def store_bytes(self):
        return b"".join(p.read_bytes() if p.exists() else b"-" for p in
                        (self.db, Path(str(self.db) + "-wal")))


class TestA1Schema(Fixture):
    def test_a1_schema_3_columns(self):
        c = self.open()
        self.assertEqual(state_db.schema_version(c), 3)
        cols = {r[1]: r for r in c.execute("PRAGMA table_info(work_items)")}
        self.assertLessEqual(NEW_COLUMNS, set(cols))
        parked = {r[1]: r for r in c.execute("PRAGMA table_info(findings)")}["parked_at"]
        self.assertEqual(parked[3], 0)          # notnull: a finding may have no date

    def test_a1_version_2_migrates_in_place(self):
        c = sqlite3.connect(str(self.db), isolation_level=None)
        for stmt in state_db._V1 + state_db._V2 + state_db._V2_TRIGGERS:
            c.execute(stmt)
        for n in (1, 2):
            c.execute("INSERT INTO schema_version VALUES (?, 'x', 'y')", (n,))
        c.execute("INSERT INTO work_items (records_repo, key, status, imported_at) "
                  "VALUES ('proj', 'kept', 'open', 'x')")
        c.execute("INSERT INTO findings (records_repo, ext_id, finding, parked_at, level) "
                  "VALUES ('proj', 'n9', 'kept finding', '2025-01-01T00:00:00Z', 'S3')")
        c.close()
        c = self.open()
        self.assertEqual([r[0] for r in c.execute("SELECT version FROM schema_version")],
                         [1, 2, 3])
        self.assertEqual([r[0] for r in c.execute("SELECT key FROM work_items")], ["kept"])
        self.assertEqual([r[0] for r in c.execute("SELECT finding FROM findings")],
                         ["kept finding"])
        self.assertIsNone(c.execute("SELECT number FROM work_items").fetchone()[0])

    def test_a1_no_unique_number_over_closed(self):
        c = self.open()
        for key in ("one", "two"):
            c.execute("INSERT INTO work_items (records_repo, key, status, imported_at, number) "
                      "VALUES ('proj', ?, 'closed', 'x', 41)", (key,))
        self.assertEqual(c.execute("SELECT count(*) FROM work_items WHERE number = 41")
                         .fetchone()[0], 2)


class TestA2Join(Fixture):
    def test_a2_join_and_file_order(self):
        self.imp()
        it = self.items()
        positioned = sorted((v["position"], k) for k, v in it.items() if v["position"])
        self.assertEqual([k for _p, k in positioned], ORDER)
        self.assertEqual([p for p, _k in positioned], list(range(1, 15)))
        for n, key in JOINED.items():
            self.assertEqual(it[key]["number"], n)
            self.assertNotIn("handoff-%d" % n, it)
        for row in ROWS:
            key = JOINED.get(row[0], "handoff-%d" % row[0])
            got = it[key]
            self.assertEqual((got["number"], got["handoff_item"], got["handoff_level"],
                              got["handoff_repo"], got["where_ref"], got["state_note"]), row)
        self.assertEqual(it["alpha"]["title"], "the folder's alpha")
        self.assertEqual(it["handoff-5"]["title"], "a loose item")
        self.assertEqual(it["handoff-8"]["target_repo"], "site")
        self.assertEqual(len(it), 14 - 4 + len(JOINED) + 10)

    def test_a2_joined_level_is_handoffs_with_one_issue(self):
        self.imp()
        it = self.items()
        self.assertEqual(it["eps"]["level"], "S1")
        lv = [i for i in self.issues() if "level" in i]
        self.assertEqual(len(lv), 1, self.issues())
        self.assertIn("eps", lv[0])


class TestA3Refusals(Fixture):
    def git_repo(self):
        self.git(self.root, "init", "-q")
        self.git(self.root, "add", ".")
        self.git(self.root, "commit", "-qm", "fixture")

    def refused(self, rows, line_no, word):
        self.git_repo()
        rc, out, err = self.work("import-rows", str(self.root))
        self.assertEqual(rc, 0, err)
        before = self.store_bytes()
        self.write_handoff(rows)
        self.git(self.root, "commit", "-qam", "edit")
        rc, out, err = self.work("import-rows", str(self.root))
        self.assertEqual(rc, 2, out + err)
        self.assertIn("HANDOFF.md:%d" % line_no, out + err)
        self.assertIn(word, out + err)
        self.assertEqual(self.store_bytes(), before)

    def test_a3_absent_folder(self):
        rows = ROWS[:2] + [(5, "x", "S3", "tool", "`history/rows/nowhere/row.md`", "open")]
        self.refused(rows, 13, "absent")

    def test_a3_folder_not_open(self):
        rows = ROWS[:2] + [(5, "x", "S3", "tool", "`history/rows/old/row.md`", "open")]
        self.refused(rows, 13, "not open")

    def test_a3_folder_claimed_twice(self):
        rows = ROWS[:2] + [(5, "x", "S3", "tool", "`history/rows/alpha/row.md`", "open")]
        self.refused(rows, 13, "two rows")

    def test_a3_two_open_rows_one_number(self):
        rows = ROWS[:3] + [(5, "again", "S3", "tool", "-", "open")]
        self.refused(rows, 14, "number 5")


class TestA4Parents(Fixture):
    def test_a4_parent_forms(self):
        self.imp()
        it = self.items()
        self.assertEqual(it["child1"]["parent_number"], 3)        # HANDOFF <n>
        self.assertEqual(it["child2"]["parent_number"], 7)        # row <n>, a letter dropped
        self.assertEqual(it["child5"]["parent_number"], 9)        # HANDOFF row <n>
        self.assertIsNone(it["child3"]["parent_number"])          # rows <n>, <m>: two open
        self.assertIsNone(it["child4"]["parent_number"])          # a closed number
        two = [i for i in self.issues() if "child3" in i]
        self.assertEqual(len(two), 1, self.issues())
        self.assertIn("3", two[0])
        self.assertIn("7", two[0])

    def test_a4_list_order(self):
        self.imp()
        rc, out, err = self.work("list", "--json")
        self.assertEqual(rc, 0, err)
        keys = [r["row"] for r in json.loads(out)["rows"]]
        want = ["eps", "child5", "alpha", "child1", "handoff-5", "gamma", "child2"]
        self.assertEqual(keys[:7], want)
        self.assertEqual(keys[-2:], ["child3", "child4"])    # no position, no parent
        self.assertLess(keys.index("handoff-20"), keys.index("child3"))


class TestA5Again(Fixture):
    def test_a5_second_import_changes_no_row(self):
        self.imp()
        first = self.items()
        dump = s2.Base.dump(self, self.raw())
        self.imp(now=NOW + DAY)
        self.assertEqual(self.items(), first)
        mine = 'INSERT INTO "work_items"'
        self.assertEqual([ln for ln in s2.Base.dump(self, self.raw()) if ln.startswith(mine)],
                         [ln for ln in dump if ln.startswith(mine)])

    def test_a5_row_cells(self):
        self.imp()
        a = self.items()["alpha"]
        self.assertEqual((a["target_repo"], a["depends_on"], a["statements"]),
                         ("tool", "gamma", "4.1, 4.2"))


class TestA6DoneLines(Fixture):
    def test_a6_each_form_closes(self):
        self.imp()
        it = self.items()
        got = {k: (it[k]["status"], it[k]["landed_sha"], it[k]["close_reason"])
               for k in ("linedone", "dropme", "withd", "nosha")}
        self.assertEqual(got["linedone"][:2], ("closed", "abcdef1"))
        self.assertEqual(got["dropme"], ("dropped", None, "2025-10-02 too big"))
        self.assertEqual(got["withd"], ("withdrawn", None, "2025-10-03 not needed"))
        self.assertEqual(got["nosha"][:2], ("closed", None))
        self.assertEqual(it["linedone"]["done_date"], "2025-10-01")
        self.assertNotIn("ghost", it)

    def test_a6_stays_closed_through_export_and_import(self):
        c = self.open()
        self.imp(c=c)
        data, _body, _unread = work_cli.snapshot_to_write(c, str(self.root), NOW)
        snap = state_db._read_snapshot(data)
        c.close()
        os.remove(str(self.db))
        c = self.open()
        state_db.import_snapshot(c, snap, NOW, records_repo="proj", identity=self.ident,
                                 in_window=lambda a, b: work_cli._in_window(a, b, NOW))
        self.imp(c=c, now=NOW + DAY)
        it = self.items()
        for key in ("linedone", "dropme", "withd", "nosha"):
            self.assertNotEqual(it[key]["status"], "open", key)
        self.assertEqual(it["linedone"]["landed_sha"], "abcdef1")


class TestA7Order(Fixture):
    def test_a7_plain_and_json(self):
        self.imp()
        rc, out, err = self.work("order")
        self.assertEqual(rc, 0, err)
        self.assertLess(out.index("the eps item"), out.index("the alpha item"))
        rc, out, err = self.work("order", "--json")
        self.assertEqual(rc, 0, err)
        steps = json.loads(out)["steps"]
        self.assertEqual([s["n"] for s in steps], [r[0] for r in ROWS])
        s0 = steps[0]
        self.assertEqual((s0["title"], s0["done"], s0["state"]["word"], s0["state"]["on"]),
                         ("the eps item", False, "waiting", "the owner"))
        self.assertEqual(steps[2]["state"]["on"], "row")
        self.assertIsInstance(s0["line"], int)

    def test_a7_markdown_lints_and_reimports(self):
        self.imp()
        before = self.items()
        rc, out, err = self.work("order", "--markdown")
        self.assertEqual(rc, 0, err)
        self.assertIn(state_db.BUILD_MARKER, out)
        lint = self.tmp / "lint"
        lint.mkdir()
        (lint / "HANDOFF.md").write_text(out)
        proc = subprocess.run([sys.executable, str(RECORDLINT), "HANDOFF.md"], cwd=str(lint),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              universal_newlines=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout)
        (self.root / "HANDOFF.md").write_text(out)
        self.imp(now=NOW + DAY)
        cols = ("position", "number", "handoff_item", "handoff_level", "handoff_repo",
                "where_ref", "state_note", "status", "level")
        after = self.items()
        self.assertEqual(sorted(after), sorted(before))
        for key in before:
            self.assertEqual([after[key][c] for c in cols], [before[key][c] for c in cols], key)


class TestA8Snapshot(Fixture):
    def test_a8_v2_columns_and_finding_closure(self):
        c = self.open()
        self.imp(c=c)
        c.execute("UPDATE findings SET status = 'closed' WHERE ext_id = 'n2'")
        data, body, _ = work_cli.snapshot_to_write(c, str(self.root), NOW)
        self.assertEqual(body["schema"], "agentik.snapshot/2")
        self.assertLessEqual(NEW_COLUMNS, set(body["work_items"][0]))
        self.assertEqual([f["ext_id"] for f in body["closed_findings"]], ["n2"])
        snap = state_db._read_snapshot(data)
        c.close()
        os.remove(str(self.db))
        c = self.open()
        state_db.import_snapshot(c, snap, NOW, records_repo="proj", identity=self.ident,
                                 in_window=lambda a, b: work_cli._in_window(a, b, NOW))
        got = self.items(c)
        for row in body["work_items"]:
            held = dict(got[row["key"]], owed=json.loads(got[row["key"]]["owed"]))
            self.assertEqual({k: held[k] for k in row}, row)
        self.assertEqual(c.execute("SELECT status FROM findings WHERE ext_id = 'n2'")
                         .fetchone()[0], "closed")
        self.imp(c=c, now=NOW + DAY)            # the wish list does not reopen it
        self.assertEqual(c.execute("SELECT status FROM findings WHERE ext_id = 'n2'")
                         .fetchone()[0], "closed")

    def test_a8_version_1_still_read(self):
        doc = {"schema": "agentik.snapshot/1", "work_items": [], "findings": []}
        self.assertEqual(state_db._read_snapshot(json.dumps(doc).encode())["schema"],
                         "agentik.snapshot/1")


class TestA9Parked(Fixture):
    def test_a9_parked_at_from_date(self):
        self.imp(now=NOW + 400 * DAY)
        c = self.raw()
        got = {r[0]: r[1:] for r in c.execute(
            "SELECT ext_id, parked_at, expires_at, status FROM findings")}
        self.assertEqual(got["n1"], ("2025-11-02T00:00:00Z", "2025-12-02T00:00:00Z", "parked"))
        self.assertEqual(got["n2"], (None, None, "parked"))
        self.assertEqual(got["n3"][0], "2025-09-30T00:00:00Z")


if __name__ == "__main__":
    unittest.main()
