"""scripts/voice (packet ak1a R5, hq design/45): the sidecar holds lib/agentik_term/messages.md
as last checked, and the check is red on a one-word change until the scanner passes again. The
scanner here is a fake under RESPEAK_ROOT or a temp CLAUDE_CONFIG_DIR; nothing is written
outside a temp folder."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "voice"
CATALOGUE = ROOT / "lib" / "agentik_term" / "messages.md"
SIDECAR = ROOT / "design" / "voice" / "checked.sha256"
FAKE = ("import sys\nfrom pathlib import Path\n"
        "Path(sys.argv[0] + '.args').write_text(' '.join(sys.argv[1:]))\nsys.exit(%d)\n")


class VoiceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.cat = os.path.join(self.tmp, "messages.md")
        shutil.copy(CATALOGUE, self.cat)
        self.side = os.path.join(self.tmp, "checked.sha256")

    def voice(self, *args, **env):
        base = {"HOME": self.tmp, "PATH": "/usr/bin:/bin"}
        base.update(env)
        p = subprocess.run([sys.executable, str(SCRIPT), "--catalogue", self.cat,
                            "--sidecar", self.side, *args],
                           capture_output=True, text=True, env=base, timeout=60)
        return p.returncode, p.stdout, p.stderr

    def fake(self, code):
        root = os.path.join(self.tmp, "scanner")
        os.makedirs(os.path.join(root, "scripts"), exist_ok=True)
        path = os.path.join(root, "scripts", "respeak-measure.py")
        with open(path, "w") as fh:
            fh.write(FAKE % code)
        return root, path

    def write_installed(self, claude_dir, plugins):
        manifest = os.path.join(claude_dir, "plugins", "installed_plugins.json")
        os.makedirs(os.path.dirname(manifest), exist_ok=True)
        with open(manifest, "w") as fh:
            json.dump({"plugins": plugins}, fh)

    def scanner_in(self, root):
        d = os.path.join(root, "scripts")
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "respeak-measure.py")
        with open(path, "w") as fh:
            fh.write(FAKE % 0)
        return path

    def test_the_committed_sidecar_holds_the_catalogue(self):
        p = subprocess.run([sys.executable, str(SCRIPT), "--check"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(SIDECAR.read_text().endswith("  lib/agentik_term/messages.md\n"))

    def test_help_is_success_on_stdout(self):
        for flag in ("--help", "-h"):
            with self.subTest(flag=flag):
                p = subprocess.run([sys.executable, str(SCRIPT), flag], capture_output=True, text=True)
                self.assertEqual((p.returncode, p.stderr), (0, ""))
                self.assertIn("usage: voice", p.stdout)

    def test_missing_catalogue_refuses_cleanly(self):
        code, out, err = self.voice("--catalogue", self.cat + ".missing", "--check")
        self.assertEqual((code, out), (2, ""))
        self.assertIn(".missing", err)
        self.assertNotIn("Traceback", err)

    def test_drift_while_scanning_does_not_stamp_unchecked_bytes(self):
        root, path = self.fake(0)
        Path(path).write_text("import sys\nfrom pathlib import Path\nPath(sys.argv[1]).write_text('new')\n")
        Path(self.side).write_text("previous")
        code, _, err = self.voice(RESPEAK_ROOT=root)
        self.assertEqual(code, 1, err)
        self.assertEqual(Path(self.side).read_text(), "previous")

    def test_failed_replace_leaves_no_staging_file(self):
        root, _ = self.fake(0)
        # Keep sidecar staging separate from caches created under the test HOME.
        output = Path(self.tmp) / "output"
        output.mkdir()
        self.side = str(output / "checked.sha256")
        Path(self.side).mkdir()
        before = set(output.iterdir())
        code, _, err = self.voice(RESPEAK_ROOT=root)
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)
        self.assertEqual(set(output.iterdir()), before)

    def test_a7_one_word_turns_the_check_red_until_voice_runs(self):
        root, path = self.fake(0)
        self.assertEqual(self.voice("--check")[0], 1)  # no sidecar yet
        self.assertEqual(self.voice(RESPEAK_ROOT=root)[0], 0)
        self.assertIn("--fail-on warn", Path(path + ".args").read_text())
        self.assertIn("--config", Path(path + ".args").read_text())
        self.assertEqual(self.voice("--check")[0], 0)
        with open(self.cat, "a") as fh:
            fh.write("- `x.y`: one more word\n")
        code, out, err = self.voice("--check")
        self.assertEqual(code, 1)
        self.assertIn("make voice", err)
        self.assertEqual(self.voice(RESPEAK_ROOT=root)[0], 0)
        self.assertEqual(self.voice("--check")[0], 0)

    def test_a_failing_scanner_writes_nothing(self):
        root, _ = self.fake(1)
        self.assertEqual(self.voice(RESPEAK_ROOT=root)[0], 1)
        self.assertFalse(os.path.exists(self.side))

    def test_no_scanner_exits_two_and_writes_nothing(self):
        code, out, err = self.voice(CLAUDE_CONFIG_DIR=os.path.join(self.tmp, "none"))
        self.assertEqual(code, 2)
        self.assertFalse(os.path.exists(self.side))
        self.assertEqual(self.voice(RESPEAK_ROOT=os.path.join(self.tmp, "none"))[0], 2)

    def test_installed_respeak_plugin_gives_its_scanner(self):
        claude = os.path.join(self.tmp, "claude-one")
        inst = os.path.join(self.tmp, "respeak-inst")
        path = self.scanner_in(inst)
        self.write_installed(claude, {"respeak@agentik": [{"installPath": inst}]})
        code, out, err = self.voice(CLAUDE_CONFIG_DIR=claude)
        self.assertEqual(code, 0, err)
        self.assertTrue(os.path.exists(path + ".args"))

    def test_two_installed_or_bad_install_path_exit_two(self):
        claude = os.path.join(self.tmp, "claude-two")
        a, b = os.path.join(self.tmp, "ra"), os.path.join(self.tmp, "rb")
        self.scanner_in(a)
        self.scanner_in(b)
        self.write_installed(claude, {"respeak@agentik": [{"installPath": a}],
                                      "respeak@fork": [{"installPath": b}]})
        code, out, err = self.voice(CLAUDE_CONFIG_DIR=claude)
        self.assertEqual(code, 2)
        self.assertIn("undecided", err)
        self.assertFalse(os.path.exists(self.side))
        for odd in (None, 5):
            c = os.path.join(self.tmp, "claude-odd-%s" % odd)
            entry = {} if odd is None else {"installPath": odd}
            self.write_installed(c, {"respeak@agentik": [entry]})
            code, out, err = self.voice(CLAUDE_CONFIG_DIR=c)
            self.assertEqual(code, 2, err)
            self.assertIn("no scanner", err)
            self.assertNotIn("Traceback", err)
            self.assertFalse(os.path.exists(self.side))


if __name__ == "__main__":
    unittest.main()
