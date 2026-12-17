"""s2-live-wiring-reply-tty, the hardening round. B1: under a UTF-8 locale, one process on the
machine whose arguments are not valid UTF-8 leaves `reply N` and `reply N --yes` answering as
with a clean process table, through the real `batchaccept.ancestor_names` reading a faked `ps`.
D7: an Outside refusal's card has no fix line."""

import locale
import os
import shutil
import tempfile
from unittest import mock

from decisions import batchaccept, reply
from tests.test_in5a_reply import ANSWER
from tests.test_s2_reply_yes_tty import AGENT, PERSON, Base, no_terminal

# made-up rows past this process's parent; the bad one's arguments hold a byte not valid UTF-8
LAUNCH = b"1 0 launchd /sbin/launchd\n"
BAD = b"99991 1 sh /bin/sh -c sleep 20; : probe-\xff-arg\n"
UTF8 = {"LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8", "LC_CTYPE": "en_US.UTF-8"}


class Table(Base):
    """`batchaccept.PS` is a stub that prints a table this test writes; `HOST["ancestors"]` is
    the real reader, so the decode under test is `ancestor_names`' own."""

    def setUp(self):
        super().setUp()
        folder = tempfile.mkdtemp(prefix="ps-stub-")
        self.addCleanup(shutil.rmtree, folder, True)
        self.listing = os.path.join(folder, "table")
        stub = os.path.join(folder, "ps")
        with open(stub, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\nexec /bin/cat '%s'\n" % self.listing)
        os.chmod(stub, 0o755)
        for patch in (mock.patch.object(batchaccept, "PS", stub),
                      mock.patch.dict(os.environ, UTF8),
                      mock.patch.dict(batchaccept.HOST, {"ancestors":
                                                         batchaccept.ancestor_names})):
            patch.start()
            self.addCleanup(patch.stop)

    def table(self, names, bad):
        """This process's parent, then each of `names` above it up to pid 1; `bad` adds the
        row whose arguments are not valid UTF-8."""
        rows, pid, pids = [], os.getppid(), list(range(99981, 99981 + len(names)))
        for name, up in zip([b"zsh"] + [n.encode() for n in names], pids + [1]):
            rows.append(b"%d %d %s %s\n" % (pid, up, name, name))
            pid = up
        data = b"".join(rows) + LAUNCH + (BAD if bad else b"")
        with open(self.listing, "wb") as handle:
            handle.write(data)
        return data

    def both(self, names, argv, **patches):
        """`reply argv` with a clean table, then with the bad row: each (code, out, err, the
        lines changed), the questions file put back between the two."""
        q = self.read(self.file)
        seen = []
        for bad in (False, True):
            self.table(names, bad)
            with mock.patch.multiple(reply, **patches) if patches else mock.patch.dict({}):
                code, out, err = self.reply(*argv)
            seen.append((code, out, err, self.changed(q, self.read(self.file))))
            self.write(self.file, q)
        self.assertEqual(seen[0], seen[1])
        return seen[1]


class B1NotUtf8Arguments(Table):

    def test_the_table_does_not_decode_strictly(self):
        data = self.table([], True)
        with self.assertRaises(UnicodeDecodeError):
            data.decode(locale.getpreferredencoding(False))
        self.assertEqual(batchaccept.ancestor_names(), ["zsh", "launchd"])

    def test_yes_answers_as_with_a_clean_table(self):
        code, out, err, lines = self.both([], [self.n, "--say", "north", "--yes"])
        self.assertEqual((code, err), (0, ""), out + err)
        self.assertEqual(lines, [(ANSWER, ANSWER + " north")])

    def test_question_answers_as_with_a_clean_table(self):
        code, out, err, lines = self.both([], [self.n, "--say", "north"],
                                          is_tty=lambda stream: True,
                                          asked=lambda number, stdin, err: True)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(lines, [(ANSWER, ANSWER + " north")])

    def test_agent_ancestor_refused_as_with_a_clean_table(self):
        code, out, err, lines = self.both(["claude"], [self.n, "--say", "north", "--yes"])
        self.assertEqual((code, out, lines), (2, "", []), err)
        self.assertIn("`claude`", " ".join(err.split()))


class D7OutsideCardHasNoFixLine(Base):
    """An Outside refusal names its remedy in its reason; its card adds no fix line (the
    cannot-ask refusal's own fix line is `CannotAskInsideSession`'s)."""

    def test_no_fix_line_on_an_outside_card(self):
        for env, names, tty in (({"CLAUDECODE": "1"}, PERSON, None), ({}, AGENT, None),
                                ({}, PERSON, no_terminal)):
            with self.subTest(env=env, names=names, tty=tty):
                self.host(env, names, tty=tty)
                said = self.stopped([self.n, "--say", "north", "--yes"])
                self.assertNotIn("fix", said.split())
                self.assertNotIn("fix run", said)


if __name__ == "__main__":
    import unittest
    unittest.main()
