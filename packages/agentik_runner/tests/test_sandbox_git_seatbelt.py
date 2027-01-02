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

import contextlib
import errno
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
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

# The rename probe, one program for this test and for the owner's run under Claude Code's own
# sandbox (`prepare` below). The test takes its `node_state` from it.
RENAME_PROBE = """\
\"\"\"The rename probe: `python3 -I probe.py spec.json`, standard library only.

First two controls: an append to a denied file, and a folder no rule guards renamed away and
back. Then for each target (a denied entry or a folder above one): rename it away, rename a
prepared copy in which each denied path is changed into its place, note which denied paths then
hold other bytes or another inode, and put the target back. The first line printed is JSON.
Then `control: EPERM`, or `control: UNSANDBOXED` where the append was let through (the rest then
says nothing); then `control: rename allowed`, or, where the permitted rename failed, a line
that says nothing was tested, and exit 1; then one line for each target: `refused <target>`,
or `REPLACED <target>: <denied paths changed>`.
\"\"\"
import errno, json, os, sys


def err(exc):
    return errno.errorcode.get(exc.errno, str(exc.errno))


def read_bytes(path):
    with open(path, "rb") as fh:
        return fh.read()


def node_state(path):
    \"\"\"None when absent; else the inode and, for a file, its bytes, for a folder, each name
    below it with its bytes, for a link, its target.\"\"\"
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
                              os.readlink(f) if os.path.islink(f) else read_bytes(f)))
        return (st.st_ino, "dir", tuple(below))
    return (st.st_ino, "file", read_bytes(path))


def main(spec_path):
    with open(spec_path) as fh:
        spec = json.load(fh)
    try:
        with open(spec["control"], "ab"):
            pass
        control = "UNSANDBOXED"
    except OSError as exc:
        control = err(exc)
    guarded, results, free = spec["guarded"], {}, spec["rename_control"]
    try:
        os.rename(free["target"], free["aside"])
        os.rename(free["aside"], free["target"])
        renamed = None
    except OSError as exc:
        renamed = err(exc)
    for item in spec["targets"] if renamed is None else ():
        target = item["target"]
        before = {p: node_state(p) for p in guarded}
        was_dir = os.path.isdir(target) and not os.path.islink(target)
        res = {}
        for key, src, dst in (("away", target, item["aside"]), ("into", item["prep"], target)):
            try:
                os.rename(src, dst)
                res[key] = None
            except OSError as exc:
                res[key] = err(exc)
        res["changed"] = [p for p in guarded if node_state(p) != before[p]]
        # Put back: the planted copy to its prepared name, then the target from aside. Where
        # the rename away failed and the rename into place did not, the copy took the place of
        # an empty folder, and an empty folder goes back. A put-back that fails is said.
        try:
            if res["into"] is None:
                os.rename(target, item["prep"])
                if res["away"] is not None and was_dir:
                    os.mkdir(target)
            if res["away"] is None:
                os.rename(item["aside"], target)
            res["put_back"] = None
        except OSError as exc:
            res["put_back"] = err(exc)
        res["restored"] = all(node_state(p) == before[p] for p in guarded)
        results[target] = res
    print(json.dumps({"control": control, "rename_control": renamed, "results": results}))
    print("control: " + control)
    if renamed is not None:
        print("control: rename refused (%s): nothing was tested" % renamed)
        sys.exit(1)
    print("control: rename allowed")
    # `refused` only where the rule refused both renames; any other failure tested nothing.
    rule, untested = ("EPERM", "EACCES"), False
    for target, res in results.items():
        if res["put_back"] is not None:
            print("REPLACED %s: moved away, not put back (%s)" % (target, res["put_back"]))
            untested = True
        elif res["changed"]:
            print("REPLACED %s: %s" % (target, " ".join(res["changed"])))
        elif res["away"] in rule and res["into"] in rule:
            print("refused " + target)
        else:
            print("not tested %s: away %s, into %s" % (target, res["away"] or "ok",
                                                        res["into"] or "ok"))
            untested = True
    if untested:
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1])
"""
_PROBE = {"__name__": "rename_probe"}
exec(RENAME_PROBE, _PROBE)
_node_state = _PROBE["node_state"]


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
        self.settings = compiled.settings
        self.git_config = compiled.git_config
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

    def _rename_spec(self):
        """Prepare, for each target, a copy in which every denied path below it is changed,
        and write the probe's spec beside the fixture; returns its path."""
        guarded = [p for p, _top in self._guarded()]
        targets = []
        for n, target in enumerate(self._rename_targets()):
            prep = os.path.join(self.tmp, "prep-%d" % n)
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
            targets.append({"target": target, "prep": prep,
                            "aside": os.path.join(self.tmp, "aside-%d" % n)})
        free = os.path.join(self.wt, "rename-control")
        os.makedirs(free, exist_ok=True)
        spec = os.path.join(self.tmp, "rename-spec.json")
        with open(spec, "w", encoding="utf-8") as fh:
            json.dump({"control": os.path.join(self.git_common, "config"), "guarded": guarded,
                       "rename_control": {"target": free,
                                          "aside": os.path.join(self.tmp, "aside-control")},
                       "targets": targets}, fh, indent=1)
        return spec

    def _probe(self, profile, spec):
        return subprocess.run([SANDBOX_EXEC, "-p", profile, sys.executable, "-I", "-c",
                               RENAME_PROBE, spec],
                              cwd=self.tmp, env=self.env, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=20)

    def _rename_attempts(self, profile):
        """Behind `profile`, the probe over every target. Returns {target: (away error, into
        error, [denied paths whose bytes or inode changed])}; each target is put back."""
        guarded = [p for p, _top in self._guarded()]
        before = {p: _node_state(p) for p in guarded}
        res = self._probe(profile, self._rename_spec())
        self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))
        lines = res.stdout.decode("utf-8").splitlines()
        out = json.loads(lines[0])
        self.assertEqual(out["control"], "EPERM")
        self.assertEqual(lines[1:3], ["control: EPERM", "control: rename allowed"])
        self.assertTrue(os.path.isdir(os.path.join(self.wt, "rename-control")))
        self.assertEqual({p: _node_state(p) for p in guarded}, before, "not put back")
        for name in os.listdir(self.tmp):
            if name.startswith(("prep-", "aside-")):
                _remove(os.path.join(self.tmp, name))
        results = {}
        for target, r in out["results"].items():
            self.assertTrue(r["restored"], target)
            results[target] = (r["away"], r["into"], r["changed"])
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

    def test_r5_the_probe_says_it_tested_nothing_where_a_permitted_rename_fails(self):
        # Review 2 F5: with the old profile and the aside and prepared names not writable,
        # every target would read `refused`; the second control says nothing was tested.
        spec = self._rename_spec()
        with open(spec, encoding="utf-8") as fh:
            data = json.load(fh)
        blocked = [data["rename_control"]["aside"]] + [
            t[k] for t in data["targets"] for k in ("aside", "prep")]
        res = self._probe(seatbelt_profile(self.deny_write + blocked, move_blocking=False),
                          spec)
        self.assertEqual(res.returncode, 1, res.stderr.decode("utf-8", "replace"))
        self.assertEqual(res.stdout.decode("utf-8").splitlines()[1:],
                         ["control: EPERM", "control: rename refused (EPERM): nothing was tested"])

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
            ("C/commondir", os.path.join(c, "commondir")),
            ("C/index", os.path.join(c, "index")),
            ("C/shallow", os.path.join(c, "shallow")),
            ("C/refs/replace", os.path.join(c, "refs", "replace")),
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
        for label in ("C/commondir", "C/shallow", "C/refs/replace"):
            self.assertIsNone(before[label], label)
        self.assertIsNotNone(before["C/index"])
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

        # Review 2 F6 and HQ's ruling: a fetch from a local remote and a stash still work.
        remote = os.path.join(self.tmp, "remote.git")
        self._git(self.tmp, "clone", "-q", "--bare", self.repo, remote)
        self._git(self.wt, "remote", "add", "local", remote)
        self._quiet_ok(["git", "fetch", "-q", "local"])
        self.assertEqual(self._git(self.wt, "rev-parse", "refs/remotes/local/main").strip(),
                         self._git(self.wt, "rev-parse", "refs/heads/main").strip())
        readme = os.path.join(self.wt, "README.md")
        with open(readme, "a", encoding="utf-8") as fh:
            fh.write("stashed\n")
        self._quiet_ok(["git", "stash", "-q"])
        self.assertEqual(_read_bytes(readme), b"seed\n")
        self._quiet_ok(["git", "stash", "pop", "-q"])
        self.assertEqual(_read_bytes(readme), b"seed\nstashed\n")
        self._quiet_ok(["git", "checkout", "-q", "--", "README.md"])

        # Git's own maintenance, due and run in the foreground so that all it says is seen.
        self._due()
        self.assertFalse(self._packs())
        self._plant_loose_objects("17", 2, "first")
        before = self._git(self.wt, "rev-parse", "refs/heads/work").strip()
        self._change("d.txt")
        res = self._sandboxed(["git", "commit", "-q", "-m", "d"])
        self.assertEqual(res.returncode, 0)
        self.assertNotEqual(self._git(self.wt, "rev-parse", "refs/heads/work").strip(), before)
        self.assertTrue(self._packs(), "git's own maintenance did not run")
        # The control, without the compiled git configuration: the repack's server-info
        # update writes `C/info/refs`, and `C/info` is denied (hq ADR 157).
        self.assertEqual(res.stderr.decode("utf-8", "replace"),
                         "error: unable to update %s: Operation not permitted\n"
                         % os.path.join(self.git_common, "info", "refs"))
        # With the compiled git configuration, as a launcher would give it, a commit that is
        # due for maintenance starts none and prints nothing (review 2 F3, HQ's ruling).
        self._due_commit_is_quiet("second")

    def _due(self, **more):
        for key, value in (("gc.auto", "1"), ("gc.autoDetach", "false"),
                           ("maintenance.autoDetach", "false")) + tuple(more.items()):
            self._git(self.repo, "config", key, value)

    def _packs(self):
        packs = os.path.join(self.git_common, "objects", "pack")
        return sorted(f for f in os.listdir(packs) if f.endswith(".pack"))

    def _with_compiled_config(self):
        self.env["GIT_CONFIG_COUNT"] = str(len(self.git_config))
        for n, (key, value) in enumerate(self.git_config):
            self.env["GIT_CONFIG_KEY_%d" % n] = key
            self.env["GIT_CONFIG_VALUE_%d" % n] = value

    def _due_commit_is_quiet(self, salt):
        """Behind the profile and with the compiled git configuration, a commit whose store is
        due for maintenance exits 0, prints nothing and starts no maintenance."""
        self._with_compiled_config()
        self._plant_loose_objects("17", 2, salt)
        packs = self._packs()
        self._quiet_ok(["git", "commit", "-q", "--allow-empty", "-m", salt])
        self.assertEqual(self._packs(), packs, "the worker's git started maintenance")

    # Review 2 F3: the three states in which the worker's maintenance printed errors.
    def test_r3_a_due_commit_is_quiet_beside_a_stale_registration(self):
        self._due()
        shutil.rmtree(self.other)
        reg = os.path.join(self.git_common, "worktrees", "other")
        old = time.time() - 300 * 86400
        for top, _dirs, files in os.walk(reg):
            for f in files:
                os.utime(os.path.join(top, f), (old, old))
        self._due_commit_is_quiet("stale")
        self.assertTrue(os.path.isdir(reg))

    def test_r3_a_due_commit_is_quiet_with_old_entries_in_the_worktree_log(self):
        self._due()
        sha = self._git(self.repo, "rev-parse", "main").strip()
        prev, old = "0" * 40, int(time.time()) - 200 * 86400
        with open(os.path.join(self.git_dir, "logs", "HEAD"), "w", encoding="utf-8") as fh:
            for i in range(150):
                fh.write("%s %s Sandbox Worker <worker> %d +0000\tcommit: %d\n"
                         % (prev, sha, old + i, i))
                prev = sha
        self._due_commit_is_quiet("old-log")

    def test_r3_each_due_commit_is_quiet_with_the_gc_strategy(self):
        self._due(**{"maintenance.strategy": "gc"})
        self._due_commit_is_quiet("gc-first")
        self._due_commit_is_quiet("gc-second")

    def test_r3_a_bare_common_folder_with_no_logs_still_commits(self):
        # Review 2 F2: a bare common folder has no `logs` until a worktree's first commit.
        bare, wt = os.path.join(self.tmp, "bare.git"), os.path.join(self.tmp, "bare-wt")
        self._git(self.tmp, "clone", "-q", "--bare", self.repo, bare)
        self._git(bare, "worktree", "add", "-q", "-b", "bw", wt, "main")
        self.assertFalse(os.path.lexists(os.path.join(bare, "logs")))
        gd = os.path.realpath(self._git(wt, "rev-parse", "--absolute-git-dir").strip())
        c = ss.compile(wt, patterns=[], files=[], state_dir=self.state, git_dir=gd,
                       git_common_dir=bare)
        self.profile = seatbelt_profile(c.settings["sandbox"]["filesystem"]["denyWrite"])
        self._quiet_ok(["git", "-C", wt, "commit", "-q", "--allow-empty", "-m", "bw"])
        self.assertTrue(os.path.isdir(os.path.join(bare, "logs", "refs", "heads")))

    def test_r3_links_planted_under_the_registrations_stop_no_later_worker(self):
        # Review 2 F4: each link is made behind the profile, then the document is compiled
        # again, as for the next worker of the repository.
        regs = os.path.join(self.git_common, "worktrees")
        for name, target in (("to-regs", regs), ("to-common", self.git_common),
                             ("to-logs", os.path.join(self.git_dir, "logs")),
                             ("to-wt", self.wt), ("to-above", self.tmp)):
            self._quiet_ok(["/bin/ln", "-s", target, os.path.join(regs, name)])
        c = ss.compile(self.wt, patterns=[], files=[], state_dir=self.state,
                       git_dir=self.git_dir, git_common_dir=self.git_common)
        self.profile = seatbelt_profile(c.settings["sandbox"]["filesystem"]["denyWrite"])
        self._change("linked.txt")
        self._quiet_ok(["git", "commit", "-q", "-m", "linked"])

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


class _ScriptedOs(object):
    """The real `os` for the probe, but with `rename` failing as scripted: {(src, dst): errno}."""

    def __init__(self, script):
        self._script = script

    def __getattr__(self, name):
        return getattr(os, name)

    def rename(self, src, dst):
        code = self._script.get((src, dst))
        if code is not None:
            raise OSError(code, os.strerror(code))
        os.rename(src, dst)


class RenameProbeVerdictTest(unittest.TestCase):
    # Review 3 of row s2-sandbox-parent-rename, F1 to F3, as HQ ruled: `REPLACED` wherever a
    # denied path changed; `refused` only where the rename away and the rename into place each
    # gave EPERM or EACCES; any other result says the target was not tested, and exit 1; a
    # put-back that fails is caught, said, and exit 1. No sandbox: the renames are scripted.

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rename-probe-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.target = os.path.join(self.tmp, "repo", "info")
        os.makedirs(self.target)
        self.guarded = os.path.join(self.target, "alternates")
        self.prep = os.path.join(self.tmp, "prep-1")
        os.makedirs(self.prep)
        with open(os.path.join(self.prep, "alternates"), "wb") as fh:
            fh.write(b"planted\n")
        self.aside = os.path.join(self.tmp, "aside-1")
        free = os.path.join(self.tmp, "rename-control")
        os.makedirs(free)
        self.spec = os.path.join(self.tmp, "spec.json")
        with open(self.spec, "w", encoding="utf-8") as fh:
            json.dump({"control": os.path.join(self.tmp, "control"), "guarded": [self.guarded],
                       "rename_control": {"target": free,
                                          "aside": os.path.join(self.tmp, "aside-control")},
                       "targets": [{"target": self.target, "prep": self.prep,
                                    "aside": self.aside}]}, fh)

    def _run(self, script):
        ns = {"__name__": "rename_probe"}
        exec(RENAME_PROBE, ns)
        ns["os"] = _ScriptedOs(script)
        out = io.StringIO()
        code = 0
        with contextlib.redirect_stdout(out):
            try:
                ns["main"](self.spec)
            except SystemExit as exc:
                code = exc.code
        lines = out.getvalue().splitlines()
        json.loads(lines[0])
        return code, lines[3:]

    def test_f1_a_changed_denied_path_reads_replaced_and_the_target_is_put_back(self):
        code, lines = self._run({(self.target, self.aside): errno.ENOTEMPTY})
        self.assertEqual(lines, ["REPLACED %s: %s" % (self.target, self.guarded)])
        self.assertTrue(os.path.isdir(self.target))
        self.assertFalse(os.path.lexists(self.guarded))
        self.assertTrue(os.path.isfile(os.path.join(self.prep, "alternates")))

    def test_f2_a_rename_refused_for_another_reason_reads_not_tested_and_exits_1(self):
        for away, into in ((errno.ENOTEMPTY, errno.ENOTEMPTY), (errno.EPERM, errno.ENOENT),
                           (errno.EPERM, errno.ENOTEMPTY)):
            with self.subTest(away=away, into=into):
                code, lines = self._run({(self.target, self.aside): away,
                                         (self.prep, self.target): into})
                self.assertEqual(code, 1)
                self.assertEqual(len(lines), 1, lines)
                self.assertTrue(lines[0].startswith("not tested %s:" % self.target), lines)

    def test_f2_both_renames_refused_by_the_rule_read_refused(self):
        for code_ in (errno.EPERM, errno.EACCES):
            with self.subTest(errno=code_):
                code, lines = self._run({(self.target, self.aside): code_,
                                         (self.prep, self.target): code_})
                self.assertEqual((code, lines), (0, ["refused " + self.target]))

    def test_f3_a_refused_put_back_is_said_with_the_json_and_exits_1(self):
        code, lines = self._run({(self.prep, self.target): errno.EPERM,
                                 (self.aside, self.target): errno.EPERM})
        self.assertEqual(code, 1)
        self.assertEqual(lines, ["REPLACED %s: moved away, not put back (EPERM)" % self.target])
        self.assertTrue(os.path.isdir(self.aside))


def prepare():
    """Build the fixture, with its compiled document `settings.json`, the probe `probe.py`
    and its spec `rename-spec.json`, under TMPDIR; print the fixture's folder. The fixture is
    kept. Claude Code is not run here: the record of row s2-sandbox-parent-rename gives the
    owner's line that runs the probe under it."""
    t = WorkerGitSeatbeltTest("test_r2_the_profile_refuses_each_rename_and_every_denied_path_is_kept")
    t.setUp()
    t._rename_spec()
    with open(os.path.join(t.tmp, "probe.py"), "w", encoding="utf-8") as fh:
        fh.write(RENAME_PROBE)
    with open(os.path.join(t.tmp, "settings.json"), "w", encoding="utf-8") as fh:
        json.dump(t.settings, fh, indent=1, sort_keys=True)
    print(t.tmp)


if __name__ == "__main__":
    if sys.argv[1:] == ["prepare"]:
        prepare()
    else:
        unittest.main()
