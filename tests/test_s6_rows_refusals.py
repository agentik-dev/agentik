"""The refusals of `agentik spec allocation --check ... --rows FILE`: each is exit 2 on one
stderr line, with the error object on stdout under `--json` and nothing listed, and the run
writes nothing. A rows file made before rows named their statements is refused, never read as
rows that name none.

Every run of the verb is a child process in a temp home, inside a git checkout the test makes
under its temp folder, with the user's git configuration switched off; the rows file is a
fixture.
"""

import json
import os

from tests.test_s4a_allocation_check import SCHEMA, Check
from tests.test_s4a_allocation_write import desk
from tests.test_s6_rows_check import rows_object

ROW = {"row": "count-shown", "repo": "app-b", "state": "pushed", "statements": ["app-b/1.1"]}


def changed(**top):
    """The rows object of one good row, its top-level keys replaced by `top`, a key whose value
    is None left out."""
    obj = rows_object([])
    obj["rows"] = [dict(ROW)]
    for key, value in top.items():
        if value is None:
            del obj[key]
        else:
            obj[key] = value
    return obj


def row(**keys):
    """One row of the good row's keys, replaced by `keys`, a key whose value is None left out."""
    found = dict(ROW)
    for key, value in keys.items():
        if value is None:
            del found[key]
        else:
            found[key] = value
    return found


class Refused(Check):
    def setUp(self):
        Check.setUp(self)
        self.take(desk(1))
        self.all_to("counter/1.1")
        self.a = self.stmts("counter", ["1.1"])

    def file(self, obj, name="rows.json"):
        data = obj if isinstance(obj, bytes) else json.dumps(obj).encode("utf-8")
        return self.write(os.path.join(self.tmp, name), data)

    def refused(self, *argv, said):
        """`usage` of the check, and the error object's message under --json."""
        self.usage("--statements", self.a, *argv, said=said)
        p = self.run_tool("allocation", "--check", "--json", "--statements", self.a, *argv)
        obj = json.loads(p.stdout)
        self.assertEqual(p.stdout.count(b"\n"), 1)
        self.assertNotIn("no_row", obj)
        self.assertIn(said, obj["error"]["message"])
        self.assertNotIn(b"Traceback", p.stderr)


class TheFile(Refused):
    def test_a_file_that_cannot_be_read(self):
        os.makedirs(os.path.join(self.tmp, "folder"))
        for path in (os.path.join(self.tmp, "absent.json"), os.path.join(self.tmp, "folder")):
            with self.subTest(path=path):
                self.refused("--rows", path, said=": cannot read the rows file (")

    def test_bytes_that_are_not_json(self):
        for data in (b"{not json", b'{"schema": "agentik.rows/1", "ok": true, "rows": []\xff}',
                     b"\xff\xfe{}"):
            with self.subTest(data=data):
                self.refused("--rows", self.file(data), said="rows.json is not JSON")

    def test_no_object_of_the_schema_or_ok_not_true(self):
        for obj in ([], "agentik.rows/1", changed(schema="agentik.rows/2"),
                    changed(schema=None), changed(ok=False), changed(ok=None), changed(ok=1),
                    changed(ok="true"),
                    {"schema": "agentik.spec.statements/1", "ok": True, "rows": []}):
            with self.subTest(obj=obj):
                self.refused("--rows", self.file(obj),
                             said="rows.json is no agentik.rows/1 object")


class TheLists(Refused):
    def test_rows_or_closed_that_is_no_list(self):
        for key, value in (("rows", {"count-shown": ROW}), ("rows", None), ("rows", "x"),
                           ("closed", {}), ("closed", "count-kept"), ("closed", 0)):
            with self.subTest(key=key, value=value):
                obj = changed(**{key: value})
                self.refused("--rows", self.file(obj), said="rows.json: `%s` is no list" % key)

    def test_a_row_that_is_no_object(self):
        for key in ("rows", "closed"):
            for value in ("count-shown", ["app-b/1.1"], None, 3):
                with self.subTest(key=key, value=value):
                    obj = changed(**{key: [ROW, value]})
                    self.refused("--rows", self.file(obj),
                                 said="rows.json: row 2 of `%s` is no object" % key)


class TheStatementsCell(Refused):
    def test_a_row_with_no_statements_key_is_refused_never_read_as_none(self):
        for key in ("rows", "closed"):
            with self.subTest(key=key):
                obj = changed(**{key: [row(statements=None)]})
                self.refused("--rows", self.file(obj), said="rows.json: row `count-shown` of "
                                                            "`%s` has no `statements` key" % key)
        obj = changed(rows=[ROW, row(row=None, statements=None)])
        self.refused("--rows", self.file(obj),
                     said="rows.json: row 2 of `rows` has no `statements` key")

    def test_a_statements_that_is_no_list(self):
        for value in ("app-b/1.1", {"app-b/1.1": True}, 1):
            for key in ("rows", "closed"):
                with self.subTest(value=value, key=key):
                    obj = changed(**{key: [row(statements=value)]})
                    self.refused("--rows", self.file(obj),
                                 said="rows.json: row `count-shown` of `%s`: `statements` is "
                                      "no list" % key)

    def test_a_value_that_is_no_statement(self):
        for value, shown in (("app-a/1", "app-a/1"), (3, "3"), (1.5, "1.5"), (None, "null"),
                             (["app-a/1.1"], '["app-a/1.1"]'), ("app-a/1.1 ", "app-a/1.1 "),
                             ("1.1", "1.1"), ("app-a/1.1/2", "app-a/1.1/2")):
            with self.subTest(value=value):
                obj = changed(rows=[row(statements=["app-b/1.1", value])])
                self.refused("--rows", self.file(obj),
                             said="rows.json: row `count-shown` of `rows`: `%s` is not of the "
                                  "form <repo>/<N.K>" % shown)


class TheOption(Refused):
    def test_rows_twice_no_value_and_standard_input_twice(self):
        good = self.file(changed())
        self.refused("--rows", good, "--rows", good,
                     said="--rows is given twice; agentik spec allocation --help")
        self.refused("--rows", said="--rows needs a value; agentik spec allocation --help")
        self.refused("--rows", "--dry-run", said="--rows needs a value and the next word is "
                                                 "`--dry-run`")
        for argv in (["--rows", "-", "--statements", "-"], ["--statements=-", "--rows=-"]):
            with self.subTest(argv=argv):
                self.refused(*argv, said="--rows - and --statements - read standard input "
                                         "once, and it is given to both")

    def test_the_writers_form_takes_no_rows(self):
        good = self.file(changed())
        before = self.snapshot()
        for extra in ([], ["--json"]):
            with self.subTest(extra=extra):
                p = self.run_tool("allocation", "desk", "R1.1", "--to", "counter/1.1", "--rows",
                                  good, *extra)
                self.assertEqual(p.returncode, 2, p.stderr)
                self.assertEqual(p.stderr, b"allocation: no option `--rows` here; agentik spec "
                                           b"allocation --help\n")
                if extra:
                    obj = json.loads(p.stdout)
                    self.assertEqual((obj["schema"], obj["ok"]),
                                     ("agentik.spec.allocation-write/1", False))
                else:
                    self.assertEqual(p.stdout, b"")
        self.assertEqual(self.snapshot(), before)

    def test_a_good_file_is_read_and_the_check_is_as_without_it(self):
        good = self.file(changed())
        out = self.checked(0, "--statements", self.a, "--rows", good)
        self.assertEqual([x for x in out.split("\n") if not x.startswith("no row: ")],
                         self.checked(0, "--statements", self.a).split("\n"))
        self.assertIn("\nno row: counter/1.1\n", out)
        obj = json.loads(self.checked(0, "--statements", self.a, "--rows", good, "--json"))
        self.assertEqual((obj["schema"], obj["no_row"], obj["closed_rows"]),
                         (SCHEMA, ["counter/1.1"], False))
