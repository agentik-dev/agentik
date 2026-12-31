"""d47 (design/packets/d47-format2-reads.md): a ledger whose front matter says `format: 2`
is dispatched to its own verbs, `show`, `find`, `render`, `log` and `reply`. The fixture is a
temp repo made by `git init`: DECISIONS.md with `format: 2`, a CLAUDE.md holding a block, and
`decisions/` holding ADRs 1, 3, 5, 9 and 11 with their log lines and a draft ADR 14. The
project is the made-up print daemon `spoold`. Rows r1 to r10 are the packet's."""

import fcntl
import io
import json
import os
import re
import subprocess
import tempfile
from unittest import mock

import decisions
from decisions import adr, adrlog, cli
from decisions.common import VERSION
from tests.hermetic import Hermetic
from tests.test_d45_format_guard import BLOCK, snapshot
from tests.test_d46_adr_log import ADR9, PROSE9, S91, in_prose, make, prose

S11 = "Every change MUST pass `make check` before it lands."
S12 = "A commit SHOULD name its paths with `git add`."
S111 = "`spoold` MUST hold no more than `max_jobs` queued jobs."
ADR1 = make(1, ["- 1.1 " + S11, "- 1.2 " + S12], area="Every session", title="Working rules")
ADR3 = make(3, ["- 3.1 `spoold` MUST serve `Diag.Dump` on TCP port `7070`.",
                "- 3.2 `spoold` SHOULD log each dump to `dumps.log`."],
            status="superseded", title="Dumps over TCP")
ADR5 = make(5, ["- 5.1 `spoold` MUST keep at most `max_jobs` jobs queued."],
            status="superseded", area="Queue", title="A bounded queue")
ADR11 = make(11, ["- 11.1 %s (rewords 5.1)" % S111], area="Queue", title="Queue bound reworded")
DRAFT = make(14, ["- 14.1 `spoold` MUST drop dumps.", "- retires 9.1"], status="proposed",
             title="Drop dumps")
FIXTURE = [(1, ADR1), (3, ADR3), (5, ADR5), (9, ADR9), (11, ADR11)]
# c2 R3: the operation form under its explicit name; `FIXTURE` stays the default of
# `Base.repo` while a statement test reads it
FIXTURE_OPS = FIXTURE
# c2 R3: the prose form of the fixture: each ADR's number, title, status and area, its
# sentences in prose, and `supersedes` where its operations removed a statement
P1 = "Every change passes `make check` before it lands.\n\nA commit names its paths with `git add`."
PROSE1 = prose(1, P1, area="Every session", title="Working rules")
PROSE3 = prose(3, "`spoold` serves `Diag.Dump` on TCP port `7070` and logs each dump to "
               "`dumps.log`.", status="superseded", title="Dumps over TCP")
PROSE5 = prose(5, "`spoold` keeps at most `max_jobs` jobs queued.", status="superseded",
               area="Queue", title="A bounded queue")
P111 = "`spoold` holds no more than `max_jobs` queued jobs."
PROSE11 = prose(11, P111, area="Queue", title="Queue bound reworded", supersedes="5")
PROSE_DRAFT = prose(14, "`spoold` drops dumps.", status="proposed", title="Drop dumps",
                    supersedes="9")
PROSE_FIXTURE = [(1, PROSE1), (3, PROSE3), (5, PROSE5), (9, PROSE9), (11, PROSE11)]
FRONT = "---\nformat: 2\nstatus: current\n---\n"
VIEW = (FRONT + "# Decisions\n\n"
        "<!-- Generated from decisions/ by `agentik decisions render`; never edit this file. -->"
        "\n\n## In force\n\n"
        "### Every session\n- 1.1 %s\n- 1.2 %s\n\n"
        "### Queue\n- 11.1 %s\n\n"
        "### Transport\n- 9.1 %s\n" % (S11, S12, S111, S91))
R1 = re.compile(r"DECISIONS\.md: (\S+) is not built for a format-2 ledger in "
                r"agentik-decisions %s" % re.escape(VERSION))


def name(number):
    return "%04d-decision.md" % number


class Base(Hermetic):
    # c2 R3: True, or the tuple of the tests in prose: `repo` writes `PROSE_FIXTURE` and
    # `PROSE_DRAFT` for them (`in_prose`)
    PROSE = False

    def setUp(self):
        super().setUp()
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="decisions-d47-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", self.tmp])
        self.addCleanup(os.chdir, os.getcwd())

    def write(self, path, text):
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)

    def read(self, path):
        with open(path, encoding="utf-8", newline="") as handle:
            return handle.read()

    def fixture(self):
        """c2 R3: the fixture's ADRs, in prose where the class is."""
        return PROSE_FIXTURE if in_prose(self) else FIXTURE

    # e2 R3 calls `repo` on a class of its own, so `repo` reads `PROSE` with a default
    def repo(self, name="spoold", front=FRONT, folder=None, adrs=None):
        """A git repo holding the format-2 fixture; cwd moves in. c2 R3: `adrs` defaults to
        `fixture()`, and the draft is in prose where the class is."""
        prose_form = in_prose(self)
        adrs = (PROSE_FIXTURE if prose_form else FIXTURE) if adrs is None else adrs
        repo = os.path.join(folder or self.tmp, name)
        os.makedirs(os.path.join(repo, "decisions", "proposed"))
        os.makedirs(os.path.join(repo, "decisions", "archive"))
        subprocess.run(["git", "-C", repo, "init", "-q"], check=True)
        self.write(os.path.join(repo, "DECISIONS.md"), front + "# Decisions\n")
        self.write(os.path.join(repo, "CLAUDE.md"), "# spoold\n\n" + BLOCK)
        self.decisions = os.path.join(repo, "decisions")
        for number, text in adrs:
            self.add(number, text)
        self.write(os.path.join(self.decisions, "proposed", "0014-draft.md"),
                   PROSE_DRAFT if prose_form else DRAFT)
        os.chdir(repo)
        return repo

    def add(self, number, text, event="accept"):
        parsed = adr.parse(text)
        with open(os.path.join(self.decisions, name(number)), "wb") as handle:
            handle.write(text.encode("utf-8"))
        adrlog.append(os.path.join(self.decisions, adrlog.LOG),
                      adrlog.record(event, parsed, text, parsed.date))

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        code = decisions.main(["--no-input"] + list(argv), out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def ok(self, *argv):
        code, out, err = self.run_cli(*argv)
        self.assertEqual(code, 0, out + err)
        return out

    def block(self, repo):
        text = self.read(os.path.join(repo, "CLAUDE.md"))
        return text.split("<!-- BEGIN GENERATED: decisions -->\n")[1].split("<!-- END")[0]


class Dispatch(Base):
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r1_format_3_keeps_d45",
             "test_r1_other_verbs_are_refused",
             "test_r1_render_flags_refused",
             "test_r1_the_read_verbs_run",)

    def test_answer_dispatch_reads_the_format_once(self):
        repo = self.repo(adrs=[])
        path = os.path.join(repo, "DECISIONS.md")
        original = open
        reads = []

        def opened(file, *args, **kwargs):
            if file == path:
                reads.append(file)
            return original(file, *args, **kwargs)

        with mock.patch("builtins.open", opened), mock.patch.dict(
                cli.VERBS2, {"answer": lambda *_: 0}):
            self.ok("answer", "9", "--pick", "A", "--source", "s")
        self.assertEqual(reads, [path])

    def test_r1_the_read_verbs_run(self):
        repo = self.repo()
        for argv in (["show", "9"], ["find", "admin"], ["render", "--check"], ["log"]):
            code, out, err = self.run_cli(*argv)
            with self.subTest(argv=argv):
                self.assertIn(code, (0, 1), out + err)
                self.assertNotIn("is not read by", out + err)
        self.assertTrue(os.path.isdir(repo))

    def test_r1_other_verbs_are_refused(self):
        repo = self.repo()
        # d53 built `new` and `answer` for a format-2 ledger, d54 built `ask`, c7 R2 `audit`:
        # no verb is left, so the refusal is shown for `audit` taken out of VERBS2
        patcher = mock.patch.dict(cli.VERBS2)
        patcher.start()
        self.addCleanup(patcher.stop)
        del cli.VERBS2["audit"]
        verbs = [["audit"]]
        for argv in verbs:
            before = snapshot(repo, os.environ["HOME"])
            code, out, err = self.run_cli(*argv)
            said = " ".join((out + err).split())
            with self.subTest(argv=argv):
                self.assertEqual(code, 2, said)
                self.assertEqual(R1.search(said).group(1), argv[0])
                self.assertEqual(snapshot(repo, os.environ["HOME"]), before)

    def test_r1_render_flags_refused(self):
        repo = self.repo()
        draft = os.path.join(self.tmp, "draft.md")
        self.write(draft, "# draft\n")
        for argv in (["render", "--fold-tails"], ["render", "--lint", "--draft", draft]):
            before = snapshot(repo)
            code, out, err = self.run_cli(*argv)
            with self.subTest(argv=argv):
                self.assertEqual(code, 2, out + err)
                self.assertIn("format-2", " ".join((out + err).split()))
                self.assertEqual(snapshot(repo), before)

    def test_r1_log_on_format_1(self):
        repo = os.path.join(self.tmp, "plain")
        os.makedirs(repo)
        subprocess.run(["git", "-C", repo, "init", "-q"], check=True)
        os.chdir(repo)
        self.ok("init")
        code, out, err = self.run_cli("log")
        self.assertEqual(code, 2, out + err)
        self.assertIn("DECISIONS.md: log reads a format-2 ledger; this one is format 1",
                      " ".join((out + err).split()))

    def test_r1_format_3_keeps_d45(self):
        self.repo(front="---\nformat: 3\n---\n")
        code, out, err = self.run_cli("show", "9")
        self.assertEqual(code, 2)
        self.assertIn("format 3 is not read by agentik-decisions %s" % VERSION,
                      " ".join((out + err).split()))


class RenderWrites(Base):
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r5_a_held_lock_refuses", "test_r5_an_edited_adr")

    def test_r5_an_edited_adr(self):
        repo = self.repo()
        with open(os.path.join(self.decisions, name(9)), "ab") as handle:
            handle.write(b"More.\n")
        before = snapshot(repo, os.environ["HOME"])
        code, out, err = self.run_cli("render")
        self.assertEqual(code, 1, out + err)
        self.assertEqual(out.splitlines(), ["ADR 9: its file differs from the digest logged at "
                                            "log.jsonl:4"])
        self.assertEqual(snapshot(repo, os.environ["HOME"]), before)

    def test_r5_a_held_lock_refuses(self):
        repo = self.repo()
        fd = os.open(os.path.join(repo, ".new.lock"), os.O_CREAT | os.O_RDWR, 0o644)
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.addCleanup(os.close, fd)
        before = snapshot(repo)
        with mock.patch("decisions.format2.WAIT", 0.2):
            code, out, err = self.run_cli("render")
        self.assertEqual(code, 2, out + err)
        self.assertIn("is held by", " ".join((out + err).split()))
        self.assertEqual(snapshot(repo), before)


class Check(Base):
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r6_a_deleted_adr", "test_r6_fresh", "test_r6_lint_warns_on_a_large_area")

    def check(self, repo, want):
        before = snapshot(repo, os.environ["HOME"])
        code, out, err = self.run_cli("render", "--check")
        self.assertEqual(code, want, out + err)
        self.assertEqual(snapshot(repo, os.environ["HOME"]), before)
        return out

    def test_r6_fresh(self):
        repo = self.repo()
        self.ok("render")
        self.check(repo, 0)

    def test_r6_a_deleted_adr(self):
        repo = self.repo()
        self.ok("render")
        os.remove(os.path.join(self.decisions, name(11)))
        out = self.check(repo, 1)
        self.assertTrue(out.startswith("ADR 11: "), out)

    def test_r6_lint_warns_on_a_large_area(self):
        self.repo()
        # c2 R1: ADR 20 in prose, a paragraph for each of its 39 sentences
        many = ["`spoold` keeps the spool file number %d under `spool_dir`, written once and "
                "renamed into place, so a reader never sees half a job.\n" % k
                for k in range(1, 40)]
        self.add(20, make(20, many, title="Spool files"))
        code, out, err = self.run_cli("render", "--lint")
        self.assertEqual(code, 0, out + err)
        self.assertIn("render: warning: the area Transport of DECISIONS.md is", err)
        self.assertIn("past 4,096 B", err)
        self.assertNotIn("Queue", err)
        self.assertIn("render: the block for CLAUDE.md is", out)


class Doctor(Base):
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r10_describe_config",)

    def test_r10_describe_config(self):
        self.repo()
        got = json.loads(self.ok("describe", "config", "--json"))
        settings = {s["key"]: s for s in got["settings"]}
        self.assertEqual(settings["format"]["value"], 2)
        self.assertIsNone(settings["cap.in_force"]["value"])
        self.assertTrue(settings["ledger"]["value"].endswith("DECISIONS.md"))


TREE_ADR = make(2, ["- 2.1 Every session MUST use plain words."],
                area="Every session of the tree", title="Plain words")
# c2 R1: TREE_ADR in prose
PROSE_TREE_ADR = prose(2, "Every session uses plain words.", area="Every session of the tree",
                       title="Plain words")
JOBS = "- 20.1 `spoold` MUST log each job to `jobs.log`."


class ReviewR1(Base):
    """The findings of the round-1 review: F1 the size `render` states for DECISIONS.md, F2
    `show --area` on two areas that fold alike, F3 a tree area whose statements all left
    force."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_f1_render_states_the_files_real_size",)

    def test_f1_render_states_the_files_real_size(self):
        repo = self.repo()
        path = os.path.join(repo, "DECISIONS.md")
        before = os.path.getsize(path)
        out = self.ok("render")
        after = os.path.getsize(path)
        self.assertGreater(after, before)
        self.assertIn("render: wrote DECISIONS.md: %d B to %d B, %+d B\n"
                      % (before, after, after - before), out)
        self.assertEqual([line for line in out.splitlines() if "DECISIONS.md" in line and "turn" in line], [])
        self.assertIn("render: wrote CLAUDE.md: ", out)
        self.assertIn("; the block is loaded on every turn\n", out)

    def test_f1_a_missing_file_counts_0_bytes(self):
        from decisions import format2
        self.assertEqual(format2.file_bytes(os.path.join(self.tmp, "absent.md")), 0)

    def tree_repo(self):
        folder = os.path.join(self.tmp, "suite")
        os.makedirs(folder)
        tree_adr = PROSE_TREE_ADR if in_prose(self) else TREE_ADR
        repo = self.repo("suite-hq", folder=folder, adrs=self.fixture() + [(2, tree_adr)])
        return repo, os.path.join(folder, "CLAUDE.md")
