"""scripts/vendor in one repository of components: the core and the consumer are two folders
of one git work tree, neither at its top.

The scratch repository holds the core at packages/core/ (this checkout's scripts/vendor and a
small agentik_runner/) and a consumer at plugins/tool/; temp HOME, no system git config.
"""

import hashlib
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_vendor import ALPHA, FOLDER, INIT, LIST, VENDOR, VendorBase


class ComponentVendorTest(VendorBase):

    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.tmp, "mono")
        self.git(self.tmp, "init", "-q", "-b", "main", "mono")
        self.core = os.path.join(self.repo, "packages", "core")
        os.makedirs(os.path.join(self.core, "scripts"))
        shutil.copy2(VENDOR, os.path.join(self.core, "scripts", "vendor"))
        self.write(os.path.join(self.core, "agentik_runner", "__init__.py"), INIT)
        self.write(os.path.join(self.core, "agentik_runner", "alpha.py"), ALPHA)
        self.consumer = os.path.join(self.repo, "plugins", "tool")
        self.write(os.path.join(self.consumer, "plugin", "lib", "tool", "__init__.py"), "")
        self.write(os.path.join(self.consumer, "scripts", "keep"), "")
        self.write(os.path.join(self.repo, "README.md"), "mono\n")
        self.sha = self.commit(self.repo, "mono")

    def test_copy_into_a_component_of_the_same_repository(self):
        r = self.vendor(self.consumer)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(sorted(os.listdir(self.path(FOLDER))), ["PIN", "__init__.py", "alpha.py"])
        self.assertEqual(self.read(FOLDER, "__init__.py"), INIT)
        self.assertEqual(self.read(FOLDER, "alpha.py"), ALPHA)
        self.assertEqual(self.read(FOLDER, "PIN"), "agentik-runner 9.8.7 %s\n" % self.sha)
        lines = self.read(LIST).splitlines()
        self.assertEqual([line.split("  ", 1)[1] for line in lines],
                         ["plugin/lib/agentik_runner/PIN",
                          "plugin/lib/agentik_runner/__init__.py",
                          "plugin/lib/agentik_runner/alpha.py"])
        for line in lines:
            digest, rel = line.split("  ", 1)
            with open(self.path(rel), "rb") as f:
                self.assertEqual(digest, hashlib.sha256(f.read()).hexdigest())
        s = subprocess.run(["shasum", "-a", "256", "-c", LIST], cwd=self.consumer,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(s.returncode, 0, s.stdout)
        # Nothing is written at the repository's top or beside the consumer.
        self.assertFalse(os.path.exists(os.path.join(self.repo, "plugin")))
        self.assertFalse(os.path.exists(os.path.join(self.repo, "scripts")))
        c = self.vendor("--check", self.consumer)
        self.assertEqual(c.returncode, 0, c.stdout + c.stderr)

    def test_refuses_the_runners_own_folder(self):
        os.makedirs(os.path.join(self.core, "plugin", "lib"))
        self.assertRefused(self.core, top=self.repo)
        self.assertRefused(os.path.join(self.core, "scripts", ".."), top=self.repo)
        inside = os.path.join(self.core, "agentik_runner")
        os.makedirs(os.path.join(inside, "plugin", "lib"))
        self.assertRefused(inside, top=self.repo)

    def test_refuses_the_runners_folder_in_another_worktree(self):
        self.git(self.repo, "worktree", "add", "-q", os.path.join(self.tmp, "wt"), "-b", "wt")
        other = os.path.join(self.tmp, "wt", "packages", "core")
        os.makedirs(os.path.join(other, "plugin", "lib"))
        self.assertRefused(other, top=other)

    def test_refuses_a_folder_outside_any_work_tree_or_without_plugin_lib(self):
        self.assertRefused(os.path.join(self.consumer, "plugin"))
        self.assertRefused(self.repo, top=self.repo)
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(os.path.join(plain, "plugin", "lib"))
        self.assertRefused(plain, top=plain)
