"""Packet s5a-convert, the table of docs/spec-convert.md, "Priority to keyword": one case a row.

Each case is a small fixture in a temp git checkout named `kettle-app`, on `main`, that is its
own records holder, with a temp home and the user's git configuration switched off. A case
takes a requirements file in, runs `propose` and `accept` with the keyword the page's row gives,
writes the lines, and reads `status`. The rewording case has the weaker statement serve an id of
a second key too, and holds `accept`'s line, the lines to the successor, and a check with no key
that gives no finding.
"""

import json
import os
import re
import subprocess

from tests.test_s2_intake import LAUNCHER, Temp
from tests.test_s5a_convert_page import section
from tests._timing import scaled

KEYWORD = re.compile(r"`((?:MUST|SHOULD)(?: NOT)?|MAY)`")
HINT = "; agentik spec allocation --check"
SENTENCES = {
    "R1.1": "When a customer pays, the kiosk shall print a receipt.",
    "R1.2": "When a customer asks, the kiosk shall print a second receipt.",
    "R2.1": "When an order is ready, the kiosk shall show the order's number on the screen.",
    "R2.2": "When an order is ready, the kiosk shall ring a bell.",
    "R3.1": "When a customer pays, the kiosk shall add a stamp to the customer's loyalty card.",
    "R3.2": "When a customer has ten stamps, the kiosk shall offer a free tea.",
}


def table():
    """The rows of the page's table: the case cell to the keyword cell."""
    rows = {}
    for line in section("Priority to keyword"):
        cells = [c.strip() for c in line.strip("|").split("|")]
        if line.startswith("| ") and len(cells) == 3 and cells[0] not in ("case", "---"):
            rows[cells[0]] = cells[1]
    return rows


def requirements(key, groups, revision=1):
    """A requirements file of `key`: `groups` is (group, priority, ids)."""
    parts = ["---", "format: requirements/1", "key: %s" % key, "title: The %s" % key,
             "revision: %d" % revision, "status: ready", "---", "", "## Problem", "",
             "A tea kiosk takes orders at its counter.", "", "## Requirements"]
    for group, priority, ids in groups:
        parts += ["", "### %s: Group %s" % (group, group), "Priority: %s" % priority, ""]
        parts += ["- %s: %s" % (i, SENTENCES[i]) for i in ids]
    return "\n".join(parts) + "\n"


class Case(Temp):
    def setUp(self):
        Temp.setUp(self)
        self.repo = os.path.join(self.tmp, "kettle-app")
        os.makedirs(self.repo)
        for argv in (["init", "-q"], ["symbolic-ref", "HEAD", "refs/heads/main"]):
            subprocess.run(["git", "-C", self.repo] + argv, env=self.env, check=True,
                           stdin=subprocess.DEVNULL, timeout=scaled(30))
        self.rows = table()
        self.assertEqual(len(self.rows), 8, sorted(self.rows))

    def keyword(self, case, n=0):
        """The `n`th keyword the page's row for `case` gives."""
        found = KEYWORD.findall(self.rows[case])
        self.assertTrue(found, case)
        return found[n]

    def run_tool(self, *argv):
        return subprocess.run([LAUNCHER] + list(argv), cwd=self.repo, env=self.env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=scaled(60))

    def tool(self, *argv, code=0):
        p = self.run_tool(*argv)
        self.assertEqual(p.returncode, code, (argv, p.stdout, p.stderr))
        return p.stdout.decode("utf-8")

    def take(self, key, groups, revision=1):
        path = os.path.join(self.repo, "requirements", key + ".md")
        self.write(path, requirements(key, groups, revision))
        return self.tool("intake", "requirements/%s.md" % key)

    def record(self, *statements, title="Orders are served"):
        """A draft of `statements`, accepted: its number and accept's allocation line."""
        argv = ["propose", "--title", title, "--area", "Orders"]
        for s in statements:
            argv += ["--statement", s]
        said = self.tool(*argv)
        number = re.search(r"draft spec record (\d+)", said).group(1)
        return number, self.accept(number)

    def draft(self, *statements, title="Orders are served"):
        argv = ["propose", "--title", title, "--area", "Orders"]
        for s in statements:
            argv += ["--statement", s]
        return re.search(r"draft spec record (\d+)", self.tool(*argv)).group(1)

    def accept(self, number):
        p = self.run_tool("accept", number, "--source", "the product side")
        self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))
        mine = [x for x in p.stderr.decode("utf-8").split("\n")
                if x.startswith("accept: allocation: ")]
        return mine[0] if mine else None

    def line(self, key, *argv):
        self.tool("allocation", key, *argv)

    def states(self, key):
        obj = json.loads(self.tool("status", key, "--json"))
        return dict((i["id"], i["state"]) for i in obj["keys"][0]["ids"])

    def texts(self):
        obj = json.loads(self.tool("statements", "--json"))
        return dict((s["id"], s["text"]) for s in obj["statements"])

    def clean(self):
        p = self.run_tool("allocation", "--check")
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
        for line in p.stdout.decode("utf-8").split("\n")[:-1]:
            self.assertRegex(line, r"^allocation: [a-z]+ revision \d+: ")


class Row1And2ByPriority(Case):
    def test_a_must_ids_statement_takes_the_must_rows_keyword(self):
        word = self.keyword("an id of a `must` group")
        self.assertEqual(word, "MUST")
        self.take("orders", [("R1", "must", ["R1.1"])])
        n, _said = self.record("`kettle-app` %s print a receipt when an order is paid." % word)
        self.line("orders", "R1.1", "--to", "kettle-app/%s.1" % n)
        self.assertIn(" MUST ", self.texts()["%s.1" % n])
        self.assertEqual(self.states("orders"), {"R1.1": "specified"})
        self.clean()

    def test_a_should_ids_statement_takes_the_should_rows_keyword(self):
        word = self.keyword("an id of a `should` group")
        self.assertEqual(word, "SHOULD")
        self.take("orders", [("R2", "should", ["R2.1"])])
        n, _said = self.record("`kettle-app` %s show the number of each ready order." % word)
        self.line("orders", "R2.1", "--to", "kettle-app/%s.1" % n)
        self.assertIn(" SHOULD ", self.texts()["%s.1" % n])
        self.assertEqual(self.states("orders"), {"R2.1": "specified"})
        self.clean()


class Row3Could(Case):
    def test_a_could_id_is_deferred_and_one_scheduled_takes_should(self):
        cell = self.rows["an id of a `could` group"]
        self.assertIn("deferred with its reason", cell)
        word = self.keyword("an id of a `could` group")
        self.assertEqual(word, "SHOULD")
        self.take("orders", [("R3", "could", ["R3.1", "R3.2"])])
        self.line("orders", "R3.1", "--defer", "the card reader is not built")
        n, _said = self.record("`kettle-app` %s offer a free tea for ten stamps." % word)
        self.line("orders", "R3.2", "--to", "kettle-app/%s.1" % n)
        self.assertEqual(self.states("orders"), {"R3.1": "deferred", "R3.2": "specified"})
        self.clean()


class Row4May(Case):
    def test_a_may_statement_stands_beside_another_statement_of_its_id(self):
        case = "conduct a requirement permits and the code need not have"
        self.assertEqual(self.keyword(case), "MAY")
        self.assertIn("never its only one", self.rows[case])
        self.take("orders", [("R1", "must", ["R1.2"])])
        n, _said = self.record(
            "`kettle-app` %s print a second receipt when the customer asks."
            % self.keyword("an id of a `must` group"),
            "`kettle-app` MAY print the second receipt in a smaller font.")
        self.line("orders", "R1.2", "--to", "kettle-app/%s.1" % n, "--to", "kettle-app/%s.2" % n)
        self.assertEqual(self.states("orders"), {"R1.2": "specified"})
        self.clean()


class Row5Several(Case):
    def test_a_statement_serving_a_must_and_a_should_id_takes_the_stronger(self):
        case = "a statement that serves several ids"
        self.assertIn("strongest priority", self.rows[case])
        word = self.keyword("an id of a `must` group")
        self.take("orders", [("R1", "must", ["R1.1"]), ("R2", "should", ["R2.1"])])
        n, _said = self.record("`kettle-app` %s name the order's number on each receipt and "
                               "screen." % word)
        self.line("orders", "R1.1", "R2.1", "--to", "kettle-app/%s.1" % n)
        self.assertEqual(self.states("orders"), {"R1.1": "specified", "R2.1": "specified"})
        self.clean()


class Row6Weaker(Case):
    def test_a_weaker_statement_in_force_is_reworded_and_each_id_it_served_moves(self):
        case = "a statement in force weaker than a new id's priority"
        self.assertIn("(rewords A.B)", self.rows[case])
        self.assertEqual(self.keyword(case), "MUST")
        self.take("orders", [("R1", "must", ["R1.1"]), ("R2", "should", ["R2.1"])])
        self.take("menu", [("R2", "should", ["R2.2"])])
        weak = self.keyword("an id of a `should` group")
        n, said = self.record("`kettle-app` %s print a receipt when an order is paid." % weak)
        self.assertEqual(said, "accept: allocation: no id made suspect; 3 owed" + HINT)
        self.line("orders", "R2.1", "--to", "kettle-app/%s.1" % n)
        self.line("menu", "R2.2", "--to", "kettle-app/%s.1" % n)
        m = self.draft("`kettle-app` %s print a receipt when an order is paid. (rewords %s.1)"
                       % (self.keyword(case), n), title="Receipts are always printed")
        self.line("orders", "R1.1", "--to", "kettle-app/%s.1" % m)
        self.assertEqual(self.accept(m), "accept: allocation: suspect by this batch: "
                                         "menu R2.2, orders R2.1; 0 owed" + HINT)
        self.assertEqual(self.states("menu"), {"R2.2": "suspect"})
        self.line("orders", "R2.1", "--to", "kettle-app/%s.1" % m)
        self.line("menu", "R2.2", "--to", "kettle-app/%s.1" % m)
        self.clean()
        self.assertEqual(self.states("orders"), {"R1.1": "specified", "R2.1": "specified"})
        self.assertEqual(self.states("menu"), {"R2.2": "specified"})
        self.assertNotIn("%s.1" % n, self.texts())


class Row7Stronger(Case):
    def test_a_stronger_statement_in_force_serves_as_it_is(self):
        case = "a statement in force stronger than a new id's priority"
        self.assertIn("serves as it is", self.rows[case])
        self.take("orders", [("R1", "must", ["R1.1"]), ("R2", "should", ["R2.1"])])
        n, _said = self.record("`kettle-app` %s print a receipt that names the order's number."
                               % self.keyword("an id of a `must` group"))
        self.line("orders", "R1.1", "R2.1", "--to", "kettle-app/%s.1" % n)
        self.assertEqual(list(self.texts()), ["%s.1" % n])
        self.assertEqual(self.states("orders"), {"R1.1": "specified", "R2.1": "specified"})
        self.clean()


class Row8GroupChanged(Case):
    def test_a_raised_priority_puts_its_ids_in_the_delta_and_the_table_applies_again(self):
        case = "a group whose priority changes"
        self.assertIn("`group changed`", self.rows[case])
        self.take("orders", [("R2", "should", ["R2.1"])])
        n, _said = self.record("`kettle-app` %s show the number of each ready order."
                               % self.keyword("an id of a `should` group"))
        self.line("orders", "R2.1", "--to", "kettle-app/%s.1" % n)
        self.assertEqual(self.states("orders"), {"R2.1": "specified"})
        said = self.take("orders", [("R2", "must", ["R2.1"])], revision=2)
        self.assertIn("group changed: R2.1\n", said)
        self.assertEqual(self.states("orders"), {"R2.1": "owed"})
        m = self.draft("`kettle-app` %s show the number of each ready order. (rewords %s.1)"
                       % (self.keyword("a statement in force weaker than a new id's priority"),
                          n), title="Ready orders are always shown")
        self.line("orders", "R2.1", "--to", "kettle-app/%s.1" % m)
        self.assertEqual(self.accept(m), "accept: allocation: no id made suspect; 0 owed" + HINT)
        self.clean()
        self.assertEqual(self.states("orders"), {"R2.1": "specified"})
