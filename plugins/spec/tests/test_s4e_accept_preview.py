"""Packet s4e-accept-check, `--preview`: `accept --preview` prints the allocation's line for
the store as the batch would leave it, and no file's bytes, inode or modification time changes.

Every run of the tool is a child process in a temp home, inside a git checkout the test makes
under its temp folder, with the user's git configuration switched off.
"""

import os

from tests.test_s4e_accept_check import REWORD_2, Accepting, said


class ThePreview(Accepting):
    def stats(self):
        """Every folder and file under the checkout, `.git` included: its bytes, inode and
        modification time."""
        found = {}
        for folder, dirs, names in os.walk(self.repo):
            for name in dirs + names:
                path = os.path.join(folder, name)
                st = os.lstat(path)
                data = None
                if os.path.isfile(path) and not os.path.islink(path):
                    with open(path, "rb") as fh:
                        data = fh.read()
                found[path] = (data, st.st_ino, st.st_mtime_ns)
        return found

    def previewed(self, *argv, code=0):
        """`accept argv --preview`: its line, the checkout as it was."""
        before = self.stats()
        line = self.accept(*(argv + ("--preview",)), code=code)
        self.assertEqual(self.stats(), before)
        return line

    def test_the_preview_prints_the_line_the_accept_then_prints(self):
        self.allocated()
        two = self.record(REWORD_2)
        want = said("suspect by this batch: desk R1.1; 0 owed")
        self.assertEqual(self.previewed(two), want)
        self.assertEqual(self.taken(two), want)

    def test_a_record_that_adds_alone_and_a_cut(self):
        self.allocated()
        self.write(os.path.join(self.req, "annex.md"), self.read(self.live).replace(
            b"key: desk\n", b"key: annex\n", 1))
        p = self.run_tool("intake", "requirements/annex.md")
        self.assertEqual(p.returncode, 0, p.stderr)
        two = self.record(REWORD_2 + "- 2.2 The desk MUST keep each loan.\n")
        self.assertEqual(self.previewed(two, "--except", two + ".1"),
                         said("no id made suspect; 26 owed"))
        self.assertEqual(self.previewed(two), said("suspect by this batch: desk R1.1; 26 owed"))

    def test_a_log_its_reader_refuses_and_a_refused_batch(self):
        self.allocated()
        two = self.record(REWORD_2)
        with open(self.alog, "ab") as fh:
            fh.write(b"[1]\n")
        code, _out, err = self.check()
        self.assertEqual(code, 2, err)
        self.assertEqual(self.previewed(two),
                         said("not checked: " + err[len("allocation: "):-1]))
        self.assertIsNone(self.previewed("9", code=1))
