"""Packet c3-review, review 1's rulings (B1 to B4, N3, N5, N6, N8 to N10, the rubric and the
output folders): each test names its acceptance row by the word its `-k` selects.

The fixtures are c3's: temp repos and a temp home with made-up names, and the stub harness on
the temp PATH. No test starts a model or runs an installed tool.
"""

import hashlib
import os
import subprocess
import sys
import unittest
from unittest import mock

from tests.test_c1_check import CLEAN, write
from tests.test_c3_review import (FOUR, GOOD, ReviewBase, answer, fenced)
from consult import discover, review  # noqa: E402  (test_c1_check puts plugin/lib on sys.path)

# c3's stub harness, which also writes once only (`once` names its mark) and may print a reply
# from a file (`stdout_file`) too long for its spec
HARNESS_STUB = """#!%s
import json, os, sys, time
spec = json.load(open(os.environ["CONSULT_HARNESS_SPEC"]))
a = sys.argv[1:]
with open(os.environ["CONSULT_HARNESS_LOG"], "a") as fh:
    fh.write(json.dumps({"argv": a[:-1], "prompt": a[-1], "cwd": os.getcwd()}) + "\\n")
if spec.get("write") and not (spec.get("once") and os.path.exists(spec["once"])):
    open(spec["write"], "a").write("changed\\n")
    if spec.get("once"):
        open(spec["once"], "w").close()
if spec.get("stdout_file"):
    sys.stdout.write(open(spec["stdout_file"]).read())
sys.stdout.write(spec.get("stdout", ""))
sys.exit(spec.get("exit", 0))
"""
TWO = dict(CLEAN, **{"CLAUDE.md": "# Gadgets\n\nKeep gadgets dry.\n"})


class FixBase(ReviewBase):
    def setUp(self):
        super(FixBase, self).setUp()
        self.stub("agentik-harness", HARNESS_STUB % sys.executable)

    def kept(self, top, rel="CLAUDE.md"):
        path = os.path.join(self.out, review.subfolder(top), rel + ".reply.txt")
        self.assertTrue(os.path.exists(path), path)
        with open(path, "rb") as fh:
            return fh.read()


class OutsideFix(FixBase):
    """B1 and N10: an --out that is a top, links to one, or sits in a records folder."""

    def test_outside_an_out_that_is_the_top_or_links_to_it_is_exit_2(self):
        top = self.repo(files=FOUR)
        link = os.path.join(self.tmp, "to-top")
        os.symlink(top, link)
        for out in (top, link, top + "/"):
            p = self.run_tool("review", "--yes", "--out", out, os.path.join(top, "CLAUDE.md"))
            self.assertEqual(p.returncode, 2, (out, p.stderr))
            self.assertIn("inside the repo under review", p.stderr)
            self.assertFalse(os.path.exists(os.path.join(top, review.subfolder(top))), out)
        self.assertEqual(self.calls(), [])

    def test_outside_an_out_in_a_records_folder_that_is_out_is_exit_2(self):
        holder = os.path.join(self.tmp, "holder")
        os.makedirs(holder)
        subprocess.run(["git", "init", "-q", "-b", "main", holder], check=True)
        files = dict(FOUR)
        files[".hygiene-allow"] = "records: out\n"
        top = self.repo(files=files)
        self.git(top, "add", ".hygiene-allow")
        self.git(top, "commit", "-q", "-m", "declare")
        records = os.path.join(holder, "widgets")
        write(records, {"NOTES.md": "# Notes\n"})
        self.git(top, "config", "--local", "agentik.records", records)
        for out in (records, os.path.join(records, "reviews")):
            p = self.run_tool("review", "--yes", "--out", out, os.path.join(top, "CLAUDE.md"))
            self.assertEqual(p.returncode, 2, (out, p.stderr))
            self.assertIn(records, p.stderr)
        self.assertFalse(os.path.exists(os.path.join(records, "reviews")))
        self.assertFalse(os.path.exists(os.path.join(records, review.subfolder(top))))
        self.assertEqual(self.calls(), [])

    def test_outside_in_process_the_state_home_is_the_given_environments(self):
        top = self.repo(files=FOUR)
        state = os.path.join(self.tmp, "state")
        other = os.path.join(self.tmp, "process-state")
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": other}):
            code, got = self.in_process([top], dry=True, env=dict(self.env, XDG_STATE_HOME=state))
        self.assertEqual(code, 0, got)
        self.assertTrue(got["out"].startswith(state + "/"), got["out"])

    def in_process(self, paths, env=None, **kw):
        saved = self.env
        self.env = env or self.env
        try:
            return super(OutsideFix, self).in_process(paths, **kw)
        finally:
            self.env = saved


class ReplyFix(FixBase):
    """B2 and N6: the six fields' types; N5: the last fence that holds findings; N9: the cap."""

    def test_reply_a_finding_field_of_the_wrong_type_is_unknown_with_the_raw_reply_kept(self):
        top = self.repo(files=FOUR)
        f = GOOD["findings"][0]
        for bad in ({"name": ["twice"]}, {"name": {"a": 1}}, {"detail": {"x": 1}},
                    {"lines": None}, {"lines": True}, {"test": "2"}, {"test": True},
                    {"first_words": 3}, {"action": None}):
            raw = answer(fenced(dict(GOOD, findings=[dict(f, **bad)])))
            self.harness(stdout=raw)
            p, got = self.review_json("--yes", "--out", self.out, os.path.join(top, "CLAUDE.md"))
            self.assertEqual(p.returncode, 3, (bad, p.stderr))
            [r] = got["checks"]
            self.assertEqual(r["status"], "unknown", bad)
            self.assertIn(sorted(bad)[0], r["detail"])
            self.assertEqual(self.kept(top).decode("utf-8"), raw)

    def test_reply_a_finding_of_r5s_shape_passes_with_lines_a_number_and_test_null(self):
        top = self.repo(files=FOUR)
        good = dict(GOOD, findings=[dict(GOOD["findings"][0], lines=3, test=None)])
        self.harness(stdout=answer(fenced(good)))
        p, got = self.review_json("--yes", "--out", self.out, os.path.join(top, "CLAUDE.md"))
        self.assertEqual(p.returncode, 0, got)

    def test_reply_of_several_fences_the_last_that_holds_findings_is_the_reply(self):
        example = "```json\n{\"findings\": [], \"rewrite\": null}\n```\n"
        reply = ("The shape:\n\n" + example + "\nThe review:\n\n" + fenced(GOOD)[len(
            "Here is the review.\n\n"):] + "\n```text\nnot json {\n```\n")
        self.assertEqual(review.parse_reply(reply, {"twice"}),
                         (GOOD["findings"], GOOD["rewrite"]))
        # a block that parses but holds no findings, after the reply, is not the reply
        self.assertEqual(review.parse_reply(fenced(GOOD) + "```json\n{\"a\": 1}\n```\n",
                                            {"twice"}), (GOOD["findings"], GOOD["rewrite"]))

    def test_reply_over_one_mib_is_unknown_with_its_first_mib_kept(self):
        top = self.repo(files=FOUR)
        big = os.path.join(self.tmp, "big.txt")
        body = answer(fenced(GOOD) + "x" * (1 << 20))
        with open(big, "w") as fh:
            fh.write(body)
        self.harness(stdout_file=big)
        p, got = self.review_json("--yes", "--out", self.out, os.path.join(top, "CLAUDE.md"))
        self.assertEqual(p.returncode, 3, p.stderr)
        [r] = got["checks"]
        self.assertEqual(r["status"], "unknown")
        self.assertIn("1 MiB", r["detail"])
        kept = self.kept(top)
        self.assertEqual(len(kept), 1 << 20)
        self.assertEqual(kept, body.encode("utf-8")[:1 << 20])


class ScopeFix(FixBase):
    """B3: a PATH is resolved to its real path; its repo is the one that real path is in."""

    def test_scope_a_linked_file_is_reviewed_in_the_repo_its_real_path_is_in(self):
        widgets = self.repo(files=FOUR)
        gadgets = self.repo(name="gadgets", files=TWO)
        os.makedirs(os.path.join(widgets, "link"))
        os.symlink(os.path.join(gadgets, "CLAUDE.md"), os.path.join(widgets, "link", "CLAUDE.md"))
        p, got = self.review_json("--yes", "--out", self.out,
                                  os.path.join(widgets, "link", "CLAUDE.md"))
        self.assertEqual(p.returncode, 0, got)
        [r] = got["checks"]
        self.assertEqual((r["repo"], r["file"]), (gadgets, "CLAUDE.md"))
        self.assertEqual(r["output"], os.path.join(self.out, review.subfolder(gadgets),
                                                     "CLAUDE.md.review.md"))

    def test_scope_a_linked_file_outside_every_repo_is_exit_2(self):
        widgets = self.repo(files=FOUR)
        loose = os.path.join(self.tmp, "loose")
        write(loose, {"CLAUDE.md": "# Loose\n"})
        os.makedirs(os.path.join(widgets, "link"))
        os.symlink(os.path.join(loose, "CLAUDE.md"), os.path.join(widgets, "link", "CLAUDE.md"))
        p = self.run_tool("review", "--yes", "--out", self.out,
                          os.path.join(widgets, "link", "CLAUDE.md"))
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertEqual(self.calls(), [])

    def test_scope_a_path_whose_relative_path_climbs_is_exit_2(self):
        top = self.repo(files=FOUR)
        os.makedirs(os.path.join(top, "sub"))
        with mock.patch.object(discover, "top_of", lambda folder, env: os.path.join(top, "sub")):
            with self.assertRaises(review.Usage):
                review.targets([os.path.join(top, "CLAUDE.md")], self.env)


class PromptFix(FixBase):
    """B4: the harness's folder is under the output folder, whatever TMPDIR says."""

    def test_prompt_the_harness_folder_is_under_the_output_folder_with_tmpdir_in_the_repo(self):
        top = self.repo(files=FOUR)
        cache = os.path.join(top, ".cache")
        os.makedirs(cache)
        p, got = self.review_json("--yes", "--out", self.out, os.path.join(top, "CLAUDE.md"),
                                  TMPDIR=cache)
        self.assertEqual(p.returncode, 0, got)
        [c] = self.calls()
        cwd = os.path.realpath(c["cwd"])
        self.assertTrue(cwd.startswith(os.path.realpath(self.out) + os.sep), cwd)
        self.assertFalse(os.path.exists(c["cwd"]))
        self.assertEqual(os.listdir(cache), [])


class ReadonlyFix(FixBase):
    """N3: each file's run hashes every repo under review."""

    def test_readonly_a_write_into_another_repo_under_review_is_seen_and_named(self):
        alpha = self.repo(name="alpha", files=FOUR)
        beta = self.repo(name="beta", files=TWO)
        self.harness(stdout=answer(fenced(GOOD)), write=os.path.join(beta, "widgets.py"),
                     once=os.path.join(self.tmp, "wrote"))
        p, got = self.review_json("--yes", "--out", self.out, os.path.join(alpha, "CLAUDE.md"),
                                  os.path.join(beta, "CLAUDE.md"))
        self.assertEqual(p.returncode, 1, got)
        [r] = got["checks"]
        self.assertEqual((r["status"], r["repo"]), ("fail", alpha))
        self.assertEqual(r["changed"], [os.path.join(beta, "widgets.py")])
        self.assertIn(os.path.join(beta, "widgets.py"), r["detail"])
        self.assertEqual(len(self.calls()), 1)


class RubricsFix(unittest.TestCase):
    """The live run: check's rows are applied by the rewrite and never repeated as findings."""

    def test_rubrics_the_rewrite_applies_checks_rows_and_the_findings_do_not_repeat_them(self):
        for kind in review.KINDS:
            _, text = review.rubric(kind)
            given = text.split("\n## ", 1)[0]
            self.assertIn("do not repeat them", given, kind)
            self.assertIn("the rewrite applies them", given, kind)
            self.assertIn("a stale path", given, kind)
            rewrite = text.split("## The rewrite", 1)[1].split("\n## ", 1)[0]
            self.assertIn("every row of the check", rewrite, kind)


class OutputFix(FixBase):
    """Two repos under review with one folder name get two subfolders."""

    def test_reply_two_repos_of_one_folder_name_get_distinct_subfolders(self):
        first = self.repo(files=FOUR, where=self._folder("a"))
        second = self.repo(files=FOUR, where=self._folder("b"))
        p, got = self.review_json("--yes", "--out", self.out, os.path.join(first, "CLAUDE.md"),
                                  os.path.join(second, "CLAUDE.md"))
        self.assertEqual(p.returncode, 0, got)
        one, two = [r["output"] for r in got["checks"]]
        suffix = [hashlib.sha256(t.encode("utf-8")).hexdigest()[:6] for t in (first, second)]
        page = "CLAUDE.md.review.md"
        self.assertEqual(one, os.path.join(self.out, "widgets-" + suffix[0], page))
        self.assertEqual(two, os.path.join(self.out, "widgets-" + suffix[1], page))
        self.assertTrue(os.path.exists(one) and os.path.exists(two))

    def _folder(self, name):
        path = os.path.join(self.tmp, name)
        os.makedirs(path)
        return path


if __name__ == "__main__":
    unittest.main()
