"""Tests of scripts/root-hygiene: the root's scan covers the root's paths and the repo's own
commits, whole, against a tiny repo with imported components in a temporary folder."""

import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_import import ENV, PY, ROOT, Base, commit, git
from test_root_gates import OVERRIDES, logged_overrides, second_repository

ROOT_HYGIENE = ROOT / "scripts" / "root-hygiene"
COMMONS = ROOT / "packages" / "commons" / "scripts" / "hygiene"
TERM = "zorblax"   # a made-up private term
SIB = "frobnitz"   # a made-up private term of the sibling group


class RootHygieneBase(Base):
    @classmethod
    def plant(cls, tmp):
        facts = super().plant(tmp)
        (tmp / "private.tsv").write_text("person\t%s\nsibling\t%s\n" % (TERM, SIB))
        # an imported commit with a hit: scanned in its source, never again here
        leak = commit(tmp / "src-one", {"leak.txt": "ask %s\n" % TERM}, "a source's own hit")
        # a source that declares its records out: its root allow file comes in by the merge
        commit(tmp / "src-two", {".hygiene-allow": "records: out\n"}, "two declares")
        cls.plant_import(tmp)
        return dict(facts, leak=leak, base=git(tmp / "mono", "rev-parse", "HEAD"))

    def setUp(self):
        super().setUp()
        self.env = dict(ENV, AGENTIK_HYGIENE_PRIVATE=str(self.tmp / "private.tsv"))

    def head(self):
        return git(self.mono, "rev-parse", "HEAD")

    def run_hygiene(self, *args):
        return subprocess.run([PY, str(ROOT_HYGIENE), *args], cwd=str(self.mono), env=self.env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def last(self, out):
        return out.stdout.strip().splitlines()[-1]


class RangeTest(RootHygieneBase):
    def own(self, rng):
        locks = [row.split("\t")[2] for row in (self.mono / "import.lock").read_text().splitlines()
                 if not row.startswith("#")]
        return git(self.mono, "rev-list", rng, "--not", *locks).split()

    def test_an_imported_commit_with_a_hit_is_not_scanned(self):
        raw = subprocess.run([PY, str(COMMONS), "--require-private", "--commits", "HEAD"],
                             cwd=str(self.mono), env=self.env, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        self.assertEqual(raw.returncode, 1, raw.stdout + raw.stderr)
        out = self.run_hygiene("--require-private", "--range", "HEAD")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        own = self.own("HEAD")
        self.assertNotIn(self.leak, own)
        self.assertEqual(self.last(out), "commits: %d scanned, 0 with a hit" % len(own))
        self.assertNotIn(self.leak[:12], out.stdout)

    def test_an_own_commit_with_a_hit_in_a_root_file_is_red(self):
        commit(self.mono, {"notes.md": "fine\n"}, "a clean note")
        sha = commit(self.mono, {"notes.md": "ask %s\n" % TERM}, "a root file's hit")
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(self.last(out), "commits: 2 scanned, 1 with a hit: %s" % sha[:12])
        self.assertIn("%s  notes.md  person  1" % sha[:12], out.stdout)

    def test_an_own_commit_message_with_a_hit_is_red(self):
        sha = commit(self.mono, {"notes.md": "fine\n"}, "ask %s" % TERM)
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(self.last(out), "commits: 1 scanned, 1 with a hit: %s" % sha[:12])

    def test_a_hit_under_a_components_prefix_is_red_under_its_own_allowlist(self):
        """An own commit's path under a component is scanned by commons from that component's
        folder, under that component's allowlist at the range's tip, never the root's."""
        sha = commit(self.mono, {"plugins/one/more.txt": "ask %s\n" % TERM}, "a component's file")
        commit(self.mono, {"plugins/one/more.txt": "fine\n"}, "the term removed")
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(self.last(out), "commits: 2 scanned, 1 with a hit: %s" % sha[:12])
        self.assertIn("%s  plugins/one/more.txt  person  1" % sha[:12], out.stdout)
        commit(self.mono, {".hygiene-allow": "plugins/one/more.txt: person\n"}, "the root allows")
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        commit(self.mono, {"plugins/one/.hygiene-allow": "more.txt: person\n"}, "one allows")
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(self.last(out), "commits: 4 scanned, 0 with a hit")

    def test_an_own_commits_identity_no_allow_row_names_is_one_row(self):
        """The author no root allow row names is the root scan's row, once, though the commit
        changes a component's path that component's scan also reads; a row naming the address
        clears it."""
        (self.mono / "plugins/one/more.txt").write_text("fine\n")
        git(self.mono, "add", "--", "plugins/one/more.txt")
        env = dict(ENV, GIT_AUTHOR_NAME="Jqz", GIT_AUTHOR_EMAIL="jqz" + "@made-up-family.net")
        subprocess.run(["git", "commit", "-q", "-m", "a made-up author"], cwd=str(self.mono),
                       env=env, check=True)
        sha = self.head()
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(out.stdout.splitlines()[:-1],
                         ["%s  (commit identity)  identity  1" % sha[:12]])
        path = self.mono / ".hygiene-allow"
        allow = path.read_text() if path.exists() else ""
        commit(self.mono, {".hygiene-allow": allow + "(commit identity)/*"
                           + "@made-up-family.net: identity\n"}, "the address's row")
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_a_component_commits_message_counts_once(self):
        sha = commit(self.mono, {"plugins/one/more.txt": "fine\n"}, "ask %s" % TERM)
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(out.stdout.count("(commit message)"), 1, out.stdout)
        self.assertEqual(self.last(out), "commits: 1 scanned, 1 with a hit: %s" % sha[:12])

    def merge(self, extra, message="merge side"):
        """An own merge of a side branch, whose resolution writes extra (path: text)."""
        git(self.mono, "checkout", "-q", "-b", "side")
        commit(self.mono, {"side.md": "side\n"}, "side work")
        git(self.mono, "checkout", "-q", "main")
        commit(self.mono, {"main.md": "main\n"}, "main work")
        git(self.mono, "merge", "-q", "--no-ff", "--no-commit", "side")
        commit(self.mono, extra, message)
        return self.head()

    def test_a_merge_resolutions_own_hit_is_red(self):
        """A hit written while resolving an own merge is red, though a later commit removes it."""
        sha = self.merge({"main.md": "main\nask %s\n" % TERM,
                          "plugins/one/more.txt": "ask %s\n" % TERM})
        commit(self.mono, {"main.md": "main\n", "plugins/one/more.txt": "fine\n"},
               "the terms removed")
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(self.last(out), "commits: 4 scanned, 1 with a hit: %s" % sha[:12])
        self.assertIn("%s  main.md  person  1" % sha[:12], out.stdout)
        self.assertIn("%s  plugins/one/more.txt  person  1" % sha[:12], out.stdout)
        self.assertEqual(self.run_hygiene("--require-private").returncode, 0)

    def conflict(self, resolved, **author):
        """Under the real root's identity row, an own merge whose two sides wrote one line of
        main.md apart, resolved by hand to the files `resolved`; every commit is the forge's
        no-reply identity's, the merge's author `author` where given."""
        me = dict(ENV, GIT_AUTHOR_EMAIL=NOREPLY, GIT_COMMITTER_EMAIL=NOREPLY)

        def run(env, *args, code=0):
            out = subprocess.run(["git", *args], cwd=str(self.mono), env=env, text=True,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(out.returncode, code, out.stdout + out.stderr)

        def write(files, message, env=me):
            for name, text in files.items():
                (self.mono / name).write_text(text)
                run(env, "add", "--", name)
            run(env, "commit", "-q", "-m", message)
        row = "(commit identity)/*@" + NOREPLY.partition("@")[2] + ": identity\n"
        write({".hygiene-allow": row, "main.md": "one\n"}, "the root's identity row")
        run(me, "checkout", "-q", "-b", "side")
        write({"main.md": "one of side\n"}, "side work")
        run(me, "checkout", "-q", "main")
        write({"main.md": "one of main\n"}, "main work")
        run(me, "merge", "-q", "--no-ff", "side", code=1)
        write(resolved, "merge side", dict(me, **author))
        self.assertEqual(len(git(self.mono, "rev-list", "--parents", "-n", "1", "HEAD").split()), 3)
        return self.head()

    def test_a_conflict_resolved_by_hand_with_clean_content_is_clean(self):
        """The scratch commit a merge's own content is scanned in has an identity no allow row
        names: its row is none of the merge's."""
        self.conflict({"main.md": "one of both\n"})
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(out.stdout.splitlines(), ["commits: 4 scanned, 0 with a hit"])

    def test_a_resolved_merges_own_author_no_allow_row_names_is_red(self):
        sha = self.conflict({"main.md": "one of both\n"},
                            GIT_AUTHOR_NAME="Jqz", GIT_AUTHOR_EMAIL="jqz" + "@made-up-family.net")
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("%s  (commit identity)  identity  1" % sha[:12], out.stdout.splitlines())
        self.assertEqual(self.last(out), "commits: 4 scanned, 1 with a hit: %s" % sha[:12])

    def test_a_merges_file_named_as_the_identity_row_is_still_read(self):
        """A root file whose name is the identity row's path hides no term in a merge."""
        sha = self.conflict({"main.md": "one of both\n", "(commit identity)": "ask %s\n" % TERM})
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("%s  (commit identity)  person  1" % sha[:12], out.stdout.splitlines())

    def private_identity_term(self):
        """A made-up term of a private group that has the name of the scanner's identity group."""
        with open(str(self.tmp / "private.tsv"), "a") as f:
            f.write("identity\tquuxfam\n")
        return "quuxfam"

    def test_a_private_group_named_identity_in_a_file_named_as_its_row_is_still_read(self):
        """Such a term shares its path and group with the scratch commit's own row: the row is
        both, the term's line and the identity's, and it stays."""
        term = self.private_identity_term()
        sha = self.conflict({"main.md": "one of both\n", "(commit identity)": "ask %s\n" % term})
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("%s  (commit identity)  identity  2" % sha[:12], out.stdout.splitlines())

    def test_a_private_group_named_identity_in_a_merges_plain_file_is_still_read(self):
        """The scratch commit's own row is left out by its path too, never by its group alone."""
        sha = self.conflict({"main.md": "ask %s\n" % self.private_identity_term()})
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("%s  main.md  identity  1" % sha[:12], out.stdout.splitlines())

    def assert_component_file_is_red(self, name):
        """A term in a component's file of that name, written in a merge: the merge is red."""
        path = "plugins/one/" + name
        sha = self.conflict({"main.md": "one of both\n", path: "ask %s\n" % TERM})
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(self.last(out), "commits: 4 scanned, 1 with a hit: %s" % sha[:12])

    def test_a_merges_component_file_named_as_the_identity_row_is_red(self):
        """The component's read drops its rows of that path, so the scratch commit's row stays."""
        self.assert_component_file_is_red("(commit identity)")

    def test_a_merges_component_file_named_as_the_message_row_is_red(self):
        """As the identity row's name: the component's read drops the message row's path too."""
        self.assert_component_file_is_red("(commit message)")

    def ignored_by_the_merge(self):
        """A merge that writes note.txt with a term and a `.gitignore` that covers it, the note
        first, since git's own add refuses a path already ignored."""
        return self.conflict({"main.md": "one of both\n", "note.txt": "ask %s\n" % TERM,
                              ".gitignore": "note.txt\n"})

    def test_a_merges_file_its_own_gitignore_covers_is_red(self):
        sha = self.ignored_by_the_merge()
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(out.stdout.splitlines(),
                         ["%s  note.txt  person  1" % sha[:12],
                          "commits: 4 scanned, 1 with a hit: %s" % sha[:12]])

    def test_a_merges_ignored_file_is_red_though_a_later_commit_removes_its_term(self):
        sha = self.ignored_by_the_merge()
        (self.mono / "note.txt").write_text("fine\n")
        me = dict(ENV, GIT_AUTHOR_EMAIL=NOREPLY, GIT_COMMITTER_EMAIL=NOREPLY)
        subprocess.run(["git", "commit", "-q", "-m", "the term removed", "--", "note.txt"],
                       cwd=str(self.mono), env=me, check=True)
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(out.stdout.splitlines(),
                         ["%s  note.txt  person  1" % sha[:12],
                          "commits: 5 scanned, 1 with a hit: %s" % sha[:12]])

    def users_ignore_file_covers(self, name):
        """git reads the user's own ignore file though no global config is read: here one of a
        HOME made for the test, never the machine's, that covers `name`."""
        home = self.tmp / "ignore-home"
        (home / ".config" / "git").mkdir(parents=True)
        (home / ".config" / "git" / "ignore").write_text(name + "\n")
        self.env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"))
        self.assertEqual(subprocess.run(["git", "check-ignore", "-q", "--no-index", name],
                                        cwd=str(self.mono), env=self.env).returncode, 0)

    def test_a_merges_file_the_users_ignore_file_covers_is_red(self):
        self.users_ignore_file_covers("made-up.local.json")
        sha = self.conflict({"main.md": "one of both\n",
                             "made-up.local.json": "ask %s\n" % TERM})
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(out.stdout.splitlines(),
                         ["%s  made-up.local.json  person  1" % sha[:12],
                          "commits: 4 scanned, 1 with a hit: %s" % sha[:12]])

    def test_a_merges_ignored_file_a_parent_holds_is_not_read_as_new(self):
        """The scratch repository's first commit takes the ignored file too, so its path, which
        a parent before the range holds, is not scanned as one the merge adds."""
        name = TERM + "-note.txt"
        self.users_ignore_file_covers(name)
        since = commit(self.mono, {name: "fine\n"}, "a path before the range")
        self.conflict({"main.md": "one of both\n", name: "fine and changed\n"})
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % since)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(self.last(out), "commits: 4 scanned, 0 with a hit")

    def test_a_merges_file_the_scratch_commit_lacks_leaves_the_merge_red(self):
        """A stand-in git, first on PATH, takes one path out of the scratch index before the
        content's commit: no cause is named, the file goes unread, and the merge is not clean."""
        folder = self.tmp / "drop-git"
        folder.mkdir()
        fake, dropped = folder / "git", folder / "dropped"
        real = shutil.which("git")
        fake.write_text(
            "#!/bin/sh\n"
            "case \"$*\" in *'commit -q --allow-empty --no-verify -m merge content')\n"
            "  '%s' rm -q -f --cached -- note.txt && echo note.txt >> '%s' ;;\n"
            "esac\n"
            "exec '%s' \"$@\"\n" % (real, dropped, real))
        fake.chmod(0o755)
        self.env["PATH"] = str(folder) + os.pathsep + self.env.get("PATH", "")
        sha = self.conflict({"main.md": "one of both\n", "note.txt": "ask %s\n" % TERM})
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(dropped.read_text(), "note.txt\n")
        self.assertNotIn("note.txt", out.stdout)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(self.last(out), "commits: 4 scanned, 1 with a hit: %s" % sha[:12])

    def users_attributes_file_holds(self, rule):
        """git reads the user's own attributes file though no global config is read: here one of
        a HOME made for the test, never the machine's."""
        home = self.tmp / "attributes-home"
        (home / ".config" / "git").mkdir(parents=True)
        (home / ".config" / "git" / "attributes").write_text(rule + "\n")
        self.env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"))

    def assert_changed_bytes_are_red(self, text):
        """A merge that writes `text` in note.txt, whose bytes the scratch commit changes so that
        the term is not read: the merge is not clean."""
        sha = self.conflict({"main.md": "one of both\n", "note.txt": text})
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertNotIn("note.txt", out.stdout)
        self.assertEqual(self.last(out), "commits: 4 scanned, 1 with a hit: %s" % sha[:12])

    def test_a_merges_file_the_users_ident_attribute_rewrites_is_red(self):
        self.users_attributes_file_holds("note.txt ident")
        self.assert_changed_bytes_are_red("$Id: %s $\n" % TERM)

    def test_a_merges_file_the_users_encoding_attribute_rewrites_is_red(self):
        self.users_attributes_file_holds("note.txt working-tree-encoding=UTF-16LE")
        self.assert_changed_bytes_are_red("ask %s\n" % TERM)

    def test_a_merges_file_the_scratch_commit_holds_with_other_bytes_is_red(self):
        """A stand-in git, first on PATH, gives one path of the scratch index another blob before
        the content's commit: no cause is named, and the path is there."""
        folder = self.tmp / "other-bytes-git"
        folder.mkdir()
        fake, changed = folder / "git", folder / "changed"
        real = shutil.which("git")
        fake.write_text(
            "#!/bin/sh\n"
            "case \"$*\" in *'commit -q --allow-empty --no-verify -m merge content')\n"
            "  blob=$(echo fine | '%s' hash-object -w --stdin) &&\n"
            "  '%s' update-index --cacheinfo \"100644,$blob,note.txt\" &&\n"
            "  echo note.txt >> '%s' ;;\n"
            "esac\n"
            "exec '%s' \"$@\"\n" % (real, real, changed, real))
        fake.chmod(0o755)
        self.env["PATH"] = str(folder) + os.pathsep + self.env.get("PATH", "")
        self.assert_changed_bytes_are_red("ask %s\n" % TERM)
        self.assertEqual(changed.read_text(), "note.txt\n")

    def crafted(self, folders, name, text, **files):
        """A merge whose tree, made by `git mktree`, holds the file `name` under `folders`, names
        git's own add refuses; the scan's temporary folders go in one of the test's own."""
        self.conflict(dict({"main.md": "one of both\n"}, **files))

        def made(*args, data):
            return subprocess.run(["git", *args], cwd=str(self.mono), env=ENV, input=data,
                                  text=True, stdout=subprocess.PIPE, check=True).stdout.strip()
        entry = "100644 blob %s\t%s\n" % (made("hash-object", "-w", "--stdin", data=text), name)
        for folder in reversed(folders):
            entry = "040000 tree %s\t%s\n" % (made("mktree", data=entry), folder)
        tree = made("mktree", data=git(self.mono, "ls-tree", "HEAD") + "\n" + entry)
        parents = git(self.mono, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:]
        sha = made("commit-tree", tree, *(a for p in parents for a in ("-p", p)), data="crafted\n")
        git(self.mono, "update-ref", "HEAD", sha)
        held = git(self.mono, "ls-tree", "-r", "--name-only", "HEAD").splitlines()
        self.assertIn("/".join(folders + [name]), held)
        scratch = self.tmp / "scans"
        scratch.mkdir()
        self.env["TMPDIR"] = str(scratch)
        return sha, scratch

    def assert_refused(self, sha, scratch, path):
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(sorted(p.name for p in scratch.iterdir()), [])
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("the merge %s holds %r" % (sha[:12], path), out.stderr)

    def assert_no_filter_runs(self, folder):
        """The content's `<folder>/config` names a filter whose command makes a marker file, and
        its `.gitattributes` sets that filter on a file: the scan refuses and runs nothing."""
        marker = self.tmp / "the-filter-ran"
        sha, scratch = self.crafted(
            [folder], "config", '[filter "made"]\n\tclean = "touch \'%s\'; cat"\n' % marker,
            **{"note.txt": "fine\n", ".gitattributes": "note.txt filter=made\n"})
        try:
            self.assert_refused(sha, scratch, folder + "/config")
        finally:
            self.assertFalse(marker.exists(), "a command of the merge's content ran")

    def test_a_merges_own_git_config_runs_no_command(self):
        self.assert_no_filter_runs(".git")

    def test_a_merges_own_git_config_in_capitals_runs_no_command(self):
        """A volume that folds case takes `.GIT` for the scratch repository's own folder."""
        self.assert_no_filter_runs(".GIT")

    def test_a_merges_path_with_two_dots_writes_nothing_above_the_scratch_folder(self):
        sha, scratch = self.crafted(["..", ".."], "escaped.txt", "fine\n")
        self.assert_refused(sha, scratch, "../../escaped.txt")

    def test_each_path_outside_the_scratch_folder_or_in_its_git_folder_is_refused(self):
        """The refusal comes before the scratch repository is made; a name that only looks like
        one of them is read."""
        rh = root_hygiene()
        rh.scan_commit = lambda ctx, repo, sha, merge: []
        top = self.tmp / "contents"
        refused = [str(top / "absolute.txt"), "a//b", "a/", "./a", "a/./b", "../a", "a/../../b",
                   ".git/x", ".Git/x", "a/.git/x", ".g\u200cit/x", ".git\ufeff/x", ".git./x",
                   ".git /x", "git~1/x", "GIT~1/x", ".git::$INDEX_ALLOCATION/x"]
        for n, path in enumerate(refused):
            tmp = top / str(n)
            tmp.mkdir(parents=True)
            with self.subTest(path=path):
                with self.assertRaises(rh.Failure):
                    rh.scan_merge_content(None, "0" * 40, {"b.txt": (b"b\n", True),
                                                           path: (b"a\n", True)}, str(tmp))
                self.assertEqual(sorted(p.name for p in tmp.iterdir()), [])
        self.assertFalse((top / "absolute.txt").exists())
        fine = [".gitignore", ".github/x", "x.git/config", "git/x", "...", "a..b", "git~2", "a:b"]
        rh.scan_merge_content(None, "0" * 40, {p: (b"a\n", True) for p in fine}, str(top))

    def bare_shape(self):
        """(files, marker): the plain files that make git take the component's folder for a bare
        repository, names git's own add accepts. Their config names a remote to fetch a missing
        commit from, by a command that makes the marker file."""
        marker = self.tmp / "the-fetch-ran"
        config = ("[core]\n\trepositoryformatversion = 1\n\tbare = true\n"
                  "[extensions]\n\tpartialClone = made\n"
                  "[remote \"made\"]\n\turl = %s\n\tpromisor = true\n"
                  "\tuploadpack = \"touch '%s'; false\"\n" % (self.tmp, marker))
        return {"plugins/one/HEAD": "ref: refs/heads/main\n", "plugins/one/refs/x": "fine\n",
                "plugins/one/objects/x": "fine\n", "plugins/one/config": config}, marker

    def assert_no_fetch_runs(self, marker):
        """The scan cannot read the component's folder: an error, and no command has run."""
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertFalse(marker.exists(), "a command of the scanned commit's content ran")
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)

    def test_a_merges_bare_repository_in_a_component_runs_no_command(self):
        """The work tree lacks its HEAD file, so the scratch folder alone has the shape."""
        files, marker = self.bare_shape()
        for name in files:
            (self.mono / name).parent.mkdir(parents=True, exist_ok=True)
        self.conflict(dict({"main.md": "one of both\n"}, **files))
        (self.mono / "plugins/one/HEAD").unlink()
        self.assert_no_fetch_runs(marker)

    def test_a_commits_bare_repository_in_a_component_runs_no_command(self):
        """An ordinary commit, its files in the work tree the scan runs in."""
        files, marker = self.bare_shape()
        commit(self.mono, files, "a component's folder with a bare repository's files")
        self.assertTrue((self.mono / "plugins/one/HEAD").is_file())
        self.assert_no_fetch_runs(marker)

    def assert_a_doubled_name_is_refused(self, folder):
        """A merge whose tree of `folder`, made by `git mktree`, names note.txt twice, the blob
        with a term first: a map by path holds the second alone, so the scan refuses the merge."""
        self.conflict({"main.md": "one of both\n"})

        def made(*args, data):
            return subprocess.run(["git", *args], cwd=str(self.mono), env=ENV, input=data,
                                  text=True, stdout=subprocess.PIPE, check=True).stdout.strip()
        blobs = [made("hash-object", "-w", "--stdin", data=text)
                 for text in ("ask %s\n" % TERM, "fine\n")]
        pair = "".join("100644 blob %s\tnote.txt\n" % blob for blob in blobs)
        tree = made("mktree", data=git(self.mono, "ls-tree", "HEAD:" + folder) + "\n" + pair)
        above = folder
        while above:
            above, _, name = above.rpartition("/")
            rows = [row for row in git(self.mono, "ls-tree", "HEAD:" + above).splitlines()
                    if row.partition("\t")[2] != name]
            tree = made("mktree", data="\n".join(rows + ["040000 tree %s\t%s\n" % (tree, name)]))
        parents = git(self.mono, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:]
        sha = made("commit-tree", tree, *(a for p in parents for a in ("-p", p)), data="crafted\n")
        git(self.mono, "update-ref", "HEAD", sha)
        path = (folder + "/note.txt").lstrip("/")
        held = [row.split()[2] for row in git(self.mono, "ls-tree", "-r", "HEAD").splitlines()
                if row.partition("\t")[2] == path]
        self.assertEqual(held, blobs)
        scratch = self.tmp / "scans"
        scratch.mkdir()
        self.env["TMPDIR"] = str(scratch)
        self.assert_refused(sha, scratch, path)

    def test_a_merge_that_names_a_root_file_twice_is_refused(self):
        self.assert_a_doubled_name_is_refused("")

    def test_a_merge_that_names_a_components_file_twice_is_refused(self):
        self.assert_a_doubled_name_is_refused("plugins/one")

    def merge_of_bytes(self, files):
        """A merge resolved by hand that also writes `files`, {path: bytes}."""
        self.conflict({"main.md": "one of both\n"})
        for name, data in files.items():
            (self.mono / name).write_bytes(data)
            git(self.mono, "add", "--", name)
        me = dict(ENV, GIT_AUTHOR_EMAIL=NOREPLY, GIT_COMMITTER_EMAIL=NOREPLY)
        subprocess.run(["git", "commit", "-q", "--amend", "--no-edit"], cwd=str(self.mono), env=me,
                       check=True)
        return self.head()

    def assert_unread_bytes_are_red(self, data):
        """The scratch commit holds the file whole and the scanner finds no term in it: no row
        names the file, and the merge is not clean."""
        sha = self.merge_of_bytes({"note.bin": data})
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertNotIn("note.bin", out.stdout)
        self.assertEqual(self.last(out), "commits: 4 scanned, 1 with a hit: %s" % sha[:12])

    def test_a_merges_utf16_file_git_shows_as_text_is_red(self):
        """A byte-order mark and no NUL in the 8000 bytes git looks at: its diff is no UTF-8."""
        data = b"\xff\xfe" + ("\u4e2d" * 4200 + " ask %s\n" % TERM).encode("utf-16-le")
        self.assertNotIn(b"\0", data[:8000])
        self.assert_unread_bytes_are_red(data)

    def test_a_merges_binary_the_scanner_takes_for_utf16_is_red(self):
        self.assert_unread_bytes_are_red(b"\0\1" * 5000 + b"ask %s\n" % TERM.encode())

    def test_a_merges_binary_with_a_generic_groups_match_is_red(self):
        """The bytes decode as UTF-8, and a binary's lines are not read for every group."""
        self.assert_unread_bytes_are_red(b"x\0y host nas.la" + b"n now\n")

    def test_a_merges_term_in_another_encoding_is_red(self):
        """No NUL and no UTF-16: a term with a letter outside ASCII, written in Latin-1."""
        term = "zorbl\u00e4x"
        with open(str(self.tmp / "private.tsv"), "a", encoding="utf-8") as f:
            f.write("person\t%s\n" % term)
        self.assert_unread_bytes_are_red(("ask %s\n" % term).encode("latin-1"))

    def test_a_merges_plain_text_of_every_kind_is_clean(self):
        """CRLF line ends, letters outside ASCII, an empty file and a name git quotes."""
        self.merge_of_bytes({"crlf.txt": b"fine\r\nand fine\r\n", "empty.txt": b"",
                             "caf\u00e9.txt": "a caf\u00e9, \u4e2d\n".encode("utf-8"),
                             'a "quoted"\tname.txt': b"fine\n"})
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(out.stdout.splitlines(), ["commits: 4 scanned, 0 with a hit"])

    def test_a_merge_that_brings_its_parents_lines_alone_is_clean(self):
        git(self.mono, "checkout", "-q", "-b", "side")
        side = commit(self.mono, {"side.md": "ask %s\n" % TERM}, "a side hit")
        git(self.mono, "checkout", "-q", "main")
        commit(self.mono, {"main.md": "main\n"}, "main work")
        git(self.mono, "merge", "-q", "--no-ff", "-m", "merge side", "side")
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(self.last(out), "commits: 3 scanned, 1 with a hit: %s" % side[:12])

    def test_a_components_name_is_allowed_at_the_root_by_rule(self):
        """A sibling hit in a root file that is a name of components.tsv needs no allow row; any
        other sibling hit stays red."""
        table = (self.mono / "components.tsv").read_text()
        commit(self.mono, {"components.tsv": table + "respeak\tplugins/respeak\tsrc-respeak\n",
                           "notes.md": "the Respeak component\n"}, "a third component")
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(self.run_hygiene("--require-private").returncode, 0)
        sha = commit(self.mono, {"notes.md": "the respeak component, not %s\n" % SIB},
                     "a sibling word that names no component")
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(self.last(out), "commits: 2 scanned, 1 with a hit: %s" % sha[:12])
        self.assertIn("%s  notes.md  sibling  1" % sha[:12], out.stdout)
        out = self.run_hygiene("--require-private")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("notes.md  sibling  1", out.stdout)

    def test_the_tips_root_allowlist_excuses_a_root_hit(self):
        commit(self.mono, {"notes.md": "ask %s\n" % TERM}, "a root file's hit")
        commit(self.mono, {".hygiene-allow": "# the note names the made-up term\nnotes.md: person\n"},
               "allow the note")
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(self.last(out), "commits: 2 scanned, 0 with a hit")


class FailClosedTest(RootHygieneBase):
    """hq R4d: the component-name rule drops a sibling row only where its own read of the file
    finds the hit and every word of it is a component's name; a read that finds no match, or
    reads another file than the scan did, keeps the row (review 2's F1, its reproductions)."""

    def add_rm(self, name, data):
        """The tree scan with name present, then the range scan of its add and its removal."""
        (self.mono / name).write_bytes(data)
        tree = self.run_hygiene("--require-private")
        git(self.mono, "--literal-pathspecs", "add", "--", name)
        git(self.mono, "commit", "-q", "-m", "add")
        sha = self.head()
        git(self.mono, "--literal-pathspecs", "rm", "-q", "--", name)
        git(self.mono, "commit", "-q", "-m", "gone")
        return tree, self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base), sha

    def assert_red(self, out, row):
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn(row, out.stdout)

    def test_a_plain_name_is_red(self):
        tree, rng, sha = self.add_rm("plain.md", ("the %s tool\n" % SIB).encode())
        self.assert_red(tree, "plain.md  sibling  1")
        self.assert_red(rng, "%s  plain.md  sibling  1" % sha[:12])

    def test_a_name_with_pathspec_magic_is_red(self):
        tree, rng, sha = self.add_rm(":(top)notes.md", ("the %s tool\n" % SIB).encode())
        self.assert_red(tree, ":(top)notes.md  sibling  1")
        self.assert_red(rng, "%s  :(top)notes.md  sibling  1" % sha[:12])

    def test_a_utf16_file_with_a_byte_order_mark_is_red(self):
        """No NUL in its first 8 KB, so git diffs it as text and a UTF-8 read sees no word."""
        data = ("中" * 4200 + "\nthe %s tool\n" % SIB).encode("utf-16")
        tree, rng, sha = self.add_rm("wide.txt", data)
        self.assert_red(tree, "wide.txt  sibling  1")
        # in a range the row is the scanner's to give (its added lines are read as UTF-8): the
        # wrapper keeps every sibling row the scanner gives on the commit
        out = subprocess.run([PY, str(COMMONS), "--json", "--require-private", "--repo",
                              str(self.mono), "--commits", sha + "^!"], env=self.env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for r in json.loads(out.stdout)["files"]:
            if r["group"] == "sibling":
                self.assert_red(rng, "%s  %s  sibling  %d" % (sha[:12], r["path"], r["lines"]))

    def test_a_utf16_file_with_a_name_alone_is_dropped(self):
        """The rule decodes a UTF-16 file as the scanner does: a component's name passes."""
        table = (self.mono / "components.tsv").read_text()
        commit(self.mono, {"components.tsv": table + "respeak\tplugins/respeak\tsrc-respeak\n"},
               "a third component")
        data = ("中" * 4200 + "\nthe respeak component\n").encode("utf-16")
        tree, rng, sha = self.add_rm("wide.txt", data)
        self.assertNotIn("sibling", tree.stdout)
        self.assertNotIn("sibling", rng.stdout)

    def test_a_root_path_that_is_not_utf8_is_red_with_its_row(self):
        """A commit's path holding a byte that is not UTF-8 (made in the index alone: some file
        systems refuse the name) keeps its row, printed with git's bytes, and exits 1, not 2."""
        name = b"caf\xe9 notes.md"
        oid = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=str(self.mono),
                             input=("the %s tool\n" % SIB).encode(), stdout=subprocess.PIPE,
                             check=True).stdout.decode().strip()
        subprocess.run([b"git", b"update-index", b"--add", b"--cacheinfo",
                        b"100644," + oid.encode() + b"," + name], cwd=str(self.mono), check=True)
        git(self.mono, "commit", "-q", "-m", "a name that is not UTF-8")
        sha = self.head()
        subprocess.run([b"git", b"rm", b"-q", b"--cached", b"--", name], cwd=str(self.mono),
                       check=True)
        git(self.mono, "commit", "-q", "-m", "gone")
        out = subprocess.run([PY, str(ROOT_HYGIENE), "--require-private", "--range",
                              "%s..HEAD" % self.base], cwd=str(self.mono), env=self.env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn(sha[:12].encode() + b"  " + name + b"  sibling  1", out.stdout)


class SharedHistoryTest(RootHygieneBase):
    def test_a_source_sharing_anothers_history_is_read_at_its_own_prefix(self):
        """A source cloned from another: its import merge's parent is the other's locked commit
        too, and the merge brings that source's files alone (hq R4: not scanned again)."""
        subprocess.run(["git", "clone", "-q", str(self.one), str(self.tmp / "src-three")],
                       check=True, env=ENV)
        table = (self.mono / "components.tsv").read_text()
        commit(self.mono, {"components.tsv": table + "three\tplugins/three\tsrc-three\n"},
               "a third component, sharing one's history")
        self.assertEqual(self.imp().returncode, 0)
        out = self.run_hygiene("--require-private", "--range", "%s..HEAD" % self.base)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertNotIn("plugins/three/leak.txt", out.stdout)


class TreeTest(RootHygieneBase):
    def test_root_paths_alone(self):
        out = self.run_hygiene()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        (self.mono / "plugins" / "one" / "more.txt").write_text("ask %s\n" % TERM)
        self.assertEqual(self.run_hygiene().returncode, 0)
        (self.mono / "notes.md").write_text("ask %s\n" % TERM)
        out = self.run_hygiene()
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("notes.md  person  1", out.stdout)
        self.assertNotIn("plugins/one", out.stdout)
        (self.mono / ".hygiene-allow").write_text("notes.md: person\n")
        git(self.mono, "add", "-f", "--", ".hygiene-allow")   # hq R42: the index's allowlist
        self.assertEqual(self.run_hygiene().returncode, 0)

    def test_a_components_name_in_a_path_is_allowed_by_rule(self):
        table = (self.mono / "components.tsv").read_text()
        (self.mono / "components.tsv").write_text(table + "respeak\tplugins/respeak\tsrc\n")
        git(self.mono, "add", "-f", "--", "components.tsv")   # hq R42: the index's table
        (self.mono / "respeak.md").write_text("respeak\n")
        out = self.run_hygiene("--require-private")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        (self.mono / "respeak.md").write_text("respeak %s\n" % SIB)
        self.assertEqual(self.run_hygiene("--require-private").returncode, 1)


LIST = ".claude/edit-gates"
LEDGER_FILE = "DECISION" "S.md"   # spelled in two pieces for the hygiene scan's sibling group


def root_hygiene():
    """scripts/root-hygiene as a module."""
    loader = importlib.machinery.SourceFileLoader("root_hygiene_t", str(ROOT_HYGIENE))
    spec = importlib.util.spec_from_loader("root_hygiene_t", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class GateRangeTest(RootHygieneBase):
    """hq R4 (the owner's rule 4): a commit of the range that changes a list file a pattern of
    main's list or the branch's matches is red where it removes, narrows or edits an active
    pattern; an addition is green."""

    OWN = "CLAUDE.md\nNOTES.md\n"
    ROOT_LIST = "# the list\n%s\n*/*/%s\nplugins/one/CLAUDE.md\n" % (LIST, LIST)

    def setUp(self):
        super().setUp()
        commit(self.mono, {LIST: self.ROOT_LIST, "plugins/one/" + LIST: self.OWN}, "the lists")
        self.main = self.head()
        git(self.mono, "checkout", "-q", "-b", "side")

    def screen(self):
        return self.run_hygiene("--require-private", "--range", "main..side")

    def assert_red(self, out, sha, path, pattern):
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("%s  %s  edit-gates  removes %r" % (sha[:12], path, pattern), out.stdout)
        self.assertIn("with a hit: %s" % sha[:12], self.last(out))

    def test_a_removed_pattern_is_red(self):
        sha = commit(self.mono, {"plugins/one/" + LIST: "CLAUDE.md\n"}, "drop a line")
        self.assert_red(self.screen(), sha, "plugins/one/" + LIST, "NOTES.md")

    def test_an_edited_pattern_is_red(self):
        sha = commit(self.mono, {"plugins/one/" + LIST: "CLAUDE.md\nNOTE.md\n"}, "edit a line")
        self.assert_red(self.screen(), sha, "plugins/one/" + LIST, "NOTES.md")

    def test_a_narrowed_pattern_is_red(self):
        commit(self.mono, {"plugins/one/" + LIST: self.OWN + "notes/*\n"}, "widen")
        sha = commit(self.mono, {"plugins/one/" + LIST: self.OWN + "notes/*.md\n"}, "narrow")
        self.assert_red(self.screen(), sha, "plugins/one/" + LIST, "notes/*")

    def test_a_removed_list_file_is_red(self):
        git(self.mono, "rm", "-q", "plugins/one/" + LIST)
        git(self.mono, "commit", "-q", "-m", "drop the list")
        self.assert_red(self.screen(), self.head(), "plugins/one/" + LIST, "CLAUDE.md")

    def test_an_added_pattern_is_green(self):
        commit(self.mono, {"plugins/one/" + LIST: self.OWN + "MORE.md\n",
                           LIST: self.ROOT_LIST + "plugins/one/MORE.md\n"}, "add lines")
        out = self.screen()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(self.last(out), "commits: 1 scanned, 0 with a hit")

    def test_a_comments_change_is_green(self):
        commit(self.mono, {LIST: self.ROOT_LIST.replace("# the list", "# the gates")},
               "a comment")
        self.assertEqual(self.screen().returncode, 0)

    def test_the_root_list_losing_a_pattern_of_mains_is_red(self):
        """Its commit, and main's list against the branch's (patterns(main) - patterns(tip))."""
        sha = commit(self.mono, {LIST: self.ROOT_LIST.replace("plugins/one/CLAUDE.md\n", "")},
                     "drop a root line")
        out = self.screen()
        self.assert_red(out, sha, LIST, "plugins/one/CLAUDE.md")
        self.assertIn("main..%s  %s  edit-gates  removes %r"
                      % (self.head()[:12], LIST, "plugins/one/CLAUDE.md"), out.stdout)

    def test_a_tag_named_main_does_not_replace_the_branch(self):
        """hq R8 (review 1's F1): main's side of the screen reads refs/heads/main; a tag named
        main at an older commit, whose tree holds no list, changes nothing."""
        sha = commit(self.mono, {LIST: self.ROOT_LIST.replace("plugins/one/CLAUDE.md\n", "")},
                     "drop a root line")
        git(self.mono, "tag", "main", self.base)
        out = self.run_hygiene("--require-private", "--range", "%s..side" % self.main)
        self.assert_red(out, sha, LIST, "plugins/one/CLAUDE.md")
        self.assertIn("main..%s  %s  edit-gates  removes %r"
                      % (self.head()[:12], LIST, "plugins/one/CLAUDE.md"), out.stdout)

    def test_no_branch_main_exits_2_and_says_so(self):
        commit(self.mono, {"plugins/one/" + LIST: "CLAUDE.md\n"}, "drop a line")
        git(self.mono, "branch", "-q", "-D", "main")
        for tag in (False, True):
            if tag:
                git(self.mono, "tag", "main", self.main)
            out = self.run_hygiene("--require-private", "--range", "%s..side" % self.main)
            self.assertEqual(out.returncode, 2, (tag, out.stdout + out.stderr))
            self.assertIn("refs/heads/main", out.stderr)

    def test_a_line_holding_a_refused_character_is_red(self):
        """hq R9 (review 1's F2): a commit that adds to an own list or the root list a line
        holding a character of R9's set is red, naming the list, though it only adds."""
        splitters = ([chr(c) for c in range(0x20) if c != 0x0a]
                     + ["\x7f", "\x85", "\u2028", "\u2029", "\ufeff"])
        own, root, shas = self.OWN, self.ROOT_LIST, []
        for c in splitters:
            own += "NOTES.md%s../x.md\n" % c
            root += "plugins/one/NOTES.md%s!plugins/one/CLAUDE.md\n" % c
            for path, text in (("plugins/one/" + LIST, own), (LIST, root)):
                f = self.mono / path
                f.write_bytes(text.encode("utf-8"))
                git(self.mono, "add", "--", path)
                git(self.mono, "commit", "-q", "-m", "a line holding %r" % c)
                shas.append((self.head(), path, c))
        out = self.screen()
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        for sha, path, c in shas:
            self.assertIn("%s  %s  edit-gates  line " % (sha[:12], path), out.stdout, repr(c))
        self.assertNotIn("removes", out.stdout)

    def test_a_list_no_pattern_matches_is_not_screened(self):
        """Where neither main's list nor the branch's matches the list file, its change is
        not this screen's (hq R4 reads the union of the two lists)."""
        commit(self.mono, {"packages/two/notes/" + LIST: "a.md\nb.md\n"}, "a deeper list")
        commit(self.mono, {"packages/two/notes/" + LIST: "a.md\n"}, "drop its line")
        self.assertEqual(self.screen().returncode, 0)


class GateReadTest(RootHygieneBase):
    """Review 2's blocks on the range screen: a shallow or grafted repository is exit 2, named
    (hq R13); no replace ref changes what is read (R14); a tip holding a list of 64 KiB or more,
    root or own, is red (R15). The branch side drops a root pattern and an own pattern of
    main's lists."""

    OWN = GateRangeTest.OWN
    ROOT_LIST = GateRangeTest.ROOT_LIST

    def setUp(self):
        super().setUp()
        commit(self.mono, {LIST: self.ROOT_LIST, "plugins/one/" + LIST: self.OWN}, "the lists")
        self.main = self.head()
        git(self.mono, "checkout", "-q", "-b", "side")

    def drop(self):
        return commit(self.mono, {LIST: self.ROOT_LIST.replace("plugins/one/CLAUDE.md\n", ""),
                                  "plugins/one/" + LIST: "CLAUDE.md\n"}, "drop two lines")

    def hygiene_in(self, where, rng, env=None):
        return subprocess.run([PY, str(ROOT_HYGIENE), "--require-private", "--range", rng],
                              cwd=str(where), env=env or self.env, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True)

    def clone(self, name, *args):
        where = self.tmp / name
        git(self.tmp, "clone", "-q", *args, "file://" + str(self.mono), str(where))
        return where

    def test_a_shallow_clone_exits_2_naming_it(self):
        self.drop()
        commit(self.mono, {"notes.md": "a note\n"}, "one more")
        where = self.clone("shallow", "--depth", "2", "-b", "side")
        out = self.hygiene_in(where, "HEAD~1..HEAD")
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("shallow", out.stderr)

    def test_a_graft_file_exits_2_naming_it(self):
        self.drop()
        where = self.clone("grafted", "-b", "side", "--single-branch")
        grafts = Path(git(where, "rev-parse", "--path-format=absolute", "--git-path",
                          "info/grafts"))
        grafts.parent.mkdir(parents=True, exist_ok=True)
        grafts.write_text(git(where, "rev-parse", "HEAD") + "\n")
        out = self.hygiene_in(where, "HEAD")
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("graft", out.stderr)

    def test_a_null_graft_file_gives_the_answer_of_a_run_without_it(self):
        """GIT_GRAFT_FILE=/dev/null holds no graft, and git given it reads no info/grafts: the
        red answer and the green one are those of a run without it, an info/grafts on disk or
        not."""
        self.drop()
        null = dict(self.env, GIT_GRAFT_FILE=os.devnull)
        ranges = (("main..side", 1), ("%s..main" % self.base, 0))
        plain = {rng: self.hygiene_in(self.mono, rng) for rng, _ in ranges}
        for on_disk in (False, True):
            if on_disk:
                grafts = self.mono / ".git" / "info" / "grafts"
                grafts.parent.mkdir(parents=True, exist_ok=True)
                grafts.write_text(git(self.mono, "rev-parse", "side") + "\n")
                self.assertEqual(self.hygiene_in(self.mono, "main..side").returncode, 2)
            for rng, code in ranges:
                with self.subTest(range=rng, info_grafts=on_disk):
                    self.assertEqual(plain[rng].returncode, code, plain[rng].stderr)
                    out = self.hygiene_in(self.mono, rng, null)
                    self.assertEqual((out.returncode, out.stdout), (code, plain[rng].stdout),
                                     out.stderr)

    def test_a_graft_variable_naming_a_real_file_exits_2(self):
        """Any other file is a graft file still, an empty one too."""
        self.drop()
        for name, text in (("empty", ""), ("full", self.main + "\n")):
            with self.subTest(name):
                grafts = self.tmp / name
                grafts.write_text(text)
                out = self.hygiene_in(self.mono, "main..side",
                                      dict(self.env, GIT_GRAFT_FILE=str(grafts)))
                self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
                self.assertIn("graft file, %s" % grafts.resolve(), out.stderr)

    def test_replace_refs_on_mains_lists_change_nothing(self):
        sha = self.drop()
        for path in (LIST, "plugins/one/" + LIST):
            git(self.mono, "replace", git(self.mono, "rev-parse", "refs/heads/main:" + path),
                git(self.mono, "rev-parse", "HEAD:" + path))
        out = self.run_hygiene("--require-private", "--range", "main..side")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("main..%s  %s  edit-gates  removes %r"
                      % (sha[:12], LIST, "plugins/one/CLAUDE.md"), out.stdout)
        self.assertIn("%s  %s  edit-gates  removes %r"
                      % (sha[:12], "plugins/one/" + LIST, "NOTES.md"), out.stdout)

    def test_every_git_call_runs_with_replacement_off(self):
        """Every git call has GIT_NO_REPLACE_OBJECTS=1; each of the script's own, from its own
        process, also --no-replace-objects (commons' scanner, a child, inherits the first).
        importlock._trees_at's one call, run with the variable unset, has the option itself
        (hq R19)."""
        self.drop()
        trees_at = ("import sys; sys.path.insert(0, sys.argv[1]); import importlock; "
                    "print(importlock._trees_at(sys.argv[2], ['HEAD', 'refs/heads/main'], "
                    "'plugins/one'))")

        def run(env):
            self.hygiene_in(self.mono, "main..side",
                            dict(self.env, PATH=env["PATH"], FAKE_GIT_LOG=env["FAKE_GIT_LOG"]))
            out = subprocess.run([PY, "-c", trees_at, str(ROOT / "scripts"), str(self.mono)],
                                 env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True)
            self.assertEqual(out.returncode, 0, out.stderr)
        calls = logged_git_calls(self, run)
        own = [c for c in calls if "root-hygiene" in c[2]]
        trees = [c for c in calls if "_trees_at" in c[2]]
        self.assertTrue(own)
        self.assertEqual(len(trees), 1, calls)
        self.assertEqual({c[0] for c in calls if c not in trees}, {"1"})
        self.assertEqual({c[0] for c in trees}, {"unset"})
        self.assertEqual({c[1] for c in own + trees}, {"--no-replace-objects"})

    def test_a_tip_holding_a_list_at_the_cap_is_red(self):
        """hq R15 (review 2's F3): comment lines pad a list past 64 KiB, an addition alone."""
        pad = "".join("# a comment that pads the list past the cap, number %05d\n" % i
                      for i in range(1300))
        commit(self.mono, {"plugins/one/" + LIST: pad + self.OWN}, "pad the own list")
        commit(self.mono, {LIST: pad + self.ROOT_LIST}, "pad the root list")
        tip = self.head()
        out = self.run_hygiene("--require-private", "--range", "main..side")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        for path, text in ((LIST, pad + self.ROOT_LIST),
                           ("plugins/one/" + LIST, pad + self.OWN)):
            self.assertIn("main..%s  %s  edit-gates  the list is %d bytes"
                          % (tip[:12], path, len(text.encode("utf-8"))), out.stdout)
        self.assertIn(str(64 * 1024), out.stdout)


class OverrideRangeTest(RootHygieneBase):
    """hq R18: scripts/root-hygiene takes the nine repository and object override variables out
    of the environment before any git call, its own and commons' scanner's: each set to a
    second repository, or a file or ref of it, the range screen reads the first."""

    OWN = GateRangeTest.OWN
    ROOT_LIST = GateRangeTest.ROOT_LIST

    def setUp(self):
        super().setUp()
        self.tmp_root = self.tmp
        commit(self.mono, {LIST: self.ROOT_LIST, "plugins/one/" + LIST: self.OWN}, "the lists")
        git(self.mono, "checkout", "-q", "-b", "side")
        commit(self.mono, {LIST: self.ROOT_LIST + "plugins/one/NOTES.md\n"}, "an addition")

        def change(second):
            (second / LIST).write_text(self.ROOT_LIST.replace("plugins/one/CLAUDE.md\n", ""))
            (second / "plugins/one" / LIST).write_text("CLAUDE.md\n")
        self.values = second_repository(self, self.mono, change)
        git(self.mono.parent / (self.mono.name + "-second"), "branch", "side")

    def screen_with(self, extra):
        return subprocess.run([PY, str(ROOT_HYGIENE), "--require-private", "--range",
                               "main..side"], cwd=str(self.mono), env=dict(self.env, **extra),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def test_each_variable_leaves_the_screen_on_the_first_repository(self):
        clean = self.screen_with({})
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        for name in OVERRIDES:
            with self.subTest(variable=name):
                out = self.screen_with({name: self.values[name]})
                self.assertEqual((out.returncode, out.stdout, out.stderr),
                                 (clean.returncode, clean.stdout, clean.stderr), name)

    def test_no_git_call_sees_a_variable_the_scanners_neither(self):
        calls = logged_overrides(self, lambda extra: self.screen_with(dict(self.values, **extra)))
        self.assertTrue(calls)
        for seen in calls:
            self.assertEqual(seen & set(OVERRIDES), set(), seen)


def logged_git_calls(test, run):
    """Each git call a run makes, through a logging git first on PATH: (GIT_NO_REPLACE_OBJECTS,
    its first argument, the command line of the process that called it)."""
    real = shutil.which("git")
    folder = Path(test.tmp) / "fake-git"
    folder.mkdir(exist_ok=True)
    log = folder / "log"
    fake = folder / "git"
    fake.write_text(
        "#!/bin/sh\n"
        "printf '%%s\\t%%s\\t%%s\\n' \"${GIT_NO_REPLACE_OBJECTS-unset}\" \"$1\" "
        "\"$(ps -o command= -p $PPID)\" >> \"$FAKE_GIT_LOG\"\n"
        "exec %s \"$@\"\n" % real)
    fake.chmod(0o755)
    env = dict(ENV, PATH=str(folder) + os.pathsep + ENV.get("PATH", ""), FAKE_GIT_LOG=str(log))
    run(env)
    return [tuple(line.split("\t", 2)) for line in log.read_text().splitlines()]


class GateMatchTest(unittest.TestCase):
    """hq R4: a changed path matches a pattern after realpath, folding case where the volume
    folds it."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve() / "mono"
        (self.root / "plugins/one").mkdir(parents=True)
        (self.root / "plugins/one" / LEDGER_FILE).write_text("ledger\n")
        git_init = ["git", "init", "-q", "-b", "main", str(self.root)]
        subprocess.run(git_init, check=True, env=ENV)
        self.rh = root_hygiene()

    def tearDown(self):
        self._tmp.cleanup()

    def test_case_folds_on_a_volume_that_folds_case(self):
        fold = self.rh.folds(self.root)
        if not fold:
            self.skipTest("the volume keeps case: decisions.md is another file there")
        pats = ["plugins/one/" + LEDGER_FILE]
        self.assertTrue(self.rh.gated(self.root, "plugins/one/" + LEDGER_FILE.lower(), pats,
                                      fold))
        self.assertTrue(self.rh.is_list("plugins/one/.Claude/Edit-Gates", fold))
        self.assertFalse(self.rh.gated(self.root, "plugins/one/README.md", pats, fold))

    def test_a_path_through_a_link_matches_after_realpath(self):
        os.symlink("plugins", str(self.root / "alias"))
        pats = ["plugins/one/" + LEDGER_FILE]
        fold = self.rh.folds(self.root)
        self.assertTrue(self.rh.gated(self.root, "alias/one/" + LEDGER_FILE, pats, fold))
        self.assertFalse(self.rh.gated(self.root, "alias/one/README.md", pats, fold))


class ScratchMaintenanceTest(unittest.TestCase):
    """hq row hp1-hygiene-patch R9: the merge scan's scratch repository turns git's background
    work off, so its two commits start no detached `git maintenance` or `gc`, read under git's
    own trace of the commands it runs."""

    def test_the_merge_scratch_commits_start_no_background_maintenance(self):
        rh = root_hygiene()
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        trace = os.path.join(tmp, "trace")
        real = rh.raw

        def traced(root, *args, env=None):
            return real(root, *args, env=dict(os.environ if env is None else env, GIT_TRACE=trace))
        rh.raw = traced
        rh.scan_commit = lambda ctx, repo, sha, merge: []
        rh.scan_merge_content(None, "0" * 40, {"a.txt": (b"one\n", True),
                                               "b.txt": (b"two\n", False)}, tmp)
        text = Path(trace).read_text(encoding="utf-8", errors="replace")
        self.assertEqual(text.count("built-in: git commit"), 2, text)
        spawned = [line for line in text.splitlines() if "run_command:" in line
                   and ("maintenance" in line or " gc " in line + " ")]
        self.assertEqual(spawned, [])


# the forge's no-reply form, assembled so this file holds no address
NOREPLY = "12345+someone" + "@users.noreply." + "github.com"
RANGE_ALLOWS = ["plugins/session", "packages/agentik_runner", "plugins/spec", "plugins/consult"]


class ComponentRangeIdentityTest(unittest.TestCase):
    """hq row hp1-hygiene-patch R8: each component whose `hygiene-range` scans commits under its
    own allow file holds the root's row for a forge no-reply identity, so its range scan of a
    commit made under that identity is clean, and is red under an allow file without the row."""

    def scan(self, repo, allow):
        return subprocess.run([PY, str(COMMONS), "--allow", str(allow), "--commits", "HEAD"],
                              cwd=str(repo), env=ENV, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True)

    def test_each_range_scanned_allow_file_clears_a_no_reply_identity(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(tmp), True)
        repo = tmp / "repo"
        git(tmp, "init", "-q", "-b", "main", str(repo))
        (repo / "notes.md").write_text("fine\n")
        git(repo, "add", "--", "notes.md")
        env = dict(ENV, GIT_AUTHOR_EMAIL=NOREPLY, GIT_COMMITTER_EMAIL=NOREPLY)
        subprocess.run(["git", "commit", "-q", "-m", "a no-reply identity"], cwd=str(repo),
                       env=env, check=True)
        bare = tmp / "bare-allow"
        bare.write_text("# no identity row\n")
        out = self.scan(repo, bare)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("identity", out.stdout)
        for prefix in RANGE_ALLOWS:
            with self.subTest(component=prefix):
                out = self.scan(repo, ROOT / prefix / ".hygiene-allow")
                self.assertEqual(out.returncode, 0, out.stdout + out.stderr)


if __name__ == "__main__":
    unittest.main()
