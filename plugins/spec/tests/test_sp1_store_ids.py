"""Row sp1 R1, R2 and R6: a component store's id is `<repo>-<name>`, and every verb that prints
or takes a store id uses it.

`R` is a git repository under the test's temp folder (the fixture of `test_mr2_store_lookup`):
its `.claude-plugin/marketplace.json` registers `./plugins/a/plugin` and `./plugins/b/plugin`,
each folder holds a store, and the top holds a third. `<repo>` is `R`, the main checkout's
folder, so the component stores are `R-a` and `R-b` and the top's is `R`. A records holder
`hq` holds the key `area`, its one sentence R1.1 met by one statement of each component store.
The verbs run as child processes in a temp home with git's user configuration switched off.
"""

import json
import os
import subprocess
import unittest

from tests import test_mr2_store_lookup as mr2
from tests.test_fx6_convert_two_repos import REVISION_1

CHECK_LINE = "accept: allocation: "
CHECK_END = "; agentik spec allocation --check"


class Stores(mr2.Fixture):
    """The two registered component stores, the top's store, an unregistered store at
    `other/c`, and the records holder with the key `area` taken in."""

    TEXT = {"plugins/a": "- 1.1 `alpha` MUST answer `ping` with `pong`.\n",
            "plugins/b": "- 1.1 `beta` MUST answer `ping` with `pong`.\n",
            "": "- 1.1 `topd` MUST answer `ping` with `pong`.\n",
            "other/c": "- 1.1 `gamma` MUST answer `ping` with `pong`.\n"}
    MARKET = mr2.REGISTERED

    run_tool = mr2.TwoStores.run_tool
    ok = mr2.TwoStores.ok
    propose = mr2.TwoStores.propose
    store_at = mr2.TwoStores.store_at

    def setUp(self):
        super().setUp()
        self.market(self.MARKET)
        for rel, lines in self.TEXT.items():
            self.store_at(rel, lines, "Ping %s" % lines.split("`")[1])
        self.hq = os.path.join(self.tmp, "hq")
        os.makedirs(os.path.join(self.hq, "repos", "R"))
        self.git(self.hq, "init", "-q", "-b", "main")
        self.write(os.path.join(self.hq, "repos", "R", "README"), "the records of R\n")
        self.write(os.path.join(self.hq, "requirements", "area.md"), REVISION_1)
        self.git(self.hq, "add", "repos", "requirements")
        self.git(self.hq, "commit", "-q", "-m", "the holder")
        self.git(self.repo, "config", "--local", "agentik.records",
                 os.path.join(self.hq, "repos", "R"))
        self.lists = os.path.join(self.tmp, "lists")
        os.makedirs(self.lists)

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def answer(self, rel, *more):
        return json.loads(self.ok(self.path(rel) if rel else self.repo, "statements", "--json",
                                  *more))

    def list_of(self, rel):
        """The `statements --json --all` list of the store `rel` reads, as a file."""
        path = os.path.join(self.lists, rel.replace("/", "-") + ".json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(self.ok(self.path(rel), "statements", "--json", "--all"))
        return path

    def taken_in(self):
        p = self.run_tool(self.hq, "intake", "requirements/area.md")
        self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))


class TheIds(Stores):
    def test_each_component_store_is_repo_dash_name_and_the_top_keeps_repo(self):
        for rel, repo, word in (("plugins/a", "R-a", "alpha"), ("plugins/b", "R-b", "beta"),
                                ("plugins/a/plugin/lib", "R-a", "alpha"),
                                ("", "R", "topd"), ("other/c", "R", "topd")):
            with self.subTest(rel=rel):
                os.makedirs(self.path(rel), exist_ok=True)
                got = self.answer(rel, "--all")
                self.assertEqual(got["repo"], repo)
                self.assertEqual([(s["repo"], s["id"]) for s in got["statements"]],
                                 [(repo, "1.1")])
                self.assertIn(word, got["statements"][0]["text"])
                self.assertEqual(got["removed"], [])

    def test_a_repo_option_names_the_top_store_and_its_id(self):
        got = self.answer("plugins/a", "--repo", self.path("plugins/a"))
        self.assertEqual((got["repo"], got["statements"][0]["repo"]), ("R", "R"))
        self.assertEqual(self.answer("plugins/a")["repo"], "R-a")

    def test_with_no_marketplace_the_folder_reads_the_top_and_keeps_repo(self):
        self.assertEqual(self.answer("plugins/a")["repo"], "R-a")
        os.unlink(self.path(".claude-plugin", "marketplace.json"))
        got = self.answer("plugins/a")
        self.assertEqual((got["repo"], [s["repo"] for s in got["statements"]]), ("R", ["R"]))
        self.assertIn("topd", got["statements"][0]["text"])


class TheLetterCase(Stores):
    """The marketplace registers `./plugins/Alpha/plugin`; the folder is `plugins/alpha`. On a
    volume that ignores letter case the lookup finds the store, and its id keeps the case the
    folder's listing gives."""

    TEXT = {"plugins/alpha": "- 1.1 `alpha` MUST answer `ping` with `pong`.\n",
            "": "- 1.1 `topd` MUST answer `ping` with `pong`.\n"}
    MARKET = ["./plugins/Alpha/plugin"]

    def test_the_id_takes_the_folders_name_as_listed(self):
        if not os.path.isdir(self.path("plugins", "ALPHA")):
            self.skipTest("the temp folder's volume tells letter case apart")
        self.assertEqual(os.listdir(self.path("plugins")), ["alpha"])
        for rel in ("plugins/alpha", "plugins/Alpha"):
            with self.subTest(rel=rel):
                got = self.answer(rel)
                self.assertEqual(got["repo"], "R-alpha")
                self.assertIn("alpha", got["statements"][0]["text"])


class TheAllocation(Stores):
    """Two component stores' lists in one allocation, the check, `status` and `accept`'s
    line, each naming the statements `R-a/1.1` and `R-b/1.1`."""

    def setUp(self):
        super().setUp()
        # a second record of `R-b`, which no line names
        number = self.propose(self.path("plugins/b"), "- 2.1 `beta` SHOULD log `ping`.\n",
                              title="Log")
        self.ok(self.path("plugins/b"), "accept", str(number), "--source", mr2.SOURCE)
        self.taken_in()
        self.given = []
        for rel in ("plugins/a", "plugins/b"):
            self.given += ["--statements", self.list_of(rel)]

    def allocate(self):
        p = self.run_tool(self.path("plugins/a"), "allocation", "area", "R1.1", "--to",
                          "R-a/1.1", "--to", "R-b/1.1", "--choice", "R-a/1")
        self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))

    def test_the_line_names_both_stores_and_the_check_reads_both_lists(self):
        self.allocate()
        with open(os.path.join(self.hq, "requirements", "area", "allocation.jsonl"),
                  encoding="utf-8") as fh:
            line = json.loads(fh.read().split("\n")[-2])
        self.assertEqual((line["statements"], line["choices"]), (["R-a/1.1", "R-b/1.1"],
                                                                 ["R-a/1"]))
        p = self.run_tool(self.path("plugins/a"), "allocation", "--check", "area", *self.given)
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
        self.assertEqual(p.stdout.decode("utf-8"),
                         "unallocated: R-b/2: R-b/2.1\n"
                         "allocation: area revision 1: 1 allocated, 0 by choices alone, "
                         "0 deferred, 0 to a proposal, 0 held, 0 owed\n")
        got = json.loads(self.ok(self.path("plugins/b"), "allocation", "--check", "area",
                                 "--json", *self.given))
        self.assertEqual(got["lists"], ["R-a", "R-b"])
        self.assertEqual(got["unallocated"], [{"repo": "R-b", "record": 2,
                                               "statements": ["R-b/2.1"]}])

    def test_status_reads_both_lists_and_names_a_component_store_with_no_list(self):
        self.allocate()
        out = self.ok(self.path("plugins/a"), "status", "area", *self.given)
        self.assertIn("| R1.1 | specified | R-a/1.1 (not read), R-b/1.1 (not read) |\n", out)
        for rel, own, other in (("plugins/a", "R-a", "R-b"), ("plugins/b", "R-b", "R-a")):
            with self.subTest(rel=rel):
                got = json.loads(self.ok(self.path(rel), "status", "area", "--json"))
                self.assertEqual((got["lists"], got["unread"]), ([own], [other]))
                p = self.run_tool(self.path(rel), "status", "area", "--write")
                self.assertEqual((p.returncode, p.stdout), (2, b""))
                self.assertEqual(p.stderr.decode("utf-8"),
                                 "status: key `area`: a line in force names the repo `%s`, and "
                                 "no list of it is given; give it with --statements\n" % other)

    def test_accepts_line_names_the_id_a_component_batch_makes_suspect(self):
        self.allocate()
        here = self.path("plugins/a")
        number = self.propose(here, "- 2.1 `alpha` MUST answer `ping` with `pong` at once. "
                                    "(rewords 1.1)\n", title="Ping soon")
        p = self.run_tool(here, "accept", str(number), "--preview")
        self.assertEqual(p.returncode, 0, p.stderr)
        line = [ln for ln in p.stderr.decode("utf-8").split("\n") if ln.startswith(CHECK_LINE)]
        self.assertEqual(line, [CHECK_LINE + "suspect by this batch: area R1.1; 0 owed"
                                + CHECK_END])
        # the same draft's number in `R-b` makes nothing suspect
        there = self.path("plugins/b")
        number = self.propose(there, "- 3.1 `beta` MUST answer `ping` with `pong` at once. "
                                     "(rewords 2.1)\n", title="Ping soon")
        p = self.run_tool(there, "accept", str(number), "--preview")
        line = [ln for ln in p.stderr.decode("utf-8").split("\n") if ln.startswith(CHECK_LINE)]
        self.assertEqual(line, [CHECK_LINE + "no id made suspect; 0 owed" + CHECK_END])


if __name__ == "__main__":
    unittest.main()
