"""Packet c9-spec-kinds, the acceptance rows 1 to 6: each test names its row by the word its
`-k` selects (c9_kinds, c9_lint_argv, c9_lint_rows, c9_spec_rows, c9_absent, c9_counts).

The spec tool's command is a stub on a temp PATH that records its argv and prints what the test
gives it; the requirements files and the store are a few made-up lines the stub never reads, so
no rule of the spec tool is held here (R5). No test runs an installed tool.
"""

import json
import os
import sys
import unittest

from tests.test_c1_check import Base, CLEAN, rows_of
from consult import discover, doctor, table  # noqa: E402  (test_c1_check puts plugin/lib on sys.path)

ARGV_STUB = """#!%s
import json, os, sys
a = sys.argv[1:]
with open(os.environ["C9_ARGV"], "a") as fh:
    fh.write(json.dumps(a) + "\\n")
answers = json.load(open(os.environ["C9_ANSWERS"]))
e = answers.get(a[0], {})
if a[0] == "lint":
    e = answers.get("lint " + os.path.basename(a[1]), e)
sys.stdout.write(e.get("stdout", ""))
sys.stderr.write(e.get("stderr", ""))
sys.exit(e.get("exit", 0))
"""
REQ = "---\nkey: made-up\n---\n\n# A made-up file\n"
CLEAN_LINT = {"exit": 0, "stdout": json.dumps({"schema": "agentik.reqlint/1", "ok": True,
                                               "refused": 0, "warned": 0, "findings": []})}
REFUSED_LINT = {"exit": 1, "stdout": json.dumps({
    "schema": "agentik.reqlint/1", "ok": True, "refused": 1, "warned": 1, "findings": [
        {"line": 7, "level": "refused", "rule": "rule-a", "id": "G1",
         "message": "a made-up refusal"},
        {"line": 9, "level": "warning", "rule": "rule-b", "id": None,
         "message": "a made-up warning"}]})}


class SpecBase(Base):
    def setUp(self):
        super().setUp()
        self.argv_log = os.path.join(self.tmp, "spec-argv.jsonl")
        self.answers_path = os.path.join(self.tmp, "spec-answers.json")
        self.answer({})
        self.env.update({"C9_ARGV": self.argv_log, "C9_ANSWERS": self.answers_path})
        self.stub(table.SPEC_TOOL, ARGV_STUB % sys.executable)

    def answer(self, answers):
        with open(self.answers_path, "w") as fh:
            json.dump(dict({"lint": CLEAN_LINT}, **answers), fh)

    def calls(self):
        if not os.path.exists(self.argv_log):
            return []
        with open(self.argv_log) as fh:
            return [json.loads(ln) for ln in fh if ln.strip()]

    def made(self, more, name="widgets"):
        files = dict(CLEAN)
        files.update(more)
        return self.repo(name, files=files)


class Kinds(unittest.TestCase):
    def test_c9_kinds_by_path(self):
        want = {
            "requirements/loans.md": "requirements", "requirements/loans/2.md": None,
            "requirements/loans/STATUS.md": None, "requirements/loans/intake.jsonl": None,
            "docs/requirements/x.md": None, "requirements.md": None,
            "SPEC.md": "spec", "spec/0001-a.md": "spec", "spec/deep/b.md": "spec",
            "docs/SPEC.md": None, "docs/spec/a.md": None,
            # the existing kinds keep every path they took, inside the two folders too
            "CLAUDE.md": "claude-md", "sub/CLAUDE.local.md": "claude-md",
            "requirements/CLAUDE.md": "claude-md", "spec/AGENTS.md": "agents-md",
            "AGENTS.md": "agents-md", ".claude/rules/style.md": "rule",
            "spec/.claude/rules/a.md": "rule", table.LEDGER: "ledger",
            table.LEDGER_FOLDER + "/log.jsonl": "ledger", "OPEN-QUESTIONS.md": "ledger",
            "HANDOFF.md": "backlog", "NICE_TO_HAVE.md": "backlog",
            "history/sittings/2026-01-02-1.md": "charter", "design/packets/p1.md": "packet",
            "design/notes.md": "design", "DESIGN.md": "design",
            "plugin/skills/paint/SKILL.md": "skill", "spec/skills/paint/SKILL.md": "skill",
            "plugin/agents/helper.md": "agent", "spec/agents/helper.md": "agent",
            "plugin/commands/paint.md": "command", "spec/commands/paint.md": "command",
            "README.md": "readme", "widgets.py": None,
        }
        self.assertEqual({rel: discover.kind_of(rel) for rel in want}, want)
        self.assertIn("requirements", discover.KINDS)
        self.assertIn("spec", discover.KINDS)
        self.assertEqual(len(discover.KINDS), 14)
        order = list(discover.KINDS)
        self.assertEqual(order.index("requirements"), order.index("ledger") + 1)
        self.assertEqual(order.index("spec"), order.index("ledger") + 2)
        self.assertEqual(order.index("backlog"), order.index("ledger") + 3)

    def test_c9_kinds_none_in_a_records_folder(self):
        for rel in ("requirements/loans.md", "SPEC.md", "spec/0001-a.md"):
            self.assertIsNone(discover.File("/nowhere", rel, rel, records=True).kind, rel)
            self.assertIsNotNone(discover.File("/nowhere", rel, rel).kind, rel)


class Lint(SpecBase):
    def test_c9_lint_argv_once_a_file_and_the_logs_where_they_exist(self):
        top = self.made({"requirements/loans.md": REQ, "requirements/loans/intake.jsonl": "{}\n",
                         "requirements/loans/proposals.jsonl": "{}\n",
                         "requirements/fees.md": REQ})
        p, got = self.check_json(top)
        self.assertEqual(p.returncode, 0, got["checks"])
        req = os.path.join(top, "requirements")
        self.assertEqual(sorted(self.calls()), [
            ["lint", os.path.join(req, "fees.md"), "--json"],
            ["lint", os.path.join(req, "loans.md"),
             "--history", os.path.join(req, "loans", "intake.jsonl"),
             "--proposals", os.path.join(req, "loans", "proposals.jsonl"), "--json"]])
        rows = rows_of(got, "requirements-lint")
        self.assertEqual(sorted((r["file"], r["status"], r["kind"]) for r in rows),
                         [("requirements/fees.md", "ok", "requirements"),
                          ("requirements/loans.md", "ok", "requirements")])
        by_file = {f["file"]: f["checkers"] for f in got["files"]}
        self.assertIn("requirements-lint", by_file["requirements/loans.md"])

    def test_c9_lint_argv_one_log_alone(self):
        top = self.made({"requirements/loans.md": REQ,
                         "requirements/loans/proposals.jsonl": "{}\n"})
        self.check_json(top)
        req = os.path.join(top, "requirements")
        self.assertEqual(self.calls(), [
            ["lint", os.path.join(req, "loans.md"),
             "--proposals", os.path.join(req, "loans", "proposals.jsonl"), "--json"]])

    def test_c9_lint_rows_from_the_object(self):
        self.answer({
            "lint loans.md": REFUSED_LINT, "lint fees.md": CLEAN_LINT,
            "lint notes.md": {"exit": 0, "stdout": "not an object\n"},
            "lint dues.md": {"exit": 0, "stdout": json.dumps({"schema": "agentik.reqlint/1",
                                                              "ok": True, "refused": 0})}})
        top = self.made({"requirements/%s.md" % k: REQ for k in ("loans", "fees", "notes", "dues")})
        p, got = self.check_json(top)
        self.assertEqual(p.returncode, 1, got["checks"])
        rows = {}
        for r in rows_of(got, "requirements-lint"):
            rows.setdefault(r["file"], []).append(r)
        loans = rows["requirements/loans.md"]
        self.assertEqual([r["status"] for r in loans], ["fail", "warn"])
        for r, bits in zip(loans, (("7", "rule-a", "a made-up refusal"),
                                   ("9", "rule-b", "a made-up warning"))):
            for bit in bits:
                self.assertIn(bit, r["detail"])
        self.assertEqual([r["status"] for r in rows["requirements/fees.md"]], ["ok"])
        self.assertEqual([r["status"] for r in rows["requirements/notes.md"]], ["unknown"])
        self.assertEqual([r["status"] for r in rows["requirements/dues.md"]], ["unknown"])
        self.assertIn("requirements-lint", table.JSON_CHECKERS)


class Store(SpecBase):
    def test_c9_spec_rows_a_line_a_row(self):
        self.answer({"render": {"exit": 1, "stdout": "spec/0001-a.md: a made-up problem\n"
                                                     "spec/0002-b.md: another made-up problem\n"}})
        top = self.made({"SPEC.md": "# Spec\n", "spec/0001-a.md": "x\n", "spec/0002-b.md": "x\n"})
        p, got = self.check_json(top)
        self.assertEqual(p.returncode, 1, got["checks"])
        self.assertEqual(self.calls(), [["render", "--check", "--repo", top]])
        rows = rows_of(got, "spec-check")
        self.assertEqual([(r["status"], r["file"], r["kind"]) for r in rows],
                         [("fail", "SPEC.md", "spec"), ("fail", "SPEC.md", "spec")])
        self.assertEqual([r["detail"] for r in rows], ["spec/0001-a.md: a made-up problem",
                                                       "spec/0002-b.md: another made-up problem"])

    def test_c9_folder_alone_no_kind_no_start_the_pins_report(self):
        # a `spec/` folder alone is any project's test folder (an rspec layout); the real tool
        # answers it with exit 2, so a run would show as an unknown row (review 1, B2)
        self.answer({"render": {"exit": 2, "stderr": "render: the checkout holds no spec store "
                                                     "(no SPEC.md)\n"}})
        top = self.made({"spec/models/user_spec.rb": "x\n", "spec/spec_helper.md": "x\n"})
        p, got = self.check_json(top)
        self.assertEqual(p.returncode, 0, got["checks"])
        self.assertEqual(self.calls(), [])
        self.assertEqual(rows_of(got, "spec-check"), [])
        kinds = {f["file"]: f["kind"] for f in got["files"] if f["file"].startswith("spec/")}
        self.assertEqual(kinds, {"spec/models/user_spec.rb": None, "spec/spec_helper.md": None})
        p = self.run_tool("check", top)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        last = p.stdout.splitlines()[-1]
        self.assertNotIn("spec", last)
        self.assertIn("%d checkers run" % (len(table.TABLE) - 2), last)

    def test_c9_spec_rows_no_store_no_run(self):
        top = self.made({})
        p, got = self.check_json(top)
        self.assertEqual(p.returncode, 0, got["checks"])
        self.assertEqual(self.calls(), [])
        self.assertEqual(rows_of(got, "spec-check") + rows_of(got, "requirements-lint"), [])


class Absent(SpecBase):
    def test_c9_absent_rows_unknown_with_the_remedy_and_doctor_warns(self):
        rows = {name: (status, remedy) for name, status, _, remedy in doctor.run_checks(self.env)}
        self.assertEqual(rows[table.SPEC_TOOL], ("ok", None))
        self.assertIn(table.SPEC_TOOL, table.TOOLS)
        os.remove(os.path.join(self.stubs, table.SPEC_TOOL))
        top = self.made({"requirements/loans.md": REQ, "SPEC.md": "# Spec\n"})
        p, got = self.check_json(top)
        self.assertEqual(p.returncode, 3, got["checks"])
        unknown = [r for r in got["checks"] if r["status"] == "unknown"]
        self.assertEqual(sorted(r["checker"] for r in unknown), ["requirements-lint", "spec-check"])
        self.assertTrue(all(r["remedy"] == table.REMEDY[table.SPEC_TOOL] for r in unknown))
        rows = {name: (status, remedy) for name, status, _, remedy in doctor.run_checks(self.env)}
        self.assertEqual(rows[table.SPEC_TOOL], ("warn", table.REMEDY[table.SPEC_TOOL]))


class Counts(SpecBase):
    def test_c9_counts_the_closing_line_and_the_json(self):
        top = self.made({"requirements/loans.md": REQ, "requirements/loans/intake.jsonl": "{}\n",
                         "SPEC.md": "# Spec\n", "spec/0001-a.md": "x\n"})
        p = self.run_tool("check", top)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        last = p.stdout.splitlines()[-1]
        self.assertIn("1 ledger, 1 requirements, 2 spec, 1 backlog", last)
        self.assertIn("12 checkers run", last)
        p, got = self.check_json(top)
        kinds = {f["file"]: f["kind"] for f in got["files"]}
        self.assertEqual((kinds["requirements/loans.md"], kinds["SPEC.md"],
                          kinds["spec/0001-a.md"], kinds["requirements/loans/intake.jsonl"]),
                         ("requirements", "spec", "spec", None))
        ids = [r["checker"] for r in got["checks"] if r["checker"] != "consult"]
        self.assertEqual(ids, [c.id for c in table.TABLE])
        self.assertEqual(len(table.TABLE), 12)


class Review(SpecBase):
    def test_c9_review_starts_no_spec_tool_and_check_starts_three(self):
        top = self.made({"requirements/loans.md": REQ, "requirements/fees.md": REQ,
                         "SPEC.md": "# Spec\n", "spec/0001-a.md": "x\n"})
        p = self.run_tool("review", "--yes", os.path.join(top, "CLAUDE.md"))
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)
        self.assertEqual(self.calls(), [])
        self.check_json(top)
        self.assertEqual(sorted(a[0] for a in self.calls()), ["lint", "lint", "render"])


class FindingRow(SpecBase):
    def test_c9_finding_row_the_line_no_none_and_no_linked_log(self):
        self.answer({"lint loans.md": {"exit": 1, "stdout": json.dumps({
            "schema": "agentik.reqlint/1", "ok": False, "refused": 1, "warned": 1, "findings": [
                {"line": 7, "level": "refused", "rule": "rule-a", "message": "a made-up refusal"},
                {"level": "warning", "message": "a made-up warning with no line or rule"}]})}})
        top = self.made({"requirements/loans.md": REQ, "requirements/loans/intake.jsonl": "{}\n"})
        outside = os.path.join(self.tmp, "outside.jsonl")
        with open(outside, "w") as fh:
            fh.write("{}\n")
        os.symlink(outside, os.path.join(top, "requirements", "loans", "proposals.jsonl"))
        p, got = self.check_json(top)
        self.assertEqual(p.returncode, 1, got["checks"])
        req = os.path.join(top, "requirements")
        self.assertEqual(self.calls(), [["lint", os.path.join(req, "loans.md"), "--history",
                                         os.path.join(req, "loans", "intake.jsonl"), "--json"]])
        rows = rows_of(got, "requirements-lint")
        self.assertEqual([(r["status"], r["line"]) for r in rows], [("fail", 7), ("warn", None)])
        self.assertEqual([r["detail"] for r in rows],
                         ["line 7: rule-a: a made-up refusal",
                          "a made-up warning with no line or rule"])
        p = self.run_tool("check", top)
        self.assertNotIn("None", p.stdout)


if __name__ == "__main__":
    unittest.main()
