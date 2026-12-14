"""hq R42 (review 9's F1, F2 and F3): an input file of a decision is read from the index.

`components.tsv`, `.hygiene-allow`, `import.lock`, each component's own list, the root list and
a tracked `.gitattributes` are read from the index's blobs (nothing where the index does not
hold the path), never from the working tree. A commit takes such a file out of the index; a
linked worktree keeps an untracked copy that a `.gitignore` of the commit, or the global excludes
file alone, ignores, so the status prints nothing: the generator, --check, the tree scan and the
range give there the exits of a clean clone of the commit. Where the index holds the file and the
disk's bytes differ, the status prints a line and the exits are the index's.

A glob part of a line is compared with a tracked link's path exactly and under the one fold (NFD,
then casefold()), as a literal part is (hq R40): a link the hook's folded match reaches is
refused, named as the index spells it. root-hygiene's `gated` and `folded_patterns` use that
fold as well.

hq R44 (review 10's F1 and F2): a diff of a commit of the range reads that commit's attributes,
never a `.gitattributes` of the working tree, and import.lock is read from the working tree only
where the index holds a regular file at that path.

review 11's F1 (the owner's ruling 1 on it): commons' scanner, run by the range for one commit,
reads no attribute file in its `git log -p` (the empty tree is the attribute source and
core.attributesFile is /dev/null), and still finds the private list at XDG_CONFIG_HOME."""

import re
import subprocess
import unicodedata
import unittest
from pathlib import Path

from test_import import ENV, PY, git
from test_root_gates import GATES, GatesBase
import test_root_hygiene as th
from test_root_hygiene import LIST, root_hygiene

STATUS = ("status", "--porcelain", "--untracked-files=all")
OWN = "plugins/alpha/.claude/edit-gates"
REFUSED = {"--check": 1, "tree scan": 1}


class IndexInputBase(GatesBase):
    """The fixture of test_root_attributes.CommitAttributesTest: a scratch XDG_CONFIG_HOME for the
    global excludes file, a private list, and a committed tree whose list is current."""

    RUNS = (("--check", GATES, ("--check",)),
            ("tree scan", th.ROOT_HYGIENE, ("--require-private",)),
            ("range", th.ROOT_HYGIENE, ("--require-private", "--range", "main..HEAD")),
            ("generator", GATES, ()))

    def setUp(self):
        super().setUp()
        self.tmp = Path(self._tmp.name).resolve()
        self.xdg = self.tmp / "xdg"
        (self.xdg / "git").mkdir(parents=True)
        private = self.tmp / "private.tsv"
        private.write_text("person\t%s\nsibling\t%s\n" % (th.TERM, th.SIB))
        self.env = dict(ENV, XDG_CONFIG_HOME=str(self.xdg), AGENTIK_HYGIENE_PRIVATE=str(private))
        (self.repo / "README.md").write_text("readme\n")
        # the list's ledger lines are words of the scan's sibling group: allowed
        (self.repo / ".hygiene-allow").write_text(LIST + ": sibling\n")
        self.stage()
        out = self.run_gates()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.commit_all()

    def git(self, cwd, *args):
        out = subprocess.run(["git", *args], cwd=str(cwd), env=self.env, check=True,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        return out.stdout.strip()

    def write(self, root, files):
        for name, text in files.items():
            f = root / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text)

    def side(self, branch="side", files=None, untrack=(), links=None):
        """A commit on branch in the main checkout: files written and added, links made in the
        index alone (each name as written, git's precomposition off), untrack taken out of the
        index; the list regenerated and added unless it is itself taken out. Then a linked
        worktree of branch and a clean clone of it, each with no status line."""
        g = self.git
        g(self.repo, "checkout", "-q", "-b", branch)
        files = dict(files or {})
        if files:
            self.write(self.repo, files)
            g(self.repo, "add", "-f", "--", *files)
        for name, target in (links or {}).items():
            blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=str(self.repo),
                                  input=target, stdout=subprocess.PIPE, text=True, env=self.env,
                                  check=True).stdout.strip()
            g(self.repo, "-c", "core.precomposeunicode=false", "update-index", "--add",
              "--cacheinfo", "120000,%s,%s" % (blob, name))
        for name in untrack:
            g(self.repo, "rm", "-q", "--cached", "--", name)
        if LIST not in untrack:
            subprocess.run([PY, str(GATES)], cwd=str(self.repo), env=self.env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            g(self.repo, "add", "-f", "--", LIST)
        g(self.repo, "commit", "-q", "--allow-empty", "-m", "the case's commit")
        g(self.repo, "checkout", "-q", "-f", "main")
        wt = self.tmp / branch / "wt"
        g(self.repo, "worktree", "add", "-q", "--detach", str(wt), branch)
        clone = self.tmp / branch / "clone"
        g(self.tmp, "clone", "-q", "-b", branch, "--", str(self.repo), str(clone))
        g(clone, "branch", "-q", "main", "origin/main")
        self.assertTrue((wt / ".git").is_file())
        return wt, clone

    def codes(self, tree, ignored=(), status=""):
        """The four exits in tree, the generator's last since it writes the list. The status is
        asserted equal to status (empty unless a case names its line) before and after the three
        that only read; each of ignored shows only as ignored."""
        self.assertEqual(self.git(tree, *STATUS), status, tree)
        shown = self.git(tree, *STATUS, "--ignored").splitlines()
        for name in ignored:
            self.assertIn("!! " + name, shown, tree)
        got = {}
        for what, script, args in self.RUNS:
            if what == "generator":
                self.assertEqual(self.git(tree, *STATUS), status, tree)
            out = subprocess.run([PY, str(script), *args], cwd=str(tree), env=self.env,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            got[what] = (out.returncode, out.stdout + out.stderr)
        return got

    def same_as_the_clone(self, wt, clone, ignored=(), status=""):
        """The four exits of the linked worktree, which holds ignored untracked (or status's
        line), equal the clean clone's; the clone's are returned."""
        mine = self.codes(wt, ignored, status)
        theirs = self.codes(clone)
        for what in theirs:
            self.assertEqual(mine[what][0], theirs[what][0],
                             (what, "linked worktree", mine[what][1], "clone", theirs[what][1]))
        return {what: code for what, (code, _) in theirs.items()}


class IndexInputTest(IndexInputBase):
    """hq R42, F1 and F3: an input file out of the index, an untracked ignored copy beside it."""

    def former(self, name):
        return (self.repo / name).read_text()

    def test_a1_components_out_of_the_index_ignored_by_the_commit(self):
        """review 9's a1: before R42 --check and the tree scan exit 0 in the worktree."""
        text = self.former("components.tsv")
        wt, clone = self.side(files={".gitignore": "/components.tsv\n",
                                     "plugins/alpha/notes.md": "a %s note\n" % th.TERM},
                              untrack=("components.tsv",))
        self.write(wt, {"components.tsv": text})
        got = self.same_as_the_clone(wt, clone, ignored=("components.tsv",))
        self.assertEqual({k: got[k] for k in REFUSED}, REFUSED)

    def test_a2_components_out_of_the_index_ignored_by_the_global_excludes_file(self):
        """review 9's a2: the ignore rule is the global excludes file's alone."""
        text = self.former("components.tsv")
        (self.xdg / "git" / "ignore").write_text("/components.tsv\n")
        wt, clone = self.side(files={"plugins/alpha/notes.md": "a %s note\n" % th.TERM},
                              untrack=("components.tsv",))
        self.write(wt, {"components.tsv": text})
        got = self.same_as_the_clone(wt, clone, ignored=("components.tsv",))
        self.assertEqual({k: got[k] for k in REFUSED}, REFUSED)

    def test_e1_hygiene_allow_out_of_the_index_ignored_by_the_global_excludes_file(self):
        """review 9's e1 (F3): the tree scan takes the index's allowlist, an empty one where the
        index holds none; before R42 it exits 0 in the worktree."""
        allow = self.former(".hygiene-allow") + "notes.md: person\n"
        (self.xdg / "git" / "ignore").write_text("/.hygiene-allow\n")
        wt, clone = self.side(files={"notes.md": "a %s note\n" % th.TERM},
                              untrack=(".hygiene-allow",))
        self.write(wt, {".hygiene-allow": allow})
        got = self.same_as_the_clone(wt, clone, ignored=(".hygiene-allow",))
        self.assertEqual(got["tree scan"], 1)

    # each input file of the table in test_root_disk_reads: whether main's commit holds it, the
    # files the case's commit adds, and the untracked copy's text (main's bytes, or new ones)
    INPUTS = (
        ("components.tsv", True, {"plugins/alpha/notes.md": "a %s note\n" % th.TERM}, None),
        (".hygiene-allow", True, {"notes.md": "a %s note\n" % th.TERM}, "notes.md: person\n"),
        (OWN, True, {}, None),
        (LIST, True, {}, None),
        (".gitattributes", False, {}, "*.md ident\n%s text eol=crlf\n" % LIST),
        ("import.lock", False, {}, "# name\tprefix\tcommit\ttree\nalpha\tplugins/alpha\t%s\t%s\n"
         % ("0" * 40, "0" * 40)),
    )

    def test_every_input_file_out_of_the_index(self):
        """hq R42: for each input file, out of the index and an untracked copy in a linked
        worktree that the global excludes file alone ignores: the four exits are the clean
        clone's, and the status is empty."""
        rules = "".join("/%s\n" % name for name, _, _, _ in self.INPUTS)
        (self.xdg / "git" / "ignore").write_text(rules)
        for n, (name, held, files, extra) in enumerate(self.INPUTS):
            with self.subTest(name=name):
                text = (self.former(name) if held else "") + (extra or "")
                wt, clone = self.side("side%d" % n, files=files,
                                      untrack=(name,) if held else ())
                self.write(wt, {name: text})
                self.same_as_the_clone(wt, clone, ignored=(name,))

    def test_d2_import_lock_out_of_the_index_in_a_range(self):
        """hq R43 (D2): the range reads import.lock from the working tree only where the index
        holds the path. Here the index holds none; an untracked copy that the global excludes
        file alone ignores pins the range's own commit, which a read of it would drop from the
        range. The four exits are the clean clone's, the range 1 on the commit's hit, and the
        status is empty."""
        (self.xdg / "git" / "ignore").write_text("/import.lock\n")
        wt, clone = self.side("lock", files={"notes.md": "a %s note\n" % th.TERM})
        tip = self.git(wt, "rev-parse", "HEAD")
        tree = self.git(wt, "rev-parse", "HEAD^{tree}")
        lock = "# name\tprefix\tcommit\ttree\nalpha\tplugins/alpha\t%s\t%s\n" % (tip, tree)
        self.write(wt, {"import.lock": lock})
        got = self.same_as_the_clone(wt, clone, ignored=("import.lock",))
        self.assertEqual(got["range"], 1)

    def test_the_other_direction_the_index_holds_the_file(self):
        """hq R42: an untracked ignored copy beside a tracked file is not possible on one path;
        where the index holds the file and the disk's bytes differ, the status prints a line,
        and the exits are the index's (a clean clone's): the disk's components.tsv drops alpha,
        whose notes the index's keeps under its prefix; the disk's allowlist allows a hit the
        index's does not."""
        cases = (("components.tsv", {"plugins/alpha/notes.md": "a %s note\n" % th.TERM},
                  "# name\tprefix\tsource\nbeta\tpackages/beta\tsrc-beta\n",
                  {"--check": 0, "tree scan": 0}),
                 (".hygiene-allow", {"notes.md": "a %s note\n" % th.TERM},
                  self.former(".hygiene-allow") + "notes.md: person\n", {"tree scan": 1}))
        for n, (name, files, disk, expected) in enumerate(cases):
            with self.subTest(name=name):
                wt, clone = self.side("other%d" % n, files=files)
                self.write(wt, {name: disk})
                got = self.same_as_the_clone(wt, clone, status="M " + name)
                self.assertEqual({k: got[k] for k in expected}, expected)


class RangeInputTest(IndexInputBase):
    """hq R44 (review 10's F1 and F2): the range reads no attribute and no input of the working
    tree that a clean clone of the commit lacks. A diff of a commit takes the commit's own
    attributes (--attr-source); import.lock is read from the working tree only where the index
    holds a regular file there (mode 100644 or 100755)."""

    def steps(self, branch, steps):
        """Commits on branch in the main checkout, one per step (files, raw bytes, links made in
        the index alone, gitlinks made in the index alone, paths removed), the list regenerated
        and added; then a linked worktree of branch and a clean clone of it, under two different
        folders, so a relative link out of one reaches a file the other's does not."""
        g = self.git
        g(self.repo, "checkout", "-q", "-b", branch)
        for files, data, links, gitlinks, remove in steps:
            if files:
                self.write(self.repo, files)
                g(self.repo, "add", "-f", "--", *files)
            for name, blob in (data or {}).items():
                f = self.repo / name
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(blob)
                g(self.repo, "add", "-f", "--", name)
            for name, target in (links or {}).items():
                oid = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=str(self.repo),
                                     input=target, stdout=subprocess.PIPE, text=True,
                                     env=self.env, check=True).stdout.strip()
                g(self.repo, "update-index", "--add", "--cacheinfo",
                  "120000,%s,%s" % (oid, name))
            for name in gitlinks or ():
                g(self.repo, "update-index", "--add", "--cacheinfo",
                  "160000,%s,%s" % (g(self.repo, "rev-parse", "HEAD"), name))
            for name in remove or ():
                g(self.repo, "rm", "-q", "--", name)
            subprocess.run([PY, str(GATES)], cwd=str(self.repo), env=self.env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            g(self.repo, "add", "-f", "--", LIST)
            g(self.repo, "commit", "-q", "--allow-empty", "-m", "a step of the case")
        g(self.repo, "checkout", "-q", "-f", "main")
        wt = self.tmp / branch / "a" / "wt"
        g(self.repo, "worktree", "add", "-q", "--detach", str(wt), branch)
        clone = self.tmp / branch / "b" / "clone"
        g(self.tmp, "clone", "-q", "-b", branch, "--", str(self.repo), str(clone))
        g(clone, "branch", "-q", "main", "origin/main")
        self.assertTrue((wt / ".git").is_file())
        return wt, clone

    def binary_steps(self, last=None):
        """review 10's F1 tree: a component named by the sibling term, then a binary file whose
        one text line names it, then that file removed (with last's files)."""
        comps = (self.repo / "components.tsv").read_text()
        return [({"components.tsv": comps + "%s\tplugins/%s\tsrc-%s\n" % (th.SIB, th.SIB, th.SIB),
                  "plugins/%s/README.md" % th.SIB: "a component\n"}, None, None, None, None),
                (None, {"notes/x.bin": b"\0\nthe " + th.SIB.encode() + b" tool\n"},
                 None, None, None),
                (last, None, None, None, ("notes/x.bin",))]

    def range_out(self, tree):
        out = subprocess.run([PY, str(th.ROOT_HYGIENE), "--require-private", "--range",
                              "main..HEAD"], cwd=str(tree), env=self.env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        return out.returncode, out.stdout + out.stderr

    def test_f1_an_untracked_diff_attribute_ignored_by_the_global_excludes_file(self):
        """review 10's F1: an untracked `.gitattributes` holding `* diff`, which the global
        excludes file alone ignores, made the binary file's diff text in the linked worktree, and
        the sibling rule dropped its row there: range 0 against the clone's 1. The commit's own
        attributes decide, so both are 1, and the status is empty."""
        (self.xdg / "git" / "ignore").write_text("/.gitattributes\n")
        wt, clone = self.steps("f1", self.binary_steps())
        self.write(wt, {".gitattributes": "* diff\n"})
        got = self.same_as_the_clone(wt, clone, ignored=(".gitattributes",))
        self.assertEqual(got["range"], 1)

    def test_f1_a_tracked_diff_attribute_of_the_tip_that_the_commit_lacks(self):
        """The tip tracks a `.gitattributes` holding `* diff` (refused by R21 on its own); the
        commit that adds the binary file holds none, so its diff stays binary and the sibling
        rule keeps the file's row, in both trees."""
        wt, clone = self.steps("f1b", self.binary_steps({".gitattributes": "* diff\n"}))
        self.same_as_the_clone(wt, clone)
        for tree in (wt, clone):
            code, out = self.range_out(tree)
            self.assertEqual(code, 1, out)
            self.assertTrue(any(line.split()[1:3] == ["notes/x.bin", "sibling"]
                                for line in out.splitlines() if len(line.split()) > 2), out)

    def xdg_private(self):
        """The private list at the scratch XDG_CONFIG_HOME's default path, named by no variable,
        so a row of it is found only where the scanner keeps XDG_CONFIG_HOME."""
        listed = self.xdg / "agentik" / "hygiene-private.tsv"
        listed.parent.mkdir(parents=True, exist_ok=True)
        listed.write_text(Path(self.env.pop("AGENTIK_HYGIENE_PRIVATE")).read_text())

    def person_in_both(self, wt, clone, path, ignored=()):
        """The four exits of the linked worktree equal the clean clone's, both statuses empty;
        the range is 1 in each, on path's private term, read from the XDG list."""
        got = self.same_as_the_clone(wt, clone, ignored=ignored)
        self.assertEqual(got["range"], 1)
        for tree in (wt, clone):
            code, out = self.range_out(tree)
            self.assertEqual(code, 1, out)
            self.assertTrue(any(line.split()[1:3] == [path, "person"]
                                for line in out.splitlines() if len(line.split()) > 2), out)

    def scanner_binary(self, branch, where=None, text=None):
        """review 11's F1 (its test_s1 and test_s2): main holds a binary file whose one text line
        holds the private term; the range appends a line, then removes the file. The linked
        worktree holds an untracked `.gitattributes` (at where, unless None) that the global
        excludes file alone ignores and that makes the file's diff text, so commons' scanner,
        reading only `+` lines, missed the term there: range 0 against the clone's 1."""
        self.xdg_private()
        (self.xdg / "git" / "ignore").write_text(".gitattributes\n")
        body = b"\0\nthe " + th.TERM.encode() + b" tool\n"
        (self.repo / "notes").mkdir()
        (self.repo / "notes" / "x.bin").write_bytes(body)
        self.git(self.repo, "add", "-f", "--", "notes/x.bin")
        self.git(self.repo, "commit", "-q", "-m", "a binary file on main")
        wt, clone = self.steps(branch, [(None, {"notes/x.bin": body + b"more\n"}, None, None,
                                         None),
                                        (None, None, None, None, ("notes/x.bin",))])
        if where:
            self.write(wt, {where: text})
        self.person_in_both(wt, clone, "notes/x.bin", ignored=(where,) if where else ())

    def test_s1_the_scanners_diff_and_an_untracked_diff_attribute_at_the_top(self):
        self.scanner_binary("s1", ".gitattributes", "* diff\n")

    def test_s2_the_scanners_diff_and_an_untracked_diff_attribute_at_depth(self):
        self.scanner_binary("s2", "notes/.gitattributes", "x.bin diff\n")

    def test_an_untracked_minus_diff_attribute_reads_no_term_of_main_into_the_range(self):
        """The owner's case in review 11's N2 form (review 13's F1): main holds a text file with
        the private term; the range changes another line of it, then removes it. The linked
        worktree holds an untracked `* -diff` `.gitattributes` that the global excludes file
        alone ignores; it made the file's diff binary, so the scanner read the whole new blob,
        term and all: range 1 there against the clean clone's 0. Both are 0 now, both statuses
        empty."""
        self.xdg_private()
        (self.xdg / "git" / "ignore").write_text(".gitattributes\n")
        body = "the %s tool\n" % th.TERM
        self.write(self.repo, {"notes/x.txt": body})
        self.git(self.repo, "add", "-f", "--", "notes/x.txt")
        self.git(self.repo, "commit", "-q", "-m", "a text file on main")
        wt, clone = self.steps("o1", [({"notes/x.txt": body + "more\n"}, None, None, None, None),
                                      (None, None, None, None, ("notes/x.txt",))])
        self.write(wt, {".gitattributes": "* -diff\n"})
        got = self.same_as_the_clone(wt, clone, ignored=(".gitattributes",))
        self.assertEqual(got["range"], 0)
        for tree in (wt, clone):
            code, out = self.range_out(tree)
            self.assertEqual(code, 0, out)

    def test_a_global_diff_attribute_hides_no_term_of_a_binary_file(self):
        """review 13's N2: the global attributes file under the scratch XDG_CONFIG_HOME, read by
        every tree of this machine, holds `* diff`; it made the binary file of review 11's F1
        text in both trees, so the scanner missed the term in each (0 and 0). The scanner's diff
        of a commit reads no attribute file (core.attributesFile=/dev/null): 1 in both."""
        (self.xdg / "git" / "attributes").write_text("* diff\n")
        self.scanner_binary("o2")

    def test_f2_import_lock_a_tracked_link_out_of_the_repository(self):
        """review 10's F2: the index holds import.lock as a 120000 entry whose target leaves the
        repository; a file at that target beside the linked worktree pins the tip. The read
        follows no link: the range is the clean clone's (1, on the first commit's hit), the
        status empty."""
        wt, clone = self.steps("f2", [
            ({"notes.md": "a %s note\n" % th.TERM}, None, None, None, None),
            (None, None, {"import.lock": "../lock"}, None, ("notes.md",))])
        tip = self.git(wt, "rev-parse", "HEAD")
        tree = self.git(wt, "rev-parse", "HEAD^{tree}")
        (wt.parent / "lock").write_text("# name\tprefix\tcommit\ttree\nalpha\tplugins/alpha\t%s"
                                        "\t%s\n" % (tip, tree))
        self.assertEqual(self.git(clone, "ls-files", "-s", "--", "import.lock").split()[0],
                         "120000")
        got = self.same_as_the_clone(wt, clone)
        self.assertEqual(got["range"], 1)

    def test_f2_import_lock_a_gitlink(self):
        """A 160000 entry at import.lock is read as no file: no read of the folder git makes for
        it, and the range ends on R24's gitlink row, exit 1 in both trees."""
        wt, clone = self.steps("f2g", [
            ({"notes.md": "a note\n"}, None, None, ("import.lock",), None)])
        self.same_as_the_clone(wt, clone)
        for tree in (wt, clone):
            code, out = self.range_out(tree)
            self.assertEqual(code, 1, out)
            self.assertNotIn("Traceback", out)
            self.assertIn("import.lock  edit-gates  a gitlink (mode 160000)", out)


class FoldedGlobTest(IndexInputBase):
    """hq R42, F2: a glob part reaches a tracked link exactly and under the fold."""

    def two_exits(self, wt, clone, words, status=""):
        for tree in (wt, clone):
            got = self.codes(tree, status=status)
            for what in ("generator", "--check"):
                code, out = got[what]
                self.assertEqual(code, 2, (tree, what, out))
                for w in words:
                    self.assertIn(w, out, (tree, what))

    def test_b1_a_structural_glob_and_a_link_in_upper_case(self):
        """review 9's b1: `packages/beta/features/two.FEATURE` under the structural line
        `packages/beta/features/*.feature`; before R42 every run exits 0."""
        link = "packages/beta/features/two.FEATURE"
        wt, clone = self.side(links={link: "../../../README.md"})
        self.two_exits(wt, clone, ["'packages/beta/features/*.feature' names a symbolic link, "
                                   "%r" % link])

    def test_b0_the_same_link_in_lower_case(self):
        """review 9's b0, the control: refused before R42 as after."""
        link = "packages/beta/features/two.feature"
        wt, clone = self.side(links={link: "../../../README.md"})
        self.two_exits(wt, clone, ["'packages/beta/features/*.feature' names a symbolic link, "
                                   "%r" % link])

    def test_a_glob_part_in_another_normalization_form(self):
        """An own line whose glob part is in NFC, a tracked link in NFD: refused, the link named
        as the index spells it; a .gitignore of the commit names the NFC spelling, so the status
        is empty (review 9's N1)."""
        nfc = unicodedata.normalize("NFC", "café-x.md")
        nfd = unicodedata.normalize("NFD", nfc)
        line = unicodedata.normalize("NFC", "café*.md")
        own = (self.repo / OWN).read_text() + line + "\n"
        wt, clone = self.side(files={OWN: own, ".gitignore": "/plugins/alpha/%s\n" % nfc},
                              links={"plugins/alpha/" + nfd: "../../README.md"})
        names = self.git(clone, "-c", "core.quotepath=false", "ls-files", "--", "plugins/alpha")
        self.assertIn("plugins/alpha/" + nfd, names.splitlines())
        self.two_exits(wt, clone, ["the line %r names a symbolic link, %r"
                                   % (line, "plugins/alpha/" + nfd)])


class OneFoldTest(GatesBase):
    """hq R42 (review 9's N2): root-hygiene's `gated` and `folded_patterns` match a path and a
    pattern that differ by normalization form alone, on a volume that folds names."""

    def test_gated_and_folded_patterns(self):
        rh = root_hygiene()
        if not rh.folds(self.repo):
            self.skipTest("the volume does not fold names")
        nfc = unicodedata.normalize("NFC", "plugins/café")
        nfd = unicodedata.normalize("NFD", nfc)
        self.assertTrue(rh.gated(self.repo, nfd + "/notes.md", [nfc + "/*.md"], True))
        self.assertTrue(rh.gated(self.repo, nfc + "/notes.md", [nfd + "/*.md"], True))
        self.assertFalse(rh.gated(self.repo, nfd + "/notes.md", [nfc + "/*.md"], False))
        blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=str(self.repo),
                              env=ENV, input="notes.md\n", stdout=subprocess.PIPE, text=True,
                              check=True).stdout.strip()
        git(self.repo, "-c", "core.precomposeunicode=false", "update-index", "--add",
            "--cacheinfo", "100644,%s,%s/%s" % (blob, nfd, LIST))
        git(self.repo, "commit", "-q", "-m", "a list in NFD")
        self.assertEqual(rh.folded_patterns(self.repo, "HEAD", "%s/%s" % (nfc, LIST)),
                         ["notes.md"])

    def test_only_names_drops_a_name_in_either_form(self):
        """hq R44 (review 10's N1): `Names.only_names` compares a sibling match with the
        component names under the one fold, so a name in another normalization form (or letter
        case) is dropped as its NFC form is; another word is kept. The sibling patterns are set
        on the instance, so no private list of the machine is read."""
        rh = root_hygiene()
        nfc = unicodedata.normalize("NFC", "caf\u00e9")
        nfd = unicodedata.normalize("NFD", nfc)
        self.assertNotEqual(nfc, nfd)
        names = rh.Names([nfc])
        names._rxs = [re.compile("|".join(re.escape(w) for w in (nfc, nfd, nfc.upper(), "cafe")))]
        for word in (nfc, nfd, nfc.upper()):
            with self.subTest(word=ascii(word)):
                self.assertTrue(names.only_names(["the %s tool" % word]))
        self.assertFalse(names.only_names(["the cafe tool"]))
        self.assertTrue(rh.Names([nfd]).names == names.names)


if __name__ == "__main__":
    unittest.main()
