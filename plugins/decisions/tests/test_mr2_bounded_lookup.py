"""The bounded lookup of a ledger (row mr2-decisions, draft hq ADR 142, hq's ruling page of
2026-12-12-12): with no `--ledger` and no REPO named, the tool serves the deepest folder among
the git top and the folders its `.claude-plugin/marketplace.json` registers whose own listing
holds both `DECISIONS.md` and `decisions` and that is the start folder or above it, else the
git top. No other folder is ever tried. The twelve cases of the ruling page, each a test; every
one runs the tool's own lookup with no flag, through `ledger.where` and the default REPO of
`backlog`, `expire`, `questions` and `audit`."""

import io
import os

from decisions import audit, backlog, common, expire, ledger, questions_read
from tests.test_mr2_marker_rule import TempRepo, git, mark, put, register


class Stop(Exception):
    pass


class BoundedLookup(TempRepo):

    def setUp(self):
        super().setUp()
        register(self.top, "./plugins/a/plugin", "./plugins/b/plugin")
        mark(self.at("plugins", "a"))
        mark(self.at("plugins", "b"))
        os.makedirs(self.at("plugins", "a", "plugin", "lib"))
        os.makedirs(self.at("plugins", "b", "plugin"))

    def served(self, start):
        """The folder each default reader serves from `start`; all must agree."""
        os.chdir(start)
        got = {"where": os.path.dirname(ledger.where(cwd=start))}
        for name, module, cmd in (("backlog", backlog, backlog.cmd_backlog),
                                  ("expire", expire, expire.cmd_expire)):
            got[name] = self.names_of(module, cmd)
        got["questions"] = self.questions_names()
        args = type("Args", (), {"repos": None, "tree": None})()
        got["audit"] = audit.tree_of(args, os.path.join(start, "DECISIONS.md"))[0][0]
        os.chdir(self.cwd)
        found = {k: os.path.realpath(v) for k, v in got.items()}
        self.assertEqual(len(set(found.values())), 1, found)
        return found["where"]

    def names_of(self, module, cmd):
        seen = []

        def prime(names):
            seen.extend(names)
            raise Stop()

        original = module.records_prime
        module.records_prime = prime
        try:
            args = type("Args", (), {"repos": None, "write": False, "check": False,
                                     "json": True, "order": None, "color": "never"})()
            with self.assertRaises(Stop):
                cmd(args, io.StringIO(), io.StringIO())
        finally:
            module.records_prime = original
        return seen[0]

    def questions_names(self):
        seen = []

        def read_all(names):
            seen.extend(names)
            return [], []

        original = questions_read.read_all
        questions_read.read_all = read_all
        try:
            args = type("Args", (), {"json": True, "repos": None})()
            questions_read.cmd_questions(args, io.StringIO(), io.StringIO())
        finally:
            questions_read.read_all = original
        return seen[0]

    def test_case_01_inside_a_registered_plugin(self):
        self.assertEqual(self.served(self.at("plugins", "a", "plugin", "lib")),
                         self.at("plugins", "a"))

    def test_case_02_at_a_registered_folder(self):
        self.assertEqual(self.served(self.at("plugins", "b")), self.at("plugins", "b"))

    def test_case_03_an_archive_holding_decisions_md(self):
        archive = self.at("plugins", "a", "decisions", "archive")
        put(os.path.join(archive, "DECISIONS.md"))
        self.assertEqual(self.served(archive), self.at("plugins", "a"))

    def test_case_04_a_fixture_holding_both_marks(self):
        fixture = self.at("plugins", "a", "tests", "fixtures", "x")
        mark(fixture)
        self.assertEqual(self.served(fixture), self.at("plugins", "a"))

    def test_case_05_a_folder_holding_decisions_md_in_lower_case(self):
        docs = self.at("plugins", "a", "docs")
        put(os.path.join(docs, "decisions.md"), "# A page of the docs\n")
        self.assertEqual(self.served(docs), self.at("plugins", "a"))

    def test_case_06_an_unregistered_folder_with_marks_under_a_marked_top(self):
        mark(self.top)
        other = self.at("other", "c")
        mark(other)
        self.assertEqual(self.served(other), self.top)

    def test_case_07_an_unregistered_folder_with_marks_under_a_bare_top(self):
        other = self.at("other", "c")
        mark(other)
        self.assertEqual(self.served(other), self.top)

    def test_case_08_no_marketplace_file(self):
        os.remove(self.at(".claude-plugin", "marketplace.json"))
        self.assertEqual(self.served(self.at("plugins", "a")), self.top)

    def test_case_09_paths_that_leave_the_repo_are_no_candidates(self):
        register(self.top, "./plugins/a/plugin", "./plugins/b/plugin", "../outside", "/abs",
                 "plugins/../../outside", {"source": "github", "repo": "fixture/x"})
        self.assertEqual(self.served(self.at("plugins", "a")), self.at("plugins", "a"))
        self.assertEqual(common.registered(self.top), {
            ("plugins",), ("plugins", "a"), ("plugins", "a", "plugin"),
            ("plugins", "b"), ("plugins", "b", "plugin")})

    def test_case_10_a_linked_work_tree(self):
        git(self.top, "add", "-A")
        git(self.top, "commit", "-qm", "init")
        linked = self.top + "-w"
        git(self.top, "worktree", "add", "-q", linked)
        self.addCleanup(git, self.top, "worktree", "remove", "--force", linked)
        os.makedirs(os.path.join(linked, "plugins", "a", "decisions"), exist_ok=True)
        self.assertEqual(self.served(os.path.join(linked, "plugins", "a")),
                         os.path.join(linked, "plugins", "a"))

    def test_case_11_a_format_1_ledger_alone_is_no_mark(self):
        os.rmdir(self.at("plugins", "a", "decisions", "proposed"))
        os.rmdir(self.at("plugins", "a", "decisions"))
        self.assertEqual(self.served(self.at("plugins", "a")), self.top)

    def test_case_12_the_top_itself(self):
        mark(self.top)
        self.assertEqual(self.served(self.top), self.top)
