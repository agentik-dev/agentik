"""Exercise test setup in isolation. No fixture body or real cleanup can run."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = [ROOT / "plugins/respeak/tests" / ("test_%s.sh" % name)
           for name in ("bounded", "check", "doctor", "install", "readme_fresh", "render")]
SCRIPTS += [ROOT / "docs/scripts" / name for name in ("test-git-env", "test-makefile")]


AGENTS = ROOT / "plugins/agents/tests"
DISPATCH = AGENTS / "test-dispatch.sh"
SCRIPTS += [DISPATCH, AGENTS / "test-rig.sh", AGENTS / "test-readme.sh"]


class ScratchCleanup(unittest.TestCase):
    def run_setup(self, script, create):
        # Stop after trap registration even if a broken script accepts bad output.
        lines = script.read_text().splitlines()
        traps = (i for i, line in enumerate(lines)
                 if line.startswith("trap ") and "' EXIT" in line)
        end = next(traps)
        if script == DISPATCH:
            end = next(traps)
        setup = "\n".join(lines[:end + 1])
        doubles = """
rm() { echo "cleanup $*"; }
pkill() { :; }
kill() { :; }
perl() { :; }
mktemp() { echo called >&2; %s; }
""" % create
        with tempfile.TemporaryDirectory(prefix="scratch test ") as folder:
            # Running a file also defines BASH_SOURCE for the rig fixture.
            probe = Path(folder) / "setup.sh"
            probe.write_text(doubles + setup + "\necho ready\n")
            return subprocess.run(
                ["/bin/bash", str(probe)],
                env={"PATH": "/usr/bin:/bin", "TMPDIR": folder, "HOME": folder},
                cwd=folder, capture_output=True, text=True, timeout=10)

    def assert_refused(self, create):
        for script in SCRIPTS:
            with self.subTest(script=script.name):
                result = self.run_setup(script, create)
                self.assertIn("called", result.stderr.splitlines())
                self.assertEqual(result.returncode, 2 if script.parent == AGENTS else 1,
                                 result.stderr)
                self.assertEqual(result.stdout, "")

    def test_failed_creation(self):
        self.assert_refused("return 1")

    def test_failed_creation_with_output(self):
        self.assert_refused('command mktemp "$@" && return 1')

    def test_empty_result(self):
        self.assert_refused("return 0")

    def test_current_folder(self):
        self.assert_refused("pwd -P")

    def test_missing_directory(self):
        self.assert_refused('echo "$(pwd -P)/agentik.1234567890"')

    def test_link_to_directory(self):
        self.assert_refused('ln -s . agentik.1234567890 && echo "$(pwd -P)/agentik.1234567890"')

    def test_dispatch_second_failure_cleans_only_the_first_directory(self):
        for second in ("return 1", "return 0", "pwd -P", 'echo "$D"', 'command mktemp "$@" && return 1'):
            with self.subTest(second=second):
                create = 'if [[ -z ${D:-} ]]; then command mktemp "$@"; else %s; fi' % second
                result = self.run_setup(DISPATCH, create)
                self.assertEqual(result.stderr.splitlines().count("called"), 2)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout.count("/agentik."), 1)
                self.assertRegex(result.stdout, r"^cleanup -rf [^\n]*/agentik\.\w{10}\n$")

    def test_cleanup_only_after_success(self):
        for script in SCRIPTS:
            with self.subTest(script=script.name):
                result = self.run_setup(script, 'command mktemp "$@"')
                self.assertEqual(result.returncode, 0, result.stderr)
                count = 2 if script == DISPATCH else 1
                self.assertEqual(result.stdout.count("/agentik."), count)
                self.assertRegex(result.stdout, r"^ready\ncleanup -rf .*/agentik\.\w{10}\n$")


if __name__ == "__main__":
    unittest.main()
