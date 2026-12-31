"""Row s2-session-owner-tmpdir, review 1 F1: the send and init confirmations each hold their own
copy of the inbox's predicate over `inbox.OWNER_NAMES`. `CLAUDE_CODE_TMPDIR` alone names no
agent in either of them, beside an agent's marker the marker still refuses, and a near name
still counts as an agent's. The ancestors are a stub that names a person's shell."""
import unittest
from unittest import mock

from agentik_suite import inbox, init, send

TMPDIR = "/tmp/owner-tmp"


class SendAgentVariable(unittest.TestCase):

    def test_the_owners_tmpdir_alone_names_no_agent(self):
        self.assertIsNone(send._agent_variable({"CLAUDE_CODE_TMPDIR": TMPDIR, "HOME": "/h"}))

    def test_beside_an_agents_marker_the_marker_still_refuses(self):
        for marker in ("CLAUDECODE", "CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID"):
            with self.subTest(marker=marker):
                self.assertEqual(
                    send._agent_variable({"CLAUDE_CODE_TMPDIR": TMPDIR, marker: "1"}), marker)

    def test_a_near_name_is_still_an_agents(self):
        for name in ("CLAUDE_CODE_TMPDIR_X", "CLAUDE_CODE_TMPDIRS"):
            with self.subTest(name=name):
                self.assertEqual(send._agent_variable({name: TMPDIR}), name)


class InitAgent(unittest.TestCase):

    def setUp(self):
        patch = mock.patch.dict(inbox.HOST, {"ancestors": lambda: ["-zsh", "login"]})
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_owners_tmpdir_alone_names_no_agent(self):
        self.assertIsNone(init._agent({"CLAUDE_CODE_TMPDIR": TMPDIR, "HOME": "/h"}))

    def test_beside_an_agents_marker_the_marker_still_refuses(self):
        for marker in ("CLAUDECODE", "CODEX_THREAD_ID", "AGENTIK_ROLE"):
            with self.subTest(marker=marker):
                self.assertEqual(init._agent({"CLAUDE_CODE_TMPDIR": TMPDIR, marker: "1"}),
                                 "the environment holds %s" % marker)

    def test_a_near_name_is_still_an_agents(self):
        self.assertEqual(init._agent({"CLAUDE_CODE_TMPDIRS": TMPDIR}),
                         "the environment holds CLAUDE_CODE_TMPDIRS")


if __name__ == "__main__":
    unittest.main()
