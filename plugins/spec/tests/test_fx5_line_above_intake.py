"""A line of the allocation log above the intake log's last revision is refused by every
reader: `allocation --check`, `status` and the check `accept` runs, as the writer refuses to
write after one. Such a line, which a hand edit or a damaged log can leave, would otherwise
stand as the line in force for every later change of its id.

Every run of the tool is a child process in a temp git checkout with a temp home and the
user's git configuration switched off, over the `desk` fixture; the test of a concurrent writer
runs a reader in this process, with its reads patched.
"""

import builtins
import json
import os
from unittest import mock

from tests.test_s2_intake import DESK, Checkout, desk
from tests.test_s4b_raise import Sink
from tests.test_s4e_accept_check import Accepting, said

LISTS = ["--statements", os.path.join(DESK, "statements-counter-app.json"),
         "--statements", os.path.join(DESK, "statements-till-service.json")]
R1_1 = b"record a loan of the item to the member."
R1_2 = b"set its due date by the item's kind."


def above(key, revision):
    """A hand-written line of `key` for R1.1 at `revision`."""
    return ('{"date":"2026-12-11","format":"agentik.spec-allocation/1","id":"R1.1","key":"%s",'
            '"revision":%d,"statements":["counter-app/1.1"]}\n' % (key, revision)).encode()


def second(text):
    """Revision 2 of the fixture's text: R1.1 and R1.2 reworded."""
    data = text.replace(b"\nrevision: 1\n", b"\nrevision: 2\n", 1)
    data = data.replace(R1_1, R1_1[:-1] + b" at once.", 1)
    return data.replace(R1_2, b"set its due date by the kind of the item.", 1)


class Loans(Checkout):
    def setUp(self):
        Checkout.setUp(self)
        self.alog = os.path.join(self.keydir, "allocation.jsonl")
        self.taken(desk(1))
        p = self.run_tool("allocation", "loans", "R1.2", "--to", "counter-app/1.2")
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)

    def append(self, data):
        with open(self.alog, "ab") as fh:
            fh.write(data)

    def broken(self):
        """The bug's state: a line at revision 9, then revision 2 taken in."""
        self.append(above("loans", 9))
        self.taken(second(desk(1)))

    def refused(self, verb, *argv, said, cwd=None):
        """A run that exits 2 in one line holding `said` and writes nothing."""
        before = self.snapshot()
        p = self.run_tool(verb, *argv, cwd=cwd)
        err = p.stderr.decode("utf-8")
        self.assertEqual((p.returncode, err.count("\n")), (2, 1), (p.stdout, err))
        self.assertTrue(err.startswith(verb + ": ") and said in err, err)
        if "--json" in argv:
            obj = json.loads(p.stdout)
            self.assertEqual((obj["ok"], obj["error"]["code"]), (False, "bad_log"))
            self.assertIn(said, obj["error"]["message"])
        else:
            self.assertEqual(p.stdout, b"")
        self.assertEqual(self.snapshot(), before)
        return err

    def kiln(self):
        """A second key, whose logs are sound."""
        self.write(os.path.join(self.req, "kiln.md"),
                   desk(1).replace(b"key: loans\n", b"key: kiln\n", 1))
        p = self.run_tool("intake", "requirements/kiln.md")
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)


WORDS = ("loans: line 2 of the allocation log is at revision 9, above the intake log's last "
         "revision, 2")


class TheCheck(Loans):
    def test_the_check_refuses_a_line_above_the_intakes_revision(self):
        self.broken()
        for extra in ((), ("--json",)):
            with self.subTest(extra=extra):
                self.refused("allocation", "--check", "loans", *(LISTS + list(extra)),
                             said=WORDS)
                self.refused("allocation", "--check", *(LISTS + list(extra)), said=WORDS)

    def test_a_bad_line_in_a_key_not_named_refuses_too(self):
        self.kiln()
        self.broken()
        for extra in ((), ("--json",)):
            with self.subTest(extra=extra):
                self.refused("allocation", "--check", "kiln", *(LISTS + list(extra)),
                             said=WORDS)

    def test_a_key_whose_intake_log_holds_no_revision_refuses_a_line(self):
        self.kiln()
        kiln = os.path.join(self.req, "kiln")
        self.write(os.path.join(kiln, "intake.jsonl"), b"")
        self.write(os.path.join(kiln, "allocation.jsonl"), above("kiln", 1))
        for argv in (("allocation", "--check", "kiln"), ("status", "kiln")):
            with self.subTest(argv=argv):
                self.refused(*(argv + tuple(LISTS)), said="kiln: line 1 of the allocation log"
                             " is at revision 1, and the intake log holds no revision")
        for extra in ((), ("--dry-run",), ("--json",)):
            with self.subTest(extra=extra):
                self.refused("allocation", "kiln", "R1.2", "--to", "counter-app/1.2", *extra,
                             said="kiln: line 1 of the allocation log is at revision 1, and "
                                  "the intake log holds no revision; nothing written")

    def test_two_logs_refused_name_the_intake_logs_fault_as_today(self):
        self.append(b"[1]\n")
        with open(self.log, "ab") as fh:
            fh.write(b"not json\n")
        for argv in (("allocation", "--check", "loans"), ("status", "loans"),
                     ("allocation", "loans", "R1.3", "--to", "counter-app/1.1")):
            with self.subTest(argv=argv):
                err = self.refused(*(argv + (tuple(LISTS) if "R1.3" not in argv else ())),
                                   said="intake.jsonl: line 2")
                self.assertNotIn("allocation.jsonl", err)

    def test_the_writer_refuses_as_before(self):
        self.broken()
        self.refused("allocation", "loans", "R1.3", "--to", "counter-app/1.1",
                     said="loans: the allocation log's last line is at revision 9, above the "
                          "intake log's last revision, 2; nothing written")

    def test_a_line_at_the_intakes_last_revision_reads_as_today(self):
        self.taken(second(desk(1)))
        self.append(above("loans", 2))
        p = self.run_tool("allocation", "--check", "loans", *LISTS)
        out = p.stdout.decode("utf-8")
        self.assertEqual((p.returncode, p.stderr), (1, b""), out)
        self.assertIn("allocation: loans: R1.2: owed since revision 2\n", out)
        self.assertNotIn("R1.1:", out)
        p = self.run_tool("status", "loans", *LISTS)
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
        rows = [x for x in p.stdout.decode("utf-8").split("\n") if x.startswith("| R1.1 ")]
        self.assertEqual(rows, ["| R1.1 | proven | counter-app/1.1 (proven) |"])


class TheStatus(Loans):
    def test_status_refuses_in_each_form_that_reads_the_log(self):
        self.broken()
        for argv in (("loans",), ("loans", "--json"), ("loans", "--write"), (),
                     ("--json",)):
            with self.subTest(argv=argv):
                self.refused("status", *(argv + tuple(LISTS)), said=WORDS)
        self.assertFalse(os.path.exists(os.path.join(self.req, "loans", "STATUS.md")))
        self.refused("status", "loans", "--repo", self.repo, *LISTS, said=WORDS,
                     cwd=self.tmp)

    def test_status_refuses_with_another_key_named(self):
        self.kiln()
        self.broken()
        for extra in ((), ("--json",), ("--write",)):
            with self.subTest(extra=extra):
                self.refused("status", "kiln", *(LISTS + list(extra)), said=WORDS)

    def test_status_check_reads_no_allocation_log_and_is_unchanged(self):
        self.broken()
        p = self.run_tool("status", "--check")
        self.assertNotIn(b"allocation log", p.stderr)


class AConcurrentWriter(Loans):
    """A reader's reads patched: after its first read of the two logs, revision 2 is taken in
    and a line is written at it, before its second read."""

    def run_patched(self, main):
        watched = {os.path.realpath(self.log), os.path.realpath(self.alog)}
        real, seen, done = builtins.open, [], []

        def opened(path, *argv, **kw):
            where = os.path.realpath(path) if isinstance(path, str) else None
            if where in watched and not done:
                if seen and where not in seen:
                    done.append(True)
                    self.taken(second(desk(1)))
                    p = self.run_tool("allocation", "loans", "R1.1", "--to", "counter-app/1.1")
                    self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
                seen.append(where)
            return real(path, *argv, **kw)

        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.repo)
        out, err = Sink(), Sink()
        git = {k: v for k, v in self.env.items() if k.startswith("GIT_") or k == "HOME"}
        with mock.patch.dict(os.environ, git), mock.patch("builtins.open", opened):
            code = main(out, err)
        self.assertTrue(done, "no second read")
        return code, out.buffer.getvalue().decode("utf-8"), err.buffer.getvalue()

    def test_the_check_meets_no_refusal_and_names_the_id_owed(self):
        from tests.test_s4a_allocation_line import alloc
        allocation = alloc()
        code, out, err = self.run_patched(lambda out, err: allocation.main(
            ["--check", "loans"] + LISTS, out, err, env={}))
        self.assertEqual((code, err), (1, b""), out)
        self.assertIn("allocation: loans: R1.1: owed since revision 2\n", out)
        p = self.run_tool("allocation", "--check", "loans", *LISTS)
        self.assertEqual((p.returncode, p.stderr), (1, b""), p.stdout)
        self.assertNotIn(b"R1.1:", p.stdout)

    def test_status_meets_no_refusal_and_names_the_id_owed(self):
        from tests.test_s4a_allocation_line import alloc
        alloc()
        from spec import status
        code, out, err = self.run_patched(lambda out, err: status.main(
            ["loans"] + LISTS, out, err))
        self.assertEqual((code, err), (0, b""), out)
        self.assertIn("| R1.1 | owed | owed since revision 2 |", out)


class TheAccept(Accepting):
    def test_accept_and_its_preview_print_the_not_checked_line(self):
        self.allocated()
        with open(self.alog, "ab") as fh:
            fh.write(above("desk", 9).replace(b"counter-app/1.1", b"widget/1.1"))
        self.take(second(desk(1)))
        p = self.run_tool("allocation", "--check")
        err = p.stderr.decode("utf-8")
        self.assertEqual((p.returncode, p.stdout), (2, b""), err)
        self.assertIn("desk: line %d of the allocation log is at revision 9, above the intake "
                      "log's last revision, 2\n" % len(self.lines()), err)
        line = said("not checked: " + err[len("allocation: "):-1])
        number = self.record("- 2.1 The desk MUST keep each loan.\n")
        self.assertEqual(self.accept(number, "--preview"), line)
        self.assertEqual(self.taken(number), line)
        self.assertTrue(os.path.exists(os.path.join(self.repo, "spec",
                                                    "0002-loans-are-recorded.md")))
