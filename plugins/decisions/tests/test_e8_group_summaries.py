"""e8-group-summaries: row n287. R1: each verb on a group page (`help ledger`, `help records`,
`help system`, `help adr`) gets one summary that is a whole phrase, wrapped to at most two
lines of the page's text, in place of its description cut at the first `.`. The forms the page
lists, the verb pages, the top help, `help all` and `describe --json` are kept. Every case runs
in a temp home; no case reads a ledger."""

import hashlib
import io
from unittest import mock

import decisions
from decisions import cli, plug
from tests.hermetic import Hermetic

GROUP_NAMES = ("ledger", "records", "system", "adr")
INDENT = " " * 20

# The tails a summary cut inside a file name, an id or a sentence ends in (row n287)
CUT_TAILS = ("CLAUDE", "OPEN-QUESTIONS", "NICE_TO_HAVE", "history/NICE-overflow",
             "decisions/log", " N", "the")

# The pin's pages (e73ff34, 0.46.5), the version replaced by VERSION: sha256 of stdout.
# b1 R1: the pages once `statements` joins; each differs from the pin's (help ef4b6303,
# describe 3a0c15c6) by the new verb's lines alone: its line in the verb list and in the adr
# group, the count 28, and its entry in describe's verbs. b2 R1: `release` joins the same way,
# the count 29. c1 R1: `trace` and `milestone` leave, the count 27. qa4: `challenge` joins
# the same way (cf87a80b's help and 7c4a68fa's describe less its lines), the count 25
PIN_UNCHANGED = {
    # c3 text: render's summary drops the imported count, in both
    ("help",): "aaa45c1c8896642aef492670abf67c882d0ab7f925e7ae6a9e36f291ce14e232",
    ("describe", "--json"): "5e81cfe7c65306a4b60fc9d9a238a82756e848ff1b3f9be48d0b6dd87ad2d995",
}
# The verb pages and `help all` are argparse's text, which differs between Python 3.9 and
# 3.12; so the pin is held on their sources: sha256 of the repr of each table at e73ff34.
# b1 R1: each table without the verb `statements`, which holds the others unchanged.
# s4f3, the coordinator's read: DETAIL moves with `find`'s help, which names the archived
# ledger's lines with no number. c1 R1: each table without `trace` and `milestone`, and
# `log` without --milestone; qa3 R3: `lint` gains `--recover`; qa3-decisions-recovery-2
# R4: render's --repair says it acts on the ledger's own files and asks at the terminal
# (R8: before it changes a file)
PIN_SOURCES = {
    "DETAIL": "c0b23a8607ce448e025fd4f32ef165908f801576bb6df58af6a50af65cda02c9",
    "EXITS": "d2b0ccf6bb3617b83684006583430d4161b540e94d9c37abb10c136ca8a27cf3",
    "GROUPS": "52ff3568b0b90892472d79f931686ff6218f8d7ea11663c68574517e2df3ca57",
}


# b2 R1: the verbs that joined after the pin; qa4: `challenge`
JOINED = ("statements", "release", "challenge")


def without_statements(table):
    """b1 R1: a help table as it was before the verb `statements` joined it; b2 R1: and
    `release`."""
    if isinstance(table, dict):
        return {key: value for key, value in table.items() if key not in JOINED}
    return tuple((name, tuple(verb for verb in verbs if verb not in JOINED), summary)
                 for name, verbs, summary in table)


def parser_verbs():
    """The verbs `cli.build_parser` adds, in help's order."""
    return list(plug._subparsers(cli.build_parser()).choices)


def e7_forms(verb):
    """The form lines e7's group page prints for a verb: its stanza's unindented lines
    before the first indented one."""
    stanza = cli.DETAIL[verb].splitlines()
    nforms = next((i for i, ln in enumerate(stanza) if ln[:1].isspace()), len(stanza))
    return stanza[:max(nforms, 1)]


def digest(text):
    text = text.replace(cli.VERSION, "VERSION")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class GroupSummaries(Hermetic):

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("decisions.cli.resolve_ledger", side_effect=AssertionError("unexpected locate")):
            code = decisions.main(list(argv), out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def page(self, group):
        """`help <group>` read as {verb: (forms, summary lines)}, in the page's order."""
        code, out, err = self.run_cli("help", group)
        self.assertEqual((code, err), (0, ""), group)
        lines = out.splitlines()
        self.assertEqual(lines[1:3], ["", "%s:" % group])
        body = lines[3:lines.index("", 3)]
        verbs = {}
        for line in body:
            if line[2:3] != " ":
                verb = line.split()[0]
                verbs[verb] = ([line[20:]], [])
            elif line[20:] in e7_forms(verb) and not verbs[verb][1]:
                verbs[verb][0].append(line[20:])
            else:
                self.assertTrue(line.startswith(INDENT), line)
                verbs[verb][1].append(line[20:])
        return verbs

    def pages(self):
        merged = {}
        for group in GROUP_NAMES:
            merged.update(self.page(group))
        return merged

    def test_r1_the_group_pages_hold_every_verb(self):
        pages = self.pages()
        self.assertEqual(sorted(pages), sorted(parser_verbs()))
        self.assertEqual(len(pages), 25)  # c3 R2: convert, statements and release leave; qa4: challenge

    def test_r1_no_summary_ends_inside_a_name_an_id_or_a_sentence(self):
        for verb, (_, summary) in self.pages().items():
            text = " ".join(summary)
            self.assertTrue(text, verb)
            for tail in CUT_TAILS:
                self.assertFalse(text.endswith(tail), (verb, text))

    def test_r1_the_four_cut_summaries_of_the_row_are_whole(self):
        pages = self.pages()
        cut = {"render": "in the CLAUDE", "questions": "each repo's OPEN-QUESTIONS",
               "accept": "drafts N"}  # c1 R1: `trace` leaves
        for verb, tail in cut.items():
            text = " ".join(pages[verb][1])
            self.assertFalse(text.endswith(tail), (verb, text))
            self.assertNotIn("CLAUDE ", text + " ", verb)
            self.assertNotIn("OPEN-QUESTIONS ", text + " ", verb)

    def test_r1_each_summary_wraps_to_at_most_two_lines(self):
        for verb, (_, summary) in self.pages().items():
            self.assertIn(len(summary), (1, 2), (verb, summary))
            for line in summary:
                self.assertLessEqual(len(INDENT + line), 76, (verb, line))

    def test_r1_each_group_page_lists_every_form_line_e7_prints(self):
        for verb, (forms, _) in self.pages().items():
            self.assertEqual(forms, e7_forms(verb), verb)

    def test_r1_the_verb_pages_and_help_all_are_kept(self):
        for name, pinned in PIN_SOURCES.items():
            text = repr(without_statements(getattr(cli, name)))
            self.assertEqual(hashlib.sha256(text.encode("utf-8")).hexdigest(), pinned, name)
        parser = cli.build_parser()
        subs = plug._subparsers(parser).choices
        for verb in parser_verbs():
            for argv in (("help", verb), (verb, "--help")):
                code, out, err = self.run_cli(*argv)
                self.assertEqual((code, err), (0, ""), argv)
                self.assertEqual(out, subs[verb].format_help(), argv)
        code, out, err = self.run_cli("help", "all")
        self.assertEqual((code, err, out), (0, "", cli.all_help(parser)))

    def test_r1_the_top_help_and_describe_are_kept(self):
        for argv, pinned in PIN_UNCHANGED.items():
            code, out, err = self.run_cli(*argv)
            self.assertEqual((code, err), (0, ""), argv)
            self.assertEqual(digest(out), pinned, argv)
