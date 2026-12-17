"""Row `s3-content-external-postures-3`, build 2: the owner's design lock.

- R8: every git command the fence runs itself passes `-c core.fsmonitor=false -c core.pager=cat`,
  and `--no-ext-diff --ignore-submodules=all` where the subcommand takes them.
- R10 (the fence's side): plane 1's git paths are read by settle's predicate, `git_control_path`,
  so a spelling git takes as `.git` on a case-folding volume is plane 1 here as in settle.

Every nested repository a test needs is made by the test with plain git, a temp home and
`GIT_CONFIG_GLOBAL=/dev/null`. Every script a test configures writes only inside the test's
temp folder.
"""

import os
import stat
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
LIB = str(ROOT / "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agentik_core import content_fence as cf  # noqa: E402
from agentik_core import settle  # noqa: E402
from tests.test_j4_content_external_2 import _write  # noqa: E402
from tests.test_j4_content_external_3 import _RepoBase  # noqa: E402

# Subcommand -> the options of the lock it must carry besides the two `-c` pairs.
_LOCK_SUB_OPTIONS = {
    "status": ("--ignore-submodules=all",),
    "diff": ("--no-ext-diff", "--ignore-submodules=all"),
}


def _config_pairs(argv):
    """The `-c key=value` pairs of a git argv's global options (before the subcommand)."""
    pairs, i = [], 1
    while i < len(argv):
        w = argv[i]
        if w == "-c" and i + 1 < len(argv):
            pairs.append(argv[i + 1])
            i += 2
        elif w == "-C" and i + 1 < len(argv):
            i += 2
        elif w.startswith("-"):
            i += 1
        else:
            return pairs, i
    return pairs, None


class _Recorder:
    """Wraps `subprocess.run` in the fence's module and keeps every git argv it is given."""

    def __init__(self):
        self.calls = []
        self._real = subprocess.run

    def __call__(self, argv, *a, **kw):
        if isinstance(argv, (list, tuple)) and argv and argv[0] == "git":
            self.calls.append(list(argv))
        return self._real(argv, *a, **kw)


class TestR8ProbeArgv(_RepoBase):
    def assertLockOptions(self, argv):
        pairs, sub_at = _config_pairs(argv)
        self.assertIn("core.fsmonitor=false", pairs, argv)
        self.assertIn("core.pager=cat", pairs, argv)
        self.assertIsNotNone(sub_at, argv)
        sub = argv[sub_at]
        for opt in _LOCK_SUB_OPTIONS.get(sub, ()):
            self.assertIn(opt, argv[sub_at + 1:], (sub, argv))
        return sub

    def test_each_probe_carries_the_lock_options(self):
        rec = _Recorder()
        with mock.patch.object(cf.subprocess, "run", rec):
            cf._git_changed_paths(self.repo)
            cf._git_dirs(self.repo)
            cf._index_gitlinks(self.repo)
            cf._count_worktrees(self.repo)
        subs = {self.assertLockOptions(argv) for argv in rec.calls}
        self.assertEqual(subs, {"status", "diff", "rev-parse", "ls-files", "worktree"}, rec.calls)

    def test_the_foreground_check_runs_no_probe_without_them(self):
        rec = _Recorder()
        with mock.patch.object(cf.subprocess, "run", rec):
            res = self.fg("true")
        self.assertTrue(res.ok, (res, res.screen))
        self.assertTrue(rec.calls)
        subs = {self.assertLockOptions(argv) for argv in rec.calls}
        self.assertTrue({"status", "diff", "ls-files"} <= subs, rec.calls)


class TestR8NestedProgramsNotRunByTheScreen(_RepoBase):
    """Review 4's setup: a committed gitlink `content/x` whose configuration names a program for
    `core.fsmonitor`, `diff.external`, `core.pager` and a diff driver's `textconv` and `command`."""

    KEYS = ("core.fsmonitor", "diff.external", "core.pager", "diff.evil.textconv",
            "diff.evil.command")

    def setUp(self):
        super().setUp()
        path = os.path.join(self.repo, "content", "x")
        self.make_nested()
        _write(os.path.join(path, "b"), "nested b\n")
        _write(os.path.join(path, ".gitattributes"), "* diff=evil\n")
        self.nested_git(path, "add", "b", ".gitattributes")
        self.nested_git(path, "commit", "-qm", "nested 2")
        self.git(self.repo, "add", "content/x")
        self.git(self.repo, "commit", "-qm", "the gitlink")
        self.marks = {}
        for key in self.KEYS:
            mark = os.path.join(self.tmp, "ran-" + key.replace(".", "-"))
            script = _write(
                os.path.join(self.tmp, "bin", key.replace(".", "-") + ".sh"),
                "#!/bin/sh\necho ran >> '%s'\ncat >/dev/null 2>&1 || true\n" % mark,
            )
            os.chmod(script, os.stat(script).st_mode | stat.S_IXUSR)
            self.nested_git(path, "config", key, script)
            self.marks[key] = mark
        # Dirty and untracked files in the nested repository, so git has something to look at.
        _write(os.path.join(path, "a"), "nested a, changed\n")
        _write(os.path.join(path, "c"), "untracked\n")

    def test_the_screen_runs_none_of_them(self):
        res = self.fg("true")
        ran = sorted(k for k, m in self.marks.items() if os.path.exists(m))
        self.assertEqual(ran, [], (res, res.screen))
        self.assertTrue(res.ok, (res, res.screen))


class TestR10OnePredicate(_RepoBase):
    def at(self, rel):
        return os.path.join(self.repo, *rel.split("/"))

    def test_spellings_git_takes_as_git_are_plane_1(self):
        fence = cf.ContentFence.from_repo(self.repo)
        for rel in ("content/x/.g\u200cit/config", "content/x/git~1/config", "content/x/.git./a",
                    "content/x/.git /a", "content/.gitmodules.", "content/x/.GIT/config"):
            with self.subTest(rel=rel):
                d = fence.check_write(self.at(rel))
                self.assertFalse(d.allowed, (rel, d))
                self.assertEqual(d.plane, "plane1_edit_gates", (rel, d))

    def test_the_fence_reads_settles_predicate(self):
        fence = cf.ContentFence.from_repo(self.repo)
        self.assertTrue(fence.check_write(self.at("content/b.md")).allowed)
        with mock.patch.object(settle, "git_control_path", lambda p: "nested-git" if p == "content/b.md" else None):
            d = fence.check_write(self.at("content/b.md"))
        self.assertFalse(d.allowed, d)
        self.assertEqual(d.plane, "plane1_edit_gates", d)

    def test_the_screen_names_a_spelling_git_takes_as_git(self):
        res = self.fg("mkdir -p 'content/x/git~1' && printf 'x\\n' > 'content/x/git~1/config'")
        self.assertFalse(res.ok, (res, res.screen))
        planes = {v.rel_path: v.plane for v in res.screen.violations}
        self.assertEqual(planes.get("content/x/git~1/config"), "plane1_edit_gates", planes)

    def test_the_gitlink_mode_is_settles(self):
        self.assertEqual(cf._GITLINK_MODE, settle.GITLINK)


if __name__ == "__main__":
    unittest.main()
