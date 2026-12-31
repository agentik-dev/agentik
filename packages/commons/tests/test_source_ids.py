"""agentik_core.source_ids: `agentik work import-rows` fails closed on a dropped record.

Each class names the acceptance line it proves (I1 to I5). A second reader of the records,
which shares no parser with the import, says which identities the sources hold; the import's
own are compared with them. Every store, `HOME` and records folder is made up, in a temporary
folder. Python 3.9 floor, standard library alone.
"""
import ast
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import test_statedb_schema2_store as s2  # noqa: E402  (its temp-folder fixture)
from test_product_scope import version_2  # noqa: E402  (a store by version 2's statements)

try:
    from agentik_core import source_ids
except ImportError:         # the tests' own commit comes before the module's
    source_ids = None

state_db, work_cli = s2.state_db, s2.work_cli
NOW, DAY = s2.NOW, 86400.0       # NOW is 2025-12-13

HANDOFF = ("# Made-up project: open work\n\n" + state_db.BUILD_MARKER + "\n\n## Build order\n\n"
           "| # | item | level | repo | where | state |\n|---|---|---|---|---|---|\n")
NICE = ("# Made-up wish list\n\n## One area\n\n"
        "| id | level | area | finding | evidence | from |\n|---|---|---|---|---|---|\n")
ORDER = {3: "| 3 | the alpha item | S2 | tool | `history/rows/alpha/row.md` | open |",
         5: "| 5 | a loose item | S3 | tool | the plan's section 2 | waiting |",
         7: "| 7 | a closed loose item | S3 | tool | - | open |"}
FINDINGS = {"n1": "| n1 | S3 | tool | a finding | none | review 1, 2025-12-01 |",
            "n2": "| n2 | S4 | tool | a finding of S4, `a|b` | none | a plan |"}
FIVE = "| n3 | S3 | tool | a finding of five cells | none |"


def row_md(key, done="", level="S2", origin="a plan", done_line=True):
    return ("# Row %s: the item %s\n\n| item | value |\n|---|---|\n| level | %s |\n"
            "| from | %s |\n%s\n## Owed\n- [ ] build it\n"
            % (key, key, level, origin, "| done | %s |\n" % done if done_line else ""))


class Fixture(s2.Base):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "proj"
        for key in ("alpha", "beta", "lined"):
            self.row(key, row_md(key))
        self.row("recent", row_md("recent", done="2025-12-01 `abc1234`"))
        self.row("old", row_md("old", done="2025-01-02 `abc1234`"))
        self.order(ORDER.values())
        self.nice(FINDINGS.values())
        (self.root / "history" / "handoff-done.md").write_text(
            "# Done\n\n- 41 lined: the item, done 2025-12-02 abcdef1\n"
            "handoff-7: a loose one, dropped 2025-12-03 too big\n")

    def row(self, key, text):
        folder = self.root / "history" / "rows" / key
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "row.md").write_text(text, encoding="utf-8")

    def order(self, lines, after=""):
        (self.root / "HANDOFF.md").write_text(HANDOFF + "".join(x + "\n" for x in lines) + after,
                                              encoding="utf-8")

    def nice(self, lines, after=""):
        (self.root / "NICE_TO_HAVE.md").write_text(NICE + "".join(x + "\n" for x in lines) + after,
                                                   encoding="utf-8")

    def verb(self, *flags, **kw):
        out, err = io.StringIO(), io.StringIO()
        rc = work_cli.run_work(["import-rows", str(self.root), "--db", str(self.db)] + list(flags),
                               out=out, err=err, env=dict(os.environ), now=kw.get("now", NOW),
                               cwd=str(self.tmp))
        return rc, out.getvalue(), err.getvalue()

    def doc(self, *flags, **kw):
        rc, out, err = self.verb("--json", *flags, **kw)
        self.assertTrue(out, err)
        return rc, json.loads(out)

    def refused(self, *names, flags=(), code="source_mismatch"):
        """The verb refuses and its error names each of `names`; the error."""
        rc, doc = self.doc(*flags)
        self.assertNotEqual(rc, 0, doc)
        self.assertEqual((doc["ok"], doc["error"]["code"]), (False, code), doc)
        for name in names:
            self.assertIn(name, doc["error"]["message"])
        return doc["error"]

    def content(self):
        """Every table of the store that holds a record, or None where there is no store."""
        if not self.db.exists():
            return None
        c = self.raw()
        return {t: c.execute("SELECT * FROM %s ORDER BY 1" % t).fetchall() for t in
                ("work_items", "findings", "import_runs", "import_issues", "records_names",
                 "repositories", "schema_version")}

    def files(self):
        return sorted(str(p.relative_to(self.tmp)) for p in self.tmp.rglob("*"))


class TestI1Reader(Fixture):
    def ids(self):
        return [(s.kind, s.id, s.line) for s in source_ids.read(str(self.root))]

    def test_i1_it_shares_no_parser_with_the_import(self):
        tree = ast.parse(Path(source_ids.__file__).read_text(encoding="utf-8"))
        used = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
                and isinstance(n.value, ast.Name) and n.value.id == "state_db"}
        parsers = {"split_cells", "_is_rule", "_item_table", "_status", "_parse_row", "ROW_TITLE",
                   "DATE", "NICE_HEADER", "done_lines", "read_handoff", "_check_handoff",
                   "HANDOFF_HEADER", "ORDER_HEADING", "BUILD_MARKER", "EXACT_WHERE", "DONE_LINE",
                   "DONE_WORD", "DONE_SHA", "PARENT_REF", "HandoffRow", "_import_nice",
                   "_import_order", "_closed_by"}
        self.assertEqual(used & parsers, set())
        self.assertTrue(all(hasattr(state_db, name) for name in parsers))
        with mock.patch.multiple(state_db, split_cells=None, read_handoff=None, _parse_row=None,
                                 done_lines=None, _import_nice=None):
            self.assertEqual(len(self.ids()), 10)

    def test_i1_each_record_the_malformed_ones_among_them(self):
        self.row("no-done", row_md("no-done", done_line=False))
        self.row("not-a-row", "nothing here\n")
        self.row("latin", "x")
        (self.root / "history" / "rows" / "latin" / "row.md").write_bytes(b"\xff\xfe")
        (self.root / "history" / "rows" / "no-file").mkdir()
        (self.root / "history" / "rows" / "a-file").write_text("no folder")
        self.order(["| 3 | two cells |", "| 12b | a | S2 | tool | - | open |",
                    "9 | no first pipe | S2 | tool | - | open |", "| **4** | bold |"],
                   "\n## Later\n\n| 80 | under another heading | S2 | tool | - | open |\n"
                   "\n| day | what |\n|---|---|\n| 2025-12-01 | no number |\n3 items are open.\n")
        self.nice([FINDINGS["n1"], FIVE, "| n4 | S9 | tool | a bad level | none | x |",
                   "| N5 | S3 | tool | a capital | none | x |", "| `n6` | S3 |",
                   "n7 | S3 | tool | no first pipe | none | x |", FINDINGS["n1"],
                   "| 8 | S3 | tool | no letter | none | x |"],
                  "\n## Prose\n\nn9 is only spoken of here.\n\n| n10 | S3 | another table |\n")
        got = self.ids()
        self.assertEqual({i for k, i, _l in got if k == "row"}, {
            "alpha", "beta", "lined", "recent", "old", "no-done", "not-a-row", "latin"})
        self.assertEqual([i for k, i, _l in got if k == "handoff"],
                         ["3", "12b", "9", "**4**", "80"])
        self.assertEqual([i for k, i, _l in got if k == "nice"],
                         ["n1", "n3", "n4", "N5", "`n6`", "n7", "n1", "8", "n10"])
        self.assertEqual(next(ln for k, i, ln in got if i == "n3"), 8)

    def test_i1_a_file_no_reader_can_take_is_a_record_and_an_absent_one_is_none(self):
        for name in ("HANDOFF.md", "NICE_TO_HAVE.md"):
            (self.root / name).unlink()
        self.assertEqual({k for k, _i, _l in self.ids()}, {"row"})
        (self.root / "NICE_TO_HAVE.md").mkdir()
        (self.root / "HANDOFF.md").symlink_to("nowhere.md")
        (self.root / "history" / "rows" / "beta" / "row.md").unlink()
        (self.root / "history" / "rows" / "beta" / "row.md").symlink_to("nowhere.md")
        got = self.ids()
        self.assertIn(("file", "NICE_TO_HAVE.md", None), got)
        self.assertIn(("file", "HANDOFF.md", None), got)
        self.assertIn(("row", "beta", None), got)
        self.refused("NICE_TO_HAVE.md", "HANDOFF.md", "history/rows/beta/row.md")


class TestI2FailsClosed(Fixture):
    def test_i2_a_row_with_no_done_cell(self):
        self.row("no-done", row_md("no-done", level="S1", done_line=False))
        error = self.refused("history/rows/no-done/row.md", "no done cell")
        self.assertEqual([(d["kind"], d["id"]) for d in error["dropped"]], [("row", "no-done")])
        self.assertEqual(error["without_source"], [])
        self.assertIsNone(self.content())       # and no store is made

    def test_i2_a_nice_line_of_five_cells(self):
        self.nice(list(FINDINGS.values()) + [FIVE])
        error = self.refused("NICE_TO_HAVE.md:9", "n3", "without six cells")
        self.assertEqual([(d["kind"], d["id"], d["place"]) for d in error["dropped"]],
                         [("nice", "n3", "NICE_TO_HAVE.md:9")])

    def test_i2_each_dropped_record_is_named_on_the_screen_too(self):
        self.row("no-done", row_md("no-done", done_line=False))
        self.nice([FIVE.replace("n3", "n%d" % n) for n in range(100, 130)])
        self.order(list(ORDER.values()) + ["| 9 | five cells | S2 | tool | open |"])
        rc, out, err = self.verb()
        self.assertEqual((rc, out), (2, ""))
        for name in ["no-done", "HANDOFF.md:12"] + ["n%d" % n for n in range(100, 130)]:
            self.assertIn(name, err)

    def test_i2_other_records_the_import_leaves_out(self):
        cases = {
            "an id twice": lambda: self.nice(list(FINDINGS.values()) + [FINDINGS["n1"]]),
            "a bad level": lambda: self.nice(["| n4 | S9 | tool | bad | none | x |"]),
            "a table under another heading": lambda: self.order(
                ORDER.values(), "\n## Later\n\n| 80 | item | S2 | tool | - | open |\n"),
            "no build order heading": lambda: (self.root / "HANDOFF.md").write_text(
                "# Work\n\n## Things\n\n" + ORDER[5] + "\n"),
            "a line the import splits": lambda: self.nice(
                ["| n5 | S3 | tool | a\u2028break | none | x |"]),
            "a folder named as a number's key": lambda: self.row("handoff-5", row_md("handoff-5")),
        }
        named = {"an id twice": "NICE_TO_HAVE.md:9", "a bad level": "n4", "no build order heading":
                 "HANDOFF.md:5", "a table under another heading": "80",
                 "a line the import splits": "n5", "a folder named as a number's key":
                 "history/rows/handoff-5/row.md"}
        for name, break_it in cases.items():
            with self.subTest(name):
                self.setUp()
                self.assertEqual(self.verb("--dry-run")[0], 0)
                break_it()
                self.refused(named[name])

    def test_i2_nothing_is_written_to_a_store_that_stands(self):
        self.assertEqual(self.verb()[0], 0)
        before = self.content()
        self.row("alpha", row_md("alpha", level="S1"))
        self.row("new", row_md("new"))
        self.row("beta", row_md("beta", done_line=False))   # the store still holds beta
        self.refused("history/rows/beta/row.md")
        self.assertEqual(self.content(), before)

    def test_i2_a_refused_import_makes_no_store_and_moves_none(self):
        """Whatever refuses it, a refused import opens the store to read it alone."""
        def moved():        # the records name is another folder's
            other = self.tmp / "other" / "proj"
            other.parent.mkdir(exist_ok=True)
            self.root.rename(other)
            self.root = other

        breaks = {
            "source_mismatch": lambda: self.row("beta", row_md("beta", done_line=False)),
            "handoff_invalid": lambda: self.order(list(ORDER.values()) + [
                ORDER[5].replace("a loose", "another")])}
        real = state_db.open

        def only_read(path, *args, **kw):
            self.assertTrue(kw.get("readonly") or Path(path).resolve() != self.db,
                            "the store was opened for writing")
            return real(path, *args, **kw)

        def version_1():
            self.schema1([["open"]])

        def version_2_store():
            version_2(self.db, lambda c: c.execute(
                "INSERT INTO work_items (records_repo, key, status, imported_at) "
                "VALUES ('proj', 'k', 'open', '2025-12-01T00:00:00Z')"))

        for name, break_it in breaks.items():
            for store in (None, version_1, version_2_store, self.verb):
                with self.subTest(name, store=getattr(store, "__name__", None)):
                    self.setUp()
                    self.db = self.tmp / "a folder" / "state.db"
                    if store:
                        self.db.parent.mkdir()
                        if store == self.verb:
                            self.assertEqual(self.verb()[0], 0)
                        else:
                            store()
                    break_it()
                    before = self.db.read_bytes() if store else None
                    with mock.patch.object(state_db, "open", only_read):
                        rc, doc = self.doc()
                    self.assertEqual((rc, doc["ok"]), (2, False), doc)
                    self.assertEqual(self.db.exists(), bool(store))
                    self.assertEqual(self.db.parent.exists(), bool(store))
                    if store:
                        self.assertEqual(self.db.read_bytes(), before)
        with self.subTest("records_repo_taken"):
            self.setUp()
            self.assertEqual(self.verb()[0], 0)
            moved()
            before = self.db.read_bytes()
            with mock.patch.object(state_db, "open", only_read):
                self.refused(code="records_repo_taken")
            self.assertEqual(self.db.read_bytes(), before)

    def test_i2_an_imported_record_with_no_source_is_named(self):
        whole = state_db.read_handoff

        def one_more(text):
            rows = whole(text)
            return rows + [rows[-1]._replace(number=99, line=99)]

        with mock.patch.object(state_db, "read_handoff", one_more):
            error = self.refused("99")
        self.assertEqual([(d["kind"], d["id"]) for d in error["without_source"]],
                         [("handoff", "99")])
        self.assertEqual(error["dropped"], [])

    def test_i2_a_record_read_and_never_stored_is_named(self):
        put = state_db._put_item

        def loses_beta(conn, repo, rec, *args, **kw):
            return False if rec["key"] == "beta" else put(conn, repo, rec, *args, **kw)

        with mock.patch.object(state_db, "_put_item", loses_beta):
            error = self.refused("history/rows/beta/row.md")
        self.assertEqual([d["id"] for d in error["dropped"]], ["beta"])
        with mock.patch.object(state_db, "_park", lambda *a, **kw: 1):
            error = self.refused("n1", "n2")
        self.assertEqual([d["id"] for d in error["dropped"]], ["n1", "n2"])


class TestI3Warnings(Fixture):
    def setUp(self):
        super().setUp()
        self.row("alpha", row_md("alpha", level="S1"))              # HANDOFF 3 says S2
        self.row("child", row_md("child", origin="rows 3, 5"))

    def test_i3_a_level_override_and_an_unset_parent_are_warnings(self):
        rc, doc = self.doc()
        self.assertEqual(rc, 0, doc)
        self.assertEqual(doc["warning_counts"], {"level_override": 1, "unset_parent": 1,
                                                 "store_only": 0})
        self.assertEqual([(w["kind"], w["place"]) for w in doc["warnings"]],
                         [("level_override", "HANDOFF.md:9"),
                          ("unset_parent", "history/rows/child/row.md")])
        self.assertIn("alpha", doc["warnings"][0]["detail"])
        self.assertEqual(doc["sources"], {"row": 6, "handoff": 3, "nice": 2})
        self.assertEqual(doc["imported"], doc["sources"])
        rc, out, _err = self.verb()
        self.assertEqual(rc, 0)
        for text in ("level_override", "unset_parent", "alpha", "child"):
            self.assertIn(text, out)

    def test_i3_the_warnings_stay_apart_from_a_fatal_one(self):
        self.row("no-done", row_md("no-done", done_line=False))
        error = self.refused("no-done")
        self.assertEqual([d["id"] for d in error["dropped"]], ["no-done"])
        self.assertEqual(error["warning_counts"]["level_override"], 1)
        self.assertNotIn("child", error["message"])

    def test_i3_an_open_record_the_store_alone_holds_is_named(self):
        self.assertEqual(self.verb()[0], 0)
        self.nice([FINDINGS["n2"]])
        rc, doc = self.doc()
        self.assertEqual((rc, doc["warning_counts"]["store_only"]), (0, 1))
        self.assertIn(("store_only", "n1"), [(w["kind"], w["detail"]) for w in doc["warnings"]])


class TestI4Replay(Fixture):
    def test_i4_a_whole_replay_is_zero_and_writes_nothing(self):
        before = self.files()
        rc, doc = self.doc("--replay")
        self.assertEqual(rc, 0, doc)
        self.assertEqual(doc["sources"], {"row": 5, "handoff": 3, "nice": 2})
        self.assertEqual(doc["steps"], ["import", "export", "restore", "import again"])
        # closed over 90 days ago, and an S4 finding: no snapshot holds them, by its own rule
        self.assertEqual(doc["not_in_a_snapshot"], ["history/rows/old/row.md", "NICE_TO_HAVE.md:8"])
        self.assertEqual(self.files(), before)

    def dropped_at(self, step, *names):
        error = self.refused(*names, flags=("--replay",))
        self.assertEqual(error["step"], step)
        return error

    def test_i4_a_record_dropped_by_the_import(self):
        self.row("beta", row_md("beta", done_line=False))
        self.dropped_at("import", "history/rows/beta/row.md")

    def test_i4_a_record_dropped_by_the_export(self):
        whole = work_cli.snapshot_to_write
        for part, key, names in (("work_items", "alpha",
                                  ["history/rows/alpha/row.md", "HANDOFF.md:9"]),
                                 ("work_items", "handoff-5", ["HANDOFF.md:10"]),
                                 ("closed_tombstones", "recent", ["history/rows/recent/row.md"]),
                                 ("closed_tombstones", "lined", ["history/rows/lined/row.md"]),
                                 ("closed_tombstones", "handoff-7", ["HANDOFF.md:11"]),
                                 ("findings", "n1", ["NICE_TO_HAVE.md:7"])):
            def loses(conn, root, now, **kw):
                _data, body, unread = whole(conn, root, now, **kw)
                kept = [r for r in body[part] if key not in (r.get("key"), r.get("ext_id"))]
                self.assertEqual(len(kept), len(body[part]) - 1)
                body = dict(body, **{part: kept})
                return json.dumps(body).encode("utf-8"), body, unread

            with self.subTest(key), mock.patch.object(work_cli, "snapshot_to_write", loses):
                error = self.dropped_at("export", *names)
                self.assertEqual([d["place"] for d in error["dropped"]], names)

    def test_i4_a_record_dropped_by_the_restore(self):
        whole = state_db._add_rows
        for table, key, name in (("work_items", "beta", "history/rows/beta/row.md"),
                                 ("findings", "n1", "NICE_TO_HAVE.md:7")):
            def loses(conn, into, rows):
                whole(conn, into, [r for r in rows if into != table or
                                   key not in (r.get("key"), r.get("ext_id"))])

            with self.subTest(key), mock.patch.object(state_db, "_add_rows", loses):
                self.dropped_at("restore", name)

    def test_i4_a_record_dropped_by_the_second_import(self):
        whole, runs = state_db.import_hq, []

        def loses(conn, *args, **kw):
            runs.append(1)
            if len(runs) == 1:
                return whole(conn, *args, **kw)
            parse = state_db._parse_row
            with mock.patch.object(state_db, "_parse_row", lambda text, key: (
                    (None, "row: lost") if key == "beta" else parse(text, key))):
                return whole(conn, *args, **kw)

        with mock.patch.object(state_db, "import_hq", loses):
            # the store of the second import holds beta already, from the restore
            self.dropped_at("import again", "history/rows/beta/row.md")

    def test_i4_a_record_the_snapshot_adds_is_named(self):
        whole = work_cli.snapshot_to_write

        def adds(conn, root, now, **kw):
            _data, body, unread = whole(conn, root, now, **kw)
            body["work_items"].append(dict(body["work_items"][0], id=900, key="ghost"))
            return json.dumps(body).encode("utf-8"), body, unread

        with mock.patch.object(work_cli, "snapshot_to_write", adds):
            error = self.dropped_at("export", "ghost")
        self.assertEqual([d["id"] for d in error["without_source"]], ["ghost"])


class TestI5DryRun(Fixture):
    def same(self, want_rc):
        before, kept = self.files(), self.content()
        dry_rc, dry = self.doc("--dry-run")
        self.assertEqual((self.files(), self.content()), (before, kept))
        rc, doc = self.doc()
        self.assertEqual((dry_rc, rc), (want_rc, want_rc))
        if rc == 0:
            self.assertIs(dry.pop("dry_run"), True)
        self.assertEqual(dry, doc)
        return doc

    def test_i5_the_same_answer_with_no_store_and_with_one(self):
        self.assertEqual(self.same(0)["counts"]["work_items_added"], 5)
        self.row("new", row_md("new"))
        self.row("alpha", row_md("alpha", level="S1"))
        self.assertEqual(self.same(0)["counts"]["work_items_added"], 1)

    def test_i5_the_same_refusal_with_no_store_and_with_one(self):
        self.assertEqual(self.same(0)["ok"], True)
        self.nice([FIVE])
        self.same(2)
        for path in self.tmp.glob("state.db*"):
            path.unlink()
        self.same(2)

    def test_i5_the_same_refusal_for_a_name_another_repository_has(self):
        self.assertEqual(self.verb()[0], 0)
        self.root.rename(self.tmp / "moved")
        self.root = self.tmp / "other" / "proj"
        self.root.parent.mkdir()
        (self.tmp / "moved").rename(self.root)
        self.assertEqual(self.same(2)["error"]["code"], "records_repo_taken")

    def test_i5_a_dry_run_does_not_move_an_older_store(self):
        self.schema1([["open"]])
        before = state_db.digest(self.raw())
        self.refused(flags=("--dry-run",), code="store_unavailable")
        self.row("beta", row_md("beta", done_line=False))
        self.refused(flags=("--dry-run",), code="store_unavailable")
        self.assertEqual(state_db.digest(self.raw()), before)
        self.assertEqual(self.raw().execute("SELECT max(version) FROM schema_version").fetchone(),
                         (1,))

    def test_i5_the_two_flags_together_are_a_usage_error(self):
        self.assertEqual(self.refused(flags=("--dry-run", "--replay"), code="usage")["code"],
                         "usage")

    def test_i5_the_dispatch_passes_each_flag(self):
        for flag in ("dry_run", "replay"):
            args = mock.Mock(spec=["work_cmd", "root", flag], work_cmd="import-rows", root="r",
                             **{flag: True})
            with mock.patch.object(work_cli, "run_work", return_value=0) as run:
                work_cli.cmd_work(args, None, None)
            self.assertIn("--" + flag.replace("_", "-"), run.call_args[0][0])


if __name__ == "__main__":
    unittest.main()
