"""Row qa4-terminal-challenge-hardening, step 1: eg5 R1's checks 2 and 3, ported into the
decisions plugin (`decisions.terminal`). Every lookup is `terminal.HOST`'s, replaced here, so
no test reads this machine's process table, `utmpx` or `/dev/tty`. The processes are made up."""

import io
import os
import tempfile
import unittest
from unittest import mock

from decisions import batchaccept, terminal
from decisions.common import Refusal

DEV = "ttys009"
LOGIN = "/usr/bin/login"
ITERM = "/Applications/iTerm.app/Contents/MacOS/iTerm2"
# the made-up home sits under this module's own temporary folder, removed at its end
_TMP = tempfile.TemporaryDirectory(prefix="qa4-terminal-")
HOME = os.path.join(_TMP.name, "maple")


def tearDownModule():
    _TMP.cleanup()


def host(table, exes, utmp=(), sid=400, user="maple", device=DEV, uid=None):
    """A `terminal.HOST` over the made-up `table` [(pid, ppid, tty, args)] whose executables
    are `exes` {pid: path}."""
    return {"device": lambda term: device, "procs": lambda: None if table is None else list(table),
            "utmp": lambda: list(utmp), "sid": lambda: sid, "user": lambda: user,
            "exe": lambda pid: exes.get(pid), "home": lambda: HOME,
            "uid": lambda pid: (uid or {}).get(pid), "pid": lambda: 401}


# a person's shell: iTerm2 (100) -> login (300) -> zsh (400, the session leader) -> this (401)
PERSON = [(100, 1, "??", ITERM), (300, 100, DEV, "login -fp maple"),
          (400, 300, DEV, "-zsh"), (401, 400, DEV, "python3 -m decisions challenge")]
PERSON_EXES = {100: ITERM, 300: LOGIN, 400: "/bin/zsh", 401: "/usr/bin/python3"}


class Check2(unittest.TestCase):
    """spec 15.11: refused, before any code is made, where an agent is attached."""

    def test_check2_a_person_s_terminal_passes(self):
        self.assertIsNone(terminal.attached(None, host(PERSON, PERSON_EXES)))

    def test_check2_an_agent_on_the_device_refuses(self):
        table = PERSON + [(500, 1, DEV, "claude --resume")]
        exes = {**PERSON_EXES, 500: "/opt/agents/claude/versions/2.1.9"}
        why = terminal.attached(None, host(table, exes))
        self.assertIn("`claude` (pid 500)", why)
        self.assertIn(DEV, why)

    def test_check2_an_agent_hosted_by_node_refuses(self):
        table = PERSON + [(501, 1, DEV, "node /opt/tools/agy --yes")]
        exes = {**PERSON_EXES, 501: "/usr/local/bin/node"}
        self.assertIn("`agy`", terminal.attached(None, host(table, exes)))

    def test_check2_an_agent_on_another_device_passes(self):
        table = PERSON + [(500, 1, "ttys010", "claude")]
        exes = {**PERSON_EXES, 500: "/usr/local/bin/claude"}
        self.assertIsNone(terminal.attached(None, host(table, exes)))

    def test_check2_an_unreadable_executable_refuses(self):
        exes = dict(PERSON_EXES)
        del exes[400]
        self.assertIn("cannot be read", terminal.attached(None, host(PERSON, exes)))

    def test_check2_no_process_table_refuses(self):
        self.assertIn("process table", terminal.attached(None, host(None, PERSON_EXES)))

    def test_check2_no_device_falls_back_to_this_process_s_row(self):
        table = PERSON + [(500, 1, DEV, "claude")]
        exes = {**PERSON_EXES, 500: "/usr/local/bin/claude"}
        self.assertIn("`claude`", terminal.attached(None, host(table, exes, device=None)))


class Check3(unittest.TestCase):
    """The helper's third check: the device is a person's terminal session."""

    def test_check3_a_utmpx_entry_under_login_passes(self):
        utmp = [("maple", DEV, 300)]
        self.assertIsNone(terminal.person_refusal(None, host(PERSON, PERSON_EXES, utmp=utmp)))

    def test_check3_the_session_leader_under_login_passes(self):
        self.assertIsNone(terminal.person_refusal(None, host(PERSON, PERSON_EXES)))

    def test_check3_a_pty_under_launchd_refuses(self):
        # review 3's N1: a double-forked process holds a pty; its leader's parent is pid 1
        table = [(1, 0, "??", "/sbin/launchd"), (700, 1, "ttys044", "python3 holder.py"),
                 (701, 700, "ttys044", "python3 -m decisions challenge")]
        exes = {700: "/usr/bin/python3", 701: "/usr/bin/python3"}
        why = terminal.person_refusal(None, host(table, exes, sid=700, device="ttys044"))
        self.assertIn("not shown to be a user's terminal session", why)
        self.assertIn("process 1", why)

    def test_check3_tmux_refuses(self):
        table = [(800, 1, "??", "tmux new"), (801, 800, "ttys050", "-zsh")]
        exes = {800: "/opt/homebrew/bin/tmux", 801: "/bin/zsh"}
        why = terminal.person_refusal(None, host(table, exes, sid=801, device="ttys050"))
        self.assertIn("`tmux`", why)

    def test_check3_login_started_by_a_script_refuses(self):
        table = [(900, 1, "??", "python3 spawn.py"), (901, 900, "ttys060", "login -f maple"),
                 (902, 901, "ttys060", "-zsh")]
        exes = {900: "/usr/bin/python3", 901: LOGIN, 902: "/bin/zsh"}
        why = terminal.person_refusal(None, host(table, exes, sid=902, device="ttys060"))
        self.assertIsNotNone(why)

    def test_check3_iterm_s_server_under_iterm_passes(self):
        server = HOME + "/Library/Application Support/iTerm2/iTermServer-3.5.0"
        table = [(100, 1, "??", ITERM), (200, 100, "??", "iTermServer-3.5.0"),
                 (300, 200, DEV, "login -fp maple"), (400, 300, DEV, "-zsh")]
        exes = {100: ITERM, 200: server, 300: LOGIN, 400: "/bin/zsh"}
        self.assertIsNone(terminal.person_refusal(None, host(table, exes)))

    def test_check3_check2_comes_first(self):
        table = PERSON + [(500, 1, DEV, "claude")]
        exes = {**PERSON_EXES, 500: "/usr/local/bin/claude"}
        self.assertIn("`claude`", terminal.person_refusal(None, host(table, exes)))


class Closed(io.BytesIO):
    closed_by_test = False

    def close(self):
        self.closed_by_test = True
        super().close()


class DirectRun(unittest.TestCase):
    """The direct run of `accept` and `render --repair` takes checks 1, 2 and 3 (spec 15.11,
    19.1)."""

    def test_direct_the_opened_terminal_is_judged_by_check2_and_closed(self):
        fake = Closed()
        table = PERSON + [(500, 1, DEV, "claude")]
        exes = {**PERSON_EXES, 500: "/usr/local/bin/claude"}
        with mock.patch.dict(terminal.HOST, host(table, exes)), \
                mock.patch("builtins.open", return_value=fake):
            with self.assertRaises(batchaccept.Attached) as caught:
                batchaccept.open_tty()
        self.assertIn("`claude`", str(caught.exception))
        self.assertTrue(fake.closed_by_test)

    def test_direct_a_person_s_terminal_is_returned(self):
        fake = Closed()
        with mock.patch.dict(terminal.HOST, host(PERSON, PERSON_EXES)), \
                mock.patch("builtins.open", return_value=fake):
            self.assertIs(batchaccept.open_tty(), fake)
        self.assertFalse(fake.closed_by_test)

    def test_direct_check3_is_taken_by_the_direct_run(self):
        # spec 19.1 (replaces 15.12): a tmux pane with no agent attached is refused
        table = [(800, 1, "??", "tmux new"), (801, 800, "ttys050", "-zsh"),
                 (802, 801, "ttys050", "python3 -m decisions accept")]
        exes = {800: "/opt/homebrew/bin/tmux", 801: "/bin/zsh", 802: "/usr/bin/python3"}
        fake = Closed()
        with mock.patch.dict(terminal.HOST, host(table, exes, sid=801, device="ttys050")), \
                mock.patch("builtins.open", return_value=fake):
            with self.assertRaises(batchaccept.NotSession):
                batchaccept.open_tty()

    def test_direct_challenge_refuses_an_attached_terminal_before_a_code(self):
        def attached():
            raise batchaccept.Attached("an agent process, `claude` (pid 5), is attached")
        prompts = []
        with mock.patch.dict(batchaccept.HOST, {"env": dict, "ancestors": lambda: ["zsh"],
                                                "tty": attached}):
            with self.assertRaises(Refusal) as caught:
                batchaccept.challenge("accept", "accept: the rule",
                                      lambda code: prompts.append(code) or "")
        said = str(caught.exception)
        self.assertIn("`claude`", said)
        self.assertTrue(said.startswith("accept: the rule"))
        self.assertEqual(prompts, [])


if __name__ == "__main__":
    unittest.main()
