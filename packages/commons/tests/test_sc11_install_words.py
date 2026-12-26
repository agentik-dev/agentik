"""Row sc11-install-words: `install-cli` reports each launcher outcome (design/23 section 5).

A first install in a temp HOME prints `Placed <launcher> <version> and <door>` from `~`, one line
under 80 columns, through the canonical module's `install_cli()`; a second run, where no tree
goes, prints no prune line. The names are made up and nothing here writes outside its temp folders."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_agentik_install import Base  # noqa: E402


class ModuleVerb(Base):
    def install(self, plugin, tool="agentik-x"):
        """Keep the destination on PATH so only install results appear."""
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
        self.assertEqual(out.splitlines(), ["Placed ~/.local/bin/agentik-x 1.0.0", "Kept ~/.local/bin/agentik"])
        self.assertNotIn("prune", out)

    def test_replaces_050_once_then_keeps_the_installed_bytes(self):
        plugin = self.plugin()
        source = (plugin / "bin" / "agentik").read_bytes()
        self.assertIn(b"VERSION=0.6.0\n", source)
        door = self.bin("agentik")
        door.parent.mkdir(parents=True)
        door.write_bytes(b"#!/bin/sh\nVERSION=0.5.0\n")
        door.chmod(0o755)
        self.assertEqual(self.install(plugin).splitlines(),
                         ["Placed ~/.local/bin/agentik-x 1.0.0 and ~/.local/bin/agentik"])
        self.assertEqual(door.read_bytes(), source)
        before = door.stat().st_ino
        self.assertEqual(self.install(plugin).splitlines(),
                         ["Placed ~/.local/bin/agentik-x 1.0.0", "Kept ~/.local/bin/agentik"])
        self.assertEqual((door.stat().st_ino, door.read_bytes()), (before, source))

    def test_an_existing_launcher_is_never_reported_as_placed(self):
        plugin = self.plugin()
        door = self.bin("agentik")
        door.parent.mkdir(parents=True)
        for data, reason in ((b"VERSION=9.9.9\n", "Kept ~/.local/bin/agentik"),
                             (b"unknown", "no comparable version"), (None, "symlink")):
            if data is None:
                door.symlink_to(plugin / "bin" / "agentik")
            else:
                door.write_bytes(data)
            before = door.read_bytes()
            lines = self.install(plugin).splitlines()
            self.assertEqual(lines[0], "Placed ~/.local/bin/agentik-x 1.0.0")
            self.assertIn(reason, lines[1])
            self.assertEqual(door.read_bytes(), before)
            self.assertEqual(door.is_symlink(), data is None)
            door.unlink()

    def test_a_link_has_a_separate_row(self):
        plugin = self.plugin(old_name="agentik-old")
        self.install(plugin)
        (self.home / ".local" / "bin" / "agentik-old").unlink(missing_ok=True)
        os.symlink("agentik-x", self.home / ".local" / "bin" / "agentik-old")
        out = self.install(plugin)
        self.assertEqual(out.splitlines(), [
            "Placed ~/.local/bin/agentik-x 1.0.0", "Kept ~/.local/bin/agentik",
            "  link        ~/.local/bin/agentik-old -> agentik-x",
        ])


if __name__ == "__main__":
    unittest.main()
