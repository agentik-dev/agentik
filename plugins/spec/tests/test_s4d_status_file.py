"""Packet s4d-status, item 4: `STATUS.md` (R6). `status <key>` prints the file's bytes and
`status <key> --write` writes them, whole or not at all, and only where they differ; each folder
of `tests/fixtures/requirements/states/` gives its `STATUS.md` byte for byte.

Every run is a child process in a temp git checkout with a temp home and the user's git
configuration switched off; the text of a hostile record is built in this process, which reads
the fixtures and writes nothing.
"""

import json
import os
import re
import shutil
import stat
import subprocess
import sys

from spec import states, status
from tests import states_fixture
from tests.test_s2_intake import ROOT
from tests.test_s4d_status_json import KEY, Status, with_lists
from tests._timing import scaled

NAME = "STATUS.md"
HEADS = ("## States", "## Open questions", "## Open proposals", "## Closed proposals",
         "## Removed", "## Not read")
# the part of status.json each section is built from
FROM = {"## States": "ids", "## Open questions": "questions", "## Open proposals": "proposals",
        "## Closed proposals": "closed", "## Removed": "removed"}
CUT = ("import os, sys\nfrom spec import status\n"
       "def cut(a, b):\n    raise KeyboardInterrupt\n"
       "os.replace = cut\n"
       "sys.exit(status.main(sys.argv[1:], sys.stdout, sys.stderr))\n")
# the second temp file of a run cannot be made
NO_SECOND_TEMP = ("import errno, os, sys\nfrom spec import fs, status\n"
                  "made, real = [], fs.create_temp\n"
                  "def temp(folder, name):\n"
                  "    made.append(folder)\n"
                  "    if len(made) == 2:\n"
                  "        raise OSError(errno.ENOSPC, 'No space left on device')\n"
                  "    return real(folder, name)\n"
                  "fs.create_temp = temp\n"
                  "sys.exit(status.main(sys.argv[1:], sys.stdout, sys.stderr))\n")


def fixture(name):
    with open(os.path.join(states_fixture.TOP, name, NAME), "rb") as fh:
        return fh.read()


def cells(line):
    """The number of cells of a table line: its `|` that no backslash escapes, less one."""
    return re.sub(r"\\.", "", line).count("|") - 1


class File(Status):
    def path(self, key=KEY):
        return os.path.join(self.req, key, NAME)

    def write_run(self, code, *argv):
        p = self.run_tool("status", "--write", *argv)
        self.assertEqual(p.returncode, code, p.stderr)
        return p

    def stamp(self, path):
        st = os.stat(path)
        return self.read(path), st.st_ino, st.st_mtime_ns


class Line5(File):
    """Packet line 5: each folder's `STATUS.md`, printed and written; a second run writes
    nothing."""

    def test_each_folder_gives_its_file_printed_and_written(self):
        for name in sorted(states_fixture.CASES):
            with self.subTest(name=name):
                if os.path.isdir(self.req):
                    shutil.rmtree(self.req)
                lists = with_lists(self.load(name))
                self.assertEqual(self.status(KEY, *lists), fixture(name))
                if name == "unread":
                    continue
                p = self.write_run(0, KEY, *lists)
                self.assertEqual(p.stdout, b"status: wrote requirements/bakery/STATUS.md\n")
                self.assertEqual(self.read(self.path()), fixture(name))
                before = self.stamp(self.path())
                p = self.write_run(0, KEY, *lists)
                self.assertEqual(p.stdout,
                                 b"status: requirements/bakery/STATUS.md is current\n")
                self.assertEqual(self.stamp(self.path()), before)
                self.assertEqual([n for n in os.listdir(os.path.join(self.req, KEY))
                                  if n.endswith(".tmp")], [])

    def test_an_older_file_is_replaced_whole(self):
        lists = with_lists(self.load("order"))
        self.write(self.path(), b"an older page\n")
        self.write_run(0, KEY, *lists)
        self.assertEqual(self.read(self.path()), fixture("order"))
        self.assertNotIn(".tmp", "".join(os.listdir(os.path.join(self.req, KEY))))

    def test_each_section_is_left_out_where_empty(self):
        for name in sorted(states_fixture.CASES):
            with self.subTest(name=name):
                text = fixture(name).decode("utf-8")
                with open(os.path.join(states_fixture.TOP, name, "status.json"), "rb") as fh:
                    obj = json.loads(fh.read())
                one = obj["keys"][0]
                heads = [x for x in text.split("\n") if x.startswith("## ")]
                want = [h for h in HEADS if (one[FROM[h]] if h in FROM else obj["unread"])]
                self.assertEqual(heads, want)
                self.assertTrue(text.startswith("<!-- agentik.spec-status/1: generated"))
                self.assertIn("\n# bakery: The cake orders, revision %d\n\n" % one["revision"],
                              text)
                self.assertIn("\n" + ", ".join("%s %d" % (s, one["counts"][s])
                                               for s in states.STATES) + "\n", text)

    def test_the_file_ends_in_one_newline_and_holds_no_date_and_no_path(self):
        for name in sorted(states_fixture.CASES):
            with self.subTest(name=name):
                text = fixture(name).decode("utf-8")
                self.assertTrue(text.endswith("\n") and not text.endswith("\n\n"))
                self.assertIsNone(re.search(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text))
                self.assertIsNone(re.search(r"(^|[\s(])(/|~/)[A-Za-z]", text, re.M))


class Refusals(File):
    """`--write` writes every key or none, and refuses in one line."""

    def refused_write(self, argv, words):
        before = self.snapshot()
        p = self.run_tool("status", *argv)
        line = p.stderr.decode("utf-8")
        self.assertEqual((p.returncode, p.stdout, line.count("\n")), (2, b"", 1), line)
        self.assertTrue(line.startswith("status: "), line)
        self.assertIn(words, line)
        self.assertEqual(self.snapshot(), before)
        return line

    def test_a_repo_with_no_list_is_exit_2_and_no_file(self):
        lists = with_lists(self.load("unread"))
        said = self.refused_write([KEY, "--write"] + lists, "the repo `till-app`")
        self.assertEqual(said, "status: key `bakery`: a line in force names the repo "
                               "`till-app`, and no list of it is given; give it with "
                               "--statements\n")
        self.assertFalse(os.path.lexists(self.path()))
        self.write(self.path(), b"the old file\n")
        self.refused_write([KEY, "--write"] + lists, "the repo `till-app`")
        self.assertEqual(self.read(self.path()), b"the old file\n")

    def test_a_link_out_of_requirements_or_a_folder(self):
        lists = with_lists(self.load("proven"))
        outside = self.write(os.path.join(self.tmp, "outside.md"), b"elsewhere\n")
        os.symlink(outside, self.path())
        self.refused_write([KEY, "--write"] + lists, "requirements/bakery/STATUS.md is a link")
        self.assertEqual(self.read(outside), b"elsewhere\n")
        os.unlink(self.path())
        os.makedirs(self.path())
        self.refused_write([KEY, "--write"] + lists,
                           "requirements/bakery/STATUS.md is not a file")

    def test_a_folder_that_cannot_be_written(self):
        lists = with_lists(self.load("proven"))
        folder = os.path.join(self.req, KEY)
        os.chmod(folder, 0o555)
        self.addCleanup(os.chmod, folder, 0o755)
        self.refused_write([KEY, "--write"] + lists, "its folder cannot be written")

    def test_a_write_cut_before_the_rename_leaves_the_old_file(self):
        lists = with_lists(self.load("order"))
        self.write(self.path(), b"the old file\n")
        p = subprocess.run([sys.executable, "-c", CUT, KEY, "--write"] + lists, cwd=self.repo,
                           env=dict(self.env, PYTHONDONTWRITEBYTECODE="1",
                                    PYTHONPATH=os.path.join(ROOT, "plugin", "lib")),
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=scaled(60))
        self.assertNotEqual(p.returncode, 0)
        self.assertIn(b"KeyboardInterrupt", p.stderr)
        self.assertEqual(self.read(self.path()), b"the old file\n")
        self.assertEqual(sorted(os.listdir(os.path.join(self.req, KEY))),
                         sorted([n for n in os.listdir(os.path.join(states_fixture.TOP, "order"))
                                 if n in states_fixture.LOGS or n[:-3].isdigit()] + [NAME]))

    def test_several_keys_in_one_run_and_a_refusal_for_one_writes_none(self):
        lists = with_lists(self.load("proven") + self.desk())
        p = self.write_run(0, *lists)
        self.assertEqual(p.stdout, b"status: wrote requirements/bakery/STATUS.md\n"
                                   b"status: wrote requirements/loans/STATUS.md\n")
        self.assertEqual(self.read(self.path()), fixture("proven"))
        shutil.rmtree(self.req)
        lists = with_lists(self.load("unread") + self.desk())
        self.refused_write(["--write"] + lists, "the repo `till-app`")
        self.assertFalse(os.path.lexists(self.path("loans")))

    def two_old_files(self):
        """The keys `bakery` and `loans`, each with an old `STATUS.md`; the lists' words."""
        lists = with_lists(self.load("proven") + self.desk())
        for key in (KEY, "loans"):
            self.write(self.path(key), b"the old file\n")
        return lists

    def test_a_second_key_whose_file_is_immutable_writes_neither(self):
        lists = self.two_old_files()
        path = self.path("loans")
        try:
            os.chflags(path, stat.UF_IMMUTABLE)
        except (AttributeError, OSError) as exc:
            self.skipTest("the immutable flag cannot be set here: %s" % exc)
        self.addCleanup(os.chflags, path, 0)
        said = self.refused_write(["--write"] + lists, "requirements/loans/STATUS.md")
        self.assertEqual(said, "status: cannot write requirements/loans/STATUS.md: it is "
                               "flagged immutable or append-only\n")
        self.assertEqual(self.read(self.path()), b"the old file\n")

    def test_a_temp_file_that_cannot_be_made_for_the_second_key_writes_neither(self):
        lists = self.two_old_files()
        before = self.snapshot()
        p = subprocess.run([sys.executable, "-c", NO_SECOND_TEMP, "--write"] + lists,
                           cwd=self.repo,
                           env=dict(self.env, PYTHONDONTWRITEBYTECODE="1",
                                    PYTHONPATH=os.path.join(ROOT, "plugin", "lib")),
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=scaled(60))
        self.assertEqual((p.returncode, p.stdout, p.stderr),
                         (2, b"", b"status: cannot write requirements/loans/STATUS.md "
                                  b"(No space left on device)\n"))
        self.assertEqual(self.snapshot(), before)


class Harmless(File):
    """A reason, an answer or a title with `|`, a backquote or a line of `## ` keeps the table
    and the sections whole."""

    HOSTILE = ("one | two `three\n## Not a section\r\nfour \\| five <!-- six"
               "\u2028## Forged\u2029| id | x |\x85seven\x0beight\x0cnine\x1cten\x1d"
               "eleven\x1e## Forged too")

    def test_hostile_text_keeps_the_table_and_the_sections(self):
        found = states.states_of(*states_fixture.read("order"))
        p = found.proposals[0]
        hostile = p._replace(record=dict(p.record, reason=self.HOSTILE, proposed=self.HOSTILE,
                                         **{"from": self.HOSTILE}))
        closed = p._replace(close={"closed": "answered", "revision": 2, "as": self.HOSTILE,
                                   "text": self.HOSTILE})
        ids = [s._replace(state="deferred", reason={"deferred": self.HOSTILE})
               if s.id == "R2.1" else s for s in found.ids]
        found = found._replace(proposals=[hostile] + found.proposals[1:], closed=[closed],
                               ids=ids, unread={self.HOSTILE})
        text = status.file_text(KEY, self.HOSTILE, found, {})
        lines = text.splitlines()
        self.assertEqual(lines, text.split("\n")[:-1])
        self.assertEqual([x for x in lines if x.startswith("## ")],
                         ["## States", "## Open questions", "## Open proposals",
                          "## Closed proposals", "## Removed", "## Not read"])
        self.assertTrue(text.endswith("\n") and not text.endswith("\n\n"))
        self.assertNotIn("\r", text)
        self.assertNotIn("<!", text[1:])
        width = 0
        for line in lines:
            if line.startswith("|"):
                if line.startswith("| id |") or line.startswith("| proposal |") \
                        or line.startswith("| question |") or line.startswith("| repo |"):
                    width = cells(line)
                self.assertEqual(cells(line), width, line)
        self.assertIn("one \\| two \\`three ## Not a section  four \\\\\\| five &lt;!-- six",
                      text)
        self.assertEqual(status.cell("a|b"), "a\\|b")
