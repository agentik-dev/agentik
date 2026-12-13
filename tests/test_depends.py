"""Tests of depends.tsv: the table of which component depends on which, held to components.tsv."""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import importlock  # noqa: E402

COMPONENTS = "# name\tprefix\tsource\na\tpackages/a\tsrc-a\nb\tplugins/b\tsrc-b\nc\tplugins/c\tsrc-c\n"


class RealTableTest(unittest.TestCase):
    """This repo's own depends.tsv: one row per component, no unknown name, no cycle."""

    def test_the_table_holds_to_components_tsv(self):
        table = importlock.read_depends(ROOT)
        names = [c[0] for c in importlock.components(ROOT)]
        self.assertEqual(list(table), names)

    def test_the_first_content(self):
        table = importlock.read_depends(ROOT)
        self.assertEqual(table["commons"], ())
        self.assertEqual(table["runner"], ("commons",))
        self.assertEqual(table["session"], ("commons", "runner"))
        self.assertEqual(table["relay"], ("commons", "runner"))
        for name in ("decisions", "spec", "agents", "consult", "observer", "harness", "respeak"):
            self.assertEqual(table[name], ("commons",), name)
        self.assertEqual(table["site"], ("commons", "respeak"))


class TableFaultTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "components.tsv").write_text(COMPONENTS)

    def tearDown(self):
        self._tmp.cleanup()

    def table(self, text):
        (self.root / "depends.tsv").write_text("# name\tdepends on\n" + text)
        return importlock.read_depends(self.root)

    def assertFault(self, text, word):
        with self.assertRaises(ValueError) as cm:
            self.table(text)
        self.assertIn(word, str(cm.exception))

    def test_a_sound_table(self):
        self.assertEqual(self.table("a\nb\ta\nc\ta,b\n"),
                         {"a": (), "b": ("a",), "c": ("a", "b")})

    def test_rows_are_given_in_components_order(self):
        self.assertEqual(list(self.table("c\tb\nb\ta\na\t\n")), ["a", "b", "c"])

    def test_an_unknown_name_is_red(self):
        self.assertFault("a\nb\ta\nc\tzz\n", "zz")
        self.assertFault("a\nb\nc\nzz\ta\n", "zz")

    def test_a_cycle_is_red(self):
        self.assertFault("a\tc\nb\ta\nc\tb\n", "cycle")
        self.assertFault("a\ta\nb\nc\n", "cycle")

    def test_a_missing_row_is_red(self):
        self.assertFault("a\nb\ta\n", "c")

    def test_a_name_twice_is_red(self):
        self.assertFault("a\nb\ta\nc\nb\n", "twice")

    def test_a_missing_table_is_red(self):
        with self.assertRaises(ValueError):
            importlock.read_depends(self.root)


if __name__ == "__main__":
    unittest.main()
