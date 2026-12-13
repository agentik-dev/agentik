"""Packet sb3-adopt: `adopt FILE`, which makes a spec store from a ledger's statements export.

Each test runs the tool as a child process in a temp home, inside a git repository the test
makes under its temp folder, with the user's git configuration switched off; the write cut at
each rename runs in process with the same environment. The exports are the two fixtures in
`tests/fixtures/` and ones a test writes.
"""

import copy
import io
import json
import os
import stat
import unittest
from unittest import mock

from tests.test_sb1_store import Temp
from spec import speclog, store

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
NINE = os.path.join(FIXTURES, "export-nine-adrs.json")
ONE = os.path.join(FIXTURES, "export-one-milestone.json")
FEATURE = ("Feature: Queue\n\n  @adr-9.1\n  Scenario: A large job is refused\n    Given a job\n"
           "    Then it is refused\n\n  @spec-4.1\n  Scenario: The admin socket\n"
           "    Given a peer\n    Then it is served\n")
COVERAGE = "- 2.1 to 2.2: The daemon keeps two limits: ten jobs, and one printer a job."
WHOLE = "The daemon keeps two limits: ten jobs, and one printer a job."


def load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def ledger_adr(number, statements, status="accepted", coverage=None, **more):
    item = {"adr": number, "title": "Decision %d" % number, "area": "Queue",
            "date": "2026-01-%02d" % number, "source": None, "status": status,
            "digest": "sha256:" + "0" * 64, "proof": None, "supersedes": [],
            "superseded_by": None, "prose": False,
            "statements": [{"id": i, "text": t, "rewords": [], "replaces": []}
                           for i, t in statements],
            "retires": [], "coverage": coverage}
    item.update(more)
    return item


def event(kind, number, adds=(), retires=(), **more):
    found = {"event": kind, "adr": number, "date": "2026-01-%02d" % number,
             "digest": "sha256:" + "1" * 64}
    if kind != "reject":
        found.update({"adds": list(adds), "retires": list(retires)})
    found.update(more)
    return found


def export(adrs, events, in_force, removed=(), milestones=(), next_=None):
    return {"schema": "agentik.decisions.statements-export/1",
            "tags": {"tag-adr": "adr", "tag-reverses": "reverses-adr",
                     "tag-milestone": "milestone", "tag-pending": "pending",
                     "tag-manual": "manual"},
            "next": next_ or max(a["adr"] for a in adrs) + 1, "adrs": adrs,
            "log": [{"line": i, "event": e} for i, e in enumerate(events, 1)],
            "milestones": list(milestones),
            "in_force": [{"id": i, "text": t, "adr": int(i.split(".")[0]), "area": "Queue"}
                         for i, t in in_force],
            "removed": list(removed)}


def imported_export(converted):
    """ADR 2 imported, and converted where `converted`; ADR 3 imported."""
    if converted:
        two = ledger_adr(2, [("2.1", "`spoold` MUST queue at most ten jobs."),
                             ("2.2", "`spoold` MUST send a job to one printer.")],
                         coverage=COVERAGE)
        tail = [event("convert", 2, ["2.1", "2.2"], ["2.0"], source="the conversion")]
        force = [("2.1", two["statements"][0]["text"]), ("2.2", two["statements"][1]["text"])]
        removed = [{"id": "2.0", "how": "rewords", "by": 2, "into": ["2.1", "2.2"]}]
    else:
        two = ledger_adr(2, [("2.0", WHOLE)], status="imported")
        tail, force, removed = [], [("2.0", WHOLE)], []
    three = ledger_adr(3, [("3.0", "Every job is logged with its owner.")], status="imported")
    events = [{"event": "migrate", "date": "2026-01-01"}, event("import", 2, ["2.0"]),
              event("import", 3, ["3.0"])] + tail
    return export([two, three], events, force + [("3.0", three["statements"][0]["text"])],
                  removed)


class Adopt(Temp):
    def save(self, data, name=None):
        self.saved = getattr(self, "saved", 0) + 1
        path = os.path.join(self.tmp, name or "export-%d.json" % self.saved)
        with open(path, "wb") as fh:
            fh.write(data if isinstance(data, bytes) else
                     json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))
        return path

    def log_lines(self):
        return [json.loads(line) for line in self.read("spec", "log.jsonl").split("\n") if line]


class TheAcceptance(Adopt):
    def test_line_1_the_nine_adr_fixture(self):
        out = self.ok("adopt", NINE)
        self.assertEqual(out.splitlines()[:2], [
            "Adopted: 9 spec records, 13 statements in force, 3 removed, 0 milestones; the "
            "next number is 10.", "No spec record: none."])
        records = [n for n in os.listdir(self.path("spec")) if n[0].isdigit()]
        self.assertEqual(len(records), 9)
        lines = self.log_lines()
        self.assertEqual([(e["event"], e["spec"], e["as"]) for e in lines],
                         [("adopt", n, "accept") for n in range(1, 10)])
        self.assertEqual(list(lines[0]), ["event", "spec", "date", "digest", "adds", "retires",
                                          "source", "as"])
        self.assertEqual(self.run_tool("render", "--check").returncode, 0)
        data = load(NINE)
        answer = json.loads(self.ok("statements", "--json", "--all"))
        self.assertEqual([{"id": s["id"], "text": s["text"], "adr": s["record"],
                           "area": s["area"]} for s in answer["statements"]], data["in_force"])
        self.assertEqual([{"id": s["id"], "how": s["by"]["kind"], "by": s["by"]["record"],
                           "into": [s["by"]["statement"]]} for s in answer["removed"]],
                         data["removed"])
        self.assertIn("first-number: 10\ntag-adr: adr\n", self.read("SPEC.md"))
        self.assertIn("spec/log.jsonl merge=union", self.read(".gitattributes"))

    def test_line_2_the_milestone_fixture(self):
        self.ok("adopt", ONE)
        lines = self.log_lines()
        self.assertEqual([e["event"] for e in lines],
                         ["adopt", "milestone-open", "milestone-accept"])
        self.assertEqual(lines[2]["log"], 2)
        self.assertEqual(lines[2]["proven"], ["1.%d" % k for k in range(1, 6)])
        self.assertEqual(self.run_tool("render", "--check").returncode, 0)
        out = self.ok("log", "--milestone", "0")
        p = self.run_tool("trace", "--milestone", "0")
        self.assertIn("milestone-accept 0 the maintainer; log 2\nin force at its "
                      "acceptance:\n1.1   proven\n", out)
        self.assertEqual((p.returncode, p.stdout), (0, b"trace: no test is tagged "
                                                       b"@milestone-0\n"))

    def test_line_3_one_byte_of_in_force_is_exit_1_and_writes_nothing(self):
        data = load(NINE)
        data["in_force"][3]["text"] += "!"
        p = self.refused(["adopt", self.save(data)], 1, "adopt: statement 4.1: its text "
                         "differs from the export's")
        self.assertIn("adopt: 1 difference between the export and its replay; nothing "
                      "written", p.stderr.decode("utf-8"))

    def test_line_4_propose_after_adopt_starts_at_next(self):
        self.ok("adopt", NINE)
        self.assertIn("draft spec record 10;", self.ok("propose", "--title", "T", "--area", "A"))
        self.assertIn("draft spec record 10 is now spec record 11",
                      self.ok("propose", "--renumber", "10"))
        other = self.checkout("other")
        self.assertIn("draft spec record 1;", self.ok("propose", "--title", "T", "--area", "A",
                                                      "--repo", other))

    def test_line_5_an_imported_then_a_converted_record(self):
        self.ok("adopt", self.save(imported_export(False)))
        self.assertIn("status: imported", self.read("spec", "0002-decision-2.md"))
        self.assertIn("- 2.0 " + WHOLE, self.read("spec", "0002-decision-2.md"))
        self.assertEqual(self.run_tool("render", "--check").returncode, 0)
        other = self.checkout("converted")
        self.ok("adopt", self.save(imported_export(True), "c.json"), "--repo", other)
        with open(os.path.join(other, "spec", "log.jsonl"), "rb") as fh:
            lines = [json.loads(line) for line in fh.read().decode("utf-8").split("\n") if line]
        self.assertEqual([(e["spec"], e["as"], e["adds"]) for e in lines],
                         [(2, "import", ["2.0"]), (3, "import", ["3.0"]),
                          (2, "convert", ["2.1", "2.2"])])
        self.assertEqual(lines[0]["digest"], lines[2]["digest"])
        self.assertEqual(lines[2]["retires"], ["2.0"])
        self.assertEqual(self.run_tool("render", "--check", "--repo", other).returncode, 0)
        state = speclog.fold(os.path.join(other, "spec"))
        self.assertEqual(state.status(2), "accepted")
        self.assertEqual(state.status(3), "imported")
        self.assertEqual(state.removed["2.0"], ("rewords", None, 2))
        then = speclog.before(state, 2)
        self.assertEqual(then.live["2.0"][0], WHOLE)
        self.assertEqual(then.status(2), "imported")

    def test_accept_after_adopt_supersedes_an_imported_record(self):
        for how in ("rewords", "replaces"):
            with self.subTest(how=how):
                self.repo = self.checkout(how)
                self.ok("adopt", self.save(imported_export(False)))
                number, _rel = self.propose("Two limits", "Queue", "- 4.1 `spoold` MUST queue "
                                            "at most ten jobs. (%s 2.0)\n" % how)
                self.ok("accept", str(number), "--source", "the maintainer")
                p = self.run_tool("render", "--check")
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertIn("\nstatus: superseded\n", self.read("spec", "0002-decision-2.md"))
                self.assertIn("\nstatus: imported\n", self.read("spec", "0003-decision-3.md"))

    def test_line_6_describe_lists_adopt(self):
        answer = json.loads(self.ok("describe", "--json"))
        self.assertIn("adopt", [v["name"] for v in answer["verbs"]])
        self.assertIn("\n     adopt: a difference between the export and what would be "
                      "written\n  2  usage:", self.ok("adopt", "--help"))


class TheRefusals(Adopt):
    def test_each_refusal_of_the_reading_is_exit_2_and_writes_nothing(self):
        good = load(NINE)

        def changed(change):
            data = copy.deepcopy(good)
            change(data)
            return self.save(data)
        cases = [
            (self.save(b"not json"), "not JSON"),
            (self.save(b"[1]"), "not a JSON object"),
            (self.save(b"\xff{}"), "not UTF-8"),
            (self.save(b'{"schema": 1, "schema": 2}'), "the key 'schema' is given twice"),
            (self.save(json.dumps(dict(good, next=1234567890)).encode()), "no integer of at "
             "most 9 digits"),
            (changed(lambda d: d.update(schema="other/1")), "adopt reads agentik.decisions"),
            (changed(lambda d: d.pop("removed")), "the top: the key removed is absent"),
            (changed(lambda d: d.update(next="10")), "the key next is not an integer"),
            (changed(lambda d: d["adrs"][0].update(prose=0)), "the key prose is not true or "
             "false"),
            (changed(lambda d: d["adrs"].append(copy.deepcopy(d["adrs"][0]))),
             "ADR 1 is given twice"),
            (changed(lambda d: d["adrs"][1].update(title="Two\nlines")), "ADR 2: its title "
             "holds a line break"),
            (changed(lambda d: d["adrs"][1]["statements"][0].update(id="3.1")),
             "ADR 2: the statement id '3.1' is not 2.K"),
            (changed(lambda d: d["log"][0]["event"].update(adr=12)), "names ADR 12, which "
             "adrs lacks"),
            (changed(lambda d: d["log"][8].update(line=10)), "log[8]: its line is 10"),
            (changed(lambda d: d["tags"].update({"tag-pending": "adr"})), "adopt: tags:"),
            (changed(lambda d: d.update(next=0)), "next is 0"),
        ]
        for path, said in cases:
            with self.subTest(said=said):
                self.refused(["adopt", path], 2, said)
        data = copy.deepcopy(good)
        data["log"] = data["log"][:-1]
        data["adrs"][8]["statements"] = []
        self.refused(["adopt", self.save(data)], 1, "statement 8.1")
        big = os.path.join(self.tmp, "big.json")
        with open(big, "wb") as fh:
            fh.truncate(store.speclog.MAX_NUMBER // 100)
        self.refused(["adopt", big], 2, "larger than 8 MB")
        self.refused(["adopt"], 2, "name the export FILE")

    def test_a_log_lines_source_with_a_line_break_or_a_control_character(self):
        for char in ("\n", "\r", "\u2028", "\u2029", "\x85", "\x7f", "\x00", "\t", "\x1f"):
            with self.subTest(char=repr(char)):
                data = imported_export(True)
                data["log"][1]["event"]["source"] = "A%sB" % char
                self.refused(["adopt", self.save(data)], 2, "adopt: log line 2: its source "
                             "holds a line break or a control character; nothing written")
        data = imported_export(True)
        data["log"][3]["event"]["source"] = 7
        self.refused(["adopt", self.save(data)], 2, "adopt: log line 4: the key source is not "
                     "a string or null")

    def test_an_adr_with_a_record_and_no_log_line(self):
        data = load(NINE)
        data["log"] = data["log"][:-1]
        self.refused(["adopt", self.save(data)], 2, "ADR 9 has statements and no log line")

    def test_a_second_adopt_a_linked_worktree_and_another_branch(self):
        self.ok("adopt", NINE)
        self.refused(["adopt", NINE], 2, "holds a spec store already")
        other = self.checkout("branch")
        self.git(other, "commit", "-q", "--allow-empty", "-m", "one")
        self.git(other, "checkout", "-q", "-b", "side")
        self.refused(["adopt", NINE, "--repo", other], 2, "on branch side, and adopt runs only")
        self.git(other, "checkout", "-q", "main")
        linked = os.path.join(self.tmp, "linked")
        self.git(other, "worktree", "add", "-q", linked, "-b", "linked")
        self.refused(["adopt", NINE, "--repo", linked], 2, "a linked worktree")
        self.assertIn("Adopt: 9 spec records", self.ok("adopt", NINE, "--preview",
                                                       "--repo", linked))

    def test_preview_writes_nothing(self):
        before = self.listing()
        out = self.ok("adopt", ONE, "--preview")
        self.assertIn("would write spec/log.jsonl", out)
        self.assertIn("would write SPEC.md", out)
        self.assertEqual(self.listing(), before)

    def test_a_write_cut_at_each_rename_leaves_nothing(self):
        before = self.listing()
        for cut in range(1, 13):
            with self.subTest(cut=cut):
                real, calls = os.replace, []

                def failing(src, dst):
                    calls.append(dst)
                    if len(calls) == cut:
                        raise OSError(28, "No space left on device")
                    return real(src, dst)
                out, err = io.StringIO(), io.StringIO()
                with mock.patch.dict(os.environ, self.env, clear=True), \
                        mock.patch("os.replace", failing):
                    code = store.main("adopt", [NINE, "--repo", self.repo], out, err,
                                      env=dict(self.env))
                self.assertEqual(code, 2, err.getvalue())
                self.assertIn("unwritable", err.getvalue())
                self.assertEqual(self.listing(), before)

    def test_a_folder_that_cannot_be_made(self):
        os.chmod(self.repo, 0o555)
        self.addCleanup(os.chmod, self.repo, 0o755)
        if os.access(self.repo, os.W_OK):
            self.skipTest("a read-only folder is writable to this user")
        self.refused(["adopt", NINE], 2, "adopt: spec: unwritable (")
        self.refused(["propose", "--title", "T", "--area", "A"], 2,
                     "propose: spec: unwritable (")
        self.assertEqual(stat.S_IMODE(os.stat(self.repo).st_mode), 0o555)


class TheCheckOfTheMove(Adopt):
    """R6, one part at a time: an export changed in that one part is exit 1, its line names
    the id or the number, and the checkout's listing and bytes are equal before and after."""

    def differs(self, base, change, said):
        data = load(base)
        change(data)
        p = self.refused(["adopt", self.save(data)], 1, said)
        self.assertNotIn("Traceback", p.stderr.decode("utf-8"))

    def test_the_milestones_log_is_compared_as_given(self):
        for value in (None, -2, -1, 1):
            with self.subTest(log=value):
                self.differs(ONE, lambda d: d["milestones"][0].update(log=value),
                             "adopt: milestone 0: its accept line differs from the export's")
        data = load(ONE)
        data["milestones"][0]["log"] = 2
        text = json.dumps(data).replace('"log": 2}', '"log": 1.5}')
        self.assertIn('"log": 1.5}', text)
        self.refused(["adopt", self.save(text.encode("utf-8"))], 2, "the number 1.5 is no "
                     "integer")

    def test_a_statement_in_force_that_the_replay_does_not_hold(self):
        self.differs(NINE, lambda d: d["in_force"].append(
            {"id": "9.7", "text": "`spoold` MUST log.", "adr": 9, "area": "Queue"}),
            "adopt: statement 9.7: in force in the export, and not after the replay")

    def test_a_removed_entrys_how_by_and_into(self):
        for key, value in (("how", "replaces"), ("by", 9), ("into", ["7.2"])):
            with self.subTest(key=key):
                self.differs(NINE, lambda d: d["removed"][1].update({key: value}),
                             "adopt: statement 3.1: its removal's %s differs from the "
                             "export's" % key)

    def test_a_records_status(self):
        self.differs(NINE, lambda d: d["adrs"][2].update(status="accepted"),
                     "adopt: ADR 3: the replay makes it superseded, and the export accepted")

    def test_a_milestones_title(self):
        self.differs(ONE, lambda d: d["milestones"][0].update(title="another title"),
                     "adopt: milestone 0: its open line differs from the export's")


class TheStore(Adopt):
    def test_an_export_with_no_statement(self):
        data = export([ledger_adr(1, [], prose=True)], [event("accept", 1)], [], next_=4)
        out = self.ok("adopt", self.save(data))
        self.assertIn("Adopted: 0 spec records", out)
        self.assertIn("No spec record: ADR 1 (prose).", out)
        self.assertEqual(self.read("spec", "log.jsonl"), "")
        self.assertIn("first-number: 4\n", self.read("SPEC.md"))
        self.assertEqual(self.run_tool("render", "--check").returncode, 0)

    def test_prose_rejected_and_superseded_adrs_and_the_position_rule(self):
        one = ledger_adr(1, [("1.1", "`a` MUST hold.")], status="superseded")
        two = ledger_adr(2, [("2.1", "`b` MUST hold.")], status="rejected")
        three = ledger_adr(3, [], prose=True)
        four = ledger_adr(4, [("4.1", "`c` MUST hold.")])
        four["statements"][0]["rewords"] = ["1.1"]
        five = ledger_adr(5, [("5.1", "`d` MUST hold."), ("5.2", "`e` MUST hold.")])
        five["retires"] = [{"id": "4.1", "unbuilt": True}]
        five["statements"][1]["replaces"] = []
        events = [event("accept", 1, ["1.1"]), event("reject", 2), event("accept", 3),
                  event("accept", 4, ["4.1"], ["1.1"]),
                  event("accept", 5, ["5.1", "5.2"], ["4.1"]),
                  {"event": "milestone-open", "milestone": 1, "date": "2026-02-01",
                   "title": "First"},
                  {"event": "milestone-accept", "milestone": 1, "date": "2026-02-02",
                   "digest": "sha256:" + "2" * 64, "source": "the maintainer",
                   "commits": {}, "log": 5, "proven": []}]
        four["status"] = "superseded"
        data = export([one, two, three, four, five], events,
                      [("5.1", "`d` MUST hold."), ("5.2", "`e` MUST hold.")],
                      [{"id": "1.1", "how": "rewords", "by": 4, "into": ["4.1"]},
                       {"id": "4.1", "how": "unbuilt", "by": 5, "into": []}],
                      [{"milestone": 1, "title": "First", "open": 6, "accept": 7, "log": 5}])
        out = self.ok("adopt", self.save(data))
        self.assertIn("No spec record: ADR 2 (rejected), ADR 3 (prose).", out)
        lines = self.log_lines()
        self.assertEqual(len(lines), 5)
        self.assertEqual(lines[-1]["log"], 3)
        self.assertIn("- retires 4.1 (unbuilt)", self.read("spec", "0005-decision-5.md"))
        self.assertIn("status: superseded", self.read("spec", "0001-decision-1.md"))
        self.assertEqual(self.run_tool("render", "--check").returncode, 0)

    def test_the_records_source_is_its_last_log_lines(self):
        data = imported_export(True)
        data["log"][1]["event"]["source"] = "the import's source"
        del data["log"][3]["event"]["source"]
        self.ok("adopt", self.save(data))
        self.assertIn("\nsource: adopted\n", self.read("spec", "0002-decision-2.md"))
        self.assertEqual([(e["spec"], e["as"], e["source"]) for e in self.log_lines()],
                         [(2, "import", "the import's source"), (3, "import", "adopted"),
                          (2, "convert", "adopted")])
        self.assertEqual(self.run_tool("render", "--check").returncode, 0)

    def test_the_tags_trace_reads(self):
        self.ok("adopt", NINE)
        self.write("features/queue.feature", FEATURE)
        out = self.ok("trace")
        self.assertIn("9.1   cited   features/queue.feature:", out)
        self.assertIn("4.1   uncited", out)

    def test_first_number_that_is_no_number(self):
        self.ok("propose", "--title", "T", "--area", "A")
        self.write("SPEC.md", self.read("SPEC.md").replace("format: spec/1\n",
                                                           "format: spec/1\nfirst-number: x\n"))
        self.refused(["propose", "--title", "U", "--area", "A"], 2, "first-number holds 'x'")
        p = self.run_tool("render", "--check")
        self.assertIn("SPEC.md: first-number holds 'x'", p.stdout.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
