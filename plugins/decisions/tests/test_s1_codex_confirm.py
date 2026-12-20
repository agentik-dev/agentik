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


# R4: the rule for an interpreter's script, one rule in the three copies
RULE = ("_base", "_interpreter", "_scripts", "hosted")


def _rule(path):
    """Each of RULE's functions in path, its docstring and annotations dropped and its own names
    renamed in the order they first appear, dumped: equal dumps are one rule."""
    with open(path, encoding="utf-8") as fh:
        body = ast.parse(fh.read()).body
    found = {}
    for node in body:
        if isinstance(node, ast.FunctionDef) and node.name in RULE:
            if ast.get_docstring(node) is not None:
                node.body = node.body[1:]
            node.returns, own = None, {}
            for sub in ast.walk(node):
                if isinstance(sub, ast.arg):
                    sub.annotation = None
                    own.setdefault(sub.arg, "v%d" % len(own))
                elif isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store):
                    own.setdefault(sub.id, "v%d" % len(own))
            for sub in ast.walk(node):
                if isinstance(sub, ast.arg):
                    sub.arg = own[sub.arg]
                elif isinstance(sub, ast.Name) and sub.id in own:
                    sub.id = own[sub.id]
            found[node.name] = ast.dump(node)
    if set(found) != set(RULE):
        raise AssertionError("%s holds %s" % (path, sorted(found)))
    return tuple(found[n] for n in RULE)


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
        for var in ("CODEX_THREAD_ID", "CODEX_SANDBOX"):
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

    def test_r5_a_persons_codex_home_passes(self):
        """R5: `CODEX_HOME` is set in a person's shell as `CLAUDE_CONFIG_DIR` is."""
        self.assertIsNone(batchaccept.in_session({"HOME": "/h", "CODEX_HOME": "/x"},
                                                 lambda: PERSON))
        why = batchaccept.in_session({"CODEX_HOME": "/x", "CODEX_THREAD_ID": "t"}, lambda: PERSON)
        self.assertEqual(why, "the environment holds CODEX_THREAD_ID")

    def test_a_codex_script_under_an_interpreter_is_hosted(self):
        self.assertEqual(batchaccept.hosted(["node", "/opt/x/bin/codex"]), "codex")


class CopiesAreEqual(unittest.TestCase):

    def test_r4_the_three_copies_of_the_interpreter_rule_are_one(self):
        top = _top()
        seen = {rel: _rule(os.path.join(top, rel)) for rel in COPIES}
        self.assertEqual(len(set(seen.values())), 1, seen)

    def test_r2_the_three_copies_of_the_lists_are_equal(self):
        top = _top()
        seen = {rel: _lists(os.path.join(top, rel), names) for rel, names in COPIES.items()}
        self.assertEqual(len(set(seen.values())), 1, seen)
        lists = next(iter(seen.values()))
        self.assertIn("CODEX_", lists[1])
        self.assertIn("codex", lists[3])


if __name__ == "__main__":
    unittest.main()
