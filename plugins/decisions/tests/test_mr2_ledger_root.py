"""The default ledger in a repo that holds several components (design/57, row mr2-decisions,
R2, the bounded lookup of draft hq ADR 142): with no --ledger, the ledger is the one of the
registered plugin folder above the cwd that holds DECISIONS.md and decisions/, else the git
top's; a repo with one ledger at its top reads it as before. `questions` with no
repo named takes the same folder."""

import io
import os
import shutil
import subprocess
import tempfile

import decisions
from decisions import ledger, questions_read
from tests.hermetic import SAMPLE, Hermetic
from tests.test_mr2_marker_rule import mark, register


class LedgerBesideTheCwd(Hermetic):

    def setUp(self):
        super().setUp()
        self.top = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.top)
        subprocess.run(["git", "init", "-q", self.top], check=True, timeout=30)
        self.sub = os.path.join(self.top, "plugins", "sub")
        self.deep = os.path.join(self.sub, "a", "b")
        os.makedirs(self.deep)
        register(self.top, "./plugins/sub/plugin")
        mark(self.sub)
        self.cwd = os.getcwd()
        self.addCleanup(os.chdir, self.cwd)

    def test_the_component_ledger_with_none_at_the_top(self):
        self.assertEqual(ledger.where(cwd=self.sub), os.path.join(self.sub, "DECISIONS.md"))
        self.assertEqual(ledger.where(cwd=self.deep), os.path.join(self.sub, "DECISIONS.md"))

    def test_a_run_at_the_top_reads_the_top(self):
        shutil.copy(SAMPLE, os.path.join(self.top, "DECISIONS.md"))
        self.assertEqual(ledger.where(cwd=self.top), os.path.join(self.top, "DECISIONS.md"))
        self.assertEqual(ledger.where(cwd=self.sub), os.path.join(self.sub, "DECISIONS.md"))

    def test_a_folder_outside_any_component_falls_back_to_the_top(self):
        other = os.path.join(self.top, "plugins", "other")
        os.makedirs(other)
        self.assertEqual(ledger.where(cwd=other), os.path.join(self.top, "DECISIONS.md"))

    def test_the_search_stops_at_the_git_top(self):
        outer = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, outer)
        shutil.copy(SAMPLE, os.path.join(outer, "DECISIONS.md"))
        inner = os.path.join(outer, "inner")
        os.makedirs(inner)
        subprocess.run(["git", "init", "-q", inner], check=True, timeout=30)
        self.assertEqual(ledger.where(cwd=inner), os.path.join(inner, "DECISIONS.md"))

    def test_the_cli_reads_the_component_ledger(self):
        os.chdir(self.deep)
        out, err = io.StringIO(), io.StringIO()
        code = decisions.main(["find", "plain"], out=out, err=err)
        self.assertEqual((code, out.getvalue()), (0, "1 Plain words (Every session)\n"),
                         err.getvalue())

    def test_questions_with_no_repo_named_takes_the_component(self):
        os.chdir(self.deep)
        seen = []

        def read_all(names):
            seen.extend(names)
            return [], []

        original = questions_read.read_all
        questions_read.read_all = read_all
        self.addCleanup(setattr, questions_read, "read_all", original)
        args = type("Args", (), {"json": True, "repos": None})()
        questions_read.cmd_questions(args, io.StringIO(), io.StringIO())
        self.assertEqual(seen, [self.sub])
