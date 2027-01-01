"""The intake closes a proposal: after its own log line it appends, in one write, a close for
each open proposal of the key's proposals log that an intake line answers, or whose ids are all
removed. The closes are derived from the intake log alone, so a run cut between the two writes
loses nothing: the same command run again, or the next revision's intake, writes them.

Every run is a child process of the launcher in a temp git checkout with a temp home, but the
one-write test, which calls the store's writer on a temp folder.
"""

import fcntl
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from tests._timing import scaled
from tests.lock_wait import waiting_writer
from tests.test_s2_intake import LAUNCHER, Checkout, desk, module, revised, unanswered
from tests.test_s4a_allocation_fixture import PROPOSALS

# revision 2 with its answer lines: these tests write the proposals log they name (row sp1 R3)
TWO = desk(2).decode("utf-8")

ANSWERS = "- P1: taken\n- P2: taken\n"
R6_1 = ("- R6.1: The desk shall list each open flag and each item waiting for the hold shelf "
        "on one screen.\n")
R6_2 = ("- R6.2: Where a branch has more than one desk, the desk shall show each desk's queue "
        "on that screen.\n")
R6_3 = "- R6.3: The desk shall show the time of the next delivery on that screen.\n"


def props():
    module()
    from spec import proposals
    return proposals


def records():
    """The desk's two records, P1 against R3.5 and P2 against R6.2, as their bytes."""
    with open(PROPOSALS, "rb") as fh:
        return b"".join(x + b"\n" for x in fh.read().split(b"\n") if b'"kind"' in x)


def record(n, kind, against, proposed=None, revision=1):
    return props().record_bytes("loans", "P%d" % n, revision, "2026-12-01", kind, against,
                                "a row", "The reason, in the product's terms.", proposed)


def close(n, revision, date, word, as_=None, text=None):
    return props().close_bytes("loans", "P%d" % n, revision, date, word, as_, text)


class Closes(Checkout):
    def setUp(self):
        Checkout.setUp(self)
        self.plog = os.path.join(self.keydir, "proposals.jsonl")

    def first(self, log=None):
        self.taken(desk(1))
        self.write(self.plog, records() if log is None else log)

    def closes(self):
        return [json.loads(x) for x in self.read(self.plog).split(b"\n")
                if b'"closed"' in x]


class Line3TheDesk(Closes):
    def test_revision_2_closes_p1_and_p2_after_its_line_each_taken_as_its_one_id(self):
        self.first()
        out = self.taken(desk(2), AGENTIK_SPEC_DATE="2026-12-02")
        self.assertTrue(out.endswith("closed: P1 taken\nclosed: P2 taken\n"
                                     "intake: loans revision 2 taken in (last 1): "
                                     "requirements/loans/2.md\n"), out)
        self.assertEqual(self.read(self.plog), records()
                         + close(1, 2, "2026-12-02", "taken", "R3.5")
                         + close(2, 2, "2026-12-02", "taken", "R6.2"))
        self.assertEqual(json.loads(self.read(self.log).split(b"\n")[1])["revision"], 2)

    def test_a_proposal_answered_at_2_and_still_named_at_3_is_closed_once(self):
        self.first()
        self.taken(desk(2), AGENTIK_SPEC_DATE="2026-12-02")
        before = self.read(self.plog)
        out = self.taken(revised(TWO, 3))
        self.assertNotIn("closed:", out)
        self.assertEqual(self.read(self.plog), before)

    def test_each_answer_closes_with_its_fields_in_the_proposals_order(self):
        self.first(records() + record(3, "remark", []) + record(4, "cannot-meet", ["R6.1"]))
        text = revised(TWO, 2,
                       (ANSWERS, "- P4: answered: The flags move to the kiosk.\n"
                                 "- P3: taken as R6.3\n"
                                 "- P2: declined: The screen shows one desk's queue.\n"
                                 "- P1: answered: The suspended member's holds are kept.\n"),
                       (R6_2, R6_2 + R6_3))
        out = self.taken(text, AGENTIK_SPEC_DATE="2026-12-02")
        self.assertIn("closed: P1 answered\nclosed: P2 declined\nclosed: P3 taken\n"
                      "closed: P4 answered\n", out)
        self.assertEqual(self.read(self.plog), records() + record(3, "remark", [])
                         + record(4, "cannot-meet", ["R6.1"])
                         + close(1, 2, "2026-12-02", "answered", None,
                                 "The suspended member's holds are kept.")
                         + close(2, 2, "2026-12-02", "declined", None,
                                 "The screen shows one desk's queue.")
                         + close(3, 2, "2026-12-02", "taken", "R6.3")
                         + close(4, 2, "2026-12-02", "answered", None,
                                 "The flags move to the kiosk."))


class Line5RemovedAndDropped(Closes):
    def test_a_proposal_whose_ids_are_all_removed_closes_removed_and_one_with_an_id_left_not(self):
        self.first(records() + record(3, "cannot-meet", ["R6.1"])
                   + record(4, "question", ["R6.1", "R6.2"]))
        text = revised(TWO, 2, (ANSWERS, ""), (R6_1, ""),
                       ("## Removed\n", "## Removed\n\n- R6.1: The kiosk lists the flags.\n"))
        out = self.taken(text, AGENTIK_SPEC_DATE="2026-12-02")
        self.assertIn("removed: R6.1\n", out)
        self.assertIn("closed: P3 removed\nintake: ", out)
        self.assertEqual(self.closes(), [json.loads(close(3, 2, "2026-12-02", "removed"))])
        r6 = TWO[TWO.index("### R6: Staff view"):TWO.index("## Qualities")]
        text = revised(TWO, 3, (ANSWERS, ""), (r6, ""),
                       ("## Removed\n", "## Removed\n\n- R6.1: The kiosk lists the flags.\n"
                                        "- R6: The staff view moves to the kiosk.\n"))
        out = self.taken(text, AGENTIK_SPEC_DATE="2026-12-03")
        self.assertIn("closed: P2 removed\nclosed: P4 removed\n", out)

    def test_a_removed_group_removes_its_sentences(self):
        self.first(records() + record(3, "cannot-meet", ["R6.1"]))
        r6 = TWO[TWO.index("### R6: Staff view"):TWO.index("## Qualities")]
        text = revised(TWO, 2, (ANSWERS, ""), (r6, ""),
                       ("## Removed\n", "## Removed\n\n- R6: The staff view moves to the kiosk.\n"))
        out = self.taken(text, AGENTIK_SPEC_DATE="2026-12-02")
        self.assertIn("closed: P2 removed\nclosed: P3 removed\n", out)

    def test_a_line_dropped_before_any_intake_saw_it_leaves_the_proposal_open(self):
        self.first()
        out = self.taken(revised(TWO, 3, (ANSWERS, "")))
        self.assertNotIn("closed:", out)
        self.assertEqual(self.read(self.plog), records())

    def test_a_line_that_stays_after_its_close_passes_at_the_next_revision(self):
        self.first()
        self.taken(desk(2), AGENTIK_SPEC_DATE="2026-12-02")
        self.taken(revised(TWO, 3))
        self.assertEqual(len(self.closes()), 2)


class Line4CutBetweenTheWrites(Closes):
    def cut(self):
        self.first()
        os.chmod(self.plog, 0o444)
        self.addCleanup(os.chmod, self.plog, 0o644)
        p = self.intake(desk(2), AGENTIK_SPEC_DATE="2026-12-02")
        os.chmod(self.plog, 0o644)
        return p

    def test_a_cut_close_write_exits_2_keeps_the_line_and_names_the_closes_and_the_command(self):
        p = self.cut()
        self.assertEqual((p.returncode, p.stdout), (2, b""), p.stderr)
        self.assertEqual(len(p.stderr.splitlines()), 1, p.stderr)
        err = p.stderr.decode("utf-8")
        self.assertIn("loans revision 2 is taken in, and the closes of P1 P2 are not written",
                      err)
        self.assertIn("run `agentik spec intake requirements/loans.md` again", err)
        self.assertEqual(len(self.read(self.log).splitlines()), 2)
        self.assertTrue(os.path.isfile(os.path.join(self.keydir, "2.md")))
        self.assertEqual(self.read(self.plog), records())

    def test_the_same_command_again_writes_them_with_that_lines_revision_and_date(self):
        self.cut()
        p = self.intake(desk(2), AGENTIK_SPEC_DATE="2026-12-09")
        self.assertEqual((p.returncode, p.stderr), (1, b""))
        self.assertEqual(p.stdout, b"closed: P1 taken\nclosed: P2 taken\n"
                         b"intake: requirements/loans.md: revision 2 is not above the last "
                         b"taken in, 2\n")
        self.assertEqual(self.read(self.plog), records()
                         + close(1, 2, "2026-12-02", "taken", "R3.5")
                         + close(2, 2, "2026-12-02", "taken", "R6.2"))
        p = self.intake(desk(2))
        self.assertEqual((p.returncode, p.stdout), (1, b"intake: requirements/loans.md: "
                         b"revision 2 is not above the last taken in, 2\n"))

    def test_the_next_revisions_intake_writes_them_first(self):
        self.cut()
        out = self.taken(revised(TWO, 3), AGENTIK_SPEC_DATE="2026-12-05")
        self.assertIn("closed: P1 taken\nclosed: P2 taken\nintake: loans revision 3", out)
        self.assertEqual(self.closes(), [json.loads(close(1, 2, "2026-12-02", "taken", "R3.5")),
                                         json.loads(close(2, 2, "2026-12-02", "taken", "R6.2"))])

    def test_an_intake_the_lint_refuses_still_writes_the_closes_the_log_owes(self):
        self.cut()
        p = self.intake(revised(TWO, 3, (R6_1, "")))
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertTrue(p.stdout.startswith(b"closed: P1 taken\nclosed: P2 taken\n"
                                            b"requirements/loans.md:"), p.stdout)
        self.assertIn(b"history-missing", p.stdout)
        self.assertEqual(len(self.closes()), 2)
        self.assertEqual(len(self.read(self.log).splitlines()), 2)

    def test_dry_run_names_the_owed_closes_and_writes_nothing(self):
        self.cut()
        self.write(self.live, revised(TWO, 3))
        before = self.snapshot()
        p = self.intake(revised(TWO, 3), "--dry-run")
        self.assertIn(b"closed: P1 taken\nclosed: P2 taken\nintake: loans revision 3 would",
                      p.stdout)
        self.assertEqual(self.snapshot(), before)

    def test_closes_written_before_this_release_never_go_below_the_logs_last_line(self):
        self.taken(desk(1))
        self.write(self.plog, records())  # the answers name logged proposals (row sp1 R3)
        self.taken(desk(2))
        self.taken(revised(TWO, 3))
        self.write(self.plog, records() + record(3, "remark", [], None, 3))
        out = self.taken(revised(TWO, 4), AGENTIK_SPEC_DATE="2026-12-07")
        self.assertIn("closed: P1 taken\nclosed: P2 taken\n", out)
        self.assertEqual([(c["revision"], c["date"]) for c in self.closes()],
                         [(3, DATE_OF_TWO), (3, DATE_OF_TWO)])
        props().read_log(self.plog, "loans")

    def test_a_close_written_late_holds_the_revision_and_the_date_of_one_intake_line(self):
        self.taken(desk(1))
        self.write(self.plog, records())  # the answers name logged proposals (row sp1 R3)
        self.taken(desk(2), AGENTIK_SPEC_DATE="2026-12-02")
        self.taken(revised(TWO, 3), AGENTIK_SPEC_DATE="2026-12-03")
        self.write(self.plog, records() + record(3, "remark", [], None, 3))
        p = self.intake(revised(TWO, 4), "--dry-run", "--json", AGENTIK_SPEC_DATE="2026-12-07")
        self.assertEqual([(c["revision"], c["date"]) for c in json.loads(p.stdout)["closed"]],
                         [(3, "2026-12-03"), (3, "2026-12-03")])
        self.taken(revised(TWO, 4), AGENTIK_SPEC_DATE="2026-12-07")
        self.assertEqual([(c["id"], c["revision"], c["date"]) for c in self.closes()],
                         [("P1", 3, "2026-12-03"), ("P2", 3, "2026-12-03")])
        props().read_log(self.plog, "loans")


DATE_OF_TWO = "2026-12-01"


class TheOutputs(Closes):
    def test_json_holds_closed_and_dry_run_writes_nothing(self):
        self.first()
        self.write(self.live, desk(2))
        before = self.snapshot()
        got = json.loads(self.intake(desk(2), "--dry-run", "--json",
                                     AGENTIK_SPEC_DATE="2026-12-02").stdout)
        self.assertEqual(self.snapshot(), before)
        want = [json.loads(close(1, 2, "2026-12-02", "taken", "R3.5")),
                json.loads(close(2, 2, "2026-12-02", "taken", "R6.2"))]
        self.assertEqual((got["written"], got["closed"]), (False, want))
        out = self.intake(desk(2), "--dry-run", AGENTIK_SPEC_DATE="2026-12-02").stdout
        self.assertIn(b"closed: P1 taken\nclosed: P2 taken\nintake: loans revision 2 would be "
                      b"taken in", out)
        self.assertEqual(self.snapshot(), before)
        got = json.loads(self.intake(desk(2), "--json", AGENTIK_SPEC_DATE="2026-12-02").stdout)
        self.assertEqual((got["written"], got["closed"]), (True, want))

    def test_a_key_with_no_proposals_log_is_as_before(self):
        self.taken(desk(1))
        two = unanswered(desk(2))  # a key with no proposals log answers nothing (row sp1 R3)
        got = json.loads(self.intake(two, "--json", "--dry-run").stdout)
        self.assertEqual(sorted(got), ["answered", "copy", "delta", "held", "key", "log", "ok",
                                       "previous", "revision", "schema", "tool", "written"])
        out = self.taken(two)
        self.assertEqual(out, "reworded: R1.4 R5.2\nreleased: Q2\nunchanged: G1 G2 N1 N2 N3 "
                         "R1.1 R1.2 R1.3 R1.5 R2.1 R2.2 R2.3 R2.4 R2.5 R3.1 R3.2 R3.3 R3.4 "
                         "R3.5 R3.6 R4.1 R4.2 R4.3 R4.4 R5.1 R5.3 R6.1 R6.2 Q1\n"
                         "intake: loans revision 2 taken in (last 1): requirements/loans/2.md\n")
        self.assertFalse(os.path.lexists(self.plog))

    def test_a_log_the_stores_reader_refuses_is_exit_2_with_nothing_written(self):
        self.first(records() + b'{"format":"agentik.spec-proposal/1","key":"loans"}\n')
        p = self.refused(desk(2), 2)
        self.assertEqual(p.stdout, b"")
        self.assertIn(b"proposals.jsonl: line 3", p.stderr)
        p = self.refused(desk(2), 2, "--json")
        self.assertEqual(json.loads(p.stdout)["error"]["code"], "bad_log")


class ThePlaces(Closes):
    """A log that is a link to no file, a folder, or read-only: exit 2 inside 10 s."""

    def bounded(self, *more):
        self.write(self.live, desk(2))
        start = time.monotonic()
        p = subprocess.run([LAUNCHER, "intake", "requirements/loans.md"] + list(more),
                           cwd=self.repo, env=dict(self.env, AGENTIK_SPEC_DATE="2026-12-02"),
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=scaled(10))
        self.assertLess(time.monotonic() - start, scaled(10))
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertEqual(len(p.stderr.splitlines()), 1, p.stderr)
        return p

    def test_a_link_to_no_file_a_folder_and_a_read_only_log_exit_2(self):
        self.taken(desk(1))
        self.write(self.live, desk(2))
        os.symlink("gone.jsonl", self.plog)
        before = self.snapshot()
        self.assertIn(b"cannot read the proposals log", self.bounded().stderr)
        self.assertEqual(self.snapshot(), before)
        os.unlink(self.plog)
        os.mkdir(self.plog)
        before = self.snapshot()
        self.assertIn(b"cannot read the proposals log", self.bounded().stderr)
        self.assertEqual(self.snapshot(), before)
        os.rmdir(self.plog)
        self.write(self.plog, records())
        os.chmod(self.plog, 0o444)
        self.addCleanup(os.chmod, self.plog, 0o644)
        p = self.bounded()
        self.assertIn(b"cannot append to the proposals log", p.stderr)
        self.assertEqual(self.read(self.plog), records())

    def test_a_log_that_leads_out_through_a_link_exits_2(self):
        self.taken(desk(1))
        outside = self.write(os.path.join(self.tmp, "elsewhere.jsonl"), records())
        os.symlink(outside, self.plog)
        p = self.refused(desk(2), 2)
        self.assertIn(b"the proposals log", p.stderr)
        self.assertIn(b"leads out of", p.stderr)


class TheLock(Closes):
    def test_the_closes_wait_for_the_logs_lock_and_read_it_again_under_it(self):
        self.first()
        self.write(self.live, desk(2))
        fd = os.open(self.plog, os.O_RDWR | os.O_APPEND)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        p = waiting_writer(self, "2026-12-02", "intake", "requirements/loans.md")
        self.assertEqual(len(self.read(self.log).splitlines()), 2)
        # a close another writer appends under the lock is not written twice
        os.write(fd, close(1, 2, "2026-12-02", "taken", "R3.5"))
        fcntl.flock(fd, fcntl.LOCK_UN)
        out, err = p.communicate(timeout=scaled(30))
        self.assertEqual((p.returncode, err), (0, b""), out)
        self.assertEqual(self.read(self.plog), records()
                         + close(1, 2, "2026-12-02", "taken", "R3.5")
                         + close(2, 2, "2026-12-02", "taken", "R6.2"))
        self.assertIn(b"closed: P2 taken\nintake: ", out)
        self.assertNotIn(b"closed: P1", out)


class OneWrite(unittest.TestCase):
    def test_no_closes_leave_no_new_log_and_keep_an_existing_empty_one(self):
        p = props()
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "proposals.jsonl")
            self.assertEqual(p.write_closes(path, "loans", lambda lines: []), [])
            self.assertFalse(os.path.lexists(path))
            with open(path, "wb"):
                pass
            self.assertEqual(p.write_closes(path, "loans", lambda lines: []), [])
            self.assertTrue(os.path.isfile(path))

    def test_two_closes_are_one_append_and_none_is_owed_without_an_intake_line(self):
        p = props()
        from spec import intake
        tmp = tempfile.mkdtemp(prefix="spec-closes-")
        self.addCleanup(shutil.rmtree, tmp, True)
        path = os.path.join(tmp, "proposals.jsonl")
        with open(path, "wb") as fh:
            fh.write(records())
        history = [{"revision": 1, "date": "2026-12-01", "answered": {}, "removed": []},
                   {"revision": 2, "date": "2026-12-02", "answered": {"P1": "taken",
                                                                     "P2": "taken"},
                    "removed": []}]
        self.assertEqual(intake.owed_closes(history[:1], p.read_log(path, "loans")), [])
        calls = []
        real = p.journal.append_to
        with mock.patch.object(p.journal, "append_to",
                               side_effect=lambda fd, data: (calls.append(data),
                                                             real(fd, data))[1]):
            got = p.write_closes(path, "loans", lambda now: intake.owed_closes(history, now))
        self.assertEqual(len(calls), 1)
        self.assertEqual([c["id"] for c in got], ["P1", "P2"])
        self.assertEqual(p.write_closes(path, "loans",
                                        lambda now: intake.owed_closes(history, now)), [])


if __name__ == "__main__":
    unittest.main()


STRAY = b"## Answered\n\n- P1: taken\n\n## Removed"
R1_2_OTHER = "When the desk records a loan, the desk shall set its due date by the member's tier."


class TheLintAndTheIntakeAgree(Closes):
    """A line taken in at or below the revision at which a proposal was raised is no answer to
    it, for the lint as for the intake."""

    def stray(self):
        # the stray line names a logged P1 when it is taken in (row sp1 R3); that log is then
        # gone, so the raise below gives P1 again
        self.write(self.plog, records())
        self.taken(desk(1).replace(b"## Removed", STRAY, 1))
        os.remove(self.plog)
        p = self.run_tool("raise", "loans", "--from", "conversion", "--reason", "Two readings.",
                          "--kind", "question", "--against", "R1.2", "--proposed", R1_2_OTHER)
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
        return desk(1).replace(b"revision: 1\n", b"revision: 2\n", 1)

    def test_a_stray_taken_before_the_raise_does_not_pass_a_taken_whose_text_differs(self):
        two = self.stray().replace(b"## Removed", STRAY, 1)
        p = self.intake(two)
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn(b"answered", p.stdout)
        self.assertNotIn(b"is answered at revision 1", p.stdout)
        self.assertEqual(self.closes(), [])
        self.assertEqual(len(self.read(self.log).splitlines()), 1)

    def test_a_stray_taken_before_the_raise_does_not_refuse_another_answer(self):
        two = self.stray().replace(
            b"## Removed", b"## Answered\n\n- P1: declined: The kind sets it.\n\n## Removed", 1)
        out = self.taken(two, AGENTIK_SPEC_DATE="2026-12-02")
        self.assertIn("closed: P1 declined\n", out)
        self.assertEqual([(c["id"], c["closed"], c["revision"], c.get("text"))
                          for c in self.closes()],
                         [("P1", "declined", 2, "The kind sets it.")])
