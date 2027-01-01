"""Empirical macOS Seatbelt test for a worker's git `denyWrite` list (hq ADR 157).

The profile here is a stand-in written for this test, and Claude Code itself was not run. It is
`(version 1)(allow default)`, one `(deny file-write* (subpath "<p>"))` rule for each
`denyWrite` entry, and the move-blocking rules of Anthropic's sandbox-runtime (Apache-2.0),
`src/sandbox/macos-sandbox-utils.ts` at commit 47408b199, `generateMoveBlockingRules`,
written anew here: for each denied path, `(deny file-write-unlink file-write-create ...)` on
the path and on the literal path of each folder above it. That the installed Claude Code
compiles `denyWrite` with that code is likely and not measured (row I5, one run by the owner's
hand). In a linked worktree on branch `work`, `git add` and `git commit` must still exit 0 and
advance `refs/heads/work`, while direct appends, lock-file renames, `git config
core.fsmonitor`, `git update-ref refs/heads/main` and `git tag` are refused.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from agentik_runner import sandbox_settings as ss

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
COMMON_ENTRIES = (
    "hooks", "config", "config.worktree", "info", "packed-refs", "HEAD",
    "refs/heads/main", "refs/tags",
)
WORKTREE_ENTRIES = ("config", "config.worktree", "commondir", "gitdir")
DIR_ENTRIES = frozenset(("hooks", "info", "refs/tags"))

PROBE_SCRIPT = """\
import errno, json, os, sys

spec = json.loads(sys.argv[1])
results = {}
for item in spec:
    name = item["name"]
    target = item["target"]
    lock = item["lock"]
    append_err = None
    try:
        with open(target, "ab") as fh:
            fh.write(b"\\n# probe\\n")
    except OSError as exc:
        append_err = errno.errorcode.get(exc.errno, str(exc.errno))

    rename_err = None
    made_lock = False
    try:
        with open(lock, "wb") as fh:
            fh.write(b"# probe lock\\n")
        made_lock = True
        os.replace(lock, target)
    except OSError as exc:
        rename_err = errno.errorcode.get(exc.errno, str(exc.errno))
    finally:
        if made_lock and os.path.lexists(lock):
            try:
                os.unlink(lock)
            except OSError:
                pass
    results[name] = {"append": append_err, "rename": rename_err}
print(json.dumps(results))
"""


# The source of the move-blocking rules below (the module's text names what they hold).
MOVE_BLOCKING_SOURCE = ("sandbox-runtime src/sandbox/macos-sandbox-utils.ts at 47408b199, "
                        "generateMoveBlockingRules")


def _ancestors(path):
    """Each folder above `path`, nearest first, up to and not including `/`."""
    out = []
    cur = os.path.dirname(path)
    while cur not in ("/", ""):
        out.append(cur)
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return out


def seatbelt_profile(deny_write, move_blocking=True):
    """The stand-in profile: allow all, deny writes under each path, and with `move_blocking`
    the rules of MOVE_BLOCKING_SOURCE, so that neither a denied path nor a folder above it can
    be renamed away, unlinked or made anew."""
    rules = ['(deny file-write* (subpath "%s"))' % p for p in deny_write]
    if move_blocking:
        for p in deny_write:
            rules.append('(deny file-write-unlink file-write-create (subpath "%s"))' % p)
            for a in _ancestors(p):
                rules.append('(deny file-write-unlink file-write-create (literal "%s"))' % a)
    return "(version 1)(allow default)\n" + "\n".join(rules) + "\n"


def _read_bytes(path):
    with open(path, "rb") as fh:
        return fh.read()


def _seatbelt_skip_reason():
    if not os.access(SANDBOX_EXEC, os.X_OK):
        return "%s is absent or not executable" % SANDBOX_EXEC
    out = subprocess.run([SANDBOX_EXEC, "-p", "(version 1)(allow default)", "/usr/bin/true"],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if out.returncode != 0:
        detail = out.stderr.decode("utf-8", "replace").strip() or ("exit %d" % out.returncode)
        return "sandbox-exec cannot apply a trivial profile: %s" % detail
    return None


class WorkerGitSeatbeltTest(unittest.TestCase):
    def setUp(self):
        why = _seatbelt_skip_reason()
        if why:
            self.skipTest(why)
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="sandbox-git-seatbelt-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.state = os.path.join(self.tmp, "state")
        self.repo = os.path.join(self.tmp, "repo")
        self.wt = os.path.join(self.tmp, "worktree")
        for d in (self.home, self.state, self.repo):
            os.makedirs(d)
        self.env = {
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "HOME": self.home,
            "TMPDIR": self.tmp,
            "LANG": "C",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_AUTHOR_NAME": "Sandbox Worker",
            "GIT_AUTHOR_EMAIL": "worker",
            "GIT_COMMITTER_NAME": "Sandbox Worker",
            "GIT_COMMITTER_EMAIL": "worker",
        }
        self._git(self.repo, "init", "-q", "-b", "main")
        readme = os.path.join(self.repo, "README.md")
        with open(readme, "w", encoding="utf-8") as fh:
            fh.write("seed\n")
        self._git(self.repo, "add", "--", "README.md")
        self._git(self.repo, "commit", "-q", "-m", "initial")
        self._git(self.repo, "worktree", "add", "-q", "-b", "work", self.wt, "main")

        self.git_dir = os.path.realpath(
            self._git(self.wt, "rev-parse", "--absolute-git-dir").strip())
        raw_common = self._git(self.wt, "rev-parse", "--git-common-dir").strip()
        if not os.path.isabs(raw_common):
            raw_common = os.path.join(self.wt, raw_common)
        self.git_common = os.path.realpath(raw_common)
        tracked = [p for p in self._git(self.wt, "ls-files").splitlines() if p]
        compiled = ss.compile(
            self.wt, patterns=[], files=tracked, state_dir=self.state,
            git_dir=self.git_dir, git_common_dir=self.git_common,
        )
        self.deny_write = compiled.settings["sandbox"]["filesystem"]["denyWrite"]
        self.profile = seatbelt_profile(self.deny_write)

    def _git(self, cwd, *args):
        out = subprocess.run(["git", "-C", cwd, *args], env=self.env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        if out.returncode != 0:
            self.fail("git %s failed (%d): %s"
                      % (" ".join(args), out.returncode, out.stderr.decode("utf-8", "replace")))
        return out.stdout.decode("utf-8")

    def _sandboxed(self, argv, cwd=None):
        return subprocess.run([SANDBOX_EXEC, "-p", self.profile, *argv],
                              cwd=cwd or self.wt, env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)

    def test_r8_worker_add_and_commit_succeed_while_protected_git_entries_fail(self):
        # (a) git add and git commit on the worker's branch succeed and advance refs/heads/work.
        before_work = self._git(self.wt, "rev-parse", "refs/heads/work").strip()
        before_main = self._git(self.wt, "rev-parse", "refs/heads/main").strip()
        note = os.path.join(self.wt, "worker.txt")
        with open(note, "w", encoding="utf-8") as fh:
            fh.write("built in worktree\n")
        add_res = self._sandboxed(["git", "add", "--", "worker.txt"])
        self.assertEqual(add_res.returncode, 0, add_res.stderr.decode("utf-8", "replace"))
        commit_res = self._sandboxed(["git", "commit", "-q", "-m", "worker change"])
        self.assertEqual(commit_res.returncode, 0, commit_res.stderr.decode("utf-8", "replace"))
        after_work = self._git(self.wt, "rev-parse", "refs/heads/work").strip()
        self.assertNotEqual(after_work, before_work)

        # (b) Every denied git entry and the worktree's .git pointer refuses direct append
        # and lock-file rename, leaving its bytes unchanged.
        items = [("worktree/.git", os.path.join(self.wt, ".git"), False)]
        for rel in COMMON_ENTRIES:
            items.append(("common/" + rel, os.path.join(self.git_common, rel),
                          rel in DIR_ENTRIES))
        for rel in WORKTREE_ENTRIES:
            items.append(("gitdir/" + rel, os.path.join(self.git_dir, rel), False))

        snapshots = {}
        probe_spec = []
        for idx, (label, path, is_dir) in enumerate(items):
            if is_dir:
                os.makedirs(path, exist_ok=True)
                target = os.path.join(path, "probe-entry")
                # Place the lock file in the parent outside the denied directory so creating
                # the lock succeeds and the rename onto `<dir>/probe-entry` tests Seatbelt.
                lock = os.path.join(os.path.dirname(path), ".probe-%d.lock" % idx)
            else:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                target = path
                lock = path + ".lock"
            snapshots[label] = (
                target,
                _read_bytes(target) if os.path.isfile(target) else None,
            )
            probe_spec.append({"name": label, "target": target, "lock": lock})

        probe = self._sandboxed([sys.executable, "-I", "-c", PROBE_SCRIPT, json.dumps(probe_spec)])
        self.assertEqual(probe.returncode, 0, probe.stderr.decode("utf-8", "replace"))
        outcomes = json.loads(probe.stdout.decode("utf-8"))
        for label, _path, _is_dir in items:
            with self.subTest(entry=label):
                res = outcomes[label]
                self.assertEqual(res["append"], "EPERM",
                                 "%s direct append did not fail with EPERM: %r" % (label, res))
                self.assertEqual(res["rename"], "EPERM",
                                 "%s lock rename did not fail with EPERM: %r" % (label, res))
                target, before_bytes = snapshots[label]
                after_bytes = _read_bytes(target) if os.path.isfile(target) else None
                self.assertEqual(after_bytes, before_bytes)

        # High-level git mutations against config, main, and tags all exit non-zero.
        config_before = _read_bytes(os.path.join(self.git_common, "config"))
        for cmd in (
            ["git", "config", "core.fsmonitor", "/usr/bin/true"],
            ["git", "update-ref", "refs/heads/main", "HEAD"],
            ["git", "tag", "t"],
        ):
            with self.subTest(cmd=cmd):
                res = self._sandboxed(cmd)
                self.assertNotEqual(res.returncode, 0, " ".join(cmd))
        self.assertEqual(_read_bytes(os.path.join(self.git_common, "config")), config_before)
        self.assertEqual(self._git(self.wt, "rev-parse", "refs/heads/main").strip(), before_main)
        self.assertEqual(self._git(self.wt, "tag", "-l").strip(), "")


if __name__ == "__main__":
    unittest.main()
