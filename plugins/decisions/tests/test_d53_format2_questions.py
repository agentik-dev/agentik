"""d53 (design/packets/d53-format2-questions.md): `new` and `answer` on a format-2 ledger.
The fixture is d48's: a temp git repo made by `git init` and `init --format 2`, the
question file beside the ledger, and d48's drafts where a row needs statements in force.
The project is the made-up print daemon `spoold`. Rows r1 to r4 are the packet's."""

import os
import subprocess
from unittest import mock

from decisions import adr, adrlog, ask, format2, format2_questions, questions
from decisions.common import Refusal
from tests.test_d45_format_guard import snapshot
from tests.test_d48_format2_writes import ADR3, PROSE_ADR3, S102, TODAY, Base, git, in_prose

STANDS = "`spoold` serves `Diag.Dump` on TCP port `7070` to any peer."
CHOICE = "Which socket should serve `Diag.Dump`?"
ADMIN = "Admin socket: `Diag.Dump` moves to `admin.sock`, for admin peers only"
KEEP = "Keep TCP: `Diag.Dump` stays on port `7070`"
RECOMMEND = "Admin socket, since the TCP listener checks no peer."
S1 = "`spoold` MUST serve `Diag.Dump` only on the Unix socket `admin.sock`."


def new_argv(title="Diagnostics socket", options=(ADMIN, KEEP), choice=CHOICE, extra=()):
    argv = ["new", "--title", title, "--stands", STANDS, "--choice", choice]
    for option in options:
        argv += ["--option", option]
    return argv + ["--recommend", RECOMMEND] + list(extra)


DRAFTED = ["--area", "Transport", "--statement", S1, "--statement", S102,
           "--retires", "3.1"]
# c2 R1: the draft `new` writes with DRAFTED, in prose for a prose test, which `asked4` writes
# by hand beside the question: S1 and S102 without their RFC keywords; it supersedes nothing,
# since ADR 3 keeps 3.2 in force
P4 = ("`spoold` serves `Diag.Dump` only on the Unix socket `admin.sock`.\n\nThe client "
      "prints the queue's length on that exit.")


class Fixture(Base):

    def setUp(self):
        super().setUp()
        self.repo_dir = None

    def made(self, drafts=None, accept=()):
        if drafts is None:
            drafts = {3: PROSE_ADR3 if in_prose(self) else ADR3}
        repo = self.repo(drafts=drafts)
        for number in accept:
            self.ok("accept", str(number), "--source", "s")
        self.ledger = os.path.join(repo, "DECISIONS.md")
        self.asked = os.path.join(repo, "OPEN-QUESTIONS.md")
        return repo

    def committed(self, repo):
        git(repo, "add", "DECISIONS.md", "CLAUDE.md", ".gitattributes", "decisions")
        git(repo, "commit", "-q", "-m", "fixture")

    def linked(self, repo):
        self.committed(repo)
        linked = os.path.join(self.tmp, "linked")
        git(repo, "worktree", "add", "-q", "-b", "side", linked)
        os.chdir(linked)
        return linked

    def block(self, number):
        found = [b for b in questions.parse(self.read(self.asked)).blocks if b.number == number]
        return found[0] if found else None

    def ask4(self, extra=DRAFTED, title="Diagnostics socket"):
        """Question 4 after ADR 3 is accepted; with DRAFTED, draft ADR 4 beside it. c2 R1: a
        prose test's draft is P4, written by hand as `new` writes a draft, since `new` drafts
        only statements."""
        repo = self.made(accept=(3,))
        if extra is not DRAFTED or not in_prose(self):
            self.ok(*new_argv(title=title, extra=extra))
            return repo
        self.ok(*new_argv(title=title))
        heading = format2_questions.heading_of(title)
        options = [tuple(o.split(": ", 1)) for o in (ADMIN, KEEP)]
        context = format2_questions.context_of(STANDS, CHOICE, options)
        self.write(os.path.join(self.decisions, "proposed",
                                "0004-%s.md" % format2.slug(heading)),
                   format2_questions.draft_text(4, heading, "Transport", TODAY, context,
                                                P4.split("\n")))
        return repo

    def draft_path(self, number):
        place = os.path.join(self.decisions, "proposed")
        found = [n for n in sorted(os.listdir(place)) if n.startswith("%04d-" % number)] \
            if os.path.isdir(place) else []
        return os.path.join(place, found[0]) if found else None


class Dispatch(Fixture):

    def test_r1_new_runs(self):
        self.made()
        out = self.ok(*new_argv())
        self.assertIn("new: 4,", out)

    def format1(self):
        repo = os.path.join(self.tmp, "one")
        os.makedirs(repo)
        subprocess.run(["git", "-C", repo, "init", "-q", "-b", "main"], check=True)
        os.chdir(repo)
        self.ok("init")
        return repo

    def test_r1_format1_answer_needs_a_landing_flag(self):
        repo = self.format1()
        self.ok(*new_argv())
        said = self.refused(repo, "answer", "1", "--pick", "Admin socket", "--source", "s",
                            "--text", "T.")
        self.assertIn("one of the arguments --area --amends --no-entry is required", said)


class New(Fixture):
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r2_block_and_ledger",)

    def test_r2_block_and_ledger(self):
        repo = self.made()
        before = self.read(self.ledger)
        out = self.ok(*new_argv())
        self.assertEqual(out, "new: 4, `## 4. Diagnostics socket` in OPEN-QUESTIONS.md\n")
        self.assertEqual(self.read(self.ledger), before)
        text = self.read(self.asked)
        parts = {"stands": STANDS, "choice": CHOICE, "recommend": RECOMMEND}
        options = [tuple(o.split(": ", 1)) for o in (ADMIN, KEEP)]
        self.assertIn(ask.question(4, "Diagnostics socket", parts, options), text)
        self.assertIn("## 4. Diagnostics socket\n\n<!-- decisions: base ", text)
        block = self.block(4)
        self.assertIsNotNone(block.base)
        self.assertEqual([o[0] for o in block.options], ["Admin socket", "Keep TCP"])
        self.assertIsNone(self.draft_path(4))
        self.assertFalse(os.path.exists(os.path.join(self.decisions, "answered.md")))
        self.ok("render", "--check")
        self.assertTrue(repo)

    def test_r2_number_across_the_places(self):
        repo = self.made(drafts={4: "x"})
        self.write(os.path.join(self.decisions, "0009-placed.md"), "x")
        adrlog.append(os.path.join(self.decisions, adrlog.LOG),
                      {"event": "accept", "adr": 9, "date": TODAY, "digest": "sha256:0",
                       "adds": [], "retires": []})
        self.write(self.asked, "# Decisions for the owner\n\n## 12. Which socket?\n\nText.\n\n"
                   "## Decided without asking\n")
        self.write(os.path.join(self.decisions, "answered.md"), "- 15. no entry; 2027-01-02\n")
        self.assertIn("new: 16,", self.ok(*new_argv()))
        self.assertIsNotNone(self.block(16))
        self.assertTrue(repo)

    def test_r2_format1_refusals(self):
        repo = self.made()
        for number in range(5):
            self.ok(*new_argv(title="Question %d" % number))
        said = self.refused(repo, *new_argv(title="A sixth"))
        self.assertIn("five questions are open", said)
        os.remove(self.asked)
        said = self.refused(repo, *new_argv(choice="Which socket serves dumps"))
        self.assertIn("the choice must end in `?`", said)
        said = self.refused(repo, *new_argv(options=(ADMIN,)))
        self.assertIn("1 option(s); `new` takes 2 to 4 options", said)

    def test_r2_linked_worktree(self):
        repo = self.made()
        linked = self.linked(repo)
        out = self.ok(*new_argv())
        self.assertIn("new: 4,", out)
        self.assertTrue(os.path.isfile(os.path.join(linked, "OPEN-QUESTIONS.md")))


GATED = ["DECISIONS.md", "decisions/log.jsonl", "decisions/answered.md",
         "decisions/[0-9]*.md", "decisions/archive/*"]
FORMAT1 = [["--amends", "3"], ["--text", "T."], ["--add", "S."], ["--shorter"],
           ["--title", "T"], ["--move-to", "Queue"], ["--every-turn"], ["--into", "x.md"]]


class Answer(Fixture):
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r1_answer_runs", "test_fenced_decision_survives_answer",
             "test_invalid_rewrite_leaves_draft_and_question",
             "test_r4_atomic",
             "test_r4_left_skeleton_must_parse",
             "test_r4_left_under_a_decided_number",
             "test_r4_no_entry",
             "test_r4_no_entry_beside_a_draft",
             "test_r4_owner_line_above",
             "test_r4_owner_names_another_option",
             "test_r4_refuse",)

    def asked4(self, extra=DRAFTED):
        return self.ask4(extra)

    def answer(self, *argv):
        return ["answer", "4"] + list(argv) + ["--source", "2027-01-02"]

    def gates(self, repo):
        return [line.strip() for line in self.read(os.path.join(repo, ".claude", "edit-gates"))
                .splitlines() if line.strip() and not line.startswith("#")]

    def test_fenced_decision_survives_answer(self):
        repo = self.ask4(title="Café socket")
        path = self.draft_path(4)
        example = "Café  \n\n```md\n## Decision\n~~~\n## Example\n```\n\nEnd."
        self.write(path, self.read(path).replace(P4, example))
        os.chmod(path, 0o640)
        preview = self.refused_ok(repo, *self.answer("--pick", "Keep TCP", "--preview"))
        self.assertIn("nothing written", preview)
        self.ok(*self.answer("--pick", "Keep TCP"))
        after = self.read(path)
        parsed = adr.parse(after)
        # Check the saved bytes before the parser normalizes trailing blanks.
        self.assertIn("````\n" + example + "\n````", after)
        normalized = "\n".join(line.rstrip() for line in example.split("\n"))
        self.assertIn("````\n" + normalized + "\n````", parsed.sections["Context"])
        self.assertEqual(parsed.prose, format2.PROSE_PLACEHOLDER)
        self.assertIn("Café", parsed.title)
        for _ in range(2):
            self.ok("render")
            self.assertEqual(self.read(path), after)
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o640)

    def test_invalid_rewrite_leaves_draft_and_question(self):
        repo = self.asked4()
        with mock.patch.object(format2_questions, "left_text", return_value="invalid"):
            said = self.refused(repo, *self.answer("--pick", "Keep TCP"))
        self.assertIn("ADR 4", said)
        self.assertIn("Nothing written", said)

    def test_fenced_example_is_verbatim_across_writes(self):
        hint = format2.PLACEHOLDER % 4
        example = ("```inline`text\n"
                   "   ~~~~md\n~~~\n~~~~ more\n## Coverage\n## Decision\n" + hint
                   + "\n    ~~~~\n## Consequences\n~~~~~\nEnd.  ")
        draft = format2_questions.draft_text(
            4, "Socket", "Transport", "2027-01-02", "Why.  ", [example])
        draft = draft.replace("\n", "\r\n")
        self.assertFalse(format2._holds_coverage(draft))
        self.assertTrue(format2._holds_coverage(draft + "## Coverage\r\n"))
        self.assertEqual(format2.renumbered(draft, 4, 5).count(hint), 1)
        after = format2_questions.left_text(draft, 4, "Admin")
        self.assertIn(example.replace("\n", "\r\n"), after)
        self.assertIn("Why.  \r\n", after)
        self.assertEqual(adr.parse(after).prose, format2.PROSE_PLACEHOLDER)

    def test_r1_answer_runs(self):
        self.asked4()
        self.assertIn("answer: 4, Admin socket; ADR 4 accepted",
                      self.ok(*self.answer("--pick", "Admin socket")))

    def tearDown_repo(self):
        if os.path.isdir(os.path.join(self.tmp, "spoold")):
            os.chdir(self.tmp)
            subprocess.run(["rm", "-rf", os.path.join(self.tmp, "spoold")], check=True)

    def test_r4_no_entry(self):
        repo = self.asked4(extra=())
        before = self.read(self.ledger)
        out = self.ok(*self.answer("--other", "Not now", "--no-entry"))
        self.assertIn("answer: 4, Other: Not now; no decision", out)
        self.assertEqual(self.read(os.path.join(self.decisions, "answered.md")),
                         "- 4. Diagnostics socket: Other: Not now (%s; 2027-01-02)\n" % TODAY)
        self.assertIsNone(self.draft_path(4))
        self.assertEqual(self.read(self.ledger), before)
        self.assertIsNone(self.block(4))
        self.assertTrue(repo)

    def test_r4_no_entry_beside_a_draft(self):
        repo = self.asked4()
        said = self.refused(repo, *self.answer("--pick", "Keep TCP", "--no-entry"))
        self.assertIn("agentik decisions reject 4 --reason R", said)

    def type_line(self, old, new):
        self.write(self.asked, self.read(self.asked).replace(old, new))

    def test_r4_owner_names_another_option(self):
        repo = self.asked4()
        self.type_line("**Your answer:**", "**Your answer:** Keep TCP")
        said = self.refused(repo, *self.answer("--pick", "Admin socket"))
        self.assertIn("names the option `Keep TCP`", said)

    def test_r4_owner_line_above(self):
        repo = self.asked4()
        self.type_line("checks no peer.\n", "checks no peer.\nOnly for admin peers, please.\n")
        said = self.refused(repo, *self.answer("--pick", "Admin socket"))
        self.assertIn("lines typed since", said)
        self.ok(*self.answer("--other", "Admin socket for admin peers"))
        self.assertIn("Other: Admin socket for admin peers; the owner's line: Only for admin "
                      "peers, please.", self.read(os.path.join(self.decisions, "answered.md")))

    def test_r4_refuse(self):
        repo = self.asked4()
        for flags in FORMAT1:
            with self.subTest(flags=flags):
                said = self.refused(repo, *self.answer("--pick", "Admin socket", *flags))
                self.assertIn("writes a format-1 entry", said)
        said = self.refused(repo, "answer", "9", "--pick", "Admin socket", "--source", "s")
        self.assertIn("no open question 9", said)
        said = self.refused(repo, *self.answer("--pick", "Admin socket", "--area", "Queue"))
        self.assertIn("holds its own area", said)
        self.committed(repo)
        git(repo, "checkout", "-q", "-b", "other")
        said = self.refused(repo, *self.answer("--pick", "Admin socket"))
        self.assertIn("branch other", said)
        git(repo, "checkout", "-q", "main")
        linked = self.linked_existing(repo)
        said = self.refused(linked, *self.answer("--pick", "Admin socket"))
        self.assertIn("linked worktree", said)

    def linked_existing(self, repo):
        linked = os.path.join(self.tmp, "linked")
        git(repo, "worktree", "add", "-q", "-b", "side", linked)
        os.chdir(linked)
        return linked

    def test_r4_atomic(self):
        repo = self.asked4()
        before = snapshot(repo)
        with mock.patch("decisions.format2_questions.commit_texts",
                        side_effect=Refusal("DECISIONS.md: cannot be written")):
            code, out, err = self.run_cli(*self.answer("--pick", "Admin socket"))
        self.assertEqual(code, 2, out + err)
        self.assertIn("cannot be written", out + err)
        self.assertEqual(snapshot(repo), before)
        self.assertIsNotNone(self.draft_path(4))

    def refused_ok(self, repo, *argv):
        """`argv`'s output, exit 0, every file byte-identical."""
        before = snapshot(repo)
        out = self.ok(*argv)
        self.assertEqual(snapshot(repo), before)
        return out

    def test_r4_left_under_a_decided_number(self):
        # review r1 F2: after `reject 4`, question 4 can leave no draft under ADR 4's number
        repo = self.asked4()
        self.ok("reject", "4", "--reason", "drafted wrong")
        said = self.refused(repo, *self.answer("--pick", "Keep TCP", "--area", "Transport"))
        self.assertIn("ADR 4 is in the log already", said)
        self.assertIn("--no-entry", said)
        self.assertIn("ADR 4 is in the log already",
                      self.refused(repo, *self.answer("--pick", "Keep TCP")))
        self.ok(*self.answer("--pick", "Keep TCP", "--no-entry"))
        self.assertIsNone(self.draft_path(4))
        self.ok("render", "--check")

    def test_r4_left_skeleton_must_parse(self):
        # review r1 F3: a context line that opens a code fence would hide `## Decision`
        repo = self.made(accept=(3,))
        self.ok(*new_argv(choice="```Which socket?"))
        said = self.refused(repo, *self.answer("--pick", "Admin socket", "--area",
                                               "Transport"))
        self.assertIn("draft ADR 4", said)
        self.assertIn("## Decision", said)
