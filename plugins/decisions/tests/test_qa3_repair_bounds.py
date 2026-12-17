"""Row qa3-decisions-recovery-2: `render --repair` acts only on the files a format-2 write of
its own ledger makes, never on an edit-gates list, and changes any file only on a
code typed at the person's own terminal.

The fixture is `test_qa3_recovery.Fixture` (hermetic: `HOME` a temp folder), a ledger with ADR
3 in force and drafts 9 and 10. Each journal a refusal case reads is built here from the cold
read's inputs (S1 to S5, T1), under the test's temp folder W and the test's `HOME`. The
terminal, the environment and the ancestors are `batchaccept.HOST`'s, replaced in each test,
so no test opens the real `/dev/tty` or runs `ps`. One class, and one ledger copy for several
cases, keep the file under 3 s. Rows R1 to R3, R8 (the owner's choice (a), which withdrew
R7) and R9 (a done entry is never renamed) are the row's."""

import copy
import io
import json
import os
import shutil
import subprocess
import unicodedata
from unittest import mock

import decisions
from decisions import batchaccept, recover, render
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
# R8: the ways a repair is refused, (case, `person`'s arguments, a phrase of the refusal)
WAYS = (("an agent's variable", {"env": {"CLAUDECODE": "1"}}, "CLAUDECODE"),
        ("an agent ancestor", {"ancestors": ["zsh", "claude", "login"]}, "`claude`"),
        ("no terminal", {"answer": None}, "no terminal"),
        ("end of input", {"answer": lambda written: b""}, "end of input"),
        ("a wrong code", {"answer": lambda written: b"AAAAAA\n"}, "not the code"))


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

    # R1's other side, with R8's asking: every write of the ledger, stopped at its second
    # `os.replace`, completes on the code shown, and asks the terminal once, a draft and a
    # question included

    def completes(self, argv, run=None, repair=(), agent=False):
        """Stop `argv` at its second `os.replace`, then `render --repair`: each target holds
        the bytes the stopped run journaled, as an uninterrupted run writes them, each
        removal is gone, no temp file and no journal is left, and the terminal was asked
        once (R8). With `agent`, a repair inside an agent's session is refused first, every
        file as it was."""
        run = run or self.run_cli
        repo = os.getcwd()
        patch, _calls = stopping("replace", 2)
        with patch:
            with self.assertRaises(Stop):
                run(*argv)
        with open(os.path.join(repo, JOURNAL), encoding="utf-8") as handle:
            found = json.load(handle)
        self.assertTrue(found["files"])
        if agent:
            self.refused_in_session(*repair)
        opened = self.opened
        out = self.ok("render", "--repair", *repair)
        self.assertIn("render --repair: completed", out)
        for entry in found["files"]:
            self.assertEqual(sha(read_bytes(entry["target"])), entry["sha256"], entry)
        for entry in found["removes"]:
            self.assertFalse(os.path.exists(entry["path"]), entry)
        self.assertFalse(os.path.exists(os.path.join(repo, JOURNAL)))
        self.assertEqual(temps_in(os.path.dirname(repo)), [])
        self.assertEqual(self.opened - opened, 1)
        self.assertEqual(self.terminals[-1].reads, 1)
        self.assertIn(b"render --repair", self.terminals[-1].written)
        return found

    def refused_in_session(self, *repair):
        """R8: `render --repair` inside an agent's session exits 2 naming the terminal, with
        every file of the checkout and the test's home as it was, the journal kept; no
        terminal is opened."""
        before = everything(os.getcwd(), self.home)
        opened = self.opened
        self.person(env={"CLAUDECODE": "1"})
        try:
            code, out, err = self.run_cli("render", "--repair", *repair)
        finally:
            self.person()
        self.assertEqual(code, 2, out + err)
        self.assertIn("CLAUDECODE", flat(out + err))
        self.assertIn("terminal", out + err)
        self.assertIn("nothing written", out + err)
        self.assertEqual(everything(os.getcwd(), self.home), before)
        self.assertEqual(self.opened, opened)

    def test_r1_every_write_of_the_ledger_completes(self):
        repo = self.ledger(os.path.join("tree", "suite"))
        with self.subTest(verb="new"):
            self.completes(["new"] + test_new.PARTS)
        with self.subTest(verb="answer, a first-option pick"):
            self.draft(11, PROSE_ADR10.replace("adr: 10", "adr: 11").replace("# ADR 10:",
                                                                               "# ADR 11:"))
            self.completes(["answer", "11", "--pick", "Pin", "--source", "s"])
            self.assertFalse(os.path.exists(os.path.join(self.decisions, "proposed",
                                                         "0011-draft.md")))
        with self.subTest(verb="propose"):
            self.completes(PROPOSE, agent=True)
        with self.subTest(verb="reject"):
            self.completes(["reject", "12", "--reason", "r"])
        with self.subTest(verb="propose --renumber"):
            self.completes(["propose", "--renumber", "10"])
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

    # R8 (the owner's choice (a)): every repair that would change a file asks at the
    # terminal, a draft and OPEN-QUESTIONS.md included; no list is read and no git runs

    def draft_of(self, at, name="0031-n.md"):
        return os.path.join(at, "decisions", "proposed", name)

    def refused_every_way(self, journal, names, ways=None):
        """R8: in an agent's session (its variable, a `claude` ancestor), with no terminal,
        at end of input and on a wrong code (or the first `ways` of these), `render --repair`
        exits 2 with every file as it was, the journal kept; then on the code shown it
        completes, the terminal asked once, its prompt naming each of `names` and the
        journal's sha256."""
        digest = sha(read_bytes(journal))
        for case, host, said in WAYS[:ways]:
            with self.subTest(case=case):
                self.person(**host)
                before = everything(self.tmp, self.home)
                code, out, err = self.run_cli("render", "--repair")
                self.assertEqual(code, 2, out + err)
                self.assertIn(said, flat(out + err))
                self.assertIn("terminal", out + err)
                self.assertIn("nothing written", out + err)
                self.assertEqual(everything(self.tmp, self.home), before)
                self.assertTrue(os.path.exists(journal))
        self.person()
        opened = self.opened
        code, out, err = self.run_cli("render", "--repair")
        self.assertEqual(code, 0, out + err)
        self.assertFalse(os.path.exists(journal))
        self.assertEqual(self.opened - opened, 1)
        term = self.terminals[-1]
        self.assertEqual(term.reads, 1)
        shown = term.written.decode("utf-8")
        self.assertIn("render --repair", shown)
        self.assertIn(digest[:batchaccept.SHOWN], shown)
        for name in names:
            self.assertIn(name, shown)
        self.assertNotIn(term.code(), out + err)
        return shown

    def test_r8_a_draft_alone_and_the_questions_alone(self):
        at = self.ledger("x")
        draft = self.draft_of(at)
        with self.subTest(journal="a draft alone"):
            journal = self.plant(at, files=[
                (draft, os.path.join(os.path.dirname(draft), PREFIX + "a"),
                 b"# ADR 31: N\n\nA draft the journal names.\n")])
            self.refused_every_way(journal, ["0031-n.md"])
            self.assertEqual(read_bytes(draft), b"# ADR 31: N\n\nA draft the journal names.\n")
        questions = os.path.join(at, "OPEN-QUESTIONS.md")
        with self.subTest(journal="OPEN-QUESTIONS.md alone"):
            want = b"# Decisions for the owner\n\nA line the journal names.\n"
            journal = self.plant(at, files=[(questions, os.path.join(at, PREFIX + "q"), want)])
            self.refused_every_way(journal, ["OPEN-QUESTIONS.md"])
            self.assertEqual(read_bytes(questions), want)
        with self.subTest(journal="a draft's removal alone"):
            gone = self.draft_of(at, "0010-draft.md")
            journal = self.plant(at, removes=[gone])
            self.refused_every_way(journal, ["0010-draft.md"], ways=1)
            self.assertFalse(os.path.exists(gone))

    def test_r8_an_entry_already_done_asks_nothing(self):
        """R8, and on the same ledger copy R9's cases (R10, for R5's bound): an entry done
        asks nothing, and one whose temp file is still there is never renamed."""
        at = self.ledger("x")
        claude, draft = os.path.join(at, "CLAUDE.md"), self.draft_of(at)
        with self.subTest(journal="one entry done, a draft to change"):
            journal = self.plant(at, files=[
                (claude, os.path.join(at, PREFIX + "c"), read_bytes(claude)),
                (draft, os.path.join(os.path.dirname(draft), PREFIX + "a"), b"# A draft\n")])
            os.remove(os.path.join(at, PREFIX + "c"))
            shown = self.refused_every_way(journal, ["0031-n.md"], ways=1)
            self.assertNotIn("CLAUDE.md", shown)
        with self.subTest(journal="every entry done"):
            gone = self.draft_of(at, "0009-draft.md")
            journal = self.plant(at, files=[
                (claude, os.path.join(at, PREFIX + "c"), read_bytes(claude)),
                (draft, os.path.join(os.path.dirname(draft), PREFIX + "a"), read_bytes(draft))],
                removes=[gone])
            for path in (os.path.join(at, PREFIX + "c"),
                         os.path.join(os.path.dirname(draft), PREFIX + "a"), gone):
                os.remove(path)

            def never():
                raise AssertionError("the terminal was opened for a journal all done")
            self.person(env={"CLAUDECODE": "1"})
            with mock.patch.dict(batchaccept.HOST, {"tty": never}):
                code, out, err = self.run_cli("render", "--repair")
            self.assertEqual(code, 0, out + err)
            self.assertIn("render --repair: removed %s" % JOURNAL, out)
            self.assertFalse(os.path.exists(journal))
        # R9: an entry done whose temp file is still there is not renamed onto its target
        with self.subTest(journal="every entry done, each temp file still there"):
            claude_temp = os.path.join(at, PREFIX + "c")
            draft_temp = os.path.join(os.path.dirname(draft), PREFIX + "a")
            journal = self.plant(at, files=[(claude, claude_temp, read_bytes(claude)),
                                            (draft, draft_temp, read_bytes(draft))])
            kept = {path: (os.stat(path).st_ino, read_bytes(path)) for path in (claude, draft)}

            def never():
                raise AssertionError("the terminal was opened for a journal all done")
            self.person(env={"CLAUDECODE": "1"})
            with mock.patch.dict(batchaccept.HOST, {"tty": never}):
                code, out, err = self.run_cli("render", "--repair")
            self.assertEqual(code, 0, out + err)
            self.assertNotIn("completed", out)
            self.assertFalse(os.path.exists(journal))
            self.assertFalse(os.path.lexists(claude_temp))
            self.assertFalse(os.path.lexists(draft_temp))
            self.assertEqual({path: (os.stat(path).st_ino, read_bytes(path))
                              for path in kept}, kept)
        with self.subTest(journal="one entry done, its temp file still there, a draft to change"):
            ino = os.stat(claude).st_ino
            journal = self.plant(at, files=[
                (claude, claude_temp, read_bytes(claude)),
                (draft, draft_temp, b"# Another draft\n")])
            shown = self.refused_every_way(journal, ["0031-n.md"], ways=1)
            self.assertNotIn("CLAUDE.md", shown)
            self.assertEqual(os.stat(claude).st_ino, ino)
            self.assertFalse(os.path.lexists(claude_temp))
            self.assertEqual(read_bytes(draft), b"# Another draft\n")
        # Review 3's B1 (`p1`), on this ledger copy (R10, for R5's bound): inside an agent's
        # session, with no terminal, one entry naming the file's own bytes and a temp file
        # hard-linked to a file outside the checkout. `render --check` names no terminal
        # (N3 of review 3); the repair asks nothing, exits 0, removes the temp name alone,
        # and leaves the file and the outside file as they were.
        with self.subTest(journal="p1: a done entry's temp hard-linked outside the checkout"):
            data = read_bytes(claude)
            free = os.path.join(self.tmp, "outside", "free.txt")
            put(free, data)
            os.chmod(free, 0o666)
            temp = os.path.join(at, PREFIX + "h")
            journal = self.plant(at, files=[(claude, temp, data)])
            os.remove(temp)
            os.link(free, temp)
            before, outside = os.stat(claude), os.stat(free)

            def never():
                raise AssertionError("the terminal was opened for an entry already done")
            self.person(env={"CLAUDECODE": "1"}, answer=None)
            with mock.patch.dict(batchaccept.HOST, {"tty": never}):
                code, out, err = self.run_cli("render", "--check")
                self.assertEqual(code, 1, out + err)
                self.assertIn("%s: a stopped write of 1 file; %s completes it"
                              % (JOURNAL, REPAIR), out.splitlines())
                code, out, err = self.run_cli("render", "--repair")
            self.assertEqual(code, 0, out + err)
            self.assertNotIn("completed", out)
            self.assertFalse(os.path.exists(journal))
            self.assertFalse(os.path.lexists(temp))
            after = os.stat(claude)
            self.assertEqual((after.st_ino, after.st_mode, after.st_nlink),
                             (before.st_ino, before.st_mode, 1))
            self.assertEqual(read_bytes(claude), data)
            now = os.stat(free)
            self.assertEqual((now.st_ino, now.st_mode, now.st_nlink),
                             (outside.st_ino, outside.st_mode, 1))
            self.assertEqual(read_bytes(free), data)
            put(free, b"PLANTED BY AN UNGATED WRITE\n")
            self.assertEqual(read_bytes(claude), data)
        # Review 3's B1 (`p3`'s done-and-pending journal): one entry done on DECISIONS.md
        # (its temp file there, mode 0666) and one pending. Refused inside an agent's
        # session; at a terminal the prompt names the pending file alone, and after the code
        # DECISIONS.md's inode and mode are unchanged and its temp file is gone.
        with self.subTest(journal="p3: one entry done on DECISIONS.md, one pending"):
            ledger = os.path.join(at, "DECISIONS.md")
            done_temp, pending_temp = (os.path.join(at, PREFIX + "1"),
                                       os.path.join(at, PREFIX + "2"))
            new = read_bytes(claude) + b"\npending\n"
            journal = self.plant(at, files=[(ledger, done_temp, read_bytes(ledger)),
                                            (claude, pending_temp, new)])
            os.chmod(done_temp, 0o666)
            before, data = os.stat(ledger), read_bytes(ledger)
            shown = self.refused_every_way(journal, ["CLAUDE.md"], ways=1)
            self.assertNotIn("DECISIONS.md", shown)
            after = os.stat(ledger)
            self.assertEqual((after.st_ino, after.st_mode), (before.st_ino, before.st_mode))
            self.assertEqual(read_bytes(ledger), data)
            self.assertFalse(os.path.lexists(done_temp))
            self.assertEqual(read_bytes(claude), new)
        # Review 4's N3: a target whose temp file is there and that cannot be read as a
        # regular file (unreadable; a link, as one swapped in after R1's check) is counted
        # as pending, so `render --check` keeps the terminal tail
        asks = ("%s: a stopped write of 1 file; %s completes it at a terminal of your own"
                % (JOURNAL, REPAIR))
        temp = os.path.join(at, PREFIX + "u")

        def never():
            raise AssertionError("render --check opened the terminal")
        with self.subTest(journal="a target unreadable, its temp file there"):
            self.plant(at, files=[(claude, temp, read_bytes(claude))])
            os.chmod(claude, 0)
            try:
                with mock.patch.dict(batchaccept.HOST, {"tty": never}):
                    code, out, err = self.run_cli("render", "--check")
            finally:
                os.chmod(claude, 0o644)
            self.assertEqual(code, 1, out + err)
            self.assertIn(asks, out.splitlines())
            self.unplant(at, temp)
        with self.subTest(journal="a target a link after R1's check, its temp file there"):
            data = read_bytes(claude)
            self.plant(at, files=[(claude, temp, data)])
            moved = os.path.join(self.tmp, "outside", "held.md")
            put(moved, data)
            os.rename(claude, claude + ".kept")
            os.symlink(moved, claude)
            try:
                with mock.patch.object(recover.Bounds, "screen", lambda *args: {}), \
                        mock.patch.dict(batchaccept.HOST, {"tty": never}):
                    code, out, err = self.run_cli("render", "--check")
            finally:
                os.remove(claude)
                os.rename(claude + ".kept", claude)
            self.assertIn(asks, out.splitlines())
            self.unplant(at, temp)

    def test_r8_check_and_lint_read_each_with_no_terminal(self):
        at = self.ledger("x")
        draft, questions = self.draft_of(at), os.path.join(at, "OPEN-QUESTIONS.md")
        asks = ("%s: a stopped write of 1 file; %s completes it at a terminal of your own"
                % (JOURNAL, REPAIR))

        def never():
            raise AssertionError("render --check opened the terminal")
        for case, target in (("a draft alone", draft), ("OPEN-QUESTIONS.md alone", questions)):
            temp = os.path.join(os.path.dirname(target), PREFIX + "a")
            self.plant(at, files=[(target, temp, b"# Bytes the journal's author chose\n")])
            for flag in ("--check", "--lint"):
                with self.subTest(journal=case, flag=flag):
                    before = everything(self.tmp, self.home)
                    with mock.patch.dict(batchaccept.HOST, {"tty": never}):
                        code, out, err = self.run_cli("render", flag)
                    self.assertEqual(code, 1, out + err)
                    self.assertIn(asks, out.splitlines())
                    self.assertEqual(everything(self.tmp, self.home), before)
            self.unplant(at, temp)

    # The reproductions of review 2 (of builds 2 and 3, R7), kept where they still apply:
    # each is now refused inside an agent's session, whatever a list or `main` holds

    def gate(self, folder, *lines, data=None):
        """`folder`'s `.claude/edit-gates` with each of `lines` added, or holding `data`."""
        path = os.path.join(folder, ".claude", "edit-gates")
        old = read_bytes(path) if os.path.exists(path) else b""
        put(path, data if data is not None else
            old + "".join(line + "\n" for line in lines).encode("utf-8"))
        return path

    def main_commit(self, at, *entries, branch="work"):
        """`refs/heads/main` of the checkout `at` one commit whose tree holds each
        `(mode, path, data)` of `entries`, and the checkout on `branch` (unborn unless it is
        main); one git process."""
        stream = b"commit refs/heads/main\ncommitter t <t> 0 +0000\ndata 1\nm\n"
        for mode, path, data in entries:
            stream += b"M %s inline %s\ndata %d\n%s\n" % (mode, path, len(data), data)
        subprocess.run(["git", "-C", at, "fast-import", "--quiet", "--force"], input=stream,
                       check=True, capture_output=True)
        put(os.path.join(at, ".git", "HEAD"), b"ref: refs/heads/%s\n" % branch.encode("ascii"))

    def test_r8_b1_a_stopped_write_asks_wherever_the_list_is(self):
        """Review 2's B1 (C2) and its other side (D2), and a ledger in no repository: a
        stopped `propose`, `propose --renumber` or `new` is refused inside an agent's
        session and completes on the code shown. The list `init` wrote with `main` unborn
        is `test_r1_every_write_of_the_ledger_completes`'s arrangement."""
        at = self.ledger("b1")
        listed = os.path.join(at, ".claude", "edit-gates")
        self.gate(at, data=STRUCTURAL_LIST)
        self.main_commit(at, (b"100644", b"README", b"r\n"), branch="main")
        renumber = ["propose", "--renumber", "10"]
        for case in ("the list on disk, main without it", "no list, main without it",
                     "a ledger in no repository"):
            repair, verbs = (), (PROPOSE, ["new"] + test_new.PARTS)
            if case == "the list on disk, main without it":
                verbs += (renumber,)
            elif case == "no list, main without it":
                os.remove(listed)
            else:
                shutil.rmtree(os.path.join(at, ".git"))
                repair = ("--ledger", "DECISIONS.md")   # outside a work tree it is named
            for argv in verbs:
                with self.subTest(case=case, verb=" ".join(argv[:2])):
                    self.completes(list(repair) + list(argv), repair=repair, agent=True)

    def test_r8_b2_b3_lines_and_mains_list_ask_alike(self):
        """Review 2's B2 (a trailing `/**`, an NFD name, a `[z-a]` line) and B3 (main's list
        a symbolic link): the file is no longer changed unasked, nor does a line raise."""
        at = self.ledger("x")
        questions = os.path.join(at, "OPEN-QUESTIONS.md")
        nfd = self.draft_of(at, unicodedata.normalize("NFD", "0031-café.md"))
        kept = read_bytes(os.path.join(at, ".claude", "edit-gates"))
        for case, lines, target in (
                ("c13, a trailing /**", ("OPEN-QUESTIONS.md/**",), questions),
                ("c20, a name in NFD", ("decisions/proposed/0031-caf??.md",), nfd),
                ("c33, a reversed range", ("[z-a]",), questions),
                ("m07, main's list a symbolic link", (), questions)):
            with self.subTest(case=case):
                self.gate(at, data=kept)
                self.gate(at, *lines)
                if case.startswith("m07"):
                    self.main_commit(at, (b"120000", b".claude/edit-gates", b"x"))
                temp = os.path.join(os.path.dirname(target), PREFIX + "a")
                self.plant(at, files=[(target, temp, b"# Bytes the journal's author chose\n")])
                self.refused_in_session()
                self.unplant(at, temp)

    def test_r8_b4_a_partial_clone_runs_no_command(self):
        """Review 2's B4: in a partial clone whose `main` list blob is gone, with
        `remote.origin.uploadpack` a script that marks each run, a repair asks and starts
        no command the repository names."""
        at = self.ledger("x")
        blob = subprocess.run(["git", "-C", at, "hash-object", "-w", "--stdin"],
                              input=STRUCTURAL_LIST + b"OPEN-QUESTIONS.md\n", check=True,
                              capture_output=True).stdout.strip()
        stream = (b"commit refs/heads/main\ncommitter t <t> 0 +0000\ndata 1\nm\n"
                  b"M 100644 %s .claude/edit-gates\n\n" % blob)
        subprocess.run(["git", "-C", at, "fast-import", "--quiet", "--force"], input=stream,
                       check=True, capture_output=True)
        put(os.path.join(at, ".git", "HEAD"), b"ref: refs/heads/work\n")
        name = blob.decode("ascii")
        os.remove(os.path.join(at, ".git", "objects", name[:2], name[2:]))
        marker, script = os.path.join(self.tmp, "marker"), os.path.join(self.tmp, "mark.sh")
        put(script, b'#!/bin/sh\necho "$@" >> "%s"\nexit 1\n' % marker.encode("utf-8"))
        os.chmod(script, 0o700)
        with open(os.path.join(at, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write("[core]\n\trepositoryformatversion = 1\n"
                         "[extensions]\n\tpartialClone = origin\n"
                         "[remote \"origin\"]\n\turl = %s\n\tpromisor = true\n"
                         "\tuploadpack = %s\n" % (os.path.join(self.tmp, "remote.git"), script))
        questions = os.path.join(at, "OPEN-QUESTIONS.md")
        temp = os.path.join(at, PREFIX + "a")
        self.plant(at, files=[(questions, temp, b"# Bytes the journal's author chose\n")])
        self.person(answer=lambda written: b"AAAAAA\n")
        opened = self.opened
        code, out, err = self.run_cli("render", "--repair")
        self.assertEqual(code, 2, out + err)
        self.assertIn("not the code", flat(out + err))
        self.assertEqual(self.opened - opened, 1)
        self.assertFalse(os.path.exists(marker), read_bytes(marker)
                         if os.path.exists(marker) else None)
