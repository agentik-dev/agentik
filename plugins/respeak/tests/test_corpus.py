"""Tests for corpus/banned-phrases.yaml — the shipped rules themselves.

test_measure_gate.py covers the scanner's behavior with small ad-hoc
corpora; this module scans with the REAL corpus file, because the thing
under test is what the shipped entries do to real sentences: a literal
sense (a game title, a filename character, a planting style, food texture)
must pass, and the cliche the entry bans must still flag.

Unit-level checks import the module directly (same style as
test_measure_gate.py); the tier and case-sensitivity checks shell out,
because the JSON report is what the gate hook and the pass readers see.

Run: python3 -m unittest discover tests -v
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(__file__)
MEASURE_PATH = os.path.join(HERE, "..", "plugin", "scripts", "respeak-measure.py")
# The shipped corpus is its packs, joined in the default order (row rs1-respeak-packs).
PACK_DIRS = [os.path.join(HERE, "..", "plugin", "corpus", "packs", p) for p in ("core-clarity", "agentik-house")]
CORPUS_ARGS = ["--packs", ",".join(PACK_DIRS)]


def pack_files(name):
    return [os.path.join(d, name) for d in PACK_DIRS if os.path.isfile(os.path.join(d, name))]

_spec = importlib.util.spec_from_file_location("respeak_measure", MEASURE_PATH)
assert _spec is not None and _spec.loader is not None
rm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rm)

CORPUS = rm.join_docs([rm.load_yaml(p) for p in pack_files("banned-phrases.yaml")])


def write_tmp(text, suffix=".md"):
    f = tempfile.NamedTemporaryFile(mode="w", suffix=suffix, delete=False)
    f.write(text)
    f.close()
    return f.name


def run_measure(args, stdin=None):
    return subprocess.run(
        [sys.executable, MEASURE_PATH] + args,
        input=stdin, capture_output=True, text=True,
    )


def rules_hit(text):
    """Every rule the shipped corpus flags in one sentence, as the scanner
    sees it (exempt spans stripped first, like measure() does)."""
    hits = rm.scan_doc(rm.strip_exempt(text), CORPUS, [])
    return {h["rule"] for sev in hits for h in hits[sev]}


def entry_for(pattern):
    for cat in CORPUS["categories"].values():
        for e in cat["entries"]:
            if e.get("pattern") == pattern or e.get("phrase") == pattern:
                return e
    raise AssertionError("no corpus entry for %r" % pattern)


# rule -> (sentences whose sense is literal, sentence that is the cliche).
# Every literal sentence here is one a 2026-09-21 site pass met on a real
# family page, or the sense named in the entry's comment.
LITERAL_SENSES = {
    r'\bsymphony of\b': (
        ["Castlevania: Symphony of the Night sits on the PS1 shelf.\n"],
        "The release notes read like a symphony of moving parts.\n",
    ),
    r'\bshowcas(e|es|ed|ing)\b': (
        ["The Character Showcase panel is what Enka.Network reads.\n",
         "Turn on the in-game showcase before the account is scanned.\n"],
        "This page showcases the range of the catalog.\n",
    ),
    r'\bseamless(ly)?\b': (
        ["The Seamless HD Project replaces the Resident Evil 2 backgrounds.\n",
         "Seamless HD ships as a texture pack for the PC release.\n"],
        "The two tools work seamlessly together on every run.\n",
    ),
    r'\bunderscor(e|es|ed|ing)\b': (
        ["The true filename uses a hyphen, not underscore, and lowercase with.\n",
         "Use the underscore character between the two words.\n",
         "There is an underscore in the name of every episode file.\n"],
        "These numbers underscore the risk of a second outage.\n",
    ),
    r'\bjourney\b': (
        ["Dragon Quest VIII: Journey of the Cursed King runs on the PS2.\n"],
        "The journey to a working build took four weekends.\n",
    ),
    r'\bindelible( mark)?\b': (
        ["The Indelible Coterie banner returns in version 2.4.\n"],
        "The release left an indelible mark on the whole team.\n",
    ),
    'tapestry': (
        ["The alley bed holds a sempervivum tapestry of twenty-three rosettes.\n",
         "A tapestry lawn replaces turf with low creeping plants.\n",
         "The tapestry hedge mixes beech and hornbeam in one line.\n"],
        "The report weaves a rich tapestry of half-finished ideas.\n",
    ),
    'crisp': (
        ["Rest the bird ten minutes, uncovered to keep skin crisp.\n",
         "Just-picked cukes ferment far crisper than store ones.\n",
         "Leaf scorch shows as crisped margins on the south side.\n",
         "We walked at dawn in crisp air with frost on the deck.\n"],
        "The summary is crisp and the argument is clear.\n",
    ),
}


class TestLiteralSenseExceptions(unittest.TestCase):
    """Each entry's `exceptions:` clear the literal sense without retiring
    the rule. The false positives come from the 2026-09-21 site pass."""

    def test_literal_sense_passes(self):
        for rule, (literals, _) in LITERAL_SENSES.items():
            for sentence in literals:
                with self.subTest(rule=rule, sentence=sentence.strip()):
                    self.assertNotIn(rule, rules_hit(sentence))

    def test_cliche_still_flags(self):
        for rule, (_, cliche) in LITERAL_SENSES.items():
            with self.subTest(rule=rule, sentence=cliche.strip()):
                self.assertIn(rule, rules_hit(cliche))

    def test_every_exempted_entry_documents_its_exceptions(self):
        """A bare exception is a rule nobody can review: each of these
        entries carries a comment naming the page or sense behind it, and
        the YAML loader drops comments, so this checks the raw text."""
        raw = ""
        for p in pack_files("banned-phrases.yaml"):
            with open(p, encoding="utf-8") as f:
                raw += f.read()
        for rule in LITERAL_SENSES:
            with self.subTest(rule=rule):
                self.assertIn(rule, raw)
                start = raw.index(rule)
                body = raw[start:start + 1200]
                self.assertIn("exceptions:", body)
                self.assertIn("#", body[body.index("exceptions:"):])

    def test_error_sense_passes_the_gate_end_to_end(self):
        """The unit checks above read the buckets; this one pins the exit
        code the gate hook acts on, for an error-severity entry."""
        literal = run_measure(["-", *CORPUS_ARGS, "--fail-on", "error"],
                              stdin=LITERAL_SENSES[r'\bsymphony of\b'][0][0])
        self.assertEqual(literal.returncode, 0, literal.stdout + literal.stderr)
        cliche = run_measure(["-", *CORPUS_ARGS, "--fail-on", "error"],
                             stdin=LITERAL_SENSES[r'\bsymphony of\b'][1])
        self.assertEqual(cliche.returncode, 1, cliche.stdout + cliche.stderr)


class TestFormatTellDensityTier(unittest.TestCase):
    """Thematic breaks and curly quotes are generator and publisher output,
    so they count against the density budget instead of per occurrence."""

    DOC = ("# Page\n\nOne plain sentence of prose here.\n\n---\n\n"
           "The reviewer said \u201chello\u201d on Monday.\n\n---\n")

    def setUp(self):
        self.doc = write_tmp(self.DOC)

    def tearDown(self):
        os.unlink(self.doc)

    def report(self):
        r = run_measure([self.doc, *CORPUS_ARGS, "--json"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout)[0]

    def test_both_rules_land_in_the_density_bucket(self):
        d = self.report()
        density = {h["rule"]: h["count"] for h in d["detail"]["density"]}
        self.assertEqual(density.get(r'^-{3,}$'), 2)
        self.assertEqual(density.get('[\u201c\u201d]'), 2)

    def test_neither_rule_counts_as_a_warn_hit(self):
        d = self.report()
        warn = {h["rule"] for h in d["detail"]["warn"]}
        self.assertNotIn(r'^-{3,}$', warn)
        self.assertNotIn('[\u201c\u201d]', warn)
        self.assertEqual(d["warn_hits"], 0)

    def test_they_reach_the_density_budget(self):
        d = self.report()
        self.assertEqual(d["density_hits"], 4)
        self.assertEqual(d["budgets"]["warn_phrases_per_1000_words"]["value"],
                         d["density_per_1000_words"])

    def test_the_entries_declare_the_tier(self):
        self.assertEqual(entry_for(r'^-{3,}$').get("tier"), "density")
        self.assertEqual(entry_for('[\u201c\u201d]').get("tier"), "density")


def scanner_reads_case_sensitive():
    """True when the scanner honors a per-entry case_sensitive: true. The
    corpus declares the key before the scanner supports it (two branches),
    so the behavior checks below skip until both are merged."""
    corpus = write_tmp("categories:\n  x:\n    entries:\n"
                       "      - {pattern: '\\bFoo\\b', severity: error, case_sensitive: true}\n",
                       suffix=".yaml")
    try:
        r = run_measure(["-", "--corpus", corpus, "--fail-on", "error"],
                        stdin="the foo value is read once per run\n")
        return r.returncode == 0
    finally:
        os.unlink(corpus)


CASE_SENSITIVE_READY = scanner_reads_case_sensitive()
STOCK_NAMES = r'\b(Lyra|Eira|Jaxon|Elias)\b'


class TestCaseSensitiveStockNames(unittest.TestCase):
    """LYRA is a pencil brand on a real household page, and exceptions
    compile with re.I, so only case-sensitive matching separates the brand
    from the invented-character name."""

    def test_entry_declares_case_sensitive(self):
        self.assertIs(entry_for(STOCK_NAMES).get("case_sensitive"), True)

    @unittest.skipUnless(CASE_SENSITIVE_READY,
                         "scanner has no case_sensitive support yet (measure branch)")
    def test_brand_spelling_passes(self):
        self.assertNotIn(STOCK_NAMES, rules_hit("Two LYRA colored pencils sit in the drawer.\n"))

    @unittest.skipUnless(CASE_SENSITIVE_READY,
                         "scanner has no case_sensitive support yet (measure branch)")
    def test_invented_name_still_flags(self):
        self.assertIn(STOCK_NAMES, rules_hit("Lyra opened the door and read the map.\n"))


# rule -> (sentences in the ledger idiom, sentences whose sense is literal).
# The rules are the eleven the category had as density warns; since
# design/41 the register is eight reword suggestions in suggestions.yaml
# (TestLedgerIdiomSuggestions), where every idiom and every literal sample
# but the fixed phrases is a candidate: telling the senses apart is the
# narrator's question, not a word list's. All sentences are invented.
LEDGER_IDIOM = {
    r'\bno longer held\b': (
        ["The review is no longer held.\n",
         "The push is no longer held, so the row goes out tonight.\n"],
        ["The mutex is no longer held.\n",                              # locks
         "The key is no longer held once the process exits.\n"],       # runtime
    ),
    r'\bheld by\b': (
        ["The rule is held by a single test.\n",
         "Each open question is held by the coordinator's sitting.\n"],
        ["The job is held by the queue's key.\n",                      # runtime
         "The spinlock is held by the second goroutine.\n",            # locks
         "The meeting was held by the city council on Monday.\n",      # events
         "Most of the shares are held by two pension funds.\n"],       # assets
    ),
    r'\bheld (until|back)\b': (
        ["The release is held back until the audit.\n",
         "Every write is held until the review is ruled.\n"],
        ["The suspect was held until trial.\n",                        # custody
         "The spinlock is held until the handler returns.\n",          # locks
         "The signal is held back until the handler returns.\n",       # runtime
         "Press the button and keep it held until the light blinks.\n",  # press
         "She held back her tears until the car pulled away.\n",       # tears
         "He kept his breath held until the diver surfaced.\n"],       # breath
    ),
    r'\bheld for\b': (
        ["The change is held for the owner.\n"],
        ["He was held for questioning.\n",                             # questioning
         "The crew was held for ransom off the coast.\n",              # ransom
         "The lease is held for thirty seconds at most.\n",            # locks
         "The connection is held for the length of the request.\n",    # runtime
         "The suspect was held for two days in jail.\n",               # custody
         "The conference is held for three days each spring.\n",       # events
         "The same held for the second sample.\n"],                    # was true for
    ),
    r'\bheld to\b': (
        ["Each message is held to the style rules.\n"],
        ["The board was held to account.\n",
         "The champion was held to a draw in the final.\n",
         # review 1, F6: an event held to do something, a bound, a place,
         # a number, a person's principles
         "The vote was held to decide the leadership.\n",
         "The temperature was held to within one degree.\n",
         "The ceremony was held to honour the veterans.\n",
         "Costs were held to a minimum.\n",
         "The poster was held to the wall with tape.\n",
         "A referendum was held to settle the question.\n",
         "The match was held to raise money for charity.\n",
         "Speeds are held to 30 km/h in the town.\n",
         "He held to his principles throughout.\n",
         "The meeting was held to discuss the budget.\n"],
    ),
    r'\b(pays|paid)\b': (
        ["Every request pays for the whole file.\n",
         "That check is paid by every build that runs it.\n"],
        ["She paid the invoice.\n",                                    # money
         "He owes interest, so he paid the loan early.\n",             # money
         "He paid close attention to the logs.\n",                     # attention
         "Nobody pays attention to the night shift.\n",                # own words
         "The long week paid off in the end.\n",                       # pay off
         "They got paid on Friday.\n",                                 # get paid
         "She paid the plumber in full.\n",                            # review 1, O3
         "The rent was paid on time.\n"],                              # money paid
    ),
    r'\bstay(s|ed)? with (the|its|their|whoever)\b': (
        ["The final call stays with the lead.\n",
         "The record stays with whoever opened it.\n"],
        ["The marker stays with the text around it.\n",                # editor
         "She stays with the children while their parents travel.\n",  # people
         "He stayed with their grandparents for the summer.\n"],       # people
    ),
    r'\b(owes|owed)\b': (
        ["A second review is owed.\n",
         "The draft owes a final proofread.\n"],
        ["He owes the bank money.\n",                                  # money
         "The landlord is owed three months of rent.\n"],              # money
    ),
    r'\b(rides|riding|rode)\b': (
        ["The small fix rides the next release.\n"],
        ["He rode his bike along the river.\n",
         "She rides a horse on weekends.\n"],
    ),
    r'\b(lands|landed)\b': (
        ["The patch lands after the freeze.\n",
         "The row landed, so the install can start.\n"],
        ["The plane landed late.\n",                                   # aircraft
         "She landed a job at the studio.\n"],                         # landed a job
    ),
    r'\breads as\b': (
        ["An empty file reads as a pass.\n",
         "The summary reads as little more than a list of commits.\n",   # review 3 O1
         "An empty config reads as much a pass as a clean run does.\n"],
        ["The clause reads as follows.\n"],
    ),
}

# rule -> idiom sentences a software word elsewhere in the sentence once
# excused (review 1, F1 to F5; review 2, F1 and F2): each must flag.
LEDGER_OVERMATCH = {
    r'\b(lands|landed)\b': [
        "The control-plane fix lands after the freeze.\n",
        "The bump in flight lands after the corpus.\n",
        "The pilot lands next week.\n",
        "The data plane change landed on main.\n"],
    r'\b(rides|riding|rode)\b': [
        "The small fix rides the next release train.\n",
        "The event-bus patch rides the next release.\n",
        "The second wave of fixes rides the next tag.\n",
        "The change lifts the cap and rides the next release.\n"],
    r'\b(owes|owed)\b': [
        "The row owes a credit line to the research.\n",
        "A second review is owed on the ticket.\n",
        "Each card on the board owes one more pass.\n",
        # review 2, F1: a payee counts only when it is plainly a person.
        "The module owes its workers a drain step.\n"],
    r'\b(pays|paid)\b': [
        "Every ticket pays for the whole context.\n",
        "The change pays for itself in the areas of interest.\n",
        "The hook pays for $PATH lookups on every turn.\n",
        # review 2, F1: workers and drivers are software words too.
        "Each request pays for the extra workers.\n",
        "The patch pays for the slower drivers.\n"],
    r'\bstay(s|ed)? with (the|its|their|whoever)\b': [
        "The final call stays with the lead, who edits the text.\n",
        "The decision stays with the owner, not the characters in the plot.\n"],
    r'\bheld by\b': [
        "The key rule is held by a single test.\n",
        "The decision is held by the owner under load.\n"],
    r'\bheld for\b': [
        "The change is held for the owner while the job runs.\n",
        "The question is held for the owner, a key decision.\n",
        # review 2, F2: a poll is a runtime's loop, not an event held.
        "The poll is held for the next tick.\n"],
    r'\bheld (until|back)\b': [
        "The row is held until the owner reads the memory file.\n",
        "The release is held back until the writers sign off.\n",
        "The deploy is held until the trigger fires.\n"],
    r'\bheld to\b': [
        "Each message is held to the voice rules.\n",
        # review 2, F2: an event counts only when held to do something.
        "Each match is held to the same budget.\n"],
    r'\breads as\b': [
        "An empty gate reads as a pass.\n"],
}


SUGGEST = rm.join_docs([rm.load_yaml(p) for p in pack_files("suggestions.yaml")])
FULL = rm.load_packs(PACK_DIRS)

# The phrases made of the hit's own words, which pass (design/41 §2 item 6).
FIXED_PHRASES = [r'\bheld to (ransom|account)\b', r'\bpa(ys|id) (attention|off|a visit|tribute)\b',
                 r'\b(get|gets|got) paid\b', r'\breads as follows\b']

SUGGEST_RULES = {
    r'\b(no longer held|held (by|for|to|until|back))\b', r'\b(pays|paid)\b',
    r'\b(owes|owed)\b', r'\b(rides|riding|rode)\b', r'\b(lands|landed)\b',
    r'\bstay(s|ed)? with (the|its|their|whoever)\b', r'\breads as\b', r'\bcarries\b',
}


def suggest_texts(text):
    """Each suggest hit's text in one sentence, through the shipped corpus and
    its sibling, as the scanner sees it."""
    hits = rm.scan_doc(rm.strip_exempt(text), FULL, [])
    return [x["text"].lower() for h in hits["suggest"] for x in h["hits"]]


def ledger_samples(which):
    """Every idiom (which=0) or literal (which=1) sample above."""
    out = [s for pair in LEDGER_IDIOM.values() for s in pair[which]]
    if which == 0:
        out += [s for sents in LEDGER_OVERMATCH.values() for s in sents]
    return out


class TestLedgerIdiomSuggestions(unittest.TestCase):
    """The bookkeeping register (holding, owing, paying, riding, landing) is a
    reword suggestion in suggestions.yaml: a question per hit, never counted."""

    def category(self):
        return SUGGEST["categories"]["ledger_idiom"]

    def test_the_file_validates_and_holds_suggest_entries_alone(self):
        rm.validate_corpus(SUGGEST, "suggestions.yaml", suggest_only=True)

    def test_the_file_is_at_most_5120_bytes(self):
        # 4096 B until design/41 item 8's move and wish-list n15's anchored
        # exceptions; the narrator reads the file whole into each narrative.
        self.assertLessEqual(sum(os.path.getsize(p) for p in pack_files("suggestions.yaml")), 5120)

    def test_the_note_is_at_most_400_bytes(self):
        note = self.category().get("note") or ""
        self.assertTrue(note)
        self.assertLessEqual(len(note.encode("utf-8")), 400)

    def test_the_eight_entries(self):
        entries = self.category()["entries"]
        self.assertEqual({e["pattern"] for e in entries}, SUGGEST_RULES)
        for e in entries:
            with self.subTest(rule=e["pattern"]):
                self.assertEqual(e["severity"], "suggest")
                self.assertNotIn("tier", e)
                self.assertEqual(e["provenance"], "owner-preference")
                self.assertTrue(e.get("fix"))
                self.assertTrue(0 < len(e.get("keep") or "") <= 120)

    def test_patterns_are_re2_safe(self):
        for e in self.category()["entries"]:
            for rx in [e["pattern"]] + list(e.get("exceptions") or []):
                with self.subTest(rx=rx):
                    self.assertNotIn("(?", rx)
                    self.assertNotRegex(rx, r"\\[1-9]")

    def test_banned_phrases_holds_no_ledger_idiom(self):
        self.assertNotIn("ledger_idiom", CORPUS["categories"])
        sev = {e.get("severity") for c in CORPUS["categories"].values() for e in c["entries"]}
        self.assertNotIn("suggest", sev)

    def test_every_idiom_sample_is_a_suggest_hit(self):
        for sentence in ledger_samples(0):
            with self.subTest(sentence=sentence.strip()):
                self.assertTrue(suggest_texts(sentence))

    def test_every_literal_sample_is_a_suggest_hit_but_the_fixed_phrases(self):
        import re
        fixed = 0
        for sentence in ledger_samples(1):
            with self.subTest(sentence=sentence.strip()):
                if any(re.search(p, sentence, re.I) for p in FIXED_PHRASES):
                    fixed += 1
                    self.assertEqual(suggest_texts(sentence), [])
                else:
                    self.assertTrue(suggest_texts(sentence))
        self.assertEqual(fixed, 5)

    def test_no_density_hit_comes_from_these_entries(self):
        text = "".join(ledger_samples(0) + ledger_samples(1))
        with_sg = rm.scan_text(rm.strip_exempt(text), FULL, [], 25)
        without = rm.scan_text(rm.strip_exempt(text), CORPUS, [], 25)
        for key in ("error_hits", "warn_hits", "density_hits", "density_per_1000_words"):
            self.assertEqual(with_sg[key], without[key], key)
        self.assertGreater(with_sg["suggest_hits"], 0)

    def test_an_excused_phrase_excuses_no_other_hit(self):
        """The refuter's five sentences: an exception excuses only its own span."""
        for sentence, idiom in (
                ("The hotfix is held for the release manager, who will be held to account for the slip.\n", "held for"),
                ("The refactor paid off, and now every session pays for the whole context.\n", "pays"),
                ("Nobody pays attention to who pays for the extra review.\n", "pays"),
                ("Contractors get paid monthly, so the cleanup is paid by every session.\n", "paid"),
                ("The clause reads as follows, and an empty file reads as a pass.\n", "reads as")):
            with self.subTest(sentence=sentence.strip()):
                self.assertEqual(suggest_texts(sentence), [idiom])

    def test_no_longer_held_by_counts_once(self):
        self.assertEqual(suggest_texts("The record is no longer held by the visiting team.\n"),
                         ["no longer held"])

    def test_the_base_forms_stay_out(self):
        """"owe", "ride" and "pay" stay out: "a ride home" and "owe you an
        apology" are ordinary English."""
        for sentence in ("He gave his friend a ride home.\n", "I owe you an apology.\n",
                         "We pay the overhead once.\n", "The decoder reads as many bytes as it needs.\n",
                         "The client reads as much data as the buffer holds.\n",
                         "The scanner reads as far as the first blank line.\n"):
            with self.subTest(sentence=sentence.strip()):
                self.assertEqual(suggest_texts(sentence), [])


# design/41 §2 item 8 (rn4): the warn entries whose notes concede a plain
# sense move to suggestions.yaml, keyed by category, then rule.
MOVED = {
    "copula_avoidance": {r'\b(stands|serves) as\b', r'\bfunctions as\b', r'\boperates as\b',
                         r'\brepresents a\b', r'\brefers to\b'},
    "vague_association": {r'\bin connection (with|to)\b', r'\bin association with\b',
                          r'\bassociated with\b'},
    "hedging": {r'\barguably\b', r'\bsomewhat\b', r'\btend(s)? to\b'},
}
# One sentence per moved phrase: six, three and three.
MOVED_SAMPLES = [
    "The gateway serves as the entry point.\n", "The tag stands as the release marker.\n",
    "The cache functions as a buffer.\n", "The daemon operates as a proxy.\n",
    "The flag represents a choice.\n", "The term refers to the second stage.\n",
    "The ticket was filed in connection with the outage.\n",
    "The patch was written in association with the vendor.\n",
    "The delay is associated with the migration.\n",
    "This is arguably the cleaner fix.\n", "The build is somewhat slower.\n",
    "The tests tend to time out.\n",
]
# What stays warn: hedging's other words, split from arguably's old pattern.
STAYS_WARN = {r'\b(essentially|generally speaking|to some extent)\b': "It is essentially done.\n",
              r'\byou may want to\b': "Then you may want to rerun it.\n"}


class TestItem8MovesToSuggest(unittest.TestCase):
    """copula_avoidance, vague_association and three of hedging's words are a
    question in suggestions.yaml, never counted; the rest stay warn."""

    def scan(self, text, corpus=FULL):
        return rm.scan_text(rm.strip_exempt(text), corpus, [], 25)

    def measure(self, text, *flags):
        doc = write_tmp(text)
        self.addCleanup(os.unlink, doc)
        return run_measure([doc, *CORPUS_ARGS, "--json"] + list(flags))

    def test_suggestions_holds_each_moved_entry_with_a_keep(self):
        cats = SUGGEST["categories"]
        for cat, rules in MOVED.items():
            with self.subTest(category=cat):
                self.assertIn(cat, cats)
                entries = {e["pattern"]: e for e in cats[cat]["entries"]}
                self.assertEqual(set(entries), rules)
                for e in entries.values():
                    self.assertEqual(e["severity"], "suggest")
                    self.assertTrue(e.get("fix"))
                    self.assertTrue(0 < len(e.get("keep") or "") <= 120)

    def test_banned_phrases_holds_none_of_them(self):
        moved = set().union(*MOVED.values())
        rules = {e.get("pattern") for c in CORPUS["categories"].values() for e in c["entries"]}
        self.assertEqual(rules & moved, set())
        self.assertNotIn(r'\b(arguably|essentially|generally speaking|to some extent)\b', rules)

    def test_each_moved_phrase_is_a_suggest_hit_never_counted(self):
        for sentence in MOVED_SAMPLES:
            with self.subTest(sentence=sentence.strip()):
                r = self.scan(sentence)
                self.assertEqual((r["error_hits"], r["warn_hits"], r["density_hits"]), (0, 0, 0))
                rules = {h["rule"] for h in r["detail"]["suggest"]}
                self.assertTrue(rules & set().union(*MOVED.values()), rules)

    def test_a_moved_hit_trips_no_budget_and_no_fail_on_warn(self):
        r = self.measure("".join(MOVED_SAMPLES), "--fail-on", "warn")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        d = json.loads(r.stdout)[0]
        self.assertEqual(d["suggest_hits"], len(MOVED_SAMPLES))
        self.assertEqual(d["density_per_1000_words"], 0)
        self.assertEqual(d["budget_failures"], 0)

    def test_an_entry_that_stays_warn_still_fails_at_fail_on_warn(self):
        for rule, sentence in STAYS_WARN.items():
            with self.subTest(rule=rule):
                r = self.measure(sentence, "--fail-on", "warn")
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                d = json.loads(r.stdout)[0]
                self.assertIn(rule, {h["rule"] for h in d["detail"]["warn"]})


# rn4 review 1: the fix a suggest hit prints says what the Subject test says.
HELD_FIX = '"waits for", "is kept back" or "must meet"; name a holder only where the source names one; never "Y holds X"'
STAYS_FIX = '"belongs to" or "is decided by"; name a decider only where the source names one'


class TestSuggestFixesMatchTheSubjectTest(unittest.TestCase):
    """A suggest entry's fix names no holder or decider its source lacks, and no
    replacement rewrites a suggest phrase before the narrator asks its question."""

    def test_the_held_fix_names_a_holder_only_where_the_source_does(self):
        doc = write_tmp("The hotfix is held for the release manager.\n"
                        "The rollback stays with the on-call lead until the incident closes.\n")
        self.addCleanup(os.unlink, doc)
        r = run_measure([doc, *CORPUS_ARGS])
        lines = [line for line in r.stdout.splitlines() if line.startswith("  [ledger_idiom]")]
        self.assertEqual(len(lines), 2, r.stdout)
        self.assertTrue(lines[0].endswith(('release manager." \u2192 ' + HELD_FIX, 'release manager." > ' + HELD_FIX)), lines[0])
        self.assertTrue(lines[1].endswith(('incident closes." \u2192 ' + STAYS_FIX, 'incident closes." > ' + STAYS_FIX)), lines[1])
        self.assertNotIn("name who keeps it", r.stdout)
        self.assertNotIn("name who decides", r.stdout)

    def test_no_replacement_rewrites_a_suggest_phrase(self):
        import re
        froms = [str(p["from"]) for p in rm.join_docs([rm.load_yaml(p) for p in pack_files("replacements.yaml")])["replacements"]]
        for c in SUGGEST["categories"].values():
            for e in c["entries"]:
                flags = 0 if e.get("case_sensitive") else re.IGNORECASE
                with self.subTest(rule=e["pattern"]):
                    self.assertEqual([f for f in froms if re.search(e["pattern"], f, flags)], [])

    def test_associated_with_never_maps_to_a_cause(self):
        e = {e["pattern"]: e for e in SUGGEST["categories"]["vague_association"]["entries"]}
        self.assertNotIn("caused", e[r'\bassociated with\b']["fix"])


class TestNarratorReadsSuggestions(unittest.TestCase):
    """design/41 rn3: the narrator asks the question and reads the file; the
    description's corpus figure is within 2 KB of what it reads."""

    PLUGIN = os.path.join(HERE, "..", "plugin")

    def read(self, rel):
        with open(os.path.join(self.PLUGIN, rel), encoding="utf-8") as f:
            return f.read()

    def test_the_agent_asks_the_question_and_loads_the_file(self):
        agent = " ".join(self.read("agents/respeak.md").split())
        self.assertIn("can a plain verb say this without losing the meaning, "
                      "the subject or the precision?", agent)
        self.assertIn("suggestions.yaml", agent)

    def test_the_subject_test_names_no_actor_the_source_lacks(self):
        """rn4 R1: "the hotfix is held for the release manager" became "the
        release manager keeps the hotfix back" on 0.14.0."""
        agent = " ".join(self.read("agents/respeak.md").split())
        self.assertIn("a reword names only an actor the source names", agent)
        self.assertIn('"X is held for Y" says what X waits for, not who holds it: '
                      'it becomes "X waits for Y", or the word is kept; it never becomes '
                      '"Y holds X". Where the source names no holder, the reword names none.',
                      agent)
        self.assertNotIn("where who acts matters, name that actor", agent)

    def test_step_4_stays_within_200_bytes_of_main(self):
        agent = self.read("agents/respeak.md")
        step = agent[agent.index("4. **Apply the gates**"):agent.index("5. **State uncertainty")]
        self.assertLessEqual(abs(len(step.encode("utf-8")) - 998), 200)   # 998 B at 0.14.0

    def test_the_skill_reads_the_file_where_it_renders_itself(self):
        self.assertIn("`suggestions.yaml`", self.read("skills/respeak/SKILL.md"))

    def test_the_description_names_the_corpus_size(self):
        import re
        m = re.search(r"reads ([\d,]+) bytes of style corpus", self.read("agents/respeak.md"))
        self.assertIsNotNone(m)
        total = sum(os.path.getsize(os.path.join(root, f)) for d in PACK_DIRS
                    for root, _dirs, files in os.walk(d) for f in files)
        self.assertEqual(total, int(m.group(1).replace(",", "")))


if __name__ == "__main__":
    unittest.main()
