"""`agentik state import`: the product repository's snapshot restored into the store.

Proves statements 17.21 and 17.22 of the harness's spec record 17, each cited by its
`@adr-<n>` tag on the test that proves it. The file's checks are run on bytes alone
(`state_db._read_snapshot`), with no store; the rest run the verb. Every store, `HOME` and
folder lives in a temporary folder; fixtures use made-up names. Python 3.9 floor, standard
library alone.
"""
import hashlib
import io
import json
import os
import shutil
import sqlite3
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import test_statedb_schema2_store as s2  # noqa: E402  (its temp-folder fixture)

from agentik_core import search_cli  # noqa: E402

state_db, work_cli = s2.state_db, s2.work_cli
NOW, DAY = s2.NOW, 86400.0
EARLIER = state_db.iso(NOW - 5 * DAY)
SNAP = os.path.join("state", "snapshot-open.json")
NICE_HEAD = ("# Made-up wish list\n\n## One area\n\n"
             "| id | level | area | finding | evidence | from |\n|---|---|---|---|---|---|\n")


def item(n, key, repo="proj", **over):
    row = {"id": n, "records_repo": repo, "key": key, "title": "the item " + key, "level": "S2",
           "level_raw": "S2", "origin": "a plan", "base": None, "branch": None, "shape": None,
           "status": "open", "done_date": None, "done_raw": None, "ruling": None,
           "owed": [{"done": False, "text": "build it"}], "has_row_file": 1,
           "source_path": "history/rows/%s/row.md" % key, "source_sha256": "ab" * 32,
           "imported_at": EARLIER, "closed_at": None}
    return dict(row, **over)


def finding(n, ext_id, repo="proj", **over):
    row = {"id": n, "records_repo": repo, "ext_id": ext_id, "level": "S3", "area": "tool",
           "section": "One area", "finding": "the finding " + ext_id, "evidence": "none",
           "origin": "review 1", "status": "parked", "work_item_id": None,
           "source_path": "NICE_TO_HAVE.md", "source_line": 7, "source_sha256": "cd" * 32,
           "parked_at": EARLIER, "expires_at": None}
    return dict(row, **over)


def tomb(n, key, repo="proj", **over):
    row = {"id": n, "records_repo": repo, "key": key, "status": "closed",
           "closed_at": state_db.iso(NOW - 2 * DAY), "done_date": state_db.iso(NOW - 2 * DAY)[:10]}
    return dict(row, **over)


def snap(items=(), findings=(), tombs=()):
    doc = {"schema": "agentik.snapshot/1", "work_items": list(items), "findings": list(findings)}
    if tombs is not None:
        doc["closed_tombstones"] = list(tombs)
    return doc


def as_v2(doc, product="proj"):
    """A version 1 file's rows as `agentik.snapshot/2` writes them for `product`: schema 3's
    columns null and no closed finding."""
    new = dict.fromkeys(set(state_db._SNAP_ITEM_2) - set(state_db._SNAP_ITEM))
    return dict(doc, schema="agentik.snapshot/2", product_id=product, closed_findings=[],
                work_items=[dict(new, **r) for r in doc["work_items"]])


def data_of(doc) -> bytes:
    """The bytes as `state export` writes them."""
    return (json.dumps(doc, indent=1, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def row_md(key, done="", level="S2"):
    return ("# Row %s: the item %s\n\n| item | value |\n|---|---|\n| level | %s |\n"
            "| from | a plan |\n| done | %s |\n\n## Owed\n- [ ] build it\n"
            % (key, key, level, done))


# ---- R2: the file's checks, on bytes, with no store --------------------------------------------

class TestR2Reader(unittest.TestCase):
    def good(self):
        return snap([item(1, "a"), item(2, "b", "other")],
                    [finding(1, "n1"), finding(2, "n2", work_item_id=1)], [tomb(3, "c")])

    def fault(self, data):
        """The one-line reason `data` is refused with."""
        with self.assertRaises(state_db.SnapshotInvalid) as caught:
            state_db._read_snapshot(data if isinstance(data, bytes) else
                                    json.dumps(data).encode("ascii"))
        self.assertEqual(caught.exception.code, "snapshot_invalid")
        self.assertNotIn("\n", caught.exception.reason)
        return caught.exception.reason

    def test_a_whole_snapshot_is_read_and_tombstones_may_be_absent(self):
        doc = self.good()
        self.assertEqual(state_db._read_snapshot(data_of(doc)), doc)
        without = snap([item(1, "a")], tombs=None)
        self.assertEqual(state_db._read_snapshot(data_of(without)), without)

    def test_the_columns_checked_are_the_tables_columns(self):
        c = sqlite3.connect(":memory:")
        self.addCleanup(c.close)
        for stmt in state_db._V1 + state_db._V2:
            if "fts5" not in stmt:
                c.execute(stmt)
        for table, columns in (("work_items", state_db._SNAP_ITEM),
                               ("findings", state_db._SNAP_FINDING)):
            info = c.execute("PRAGMA table_info(%s)" % table).fetchall()
            self.assertEqual({r[1] for r in info}, set(columns), table)
            for r in info:
                # SQLite does not say an INTEGER PRIMARY KEY is never null; the export writes a
                # list for `owed` and an S3 finding's level is set.
                needed = bool(r[3]) or r[1] in ("id", "owed") or (table, r[1]) == (
                    "findings", "level")
                self.assertEqual(needed, not columns[r[1]][1], "%s.%s" % (table, r[1]))

    def test_each_fault_of_a_row_names_its_place_and_prints_no_value(self):
        big = 2 ** 63
        bad = "SECRET\x1b[31m"
        cases = [
            # (list, index, column, value, the place named)
            ("work_items", 1, "id", True, "work_items[1].id"),
            ("work_items", 1, "id", None, "work_items[1].id"),
            ("work_items", 1, "id", "2", "work_items[1].id"),
            ("work_items", 1, "id", 2.0, "work_items[1].id"),
            ("work_items", 1, "id", big, "work_items[1].id"),
            ("work_items", 1, "id", -big - 1, "work_items[1].id"),
            ("work_items", 0, "has_row_file", True, "work_items[0].has_row_file"),
            ("work_items", 0, "has_row_file", None, "work_items[0].has_row_file"),
            ("work_items", 0, "records_repo", "", "work_items[0].records_repo"),
            ("work_items", 0, "records_repo", None, "work_items[0].records_repo"),
            ("work_items", 0, "key", 7, "work_items[0].key"),
            ("work_items", 0, "level", bad, "work_items[0].level"),
            ("work_items", 0, "level", ["S2"], "work_items[0].level"),
            ("work_items", 0, "status", "closed", "work_items[0].status"),
            ("work_items", 0, "status", None, "work_items[0].status"),
            ("work_items", 0, "title", {"a": 1}, "work_items[0].title"),
            ("work_items", 0, "key", "SECRET\0", "work_items[0].key"),
            ("work_items", 0, "records_repo", "SECRET\0", "work_items[0].records_repo"),
            ("findings", 1, "records_repo", "SECRET\0", "findings[1].records_repo"),
            ("findings", 1, "ext_id", "SECRET\0", "findings[1].ext_id"),
            ("closed_tombstones", 0, "key", "SECRET\0", "closed_tombstones[0].key"),
            ("work_items", 0, "title", "SECRET\ud800", "work_items[0].title"),
            ("work_items", 0, "imported_at", None, "work_items[0].imported_at"),
            ("work_items", 0, "owed", None, "work_items[0].owed"),
            ("work_items", 0, "owed", "SECRET", "work_items[0].owed"),
            ("work_items", 0, "owed", ["SECRET"], "work_items[0].owed[0]"),
            ("work_items", 0, "owed", [{"done": 1, "text": "x"}], "work_items[0].owed[0].done"),
            ("work_items", 0, "owed", [{"done": True, "text": "\ud800"}],
             "work_items[0].owed[0].text"),
            ("work_items", 0, "owed", [{"done": True}], "work_items[0].owed[0].text"),
            ("findings", 1, "status", "open", "findings[1].status"),
            ("findings", 1, "level", "S4", "findings[1].level"),
            ("findings", 1, "level", None, "findings[1].level"),
            ("findings", 1, "finding", None, "findings[1].finding"),
            ("findings", 1, "source_line", False, "findings[1].source_line"),
            ("findings", 1, "work_item_id", True, "findings[1].work_item_id"),
            ("findings", 1, "parked_at", None, "findings[1].parked_at"),
            ("closed_tombstones", 0, "status", "open", "closed_tombstones[0].status"),
            ("closed_tombstones", 0, "status", bad, "closed_tombstones[0].status"),
            ("closed_tombstones", 0, "closed_at", 5, "closed_tombstones[0].closed_at"),
        ]
        for where, i, column, value, place in cases:
            with self.subTest(place=place, value=repr(value)):
                doc = self.good()
                doc[where][i][column] = value
                why = self.fault(doc)
                self.assertTrue(why.startswith(place + ": "), why)
                self.assertNotIn("SECRET", why)
                self.assertNotIn("\x1b", why)

    def test_a_row_holds_exactly_the_exports_columns(self):
        for where in ("work_items", "findings", "closed_tombstones"):
            doc = self.good()
            del doc[where][0]["records_repo"]
            self.assertTrue(self.fault(doc).startswith(where + "[0].records_repo: "))
            doc = self.good()
            doc[where][0]["extra\x1b\n"] = 1
            why = self.fault(doc)
            self.assertTrue(why.startswith(where + "[0]: "), why)
            self.assertNotIn("\x1b", why)
            doc = self.good()
            doc[where][0] = ["a"]
            self.assertTrue(self.fault(doc).startswith(where + "[0]: "))

    def test_a_tombstones_where_ref_is_another_rows_folder(self):
        """The one key a tombstone may have over its six, in version 2 alone: a retired row's."""
        good = tomb(3, "handoff-10", status="withdrawn", where_ref="history/rows/ten/row.md")
        doc = as_v2(snap(tombs=[good]))
        self.assertEqual(state_db._read_snapshot(data_of(doc)), doc)
        self.assertTrue(self.fault(snap(tombs=[good])).startswith("closed_tombstones[0]: "))
        for bad in ({"where_ref": None}, {"where_ref": 5}, {"where_ref": "SECRET"},
                    {"where_ref": "history/rows/SECRET/"}, {"status": "closed"}, {"key": "ten"},
                    {"where_ref": "history/rows/SECRET\ud800/row.md"}):
            with self.subTest(repr(bad)):
                why = self.fault(as_v2(snap(tombs=[dict(good, **bad)])))
                self.assertTrue(why.startswith("closed_tombstones[0].where_ref: "), why)
                self.assertNotIn("SECRET", why)

    def test_the_top_of_the_file(self):
        for value in (None, "agentik.snapshot/3", 1, ["agentik.snapshot/1"]):
            self.assertTrue(self.fault(dict(self.good(), schema=value)).startswith("schema: "))
        for where in ("work_items", "findings", "closed_tombstones"):
            for value in (None, {}, "x"):
                self.assertTrue(self.fault(dict(self.good(), **{where: value}))
                                .startswith(where + ": "))
        for where in ("schema", "work_items", "findings"):
            doc = self.good()
            del doc[where]
            self.assertTrue(self.fault(doc).startswith(where + ": "))
        self.assertIn("top", self.fault(dict(self.good(), closed_tombstone=[])))
        self.assertIn("top", self.fault([]))

    def test_twice_within_a_list_and_open_and_closed_at_once(self):
        def refused(where, row, place):
            doc = self.good()
            doc[where].append(row)
            why = self.fault(doc)
            self.assertTrue(why.startswith(place + ": "), why)

        refused("work_items", item(9, "a"), "work_items[2]")
        refused("work_items", item(1, "z"), "work_items[2].id")
        refused("findings", finding(9, "n1"), "findings[2]")
        refused("findings", finding(1, "n9"), "findings[2].id")
        refused("closed_tombstones", tomb(8, "c"), "closed_tombstones[1]")
        refused("closed_tombstones", tomb(8, "a"), "closed_tombstones[1]")
        # one id names one item, so the item a finding names is never in doubt
        refused("closed_tombstones", tomb(1, "z"), "closed_tombstones[1].id")
        doc = self.good()       # one key under two names is two items
        doc["work_items"].append(item(9, "a", "third"))
        state_db._read_snapshot(data_of(doc))

    def test_bytes_that_are_no_snapshot(self):
        text = data_of(self.good()).decode("utf-8")
        for data in (b"", b"{", b"\xff\xfe{}", text.encode("utf-16"),
                     b"\xef\xbb\xbf" + text.encode("utf-8"), (text + "{}").encode("utf-8"),
                     text.replace('"id": 1,', '"id": NaN,').encode("utf-8"),
                     b"[" * 300 + b"]" * 300, b"[" * 200000,
                     b'{"a":' * 300 + b"1" + b"}" * 300):
            with self.subTest(data=data[:30]):
                self.fault(data)
        self.assertIn("256", self.fault(b"[" * 300 + b"]" * 300))

    def test_a_repeated_key_is_refused_where_it_stands(self):
        text = json.dumps(self.good())
        for old, new, place in (
                ('"schema":', '"schema": "x", "schema":', "schema: "),
                ('"key": "a"', '"key": "a", "key": "a"', "work_items[0].key: "),
                ('"text": "build it"', '"text": "x", "text": "y"', "work_items[0].owed[0].text: ")):
            self.assertIn(old, text)
            self.assertTrue(self.fault(text.replace(old, new, 1).encode("ascii"))
                            .startswith(place), place)

    def test_an_integer_of_a_million_digits_is_refused_at_once(self):
        data = json.dumps(self.good()).replace('"id": 1,', '"id": %s,' % ("9" * 1000000), 1)
        t0 = time.process_time()
        self.assertTrue(self.fault(data.encode("ascii")).startswith("work_items[0].id: "))
        self.assertLess(time.process_time() - t0, 2.0)


# ---- the verb ----------------------------------------------------------------------------------

class VerbBase(s2.Base):
    def setUp(self):
        super().setUp()
        self.env = {"HOME": str(self.home), "PATH": s2.BASE_PATH, "TERM": "dumb",
                    "XDG_STATE_HOME": str(self.home / ".local" / "state"),
                    "AGENTIK_STATE_DB": str(self.db)}
        self.prod = self.tmp / "proj"
        self.prod.mkdir()

    def run_verb(self, verb, argv, *, env=None, now=NOW, json_mode=True):
        out, err = io.StringIO(), io.StringIO()
        rc = verb(list(argv) + (["--json"] if json_mode else []), out=out, err=err,
                  env=self.env if env is None else env, now=now, cwd=str(self.prod))
        text = out.getvalue()
        return rc, json.loads(text) if json_mode and text.strip() else None, text + err.getvalue()

    def state(self, *argv, **kw):
        return self.run_verb(work_cli.run_state, argv, **kw)

    def work(self, *argv, **kw):
        return self.run_verb(work_cli.run_work, argv, **kw)

    def ok(self, got):
        self.assertEqual(got[0], 0, got[2])
        return got[1]

    def put(self, doc) -> Path:
        path = self.prod / SNAP
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(doc if isinstance(doc, bytes) else data_of(doc))
        return path

    def restore(self, doc, *argv, **kw):
        self.put(doc)
        return self.ok(self.state("import", str(self.prod), *argv, **kw))

    def refused(self, got, code, rc=2):
        self.assertEqual(got[0], rc, got[2])
        self.assertFalse(got[1]["ok"])
        self.assertEqual(got[1]["error"]["code"], code, got[2])
        return got[1]["error"]["message"]

    def table(self, name):
        c = self.raw()
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute("SELECT * FROM %s ORDER BY id" % name)]

    def items(self):
        return {(r["records_repo"], r["key"]): r for r in self.table("work_items")}

    def findings(self):
        return {(r["records_repo"], r["ext_id"]): r for r in self.table("findings")}

    def whole(self):
        return self.dump(self.raw())

    def folder(self, rows, nice=()):
        """The product repository's records: row files by key, and its wish list's ids."""
        shutil.rmtree(str(self.prod / "history"), ignore_errors=True)
        for key, text in rows.items():
            path = self.prod / "history" / "rows" / key / "row.md"
            path.parent.mkdir(parents=True)
            path.write_text(text, encoding="utf-8")
        (self.prod / "NICE_TO_HAVE.md").write_text(NICE_HEAD + "".join(
            "| %s | S3 | tool | the finding %s | none | review 1 |\n" % (n, n) for n in nice))


class TestR2File(VerbBase):
    def no_store(self, code, why=""):
        self.assertIn(why, self.refused(self.state("import", str(self.prod)), code))
        self.assertFalse(self.db.exists())

    def test_no_file_is_snapshot_absent_and_makes_no_store(self):
        self.no_store("snapshot_absent")
        (self.prod / "state").mkdir()
        self.no_store("snapshot_absent")

    def test_a_link_is_never_read(self):
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "snapshot-open.json").write_bytes(data_of(snap([item(1, "a")])))
        os.symlink(str(elsewhere), str(self.prod / "state"))
        self.no_store("snapshot_invalid", "link")
        (self.prod / "state").unlink()
        (self.prod / "state").mkdir()
        os.symlink(str(elsewhere / "snapshot-open.json"), str(self.prod / SNAP))
        self.no_store("snapshot_invalid", "link")
        (self.prod / SNAP).unlink()
        os.symlink(str(self.tmp / "nowhere"), str(self.prod / SNAP))
        self.no_store("snapshot_invalid", "link")

    def test_what_is_no_regular_file_is_refused_without_waiting(self):
        (self.prod / "state").write_text("a file")
        self.no_store("snapshot_invalid")
        (self.prod / "state").unlink()
        (self.prod / SNAP).mkdir(parents=True)
        self.no_store("snapshot_invalid")
        (self.prod / SNAP).rmdir()
        os.mkfifo(str(self.prod / SNAP))
        self.no_store("snapshot_invalid", "not a regular file")

    def test_one_bound_holds_both_verbs(self):
        self.assertEqual(state_db.MAX_SNAPSHOT_BYTES, 64 * 1024 * 1024)
        data = data_of(as_v2(snap([item(1, "a")])))
        with mock.patch.object(state_db, "MAX_SNAPSHOT_BYTES", len(data) - 1):
            self.put(data)
            self.no_store("snapshot_invalid", str(len(data) - 1))
        with mock.patch.object(state_db, "MAX_SNAPSHOT_BYTES", len(data)):
            self.ok(self.state("import", str(self.prod)))
            self.put(b"an older file")
            self.ok(self.state("export", str(self.prod)))
            self.assertEqual((self.prod / SNAP).read_bytes(), data)
        self.put(b"an older file")
        empty = self.tmp / "no-file-yet"
        empty.mkdir()
        with mock.patch.object(state_db, "MAX_SNAPSHOT_BYTES", len(data) - 1):
            for json_mode in (True, False):
                got = self.state("export", str(self.prod), json_mode=json_mode)
                self.assertEqual(got[0], 2, got[2])
                self.assertIn(str(len(data)), got[2])
                self.assertIn(str(len(data) - 1), got[2])
            why = self.refused(self.state("export", str(self.prod)), "snapshot_too_large")
            self.assertNotIn("\n", why)
            self.refused(self.state("export", str(empty)), "product_unresolved")
        self.assertEqual((self.prod / SNAP).read_bytes(), b"an older file")
        self.assertEqual(os.listdir(str(self.prod / "state")), ["snapshot-open.json"])
        self.assertEqual(os.listdir(str(empty)), [])

    def test_a_fault_writes_nothing(self):
        self.put(snap([item(1, "a"), item(2, "b", level="S9")]))
        self.no_store("snapshot_invalid", "work_items[1].level")
        self.restore(snap([item(1, "a")]))
        before = self.whole()
        self.put(snap([item(1, "a"), item(2, "b")], [finding(1, "n1", status="open")]))
        self.refused(self.state("import", str(self.prod)), "snapshot_invalid")
        self.assertEqual(self.whole(), before)

    def test_a_product_repo_that_is_no_folder(self):
        self.refused(self.state("import", str(self.tmp / "none")), "not_a_directory")
        self.assertFalse(self.db.exists())


    def test_a_real_path_that_is_not_text_is_refused_as_import_rows_refuses_it(self):
        self.put(snap([item(1, "a")]))
        with mock.patch.object(work_cli.repo_config, "disk_case",
                               return_value=str(self.prod) + "\udcff"):
            got = self.state("import", str(self.prod))
        got[2].encode("utf-8")      # what is printed is text
        self.refused(got, "invalid_encoding")
        self.assertFalse(self.db.exists())


class TestR3Restore(VerbBase):
    def test_what_the_store_lacks_is_added_with_the_snapshots_values(self):
        a, f = item(4, "a"), finding(6, "n1", work_item_id=4, expires_at=state_db.iso(NOW + DAY))
        doc = self.restore(snap([a], [f], [tomb(9, "c", status="dropped")]))
        got = self.items()
        held = dict(got["proj", "a"], owed=json.loads(got["proj", "a"]["owed"]))
        self.assertEqual({k: held[k] for k in a}, a)      # schema 3's columns: null
        self.assertEqual(self.findings()["proj", "n1"], dict(f, product_id="proj"))
        closed = got["proj", "c"]
        self.assertEqual({k: closed[k] for k in tomb(9, "c")}, tomb(9, "c", status="dropped"))
        for column in ("title", "level", "level_raw", "origin", "base", "branch", "shape",
                       "done_raw", "ruling", "owed", "source_path", "source_sha256"):
            self.assertIsNone(closed[column], column)
        self.assertEqual(doc["counts"], {
            "work_items_added": 1, "work_items_added_closed": 1, "work_items_closed": 0,
            "work_items_left": 0, "work_items_differ": 0,
            "findings_added": 1, "findings_left": 0, "findings_differ": 0})

    def test_a_tombstone_closes_the_open_item_it_names(self):
        """@adr-17.21"""
        self.restore(snap([item(1, "a"), item(2, "b"), item(3, "a", "other")]))
        before = self.items()
        doc = self.restore(snap([], [], [tomb(70, "a", status="landed")]))
        after = self.items()
        self.assertEqual(after["proj", "a"], dict(
            before["proj", "a"], status="landed", closed_at=tomb(1, "a")["closed_at"],
            done_date=tomb(1, "a")["done_date"]))
        for other in (("proj", "b"), ("other", "a")):
            self.assertEqual(after[other], before[other])
        self.assertEqual(doc["counts"]["work_items_closed"], 1)
        self.assertEqual(doc["counts"]["work_items_added_closed"], 0)

    def test_a_done_date_that_is_no_day_is_not_stored(self):
        bad = {"done_date": "2025-02-30"}
        self.restore(snap([item(1, "a"), item(2, "b")]))
        doc = snap([item(5, "o", **bad), item(6, "p")],
                   tombs=[tomb(1, "a", **bad), tomb(3, "c", **bad), tomb(4, "d")])
        for run in (1, 2):
            got = self.restore(doc)
            self.assertEqual(got["counts"]["work_items_differ"], 0)
            rows = {r["key"]: (r["status"], r["closed_at"], r["done_date"])
                    for r in self.table("work_items")}
            at = state_db.iso(NOW - 2 * DAY)
            self.assertEqual(rows, {"a": ("closed", at, None), "b": ("open", None, None),
                                    "c": ("closed", at, None), "d": ("closed", at, at[:10]),
                                    "o": ("open", None, None), "p": ("open", None, None)})
            issues = [(r["kind"], r["path"], r["detail"]) for r in self.table("import_issues")]
            kind = "snapshot: a done date that is no day of the calendar"
            self.assertEqual(issues, [(kind, "proj/" + key, "2025-02-30") for key in "oac"] * run)
            self.assertEqual([r["kind"] for r in self.table("import_runs")], ["results"] * run)

    def test_a_closed_item_is_never_reopened(self):
        """@adr-17.22"""
        self.restore(snap([item(1, "a"), item(2, "b")]))
        self.ok(self.work("close", "a", "--status", "withdrawn"))
        before = self.items()
        doc = self.restore(snap([item(1, "a"), item(2, "b")]))
        self.assertEqual(self.items(), before)
        self.assertEqual(before["proj", "a"]["status"], "withdrawn")
        self.assertEqual((doc["counts"]["work_items_left"], doc["counts"]["work_items_differ"]),
                         (2, 1))
        # nor is its own closure replaced by the tombstone's
        doc = self.restore(snap([], [], [tomb(1, "a", status="landed")]))
        self.assertEqual(self.items(), before)
        self.assertEqual((doc["counts"]["work_items_left"], doc["counts"]["work_items_differ"]),
                         (1, 1))

    def test_an_item_or_finding_the_store_holds_is_left(self):
        self.restore(snap([item(1, "a"), item(2, "b")], [finding(1, "n1"), finding(2, "n2")]))
        self.open().execute("UPDATE findings SET status = 'expired' WHERE ext_id = 'n1'")
        items, findings = self.items(), self.findings()
        doc = self.restore(snap([item(8, "a", title="another"), item(9, "b", imported_at="x")],
                                [finding(8, "n1"), finding(9, "n2", parked_at="x")]))
        self.assertEqual(self.items(), items)
        self.assertEqual(self.findings(), findings)
        counts = doc["counts"]      # a row's number and the time it was stamped are no difference
        self.assertEqual((counts["work_items_left"], counts["work_items_differ"]), (2, 1))
        self.assertEqual((counts["findings_left"], counts["findings_differ"]), (2, 1))

    def test_a_row_differs_by_its_content_and_not_by_where_it_was_read(self):
        self.restore(snap([item(1, "a")], [finding(1, "n1"), finding(2, "n2")]))
        moved = {"source_path": "elsewhere.md", "source_sha256": "ef" * 32}
        counts = self.restore(snap(
            [item(1, "a", **moved)],
            [finding(1, "n1", source_line=70, **moved),
             finding(2, "n2", finding="another text", source_line=70, **moved)]))["counts"]
        self.assertEqual((counts["work_items_left"], counts["work_items_differ"]), (1, 0))
        self.assertEqual((counts["findings_left"], counts["findings_differ"]), (2, 1))

    def test_an_id_is_kept_where_free_and_a_findings_item_follows(self):
        self.restore(snap([item(5, "held", "other")], [finding(5, "n0", "other")]))
        self.restore(snap([item(5, "a"), item(6, "b")],
                          [finding(5, "n5", work_item_id=5), finding(6, "n6", work_item_id=6),
                           finding(7, "n7", work_item_id=7), finding(8, "n8", work_item_id=99)],
                          [tomb(7, "c")]))
        items, findings = self.items(), self.findings()
        self.assertEqual(items["other", "held"]["id"], 5)
        self.assertEqual(items["proj", "b"]["id"], 6)       # free when the import began
        self.assertEqual(items["proj", "c"]["id"], 7)
        self.assertNotIn(items["proj", "a"]["id"], (5, 6, 7))
        self.assertEqual(findings["proj", "n6"]["id"], 6)
        self.assertNotIn(findings["proj", "n5"]["id"], (5, 6, 7, 8))
        for ext_id, key in (("n5", "a"), ("n6", "b"), ("n7", "c")):
            self.assertEqual(findings["proj", ext_id]["work_item_id"], items["proj", key]["id"])
        self.assertIsNone(findings["proj", "n8"]["work_item_id"])

    def test_a_findings_item_is_found_where_the_store_held_it_under_another_id(self):
        self.restore(snap([item(40, "a")]))
        self.restore(snap([item(2, "a")], [finding(1, "n1", work_item_id=2)]))
        self.assertEqual(self.findings()["proj", "n1"]["work_item_id"], 40)

    def test_an_error_after_the_items_rolls_all_of_it_back(self):
        self.restore(snap([item(1, "a")]))
        before = self.whole()
        bad = snap([item(2, "b")], [finding(1, "n1"), finding(2, "n2", finding=None)],
                   [tomb(1, "a"), tomb(3, "c", "other")])
        with self.assertRaises(sqlite3.IntegrityError):
            state_db.import_snapshot(self.open(), bad, NOW, records_repo="proj",
                                     identity=state_db.repo_identity(str(self.prod)))
        self.assertEqual(self.whole(), before)

    def test_a_busy_store_is_exit_3_and_nothing_written(self):
        self.restore(snap([item(1, "a")]))
        before = self.whole()
        holder = self.open()
        holder.execute("BEGIN IMMEDIATE")
        self.put(snap([item(2, "b")]))
        with mock.patch.object(state_db, "BUSY_TIMEOUT_MS", 50):
            self.refused(self.state("import", str(self.prod)), "store_busy", rc=3)
        holder.execute("ROLLBACK")
        self.assertEqual(self.whole(), before)


class TestR4Order(VerbBase):
    def test_export_import_export_gives_the_same_bytes(self):
        doc = snap([item(3, "a", title="caf\u00e9 \u2028 \U0001f600 \"q\" \\ \t", owed=[]),
                    item(11, "b", "other", level=None, level_raw="S2 and S3", title=None,
                         owed=[{"done": True, "text": "\u00fc"}, {"done": False, "text": ""}])],
                   [finding(2, "n2", work_item_id=3), finding(9, "n1", "other", work_item_id=12),
                    finding(10, "n3", source_line=None)],
                   [tomb(12, "c"), tomb(20, "d", "third", closed_at="2025-12-01",
                                        done_date="2025-12-01")])
        c = self.open()     # the first store is filled by SQL, not by the code under test
        for name in ("proj", "other", "third"):     # three records names of one product
            with state_db._immediate(c):
                state_db._bind_name(c, name, state_db.repo_identity(str(self.prod)), False, NOW)
        for table, rows in (("work_items", doc["work_items"] + [
                dict(t, imported_at=EARLIER) for t in doc["closed_tombstones"]]),
                ("findings", doc["findings"])):
            for row in rows:
                vals = [json.dumps(v) if k == "owed" else v for k, v in row.items()]
                c.execute("INSERT INTO %s (%s) VALUES (%s)" % (
                    table, ", ".join(row), ", ".join("?" * len(row))), vals)
        self.ok(self.state("export", str(self.prod)))
        first = (self.prod / SNAP).read_bytes()
        self.assertEqual(json.loads(first.decode("utf-8")), as_v2(doc))
        second_db = self.tmp / "second" / "state.db"
        self.ok(self.state("import", str(self.prod), "--db", str(second_db)))
        (self.prod / SNAP).unlink()
        self.ok(self.state("export", str(self.prod), "--db", str(second_db)))
        self.assertEqual((self.prod / SNAP).read_bytes(), first)

    def test_a_nul_in_any_free_text_comes_back_as_it_was(self):
        cells = {"level": "S\x002", "from": "a\0plan", "base": "\0", "branch": "b\0",
                 "shape": "\0c", "ruling": "R\x001"}
        self.folder({"a": "# Row a: the\0item\n\n| item | value |\n|---|---|\n%s| done | |\n\n"
                          "## Owed\n- [ ] build\0it\n"
                          % "".join("| %s | %s |\n" % kv for kv in cells.items())})
        (self.prod / "NICE_TO_HAVE.md").write_text(
            NICE_HEAD.replace("One area", "One\0area")
            + "| n1 | S3 | to\0ol | a\0finding | no\0ne | re\0view |\n", encoding="utf-8")
        self.ok(self.work("import-rows", str(self.prod)))
        self.ok(self.state("export", str(self.prod)))
        first = (self.prod / SNAP).read_bytes()
        doc = json.loads(first.decode("utf-8"))
        self.assertEqual({c for c, v in doc["work_items"][0].items() if "\0" in str(v)} |
                         ({"owed"} if "\0" in doc["work_items"][0]["owed"][0]["text"] else set()),
                         {"title", "level_raw", "origin", "base", "branch", "shape", "ruling",
                          "owed"})
        self.assertEqual({c for c, v in doc["findings"][0].items() if "\0" in str(v)},
                         {"area", "section", "finding", "evidence", "origin"})
        second_db = self.tmp / "second" / "state.db"
        self.ok(self.state("import", str(self.prod), "--db", str(second_db)))
        self.ok(self.state("export", str(self.prod), "--db", str(second_db)))
        self.assertEqual((self.prod / SNAP).read_bytes(), first)

    def both_orders(self):
        """Either order's items by name and key with each closure, and its parked findings."""
        got = []
        for order in (("rows", "state"), ("state", "rows")):
            for path in self.tmp.glob("state.db*"):
                path.unlink()
            for step in order:
                self.ok(self.state("import", str(self.prod)) if step == "state" else
                        self.work("import-rows", str(self.prod)))
            got.append((
                {k: (r["status"], r["closed_at"], r["done_date"])
                 for k, r in self.items().items()},
                {k for k, r in self.findings().items() if r["status"] == "parked"}))
        self.assertEqual(got[0], got[1])
        return got[0]

    def test_import_and_import_rows_in_either_order_give_the_same_store(self):
        self.folder({"a-open": row_md("a-open"), "b-own-file": row_md("b-own-file", "2025-12-01"),
                     "c-store": row_md("c-store"), "e-snapshot": row_md("e-snapshot"),
                     "f-later": row_md("f-later"), "g-changed": row_md("g-changed"),
                     "h-gone-closed": row_md("h-gone-closed")}, ["n1", "n3"])
        self.ok(self.work("import-rows", str(self.prod), now=NOW - DAY))
        for key in ("c-store", "h-gone-closed"):
            self.ok(self.work("close", key, "--status", "landed", now=NOW - DAY / 2))
        self.ok(self.state("export", str(self.prod)))
        self.folder({"a-open": row_md("a-open"), "b-own-file": row_md("b-own-file", "2025-12-01"),
                     "c-store": row_md("c-store"), "d-absent": row_md("d-absent"),
                     "f-later": row_md("f-later", "2025-12-12 `abc`"),
                     "g-changed": row_md("g-changed", level="S1")}, ["n1", "n2"])
        items, parked = self.both_orders()
        self.assertEqual({k[1] for k, v in items.items() if v[0] == "open"},
                         {"a-open", "d-absent", "e-snapshot", "g-changed"})
        self.assertEqual({k[1]: v[0] for k, v in items.items() if v[0] != "open"},
                         {"b-own-file": "closed", "c-store": "landed", "f-later": "closed",
                          "h-gone-closed": "landed"})
        self.assertEqual(parked, {("proj", "n1"), ("proj", "n2"), ("proj", "n3")})

    def test_import_rows_after_a_restore_does_not_reopen_the_stores_closure(self):
        self.folder({"c-store": row_md("c-store")})
        self.restore(snap([], [], [tomb(1, "c-store", status="landed")]))
        self.ok(self.work("import-rows", str(self.prod)))
        got = self.items()["proj", "c-store"]
        self.assertEqual((got["status"], got["closed_at"], got["title"]),
                         ("landed", tomb(1, "x")["closed_at"], "the item c-store"))

    def test_a_done_cell_of_backticks_alone_keeps_the_stores_closure(self):
        for cell in ("``", "`"):
            with self.subTest(cell=cell):
                for path in self.tmp.glob("state.db*"):
                    path.unlink()
                self.folder({"c": row_md("c", cell)})
                self.ok(self.work("import-rows", str(self.prod), now=NOW - DAY))
                self.ok(self.work("close", "c", "--status", "landed", now=NOW - DAY / 2))
                closed = self.items()["proj", "c"]
                self.ok(self.state("export", str(self.prod)))
                # the row's file is edited, with no snapshot read
                self.folder({"c": row_md("c", cell, level="S1")})
                self.ok(self.work("import-rows", str(self.prod)))
                got = self.items()["proj", "c"]
                self.assertEqual((got["level"], got["status"], got["closed_at"]),
                                 ("S1", "landed", closed["closed_at"]))
                items, _ = self.both_orders()
                self.assertEqual(items["proj", "c"],
                                 ("landed", closed["closed_at"], closed["done_date"]))

    def test_a_second_import_changes_no_row(self):
        doc = snap([item(1, "a"), item(2, "b", "other")], [finding(1, "n1")], [tomb(3, "c")])
        self.restore(doc)
        before = self.whole()
        got = self.restore(doc, now=NOW + 3 * DAY)
        self.assertEqual(self.whole(), before)
        self.assertEqual(got["counts"], {
            "work_items_added": 0, "work_items_added_closed": 0, "work_items_closed": 0,
            "work_items_left": 3, "work_items_differ": 0,
            "findings_added": 0, "findings_left": 1, "findings_differ": 0})
        self.assertEqual(got["names_held"], [])


class TestR13Export(VerbBase):
    """`state export`: both lists from one moment, and one replace of the old file."""

    def filled(self):
        """A store with an open item and a closed one, and the file of an earlier export."""
        self.restore(snap([item(1, "a"), item(2, "b")], [finding(1, "n1")], [tomb(3, "c")]))
        self.ok(self.state("export", str(self.prod)))
        old = (self.prod / SNAP).read_bytes()
        self.ok(self.work("close", "b"))
        return old

    def test_an_item_closed_between_the_two_reads_is_in_one_list_alone(self):
        read = work_cli._closure_tombstones
        for before in (True, False):
            with self.subTest(closed="before the second read" if before else "after it"):
                for path in self.tmp.glob("state.db*"):
                    path.unlink()
                self.restore(snap([item(1, "a"), item(2, "b")]))

                def seam(*args):
                    if before:
                        self.ok(self.work("close", "a"))
                    got = read(*args)
                    if not before:
                        self.ok(self.work("close", "a"))
                    return got
                with mock.patch.object(work_cli, "_closure_tombstones", side_effect=seam) as spy:
                    self.ok(self.state("export", str(self.prod)))
                self.assertEqual(spy.call_count, 1)
                doc = json.loads((self.prod / SNAP).read_text(encoding="utf-8"))
                self.assertEqual([r["key"] for name in ("work_items", "closed_tombstones")
                                  for r in doc[name]].count("a"), 1)
                self.ok(self.state("import", str(self.prod), "--db",
                                   str(self.tmp / ("z%d" % before) / "state.db")))

    def test_a_failure_while_it_is_rendered_leaves_the_old_file(self):
        old, dumps = self.filled(), json.dumps

        def render(doc, **kw):
            if "closed_tombstones" in doc:
                raise MemoryError
            return dumps(doc, **kw)
        with mock.patch.object(work_cli.json, "dumps", side_effect=render):
            with self.assertRaises(MemoryError):
                self.state("export", str(self.prod))
        self.assertEqual((self.prod / SNAP).read_bytes(), old)

    def test_a_failure_while_it_is_written_leaves_the_old_file(self):
        old, replace, onto = self.filled(), os.replace, []

        def fail(src, dst):     # the disk is full at the replace that tells the closures
            if os.path.realpath(dst) == os.path.realpath(str(self.prod / SNAP)):
                onto.append(json.loads(Path(src).read_text(encoding="utf-8")))
                if "closed_tombstones" in onto[-1]:
                    raise OSError(28, "No space left on device", dst)
            return replace(src, dst)
        with mock.patch.object(os, "replace", side_effect=fail):
            self.refused(self.state("export", str(self.prod)), "export_target_invalid")
        self.assertEqual((self.prod / SNAP).read_bytes(), old)
        self.assertEqual(len(onto), 1)      # the old file is replaced once
        self.assertEqual(os.listdir(str(self.prod / "state")), ["snapshot-open.json"])


class TestR5Names(VerbBase):
    def test_the_product_repositorys_name_is_bound_and_any_other_is_held(self):
        doc = self.restore(snap([item(1, "a"), item(2, "b", "other")], [finding(1, "n1", "third")],
                                [tomb(3, "c", "fourth")]))
        names = self.names()
        self.assertEqual(names["proj"], (s2.ident(self.prod), None, None))
        self.assertEqual(doc["names_held"], ["fourth", "other", "third"])
        for name in doc["names_held"]:
            identity, held, detail = names[name]
            self.assertEqual((identity, held), (None, "unknown"))
            self.assertIn("snapshot", detail)
            self.assertNotIn(str(self.tmp), detail)
        self.assertEqual(self.table("import_runs"), [])
        self.assertEqual(len(self.table("repositories")), 1)
        # a held name is bound by `import-rows --records-repo` alone
        other = self.tmp / "other"
        other.mkdir()
        message = self.refused(self.work("import-rows", str(other)), "records_repo_taken")
        self.assertIn("snapshot", message)
        self.ok(self.work("import-rows", str(other), "--records-repo=other"))
        self.assertEqual(self.names()["other"][0], s2.ident(other))

    def test_a_name_with_a_record_keeps_it(self):
        other = self.tmp / "other"
        other.mkdir()
        self.ok(self.work("import-rows", str(other)))
        self.assertEqual(self.restore(snap([item(1, "b", "other")]))["names_held"], [])
        self.assertEqual(self.names(), {"other": (s2.ident(other), None, None)})

    def test_the_flag_names_the_product_repositorys_records(self):
        doc = self.restore(snap([item(1, "a", "renamed"), item(2, "b")]),
                           "--records-repo", "renamed")
        self.assertEqual(self.names()["renamed"][0], s2.ident(self.prod))
        self.assertEqual(doc["names_held"], ["proj"])

    def test_a_name_bound_elsewhere_is_refused_and_nothing_written(self):
        twin = self.tmp / "twin" / "proj"
        twin.mkdir(parents=True)
        self.ok(self.work("import-rows", str(twin)))
        before = self.whole()
        self.put(snap([item(1, "a"), item(2, "b", "other")]))
        for flag in ([], ["--records-repo", "proj"]):
            got = self.state("import", str(self.prod), *flag)
            message = self.refused(got, "records_repo_taken")
            self.assertIn(str(twin), message)
            self.assertEqual(got[1]["error"]["bound_to"], s2.ident(twin))
            self.assertIn("state import", got[1]["error"]["remedy"])
        self.assertEqual(self.whole(), before)

    def test_a_held_name_is_claimed_by_the_flag_alone(self):
        doc = snap([item(1, "a", "held-name")])
        self.restore(doc)
        before = self.whole()
        self.prod = self.tmp / "held-name"
        self.prod.mkdir()
        self.put(doc)
        got = self.state("import", str(self.prod))
        self.refused(got, "records_repo_taken")
        self.assertEqual(got[1]["error"]["held"], "unknown")
        self.assertEqual(self.whole(), before)
        self.ok(self.state("import", str(self.prod), "--records-repo", "held-name"))
        self.assertEqual(self.names()["held-name"][0], s2.ident(self.prod))

    def test_git_is_asked_only_where_the_snapshot_uses_the_name(self):
        env = dict(self.env, PATH=str(self.home))
        self.put(snap([item(1, "a")]))
        self.refused(self.state("import", str(self.prod), env=env), "repo_unreadable")
        self.assertFalse(self.db.exists())
        self.restore(snap([item(1, "a", "other")]), env=env)
        self.assertEqual(sorted(self.names()), ["other"])


class TestR6Readers(VerbBase):
    def test_every_reader_holds_on_a_restored_store(self):
        self.restore(snap([item(1, "a"), item(2, "b", "other", title=None)],
                          [finding(1, "n1"), finding(2, "n2", "other")], [tomb(3, "c", "other")]))
        for json_mode in (True, False):
            for argv in (["list"], ["list", "--all"], ["status", "--all"], ["show", "c"],
                         ["show", "b"]):
                self.ok(self.work(*argv, json_mode=json_mode))
            for argv in (["list"], ["list", "--all"]):
                self.ok(self.run_verb(work_cli.run_findings, argv, json_mode=json_mode))
            self.ok(self.state("export", str(self.prod), json_mode=json_mode))
        self.ok(self.work("close", "b", "--repo", "other"))
        self.ok(self.run_verb(work_cli.run_findings,
                              ["level", "n2", "S2", "--reason", "seen", "--reproducer", "run it"]))

    def test_each_name_the_import_wrote_is_searchable(self):
        self.restore(snap([item(1, "a", title="zebra"), item(2, "b", "other", title="zebra")],
                          [finding(1, "n1", "other", finding="zebra")], [tomb(3, "ccc", "third")]))
        for name, query, hits in (("proj", "zebra", ["a"]), ("other", "zebra", ["b", "n1"]),
                                  ("third", "ccc", ["ccc"])):
            out = io.StringIO()
            rc = search_cli.run_search([query, "--repo", str(self.prod), "--records-repo", name,
                                        "--json"], out=out, err=io.StringIO(), env=self.env)
            self.assertEqual(rc, 0, out.getvalue())
            doc = json.loads(out.getvalue())
            self.assertEqual(sorted(h["id"] for h in doc["hits"]), hits)

    def test_the_index_is_refreshed_for_the_names_written_and_a_lock_there_is_no_refusal(self):
        self.restore(snap([item(1, "a")]))
        self.put(snap([item(1, "a"), item(2, "b", "other")]))
        busy = sqlite3.OperationalError("database is locked")
        with mock.patch.object(search_cli, "index_store", side_effect=busy) as index:
            doc = self.ok(self.state("import", str(self.prod)))
        self.assertEqual([c[1] for c in index.call_args_list], [{"records_repo": "other"}])
        self.assertIn("not refreshed", doc["search_index"])
        self.assertIn(("other", "b"), self.items())
        self.put(snap([], [], [tomb(1, "a")]))      # a name with an item only closed
        with mock.patch.object(search_cli, "index_store") as index:
            self.ok(self.state("import", str(self.prod)))
        self.assertEqual([c[1] for c in index.call_args_list], [{"records_repo": "proj"}])


class TestR1Verb(VerbBase):
    def test_the_json_and_the_reading_name_the_file_and_what_was_done(self):
        path = self.put(snap([item(1, "a"), item(2, "b", "other")], [finding(1, "n1")],
                             [tomb(3, "c")]))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        doc = self.ok(self.state("import"))     # no folder given: the current one
        self.assertEqual((doc["schema"], doc["ok"]), ("agentik.state.import/1", True))
        self.assertEqual((doc["path"], doc["sha256"]), (str(path), digest))
        self.assertEqual((doc["names_held"], doc["tombstones"]), (["other"], True))
        self.assertNotIn("search_index", doc)
        self.db.unlink()
        text = self.state("import", str(self.prod), json_mode=False)
        self.assertEqual(text[0], 0, text[2])
        for word in (str(path), digest, "other", "work_items_added", "findings_added",
                     "work_items_closed", "work_items_left", "tombstones"):
            self.assertIn(word, text[2])

    def test_a_file_without_tombstones_says_so(self):
        self.assertIs(self.restore(snap([item(1, "a")], tombs=None))["tombstones"], False)
        self.assertIs(self.restore(snap([item(1, "a")], tombs=[]))["tombstones"], True)
        self.put(snap([item(1, "a")], tombs=None))
        self.assertIn("none in this file", self.state("import", json_mode=False)[2])

    def test_the_store_is_made_where_there_is_none(self):
        self.put(snap([item(1, "a")]))
        db = self.tmp / "new" / "folder" / "state.db"
        self.ok(self.state("import", str(self.prod), "--db", str(db)))
        self.assertTrue(db.is_file())
        self.assertFalse(self.db.exists())

    def test_the_usage_names_each_verb(self):
        self.assertIn("export, import, backup or migrate", self.refused(self.state(), "usage"))


if __name__ == "__main__":
    unittest.main()
