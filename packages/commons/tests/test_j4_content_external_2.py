"""Row `s3-content-external-postures-2`: the content fence's blocks B1 to B6, R1 to R6.

- R1: `run_foreground_check` ends within its bound plus a fixed grace.
- R2: no process the check started is alive when the call returns, green or red.
- R3: the screen sees a shell-written change to a plane 1 or plane 2 path by every route.
- R4: `is_readonly_validator` is an allow list of exact commands and argument forms.
- R5: planes 1 and 2 match a name in NFC and NFD alike.
- R6: a prompt stub that is not UTF-8 is the exit 2 refusal.

The fix round after the first review, R10 to R15:
- R10: `find`'s expression is judged whatever precedes it, `--` included.
- R11: an option word takes its value as git takes it; the next word is judged, never consumed.
- R12: a string command is judged as `/bin/sh` would run it, or refused.
- R13: the snapshot's record holds the change time.
- R14: pins for each field of the snapshot's record, its folders and a removed path.
- R15: planes 1 and 2 put a name in NFD before the case fold and in NFC after it.

The hardening round after the third review, R19 to R23:
- R19: no table of a git subcommand takes the next word as a value.
- R20: in a table that bounds its operands, every word after the first operand is an operand.
- R21: a `$` inside double quotes refuses the string, a backslash before it or not.
- R22: git's global table holds no `-C`, `--git-dir` or `--work-tree`.
- R23: a backslash inside double quotes escapes the quote for the separator reader.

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
from tests._timing import scaled  # noqa: E402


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
        end = time.monotonic() + scaled(scaled(limit))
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
            self.repo, [sys.executable, "-c", _SETSID_KEEP, pidfile], timeout_sec=scaled(0.5), env=self.env
        )
        wall = time.monotonic() - t0
        self.assertTrue(res.timed_out)
        self.assertEqual(res.returncode, 124)
        self.assertFalse(res.ok)
        self.assertLess(wall, scaled(2.5), "wall %.1fs under a %g s bound" % (wall, scaled(0.5)))
        self.assertIn("started", res.stdout)

    def test_r1_grace_holds_when_the_process_table_cannot_be_read(self):
        pidfile = os.path.join(self.pids_dir, "r1-grace")
        t0 = time.monotonic()
        with mock.patch.object(cf, "_process_table", return_value=[]):
            res = cf.run_foreground_check(
                self.repo, [sys.executable, "-c", _SETSID_KEEP, pidfile], timeout_sec=scaled(0.5), env=self.env
            )
        wall = time.monotonic() - t0
        self.assertTrue(res.timed_out)
        self.assertLess(wall, scaled(2.9), "wall %.1fs with the pipes held" % wall)
        self.assertIn("started", res.stdout)

    def test_r2_setsid_child_with_null_pipes_is_ended_at_the_bound(self):
        pidfile = os.path.join(self.pids_dir, "r2a")
        res = cf.run_foreground_check(
            self.repo, [sys.executable, "-c", _SETSID_NULL, pidfile], timeout_sec=scaled(0.5), env=self.env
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
        # R22 (review 3): `-C` left git's global table; this line was `True` before.
        "git -C content log -1 --format=%H",
        # R9 (s3-content-external-postures-3): a `-<n>` word is refused; `True` before.
        "git log --oneline -5",
    )
    ALLOWED = (
        "git status",
        "git diff --stat",
        "git branch",
        "git branch --list -v",
        "git symbolic-ref HEAD",
        "git symbolic-ref --short HEAD",
        "git grep -n hello",
        "git log --oneline -n 5",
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


class TestR10FindAfterDoubleDash(unittest.TestCase):
    def test_find_expression_after_double_dash_is_judged(self):
        for line in (
            "find -- . -name '*.md' -delete",
            "find -- content -exec touch design/p {} +",
        ):
            with self.subTest(line=line):
                self.assertFalse(cf.is_readonly_validator(line))

    def test_find_without_double_dash_still_allowed(self):
        self.assertTrue(cf.is_readonly_validator("find content -name '*.md'"))
        self.assertTrue(cf.is_readonly_validator("test -f content/a.md"))


class TestR11ValueWordsAsGitTakesThem(unittest.TestCase):
    REFUSED = (
        "git diff -U --output=design/x",
        "git log -1 -U --output=design/x",
        "git show -U --output=design/x",
        "git rev-list -U --output=design/x HEAD",
        "git shortlog -U --output=design/x HEAD",
        "git log -1 --format --output=design/x",
        "git log -1 --min-parents --output=design/x",
        "git log -1 --max-parents --output=design/x",
        # The other words git wrote the file for, run once each against git (build 2's script).
        "git rev-list --format --output=design/x HEAD",
        "git rev-list --min-parents --output=design/x HEAD",
        "git rev-list --max-parents --output=design/x HEAD",
        "git show --format --output=design/x",
        "git show --min-parents --output=design/x",
        "git show --max-parents --output=design/x",
        "git shortlog -n --output=design/x HEAD",
        "git shortlog --committer --output=design/x HEAD",
        # R19 (review 3): a value is taken attached or as `--name=value` alone; `True` before.
        "git log -n 3 --since 2020-01-01",
        # R9 (s3-content-external-postures-3): a cluster, an attached short value and `-<n>` are refused;
        # each `True` before.
        "git shortlog -sn HEAD",
        "git diff -U3",
        "git log -1 -U5 --stat",
        "git log -1 --format=%H",
        "git log -n3 --since=2020-01-01",
    )
    ALLOWED = (
        "git shortlog -s -n HEAD",
        "git diff --unified=3",
        "git log -n 1 --unified=5 --stat",
        "git log -n 1 --format=%H",
        "git log --min-parents=2 --max-parents=3 --oneline",
        "git log -n 3 --since=2020-01-01",
    )

    def test_refused(self):
        for line in self.REFUSED:
            with self.subTest(line=line):
                self.assertFalse(cf.is_readonly_validator(line))

    def test_allowed(self):
        for line in self.ALLOWED:
            with self.subTest(line=line):
                self.assertTrue(cf.is_readonly_validator(line))


class TestR12StringAsShellRunsIt(unittest.TestCase):
    REFUSED = (
        "cat content/a.md#; touch design/p",
        "uniq */a.md",
        "uniq {content,design}/a.md",
        "uniq content/a.md$IFS''design/a.md",
        "sort content/a.md$IFS-odesign/a.md",
        "find .$IFS-name$IFS'*.md'$IFS-delete",
        "git diff HEAD$IFS--output=design/x",
        "git log -1 --format=%H$IFS--output=design/x",
        "sort ?oCLAUDE.md content/a.md",
        "cat content/a.md |& tee design/p",
        "true &| touch design/p",
    )
    ALLOWED = (
        "find content -name '*.md'",
        "grep -rn hello content | wc -l",
        "grep -n '$HOME' content/a.md",
        "grep -n \"a*b\" content/a.md",
        "cat 'content/a b.md'",
        "cat content/a.md#",
    )

    def test_refused(self):
        for line in self.REFUSED:
            with self.subTest(line=line):
                self.assertFalse(cf.is_readonly_validator(line))

    def test_allowed(self):
        for line in self.ALLOWED:
            with self.subTest(line=line):
                self.assertTrue(cf.is_readonly_validator(line))


class _StatView:
    """A stat result with some fields replaced."""

    def __init__(self, st, **over):
        self._st = st
        self._over = over

    def __getattr__(self, name):
        if name in self._over:
            return self._over[name]
        return getattr(self._st, name)


class TestR13R14SnapshotRecord(_Base):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo(
            "record",
            "content:\n  protect_design:\n    - design/**\n  check_timeout_sec: 10\n",
            gitignore="design/gen/\npublic/\n",
            files=("CLAUDE.md", "design/a.md", "content/a.md"),
        )

    def fg(self, cmd):
        return cf.run_foreground_check(self.repo, cmd, timeout_sec=10, env=self.env)

    def assertNamed(self, res, rel):
        self.assertFalse(res.ok, res)
        self.assertIsNotNone(res.screen)
        self.assertIn(rel, [v.rel_path for v in res.screen.violations])

    # R13: a same-size rewrite with its mtime put back.
    def test_r13_hook_rewritten_same_size_mtime_put_back(self):
        _write(os.path.join(self.repo, ".git", "hooks", "pre-commit"), "#!/bin/sh\nexit 0\n")
        res = self.fg(
            "cp -p .git/hooks/pre-commit ../ref-hook && printf '#!/bin/sh\\nexit 1\\n' > "
            ".git/hooks/pre-commit && touch -r ../ref-hook .git/hooks/pre-commit"
        )
        self.assertNamed(res, ".git/hooks/pre-commit")

    def test_r13_ignored_design_file_same_size_mtime_put_back(self):
        _write(os.path.join(self.repo, "design", "gen", "old.md"), "old1\n")
        res = self.fg(
            "cp -p design/gen/old.md ../ref-old && printf 'new1\\n' > design/gen/old.md "
            "&& touch -r ../ref-old design/gen/old.md"
        )
        self.assertNamed(res, "design/gen/old.md")

    def test_r13_controls_pass(self):
        _write(os.path.join(self.repo, "public", "x.html"), "hi\n")
        for cmd in ("git status", "git diff", "git log --oneline", "cat public/x.html && ls public"):
            with self.subTest(cmd=cmd):
                res = self.fg(cmd)
                self.assertTrue(res.ok, (res, res.screen))

    # R14: one field of the record changed alone, through a stat view.
    def screen_with(self, rel, change):
        before = cf.snapshot_protected(self.repo)
        target = os.path.normpath(os.path.join(self.repo, *rel.split("/")))
        real_lstat = os.lstat

        def fake(path, *args, **kwargs):
            st = real_lstat(path, *args, **kwargs)
            if os.path.normpath(os.fspath(path)) == target:
                return _StatView(st, **change(st))
            return st

        with mock.patch.object(cf.os, "lstat", fake):
            res = cf.screen_git_changes(self.repo, before=before)
        return res

    def test_r14_inode_alone(self):
        res = self.screen_with("design/a.md", lambda st: {"st_ino": st.st_ino + 1})
        self.assertFalse(res.ok, res)
        self.assertIn("design/a.md", [v.rel_path for v in res.violations])

    def test_r14_mode_alone(self):
        res = self.screen_with("design/a.md", lambda st: {"st_mode": st.st_mode ^ 0o100})
        self.assertFalse(res.ok, res)
        self.assertIn("design/a.md", [v.rel_path for v in res.violations])

    def test_r14_mtime_alone(self):
        res = self.screen_with("design/a.md", lambda st: {"st_mtime_ns": st.st_mtime_ns + 1000})
        self.assertFalse(res.ok, res)
        self.assertIn("design/a.md", [v.rel_path for v in res.violations])

    def test_r14_stat_view_alone_is_no_change(self):
        res = self.screen_with("design/a.md", lambda st: {})
        self.assertTrue(res.ok, res)

    def test_r14_empty_folder_removed(self):
        os.makedirs(os.path.join(self.repo, "design", "empty"))
        res = self.fg("rmdir design/empty")
        self.assertNamed(res, "design/empty")

    def test_r14_removed_file_is_named(self):
        _write(os.path.join(self.repo, "design", "gen", "x.md"), "q\n")
        res = self.fg("rm design/gen/x.md")
        self.assertNamed(res, "design/gen/x.md")
        how = [v.reason for v in res.screen.violations if v.rel_path == "design/gen/x.md"]
        self.assertIn("removed", how[0])


class TestR15FoldThenCompose(_Base):
    # U+1F80 is alpha with psili and ypogegrammeni; its NFD is alpha, psili, ypogegrammeni.
    PATTERN = "ᾀ.md"
    ODD = "ᾀ.md"
    NFD = "ᾀ.md"

    def fence(self, **kw):
        root = os.path.join(self.tmp, "r15")
        os.makedirs(root, exist_ok=True)
        return cf.ContentFence(root, **kw)

    def test_unnormalized_spelling_denied_where_case_folds(self):
        self.assertEqual(unicodedata.normalize("NFC", self.ODD), self.PATTERN)
        self.assertNotEqual(unicodedata.normalize("NFD", self.ODD), self.ODD)
        for case_sensitive in (False, True):
            fence = self.fence(protect_design=[self.PATTERN], case_sensitive=case_sensitive)
            for spelled in (self.ODD, self.NFD, self.PATTERN):
                with self.subTest(case_sensitive=case_sensitive, spelled=ascii(spelled)):
                    d = fence.check_write(spelled)
                    self.assertFalse(d.allowed)
                    self.assertEqual(d.plane, "plane2_protect_design")

    def test_unnormalized_spelling_denied_by_plane1(self):
        fence = self.fence(edit_gates=[self.PATTERN], case_sensitive=False)
        d = fence.check_write(self.ODD)
        self.assertFalse(d.allowed)
        self.assertEqual(d.plane, "plane1_edit_gates")

    def test_pattern_in_the_odd_order_denies_the_nfc_name(self):
        fence = self.fence(protect_design=[self.ODD], case_sensitive=False)
        self.assertFalse(fence.check_write(self.PATTERN).allowed)


def _review_2_clusters():
    """Review 2's 63 lines: in `log`, `show` and `rev-list`, each diff flag before `n`, and `i`,
    `E` and `F` before `S`, `G`, `I` and `n`, with `--output=` as the next word."""
    lines = []
    for sub, tail in (("log", ""), ("show", ""), ("rev-list", " HEAD")):
        words = ["-" + f + "n" for f in "pRuzawbWs"]
        words += ["-" + f + v for f in "iEF" for v in "SGIn"]
        lines += ["git %s %s --output=design/x%s" % (sub, w, tail) for w in words]
    return tuple(lines)


class TestR16OneLetterInTheRevisionTables(unittest.TestCase):
    # git's revision parser reads `-n`, `-i`, `-E` and `-F` as whole words: a cluster holding one
    # is an unknown word to git, which reads on and opens `--output=` for writing.
    REFUSED = (
        "git log -pn --output=design/a.md",
        "git log -iS --output=CLAUDE.md",
        "git show -pn --output=.git/hooks/pre-commit",
        "git rev-list -pn --output=design/a.md HEAD",
        "git log -pR",
        "git show -sn 3",
        "git rev-list -in 1 HEAD",
        # R19 (review 3): a value is taken attached or as `--name=value` alone; each `True` before.
        "git log -S needle --oneline",
        # R9 (s3-content-external-postures-3): an attached short value, a cluster and `-<n>` are refused;
        # each `True` before.
        "git log -p -n3",
        "git log -n3 --oneline",
        "git log -n3 -i --grep=x",
        "git log -Sneedle -p",
        "git log -Sneedle --oneline",
        "git log -Gp",
        "git log -1 -U5 --stat",
        "git log -M50% -1",
        "git rev-list -n1 HEAD",
        "git shortlog -sn HEAD",
        "git diff -pR",
    )
    ALLOWED = (
        "git show -s",
        # R9 (s3-content-external-postures-3): `-n` takes a digits-only next word, which is never an option;
        # each `False` before (R19).
        "git log -p -n 3",
        "git log -n 3 -i --grep=x",
        "git rev-list -n 1 HEAD",
    )

    def test_the_four_named_lines_are_refused(self):
        for line in self.REFUSED:
            with self.subTest(line=line):
                self.assertFalse(cf.is_readonly_validator(line))

    def test_review_2_clusters_are_refused(self):
        lines = _review_2_clusters()
        self.assertEqual(len(lines), 63)
        for line in lines:
            with self.subTest(line=line):
                self.assertFalse(cf.is_readonly_validator(line))

    def test_one_letter_words_still_allowed(self):
        for line in self.ALLOWED:
            with self.subTest(line=line):
                self.assertTrue(cf.is_readonly_validator(line))


class TestR17QuotedOrEscapedSeparator(unittest.TestCase):
    # `/bin/sh` reads a quoted or escaped `;`, `&` or `|` as a plain character of a word.
    REFUSED = (
        "sort content/a.md ';' test -o design/a.md",
        "sort content/a.md \\; test -o design/a.md",
        'sort content/a.md ";" test -o design/a.md',
        "sort content/a.md '&&' test -o design/a.md",
        "sort content/a.md '||' test -o design/a.md",
        "sort content/a.md '|' test -o design/a.md",
        "sort content/a.md ';' find -o design/a.md",
        "sort content/a.md ';' test -o CLAUDE.md",
        "sort content/a.md ';' test -o .git/hooks/pre-commit",
        "cat a ';' cat b",
        "cat a \\| cat b",
        "cat a \\&\\& cat b",
        "grep -n 'a|b' content/a.md",
        'grep -n "a;b" content/a.md',
    )
    ALLOWED = (
        "grep -rn hello content | wc -l",
        "sort content/a.md ; test -f content/a.md",
        "git status && git diff --stat",
        "cat 'content/a b.md'",
        'grep -n "a b" content/a.md',
    )

    def test_refused(self):
        for line in self.REFUSED:
            with self.subTest(line=line):
                self.assertFalse(cf.is_readonly_validator(line))

    def test_allowed(self):
        for line in self.ALLOWED:
            with self.subTest(line=line):
                self.assertTrue(cf.is_readonly_validator(line))

    def test_list_form_judged_as_before(self):
        self.assertTrue(cf.is_readonly_validator(["grep", "-n", "a|b", "content/a.md"]))
        self.assertTrue(cf.is_readonly_validator(["cat", "a", ";", "cat", "b"]))


class TestR18OtherWhiteSpace(unittest.TestCase):
    # `/bin/sh` splits on space, tab and newline alone: any other white space is part of a word.
    REFUSED = (
        "git branch \xa0",
        "git branch -v \xa0",
        "git branch \u3000",
        "uniq content/a.md \xa0",
        "uniq content/a.md \x0b",
        "cat content/a.md\xa0content/b.md",
        "git branch \x85",
        "git branch \xa0 ",
        "uniq content/a.md \u2028\xa0",
        "git symbolic-ref HEAD \xa0",
        "\x0cgit status",
        "git status\x1f",
    )
    ALLOWED = (
        "  git status  ",
        "\tgit status\t",
        "git status\n",
        "\ngit diff --stat\n",
    )

    def test_refused(self):
        for line in self.REFUSED:
            with self.subTest(line=ascii(line)):
                self.assertFalse(cf.is_readonly_validator(line))

    def test_allowed(self):
        for line in self.ALLOWED:
            with self.subTest(line=ascii(line)):
                self.assertTrue(cf.is_readonly_validator(line))

    def test_list_form_judged_as_before(self):
        self.assertTrue(cf.is_readonly_validator(["cat", "content/a\xa0b.md"]))


class TestR19NoGitTableConsumesAWord(unittest.TestCase):
    # git's own first option pass in `log` and `show` removes words the validator paired with a
    # value word, so no table of a git subcommand takes the next word as a value: a short option
    # takes it attached, a long one as `--name=value`, and an option that would take the next
    # word refuses the command.
    REFUSED = (
        "git log -S --source -S --output=design/a.md",
        "git log -S --quiet -G --output=design/a.md",
        "git show -S --use-mailmap -S --output=design/a.md",
        # The report's six middle words.
        "git log -S -q -S --output=design/a.md",
        "git log -S --quiet -S --output=design/a.md",
        "git show -S --source -S --output=design/a.md",
        "git log -G --use-mailmap -S --output=design/a.md",
        "git show -S --decorate -G --output=design/a.md",
        "git log --grep --no-decorate -S --output=design/a.md",
    )
    # One next-word line for each subcommand table that held a value word.
    NEXT_WORD = (
        "git blame --contents a.md a.md",
        "git branch --sort committerdate",
        "git check-attr --source HEAD diff a.md",
        "git describe --match v1 HEAD",
        "git diff -S needle",
        "git diff --diff-filter M",
        "git for-each-ref --sort refname",
        "git grep -e needle",
        "git grep --max-depth 1 needle",
        "git log --grep word",
        "git ls-files -x a.md",
        "git ls-files --exclude a.md",
        "git ls-tree --format x HEAD",
        "git name-rev --refs main HEAD",
        "git rev-list --max-count 1 HEAD",
        "git rev-parse --git-path hooks",
        "git shortlog --group author HEAD",
        "git show -S needle",
        "git show --author a",
    )
    # R9 (s3-content-external-postures-3): the next word of `-n` and of blame's `-L` is taken where it is
    # digits (a line range for `-L`), which is never an option; each `False` before.
    DIGITS_NEXT_WORD = (
        "git blame -L 1,3 a.md",
        "git log -n 3",
        "git rev-list -n 1 HEAD",
    )
    PINS = (
        "git log --grep=word --author=a",
    )
    # R9 (s3-content-external-postures-3): an attached short value and `-<n>` are refused; each `True` before.
    ATTACHED = (
        "git log -Sword",
        "git log -n3",
        "git log -3",
    )

    def test_refused(self):
        for line in self.REFUSED:
            with self.subTest(line=line):
                self.assertFalse(cf.is_readonly_validator(line))

    def test_next_word_value_refused_in_every_table(self):
        for line in self.NEXT_WORD:
            with self.subTest(line=line):
                self.assertFalse(cf.is_readonly_validator(line))

    def test_list_form_judged_as_a_string(self):
        self.assertFalse(cf.is_readonly_validator(["git", "log", "-S", "--source", "-S", "--output=design/a.md"]))
        # R9 (s3-content-external-postures-3): `False` before.
        self.assertTrue(cf.is_readonly_validator(["git", "log", "-n", "3"]))

    def test_attached_and_equals_values_allowed(self):
        for line in self.PINS + self.DIGITS_NEXT_WORD:
            with self.subTest(line=line):
                self.assertTrue(cf.is_readonly_validator(line))

    def test_attached_values_refused(self):
        for line in self.ATTACHED:
            with self.subTest(line=line):
                self.assertFalse(cf.is_readonly_validator(line))


class TestR20OperandsBoundedWhateverTheyBeginWith(unittest.TestCase):
    # `uniq` stops reading options at its first operand: a word after it is its output file.
    REFUSED = (
        "uniq content/a.md -c",
        "uniq content/a.md -f/../design/a.md",
        "uniq content/a.md --count",
        "cat content/a.md | uniq - -c",
    )
    ALLOWED = (
        "uniq -c content/a.md",
        "uniq -c -f 1 content/a.md",
        "cat content/a.md | uniq -c -",
        "git symbolic-ref --short HEAD",
    )

    def test_refused(self):
        for line in self.REFUSED:
            with self.subTest(line=line):
                self.assertFalse(cf.is_readonly_validator(line))

    def test_each_option_word_after_the_operand_refused(self):
        # The sweep `uniq content/a.md <word>` over uniq's option letters, its two-letter
        # clusters and its long options: uniq wrote a file named as the word for 65 lines, each
        # one of these.
        letters = "cdiuDzfs"
        words = ["-" + a for a in letters] + ["-" + a + b for a in letters for b in letters]
        words += ["--" + n for n in (
            "count repeated ignore-case unique zero-terminated all-repeated group "
            "skip-fields skip-chars check-chars"
        ).split()]
        self.assertEqual(len(words), 82)
        for word in words:
            with self.subTest(word=word):
                self.assertFalse(cf.is_readonly_validator("uniq content/a.md " + word))

    def test_list_form_judged_as_a_string(self):
        self.assertFalse(cf.is_readonly_validator(["uniq", "content/a.md", "-c"]))

    def test_options_before_the_operand_allowed(self):
        for line in self.ALLOWED:
            with self.subTest(line=line):
                self.assertTrue(cf.is_readonly_validator(line))


class TestR21DollarInDoubleQuotes(unittest.TestCase):
    # Inside double quotes `/bin/sh` removes a backslash before `$`, where the reader keeps it.
    REFUSED = (
        'cat "a\\$b"',
        'sort -k "\\$HOME" a',
    )

    def test_refused(self):
        for line in self.REFUSED:
            with self.subTest(line=line):
                self.assertFalse(cf.is_readonly_validator(line))

    def test_other_backslashes_in_double_quotes_judged_as_before(self):
        self.assertTrue(cf.is_readonly_validator('grep -n "a\\\\b" content/a.md'))
        self.assertTrue(cf.is_readonly_validator("grep -n '\\$HOME' content/a.md"))


class TestR22GitPointedElsewhere(unittest.TestCase):
    # `-C`, `--git-dir` and `--work-tree` point git at a configuration the fence does not protect.
    REFUSED = (
        "git -C content/x status",
        "git --git-dir=content/x status",
        "git --git-dir content/x status",
        "git --work-tree=content status",
        "git --work-tree content status",
        "git -Ccontent/x status",
    )

    def test_refused(self):
        for line in self.REFUSED:
            with self.subTest(line=line):
                self.assertFalse(cf.is_readonly_validator(line))

    def test_list_form_judged_as_a_string(self):
        self.assertFalse(cf.is_readonly_validator(["git", "-C", "content/x", "status"]))

    def test_other_global_options_allowed(self):
        self.assertTrue(cf.is_readonly_validator("git --no-pager -P status"))


class TestR23BackslashQuoteInDoubleQuotes(unittest.TestCase):
    def test_escaped_quote_then_separator_refused(self):
        # `"a\";b"` is one word to `/bin/sh`; read with the backslash as a plain character, the
        # `;` would stand outside the quotes.
        self.assertFalse(cf.is_readonly_validator('cat "a\\";b"'))

    # Row s3-content-external-postures-3, R11: the class, not the one line. Each string is one
    # word to `/bin/sh` holding a separator; a reader that takes a backslash inside double quotes
    # as a plain character, or that skips the character after a backslash without judging it,
    # answers True for one of them.
    ESCAPED_QUOTE_THEN_SEPARATOR = (
        'cat "a\\";b"',
        'cat "a\\"|b"',
        'cat "a\\"||b"',
        'cat "a\\"&&b"',
        'cat "a\\"&b"',
        'cat "a\\"; b"',
        'grep "x\\";y" content/a.md',
        'cat content/a.md "a\\";b"',
        'cat "x" "a\\";b"',
    )
    ESCAPED_SEPARATOR = (
        'cat "a\\;b"',
        'cat "a\\|b"',
        'cat "a\\&b"',
        'cat a\\;b',
        'cat a\\|b',
        'cat a\\&b',
    )

    def test_escaped_quote_then_separator_refused_in_each_form(self):
        for text in self.ESCAPED_QUOTE_THEN_SEPARATOR:
            with self.subTest(text=text):
                self.assertTrue(cf._separator_in_a_word(text), text)
                self.assertFalse(cf.is_readonly_validator(text), text)

    def test_escaped_separator_refused(self):
        for text in self.ESCAPED_SEPARATOR:
            with self.subTest(text=text):
                self.assertTrue(cf._separator_in_a_word(text), text)
                self.assertFalse(cf.is_readonly_validator(text), text)

    def test_escaped_backslash_then_dollar_refused(self):
        # Review 4's surviving mutant of the same reader family (N6): `\\\$` in double quotes.
        for text in (r'cat "a\\\$b"', r'sort -k "\\\$HOME" a'):
            with self.subTest(text=text):
                self.assertFalse(cf.is_readonly_validator(text), text)

    def test_pins_still_true(self):
        # The reader refuses no plain quoted word.
        for text in ('cat "a b"', "cat 'a b'", 'cat "a\\"b"', "cat content/a.md"):
            with self.subTest(text=text):
                self.assertFalse(cf._separator_in_a_word(text), text)


if __name__ == "__main__":
    unittest.main()
