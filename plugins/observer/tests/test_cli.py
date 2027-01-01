"""The command line: --version, each verb's --help, no stub left, and doctor."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from observer import __version__, cli
from observer.agentik_term import term
from tests._timing import scaled

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCTOR_KEYS = {"version", "ok", "session", "relay", "harness", "observer", "agents", "config"}


def call(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(list(argv))
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
    return code, out.getvalue(), err.getvalue()


class TestSurface(unittest.TestCase):
    def test_version(self):
        code, out, _err = call("--version")
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "agentik-observer 0.11.3")

    def test_version_from_the_module(self):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        done = subprocess.run([sys.executable, "-m", "observer", "--version"], cwd=ROOT,
                              capture_output=True, text=True, env=env, timeout=scaled(30))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip(), "agentik-observer 0.11.3")

    def test_each_verb_has_help(self):
        for verb in cli.VERBS:
            with self.subTest(verb=verb):
                code, out, _err = call(verb, "--help")
                self.assertEqual(code, 0)
                self.assertIn("usage: agentik-observer " + verb, out)

    def test_the_options_the_design_gives(self):
        for verb, flag in (("status", "--json"), ("status", "--all"), ("status", "--collapsed"),
                           ("report", "--peek"), ("report", "--since"), ("report", "--json"),
                           ("watch", "--every"), ("watch", "--collapsed"),
                           ("findings", "--json"), ("findings", "--since"), ("doctor", "--json"),
                           ("status", "--ps"), ("status", "--now"), ("report", "--ps"), ("report", "--now"),
                           ("watch", "--ticks"), ("watch", "--ps"), ("watch", "--now")):
            with self.subTest(verb=verb, flag=flag):
                _code, out, _err = call(verb, "--help")
                self.assertIn(flag, out)

    def test_no_verb_is_a_stub(self):
        self.assertFalse(hasattr(cli, "STUB"))
        with open(os.path.join(ROOT, "observer", "cli.py"), encoding="utf-8") as fh:
            self.assertNotIn("not in this slice", fh.read())
        _code, out, _err = call("watch", "--help")
        self.assertIn("test hook: stop after N reads", out)

    def test_no_verb_is_usage(self):
        code, _out, err = call()
        self.assertEqual(code, 2)
        self.assertIn("usage:", err)

    def test_plain_and_json_together_refuses_with_exit_2_card(self):
        code, out, err = call("--plain", "--json", "status")
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("usage", err)
        self.assertIn("--json and --plain", err)

    def test_help_and_version_perform_zero_io(self):
        with mock.patch.object(cli.roots, "session_root", side_effect=AssertionError("unexpected root probe")):
            for argv in (("--version",), ("version",), ("--help",), ("help",), ("help", "flags"),
                         ("help", "status"), ("status", "--help")):
                code, out, err = call(*argv)
                self.assertEqual(code, 0, (argv, err))
                self.assertTrue(out.strip(), argv)

    def test_bad_flag_emits_refusal_card_with_left_rail_on_tty(self):
        class TtyErr(io.StringIO):
            def isatty(self):
                return True

        out, err = io.StringIO(), TtyErr()
        with mock.patch.dict(os.environ, {"TERM": "xterm-256color"}, clear=False), \
                mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
            os.environ.pop("NO_COLOR", None)
            code = cli.main(["status", "--bogus-flag"])
        self.assertEqual(code, 2)
        text = err.getvalue()
        self.assertIn("\u2502", text)
        self.assertIn("    agentik-observer status --help", text)
        plain_text = term.visible(text)
        self.assertTrue(all(not line.endswith("\u2502") for line in plain_text.splitlines()))


class TestDoctor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.session = os.path.join(self.tmp.name, "session")
        self.relay = os.path.join(self.tmp.name, "relay")
        self.harness = os.path.join(self.tmp.name, "harness")
        self.observer = os.path.join(self.tmp.name, "observer")
        env = mock.patch.dict(os.environ, {
            "AGENTIK_SESSION_STATE": self.session,
            "AGENTIK_RELAY_STATE": self.relay,
            "AGENTIK_HARNESS_STATE": self.harness,
            "AGENTIK_OBSERVER_STATE": self.observer,
            "XDG_CONFIG_HOME": os.path.join(self.tmp.name, "config"),
            "HOME": self.tmp.name,
        })
        env.start()
        self.addCleanup(env.stop)

    def fixture(self):
        os.makedirs(os.path.join(self.session, "sessions", "x"))
        os.makedirs(os.path.join(self.relay, "nights", "2026-10-16-1"))

    def test_exits_0_with_a_readable_session_root(self):
        self.fixture()
        code, out, err = call("doctor")
        self.assertEqual(code, 0, err)
        self.assertIn("readable, 1 sessions", out)
        self.assertIn("readable, 1 nights", out)
        self.assertIn("doctor: ok", out)
        self.assertIn("~%ssession" % os.sep, out)

    def test_exits_3_when_session_and_harness_roots_absent(self):
        code, out, err = call("doctor")
        self.assertEqual(code, 3)
        self.assertIn("absent", out)
        self.assertIn("?", out)
        self.assertIn("not readable", err)

    def test_unknown_doctor_check_paints_violet_token_unknown_on_tty(self):
        class TtyBuf(io.StringIO):
            def isatty(self):
                return True

        out, err = TtyBuf(), TtyBuf()
        with mock.patch.dict(os.environ, {"TERM": "xterm-256color", "COLORTERM": ""}), \
                mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
            os.environ.pop("NO_COLOR", None)
            code = cli.main(["doctor"])
        self.assertEqual(code, 3)
        self.assertIn(term.PALETTES[term.Color256][term.TokenUnknown] + "?", out.getvalue())

    def test_unreadable_existing_session_root_exits_1_fail(self):
        os.makedirs(self.session)
        with mock.patch.object(cli, "_readable", side_effect=lambda p: False if p in (self.session, self.harness) else True):
            code, out, err = call("doctor")
        self.assertEqual(code, 1)
        self.assertIn("not readable", err)
        self.assertIn("unreadable", out)

    def test_doctor_probes_the_agents_override_without_creating_it(self):
        self.fixture()
        target = os.path.join(self.tmp.name, "alternate")
        for present in (False, True):
            with self.subTest(present=present):
                if present:
                    os.mkdir(target)
                code, out, err = call("doctor", "--agents-root", target, "--json")
                self.assertEqual(code, 0, err)
                self.assertEqual(json.loads(out)["agents"]["root"], {
                    "path": target, "found_by": "arg", "exists": present, "readable": present,
                })
                self.assertEqual(os.path.exists(target), present)
        self.assertIn("alternate", call("doctor", "--agents-root", target)[1])

    def test_json_is_valid_with_the_keys_printed(self):
        self.fixture()
        code, out, _err = call("doctor", "--json")
        self.assertEqual(code, 0)
        facts = json.loads(out)
        self.assertEqual(set(facts), DOCTOR_KEYS)
        self.assertEqual(facts["version"], __version__)
        self.assertTrue(facts["ok"])
        self.assertEqual(facts["session"]["sessions"], 1)
        self.assertEqual(facts["relay"]["nights"], 1)
        self.assertFalse(facts["harness"]["exists"])
        self.assertEqual(facts["harness"]["sessions"], 0)
        self.assertEqual(facts["session"]["path"], self.session)
        self.assertNotIn("~", out)
        self.assertIn("on_path", facts["agents"])
        self.assertFalse(facts["observer"]["exists"])
        self.assertTrue(facts["observer"]["writable"])

    def test_json_without_a_root_exits_3(self):
        code, out, _err = call("doctor", "--json")
        self.assertEqual(code, 3)
        self.assertFalse(json.loads(out)["ok"])

    def test_doctor_harness_present_and_optional(self):
        os.makedirs(os.path.join(self.harness, "sessions", "11111111-2222-4333-8444-555555555555"))
        code, out, err = call("doctor")
        self.assertEqual(code, 0, err)
        self.assertIn("harness", out)
        self.assertIn("readable, 1 sessions", out)
        self.assertIn("doctor: ok", out)
        code, out, _err = call("doctor", "--json")
        self.assertEqual(code, 0)
        facts = json.loads(out)
        self.assertTrue(facts["ok"])
        self.assertTrue(facts["harness"]["readable"])
        self.assertEqual(facts["harness"]["sessions"], 1)

    def test_doctor_writes_nothing(self):
        self.fixture()
        before = sorted(os.walk(self.tmp.name))
        call("doctor")
        call("doctor", "--json")
        self.assertEqual(sorted(os.walk(self.tmp.name)), before)
        self.assertFalse(os.path.exists(self.observer))


if __name__ == "__main__":
    unittest.main()
