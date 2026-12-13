"""A first `propose` makes the spec store in a checkout whose `decisions/` folder holds the
ledger tool's records, as it does in a checkout with no ledger, and opens nothing under that
folder. `adopt` in a checkout where `propose` already made a store refuses as for any store.

Each verb runs as a child process in a temp home, inside a git repository the test makes under
its temp folder, with the user's git configuration switched off. The records are made up.
"""

import os
import re
import subprocess

from tests.test_sb1_store import LAUNCHER, ROOT, Temp
from tests.test_sb3_adopt import NINE

PROPOSE = ("propose", "--title", "Dumps name their size", "--area", "Transport",
           "--statement", "`spoold` MUST name a dump's size in its first line.")
RECORDS = {
    "0001-build-output.md": "# ADR 1: Build output\n\nThe build writes one archive.\n",
    "0002-exit-codes.md": "# ADR 2: Exit codes\n\nA usage error exits 2.\n",
    "0003-the-settings-file.md": "# ADR 3: The settings file\n\nThe settings file is TOML.\n",
}
LOG = '{"event":"accept","adr":1}\n{"event":"accept","adr":2}\n{"event":"accept","adr":3}\n'
PHRASES = ("starts its spec store by", "starts its store by", "it starts by adopt")


class Beside(Temp):
    def ledger(self, top=None):
        folder = os.path.join(top or self.repo, "decisions")
        os.makedirs(os.path.join(folder, "proposed"))
        for name, text in RECORDS.items():
            with open(os.path.join(folder, name), "wb") as fh:
                fh.write(text.encode("utf-8"))
        with open(os.path.join(folder, "log.jsonl"), "wb") as fh:
            fh.write(LOG.encode("utf-8"))
        return folder

    def store_of(self, top):
        """The checkout's listing without its ledger folder."""
        found = {k: v for k, v in self.listing(top).items() if not k.startswith("decisions/")}
        found["./"] = [name for name in found["./"] if name != "decisions"]
        return found

    def made(self):
        self.assertTrue(os.path.isfile(self.path("SPEC.md")))
        self.assertIn("spec/log.jsonl merge=union", self.read(".gitattributes").split("\n"))
        self.draft(1)


class TheFirstProposeBesideALedger(Beside):
    def test_it_makes_the_store_and_the_next_draft_is_2(self):
        self.ledger()
        said = self.ok(*PROPOSE)
        self.assertIn("propose: made the spec store at", said)
        self.made()
        self.ok("render", "--check")
        self.ok("propose", "--title", "Dumps are bounded", "--area", "Transport")
        self.draft(2)

    def test_a_record_of_mode_0_and_one_not_utf8_are_never_opened(self):
        folder = self.ledger()
        with open(os.path.join(folder, "0004-binary.md"), "wb") as fh:
            fh.write(b"\xff\xfe\x80 not text\n")
        shut = os.path.join(folder, "0002-exit-codes.md")
        os.chmod(shut, 0)
        self.addCleanup(os.chmod, shut, 0o644)
        before = self.listing(folder)
        self.assertIsNone(before["./0002-exit-codes.md"])
        self.ok(*PROPOSE)
        self.made()
        self.assertEqual(self.listing(folder), before)
        self.assertEqual(os.stat(shut).st_mode & 0o777, 0)

    def test_the_store_equals_the_one_made_with_no_ledger(self):
        self.ledger()
        self.ok(*PROPOSE)
        plain = self.checkout("plain")
        p = self.run_tool(*PROPOSE, cwd=plain)
        self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))
        self.assertEqual(self.store_of(self.repo), self.store_of(plain))
        self.assertIn("decisions/", self.listing(self.repo))

    def test_a_ledger_name_that_is_no_listable_folder(self):
        cases = {"a file": lambda path: open(path, "wb").close(),
                 "a link to nothing": lambda path: os.symlink(path + "-gone", path),
                 "a folder that cannot be listed": self.shut_folder}
        for name, make in cases.items():
            with self.subTest(name):
                top = self.checkout(name.replace(" ", "-"))
                make(os.path.join(top, "decisions"))
                p = self.run_tool(*PROPOSE, cwd=top)
                self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))
                self.assertTrue(os.path.isfile(os.path.join(top, "SPEC.md")))

    def shut_folder(self, path):
        os.makedirs(path)
        with open(os.path.join(path, "0001-a.md"), "wb") as fh:
            fh.write(b"# ADR 1: A\n")
        os.chmod(path, 0)
        self.addCleanup(os.chmod, path, 0o755)


class AdoptAfterPropose(Beside):
    def test_adopt_refuses_a_store_propose_made_and_writes_nothing(self):
        self.ledger()
        self.ok(*PROPOSE)
        p = self.refused(["adopt", NINE], 2, "holds a spec store already")
        self.assertIn("and adopt makes one only where none exists; nothing written",
                      p.stderr.decode("utf-8"))


class TheSurface(Temp):
    def test_no_page_or_help_says_propose_is_refused_beside_a_ledger(self):
        names = subprocess.run(["git", "-C", ROOT, "ls-files", "-z", "--", "plugin", "docs",
                                "README.md"], env=self.env, check=True, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, timeout=30).stdout.split(b"\0")
        names = [n.decode("utf-8") for n in names if n]
        self.assertIn("README.md", names)
        for name in names:
            with open(os.path.join(ROOT, name), "rb") as fh:
                text = re.sub(rb"\s+", b" ", fh.read())
            for phrase in PHRASES:
                self.assertFalse(phrase.encode("utf-8") in text, (name, phrase))

    def test_the_help_of_propose_says_where_it_makes_a_store(self):
        p = subprocess.run([LAUNCHER, "propose", "--help"], cwd=self.repo, env=self.env,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        text = " ".join(p.stdout.decode("utf-8").split())
        self.assertIn("Where the checkout holds no spec store it makes one", text)
        self.assertIn("a ledger folder beside it or not", text)
        self.assertNotIn("refused: it starts by adopt", text)
