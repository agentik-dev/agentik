"""Row dc2-batch-accept-fold: one `accept LEDGER:N[,N...]...` previews the drafts of several
format-2 ledgers and writes them all, on one code typed at the terminal device, or none.

The fixture is d48's: temp git repos made by `git init` and `init --format 2`, the made-up
print daemon `spoold`'s drafts in prose. The terminal, the environment and the ancestors are
`batchaccept.HOST`'s, each replaced here, so no test opens the real `/dev/tty` or reads this
process's ancestors. Rows R1 to R6 are the row's."""

import hashlib
import io
import os
import re
import shutil
import subprocess
from pathlib import Path
from unittest import mock

import decisions
from decisions import batchaccept, common
from decisions.common import Refusal
from tests.test_d45_format_guard import snapshot
from tests.test_d48_format2_writes import ADR3, PROSE_ADR3, PROSE_ADR5, PROSE_ADR10, Base

DIGEST = re.compile(r"^batch: sha256 ([0-9a-f]{64})$", re.M)
PERSON = ["zsh", "login"]


class FakeTerminal:
    """`/dev/tty` as a test holds it: what the tool writes is kept; `answer(written)` gives
    the bytes of the one line read back."""

    def __init__(self, answer):
        self.answer, self.written, self.reads = answer, b"", 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def write(self, data):
        self.written += data
        return len(data)

    def readline(self, cap=-1):
        self.reads += 1
        return self.answer(self.written)

    def code(self):
        found = re.search(rb"type the code ([A-Z0-9]{6}) ", self.written)
        return found.group(1).decode("ascii") if found else None


def typed(written):
    """The person types the code the prompt shows."""
    return re.search(rb"type the code ([A-Z0-9]{6}) ", written).group(1) + b"\n"


def no_terminal():
    raise OSError(6, "Device not configured")


class Batch(Base):

    def setUp(self):
        super().setUp()
        self.terminal = None
        self.host(env={}, ancestors=PERSON, answer=None)

    def host(self, env, ancestors, answer):
        """HOST for this test: `env` the environment, `ancestors` the names `ps` gives, and a
        terminal answering `answer(written)`, or none where `answer` is None."""
        if answer is not None:
            self.terminal = FakeTerminal(answer)
        tty = (lambda: self.terminal) if answer is not None else no_terminal
        names = ancestors if callable(ancestors) else (lambda: list(ancestors))
        patch = mock.patch.dict(batchaccept.HOST, {"env": lambda: dict(env),
                                                   "ancestors": names, "tty": tty})
        patch.start()
        self.addCleanup(patch.stop)

    def run_cli(self, *argv, no_input=False):
        """d48's harness, but the global `--no-input` only where a test asks for it (R10):
        under it the batch never reads the terminal."""
        out, err = io.StringIO(), io.StringIO()
        code = decisions.main((["--no-input"] if no_input else []) + list(argv), out=out,
                              err=err)
        return code, out.getvalue(), err.getvalue()

    def two(self, north=None, south=None):
        """Two ledgers below the temp folder, the cwd left there, outside either repo."""
        self.north = self.repo("north", drafts=north or {3: PROSE_ADR3, 5: PROSE_ADR5})
        self.south = self.repo("south", drafts=south or {10: PROSE_ADR10})
        os.chdir(self.tmp)
        return ["north/DECISIONS.md:3,5", "south/DECISIONS.md:10"]

    def everything(self):
        return snapshot(self.tmp)

    def refused_all(self, *argv, no_input=False):
        before = self.everything()
        code, out, err = self.run_cli(*argv, no_input=no_input)
        self.assertEqual(code, 2, out + err)
        self.assertEqual(self.everything(), before)
        return out, " ".join(err.split())

    def placed_in(self, repo, number):
        folder = os.path.join(repo, "decisions")
        found = [n for n in os.listdir(folder) if n.startswith("%04d-" % number)]
        return os.path.join(folder, found[0]) if found else None


def expected_digest(parts):
    """The help's order: for each target as given, each named draft, then the ledger's log,
    each part a line `<kind> <real path> <bytes>` (`-` for an absent log) and its bytes."""
    h = hashlib.sha256()
    for kind, path in parts:
        path = os.path.realpath(path)
        data = Path(path).read_bytes() if os.path.exists(path) else None
        h.update(("%s %s %s\n" % (kind, path, "-" if data is None else len(data)))
                 .encode("utf-8"))
        h.update(data or b"")
    return h.hexdigest()


class R1Form(Batch):

    def test_r1_bare_number_beside_a_target_exits_2(self):
        targets = self.two()
        _out, err = self.refused_all("accept", targets[0], "10", "--preview")
        self.assertIn("bare", err)

    def test_r1_target_with_ledger_or_source_exits_2(self):
        targets = self.two()
        for extra in (["--ledger", "north/DECISIONS.md"], ["--source", "the owner"]):
            with self.subTest(extra=extra):
                _out, err = self.refused_all("accept", *targets, *extra)
                self.assertIn(extra[0], err)

    def test_r1_malformed_target_exits_2(self):
        self.two()
        for word in ("north/DECISIONS.md:", "north/DECISIONS.md:3,x", "north/DECISIONS.md:0",
                     "x5"):
            with self.subTest(word=word):
                self.refused_all("accept", word, "--preview")

    def test_r1_same_ledger_twice_exits_2_naming_both(self):
        self.two()
        _out, err = self.refused_all("accept", "north/DECISIONS.md:3",
                                     "./north/DECISIONS.md:5", "--preview")
        self.assertIn("north/DECISIONS.md:3", err)
        self.assertIn("./north/DECISIONS.md:5", err)

    def test_r1_one_records_folder_twice_exits_2_naming_both(self):
        self.two()
        other = os.path.join(self.north, "OTHER.md")
        self.write(other, self.read(os.path.join(self.north, "DECISIONS.md")))
        with mock.patch.object(batchaccept, "_lock_all",
                               side_effect=AssertionError("a lock taken")):
            _out, err = self.refused_all("accept", "north/DECISIONS.md:3",
                                         "north/OTHER.md:5")
        self.assertIn("north/DECISIONS.md:3", err)
        self.assertIn("north/OTHER.md:5", err)

    def case_blind(self):
        """Whether the temp folder's disk finds `NORTH` where `north` is."""
        return os.path.exists(os.path.join(self.tmp, "NORTH", "DECISIONS.md"))

    def test_r9_one_ledger_named_in_two_letter_cases_exits_2_naming_both(self):
        self.two()
        if not self.case_blind():
            self.skipTest("the temp folder's disk tells letter case apart")
        for extra in (["--preview"], []):
            with self.subTest(extra=extra):
                with mock.patch.object(batchaccept, "_lock_all",
                                       side_effect=AssertionError("a lock taken")):
                    out, err = self.refused_all("accept", "north/DECISIONS.md:3",
                                                "NORTH/DECISIONS.md:5", *extra)
                self.assertIn("name one ledger", err)
                self.assertIn("north/DECISIONS.md:3", err)
                self.assertIn("NORTH/DECISIONS.md:5", err)
                self.assertNotIn("batch: sha256", out)

    def test_r9_one_records_folder_named_in_two_letter_cases_exits_2_naming_both(self):
        self.two()
        if not self.case_blind():
            self.skipTest("the temp folder's disk tells letter case apart")
        other = os.path.join(self.north, "OTHER.md")
        self.write(other, self.read(os.path.join(self.north, "DECISIONS.md")))
        for extra in (["--preview"], []):
            with self.subTest(extra=extra):
                with mock.patch.object(batchaccept, "_lock_all",
                                       side_effect=AssertionError("a lock taken")):
                    out, err = self.refused_all("accept", "north/DECISIONS.md:3",
                                                "NORTH/OTHER.md:5", *extra)
                self.assertIn("one records folder", err)
                self.assertIn("NORTH/OTHER.md:5", err)
                self.assertNotIn("batch: sha256", out)

    def test_r9_one_ledger_through_a_hard_link_is_one_ledger(self):
        self.two()
        os.link(os.path.join(self.north, "DECISIONS.md"), os.path.join(self.north, "LINK.md"))
        _out, err = self.refused_all("accept", "north/DECISIONS.md:3", "north/LINK.md:5",
                                     "--preview")
        self.assertIn("name one ledger", err)
        self.assertIn("north/LINK.md:5", err)

    def test_r1_no_flag_reaches_the_batch_code(self):
        targets = self.two()
        self.refused_all("accept", *targets, "--batch-code", "ABC123")

    def test_r1_help_names_the_batch_form(self):
        code, out, err = self.run_cli("accept", "--help")
        self.assertEqual(code, 0, err)
        self.assertIn("LEDGER:N", out)
        self.assertIn("sha256", out)


class R2Preview(Batch):

    def test_r2_two_ledgers_preview_and_stable_digest(self):
        targets = self.two()
        before = self.everything()
        first = self.ok("accept", *targets, "--preview")
        second = self.ok("accept", *targets, "--preview")
        self.assertEqual(self.everything(), before)
        self.assertEqual(first, second)
        found = DIGEST.findall(first)
        self.assertEqual(len(found), 1)
        self.assertTrue(first.endswith("batch: sha256 %s\n" % found[0]))
        self.assertLess(first.index("north/DECISIONS.md"), first.index("south/DECISIONS.md"))
        self.assertEqual(first.count("Accept: "), 2)
        self.assertIn("Accept: 2 ADRs.", first)
        self.assertIn("Accept: 1 ADR.", first)
        north = os.path.join(self.north, "decisions")
        south = os.path.join(self.south, "decisions")
        self.assertEqual(found[0], expected_digest([
            ("draft", os.path.join(north, "proposed", "0003-draft.md")),
            ("draft", os.path.join(north, "proposed", "0005-draft.md")),
            ("log", os.path.join(north, "log.jsonl")),
            ("draft", os.path.join(south, "proposed", "0010-draft.md")),
            ("log", os.path.join(south, "log.jsonl"))]))

    def test_r2_digest_follows_a_draft(self):
        targets = self.two()
        first = DIGEST.findall(self.ok("accept", *targets, "--preview"))
        self.draft(10, PROSE_ADR10.replace("its own exit status", "an exit status"))
        second = DIGEST.findall(self.ok("accept", *targets, "--preview"))
        self.assertNotEqual(first, second)

    def test_r2_one_ledgers_refusal_refuses_the_batch(self):
        targets = self.two()
        for bad in ("south/DECISIONS.md:99", "south/DECISIONS.md:10,10"):
            for preview in (["--preview"], []):
                with self.subTest(bad=bad, preview=preview):
                    out, err = self.refused_all("accept", targets[0], bad, *preview)
                    self.assertNotIn("batch: sha256", out)
                    self.assertIn("south/DECISIONS.md", err)
        self.assertIsNone(self.terminal)

    def test_r2_a_statement_draft_refuses_the_batch(self):
        targets = self.two(south={3: ADR3})
        _out, err = self.refused_all("accept", targets[0], "south/DECISIONS.md:3",
                                     "--preview")
        self.assertIn("agentik spec propose", err)

    def test_r2_a_format1_ledger_refuses_the_batch(self):
        targets = self.two()
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        subprocess.run(["git", "-C", plain, "init", "-q", "-b", "main"], check=True)
        os.chdir(plain)
        self.ok("init")
        os.chdir(self.tmp)
        _out, err = self.refused_all("accept", targets[0], "plain/DECISIONS.md:1",
                                     "--preview")
        self.assertIn("format 1", err)

    def test_r2_another_branch_refuses_the_batch(self):
        targets = self.two()
        subprocess.run(["git", "-C", self.south, "symbolic-ref", "HEAD", "refs/heads/other"],
                       check=True)
        _out, err = self.refused_all("accept", *targets, "--preview")
        self.assertIn("branch other", err)


class R3Terminal(Batch):

    def test_r3_confirm_and_write(self):
        targets = self.two()
        self.host(env={}, ancestors=PERSON, answer=typed)
        code, out, err = self.run_cli("accept", *targets)
        self.assertEqual(code, 0, out + err)
        digest = DIGEST.findall(out)[0]
        for repo, numbers in ((self.north, (3, 5)), (self.south, (10,))):
            for number in numbers:
                placed = self.placed_in(repo, number)
                self.assertIsNotNone(placed, (repo, number))
                text = self.read(placed)
                self.assertIn("status: accepted", text)
                self.assertIn("terminal", text)
                self.assertIn(digest[:12], text)
                self.assertEqual(os.listdir(os.path.join(repo, "decisions", "proposed")), [])
        self.assertEqual(self.terminal.reads, 1)
        self.assertIn(b"sha256 " + digest[:12].encode(), self.terminal.written)
        self.assertIn("Recorded: ADR 3, ADR 5.", out)
        self.assertIn("Recorded: ADR 10.", out)

    def test_r3_the_code_is_in_neither_stdout_nor_stderr(self):
        targets = self.two()
        self.host(env={}, ancestors=PERSON, answer=typed)
        code, out, err = self.run_cli("accept", *targets)
        self.assertEqual(code, 0, out + err)
        shown = self.terminal.code()
        self.assertIsNotNone(shown)
        self.assertNotIn(shown, out)
        self.assertNotIn(shown, err)

    def test_r3_codes_are_fresh(self):
        seen = set()
        for _ in range(3):
            terminal = FakeTerminal(lambda written: b"\n")
            with mock.patch.dict(batchaccept.HOST, {"env": dict, "ancestors": lambda: PERSON,
                                                    "tty": lambda: terminal}):
                with self.assertRaises(Refusal):
                    batchaccept.TerminalChallenge()("0" * 64, io.StringIO())
            seen.add(terminal.code())
        self.assertEqual(len(seen), 3)

    def test_r3_a_wrong_code_writes_nothing(self):
        targets = self.two()
        self.host(env={}, ancestors=PERSON, answer=lambda written: b"WRONG1\n")
        _out, err = self.refused_all("accept", *targets)
        self.assertIn("not the code", err)
        self.assertEqual(self.terminal.reads, 1)

    def test_r3_end_of_input_writes_nothing(self):
        targets = self.two()
        self.host(env={}, ancestors=PERSON, answer=lambda written: b"")
        _out, err = self.refused_all("accept", *targets)
        self.assertIn("end of input", err)

    def test_r3_no_terminal_writes_nothing(self):
        targets = self.two()
        _out, err = self.refused_all("accept", *targets)
        self.assertIn("no terminal", err)

    def test_r3_an_agent_variable_is_refused_before_a_code_is_drawn(self):
        targets = self.two()
        for env in ({"CLAUDECODE": "1"}, {"GEMINI_CLI": "1"}, {"AGENTIK_ROLE": "builder"}):
            with self.subTest(env=env):
                self.host(env=env, ancestors=PERSON, answer=typed)
                with mock.patch.object(batchaccept.secrets, "choice",
                                       side_effect=AssertionError("a code drawn")):
                    _out, err = self.refused_all("accept", *targets)
                self.assertIn(sorted(env)[0], err)
                self.assertEqual(self.terminal.written, b"")

    def test_r3_the_owners_config_dir_is_no_agent(self):
        targets = self.two()
        self.host(env={"CLAUDE_CONFIG_DIR": "/somewhere"}, ancestors=PERSON, answer=typed)
        self.ok("accept", *targets)

    def test_r3_an_agent_ancestor_is_refused_before_a_code_is_drawn(self):
        targets = self.two()
        for names in (["zsh", "claude"], ["node", "Claude"], None):
            with self.subTest(names=names):
                self.host(env={}, ancestors=lambda names=names: names, answer=typed)
                with mock.patch.object(batchaccept.secrets, "choice",
                                       side_effect=AssertionError("a code drawn")):
                    _out, err = self.refused_all("accept", *targets)
                self.assertIn("agent", err)
                self.assertEqual(self.terminal.written, b"")

    def test_r10_no_input_refuses_before_the_terminal_is_read(self):
        targets = self.two()
        self.host(env={}, ancestors=PERSON, answer=typed)
        with mock.patch.object(batchaccept.secrets, "choice",
                               side_effect=AssertionError("a code drawn")):
            with mock.patch.object(batchaccept, "_lock_all",
                                   side_effect=AssertionError("a lock taken")):
                out, err = self.refused_all("accept", *targets, no_input=True)
        self.assertIn("--no-input is set, so accept cannot ask", err)
        self.assertIn("nothing written", err)
        self.assertEqual(self.terminal.reads, 0)
        self.assertEqual(self.terminal.written, b"")
        self.assertEqual(len(DIGEST.findall(out)), 1)

    def test_r10_no_input_keeps_the_preview(self):
        targets = self.two()
        code, out, err = self.run_cli("accept", *targets, "--preview", no_input=True)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(DIGEST.findall(out)), 1)

    def test_r3_ancestors_reads_an_agent_an_interpreter_hosts(self):
        self.assertEqual(batchaccept.hosted(["node", "/opt/x/bin/agy"]), "agy")
        self.assertIsNone(batchaccept.hosted(["zsh", "-l"]))


class R4Seam(Batch):

    def test_r4_the_authorizer_is_called_once_with_the_digest(self):
        targets = self.two()
        calls = []

        class Yes:
            source = "a test's yes"

            def __call__(self, digest, err):
                calls.append(digest)

        with mock.patch.object(batchaccept, "authorizer", return_value=Yes()):
            out = self.ok("accept", *targets)
        self.assertEqual(calls, DIGEST.findall(out))

    def test_r4_a_draft_changed_after_the_preview_refuses(self):
        targets = self.two()
        real = batchaccept._lock_all

        def changed(*argv, **kwargs):
            self.write(os.path.join(self.north, "decisions", "proposed", "0005-draft.md"),
                       PROSE_ADR5.replace("at most", "no more than"))
            return real(*argv, **kwargs)

        self.host(env={}, ancestors=PERSON, answer=typed)
        with mock.patch.object(batchaccept, "_lock_all", side_effect=changed):
            code, out, err = self.run_cli("accept", *targets)
        self.assertEqual(code, 2, out + err)
        self.assertIn("changed", " ".join(err.split()))
        self.assertEqual(self.terminal.written, b"")
        self.assertIsNone(self.placed_in(self.north, 3))
        self.assertIsNone(self.placed_in(self.south, 10))

    def test_r4_a_draft_changed_while_asked_refuses(self):
        targets = self.two()

        def answer(written):
            self.draft(10, PROSE_ADR10.replace("its own exit status", "an exit status"))
            return typed(written)

        self.host(env={}, ancestors=PERSON, answer=answer)
        code, out, err = self.run_cli("accept", *targets)
        self.assertEqual(code, 2, out + err)
        self.assertIn("changed", " ".join(err.split()))
        self.assertIsNone(self.placed_in(self.north, 3))
        self.assertIsNone(self.placed_in(self.south, 10))

    def test_r4_the_batch_code_refuses_naming_the_state_store(self):
        err = io.StringIO()
        with self.assertRaises(Refusal) as caught:
            batchaccept.batch_code("0" * 64, err)
        said = str(caught.exception)
        self.assertEqual(len(said.splitlines()), 1)
        self.assertIn("state store", said)
        self.assertIn("Step 2", said)


class R5Write(Batch):

    def test_r5_each_ledger_is_written_as_accept_writes_one(self):
        targets = self.two()
        self.host(env={}, ancestors=PERSON, answer=typed)
        self.ok("accept", *targets)
        for repo in (self.north, self.south):
            os.chdir(repo)
            self.ok("render", "--check")
            self.assertIn("A bounded queue" if repo == self.north else
                          "A full queue has its own exit status",
                          self.read(os.path.join(repo, "DECISIONS.md")))
        log = [e["adr"] for e in batchaccept.adrlog.read(
            os.path.join(self.north, "decisions", "log.jsonl"))]
        self.assertEqual(log, [3, 5])

    def test_r5_a_write_error_after_a_first_ledger_names_both(self):
        targets = self.two()
        self.host(env={}, ancestors=PERSON, answer=typed)
        real, calls = common.commit_texts, []

        def second_fails(texts, *argv, **kwargs):
            calls.append(texts)
            if len(calls) == 2:
                raise Refusal("disk full")
            return real(texts, *argv, **kwargs)

        with mock.patch.object(batchaccept, "commit_texts", side_effect=second_fails):
            code, out, err = self.run_cli("accept", *targets)
        said = " ".join(err.split())
        self.assertEqual(code, 2, out + err)
        self.assertIn("wrote north/DECISIONS.md", said)
        self.assertIn("not written: south/DECISIONS.md", said)
        self.assertIsNotNone(self.placed_in(self.north, 3))
        self.assertIsNone(self.placed_in(self.south, 10))

    def test_r5_locks_are_taken_in_real_path_order(self):
        targets = self.two()
        taken = []
        real = batchaccept.format2.write_lock

        def lock(path, verb, err):
            taken.append(os.path.realpath(path))
            return real(path, verb, err)

        self.host(env={}, ancestors=PERSON, answer=typed)
        with mock.patch.object(batchaccept.format2, "write_lock", side_effect=lock):
            self.ok("accept", targets[1], targets[0])
        self.assertEqual(taken, sorted(taken))
        self.assertEqual(len(taken), 2)


class PartWrittenWords(Batch):
    """Row 283 fix 1 R2: a ledger whose rollback failed part-way is never said to be not
    written; every other failure reads as before, to the byte."""

    SAID = ("R/decisions/log.jsonl: unwritable: [Errno 28] full; the rollback failed "
            "part-way: R/decisions/0003-a.md holds the new text, it did not exist before")

    def three(self):
        targets = self.two()
        self.west = self.repo("west", drafts={10: PROSE_ADR10})
        os.chdir(self.tmp)
        return targets + ["west/DECISIONS.md:10"]

    def refused(self, targets, at, exc):
        """`accept` of `targets` whose `at`-th ledger write raises `exc`; the Refusal
        `_write` raised."""
        self.host(env={}, ancestors=PERSON, answer=typed)
        real_commit, real_write, calls, raised = common.commit_texts, batchaccept._write, [], []

        def commit(texts, *argv, **kwargs):
            calls.append(texts)
            if len(calls) == at:
                raise exc
            return real_commit(texts, *argv, **kwargs)

        def write(*argv, **kwargs):
            try:
                return real_write(*argv, **kwargs)
            except Refusal as refused:
                raised.append(refused)
                raise
        with mock.patch.object(batchaccept, "commit_texts", side_effect=commit), \
                mock.patch.object(batchaccept, "_write", side_effect=write):
            code, out, err = self.run_cli("accept", *targets)
        self.assertEqual(code, 2, out + err)
        self.assertEqual(len(raised), 1, err)
        return raised[0]

    def test_a_first_ledger_written_in_part(self):
        found = self.refused(self.two(), 1, common.PartWritten(self.SAID))
        self.assertIsInstance(found, common.PartWritten)
        self.assertEqual(str(found), "accept: north/DECISIONS.md: " + self.SAID)

    def test_a_later_ledger_written_in_part(self):
        found = self.refused(self.three(), 2, common.PartWritten(self.SAID))
        self.assertIsInstance(found, common.PartWritten)
        self.assertEqual(str(found), "accept: wrote north/DECISIONS.md; written in part: "
                         "south/DECISIONS.md (%s); not written: west/DECISIONS.md" % self.SAID)
        self.assertIsNotNone(self.placed_in(self.north, 3))

    def test_the_last_ledger_written_in_part(self):
        found = self.refused(self.two(), 2, common.PartWritten(self.SAID))
        self.assertEqual(str(found), "accept: wrote north/DECISIONS.md; written in part: "
                         "south/DECISIONS.md (%s)" % self.SAID)

    def test_other_failures_read_as_before(self):
        for at, exc, said in (
                (1, Refusal("disk full"), "accept: north/DECISIONS.md: disk full; nothing written"),
                (1, OSError(28, "full"), "accept: north/DECISIONS.md: [Errno 28] full; nothing "
                                         "written"),
                (1, Refusal("accept: disk full"), "accept: north/DECISIONS.md: disk full; "
                                                  "nothing written"),
                (2, Refusal("disk full"), "accept: wrote north/DECISIONS.md; not written: "
                                          "south/DECISIONS.md, west/DECISIONS.md "
                                          "(south/DECISIONS.md: disk full)"),
                (3, Refusal("disk full"), "accept: wrote north/DECISIONS.md, south/DECISIONS.md; "
                                          "not written: west/DECISIONS.md (west/DECISIONS.md: "
                                          "disk full)")):
            with self.subTest(at=at, exc=exc):
                for name in ("north", "south", "west"):
                    shutil.rmtree(os.path.join(self.tmp, name), ignore_errors=True)
                found = self.refused(self.three(), at, exc)
                self.assertNotIsInstance(found, common.PartWritten)
                self.assertEqual(str(found), said)


if __name__ == "__main__":
    import unittest
    unittest.main()
