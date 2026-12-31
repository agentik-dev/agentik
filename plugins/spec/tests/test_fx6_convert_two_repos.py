"""The skill `convert` for an area whose statements are in two code repos of one records holder.

In a temp folder, with a temp home and the user's git configuration switched off: a records
holder checkout `hq` and two code checkouts, `app-a` and `app-b`, each naming the folder
`repos/<name>` of the holder in its local `agentik.records`. The key `area` holds one sentence,
R1.1, of a `must` group, met by one statement of each code repo.

The defect as the tool has it: with no list of the other repo, `allocation --check` reads its
statement `unread` and `status <key> --write` refuses. The skill followed to the letter: each
command run is a form the skill gives, held by its fixed words, with `DIR`, `FILE` and the
other placeholders filled in; the session works in `app-a`. A text is split on `\\n` alone.

After a record of `app-a` rewords `app-a/1.1`, a line to the successor alone drops `app-b/1.1`
from the id while the check stays at exit 0; step 6 as the skill words it reads the id's line in
force and writes it again whole, and keeps it.
"""

import json
import os
import re
import shlex
import subprocess
import unittest

from tests.test_s2_intake import LAUNCHER, ROOT, Temp
from tests._timing import scaled

SKILL = os.path.join(ROOT, "plugin", "skills", "convert", "SKILL.md")

REVISION_1 = """---
format: requirements/1
key: area
title: The counter
revision: 1
status: ready
---

## Problem

A person cannot see how many times the button was pressed.

## Requirements

### R1: The count is shown
Priority: must

- R1.1: When the button is pressed, the system shall show the count.
"""

STATEMENT_A = "`app-a` MUST send the count when the button is pressed."
STATEMENT_B = "`app-b` MUST show the count it is sent."

# The forms the skill gives, each as its words stand in the skill.
LIST = "agentik spec statements --json --all --proof --repo DIR > FILE"
READ = "agentik spec statements --json"
READ_OTHER = "agentik spec statements --json --repo DIR"
STATUS_CHECK = "agentik spec status --check"
STATUS = "agentik spec status <key>"
PROPOSE = 'agentik spec propose --title "<title>" --area <area> --statement "<sentence>"'
PROPOSE_OTHER = ('agentik spec propose --repo DIR --title "<title>" --area <area> '
                 '--statement "<sentence>"')
RENUMBER_OTHER = "agentik spec propose --renumber N --repo DIR"
ALLOCATE = "agentik spec allocation <key> <id> --to <repo>/<N.K>"
CHECK_KEY = "agentik spec allocation --check <key>"
CHECK = "agentik spec allocation --check"
PREVIEW = "agentik spec accept N --preview"
PREVIEW_OTHER = "agentik spec accept N --preview --repo DIR"
ACCEPT = 'agentik spec accept N --source "<on whose word, from which record>"'
ACCEPT_OTHER = 'agentik spec accept N --source "<...>" --repo DIR'
WRITE = "agentik spec status <key> --write"
FORMS = (LIST, READ, READ_OTHER, STATUS_CHECK, STATUS, PROPOSE, PROPOSE_OTHER, RENUMBER_OTHER,
         ALLOCATE, CHECK_KEY, CHECK, PREVIEW, PREVIEW_OTHER, ACCEPT, ACCEPT_OTHER, WRITE)

# The words of the skill on the lists, each held whole.
WORDS = (
    "An area whose statements are in more than one code repo of one records holder is "
    "converted from the checkout of one of them, each other one named with `--repo DIR`, its "
    "checkout.",
    "Before step 1, and for a repo again after each `accept` in it, as a list is its store as it "
    "stood, write one list a repo, the working one too, to a folder outside every checkout, so "
    "that none gains an untracked file: `" + LIST + "`.",
    "With `--proof`, `STATUS.md` gives each statement the proof a run in its own repo gives; "
    "without it, `not read`.",
    "Give every list, `--statements FILE` once a repo, to each `status <key>` and "
    "`allocation --check`: a repo with no list is `unread: <repo>/<N.K>, no list of <repo> "
    "given`, and `--write` refuses.",
    "Run `" + CHECK_KEY + "`, every list given.",
    "`allocation: <key>: <id>: not in force: <repo>/<N.K>, not in <repo>'s list` for a statement "
    "of your draft, in whichever repo, which accept clears.",
    "each accept's line reads the store of its repo alone and names no statement of another.",
    "Then run `" + CHECK + "` with no key, every list given and each made after its repo's "
    "accept, as one made before reads its statements `not in force`:",
    "Run `" + WRITE + "`, every list given;",
)

ROW = "| R1.1 | specified | app-a/1.1 (uncited), app-b/1.1 (uncited) |"

# Step 6 on an id a rewording made suspect: its line in force is read, and written again whole.
READ_LINE = "agentik spec status <key> --json"
SUCCESSOR = (
    "For each id named, in every key named, read its line in force, `line` in `" + READ_LINE +
    "`, and write it again whole, as a line replaces the one before: the successor, whose "
    "`(rewords A.B)` names the old statement, in its place, and each other statement and choice, "
    "one `--to` or `--choice` each: `" + ALLOCATE + "`.")
REWORDED = ("`app-a` MUST send the count within one second of the button being pressed. "
            "(rewords 1.1)")


def flat(text):
    return " ".join(text.split())


def read_skill():
    with open(SKILL, encoding="utf-8") as fh:
        return fh.read()


def unheld(text):
    """Each form and each sentence on the lists that `text`, a skill, does not hold whole."""
    text = flat(text)
    return [f for f in FORMS if "`" + f + "`" not in text] + [w for w in WORDS if w not in text]


def sentences():
    """The sentences of the skill's paragraph on the lists, split after each `. `."""
    paragraph = [p for p in read_skill().split("\n\n") if "write one list a repo" in flat(p)]
    assert len(paragraph) == 1, paragraph
    return re.split(r"(?<=\.) ", flat(paragraph[0]))


class Area(Temp):
    """The holder, the two code checkouts and the requirements file, ready for an intake."""

    def setUp(self):
        Temp.setUp(self)
        self.env.update(GIT_AUTHOR_NAME="Tester", GIT_COMMITTER_NAME="Tester",
                        GIT_AUTHOR_EMAIL="", GIT_COMMITTER_EMAIL="")
        self.hq = os.path.join(self.tmp, "hq")
        self.lists = os.path.join(self.tmp, "lists")
        os.makedirs(self.lists)
        self.git(self.tmp, "init", "-q", "hq")
        self.git(self.hq, "symbolic-ref", "HEAD", "refs/heads/main")
        for name in ("app-a", "app-b"):
            self.write(os.path.join(self.hq, "repos", name, "README"), "the records of %s\n" % name)
        self.write(os.path.join(self.hq, "requirements", "area.md"), REVISION_1)
        self.git(self.hq, "add", "repos", "requirements")
        self.git(self.hq, "commit", "-q", "-m", "the holder")
        self.repos = {}
        for name in ("app-a", "app-b"):
            top = os.path.join(self.tmp, name)
            self.git(self.tmp, "init", "-q", name)
            self.git(top, "symbolic-ref", "HEAD", "refs/heads/main")
            self.write(os.path.join(top, "README"), "%s\n" % name)
            self.git(top, "add", "README")
            self.git(top, "commit", "-q", "-m", "the code")
            self.git(top, "config", "--local", "agentik.records",
                     os.path.join(self.hq, "repos", name))
            self.repos[name] = top
        self.work = self.repos["app-a"]

    def git(self, cwd, *argv):
        p = subprocess.run(["git", "-C", cwd] + list(argv), env=self.env,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=scaled(30))
        self.assertEqual(p.returncode, 0, (argv, p.stderr))
        return p.stdout.decode("utf-8")

    def tool(self, form, values, extra=()):
        """Run `form`, a form the skill holds, from the working checkout: each placeholder word
        is replaced by its value, and `> FILE` writes standard output to the file. Returns
        (exit, stdout, stderr)."""
        self.assertIn("`" + form + "`", flat(read_skill()))
        words = [values.get(w, w) for w in shlex.split(form)]
        self.assertEqual(words[:2], ["agentik", "spec"])
        target = None
        if ">" in words:
            target = words[words.index(">") + 1]
            words = words[:words.index(">")]
        p = subprocess.run([LAUNCHER] + words[2:] + list(extra), cwd=self.work, env=self.env,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=scaled(60))
        out, err = p.stdout.decode("utf-8"), p.stderr.decode("utf-8")
        if target is not None:
            with open(target, "w", encoding="utf-8") as fh:
                fh.write(out)
        return p.returncode, out, err

    def make_list(self, name):
        path = os.path.join(self.lists, name + ".json")
        code, _out, err = self.tool(LIST, {"DIR": self.repos[name], "FILE": path})
        self.assertEqual((code, err), (0, ""))
        return path

    def given(self):
        found = []
        for name in ("app-a", "app-b"):
            found += ["--statements", os.path.join(self.lists, name + ".json")]
        return found

    def status_file(self):
        return os.path.join(self.hq, "requirements", "area", "STATUS.md")

    def convert(self, lists=True):
        """Steps 1 to 6 of the skill, with each list made as it says where `lists` holds."""
        given = self.given() if lists else []
        if lists:
            for name in ("app-a", "app-b"):
                self.make_list(name)
        code, out, _err = self.tool(STATUS_CHECK, {})
        self.assertEqual(code, 0)
        # The intake the line names, run as it is printed.
        run = shlex.split(out.split("\n")[0].split("; run: ", 1)[1])
        self.assertEqual(run[:3], ["agentik", "spec", "intake"])
        p = subprocess.run([LAUNCHER] + run[2:], cwd=self.work, env=self.env,
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=scaled(60))
        self.assertEqual(p.returncode, 0, p.stderr)
        code, out, _err = self.tool(STATUS, {"<key>": "area"}, given)
        self.assertEqual(code, 0)
        self.assertIn("| R1.1 | owed |", out)
        for form, values, repo in ((READ, {}, "app-a"),
                                   (READ_OTHER, {"DIR": self.repos["app-b"]}, "app-b")):
            code, out, _err = self.tool(form, values)
            self.assertEqual((code, json.loads(out)["repo"]), (0, repo))
        code, _out, err = self.tool(PROPOSE, {"<title>": "Count", "<area>": "Count",
                                              "<sentence>": STATEMENT_A})
        self.assertEqual(code, 0, err)
        code, _out, err = self.tool(PROPOSE_OTHER, {"DIR": self.repos["app-b"],
                                                    "<title>": "Count shown", "<area>": "Count",
                                                    "<sentence>": STATEMENT_B})
        self.assertEqual(code, 0, err)
        code, _out, err = self.tool(ALLOCATE, {"<key>": "area", "<id>": "R1.1",
                                               "<repo>/<N.K>": "app-a/1.1"},
                                    ["--to", "app-b/1.1"])
        self.assertEqual(code, 0, err)
        return given


class TheDefect(Area):
    def test_with_no_list_of_the_other_repo_the_check_reads_unread_and_write_refuses(self):
        self.convert(lists=False)
        code, _out, err = self.tool(ACCEPT, {"N": "1", "<on whose word, from which record>":
                                             "a build session"})
        self.assertEqual(code, 0, err)
        code, _out, err = self.tool(ACCEPT_OTHER, {"N": "1", "<...>": "a build session",
                                                   "DIR": self.repos["app-b"]})
        self.assertEqual(code, 0, err)
        code, out, _err = self.tool(CHECK, {})
        self.assertEqual(code, 1)
        self.assertIn("allocation: area: R1.1: unread: app-b/1.1, no list of app-b given\n", out)
        code, out, err = self.tool(WRITE, {"<key>": "area"})
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "status: key `area`: a line in force names the repo `app-b`, and "
                              "no list of it is given; give it with --statements\n")
        self.assertFalse(os.path.exists(self.status_file()))


class TheSkillFollowed(Area):
    def test_the_conversion_ends_with_a_clean_check_and_status_md_naming_both_statements(self):
        given = self.convert()
        code, out, _err = self.tool(CHECK_KEY, {"<key>": "area"}, given)
        self.assertEqual(code, 1)
        self.assertEqual(out.split("\n")[:2],
                         ["allocation: area: R1.1: not in force: app-a/1.1, not in app-a's list",
                          "allocation: area: R1.1: not in force: app-b/1.1, not in app-b's list"])
        for form, values, name in (
                (PREVIEW, {"N": "1"}, "app-a"),
                (ACCEPT, {"N": "1", "<on whose word, from which record>": "a build session"},
                 "app-a"),
                (PREVIEW_OTHER, {"N": "1", "DIR": self.repos["app-b"]}, "app-b"),
                (ACCEPT_OTHER, {"N": "1", "<...>": "a build session",
                                "DIR": self.repos["app-b"]}, "app-b")):
            code, _out, err = self.tool(form, values)
            self.assertEqual(code, 0, err)
            line = [ln for ln in err.split("\n") if ln.startswith("accept: allocation: ")]
            self.assertEqual(len(line), 1, err)
            self.assertTrue(line[0].startswith("accept: allocation: no id made suspect; 0 owed"))
            self.assertNotIn("app-", line[0])
            if form in (ACCEPT, ACCEPT_OTHER):
                code, out, _err = self.tool(CHECK, {}, given)
                self.assertEqual(code, 1)
                self.assertIn("allocation: area: R1.1: not in force: %s/1.1, not in %s's list\n"
                              % (name, name), out)
                self.make_list(name)
        code, out, err = self.tool(CHECK, {}, given)
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(out, "allocation: area revision 1: 1 allocated, 0 by choices alone, "
                              "0 deferred, 0 to a proposal, 0 held, 0 owed\n")
        code, out, err = self.tool(WRITE, {"<key>": "area"}, given)
        self.assertEqual((code, out, err), (0, "status: wrote requirements/area/STATUS.md\n", ""))
        with open(self.status_file(), encoding="utf-8") as fh:
            rows = [ln for ln in fh.read().split("\n") if ln.startswith("| R1.1 |")]
        self.assertEqual(rows, [ROW])
        # Each statement's proof is the one a run in its own repo gives; a list made without
        # --proof reads it `not read`.
        for name, extra in (("app-a", []), ("app-b", ["--repo", self.repos["app-b"]])):
            code, out, _err = self.tool(STATUS, {"<key>": "area"}, ["--json"] + extra)
            ids = json.loads(out)["keys"][0]["ids"]
            proof = [s["proof"]["state"] for s in ids[0]["statements"]
                     if s["statement"] == name + "/1.1"]
            self.assertEqual(proof, ["uncited"])
        plain = []
        for name in ("app-a", "app-b"):
            path = os.path.join(self.lists, name + "-plain.json")
            p = subprocess.run([LAUNCHER, "statements", "--json", "--all", "--repo",
                                self.repos[name]], cwd=self.work, env=self.env,
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=scaled(60))
            self.assertEqual(p.returncode, 0, p.stderr)
            with open(path, "wb") as fh:
                fh.write(p.stdout)
            plain += ["--statements", path]
        code, out, _err = self.tool(STATUS, {"<key>": "area"}, plain)
        self.assertIn("| R1.1 | specified | app-a/1.1 (not read), app-b/1.1 (not read) |\n", out)
        # No code checkout holds a file the tool's own verbs did not write.
        for name in ("app-a", "app-b"):
            self.assertEqual(sorted(self.git(self.repos[name], "status", "--porcelain")
                                    .split("\n")[:-1]),
                             ["?? .claude/", "?? .gitattributes", "?? SPEC.md", "?? spec/"],
                             name)


class Reworded(Area):
    """The conversion, both accepts, then a record of `app-a` that rewords `app-a/1.1`."""

    def reword(self):
        given = self.convert()
        for form, values, name in (
                (ACCEPT, {"N": "1", "<on whose word, from which record>": "a build session"},
                 "app-a"),
                (ACCEPT_OTHER, {"N": "1", "<...>": "a build session",
                                "DIR": self.repos["app-b"]}, "app-b")):
            code, _out, err = self.tool(form, values)
            self.assertEqual(code, 0, err)
            self.make_list(name)
        code, out, err = self.tool(PROPOSE, {"<title>": "Count sent at once", "<area>": "Count",
                                             "<sentence>": REWORDED})
        self.assertEqual(code, 0, err)
        number = re.search(r"draft spec record (\d+);", out).group(1)
        code, _out, err = self.tool(ACCEPT, {"N": number, "<on whose word, from which record>":
                                             "a build session"})
        self.assertEqual(code, 0, err)
        self.assertIn("accept: allocation: suspect by this batch: area R1.1; 0 owed; "
                      "agentik spec allocation --check\n", err)
        self.make_list("app-a")
        return given, "app-a/%s.1" % number

    def row(self):
        with open(self.status_file(), encoding="utf-8") as fh:
            rows = [ln for ln in fh.read().split("\n") if ln.startswith("| R1.1 |")]
        self.assertEqual(len(rows), 1, rows)
        return rows[0]


class TheSuccessorAlone(Reworded):
    def test_a_line_to_the_successor_alone_loses_the_other_repos_statement_at_exit_0(self):
        given, successor = self.reword()
        code, _out, err = self.tool(ALLOCATE, {"<key>": "area", "<id>": "R1.1",
                                               "<repo>/<N.K>": successor})
        self.assertEqual(code, 0, err)
        code, out, err = self.tool(CHECK, {}, given)
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("unallocated: app-b/1: app-b/1.1\n", out)
        code, _out, err = self.tool(WRITE, {"<key>": "area"}, given)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.row(), "| R1.1 | specified | app-a/2.1 (uncited) |")


class TheSuccessorFollowed(Reworded):
    def test_step_6_read_and_written_again_keeps_the_other_repos_statement(self):
        self.assertIn(SUCCESSOR, flat(read_skill()))
        given, successor = self.reword()
        code, out, err = self.tool(READ_LINE, {"<key>": "area"}, given)
        self.assertEqual(code, 0, err)
        line = [i for i in json.loads(out)["keys"][0]["ids"] if i["id"] == "R1.1"][0]["line"]
        self.assertIn("app-a/1.1", line["statements"])
        statements = [successor if s == "app-a/1.1" else s for s in line["statements"]]
        extra = []
        for s in statements[1:]:
            extra += ["--to", s]
        for c in line.get("choices", []):
            extra += ["--choice", c]
        code, _out, err = self.tool(ALLOCATE, {"<key>": "area", "<id>": "R1.1",
                                               "<repo>/<N.K>": statements[0]}, extra)
        self.assertEqual(code, 0, err)
        code, out, err = self.tool(CHECK, {}, given)
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(out, "allocation: area revision 1: 1 allocated, 0 by choices alone, "
                              "0 deferred, 0 to a proposal, 0 held, 0 owed\n")
        code, _out, err = self.tool(WRITE, {"<key>": "area"}, given)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.row(),
                         "| R1.1 | specified | app-a/2.1 (uncited), app-b/1.1 (uncited) |")


def unheld_successor(text):
    """The clause of step 6 and the form that reads the line, each that `text` does not hold."""
    text = flat(text)
    return ([w for w in (SUCCESSOR,) if w not in text]
            + [f for f in (READ_LINE, ALLOCATE) if "`" + f + "`" not in text])


class TheSuccessorWords(unittest.TestCase):
    def test_the_skill_holds_the_clause_and_the_form_that_reads_the_line(self):
        self.assertEqual(unheld_successor(read_skill()), [])

    def test_the_clause_or_the_form_that_reads_the_line_taken_out_fails_the_check(self):
        text = flat(read_skill())
        for taken in (SUCCESSOR, "`" + READ_LINE + "`"):
            with self.subTest(taken=taken[:40]):
                self.assertEqual(text.count(taken), 1)
                self.assertNotEqual(unheld_successor(text.replace(taken, "")), [])


class TheWords(unittest.TestCase):
    def test_the_skill_holds_each_form_and_each_sentence_on_the_lists(self):
        self.assertEqual(unheld(read_skill()), [])

    def test_a_sentence_on_the_lists_taken_out_fails_the_check(self):
        text = read_skill()
        found = sentences()
        self.assertEqual(len(found), 4, found)
        flat_text = flat(text)
        for sentence in found:
            with self.subTest(sentence=sentence[:40]):
                self.assertIn(sentence, flat_text)
                self.assertNotEqual(unheld(flat_text.replace(sentence, "")), [])

    def test_the_one_repo_forms_stand_as_they_were(self):
        text = flat(read_skill())
        for form in (READ, PROPOSE, "agentik spec propose --renumber N", PREVIEW, ACCEPT, WRITE,
                     CHECK_KEY, CHECK):
            with self.subTest(form=form):
                self.assertIn("`" + form + "`", text)


class ThePage(unittest.TestCase):
    def test_the_page_gives_the_same_forms_in_a_section_its_procedure_points_to(self):
        with open(os.path.join(ROOT, "docs", "spec-convert.md"), encoding="utf-8") as fh:
            page = fh.read()
        lines = page.split("\n")
        self.assertLess(lines.index("## The procedure"),
                        lines.index("## An area in more than one repo"),
                        lines.index("## The four outcomes of an id"))
        text = flat(page)
        self.assertIn("[An area in more than one repo](#an-area-in-more-than-one-repo)", text)
        for form in (LIST, READ_OTHER, RENUMBER_OTHER, PREVIEW_OTHER,
                     "agentik spec propose --repo DIR --title T --area A --statement S",
                     "agentik spec accept N --source S --repo DIR",
                     "agentik spec status <key> --write", "agentik spec allocation --check"):
            with self.subTest(form=form):
                self.assertIn("`" + form + "`", text)
        for words in ("`--statements FILE` once a repo", "a repo's list is made again after "
                      "each `accept` in it", "a list without it reads `not read`",
                      "to a folder outside every checkout so that none gains an untracked file"):
            with self.subTest(words=words):
                self.assertIn(words, text)

    def test_the_page_says_a_suspect_ids_line_is_written_again_whole(self):
        with open(os.path.join(ROOT, "docs", "spec-convert.md"), encoding="utf-8") as fh:
            text = flat(fh.read())
        for words in (
                "each gets its line in force, `line` of `" + READ_LINE + "`, written again "
                "whole, as a line replaces the one before: the successor in the old statement's "
                "place, and each other statement and choice the line names.",
                "`accept` names them, and each gets its line written again whole, the successor "
                "in the old statement's place and each other statement and choice kept, since a "
                "line replaces the one before."):
            with self.subTest(words=words[:40]):
                self.assertIn(words, text)


if __name__ == "__main__":
    unittest.main()
