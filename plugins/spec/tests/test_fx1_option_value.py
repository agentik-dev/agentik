"""An option that takes a value never takes the next option as its value: a value read from
the next word that starts with `--` is exit 2, one line, nothing written; the `--option=VALUE`
form holds a literal value. Each run is a child process in a temp git checkout with a temp
HOME and the user's git configuration switched off."""

import json
import os
import unittest

from tests.test_sb1_store import R1, SOURCE, Temp

TITLE = "Diagnostics go through the admin socket"


def refusal(verb, option, word):
    return ("%s: %s needs a value and the next word is `%s`; write %s=VALUE for a value that "
            "starts with `--`; agentik spec %s --help\n" % (verb, option, word, option, verb))


class Base(Temp):
    def setUp(self):
        Temp.setUp(self)
        self.propose(TITLE, "Transport", R1)
        self.name = os.path.basename(self.draft(1))

    def log(self):
        return [json.loads(line) for line in self.read("spec", "log.jsonl").split("\n")
                if line]

    def refused(self, line, *argv, cwd=None):
        """`argv` is exit 2 with `line` alone on stderr, nothing on stdout, and the checkout
        as it was, draft 1 still in spec/proposed/."""
        before = self.listing()
        p = self.run_tool(*argv, cwd=cwd)
        self.assertEqual(p.returncode, 2, (p.stdout, p.stderr))
        self.assertEqual(p.stderr.decode("utf-8"), line)
        self.assertEqual(p.stdout, b"")
        self.assertEqual(self.listing(), before)
        self.assertEqual(os.listdir(self.path("spec", "proposed")), [self.name])

    def accepted_source(self):
        accepts = [e for e in self.log() if e.get("event") == "accept"]
        self.assertEqual(len(accepts), 1, accepts)
        self.assertEqual(os.listdir(self.path("spec", "proposed")), [])
        return accepts[0]["source"]


class Line1(Base):
    """Section 3 line 1: accept takes no option as the source."""

    def test_accept_source_then_preview(self):
        self.refused(refusal("accept", "--source", "--preview"),
                     "accept", "1", "--source", "--preview")


class Line2(Base):
    """Section 3 line 2: reject takes no option as the reason."""

    def test_reject_reason_then_repo(self):
        self.refused(refusal("reject", "--reason", "--repo"),
                     "reject", "1", "--reason", "--repo")


class Line3(Base):
    """Section 3 line 3: the refusal names the option and the word, where the pin named
    another fault."""

    def test_accept_except_then_preview(self):
        self.refused(refusal("accept", "--except", "--preview"),
                     "accept", "1", "--except", "--preview", "--source", "S")

    def test_propose_title_then_area(self):
        self.refused(refusal("propose", "--title", "--area"),
                     "propose", "--title", "--area", "cli", "--statement", "S")

    def test_adopt_repo_then_preview(self):
        export = os.path.join(self.tmp, "export.jsonl")
        with open(export, "wb") as fh:
            fh.write(b"")
        self.refused(refusal("adopt", "--repo", "--preview"),
                     "adopt", export, "--repo", "--preview")

    def test_the_word_is_shown_through_the_shown_form(self):
        self.refused(refusal("accept", "--source", "--x?"),
                     "accept", "1", "--source", "--x\n")


class Line4(Base):
    """Section 3 line 4: the `=` form is literal, and one `-` is a value as before."""

    def test_accept_source_equals_preview(self):
        self.ok("accept", "1", "--source=--preview")
        self.assertEqual(self.accepted_source(), "--preview")

    def test_accept_source_one_dash(self):
        self.ok("accept", "1", "--source", "-x")
        self.assertEqual(self.accepted_source(), "-x")


class Line5(Base):
    """Section 3 line 5: the other refusals are the pin's."""

    def test_accept_source_at_the_end(self):
        self.refused("accept: --source needs a value; agentik spec accept --help\n",
                     "accept", "1", "--source")

    def test_accept_preview_then_source(self):
        before = self.listing()
        p = self.run_tool("accept", "1", "--preview", "--source", SOURCE)
        self.assertEqual(p.returncode, 2, (p.stdout, p.stderr))
        self.assertEqual(p.stderr.decode("utf-8"), PREVIEW_AND_SOURCE)
        self.assertEqual(self.listing(), before)


PREVIEW_AND_SOURCE = "accept: --preview writes nothing, so it takes no --source\n"


if __name__ == "__main__":
    unittest.main()
