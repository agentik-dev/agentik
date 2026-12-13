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
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_vendor import ALPHA, FOLDER, INIT, LIST, VENDOR, VendorBase


def case_insensitive(folder):
    """True when the volume under folder takes a name in another letter case as the same."""
    probe = os.path.join(folder, "CaseProbe")
    os.mkdir(probe)
    try:
        return os.path.isdir(os.path.join(folder, "caseprobe"))
    finally:
        os.rmdir(probe)


def lib(folder):
    os.makedirs(os.path.join(folder, "plugin", "lib"), exist_ok=True)
    return folder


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

    # review 1, F1: with the runner a component, its folder and every folder below it are
    # refused in any work tree of the repository; another component there is a consumer.
    def test_refuses_a_folder_below_the_runner_in_another_worktree(self):
        wt = os.path.join(self.tmp, "wt")
        self.git(self.repo, "worktree", "add", "-q", wt, "-b", "wt")
        other = os.path.join(wt, "packages", "core")
        self.assertRefused(lib(os.path.join(other, "agentik_runner")), top=wt)
        self.assertRefused(lib(os.path.join(other, "sub")), top=wt)
        self.assertRefused(lib(os.path.join(other, "sub", "deeper")), top=wt)
        tool = os.path.join(wt, "plugins", "tool")
        r = self.vendor(tool)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(tool, FOLDER, "PIN")) as f:
            self.assertEqual(f.read(), "agentik-runner 9.8.7 %s\n" % self.sha)

    # review 1, F2: the runner's folder is known by identity, not by its path's text.
    def test_refuses_the_runners_folder_in_another_letter_case(self):
        if not case_insensitive(self.tmp):
            self.skipTest("the temporary folder's volume is case-sensitive")
        lib(self.core)
        lib(os.path.join(self.core, "sub"))
        packages = os.path.join(self.repo, "packages")
        self.assertRefused(os.path.join(packages, "CORE"), top=self.repo)
        self.assertRefused(os.path.join(packages, "CORE", "sub"), top=self.repo)
        self.assertRefused(os.path.join(self.repo, "PACKAGES", "Core", "sub"), top=self.repo)
        self.assertRefused(os.path.join(self.tmp, "MONO", "packages", "core"), top=self.repo)
        wt = os.path.join(self.tmp, "wt")
        self.git(self.repo, "worktree", "add", "-q", wt, "-b", "wt")
        lib(os.path.join(wt, "packages", "core", "sub"))
        self.assertRefused(os.path.join(wt, "packages", "CORE", "sub"), top=wt)
        self.assertRefused(os.path.join(wt, "Packages", "core"), top=wt)
        self.assertFalse(os.path.exists(os.path.join(self.core, FOLDER)))
        self.assertFalse(os.path.exists(os.path.join(self.core, LIST)))

    def test_refuses_the_runners_folder_through_a_link(self):
        lib(self.core)
        lib(os.path.join(self.core, "sub"))
        alias = os.path.join(self.tmp, "alias")
        os.symlink(self.repo, alias)
        self.assertRefused(os.path.join(alias, "packages", "core"), top=self.repo)
        corelink = os.path.join(self.tmp, "corelink")
        os.symlink(self.core, corelink)
        self.assertRefused(corelink, top=self.repo)
        self.assertRefused(os.path.join(corelink, "sub"), top=self.repo)
        wt = os.path.join(self.tmp, "wt")
        self.git(self.repo, "worktree", "add", "-q", wt, "-b", "wt")
        lib(os.path.join(wt, "packages", "core", "sub"))
        wtlink = os.path.join(self.tmp, "wtlink")
        os.symlink(os.path.join(wt, "packages"), wtlink)
        self.assertRefused(os.path.join(wtlink, "core", "sub"), top=wt)


class TopLayoutVendorTest(VendorBase):
    """review 1, F1 and F2 with the runner at its repository's top, as before the import: every
    folder of another work tree of its repository is refused, as the base refused it."""

    def setUp(self):
        super().setUp()
        self.wt = os.path.join(self.tmp, "wt")
        self.git(self.core, "worktree", "add", "-q", self.wt, "-b", "wt")

    def test_refuses_every_folder_of_another_worktree(self):
        self.assertRefused(lib(self.wt), top=self.wt)
        self.assertRefused(lib(os.path.join(self.wt, "sub")), top=self.wt)
        self.assertRefused(lib(os.path.join(self.wt, "agentik_runner")), top=self.wt)
        self.assertRefused(lib(os.path.join(self.wt, "plugins", "tool")), top=self.wt)

    def test_refuses_the_runner_in_another_letter_case(self):
        if not case_insensitive(self.tmp):
            self.skipTest("the temporary folder's volume is case-sensitive")
        lib(self.core)
        lib(os.path.join(self.core, "sub"))
        self.assertRefused(os.path.join(self.tmp, "CORE"), top=self.core)
        self.assertRefused(os.path.join(self.tmp, "Core", "sub"), top=self.core)
        lib(os.path.join(self.wt, "sub"))
        self.assertRefused(os.path.join(self.tmp, "WT", "sub"), top=self.wt)

    def test_a_consumer_in_another_letter_case_is_still_a_consumer(self):
        if not case_insensitive(self.tmp):
            self.skipTest("the temporary folder's volume is case-sensitive")
        r = self.vendor(os.path.join(self.tmp, "CONSUMER"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.read(FOLDER, "PIN"), "agentik-runner 9.8.7 %s\n" % self.sha)


if __name__ == "__main__":
    unittest.main()
