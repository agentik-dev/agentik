"""The worked example of docs/spec-adopt.md: its fixture export is copied into a temp checkout,
and each command the page shows prints the lines the page shows under it; the store then holds
the files the page names."""

import io
import os
import re
import shlex
import shutil
import subprocess
import tempfile

from spec import cli, speclog
from tests.sb2_fixture import Hermetic, git

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADOPT_PAGE = os.path.join(ROOT, "docs", "spec-adopt.md")
CONSOLE = re.compile(r"^```console\n(.*?)^```\n", re.MULTILINE | re.DOTALL)
FIXTURE = re.compile(r"The fixture `(tests/fixtures/[^`]+)`")
TOOL = ["agentik", "spec"]


def page(path):
    with open(path, encoding="utf-8", newline="") as handle:
        return handle.read()


def example(text):
    """The page's worked example, from its heading on."""
    return text.split("\n## A worked example\n", 1)[1]


def commands(text):
    """(argv, the lines printed) for each `$ ` line of the console blocks of `text`; a line is
    read up to `\\n` alone."""
    found = []
    for block in CONSOLE.findall(text):
        for line in block.split("\n")[:-1]:
            if line.startswith("$ "):
                found.append((shlex.split(line[2:]), []))
            else:
                found[-1][1].append(line + "\n")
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

    def test_each_command_prints_what_the_page_shows(self):
        text = example(page(ADOPT_PAGE))
        fixtures = FIXTURE.findall(text)
        self.assertEqual(fixtures, ["tests/fixtures/export-one-milestone.json"])
        shown = commands(text)
        self.assertEqual([argv[:3] for argv, _ in shown],
                         [TOOL + ["adopt"], TOOL + ["log"]])
        # the export sits beside the checkout's files, by the name the page's command gives
        shutil.copyfile(os.path.join(ROOT, fixtures[0]),
                        os.path.join(self.repo, shown[0][0][3]))
        for argv, expected in shown:
            with self.subTest(argv=argv):
                out, err = io.StringIO(), io.StringIO()
                code = cli.main(argv[2:], out=out, err=err)
                self.assertEqual((code, out.getvalue() + err.getvalue()), (0, expected))

    def test_the_store_holds_what_the_page_names(self):
        text = example(page(ADOPT_PAGE))
        shutil.copyfile(os.path.join(ROOT, "tests", "fixtures", "export-one-milestone.json"),
                        os.path.join(self.repo, "export-one-milestone.json"))
        self.assertEqual(cli.main(["adopt", "export-one-milestone.json"], out=io.StringIO(),
                                  err=io.StringIO()), 0)
        named = re.search(r"The store holds `(spec/[^`]+)`, three log lines", text)
        self.assertIsNotNone(named, "the page names the record and the log's lines")
        self.assertEqual(sorted(os.listdir(os.path.join(self.repo, "spec"))),
                         sorted([os.path.basename(named.group(1)), speclog.LOG]))
        events = speclog.read(os.path.join(self.repo, "spec", speclog.LOG))
        self.assertEqual([event["event"] for event in events],
                         [speclog.ADOPT, "milestone-open", "milestone-accept"])
        self.assertTrue(os.path.isfile(os.path.join(self.repo, "SPEC.md")))
        self.assertIn("whose next draft is spec record 2.", text)
        self.assertIn("\nfirst-number: 2\n", page(os.path.join(self.repo, "SPEC.md")))
