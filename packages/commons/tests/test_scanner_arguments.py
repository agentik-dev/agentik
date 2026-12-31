"""Invalid scanner arguments must stop before any repository inspection."""
import contextlib
import io
import os
from pathlib import Path
import runpy
import unittest
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


class ScannerArguments(unittest.TestCase):
    def refusal(self, script, args):
        main = runpy.run_path(str(SCRIPTS / script))["main"]
        output, error = io.StringIO(), io.StringIO()
        calls = mock.Mock(side_effect=AssertionError("unexpected repository access"))
        with mock.patch.dict(main.__globals__, private_path=calls, scan=calls, run=calls, git=calls), \
                mock.patch.object(os.path, "isdir", calls), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(error):
            code = main([script, *args])
        calls.assert_not_called()
        self.assertEqual((code, output.getvalue()), (2, ""))
        self.assertIn("usage: " + script, error.getvalue())

    def test_explicit_dot_counts_as_a_repo(self):
        for first, second in ((".", "."), (".", "other"), ("other", ".")):
            with self.subTest(first=first, second=second):
                self.refusal("plugin-version-check", ["--repo", first, "--repo", second])

    def test_hygiene_rejects_ambiguous_inputs(self):
        for option in ("--repo", "--allow", "--commits"):
            with self.subTest(option=option):
                self.refusal("hygiene", [option, "first", option, "second"])

    def test_path_options_need_a_path(self):
        for script, option in (("hygiene", "--repo"), ("hygiene", "--allow"),
                               ("plugin-version-check", "--repo")):
            for value in ("", "--json", "--require-private", "--allow", "--repo", "--commits", "-h", "--help"):
                with self.subTest(script=script, option=option, value=value):
                    self.refusal(script, [option, value])

    def test_hyphenated_relative_paths_remain_literal(self):
        parse = runpy.run_path(str(SCRIPTS / "hygiene"))["parse_args"]
        opts = parse(["--repo", "./-foo", "--allow", "./--json"])
        self.assertEqual((opts["repo"], opts["allow"], opts["json"]), ("./-foo", "./--json", False))
