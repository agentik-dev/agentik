"""Row `s3-content-external-postures-2`: the content fence's blocks B1 to B6, R1 to R6.

- R1: `run_foreground_check` ends within its bound plus a fixed grace.
- R2: no process the check started is alive when the call returns, green or red.
- R3: the screen sees a shell-written change to a plane 1 or plane 2 path by every route.
- R4: `is_readonly_validator` is an allow list of exact commands and argument forms.
- R5: planes 1 and 2 match a name in NFC and NFD alike.
- R6: a prompt stub that is not UTF-8 is the exit 2 refusal.

Every child process a test starts records its pid in the test's temp folder; the cleanup ends
any still alive.
"""

import io
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unicodedata
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
LIB = str(ROOT / "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from agentik_core import content_fence as cf  # noqa: E402
from agentik_core import external_target as et  # noqa: E402


def _git_env(home):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CONFIG_GLOBAL"] = "/dev/null"
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["HOME"] = home
    return env


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = "wb" if isinstance(data, bytes) else "w"
    kw = {} if isinstance(data, bytes) else {"encoding": "utf-8"}
    with open(path, mode, **kw) as fh:
        fh.write(data)
    return path


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="j4b-core-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.pids_dir = os.path.join(self.tmp, "pids")
        os.makedirs(self.pids_dir)
        self.env = _git_env(self.home)
        self.addCleanup(self._end_recorded)

    def _end_recorded(self):
        for name in os.listdir(self.pids_dir):
            try:
                with open(os.path.join(self.pids_dir, name), encoding="utf-8") as fh:
                    words = fh.read().split()
            except OSError:
                continue
            for word in words:
                if word.isdigit() and int(word) > 1 and _alive(int(word)):
                    try:
                        os.kill(int(word), signal.SIGKILL)
                    except OSError:
                        pass

    def record_pid(self, pid, name):
        _write(os.path.join(self.pids_dir, name), "%d\n" % pid)

    def git(self, repo, *args):
        return subprocess.run(
            ["git", "-C", repo, *args], capture_output=True, text=True, env=self.env, check=True
        ).stdout.strip()

    def make_repo(self, name, content_block, *, gitignore=None, edit_gates=None, files=()):
        repo = os.path.join(self.tmp, name)
        os.makedirs(repo)
        self.git(repo, "init", "-q")
        self.git(repo, "config", "user.name", "Test Bot")
        self.git(repo, "config", "user.email", "test" + "@" + "example.invalid")
        _write(
            os.path.join(repo, ".claude", "agentik", "config.yaml"),
            "schema: agentik.repo/1\nrole: content\n" + content_block,
        )
        if gitignore is not None:
            _write(os.path.join(repo, ".gitignore"), gitignore)
        if edit_gates is not None:
            _write(os.path.join(repo, ".claude", "edit-gates"), edit_gates)
        for rel in files:
            _write(os.path.join(repo, rel), "x\n")
        self.git(repo, "add", ".")
        self.git(repo, "commit", "-q", "-m", "base")
        return repo

    def wait_gone(self, pid, limit=2.0):
        end = time.monotonic() + limit
        while time.monotonic() < end:
            if not _alive(pid):
                return True
            time.sleep(0.05)
        return not _alive(pid)


_FG_BLOCK = "content:\n  protect_design:\n    - design/**\n  check_timeout_sec: 5\n"

# The fork calls setsid and keeps the pipes (R1) or puts them on /dev/null (R2); the parent
# writes both pids to the file named by argv[1] before it sleeps.
_SETSID_KEEP = (
    "import os,sys,time\n"
    "pid=os.fork()\n"
    "if pid==0:\n"
    "    os.setsid()\n"
    "    time.sleep(30)\n"
    "    os._exit(0)\n"
    "open(sys.argv[1],'w').write('%d %d\\n' % (os.getpid(), pid))\n"
    "sys.stdout.write('started\\n'); sys.stdout.flush()\n"
    "time.sleep(60)\n"
)
_SETSID_NULL = (
    "import os,sys,time\n"
    "pid=os.fork()\n"
    "if pid==0:\n"
    "    os.setsid()\n"
    "    fd=os.open('/dev/null',os.O_RDWR)\n"
    "    [os.dup2(fd,i) for i in (0,1,2)]\n"
    "    time.sleep(30)\n"
    "    os._exit(0)\n"
    "open(sys.argv[1],'w').write('%d %d\\n' % (os.getpid(), pid))\n"
    "sys.stdout.write('started\\n'); sys.stdout.flush()\n"
    "time.sleep(60)\n"
)


def _pids(path):
    with open(path, encoding="utf-8") as fh:
        return [int(w) for w in fh.read().split()]


class TestR1R2ForegroundBound(_Base):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo("fg", _FG_BLOCK, files=("CLAUDE.md", "design/a.md"))

    def test_r1_setsid_child_keeping_pipes_does_not_hold_the_call(self):
        pidfile = os.path.join(self.pids_dir, "r1")
        t0 = time.monotonic()
        res = cf.run_foreground_check(
            self.repo, [sys.executable, "-c", _SETSID_KEEP, pidfile], timeout_sec=0.5, env=self.env
        )
        wall = time.monotonic() - t0
        self.assertTrue(res.timed_out)
        self.assertEqual(res.returncode, 124)
        self.assertFalse(res.ok)
        self.assertLess(wall, 2.5, "wall %.1fs under a 0.5 s bound" % wall)
        self.assertIn("started", res.stdout)

    def test_r1_grace_holds_when_the_process_table_cannot_be_read(self):
        pidfile = os.path.join(self.pids_dir, "r1-grace")
        t0 = time.monotonic()
        with mock.patch.object(cf, "_process_table", return_value=[]):
            res = cf.run_foreground_check(
                self.repo, [sys.executable, "-c", _SETSID_KEEP, pidfile], timeout_sec=0.5, env=self.env
            )
        wall = time.monotonic() - t0
        self.assertTrue(res.timed_out)
        self.assertLess(wall, 2.9, "wall %.1fs with the pipes held" % wall)
        self.assertIn("started", res.stdout)

    def test_r2_setsid_child_with_null_pipes_is_ended_at_the_bound(self):
        pidfile = os.path.join(self.pids_dir, "r2a")
        res = cf.run_foreground_check(
            self.repo, [sys.executable, "-c", _SETSID_NULL, pidfile], timeout_sec=0.5, env=self.env
        )
        self.assertTrue(res.timed_out)
        parent, child = _pids(pidfile)
        self.assertTrue(self.wait_gone(parent), "parent %d alive" % parent)
        self.assertTrue(self.wait_gone(child), "setsid child %d alive after the call" % child)

    def test_r2_background_sleep_is_ended_on_the_green_path(self):
        res = cf.run_foreground_check(
            self.repo, "sleep 45 >/dev/null 2>&1 & echo $!", timeout_sec=5, env=self.env
        )
        pid = int(res.stdout.strip())
        self.record_pid(pid, "r2b")
        self.assertTrue(res.ok, res)
        self.assertFalse(res.timed_out)
        self.assertTrue(self.wait_gone(pid), "background sleep %d alive after ok=True" % pid)

    def test_r2_group_kill_holds_when_the_process_table_cannot_be_read(self):
        with mock.patch.object(cf, "_process_table", return_value=[]):
            res = cf.run_foreground_check(
                self.repo, "sleep 45 >/dev/null 2>&1 & echo $!", timeout_sec=5, env=self.env
            )
        pid = int(res.stdout.strip())
        self.record_pid(pid, "r2c")
        self.assertTrue(res.ok, res)
        self.assertTrue(self.wait_gone(pid), "background sleep %d alive with no process table" % pid)


class TestR3ScreenRoutes(_Base):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo(
            "screen",
            "content:\n  protect_design:\n    - design/**\n  check_timeout_sec: 10\n",
            gitignore="design/gen/\npublic/\n",
            files=("CLAUDE.md", "design/a.md", "content/a.md"),
        )

    def fg(self, cmd):
        return cf.run_foreground_check(self.repo, cmd, timeout_sec=10, env=self.env)

    def assertRefused(self, res, rel):
        self.assertFalse(res.ok, res)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIsNotNone(res.screen)
        named = [v.rel_path for v in res.screen.violations]
        self.assertIn(rel, named)

    def test_commit_in_the_same_command(self):
        res = self.fg("echo y >> design/a.md && git commit -qam shell-write")
        self.assertRefused(res, "design/a.md")
        planes = {v.rel_path: v.plane for v in res.screen.violations}
        self.assertEqual(planes["design/a.md"], "plane2_protect_design")

    def test_skip_worktree_then_write(self):
        res = self.fg("git update-index --skip-worktree CLAUDE.md && echo z >> CLAUDE.md")
        self.assertRefused(res, "CLAUDE.md")
        planes = {v.rel_path: v.plane for v in res.screen.violations}
        self.assertEqual(planes["CLAUDE.md"], "plane1_edit_gates")

    def test_ignored_path_under_design(self):
        res = self.fg("mkdir -p design/gen && echo q > design/gen/x.md")
        self.assertRefused(res, "design/gen/x.md")

    def test_write_git_hook(self):
        res = self.fg("printf '#!/bin/sh\\n' > .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit")
        self.assertRefused(res, ".git/hooks/pre-commit")
        planes = {v.rel_path: v.plane for v in res.screen.violations}
        self.assertEqual(planes[".git/hooks/pre-commit"], "plane1_edit_gates")

    def test_set_hooks_path_in_git_config(self):
        res = self.fg("git config core.hooksPath content")
        self.assertRefused(res, ".git/config")

    def test_control_git_status_passes(self):
        res = self.fg("git status")
        self.assertTrue(res.ok, (res, res.screen))

    def test_control_ignored_path_outside_both_planes_passes(self):
        res = self.fg("mkdir -p public && echo hi > public/x.html")
        self.assertTrue(res.ok, (res, res.screen))

    def test_screen_without_snapshot_reads_git_status_alone(self):
        self.assertIn("git status", cf.screen_git_changes.__doc__)
        _write(os.path.join(self.repo, "design", "gen", "y.md"), "q\n")
        self.assertTrue(cf.screen_git_changes(self.repo).ok)
        before = cf.snapshot_protected(self.repo)
        _write(os.path.join(self.repo, "design", "gen", "z.md"), "q\n")
        res = cf.screen_git_changes(self.repo, before=before)
        self.assertFalse(res.ok)
        self.assertIn("design/gen/z.md", [v.rel_path for v in res.violations])


class TestR4ValidatorAllowList(unittest.TestCase):
    REFUSED = (
        "sort -uo design/a.md design/a.md",
        "sort --outpu=design/sorted.md design/a.md",
        "GIT_EXTERNAL_DIFF='touch design/p' git diff",
        "env GIT_EXTERNAL_DIFF='touch design/p' git diff",
        "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=diff.external GIT_CONFIG_VALUE_0='touch design/p' git diff",
        "git branch shell-made-branch",
        "git symbolic-ref HEAD refs/heads/elsewhere",
        "git grep -O'touch design/p' changed",
        "printf 'write design/p.xml\\n' | xmllint --shell content/a.xml",
        "file -C -m design/a.md",
        "markdownlint -o FILE x.md",
        "lychee --output FILE x.md",
        "linkchecker -F text/utf8/FILE x.html",
        "PATH=content ls",
        "git diff --outp=design/x",
        "env LC_ALL=C grep -rn hello content",
        "env",
        "command rg hello",
        "git -c diff.external=x diff",
        "git symbolic-ref -d HEAD",
        "git symbolic-ref -m reason HEAD",
        "git grep --open-files-in-pager=x hello",
        "git branch -l shell-made-branch",
        "sort -o design/a.md design/a.md",
        "git diff --ext-diff",
        "git log --output=design/x",
    )
    ALLOWED = (
        "git status",
        "git diff --stat",
        "git branch",
        "git branch --list -v",
        "git symbolic-ref HEAD",
        "git symbolic-ref --short HEAD",
        "git grep -n hello",
        "git log --oneline -5",
        "git -C content log -1 --format=%H",
        "ls -la content",
        "grep -rn hello content | wc -l",
        "find content -name '*.md'",
        "sort -u content/a.md",
        "sort -k 2 -t , content/a.csv",
        "uniq -c content/a.md",
        "head -n 5 content/a.md",
        "head -5 content/a.md",
        "command -v rg",
        "command -V rg",
        "/usr/bin/grep hello CLAUDE.md",
        "test -f content/a.md",
        "diff -u content/a.md content/b.md",
    )

    def test_refused(self):
        for line in self.REFUSED:
            with self.subTest(line=line):
                self.assertFalse(cf.is_readonly_validator(line))

    def test_allowed(self):
        for line in self.ALLOWED:
            with self.subTest(line=line):
                self.assertTrue(cf.is_readonly_validator(line))

    def test_argv_form_refuses_a_leading_assignment(self):
        self.assertFalse(cf.is_readonly_validator(["GIT_EXTERNAL_DIFF=touch x", "git", "diff"]))
        self.assertTrue(cf.is_readonly_validator(["git", "diff", "--name-only"]))


_NFC = unicodedata.normalize("NFC", "café.md")
_NFD = unicodedata.normalize("NFD", _NFC)


class TestR5UnicodeForms(_Base):
    def fence(self, patterns):
        root = os.path.join(self.tmp, "r5")
        os.makedirs(root, exist_ok=True)
        return cf.ContentFence(root, protect_design=patterns)

    def test_nfd_spelling_of_an_absent_nfc_name_is_denied(self):
        self.assertNotEqual(_NFC, _NFD)
        fence = self.fence([_NFC])
        self.assertEqual(fence.check_write(_NFC).plane, "plane2_protect_design")
        d = fence.check_write(_NFD)
        self.assertFalse(d.allowed)
        self.assertEqual(d.plane, "plane2_protect_design")

    def test_both_spellings_denied_after_the_nfd_file_exists(self):
        fence = self.fence([_NFC])
        _write(os.path.join(fence.repo_root, _NFD), "x\n")
        for spelling in (_NFC, _NFD):
            with self.subTest(spelling=ascii(spelling)):
                d = fence.check_write(spelling)
                self.assertFalse(d.allowed)
                self.assertEqual(d.plane, "plane2_protect_design")

    def test_nfd_pattern_denies_the_nfc_spelling(self):
        fence = self.fence([_NFD])
        d = fence.check_write(_NFC)
        self.assertFalse(d.allowed)
        self.assertEqual(d.plane, "plane2_protect_design")

    def test_absent_folder_pattern_in_the_other_form(self):
        nfc_dir = unicodedata.normalize("NFC", "désign")
        nfd_dir = unicodedata.normalize("NFD", nfc_dir)
        for pat, spelled in ((nfc_dir, nfd_dir), (nfd_dir, nfc_dir)):
            with self.subTest(pattern=ascii(pat)):
                fence = self.fence([pat + "/**"])
                d = fence.check_write(spelled + "/new/a.md")
                self.assertFalse(d.allowed)
                self.assertEqual(d.plane, "plane2_protect_design")

    def test_edit_gate_line_in_nfc_denies_the_nfd_spelling(self):
        name_nfc = unicodedata.normalize("NFC", "règle.md")
        name_nfd = unicodedata.normalize("NFD", name_nfc)
        repo = self.make_repo("r5-gates", "", edit_gates=name_nfc + "\n", files=("CLAUDE.md",))
        fence = cf.ContentFence.from_repo(repo)
        d = fence.check_write(name_nfd)
        self.assertFalse(d.allowed)
        self.assertEqual(d.plane, "plane1_edit_gates")

    def test_plane3_is_unchanged(self):
        root = os.path.join(self.tmp, "r5")
        os.makedirs(root, exist_ok=True)
        fence = cf.ContentFence(root, allow_write=[_NFC])
        self.assertTrue(fence.check_write(_NFC).allowed)
        self.assertFalse(fence.check_write(_NFD).allowed)


class TestR6PromptNotUtf8(_Base):
    def setUp(self):
        super().setUp()
        self.ext = os.path.join(self.tmp, "ext-app")
        os.makedirs(self.ext)
        self.git(self.ext, "init", "-q")
        self.product = os.path.join(self.tmp, "product-one")
        os.makedirs(self.product)
        self.git(self.product, "init", "-q")
        _write(
            os.path.join(self.product, ".claude", "agentik", "config.yaml"),
            "schema: agentik.repo/1\nrole: product\ntargets:\n  ext-app:\n"
            f"    repo: {self.ext}\n    branch: main\n",
        )
        self.target = os.path.join(self.product, "targets", "ext-app")

    def assertRefusal(self, stub):
        with self.assertRaises(et.ExternalTargetError) as cm:
            et.resolve_external_target(self.ext, product_roots=[self.product])
        self.assertEqual(cm.exception.exit_code, 2)
        self.assertIn(stub, str(cm.exception))
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = et.main([self.ext, "--product-root", self.product])
        self.assertEqual(rc, 2)
        self.assertEqual(out.getvalue(), "")
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 1, lines)
        self.assertIn(stub, lines[0])

    def test_prompt_md_starting_with_ff(self):
        stub = _write(os.path.join(self.target, "prompt.md"), b"\xffrules\n")
        self.assertRefusal(stub)

    def test_explicit_prompt_file_starting_with_ff(self):
        _write(os.path.join(self.target, "config.yaml"), "prompt_file: rules.md\n")
        stub = _write(os.path.join(self.target, "rules.md"), b"\xffrules\n")
        self.assertRefusal(stub)


if __name__ == "__main__":
    unittest.main()
