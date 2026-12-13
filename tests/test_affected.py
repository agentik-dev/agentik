"""Tests of check-affected's selection: dependents through depends.tsv, the root paths that
decide what runs, the exemption of a component whose tree is its lock's, --no-exempt and --why."""

import unittest

from test_import import AFFECTED, IMPORT, Base, commit, git, make_repo

NAMES = ("a", "b", "c", "d")
PREFIX = {"a": "packages/a", "b": "plugins/b", "c": "plugins/c", "d": "plugins/d"}


class Graph(Base):
    """Four components: c depends on b, b on a; d on nothing. Imported, then a branch `work`."""

    def setUp(self):
        super().setUp()
        for n in NAMES:
            make_repo(self.tmp / ("src-" + n), {
                "x.txt": n + "\n",
                "Makefile": "check:\n\t@echo %s-check\n" % n,
            })
        commit(self.mono, {
            "components.tsv": "# name\tprefix\tsource\n"
                              + "".join("%s\t%s\tsrc-%s\n" % (n, PREFIX[n], n) for n in NAMES),
            "depends.tsv": "# name\tdepends on\na\nb\ta\nc\tb\nd\n",
        }, "four components")
        out = self.run_script(IMPORT, "--sources", str(self.tmp))
        self.assertEqual(out.returncode, 0, out.stderr)
        git(self.mono, "checkout", "-q", "-b", "work")

    def edit(self, *names):
        commit(self.mono, {PREFIX[n] + "/x.txt": n + " edited\n" for n in names},
               "edit " + " ".join(names))
        return self.head()

    def affected(self, *args):
        out = self.run_script(AFFECTED, *args)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        return out

    def printed(self, *args):
        return self.lines(self.affected(*args))

    def why(self, *args):
        return dict(l.split(" ", 1) for l in self.lines(self.affected("--why", *args)))


class DependentsTest(Graph):
    def test_a_change_selects_its_dependents_to_depth_two(self):
        self.edit("a")
        self.assertEqual(self.printed("--no-exempt"), ["a", "b", "c"])
        self.assertEqual(self.why("--no-exempt"),
                         {"a": "changed", "b": "depends on a", "c": "depends on b",
                          "d": "unchanged"})

    def test_dependents_not_exempt_are_printed(self):
        mid = self.edit("b", "c")
        self.edit("a")
        self.assertEqual(self.printed("--base", mid), ["a", "b", "c"])

    def test_a_dependent_whose_tree_is_its_locks_is_exempt(self):
        self.edit("a")
        self.assertEqual(self.printed(), ["a"])
        self.assertEqual(self.why()["b"], "exempt: its tree is the lock's")

    def test_a_change_to_a_leaf_selects_it_alone(self):
        self.edit("c")
        self.assertEqual(self.printed("--no-exempt"), ["c"])


class RootTest(Graph):
    def test_a_root_path_that_decides_what_runs_selects_every_component(self):
        for path in ("scripts/x", "tests/t.py", "Makefile", "components.tsv", "depends.tsv",
                     "import.lock"):
            base = self.head()
            if path in ("components.tsv", "depends.tsv", "import.lock"):
                text = (self.mono / path).read_text() + "# a comment\n"
            else:
                text = "x\n"
            commit(self.mono, {path: text}, "root " + path)
            self.assertEqual(self.printed("--base", base, "--no-exempt"),
                             ["a", "b", "c", "d", "root"], path)
            self.assertEqual(self.why("--base", base, "--no-exempt")["d"], "root: " + path)

    def test_a_root_change_prints_the_components_that_are_not_exempt(self):
        base = self.edit("b")
        commit(self.mono, {"scripts/x": "x\n"}, "root")
        self.assertEqual(self.printed("--base", base), ["b", "root"])

    def test_another_root_path_selects_none(self):
        commit(self.mono, {"README.md": "changed\n"}, "readme")
        self.assertEqual(self.printed(), ["root"])
        self.assertEqual(self.printed("--no-exempt"), ["root"])
        self.assertEqual(set(self.why().values()), {"unchanged"})


class ExemptionTest(Graph):
    def test_a_selected_component_whose_tree_is_its_locks_is_not_run(self):
        commit(self.mono, {"scripts/x": "x\n"}, "root")
        out = self.affected("--run")
        self.assertEqual(self.lines(out), ["root"])
        self.assertNotIn("-check", out.stdout)

    def test_no_exempt_prints_and_runs_every_selected_component(self):
        commit(self.mono, {"scripts/x": "x\n"}, "root")
        out = self.affected("--run", "--no-exempt")
        for n in NAMES:
            self.assertIn(n + "-check", out.stdout)
        self.assertEqual([l for l in self.lines(out) if not l.endswith("-check")],
                         ["a", "b", "c", "d", "root"])


class WhyTest(Graph):
    def test_the_five_answers(self):
        mid = self.edit("b", "c")
        self.edit("a")
        self.assertEqual(self.why("--base", mid),
                         {"a": "changed", "b": "depends on a", "c": "depends on b",
                          "d": "unchanged"})
        base = self.head()
        commit(self.mono, {"scripts/x": "x\n"}, "root")
        self.assertEqual(self.why("--base", base),
                         {"a": "root: scripts/x", "b": "root: scripts/x", "c": "root: scripts/x",
                          "d": "exempt: its tree is the lock's"})
        self.assertEqual(self.why("--base", base, "--no-exempt")["d"], "root: scripts/x")


class UncommittedTest(Base):
    """Review 1's N7: an uncommitted edit under a prefix printed nothing."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.imp().returncode, 0)
        git(self.mono, "checkout", "-q", "-b", "work")

    def printed(self, *args):
        out = self.run_script(AFFECTED, *args)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        return self.lines(out)

    def test_an_edited_tracked_file_selects_its_component(self):
        (self.mono / "plugins/one/a.txt").write_text("edited, not committed\n")
        self.assertEqual(self.printed(), ["one"])
        self.assertEqual(self.printed("--why"), ["one changed", "two unchanged"])

    def test_a_staged_edit_selects_its_component(self):
        (self.mono / "packages/two/b.txt").write_text("staged\n")
        git(self.mono, "add", "packages/two/b.txt")
        self.assertEqual(self.printed(), ["two"])

    def test_a_new_untracked_file_selects_its_component(self):
        (self.mono / "packages/two/new.txt").write_text("new\n")
        self.assertEqual(self.printed(), ["two"])

    def test_an_ignored_file_selects_nothing(self):
        commit(self.mono, {".gitignore": "*.log\n"}, "ignore logs")
        (self.mono / "plugins/one/run.log").write_text("log\n")
        self.assertEqual(self.printed(), ["root"])

    def test_an_untracked_deciding_root_path_selects_every_component(self):
        (self.mono / "scripts").mkdir()
        (self.mono / "scripts/new").write_text("new\n")
        self.assertEqual(self.printed("--no-exempt"), ["one", "two", "root"])


class TableFaultTest(Graph):
    def test_a_bad_table_is_one_line_and_exit_2(self):
        commit(self.mono, {"depends.tsv": "a\tzz\nb\nc\nd\n"}, "bad table")
        out = self.run_script(AFFECTED)
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertEqual(len(out.stderr.splitlines()), 1, out.stderr)
        self.assertIn("zz", out.stderr)


if __name__ == "__main__":
    unittest.main()
