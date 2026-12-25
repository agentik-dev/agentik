"""The export's words: no tracked file under `plugin/` or `docs/` tells a user to run the ledger
tool's export, since a ledger already moved needs none and a new statement is written with
`agentik spec propose`; `adopt` still reads an export already written, as before: its module
differs from the earlier release's in its docstring, its refusal's words and row sp3's two
changes alone. The comparison leaves out, on both sides, sp3's R4 (`texts_of`'s docstring and
its statements for `.gitattributes`, between the append of `SPEC.md` and the return) and sp3's
R5 (the one statement `st.from_component(store, "adopt")` in `cmd_adopt`); the two are held by
`tests/test_sp3_attributes_cover.py`.
"""

import ast
import os
import subprocess

from tests.test_s2_intake import ROOT, Temp
from tests.test_s4c_lint_proposals import BEFORE

ADOPT = os.path.join("plugin", "lib", "spec", "adopt.py")
RUN_THE_EXPORT = "statements --export"
# sp3's R4: in `texts_of`, the statements after this one and before the return.
LAST_TEXT = ast.dump(ast.parse("texts.append((store.view, move.view))").body[0])
# sp3's R5: this one statement in `cmd_adopt`.
FROM_COMPONENT = ast.dump(ast.parse('st.from_component(store, "adopt")').body[0])


def function(tree, name):
    found = [node for node in tree.body
             if isinstance(node, ast.FunctionDef) and node.name == name]
    assert len(found) == 1, "%d functions %s" % (len(found), name)
    return found[0]


def leave_out_sp3(tree):
    """Take sp3's R4 and R5 out of the module's tree, as named in the module's docstring."""
    texts_of = function(tree, "texts_of")
    body = texts_of.body
    assert isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant), \
        "texts_of has no docstring"
    last = [i for i, node in enumerate(body) if ast.dump(node) == LAST_TEXT]
    assert len(last) == 1 and isinstance(body[-1], ast.Return), "texts_of's shape moved"
    texts_of.body = body[1:last[0] + 1] + body[-1:]
    cmd_adopt = function(tree, "cmd_adopt")
    cmd_adopt.body = [node for node in cmd_adopt.body if ast.dump(node) != FROM_COMPONENT]


def shape(source):
    """The module's tree with its docstring, the refusal that names the export FILE, and sp3's
    R4 and R5 left out."""
    tree = ast.parse(source)
    tree.body = tree.body[1:]
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and node.value.startswith("name the export FILE"):
            node.value = ""
    leave_out_sp3(tree)
    return ast.dump(tree)


class TheExportsWords(Temp):
    def git(self, *argv):
        return subprocess.run(["git", "-C", ROOT] + list(argv), env=self.env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=30)

    def test_no_tracked_file_under_plugin_or_docs_says_to_run_the_export(self):
        p = self.git("ls-files", "plugin", "docs")
        if p.returncode != 0:
            self.skipTest("no git checkout")
        for name in p.stdout.decode("utf-8").splitlines():
            with open(os.path.join(ROOT, name), "rb") as fh:
                self.assertNotIn(RUN_THE_EXPORT.encode(), fh.read(), name)

    def test_adopt_reads_as_the_earlier_release_did(self):
        """Equal but for the docstrings, the refusal's words and sp3's R4 and R5."""
        p = self.git("show", "%s:%s" % (BEFORE, ADOPT))
        if p.returncode != 0:
            self.skipTest("the history holds no commit %s" % BEFORE[:12])
        with open(os.path.join(ROOT, ADOPT), encoding="utf-8") as fh:
            now = fh.read()
        self.assertEqual(shape(now), shape(p.stdout.decode("utf-8")))
        self.assertIn("agentik spec propose", now)
