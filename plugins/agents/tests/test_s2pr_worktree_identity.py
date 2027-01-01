#!/usr/bin/python3
"""Row s2-sandbox-parent-rename, brief 4: the lane starts git only in a worktree that is still its
own.

Run as `python3 tests/test_s2pr_worktree_identity.py [Class]`. `write.make` records the worktree's
identity in the shard's own state (`w`); `write.same` compares it with no git and no link
followed; `settle` and the check step's ends refuse a mismatch as `refused:worktree`. SwapTest is
build 1's probe with the wall's move rule switched off, so the folder is another one when the
lane comes back: each way is now refused and no marker appears. MismatchTest changes each thing
compared, after a control that changes none. StillWorksTest holds the ordinary cases. TurnEndsTest,
CheckEndsTest and ToolEndsTest run the whole fan-out (al21b's and al22's worlds) with a spy on
`write.git`: the worktree is swapped at each place where a worker's code ran, and at each end of
`verify.steps` no git has started in it.

No test starts claude, a relay or sops; every name is made up and every program is written here.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al21b_check_step as al21b  # noqa: E402  (the fan-out's world with a check)
import test_al22_check_tool as al22  # noqa: E402  (the same with the check tool)
import test_s2pr_wall_rename as s2pr  # noqa: E402  (build 1's fixture and its ways)
from _timing import scaled  # noqa: E402

wall, write, Fixture, BRANCH = s2pr.wall, s2pr.write, s2pr.Fixture, s2pr.BRANCH
put = al21b.put


def own(fix, tree=None, repo=None):
    """The shard's `w` for the fixture's worktree, its identity recorded as `make` records it."""
    w = {"worktree": tree or fix.tree, "repo": repo or fix.repo, "branch": BRANCH,
         "from_sha": fix.base}
    with mock.patch.dict(os.environ, s2pr.git_env(fix.home.root)):
        assert write.record(w) is None, w
    return w


def settle(fix, w, split=True):
    with mock.patch.dict(os.environ, s2pr.git_env(fix.home.root)):
        return write.settle(w, state="ok", label="s2wi, round 1", run="s2wi-run", key=None,
                            home=fix.home.root, kind="implement", split=split,
                            expect=fix.base, check="ok")


def sh(fix, script):
    return subprocess.run(["/bin/sh", "-c", script], cwd=fix.home.root, capture_output=True,
                          text=True, env={"PATH": "/usr/bin:/bin", "HOME": fix.home.root},
                          stdin=subprocess.DEVNULL, timeout=scaled(s2pr.PROBE_SEC))


def tip(fix, tree):
    return fix.git("rev-parse", "refs/heads/" + BRANCH, cwd=tree).decode().strip()


class SwapTest(s2pr.SwapProbeTest):
    """Item 6: build 1's nine ways, the wall's move rule off; each is `refused:worktree`."""

    def probe(self, fix, worker=""):
        w = own(fix)
        with mock.patch.object(wall, "_held_folders", lambda writes: []):
            run = fix.swap(worker)
        self.assertEqual(run.returncode, 0, run.stderr)     # the rule is off: the move is made
        self.assertTrue(fix.gitdir().startswith(fix.check))
        rec = settle(fix, w)
        self.assertEqual(rec["commit"], "refused:worktree", rec)
        self.assertNotIn(write.IDENT, rec)
        self.assertFalse(os.path.exists(fix.mark), rec)
        self.assertEqual(tip(fix, fix.repo), fix.base)
        return run, rec


class MismatchTest(unittest.TestCase):
    """Item 2: each thing compared, changed alone, is a mismatch; the control changes none."""

    def setUp(self):
        if s2pr.GIT is None:
            self.skipTest("no git here: the worktree cannot be made")
        self.fix = Fixture(self)
        self.w = own(self.fix)
        self.ident = self.w[write.IDENT]
        self.fix.home.write(os.path.relpath(os.path.join(self.fix.tree, "f.txt"),
                                            self.fix.home.root), "changed\n")

    def refused(self, script=None, w=None):
        if script:
            got = sh(self.fix, script)
            self.assertEqual(got.returncode, 0, got.stderr)
        rec = settle(self.fix, w or self.w)
        self.assertEqual(rec["commit"], "refused:worktree", rec)
        self.assertIn("start the shard again", rec["error"])
        self.assertIn("the lane committed nothing,", rec["error"])
        self.assertEqual(tip(self.fix, self.fix.repo), self.fix.base)
        return rec

    def q(self, *parts):
        import shlex
        return shlex.quote(os.path.join(*parts))

    def test_control_nothing_changed_commits(self):
        self.assertIsNone(write.same(self.w))
        self.assertEqual(settle(self.fix, self.w)["commit"], "ok")

    def test_top_folder_replaced(self):
        t = self.q(self.fix.tree)
        self.refused("/bin/mv %s %s.old && /bin/cp -R %s.old %s" % (t, t, t, t))

    def test_dot_git_changed(self):
        self.refused("printf 'gitdir: %%s\\n' %s >> %s" % (
            self.q(self.fix.planted), self.q(self.fix.tree, ".git")))

    def test_dot_git_a_link(self):
        g = self.q(self.fix.tree, ".git")
        self.refused("/bin/mv %s %s.real && /bin/ln -s .git.real %s" % (g, g, g))

    def test_dot_git_missing(self):
        self.refused("/bin/rm %s" % self.q(self.fix.tree, ".git"))

    def test_dot_git_a_fifo(self):
        g = self.q(self.fix.tree, ".git")
        self.refused("/bin/rm %s && /usr/bin/mkfifo %s" % (g, g))

    def test_registration_replaced(self):
        r = self.q(self.ident["registration"])
        self.refused("/bin/mv %s %s.old && /bin/cp -R %s.old %s" % (r, r, r, r))

    def test_gitdir_changed(self):
        self.refused("printf 'x\\n' >> %s" % self.q(self.ident["registration"], "gitdir"))

    def test_gitdir_unreadable(self):
        p = os.path.join(self.ident["registration"], "gitdir")
        os.chmod(p, 0)
        try:
            if os.access(p, os.R_OK):
                self.skipTest("this user reads a file of mode 0")
            self.refused()
        finally:
            os.chmod(p, 0o644)

    def test_commondir_changed(self):
        self.refused("printf '../../../.git\\n' > %s" % self.q(self.ident["registration"],
                                                              "commondir"))

    def test_common_folder_replaced(self):
        # another common folder that holds the same registration folder, moved in, not copied
        c = self.q(self.ident["common"])
        self.refused("/bin/mv %s %s.old && /bin/mkdir %s && /bin/mv %s.old/worktrees %s/ && "
                     "for f in %s.old/*; do /bin/cp -R \"$f\" %s/; done" % (c, c, c, c, c, c, c))
        self.assertEqual(write._folder_id(self.ident["registration"]),
                         self.ident["registration_id"])

    def test_a_link_to_the_moved_folder_at_a_folders_path(self):
        for key in ("top", "registration", "common"):   # the same inode, reached by a link
            with self.subTest(key):
                p = self.ident[key]
                os.rename(p, p + ".real")
                os.symlink(p + ".real", p)
                try:
                    self.assertIn("was moved, replaced or removed", write.same(self.w) or "")
                finally:
                    os.remove(p)
                    os.rename(p + ".real", p)
        self.assertIsNone(write.same(self.w))

    def test_same_refuses_a_shard_with_no_record_for_itself(self):
        for ident in ({}, {write.IDENT: None}, {write.IDENT: {}}):
            w = dict({k: v for k, v in self.w.items() if k != write.IDENT}, **ident)
            self.assertEqual(write.same(w), write.NO_RECORD)

    def test_no_record_on_a_check_path(self):
        w = dict(self.w)
        del w[write.IDENT]
        self.refused(w=w)

    def last(self):
        """The lane's commit in the worktree, before anything there is changed."""
        rec = settle(self.fix, self.w)
        self.assertEqual(rec["commit"], "ok", rec)
        return rec["head"]

    def test_what_stands_is_read_in_the_repository(self):
        last, asked, real = self.last(), [], write.git
        self.refused_as(last, asked, real, "/bin/rm %s" % self.q(self.fix.tree, ".git"))
        self.assertEqual(self.rec["paths"], ["f.txt"])
        self.assertIn("its last commit is %s, 1 path," % last[:7], self.rec["error"])
        self.assertEqual(asked, [self.fix.repo])

    def test_a_replaced_common_folder_is_not_read_for_what_stands(self):
        c, asked, real = self.q(self.ident["common"]), [], write.git
        self.refused_as(self.last(), asked, real, "/bin/mv %s %s.old && /bin/cp -R %s.old %s" % (
            c, c, c, c))
        self.assertEqual((self.rec["paths"], asked), ([], []))
        self.assertIn("its paths were not read", self.rec["error"])
        self.assertIn("nor in the repository", self.rec["error"])

    def refused_as(self, last, asked, real, script):
        """`self.rec`: the next settle after `script`, its commits made onto `last`; `asked`
        gets each folder a git was started in."""
        self.assertEqual(sh(self.fix, script).returncode, 0)

        def git(path, *args, **k):
            asked.append(path)
            return real(path, *args, **k)
        with mock.patch.dict(os.environ, s2pr.git_env(self.fix.home.root)), \
                mock.patch.object(write, "git", git):
            self.rec = write.settle(self.w, state="ok", label="s2wi, round 2", run="s2wi-run",
                                    key=None, home=self.fix.home.root, split=True, expect=last)
        self.assertEqual((self.rec["commit"], self.rec["head"]), ("refused:worktree", last))

    def test_the_words_remove_a_folder_git_refuses_to_remove(self):
        import shlex
        rec = self.refused("/bin/rm %s" % self.q(self.fix.tree, ".git"))
        first, delete, prune = [shlex.split(x) for x in re.findall(r"`([^`]+)`", rec["error"])][:3]
        self.assertEqual(delete, ["rm", "-rf", self.w["worktree"]])
        env = dict(os.environ, **s2pr.git_env(self.fix.home.root))

        def run(argv):
            self.assertEqual(argv[:3], ["git", "-C", self.fix.repo])
            return subprocess.run(argv, env=env, capture_output=True, timeout=scaled(20)).returncode
        self.assertNotEqual(run(first), 0)
        shutil.rmtree(self.fix.tree)
        self.assertEqual(run(prune), 0)
        self.assertFalse(os.path.lexists(self.ident["registration"]))

    def test_the_check_tools_listing_reads_nothing_after_a_mismatch(self):
        verify = s2pr.al2.load("verify")
        t = self.q(self.fix.tree)
        sh(self.fix, "/bin/mv %s %s.old && /bin/cp -R %s.old %s" % (t, t, t, t))
        self.assertIsNone(verify._made_listing(self.w))


class StillWorksTest(unittest.TestCase):
    """Item 5: the ordinary cases commit, and the lane's own commit changes nothing recorded."""

    def setUp(self):
        if s2pr.GIT is None:
            self.skipTest("no git here: the worktree cannot be made")

    def made(self, fix, repo, name="made"):
        tree = os.path.join(fix.home.mkdir("trees"), name)
        w = {"repo": repo, "worktree": tree, "branch": "s2wi-" + str(len(os.listdir(
            os.path.dirname(tree)))), "from": fix.base}
        with mock.patch.dict(os.environ, s2pr.git_env(fix.home.root)):
            self.assertIsNone(write.make(w))
        self.assertIn(write.IDENT, w)
        return dict(w, from_sha=fix.base, branch=w["branch"])

    def commit_in(self, fix, w, split=True):
        with open(os.path.join(w["worktree"], "f.txt"), "a") as fh:
            fh.write("more\n")
        with mock.patch.dict(os.environ, s2pr.git_env(fix.home.root)):
            rec = write.settle(w, state="ok", label="s2wi", run="s2wi-run", key=None,
                               home=fix.home.root, kind="implement", split=split)
        self.assertEqual(rec["commit"], "ok", rec)
        self.assertNotIn(write.IDENT, rec)
        w["from_sha"] = rec["head"]     # the next commit is made onto the lane's last one
        return rec

    def stats(self, w):
        reg = w[write.IDENT]["registration"]
        out = []
        for name in ("gitdir", "commondir"):
            st = os.lstat(os.path.join(reg, name))
            with open(os.path.join(reg, name), "rb") as fh:
                out.append((name, st.st_ino, st.st_mtime_ns, fh.read()))
        return out

    def test_the_lanes_own_commits_rewrite_nothing_recorded(self):
        fix = Fixture(self)
        w = self.made(fix, fix.repo)
        before = self.stats(w)
        for split in (False, True):
            self.commit_in(fix, w, split)
            self.assertIsNone(write.same(w))
        after = self.stats(w)
        if os.environ.get("S2PR_SHOW"):
            print("\n  gitdir, commondir before %s after %s" % (before, after), file=sys.stderr)
        self.assertEqual(before, after)

    def test_the_record_is_in_the_lanes_state_never_the_worktree(self):
        fix = Fixture(self)
        w = self.made(fix, fix.repo)
        got = w[write.IDENT]
        self.assertEqual(sorted(got), sorted(
            ["top", "top_id", "registration", "registration_id", "common", "common_id", ".git",
             "gitdir", "commondir"]))
        self.assertEqual(got["common"], os.path.realpath(os.path.join(fix.repo, ".git")))
        self.assertEqual(os.path.dirname(got["registration"]), os.path.join(got["common"],
                                                                            "worktrees"))
        self.assertEqual(fix.git("status", "--porcelain", cwd=w["worktree"]), b"")

    def test_gc_and_prune_beside_the_lane(self):
        fix = Fixture(self)
        w = self.made(fix, fix.repo)
        for argv in (("gc", "-q"), ("worktree", "prune")):
            fix.git(*argv, cwd=fix.repo)
        self.assertIsNone(write.same(w))
        self.commit_in(fix, w)

    def test_a_linked_main_checkout(self):
        fix = Fixture(self)
        w = self.made(fix, fix.tree)        # the repo named is itself a linked worktree
        self.assertEqual(w[write.IDENT]["common"], os.path.realpath(os.path.join(fix.repo,
                                                                                 ".git")))
        self.commit_in(fix, w)

    def test_a_bare_common_folder(self):
        fix = Fixture(self)
        bare = os.path.join(fix.home.root, "bare.git")
        fix.git("clone", "-q", "--bare", fix.repo, bare, cwd=fix.home.root)
        for k, v in (("user.name", "made-up"), ("user.email", "made-up@localhost")):
            fix.git("config", k, v, cwd=bare)
        w = self.made(fix, bare)
        self.assertEqual(w[write.IDENT]["common"], os.path.realpath(bare))
        self.commit_in(fix, w)

    def test_a_path_with_spaces_and_letters_beyond_ascii(self):
        fix = Fixture(self)
        w = self.made(fix, fix.repo, name="a tr\u00e9e \u00fcber")
        self.commit_in(fix, w)

    def test_no_record_and_no_check_is_recorded_afresh(self):
        fix = Fixture(self)
        w = {"worktree": fix.tree, "repo": fix.repo, "branch": BRANCH, "from_sha": fix.base}
        with open(os.path.join(fix.tree, "f.txt"), "a") as fh:
            fh.write("more\n")
        self.assertEqual(settle(fix, w, split=False)["commit"], "ok")
        self.assertIn(write.IDENT, w)

    def test_a_removed_worktree_keeps_its_own_record(self):
        fix = Fixture(self)
        w = own(fix)
        shutil.rmtree(fix.tree)
        self.assertIsNone(write.same(w))
        self.assertEqual(settle(fix, w)["commit"], "refused:git")


# The worktree moved away and a copy of it put at its path: the same bytes, another folder.
SWAP = 't=$(pwd) && mv "$t" "$t.old" && cp -R "$t.old" "$t"'


def swap(tree):
    """The same swap by a turn of the helper."""
    shutil.move(tree, tree + ".old")
    shutil.copytree(tree + ".old", tree, symlinks=True)


class Spy:
    """Each `write.git` started in a folder that is no longer the one `write.make` made."""

    def __init__(self):
        self.git0, self.make0, self.made, self.bad = al21b.W.git, al21b.W.make, {}, []

    def make(self, w, *a, **k):
        why = self.make0(w, *a, **k)
        if os.path.isdir(w["worktree"]):
            self.made[os.path.realpath(w["worktree"])] = os.lstat(w["worktree"]).st_ino
        return why

    def swapped(self, path):
        want = self.made.get(os.path.realpath(path))
        return want is not None and os.path.lexists(path) and os.lstat(path).st_ino != want

    def git(self, path, *args, **k):
        if self.swapped(path):
            f = sys._getframe(1)
            self.bad.append("git %s: %s < %s" % (" ".join(args[:2]), f.f_code.co_name,
                                                 f.f_back.f_code.co_name))
        return self.git0(path, *args, **k)

    def on(self):
        return mock.patch.multiple(al21b.W, git=self.git, make=self.make)


class Ends:
    """What every end of `verify.steps` holds once the worktree is another one."""

    def ended(self, spy, w, res):
        self.assertTrue(spy.swapped(w["worktree"]), "the worktree was not swapped: no case")
        self.assertEqual(spy.bad, [], "git was started in the swapped worktree")
        self.assertEqual(w["commit"], "refused:worktree", w)
        self.assertEqual(w["verify"]["proof"], "unverified", w)
        self.assertNotIn(write.IDENT, w)
        self.assertEqual(res.rc, 1)
        self.says_what_stands(w)

    def says_what_stands(self, w):
        """Review 4 F2, F4, F8: the record, `run.json`, the report's line and `--json` name the
        lane's last commit and its paths, as the repository holds them, and what to do."""
        from apilane import messages, runs
        ref = "refs/heads/" + w["branch"]
        made = self.git("rev-list", "main.." + ref).split()
        self.assertEqual(w["head"], self.git("rev-parse", ref).strip())
        self.assertEqual(w["paths"], sorted(self.git("diff", "--name-only", "main",
                                                     ref).split()))
        if made:
            self.assertIn("the lane committed nothing more: its last commit is %s, %d path" % (
                w["head"][:7], len(w["paths"])), w["error"])
        else:
            self.assertIn("the lane committed nothing,", w["error"])
        for words in ("Run no git in that folder", "worktree remove --force", "rm -rf",
                      "worktree prune", "start the shard again", "agentik agents fanout resume"):
            self.assertIn(words, w["error"])
        self.assertIn(w["error"], messages.write_text(w))
        with open(os.path.join(self.roots.state, "runs", "c1-01", "run.json")) as fh:
            kept = json.load(fh)
        shown = runs.helper(self.roots, {"run": "c1-01", "state": w["state"], "fanout": "c1",
                                         "write": w})
        for key in ("commit", "head", "paths", "error", "state"):
            self.assertEqual(kept[key], w[key], key)
            self.assertEqual(shown[key], w[key], key)
        self.assertEqual(shown["next"], ["agentik agents fanout resume c1"])


class OnePlaceTest(unittest.TestCase):
    """Review 4 F1: a git read added to `verify.py` later cannot pass by the comparison."""

    def test_verify_starts_git_in_the_worktree_through_in_tree_alone(self):
        from apilane import verify
        with open(verify.__file__, encoding="utf-8") as fh:
            text = fh.read()
        reads = r"_write\.(head|branch_paths|listing|expected_head|committed|lost|odd|gated)\("
        self.assertEqual(re.findall(reads, text), [])
        self.assertEqual(text.count("_write.git("), 1)      # `gone`'s, in the repository
        self.assertIn("_write.git(w.get(\"repo\")", text)
        self.assertGreater(text.count("in_tree(w, _write."), 5)


class TurnEndsTest(Ends, al21b.Checks):
    """A turn of the helper swaps the worktree, whatever state the turn ends in."""

    def first(self, state):
        spy = Spy()

        def writes(tree, _n, _turn):
            put(tree, "ok.txt")
            swap(tree)
        with spy.on():
            w, _v, res = self.one({"commands": [["true"]]}, writes, state=state)
        self.ended(spy, w, res)
        return w

    def mend(self, state):
        spy = Spy()

        def writes(tree, _n, turn):
            put(tree, "ok%d.txt" % turn)
            if turn == 2:
                swap(tree)
        with spy.on():
            w, _v, res = self.one({"commands": [["false"]]}, writes,
                                  state=lambda _n, turn: "ok" if turn == 1 else state)
        self.ended(spy, w, res)
        return w

    def test_the_first_turn_ok(self):
        self.first("ok")

    def test_the_first_turn_failed(self):
        self.first("failed")

    def test_the_first_turn_wall(self):
        self.first("wall")

    def test_the_first_turn_leak(self):
        self.first("leak")

    def test_a_mend_turn_ok(self):
        self.mend("ok")

    def test_a_mend_turn_wall(self):
        self.mend("wall")

    def test_a_mend_turn_leak(self):
        self.mend("leak")


class CheckEndsTest(Ends, al21b.Checks):
    """The after-turn check's command swaps the worktree; the lane's commit of round 1 stands."""

    def check(self, script, **kw):
        spy = Spy()
        with spy.on():
            w, _v, res = self.one({"commands": [al21b.sh(script)]},
                                  lambda tree, _n, turn: put(tree, "ok%d.txt" % turn), **kw)
        self.ended(spy, w, res)
        return w

    def test_a_passing_check(self):
        self.check(SWAP)

    def test_a_failing_check(self):
        self.check(SWAP + "; exit 1")

    def test_a_check_that_could_not_start(self):
        self.check(SWAP + "; exit 127")

    def test_a_check_that_prints_the_key(self):
        self.check("echo %s; %s" % (al21b.al9b.KEY, SWAP))

    def test_the_check_after_a_mend_turn(self):
        self.check("test -f ok2.txt || exit 1; " + SWAP)

    def test_a_step_that_raises_after_the_check(self):
        real, calls = al21b.W._settle, []

        def second(*a, **k):
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("made-up")
            return real(*a, **k)
        with mock.patch.object(al21b.W, "_settle", second):
            self.check(SWAP)
        self.assertEqual(len(calls), 2)


class ToolEndsTest(Ends, al22.Tool):
    """A call of the check tool swaps the worktree inside the turn, whatever state it ends in."""

    def call(self, state):
        spy, said = Spy(), []

        def script(h, _n, _turn):
            put(h.k["write"]["worktree"], "ok.txt")
            said.extend([h.ask(), h.ask()])
        with spy.on():
            ws, res = self.tool({"commands": [al21b.sh(SWAP)]}, script, state=state)
        self.ended(spy, ws[0], res)
        self.assertFalse(said[0]["error"], said)        # the call that swapped ran
        self.assertTrue(said[1]["error"], said)         # the next one did not
        self.assertIn("nothing ran", said[1]["text"])
        self.assertIn("the worktree's top folder", said[1]["text"])     # the reason, and only it
        self.assertIn("was moved, replaced or removed", said[1]["text"])
        self.assertNotIn("rm -rf", said[1]["text"])
        return ws[0], said[1]["text"]

    def test_the_turn_ends_ok(self):
        self.call("ok")

    def test_the_turn_ends_failed(self):
        self.call("failed")

    def test_the_turn_ends_wall(self):
        self.call("wall")

    def test_the_turn_ends_leak(self):
        self.call("leak")


class NoIdentityTest(al21b.Checks):
    """Review 4 F5: the identity is the lane's own; no record and no output holds it."""

    def absent(self, res, w):
        from apilane import runs
        shown = runs.helper(self.roots, {"run": "c1-01", "state": "x", "fanout": "c1", "write": w})
        for what, got in (("the record", w), ("--json", shown), ("the events", self.events),
                          ("the result", res._asdict())):
            self.assertNotIn("registration_id", repr(got), what)
        for folder, _dirs, files in os.walk(self.roots.state):
            for name in files:
                with open(os.path.join(folder, name), "rb") as fh:
                    self.assertNotIn(b"registration_id", fh.read(), name)

    def raising(self, *_a, **_k):
        raise RuntimeError("made-up")

    def test_an_ordinary_end(self):
        w, _v, res = self.one({"commands": [["true"]]}, lambda t, n, k: put(t, "ok.txt"))
        self.assertEqual(w["commit"], "ok")
        self.absent(res, w)

    def test_the_first_settle_raises(self):
        with mock.patch.object(al21b.W, "_settle", self.raising):
            w, _v, res = self.one({"commands": [["true"]]}, lambda t, n, k: put(t, "ok.txt"))
        self.assertEqual(w["error"], "error:RuntimeError")
        self.absent(res, w)

    def test_the_folder_check_refuses_after_the_worktree_is_made(self):
        def no(folders, home):
            if folders and "worktrees" in folders[0]:
                raise RuntimeError("made-up")
            return [os.path.realpath(x) for x in folders]
        w, _v, res = self.one({"commands": [["true"]]}, lambda t, n, k: put(t, "ok.txt"),
                              check_dirs=no)
        self.assertEqual((w["state"], w["left"]), ("skipped", True))
        self.absent(res, w)

    def test_a_job_with_no_check_whose_settle_raises(self):
        job = al21b.J.from_obj(al21b.obj(repo=self.repo))
        with mock.patch.object(al21b.W, "_settle", self.raising):
            res = self.fan(job, writes=lambda t, n, k: put(t, "ok.txt"))
        w = self.writes_of(res)[0]
        self.assertEqual((w["commit"], w["error"]), ("refused:git", "error:RuntimeError"))
        self.absent(res, w)


if __name__ == "__main__":
    unittest.main()
