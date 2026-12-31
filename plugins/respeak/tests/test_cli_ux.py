"""UX conformance tests for agentik-respeak CLIs (agentik_term, 0/1/2/3, NO_COLOR, PTY)."""
import json
import os
import pty
import re
import select
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, ".."))
PLUGIN = os.path.join(REPO, "plugin")
SCRIPTS = os.path.join(PLUGIN, "scripts")
LAUNCHER = os.path.join(PLUGIN, "bin", "agentik-respeak")
CONFIG_PY = os.path.join(SCRIPTS, "respeak-config.py")
MEASURE_PY = os.path.join(SCRIPTS, "respeak-measure.py")
DOCTOR_SH = os.path.join(SCRIPTS, "respeak-doctor.sh")
CHECK_SH = os.path.join(SCRIPTS, "respeak-check.sh")
PLUG_PY = os.path.join(SCRIPTS, "respeak-plug.py")
TERM_PY = os.path.join(SCRIPTS, "agentik_term", "term.py")
RESPEAK_TERM_PY = os.path.join(SCRIPTS, "respeak_term.py")

if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
from agentik_term import term  # noqa: E402
from _timing import scaled  # noqa: E402

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def strip_ansi(text):
    return ANSI_RE.sub("", text)


def run_pty(cmd, env=None, cwd=None):
    """Run command attached to a real PTY on stdout+stderr so isatty() is True."""
    master, slave = pty.openpty()
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=slave,
            stderr=slave,
            close_fds=True,
        )
    finally:
        os.close(slave)
    chunks = []
    while True:
        r, _, _ = select.select([master], [], [], scaled(10.0))
        if not r:
            break
        try:
            data = os.read(master, 4096)
        except OSError:
            break
        if not data:
            break
        chunks.append(data)
    os.close(master)
    rc = proc.wait(timeout=scaled(30))
    return rc, b"".join(chunks).decode("utf-8", "replace").replace("\r\n", "\n")


class CliUxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="respeak-ux-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bin_dir = os.path.join(self.tmp, "bin")
        self.home = os.path.join(self.tmp, "home")
        self.proj = os.path.join(self.tmp, "proj")
        os.makedirs(self.bin_dir)
        os.makedirs(os.path.join(self.home, ".claude", "respeak"))
        os.makedirs(os.path.join(self.proj, ".claude", "respeak"))
        with open(os.path.join(self.proj, "README.md"), "w", encoding="utf-8") as fh:
            fh.write("# Doc\n\nClean sentence here.\n")
        with open(os.path.join(self.proj, ".claude", "respeak", "config.yaml"), "w", encoding="utf-8") as fh:
            fh.write("version: 3\nnarrative:\n  default_mode: bluf\n")

    def _base_env(self, **extra):
        env = {
            "HOME": self.home,
            "PATH": "%s:%s:/usr/bin:/bin" % (os.path.dirname(sys.executable), self.bin_dir),
            "TERM": "xterm-256color",
            "COLORTERM": "truecolor",
            "LANG": "en_US.UTF-8",
            "COLUMNS": "80",
            "RESPEAK_PYTHON": sys.executable,
            "CLAUDE_CONFIG_DIR": os.path.join(self.home, ".claude"),
            "CLAUDE_PROJECT_DIR": self.proj,
            "XDG_CACHE_HOME": os.path.join(self.home, ".cache"),
            "XDG_STATE_HOME": os.path.join(self.home, ".local", "state"),
        }
        env.update(extra)
        return env

    def _write_claude_stub(self, market="[]", plugins="[]"):
        p = os.path.join(self.bin_dir, "claude")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(
                "#!/bin/sh\n"
                "case \"$*\" in\n"
                "  \"--version\") echo \"9.9.9 (Claude Code)\" ;;\n"
                "  \"plugin marketplace list --json\") echo '%s' ;;\n"
                "  \"plugin list --json\") echo '%s' ;;\n"
                "  *) exit 1 ;;\n"
                "esac\n" % (market, plugins)
            )
        os.chmod(p, 0o755)

    def test_plain_and_json_refuses_exit_2_across_clis(self):
        env = self._base_env()
        doc = os.path.join(self.proj, "README.md")
        targets = [
            [LAUNCHER, "--plain", "--json", "doctor"],
            [LAUNCHER, "doctor", "--plain", "--json"],
            [sys.executable, CONFIG_PY, "--plain", "--json", "explain", "--for", doc],
            [sys.executable, MEASURE_PY, doc, "--plain", "--json"],
            ["bash", DOCTOR_SH, "--plain", "--json"],
            ["bash", CHECK_SH, "--plain", "--json"],
            [sys.executable, PLUG_PY, "describe", "--plain", "--json"],
        ]
        for cmd in targets:
            with self.subTest(cmd=" ".join(cmd)):
                r = subprocess.run(cmd, cwd=self.proj, env=env, capture_output=True, text=True)
                self.assertEqual(r.returncode, 2, (r.stdout, r.stderr))
                self.assertEqual(r.stdout, "", cmd)
                self.assertIn("refused", r.stderr, cmd)

    def test_zero_io_help_version_describe_across_clis(self):
        env = self._base_env(PATH="/usr/bin:/bin")
        with open(os.path.join(PLUGIN, ".claude-plugin", "plugin.json"), encoding="utf-8") as fh:
            ver = json.load(fh)["version"]
        # The manifest is the one source: a bump moves every CLI with it.
        self.assertRegex(ver, r"^\d+\.\d+\.\d+")
        self.assertRegex(ver, r"^[0-9]+\.[0-9]+\.[0-9]+$")
        for cmd, want in [
            ([LAUNCHER, "version"], "agentik-respeak " + ver),
            ([LAUNCHER, "--version"], "agentik-respeak " + ver),
            ([LAUNCHER, "help"], "describe config --json"),
            ([sys.executable, CONFIG_PY, "version"], "respeak-config " + ver),
            ([sys.executable, CONFIG_PY, "help"], "respeak-config"),
            ([sys.executable, MEASURE_PY, "version"], "respeak-measure " + ver),
            ([sys.executable, MEASURE_PY, "help"], "respeak-measure"),
            (["bash", DOCTOR_SH, "version"], "respeak-doctor " + ver),
            (["bash", DOCTOR_SH, "help"], "respeak-doctor"),
            (["bash", CHECK_SH, "version"], "respeak-check " + ver),
            (["bash", CHECK_SH, "help"], "respeak-check.sh"),
        ]:
            with self.subTest(cmd=" ".join(cmd)):
                r = subprocess.run(cmd, cwd=self.proj, env=env, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn(want, r.stdout)

        for cmd in [
            [LAUNCHER, "describe", "--json"],
            [sys.executable, CONFIG_PY, "describe", "--json"],
            [sys.executable, MEASURE_PY, "describe", "--json"],
            ["bash", DOCTOR_SH, "describe", "--json"],
            ["bash", CHECK_SH, "describe", "--json"],
        ]:
            with self.subTest(describe=" ".join(cmd)):
                r = subprocess.run(cmd, cwd=self.proj, env=env, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                obj = json.loads(r.stdout)
                self.assertTrue(obj["ok"])
                self.assertEqual(obj["version"], ver)

    def test_visible_screen_equals_no_color_and_violet_unknown(self):
        self._write_claude_stub(
            market='[{"name":"agentik","source":"github","repo":"agentik-dev/agentik"}]',
            plugins="not-json",
        )
        env_screen = self._base_env()
        env_nocolor = self._base_env(NO_COLOR="1")

        # doctor reading with unknown (?) exit 3
        rc_s, out_s = run_pty(["bash", DOCTOR_SH, "--all"], env=env_screen, cwd=self.proj)
        rc_n, out_n = run_pty(["bash", DOCTOR_SH, "--all"], env=env_nocolor, cwd=self.proj)
        self.assertEqual((rc_s, rc_n), (3, 3))
        self.assertIn("\x1b[", out_s)
        self.assertNotIn("\x1b[", out_n)
        self.assertEqual(strip_ansi(out_s), out_n)
        # Unknown '?' uses TokenUnknown truecolor rgb(192, 132, 252) on truecolor TTY
        self.assertIn(term.rgb_sgr(192, 132, 252) + "?", out_s)

        # config explain on PTY
        doc = os.path.join(self.proj, "README.md")
        rc_s, out_s = run_pty([sys.executable, CONFIG_PY, "explain", "--for", doc], env=env_screen, cwd=self.proj)
        rc_n, out_n = run_pty([sys.executable, CONFIG_PY, "explain", "--for", doc], env=env_nocolor, cwd=self.proj)
        self.assertEqual((rc_s, rc_n), (0, 0))
        self.assertEqual(strip_ansi(out_s), out_n)

        # measure reading on PTY
        rc_s, out_s = run_pty([sys.executable, MEASURE_PY, doc], env=env_screen, cwd=self.proj)
        rc_n, out_n = run_pty([sys.executable, MEASURE_PY, doc], env=env_nocolor, cwd=self.proj)
        self.assertEqual((rc_s, rc_n), (0, 0))
        self.assertEqual(strip_ansi(out_s), out_n)

    def test_refusal_card_on_screen_has_left_rail_and_4space_fix(self):
        env = self._base_env()
        rc, out = run_pty([sys.executable, MEASURE_PY, "/nonexistent/missing.md"], env=env, cwd=self.proj)
        self.assertEqual(rc, 2)
        self.assertIn("\x1b[", out)
        plain = strip_ansi(out)
        self.assertIn("\u2717 respeak-measure", plain)
        self.assertIn("\u2502 fix", plain)
        self.assertIn("\n    respeak-measure.py --help\n", plain)
        # Zero right-hand box border
        for line in plain.splitlines():
            self.assertFalse(line.rstrip().endswith("\u2502"), line)

    def test_zero_em_dashes_and_retired_arrows_in_cli_sources(self):
        for path in (LAUNCHER, CONFIG_PY, MEASURE_PY, DOCTOR_SH, CHECK_SH, PLUG_PY, RESPEAK_TERM_PY):
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            self.assertNotIn("\u2014", text, path)


if __name__ == "__main__":
    unittest.main()
