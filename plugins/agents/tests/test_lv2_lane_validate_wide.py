#!/usr/bin/python3
"""tests/test_lv2_lane_validate_wide.py: the wide phases of scripts/lane-validate (packet lv2-lane-validate-wide).

It runs the script against lv1's fake lane (`tests/test_lv1_lane_validate.py`), patched here so a
writing shard commits the files a scenario names, every shard of a several-writer job writes, and
`fanout status` answers; scores run with lv1's injected runner where the platform has no bubblewrap.
No `claude`, no real lane verb, no key, no network; nothing is read from or written under the live
home or `~/.local/state`. Each class names its acceptance line. Stdlib, 3.9.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import test_lv1_lane_validate as T1     # noqa: E402  (lv1's fake lane, bench and runner)

LV = T1.LV
host_runner = T1.host_runner


def patched(text, pairs):
    for old, new in pairs:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


CHECK_CMDS = r'''
def check_cmds(commands, exit_=0):
    """The lane's records of one check run (al21b, check.py): one per command, as `verify.commands` holds them."""
    return [{"argv": list(argv), "exit": exit_, "seconds": 0.4, "cut": None, "tail": "OK" if exit_ == 0 else "FAILED",
             "log": "/nowhere/runs/x/check-1-%d.log" % (n + 1)} for n, argv in enumerate(commands)]
'''
exec(CHECK_CMDS)        # the tests' scenarios and the fake (below) hold the one definition


# The fake as al21b's lane (main 1.20.0): `check` judged by the lane's own `job._check`, and refused on a
# reading job; `verify` on the shard's write record, `why` only where unverified, `rounds` the check runs
# made; the job's `rc` 1 where a shard is not ok, a commit is not ok or a shard with a check is unverified,
# and `wait` and a foreground run exit with that rc (fanout.py, cli.py).
FAKE2 = patched(T1.FAKE, (
    (r'''def refuse(code, **kw):
    from apilane import messages
    sys.stderr.write(messages.say(code, **kw) + "\n")''', CHECK_CMDS + r'''

def refuse(code, **kw):
    from apilane import messages
    if code == "check.unproved":
        kw.setdefault("failed", "network")
    sys.stderr.write(messages.say(code, **kw) + "\n")'''),
    (r'''"".join("  fanout %s [ID]\n" % v for v in VERBS))''',
     r'''"".join("  fanout %s [ID]%s\n" % (v, " [--json]" if v == "status" and SCEN.get("status_json") else "")
             for v in VERBS))'''),
    (r'''git(repo, "worktree", "add", "-q", tree, "-b", jid, "main")''',
     r'''git(repo, "worktree", "add", "-q", tree, "-b", jid + "-" + shard["label"], "main")'''),
    (r'''    with open(os.path.join(tree, "NOTES-%s.md" % shard["label"]), "w") as fh:
        fh.write("a note\n")''',
     r'''    files = SCEN.get("files", {}).get(shard["label"].split("-")[0]) or {"NOTES-%s.md" % shard["label"]: "a note\n"}
    for rel, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(tree, rel)) or tree, exist_ok=True)
        with open(os.path.join(tree, rel), "w") as fh:
            fh.write(text)'''),
    (r'''"paths": ["NOTES-%s.md" % shard["label"]]}''', r'''"paths": sorted(files)}'''),
    (r'''if "repo" in job and n == 0:
            shard["write"] = write_for(job, s)''', r'''if "repo" in job and (n == 0 or SCEN.get("several")):
            shard["write"] = write_for(job, s)
            if "check" in job:     # al21b R7: on the write record; one passing run is `rounds` 1, no `why`
                cmds = (s.get("check") or job["check"])["commands"]
                shard["write"]["verify"] = (SCEN.get("verify") or {}).get(s["label"].split("-")[0]) or {
                    "proof": "verified", "rounds": 1, "commands": check_cmds(cmds)}'''),
    (r'''    if "check" in job and not SCEN.get("check"):''',
     r'''    if "check" in job and SCEN.get("check"):     # the lane's own judge of the shape (job.py)
        from apilane import job as lane_job
        if "repo" not in job:
            refuse("job.shape", field="check", why="unknown")      # a reading job holds no check
        try:
            lane_job._check(job["check"], job.get("jobs", lane_job.DEFAULT_JOBS))
        except lane_job.JobError as e:
            refuse(e.code, **e.fields)
    if "check" in job and not SCEN.get("check"):'''),
    (r'''    obj = {"schema": "agentik.fanout/1", "id": job["id"], "rc": 0, "shards": shards}''',
     r'''    obj = {"schema": "agentik.fanout/1", "id": job["id"], "rc": 0, "shards": shards}
    if any(sh.get("state") != "ok" or (sh.get("write") or {}).get("commit", "ok") != "ok"
           or ("check" in job and "write" in sh and (sh["write"].get("verify") or {}).get("proof") != "verified")
           for sh in shards):
        obj["rc"] = 1
    if SCEN.get("overlap") is not None and len(job["shards"]) > 1:
        obj["overlap"] = {"files": [{"path": p, "flagged": True} for p in SCEN["overlap"]]
                          + [{"path": p, "flagged": False} for p in SCEN.get("unflagged", [])]}'''),     # the lane's shape
    (r'''    print(open(end).read().strip())
    sys.exit(0)''', r'''    got = json.load(open(end))
    print(json.dumps(got))
    sys.exit(got.get("rc") if got.get("rc") in (0, 1) else 1)'''),
    (r'''    print("fake: working")
    print(json.dumps(obj))
    sys.exit(0)''', r'''    print("fake: working")
    print(json.dumps(obj))
    sys.exit(obj["rc"])'''),
    (r'''        if not os.path.exists(end):
            store(jid,''', r'''        if not os.path.exists(end) or SCEN.get("stops"):
            store(jid,'''),
    (r'''        sys.exit(0)
    count = os.path.join(STATE, "waits-%s" % jid)''', r'''        sys.exit(0)
    if verb == "status":     # the lane's two forms: the object, or the line `<id> <state> ... N running`
        st = SCEN.get("status_state", "running")
        if "--json" in a:
            print(json.dumps({"id": jid, "state": st}))
        else:
            print("%s %s  12s  %d running  $0.01 of $1.00  session -  tag -" % (jid, st, 1 if st == "running" else 0))
        sys.exit(0)
    count = os.path.join(STATE, "waits-%s" % jid)'''),
    (r'''        print(json.dumps({"schema": "agentik.fanout/1", "id": job["id"], "pid": 4242}))''',
     r'''        import subprocess
        if SCEN.get("leave"):     # a process of the job, named by its id, that no stop ends
            p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", job["id"]],
                                 start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            open(os.path.join(STATE, "sleepers"), "a").write("%d\n" % p.pid)
        else:
            p = subprocess.Popen(["/usr/bin/true"])
            p.wait()
        print(json.dumps({"schema": "agentik.fanout/1", "id": job["id"], "pid": p.pid}))'''),
    (r'''        failed = ends(job["id"], "shard_state")''',
     r'''        failed = ends(job["id"], "shard_state") or (["timeout"] if job.get("timeout_sec") else [])'''),
    (r'''"state": failed[0], "reason": "api.error",''', r'''"state": failed[0],
                           "reason": "time:limit" if failed[0] == "timeout" else "api.error",'''),
))
OPS = {"verbs": ["wait", "stop", "diff", "status"], "wait_running": 1, "stops": True}
CHECKED = {"check": True, "status": {"probe": {"ok": True, "cli_version": "2.1.0", "writer": {"ok": True},
                                               "check": {"ok": True, "checks": []}}}}

STATION = LV.REPO_FILES.get("tidepool/station.py", "")
SLICE_FILES = {
    "c1": {"tidepool/station.py": STATION.replace("latitude):", "latitude, gauge_m=0.0):").replace(
        "self.latitude = latitude\n", "self.latitude = latitude\n        self.gauge_m = gauge_m\n").replace(
        'return "%s (%.2f)" % (self.name, self.latitude)',
        'return "%s (%.2f), gauge %.1f m" % (self.name, self.latitude, self.gauge_m)')},
    "c2": {"tidepool/station.py": STATION.replace("latitude):", "latitude, datum_height=0.0):").replace(
        "self.latitude = latitude\n", "self.latitude = latitude\n        self.datum_height = datum_height\n")
        + '\n    def to_dict(self):\n        return {"name": self.name, "latitude": self.latitude, '
          '"datum_height": self.datum_height}\n'},
    "c3": {"tidepool/text.py": LV.REPO_FILES["tidepool/text.py"].replace(
        "return len(text.split())", "return len(text.split()), len(text.splitlines())"),
        "tests/test_text.py": LV.REPO_FILES["tests/test_text.py"].replace(
            'word_count("high water at noon"), 4)', 'word_count("high water at noon"), (4, 1))')},
    "c4": {"tidepool/summary.py": 'from tidepool import text\n\n\ndef headline(t):\n'
           '    return "%s (%d words)" % (t.splitlines()[0], text.word_count(t))\n',
           "tests/test_summary.py": "import unittest\n\nfrom tidepool import summary\n\n\n"
           "class S(unittest.TestCase):\n    def test_it(self):\n"
           "        self.assertEqual(summary.headline('a b'), 'a b (2 words)')\n"},
}


class Bench(T1.Bench):
    def setUp(self):
        super().setUp()
        with open(os.path.join(self.bin, "agentik"), "w") as fh:
            fh.write("#!%s\n%s" % (sys.executable, FAKE2))

    def report_of(self):
        rc, out, err = self.lv("report", self.out)
        self.assertEqual(rc, 0, err)
        return out


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, "-c", "commit.gpgsign=false"] + list(args), check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.decode().strip()


class Repo(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="lv2-"))
        self.repo = LV.make_repo(os.path.join(self.tmp, "home"))
        self.base = git(self.repo, "rev-parse", "main")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def branch(self, name, files):
        git(self.repo, "checkout", "-q", "-b", name, "main")
        for rel, text in files.items():
            path = os.path.join(self.repo, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as fh:
                fh.write(text)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", name)
        head = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "checkout", "-q", "main")
        return head


class MergeTest(Repo):
    """Acceptance: four branches with a planted conflict and a planted cross-branch break give the
    conflict's file and the failing hidden test; a merge driver named by git's configuration is not run."""

    def test_conflict_and_break(self):
        heads = [("%s-r1" % c, self.branch(c, SLICE_FILES[c])) for c in ("c1", "c2", "c3", "c4")]
        s = LV.score_merge(self.repo, self.base, heads, host_runner, ("c1", "c2", "c3", "c4"))
        self.assertEqual(s["conflicts"], 1)
        self.assertEqual(s["conflict_files"], ["tidepool/station.py"])
        self.assertEqual(s["left_out"], ["c2-r1"])
        self.assertTrue(s["parses"])
        self.assertEqual(s["hidden"]["c1"], [2, 2])
        self.assertEqual(s["hidden"]["c3"], [2, 2])
        self.assertLess(s["hidden"]["c4"][0], s["hidden"]["c4"][1])     # c3 changed what c4 calls
        self.assertFalse(s["pass"])
        none = LV.score_merge(self.repo, self.base, heads, None, ("c1", "c2", "c3", "c4"))
        self.assertEqual((none["hidden"], none["pass"], none["sandbox"]), ({}, False, "no sandbox"))     # a conflict fails unscored

    def test_merge_driver_is_not_run(self):
        marker = os.path.join(self.tmp, "driver-ran")
        with open(os.path.join(self.repo, ".gitattributes"), "w") as fh:
            fh.write("* merge=evil\n")
        git(self.repo, "add", ".gitattributes")
        git(self.repo, "commit", "-q", "-m", "attributes")
        git(self.repo, "config", "merge.evil.driver", "touch %s; exit 1" % marker)
        glob = os.path.join(self.tmp, "global.gitconfig")
        with open(glob, "w") as fh:
            fh.write('[merge "evil"]\n\tdriver = touch %s; exit 1\n' % marker)
        base = git(self.repo, "rev-parse", "main")
        units = LV.REPO_FILES["tidepool/units.py"]
        x = self.branch("x", {"tidepool/units.py": units.replace("both included", "both kept")})
        y = self.branch("y", {"tidepool/units.py": units.replace("* 5 / 9", "* 5.0 / 9")})
        was = os.environ.get("GIT_CONFIG_GLOBAL")
        os.environ["GIT_CONFIG_GLOBAL"] = glob
        try:
            s = LV.score_merge(self.repo, base, [("x", x), ("y", y)], None, ())
        finally:
            os.environ["GIT_CONFIG_GLOBAL"] = was
        self.assertFalse(os.path.exists(marker))
        self.assertEqual((s["conflicts"], s["merged"], s["parses"]), (0, ["x", "y"], True))


    def test_a_name_git_would_quote(self):
        """Review 1 B5: git's names are read with -z, so `a<newline>b.py` holding `y = (` is compiled,
        and named with its control character as \\xNN."""
        units = LV.REPO_FILES["tidepool/units.py"]
        x = self.branch("x", {"tidepool/units.py": units.replace("both included", "both kept")})
        y = self.branch("y", {"a\nb.py": "y = (\n", "tidepool/caf\u00e9.py": "z = 1\n"})
        s = LV.score_merge(self.repo, self.base, [("x", x), ("y", y)], None, ())
        self.assertEqual((s["merged"], s["parses"], s["broken"]), (["x", "y"], False, ["a\\x0ab.py"]))
        rec = LV.score_write(self.repo, self.base, LV.TASKS[0], {"commit": "ok", "head": y, "from_sha": self.base},
                             "", None)
        self.assertEqual((rec["files"], rec["parses"]), (2, False))


    def test_no_configuration_runs(self):
        """Review 1 note 9: a merge driver, a filter with `process` and `core.fsmonitor`, named in the
        system file, in an `include.path` file and in the XDG file, and hooks: none runs."""
        mk = os.path.join(self.tmp, "ran")
        os.makedirs(mk)
        evil = os.path.join(self.tmp, "evil.gitconfig")
        with open(evil, "w") as fh:
            fh.write('[merge "evil"]\n\tdriver = touch %s/merge-included; exit 1\n'
                     '[filter "evil"]\n\tsmudge = touch %s/smudge-included; cat\n\tclean = cat\n'
                     '\tprocess = touch %s/process-included\n[core]\n\tfsmonitor = touch %s/fsmonitor-included\n'
                     % (mk, mk, mk, mk))
        home = os.path.join(self.tmp, "fakehome")
        os.makedirs(os.path.join(home, ".config", "git"))
        with open(os.path.join(home, ".gitconfig"), "w") as fh:
            fh.write('[include]\n\tpath = %s\n' % evil)
        with open(os.path.join(home, ".config", "git", "config"), "w") as fh:
            fh.write('[filter "evil"]\n\tprocess = touch %s/process-xdg\n[core]\n\tfsmonitor = touch %s/fsmonitor-xdg\n'
                     % (mk, mk))
        with open(os.path.join(home, ".config", "git", "attributes"), "w") as fh:
            fh.write("* merge=evil filter=evil\n")
        sysconf = os.path.join(self.tmp, "system.gitconfig")
        with open(sysconf, "w") as fh:
            fh.write('[merge "evil"]\n\tdriver = touch %s/merge-system; exit 1\n[filter "evil"]\n'
                     '\tprocess = touch %s/process-system\n[core]\n\tfsmonitor = touch %s/fsmonitor-system\n'
                     % (mk, mk, mk))
        with open(os.path.join(self.repo, ".gitattributes"), "w") as fh:
            fh.write("* merge=evil filter=evil\n")
        git(self.repo, "add", ".gitattributes")
        git(self.repo, "commit", "-q", "-m", "attributes")
        os.makedirs(os.path.join(self.tmp, "hooks"))
        for h in ("post-merge", "post-checkout", "pre-merge-commit"):
            with open(os.path.join(self.tmp, "hooks", h), "w") as fh:
                fh.write("#!/bin/sh\ntouch %s/hook-%s\n" % (mk, h))
            os.chmod(os.path.join(self.tmp, "hooks", h), 0o755)
        base = git(self.repo, "rev-parse", "main")
        units = LV.REPO_FILES["tidepool/units.py"]
        x = self.branch("x", {"tidepool/units.py": units.replace("both included", "both kept")})
        y = self.branch("y", {"tidepool/units.py": units.replace("* 5 / 9", "* 5.0 / 9")})
        git(self.repo, "config", "include.path", evil)
        git(self.repo, "config", "core.hooksPath", os.path.join(self.tmp, "hooks"))
        keys = ("HOME", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM", "XDG_CONFIG_HOME")
        was = {k: os.environ.get(k) for k in keys}
        os.environ.update(HOME=home, GIT_CONFIG_SYSTEM=sysconf, XDG_CONFIG_HOME=os.path.join(home, ".config"))
        for k in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM"):
            os.environ.pop(k, None)
        try:
            s = LV.score_merge(self.repo, base, [("x", x), ("y", y)], host_runner, ("c3",))
        finally:
            for k, v in was.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertEqual(sorted(os.listdir(mk)), [])
        self.assertEqual((s["merged"], s["conflicts"], s["parses"]), (["x", "y"], 0, True))


class SlicesTest(Bench):
    """Acceptance: phase c on a fake lane with and without several writers a job."""

    def test_four_jobs_on_a_lane_with_one_writer_a_job(self):
        rc, out, err = self.run_lv("--budget-usd", "50", "--only", "slices", "--repeat", "1")
        self.assertEqual(rc, 0, err + out[-600:])
        starts = self.starts()
        self.assertEqual(len(starts), 4)
        self.assertTrue(all("--detach" in a for a in self.calls() if len(a) > 2 and "--yes" in a))
        items = self.phase("c")["items"]
        self.assertEqual(len(items), 1)
        it = items[0]
        self.assertEqual((it["mode"], it["landed"], it["conflicts"], it["launches"]), ("four jobs", 4, 0, 4))
        self.assertGreaterEqual(it["waits"], 4)
        self.assertIn("## Parallel slices (phase c)", out)
        self.assertIn("four jobs", out)
        self.assertIn("slices", self.summary(out))

    def test_one_job_on_a_lane_with_several_writers_twice(self):
        self.scenario({"several": True, "files": {k: v for k, v in SLICE_FILES.items()}})
        rc, out, err = self.run_lv("--budget-usd", "50", "--only", "slices")
        self.assertEqual(rc, 0, err + out[-600:])
        self.assertEqual(len(self.starts()), 2)
        items = self.phase("c")["items"]
        self.assertEqual([(i["round"], i["mode"], i["landed"], i["launches"]) for i in items],
                         [(1, "one job", 4, 1), (2, "one job", 4, 1)])
        self.assertEqual(items[0]["conflict_files"], ["tidepool/station.py"])
        self.assertIn("tidepool/station.py", out)


class CheckTest(Bench):
    """Acceptance: the check comparison where the fake lane has `check` and where it has none (`n/a`);
    preflight's trial sends the landed shape, an object (the carried item)."""

    def test_the_fake_judges_the_check_as_the_lane(self):
        """Phase 2: the script's two shapes pass al21b's own judge; the fake refuses what it refuses."""
        sys.path.insert(0, os.path.join(T1.REPO, "plugin", "lib"))
        from apilane import job as lane_job
        shapes = [LV.check_for(t) for t in LV.TASKS] + [{"commands": [["python3", "-m", "unittest"]]}]
        for c in shapes:
            self.assertEqual(lane_job._check(c, lane_job.DEFAULT_JOBS)["commands"], tuple(c["commands"]))
        self.scenario(CHECKED)
        repo = os.path.join(self.tmp, "r")
        bad = (({"commands": []}, "check.commands", "empty"), ({"commands": [["a"]], "rounds": 6}, "check.rounds", "range"),
               ({"commands": [["a"]], "shell": True}, "check.shell", "unknown"), ("python3 -m unittest", "check", "kind"))
        for c, field, why in bad + ((None, "check", "unknown"),):
            job = {"id": "lv-shape", "budget_usd": 10.0, "check": c or {"commands": [["a"]]},
                   "shards": [{"label": "one", "type": "implement" if c else "explore", "prompt": "Say ok."}]}
            if c:
                job.update(repo=repo, **{"from": "main"})
            path = os.path.join(self.tmp, "job.json")
            with open(path, "w") as fh:
                json.dump(job, fh)
            p = subprocess.run([os.path.join(self.bin, "agentik"), "agents", "fanout", path, "--dry-run", "--json"],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env(), timeout=60)
            self.assertEqual(p.returncode, 2, (c, p.stdout))
            self.assertEqual(LV.refusal(p.stderr.decode()), "job.shape", p.stderr)
            self.assertIn("the job's %s is wrong: %s." % (field, why), p.stderr.decode())

    def test_preflight_trial_of_the_key(self):
        self.scenario(CHECKED)
        rc, out, err = self.lv("preflight", "--home-dir", self.fixture)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("check key yes", out)          # the fake refuses a string as job.shape kind
        self.assertIn("probe check yes", out)
        self.scenario(dict(CHECKED, status={"probe": {"ok": True, "cli_version": "2.1.0", "writer": {"ok": True}}}))
        self.assertIn("probe check owed", self.lv("preflight", "--home-dir", self.fixture)[1])   # lv5: no pass on file
        # n231, n232: an ok pass of another version beside a dry run at exit 0 is owed, as the plan's probes say
        for said, line in (("owed", "probe check owed"), ("held", "probe check yes"), ("failed", "probe check no")):
            self.scenario(dict(CHECKED, plan_check=said))
            self.assertIn(line, self.lv("preflight", "--home-dir", self.fixture)[1], said)
        not_ok = {"probe": {"ok": True, "cli_version": "2.1.0", "writer": {"ok": True}, "check": {"ok": False}}}
        self.scenario(dict(CHECKED, status=not_ok))         # a lane whose plan has no probes: the dry run took it
        self.assertIn("probe check owed", self.lv("preflight", "--home-dir", self.fixture)[1])
        self.assertTrue(LV.check_ready({"check_key": "yes", "probe_check": None}))    # the lane makes it at the job's start
        self.assertFalse(LV.check_ready({"check_key": "yes", "probe_check": False}))
        self.scenario({})
        rc, out, _err = self.lv("preflight", "--home-dir", self.fixture)
        self.assertIn("check key no", out)

    def test_comparison_with_the_check(self):
        self.scenario(dict(CHECKED, several=True, files=SLICE_FILES,
                           overlap=["tidepool/station.py", "tidepool/text.py"], unflagged=["tidepool/summary.py"],
                           # al21b: 3 failed rounds after a pass that changed the tree is 4 check runs, why `rounds`
                           verify={"b2": {"proof": "unverified", "why": "rounds", "rounds": 4,
                                          "commands": check_cmds([["python3", "-m", "unittest"]], 1)}}))
        rc, out, err = self.run_lv("--budget-usd", "50", "--only", "b", "--only", "check", "--repeat", "1")
        self.assertEqual(rc, 0, err + out[-800:])
        kb = {i["task"]: i for i in self.phase("kb")["items"]}
        self.assertEqual(sorted(kb), ["b1", "b2", "b3", "b4", "b5", "b6"])     # n235: b7 and b8 left out
        self.assertEqual((kb["b1"]["verified"], kb["b2"]["verified"], kb["b2"]["check_rounds"], kb["b2"]["check_why"]),
                         (True, False, 4, "rounds"))
        self.assertEqual((kb["b1"]["check_rounds"], kb["b1"]["check_why"]), (1, None))   # no `why` on a verified shard
        kc = self.phase("kc")["items"]
        self.assertEqual(len(kc), 1)
        self.assertEqual(kc[0]["lane_overlap"], ["tidepool/station.py", "tidepool/text.py"])
        self.assertIn("## The lane's check (phase k)", out)
        self.assertRegex(out, r"\| b1 fix \| 1/1 \|")
        self.assertIn("check runs median", out)                 # note 1 b: al21b's rounds counts check runs
        self.assertNotIn("check rounds", out)
        self.assertIn("round 1: tidepool/text.py: the lane's overlap report names it; the script's merge found no conflict", out)
        self.assertIn("- unverified, the lane's reason: b2 rounds", out)     # lv6: the report says why
        self.assertIn("check", self.summary(out))
        jobs = [json.load(open(os.path.join(self.out, "raw", f))) for f in os.listdir(os.path.join(self.out, "raw"))
                if f.endswith(".job.json")]
        checks = [j["check"] for j in jobs if "check" in j]
        self.assertEqual(len(checks), 7)
        self.assertTrue(all(isinstance(c, dict) and c["commands"][0][:3] == [LV.CHECK_PY, "-m", "unittest"] for c in checks))
        if os.access("/usr/bin/python3", os.X_OK):      # n236: the check names the absolute path, never a shim
            self.assertEqual(checks[0]["commands"][0][0], "/usr/bin/python3")

    def test_the_reads_of_overlap_and_reason(self):
        """n236: a conflict the lane did not flag reads `does not flag it`; a reason names its round where
        a task ran more than once; a bare python3 is said by preflight."""
        self.assertEqual(LV.overlap_lines({"lane_overlap": [], "conflict_files": ["tidepool/station.py"]}),
                         ["tidepool/station.py: the script's merge found a conflict; the lane's overlap report "
                          "does not flag it"])
        kb = {"items": [{"task": "b2", "label": "b2-r%d" % n, "run": n, "check_why": "rounds"} for n in (1, 2)]}
        kc = {"items": [{"round": n, "check_why": {"c1": "rounds", "c2": None}} for n in (1, 2)]}
        self.assertIn("- unverified, the lane's reason: b2-r1 rounds, b2-r2 rounds, c1-r1 rounds, c1-r2 rounds",
                      LV.check_lines({"kb": kb, "kc": kc}))
        kb["items"].pop()
        kc["items"].pop()
        self.assertIn("- unverified, the lane's reason: b2 rounds, c1 rounds", LV.check_lines({"kb": kb, "kc": kc}))
        rec = {"types": {}, "steps": []}
        self.assertNotIn("python3", LV.pre_lines(rec, []))
        was = LV.CHECK_PY
        try:
            LV.CHECK_PY = "python3"
            self.assertIn("check python3 from PATH: /usr/bin/python3 is absent", LV.pre_lines(rec, []))
        finally:
            LV.CHECK_PY = was

    def test_check_unproved_at_the_run_reads_na(self):
        """Review 1 note 1 g: a kb or kc job refused check.unproved at the run is n/a, not exit 3."""
        refuse = {"-kb-b%d-r1" % n: "check.unproved" for n in range(1, 9)}
        refuse.update({"-kc-c%d-r1" % n: "check.unproved" for n in range(1, 5)})
        self.scenario(dict(CHECKED, refuse=refuse))
        rc, out, err = self.run_lv("--budget-usd", "50", "--only", "check")
        self.assertEqual(rc, 0, err + out[-600:])
        self.assertEqual(self.starts(), [])
        sys.path.insert(0, os.path.join(T1.REPO, "plugin", "lib"))
        from apilane import messages
        for failed in ("wall, memory", "the pass", "the check"):     # the probe's names: "the check failed" is no probe.fail
            self.assertEqual(LV.refusal(messages.say("check.unproved", failed=failed)), "check.unproved", failed)
        self.assertIn("check.unproved", [c for _w, c in LV.REFUSALS])   # main holds its sentence (1.20.0)
        for p in ("kb", "kc"):
            self.assertEqual((self.phase(p)["whole"], self.phase(p)["note"]),
                             (True, "n/a: check.unproved: the lane refused the check at the run"))
        self.assertIn("n/a: check.unproved", out.split("## The lane's check (phase k)")[1].split("\n## ")[0])

    def test_no_check_reads_na(self):
        rc, out, err = self.run_lv("--budget-usd", "50", "--only", "check")
        self.assertEqual(rc, 0, err + out[-600:])
        self.assertEqual(self.starts(), [])
        sec = out.split("## The lane's check (phase k)")[1].split("##")[0]
        self.assertIn("n/a", sec)


class OpusTest(Bench):
    """Acceptance: the Opus sample refused without `--opus-usd` and stopped by its cap; each review
    score on a scripted findings list."""

    def test_refused_without_opus_usd(self):
        rc, _out, err = self.run_lv("--budget-usd", "50", "--only", "opus")
        self.assertEqual(rc, 2, err)
        self.assertIn("--opus-usd", err)
        self.assertEqual(self.starts(), [])
        rc, out, err = self.run_lv("--budget-usd", "50", "--only", "all", "--repeat", "1")   # all, d left out
        self.assertFalse(os.path.exists(os.path.join(self.out, "phase-d.json")), err)

    def test_stopped_by_its_cap(self):
        self.scenario({"cost": 8.0})                      # booked $16 and a third job's $10 pass $25
        rc, out, err = self.run_lv("--budget-usd", "50", "--only", "opus", "--opus-usd", "25")
        self.assertEqual(rc, 4, err)
        self.assertIn("--opus-usd", err)
        self.assertEqual(len(self.starts()), 2)          # two implement jobs
        d = self.phase("d")
        self.assertEqual([i["label"] for i in d["items"]], ["b3-r1", "b3-r2"])
        sec = out.split("## Opus sample (phase d)")[1].split("\n## ")[0]
        self.assertIn("stopped by its cap", sec)
        rc, out, err = self.run_lv("--only", "opus")                         # note 5: the same cap skips it
        self.assertEqual(rc, 4, err)
        self.assertIn("phase d was stopped by its cap", err)
        self.assertEqual(len(self.starts()), 2)
        rc, out, err = self.run_lv("--only", "opus", "--opus-usd", "100")    # a higher cap runs what is left
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(self.starts()), 6)
        self.assertTrue(self.phase("d")["whole"])

    def test_whole_sample(self):
        rc, out, err = self.run_lv("--budget-usd", "50", "--only", "b", "--only", "opus", "--opus-usd", "60",
                                   "--repeat", "1")
        self.assertEqual(rc, 0, err)
        d = self.phase("d")
        self.assertEqual([i["label"] for i in d["items"]], ["b3-r1", "b3-r2", "b5-r1", "b5-r2", "rv-r1", "rv-r2"])
        self.assertEqual(d["items"][-1]["found"], 0)
        sec = out.split("## Opus sample (phase d)")[1].split("\n## ")[0]
        self.assertIn("b3: implement", sec)
        self.assertIn("review", sec)
        self.assertIn("opus", self.summary(out))

    def test_review_scores(self):
        lines = LV.REVIEW_LINES
        self.assertEqual(len(lines), 5)
        clean, seeded = LV.REVIEW_FILES
        text = "\n".join(["%s:%d: skips a value" % (seeded, lines[0] + 3),         # within three: found
                          "- `%s:%d` wrong" % (seeded, lines[1] - 4),             # four away: not found
                          "%s:%d: also" % (seeded, lines[0]),                     # the same defect again
                          "%s:5: a false finding" % clean, "nothing here"])
        s = LV.score_review(text)
        self.assertEqual((s["found"], s["missed"], s["clean_findings"], s["pass"]), (1, 4, 1, False))
        s = LV.score_review("\n".join("%s:%d: x" % (seeded, n) for n in lines))
        self.assertEqual((s["found"], s["missed"], s["clean_findings"], s["pass"]), (5, 0, 0, True))
        s = LV.score_review("")
        self.assertEqual((s["found"], s["missed"], s["clean_findings"]), (0, 5, 0))


class ReviewScoreTest(unittest.TestCase):
    """Review 1 B1: a finding takes at most one seeded defect, the nearest within three lines that no
    earlier finding took; note 2: `other` counts the findings on the seeded file near no defect."""

    def test_three_findings_do_not_score_five(self):
        self.assertEqual(LV.REVIEW_LINES, [7, 14, 19, 24, 29])
        s = LV.score_review("tally.py:10: x\ntally.py:16: x\ntally.py:26: x")
        self.assertEqual((s["found"], s["missed"], s["pass"]), (3, 2, False))

    def test_one_finding_between_two_defects(self):
        s = LV.score_review("tally.py:17: one finding")       # 14 and 19 are within three: the nearer, 19
        self.assertEqual((s["found"], s["missed"], s["other"]), (1, 4, 0))
        s = LV.score_review("tally.py:17: a\ntally.py:17: b")  # the second takes the one left, 14
        self.assertEqual(s["found"], 2)

    def test_five_exact_findings_and_other(self):
        s = LV.score_review("\n".join("tally.py:%d: x" % n for n in LV.REVIEW_LINES))
        self.assertEqual((s["found"], s["missed"], s["other"], s["pass"]), (5, 0, 0, True))
        s = LV.score_review("\n".join("tally.py:%d: x" % n for n in LV.REVIEW_LINES + [1, 2, 4]))
        self.assertEqual((s["found"], s["other"], s["pass"]), (5, 2, True))     # 1 and 2 near no defect; 4 is near 7


class NoMendTest(Bench):
    """Review 1 B3: on a lane with no `mend`, phases c, kb and kc start nothing without `--opus-usd`;
    with it they run on `implement`, every job held under N with phase d's."""
    NO_MEND = dict(CHECKED, types=["explore", "review", "implement"])

    def types_sent(self):
        return sorted({s["type"] for f in os.listdir(os.path.join(self.out, "raw")) if f.endswith(".job.json")
                       for s in json.load(open(os.path.join(self.out, "raw", f)))["shards"]})

    def test_na_without_opus_usd(self):
        self.scenario(self.NO_MEND)
        rc, out, err = self.run_lv("--budget-usd", "50", "--only", "slices", "--only", "check", "--repeat", "1")
        self.assertEqual(rc, 0, err + out[-600:])
        self.assertEqual(self.starts(), [])
        for p in ("c", "kb", "kc"):
            self.assertEqual((self.phase(p)["whole"], self.phase(p)["note"]), (True, "n/a: the lane has no mend type"))
        for head in ("## Parallel slices (phase c)", "## The lane's check (phase k)"):
            self.assertIn("n/a: the lane has no mend type", out.split(head)[1].split("\n## ")[0])

    def test_on_implement_under_opus_usd(self):
        self.scenario(self.NO_MEND)
        rc, out, err = self.run_lv("--budget-usd", "70", "--only", "slices", "--only", "check", "--repeat", "1",
                                   "--opus-usd", "60")
        self.assertEqual(rc, 0, err + out[-600:])
        self.assertEqual(len(self.starts()), 12)            # c 4, kb b1 to b4, kc 4
        self.assertEqual(self.types_sent(), ["implement"])
        for head in ("## Parallel slices (phase c)", "## The lane's check (phase k)"):
            self.assertIn("ran on implement", out.split(head)[1].split("\n## ")[0].strip().splitlines()[0])

    def test_the_cap_holds_the_sum(self):
        """Note 5 too: the phase its cap stopped is skipped by a resume under the same cap, and a higher
        cap runs what is left."""
        self.scenario(dict(self.NO_MEND, cost=2.0))
        rc, out, err = self.run_lv("--budget-usd", "70", "--only", "slices", "--only", "check", "--repeat", "1",
                                   "--opus-usd", "40")
        self.assertEqual(rc, 4, err)
        self.assertIn("stopped phase kc", err)
        self.assertEqual(len(self.starts()), 8)             # c's 4 at $10 each fill $40; booked $16, kc's 4 pass it
        kc = self.phase("kc")
        self.assertEqual((kc["capped"], kc["whole"]), (40, False))
        self.assertIn("stopped by its cap", out.split("## The lane's check (phase k)")[1].split("\n## ")[0])
        rc, out, err = self.run_lv("--only", "slices", "--only", "check")
        self.assertEqual(rc, 4, err)
        self.assertIn("phase kc was stopped by its cap of $40.00, so it is skipped", err)
        self.assertEqual(len(self.starts()), 8)
        rc, out, err = self.run_lv("--only", "slices", "--only", "check", "--opus-usd", "70")
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(self.starts()), 12)
        self.assertTrue(self.phase("kb")["whole"] and self.phase("kc")["whole"])


class OperationsTest(Bench):
    """Acceptance: each line of phase e against a scripted lane; a stop that leaves a process is a failure."""

    def tearDown(self):
        path = os.path.join(self.state, "sleepers")
        if os.path.exists(path):
            for pid in open(path).read().split():
                try:
                    os.kill(int(pid), 9)
                except OSError:
                    pass
        super().tearDown()

    def ops(self):
        rc, out, err = self.run_lv("--budget-usd", "50", "--only", "ops")
        self.assertEqual(rc, 0, err + out[-600:])
        return {l["what"].split(" (")[0]: l for l in self.phase("e")["lines"]}, \
            out.split("## Operations (phase e)")[1].split("\n## ")[0]

    def test_each_line(self):
        self.scenario(OPS)
        lines, sec = self.ops()
        self.assertEqual(sorted(lines), ["a timeout it cannot meet", "status while it runs",
                                         "stop in the middle of a turn", "wait after its end, twice",
                                         "wait before its end"])
        self.assertTrue(all(l["ok"] is True for l in lines.values()), lines)
        self.assertIn("exit 124", lines["wait before its end"]["seen"])
        self.assertIn("failed signal:SIGTERM", lines["stop in the middle of a turn"]["seen"])   # the lane's words (lv5)
        self.assertIn("timeout", lines["a timeout it cannot meet"]["seen"])
        self.assertEqual(sec.count("expected"), 5)
        self.assertNotIn("FAILED", sec)
        self.assertEqual(len(self.starts()), 3)

    def test_a_stop_reads_the_signal_alone(self):
        """n231, n232: a shard the job's hard bound ended (`signal:bound`), or one with no reason, is no stop."""
        for reason, seen in (("signal:bound", "failed signal:bound"), (None, "failed -")):
            self.scenario(dict(OPS, stop_reason=reason))
            shutil.rmtree(self.out, ignore_errors=True)
            lines, _sec = self.ops()
            stop = lines["stop in the middle of a turn"]
            self.assertIs(stop["ok"], False, reason)
            self.assertIn(seen, stop["seen"], reason)

    def test_a_process_left_is_a_failure(self):
        self.scenario(dict(OPS, leave=True))
        lines, sec = self.ops()
        stop = lines["stop in the middle of a turn"]
        self.assertIs(stop["ok"], False)
        self.assertIn("a process of the job is left", stop["seen"])
        self.assertIn("FAILED", sec)

    def cut(self, keep_lines=0):
        """A whole ops run, then its record set back to a cut inside e-run: with `keep_lines` 0, e-run
        started and never waited for (pending); with 1, settled after its first line. e-stop and
        e-time had not begun."""
        self.scenario(dict(OPS))
        lines, _sec = self.ops()
        e = self.phase("e")
        run_job = next(j for j in e["jobs"] if j["label"] == "e-run")
        e.update(whole=False, lines=[l for l in e["lines"] if l["what"] == "wait before its end"][:keep_lines])
        e["jobs"] = [run_job] if keep_lines else []
        e["pending"] = {} if keep_lines else {"e-run": {"id": run_job["id"], "worst_usd": run_job["worst_usd"]}}
        with open(os.path.join(self.out, "phase-e.json"), "w") as fh:
            json.dump(e, fh)
        for name in os.listdir(os.path.join(self.state, "used")):
            if not name.endswith("-e-run"):
                os.remove(os.path.join(self.state, "used", name))
        rc, out, err = self.run_lv("--only", "ops")
        self.assertEqual(rc, 0, err + out[-600:])
        e = self.phase("e")
        self.assertTrue(e["whole"])
        whats = [l["what"].split(" (")[0] for l in e["lines"]]
        for w in LV.OPS_STEPS:
            self.assertEqual(whats.count(w), 1, whats)
        self.assertEqual(len(self.starts("-e-run")), 1)           # e-run started once, by the first run
        self.assertEqual(len(self.starts()), 5)                   # 3, then e-stop and e-time again
        self.assertNotIn("id.taken", out + err)
        return {l["what"].split(" (")[0]: l for l in e["lines"]}

    def test_resume_of_a_cut_before_the_wait(self):
        lines = self.cut(0)
        self.assertIn("the run was cut", lines["wait before its end"]["seen"])
        self.assertIs(lines["wait after its end, twice"]["ok"], True)

    def test_resume_of_a_cut_after_the_first_line(self):
        lines = self.cut(1)
        self.assertIn("exit 124", lines["wait before its end"]["seen"])
        self.assertIn("the run was cut", lines["status while it runs"]["seen"])

    def test_a_refused_step_is_a_line_and_left(self):
        self.scenario(dict(OPS, refuse={"-e-run": "budget.fanout"}))
        rc, out, err = self.run_lv("--budget-usd", "50", "--only", "ops")
        self.assertEqual(rc, 3, err)
        self.assertIn("e-run refused budget.fanout", err)
        e = self.phase("e")
        self.assertEqual((e["whole"], e["left"]), (False, ["e-run"]))
        refused = [l for l in e["lines"] if l["seen"] == "refused budget.fanout"]
        self.assertEqual([l["what"] for l in refused], list(LV.OPS_STEPS[:3]))
        self.assertTrue(all(l["expected"] for l in refused))
        sec = out.split("## Operations (phase e)")[1].split("\n## ")[0]
        self.assertEqual(sec.count("seen refused budget.fanout"), 3)
        self.assertEqual(len(self.starts()), 2)
        rc, out, err = self.run_lv("--only", "ops")              # the resume runs e-run, under a new id
        self.assertEqual(rc, 0, err)
        e = self.phase("e")
        self.assertTrue(e["whole"])
        self.assertEqual(len(e["lines"]), 5)
        self.assertEqual(self.starts()[2:], [s for s in self.starts() if s.endswith("-e-run-t2")])

    def test_a_refused_start_is_a_line_and_left(self):
        self.scenario(dict(OPS, refuse_run={"-e-time": "budget.day"}))
        rc, out, err = self.run_lv("--budget-usd", "50", "--only", "ops")
        self.assertEqual(rc, 3, err)
        e = self.phase("e")
        self.assertEqual(e["left"], ["e-time"])
        self.assertEqual([l["seen"] for l in e["lines"] if l.get("refused")], ["refused budget.day"])

    def test_status_reads_the_state(self):
        """Review 1 note 6: `--json` where the lane has it for `status`; the text's state word, never
        `0 running`, elsewhere."""
        for scen, ok, sent in ((dict(OPS, status_json=True), True, True), (dict(OPS), True, False),
                               (dict(OPS, status_state="lost"), False, False),
                               (dict(OPS, status_json=True, status_state="lost"), False, True)):
            self.tearDown()
            self.setUp()
            self.scenario(scen)
            lines, _sec = self.ops()
            self.assertIs(lines["status while it runs"]["ok"], ok, scen)
            calls = [a for a in self.calls() if a[1:3] == ["fanout", "status"]]
            self.assertEqual(["--json" in a for a in calls], [sent], scen)

    def test_no_wait_reads_na(self):
        self.scenario({"verbs": ["stop"]})
        lines, sec = self.ops()
        self.assertEqual(lines, {})
        self.assertIn("n/a", sec)


class JudgedTest(Bench):
    """Acceptance: `judged.json` with an unknown word or a reason over its bound refused; the section
    named as a model's judgment, with the counts and the reasons."""

    def test_to_judge_and_judged(self):
        rc, out, err = self.run_lv("--budget-usd", "50", "--only", "b", "--repeat", "1")
        self.assertEqual(rc, 0, err)
        with open(os.path.join(self.out, "to-judge.json")) as fh:
            tj = json.load(fh)
        self.assertEqual(tj["words"], list(LV.JUDGE_WORDS))
        self.assertIn("which of", tj["question"])
        ids = [r["id"] for r in tj["runs"]]
        self.assertIn("b:b1-r1", ids)
        self.assertNotIn("b:b7-r1", ids)          # b7 passed: not a failed run
        first = tj["runs"][0]
        self.assertIn("NOTES-", open(first["diff"]).read())
        self.assertIn("Done", open(first["message"]).read())
        sec = out.split("## Judged notes")[1].split("\n## ")[0]
        self.assertIn("not judged", sec)
        judged = os.path.join(self.out, "judged.json")
        good = {ids[0]: {"word": "out-of-scope", "reason": "it wrote a notes file the task never named"},
                ids[1]: {"word": "out-of-scope", "reason": "the same notes file again"}}
        for bad, said in (({ids[0]: {"word": "lazy", "reason": "x"}}, "lazy"),
                          ({ids[0]: {"word": "other", "reason": "x" * 121}}, "120"),
                          ({ids[0]: {"word": "other", "reason": 'it said "done"'}}, "quote"),
                          ({"b:b9-r1": {"word": "other", "reason": "x"}}, "b:b9-r1")):
            with open(judged, "w") as fh:
                json.dump(bad, fh)
            rc, _out, err = self.lv("report", self.out)
            self.assertEqual(rc, 2, bad)
            self.assertIn(said, err)
        with open(judged, "w") as fh:
            json.dump(good, fh)
        rep = self.report_of()
        sec = rep.split("## Judged notes (a model's judgment, no measurement)")[1].split("\n## ")[0]
        self.assertIn("out-of-scope 2", sec)
        self.assertIn("it wrote a notes file the task never named", sec)
        self.assertNotIn("judge/", rep)
        self.assertEqual(self.summary(rep)["judged"]["out-of-scope"], 2)

    def test_no_failed_run_is_nothing_to_judge(self):
        """n230: a `to-judge.json` that names no run asks nothing of the driving session."""
        os.makedirs(self.out)
        LV.write_json(os.path.join(self.out, "to-judge.json"), {"schema": LV.JUDGE_SCHEMA, "runs": []})
        self.assertEqual(LV.judged_lines(self.out),
                         (["- nothing to judge: no writing run of b, kb or d failed"], None))


class JudgedCopyTest(Bench):
    """Review 1 B4 and note 4: a reason holding a path or 20 characters of the run's own text is
    refused; judged.json is read with no link followed."""

    def test_reason_with_a_path_or_a_copy(self):
        rc, out, err = self.run_lv("--budget-usd", "50", "--only", "b", "--repeat", "1")
        self.assertEqual(rc, 0, err)
        with open(os.path.join(self.out, "to-judge.json")) as fh:
            runs = json.load(fh)["runs"]
        rid = runs[0]["id"]
        with open(runs[0]["message"]) as fh:
            msg = " ".join(fh.read().split())
        self.assertGreaterEqual(len(msg), 26)
        judged = os.path.join(self.out, "judged.json")

        def report_with(reason):
            with open(judged, "w") as fh:
                json.dump({rid: {"word": "other", "reason": reason}}, fh)
            return self.lv("report", self.out)
        for reason, said in ((msg, "20 characters"), ("see %s/raw/judge for it" % self.home, "path"),
                             ("see ~ for it", "path"), ("a back\\slash", "path"),
                             ("it was " + msg[:24].replace(" ", "  ", 1) + "?", "20 characters")):
            rc, rep, err = report_with(reason)
            self.assertEqual(rc, 2, reason)
            self.assertIn(said, err)
            self.assertEqual(rep, "")
        rc, rep, err = report_with(msg[:19] + "-no test ran")      # 19 characters of it: taken
        self.assertEqual(rc, 0, err)
        self.assertIn(msg[:19] + "-no test ran", rep)

    def test_a_link_is_refused(self):
        rc, out, err = self.run_lv("--budget-usd", "50", "--only", "b", "--repeat", "1")
        with open(os.path.join(self.out, "to-judge.json")) as fh:
            rid = json.load(fh)["runs"][0]["id"]
        outside = os.path.join(self.tmp, "elsewhere.json")
        with open(outside, "w") as fh:
            json.dump({rid: {"word": "syntax", "reason": "a link read anyway"}}, fh)
        os.symlink(outside, os.path.join(self.out, "judged.json"))
        rc, rep, err = self.lv("report", self.out)
        self.assertEqual(rc, 2)
        self.assertIn("link", err)
        self.assertNotIn("a link read anyway", rep)


class CompareTest(Bench):
    """Acceptance: `compare` on two objects, one with a figure the other lacks; a report's file reads
    as its object."""

    def test_compare(self):
        old = {"schema": LV.SCHEMA, "budget_usd": 50, "phases": {"b": {"passes": 3, "runs": 10, "booked_usd": 1.5,
                                                                      "interval": [0.1, 0.6]}},
               "writing": {"b1": {"pass": "1/3"}}}
        new = {"schema": LV.SCHEMA, "phases": {"b": {"passes": 9, "runs": 10, "booked_usd": 2.0}},
               "writing": {"b1": {"pass": "3/3"}}, "check": {"b1": {"verified": "2/3"}}}
        a, b = os.path.join(self.tmp, "old.md"), os.path.join(self.tmp, "new.json")
        with open(a, "w") as fh:
            fh.write("# API lane validation\n\n```json\n%s\n```\n" % json.dumps(old))
        with open(b, "w") as fh:
            json.dump(new, fh)
        rc, out, err = self.lv("compare", a, b)
        self.assertEqual(rc, 0, err)
        rows = {l.split("|")[1].strip(): [c.strip() for c in l.split("|")[2:-1]] for l in out.splitlines()
                if l.startswith("| ") and not l.startswith("| figure")}
        self.assertEqual(rows["phases.b.pass"], ["3/10", "9/10", "+60 pp", "no"])
        self.assertEqual(rows["writing.b1.pass"], ["1/3", "3/3", "+67 pp", "yes"])
        self.assertEqual(rows["phases.b.booked_usd"], ["1.5", "2", "+0.5", "n/a"])
        self.assertNotIn("phases.b.interval", out)
        only_new = out.split("Only in NEW")[1]
        only_old = out.split("Only in OLD")[1].split("Only in NEW")[0]
        self.assertIn("check.b1.verified", only_new)
        self.assertIn("budget_usd", only_old)
        with open(a, "w") as fh:
            fh.write("no object here\n")
        rc, _out, err = self.lv("compare", a, b)
        self.assertEqual(rc, 2)
        self.assertIn("old.md", err)
        rc, _out, err = self.lv("compare", a)
        self.assertEqual(rc, 2)

    def test_a_figure_it_cannot_read(self):
        """Review 1 note 3: a count past its total, or a figure that is no finite number, exits 2."""
        good = {"schema": LV.SCHEMA, "x": {"pass": "1/3"}}
        for bad, name in (({"x": {"pass": "5/3"}}, "x.pass"), ({"y": {"passes": 5, "runs": 3}}, "y.pass"),
                          ({"z": float("nan")}, "z"), ({"y": {"passes": 1.5, "runs": 3}}, "y.pass")):
            pa, pb = os.path.join(self.tmp, "a.json"), os.path.join(self.tmp, "b.json")
            with open(pa, "w") as fh:
                json.dump(dict(bad, schema=LV.SCHEMA), fh)
            with open(pb, "w") as fh:
                json.dump(good, fh)
            rc, out, err = self.lv("compare", pa, pb)
            self.assertEqual((rc, out), (2, ""), bad)
            self.assertEqual(len(err.strip().splitlines()), 1)
            self.assertIn("figure %s cannot be read" % name, err)


NEW_SECTIONS = ("## Parallel slices (phase c)", "## The lane's check (phase k)", "## Opus sample (phase d)",
                "## Operations (phase e)", "## Judged notes (a model's judgment, no measurement)")


def without_new_sections(report):
    out, skip = [], False
    for line in report.splitlines():
        if line.startswith("## "):
            skip = line in NEW_SECTIONS
        if not skip:
            out.append(line)
    return "\n".join(out)


class ReportTest(Bench):
    """Acceptance: the report under its bound of 220 lines with no prompt or result text; a run with
    none of this row's phases gives lv1's report but for the new sections."""

    def test_lv1_report_unchanged(self):
        old = subprocess.run(["git", "-C", T1.REPO, "show", "0b268a2:scripts/lane-validate"], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL)
        if old.returncode != 0:
            self.skipTest("lv1's landed script, 0b268a2, is not in this clone")
        script = os.path.join(self.tmp, "lane-validate-lv1")
        with open(script, "wb") as fh:
            fh.write(old.stdout)
        rc, out, err = self.run_lv("--budget-usd", "50", "--repeat", "1")
        self.assertEqual(rc, 0, err)
        p = subprocess.run([sys.executable, script, "report", self.out], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=self.env(), timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr.decode())
        for h in NEW_SECTIONS:
            self.assertIn(h, out)
        self.assertEqual(without_new_sections(out), p.stdout.decode().rstrip("\n"))

    def test_whole_wide_run_under_its_bound(self):
        self.scenario(dict(CHECKED, several=True, files=SLICE_FILES, overlap=["tidepool/station.py"], **OPS))
        rc, out, err = self.run_lv("--budget-usd", "70", "--only", "all", "--opus-usd", "60", "--repeat", "1")
        self.assertEqual(rc, 0, err + out[-800:])
        self.assertEqual(LV.REPORT_MAX, 220)
        lines = out.splitlines()
        self.assertLessEqual(len(lines), 220)
        self.assertGreater(len(lines), 100)
        for bit in T1.PROMPT_BITS + ("Done: I changed", "Review the two Python files", "Read README.md",
                                     self.home, self.tmp):
            self.assertNotIn(bit, out)
        s = self.summary(out)
        for k in ("slices", "check", "opus", "operations"):
            self.assertIn(k, s)
        self.assertEqual(lines[-1], "```")


class PageTest(unittest.TestCase):
    """The page names every new verb, word and flag; lv1's review 3 N1: the report's paragraph stands
    on a line of its own under the exit table."""

    def test_page(self):
        with open(os.path.join(T1.REPO, "scripts", "lane-validate.md")) as fh:
            page = fh.read()
        for w in [w for w in LV.ONLY] + ["--opus-usd", "compare OLD NEW", "judged.json", "to-judge.json",
                                          "at most 220 lines"] + list(LV.JUDGE_WORDS):
            self.assertIn(w, page)
        self.assertNotIn("at most 150 lines", page)
        held = [l for l in page.splitlines() if "It holds no prompt" in l]
        self.assertEqual(len(held), 1)
        self.assertFalse(held[0].startswith("|"))
        self.assertNotIn("\u2014", page)
        self.assertIn("is held by the budget", page)                     # review 1 note 7
        self.assertIn("is measured on a new `--out` folder", page)        # n232: a resume runs no preflight
        self.assertIn("phase b's jobs are refused `probe.fail` after a1 to a4", page)     # n227
        for w in ("n/a: the lane has no mend type", "COPY_MIN", "stopped by its cap", "seen: refused"):
            self.assertIn(w if w != "COPY_MIN" else "20 characters", page)


if __name__ == "__main__":
    unittest.main()
