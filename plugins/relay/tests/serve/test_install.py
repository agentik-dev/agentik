"""rl1-serve R10: `make install` runs the Python side's install-cli after the Go binary's, behind
the clean-tree guard. Shown by a dry run with a temp prefix; nothing is installed. Python 3.9."""

import json
import os
import subprocess
import sys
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
            build = next(i for i, line in enumerate(lines) if line.startswith("go build") and "agentik-relay" in line)
            guard = next(i for i, line in enumerate(lines) if "git status --porcelain" in line and "plugin/lib" in line)
            cli = next(i for i, line in enumerate(lines) if "plugin/bin/agentik-relay-serve install-cli" in line)
            self.assertLess(build, guard)
            self.assertLess(guard, cli)
            self.assertIn('--prefix "%s"' % tmp, lines[cli])
            self.assertFalse(os.listdir(tmp))                 # a dry run writes nothing


LIB = os.path.join(ROOT, "plugin", "lib")


class ShippedConf(unittest.TestCase):
    """rl1b-install-conf: the shipped plugin/lib/agentik-tool.conf, read through the shipped reader
    (agentik_install.names), as install-cli reads it. `remedy=make install` failed there at 0.3.1."""

    def setUp(self):
        sys.path.insert(0, LIB)
        self.addCleanup(sys.path.remove, LIB)
        import agentik_install
        self.ai = agentik_install

    def test_every_key_reads(self):
        with open(os.path.join(LIB, self.ai.CONF), encoding="utf-8") as f:
            written = {line.split("=", 1)[0]: line.split("=", 1)[1] for line in f.read().splitlines()
                       if line and not line.startswith("#")}
        got = self.ai.names(LIB)                          # raises on a line the reader refuses
        self.assertEqual(sorted(got), sorted(self.ai.KEYS))
        self.assertEqual(got, written)

    def test_remedy_is_this_plugins_install_cli(self):
        with open(os.path.join(ROOT, "plugin", ".claude-plugin", "plugin.json"), encoding="utf-8") as f:
            plugin = json.load(f)["name"]
        remedy = self.ai.names(LIB)["remedy"]
        self.assertEqual(remedy, "/%s:install-cli" % plugin)
        # The command runs the plugin's own launcher, never one on PATH (review 1, N5): the whole
        # line, so ~/.local/bin/agentik-relay-serve, the launcher it repairs, does not pass.
        tool = self.ai.names(LIB)["tool_name"]
        with open(os.path.join(ROOT, "plugin", "commands", "install-cli.md"), encoding="utf-8") as f:
            lines = f.read().splitlines()
        self.assertIn("!`${CLAUDE_PLUGIN_ROOT}/bin/%s install-cli $ARGUMENTS`" % tool, lines)
        self.assertEqual([line for line in lines if "/bin/%s install-cli" % tool in line and "allowed-tools" not in line],
                         ["!`${CLAUDE_PLUGIN_ROOT}/bin/%s install-cli $ARGUMENTS`" % tool])


if __name__ == "__main__":
    unittest.main()
