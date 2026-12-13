"""The worked example of docs/spec-proof.md: every whole file of the store page's example and
of this page's is written into a temp checkout, and each command the page shows prints the
lines the page shows under it."""

import io
import os
import re
import shlex
import subprocess
import tempfile

from spec import cli
from tests.sb2_fixture import Hermetic, git

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORE_PAGE = os.path.join(ROOT, "docs", "spec-store.md")
PROOF_PAGE = os.path.join(ROOT, "docs", "spec-proof.md")
FILE = re.compile(r"^File `([^`]+)`:\n\n```[a-z]*\n(.*?)^```\n", re.MULTILINE | re.DOTALL)
CONSOLE = re.compile(r"^```console\n(.*?)^```\n", re.MULTILINE | re.DOTALL)
TOOL = ["agentik", "spec"]


def page(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def commands(text):
    """(argv, the lines printed) for each `$ ` line of the page's console blocks."""
    found = []
    for block in CONSOLE.findall(text):
        for line in block.splitlines(keepends=True):
            if line.startswith("$ "):
                found.append((shlex.split(line[2:]), []))
            else:
                found[-1][1].append(line)
    return [(argv, "".join(lines)) for argv, lines in found]


class ThePage(Hermetic):

    def setUp(self):
        super().setUp()
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="spec-page-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", tmp])
        self.addCleanup(os.chdir, os.getcwd())
        self.repo = os.path.join(tmp, "spoold")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        os.chdir(self.repo)
        os.environ["AGENTIK_SPEC_DATE"] = "2026-12-02"

    def write(self, files):
        for name, text in files:
            path = os.path.join(self.repo, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(text)

    def test_each_command_prints_what_the_page_shows(self):
        stored, proof = FILE.findall(page(STORE_PAGE)), FILE.findall(page(PROOF_PAGE))
        self.assertEqual([name for name, _ in proof], ["features/diag.feature", "report.json"])
        self.write(stored)
        git(self.repo, "add", "SPEC.md", "spec")
        git(self.repo, "commit", "-q", "-m", "the store")
        self.write(proof)
        git(self.repo, "add", "features")
        git(self.repo, "commit", "-q", "-m", "the feature")
        shown = commands(page(PROOF_PAGE))
        self.assertEqual(len(shown), 6)
        for argv, expected in shown:
            with self.subTest(argv=argv):
                self.assertEqual(argv[:2], TOOL)
                out, err = io.StringIO(), io.StringIO()
                code = cli.main(argv[2:], out=out, err=err)
                self.assertEqual((code, out.getvalue() + err.getvalue()), (0, expected))
