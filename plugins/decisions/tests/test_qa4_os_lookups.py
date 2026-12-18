"""Row qa4-terminal-challenge-hardening, the cold read's findings F10 and F12: the lookups every
other qa4 test replaces with a made-up `terminal.HOST` or `codes.HOST`. Each is driven here
through a stub of the OS call it wraps: `os.ttyname`, `ps` (a made-up script at `PS`),
`proc_pidpath` or `/proc/<pid>/exe`, `getutxent` and the user database. No test reads this
machine's process table, `utmpx` or `/dev/tty`, or writes under the live home; every path is
under the module's temporary folder."""

import ctypes
import os
import stat
import tempfile
import types
import unittest
from unittest import mock

from decisions import codes, terminal

_TMP = tempfile.TemporaryDirectory(prefix="qa4-lookups-")


def tearDownModule():
    _TMP.cleanup()


def script(name, body):
    """A made-up `ps` under the module's temporary folder: `body` is its shell text."""
    path = os.path.join(_TMP.name, name)
    with open(path, "w") as handle:
        handle.write("#!/bin/sh\n" + body)
    os.chmod(path, 0o755)
    return path


def user_db(home, name="maple-db"):
    """`pwd.getpwuid` replaced: the user database's entry, whatever HOME or USER say."""
    return mock.patch("pwd.getpwuid", return_value=types.SimpleNamespace(pw_dir=home,
                                                                          pw_name=name))


class Term:
    def fileno(self):
        return 7


class FakeLibproc:
    """`proc_pidpath` giving `path` into the caller's buffer."""

    def __init__(self, path):
        self.path = path

    def proc_pidpath(self, pid, buf, size):
        buf.value = self.path
        return len(self.path)


class FakeGetutxent:
    """`getutxent`, its `restype` set by the caller; each call a pointer to the next entry
    built from `entries` [(type, pid, user, line)], then a null pointer."""

    def __init__(self, entries):
        self.entries, self.restype = list(entries), None

    def __call__(self):
        if not self.entries:
            return self.restype()
        kind, pid, user, line = self.entries.pop(0)
        return ctypes.pointer(self.restype._type_(type=kind, pid=pid, user=user, line=line))


class FakeLibc:
    def __init__(self, entries):
        self.getutxent = FakeGetutxent(entries)

    def setutxent(self):
        return None

    def endutxent(self):
        return None


class TerminalLookups(unittest.TestCase):
    """F10: each of `terminal.HOST`'s lookups on a stub of its OS call."""

    def test_f10_device_of_names_the_device_as_ps_does(self):
        # mutants y_devof (None) and y_dev (no `/dev/` strip)
        with mock.patch.object(os, "ttyname", return_value="/dev/ttys009"):
            self.assertEqual(terminal.device_of(Term()), "ttys009")
        with mock.patch.object(os, "ttyname", side_effect=OSError(25, "not a tty")):
            self.assertIsNone(terminal.device_of(Term()))

    def test_f10_process_table_takes_ps_s_rows_only_where_it_exits_0(self):
        # mutant y_ptable (the exit status ignored)
        rows = "printf '  100     1 ??       /bin/zsh -l\\n  101   100 ttys009  -zsh\\n'\n"
        with mock.patch.object(terminal, "PS", script("ps-ok", rows + "exit 0\n")):
            self.assertEqual(terminal.process_table(),
                             [(100, 1, "??", "/bin/zsh -l"), (101, 100, "ttys009", "-zsh")])
        with mock.patch.object(terminal, "PS", script("ps-fails", rows + "exit 1\n")):
            self.assertIsNone(terminal.process_table())

    def test_f10_process_uid_is_ps_s_number(self):
        # mutant y_puid (always 0, so a user-run sshd would vouch: F2 by another road)
        with mock.patch.object(terminal, "PS", script("ps-uid", "echo '  501'\n")):
            self.assertEqual(terminal.process_uid(700), 501)
        with mock.patch.object(terminal, "PS", script("ps-gone", "exit 1\n")):
            self.assertIsNone(terminal.process_uid(700))

    def test_f10_process_exe_takes_an_absolute_path_alone(self):
        # mutant y_pexe (a relative path accepted); darwin's `proc_pidpath` and Linux's
        # `/proc/<pid>/exe` are both stubbed, so the test holds on either
        def stubs(path):
            return (mock.patch("ctypes.CDLL", return_value=FakeLibproc(path.encode())),
                    mock.patch.object(os, "readlink", return_value=path))
        first, second = stubs("bin/claude")
        with first, second:
            self.assertIsNone(terminal.process_exe(os.getpid()))
        first, second = stubs("/usr/local/bin/claude")
        with first, second:
            self.assertEqual(terminal.process_exe(os.getpid()), "/usr/local/bin/claude")

    def test_f10_utmp_entries_are_user_process_entries_alone(self):
        # mutant y_utmp (the type filter dropped); 8 is DEAD_PROCESS
        live = os.getpid()
        entries = [(8, live, b"maple", b"ttys009"), (terminal.USER_PROCESS, live, b"maple",
                                                     b"ttys010"), (terminal.USER_PROCESS, 0,
                                                                   b"maple", b"ttys011")]
        with mock.patch("ctypes.CDLL", return_value=FakeLibc(entries)):
            self.assertEqual(terminal.utmp_entries(), [("maple", "ttys010", live)])

    def elsewhere(self):
        return mock.patch.dict(os.environ, {"HOME": os.path.join(_TMP.name, "x"),
                                            "USER": "someone-else"})

    def test_f10_user_home_is_the_user_database_s(self):
        # mutant y_uhome (HOME)
        home = os.path.join(_TMP.name, "db-home")
        with user_db(home), self.elsewhere():
            self.assertEqual(terminal.user_home(), home)

    def test_f10_user_name_is_the_user_database_s(self):
        # mutant y_uname (USER)
        with user_db(os.path.join(_TMP.name, "db-home")), self.elsewhere():
            self.assertEqual(terminal.user_name(), "maple-db")


class CodeHome(unittest.TestCase):
    """F12: the record folder is under the home of the user database, never `HOME`."""

    def test_f12_the_record_lands_in_the_user_database_s_home_whatever_home_says(self):
        base = tempfile.mkdtemp(dir=_TMP.name)
        home, elsewhere = os.path.join(base, "db-home"), os.path.join(base, "elsewhere")
        os.makedirs(home)
        os.makedirs(elsewhere)
        with user_db(home), mock.patch.dict(os.environ, {"HOME": elsewhere}):
            self.assertEqual(codes.HOST["home"](), home)
            codes.mint("accept", "a" * 64)
        folder = os.path.join(home, codes.CODE_RECORDS)
        [name] = os.listdir(folder)
        self.assertTrue(name.startswith("accept."))
        self.assertEqual(stat.S_IMODE(os.lstat(folder).st_mode), 0o700)
        self.assertEqual(os.listdir(elsewhere), [])


if __name__ == "__main__":
    unittest.main()
