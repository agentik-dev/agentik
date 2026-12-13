"""The bounded lookup of a ledger (row mr2-harness fix 3, ruling R2a).

The candidates are the git top and the folders the top's `.claude-plugin/marketplace.json`
registers as plugin sources, with their ancestors below the top. A candidate holds a ledger
only where its listing holds both `DECISIONS.md` and `decisions`. The answer is the deepest
marked candidate that is the start folder or an ancestor of it, else the git top. No folder is
tried because a file's name was seen in it. The twelve cases are hq's, in its ruling of the
bounded lookup; the last two tests are the audit's finding F1, by name.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from agentik_harness.yaml_lite import find_ledger_top

GIT_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
GIT_ENV.update({"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t" + "@example.invalid",
                "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t" + "@example.invalid"})


def git(cwd, *args):
    subprocess.run(["git", "-C", cwd] + list(args), env=GIT_ENV, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class BoundedLookupTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="agentik-harness-lookup-")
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


if __name__ == "__main__":
    unittest.main()
