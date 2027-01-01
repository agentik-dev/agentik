"""Row cn1-consult-inprocess-m2, R1 to R9 and R11: each test names its ruling by the word its `-k`
selects (inprocess_guard, inprocess_verdict, inprocess_raises, inprocess_prints, inprocess_loads,
inprocess_keeps, inprocess_returns, spec_kind).

The five script checkers run in check's own process from the plugin's copies under
`checkers/`; a guard on `subprocess.Popen` holds that none of them starts as a child. Each
verdict is held equal to the one the same copy gives as a child, run here beside it. The fixtures
are temp repos with made-up names; the harness is c3's stub. No test reads the real home.
"""

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from tests.test_c1_check import ADDRESS, CLEAN, HANDOFF, LIB, Base, rows_of
from tests.test_c3_review import ReviewBase, answer, fenced
from consult import check, discover, review, table  # noqa: E402
from agentik_term import term  # noqa: E402
from tests._timing import scaled  # noqa: E402

CHECKERS = os.path.join(LIB, "consult", "checkers")
FIVE = ("recordlint", "doclint", "description-bytes", "readme-top", "hygiene")
SCRIPT = {"recordlint": "recordlint", "doclint": "doclint", "readme-top": "readme-top",
          "description-bytes": "plugin-description-bytes", "hygiene": "hygiene"}
SPEC = ("# Spec\n\n## In force\n\n### Surface\n- 1.1 A widget MUST be painted.\n"
        "- 1.2 A widget MUST be painted once.\n")


def loaded(name):
    from consult import inprocess
    return inprocess.load(name)


def by_id(checker_id):
    return [c for c in table.TABLE if c.id == checker_id][0]


def verdict(rows):
    statuses = [r["status"] for r in rows]
    return next((s for s in ("unknown", "fail") if s in statuses), "ok")


class Guard(object):
    """Every process started while it is on; `checkers()`, those that run a script checker."""

    def __enter__(self):
        self.started = []
        started, real = self.started, subprocess.Popen

        class Watched(real):
            def __init__(self, args, *more, **kw):
                started.append(args)
                super(Watched, self).__init__(args, *more, **kw)

        self.patch = mock.patch.object(subprocess, "Popen", Watched)
        self.patch.start()
        return self

    def __exit__(self, *exc):
        self.patch.stop()

    def checkers(self):
        def words(a):
            return [a] if isinstance(a, (str, bytes)) else list(a)

        return [a for a in self.started
                if any(isinstance(w, str) and "consult/checkers/" in w for w in words(a))]


class Guarded(Base):
    def test_inprocess_guard_no_checker_starts_as_a_child(self):
        top = self.repo()
        with Guard() as g:
            code, got = self.in_process([top], {})
        self.assertEqual(g.checkers(), [])
        ran = set(r["checker"] for r in got["checks"])
        self.assertTrue(set(FIVE) <= ran, got["checks"])
        self.assertEqual(code, 0, got["checks"])


class Verdicts(Base):
    """R3: for each of the five, the pass, the finding and the usage error a child gives."""

    def child(self, top, checker, run):
        p = subprocess.run([sys.executable, "-B", os.path.join(CHECKERS, run.script)] +
                           run.argv[1:], cwd=top, env=check.child_env(self.env),
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True, timeout=scaled(100))
        status = ("ok" if p.returncode in checker.ok else
                  "fail" if p.returncode in checker.finding else "unknown")
        return status, p.stdout, p.stderr

    def same(self, top, checker_id, run=None, said=None):
        """The in-process rows of each run, its verdict held equal to the child's; `said(out,
        err)`, the details the fail rows hold, from the child's output."""
        checker = by_id(checker_id)
        repo = discover.Repo(top, self.env)
        runs = [run] if run else checker.runs(repo)
        self.assertTrue(runs, checker_id)
        every = []
        for r in runs:
            with Guard() as g:
                rows, _ = check.one_run(repo, checker, r, self.env, {})
            self.assertEqual(g.checkers(), [], checker_id)
            status, out, err = self.child(top, checker, r)
            self.assertEqual(verdict(rows), status, (checker_id, rows, out, err))
            if said and status == "fail":
                self.assertEqual([x["detail"] for x in rows if x["status"] == "fail"],
                                 said(out, err), rows)
            every += rows
        return every

    def three(self, checker_id, finding_files, usage_run, said, usage_files=None):
        self.assertEqual(verdict(self.same(self.repo("clean"), checker_id)), "ok")
        files = dict(CLEAN, **finding_files)
        top = self.repo("finding", files=files)
        self.assertEqual(verdict(self.same(top, checker_id, said=said)), "fail")
        top = self.repo("usage", files=CLEAN if usage_files is None else usage_files)
        self.assertEqual(verdict(self.same(top, checker_id, run=usage_run(top))), "unknown")

    def test_inprocess_verdict_recordlint(self):
        bad = HANDOFF + "| 1 | again | S9 | widgets | here | open |\n"
        self.three("recordlint", {"HANDOFF.md": bad},
                   lambda top: table.Run("recordlint", ["recordlint",
                                                       os.path.join(top, "OTHER.md")],
                                         ".", [], script="recordlint"),
                   lambda out, err: [ln for ln in table.lines(out)
                                     if not re.search(r": (held|skip): ", ln)])

    def test_inprocess_verdict_doclint(self):
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        self.three("doclint", {"history/sittings/2026-01-01-1.md": "# no\n"},
                   lambda top: table.Run("doclint", ["doclint", "--repo", plain], ".", [],
                                         script="doclint"),
                   lambda out, err: table.lines(out))

    def test_inprocess_verdict_readme_top(self):
        files = dict(CLEAN)
        del files["README.md"]
        self.three("readme-top", {"README.md": "# widgets\n"},
                   lambda top: table.Run("readme-top", ["readme-top", "README.md"], ".", [],
                                         script="readme-top"),
                   lambda out, err: table.lines(out), usage_files=files)

    def test_inprocess_verdict_description_bytes(self):
        self.three("description-bytes", {"plugin/commands/paint.md": "---\nallowed-tools: Bash\n---\n"},
                   lambda top: table.Run("description-bytes",
                                         ["plugin-description-bytes", "nowhere"], "plugin", [],
                                         script="plugin-description-bytes"),
                   lambda out, err: table.lines(err))

    def test_inprocess_verdict_hygiene(self):
        self.three("hygiene", {"notes.txt": "the host is %s\n" % ADDRESS},
                   lambda top: table.Run("hygiene", ["hygiene", "--repo", top, "--json",
                                                     "--bogus"], ".", [], script="hygiene"),
                   lambda out, err: ["%s: %s, %s line(s)" % (f["path"], f["group"], f["lines"])
                                     for f in json.loads(out)["files"]])


class Raises(Base):
    """R2: a checker that fails in-process is one fail row, and the others still run."""

    def one_row(self, top, checker_id, words):
        code, got = self.in_process([top], {})
        rows = rows_of(got, checker_id)
        self.assertEqual([r["status"] for r in rows], ["fail"], rows)
        for w in words:
            self.assertIn(w, rows[0]["detail"])
        others = set(r["checker"] for r in got["checks"]) - {checker_id}
        self.assertTrue(set(FIVE) - {checker_id} <= others, got["checks"])
        self.assertEqual(code, 1)

    def test_inprocess_raises_an_exception_is_one_fail_row(self):
        top = self.repo()
        with mock.patch.object(loaded("doclint"), "lint", side_effect=RuntimeError("boom")):
            self.one_row(top, "doclint", ["doclint", "RuntimeError"])
        with mock.patch.object(loaded("hygiene"), "main", side_effect=ValueError("boom")):
            self.one_row(top, "hygiene", ["hygiene", "ValueError"])

    def test_inprocess_raises_a_system_exit_outside_the_table_is_one_fail_row(self):
        top = self.repo()
        with mock.patch.object(loaded("recordlint"), "check", side_effect=SystemExit(7)):
            self.one_row(top, "recordlint", ["recordlint", "SystemExit"])


class Prints(Base):
    def test_inprocess_prints_what_a_checker_prints_never_reaches_checks_output(self):
        top = self.repo()
        mod = loaded("recordlint")
        real = mod.check

        def loud(path):
            print("PRINTED-ON-STDOUT")
            sys.stderr.write("PRINTED-ON-STDERR\n")
            return real(path)

        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(mod, "check", loud), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code, got = self.in_process([top], {})
        self.assertEqual((out.getvalue(), err.getvalue()), ("", ""))
        self.assertNotIn("PRINTED", json.dumps(got))
        self.assertEqual([r["status"] for r in rows_of(got, "recordlint")], ["ok"])
        self.assertEqual(code, 0, got["checks"])

    def test_inprocess_loads_what_a_checker_prints_at_load_never_reaches_checks_output(self):
        """R7: the capture opens before a checker's module is loaded."""
        from consult import inprocess
        top = self.repo()
        where = os.path.join(self.tmp, "checkers")
        shutil.copytree(CHECKERS, where)
        with open(os.path.join(where, "recordlint"), "a", encoding="utf-8") as fh:
            fh.write("\nimport sys as _sys\nprint('LOAD-NOISE-OUT')\n"
                     "_sys.stderr.write('LOAD-NOISE-ERR\\n')\n")
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(inprocess.LOADED, clear=True), \
                mock.patch.object(inprocess, "CHECKERS", where), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code, got = self.in_process([top], {})
        self.assertEqual((out.getvalue(), err.getvalue()), ("", ""))
        self.assertNotIn("LOAD-NOISE", json.dumps(got))
        self.assertEqual([r["status"] for r in rows_of(got, "recordlint")], ["ok"])
        self.assertEqual(code, 0, got["checks"])


class LoadPrints(Base):
    """R7, R9: a line printed at load by a checker called through its `main` is in no byte of
    the report, whose rows are those the same checker gives with no such line."""

    NOISE = {None: "", "stdout": "\nprint('LOAD-NOISE')\n",
             "stderr": "\nimport sys as _sys\n_sys.stderr.write('LOAD-NOISE\\n')\n"}
    # a main that prints nothing and exits outside the table: its row shows the first line held
    # on either stream, where description-bytes' own passing row shows stdout's last line alone
    MUTE = "\nmain = lambda argv: 7\n"

    def reports(self, tops, checker_id, stream, more):
        """(exit, the `--json` report) and (exit, the text) of a check of `tops`, each with the
        checkers loaded afresh from a copy where this one prints a line on `stream` at load."""
        from consult import inprocess
        where = os.path.join(tempfile.mkdtemp(dir=self.tmp), "checkers")
        shutil.copytree(CHECKERS, where)
        with open(os.path.join(where, SCRIPT[checker_id]), "a", encoding="utf-8") as fh:
            fh.write(more + self.NOISE[stream])
        got = []
        for as_json in (True, False):
            out, err = io.StringIO(), io.StringIO()
            t = term.Term(out=out, err=err, env=self.env)
            with mock.patch.dict(inprocess.LOADED, clear=True), \
                    mock.patch.object(inprocess, "CHECKERS", where), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = check.run_check(t, tops, as_json, self.env, {})
                t.flush()
            self.assertEqual(err.getvalue(), "")
            got.append((code, out.getvalue()))
        return got

    def quiet(self, tops, checker_id, stream):
        """The reports with the line are those without it; the rows of each repo, by its top."""
        for more, status in (("", "ok"), (self.MUTE, "unknown")):
            with self.subTest(checker=checker_id, stream=stream, main=more or "its own"):
                want = self.reports(tops, checker_id, None, more)
                got = self.reports(tops, checker_id, stream, more)
                rows = rows_of(json.loads(want[0][1]), checker_id)
                self.assertEqual([r["status"] for r in rows], [status] * len(tops), rows)
                for (code, text), (want_code, want_text) in zip(got, want):
                    self.assertNotIn("LOAD-NOISE", text)
                    self.assertEqual(text, want_text)
                    self.assertEqual(code, want_code)
                rows = rows_of(json.loads(got[0][1]), checker_id)
                self.assertEqual([r["repo"] for r in rows], tops)
                told = [[r[k] for k in ("name", "status", "detail", "remedy", "line")]
                        for r in rows]
                self.assertEqual(told, told[:1] * len(tops))

    def test_inprocess_loads_a_stdout_line_of_hygiene_is_in_no_report(self):
        self.quiet([self.repo()], "hygiene", "stdout")

    def test_inprocess_loads_a_stderr_line_of_hygiene_is_in_no_report(self):
        self.quiet([self.repo()], "hygiene", "stderr")

    def test_inprocess_loads_a_stdout_line_of_description_bytes_is_in_no_report(self):
        self.quiet([self.repo()], "description-bytes", "stdout")

    def test_inprocess_loads_a_stderr_line_of_description_bytes_is_in_no_report(self):
        self.quiet([self.repo()], "description-bytes", "stderr")

    def test_inprocess_loads_two_repositories_in_one_run_get_equal_rows(self):
        tops = [self.repo("one"), self.repo("two")]
        for checker_id in ("hygiene", "description-bytes"):
            for stream in ("stdout", "stderr"):
                self.quiet(tops, checker_id, stream)


class LoadKeeps(Base):
    """R11: a checker called through its `main` that keeps a stream from its load gives, for
    every repository of a run, the rows it gives when it reads `sys.stdout` at call time."""

    NOISE = LoadPrints.NOISE
    reports = LoadPrints.reports
    # the checker's own main, its output printed once it ends to the streams `to` and `error`
    PRINTS = ("\nimport contextlib as _contextlib\nimport io as _io\nimport sys as _sys\n"
              "_own = main\n\n\ndef main(argv, to=%s, error=%s):\n"
              "    said, told = _io.StringIO(), _io.StringIO()\n"
              "    with _contextlib.redirect_stdout(said), _contextlib.redirect_stderr(told):\n"
              "        code = _own(argv)\n"
              "    print(said.getvalue(), end='', file=to or _sys.stdout, flush=True)\n"
              "    print(told.getvalue(), end='', file=error or _sys.stderr, flush=True)\n"
              "    return code\n")
    # the checker's own main after one warning (beside a finding, a fail row as any line is), by a handler made at load (%s) or in the call
    WARNS = ("\nimport logging as _logging\n_own = main\n_kept = %s\n\n\ndef main(argv):\n"
             "    log = _logging.Logger('planted')\n"
             "    log.addHandler(_kept or _logging.StreamHandler())\n"
             "    log.warning('CALL-WARNING')\n    return _own(argv)\n")
    FINDING = {"hygiene": {"notes.txt": "the host is %s\n" % ADDRESS},
               "description-bytes": {"plugin/commands/paint.md": "---\nallowed-tools: Bash\n---\n"}}

    def kept(self, checker_id, at_load, at_call, statuses):
        """The reports of a clean repository and one with a finding, in one run, of the checker
        with `at_load` and with `at_call` planted: equal, and of `statuses` by the repository."""
        tops = [self.repo(checker_id + "-clean"),
                self.repo(checker_id + "-finding",
                          files=dict(CLEAN, **self.FINDING[checker_id]))]
        want = self.reports(tops, checker_id, None, at_call)
        got = self.reports(tops, checker_id, None, at_load)
        rows, want_rows = [rows_of(json.loads(r[0][1]), checker_id) for r in (got, want)]
        for top, status in zip(tops, statuses):
            with self.subTest(repo=os.path.basename(top)):
                expected = [r for r in want_rows if r["repo"] == top]
                self.assertEqual([r["status"] for r in expected], status, expected)
                self.assertEqual([r for r in rows if r["repo"] == top], expected)
        for (code, text), (want_code, want_text), form in zip(got, want, ("json", "text")):
            with self.subTest(checker=checker_id, form=form):
                self.assertEqual(text, want_text)
                self.assertEqual(code, want_code)

    def test_inprocess_keeps_stdout_of_hygiene_from_its_load(self):
        self.kept("hygiene", self.PRINTS % ("_sys.stdout", "_sys.stderr"),
                  self.PRINTS % (None, None), [["ok"], ["fail"]])

    def test_inprocess_keeps_stdout_of_description_bytes_from_its_load(self):
        self.kept("description-bytes", self.PRINTS % ("_sys.stdout", "_sys.stderr"),
                  self.PRINTS % (None, None), [["ok"], ["fail"]])

    def test_inprocess_keeps_a_logging_handler_from_its_load(self):
        for checker_id in ("hygiene", "description-bytes"):
            self.kept(checker_id, self.WARNS % "_logging.StreamHandler()", self.WARNS % None,
                      [["warn"], ["fail", "fail"]])


class Returns(Base):
    """R8: whatever a checker's `main` returns is read safely: a value that is not an int is
    one fail row naming the checker and the value's type, never a crash of `check`."""

    one_row = Raises.one_row

    def returned(self, value, type_name):
        top = self.repo()
        for checker_id in ("hygiene", "description-bytes"):
            with mock.patch.object(loaded(SCRIPT[checker_id]), "main", return_value=value):
                self.one_row(top, checker_id, [checker_id, type_name])

    def test_inprocess_returns_none_is_one_fail_row(self):
        self.returned(None, "NoneType")

    def test_inprocess_returns_a_string_is_one_fail_row(self):
        self.returned("clean", "str")

    def test_inprocess_returns_a_bool_is_one_fail_row(self):
        self.returned(False, "bool")

    def test_inprocess_returns_a_float_is_one_fail_row(self):
        self.returned(0.0, "float")


class SpecKind(ReviewBase):
    """R4: `review` takes SPEC.md as the kind `spec`, and starts no spec tool."""

    def made(self):
        return self.repo(files=dict(CLEAN, **{"SPEC.md": SPEC, "spec/0001-a.md": "x\n"}))

    def test_spec_kind_targets_take_spec_md_and_refuse_a_spec_folder_file(self):
        top = self.made()
        self.assertEqual(review.targets([os.path.join(top, "SPEC.md")], self.env),
                         [(top, "SPEC.md", "spec")])
        p = self.run_tool("review", "--yes", "--out", self.out,
                          os.path.join(top, "spec", "0001-a.md"))
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("SPEC.md", p.stderr)
        self.assertEqual(self.calls(), [])

    def test_spec_kind_prompt_holds_the_rubric_and_no_spec_tool_starts(self):
        mark = os.path.join(self.tmp, "spec-ran")
        self.stub(table.SPEC_TOOL, "#!/bin/sh\ntouch %s\n" % mark)
        reply = {"findings": [{"lines": "1.1, 1.2", "first_words": "A widget MUST be painted",
                               "name": "merge", "test": None,
                               "detail": "1.2 says what 1.1 says, with once added.",
                               "action": "Propose one statement with agentik spec propose."}],
                 "rewrite": None}
        self.harness(stdout=answer(fenced(reply)))
        top = self.made()
        p, got = self.review_json("--yes", "--out", self.out, os.path.join(top, "SPEC.md"))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual([(r["kind"], r["status"]) for r in got["checks"]], [("spec", "ok")])
        prompt = self.calls()[0]["prompt"]
        self.assertIn("Kind: spec", prompt)
        self.assertIn("agentik spec propose", prompt)
        self.assertIn("statement id", prompt)
        _, text = review.rubric("spec")
        self.assertEqual(review.names(text),
                         ["process", "merge", "shorten", "retire", "clarify"])
        self.assertFalse(os.path.exists(mark), "review started the spec tool")


class Provenance(Base):
    def setUp(self):
        super().setUp()
        self.top = self.repo(files={"widgets.py": "# example\n"})
        self.repo_view = discover.Repo(self.top, self.env)

    def scan(self, leave=()):
        rows, files, _ = check.check_repo(self.top, self.env, {}, repo=self.repo_view, leave=leave)
        [source] = files
        return [r["status"] for r in rows if r["checker"] == "hygiene"], source.read.copy()

    def test_skip_after_clean_clears_previous_coverage(self):
        self.assertEqual(self.scan(), (["ok"], ["hygiene"]))
        self.assertEqual(self.scan(leave=("hygiene",)), ([], []))

    def test_no_verdict(self):
        with mock.patch.object(loaded("hygiene"), "main", return_value=2):
            self.assertEqual(self.scan(), (["unknown"], []))

    def test_invalid_json(self):
        with mock.patch.object(loaded("hygiene"), "main", return_value=0):
            self.assertEqual(self.scan(), (["unknown"], []))

    def test_script_exception(self):
        with mock.patch.object(loaded("hygiene"), "main", side_effect=ValueError):
            self.assertEqual(self.scan(), (["fail"], []))

    def test_finding_is_a_completed_scan(self):
        with open(os.path.join(self.top, "widgets.py"), "a") as fh:
            fh.write("# " + ADDRESS + "\n")
        self.assertEqual(self.scan(), (["fail"], ["hygiene"]))


if __name__ == "__main__":
    unittest.main()
