"""Packet s4d-status, item 3: `agentik spec status [<key>] [--statements FILE]... --json`
(R2, R5). Each folder of `tests/fixtures/requirements/states/` gives its `status.json` byte for
byte; with no key every key with an intake log is read, in name order; a key, a log or a list
its reader refuses is exit 2 in the words `allocation --check` has for it.

Every run is a child process in a temp git checkout with a temp home and the user's git
configuration switched off; each leaves the temp folder as it was.
"""

import json
import os
import shutil

import reqlint
from spec import intake, states
from tests import states_fixture
from tests.test_s2_intake import FIXTURES, Checkout

SCHEMA = "agentik.spec.status/1"
KEY = states_fixture.KEY


class Status(Checkout):
    def load(self, name):
        """The folder `name` copied in as the key `bakery`; the paths of its lists."""
        return states_fixture.copy_into(os.path.join(self.req, KEY), name)

    def desk(self):
        """The desk fixture copied in as the key `loans`; the paths of its two lists."""
        folder = os.path.join(FIXTURES, "desk")
        os.makedirs(os.path.join(self.req, "loans"))
        lists = []
        for n in sorted(os.listdir(folder)):
            if n.startswith("statements-"):
                lists.append(os.path.join(folder, n))
            elif n != "STATUS.md":
                shutil.copy(os.path.join(folder, n), os.path.join(self.req, "loans", n))
        # revision 2 taken in, as the fixture's commands take it in before its lines at 2
        with open(os.path.join(folder, "2.md"), encoding="utf-8") as fh:
            doc = reqlint.parse(fh.read())
        with open(os.path.join(self.req, "loans", "intake.jsonl"), "ab") as fh:
            fh.write(intake.log_line(doc, reqlint.digests(doc), "2026-12-02"))
        return lists

    def status(self, *argv):
        """A run that exits 0, writes nothing and says nothing on stderr: its stdout bytes."""
        before = self.snapshot()
        p = self.run_tool("status", *argv)
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
        self.assertEqual(self.snapshot(), before)
        return p.stdout

    def refused(self, argv, words=None):
        """A run with `--json` that exits 2 with the error object on stdout and one stderr
        line, nothing written; the line, which holds `allocation --check`'s words where
        `words` is given."""
        before = self.snapshot()
        p = self.run_tool("status", "--json", *argv)
        line = p.stderr.decode("utf-8")
        self.assertEqual(line.count("\n"), 1, line)
        self.assertTrue(line.startswith("status: "), line)
        obj = json.loads(p.stdout)
        self.assertEqual((p.returncode, obj["schema"] if "--check" not in argv else SCHEMA,
                          obj["ok"], obj["error"]["message"]),
                         (2, SCHEMA, False, line[len("status: "):-1]))
        self.assertEqual(self.snapshot(), before)
        if words is not None:
            q = self.run_tool("allocation", "--check", *words)
            self.assertEqual(q.returncode, 2, q.stderr)
            self.assertEqual(line[len("status: "):],
                             q.stderr.decode("utf-8")[len("allocation: "):])
        return line


def with_lists(lists):
    return [w for f in lists for w in ("--statements", f)]


class Line2(Status):
    """Packet line 2: each folder gives its `status.json`."""

    def test_each_folder_gives_its_status_json(self):
        for name in sorted(states_fixture.CASES):
            with self.subTest(name=name):
                if os.path.isdir(self.req):
                    shutil.rmtree(self.req)
                lists = self.load(name)
                with open(os.path.join(states_fixture.TOP, name, "status.json"), "rb") as fh:
                    want = fh.read()
                self.assertEqual(self.status(KEY, "--json", *with_lists(lists)), want)

    def test_each_state_has_a_folder_whose_id_reads_it(self):
        for state in states.STATES:
            with open(os.path.join(states_fixture.TOP, state, "status.json"), "rb") as fh:
                obj = json.loads(fh.read())
            key = obj["keys"][0]
            ids = ("R1.3", "R2.1") if state == "removed" else ("R1.2",)
            read = dict((i["id"], i["state"]) for i in key["ids"])
            with self.subTest(state=state):
                self.assertEqual([read[i] for i in ids], [state] * len(ids))
                self.assertEqual(list(key["counts"]), list(states.STATES))
                self.assertEqual(list(obj), ["schema", "ok", "tool", "keys", "lists", "unread"])
                self.assertEqual(list(key), ["key", "revision", "counts", "ids", "removed",
                                             "questions", "proposals", "closed"])
                self.assertEqual(list(key["ids"][0]), ["id", "state", "due", "line", "held",
                                                       "proposals", "statements", "reason"])

    def test_stale_and_unread_in_the_object(self):
        with open(os.path.join(states_fixture.TOP, "stale", "status.json"), "rb") as fh:
            key = json.loads(fh.read())["keys"][0]
        self.assertEqual([(p["id"], p["stale"]) for p in key["proposals"]],
                         [("P1", True), ("P2", False), ("P3", False)])
        for name, unread in (("unread", ["till-app"]), ("no-proof", ["oven-app"])):
            with open(os.path.join(states_fixture.TOP, name, "status.json"), "rb") as fh:
                self.assertEqual(json.loads(fh.read())["unread"], unread)


class NoKey(Status):
    def test_every_key_in_name_order(self):
        lists = self.load("order") + self.desk()
        os.makedirs(os.path.join(self.req, "empty"))
        every = json.loads(self.status("--json", *with_lists(lists)))
        self.assertEqual([k["key"] for k in every["keys"]], ["bakery", "loans"])
        self.assertEqual(every["lists"], ["counter-app", "oven-app", "till-service"])
        for i, key in enumerate(("bakery", "loans")):
            one = json.loads(self.status(key, "--json", *with_lists(lists)))
            self.assertEqual(one["keys"], [every["keys"][i]])
        self.assertEqual(every["unread"], [])

    def test_no_list_given_reads_the_checkout_with_no_store(self):
        self.load("specified")
        obj = json.loads(self.status(KEY, "--json"))
        self.assertEqual((obj["lists"], obj["unread"]), ([], ["oven-app"]))
        self.assertEqual(obj["keys"][0]["counts"]["specified"], 6)


class Refusals(Status):
    """Exit 2 in the words `allocation --check` has, and the `--json` error object."""

    def test_a_key_with_no_intake_log(self):
        os.makedirs(os.path.join(self.req, "plain"))
        self.refused(["plain"], ["plain"])
        self.refused(["absent"], ["absent"])

    def test_a_log_its_reader_refuses(self):
        for log in states_fixture.LOGS:
            with self.subTest(log=log):
                if os.path.isdir(self.req):
                    shutil.rmtree(self.req)
                lists = self.load("order")
                with open(os.path.join(self.req, KEY, log), "ab") as fh:
                    fh.write(b"not json\n")
                said = self.refused([KEY] + with_lists(lists), [KEY] + with_lists(lists))
                self.assertIn("is not JSON", said)
                self.refused(with_lists(lists), with_lists(lists))

    def every_form_refused(self, argv):
        """`argv` refused with `--json` in `allocation --check`'s words, and in the same one
        line, printed and with `--write`, nothing written."""
        line = self.refused(argv, argv)
        for extra in ([], ["--write"]):
            before = self.snapshot()
            p = self.run_tool("status", *(argv + extra))
            self.assertEqual((p.returncode, p.stdout, p.stderr.decode("utf-8")), (2, b"", line))
            self.assertEqual(self.snapshot(), before)
        return line

    def test_with_a_key_every_key_of_the_holder_is_read(self):
        lists = with_lists(self.load("order"))
        os.makedirs(os.path.join(self.req, "zz"))
        self.write(os.path.join(self.req, "zz", "intake.jsonl"), b"{bad\n")
        said = self.every_form_refused([KEY] + lists)
        self.assertIn("requirements/zz/intake.jsonl: line 1 is not JSON", said)
        shutil.rmtree(os.path.join(self.req, "zz"))
        os.rename(os.path.join(self.req, KEY), os.path.join(self.req, "real"))
        os.symlink("real", os.path.join(self.req, KEY))
        said = self.every_form_refused([KEY] + lists)
        self.assertIn("is of key `bakery`, not the file's `real`", said)
        self.assertFalse(os.path.lexists(os.path.join(self.req, "real", "STATUS.md")))

    def test_a_list_its_reader_refuses_and_two_lists_of_one_repo(self):
        lists = self.load("order")
        bad = self.write(os.path.join(self.tmp, "bad.json"), b"[]")
        said = self.refused([KEY, "--statements", bad], [KEY, "--statements", bad])
        self.assertIn("is no agentik.spec.statements/1 object", said)
        said = self.refused([KEY] + with_lists(lists * 2), [KEY] + with_lists(lists * 2))
        self.assertIn("two statements lists of the repo `oven-app`", said)

    def test_usage(self):
        lists = self.load("order")
        for argv in (["--check", KEY], ["--check"] + with_lists(lists), ["--check", "--write"],
                     [KEY, "--write"], [KEY, KEY], [KEY, "--nosuch"],
                     [KEY, "--statements"], ["--statements", "-", "--statements", "-"]):
            with self.subTest(argv=argv):
                self.refused(argv)
