"""Row s1-codex-owner-confirm: a Codex session is never taken for the owner.

R1: `inbox answer --yes` refuses inside an agent's session, and Codex is an agent: a variable of
the prefix `CODEX_` and a process named `codex` above this one, case folded. A person's terminal
with no agent's mark still passes. R2: the lists are copied from the decisions plugin's session
test, since no plugin imports another's module; this test holds the three copies equal, and runs
in each plugin's suite."""
import ast
import os
import unittest

from agentik_suite import inbox
from tests.test_s2_inbox_answer_yes import Base

COPIES = {
    "plugins/session/plugin/lib/claude_session/gatesconfirm.py":
        ("SESSION_MARKERS", "AGENT_FAMILIES", "OWNER_NAMES", "AGENTS"),
    "plugins/decisions/plugin/lib/decisions/batchaccept.py":
        ("SESSION_MARKERS", "AGENT_FAMILIES", "OWNER_NAMES", "AGENTS"),
    "plugins/harness/plugin/lib/agentik_suite/inbox.py":
        ("MARKERS", "FAMILIES", "OWNER_NAMES", "AGENTS"),
}


def _top():
    d = os.path.dirname(os.path.realpath(__file__))
    while d != os.path.dirname(d):
        if os.path.isfile(os.path.join(d, "components.tsv")) \
                and os.path.isdir(os.path.join(d, "plugins")):
            return d
        d = os.path.dirname(d)
    raise AssertionError("no repository top above this test")


def _lists(path, names):
    with open(path, encoding="utf-8") as fh:
        body = ast.parse(fh.read()).body
    found = {}
    for node in body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id in names:
            found[node.targets[0].id] = ast.literal_eval(node.value)
    if set(found) != set(names):
        raise AssertionError("%s holds %s" % (path, sorted(found)))
    return tuple(found[n] for n in names)


class CodexAnswerYes(Base):

    def test_answer_yes_refused_with_a_codex_variable(self):
        for name in ("CODEX_THREAD_ID", "CODEX_HOME", "CODEX_SANDBOX"):
            with self.subTest(name=name):
                err = self.refused("--say", "north", "--yes", **{name: "1"})
                self.assertIn(name, err)
        self.assertEqual(self.tty_log, [])

    def test_answer_yes_refused_under_a_codex_ancestor(self):
        for agent in ("codex", "Codex", "/opt/x/bin/codex", "-codex"):
            with self.subTest(agent=agent):
                self.host(["zsh", agent, "login"])
                err = self.refused("--pick", "North gate", "--yes")
                self.assertIn("`codex`", err)
        self.assertEqual(self.tty_log, [])

    def test_a_person_with_no_agents_mark_passes_on(self):
        self.host(["zsh", "codexbar", "login"])
        rc, out, err = self.answer("--say", "north", "--yes", MYCODEX_X="1", CODEXX="1")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.started, [[self.exe, inbox.WRITER, "3", "--say=north", "--yes"]])


class CopiesAreEqual(unittest.TestCase):

    def test_r2_the_three_copies_of_the_lists_are_equal(self):
        top = _top()
        seen = {rel: _lists(os.path.join(top, rel), names) for rel, names in COPIES.items()}
        self.assertEqual(len(set(seen.values())), 1, seen)
        lists = next(iter(seen.values()))
        self.assertIn("CODEX_", lists[1])
        self.assertIn("codex", lists[3])


if __name__ == "__main__":
    unittest.main()
