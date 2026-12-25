"""Row s3-config-flow-to-block: the flow values of `.claude/agentik/config.yaml` as block YAML.

`agentik_core.repo_config_block.to_block(text, path)` rewrites only the lines that hold a flow
mapping or a flow list and proves its own answer: the new text, read strictly, equals the old
text read with the reader's two options, types included. `plan(top)` and `write(plan)` read and
replace one checkout's file. Every tree here is a temp folder with made-up content.
"""
import os
import random
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
LIB = str(ROOT / "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from agentik_core import repo_config  # noqa: E402
from agentik_core.repo_config import RepoConfigError  # noqa: E402

try:
    from agentik_core import repo_config_block as block
except ImportError:  # before the module is there, each test fails on its own
    block = None

PATH = "made-up/config.yaml"

# name: (the old text, the new text); A1's shapes
SHAPES = {
    "under a section": (
        "# our settings\nsession:\n  ceilings_1m: {context: 400000, turns: 400}\n  mode: fast\n",
        "# our settings\nsession:\n  ceilings_1m:\n    context: 400000\n    turns: 400\n  mode: fast\n"),
    "at the top": (
        "session: {context: 400000, ratio: 1.5, on: true}\nrole: x\n",
        "session:\n  context: 400000\n  ratio: 1.5\n  on: true\nrole: x\n"),
    "quoted values": (
        "gate: {a: \"two words\", b: 'it''s', c: \"1\", d: \"a \\\" b\"}\n",
        "gate:\n  a: \"two words\"\n  b: 'it''s'\n  c: \"1\"\n  d: \"a \\\" b\"\n"),
    "a comma and a hash inside quotes": (
        "gate: {a: \"x, y\", b: 'p # q', c: \"}\"}\n",
        "gate:\n  a: \"x, y\"\n  b: 'p # q'\n  c: \"}\"\n"),
    "a trailing comment": (
        "relay:\n  sizes: {s: 1, m: 2}  # small, {medium}\n  n: 1  # kept\n",
        "relay:\n  sizes:  # small, {medium}\n    s: 1\n    m: 2\n  n: 1  # kept\n"),
    "a null value": (
        "gate: {a: null, b: ~, c: , d:}\n",
        "gate:\n  a: null\n  b: ~\n  c:\n  d:\n"),
    "CRLF": (
        "session:\r\n  c: {a: 1, b: 2}  # x\r\n  d: 3\r\n",
        "session:\r\n  c:  # x\r\n    a: 1\r\n    b: 2\r\n  d: 3\r\n"),
    "no final line feed": (
        "session:\n  c: {a: 1, b: 2}",
        "session:\n  c:\n    a: 1\n    b: 2"),
    "CRLF and no final line feed": (
        "session:\r\n  c: [1, 2]",
        "session:\r\n  c:\r\n    - 1\r\n    - 2"),
    "a flow list": (
        "structural: [Makefile, \"scripts/*\", 3, 'a, b']\n",
        "structural:\n  - Makefile\n  - \"scripts/*\"\n  - 3\n  - 'a, b'\n"),
    "two on neighbouring lines": (
        "session:\n  a: {x: 1}\n  b: [y, 2.0]\ngate: {z: false}\n",
        "session:\n  a:\n    x: 1\n  b:\n    - y\n    - 2.0\ngate:\n  z: false\n"),
    "odd spacing kept elsewhere": (
        "session :   {  a : 1 ,b: 2  }   \n\n\n#{x: 1}\ntiers:\n- \"{a: 1}\"\n- b   # [c]\n",
        "session :\n  a : 1\n  b: 2\n\n\n#{x: 1}\ntiers:\n- \"{a: 1}\"\n- b   # [c]\n"),
}

# (the text, the line the refusal names); A2's refusals
REFUSED = {
    "an empty mapping": ("a: 1\nsession: {}\n", 2),
    "an empty mapping with blanks": ("session: {  }  # none\n", 1),
    "an empty list": ("a: 1\n\nstructural: []\n", 3),
    "an empty one after a good one": ("a: {x: 1}\nb: []\n", 2),
    "a nested flow value": ("a: {b: {c: 1}}\n", 1),
    "an unterminated mapping": ("x: 1\na: {b: 1\n", 2),
    "an unterminated quote": ("a: {b: 'c}\n", 1),
    "a tab": ("a: 1\nb:\t{c: 1}\n", 2),
    "a duplicate key": ("a: {b: 1, b: 2}\n", 1),
    "an anchor": ("a: &x {b: 1}\n", 1),
    "a mapping in a list, which block form cannot hold": ("a: {x: 1}\nb:\n  - {c: 1}\n", 3),
    "a block mapping in a list beside a flow value": ("a: {x: 1, y: 2}\nb:\n  - c: 1\n    d: 2\n", 3),
    "a comment that opens inside a list": ("z: 0\na: [x, #y]\n", 2),
    "a list item the strict reader takes as a comment": ("z: 0\na: {b: 1}\nc: [x,#y]\n", 3),
}


def lenient(text):
    return repo_config.load(text, PATH, allow_flow=True, allow_block_list_mappings=True)[0]


def strict(text):
    return repo_config.load(text, PATH)[0]


class A1Shapes(unittest.TestCase):

    def test_each_shape_is_rewritten(self):
        for name, (old, new) in SHAPES.items():
            with self.subTest(name=name):
                self.assertEqual(block.to_block(old, PATH), new)

    def test_the_new_text_has_nothing_left_to_rewrite(self):
        for name, (_old, new) in SHAPES.items():
            with self.subTest(name=name):
                self.assertEqual(block.to_block(new, PATH), new)

    def test_a_text_with_no_flow_value_comes_back_as_it_was(self):
        for text in ("", "\n", "# only\r\n", "a: 1\nb:\n  - x\n  - \"[y]\"\n", "a: 'b'",
                     "a:\n  - b: 1\n    c: 2\n", "a: x{y}\r\n"):
            with self.subTest(text=text):
                self.assertEqual(block.to_block(text, PATH), text)

    def test_the_lines_that_change_are_named(self):
        got = block.changes(SHAPES["two on neighbouring lines"][0], PATH)
        self.assertEqual([(c.line, c.old, c.new) for c in got], [
            (2, "  a: {x: 1}", ("  a:", "    x: 1")),
            (3, "  b: [y, 2.0]", ("  b:", "    - y", "    - 2.0")),
            (4, "gate: {z: false}", ("gate:", "  z: false"))])


class A2TheProof(unittest.TestCase):

    def test_the_two_readings_are_equal_types_included(self):
        for name, (old, _new) in SHAPES.items():
            with self.subTest(name=name):
                self.assertEqual(repr(strict(block.to_block(old, PATH))), repr(lenient(old)))

    def test_a_generated_set(self):
        rng = random.Random(20261219)
        scalars = ["1", "-7", "2.0", "1.5e3", "true", "False", "null", "~", "", "plain", "two words",
                   "a/b.c", "x#y", "it's-not", "\"a, b\"", "'c # d'", "\"{\"", "'[x]'", "\"1\"",
                   "'true'", "\"\\u00e9\"", "''", "\"\"", "0012", "+3", "1_000", "a'b"]
        listed = [s for s in scalars if s and "'s" not in s and s != "a'b"]
        mapped = [s for s in scalars if "'s" not in s and s != "a'b"]
        ends = ["", "  # note", " # {a: 1}, [b]", "   "]
        rewritten = 0
        for n in range(400):
            eol = rng.choice(["\n", "\r\n"])
            lines, want = [], 0
            for i in range(rng.randint(1, 5)):
                under = rng.random() < 0.5
                if under:
                    lines.append("s%d:%s" % (i, rng.choice(["", "  # sec"])))
                pad = "  " if under else ""
                for k in range(rng.randint(1, 3) if under else 1):
                    key = "%sk%d_%d:" % (pad, i, k)
                    kind = rng.randrange(4)
                    gap = " " * rng.randint(1, 2)
                    if kind == 0:
                        body = ", ".join("f%d: %s" % (j, rng.choice(mapped))
                                         for j in range(rng.randint(1, 4)))
                        lines.append(key + gap + "{" + body + "}" + rng.choice(ends))
                        want += 1
                    elif kind == 1:
                        body = ",".join(gap[1:] + rng.choice(listed) for _ in range(rng.randint(1, 4)))
                        lines.append(key + gap + "[" + body + "]" + rng.choice(ends))
                        want += 1
                    elif kind == 2:
                        lines.append(key + gap + rng.choice(mapped) + rng.choice(ends))
                    else:
                        lines.append(key)
                        lines += [pad + "- " + rng.choice(listed) for _ in range(rng.randint(1, 3))]
                if rng.random() < 0.3:
                    lines.append(rng.choice(["", "# [a, {b}]", "   "]))
            text = eol.join(lines) + rng.choice(["", eol])
            with self.subTest(n=n, text=text):
                new = block.to_block(text, PATH)
                self.assertEqual(repr(strict(new)), repr(lenient(text)))
                self.assertEqual(len(block.changes(text, PATH)), want)
                if not want:
                    self.assertEqual(new, text)
            rewritten += want
        self.assertGreater(rewritten, 400)

    def test_what_block_form_cannot_hold_is_refused_with_its_line(self):
        for name, (text, line) in REFUSED.items():
            with self.subTest(name=name):
                with self.assertRaises(RepoConfigError) as got:
                    block.to_block(text, PATH)
                self.assertEqual((got.exception.path, got.exception.line), (PATH, line))
                self.assertTrue(got.exception.reason)

    def test_a_level_past_the_reader_s_depth_is_refused(self):
        deep = "".join("%sk%d:\n" % ("  " * i, i) for i in range(repo_config.MAX_DEPTH - 1))
        text = deep + "  " * (repo_config.MAX_DEPTH - 1) + "f: {a: 1}\n"
        self.assertEqual(lenient(text)["k0"]["k1"].keys(), {"k2"})
        with self.assertRaises(RepoConfigError) as got:
            block.to_block(text, PATH)
        self.assertEqual(got.exception.line, repo_config.MAX_DEPTH)

    def test_a_wrong_rewrite_is_caught_by_the_proof(self):
        """The proof is of the text, not of the rewriter: a rewriter that loses a type refuses."""
        with mock.patch.object(block, "_items", lambda body: (["a: 1.0"], len(body))):
            with self.assertRaises(RepoConfigError) as got:
                block.to_block("x: 0\ns: {a: 1}\n", PATH)
        self.assertEqual(got.exception.line, 2)


class Tree(unittest.TestCase):

    TEXT = "# ours\nsession:\n  c: {a: 1, b: x}\n"
    NEW = "# ours\nsession:\n  c:\n    a: 1\n    b: x\n"

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="config-block-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.top = os.path.join(self.tmp, "top")
        self.folder = os.path.join(self.top, ".claude", "agentik")
        os.makedirs(self.folder)
        self.file = os.path.join(self.folder, "config.yaml")

    def put(self, text, path=None):
        with open(path or self.file, "wb") as fh:
            fh.write(text.encode("utf-8") if isinstance(text, str) else text)

    def get(self, path=None):
        with open(path or self.file, "rb") as fh:
            return fh.read().decode("utf-8")

    def stats(self, path=None):
        s = os.lstat(path or self.file)
        return s.st_ino, s.st_mode, s.st_size, s.st_mtime_ns, s.st_ctime_ns

    def only(self, *names):
        self.assertEqual(sorted(os.listdir(self.folder)), sorted(names or ("config.yaml",)))


class A2NothingWritten(Tree):

    def test_a_refusal_leaves_the_bytes_and_the_times(self):
        for name, (text, line) in REFUSED.items():
            with self.subTest(name=name):
                self.put(text)
                was = self.stats()
                with self.assertRaises(RepoConfigError) as got:
                    block.plan(self.top)
                self.assertEqual((got.exception.path, got.exception.line), (self.file, line))
                self.assertEqual((self.get(), self.stats()), (text, was))
                self.only()

    def test_bytes_that_are_not_utf8_are_refused_with_their_line(self):
        self.put(b"a: 1\nb: {c: \xff}\n")
        with self.assertRaises(RepoConfigError) as got:
            block.plan(self.top)
        self.assertEqual(got.exception.line, 2)


class A3TheWrite(Tree):

    def test_the_file_is_replaced_and_its_mode_kept(self):
        for mode in (0o600, 0o644, 0o640, 0o664):
            with self.subTest(mode=oct(mode)):
                self.put(self.TEXT)
                os.chmod(self.file, mode)
                p = block.plan(self.top)
                self.assertEqual((p.path, [c.line for c in p.changes]), (self.file, [3]))
                self.assertEqual(self.get(), self.TEXT)  # the plan writes nothing
                block.write(p)
                self.assertEqual(self.get(), self.NEW)
                self.assertEqual(stat.S_IMODE(os.lstat(self.file).st_mode), mode)
                self.only()

    def test_nothing_to_rewrite(self):
        self.assertIsNone(block.plan(self.top))  # no file
        self.put(self.NEW)
        was = self.stats()
        p = block.plan(self.top)
        self.assertEqual(p.changes, ())
        block.write(p)
        self.assertEqual(self.stats(), was)

    def refused(self, why):
        with self.assertRaises(RepoConfigError) as got:
            block.plan(self.top)
        self.assertEqual(got.exception.path, self.file)
        self.assertIn(why, got.exception.reason)

    def test_a_link_is_refused(self):
        other = os.path.join(self.top, "other.yaml")
        self.put(self.TEXT, other)
        os.symlink(other, self.file)
        self.refused("link")
        self.assertEqual(self.get(other), self.TEXT)
        self.assertTrue(os.path.islink(self.file))

    def test_a_linked_folder_above_it_is_refused(self):
        os.rename(os.path.join(self.top, ".claude"), os.path.join(self.top, "real"))
        os.symlink("real", os.path.join(self.top, ".claude"))
        self.put(self.TEXT)
        self.refused("link")
        self.assertEqual(self.get(), self.TEXT)

    def test_a_link_out_of_the_top_is_refused(self):
        other = os.path.join(self.tmp, "other.yaml")
        self.put(self.TEXT, other)
        os.symlink(other, self.file)
        self.refused("leaves the top")
        self.assertEqual(self.get(other), self.TEXT)

    def test_a_folder_and_a_fifo_are_refused(self):
        os.mkdir(self.file)
        self.refused("not a regular file")
        os.rmdir(self.file)
        os.mkfifo(self.file)
        self.refused("not a regular file")  # and the read never blocks
        self.only()

    def changed(self, change):
        self.put(self.TEXT)
        p = block.plan(self.top)
        change()
        kept = None if not os.path.isfile(self.file) else self.get()
        with self.assertRaises(RepoConfigError) as got:
            block.write(p)
        self.assertIn("changed", got.exception.reason)
        self.assertEqual(None if not os.path.isfile(self.file) else self.get(), kept)
        self.assertEqual([n for n in os.listdir(self.folder) if n != "config.yaml"], [])

    def test_a_file_changed_between_the_read_and_the_write_is_refused(self):
        def replaced():
            other = os.path.join(self.top, "new")
            self.put(self.TEXT, other)  # the same bytes in another file
            os.replace(other, self.file)

        def linked():
            other = os.path.join(self.top, "kept")
            os.rename(self.file, other)
            os.symlink(other, self.file)

        for name, change in (("bytes", lambda: self.put(self.TEXT + "x: 1\n")),
                             ("same size", lambda: self.put(self.TEXT.replace("x", "y"))),
                             ("replaced", replaced), ("removed", lambda: os.unlink(self.file)),
                             ("linked", linked)):
            with self.subTest(name=name):
                self.changed(change)
                if os.path.lexists(self.file):
                    os.unlink(self.file)

    def test_a_change_while_the_new_file_is_written_is_refused(self):
        self.put(self.TEXT)
        p = block.plan(self.top)
        real = os.fsync

        def late(fd):
            real(fd)
            self.put(self.TEXT + "late: 1\n")

        with mock.patch.object(block.os, "fsync", late):
            with self.assertRaises(RepoConfigError):
                block.write(p)
        self.assertEqual(self.get(), self.TEXT + "late: 1\n")
        self.only()

    @unittest.skipIf(os.geteuid() == 0, "root writes in any folder")
    def test_a_folder_with_no_write_mode(self):
        self.put(self.TEXT)
        p = block.plan(self.top)
        os.chmod(self.folder, 0o555)
        try:
            with self.assertRaises(OSError):
                block.write(p)
        finally:
            os.chmod(self.folder, 0o755)
        self.assertEqual(self.get(), self.TEXT)
        self.only()

    def test_no_temporary_file_is_left_after_a_failure(self):
        self.put(self.TEXT)
        for name, fault in (("replace", OSError(28, "no space")), ("fsync", OSError(5, "io")),
                            ("fchmod", KeyboardInterrupt())):
            with self.subTest(name=name):
                p = block.plan(self.top)
                with mock.patch.object(block.os, name, side_effect=fault):
                    with self.assertRaises(type(fault)):
                        block.write(p)
                self.assertEqual(self.get(), self.TEXT)
                self.only()


if __name__ == "__main__":
    unittest.main()
