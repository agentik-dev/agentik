"""Packet s4d-status, item 5 (R7): the desk fixture's two lists hold the proof, and its
`STATUS.md` is what the fixture's commands give; the three closing cases under `answers/` read,
through `status`, an open proposal, one closed `removed` and one closed.

The lists' proof is made by `proved`, which the first test runs over each list less its proof.
Every run is a child process in a temp git checkout with a temp home and the user's git
configuration switched off.

    PYTHONPATH=plugin/lib python3 -m tests.test_s4d_desk    # writes the lists' proof again
"""

import json
import os

from tests import test_s4a_allocation_fixture as fixture
from tests import test_s4c_fixtures as answers
from tests.test_s2_intake import DESK, Checkout

STATUS = os.path.join(DESK, "STATUS.md")
# each statement's proof word where it is not `proven`; `uncited` expects no proof
PROOF = {"counter-app": {"2.2": "cited", "2.4": "uncited", "3.4": "contradicted",
                         "5.1": "pending"},
         "till-service": {"2.2": "cited", "4.2": "uncited"}}


def proved(obj):
    """The list `obj` with each statement's proof, as `statements --proof --results` gives it
    for one result file: a citing test in `features/<area>.feature` for each statement but one
    that expects no proof."""
    words = PROOF[obj["repo"]]
    for n, s in enumerate(obj["statements"]):
        word = words.get(s["id"], "proven")
        tests = [] if word == "uncited" else [
            {"path": "features/%s.feature" % s["area"].lower().replace(" ", "-"),
             "line": 3 + 4 * n, "failed": word == "contradicted"}]
        s["proof"] = {"state": word, "expected": word != "uncited", "tests": tests}
    obj["results"] = 1
    return obj


def without_proof(data):
    obj = json.loads(data)
    for s in obj["statements"]:
        s.pop("proof", None)
    obj.pop("results", None)
    return obj


def text_of(obj):
    return (json.dumps(obj, indent=2) + "\n").encode("utf-8")


class TheDesk(Checkout):
    """The lists' proof, and the `STATUS.md` the fixture's commands give."""

    setUp = fixture.TheFixture.setUp
    check = fixture.TheFixture.check

    def test_each_list_is_its_records_with_the_proof(self):
        for path in fixture.LISTS:
            with self.subTest(path=os.path.basename(path)):
                data = self.read(path)
                self.assertEqual(text_of(proved(without_proof(data))), data)
                words = set(s["proof"]["state"] for s in json.loads(data)["statements"])
                self.assertLessEqual({"proven", "cited", "uncited"}, words)

    def test_the_fixtures_commands_give_its_status_file(self):
        fixture.TheFixture.test_the_writers_commands_give_the_fixtures_bytes(self)
        lists = [w for f in fixture.LISTS for w in ("--statements", f)]
        p = self.run_tool("status", "loans", "--write", *lists)
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
        with open(STATUS, "rb") as fh:
            want = fh.read()
        self.assertEqual(self.read(os.path.join(self.keydir, "STATUS.md")), want)
        text = want.decode("utf-8")
        for part in ("## States", "## Closed proposals"):
            self.assertIn("\n%s\n" % part, text)
        self.assertNotIn("## Not read", text)


class TheClosingCases(answers.Folder):
    """s4c's closing cases, taken in, read through `status --json`."""

    def proposals(self, name):
        self.load(name)
        self.intake_()
        obj = json.loads(self.tool(0, "status", "kiln", "--json", "--statements", self.list))
        key = obj["keys"][0]
        return (dict((p["id"], p["kind"]) for p in key["proposals"]),
                dict((p["id"], p["closed"]) for p in key["closed"]))

    def test_a_line_dropped_before_any_intake_reads_open(self):
        opened, closed = self.proposals("dropped")
        self.assertEqual((opened, closed), ({"P1": "question"}, {}))

    def test_a_proposal_whose_ids_are_all_removed_reads_closed_removed(self):
        opened, closed = self.proposals("removed-ids")
        self.assertEqual(closed, {"P1": "removed"})
        self.assertNotIn("P1", opened)

    def test_a_line_that_stays_after_its_close_reads_closed(self):
        opened, closed = self.proposals("stays")
        self.assertEqual((opened, closed), ({}, {"P1": "answered"}))
        page = self.tool(0, "status", "kiln", "--statements", self.list)
        self.assertIn("\n## Closed proposals\n", page)
        self.assertNotIn("\n## Open proposals\n", page)


if __name__ == "__main__":
    for path in fixture.LISTS:
        with open(path, "rb") as fh:
            obj = without_proof(fh.read())
        with open(path, "wb") as fh:
            fh.write(text_of(proved(obj)))
