"""Selection from independently registered Git paths. All repositories are temporary."""
import builtins
import io
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from agentik_core import gitguard  # noqa: E402


class RegisteredCheckout(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def git(self, *args):
        env = dict(HOME=str(self.root), PATH=os.environ["PATH"], GIT_CONFIG_NOSYSTEM="1",
                   GIT_AUTHOR_NAME="Test", GIT_COMMITTER_NAME="Test",
                   GIT_AUTHOR_EMAIL="test", GIT_COMMITTER_EMAIL="test")
        subprocess.run(["git", *args], cwd=self.root, env=env, check=True, timeout=20)

    def checkout(self, fmt="sha1", separate=False):
        main = self.root / ("main " + fmt)
        common = self.root / "metadata" if separate else main / ".git"
        option = ["--separate-git-dir=" + str(common)] if separate else []
        self.git("init", "-q", "--template=", "--object-format=" + fmt, *option, main)
        self.git("-C", main, "config", "maintenance.auto", "false")  # no background repack
        self.git("-C", main, "config", "gc.auto", "0")
        self.git("-C", main, "commit", "-q", "--allow-empty", "-m", "fixture")
        return main, common

    def link(self, main, common, name="linked"):
        top = self.root / name
        self.git("-C", main, "worktree", "add", "-q", "--detach", top)
        return top, common / "worktrees" / top.name

    def pair(self, common, top, metadata):
        self.assertEqual(gitguard.registered_checkout(common, top),
                         (os.fsdecode(metadata), os.fsdecode(top)))

    def refused(self, common, top):
        with self.assertRaises(gitguard.RegistrationRefused):
            gitguard.registered_checkout(common, top)

    def test_primary_and_two_linked_checkouts(self):
        for fmt in ("sha1", "sha256"):
            with self.subTest(fmt=fmt):
                main, common = self.checkout(fmt)
                self.pair(common, main, common)
                first, a = self.link(main, common, fmt + "-one")
                second, b = self.link(main, common, fmt + "-two")
                self.pair(common, main, common)
                self.pair(common, first, a)
                self.pair(common, second, b)
                self.refused(a, first)

    def test_runner_created_bare_repository_has_a_linked_working_top(self):
        source, _ = self.checkout()
        common, top = self.root / "repo.git", self.root / "tree"
        self.git("clone", "-q", "--bare", "--local", source, common)
        self.git("--git-dir=" + str(common), "worktree", "add", "-q", "--detach", top)
        self.pair(common, top, common / "worktrees" / "tree")
        self.refused(source / ".git", top)
        self.refused(common, common)

    def test_separate_primary_needs_evidence_but_link_has_a_registration(self):
        main, common = self.checkout(separate=True)
        self.refused(common, main)
        top, metadata = self.link(main, common)
        self.pair(common, top, metadata)
        self.refused(common, main)

    def test_no_association_or_no_metadata(self):
        main, common = self.checkout()
        folder = self.root / "empty"
        folder.mkdir()
        self.refused(common, folder)
        self.refused(folder, main)
        dot = folder / ".git"
        dot.mkdir()
        self.refused(dot, folder)
        self.refused(common, folder)
        self.refused(common, main / "absent")
        self.refused(None, main)
        self.refused(common, None)
        self.refused(common, ".")
        self.refused(".git", main)

    def test_move_then_stale_registration(self):
        main, common = self.checkout()
        top, metadata = self.link(main, common)
        moved = self.root / "moved"
        self.git("-C", main, "worktree", "move", top, moved)
        self.pair(common, moved, metadata)
        top.mkdir()
        self.refused(common, top)
        moved.rename(self.root / "elsewhere")
        self.refused(common, moved)
        self.refused(common, self.root / "elsewhere")

    def test_only_one_backlink_and_it_must_share_the_supplied_common_directory(self):
        main, common = self.checkout()
        top, metadata = self.link(main, common)
        other, second = self.link(main, common, "other")
        backlink = second / "gitdir"
        backlink.write_bytes(os.fsencode(top / ".git") + b"\n")
        self.refused(common, top)
        self.refused(common, other)
        backlink.write_bytes(os.fsencode(main / ".git") + b"\n")
        self.refused(common, main)
        (metadata / "commondir").write_bytes(os.fsencode(self.root) + b"\n")
        self.refused(common, top)
        (metadata / "commondir").unlink()
        self.refused(common, top)

    def test_missing_unreadable_or_invalid_record_cannot_hide_another_match(self):
        main, common = self.checkout()
        top, metadata = self.link(main, common)
        _, second = self.link(main, common, "other")
        backlink = second / "gitdir"
        backlink.unlink()
        self.refused(common, top)
        backlink.write_bytes(b"")
        self.refused(common, top)
        backlink.write_bytes(os.fsencode(top / ".git") + b"\0other\n")
        self.refused(common, top)
        backlink.unlink()
        backlink.symlink_to(metadata / "gitdir")
        self.refused(common, top)
        backlink.unlink()
        backlink.write_bytes(os.fsencode(self.root / "other" / ".git") + b"\n")
        with mock.patch.object(builtins, "open", side_effect=PermissionError):
            self.refused(common, top)

    def test_relative_records_and_aliases_preserve_whitespace(self):
        main, common = self.checkout()
        parent = self.root / " space\ninside \n"
        parent.mkdir()
        top, metadata = self.link(main, common, parent.name + "/linked")
        alias = self.root / "alias"
        alias.symlink_to(top, target_is_directory=True)
        common_alias = self.root / "metadata alias"
        common_alias.symlink_to(common, target_is_directory=True)
        self.pair(common, alias, metadata)
        self.pair(common_alias, top, common_alias / "worktrees" / "linked")
        backlink = metadata / "gitdir"
        backlink.write_bytes(os.fsencode(os.path.relpath(top / ".git", metadata)) + b"\n")
        self.pair(os.fsencode(common), os.fsencode(top), metadata)
        (metadata / "commondir").write_bytes(os.fsencode(common_alias) + b"\n")
        self.pair(common, top, metadata)
        case = parent / "LINKED"
        backlink.write_bytes(os.fsencode(top / ".GIT") + b"\n")
        if case.exists():
            self.pair(common, case, metadata)
        else:
            self.refused(common, top)
            case.mkdir()
            self.refused(common, case)

    def test_nontext_bytes_in_backlink(self):
        main, common = self.checkout()
        top, metadata = self.link(main, common)
        # Some filesystems cannot create this byte name. Map just its stat.
        raw = os.fsencode(top) + b" \xff \n"
        (metadata / "gitdir").write_bytes(raw + b"/.git\n")
        original = os.stat

        def mapped(path):
            return original(top if os.fsencode(path) == raw else path)

        with mock.patch.object(os, "stat", side_effect=mapped):
            self.pair(common, raw, metadata)

    def test_no_directory_lookup_traverses_the_working_pointer(self):
        main, common = self.checkout()
        top, metadata = self.link(main, common)
        pointer = str(top / ".git")
        spelling = str(top / ".GIT")
        alias = str(self.root / "alias")
        original_stat, original_lstat = os.stat, os.lstat
        # Model a folding volume. A second link reaches the pointer by a
        # relative path. No actual link is installed in the checkout.
        links = {pointer: 1, spelling: 1, alias: 2}
        target = top.name + "/.git"

        def checked(path, follow):
            path = os.fsdecode(path)
            for link, number in links.items():
                if path == link and not follow:
                    return os.stat_result((stat.S_IFLNK, number, 0, 1, 0, 0, 0, 0, 0, 0))
                if path == link or path.startswith(link + "/"):
                    if link == alias and target == str(common):
                        return original_stat(target + path[len(link):])
                    raise AssertionError("implicit pointer traversal")
            return (original_stat if follow else original_lstat)(path)

        def readlink(path):
            self.assertEqual(path, alias, "read working pointer")
            return target

        def records(shared, parent):
            (metadata / "commondir").write_bytes(os.fsencode(shared) + b"\n")
            (metadata / "gitdir").write_bytes(os.fsencode(parent) + b"/.git\n")

        with mock.patch.object(os, "lstat", lambda p: checked(p, False)), \
                mock.patch.object(os, "stat", lambda p: checked(p, True)), \
                mock.patch.object(os, "readlink", readlink):
            for source in ("common", "gitdir", "commondir"):
                for path in (pointer, pointer + "/", pointer + "/.", pointer + "/child/..",
                             spelling + "/.", alias, alias + "/child"):
                    with self.subTest(source=source, path=path):
                        records(path if source == "commondir" else "../..",
                                path if source == "gitdir" else top)
                        self.refused(path if source == "common" else common, top)

            # An unrelated alias remains usable. A cycle must terminate.
            target = str(common)
            records(alias + "/.", top)
            self.pair(common, top, metadata)
            target = alias
            self.refused(common, top)

    def test_stale_backlink_parent_replaced_by_a_file(self):
        main, common = self.checkout()
        top, metadata = self.link(main, common)
        _, other = self.link(main, common, "other")
        stale = self.root / "former"
        (other / "gitdir").write_bytes(os.fsencode(stale / "other" / ".git") + b"\n")
        self.pair(common, main, common)
        self.pair(common, top, metadata)
        stale.write_bytes(b"ordinary data\n")
        self.pair(common, main, common)
        self.pair(common, top, metadata)

    def test_no_process_or_pointer_read_even_if_the_pointer_changes(self):
        main, common = self.checkout()
        top, metadata = self.link(main, common)
        pointer = top / ".git"
        pointer.write_bytes(b"ordinary data\n")

        def guarded(function):
            def checked(path, *args, **kwargs):
                if os.fsdecode(path) == str(pointer):
                    raise AssertionError("working pointer read")
                return function(path, *args, **kwargs)
            return checked

        with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("process")), \
                mock.patch.object(builtins, "open", guarded(open)), \
                mock.patch.object(io, "open", guarded(io.open)), \
                mock.patch.object(os, "open", guarded(os.open)):
            with self.assertRaisesRegex(AssertionError, "working pointer"):
                pointer.read_bytes()
            with self.assertRaisesRegex(AssertionError, "process"):
                subprocess.run(["git", "version"])
            self.pair(common, top, metadata)
        pointer.unlink()
        pointer.symlink_to(main / ".git", target_is_directory=True)
        with mock.patch.object(os, "readlink", side_effect=AssertionError):
            self.pair(common, top, metadata)
            self.refused(pointer, top)
            (metadata / "commondir").write_bytes(os.fsencode(pointer) + b"\n")
            self.refused(common, top)
        (metadata / "commondir").write_bytes(b"../..\n")
        shutil.rmtree(metadata)
        self.refused(common, top)
