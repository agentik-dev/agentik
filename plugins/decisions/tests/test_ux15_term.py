"""ux15: verify agentik_term integration across cli, doctor, backlog, rows, and reply."""

import io
import json
import os
import shutil
import tempfile
from unittest import mock

import decisions
from agentik_term import term
from decisions import cli, doctor
from tests.hermetic import SAMPLE, Hermetic


class TtyStream(io.StringIO):
    """Fake TTY stream for Screen rendering assertions."""

    def isatty(self):
        return True


class Ux15TermTest(Hermetic):
    """Verify global flags, three-level help, refusal cards, and doctor exits."""

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp(prefix="decisions-ux15-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def run_cli(self, *argv, tty_out=False, tty_err=False, env=None):
        out = TtyStream() if tty_out else io.StringIO()
        err = TtyStream() if tty_err else io.StringIO()
        patch_env = {"TERM": "xterm-256color"} if env is None else env
        with mock.patch.dict(os.environ, patch_env, clear=True):
            code = decisions.main(list(argv), out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def test_global_spelling_as_a_value_reaches_the_verb(self):
        for verb, other, option, value in [
                ("propose", [], "--title", "--plain"),
                ("reply", ["1"], "--say", "--no-color"),
                ("reject", ["1"], "--reason", "--ascii"),
                ("accept", ["1"], "--source", "--no-input"),
                ("rows", [], "--withdrawn", "--json"),
                ("prefer", ["add", "--source", "s"], "--text", "--color=bad")]:
            with self.subTest(option=option):
                flags, rest = cli._split_global_flags([verb, *other, option, value], {})
                self.assertEqual(flags, term.parse_global_flags([], env={})[0])
                parsed = cli.build_parser().parse_args(rest)
                self.assertEqual(getattr(parsed, option[2:]), value)

    def test_optional_plan_number_does_not_consume_a_global_switch(self):
        for value, expected in (([], None), (["7"], 7)):
            with self.subTest(value=value):
                flags, rest = cli._split_global_flags(["migrate", "--plan", *value, "--ascii"], {})
                self.assertTrue(flags["ascii_mode"])
                self.assertEqual(rest, ["migrate", "--plan", *value])
                self.assertEqual(cli.build_parser().parse_args(rest).plan, expected)

    def test_global_flags_around_a_literal_and_after_terminator(self):
        flags, rest = cli._split_global_flags(
            ["--plain", "new", "--title", "--json", "--stands", "x", "--", "--ascii"], {})
        self.assertTrue(flags["plain"])
        self.assertFalse(flags["ascii_mode"])
        self.assertEqual(rest, ["new", "--title=--json", "--stands", "x", "--", "--ascii"])

    def test_title_does_not_shift_or_write_the_next_word(self):
        ledger = os.path.join(self.tmp, "sample.md")
        shutil.copy(SAMPLE, ledger)
        for option in ("--title", "--tit"):
            with self.subTest(option=option):
                code, _, err = self.run_cli("new", option, "--plain", "Unintended",
                                            "--stands", "Red or blue.", "--choice", "Which?",
                                            "--option", "Red: warm.", "--option", "Blue: cool.",
                                            "--recommend", "Red.", "--ledger", ledger)
                self.assertEqual(code, 2, err)
                self.assertIn("Unintended", err)
                self.assertEqual(os.listdir(self.tmp), ["sample.md"])
                with open(ledger, "rb") as after, open(SAMPLE, "rb") as before:
                    self.assertEqual(after.read(), before.read())

    def test_abbreviated_ledger_and_title_keep_literals(self):
        flags, rest = cli._split_global_flags(
            ["--led", "--color", "new", "--tit", "--plain", "--ascii"], {})
        self.assertTrue(flags["ascii_mode"])
        self.assertFalse(flags["plain"])
        self.assertEqual(rest, ["--led=--color", "new", "--tit=--plain"])

    def test_plain_and_json_refused_with_card(self):
        code, out, err = self.run_cli("doctor", "--plain", "--json", tty_err=True)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("refused", err)
        self.assertIn("--json and --plain", err)
        self.assertIn("\u2502", term.visible(err))
        self.assertIn("\n    agentik decisions --json\n", term.visible(err))

    def test_zero_io_help_version_and_describe(self):
        with mock.patch("decisions.cli.resolve_ledger", side_effect=AssertionError("unexpected locate")):
            for argv in (["--help"], ["help"], ["help", "ledger"], ["help", "records"],
                         ["help", "system"], ["help", "flags"], ["help", "all"],
                         ["show", "--help"], ["--version"], ["version"], ["describe", "--json"]):
                with self.subTest(argv=argv):
                    code, out, err = self.run_cli(*argv)
                    self.assertEqual((code, err), (0, ""), err)
                    self.assertTrue(out.strip(), argv)

    def test_three_level_help_and_unknown_topic(self):
        _, idx_out, _ = self.run_cli("help")
        self.assertIn("groups:", idx_out)
        self.assertIn("help flags", idx_out)
        self.assertIn("help all", idx_out)
        _, grp_out, _ = self.run_cli("help", "ledger")
        self.assertIn("ledger:", grp_out)
        self.assertIn("show", grp_out)
        self.assertIn("render", grp_out)
        _, flg_out, _ = self.run_cli("help", "flags")
        for flag in ("--plain", "--color", "--no-color", "--ascii", "--accessible", "--no-input"):
            self.assertIn(flag, flg_out)
        _, all_out, _ = self.run_cli("help", "all")
        self.assertIn("install-cli:", all_out)
        code, out, err = self.run_cli("help", "nosuchtopic")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("nosuchtopic", err)

    def test_refusal_card_screen_left_rail_and_copy_safe_fix(self):
        code, out, err = self.run_cli("rwos", tty_err=True)
        self.assertEqual((code, out), (2, ""))
        vis = term.visible(err)
        self.assertIn("\u2717 decisions", vis)
        self.assertIn("\u2502", vis)
        self.assertIn("\n    agentik decisions rows --help\n", vis)
        # Zero right-hand border on Screen refusal card
        self.assertFalse(any(ln.rstrip().endswith("\u2502") for ln in vis.splitlines()), vis)
        _, _, err_nc = self.run_cli("rwos", tty_err=True, env={"TERM": "xterm-256color", "NO_COLOR": "1"})
        self.assertEqual(vis, err_nc)

    def test_doctor_flags_visible_equals_no_color_and_ascii(self):
        fake = [("python", "ok", "3.12.7"), ("tool", "warn", "stale"), ("ledger", "unknown", "timeout")]
        with mock.patch.object(doctor, "run_checks", return_value=(fake, "none")):
            code_c, out_c, _ = self.run_cli("doctor", tty_out=True,
                                            env={"TERM": "xterm-256color"})
            code_nc, out_nc, _ = self.run_cli("doctor", "--no-color", tty_out=True,
                                              env={"TERM": "xterm-256color"})
            code_p, out_p, _ = self.run_cli("doctor", "--plain", tty_out=True,
                                            env={"TERM": "xterm-256color"})
            code_a, out_a, _ = self.run_cli("doctor", "--ascii", "--no-color", tty_out=True,
                                            env={"TERM": "xterm-256color"})
            code_fc, out_fc, _ = self.run_cli("doctor", "--color", tty_out=False,
                                              env={"TERM": "xterm-256color"})
            code_j, out_j, _ = self.run_cli("doctor", "--json")
        self.assertEqual((code_c, code_nc, code_p, code_a, code_fc, code_j), (3, 3, 3, 3, 3, 3))
        self.assertEqual(term.visible(out_c), out_nc)
        self.assertNotIn("\x1b", out_p)
        self.assertIn("\x1b", out_fc)
        self.assertIn("  + python", out_a)
        self.assertIn("  ! tool", out_a)
        self.assertIn("  ? ledger", out_a)
        parsed = json.loads(out_j)
        self.assertEqual(parsed["unknown"], 1)

    def test_no_input_refuses_reply_without_yes(self):
        ledger = os.path.join(self.tmp, "DECISIONS.md")
        shutil.copy(SAMPLE, ledger)
        code, out, err = self.run_cli("new", "--title", "Pick a color", "--stands", "Red or blue.",
                                      "--choice", "Which color?", "--option", "Red: warm.",
                                      "--option", "Blue: cool.", "--recommend", "Red.",
                                      "--ledger", ledger)
        self.assertEqual(code, 0, err)
        qnum = out.split(":")[1].split(",")[0].strip()
        code, out, err = self.run_cli("reply", qnum, "--pick", "Red", "--no-input",
                                      "--ledger", ledger)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("--no-input", err)


if __name__ == "__main__":
    import unittest
    unittest.main()
