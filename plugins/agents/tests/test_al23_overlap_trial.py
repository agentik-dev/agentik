#!/usr/bin/python3
"""Packet al23-overlap-trial: a job of several writers reports what each helper changed and
where two overlap (ruling 2), merges their branches in a trial worktree (3, 4) and runs the job's
check there (5); the record and the lines (6), the bound (7), the `-trial` name (8), and what does
not move (9).

Run as `python3 tests/test_al23_overlap_trial.py [Class]`. No test starts the real claude: every
repo is a throwaway in a temp folder, every turn a stand-in, every key made up, the wall a list's
copy and the probe's verdict injected; the check's commands are real child processes. Stdlib, 3.9.
"""
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al20_writers_job as al20  # noqa: E402  (its writers' world and stand-ins)
import test_al21b_check_step as al21b  # noqa: E402
import test_al9b_implement as al9b  # noqa: E402
from apilane import cli as CLI  # noqa: E402
from apilane import fanout as F  # noqa: E402
from apilane import job as J  # noqa: E402
from apilane import messages as M  # noqa: E402
from apilane import runs as RUNS  # noqa: E402

PIN = os.path.join(HERE, "al23-one-writer.json")
sh = al21b.sh
code_of = al20.code_of
BASE = ("def f():\n    a = 1\n    b = 2\n    c = 3\n    return a\n"
        + "".join("x%d = %d\n" % (n, n) for n in range(20))
        + "def g():\n    d = 4\n    return d\n")
TEN = "".join("line %d\n" % n for n in range(1, 11))


def edit(tree, rel, n, text):
    """Line `n` of `rel` (1-based) becomes `text`."""
    p = os.path.join(tree, rel)
    with open(p) as fh:
        lines = fh.read().split("\n")
    lines[n - 1] = text
    with open(p, "w") as fh:
        fh.write("\n".join(lines))


def insert(tree, rel, after, text):
    p = os.path.join(tree, rel)
    with open(p) as fh:
        lines = fh.read().split("\n")
    lines.insert(after, text)
    with open(p, "w") as fh:
        fh.write("\n".join(lines))


class Several(al21b.Checks):
    """al21b's world with a base file of two functions and one of ten lines, and no hooks run."""

    def setUp(self):
        al21b.Checks.setUp(self)
        al9b.put(os.path.join(self.repo, "m.py"), BASE)
        al9b.put(os.path.join(self.repo, "n.txt"), TEN)
        with open(os.path.join(self.repo, "bin.dat"), "wb") as fh:
            fh.write(b"\0\1\2base\0")
        self.git("add", "m.py", "n.txt", "bin.dat")
        self.git("commit", "-q", "-m", "base")

    def wjob(self, shards=2, id="c1", check=None, **kw):
        o = al21b.obj(check, shards=shards, repo=self.repo, jobs=4, id=id, **kw)
        return J.from_obj(o)

    def run_job(self, by_shard, shards=None, **kw):
        """`by_shard[n](tree)` is shard n's work; the result and its record's object."""
        job = kw.pop("job", None) or self.wjob(shards or len(by_shard))
        res = self.fan(job, writes=lambda t, n, k: by_shard[n](t) if n in by_shard else None,
                       **kw)
        return res, CLI.result_obj(res, "sess-1")

    def file_of(self, obj, path):
        got = [f for f in obj["overlap"]["files"] if f["path"] == path]
        return got[0] if got else None

    def marked(self):
        return sorted(os.listdir(self.marks))


# -- 2: the overlap report -----------------------------------------------------------------------

class OverlapTest(Several):
    def test_two_helpers_that_change_one_function_are_flagged_with_the_heading(self):
        res, obj = self.run_job({1: lambda t: edit(t, "m.py", 2, "    a = 10"),
                                 2: lambda t: edit(t, "m.py", 4, "    c = 30")})
        f = self.file_of(obj, "m.py")
        self.assertEqual((f["helpers"], f["meet"], f["headings"], f["flagged"]),
                         (["c1-01", "c1-02"], False, ["def f():"], True), obj["overlap"])
        self.assertEqual(M.overlap_lines(obj), ["overlap: m.py: c1-01, c1-02; shared: def f():"])
        self.assertEqual(res.rc, 0)

    def test_two_that_insert_at_one_line_are_flagged(self):
        _r, obj = self.run_job({1: lambda t: insert(t, "n.txt", 3, "one"),
                                2: lambda t: insert(t, "n.txt", 3, "two")})
        f = self.file_of(obj, "n.txt")
        self.assertEqual((f["meet"], f["flagged"], f["whole"]), (True, True, []), f)
        self.assertTrue(M.overlap_lines(obj)[0].startswith("overlap: n.txt: c1-01, c1-02; ranges meet"))

    def test_two_that_change_far_parts_of_one_file_are_listed_and_not_flagged(self):
        _r, obj = self.run_job({1: lambda t: edit(t, "m.py", 2, "    a = 10"),
                                2: lambda t: edit(t, "m.py", 27, "    d = 40")})
        f = self.file_of(obj, "m.py")
        self.assertEqual((f["helpers"], f["meet"], f["headings"], f["flagged"]),
                         (["c1-01", "c1-02"], False, [], False), f)
        self.assertEqual(M.overlap_lines(obj), [])

    def test_a_binary_file_both_changed_is_flagged_whole(self):
        def bin_(text):
            def w(tree):
                with open(os.path.join(tree, "bin.dat"), "wb") as fh:
                    fh.write(b"\0\1\2" + text + b"\0")
            return w
        _r, obj = self.run_job({1: bin_(b"one"), 2: bin_(b"two")})
        f = self.file_of(obj, "bin.dat")
        self.assertEqual((f["meet"], f["whole"], f["flagged"]), (True, ["c1-01", "c1-02"], True), f)
        self.assertEqual(M.overlap_lines(obj), ["overlap: bin.dat: c1-01, c1-02; changed whole by "
                                                "c1-01, c1-02"])

    def test_a_file_name_with_a_newline_or_a_quote_reads_right(self):
        from apilane import trial as T
        odd, quote = "a\nb.txt", 'q"t é.txt'
        for rel in (odd, quote):
            al9b.put(os.path.join(self.repo, rel), TEN)
        self.git("add", "--", odd, quote)
        self.git("commit", "-q", "-m", "odd names")
        base = self.git("rev-parse", "HEAD")
        heads = []
        for n, line in ((1, 2), (2, 9)):
            self.git("checkout", "-q", "-b", "x%d" % n, base)
            edit(self.repo, odd, line, "changed %d" % n)
            edit(self.repo, quote, 5, "changed %d" % n)
            self.git("commit", "-q", "-am", "x%d" % n)
            heads.append({"branch": "x%d" % n, "head": self.git("rev-parse", "HEAD")})
        self.git("checkout", "-q", "main")
        got = T.overlap(self.repo, base, heads)
        by = {f["path"]: f for f in got["files"]}
        self.assertEqual(sorted(by), sorted(["a\\x0ab.txt", quote]), got)
        self.assertEqual((by["a\\x0ab.txt"]["meet"], by["a\\x0ab.txt"]["whole"]), (False, []))
        self.assertEqual((by[quote]["meet"], by[quote]["flagged"]), (True, True))


# -- 3 to 6: the trial merge ---------------------------------------------------------------------

class TrialTest(Several):
    def test_a_conflict_is_recorded_with_its_paths_and_aborted_and_the_third_still_merges(self):
        res, obj = self.run_job({1: lambda t: edit(t, "n.txt", 2, "one"),
                                 2: lambda t: edit(t, "n.txt", 2, "two"),
                                 3: lambda t: al9b.put(os.path.join(t, "c.txt"), "three\n")})
        t = obj["trial"]
        tree = os.path.join(self.repo, ".claude", "worktrees", "c1-trial")
        self.assertEqual((t["worktree"], t["branch"], t["merged"]),
                         (tree, "c1-trial", ["c1-01", "c1-03"]), t)
        self.assertEqual(t["conflicts"], [{"branch": "c1-02", "paths": ["n.txt"]}])
        self.assertEqual(t["verify"]["why"], "no-check")
        self.assertEqual(self.git("rev-parse", "c1-trial"), t["head"])
        self.assertFalse(os.path.exists(os.path.join(self.git("rev-parse", "--git-dir", cwd=tree),
                                                     "MERGE_HEAD")))
        self.assertEqual(self.git("show", "c1-trial:n.txt").split("\n")[1], "one")
        self.assertEqual(self.git("show", "c1-trial:c.txt"), "three")
        self.assertEqual(self.marked(), [])      # no hook and no fsmonitor fired
        self.assertEqual(res.rc, 0)
        lines = M.trial_lines(obj)
        self.assertEqual(lines[0], "trial: branch c1-trial at %s, merged 2 of 3; not verified "
                         "(no-check)" % t["head"][:7])
        self.assertEqual(lines[1], "trial conflict: c1-02: n.txt")
        self.assertEqual(lines[2:], ["trial left: git -C %s worktree remove --force %s"
                                     % (self.repo, tree),
                                     "trial left: git -C %s branch -D c1-trial" % self.repo])

    CHECK = ('test -f f1.txt -o -f f2.txt || exit 3; case "$(pwd)" in *-trial) %s;; esac')

    def files(self):
        return {n: (lambda n: lambda t: al9b.put(os.path.join(t, "f%d.txt" % n), "x\n"))(n)
                for n in (1, 2)}

    def test_a_clean_trial_runs_the_jobs_check_and_reads_verified(self):
        job = self.wjob(check={"commands": [sh(self.CHECK % "test -f f1.txt && test -f f2.txt")]})
        res, obj = self.run_job(self.files(), job=job)
        t = obj["trial"]
        self.assertEqual((t["merged"], t["verify"]["proof"], t["verify"]["rounds"]),
                         (["c1-01", "c1-02"], "verified", 1), t)
        self.assertEqual([c["exit"] for c in t["verify"]["commands"]], [0])
        self.assertIn("verified, 1 command, round 1", M.trial_lines(obj)[0])
        self.assertEqual(res.rc, 0)

    def test_a_failing_trial_reads_unverified_with_the_commands_record(self):
        job = self.wjob(check={"commands": [sh(self.CHECK % "echo merged-fail; exit 4")]})
        res, obj = self.run_job(self.files(), job=job)
        v = obj["trial"]["verify"]
        self.assertEqual((v["proof"], v["why"], v["commands"][-1]["exit"]),
                         ("unverified", "failed", 4), v)
        self.assertIn("merged-fail", v["commands"][-1]["tail"])
        self.assertEqual(res.rc, 0)     # R6: the exit code does not read the trial
        self.assertIn("not verified (failed)", M.trial_lines(obj)[0])

    def test_a_shard_level_check_is_not_run_on_the_trial(self):
        job = J.from_obj(dict(al21b.obj(None, shards=2, repo=self.repo, jobs=4),
                              shards=[{"label": "s%d" % n, "type": "implement", "prompt": "do",
                                       "check": {"commands": [["true"]]}} for n in (1, 2)]))
        _r, obj = self.run_job(self.files(), job=job)
        self.assertEqual(obj["trial"]["verify"]["why"], "no-check", obj["trial"])


# -- 4: where the trial is skipped ---------------------------------------------------------------

class SkipTest(Several):
    def skipped(self, obj, reason):
        t = obj["trial"]
        self.assertEqual((t["skipped"], t["verify"]["why"], t["head"]),
                         (reason, "skipped:" + reason, None), t)
        self.assertNotIn("c1-trial", self.branches())
        self.assertTrue(M.trial_lines(obj)[0].startswith("trial: skipped (%s)" % reason))

    def both(self):
        return {1: lambda t: edit(t, "n.txt", 2, "one"), 2: lambda t: edit(t, "n.txt", 9, "two")}

    def test_a_merge_driver_in_the_repos_configuration_skips_the_trial(self):
        self.git("config", "merge.mine.driver", "touch %s/driver" % self.marks)
        _r, obj = self.run_job(self.both())
        self.skipped(obj, "config")
        self.assertEqual(obj["trial"]["keys"], ["merge.mine.driver"])
        self.assertFalse(os.path.lexists(obj["trial"]["worktree"]))
        self.assertIsNotNone(obj["overlap"])

    def test_a_filter_in_an_included_file_skips_the_trial(self):
        inc = al9b.put(os.path.join(self.root, "inc.cfg"),
                       '[filter "mark"]\n\tclean = touch %s/clean\n' % self.marks)
        self.git("config", "include.path", inc)
        _r, obj = self.run_job(self.both())
        self.skipped(obj, "config")
        self.assertEqual(obj["trial"]["keys"], ["filter.mark.clean"])
        self.assertEqual(self.marked(), [])

    def test_a_helper_written_attributes_file_makes_the_diff_run_no_command(self):
        for k, v in (("diff.mark.textconv", "touch %s/textconv; cat" % self.marks),
                     ("diff.mark.command", "touch %s/extdiff" % self.marks)):
            self.git("config", k, v)
        attrs = "n.txt -diff\n*.txt diff=mark\n"

        def writes(line, text):
            def w(tree):
                al9b.put(os.path.join(tree, ".gitattributes"), attrs)
                edit(tree, "n.txt", line, text)
            return w
        _r, obj = self.run_job({1: writes(2, "one"), 2: writes(9, "two")})
        f = self.file_of(obj, "n.txt")
        self.assertEqual((f["meet"], f["whole"], f["flagged"]), (False, [], False), f)
        self.assertEqual(self.marked(), [])
        # the same attributes file added by both merges clean, and the merge ran no command
        self.assertEqual(obj["trial"]["merged"], ["c1-01", "c1-02"], obj["trial"])

    def test_a_taken_trial_path_skips_the_trial(self):
        os.makedirs(os.path.join(self.repo, ".claude", "worktrees", "c1-trial"))
        _r, obj = self.run_job(self.both())
        self.skipped(obj, "taken")
        self.assertTrue(obj["trial"]["taken"].endswith("/c1-trial"), obj["trial"])

    def test_a_taken_trial_branch_skips_the_trial(self):
        self.git("branch", "c1-trial", "main")
        _r, obj = self.run_job(self.both())
        self.assertEqual((obj["trial"]["skipped"], obj["trial"]["taken"]),
                         ("taken", "branch c1-trial"))

    def test_a_job_of_one_committed_helper_has_neither(self):
        _r, obj = self.run_job({1: lambda t: edit(t, "n.txt", 2, "one")}, shards=2)
        self.assertEqual((obj["overlap"], obj["trial"]), (None, None))


# -- 7 and 8: the bound and the name -------------------------------------------------------------

class NameTest(Several):
    def test_an_id_ending_trial_is_refused_where_it_collides(self):
        os.makedirs(os.path.join(self.roots.state, RUNS.FOLDER, "c1"))
        code, fields = code_of(F.plan, self.wjob(1, id="c1-trial"), lane=self.lane(),
                               roots=self.roots, check_dirs=lambda d, home: list(d))
        self.assertEqual(code, "job.id", fields)
        self.assertIn("trial", fields["writers"])
        os.makedirs(os.path.join(self.roots.state, RUNS.FOLDER, "c3-trial"))
        code, fields = code_of(F.plan, self.wjob(2, id="c3"), lane=self.lane(),
                               roots=self.roots, check_dirs=lambda d, home: list(d))
        self.assertEqual(code, "job.id", fields)
        code, _f = code_of(F.plan, self.wjob(1, id="c9-trial"), lane=self.lane(),
                           roots=self.roots, check_dirs=lambda d, home: list(d))
        self.assertIsNone(code)


class BoundTest(Several):
    def test_the_bound_counts_the_trials_commands_times_wall_sec(self):
        lane = self.lane()
        job = self.wjob(3, check={"commands": [["true"], ["true"]], "wall_sec": 100})
        rounds, sec = RUNS.bound(job, lane)
        self.assertEqual(sec, rounds * RUNS.helper_sec(job, lane) + 2 * 100)
        one = self.wjob(1, check={"commands": [["true"], ["true"]], "wall_sec": 100})
        self.assertEqual(RUNS.bound(one, lane)[1], RUNS.helper_sec(one, lane))
        plain = self.wjob(3)
        self.assertEqual(RUNS.bound(plain, lane)[1], plain.timeout_sec)


# -- 9: what does not move -----------------------------------------------------------------------

def but_al23(obj):
    """A record but the two null keys of ruling 9."""
    if isinstance(obj, dict):
        return {k: but_al23(v) for k, v in obj.items()
                if not (k in ("overlap", "trial") and v is None)}
    if isinstance(obj, list):
        return [but_al23(v) for v in obj]
    if isinstance(obj, str):    # a JSON line read and written again as `json.dumps` wrote it
        lines = []
        for line in obj.split("\n"):
            if line.startswith("{"):
                try:
                    line = json.dumps(but_al23(json.loads(line)))
                except ValueError:
                    pass
            lines.append(line)
        return "\n".join(lines)
    return obj


def one_writer_record(world):
    return {"record": al20.one_shard_record(world), "cli": al20.one_shard_cli_record(world)}


class PinTest(al20.Writers):
    def test_a_one_writer_job_is_byte_equal_to_the_pins_but_for_the_two_keys(self):
        with open(PIN) as fh:
            pin = json.load(fh)
        now = one_writer_record(self)
        fj = now["record"]["fanout_json"]
        self.assertEqual((fj["overlap"], fj["trial"]), (None, None))
        self.assertIn('"overlap": null', now["cli"]["json"]["stdout"])
        self.assertEqual(json.dumps(but_al23(now), sort_keys=True, indent=1),
                         json.dumps(pin, sort_keys=True, indent=1))



# -- build 2: review 1's four blocks and note 3 --------------------------------------------------

class PairingTest(Several):
    """B1: a patch section is paired to its raw entry by its own header."""

    def branches_of(self, extra):
        al9b.put(os.path.join(self.repo, "z.txt"), TEN)
        self.git("add", "z.txt")
        self.git("update-index", "--add", "--cacheinfo",
                 "160000,%s,sub" % self.git("rev-parse", "HEAD"))
        self.git("commit", "-q", "-m", "sub and z")
        base = self.git("rev-parse", "HEAD")
        heads = []
        for n in (1, 2):
            self.git("checkout", "-q", "-b", "p%d" % n, base)
            edit(self.repo, "n.txt", 3, "changed %d" % n)
            if n == 1:
                extra(base)
            self.git("add", "-A", "--", "n.txt", "z.txt", "f")
            self.git("commit", "-q", "-m", "p%d" % n)
            heads.append({"branch": "p%d" % n, "head": self.git("rev-parse", "HEAD")})
        self.git("checkout", "-q", "main")
        return base, heads

    def test_a_gitlink_and_a_typechange_under_each_diff_submodule(self):
        from apilane import trial as T
        al9b.put(os.path.join(self.repo, "f"), "x\n")
        self.git("add", "f")

        def h1(base):
            self.git("update-index", "--cacheinfo", "160000,%s,sub" % base)
            os.remove(os.path.join(self.repo, "f"))
            os.symlink("n.txt", os.path.join(self.repo, "f"))
        base, heads = self.branches_of(h1)
        for mode in (None, "log", "diff"):
            if mode:
                self.git("config", "diff.submodule", mode)
            got = {f["path"]: f for f in T.overlap(self.repo, base, heads)["files"]}
            n = got["n.txt"]
            self.assertEqual((n["meet"], n["whole"], n["flagged"], n["unpaired"]),
                             (True, [], True, []), (mode, got))

    def test_a_far_edit_beside_a_typechange_is_listed_and_not_flagged(self):
        from apilane import trial as T
        al9b.put(os.path.join(self.repo, "f"), "x\n")
        self.git("add", "f")

        def h1(base):
            os.remove(os.path.join(self.repo, "f"))
            os.symlink("n.txt", os.path.join(self.repo, "f"))
            edit(self.repo, "z.txt", 9, "far")
        base, heads = self.branches_of(h1)
        heads[1]["head"] = self.git("rev-parse", "p2")
        self.git("checkout", "-q", "p2")
        edit(self.repo, "z.txt", 2, "near the top")
        self.git("commit", "-q", "-am", "p2 z")
        self.git("checkout", "-q", "main")
        heads[1]["head"] = self.git("rev-parse", "p2")
        got = {f["path"]: f for f in T.overlap(self.repo, base, heads)["files"]}
        self.assertEqual((got["z.txt"]["whole"], got["z.txt"]["flagged"]), ([], False), got)


class TrialErrorTest(Several):
    """B2: a raise in the trial keeps what it made, and the lines name it."""

    def raised(self, where, by=None):
        from apilane import trial as T, write as Wm
        real_routed, real_git, seen = T.routed, Wm.git, {"routed": 0, "merge": 0}

        def routed(path):
            seen["routed"] += 1
            if (where, seen["routed"]) in (("before", 1), ("after", 2)):
                raise OSError("made-up")
            return real_routed(path)

        def git(path, *args):
            if "merge" in args and "--no-ff" in args:
                seen["merge"] += 1
                if seen["merge"] == 2 and where == "between":
                    raise OSError("made-up")
                if seen["merge"] == 2 and where == "past":
                    real_git(path, *args)
                    raise OSError("made-up")
            if where == "abort" and "--abort" in args:
                raise OSError("made-up")
            return real_git(path, *args)
        by = by or {1: lambda t: edit(t, "n.txt", 2, "one"), 2: lambda t: edit(t, "n.txt", 9, "two")}
        with mock.patch.object(T, "routed", routed), mock.patch.object(Wm, "git", git):
            _r, obj = self.run_job(by)
        t = obj["trial"]
        self.assertEqual(len(t["merged"]) + len(t["conflicts"]) + len(t["untried"]), len(by), t)
        return t, M.trial_lines(obj)

    def test_a_raise_before_worktree_add(self):
        t, lines = self.raised("before")
        self.assertEqual((t["verify"]["why"], t["branch"]), ("error:OSError", "c1-trial"), t)
        self.assertEqual(lines, ["trial: branch c1-trial, merged 0 of 2; not tried: c1-01, c1-02",
                                 "trial: ended on an error: OSError"])
        self.assertNotIn("c1-trial", self.branches())

    def run_lines(self, lines):
        for line in lines:
            if line.startswith("trial left: "):
                argv = line.split(": ", 1)[1].split()
                self.assertEqual(subprocess.run(argv, capture_output=True).returncode, 0, line)

    def test_a_raise_after_worktree_add(self):
        t, lines = self.raised("after")
        self.assertEqual((t["verify"]["why"], t["worktree"], t["merged"]),
                         ("error:OSError", os.path.join(self.repo, ".claude", "worktrees",
                                                        "c1-trial"), []), t)
        self.assertEqual(lines[1], "trial: ended on an error: OSError")
        self.assertEqual(len(lines), 4, lines)
        self.run_lines(lines)
        self.assertNotIn("c1-trial", self.branches())

    def three(self, same=False):
        return {1: lambda t: edit(t, "n.txt", 2, "one"),
                2: lambda t: edit(t, "n.txt", 2 if same else 5, "two"),
                3: lambda t: edit(t, "n.txt", 9, "three")}

    def test_a_raise_between_two_merges(self):
        t, lines = self.raised("between")
        self.assertEqual((t["verify"]["why"], t["merged"], t["untried"]),
                         ("error:OSError", ["c1-01"], []), t)
        self.assertEqual(t["conflicts"], [{"branch": "c1-02", "paths": [], "error": "error:OSError"}])
        self.assertEqual(self.git("rev-parse", "c1-trial"), t["head"])
        self.assertEqual(lines[0], "trial: branch c1-trial at %s, merged 1 of 2" % t["head"][:7])
        self.assertEqual(len(lines), 5, lines)
        self.run_lines(lines)

    def test_review_2_a_raise_before_merge_2_of_3(self):
        t, lines = self.raised("between", self.three())
        self.assertEqual((t["merged"], [c["branch"] for c in t["conflicts"]], t["untried"]),
                         (["c1-01"], ["c1-02"], ["c1-03"]), t)
        self.assertIn("merged 1 of 3; not tried: c1-03", lines[0])

    def test_review_2_a_raise_after_merge_2_of_3(self):
        t, _l = self.raised("past", self.three())
        self.assertEqual((t["merged"], t["conflicts"], t["untried"]),
                         (["c1-01", "c1-02"], [], ["c1-03"]), t)
        self.assertEqual(self.git("rev-parse", "c1-trial"), t["head"])

    def test_review_2_a_raise_in_merge_abort_of_3(self):
        t, _l = self.raised("abort", self.three(same=True))
        self.assertEqual((t["merged"], [c["branch"] for c in t["conflicts"]], t["untried"]),
                         (["c1-01"], ["c1-02"], ["c1-03"]), t)


class StaleTest(Several):
    """B3: a registration at the trial path skips `taken` before `worktree add`."""

    def test_a_stale_registration_leaves_no_branch(self):
        tree = os.path.join(self.repo, ".claude", "worktrees", "c1-trial")
        self.git("worktree", "add", "-q", "-b", "c1-trial", tree, "main")
        import shutil
        shutil.rmtree(tree)
        self.git("update-ref", "-d", "refs/heads/c1-trial")
        _r, obj = self.run_job({1: lambda t: edit(t, "n.txt", 2, "one"),
                                2: lambda t: edit(t, "n.txt", 9, "two")})
        self.assertEqual(obj["trial"]["skipped"], "taken", obj["trial"])
        self.assertNotIn("c1-trial", self.branches())
        self.git("worktree", "prune")
        code, _f = code_of(F.plan, self.wjob(2, id="c1-trial-x"), lane=self.lane(),
                           roots=self.roots, check_dirs=lambda d, home: list(d))
        self.assertIsNone(code)
        self.assertIsNone(_r.overlap.get("error"))


class HaltTest(Several):
    """B4: a halt that cut the merges, and one during the check."""

    def test_a_halt_after_the_first_merge(self):
        from apilane import trial as T
        real, calls = T.run, {"n": 0}

        def bounded():
            calls["n"] += 1
            return calls["n"] >= 3

        with mock.patch.object(T, "run", lambda **k: real(**dict(k, bounded=bounded))):
            _r, obj = self.run_job({n: (lambda n: lambda t: al9b.put(
                os.path.join(t, "h%d.txt" % n), "x\n"))(n) for n in (1, 2, 3)})
        t = obj["trial"]
        self.assertEqual((t["merged"], t["untried"], t["verify"]["why"]),
                         (["c1-01"], ["c1-02", "c1-03"], "skipped:bound"), t)
        self.assertEqual(t["skipped"], "bound")     # review 2 note 1
        self.assertIn("merged 1 of 3", M.trial_lines(obj)[0])
        self.assertIn("not tried: c1-02, c1-03", M.trial_lines(obj)[0])

    def test_a_halt_during_the_check_keeps_the_merges(self):
        from apilane import verify as V
        real = V._check_once

        def once(ctx, slot, *a, **k):
            if slot is None:
                ctx.stop.set()
            return real(ctx, slot, *a, **k)
        job = self.wjob(check={"commands": [["true"]]})
        with mock.patch.object(V, "_check_once", once):
            _r, obj = self.run_job({n: (lambda n: lambda t: al9b.put(
                os.path.join(t, "h%d.txt" % n), "x\n"))(n) for n in (1, 2)}, job=job)
        t = obj["trial"]
        self.assertEqual((t["merged"], t["untried"], t["verify"]["why"]),
                         (["c1-01", "c1-02"], [], "stopped"), t)


class LongTest(Several):
    """Review 1 note 3: the sentence's figures add up with the trial's term."""

    def test_the_job_long_check_sentence_counts_the_trial(self):
        job = self.wjob(2, check={"commands": [["true"]], "wall_sec": 600, "rounds": 3},
                        timeout_sec=3600 * 9)
        code, fields = code_of(RUNS.check_bound, job, self.lane())
        self.assertEqual(code, "job.long.check")
        text = M.say(code, **fields)
        self.assertIn("then the trial merge's check of 600 s", text)
        self.assertEqual(float(fields["rounds"]) * float(fields["helper"]) + 600,
                         float(fields["bound"]))


if __name__ == "__main__":
    unittest.main()
