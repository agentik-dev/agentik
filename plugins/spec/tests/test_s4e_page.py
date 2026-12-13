"""Packet s4e-accept-check, the surface: the store's page names `accept`'s allocation line in
its three forms, the allocation's page says where `accept` runs the check, `accept`'s help
names the line, and no tracked file under `plugin/` or `docs/` says the check is not built.
"""

import os
import re
import subprocess
import unittest

from tests.test_s4d_status_page import doc, section

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAUNCHER = os.path.join(ROOT, "plugin", "bin", "agentik-spec")
NOT_BUILT = re.compile(r"check is not built|not built in this version")


class TheSurface(unittest.TestCase):
    def test_no_tracked_file_under_plugin_or_docs_says_the_check_is_not_built(self):
        names = subprocess.run(["git", "-C", ROOT, "ls-files", "-z", "plugin", "docs"],
                               stdout=subprocess.PIPE, check=True, timeout=30,
                               env={"PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1",
                                    "GIT_CONFIG_GLOBAL": os.devnull}).stdout
        files = [n for n in names.decode("utf-8").split("\0") if n]
        self.assertTrue(files)
        for name in files:
            with open(os.path.join(ROOT, name), "rb") as fh:
                text = fh.read().decode("utf-8", "replace")
            with self.subTest(name=name):
                self.assertIsNone(NOT_BUILT.search(text))

    def test_the_store_page_holds_the_three_forms(self):
        part = section(doc("spec-store.md"), "The verbs")
        for words in ("### The allocation's line",
                      "accept: allocation: suspect by this batch: <key> <id> <id>, <key> <id>; "
                      "<n> owed; agentik spec allocation --check",
                      "accept: allocation: no id made suspect; <n> owed; agentik spec "
                      "allocation --check",
                      "accept: allocation: not checked: <the reader's words>; agentik spec "
                      "allocation --check",
                      "The line refuses\nnothing", "`accept --preview` prints the same line"):
            with self.subTest(words=words):
                self.assertIn(words, part)

    def test_the_allocation_page_says_where_accept_runs_the_check(self):
        page = doc("spec-allocation.md")
        self.assertIn("`accept` runs this check too, after its write", section(page, "The check"))
        self.assertNotIn("accept", section(page, "Not built yet"))
        self.assertIn("A check of the choices a line names.", section(page, "Not built yet"))

    def test_accepts_help_names_the_line(self):
        p = subprocess.run([LAUNCHER, "accept", "--help"], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=60, stdin=subprocess.DEVNULL)
        self.assertEqual(p.returncode, 0, p.stderr)
        help_ = p.stdout.decode("utf-8")
        for words in ("accept: allocation: suspect by this batch:", "not checked:",
                      "The line refuses nothing; --preview prints it too."):
            with self.subTest(words=words):
                self.assertIn(words, help_)
        part = help_[help_.index("After the write"):].split("\n")[:5]
        self.assertTrue(all(len(x) <= 80 for x in part), part)
