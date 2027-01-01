"""Row mh1b-harness-aliases: the standard-term verbs (design/48 section 1.1).

`quota` runs what `band` runs; `tasks`, `message`, `check-queue` and `batch-merge` hand their
arguments, untouched, to `agentik decisions rows`, `agentik session line`, `agentik session gate`
and `agentik session gate train`. Each test runs under a temporary HOME with a fake `agentik` on a
temporary PATH; nothing reads or writes the live home.
"""

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from agentik_harness import cli as harness_cli
from tests._timing import scaled

LIB = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir, "plugin", "lib"))
SGR_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")

FAKE_AGENTIK = """#!/bin/sh
for a in "$@"; do printf '%s\\n' "$a"; done > "$FAKE_ARGV_FILE"
printf 'fake agentik ran\\n'
exit "${FAKE_EXIT:-0}"
"""

ALIASES = [
    ("tasks", ["decisions", "rows"], "agentik-decisions"),
    ("message", ["session", "line"], "agentik-session"),
    ("check-queue", ["session", "gate"], "agentik-session"),
    ("batch-merge", ["session", "gate", "train"], "agentik-session"),
]


def _env(home, bindir):
    return {
        "HOME": home,
        "PATH": os.pathsep.join([bindir, "/usr/bin", "/bin"]),
        "TERM": "dumb",
        "NO_COLOR": "1",
        "PYTHONPATH": LIB,
        "XDG_CONFIG_HOME": os.path.join(home, ".config"),
        "XDG_STATE_HOME": os.path.join(home, ".local", "state"),
        "XDG_CACHE_HOME": os.path.join(home, ".cache"),
        "FAKE_ARGV_FILE": os.path.join(home, "argv.txt"),
    }


def _write_exe(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.chmod(path, 0o755)


def _run(env, words):
    return subprocess.run(
        [sys.executable, "-m", "agentik_harness.cli_entry"] + list(words),
        env=env, capture_output=True, text=True, timeout=scaled(60),
    )


class TestExecAliases(unittest.TestCase):
    def _fixture(self, tmp, agentik=True, tools=("agentik-decisions", "agentik-session")):
        home = os.path.join(tmp, "home")
        bindir = os.path.join(tmp, "bin")
        os.makedirs(home)
        os.makedirs(bindir)
        if agentik:
            _write_exe(os.path.join(bindir, "agentik"), FAKE_AGENTIK)
        for name in tools:
            _write_exe(os.path.join(bindir, name), "#!/bin/sh\nexit 0\n")
        return _env(home, bindir)

    def _argv(self, env):
        with open(env["FAKE_ARGV_FILE"], encoding="utf-8") as fh:
            return fh.read().splitlines()

    def test_argv_passes_through_untouched(self):
        words = ["--json", "--plain", "a b", "--", "-x", "--help"]
        for verb, target, _ in ALIASES:
            with self.subTest(verb=verb), tempfile.TemporaryDirectory() as tmp:
                env = self._fixture(tmp)
                proc = _run(env, [verb] + words)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(self._argv(env), target + words)
                self.assertIn("fake agentik ran", proc.stdout)

    def test_help_goes_to_the_target(self):
        for verb, target, _ in ALIASES:
            with self.subTest(verb=verb), tempfile.TemporaryDirectory() as tmp:
                env = self._fixture(tmp)
                proc = _run(env, [verb, "--help"])
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(self._argv(env), target + ["--help"])
                proc = _run(env, ["help", verb])
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(self._argv(env), target + ["--help"])

    def test_flag_before_the_verb_is_refused_with_the_moved_line(self):
        # review 1 F1: the repro lines, the harness called directly and through the door
        door = os.path.join(os.path.dirname(os.path.dirname(LIB)), "scripts", "agentik")
        cases = [
            (["--json", "tasks", "x"], "agentik harness tasks --json x"),
            (["--no-color", "tasks", "x"], "agentik harness tasks --no-color x"),
            (["-h", "tasks"], "agentik harness tasks -h"),
            (["--version", "tasks"], "agentik harness tasks --version"),
            (["--plain", "message", "--json"], "agentik harness message --plain --json"),
            (["--help", "message"], "agentik harness message --help"),
        ]
        for words, fix in cases:
            with self.subTest(words=words), tempfile.TemporaryDirectory() as tmp:
                env = self._fixture(tmp)
                runs = [[sys.executable, "-m", "agentik_harness.cli_entry"] + words]
                if os.path.isfile(door):
                    shutil.copy(door, os.path.join(tmp, "bin", "agentik"))
                    _write_exe(os.path.join(tmp, "bin", "agentik-harness"),
                               "#!/bin/sh\nexec %s -m agentik_harness.cli_entry \"$@\"\n"
                               % sys.executable)
                    runs.append([os.path.join(tmp, "bin", "agentik"), "harness"] + words)
                for argv in runs:
                    proc = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=scaled(60))
                    self.assertEqual(proc.returncode, 2, (argv, proc.stdout, proc.stderr))
                    # row hw1 n11: under a `--json` before the verb the refusal is JSON on stdout
                    self.assertIn(fix, proc.stdout if words[0] == "--json" else proc.stderr, argv)
                    self.assertNotIn("not a verb", proc.stdout + proc.stderr)

    def test_target_flags_after_the_verb_are_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = self._fixture(tmp)
            proc = _run(env, ["message", "--json", "--plain", "--no-color"])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(self._argv(env), ["session", "line", "--json", "--plain", "--no-color"])

    def test_exit_code_is_the_targets(self):
        for verb, _, _ in ALIASES:
            with self.subTest(verb=verb), tempfile.TemporaryDirectory() as tmp:
                env = self._fixture(tmp)
                env["FAKE_EXIT"] = "7"
                proc = _run(env, [verb, "x"])
                self.assertEqual(proc.returncode, 7, proc.stderr)

    def test_missing_agentik_is_refused_with_the_install_line(self):
        for verb, _, _ in ALIASES:
            with self.subTest(verb=verb), tempfile.TemporaryDirectory() as tmp:
                env = self._fixture(tmp, agentik=False)
                proc = _run(env, [verb, "x"])
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertFalse(os.path.exists(env["FAKE_ARGV_FILE"]))
                self.assertIn("agentik-harness install-cli", proc.stderr)

    def test_missing_tool_is_refused_with_the_install_line(self):
        for verb, target, tool in ALIASES:
            with self.subTest(verb=verb), tempfile.TemporaryDirectory() as tmp:
                env = self._fixture(tmp, tools=())
                proc = _run(env, [verb, "x"])
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertFalse(os.path.exists(env["FAKE_ARGV_FILE"]))
                self.assertIn("agentik setup %s" % target[0], proc.stderr)
                self.assertIn(tool, proc.stderr)


class TestQuotaIsBand(unittest.TestCase):
    SNAP = {
        "band": {"band": "steady", "bucket": "auto"},
        "host": "claude",
    }

    def test_quota_parses_band_flags(self):
        parser = harness_cli.build_parser()
        flags = ["--repo", "/tmp/x", "--model", "m", "--host", "claude", "--refresh", "--json"]
        a = vars(parser.parse_args(["band"] + flags))
        b = vars(parser.parse_args(["quota"] + flags))
        a.pop("verb")
        b.pop("verb")
        self.assertEqual(a, b)

    def test_quota_runs_cmd_band(self):
        self.assertIs(harness_cli.HARNESS_ONLY_VERBS["quota"], harness_cli.HARNESS_ONLY_VERBS["band"])

    def test_quota_output_and_exit_match_band(self):
        results = []
        with tempfile.TemporaryDirectory() as tmp:
            env = _env(tmp, tmp)
            for verb in ("band", "quota"):
                for extra in ([], ["--json"], ["--bogus"]):
                    calls = []

                    def fake(args, out, err, _calls=calls):
                        _calls.append(sorted(k for k in vars(args) if not k.startswith("_")))
                        out.write("banner\n")
                        return 4

                    out, err = io.StringIO(), io.StringIO()
                    with mock.patch.dict(harness_cli.VERBS, {"band": fake, "quota": fake}):
                        rc = harness_cli.main([verb] + extra, out=out, err=err, env=env)
                    text = SGR_RE.sub("", out.getvalue() + err.getvalue()).replace(verb, "VERB")
                    text = re.sub(r" +", " ", text)  # the card pads to the verb's own width
                    results.append((verb, extra, rc, text, calls))
        band = [r[2:] for r in results if r[0] == "band"]
        quota = [r[2:] for r in results if r[0] == "quota"]
        self.assertEqual(band, quota)
        self.assertEqual(band[0][0], 4)
        self.assertEqual(band[2][0], 2)


class TestHelpNamesTheAliases(unittest.TestCase):
    def test_help_index_lists_each_alias_and_its_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _env(tmp, tmp)
            out, err = io.StringIO(), io.StringIO()
            rc = harness_cli.main(["--help"], out=out, err=err, env=env)
            self.assertEqual(rc, 0, err.getvalue())
            text = SGR_RE.sub("", out.getvalue())
            # a row wraps its words under a long command path: read the screen as one line
            flat = re.sub(r"\s+", " ", text)
            for verb, target in (("quota", "agentik harness band"),
                                 ("tasks", "agentik decisions rows"),
                                 ("message", "agentik session line"),
                                 ("check-queue", "agentik session gate"),
                                 ("batch-merge", "agentik session gate train")):
                hits = re.findall(r"[ /]%s runs %s(?= |$)" % (re.escape(verb), re.escape(target)), flat)
                self.assertEqual(len(hits), 1, (verb, text))

    def test_readme_lists_each_alias(self):
        top = os.path.dirname(LIB.rstrip(os.sep))
        top = os.path.dirname(top)
        for name in ("README.md", os.path.join("design", "readme", "source.md")):
            with open(os.path.join(top, name), encoding="utf-8") as fh:
                text = fh.read()
            for verb, target in (("quota", "band"),
                                 ("tasks", "agentik decisions rows"),
                                 ("message", "agentik session line"),
                                 ("check-queue", "agentik session gate"),
                                 ("batch-merge", "agentik session gate train")):
                rows = [ln for ln in text.splitlines()
                        if ln.startswith("| `%s" % verb) and target in ln]
                self.assertEqual(len(rows), 1, (name, verb))


class TestVersionMoved(unittest.TestCase):
    def test_plugin_json_and_package_agree_above_031(self):
        from agentik_harness import VERSION
        top = os.path.dirname(os.path.dirname(LIB.rstrip(os.sep)))
        with open(os.path.join(top, "plugin", ".claude-plugin", "plugin.json"), encoding="utf-8") as fh:
            declared = json.load(fh)["version"]
        self.assertEqual(declared, VERSION)
        self.assertGreater(tuple(int(p) for p in VERSION.split(".")[:3]), (0, 3, 1))


if __name__ == "__main__":
    unittest.main()
