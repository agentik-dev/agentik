"""Checkout discovery in one repository (row mr2-harness, rulings R2 and R3).

The harness's root is its component folder inside a git work tree, and the observer is the
folder `components.tsv` names for it at the git top. The old layout, two clones side by side,
is proved by test_suite_plane's source checkout test.
"""

import os
import shutil
import subprocess
import tempfile
import unittest

from agentik_suite.checkouts import detect_checkouts, load_recorded_sources, record_sources

COMPONENTS = (
    "# name\tprefix\tsource\n"
    "harness\tplugins/tool-h\tagentik-harness\n"
    "observer\tplugins/tool-o\tagentik-observer\n"
)


class OneRepoCheckoutsTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="agentik-harness-mr2-co-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.env = {"HOME": self.home, "XDG_STATE_HOME": os.path.join(self.tmp, "state"),
                    "XDG_CONFIG_HOME": os.path.join(self.tmp, "config")}
        self.top = os.path.realpath(os.path.join(self.tmp, "mono"))
        os.makedirs(self.top)
        git_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        subprocess.run(["git", "-C", self.top, "init", "-q"], env=git_env, check=True)
        self.write(os.path.join(self.top, "components.tsv"), COMPONENTS)
        self.harness = os.path.join(self.top, "plugins", "tool-h")
        self.observer = os.path.join(self.top, "plugins", "tool-o")
        self.lib = os.path.join(self.harness, "plugin", "lib")
        self.write(
            os.path.join(self.lib, "agentik-tool.conf"),
            "tool_name=agentik-harness\nremedy=agentik-harness\nrunner=agentik-harness\n"
            "old_name=\nold_state=\n",
        )
        self.write(
            os.path.join(self.observer, "pyproject.toml"),
            '[project]\nname = "agentik-observer"\nversion = "0.1.0"\n',
        )

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_harness_and_observer_as_two_folders_of_one_repo(self):
        found = detect_checkouts(self.lib, self.env)
        self.assertEqual(found, {"agentik-harness": self.harness, "agentik-observer": self.observer})

    def test_found_from_the_repo_top_as_the_working_folder(self):
        found = detect_checkouts(None, self.env, cwd=self.top)
        self.assertEqual(found, {"agentik-harness": self.harness, "agentik-observer": self.observer})

    def test_recorded_folders_are_kept_as_checkouts(self):
        record_sources(self.lib, self.env)
        self.assertEqual(
            load_recorded_sources(self.env),
            {"agentik-harness": self.harness, "agentik-observer": self.observer},
        )

    def test_a_folder_outside_any_git_work_tree_is_no_checkout(self):
        loose = os.path.join(self.tmp, "loose")
        self.write(
            os.path.join(loose, "plugin", "lib", "agentik-tool.conf"),
            "tool_name=agentik-harness\n",
        )
        self.assertEqual(detect_checkouts(os.path.join(loose, "plugin", "lib"), self.env), {})

    def test_no_components_row_finds_no_observer(self):
        self.write(os.path.join(self.top, "components.tsv"), "harness\tplugins/tool-h\tagentik-harness\n")
        found = detect_checkouts(self.lib, self.env)
        self.assertEqual(found, {"agentik-harness": self.harness})


if __name__ == "__main__":
    unittest.main()
