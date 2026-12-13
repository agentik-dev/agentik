"""The ledger's folder by its identity, never by a typed path's letters (row mr2-decisions,
review 2's F1, hq 2026-12-12-11; the bounded lookup's containment since draft hq ADR 142):
on a volume blind to case, `audit --ledger`
given one file under any letter case of its path audits the tree its on-disk spelling audits,
whether the other case is in the `decisions` folder of a ledger or in the top's own folder.
Each test probes its temporary folder and skips on a volume that tells the cases apart."""

import io
import json
import os

import decisions
from tests.test_mr2_marker_rule import TempRepo, case_insensitive, git, mark, put, register


class CaseIdentity(TempRepo):

    def setUp(self):
        super().setUp()
        if not case_insensitive(self.top):
            self.skipTest("the volume tells letter cases apart")
        self.comp = self.at("plugins", "comp")
        register(self.top, "./plugins/comp/plugin")
        mark(self.comp)

    def tree(self, ledger_path, cwd):
        """The `tree` of `audit --json --ledger ledger_path` run from `cwd`."""
        os.chdir(cwd)
        out, err = io.StringIO(), io.StringIO()
        try:
            decisions.main(["audit", "--json", "--ledger", ledger_path], out=out, err=err)
        except SystemExit:
            pass
        finally:
            os.chdir(self.cwd)
        try:
            return json.loads(out.getvalue())["tree"]
        except (ValueError, KeyError) as exc:
            self.fail("no tree: %s; %s%s" % (exc, out.getvalue(), err.getvalue()))

    def commit(self):
        git(self.top, "add", "-A")
        git(self.top, "commit", "-qm", "init")

    def test_an_archive_in_another_case_audits_the_component(self):
        put(os.path.join(self.comp, "decisions", "archive", "DECISIONS.md"))
        self.commit()
        upper = os.path.join(self.comp, "Decisions", "Archive", "DECISIONS.md")
        self.assertTrue(os.path.isfile(upper))  # the volume answers for the other case
        want = self.tree(os.path.join("decisions", "archive", "DECISIONS.md"), self.comp)
        self.assertEqual(want, [self.comp])
        for typed in (os.path.join("Decisions", "Archive", "DECISIONS.md"), upper,
                      os.path.join(self.top, "PLUGINS", "comp", "decisions", "archive",
                                   "DECISIONS.md")):
            self.assertEqual(self.tree(typed, self.comp), want, typed)

    def test_the_top_in_another_case_audits_the_component(self):
        self.commit()
        want = self.tree(os.path.join(self.comp, "DECISIONS.md"), self.top)
        self.assertEqual(want, [self.comp])
        top_typed = os.path.join(os.path.dirname(self.top),
                                 os.path.basename(self.top).swapcase())
        typed = os.path.join(top_typed, "plugins", "comp", "DECISIONS.md")
        self.assertTrue(os.path.isfile(typed))  # the volume answers for the other case
        self.assertEqual(self.tree(typed, self.top), want, typed)
