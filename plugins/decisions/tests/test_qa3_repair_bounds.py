"""Row qa3-decisions-recovery-2: `render --repair` acts only on the files a format-2 write of
its own ledger makes, never on an edit-gates list, and changes an edit-gated file only on a
code typed at the person's own terminal.

The fixture is `test_qa3_recovery.Fixture` (hermetic: `HOME` a temp folder), a ledger with ADR
3 in force and drafts 9 and 10. Each journal a refusal case reads is built here from the cold
read's inputs (S1 to S5, T1), under the test's temp folder W and the test's `HOME`. The
terminal, the environment and the ancestors are `batchaccept.HOST`'s, replaced in each test,
so no test opens the real `/dev/tty` or runs `ps`. One class, and one ledger copy for several
cases, keep the file under 3 s. Rows R1 to R3, and R7 of review 1, are the row's."""

import copy
import io
import json
import os
import shutil
import subprocess
import unicodedata
from unittest import mock

import decisions
from decisions import batchaccept, render
from decisions.ledger import TREE_SESSION
from tests.test_d46_adr_log import prose
from tests.test_d48_format2_writes import PROSE_ADR10
from tests.test_dc2_batch_accept import PERSON, FakeTerminal, typed
from tests.test_qa3_recovery import (JOURNAL, PREFER, PREFIX, PROPOSE, REPAIR, SCHEMA, Fixture,
                                     Stop, flat, read_bytes, sha, stopping, temps_in)
from tests import test_new

REFUSES = "is not a file a write of"
TREE_ADR = prose(20, "Every session reads the queue's bound before it starts a job.",
                 status="proposed", area=TREE_SESSION, title="Read the bound first")
EMPTY_BLOCK = render.BEGIN + "\n" + render.END + "\n"
# hq ADR 144's structural set, as the root's gate writer puts it in a checkout's list
STRUCTURAL = ("CLAUDE.md", "AGENTS.md", "DECISIONS.md", "decisions/log.jsonl",
              "decisions/answered.md", "decisions/[0-9]*.md", "decisions/archive/*",
              "PREFERENCES.md", "preferences/log.jsonl")
STRUCTURAL_LIST = "".join(line + "\n" for line in STRUCTURAL).encode("utf-8")


def everything(*roots):
    """{path: bytes, or ("link", its target)} of every file and link under each root, `.git`
    included."""
    found = {}
    for root in roots:
        for folder, dirs, files in os.walk(root):
            for name in files + [d for d in dirs if os.path.islink(os.path.join(folder, d))]:
                path = os.path.join(folder, name)
                if os.path.islink(path):
                    found[path] = ("link", os.readlink(path))
                else:
                    found[path] = read_bytes(path)
    return found


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)


def no_hooks(folder, names):
    """copytree's ignore: git's sample hooks, which no verb reads."""
    return ["hooks"] if os.path.basename(folder) == ".git" else []


def once(real):
    """`real`, answered once per real folder and arguments within a test."""
    found = {}

    def answer(folder, *args, **kwargs):
        key = (os.path.realpath(folder), args, tuple(sorted(kwargs.items())))
        if key not in found:
            found[key] = real(folder, *args, **kwargs)
        return copy.deepcopy(found[key])
    return answer


class Yes:
    source = "a test's yes"

    def __call__(self, digest, err):
        pass


class RepairBounds(Fixture):
    """Each test holds a person's terminal that types the code shown, and counts each time
    the terminal is opened."""

    def setUp(self):
        super().setUp()
        self.home = os.path.realpath(os.environ["HOME"])
        self.terminals, self.opened = [], 0
        self.person()
        # every command asks git again for its checkout's top and its records; within one
        # test no checkout moves and no git setting changes, so one answer per folder
        # stands, and the file runs under 3 s (R5)
        for name, real in (("decisions.ledger.git_top", decisions.ledger.git_top),
                           ("decisions.common._resolved", decisions.common._resolved)):
            patch = mock.patch(name, once(real))
            patch.start()
            self.addCleanup(patch.stop)

    def ledger(self, name):
        """The fixture's copy, without git's sample hooks."""
        copy = os.path.join(self.tmp, name)
        shutil.copytree(self._template_repo, copy, symlinks=True, ignore=no_hooks)
        os.chdir(copy)
        self.decisions = os.path.join(copy, "decisions")
        return copy

    def person(self, env=None, ancestors=PERSON, answer=typed):
        """HOST for this test: `env`, `ancestors`, and a terminal answering `answer(written)`,
        or none where `answer` is None."""
        def tty():
            self.opened += 1
            if answer is None:
                raise OSError(6, "Device not configured")
            term = FakeTerminal(answer)
            self.terminals.append(term)
            return term
        patch = mock.patch.dict(batchaccept.HOST, {"env": lambda: dict(env or {}),
                                                   "ancestors": lambda: list(ancestors),
                                                   "tty": tty})
        patch.start()
        self.addCleanup(patch.stop)

    def main(self, *argv):
        """`decisions.main` with no global `--no-input`, which the batch `accept` refuses."""
        out, err = io.StringIO(), io.StringIO()
        code = decisions.main(list(argv), out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def plant(self, repo, files=(), removes=()):
        """A journal in `repo` naming each `(target, temp, bytes)`, its temp file written with
        those bytes, and each removal by the sha256 of its bytes; the journal's path."""
        entries = []
        for target, temp, data in files:
            put(temp, data)
            entries.append({"target": target, "temp": temp, "sha256": sha(data)})
        gone = [{"path": path, "sha256": sha(read_bytes(path))} for path in removes]
        journal = os.path.join(repo, JOURNAL)
        put(journal, json.dumps({"schema": SCHEMA, "pid": 1, "files": entries,
                                 "removes": gone}).encode("utf-8"))
        return journal

    def unplant(self, repo, *paths):
        """The journal of `repo` and each of `paths` removed, after a case that left them."""
        for path in (os.path.join(repo, JOURNAL),) + paths:
            if os.path.lexists(path):
                os.remove(path)

    def refused_whole(self, first, *argv, fault=REFUSES):
        """R1: `render --repair` exits 2 naming `first`, with every file under W and the
        test's home byte for byte, the journal and temp files included, and no terminal."""
        before = everything(self.tmp, self.home)
        opened = self.opened
        code, out, err = self.run_cli("render", "--repair", *argv)
        self.assertEqual(code, 2, out + err)
        said = flat(out + err)
        self.assertIn("render --repair: %s: %s %s" % (JOURNAL, first, fault), said)
        self.assertIn("nothing written", said)
        self.assertEqual(everything(self.tmp, self.home), before)
        self.assertEqual(self.opened, opened)
        return said

    # R1: each journal naming a path outside this ledger's files is refused whole

    def test_r1_the_cold_reads_probes(self):
        at = self.ledger("x")
        outside = os.path.join(self.tmp, "outside")
        with self.subTest(case="S1, a target outside the checkout"):
            notes, planted = os.path.join(outside, "notes.txt"), os.path.join(
                outside, PREFIX + "planted")
            put(notes, b"the person's notes\n")
            self.plant(at, files=[(notes, planted, b"bytes the journal's author chose\n")])
            self.refused_whole(notes)
            self.unplant(at, planted)
        with self.subTest(case="S2, removals outside the checkout"):
            keep, empty = os.path.join(outside, "keep.txt"), os.path.join(outside, "empty.lock")
            put(keep, b"keep me\n")
            put(empty, b"")
            self.plant(at, removes=[keep, empty])
            self.refused_whole(keep)
            self.unplant(at)
        with self.subTest(case="S5, a removal of .git/HEAD"):
            self.plant(at, removes=[os.path.join(at, ".git", "HEAD")])
            self.refused_whole(os.path.join(at, ".git", "HEAD"))
            self.unplant(at)
        gates = os.path.join(self.home, ".claude", "edit-gates")
        put(gates, b"# the owner's list\n~/.claude/CLAUDE.md\n")
        with self.subTest(case="S3, the owner's list as a removal"):
            self.plant(at, removes=[gates])
            self.refused_whole(gates)
            self.unplant(at)
        with self.subTest(case="S3, the owner's list as a target"):
            planted = os.path.join(self.home, ".claude", PREFIX + "planted")
            self.plant(at, files=[(gates, planted, b"# head\n")])
            self.refused_whole(gates)
            self.unplant(at, planted)
        with self.subTest(case="S4, the checkout's block and list"):
            listed = os.path.join(at, ".claude", "edit-gates")
            self.assertTrue(os.path.isfile(listed))
            a, b = os.path.join(at, PREFIX + "a"), os.path.join(at, ".claude", PREFIX + "b")
            self.plant(at, files=[
                (os.path.join(at, "CLAUDE.md"), a,
                 b"# CLAUDE.md\nHand lines the journal's author chose.\n"),
                (listed, b, b"# an empty list\n")])
            self.refused_whole(listed)
            self.unplant(at, a, b)
        with self.subTest(case="T1, a stopped accept's journal copied with its folder"):
            self.stopped(["accept", "9", "10", "--source", "s"], k=2)
            with open(os.path.join(at, JOURNAL), encoding="utf-8") as handle:
                first = json.load(handle)["files"][0]["target"]
            copy = os.path.join(self.tmp, "y")
            shutil.copytree(at, copy, symlinks=True)
            os.chdir(copy)
            self.refused_whole(first)

    def test_r1_other_paths(self):
        at = self.ledger("x")
        with self.subTest(case="an ADR file as a removal"):
            adr = self.placed(3)
            self.assertIsNotNone(adr)
            self.plant(at, removes=[adr])
            self.refused_whole(adr)
            self.unplant(at)
        archive = os.path.join(self.decisions, "archive")
        for name in ("edit-gates", "Edit-Gates", "EDIT-GATES"):
            with self.subTest(case="a list in the archive", name=name):
                target = os.path.join(archive, name)
                self.plant(at, files=[(target, os.path.join(archive, PREFIX + "t"),
                                       b"# a list\n")])
                self.refused_whole(target)
                self.unplant(at)
                shutil.rmtree(archive)
        with self.subTest(case="--into naming a list"):
            listed = os.path.join(at, ".claude", "edit-gates")
            b = os.path.join(at, ".claude", PREFIX + "b")
            self.plant(at, files=[(listed, b, b"# an empty list\n")])
            before = everything(self.tmp, self.home)
            code, out, err = self.run_cli("render", "--repair", "--into", listed)
            self.assertEqual(code, 2, out + err)
            self.assertIn(listed, flat(out + err))
            self.assertIn("nothing written", out + err)
            self.assertEqual(everything(self.tmp, self.home), before)
            self.unplant(at, b)
        with self.subTest(case="an allowed name reached through a linked folder"):
            link = os.path.join(self.tmp, "link")
            os.symlink(self.decisions, link)
            target, temp = os.path.join(link, "log.jsonl"), os.path.join(link, PREFIX + "t")
            self.plant(at, files=[(target, temp, read_bytes(target) + b"\n")])
            # R5's own words for a link, found in R1's pass before any file is read
            self.refused_whole(target, fault="has a symbolic link in its parent path")
            self.unplant(at, temp)

    # R1's other side, with R2's asking: every write of the ledger, stopped at its second
    # `os.replace`, completes; a gated one asks the terminal once, a draft or a question never

    def completes(self, argv, gated=True, run=None, repair=()):
        """Stop `argv` at its second `os.replace`, then `render --repair`: each target holds
        the bytes the stopped run journaled, as an uninterrupted run writes them, each
        removal is gone, no temp file and no journal is left."""
        run = run or self.run_cli
        repo = os.getcwd()
        patch, _calls = stopping("replace", 2)
        with patch:
            with self.assertRaises(Stop):
                run(*argv)
        with open(os.path.join(repo, JOURNAL), encoding="utf-8") as handle:
            found = json.load(handle)
        self.assertTrue(found["files"])
        opened = self.opened

        def never():
            raise AssertionError("the terminal was opened for %s" % argv[0])
        with mock.patch.dict(batchaccept.HOST, {} if gated else {"tty": never}):
            out = self.ok("render", "--repair", *repair)
        self.assertIn("render --repair: completed", out)
        for entry in found["files"]:
            self.assertEqual(sha(read_bytes(entry["target"])), entry["sha256"], entry)
        for entry in found["removes"]:
            self.assertFalse(os.path.exists(entry["path"]), entry)
        self.assertFalse(os.path.exists(os.path.join(repo, JOURNAL)))
        self.assertEqual(temps_in(os.path.dirname(repo)), [])
        self.assertEqual(self.opened - opened, 1 if gated else 0)
        if gated:
            self.assertEqual(self.terminals[-1].reads, 1)
            self.assertIn(b"render --repair", self.terminals[-1].written)
        return found

    def test_r1_every_write_of_the_ledger_completes(self):
        repo = self.ledger(os.path.join("tree", "suite"))
        with self.subTest(verb="new"):
            self.completes(["new"] + test_new.PARTS, gated=False)
        with self.subTest(verb="answer, a first-option pick"):
            self.draft(11, PROSE_ADR10.replace("adr: 10", "adr: 11").replace("# ADR 10:",
                                                                               "# ADR 11:"))
            self.completes(["answer", "11", "--pick", "Pin", "--source", "s"])
            self.assertFalse(os.path.exists(os.path.join(self.decisions, "proposed",
                                                         "0011-draft.md")))
        with self.subTest(verb="propose"):
            self.completes(PROPOSE, gated=False)
        with self.subTest(verb="reject"):
            self.completes(["reject", "12", "--reason", "r"])
        with self.subTest(verb="propose --renumber"):
            self.completes(["propose", "--renumber", "10"], gated=False)
        with self.subTest(verb="prefer"):
            self.completes(PREFER)
        with self.subTest(verb="the batch accept"):
            with mock.patch.object(batchaccept, "authorizer", return_value=Yes()):
                self.completes(["accept", "DECISIONS.md:9"], run=self.main)
        with self.subTest(verb="accept"):
            self.draft(20, TREE_ADR)
            self.completes(["accept", "20", "--source", "s"])
        with self.subTest(verb="render --scope tree"):
            found = self.completes(["render", "--scope", "tree"])
            self.assertEqual([os.path.dirname(e["target"]) for e in found["files"]],
                             [os.path.dirname(repo)])
        with self.subTest(verb="render --into"):
            notes = os.path.join(repo, "notes.md")
            self.write(notes, "# Notes\n\n" + EMPTY_BLOCK)
            patch, _calls = stopping("replace", 2)
            with patch:
                with self.assertRaises(Stop):
                    self.run_cli("render", "--into", "notes.md")
            self.refused_whole(notes)
            self.unplant(repo, *temps_in(repo))
            self.completes(["render", "--into", "notes.md"], repair=("--into", "notes.md"))
        with self.subTest(verb="render, four files"):
            for name in ("DECISIONS.md", "PREFERENCES.md"):
                path = os.path.join(repo, name)
                put(path, read_bytes(path) + b"\n")
            claude = os.path.join(repo, "CLAUDE.md")
            text = self.read(claude)
            start, end = text.index(render.BEGIN), text.index(render.END) + len(render.END)
            self.write(claude, text[:start] + render.BEGIN + "\n" + render.END + text[end:])
            self.write(os.path.join(repo, "AGENTS.md"), "# Agents\n\n" + EMPTY_BLOCK)
            found = self.completes(["render"])
            self.assertEqual({os.path.basename(e["target"]) for e in found["files"]},
                             {"DECISIONS.md", "CLAUDE.md", "AGENTS.md", "PREFERENCES.md"})
        self.ok("render", "--check")

    # R2, on S4 without the list: the checkout's CLAUDE.md from `.decisions-a`

    def test_r2_the_terminal_on_s4_without_the_list(self):
        at = self.ledger("x")
        claude = os.path.join(at, "CLAUDE.md")
        want = b"A hand line the person keeps.\n" + read_bytes(claude)
        journal = self.plant(at, files=[(claude, os.path.join(at, PREFIX + "a"), want)])
        digest = sha(read_bytes(journal))
        for case, host, said in (
                ("an agent's variable", {"env": {"CLAUDECODE": "1"}}, "CLAUDECODE"),
                ("an agent ancestor", {"ancestors": ["zsh", "claude", "login"]}, "`claude`"),
                ("no terminal", {"answer": None}, "no terminal"),
                ("end of input", {"answer": lambda written: b""}, "end of input"),
                ("a wrong code", {"answer": lambda written: b"AAAAAA\n"}, "not the code")):
            with self.subTest(case=case):
                self.person(**host)
                before = everything(self.tmp, self.home)
                code, out, err = self.run_cli("render", "--repair")
                self.assertEqual(code, 2, out + err)
                self.assertIn(said, flat(out + err))
                self.assertIn("terminal", out + err)
                self.assertIn("nothing written", out + err)
                self.assertEqual(everything(self.tmp, self.home), before)
        self.person()
        opened = self.opened
        code, out, err = self.run_cli("render", "--repair")
        self.assertEqual(code, 0, out + err)
        self.assertTrue(read_bytes(claude).startswith(b"A hand line the person keeps.\n"))
        self.assertFalse(os.path.exists(journal))
        self.assertEqual(self.opened - opened, 1)
        term = self.terminals[-1]
        self.assertEqual(term.reads, 1)
        shown = term.written.decode("utf-8")
        self.assertIn("render --repair", shown)
        self.assertIn("CLAUDE.md", shown)
        self.assertIn(digest[:batchaccept.SHOWN], shown)
        self.assertNotIn(term.code(), out + err)
        self.assertNotIn("type the code", out + err)

    # R3: `render --check` and `render --lint` read a journal as the repair would

    def test_r3_check_and_lint(self):
        at = self.ledger("x")
        notes = os.path.join(self.tmp, "outside", "notes.txt")
        planted = os.path.join(self.tmp, "outside", PREFIX + "planted")
        put(notes, b"the person's notes\n")
        self.plant(at, files=[(notes, planted, b"x\n")])
        refused = ("%s: a stopped write whose journal render --repair refuses: %s is not a file "
                   "a write of DECISIONS.md makes; read it and remove it by hand"
                   % (JOURNAL, notes))
        for flag in ("--check", "--lint"):
            with self.subTest(journal="S1", flag=flag):
                code, out, err = self.run_cli("render", flag)
                self.assertEqual(code, 1, out + err)
                self.assertIn(refused, out.splitlines())
        self.unplant(at, planted)
        self.stopped(["accept", "9", "10", "--source", "s"], k=2)
        with open(os.path.join(at, JOURNAL), encoding="utf-8") as handle:
            count = len(json.load(handle)["files"])
        asks = ("%s: a stopped write of %d files; %s completes it at a terminal of your own"
                % (JOURNAL, count, REPAIR))
        for flag in ("--check", "--lint"):
            with self.subTest(journal="a stopped accept", flag=flag):
                code, out, err = self.run_cli("render", flag)
                self.assertEqual(code, 1, out + err)
                self.assertIn(asks, out.splitlines())

    # R7 (review 1, B1): a draft or OPEN-QUESTIONS.md, which R2 does not gate by its name,
    # asks wherever a list that can reach it may name it

    def gate(self, folder, *lines, data=None):
        """`folder`'s `.claude/edit-gates` with each of `lines` added, or holding `data`."""
        path = os.path.join(folder, ".claude", "edit-gates")
        old = read_bytes(path) if os.path.exists(path) else b""
        put(path, data if data is not None else
            old + "".join(line + "\n" for line in lines).encode("utf-8"))
        return path

    def asks_once(self, at, target):
        """A journal replacing `target` from a planted temp file asks the terminal once, and
        a wrong code leaves every file of the checkout and the home as it was, the journal
        and the temp file included."""
        temp = os.path.join(os.path.dirname(target), PREFIX + "a")
        self.plant(at, files=[(target, temp, b"# Bytes the journal's author chose\n")])
        self.person(answer=lambda written: b"AAAAAA\n")
        before = everything(at, self.home)
        opened = self.opened
        code, out, err = self.run_cli("render", "--repair")
        self.assertEqual(code, 2, out + err)
        self.assertIn("not the code", flat(out + err))
        self.assertEqual(self.opened - opened, 1)
        self.assertEqual(self.terminals[-1].reads, 1)
        self.assertIn(os.path.basename(target).encode("utf-8"), self.terminals[-1].written)
        self.assertEqual(everything(at, self.home), before)

    def draft_of(self, at, name="0031-n.md"):
        return os.path.join(at, "decisions", "proposed", name)

    def unlisted(self, at):
        """After one of R7's cases: the checkout's list as the copy held it, no user's list,
        no journal and no temp file."""
        self.unplant(at, *temps_in(at))
        mine = os.path.join(at, ".claude", "edit-gates")
        if self._kept is None:
            self.unplant(at, mine)
        else:
            put(mine, self._kept)
        self.unplant(at, os.path.join(self.home, ".claude", "edit-gates"))

    def test_r7_the_checkouts_and_the_users_lists(self):
        at = self.ledger("x")
        mine = os.path.join(at, ".claude", "edit-gates")
        self._kept = read_bytes(mine) if os.path.exists(mine) else None
        questions, draft = os.path.join(at, "OPEN-QUESTIONS.md"), self.draft_of(at)
        nfc = self.draft_of(at, unicodedata.normalize("NFC", "0031-café.md"))
        for case, folder, lines, data, target in (
                ("the checkout's list names the questions in the other case", at,
                 ("open-questions.md",), None, questions),
                ("the checkout's list names a draft in the other case", at,
                 ("Decisions/Proposed/*",), None, draft),
                ("the user's list names the questions by its absolute path", self.home,
                 (questions,), None, questions),
                ("a line in NFD names a draft in NFC", at,
                 (unicodedata.normalize("NFD", "decisions/proposed/0031-café.md"),), None,
                 nfc),
                ("a brace line names a draft", at, ("decisions/proposed/{0031-n,x}.md",), None,
                 draft),
                ("a list past the cap", at, (),
                 b"# a line the reader never reads\n" * 2100, draft)):    # 67,200 B
            with self.subTest(case=case):
                self.gate(folder, *lines, data=data)
                try:
                    self.asks_once(at, target)
                finally:
                    self.unlisted(at)

    def test_r7_folder_lists_above_the_checkout(self):
        at = self.ledger(os.path.join("p", "q", "x"))
        with self.subTest(case="a folder list two folders above names a draft"):
            path = self.gate(os.path.join(self.tmp, "p"), "q/x/decisions/proposed/0031-n.md")
            self.asks_once(at, self.draft_of(at))
            self.unplant(at, path, *temps_in(at))
        with self.subTest(case="a folder list of mode 0"):
            path = self.gate(os.path.join(self.tmp, "p", "q"), "nothing/here.md")
            os.chmod(path, 0)
            self.addCleanup(os.chmod, path, 0o600)
            self.asks_once(at, self.draft_of(at))

    def test_r7_a_worktree_draft_by_its_members_spelling(self):
        at = self.ledger(os.path.join("m", ".claude", "worktrees", "n"))
        self.gate(self.tmp, "m/decisions/proposed/0031-n.md")
        self.asks_once(at, self.draft_of(at))

    # R7's fourth list (hq, at build 2): `refs/heads/main:.claude/edit-gates` of each checkout
    # whose top is above the path, a list of that top's folder

    def main_list(self, at, data):
        """`refs/heads/main` of the checkout `at` one commit whose tree holds only
        `.claude/edit-gates` with `data`, and the checkout on an unborn branch `work`."""
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t")

        def git(*argv, given=b""):
            return subprocess.run(["git", "-C", at] + list(argv), input=given, env=env,
                                  check=True, capture_output=True).stdout.decode().strip()
        blob = git("hash-object", "-w", "--stdin", given=data)
        lists = git("mktree", given=("100644 blob %s\tedit-gates\n" % blob).encode())
        root = git("mktree", given=("040000 tree %s\t.claude\n" % lists).encode())
        git("update-ref", "refs/heads/main", git("commit-tree", root, "-m", "main's list"))
        git("symbolic-ref", "HEAD", "refs/heads/work")

    def test_r7_mains_committed_list(self):
        at = self.ledger("x")
        self.gate(at, data=STRUCTURAL_LIST)
        questions, draft = os.path.join(at, "OPEN-QUESTIONS.md"), self.draft_of(at)
        for case, data, target in (
                ("main's list also names the questions",
                 STRUCTURAL_LIST + b"OPEN-QUESTIONS.md\n", questions),
                ("main's list also names a draft by a glob",
                 STRUCTURAL_LIST + b"decisions/proposed/*.md\n", draft),
                ("main's list past the cap",
                 b"# a line the reader never reads\n" * 2100, draft)):     # 67,200 B
            with self.subTest(case=case):
                self.main_list(at, data)
                try:
                    self.asks_once(at, target)
                finally:
                    self.unplant(at, *temps_in(at))

    def test_r7_lists_of_the_structural_set_ask_nothing(self):
        at = self.ledger("x")
        self.gate(at, data=STRUCTURAL_LIST)
        self.gate(self.home, "~/.claude/CLAUDE.md", "~/notes/*.md")
        with self.subTest(case="the checkout's and the user's lists"):
            self.completes(PROPOSE, gated=False)
        with self.subTest(case="main's list too"):
            self.main_list(at, STRUCTURAL_LIST)
            self.completes(PROPOSE, gated=False)

    def test_r7_a_ledger_in_no_repository_asks_nothing(self):
        at = self.ledger("x")
        shutil.rmtree(os.path.join(at, ".git"))
        by_name = ("--ledger", "DECISIONS.md")      # outside a work tree the ledger is named
        self.completes(list(by_name) + PROPOSE, gated=False, repair=by_name)
