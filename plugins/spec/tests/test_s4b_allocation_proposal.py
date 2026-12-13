"""Packet s4b-raise, the allocation (R6, R7): `allocation <key> <id>... --proposal P<n>` and the
check's finding `no proposal`.

Every run of the verb is a child process in a temp home, inside a git checkout the test makes
under its temp folder, with the user's git configuration switched off. Each refusal leaves the
temp folder's listing and bytes as they were.
"""

import json
import os

from tests.test_s2_intake import desk
from tests.test_s4a_allocation_check import ALL_BUT_HELD, Check, closing
from tests.test_s4b_proposals_reader import props

DATE = "2026-12-01"
REST = [x for x in ALL_BUT_HELD if x not in ("R1.4", "R1.5")]


class Proposal(Check):
    def setUp(self):
        Check.setUp(self)
        self.p = props()
        self.plog = os.path.join(self.keydir, "proposals.jsonl")

    def raise_(self, *argv):
        p = self.run_tool("raise", "desk", "--from", "conversion", "--reason", "Two readings.",
                          *argv, AGENTIK_SPEC_DATE=DATE)
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)

    def two(self):
        """Revision 1 taken in, P1 against R1.4 and P2 against R1.5 and R1.1."""
        self.take(desk(1))
        self.raise_("--kind", "question", "--against", "R1.4")
        self.raise_("--kind", "cannot-meet", "--against", "R1.5", "--against", "R1.1")


class Line3TheWriter(Proposal):
    def test_a_line_to_an_open_proposal_that_names_the_id_is_appended(self):
        self.two()
        out = self.ok("desk", "R1.4", "--proposal", "P1", AGENTIK_SPEC_DATE=DATE)
        self.assertEqual(out, "allocation: desk revision 1: R1.4 appended to "
                              "requirements/desk/allocation.jsonl\n")
        self.assertEqual(self.read(self.alog), self.line("R1.4", 1, {"proposal": "P1"}))
        out = self.ok("desk", "R1.5", "R1.1", "--proposal=P2", "--json",
                      AGENTIK_SPEC_DATE=DATE)
        self.assertEqual([x["proposal"] for x in json.loads(out)["lines"]], ["P2", "P2"])
        self.assertIn("left out", self.ok("desk", "R1.4", "--proposal", "P1",
                                          AGENTIK_SPEC_DATE=DATE))

    def test_a_proposal_the_log_lacks_a_closed_one_and_an_id_it_does_not_name(self):
        self.two()
        with open(self.plog, "ab") as fh:
            fh.write(self.p.close_bytes("desk", "P1", 1, DATE, "declined", text="No."))
        for argv, said in ((("R1.4", "--proposal", "P3"), "R1.4: P3 is not in the proposals log"),
                           (("R1.4", "--proposal", "P1"), "R1.4: P1 is closed (declined)"),
                           (("R1.2", "--proposal", "P2"), "R1.2: P2 does not name it"),
                           (("R1.5", "R1.2", "--proposal", "P2"), "R1.2: P2 does not name it")):
            with self.subTest(argv=argv):
                p = self.denied(1, "desk", *argv)
                self.assertEqual(p.stdout.decode("utf-8"), "allocation: desk: %s\n" % said)
        p = self.denied(1, "desk", "R1.2", "--proposal", "P2", "--json")
        self.assertEqual(json.loads(p.stdout)["refused"],
                         [{"id": "R1.2", "reason": "P2 does not name it"}])
        self.assertFalse(os.path.exists(self.alog))

    def test_proposal_beside_another_target_or_not_of_its_form_is_usage(self):
        self.two()
        for more in (("--to", "counter/3.1"), ("--choice", "counter/3"), ("--defer", "later")):
            with self.subTest(more=more):
                p = self.denied(2, "desk", "R1.4", "--proposal", "P1", *more)
                self.assertIn(b"--proposal takes the place of --to, --choice and --defer",
                              p.stderr)
        for value in ("P0", "p1", "1"):
            p = self.denied(2, "desk", "R1.4", "--proposal", value)
            self.assertIn(b"is not of the form P<n>", p.stderr)

    def test_a_proposals_log_the_reader_refuses_is_exit_2_at_the_writer(self):
        self.two()
        self.write(self.plog, self.read(self.plog) + b"\n")
        p = self.denied(2, "desk", "R1.4", "--proposal", "P1")
        self.assertIn(b"proposals.jsonl: line 3 is blank", p.stderr)


class Line5TheCheck(Proposal):
    def lines_to_both(self):
        self.two()
        self.all_to("counter/2.2", REST)
        self.ok("desk", "R1.4", "--proposal", "P1")
        self.ok("desk", "R1.5", "--proposal", "P2")
        return self.stmts("counter", ["2.2"])

    def test_a_line_to_an_open_proposal_accounts_for_its_id_and_json_holds_the_open_ones(self):
        a = self.lines_to_both()
        self.assertEqual(self.checked(0, "desk", "--statements", a),
                         closing("desk", 1, allocated=24, proposal=2, held=1))
        obj = json.loads(self.checked(0, "desk", "--statements", a, "--json"))
        self.assertEqual(obj["keys"][0]["proposals"],
                         [{"id": "P1", "kind": "question", "against": ["R1.4"]},
                          {"id": "P2", "kind": "cannot-meet", "against": ["R1.5", "R1.1"]}])
        with open(self.plog, "ab") as fh:
            fh.write(self.p.close_bytes("desk", "P1", 1, DATE, "removed"))
        # a line that names a closed proposal accounts for nothing; a close `removed` sets
        # no due revision
        obj = json.loads(self.checked(1, "desk", "--statements", a, "--json"))
        self.assertEqual([x["id"] for x in obj["keys"][0]["proposals"]], ["P2"])
        self.assertEqual([(f["id"], f["said"]) for f in obj["findings"]],
                         [("R1.4", "owed since revision 1: its line names P1, closed removed")])

    def test_with_p2s_record_taken_out_the_check_names_no_proposal(self):
        a = self.lines_to_both()
        kept = self.read(self.plog).split(b"\n")[0] + b"\n"
        self.write(self.plog, kept)
        out = self.checked(1, "desk", "--statements", a)
        self.assertEqual(out.splitlines()[0],
                         "allocation: desk: R1.5: no proposal: P2, not in the proposals log")
        obj = json.loads(self.checked(1, "desk", "--statements", a, "--json"))
        self.assertEqual(obj["findings"][0]["finding"], "no proposal")
        # a proposal that does not name the line's id
        self.write(self.plog, kept + self.p.record_bytes("desk", "P2", 1, DATE, "remark", [],
                                                         "a person", "Later.", None))
        self.assertEqual(self.checked(1, "desk", "--statements", a).splitlines()[0],
                         "allocation: desk: R1.5: no proposal: P2 does not name R1.5")

    def test_a_proposals_log_the_reader_refuses_is_exit_2_at_the_check(self):
        a = self.lines_to_both()
        self.write(self.plog, self.read(self.plog)[:-1])
        self.usage("desk", "--statements", a, said="line 2 has no newline at its end")
