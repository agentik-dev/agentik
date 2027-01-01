"""The strict subset: an accepted corpus with its values, a refused corpus with its reason."""

import contextlib
import math
import random
import struct
import sys
import unittest
from pathlib import Path
from unittest import mock

try:
    import pytest
except ImportError:  # pragma: no cover - bare stdlib unittest interpreters (3.9 / 3.15)
    pytest = None

_SESSION_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_SESSION_ROOT / "plugin" / "lib"), str(_SESSION_ROOT / "plugin" / "lib" / "_vendor")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import claude_session.yamlsubset as ys  # noqa: E402
from claude_session.yamlsubset import YAMLSubsetError, dump, load  # noqa: E402

ACCEPTED = [
    ("", {}),
    ("# only a comment\n", {}),
    ("a: 1\nb: -2\nc: 0.8\n", {"a": 1, "b": -2, "c": 0.8}),
    ("a: null\nb: ~\nc:\n", {"a": None, "b": None, "c": None}),
    ("a: true\nb: false\n", {"a": True, "b": False}),
    ("a: bare words here\n", {"a": "bare words here"}),
    ("a: \"x # not a comment\"\n", {"a": "x # not a comment"}),
    ("a: 'it''s'\n", {"a": "it's"}),
    ("a: x  # trailing\n", {"a": "x"}),
    ("a: history/sittings\n", {"a": "history/sittings"}),
    ("a:\n  b:\n    c: 1\n  d: 2\ne: 3\n", {"a": {"b": {"c": 1}, "d": 2}, "e": 3}),
    ("a:\n  - x\n  - 2\n", {"a": ["x", 2]}),
    ("a:\n- x\n- y\nb: 1\n", {"a": ["x", "y"], "b": 1}),
    ("a: [Read, Glob, \"x, y\"]\n", {"a": ["Read", "Glob", "x, y"]}),
    ("a: []\nb: {}\n", {"a": [], "b": {}}),
    ("c: {context: 180000, turns: 400}\n", {"c": {"context": 180000, "turns": 400}}),
    ("relay: {enabled: auto}\n", {"relay": {"enabled": "auto"}}),
    ("i:\n  - {path: /a, sha256: null}\n", {"i": [{"path": "/a", "sha256": None}]}),
    ("a:\n  - k: v\n", {"a": [{"k": "v"}]}),
    ("gate:\n  classes:\n    - repo: demo\n      command: \"*\"\n      cpu: 4\n      mem_mb: 4096\n"
     "    - repo: other\n      command: make check\n      cpu: 2\n      mem_mb: 2048\n",
     {"gate": {"classes": [{"repo": "demo", "command": "*", "cpu": 4, "mem_mb": 4096},
                           {"repo": "other", "command": "make check", "cpu": 2, "mem_mb": 2048}]}}),
]

REFUSED = [
    ("a: &x 1\n", "anchor"),
    ("a: *x\n", "alias"),
    ("a: !tag x\n", "tag"),
    ("a: |\n  text\n", "multi-line scalar"),
    ("a: >\n  text\n", "multi-line scalar"),
    ("a: one\n  two\n", "multi-line scalar"),
    ("a:\n  - - x\n", "nested list"),
    ("a:\n  - [x]\n", "nested list"),
    ("a: [[x]]\n", "nested flow collection"),
    ("a: {b: {c: 1}}\n", "nested flow collection"),
    ("a:\n\tb: 1\n", "tab"),
    ("a: 1\na: 2\n", "duplicate key"),
    ("a: {b: 1, b: 2}\n", "duplicate key"),
    ("---\na: 1\n", "document marker"),
    ("- a\n", "top level must be a mapping"),
    ("a: [{k: 1}]\n", "nested flow collection"),
    ("a: [, 1]\n", "empty flow item"),
    ("a: [1, , 2]\n", "empty flow item"),
    ("a:\n  - k:\n      sub: 1\n", "nested block"),
    ("a:\n  - k: [1, 2]\n", "flow collection"),
    ("a:\n  - k: {sub: 1}\n", "flow collection"),
    ("a:\n  - k: 1\n    k: 2\n", "duplicate key"),
    ("a:\n  - k:\n", "key with no value"),
    ("a:\n  - k:\n    m: 1\n", "key with no value"),
    ("a:\n  - k: 1\n   m: 2\n", "bad indentation"),
    ("a:\n  - k: 1\n      m: 2\n", "bad indentation"),
    ("a:\n  -   k: 1\n    m: 2\n", "bad indentation"),
    ("a:\n  - k: 1\n\tm: 2\n", "tab"),
    ("a: \"open\n", "unterminated quote"),
    ("  a: 1\n", "bad indentation"),
    ("a:\n    b: 1\n  c: 2\n", "bad indentation"),
    ("a:\n  - x\n  b: 1\n", "bad indentation"),
    ("just text\n", "not a `key: value` line"),
]


if pytest is not None:
    @pytest.mark.parametrize("text,want", ACCEPTED)
    def test_accepted(text, want):
        assert load(text) == want

    @pytest.mark.parametrize("text,reason", REFUSED)
    def test_refused(text, reason):
        with pytest.raises(YAMLSubsetError) as e:
            load(text)
        assert reason in e.value.reason
        assert e.value.line >= 1

    def test_error_names_the_line():
        with pytest.raises(YAMLSubsetError) as e:
            load("a: 1\nb: 2\nb: 3\n")
        assert e.value.line == 3

    def test_dump_round_trips_and_keeps_order():
        obj = {"z": 1, "a": {"y": [1, "two"], "x": None, "e": {}},
               "s": "needs: quoting", "t": "true", "i": [{"path": "/p", "sha256": None}]}
        text = dump(obj)
        assert load(text) == obj
        assert list(load(text)) == ["z", "a", "s", "t", "i"]
        assert dump(obj) == text

    def test_dump_refuses_nested_lists():
        with pytest.raises(ValueError):
            dump({"a": [[1]]})


# A quote opens only where a scalar starts. Each text with what the fallback reader gives, which is
# what PyYAML gives; None stands for a refusal.
QUOTES = [
    ('k: Answer \\"done\\" at the end  # the closing word\n',
     {"k": 'Answer \\"done\\" at the end'}),
    ('k: [Bash(echo \\"x\\"), Read]\n', {"k": ['Bash(echo \\"x\\")', "Read"]}),
    ("k: it's a # comment\n", {"k": "it's a"}),
    ("k: [it's, b]\n", {"k": ["it's", "b"]}),
    ("k:\n  - it's # c\n", {"k": ["it's"]}),
    ('k: say "a # b"\n', {"k": 'say "a'}),
    ("k: a, 'b # c'\n", {"k": "a, 'b"}),
    ('k: "say \\"hi\\" # now"  # c\n', {"k": 'say "hi" # now'}),
    ('k: "a\\\\" # c\n', {"k": "a\\"}),
    ("k: 'it''s # in'  # c\n", {"k": "it's # in"}),
    ("k: [a, \"b, c\", 'd, e']  # c\n", {"k": ["a", "b, c", "d, e"]}),
    ("k: {x: \"a, b\", y: it's, z: 'c # d'}  # c\n",
     {"k": {"x": "a, b", "y": "it's", "z": "c # d"}}),
    ('k:\n  - "a # b"  # c\n', {"k": ["a # b"]}),
    ('k: "open # c\n', None),
    ("k: 'open # c\n", None),
    ('k: [a, "b, c]\n', None),
    ("k: {x: 'a, y: b}\n", None),
    ('k: "open\\"\n', None),
]


class TestAQuoteOpensWhereAScalarStarts(unittest.TestCase):
    def test_the_fallback_reader(self):
        for text, want in QUOTES:
            with self.subTest(text=text), _reader("fallback"):
                if want is None:
                    with self.assertRaises(YAMLSubsetError):
                        load(text)
                else:
                    self.assertEqual(load(text), want)

    def test_the_written_results_are_pyyamls(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("no PyYAML here")
        for text, want in QUOTES:
            with self.subTest(text=text):
                if want is None:
                    with self.assertRaises(yaml.YAMLError):
                        yaml.safe_load(text)
                else:
                    self.assertEqual(yaml.safe_load(text), want)


class _UnittestYAMLSubset(unittest.TestCase):
    __test__ = False

    def test_accepted_corpus(self):
        for text, want in ACCEPTED:
            with self.subTest(text=text):
                self.assertEqual(load(text), want)

    def test_refused_corpus(self):
        for text, reason in REFUSED:
            with self.subTest(text=text):
                with self.assertRaises(YAMLSubsetError) as cm:
                    load(text)
                self.assertIn(reason, cm.exception.reason)
                self.assertGreaterEqual(cm.exception.line, 1)

    def test_error_names_the_line(self):
        with self.assertRaises(YAMLSubsetError) as cm:
            load("a: 1\nb: 2\nb: 3\n")
        self.assertEqual(cm.exception.line, 3)

    def test_dump_round_trips_and_keeps_order(self):
        obj = {"z": 1, "a": {"y": [1, "two"], "x": None, "e": {}},
               "s": "needs: quoting", "t": "true", "i": [{"path": "/p", "sha256": None}]}
        text = dump(obj)
        self.assertEqual(load(text), obj)
        self.assertEqual(list(load(text)), ["z", "a", "s", "t", "i"])
        self.assertEqual(dump(obj), text)

    def test_dump_refuses_nested_lists(self):
        with self.assertRaises(ValueError):
            dump({"a": [[1]]})


# The fix row s2-sessionstart-drift-spools-2, R4: every character the delegated `load` refuses
# raw (C0, DEL, C1, U+2028, U+2029) is written by `dump` as an escape, so `load(dump(x)) == x`.
REFUSED_RAW = ([chr(c) for c in range(0x00, 0x20)] + [chr(c) for c in range(0x7F, 0xA0)]
               + ["\u2028", "\u2029"])


class TestDumpEscapesWhatLoadRefuses(unittest.TestCase):
    def test_round_trip_in_a_scalar_a_flat_list_and_a_list_of_flat_mappings(self):
        for ch in REFUSED_RAW:
            s = "x" + ch + "y"
            for obj in ({"a": s}, {"a": [s, "z"]}, {"a": [{"k": s, "n": 1}, {"k": "plain"}]}):
                with self.subTest(ch="U+%04X" % ord(ch), shape=type(obj["a"]).__name__):
                    text = dump(obj)
                    self.assertNotIn(ch, text.replace("\n", "") if ch == "\n" else text)
                    self.assertEqual(text.count("\n"), len(text.splitlines()))
                    self.assertEqual(load(text), obj)

    def test_r7_m46_the_fallback_reader_parses_when_agentik_core_is_absent(self):
        from unittest import mock
        import claude_session.yamlsubset as ys
        with mock.patch.object(ys, "_repo_config", None), mock.patch.dict(
                sys.modules, {"agentik_core": None, "agentik_core.repo_config": None}):
            self.assertEqual(ys.load("a: 1\nb: [x, y]\nc:\n  d: two\n"),
                             {"a": 1, "b": ["x", "y"], "c": {"d": "two"}})

    def test_r11_a_value_ending_in_a_line_feed_round_trips(self):
        # The fix row's R11: a plain value with a final line feed is quoted and escaped, so the
        # line feed is kept and `dump`'s text holds it raw nowhere inside a value.
        # Row s3-yamlsubset-plain-scalar-forms, R4: a final carriage return, U+2028 and U+0085
        # pin review 2's three `_PLAIN` mutants (N1).
        for s in ("x\n", "\n", "x\r\n", ".claude/edit-gates\n", "x\r", "x\u2028", "x\x85"):
            for obj, lines in (({"a": s}, 1), ({"a": [s, "z"]}, 1),
                               ({"a": [{"k": s, "n": 1}, {"k": "plain"}]}, 3)):
                with self.subTest(value=s, shape=type(obj["a"]).__name__):
                    text = dump(obj)
                    self.assertEqual(text.count("\n"), lines, text)
                    self.assertTrue(text.endswith("\n"), text)
                    self.assertEqual(load(text), obj)

    def test_every_refused_character_is_a_backslash_u_escape(self):
        for ch in ("\x7f", "\x85", "\x9b", "\u2028", "\u2029"):
            with self.subTest(ch="U+%04X" % ord(ch)):
                self.assertEqual(dump({"a": ch}), 'a: "\\u%04x"\n' % ord(ch))


# Row s3-yamlsubset-plain-scalar-forms: `dump` writes a string the reader converts (a number, a
# boolean or null) quoted, and a finite float in a form the reader takes as a float, so
# `load(dump(x))` gives back `x` with its own type under the delegated and the fallback reader.
READERS = ("delegated", "fallback")
SPELLINGS = ("null", "Null", "NULL", "~", "true", "True", "TRUE", "false", "False", "FALSE")
R1_STRINGS = ((".5", ".0", ".5e3", ".5E-3", ".5e+3", ".5e-3", ".1e1", ".5e999", ".5e-999",
               "-.5", "+.5", "." + "1234567890" * 4) + SPELLINGS
              + ("12", "-1", "+1", "007", "1.", "1.5", "1e5"))
R3_FLOATS = (1e20, -1e20, 1e16, 1e-7, 5e-324, 1e308, -0.0, 0.1, 1.5e300)


def _reader(name):
    """The delegated reader as installed, or the fallback (patched as the R7 M46 test does)."""
    if name == "delegated":
        return contextlib.nullcontext()
    stack = contextlib.ExitStack()
    stack.enter_context(mock.patch.object(ys, "_repo_config", None))
    stack.enter_context(mock.patch.dict(
        sys.modules, {"agentik_core": None, "agentik_core.repo_config": None}))
    return stack


def _shapes(v):
    return (("scalar", {"a": v}), ("list first", {"a": [v, "z"]}), ("list alone", {"a": [v]}),
            ("list last", {"a": ["z", v]}),
            ("flat mappings", {"a": [{"k": v, "n": 1}, {"k": "plain"}]}),
            ("nested mapping", {"a": {"b": {"c": v}}}))


def _same(a, b):
    """Equal and of the same type all the way down; a float's sign counts (-0.0 is not 0.0)."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return list(a) == list(b) and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, float):
        return a == b and math.copysign(1.0, a) == math.copysign(1.0, b)
    return a == b


def _random_float(rng):
    """A finite 64-bit float from random bits."""
    while True:
        f = struct.unpack("<d", struct.pack("<Q", rng.getrandbits(64)))[0]
        if math.isfinite(f):
            return f


class _RoundTrip(unittest.TestCase):
    __test__ = False

    def assertRoundTrips(self, values, shapes=_shapes):
        """`load(dump(obj))` is `obj`, type for type, for each value in each shape, both readers."""
        self.assertIsNotNone(ys._repo_config, "the delegated reader is not importable")
        bad = []
        for name in READERS:
            with _reader(name):
                for v in values:
                    for shape, obj in shapes(v):
                        text = dump(obj)
                        try:
                            got = load(text)
                        except YAMLSubsetError as e:
                            got = "refused: %s" % e
                        if not _same(got, obj):
                            bad.append((name, shape, v, text, got))
        self.assertEqual([], bad[:6], "%d of the round trips differ" % len(bad))


class TestDumpQuotesWhatTheReaderConverts(_RoundTrip):
    __test__ = True

    def test_r1_a_string_the_reader_converts_comes_back_a_string(self):
        self.assertRoundTrips(R1_STRINGS)


class TestDumpWritesAFiniteFloatAsAFloat(_RoundTrip):
    __test__ = True

    def test_r3_a_finite_float_comes_back_a_float(self):
        self.assertRoundTrips(R3_FLOATS)

    def test_r3_a_seeded_set_of_finite_floats_comes_back_floats(self):
        rng = random.Random(20261216)
        values = [_random_float(rng) for _ in range(2000)]
        # random bits seldom give a float whose `repr` has one significant digit and an exponent
        values += [float("%de%d" % (rng.randint(1, 9), rng.randint(-320, 300))) for _ in range(300)]
        values += [-v for v in values[-300:]]
        bad = [(v, dump({"a": v})) for v in values
               if not ys._FLOAT.fullmatch(dump({"a": v})[len("a: "):-1])]
        self.assertEqual([], bad[:6], "%d texts the reader does not take as a float" % len(bad))
        self.assertRoundTrips(values)


class TestDumpRoundTripProperty(_RoundTrip):
    __test__ = True

    def test_quoted_punctuation_stays_in_the_scalar(self):
        values = ['hello " # world', 'x, "y, z"', 'x\\', '"[]{}"', "it's # here"]
        values.extend("x" + "\\" * n + '"' + tail for n in range(5)
                      for tail in (" # comment", ",", "[", "]", "{", "}"))
        self.assertRoundTrips(values)

    def test_doubled_single_quote_and_real_comment(self):
        for reader in READERS:
            with self.subTest(reader=reader), _reader(reader):
                self.assertEqual(load("a: ['it''s # here, []', z] # ignored\n"),
                                 {"a": ["it's # here, []", "z"]})

    def test_escaped_quote_does_not_close_an_unterminated_item(self):
        for reader in READERS:
            with self.subTest(reader=reader), _reader(reader), self.assertRaises(YAMLSubsetError):
                load('a: ["open\\"]\n')

    ALPHABET = ".0123456789eE+-_/aZ"
    MIXED_IN = SPELLINGS + ("yes", "On", ".inf", ".NaN", " ", "#", ": ", "\n", "\r", "\u2028",
                            "\x85")

    def test_r5_a_seeded_round_trip_property(self):
        rng = random.Random(5)
        strings = ["".join(rng.choice(self.ALPHABET) for _ in range(rng.randint(0, 12)))
                   for _ in range(3000)]
        pieces = list(self.ALPHABET) + list(self.MIXED_IN) * 3
        strings += ["".join(rng.choice(pieces) for _ in range(rng.randint(1, 6)))
                    for _ in range(2000)]

        def shapes(v):
            return (("scalar", {"a": v}), ("flat list", {"a": [v, "z"]}),
                    ("flat mappings", {"a": [{"k": v, "n": 1}, {"k": "plain"}]}))
        self.assertRoundTrips(strings, shapes)
        self.assertRoundTrips((0, -1, 2 ** 63, 10 ** 20, True, False, None) + R3_FLOATS, shapes)


class TestOneNumberDetector(_RoundTrip):
    """The owner's R10 to R12: `dump` and the fallback reader decide a number by one function,
    `yamlsubset._number`, pinned to `repo_config`'s reader; a number form is converted only
    where its value is finite, and a token with `_` is never a number."""
    __test__ = True

    def test_r10_the_writer_and_the_fallback_reader_share_the_detector(self):
        def stub(tok):
            return 42 if tok == "zzz" else None
        with mock.patch.object(ys, "_number", stub):
            self.assertEqual(dump({"a": "zzz", "b": "zzy"}), 'a: "zzz"\nb: zzy\n')
            with _reader("fallback"):
                self.assertEqual(load("a: zzz\nb: [zzz]\nc:\n  - {k: zzz}\n"),
                                 {"a": 42, "b": [42], "c": [{"k": 42}]})

    def test_r10_the_detector_agrees_with_the_delegated_reader(self):
        rng = random.Random(10)
        tokens = list(R1_STRINGS) + ["".join(rng.choice(".0123456789eE+-_x")
                                             for _ in range(rng.randint(1, 9)))
                                     for _ in range(3000)]
        bad = []
        for tok in tokens:
            try:
                got = load("a: %s\n" % tok)["a"]
            except YAMLSubsetError as e:
                if "not finite" in e.reason and ys._number(tok) is not ys._NOT_FINITE:
                    bad.append((tok, "refused", ys._number(tok)))
                continue
            n = ys._number(tok)
            if isinstance(got, str):
                if n is not None and n is not ys._NOT_FINITE:
                    bad.append((tok, got, n))
            elif tok not in SPELLINGS and not _same(got, n):
                bad.append((tok, got, n))
        self.assertEqual([], bad[:6], "%d tokens differ" % len(bad))

    def test_r10_a_commit_id_a_dot_float_and_an_exponent_come_back_strings(self):
        self.assertRoundTrips(("7319420e5", ".5", "1e+20"))

    def test_r11_a_number_form_that_is_not_finite_is_no_number(self):
        for tok in ("1e999", "-1e999", ".5e999", "-.5e999", "1.0e999", "inf", "-inf", "Infinity",
                    "nan", "NaN", "INF"):
            with self.subTest(tok=tok):
                self.assertIs(ys._number(tok), ys._NOT_FINITE)
        for tok in (".5e999", "1.0e999", "inf"):
            with self.subTest(tok=tok), _reader("fallback"):
                for text in ("a: %s\n", "a: [%s]\n", "a:\n  - {k: %s}\n"):
                    self.assertFalse(any(isinstance(x, float) for x in _leaves(load(text % tok))))

    def test_r11_dump_quotes_a_non_finite_spelling(self):
        for s in ("1e999", ".5e999", "inf", "Infinity", "nan", "NaN"):
            with self.subTest(s=s):
                self.assertEqual(dump({"a": s}), 'a: "%s"\n' % s)
        self.assertRoundTrips(("1e999", ".5e999", "inf", "Infinity", "nan", "NaN", "-inf"))

    def test_r12_a_token_with_an_underscore_is_no_number(self):
        for tok in ("1_000", "1_0e2", ".5_0", "1_0.5", "_1"):
            with self.subTest(tok=tok):
                self.assertIsNone(ys._number(tok))
        self.assertRoundTrips(("1_000", "1_0e2", ".5_0", "1_0.5"))


def _leaves(v):
    if isinstance(v, dict):
        return [x for y in v.values() for x in _leaves(y)]
    if isinstance(v, list):
        return [x for y in v for x in _leaves(y)]
    return [v]


# R6: the text `dump` wrote at the base, written out; R1 and R3 change only the forms they name.
R6_TEXTS = (
    (".claude/edit-gates", "a: .claude/edit-gates\n"), (".hidden", "a: .hidden\n"),
    ("history/sittings", "a: history/sittings\n"), ("/p", "a: /p\n"), ("x.5", "a: x.5\n"),
    ("_5", "a: _5\n"), ("e5", "a: e5\n"), ("E5", "a: E5\n"), (".e5", "a: .e5\n"),
    ("..5", "a: ..5\n"), (".5.", "a: .5.\n"), (".5x", "a: .5x\n"), (".5e", "a: .5e\n"),
    (".5e+", "a: .5e+\n"), ("._5", "a: ._5\n"), (".5_0", "a: .5_0\n"),
    ("yes", 'a: "yes"\n'), ("on", 'a: "on"\n'), ("true", 'a: "true"\n'),
    ("needs: quoting", 'a: "needs: quoting"\n'), ("x\n", 'a: "x\\n"\n'),
    (1, "a: 1\n"), (-2, "a: -2\n"), (0.8, "a: 0.8\n"), (0.1, "a: 0.1\n"), (-0.0, "a: -0.0\n"),
    (1.5e300, "a: 1.5e+300\n"), (10 ** 20, "a: 100000000000000000000\n"),
)


class TestDumpPins(unittest.TestCase):
    def test_r2_the_writer_number_patterns_are_the_readers(self):
        from agentik_core import repo_config
        self.assertEqual(ys._INT.pattern, repo_config._INT.pattern)
        self.assertEqual(ys._FLOAT.pattern, repo_config._FLOAT.pattern)
        for spelling in SPELLINGS:
            with self.subTest(spelling=spelling):
                self.assertNotIsInstance(load("a: %s\n" % spelling)["a"], str)
                self.assertIn(spelling, ys._RESERVED)

    def test_r6_nothing_else_text_changes(self):
        obj = {"z": 1, "a": {"y": [1, "two"], "x": None, "e": {}},
               "s": "needs: quoting", "t": "true", "i": [{"path": "/p", "sha256": None}]}
        self.assertEqual(dump(obj), 'z: 1\na:\n  y: [1, two]\n  x: null\n  e: {}\n'
                                    's: "needs: quoting"\nt: "true"\ni:\n'
                                    '  - {path: /p, sha256: null}\n')
        for v, text in R6_TEXTS:
            with self.subTest(value=v):
                self.assertEqual(dump({"a": v}), text)
                got = load(text)["a"]
                self.assertTrue(_same(got, v), (v, got))
