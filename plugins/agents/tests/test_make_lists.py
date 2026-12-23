#!/usr/bin/python3
"""s3-test-suite-audit: each test file of this folder is in a list `make test` runs.

Run as `python3 tests/test_make_lists.py`. The Makefile names each file by hand, so a file added
with no row there is run by no check: two were, 13 tests. This reads the Makefile's text and
starts no `make`. A file left out on purpose is named below with its reason.
"""
import os
import re
import sys
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
MAKEFILE = os.path.join(os.path.dirname(HERE), "Makefile")
HALVES = ("TESTS_A", "TESTS_B")
FLOOR = "FLOOR_TESTS"

OWN_LOOP = "the recipe runs it before the halves, in a loop of its own"
STARTS_FLOOR = "it starts the tools under /usr/bin/python3, the floor, in the first pass"
SHEBANG = "it starts scripts whose `env python3` is the same one in either pass"
NO_HALF = {"tests/test-route.py": OWN_LOOP, "tests/test-status.py": OWN_LOOP}
NO_FLOOR = {
    "tests/test-status.py": "the recipe runs it on the floor after both passes, in a loop of its own",
    "tests/test-bare-machine.py": STARTS_FLOOR,
    "tests/test_ag1_old_names.py": STARTS_FLOOR,
    "tests/test_ux12_verbs.py": STARTS_FLOOR,
    "tests/test-hygiene.py": SHEBANG,
    "tests/test-descriptions.py": SHEBANG,
}


def listed(text, name):
    """The words of the Makefile's `name := ...`, its continued lines joined; one such line only."""
    found = re.findall(r"^%s\s*:=(.*)$" % re.escape(name), text.replace("\\\n", " "), re.M)
    if len(found) != 1:
        raise ValueError("%s: %d assignments in the Makefile" % (name, len(found)))
    return found[0].split()


def loops(text):
    """The files the recipe's own loops name: `for t in tests/... ; do`."""
    return {w for words in re.findall(r"\bfor t in (tests/[^;$]*);", text) for w in words.split()}


def problems(text, files, no_half=NO_HALF, no_floor=NO_FLOOR):
    """One line for each file that `make test` would not run as it should, sorted."""
    a, b = (listed(text, name) for name in HALVES)
    floor, out = listed(text, FLOOR), []
    for f in sorted(files):
        if f in a and f in b:
            out.append("%s: in both halves" % f)
        if (f in a or f in b) == (f in no_half):
            out.append("%s: %s" % (f, "in a half, and named here as left out" if f in no_half
                                   else "in neither half"))
        if (f in floor) == (f in no_floor):
            out.append("%s: %s" % (f, "in the floor's list, and named here as left out" if f in no_floor
                                   else "not in the floor's list"))
    for name, words in zip(HALVES + (FLOOR,), (a, b, floor)):
        out += ["%s: in %s, and no such file" % (w, name) for w in words if w not in files]
    out += ["%s: named here as left out, and no such file" % f
            for f in sorted(set(no_half) | set(no_floor)) if f not in files]
    out += ["%s: in no loop of the recipe" % f for f in sorted(no_half) if f not in loops(text)]
    return out


class MakeListsTest(unittest.TestCase):
    def test_every_test_file_is_in_a_half_and_in_the_floors_list(self):
        with open(MAKEFILE, encoding="utf-8") as fh:
            text = fh.read()
        files = {"tests/" + n for n in os.listdir(HERE) if n.startswith("test") and n.endswith(".py")}
        self.assertIn("tests/test_make_lists.py", files)
        self.assertEqual(problems(text, files), [])


class ProblemsTest(unittest.TestCase):
    """The reading itself, on a made-up Makefile."""
    FILES = {"tests/test-own.py", "tests/test_a.py", "tests/test_b.py"}

    def read(self, a="tests/test_a.py", b="tests/test_b.py", floor="tests/test_a.py \\\n  tests/test_b.py",
             files=FILES, loop="tests/test-own.py"):
        text = ("TESTS_A := %s\nTESTS_B := %s\nFLOOR_TESTS := %s\ntest:\n\tfor t in %s; do \\\n"
                % (a, b, floor, loop))
        own = {"tests/test-own.py": "made up"}
        return problems(text, files, own, own)

    def test_a_good_makefile_has_none(self):
        self.assertEqual(self.read(), [])

    def test_in_neither_half(self):
        self.assertEqual(self.read(b=""), ["tests/test_b.py: in neither half"])

    def test_in_both_halves(self):
        self.assertEqual(self.read(a="tests/test_a.py tests/test_b.py"), ["tests/test_b.py: in both halves"])

    def test_not_in_the_floors_list(self):
        self.assertEqual(self.read(floor="tests/test_a.py"), ["tests/test_b.py: not in the floor's list"])

    def test_a_listed_file_that_is_not_there(self):
        gone = " tests/test_gone.py"
        self.assertEqual(self.read(a="tests/test_a.py" + gone),
                         ["tests/test_gone.py: in TESTS_A, and no such file"])
        self.assertEqual(self.read(b="tests/test_b.py" + gone),
                         ["tests/test_gone.py: in TESTS_B, and no such file"])
        self.assertEqual(self.read(floor="tests/test_a.py tests/test_b.py" + gone),
                         ["tests/test_gone.py: in FLOOR_TESTS, and no such file"])

    def test_an_exception_that_no_longer_holds(self):
        own = "tests/test-own.py"
        self.assertEqual(self.read(a="tests/test_a.py " + own),
                         [own + ": in a half, and named here as left out"])
        self.assertEqual(self.read(floor="tests/test_a.py tests/test_b.py " + own),
                         [own + ": in the floor's list, and named here as left out"])
        self.assertEqual(self.read(loop="tests/test-rig.sh"), [own + ": in no loop of the recipe"])
        self.assertEqual(self.read(files=self.FILES - {own}),
                         [own + ": named here as left out, and no such file"])

    def test_a_list_that_cannot_be_found_is_no_empty_list(self):
        with self.assertRaises(ValueError):
            problems("TESTS_A := x\n", set())


if __name__ == "__main__":
    unittest.main()
