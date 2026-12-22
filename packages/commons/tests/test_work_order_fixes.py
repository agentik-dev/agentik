"""The build-order import after its two reads: a second import over a store that holds a first.

Each class names the acceptance line it proves (X1 to X9). The fixture is
`test_work_order_import`'s: 14 build-order rows and 14 row folders, every name made up, in a
temporary folder. Python 3.9 floor, standard library alone.
"""
import io
import json
import os
import re
import subprocess
import sys
import unittest
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import test_work_order_import as first  # noqa: E402  (its fixture)
from agentik_core import source_ids  # noqa: E402
from test_product_scope import version_2  # noqa: E402  (a store by version 2's statements)

state_db, work_cli = first.state_db, first.work_cli
NOW, DAY, ROWS, row_md = first.NOW, first.DAY, first.ROWS, first.row_md
FIRST_LINE = 11                 # HANDOFF.md's line of the first row
NICE_HEAD = "".join(first.NICE.splitlines(True)[:6])


def without(*numbers):
    return [r for r in ROWS if r[0] not in numbers]


def changed(number, **cells):
    """ROWS with the cells of one row changed, by name."""
    names = ("number", "item", "level", "repo", "where", "state")
    return [tuple(cells.get(n, c) for n, c in zip(names, r)) if r[0] == number else r
            for r in ROWS]


class Fixture(first.Fixture):
    def row(self, key, **kw):
        folder = self.root / "history" / "rows" / key
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "row.md").write_text(row_md(key, **kw))

    def done(self, *lines):
        path = self.root / "history" / "handoff-done.md"
        path.write_text(first.DONE_LINES + "".join(ln + "\n" for ln in lines))

    def nice(self, *lines):
        (self.root / "NICE_TO_HAVE.md").write_text(NICE_HEAD + "".join(x + "\n" for x in lines))

    def file_away(self):
        """What the cutover does: HANDOFF.md moves under history/."""
        (self.root / "HANDOFF.md").rename(self.root / "history" / "HANDOFF.md")

    def checked(self, now=NOW):
        """One import with the check of the sources, as the verb runs it."""
        c = self.open()
        try:
            return state_db.import_hq(c, str(self.root), now, identity=self.ident,
                                      check=source_ids.Check(str(self.root)))
        finally:
            c.close()

    def told(self, like=""):
        """(path, kind, detail) of each issue of the newest run whose kind holds `like`."""
        return [r for r in self.raw().execute(
            "SELECT path, kind, detail FROM import_issues WHERE run_id = "
            "(SELECT max(id) FROM import_runs) ORDER BY id") if like in r[1]]

    def facts(self, key):
        it = self.items()[key]
        return tuple(it[c] for c in ("status", "number", "position", "level", "parent_number",
                                     "landed_sha"))


class TestX1Dates(Fixture):
    BAD = ("2025-02-30", "2025-11-31", "0000-00-00", "1234-56-78", "2025-13-45", "0000-01-01")

    def test_x1_an_impossible_date_is_no_date_and_one_issue(self):
        self.nice(*["| n%d | S%d | tool | a finding | none | review 2, %s |" % (i, 3 + i % 2, day)
                    for i, day in enumerate(self.BAD, 1)])
        rc, out, err = self.work("import-rows", str(self.root))
        self.assertEqual(rc, 0, err)
        got = self.raw().execute("SELECT ext_id, parked_at, expires_at, status, origin "
                                 "FROM findings ORDER BY ext_id").fetchall()
        self.assertEqual(got, [("n%d" % i, None, None, "parked", "review 2, " + day)
                               for i, day in enumerate(self.BAD, 1)])
        issues = self.told("nice")
        self.assertEqual([p for p, _k, _d in issues],
                         ["NICE_TO_HAVE.md:%d" % (6 + i) for i in range(1, 7)])
        for (_p, _k, detail), (i, day) in zip(issues, enumerate(self.BAD, 1)):
            self.assertIn("n%d" % i, detail)
            self.assertIn(day, detail)

    def test_x1_the_first_date_of_a_cell_is_the_findings(self):
        self.nice("| n1 | S4 | tool | two | none | review 2025-11-02, again 2025-11-20 |",
                  "| n2 | S4 | tool | a bad one first | none | 2025-02-30, then 2025-11-05 |")
        self.checked()
        self.assertEqual(self.raw().execute("SELECT ext_id, parked_at FROM findings ORDER BY 1")
                         .fetchall(), [("n1", "2025-11-02T00:00:00Z"),
                                       ("n2", "2025-11-05T00:00:00Z")])
        self.assertEqual([p for p, _k, _d in self.told("nice")], ["NICE_TO_HAVE.md:8"])


class TestX2SecondImport(Fixture):
    def cases(self):
        """name: (the change after the first import, {key: facts after the second}, the count of
        issues about a number another row took). Facts are status, number, position, level,
        parent and sha."""
        def gone_and_changed():
            self.file_away()
            self.row("eps", level="S3", extra="| ruling | a word |\n")
            self.row("child5", origin="HANDOFF row 9", extra="| ruling | a word |\n")

        def left_and_changed():
            self.write_handoff(without(9))
            self.row("eps", level="S3", extra="| ruling | a word |\n")

        def left_with_line():
            self.write_handoff(without(10, 3))
            self.done("- 10 handoff-10: ten, done 2025-11-01 abcdef7",
                      "3 alpha: the item, done 2025-11-02 abcdef8")

        def got_its_folder():
            self.row("ten")
            self.write_handoff(changed(10, where="`history/rows/ten/row.md`"))

        def got_and_lost_its_folder():
            got_its_folder()
            self.checked(NOW + 60)
            self.write_handoff(ROWS)

        def number_to_a_loose_row():
            self.write_handoff(changed(3, item="another", where="-"))

        def number_to_a_folder():
            self.write_handoff(changed(3, where="history/rows/child4/row.md"))

        def named_by_the_file():
            self.write_handoff(ROWS + [(21, "a child", "S1", "tool",
                                        "history/rows/child1/row.md", "open")])

        def close(*keys):
            def verb():
                for key in keys:
                    rc, _out, err = self.work("close", key)
                    self.assertEqual(rc, 0, err)
            return verb

        def closed_and_filed_away():
            close("alpha")()
            self.file_away()

        alpha, ten = ("open", 3, 2, "S2", None, None), ("open", 10, 6, "S2", None, None)
        return {
            "HANDOFF.md gone": (self.file_away, {
                "eps": ("open", 9, 1, "S1", None, None), "alpha": alpha, "handoff-10": ten,
                "child1": ("open", None, None, "S2", 3, None),
                "child2": ("open", None, None, "S1", 7, None),
                "child5": ("open", None, None, "S2", 9, None)}, 0),
            "HANDOFF.md gone, then a row.md changed": (gone_and_changed, {
                "eps": ("open", 9, 1, "S1", None, None),
                "child5": ("open", None, None, "S2", 9, None)}, 0),
            "a joined row left, its row.md changed": (left_and_changed, {
                "eps": ("open", 9, None, "S1", None, None), "alpha": alpha[:2] + (1,) + alpha[3:]},
                0),
            "a row left with its done line": (left_with_line, {
                "handoff-10": ("closed", 10, None, "S2", None, "abcdef7"),
                "alpha": ("closed", 3, None, "S2", None, "abcdef8"),
                "kid10": ("open", None, None, "S2", None, None),
                "child1": ("open", None, None, "S2", None, None)}, 0),
            "a row left without a line": (lambda: self.write_handoff(without(10, 3)), {
                "handoff-10": ("open", 10, None, "S2", None, None),
                "alpha": ("open", 3, None, "S2", None, None),
                "kid10": ("open", None, None, "S2", 10, None)}, 0),
            "a loose row got its folder": (got_its_folder, {
                "handoff-10": ("withdrawn", 10, None, "S2", None, None), "ten": ten,
                "kid10": ("open", None, None, "S2", 10, None)}, 0),
            "and lost it again": (got_and_lost_its_folder, {
                "handoff-10": ten, "ten": ("open", None, None, "S2", None, None)}, 1),
            "a number moved to a loose row": (number_to_a_loose_row, {
                "alpha": ("open", None, None, "S2", None, None), "handoff-3": alpha,
                "child1": ("open", None, None, "S2", 3, None)}, 1),
            "a number moved to a folder": (number_to_a_folder, {
                "alpha": ("open", None, None, "S2", None, None), "child4": alpha}, 1),
            "an item the file comes to name": (named_by_the_file, {
                "child1": ("open", 21, 15, "S1", None, None), "alpha": alpha}, 0),
            "a parent the store closed": (close("handoff-10", "alpha"), {
                "handoff-10": ("closed",) + ten[1:], "alpha": ("closed",) + alpha[1:],
                "kid10": ("open", None, None, "S2", None, None),
                "child1": ("open", None, None, "S2", None, None)}, 0),
            "closed, and HANDOFF.md gone": (closed_and_filed_away, {
                "alpha": ("closed",) + alpha[1:],
                "child1": ("open", None, None, "S2", 3, None)}, 0),
        }

    def test_x2_what_the_store_holds_after_each_change(self):
        for name in self.cases():
            with self.subTest(name):
                self.setUp()
                self.row("kid10", origin="HANDOFF 10")
                self.checked()
                self.assertEqual(self.facts("kid10")[4], 10)
                change, want, taken = self.cases()[name]
                change()
                self.checked(NOW + DAY)
                self.assertEqual({key: self.facts(key) for key in want}, want)
                self.assertEqual(len(self.told("another row")), taken, self.told())
                it = self.items()
                live = [i["number"] for i in it.values()
                        if i["status"] == "open" and i["number"] is not None]
                self.assertEqual(sorted(live), sorted(set(live)))
                self.checked(NOW + 2 * DAY)             # and the next import changes no row
                self.assertEqual(self.items(), it)
                self.assertEqual(self.told("another row"), [])

    def test_x2_the_reason_names_the_folder_and_the_issue_the_number(self):
        self.checked()
        self.row("ten")
        rows = [r if r[0] != 3 else r[:4] + ("-", "open") for r in
                changed(10, where="history/rows/ten/row.md")]
        self.write_handoff(rows)
        self.checked(NOW + DAY)
        it = self.items()["handoff-10"]
        self.assertEqual((it["status"], it["close_reason"]), ("withdrawn", "now ten"))
        (_path, _kind, detail), = self.told("another row")
        self.assertIn("alpha", detail)
        self.assertIn("3", detail)

    def test_x2_a_file_with_no_row_changes_no_parent(self):
        self.checked()
        before = self.items()
        self.write_handoff([])
        self.checked(NOW + DAY)
        self.assertEqual(self.items(), before)

    def test_x2_an_item_is_no_parent_of_its_own(self):
        self.row("alpha", origin="HANDOFF 3")
        self.checked()
        self.write_handoff(without(3))
        self.checked(NOW + DAY)
        self.assertEqual(self.facts("alpha")[:5], ("open", 3, None, "S2", None))

    def test_x2_a_done_line_after_the_first_import(self):
        """On unchanged files: it closes an open item, and its sha and reason reach a closed one."""
        self.checked()
        self.done("child4: the item, done 2025-11-02 abcdef8",
                  "child2: the item, done",         # with no sha and no reason to tell it by
                  "nosha: the item with no sha, done 2025-10-04 abcdef9",
                  "dropme: the dropped item, dropped 2025-10-02 a better word")
        self.checked(NOW + DAY)
        it = self.items()
        self.assertEqual((it["child4"]["status"], it["child4"]["landed_sha"]),
                         ("closed", "abcdef8"))
        self.assertEqual(it["child2"]["status"], "closed")
        self.assertEqual(it["nosha"]["landed_sha"], "abcdef9")
        self.assertEqual(it["dropme"]["close_reason"], "2025-10-02 a better word")


    def test_x2_a_done_line_that_opens_with_now_is_no_retirement(self):
        """A person's `withdrawn now ...`, its row still in the file: one `closed_at`."""
        for line in ("handoff-11: eleven, withdrawn now part of row 12",
                     "handoff-11: eleven, withdrawn now alpha",
                     "handoff-11: eleven, withdrawn history/rows/alpha/row.md"):
            with self.subTest(line):
                self.setUp()
                self.checked()
                self.done(line)
                self.checked(NOW + DAY)
                it = self.items()
                self.assertEqual((it["handoff-11"]["status"], it["handoff-11"]["closed_at"]),
                                 ("withdrawn", state_db.iso(NOW + DAY)))
                for days in (2, 3):
                    self.checked(NOW + days * DAY)
                    self.assertEqual(self.items(), it)
                self.done()                     # nor once the line is gone
                self.checked(NOW + 4 * DAY)
                self.assertEqual(self.items(), it)

    def test_x2_a_done_line_of_a_retired_row_closes_it_once_it_is_loose(self):
        self.checked()
        self.row("ten")
        self.write_handoff(changed(10, where="history/rows/ten/row.md"))
        self.checked(NOW + DAY)
        self.done("handoff-10: ten, dropped as too big")
        self.checked(NOW + 2 * DAY)
        self.assertEqual(self.items()["handoff-10"]["closed_at"], state_db.iso(NOW + DAY))
        self.write_handoff(ROWS)
        self.checked(NOW + 3 * DAY)
        it = self.items()
        self.assertEqual((it["handoff-10"]["status"], it["handoff-10"]["close_reason"]),
                         ("dropped", "as too big"))
        self.checked(NOW + 4 * DAY)
        self.assertEqual(self.items(), it)


class TestX3WayBack(Fixture):
    ASIDE = {"id", "imported_at", "closed_at", "work_item_id"}

    def state(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        rc = work_cli.run_state(list(argv) + ["--db", str(self.db)], out=out, err=err,
                                env=dict(os.environ), now=NOW, cwd=str(self.root))
        self.assertEqual(rc, 0, out.getvalue() + err.getvalue())

    def rows(self):
        c = self.raw()
        out = {}
        for table, key in (("work_items", "key"), ("findings", "ext_id")):
            cur = c.execute("SELECT * FROM %s" % table)
            names = [d[0] for d in cur.description]
            for r in cur:
                row = dict(zip(names, r))
                out[table, row[key]] = {k: v for k, v in row.items() if k not in self.ASIDE}
        return out

    def test_x3_a_lost_store_after_the_cutover(self):
        self.assertEqual(self.work("import-rows", str(self.root))[0], 0)
        self.file_away()
        self.assertEqual(self.work("import-rows", str(self.root))[0], 0)
        whole = self.rows()
        self.assertEqual(whole["work_items", "child1"]["parent_number"], 3)
        self.assertEqual(whole["work_items", "eps"]["level"], "S1")
        self.state("export", str(self.root))
        for path in self.tmp.glob("state.db*"):
            path.unlink()
        self.state("import", str(self.root))
        self.assertEqual(self.work("import-rows", str(self.root))[0], 0)
        self.maxDiff = None
        self.assertEqual(self.rows(), whole)


    def lose_the_store(self):
        self.state("export", str(self.root))
        for path in self.tmp.glob("state.db*"):
            path.unlink()
        self.state("import", str(self.root))

    def tombstones(self):
        doc = json.loads((self.root / "state" / "snapshot-open.json").read_text())
        return {t["key"]: t for t in doc["closed_tombstones"]}

    def test_x3_a_retired_row_that_goes_loose_again_after_a_lost_store(self):
        self.checked()
        for argv in (("close", "handoff-11", "--status", "withdrawn"), ("close", "handoff-16")):
            self.assertEqual(self.work(*argv)[0], 0)
        self.row("ten")
        self.write_handoff(changed(10, where="`history/rows/ten/row.md`"))
        self.checked()
        for _again in (1, 2):           # a restored store's own snapshot tells it too
            self.lose_the_store()
            self.checked()
            self.assertEqual(self.items()["handoff-10"]["status"], "withdrawn")
        told = self.tombstones()
        plain = {"id", "records_repo", "key", "status", "closed_at", "done_date"}
        self.assertEqual({k: set(t) - plain for k, t in told.items() if set(t) != plain},
                         {"handoff-10": {"where_ref"}})
        self.assertEqual(told["handoff-10"]["where_ref"], "history/rows/ten/row.md")
        self.write_handoff(ROWS)
        self.checked(NOW + DAY)
        self.assertEqual(self.facts("handoff-10"), ("open", 10, 6, "S2", None, None))
        it = self.items()
        self.assertEqual((it["handoff-10"]["closed_at"], it["handoff-10"]["close_reason"],
                          it["handoff-10"]["where_ref"]), (None, None, "-"))
        self.assertEqual((it["handoff-11"]["status"], it["handoff-16"]["status"]),
                         ("withdrawn", "closed"))       # a person's own closures stand
        rc, out, err = self.work("order", "--json")
        self.assertEqual(rc, 0, err)
        self.assertIn((10, "ten"), [(r["n"], r["title"]) for r in json.loads(out)["steps"]])
        self.checked(NOW + 2 * DAY)
        self.assertEqual(self.items(), it)

    def test_x3_a_retirement_closes_the_open_item_of_another_store(self):
        """The file restored over a store that holds the row open: it stays the import's own."""
        self.checked()
        kept = self.store_copy()
        self.row("ten")
        self.write_handoff(changed(10, where="history/rows/ten/row.md"))
        self.checked()
        self.state("export", str(self.root))
        self.put_store(kept)
        self.state("import", str(self.root))
        self.assertEqual(self.items()["handoff-10"]["status"], "withdrawn")
        self.write_handoff(ROWS)
        self.checked(NOW + DAY)
        self.assertEqual(self.facts("handoff-10"), ("open", 10, 6, "S2", None, None))

    def store_copy(self):
        for path in self.tmp.glob("state.db-*"):
            self.assertEqual(path.stat().st_size if path.name.endswith("-wal") else 0, 0, path)
        return Path(self.db).read_bytes()

    def put_store(self, data):
        for path in self.tmp.glob("state.db*"):
            path.unlink()
        Path(self.db).write_bytes(data)

    def test_x3_a_carried_closure_has_the_stores_own_mark(self):
        """A standing file's retirement of an item the store closed another way is not told."""
        self.checked()
        self.row("ten")
        self.write_handoff(changed(10, where="history/rows/ten/row.md"))
        self.checked()
        self.state("export", str(self.root))
        c = self.open()
        c.execute("UPDATE work_items SET status = 'closed', closed_at = NULL, where_ref = '-' "
                  "WHERE key = 'handoff-10'")
        c.close()
        self.state("export", str(self.root))
        told = self.tombstones()["handoff-10"]
        self.assertEqual(told["status"], "closed")
        self.assertNotIn("where_ref", told)
        self.state("import", str(self.root))


ROW_LINK = "[row](history/rows/child1/row.md)"
LINK_MARKS = ("", ".", " .", "/", " /", "./", "/.", "..", "\u00a0.", "\u200b", " `.`", " <>", ")",
              "]")
LINKED = tuple(link + mark for link in (
    ROW_LINK, "[row](./History/rows/child1/ 'the row')", "[history/rows/child1/row.md][1]",
    "[`history/rows/child1`](the-plan)", "[row] (history/rows/child1/row.md)",
    ROW_LINK + " " + ROW_LINK) for mark in LINK_MARKS) + (
    "./" + ROW_LINK, "`" + ROW_LINK + "`.", "<" + ROW_LINK + ">.", "(" + ROW_LINK + ") .",
    ROW_LINK * 2, ROW_LINK + " / " + ROW_LINK + " .", ROW_LINK + " history/rows/child1/row.md.",
    "[a](history/rows/child1/row.md) [b](history/rows/child1/row.md)")
OTHER_LINKS = (
    "[the brief](history/rows/child1/brief.md).", "[a](b) [c](d).", "see " + ROW_LINK,
    ROW_LINK + " and the plan", ROW_LINK + ", " + ROW_LINK, "[notes](history/rows/).",
    ROW_LINK + " [the brief](history/rows/child1/brief.md)")


class TestX4Lines(Fixture):
    NEAR = ("` history/rows/child1/row.md`", " history /rows/ child1/row.md",
            "`history/rows/child1/row.md", "History/Rows/child1/row.md",
            "history/rows/child1/ROW.md",
            "./history/rows/child1/row.md", "history/rows/child1/row.md/",
            "history/rows/child1/", "history/rows/child1", "`history/rows/child1`",
            "``history/rows/child1/row.md``",
            "history/rows/child1/row.md.", "[row](history/rows/child1/row.md)",
            "[`history/rows/child1/row.md`](the-plan)", "[row](<./history/rows/child1/>)",
            "<history/rows/child1/row.md>", "[[history/rows/child1/row.md]]",
            "history/./rows//child1/row.md")
    FREE = ("history/rows/child1/brief.md", "`history/rows/child1/build-1.md`",
            "[the brief](history/rows/child1/brief.md)", "the plan's section 2", "-",
            "see history/rows/child1/row.md", "history/rows/child1 and the plan",
            "history/rows/", "docs/history/rows/child1/row.md", "[a](b) and [c](d)")

    def test_x4_a_near_form_is_refused_with_its_line(self):
        self.assertEqual(self.work("import-rows", str(self.root))[0], 0)
        before = self.store_bytes()
        for form in self.NEAR:
            with self.subTest(form):
                self.write_handoff(changed(5, where=form))
                rc, out, err = self.work("import-rows", str(self.root))
                self.assertEqual((rc, out), (2, ""), err)
                self.assertEqual(err.count("HANDOFF.md:%d" % (FIRST_LINE + 2)), 1, err)
                self.assertEqual(self.store_bytes(), before)

    def test_x4_a_link_with_a_mark_after_it_is_refused(self):
        """W26 for a composition of its marks, and for two links to the row's file."""
        self.checked()
        before = self.store_bytes()
        for form in LINKED:
            with self.subTest(form):
                self.write_handoff(changed(5, where=form))
                with self.assertRaises(state_db.HandoffRefused) as caught:
                    self.checked()
                self.assertIn("HANDOFF.md:%d: " % (FIRST_LINE + 2), str(caught.exception))
                self.assertEqual(self.store_bytes(), before)

    def test_x4_a_link_elsewhere_or_among_words_is_a_reference(self):
        for form in OTHER_LINKS:
            with self.subTest(form):
                self.write_handoff(changed(5, where=form))
                self.checked()
                self.assertEqual(self.items()["handoff-5"]["where_ref"], form)

    def test_x4_another_file_and_free_text_are_references(self):
        for form in self.FREE:
            with self.subTest(form):
                self.write_handoff(changed(5, where=form))
                self.checked()
                it = self.items()
                self.assertEqual((it["handoff-5"]["where_ref"], it["child1"]["number"]),
                                 (form, None))
        self.write_handoff(changed(5, where="`history/rows/child1/row.md`"))    # the control
        self.checked()
        self.assertEqual(self.items()["child1"]["number"], 5)

    def read_text(self, text):
        """(the numbers imported, the issues of HANDOFF.md) with no check of the sources."""
        (self.root / "HANDOFF.md").write_text(text)
        self.imp()
        c = self.raw()
        got = [n for (n,) in c.execute("SELECT number FROM work_items WHERE position IS NOT NULL "
                                       "ORDER BY position")]
        return got, [r for r in self.told() if r[0].startswith("HANDOFF.md")
                     and "level" not in r[1]]

    BAD_LINES = {
        "a letter after the number": "| 12a | x | S2 | tool | - | open |",
        "a bold number": "| **10** | x | S2 | tool | - | open |",
        "a sign": "| +5 | x | S2 | tool | - | open |",
        "a leading zero": "| 010 | x | S2 | tool | - | open |",
        "a number past the store's": "| 99999999999999999999 | x | S2 | tool | - | open |",
        "no number": "| | x | S2 | tool | - | open |",
        "five cells": "| 10 | x | S2 | tool | open |",
        "a lone backtick": "| 10 | the 'a`b' one | S2 | tool | - | open |",
        "a bare pipe": "| 10 | a | b | S2 | tool | - | open |",
        "the header again": "| # | item | level | repo | where | state |",
        "a separator again": "|---|---|---|---|---|---|",
        "a line with no pipe first": "10 | x | S2 | tool | - | open |",
    }

    def test_x4_each_line_not_taken_is_one_issue(self):
        rows = without(10)
        for name, line in self.BAD_LINES.items():
            with self.subTest(name):
                got, issues = self.read_text(first.HEAD + first.table(rows[:2]) + line + "\n"
                                             + first.table(rows[2:]))
                self.assertEqual(got, [r[0] for r in rows])
                self.assertEqual([p for p, _k, _d in issues], ["HANDOFF.md:%d" % (FIRST_LINE + 2)])

    def test_x4_the_check_and_the_issue_name_a_line_once(self):
        for name in ("a letter after the number", "five cells", "a lone backtick",
                     "a leading zero"):
            with self.subTest(name):
                (self.root / "HANDOFF.md").write_text(
                    first.HEAD + first.table(without(10)) + self.BAD_LINES[name] + "\n")
                rc, out, err = self.work("import-rows", str(self.root), "--json")
                error = json.loads(out)["error"]
                place = "HANDOFF.md:%d" % (FIRST_LINE + 13)
                self.assertEqual(rc, 2)
                self.assertEqual(error["message"].count(place), 1, error)
                (found,) = error["dropped"]
                self.assertEqual(found["place"], place)
                self.assertIn("handoff: ", found["why"])

    def test_x4_a_header_that_differs(self):
        good = "| # | item | level | repo | where | state |"
        for header in ("| # | item | repo | level | where | state |",
                       "| # | item | level | repo | state |", "| n | item | level | repo | where | "
                       "state |", "| # | item | level | repo | where | state | more |"):
            with self.subTest(header):
                got, issues = self.read_text(
                    first.HEAD.replace(good, header) + first.table(ROWS[:3]))
                self.assertEqual(got, [])
                self.assertEqual([p for p, _k, _d in issues],
                                 ["HANDOFF.md:%d" % n for n in (9, 11, 12, 13)])
                self.assertIn("header", issues[0][1])

    def test_x4_a_second_table_under_the_heading(self):
        for head in ("| # | item | level | repo | where | state |", "| n | a | b | c | d | e |"):
            with self.subTest(head):
                got, issues = self.read_text(
                    first.HEAD + first.table(ROWS[:2]) + "\nSome words.\n\n" + head
                    + "\n|---|---|---|---|---|---|\n" + first.table(ROWS[2:4]))
                self.assertEqual(got, [9, 3])
                self.assertEqual([p for p, _k, _d in issues],
                                 ["HANDOFF.md:%d" % n for n in (16, 18, 19)])
                self.assertIn("second table", issues[0][1])

    def test_x4_a_table_under_the_next_heading_is_no_part_of_it(self):
        for gap in ("\n", ""):
            with self.subTest(gap):
                got, issues = self.read_text(
                    first.HEAD + first.table(ROWS[:2]) + gap + "## Later\n" + gap
                    + first.table(ROWS[2:4]))
                self.assertEqual((got, issues), ([9, 3], []))


class TestX5Parents(Fixture):
    # The open numbers are 3, 5 and 7 to 17 less 6, 18 and 19, and 20.
    FORMS = {
        "HANDOFF 3": (3, 0), "HANDOFF row 3": (3, 0), "row 3": (3, 0), "a split of row 7b": (7, 0),
        "row 3.": (3, 0), "see row 12 of the table": (12, 0), "rows 3, 99": (3, 0),
        "HANDOFF 3, 2025-12-03": (3, 0), "HANDOFF 3 - 2025-12-03": (3, 0), "row 3 - a word": (3, 0),
        "HANDOFF row 99": (None, 0),
        "rows 3, 5": (None, 1), "rows 3 and 5": (None, 1), "rows 99, 3, and 5": (None, 1),
        "HANDOFF 3, 5": (None, 1), "HANDOFF row 3 (see also rows 5, 7)": (None, 1),
        "rows 3 to 5": (None, 1), "rows 3-5": (None, 1), "rows 3 through 9": (None, 1),
        "row 3/5": (None, 1), "rows 3 - 5": (None, 1), "rows 3\u20135": (None, 1),
        "rows 99, 3 to 5": (None, 1), "HANDOFF 12-03": (None, 1),
        "row 7abc123": (None, 0), "row 9f2a1bc": (None, 0), "row 3b5c6e0": (None, 0),
        "row 3.5": (None, 0), "row 3.5 of the table": (None, 0),
        "arrow 5": (None, 0), "narrow 12": (None, 0), "throw 3": (None, 0),
        "the 5th row": (None, 0), "built at 3f2a1bc": (None, 0), "HANDOFF 2025-12-03": (None, 0),
    }

    def test_x5_each_form(self):
        for i, form in enumerate(self.FORMS):
            self.row("form%02d" % i, origin=form)
        self.row("shut", origin="rows 3 to 5", done="2025-12-01 1111111")
        self.checked()
        it, issues = self.items(), self.told("from cell")
        got = {form: (it["form%02d" % i]["parent_number"],
                      sum("form%02d/" % i in p for p, _k, _d in issues))
               for i, form in enumerate(self.FORMS)}
        self.maxDiff = None
        self.assertEqual(got, self.FORMS)
        self.assertFalse([p for p, _k, _d in issues if "shut" in p])

    def test_x5_a_range_is_an_unset_parent_in_the_answer(self):
        self.row("ranged", origin="rows 3 to 5")
        rc, out, _err = self.work("import-rows", str(self.root), "--json")
        doc = json.loads(out)
        self.assertEqual((rc, doc["warning_counts"]["unset_parent"]), (0, 2))   # child3 too
        self.assertIn("history/rows/ranged/row.md", [w["place"] for w in doc["warnings"]])


class TestX6DoneLines(Fixture):
    LINES = {
        "x, done 2025-10-01 abcdef1, dropped the second half":
            ("closed", "2025-10-01", "abcdef1", None),
        "done 2025-10-01 abcdef1, withdrawn 2025-10-09": ("closed", "2025-10-01", "abcdef1", None),
        "x, dropped the first half, done 2025-10-01 abcdef1":
            ("closed", "2025-10-01", "abcdef1", None),
        "x, done 2025-10-01 abcdef1, done 2025-10-05 abcdef2":
            ("closed", "2025-10-05", "abcdef2", None),
        "x, done 2025-10-04": ("closed", "2025-10-04", None, "2025-10-04"),
        "x, dropped the old verb, withdrawn 2025-10-03 not needed":
            ("withdrawn", "2025-10-03", None, "2025-10-03 not needed"),
        "x, done 2025-10-04, dropped 2025-10-05 too big":
            ("dropped", "2025-10-05", None, "2025-10-05 too big"),
        "some words": ("closed", None, None, "some words"),
    }

    def test_x6_each_line(self):
        for rest, want in self.LINES.items():
            for lead in ("k: ", "- k: ", "41 k: ", "- 41b k, "):
                with self.subTest(lead + rest):
                    self.assertEqual(state_db.done_lines(lead + rest + "\n"), {"k": want})

    def test_x6_the_later_of_two_lines_of_one_key_wins(self):
        self.assertEqual(state_db.done_lines("k: x, dropped 2025-10-02 no\n"
                                             "k: x, done 2025-10-03 abcdef3\n"),
                         {"k": ("closed", "2025-10-03", "abcdef3", None)})

    def test_x6_a_second_reader_takes_the_same_day(self):
        """A closure of over 90 days is in no snapshot, whatever word comes after it."""
        self.done("alpha2: x, done 2025-01-02 abcdef1, dropped the second half",
                  "- 41 alpha3, done 2025-01-02 abcdef1, dropped 2025-12-01")
        self.row("alpha2")
        self.row("alpha3")
        rc, out, _err = self.work("import-rows", str(self.root), "--replay", "--json")
        doc = json.loads(out)
        self.assertEqual(rc, 0, doc)
        for key in ("alpha2", "alpha3"):
            self.assertIn("history/rows/%s/row.md" % key, doc["not_in_a_snapshot"])


class TestW38DoneDates(Fixture):
    """A `done` cell or a done line with an impossible date closes its item with no day."""

    BAD = TestX1Dates.BAD
    CELL = "row: a done date that is no day of the calendar"
    LINE = "handoff-done: a done date that is no day of the calendar"

    def closed(self, key):
        it = self.items()[key]
        return tuple(it[c] for c in ("status", "done_date", "closed_at", "landed_sha",
                                     "close_reason"))

    def test_a_done_cell(self):
        for i, day in enumerate(self.BAD):
            self.row("cell%d" % i, done="%s 1111111" % day)
        self.row("dropped", done="dropped 2025-02-30, no use")
        self.row("later", done="2025-02-30, read again 2025-11-05")
        self.row("sound", done="2025-11-05, not 2025-02-30")
        self.row("wordy", done="with the row before it")
        self.checked()
        at = state_db.iso(NOW)
        for i in range(len(self.BAD)):
            self.assertEqual(self.closed("cell%d" % i), ("closed", None, at, None, None))
        self.assertEqual(self.items()["cell0"]["done_raw"], "2025-02-30 1111111")
        self.assertEqual(self.closed("dropped"), ("dropped", None, at, None, None))
        self.assertEqual(self.closed("later"), ("closed", None, at, None, None))
        self.assertEqual(self.closed("sound"), ("closed", "2025-11-05", "2025-11-05", None, None))
        self.assertEqual(self.closed("wordy"), ("closed", None, at, None, None))
        want = [("history/rows/cell%d/row.md" % i, self.CELL, "cell%d: %s" % (i, day))
                for i, day in enumerate(self.BAD)]
        want += [("history/rows/%s/row.md" % key, self.CELL, key + ": 2025-02-30")
                 for key in ("dropped", "later")]
        self.assertEqual(self.told("no day"), want)
        before = self.items()
        self.checked(now=NOW + DAY)
        self.assertEqual(self.items(), before)
        self.assertEqual(self.told("no day"), want)

    def test_a_done_line(self):
        self.row("shaline")
        self.row("wordline")
        self.row("own", done="2025-11-05 2222222")
        self.row("kept")
        self.checked()                                      # `kept` and 5 are open in the store
        (self.root / "history" / "rows" / "kept" / "row.md").unlink()
        (self.root / "history" / "rows" / "kept").rmdir()
        self.write_handoff(without(5))
        self.done("shaline: x, done 2025-02-30 abcdef1", "- 41 wordline, dropped 2025-13-45 big",
                  "kept: x, done 2025-11-31 abcdef2", "handoff-5: x, done 0000-00-00",
                  "own: x, done 2025-02-30 abcdef3", "ghost2: x, done 2025-11-05 abcdef4",
                  "prose: some words of 2025-02-30")
        self.checked()
        at = state_db.iso(NOW)
        self.assertEqual(self.closed("shaline"), ("closed", None, at, "abcdef1", None))
        self.assertEqual(self.closed("wordline"), ("dropped", None, at, None, "2025-13-45 big"))
        self.assertEqual(self.closed("kept"), ("closed", None, at, "abcdef2", None))
        self.assertEqual(self.closed("handoff-5"), ("closed", None, at, None, "0000-00-00"))
        self.assertEqual(self.closed("own"), ("closed", "2025-11-05", "2025-11-05", "abcdef3",
                                              None))
        first_line = len(first.DONE_LINES.splitlines()) + 1
        want = [("history/handoff-done.md:%d" % (first_line + i), self.LINE, "%s: %s" % pair)
                for i, pair in enumerate((("shaline", "2025-02-30"), ("wordline", "2025-13-45"),
                                          ("kept", "2025-11-31"), ("handoff-5", "0000-00-00"),
                                          ("own", "2025-02-30")))]
        self.assertEqual(self.told("no day"), want)
        before = self.items()
        self.checked(now=NOW + DAY)
        self.assertEqual(self.items(), before)
        self.assertEqual(self.told("no day"), want)

    def test_the_second_reader_reads_the_same_days(self):
        days = self.BAD + ("2025-11-05", "2024-02-29", "2025-02-29", "2025-11-051", "x2025-11-05",
                           "\u0662\u0660\u0662\u0665-\u0661\u0661-\u0660\u0665 2025-11-06",
                           "`2025-11-05`", "2025-02-30 2025-11-05", "2025-11-05 2025-02-30")
        lines = []
        for i, day in enumerate(days):
            self.row("cell%d" % i, done=day)
            self.row("line%d" % i)
            self.row("sha%d" % i)
            lines += ["line%d: x, done %s" % (i, day), "sha%d: x, done %s abcdef1" % (i, day)]
        self.done(*lines)
        self.checked()
        it = self.items()
        read = {s.id: s.closed for s in source_ids.read(str(self.root)) if s.kind == "row"}
        for i, day in enumerate(days):
            for kind in ("cell", "line", "sha"):
                with self.subTest(day, kind=kind):
                    key = "%s%d" % (kind, i)
                    self.assertNotEqual(it[key]["status"], "open")
                    self.assertEqual(read[key], it[key]["done_date"] or "")
        self.assertEqual([it["cell%d" % i]["done_date"] for i in range(len(self.BAD), len(days))],
                         ["2025-11-05", "2024-02-29", None, None, None, "2025-11-06", "2025-11-05",
                          None, "2025-11-05"])

    def test_the_second_reader_takes_the_same_closing_word(self):
        """A closing word opens the line's text or follows a comma; any other is prose. With the
        second reader's own rule for it, a replay refused a sound line of over 90 days ago."""
        lines = {"done 2025-01-05 and done": "2025-01-05",
                 "x, done 2025-01-05, not dropped": "2025-01-05",
                 "see, note: done 2025-01-05": None,
                 "note: done 2025-01-05 abcdef1": None,
                 "done 2025-01-05 abcdef1, dropped the rest": "2025-01-05",
                 "x, done 2025-01-05, withdrawn": None}
        for i, rest in enumerate(lines):
            self.row("word%d" % i)
        self.done(*["%sword%d: %s" % (("", "- 41 ")[i % 2], i, rest)
                    for i, rest in enumerate(lines)])
        rc, out, _err = self.work("import-rows", str(self.root), "--replay", "--json")
        self.assertEqual(rc, 0, out)
        self.checked()
        it = self.items()
        read = {s.id: s.closed for s in source_ids.read(str(self.root)) if s.kind == "row"}
        for i, (rest, day) in enumerate(lines.items()):
            with self.subTest(rest):
                self.assertEqual((it["word%d" % i]["done_date"], read["word%d" % i]),
                                 (day, day or ""))

    def test_a_replay_holds_them_in_the_snapshot(self):
        """No day is no day of over 90 days ago: the closure is the import's own moment."""
        self.row("cell", done="2025-02-30 1111111")
        self.row("line")
        self.done("line: x, done 2025-02-30 abcdef1")
        rc, out, _err = self.work("import-rows", str(self.root), "--replay", "--json")
        doc = json.loads(out)
        self.assertEqual(rc, 0, doc)
        for key in ("cell", "line"):
            self.assertNotIn("history/rows/%s/row.md" % key, doc["not_in_a_snapshot"])


class TestX7Markdown(Fixture):
    def test_x7_a_pipe_inside_backticks(self):
        rows = [(3, "a \\| b pipe", "S2", "tool", "`history/rows/alpha/row.md`", "open"),
                (5, "the `a\\|b` form", "S3", "tool", "`x\\|y`", "waiting: the owner: a word"),
                (7, "seven", "S2", "tool", "the plan", "waiting: row 3; see `p\\|q`")]
        self.write_handoff(rows)
        self.checked()
        before = self.items()
        rc, out, err = self.work("order", "--markdown")
        self.assertEqual(rc, 0, err)
        lint = self.tmp / "lint"
        lint.mkdir()
        (lint / "HANDOFF.md").write_text(out)
        proc = subprocess.run([sys.executable, str(first.RECORDLINT), "HANDOFF.md"], cwd=str(lint),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              universal_newlines=True, timeout=60)
        self.assertEqual((proc.returncode, proc.stdout), (0, "HANDOFF.md: held: 3 rows\n"))
        loader = SourceFileLoader("recordlint_of_the_test", str(first.RECORDLINT))
        reader = module_from_spec(spec_from_loader(loader.name, loader))
        loader.exec_module(reader)          # its `cells` splits as the old reader does
        printed = [reader.cells(ln) for ln in out.splitlines() if re.match(r"\| [0-9]", ln)]
        self.assertEqual(printed, [[str(r[0])] + list(r[1:]) for r in rows])
        (self.root / "HANDOFF.md").write_text(out)
        self.checked(NOW + DAY)
        self.assertEqual(self.items(), before)


class TestX8Unavailable(Fixture):
    FORMS = ((), ("--json",), ("--markdown",))

    def unavailable(self, *argv):
        rc, out, err = self.work(*argv)
        self.assertNotEqual(rc, 0)
        self.assertNotIn("|", out)
        if "--json" in argv:
            doc = json.loads(out)
            self.assertEqual((doc["ok"], doc["error"]["state"]), (False, "unavailable"))
        else:
            self.assertEqual(out, "")
            self.assertIn("unavailable", err)

    def test_x8_an_absent_store(self):
        for form in self.FORMS:
            with self.subTest(form):
                self.unavailable("order", *form)
        self.assertFalse(self.db.exists())

    def test_x8_a_store_below_schema_3(self):
        version_2(self.db, lambda c: c.execute(
            "INSERT INTO work_items (records_repo, key, status, imported_at) "
            "VALUES ('proj', 'k', 'open', '2025-12-01T00:00:00Z')"))
        before = self.store_bytes()
        for argv in [("order",) + f for f in self.FORMS] + [
                ("status",), ("status", "--json"), ("status", "--check"), ("status", "--lines")]:
            with self.subTest(argv):
                self.unavailable(*argv)
        self.assertEqual(self.store_bytes(), before)
        self.assertEqual(self.work("list")[0], 0)           # the list reads one as before
        self.checked()                                      # the control: the import moves it
        self.assertEqual(self.work("order", "--markdown")[0], 0)
        self.assertEqual(self.work("status")[0], 0)

    def test_x8_what_is_not_committed_is_refused(self):
        self.git(self.root, "init", "-q")
        self.git(self.root, "add", ".")
        self.git(self.root, "commit", "-qm", "fixture")
        self.assertEqual(self.work("import-rows", str(self.root))[0], 0)
        before = self.store_bytes()
        for name in ("HANDOFF.md", "history/handoff-done.md", "NICE_TO_HAVE.md"):
            path = self.root / name
            kept = path.read_bytes()
            for how in ("edited", "absent"):
                with self.subTest(name, how=how):
                    path.write_bytes(kept + b"\n") if how == "edited" else path.unlink()
                    rc, out, _err = self.work("import-rows", str(self.root), "--json")
                    error = json.loads(out)["error"]
                    self.assertEqual((rc, error["code"], error["paths"]),
                                     (2, "dirty_history", [name]))
                    self.assertEqual(self.store_bytes(), before)
                    path.write_bytes(kept)
        self.assertIn("HANDOFF.md", error["remedy"])
        self.assertEqual(self.work("import-rows", str(self.root))[0], 0)


class TestX9Survivors(Fixture):
    def test_x9_json_carries_the_number_a_row_waits_on(self):
        self.checked()
        rc, out, _err = self.work("order", "--json")
        self.assertEqual(rc, 0)
        steps = {s["n"]: s["state"] for s in json.loads(out)["steps"]}
        self.assertEqual((steps[5]["on"], steps[5]["n"]), ("row", 3))
        self.assertEqual((steps[15]["on"], steps[15]["n"]), ("owner", 2))
        self.assertEqual((steps[9]["on"], steps[9]["n"]), ("the owner", None))

    def test_x9_a_snapshots_closed_finding_closes_the_one_the_store_holds(self):
        c = self.open()
        self.imp(c=c)
        c.execute("UPDATE findings SET status = 'closed' WHERE ext_id = 'n3'")
        snap = state_db._read_snapshot(work_cli.snapshot_to_write(c, str(self.root), NOW)[0])
        c.execute("UPDATE findings SET status = 'parked' WHERE ext_id = 'n3'")
        got = state_db.import_snapshot(c, snap, NOW, records_repo="proj", identity=self.ident,
                                       in_window=lambda a, b: work_cli._in_window(a, b, NOW))
        self.assertEqual(got["counts"]["findings_closed"], 1)
        self.assertEqual(c.execute("SELECT status FROM findings WHERE ext_id = 'n3'").fetchone(),
                         ("closed",))


if __name__ == "__main__":
    unittest.main()
