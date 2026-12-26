"""Row up3-forward-only: no step moves a command to an older version unasked.

R1, R2: `install()` leaves a command install-cli wrote whose version is newer than the tree being
placed, says so in one line with both versions, and returns as done; `force` places anyway. Tool
names are made up and nothing here writes outside its temp folder."""
import os
import re
import shlex
import shutil
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_agentik_install as ai  # noqa: E402

PLAIN = ai.RUNNER.replace("a.install_cli()", 'a.install_cli(sys.argv[sys.argv.index("--prefix")+1] '
                         'if "--prefix" in sys.argv else None)')
FLAGGED = PLAIN.replace("else None)", 'else None, force="--force" in sys.argv[2:], takes_force=True)')
LONG = ("2.0.0-alpha.129", "2.0.0-alpha.104")
WIDTH = 76


def launcher_version(path):
    with open(path) as fh:
        return re.search(r"^VERSION=(.*)$", fh.read(), re.M).group(1)


class ToolTest(ai.Base):
    """R1 for a tool: the canonical module's install-cli, from a made-up plugin."""

    def plugin(self, tool="agentik-x", ver="1.0.0", runner=PLAIN, **old):
        root = ai.Base.plugin(self, tool, ver, **old)
        (root / "lib" / tool).write_text(runner)
        return root

    def place(self, ver, *args, runner=PLAIN):
        root = self.plugin(ver=ver, runner=runner)
        return self.run_tool(root / "bin" / "agentik-x", "install-cli", *args)

    def kept_lines(self, have, want, runner):
        """The output an older tree's install-cli prints over a newer command it leaves."""
        self.assertEqual(self.place(have)[0], 0)
        code, out, err = self.place(want, runner=runner)
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(launcher_version(self.bin()), have)
        return out.splitlines()

    def test_an_older_tree_leaves_a_newer_command_and_says_so(self):
        lines = self.kept_lines("2.0.0", "1.9.0", FLAGGED)
        self.assertEqual(len(lines), 3, lines)
        for word in ("~/.local/bin/agentik-x", "2.0.0", "1.9.0", "newer", "nothing changed"):
            self.assertIn(word, lines[0])
        self.assertEqual(lines[1], "  next")
        source = self.home / ".claude" / "plugins" / "cache" / "agentik" / "x" / "1.9.0" / "bin" / "agentik-x"
        self.assertEqual(lines[2], "    " + shlex.join([str(source), "install-cli", "--force"]))
        self.assertEqual(self.run_tool(self.bin(), "--version")[1], "2.0.0\n")

    def test_a_verb_that_takes_no_force_is_not_told_to_pass_it(self):
        lines = self.kept_lines("2.0.0", "1.9.0", PLAIN)
        self.assertEqual(len(lines), 1, lines)
        for word in ("Kept ~/.local/bin/agentik-x", "2.0.0", "1.9.0", "newer", "nothing changed"):
            self.assertIn(word, lines[0])
        self.assertNotIn("--force", lines[0])
        self.assertNotIn("force", lines[0])

    def test_requested_tree_outside_path_with_a_spaced_prefix(self):
        for runner in (PLAIN, FLAGGED):
            with self.subTest(force=runner == FLAGGED):
                self.setUp()
                prefix = self.home / "tool's $dir"
                args = ("--prefix", str(prefix))
                launcher = prefix / "bin" / "agentik-x"
                self.assertNotIn(str(launcher.parent), self.env["PATH"].split(":"))
                code, out, err = self.place("2.0.0", *args)
                self.assertEqual((code, err), (0, ""))
                self.assertIn('    export PATH=%s:"$PATH"' % shlex.quote(str(launcher.parent)), out)
                before = launcher.read_bytes()
                requested = self.plugin(ver="1.9.0", runner=runner) / "bin" / "agentik-x"
                code, out, err = self.run_tool(requested, "install-cli", *args)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(launcher.read_bytes(), before)
                self.assertEqual(self.run_tool(launcher, "--version"), (0, "2.0.0\n", ""))
                lines = out.splitlines()
                self.assertIn("2.0.0, newer than bundled 1.9.0", lines[0])
                if runner == PLAIN:
                    self.assertNotIn("force", out)
                    self.assertEqual(len(lines), 1)
                    continue
                command = lines[-1].strip()
                self.assertEqual(command, shlex.join([str(requested), "install-cli", "--force", *args]))
                code, out, err = self.run_tool("/bin/sh", "-c", command)
                self.assertEqual((code, err), (0, ""))
                self.assertNotEqual(launcher.read_bytes(), before)
                self.assertEqual(launcher_version(launcher), "1.9.0")
                self.assertEqual(self.run_tool(launcher, "--version"), (0, "1.9.0\n", ""))

    def test_the_kept_line_holds_the_width_with_long_versions(self):
        for n, runner in enumerate((PLAIN, FLAGGED)):
            with self.subTest(form=("plain", "flagged")[n]):
                if n:
                    shutil.rmtree(self.home)
                    self.home.mkdir()
                line = self.kept_lines(LONG[0], LONG[1], runner)[0]
                values = ("~/.local/bin/agentik-x",) + LONG
                self.assertEqual([line.count(v) for v in values], [1, 1, 1], line)
                bare = line
                for v in values:
                    bare = bare.replace(v, "")
                self.assertLessEqual(len(bare), WIDTH, line)

    def test_a_newer_command_whose_runner_cannot_be_read_is_placed(self):
        self.assertEqual(self.place("2.0.0")[0], 0)
        runner = self.share() / self.trees()[0] / "agentik-x"
        os.chmod(runner, 0)
        self.addCleanup(lambda: runner.exists() and os.chmod(runner, 0o644))
        self.assertEqual(self.run_tool(self.bin(), "--version")[0], 3)
        code, out, err = self.place("1.9.0")
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(launcher_version(self.bin()), "1.9.0")
        self.assertEqual(self.run_tool(self.bin(), "--version")[1], "1.9.0\n")

    def test_force_places_the_older_tree(self):
        self.assertEqual(self.place("2.0.0")[0], 0)
        code, out, err = self.place("1.9.0", "--force", runner=FLAGGED)
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(launcher_version(self.bin()), "1.9.0")
        self.assertIn("Placed ~/.local/bin/agentik-x 1.9.0", out)

    def test_an_older_command_is_placed_as_at_the_pin(self):
        self.assertEqual(self.place("1.0.0")[0], 0)
        code, out, err = self.place("1.9.0")
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(launcher_version(self.bin()), "1.9.0")
        self.assertIn("Placed ~/.local/bin/agentik-x 1.9.0", out)

    def test_an_equal_command_is_placed_as_at_the_pin(self):
        self.assertEqual(self.place("1.9.0")[0], 0)
        os.unlink(self.bin())
        root = self.home / ".claude" / "plugins" / "cache" / "agentik" / "x" / "1.9.0"
        code, out, err = self.run_tool(root / "bin" / "agentik-x", "install-cli")
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("Placed ~/.local/bin/agentik-x 1.9.0", out)

    def test_a_newer_command_whose_code_is_gone_is_placed(self):
        self.assertEqual(self.place("2.0.0")[0], 0)
        for tree in self.trees():
            shutil.rmtree(self.share() / tree)
        code, out, err = self.place("1.9.0")
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(launcher_version(self.bin()), "1.9.0")

    def test_a_command_install_cli_did_not_write_is_placed_as_at_the_pin(self):
        self.bin().parent.mkdir(parents=True)
        self.bin().write_text("#!/bin/sh\nVERSION=9.9.9\nexit 0\n")
        code, out, err = self.place("1.9.0")
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(launcher_version(self.bin()), "1.9.0")

    def test_the_dry_run_says_it_leaves_it(self):
        self.assertEqual(self.place("2.0.0")[0], 0)
        mod = ai.load_module()
        root = self.plugin(ver="1.9.0")
        lib = str(root / "lib")
        self.addCleanup(setattr, mod, "_lib", mod._lib)
        mod._lib = lambda: lib
        done = mod.install(None, self.env, dry_run=True)
        self.assertEqual((done["kept"], done["version"]), ("2.0.0", "1.9.0"))
        self.assertEqual(launcher_version(self.bin()), "2.0.0")


if __name__ == "__main__":
    unittest.main()
