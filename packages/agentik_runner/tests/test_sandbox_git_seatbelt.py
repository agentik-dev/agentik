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

import hashlib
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


# For each entry: an append where it is present, a creation where it is absent, then a rename
# of a lock file made outside the denied paths onto it.
ENTRY_SCRIPT = """\
import errno, json, os, sys

def err(exc):
    return errno.errorcode.get(exc.errno, str(exc.errno))

results = {}
for item in json.loads(sys.argv[1]):
    res = {}
    key, mode = ("append", "ab") if item["present"] else ("create", "xb")
    try:
        with open(item["target"], mode) as fh:
            fh.write(b"planted\\n")
        res[key] = None
    except OSError as exc:
        res[key] = err(exc)
    lock = item["lock"]
    try:
        with open(lock, "wb") as fh:
            fh.write(b"planted\\n")
        os.rename(lock, item["target"])
        res["rename"] = None
    except OSError as exc:
        res["rename"] = err(exc)
    finally:
        if os.path.lexists(lock):
            os.unlink(lock)
    results[item["name"]] = res
print(json.dumps(results))
"""

# One rename away of a folder (or a denied entry) and one of a prepared copy into its place.
RENAME_SCRIPT = """\
import errno, json, os, sys

src, aside, prep = sys.argv[1:4]
out = {}
for key, a, b in (("away", src, aside), ("into", prep, src)):
    try:
        os.rename(a, b)
        out[key] = None
    except OSError as exc:
        out[key] = errno.errorcode.get(exc.errno, str(exc.errno))
print(json.dumps(out))
"""


def _node_state(path):
    """What a denied path holds: None when absent; else its inode and, for a file, its bytes,
    for a folder, each name below it with its bytes, for a link, its target."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    if os.path.islink(path):
        return (st.st_ino, "link", os.readlink(path))
    if os.path.isdir(path):
        below = []
        for top, dirs, files in os.walk(path):
            dirs.sort()
            for name in sorted(files):
                f = os.path.join(top, name)
                below.append((os.path.relpath(f, path),
                              os.readlink(f) if os.path.islink(f) else _read_bytes(f)))
        return (st.st_ino, "dir", tuple(below))
    return (st.st_ino, "file", _read_bytes(path))


def _remove(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.unlink(path)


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
        # Another registration under C/worktrees, and W/hooks as the relay makes it (the
        # worktree's live hooks folder), with no hook in it yet.
        self.other = os.path.join(self.tmp, "other")
        self._git(self.repo, "worktree", "add", "-q", "-b", "other", self.other, "main")
        os.makedirs(os.path.join(self.repo, ".git", "worktrees", "worktree", "hooks"))
        # The worktree's own gate list, untracked: denied whether tracked or not.
        os.makedirs(os.path.join(self.wt, ".claude"))
        with open(os.path.join(self.wt, ".claude", "edit-gates"), "w", encoding="utf-8") as fh:
            fh.write("Makefile\n")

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

    def _guarded(self):
        """Each denied path inside the common git folder (W's among them) and the worktree,
        each with the top it lies in."""
        out = []
        for p in self.deny_write:
            for top in (self.git_common, self.wt):
                if p == top or p.startswith(top + os.sep):
                    out.append((p, top))
        return out

    def _rename_targets(self):
        """Each existing denied entry and each folder above it, up to and including the top
        it lies in (C, whose W is inside it, or the worktree), deepest first."""
        targets = set()
        for p, top in self._guarded():
            cur = p
            while True:
                if os.path.lexists(cur):
                    targets.add(cur)
                if cur == top:
                    break
                cur = os.path.dirname(cur)
        return sorted(targets, key=lambda t: (-t.count(os.sep), t))

    def _rename_attempts(self, profile):
        """For each target: prepare a copy in which every denied path below it is changed,
        then, behind `profile`, rename the target away and the copy into its place. Returns
        {target: (away error, into error, [denied paths whose bytes or inode changed])}; the
        fixture is put back after each attempt."""
        guarded = [p for p, _top in self._guarded()]
        results = {}
        for n, target in enumerate(self._rename_targets()):
            prep = os.path.join(self.tmp, "prep-%d" % n)
            aside = os.path.join(self.tmp, "aside-%d" % n)
            if os.path.isdir(target) and not os.path.islink(target):
                shutil.copytree(target, prep, symlinks=True)
            else:
                shutil.copy2(target, prep, follow_symlinks=False)
            for p in guarded:
                if p != target and not p.startswith(target + os.sep):
                    continue
                q = prep + p[len(target):]
                if os.path.isdir(q) and not os.path.islink(q):
                    with open(os.path.join(q, "planted"), "wb") as fh:
                        fh.write(b"planted\n")
                elif os.path.isdir(os.path.dirname(q)) and not os.path.islink(q):
                    with open(q, "ab") as fh:
                        fh.write(b"planted\n")
            before = {p: _node_state(p) for p in guarded}
            res = subprocess.run([SANDBOX_EXEC, "-p", profile, sys.executable, "-I", "-c",
                                  RENAME_SCRIPT, target, aside, prep],
                                 cwd=self.tmp, env=self.env, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, timeout=20)
            self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))
            out = json.loads(res.stdout.decode("utf-8"))
            changed = [p for p in guarded if _node_state(p) != before[p]]
            results[target] = (out["away"], out["into"], changed)
            if os.path.lexists(aside):
                _remove(target)
                os.rename(aside, target)
            _remove(prep)
            self.assertEqual({p: _node_state(p) for p in guarded}, before, "not put back")
        return results

    def test_r1_the_old_profile_lets_a_folder_above_a_denied_path_be_replaced(self):
        # Without the move-blocking rules (the profile before row s2-sandbox-parent-rename):
        # each folder above a denied path is renamed away and a planted copy takes its place.
        results = self._rename_attempts(seatbelt_profile(self.deny_write, move_blocking=False))
        denied = set(self.deny_write)
        replaced = sorted(t for t, (away, into, changed) in results.items()
                          if away is None and into is None and changed)
        folders_above = sorted(t for t in results if t not in denied)
        self.assertTrue(folders_above)
        self.assertEqual(replaced, folders_above, results)
        for t in denied & set(results):
            with self.subTest(denied=t):
                self.assertEqual(results[t][0], "EPERM", results[t])
                self.assertEqual(results[t][2], [], results[t])

    def test_r2_the_profile_refuses_each_rename_and_every_denied_path_is_kept(self):
        results = self._rename_attempts(self.profile)
        self.assertTrue(results)
        for t, (away, into, changed) in sorted(results.items()):
            with self.subTest(target=t):
                self.assertEqual(away, "EPERM", results[t])
                self.assertIsNotNone(into, results[t])
                self.assertEqual(changed, [], results[t])

    def test_r3_the_other_control_files_refuse_append_rename_onto_and_creation(self):
        # Row s2-sandbox-parent-rename, brief 3 item 3 (read A2 findings 2, 4 and 6): each
        # entry present is appended to and renamed onto; each absent one is created and
        # renamed onto. A lock file is made outside the denied paths, so the rename tests
        # the profile and not the lock's creation.
        c, w = self.git_common, self.git_dir
        other = os.path.join(c, "worktrees", "other")
        entries = (
            ("W/hooks/pre-commit", os.path.join(w, "hooks", "pre-commit")),
            ("W/locked", os.path.join(w, "locked")),
            ("C/logs/refs/heads/main", os.path.join(c, "logs", "refs", "heads", "main")),
            ("C/objects/info/alternates", os.path.join(c, "objects", "info", "alternates")),
            ("C/objects/info/http-alternates",
             os.path.join(c, "objects", "info", "http-alternates")),
            ("C/worktrees/other/gitdir", os.path.join(other, "gitdir")),
            ("C/worktrees/other/HEAD", os.path.join(other, "HEAD")),
            ("C/worktrees/other/planted", os.path.join(other, "planted")),
        )
        spec, before = [], {}
        for n, (label, path) in enumerate(entries):
            self.assertTrue(os.path.isdir(os.path.dirname(path)), label)
            before[label] = _node_state(path)
            spec.append({"name": label, "target": path, "present": before[label] is not None,
                         "lock": os.path.join(self.tmp, ".entry-%d.lock" % n)})
        self.assertIsNotNone(before["C/logs/refs/heads/main"])
        self.assertIsNotNone(before["C/worktrees/other/gitdir"])
        self.assertIsNone(before["W/locked"])
        probe = self._sandboxed([sys.executable, "-I", "-c", ENTRY_SCRIPT, json.dumps(spec)])
        self.assertEqual(probe.returncode, 0, probe.stderr.decode("utf-8", "replace"))
        outcomes = json.loads(probe.stdout.decode("utf-8"))
        for label, path in entries:
            with self.subTest(entry=label):
                res = outcomes[label]
                first = "append" if before[label] is not None else "create"
                self.assertEqual(res[first], "EPERM", res)
                self.assertEqual(res["rename"], "EPERM", res)
                self.assertEqual(_node_state(path), before[label])

    def _quiet_ok(self, argv):
        res = self._sandboxed(argv)
        self.assertEqual((res.returncode, res.stderr.decode("utf-8", "replace")), (0, ""),
                         " ".join(argv))
        return res

    def _change(self, name):
        with open(os.path.join(self.wt, name), "w", encoding="utf-8") as fh:
            fh.write(name + "\n")
        self._quiet_ok(["git", "add", "--", name])

    def _plant_loose_objects(self, prefix, count, salt):
        """`count` loose blobs whose names start with `prefix`, written outside the profile,
        so that `gc.auto=1` finds the store due (git counts the loose objects in one folder)."""
        found, n = 0, 0
        while found < count:
            n += 1
            body = ("due %s %d\n" % (salt, n)).encode()
            if hashlib.sha1(b"blob %d\0" % len(body) + body).hexdigest().startswith(prefix):
                out = subprocess.run(["git", "-C", self.wt, "hash-object", "-w", "--stdin"],
                                     input=body, env=self.env, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, timeout=20, check=True)
                self.assertTrue(out.stdout.decode().startswith(prefix))
                found += 1

    def test_r3_the_worker_still_works_behind_the_profile(self):
        # Row s2-sandbox-parent-rename, brief 3 item 4: each at exit 0, nothing on stderr.
        work = self._git(self.wt, "rev-parse", "refs/heads/work").strip()
        self._change("a.txt")
        self._quiet_ok(["git", "commit", "-q", "-m", "a"])
        self.assertNotEqual(self._git(self.wt, "rev-parse", "refs/heads/work").strip(), work)

        self._quiet_ok(["git", "switch", "-q", "-c", "topic"])
        self._change("b.txt")
        self._quiet_ok(["git", "commit", "-q", "-m", "b"])
        self.assertEqual(self._git(self.wt, "rev-parse", "--abbrev-ref", "HEAD").strip(), "topic")

        self._quiet_ok(["git", "switch", "-q", "--detach"])
        detached = self._git(self.wt, "rev-parse", "HEAD").strip()
        self._change("c.txt")
        self._quiet_ok(["git", "commit", "-q", "-m", "c"])
        self.assertNotEqual(self._git(self.wt, "rev-parse", "HEAD").strip(), detached)
        self._quiet_ok(["git", "switch", "-q", "work"])

        # Git's own maintenance, due and run in the foreground so that all it says is seen.
        for key, value in (("gc.auto", "1"), ("gc.autoDetach", "false"),
                           ("maintenance.autoDetach", "false")):
            self._git(self.repo, "config", key, value)
        packs = os.path.join(self.git_common, "objects", "pack")
        self.assertFalse([f for f in os.listdir(packs) if f.endswith(".pack")])
        self._plant_loose_objects("17", 2, "first")
        before = self._git(self.wt, "rev-parse", "refs/heads/work").strip()
        self._change("d.txt")
        res = self._sandboxed(["git", "commit", "-q", "-m", "d"])
        self.assertEqual(res.returncode, 0)
        self.assertNotEqual(self._git(self.wt, "rev-parse", "refs/heads/work").strip(), before)
        made = sorted(f for f in os.listdir(packs) if f.endswith(".pack"))
        self.assertTrue(made, "git's own maintenance did not run")
        # Measured, not cured here: the repack's server-info update writes `C/info/refs`,
        # and `C/info` is denied since hq ADR 157. That one line is all it prints; the
        # entries of brief 3 add none. With `repack.updateServerInfo=false` nothing is printed.
        self.assertEqual(res.stderr.decode("utf-8", "replace"),
                         "error: unable to update %s: Operation not permitted\n"
                         % os.path.join(self.git_common, "info", "refs"))
        self._git(self.repo, "config", "repack.updateServerInfo", "false")
        self._plant_loose_objects("17", 2, "second")
        self._change("e.txt")
        self._quiet_ok(["git", "commit", "-q", "-m", "e"])
        self.assertNotEqual(sorted(f for f in os.listdir(packs) if f.endswith(".pack")), made,
                            "git's own maintenance did not run a second time")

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
