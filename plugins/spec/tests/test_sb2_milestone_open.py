"""d62: milestone lines in a format-2 ledger's log,
and the verb `milestone open`. Fixture A is d60's: a temp git repo made by `init --format
2`, with accepted ADRs 3 (3.1, 3.2), 4 (4.1, `proof: none`) and 9 (9.1; retires 3.1;
retires 3.2 unbuilt), `features/diag.feature` and `features/dumps.feature`. Fixture B is
fixture A whose log holds, between spec record 4's line and spec record 9's, an open line and an accept
line of milestone 1 with `log` 3. The project is the made-up print daemon `spoold`. Rows
r1 to r8 are the packet's."""

import ast
import datetime
import os
import unittest
import subprocess
import tempfile

from spec import gherkin
from spec import record as adr
from spec import speclog as adrlog
from spec import store
from tests.sb2_fixture import snapshot
from tests.sb2_fixture import S91, make
from tests.test_sb2_trace import ADR3, ADR4, ADR9, DIAG, DUMPS, Base as TraceBase

TODAY = datetime.date.today().isoformat()
OPEN1 = '{"event":"milestone-open","milestone":1,"date":"2027-03-01","title":"Dumps and tags"}'
ACCEPT1 = ('{"event":"milestone-accept","milestone":1,"date":"2027-03-02","digest":"sha256:'
           + "0" * 64 + '","source":"the owner at the review","commits":{"features":'
           '"0123abc","docs":null},"log":3}')
OPEN2 = ('{"event":"milestone-open","milestone":2,"date":"%s","title":"Diagnostics for '
         'operators"}' % TODAY)
STALE = "stale: features/dumps.feature:4 cites 3.1"
LINE91 = "9.1   cited   features/diag.feature:7, :15"
LINE31 = "3.1   retired by spec record 9; reversed by features/diag.feature:15"
VIEW_B = ["milestone 2: Diagnostics for operators, opened %s" % TODAY,
          "added since milestone 1's acceptance:", LINE91,
          "removed since milestone 1's acceptance:", LINE31, STALE]
VIEW_A = ["milestone 2: Diagnostics for operators, opened %s" % TODAY,
          "added since the log's start:", LINE91, "no proof expected:", "4.1   uncited", STALE]
SKELETON = ["@milestone-2", "Feature: Diagnostics for operators", "", "  @spec-9.1",
            "  Rule: 9.1 " + S91, "", "  @reverses-spec-3.1",
            "  Rule: 3.1 no longer holds: `spoold` MUST serve `Diag.Dump` on TCP port `7070`."]
ADR10 = make(10, ["- 10.1 `spoold` MUST keep at most `max_jobs` jobs queued."], area="Queue",
             status="proposed", title="Spool limits")


def git(repo, *argv):
    subprocess.run(["git", "-C", repo] + list(argv), check=True, capture_output=True)


class Base(TraceBase):

    def build(self, b=False):
        """Fixture A, or B with `b`, in a fresh temp folder, rendered so the lint is clean."""
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="spec-d62-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", self.tmp])
        self.repo = os.path.join(self.tmp, "spoold")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        os.chdir(self.repo)
        self.make_store()
        self.accept(3, ADR3)
        self.accept(4, ADR4)
        if b:
            with open(self.log, "a", encoding="utf-8") as handle:
                handle.write(OPEN1 + "\n" + ACCEPT1 + "\n")
        self.accept(9, ADR9)
        self.write("features/diag.feature", DIAG)
        self.write("features/dumps.feature", DUMPS)
        # the status the tool writes once spec record 9 retires 3.1 and 3.2; the digest skips it
        self.write("spec/%04d-decision.md" % 3,
                   ADR3.replace("status: accepted", "status: superseded", 1))
        self.ok("render")
        return self.repo

    @property
    def log(self):
        return os.path.join(self.repo, "spec", adrlog.LOG)

    def lines(self, *argv):
        return self.ok(*argv).splitlines()

    def committed(self):
        git(self.repo, "add", ".")
        git(self.repo, "-c", "user.name=t", "-c", "user.email=t", "commit",
            "-q", "-m", "fixture")


class Events(Base):
    """Row 1."""

    def setUp(self):
        super().setUp()
        self.path = os.path.join(self.tmp, adrlog.LOG)

    def logged(self, *lines):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("".join(line + "\n" for line in lines))
        return adrlog.read(self.path)

    def test_r1_each_event_reads_and_writes_back(self):
        accept3 = adrlog.line(adrlog.record("accept", adr.parse(ADR3), ADR3, "2027-03-01"))
        noted = OPEN1[:-1] + ',"note":"kept"}'
        events = self.logged(accept3, OPEN1, ACCEPT1, noted)
        self.assertEqual([event["event"] for event in events],
                         ["accept", "milestone-open", "milestone-accept", "milestone-open"])
        self.assertEqual(events[2]["commits"], {"features": "0123abc", "docs": None})
        self.assertEqual(events[3]["note"], "kept")
        self.assertEqual([adrlog.line(event) for event in events],
                         [accept3, OPEN1, ACCEPT1, noted])

    def test_r1_other_forms_are_unreadable_at_their_line(self):
        cases = {
            "milestone true": OPEN1.replace('"milestone":1', '"milestone":true'),
            "milestone -1": OPEN1.replace('"milestone":1', '"milestone":-1'),
            "milestone text": OPEN1.replace('"milestone":1', '"milestone":"2"'),
            "milestone absent": OPEN1.replace('"milestone":1,', ''),
            "accept milestone absent": ACCEPT1.replace('"milestone":1,', ''),
            "date absent": OPEN1.replace('"date":"2027-03-01",', ''),
            "blank title": OPEN1.replace('"Dumps and tags"', '"  "'),
            "no title": OPEN1.replace(',"title":"Dumps and tags"', ''),
            "no digest": ACCEPT1.replace('"digest":"sha256:' + "0" * 64 + '",', ''),
            "log true": ACCEPT1.replace('"log":3', '"log":true'),
            "log -1": ACCEPT1.replace('"log":3', '"log":-1'),
            "commits a list": ACCEPT1.replace('{"features":"0123abc","docs":null}',
                                              '["0123abc"]'),
            "commits a number": ACCEPT1.replace('"docs":null', '"docs":7'),
            "no source": ACCEPT1.replace('"source":"the owner at the review",', ''),
            "unknown event": OPEN1.replace("milestone-open", "milestone-close"),
        }
        for name, bad in cases.items():
            with self.subTest(name=name):
                self.assertNotEqual(bad, OPEN1)
                self.assertNotEqual(bad, ACCEPT1)
                with self.assertRaises(adrlog.Unreadable) as caught:
                    self.logged(OPEN1, bad)
                self.assertEqual(caught.exception.line, 2)


class Bounds(Base):
    """a milestone's number has at most 9 digits, as a milestone tag's has."""

    def test_r1_a_ten_digit_milestone_is_unreadable(self):
        self.build()
        path = os.path.join(self.tmp, adrlog.LOG)
        for value, readable in (("999999999", True), ("1234567890", False),
                                ("1" + "0" * 30, False)):
            with self.subTest(value=value):
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(OPEN1 + "\n" + OPEN1.replace('"milestone":1',
                                                              '"milestone":' + value) + "\n")
                if readable:
                    self.assertEqual(adrlog.read(path)[1]["milestone"], int(value))
                    continue
                with self.assertRaises(adrlog.Unreadable) as caught:
                    adrlog.read(path)
                self.assertEqual(caught.exception.line, 2)

    def test_r4_a_ten_digit_milestone_is_refused(self):
        self.build(True)
        self.refused("milestone", "open", "1234567890", "--title", "Big")
        self.refused("milestone", "open", "1234567890")
        self.ok("milestone", "open", "999999999", "--title", "Big")


class Controls(Base):
    """a milestone line's title, source or date holds no control character."""

    def test_r1_a_control_character_is_unreadable_at_its_line(self):
        open3 = OPEN1.replace('"milestone":1', '"milestone":3')
        accept3 = ACCEPT1.replace('"milestone":1', '"milestone":3')
        cases = {"title line feed": open3.replace("Dumps and", "Dumps\\nand"),
                 "title ESC": open3.replace("Dumps and", "Dumps\\u001b[31mand"),
                 "title U+2028": open3.replace("Dumps and", "Dumps\\u2028and"),
                 "date U+0085": open3.replace("2027-03-01", "2027-03-01\\u0085x"),
                 "source DEL": accept3.replace("the owner", "the\\u007fowner"),
                 "source tab": accept3.replace("the owner", "the\\towner")}
        for name, bad in cases.items():
            with self.subTest(name=name):
                self.build(True)
                lines = [open3, bad] if bad.startswith('{"event":"milestone-accept"') else [bad]
                with open(self.log, "a", encoding="utf-8") as handle:
                    handle.write("".join(line + "\n" for line in lines))
                at = 5 + len(lines)
                with self.assertRaises(adrlog.Unreadable) as caught:
                    adrlog.read(self.log)
                self.assertEqual(caught.exception.line, at)
                code, out, err = self.run_cli("render", "--check")
                self.assertEqual(code, 1, out + err)
                found = [line for line in (out + err).splitlines() if "log.jsonl:" in line]
                self.assertEqual(len(found), 1, out + err)
                self.assertIn("log.jsonl:%d:" % at, found[0])

    def test_r4_a_title_with_a_control_character_is_refused(self):
        self.build(True)
        for title in ("Dumps\x1b[31m red", "Dumps\x7f", "Dumps\x00"):
            with self.subTest(title=title):
                said = self.refused("milestone", "open", "2", "--title", title)
                self.assertIn("milestone open: --title", said)
        self.ok("milestone", "open", "2", "--title", "Dumps\n and  tags")


class NoAdrEvent(Base):
    """Row 2."""

    def outputs(self, b):
        repo = self.build(b)
        found = {}
        for argv in (("show", "9"), ("find", "spoold"), ("render", "--check"), ("trace",),
                     ("log", "9"), ("log", "9.1"), ("log", "--area", "Transport")):
            code, out, err = self.run_cli(*argv)
            found[argv] = (code, out.replace(repo, "<repo>"), err.replace(repo, "<repo>"))
        found["propose"] = self.ok("propose", "--title", "Spool limits", "--area", "Queue")
        self.write("spec/proposed/0010-spool-limits.md", ADR10)
        code, out, err = self.run_cli("accept", "10", "--source", "the owner")
        found["accept"] = (code, out.replace(repo, "<repo>"), err.replace(repo, "<repo>"))
        return found

    def test_r2_every_read_equals_fixture_a(self):
        a, b = self.outputs(False), self.outputs(True)
        self.assertEqual(a[("render", "--check")][0], 0, a)
        self.assertEqual(a["accept"][0], 0, a)
        self.assertIn("0010-spool-limits.md", a["propose"])
        self.assertEqual(b, a)

    def test_r2_the_fold_skips_milestone_lines(self):
        self.build(True)
        state = adrlog.fold(os.path.join(self.repo, store.FOLDER))
        self.assertEqual([at for at, _ in state.logged[9]], [5])
        self.assertEqual(set(state.logged), {3, 4, 9})
        self.assertEqual(sorted(state.live), ["4.1", "9.1"])
        title, (at, opened), (accepted_at, accepted) = state.milestones[1]
        self.assertEqual((title, at, accepted_at, opened["date"], accepted["log"]),
                         ("Dumps and tags", 3, 4, "2027-03-01", 3))
        self.assertEqual(len(state.events), 5)

    def test_r2_a_lint_problem_names_the_files_line(self):
        self.build(True)
        self.write("spec/0009-decision.md", ADR9.replace("only on the Unix", "only on a Unix"))
        code, out, err = self.run_cli("render", "--check")
        self.assertEqual(code, 1)
        self.assertIn("spec record 9: its file differs from the digest logged at log.jsonl:5",
                      out + err)


class Lint(Base):
    """Row 3."""

    def test_r3_four_problems(self):
        self.build()
        accept = ACCEPT1.replace('"log":3', '"log":%d')
        with open(self.log, "a", encoding="utf-8") as handle:
            handle.write("\n".join([
                OPEN1, OPEN1, accept % 3, accept % 3,
                accept.replace('"milestone":1', '"milestone":5') % 3,
                OPEN1.replace('"milestone":1', '"milestone":6'),
                accept.replace('"milestone":1', '"milestone":6') % 10]) + "\n")
        problems = adrlog.lint(os.path.join(self.repo, store.FOLDER))
        self.assertEqual([problem.split(" ")[0] for problem in problems],
                         ["log.jsonl:5:", "log.jsonl:7:", "log.jsonl:8:", "log.jsonl:10:"],
                         problems)
        self.assertIn("line 4", problems[0])
        self.assertIn("line 6", problems[1])
        self.assertIn("milestone 5", problems[2])
        self.assertIn("10", problems[3].split(":", 2)[2])
        code, out, err = self.run_cli("render", "--check")
        self.assertEqual(code, 1)
        for problem in problems:
            self.assertIn(problem, out + err)


class Order(Base):
    """an accept line comes after a line that opens its milestone."""

    def test_r3_an_accept_line_before_its_open_line(self):
        self.build()
        with open(self.log, "a", encoding="utf-8") as handle:
            handle.write(ACCEPT1.replace('"milestone":1', '"milestone":2') + "\n"
                         + OPEN2 + "\n")
        problems = adrlog.lint(os.path.join(self.repo, store.FOLDER))
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith("log.jsonl:4: milestone 2 "), problems)
        code, out, err = self.run_cli("render", "--check")
        self.assertEqual(code, 1)
        self.assertIn(problems[0], out + err)


class Open(Base):
    """Row 4."""

    def test_r4_appends_one_line(self):
        self.build(True)
        before = snapshot(self.repo)
        out = self.lines("milestone", "open", "2", "--title", "Diagnostics  for operators")
        after = snapshot(self.repo)
        self.assertEqual(after.pop(self.log), before.pop(self.log) + (OPEN2 + "\n").encode())
        self.assertEqual(after, before)
        self.assertEqual(out[:len(VIEW_B)], VIEW_B)

    def test_r4_refusals(self):
        self.build(True)
        said = self.refused("milestone", "open", "1", "--title", "Again")
        self.assertIn("2027-03-01", said)
        self.assertIn("milestone open 1", said)
        self.assertIn("without --title", said)
        self.assertIn("milestone 1", self.refused("milestone", "open", "0", "--title", "Old"))
        self.assertIn("--title", self.refused("milestone", "open", "2", "--title", "  "))
        self.write("spec/0005-decision.md", make(5, ["- 5.1 `spoold` MUST log."]))
        self.assertIn("spec record 5", self.refused("milestone", "open", "2", "--title", "T"))

    def test_r4_a_linked_worktree_and_another_branch(self):
        self.build(True)
        self.committed()
        linked = os.path.join(self.tmp, "linked")
        git(self.repo, "worktree", "add", "-q", "-b", "side", linked)
        os.chdir(linked)
        before = snapshot(self.repo, linked)
        code, out, err = self.run_cli("milestone", "open", "2", "--title", "T")
        self.assertEqual(code, 2, out + err)
        self.assertIn("linked worktree", " ".join((out + err).split()))
        self.assertEqual(snapshot(self.repo, linked), before)
        os.chdir(self.repo)
        git(self.repo, "checkout", "-q", "-b", "other")
        self.assertIn("branch other", self.refused("milestone", "open", "2", "--title", "T"))

    def test_r4_a_front_matter_refusal_writes_nothing(self):
        """the keys the view reads are read before the lock and the write."""
        for key in ("tag-adr: Adr", "features: missing"):
            with self.subTest(key=key):
                self.build(True)
                self.front(key)
                with open(self.log, "rb") as handle:
                    logged = handle.read()
                said = self.refused("milestone", "open", "2", "--title", "T")
                self.assertIn(key.split(":")[0], said)
                with open(self.log, "rb") as handle:
                    self.assertEqual(handle.read(), logged)

    def test_r4_a_format_1_ledger(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="spec-d62-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", self.tmp])
        self.repo = os.path.join(self.tmp, "one")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        os.chdir(self.repo)
        self.ok("init", "--format", "1")
        said = self.refused("milestone", "open", "2", "--title", "T")
        self.assertIn("format 1", said)


class View(Base):
    """Row 5."""

    def test_r5_the_view_of_fixture_b(self):
        self.build(True)
        first = self.lines("milestone", "open", "2", "--title", "Diagnostics  for operators")
        before = snapshot(self.repo)
        code, out, err = self.run_cli("milestone", "open", "2")
        self.assertEqual((code, err), (0, ""), out + err)
        self.assertEqual(out.splitlines(), VIEW_B)
        self.assertEqual(first[:len(VIEW_B)], VIEW_B)
        self.assertEqual(snapshot(self.repo), before)

    def test_r5_the_view_of_fixture_a(self):
        self.build()
        self.ok("milestone", "open", "2", "--title", "Diagnostics for operators")
        self.assertEqual(self.lines("milestone", "open", "2"), VIEW_A)

    def test_r5_any_checkout_and_its_refusals(self):
        self.build(True)
        self.ok("milestone", "open", "2", "--title", "Diagnostics for operators")
        self.committed()
        linked = os.path.join(self.tmp, "linked")
        git(self.repo, "worktree", "add", "-q", "-b", "side", linked)
        os.chdir(linked)
        before = snapshot(self.repo, linked)
        self.assertEqual(self.lines("milestone", "open", "2"), VIEW_B)
        self.assertEqual(snapshot(self.repo, linked), before)
        os.chdir(self.repo)
        self.assertIn("--title", self.refused("milestone", "open", "7"))
        self.assertIn("2027-03-02", self.refused("milestone", "open", "1"))


class Rewording(Base):
    """a statement in force at the last acceptance, reworded since, once or more,
    whose last rewording is then retired, owes a reversing test under the retired id."""

    A5 = make(5, ["- 5.1 `spoold` MUST keep at most `max_jobs` jobs queued."], area="Queue")
    A11 = make(11, ["- 11.1 `spoold` MUST hold no more than `max_jobs` queued jobs. "
                    "(rewords 5.1)"], area="Queue")
    A12 = make(12, ["- 12.1 `spoold` MUST hold at most `max_jobs` queued jobs. "
                    "(rewords 11.1)"], area="Queue")

    def ledger(self, *steps):
        """A bare format-2 ledger; a pair accepts an ADR, a str is a log line."""
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="spec-d62-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", self.tmp])
        self.repo = os.path.join(self.tmp, "spoold")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        os.chdir(self.repo)
        self.make_store()
        for step in steps:
            if isinstance(step, str):
                with open(self.log, "a", encoding="utf-8") as handle:
                    handle.write(step + "\n")
            else:
                self.accept(*step)

    def owed(self, last, retired):
        a15 = make(15, ["- 15.1 `spoold` MUST queue without a bound.", "- retires " + retired],
                   area="Queue")
        steps = [(5, self.A5), OPEN1, ACCEPT1.replace('"log":3', '"log":1'), (11, self.A11)]
        steps += [(12, self.A12)] if last == "12.1" else []
        self.ledger(*steps + [(15, a15), OPEN2])
        return self.lines("milestone", "open", "2"), \
            self.lines("milestone", "open", "2", "--skeleton")

    def test_r5_a_retired_rewording_is_owed(self):
        for last, sentence in (("11.1", "MUST hold no more than"), ("12.1", "MUST hold at most")):
            with self.subTest(last=last):
                view, skeleton = self.owed(last, last)
                self.assertEqual(view[1:], ["added since milestone 1's acceptance:",
                                            "15.1   uncited",
                                            "removed since milestone 1's acceptance:",
                                            last + "   retired by spec record 15; no reversing test"])
                self.assertEqual(skeleton[-3:-1], ["", "  @reverses-spec-" + last])
                self.assertTrue(skeleton[-1].startswith("  Rule: %s no longer holds: `spoold` %s"
                                                        % (last, sentence)), skeleton)

    def test_r5_added_and_removed_since_rewording_nothing_is_not_owed(self):
        a14 = make(14, ["- 14.1 `spoold` MUST log each job."], area="Queue")
        a15 = make(15, ["- 15.1 `spoold` MUST queue without a bound.", "- retires 14.1"],
                   area="Queue")
        self.ledger((5, self.A5), OPEN1, ACCEPT1.replace('"log":3', '"log":1'), (14, a14),
                    (15, a15), OPEN2)
        view = self.lines("milestone", "open", "2")
        self.assertEqual(view[1:], ["added since milestone 1's acceptance:", "15.1   uncited"])


class Leads(Base):
    """each form's refusal of a front-matter key names the verb milestone open."""

    def test_r5_a_key_refusal_names_milestone_open(self):
        for key, said in (("tag-adr: Adr", "the key tag-adr holds 'Adr'; a tag name matches "
                                           "[a-z][a-z0-9-]*"),
                          ("features: missing", "the key features names missing, which is "
                                                "not a folder")):
            with self.subTest(key=key):
                self.build(True)
                self.ok("milestone", "open", "2", "--title", "Diagnostics for operators")
                self.front(key)
                # the skeleton reads the tag names and no test, so no folder
                forms = (("3", "--title", "T"), ("2",)) + ((("2", "--skeleton"),)
                                                           if "tag" in key else ())
                for argv in forms:
                    found = self.refused("milestone", "open", *argv)
                    self.assertIn("milestone open: " + said, found)
                    self.assertNotIn("trace:", found)
                self.assertIn("trace: " + said, self.refused("trace"))


class Skeleton(Base):
    """Row 6."""

    def test_r6_the_skeleton(self):
        self.build(True)
        self.ok("milestone", "open", "2", "--title", "Diagnostics for operators")
        before = snapshot(self.repo)
        out = self.ok("milestone", "open", "2", "--skeleton")
        self.assertEqual(out.splitlines(), SKELETON)
        self.assertEqual(snapshot(self.repo), before)
        text = "".join(line + "\n" + ("    Scenario: x\n" if line.startswith("  Rule:") else "")
                       for line in out.splitlines())
        self.write("features/milestone-2.feature", text)
        tests, problems = gherkin.read_folder(os.path.join(self.repo, "features"))
        self.assertEqual(problems, [])
        found = [test.tags for test in tests if test.path.endswith("milestone-2.feature")]
        self.assertEqual(len(found), 2)
        self.assertIn("@spec-9.1", found[0])
        self.assertIn("@reverses-spec-3.1", found[1])
        self.assertTrue(all("@milestone-2" in tags for tags in found))
        code, out, err = self.run_cli("trace", "--lint")
        self.assertEqual((code, out), (0, ""), out + err)
        self.assertNotIn("milestone-2.feature", err)

    def test_r6_a_renamed_tag(self):
        self.build(True)
        self.ok("milestone", "open", "2", "--title", "Diagnostics for operators")
        self.front("tag-adr: decision")
        self.assertIn("  @decision-9.1", self.lines("milestone", "open", "2", "--skeleton"))

    def test_r6_skeleton_with_title_is_usage(self):
        self.build(True)
        self.refused("milestone", "open", "2", "--skeleton", "--title", "T")


class Log(Base):
    """Row 7."""

    def test_r7_log_prints_milestone_lines_in_file_order(self):
        self.build(True)
        lines = self.lines("log")
        self.assertEqual(len(lines), 5, lines)
        self.assertTrue(lines[1].startswith("2027-03-01 accept spec record 4 "), lines)
        # by date, then in file order within a date
        self.assertEqual(lines[2], "2027-03-01 milestone-open 1 Dumps and tags")
        self.assertTrue(lines[3].startswith("2027-03-01 accept spec record 9 "), lines)
        self.assertEqual(lines[4], "2027-03-02 milestone-accept 1 the owner at the review; "
                                   "log 3")

    def test_r7_trace_lint_names_a_milestone_not_opened(self):
        self.build(True)
        self.write("features/later.feature", "@milestone-7\nFeature: Later\n\n"
                   "  Scenario: x\n    Then nothing\n")
        code, out, _err = self.run_cli("trace", "--lint")
        self.assertEqual(code, 1, out)
        self.assertIn("features/later.feature:4: @milestone-7 names no milestone the log "
                      "opens\n", out)
        self.assertIn("features/diag.feature:7: @milestone-2 names no milestone the log "
                      "opens\n", out)
        os.remove(os.path.join(self.repo, "features", "later.feature"))
        self.ok("milestone", "open", "2", "--title", "Diagnostics for operators")
        code, out, err = self.run_cli("trace", "--lint")
        self.assertEqual((code, out), (0, ""), err)


class Unchanged(Base):
    """Row 8."""

    def test_unchanged_read_forms_write_nothing(self):
        self.build(True)
        self.ok("milestone", "open", "2", "--title", "Diagnostics for operators")
        for argv in (("milestone", "open", "2"), ("milestone", "open", "2", "--skeleton"),
                     ("log",), ("trace", "--lint")):
            with self.subTest(argv=argv):
                before = snapshot(self.repo)
                self.run_cli(*argv)
                self.assertEqual(snapshot(self.repo), before)

    def test_unchanged_milestone_imports_no_subprocess(self):
        from spec import milestone
        with open(milestone.__file__, encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import)
                    for alias in node.names}
        imported |= {node.module for node in ast.walk(tree)
                     if isinstance(node, ast.ImportFrom) and node.module}
        self.assertNotIn("subprocess", imported)

    def test_unchanged_a_format_1_ledger_refuses_each_form(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="spec-d62-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", self.tmp])
        self.repo = os.path.join(self.tmp, "one")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        os.chdir(self.repo)
        self.ok("init", "--format", "1")
        for argv in (("milestone", "open", "2", "--title", "T"), ("milestone", "open", "2"),
                     ("milestone", "open", "2", "--skeleton")):
            with self.subTest(argv=argv):
                self.assertIn("format 1", self.refused(*argv))


# The tests whose subject this store does not hold, each with its reason
for _class, _name, _why in (
        ('NoAdrEvent', 'test_r2_every_read_equals_fixture_a',
         "no subject here: show, the source's verb for an ADR in prose"),
        ('Open', 'test_r4_a_format_1_ledger',
         'no subject here: a format-1 ledger and init'),
        ('Unchanged', 'test_unchanged_a_format_1_ledger_refuses_each_form',
         'no subject here: a format-1 ledger and init'),
):
    setattr(globals()[_class], _name,
            unittest.skip(_why)(getattr(globals()[_class], _name)))
