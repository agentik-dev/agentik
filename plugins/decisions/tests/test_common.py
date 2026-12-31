"""The shared helpers: the bounded child (ADV6-6), the git top, the one-rename write."""

import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from unittest import mock

from decisions import common
from decisions.common import Refusal
from tests._timing import scaled
from tests.hermetic import Hermetic


class Bounded(Hermetic):
    """git's child is bounded; a hang is a Refusal, killed as a group."""

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        fake = os.path.join(self.tmp, "bin", "git")
        os.makedirs(os.path.dirname(fake))
        with open(fake, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\nsleep 120\n")
        os.chmod(fake, 0o755)
        self.path = os.path.dirname(fake) + os.pathsep + "/usr/bin:/bin"

    def test_a_hung_git_is_a_refusal(self):
        start = time.monotonic()
        with mock.patch.dict(os.environ, {"PATH": self.path}), \
                mock.patch.object(common, "GIT_TIMEOUT", 1):
            with self.assertRaises(Refusal) as caught:
                common.git_top(self.tmp)
        self.assertLess(time.monotonic() - start, scaled(10))
        self.assertIn("git rev-parse timed out after 1 s", str(caught.exception))

    def test_bounded_returns_the_output(self):
        self.assertEqual(common.bounded(["/bin/echo", "x"], 5), (0, "x\n"))

    def test_outside_a_work_tree_is_none(self):
        self.assertIsNone(common.git_top(self.tmp))


class Write(Hermetic):

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_the_mode_survives_and_no_temp_is_left(self):
        path = os.path.join(self.tmp, "f.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("old\n")
        os.chmod(path, 0o640)
        common.write_text(path, "new\n")
        self.assertEqual(common.read_text(path), "new\n")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o640)
        self.assertEqual(os.listdir(self.tmp), ["f.md"])

    def test_an_unreadable_file_is_a_refusal(self):
        with self.assertRaises(Refusal):
            common.read_text(os.path.join(self.tmp, "absent.md"))

    def test_create_obeys_umask_without_changing_it(self):
        reference = os.path.join(self.tmp, "reference")
        with open(reference, "xb"):
            pass
        path = os.path.join(self.tmp, "new")
        with mock.patch.object(os, "umask", side_effect=AssertionError):
            common.write_text(path, "hello")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), stat.S_IMODE(os.stat(reference).st_mode))
        self.assertEqual(sorted(os.listdir(self.tmp)), ["new", "reference"])

    def test_unreadable_mode_does_not_default_to_creation_permissions(self):
        with mock.patch.object(os, "stat", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                common.file_mode(os.path.join(self.tmp, "private"))

    def test_mask_denies_directory_search_but_allows_regular_files(self):
        path = os.path.join(self.tmp, "new")
        lib = os.path.dirname(os.path.dirname(common.__file__))
        subprocess.run([sys.executable, "-B", "-c",
                        "import sys; from decisions import common; common.write_text(sys.argv[1], 'x')",
                        path], env={**os.environ, "PYTHONPATH": lib}, umask=0o111, check=True, timeout=10)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o666)
        self.assertEqual(os.listdir(self.tmp), ["new"])
