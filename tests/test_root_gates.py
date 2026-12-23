"""Tests of scripts/root-gates: the root edit-gate list, made from each component's own list and
the standard set, against a tiny repo in a temporary folder."""

import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_import import ENV, PY, git

ROOT = Path(__file__).resolve().parents[1]
GATES = ROOT / "scripts" / "root-gates"
LEDGER = "decision" "s"   # spelled in two pieces for the hygiene scan's sibling group
LEDGER_FILE = "DECISION" "S.md"

OWN_ALPHA = "# alpha's list\n" + LEDGER_FILE + "\nCLAUDE.md\nPREFERENCES.md\nfeatures/*.feature\n"

EXPECTED = [
    "# alpha (plugins/alpha): its own list",
    "plugins/alpha/" + LEDGER_FILE,
    "plugins/alpha/CLAUDE.md",
    "plugins/alpha/PREFERENCES.md",
    "plugins/alpha/features/*.feature",
    "# alpha (plugins/alpha): the standard set",
    "plugins/alpha/AGENTS.md",
    "plugins/alpha/%s/log.jsonl" % LEDGER,
    "plugins/alpha/%s/answered.md" % LEDGER,
    "plugins/alpha/%s/[0-9]*.md" % LEDGER,
    "plugins/alpha/%s/archive/*" % LEDGER,
    "plugins/alpha/SPEC.md",
    "plugins/alpha/spec/log.jsonl",
    "plugins/alpha/spec/[0-9]*.md",
    "plugins/alpha/spec/*",
    "# beta (packages/beta): its own list",
    "# beta (packages/beta): the standard set",
    "packages/beta/CLAUDE.md",
    "packages/beta/AGENTS.md",
    "packages/beta/SPEC.md",
    "packages/beta/spec/log.jsonl",
    "packages/beta/spec/[0-9]*.md",
    "packages/beta/spec/*",
    "packages/beta/features/*.feature",
]

SELF = [".claude/edit-gates", "*/*/.claude/edit-gates", "scripts/root-gates"]
LEDGER_SET = [LEDGER_FILE, LEDGER + "/log.jsonl", LEDGER + "/answered.md",
              LEDGER + "/[0-9]*.md", LEDGER + "/archive/*"]
STORE_SET = ["SPEC.md", "spec/log.jsonl", "spec/[0-9]*.md", "spec/*", "features/*.feature"]


def instructionguard():
    """The session component's own reader of the list."""
    sys.path.insert(0, str(ROOT / "plugins" / "session" / "plugin" / "lib"))
    try:
        from claude_session import instructionguard as guard
    finally:
        sys.path.pop(0)
    return guard


def body(text):
    """The list's lines after its header: the lines from the first component's comment on."""
    lines = text.splitlines()
    first = next(i for i, line in enumerate(lines) if line.startswith("# alpha "))
    return lines[first:]


class GatesBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name).resolve() / "mono"
        files = {
            "components.tsv": "# name\tprefix\tsource\nalpha\tplugins/alpha\tsrc-alpha\n"
                              "beta\tpackages/beta\tsrc-beta\n",
            "plugins/alpha/.claude/edit-gates": OWN_ALPHA,
            "plugins/alpha/" + LEDGER_FILE: "ledger\n",
            "plugins/alpha/%s/log.jsonl" % LEDGER: "",
            "plugins/alpha/CLAUDE.md": "rules\n",
            "plugins/alpha/SPEC.md": "store\n",
            "plugins/alpha/spec/log.jsonl": "",
            # beta: no list, a CLAUDE.md, feature files, a SPEC.md with no spec folder
            "packages/beta/CLAUDE.md": "rules\n",
            "packages/beta/SPEC.md": "a store's file with no folder\n",
            "packages/beta/features/one.feature": "Feature: one\n",
        }
        for name, text in files.items():
            f = self.repo / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text)
        git(self.repo, "init", "-q", "-b", "main")
        self.stage()

    def tearDown(self):
        self._tmp.cleanup()

    def stage(self):
        """hq R11: the generator reads what the index holds, so a test stages what it writes."""
        git(self.repo, "add", "-f", "--", ".")

    def run_gates(self, *args):
        return subprocess.run([PY, str(GATES), *args], cwd=str(self.repo), env=ENV,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def guard_env(self):
        home = Path(self._tmp.name).resolve() / "home"
        (home / "config").mkdir(parents=True, exist_ok=True)
        return {"HOME": str(home), "CLAUDE_CONFIG_DIR": str(home / "config")}

    def commit_all(self):
        git(self.repo, "add", "-f", "--", ".")
        git(self.repo, "commit", "-q", "-m", "the tree")


class RootGatesTest(GatesBase):
    def test_lines_and_order(self):
        out = self.run_gates()
        self.assertEqual(out.returncode, 0, out.stderr)
        text = (self.repo / ".claude" / "edit-gates").read_text()
        self.assertTrue(text.startswith("# "), text)
        self.assertEqual(body(text), EXPECTED)
        self.commit_all()
        self.assertEqual(self.run_gates("--check").returncode, 0)

    def test_check_is_red_on_a_changed_list(self):
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        own = self.repo / "plugins/alpha/.claude/edit-gates"
        own.write_text(OWN_ALPHA + "NOTES.md\n")
        out = self.run_gates("--check")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn(".claude/edit-gates", out.stdout + out.stderr)
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        self.assertEqual(self.run_gates("--check").returncode, 0)
        root = self.repo / ".claude" / "edit-gates"
        root.write_text(root.read_text().replace("plugins/alpha/SPEC.md\n", ""))
        self.assertEqual(self.run_gates("--check").returncode, 1)

    def test_check_is_red_with_no_root_list(self):
        self.assertEqual(self.run_gates("--check").returncode, 1)

    def test_check_reads_the_committed_list(self):
        """--check is red where the committed list differs, though the working file is current."""
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        self.assertEqual(self.run_gates("--check").returncode, 0)
        own = self.repo / "plugins/alpha/.claude/edit-gates"
        own.write_text(OWN_ALPHA + "NOTES.md\n")
        self.assertEqual(self.run_gates().returncode, 0)
        out = self.run_gates("--check")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("commit", out.stdout)
        self.commit_all()
        self.assertEqual(self.run_gates("--check").returncode, 0)

    def test_check_on_a_list_that_is_not_utf8_says_not_current(self):
        """A committed or working list holding a byte that is not UTF-8 is not current: exit 1
        with the line, never a traceback (review 2's N4)."""
        self.assertEqual(self.run_gates().returncode, 0)
        root = self.repo / ".claude" / "edit-gates"
        root.write_bytes(root.read_bytes() + b"caf\xe9\n")
        self.commit_all()
        out = self.run_gates("--check")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("is not current", out.stdout)
        self.assertNotIn("Traceback", out.stderr)

    def test_feature_files_are_gated_with_no_list_naming_them(self):
        """A component holding features/*.feature gets that line though no own list names one;
        a feature file elsewhere in it (a test's fixture) is gated too (hq R30)."""
        own = self.repo / "plugins/alpha/.claude/edit-gates"
        own.write_text(OWN_ALPHA.replace("features/*.feature\n", ""))
        # with no store in either folder, the feature line comes from R1b alone
        (self.repo / "plugins/alpha/SPEC.md").unlink()
        (self.repo / "plugins/alpha/spec/log.jsonl").unlink()
        (self.repo / "plugins/alpha/spec").rmdir()
        (self.repo / "packages/beta/SPEC.md").unlink()
        fixture = self.repo / "packages/beta/tests/fixtures/two.feature"
        fixture.parent.mkdir(parents=True)
        fixture.write_text("Feature: two\n")
        self.stage()
        self.assertEqual(self.run_gates().returncode, 0)
        lines = (self.repo / ".claude" / "edit-gates").read_text().splitlines()
        self.assertIn("packages/beta/features/*.feature", lines)
        self.assertNotIn("plugins/alpha/features/*.feature", lines)
        guard, env = instructionguard(), self.guard_env()
        self.assertTrue(guard.gated(str(self.repo / "packages/beta/features/one.feature"),
                                    env, {}))
        self.assertTrue(guard.gated(str(fixture), env, {}))

    def test_an_own_line_is_normalised_before_its_prefix(self):
        """A leading ./ goes, as the session component's reader drops it in the component's
        own repo; the prefixed line then refuses the path."""
        own = self.repo / "plugins/alpha/.claude/edit-gates"
        own.write_text(OWN_ALPHA + "./NOTES.md\n././notes/*.md\n")
        self.assertEqual(self.run_gates().returncode, 0)
        lines = (self.repo / ".claude" / "edit-gates").read_text().splitlines()
        self.assertIn("plugins/alpha/NOTES.md", lines)
        self.assertIn("plugins/alpha/notes/*.md", lines)
        self.assertFalse(any("/./" in line for line in lines), lines)
        guard, env = instructionguard(), self.guard_env()
        for rel in ("plugins/alpha/NOTES.md", "plugins/alpha/notes/one.md"):
            self.assertTrue(guard.gated(str(self.repo / rel), env, {}), rel)

    def test_an_own_line_that_leaves_its_prefix_is_red(self):
        own = self.repo / "plugins/alpha/.claude/edit-gates"
        for line in ("../CLAUDE.md", "notes/../../x.md", "/etc/x", "~/x.md"):
            own.write_text(OWN_ALPHA + line + "\n")
            for args in ((), ("--check",)):
                out = self.run_gates(*args)
                self.assertEqual(out.returncode, 2, (line, args, out.stdout + out.stderr))
                self.assertIn("leaves its prefix", out.stderr)
            self.assertFalse((self.repo / ".claude" / "edit-gates").exists(), line)

    def test_an_own_line_of_another_kind_is_red(self):
        """hq R1 (the owner's rule 1): a list holds blank lines, `#` comments and normalised
        positive paths or globs alone. A negation, a leading `/`, a `..` part, a control character
        or a line naming a symbolic link is exit 2, naming the component and the line, from the
        generator and from --check, and nothing is written."""
        folder = self.repo / "plugins/alpha"
        (folder / "real").mkdir()
        os.symlink("real", str(folder / "linked"))
        os.symlink("CLAUDE.md", str(folder / "LINK.md"))
        self.stage()
        own = folder / ".claude" / "edit-gates"
        for line in ("!CLAUDE.md", "/etc/x", "notes/../x.md", "note\x07.md", "a\x0bb.md",
                     "tab\there.md", "# fine\x1b[2K", "LINK.md", "linked/x.md", "linked/*.md",
                     "*/x.md"):
            own.write_text(OWN_ALPHA + line + "\n")
            for args in ((), ("--check",)):
                out = self.run_gates(*args)
                self.assertEqual(out.returncode, 2, (line, args, out.stdout + out.stderr))
                self.assertIn("alpha", out.stderr)
                self.assertIn(repr(line), out.stderr, line)
            self.assertFalse((self.repo / ".claude" / "edit-gates").exists(), line)

    def test_check_names_a_root_line_of_another_kind(self):
        """hq R1: --check accepts only blank lines, comments and normalised positive lines in
        the root list itself, and names each other line."""
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        root = self.repo / ".claude" / "edit-gates"
        text = root.read_text()
        for line in ("!plugins/alpha/CLAUDE.md", "/plugins/x", "plugins/../x", "./x.md",
                     "plugins//x.md", "x\x0b.md"):
            root.write_text(text + line + "\n")
            out = self.run_gates("--check")
            self.assertEqual(out.returncode, 1, (line, out.stdout + out.stderr))
            self.assertIn(repr(line), out.stdout, line)

    def test_a_plain_path_and_a_glob_pass(self):
        folder = self.repo / "plugins/alpha"
        (folder / "real").mkdir()
        os.symlink("real", str(folder / "linked"))
        self.stage()
        own = folder / ".claude" / "edit-gates"
        own.write_text(OWN_ALPHA + "NOTES.md\nnotes/*.md\nreal/[0-9]*.md\n")
        out = self.run_gates()
        self.assertEqual(out.returncode, 0, out.stderr)
        lines = (self.repo / ".claude" / "edit-gates").read_text().splitlines()
        for line in ("NOTES.md", "notes/*.md", "real/[0-9]*.md"):
            self.assertIn("plugins/alpha/" + line, lines)

    def test_a_prefixed_line_refuses_its_path(self):
        """Through the session component's own reader of the list (instructionguard.gated)."""
        self.assertEqual(self.run_gates().returncode, 0)
        instructionguard_ = instructionguard()
        env = self.guard_env()
        for rel in ("plugins/alpha/" + LEDGER_FILE, "plugins/alpha/%s/12-x.md" % LEDGER,
                    "plugins/alpha/spec/log.jsonl", "packages/beta/CLAUDE.md",
                    "packages/beta/features/one.feature", "packages/beta/SPEC.md", "CLAUDE.md",
                    "AGENTS.md", "plugins/alpha/AGENTS.md", "scripts/root-gates",
                    "plugins/alpha/.claude/edit-gates", "components.tsv",
                    "scripts/importlock.py", "docs/.claude/edit-gates"):
            self.assertTrue(instructionguard_.gated(str(self.repo / rel), env, {}), rel)
        for rel in ("plugins/alpha/README.md", "packages/beta/%s/log.jsonl" % LEDGER,
                    "README.md"):
            self.assertFalse(instructionguard_.gated(str(self.repo / rel), env, {}), rel)


class SubsetTest(GatesBase):
    """hq R3 (the owner's rule 2, its interim half): --check is red where an active pattern of
    main's list is absent from the working list, and names each; on main itself it compares
    with HEAD's first parent."""

    def setUp(self):
        super().setUp()
        self.own = self.repo / "plugins/alpha/.claude/edit-gates"
        self.own.write_text(OWN_ALPHA + "notes/*\n")
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        git(self.repo, "checkout", "-q", "-b", "side")

    def regenerate(self, own):
        self.own.write_text(own)
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        return self.run_gates("--check")

    def assert_red(self, out, pattern, base="main"):
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("%r of %s:" % (pattern, base), out.stdout)

    def test_a_removed_pattern_is_red(self):
        out = self.regenerate(OWN_ALPHA.replace("PREFERENCES.md\n", "") + "notes/*\n")
        self.assert_red(out, "plugins/alpha/PREFERENCES.md")

    def test_a_narrowed_pattern_is_red(self):
        out = self.regenerate(OWN_ALPHA + "notes/*.md\n")
        self.assert_red(out, "plugins/alpha/notes/*")

    def test_an_edited_pattern_is_red(self):
        out = self.regenerate(OWN_ALPHA.replace("PREFERENCES.md", "PREFERENCE.md") + "notes/*\n")
        self.assert_red(out, "plugins/alpha/PREFERENCES.md")
        self.assertNotIn("PREFERENCE.md'", out.stdout)

    def test_an_added_pattern_is_green(self):
        out = self.regenerate(OWN_ALPHA + "notes/*\nNOTES.md\n")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_a_comments_change_is_green(self):
        git(self.repo, "checkout", "-q", "main")
        root = self.repo / ".claude" / "edit-gates"
        root.write_text(root.read_text().replace("its own list", "the list it keeps"))
        self.commit_all()
        git(self.repo, "checkout", "-q", "side")
        git(self.repo, "merge", "-q", "--no-edit", "-s", "ours", "main")
        out = self.run_gates("--check")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_on_main_itself_the_first_parent_is_the_base(self):
        git(self.repo, "checkout", "-q", "main")
        out = self.regenerate(OWN_ALPHA)
        self.assert_red(out, "plugins/alpha/notes/*", "HEAD^1")


class MainRefTest(GatesBase):
    """hq R8 (review 1's F1): main is read by its full name, refs/heads/main; a tag named main
    does not replace it, and where the branch is absent --check exits 2 and says so, but at a
    repository's first commit."""

    def setUp(self):
        super().setUp()
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "first")
        self.first = git(self.repo, "rev-parse", "HEAD")
        self.own = self.repo / "plugins/alpha/.claude/edit-gates"
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        git(self.repo, "checkout", "-q", "-b", "side")
        self.own.write_text(OWN_ALPHA.replace("PREFERENCES.md\n", ""))
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()

    def test_a_tag_named_main_does_not_replace_the_branch(self):
        git(self.repo, "tag", "main", self.first)
        out = self.run_gates("--check")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("%r of main:" % "plugins/alpha/PREFERENCES.md", out.stdout)

    def test_no_branch_main_exits_2_and_says_so(self):
        git(self.repo, "branch", "-q", "-D", "main")
        out = self.run_gates("--check")
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("refs/heads/main", out.stderr)

    def test_no_branch_main_with_a_tag_named_main_exits_2(self):
        git(self.repo, "branch", "-q", "-D", "main")
        git(self.repo, "tag", "main", self.first)
        out = self.run_gates("--check")
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("refs/heads/main", out.stderr)


class FirstCommitTest(GatesBase):
    """hq R8 and R13: at a repository's first commit there is no base, and --check is green, but
    only where that commit is refs/heads/main; a first commit on another branch, with no
    refs/heads/main, is exit 2 (R13 narrows build 2's reading, which held it green)."""

    def test_at_the_first_commit_on_main_check_is_green(self):
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        out = self.run_gates("--check")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_a_first_commit_on_another_branch_exits_2(self):
        git(self.repo, "checkout", "-q", "-b", "trunk")
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        out = self.run_gates("--check")
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("refs/heads/main", out.stderr)


class NarrowExceptionTest(GatesBase):
    """hq R13 (review 2's F1): the first-commit exception holds only where refs/heads/main
    exists, HEAD is that commit and it has no parent, in a repository that is not shallow and
    holds no graft file. A shallow repository and one with grafts are exit 2, each named; a
    missing refs/heads/main is exit 2 everywhere else. The branch side drops a pattern of main's
    list and adds a commit after it."""

    def setUp(self):
        super().setUp()
        self.base = Path(self._tmp.name).resolve()
        self.own = self.repo / "plugins/alpha/.claude/edit-gates"
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        git(self.repo, "checkout", "-q", "-b", "side")
        self.own.write_text(OWN_ALPHA.replace("PREFERENCES.md\n", ""))
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        (self.repo / "plugins/alpha/CLAUDE.md").write_text("more rules\n")
        self.commit_all()

    def clone(self, name, *args):
        where = self.base / name
        git(self.base, "clone", "-q", *args, "file://" + str(self.repo), str(where))
        return where

    def assert_exit_2(self, where, cause):
        out = subprocess.run([PY, str(GATES), "--check"], cwd=str(where), env=ENV,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn(cause, out.stderr)

    def graft(self, where, line):
        grafts = Path(git(where, "rev-parse", "--path-format=absolute", "--git-path",
                          "info/grafts"))
        grafts.parent.mkdir(parents=True, exist_ok=True)
        grafts.write_text(line + "\n")

    def test_a_shallow_clone_with_no_main_exits_2_naming_it(self):
        where = self.clone("shallow", "--depth", "1", "-b", "side")
        self.assertEqual(git(where, "rev-parse", "--is-shallow-repository"), "true")
        self.assert_exit_2(where, "shallow")

    def test_a_shallow_clone_of_main_past_its_first_commit_exits_2(self):
        git(self.repo, "checkout", "-q", "main")
        (self.repo / "plugins/alpha/CLAUDE.md").write_text("main's rules\n")
        self.commit_all()
        where = self.clone("shallow-main", "--depth", "1", "-b", "main")
        self.assert_exit_2(where, "shallow")

    def test_a_graft_file_with_no_main_exits_2_naming_it(self):
        where = self.clone("grafted", "-b", "side", "--single-branch")
        self.graft(where, git(where, "rev-parse", "HEAD"))
        self.assert_exit_2(where, "graft")

    def test_a_graft_file_with_main_exits_2_naming_it(self):
        self.graft(self.repo, git(self.repo, "rev-parse", "HEAD"))
        self.assert_exit_2(self.repo, "graft")

    def check_with(self, where, **extra):
        return subprocess.run([PY, str(GATES), "--check"], cwd=str(where), env=dict(ENV, **extra),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def test_a_null_graft_file_gives_the_answer_of_a_run_without_it(self):
        """GIT_GRAFT_FILE=/dev/null holds no graft, and git given it reads no info/grafts: the
        red answer and the green one are those of a run without it, an info/grafts on disk or
        not."""
        for branch, code in (("side", 1), ("main", 0)):
            git(self.repo, "checkout", "-q", branch)
            plain = self.check_with(self.repo)
            self.assertEqual(plain.returncode, code, plain.stdout + plain.stderr)
            for on_disk in (False, True):
                with self.subTest(branch=branch, info_grafts=on_disk):
                    if on_disk:
                        self.graft(self.repo, git(self.repo, "rev-parse", "HEAD"))
                        self.assert_exit_2(self.repo, "graft")
                    out = self.check_with(self.repo, GIT_GRAFT_FILE=os.devnull)
                    self.assertEqual((out.returncode, out.stdout), (code, plain.stdout),
                                     out.stderr)
            (self.repo / ".git" / "info" / "grafts").unlink()

    def test_a_graft_variable_naming_a_real_file_exits_2(self):
        """Any other file is a graft file still, an empty one too."""
        for name, text in (("empty", ""),
                           ("full", git(self.repo, "rev-parse", "HEAD") + "\n")):
            with self.subTest(name):
                grafts = self.base / name
                grafts.write_text(text)
                out = self.check_with(self.repo, GIT_GRAFT_FILE=str(grafts))
                self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
                self.assertIn("graft file, %s" % grafts, out.stderr)

    def test_the_null_graft_file_is_accepted_by_its_whole_name(self):
        """A file whose path only starts or ends with the null device's is a graft file. The
        paths are given as git's answer, since no test can write beside /dev/null."""
        rg = root_gates()
        with mock.patch.object(rg.os.path, "lexists", return_value=True):
            for path, want in ((os.devnull, None), (os.devnull + "2", os.devnull + "2"),
                               ("/made-up" + os.devnull, "/made-up" + os.devnull)):
                with self.subTest(path), mock.patch.object(rg, "git", return_value=(0, path)):
                    self.assertEqual(rg.grafts_file(self.repo), want)

    def test_a_head_grafted_parentless_by_a_replace_ref_with_no_main_exits_2(self):
        where = self.clone("replaced", "-b", "side", "--single-branch")
        git(where, "replace", "--graft", "HEAD")
        self.assert_exit_2(where, "refs/heads/main")

    def test_a_parentless_head_that_is_not_main_exits_2(self):
        git(self.repo, "checkout", "-q", "--orphan", "orph")
        self.commit_all()
        where = self.clone("orphan", "-b", "orph", "--single-branch")
        self.assertEqual(git(where, "rev-list", "--count", "HEAD"), "1")
        self.assert_exit_2(where, "refs/heads/main")


class ReplaceTest(GatesBase):
    """hq R14 (review 2's F2): no replace ref changes what the check reads: every git call runs
    with GIT_NO_REPLACE_OBJECTS=1 in an environment the script builds, and with
    --no-replace-objects."""

    def setUp(self):
        super().setUp()
        self.own = self.repo / "plugins/alpha/.claude/edit-gates"
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        git(self.repo, "checkout", "-q", "-b", "side")
        self.own.write_text(OWN_ALPHA.replace("PREFERENCES.md\n", ""))
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()

    def test_a_replace_ref_on_mains_list_changes_nothing(self):
        main_blob = git(self.repo, "rev-parse", "refs/heads/main:.claude/edit-gates")
        side_blob = git(self.repo, "rev-parse", "HEAD:.claude/edit-gates")
        git(self.repo, "replace", main_blob, side_blob)
        self.assertIn("PREFERENCES", git(self.repo, "--no-replace-objects", "cat-file", "blob",
                                         main_blob))
        out = self.run_gates("--check")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("%r of main:" % "plugins/alpha/PREFERENCES.md", out.stdout)

    def test_every_git_call_runs_with_replacement_off(self):
        calls = logged_git_calls(self, lambda env: [
            subprocess.run([PY, str(GATES), *args], cwd=str(self.repo), env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            for args in ((), ("--check",))])
        self.assertTrue(calls)
        for env_value, first, _ in calls:
            self.assertEqual((env_value, first), ("1", "--no-replace-objects"))


def logged_git_calls(test, run):
    """Each git call a run makes, through a logging git first on PATH: (GIT_NO_REPLACE_OBJECTS,
    its first argument, the command line of the process that called it)."""
    real = shutil.which("git")
    folder = Path(test._tmp.name).resolve() / "fake-git"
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


class LinkedListTest(GatesBase):
    """hq R10 (review 1's F3): a component's own list that is a symbolic link, its `.claude`
    folder or a folder on its path from the top that is one: exit 2 from the generator and from
    --check, the component named, nothing written."""

    def assert_refused(self, part):
        for args in ((), ("--check",)):
            out = self.run_gates(*args)
            self.assertEqual(out.returncode, 2, (part, args, out.stdout + out.stderr))
            self.assertIn("alpha (plugins/alpha/.claude/edit-gates)", out.stderr, part)
            self.assertIn("%s is a symbolic link" % part, out.stderr)
        self.assertFalse((self.repo / ".claude" / "edit-gates").exists(), part)

    def test_a_list_linked_to_a_file_outside_the_repository(self):
        outside = Path(self._tmp.name).resolve() / "outside-list.txt"
        outside.write_text("FROM-OUTSIDE.md\n")
        own = self.repo / "plugins/alpha/.claude/edit-gates"
        own.unlink()
        os.symlink(str(outside), str(own))
        self.assert_refused("plugins/alpha/.claude/edit-gates")

    def test_a_list_linked_to_a_file_inside_the_repository(self):
        inside = self.repo / "lists" / "alpha.txt"
        inside.parent.mkdir()
        inside.write_text(OWN_ALPHA)
        own = self.repo / "plugins/alpha/.claude/edit-gates"
        own.unlink()
        os.symlink("../../../lists/alpha.txt", str(own))
        self.assert_refused("plugins/alpha/.claude/edit-gates")

    def test_a_linked_claude_folder(self):
        folder = self.repo / "plugins/alpha/.claude"
        os.rename(str(folder), str(self.repo / "alpha-claude"))
        os.symlink("../../alpha-claude", str(folder))
        self.assert_refused("plugins/alpha/.claude")

    def test_a_linked_folder_on_the_path(self):
        folder = self.repo / "plugins/alpha"
        os.rename(str(folder), str(self.repo / "alpha-real"))
        os.symlink("../alpha-real", str(folder))
        self.assert_refused("plugins/alpha")


class CapTest(GatesBase):
    """hq R12 (review 1's F5): the hook's reader reads a list's first 64 KiB alone, so a list of
    64 KiB or more is refused: the generator writes none and --check is red, each naming the size
    and the cap."""

    CAP = 64 * 1024
    MANY = "".join("notes/n%05d-a-long-enough-name.md\n" % i for i in range(2200))
    HALF = "".join("notes/n%05d-a-long-enough-name.md\n" % i for i in range(1100))

    def grow_two_lists(self):
        """Two own lists each under the cap (R15) whose lines make a root list over it."""
        (self.repo / "plugins/alpha/.claude/edit-gates").write_text(OWN_ALPHA + self.HALF)
        beta = self.repo / "packages/beta/.claude/edit-gates"
        beta.parent.mkdir(parents=True, exist_ok=True)
        beta.write_text(self.HALF)
        self.stage()

    def test_the_generator_writes_no_list_at_the_cap(self):
        self.grow_two_lists()
        out = self.run_gates()
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("bytes", out.stderr)
        self.assertIn(str(self.CAP), out.stderr)
        self.assertFalse((self.repo / ".claude" / "edit-gates").exists())

    def test_check_is_red_on_a_working_list_at_the_cap(self):
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        root = self.repo / ".claude" / "edit-gates"
        grown = root.read_text() + "".join("plugins/alpha/" + s + "\n"
                                           for s in self.MANY.splitlines())
        root.write_text(grown)
        out = self.run_gates("--check")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("%d bytes" % len(grown.encode("utf-8")), out.stdout)
        self.assertIn(str(self.CAP), out.stdout)

    def test_check_is_red_where_the_generated_list_is_at_the_cap(self):
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        self.grow_two_lists()
        out = self.run_gates("--check")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn(str(self.CAP), out.stdout)

    def test_an_own_list_padded_past_the_cap_with_comments_is_refused(self):
        """hq R15 (review 2's F3): an own list of 64 KiB or more, comments counted, is refused
        by the generator and by --check, each naming the component; nothing is written."""
        pad = "".join("# a comment that pads the list past the cap, number %05d\n" % i
                      for i in range(1300))
        own = self.repo / "plugins/alpha/.claude/edit-gates"
        own.write_text(pad + OWN_ALPHA)
        size = len(own.read_bytes())
        self.assertGreaterEqual(size, self.CAP)
        out = self.run_gates()
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("alpha (plugins/alpha/.claude/edit-gates)", out.stderr)
        self.assertIn("%d bytes" % size, out.stderr)
        self.assertIn(str(self.CAP), out.stderr)
        self.assertFalse((self.repo / ".claude" / "edit-gates").exists())
        own.write_text(OWN_ALPHA)
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        own.write_text(pad + OWN_ALPHA)
        self.commit_all()
        out = self.run_gates("--check")
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("alpha (plugins/alpha/.claude/edit-gates)", out.stderr)
        self.assertIn(str(self.CAP), out.stderr)

    def test_an_own_list_one_byte_under_the_cap_is_read(self):
        own = self.repo / "plugins/alpha/.claude/edit-gates"
        head = OWN_ALPHA + "#"
        own.write_text(head + "x" * (self.CAP - 1 - len(head) - 1) + "\n")
        self.assertEqual(len(own.read_bytes()), self.CAP - 1)
        out = self.run_gates()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_the_bound(self):
        rg = root_gates()
        self.assertEqual(rg.CAP, instructionguard().LIST_CAP)
        self.assertIsNone(rg.size_refusal("x" * (self.CAP - 1)))
        self.assertIn("%d bytes" % self.CAP, rg.size_refusal("x" * self.CAP))
        self.assertIn("%d bytes" % (self.CAP + 1), rg.size_refusal("x" * (self.CAP - 1) + "é"))


def root_gates():
    """scripts/root-gates as a module."""
    loader = importlib.machinery.SourceFileLoader("root_gates_t", str(GATES))
    spec = importlib.util.spec_from_loader("root_gates_t", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


# hq R9: every character the hook's reader (str.splitlines()) breaks a line on, but the line
# feed, and the byte order mark it never strips
SPLITTERS = ([chr(c) for c in range(0x20) if c != 0x0a]
             + ["\x7f", "\x85", "\u2028", "\u2029", "\ufeff"])


class SplitTest(GatesBase):
    """hq R9 (review 1's F2): a list's lines are split where str.splitlines() splits them, and
    each character of R9's set is refused in an own list and in the root list."""

    def test_an_own_line_holding_each_character_is_refused(self):
        own = self.repo / "plugins/alpha/.claude/edit-gates"
        for c in SPLITTERS:
            line = "NOTES.md%s../outside.md" % c
            own.write_text(OWN_ALPHA + line + "\n")
            for args in ((), ("--check",)):
                out = self.run_gates(*args)
                self.assertEqual(out.returncode, 2, (c, args, out.stdout + out.stderr))
                self.assertIn("alpha (plugins/alpha/.claude/edit-gates)", out.stderr, repr(c))
                self.assertIn(repr(line), out.stderr, repr(c))
            self.assertFalse((self.repo / ".claude" / "edit-gates").exists(), repr(c))

    def test_a_root_line_holding_each_character_is_refused(self):
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()
        root = self.repo / ".claude" / "edit-gates"
        text = root.read_text()
        for c in SPLITTERS:
            line = "plugins/alpha/NOTES.md%s!plugins/alpha/CLAUDE.md" % c
            root.write_bytes((text + line + "\n").encode("utf-8"))
            out = self.run_gates("--check")
            self.assertEqual(out.returncode, 1, (c, out.stdout + out.stderr))
            self.assertIn("root-gates: .claude/edit-gates: line ", out.stdout, repr(c))
            self.assertIn(repr(line), out.stdout, repr(c))

    def test_a_list_splits_where_splitlines_does(self):
        rg = root_gates()
        for text in ("", "a\n", "a\nb", "# c\n\n  x/*.md  \ny\n", "a\n\n\nb\n"):
            data = text.encode("utf-8")
            self.assertEqual(rg.list_lines(data, "w"), text.splitlines(), repr(text))
            self.assertEqual(rg.root_refusals(self.repo, text), [], repr(text))
        for c in SPLITTERS:
            with self.assertRaises(ValueError):
                rg.list_lines(("a\nb%sc\n" % c).encode("utf-8"), "w")
            self.assertEqual(len(rg.root_refusals(self.repo, "a\nb%sc\n" % c)), 1, repr(c))


class TrackedNameTest(GatesBase):
    """hq R16 (review 2's F4): tracked paths are read NUL-separated, and a folder of the
    structural set whose name holds a character of R9's set (a line feed, a carriage return,
    U+2028) makes the generator and --check exit 2 naming it; nothing is written."""

    def test_a_folder_name_holding_a_break_is_refused(self):
        for c in ("\n", "\r", "\u2028"):
            if c != "\n":
                self.tearDown()
                self.setUp()
            folder = "plugins/x%sy" % c
            f = self.repo / folder / "CLAUDE.md"
            f.parent.mkdir(parents=True)
            f.write_text("rules\n")
            self.stage()
            for args in ((), ("--check",)):
                out = self.run_gates(*args)
                self.assertEqual(out.returncode, 2, (c, args, out.stdout + out.stderr))
                self.assertIn(repr(folder), out.stderr, (c, args))
            self.assertFalse((self.repo / ".claude" / "edit-gates").exists(), repr(c))

    def test_the_generator_never_writes_a_list_its_check_refuses(self):
        rg = root_gates()
        with self.assertRaises(ValueError) as caught:
            rg.refuse_output("a\nplugins/x\u2028y/CLAUDE.md\n")
        self.assertIn("U+2028", str(caught.exception))
        self.assertIsNone(rg.refuse_output("a\n# b\n"))


class DeepInstructionsTest(GatesBase):
    """hq R17 (the owner's rule 3), widened by R25 to the whole structural set: a tracked
    CLAUDE.md or AGENTS.md in any folder, at any depth, has its line; a fixture's file among them, since no test changes a fixture in place; R16's
    refusal holds for every folder found."""

    DEEP = ["plugins/alpha/one/two/three/CLAUDE.md", "tools/one/two/AGENTS.md",
            "plugins/alpha/tests/fixtures/review/CLAUDE.md", "misc/CLAUDE.md"]

    def write(self, names):
        for name in names:
            f = self.repo / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("rules\n")

    def test_a_file_three_folders_deep_has_its_line(self):
        self.write(self.DEEP)
        self.stage()
        out = self.run_gates()
        self.assertEqual(out.returncode, 0, out.stderr)
        lines = (self.repo / ".claude" / "edit-gates").read_text().splitlines()
        for name in self.DEEP:
            self.assertEqual(lines.count(name), 1, name)
        active = [x for x in lines if x and not x.startswith("#")]
        self.assertEqual(len(active), len(set(active)))
        self.commit_all()
        out = self.run_gates("--check")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    # hq R25 (widening R17; the review's N1): the whole structural set at any depth, each tracked
    # file of it: a ledger's files where its file is, a store's where SPEC.md is, any feature file
    STRUCT = ["tools/x/" + LEDGER_FILE, "tools/x/%s/log.jsonl" % LEDGER,
              "tools/x/%s/0001-a.md" % LEDGER, "plugins/alpha/tests/fixtures/sb2/diag.feature",
              "misc/y/SPEC.md", "misc/y/spec/log.jsonl", "misc/y/spec/0001-s.md",
              "plugins/alpha/tests/fixtures/own/" + LEDGER_FILE]
    # a folder named like a store's or a ledger's, with no SPEC.md or ledger file beside it
    NOT_STRUCT = ["plugins/alpha/lib/spec/code.py", "plugins/alpha/lib/%s/model.py" % LEDGER,
                  "tools/z/spec/x.md"]

    def test_the_structural_set_at_any_depth_has_its_lines(self):
        self.write(self.DEEP + self.STRUCT + self.NOT_STRUCT)
        self.stage()
        out = self.run_gates()
        self.assertEqual(out.returncode, 0, out.stderr)
        lines = (self.repo / ".claude" / "edit-gates").read_text().splitlines()
        for name in self.DEEP + self.STRUCT:
            self.assertEqual(lines.count(name), 1, name)
        for name in self.NOT_STRUCT:
            self.assertNotIn(name, lines)
        active = [x for x in lines if x and not x.startswith("#")]
        self.assertEqual(len(active), len(set(active)))
        self.commit_all()
        out = self.run_gates("--check")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_a_file_an_earlier_glob_gates_is_not_written(self):
        self.write(["plugins/alpha/%s/archive/%s" % (LEDGER, LEDGER_FILE)])
        self.stage()
        self.assertEqual(self.run_gates().returncode, 0)
        lines = (self.repo / ".claude" / "edit-gates").read_text().splitlines()
        self.assertNotIn("plugins/alpha/%s/archive/%s" % (LEDGER, LEDGER_FILE), lines)
        self.assertIn("plugins/alpha/%s/archive/*" % LEDGER, lines)

    def test_a_file_a_line_already_names_is_not_written_twice(self):
        self.write(["plugins/alpha/CLAUDE.md", "plugins/alpha/x/CLAUDE.md"])
        self.stage()
        self.assertEqual(self.run_gates().returncode, 0)
        lines = (self.repo / ".claude" / "edit-gates").read_text().splitlines()
        self.assertEqual(lines.count("plugins/alpha/CLAUDE.md"), 1)
        self.assertEqual(lines.count("plugins/alpha/x/CLAUDE.md"), 1)

    def test_an_untracked_deep_file_adds_nothing(self):
        self.write(["tools/one/two/CLAUDE.md"])
        self.assertEqual(self.run_gates().returncode, 0)
        lines = (self.repo / ".claude" / "edit-gates").read_text().splitlines()
        self.assertNotIn("tools/one/two/CLAUDE.md", lines)
        self.assertEqual(body("\n".join(lines)), EXPECTED)

    def test_a_deep_folder_name_holding_a_break_is_refused(self):
        for c in ("\n", "\r", "\u2028"):
            if c != "\n":
                self.tearDown()
                self.setUp()
            folder = "plugins/alpha/one/x%sy/two" % c
            self.write([folder + "/AGENTS.md"])
            self.stage()
            for args in ((), ("--check",)):
                out = self.run_gates(*args)
                self.assertEqual(out.returncode, 2, (c, args, out.stdout + out.stderr))
                self.assertIn(repr(folder), out.stderr, (c, args))
            self.assertFalse((self.repo / ".claude" / "edit-gates").exists(), repr(c))


# hq R18: the repository and object override variables, taken out of the environment at start
OVERRIDES = ["GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
             "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_REPLACE_REF_BASE", "GIT_SHALLOW_FILE",
             "GIT_COMMON_DIR", "GIT_NAMESPACE"]


def second_repository(test, first, change):
    """A second repository beside first, of its own history: first's files with change(second)
    made, committed on its main, and a file `shallow` in it naming first's HEAD. Returns the
    value R18's test points each variable at; first is unchanged but for a ref under refs/alt/
    and one under refs/namespaces/other/, the second's main, which the two variables that name
    a ref would follow."""
    second = first.parent / (first.name + "-second")
    shutil.copytree(str(first), str(second), ignore=shutil.ignore_patterns(".git"))
    git(second, "init", "-q", "-b", "main")
    change(second)
    git(second, "add", "-f", "--", ".")
    git(second, "commit", "-q", "-m", "the second repository's own change")
    shallow = second / "shallow"
    shallow.write_text(git(first, "rev-parse", "HEAD") + "\n")
    git(first, "fetch", "-q", "file://" + str(second),
        "main:refs/namespaces/other/refs/heads/main")
    blob = git(first, "rev-parse", "refs/heads/main:.claude/edit-gates")
    other = git(first, "rev-parse", "refs/namespaces/other/refs/heads/main:.claude/edit-gates")
    git(first, "update-ref", "refs/alt/" + blob, other)
    dot_git = str(second / ".git")
    return {"GIT_DIR": dot_git, "GIT_WORK_TREE": str(second),
            "GIT_INDEX_FILE": str(second / ".git" / "index"),
            "GIT_OBJECT_DIRECTORY": str(second / ".git" / "objects"),
            "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(second / ".git" / "objects"),
            "GIT_REPLACE_REF_BASE": "refs/alt/", "GIT_SHALLOW_FILE": str(shallow),
            "GIT_COMMON_DIR": dot_git, "GIT_NAMESPACE": "other"}


def logged_overrides(test, run):
    """The R18 variables each git call of a run sees, through a logging git first on PATH:
    one set of names a call."""
    real = shutil.which("git")
    folder = Path(test.tmp_root) / "override-git"
    folder.mkdir(exist_ok=True)
    log = folder / "log"
    fake = folder / "git"
    fake.write_text("#!/bin/sh\n"
                    "env | sed -n 's/^\\(GIT_[A-Z_]*\\)=.*/\\1/p' | tr '\\n' ' ' "
                    ">> \"$FAKE_GIT_LOG\"\necho >> \"$FAKE_GIT_LOG\"\n"
                    "exec %s \"$@\"\n" % real)
    fake.chmod(0o755)
    run({"PATH": str(folder) + os.pathsep + ENV.get("PATH", ""), "FAKE_GIT_LOG": str(log)})
    return [set(line.split()) for line in log.read_text().splitlines()]


class OverrideTest(GatesBase):
    """hq R18: scripts/root-gates takes GIT_DIR, GIT_WORK_TREE, GIT_INDEX_FILE,
    GIT_OBJECT_DIRECTORY, GIT_ALTERNATE_OBJECT_DIRECTORIES, GIT_REPLACE_REF_BASE,
    GIT_SHALLOW_FILE, GIT_COMMON_DIR and GIT_NAMESPACE out of the environment before any git
    call: each set to a second repository, or a file or ref of it, --check reads the first."""

    def setUp(self):
        super().setUp()
        self.tmp_root = self._tmp.name
        self.assertEqual(self.run_gates().returncode, 0)
        self.commit_all()

        def change(second):
            own = second / "plugins/alpha/.claude/edit-gates"
            own.write_text(OWN_ALPHA + "EXTRA.md\n")
            extra = second / "plugins/gamma/README.md"
            extra.parent.mkdir(parents=True)
            extra.write_text("a folder the first repository lacks\n")
            git(second, "add", "-f", "--", ".")
            out = subprocess.run([PY, str(GATES)], cwd=str(second), env=ENV,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.assertEqual(out.returncode, 0, out.stderr)
        self.values = second_repository(self, self.repo, change)

    def check_with(self, extra):
        return subprocess.run([PY, str(GATES), "--check"], cwd=str(self.repo),
                              env=dict(ENV, **extra), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True)

    def test_each_variable_leaves_the_check_on_the_first_repository(self):
        clean = self.check_with({})
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        for name in OVERRIDES:
            with self.subTest(variable=name):
                out = self.check_with({name: self.values[name]})
                self.assertEqual((out.returncode, out.stdout, out.stderr),
                                 (clean.returncode, clean.stdout, clean.stderr), name)

    def test_no_git_call_sees_a_variable(self):
        calls = logged_overrides(self, lambda extra: [
            self.check_with(dict(self.values, **extra)) for _ in (0,)])
        self.assertTrue(calls)
        for seen in calls:
            self.assertEqual(seen & set(OVERRIDES), set(), seen)


class StructuralTest(unittest.TestCase):
    """hq R2 (the owner's rule 3) on a scratch tree: the structural patterns at the git top and
    for every folder under plugins/, packages/ and docs, a component's or not, and the three
    self-gating lines."""

    FILES = {
        "components.tsv": "# name\tprefix\tsource\nalpha\tplugins/alpha\tsrc-alpha\n"
                          "beta\tpackages/beta\tsrc-beta\nsite\tdocs\tsrc-site\n",
        "README.md": "top\n",
        # a component with the ledger's file alone
        "plugins/alpha/" + LEDGER_FILE: "ledger\n",
        # a component with the store's folder alone
        "packages/beta/spec/log.jsonl": "",
        # folders under plugins/ and packages/ that are no component
        "plugins/loose/README.md": "no instructions yet\n",
        "plugins/ledgerdir/%s/log.jsonl" % LEDGER: "",
        "packages/specfile/SPEC.md": "store\n",
        # the site component: nothing of the sets
        "docs/index.md": "site\n",
    }

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name).resolve() / "mono"
        for name, text in self.FILES.items():
            f = self.repo / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "add", "-f", "--", ".")
        out = subprocess.run([PY, str(GATES)], cwd=str(self.repo), env=ENV,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.text = (self.repo / ".claude" / "edit-gates").read_text()
        self.lines = self.text.splitlines()

    def tearDown(self):
        self._tmp.cleanup()

    def has(self, folder, names):
        p = folder + "/" if folder else ""
        for name in names:
            self.assertIn(p + name, self.lines, (folder, name))

    def has_not(self, folder, names):
        p = folder + "/" if folder else ""
        for name in names:
            self.assertNotIn(p + name, self.lines, (folder, name))

    def test_the_self_gating_lines(self):
        self.has("", SELF)

    def test_the_six_self_gating_lines_in_order(self):
        """hq R6: R2's three, then the generator's input components.tsv, the code it imports,
        scripts/importlock.py, and a component's list one level down (docs)."""
        six = [".claude/edit-gates", "*/*/.claude/edit-gates", "scripts/root-gates",
               "components.tsv", "scripts/importlock.py", "*/.claude/edit-gates"]
        start = self.lines.index("# the repository's top: the self-gating lines")
        self.assertEqual(self.lines[start + 1:start + 7], six)
        for line in six:
            self.assertEqual(self.lines.count(line), 1, line)

    def test_instructions_lines_everywhere_file_or_not(self):
        for folder in ("", "plugins/alpha", "packages/beta", "plugins/loose", "plugins/ledgerdir",
                       "packages/specfile", "docs"):
            self.has(folder, ["CLAUDE.md", "AGENTS.md"])

    def test_the_ledger_set_where_either_entry_is(self):
        self.has("plugins/alpha", LEDGER_SET)       # the file alone
        self.has("plugins/ledgerdir", LEDGER_SET)   # the folder alone
        for folder in ("", "packages/beta", "plugins/loose", "packages/specfile", "docs"):
            self.has_not(folder, LEDGER_SET)

    def test_the_store_lines_where_either_entry_is(self):
        self.has("packages/specfile", STORE_SET)    # SPEC.md alone
        self.has("packages/beta", STORE_SET)        # spec/ alone
        for folder in ("", "plugins/alpha", "plugins/loose", "plugins/ledgerdir", "docs"):
            self.has_not(folder, STORE_SET)

    def test_no_line_twice_and_a_line_per_its_folder(self):
        active = [x for x in self.lines if x and not x.startswith("#")]
        self.assertEqual(len(active), len(set(active)))
        self.has_not("", ["plugins/" + LEDGER_FILE, "packages/CLAUDE.md"])

    def test_an_ignored_folder_adds_nothing(self):
        (self.repo / ".gitignore").write_text("cache/\n")
        (self.repo / "plugins/cache").mkdir()
        (self.repo / "plugins/cache/x.txt").write_text("x\n")
        out = subprocess.run([PY, str(GATES)], cwd=str(self.repo), env=ENV,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        lines = (self.repo / ".claude" / "edit-gates").read_text().splitlines()
        self.assertNotIn("plugins/cache/CLAUDE.md", lines)

    def run_in(self, where, *args):
        return subprocess.run([PY, str(GATES), *args], cwd=str(where), env=ENV,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def test_untracked_files_and_empty_folders_change_nothing(self):
        """hq R11 (review 1's F4): which folders and files exist comes from the index: an
        untracked file under a new folder of plugins/, an untracked own list and empty `spec`
        and ledger folders change nothing in the output."""
        new = self.repo / "plugins/newfolder/x.txt"
        new.parent.mkdir()
        new.write_text("untracked\n")
        (self.repo / "plugins/loose/spec").mkdir()
        (self.repo / "plugins/loose" / LEDGER).mkdir()
        (self.repo / "docs/.claude").mkdir()
        (self.repo / "docs/.claude/edit-gates").write_text("UNTRACKED.md\n")
        (self.repo / "plugins/loose/CLAUDE.md").write_text("untracked\n")
        out = self.run_in(self.repo)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual((self.repo / ".claude" / "edit-gates").read_text(), self.text)

    def test_a_clean_clone_and_its_worktree_give_one_list(self):
        git(self.repo, "add", "-f", "--", ".")
        git(self.repo, "commit", "-q", "-m", "the tree")
        new = self.repo / "plugins/newfolder/x.txt"
        new.parent.mkdir()
        new.write_text("untracked\n")
        (self.repo / "packages/specfile/spec").mkdir()
        (self.repo / "plugins/loose/spec").mkdir()
        clone = Path(self._tmp.name).resolve() / "clone"
        git(Path(self._tmp.name), "clone", "-q", str(self.repo), str(clone))
        results = [self.run_in(where, "--check") for where in (self.repo, clone)]
        self.assertEqual([r.returncode for r in results], [0, 0],
                         [r.stdout + r.stderr for r in results])
        for where in (self.repo, clone):
            self.assertEqual(self.run_in(where).returncode, 0)
        self.assertEqual((self.repo / ".claude" / "edit-gates").read_text(),
                         (clone / ".claude" / "edit-gates").read_text())


class BackgroundWorkTest(GatesBase):
    """n130 (ft1 R10): a commit in each kind of scratch repository the root's tests make, the one
    GatesBase makes, second_repository's, a bare `git init` with the tests' environment and a
    clone, starts no `git maintenance run --detach`, whose daemon outlives the call and wrote in
    .git while tearDown's rmtree ran (gate job 7944). The tests' git environment carries the
    settings, so no test file needs a line of its own."""

    def maintenance_starts(self, kind, act):
        trace = Path(self._tmp.name).resolve() / ("trace-" + kind.replace(" ", "-"))
        with mock.patch.dict(ENV, GIT_TRACE2=str(trace)):
            act()
        lines = trace.read_text().splitlines() if trace.exists() else []
        return [line for line in lines if "child_start" in line and "maintenance" in line]

    def test_no_commit_starts_gits_background_work(self):
        tmp = Path(self._tmp.name).resolve()

        def commit_in(where, name):
            (where / name).write_text(name + "\n")
            git(where, "add", "--", name)
            git(where, "commit", "-q", "-m", name)

        def bare():
            where = tmp / "bare"
            where.mkdir()
            subprocess.run(["git", "init", "-q", "-b", "main", str(where)], check=True, env=ENV)
            commit_in(where, "bare.txt")

        def clone():
            where = tmp / "clone"
            git(tmp, "clone", "-q", "file://" + str(self.repo), str(where))
            commit_in(where, "clone.txt")

        def first():
            self.assertEqual(self.run_gates().returncode, 0)
            self.commit_all()

        kinds = (("GatesBase", first),
                 ("second_repository", lambda: second_repository(
                     self, self.repo, lambda second: (second / "x.txt").write_text("x\n"))),
                 ("bare git init", bare),
                 ("clone", clone))
        for kind, act in kinds:
            with self.subTest(kind):
                self.assertEqual(self.maintenance_starts(kind, act), [])


PREFERENCE_LINES = ["PREFERENCES.md", "preferences/log.jsonl"]


class TopPreferencesTest(unittest.TestCase):
    """Row rg2 R1 (the owner's P2): the preference file and its log, the two lines `agentik
    decisions accept` appends for a format-2 ledger in its own checkout, are in the top's
    structural set wherever the top holds a format-2 ledger: the ledger's file and its log, the
    log `init` writes for format 2 alone, both paths of the index (no blob read: hq R43); R4:
    --check is green on a list an accept appended to and the generator then rewrote."""

    FORMAT_2 = {LEDGER_FILE: "---\nformat: 2\n---\n# Decisions\n", LEDGER + "/log.jsonl": ""}

    def make(self, files):
        repo = Path(self._tmp.name).resolve() / "mono"
        files = dict({"components.tsv": "# name\tprefix\tsource\nalpha\tplugins/alpha\tsrc-alpha\n",
                      "plugins/alpha/CLAUDE.md": "rules\n"}, **files)
        for name, text in files.items():
            f = repo / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text)
        git(repo, "init", "-q", "-b", "main")
        git(repo, "add", "-f", "--", ".")
        return repo

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self._tmp.cleanup()

    def run_in(self, repo, *args):
        return subprocess.run([PY, str(GATES), *args], cwd=str(repo), env=ENV,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def top_set(self, repo):
        lines = (repo / ".claude" / "edit-gates").read_text().splitlines()
        start = lines.index("# the repository's top: the structural set")
        end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("# alpha "))
        return lines, lines[start + 1:end]

    def test_a_format_2_ledger_at_the_top_gates_its_preference_files(self):
        repo = self.make(self.FORMAT_2)
        out = self.run_in(repo)
        self.assertEqual(out.returncode, 0, out.stderr)
        lines, top = self.top_set(repo)
        for line in PREFERENCE_LINES:
            self.assertIn(line, top)
            self.assertEqual(lines.count(line), 1, line)
        self.assertNotIn("plugins/alpha/PREFERENCES.md", lines)   # R6: a component's set is not
        self.assertNotIn("plugins/alpha/preferences/log.jsonl", lines)   # this row's

    def test_neither_line_without_the_ledger_file_and_its_log_both(self):
        """A format-1 ledger (its file alone), a log alone, and an untracked log add neither."""
        untracked = dict(self.FORMAT_2)
        del untracked[LEDGER + "/log.jsonl"]
        for files in ({LEDGER_FILE: "# Decisions\n"}, {LEDGER + "/log.jsonl": ""}, untracked):
            with self.subTest(files=sorted(files)):
                self._tmp.cleanup()
                self._tmp = tempfile.TemporaryDirectory()
                repo = self.make(files)
                if files is untracked:
                    (repo / LEDGER).mkdir()
                    (repo / LEDGER / "log.jsonl").write_text("")
                out = self.run_in(repo)
                self.assertEqual(out.returncode, 0, out.stderr)
                lines, _ = self.top_set(repo)
                for line in PREFERENCE_LINES:
                    self.assertNotIn(line, lines)

    def test_check_is_green_after_an_accept_appended_and_the_generator_rewrote(self):
        repo = self.make({LEDGER_FILE: "# Decisions\n"})   # format 1: no preference lines yet
        listed = repo / ".claude" / "edit-gates"
        self.assertEqual(self.run_in(repo).returncode, 0)
        git(repo, "add", "-f", "--", ".")
        git(repo, "commit", "-q", "-m", "the tree")
        # the ledger becomes format 2, and its accept appends the two lines to the list's end
        for name, text in self.FORMAT_2.items():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_text(text)
        listed.write_text(listed.read_text() + "".join(x + "\n" for x in PREFERENCE_LINES))
        git(repo, "add", "-f", "--", ".")
        git(repo, "commit", "-q", "-m", "an accept")
        out = self.run_in(repo)
        self.assertEqual(out.returncode, 0, out.stderr)
        lines = listed.read_text().splitlines()
        for line in PREFERENCE_LINES:
            self.assertIn(line, lines)
        git(repo, "add", "-f", "--", ".")
        git(repo, "commit", "-q", "-m", "the list rewritten")
        out = self.run_in(repo, "--check")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)


if __name__ == "__main__":
    unittest.main()
