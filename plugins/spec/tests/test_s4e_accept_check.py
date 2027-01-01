"""Packet s4e-accept-check: `accept` runs the allocation's check after its write and prints
one line on stderr, `accept: allocation: <what>; <n> owed; agentik spec allocation --check`.

Every run of the tool is a child process in a temp home, inside a git checkout the test makes
under its temp folder, with the user's git configuration switched off; the checkout is its own
records holder. Each accept runs twice: in the checkout and in a copy of it with no
`requirements/` folder, where no line of the allocation is printed; the exit, the stdout, the
files written and every other stderr line of the two are the same.
"""

import io
import os
import shutil
import subprocess
from unittest import mock

from tests.test_s2_intake import desk
from tests.test_s4a_allocation_check import ALL_BUT_HELD
from tests.test_s4a_allocation_write import Desk
from tests._timing import scaled

HINT = "; agentik spec allocation --check"
R1 = ("- 1.1 The desk MUST record each loan.\n"
      "- 1.2 The desk MUST date each loan.\n"
      "- 1.3 The desk MUST name each borrower.\n")
REWORD_2 = "- 2.1 The desk MUST date each loan in UTC. (rewords 1.2)\n"


def said(what):
    return "accept: allocation: %s%s" % (what, HINT)


class Accepting(Desk):
    def setUp(self):
        Desk.setUp(self)
        self.env.update({"GIT_AUTHOR_NAME": "tester", "GIT_AUTHOR_EMAIL": "tester",
                         "GIT_COMMITTER_NAME": "tester", "GIT_COMMITTER_EMAIL": "tester"})
        subprocess.run(["git", "-C", self.repo, "symbolic-ref", "HEAD", "refs/heads/main"],
                       env=self.env, check=True, timeout=scaled(30))
        self.take(desk(1))
        self.twins = 0

    def record(self, lines, title="Loans are recorded"):
        """A draft spec record of `lines`: its number."""
        p = self.run_tool("propose", "--title", title, "--area", "Desk")
        self.assertEqual(p.returncode, 0, p.stderr)
        drafts = os.path.join(self.repo, "spec", "proposed")
        name = max(os.listdir(drafts))
        path = os.path.join(drafts, name)
        text = self.read(path).decode("utf-8")
        self.write(path, text[:text.index("Replace this line")] + lines)
        return name[:4].lstrip("0")

    def files(self, top):
        """Every file of the checkout but `.git` and `requirements/`, with its bytes."""
        found = {}
        for folder, dirs, names in os.walk(top):
            if folder == top:
                dirs[:] = [d for d in dirs if d not in (".git", "requirements")]
            for name in names:
                path = os.path.join(folder, name)
                with open(path, "rb") as fh:
                    found[os.path.relpath(path, top)] = fh.read()
        return found

    def accept(self, *argv, code=0):
        """`accept argv` here and in a copy with no requirements folder: the allocation line,
        or None."""
        self.twins += 1
        twin = os.path.join(self.tmp, "twin-%d" % self.twins)
        shutil.copytree(self.repo, twin, symlinks=True, ignore=lambda folder, names: [
            "requirements"] if folder == self.repo else [])
        p = self.run_tool("accept", *argv)
        q = self.run_tool("accept", *argv, cwd=twin)
        self.assertEqual((p.returncode, p.stdout), (code, q.stdout), p.stderr)
        self.assertEqual(q.returncode, code)
        self.assertEqual(self.files(self.repo), self.files(twin))
        lines = p.stderr.decode("utf-8").split("\n")
        mine = [x for x in lines if x.startswith("accept: allocation")]
        self.assertEqual("\n".join(x for x in lines if x not in mine), q.stderr.decode("utf-8"))
        self.assertNotIn("accept: allocation", q.stderr.decode("utf-8"))
        self.assertLessEqual(len(mine), 1, mine)
        if mine:
            self.assertEqual(lines[-2:], [mine[0], ""])
            return mine[0]
        return None

    def taken(self, *argv):
        return self.accept(*(argv + ("--source", "the product side")))

    def allocated(self):
        """Spec record 1 accepted, then R1.1 to widget/1.2, R1.2 to widget/1.3 and every other
        id but the held one to widget/1.1."""
        self.assertEqual(self.taken(self.record(R1)), said("no id made suspect; 26 owed"))
        self.ok("desk", *([x for x in ALL_BUT_HELD if x not in ("R1.1", "R1.2")]
                          + ["--to", "widget/1.1"]))
        self.ok("desk", "R1.1", "--to", "widget/1.2")
        self.ok("desk", "R1.2", "--to", "widget/1.3")

    def check(self):
        p = self.run_tool("allocation", "--check")
        return p.returncode, p.stdout.decode("utf-8"), p.stderr.decode("utf-8")


class Line1EachWayOutOfForce(Accepting):
    def test_a_reword_names_the_id_and_the_check_then_says_not_in_force(self):
        self.allocated()
        self.assertEqual(self.taken(self.record(REWORD_2)),
                         said("suspect by this batch: desk R1.1; 0 owed"))
        code, out, _err = self.check()
        self.assertEqual(code, 1)
        self.assertIn("allocation: desk: R1.1: not in force: widget/1.2, reworded as "
                      "widget/2.1\n", out)

    def test_a_replace_names_the_id(self):
        self.allocated()
        self.assertEqual(self.taken(self.record(
            "- 2.1 The desk MUST stamp each loan. (replaces 1.2)\n")),
            said("suspect by this batch: desk R1.1; 0 owed"))
        self.assertIn("R1.1: not in force: widget/1.2, replaced by widget/2.1\n",
                      self.check()[1])

    def test_a_retirement_names_the_id(self):
        self.allocated()
        self.assertEqual(self.taken(self.record("- retires 1.3\n")),
                         said("suspect by this batch: desk R1.2; 0 owed"))
        self.assertIn("R1.2: not in force: widget/1.3, retired by spec record 2\n",
                      self.check()[1])

    def test_a_close_unbuilt_names_the_id(self):
        self.allocated()
        self.assertEqual(self.taken(self.record("- retires 1.3 (unbuilt)\n")),
                         said("suspect by this batch: desk R1.2; 0 owed"))
        self.assertIn("R1.2: not in force: widget/1.3, closed unbuilt by spec record 2\n",
                      self.check()[1])


class Line2AddsAlone(Accepting):
    def test_a_record_that_adds_alone_says_no_id_and_the_holders_owed_count(self):
        self.allocated()
        self.ok("desk", "R1.1", "--defer", "later")
        self.assertEqual(self.taken(self.record("- 2.1 The desk MUST keep each loan.\n")),
                         said("no id made suspect; 0 owed"))
        self.write(os.path.join(self.req, "annex.md"),
                   desk(1).replace(b"key: loans\n", b"key: annex\n", 1))
        p = self.run_tool("intake", "requirements/annex.md")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.taken(self.record("- 3.1 The desk MUST list each loan.\n")),
                         said("no id made suspect; 26 owed"))


class Line3SuspectBefore(Accepting):
    def test_an_id_suspect_by_a_statement_the_batch_leaves_is_not_named(self):
        self.allocated()
        self.assertEqual(self.taken(self.record(REWORD_2)),
                         said("suspect by this batch: desk R1.1; 0 owed"))
        self.assertEqual(self.taken(self.record("- 3.1 The desk MUST name each member. "
                                                "(rewords 1.3)\n")),
                         said("suspect by this batch: desk R1.2; 0 owed"))


class TheOrderAndTheCut(Accepting):
    def test_two_records_two_keys_the_keys_in_name_order_the_ids_in_file_order(self):
        self.write(os.path.join(self.req, "annex.md"),
                   desk(1).replace(b"key: loans\n", b"key: annex\n", 1))
        p = self.run_tool("intake", "requirements/annex.md")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.taken(self.record(R1)), said("no id made suspect; 52 owed"))
        self.ok("desk", *([x for x in ALL_BUT_HELD if x not in ("R1.1", "R3.1")]
                          + ["--to", "widget/1.1"]))
        self.ok("desk", "R3.1", "--to", "widget/1.2")
        self.ok("desk", "R1.1", "--to", "widget/1.3")
        self.ok("annex", *([x for x in ALL_BUT_HELD if x != "R2.1"] + ["--to", "widget/1.1"]))
        self.ok("annex", "R2.1", "--to", "widget/1.3")
        two = self.record(REWORD_2)
        three = self.record("- retires 1.3\n", "Borrowers are not named")
        self.assertEqual(self.taken(two, three),
                         said("suspect by this batch: annex R2.1, desk R1.1 R3.1; 0 owed"))

    def test_21_ids_name_20_and_count_1_more(self):
        self.assertEqual(self.taken(self.record(R1)), said("no id made suspect; 26 owed"))
        order = sorted(ALL_BUT_HELD, key=self.allocation.file_order)
        self.ok("desk", *(order[:21] + ["--to", "widget/1.2"]))
        self.ok("desk", *(order[21:] + ["--to", "widget/1.1"]))
        self.assertEqual(self.taken(self.record(REWORD_2)), said(
            "suspect by this batch: desk %s and 1 more; 0 owed" % " ".join(order[:20])))

    def test_a_line_to_another_repo_with_no_list_is_not_named_and_stops_nothing(self):
        self.allocated()
        self.ok("desk", "R1.1", "--to", "counter/1.2")
        self.assertEqual(self.taken(self.record(
            REWORD_2 + "- 2.2 The desk MUST name each member. (rewords 1.3)\n")),
            said("suspect by this batch: desk R1.2; 0 owed"))

    def test_a_removal_left_in_a_new_draft_by_except_names_no_id(self):
        self.allocated()
        two = self.record(REWORD_2 + "- 2.2 The desk MUST keep each loan.\n")
        self.assertEqual(self.taken(two, "--except", two + ".1"),
                         said("no id made suspect; 0 owed"))
        self.assertTrue(os.path.exists(os.path.join(self.repo, "spec", "proposed")))
        self.assertEqual(self.check()[0], 0)


class Line4AHolderNotRead(Accepting):
    def not_checked(self, path, data):
        """`path` made `data`, then a batch: the `not checked` line in the check's words."""
        self.allocated()
        with open(path, "ab") as fh:
            fh.write(data)
        code, out, err = self.check()
        self.assertEqual((code, out), (2, ""), err)
        self.assertTrue(err.startswith("allocation: ") and err.endswith("\n"), err)
        self.assertEqual(self.taken(self.record(REWORD_2)),
                         said("not checked: " + err[len("allocation: "):-1]))
        self.assertTrue(os.path.exists(os.path.join(self.repo, "spec", "0002-loans-are-"
                                                                       "recorded.md")))

    def test_an_intake_log_its_reader_refuses(self):
        self.not_checked(self.log, b"not json\n")

    def test_an_allocation_log_its_reader_refuses(self):
        self.not_checked(self.alog, b"[1]\n")

    def test_a_proposals_log_its_reader_refuses(self):
        self.not_checked(os.path.join(self.keydir, "proposals.jsonl"), b"[1]\n")

    def test_a_requirements_folder_that_cannot_be_listed(self):
        if os.geteuid() == 0:
            self.skipTest("a folder's mode binds no one under uid 0")
        self.allocated()
        two = self.record(REWORD_2)
        os.chmod(self.req, 0o300)
        self.addCleanup(os.chmod, self.req, 0o755)
        line = self.taken(two)
        self.assertTrue(line.startswith("accept: allocation: not checked: "), line)
        self.assertIn("cannot list the requirements folder", line)
        self.assertTrue(line.endswith(HINT), line)

    def test_a_fault_inside_the_check_is_the_not_checked_line_and_the_exit_is_0(self):
        self.allocated()
        two = self.record(REWORD_2)
        from spec import store
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch("spec.states.states_of", side_effect=RuntimeError("a made fault")):
            code = store.main("accept", [two, "--source", "the product side", "--repo",
                                         self.repo], out, err, env=dict(self.env))
        self.assertEqual(code, 0, err.getvalue())
        self.assertTrue(err.getvalue().endswith(said("not checked: a made fault") + "\n"),
                        err.getvalue())
        self.assertIn("Recorded: spec record 2.", out.getvalue())


class Line5NoKey(Accepting):
    def test_no_key_with_an_intake_log_and_no_requirements_folder_print_no_line(self):
        self.allocated()
        os.rename(self.log, self.log + ".away")
        self.assertIsNone(self.taken(self.record(REWORD_2)))
        shutil.rmtree(self.req)
        self.assertIsNone(self.taken(self.record("- retires 1.3\n")))


class TheRefusedBatch(Accepting):
    def test_a_refused_accept_prints_no_line_of_the_allocation(self):
        self.allocated()
        self.assertIsNone(self.accept("9", "--source", "the product side", code=1))
        self.assertIsNone(self.accept(self.record("- retires 1.7\n"), "--source", "x",
                                      code=1))
