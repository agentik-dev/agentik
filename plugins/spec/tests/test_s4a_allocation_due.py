"""Packet s4a-allocation, the due revision: for each sentence and quality of the intake log's
last line, the newest revision whose delta classes it added, reworded, group changed or
released; its line in force, the newest line for it at that revision or a later one; and the
questions that hold it.

The desk fixture is taken in by the intake and lines are written by the verb, each a child
process in a temp git checkout with a temp home; the function reads the two logs in this
process.
"""

from tests.test_s2_intake import ALL_1, TWO, revised
from tests.test_s4a_allocation_write import ASKED, THREE, Desk, desk

SENTENCES_AND_QUALITIES = [x for x in ALL_1 if x[0] in "RQ"]
TO = ("--to", "counter/3.1")


class TheDueRevision(Desk):
    def due(self):
        a = self.allocation
        from spec import requirements
        history = requirements.read_log(self.log, "desk")
        return a.due_of(history, a.read_log(self.alog, "desk"))

    def of(self, id_):
        return dict((d.id, d) for d in self.due())[id_]

    def test_an_id_added_at_1_and_unchanged_at_3_is_accounted_for_by_its_line_of_1(self):
        self.take(desk(1))
        self.ok("desk", "R1.1", *TO)
        self.take(desk(2))
        self.take(revised(TWO, 3))
        d = self.of("R1.1")
        self.assertEqual((d.due, d.line["revision"], d.held), (1, 1, []))
        self.assertEqual(self.allocation.state_of(d), "allocated")

    def test_reworded_at_2_its_line_of_1_is_history_and_a_line_of_2_accounts_for_it(self):
        self.take(desk(1))
        self.ok("desk", "R1.4", *TO)
        self.assertEqual(self.of("R1.4").line["revision"], 1)
        self.take(desk(2))
        d = self.of("R1.4")
        self.assertEqual((d.due, d.line), (2, None))
        self.assertEqual(self.allocation.state_of(d), "owed")
        self.ok("desk", "R1.4", *TO)
        d = self.of("R1.4")
        self.assertEqual((d.due, d.line["revision"]), (2, 2))

    def test_a_group_changed_at_3_is_due_at_3(self):
        self.take(desk(1))
        self.ok("desk", "R4.1", "R4.2", *TO)
        self.take(desk(2))
        self.assertEqual(self.of("R4.1").due, 1)
        self.take(revised(TWO, 3, ("### R4: Fines\nPriority: should",
                                   "### R4: Fines\nPriority: must")))
        self.assertEqual([(d.due, d.line) for d in self.due() if d.id.startswith("R4.")],
                         [(3, None)] * 4)
        self.assertEqual(self.of("R5.1").due, 1)

    def test_held_at_1_and_released_at_2_is_due_at_2(self):
        self.take(desk(1))
        d = self.of("Q2")
        self.assertEqual((d.due, d.line, d.held), (1, None, ["?1"]))
        self.assertEqual(self.allocation.state_of(d), "held")
        self.take(desk(2))
        d = self.of("Q2")
        self.assertEqual((d.due, d.line, d.held), (2, None, []))
        self.assertEqual(self.allocation.state_of(d), "owed")

    def test_an_id_held_now_is_held_whatever_its_lines(self):
        self.take(desk(1))
        self.take(desk(2))
        self.ok("desk", "R4.1", *TO)
        self.take(ASKED)
        d = self.of("R4.1")
        self.assertEqual((d.due, d.line["revision"], d.held), (1, 2, ["?2"]))
        self.assertEqual(self.allocation.state_of(d), "held")
        self.assertEqual(self.allocation.state_of(self.of("R4.2")), "held")

    def test_removed_ids_and_a_removed_groups_sentences_are_not_in_the_answer(self):
        self.take(desk(1))
        self.ok("desk", "R6.1", "R2.5", *TO)
        self.take(desk(2))
        self.take(THREE)
        ids = [d.id for d in self.due()]
        for gone in ("R6.1", "R6.2", "R2.5"):
            self.assertNotIn(gone, ids)
        self.assertIn("Q1", ids)

    def test_every_sentence_and_quality_in_file_order_and_never_a_goal_or_non_goal(self):
        self.take(desk(1))
        self.assertEqual([d.id for d in self.due()], SENTENCES_AND_QUALITIES)
        self.assertEqual(self.allocation.due_of([], []), [])

    def test_the_newest_of_two_lines_at_one_revision_is_the_line_in_force(self):
        self.take(desk(1))
        self.ok("desk", "R1.1", *TO)
        self.ok("desk", "R1.1", "--to", "counter/3.2")
        self.assertEqual(self.of("R1.1").line["statements"], ["counter/3.2"])

    def test_a_line_to_a_deferral_or_choices_alone_has_its_own_state(self):
        self.take(desk(1))
        self.ok("desk", "R1.1", "--defer", "waits for the kiosk")
        self.ok("desk", "R1.2", "--choice", "counter/7")
        self.ok("desk", "R1.3", "--choice", "counter/7", *TO)
        self.assertEqual([self.allocation.state_of(self.of(x)) for x in ("R1.1", "R1.2", "R1.3")],
                         ["deferred", "choices", "allocated"])
