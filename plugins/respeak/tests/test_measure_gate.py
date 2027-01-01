"""Tests for scripts/respeak-measure.py — style-gate scanning and enforcement.

Unit-level checks import the module directly (same style as
test_verify_edit.py); CLI-level checks (exit-code semantics, --config,
multi-doc) shell out via subprocess with sys.executable, because that is
the actual enforcement surface — the gate hook calls the script, not a
Python API.

Run: python3 -m unittest discover tests -v
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from _timing import scaled

HERE = os.path.dirname(__file__)
MEASURE_PATH = os.path.join(HERE, "..", "plugin", "scripts", "respeak-measure.py")

_spec = importlib.util.spec_from_file_location("respeak_measure", MEASURE_PATH)
assert _spec is not None and _spec.loader is not None
rm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rm)


def write_tmp(text, suffix=".md"):
    f = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=suffix, delete=False)
    f.write(text)
    f.close()
    return f.name


def run_measure(args):
    return subprocess.run(
        [sys.executable, MEASURE_PATH] + args,
        capture_output=True, text=True,
    )


class TestBaseline(unittest.TestCase):
    """--baseline: hits the document carries beyond the baseline's per-rule
    count are introduced; the rest are pre-existing and never trip --fail-on."""

    def setUp(self):
        old = "# Plan\n\nThis design is load-bearing for everything downstream.\n"
        self.base = write_tmp(old)
        self.same = write_tmp(old + "A new sentence with nothing wrong in it.\n")
        self.worse = write_tmp(old + "Let us delve into the second load-bearing point.\n")
        self.empty = write_tmp("")
        dashes = "Alpha — beta gamma delta epsilon zeta eta theta iota kappa.\n"
        self.dash_base = write_tmp(dashes)
        self.dash_same = write_tmp(dashes + "One more plain sentence of eight words here.\n")
        self.dash_worse = write_tmp(dashes + "One — two — three.\n")

    def tearDown(self):
        for p in (self.base, self.same, self.worse, self.empty,
                  self.dash_base, self.dash_same, self.dash_worse):
            os.unlink(p)

    def test_preexisting_hit_is_reported_not_failed(self):
        r = run_measure([self.same, "--baseline", self.base, "--fail-on", "error"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("1 pre-existing hit(s) not counted", r.stdout)

    def test_introduced_hit_fails(self):
        r = run_measure([self.worse, "--baseline", self.base, "--fail-on", "error"])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

    def test_json_carries_per_rule_deltas(self):
        r = run_measure([self.worse, "--baseline", self.base, "--json"])
        d = json.loads(r.stdout)[0]
        self.assertEqual(d["baseline"], self.base)
        self.assertEqual(d["introduced_error_hits"], 2)   # a second load-bearing, plus delve
        self.assertEqual(d["preexisting_hits"], 1)
        rules = {h["rule"]: h for h in d["detail"]["error"]}
        self.assertEqual((rules["load-bearing"]["baseline"], rules["load-bearing"]["introduced"]), (1, 1))

    def test_empty_baseline_counts_everything(self):
        r = run_measure([self.same, "--baseline", self.empty, "--fail-on", "error"])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

    def test_failing_budget_counts_only_when_worsened(self):
        r = run_measure([self.dash_same, "--baseline", self.dash_base, "--fail-on", "warn"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = run_measure([self.dash_worse, "--baseline", self.dash_base, "--fail-on", "warn"])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        d = json.loads(run_measure([self.dash_worse, "--baseline", self.dash_base, "--json"]).stdout)[0]
        self.assertTrue(d["budgets"]["emdash_per_1000_words"]["worsened"])

    def test_baseline_takes_exactly_one_document(self):
        r = run_measure([self.same, self.worse, "--baseline", self.base])
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)


class TestFailOnSemantics(unittest.TestCase):
    def setUp(self):
        self.error_doc = write_tmp("This design is load-bearing for everything downstream.\n")
        self.warn_doc = write_tmp("The plan really leverages the cache, crisp and fast.\n")
        self.clean_doc = write_tmp("The plan uses the cache and finishes in three steps.\n")

    def tearDown(self):
        for p in (self.error_doc, self.warn_doc, self.clean_doc):
            os.unlink(p)

    def test_fail_on_none_never_fails(self):
        r = run_measure([self.error_doc, "--fail-on", "none"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_fail_on_error_trips_on_error_hit(self):
        r = run_measure([self.error_doc, "--fail-on", "error"])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

    def test_fail_on_error_passes_clean_doc(self):
        r = run_measure([self.clean_doc, "--fail-on", "error"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_fail_on_warn_trips_on_warn_hit(self):
        r = run_measure([self.warn_doc, "--fail-on", "warn"])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

    def test_fail_on_error_does_not_trip_on_warn_only(self):
        r = run_measure([self.warn_doc, "--fail-on", "error"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_usage_error_exits_2(self):
        r = run_measure(["/no/such/file.md", "--fail-on", "error"])
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)


class TestExceptions(unittest.TestCase):
    """The motivating false positive: literal "spine switch" networking
    prose vs. the project-banned "the spine" structure metaphor."""

    def test_spine_switch_literal_passes(self):
        doc = write_tmp("The spine switch peers with every leaf switch over eBGP.\n")
        try:
            r = run_measure([doc, "--fail-on", "error"])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        finally:
            os.unlink(doc)

    def test_spine_metaphor_still_fails(self):
        doc = write_tmp("The spine of the argument is that latency dominates cost.\n")
        try:
            r = run_measure([doc, "--fail-on", "error"])
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        finally:
            os.unlink(doc)

    def test_spine_neighbor_statement_passes(self):
        """Broader networking-vocabulary exception: no verb-list match needed,
        just networking terms (here, "leaf") in the same sentence."""
        doc = write_tmp(
            "Traffic fails when the spine hasn't got a neighbor statement for the leaf.\n"
        )
        try:
            r = run_measure([doc, "--fail-on", "error"])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        finally:
            os.unlink(doc)

    def test_spine_of_the_argument_still_fails(self):
        doc = write_tmp("The spine of the argument is weak.\n")
        try:
            r = run_measure([doc, "--fail-on", "error"])
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        finally:
            os.unlink(doc)


class TestGateAllow(unittest.TestCase):
    def test_allow_regex_skips_rule(self):
        doc = write_tmp("This design is load-bearing for everything downstream.\n")
        cfg = write_tmp("gate:\n  allow:\n    - 'load-bearing'\n", suffix=".yaml")
        try:
            r = run_measure([doc, "--fail-on", "error"])
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

            r_allowed = run_measure([doc, "--fail-on", "error", "--config", cfg])
            self.assertEqual(r_allowed.returncode, 0, r_allowed.stdout + r_allowed.stderr)
        finally:
            os.unlink(doc)
            os.unlink(cfg)


class TestBudgets(unittest.TestCase):
    def test_emdash_budget_fails_and_reported(self):
        text = " — ".join(["word"] * 30) + ".\n"
        doc = write_tmp(text)
        cfg = write_tmp("style:\n  budgets:\n    emdash_per_1000_words: 1\n", suffix=".yaml")
        try:
            r = run_measure([doc, "--fail-on", "warn", "--config", cfg, "--json"])
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            data = json.loads(r.stdout)
            self.assertEqual(data[0]["budgets"]["emdash_per_1000_words"]["status"], "FAIL")
        finally:
            os.unlink(doc)
            os.unlink(cfg)

    def test_budget_pass_reported(self):
        doc = write_tmp("This document has no dashes at all and reads cleanly.\n")
        try:
            r = run_measure([doc, "--json"])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            data = json.loads(r.stdout)
            self.assertEqual(data[0]["budgets"]["emdash_per_1000_words"]["status"], "PASS")
        finally:
            os.unlink(doc)


class TestMultiDoc(unittest.TestCase):
    def test_json_emits_list_for_multiple_docs(self):
        doc1 = write_tmp("Clean sentence one.\n")
        doc2 = write_tmp("This design is load-bearing for everything.\n")
        try:
            r = run_measure([doc1, doc2, "--json"])
            data = json.loads(r.stdout)
            self.assertEqual(len(data), 2)
            self.assertEqual(data[0]["doc"], doc1)
            self.assertEqual(data[1]["doc"], doc2)
        finally:
            os.unlink(doc1)
            os.unlink(doc2)

    def test_fail_on_error_trips_if_any_doc_fails(self):
        doc1 = write_tmp("Clean sentence one.\n")
        doc2 = write_tmp("This design is load-bearing for everything.\n")
        try:
            r = run_measure([doc1, doc2, "--fail-on", "error"])
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        finally:
            os.unlink(doc1)
            os.unlink(doc2)


class TestSentenceWindow(unittest.TestCase):
    def test_window_isolates_sentence(self):
        text = "First sentence here. The spine of the argument matters. Third one."
        start = text.index("spine")
        end = start + len("spine")
        window = rm.sentence_window(text, start, end)
        self.assertIn("The spine of the argument matters", window)
        self.assertNotIn("First sentence", window)


class TestHtmlComments(unittest.TestCase):
    """An HTML comment renders as nothing, so nothing in it belongs to the
    document: not its words, not its em-dashes, not its phrases. Vendored
    banners carry all three."""

    BANNER = ("<!-- generated by the publisher — do not edit — this header is\n"
              "load-bearing for the build — regenerate it instead -->\n")
    CLEAN = "# T\n\nThe plan uses the cache and finishes in three steps.\n"

    def test_comment_contributes_nothing(self):
        bare, banner = write_tmp(self.CLEAN), write_tmp(self.BANNER + self.CLEAN)
        try:
            a = json.loads(run_measure([bare, "--json"]).stdout)[0]
            b = json.loads(run_measure([banner, "--json"]).stdout)[0]
            for key in ("words", "sentences", "em_dashes", "error_hits"):
                self.assertEqual(a[key], b[key], "%s: %r vs %r" % (key, a[key], b[key]))
            self.assertEqual(b["em_dashes"], 0)
        finally:
            os.unlink(bare)
            os.unlink(banner)

    def test_banned_phrase_inside_a_comment_does_not_trip_the_gate(self):
        doc = write_tmp(self.BANNER + self.CLEAN)
        try:
            r = run_measure([doc, "--fail-on", "error"])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        finally:
            os.unlink(doc)


class TestUrls(unittest.TestCase):
    """A URL is an address, not prose: it has no words to read and no
    sentence end, so counting it inflates the word count and a line of them
    reads as one long sentence."""

    def measure_json(self, text):
        doc = write_tmp(text)
        try:
            r = run_measure([doc, "--json"])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            return json.loads(r.stdout)[0]
        finally:
            os.unlink(doc)

    def test_bare_url_is_not_a_word(self):
        d = self.measure_json("The archive lives at https://example.com/alpha/beta today.\n")
        self.assertEqual(d["words"], 5)

    def test_autolink_is_not_a_word(self):
        d = self.measure_json("The archive lives at <https://example.com/alpha> today.\n")
        self.assertEqual(d["words"], 5)

    def test_a_bullet_of_urls_is_not_a_sentence(self):
        d = self.measure_json("- https://example.com/a https://example.com/b https://example.com/c\n")
        self.assertEqual(d["sentences"], 0)
        self.assertEqual(d["max_sentence_words"], 0)

    def test_an_inline_link_still_reads_as_its_label(self):
        """Stripping the target must not swallow the `)` — the label is prose
        and still counts, exactly as before."""
        d = self.measure_json("Read [the second archive note](https://example.com/x) first.\n")
        self.assertEqual(d["max_sentence_words"], 6)


class TestSentenceSplitting(unittest.TestCase):
    """A bullet list is a run of statements, not one sentence: blank lines,
    list markers and table rows end a unit, and only then does `.!?` split
    what is left."""

    def test_five_bullets_are_five_sentences(self):
        doc = "\n".join(["- alpha beta gamma delta epsilon zeta"] * 5) + "\n"
        sents = list(rm.sentences(doc))
        self.assertEqual(len(sents), 5)
        self.assertEqual([len(s.split()) for s in sents], [6] * 5)

    def test_ordered_and_starred_items_split_too(self):
        doc = ("1. alpha beta gamma delta\n"
               "2) epsilon zeta eta theta\n"
               "* iota kappa lambda mu\n"
               "+ nu xi omicron pi\n")
        self.assertEqual([len(s.split()) for s in rm.sentences(doc)], [4, 4, 4, 4])

    def test_wrapped_paragraph_is_still_one_sentence(self):
        doc = ("The reconciler reads the declared state, compares it with the\n"
               "device, and reports every drift it finds.\n")
        sents = list(rm.sentences(doc))
        self.assertEqual(len(sents), 1)
        self.assertIn("with the device, and reports", sents[0])

    def test_unpunctuated_bullet_is_a_sentence(self):
        sents = list(rm.sentences("- deploy the agent to the device\n\nDone here.\n"))
        self.assertIn("deploy the agent to the device", sents)

    def test_a_bullet_with_two_sentences_still_splits(self):
        self.assertEqual(len(list(rm.sentences("- First clause here. Second clause here.\n"))), 2)

    def test_a_table_row_ends_the_unit(self):
        doc = ("the line before the table\n"
               "| verb | meaning |\n"
               "| - | - |\n"
               "the line after the table\n")
        sents = list(rm.sentences(doc))
        self.assertEqual(sents, ["the line before the table", "the line after the table"])

    def test_cli_reports_bullets_as_short_sentences(self):
        doc = write_tmp("# List\n\n" + "\n".join(["- alpha beta gamma delta epsilon zeta"] * 5) + "\n")
        try:
            d = json.loads(run_measure([doc, "--json"]).stdout)[0]
            self.assertEqual(d["sentences"], 5)
            self.assertEqual(d["max_sentence_words"], 6)
            self.assertEqual(d["avg_sentence_words"], 6)
        finally:
            os.unlink(doc)


class TestCaseSensitiveEntries(unittest.TestCase):
    """`case_sensitive: true` compiles the entry and its exceptions without
    re.I. The motivating pair: the placeholder name "Lyra" must flag, the
    LYRA pencils brand must not, and no exception can tell them apart while
    it is compiled case-insensitively."""

    CORPUS = (
        "categories:\n"
        "  placeholders:\n"
        "    entries:\n"
        "      - pattern: '\\b(Lyra)\\b'\n"
        "        severity: error\n"
        "        case_sensitive: true\n"
        "      - pattern: '\\b(Eira)\\b'\n"
        "        severity: error\n"
        "        case_sensitive: true\n"
        "        exceptions:\n"
        "          - 'Eira Ltd'\n"
        "      - pattern: '\\b(Jaxon)\\b'\n"
        "        severity: error\n"
    )

    def setUp(self):
        self.corpus = write_tmp(self.CORPUS, suffix=".yaml")
        self.docs = []

    def tearDown(self):
        os.unlink(self.corpus)
        for d in self.docs:
            os.unlink(d)

    def gate(self, text):
        doc = write_tmp(text)
        self.docs.append(doc)
        r = run_measure([doc, "--corpus", self.corpus, "--fail-on", "error"])
        self.assertIn(r.returncode, (0, 1), r.stdout + r.stderr)
        return r.returncode

    def test_placeholder_name_flags_in_its_own_case(self):
        self.assertEqual(self.gate("The example user Lyra signs in first.\n"), 1)

    def test_the_brand_in_another_case_does_not_flag(self):
        self.assertEqual(self.gate("The LYRA pencils sit in the top drawer.\n"), 0)

    def test_an_exception_is_case_sensitive_too(self):
        self.assertEqual(self.gate("Eira Ltd ships the part on Monday.\n"), 0)
        self.assertEqual(self.gate("Eira reads the part number as eira ltd.\n"), 1)

    def test_an_entry_without_the_key_still_ignores_case(self):
        self.assertEqual(self.gate("The example user JAXON signs in first.\n"), 1)


class SetupErrorsExit2(unittest.TestCase):
    """v0.4.2: every non-verdict failure exits 2, so the gate hook fails open.
    An uncaught exception exits 1 in CPython, which the hook reads as a
    verdict; these pin the cases an adversarial re-break found."""

    CLEAN = "# T\n\nThe plan uses the cache and finishes in three steps.\n"

    def fixture(self, text, suffix=".md"):
        name = write_tmp(text, suffix=suffix)
        self.addCleanup(os.unlink, name)
        return name

    def test_yaml_is_utf8_under_ascii_locale(self):
        config = self.corpus_file("name: café\n")
        probe = """
import runpy
import sys
config, measure, filename = sys.argv[1:]
warnings = []
expected = {"name": "caf" + chr(233)}
if runpy.run_path(config)["load_yaml_file"](filename, warnings) != expected:
    sys.exit(ascii(warnings))
if runpy.run_path(measure)["load_yaml"](filename) != expected:
    sys.exit("measure did not load UTF-8 YAML")
"""
        resolver = os.path.join(os.path.dirname(MEASURE_PATH), "respeak-config.py")
        env = dict(os.environ, PYTHONUTF8="0", PYTHONCOERCECLOCALE="0", LC_ALL="C")
        result = subprocess.run([sys.executable, "-c", probe, resolver, MEASURE_PATH, config],
                                capture_output=True, env=env, timeout=scaled(10))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_yaml_depth(self):
        nested = "key: " + "[" * 2001 + "0" + "]" * 2001
        for flag in ("--config", "--corpus"):
            with self.subTest(flag=flag):
                result = run_measure([self.fixture(self.CLEAN), flag, self.corpus_file(nested)])
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("nests more than 2000", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def corpus_file(self, text):
        return self.fixture(text, suffix=".yaml")

    def test_non_utf8_doc_is_a_setup_error(self):
        f = tempfile.NamedTemporaryFile(mode="wb", suffix=".md", delete=False)
        self.addCleanup(os.unlink, f.name)
        f.write(b"# T\n\nThe plan uses the cache. Caf\xe9 is not UTF-8.\n")
        f.close()
        r = run_measure([f.name, "--fail-on", "error"])
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("not UTF-8", r.stderr)

    def test_bad_allow_regex_is_a_setup_error(self):
        cfg = self.fixture("gate:\n  allow: ['(']\n", suffix=".yaml")
        r = run_measure([self.fixture(self.CLEAN), "--fail-on", "error", "--config", cfg])
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("gate.allow", r.stderr)

    def test_corpus_shape_errors_exit_2(self):
        cases = {
            "no categories": "foo: bar\n",
            "empty file": "",
            "a list": "- a\n",
            "bad pattern": "categories:\n  x:\n    entries:\n      - {pattern: '(', severity: error}\n",
            "bad exception": "categories:\n  x:\n    entries:\n      - {phrase: foo, severity: error, exceptions: ['(']}\n",
            "bad severity": "categories:\n  x:\n    entries:\n      - {phrase: foo, severity: loud}\n",
            "bad case_sensitive": "categories:\n  x:\n    entries:\n      - {phrase: foo, severity: error, case_sensitive: sometimes}\n",
            "entry without text": "categories:\n  x:\n    entries:\n      - {severity: error}\n",
        }
        for name, text in cases.items():
            r = run_measure([self.fixture(self.CLEAN), "--fail-on", "error", "--corpus", self.corpus_file(text)])
            self.assertEqual(r.returncode, 2, "%s: rc=%s stderr=%s" % (name, r.returncode, r.stderr))
            self.assertIn("respeak-measure", r.stderr, name)
            self.assertNotIn("Traceback", r.stderr, name)

    def test_config_that_is_not_a_mapping_exits_2(self):
        cfg = self.fixture("- just\n- a list\n", suffix=".yaml")
        r = run_measure([self.fixture(self.CLEAN), "--config", cfg])
        self.assertEqual(r.returncode, 2, r.stderr)

    def test_a_real_verdict_still_exits_1(self):
        r = run_measure([self.fixture("# T\n\nThis is load-bearing.\n"), "--fail-on", "error"])
        self.assertEqual(r.returncode, 1, r.stderr)


class StdinAndEncoding(unittest.TestCase):
    """v0.4.3: '-' reads the document from stdin (so a skill can verify a
    narrative without a temp file), and a non-UTF-8 stdout never turns a
    report into a crash (which exits 1, the verdict status)."""

    def run_stdin(self, text, *args, env_extra=None):
        env = dict(os.environ)
        env.update(env_extra or {})
        return subprocess.run([sys.executable, MEASURE_PATH, "-"] + list(args),
                              input=text, capture_output=True, text=True, env=env)

    def test_stdin_pass_and_verdict(self):
        r = self.run_stdin("# T\n\nThe plan uses the cache.\n", "--fail-on", "error")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("<stdin>:", r.stdout)
        r = self.run_stdin("# T\n\nThis is load-bearing.\n", "--fail-on", "error")
        self.assertEqual(r.returncode, 1, r.stderr)
        r = self.run_stdin("# T\n\nfine\n", "--fail-on", "error", "--json")
        self.assertEqual(json.loads(r.stdout)[0]["doc"], "<stdin>")

    def test_stdin_twice_is_a_setup_error(self):
        r = subprocess.run([sys.executable, MEASURE_PATH, "-", "-"], input="x", capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)

    def test_non_utf8_stdout_does_not_crash_a_warn_only_report(self):
        doc = write_tmp("# T\n\nThe reviewer said “hello” on Monday. Nothing else changed.\n")
        self.addCleanup(os.unlink, doc)
        for enc in ("ascii", "latin-1"):
            r = subprocess.run([sys.executable, MEASURE_PATH, doc, "--fail-on", "error"],
                               capture_output=True, text=True, env=dict(os.environ, PYTHONIOENCODING=enc))
            self.assertEqual(r.returncode, 0, "%s: %s" % (enc, r.stderr))
            self.assertNotIn("Traceback", r.stderr)


# design/41 (the reword nudge): a third severity, `suggest`, in a sibling
# file. A suggest hit is a question for the narrator, never counted.
SG_BANNED = """version: 1
categories:
  fixture:
    entries:
      - phrase: "load-bearing"
        severity: error
        fix: "say what depends on it"
      - phrase: "leverages"
        severity: warn
        fix: "uses"
      - phrase: "robust"
        severity: warn
        tier: density
        fix: "name the property"
"""

SG_SUGGEST = """version: 1
categories:
  ledger_idiom:
    entries:
      - pattern: '\\b(no longer held|held (by|for|to|until|back))\\b'
        severity: suggest
        fix: '"waits for" or "belongs to"'
        keep: 'a lock or a runtime hold; custody; an event'
        provenance: owner-preference
        exceptions:
          - '\\bheld to (ransom|account)\\b'
      - pattern: '\\b(pays|paid)\\b'
        severity: suggest
        fix: '"costs"'
        provenance: owner-preference
        exceptions:
          - '\\bpa(ys|id) (attention|off)\\b'
          - '\\b(get|gets|got) paid\\b'
      - pattern: '\\breads as\\b'
        severity: suggest
        fix: '"counts as"'
        provenance: owner-preference
        exceptions:
          - '\\breads as follows\\b'
"""

# The refuter's five leak sentences: each holds an excused phrase and an
# idiom of the same entry. (sentence, the idiom's text, the excused text)
SG_LEAKS = [
    ("The hotfix is held for the release manager, who will be held to account for the slip.\n",
     "held for", "held to"),
    ("The refactor paid off, and now every session pays for the whole context.\n",
     "pays", "paid"),
    ("Nobody pays attention to who pays for the extra review.\n", "pays", None),
    ("Contractors get paid monthly, so the cleanup is paid by every session.\n", "paid", None),
    ("The clause reads as follows, and an empty file reads as a pass.\n", "reads as", None),
]


class TestSuggestSeverity(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.bare = tempfile.mkdtemp()
        for d in (self.dir, self.bare):
            with open(os.path.join(d, "banned-phrases.yaml"), "w") as f:
                f.write(SG_BANNED)
        with open(os.path.join(self.dir, "suggestions.yaml"), "w") as f:
            f.write(SG_SUGGEST)
        self.corpus = os.path.join(self.dir, "banned-phrases.yaml")
        self.bare_corpus = os.path.join(self.bare, "banned-phrases.yaml")
        self.tmps = []

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir)
        shutil.rmtree(self.bare)
        for p in self.tmps:
            os.unlink(p)

    def doc(self, text):
        p = write_tmp(text)
        self.tmps.append(p)
        return p

    def loaded(self):
        return rm.load_corpus(self.corpus)

    def suggest(self, text):
        return rm.scan_doc(rm.strip_exempt(text), self.loaded(), [])["suggest"]

    def test_the_sibling_file_loads(self):
        cats = self.loaded()["categories"]
        sev = {e["severity"] for c in cats.values() for e in c["entries"]}
        self.assertIn("suggest", sev)
        self.assertNotIn("suggest", {e.get("severity") for c in rm.load_corpus(self.bare_corpus)["categories"].values()
                                     for e in c["entries"]})

    def test_a_leak_sentence_gives_its_suggest_hit(self):
        """The refuter's F1: an exception excuses only a hit it overlaps."""
        for sentence, idiom, excused in SG_LEAKS:
            with self.subTest(sentence=sentence.strip()):
                hits = [x for h in self.suggest(sentence) for x in h["hits"]]
                texts = [x["text"].lower() for x in hits]
                self.assertEqual(texts, [idiom])
                if excused:
                    self.assertNotIn(excused, texts)

    def test_the_excused_phrase_alone_passes(self):
        for sentence in ("The owner will be held to account.\n", "The refactor paid off.\n",
                         "Nobody pays attention.\n", "Contractors get paid monthly.\n",
                         "The clause reads as follows.\n"):
            with self.subTest(sentence=sentence.strip()):
                self.assertEqual(self.suggest(sentence), [])

    def test_a_warn_exception_keeps_the_sentence_rule(self):
        corpus = {"categories": {"c": {"entries": [
            {"phrase": "the spine", "severity": "warn", "exceptions": [r"\bswitch\b"]}]}}}
        hits = rm.scan_doc("The spine carries traffic to every leaf switch.\n", corpus, [])
        self.assertEqual(hits["warn"], [])

    def test_suggest_only_text_passes_every_fail_on(self):
        p = self.doc("The hotfix is held for the release manager. The fix reads as a pass.\n")
        for level in ("warn", "error"):
            with self.subTest(level=level):
                r = run_measure([p, "--corpus", self.corpus, "--fail-on", level])
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_counts_and_budgets_ignore_suggestions(self):
        text = ("The hotfix is held for the release manager, a robust plan. "
                "Each session pays for the context. It reads as a pass.\n") * 3
        p = self.doc(text)
        with_sg = json.loads(run_measure([p, "--corpus", self.corpus, "--json"]).stdout)[0]
        without = json.loads(run_measure([p, "--corpus", self.bare_corpus, "--json"]).stdout)[0]
        self.assertEqual(with_sg["suggest_hits"], 9)
        for key in ("error_hits", "warn_hits", "density_hits", "density_per_1000_words",
                    "budgets", "budget_failures"):
            self.assertEqual(with_sg[key], without[key], key)
        self.assertEqual(without["suggest_hits"], 0)

    def test_the_baseline_never_counts_suggestions(self):
        base = self.doc("Plain text.\n")
        p = self.doc("The hotfix is held for the release manager.\n")
        r = run_measure([p, "--corpus", self.corpus, "--baseline", base, "--fail-on", "warn"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_fail_on_suggest_is_a_usage_error(self):
        r = run_measure([self.doc("Plain text.\n"), "--corpus", self.corpus, "--fail-on", "suggest"])
        self.assertEqual(r.returncode, 2, r.stderr)

    def test_report_and_json_give_each_hit_its_sentence(self):
        p = self.doc("The hotfix is held for the release manager.\n")
        r = run_measure([p, "--corpus", self.corpus])
        self.assertIn("suggest: 1 candidate, never counted (can a plain verb say it?)", r.stdout)
        self.assertRegex(
            r.stdout,
            r'\[ledger_idiom\] held for: "The hotfix is held for the release manager\." [\u2192>] "waits for" or "belongs to"',
        )
        lines = r.stdout.splitlines()
        self.assertLess([i for i, line in enumerate(lines) if line.startswith("em-dashes:")][0],
                        [i for i, line in enumerate(lines) if line.startswith("suggest:")][0])
        j = json.loads(run_measure([p, "--corpus", self.corpus, "--json"]).stdout)[0]
        self.assertEqual(j["suggest_hits"], 1)
        hit = j["detail"]["suggest"][0]["hits"][0]
        self.assertEqual(hit["sentence"], "The hotfix is held for the release manager.")

    def test_a_long_sentence_is_trimmed_and_the_list_stops_at_12(self):
        long = "The hotfix is held for " + "the very patient release manager " * 8 + ".\n"
        p = self.doc(long * 15)
        r = run_measure([p, "--corpus", self.corpus])
        cands = [line for line in r.stdout.splitlines() if line.startswith("  [ledger_idiom]")]
        self.assertEqual(len(cands), 12)
        self.assertIn("  and 3 more", r.stdout)
        j = json.loads(run_measure([p, "--corpus", self.corpus, "--json"]).stdout)[0]
        self.assertLessEqual(max(len(x["sentence"]) for x in j["detail"]["suggest"][0]["hits"]), 120)

    def test_no_suggestion_prints_no_suggest_line(self):
        r = run_measure([self.doc("Plain text here.\n"), "--corpus", self.corpus])
        self.assertNotIn("suggest", r.stdout)

    def test_gate_allow_skips_a_suggest_rule(self):
        p = self.doc("The hotfix is held for the release manager.\n")
        cfg = write_tmp("gate:\n  allow:\n    - 'held'\n", suffix=".yaml")
        self.tmps.append(cfg)
        j = json.loads(run_measure([p, "--corpus", self.corpus, "--config", cfg, "--json"]).stdout)[0]
        self.assertEqual(j["suggest_hits"], 0)

    def bad_sibling(self, text):
        with open(os.path.join(self.dir, "suggestions.yaml"), "w") as f:
            f.write(text)
        return run_measure([self.doc("Plain text.\n"), "--corpus", self.corpus])

    def test_a_density_suggest_entry_is_a_setup_error(self):
        r = self.bad_sibling(SG_SUGGEST.replace("severity: suggest\n        fix: '\"costs\"'",
                                                "severity: suggest\n        tier: density\n        fix: '\"costs\"'"))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("density", r.stderr)

    def test_a_warn_entry_in_suggestions_is_a_setup_error(self):
        r = self.bad_sibling(SG_SUGGEST.replace("severity: suggest", "severity: warn", 1))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("suggestions.yaml", r.stderr)

    def test_an_entry_without_severity_in_suggestions_is_a_setup_error(self):
        r = self.bad_sibling(SG_SUGGEST.replace("        severity: suggest\n", "", 1))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    def test_a_keep_over_120_characters_is_a_setup_error(self):
        r = self.bad_sibling(SG_SUGGEST.replace("a lock or a runtime hold; custody; an event", "x" * 121))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    def test_a_same_named_category_keeps_both_files_entries(self):
        with open(os.path.join(self.dir, "suggestions.yaml"), "w") as f:
            f.write(SG_SUGGEST.replace("ledger_idiom:", "fixture:"))
        p = self.doc("This design is load-bearing; the fix is held for the owner.\n")
        j = json.loads(run_measure([p, "--corpus", self.corpus, "--json"]).stdout)[0]
        self.assertEqual((j["error_hits"], j["suggest_hits"]), (1, 1))

    def test_a_suggest_twin_never_moves_a_warn_baseline(self):
        """Review 3 F1: a suggest entry with a warn entry's category and rule
        keeps its own count, so the warn hits' baseline is the warn count."""
        for name, text in (("banned-phrases.yaml", "warn"), ("suggestions.yaml", "suggest")):
            with open(os.path.join(self.dir, name), "w") as f:
                f.write("version: 1\ncategories:\n  house:\n    entries:\n"
                        "      - pattern: '\\bparked\\b'\n        severity: %s\n"
                        "        fix: '\"waits\"'\n        provenance: owner-preference\n"
                        "        exceptions:\n          - '\\bcar\\b'\n" % text)
        base = self.doc("The fix is parked by the car, then parked again.\n")
        p = self.doc("The fix is parked. The fix is parked.\n")
        r = run_measure([p, "--corpus", self.corpus, "--baseline", base, "--fail-on", "warn"])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("[new 2, pre-existing 0]", r.stdout)

    def test_each_hit_shows_its_own_context(self):
        """Review 3 F4: two hits of one text in a long sentence each show the
        words around their own offset."""
        text = ("The first hotfix is held for the release manager, and after a long list of "
                "unrelated steps that fill the middle of this sentence well past its limit, "
                "the second patch is held for the security lead.\n")
        hits = [x for h in self.suggest(text) for x in h["hits"]]
        self.assertEqual(len(hits), 2)
        self.assertIn("The first hotfix is held for", hits[0]["sentence"])
        self.assertIn("is held for the security lead", hits[1]["sentence"])
        self.assertLessEqual(max(len(x["sentence"]) for x in hits), 120)

    def test_the_sentence_lookup_is_linear_in_the_paragraph(self):
        """Review 3 F3: the review's 625 KB paragraph, dense with hits, measures
        in at most 1.5 times main's time: the shipped corpus with its sibling
        against the same corpus alone (the children's CPU time, so a loaded
        machine slows both alike)."""
        import resource
        import shutil
        shipped = os.path.join(HERE, "..", "plugin", "corpus", "packs", "agentik-house", "banned-phrases.yaml")
        alone = os.path.join(self.bare, "shipped.yaml")
        shutil.copyfile(shipped, alone)
        p = self.doc("The session pays for it. " * 25000 + "\n")
        def cost(corpus):
            t = resource.getrusage(resource.RUSAGE_CHILDREN)
            r = run_measure([p, "--corpus", corpus])
            u = resource.getrusage(resource.RUSAGE_CHILDREN)
            self.assertEqual(r.returncode, 0, r.stderr)
            return (u.ru_utime + u.ru_stime) - (t.ru_utime + t.ru_stime)
        without, with_sg = cost(alone), cost(shipped)
        self.assertLessEqual(with_sg, 1.5 * without, (with_sg, without))

    def test_a_block_with_no_sentence_mark_is_linear(self):
        """Review 4 F1: a 1 MB Markdown table, one block with no .!? and a
        suggest hit on one row in 40, measures in at most 1.5 times main's
        time: each hit's window and exception search are bounded around the
        hit, not the whole block (children's CPU, as above)."""
        import resource
        import shutil
        shipped = os.path.join(HERE, "..", "plugin", "corpus", "packs", "agentik-house", "banned-phrases.yaml")
        alone = os.path.join(self.bare, "shipped.yaml")
        shutil.copyfile(shipped, alone)
        rows = ["| item | cost | note |", "|---|---|---|"]
        size = 0
        while size < 1024 * 1024:
            i = len(rows)
            note = "the session pays for the window" if i % 40 == 0 else "a plain row of the table"
            rows.append(f"| item {i} | {i % 97} KB | {note} |")
            size += len(rows[-1]) + 1
        p = self.doc("# Costs\n\n" + "\n".join(rows) + "\n")
        def cost(corpus):
            t = resource.getrusage(resource.RUSAGE_CHILDREN)
            r = run_measure([p, "--corpus", corpus, "--json"])
            u = resource.getrusage(resource.RUSAGE_CHILDREN)
            self.assertEqual(r.returncode, 0, r.stderr)
            return (u.ru_utime + u.ru_stime) - (t.ru_utime + t.ru_stime), json.loads(r.stdout)[0]
        (without, _), (with_sg, res) = cost(alone), cost(shipped)
        self.assertGreater(res["suggest_hits"], 500)
        self.assertLessEqual(with_sg, 1.5 * without, (with_sg, without))

    def test_an_empty_or_comment_only_sibling_means_no_suggestions(self):
        """Review 3 O3: blanking suggestions.yaml turns suggestions off; it is
        not a setup error."""
        for body in ("", "# no suggestions here\n"):
            with self.subTest(body=body):
                with open(os.path.join(self.dir, "suggestions.yaml"), "w") as f:
                    f.write(body)
                p = self.doc("The hotfix is held for the release manager.\n")
                r = run_measure([p, "--corpus", self.corpus, "--json"])
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(json.loads(r.stdout)[0]["suggest_hits"], 0)


if __name__ == "__main__":
    unittest.main()
