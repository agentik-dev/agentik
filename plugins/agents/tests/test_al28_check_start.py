#!/usr/bin/python3
"""Packet al28-check-start: the plan, and the run before it reserves, starts each check command
once in the sandbox and refuses one that exits 126 or 127 there (`check.start`).

Run as `python3 tests/test_al28_check_start.py [Class]`. No test starts the real claude: every
repo is a throwaway in a temp folder, every turn a stand-in, every key made up and the probe's
verdict injected. The commands are real child processes in temp folders, under a list's copy for a
wall; `WallTest` alone runs this platform's real wall, where it has one. Stdlib, 3.9.
"""
import functools
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from _timing import scaled  # noqa: E402
import test_al20_writers_job as al20  # noqa: E402  (its writers' world and stand-ins)
import test_al21b_check_step as al21b  # noqa: E402  (its jobs with a check)
from apilane import check as C  # noqa: E402
from apilane import fanout as F  # noqa: E402
from apilane import ledger as L  # noqa: E402
from apilane import messages as M  # noqa: E402
from apilane import wall as WL  # noqa: E402

REPO = os.path.dirname(HERE)
code_of = al20.code_of
SH = "/bin/sh"
NOWHERE = "/nowhere-al28-made-up"


def open_wrap(argv, **_k):
    """A list's copy for a wall: the command runs as the runner built it."""
    return list(argv)


def script(folder, name, text, mode=0o755):
    path = os.path.join(folder, name)
    with open(path, "w") as fh:
        fh.write(text)
    os.chmod(path, mode)
    return path


class Bin:
    """A temp folder of made-up commands: a shim whose tool is missing (127), a script whose
    interpreter is missing (127), one whose interpreter is no executable (126)."""

    def make_bin(self):
        self.top = os.path.realpath(tempfile.mkdtemp(prefix="al28-"))
        self.addCleanup(shutil.rmtree, self.top, True)
        self.bin = os.path.join(self.top, "bin")
        self.fake_home = os.path.join(self.top, "home")
        os.mkdir(self.bin)
        os.mkdir(self.fake_home)
        self.shim = script(self.bin, "made-up-shim",
                           '#!%s\n%s/libexec/made-up-tool "$@"\n' % (SH, NOWHERE))
        self.orphan = script(self.bin, "made-up-orphan", "#!%s/bin/made-up-interp\n" % NOWHERE)
        plain = script(self.bin, "made-up-plain", "not a program\n", 0o644)
        self.noexec = script(self.bin, "made-up-noexec", "#!%s\n" % plain)


class StartTest(Bin, unittest.TestCase):
    """Ruling 1: `check.start` runs the command once through the runner, in a temp folder."""

    def setUp(self):
        self.make_bin()

    def start(self, argv, **kw):
        args = dict(dirs=[], env={}, memory_mb=1024, home=self.fake_home, path="/usr/bin:/bin",
                    wrap=open_wrap)
        args.update(kw)
        return C.start(argv, **args)

    def test_a_shim_and_a_missing_interpreter_exit_127(self):
        for argv in ([self.shim, "-m", "unittest"], [self.orphan]):
            rec = self.start(argv)
            self.assertEqual((rec["exit"], rec["cut"]), (127, None), argv)

    def test_an_interpreter_that_is_no_executable_exits_126(self):
        rec = self.start([self.noexec])
        self.assertEqual((rec["exit"], rec["cut"]), (126, None))

    def test_an_ordinary_command_gives_its_own_exit_in_an_empty_folder(self):
        rec = self.start([SH, "-c", 'test -z "$(ls -A)" && exit 3'])
        self.assertEqual((rec["exit"], rec["cut"]), (3, None))

    def test_a_slow_command_is_cut_near_two_seconds(self):
        self.assertEqual(C.START_SEC, 2)
        self.assertEqual(C.start.__kwdefaults__["wall_sec"], C.START_SEC)
        t0 = time.monotonic()
        with mock.patch.dict(C.start.__kwdefaults__, wall_sec=0.5):     # the default, cut short
            rec = self.start([SH, "-c", "sleep 30"])
        self.assertEqual((rec["exit"], rec["cut"]), (None, "wall"))
        self.assertLess(time.monotonic() - t0, scaled(6))

    def test_the_temp_folder_is_gone_and_a_refusal_is_none(self):
        rec = self.start([SH, "-c", "echo made-up output; exit 0"])
        self.assertEqual(rec["exit"], 0)
        top = os.path.dirname(os.path.dirname(os.path.dirname(rec["log"])))
        self.assertTrue(os.path.basename(top).startswith("apilane-start-"), top)
        self.assertFalse(os.path.lexists(top))
        self.assertIsNone(self.start(["made-up-relative/cmd"]))

    def test_the_tree_holds_empty_placeholders_with_their_modes(self):
        tree = [("100755", "scripts/check"), ("100644", "scripts/check.sh"),
                ("120000", "made-up-link"), ("160000", "made-up-sub"), ("100644", "../out"),
                ("100644", "/abs")]
        rec = self.start([SH, "-c", "test -x scripts/check && test -f scripts/check.sh && "
                          "! test -x scripts/check.sh && ! test -s scripts/check && "
                          "test -x made-up-link && test -d made-up-sub && ! test -e ../out && "
                          "exit 4"], tree=tree)
        self.assertEqual((rec["exit"], rec["cut"]), (4, None))


class PlanTest(Bin, al21b.Checks):
    """Rulings 2 and 3: with a proved pass on file the plan starts each command once."""

    def setUp(self):
        super().setUp()
        self.make_bin()
        self.started = []

    def start(self, argv, **k):
        self.started.append(list(argv))
        return C.start(argv, wrap=open_wrap, **k)

    def plan(self, job, proved=True, **kw):
        on_file = [] if proved is True else proved
        with mock.patch.object(F, "check_on_file", return_value=on_file):
            return F.plan(job, lane=self.lane(), roots=self.roots,
                          check_dirs=lambda d, home: list(d), start=self.start, **kw)

    def test_a_shim_and_a_missing_interpreter_are_refused(self):
        for argv, exit_ in (([self.shim, "-m", "unittest"], 127), ([self.orphan], 127),
                            ([self.noexec], 126)):
            code, fields = code_of(self.plan, self.cjob({"commands": [argv]}))
            self.assertEqual(code, "check.start", (argv, fields))
            self.assertEqual(fields["exit"], exit_)
            self.assertIn(os.path.basename(argv[0]), fields["command"])
        self.assertFalse(os.path.exists(os.path.join(self.roots.state, "usage.jsonl")))

    def test_an_ordinary_and_a_slow_command_pass(self):
        p = self.plan(self.cjob({"commands": [[SH, "-c", "exit 1"], [SH, "-c", "sleep 30"]]}))
        self.assertEqual(len(p["check"]["shards"][0]), 2)
        self.assertEqual(len(self.started), 2)

    def test_a_command_named_by_two_shards_starts_once(self):
        job = self.cjob({"commands": [[SH, "-c", "exit 0"]]}, shards=3,
                        own={0: [[SH, "-c", "exit 0"], [SH, "-c", "exit 2"]]})
        self.plan(job)
        self.assertEqual(sorted(a[-1] for a in self.started), ["exit 0", "exit 2"])

    def test_the_list_holds_one_refusal_a_command(self):
        refs = []
        p = self.plan(self.cjob({"commands": [[self.shim], [SH, "-c", "exit 0"], [self.orphan]]}),
                      refusals=refs)
        self.assertIsNotNone(p)
        self.assertEqual([(r.code, r.fields["exit"]) for r in refs],
                         [("check.start", 127), ("check.start", 127)])

    def test_the_run_holds_the_start_back_at_its_plan(self):
        with mock.patch.object(F, "check_on_file", return_value=[]):
            F.plan(self.cjob({"commands": [[self.shim]]}), lane=self.lane(), roots=self.roots,
                   check_dirs=lambda d, home: list(d), start=False)
        self.assertEqual(self.started, [])


class TreeTest(PlanTest):
    """Review 1's N1: the start's folder holds an empty placeholder, with its mode, for each path
    tracked at the job's base, and the folders between; past `check.START_PATHS` nothing starts."""

    BASH = "/bin/bash"

    def put(self, commit):
        os.makedirs(os.path.join(self.repo, "scripts"), exist_ok=True)
        script(os.path.join(self.repo, "scripts"), "check.sh", "exit 127\n", 0o644)
        script(os.path.join(self.repo, "scripts"), "check", "#!/bin/sh\nexit 127\n", 0o755)
        if commit:
            self.git("add", "scripts/check.sh", "scripts/check")
            self.git("commit", "-q", "-m", "made-up scripts")
            self.assertEqual(self.git("ls-tree", "main", "scripts/check").split()[0], "100755")

    def cmds(self):
        return [[self.BASH, "scripts/check.sh"], [SH, "-c", "./scripts/check"],
                [SH, "-c", "test -x scripts/check || exit 127"]]

    def test_the_bases_tracked_scripts_start_by_relative_path(self):
        self.put(True)
        p = self.plan(self.cjob({"commands": self.cmds()}))
        self.assertEqual(len(p["check"]["shards"][0]), 3)
        self.assertEqual(len(self.started), 3)

    def test_the_same_paths_untracked_are_refused(self):
        self.put(False)
        refs = []
        self.plan(self.cjob({"commands": self.cmds()}), refusals=refs)
        self.assertEqual([(r.code, r.fields["exit"]) for r in refs], [("check.start", 127)] * 3)

    def test_a_shim_is_still_refused_among_the_tracked_paths(self):
        self.put(True)
        code, fields = code_of(self.plan, self.cjob({"commands": [[self.shim]]}))
        self.assertEqual((code, fields["exit"]), ("check.start", 127))

    def test_a_base_past_the_cap_starts_nothing(self):
        self.put(True)      # README.md, src/a.txt, .gitignore and the two scripts: 5 paths
        self.assertEqual(C.START_PATHS, 20000)
        with mock.patch.object(C, "START_PATHS", 4):
            p = self.plan(self.cjob({"commands": [[self.shim]]}))
        self.assertIn("check", p)
        self.assertEqual(self.started, [])
        with mock.patch.object(C, "START_PATHS", 5):
            code, _f = code_of(self.plan, self.cjob({"commands": [[self.shim]]}))
        self.assertEqual(code, "check.start")

    def test_the_shown_command_is_cut_at_200_bytes_on_a_character_boundary(self):
        arg = "\u00e9" * 150
        code, fields = code_of(self.plan, self.cjob({"commands": [[self.shim, arg]]}))
        self.assertEqual(code, "check.start")
        raw = fields["command"].encode("utf-8")
        self.assertLessEqual(len(raw), 200)
        self.assertGreaterEqual(len(raw), 199)
        self.assertTrue((self.shim + " " + arg).startswith(fields["command"]))

    test_a_shim_and_a_missing_interpreter_are_refused = None
    test_an_ordinary_and_a_slow_command_pass = None
    test_a_command_named_by_two_shards_starts_once = None
    test_the_list_holds_one_refusal_a_command = None
    test_the_run_holds_the_start_back_at_its_plan = None


class OrderTest(PlanTest):
    """Ruling 3: a pass that failed or is owed starts nothing; `check.unproved` stays first."""

    def test_a_failed_or_owed_pass_starts_nothing(self):
        for on_file in (["environ", "signal"], None):
            p = self.plan(self.cjob({"commands": [[self.shim]]}), proved=on_file)
            self.assertIn("check", p)
        self.assertEqual(self.started, [])

    def test_the_run_refuses_unproved_and_starts_nothing(self):
        code, fields = code_of(self.fan, self.cjob({"commands": [[self.shim]]}),
                               check_probe=lambda roots, wrap: ["environ"],
                               check_start=self.start)
        self.assertEqual((code, fields), ("check.unproved", {"failed": "environ"}))
        self.assertEqual(self.started, [])

    test_a_shim_and_a_missing_interpreter_are_refused = None
    test_an_ordinary_and_a_slow_command_pass = None
    test_a_command_named_by_two_shards_starts_once = None
    test_the_list_holds_one_refusal_a_command = None
    test_the_run_holds_the_start_back_at_its_plan = None


class RunTest(Bin, al21b.Checks):
    """Ruling 3: the run starts after its `check_probe`, where the record holds the proved pass,
    before the key and any reservation."""

    def setUp(self):
        super().setUp()
        self.make_bin()
        patch = mock.patch.object(F, "check_on_file", return_value=[])
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_run_refuses_before_the_key_and_the_reservation(self):
        def no_key():
            raise AssertionError("the key was opened")
        code, fields = code_of(self.fan, self.cjob({"commands": [[self.shim]]}), key=no_key,
                               check_start=functools.partial(C.start, wrap=open_wrap))
        self.assertEqual((code, fields.get("exit")), ("check.start", 127), fields)
        self.assertNotIn("probe", self.calls)
        self.assertEqual([c for c in self.calls if c[0] == "shard"], [])
        day = L.day(self.roots)
        self.assertEqual((day["held_usd"], day["unsettled"]), (0, []))
        self.assertFalse(os.path.exists(os.path.join(self.roots.state, "usage.jsonl")))

    def test_an_ordinary_command_starts_once_and_the_job_runs(self):
        seen = []

        def start(argv, **k):
            seen.append(k.get("wrap"))
            return C.start(argv, wrap=open_wrap, **k)
        w, v, _res = self.one({"commands": [[SH, "-c", "exit 0"]]},
                              lambda tree, n, turn: script(tree, "made-up.txt", "x\n", 0o644),
                              check_start=start)
        self.assertEqual(seen, [None])
        self.assertEqual(v["proof"], "verified", v)
        self.assertIn(("shard", 1, 1), self.calls)

    def test_the_runs_own_start_is_the_real_wall_never_its_stand_in(self):
        seen = []

        def start(argv, **k):
            seen.append(sorted(k))
            return {"exit": 127, "cut": None}
        with mock.patch.object(C, "start", start):
            # n351: no check_start named; the harness defers to this patched start, so the run's
            # own default start is what this proves
            code, _f = code_of(self.fan, self.cjob({"commands": [[SH, "-c", "exit 0"]]}))
        self.assertEqual(code, "check.start")
        self.assertEqual(seen, [["dirs", "env", "home", "memory_mb", "tree"]])

    def test_a_pass_the_record_does_not_hold_starts_on_the_calls_verdict(self):
        seen = []      # tw35 n293: the run starts on the pass its `check_probe` returned
        with mock.patch.object(F, "check_on_file", return_value=None):
            w, v, _res = self.one({"commands": [[self.shim]]},
                                  lambda tree, n, turn: script(tree, "made-up.txt", "x\n", 0o644),
                                  check_start=lambda argv, **k: seen.append(argv))
        self.assertEqual(seen, [[self.shim]])
        self.assertEqual((w["commit"], v["proof"]), ("ok", "unverified"), v)


@unittest.skipUnless(WL.backend(), "this platform has no wall to run")
class WallTest(Bin, unittest.TestCase):
    """The finding's case under this platform's real wall: a shim under the home whose tool is in
    another folder of the home starts outside the wall and cannot start inside it."""

    def setUp(self):
        self.make_bin()
        lib = os.path.join(self.fake_home, "libexec")
        shims = os.path.join(self.fake_home, "shims")
        os.mkdir(lib)
        os.mkdir(shims)
        tool = script(lib, "made-up-tool", "#!%s\nexit 0\n" % SH)
        self.home_shim = script(shims, "made-up-shim", '#!%s\nexec %s "$@"\n' % (SH, tool))

    def start(self, wrap):
        return C.start([self.home_shim], dirs=[], env={}, memory_mb=1024, home=self.fake_home,
                       path="/usr/bin:/bin", wrap=wrap)

    def test_the_shim_runs_outside_the_wall_and_cannot_start_in_it(self):
        self.assertEqual(self.start(open_wrap)["exit"], 0)
        rec = self.start(None)
        self.assertIn(rec["exit"], (126, 127), rec)


class TextTest(unittest.TestCase):
    """Rulings 4 and 6: the message, and the README's sentence and line."""

    def test_the_message_names_the_command_the_exit_and_both_fixes(self):
        text = M.say("check.start", command="/made/up/shim -m unittest", exit=127)
        for words in ("/made/up/shim -m unittest", "exit 127", "only the job's dirs",
                      "command's own folder", "absolute path to a self-contained binary",
                      "the tool's folders to the job's dirs", "Nothing was reserved"):
            self.assertIn(words, text)

    def test_the_readme_and_its_source_hold_the_code(self):
        for rel in ("README.md", os.path.join("design", "readme", "source.md")):
            with open(os.path.join(REPO, rel), encoding="utf-8") as fh:
                text = fh.read()
            plan = [t for t in text.split("\n\n") if t.startswith("The plan judges the check")]
            self.assertEqual(len(plan), 1, rel)
            self.assertIn("`check.start`", plan[0])
            self.assertIn("exits 126 or 127", plan[0])
            line = [t for t in text.splitlines() if t.startswith("- `check-no-start:<exit>`")]
            self.assertIn("`check.start`", line[0])


if __name__ == "__main__":
    unittest.main()
