"""The shared helpers: the bounded child (ADV6-6), the git top, the one-rename write."""

import ast
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

from decisions import common, proc, selector, speak
from decisions.common import Refusal
from tests._timing import scaled
from tests.hermetic import Hermetic


class Dependencies(Hermetic):
    def test_parsers_and_log_do_not_import_verbs(self):
        root = Path(common.__file__).parent
        allowed = {"common", "syntax", "vocab", "adr", "questions", "ledger", "legacy"}
        for name in ("syntax", "questions", "ledger", "adr", "legacy", "adrlog"):
            with self.subTest(module=name):
                source = (root / (name + ".py")).read_text(encoding="utf-8")
                imports = set()
                for node in ast.walk(ast.parse(source)):
                    if isinstance(node, ast.ImportFrom) and node.level:
                        if node.module:
                            imports.add(node.module)
                        else:
                            imports.update(alias.name for alias in node.names)
                self.assertLessEqual(imports, allowed)
                if name == "questions":
                    self.assertNotIn("ledger", imports)


class Bounded(Hermetic):
    """git's child is bounded; a hang is a Refusal, killed as a group."""

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        fake = os.path.join(self.tmp, "bin", "git")
        os.makedirs(os.path.dirname(fake))
        with open(fake, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\nsleep 120\n")
        os.chmod(fake, 0o755)
        self.path = os.path.dirname(fake) + os.pathsep + "/usr/bin:/bin"

    def test_a_hung_git_is_a_refusal(self):
        start = time.monotonic()
        with mock.patch.dict(os.environ, {"PATH": self.path}), \
                mock.patch.object(common, "GIT_TIMEOUT", 1):
            with self.assertRaises(Refusal) as caught:
                common.git_top(self.tmp)
        self.assertLess(time.monotonic() - start, scaled(10))
        self.assertIn("git rev-parse timed out after 1 s", str(caught.exception))

    def test_bounded_returns_the_output(self):
        self.assertEqual(common.bounded(["/bin/echo", "x"], 5), (0, "x\n"))

    def test_bounded_decodes_both_streams(self):
        argv = ["/bin/sh", "-c", r"printf '\377'; printf 'error\r\n' >&2; exit 3"]
        self.assertEqual(common.bounded_err(argv, 5), (3, "\ufffd", "error\n"))

    def test_binary_output_at_limit(self):
        argv = ["/bin/sh", "-c", r"printf '\377\r\n'"]
        self.assertEqual(proc.read_output(argv, 5, limit=3), (0, b"\xff\r\n"))

    def test_prefix_may_end_before_eof(self):
        argv = ["/bin/echo", "long"]
        self.assertEqual(proc.read_output(argv, 5, limit=2, prefix=True), (0, b"lo"))

    def test_complete_reply_must_fit(self):
        with self.assertRaisesRegex(ValueError, "byte limit"):
            proc.read_output(["/bin/echo", "long"], 5, limit=4)

    def test_outside_a_work_tree_is_none(self):
        self.assertIsNone(common.git_top(self.tmp))


class Config(Hermetic):
    def test_selector_and_renderer_respect_worktree_file(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            checkout = root / "checkout"
            sub = checkout / "sub"
            sub.mkdir(parents=True)
            (checkout / ".git").touch()
            (root / speak.CONFIG).mkdir(parents=True)
            with mock.patch.object(speak, "git_top", return_value=str(checkout)) as top:
                self.assertIsNone(selector.respeak_config(sub))
                top.assert_not_called()
                self.assertIsNone(speak.repo_config(sub))
                config = checkout / speak.CONFIG
                config.mkdir(parents=True)
                self.assertEqual(selector.respeak_config(sub), str(config))
                self.assertEqual(speak.repo_config(sub), str(config))

    def test_unrelated_git_top_does_not_expand_search(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / speak.CONFIG).mkdir(parents=True)
            self.assertIsNone(speak.config_under(root / "sub", root / "other"))


class Write(Hermetic):

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_the_mode_survives_and_no_temp_is_left(self):
        path = os.path.join(self.tmp, "f.md")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("old\n")
        os.chmod(path, 0o640)
        common.write_text(path, "new\n")
        self.assertEqual(common.read_text(path), "new\n")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o640)
        self.assertEqual(os.listdir(self.tmp), ["f.md"])

    def test_an_unreadable_file_is_a_refusal(self):
        with self.assertRaises(Refusal):
            common.read_text(os.path.join(self.tmp, "absent.md"))

    def test_create_obeys_umask_without_changing_it(self):
        reference = os.path.join(self.tmp, "reference")
        with open(reference, "xb"):
            pass
        path = os.path.join(self.tmp, "new")
        with mock.patch.object(os, "umask", side_effect=AssertionError):
            common.write_text(path, "hello")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), stat.S_IMODE(os.stat(reference).st_mode))
        self.assertEqual(sorted(os.listdir(self.tmp)), ["new", "reference"])

    def test_unreadable_mode_does_not_default_to_creation_permissions(self):
        with mock.patch.object(os, "stat", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                common.file_mode(os.path.join(self.tmp, "private"))

    def test_mask_denies_directory_search_but_allows_regular_files(self):
        path = os.path.join(self.tmp, "new")
        lib = os.path.dirname(os.path.dirname(common.__file__))
        subprocess.run([sys.executable, "-B", "-c",
                        "import sys; from decisions import common; common.write_text(sys.argv[1], 'x')",
                        path], env={**os.environ, "PYTHONPATH": lib}, umask=0o111, check=True, timeout=10)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o666)
        self.assertEqual(os.listdir(self.tmp), ["new"])


NO_SPACE = 28  # errno.ENOSPC, the full disk a second failure meets
PART_WAY = "the rollback failed part-way"
HELD = re.compile(r"(\S+) holds the new text, (?:its previous text is in ([^\s;]+)|it did not exist "
                  r"before)")
MISSING = re.compile(r"(\S+) is missing, its new text is in ([^\s;]+) and its previous text in "
                     r"([^\s;]+)")


def failing(name, pick, holder=os):
    """`holder.<name>` wrapped to raise ENOSPC at each call `pick(n, args)` accepts, n counted
    from 1; the patch and the list of each call's arguments."""
    real, calls = getattr(holder, name), []

    def wrapped(*args, **kwargs):
        calls.append(args)
        if pick(len(calls), args):
            raise OSError(NO_SPACE, "synthetic %s failure" % name)
        return real(*args, **kwargs)
    return mock.patch.object(holder, name, wrapped), calls


def failing_write(pick):
    """`os.fdopen`'s handles fail their k-th `write` among all of them, as a full disk does."""
    real, calls = os.fdopen, []

    class Handle:
        def __init__(self, handle):
            self._handle = handle

        def write(self, data):
            calls.append(data)
            if pick(len(calls), (data,)):
                raise OSError(NO_SPACE, "synthetic write failure")
            return self._handle.write(data)

        def __getattr__(self, name):
            return getattr(self._handle, name)

        def __enter__(self):
            self._handle.__enter__()
            return self

        def __exit__(self, *exc):
            return self._handle.__exit__(*exc)

    def wrapped(*args, **kwargs):
        return Handle(real(*args, **kwargs))
    return mock.patch.object(os, "fdopen", wrapped), calls


class RollBack(Hermetic):
    """Row 283: a failed write of several files restores by rename and keeps its evidence until
    the rollback is whole (R1 to R6), on both paths: `journal` None and a format-2 journal."""

    OLD = {"c.md": None, "a.md": (b"a old\n", 0o640), "b.md": (b"b old\n", 0o600)}
    NEW = {"c.md": "c new\n", "a.md": "a new\n", "b.md": "b new\n"}
    ORDER = ("c.md", "a.md", "b.md")  # the new file first, so a rollback meets it

    def setUp(self):
        super().setUp()
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.runs = 0

    def fresh(self):
        """A new folder holding OLD; its path."""
        self.runs += 1
        folder = os.path.join(self.tmp, "run-%d" % self.runs)
        os.makedirs(folder)
        for name, old in self.OLD.items():
            if old is not None:
                path = os.path.join(folder, name)
                with open(path, "wb") as handle:
                    handle.write(old[0])
                os.chmod(path, old[1])
        return folder

    def write(self, folder, journal, patches=()):
        """`commit_texts` of NEW in ORDER under `patches`; the Refusal's text, or None."""
        texts = [(os.path.join(folder, name), self.NEW[name]) for name in self.ORDER]
        journal_path = os.path.join(folder, ".new.journal") if journal else None
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            self.raised = None
            try:
                common.commit_texts(texts, journal=journal_path)
            except Refusal as exc:  # fix 1 R1: a PartWritten is caught as a Refusal
                self.raised = exc
                return str(exc)
        return None

    def calls_of(self, journal, name, holder=os):
        """The calls of `holder.<name>` a whole write makes."""
        patch, calls = failing(name, lambda n, args: False, holder)
        self.assertIsNone(self.write(self.fresh(), journal, [patch]))
        return len(calls)

    def judge(self, folder, said, journal):
        """R2, R3, R4: no file empty or part-written; a Refusal that says no more than an
        `unwritable` leaves every file as it was and no other file; one that says part-way
        names each file that holds the new text and a kept copy of its previous bytes and
        mode, and with a journal leaves it naming a write the repair can complete."""
        self.assertIsNotNone(said)
        self.assertIn(": unwritable: ", said)
        # fix 1 R1: a PartWritten where a file holds the new text or is missing, only there
        self.assertEqual(isinstance(self.raised, common.PartWritten), PART_WAY in said, said)
        listing = set(os.listdir(folder))
        for name, old in self.OLD.items():
            path = os.path.join(folder, name)
            if os.path.lexists(path):
                with open(path, "rb") as handle:
                    found = handle.read()
                self.assertIn(found, ((old or (None,))[0], self.NEW[name].encode()), said)
        left = {os.path.join(folder, name) for name in listing if name.startswith(".decisions-")}
        journal_path = os.path.join(folder, ".new.journal")
        if PART_WAY not in said:
            for name, old in self.OLD.items():
                path = os.path.join(folder, name)
                if old is None:
                    self.assertFalse(os.path.lexists(path), said)
                else:
                    with open(path, "rb") as handle:
                        self.assertEqual(handle.read(), old[0], said)
                    self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), old[1], said)
            self.assertEqual(listing, {n for n, old in self.OLD.items() if old}, said)
            return
        held = {path: kept for path, kept in HELD.findall(said)}
        missing = {path: (temp, kept) for path, temp, kept in MISSING.findall(said)}
        self.assertTrue(held or missing, said)
        self.assertTrue(journal or not missing, said)
        # fix 1 R5: the removal of kept copies is said only where one is kept
        self.assertEqual("remove each kept copy" in said, any(held.values()) or bool(missing),
                         said)
        for name, old in self.OLD.items():
            path = os.path.join(folder, name)
            if path in held:
                with open(path, "rb") as handle:
                    self.assertEqual(handle.read(), self.NEW[name].encode(), said)
                if old is None:
                    self.assertEqual(held[path], "", said)
                    continue
                kept = held[path]
                self.assertFalse(os.path.basename(kept).startswith(".decisions-"), said)
                self.assertEqual(os.path.dirname(kept), folder)
                with open(kept, "rb") as handle:
                    self.assertEqual(handle.read(), old[0], said)
                self.assertEqual(stat.S_IMODE(os.stat(kept).st_mode), old[1], said)
            elif path in missing:
                # R4: a restoring rename and the rename back both failed; the journal's
                # temp holds the new bytes, which the repair puts in place
                self.assertFalse(os.path.lexists(path), said)
                temp, kept = missing[path]
                self.assertIn("`cp -p %s %s`" % (temp, path), said)  # fix 1 R6
                with open(temp, "rb") as handle:
                    self.assertEqual(handle.read(), self.NEW[name].encode(), said)
                with open(kept, "rb") as handle:
                    self.assertEqual(handle.read(), old[0], said)
                self.assertEqual(stat.S_IMODE(os.stat(kept).st_mode), old[1], said)
            elif old is None:
                self.assertFalse(os.path.lexists(path), said)
            else:
                with open(path, "rb") as handle:
                    self.assertEqual(handle.read(), old[0], said)
        kept = {os.path.basename(kept) for kept in held.values() if kept} | \
            {os.path.basename(kept) for _temp, kept in missing.values()}
        there = {name for name in self.ORDER if os.path.lexists(os.path.join(folder, name))}
        others = {name for name in listing if not name.startswith(".decisions-")}
        if not journal:
            self.assertEqual(left, set(), said)
            self.assertEqual(others, there | kept, said)
            return
        self.assertIn(journal_path, said)
        self.assertIn("render --repair", said)
        with open(journal_path, encoding="utf-8") as handle:
            entries = json.load(handle)["files"]
        named = set()
        for entry in entries:
            target, temp = entry["target"], entry["temp"]
            with open(target, "rb") if os.path.lexists(target) else io.BytesIO() as handle:
                done = hashlib.sha256(handle.read()).hexdigest() == entry["sha256"]
            if os.path.lexists(temp):
                named.add(temp)
                with open(temp, "rb") as handle:
                    self.assertEqual(hashlib.sha256(handle.read()).hexdigest(), entry["sha256"])
            else:
                self.assertTrue(done, "%s: neither it nor its temp holds the new text" % target)
        self.assertEqual(left, named, said)
        self.assertEqual(others, there | kept | {".new.journal"}, said)

    def test_a_failure_at_each_staging_step_replaces_nothing(self):
        """R1: each temp file made, written and fsynced, the journal's among them, and the
        journal's rename: a failure at any leaves every file as it was and no temp file."""
        for journal in (False, True):
            steps = [("mkstemp", k, failing("mkstemp", lambda n, a, k=k: n == k, tempfile)[0])
                     for k in range(1, self.calls_of(journal, "mkstemp", tempfile) + 1)]
            steps += [("fsync", k, failing("fsync", lambda n, a, k=k: n == k)[0])
                      for k in range(1, self.calls_of(journal, "fsync") + 1)]
            patch, writes = failing_write(lambda n, a: False)
            self.assertIsNone(self.write(self.fresh(), journal, [patch]))
            steps += [("write", k, failing_write(lambda n, a, k=k: n == k)[0])
                      for k in range(1, len(writes) + 1)]
            if journal:
                steps.append(("the journal's rename", 1, failing(
                    "replace", lambda n, a: a[1].endswith(".new.journal"))[0]))
            self.assertGreaterEqual(len(steps), 12 if journal else 10)
            for name, k, patch in steps:
                with self.subTest(journal=journal, step=name, k=k):
                    folder = self.fresh()
                    said = self.write(folder, journal, [patch])
                    if said is None:  # the journal folder's fsync, which a system may lack
                        self.assertEqual(name, "fsync")
                        self.assertEqual(sorted(os.listdir(folder)), sorted(self.ORDER))
                        continue
                    self.assertNotIn(PART_WAY, said)
                    self.judge(folder, said, journal)

    def restores(self, folder, fail, restore_fails, aside_fails=(), back_fails=()):
        """Patches: the replacement of `fail` fails; the restoring rename of each name in
        `restore_fails` fails (for the file that was new, its removal: an unlink, or with a
        journal the rename aside). With a journal, each file is first renamed aside to its
        temp name, which fails for each of `aside_fails`, and where its restoring rename
        fails it is renamed back, which fails for each of `back_fails`."""
        paths = {os.path.join(folder, name): name for name in self.ORDER}
        aside = set(aside_fails) | {name for name in restore_fails if self.OLD[name] is None}
        seen = []

        def replace(n, args):
            if paths.get(os.fspath(args[0])) in aside:
                return True
            name = paths.get(os.fspath(args[1]))
            if name is None:
                return False
            seen.append(name)
            count = seen.count(name)
            return (count == 1 and name == fail) or (count == 2 and name in restore_fails) \
                or (count == 3 and name in back_fails)

        def unlink(n, args):
            return paths.get(os.fspath(args[0])) in restore_fails
        return [failing("replace", replace)[0], failing("unlink", unlink)[0]]

    def test_a_failed_replacement_with_each_failed_restoration(self):
        """R2, R3, R4: the k-th replacement fails, then any set of the restoring renames."""
        for journal in (False, True):
            for k, fail in enumerate(self.ORDER):
                earlier = self.ORDER[:k]
                for mask in range(2 ** len(earlier)):
                    broken = [name for bit, name in enumerate(earlier) if mask >> bit & 1]
                    with self.subTest(journal=journal, fail=fail, restore_fails=broken):
                        folder = self.fresh()
                        said = self.write(folder, journal, self.restores(folder, fail, broken))
                        self.judge(folder, said, journal)
                        self.assertEqual(PART_WAY in said, bool(broken), said)
                        self.assertTrue(said.startswith(os.path.join(folder, fail)), said)

    def test_a_file_that_cannot_be_renamed_aside_stays_new(self):
        """R4: with a journal, a file whose new bytes cannot be renamed aside to the journal's
        temp name for them is left new, so the journal stays whole and the repair can
        complete it."""
        folder = self.fresh()
        said = self.write(folder, True, self.restores(folder, "b.md", (), ("a.md",)))
        self.assertIn(PART_WAY, said)
        self.judge(folder, said, True)
        self.assertIn(os.path.join(folder, "a.md") + " holds the new text", said)
        self.assertNotIn("c.md", said.split(PART_WAY)[1])

    def test_a_restoration_and_the_rename_back_that_both_fail(self):
        """R3, R4: with a journal, the file is missing, its new bytes lie at the journal's
        temp name and its previous bytes in a kept copy, and the Refusal says so."""
        folder = self.fresh()
        said = self.write(folder, True, self.restores(folder, "b.md", ("a.md",), (),
                                                       ("a.md",)))
        self.assertIn(os.path.join(folder, "a.md") + " is missing", said)
        self.judge(folder, said, True)

    def test_a_journal_that_cannot_be_removed_after_a_whole_rollback(self):
        """Fix 1 R7: every file is restored, but the journal's unlink fails: a Refusal, not a
        PartWritten, that says so and names the repair; each file holds its previous bytes and
        mode, and the journal stays with every temp it names, so the repair could complete."""
        folder = self.fresh()
        journal = os.path.join(folder, ".new.journal")
        patches = [failing("replace", lambda n, a: os.fspath(a[1]) == os.path.join(
                       folder, "b.md"))[0],
                   failing("unlink", lambda n, a: os.fspath(a[0]) == journal)[0]]
        said = self.write(folder, True, patches)
        self.assertIsNotNone(said)
        self.assertNotIsInstance(self.raised, common.PartWritten)
        self.assertNotIn(PART_WAY, said)
        self.assertIn("every file holds its previous text, but the journal %s cannot be "
                      "removed" % journal, said)
        self.assertIn("render --repair", said)
        self.assertIn("remove it by hand to keep the previous text", said)
        for name, old in self.OLD.items():
            path = os.path.join(folder, name)
            if old is None:
                self.assertFalse(os.path.lexists(path), said)
                continue
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), old[0], said)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), old[1], said)
        self.assertTrue(os.path.isfile(journal), said)
        with open(journal, encoding="utf-8") as handle:
            entries = json.load(handle)["files"]
        self.assertEqual(len(entries), len(self.ORDER))
        for entry in entries:
            with open(entry["temp"], "rb") as handle:
                self.assertEqual(hashlib.sha256(handle.read()).hexdigest(), entry["sha256"])
        self.assertEqual([n for n in os.listdir(folder) if n.startswith(".previous-")], [])

    def test_a_link_as_a_target_stays_a_link(self):
        """R2: a target written through a link is restored through it."""
        for journal in (False, True):
            for broken in ((), ("a.md",)):
                with self.subTest(journal=journal, restore_fails=broken):
                    folder = self.fresh()
                    link = os.path.join(folder, "link.md")
                    os.symlink("a.md", link)
                    texts = [(link, "a new\n"), (os.path.join(folder, "b.md"), "b new\n")]
                    patches = self.restores(folder, "b.md", broken)
                    with contextlib.ExitStack() as stack:
                        for patch in patches:
                            stack.enter_context(patch)
                        with self.assertRaises(Refusal) as caught:
                            common.commit_texts(texts, journal=os.path.join(
                                folder, ".new.journal") if journal else None)
                    self.assertTrue(os.path.islink(link))
                    with open(link, "rb") as handle:
                        self.assertEqual(handle.read(), b"a new\n" if broken else b"a old\n")
                    self.assertEqual(PART_WAY in str(caught.exception), bool(broken))
                    self.assertEqual(stat.S_IMODE(os.stat(link).st_mode), 0o640)

    def test_two_targets_that_are_one_file_are_refused(self):
        """R5: by path, by a spelling of it and by a symbolic link; nothing written. A hard
        link is two names that each rename parts, as before (test_linked_agents_md)."""
        folder = self.fresh()
        a = os.path.join(folder, "a.md")
        os.symlink("a.md", os.path.join(folder, "soft.md"))
        os.link(a, os.path.join(folder, "hard.md"))
        before = sorted(os.listdir(folder))
        for other in (a, os.path.join(folder, ".", "a.md"), os.path.join(folder, "soft.md")):
            for journal in (None, os.path.join(folder, ".new.journal")):
                with self.subTest(other=other, journal=journal):
                    with self.assertRaises(Refusal) as caught:
                        common.commit_texts([(a, "one\n"), (os.path.join(folder, "b.md"), "b\n"),
                                             (other, "two\n")], journal=journal)
                    self.assertIn("one file", str(caught.exception))
                    self.assertIn("nothing written", str(caught.exception))
                    self.assertEqual(sorted(os.listdir(folder)), before)
                    with open(a, "rb") as handle:
                        self.assertEqual(handle.read(), b"a old\n")

    def test_a_whole_write_and_a_whole_rollback_leave_no_other_file(self):
        """R6: the bytes, the modes and the folder as on the base."""
        for journal in (False, True):
            with self.subTest(journal=journal):
                folder = self.fresh()
                self.assertIsNone(self.write(folder, journal))
                self.assertEqual(sorted(os.listdir(folder)), sorted(self.ORDER))
                for name in self.ORDER:
                    with open(os.path.join(folder, name), encoding="utf-8") as handle:
                        self.assertEqual(handle.read(), self.NEW[name])
                self.assertEqual(stat.S_IMODE(os.stat(os.path.join(folder, "a.md")).st_mode), 0o640)
                folder = self.fresh()
                said = self.write(folder, journal, self.restores(folder, "b.md", ()))
                self.assertEqual(said, "%s: unwritable: [Errno 28] synthetic replace failure"
                                 % os.path.join(folder, "b.md"))
                self.judge(folder, said, journal)

    def test_the_probe_of_the_line(self):
        """The line's probe, on both paths: a failed second rename and a failed restoring
        write leave no empty file, and a mixed pair only with its evidence."""
        for logged in (False, True):
            with self.subTest(logged=logged):
                folder = self.fresh()
                first, second = os.path.join(folder, "a.md"), os.path.join(folder, "b.md")
                log = os.path.join(folder, ".new.journal")
                rename, opened = os.replace, open

                def publish(src, dst, *args, **kwargs):
                    if os.fspath(dst) == second:
                        raise OSError(NO_SPACE, "synthetic rename failure")
                    return rename(src, dst, *args, **kwargs)

                def restore(path, mode="r", *args, **kwargs):
                    handle = opened(path, mode, *args, **kwargs)
                    if mode == "wb" and os.fspath(path) == first:
                        def fail(data):
                            raise OSError(NO_SPACE, "synthetic restore failure")
                        handle.write = fail
                    return handle
                with mock.patch.object(common.os, "replace", publish), \
                        mock.patch.object(common, "open", restore, create=True):
                    with self.assertRaises(Refusal):
                        common.commit_texts([(first, "next"), (second, "changed")],
                                            journal=log if logged else None)
                with open(first, "rb") as one, open(second, "rb") as two:
                    pair = one.read(), two.read()
                self.assertTrue(all(pair), pair)
                self.assertTrue(pair == (b"a old\n", b"b old\n") or os.path.exists(log), pair)
