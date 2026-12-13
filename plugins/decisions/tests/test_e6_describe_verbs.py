"""e6-describe-verbs: row n285. R1: `describe --json` lists every verb `cli.build_parser`
adds, in help's order, each with its help line's first clause and `top`; the 20 verbs the pin
listed keep their entries byte for byte, and the top help's verb list follows the same list.
Every case runs in a temp home; no case reads a ledger."""

import io
import json

import decisions
from decisions import cli, plug
from tests.hermetic import Hermetic

# The pin's entries (ae502f0, 0.46.3): name, summary, top
PIN = (
    ("show", "entries under their heading, one area, or a number only the archive holds",
     False),
    ("find", "the title line of each entry holding a word, and the archive's legacy text",
     False),
    ("new", "the four-part question and its Proposed line", False),
    ("ask", "the open questions as AskUserQuestion calls, in JSON", False),
    ("answer", "the owner's answer to question N, into the ledger", False),
    ("render", "the lint, then the block rewritten in a CLAUDE.md", False),
    ("init", "an empty ledger and its block in the CLAUDE.md beside it", False),
    ("doctor", "check this machine and this repo", False),
    ("backlog", "each repo's NICE_TO_HAVE.md against its build order", False),
    ("questions", "each repo's open questions as one read", False),
    ("reply", "the owner's answer typed onto question N's own answer line, at a terminal",
     False),
    ("expire", "move closed and old S4 NICE items to history/NICE-overflow.md", False),
    ("analyze", "what a repo's history says: churn, from git", False),
    ("audit", "the ledger's retire and rewrite candidates", False),
    ("migrate", "--plan [N]: what an import of this format-1 ledger would do", False),
    ("log", "a format-2 ledger's events, oldest first", False),
    ("rows", "each build row's stage from its records and git", True),
    ("describe", "this tool and its settings here, as JSON for the suite", False),
    ("install-cli", "put this plugin's launcher on the terminal's PATH (GUIDE section 10)",
     False),
)


def parser_verbs():
    """The verbs `cli.build_parser` adds, in help's order."""
    return list(plug._subparsers(cli.build_parser()).choices)


class DescribeVerbs(Hermetic):

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        return decisions.main(list(argv), out=out, err=err), out.getvalue(), err.getvalue()

    def described(self):
        code, out, err = self.run_cli("describe", "--json")
        self.assertEqual((code, err), (0, ""))
        return json.loads(out)["verbs"]

    def test_r1_names_are_the_parsers_verbs(self):
        names = [verb["name"] for verb in self.described()]
        self.assertEqual(set(names), set(parser_verbs()))
        self.assertEqual(names, parser_verbs())
        self.assertEqual(len(names), len(set(names)))
        for verb in ("propose", "accept", "prefs", "reject", "prefer"):  # c1 R1: trace, milestone go
            self.assertIn(verb, names)

    def test_r1_the_pins_entries_kept_byte_for_byte(self):
        got = {verb["name"]: json.dumps(verb) for verb in self.described()}
        for name, summary, top in PIN:
            self.assertEqual(got[name], json.dumps({"name": name, "summary": summary,
                                                    "top": top}), name)

    def test_r1_each_entry_has_a_summary_and_top(self):
        verbs = self.described()
        for verb in verbs:
            self.assertEqual(list(verb), ["name", "summary", "top"], verb)
            self.assertTrue(verb["summary"] and ";" not in verb["summary"], verb)
        self.assertEqual([verb["name"] for verb in verbs if verb["top"]], ["rows"])

    def test_r1_each_listed_verb_help_exits_0(self):
        for verb in self.described():
            code, out, err = self.run_cli(verb["name"], "--help")
            self.assertEqual((code, err), (0, ""), verb["name"])
            self.assertIn("agentik decisions %s" % verb["name"], out)

    def test_r1_top_help_follows_the_same_list(self):
        names = [verb["name"] for verb in self.described()]
        code, out, err = self.run_cli("--help")
        self.assertEqual((code, err), (0, ""))
        listed = [line.split()[0] for line in out.split("verbs:\n", 1)[1].split("\n\n")[0]
                  .splitlines()]
        self.assertEqual(listed, names)
        self.assertIn("%d verbs for" % len(names), out)
        self.assertTrue(all(len(line) <= 100 for line in out.splitlines()), out)
