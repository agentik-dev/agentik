"""e7-help-groups: row n286. R1: `cli.GROUPS` gains the group `adr`, so the groups' verbs,
taken together, are the parser's verbs, each once; `help adr` prints the group's page. R2:
`help <verb>` serves every verb the parser adds, `help all` lists each under its `<verb>:`
heading, and `top_help` stops passing format 1's table. Format 1's group pages and verb pages
are kept byte for byte. Every case runs in a temp home; no case reads a ledger."""

import hashlib
import io
from unittest import mock

import decisions
from decisions import cli, plug
from tests.hermetic import Hermetic

# b1 R1: `statements` joins the group; b2 R1: `release` joins it; c1 R1: `trace` and
# `milestone` leave it, and its summary names no trace
ADR = ("propose", "accept", "reject", "prefer", "prefs", "challenge")  # c3 R2: two leave; qa4 joins
ADR_SUMMARY = "propose, accept and reject a format-2 ledger's ADRs and preferences"

# The group pages as e8 R1 (n287) gives each verb one summary: sha256 of `help <group>`'s
# stdout (e979ac9's were f41be194, 32e9e6f7 and 85d38352); c1 R1: the ledger page's `log`
# form names no --milestone; qa3 R3: `lint` gains `--recover`
PIN_PAGES = {
    "ledger": "f32f7ffba651a6ff4b26768e2ff5a4138ce9e000b66d5640cc6b2183f69b024b",
    "records": "81fee8409ce86f743042551b80099937fa6a93bb11d7c84887ed9cc80bcf309e",
    "system": "7b62fdf3a246ce25060f54aa93d4a41a019b5192ad4c3a8fa95f693192144c8b",
}


def parser_verbs():
    """The verbs `cli.build_parser` adds, in help's order."""
    return list(plug._subparsers(cli.build_parser()).choices)


class HelpGroups(Hermetic):

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("decisions.cli.resolve_ledger", side_effect=AssertionError("unexpected locate")):
            code = decisions.main(list(argv), out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    # R1: the groups

    def test_r1_the_groups_verbs_are_the_parsers_verbs_each_once(self):
        grouped = [verb for _, verbs, _ in cli.GROUPS for verb in verbs]
        self.assertEqual(len(grouped), len(set(grouped)), grouped)
        self.assertEqual(sorted(grouped), sorted(parser_verbs()))
        self.assertEqual(len(grouped), 25)  # c3 R2: convert, statements, release leave; qa4: challenge

    def test_r1_the_adr_group(self):
        self.assertEqual([name for name, _, _ in cli.GROUPS],
                         ["ledger", "records", "system", "adr"])
        self.assertEqual(cli.GROUPS[3], ("adr", ADR, ADR_SUMMARY))

    def test_r1_help_adr_prints_the_groups_page(self):
        code, out, err = self.run_cli("help", "adr")
        self.assertEqual((code, err), (0, ""))
        lines = out.splitlines()
        self.assertEqual(lines[:3], ["agentik-decisions: adr (%s)" % ADR_SUMMARY, "", "adr:"])
        listed = [line.split()[0] for line in lines[3:] if line.startswith("  ")
                  and not line.startswith("   ")]
        self.assertEqual(listed, list(ADR))
        # each of `prefer`'s five forms on its own line, none read as its description
        forms = [line[20:] for line in lines if line[20:].startswith("prefer ")]
        self.assertEqual([form.split()[1] for form in forms],
                         ["add", "reword", "reverse", "retire", "confirm"])

    def test_r1_top_helps_adr_line_fits_its_width(self):
        code, out, err = self.run_cli("help")
        self.assertEqual((code, err), (0, ""))
        groups = out.split("groups:\n", 1)[1].split("\n\n")[0].splitlines()
        adr = [line for line in groups if line.startswith("  agentik-decisions help adr ")]
        self.assertEqual(len(adr), 1, groups)
        # b1 R1: the line wraps once `statements` joins, as the ledger group's does
        at = groups.index(adr[0])
        joined = " ".join([adr[0].rstrip()] + [line.strip() for line in groups[at + 1:]
                                               if line.startswith(" " * 36)])
        self.assertTrue(joined.endswith(", ".join(ADR)), adr)
        self.assertTrue(all(len(line) <= 100 for line in out.splitlines()), out)

    def test_r1_format_ones_group_pages_kept_byte_for_byte(self):
        for group, digest in PIN_PAGES.items():
            code, out, err = self.run_cli("help", group)
            self.assertEqual((code, err), (0, ""), group)
            self.assertEqual(hashlib.sha256(out.encode("utf-8")).hexdigest(), digest, group)

    # R2: help topics

    def test_r2_help_propose_and_accept_print_their_usage(self):
        for verb in ("propose", "accept"):
            code, out, err = self.run_cli("help", verb)
            self.assertEqual((code, err), (0, ""), verb)
            self.assertTrue(out.startswith("usage: agentik decisions %s " % verb), out)

    def test_r2_help_serves_every_parser_verb_as_its_own_page(self):
        subs = plug._subparsers(cli.build_parser()).choices
        for verb in parser_verbs():
            code, out, err = self.run_cli("help", verb)
            self.assertEqual((code, err), (0, ""), verb)
            self.assertEqual(out, subs[verb].format_help(), verb)

    def test_r2_help_all_holds_each_verb_heading_in_helps_order(self):
        code, out, err = self.run_cli("help", "all")
        self.assertEqual((code, err), (0, ""))
        names = parser_verbs()
        headings = [line[:-1] for line in out.splitlines() if line[:-1] in names
                    and line.endswith(":")]
        self.assertEqual(headings, names)
        self.assertEqual(len(headings), 25)  # c3 R2: three leave; qa4: challenge joins
        self.assertIn("  adr         %s (%s)" % (", ".join(ADR), ADR_SUMMARY), out)

    def test_r2_an_unknown_topic_still_refuses(self):
        code, out, err = self.run_cli("help", "nosuchtopic")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("unknown topic", err)
        self.assertIn("no help topic 'nosuchtopic'", err)
        self.assertIn("agentik decisions help", err)

    def test_r2_top_help_passes_no_table(self):
        with mock.patch("decisions.cli.described_verbs", wraps=cli.described_verbs) as spy:
            code, _, err = self.run_cli("help")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(spy.call_args_list), 1)
        args, kwargs = spy.call_args
        self.assertEqual((len(args), kwargs), (1, {}))
