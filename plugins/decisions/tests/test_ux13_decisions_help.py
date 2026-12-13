"""ux13: the top help is one line a verb, the set `describe --json` lists; each verb's own
help holds its forms, its flags and its exit codes; an unknown verb names the nearest one.
plugin.json's description is the marketplace's, held by commons' check alone."""

import io
import json
import os
import re
import shutil
import tempfile

import decisions
from tests.hermetic import REPO, SAMPLE, Hermetic

# The pin's top help (7ca7b76): each flag it names, by a verb it applies to; None is the
# top help's own.
FLAGS = (
    ("show", "--area"),
    ("new", "--title"), ("new", "--stands"), ("new", "--choice"), ("new", "--option"),
    ("new", "--recommend"), ("new", "--report"),
    ("answer", "--pick"), ("answer", "--other"), ("answer", "--source"), ("answer", "--text"),
    ("answer", "--add"), ("answer", "--area"), ("answer", "--amends"), ("answer", "--shorter"),
    ("answer", "--move-to"), ("answer", "--no-entry"), ("answer", "--into"),
    ("answer", "--every-turn"), ("answer", "--preview"), ("answer", "--dry-run"),
    ("render", "--scope"), ("render", "--into"), ("render", "--check"), ("render", "--lint"),
    ("render", "--fold-tails"), ("render", "--ceiling"),
    ("init", "--ledger"), ("doctor", "--json"),
    ("rows", "--json"), ("rows", "--root"), ("rows", "--handbacks"), ("rows", "--lines"),
    ("rows", "--withdrawn"), ("rows", "--repo"), ("rows", "--dry-run"), ("rows", "-y"),
    ("describe", "--json"), ("install-cli", "--prefix"), ("install-cli", "--force"),
    ("backlog", "--order"), ("backlog", "--json"), ("backlog", "--check"), ("backlog", "--write"),
    ("questions", "--json"),
    ("reply", "--pick"), ("reply", "--say"), ("reply", "--dry-run"), ("reply", "-y"),
    ("reply", "--yes"),
    ("expire", "--order"), ("expire", "--days"), ("expire", "--write"), ("expire", "--json"),
    ("analyze", "--since"), ("analyze", "--until"), ("analyze", "--json"),
    ("audit", "--tree"), ("audit", "--edits"), ("audit", "--json"),
    (None, "--ledger"), (None, "--version"),
)

# The pin's exit codes: each code, a verb it applies to, and words of its case there.
EXITS = (
    ("show", "0", "the answer"), ("show", "2", "an unknown entry or area"),
    ("find", "0", "no match"), ("find", "2", "an unreadable ledger"),
    ("new", "0", "the answer"), ("new", "2", "a refusal"),
    ("ask", "0", "the answer"), ("ask", "2", "an unknown N or under a held lock"),
    ("answer", "0", "block write failed after both files were written"),
    ("answer", "2", "a refusal"),
    ("render", "0", "the answer"), ("render", "1", "under --ceiling a file over its ceiling"),
    ("render", "1", "with --check a stale block or an absent tree's file"),
    ("render", "2", "a target that is the ledger itself"),
    ("init", "0", "the answer"), ("init", "2", "usage"),
    ("doctor", "0", "a `warn` or `note` never changes the exit"),
    ("doctor", "1", "a failed check"), ("doctor", "1", "a `--ledger` naming an absent file"),
    ("doctor", "3", "an unknown check"),
    ("backlog", "0", "whenever its files could be read"),
    ("backlog", "1", "`backlog --check`: a stale state cell left"),
    ("backlog", "2", "a REPO that is not a directory or a file it cannot read as UTF-8"),
    ("questions", "0", "a lint problem or a skipped REPO too"), ("questions", "2", "usage"),
    ("reply", "0", "the answer"), ("reply", "1", "a declined question"),
    ("reply", "1", "no terminal without --yes"), ("reply", "2", "usage"),
    ("expire", "0", "whenever its view printed or its move was made"),
    ("expire", "2", "--days under 1"),
    ("expire", "2", "a --write whose NICE_TO_HAVE.md HEAD does not hold"),
    ("analyze", "0", "whenever its view printed"),
    ("analyze", "2", "an argument that is neither an analysis nor a directory"),
    ("audit", "0", "whenever its view printed"),
    ("audit", "2", "an `--edits` commit name git cannot resolve"),
    ("audit", "2", "`--tree` FILE it cannot read"),
    ("rows", "0", "the answer"), ("rows", "1", "`rows check`: a stale row"),
    ("rows", "2", "a `rows close` refused, declined"),
    ("describe", "0", "whenever its read ran"),
    ("describe", "2", "without --json or with a word other than `config`"),
    ("install-cli", "0", "done"), ("install-cli", "1", "it could not"),
    (None, "2", "an unknown verb"),
)

# R4, the coordinator's ruling: commons' marketplace entry holds the same text (ux15)
DESCRIPTION = ("Keeps a repo's decisions in one DECISIONS.md: show, find and add entries, ask "
               "the owner and record answers, and render them into each CLAUDE.md; the file "
               "stays in the repo, the plugin holds no data.")


def flat(text):
    return " ".join(text.split())


class Help(Hermetic):

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        return decisions.main(list(argv), out=out, err=err), out.getvalue(), err.getvalue()

    def top(self):
        code, out, err = self.run_cli("--help")
        self.assertEqual((code, err), (0, ""))
        return out

    def verb_help(self, verb):
        code, out, err = self.run_cli(verb, "--help")
        self.assertEqual((code, err), (0, ""), verb)
        return out

    def described(self):
        code, out, err = self.run_cli("describe", "--json")
        self.assertEqual(code, 0, err)
        return [verb["name"] for verb in json.loads(out)["verbs"]]

    def test_r1_top_help_one_line_a_verb(self):
        out = self.top()
        lines = out.splitlines()
        self.assertLess(len(lines), 60, out)
        self.assertTrue(all(len(line) <= 100 for line in lines), out)
        names = self.described()
        start = lines.index("verbs:") + 1
        listed = []
        for line in lines[start:]:
            if not line.startswith("  "):
                break
            listed.append(line.split()[0])
        self.assertEqual(listed, names)
        self.assertIn("%d verbs" % len(names), out)
        # e6 R1 (n285): every verb the parser adds, format 1's among them
        self.assertLess(set(decisions.VERBS), set(names))
        self.assertIn("<verb> --help", lines[-1])
        self.assertIn("detail", lines[-1])

    def test_r2_each_flag_in_a_verbs_help(self):
        missing = []
        for verb, flag in FLAGS:
            text = self.top() if verb is None else self.verb_help(verb)
            if flag not in text.split() and flag + "," not in text.split():
                missing.append((verb, flag))
        self.assertEqual(missing, [])

    def test_r2_each_exit_code_in_a_verbs_help(self):
        missing = []
        for verb, code, words in EXITS:
            text = self.top() if verb is None else self.verb_help(verb)
            if "exit codes" not in text:
                missing.append((verb, code, "no exit codes"))
                continue
            tail = flat(text.split("exit codes", 1)[1])
            # the code's own case: from `<code> ` up to the next code or the end
            parts = tail.split(" %s " % code, 1)
            if len(parts) < 2 or words not in parts[1]:
                missing.append((verb, code, words))
        self.assertEqual(missing, [])

    def test_r2_verb_help_lines_within_100(self):
        for verb in decisions.VERBS:
            with self.subTest(verb=verb):
                long = [line for line in self.verb_help(verb).splitlines() if len(line) > 100]
                self.assertEqual(long, [])

    def test_r3_unknown_verb_names_the_nearest(self):
        code, out, err = self.run_cli("rwos")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("agentik decisions: no verb 'rwos'", err)
        self.assertIn("agentik decisions rows --help", err)
        code, out, err = self.run_cli("--ledger", "x.md", "rwos", "--json")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("no verb 'rwos'", err)

    def test_r3_unknown_verb_with_none_near(self):
        code, out, err = self.run_cli("zzzz")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("agentik decisions: no verb 'zzzz'", err)
        self.assertIn("agentik decisions --help", err)
        for verb in decisions.VERBS:
            self.assertNotIn(" %s " % verb, err)

    def test_r3_a_word_not_plain_is_not_echoed(self):
        code, out, err = self.run_cli("rows\x1b[2J")
        self.assertEqual((code, out), (2, ""))
        self.assertNotIn("\x1b", err)
        self.assertIn("agentik decisions: no verb by that name", err)

    def test_f1_top_options_before_the_verb_as_at_main(self):
        # review 1 F1: argparse's unique abbreviation of --ledger, and --ledger=, before the
        # verb; the verb's place is read after the top parser has consumed its options.
        tmp = tempfile.mkdtemp(prefix="decisions-ux13-f1-")
        self.addCleanup(shutil.rmtree, tmp, True)
        shutil.copy(SAMPLE, os.path.join(tmp, "L.md"))
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(tmp)
        for argv in (["--led", "L.md", "find", "plain"], ["--ledger=L.md", "find", "plain"],
                     ["--ledger", "L.md", "find", "plain"], ["--l=L.md", "find", "plain"]):
            with self.subTest(argv=argv):
                self.assertEqual(self.run_cli(*argv),
                                 (0, "1 Plain words (Every session)\n", ""))
        for argv in (["--led", "L.md", "rwos"], ["--led=L.md", "rwos", "--json"]):
            with self.subTest(argv=argv):
                code, out, err = self.run_cli(*argv)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("agentik decisions: no verb 'rwos'", err)
                self.assertIn("agentik decisions rows --help", err)

    def test_r4_description_is_the_ruled_text(self):
        with open(os.path.join(REPO, "plugin", ".claude-plugin", "plugin.json"),
                  encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["description"], DESCRIPTION)
        self.assertLess(len(DESCRIPTION), 200)  # a plugin's description stays under 200

    def test_n_pyproject_description_is_the_ruled_text(self):
        # review 1's note: pyproject.toml's description is plugin.json's, the same 198 chars.
        with open(os.path.join(REPO, "pyproject.toml"), encoding="utf-8") as handle:
            found = re.search(r'(?m)^description = "(.*)"$', handle.read())
        self.assertIsNotNone(found)
        self.assertEqual(found.group(1), DESCRIPTION)


if __name__ == "__main__":
    import unittest
    unittest.main()
