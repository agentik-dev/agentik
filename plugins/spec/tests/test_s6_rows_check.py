"""`agentik spec allocation --check [<key>] [--statements FILE]... --rows FILE [--json]`: the
listing of each statement in force that a line in force of a checked key names and that no build
row names.

FILE is one `agentik.rows/1` object, the JSON of the tool that holds the build rows; here it is a
fixture, and no other tool is started. Every run of the verb is a child process in a temp home,
inside git checkouts the test makes under its temp folder, with the user's git configuration
switched off. A text is split on `\\n` alone.
"""

import json
import os
import subprocess

from tests.test_s2_intake import LAUNCHER, Temp
from tests.test_s4a_allocation_check import Check, closing
from tests.test_s4a_allocation_write import desk
from tests._timing import scaled

NO_CLOSED = "no row: closed rows not read, the file has no closed list"
MISSING = object()


def rows_object(rows, closed=MISSING):
    """An `agentik.rows/1` object of `rows`, each (row, state, statements), and of `closed`,
    each (row, statements), where it is given."""
    obj = {"schema": "agentik.rows/1", "ok": True, "root": "/x/history/rows", "home": "/x",
           "rows": [{"row": name, "repo": "app-a", "state": state, "level": "S3",
                     "statements": values, "next": "build"} for name, state, values in rows],
           "skipped": 0, "trains": 0, "asks": 0}
    if closed is not MISSING:
        obj["closed"] = [{"row": name, "repo": "app-a", "done": "2026-01-05",
                          "statements": values} for name, values in closed]
    return obj


class Rows(Check):
    """The desk key with every id but the held one on `counter/2.2`, and the loans key with R1.1
    on `counter/2.1` and `till/4.1`: three statements in force a line names."""

    def setUp(self):
        Check.setUp(self)
        self.take(desk(1))
        self.all_to("counter/2.2")
        self.write(os.path.join(self.req, "loans.md"), desk(1))
        p = self.run_tool("intake", "requirements/loans.md")
        self.assertEqual(p.returncode, 0, p.stderr)
        with open(os.path.join(self.req, "loans", "allocation.jsonl"), "wb") as fh:
            fh.write(self.allocation.line_bytes("loans", "R1.1", 1, "2026-12-01",
                                                {"statements": ["counter/2.1", "till/4.1"]}))
        self.a = self.stmts("counter", ["2.1", "2.2", "3.1", "3.2", "10.1"])
        self.b = self.stmts("till", ["4.1", "4.2"])
        self.lists = ["--statements", self.a, "--statements", self.b]

    def rows(self, rows, closed=MISSING, name="rows.json"):
        return self.write(os.path.join(self.tmp, name), json.dumps(rows_object(rows, closed)))

    def listed(self, code, *argv):
        """The `no row:` lines of a run, the closed rows' line among them."""
        return [x for x in self.checked(code, *argv).split("\n") if x.startswith("no row: ")]


class Line2WhatIsListed(Rows):
    def test_no_row_lists_each_named_statement_after_unallocated_and_before_the_counts(self):
        out = self.checked(1, *self.lists, "--rows", self.rows([("count-sent", "open", [])]))
        lines = out.split("\n")[:-1]
        self.assertEqual(lines[25:], [
            "unallocated: counter/3: counter/3.1 counter/3.2",
            "unallocated: counter/10: counter/10.1",
            "unallocated: till/4: till/4.2",
            NO_CLOSED,
            "no row: counter/2.1",
            "no row: counter/2.2",
            "no row: till/4.1",
            closing("desk", 1, allocated=26, held=1).strip(),
            closing("loans", 1, allocated=1, held=1, owed=25).strip()])
        self.assertEqual(len([x for x in lines if ": owed since" in x]), 25)
        self.assertTrue(all(": owed since" in x for x in lines[:25]), lines[:25])

    def test_a_statement_named_by_a_row_of_any_state_by_closed_or_by_two_rows_is_not_listed(self):
        for rows, closed, left in (
                ([("count-shown", "pushed", ["counter/2.1"])], [], ["counter/2.2", "till/4.1"]),
                ([("count-shown", "open", ["counter/2.1"])], [], ["counter/2.2", "till/4.1"]),
                ([("count-shown", "withdrawn", ["counter/2.1"])], [],
                 ["counter/2.2", "till/4.1"]),
                ([], [("count-kept", ["till/4.1"])], ["counter/2.1", "counter/2.2"]),
                ([("count-shown", "open", ["counter/2.2"]),
                  ("count-sent", "ready", ["counter/2.2"])], [], ["counter/2.1", "till/4.1"]),
                ([("count-shown", "open", ["counter/2.1", "counter/2.2", "app-c/7.1"])],
                 [("count-kept", ["till/4.1", "counter/2.2"])], [])):
            with self.subTest(rows=rows, closed=closed):
                self.assertEqual(self.listed(1, *self.lists, "--rows", self.rows(rows, closed)),
                                 ["no row: " + x for x in left])

    def test_no_closed_key_lists_by_rows_alone_and_says_so_only_where_it_lists(self):
        path = self.rows([("count-shown", "open", ["counter/2.1", "till/4.1"])])
        self.assertEqual(self.listed(1, *self.lists, "--rows", path),
                         [NO_CLOSED, "no row: counter/2.2"])
        path = self.rows([("count-shown", "open", ["counter/2.1", "till/4.1", "counter/2.2"])])
        self.assertEqual(self.listed(1, *self.lists, "--rows", path), [])
        obj = json.loads(self.checked(1, *self.lists, "--rows", path, "--json"))
        self.assertEqual((obj["no_row"], obj["closed_rows"]), ([], False))

    def test_a_statement_no_line_in_force_names_is_not_listed_whatever_the_rows(self):
        for rows in ([], [("count-shown", "open", ["counter/3.1"])]):
            with self.subTest(rows=rows):
                found = self.listed(1, *self.lists, "--rows", self.rows(rows, []))
                self.assertEqual(found, ["no row: counter/2.1", "no row: counter/2.2",
                                         "no row: till/4.1"])

    def test_a_statement_not_in_force_or_unread_is_not_listed(self):
        gone = self.stmts("counter", ["2.2", "3.1"], name="gone.json")
        out = self.checked(1, "--statements", gone, "--rows", self.rows([], []))
        self.assertIn("allocation: loans: R1.1: not in force: counter/2.1, not in counter's "
                      "list\n", out)
        self.assertIn("allocation: loans: R1.1: unread: till/4.1, no list of till given\n", out)
        self.assertEqual([x for x in out.split("\n") if x.startswith("no row: ")],
                         ["no row: counter/2.2"])


class Line3TheKeysRead(Rows):
    def test_with_a_key_only_its_lines_are_read_and_with_none_every_keys(self):
        path = self.rows([], [])
        for argv, code, left in ((["desk"], 0, ["counter/2.2"]),
                                 (["loans"], 1, ["counter/2.1", "till/4.1"]),
                                 ([], 1, ["counter/2.1", "counter/2.2", "till/4.1"])):
            with self.subTest(argv=argv):
                self.assertEqual(self.listed(code, *argv, *self.lists, "--rows", path),
                                 ["no row: " + x for x in left])
                obj = json.loads(self.checked(code, *argv, *self.lists, "--rows", path,
                                              "--json"))
                self.assertEqual(obj["no_row"], left)


class Line4TheExit(Rows):
    def test_the_exit_with_rows_is_the_exit_without_for_a_clean_check_and_one_with_a_finding(
            self):
        for argv, code in ((["desk"], 0), ([], 1)):
            for path in (self.rows([], []), self.rows([]),
                         self.rows([("count-shown", "open", ["counter/2.1", "counter/2.2",
                                                             "till/4.1"])])):
                with self.subTest(argv=argv, path=path):
                    without = self.checked(code, *argv, *self.lists)
                    with_ = self.checked(code, *argv, *self.lists, "--rows", path)
                    self.assertEqual([x for x in with_.split("\n")
                                      if not x.startswith("no row: ")], without.split("\n"))


class Line5TheJson(Rows):
    def test_json_with_rows_has_no_row_and_closed_rows_and_without_has_neither(self):
        without = self.checked(1, *self.lists, "--json")
        obj = json.loads(without)
        self.assertNotIn("no_row", obj)
        self.assertNotIn("closed_rows", obj)
        for closed, flag in ((MISSING, False), ([], True)):
            with self.subTest(closed=closed):
                path = self.rows([("count-shown", "open", ["counter/2.2"])], closed)
                obj = json.loads(self.checked(1, *self.lists, "--rows", path, "--json"))
                self.assertEqual((obj["no_row"], obj["closed_rows"]),
                                 (["counter/2.1", "till/4.1"], flag))
                self.assertEqual(list(obj)[-2:], ["no_row", "closed_rows"])
                del obj["no_row"], obj["closed_rows"]
                self.assertEqual(json.dumps(obj, ensure_ascii=True) + "\n", without)
        self.assertNotIn('"no_row"', self.checked(0, "desk", *self.lists, "--json"))


class Line7StandardInput(Rows):
    def run_stdin(self, data, *argv):
        return subprocess.run([LAUNCHER, "allocation", "--check"] + list(argv), cwd=self.repo,
                              env=self.env, input=data, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=scaled(60))

    def test_rows_dash_reads_standard_input(self):
        data = json.dumps(rows_object([("count-shown", "open", ["counter/2.2"])], [])).encode()
        p = self.run_stdin(data, "desk", *self.lists, "--rows", "-")
        self.assertEqual((p.returncode, p.stderr), (0, b""))
        self.assertEqual(p.stdout.decode("utf-8"), "unallocated: counter/3: counter/3.1 counter/3.2\n"
                         "unallocated: counter/10: counter/10.1\n"
                         "unallocated: till/4: till/4.2\n"
                         + closing("desk", 1, allocated=26, held=1))

    def test_rows_dash_beside_statements_dash_is_refused(self):
        for argv in (["--rows", "-", "--statements", "-"], ["--statements=-", "--rows=-"]):
            with self.subTest(argv=argv):
                self.usage("desk", *argv, said="read standard input once")


class Line1TheProof(Temp):
    """A records holder `hq` and one code checkout `app-a`, which names the folder
    `repos/app-a` of the holder in its local `agentik.records`. The key `area` holds R1.1; its
    line names two statements in force, `app-a/1.1` and `app-a/1.2`; a `.feature` test of the
    code checkout cites the first, and the one row of the rows file names it."""

    REQUIREMENTS = (
        "---\nformat: requirements/1\nkey: area\ntitle: The counter\nrevision: 1\n"
        "status: ready\n---\n\n## Problem\n\nA person cannot see how many times the button was "
        "pressed.\n\n## Requirements\n\n### R1: The count is shown\nPriority: must\n\n"
        "- R1.1: When the button is pressed, the system shall show the count.\n")

    def setUp(self):
        Temp.setUp(self)
        self.env.update(GIT_AUTHOR_NAME="Tester", GIT_COMMITTER_NAME="Tester",
                        GIT_AUTHOR_EMAIL="", GIT_COMMITTER_EMAIL="")
        self.hq = os.path.join(self.tmp, "hq")
        self.work = os.path.join(self.tmp, "app-a")
        for top in (self.hq, self.work):
            self.git(self.tmp, "init", "-q", os.path.basename(top))
            self.git(top, "symbolic-ref", "HEAD", "refs/heads/main")
        self.write(os.path.join(self.hq, "repos", "app-a", "README"), "the records of app-a\n")
        self.write(os.path.join(self.hq, "requirements", "area.md"), self.REQUIREMENTS)
        self.git(self.hq, "add", "repos", "requirements")
        self.git(self.hq, "commit", "-q", "-m", "the holder")
        self.write(os.path.join(self.work, "README"), "app-a\n")
        self.git(self.work, "add", "README")
        self.git(self.work, "commit", "-q", "-m", "the code")
        self.git(self.work, "config", "--local", "agentik.records",
                 os.path.join(self.hq, "repos", "app-a"))

    def git(self, cwd, *argv):
        p = subprocess.run(["git", "-C", cwd] + list(argv), env=self.env,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=scaled(30))
        self.assertEqual(p.returncode, 0, (argv, p.stderr))
        return p.stdout.decode("utf-8")

    def tool(self, *argv, code=0):
        p = subprocess.run([LAUNCHER] + list(argv), cwd=self.work, env=self.env,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=scaled(60))
        self.assertEqual(p.returncode, code, (argv, p.stdout, p.stderr))
        return p.stdout.decode("utf-8")

    def test_the_check_lists_the_second_statement_alone_and_status_reads_the_first_cited(self):
        self.tool("intake", os.path.join(self.hq, "requirements", "area.md"))
        self.tool("propose", "--title", "Count", "--area", "Count", "--statement",
                  "`app-a` MUST send the count when the button is pressed.", "--statement",
                  "`app-a` MUST keep the count when it restarts.")
        self.tool("accept", "1", "--source", "a build session")
        self.tool("allocation", "area", "R1.1", "--to", "app-a/1.1", "--to", "app-a/1.2")
        self.write(os.path.join(self.work, "features", "count.feature"),
                   "Feature: The count\n\n  @spec-1.1\n  Scenario: It is sent\n"
                   "    Then the count is sent\n")
        listed = os.path.join(self.tmp, "app-a.json")
        self.write(listed, self.tool("statements", "--json", "--all", "--proof", "--repo",
                                     self.work))
        rows = self.write(os.path.join(self.tmp, "rows.json"), json.dumps(rows_object(
            [("count-sent", "pushed", ["app-a/1.1"])], [])))
        out = self.tool("allocation", "--check", "area", "--statements", listed, "--rows", rows)
        self.assertEqual(out.split("\n"), [
            "no row: app-a/1.2",
            "allocation: area revision 1: 1 allocated, 0 by choices alone, 0 deferred, "
            "0 to a proposal, 0 held, 0 owed", ""])
        obj = json.loads(self.tool("allocation", "--check", "area", "--statements", listed,
                                   "--rows", rows, "--json"))
        self.assertEqual(obj["no_row"], ["app-a/1.2"])
        obj = json.loads(self.tool("status", "area", "--statements", listed, "--json"))
        proof = dict((s["statement"], s["proof"]["state"])
                     for s in obj["keys"][0]["ids"][0]["statements"])
        self.assertEqual(proof, {"app-a/1.1": "cited", "app-a/1.2": "uncited"})
