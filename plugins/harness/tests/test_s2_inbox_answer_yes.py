"""s2-live-wiring-reply-tty R5: `inbox answer N --yes` refuses, exit 2, before it starts the
writer, inside an agent's session or where `/dev/tty` does not open. The process listing and the
terminal are `inbox.HOST`'s, replaced in each test, so no test opens the real `/dev/tty` or reads
this process's ancestors; the writer's start is `inbox._write`, replaced and recorded."""

import errno
import io
import os
import shutil
import tempfile
import unittest
from unittest import mock

from agentik_suite import inbox
from agentik_suite.cli import main as suite_main

SYSTEM_PATH = "/usr/bin:/bin"
PERSON = ["zsh", "login"]
AGENT = ["zsh", "claude", "login"]
MARKERS = ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "AGENTIK_DRIVER", "AGENTIK_ROLE")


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


class Base(unittest.TestCase):

    def setUp(self):
        super().setUp()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="s2-answer-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.work = os.path.join(self.tmp, "work")
        self.repo = os.path.join(self.tmp, "quince")
        for d in (self.home, self.work, self.repo):
            os.makedirs(d)
        self.exe = os.path.join(self.tmp, "bin", "agentik-decisions")
        self.started, self.tty_log, self.sent = [], [], []
        found = {"questions": {"tool": "decisions", "exe": self.exe, "argv": ["questions"],
                               "verbs": [inbox.WRITER]}}
        for patcher in (mock.patch.object(inbox, "_reads", lambda cmd: found),
                        mock.patch.object(inbox, "_write", self.write),
                        mock.patch.object(inbox, "_send", self.send)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.host(PERSON)

    def write(self, cmd, argv, path):
        self.started.append(list(argv))
        return 0

    def send(self, cmd, reads, real, n):
        self.sent.append(n)
        return None

    def host(self, ancestors, tty=None):
        opened = tty if tty is not None else (lambda: Terminal(self.tty_log))
        names = ancestors if callable(ancestors) else (lambda: list(ancestors))
        patch = mock.patch.object(inbox, "HOST", {"ancestors": names, "tty": opened},
                                  create=True)
        patch.start()
        self.addCleanup(patch.stop)

    def env(self, **more):
        env = {"HOME": self.home, "PATH": SYSTEM_PATH,
               "XDG_CACHE_HOME": os.path.join(self.tmp, "cache"),
               "XDG_STATE_HOME": os.path.join(self.tmp, "state"),
               "XDG_CONFIG_HOME": os.path.join(self.tmp, "config"),
               "AGENTIK_SKIP_SOURCE_PULL": "1"}
        env.update(more)
        return env

    def answer(self, *words, **more):
        out, err = io.StringIO(), io.StringIO()
        old = os.getcwd()
        os.chdir(self.work)
        try:
            rc = suite_main(["inbox", "answer", self.repo, "3"] + list(words),
                            env=self.env(**more), out=out, err=err)
        finally:
            os.chdir(old)
        return rc, out.getvalue(), " ".join(err.getvalue().split())

    def refused(self, *words, **more):
        rc, out, err = self.answer(*words, **more)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("nothing", err)
        self.assertEqual(self.started, [])
        self.assertEqual(self.sent, [])
        return err


class R5AnswerYes(Base):

    def test_answer_yes_refused_in_session(self):
        for name in MARKERS:
            with self.subTest(name=name):
                err = self.refused("--say", "north", "--yes", **{name: "1"})
                self.assertIn(name, err)
        with self.subTest(ancestor="claude"):
            self.host(AGENT)
            err = self.refused("--pick", "North gate", "--yes")
            self.assertIn("claude", err)
        with self.subTest(ancestor="unread"):
            self.host(lambda: None)
            self.refused("--say", "north", "--yes")
        self.assertEqual(self.tty_log, [])

    def test_answer_yes_refused_without_tty(self):
        self.host(PERSON, tty=no_terminal)
        err = self.refused("--say", "north", "--yes")
        self.assertIn("/dev/tty", err)

    def test_answer_yes_child_not_started_on_refusal(self):
        for more, names, tty in (({"CLAUDECODE": "1"}, PERSON, None), ({}, AGENT, None),
                                 ({}, PERSON, no_terminal)):
            with self.subTest(more=more, names=names):
                self.host(names, tty=tty)
                self.refused("--say", "north", "--yes", **more)
                self.assertEqual(self.started, [])

    def test_answer_yes_outside_session_passes_on(self):
        rc, out, err = self.answer("--say", "north", "--yes")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.started, [[self.exe, inbox.WRITER, "3", "--say=north", "--yes"]])
        self.assertEqual(self.sent, ["3"])
        self.assertEqual(self.tty_log, ["open", "close"])


class N4AgentFamilies(Base):
    """Review 1 N4: inbox's session test refuses what the decisions plugin's refuses: each
    variable of an agent's families (but the owner's `CLAUDE_CONFIG_DIR`) and each agent's
    process name above it."""

    def test_answer_yes_refused_with_family_variable(self):
        for name in ("GEMINI_CLI", "CLAUDE_CODE_ENTRYPOINT", "ANTIGRAVITY_AGENT", "AUGMENT_AGENT"):
            with self.subTest(name=name):
                err = self.refused("--say", "north", "--yes", **{name: "1"})
                self.assertIn(name, err)
        self.assertEqual(self.tty_log, [])

    def test_answer_yes_refused_with_each_agent_ancestor(self):
        for agent in ("agy", "antigravity", "auggie", "-claude", "Claude"):
            with self.subTest(agent=agent):
                self.host(["zsh", agent, "login"])
                err = self.refused("--pick", "North gate", "--yes")
                self.assertIn("`%s`" % agent.lstrip("-").casefold(), err)
        self.assertEqual(self.tty_log, [])

    def test_owner_config_dir_passes_on(self):
        rc, out, err = self.answer("--say", "north", "--yes", CLAUDE_CONFIG_DIR="/nowhere")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.started, [[self.exe, inbox.WRITER, "3", "--say=north", "--yes"]])


class N3DryRunYes(Base):
    """Review 1 N3: `--dry-run --yes` reads alone (R4), so inbox passes it on inside a session
    too, with no terminal: the writer's own dry run writes nothing."""

    def test_dry_run_yes_passes_on_inside_session(self):
        self.host(AGENT, tty=no_terminal)
        rc, out, err = self.answer("--say", "north", "--dry-run", "--yes", CLAUDECODE="1")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.started,
                         [[self.exe, inbox.WRITER, "3", "--say=north", "--dry-run", "--yes"]])
        self.assertEqual((self.sent, self.tty_log), ([], []))


class N2RealAncestors(Base):
    """Review 1 N2: inbox's own `_ancestors`, over a stub `ps` in `inbox.PS`'s place (the module
    runs `ps` by full path, so a PATH entry never chooses it)."""

    def stub_ps(self, rows):
        path = os.path.join(self.tmp, "bin-ps", "ps")
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as f:
            f.write("#!/bin/sh\ncat <<'EOF'\n%s\nEOF\n" % "\n".join(rows))
        os.chmod(path, 0o755)
        patch = mock.patch.object(inbox, "PS", path)
        patch.start()
        self.addCleanup(patch.stop)

    def test_real_ancestors_find_claude(self):
        self.stub_ps(["  1     0 launchd", "%d  4242 python3" % os.getpid(),
                      " 4242     1 /opt/tools/bin/claude", " 77     1 zsh"])
        self.assertEqual(inbox._ancestors(), ["python3", "claude", "launchd"])
        self.host(inbox._ancestors)
        err = self.refused("--say", "north", "--yes")
        self.assertIn("ancestor process is `claude`", err)
        self.assertEqual(self.tty_log, [])

    def test_real_ancestors_none_without_ps(self):
        with mock.patch.object(inbox, "PS", os.path.join(self.tmp, "no-such", "ps")):
            self.assertIsNone(inbox._ancestors())
            self.host(inbox._ancestors)
            err = self.refused("--say", "north", "--yes")
        self.assertIn("ancestors cannot be read", err)
        self.stub_ps(["  1     0 launchd", " 4242     1 /opt/tools/bin/claude"])  # not this one
        self.assertIsNone(inbox._ancestors())


if __name__ == "__main__":
    unittest.main()
