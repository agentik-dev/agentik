"""Row qa3-decisions-recovery: a format-2 write that is stopped part-way leaves a journal,
`.new.journal` beside the records folder's `.new.lock`, that `render --repair` completes;
`render --repair` also removes stray temp files and the log lines a `merge=union` merge
wrote twice (n297). The fixture is d48's: temp git repos made by `git init` and `init
--format 2`, the made-up print daemon `spoold`'s drafts in prose. A stop is `Stop`, a
`BaseException` raised from a wrapped call at its k-th call, as a signal or a killed process
ends a write. Rows R1 to R9 are the row's."""

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
from unittest import mock

import decisions
from decisions import adrlog, batchaccept, tree
from tests.test_answer_head import Repo
from tests.test_d45_format_guard import snapshot
from tests.test_d48_format2_writes import (PROSE_ADR3, PROSE_ADR9, PROSE_ADR10, TODAY, Base)
from tests import test_ask, test_dc2_batch_accept, test_new, test_s4f4_format2_writes

JOURNAL = ".new.journal"
SCHEMA = "agentik.decisions.journal/1"
PREFIX = ".decisions-"
REPAIR = "agentik decisions render --repair"
PREFER = ["prefer", "add", "--section", "State and moving parts", "--title", "Files first",
          "--text", "Plain files even over a database.", "--source", "s"]
PROPOSE = ["propose", "--title", "Another", "--area", "Queue"]


class Stop(BaseException):
    """A stop part-way: what KeyboardInterrupt, a signal or a killed process does to a write."""


def stopping(name, k, when=None):
    """(patch, calls): `os.<name>`, as the test already holds it (tests/hermetic.py wraps
    `os.replace`), wrapped to raise Stop at its k-th call among those `when(*args)` accepts;
    `calls` keeps each counted call's arguments. k None counts and never stops."""
    real = getattr(os, name)
    calls = []

    def wrapped(*args, **kwargs):
        if when is None or when(*args):
            calls.append(args)
            if len(calls) == k:
                raise Stop(name, k)
        return real(*args, **kwargs)
    return mock.patch.object(os, name, wrapped), calls


def files_of(root):
    """{path relative to `root`: bytes} of every file under `root`, `.git` aside."""
    return {os.path.relpath(path, root): data for path, data in snapshot(root).items()}


def temps_in(root):
    """Every file under `root` named with the temp prefix, `.git` aside."""
    return sorted(path for path in snapshot(root) if os.path.basename(path).startswith(PREFIX))


def read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def flat(text):
    return " ".join(text.split())


class Fixture(Base):
    """A ledger with ADR 3 in force and drafts 9 (it supersedes 3) and 10, copied from one
    template built once per class."""
    PROSE = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        root = os.path.realpath(tempfile.mkdtemp(prefix="decisions-qa3-tpl-"))
        cls.addClassCleanup(shutil.rmtree, root, True)
        home = os.path.join(root, "home")
        os.makedirs(home)
        repo = os.path.join(root, "template")
        os.makedirs(repo)
        subprocess.run(["git", "-C", repo, "init", "-q", "-b", "main"], check=True)
        prev = os.getcwd()
        env = {"HOME": home, "XDG_STATE_HOME": os.path.join(root, "state"),
               "XDG_CONFIG_HOME": os.path.join(root, "config"),
               "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        os.makedirs(env["XDG_STATE_HOME"])
        os.makedirs(env["XDG_CONFIG_HOME"])
        try:
            with mock.patch.dict(os.environ, env, clear=True):
                with mock.patch.object(decisions.common, "today",
                                       return_value=decisions.common.datetime.date.fromisoformat(
                                           TODAY)):
                    os.chdir(repo)
                    out, err = io.StringIO(), io.StringIO()
                    code = decisions.main(["--no-input", "init", "--format", "2"],
                                          out=out, err=err)
                    assert code == 0, out.getvalue() + err.getvalue()
                    for number, text in ((3, PROSE_ADR3), (9, PROSE_ADR9), (10, PROSE_ADR10)):
                        path = os.path.join(repo, "decisions", "proposed",
                                            "%04d-draft.md" % number)
                        with open(path, "w", encoding="utf-8", newline="") as handle:
                            handle.write(text)
                    out, err = io.StringIO(), io.StringIO()
                    code = decisions.main(["--no-input", "accept", "3", "--source", "s"],
                                          out=out, err=err)
                    assert code == 0, out.getvalue() + err.getvalue()
        finally:
            os.chdir(prev)
        cls._template_repo = repo

    def setUp(self):
        super().setUp()
        # qa3-decisions-recovery-2 R2: a repair of an edit-gated stopped write asks at the
        # terminal; here a person's, outside any agent, who types the code shown
        patch = mock.patch.dict(batchaccept.HOST, {
            "env": dict, "ancestors": lambda: list(test_dc2_batch_accept.PERSON),
            "tty": lambda: test_dc2_batch_accept.FakeTerminal(test_dc2_batch_accept.typed)})
        patch.start()
        self.addCleanup(patch.stop)

    def ledger(self, name):
        """A copy of the template at `name`, the cwd there."""
        copy = os.path.join(self.tmp, name)
        shutil.copytree(self._template_repo, copy, symlinks=True)
        os.chdir(copy)
        self.decisions = os.path.join(copy, "decisions")
        return copy

    def whole(self, *argv):
        """The files of a copy after an uninterrupted run of `argv`."""
        repo = self.ledger("whole-%d" % len(os.listdir(self.tmp)))
        self.ok(*argv)
        return files_of(repo)

    def stopped(self, argv, name="replace", k=1, when=None):
        """Run `argv` with a stop at the k-th counted call of `os.<name>`; the run raises Stop."""
        patch, _calls = stopping(name, k, when)
        with patch:
            with self.assertRaises(Stop):
                self.run_cli(*argv)

    def journal(self, repo):
        return os.path.join(repo, JOURNAL)

    def held_off(self, repo):
        """R3: every write verb exits 2 with nothing written, naming the journal and the
        repair; `render --check` exits 1 naming them."""
        code, out, err = self.run_cli("render", "--check")
        self.assertEqual(code, 1, out + err)
        self.assertIn(JOURNAL, out)
        self.assertIn(REPAIR, out)
        for argv in (["accept", "9", "10", "--source", "s"], PROPOSE, PREFER,
                     ["new"] + test_new.PARTS, ["render"]):
            with self.subTest(refused=argv[0]):
                said = self.refused(repo, *argv)
                self.assertIn(JOURNAL, said)
                self.assertIn(REPAIR, said)


class R1Journal(Fixture):

    def test_r1_every_k_of_an_accept(self):
        """R1, R3, R4: a stop at each `os.replace` of an accept of two drafts, one of which
        supersedes an ADR in force; the repair leaves every file as an uninterrupted accept
        leaves it."""
        argv = ["accept", "9", "10", "--source", "s"]
        repo = self.ledger("count")
        patch, calls = stopping("replace", None)
        with patch:
            self.ok(*argv)
        want = files_of(repo)
        self.assertGreaterEqual(len(calls), 6)
        self.assertTrue(calls[0][1].endswith(JOURNAL), calls[0])
        for k in range(1, len(calls) + 1):
            with self.subTest(k=k):
                repo = self.ledger("k%d" % k)
                before = files_of(repo)
                self.stopped(argv, k=k)
                if k == 1:
                    # the journal's own rename: nothing written, no temp file left
                    self.assertEqual(files_of(repo), before)
                    continue
                self.assertTrue(os.path.isfile(self.journal(repo)))
                self.held_off(repo)
                out = self.ok("render", "--repair")
                self.assertIn("render --repair: completed", out)
                self.assertEqual(files_of(repo), want)
                self.assertEqual(temps_in(repo), [])

    def test_r1_the_journal_names_every_file(self):
        """R1's shape: the schema, this pid, each target's real path, its temp beside it with
        the sha256 of its bytes, and R2's draft removals with theirs."""
        repo = self.ledger("shape")
        drafts = [os.path.join(self.decisions, "proposed", "%04d-draft.md" % n) for n in (9, 10)]
        held = {path: sha(read_bytes(path)) for path in drafts}
        self.stopped(["accept", "9", "10", "--source", "s"], k=3)
        with open(self.journal(repo), encoding="utf-8") as handle:
            found = json.load(handle)
        self.assertEqual(list(found), ["schema", "pid", "files", "removes"])
        self.assertEqual(found["schema"], SCHEMA)
        self.assertEqual(found["pid"], os.getpid())
        targets = [entry["target"] for entry in found["files"]]
        self.assertIn(os.path.join(self.decisions, "0009-draft.md"), targets)
        self.assertIn(os.path.join(repo, "DECISIONS.md"), targets)
        for entry in found["files"]:
            self.assertEqual(sorted(entry), ["sha256", "target", "temp"])
            self.assertEqual(os.path.dirname(entry["temp"]), os.path.dirname(entry["target"]))
            self.assertTrue(os.path.basename(entry["temp"]).startswith(PREFIX))
        # the first replacement is done: its temp is gone and its target holds the bytes
        first = found["files"][0]
        self.assertFalse(os.path.exists(first["temp"]))
        self.assertEqual(sha(read_bytes(first["target"])), first["sha256"])
        for entry in found["files"][1:]:
            self.assertEqual(sha(read_bytes(entry["temp"])), entry["sha256"])
        self.assertEqual({entry["path"]: entry["sha256"] for entry in found["removes"]}, held)

    def test_r1_a_stop_while_the_temp_files_are_written(self):
        """R1: an exception before the journal is in place removes every temp file."""
        repo = self.ledger("temps")
        before = files_of(repo)
        self.stopped(["accept", "9", "10", "--source", "s"], name="fsync", k=2)
        self.assertEqual(files_of(repo), before)
        self.assertEqual(temps_in(repo), [])
        self.assertFalse(os.path.lexists(self.journal(repo)))

    def test_r1_oserror_in_step_3_rolls_back_and_removes_journal(self):
        """R1 (M10): an OSError during step-3 replacements rolls back replaced files,
        removes remaining temp files and unlinks `.new.journal`."""
        repo = self.ledger("oserror-step3")
        before = files_of(repo)
        real_replace = os.replace
        calls = []

        def fail_on_third(src, dst):
            calls.append((src, dst))
            if len(calls) == 3:
                raise OSError(28, "No space left on device")
            return real_replace(src, dst)

        with mock.patch.object(os, "replace", fail_on_third):
            code, out, err = self.run_cli("accept", "9", "10", "--source", "s")
        self.assertEqual(code, 2, out + err)
        self.assertIn("unwritable", out + err)
        self.assertTrue(calls[0][1].endswith(JOURNAL), calls[0])
        self.assertFalse(os.path.lexists(self.journal(repo)))
        self.assertEqual(files_of(repo), before)
        self.assertEqual(temps_in(repo), [])
        self.ok("render", "--check")

    def failing_restore(self, then, aside=lambda: None):
        """Row 283: `os.replace` with the replacement of the second file that existed before
        the write failing for a full disk; each rename of a file already replaced aside to
        its temp name doing `aside()` first, and each restoring rename `then()`."""
        real, seen, existed = os.replace, {}, []

        def replace(src, dst, *args, **kwargs):
            if src in seen:
                aside()
            seen[dst] = seen.get(dst, 0) + 1
            if seen[dst] == 1 and not dst.endswith(JOURNAL) and os.path.exists(dst):
                existed.append(dst)
                if len(existed) == 2:
                    raise OSError(28, "No space left on device")
            if seen[dst] == 2:
                then()
            return real(src, dst, *args, **kwargs)
        return mock.patch.object(os, "replace", replace)

    def test_row283_a_rollback_that_is_not_whole_keeps_the_journal(self):
        """Row 283 R3, R4: the second replacement of an accept fails, then the restoring rename
        of the first: that file holds the new text and its previous text is kept; the journal
        and the new texts stay, every write is held off, and the repair completes the write."""
        argv = ["accept", "9", "10", "--source", "s"]
        want = self.whole(*argv)
        repo = self.ledger("in-part")

        def full():
            raise OSError(28, "No space left on device")
        with self.failing_restore(full):
            code, out, err = self.run_cli(*argv)
        said = flat(out + err)
        self.assertEqual(code, 2, said)
        self.assertIn("the rollback failed part-way", said)
        held = re.findall(r"(\S+) holds the new text, its previous text is in ([^\s;]+)", said)
        self.assertEqual(len(held), 1, said)
        kept = held[0][1]
        self.assertTrue(os.path.isfile(kept), said)
        self.assertFalse(os.path.basename(kept).startswith(PREFIX), said)
        self.assertIn("remove each kept copy", said)
        self.assertIn(REPAIR, said)
        self.assertTrue(os.path.isfile(self.journal(repo)))
        self.held_off(repo)
        out = self.ok("render", "--repair")
        self.assertIn("render --repair: completed", out)
        self.assertTrue(os.path.isfile(kept), "the repair sweeps no kept copy")
        os.remove(kept)
        self.assertEqual(files_of(repo), want)
        self.assertEqual(temps_in(repo), [])

    def test_row283_a_stop_during_the_rollback_then_the_repair(self):
        """Row 283 R4: a stop after a failed replacement, as the rollback renames a file's new
        bytes aside or its previous bytes back, the file then missing; the journal stays and
        the repair completes the write."""
        argv = ["accept", "9", "10", "--source", "s"]
        want = self.whole(*argv)
        for at in ("aside", "restore"):
            with self.subTest(at=at):
                repo = self.ledger("stop-in-rollback-" + at)

                def stop():
                    raise Stop(at)
                if at == "aside":
                    patch = self.failing_restore(lambda: None, stop)
                else:
                    patch = self.failing_restore(stop)
                with patch:
                    with self.assertRaises(Stop):
                        self.run_cli(*argv)
                self.assertTrue(os.path.isfile(self.journal(repo)))
                self.held_off(repo)
                out = self.ok("render", "--repair")
                self.assertIn("render --repair: completed", out)
                self.assertEqual(files_of(repo), want)
                self.assertEqual(temps_in(repo), [])

    def test_row283_a_missing_ledger_is_copied_back_then_repaired(self):
        """Row 283 fix 1 R6: the replacement after the ledger's fails, then the ledger's
        restoring rename and its rename back, so the ledger itself is missing and every verb,
        `render --repair` among them, refuses with no ledger. The Refusal names the copy that
        puts its new text in place; that command line, then `render --repair`, completes the
        write."""
        argv = ["accept", "9", "10", "--source", "s"]
        want = self.whole(*argv)
        repo = self.ledger("missing-ledger")
        ledger = os.path.realpath(os.path.join(repo, "DECISIONS.md"))
        real, seen, published = os.replace, {}, []

        def replace(src, dst, *args, **kwargs):
            seen[dst] = seen.get(dst, 0) + 1
            if os.path.basename(src).startswith(PREFIX) and seen[dst] == 1 and \
                    not dst.endswith(JOURNAL):
                published.append(dst)
                if len(published) > 1 and published[-2] == ledger:
                    raise OSError(28, "No space left on device")
            if dst == ledger and seen[dst] in (2, 3):
                raise OSError(28, "No space left on device")
            return real(src, dst, *args, **kwargs)
        with mock.patch.object(os, "replace", replace):
            code, out, err = self.run_cli(*argv)
        said = flat(out + err)
        self.assertEqual(code, 2, said)
        self.assertIn(ledger + " is missing", said)
        self.assertFalse(os.path.lexists(ledger))
        code, out, err = self.run_cli("render", "--repair")
        self.assertEqual(code, 2, out + err)
        self.assertIn("no ledger at", flat(out + err))
        copy = re.search(r"`(cp -p \S+ \S+)`", said)
        self.assertIsNotNone(copy, said)
        self.assertEqual(copy.group(1).split()[-1], ledger, said)
        run = subprocess.run(copy.group(1), shell=True, capture_output=True, text=True,
                             timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        out = self.ok("render", "--repair")
        self.assertIn("render --repair: completed", out)
        for kept in re.findall(r"its previous text (?:is )?in ([^\s;]+)", said):
            self.assertTrue(os.path.isfile(kept), said)
            os.remove(kept)
        self.assertEqual(files_of(repo), want)
        self.assertEqual(temps_in(repo), [])
        self.assertFalse(os.path.exists(self.journal(repo)))

    def test_r2_a_stop_before_the_draft_goes(self):
        """R2: a stop after the last replacement and before the draft is removed; the repair
        removes it."""
        argv = ["accept", "9", "10", "--source", "s"]
        want = self.whole(*argv)
        repo = self.ledger("removal")
        self.stopped(argv, name="remove", when=lambda path, *a: "proposed" in path)
        self.assertTrue(os.path.isfile(self.journal(repo)))
        self.assertTrue(os.path.exists(os.path.join(self.decisions, "proposed", "0009-draft.md")))
        self.held_off(repo)
        self.ok("render", "--repair")
        self.assertEqual(files_of(repo), want)

    def test_r1_reject_and_renumber(self):
        """R1, R2: one value of k each for `reject` and `propose --renumber`."""
        for argv in (["reject", "9", "--reason", "r"], ["propose", "--renumber", "10"]):
            with self.subTest(argv=argv[0]):
                want = self.whole(*argv)
                repo = self.ledger("one-%s" % argv[0])
                self.stopped(argv, k=2)
                self.assertTrue(os.path.isfile(self.journal(repo)))
                code, out, err = self.run_cli("render", "--check")
                self.assertEqual(code, 1, out + err)
                self.ok("render", "--repair")
                self.assertEqual(files_of(repo), want)

    def test_r1_other_format2_writers(self):
        """R1, R2: `propose`, `prefer`, `new`, `answer` (first option removes its draft) and
        plain `render` each write through the journal."""
        for name, argv in (("propose", PROPOSE), ("prefer", PREFER),
                           ("new", ["new"] + test_new.PARTS)):
            with self.subTest(verb=name):
                want = self.whole(*argv)
                repo = self.ledger("other-%s" % name)
                self.stopped(argv, k=2)
                self.assertTrue(os.path.isfile(self.journal(repo)))
                self.ok("render", "--repair")
                self.assertEqual(files_of(repo), want)
        with self.subTest(verb="render"):
            repo = self.ledger("other-render")
            self.write(os.path.join(repo, "DECISIONS.md"),
                       self.read(os.path.join(repo, "DECISIONS.md")) + "\n")
            self.stopped(["render"], k=2)
            self.assertTrue(os.path.isfile(self.journal(repo)))
            self.ok("render", "--repair")
            self.ok("render", "--check")
        with self.subTest(verb="answer"):
            repo = self.ledger("other-answer")
            self.ok("new", *test_new.PARTS)
            # question 11; write draft 11 so first-option pick accepts and removes it
            draft11 = PROSE_ADR10.replace("adr: 10", "adr: 11").replace("# ADR 10:", "# ADR 11:")
            self.draft(11, draft11)
            self.stopped(["answer", "11", "--pick", "Pin", "--source", "s"], k=2)
            self.assertTrue(os.path.isfile(self.journal(repo)))
            self.ok("render", "--repair")
            self.assertFalse(os.path.exists(os.path.join(self.decisions, "proposed",
                                                         "0011-draft.md")))
            self.assertIsNotNone(self.placed(11))
            self.ok("render", "--check")

    def test_r4_a_stop_during_the_repair(self):
        """R4: a second `--repair` run after a stop during the first completes the work."""
        argv = ["accept", "9", "10", "--source", "s"]
        want = self.whole(*argv)
        repo = self.ledger("twice")
        self.stopped(argv, k=3)
        self.stopped(["render", "--repair"], k=2)
        self.assertTrue(os.path.isfile(self.journal(repo)))
        self.ok("render", "--repair")
        self.assertEqual(files_of(repo), want)

    def test_r4_nothing_to_repair(self):
        repo = self.ledger("clean")
        before = files_of(repo)
        out = self.ok("render", "--repair")
        self.assertIn("render --repair: nothing to repair", out)
        self.assertEqual(files_of(repo), before)

    def test_r4_the_modes_it_refuses(self):
        repo = self.ledger("modes")
        for argv in (["--scope", "tree"], ["--draft", "x.md"], ["--ceiling"]):
            with self.subTest(argv=argv):
                said = self.refused(repo, "render", "--repair", *argv)
                self.assertIn("render: --repair takes no %s" % " ".join(argv), said)
        for flag in ("--check", "--lint", "--fold-tails"):
            with self.subTest(flag=flag):
                self.refused(repo, "render", "--repair", flag)


class R1Batch(test_dc2_batch_accept.Batch):
    """R1, R2: one value of k for the batch `accept`, one journal per ledger."""

    def test_r1_a_stop_in_the_batch(self):
        targets = self.two()

        class Yes:
            source = "a test's yes"

            def __call__(self, digest, err):
                pass

        patch, _calls = stopping("replace", 2)
        with mock.patch.object(batchaccept, "authorizer", return_value=Yes()):
            with patch:
                with self.assertRaises(Stop):
                    self.run_cli("accept", *targets)
        journal = os.path.join(self.north, JOURNAL)
        self.assertFalse(os.path.exists(os.path.join(self.south, JOURNAL)))
        with open(journal, encoding="utf-8") as handle:
            found = json.load(handle)
        self.assertEqual(len(found["removes"]), 2)
        ledger = os.path.join(self.north, "DECISIONS.md")
        code, out, err = self.run_cli("render", "--check", "--ledger", ledger)
        self.assertEqual(code, 1, out + err)
        # qa3-decisions-recovery-2 R2: the repair of these gated files asks a person's terminal
        self.host(env={}, ancestors=test_dc2_batch_accept.PERSON,
                  answer=test_dc2_batch_accept.typed)
        self.ok("render", "--repair", "--ledger", ledger)
        for entry in found["files"]:
            self.assertEqual(sha(read_bytes(entry["target"])), entry["sha256"])
        for entry in found["removes"]:
            self.assertFalse(os.path.exists(entry["path"]))
        self.assertFalse(os.path.exists(journal))
        self.assertEqual(temps_in(self.north), [])
        self.ok("render", "--check", "--ledger", ledger)


class R5Bounds(Fixture):
    """R5: each refusal of the journal's reader exits 2, names the journal, writes nothing."""

    def setUp(self):
        super().setUp()
        self.at = self.ledger("bounds")
        self.target = os.path.join(self.at, "DECISIONS.md")
        self.bytes = read_bytes(self.target) + b"\n"
        self.temp = os.path.join(self.at, PREFIX + "made")

    def valid(self):
        return {"schema": SCHEMA, "pid": 1,
                "files": [{"target": self.target, "temp": self.temp,
                           "sha256": sha(self.bytes)}],
                "removes": []}

    def put(self, value=None, raw=None, temp=True):
        if temp:
            with open(self.temp, "wb") as handle:
                handle.write(self.bytes)
        data = raw if raw is not None else json.dumps(value).encode("utf-8")
        with open(os.path.join(self.at, JOURNAL), "wb") as handle:
            handle.write(data)

    def clear(self):
        journal = os.path.join(self.at, JOURNAL)
        if os.path.islink(journal) or os.path.isfile(journal):
            os.remove(journal)
        elif os.path.isdir(journal):
            shutil.rmtree(journal)
        for path in temps_in(self.at):
            os.remove(path)

    def refuses(self, fault):
        try:
            said = self.refused(self.at, "render", "--repair")
            self.assertIn(JOURNAL, said)
            self.assertIn(fault, said)
            self.assertIn("nothing written", said)
        finally:
            self.clear()

    def with_entry(self, key, value, part="files"):
        found = self.valid()
        if part == "files":
            found["files"][0][key] = value
        else:
            found["removes"] = [dict({"path": os.path.join(self.at, "gone.md"),
                                      "sha256": "0" * 64}, **{key: value})]
        return found

    def test_r5_a_valid_journal_completes(self):
        self.put(self.valid())
        out = self.ok("render", "--repair")
        self.assertIn("render --repair: completed DECISIONS.md", out)
        self.assertFalse(os.path.exists(os.path.join(self.at, JOURNAL)))

    def test_r5_the_file(self):
        elsewhere = os.path.join(self.tmp, "journal-elsewhere")
        with open(elsewhere, "w", encoding="utf-8") as handle:
            json.dump(self.valid(), handle)
        with self.subTest("a link"):
            os.symlink(elsewhere, os.path.join(self.at, JOURNAL))
            self.refuses("not a regular file")
        with self.subTest("a folder"):
            os.mkdir(os.path.join(self.at, JOURNAL))
            self.refuses("not a regular file")
        with self.subTest("over the cap"):
            text = json.dumps(self.valid()).encode("utf-8")
            self.put(raw=text[:-1] + b" " * (1048577 - len(text)) + b"}")
            self.refuses("over 1,048,576 B")
        with self.subTest("not UTF-8"):
            self.put(raw=b'{"schema": "\xff"}')
            self.refuses("not UTF-8")
        for raw in (b"[]", b"{} {}", b"not json", b""):
            with self.subTest("not one object", raw=raw):
                self.put(raw=raw)
                self.refuses("not one JSON object")

    def test_r5_the_object(self):
        text = json.dumps(self.valid())
        for name, raw, fault in (
                ("NaN", text.replace('"pid": 1', '"pid": NaN'), "NaN or Infinity"),
                ("Infinity", text.replace('"pid": 1', '"pid": -Infinity'), "NaN or Infinity"),
                ("a duplicate key", text.replace('"pid": 1', '"pid": 1, "pid": 2'),
                 "the key 'pid' twice"),
                ("an unknown key", text.replace('"pid": 1', '"pid": 1, "user": "x"'),
                 "an unknown key 'user'"),
                ("a missing key", text.replace('"pid": 1, ', ""), "no key 'pid'"),
                ("another schema", text.replace("journal/1", "journal/2"), "schema")):
            with self.subTest(name):
                self.put(raw=raw.encode("utf-8"))
                self.refuses(fault)
        for pid in ("1", 1.0, True, None):
            with self.subTest("pid", pid=pid):
                found = self.valid()
                found["pid"] = pid
                self.put(found)
                self.refuses("pid is not an integer")
        for part in ("files", "removes"):
            with self.subTest("not a list", part=part):
                found = self.valid()
                found[part] = {}
                self.put(found)
                self.refuses("%s is not a list" % part)
            with self.subTest("too long", part=part):
                found = self.valid()
                found[part] = [{}] * 4097
                self.put(found)
                self.refuses("%s holds more than 4,096 entries" % part)
        with self.subTest("an entry not an object"):
            found = self.valid()
            found["files"] = ["x"]
            self.put(found)
            self.refuses("not an object")
        with self.subTest("an entry's unknown key"):
            self.put(self.with_entry("mode", 420))
            self.refuses("an unknown key 'mode'")

    def test_r5_the_paths(self):
        bad = (("not a string", 7, "not a string"),
               ("relative", "DECISIONS.md", "relative"),
               ("a dot", self.at + "/./DECISIONS.md", "normal form"),
               ("a double slash", self.at + "//DECISIONS.md", "normal form"),
               ("a trailing slash", self.at + "/DECISIONS.md/", "normal form"))
        controls = (("a C0 control", "\x01"), ("a tab", "\t"), ("DEL", "\x7f"),
                    ("NEL", "\x85"), ("U+2028", "\u2028"), ("U+2029", "\u2029"))
        bad += tuple((name, os.path.join(self.at, "DECI%sSIONS.md" % char),
                      "a control character") for name, char in controls)
        for name, value, fault in bad:
            with self.subTest(field="files.target", case=name):
                self.put(self.with_entry("target", value, "files"))
                self.refuses(fault)
        for part, key, value, fault in (
                ("files", "temp", "relative", "relative"),
                ("files", "temp", self.at + "/./" + PREFIX + "made", "normal form"),
                ("removes", "path", "gone.md", "relative"),
                ("removes", "path", os.path.join(self.at, "gone\u2028.md"),
                 "a control character")):
            with self.subTest(part=part, key=key, fault=fault):
                self.put(self.with_entry(key, value, part))
                self.refuses(fault)

    def test_r5_the_temp_and_the_digest(self):
        with self.subTest("another folder"):
            self.put(self.with_entry("temp", os.path.join(self.decisions, PREFIX + "made")))
            self.refuses("not in its target's folder")
        with self.subTest("no prefix"):
            self.put(self.with_entry("temp", os.path.join(self.at, "made")))
            self.refuses("not named %s" % PREFIX)
        for value in ("A" * 64, "a" * 63, "g" * 64, 5, "sha256:" + "a" * 57):
            with self.subTest("sha256", value=value, part="files"):
                self.put(self.with_entry("sha256", value, "files"))
                self.refuses("64 lowercase hex")
        with self.subTest("sha256", part="removes"):
            self.put(self.with_entry("sha256", "A" * 64, "removes"))
            self.refuses("64 lowercase hex")

    def test_r5_names_twice(self):
        with self.subTest("a target twice"):
            found = self.valid()
            found["files"].append(dict(found["files"][0], temp=self.temp + "2"))
            self.put(found)
            self.refuses("names the target")
        with self.subTest("a target and a removal"):
            found = self.valid()
            found["removes"] = [{"path": self.target, "sha256": sha(self.bytes)}]
            self.put(found)
            self.refuses("a target and a removal")

    def test_r5_apfs_and_firmlink_aliases(self):
        """R5 (B2): duplicate targets, temps, removals or target+removal pairs aliased by
        case, NFD/NFC, `/System/Volumes/Data` firmlink or hard link are refused.
        qa3-decisions-recovery-2 R1: each journal names drafts in `decisions/proposed`, the
        one folder whose files a journal both writes and removes, so R1's check passes it and
        R5's is the one that refuses."""
        proposed = os.path.join(self.decisions, "proposed")
        draft = os.path.join(proposed, "0009-draft.md")
        temp, temp2 = os.path.join(proposed, PREFIX + "made"), os.path.join(proposed,
                                                                            PREFIX + "made2")
        draft_sha = sha(read_bytes(draft))

        def journal(files, removes=()):
            for _target, made in files:
                with open(made.replace("/System/Volumes/Data", "", 1), "wb") as handle:
                    handle.write(self.bytes)
            self.put({"schema": SCHEMA, "pid": 1,
                      "files": [{"target": target, "temp": made, "sha256": sha(self.bytes)}
                                for target, made in files],
                      "removes": [{"path": path, "sha256": digest}
                                  for path, digest in removes]}, temp=False)

        # Hard link: works on every POSIX filesystem (case-sensitive or case-insensitive)
        hard = os.path.join(proposed, "HARD-ALIAS.md")
        os.link(draft, hard)
        try:
            with self.subTest("hard-link target and removal"):
                journal([(draft, temp)], [(hard, draft_sha)])
                self.refuses("a target and a removal")
            with self.subTest("hard-link duplicate target"):
                journal([(draft, temp), (hard, temp2)])
                self.refuses("names the target")
        finally:
            if os.path.lexists(hard):
                os.remove(hard)

        # Case-insensitive volume aliases (existing and non-existing targets, temps, removals)
        upper = os.path.join(proposed, "0009-DRAFT.md")
        if os.path.exists(upper) and os.path.samefile(draft, upper):
            with self.subTest("case-variant target and removal"):
                journal([(draft, temp)], [(upper, draft_sha)])
                self.refuses("a target and a removal")
            with self.subTest("case-variant existing duplicate target"):
                journal([(draft, temp), (upper, temp2)])
                self.refuses("names the target")
            with self.subTest("case-variant non-existing duplicate target"):
                journal([(os.path.join(proposed, "Fresh-ADR.md"), temp),
                         (os.path.join(proposed, "fresh-adr.md"), temp2)])
                self.refuses("names the target")
            with self.subTest("case-variant duplicate removal"):
                found = self.valid()
                found["removes"] = [{"path": draft, "sha256": draft_sha},
                                    {"path": upper, "sha256": draft_sha}]
                self.put(found)
                self.refuses("names the removal")

        # NFD vs NFC aliases (APFS / macOS)
        nfc = os.path.join(proposed, unicodedata.normalize("NFC", "café.md"))
        nfd = os.path.join(proposed, unicodedata.normalize("NFD", "café.md"))
        with open(nfc, "wb") as handle:
            handle.write(b"coffee\n")
        try:
            if os.path.exists(nfd) and os.path.samefile(nfc, nfd):
                with self.subTest("NFD vs NFC target and removal"):
                    journal([(nfc, temp)], [(nfd, sha(b"coffee\n"))])
                    self.refuses("a target and a removal")
                with self.subTest("NFD vs NFC non-existing duplicate target"):
                    journal([(os.path.join(proposed, unicodedata.normalize(
                        "NFC", "resumé.md")), temp),
                        (os.path.join(proposed, unicodedata.normalize(
                            "NFD", "resumé.md")), temp2)])
                    self.refuses("names the target")
        finally:
            if os.path.lexists(nfc):
                os.remove(nfc)

        # macOS /System/Volumes/Data firmlink alias
        firm = "/System/Volumes/Data" + draft
        if os.path.exists(firm) and os.path.samefile(draft, firm):
            with self.subTest("firmlink target and removal"):
                journal([(draft, temp)], [(firm, draft_sha)])
                self.refuses("a target and a removal")
            with self.subTest("firmlink non-existing duplicate target"):
                new_a = os.path.join(proposed, "brand-new.md")
                journal([(new_a, temp), ("/System/Volumes/Data" + new_a,
                                         "/System/Volumes/Data" + temp2)])
                self.refuses("names the target")

    def test_r5_parent_dir_symlink_escape(self):
        """R5 (B3): a symlink in any parent directory of a target, temp or removal is
        refused before any file is replaced or removed."""
        outside = os.path.join(self.tmp, "outside-escape")
        os.makedirs(os.path.join(outside, "nested"))
        victim = os.path.join(outside, "victim.txt")
        nested_victim = os.path.join(outside, "nested", "victim2.txt")
        with open(victim, "wb") as handle:
            handle.write(b"original\n")
        with open(nested_victim, "wb") as handle:
            handle.write(b"keep\n")
        sub = os.path.join(self.at, "sub")
        os.symlink(outside, sub)
        try:
            with self.subTest("direct parent symlink on target and temp"):
                payload = b"overwritten\n"
                out_temp = os.path.join(outside, PREFIX + "escape")
                with open(out_temp, "wb") as handle:
                    handle.write(payload)
                found = self.valid()
                found["files"] = [{"target": os.path.join(sub, "victim.txt"),
                                   "temp": os.path.join(sub, PREFIX + "escape"),
                                   "sha256": sha(payload)}]
                self.put(found, temp=False)
                self.refuses("symbolic link")
                self.assertEqual(read_bytes(victim), b"original\n")
                os.remove(out_temp)
            with self.subTest("grandparent symlink on target and temp"):
                payload = b"overwritten2\n"
                out_temp = os.path.join(outside, "nested", PREFIX + "escape2")
                with open(out_temp, "wb") as handle:
                    handle.write(payload)
                found = self.valid()
                found["files"] = [{"target": os.path.join(sub, "nested", "victim2.txt"),
                                   "temp": os.path.join(sub, "nested", PREFIX + "escape2"),
                                   "sha256": sha(payload)}]
                self.put(found, temp=False)
                self.refuses("symbolic link")
                self.assertEqual(read_bytes(nested_victim), b"keep\n")
                os.remove(out_temp)
            with self.subTest("parent symlink on removal"):
                found = self.valid()
                found["removes"] = [{"path": os.path.join(sub, "victim.txt"),
                                     "sha256": sha(b"original\n")}]
                self.put(found)
                self.refuses("symbolic link")
                self.assertTrue(os.path.exists(victim))
                self.assertEqual(read_bytes(victim), b"original\n")
        finally:
            if os.path.islink(sub):
                os.remove(sub)
            shutil.rmtree(outside, True)

    def test_r5_links_at_repair_time(self):
        with self.subTest("the temp a link"):
            beside = os.path.join(self.tmp, "temp-bytes")
            with open(beside, "wb") as handle:
                handle.write(self.bytes)
            self.put(self.valid(), temp=False)
            os.symlink(beside, self.temp)
            self.refuses("symbolic link")
        with self.subTest("the target a link"):
            link = os.path.join(self.at, "LINKED.md")
            os.symlink(self.target, link)
            try:
                self.put(self.with_entry("target", link))
                self.refuses("symbolic link")
            finally:
                if os.path.islink(link):
                    os.remove(link)

    def test_r4_the_state_on_disk(self):
        with self.subTest("the temp's bytes differ"):
            self.put(self.with_entry("sha256", sha(b"other")))
            self.refuses("other bytes")
        with self.subTest("the target changed after the stop"):
            self.put(self.with_entry("sha256", sha(b"other")), temp=False)
            self.refuses("changed")
        with self.subTest("a removal changed"):
            draft = os.path.join(self.decisions, "proposed", "0009-draft.md")
            found = self.valid()
            found["removes"] = [{"path": draft, "sha256": sha(b"other")}]
            self.put(found)
            self.refuses("changed")


class R4Strays(Fixture):
    """R4 step 2: a temp file named with the prefix, not in the journal, 60 s old or older,
    in a folder a write of this ledger writes in, goes; a younger one and any other file
    stay."""

    def test_r4_strays_at_59_and_60_seconds(self):
        repo = self.ledger("strays")
        now = 2000000000.0
        made = {}
        for name, folder, age in (("old", repo, 60), ("young", repo, 59),
                                  ("old-draft", os.path.join(self.decisions, "proposed"), 600),
                                  ("young-adr", self.decisions, 1)):
            path = os.path.join(folder, PREFIX + name)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("left\n")
            os.utime(path, (now - age, now - age))
            made[name] = path
        other = os.path.join(repo, "notes-old")
        with open(other, "w", encoding="utf-8") as handle:
            handle.write("mine\n")
        os.utime(other, (now - 3600, now - 3600))
        with mock.patch("decisions.recover._now", return_value=now):
            out = self.ok("render", "--repair")
        self.assertFalse(os.path.exists(made["old"]))
        self.assertFalse(os.path.exists(made["old-draft"]))
        self.assertTrue(os.path.exists(made["young"]))
        self.assertTrue(os.path.exists(made["young-adr"]))
        self.assertTrue(os.path.exists(other))
        self.assertIn("render --repair: removed %s" % PREFIX + "old,", out)
        self.assertIn("decisions/proposed/%sold-draft" % PREFIX, out)
        self.assertIn("render --repair: kept %syoung" % PREFIX, out)
        self.assertIn("decisions/%syoung-adr" % PREFIX, out)
        self.assertNotIn("notes-old", out)
        self.assertNotIn("nothing to repair", out)


class R6Union(Fixture):
    """R6, n297: the log lines a `merge=union` merge wrote twice."""

    def test_r6_on_the_p1_merge(self):
        merged = test_s4f4_format2_writes.P1Union.merged
        code, log, folded, lint, conflicts = merged(self, (10, 3), (5, 10))
        self.assertEqual(conflicts, ["CLAUDE.md", "DECISIONS.md"])
        repo = os.path.dirname(self.decisions)
        test_s4f4_format2_writes.git(repo, "checkout", "--ours", "DECISIONS.md", "CLAUDE.md")
        code, out, err = self.run_cli("render", "--lint")
        self.assertEqual(code, 1, out + err)
        self.assertIn("log.jsonl:4: a second digest line for ADR 10, whose first is line 1; "
                      "the same bytes as line 1, which %s removes" % REPAIR, out)
        out = self.ok("render", "--repair")
        self.assertIn("render --repair: removed log.jsonl:4, the same bytes as line 1", out)
        self.assertEqual(len(self.log()), 3)
        self.ok("render", "--lint")
        self.ok("render", "--check")

    def line(self, number):
        with open(os.path.join(self.decisions, adrlog.LOG), encoding="utf-8") as handle:
            return handle.readlines()[number - 1]

    def put_log(self, lines):
        with open(os.path.join(self.decisions, adrlog.LOG), "w", encoding="utf-8") as handle:
            handle.write("".join(lines))

    def log_bytes(self):
        return read_bytes(os.path.join(self.decisions, adrlog.LOG))

    def test_duplicate_names_physical_lines_after_blanks(self):
        self.ledger("duplicate")
        first = self.line(1)
        self.put_log(["\n", first, " \n", first])
        self.assertIn("log.jsonl:4: a second digest line for ADR 3, whose first is line 2; "
                      "the same bytes as line 2, which %s removes" % REPAIR,
                      adrlog.lint(self.decisions))

    def test_malformed_event_has_its_own_physical_line(self):
        self.ledger("malformed")
        self.put_log([self.line(1), "\n", "[]\n"])
        problems = adrlog.lint(self.decisions)
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith("log.jsonl:3:"), problems)
        self.assertIn("object", problems[0])

    def test_release_and_migration_cite_original_lines(self):
        self.ledger("positions")
        first = self.line(1)
        release = dict(json.loads(first), event="release", status="accepted")
        release.pop("supersedes", None)
        released = json.dumps(release) + "\n"
        migrate = json.dumps(dict(event="migrate", date=TODAY, archive={}, next=4)) + "\n"
        self.put_log(["\n", migrate, first, "\n", released, "\n", released, migrate])
        before = self.log_bytes()
        problems = adrlog.lint(self.decisions)
        self.assertIn("log.jsonl:7: a second release line for ADR 3, whose first is line 5",
                      problems)
        self.assertIn("log.jsonl:8: a second migrate line; the first is line 2", problems)
        self.assertEqual(self.log_bytes(), before)

    def test_r6_a_differing_second_line_stays(self):
        self.ledger("differing")
        first = self.line(1)
        other = first.replace('"date":"%s"' % TODAY, '"date":"2026-12-11"')
        self.assertNotEqual(first, other)
        self.put_log([first, other])
        before = self.log_bytes()
        code, out, err = self.run_cli("render", "--repair")
        self.assertEqual(code, 1, out + err)
        self.assertEqual(self.log_bytes(), before)
        self.assertIn("log.jsonl:2: a second digest line for ADR 3, whose first is line 1", out)
        self.assertNotIn("the same bytes", out)

    def test_r6_a_blank_line(self):
        self.ledger("blank")
        first = self.line(1)
        self.put_log(["\n", first])
        out = self.ok("render", "--repair")
        self.assertIn("render --repair: removed log.jsonl:1, a blank line", out)
        self.assertEqual(self.log_bytes(), first.encode("utf-8"))
        self.ok("render", "--lint")

    def test_r6_unicode_blank_lines(self):
        """R6 (B1): Unicode whitespace lines (`U+0085`, `U+2028`, `U+2029`, `U+00A0`) that
        `adrlog.read` considers blank are removed by `render --repair`, leaving lint clean."""
        for name, blank in (("NEL", "\u0085"), ("LS", "\u2028"),
                            ("PS", "\u2029"), ("NBSP", "\u00a0")):
            with self.subTest(kind=name):
                self.ledger("unicode-blank-%s" % name)
                first = self.line(1)
                self.put_log([blank + "\n", first])
                code, out, err = self.run_cli("render", "--lint")
                self.assertEqual(code, 1, out + err)
                self.assertIn("a blank line", out)
                out = self.ok("render", "--repair")
                self.assertIn("render --repair: removed log.jsonl:1, a blank line", out)
                self.assertNotIn("nothing to repair", out)
                self.assertEqual(self.log_bytes(), first.encode("utf-8"))
                self.ok("render", "--lint")
        with self.subTest(kind="trailing-without-lf"):
            self.ledger("unicode-blank-tail")
            first = self.line(1)
            self.put_log([first, "\u2028"])
            out = self.ok("render", "--repair")
            self.assertIn("render --repair: removed log.jsonl:2, a blank line", out)
            self.assertEqual(self.log_bytes(), first.encode("utf-8"))
            self.ok("render", "--lint")

    def test_r6_a_duplicate_milestone_line_stays(self):
        self.ledger("milestone")
        mark = json.dumps({"event": "milestone-open", "milestone": 1, "date": TODAY,
                           "title": "First"}) + "\n"
        self.put_log([self.line(1), mark, mark])
        before = self.log_bytes()
        out = self.ok("render", "--repair")
        self.assertIn("render --repair: nothing to repair", out)
        self.assertEqual(self.log_bytes(), before)


class Format1(Repo, test_new.Base):
    """R1, R4: format 1 writes no journal, and `render --repair` refuses it."""

    def setUp(self):
        super().setUp()
        shutil.copy(test_new.SAMPLE_QUESTIONS, self.questions)
        side = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, side)
        stub = os.path.join(side, "respeak")
        os.makedirs(os.path.join(stub, "scripts"))
        self.write(os.path.join(stub, "scripts", "respeak-render.sh"), test_ask.STUB)
        self.text = os.path.join(side, "text")
        self.env = {"RESPEAK_ROOT": stub, "STUB_LOG": os.path.join(side, "log"),
                    "STUB_TEXT": self.text}

    def main(self, *argv, env=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env or {}):
            code = decisions.main(list(argv) + ["--ledger", self.ledger], out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def test_r1_r4_format_1(self):
        """No journal path is written by `new`, `answer`, `ask` or `render`, every
        destination of `os.replace` recorded; `render --repair` exits 2 and writes nothing."""
        before = snapshot(self.tmp)
        code, out, err = self.main("render", "--repair")
        self.assertEqual(code, 2, out + err)
        self.assertIn("render: --repair serves a format-2 ledger (ADR 12); nothing written",
                      flat(out + err))
        self.assertEqual(snapshot(self.tmp), before)
        patch, calls = stopping("replace", None)
        with patch:
            for title in ("Pin the interpreter", "Name the gate"):
                argv = list(test_new.PARTS)
                argv[argv.index("--title") + 1] = title
                code, out, err = self.run_cli(*argv)
                self.assertEqual(code, 0, out + err)
            self.commit()
            code, out, err = self.main("answer", "9", "--pick", "pin", "--source", "s",
                                       "--text", "Pin 3.12.", "--area", "Build")
            self.assertEqual(code, 0, out + err)
            blocks = [b.text.replace("The tool runs under 3.12.", "Today the tool runs on 3.12.")
                      for b in decisions.questions.parse(self.read(self.questions)).blocks]
            self.write(self.text, "\n\n".join(blocks) + "\n")
            code, out, err = self.main("ask", env=self.env)
            self.assertEqual(code, 0, out + err)
            code, out, err = self.main("render")
            self.assertEqual(code, 0, out + err)
        written = [os.path.basename(args[1]) for args in calls]
        self.assertIn("OPEN-QUESTIONS.md", written)
        self.assertIn("DECISIONS.md", written)
        self.assertGreaterEqual(written.count("OPEN-QUESTIONS.md"), 3, written)
        self.assertNotIn(JOURNAL, written)
        self.assertFalse(any(name.endswith(JOURNAL) for name in os.listdir(self.tmp)))


class R7Ceilings(Base):
    """R7: the four ceilings, as `tree.CEILINGS` holds them and `describe` reports them."""

    def test_r7_the_four_figures(self):
        figures = {"global": 6144, "hq": 4096, "repo": 3072, "tree": 2048}
        self.assertEqual({name: value[0] for name, value in tree.CEILINGS.items()}, figures)
        self.repo(drafts={})
        found = json.loads(self.ok("describe", "config", "--json"))
        settings = {s["key"]: s for s in found["settings"]}
        for name, figure in figures.items():
            with self.subTest(name=name):
                self.assertEqual(settings["ceiling." + name]["value"], figure)
                self.assertEqual(settings["ceiling." + name]["default"], figure)
