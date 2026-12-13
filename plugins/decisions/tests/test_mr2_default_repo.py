"""`backlog`, `expire` and `audit` with no repo named serve the folder beside the nearest
ledger, as `questions` does (row mr2-decisions, review 1's F3, hq 2026-12-12-10); at a repo
with one ledger at its top, the top, as before."""

import io
import os

from decisions import audit, backlog, expire
from tests.test_mr2_marker_rule import TempRepo, mark, put, register


class Stop(Exception):
    pass


class DefaultRepo(TempRepo):

    def component(self):
        comp = self.at("plugins", "comp")
        register(self.top, "./plugins/comp/plugin")
        mark(comp)
        put(os.path.join(comp, "NICE_TO_HAVE.md"),
            "# Nice to have\n\n| id | row | added |\n|---|---|---|\n"
            "| n1 | a component row | 2026-12-01 |\n")
        os.makedirs(os.path.join(comp, "src"))
        return comp

    def names_of(self, module, cmd, args):
        seen = []

        def prime(names):
            seen.extend(names)
            raise Stop()

        original = module.records_prime
        module.records_prime = prime
        self.addCleanup(setattr, module, "records_prime", original)
        with self.assertRaises(Stop):
            cmd(args, io.StringIO(), io.StringIO())
        return seen

    def test_backlog_with_no_repo_named_takes_the_component(self):
        comp = self.component()
        os.chdir(os.path.join(comp, "src"))
        args = type("Args", (), {"repos": None, "write": False, "check": False,
                                 "json": True, "order": None, "color": "never"})()
        self.assertEqual(self.names_of(backlog, backlog.cmd_backlog, args), [comp])

    def test_expire_with_no_repo_named_takes_the_component(self):
        comp = self.component()
        os.chdir(os.path.join(comp, "src"))
        args = type("Args", (), {"repos": None})()
        self.assertEqual(self.names_of(expire, expire.cmd_expire, args), [comp])

    def test_audit_with_no_repo_named_takes_the_ledger_folder(self):
        comp = self.component()
        args = type("Args", (), {"repos": None, "tree": None})()
        repos, missing, _ = audit.tree_of(args, os.path.join(comp, "DECISIONS.md"))
        self.assertEqual((repos, missing), ([comp], []))

    def test_at_a_repo_top_the_three_serve_the_top(self):
        put(self.at("DECISIONS.md"))
        os.makedirs(self.at("src"))
        os.chdir(self.at("src"))
        args = type("Args", (), {"repos": None, "write": False, "check": False,
                                 "json": True, "order": None, "color": "never"})()
        self.assertEqual(self.names_of(backlog, backlog.cmd_backlog, args), [self.top])
        self.assertEqual(self.names_of(expire, expire.cmd_expire, args), [self.top])
        repos, _, _ = audit.tree_of(args, self.at("DECISIONS.md"))
        self.assertEqual(repos, [self.top])
