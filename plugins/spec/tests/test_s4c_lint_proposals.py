"""The lint's proposals input: `reqlint.py FILE [--history LOG] [--proposals LOG]`.

The option, the third argument of lint() and the small reader of the proposals log. With no
proposals log every output of the lint is the one of the release before this input, byte for
byte: that release's file is read from the repository's history and run beside this one over
every requirements fixture. Every test runs in a temp git checkout with a temp home and the
user's git configuration switched off.
"""

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys

from tests.test_s2_intake import FIXTURES, INTERPRETERS, REQLINT, Checkout, module
from tests._timing import scaled

# the last commit whose lint had no proposals input; its lint is the baseline of the bytes
BEFORE = "f4365e45caf66eea9cd5382b7a7d3ea6bb4ee9eb"
DESK = "tests/fixtures/requirements/desk"


def earlier_lint(test):
    """The lint of commit BEFORE, imported from a temp file; the test is skipped where the
    repository's history does not hold that commit."""
    path = os.path.join(test.tmp, "reqlint_before.py")
    p = subprocess.run(["git", "-C", os.path.dirname(os.path.dirname(REQLINT)), "show",
                        BEFORE + ":plugin/lib/reqlint.py"], env=test.env,
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=scaled(30))
    if p.returncode != 0:
        test.skipTest("the history holds no commit %s" % BEFORE[:12])
    with open(path, "wb") as fh:
        fh.write(p.stdout)
    spec = importlib.util.spec_from_file_location("reqlint_before", path)
    found = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(found)
    return found


def run_main(lint_module, argv):
    out, err = io.StringIO(), io.StringIO()
    code = lint_module.main(list(argv), out, err)
    return code, out.getvalue(), err.getvalue()


class Fixtures(Checkout):
    """A copy of the requirements fixtures inside the temp checkout."""

    def setUp(self):
        Checkout.setUp(self)
        self.fx = os.path.join(self.repo, "fixtures")
        shutil.copytree(FIXTURES, self.fx)

    def lint(self, *words, exe=None):
        p = subprocess.run([exe or sys.executable, REQLINT] + list(words), cwd=self.fx,
                           env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=scaled(60))
        return p.returncode, p.stdout.decode("utf-8"), p.stderr.decode("utf-8")

    def put(self, name, data):
        return self.write(os.path.join(self.fx, name), data)


class TheOption(Fixtures):
    """R1: the option, alone and beside --history, and each log it cannot read."""

    def test_the_option_alone_and_beside_the_history(self):
        plain = self.lint("desk/2.md")
        with_log = self.lint("desk/2.md", "--history", "desk/intake.jsonl")
        for exe in INTERPRETERS:
            with self.subTest(exe=exe):
                self.assertEqual(self.lint("desk/2.md", "--proposals", "desk/proposals.jsonl",
                                           exe=exe), plain)
                self.assertEqual(self.lint("desk/2.md", "--history", "desk/intake.jsonl",
                                           "--proposals", "desk/proposals.jsonl", exe=exe),
                                 with_log)
                self.assertEqual(self.lint("--proposals", "desk/proposals.jsonl", "--history",
                                           "desk/intake.jsonl", "desk/2.md", exe=exe), with_log)
        self.assertEqual(plain[0], 0)

    def test_the_lint_takes_the_readers_lines_as_its_third_argument(self):
        reqlint = module()
        with open(os.path.join(self.fx, "desk", "2.md"), encoding="utf-8") as fh:
            doc = reqlint.parse(fh.read())
        with open(os.path.join(self.fx, "desk", "proposals.jsonl"), "rb") as fh:
            data = fh.read()
        lines = reqlint.read_proposals(data, "loans")
        self.assertEqual(lines, reqlint.read_proposals(data.decode("utf-8"), "loans"))
        self.assertEqual([x["id"] for x in lines], ["P1", "P2", "P1", "P2"])
        self.assertEqual(reqlint.lint(doc, None, lines), reqlint.lint(doc))
        self.assertEqual(reqlint.read_proposals(b""), [])

    def test_both_readers_refuse_duplicate_fields(self):
        lint = module()
        from spec import proposals
        raw = proposals.record_bytes("loans", "P1", 1, "2026-10-01", "remark", [],
                                     "reader", "Clarify.", None)
        for reader, error in ((lint.read_proposals, lint.Usage),
                              (proposals.read_lines, proposals.Refusal)):
            with self.subTest(reader=reader):
                self.assertEqual(reader(raw, "loans")[0]["id"], "P1")
                with self.assertRaisesRegex(error, "line 1 is not JSON"):
                    reader(b'{"id":"P2",' + raw[1:], "loans")

    def test_only_the_writer_needs_complete_record_history_and_dates(self):
        lint = module()
        from spec import proposals
        for ident, date in (("P2", "2026-10-01"), ("P1", "2026-02-30")):
            with self.subTest(ident=ident, date=date):
                raw = proposals.record_bytes("loans", ident, 1, date, "remark", [],
                                             "reader", "Clarify.", None)
                self.assertEqual(lint.read_proposals(raw, "loans")[0]["id"], ident)
                with self.assertRaises(proposals.Refusal):
                    proposals.read_lines(raw, "loans")

    def test_the_option_given_twice_or_with_no_log_is_a_usage_error(self):
        for words in (("desk/2.md", "--proposals", "desk/proposals.jsonl", "--proposals",
                       "desk/proposals.jsonl"),
                      ("desk/2.md", "--proposals")):
            with self.subTest(words=words):
                code, out, err = self.lint(*words)
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(len(err.splitlines()), 1, err)
                self.assertIn("--proposals", err)

    def test_each_log_it_cannot_read_is_exit_2_naming_the_line(self):
        with open(os.path.join(self.fx, "desk", "proposals.jsonl"), "rb") as fh:
            good = fh.read()
        first = good.split(b"\n")[0] + b"\n"
        other_format = first.replace(b"agentik.spec-proposal/1", b"agentik.spec-proposal/2")
        other_key = first.replace(b'"key":"loans"', b'"key":"shelves"')
        cases = (
            ("missing", None, "cannot read the proposals log", "bad_file"),
            ("not-utf8", first + b'{"x": "\xff"}\n', "line 2 is not UTF-8", "bad_log"),
            ("not-json", first + first + b"{not json\n", "line 3 is not JSON", "bad_log"),
            ("format", first + other_format, "line 2 is no agentik.spec-proposal/1 object",
             "bad_log"),
            ("key", other_key, "line 1 is of key `shelves`, not the file's `loans`", "bad_log"),
            ("blank", first + b"\n" + first, "line 2 is blank", "bad_log"),
        )
        for name, data, says, code_word in cases:
            log = "%s.jsonl" % name
            if data is not None:
                self.put(log, data)
            for exe in INTERPRETERS:
                with self.subTest(name, exe=exe):
                    code, out, err = self.lint("desk/2.md", "--proposals", log, exe=exe)
                    self.assertEqual((code, out), (2, ""))
                    self.assertEqual(len(err.splitlines()), 1, err)
                    self.assertTrue(err.startswith("reqlint: %s: " % log), err)
                    self.assertIn(says, err)
                    code, out, err = self.lint("desk/2.md", "--history", "desk/intake.jsonl",
                                               "--proposals", log, "--json", exe=exe)
                    self.assertEqual(code, 2)
                    obj = json.loads(out)
                    self.assertEqual(obj["ok"], False)
                    self.assertEqual(obj["error"]["code"], code_word)
                    self.assertIn(says, obj["error"]["message"])

    def test_a_line_that_lacks_a_field_the_answers_read_is_named(self):
        rec = {"format": "agentik.spec-proposal/1", "key": "loans", "id": "P1",
               "revision": 1, "date": "2026-12-01", "kind": "question", "against": ["R3.5"],
               "from": "conversion", "reason": "Two readings.", "proposed": None}
        bad = (dict(rec, id="P01"), dict(rec, against="R3.5"), dict(rec, proposed=7),
               dict(rec, closed="kept"), dict(rec, closed="taken", **{"as": 5}))
        for n, obj in enumerate(bad):
            log = "field-%d.jsonl" % n
            self.put(log, json.dumps(rec) + "\n" + json.dumps(obj) + "\n")
            with self.subTest(obj=obj):
                code, out, err = self.lint("desk/2.md", "--proposals", log)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(": line 2 ", err)

    def test_a_record_whose_revision_is_no_whole_number_above_0_is_named(self):
        rec = {"format": "agentik.spec-proposal/1", "key": "loans", "id": "P1",
               "revision": 1, "date": "2026-12-01", "kind": "question", "against": ["R3.5"],
               "from": "conversion", "reason": "Two readings.", "proposed": None}
        bare = dict(rec)
        del bare["revision"]
        for n, obj in enumerate((dict(rec, revision=0), dict(rec, revision="1"),
                                 dict(rec, revision=True), dict(rec, revision=1.0), bare)):
            log = "revision-%d.jsonl" % n
            self.put(log, json.dumps(rec) + "\n" + json.dumps(obj) + "\n")
            with self.subTest(obj=obj):
                code, out, err = self.lint("desk/2.md", "--proposals", log)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(": line 2 has no revision", err)


class TheBytesWithNoProposals(Fixtures):
    """R1: with no proposals log, the plain and the --json output on every requirements
    fixture are those of the lint before this input."""

    def test_every_fixture_gives_the_earlier_lints_bytes(self):
        before = earlier_lint(self)
        now = module()
        with open(os.path.join(self.fx, "cases.json"), encoding="utf-8") as fh:
            logs = dict((c["file"], c["history"]) for c in json.load(fh)["cases"])
        runs = 0
        for top, _, names in os.walk(self.fx):
            for name in sorted(names):
                if not name.endswith(".md"):
                    continue
                path = os.path.join(top, name)
                rel = os.path.relpath(path, self.fx)
                histories = [None]
                if logs.get(rel):
                    histories.append(os.path.join(self.fx, logs[rel]))
                if os.path.exists(os.path.join(top, "intake.jsonl")):
                    histories.append(os.path.join(top, "intake.jsonl"))
                for history in histories:
                    for more in ([], ["--json"]):
                        argv = [path] + (["--history", history] if history else []) + more
                        with self.subTest(argv=argv):
                            self.assertEqual(run_main(now, argv), run_main(before, argv))
                        runs += 1
        self.assertGreater(runs, 150)


ANSWERS = "answers"
# each folder of answers/: the lint's exit, and each finding's rule, line and id, in order
TABLE = {
    "taken": (0, []),
    "taken-text-differs": (1, [("answered", 29, "P1")]),
    "taken-no-proposed": (1, [("answered", 29, "P4")]),
    "taken-no-id": (1, [("answered", 30, "P3")]),
    "taken-id-absent": (1, [("answered", 28, "P1")]),
    "taken-as": (0, []),
    "taken-as-absent": (1, [("answered", 30, "P3")]),
    "taken-as-earlier": (1, [("answered", 29, "P3")]),
    "taken-as-named": (1, [("answered", 30, "P1")]),
    "answered": (0, []),
    "declined": (0, []),
    "never-held": (1, [("answered", 29, "P9")]),
    "closed-other-word": (1, [("answered", 29, "P2")]),
    "closed-other-text": (1, [("answered", 29, "P2")]),
    "closed-same": (0, []),
    "closed-removed": (1, [("answered", 28, "P4")]),
    "answered-before-other": (1, [("answered", 29, "P2")]),
    "answered-before-same": (0, []),
    "two-refused": (1, [("answered", 30, "P3"), ("answered", 31, "P9")]),
    # the folders the intake and the check run, in tests/test_s4c_fixtures.py
    "diverged": (0, []),
    "dropped": (0, []),
    "removed-ids": (0, []),
    "stays": (0, []),
}
# what each refusal says, in part
SAYS = {
    "taken-text-differs": "R1.2's text is not the proposed sentence of P1: write `answered`",
    "taken-no-proposed": "P4 has no proposed sentence to take: write `answered`",
    "taken-no-id": "P3 names no id to take its sentence",
    "taken-id-absent": "P1 names R1.2, which the file does not define: write `answered`",
    "taken-as-absent": "P3 is taken as R2.3, which the file does not define",
    "taken-as-earlier": "P3 is taken as R1.1, which revision 1 holds",
    "taken-as-named": "P1 names R1.2, so it is not `taken as` a new sentence",
    "never-held": "P9 is not in the proposals log",
    "closed-other-word": "P2 is closed `answered` with another answer",
    "closed-other-text": "P2 is closed `answered` with another answer",
    "closed-removed": "P4 is closed `removed`",
    "answered-before-other": "P2 is answered at revision 2 by `answered: The lead is told",
}


def folder_file(folder):
    found = [n for n in os.listdir(folder) if n.endswith(".md")]
    return found[0] if len(found) == 1 else None


class TheAnswers(Fixtures):
    """R2: each answer line checked against the proposals log, one folder a case."""

    def test_each_folder_holds_its_file_and_two_logs_the_tools_readers_take(self):
        top = os.path.join(self.fx, ANSWERS)
        self.assertEqual(sorted(os.listdir(top)), sorted(TABLE))
        module()
        from spec import intake, proposals
        for name in TABLE:
            folder = os.path.join(top, name)
            with self.subTest(name):
                self.assertIsNotNone(folder_file(folder))
                self.assertTrue(intake.read_log(os.path.join(folder, "intake.jsonl"), "kiln"))
                self.assertTrue(proposals.read_log(os.path.join(folder, "proposals.jsonl"),
                                                   "kiln"))

    def test_each_case_gives_its_exit_and_its_findings(self):
        for exe in INTERPRETERS:
            for name, (want_code, want) in sorted(TABLE.items()):
                folder = os.path.join(ANSWERS, name)
                path = os.path.join(folder, folder_file(os.path.join(self.fx, folder)))
                words = [path, "--history", os.path.join(folder, "intake.jsonl"),
                         "--proposals", os.path.join(folder, "proposals.jsonl")]
                with self.subTest(name, exe=exe):
                    code, out, err = self.lint(*(words + ["--json"]), exe=exe)
                    self.assertEqual((code, err), (want_code, ""), out)
                    got = [(f["rule"], f["line"], f["id"]) for f in json.loads(out)["findings"]]
                    self.assertEqual(got, want)
                    code, out, err = self.lint(*words, exe=exe)
                    self.assertEqual(code, want_code)
                    lines = out.splitlines()
                    self.assertEqual(len(lines), len(want) + 1, out)
                    if name in SAYS:
                        self.assertIn(SAYS[name], lines[0])
                    for line, (rule, n, _) in zip(lines, want):
                        self.assertTrue(line.startswith("%s:%d: %s: " % (path, n, rule)), line)

    def test_each_file_passes_with_no_proposals_log(self):
        """The format's number stays: with no proposals log each file reads as any file, the
        history input given or not; `taken as` an id the file lacks keeps its own finding."""
        for name in sorted(TABLE):
            folder = os.path.join(ANSWERS, name)
            path = os.path.join(folder, folder_file(os.path.join(self.fx, folder)))
            for more in ([], ["--history", os.path.join(folder, "intake.jsonl")]):
                with self.subTest(name, more=more):
                    code, out, err = self.lint(path, "--json", *more)
                    found = [(f["rule"], f["line"], f["id"]) for f in json.loads(out)["findings"]]
                    if name == "taken-as-absent":
                        self.assertEqual((code, found), (1, TABLE[name][1]))
                    else:
                        self.assertEqual((code, found), (0, []))

    def test_the_earlier_lint_reads_each_file_as_any_file(self):
        before = earlier_lint(self)
        for name in sorted(TABLE):
            folder = os.path.join(self.fx, ANSWERS, name)
            path = os.path.join(folder, folder_file(folder))
            with self.subTest(name):
                code, out, err = run_main(before, [path, "--json"])
                found = [(f["rule"], f["line"], f["id"]) for f in json.loads(out)["findings"]]
                want = TABLE[name][1] if name == "taken-as-absent" else []
                self.assertEqual((code, found, err), (1 if want else 0, want, ""))

    def test_the_close_an_answer_gives(self):
        reqlint = module()
        one, two, none = {"against": ["R1.2"]}, {"against": ["R1.2", "R1.3"]}, {"against": []}
        self.assertEqual(reqlint.answer_close("taken", one), ("taken", "R1.2", None))
        self.assertEqual(reqlint.answer_close("taken", two), ("taken", None, None))
        self.assertEqual(reqlint.answer_close("taken as R2.2", none), ("taken", "R2.2", None))
        self.assertEqual(reqlint.answer_close("answered: By phone.", one),
                         ("answered", None, "By phone."))
        self.assertEqual(reqlint.answer_close("declined: Not now.", None),
                         ("declined", None, "Not now."))
        self.assertIsNone(reqlint.answer_close("kept", one))

    def test_the_lint_reads_a_proposal_as_answered_exactly_where_the_intake_owes_its_close(self):
        reqlint = module()
        from spec import intake
        seen = 0
        for name in sorted(TABLE):
            folder = os.path.join(self.fx, ANSWERS, name)
            with open(os.path.join(folder, "proposals.jsonl"), "rb") as fh:
                lines = reqlint.read_proposals(fh.read(), "kiln")
            with open(os.path.join(folder, "intake.jsonl"), encoding="utf-8") as fh:
                history = reqlint.read_history(fh.read(), "kiln")
            shut = {x["id"] for x in lines if "closed" in x}
            records = {x["id"]: x for x in lines if "closed" not in x and x["id"] not in shut}
            lint = {p: at for p, (at, _answer) in reqlint.earlier_answers(history, records).items()}
            owed = {c["id"]: c["revision"] for c in intake.owed_closes(history, lines)
                    if c["closed"] != "removed"}
            with self.subTest(name):
                self.assertEqual(lint, owed)
            seen += len(owed)
        self.assertTrue(seen)

    def test_an_answer_the_history_holds_is_not_checked_again(self):
        """A `taken` the history input already holds passes while its close is owed, though
        the text has moved on since; another answer to it is refused."""
        reqlint = module()
        folder = os.path.join(self.fx, ANSWERS, "taken")
        with open(os.path.join(folder, "2.md"), encoding="utf-8") as fh:
            text = fh.read()
        with open(os.path.join(folder, "proposals.jsonl"), "rb") as fh:
            lines = reqlint.read_proposals(fh.read(), "kiln")
        rev2 = reqlint.parse(text)
        history = [{"format": reqlint.INTAKE, "key": "kiln", "revision": 2, "ids": {},
                    "groups": {}, "removed": [], "answered": {"P1": "taken"}}]
        moved = text.replace("revision: 2", "revision: 3").replace("by 20 minutes",
                                                                    "by 15 minutes")
        self.assertEqual(reqlint.lint(reqlint.parse(moved), history, lines), [])
        other = moved.replace("- P1: taken", "- P1: declined: The alert stays at 30 minutes.")
        found = reqlint.lint(reqlint.parse(other), history, lines)
        self.assertEqual([(f["rule"], f["id"]) for f in found], [("answered", "P1")])
        self.assertEqual(reqlint.lint(rev2, None, lines), [])


class ThePage(Fixtures):
    """The format's page holds each refusal's words and the option."""

    def test_the_page_holds_each_refusal_the_fixtures_give(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(REQLINT)), os.pardir, "docs",
                               "requirements-1.md"), encoding="utf-8") as fh:
            page = fh.read()
        self.assertIn("reqlint.py <file> [--history <log>] [--proposals <log>] [--json]", page)
        for name, (_, want) in sorted(TABLE.items()):
            if not want or name == "taken-as-absent":
                continue
            folder = os.path.join(ANSWERS, name)
            code, out, err = self.lint(
                os.path.join(folder, folder_file(os.path.join(self.fx, folder))), "--json",
                "--history", os.path.join(folder, "intake.jsonl"),
                "--proposals", os.path.join(folder, "proposals.jsonl"))
            for f in json.loads(out)["findings"]:
                with self.subTest(name, message=f["message"]):
                    said = f["message"].replace("`answered: The lead is told by phone.`",
                                                "`<answer>`")
                    self.assertIn("`` %s ``" % said, page)

    def test_the_help_names_the_option(self):
        code, out, err = self.lint("--help")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith(
            "usage: reqlint.py <file> [--history <log>] [--proposals <log>] [--json]\n"), out)
        self.assertIn("With --proposals it reads the\nkey's proposals log", out)
