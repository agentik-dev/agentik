"""Packet s4a-allocation, the writer: `agentik spec allocation <key> <id>... (--to <repo>/<N.K>)...
(--choice <repo>/<N>)... | --defer <reason> [--dry-run] [--json]`.

Every run of the verb is a child process in a temp home, inside a git checkout the test makes
under its temp folder, with the user's git configuration switched off. Each refusal leaves the
temp folder's listing and bytes as they were.
"""

import json
import os
from unittest import mock

from tests.test_s2_intake import Checkout, R2_5, R6, TWO, desk, revised, unanswered
from tests.test_s4a_allocation_line import BROKEN_REASONS, alloc

DATE = "2026-12-01"
THREE = revised(TWO, 3, (R6, ""), (R2_5, ""),
                ("## Removed\n", "## Removed\n\n- R6: the staff view moved to the kiosk\n"
                 "- R2.5: the return slot is emptied by hand\n"))
ASKED = revised(TWO, 3, ("## Open questions\n", "## Open questions\n\n- ?2 (R4): Is a fine "
                                                "capped for a member under 16?\n"))


class Desk(Checkout):
    """The desk fixture under the key `desk`, taken in by the intake of this tool."""

    def setUp(self):
        Checkout.setUp(self)
        self.allocation = alloc()
        self.live = os.path.join(self.req, "desk.md")
        self.lives = [self.live]
        self.keydir = os.path.join(self.req, "desk")
        self.log = os.path.join(self.keydir, "intake.jsonl")
        self.alog = os.path.join(self.keydir, "allocation.jsonl")

    def take(self, text):
        data = text if isinstance(text, bytes) else text.encode("utf-8")
        if not os.path.exists(os.path.join(self.keydir, "proposals.jsonl")):
            data = unanswered(data)  # a key with no proposals log answers nothing (row sp1 R3)
        self.write(self.live, data.replace(b"key: loans\n", b"key: desk\n", 1))
        p = self.run_tool("intake", "requirements/desk.md")
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)

    def ok(self, *argv, **env):
        p = self.run_tool("allocation", *argv, **env)
        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
        return p.stdout.decode("utf-8")

    def denied(self, code, *argv, cwd=None):
        """A refused run: its exit, and the temp folder as it was."""
        before = self.snapshot()
        p = self.run_tool("allocation", *argv, cwd=cwd)
        self.assertEqual(p.returncode, code, (p.stdout, p.stderr))
        self.assertEqual(self.snapshot(), before)
        if code == 2:
            self.assertEqual(len(p.stderr.splitlines()), 1, p.stderr)
            if "--json" in argv:
                obj = json.loads(p.stdout)
                self.assertEqual((obj["schema"], obj["ok"]),
                                 ("agentik.spec.allocation-write/1", False))
            else:
                self.assertEqual(p.stdout, b"")
        return p

    def lines(self):
        if not os.path.exists(self.alog):
            return []
        return [json.loads(x) for x in self.read(self.alog).decode("utf-8").splitlines()]

    def line(self, id_, revision, target, date=DATE):
        return self.allocation.line_bytes("desk", id_, revision, date, target)


class Row1TheWriter(Desk):
    def test_two_ids_sent_to_one_statement_append_two_lines_of_the_form(self):
        self.take(desk(1))
        out = self.ok("desk", "R1.1", "R1.2", "--to", "counter/3.1")
        target = {"statements": ["counter/3.1"]}
        self.assertEqual(self.read(self.alog),
                         self.line("R1.1", 1, target) + self.line("R1.2", 1, target))
        self.assertEqual(out, "allocation: desk revision 1: R1.1 R1.2 appended to "
                              "requirements/desk/allocation.jsonl\n")

    def test_dry_run_writes_nothing_and_says_what_it_would(self):
        self.take(desk(1))
        before = self.snapshot()
        out = self.ok("desk", "R1.1", "--to", "counter/3.1", "--dry-run")
        self.assertEqual(self.snapshot(), before)
        self.assertIn("R1.1 would be appended to", out)
        obj = json.loads(self.ok("desk", "R1.1", "--to", "counter/3.1", "--dry-run", "--json"))
        self.assertEqual((obj["written"], [x["id"] for x in obj["lines"]]), (False, ["R1.1"]))
        self.assertEqual(self.snapshot(), before)

    def test_each_target_and_the_order_given(self):
        self.take(desk(1))
        self.ok("desk", "R1.1", "--to", "shelf/2.4", "--to", "counter/3.1")
        self.ok("desk", "R1.2", "--to", "counter/3.1", "--choice", "counter/7")
        self.ok("desk", "R1.3", "--choice", "shelf/2", "--choice=counter/7")
        self.ok("desk", "R1.4", "--defer", "waits for the kiosk's screen")
        self.ok("desk", "R2.1", "Q1", "R1.5", "--to=counter/4.1")
        self.assertEqual([(x["id"], self.allocation.target_of(x)) for x in self.lines()], [
            ("R1.1", {"statements": ["shelf/2.4", "counter/3.1"]}),
            ("R1.2", {"statements": ["counter/3.1"], "choices": ["counter/7"]}),
            ("R1.3", {"choices": ["shelf/2", "counter/7"]}),
            ("R1.4", {"deferred": "waits for the kiosk's screen"}),
            ("R2.1", {"statements": ["counter/4.1"]}),
            ("Q1", {"statements": ["counter/4.1"]}),
            ("R1.5", {"statements": ["counter/4.1"]})])

    def test_an_id_given_twice_counts_once(self):
        self.take(desk(1))
        self.ok("desk", "R1.1", "R1.1", "--to", "counter/3.1")
        self.assertEqual([x["id"] for x in self.lines()], ["R1.1"])

    def test_an_id_whose_newest_line_says_the_same_is_left_out_and_said(self):
        self.take(desk(1))
        self.ok("desk", "R1.1", "--to", "counter/3.1")
        out = self.ok("desk", "R1.1", "R1.2", "--to", "counter/3.1")
        self.assertEqual(out.splitlines()[0], "allocation: desk: left out, its newest line "
                                              "already says this at revision 1: R1.1")
        self.assertEqual([x["id"] for x in self.lines()], ["R1.1", "R1.2"])
        before = self.snapshot()
        out = self.ok("desk", "R1.2", "R1.1", "--to", "counter/3.1")
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(out.endswith("allocation: desk revision 1: nothing to write\n"), out)
        obj = json.loads(self.ok("desk", "R1.1", "--to", "counter/3.1", "--json"))
        self.assertEqual((obj["written"], obj["lines"], obj["same"]), (False, [], ["R1.1"]))

    def test_the_same_id_sent_elsewhere_at_the_same_revision_is_written(self):
        self.take(desk(1))
        self.ok("desk", "R1.1", "--to", "counter/3.1")
        self.ok("desk", "R1.1", "--to", "counter/3.2")
        self.ok("desk", "R1.1", "--to", "counter/3.2", "--to", "counter/3.1")
        found = self.lines()
        self.assertEqual(len(found), 3)
        self.assertEqual(found[-1]["statements"], ["counter/3.2", "counter/3.1"])
        self.take(desk(2))
        self.ok("desk", "R1.1", "--to", "counter/3.2", "--to", "counter/3.1")
        self.assertEqual([x["revision"] for x in self.lines()], [1, 1, 1, 2])

    def test_json_is_one_object_of_the_write_schema(self):
        self.take(desk(1))
        self.ok("desk", "R1.1", "--to", "counter/3.1")
        obj = json.loads(self.ok("desk", "R1.1", "R1.2", "--to", "counter/3.1", "--json"))
        self.assertEqual(obj, {
            "schema": "agentik.spec.allocation-write/1", "ok": True, "tool": "spec",
            "key": "desk", "revision": 1, "written": True, "log": self.alog,
            "lines": [json.loads(self.line("R1.2", 1, {"statements": ["counter/3.1"]}))],
            "same": ["R1.1"]})

    def test_the_date_is_the_intakes_date_variable(self):
        self.take(desk(1))
        self.ok("desk", "R1.1", "--to", "counter/3.1", AGENTIK_SPEC_DATE="2027-02-03")
        self.assertEqual(self.lines()[0]["date"], "2027-02-03")
        before = self.snapshot()
        p = self.run_tool("allocation", "desk", "R1.2", "--to", "counter/3.1",
                          AGENTIK_SPEC_DATE="2027-02-30")
        self.assertEqual((p.returncode, p.stdout), (2, b""))
        self.assertEqual(self.snapshot(), before)


class Row2Refusals(Desk):
    def assert_refused(self, argv, said):
        p = self.denied(1, *argv)
        self.assertEqual(p.stderr, b"")
        self.assertEqual(p.stdout.decode("utf-8").splitlines(),
                         ["allocation: desk: %s: %s" % pair for pair in said])
        obj = json.loads(self.denied(1, *(argv + ("--json",))).stdout)
        self.assertEqual((obj["schema"], obj["written"], obj["lines"]),
                         ("agentik.spec.allocation-write/1", False, []))
        self.assertEqual(obj["refused"], [{"id": i, "reason": r} for i, r in said])

    def test_no_intake_log(self):
        os.makedirs(self.keydir)
        self.assert_refused(("desk", "R1.1", "Q1", "--to", "counter/3.1"),
                            [("R1.1", "no revision of this key is taken in"),
                             ("Q1", "no revision of this key is taken in")])

    def test_an_id_the_last_line_lacks(self):
        self.take(desk(1))
        self.assert_refused(("desk", "R9.1", "?1", "--to", "counter/3.1"),
                            [("R9.1", "not in revision 1, the last taken in"),
                             ("?1", "not in revision 1, the last taken in")])

    def test_an_id_removed_itself_or_by_its_group(self):
        self.take(desk(1))
        self.take(desk(2))
        self.take(THREE)
        self.assert_refused(("desk", "R2.5", "R6.1", "--to", "counter/3.1"),
                            [("R2.5", "removed at revision 3"),
                             ("R6.1", "removed at revision 3")])

    def test_a_goal_a_non_goal_and_a_group(self):
        self.take(desk(1))
        self.assert_refused(("desk", "G1", "N2", "R1", "--defer", "later"),
                            [("G1", "a goal takes no allocation line"),
                             ("N2", "a non-goal takes no allocation line"),
                             ("R1", "a group takes no allocation line")])

    def test_an_id_a_question_holds_itself_or_by_its_group(self):
        self.take(desk(1))
        self.assert_refused(("desk", "Q2", "--to", "counter/3.1"),
                            [("Q2", "an open question holds it (?1)")])
        self.take(desk(2))
        self.ok("desk", "Q2", "--to", "counter/3.1")
        self.take(ASKED)
        self.assert_refused(("desk", "R4.2", "--to", "counter/3.1"),
                            [("R4.2", "an open question holds it (?2)")])

    def test_one_bad_id_among_three_good_ones_writes_nothing(self):
        self.take(desk(1))
        self.assert_refused(("desk", "R1.1", "G1", "R1.2", "R1.3", "--to", "counter/3.1"),
                            [("G1", "a goal takes no allocation line")])


class Row2Usage(Desk):
    def test_usage_errors_exit_2_on_one_stderr_line(self):
        self.take(desk(1))
        cases = (
            (("desk", "R1.1", "--to", "counter/3"), b"--to `counter/3` is not of the form"),
            (("desk", "R1.1", "--to", "a b/3.1"), b"is not of the form <repo>/<N.K>"),
            (("desk", "R1.1", "--choice", "counter/3.1"), b"is not of the form <repo>/<N>"),
            (("desk", "R1.1", "--to", "counter/3.1", "--defer", "later"),
             b"--defer takes the place of --to and --choice"),
            (("desk", "R1.1", "--choice", "counter/3", "--defer", "later"),
             b"--defer takes the place of --to and --choice"),
            (("desk", "R1.1", "--defer", ""), b"--defer takes a reason of one line"),
            (("desk", "R1.1"), b"give a target"),
            (("desk", "R1.1", "--proposal", "P1", "--to", "counter/3.1"),
             b"--proposal takes the place of --to, --choice and --defer"),
            (("desk", "R1.1", "--proposal=P1", "--defer", "later"),
             b"--proposal takes the place of --to, --choice and --defer"),
            (("desk", "R1.1", "--to"), b"--to needs a value"),
            (("desk", "R1.1", "--to", "--json"), b"--to needs a value and the next word is "
                                                 b"`--json`"),
            (("desk", "R1.1", "--to", "counter/3.1", "--to", "counter/3.1"), b"given twice"),
            (("desk", "R1.1", "--to", "counter/3.1", "--colour"), b"no option `--colour`"),
            (("desk", "--to", "counter/3.1"), b"name one or more ids after the key"),
            (("--to", "counter/3.1"), b"name a key"),
            ((), b"name a key"),
        )
        for argv, words in cases:
            with self.subTest(argv=argv):
                p = self.denied(2, *argv)
                self.assertIn(words, p.stderr)
                self.assertTrue(p.stderr.startswith(b"allocation: "), p.stderr)
                self.denied(2, *(argv + ("--json",)))


    def test_a_reason_with_a_control_or_a_line_separator_is_refused(self):
        self.take(desk(1))
        for reason in BROKEN_REASONS:
            with self.subTest(reason=reason):
                p = self.denied(2, "desk", "R1.1", "--defer", reason)
                self.assertIn(b"--defer takes a reason of one line", p.stderr)
                self.denied(2, "desk", "R1.1", "--defer=" + reason, "--json")

    def test_a_space_a_no_break_space_and_a_letter_outside_ascii_are_written_as_themselves(self):
        self.take(desk(1))
        self.ok("desk", "R1.1", "--defer", "naïve until the kiosk opens")
        self.assertIn("\"deferred\":\"naïve until the kiosk opens\"".encode("utf-8"),
                      self.read(self.alog))


class Row2Places(Desk):
    def test_a_key_that_is_no_key_and_a_key_with_no_folder(self):
        self.take(desk(1))
        p = self.denied(2, "Desk", "R1.1", "--to", "counter/3.1")
        self.assertIn(b"`Desk` is no key", p.stderr)
        p = self.denied(2, "till", "R1.1", "--to", "counter/3.1", "--json")
        self.assertIn(b"key `till` has no folder", p.stderr)
        self.assertEqual(json.loads(p.stdout)["error"]["code"], "bad_place")

    def test_a_path_that_leads_out_of_requirements_through_a_link(self):
        self.take(desk(1))
        away = os.path.join(self.tmp, "away")
        os.makedirs(away)
        os.rename(self.keydir, os.path.join(away, "desk"))
        os.symlink(os.path.join(away, "desk"), self.keydir)
        p = self.denied(2, "desk", "R1.1", "--to", "counter/3.1")
        self.assertIn(b"the folder", p.stderr)
        self.assertIn(b"leads out of", p.stderr)
        os.unlink(self.keydir)
        os.rename(os.path.join(away, "desk"), self.keydir)
        for name in ("allocation.jsonl", "intake.jsonl"):
            with self.subTest(name=name):
                path = os.path.join(self.keydir, name)
                outside = os.path.join(away, name)
                if os.path.exists(path):
                    os.rename(path, outside)
                else:
                    self.write(outside, b"")
                os.symlink(outside, path)
                p = self.denied(2, "desk", "R1.1", "--to", "counter/3.1")
                self.assertIn(b"leads out of", p.stderr)
                os.unlink(path)
                os.rename(outside, path)
                if name == "allocation.jsonl":
                    os.unlink(path)

    def test_a_working_folder_in_no_checkout(self):
        loose = os.path.join(self.tmp, "loose")
        os.makedirs(os.path.join(loose, "requirements", "desk"))
        p = self.denied(2, "desk", "R1.1", "--to", "counter/3.1", cwd=loose)
        self.assertIn(b"no git checkout", p.stderr)

    def test_a_log_the_reader_refuses(self):
        self.take(desk(1))
        good = self.line("R1.1", 1, {"statements": ["counter/3.1"]})
        for data, words in ((good + b"\n", b"line 2 is blank"),
                            (good[:-1], b"line 1 has no newline at its end"),
                            (good.replace(b"desk", b"till"), b"line 1 is of key `till`")):
            with self.subTest(words=words):
                self.write(self.alog, data)
                p = self.denied(2, "desk", "R1.2", "--to", "counter/3.1")
                self.assertIn(b"allocation.jsonl: " + words, p.stderr)
        os.unlink(self.alog)
        intake_log = self.read(self.log)
        self.write(self.log, intake_log[:-1])
        p = self.denied(2, "desk", "R1.2", "--to", "counter/3.1")
        self.assertIn(b"intake.jsonl: line 1 has no newline", p.stderr)


    def test_a_log_whose_last_revision_is_above_the_intakes_is_never_written_below_it(self):
        self.take(desk(1))
        self.write(self.alog, self.line("R1.1", 2, {"statements": ["counter/3.1"]}))
        argv = ("desk", "R1.2", "--to", "counter/3.1")
        for extra in ((), ("--dry-run",), ("--json",), ("--dry-run", "--json")):
            with self.subTest(extra=extra):
                p = self.denied(2, *(argv + extra))
                self.assertIn(b"allocation: desk: the allocation log's last line is at revision"
                              b" 2, above the intake log's last revision, 1; nothing written",
                              p.stderr)
        self.take(desk(2))
        self.ok(*argv)
        self.take(THREE)
        self.ok("desk", "R1.3", "--to", "counter/3.1")
        self.assertEqual([(x["id"], x["revision"]) for x in self.lines()],
                         [("R1.1", 2), ("R1.2", 2), ("R1.3", 3)])


class Row2CutShort(Desk):
    def test_a_write_cut_short_leaves_the_logs_bytes(self):
        a = self.allocation
        good = self.line("R1.1", 1, {"statements": ["counter/3.1"]})
        self.write(self.alog, good)
        real = os.write
        with mock.patch("os.write", lambda fd, data: real(fd, data[:7])):
            with self.assertRaises(OSError):
                a.append(self.alog, good + good)
        self.assertEqual(self.read(self.alog), good)

        def broken(fd, data):
            real(fd, data[:5])
            raise OSError(28, "No space left on device")
        with mock.patch("os.write", broken):
            with self.assertRaises(OSError):
                a.append(self.alog, good)
        self.assertEqual(self.read(self.alog), good)
        a.append(self.alog, good)
        self.assertEqual(self.read(self.alog), good + good)

    def test_a_log_whose_last_line_has_no_newline_is_never_appended_to(self):
        good = self.line("R1.1", 1, {"statements": ["counter/3.1"]})
        self.write(self.alog, good[:-1])
        with self.assertRaises(OSError):
            self.allocation.append(self.alog, good)
        self.assertEqual(self.read(self.alog), good[:-1])

    def test_a_log_that_cannot_be_written_exits_2_and_keeps_its_bytes(self):
        self.take(desk(1))
        self.write(self.alog, b"")
        os.chmod(self.alog, 0o444)
        self.addCleanup(os.chmod, self.alog, 0o644)
        p = self.denied(2, "desk", "R1.1", "--to", "counter/3.1")
        self.assertIn(b"cannot append to the allocation log", p.stderr)


class Row3TheSurface(Desk):
    def test_describe_the_help_and_the_exit_table_name_the_verb(self):
        p = self.run_tool("describe", "--json")
        self.assertEqual((p.returncode, p.stderr), (0, b""))
        answer = json.loads(p.stdout)
        verbs = [v["name"] for v in answer["verbs"]]
        self.assertEqual(verbs[verbs.index("status") + 1], "allocation")
        self.assertIn("Send requirement ids to statements, choices or a deferral.",
                      [v["summary"] for v in answer["verbs"]])
        for argv in (("allocation", "--help"), ("help", "allocation"),
                     ("allocation", "desk", "-h")):
            with self.subTest(argv=argv):
                text = self.run_tool(*argv).stdout.decode("utf-8")
                self.assertTrue(text.startswith("usage: agentik spec allocation <key> <id>..."),
                                text)
                self.assertIn("--defer <reason>", text)
                self.assertIn("agentik.spec.allocation-write/1", text)
                self.assertIn("\n     allocation: an id refused;\n", text)
        top = self.run_tool("--help").stdout.decode("utf-8")
        self.assertIn("  allocation    Send requirement ids", top)
        self.assertIn("\n     allocation: an id refused;\n", top)

    def test_the_page_holds_the_line_and_the_writer(self):
        from tests.test_s2_intake import ROOT
        with open(os.path.join(ROOT, "docs", "spec-allocation.md"), encoding="utf-8") as fh:
            page = fh.read()
        for words in ("## The line", "## The writer", "agentik.spec-allocation/1",
                      "agentik.spec.allocation-write/1", "--defer <reason>"):
            with self.subTest(words=words):
                self.assertIn(words, page)
