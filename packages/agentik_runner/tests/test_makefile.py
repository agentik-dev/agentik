"""The Makefile's interpreter choice: PY312 is found once per make, and named as it runs."""

import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Py312Test(unittest.TestCase):
    def test_py312_is_evaluated_once(self):
        tmp = tempfile.mkdtemp(prefix="makefile-test-")
        self.addCleanup(shutil.rmtree, tmp)
        bindir = os.path.join(tmp, "bin")
        os.mkdir(bindir)
        count = os.path.join(tmp, "count")
        stub = os.path.join(bindir, "python3.12")
        with open(stub, "w") as f:
            f.write("#!/bin/sh\necho run >> '%s'\nexit 0\n" % count)
        os.chmod(stub, 0o755)
        env = {k: v for k, v in os.environ.items()
               if k not in ("MAKEFLAGS", "MFLAGS", "MAKELEVEL", "PY312", "FLOOR")}
        env.update({"PATH": bindir + ":/usr/bin:/bin", "HOME": tmp})
        r = subprocess.run(["make", "-n", "-C", ROOT, "test", "lint"], env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn(stub, r.stdout)
        with open(count) as f:
            self.assertEqual(len(f.read().splitlines()), 1)

    def test_an_empty_py312_in_the_environment_leaves_the_floor_alone(self):
        tmp = tempfile.mkdtemp(prefix="makefile-test-")
        self.addCleanup(shutil.rmtree, tmp)
        stub = os.path.join(tmp, "python3.12")
        with open(stub, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(stub, 0o755)
        env = {k: v for k, v in os.environ.items() if k not in ("MAKEFLAGS", "MFLAGS", "MAKELEVEL", "FLOOR")}
        env.update({"PATH": tmp + ":/usr/bin:/bin", "HOME": tmp, "PY312": ""})
        r = subprocess.run(["make", "-n", "-C", ROOT, "test"], env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("no python3.12 runs here", r.stdout)
        self.assertNotIn(stub, r.stdout)


if __name__ == "__main__":
    unittest.main()
