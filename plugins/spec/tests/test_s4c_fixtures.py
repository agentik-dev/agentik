"""The folders of `tests/fixtures/requirements/answers/` that the intake and the check run: a
`diverged` proposal declined against an id sent to statements, which then reads `owed` until a
new line; a line dropped before any intake saw it; a proposal whose ids are all removed; a line
that stays in the file after its close. Each folder holds the file of the revision to take in,
the intake, proposals and allocation logs as they stand before it, and a statements list.

Every run is a child process in a temp git checkout with a temp home.
"""

import os
import shutil

from tests.test_s2_intake import FIXTURES, Checkout

TOP = os.path.join(FIXTURES, "answers")
LIST = "statements-kiln-app.json"


class Folder(Checkout):
    def load(self, name):
        """The folder copied into the checkout's requirements folder, key `kiln`; the bytes
        of its proposals log."""
        folder = os.path.join(TOP, name)
        self.keydir = os.path.join(self.req, "kiln")
        os.makedirs(self.keydir)
        for f in ("intake.jsonl", "proposals.jsonl", "allocation.jsonl"):
            shutil.copy(os.path.join(folder, f), os.path.join(self.keydir, f))
        md = [n for n in os.listdir(folder) if n.endswith(".md")][0]
        self.live = os.path.join(self.req, "kiln.md")
        self.lives = [self.live]
        shutil.copy(os.path.join(folder, md), self.live)
        self.list = os.path.join(folder, LIST)
        self.plog = os.path.join(self.keydir, "proposals.jsonl")
        return self.read(self.plog)

    def tool(self, code, *argv, **env):
        p = self.run_tool(*argv, **env)
        self.assertEqual((p.returncode, p.stderr), (code, b""), p.stdout)
        return p.stdout.decode("utf-8")

    def intake_(self):
        return self.tool(0, "intake", "requirements/kiln.md", AGENTIK_SPEC_DATE="2026-12-04")

    def check(self, code):
        return self.tool(code, "allocation", "--check", "kiln", "--statements", self.list)


def closing(allocated=0, deferred=0, proposal=0, owed=0, revision=2):
    return ("allocation: kiln revision %d: %d allocated, 0 by choices alone, %d deferred, "
            "%d to a proposal, 0 held, %d owed\n" % (revision, allocated, deferred, proposal,
                                                    owed))


# the statement a line no longer in force named
SPARE_12 = "unallocated: kiln-app/1: kiln-app/1.2\n"
CLOSE = ('{"closed":"%s","date":"2026-12-04","format":"agentik.spec-proposal/1","id":"%s",'
         '"key":"kiln","revision":%d%s}\n')


class TheFolders(Folder):
    def test_diverged_declined_against_an_id_sent_to_statements_is_owed_then_a_line(self):
        before = self.load("diverged")
        out = self.intake_()
        self.assertIn("closed: P1 declined\nintake: kiln revision 2 taken in", out)
        self.assertEqual(self.read(self.plog), before + (CLOSE % (
            "declined", "P1", 2, ',"text":"The alert stays at 30 minutes, and the timer comes '
            'back to it."')).encode("utf-8"))
        self.assertEqual(self.check(1), "allocation: kiln: R1.2: owed since revision 2: P1 "
                         "closed declined\n" + SPARE_12 + closing(allocated=3, owed=1))
        self.tool(0, "allocation", "kiln", "R1.2", "--to", "kiln-app/1.2")
        self.assertEqual(self.check(0), closing(allocated=4))

    def test_a_line_dropped_before_any_intake_saw_it_leaves_the_proposal_open(self):
        before = self.load("dropped")
        out = self.intake_()
        self.assertNotIn("closed:", out)
        self.assertEqual(self.read(self.plog), before)
        self.assertEqual(self.check(0), SPARE_12 + closing(allocated=3, proposal=1, revision=3))

    def test_a_proposal_whose_ids_are_all_removed_closes_removed(self):
        before = self.load("removed-ids")
        out = self.intake_()
        self.assertIn("removed: R1.3\n", out)
        self.assertIn("closed: P1 removed\nintake: ", out)
        self.assertEqual(self.read(self.plog), before
                         + (CLOSE % ("removed", "P1", 2, "")).encode("utf-8"))
        self.assertEqual(self.check(0), "unallocated: kiln-app/1: kiln-app/1.2 kiln-app/1.3\n"
                         + closing(allocated=2, proposal=1))

    def test_a_line_that_stays_after_its_close_passes_and_closes_nothing_again(self):
        before = self.load("stays")
        out = self.intake_()
        self.assertNotIn("closed:", out)
        self.assertEqual(self.read(self.plog), before)
        self.assertEqual(self.check(0), closing(allocated=4, revision=3))
