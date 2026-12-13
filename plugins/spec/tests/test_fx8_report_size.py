"""The largest report `trace --results` reads: the page `docs/spec-proof.md` states the bound
that `cucumber.MAX_BYTES` holds, in MiB and in bytes, and a report one byte over it is refused at
exit 2 with the bound in the refusal's words, while one at the bound is not refused for its size.
Nothing is patched: the reports are written whole, a godog report padded with spaces after its
JSON value, which the reader takes. A text is split on `\\n` alone.
"""

import json
import os
import re
import unittest

from spec import cucumber
from tests.test_sb2_cucumber_results import Fixture, godog
from tests.test_s6_rows_surface import read

SAID = re.compile(r"at most (\d+) MiB \(([\d,]+) bytes\)")


def stated(text):
    """The bound the page's sentence on the report states, as (MiB, bytes)."""
    found = [SAID.search(x) for x in " ".join(text.split("\n")).split(". ")
             if "The report is the file godog" in x]
    if len(found) != 1 or found[0] is None:
        raise AssertionError("no one sentence on the report states its bound in MiB and bytes")
    return int(found[0].group(1)), int(found[0].group(2).replace(",", ""))


class ThePage(unittest.TestCase):
    def test_the_page_states_the_bound_the_code_holds(self):
        mib, size = stated(read("docs", "spec-proof.md"))
        self.assertEqual(mib * 1024 * 1024, cucumber.MAX_BYTES)
        self.assertEqual(size, cucumber.MAX_BYTES)

    def test_either_number_moved_alone_fails(self):
        text = read("docs", "spec-proof.md")
        for old, new in (("at most 32 MiB", "at most 50 MiB"), ("33,554,432", "52,428,800")):
            with self.subTest(new=new):
                self.assertIn(old, text)
                mib, size = stated(text.replace(old, new))
                self.assertFalse(mib * 1024 * 1024 == size == cucumber.MAX_BYTES)
        with self.assertRaises(AssertionError):
            stated(text.replace("at most 32 MiB (33,554,432 bytes)", "at most 50 MB"))


class TheBound(Fixture):
    def padded(self, name, size):
        """The path, relative to the repo, of a godog report of `size` bytes."""
        value = json.dumps(godog()).encode()
        self.assertLess(len(value), size)
        path = self.report(name, value)
        with open(os.path.join(self.runs, name), "ab") as handle:
            handle.write(b" " * (size - len(value)))
        self.assertEqual(os.path.getsize(os.path.join(self.runs, name)), size)
        return path

    def test_a_report_one_byte_over_the_bound_is_refused_and_one_at_it_is_read(self):
        self.fixture()
        over = self.padded("over.json", cucumber.MAX_BYTES + 1)
        said = self.refused("trace", "--results", over)
        self.assertIn("%s: larger than 33554432 bytes, the most a report may hold" % over, said)
        os.remove(os.path.join(self.runs, "over.json"))
        at = self.padded("at.json", cucumber.MAX_BYTES)
        self.assertEqual(len(cucumber.read(at)), 6)
        code, out, err = self.run_cli("trace", "--results", at)
        self.assertNotIn("larger than", out + err)
        self.assertNotEqual(code, 2, out + err)


if __name__ == "__main__":
    unittest.main()
