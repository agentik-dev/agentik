"""Packet c4-ledger-review, the acceptance rows 1 to 4, 6 and 7, and R8's report: each test names
its row by the word its `-k` selects (ledger_scope, ledger_prompt, ledger_reply, proposals,
ledger_readonly, rubrics).

The fixtures are temp repos and a temp home with made-up names, built on c3's `ReviewBase`: a
format-2 ledger with three records, and c1's format-1 ledger. The harness and the ledger tool
are stubs on the temp PATH. The ledger tool's stub logs each call (its arguments and its folder),
answers `audit` and `render` from the spec, and answers `new` by writing a question and a draft
record beside the ledger it is given, or by refusing a title the spec names. No test starts a
model or runs an installed tool.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

from tests.test_c1_check import CLEAN, CLEAN_SPEC, RECORDED
from tests.test_c3_review import ReviewBase, answer, fenced
from consult import cli, ledger, review, table  # noqa: E402  (test_c1_check puts plugin/lib on sys.path)

LED, DIR = table.LEDGER, table.LEDGER_FOLDER

TOOL_STUB = """#!%s
import json, os, subprocess, sys
spec = json.load(open(os.environ["CONSULT_STUB_SPEC"]))
raw = sys.argv[1:]
a = []
for w in raw:  # `--flag=value` read as `--flag value`, as argparse reads it (n17)
    a += w.split("=", 1) if w.startswith("--") and "=" in w else [w]
log = os.environ.get("CONSULT_TOOL_LOG")


def git(*args):
    r = subprocess.run(["git", "-C", os.getcwd()] + list(args), stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL, universal_newlines=True)
    return r.stdout.split() if r.returncode == 0 else None


if log:
    rec = {"argv": a, "raw": raw, "cwd": os.getcwd()}
    if a[0] == "new":
        rec.update(tracked=git("ls-files"), branch=git("rev-parse", "--abbrev-ref", "HEAD"))
    with open(log, "a") as fh:
        fh.write(json.dumps(rec) + "\\n")
if a[0] == "new":
    title = a[a.index("--title") + 1]
    made = spec.get("new-make-link")
    if made and not os.path.lexists(made[0]):
        os.symlink(made[1], made[0])
    led = a[a.index("--ledger") + 1]
    records = os.environ["CONSULT_RECORDS"]
    top = os.path.dirname(os.path.abspath(led))
    said = spec.get("new-refuse", {}).get(title)
    if said:
        sys.stderr.write("x new         refused\\n              new: %%s; nothing written\\n" %% said)
        sys.exit(2)
    folder = os.path.join(top, records, "proposed")
    if not os.path.isdir(folder):
        os.makedirs(folder)
    n = 6 + len(os.listdir(folder))
    name = "%%04d-%%s.md" %% (n, title.lower().replace(" ", "-"))
    said = [a[i + 1] for i, w in enumerate(a) if w == "--statement"]
    with open(os.path.join(folder, name), "w") as fh:
        fh.write("---\\nadr: %%d\\ntitle: %%s\\nstatus: proposed\\n---\\n" %% (n, title) +
                 "".join("- %%d.%%d %%s\\n" %% (n, k, s) for k, s in enumerate(said, 1)))
    qpath = os.path.join(top, "OPEN-QUESTIONS.md")
    qtext = open(qpath).read() if os.path.exists(qpath) else ""
    most = spec.get("new-open-most")
    if most and qtext.count("**Your answer:**\\n") >= most:
        sys.stderr.write("x new         refused\\n              new: five questions are open\\n")
        sys.exit(2)
    asked = "## %%d. %%s\\n\\n**Your answer:**\\n\\n" %% (n, title)
    mark = "## Decided without asking"
    qtext = qtext.replace(mark, asked + mark, 1) if mark in qtext else qtext + "\\n" + asked
    with open(qpath, "w") as fh:
        fh.write(qtext)
    link = spec.get("new-link")
    if link and spec.get("new-link-for", title) == title:
        os.symlink(link, os.path.join(folder, "link"))
    sys.stderr.write("new: warning: %%d.1 a made-up warning\\n" %% n)
    sys.stdout.write("new: %%d, `## %%d. %%s` in OPEN-QUESTIONS.md; draft ADR %%d at "
                     "%%s/proposed/%%s\\n" %% (n, n, title, n, records, name))
    sys.exit(0)
key = a[0] + ("-lint" if "--lint" in a else "-check" if a[0] == "render" else "")
e = spec.get(key, {})
sys.stdout.write(e.get("stdout", ""))
sys.stderr.write(e.get("stderr", ""))
sys.exit(e.get("exit", 0))
"""
LEDGER = ("---\nformat: 2\n---\n# The ledger\n\n## In force\n\n### Painting\n"
          "- 1.1 The painter MUST paint each widget in its order's colour.\n"
          "- 1.2 The painter MUST log each colour.\n\n### Drying\n"
          "- 2.1 A widget MUST dry for an hour.\n"
          "- 3.1 The painter MUST log each colour with its code.\n")


def record(n, title, area, statements):
    return ("---\nadr: %d\ntitle: %s\nstatus: accepted\narea: %s\ndate: 2026-01-02\n---\n"
            "# ADR %d: %s\n\n## Context\nWidgets.\n\n## Decision\n%s\n## Consequences\nNone.\n"
            % (n, title, area, n, title, "".join("- %s\n" % s for s in statements)))


QUESTIONS = ("# Questions for the owner\n\n## 4. Faster drying\n\n**Where things stand.** An hour."
             "\n\n**The choice.** Should a widget dry faster?\n\n**Your answer:**\n\n"
             "## 5. Softer brushes\n\n**The choice.** Should brushes be softer?\n\n"
             "**Your answer:** keep them\n\n## Decided without asking\n")
FORMAT2 = dict(CLEAN, **{
    LED: LEDGER,
    DIR + "/0001-painting.md": record(1, "Painting", "Painting", [
        "1.1 The painter MUST paint each widget in its order's colour.",
        "1.2 The painter MUST log each colour."]),
    DIR + "/0002-drying.md": record(2, "Drying", "Drying", ["2.1 A widget MUST dry for an hour."]),
    DIR + "/0003-codes.md": record(3, "Codes", "Painting", [
        "3.1 The painter MUST log each colour with its code."]),
    "OPEN-QUESTIONS.md": QUESTIONS,
})
MERGE = {"title": "One colour log", "stands": "1.2 and 3.1 both log each colour.",
         "choice": "Should one statement hold the colour log?",
         "options": [{"label": "Merge", "effect": "3.1 says it, 1.2 retires"},
                     {"label": "Keep both", "effect": "nothing changes"}],
         "recommend": "Merge: one place to change it."}
DRYING = {"title": "Drying time", "stands": "2.1 fixes an hour.",
          "choice": "Should the order set the drying time?",
          "options": [{"label": "Yes", "effect": "a record says so"},
                      {"label": "No", "effect": "an hour stays"}],
          "recommend": "Yes"}
GOOD = {"findings": [{"lines": "1.2, 3.1", "first_words": "The painter MUST log", "name": "merge",
                      "test": None, "detail": "3.1 says 1.2 again.", "action": "Retire 1.2."}],
        "proposals": [MERGE, DRYING], "rewrite": None}
REFUSAL = "1 option(s); `new` takes 2 to 4 options"


def tree_sums(top):
    """{path: sha256} of every file under `top`, its .git folder aside."""
    sums = {}
    for here, dirs, files in os.walk(top):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in files:
            path = os.path.join(here, name)
            with open(path, "rb") as fh:
                sums[os.path.relpath(path, top)] = hashlib.sha256(fh.read()).hexdigest()
    return sums


class LedgerBase(ReviewBase):
    def setUp(self):
        super(LedgerBase, self).setUp()
        self.stub(table.LEDGER_TOOL, TOOL_STUB % sys.executable)
        self.dlog = os.path.join(self.tmp, "tool.log")
        self.env.update({"CONSULT_TOOL_LOG": self.dlog, "CONSULT_RECORDS": DIR})
        self.harness(stdout=answer(fenced(GOOD)))

    def tool_calls(self, verb=None):
        if not os.path.exists(self.dlog):
            return []
        with open(self.dlog) as fh:
            found = [json.loads(line) for line in fh]
        return [c for c in found if verb is None or c["argv"][0] == verb]

    def where(self, top, rel):
        return os.path.join(self.out, review.subfolder(top), rel)

    def review_ledger(self, top, **more):
        return self.review_json("--yes", "--out", self.out, os.path.join(top, LED),
                                **more)


class LedgerScope(LedgerBase):
    def test_ledger_scope_a_format_2_repo_expands_to_its_ledger(self):
        top = self.repo(files=FORMAT2)
        p, got = self.review_json("--dry-run", top)
        self.assertEqual(p.returncode, 0, p.stderr)
        files = sorted((f["file"], f["kind"]) for f in got["files"])
        self.assertIn((LED, "ledger"), files)
        self.assertIn(("CLAUDE.md", "claude-md"), files)
        self.assertNotIn("OPEN-QUESTIONS.md", [f for f, _ in files])
        self.assertFalse([f for f, _ in files if f.startswith(DIR + "/")])

    def test_ledger_scope_a_format_1_file_path_is_exit_2_naming_migrate(self):
        top = self.repo()
        p = self.run_tool("review", "--yes", "--out", self.out, os.path.join(top, LED))
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn(review.MIGRATE, p.stderr)
        self.assertEqual(len(p.stderr.strip().splitlines()), 1, p.stderr)
        self.assertEqual(p.stdout, "")
        self.assertEqual(self.calls(), [])

    def test_ledger_scope_a_format_1_repo_leaves_its_ledger_out_with_one_line(self):
        top = self.repo()
        p, got = self.review_json("--dry-run", top)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn(LED, [f["file"] for f in got["files"]])
        said = [ln for ln in p.stderr.splitlines() if "migrate --plan" in ln]
        self.assertEqual(len(said), 1, p.stderr)
        self.assertEqual(got["left_out"], [{"repo": top, "file": LED, "format": "1"}])

    def test_ledger_scope_format_2_with_no_records_folder_says_just_that(self):
        # N2 of review 1, and m14: the folder check removed reviews this ledger
        files = {k: v for k, v in FORMAT2.items() if not k.startswith(DIR + "/")}
        top = self.repo(files=files)
        said = "says format 2 but has no %s/ folder" % DIR
        p = self.run_tool("review", "--yes", "--out", self.out, os.path.join(top, LED))
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn(said, p.stderr)
        self.assertNotIn("migrate", p.stderr)
        self.assertEqual(len(p.stderr.strip().splitlines()), 1, p.stderr)
        p, got = self.review_json("--dry-run", top)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn(LED, [f["file"] for f in got["files"]])
        self.assertEqual([ln for ln in p.stderr.splitlines() if LED in ln],
                         ["%s %s" % (os.path.join(top, LED), said) + ", so it is left out"])
        self.assertNotIn("migrate", p.stderr)
        self.assertEqual(self.calls(), [])

    def test_ledger_scope_a_record_or_the_questions_file_is_exit_2_naming_the_ledger(self):
        top = self.repo(files=dict(FORMAT2, **{DIR + "/0001-x.md": record(1, "X", "X", [])}))
        for rel in (DIR + "/0001-x.md", "OPEN-QUESTIONS.md"):
            p = self.run_tool("review", "--yes", "--out", self.out, os.path.join(top, rel))
            self.assertEqual(p.returncode, 2, p.stderr)
            self.assertIn(LED, p.stderr)
            self.assertEqual(p.stdout, "")
        self.assertEqual(self.calls(), [])

    def test_ledger_scope_the_ledger_counts_toward_the_limit(self):
        files = dict(FORMAT2, **{"plugin/skills/s%d/SKILL.md" % n: "---\nname: s\n---\n"
                                 for n in range(8)})
        top = self.repo(files=files)
        p = self.run_tool("review", "--dry-run", top)
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("11 files", p.stderr)


class LedgerPrompt(LedgerBase):
    def test_ledger_prompt_holds_the_rubric_ledger_questions_rows_and_audits_json(self):
        top = self.repo(files=FORMAT2)
        p, got = self.review_ledger(top)
        self.assertEqual(p.returncode, 0, got)
        [c] = self.calls()
        prompt = c["prompt"]
        _, rubric = review.rubric("ledger")
        self.assertTrue(prompt.startswith(rubric.rstrip("\n")))
        self.assertIn("Path: " + LED, prompt)
        self.assertIn(LEDGER, prompt)
        questions = prompt.split("## The open questions", 1)[1].split("\n## The ledger's", 1)[0]
        self.assertIn("## 4. Faster drying", questions)
        self.assertNotIn("Softer brushes", questions)
        self.assertIn(RECORDED["audit clean"]["stdout"], prompt)
        rows = prompt.split("## The check's rows", 1)[1].split("## The audit", 1)[0]
        self.assertIn("render-lint", rows)
        [audit] = self.tool_calls("audit")
        self.assertEqual(audit["argv"], ["audit", "--json", "--ledger",
                                         os.path.join(top, LED)])

    def test_ledger_prompt_an_audit_that_refuses_gives_its_one_line(self):
        top = self.repo(files=FORMAT2)
        self.spec(CLEAN_SPEC, audit=RECORDED["audit format-2"])
        self.review_ledger(top)
        [c] = self.calls()
        said = RECORDED["audit format-2"]["stderr"].splitlines()[-1].strip()
        self.assertIn("audit: " + said, c["prompt"])
        self.assertNotIn("refused\n", c["prompt"].split("## The audit", 1)[1].split("\n## ", 1)[0])

    def test_ledger_prompt_build_is_one_function(self):
        prompt = ledger.build_prompt("RUBRIC", LED, [], "- 1.1 A.\n", ["## 4. Q\n"],
                                     audit_line="audit: %s is not on PATH" % table.LEDGER_TOOL)
        self.assertTrue(prompt.startswith("RUBRIC\n"))
        self.assertIn("audit: %s is not on PATH" % table.LEDGER_TOOL, prompt)
        self.assertIn("## 4. Q", prompt)
        self.assertIn("None: the check gave no row", prompt)
        self.assertEqual(ledger.open_questions(QUESTIONS), [
            "## 4. Faster drying\n\n**Where things stand.** An hour.\n\n**The choice.** Should "
            "a widget dry faster?\n\n**Your answer:**\n"])

    def test_ledger_prompt_dry_run_prints_the_audits_command_and_starts_only_audit(self):
        top = self.repo(files=FORMAT2)
        p = self.run_tool("review", "--dry-run", os.path.join(top, LED))
        self.assertEqual(p.returncode, 0, p.stderr)
        led, tool = re.escape(LED), re.escape(table.LEDGER_TOOL)
        self.assertRegex(p.stdout, led + r": ledger, rubric ledger\.md, prompt [\d,]+ B")
        self.assertRegex(p.stdout, led + r": audit \S*" + tool + r" audit --json --ledger \S+" +
                         led + r": its audit answers for this format-2 ledger")
        self.assertEqual([c["argv"][0] for c in self.tool_calls()], ["audit"])  # n21
        self.assertEqual(self.calls(), [])


class LedgerReply(LedgerBase):
    def test_ledger_reply_a_good_reply_gives_the_page_the_proposals_and_the_lines(self):
        top = self.repo(files=FORMAT2)
        p, got = self.review_ledger(top)
        self.assertEqual(p.returncode, 0, got)
        [r] = got["checks"]
        self.assertEqual((r["status"], r["kind"]), ("ok", "ledger"))
        self.assertEqual((r["findings"], r["proposals"], r["refused"]), (1, 2, 0))
        page = self.where(top, LED + ".review.md")
        self.assertEqual(r["output"], page)
        with open(page) as fh:
            text = fh.read()
        self.assertIn("| 1.2, 3.1 | The painter MUST log | merge |", text)
        self.assertIn("## Proposal 1: One colour log", text)
        self.assertIn("## Proposal 2: Drying time", text)
        with open(self.where(top, LED + ".proposals.txt")) as fh:
            lines = fh.read().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(all(ln.startswith(ledger.SHOWN_TOOL + " new --title=") for ln in lines))
        # c5's R2: the five flags alone, with no area, statement or retired id
        self.assertTrue(all(" --recommend=" in ln for ln in lines))
        self.assertFalse([ln for ln in lines if "--area" in ln or "--statement" in ln
                          or "--retires" in ln])
        self.assertTrue(os.path.isdir(self.where(top, LED + ".proposals")))

    def bad(self, reply):
        self.made = getattr(self, "made", 0) + 1
        top = self.repo("widgets%d" % self.made, files=FORMAT2)
        self.out = os.path.join(self.tmp, "out%d" % self.made)
        self.harness(stdout=answer(fenced(reply)))
        p, got = self.review_ledger(top)
        self.assertEqual(p.returncode, 3, got)
        [r] = got["checks"]
        self.assertEqual(r["status"], "unknown")
        raw = self.where(top, LED + ".reply.txt")
        self.assertEqual(r["output"], raw)
        with open(raw) as fh:
            self.assertIn("proposals", fh.read())
        self.assertFalse(os.path.exists(self.where(top, LED + ".review.md")))
        self.assertEqual(self.tool_calls("new"), [])
        return r

    def test_ledger_reply_a_rewrite_not_null_is_unknown(self):
        r = self.bad(dict(GOOD, rewrite="# The ledger\n"))
        self.assertIn("rewrite", r["detail"])

    def test_ledger_reply_a_bad_proposal_shape_is_unknown(self):
        r = self.bad(dict(GOOD, proposals=[dict(MERGE, options="Merge")]))
        self.assertIn("proposal 1's options", r["detail"])
        r = self.bad(dict(GOOD, proposals=[{"title": "T"}]))
        self.assertIn("proposal 1", r["detail"])
        # N5 of review 1, m15: an option with no label
        r = self.bad(dict(GOOD, proposals=[DRYING, dict(MERGE, options=[
            {"effect": "3.1 says it"}, MERGE["options"][1]])]))
        self.assertIn("proposal 2's options", r["detail"])

    def test_ledger_reply_a_name_outside_the_rubric_is_unknown(self):
        finding = dict(GOOD["findings"][0], name="twice")
        r = self.bad(dict(GOOD, findings=[finding]))
        self.assertIn('"twice"', r["detail"])
        r = self.bad(dict(GOOD, findings=[dict(finding, name="refused")]))
        self.assertIn('"refused"', r["detail"])


class Proposals(LedgerBase):
    def test_proposals_one_accepted_one_refused_and_new_runs_in_a_temp_copy(self):
        top = self.repo(files=FORMAT2)
        self.spec(CLEAN_SPEC, **{"new-refuse": {"Drying time": REFUSAL}})
        p, got = self.review_ledger(top)
        self.assertEqual(p.returncode, 0, got)
        [r] = got["checks"]
        self.assertEqual((r["findings"], r["proposals"], r["refused"]), (1, 2, 1))
        self.assertIn("1 finding, 2 proposals, 1 refused", r["detail"])
        with open(self.where(top, LED + ".proposals.txt")) as fh:
            lines = fh.read().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("'One colour log'", lines[0])
        with open(r["output"]) as fh:
            page = fh.read()
        self.assertIn("| refused |", page)
        self.assertIn("new: %s; nothing written" % REFUSAL, page)
        draft = self.where(top, LED + ".proposals/1/" + DIR + "/proposed/0006-one-colour-log.md")
        self.assertTrue(os.path.isfile(draft), page)
        self.assertIn(draft, page)
        with open(draft) as fh:
            self.assertIn("title: One colour log", fh.read())
        question = self.where(top, LED + ".proposals/1/OPEN-QUESTIONS.md.diff")
        with open(question) as fh:
            diff = fh.read().splitlines()
        self.assertEqual(diff[:2], ["--- a/OPEN-QUESTIONS.md", "+++ b/OPEN-QUESTIONS.md"])
        self.assertEqual([ln for ln in diff[2:] if ln.startswith(("+", "-"))],
                         ["+## 6. One colour log", "+", "+**Your answer:**", "+"])
        self.assertIn("new: warning: 6.1 a made-up warning", page)
        news = self.tool_calls("new")
        self.assertEqual(len(news), 2)
        for c in news:
            cwd = os.path.realpath(c["cwd"])
            self.assertFalse(cwd == top or cwd.startswith(top + os.sep), cwd)
            led = c["argv"][c["argv"].index("--ledger") + 1]
            self.assertEqual(os.path.realpath(os.path.dirname(led)), cwd)
            self.assertFalse(os.path.exists(cwd))  # the copy is removed after the run
        argv = news[0]["argv"]
        self.assertIn("--option", argv)
        for word in ("--area", "--statement", "--retires"):
            self.assertNotIn(word, argv)
        self.assertEqual(argv[argv.index("--option") + 1], "Merge: 3.1 says it, 1.2 retires")
        [lint] = [c for c in self.tool_calls("render") if c["cwd"] == news[0]["cwd"]]
        self.assertEqual(lint["argv"][:2], ["render", "--lint"])
        self.assertEqual(os.path.realpath(lint["cwd"]), os.path.realpath(news[0]["cwd"]))
        self.assertIn("render --lint", page)

    def test_proposals_each_runs_in_its_own_copy_and_keeps_only_its_change(self):
        # N8 and N4 of review 1: the stub refuses once two questions are open, as the real tool
        # refuses a sixth; in one shared copy the first proposal's question refuses the second
        top = self.repo(files=FORMAT2)
        self.spec(CLEAN_SPEC, **{"new-open-most": 2})
        p, got = self.review_ledger(top)
        self.assertEqual(p.returncode, 0, got)
        [r] = got["checks"]
        self.assertEqual((r["proposals"], r["refused"]), (2, 0), r["detail"])
        news = self.tool_calls("new")
        self.assertEqual(len(news), 2)
        self.assertNotEqual(news[0]["cwd"], news[1]["cwd"])
        # n20: the copies are outside the output folder, so check's own run at the top is left out
        lints = [c for c in self.tool_calls("render") if "--lint" in c["argv"]
                 and os.path.realpath(c["cwd"]) != top]
        self.assertEqual([c["cwd"] for c in lints], [c["cwd"] for c in news])
        for n, title in ((1, "One colour log"), (2, "Drying time")):
            other = "Drying time" if n == 1 else "One colour log"
            with open(self.where(top, LED + ".proposals/%d/OPEN-QUESTIONS.md.diff" % n)) as fh:
                added = [ln for ln in fh.read().splitlines()
                         if ln.startswith("+") and not ln.startswith("+++")]
            self.assertIn("+## 6. %s" % title, added)
            self.assertFalse([ln for ln in added if other in ln or "Faster" in ln], added)
        with open(r["output"]) as fh:
            page = fh.read()
        self.assertEqual(page.count("`render --lint` in its copy:"), 2, page)

    def applied(self, rel, original, diff_path):
        """The text of `rel` after `git apply` of `diff_path` to `original` in a fresh repo."""
        where = tempfile.mkdtemp(dir=self.tmp)
        with open(os.path.join(where, rel), "wb") as fh:
            fh.write(original)
        for argv in (["init", "-q"], ["apply", "--check", diff_path], ["apply", diff_path]):
            p = subprocess.run(["git", "-C", where] + argv, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, env=self.env)
            if p.returncode:
                with open(diff_path, "rb") as diff:
                    self.fail((argv, p.returncode, p.stdout, diff.read()))
        with open(os.path.join(where, rel), "rb") as fh:
            return fh.read()

    def test_proposals_a_kept_diff_applies_with_and_without_a_final_newline(self):
        # B2 of review 2: a diff of a file with no final newline carries git's marker
        asked = b"## 6. One colour log\n\n**Your answer:**\n\n"
        for end in (b"", b"\n"):
            questions = b"# Questions for the owner\n\n## 5. Softer\n\n**Your answer:** keep it" + end
            top = self.repo(name="widgets%d" % len(end),
                            files=dict(FORMAT2, **{"OPEN-QUESTIONS.md": questions.decode()}))
            p, got = self.review_ledger(top)
            self.assertEqual(p.returncode, 0, got)
            diff = self.where(top, LED + ".proposals/1/OPEN-QUESTIONS.md.diff")
            self.assertEqual(self.applied("OPEN-QUESTIONS.md", questions, diff),
                             questions + b"\n" + asked)

    def test_proposals_unified_applies_where_either_side_lacks_a_final_newline(self):
        # B2 of review 2, the function alone: each pair applies with git and gives the new side
        pairs = [(b"# Q\nlast", b"# Q\nlast\n## 6. x\n"), (b"# Q\nlast\n", b"# Q\nlast\n## 6. x"),
                 (b"# Q\nlast", b"# Q\nother"), (b"# Q\nlast\n", b"# Q\nlast\n## 6. x\n"),
                 (b"# Q\nform\x0cfeed\n", b"# Q\nform\x0cfeed\nx\n")]
        for k, (old, new) in enumerate(pairs):
            path = os.path.join(self.tmp, "kept-%d.diff" % k)
            with open(path, "wb") as fh:
                fh.write(ledger.unified("Q.md", old, new))
            self.assertEqual(self.applied("Q.md", old, path), new, k)

    def test_proposals_a_line_break_in_a_field_is_refused_and_the_others_run(self):
        # N1 of review 1: each text field `new` takes, and an option's label or effect (c5's R1
        # took the statement and the retired id out); the proposal is a refused finding and has
        # no line in the commands
        breaks = [dict(MERGE, title="One colour log\nrm -rf ~"),
                  dict(MERGE, recommend="Merge.\r\nNow."),
                  dict(MERGE, options=[{"label": "Merge", "effect": "one\nlog"},
                                       MERGE["options"][1]]),
                  dict(MERGE, options=[{"label": "Me\nrge", "effect": "e"},
                                       MERGE["options"][1]])]
        top = self.repo(files=FORMAT2)
        self.harness(stdout=answer(fenced(dict(GOOD, proposals=breaks + [DRYING]))))
        p, got = self.review_ledger(top)
        self.assertEqual(p.returncode, 0, got)
        [r] = got["checks"]
        self.assertEqual((r["proposals"], r["refused"]), (5, 4), r["detail"])
        self.assertEqual([c["argv"][c["argv"].index("--title") + 1]
                          for c in self.tool_calls("new")], ["Drying time"])
        with open(self.where(top, LED + ".proposals.txt")) as fh:
            lines = fh.read().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("'Drying time'", lines[0])
        with open(r["output"]) as fh:
            page = fh.read()
        self.assertEqual(page.count("holds a line break"), 8, page)  # the table and the section
        self.assertIn("## Proposal 1: One colour log rm -rf ~\n", page)

    def test_proposals_a_line_break_in_an_area_is_not_read(self):
        # N1 of review 2 made `area` a word of `new`; c5's R1 took it out, so a reply that still
        # gives one is read without it and the proposal runs
        top = self.repo(files=FORMAT2)
        old = dict(MERGE, area="Painting\nrm -rf ~")
        self.harness(stdout=answer(fenced(dict(GOOD, proposals=[old, DRYING]))))
        p, got = self.review_ledger(top)
        self.assertEqual(p.returncode, 0, got)
        [r] = got["checks"]
        self.assertEqual((r["proposals"], r["refused"]), (2, 0), r["detail"])
        self.assertEqual([c["argv"][c["argv"].index("--title") + 1]
                          for c in self.tool_calls("new")], ["One colour log", "Drying time"])
        with open(self.where(top, LED + ".proposals.txt")) as fh:
            text = fh.read()
        self.assertEqual(len(text.splitlines()), 2)
        self.assertNotIn("rm -rf", text)

    def test_proposals_new_runs_in_a_committed_git_copy_of_every_ledger_file(self):
        # N5 of review 1, m6 (no git in the copy) and m7 (a file left out of the copy)
        top = self.repo(files=dict(FORMAT2, **{"PREFERENCES.md": "# Preferences\n"}))
        p, got = self.review_ledger(top)
        self.assertEqual(p.returncode, 0, got)
        news = self.tool_calls("new")
        self.assertEqual(len(news), 2)
        for c in news:
            self.assertEqual(c["branch"], ["main"], c)
            for rel in (LED, DIR + "/0001-painting.md", DIR + "/0003-codes.md",
                        "OPEN-QUESTIONS.md", "PREFERENCES.md", "CLAUDE" + ".md"):
                self.assertIn(rel, c["tracked"] or [], c)

    def test_proposals_a_refusal_first_stops_no_later_proposal(self):
        # N5 of review 1, m11: a run that stops at the first refusal
        top = self.repo(files=FORMAT2)
        self.spec(CLEAN_SPEC, **{"new-refuse": {"One colour log": REFUSAL}})
        p, got = self.review_ledger(top)
        self.assertEqual(p.returncode, 0, got)
        [r] = got["checks"]
        self.assertEqual((r["proposals"], r["refused"]), (2, 1), r["detail"])
        self.assertEqual(len(self.tool_calls("new")), 2)
        with open(self.where(top, LED + ".proposals.txt")) as fh:
            lines = fh.read().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("'Drying time'", lines[0])

    def test_proposals_with_the_ledger_tool_inside_the_repo_get_the_path_remedy(self):
        # A ledger tool refused because it is inside the repo under review is not a missing
        # install: the remedy says to put an installed one ahead of the repo's folder on PATH.
        top = self.repo(files=FORMAT2)
        inner = os.path.join(top, "bin")
        os.makedirs(inner)
        os.rename(os.path.join(self.stubs, table.LEDGER_TOOL), os.path.join(inner, table.LEDGER_TOOL))
        self.env["PATH"] = inner + ":" + self.env["PATH"]
        p, got = self.review_ledger(top)
        self.assertEqual(p.returncode, 3, got)
        [r] = got["checks"]
        self.assertEqual(r["status"], "unknown")
        self.assertIn("inside the repo under review", r["detail"])
        self.assertEqual(r["remedy"], table.inside_remedy(table.LEDGER_TOOL))

    def test_proposals_with_no_ledger_tool_the_row_is_unknown_and_the_page_kept(self):
        top = self.repo(files=FORMAT2)
        os.remove(os.path.join(self.stubs, table.LEDGER_TOOL))
        p, got = self.review_ledger(top)
        self.assertEqual(p.returncode, 3, got)
        [r] = got["checks"]
        self.assertEqual(r["status"], "unknown")
        self.assertIn("not on PATH", r["detail"])
        self.assertTrue(os.path.isfile(r["output"]))
        [c] = self.calls()
        self.assertIn("audit: %s is not on PATH" % table.LEDGER_TOOL, c["prompt"])


class LedgerLinks(LedgerBase):
    """B1 and N3 of review 1: a symlink among the ledger's files stops every `new`."""

    def unknown_naming(self, top, name):
        p, got = self.review_ledger(top)
        self.assertEqual(p.returncode, 3, got)
        [r] = got["checks"]
        self.assertEqual(r["status"], "unknown")
        self.assertIn(name, r["detail"])
        self.assertIn("symlink", r["detail"])
        self.assertTrue(os.path.isfile(r["output"]))
        return r

    def test_proposals_a_symlink_under_the_records_is_unknown_and_no_new_runs(self):
        top = self.repo(files=dict(FORMAT2, **{".gitignore": "drafts/\n"}))
        drafts = os.path.join(top, "drafts")
        os.makedirs(drafts)
        os.symlink(drafts, os.path.join(top, DIR, "proposed"))
        before = tree_sums(top)
        self.unknown_naming(top, DIR + "/proposed")
        self.assertEqual(self.tool_calls("new"), [])
        self.assertEqual(os.listdir(drafts), [])
        self.assertEqual(tree_sums(top), before)

    def test_proposals_a_symlinked_records_folder_is_unknown_and_no_new_runs(self):
        top = self.repo(files=FORMAT2)
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.rename(os.path.join(top, DIR), elsewhere)
        os.symlink(elsewhere, os.path.join(top, DIR))
        self.unknown_naming(top, DIR)
        self.assertEqual(self.tool_calls("new"), [])
        self.assertFalse(os.path.exists(os.path.join(elsewhere, "proposed")))

    def test_proposals_a_symlinked_instructions_file_is_copied_by_its_content(self):
        # N3 of review 2: a CLAUDE.md linked to AGENTS.md is copied as a file, never as a link
        top = self.repo(files=FORMAT2)
        name = "CLAUDE" + ".md"
        os.rename(os.path.join(top, name), os.path.join(top, "AGENTS.md"))
        os.symlink("AGENTS.md", os.path.join(top, name))
        p, got = self.review_ledger(top)
        self.assertEqual(p.returncode, 0, got)
        [r] = got["checks"]
        self.assertEqual((r["status"], r["proposals"], r["refused"]), ("ok", 2, 0), r["detail"])
        news = self.tool_calls("new")
        self.assertEqual(len(news), 2)
        for c in news:
            self.assertIn(name, c["tracked"] or [], c)

    def test_proposals_a_link_made_in_the_repo_during_the_run_reaches_no_later_copy(self):
        # B1 of review 2: another process links the records' proposed/ folder to an ignored
        # folder of the repo while proposal 1's `new` runs; proposal 2's copy refuses it
        top = self.repo(files=dict(FORMAT2, **{".gitignore": "drafts/\n%s/proposed\n" % DIR}))
        drafts = os.path.join(top, "drafts")
        os.makedirs(drafts)
        self.spec(CLEAN_SPEC, **{"new-make-link": [os.path.join(top, DIR, "proposed"), drafts]})
        # n13: the link is a write to an ignored path during the run, so the after-hash makes
        # the row a fail naming it; the second copy still refused it, so its `new` never ran
        p, got = self.review_ledger(top)
        self.assertEqual(p.returncode, 1, got)
        [r] = got["checks"]
        self.assertEqual((r["status"], r["changed"]), ("fail", [DIR + "/proposed"]), r)
        self.assertEqual([c["argv"][c["argv"].index("--title") + 1]
                          for c in self.tool_calls("new")], ["One colour log"])
        self.assertEqual(os.listdir(drafts), [])

    def test_proposals_a_link_new_made_after_an_accepted_one_counts_the_proved(self):
        # N2 of review 2: the second guard fires at proposal 2, after proposal 1 was accepted
        top = self.repo(files=FORMAT2)
        self.spec(CLEAN_SPEC, **{"new-link": os.path.join(self.tmp, "anywhere"),
                                 "new-link-for": "Drying time"})
        r = self.unknown_naming(top, DIR + "/proposed/link")
        self.assertNotIn("no proposal was proved", r["detail"])
        self.assertIn("after proposal 2", r["detail"])
        self.assertIn("1 proposal was proved before it", r["detail"])
        with open(r["output"]) as fh:
            page = fh.read()
        self.assertNotIn("no proposal was proved", page)
        self.assertIn("1 proposal was proved before it", page)
        with open(self.where(top, LED + ".proposals.txt")) as fh:
            lines = fh.read().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("'One colour log'", lines[0])

    def test_proposals_a_symlink_new_made_in_the_copy_is_unknown(self):
        top = self.repo(files=FORMAT2)
        self.spec(CLEAN_SPEC, **{"new-link": os.path.join(self.tmp, "anywhere")})
        self.unknown_naming(top, DIR + "/proposed/link")
        with open(self.where(top, LED + ".proposals.txt")) as fh:
            self.assertEqual(fh.read(), "")


class LedgerReadonly(LedgerBase):
    def test_ledger_readonly_a_harness_that_writes_the_ledger_is_a_fail_row(self):
        top = self.repo(files=FORMAT2)
        self.harness(stdout=answer(fenced(GOOD)), write=os.path.join(top, LED))
        p, got = self.review_ledger(top)
        self.assertEqual(p.returncode, 1, got)
        [r] = got["checks"]
        self.assertEqual(r["status"], "fail")
        self.assertEqual(r["changed"], [LED])

    def test_ledger_readonly_every_proposal_accepted_leaves_each_file_byte_identical(self):
        top = self.repo(files=FORMAT2)
        before = tree_sums(top)
        p, got = self.review_ledger(top)
        self.assertEqual(p.returncode, 0, got)
        self.assertEqual(got["checks"][0]["refused"], 0)
        self.assertEqual(len(self.tool_calls("new")), 2)
        self.assertEqual(tree_sums(top), before)


class Rubrics(unittest.TestCase):
    def test_rubrics_ledger_names_the_five_and_the_replys_shape(self):
        path, text = review.rubric("ledger")
        self.assertEqual(os.path.basename(path), "ledger.md")
        self.assertEqual(review.names(text), ["process", "merge", "shorter", "retire", "unclear"])
        block = text.split("```json\n", 1)[1].split("\n```", 1)[0]
        got = json.loads(block)
        self.assertEqual(sorted(got), ["findings", "proposals", "rewrite"])
        self.assertIsNone(got["rewrite"])
        for f in got["findings"]:
            self.assertEqual(sorted(f), sorted(review.FIELDS))
            self.assertIn(f["name"], review.names(text))
        for p in got["proposals"]:
            self.assertEqual(sorted(p), sorted(ledger.PROPOSAL_FIELDS))
            for o in p["options"]:
                self.assertEqual(sorted(o), ["effect", "label"])
        self.assertNotRegex(text, r"\b\d+ (tokens|calls|turns|bytes)\b")

    def test_rubrics_ledger_process_states_the_every_session_exception(self):
        # B2 of review 1: hq entry 7's exception, in the rubric's own words, inside `process`
        _, text = review.rubric("ledger")
        [process] = [ln for ln in text.splitlines() if ln.startswith("- **process**")]
        self.assertIn("`Every session`", process)
        self.assertIn("how agents work in the repos the ledger governs", process)
        self.assertIn("never `process` for that reason alone", process)


class LedgerReport(LedgerBase):
    def test_ledger_report_the_row_counts_and_describe_names_the_kind(self):
        top = self.repo(files=FORMAT2)
        self.spec(CLEAN_SPEC, **{"new-refuse": {"Drying time": REFUSAL}})
        p = self.run_tool("review", "--yes", "--out", self.out, os.path.join(top, LED))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("review " + LED, p.stdout)
        self.assertIn("1 finding, 2 proposals, 1 refused;", p.stdout)
        got = json.loads(self.run_tool("describe", "--json").stdout)
        [verb] = [v for v in got["verbs"] if v["name"] == "review"]
        self.assertEqual(verb["kinds"], list(review.KINDS) + ["ledger"])
        self.assertEqual(tuple(verb["kinds"]), cli.REVIEW_KINDS)


if __name__ == "__main__":
    unittest.main()
