#!/usr/bin/python3
"""Fill row tw33-write-routes: the commit screen's routes and names.

n271, `unions()` reads an attributes line as git reads it: a line with a name git refuses (a
trailing `# note` among them) sets nothing, and no line git reads as `merge=union` passes;
n272, where `check-attr --source` fails (a git before 2.40, which the tests stand in for), the
base's attributes are read from a temporary index of it, so only a route the base does not set
is refused; n298, a changed `HEAD` whose base blob is over `SIZE_CAP` is refused unread;
n323, a configuration key prints a bidirectional control or an invisible space escaped, as
`run.shown` prints it, and its route is still matched. Review 1: a NUL byte ends an attributes
line (B1), a quoted pattern may be followed directly by a setting (B2), a macro git reads as
`merge=union` in a changed attributes file is refused (B3), and the capped read's timer never
outlives an interrupt (notes 1 and 2).

Run as `python3 tests/test_tw33_write_routes.py [Class]`. Every repo a throwaway in a temp
folder, every key made up; no turn and no check runs. Stdlib, 3.9.
"""
import hashlib
import os
import sys
import threading
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "plugin", "lib"))
sys.path.insert(0, HERE)
from _timing import scaled  # noqa: E402
import test_tw14_screen as S  # noqa: E402  (its throwaway repo and worktree)
from apilane import run as RUN  # noqa: E402
from apilane import trial as T  # noqa: E402

W = S.W


def old_git(fail=None):
    """`git` as a git before 2.40 runs it: `check-attr --source` is an unknown option; `fail`,
    a further command that fails."""
    real = W.git

    def git(path, *args, **kw):
        if args[:1] == ("check-attr",) and "--source" in args:
            return 129, b"", "error: unknown option `source'"
        if args[:1] == (fail,):
            return 128, b"", "fatal: not a tree object"
        return real(path, *args, **kw)
    return mock.patch.object(W, "git", git)


# -- n271: an attributes line as git reads it ------------------------------------------------------

class UnionLineTest(S.Screen):
    def git_union(self, probe):
        out = self.git("check-attr", "merge", "--", probe, cwd=self.tree)
        return out.endswith(": merge: union")

    def check(self, text, probe, want):
        self.put(".gitattributes", text, "wb" if isinstance(text, bytes) else "w")
        self.assertEqual(self.git_union(probe), want, ("git", text))
        self.assertEqual(W.unions(self.tree, [".gitattributes"]),
                         [".gitattributes"] if want else [], text)

    def test_n271_a_trailing_comment_sets_nothing_as_git_reads_it(self):
        self.check("*.txt merge=union # joined by hand\n", "n.txt", False)
        self.check("*.txt merge=union #\n", "n.txt", False)
        self.check("*.txt -text merge=union\t# x\n", "n.txt", False)

    def test_n271_every_line_git_reads_as_union_is_still_refused(self):
        for text, probe in (("*.txt merge=union\n", "n.txt"),
                            ("*.txt -text merge=union  \n", "n.txt"),
                            ("  *.txt\tmerge=union\r\n", "n.txt"),
                            ("*.txt\rmerge=union\n", "n.txt"),
                            ("a#b merge=union\n", "a#b"),
                            ("\x0b# merge=union\n", "\x0b#"),
                            ('"a b.txt" merge=union\n', "a b.txt"),
                            ("*.txt x=y\x0b# merge=union\n", "n.txt")):
            self.check(text, probe, True)

    def test_n271_comments_and_other_values_stay_unset(self):
        self.check("# *.txt merge=union\n", "n.txt", False)
        self.check("   # *.txt merge=union\n", "n.txt", False)
        self.check("*.txt merge=union#x\n", "n.txt", False)
        self.check("*.txt merge=unions\n", "n.txt", False)

    def test_b1_a_nul_byte_ends_the_line_as_git_reads_it(self):
        for text in (b"*.txt merge=union\0\n", b"*.txt merge=union\0x\n",
                     b"*.txt merge=union\0# note\n"):
            self.check(text, "n.txt", True)
        self.check(b"*.txt\0 merge=union\n", "n.txt", False)

    def test_b2_a_quoted_pattern_then_a_setting_is_read_as_git_reads_it(self):
        for text, probe in (('"n.txt"merge=union\n', "n.txt"),
                            ('"n.txt"-text merge=union\n', "n.txt"),
                            ('"n\\101.txt"merge=union\n', "nA.txt"),
                            ('"n\\".txt"merge=union\n', 'n".txt'),
                            ('"n.txt merge=union\n', '"n.txt'),
                            (b'\xef\xbb\xbf"n.txt"merge=union\n', "n.txt")):
            self.check(text, probe, True)
        self.check('"n.txt" merge=union # c\n', "n.txt", False)
        self.check('"n.txt"merge=unions\n', "n.txt", False)


# -- tw33 review 1 B3: a macro git reads as `merge=union`, used by a changed attributes file -------

class MacroUnionTest(S.Screen):
    base_files = {"m.py": "x = 1\n", "n.txt": "n\n",
                  ".gitattributes": "[attr]u merge=union\n[attr]text merge=union\n"}

    def refused(self, text, probe="sub/x.txt"):
        self.put("sub/.gitattributes", text)
        self.put(probe, "x\n")
        self.assertTrue(self.git("check-attr", "merge", "--", probe, cwd=self.tree)
                        .endswith(": merge: union"), text)
        rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:gated", ["sub/.gitattributes"]),
                         rec)

    def test_b3_a_macro_the_base_defines_is_refused(self):
        self.refused("* u\n")

    def test_b3_a_known_name_the_base_redefines_as_a_macro_is_refused(self):
        self.refused("*.txt text\n")

    def test_b3_a_line_that_sets_no_union_still_commits(self):
        self.put("sub/.gitattributes", "*.md diff\n")
        self.put("sub/x.md", "x\n")
        rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]), ("ok", []), rec)

    def test_b3_a_check_attr_that_fails_refuses(self):
        self.put("sub/.gitattributes", "*.md diff\n")
        self.put("sub/x.md", "x\n")
        real = W.git

        def git(path, *args, **kw):
            if args[:1] == ("check-attr",) and "merge" in args:
                return 128, b"", "fatal: no"
            return real(path, *args, **kw)
        with mock.patch.object(W, "git", git):
            self.assertEqual(W.unions(self.tree, ["sub/.gitattributes", "sub/x.md"], self.base),
                             ["sub/.gitattributes"])


class MacroElsewhereTest(S.Screen):
    base_files = {"m.py": "x = 1\n", "n.txt": "n\n",
                  ".gitattributes": "n.txt merge=union\n[attr]v -diff\n"}

    def test_b3_a_macro_in_info_attributes_is_refused(self):
        info = self.git("rev-parse", "--git-common-dir", cwd=self.tree)
        S.put(os.path.join(self.tree, info, "info", "attributes"), "[attr]text merge=union\n")
        self.put("sub/.gitattributes", "* text\n")     # tw38 n340: a known name
        self.put("sub/x.txt", "x\n")
        rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:gated", ["sub/.gitattributes"]),
                         rec)

    def test_b3_a_union_the_base_sets_still_commits(self):
        for patch in (mock.patch.object(W, "SIZE_CAP", W.SIZE_CAP), old_git()):
            with self.subTest(patch=patch), patch:
                self.put("n.txt", "m\n")
                self.put("docs/.gitattributes", "*.md linguist-documentation v\n")
                self.put("docs/a.md", "x\n")
                rec = self.settle()
                self.assertEqual(rec["commit"], "ok", rec)
                self.assertEqual(sorted(rec["paths"]),
                                 ["docs/.gitattributes", "docs/a.md", "n.txt"])
                self.git("reset", "-q", "--hard", self.base, cwd=self.tree)


# -- n272: the base's routes on a git with no `check-attr --source` -------------------------------

class OldGitRouteTest(S.Screen):
    base_files = {"m.py": "x = 1\n", "n.txt": "n\n", ".gitattributes": "*.txt filter=mark\n"}

    def configure(self):
        self.mark = os.path.join(self.d, "marked")
        self.git("config", "filter.mark.clean", "touch %s; cat" % self.mark)
        later = time.time() + 100      # stat-dirty: a status hashes n.txt again
        os.utime(os.path.join(self.tree, "n.txt"), (later, later))

    def test_n272_a_route_the_base_sets_commits_on_an_old_git(self):
        self.configure()
        self.put("n.txt", "m\n")
        with old_git():
            rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]), ("ok", []), rec)

    def test_n272_a_new_route_is_still_refused_on_an_old_git(self):
        self.configure()
        self.put(".gitattributes", "*.txt filter=mark\n*.md filter=mark\n")
        self.put("docs/new.md", "x\n")
        with old_git():
            rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:gated", ["docs/new.md"]), rec)

    def test_n272_a_base_no_read_can_reach_keeps_the_refusal(self):
        self.configure()
        with old_git(fail="read-tree"):
            rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:gated", ["n.txt"]), rec)
        self.assertFalse(os.path.exists(self.mark), "the clean filter ran")

    def test_n272_the_temporary_index_leaves_the_worktrees_index(self):
        self.configure()
        index = os.path.join(self.tree, self.git("rev-parse", "--git-path", "index", cwd=self.tree))

        def seen():     # tw38 n340: the index's bytes too, not only its time
            with open(index, "rb") as fh:
                return os.stat(index).st_mtime_ns, hashlib.sha256(fh.read()).hexdigest()
        before = seen()
        with old_git():
            self.assertEqual(W.tracked_routes(self.tree, self.base), [])
        self.assertEqual(seen(), before)


# -- n298: the base blob of a changed `HEAD`, read up to `SIZE_CAP` -------------------------------

class HeadBaseCapTest(S.Screen):
    base_files = {"m.py": "x = 1\n", "docs/HEAD": "plain words go here\n" * 100}

    def reads(self):
        calls, real = [], W.git

        def git(path, *args, **kw):
            got = real(path, *args, **kw)
            calls.append((args[:2], len(got[1])))
            return got
        return calls, mock.patch.object(W, "git", git)

    def test_n298_a_base_over_the_bound_is_refused_read_no_further(self):
        self.put("docs/HEAD", "plain\n")
        calls, patch = self.reads()
        with patch, mock.patch.object(W, "SIZE_CAP", 1024):
            self.assertTrue(W._headlike(self.tree, "docs/HEAD"))
        self.assertEqual(calls, [(("cat-file", "blob"), 1025)])

    def test_n298_a_base_under_the_bound_reads_as_before(self):
        self.put("docs/HEAD", "plain\n")
        calls, patch = self.reads()
        with patch:
            self.assertFalse(W._headlike(self.tree, "docs/HEAD"))
        self.assertEqual(calls, [(("cat-file", "blob"), 2000)])

    def test_n298_a_capped_read_of_a_short_blob_is_whole(self):
        rc, out, _e = W.git(self.tree, "cat-file", "blob", "HEAD:m.py", cap=1024)
        self.assertEqual((rc, out), (0, b"x = 1\n"))


class CapReadTest(S.Screen):
    """tw33 review 1 notes 1 and 2: the capped read's timer and its arguments."""

    def test_note1_an_interrupted_read_leaves_no_timer_alive(self):
        real = W.subprocess.Popen

        class Stopped:
            def __init__(self, fh):
                self.fh = fh

            def read(self, n):
                raise KeyboardInterrupt

            def close(self):
                self.fh.close()

        def popen(*a, **kw):
            p = real(*a, **kw)
            p.stdout = Stopped(p.stdout)
            return p
        before = set(threading.enumerate())
        with mock.patch.object(W, "TIMEOUT_SEC", 5), \
                mock.patch.object(W.subprocess, "Popen", popen):
            with self.assertRaises(KeyboardInterrupt):
                W.git(self.tree, "cat-file", "blob", "HEAD:m.py", cap=1024)
        left = [t for t in threading.enumerate() if t not in before]
        self.assertTrue(all(t.daemon for t in left), left)
        for t in left:
            t.join(scaled(10))
        self.assertEqual([t for t in left if t.is_alive()], [])

    def test_note2_input_and_a_cap_together_are_refused(self):
        with self.assertRaises(ValueError):
            W.git(self.tree, "hash-object", "--stdin", inp=b"abc", cap=100)
        self.assertEqual(W.git(self.tree, "hash-object", "--stdin", inp=b"abc")[1].strip(),
                         b"f2ba8f84ab5c1bce84a7b441cb1959cfc7093b7f")    # without a cap, as before


# -- n323: a configuration key's hidden characters -------------------------------------------------

class KeyShownTest(S.Screen):
    def test_n323_a_key_prints_bidirectional_controls_escaped(self):
        self.git("config", "filter.a‮b.clean", "cat")
        self.assertEqual(T._config_routes(self.tree), ["filter.a\\u202eb.clean"])

    def test_n323_shown_escapes_as_run_shown_does(self):
        self.assertEqual(W.HIDDEN, RUN.HIDDEN)
        text = "a‮b​c﻿d⁦e\x1bf"
        self.assertEqual(W.shown(text), "a\\u202eb\\u200bc\\ufeffd\\u2066e\\x1bf")
        self.assertEqual(W.shown(text), RUN.shown(text))
        for kept in ("a‌b", "a‍b", "\U0001F3F4\U000E0067\U000E007F", "a­b"):
            self.assertEqual(W.shown(kept), kept)

    def test_n323_a_route_by_a_driver_so_named_is_still_refused(self):
        self.git("config", "filter.a‮b.clean", "cat")
        self.put(".gitattributes", "*.md filter=a‮b\n")
        self.put("docs/new.md", "x\n")
        rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:gated", ["docs/new.md"]), rec)


if __name__ == "__main__":
    unittest.main()
