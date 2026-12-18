"""Row qa4-terminal-challenge-hardening, the cold read's findings F2, F5 to F9 and F11: the edges
of checks 2 and 3 (`decisions.terminal`) no earlier test reached. Every lookup is a made-up
`terminal.HOST`, as in `test_qa4_terminal_checks`, except F8's, which drives the device's
name through a stub of `os.ttyname`. The processes are made up."""

import os
import unittest
from unittest import mock

from decisions import terminal
from tests.test_qa4_terminal_checks import (DEV, HOME, ITERM, LOGIN, PERSON, PERSON_EXES,
                                            host)

SSHD = "/usr/sbin/sshd"
SSHD_SESSION = "/usr/libexec/sshd-session"


class Term:
    """An open terminal's stand-in: a descriptor number and nothing else."""

    def fileno(self):
        return 7


class Check3Edges(unittest.TestCase):

    def ssh_session(self, uid):
        # sshd (700, ppid 1) -> sshd-session (701) -> zsh (702, the session leader)
        table = [(700, 1, "??", "/usr/sbin/sshd -D -p 2222"), (701, 700, "??", "sshd-session"),
                 (702, 701, "ttys070", "-zsh"), (401, 702, "ttys070", "python3 -m decisions")]
        exes = {700: SSHD, 701: SSHD_SESSION, 702: "/bin/zsh", 401: "/usr/bin/python3"}
        return host(table, exes, sid=702, device="ttys070", uid={700: uid})

    def test_f2_an_sshd_at_ppid_1_vouches_only_when_root_runs_it(self):
        # the cold read's F2 (mutant x5): a user-run sshd at ppid 1 vouches for nothing
        self.assertIsNone(terminal.person_refusal(None, self.ssh_session(0)))
        why = terminal.person_refusal(None, self.ssh_session(501))
        self.assertIn("not shown to be a user's terminal session", why)
        self.assertIn("`sshd-session`", why)

    def test_f5_a_utmpx_entry_whose_process_is_on_another_device_vouches_for_nothing(self):
        # the cold read's F5 (mutant x9): the entry names this device, its process sits on
        # ttys010, and this device's leader is under tmux
        table = [(100, 1, "??", ITERM), (300, 100, "ttys010", "login -fp maple"),
                 (800, 1, "??", "tmux new"), (801, 800, DEV, "-zsh"),
                 (401, 801, DEV, "python3 -m decisions challenge")]
        exes = {100: ITERM, 300: LOGIN, 800: "/opt/homebrew/bin/tmux", 801: "/bin/zsh",
                401: "/usr/bin/python3"}
        utmp = [("maple", DEV, 300)]
        why = terminal.person_refusal(None, host(table, exes, utmp=utmp, sid=801))
        self.assertIn("not shown to be a user's terminal session", why)
        self.assertIn("`tmux`", why)
        on_this = [(pid, ppid, DEV if pid == 300 else tty, cmd)
                   for pid, ppid, tty, cmd in table]
        self.assertIsNone(terminal.person_refusal(None, host(on_this, exes, utmp=utmp, sid=801)))

    def test_f11_another_executable_in_iterm_s_folder_vouches_for_nothing(self):
        # the cold read's F11 (mutant y_iterm): only an `iTermServer-` there passes through
        helper = HOME + "/Library/Application Support/iTerm2/helper-3.5.0"
        table = [(100, 1, "??", ITERM), (200, 100, "??", "helper-3.5.0"),
                 (300, 200, DEV, "login -fp maple"), (400, 300, DEV, "-zsh")]
        exes = {100: ITERM, 200: helper, 300: LOGIN, 400: "/bin/zsh"}
        why = terminal.person_refusal(None, host(table, exes))
        self.assertIn("not shown to be a user's terminal session", why)


class DeviceEdges(unittest.TestCase):

    def test_f6_a_device_named_tty_falls_back_to_this_process_s_row(self):
        # the cold read's F6 (mutant y_device): on macOS `os.ttyname` of `/dev/tty` gives
        # `/dev/tty`, so check 2 runs on this pid's row of the process table
        table = PERSON + [(500, 1, DEV, "claude")]
        exes = {**PERSON_EXES, 500: "/usr/local/bin/claude"}
        why = terminal.attached(None, host(table, exes, device="tty"))
        self.assertIn("`claude` (pid 500)", why)
        self.assertIn(DEV, why)

    def test_f7_a_native_install_is_named_by_its_versions_parent(self):
        # the cold read's F7 (mutant y_exenames): argv[0] is not the agent's name
        table = PERSON + [(500, 1, DEV, "worker --resume")]
        exes = {**PERSON_EXES, 500: "/opt/agents/claude/versions/2.1.0"}
        self.assertIn("`claude` (pid 500)", terminal.attached(None, host(table, exes)))

    def test_f8_a_device_given_as_a_dev_path_is_named_as_ps_names_it(self):
        # the cold read's F8 (mutant y_dev): `os.ttyname` gives `/dev/ttys009`, `ps` `ttys009`
        table = PERSON + [(500, 1, DEV, "claude")]
        exes = {**PERSON_EXES, 500: "/usr/local/bin/claude"}
        fake = host(table, exes)
        fake["device"] = terminal.device_of
        with mock.patch.object(os, "ttyname", return_value="/dev/" + DEV):
            self.assertEqual(terminal.device_of(Term()), DEV)
            why = terminal.attached(Term(), fake)
        self.assertIn("`claude` (pid 500)", why)

    def test_f9_a_device_that_cannot_be_named_is_refused_by_checks_2_and_3(self):
        # the cold read's F9 (mutants y_attached, y_sessref): no device, and no row is this
        # pid's (401)
        table = [row for row in PERSON if row[0] != 401]
        fake = host(table, PERSON_EXES, device=None)
        said = "the terminal's device cannot be named"
        self.assertEqual(terminal.attached(None, fake), said)
        self.assertEqual(terminal.session_refusal(None, fake), said)
        self.assertEqual(terminal.person_refusal(None, fake), said)


if __name__ == "__main__":
    unittest.main()
