"""The strict subset: an accepted corpus with its values, a refused corpus with its reason."""

import sys
import unittest
from pathlib import Path

try:
    import pytest
except ImportError:  # pragma: no cover - bare stdlib unittest interpreters (3.9 / 3.15)
    pytest = None

_SESSION_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_SESSION_ROOT / "plugin" / "lib"), str(_SESSION_ROOT / "plugin" / "lib" / "_vendor")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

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
        for s in ("x\n", "\n", "x\r\n", ".claude/edit-gates\n"):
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
