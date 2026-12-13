"""The export's words: no tracked file under `plugin/` or `docs/` tells a user to run the ledger
tool's export, since a ledger already moved needs none and a new statement is written with
`agentik spec propose`; `adopt` still reads an export already written, as before: its module
differs from the earlier release's in its docstring and its refusal's words alone.
"""

import ast
import os
import subprocess

from tests.test_s2_intake import ROOT, Temp
from tests.test_s4c_lint_proposals import BEFORE

ADOPT = os.path.join("plugin", "lib", "spec", "adopt.py")
RUN_THE_EXPORT = "statements --export"


def shape(source):
    """The module's tree with its docstring and the refusal that names the export FILE blank."""
    tree = ast.parse(source)
    tree.body = tree.body[1:]
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and node.value.startswith("name the export FILE"):
            node.value = ""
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
        p = self.git("show", "%s:%s" % (BEFORE, ADOPT))
        if p.returncode != 0:
            self.skipTest("the history holds no commit %s" % BEFORE[:12])
        with open(os.path.join(ROOT, ADOPT), encoding="utf-8") as fh:
            now = fh.read()
        self.assertEqual(shape(now), shape(p.stdout.decode("utf-8")))
        self.assertIn("agentik spec propose", now)
