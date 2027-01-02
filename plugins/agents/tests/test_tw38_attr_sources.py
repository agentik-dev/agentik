#!/usr/bin/python3
"""Fill row tw38-attr-sources: the commit screen's attribute sources, the trial's fold and the
watch's poll.

n337, a union macro defined outside the top `.gitattributes` (`info/attributes`,
`core.attributesFile`, an escaped `"\\133attr]"` line, a chain of macros) is refused: every
changed attributes file sends every changed path to `check-attr`; n339, a deleted attributes
file is read as gone, never from the index, so a union it unset is refused; n341, `write.shown`
escapes U+2028, U+2029 and U+0085 as `run.shown` does; n342, `trial.overlap` keys a helper git
cannot diff by raw names, so a path with a `HIDDEN` character is counted once; n332, `lost()`
on an unborn HEAD reads the attributes of the empty tree; n334, `progress.follow` tells a cut
or replaced file by its identity, its size and its first line, never reading it whole.

Run as `python3 tests/test_tw38_attr_sources.py [Class]`. Every repo a throwaway in a temp
folder, every key made up; no turn and no check runs. Stdlib, 3.9.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "plugin", "lib"))
sys.path.insert(0, HERE)
import test_tw14_screen as S  # noqa: E402  (its throwaway repo and worktree)
from apilane import progress as PROG  # noqa: E402
from apilane import run as RUN  # noqa: E402
from apilane import trial as T  # noqa: E402

W = S.W


# -- n337: a union macro defined outside the top `.gitattributes` ------------------------------

class Macro(S.Screen):
    def refused(self, text="*.txt text\n"):
        self.put("sub/.gitattributes", text)
        self.put("sub/x.txt", "x\n")
        self.assertTrue(self.git("check-attr", "merge", "--", "sub/x.txt", cwd=self.tree)
                        .endswith(": merge: union"), text)
        rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:gated", ["sub/.gitattributes"]),
                         rec)

    def info(self, text):
        common = self.git("rev-parse", "--git-common-dir", cwd=self.tree)
        S.put(os.path.join(self.tree, common, "info", "attributes"), text)


class MacroSourceTest(Macro):
    def test_a_known_name_info_attributes_defines_is_refused(self):
        self.info("[attr]text merge=union\n")
        self.refused()

    def test_a_known_name_core_attributesfile_defines_is_refused(self):
        path = os.path.join(self.d, "attributes")
        S.put(path, "[attr]diff merge=union\n")
        self.git("config", "core.attributesFile", path)
        self.refused("*.txt diff\n")

    def test_a_chain_of_macros_is_refused(self):
        self.info("[attr]v merge=union\n[attr]text v\n")
        self.refused()

    def test_a_line_that_sets_no_union_still_commits(self):
        self.info("[attr]text -diff\n")
        self.put("sub/.gitattributes", "*.txt text\n")
        self.put("sub/x.txt", "x\n")
        rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]), ("ok", []), rec)


class EscapedMacroTest(Macro):
    base_files = {"m.py": "x = 1\n", ".gitattributes": '"\\133attr]text" merge=union\n'}

    def test_an_escaped_macro_line_in_the_top_file_is_refused(self):
        self.refused()

    def test_a_line_that_sets_no_union_still_commits(self):
        self.put("sub/.gitattributes", "*.md diff\n")
        self.put("sub/x.md", "x\n")
        rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]), ("ok", []), rec)


# -- n339: a deleted attributes file -----------------------------------------------------------

class DeletedAttributesTest(S.Screen):
    base_files = {"m.py": "x = 1\n", ".gitattributes": "*.txt merge=union\n",
                  "sub/.gitattributes": "*.txt -merge\n", "sub/x.txt": "x\n",
                  "doc/.gitattributes": "*.md -diff\n", "doc/a.md": "a\n"}

    def test_deleting_a_file_that_unset_merge_refuses_the_union(self):
        os.unlink(os.path.join(self.tree, "sub", ".gitattributes"))
        self.put("sub/x.txt", "y\n")
        rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:gated", ["sub/.gitattributes"]),
                         rec)

    def test_emptying_a_file_that_unset_merge_refuses_the_union(self):
        self.put("sub/.gitattributes", "")
        self.put("sub/x.txt", "y\n")
        rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:gated", ["sub/.gitattributes"]),
                         rec)

    def test_deleting_a_file_that_unset_merge_refuses_with_no_path_under_it_changed(self):
        # tw38 review 1 F1: the row's own case, `sub/x.txt` left as it was
        os.unlink(os.path.join(self.tree, "sub", ".gitattributes"))
        rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:gated", ["sub/.gitattributes"]),
                         rec)

    def test_emptying_a_file_that_unset_merge_refuses_with_no_path_under_it_changed(self):
        self.put("sub/.gitattributes", "")
        rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:gated", ["sub/.gitattributes"]),
                         rec)

    def test_deleting_a_file_that_set_no_merge_still_commits(self):
        os.unlink(os.path.join(self.tree, "doc", ".gitattributes"))
        self.put("doc/a.md", "b\n")
        rec = self.settle()
        self.assertEqual((rec["commit"], rec["refused"]), ("ok", []), rec)
        self.assertEqual(rec["paths"], ["doc/.gitattributes", "doc/a.md"])


# -- n341: `write.shown` escapes as `run.shown` ------------------------------------------------

class ShownTest(unittest.TestCase):
    def test_separators_and_c1_controls_are_escaped_as_run_shown_does(self):
        text = "a\u2028b\u2029c\x85d\x9fe\u202ef\x1bg"
        self.assertEqual(W.shown(text), "a\\u2028b\\u2029c\\x85d\\x9fe\\u202ef\\x1bg")
        self.assertEqual(W.shown(text), RUN.shown(text))

    def test_other_characters_stay(self):
        for kept in ("a\u200cb", "a\u00e9b", "\U0001F3F4\U000E0067\U000E007F", "a\u00adb", "a\\x85"):
            self.assertEqual(W.shown(kept), kept)


# -- n342: `trial.overlap` keys a helper git cannot diff by raw names --------------------------

class OverlapRawTest(S.Screen):
    def test_a_hidden_character_path_is_counted_once(self):
        name = "a\u200bb.txt"
        self.put(name, "x\n")
        rec = self.settle()
        self.assertEqual((rec["commit"], rec["paths"]), ("ok", ["a\\u200bb.txt"]), rec)
        got = T.overlap(self.repo, self.base, [
            {"branch": "c1", "head": rec["head"], "paths": rec["paths"]},
            {"branch": "c2", "head": "0" * 40, "paths": rec["paths"]}])
        self.assertEqual([(f["path"], f["helpers"]) for f in got["files"]],
                         [("a\\u200bb.txt", ["c1", "c2"])], got)

    def test_a_name_holding_an_escape_shown_never_writes_keeps_its_overlap(self):
        # tw38 review 1 F3: `\\u000a` is no escape `write.shown` writes (it writes `\\x0a`)
        for name in ("a\\u000ab.txt", "a\\u0085b.txt"):
            self.put(name, "x\n")
        rec = self.settle()
        self.assertEqual(rec["commit"], "ok", rec)
        got = T.overlap(self.repo, self.base, [
            {"branch": "c1", "head": rec["head"], "paths": rec["paths"]},
            {"branch": "c2", "head": "0" * 40, "paths": rec["paths"]}])
        self.assertEqual(sorted(f["path"] for f in got["files"]),
                         ["a\\u000ab.txt", "a\\u0085b.txt"], got)


# -- n332: `lost()` on an unborn HEAD ---------------------------------------------------------

class UnbornLostTest(unittest.TestCase):
    def git(self, *a):
        return subprocess.run(["git", "-C", self.tree] + list(a), check=True,
                              capture_output=True).stdout.decode().strip()

    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp(prefix="tw38-"))
        self.addCleanup(shutil.rmtree, self.d, True)
        self.tree = os.path.join(self.d, "repo")
        os.makedirs(self.tree)
        self.git("init", "-q", "-b", "main")
        self.git("config", "maintenance.auto", "false")
        self.git("config", "gc.auto", "0")
        S.put(os.path.join(self.tree, ".gitattributes"), "*.txt filter=mark\n")
        S.put(os.path.join(self.tree, "a.txt"), "a\n")
        self.git("add", "--", ".gitattributes", "a.txt")
        self.mark = os.path.join(self.d, "marked")
        self.git("config", "filter.mark.clean", "touch %s; cat" % self.mark)
        later = time.time() + 100      # stat-dirty: a plain status runs the filter on it
        os.utime(os.path.join(self.tree, "a.txt"), (later, later))
        S.put(os.path.join(self.tree, "b.md"), "b\n")

    def test_an_unborn_head_with_a_filter_lists_its_paths(self):
        with mock.patch.object(W, "same", lambda w: None):   # no worktree of the lane's here
            got = W.lost({"worktree": self.tree, "repo": self.tree})
        self.assertEqual((got["paths"], got["refused"]), ([".gitattributes", "a.txt", "b.md"],
                                                          False), got)
        self.assertFalse(os.path.exists(self.mark), "the clean filter ran")


# -- n334: `progress.follow` never reads the whole file on a poll ------------------------------

class FollowTest(unittest.TestCase):
    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp(prefix="tw38-"))
        self.addCleanup(shutil.rmtree, self.d, True)
        self.path = os.path.join(self.d, "events.jsonl")

    def write(self, lines, mode="w"):
        with open(self.path, mode) as fh:
            fh.write("".join('{"n": %d, "event": "%s", "pad": "%s"}\n' % (n, e, "x" * 200)
                             for n, e in lines))

    def polled(self, offset, ident):
        """follow's result and the bytes it read."""
        seen = []
        real = open

        class Counted:
            def __init__(self, fh):
                self.fh = fh

            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.fh.close()

            def __getattr__(self, name):
                got = getattr(self.fh, name)
                if name not in ("read", "readline"):
                    return got

                def counted(*a):
                    out = got(*a)
                    seen.append(len(out))
                    return out
                return counted
        with mock.patch.object(PROG, "open", lambda *a: Counted(real(*a)), create=True):
            got = PROG.follow(self.path, offset, ident)
        return got, sum(seen)

    def test_an_idle_poll_reads_the_first_line_only(self):
        self.write((n, "plan") for n in range(1, 2001))
        got, offset, ident = PROG.follow(self.path)
        self.assertEqual(len(got), 2000)
        (more, again, ident2), read = self.polled(offset, ident)
        self.assertEqual((more, again, ident2), ([], offset, ident))
        self.assertLess(read, 1024)
        self.write([(2001, "plan")], "a")
        (more, _o, _i), read = self.polled(offset, ident)
        self.assertEqual([o["n"] for o in more], [2001])
        self.assertLess(read, 2048)

    def test_a_cut_or_replaced_file_is_read_from_its_start(self):
        self.write((n, "plan") for n in range(1, 4))
        _g, offset, ident = PROG.follow(self.path)
        self.write([(1, "done")])                    # cut below the offset, the same first bytes
        self.assertEqual([o["event"] for o in PROG.follow(self.path, offset, ident)[0]], ["done"])
        self.write((n, "plan") for n in range(1, 4))
        _g, offset, ident = PROG.follow(self.path)
        os.unlink(self.path)                         # replaced: another file, grown past it
        self.write([(n, "done") for n in range(1, 6)])
        got = PROG.follow(self.path, offset, ident)[0]
        self.assertEqual([o["event"] for o in got], ["done"] * 5)

    def test_a_cut_that_keeps_the_first_line_is_told_by_the_size_alone(self):
        self.write((n, "plan") for n in range(1, 4))
        _g, offset, ident = PROG.follow(self.path)
        self.write([(1, "plan"), (2, "done")])       # cut in place, below the offset
        got, end, again = PROG.follow(self.path, offset, ident)
        self.assertEqual(again, ident, "the same file and first line: the size alone tells the cut")
        self.assertLess(end, offset)
        self.assertEqual([(o["n"], o["event"]) for o in got], [(1, "plan"), (2, "done")])

    def test_a_replaced_file_with_the_same_first_line_is_told_by_the_inode_alone(self):
        self.write((n, "plan") for n in range(1, 4))
        _g, offset, ident = PROG.follow(self.path)
        os.rename(self.path, self.path + ".old")     # kept, so its inode is not given again
        self.write([(1, "plan")] + [(n, "done") for n in range(2, 6)])
        got, end, again = PROG.follow(self.path, offset, ident)
        self.assertEqual((again[0], again[2]), (ident[0], ident[2]))
        self.assertNotEqual(again[1], ident[1], "the inode alone tells the new file")
        self.assertGreater(end, offset)
        self.assertEqual([(o["n"], o["event"]) for o in got],
                         [(1, "plan")] + [(n, "done") for n in range(2, 6)])


if __name__ == "__main__":
    unittest.main()
