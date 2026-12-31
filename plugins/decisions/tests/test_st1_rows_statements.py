"""st1 (hq line 8e0550f21c5f): a build row's `statements` item, `<repo>/<N.K>` comma
separated, read into each row's `statements` key of `rows --json`; `rows check` names a token
it cannot read; `rows --json --closed` lists the closed rows with theirs. Every home, repo and
row is made here under the temp folder, with made-up names."""

import io
import json
import os

import decisions
from decisions.rows import KEYS, SCHEMA
from tests.test_rw2_rows import Rows

TOKEN = "statements cell: `%s` is not <repo>/<N.K>"
MASK = "@TMP@"

# Row 2: the pin's (7c67013) bytes on `pinned()`'s fixture, the temp folder as MASK, each
# (exit, stdout); captured by running the pin's checkout on this fixture.
PIN_JSON = (0, ("{\n"
                '  "schema": "agentik.rows/1",\n'
                '  "ok": true,\n'
                '  "root": "@TMP@/orchard-hq/history/rows",\n'
                '  "home": "@TMP@/orchard-hq",\n'
                '  "rows": [\n'
                "    {\n"
                '      "row": "p0-cart",\n'
                '      "repo": "pear",\n'
                '      "level": "S3",\n'
                '      "from": "design/09 section 2",\n'
                '      "depends_on": [],\n'
                '      "waits": [],\n'
                '      "state": "briefed",\n'
                '      "stale": [],\n'
                '      "branch": "p0-cart",\n'
                '      "worktree": null,\n'
                '      "tip": null,\n'
                '      "dirty": null,\n'
                '      "past": null,\n'
                '      "record": "row.md",\n'
                '      "head": null,\n'
                '      "gate": null,\n'
                '      "ruling": null,\n'
                '      "owed": 1,\n'
                '      "next": {\n'
                '        "text": "@TMP@/orchard-hq/history/rows/p0-cart/brief.md",\n'
                '        "command": null\n'
                "      },\n"
                '      "cut": null,\n'
                '      "asks": []\n'
                "    },\n"
                "    {\n"
                '      "row": "p1-live",\n'
                '      "repo": "pear",\n'
                '      "level": "S3",\n'
                '      "from": "design/09 section 2",\n'
                '      "depends_on": [],\n'
                '      "waits": [],\n'
                '      "state": "built",\n'
                '      "stale": [],\n'
                '      "branch": "p1-live",\n'
                '      "worktree": null,\n'
                '      "tip": "f84b22904c7edf88b603640caeffa47da976f168",\n'
                '      "dirty": null,\n'
                '      "past": 0,\n'
                '      "record": "build-1.md",\n'
                '      "head": "f84b22904c7edf88b603640caeffa47da976f168",\n'
                '      "gate": {\n'
                '        "id": "20261113-0001",\n'
                '        "exit": 0\n'
                "      },\n"
                '      "ruling": null,\n'
                '      "owed": 1,\n'
                '      "next": {\n'
                '        "text": "review 1: 388cb8b..f84b229",\n'
                '        "command": null\n'
                "      },\n"
                '      "cut": null,\n'
                '      "asks": []\n'
                "    },\n"
                "    {\n"
                '      "row": "p6-gone",\n'
                '      "repo": "pear",\n'
                '      "level": "S3",\n'
                '      "from": "design/09 section 2",\n'
                '      "depends_on": [],\n'
                '      "waits": [],\n'
                '      "state": "built",\n'
                '      "stale": [\n'
                '        "branch p6-gone is gone and no merge names it"\n'
                "      ],\n"
                '      "branch": "p6-gone",\n'
                '      "worktree": null,\n'
                '      "tip": null,\n'
                '      "dirty": null,\n'
                '      "past": null,\n'
                '      "record": "build-1.md",\n'
                '      "head": "a3830851ecd78529d579a47dce9280ace1ffbcba",\n'
                '      "gate": {\n'
                '        "id": "20261113-0001",\n'
                '        "exit": 0\n'
                "      },\n"
                '      "ruling": null,\n'
                '      "owed": 1,\n'
                '      "next": {\n'
                '        "text": "review 1: ?..a383085",\n'
                '        "command": null\n'
                "      },\n"
                '      "cut": null,\n'
                '      "asks": []\n'
                "    }\n"
                "  ],\n"
                '  "skipped": [],\n'
                '  "trains": [],\n'
                '  "asks": []\n'
                "}\n"))
PIN_TEXT = (0, ("p0-cart  S3 pear  briefed  next: @TMP@/orchard-hq/history/rows/p0-cart/brief.md\n"
                "p1-live  S3 pear  built  tip f84b229  gate 20261113-0001 exit 0  next: review 1: 388cb8b..f84b229\n"
                "p6-gone  S3 pear  built  gate 20261113-0001 exit 0  next: review 1: ?..a383085\n"
                "  stale: branch p6-gone is gone and no merge names it\n"))
PIN_CHECK = (1, ("p6-gone  stale: branch p6-gone is gone and no merge names it\n"
                 "checked 4 rows under @TMP@/orchard-hq/history/rows: 1 stale\n"))
PIN_LINES = (0, "")


class Stated(Rows):
    """Rows with a `statements` item in row.md's first table."""

    def stated(self, name, cell, **kw):
        self.row(name, **kw)
        path = os.path.join(self.root, name, "row.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text.replace("| done |", "| statements | %s |\n| done |" % cell, 1))

    def masked(self, *argv):
        code, out, _err = self.rows(*argv)
        return code, out.replace(os.path.realpath(self.tmp), MASK).replace(self.tmp, MASK)

    def json_of(self, *argv, code=0):
        got_code, out, err = self.rows(*argv)
        self.assertEqual(got_code, code, out + err)
        return json.loads(out)

    def pinned(self):
        """Open rows (one with no build, one built, one whose branch is gone), a closed row
        and a withdrawn one, none with a `statements` item."""
        self.row("p0-cart")
        self.row("p1-live", branch="p1-live")
        self.build("p1-live", 1, self.on_branch("p1-live"))
        self.row("p6-gone")
        self.build("p6-gone", 1, self.pear_plain)
        self.row("p2-done", done="2026-11-10 %s" % self.p2_merge[:12])
        self.row("p5-quiet", done="withdrawn 2026-11-01: dropped")


class R1Cell(Stated):

    def test_r1_two_tokens_in_order_a_repeat_kept(self):
        self.stated("p0-cart", "`spoold/3.1`, spoold/1.2")
        self.stated("p1-live", "spoold/3.1,spoold/3.1 , relayd/10.12")
        got = self.view()
        self.assertEqual(got["p0-cart"]["statements"], ["spoold/3.1", "spoold/1.2"])
        self.assertEqual(got["p1-live"]["statements"],
                         ["spoold/3.1", "spoold/3.1", "relayd/10.12"])
        self.assertEqual(got["p0-cart"]["stale"], [])

    def test_r1_no_item_none_and_empty_give_an_empty_list(self):
        self.row("p0-cart")
        self.stated("p1-live", "none")
        self.stated("p3-basket", "NONE")
        self.stated("p4-crate", "")
        got = self.view()
        for name in ("p0-cart", "p1-live", "p3-basket", "p4-crate"):
            self.assertEqual(got[name]["statements"], [], name)
            self.assertEqual(got[name]["stale"], [], name)


class R2Json(Stated):

    def test_r2_the_key_is_last_after_asks_and_the_schema_holds(self):
        self.stated("p0-cart", "spoold/3.1")
        got = self.json_of("--json")
        self.assertEqual(got["schema"], SCHEMA)
        self.assertEqual(SCHEMA, "agentik.rows/1")
        self.assertEqual(KEYS[-2:], ("asks", "statements"))
        self.assertEqual(tuple(got["rows"][0]), KEYS)
        self.assertNotIn("closed", got)


class R3Check(Stated):

    def test_r3_a_token_not_read_is_stale_on_an_open_row(self):
        self.stated("p0-cart", "spoold/3.1, spoold, spoold/x.1")
        got = self.view()["p0-cart"]
        self.assertEqual(got["statements"], ["spoold/3.1"])
        self.assertEqual(got["stale"], [TOKEN % "spoold", TOKEN % "spoold/x.1"])
        code, out = self.checked()
        self.assertEqual(code, 1, out)
        self.assertIn("p0-cart  stale: " + TOKEN % "spoold", out.splitlines())
        self.assertIn(": 1 stale", out)
        code, out, _err = self.rows()
        self.assertEqual(code, 0)
        self.assertIn("  stale: " + TOKEN % "spoold/x.1", out.splitlines())

    def test_r3_a_closed_row_that_check_walks(self):
        self.stated("p2-done", "spoold/3.1, 3.1", done="2026-11-10 %s" % self.p2_merge[:12])
        code, out = self.checked()
        self.assertEqual(code, 1, out)
        self.assertIn("p2-done  stale: " + TOKEN % "3.1", out.splitlines())
        got = self.json_of("check", "--json", code=1)
        self.assertEqual(got["stale"], [{"row": "p2-done", "what": TOKEN % "3.1"}])


class R4Closed(Stated):

    def test_r4_closed_rows_with_no_git_read_and_no_repo_lookup(self):
        self.stated("p0-cart", "spoold/1.1")
        self.stated("p2-done", "spoold/3.1, bad", done="2026-11-10 %s" % self.p2_merge[:12])
        self.stated("p7-far", "relayd/2.2", repo="nowhere", done="2026-11-09 abc1234 landed")
        self.row("p8-shelf", repo="nowhere", done="2026-11-08")
        self.stated("p9-dropped", "spoold/9.9", done="withdrawn 2026-11-01: dropped")
        got = self.json_of("--json", "--closed")
        self.assertEqual(list(got)[-1], "closed")
        self.assertEqual(got["closed"], [
            {"row": "p2-done", "repo": "pear",
             "done": {"date": "2026-11-10", "sha": self.p2_merge[:12]},
             "statements": ["spoold/3.1"]},
            {"row": "p7-far", "repo": "nowhere", "done": {"date": "2026-11-09", "sha": "abc1234"},
             "statements": ["relayd/2.2"]},
            {"row": "p8-shelf", "repo": "nowhere", "done": {"date": "2026-11-08", "sha": None},
             "statements": []}])
        self.assertEqual(got["skipped"], [])
        self.assertEqual([r["row"] for r in got["rows"]], ["p0-cart"])
        plain = self.json_of("--json")
        self.assertNotIn("closed", plain)
        plain["closed"] = got["closed"]
        self.assertEqual(plain, got)

    def test_r4_closed_goes_with_json_alone(self):
        self.row("p0-cart")
        for argv in (("--closed",), ("check", "--closed"), ("--closed", "--handbacks"),
                     ("--closed", "--lines"), ("close", "p0-cart", "--closed")):
            code, out, err = self.rows(*argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("--closed", out + err, argv)
        for argv in (("check", "--closed"), ("--closed", "--handbacks"),
                     ("--closed", "--lines"), ("close", "p0-cart", "--closed")):
            got = self.json_of("--json", *argv, code=2)
            self.assertEqual((got["schema"], got["ok"]), (SCHEMA, False), argv)
            self.assertEqual(got["error"]["code"], "usage", argv)
            self.assertIn("--closed", got["error"]["message"], argv)
        with open(os.path.join(self.root, "p0-cart", "row.md"), encoding="utf-8") as handle:
            self.assertIn("| done |  |", handle.read())


class R5Help(Stated):

    def test_r5_the_help_names_closed_and_the_item(self):
        out = io.StringIO()
        self.assertEqual(decisions.main(["rows", "--help"], out=out, err=io.StringIO()), 0)
        lines = out.getvalue().splitlines()
        self.assertEqual(len([line for line in lines if "--json --closed" in line]), 1, lines)
        self.assertEqual(len([line for line in lines if "`statements`" in line]), 1, lines)
        self.assertTrue(all(len(line) <= 100 for line in lines))


class AtThePin(Stated):
    """Row 2: with no `statements` item, every output is the pin's but for one
    `"statements": []` a row of `--json`."""

    def setUp(self):
        super().setUp()
        self.pinned()

    def test_json_is_the_pins_but_for_an_empty_list_a_row(self):
        code, out = self.masked("--json")
        got = json.loads(out)
        for row in got["rows"]:
            self.assertEqual(row.pop("statements", []), [])
        self.assertEqual((code, json.dumps(got, ensure_ascii=False, indent=2) + "\n"), PIN_JSON)

    def test_text_check_and_lines_are_the_pins(self):
        self.assertEqual(self.masked(), PIN_TEXT)
        self.assertEqual(self.masked("check"), PIN_CHECK)
        self.assertEqual(self.masked("--lines"), PIN_LINES)
