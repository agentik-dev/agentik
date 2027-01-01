"""Packet c3-review, the acceptance rows 1 to 7: each test names its row by the word its `-k`
selects (person, scope, prompt, reply, outside, readonly, rubrics), and R8's report.

The fixtures are temp repos and a temp home with made-up names, built on c1's `Base`. The
harness is a stub on the temp PATH that logs each call (its arguments, its prompt, its folder)
and prints a recorded `exec --json` answer; the model's replies are written by hand in R5's
shape. No test starts a model or runs an installed tool.
"""

import io
import json
import os
import sys
import time
import unicodedata
import unittest

from tests._timing import scaled
from tests.test_c0_skeleton import describe_inside_1s
from tests.test_c1_check import CLEAN, CLEAN_SPEC, ROOT, Base
from consult import review_core, cli, review, table  # noqa: E402  (test_c1_check puts plugin/lib on sys.path)
from consult.review import subfolder as folder_of  # noqa: E402
from agentik_term import term  # noqa: E402

HARNESS_STUB = """#!%s
import json, os, sys, time
spec = json.load(open(os.environ["CONSULT_HARNESS_SPEC"]))
a = sys.argv[1:]
with open(os.environ["CONSULT_HARNESS_LOG"], "a") as fh:
    fh.write(json.dumps({"argv": a[:-1], "prompt": a[-1], "cwd": os.getcwd()}) + "\\n")
if spec.get("write"):
    open(spec["write"], "a").write("changed\\n")
time.sleep(spec.get("sleep", 0))
sys.stdout.write(spec.get("stdout", ""))
sys.stderr.write(spec.get("stderr", ""))
sys.exit(spec.get("exit", 0))
"""
# a tool stub that leaves a mark where it is started, for the dry run's "starts nothing"
MARK_STUB = """#!%s
import os, sys
open(os.environ["CONSULT_TOOL_MARK"], "a").write(" ".join(sys.argv[1:]) + "\\n")
"""
CLAUDE_MD = "# Widgets\n\nPaint each widget blue.\n\nSee `docs/gone.md` for the colours.\n"
AGENTS_MD = "# Widgets\n\nPaint each widget blue.\n"
AGENT = "---\nname: helper\ndescription: Helps.\n---\n\nHelp with widgets.\n"
FOUR = dict(CLEAN, **{"CLAUDE.md": CLAUDE_MD, "AGENTS.md": AGENTS_MD,
                      "plugin/agents/helper.md": AGENT})
GOOD = {"findings": [{"lines": "3", "first_words": "Paint each widget", "name": "twice",
                      "test": 2, "detail": "AGENTS.md says it too.", "action": "Remove it."}],
        "rewrite": "# Widgets\n\nSee `docs/colours.md` for the colours.\n"}
SKILL_GOOD = {"findings": [{"lines": "3", "first_words": "description: Paint", "name": "trigger",
                            "test": None, "detail": "No when-not.", "action": "Add one."}],
              "rewrite": None}


def answer(reply):
    """A recorded `exec --json` answer around the model's reply text."""
    return json.dumps({"schema": "agentik.harness.exec/1", "ok": True, "label": "consult-review",
                       "exit": 0, "result": reply})


def fenced(obj):
    return "Here is the review.\n\n```json\n%s\n```\n" % json.dumps(obj, indent=2)


class ReviewBase(Base):
    def setUp(self):
        super(ReviewBase, self).setUp()
        self.stub("agentik-harness", HARNESS_STUB % sys.executable)
        self.log = os.path.join(self.tmp, "harness.log")
        self.hspec = os.path.join(self.tmp, "harness.json")
        self.out = os.path.join(self.tmp, "out")
        self.env.update({"CONSULT_HARNESS_SPEC": self.hspec, "CONSULT_HARNESS_LOG": self.log})
        self.harness(stdout=answer(fenced(GOOD)))

    def harness(self, **spec):
        with open(self.hspec, "w") as fh:
            json.dump(spec, fh)

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as fh:
            return [json.loads(line) for line in fh]

    def review_json(self, *argv, **more):
        p = self.run_tool("review", "--json", *argv, **more)
        self.assertTrue(p.stdout, p.stderr)
        return p, json.loads(p.stdout)

    def in_process(self, paths, **kw):
        out, err = io.StringIO(), io.StringIO()
        t = term.Term(out=out, err=err, env=self.env)
        code = review.run_review(t, paths, as_json=True, env=self.env, **kw)
        t.flush()
        return code, json.loads(out.getvalue())


class Person(ReviewBase):
    def test_person_no_terminal_and_no_yes_exits_2_and_the_harness_never_runs(self):
        top = self.repo(files=FOUR)
        p = self.run_tool("review", "--out", self.out, top)
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("person's command", p.stderr)
        self.assertEqual(p.stdout, "")
        self.assertEqual(self.calls(), [])
        self.assertFalse(os.path.exists(self.out))

    def test_person_yes_runs_the_harness(self):
        top = self.repo(files=FOUR)
        p, got = self.review_json("--yes", "--out", self.out, top)
        self.assertEqual(len(self.calls()), 4, p.stderr)
        self.assertEqual(p.returncode, 3, got)  # the skill and agent replies name `twice`

    def test_person_the_command_file_passes_yes_and_no_model_starts_it(self):
        path = os.path.join(ROOT, "plugin", "commands", "review.md")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("disable-model-invocation: true", text)
        self.assertIn("agentik-consult review --yes", text)
        skills = os.path.join(ROOT, "plugin", "skills")
        self.assertNotIn("review", os.listdir(skills))


class Scope(ReviewBase):
    def test_scope_a_repo_expands_to_its_four_kinds(self):
        top = self.repo(files=FOUR)
        p, got = self.review_json("--dry-run", top)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(sorted((f["file"], f["kind"]) for f in got["files"]), [
            ("AGENTS.md", "agents-md"), ("CLAUDE.md", "claude-md"),
            ("plugin/agents/helper.md", "agent"), ("plugin/skills/paint/SKILL.md", "skill")])

    def test_scope_a_file_of_another_kind_is_exit_2(self):
        top = self.repo(files=dict(FOUR, **{"design/a.md": "# A\n"}))
        p = self.run_tool("review", "--yes", "--out", self.out, os.path.join(top, "design/a.md"))
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("kind design", p.stderr)
        self.assertEqual(self.calls(), [])

    def test_scope_a_file_path_is_that_file_alone(self):
        top = self.repo(files=FOUR)
        p, got = self.review_json("--dry-run", os.path.join(top, "AGENTS.md"))
        self.assertEqual([(f["file"], f["kind"]) for f in got["files"]],
                         [("AGENTS.md", "agents-md")])

    def test_scope_eleven_files_is_exit_2(self):
        files = dict(FOUR)
        for n in range(8):
            files["plugin/skills/s%d/SKILL.md" % n] = "---\nname: s%d\ndescription: x\n---\n" % n
        top = self.repo(files=files)
        p = self.run_tool("review", "--yes", "--out", self.out, top)
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("12 files, over the 10", p.stderr)
        self.assertEqual(self.calls(), [])


class Prompt(ReviewBase):
    def test_json_preview_with_no_eligible_files_still_returns_a_plan(self):
        top = self.repo(files={"plain.txt": "unselected"})
        result, plan = self.review_json("--dry-run", top)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((plan["file_count"], plan["files"]), (0, []))
        self.assertEqual(self.calls(), [])

    def test_json_report_with_no_eligible_files_needs_no_output_directory(self):
        top = self.repo(files={"plain.txt": "unselected"})
        result, report = self.review_json("--yes", "--out", self.out, top)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((report["file_count"], report["checks"]), (0, []))
        self.assertEqual(report["destination"]["status"], "found")
        self.assertFalse(os.path.exists(self.out))
        self.assertEqual(self.calls(), [])

    def test_preview_counts_selected_files_and_identifies_the_destination(self):
        top = self.repo(files=FOUR)
        path = os.path.join(top, "CLAUDE.md")
        exe = os.path.join(self.stubs, review.HARNESS)
        for targets, count in [([top], 4), ([path, path], 1)]:
            with self.subTest(count=count):
                args = ["--dry-run", "--out", self.out] + targets
                plain = self.run_tool("review", *args)
                self.assertEqual(plain.returncode, 0, plain.stderr)
                first = plain.stdout.splitlines()[0]
                self.assertIn("%d file%s " % (count, "" if count == 1 else "s"), first)
                self.assertIn(exe, first)
                self.assertIn("host and model", first)
                result, plan = self.review_json(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(plan["file_count"], len(plan["files"]))
                self.assertEqual(plan["file_count"], count)
                self.assertEqual(plan["destination"], {"executable": exe, "status": "found",
                                                       "host": "unknown", "model": "unknown"})
                self.assertNotIn("Paint each widget", result.stdout + plain.stdout)
        self.assertFalse(os.path.exists(self.out))
        self.assertEqual(self.calls(), [])

    def test_preview_reports_missing_and_in_tree_harness_without_starting_it(self):
        top = self.repo(files=FOUR)
        exe = os.path.join(self.stubs, review.HARNESS)
        local = os.path.join(top, review.HARNESS)
        os.rename(exe, local)
        for status in ("missing", "inside_review"):
            with self.subTest(status=status):
                if status == "inside_review":
                    os.symlink(local, exe)
                result, plan = self.review_json("--dry-run", top)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(plan["destination"]["status"], status)
                self.assertEqual(plan["destination"]["executable"], exe if status != "missing" else None)
                plain = self.run_tool("review", "--dry-run", top)
                self.assertIn("4 files", plain.stdout.splitlines()[0])
                self.assertIn("not on PATH" if status == "missing" else "inside", plain.stdout.splitlines()[0])
        self.assertEqual(self.calls(), [])

    def test_prompt_dry_run_prints_the_four_facts_and_starts_nothing(self):
        mark = os.path.join(self.tmp, "tool-mark")
        for name in table.TOOLS:
            self.stub(name, MARK_STUB % sys.executable)
        top = self.repo(files=FOUR)
        p = self.run_tool("review", "--dry-run", top, CONSULT_TOOL_MARK=mark)
        self.assertEqual(p.returncode, 0, p.stderr)
        lines = p.stdout.splitlines()
        claude = [ln for ln in lines if ln.startswith(folder_of(top) + "/CLAUDE.md:")]
        self.assertEqual(len(claude), 1, p.stdout)
        self.assertRegex(claude[0], r"claude-md, rubric claude-md\.md, prompt [\d,]+ B "
                                    r"\(~[\d,]+ tokens\): \S*agentik-harness exec --json "
                                    r"--label consult-review --cwd '<new temp folder>' -- "
                                    r"'<prompt>'")
        self.assertEqual(len([ln for ln in lines if ": skill, rubric skill.md" in ln]), 1)
        self.assertEqual(len([ln for ln in lines if ": agent, rubric agent.md" in ln]), 1)
        self.assertFalse(os.path.exists(mark))
        self.assertEqual(self.calls(), [])

    def test_prompt_holds_the_rubric_the_file_and_checks_rows_and_runs_outside_the_repo(self):
        top = self.repo(files=FOUR)
        self.run_tool("review", "--yes", "--out", self.out, top)
        calls = {c["prompt"].split("\nPath: ", 1)[1].split("\n", 1)[0]: c for c in self.calls()}
        self.assertEqual(sorted(calls), ["AGENTS.md", "CLAUDE.md", "plugin/agents/helper.md",
                                         "plugin/skills/paint/SKILL.md"])
        c = calls["CLAUDE.md"]
        _, rubric = review.rubric("claude-md")
        self.assertTrue(c["prompt"].startswith(rubric.rstrip("\n")))
        self.assertIn("Kind: claude-md", c["prompt"])
        self.assertIn(CLAUDE_MD, c["prompt"])
        rows = c["prompt"].split("## The check's rows for this file", 1)[1].split("## The file's", 1)[0]
        self.assertIn("warn, consult:", rows)
        self.assertIn("docs/gone.md", rows)
        _, skill = review.rubric("skill")
        self.assertTrue(calls["plugin/skills/paint/SKILL.md"]["prompt"].startswith(skill.rstrip()))
        argv = c["argv"]
        self.assertEqual(argv[:5], ["exec", "--json", "--label", "consult-review", "--cwd"])
        self.assertEqual(argv[6:], ["--"])
        self.assertEqual(os.path.realpath(argv[5]), os.path.realpath(c["cwd"]))
        self.assertFalse(os.path.realpath(c["cwd"]).startswith(top + os.sep))
        self.assertFalse(os.path.exists(c["cwd"]))  # the temp folder is removed after the run
        for flag in ("--lane", "--host", "--model"):
            self.assertNotIn(flag, argv)

    def test_prompt_build_fences_the_text_past_its_own_fences(self):
        text = "# A\n\n````\ncode\n````\n"
        prompt = review.build_prompt("RUBRIC", "A.md", "claude-md",
                                     [{"status": "fail", "checker": "hygiene", "detail": "x"}],
                                     text)
        self.assertIn("`````\n" + text + "`````\n", prompt)
        self.assertIn("- fail, hygiene: x", prompt)


class Reply(ReviewBase):
    def test_reply_a_good_reply_writes_the_review_and_the_proposal_with_measures(self):
        top = self.repo(files=FOUR)
        p, got = self.review_json("--yes", "--out", self.out, os.path.join(top, "CLAUDE.md"))
        self.assertEqual(p.returncode, 0, got)
        [r] = got["checks"]
        self.assertEqual((r["status"], r["findings"]), ("ok", 1))
        page = os.path.join(self.out, folder_of(top), "CLAUDE.md.review.md")
        proposed = os.path.join(self.out, folder_of(top), "CLAUDE.md.proposed")
        self.assertEqual((r["output"], r["proposed"]), (page, proposed))
        with open(proposed, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), GOOD["rewrite"])
        m = r["measures"]
        self.assertEqual((m["bytes_before"], m["tokens_before"]),
                         (len(CLAUDE_MD), -(-len(CLAUDE_MD) // 4)))
        self.assertEqual(m["bytes_after"], len(GOOD["rewrite"]))
        self.assertTrue(m["ledger"])  # the ledger tool's stub answered render --lint
        with open(page, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("| 3 | Paint each widget | twice | 2 | AGENTS.md says it too. | Remove it. |",
                      text)
        self.assertIn("| before | %d B" % len(CLAUDE_MD), text)
        self.assertEqual(got["out"], self.out)

    def test_reply_a_ledger_tool_refusal_is_kept_whole_as_the_measure(self):
        refused = {"exit": 2, "stdout": "",
                   "stderr": "x render      refused\n              render: --draft is not built "
                             "for this ledger; nothing written\n"}
        self.spec(CLEAN_SPEC, **{"render-lint": refused})
        top = self.repo(files=FOUR)
        p, got = self.review_json("--yes", "--out", self.out, os.path.join(top, "CLAUDE.md"))
        self.assertEqual(p.returncode, 0, got)
        self.assertEqual(got["checks"][0]["measures"]["ledger"],
                         "exit 2: x render refused; render: --draft is not built for this "
                         "ledger; nothing written")

    def test_reply_a_null_rewrite_writes_no_proposal(self):
        self.harness(stdout=answer(fenced(SKILL_GOOD)))
        top = self.repo(files=FOUR)
        p, got = self.review_json("--yes", "--out", self.out,
                                  os.path.join(top, "plugin/skills/paint/SKILL.md"))
        self.assertEqual(p.returncode, 0, got)
        self.assertIsNone(got["checks"][0]["proposed"])
        self.assertTrue(os.path.exists(os.path.join(
            self.out, folder_of(top), "plugin/skills/paint/SKILL.md.review.md")))

    def test_reply_broken_or_an_unknown_name_is_unknown_with_the_raw_reply_kept(self):
        top = self.repo(files=FOUR)
        bad = dict(GOOD, findings=[dict(GOOD["findings"][0], name="vibes")])
        for raw, said in ((answer("```json\n{\"findings\": [\n```\n"), "does not parse"),
                          (answer(fenced(bad)), "names \"vibes\"")):
            self.harness(stdout=raw)
            p, got = self.review_json("--yes", "--out", self.out, os.path.join(top, "CLAUDE.md"))
            self.assertEqual(p.returncode, 3, got)
            [r] = got["checks"]
            self.assertEqual(r["status"], "unknown")
            self.assertIn(said, r["detail"])
            kept = os.path.join(self.out, folder_of(top), "CLAUDE.md.reply.txt")
            with open(kept, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), raw)
            self.assertFalse(os.path.exists(os.path.join(self.out, folder_of(top),
                                                         "CLAUDE.md.review.md")))

    def test_reply_a_harness_that_exits_1_or_passes_its_wall_is_unknown(self):
        top = self.repo(files=FOUR)
        self.harness(exit=1, stderr="exec: the lane refused\n")
        p, got = self.review_json("--yes", "--out", self.out, os.path.join(top, "CLAUDE.md"))
        self.assertEqual(p.returncode, 3)
        self.assertIn("exited 1: exec: the lane refused", got["checks"][0]["detail"])
        self.harness(sleep=scaled(30), stdout=answer(fenced(GOOD)))
        began = time.time()
        code, got = self.in_process([os.path.join(top, "CLAUDE.md")], yes=True, out=self.out,
                                    wall=1)
        self.assertLess(time.time() - began, scaled(20))
        self.assertEqual(code, 3)
        self.assertIn("inside its wall of 1 s", got["checks"][0]["detail"])

    def test_reply_no_harness_on_path_is_unknown_with_its_install_line(self):
        os.remove(os.path.join(self.stubs, "agentik-harness"))
        top = self.repo(files=FOUR)
        p, got = self.review_json("--yes", "--out", self.out, os.path.join(top, "CLAUDE.md"))
        self.assertEqual(p.returncode, 3)
        self.assertEqual(got["checks"][0]["remedy"], review_core.HARNESS_REMEDY)

    def test_reply_text_is_read_from_the_answer_or_its_lines(self):
        reply = fenced(GOOD)
        self.assertEqual(review.reply_text(answer(reply)), reply)
        lines = json.dumps({"event": "start"}) + "\n" + json.dumps({"event": "end",
                                                                     "data": {"msg": reply}})
        self.assertEqual(review.reply_text(lines), reply)
        self.assertEqual(review.parse_reply(reply, {"twice"}), (GOOD["findings"],
                                                                 GOOD["rewrite"]))


class Outside(ReviewBase):
    def test_outside_an_out_folder_inside_the_repo_is_exit_2(self):
        top = self.repo(files=FOUR)
        p = self.run_tool("review", "--yes", "--out", os.path.join(top, "reviews"), top)
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("inside the repo under review", p.stderr)
        self.assertEqual(self.calls(), [])
        self.assertFalse(os.path.exists(os.path.join(top, "reviews")))

    def test_outside_the_default_folder_is_under_the_environments_state_home(self):
        top = self.repo(files=FOUR)
        state = os.path.join(self.tmp, "state")
        _, got = self.review_json("--dry-run", top, XDG_STATE_HOME=state)
        self.assertRegex(got["out"], "^%s/agentik/consult/reviews/\\d{8}T\\d{6}Z$" % state)
        _, got = self.review_json("--dry-run", top)
        self.assertTrue(got["out"].startswith(
            os.path.join(self.home, ".local", "state", "agentik", "consult", "reviews") + "/"))
        p, got = self.review_json("--yes", os.path.join(top, "CLAUDE.md"), XDG_STATE_HOME=state)
        self.assertEqual(p.returncode, 0, got)
        self.assertTrue(got["out"].startswith(state + "/"))
        self.assertTrue(os.path.exists(os.path.join(got["out"], folder_of(top),
                                                    "CLAUDE.md.review.md")))


class Readonly(ReviewBase):
    def test_readonly_a_harness_that_writes_a_repo_file_is_a_fail_row_and_stops(self):
        top = self.repo(files=FOUR)
        self.harness(stdout=answer(fenced(GOOD)), write=os.path.join(top, "widgets.py"))
        p, got = self.review_json("--yes", "--out", self.out, top)
        self.assertEqual(p.returncode, 1, got)
        [r] = got["checks"]
        self.assertEqual(r["status"], "fail")
        self.assertEqual(got["file_count"], 4)
        self.assertEqual(got["destination"], {
            "executable": os.path.join(self.stubs, review.HARNESS), "status": "found",
            "host": "unknown", "model": "unknown"})
        self.assertEqual(r["changed"], ["widgets.py"])
        self.assertIn("widgets.py", r["detail"])
        self.assertEqual(len(self.calls()), 1)

    def test_readonly_a_review_changes_no_byte_of_the_repo(self):
        top = self.repo(files=FOUR)
        before = review.snapshot(top, self.env)
        p, _ = self.review_json("--yes", "--out", self.out, os.path.join(top, "CLAUDE.md"))
        self.assertEqual(p.returncode, 0)
        self.assertEqual(review.snapshot(top, self.env), before)


class Rubrics(unittest.TestCase):
    NAMES = ["rule", "twice", "stale", "one act", "in the repo", "for people", "import", "keeps"]

    def shape(self, text):
        block = text.split("```json\n", 1)[1].split("\n```", 1)[0]
        return json.loads(block)

    def test_rubrics_each_file_exists_and_holds_the_replys_shape(self):
        for kind in review.KINDS:
            path, text = review.rubric(kind)
            self.assertTrue(path.startswith(review_core.RUBRICS) and path.endswith(".md"), path)
            got = self.shape(text)
            self.assertEqual(sorted(got), ["findings", "rewrite"])
            for f in got["findings"]:
                self.assertEqual(sorted(f), sorted(review.FIELDS))
                self.assertIn(f["name"], review.names(text))

    def test_rubrics_no_files_name_folds_to_a_structural_files(self):
        # a rubric is prompt text: under a structural file's name the repo would hold it edit-gated
        structural = {"claude.md", "agents.md", "spec.md", table.LEDGER_FOLDER + ".md",
                      "preferences.md"}
        found = sorted(set(os.listdir(review_core.RUBRICS)) | set(review_core.RUBRIC_OF.values()))
        self.assertIn("claude-md.md", found)
        self.assertEqual([name for name in found
                          if unicodedata.normalize("NFD", name).casefold() in structural], [])

    def test_rubrics_claude_md_holds_the_eight_names_and_the_eight_tests(self):
        _, text = review.rubric("claude-md")
        self.assertEqual(review.names(text), self.NAMES)
        tests = text.split("## The tests", 1)[1].split("\n## ", 1)[0]
        numbers = [ln.split(".", 1)[0] for ln in tests.splitlines() if ln[:1].isdigit()]
        self.assertEqual(numbers, [str(n) for n in range(1, 9)])
        for words in ("said once", "scope and its reason", "describes history",
                      "think harder", "delegate", "every session loads"):
            self.assertIn(words, tests)

    def test_rubrics_skill_and_agent_name_trigger_cost_and_effect(self):
        for kind in ("skill", "agent"):
            _, text = review.rubric(kind)
            self.assertEqual(review.names(text), ["trigger", "cost", "no effect", "keeps"])
            self.assertIn("every turn", text)


class Report(ReviewBase):
    def test_report_text_rows_and_the_folder_once(self):
        top = self.repo(files=FOUR)
        p = self.run_tool("review", "--yes", "--out", self.out, os.path.join(top, "CLAUDE.md"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("1 file via", p.stdout.splitlines()[0])
        self.assertIn("review CLAUDE.md", p.stdout)
        self.assertIn("1 finding;", p.stdout)
        self.assertEqual(p.stdout.count(self.out + "\n"), 1)
        self.assertIn("output folder: %s" % self.out, p.stdout)

    def test_report_describe_lists_review_inside_a_second(self):
        p = describe_inside_1s(self)
        got = json.loads(p.stdout)
        self.assertIn("review", [v["name"] for v in got["verbs"]])
        self.assertIn("review", cli.NAMES)

    def test_report_doctor_has_a_row_for_the_harness(self):
        from consult import doctor
        env = dict(self.env)
        names = {n: s for n, s, _, _ in doctor.run_checks(env)}
        self.assertEqual(names["agentik-harness exec"], "ok")
        os.remove(os.path.join(self.stubs, "agentik-harness"))
        rows = {n: (s, r) for n, s, _, r in doctor.run_checks(env)}
        self.assertEqual(rows["agentik-harness exec"], ("warn", review_core.HARNESS_REMEDY))


if __name__ == "__main__":
    unittest.main()
