"""Row sc11-install-words: `install-cli` says its result in one line (design/23 section 5).

A first install in a temp HOME prints `Placed <launcher> <version> and <door>.` from `~`, one line
under 80 columns, through the canonical module's `install_cli()`; a second run, where no tree
goes, prints no prune line. The names are made up and nothing here writes outside its temp folders."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_agentik_install import Base  # noqa: E402


class ModuleVerb(Base):
    def install(self, plugin, tool="agentik-x"):
        """The first line says the result; with the bin folder on PATH it is the only line."""
        path = "%s:/usr/bin:/bin" % (self.home / ".local" / "bin")
        code, out, err = self.run_tool(plugin / "bin" / tool, "install-cli", env={"PATH": path})
        self.assertEqual((code, err), (0, ""), out)
        return out

    def test_first_install_is_one_line_from_home(self):
        plugin = self.plugin()
        out = self.install(plugin)
        want = "Placed ~/.local/bin/agentik-x 1.0.0 and ~/.local/bin/agentik"
        self.assertEqual(out.splitlines(), [want])
        self.assertLess(len(want), 80)
        self.assertNotIn(str(self.home), out)

    def test_a_second_run_prints_no_prune_line(self):
        plugin = self.plugin()
        self.install(plugin)
        out = self.install(plugin)
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertNotIn("prune", out)

    def test_a_link_is_said_after_it_on_the_same_line(self):
        plugin = self.plugin(old_name="agentik-old")
        self.install(plugin)
        (self.home / ".local" / "bin" / "agentik-old").unlink(missing_ok=True)
        os.symlink("agentik-x", self.home / ".local" / "bin" / "agentik-old")
        out = self.install(plugin)
        self.assertEqual(out.splitlines(), [
            "Placed ~/.local/bin/agentik-x 1.0.0 and ~/.local/bin/agentik",
            "  link        ~/.local/bin/agentik-old -> agentik-x",
        ])


if __name__ == "__main__":
    unittest.main()
