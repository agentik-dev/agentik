"""d48 (design/packets/d48-format2-writes.md): the verbs that write a format-2 ledger,
`init --format 2`, `propose`, `accept` and `reject`, and the gate lines they list. The
fixture is a temp git repo made by `git init` and `init --format 2`, with the design's ADRs
3, 5, 9, 10 and 11 written as drafts in `decisions/proposed/`. The project is the made-up
print daemon `spoold`. Rows r1 to r8 are the packet's."""

import datetime
import fnmatch
import io
import os
import subprocess
import tempfile
from unittest import mock

import decisions
from decisions import adr, adrlog, common, format2, init
from decisions.common import Refusal
from tests.hermetic import Hermetic
from tests.test_d45_format_guard import snapshot
from tests.test_d46_adr_log import P9, S91, in_prose, make, prose

# s4f5 R2: the one day the tool reads in each test, so a run that crosses midnight passes.
TODAY = "2026-12-10"
GIT = ["git", "-c", "user.name=f", "-c", "user.email=f", "-c", "commit.gpgsign=false"]
ADR3 = make(3, ["- 3.1 `spoold` MUST serve `Diag.Dump` on TCP port `7070`.",
                "- 3.2 `spoold` SHOULD log each dump to `dumps.log`."],
            status="proposed", title="Dumps over TCP")
ADR5 = make(5, ["- 5.1 `spoold` MUST keep at most `max_jobs` jobs queued."],
            status="proposed", area="Queue", title="A bounded queue")
ADR9 = make(9, ["- 9.1 " + S91, "- retires 3.1", "- retires 3.2 (unbuilt)"],
            status="proposed", title="Diagnostics go through the admin socket")
S101 = "`spool submit` MUST exit 3 when `spoold` answers `queue_full`."
# The design's 10.2 holds a code span; this one holds none, so it shows `[no identifier]`.
S102 = "The client SHOULD print the queue's length on that exit."
ADR10 = make(10, ["- 10.1 " + S101, "- 10.2 " + S102], status="proposed", area="CLI",
             title="A full queue has its own exit status")
S111 = "`spoold` MUST hold no more than `max_jobs` queued jobs."
ADR11 = make(11, ["- 11.1 %s (rewords 5.1)" % S111], status="proposed", area="Queue",
             title="Queue bound reworded")
ADR12 = make(12, ["- 12.1 `spoldd` MAY serve `Diag.Dump` on TCP port `7070`.",
                  "- retires 9.1"], status="proposed", title="Dumps over TCP again")
DRAFTS = {3: ADR3, 5: ADR5, 9: ADR9, 10: ADR10, 11: ADR11}
# c2 R3: the operation form under its explicit name; `DRAFTS` stays the default of
# `Base.repo` while a statement test reads it
DRAFTS_OPS = DRAFTS
# c2 R3: the prose form of each draft: its number, title, status and area, its sentences in
# prose, and `supersedes` where its operations removed a statement
P10 = ("`spool submit` exits 3 when `spoold` answers `queue_full`.\n\nThe client prints the "
       "queue's length on that exit.")
PROSE_ADR3 = prose(3, "`spoold` serves `Diag.Dump` on TCP port `7070` and logs each dump to "
                   "`dumps.log`.", status="proposed", title="Dumps over TCP")
PROSE_ADR5 = prose(5, "`spoold` keeps at most `max_jobs` jobs queued.", status="proposed",
                   area="Queue", title="A bounded queue")
PROSE_ADR9 = prose(9, P9, status="proposed", title="Diagnostics go through the admin socket",
                   supersedes="3")
PROSE_ADR10 = prose(10, P10, status="proposed", area="CLI",
                    title="A full queue has its own exit status")
PROSE_ADR11 = prose(11, "`spoold` holds no more than `max_jobs` queued jobs.",
                    status="proposed", area="Queue", title="Queue bound reworded",
                    supersedes="5")
PROSE_ADR12 = prose(12, "`spoldd` may serve `Diag.Dump` on TCP port `7070`.",
                    status="proposed", title="Dumps over TCP again", supersedes="9")
DRAFTS_PROSE = {3: PROSE_ADR3, 5: PROSE_ADR5, 9: PROSE_ADR9, 10: PROSE_ADR10,
                11: PROSE_ADR11}
FRONT = "---\nformat: 2\n---\n"
EMPTY_VIEW = (FRONT + "# Decisions\n\n<!-- Generated from decisions/ by `agentik decisions "
              "render`; never edit this file. -->\n\n## In force\n")
UNION = "decisions/log.jsonl merge=union"
GATED = ["DECISIONS.md", "decisions/log.jsonl", "decisions/answered.md",
         "decisions/[0-9]*.md", "decisions/archive/*"]
VOCAB = "version: 1\nrules:\n  no_bare_row_codes_to_owner: true\n"


def git(repo, *argv):
    subprocess.run(GIT + ["-C", repo] + list(argv), check=True, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)


def gated(lines, path):
    """True when a line of `lines` matches `path` one path segment at a time."""
    parts = path.split("/")
    return any(len(line.split("/")) == len(parts) and all(
        fnmatch.fnmatchcase(p, g) for p, g in zip(parts, line.split("/"))) for line in lines)


def on_day(case, day=TODAY):
    """s4f5 R2: the tool's today is `day` (YYYY-MM-DD) for the whole of `case`."""
    patch = mock.patch.object(common, "today", return_value=datetime.date.fromisoformat(day))
    patch.start()                  # enterContext is 3.11; the floor is 3.9
    case.addCleanup(patch.stop)


class Base(Hermetic):

    def setUp(self):
        super().setUp()
        on_day(self)
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="decisions-d48-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", self.tmp])
        self.addCleanup(os.chdir, os.getcwd())

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)

    def read(self, path):
        with open(path, encoding="utf-8", newline="") as handle:
            return handle.read()

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        code = decisions.main(["--no-input"] + list(argv), out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def ok(self, *argv):
        code, out, err = self.run_cli(*argv)
        self.assertEqual(code, 0, out + err)
        return out

    def refused(self, repo, *argv):
        before = snapshot(repo)
        code, out, err = self.run_cli(*argv)
        self.assertEqual(code, 2, out + err)
        self.assertEqual(snapshot(repo), before)
        return " ".join((out + err).split())

    # c2 R3: True, or the tuple of the tests in prose: `repo` writes `DRAFTS_PROSE` for them
    PROSE = False

    def repo(self, name="spoold", drafts=None):
        drafts = (DRAFTS_PROSE if in_prose(self) else DRAFTS) if drafts is None else drafts
        repo = os.path.join(self.tmp, name)
        os.makedirs(repo)
        subprocess.run(["git", "-C", repo, "init", "-q", "-b", "main"], check=True)
        os.chdir(repo)
        self.ok("init", "--format", "2")
        self.decisions = os.path.join(repo, "decisions")
        for number, text in sorted(drafts.items()):
            self.draft(number, text)
        return repo

    def draft(self, number, text):
        self.write(os.path.join(self.decisions, "proposed", "%04d-draft.md" % number), text)

    def placed(self, number):
        found = [n for n in os.listdir(self.decisions) if n.startswith("%04d-" % number)]
        return os.path.join(self.decisions, found[0]) if found else None

    def log(self):
        return adrlog.read(os.path.join(self.decisions, adrlog.LOG))


class Init(Base):

    def test_r1_files(self):
        repo = self.repo(drafts={})
        self.assertEqual(self.read(os.path.join(repo, "DECISIONS.md")), EMPTY_VIEW)
        self.assertTrue(os.path.isdir(os.path.join(repo, "decisions", "proposed")))
        self.assertEqual(self.read(os.path.join(repo, "decisions", "log.jsonl")), "")
        self.assertIn("<!-- BEGIN GENERATED: decisions -->",
                      self.read(os.path.join(repo, "CLAUDE.md")))
        self.assertEqual(self.read(os.path.join(repo, ".gitattributes")), UNION + "\n")
        self.ok("render", "--check")

    def test_r1_second_init_refuses(self):
        repo = self.repo(drafts={})
        for argv in (["init", "--format", "2"], ["init"]):
            with self.subTest(argv=argv):
                self.refused(repo, *argv)

    def test_r1_gitattributes_once(self):
        repo = os.path.join(self.tmp, "kept")
        os.makedirs(repo)
        subprocess.run(["git", "-C", repo, "init", "-q", "-b", "main"], check=True)
        self.write(os.path.join(repo, ".gitattributes"), "*.png binary\n" + UNION + "\n")
        os.chdir(repo)
        self.ok("init", "--format", "2")
        text = self.read(os.path.join(repo, ".gitattributes"))
        self.assertEqual(text, "*.png binary\n" + UNION + "\n")
        other = os.path.join(self.tmp, "added")
        os.makedirs(other)
        subprocess.run(["git", "-C", other, "init", "-q", "-b", "main"], check=True)
        self.write(os.path.join(other, ".gitattributes"), "*.png binary")
        os.chdir(other)
        self.ok("init", "--format", "2")
        self.assertEqual(self.read(os.path.join(other, ".gitattributes")),
                         "*.png binary\n" + UNION + "\n")

    def test_r1_format_one_unchanged(self):
        said = []
        for name, argv in (("plain", ["init"]), ("one", ["init", "--format", "1"])):
            repo = os.path.join(self.tmp, name)
            os.makedirs(repo)
            subprocess.run(["git", "-C", repo, "init", "-q", "-b", "main"], check=True)
            os.chdir(repo)
            said.append(self.ok(*argv).replace(repo, "REPO"))
            self.assertEqual(self.read(os.path.join(repo, "DECISIONS.md")), init.EMPTY)
            self.assertFalse(os.path.exists(os.path.join(repo, "decisions")))
            self.assertFalse(os.path.exists(os.path.join(repo, ".gitattributes")))
        self.assertEqual(said[0], said[1])
        self.assertIn("init: wrote DECISIONS.md: # Decisions and its three sections, empty",
                      said[0])


class Numbers(Base):

    def test_r2_next_number(self):
        repo = self.repo(drafts={4: make(4, ["- 4.1 x"], status="proposed")})
        self.write(os.path.join(self.decisions, "0009-placed.md"), "x")
        adrlog.append(os.path.join(self.decisions, adrlog.LOG),
                      {"event": "accept", "adr": 9, "date": TODAY, "digest": "sha256:0",
                       "adds": [], "retires": []})
        self.write(os.path.join(repo, "OPEN-QUESTIONS.md"),
                   "# Decisions for the owner\n\n## 12. Which socket?\n\nText.\n\n"
                   "## Decided without asking\n")
        self.write(os.path.join(self.decisions, "answered.md"), "- 15. no entry; 2027-01-02\n")
        path = os.path.join(repo, "DECISIONS.md")
        self.assertEqual(format2.next_number(path), 16)

    def test_r2_each_place(self):
        cases = [("archive", lambda d, r: self.write(os.path.join(d, "archive", "0020-a.md"),
                                                     "x"), 21),
                 ("log", lambda d, r: adrlog.append(os.path.join(d, adrlog.LOG), {
                     "event": "reject", "adr": 22, "date": TODAY, "digest": "sha256:0"}), 23),
                 ("answered", lambda d, r: self.write(os.path.join(r, "OPEN-QUESTIONS.md"),
                  "# Decisions for the owner\n\n## Decided without asking\n\n## Answered\n\n"
                  "- 17. Which socket? Unix; 2027-01-02\n"), 18),
                 ("draft", lambda d, r: self.write(os.path.join(d, "proposed", "0007-a.md"),
                                                   "x"), 8)]
        for name, place, want in cases:
            with self.subTest(place=name):
                repo = self.repo(name=name, drafts={})
                place(self.decisions, repo)
                self.assertEqual(format2.next_number(os.path.join(repo, "DECISIONS.md")), want)


class Propose(Base):

    def test_r3_slug(self):
        self.repo(drafts={})
        out = self.ok("propose", "--title", "Ünïcode: a VERY long title, which runs past the "
                      "forty-character mark", "--area", "Queue")
        name = out.split("decisions/proposed/")[1].split()[0].rstrip(".,")
        slug = name[len("0001-"):-len(".md")]
        self.assertLessEqual(len(slug), 40)
        self.assertEqual(slug, "n-code-a-very-long-title-which-runs-past")

class Where(Base):
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r4_branch_named", "test_r4_outside_git")

    def committed(self):
        repo = self.repo(drafts={})
        git(repo, "add", "DECISIONS.md", "CLAUDE.md", ".gitattributes", "decisions")
        git(repo, "commit", "-q", "-m", "fixture")
        return repo

    def test_r4_linked_worktree(self):
        repo = self.committed()
        linked = os.path.join(self.tmp, "linked")
        git(repo, "worktree", "add", "-q", "-b", "side", linked)
        os.chdir(linked)
        self.decisions = os.path.join(linked, "decisions")
        self.draft(3, ADR3)
        for argv in (["accept", "3", "--source", "s"], ["reject", "3", "--reason", "r"],
                     ["propose", "--renumber", "3"]):
            with self.subTest(argv=argv):
                said = self.refused(linked, *argv)
                self.assertIn("linked worktree", said)
                self.assertIn("main working tree", said)
        out = self.ok("propose", "--title", "Elsewhere", "--area", "Queue")
        self.assertIn("decisions/proposed/0004-elsewhere.md", out)

    def test_r4_other_branch(self):
        repo = self.committed()
        git(repo, "checkout", "-q", "-b", "other")
        self.draft(3, ADR3)
        for argv in (["accept", "3", "--source", "s"], ["reject", "3", "--reason", "r"]):
            with self.subTest(argv=argv):
                said = self.refused(repo, *argv)
                self.assertIn("branch other", said)
                self.assertIn("branch main", said)
        self.ok("propose", "--title", "Here", "--area", "Queue")

    def test_r4_branch_named(self):
        repo = self.repo()
        path = os.path.join(repo, "DECISIONS.md")
        self.write(path, self.read(path).replace("format: 2\n", "format: 2\nbranch: trunk\n"))
        said = self.refused(repo, "accept", "3", "--source", "s")
        self.assertIn("branch trunk", said)
        git(repo, "checkout", "-q", "-b", "trunk")
        self.ok("accept", "3", "--source", "s")

    def test_r4_outside_git(self):
        folder = os.path.join(os.environ["HOME"], "tree")
        os.makedirs(folder)
        os.chdir(folder)
        ledger = os.path.join(folder, "DECISIONS.md")
        self.ok("init", "--format", "2", "--ledger", ledger)
        self.decisions = os.path.join(folder, "decisions")
        self.draft(3, PROSE_ADR3)
        self.ok("accept", "3", "--source", "s", "--ledger", ledger)
        self.assertFalse(os.path.exists(os.path.join(folder, ".gitattributes")))


class Accept(Base):
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r5_atomic",)

    def test_r5_atomic(self):
        repo = self.repo()
        self.ok("accept", "3", "--source", "s")
        with mock.patch("decisions.format2.commit_texts",
                        side_effect=Refusal("DECISIONS.md: cannot be written")):
            said = self.refused(repo, "accept", "9", "10", "--source", "s")
        self.assertIn("cannot be written", said)
        self.assertTrue(os.path.exists(os.path.join(self.decisions, "proposed",
                                                    "0009-draft.md")))
        self.assertEqual(len(self.log()), 1)


class Gates(Base):
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r8_checkout",)

    def lines(self, gates):
        return [line.strip() for line in self.read(gates).splitlines()
                if line.strip() and not line.startswith("#")]

    def test_r8_checkout(self):
        repo = self.repo()
        self.ok("accept", "3", "--source", "s")
        self.ok("render")
        self.ok("reject", "5", "--reason", "r")
        lines = self.lines(os.path.join(repo, ".claude", "edit-gates"))
        for line in GATED:
            self.assertEqual(lines.count(line), 1, lines)
        self.assertTrue(gated(lines, "decisions/0009-x.md"))
        self.assertFalse(gated(lines, "decisions/proposed/0012-x.md"))
        self.assertTrue(gated(lines, "decisions/archive/0001-old.md"))

    def test_r8_folder_layer(self):
        folder = os.path.join(os.environ["HOME"], "tree")
        os.makedirs(folder)
        os.chdir(folder)
        ledger = os.path.join(folder, "DECISIONS.md")
        self.ok("init", "--format", "2", "--ledger", ledger)
        self.ok("render", "--ledger", ledger)
        lines = self.lines(os.path.join(folder, ".claude", "edit-gates"))
        for line in GATED:
            self.assertEqual(lines.count(line), 1, lines)
        self.assertFalse(os.path.exists(os.path.join(folder, "decisions", ".claude")))
        self.assertTrue(gated(lines, "decisions/0009-x.md"))
        self.assertFalse(gated(lines, "decisions/proposed/0012-x.md"))


class ReviewR1(Base):
    """Review round 1 of d48: F1, F2, F4, N1 and N2, each with its reproduction."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_f1_superseded_keeps_line_ends", "test_f2_tag_named_like_the_branch")

    def test_f1_superseded_keeps_line_ends(self):
        mixed = PROSE_ADR3.replace("\n", "\r\n", 1)
        for name, text in (("mixed", mixed), ("crlf", PROSE_ADR3.replace("\n", "\r\n"))):
            with self.subTest(line_ends=name):
                self.repo(name=name, drafts={3: text, 9: PROSE_ADR9})
                self.ok("accept", "3", "--source", "s")
                with open(self.placed(3), "rb") as handle:
                    accepted = handle.read()
                self.ok("accept", "9", "--source", "s")
                with open(self.placed(3), "rb") as handle:
                    superseded = handle.read()
                self.assertEqual(superseded, accepted.replace(b"status: accepted",
                                                              b"status: superseded"))
                self.assertEqual(adr.parse(superseded.decode("utf-8")).status, "superseded")
                self.assertEqual(adr.digest(superseded), self.log()[0]["digest"])
                self.ok("render", "--check")

    def committed(self):
        repo = self.repo(drafts={})
        git(repo, "add", "DECISIONS.md", "CLAUDE.md", ".gitattributes", "decisions")
        git(repo, "commit", "-q", "-m", "fixture")
        return repo

    def test_f2_tag_named_like_the_branch(self):
        repo = self.committed()
        git(repo, "tag", "main")
        self.draft(3, PROSE_ADR3)
        self.draft(5, PROSE_ADR5)
        self.ok("accept", "3", "--source", "s")
        self.ok("reject", "5", "--reason", "r")
        self.assertEqual([(e["event"], e["adr"]) for e in self.log()],
                         [("accept", 3), ("reject", 5)])
        git(repo, "checkout", "-q", "-b", "other")
        self.draft(10, PROSE_ADR10)
        said = self.refused(repo, "accept", "10", "--source", "s")
        self.assertIn("on branch other, and accept runs only in the main working tree on "
                      "branch main", said)

    def test_n2_renumber_refusal_names_its_verb(self):
        repo = self.committed()
        linked = os.path.join(self.tmp, "linked")
        git(repo, "worktree", "add", "-q", "-b", "side", linked)
        os.chdir(linked)
        self.decisions = os.path.join(linked, "decisions")
        self.draft(3, ADR3)
        said = self.refused(linked, "propose", "--renumber", "3")
        self.assertIn("propose --renumber: this checkout is a linked worktree on branch side, "
                      "and propose --renumber runs only in the main working tree on branch "
                      "main", said)
