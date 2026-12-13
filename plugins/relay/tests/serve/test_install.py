"""rl1-serve R10: `make install` runs the Python side's install-cli after the Go binary's, behind
the clean-tree guard. Shown by a dry run with a temp prefix; nothing is installed. Python 3.9."""

import os
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class Install(unittest.TestCase):
    def test_dry_run_order_and_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = subprocess.run(["make", "-n", "-C", ROOT, "install", "BINDIR=" + os.path.join(tmp, "bin"),
                                "PREFIX=" + tmp], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               universal_newlines=True, timeout=60)
            self.assertEqual(p.returncode, 0, p.stdout)
            lines = p.stdout.splitlines()
            build = next(i for i, l in enumerate(lines) if l.startswith("go build") and "agentik-relay" in l)
            guard = next(i for i, l in enumerate(lines) if "git status --porcelain" in l and "plugin/lib" in l)
            cli = next(i for i, l in enumerate(lines) if "plugin/bin/agentik-relay-serve install-cli" in l)
            self.assertLess(build, guard)
            self.assertLess(guard, cli)
            self.assertIn('--prefix "%s"' % tmp, lines[cli])
            self.assertFalse(os.listdir(tmp))                 # a dry run writes nothing


if __name__ == "__main__":
    unittest.main()
