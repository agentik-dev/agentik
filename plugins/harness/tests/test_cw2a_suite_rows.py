"""Row cw2a-suite-rows: the shared wish-list rows n233 and n291 to n320 taken in `plugin/lib/agentik_suite/`."""

import io
import os
import shlex
import shutil
import tempfile
import unittest
from pathlib import Path

from agentik_suite import apply, prog, remove, scrub
from agentik_suite import term
from agentik_suite.cli import main as suite_main

REPO_ROOT = Path(__file__).resolve().parents[1]
LIB = REPO_ROOT / "plugin" / "lib"
SYSTEM_PATH = "/usr/bin:/bin"


class Base(unittest.TestCase):

    def setUp(self):
        super().setUp()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="cw2a-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.stubs = os.path.join(self.tmp, "stubs")
        self.work = os.path.join(self.tmp, "work")
        for d in (self.home, self.stubs, self.work):
            os.makedirs(d)

    def env(self):
        return {
            "HOME": self.home,
            "PATH": ":".join([self.stubs, SYSTEM_PATH]),
            "XDG_CACHE_HOME": os.path.join(self.tmp, "cache"),
            "XDG_STATE_HOME": os.path.join(self.tmp, "state"),
            "XDG_CONFIG_HOME": os.path.join(self.tmp, "config"),
            "AGENTIK_SKIP_SOURCE_PULL": "1",
        }

    def inproc(self, *args):
        out, err = io.StringIO(), io.StringIO()
        old = os.getcwd()
        os.chdir(self.work)
        try:
            rc = suite_main(list(args), env=self.env(), out=out, err=err)
        finally:
            os.chdir(old)
        return rc, out.getvalue(), err.getvalue()


class N300FailedUninstallMarked(Base):

    def test_failed_command_row_is_not_ok(self):
        out, err = io.StringIO(), io.StringIO()
        r = object.__new__(remove.Remove)
        r.t = term.Term(env={"TERM": "xterm-256color"}, out=out, err=err)
        r.o, r.slots, r.tools, r.remedy, r.retry = {"json": False}, {}, [], None, ""
        r.shown = lambda p: p
        command = "claude plugin uninstall demo@agentik --keep-data"
        result = {"exit": 1, "last": "boom", "why": None, "wall": None}
        ran = [{"n": 1, "command": command, "exit": 1}]
        r.close(1, apply._failure(command, result), ran, [], [], [], [])
        row = [l for l in out.getvalue().splitlines() if command in l]
        self.assertTrue(row, out.getvalue())
        self.assertNotIn("✓", row[0])
        self.assertIn("✗", row[0])


class N302EscapeOnlyLastLine(Base):

    def test_escape_only_line_is_not_the_last(self):
        res = apply.execute("/bin/sh -c " + shlex.quote(r"printf 'boom\n\033[0m\n'; exit 1"), self.env())
        self.assertEqual(res["exit"], 1)
        self.assertEqual(res["last"], "boom")

    def test_escape_only_output_is_silent(self):
        res = apply.execute("/bin/sh -c " + shlex.quote(r"printf '\033[0m\n'; exit 1"), self.env())
        self.assertEqual(res["last"], "")


class N305DeadRecordsKeys(unittest.TestCase):

    def test_doctor_records_keys_gone(self):
        text = (LIB / "agentik_term" / "messages.md").read_text(encoding="utf-8")
        self.assertNotIn("`doctor.records.", text)


class N315PublicNameInAnotherCase(Base):

    def test_marketplace_part_compared_case_folded(self):
        public = {"marketplace": "agentik", "tools": {"respeak": {}}}
        tree = {"sources": {"respeak": "respeak@Agentik", "other": "zipkit@acme"}}
        found = scrub._sources(self.env(), self.home, public, tree)["sources"]
        self.assertNotIn("Agentik", found)
        self.assertIn("acme", found)
        self.assertIn("zipkit@acme", found)
        # the whole public id in another case is the public tool, no source (review 1 F1)
        self.assertNotIn("respeak@Agentik", found)

    def test_installed_id_in_another_case_is_public(self):
        base = os.path.join(self.home, ".claude", "plugins")
        os.makedirs(base)
        with open(os.path.join(base, "installed_plugins.json"), "w", encoding="utf-8") as fh:
            fh.write('{"plugins": {"respeak@Agentik": [{"version": "1.0.0"}],'
                     ' "zipkit@acme": [{"version": "2.0.0"}]}}')
        public = {"marketplace": "agentik", "tools": {"respeak": {}}}
        found = scrub._sources(self.env(), self.home, public, {})["sources"]
        self.assertNotIn("respeak@Agentik", found)
        self.assertIn("zipkit@acme", found)

    def test_review_probe_public_install_line_kept(self):
        public = {"marketplace": "agentik", "tools": {"respeak": "agentik-dev/agentik-respeak",
                                                      "zipkit": "agentik-dev/agentik-zipkit"}}
        tree = {"sources": {"respeak": "respeak@Agentik"}}
        src = scrub._sources({"HOME": self.home}, self.home, public, tree)
        self.assertEqual(src["sources"], [])
        m = scrub.build(public, home=self.home, **src)
        text = "install with: claude plugin install respeak@agentik, and zipkit@agentik too"
        self.assertEqual(scrub.scrub(text, m)[0], text)


class N319FlagNamedWhole(Base):

    def test_bare_inbox_names_the_whole_word(self):
        for word in ("--pick=", "--say=x", "--pick=x"):
            rc, out, err = self.inproc("inbox", word)
            self.assertEqual(rc, 2, err)
            self.assertIn(word + " is not a flag of inbox", err, err)


class N320EmptyAnswerIsNone(Base):

    def test_empty_value_refused_as_none(self):
        for words in (("--pick=",), ("--say", ""), ("--say=",), ("--say", " "), ("--say= \t",),
                      ("--pick", " ")):
            rc, out, err = self.inproc("inbox", "answer", "demo", "1", *words)
            self.assertEqual(rc, 2, err)
            self.assertIn("give the answer as --pick", err, (words, err))


class N299DoorAnswerPublic(Base):

    def test_typed_starts(self):
        path = os.path.join(self.stubs, "demo")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\nexit 0\n")
        os.chmod(path, 0o755)
        env = self.env()
        self.assertTrue(prog.typed_starts("demo", self.work, env, "demo"))
        self.assertTrue(prog.typed_starts(path, self.work, env, "demo"))
        self.assertFalse(prog.typed_starts("other", self.work, env, "demo"))

    def test_cli_uses_no_private_prog_helper(self):
        text = (LIB / "agentik_suite" / "cli.py").read_text(encoding="utf-8")
        self.assertNotIn("prog._names", text)
        self.assertNotIn("prog._on_path", text)


if __name__ == "__main__":
    unittest.main()
