"""The bounded lookup of a ledger (row mr2-harness fix 3, ruling R2a).

The candidates are the git top and the folders the top's `.claude-plugin/marketplace.json`
registers as plugin sources, with their ancestors below the top. A candidate holds a ledger
only where its listing holds both `DECISIONS.md` and `decisions`. The answer is the deepest
marked candidate that is the start folder or an ancestor of it, else the git top. No folder is
tried because a file's name was seen in it. The eighteen cases are hq's, in its ruling of the
bounded lookup; the two F1 tests are the audit's finding F1, by name. Cases 13 to 18 (rules
2a and 5a), the exact-marks and deepest-candidate tests, and the rule 1 tests (the top is git's
own) are review 3's blocks F1 to F6.
"""

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

from agentik_harness.yaml_lite import find_ledger_top
from tests._timing import scaled

GIT_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
GIT_ENV.update({"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t" + "@example.invalid",
                "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t" + "@example.invalid"})


def git(cwd, *args):
    subprocess.run(["git", "-C", cwd] + list(args), env=GIT_ENV, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class BoundedLookupTest(unittest.TestCase):

    def setUp(self):
        # Resolved, since git names its top by the folder's own path (`/private/var` here).
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="agentik-harness-lookup-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.r = os.path.join(self.tmp, "R")
        os.makedirs(self.r)
        git(self.r, "init", "-q")
        self.register("./plugins/a/plugin", "./plugins/b/plugin")
        for name in ("a", "b"):
            self.mark(os.path.join(self.r, "plugins", name))
            os.makedirs(os.path.join(self.r, "plugins", name, "plugin"), exist_ok=True)

    def path(self, *parts):
        return os.path.join(self.r, *parts)

    def write(self, path, text=""):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def register(self, *sources):
        plugins = [{"name": "p%d" % i, "source": s} for i, s in enumerate(sources)]
        self.write(self.path(".claude-plugin", "marketplace.json"),
                   json.dumps({"name": "m", "plugins": plugins}))

    def mark(self, folder):
        self.write(os.path.join(folder, "DECISIONS.md"), "# Decisions\n")
        os.makedirs(os.path.join(folder, "decisions"), exist_ok=True)

    def folder(self, *parts):
        p = self.path(*parts)
        os.makedirs(p, exist_ok=True)
        return p

    def test_01_a_folder_below_a_registered_plugin(self):
        self.assertEqual(find_ledger_top(self.folder("plugins", "a", "plugin", "lib")),
                         self.path("plugins", "a"))

    def test_02_a_marked_folder_itself(self):
        self.assertEqual(find_ledger_top(self.path("plugins", "b")), self.path("plugins", "b"))

    def test_03_a_ledger_archive_is_not_a_root(self):
        start = self.folder("plugins", "a", "decisions", "archive")
        self.write(os.path.join(start, "DECISIONS.md"), "# old\n")
        self.assertEqual(find_ledger_top(start), self.path("plugins", "a"))

    def test_04_a_marked_fixture_folder_is_not_a_root(self):
        start = self.folder("plugins", "a", "tests", "fixtures", "x")
        self.mark(start)
        self.assertEqual(find_ledger_top(start), self.path("plugins", "a"))

    def test_05_a_lower_case_name_is_not_a_mark(self):
        start = self.folder("plugins", "a", "docs")
        self.write(os.path.join(start, "decisions.md"), "# notes\n")
        self.assertEqual(find_ledger_top(start), self.path("plugins", "a"))

    def test_06_an_unregistered_marked_folder_gives_the_marked_top(self):
        start = self.folder("other", "c")
        self.mark(start)
        self.mark(self.r)
        self.assertEqual(find_ledger_top(start), self.r)

    def test_07_an_unregistered_marked_folder_gives_the_bare_top(self):
        start = self.folder("other", "c")
        self.mark(start)
        self.assertEqual(find_ledger_top(start), self.r)

    def test_08_no_marketplace_file_gives_the_top(self):
        os.remove(self.path(".claude-plugin", "marketplace.json"))
        self.assertEqual(find_ledger_top(self.path("plugins", "a")), self.r)

    def test_08b_a_marketplace_file_that_does_not_parse_gives_the_top(self):
        self.write(self.path(".claude-plugin", "marketplace.json"), "{not json")
        self.assertEqual(find_ledger_top(self.path("plugins", "a")), self.r)

    def test_09_a_source_that_leaves_the_repo_registers_nothing(self):
        outside = os.path.join(self.tmp, "outside")
        self.mark(outside)
        self.register("./plugins/a/plugin", "../outside", "/abs", outside,
                      {"source": "git-subdir", "path": "plugins/b"})
        self.assertEqual(find_ledger_top(self.path("plugins", "a")), self.path("plugins", "a"))
        self.assertEqual(find_ledger_top(outside), None)
        self.assertEqual(find_ledger_top(self.path("plugins", "b")), self.r)

    def test_10_a_linked_work_tree_answers_with_its_own_folder(self):
        self.write(self.path("plugins", "a", "decisions", "keep"))
        self.write(self.path("plugins", "b", "decisions", "keep"))
        self.write(self.path("plugins", "a", "plugin", "keep"))
        self.write(self.path("plugins", "b", "plugin", "keep"))
        git(self.r, "add", ".")
        git(self.r, "commit", "-q", "-m", "fixture")
        linked = os.path.join(self.tmp, "linked")
        git(self.r, "worktree", "add", "-q", linked)
        self.assertEqual(find_ledger_top(os.path.join(linked, "plugins", "a")),
                         os.path.join(linked, "plugins", "a"))

    def test_11_a_ledger_without_its_folder_is_not_marked(self):
        shutil.rmtree(self.path("plugins", "a", "decisions"))
        self.assertEqual(find_ledger_top(self.path("plugins", "a")), self.r)

    def test_12_the_top_itself(self):
        self.mark(self.r)
        self.assertEqual(find_ledger_top(self.r), self.r)

    def test_a_format_1_ledger_at_the_top_behaves_as_before(self):
        os.remove(self.path(".claude-plugin", "marketplace.json"))
        self.write(self.path("DECISIONS.md"), "# Decisions\n")
        self.assertEqual(find_ledger_top(self.folder("src", "deep")), self.r)
        self.assertEqual(find_ledger_top(self.path("DECISIONS.md")), self.r)

    def test_outside_git_answers_none_as_before(self):
        plain = os.path.join(self.tmp, "plain")
        self.mark(plain)
        self.assertIsNone(find_ledger_top(plain))

    def test_f1_ledger_archive_is_not_a_ledger_root(self):
        """F1, the second reproduction: `plugins/harness/decisions/archive`."""
        self.register("./plugins/harness/plugin")
        comp = self.path("plugins", "harness")
        self.mark(comp)
        archive = self.folder("plugins", "harness", "decisions", "archive")
        self.write(os.path.join(archive, "DECISIONS.md"), "# Decisions, archived\n")
        self.assertEqual(find_ledger_top(archive), comp)

    def test_f1_scaffold_template_is_not_a_ledger_root(self):
        """F1, the first reproduction: `plugins/harness/plugin/lib/scaffold/hq`."""
        self.register("./plugins/harness/plugin")
        comp = self.path("plugins", "harness")
        self.mark(comp)
        scaffold = self.folder("plugins", "harness", "plugin", "lib", "scaffold", "hq")
        self.mark(scaffold)
        self.assertEqual(find_ledger_top(scaffold), comp)

    # Rule 2a: a hostile or broken marketplace file registers nothing and raises nothing.

    def bounded(self, start, limit=scaled(5.0)):
        """The lookup in a thread, so that a hang is a failure and not a stuck run."""
        box = {}

        def run():
            try:
                box["answer"] = find_ledger_top(start)
            except BaseException as exc:  # the test reports any raise as a failure
                box["raised"] = exc
        worker = threading.Thread(target=run, daemon=True)
        began = time.monotonic()
        worker.start()
        worker.join(limit)
        self.assertFalse(worker.is_alive(), "the lookup hung past %.0f s" % limit)
        self.assertNotIn("raised", box, repr(box.get("raised")))
        return box["answer"], time.monotonic() - began

    def test_13_a_deeply_nested_file_gives_the_top(self):
        depth = 100000
        self.write(self.path(".claude-plugin", "marketplace.json"), "[" * depth + "]" * depth)
        answer, _ = self.bounded(self.path("plugins", "a"))
        self.assertEqual(answer, self.r)

    def test_14_a_source_with_a_nul_is_skipped(self):
        self.register("./plugins/a/plugin", "./plugins/b\x00/plugin", "./plugins/a\x00")
        answer, _ = self.bounded(self.path("plugins", "a"))
        self.assertEqual(answer, self.path("plugins", "a"))
        answer, _ = self.bounded(self.path("plugins", "b"))
        self.assertEqual(answer, self.r)

    def test_15_a_file_over_the_limit_registers_nothing(self):
        entries = [{"name": "p%d" % i, "source": "./plugins/a/plugin/x%d" % i}
                   for i in range(30000)]
        entries.append({"name": "a", "source": "./plugins/a/plugin"})
        text = json.dumps({"name": "m", "plugins": entries})
        self.assertGreater(len(text.encode("utf-8")), 1048576)
        self.write(self.path(".claude-plugin", "marketplace.json"), text)
        answer, took = self.bounded(self.path("plugins", "a"))
        self.assertEqual(answer, self.r)
        self.assertLess(took, scaled(2.5))

    def test_15b_a_file_at_the_limit_is_read(self):
        text = json.dumps({"name": "m", "plugins": [{"name": "a", "source": "./plugins/a/plugin"}]})
        text = text[:-1] + " " * (1048576 - len(text)) + "}"
        self.assertEqual(len(text.encode("utf-8")), 1048576)
        self.write(self.path(".claude-plugin", "marketplace.json"), text)
        answer, _ = self.bounded(self.path("plugins", "a"))
        self.assertEqual(answer, self.path("plugins", "a"))

    def test_16_plugins_not_a_list_and_odd_entries(self):
        self.write(self.path(".claude-plugin", "marketplace.json"),
                   json.dumps({"name": "m", "plugins": "./plugins/a/plugin"}))
        answer, _ = self.bounded(self.path("plugins", "a"))
        self.assertEqual(answer, self.r)
        self.write(self.path("plugins", "a", "plugin", "x.json"), "{}")
        self.write(self.path(".claude-plugin", "marketplace.json"), json.dumps(
            {"name": "m", "plugins": [7, {"source": "./plugins/a/plugin"},
                                      {"source": "./plugins/a/plugin"},
                                      {"source": "./plugins/a/plugin/x.json"}]}))
        answer, _ = self.bounded(self.path("plugins", "a"))
        self.assertEqual(answer, self.path("plugins", "a"))

    def test_17_a_start_typed_in_other_letter_case(self):
        probe = self.path("plugins", "a")
        if not os.path.isdir(self.path("Plugins", "A")) or not os.path.samefile(
                self.path("Plugins", "A"), probe):
            self.skipTest("the temporary volume keeps letter case")
        answer, _ = self.bounded(self.path("Plugins", "A"))
        self.assertTrue(os.path.samefile(answer, probe), answer)
        self.assertEqual(os.path.normcase(answer), os.path.normcase(probe))
        self.assertNotEqual(answer, self.r)

    def test_18_a_named_pipe_is_never_opened(self):
        mp = self.path(".claude-plugin", "marketplace.json")
        os.remove(mp)
        os.mkfifo(mp)
        answer, took = self.bounded(self.path("plugins", "a"))
        self.assertEqual(answer, self.r)
        self.assertLess(took, scaled(2.5))

    def test_a_marketplace_file_that_is_a_symbolic_link_registers_nothing(self):
        # Row mr3e-converge R6 (review 4 of this row, N2): the reading the other three take.
        mp = self.path(".claude-plugin", "marketplace.json")
        target = self.path(".claude-plugin", "elsewhere.json")
        os.rename(mp, target)
        os.symlink(target, mp)
        self.assertEqual(find_ledger_top(self.path("plugins", "a")), self.r)

    def test_containment_reads_each_identity_once_from_a_deep_start(self):
        # Row mr3e-converge R6 (review 4 of this row, N3): the parents' identities are held in
        # a set, as decisions holds them, so the stat calls grow with the start's depth plus
        # the candidates, never with their product.
        depth = 60
        start = self.path("plugins", "a", "plugin", *["d%d" % i for i in range(depth)])
        os.makedirs(start)
        top = self.r
        calls = []
        real_stat = os.stat

        def counted(path, *args, **kwargs):
            calls.append(path)
            return real_stat(path, *args, **kwargs)

        with mock.patch("os.stat", counted):
            answer = find_ledger_top(start, top=top)
        self.assertEqual(answer, self.path("plugins", "a"))
        parents = depth + 4  # the start, its parents up to and including the top
        candidates = 6  # the top, plugins, plugins/a, plugins/a/plugin, plugins/b, plugins/b/plugin
        self.assertLessEqual(len(calls), parents + candidates + 4, len(calls))

    def test_the_marks_are_compared_exactly(self):
        a = self.path("plugins", "a")
        os.remove(os.path.join(a, "DECISIONS.md"))
        os.rmdir(os.path.join(a, "decisions"))
        self.write(os.path.join(a, "decisions.md"), "# notes\n")
        os.makedirs(os.path.join(a, "Decisions"))
        self.assertEqual(find_ledger_top(self.folder("plugins", "a", "plugin", "lib")), self.r)

    def test_the_deepest_of_two_nested_candidates(self):
        inner = self.path("plugins", "a", "plugin")
        self.mark(inner)
        self.assertEqual(find_ledger_top(self.folder("plugins", "a", "plugin", "lib")), inner)
        self.assertEqual(find_ledger_top(self.path("plugins", "a", "decisions")),
                         self.path("plugins", "a"))

    # Rule 1: the top is git's own, `git rev-parse --show-toplevel` in the start folder.

    def test_rule_1_a_start_reached_through_a_link_from_another_repo(self):
        q = os.path.join(self.tmp, "Q")
        os.makedirs(q)
        git(q, "init", "-q")
        self.mark(q)
        target = self.folder("plugins", "a", "plugin", "lib")
        link = os.path.join(q, "link")
        os.symlink(target, link)
        self.assertEqual(find_ledger_top(link), self.path("plugins", "a"))

    def test_rule_1_a_start_reached_through_a_link_outside_any_repo(self):
        target = self.folder("plugins", "a", "plugin", "lib")
        link = os.path.join(self.tmp, "link")
        os.symlink(target, link)
        self.assertEqual(find_ledger_top(link), self.path("plugins", "a"))

    def test_rule_1_an_empty_git_folder_in_a_fixture_is_not_a_top(self):
        start = self.folder("plugins", "a", "tests", "fixtures", "repo")
        os.makedirs(os.path.join(start, ".git"))
        self.mark(start)
        self.assertEqual(find_ledger_top(start), self.path("plugins", "a"))

    def test_rule_1_an_exported_git_dir_does_not_move_the_top(self):
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        git(other, "init", "-q")
        saved = {k: os.environ.get(k) for k in ("GIT_DIR", "GIT_WORK_TREE")}
        os.environ["GIT_DIR"] = os.path.join(other, ".git")
        os.environ["GIT_WORK_TREE"] = other
        try:
            answer = find_ledger_top(self.path("plugins", "a"))
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertEqual(answer, self.path("plugins", "a"))


if __name__ == "__main__":
    unittest.main()
