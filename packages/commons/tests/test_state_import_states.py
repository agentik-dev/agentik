"""`agentik state import`: the closed table of the import's states (row s2-distill-closures).

The first table is what the store holds for a key when `state_db.import_snapshot`'s
transaction begins, against what the file tells of it: cells C1 to C16, one test a cell. The
second is a second writer of the same key on another connection, `state_db.import_hq` (the
store's own function that `work import-rows` calls), placed before the transaction (at the
entry of `import_snapshot`, after `state import` has read the file and opened the store),
inside it (started while the transaction is open: the lock holds it) or after it: cells W1 to
W12, each twice, with the file telling the key closed in the window and closed with no stamp.
Every store, `HOME` and folder lives in a temporary folder; fixtures use made-up names.
Python 3.9 floor, standard library alone.
"""
import sys
import threading
import time
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import test_state_import as si  # noqa: E402  (its verb fixture and row builders)

state_db, work_cli = si.state_db, si.work_cli
NOW, DAY = si.NOW, si.DAY


def stamps(days):
    return {"closed_at": state_db.iso(NOW - days * DAY),
            "done_date": state_db.iso(NOW - days * DAY)[:10]}


NO_STAMP = {"closed_at": None, "done_date": None}
# What the store holds, and what the file tells, by name.
STORE = {"in": dict(stamps(10), status="landed"), "none": dict(NO_STAMP, status="landed"),
         "old": dict(stamps(95), status="landed")}
TELLS = {"in": stamps(5), "none": NO_STAMP, "old": stamps(200)}
COUNTED = ("work_items_added", "work_items_added_closed", "work_items_closed",
           "work_items_left", "work_items_differ", "findings_added", "findings_left",
           "findings_differ")

# cell: ({key: (the store holds, the file tells)}, what the import does, named)
# what: "added" open, "added_closed", "nothing", "closed" by the file, "left" (counted), "kept"
# (not named: the row as it was, nothing counted).
CELLS = {
    "C01": ({"k": ("absent", "open")}, "added", False),
    "C02": ({"k": ("absent", "in")}, "added_closed", False),
    "C03": ({"k": ("absent", "none"), "m": ("absent", "old")}, "added_closed", False),
    "C04": ({"k": ("absent", "absent")}, "nothing", False),
    "C05": ({"k": ("open", "open")}, "left", True),
    "C06": ({"k": ("open", "in")}, "closed", False),
    "C07": ({"k": ("open", "none"), "m": ("open", "old")}, "closed", False),
    "C08": ({"k": ("open", "absent")}, "kept", False),
    "C09": ({"k": ("in", "open")}, "left", True),
    "C10": ({"k": ("in", "in")}, "left", True),
    "C11": ({"k": ("in", "none"), "m": ("in", "old")}, "left", True),
    "C12": ({"k": ("in", "absent")}, "kept", False),
    "C13": ({"k": ("none", "open"), "m": ("old", "open")}, "left", True),
    # R12: the store holds no closure of its own in the window, so a stamp alone names nothing
    "C14": ({"k": ("none", "in"), "m": ("old", "in")}, "left", False),
    "C15": ({"k": ("none", "old"), "m": ("old", "none")}, "left", False),
    "C16": ({"k": ("none", "absent"), "m": ("old", "absent")}, "kept", False),
}


class Base(si.VerbBase):
    def counts(self, **got):
        return dict(dict.fromkeys(COUNTED, 0), **got)

    def key(self, key):
        return self.items().get(("proj", key))

    def stamped(self, key):
        row = self.key(key)
        return None if row is None else (row["status"], row["closed_at"], row["done_date"])


class TestTheStoreAgainstTheFile(Base):
    """The first table: one test a cell, each asserting the key's row, the counts and `differ`."""

    def seed(self, keys):
        opened = [si.item(n, key) for n, key in enumerate(sorted(keys), 1)
                  if keys[key][0] != "absent"]
        self.restore(si.snap(opened))       # an empty file where the store holds the key absent
        c = self.raw()
        with c:
            for key, (held, _tells) in keys.items():
                if held in STORE:
                    c.execute("UPDATE work_items SET status = ?, closed_at = ?, done_date = ? "
                              "WHERE records_repo = 'proj' AND key = ?",
                              (STORE[held]["status"], STORE[held]["closed_at"],
                               STORE[held]["done_date"], key))

    def the_file(self, keys):
        items, tombs = [], []
        for n, key in enumerate(sorted(keys), 1):
            tells = keys[key][1]
            if tells == "open":
                items.append(si.item(n, key, title="the item %s, retold" % key))
            elif tells in TELLS:
                tombs.append(si.tomb(70 + n, key, status="landed", **TELLS[tells]))
        return si.snap(items, tombs=tombs)

    def cell(self, name):
        keys, what, named = CELLS[name]
        self.seed(keys)
        before = self.items()
        doc = self.restore(self.the_file(keys))
        after = self.items()
        n = len(keys)
        for key, (_held, tells) in keys.items():
            got = after.get(("proj", key))
            if what == "nothing":
                self.assertIsNone(got)
            elif what in ("left", "kept"):
                self.assertEqual(got, before["proj", key])
            elif what == "added":
                self.assertEqual((got["status"], got["closed_at"], got["done_date"],
                                  got["title"]), ("open", None, None, "the item %s, retold" % key))
            else:   # added closed, or closed: the file's status and the file's stamps
                self.assertEqual((got["status"], got["closed_at"], got["done_date"]),
                                 ("landed", TELLS[tells]["closed_at"], TELLS[tells]["done_date"]))
        want = {"added": {"work_items_added": n}, "added_closed": {"work_items_added_closed": n},
                "closed": {"work_items_closed": n}, "nothing": {}, "kept": {},
                "left": dict({"work_items_left": n}, **({"work_items_differ": n} if named else {}))}
        self.assertEqual(doc["counts"], self.counts(**want[what]))
        self.assertEqual(sorted(d["key"] for d in doc["differ"]), sorted(keys) if named else [])


def _cell_test(name):
    def test(self):
        self.cell(name)
    test.__name__ = "test_%s" % name
    test.__doc__ = "%s: %s" % (name, CELLS[name])
    return test


for _name in CELLS:
    setattr(TestTheStoreAgainstTheFile, "test_%s" % _name, _cell_test(_name))


# The second table. The store holds `k` as its own row file left it (`work import-rows`); the
# writer then rewrites `k`'s row file and runs `import_hq` on its own connection.
BEFORE, INSIDE, AFTER = "before", "inside", "after"
IN_WINDOW_DONE = state_db.iso(NOW - 10 * DAY)[:10]
OLD_DONE = state_db.iso(NOW - 95 * DAY)[:10]
WRITER_NOW = NOW
# change: (the row file the store holds k from, or None; the row file the writer reads)
CHANGES = {"reopen_in_window": (IN_WINDOW_DONE, ""), "reopen_old": (OLD_DONE, ""),
           "close": ("", "landed"), "add": (None, "")}
CLOSED_BY_WRITER = ("closed", state_db.iso(WRITER_NOW), None)
OPEN = ("open", None, None)
FILE = "file"   # the key's row at the end is the file's status and stamps
# cell: (change, where, what the import does, named, the key's row at the end)
WCELLS = {
    "W01": ("reopen_in_window", BEFORE, "closed", False, FILE),
    "W02": ("reopen_in_window", INSIDE, "left", True, OPEN),
    "W03": ("reopen_in_window", AFTER, "left", True, OPEN),
    "W04": ("reopen_old", BEFORE, "closed", False, FILE),
    "W05": ("reopen_old", INSIDE, "left", True, OPEN),
    "W06": ("reopen_old", AFTER, "left", True, OPEN),
    "W07": ("close", BEFORE, "left", True, CLOSED_BY_WRITER),
    "W08": ("close", INSIDE, "closed", False, CLOSED_BY_WRITER),
    "W09": ("close", AFTER, "closed", False, CLOSED_BY_WRITER),
    "W10": ("add", BEFORE, "closed", False, FILE),
    "W11": ("add", INSIDE, "added_closed", False, FILE),
    "W12": ("add", AFTER, "added_closed", False, FILE),
}


class TestASecondWriter(Base):
    """The second table: 24 cases, each asserting the import's counts and `differ` and the key's
    row at the end; in the `inside` cases the writer is seen to return after the commit."""

    def setUp(self):
        super().setUp()
        self.ident = state_db.repo_identity(str(self.prod))
        self.order = []

    def rows(self, done):
        self.folder({} if done is None else {"k": si.row_md("k", done)})

    def writer(self):
        conn = state_db.open(str(self.db), create=True)
        try:
            state_db.import_hq(conn, str(self.prod), WRITER_NOW, records_repo="proj",
                               identity=self.ident)
        finally:
            conn.close()
        self.order.append("writer")

    def run_import(self, where):
        real_import, real_held = state_db.import_snapshot, state_db._held_row
        thread, failed = [], []

        def threaded():
            try:
                self.writer()
            except BaseException as exc:    # seen by the test, in the main thread
                failed.append(exc)

        def import_snapshot(*a, **kw):
            if where == BEFORE:
                self.writer()
            done = real_import(*a, **kw)
            self.order.append("import")
            return done

        def held_row(*a, **kw):
            if where == INSIDE and not thread:
                thread.append(threading.Thread(target=threaded))
                thread[0].start()
                time.sleep(0.3)     # the writer meets the transaction's lock and waits
                self.assertEqual(self.order, [])
            return real_held(*a, **kw)

        with mock.patch.object(state_db, "import_snapshot", import_snapshot), \
                mock.patch.object(state_db, "_held_row", held_row):
            doc = self.ok(self.state("import", str(self.prod)))
        if where == INSIDE:
            self.assertTrue(thread, "the transaction read no row")
            thread[0].join(10)
            self.assertFalse(thread[0].is_alive())
            self.assertEqual(failed, [])
            self.assertEqual(self.order, ["import", "writer"])
        elif where == AFTER:
            self.writer()
        return doc

    def wcell(self, name, tells):
        change, where, what, named, end = WCELLS[name]
        held, writes = CHANGES[change]
        if held is not None:
            self.rows(held)
            self.ok(self.work("import-rows", str(self.prod), now=NOW - 20 * DAY))
        self.rows(writes)
        told = TELLS[tells]
        self.put(si.snap(tombs=[si.tomb(70, "k", status="dropped", **told)]))
        doc = self.run_import(where)
        want = {"closed": {"work_items_closed": 1},
                "added_closed": {"work_items_added_closed": 1},
                "left": dict({"work_items_left": 1}, **({"work_items_differ": 1} if named else {}))}
        self.assertEqual(doc["counts"], self.counts(**want[what]))
        self.assertEqual([d["key"] for d in doc["differ"]], ["k"] if named else [])
        self.assertEqual(self.stamped("k"), ("dropped", told["closed_at"], told["done_date"])
                         if end == FILE else end)


def _w_test(name, tells):
    def test(self):
        self.wcell(name, tells)
    test.__name__ = "test_%s_file_%s" % (name, tells)
    test.__doc__ = "%s, the file telling k closed %s: %s" % (
        name, "in the window" if tells == "in" else "with no stamp", WCELLS[name])
    return test


for _name in WCELLS:
    for _tells in ("in", "none"):
        setattr(TestASecondWriter, "test_%s_file_%s" % (_name, _tells), _w_test(_name, _tells))


if __name__ == "__main__":
    si.unittest.main()
