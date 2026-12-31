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
        q, ledger_text = self.read(self.file), self.read(self.ledger)
        code, out, err = self.reply(*argv)
        said = " ".join(err.split())
        self.assertEqual((code, out), (2, ""), err)
        self.assertIn("question %d" % argv[0], said)
        self.assertIn("nothing written", said)
        for word in says:
            self.assertIn(word, said)
        self.assertEqual((self.read(self.file), self.read(self.ledger)), (q, ledger_text))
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


class ExitList(Base):
    """Review 1 N7: `reply --help`'s exit codes name exit 2 for the refusals R1 and R2 add."""

    def test_exit_2_names_the_session_and_the_terminal(self):
        code, out, err = self.run_tool("reply", "--help")
        self.assertEqual((code, err), (0, ""))
        tail = " ".join(out.split("exit codes", 1)[1].split())
        two = tail.split(" 2 ", 1)[1]
        self.assertIn("usage", two)
        self.assertIn("inside an agent's session", two)
        self.assertIn("/dev/tty", two)


class CannotAskInsideSession(Base):
    """Review 1 N5: inside an agent's session, where reply cannot ask (stdin no terminal, or
    `--no-input`), its refusal names no `--yes` line, which R1 refuses there: its fix line is a
    terminal of the person's own. Outside a session the `--yes` line stays."""

    def refused(self, *front):
        q, ledger_text = self.read(self.file), self.read(self.ledger)
        code, out, err = self.run_tool(*(list(front) + ["reply", str(self.n), "--say", "north",
                                                         "--ledger", self.ledger]))
        said = " ".join(err.split())
        self.assertEqual((code, out), (1, ""), err)
        self.assertIn("nothing written", said)
        self.assertEqual((self.read(self.file), self.read(self.ledger)), (q, ledger_text))
        return said

    def test_no_yes_line_inside_session(self):
        for env, names in (({"CLAUDECODE": "1"}, PERSON), ({}, AGENT)):
            for front, why in (((), "stdin is no terminal"), (("--no-input",), "--no-input")):
                with self.subTest(env=env, names=names, front=front):
                    self.host(env, names)
                    said = self.refused(*front)
                    self.assertIn(why, said)
                    self.assertNotIn("--yes", said)
                    self.assertIn("fix run `agentik decisions reply %d` in a terminal of "
                                  "your own" % self.n, said)
        self.assertEqual(self.tty_log, [])

    def test_yes_line_kept_outside_session(self):
        for front in ((), ("--no-input",)):
            with self.subTest(front=front):
                said = self.refused(*front)
                self.assertIn("run it again with --yes", said)
                self.assertIn("fix agentik decisions reply %d --yes" % self.n, said)


if __name__ == "__main__":
    import unittest
    unittest.main()
