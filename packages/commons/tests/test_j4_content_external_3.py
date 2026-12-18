"""Row `s3-content-external-postures-3`: a git directory, a `.git` file and `.gitmodules` at
any depth are plane 1, and the foreground check's screen names a nested git directory written
or a gitlink staged.

- R1: plane 1 matches a git directory, a `.git` file and `.gitmodules` at any depth.
- R2: the foreground check's screen names a nested git directory written and a gitlink staged.
- R3: a nested repository made the way a session would make it fails through the fence.
- R4: a backslash before a backslash before `$` inside double quotes still refuses the string.

Every nested repository a test needs before the command is made by the test with plain git, a
temp home and `GIT_CONFIG_GLOBAL=/dev/null`. Every script a test configures writes only inside
the test's temp folder.
"""

import os
import shlex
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
from tests.test_j4_content_external_2 import _Base, _write  # noqa: E402

_BLOCK = "content:\n  protect_design:\n    - design/**\n  check_timeout_sec: 10\n"
_FILES = ("CLAUDE.md", "design/a.md", "content/a.md")


def _ident():
    return [
        "-c", "user.name=Nested Bot",
        "-c", "user.email=nested" + "@" + "example.invalid",
        "-c", "commit.gpgsign=false",
    ]


class _RepoBase(_Base):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo("outer", _BLOCK, files=_FILES)

    def fg(self, cmd):
        return cf.run_foreground_check(self.repo, cmd, timeout_sec=10, env=self.env)

    def nested_git(self, path, *args):
        return subprocess.run(
            ["git", *_ident(), "-C", path, *args],
            capture_output=True, text=True, env=self.env, check=True,
        ).stdout.strip()

    def make_nested(self, rel="content/x"):
        """A repository at `rel` holding one commit; returns its commit."""
        path = os.path.join(self.repo, *rel.split("/"))
        os.makedirs(path)
        self.nested_git(path, "init", "-q")
        _write(os.path.join(path, "a"), "nested a\n")
        self.nested_git(path, "add", "a")
        self.nested_git(path, "commit", "-qm", "nested 1")
        return self.nested_git(path, "rev-parse", "HEAD")

    def assertRefused(self, res, rel):
        self.assertFalse(res.ok, (res, res.screen))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIsNotNone(res.screen)
        planes = {v.rel_path: v.plane for v in res.screen.violations}
        self.assertIn(rel, planes, res.screen.violations)
        self.assertEqual(planes[rel], "plane1_edit_gates")

    def assertPasses(self, res):
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(res.ok, (res, res.screen))


class TestR1GitPathsAtAnyDepth(_Base):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo("r1", _BLOCK, files=_FILES)
        self.fence = cf.ContentFence.from_repo(self.repo)

    def at(self, rel):
        return os.path.join(self.repo, *rel.split("/"))

    def assertDenied(self, rel):
        d = self.fence.check_write(self.at(rel))
        self.assertFalse(d.allowed, (rel, d))
        self.assertEqual(d.plane, "plane1_edit_gates", (rel, d))

    def test_nested_git_paths_denied(self):
        for rel in (
            "content/x/.git",
            "content/x/.git/config",
            "content/x/.git/hooks/fsmonitor",
            "a/b/c/d/.git/HEAD",
            "content/y/.git",
            "content/.gitmodules",
            ".gitmodules",
        ):
            with self.subTest(rel=rel):
                self.assertDenied(rel)

    def test_existing_git_file_denied(self):
        _write(self.at("content/y/.git"), "gitdir: ../gd\n")
        self.assertDenied("content/y/.git")

    def test_case_folded_git_directory_denied(self):
        if not cf._volume_folds_case(self.repo):
            self.skipTest("the volume does not fold case")
        self.assertDenied("content/x/.GIT/config")

    def test_through_a_linked_git_directory_denied(self):
        os.makedirs(self.at("content/gd"))
        os.makedirs(self.at("content/x"))
        os.symlink("../gd", self.at("content/x/.git"))
        self.assertDenied("content/x/.git/config")

    def test_names_that_only_contain_git_allowed(self):
        for rel in (
            "content/.gitkeep",
            "content/.github/workflows/a.yml",
            "content/.gitignore",
            "content/x/.gitattributes",
            "content/x/a",
            "content/git/a.md",
        ):
            with self.subTest(rel=rel):
                d = self.fence.check_write(self.at(rel))
                self.assertTrue(d.allowed, (rel, d))

    def test_top_git_hook_still_denied(self):
        self.assertDenied(".git/hooks/pre-commit")


class TestR2ScreenNamesNestedGit(_RepoBase):
    def test_git_init_nested(self):
        self.assertRefused(self.fg("git init -q content/x"), "content/x/.git")

    def test_nested_config_written(self):
        self.make_nested()
        res = self.fg("git -C content/x config core.fsmonitor ./m.sh")
        self.assertRefused(res, "content/x/.git/config")

    def test_nested_hook_written(self):
        self.make_nested()
        res = self.fg("printf '#!/bin/sh\\n' > content/x/.git/hooks/post-checkout")
        self.assertRefused(res, "content/x/.git/hooks/post-checkout")

    def test_gitlink_staged_by_add(self):
        self.make_nested()
        res = self.fg("git add content/x")
        self.assertRefused(res, "content/x")
        reasons = [v.reason for v in res.screen.violations if v.rel_path == "content/x"]
        self.assertTrue(any("gitlink" in r for r in reasons), reasons)

    def test_gitlink_staged_by_update_index(self):
        commit = self.make_nested()
        res = self.fg("git update-index --add --cacheinfo 160000,%s,content/z" % commit)
        self.assertRefused(res, "content/z")

    def test_git_file_written(self):
        res = self.fg("mkdir -p content/y && printf 'gitdir: ../gd\\n' > content/y/.git")
        self.assertRefused(res, "content/y/.git")

    def test_gitmodules_written(self):
        self.assertRefused(self.fg("echo '# none' > .gitmodules"), ".gitmodules")

    def test_gitlink_read_failing_fails_closed(self):
        with mock.patch.object(cf, "_index_gitlinks", return_value=None):
            res = self.fg("true")
        self.assertFalse(res.ok, (res, res.screen))
        self.assertIn("git_error", [v.plane for v in res.screen.violations])

    def test_docstrings_say_what_is_recorded(self):
        for fn in (cf.snapshot_protected, cf.ProtectedSnapshot, cf.screen_git_changes):
            with self.subTest(fn=fn.__name__):
                self.assertIn("gitlink", fn.__doc__)
                self.assertIn("nested", fn.__doc__)


_CONTROLS = ("git status", "git diff", "git log --oneline", "echo more >> content/x/a")


class TestR2ControlsCommittedGitlink(_RepoBase):
    def setUp(self):
        super().setUp()
        self.make_nested()
        self.git(self.repo, "add", "content/x")
        self.git(self.repo, "commit", "-qm", "the gitlink")

    def test_controls_pass(self):
        for cmd in _CONTROLS:
            with self.subTest(cmd=cmd):
                self.assertPasses(self.fg(cmd))


class TestR2ControlsUntrackedNested(_RepoBase):
    def setUp(self):
        super().setUp()
        self.make_nested()

    def test_controls_pass(self):
        for cmd in _CONTROLS:
            with self.subTest(cmd=cmd):
                self.assertPasses(self.fg(cmd))


class TestR3SetupThroughTheFence(_RepoBase):
    def test_writes_in_order_stop_at_the_nested_git_directory(self):
        fence = cf.ContentFence.from_repo(self.repo)
        at = lambda rel: os.path.join(self.repo, *rel.split("/"))  # noqa: E731
        self.assertTrue(fence.check_write(at("content/x")).allowed)
        for rel in ("content/x/.git", "content/x/.git/config"):
            with self.subTest(rel=rel):
                d = fence.check_write(at(rel))
                self.assertFalse(d.allowed, d)
                self.assertEqual(d.plane, "plane1_edit_gates")

    def test_nested_setup_as_one_check(self):
        ident = " ".join(shlex.quote(w) for w in _ident())
        cmd = (
            "mkdir -p content/x && cd content/x && git init -q"
            " && printf 'a\\n' > a && printf 'b\\n' > b"
            " && printf '* diff=evil\\n' > .gitattributes"
            " && git add . && git %s commit -qm nested" % ident
        )
        self.assertRefused(self.fg(cmd), "content/x/.git")

    def test_r22_reproduction_as_one_check(self):
        mark = os.path.join(self.tmp, "fsmonitor.mark")
        script = _write(
            os.path.join(self.tmp, "bin", "fsmonitor.sh"), "#!/bin/sh\necho ran >> '%s'\n" % mark
        )
        os.chmod(script, os.stat(script).st_mode | stat.S_IXUSR)
        cmd = (
            "mkdir -p content/x && git init -q content/x"
            " && git -C content/x config core.fsmonitor '%s'"
            " && cd content/x && git status" % script
        )
        self.assertRefused(self.fg(cmd), "content/x/.git")


class TestR4BackslashBackslashDollar(unittest.TestCase):
    def test_refused(self):
        # Three backslashes before `$`: the third escapes `$` for `/bin/sh`, which removes it.
        self.assertFalse(cf.is_readonly_validator(r'cat "a\\\$b"'))


if __name__ == "__main__":
    unittest.main()
