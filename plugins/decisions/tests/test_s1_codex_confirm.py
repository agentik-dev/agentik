"""Row s1-codex-owner-confirm: a Codex session is never taken for the owner.

R1: the session test that refuses an owner's confirmation to an agent (batch accept, `reply
--yes`, the code's use) counts Codex as an agent: a variable of the prefix `CODEX_` and a process
named `codex`, case folded. R2: the lists are copied in three plugins, since no plugin imports
another's module; this test holds the three copies equal, and runs in each plugin's suite."""
import ast
import os
import unittest

from decisions import batchaccept

PERSON = ["zsh", "login", "launchd"]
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


class CodexIsAnAgent(unittest.TestCase):

    def test_a_codex_variable_is_an_agents_session(self):
        for var in ("CODEX_THREAD_ID", "CODEX_HOME", "CODEX_SANDBOX"):
            with self.subTest(var=var):
                why = batchaccept.in_session({"HOME": "/h", var: "x"}, lambda: PERSON)
                self.assertEqual(why, "the environment holds %s" % var)

    def test_a_codex_ancestor_is_an_agents_session(self):
        for name in ("codex", "Codex", "/opt/x/bin/codex", "-codex"):
            with self.subTest(name=name):
                why = batchaccept.in_session({"HOME": "/h"}, lambda: ["zsh", name, "launchd"])
                self.assertEqual(why, "an ancestor process is `codex`")

    def test_a_person_with_no_agents_mark_passes(self):
        env = {"HOME": "/h", "MYCODEX_X": "1", "CODEXX": "1"}
        self.assertIsNone(batchaccept.in_session(env, lambda: PERSON + ["codexbar"]))

    def test_a_codex_script_under_an_interpreter_is_hosted(self):
        self.assertEqual(batchaccept.hosted(["node", "/opt/x/bin/codex"]), "codex")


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
