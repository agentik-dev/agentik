"""Packet s4d-status, item 2: the states (R3, R4), `states.states_of` over the folders of
`tests/fixtures/requirements/states/`, each read from disk into a temp git checkout with a temp
home. The module writes nothing: each case leaves the temp folder as it was.
"""

import collections
import os

from spec import states
from tests import states_fixture
from tests.test_s2_intake import Checkout

PROVEN_11 = {"statements": [{"statement": "oven-app/1.1", "proof": "proven", "expected": True}],
             "choices": []}


class Folder(Checkout):
    def load(self, name):
        """The `KeyStates` of the folder `name`, read from the checkout's key folder."""
        keydir = os.path.join(self.req, states_fixture.KEY)
        lists = states_fixture.copy_into(keydir, name)
        before = self.snapshot()
        found = states.states_of(*states_fixture.read_at(keydir, lists))
        self.assertEqual(self.snapshot(), before)
        return found

    def by_id(self, found):
        return collections.OrderedDict((s.id, s) for s in found.ids)

    def states(self, name):
        return collections.OrderedDict((s.id, s.state) for s in self.load(name).ids)


class TheTenStates(Folder):
    """One folder for each state, whose id R1.2 (R1.3 and R2.1 for `removed`) reads it."""

    def test_the_tuple(self):
        self.assertEqual(states.STATES, ("removed", "held", "question", "diverged", "owed",
                                         "deferred", "suspect", "contradicted", "specified",
                                         "proven"))

    def test_each_folder_reads_its_state(self):
        for state in states.STATES:
            with self.subTest(state=state):
                if os.path.isdir(self.req):
                    import shutil
                    shutil.rmtree(self.req)
                found = self.load(state)
                read = dict((s.id, s.state) for s in found.ids)
                ids = ("R1.3", "R2.1") if state == "removed" else ("R1.2",)
                for id_ in ids:
                    self.assertEqual(read[id_], state)
                self.assertEqual(list(found.counts), list(states.STATES))
                self.assertEqual(sum(found.counts.values()), 6)
                if state != "proven":
                    self.assertEqual(found.counts[state], len(ids))
                    self.assertEqual(found.counts["proven"], 6 - len(ids))
                else:
                    self.assertEqual(found.counts["proven"], 6)

    def test_reasons(self):
        found = self.by_id(self.load("held"))
        self.assertEqual((found["R1.2"].reason, found["R1.2"].held), ({"questions": ["?1"]},
                                                                     ["?1"]))
        found = self.by_id(self.load_again("deferred"))
        self.assertEqual(found["R1.2"].reason, {"deferred": "Waits for the new printer."})
        found = self.by_id(self.load_again("owed"))
        self.assertEqual((found["R1.2"].reason, found["R1.2"].line, found["R1.2"].due),
                         ({"since": 2, "closed": None, "names": False}, None, 2))
        found = self.by_id(self.load_again("suspect"))
        self.assertEqual(found["R1.2"].reason, {"left": [
            "not in force: oven-app/2.1, retired by spec record 3"]})
        self.assertEqual(found["R1.2"].statements, [
            states.Statement("oven-app/2.1", False, None,
                             "not in force: oven-app/2.1, retired by spec record 3")])
        found = self.by_id(self.load_again("contradicted"))
        self.assertEqual(found["R1.2"].reason, {"statements": [
            {"statement": "oven-app/1.3", "proof": "contradicted", "expected": True}],
            "choices": []})
        found = self.by_id(self.load_again("question"))
        self.assertEqual((found["R1.2"].reason, found["R1.2"].proposals),
                         ({"proposals": [{"id": "P1", "kind": "question"}]}, ["P1"]))

    def load_again(self, name):
        import shutil
        shutil.rmtree(self.req)
        return self.load(name)


class Order(Folder):
    """Packet line 3: each id of `order` meets two rules and reads the first."""

    def test_the_first_of_two_rules(self):
        self.assertEqual(self.states("order"), collections.OrderedDict([
            ("R1.1", "removed"),       # removed, and an open question proposal holds it
            ("R1.2", "held"),          # held, and owed: reworded with no line since
            ("R1.3", "question"),      # question, and its line names a retired statement
            ("R2.1", "diverged"),      # diverged, and its line is a deferral
            ("R2.2", "contradicted"),  # contradicted, and another statement only cited
            ("Q1", "suspect")]))       # suspect, and another statement contradicted


class Kinds(Folder):
    """A folder for each of the five kinds open: P1 names R1.2 and R1.3 (`uncovered` R1.3
    alone), R1.2's line goes to a proven statement and R1.3's names P1."""

    WANT = {"question": ("question", "question"), "cannot-meet": ("question", "question"),
            "diverged": ("diverged", "diverged"), "uncovered": ("proven", "question"),
            "remark": ("proven", "question")}

    def test_each_kind(self):
        import shutil
        for kind, want in self.WANT.items():
            with self.subTest(kind=kind):
                if os.path.isdir(self.req):
                    shutil.rmtree(self.req)
                found = self.load("kind-" + kind)
                read = self.by_id(found)
                self.assertEqual((read["R1.2"].state, read["R1.3"].state), want)
                self.assertEqual([p.id for p in found.proposals], ["P1"])
                self.assertEqual(read["R1.3"].proposals, ["P1"])
                self.assertEqual(read["R1.2"].proposals, [] if kind == "uncovered" else ["P1"])
                self.assertEqual((found.closed, found.stale), ([], set()))

    def test_a_line_that_names_an_open_proposal_not_holding_it(self):
        """Rule 3 reads a line to an open proposal that does not hold the id only for the kinds
        `uncovered` and `remark`: a line of R2.1 to a `diverged` or `question` P1 against R1.2
        and R1.3 is read by the later rules, as `allocation --check` reads it (no proposal)."""
        from spec import status
        for kind in ("diverged", "question"):
            with self.subTest(kind=kind):
                history, lines, known, lists = states_fixture.read("kind-" + kind)
                line = [x for x in lines if x["id"] == "R1.3"][0]
                found = states.states_of(history, lines + [dict(line, id="R2.1")], known,
                                         lists)
                read = self.by_id(found)
                self.assertEqual((read["R2.1"].state, read["R2.1"].reason),
                                 ("specified", {"statements": [], "choices": [],
                                                "proposal": "P1"}))
                self.assertEqual(status.reason_of(read["R2.1"], {"P1": kind}),
                                 "no statement; P1 (%s)" % kind)
                self.assertEqual(read["R1.3"].state, "diverged" if kind == "diverged"
                                 else "question")


class Choices(Folder):
    def test_choices_alone_and_beside_statements(self):
        read = self.by_id(self.load("choices"))
        self.assertEqual((read["R1.2"].state, read["R1.2"].reason),
                         ("specified", {"statements": [], "choices": ["oven-app/4"]}))
        self.assertEqual((read["R1.3"].state, read["R1.3"].reason), ("proven", PROVEN_11))


class Proof(Folder):
    def test_no_proof_expected_beside_proven_and_alone(self):
        read = self.by_id(self.load("proven"))
        self.assertEqual((read["R1.2"].state, read["R1.2"].reason["statements"]), ("proven", [
            {"statement": "oven-app/1.1", "proof": "proven", "expected": True},
            {"statement": "oven-app/1.4", "proof": "uncited", "expected": False}]))
        self.assertEqual((read["R1.3"].state, read["R1.3"].reason["statements"]), ("proven", [
            {"statement": "oven-app/1.4", "proof": "uncited", "expected": False}]))

    def test_a_repo_with_no_list(self):
        found = self.load("unread")
        read = self.by_id(found)
        self.assertEqual(read["R1.2"].state, "specified")
        self.assertEqual(read["R1.2"].statements, [
            states.Statement("till-app/1.1", True, None, None)])
        self.assertEqual(found.unread, {"till-app"})

    def test_a_list_with_no_proof(self):
        found = self.load("no-proof")
        self.assertEqual(set(s.state for s in found.ids), {"specified"})
        self.assertEqual(found.unread, {"oven-app"})


class Stale(Folder):
    """P1, P2 and P3 are questions at revision 1 on R1.2, R1.3 and R2.1. Revision 2 rewords
    R1.2 and raises the priority of R1's group, and R2.1 gains a line at revision 2."""

    def test_stale_after_a_rewording_alone(self):
        found = self.load("stale")
        self.assertEqual(found.stale, {"P1"})
        self.assertEqual([p.id for p in found.proposals], ["P1", "P2", "P3"])
        read = self.by_id(found)
        self.assertEqual([read[i].state for i in ("R1.2", "R1.3", "R2.1")], ["question"] * 3)


class Removed(Folder):
    def test_removed_with_and_without_a_line_to_statements(self):
        found = self.load("removed")
        self.assertEqual([(s.id, s.reason) for s in found.removed], [
            ("R1.3", {"revision": 2, "statements": ["oven-app/1.1"]}),
            ("R2.1", {"revision": 2, "statements": []})])
        self.assertEqual(found.removed[1].line["deferred"], "Waits for the new screen.")
        self.assertEqual(found.revision, 2)


class NoHistory(Folder):
    def test_no_line_taken_in(self):
        found = states.states_of([], [], None, {})
        self.assertEqual((found.revision, found.ids, sum(found.counts.values())), (None, [], 0))
