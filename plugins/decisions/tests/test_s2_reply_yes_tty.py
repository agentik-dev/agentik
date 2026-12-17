"""s2-live-wiring-reply-tty R1 to R4: `reply` writes nothing inside an agent's session or, with
`--yes`, where no terminal opens. The session test and the terminal are `batchaccept.HOST`'s,
replaced in each test, so no test opens the real `/dev/tty` or reads this process's ancestors."""

import errno
import io
import os
from unittest import mock

from decisions import batchaccept, reply
from tests.test_in5a_reply import ANSWER, Reply

PERSON = ["zsh", "login"]
AGENT = ["zsh", "claude", "login"]


class Terminal(io.BytesIO):
    """A stand-in for `/dev/tty` that records each open and each close."""

    def __init__(self, log):
        io.BytesIO.__init__(self)
        self.log = log
        log.append("open")

    def close(self):
        if not self.closed:
            self.log.append("close")
        io.BytesIO.close(self)


def no_terminal():
    raise OSError(errno.ENXIO, "Device not configured")


class Base(Reply):

    def setUp(self):
        super().setUp()
        self.tty_log = []
        self.host({}, PERSON)

    def host(self, env, ancestors, tty=None):
        """HOST for this test: `env` the environment, `ancestors` the names `ps` gives, and a
        terminal that opens, or `tty` in its place."""
        opened = tty if tty is not None else (lambda: Terminal(self.tty_log))
        patch = mock.patch.dict(batchaccept.HOST, {"env": lambda: dict(env),
                                                   "ancestors": lambda: list(ancestors),
                                                   "tty": opened})
        patch.start()
        self.addCleanup(patch.stop)

    def stopped(self, argv, *says):
        """Exit 2, `nothing written` and each of `says` on stderr, nothing on stdout, the two
        files as they were, no lock left, no terminal opened."""
        q, l = self.read(self.file), self.read(self.ledger)
        code, out, err = self.reply(*argv)
        said = " ".join(err.split())
        self.assertEqual((code, out), (2, ""), err)
        self.assertIn("question %d" % argv[0], said)
        self.assertIn("nothing written", said)
        for word in says:
            self.assertIn(word, said)
        self.assertEqual((self.read(self.file), self.read(self.ledger)), (q, l))
        self.assertFalse(os.path.exists(os.path.join(self.pear, ".new.lock")))
        return said


class R1YesInsideSession(Base):

    def test_yes_refused_with_claudecode(self):
        self.host({"CLAUDECODE": "1"}, PERSON)
        self.stopped([self.n, "--say", "north", "--yes"], "agent's session", "CLAUDECODE")
        self.assertEqual(self.tty_log, [])

    def test_yes_refused_with_each_marker(self):
        names = list(batchaccept.SESSION_MARKERS) + ["GEMINI_CLI", "CLAUDE_CODE_ENTRYPOINT"]
        for name in names:
            for words in (("--say", "north", "--yes"), ("--pick", "North gate", "--yes"),
                          ("--say", "north", "-y")):
                with self.subTest(name=name, words=words):
                    self.host({name: "1"}, PERSON)
                    self.stopped([self.n] + list(words), name)
        self.assertEqual(self.tty_log, [])

    def test_yes_refused_with_agent_ancestor(self):
        self.host({}, AGENT)
        self.stopped([self.n, "--pick", "North gate", "--yes"], "ancestor process is `claude`")
        patch = mock.patch.dict(batchaccept.HOST, {"ancestors": lambda: None})
        patch.start()
        self.addCleanup(patch.stop)
        self.stopped([self.n, "--pick", "North gate", "--yes"], "ancestors cannot be read")
        self.assertEqual(self.tty_log, [])

    def test_refusal_before_lock(self):
        self.host({"CLAUDECODE": "1"}, PERSON)
        held = mock.Mock(side_effect=AssertionError("the lock was taken"))
        planned = mock.Mock(side_effect=AssertionError("the plan was made"))
        with mock.patch.object(reply, "held", held), mock.patch.object(reply, "plan", planned):
            self.stopped([self.n, "--say", "north", "--yes"], "CLAUDECODE")
        held.assert_not_called()
        planned.assert_not_called()


class R2YesWithoutTerminal(Base):

    def test_yes_refused_when_tty_does_not_open(self):
        self.host({}, PERSON, tty=no_terminal)
        self.stopped([self.n, "--say", "north", "--yes"], "/dev/tty", "terminal")

    def test_yes_writes_outside_session_with_tty(self):
        q = self.read(self.file)
        code, out, err = self.reply(self.n, "--say", "north", "--yes")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.changed(q, self.read(self.file)), [(ANSWER, ANSWER + " north")])
        self.assertEqual(self.tty_log, ["open", "close"])


class R3AskedInsideSession(Base):

    def test_prompt_refused_inside_session(self):
        for env, names, why in (({"CLAUDECODE": "1"}, PERSON, "CLAUDECODE"),
                                ({}, AGENT, "`claude`")):
            with self.subTest(why=why):
                self.host(env, names)
                asked = mock.Mock(side_effect=AssertionError("asked"))
                with mock.patch.object(reply, "is_tty", lambda stream: True), \
                        mock.patch.object(reply, "asked", asked):
                    self.stopped([self.n, "--say", "north"], "agent's session", why)
                asked.assert_not_called()


class R4DryRunReads(Base):

    def test_dry_run_unchanged_inside_session(self):
        self.host({"CLAUDECODE": "1"}, AGENT, tty=no_terminal)
        q = self.read(self.file)
        for extra in ((), ("--yes",)):
            with self.subTest(extra=extra):
                code, out, err = self.reply(self.n, "--say", "north", "--dry-run", *extra)
                self.assertEqual((code, err), (0, ""))
                self.assertIn("+ %s north\n" % ANSWER, out)
                self.assertIn("reply: dry run, nothing written", out)
                self.assertEqual(self.read(self.file), q)
        self.assertFalse(os.path.exists(os.path.join(self.pear, ".new.lock")))


if __name__ == "__main__":
    import unittest
    unittest.main()
