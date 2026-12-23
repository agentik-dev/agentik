"""Row qa4-terminal-challenge-hardening, build 3: spec 19.1 (replaces 15.12). The direct run of
`agentik decisions accept` and `agentik decisions render --repair` takes eg5's check 3, the
helper's function (`terminal.session_refusal`), after checks 1 and 2 and before it prompts: a
terminal multiplexer, `screen` or an editor's terminal panel is refused, the refusal naming
check 3 and saying to run the line in a plain terminal window.

Every lookup is faked: `terminal.HOST` gets a made-up process table, `utmpx` and device, and
`/dev/tty` is an in-memory file, so no test reads this machine's process table or terminal, and
no multiplexer is started."""

import io
import os
import re
import tempfile
import unittest
from unittest import mock

from decisions import batchaccept, terminal
from decisions.common import Refusal

LOGIN = "/usr/bin/login"
TERMINAL_APP = "/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal"
EDITOR_HELPER = ("/Applications/Visual Studio Code.app/Contents/Frameworks/"
                 "Code Helper (Plugin).app/Contents/MacOS/Code Helper (Plugin)")
DIGEST = "ab" * 32
_TMP = tempfile.TemporaryDirectory(prefix="qa4-direct-check3-")
HOME = os.path.join(_TMP.name, "maple")


def tearDownModule():
    _TMP.cleanup()


def host(table, exes, utmp=(), sid=None, device=None):
    """A `terminal.HOST` over the made-up `table` [(pid, ppid, tty, args)]; this process is
    pid 402 and the session leader `sid`."""
    return {"device": lambda term: device, "procs": lambda: list(table),
            "utmp": lambda: list(utmp), "sid": lambda: sid, "user": lambda: "maple",
            "exe": lambda pid: exes.get(pid), "home": lambda: HOME,
            "uid": lambda pid: None, "pid": lambda: 402}


def under(parent, parent_exe, dev, parent_args):
    """A shell (401, the session leader) and this process (402) on `dev`, under `parent`
    (400), itself a child of process 1."""
    table = [(1, 0, "??", "/sbin/launchd"), (400, 1, "??", parent_args),
             (401, 400, dev, "-zsh"), (402, 401, dev, "python3 -m decisions accept")]
    exes = {1: "/sbin/launchd", 400: parent_exe, 401: "/bin/zsh", 402: "/usr/bin/python3"}
    return table, exes


TMUX = under(400, "/opt/homebrew/bin/tmux", "ttys061", "tmux new -s work")
SCREEN = under(400, "/usr/bin/screen", "ttys062", "SCREEN -S work")
EDITOR = under(400, EDITOR_HELPER, "ttys063", "Code Helper (Plugin) --type=utility")
# a person's login: Terminal.app (400) -> login (410) -> zsh (401, the leader) -> this (402)
PERSON = ([(1, 0, "??", "/sbin/launchd"), (400, 1, "??", TERMINAL_APP),
           (410, 400, "ttys064", "login -pf maple"), (401, 410, "ttys064", "-zsh"),
           (402, 401, "ttys064", "python3 -m decisions accept")],
          {1: "/sbin/launchd", 400: TERMINAL_APP, 410: LOGIN, 401: "/bin/zsh",
           402: "/usr/bin/python3"})


class Term(io.BytesIO):
    """The in-memory `/dev/tty`: what is written is kept; the answer is the code it showed."""

    def __init__(self):
        super().__init__()
        self.shown = []
        self.closed_by_test = False

    def write(self, data):
        self.shown.append(data.decode("utf-8"))
        return len(data)

    def readline(self, cap=-1):
        found = re.search(r"type the code (\S+) and", "".join(self.shown))
        return (found.group(1) + "\n").encode("ascii") if found else b""

    def close(self):
        self.closed_by_test = True
        super().close()


def run(case, ask, device):
    """`ask` (an accept or a repair challenge) with the real `open_tty` over the made-up `case`
    and no agent's variable or ancestor; returns (the refusal or None, the terminal)."""
    table, exes = case
    term = Term()
    with mock.patch.dict(terminal.HOST, host(table, exes, sid=401, device=device)), \
            mock.patch.dict(batchaccept.HOST, {"env": dict, "ancestors": lambda: ["zsh"],
                                               "tty": batchaccept.open_tty}), \
            mock.patch("builtins.open", return_value=term):
        try:
            ask()
        except Refusal as exc:
            return str(exc), term
    return None, term


def accept():
    batchaccept.TerminalChallenge()(DIGEST, io.StringIO())


def repair():
    batchaccept.repair_challenge(DIGEST, ["DECISIONS.md"])


class DirectCheck3(unittest.TestCase):
    """spec 19.1: the direct run refuses a terminal that is not a person's terminal session."""

    def refused(self, said, term, name):
        self.assertIsNotNone(said)
        self.assertIn("check 3", said)
        self.assertIn("plain terminal window", said)
        self.assertIn("`%s`" % name, said)
        self.assertEqual(term.shown, [], "no prompt and no code before the refusal")
        self.assertTrue(term.closed_by_test)

    def test_19_1_a_tmux_ancestor_is_refused(self):
        said, term = run(TMUX, accept, "ttys061")
        self.refused(said, term, "tmux")
        self.assertTrue(said.startswith("accept: this batch is written only on a code"))

    def test_19_1_a_screen_ancestor_is_refused_even_with_its_utmpx_entry(self):
        # screen may write a utmpx entry for its window; that process's parent is screen
        table, exes = SCREEN
        with mock.patch.dict(terminal.HOST, {"utmp": lambda: [("maple", "ttys062", 401)]}):
            said, term = run((table, exes), accept, "ttys062")
        self.refused(said, term, "screen")

    def test_19_1_an_editor_s_terminal_panel_is_refused(self):
        # the panel's shell is a session leader whose parent is the editor's helper process
        said, term = run(EDITOR, accept, "ttys063")
        self.refused(said, term, "Code Helper (Plugin)")

    def test_19_1_a_login_session_under_a_terminal_application_passes(self):
        said, term = run(PERSON, accept, "ttys064")
        self.assertIsNone(said)
        self.assertIn("type the code", "".join(term.shown))
        self.assertTrue(term.closed_by_test)

    def test_19_1_render_repair_is_refused_as_accept_is(self):
        said, term = run(TMUX, repair, "ttys061")
        self.refused(said, term, "tmux")
        self.assertTrue(said.startswith("render --repair: a stopped write"))
        self.assertTrue(said.endswith("nothing written, and the journal stays"))

    def test_19_1_render_repair_passes_at_a_login_session(self):
        said, term = run(PERSON, repair, "ttys064")
        self.assertIsNone(said)
        self.assertIn("render --repair: to complete", "".join(term.shown))

    def test_19_1_check2_comes_before_check3(self):
        table, exes = TMUX
        table = table + [(500, 1, "ttys061", "claude")]
        exes = {**exes, 500: "/usr/local/bin/claude"}
        said, term = run((table, exes), accept, "ttys061")
        self.assertIn("`claude`", said)
        self.assertNotIn("check 3", said)
        self.assertEqual(term.shown, [])

    def test_19_1_check1_comes_before_the_terminal_is_opened(self):
        opened = []
        with mock.patch.dict(batchaccept.HOST, {"env": lambda: {"CLAUDECODE": "1"},
                                                "ancestors": lambda: ["zsh"],
                                                "tty": lambda: opened.append(1)}):
            with self.assertRaises(Refusal):
                accept()
        self.assertEqual(opened, [])

    def test_19_1_open_tty_raises_not_session_and_closes(self):
        table, exes = SCREEN
        term = Term()
        with mock.patch.dict(terminal.HOST, host(table, exes, sid=401, device="ttys062")), \
                mock.patch("builtins.open", return_value=term):
            with self.assertRaises(batchaccept.NotSession) as caught:
                batchaccept.open_tty()
        self.assertIn("`screen`", str(caught.exception))
        self.assertTrue(term.closed_by_test)


if __name__ == "__main__":
    unittest.main()
