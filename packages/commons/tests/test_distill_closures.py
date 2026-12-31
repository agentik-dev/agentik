"""`agentik milestone distill` and `agentik state export` write one snapshot: the closures, those
only the standing file tells included, and the size bound; `agentik state import` names each
item and finding that differs from the store's.

Every store, `HOME` and folder lives in a temporary folder; fixtures use made-up names. Python
3.9 floor, standard library alone.
"""
import json
import os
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
item, finding, tomb, snap, data_of = si.item, si.finding, si.tomb, si.snap, si.data_of


def stamped(days):
    """A tombstone's two stamps, `days` before NOW."""
    at = state_db.iso(NOW - days * DAY)
    return {"closed_at": at, "done_date": at[:10]}


class ClosuresBase(si.VerbBase):
    def distill(self, root=None, **kw):
        """`distill_milestone` at NOW, over the store the verbs use."""
        conn = state_db.open(str(self.db), create=True)
        try:
            with mock.patch.object(time, "time", return_value=NOW):
                return distill.distill_milestone(conn, str(root or self.prod), 4, **kw)
        finally:
            conn.close()

    def by_distill(self):
        self.distill()

    def by_export(self):
        self.ok(self.state("export", str(self.prod)))

    def writers(self):
        return (("distill", self.by_distill), ("export", self.by_export))

    def new_store(self):
        for path in self.tmp.glob("state.db*"):
            path.unlink()

    def doc(self, root=None):
        return json.loads(((root or self.prod) / SNAP).read_text(encoding="utf-8"))

    def closed(self, doc=None):
        return {t["key"]: t for t in (doc or self.doc())["closed_tombstones"]}

    def files(self, root=None):
        """Each file below `root`, by its path: its bytes."""
        root = root or self.prod
        return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class TestR1OneWriter(ClosuresBase):
    """R1: one function gives the bytes of both verbs, closures included."""

    def test_a_closed_item_distilled_and_restored_into_an_empty_store_stays_closed(self):
        for name, write in self.writers():
            with self.subTest(writer=name):
                self.new_store()
                self.folder({"a": si.row_md("a"), "b": si.row_md("b")})
                self.ok(self.work("import-rows", str(self.prod)))
                self.ok(self.work("close", "b"))
                write()
                self.new_store()
                self.ok(self.state("import", str(self.prod)))
                self.assertEqual(self.items()[("proj", "b")]["status"], "closed")
                self.ok(self.work("import-rows", str(self.prod)))
                self.assertEqual({k[1]: r["status"] for k, r in self.items().items()},
                                 {"a": "open", "b": "closed"})

    def test_a_closed_finding_distilled_and_restored_is_not_parked_again(self):
        for name, write in self.writers():
            with self.subTest(writer=name):
                self.new_store()
                self.restore(snap([item(1, "a")], [finding(1, "n1", work_item_id=2),
                                                   finding(2, "n2", work_item_id=2)],
                                  [tomb(2, "b")]))
                conn = self.raw()
                conn.execute("UPDATE findings SET status = 'closed' WHERE ext_id = 'n1'")
                conn.commit()
                write()
                self.new_store()
                self.ok(self.state("import", str(self.prod)))
                # snapshot/2 carries the finding's closure (W13): held closed, not parked
                self.assertEqual(sorted(self.findings()), [("proj", "n1"), ("proj", "n2")])
                self.assertEqual(self.findings()[("proj", "n1")]["status"], "closed")
                # its item is a closed one, which the closures alone carry
                self.assertEqual(self.findings()[("proj", "n2")]["work_item_id"],
                                 self.items()[("proj", "b")]["id"])

    def test_a_closure_only_the_standing_snapshot_holds_is_carried(self):
        for name, write in self.writers():
            with self.subTest(writer=name):
                self.new_store()
                self.restore(snap([item(1, "a")]))
                self.put(snap([item(1, "a")], tombs=[tomb(7, "gone", status="landed")]))
                write()
                self.assertEqual(self.doc()["closed_tombstones"],
                                 [tomb(7, "gone", status="landed")])
                first = (self.prod / SNAP).read_bytes()
                write()
                self.assertEqual((self.prod / SNAP).read_bytes(), first)
                self.new_store()
                self.ok(self.state("import", str(self.prod)))
                self.assertEqual(self.items()[("proj", "gone")]["status"], "landed")

    def test_what_the_store_says_of_an_item_goes_before_the_standing_closure(self):
        for name, write in self.writers():
            with self.subTest(writer=name):
                self.new_store()
                self.restore(snap([item(1, "a")], tombs=[tomb(2, "b", **stamped(3))]))
                self.put(snap(tombs=[tomb(1, "a"), tomb(2, "b", status="dropped", **stamped(9))]))
                write()
                doc = self.doc()
                self.assertEqual([r["key"] for r in doc["work_items"]], ["a"])
                self.assertEqual(doc["closed_tombstones"], [tomb(2, "b", **stamped(3))])
        # R7: the store's status where its own closure has no stamp, or one past the window
        for name, write in self.writers():
            with self.subTest(writer=name, stamp="none or aged"):
                self.new_store()
                self.restore(snap(tombs=[
                    tomb(2, "k", status="landed", closed_at=None, done_date=None),
                    tomb(3, "m", status="landed", **stamped(95))]))
                self.put(snap(tombs=[tomb(2, "k", status="dropped", **stamped(9)),
                                     tomb(3, "m", status="dropped", **stamped(8))]))
                write()
                self.assertEqual(self.doc()["closed_tombstones"], [
                    tomb(2, "k", status="landed", **stamped(9)),
                    tomb(3, "m", status="landed", **stamped(8))])
                self.new_store()
                self.ok(self.state("import", str(self.prod)))
                self.assertEqual({k[1]: r["status"] for k, r in self.items().items()},
                                 {"k": "landed", "m": "landed"})

    def test_a_carried_closure_ages_as_the_stores_do(self):
        for name, write in self.writers():
            with self.subTest(writer=name):
                self.new_store()
                self.restore(snap([item(1, "a")]))
                self.put(snap(tombs=[tomb(5, "old", **stamped(95)), tomb(6, "new", **stamped(85))]))
                write()
                self.assertEqual(list(self.closed()), ["new"])

    def test_a_closure_without_a_stamp_in_the_store_is_taken_from_the_standing_file(self):
        for name, write in self.writers():
            with self.subTest(writer=name):
                self.new_store()
                self.restore(snap(tombs=[tomb(4, "b", closed_at=None, done_date=None)]))
                self.put(snap(tombs=[tomb(9, "b")]))
                write()
                self.assertEqual(self.doc()["closed_tombstones"], [tomb(4, "b")])
        for name, write in self.writers():
            with self.subTest(writer=name, status="the store's"):
                self.new_store()
                self.restore(snap(tombs=[tomb(4, "b", status="landed", closed_at=None,
                                              done_date=None)]))
                self.put(snap(tombs=[tomb(9, "b", status="dropped")]))
                write()
                self.assertEqual(self.doc()["closed_tombstones"], [tomb(4, "b", status="landed")])

    def test_a_carried_closure_of_an_item_the_store_holds_closed_ages_too(self):
        for name, write in self.writers():
            with self.subTest(writer=name):
                self.new_store()
                self.restore(snap([item(1, "a")], tombs=[
                    tomb(2, "k", closed_at=None, done_date=None),
                    tomb(3, "m", **stamped(95))]))
                self.put(snap(tombs=[tomb(2, "k", **stamped(95)), tomb(3, "m", **stamped(91))]))
                write()
                self.assertEqual(self.closed(), {})

    def test_own_and_carried_closures_are_written_in_id_order(self):
        for name, write in self.writers():
            with self.subTest(writer=name):
                self.new_store()
                self.restore(snap([item(1, "a")], tombs=[tomb(2, "own"), tomb(9, "later")]))
                self.put(snap(tombs=[tomb(5, "far"), tomb(7, "k")]))
                write()
                self.assertEqual([(t["id"], t["key"]) for t in self.doc()["closed_tombstones"]],
                                 [(2, "own"), (5, "far"), (7, "k"), (9, "later")])

    def test_a_carried_closure_takes_no_id_of_the_stores(self):
        # id 2 is an aged closure's, which the file leaves out and a parked finding names
        for name, write in self.writers():
            with self.subTest(writer=name):
                self.new_store()
                self.restore(snap([item(1, "a"), item(4, "d")], [finding(1, "n1", work_item_id=2)],
                                  [tomb(2, "aged", **stamped(95))]))
                self.put(snap(tombs=[tomb(1, "x"), tomb(2, "y"), tomb(3, "z")]))
                write()
                self.assertEqual({k: t["id"] for k, t in self.closed().items()},
                                 {"z": 3, "x": 5, "y": 6})
                self.assertEqual([t["id"] for t in self.doc()["closed_tombstones"]], [3, 5, 6])
                first = (self.prod / SNAP).read_bytes()
                write()
                self.assertEqual((self.prod / SNAP).read_bytes(), first)
                self.new_store()
                self.ok(self.state("import", str(self.prod)))
                self.assertIsNone(self.findings()[("proj", "n1")]["work_item_id"])

    def test_distill_gives_the_bytes_export_gives(self):
        self.restore(snap([item(1, "a"), item(2, "b")], [finding(1, "n1")], [tomb(3, "c")]))
        self.ok(self.work("close", "b"))
        standing = data_of(snap([item(1, "a")], tombs=[tomb(3, "x"), tomb(8, "y")]))
        out = self.tmp / "out"
        for at, had in ((None, None), (None, standing), (out, None), (out, standing)):
            with self.subTest(out_dir=at is not None, standing=had is not None):
                got = []
                for verb in ("export", "distill"):
                    # an export writes in the product repository alone
                    root = self.prod if verb == "export" else at or self.prod
                    (root / SNAP).parent.mkdir(parents=True, exist_ok=True)
                    if had is None:
                        (root / SNAP).unlink() if (root / SNAP).exists() else None
                    else:
                        (root / SNAP).write_bytes(had)
                    if verb == "export":
                        self.ok(self.state("export", str(root)))
                    else:
                        self.distill(out_dir=at)
                    got.append((root / SNAP).read_bytes())
                self.assertEqual(got[0], got[1])
                self.assertEqual("y" in self.closed(json.loads(got[1].decode("utf-8"))),
                                 had is not None)

    def test_a_standing_file_that_cannot_be_read_is_replaced_and_said(self):
        self.restore(snap([item(1, "a")], tombs=[tomb(2, "b")]))
        self.put(b"<<<<<<< an unmerged file")
        why = self.distill()["standing_snapshot"]
        self.assertIn("not JSON", why)
        self.assertEqual(list(self.closed()), ["b"])
        self.assertNotIn("standing_snapshot", self.distill())
        self.put(b"<<<<<<< an unmerged file")
        self.assertEqual(self.ok(self.state("export", str(self.prod)))["standing_snapshot"], why)
        self.assertNotIn("standing_snapshot", self.ok(self.state("export", str(self.prod))))
        self.put(b"<<<<<<< an unmerged file")
        self.assertIn("not JSON", self.state("export", str(self.prod), json_mode=False)[2])

    def test_distills_three_files_tell_one_moment(self):
        self.restore(snap([item(1, "a"), item(2, "b")]))
        read = work_cli._closure_tombstones

        def seam(*args):
            self.ok(self.work("close", "a"))
            return read(*args)
        with mock.patch.object(work_cli, "_closure_tombstones", side_effect=seam) as spy:
            self.distill()
        self.assertEqual(spy.call_count, 1)
        self.assertEqual([r["key"] for r in self.doc()["work_items"]], ["a", "b"])
        self.assertEqual(self.closed(), {})
        self.assertIn("Open work items: 2", (self.prod / "STATE.md").read_text(encoding="utf-8"))

    def test_distill_reads_within_the_callers_transaction_and_leaves_it_open(self):
        self.restore(snap([item(1, "a")]))
        conn = self.open()
        with mock.patch.object(time, "time", return_value=NOW):
            conn.execute("BEGIN IMMEDIATE")
            distill.distill_milestone(conn, str(self.prod), 4)
            self.assertTrue(conn.in_transaction)
            conn.execute("ROLLBACK")
            distill.distill_milestone(conn, str(self.prod), 4)
            self.assertFalse(conn.in_transaction)
            with mock.patch.object(state_db, "MAX_SNAPSHOT_BYTES", 1):
                with self.assertRaises(state_db.StateError):
                    distill.distill_milestone(conn, str(self.prod), 4)
            self.assertFalse(conn.in_transaction)


class TestR2Bound(ClosuresBase):
    """R2: past the bound, nothing is written; the files that stood there stand."""

    def test_past_the_bound_both_refuse_and_every_file_stands(self):
        self.restore(snap([item(1, "a")], tombs=[tomb(2, "b")]))
        self.distill()
        size = len((self.prod / SNAP).read_bytes())
        self.assertEqual(sorted(self.files()),
                         ["DELTA-m4.md", "STATE.md", "state/snapshot-open.json"])
        self.put(b"the older snapshot")
        for name in ("STATE.md", "DELTA-m4.md"):
            (self.prod / name).write_bytes(b"older " + name.encode())
        before, empty = self.files(), self.tmp / "empty"
        why = ("the snapshot is %d bytes, over the %d that `agentik state import` reads; nothing "
               "written" % (size, size - 1))
        with mock.patch.object(state_db, "MAX_SNAPSHOT_BYTES", size - 1):
            with self.assertRaises(state_db.StateError) as got:
                self.distill()
            self.assertEqual((got.exception.code, str(got.exception)), ("snapshot_too_large", why))
            self.assertEqual(self.files(), before)
            self.assertEqual(self.refused(self.state("export", str(self.prod)),
                                          "snapshot_too_large"), "refused: " + why)
            self.assertEqual(self.files(), before)
            with self.assertRaises(state_db.StateError):
                self.distill(out_dir=str(empty))
            self.assertFalse(empty.exists())
        with mock.patch.object(state_db, "MAX_SNAPSHOT_BYTES", size):
            self.distill()
        self.assertEqual(len((self.prod / SNAP).read_bytes()), size)

    def test_the_carried_closures_count_toward_the_bound(self):
        self.restore(snap([item(1, "a")]))
        self.distill()
        size = len((self.prod / SNAP).read_bytes())
        self.put(snap(tombs=[tomb(7, "gone")]))
        before = self.files()
        with mock.patch.object(state_db, "MAX_SNAPSHOT_BYTES", size):
            with self.assertRaises(state_db.StateError):
                self.distill()
            self.refused(self.state("export", str(self.prod)), "snapshot_too_large")
        self.assertEqual(self.files(), before)


class TestR3Names(ClosuresBase):
    """R3: each item or finding that differs is named, with the side that was kept."""

    def test_two_items_and_a_finding_that_differ_are_named(self):
        self.restore(snap([item(1, "a"), item(2, "b"), item(5, "same")],
                          [finding(1, "n1"), finding(2, "n2")], [tomb(3, "c", "other")]))
        self.put(snap([item(1, "a", title="another title"), item(2, "b"), item(5, "same")],
                      [finding(1, "n1"), finding(2, "n2", evidence="more")],
                      [tomb(3, "c", "other", status="dropped")]))
        doc = self.ok(self.state("import", str(self.prod)))
        self.assertEqual(doc["differ"], [
            {"kind": "work_item", "records_repo": "proj", "key": "a", "kept": "store"},
            {"kind": "work_item", "records_repo": "other", "key": "c", "kept": "store"},
            {"kind": "finding", "records_repo": "proj", "key": "n2", "kept": "store"}])
        self.assertEqual((doc["counts"]["work_items_differ"], doc["counts"]["findings_differ"]),
                         (2, 1))
        self.assertEqual(self.items()[("proj", "a")]["title"], "the item a")
        rc, _, text = self.state("import", str(self.prod), json_mode=False)
        self.assertEqual(rc, 0, text)
        for words in ("work item a of proj: the store's kept",
                      "work item c of other: the store's kept",
                      "finding n2 of proj: the store's kept"):
            self.assertIn(words, text)
        self.assertEqual(text.count("the store's kept"), 3)
        self.assertNotIn("more", text)

    def test_export_then_import_in_one_store_names_none(self):
        # review 1's B1: b closed with no stamp, e closed past the window; the file tells both
        for name, write in self.writers():
            with self.subTest(writer=name):
                self.new_store()
                self.restore(snap([item(1, "a")], tombs=[
                    tomb(2, "b", closed_at=None, done_date=None), tomb(6, "e", **stamped(95))]))
                self.put(snap(tombs=[tomb(9, "b"), tomb(4, "e", **stamped(5))]))
                write()
                self.assertEqual(sorted(self.closed()), ["b", "e"])
                doc = self.ok(self.state("import", str(self.prod)))
                self.assertEqual(doc["differ"], [])
                self.assertEqual(doc["counts"]["work_items_differ"], 0)
        # a true difference counts as at the base: a status, or a stamp of a closure in the window
        self.new_store()
        self.restore(snap(tombs=[tomb(2, "b", closed_at=None, done_date=None),
                                 tomb(3, "c", **stamped(3))]))
        self.put(snap(tombs=[tomb(2, "b", status="dropped"), tomb(3, "c", **stamped(9))]))
        doc = self.ok(self.state("import", str(self.prod)))
        self.assertEqual([d["key"] for d in doc["differ"]], ["b", "c"])
        self.assertEqual(doc["counts"]["work_items_differ"], 2)

    def test_none_that_differs_names_none(self):
        self.restore(snap([item(1, "a")]))
        self.assertEqual(self.ok(self.state("import", str(self.prod)))["differ"], [])
        self.assertNotIn("kept", self.state("import", str(self.prod), json_mode=False)[2])

    def test_the_screen_names_twenty_and_counts_the_rest(self):
        def rows(**over):
            return snap([item(n, "k%02d" % n, **over) for n in range(1, 16)],
                        [finding(n, "n%02d" % n, **({"area": "x"} if over else {}))
                         for n in range(1, 11)])
        self.restore(rows())
        self.put(rows(title="another"))
        self.assertEqual([d["key"] for d in self.ok(self.state("import", str(self.prod)))["differ"]],
                         ["k%02d" % n for n in range(1, 16)] + ["n%02d" % n for n in range(1, 11)])
        text = self.state("import", str(self.prod), json_mode=False)[2]
        self.assertEqual(text.count("the store's kept"), 20)
        self.assertIn("n05 of proj", text)
        self.assertNotIn("n06 of proj", text)
        self.assertIn("5 more, 25 in all", text)

    def test_a_control_character_in_a_name_is_shown_escaped(self):
        key, repo = "a\x1b[31m\nb\x85\u202ec", "odd\x07repo"
        shown, shown_repo = "a\\x1b[31m\\nb\\x85\\u202ec", "odd\\x07repo"
        self.restore(snap([item(1, key, repo)]))
        self.put(snap([item(1, key, repo, title="another")]))
        doc = self.ok(self.state("import", str(self.prod)))
        self.assertEqual([(d["records_repo"], d["key"]) for d in doc["differ"]],
                         [(shown_repo, shown)])
        text = self.state("import", str(self.prod), json_mode=False)[2]
        self.assertIn("work item %s of %s: the store's kept" % (shown, shown_repo),
                      " ".join(text.split()))      # the screen wraps the line


if __name__ == "__main__":
    unittest.main()
