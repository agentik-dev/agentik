"""d45 (design/packets/d45-format-guard.md): every verb that reads a ledger exits 2, writes
nothing and says one sentence when the ledger's front matter names a `format:` this version
does not read. Two fixtures stand for a format-2 ledger: shape A (`## In force`, an area, a
dotted line) and shape B (the same with a `## Proposed` heading and a line under it). Each case
runs in a temp HOME and a temp repo made by `git init`; the names in them are made up."""

import io
import json
import os
import re
import subprocess
import tempfile

import decisions
from decisions import doctor, ledger
from decisions.common import VERSION
from tests.hermetic import Hermetic

BLOCK = ("<!-- BEGIN GENERATED: decisions -->\n"
         "Generated from `DECISIONS.md` by `agentik decisions render`; edit the ledger and "
         "rerun it, never this block.\n"
         "<!-- END GENERATED: decisions -->\n")
SHAPE_A = ("---\nformat: 2\n---\n# Decisions\n\n## In force\n\n### Transport\n\n"
           "- 9.1 **The ferry runs hourly.** See the record. (2026-12-01; the sample)\n")
SHAPE_B = SHAPE_A + ("\n## Proposed\n\n8. **A night ferry.** The ferry also runs at night. "
                     "(proposed 2026-12-02; OPEN-QUESTIONS.md)\n")
QUESTIONS = """# Decisions for the owner (the sample)

## 8. A night ferry

**Where things stand.** The ferry runs by day alone.

**The choice.** Run it at night as well, or stay by day?

**What each answer sets in motion.**

- **Both (Recommended).** The ferry also runs at night.
- **Day.** Only the day ferry runs.

**Recommendation.** The ferry also runs at night.

**Your answer:**
"""
EMPTY = "# Decisions\n\n## In force\n\n## Proposed\n\n## Superseded\n"
NEW = ["new", "--title", "Indent", "--stands", "Files mix both.", "--choice", "Which indent?",
       "--option", "Spaces: all files move to four spaces", "--option",
       "Tabs: all files move to tabs", "--recommend", "Spaces: most files use them."]
TAIL = ": format 2 is not read by agentik-decisions %s; install a version that reads it" % VERSION
SENTENCE = re.compile(r"\S*DECISIONS\.md" + re.escape(TAIL))
# s4f1 R1: a verb on a format-2 file with no `decisions/` beside it names the missing folder
FOLDERLESS = re.compile(r"\S*DECISIONS\.md: format 2 reads its ADRs from \S*decisions/, and "
                        r"there is no such folder")


def snapshot(*roots):
    """Every file under each root, `.git` aside, by its path and bytes."""
    found = {}
    for root in roots:
        for folder, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d != ".git"]
            for name in files:
                path = os.path.join(folder, name)
                with open(path, "rb") as handle:
                    found[path] = handle.read()
    return found


class Base(Hermetic):

    def setUp(self):
        super().setUp()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="decisions-d45-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", self.tmp])
        here = os.getcwd()
        self.addCleanup(os.chdir, here)

    def repo(self, name, ledger_text, folder=None):
        """A git repo `name` under `folder` (else the temp root) holding the ledger
        `ledger_text`, OPEN-QUESTIONS.md and a CLAUDE.md with a generated block; cwd moves in."""
        repo = os.path.join(folder or self.tmp, name)
        os.makedirs(repo)
        subprocess.run(["git", "-C", repo, "init", "-q"], check=True)
        for file, text in (("DECISIONS.md", ledger_text), ("OPEN-QUESTIONS.md", QUESTIONS),
                           ("CLAUDE.md", "# Orchard\n\n" + BLOCK)):
            if text is not None:
                self.write(os.path.join(repo, file), text)
        os.chdir(repo)
        return repo

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        code = decisions.main(["--no-input"] + list(argv), out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def refused(self, argv, roots):
        """`argv` exits 2 with s4f1 R1's sentence and every file under `roots` is unchanged."""
        before = snapshot(*roots)
        code, out, err = self.run_cli(*argv)
        said = " ".join((out + err).split())
        with self.subTest(argv=argv):
            self.assertEqual(code, 2, said)
            self.assertRegex(said, FOLDERLESS)
            self.assertEqual(snapshot(*roots), before)


class FormatOf(Base):

    def test_r1_format_of(self):
        cases = [("# Decisions\n", "1"),
                 ("---\nformat: 2\n# Decisions\n", "1"),
                 ("---\nstatus: current\n---\n# Decisions\n", "1"),
                 ("---\nformat: 1\n---\n# Decisions\n", "1"),
                 ("---\nformat: 2\n---\n# Decisions\n", "2"),
                 ('---\nformat: "2"\n---\n# Decisions\n', "2"),
                 ("---\nformat:\n---\n# Decisions\n", "(empty)"),
                 ("---\nstatus: current\n---\nformat: 2\n# Decisions\n", "1")]
        for text, want in cases:
            with self.subTest(text=text):
                self.assertEqual(str(ledger.format_of(text)), want)

    def test_r1_first_key_and_quotes(self):
        self.assertEqual(ledger.format_of("---\nformat: 3\nformat: 1\n---\n"), "3")
        self.assertEqual(ledger.format_of("---\nformat: '2'  \n---\n"), "2")
        self.assertEqual(ledger.format_of("---\nformats: 2\n---\n"), "1")
        self.assertEqual(ledger.format_of("---\n  format: 2\n---\n"), "1")


class Refused(Base):

    def test_r2_new(self):
        for shape in (SHAPE_A, SHAPE_B):
            repo = self.repo("orchard-%d" % len(shape), shape)
            self.refused(NEW, [repo, os.environ["HOME"]])

    def test_r2_verbs(self):
        verbs = [["show", "1"], ["find", "ferry"], ["ask"],
                 ["answer", "8", "--pick", "Both", "--source", "me", "--text",
                  "The ferry also runs at night.", "--area", "Transport"],
                 ["render"], ["render", "--check"], ["render", "--lint"],
                 ["reply", "8", "--pick", "Both", "--yes"], ["audit"]]
        for shape in (SHAPE_A, SHAPE_B):
            repo = self.repo("orchard-%d" % len(shape), shape)
            for argv in verbs:
                self.refused(argv, [repo, os.environ["HOME"]])

    def test_r2_named(self):
        repo = self.repo("orchard", None)
        other = os.path.join(self.tmp, "records")
        os.makedirs(other)
        self.write(os.path.join(other, "DECISIONS.md"), SHAPE_A)
        into = os.path.join(self.tmp, "TARGET.md")
        self.write(into, "# Target\n\n" + BLOCK)
        self.refused(["render", "--ledger", os.path.join(other, "DECISIONS.md"), "--into", into],
                     [self.tmp, os.environ["HOME"]])
        folder = os.path.join(self.tmp, "suite")
        os.makedirs(folder)
        self.write(os.path.join(folder, "CLAUDE.md"), "# The suite\n")
        hq = SHAPE_A + "\n### Every session of the tree\n\n- 9.2 **Plain words.** (2026-12-01)\n"
        self.repo("suite-hq", hq, folder)
        self.refused(["render", "--scope", "tree"], [self.tmp, os.environ["HOME"]])
        self.assertTrue(os.path.isdir(repo))


class Doctor(Base):

    def test_r4_doctor(self):
        repo = self.repo("orchard", SHAPE_B)
        status, detail = doctor.check_ledger(None, repo)
        self.assertEqual(status, "fail")
        # c4 R1: a format-2 file with no decisions/ fails with the verbs' line
        self.assertRegex(detail, FOLDERLESS)

    def test_r4_describe_config(self):
        repo = self.repo("orchard", SHAPE_A)
        before = snapshot(repo, os.environ["HOME"])
        code, out, err = self.run_cli("describe", "config", "--json")
        self.assertEqual(code, 2, out + err)
        got = json.loads(out)
        self.assertEqual(got["schema"], "agentik.config/1")
        self.assertFalse(got["ok"])
        self.assertEqual(got["error"]["code"], "refused")
        # e3 R4: a format-2 file with no decisions/ is refused with doctor's line
        self.assertRegex(got["error"]["message"], FOLDERLESS)
        self.assertEqual(snapshot(repo, os.environ["HOME"]), before)


class Kept(Base):

    def test_r5_questions(self):
        for shape in (SHAPE_A, SHAPE_B):
            repo = self.repo("orchard-%d" % len(shape), shape)
            code, out, err = self.run_cli("questions", repo, "--json")
            self.assertEqual(code, 0, err)
            found = [q for r in json.loads(out)["repos"] for q in r["questions"]]
            self.assertEqual([q["n"] for q in found], [8])
            self.assertIsNone(found[0]["proposed"])

    def test_r5_init(self):
        repo = self.repo("orchard", SHAPE_B)
        before = snapshot(repo, os.environ["HOME"])
        code, out, err = self.run_cli("init")
        self.assertEqual(code, 2)
        self.assertIn("a ledger is already at", " ".join((out + err).split()))
        self.assertEqual(snapshot(repo, os.environ["HOME"]), before)

    def test_r5_init_reads_no_format_2(self):
        # a CLAUDE.md with no block: today's init lints the ledger and writes the block
        repo = self.repo("orchard", SHAPE_A)
        self.write(os.path.join(repo, "CLAUDE.md"), "# Orchard\n")
        before = snapshot(repo, os.environ["HOME"])
        code, out, err = self.run_cli("init")
        self.assertEqual(code, 2, out + err)
        self.assertEqual(snapshot(repo, os.environ["HOME"]), before)


class FormatOne(Base):

    def test_format1(self):
        for head in ("---\nformat: 1\n---\n", "---\nstatus: current\nupdated: 2026-12-01\n---\n",
                     ""):
            repo = self.repo("orchard-%d" % len(head), None)
            os.remove(os.path.join(repo, "OPEN-QUESTIONS.md"))
            os.remove(os.path.join(repo, "CLAUDE.md"))
            code, out, err = self.run_cli("init")
            self.assertEqual(code, 0, out + err)
            path = os.path.join(repo, "DECISIONS.md")
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            self.write(path, head + text)
            with self.subTest(head=head):
                code, out, err = self.run_cli("render", "--check")
                self.assertEqual(code, 0, out + err)
                code, out, err = self.run_cli(*NEW)
                self.assertEqual(code, 0, out + err)
                with open(path, encoding="utf-8") as handle:
                    self.assertTrue(handle.read().startswith(head + "# Decisions"))


class ReviewOne(Base):
    """Fix round 1 of review 1: F1 (a YAML comment after the value) and F2 (a byte-order
    mark before the opening `---`)."""

    def test_f1_comment_after_the_value(self):
        cases = [("format: 1 # note", "1"), ('format: "1" # c', "1"), ("format: 2 # note", "2"),
                 ("format: '1'\t# c", "1"), ('format: "2 # x"', "2 # x"),
                 ("format: # only a comment", "(empty)"), ("format: 2#x", "2#x")]
        for line, want in cases:
            with self.subTest(line=line):
                self.assertEqual(ledger.format_of("---\n%s\n---\n# Decisions\n" % line), want)

    def test_f1_commented_format_1_is_read(self):
        repo = self.repo("orchard", None)
        os.remove(os.path.join(repo, "OPEN-QUESTIONS.md"))
        os.remove(os.path.join(repo, "CLAUDE.md"))
        self.assertEqual(self.run_cli("init")[0], 0)
        path = os.path.join(repo, "DECISIONS.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.write(path, "---\nformat: 1 # the sample\n---\n" + text)
        code, out, err = self.run_cli(*NEW)
        self.assertEqual(code, 0, out + err)

    def test_f2_byte_order_mark(self):
        self.assertEqual(ledger.format_of("﻿---\nformat: 2\n---\n# Decisions\n"), "2")
        self.assertEqual(ledger.format_of("﻿﻿---\nformat: 2\n---\n"), "1")
        repo = self.repo("orchard", "﻿" + SHAPE_B)
        self.refused(NEW, [repo, os.environ["HOME"]])

    def test_f2_format1_with_a_mark_as_at_main(self):
        # parse does not see a front matter behind the mark; the review's d4.py case
        repo = self.repo("orchard", None)
        os.remove(os.path.join(repo, "OPEN-QUESTIONS.md"))
        os.remove(os.path.join(repo, "CLAUDE.md"))
        self.assertEqual(self.run_cli("init")[0], 0)
        path = os.path.join(repo, "DECISIONS.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.write(path, "﻿---\nformat: 1\nstatus: current\n---\n" + text)
        self.assertEqual(self.run_cli("render", "--check")[0], 0)
        code, out, err = self.run_cli(*NEW)
        self.assertEqual(code, 0, out + err)
        with open(path, encoding="utf-8") as handle:
            self.assertTrue(handle.read().startswith("﻿---\nformat: 1\n"))
