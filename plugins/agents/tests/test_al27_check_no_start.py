#!/usr/bin/python3
"""Packet al27-check-no-start: a check command whose record is an exit of 126 or 127, no cut and
no refusal, and that the lane has never seen start for the shard, ends the check
`check-no-start:<exit>` with no mend turn (rulings 1, 2); the tool's answer (3), the trial
merge (4) and the shard's line (5) say so.

Run as `python3 tests/test_al27_check_no_start.py [Class]`. No test starts the real claude: the
worlds are al21b's, al22's and al23's, every repo a throwaway in a temp folder, every turn a
stand-in, every key made up and the wall a list's copy; the check's commands are real child
processes, and a command's "start" is its marker file in a temp folder. Stdlib, 3.9.
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al21b_check_step as al21b  # noqa: E402  (its writers' world with a check)
import test_al22_check_tool as al22  # noqa: E402  (the in-turn tool's world)
import test_al23_overlap_trial as al23  # noqa: E402  (the trial merge's world)
from apilane import cli as CLI  # noqa: E402
from apilane import messages as M  # noqa: E402
from apilane import verify as V  # noqa: E402

sh, ok_txt, put, SH = al21b.sh, al21b.ok_txt, al21b.put, al21b.SH
SHIM = ("echo 'shim: line 12: /nowhere/libexec/tool: No such file or directory' >&2; "
        "exit 127")
TOOL_SAYS = ("did not start inside the lane's sandbox", "the job's folders and the command's "
             "own folder", "finish the task without the check", "leave working code as it is")
LINE_SAYS = ("the command could not start in the sandbox, which reads the job's dirs and the "
             "command's folder: name an absolute path to a self-contained binary, or add the "
             "tool's folders to the job's dirs")


def every_turn(t, n, k):
    put(t, "ok.txt" if k == 1 else "ok%d.txt" % k)


class Marked(object):
    """A temp folder outside every tree, for a command that exits 1 on its first run and 127
    on each later one (a command that started, then could not)."""

    def marker(self):
        d = tempfile.mkdtemp(prefix="al27-")
        self.addCleanup(shutil.rmtree, d, True)
        m = os.path.join(d, "ran")
        return sh("if [ -f '%s' ]; then echo gone >&2; exit 127; fi; : > '%s'; echo first; "
                  "exit 1" % (m, m))


class NoStartTest(unittest.TestCase):
    def test_the_records_read(self):
        self.assertTrue(V.no_start({"exit": 127, "cut": None}))
        self.assertTrue(V.no_start({"exit": 126}))
        self.assertFalse(V.no_start({"exit": 1}))
        self.assertFalse(V.no_start({"exit": 0}))
        self.assertFalse(V.no_start({"exit": 127, "cut": "wall"}))
        self.assertFalse(V.no_start({"exit": None, "refused": "made up", "cut": None}))
        self.assertFalse(V.no_start(None))

    def test_whys_is_unchanged(self):
        self.assertNotIn("check-no-start", V.WHYS)


class StepTest(al21b.Checks, Marked):
    def why(self, check, writes=ok_txt, **kw):
        w, v, res = self.one(check, writes, **kw)
        self.assertEqual(v["proof"], "unverified", w)
        return w, v, res

    def test_a_first_rounds_127_with_rounds_3_ends_with_no_mend_turn(self):
        w, v, res = self.why({"commands": [sh(SHIM)], "rounds": 3})
        self.assertEqual((v["why"], v["rounds"], [c["exit"] for c in v["commands"]]),
                         ("check-no-start:127", 1, [127]), v)
        self.assertEqual(self.calls[1:], [("shard", 1, 1)])
        self.assertEqual(res.spent_usd, 0.01)
        self.assertEqual((w["state"], w["commit"], w["paths"]), ("ok", "ok", ["ok.txt"]), w)
        self.assertEqual(self.log(), ["c1: s1, round 1"])

    def test_a_first_rounds_126_with_rounds_3_reads_the_same(self):
        w, v, res = self.why({"commands": [sh("exit 126")], "rounds": 3})
        self.assertEqual((v["why"], v["rounds"]), ("check-no-start:126", 1), v)
        self.assertEqual(self.calls[1:], [("shard", 1, 1)])
        self.assertEqual(res.spent_usd, 0.01)

    def test_rounds_1_reads_the_same(self):
        w, v, res = self.why({"commands": [sh(SHIM)], "rounds": 1})
        self.assertEqual((v["why"], v["rounds"]), ("check-no-start:127", 1), v)
        self.assertEqual(self.calls[1:], [("shard", 1, 1)])

    def test_a_later_command_that_cannot_start_after_one_that_passed(self):
        w, v, res = self.why({"commands": [["true"], sh(SHIM)], "rounds": 3})
        self.assertEqual((v["why"], [c["exit"] for c in v["commands"]]),
                         ("check-no-start:127", [0, 127]), v)
        self.assertEqual(self.calls[1:], [("shard", 1, 1)])

    def test_a_127_after_a_round_that_exited_1_is_a_failed_round(self):
        w, v, res = self.why({"commands": [self.marker()], "rounds": 3}, writes=every_turn)
        self.assertEqual((v["why"], v["rounds"], v["commands"][-1]["exit"]), ("rounds", 3, 127),
                         v)
        self.assertEqual(self.calls[1:], [("shard", 1, 1), ("shard", 1, 2), ("shard", 1, 3)])
        self.assertIn("It exited 127.", self.prompts[(1, 2 + 1)])


class StartedTest(al22.Tool, Marked):
    def test_a_tool_call_that_exited_1_makes_a_later_127_a_failed_round(self):
        answers = []

        def script(h, n, turn):
            every_turn(h.tree, n, turn)
            if turn == 1:
                answers.append(h.ask())
        ws, res = self.tool({"commands": [self.marker()], "rounds": 2}, script)
        self.assertIn("exit 1 after", answers[0]["text"])
        v = ws[0]["verify"]
        self.assertEqual((v["why"], v["rounds"], v["tool_calls"]), ("rounds", 2, 1), v)
        self.assertIn((1, 2), self.kw)

    def test_a_tool_calls_own_127_does_not(self):
        def script(h, n, turn):
            every_turn(h.tree, n, turn)
            h.ask()
        ws, res = self.tool({"commands": [sh(SHIM)], "rounds": 3}, script)
        v = ws[0]["verify"]
        self.assertEqual((v["why"], v["rounds"], v["tool_calls"]),
                         ("check-no-start:127", 1, 1), v)
        self.assertNotIn((1, 2), self.kw)


class ToolTest(al22.Tool, Marked):
    def answers(self, cmds, calls=1):
        got = []

        def script(h, n, turn):
            put(h.tree, "ok.txt")
            for _ in range(calls):
                got.append(h.ask())
        self.tool({"commands": cmds, "rounds": 1}, script)
        return got

    def test_a_127_not_started_holds_the_lanes_sentences_after_its_block(self):
        a = self.answers([sh(SHIM)])[0]
        self.assertTrue(a["error"])
        text = a["text"]
        self.assertTrue(text.startswith("The check did not pass. The lane's run after your turn "
                                        "still decides.\n\n"), text)
        for s in TOOL_SAYS:
            self.assertIn(s, text)
        block = text.index("No such file or directory")
        self.assertGreater(text.index(TOOL_SAYS[0]), block)

    def test_an_exit_1_holds_the_pins_text(self):
        a = self.answers([sh("echo nope; exit 1")])[0]
        self.assertTrue(a["error"])
        self.assertIn("command 0 `%s -c 'echo nope; exit 1'`: exit 1 after" % SH, a["text"])
        for s in TOOL_SAYS:
            self.assertNotIn(s, a["text"])

    def test_a_127_after_a_start_holds_the_pins_text(self):
        first, second = self.answers([self.marker()], calls=2)
        self.assertIn("exit 1 after", first["text"])
        self.assertIn("exit 127 after", second["text"])
        self.assertTrue(second["error"])
        for s in TOOL_SAYS:
            self.assertNotIn(s, second["text"])


class TrialTest(al23.Several):
    CHECK = al23.TrialTest.CHECK
    files = al23.TrialTest.files

    def test_the_trials_127_reads_check_no_start(self):
        job = self.wjob(check={"commands": [sh(self.CHECK % SHIM)]})
        res, obj = self.run_job(self.files(), job=job)
        v = obj["trial"]["verify"]
        self.assertEqual((v["proof"], v["why"], v["commands"][-1]["exit"]),
                         ("unverified", "check-no-start:127", 127), v)
        self.assertIn("not verified (check-no-start:127)", M.trial_lines(obj)[0])


class LineTest(al21b.Checks):
    def test_the_shards_line_and_no_new_key(self):
        w, v, res = self.one({"commands": [sh("exit 127")], "rounds": 3}, ok_txt)
        line = M.shard(res.shards[0], w)
        self.assertIn("edited, not verified (check-no-start:127) %s -c 'exit 127' exit 127: %s"
                      % (SH, LINE_SAYS), line)
        self.assertEqual(sorted(v), ["commands", "proof", "rounds", "why"], v)
        text = json.dumps(CLI.result_obj(res, "sess-1"))
        self.assertEqual(text.count("no-start"), 1, text)
        self.assertNotIn("check_started", text)
        self.assertNotIn("no_start", text)


class DocsTest(unittest.TestCase):
    """Ruling 6: the README's list of `why` values and the api-lane skill name the reason, the
    two ways through, and a check's own script on its first run."""

    def read(self, *rel):
        with open(os.path.join(os.path.dirname(HERE), *rel)) as fh:
            return fh.read()

    def test_the_readme_and_the_skill(self):
        for rel in (("README.md",), ("plugin", "skills", "api-lane", "SKILL.md")):
            text = " ".join(self.read(*rel).split())
            for words in ("`check-no-start:<exit>`", "absolute path to a self-contained binary",
                          "add the tool's folders to the job's `dirs`",
                          "A check's own script that exits 126 or 127 on its first run reads "
                          "the same"):
                self.assertIn(words, text, rel)


class FollowTest(unittest.TestCase):
    """n240, n237: the resume's prompt after `check-no-start`, and the reading role's text."""

    def test_a_resume_after_no_start_says_no_edit_mends_it(self):
        from apilane import resume as R
        v = {"proof": "unverified", "why": "check-no-start:127", "rounds": 1,
             "commands": [{"argv": ["tool", "-m", "x"], "exit": 127, "tail": "no tool\n"}]}
        import types as _t
        roots = _t.SimpleNamespace(state=tempfile.gettempdir())
        bad = R.failed_check(roots, [], "r1", v)
        self.assertIs(bad["no_start"], True)
        text = R.section("j1", "/nowhere", "0" * 40, None, [], 1, bad)
        self.assertIn('The last check did not start: ["tool", "-m", "x"] exited 127', text)
        self.assertIn("leave working code as it is", text)
        self.assertNotIn("The last check failed", text)
        v["why"] = "rounds"
        bad = R.failed_check(roots, [], "r1", v)
        self.assertIs(bad["no_start"], False)
        self.assertIn('The last check failed: ["tool", "-m", "x"] exited 127.',
                      R.section("j1", "/nowhere", "0" * 40, None, [], 1, bad))

    def test_the_reading_roles_say_to_send_known_reads_in_one_turn(self):
        from apilane import types as T
        self.assertIn("send their Read calls together in one turn", T.TOOL_LIMITS)
        self.assertTrue(T.ROLES["explore"].endswith(T.TOOL_LIMITS))


if __name__ == "__main__":
    unittest.main(verbosity=1)
