"""Row mr3e-converge R6 (review 4 of row mr2-consult, N2): `make stamp` where the plugin is one
folder below the git top, as in the new repository's layout, by spec's repair (its row mr2-spec,
review 1 F1). The base's manifest is read from the folder the stamp runs in; a base older than
the import has none there and is read at the old repo's top, where its name is this plugin's.

The repository is a temp copy under the test's temp folder, with git's user configuration
switched off.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from tests._timing import scaled

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class StampBelowTheTop(unittest.TestCase):
    def setUp(self):
        if not shutil.which("make") or not shutil.which("git"):
            self.skipTest("no make or git")
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="consult-stamp-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = os.path.join(self.tmp, "repo")
        self.sub = os.path.join(self.repo, "plugins", "consult")
        os.makedirs(os.path.join(self.sub, "plugin", ".claude-plugin"))
        os.makedirs(os.path.join(self.sub, "scripts"))
        shutil.copy(os.path.join(ROOT, "Makefile"), self.sub)
        shutil.copy(os.path.join(ROOT, "scripts", "stamp"), os.path.join(self.sub, "scripts"))
        self.env = {"HOME": self.tmp, "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                    "LANG": "C.UTF-8", "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_AUTHOR_NAME": "test",
                    "GIT_COMMITTER_NAME": "test", "GIT_AUTHOR_EMAIL": "test",
                    "GIT_COMMITTER_EMAIL": "test"}
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        return subprocess.run(["git"] + list(args), cwd=self.repo, env=self.env, check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              universal_newlines=True, timeout=scaled(30)).stdout

    def manifest(self, version=None):
        path = os.path.join(self.sub, "plugin", ".claude-plugin", "plugin.json")
        if version is not None:
            with open(path, "w") as fh:
                fh.write('{\n  "name": "consult",\n  "version": "%s",\n  "license": "MIT"\n}\n'
                         % version)
        with open(path) as fh:
            return json.load(fh)["version"]

    def commit(self, message):
        self.git("add", ".")
        self.git("commit", "-q", "-m", message)

    def stamp(self, *more):
        return subprocess.run(["make", "-s", "stamp", "PY=" + sys.executable] + list(more),
                              cwd=self.sub, env=self.env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=scaled(60))

    def test_the_base_manifest_is_read_one_folder_down(self):
        self.manifest("0.4.0")
        self.commit("main")
        self.git("checkout", "-q", "-b", "row")
        p = self.stamp("STAMP_BASE=main")
        self.assertEqual((p.returncode, p.stdout, self.manifest()),
                         (0, "stamp: plugin 0.4.1\n", "0.4.1"), p.stderr)
        p = self.stamp("STAMP_VERSION=0.4.0")
        self.assertEqual((p.returncode, self.manifest()), (2, "0.4.1"))
        self.assertIn("0.4.0 is not above 0.4.0 at main", p.stderr)

    def test_an_empty_base_is_main_and_never_the_branch(self):
        # main and the branch differ, so a base read as HEAD takes 0.3.5 and then gives 0.3.1
        self.manifest("0.4.0")
        self.commit("main")
        self.git("checkout", "-q", "-b", "row")
        self.manifest("0.3.0")
        self.commit("row")
        p = self.stamp("STAMP_BASE=", "STAMP_VERSION=0.3.5")
        self.assertEqual((p.returncode, p.stdout, self.manifest()), (2, "", "0.3.0"), p.stderr)
        self.assertIn("0.3.5 is not above 0.4.0 at main", p.stderr)
        p = self.stamp("STAMP_BASE=")
        self.assertEqual((p.returncode, p.stdout, self.manifest()),
                         (0, "stamp: plugin 0.4.1\n", "0.4.1"), p.stderr)

    def old_layout_base(self, name, version):
        """A first commit with the manifest at the top (the old repo's layout), then the import
        that moves it below; returns the first commit's sha."""
        top = os.path.join(self.repo, "plugin", ".claude-plugin")
        os.makedirs(top)
        with open(os.path.join(top, "plugin.json"), "w") as fh:
            fh.write('{\n  "name": "%s",\n  "version": "%s"\n}\n' % (name, version))
        self.commit("old layout")
        base = self.git("rev-parse", "HEAD").strip()
        shutil.rmtree(os.path.join(self.repo, "plugin"))
        self.git("rm", "-q", "-r", "--cached", "plugin")
        self.manifest("0.4.0")
        self.commit("import")
        self.git("checkout", "-q", "-b", "row")
        return base

    def test_a_base_older_than_the_import_reads_the_old_layout(self):
        # review 1's F1: a base that predates the import holds the manifest at the top
        base = self.old_layout_base("consult", "0.4.0")
        p = self.stamp("STAMP_BASE=" + base)
        self.assertEqual((p.returncode, p.stdout, self.manifest()),
                         (0, "stamp: plugin 0.4.1\n", "0.4.1"), p.stderr)
        p = self.stamp("STAMP_BASE=" + base, "STAMP_VERSION=0.4.0")
        self.assertEqual((p.returncode, self.manifest()), (2, "0.4.1"))
        self.assertIn("0.4.0 is not above 0.4.0 at %s" % base, p.stderr)

    def test_the_old_layout_of_another_plugin_is_no_base(self):
        # a base from another imported repo's history holds its own manifest at the top
        base = self.old_layout_base("other", "0.9.0")
        p = self.stamp("STAMP_BASE=" + base)
        self.assertEqual((p.returncode, p.stdout, self.manifest()),
                         (0, "stamp: plugin 0.4.0, kept\n", "0.4.0"), p.stderr)


if __name__ == "__main__":
    unittest.main()
