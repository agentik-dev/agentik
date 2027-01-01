"""Packet sb4-except R8 and R9: the vocabulary file's retired terms in the precision check.

Every checkout is under the test's temp folder, with a temp HOME and the user's git
configuration switched off; the search for the vocabulary file stops at the checkout's parent,
the temp folder, so no test reads a vocabulary file of the machine's.
"""

import os
import shutil
import tempfile
import unittest

from spec import record as rec
from spec import vocab
from tests.test_sb1_store import SOURCE, Temp

FILE = os.path.join(".agentik", "vocabulary.yaml")
WINDOW = ('retired:\n  - phrase: "window"\n    severity: error\n'
          '    fix: "name the concrete phase"\n')
CLOSES = "- 1.1 `spoold` MUST close the window.\n"
SAID = ("accept: Statement 1.1 is refused: the retired term 'window' (name the concrete "
        "phase). Nothing written.")


class Precise(unittest.TestCase):
    """The ledger tool's `Precise` tests, carried: `rec.precise` in place of `adr.precise`."""

    def test_r3_refusals(self):
        for sentence in ("`spoold` serves dumps.",
                         "`spoold` MUST serve and MAY log.",
                         "`spoold` MUST serve dumps, verified by a probe.",
                         "`spoold` MUST serve dumps (Verified: by hand)."):
            with self.subTest(sentence=sentence):
                self.assertEqual(len(rec.precise(sentence)[0]), 1)

    def test_r3_must_not_alone_passes(self):
        self.assertEqual(rec.precise("`spoold` MUST NOT open `7070`."), ([], []))
        self.assertEqual(rec.precise("`spoold` SHOULD NOT open `7070`."), ([], []))

    def test_r3_set_aside_text_is_not_counted(self):
        self.assertEqual(rec.precise('`spoold` MUST drop `X-MAY-Retry` and the word "SHOULD".'),
                         ([], []))

    def test_r3_a_retired_term(self):
        tmp = tempfile.mkdtemp(prefix="spec-vocab-")
        self.addCleanup(shutil.rmtree, tmp, True)
        path = os.path.join(tmp, "vocabulary.yaml")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(WINDOW)
        rules = vocab.load_vocabulary(path)
        refusals = rec.precise("`spoold` MUST close the window.", rules)[0]
        self.assertEqual(len(refusals), 1)
        self.assertIn("window", refusals[0])
        self.assertEqual(rec.precise("`spoold` MUST close `window`.", rules), ([], []))

    def test_r3_warnings(self):
        for sentence in ("Dumps MUST stay local.",
                         "`spoold` MUST rotate logs after 2027-03-01.",
                         "`spoold` MUST pass `test_dump_socket`.",
                         "`spoold` MUST pass `TestDumpSocket`.",
                         "`spoold` MUST serve dumps. It logs each one."):
            with self.subTest(sentence=sentence):
                refusals, warnings = rec.precise(sentence)
                self.assertEqual((len(refusals), len(warnings)), (0, 1), warnings)

    def test_no_rules_is_the_pin(self):
        for sentence in ("`spoold` MUST close the window.", "`spoold` serves dumps."):
            self.assertEqual(rec.precise(sentence, None), rec.precise(sentence))
            self.assertEqual(rec.precise(sentence, []), rec.precise(sentence))


class TheReader(unittest.TestCase):
    """The subset as the ledger tool reads it: a line it does not hold is passed over."""

    def test_the_subset(self):
        data = vocab.parse_vocab_yaml(
            "version: 1\nnote: >-\n  folded\n  text\nrules:\n  no_bare_row_codes_to_owner: true\n"
            "preferred:\n  - term: listener\n    instead_of: [door, \"gate way\"]\n"
            "    severity: error\n    exceptions:\n      - front door\nretired:\n"
            "  - phrase: 'it''s done'   \n    case_sensitive: true\n")
        self.assertEqual(data, {
            "rules": {"no_bare_row_codes_to_owner": True},
            "preferred": [{"term": "listener", "instead_of": ["door", "gate way"],
                           "severity": "error", "exceptions": ["front door"]}],
            "retired": [{"phrase": "it's done", "case_sensitive": True}]})

    def test_other_forms_give_no_rule(self):
        for text in ('{"retired": [{"phrase": "window"}]}\n', "retired: window\n",
                     "retired:\n  window\n", "- phrase: window\n", "\x00\x01\n"):
            with self.subTest(text=text):
                data = vocab.parse_vocab_yaml(text)
                self.assertEqual([r for r in data["retired"] if r.get("phrase")], [])

    def test_crlf_lines(self):
        self.assertEqual(vocab.parse_vocab_yaml(WINDOW.replace("\n", "\r\n"))["retired"],
                         vocab.parse_vocab_yaml(WINDOW)["retired"])

    def test_the_switches(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, FILE)
        os.makedirs(os.path.dirname(path))
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(WINDOW)
        for name in vocab.NO_AUTO_VOCAB_VARS:
            for value, off in (("1", True), ("yes", True), ("0", False), ("false", False),
                               ("no", False), ("", False)):
                with self.subTest(name=name, value=value):
                    self.assertEqual(vocab.discover_vocabulary(tmp.name, {name: value}),
                                     None if off else path)


class TheStore(Temp):
    """R8, R9 and section 3 line 5: `accept` and `accept --preview` against a vocabulary."""

    def vocabulary(self, text, at=None):
        path = os.path.join(at or self.repo, FILE)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(text.encode("utf-8") if isinstance(text, str) else text)

    def refuses(self, said, **more):
        for argv in (["accept", "1", "--preview"], ["accept", "1", "--source", SOURCE]):
            with self.subTest(argv=argv):
                p = self.refused(argv, 1, said, **more)
                self.assertEqual(p.stderr.decode("utf-8"), said + "\n")

    def passes(self, **more):
        self.ok("accept", "1", "--preview", **more)
        self.ok("accept", "1", "--source", SOURCE, **more)

    def test_a_retired_term_refuses_accept_and_the_preview(self):
        self.propose("Close", "Transport", CLOSES)
        self.vocabulary(WINDOW)
        self.refuses(SAID)

    def test_the_term_in_a_code_span_or_quoted_passes(self):
        self.propose("Close", "Transport", "- 1.1 `spoold` MUST close `window` and the "
                     "\"window\" row.\n")
        self.vocabulary(WINDOW)
        self.passes()

    def test_a_preferred_entry_of_severity_error(self):
        self.propose("Close", "Transport", "- 1.1 `spoold` MUST close the door.\n")
        self.vocabulary("preferred:\n  - term: listener\n    instead_of: [door]\n"
                        "    severity: error\n")
        self.refuses("accept: Statement 1.1 is refused: the retired term 'door' (use "
                     "'listener'). Nothing written.")

    def test_a_preferred_entry_that_warns_passes(self):
        self.propose("Close", "Transport", "- 1.1 `spoold` MUST close the door.\n")
        self.vocabulary("preferred:\n  - term: listener\n    instead_of: [door]\n")
        self.passes()

    def test_an_exceptions_pattern(self):
        self.propose("Close", "Transport", "- 1.1 `spoold` MUST close the maintenance window.\n")
        self.vocabulary(WINDOW + "    exceptions: [\"maintenance window\"]\n")
        self.passes()

    def test_case_sensitive(self):
        self.vocabulary('retired:\n  - phrase: "Window"\n    case_sensitive: true\n')
        self.propose("Close", "Transport", CLOSES)
        self.passes()
        self.propose("Open", "Transport", "- 2.1 `spoold` MUST open the Window.\n")
        p = self.refused(["accept", "2", "--preview"], 1, "the retired term 'Window' (retired "
                         "by project vocabulary)")
        self.assertTrue(p)

    def test_a_scoped_or_warning_retirement_passes(self):
        self.propose("Close", "Transport", CLOSES)
        self.vocabulary('retired:\n  - phrase: "window"\n    severity: warn\n'
                        '  - phrase: "window"\n    scopes: [docs]\n')
        self.passes()

    def test_a_rule_that_only_warns(self):
        self.propose("The ux12 limits", "CLI", "- 1.1 `spoold` MUST exit 3 as ux12 says.\n")
        self.vocabulary("version: 1\nrules:\n  no_bare_row_codes_to_owner: true\n")
        out = self.ok("accept", "1", "--preview")
        self.assertIn("spec record 1 The ux12 limits (CLI)  [session code ux12 unexpanded]\n",
                      out)
        self.assertIn("  1.1 `spoold` MUST exit 3 as ux12 says.  [session code ux12 "
                      "unexpanded]\n", out)
        p = self.run_tool("accept", "1", "--source", SOURCE)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("accept: warning: statement 1.1: session code ux12 unexpanded\n",
                      p.stderr.decode("utf-8"))

    def test_each_switch_turns_the_search_off(self):
        self.propose("Close", "Transport", CLOSES)
        self.vocabulary(WINDOW)
        for name in vocab.NO_AUTO_VOCAB_VARS:
            with self.subTest(name=name):
                self.ok("accept", "1", "--preview", **{name: "1"})
        self.ok("accept", "1", "--source", SOURCE, AGENTIK_NO_AUTO_VOCAB="1")

    def test_the_checkout_parent_is_searched_and_no_further(self):
        self.propose("Close", "Transport", CLOSES)
        self.vocabulary(WINDOW, at=self.tmp)
        self.refuses(SAID)
        outer = os.path.join(self.tmp, "outer")
        os.makedirs(outer)
        self.repo = self.checkout(os.path.join("outer", "inner"))
        self.propose("Close", "Transport", CLOSES)
        self.passes()

    def test_the_top_then_its_parent_and_no_other_folder(self):
        """The file at the checkout's top comes before the one in its parent folder; neither
        a folder below the top, where the run starts, nor the parent's parent is read."""
        def preview(code, **more):
            p = self.run_tool("accept", "1", "--preview", **more)
            self.assertEqual(p.returncode, code, (p.stdout, p.stderr))

        self.propose("Close", "Transport", CLOSES)
        self.vocabulary(WINDOW, at=self.tmp)
        preview(1)
        self.vocabulary('retired:\n  - phrase: "door"\n')
        preview(0)
        os.remove(self.path(FILE))
        preview(1)
        os.remove(os.path.join(self.tmp, FILE))
        below = self.path("docs")
        self.vocabulary(WINDOW, at=below)
        preview(0, cwd=below)
        preview(0)
        self.repo = self.checkout(os.path.join("outer", "inner"))
        self.propose("Close", "Transport", CLOSES)
        self.vocabulary(WINDOW, at=self.tmp)
        self.passes()
        self.propose("Close", "Transport", CLOSES.replace("1.1", "2.1"))
        self.vocabulary(WINDOW, at=os.path.join(self.tmp, "outer"))
        self.refused(["accept", "2", "--source", SOURCE], 1, SAID.replace("1.1", "2.1"))

    def test_a_file_not_of_the_subset_passes(self):
        self.propose("Close", "Transport", CLOSES)
        for text in ('{"retired": [{"phrase": "window"}]}\n', "retired: window\n", ""):
            with self.subTest(text=text):
                self.vocabulary(text)
                self.ok("accept", "1", "--preview")

    def test_an_unreadable_file_is_usage(self):
        self.propose("Close", "Transport", CLOSES)
        for text, said in ((b"retired:\n  - phrase: \xff\n", "is not UTF-8"),
                           ("retired:\n  - pattern: \"(\"\n", "is no regular expression")):
            with self.subTest(said=said):
                self.vocabulary(text)
                self.refused(["accept", "1", "--preview"], 2, said)
                self.refused(["accept", "1", "--source", SOURCE], 2, said)

    def test_a_file_with_another_line_end_is_usage(self):
        self.propose("Close", "Transport", CLOSES)
        statement = ["propose", "--title", "Open", "--area", "Transport", "--statement",
                     "`spoold` MUST open the window."]
        for end in ("\r", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", " ", " "):
            with self.subTest(end=end):
                self.vocabulary(WINDOW.replace("\n", end))
                for verb, argv in (("propose", statement),
                                   ("accept", ["accept", "1", "--source", SOURCE])):
                    p = self.refused(argv, 2, "")
                    self.assertEqual(p.stderr.decode("utf-8"),
                                     "%s: the vocabulary file %s: the file's lines must end "
                                     "in LF or CRLF; nothing written\n"
                                     % (verb, self.path(FILE)))

    def test_lf_and_crlf_files_refuse_the_retired_term(self):
        self.propose("Close", "Transport", CLOSES)
        statement = ["propose", "--title", "Open", "--area", "Transport", "--statement",
                     "`spoold` MUST open the window."]
        for text in (WINDOW, WINDOW.replace("\n", "\r\n")):
            with self.subTest(text=text):
                self.vocabulary(text)
                self.refused(statement, 1, "propose: Statement 2.1 is refused: the retired "
                             "term 'window' (name the concrete phase). Nothing written.\n")
                self.refused(["accept", "1", "--source", SOURCE], 1, SAID + "\n")

    def test_with_no_file_the_output_is_the_pins(self):
        self.propose("Close", "Transport", CLOSES)
        before = self.run_tool("accept", "1", "--preview")
        self.vocabulary(WINDOW)
        self.refuses(SAID)
        os.remove(self.path(FILE))
        after = self.run_tool("accept", "1", "--preview")
        self.assertEqual((after.returncode, after.stdout, after.stderr),
                         (before.returncode, before.stdout, before.stderr))
        self.assertEqual(before.returncode, 0)


if __name__ == "__main__":
    unittest.main()
