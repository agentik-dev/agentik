"""agentik_core.settle: the screen a landing runs over `main..<branch>` (hq ADR 136, design/57
section 7.2 Step 2, design/59 section 3.3). Ported from the Step 2 prototype's 60 tests, with the
union of both lists after realpath and case folding, a branch whose own list is weaker than
main's, every list at any depth, the build-recipe report and the scrubbed listings added.

Every repository here is a scratch one under a temp folder, with made-up identities, a HOME of
its own and no global or system git configuration; no test reads a real checkout.

    cd packages/commons && /usr/bin/python3 -m unittest tests/test_settle.py
"""

import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "lib"
if sys.path[:1] != [str(LIB)]:
    sys.path.insert(0, str(LIB))
from agentik_core import settle  # noqa: E402

SETTLE = LIB / "agentik_core" / "settle.py"
FAKE1, FAKE2, FAKE3 = "1" * 40, "2" * 40, "3" * 40
DATE = "2026-01-01T00:00:00+0000"
LIST = ".claude/edit-gates"
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
WORK = None

ROOT_LIST = """\
# a made-up root list
CLAUDE.md
DECISIONS.md
decisions/log.jsonl
decisions/[0-9]*.md
plugins/alpha/CLAUDE.md
plugins/alpha/SECRET.md
plugins/alpha/DECISIONS.md
plugins/alpha/decisions/log.jsonl
plugins/beta/CLAUDE.md
"""
FILES = {
    LIST: ROOT_LIST,
    "README.md": "hello\n",
    "CLAUDE.md": "# root rules\n",
    "DECISIONS.md": "# root ledger\n",
    "decisions/log.jsonl": "{}\n",
    "decisions/0001-first.md": "one\n",
    "plugins/alpha/.claude/edit-gates": "CLAUDE.md\nSECRET.md\nNESTED-ONLY.md\n",
    "plugins/alpha/CLAUDE.md": "# alpha rules\n",
    "plugins/alpha/SECRET.md": "alpha secret\n",
    "plugins/alpha/NESTED-ONLY.md": "gated by the nested list alone\n",
    "plugins/alpha/DECISIONS.md": "# alpha ledger\n",
    "plugins/alpha/decisions/log.jsonl": "{}\n",
    "plugins/alpha/code.py": "x = 1\n",
    "plugins/beta/CLAUDE.md": "# beta rules\n",
    "plugins/beta/code.py": "y = 2\n",
}


def setUpModule():
    global WORK
    WORK = Path(tempfile.mkdtemp(prefix="settle-test-")).resolve()


def tearDownModule():
    shutil.rmtree(str(WORK), ignore_errors=True)


def fixture_env():
    home = WORK / "home"
    home.mkdir(parents=True, exist_ok=True)
    return {
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "HOME": str(home),
        "LANG": "en_US.UTF-8",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Test Builder",
        "GIT_AUTHOR_EMAIL": "builder@example.invalid",
        "GIT_COMMITTER_NAME": "Test Builder",
        "GIT_COMMITTER_EMAIL": "builder@example.invalid",
        "GIT_AUTHOR_DATE": DATE,
        "GIT_COMMITTER_DATE": DATE,
    }


class Repo:
    def __init__(self, name, files=None):
        self.path = WORK / name
        if self.path.exists():
            shutil.rmtree(str(self.path))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.env = fixture_env()
        subprocess.run(["git", "-C", str(WORK), "init", "-q", "-b", "main", str(self.path)],
                       env=self.env, check=True)
        files = FILES if files is None else files
        self.write_files(files)
        self.git("add", "-f", "--", *files)
        self.git("commit", "-q", "-m", "initial")

    def git(self, *args, stdin=None, check=True, env=None):
        out = subprocess.run(["git", "-C", str(self.path)] + list(args), input=stdin,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             env=env or self.env)
        if check and out.returncode != 0:
            raise AssertionError("git %s: %s" % (" ".join(args), out.stderr.decode()))
        return out.stdout.decode("utf-8", "surrogateescape").strip()

    def write_files(self, files):
        for rel, text in files.items():
            p = self.path / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")

    def change(self, files, msg="change", remove=()):
        self.write_files(files)
        for rel in remove:
            self.git("rm", "-q", "--", rel)
        if files:
            self.git("add", "-f", "--", *files)
        self.git("commit", "-q", "-m", msg)

    def side(self, name="side"):
        self.git("checkout", "-q", "-b", name)

    def add_entry(self, mode, oid, path, msg="an entry"):
        """Add an index entry by mode and object id (a gitlink, a case variant)."""
        self.git("update-index", "--add", "--cacheinfo", "%s,%s,%s" % (mode, oid, path))
        self.git("commit", "-q", "-m", msg)

    def hash_blob(self, data):
        return self.git("hash-object", "-w", "--stdin", stdin=data)

    def symlink(self, rel, target, msg="a link"):
        p = self.path / rel
        if p.exists() or p.is_symlink():
            p.unlink()
        p.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(target, str(p))
        self.git("add", "-f", "--", rel)
        self.git("commit", "-q", "-m", msg)

    def root_entry_commit(self, name, mode, typ, oid, branch="side"):
        """A commit on `branch` whose root tree gains one entry built by mktree, for names git's
        index refuses (`.GIT`, an HFS-ignorable spelling of `.git`)."""
        head = self.git("rev-parse", "HEAD")
        lines = self.git("ls-tree", "-z", head + "^{tree}").split("\0")
        body = "".join(ln + "\n" for ln in lines if ln) + "%s %s %s\t%s\n" % (mode, typ, oid, name)
        tree = self.git("mktree", stdin=body.encode("utf-8"))
        commit = self.git("commit-tree", tree, "-p", head, "-m", "a root entry")
        self.git("update-ref", "refs/heads/" + branch, commit)


def verdict(repo, branch="side", authorised=()):
    return settle.screen(str(repo.path), branch, authorised=authorised, env=repo.env)


def run_settle(repo, branch="side", authorised=()):
    """The refusals as (reason, path, detail) triples."""
    v = verdict(repo, branch, authorised)
    if v.code == settle.EXIT_ERROR:
        raise AssertionError("settle error: %s" % v.error)
    return [(r.reason, r.path, r.detail) for r in v.refusals]


def traced(repo, branch="side"):
    trace = []
    s = settle.Settle(str(repo.path), branch, env=repo.env, trace=trace)
    s.run()
    return [tuple(r) for r in s.refusals], trace


def run_cli(repo, branch="side", extra_env=None, args=()):
    env = dict(repo.env)
    env.update(extra_env or {})
    out = subprocess.run([sys.executable, "-I", str(SETTLE), str(repo.path), branch]
                         + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                         cwd=str(repo.path))
    return out.returncode, (out.stdout + out.stderr).decode("utf-8", "replace")


def reasons(refusals):
    return {r for r, _p, _d in refusals}


def paths(refusals, reason):
    return {p for r, p, _d in refusals if r == reason}


class Base(unittest.TestCase):
    def repo(self):
        return Repo(self.id().rsplit(".", 1)[-1][5:60])


class Interface(Base):
    """R1: design/59 section 3.3's interface."""

    def test_screen_returns_a_verdict_and_never_raises(self):
        r = self.repo()
        r.side()
        r.change({"plugins/alpha/SECRET.md": "leaked\n"})
        v = verdict(r)
        self.assertEqual(v.code, settle.EXIT_REFUSED)
        self.assertIsNone(v.error)
        self.assertIsInstance(v.refusals, tuple)
        self.assertEqual(v.refusals[0], settle.Refusal("gated", "plugins/alpha/SECRET.md",
                                                       v.refusals[0].detail))
        self.assertEqual(v.stats["commits"], 1)
        missing = settle.screen(str(WORK / "no-such-repository"), "side")
        self.assertEqual(missing.code, settle.EXIT_ERROR)
        self.assertTrue(missing.error)
        self.assertEqual(missing.refusals, ())
        self.assertEqual(settle.screen(str(r.path), "no-such-branch", env=r.env).code,
                         settle.EXIT_ERROR)

    def test_an_accepted_verdict(self):
        r = self.repo()
        r.side()
        r.change({"README.md": "fine\n"})
        v = verdict(r)
        self.assertEqual((v.code, v.refusals, v.error), (0, (), None))

    def test_main_has_no_authorised_flag(self):
        r = self.repo()
        r.side()
        r.change({"plugins/alpha/SECRET.md": "owner's edit\n"})
        rc, out = run_cli(r, args=["--authorised", "plugins/alpha/SECRET.md"])
        self.assertEqual(rc, 2, out)
        self.assertIn("usage", out)

    def test_main_in_process_prints_one_line_a_finding(self):
        r = self.repo()
        r.side()
        r.change({"plugins/alpha/SECRET.md": "a\n", "CLAUDE.md": "b\n"})
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(io.StringIO()):
            old = dict(os.environ)
            try:
                os.environ.clear()
                os.environ.update(r.env)
                rc = settle.main(["settle", str(r.path), "side"])
            finally:
                os.environ.clear()
                os.environ.update(old)
        self.assertEqual(rc, 1)
        lines = [ln for ln in buf.getvalue().splitlines() if ln.startswith("settle: refused: ")]
        self.assertEqual(len(lines), 2, buf.getvalue())
        self.assertIn("settle: refused: gated: CLAUDE.md: ", buf.getvalue())

    def test_the_range_scan_time_is_printed_never_asserted(self):
        r = self.repo()
        r.side()
        for n in range(5):
            r.change({"plugins/beta/code.py": "y = %d\n" % n})
        v = verdict(r)
        self.assertIn("seconds", v.stats)
        print("\n[Q2] settle range scan: %d commits, %d paths in %.3f s"
              % (v.stats["commits"], v.stats["tip_paths"], v.stats["seconds"]))


class Accepted(Base):
    def test_a_clean_branch_is_accepted(self):
        r = self.repo()
        r.side()
        r.change({"README.md": "hello again\n", "plugins/beta/new.py": "z = 3\n"})
        self.assertEqual(run_settle(r), [])
        rc, out = run_cli(r)
        self.assertEqual(rc, 0, out)
        self.assertIn("accepted", out)

    def test_an_empty_range_is_accepted(self):
        r = self.repo()
        r.side()
        self.assertEqual(run_settle(r), [])

    def test_a_branch_merging_main_back_is_not_refused_for_mains_gated_change(self):
        r = self.repo()
        r.side()
        r.change({"plugins/beta/code.py": "y = 3\n"})
        r.git("checkout", "-q", "main")
        r.change({"plugins/alpha/SECRET.md": "changed on main by the owner\n"})
        r.git("checkout", "-q", "side")
        r.git("merge", "-q", "--no-ff", "-m", "merge main", "main")
        self.assertEqual(run_settle(r), [])

    def test_the_mr3g_control_merge_union_stays_accepted(self):      # F1f
        r = self.repo()
        r.side()
        r.change({"plugins/alpha/.gitattributes": "decisions/log.jsonl merge=union\n"})
        self.assertEqual(run_settle(r), [])

    def test_a_branch_adding_patterns_to_the_list_is_accepted(self):
        r = self.repo()
        r.side()
        r.change({LIST: ROOT_LIST + "plugins/beta/extra.md\n"})
        self.assertEqual(run_settle(r), [])


class Gated(Base):
    def test_a_gated_path_is_refused(self):
        r = self.repo()
        r.side()
        r.change({"plugins/alpha/SECRET.md": "leaked\n"})
        ref = run_settle(r)
        self.assertEqual(paths(ref, "gated"), {"plugins/alpha/SECRET.md"})
        rc, out = run_cli(r)
        self.assertEqual(rc, 1)
        self.assertIn("refused: gated: plugins/alpha/SECRET.md", out)

    def test_an_authorised_path_is_accepted(self):
        r = self.repo()
        r.side()
        r.change({"plugins/alpha/SECRET.md": "owner's edit\n"})
        self.assertEqual(run_settle(r, authorised=["plugins/alpha/SECRET.md"]), [])

    def test_authorising_one_path_leaves_another_refused(self):
        r = self.repo()
        r.side()
        r.change({"plugins/alpha/SECRET.md": "a\n", "CLAUDE.md": "b\n"})
        ref = run_settle(r, authorised=["plugins/alpha/SECRET.md"])
        self.assertEqual(paths(ref, "gated"), {"CLAUDE.md"})

    def test_a_deleted_gated_path_is_refused(self):
        r = self.repo()
        r.side()
        r.change({}, remove=["plugins/beta/CLAUDE.md"])
        self.assertIn("plugins/beta/CLAUDE.md", paths(run_settle(r), "gated"))

    def test_a_glob_pattern_gates_and_stays_in_one_part(self):
        r = self.repo()
        r.side()
        r.change({"decisions/0042-new.md": "n\n", "decisions/notes.md": "free\n",
                  "decisions/sub/9.md": "deeper\n"})
        self.assertEqual(paths(run_settle(r), "gated"), {"decisions/0042-new.md"})

    def test_a_branch_cannot_drop_a_pattern_of_main(self):
        r = self.repo()
        r.side()
        r.change({LIST: ROOT_LIST.replace("plugins/alpha/SECRET.md\n", ""),
                  "plugins/alpha/SECRET.md": "now unguarded?\n"})
        ref = run_settle(r)
        self.assertIn("plugins/alpha/SECRET.md", paths(ref, "gated"))
        self.assertIn(LIST, paths(ref, "list-drops-pattern"))

    def test_deleting_the_list_drops_every_pattern_and_is_refused(self):
        r = self.repo()
        r.side()
        r.change({"CLAUDE.md": "x\n"}, remove=[LIST])
        ref = run_settle(r)
        self.assertIn("CLAUDE.md", paths(ref, "gated"))
        self.assertIn(LIST, paths(ref, "list-drops-pattern"))

    def test_a_nested_list_is_add_only_too(self):
        r = self.repo()
        r.side()
        r.change({"plugins/alpha/.claude/edit-gates": "CLAUDE.md\n"})
        self.assertIn("plugins/alpha/.claude/edit-gates",
                      paths(run_settle(r), "list-drops-pattern"))

    def test_a_nested_lists_pattern_gates_under_its_own_folder(self):
        r = self.repo()
        r.side()
        r.change({"plugins/alpha/NESTED-ONLY.md": "changed\n", "NESTED-ONLY.md": "free\n"})
        self.assertEqual(paths(run_settle(r), "gated"), {"plugins/alpha/NESTED-ONLY.md"})

    def test_a_pattern_the_branch_adds_gates_the_branch_itself(self):
        r = self.repo()
        r.side()
        r.change({LIST: ROOT_LIST + "plugins/beta/code.py\n",
                  "plugins/beta/code.py": "y = 99\n"})
        self.assertEqual(paths(run_settle(r), "gated"), {"plugins/beta/code.py"})

    def test_a_case_variant_of_a_gated_path_is_gated(self):
        r = self.repo()
        r.side()
        r.add_entry("100644", r.hash_blob(b"folded onto SECRET.md\n"), "Plugins/Alpha/secret.md")
        ref = run_settle(r)
        self.assertIn("Plugins/Alpha/secret.md", paths(ref, "gated"))
        self.assertIn("case-collision", reasons(ref))

    def test_a_change_reverted_inside_the_range_is_still_refused(self):
        # design/59 section 6 Q8: the commits reach main, so a reverted change still counts
        r = self.repo()
        r.side()
        r.change({"plugins/alpha/SECRET.md": "for a moment\n"})
        r.change({"plugins/alpha/SECRET.md": FILES["plugins/alpha/SECRET.md"]})
        self.assertEqual(paths(run_settle(r), "gated"), {"plugins/alpha/SECRET.md"})

    def test_a_folder_line_gates_everything_under_it(self):
        r = self.repo()
        r.git("checkout", "-q", "main")
        r.change({LIST: ROOT_LIST + "plugins/gamma/\n"})
        r.side()
        r.change({"plugins/gamma/deep/file.txt": "x\n"})
        self.assertEqual(paths(run_settle(r), "gated"), {"plugins/gamma/deep/file.txt"})

    def test_a_path_gated_by_its_real_path_through_mains_link(self):
        r = self.repo()
        r.git("checkout", "-q", "main")
        r.symlink("docs", "plugins/beta", msg="main links docs to beta")
        r.side()
        r.git("rm", "-q", "docs")
        r.change({"docs/CLAUDE.md": "written where main's link pointed\n"})
        ref = run_settle(r)
        self.assertIn("docs/CLAUDE.md", paths(ref, "gated"))
        self.assertTrue(any("real path plugins/beta/CLAUDE.md" in d for _r, _p, d in ref))

    def test_union_of_main_and_branch_lists_after_realpath_and_case_folding(self):
        # design/57 section 7.2: patterns(main's list) and patterns(the branch's list), each
        # changed path taken through main's links and folded as APFS folds it
        r = self.repo()
        r.git("checkout", "-q", "main")
        r.symlink("docs", "plugins/alpha", msg="main links docs to alpha")
        r.symlink("notes", "plugins/beta", msg="main links notes to beta")
        r.side()
        r.git("rm", "-q", "docs", "notes")
        r.change({LIST: ROOT_LIST + "plugins/beta/ADDED.md\n",
                  "DOCS/Secret.MD": "through main's link, by main's list, folded\n",
                  "NOTES/added.md": "through main's link, by the branch's list, folded\n",
                  "DOCS/free.md": "through main's link, gated by nothing\n"})
        ref = run_settle(r)
        self.assertEqual(paths(ref, "gated"), {"DOCS/Secret.MD", "NOTES/added.md"}, ref)
        details = {p: d for rs, p, d in ref if rs == "gated"}
        self.assertIn("plugins/alpha/Secret.MD", details["DOCS/Secret.MD"])
        self.assertIn("plugins/beta/added.md", details["NOTES/added.md"])

    def test_a_branch_whose_own_list_is_weaker_than_mains_is_screened_by_mains(self):
        r = self.repo()
        r.git("checkout", "-q", "main")
        r.change({LIST: ROOT_LIST + "plugins/gamma/\n", "plugins/gamma/rules.md": "g\n"})
        r.side()
        r.change({LIST: ROOT_LIST + "plugins/gamma/only-this.md\n",
                  "plugins/gamma/rules.md": "weakened, then changed\n"})
        ref = run_settle(r)
        self.assertEqual(paths(ref, "gated"), {"plugins/gamma/rules.md"})
        self.assertIn(LIST, paths(ref, "list-drops-pattern"))
        self.assertTrue(any("plugins/gamma" in d for rs, _p, d in ref
                            if rs == "list-drops-pattern"))

    # The batch read's B2 (R6): a list is screened as the merge with main would leave it.

    def merge_tree_list(self, r, path):
        mt = subprocess.run(["git", "-C", str(r.path), "merge-tree", "--write-tree", "main",
                             "side"], env=r.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        tree = mt.stdout.decode().split("\n", 1)[0]
        return mt.returncode, r.git("cat-file", "blob", "%s:%s" % (tree, path))

    def test_R6_a_merge_with_main_that_drops_a_pattern_of_mains_is_refused(self):
        """The batch read's duplicated-pattern case: main's nested list holds SECRET.md twice;
        the branch drops the first copy, main the second after the fork. Each tip still holds it;
        the clean merge holds neither."""
        nested = "plugins/alpha/.claude/edit-gates"
        r = self.repo()
        r.change({nested: "SECRET.md\nCLAUDE.md\nNESTED-ONLY.md\nOTHER.md\nSECRET.md\n"})
        r.side()
        r.change({nested: "CLAUDE.md\nNESTED-ONLY.md\nOTHER.md\nSECRET.md\n"}, "drop one copy")
        r.git("checkout", "-q", "main")
        r.change({nested: "SECRET.md\nCLAUDE.md\nNESTED-ONLY.md\nOTHER.md\n"}, "drop the other")
        r.git("checkout", "-q", "side")
        self.assertEqual(self.merge_tree_list(r, nested),
                         (0, "CLAUDE.md\nNESTED-ONLY.md\nOTHER.md"))
        ref = run_settle(r)
        self.assertEqual(paths(ref, "list-drops-pattern"), {nested}, ref)
        self.assertTrue(any("secret.md" in d for rs, _p, d in ref if rs == "list-drops-pattern"))
        with self.subTest(case="a list the merge leaves conflicted is still read at the tip"):
            r = self.repo()
            r.side()
            r.change({nested: "CLAUDE.md\nNESTED-ONLY.md\n"}, "drop SECRET.md")
            r.git("checkout", "-q", "main")
            r.change({nested: "CLAUDE.md\nSECRET.md (main's edit)\nNESTED-ONLY.md\n"}, "edit")
            r.git("checkout", "-q", "side")
            self.assertEqual(self.merge_tree_list(r, nested)[0], 1)
            self.assertIn(nested, paths(run_settle(r), "list-drops-pattern"))

    def test_R6_a_branch_behind_a_main_that_added_a_pattern_is_accepted(self):
        """The batch read's note 3: main adds a pattern after the fork, or moves a folder that
        holds a list, and the branch touches no list. The merge keeps main's list whole."""
        r = self.repo()
        r.side()
        r.change({"notes.txt": "n\n"}, "a note")
        r.git("checkout", "-q", "main")
        r.change({LIST: ROOT_LIST + "docs/**\n"}, "a pattern on main")
        r.git("checkout", "-q", "side")
        self.assertEqual(run_settle(r), [])
        with self.subTest(case="main moves a folder that holds a list"):
            r = self.repo()
            r.side()
            r.change({"notes.txt": "n\n"}, "a note")
            r.git("checkout", "-q", "main")
            r.git("mv", "plugins/alpha", "plugins/alpha2")
            r.git("commit", "-q", "-m", "a folder moved on main")
            r.git("checkout", "-q", "side")
            self.assertEqual(run_settle(r), [])
        with self.subTest(case="the branch empties a list whose folder main moves"):
            r = self.repo()
            r.side()
            r.change({"plugins/alpha/.claude/edit-gates": "# none\n"}, "empty the list")
            r.git("checkout", "-q", "main")
            r.git("mv", "plugins/alpha", "plugins/alpha2")
            r.git("commit", "-q", "-m", "a folder moved on main")
            r.git("checkout", "-q", "side")
            self.assertIn("plugins/alpha2/.claude/edit-gates",
                          paths(run_settle(r), "list-drops-pattern"))


class Names(Base):
    def test_F2a_a_case_variant_of_the_list_is_refused(self):
        r = self.repo()
        r.side()
        r.add_entry("100644", r.hash_blob(b"# empty!\n"), ".claude/EDIT-GATES")
        ref = run_settle(r)
        self.assertIn("case-collision", reasons(ref))
        self.assertIn(".claude/EDIT-GATES", paths(ref, "list-spelling"))
        rc, out = run_cli(r)
        self.assertEqual(rc, 1)
        self.assertIn(".claude/EDIT-GATES", out)

    def test_F2b_a_ledger_beside_its_case_variant_is_refused(self):
        r = self.repo()
        r.side()
        r.add_entry("100644", r.hash_blob(b"# empty!\n"), "decisions.md")
        ref = run_settle(r)
        self.assertTrue(any(p in ("DECISIONS.md", "decisions.md") and "decisions.md" in d
                            for _r, p, d in ref if _r == "case-collision"))

    def test_two_folders_equal_after_folding_are_refused(self):
        r = self.repo()
        r.side()
        r.add_entry("100644", r.hash_blob(b"x\n"), "Plugins/delta/x.py")
        self.assertIn("case-collision", reasons(run_settle(r)))

    def test_a_lone_mixed_case_list_spelling_is_refused(self):
        r = self.repo()
        r.side()
        r.change({"plugins/beta/.Claude/Edit-Gates": "CLAUDE.md\n"})
        self.assertIn("plugins/beta/.Claude/Edit-Gates", paths(run_settle(r), "list-spelling"))

    def test_a_unicode_normalization_variant_collides(self):
        r = self.repo()
        r.change({"café.md": "nfc\n"})
        r.side()
        # mktree reads stdin, so git's argv precomposition on macOS cannot fold the NFD name
        r.root_entry_commit("café.md", "100644", "blob", r.hash_blob(b"nfd\n"))
        self.assertIn("café.md", r.git("ls-tree", "--name-only", "-z", "side")
                      .split("\0"))
        self.assertIn("case-collision", reasons(run_settle(r)))

    def test_a_nested_git_folder_is_refused(self):
        for name in (".GIT", ".g‌it"):
            with self.subTest(name=name):
                r = Repo("nested_git_%d" % len(name))
                blob = r.hash_blob(b"[core]\n")
                sub = r.git("mktree", stdin=("100644 blob %s\tconfig\n" % blob).encode())
                r.root_entry_commit(name, "040000", "tree", sub)
                self.assertIn("nested-git", reasons(run_settle(r)))


class Attributes(Base):
    def attr(self, folder, line, expect_word):
        r = self.repo()
        r.side()
        r.change({(folder + "/" if folder else "") + ".gitattributes": line + "\n"})
        ref = run_settle(r)
        self.assertIn("attributes", reasons(ref), ref)
        self.assertTrue(any(expect_word in d for _r, _p, d in ref if _r == "attributes"), ref)
        rc, out = run_cli(r)
        self.assertEqual(rc, 1)
        return ref

    def test_F1a_working_tree_encoding(self):
        self.attr("", LIST + " working-tree-encoding=UTF-16LE", "working-tree-encoding")

    def test_F1b_eol_on_the_list(self):
        self.attr("", LIST + " eol=crlf", "eol")

    def test_F1c_filter(self):
        self.attr("", LIST + " filter=x", "filter")

    def test_F1d_diff(self):
        self.attr("", LIST + " diff=x", "diff")

    def test_F1e_merge_driver(self):
        self.attr("", LIST + " merge=x", "merge")

    def test_ident_and_text_on_a_nested_list(self):
        self.attr("plugins/alpha", ".claude/edit-gates ident", "ident")
        self.attr("plugins/alpha", ".claude/edit-gates -text", "text")

    def test_crlf_on_the_list(self):
        self.attr("", LIST + " crlf", "crlf")

    def test_a_filter_at_depth_on_ordinary_files(self):
        self.attr("plugins/beta", "*.py filter=lfs", "filter")

    def test_a_macro_that_sets_a_filter(self):
        r = self.repo()
        r.side()
        r.change({".gitattributes": "[attr]quiet filter=x\nREADME.md quiet\n"})
        ref = run_settle(r)
        self.assertTrue(any("filter" in d for _r, _p, d in ref if _r == "attributes"))
        self.assertIn("README.md", paths(ref, "attributes"))      # by git check-attr

    def test_a_rule_naming_no_tracked_path_is_refused_by_its_text(self):
        self.attr("", "not-here-yet.txt working-tree-encoding=UTF-16", "working-tree-encoding")

    def test_an_attribute_added_then_removed_inside_the_range(self):
        r = self.repo()
        r.side()
        r.change({".gitattributes": LIST + " filter=x\n"})
        r.change({}, remove=[".gitattributes"])
        ref = run_settle(r)
        self.assertTrue(any("commit" in d for _r, _p, d in ref if _r == "attributes"), ref)

    def test_a_local_info_attributes_file_cannot_mask_the_branchs_rule(self):
        r = self.repo()
        r.side()
        r.change({".gitattributes": LIST + " filter=x\n"})
        (r.path / ".git" / "info").mkdir(exist_ok=True)
        (r.path / ".git" / "info" / "attributes").write_text(LIST + " !filter\n")
        self.assertIn(".gitattributes", paths(run_settle(r), "attributes"))

    def test_binary_diff_unset_is_refused(self):
        # design/59 section 6 Q8: `-diff` hides a file's change from a review's diff
        self.attr("", "*.bin -diff", "diff")

    def test_a_case_variant_of_gitattributes(self):
        r = self.repo()
        r.side()
        r.add_entry("100644", r.hash_blob(b"README.md filter=x\n"), "plugins/beta/.GITATTRIBUTES")
        ref = run_settle(r)
        self.assertIn("plugins/beta/.GITATTRIBUTES", paths(ref, "attributes-spelling"))
        self.assertIn("plugins/beta/.GITATTRIBUTES", paths(ref, "attributes"))

    def test_merge_union_text_binary_stay_accepted(self):
        r = self.repo()
        r.side()
        r.change({"plugins/beta/.gitattributes": "a.log merge=union\nb.log merge=text\n"
                  "c.log merge=binary\nd.log merge\ne.log -merge\n"})
        self.assertEqual(run_settle(r), [])


class Links(Base):
    def test_F3a_a_link_at_a_gated_path(self):
        r = self.repo()
        r.side()
        r.symlink("plugins/beta/CLAUDE.md", "/etc/hosts")
        ref = run_settle(r)
        self.assertIn("plugins/beta/CLAUDE.md", paths(ref, "symlink"))

    def test_F3b_a_link_out_of_the_repository(self):
        r = self.repo()
        r.side()
        r.symlink("plugins/alpha/spec/escape", "/etc/hosts")
        self.assertIn("plugins/alpha/spec/escape", paths(run_settle(r), "symlink-outside"))

    def test_F3c_the_list_committed_as_a_link(self):
        r = self.repo()
        r.side()
        r.symlink(LIST, "../README.md")
        ref = run_settle(r)
        self.assertIn(LIST, paths(ref, "symlink"))
        self.assertIn(LIST, paths(ref, "list-not-a-file"))

    def test_F3c_the_checkouts_list_linked_outside_is_refused_and_untouched(self):
        r = self.repo()
        r.side()
        r.change({"README.md": "fine\n"})
        outside = WORK / "F3c-outside.txt"
        original = b"OUTSIDE FILE, NOT PART OF THE REPOSITORY\n"
        outside.write_bytes(original)
        (r.path / LIST).unlink()
        os.symlink(str(outside), str(r.path / LIST))
        rc, out = run_cli(r)
        self.assertIn(rc, (1, 2))
        self.assertIn(LIST, out)
        self.assertIn("symbolic link", out)
        self.assertEqual(outside.read_bytes(), original)

    def test_a_link_at_a_folder_above_a_gated_path(self):
        r = self.repo()
        r.side()
        r.git("rm", "-q", "-r", "plugins/beta")
        r.symlink("plugins/beta", "../README.md")
        ref = run_settle(r)
        self.assertIn("plugins/beta", paths(ref, "symlink"))

    def test_a_link_pointing_at_a_gated_file(self):
        r = self.repo()
        r.side()
        r.symlink("notes/rules.md", "../CLAUDE.md")
        self.assertIn("notes/rules.md", paths(run_settle(r), "symlink"))

    def test_a_link_inside_the_repository_to_a_plain_file_is_accepted(self):
        r = self.repo()
        r.side()
        r.symlink("plugins/beta/alias.py", "code.py")
        self.assertEqual(run_settle(r), [])


class LinkKind(Base):
    """R10: a tracked link's kind is read from git's mode, so a link to a file is that file and
    no folder above a path a `**/` pattern gates; a link at a gated path is still refused."""

    def repo_with_a_link_to_a_file(self):
        files = dict(FILES, **{LIST: ROOT_LIST + "**/.gitattributes\n",
                               "plugins/beta/run": "#!/bin/sh\n"})
        r = Repo(self.id().rsplit(".", 1)[-1][5:60], files)
        r.symlink("plugins/beta/scripts/record", "../run", msg="a link to a file on main")
        return r

    def test_main_to_main_with_a_link_to_a_file_under_a_starstar_list_is_accepted(self):
        r = self.repo_with_a_link_to_a_file()
        v = verdict(r, "main")
        self.assertEqual((v.code, v.refusals), (settle.EXIT_OK, ()), v.error)

    def test_a_branch_beside_a_link_to_a_file_under_a_starstar_list_is_accepted(self):
        r = self.repo_with_a_link_to_a_file()
        r.side()
        r.change({"README.md": "fine\n"})
        self.assertEqual(run_settle(r), [])
        r.symlink("plugins/beta/alias.py", "code.py", msg="a second link to a file")
        self.assertEqual(run_settle(r), [])

    def test_a_branch_that_adds_a_link_at_a_gated_path_is_still_refused(self):
        r = self.repo_with_a_link_to_a_file()
        r.side()
        r.symlink("plugins/beta/.gitattributes", "../../README.md")
        self.assertIn("plugins/beta/.gitattributes", paths(run_settle(r), "symlink"))

    def test_a_branch_that_points_the_link_at_a_gated_file_is_refused(self):
        r = self.repo_with_a_link_to_a_file()
        r.side()
        r.symlink("plugins/beta/scripts/record", "../CLAUDE.md", msg="retarget")
        self.assertIn("plugins/beta/scripts/record", paths(run_settle(r), "symlink"))

    def test_a_link_to_a_folder_still_counts_as_a_folder_above(self):
        r = self.repo_with_a_link_to_a_file()
        r.side()
        r.symlink("tools", "plugins/beta/scripts", msg="a link to a folder holding no gated path")
        self.assertIn("tools", paths(run_settle(r), "symlink"))


class PhysicalLinks(Base):
    """R12 and R13, review 2's closed table: a link is judged in the tree of each commit of the
    range that holds that 120000 entry, resolved physically (one component at a time, a link at
    any prefix followed before a `..` is applied, at most 40 links). Each row runs under a list
    that gates `plugins/*/hooks/hooks.json` and again under a `**/` list."""

    LISTS = (("plain", "plugins/*/hooks/hooks.json\n"), ("starstar", "**/hooks/hooks.json\n"))
    L = "plugins/x/hooks"

    def start(self, label, pattern, before=()):
        files = dict(FILES, **{LIST: ROOT_LIST + pattern,
                               "file": "a regular file\n",
                               "deep/inner/keep": "kept\n",
                               "deep/file/hooks.json": '{"hooks": "branch"}\n',
                               "deep/hooks.json": "{}\n",
                               "plugins/x/keep.txt": "kept\n"})
        r = Repo(self.id().rsplit(".", 1)[-1][5:50] + "-" + label, files)
        for step in before:                      # commits on main, before the branch starts
            self.put(r, **step)
        r.side()
        return r

    @staticmethod
    def put(r, entries=(), remove=(), msg="a step"):
        """One commit, by index plumbing: `remove` first, then each (path, mode, bytes)."""
        for path in remove:
            r.git("update-index", "--force-remove", "--", path)
        for path, mode, data in entries:
            r.git("update-index", "--add", "--replace", "--cacheinfo",
                  "%s,%s,%s" % (mode, r.hash_blob(data), path))
        r.git("commit", "-q", "-m", msg)

    def each(self, steps, expect, path=None, refused_as=("symlink",), before=(), variant="",
             after=()):
        path = path or self.L
        for label, pattern in self.LISTS:
            with self.subTest(list=label, variant=variant):
                r = self.start(label + variant, pattern, before)
                for step in steps:
                    self.put(r, **step)
                self.on_main(r, after)
                if expect == "accepted":
                    v = verdict(r)
                    self.assertEqual((v.code, v.refusals), (settle.EXIT_OK, ()), v.error)
                else:
                    ref = run_settle(r)
                    self.assertTrue(any(p == path and why in refused_as for why, p, _d in ref),
                                    ref)

    def link(self, path, target):
        return (path, settle.SYMLINK, target.encode("utf-8"))

    def on_main(self, r, steps):
        """Commits on main after the branch's fork point (main moves past it), by plumbing; the
        branch's HEAD is put back after."""
        if not steps:
            return
        r.git("symbolic-ref", "HEAD", "refs/heads/main")
        r.git("read-tree", "main")
        for step in steps:
            self.put(r, **step)
        r.git("symbolic-ref", "HEAD", "refs/heads/side")
        r.git("read-tree", "side")

    def test_row01_a_link_at_the_gated_path_itself_is_refused(self):
        self.each([dict(entries=[self.link(self.L + "/hooks.json", "../../../file")])],
                  "refused", path=self.L + "/hooks.json")

    def test_row02_a_link_to_a_regular_file_is_accepted(self):
        self.each([dict(entries=[self.link(self.L, "../../file")])], "accepted")

    def test_row03_a_dotdot_after_a_link_resolves_physically_to_a_folder(self):     # F1
        self.each([dict(entries=[self.link("sub", "deep/inner"),
                                 self.link(self.L, "../../sub/../file")])], "refused")

    def test_row04_a_link_to_a_folder_is_refused(self):
        self.each([dict(entries=[self.link(self.L, "../../deep")])], "refused")

    def test_row05_a_link_to_a_link_to_a_regular_file_is_accepted(self):
        self.each([dict(entries=[self.link("alias", "file"),
                                 self.link(self.L, "../../alias")])], "accepted")

    def test_row06_dangling_outside_or_over_40_links_is_refused(self):
        outside = ("symlink", "symlink-outside")
        with self.subTest(case="dangling"):
            self.each([dict(entries=[self.link(self.L, "../../missing")])], "refused")
        with self.subTest(case="outside"):
            self.each([dict(entries=[self.link(self.L, "../../../elsewhere")])], "refused",
                      refused_as=outside)
        with self.subTest(case="outside through a link"):
            self.each([dict(entries=[self.link("up", ".."),
                                     self.link(self.L, "../../up/elsewhere")])], "refused",
                      refused_as=outside)
        with self.subTest(case="41 links"):
            chain = [self.link("l%02d" % i, "l%02d" % (i + 1)) for i in range(39)]
            chain.append(self.link("l39", "file"))           # l00 is 40 links from the file
            self.each([dict(entries=chain + [self.link(self.L, "../../l00")])], "refused")

    def test_row07_a_folder_link_in_a_middle_commit_then_a_file_at_the_tip(self):   # F2
        self.each([dict(entries=[self.link(self.L, "../../deep")]),
                   dict(entries=[(self.L, "100644", b"a file now\n")])], "refused")

    def test_row08_a_folder_link_in_a_middle_commit_then_a_file_link_at_the_tip(self):  # F2
        self.each([dict(entries=[self.link(self.L, "../../deep")]),
                   dict(entries=[self.link(self.L, "../../file")])], "refused")

    def test_row09_a_file_link_in_a_middle_commit_then_a_folder_link_at_the_tip(self):
        self.each([dict(entries=[self.link(self.L, "../../file")]),
                   dict(entries=[self.link(self.L, "../../deep")])], "refused")

    def test_row10_a_file_link_in_every_commit_that_holds_the_path_is_accepted(self):
        # The first target is gone at the tip, and so is the link: each is judged where held.
        self.each([dict(entries=[("other", "100644", b"another file\n"),
                                 self.link(self.L, "../../other")]),
                   dict(entries=[self.link(self.L, "../../file")]),
                   dict(remove=[self.L, "other"])], "accepted")


    # R15 and R16, review 3's rows: every link is judged in every commit of the range whose
    # tree holds it, one carried unchanged from main included; lookups match git's names
    # exactly, and a case twin at any component of the link's path keeps both checks.

    def unchanged(self, link_steps, middle, back, expect):
        """The link on main and never touched by the branch, then the link added once in the
        range; the branch's middle commit changes the target alone and its tip changes it back."""
        with self.subTest(case="on main"):
            self.each([middle, back], expect, before=link_steps, variant="-main")
        with self.subTest(case="added once"):
            self.each(link_steps + [middle, back], expect, variant="-once")

    def test_row11_an_unchanged_link_whose_target_is_a_folder_in_a_middle_commit(self):  # R15
        self.unchanged([dict(entries=[self.link(self.L, "../../file")])],
                       dict(remove=["file"],
                            entries=[("file/hooks.json", "100644", b'{"hooks": "branch"}\n')]),
                       dict(remove=["file/hooks.json"],
                            entries=[("file", "100644", b"a regular file\n")]),
                       "refused")

    def test_row12_an_unchanged_link_through_a_component_turned_folder_link(self):  # R15
        self.unchanged([dict(entries=[("sub/file", "100644", b"a regular file under a folder\n"),
                                      self.link(self.L, "../../sub/file")])],
                       dict(remove=["sub/file"], entries=[self.link("sub", "deep")]),
                       dict(remove=["sub"],
                            entries=[("sub/file", "100644", b"a regular file under a folder\n")]),
                       "refused")

    def test_row13_a_link_beside_a_regular_file_and_a_folder_equal_but_for_case(self):  # R16
        twins = [("File", "100644", b"a regular file\n"),
                 ("file/hooks.json", "100644", b'{"hooks": "branch"}\n')]
        for target in ("../../file", "../../File"):
            with self.subTest(target=target):
                self.each([dict(remove=["file"], entries=twins + [self.link(self.L, target)]),
                           dict(remove=["File", "file/hooks.json", self.L],
                                entries=[("file", "100644", b"a regular file\n")])],
                          "refused", variant="-lower" if target.endswith("file") else "-title")

    def test_row14_a_link_to_a_regular_file_of_exact_case_is_accepted(self):  # R16
        self.each([dict(entries=[self.link(self.L, "../../file")])], "accepted")

    def test_row15_a_link_whose_case_differs_from_the_file_resolves_to_nothing(self):  # R16
        self.each([dict(entries=[self.link(self.L, "../../FILE")])], "refused")

    # The second row's R1 and R2, review 4's F1 and F2: a tree that holds one path twice is
    # refused `duplicate`, and the tree the merge with main would make is screened beside the
    # tip and the range.

    BRANCH = b'{"hooks": "branch"}\n'

    def dup_commit(self, r, msg):
        """A commit on side whose root holds `file` twice, a blob and a tree holding hooks.json
        (git mktree --missing; git fsck's duplicateEntries), the parent side's tip."""
        tip = r.git("rev-parse", "refs/heads/side")
        root = r.git("ls-tree", tip).splitlines()
        inner = r.git("mktree", "--missing", stdin=(
            "100644 blob %s\thooks.json\n" % r.hash_blob(self.BRANCH)).encode())
        body = "".join(ln + "\n" for ln in root) + "040000 tree %s\tfile\n" % inner
        tree = r.git("mktree", "--missing", stdin=body.encode())
        names = [ln.split("\t", 1)[1] for ln in r.git("ls-tree", tree).splitlines()]
        self.assertEqual(names.count("file"), 2, names)
        commit = r.git("commit-tree", tree, "-p", tip, "-m", msg)
        r.git("update-ref", "refs/heads/side", commit)
        return commit

    def duplicate(self, clean_tip):
        for label, pattern in self.LISTS:
            with self.subTest(list=label):
                r = self.start(label, pattern)
                self.put(r, entries=[self.link(self.L, "../../file")], msg="A a link to file")
                a = r.git("rev-parse", "side")
                b = self.dup_commit(r, "B file twice")
                if clean_tip:
                    c = r.git("commit-tree", a + "^{tree}", "-p", b, "-m", "C clean")
                    r.git("update-ref", "refs/heads/side", c)
                v = verdict(r)
                self.assertEqual(v.code, settle.EXIT_REFUSED, v.error)
                self.assertIn(("duplicate", "file"), [(x.reason, x.path) for x in v.refusals])

    def test_row16_a_tree_holding_one_path_twice_at_the_tip_is_refused(self):  # dup_tip
        self.duplicate(clean_tip=False)

    def test_row17_a_tree_holding_one_path_twice_in_a_middle_commit_is_refused(self):  # dup_mid
        self.duplicate(clean_tip=True)

    def test_row18_a_stale_base_is_screened_in_the_tree_the_merge_with_main_makes(self):
        s1 = dict(remove=["file"], entries=[("file/hooks.json", "100644", self.BRANCH)],
                  msg="S1 file is a folder")
        m2 = dict(entries=[self.link(self.L, "../../file")], msg="M2 a link to file")
        with self.subTest(case="stale base"):
            self.each([s1], "refused", after=[m2], variant="-stale")
        with self.subTest(case="rebased onto that main"):
            self.each([s1], "refused", before=[m2], variant="-rebased")

    def test_row19_a_conflicted_merge_is_screened_on_the_tree_it_wrote(self):
        for label, pattern in self.LISTS:
            with self.subTest(list=label):
                r = self.start(label + "-conflict", pattern)
                self.put(r, remove=["file"], entries=[
                    ("file/hooks.json", "100644", self.BRANCH),
                    ("README.md", "100644", b"the branch's line\n")], msg="S1")
                self.on_main(r, [dict(entries=[self.link(self.L, "../../file"),
                                               ("README.md", "100644", b"main's line\n")],
                                      msg="M2")])
                ref = run_settle(r)
                self.assertIn(("symlink", self.L), [(why, p) for why, p, _d in ref])
                mt = subprocess.run(["git", "-C", str(r.path), "merge-tree", "--write-tree",
                                     "main", "side"], env=r.env, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE)
                self.assertEqual(mt.returncode, 1, mt.stdout)     # git calls it conflicted

    def test_row20_main_an_ancestor_reads_one_tree_and_a_merge_writes_nothing(self):
        r = self.start("ancestor", self.LISTS[0][1])
        self.put(r, entries=[("plugins/x/new.txt", "100644", b"new\n")])
        top = str(r.path.resolve())

        def calls(name):
            _ref, trace = traced(r)
            return [(argv[argv.index(top) + 1:], src) for argv, src in trace
                    if argv[argv.index(top) + 1] == name]

        def snapshot():
            return {str(p): (p.lstat().st_size, p.lstat().st_mtime_ns)
                    for p in sorted((r.path / ".git").rglob("*"))}
        with self.subTest(case="main an ancestor of the tip"):
            tip = r.git("rev-parse", "side")
            self.assertEqual(calls("merge-tree"), [])
            self.assertEqual(len([a for a, _s in calls("ls-tree") if tip in a]), 1)
        with self.subTest(case="main past the fork point"):
            self.on_main(r, [dict(entries=[("plugins/x/main.txt", "100644", b"main\n")])])
            before = snapshot()
            merges = calls("merge-tree")
            self.assertEqual(len(merges), 1, merges)
            self.assertEqual(merges[0][1], EMPTY_TREE)          # no attribute of the repository
            self.assertEqual(snapshot(), before)               # no object, ref or index written

    def test_row21_a_merge_git_cannot_make_is_refused_naming_its_exit(self):
        r = self.start("unrelated", self.LISTS[0][1])
        root = r.git("commit-tree", r.git("rev-parse", "main^{tree}"), "-m", "an unrelated root")
        r.git("update-ref", "refs/heads/side", root)
        merge = [(p, d) for why, p, d in run_settle(r) if why == "merge"]
        self.assertEqual(len(merge), 1, merge)
        self.assertIn("exited 128", merge[0][1])

    def test_row22_a_rename_on_main_carrying_a_branch_file_to_a_gated_path_is_refused(self):
        """R4 (review 1's F1): main moves `foo/` to `plugins/y/hooks/` after the fork point and the
        branch adds `foo/hooks.json`, a path no pattern names; the merge with main holds the
        branch's bytes at a gated path. Refused `gated` whatever the merge configuration holds:
        git's default named in the repository, `merge.directoryRenames=true` there, the same in
        a global file (GIT_CONFIG_GLOBAL at a temp file, which settle never reads but a
        landing's merge does), and nothing set."""
        gated = "plugins/y/hooks/hooks.json"
        before = [dict(entries=[("foo/a.txt", "100644", b"a\n"), ("foo/b.txt", "100644", b"b\n")],
                       msg="M1 foo")]
        rename = dict(remove=["foo/a.txt", "foo/b.txt"],
                      entries=[("plugins/y/hooks/a.txt", "100644", b"a\n"),
                               ("plugins/y/hooks/b.txt", "100644", b"b\n")],
                      msg="M2 foo renamed to plugins/y/hooks")
        glob = WORK / "global-directory-renames"
        glob.write_text("[merge]\n\tdirectoryRenames = true\n", encoding="utf-8")
        configs = (("default", "conflict", None, 1), ("true", "true", None, 0),
                   ("global", None, str(glob), 0), ("none", None, None, 1))
        for cfg, local, global_file, landing_rc in configs:
            for label, pattern in self.LISTS:
                with self.subTest(config=cfg, list=label):
                    r = self.start("%s-rename-%s" % (label, cfg), pattern, before)
                    self.put(r, entries=[("foo/hooks.json", "100644", self.BRANCH)], msg="S1")
                    self.on_main(r, [rename])
                    if local:
                        r.git("config", "merge.directoryRenames", local)
                    env = dict(r.env, GIT_CONFIG_GLOBAL=global_file or "/dev/null")
                    mt = subprocess.run(["git", "-C", str(r.path), "merge-tree", "--write-tree",
                                         "main", "side"], env=env, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE)
                    self.assertEqual(mt.returncode, landing_rc, mt.stdout)   # as a landing sees it
                    v = settle.screen(str(r.path), "side", env=env)
                    self.assertEqual(v.code, settle.EXIT_REFUSED, v.error)
                    self.assertIn(("gated", gated), [(x.reason, x.path) for x in v.refusals])
        with self.subTest(case="a non-gated file carried into the folder is accepted"):
            r = self.start("plain-rename-control", self.LISTS[0][1], before)
            self.put(r, entries=[("foo/notes.txt", "100644", b"notes\n")], msg="S1")
            self.on_main(r, [rename])
            v = verdict(r)
            self.assertEqual((v.code, v.refusals), (settle.EXIT_OK, ()), v.error)
        with self.subTest(case="a branch behind main's change to a gated file is accepted"):
            r = self.start("plain-behind-control", self.LISTS[0][1])
            self.put(r, entries=[("plugins/x/notes.txt", "100644", b"notes\n")], msg="S1")
            self.on_main(r, [dict(entries=[("plugins/x/hooks/hooks.json", "100644", b"{}\n")],
                                  msg="M2 main changes a gated file")])
            v = verdict(r, authorised=())
            self.assertEqual((v.code, v.refusals), (settle.EXIT_OK, ()), v.error)

    # The batch read's B1 (R5): which paths settle screens does not hang on rename detection.

    @staticmethod
    def module_text(i, changed):
        lines = ["file %d line %d of a made-up module\n" % (i, k) for k in range(12)]
        if changed:
            lines[5] = "file %d line 5 changed on main\n" % i
        return "".join(lines).encode()

    def merged_hooks(self, r, env):
        """Where a landing's `git merge-tree` under `env` puts the branch's hooks.json."""
        mt = subprocess.run(["git", "-C", str(r.path), "merge-tree", "--write-tree", "main",
                             "side"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        tree = mt.stdout.decode().split("\n", 1)[0]
        names = r.git("ls-tree", "-r", "--name-only", tree).splitlines()
        return mt.returncode, [p for p in names if p.endswith("hooks.json")
                               and p.startswith(("foo/", "plugins/y/"))]

    def test_row23_a_local_rename_setting_does_not_change_the_paths_screened(self):
        """R5: main moves `foo/` to `plugins/y/hooks/` with each file's text changed (inexact
        renames, other basenames) and the branch adds `foo/hooks.json`. A repository that sets
        `merge.renames=false`, or a rename limit of 1, makes git's own merge keep the file at
        `foo/`; settle's merge of main and the tip still carries it to the gated path: refused."""
        gated = "plugins/y/hooks/hooks.json"
        before = [dict(entries=[("foo/a%d.py" % i, "100644", self.module_text(i, False))
                                for i in range(3)], msg="M1 foo")]
        rename = dict(remove=["foo/a%d.py" % i for i in range(3)],
                      entries=[("plugins/y/hooks/b%d.py" % i, "100644", self.module_text(i, True))
                               for i in range(3)],
                      msg="M2 foo renamed to plugins/y/hooks, each file changed")
        configs = (("renames-off", (("merge.renames", "false"),)),
                   ("limit-1", (("merge.renameLimit", "1"), ("diff.renameLimit", "1"))))
        for cfg, pairs in configs:
            for label, pattern in self.LISTS:
                with self.subTest(config=cfg, list=label):
                    r = self.start("%s-%s" % (label, cfg), pattern, before)
                    self.put(r, entries=[("foo/hooks.json", "100644", self.BRANCH)], msg="S1")
                    self.on_main(r, [rename])
                    r.git("config", "merge.directoryRenames", "true")
                    self.assertEqual(self.merged_hooks(r, r.env), (0, [gated]))
                    for key, value in pairs:
                        r.git("config", key, value)
                    self.assertEqual(self.merged_hooks(r, r.env), (0, ["foo/hooks.json"]))
                    v = verdict(r)
                    self.assertEqual(v.code, settle.EXIT_REFUSED, v.error)
                    self.assertIn(("gated", gated), [(x.reason, x.path) for x in v.refusals])

    def test_row24_a_global_rename_limit_above_7000_cannot_hide_a_gated_path(self):
        """R5, the batch read's probe: main moves 7,100 files of `foo/` to `plugins/y/hooks/`,
        each changed, so git's default limit of 7,000 skips inexact rename detection. A temp HOME's
        configuration sets the limit above it, so a landing's merge carries the branch's
        `foo/hooks.json` to the gated path; settle reads no global file and is refused."""
        n, pattern = 7100, self.LISTS[0][1]
        r = Repo("row24-limit", {LIST: pattern})
        stream, mark = [], [0]

        def blob(data):
            mark[0] += 1
            stream.append(b"blob\nmark :%d\ndata %d\n%s\n" % (mark[0], len(data), data))
            return mark[0]

        def commit(ref, msg, parent, ops):
            mark[0] += 1
            stream.append(b"commit %s\nmark :%d\ncommitter Test Builder "
                          b"<builder@example.invalid> 1767225600 +0000\ndata %d\n%s\nfrom %s\n"
                          % (ref, mark[0], len(msg), msg, parent))
            stream.extend(ops)
            stream.append(b"\n")
            return b":%d" % mark[0]

        m1 = commit(b"refs/heads/main", b"M1 foo", r.git("rev-parse", "main").encode(),
                    [b"M 100644 :%d foo/f%05d.py\n" % (blob(self.module_text(i, False)), i)
                     for i in range(n)])
        commit(b"refs/heads/side", b"S1", m1,
               [b"M 100644 :%d foo/hooks.json\n" % blob(self.BRANCH)])
        ops = []
        for i in range(n):
            ops.append(b"D foo/f%05d.py\n" % i)
            ops.append(b"M 100644 :%d plugins/y/hooks/g%05d.py\n"
                       % (blob(self.module_text(i, True)), i))
        commit(b"refs/heads/main", b"M2 foo renamed to plugins/y/hooks, each file changed", m1,
               ops)
        r.git("fast-import", "--quiet", stdin=b"".join(stream))
        home = WORK / "home-limit"
        home.mkdir(exist_ok=True)
        (home / ".gitconfig").write_text("[merge]\n\trenameLimit = %d\n\tdirectoryRenames = true"
                                         "\n" % (2 * n), encoding="utf-8")
        landing = {k: v for k, v in r.env.items() if k != "GIT_CONFIG_GLOBAL"}
        landing["HOME"] = str(home)
        self.assertEqual(self.merged_hooks(r, landing), (0, ["plugins/y/hooks/hooks.json"]))
        v = settle.screen(str(r.path), "side", env=landing)
        self.assertEqual(v.code, settle.EXIT_REFUSED, v.error)
        self.assertIn(("gated", "plugins/y/hooks/hooks.json"),
                      [(x.reason, x.path) for x in v.refusals])


class Gitlinks(Base):
    def test_F4a_a_gitlink_on_a_plain_commit_exits_1_unread(self):
        r = self.repo()
        r.side()
        r.add_entry("160000", FAKE1, "plugins/submod", "a gitlink")
        ref, trace = traced(r)
        self.assertIn("plugins/submod", paths(ref, "gitlink"))
        self.assertFalse([a for a, _s in trace if FAKE1 in " ".join(a)])
        rc, out = run_cli(r)
        self.assertEqual(rc, 1)
        self.assertIn("plugins/submod", out)

    def test_F4b_a_merge_resolving_a_gitlink_exits_1_unread(self):
        r = self.repo()
        r.side()
        r.add_entry("160000", FAKE1, "plugins/submod", "gitlink one")
        r.git("checkout", "-q", "-b", "other", "main")
        r.add_entry("160000", FAKE2, "plugins/submod", "gitlink two")
        r.git("checkout", "-q", "side")
        r.git("merge", "-q", "--no-commit", "-s", "ours", "other", check=False)
        r.git("update-index", "--cacheinfo", "160000,%s,plugins/submod" % FAKE3)
        r.git("commit", "-q", "-m", "merge resolves the gitlink to a third sha")
        self.assertEqual(len(r.git("rev-list", "--parents", "-n", "1", "HEAD").split()), 3)
        ref, trace = traced(r)
        self.assertIn("plugins/submod", paths(ref, "gitlink"))
        for fake in (FAKE1, FAKE2, FAKE3):
            self.assertFalse([a for a, _s in trace if "cat-file" in a and fake in " ".join(a)])
        rc, out = run_cli(r)
        self.assertEqual(rc, 1)
        self.assertNotIn("cat-file", out)

    def test_a_gitlink_added_and_removed_inside_the_range(self):
        r = self.repo()
        r.side()
        r.add_entry("160000", FAKE1, "plugins/submod", "a gitlink")
        r.git("rm", "-q", "--cached", "plugins/submod")
        r.git("commit", "-q", "-m", "gone again")
        self.assertIn("plugins/submod", paths(run_settle(r), "gitlink"))

    def test_r10_a_gitlink_marked_ignored_added_and_removed_inside_the_range(self):
        # R10 (s2-hardening-post-8091-2): main's committed `.gitmodules` or the repository's
        # own config marks `subs/z` ignored; the screen still sees the range's gitlink.
        for i, (case, ignore, config) in enumerate(RenameFixtures.IGNORE_CASES):
            with self.subTest(case=case):
                r = Repo("gl-ignored-%d" % i)
                text = RenameFixtures.gitmodules_text(["subs/z"], ignore).decode()
                r.change({".gitmodules": text}, "main's gitmodules")
                RenameFixtures.set_ignore_config(r, ["subs/z"], config)
                r.side()
                r.add_entry("160000", FAKE1, "subs/z", "a gitlink")
                r.git("rm", "-q", "--cached", "subs/z")
                r.git("commit", "-q", "-m", "gone again")
                self.assertIn("subs/z", paths(run_settle(r), "gitlink"))


class Environment(Base):
    """R3: a caller's GIT_* variable pointed at a clean repository changes nothing."""

    def victim(self):
        clean = Repo("N2_clean")
        clean.side()
        r = self.repo()
        r.side()
        r.change({"plugins/alpha/.claude/edit-gates": "CLAUDE.md\n",
                  LIST: ROOT_LIST.replace("plugins/alpha/SECRET.md\n", ""),
                  "plugins/alpha/SECRET.md": "unguarded\n"})
        side, main = r.git("rev-parse", "side"), r.git("rev-parse", "main")
        r.git("update-ref", "refs/probe-replace/" + side, main)
        r.git("replace", side, main)          # refs/replace/<side> -> main as well
        return r, clean

    def test_N2_each_variable(self):
        r, clean = self.victim()
        cg = str(clean.path / ".git")
        cfg = WORK / "N2-config"
        cfg.write_text("[core]\n\tattributesFile = %s\n" % (WORK / "N2-attrs"))
        variables = [
            {"GIT_DIR": cg}, {"GIT_WORK_TREE": str(clean.path)},
            {"GIT_INDEX_FILE": cg + "/index"}, {"GIT_OBJECT_DIRECTORY": cg + "/objects"},
            {"GIT_ALTERNATE_OBJECT_DIRECTORIES": cg + "/objects"},
            {"GIT_REPLACE_REF_BASE": "refs/probe-replace/"},
            {"GIT_SHALLOW_FILE": cg + "/shallow"}, {"GIT_COMMON_DIR": cg},
            {"GIT_NAMESPACE": "clean"}, {"GIT_DIR": cg, "GIT_WORK_TREE": str(clean.path)},
            {"GIT_ATTR_SOURCE": "main"}, {"GIT_CONFIG": str(cfg)},
            {"GIT_CONFIG_GLOBAL": str(cfg)}, {"GIT_CONFIG_SYSTEM": str(cfg)},
            {"GIT_CONFIG_PARAMETERS": "'core.attributesfile'='/dev/null'"},
            {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.bare",
             "GIT_CONFIG_VALUE_0": "true"},
            {"GIT_ICASE_PATHSPECS": "1"}, {"GIT_EXTERNAL_DIFF": "/usr/bin/true"},
        ]
        self.assertEqual(run_cli(r)[0], 1)
        for extra in variables:
            with self.subTest(variables=sorted(extra)):
                rc, out = run_cli(r, extra_env=extra)
                self.assertEqual(rc, 1, out)
                self.assertIn("refused: gated: plugins/alpha/SECRET.md", out)

    def test_scrubbed_env_removes_every_named_override(self):
        base = dict(os.environ, **{k: "x" for k in settle.NAMED_OVERRIDES})
        base["GIT_ANYTHING_ELSE"] = "x"
        env = settle.scrubbed_env(base)
        for k in settle.NAMED_OVERRIDES + ("GIT_ANYTHING_ELSE",):
            self.assertNotIn(k, env)
        self.assertEqual(env["GIT_CONFIG_NOSYSTEM"], "1")
        self.assertEqual(env["GIT_CONFIG_GLOBAL"], "/dev/null")
        self.assertEqual(env["GIT_GRAFT_FILE"], "/dev/null")
        self.assertNotIn("GIT_ATTR_SOURCE", env)

    def test_listings_and_diffs_take_the_empty_tree_as_attribute_source(self):
        # key R3.2: path listings and diffs read no attributes of the repository's own
        r = self.repo()
        r.side()
        r.change({"plugins/beta/code.py": "y = 3\n"})
        _ref, trace = traced(r)
        seen = set()
        for argv, source in trace:
            cmd = argv[argv.index(str(r.path.resolve())) + 1]
            if cmd in ("ls-tree", "diff-tree"):
                self.assertEqual(source, EMPTY_TREE, argv)
                seen.add(cmd)
            if cmd == "check-attr":
                self.assertTrue(any(a.startswith("--source=") for a in argv), argv)
                seen.add(cmd)
            self.assertIn("--no-replace-objects", argv)
            self.assertIn("core.commitGraph=false", argv)
        self.assertEqual(seen, {"ls-tree", "diff-tree", "check-attr"})

    def test_a_grafts_file_cannot_empty_the_range(self):
        r = self.repo()
        r.side()
        r.change({"plugins/alpha/SECRET.md": "x\n"})
        main, side = r.git("rev-parse", "main"), r.git("rev-parse", "side")
        (r.path / ".git" / "info").mkdir(exist_ok=True)
        (r.path / ".git" / "info" / "grafts").write_text("%s %s\n" % (main, side))
        self.assertEqual(r.git("rev-list", "--count", "main..side"), "0")   # git is fooled
        self.assertIn("plugins/alpha/SECRET.md", paths(run_settle(r), "gated"))

    def test_main_is_read_as_refs_heads_main(self):
        r = self.repo()
        r.side()
        r.change({"plugins/alpha/SECRET.md": "x\n"})
        tip = r.git("rev-parse", "side")
        r.git("tag", "main", tip)                       # refs/tags/main wins over refs/heads
        (r.path / ".git" / "main").write_text(tip + "\n")   # and $GIT_DIR/main over both
        self.assertNotEqual(r.git("rev-parse", "main", check=False), r.git("rev-parse",
                                                                           "refs/heads/main"))
        self.assertIn("plugins/alpha/SECRET.md", paths(run_settle(r), "gated"))
        self.assertEqual(run_cli(r)[0], 1)

    def test_a_branch_ref_is_read_under_refs_heads(self):
        r = self.repo()
        r.side()
        r.change({"plugins/alpha/SECRET.md": "x\n"})
        r.git("tag", "side", "main")                    # a tag named like the branch
        self.assertIn("plugins/alpha/SECRET.md", paths(run_settle(r), "gated"))

    def test_nothing_is_written(self):
        r = self.repo()
        r.side()
        r.change({"plugins/alpha/SECRET.md": "x\n", "Makefile": "all:\n"})

        def snapshot():
            out = {}
            for p in sorted((r.path / ".git").rglob("*")):
                st = p.lstat()
                out[str(p)] = (st.st_size, st.st_mtime_ns)
            return out
        before = snapshot()
        run_cli(r)
        verdict(r)
        self.assertEqual(snapshot(), before)

    def test_errors_exit_2(self):
        r = self.repo()
        self.assertEqual(run_cli(r, branch="no-such-branch")[0], 2)
        self.assertEqual(run_cli(r, args=["--main", "trunk"])[0], 2)


class Identity(Base):
    """A commit under the scrubbed environment never takes a derived identity."""

    def test_use_config_only_refuses_a_derived_identity(self):
        r = self.repo()
        r.write_files({"README.md": "r31\n"})
        r.git("add", "--", "README.md")
        bare = settle.scrubbed_env({"PATH": "/usr/bin:/bin", "HOME": str(WORK / "home")})
        out = subprocess.run(["git", *settle.COMMIT_CONFIG, "-C", str(r.path), "commit", "-q",
                              "-m", "no identity"], env=bare, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE)
        self.assertEqual(out.returncode, 128)

    def test_an_explicit_identity_is_the_commits(self):
        r = self.repo()
        r.write_files({"README.md": "r31\n"})
        r.git("add", "--", "README.md")
        env = settle.identity_env("Landing Bot", "landing@example.invalid",
                                  {"PATH": "/usr/bin:/bin", "HOME": str(WORK / "home")})
        subprocess.run(["git", *settle.COMMIT_CONFIG, "-C", str(r.path), "commit", "-q", "-m",
                        "explicit"], env=env, check=True)
        self.assertEqual(r.git("log", "-1", "--format=%ae %ce"),
                         "landing@example.invalid landing@example.invalid")
        with self.assertRaises(ValueError):
            settle.identity_env("", "x@example.invalid")


class BuildTriggers(Base):
    """R4: a changed build-recipe path, at any depth, is reported and refuses nothing."""

    def test_build_recipe_paths_are_reported_not_refused(self):
        r = self.repo()
        r.side()
        recipes = {"Makefile": "all:\n", "plugins/beta/GNUmakefile": "all:\n",
                   "plugins/beta/sub/makefile": "all:\n", "scripts/build": "#!/bin/sh\n",
                   "plugins/beta/scripts/run.sh": "#!/bin/sh\n",
                   "plugins/beta/.claude/settings.json": "{}\n",
                   ".claude/settings.json": "{}\n", "plugins/beta/.gitignore": "*.o\n",
                   ".gitattributes": "plugins/beta/x.log merge=union\n"}
        r.change(dict(recipes, **{"README.md": "not a recipe\n",
                                  "plugins/beta/scriptsx/a.py": "no\n",
                                  "plugins/beta/makefile.md": "no\n"}))
        v = verdict(r)
        self.assertEqual(v.code, settle.EXIT_OK, v.refusals)
        self.assertEqual(set(v.build_triggers), set(recipes))
        self.assertEqual(list(v.build_triggers), sorted(v.build_triggers))
        rc, out = run_cli(r)
        self.assertEqual(rc, 0, out)
        self.assertIn("settle: build-trigger: Makefile", out)

    def test_a_deleted_recipe_and_a_refused_branch_still_report(self):
        r = self.repo()
        r.git("checkout", "-q", "main")
        r.change({"plugins/beta/Makefile": "all:\n"})
        r.side()
        r.change({"plugins/alpha/SECRET.md": "leaked\n"}, remove=["plugins/beta/Makefile"])
        v = verdict(r)
        self.assertEqual(v.code, settle.EXIT_REFUSED)
        self.assertEqual(v.build_triggers, ("plugins/beta/Makefile",))

    def test_a_clean_branch_reports_none(self):
        r = self.repo()
        r.side()
        r.change({"plugins/beta/code.py": "y = 5\n"})
        self.assertEqual(verdict(r).build_triggers, ())

    def test_build_trigger_rule(self):
        for p in ("Makefile", "a/b/GNUmakefile", "MAKEFILE", "scripts/x", "a/scripts/b/c",
                  ".claude/x", "a/.claude/y", ".gitignore", "a/.gitmodules", "a/.git-blame"):
            self.assertTrue(settle.build_trigger(p), p)
        for p in ("README.md", "makefile.md", "scripts", "a/scripts", "a/claude/x",
                  "a/gitignore", "x.git"):
            self.assertFalse(settle.build_trigger(p), p)


class PathBytes(Base):
    """R11: main() never fails on a path's bytes; a path that is not UTF-8 is printed as the
    bytes git names it by."""

    def run_cli_bytes(self, r):
        out = subprocess.run([sys.executable, "-I", str(SETTLE), str(r.path), "side"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=r.env,
                             cwd=str(r.path))
        return out.returncode, out.stdout, out.stderr

    def test_an_accepted_branch_with_a_non_utf8_path_exits_0(self):
        r = self.repo()
        r.side()
        r.add_entry("100755", r.hash_blob(b"#!/bin/sh\n"), "scripts/caf\udce9.sh")
        self.assertEqual(verdict(r).code, settle.EXIT_OK)
        rc, out, err = self.run_cli_bytes(r)
        self.assertEqual(rc, 0, err)
        self.assertIn(b"settle: build-trigger: scripts/caf\xe9.sh\n", out)
        self.assertIn(b"settle: accepted ", out)
        self.assertNotIn(b"Traceback", err)

    def test_a_refused_branch_with_a_non_utf8_path_names_it_and_exits_1(self):
        r = self.repo()
        r.side()
        r.add_entry("100644", r.hash_blob(b"leaked\n"), "decisions/1caf\udce9.md")
        rc, out, err = self.run_cli_bytes(r)
        self.assertEqual(rc, 1, err)
        self.assertIn(b"settle: refused: gated: decisions/1caf\xe9.md: ", out)
        self.assertNotIn(b"Traceback", err)


class LocaleBytes(Base):
    """R14: main() writes its lines as bytes, each path its git bytes and the rest UTF-8, so the
    locale plays no part."""

    LOCALES = ("C", "en_US.ISO8859-1", "en_US.UTF-8")

    def cli(self, r, loc):
        env = dict(r.env, LC_ALL=loc, LANG=loc)
        out = subprocess.run([sys.executable, "-I", str(SETTLE), str(r.path), "side"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                             cwd=str(r.path))
        return out.returncode, out.stdout, out.stderr

    def test_an_accepted_branch_with_a_utf8_path_exits_0_in_every_locale(self):
        r = self.repo()
        r.side()
        r.add_entry("100755", r.hash_blob(b"#!/bin/sh\n"), "scripts/日本.sh")
        line = "settle: build-trigger: scripts/日本.sh\n".encode("utf-8")
        for loc in self.LOCALES:
            with self.subTest(locale=loc):
                rc, out, err = self.cli(r, loc)
                self.assertEqual(rc, 0, err)
                self.assertIn(line, out)
                self.assertIn(b"settle: accepted ", out)
                self.assertNotIn(b"Traceback", err)

    def test_a_refused_branch_prints_every_refusal_line_in_every_locale(self):
        r = self.repo()
        r.side()
        names = ("decisions/1日本.md", "decisions/2café.md")
        for i, name in enumerate(names):
            r.add_entry("100644", r.hash_blob(b"leaked %d\n" % i), name)
        for loc in self.LOCALES:
            with self.subTest(locale=loc):
                rc, out, err = self.cli(r, loc)
                self.assertEqual(rc, 1, err)
                for name in names:
                    self.assertIn(("settle: refused: gated: %s: " % name).encode("utf-8"), out)
                self.assertNotIn(b"Traceback", err)


class RenameFixtures:
    """The builders RenameLimit and RenameCount share: a `fast-import` repository of many
    renames, git's own merge of it, and the trace's command names."""

    BRANCH = b'{"hooks": "branch"}\n'
    GATED = "plugins/y/hooks/hooks.json"
    PATTERN = "plugins/*/hooks/hooks.json\n"

    @staticmethod
    def module_text(i, changed):
        lines = ["file %d line %d of a made-up module\n" % (i, k) for k in range(12)]
        if changed:
            lines[5] = "file %d line 5 changed\n" % i
        return "".join(lines).encode()

    @staticmethod
    def link_oid(j):
        """A made-up 40-hex id for the j-th gitlink (a gitlink's id is whatever its author
        writes; nothing reads its object)."""
        return b"%040x" % (0xabc00000 + j)

    @staticmethod
    def gitmodules_text(paths, ignore=None):
        """A `.gitmodules` naming each path as a submodule of the same name, with `ignore =
        <ignore>` where it is given; the urls are made-up relative paths nothing reads."""
        out = []
        for p in paths:
            out.append('[submodule "%s"]\n\tpath = %s\n\turl = ./none/%s\n' % (p, p, p))
            if ignore:
                out.append("\tignore = %s\n" % ignore)
        return "".join(out).encode()

    # R10 (s2-hardening-post-8091-2): the ways a repository can mark a gitlink ignored, each
    # read by git's diff family unless `--ignore-submodules=none` is passed: the value of
    # `.gitmodules`' `ignore` and the two keys of the repository's own config.
    IGNORE_CASES = (("gitmodules ignore=all", "all", ()),
                    ("gitmodules ignore=dirty", "dirty", ()),
                    ("gitmodules ignore=untracked", "untracked", ()),
                    ("config submodule.<name>.ignore=all", None, ("submodule.%s.ignore", "all")),
                    ("config diff.ignoreSubmodules=all", None, ("diff.ignoreSubmodules", "all")))

    @staticmethod
    def set_ignore_config(r, paths, config):
        """Write the case's key into the repository's own config (`%s` is each path)."""
        if not config:
            return
        key, value = config
        for p in (paths if "%s" in key else paths[:1]):
            r.git("config", key % p if "%s" in key else key, value)

    def fast_renames(self, name, n, *, exact=0, on="main", branch_file="foo/hooks.json",
                     extra_adds=0, added_links=0, deleted_links=0, links_deleted_on="main",
                     type_changes=0, to_link=True, gitlink_end=False, gitmodules=None):
        """Build a repo where `on` ('main' or 'side') moves `n` files of `foo/` (`exact` of
        them byte-identical, the rest modified) and adds `extra_adds` more files and
        `added_links` gitlinks (`subs/a*`), while the other side makes a commit after the fork
        point so `mb != main`. `deleted_links` gitlinks (`subs/d*`) are seeded before the fork
        and deleted by `links_deleted_on`. `type_changes` triples are made by `on`: `bar/t*`
        turns from a file of blob X into a symbolic link of blob Y (into a gitlink of a made-up
        id where `gitlink_end`; the reverse where `to_link` is false), an entry of the new
        end's kind and id (`foo/e*`, seeded) is deleted and one of the old end's kind and id
        (`zed/n*`) is added. `gitmodules` (bytes) is committed as `.gitmodules` before the fork;
        a `branch_file` of None writes no file on the branch."""
        r = Repo(name, {LIST: self.PATTERN, "README.md": "hello\n"})
        stream, mark = [], [0]

        def blob(data):
            mark[0] += 1
            stream.append(b"blob\nmark :%d\ndata %d\n%s\n" % (mark[0], len(data), data))
            return mark[0]

        def commit(ref, msg, parent, ops):
            mark[0] += 1
            stream.append(b"commit %s\nmark :%d\ncommitter Test Builder "
                          b"<builder@example.invalid> 1767225600 +0000\ndata %d\n%s\nfrom %s\n"
                          % (ref, mark[0], len(msg), msg, parent))
            stream.extend(ops)
            stream.append(b"\n")
            return b":%d" % mark[0]

        base = r.git("rev-parse", "main").encode()
        orig_marks = [blob(self.module_text(i, False)) for i in range(n)]
        file_x = (b"100644", b":%d" % blob(b"x body\n"))
        link_y = (b"120000", b":%d" % blob(b"target-y"))
        if gitlink_end:
            link_y = (b"160000", self.link_oid(2000))
        old_end, new_end = (file_x, link_y) if to_link else (link_y, file_x)
        seed = []
        if gitmodules is not None:
            seed.append(b"M 100644 :%d .gitmodules\n" % blob(gitmodules))
        m1 = commit(b"refs/heads/main", b"M1 seed foo", base,
                    seed
                    + [b"M 100644 :%d foo/f%05d.py\n" % (orig_marks[i], i) for i in range(n)]
                    + [b"M 160000 %s subs/d%05d\n" % (self.link_oid(1000 + j), j)
                       for j in range(deleted_links)]
                    + [b"M %s %s bar/t%d\n" % (old_end + (j,)) for j in range(type_changes)]
                    + [b"M %s %s foo/e%d\n" % (new_end + (j,)) for j in range(type_changes)])
        move_ops = []
        for j in range(type_changes):
            move_ops.append(b"M %s %s bar/t%d\n" % (new_end + (j,)))
            move_ops.append(b"D foo/e%d\n" % j)
            move_ops.append(b"M %s %s zed/n%d\n" % (old_end + (j,)))
        for i in range(n):
            move_ops.append(b"D foo/f%05d.py\n" % i)
            dst_mark = orig_marks[i] if i < exact else blob(self.module_text(i, True))
            move_ops.append(b"M 100644 :%d plugins/y/hooks/g%05d.py\n" % (dst_mark, i))
        for j in range(extra_adds):
            move_ops.append(b"M 100644 :%d plugins/y/hooks/extra%05d.py\n"
                            % (blob(b"extra %d\n" % j), j))
        for j in range(added_links):
            move_ops.append(b"M 160000 %s subs/a%05d\n" % (self.link_oid(j), j))
        link_dels = [b"D subs/d%05d\n" % j for j in range(deleted_links)]
        main_dels = link_dels if links_deleted_on == "main" else []
        side_dels = link_dels if links_deleted_on == "side" else []
        branch_ops = ([] if branch_file is None else
                      [b"M 100644 :%d %s\n" % (blob(self.BRANCH), branch_file.encode())])
        if on == "main":
            commit(b"refs/heads/side", b"S1 branch file", m1, branch_ops + side_dels)
            commit(b"refs/heads/main", b"M2 renames on main", m1, move_ops + main_dels)
        else:
            commit(b"refs/heads/main", b"M2 main advances", m1,
                   [b"M 100644 :%d README.md\n" % blob(b"main moved\n")] + main_dels)
            commit(b"refs/heads/side", b"S1 renames on side", m1,
                   move_ops + branch_ops + side_dels)
        r.git("fast-import", "--quiet", stdin=b"".join(stream))
        return r

    @staticmethod
    def merged_hooks(r, env, extra_config=()):
        mt = subprocess.run(["git", *extra_config, "-C", str(r.path), "merge-tree",
                             "--write-tree", "main", "side"],
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        tree = mt.stdout.decode().split("\n", 1)[0].strip()
        names = r.git("ls-tree", "-r", "--name-only", tree).splitlines()
        return mt.returncode, [p for p in names if p.endswith("hooks.json")
                               and p.startswith(("foo/", "plugins/y/"))]

    @staticmethod
    def cmd_of(argv, top):
        return argv[argv.index(top) + 1]

    def ran(self, trace, top, cmd, *args):
        """The argvs of the trace that ran git `cmd` with each of `args`."""
        return [a for a, _s in trace if self.cmd_of(a, top) == cmd and all(x in a for x in args)]

    def limit_hits(self, ref):
        return [(p, d) for why, p, d in ref if why == "rename-limit"]


class RenameLimit(RenameFixtures, Base):
    """R1 to R3 (s2-hardening-post-8091): settle bounds merge rename detection at 8,192,
    refuses `rename-limit` before `merge-tree` when git would skip inexact rename detection on
    either side, and keeps every `diff-tree` path screen linear (`--no-renames`)."""

    def test_r1_r3_bounded_limit_linear_screens_and_call_time_merge_config(self):
        self.assertEqual(settle.RENAME_LIMIT, 8192)
        src = SETTLE.read_text(encoding="utf-8")
        for banned in ("2 ** 31", "2**31", "2147483647"):
            self.assertNotIn(banned, src)
        for doc in (settle.__doc__ or "", settle.Settle.merge_tree.__doc__ or ""):
            self.assertIn("8192", " ".join(doc.split()).replace("8,192", "8192"))

        r = self.fast_renames("r1-trace", 1, branch_file="foo/notes.txt")
        top = str(r.path.resolve())
        _ref, trace = traced(r)
        diff_calls = [argv for argv, _s in trace if self.cmd_of(argv, top) == "diff-tree"]
        merge_calls = [argv for argv, _s in trace if self.cmd_of(argv, top) == "merge-tree"]
        self.assertGreaterEqual(len(diff_calls), 2)
        self.assertEqual(len(merge_calls), 1)
        for argv in diff_calls:
            self.assertIn("--no-renames", argv)
        for argv, _s in trace:
            if self.cmd_of(argv, top) != "merge-tree":
                for tok in argv:
                    if tok != "--no-renames":
                        self.assertNotIn("rename", tok.lower(), argv)
                        self.assertFalse(tok.startswith("-M"), argv)
        want = ["-c", "merge.directoryRenames=true", "-c", "merge.renames=true",
                "-c", "merge.renameLimit=8192", "-c", "diff.renameLimit=8192"]
        mt = merge_calls[0]
        idx = mt.index("merge.directoryRenames=true") - 1
        self.assertEqual(mt[idx:idx + 8], want)

        with mock.patch.object(settle, "RENAME_LIMIT", 17):
            _ref2, trace2 = traced(r)
        mt2 = [argv for argv, _s in trace2 if self.cmd_of(argv, top) == "merge-tree"][0]
        self.assertIn("merge.renameLimit=17", mt2)
        self.assertIn("diff.renameLimit=17", mt2)

    def test_r2_main_an_ancestor_runs_no_rename_count_and_no_merge(self):
        r = Repo("r2-ancestor", {LIST: self.PATTERN, "README.md": "hello\n"})
        r.write_files({"foo/a0.py": "0\n", "foo/a1.py": "1\n", "foo/a2.py": "2\n"})
        r.git("add", "-f", "--", "foo/a0.py", "foo/a1.py", "foo/a2.py")
        r.git("commit", "-q", "-m", "seed")
        r.side()
        r.change({"bar/b0.py": "x0\n", "bar/b1.py": "x1\n", "bar/b2.py": "x2\n"},
                 remove=("foo/a0.py", "foo/a1.py", "foo/a2.py"))
        top = str(r.path.resolve())
        with mock.patch.object(settle, "RENAME_LIMIT", 1):
            ref, trace = traced(r)
        self.assertEqual(ref, [])
        self.assertEqual([a for a, _s in trace if self.cmd_of(a, top) == "merge-tree"], [])

    def test_r2_lowered_limit_to_two_inexact_exact_and_both_sides(self):
        with mock.patch.object(settle, "RENAME_LIMIT", 2):
            with self.subTest(case="three inexact on main refused without merge-tree"):
                r = self.fast_renames("r2-3-main", 3, branch_file="foo/notes.txt")
                top = str(r.path.resolve())
                ref, trace = traced(r)
                self.assertEqual([a for a, _s in trace if self.cmd_of(a, top) == "merge-tree"], [])
                hits = [(p, d) for why, p, d in ref if why == "rename-limit"]
                self.assertEqual(len(hits), 1, ref)
                self.assertEqual(hits[0][0], "main..side")
                self.assertIn("main", hits[0][1])
                self.assertIn("3", hits[0][1])
                self.assertEqual(verdict(r).code, settle.EXIT_REFUSED)

            with self.subTest(case="three inexact on branch refused without merge-tree"):
                r = self.fast_renames("r2-3-side", 3, on="side", branch_file="foo/notes.txt")
                top = str(r.path.resolve())
                ref, trace = traced(r)
                self.assertEqual([a for a, _s in trace if self.cmd_of(a, top) == "merge-tree"], [])
                hits = [(p, d) for why, p, d in ref if why == "rename-limit"]
                self.assertEqual(len(hits), 1, ref)
                self.assertEqual(hits[0][0], "main..side")
                self.assertIn("side", hits[0][1])
                self.assertIn("3", hits[0][1])

            with self.subTest(case="asymmetric 2 deleted x 3 added > 4 names both counts"):
                r = self.fast_renames("r2-2x3", 2, extra_adds=1, branch_file="foo/notes.txt")
                ref, trace = traced(r)
                top = str(r.path.resolve())
                self.assertEqual([a for a, _s in trace if self.cmd_of(a, top) == "merge-tree"], [])
                hits = [(p, d) for why, p, d in ref if why == "rename-limit"]
                self.assertEqual(len(hits), 1, ref)
                self.assertIn("2", hits[0][1])
                self.assertIn("3", hits[0][1])

            with self.subTest(case="two inexact merged and screened as today"):
                ok_repo = self.fast_renames("r2-2-ok", 2, branch_file="foo/notes.txt")
                self.assertEqual(verdict(ok_repo).code, settle.EXIT_OK)
                gated_repo = self.fast_renames("r2-2-gated", 2, branch_file="foo/hooks.json")
                v = verdict(gated_repo)
                self.assertEqual(v.code, settle.EXIT_REFUSED)
                self.assertIn(("gated", self.GATED), [(x.reason, x.path) for x in v.refusals])

            with self.subTest(case="three exact renames removed before the product"):
                ex_ok = self.fast_renames("r2-3-exact-ok", 3, exact=3, branch_file="foo/notes.txt")
                self.assertEqual(verdict(ex_ok).code, settle.EXIT_OK)
                ex_gated = self.fast_renames("r2-3-exact-gated", 3, exact=3,
                                             branch_file="foo/hooks.json")
                v = verdict(ex_gated)
                self.assertEqual(v.code, settle.EXIT_REFUSED)
                self.assertIn(("gated", self.GATED), [(x.reason, x.path) for x in v.refusals])

            with self.subTest(case="exact pairs match one to one"):
                r = Repo("r2-one-to-one", {LIST: self.PATTERN, "README.md": "hello\n"})
                same = "shared exact content\n"
                r.change({"foo/shared.py": same, "foo/u1.py": "one\n", "foo/u2.py": "two\n"})
                r.side()
                r.change({"foo/notes.txt": "branch\n"})
                r.git("checkout", "-q", "main")
                # 3 deleted (1 shared + 2 unique), 4 added with shared's blob:
                # 1 exact pair -> sources = 2, destinations = 3 -> 2 * 3 = 6 > 4.
                r.change({"bar/c0.py": same, "bar/c1.py": same, "bar/c2.py": same,
                          "bar/c3.py": same},
                         remove=("foo/shared.py", "foo/u1.py", "foo/u2.py"))
                v = verdict(r)
                self.assertEqual(v.code, settle.EXIT_REFUSED)
                self.assertEqual([x.reason for x in v.refusals], ["rename-limit"])

            with self.subTest(case="a deleted file and an added symlink sharing blob bytes are no exact pair"):
                r = Repo("r2-file-vs-link", {LIST: self.PATTERN, "README.md": "hello\n"})
                r.change({"foo/f0.py": "target", "foo/f1.py": "one\n", "foo/f2.py": "two\n"})
                r.side()
                r.change({"foo/notes.txt": "branch\n"})
                r.git("checkout", "-q", "main")
                r.write_files({"bar/g1.py": "one changed\n", "bar/g2.py": "two changed\n"})
                os.symlink("target", str(r.path / "bar" / "link0"))
                for old in ("foo/f0.py", "foo/f1.py", "foo/f2.py"):
                    r.git("rm", "-q", "--", old)
                r.git("add", "-f", "--", "bar/link0", "bar/g1.py", "bar/g2.py")
                r.git("commit", "-q", "-m", "replace f0 with a symlink of equal blob oid")
                v = verdict(r)
                self.assertEqual(v.code, settle.EXIT_REFUSED)
                self.assertEqual([x.reason for x in v.refusals], ["rename-limit"])

    def test_r2_8193_inexact_renames_on_main_refused_fail_closed(self):
        n = 8193
        r = self.fast_renames("r2-8193", n, branch_file="foo/hooks.json")
        home = WORK / "home-8193"
        home.mkdir(exist_ok=True)
        (home / ".gitconfig").write_text(
            "[merge]\n\trenameLimit = %d\n\tdirectoryRenames = true\n" % (2 * n),
            encoding="utf-8")
        landing = {k: v for k, v in r.env.items() if k != "GIT_CONFIG_GLOBAL"}
        landing["HOME"] = str(home)
        # At 8,192 git skips inexact rename detection and leaves foo/hooks.json outside the
        # gated folder; under the uncapped global file it carries foo/hooks.json into plugins/y/.
        self.assertEqual(
            self.merged_hooks(r, landing, ("-c", "merge.renameLimit=8192",
                                           "-c", "diff.renameLimit=8192")),
            (0, ["foo/hooks.json"]))
        self.assertEqual(self.merged_hooks(r, landing), (0, [self.GATED]))

        top = str(r.path.resolve())
        t0 = time.monotonic()
        ref, trace = traced(r)
        took = time.monotonic() - t0
        print("\n[H1 R2] settle 8193 inexact renames: %.3f s" % took)
        self.assertEqual([a for a, _s in trace if self.cmd_of(a, top) == "merge-tree"], [])
        hits = [(p, d) for why, p, d in ref if why == "rename-limit"]
        self.assertEqual(len(hits), 1, ref)
        self.assertEqual(hits[0][0], "main..side")
        self.assertIn("main", hits[0][1])
        self.assertIn("8193", hits[0][1])
        rc, out = run_cli(r, extra_env={"HOME": str(home)})
        self.assertEqual(rc, 1, out)
        self.assertIn("settle: refused: rename-limit: main..side:", out)


class RenameCount(RenameFixtures, Base):
    """R1 to R3 (s2-hardening-post-8091-2): the rename count takes in every deleted, added or
    type-changed entry git counts, gitlinks included; a gitlink is never an exact pair; and
    where the count cannot be known (two or more merge bases, a raw-diff status outside A, D,
    M and T) settle refuses before `merge-tree` runs."""

    CAPPED = ("-c", "merge.directoryRenames=true",
              "-c", "merge.renameLimit=%d", "-c", "diff.renameLimit=%d")

    def capped(self, n):
        return tuple(x % n if "%d" in x else x for x in self.CAPPED)

    def refused_on(self, r, side, *words):
        """settle refuses `rename-limit` once on main..side, naming `side` and `words`, and
        runs no merge-tree."""
        top = str(r.path.resolve())
        ref, trace = traced(r)
        self.assertEqual(self.ran(trace, top, "merge-tree"), [])
        hits = self.limit_hits(ref)
        self.assertEqual(len(hits), 1, ref)
        self.assertEqual(hits[0][0], "main..side")
        for word in (side,) + words:
            self.assertIn(word, hits[0][1])
        return hits[0][1]

    def test_r1_8192_renames_and_one_added_gitlink_refused_at_the_real_limit(self):
        r = self.fast_renames("rc-8192-link", 8192, added_links=1)
        # git's own merge at 8,192 counts 8,192 x 8,193 and skips inexact rename detection
        # with no message: the branch's file stays outside the gated folder.
        self.assertEqual(self.merged_hooks(r, r.env, self.capped(8192)),
                         (0, ["foo/hooks.json"]))
        t0 = time.monotonic()
        self.refused_on(r, "main", "8192", "8193")
        print("\n[RC R1] settle 8192 renames and one gitlink: %.3f s"
              % (time.monotonic() - t0))
        rc, out = run_cli(r)
        self.assertEqual(rc, 1, out)
        self.assertIn("settle: refused: rename-limit: main..side:", out)

    def test_r1_lowered_limit_one_rename_beside_five_added_gitlinks(self):
        r = self.fast_renames("rc-2-added-links", 1, added_links=5)
        self.assertEqual(self.merged_hooks(r, r.env, self.capped(2)), (0, ["foo/hooks.json"]))
        self.assertEqual(self.merged_hooks(r, r.env, self.capped(100)), (0, [self.GATED]))
        with mock.patch.object(settle, "RENAME_LIMIT", 2):
            self.refused_on(r, "main", "1 x 6")
            self.assertEqual(verdict(r).code, settle.EXIT_REFUSED)

    def test_r1_lowered_limit_one_rename_beside_five_deleted_gitlinks(self):
        with self.subTest(case="main deletes the five gitlinks"):
            r = self.fast_renames("rc-2-deleted-main", 1, deleted_links=5)
            print("\n[RC R1] five gitlinks deleted on main, git's merge at 2: %r, at 100: %r"
                  % (self.merged_hooks(r, r.env, self.capped(2)),
                     self.merged_hooks(r, r.env, self.capped(100))))
            with mock.patch.object(settle, "RENAME_LIMIT", 2):
                self.refused_on(r, "main", "6 x 1")
        with self.subTest(case="the branch deletes the five gitlinks"):
            r = self.fast_renames("rc-2-deleted-side", 1, on="side", deleted_links=5,
                                  links_deleted_on="side", branch_file="foo/notes.txt")
            with mock.patch.object(settle, "RENAME_LIMIT", 2):
                self.refused_on(r, "side", "6 x 2")

    def test_r2_a_gitlink_naming_a_deleted_files_blob_is_no_exact_pair(self):
        r = Repo("rc-link-vs-file", {LIST: self.PATTERN, "README.md": "hello\n"})
        r.change({"foo/f0.py": "zero\n", "foo/f1.py": "one\n", "foo/f2.py": "two\n"})
        r.side()
        r.change({"foo/notes.txt": "branch\n"})
        r.git("checkout", "-q", "main")
        blob_x = r.git("rev-parse", "main:foo/f0.py")
        r.write_files({"bar/g1.py": "one changed\n", "bar/g2.py": "two changed\n"})
        for old in ("foo/f0.py", "foo/f1.py", "foo/f2.py"):
            r.git("rm", "-q", "--", old)
        r.git("add", "-f", "--", "bar/g1.py", "bar/g2.py")
        r.git("update-index", "--add", "--cacheinfo", "160000,%s,bar/sub" % blob_x)
        r.git("commit", "-q", "-m", "a gitlink at the id of the deleted file's blob")
        # 3 x 3 > 4 is refused; a key that paired the gitlink with foo/f0.py (2 x 2 = 4) would
        # accept it.
        with mock.patch.object(settle, "RENAME_LIMIT", 2):
            self.refused_on(r, "main", "3 x 3")

    def test_r2_rename_counts_on_literal_entries(self):
        counts, none, oid = settle.Settle._rename_counts, "0" * 40, "a" * 40
        self.assertEqual(counts({"s/old": ("160000", "000000", oid, none, "D"),
                                 "s/new": ("000000", "160000", none, oid, "A")}), (1, 1))
        self.assertEqual(counts({"f/old": ("100644", "000000", oid, none, "D"),
                                 "f/new": ("000000", "100755", none, oid, "A")}), (0, 0))

    def test_r4_three_file_to_link_type_changes_on_main_refused(self):
        r = Repo("rc-type-change", {LIST: self.PATTERN, "README.md": "hello\n"})
        names = ["foo/t%d.py" % i for i in range(3)]
        r.change({n: "body %d\n" % i for i, n in enumerate(names)})
        r.side()
        r.change({"foo/notes.txt": "branch\n"})
        r.git("checkout", "-q", "main")
        for i, n in enumerate(names):
            (r.path / n).unlink()
            os.symlink("target%d" % i, str(r.path / n))
        r.git("add", "-f", "--", *names)
        r.git("commit", "-q", "-m", "three files become links")
        statuses = r.git("diff-tree", "-r", "--no-renames", "--name-status", "main~1", "main")
        self.assertEqual(statuses.split(), ["T", names[0], "T", names[1], "T", names[2]])
        with mock.patch.object(settle, "RENAME_LIMIT", 2):
            self.refused_on(r, "main", "3 x 3")

    def test_r4_a_deleted_link_and_an_added_file_of_one_blob_are_no_exact_pair(self):
        r = Repo("rc-link-vs-file-added", {LIST: self.PATTERN, "README.md": "hello\n"})
        r.change({"foo/f1.py": "one\n", "foo/f2.py": "two\n"})
        os.symlink("target", str(r.path / "foo" / "link0"))
        r.git("add", "-f", "--", "foo/link0")
        r.git("commit", "-q", "-m", "a link")
        r.side()
        r.change({"foo/notes.txt": "branch\n"})
        r.git("checkout", "-q", "main")
        for old in ("foo/link0", "foo/f1.py", "foo/f2.py"):
            r.git("rm", "-q", "--", old)
        r.change({"bar/file0": "target", "bar/g1.py": "one changed\n",
                  "bar/g2.py": "two changed\n"}, "a file of the link's blob")
        self.assertEqual(r.git("rev-parse", "main~1:foo/link0"),
                         r.git("rev-parse", "main:bar/file0"))
        # 3 x 3 > 4 is refused; a key that paired the link with the file (2 x 2 = 4) would
        # accept it.
        with mock.patch.object(settle, "RENAME_LIMIT", 2):
            self.refused_on(r, "main", "3 x 3")

    def test_r9_rename_counts_never_pair_a_type_change(self):
        counts, none, x, y = settle.Settle._rename_counts, "0" * 40, "a" * 40, "b" * 40
        self.assertEqual(counts({"bar/t0": ("100644", "120000", x, y, "T"),
                                 "foo/e0": ("120000", "000000", y, none, "D"),
                                 "zed/n0": ("000000", "100644", none, x, "A")}), (2, 2))
        self.assertEqual(counts({"bar/t0": ("120000", "100644", y, x, "T"),
                                 "foo/e0": ("100644", "000000", x, none, "D"),
                                 "zed/n0": ("000000", "120000", none, y, "A")}), (2, 2))
        self.assertEqual(counts({"bar/t0": ("100644", "120000", x, y, "T")}), (1, 1))

    def test_r9_type_changes_beside_entries_of_their_ends_refused_at_a_lowered_limit(self):
        # x1: two files of blob X become links of blob Y, two links of Y are deleted and two
        # files of X added; x3 is its mirror. One inexact rename beside them: git counts 3 x 3
        # and skips inexact detection at 2; settle counts each type change on both sides and
        # pairs none, 5 x 5 (5 x 6 on the branch, which also adds its own file).
        for case, to_link in (("x1", True), ("x3", False)):
            with self.subTest(case=case, on="main"):
                r = self.fast_renames("rc-tc-%s-main" % case, 1, type_changes=2,
                                      to_link=to_link)
                self.assertEqual(self.merged_hooks(r, r.env, self.capped(2)),
                                 (0, ["foo/hooks.json"]))
                self.assertEqual(self.merged_hooks(r, r.env, self.capped(100)),
                                 (0, [self.GATED]))
                with mock.patch.object(settle, "RENAME_LIMIT", 2):
                    self.refused_on(r, "main", "5 x 5")
            with self.subTest(case=case, on="side"):
                r = self.fast_renames("rc-tc-%s-side" % case, 1, on="side", type_changes=2,
                                      to_link=to_link, branch_file="foo/notes.txt")
                with mock.patch.object(settle, "RENAME_LIMIT", 2):
                    self.refused_on(r, "side", "5 x 6")

    def test_r9_8192_renames_and_one_type_change_triple_refused_at_the_real_limit(self):
        r = self.fast_renames("rc-8192-tc", 8192, type_changes=1)
        # git counts 8,193 x 8,193 and skips inexact rename detection at 8,192 with no
        # message: the branch's file stays outside the gated folder.
        self.assertEqual(self.merged_hooks(r, r.env, self.capped(8192)),
                         (0, ["foo/hooks.json"]))
        self.refused_on(r, "main", "8194 x 8194")
        rc, out = run_cli(r)
        self.assertEqual(rc, 1, out)
        self.assertIn("settle: refused: rename-limit: main..side:", out)

    def test_r3_two_merge_bases_refused_one_merge_base_accepted(self):
        def history(name, criss_cross):
            r = Repo(name, {LIST: self.PATTERN, "README.md": "hello\n"})
            r.side()
            r.change({"side/s1.txt": "s1\n"}, "S1")
            s1 = r.git("rev-parse", "HEAD")
            r.git("checkout", "-q", "main")
            r.change({"main/a1.txt": "a1\n"}, "A1")
            a1 = r.git("rev-parse", "HEAD")
            if criss_cross:
                r.git("merge", "-q", "--no-ff", "-m", "main takes S1", s1)
            else:
                r.change({"side/s1.txt": "s1\n"}, "main writes S1's file")
            r.git("checkout", "-q", "side")
            r.git("merge", "-q", "--no-ff", "-m", "side takes A1", a1)
            return r

        with self.subTest(case="criss-cross: two merge bases"):
            r = history("rc-criss-cross", True)
            self.assertEqual(len(r.git("merge-base", "--all", "main", "side").split()), 2)
            top = str(r.path.resolve())
            ref, trace = traced(r)
            self.assertEqual(self.ran(trace, top, "merge-tree"), [])
            hits = [(p, d) for why, p, d in ref if why == "merge-base"]
            self.assertEqual(len(hits), 1, ref)
            self.assertEqual(hits[0][0], "main..side")
            self.assertIn("2 merge bases", hits[0][1])
            self.assertIn("virtual", hits[0][1])
            self.assertEqual(self.limit_hits(ref), [])
            rc, out = run_cli(r)
            self.assertEqual(rc, 1, out)
            self.assertIn("settle: refused: merge-base: main..side:", out)
        with self.subTest(case="the same files with one merge base"):
            r = history("rc-one-base", False)
            self.assertEqual(len(r.git("merge-base", "--all", "main", "side").split()), 1)
            top = str(r.path.resolve())
            ref, trace = traced(r)
            self.assertEqual(ref, [])
            self.assertEqual(len(self.ran(trace, top, "merge-base", "--all")), 1)
            self.assertEqual(len(self.ran(trace, top, "merge-tree")), 1)

    def test_r3_main_an_ancestor_runs_no_merge_base_all(self):
        r = Repo("rc-ancestor", {LIST: self.PATTERN, "README.md": "hello\n"})
        r.side()
        r.change({"bar/b0.py": "x0\n"})
        top = str(r.path.resolve())
        ref, trace = traced(r)
        self.assertEqual(ref, [])
        self.assertEqual(self.ran(trace, top, "merge-base", "--all"), [])
        self.assertEqual(self.ran(trace, top, "merge-tree"), [])

    def test_r3_a_raw_diff_status_outside_a_d_m_t_refused_naming_it(self):
        r = self.fast_renames("rc-status", 1, branch_file="foo/notes.txt")
        main = r.git("rev-parse", "main")
        orig = settle.Settle.raw_diff_entries
        for status in ("X", "U"):
            with self.subTest(status=status):
                def fake(s, a, b, _st=status):
                    if b == main:
                        return {"foo/odd.py": ("100644", "100644", FAKE1, FAKE2, _st)}
                    return orig(s, a, b)
                with mock.patch.object(settle.Settle, "raw_diff_entries", fake):
                    detail = self.refused_on(r, "main", "foo/odd.py")
                self.assertIn("status %s" % status, detail)

    def test_r10_gitlinks_marked_ignored_are_counted_at_a_lowered_limit(self):
        # R1's case (one inexact rename beside five gitlinks main adds) with each way a
        # repository marks the gitlinks ignored: git's merge reads none of them, counts 1 x 6
        # and skips inexact detection at 2, so settle counts 1 x 6 as it does without them.
        links = ["subs/a%05d" % j for j in range(5)]
        for i, (case, ignore, config) in enumerate(self.IGNORE_CASES):
            with self.subTest(case=case):
                r = self.fast_renames("rc-ignored-added-%d" % i, 1, added_links=5,
                                      gitmodules=self.gitmodules_text(links, ignore))
                self.set_ignore_config(r, links, config)
                self.assertEqual(self.merged_hooks(r, r.env, self.capped(2)),
                                 (0, ["foo/hooks.json"]))
                with mock.patch.object(settle, "RENAME_LIMIT", 2):
                    self.refused_on(r, "main", "1 x 6")

    def test_r10_a_branch_deleting_an_ignored_gitlink_beside_8192_renames_refused(self):
        # main's `.gitmodules` (seeded before the fork) marks the gitlink `ignore = all`; the
        # branch deletes it beside 8,192 inexact renames: 8,193 x 8,192 at the real limit.
        link = "subs/d00000"
        r = self.fast_renames("rc-ignored-8192", 8192, on="side", deleted_links=1,
                              links_deleted_on="side", branch_file=None,
                              gitmodules=self.gitmodules_text([link], "all"))
        t0 = time.monotonic()
        self.refused_on(r, "side", "8193 x 8192")
        print("\n[RC R10] settle 8192 renames and one ignored gitlink deleted: %.3f s"
              % (time.monotonic() - t0))
        rc, out = run_cli(r)
        self.assertEqual(rc, 1, out)
        self.assertIn("settle: refused: rename-limit: main..side:", out)

    def test_r11_a_type_change_with_a_gitlink_end_is_counted(self):
        # A pin: one inexact rename beside one triple whose type change has a gitlink end
        # (file to gitlink, gitlink to file), on main and on the branch. Counted, it is 3 x 3
        # on main (3 x 4 on the branch, which adds its own file); left out, 2 x 2 = 4 at a
        # limit of 2 and 2 x 3 = 6 at 3 would be accepted.
        for to_link, direction in ((True, "file to gitlink"), (False, "gitlink to file")):
            for on, limit, words in (("main", 2, "3 x 3"), ("side", 3, "3 x 4")):
                with self.subTest(direction=direction, on=on):
                    r = self.fast_renames(
                        "rc-tc-gitlink-%d-%s" % (to_link, on), 1, on=on, type_changes=1,
                        to_link=to_link, gitlink_end=True,
                        branch_file="foo/hooks.json" if on == "main" else "foo/notes.txt")
                    raw = r.git("diff-tree", "-r", "--no-renames", "--ignore-submodules=none",
                                "--raw", on + "~1", on)
                    self.assertTrue([ln for ln in raw.splitlines()
                                     if ln.endswith("\tbar/t0") and " T" in ln
                                     and "160000" in ln], raw)
                    with mock.patch.object(settle, "RENAME_LIMIT", limit):
                        self.refused_on(r, on, words)


class Grammar(unittest.TestCase):
    def test_lines(self):
        pats = settle.parse_list("# c\n./A.md\n/abs\n~/x\na/../b\nb/\n\n")
        self.assertEqual(pats, ["a.md", "b"])

    def test_double_star(self):
        self.assertTrue(settle.matches("a/b/c/x.feature", "**/*.feature"))
        self.assertTrue(settle.matches("x.feature", "**/*.feature"))
        self.assertFalse(settle.matches("a/x.feature", "*.feature"))

    def test_pattern_below(self):
        self.assertTrue(settle.pattern_below("plugins", ["plugins/*/claude.md"]))
        self.assertFalse(settle.pattern_below("plugins/alpha/claude.md",
                                              ["plugins/alpha/claude.md"]))
        self.assertTrue(settle.pattern_below("x/y", ["**/claude.md"]))


def commit_entries(r, entries, branch="side", msg="entries by mktree"):
    """A commit on `branch` over HEAD whose tree also holds `entries` ({path: (mode, oid)}),
    built with mktree, for paths git's index refuses (a `.git` part at any depth)."""
    head = r.git("rev-parse", "HEAD")
    flat = {}
    for ln in r.git("ls-tree", "-r", "-z", "--full-tree", head).split("\0"):
        if ln:
            meta, _tab, path = ln.partition("\t")
            mode, _typ, oid = meta.split()
            flat[path] = (mode, oid)
    flat.update(entries)

    def build(prefix):
        rows, subs = [], set()
        for path, (mode, oid) in flat.items():
            if not path.startswith(prefix):
                continue
            rest = path[len(prefix):]
            if "/" in rest:
                subs.add(rest.split("/", 1)[0])
            else:
                typ = "commit" if mode == "160000" else "blob"
                rows.append("%s %s %s\t%s\n" % (mode, typ, oid, rest))
        for name in sorted(subs):
            rows.append("040000 tree %s\t%s\n" % (build(prefix + name + "/"), name))
        return r.git("mktree", "--missing", stdin="".join(rows).encode("utf-8"))

    commit = r.git("commit-tree", build(""), "-p", head, "-m", msg)
    r.git("update-ref", "refs/heads/" + branch, commit)


class GitPathsAtAnyDepth(Base):
    """Row s3-content-external-postures-3, R10: `.git` at any depth (a folder, a `gitdir:` file
    or a symbolic link), a 160000 gitlink and `.gitmodules` are plane 1 in settle, by the one
    predicate `git_control_path` that agentik_core.content_fence also reads; the content fence's
    R1 inputs, through settle's own entry."""

    def refused(self, name, path, mode, data):
        r = Repo("r10-" + name)
        commit_entries(r, {path: (mode, r.hash_blob(data) if data is not None else FAKE1)})
        v = verdict(r)
        self.assertEqual(v.code, settle.EXIT_REFUSED, (name, v))
        return [(x.reason, x.path, x.detail) for x in v.refusals]

    def test_nested_git_paths_refused(self):
        cases = (
            ("content/x/.git/config", "100644", b"[core]\n"),
            ("content/x/.git/hooks/fsmonitor", "100755", b"#!/bin/sh\n"),
            ("a/b/c/d/.git/HEAD", "100644", b"ref: refs/heads/main\n"),
            ("content/y/.git", "100644", b"gitdir: ../gd\n"),
            ("content/w/.git", "120000", b"../gd"),
            ("content/x/.GIT/config", "100644", b"[core]\n"),
        )
        for i, (path, mode, data) in enumerate(cases):
            with self.subTest(path=path):
                ref = self.refused("g%d" % i, path, mode, data)
                self.assertIn(path, paths(ref, "nested-git"), ref)

    def test_gitmodules_at_any_depth_refused(self):
        for i, path in enumerate((".gitmodules", "content/.gitmodules", "a/b/.GITMODULES")):
            with self.subTest(path=path):
                r = Repo("r10-gm-%d" % i)
                r.side()
                commit_entries(r, {path: ("100644", r.hash_blob(b"# none\n"))})
                ref = run_settle(r)
                self.assertIn(path, paths(ref, "gitmodules"), ref)

    def test_gitmodules_changed_or_removed_refused(self):
        r = Repo("r10-gm-main")
        r.change({"content/.gitmodules": "# main's\n"}, "main's gitmodules")
        r.side()
        r.change({"content/.gitmodules": "# changed\n"})
        self.assertIn("content/.gitmodules", paths(run_settle(r), "gitmodules"))
        r2 = Repo("r10-gm-rm")
        r2.change({"content/.gitmodules": "# main's\n"}, "main's gitmodules")
        r2.side()
        r2.change({}, "remove", remove=["content/.gitmodules"])
        self.assertIn("content/.gitmodules", paths(run_settle(r2), "gitmodules"))

    def test_a_gitlink_refused(self):
        ref = self.refused("gitlink", "content/z", "160000", None)
        self.assertIn("content/z", paths(ref, "gitlink"))

    def test_names_that_only_contain_git_accepted(self):
        r = Repo("r10-controls")
        r.side()
        r.change({"content/.gitkeep": "", "content/.github/workflows/a.yml": "on: push\n",
                  "content/.gitignore": "*.o\n", "content/x/.gitattributes": "# none\n",
                  "content/x/a": "a\n", "content/git/a.md": "a\n"})
        v = verdict(r)
        self.assertEqual(v.code, settle.EXIT_OK, v.refusals)

    def test_the_predicate(self):
        for path in (".git", ".git/config", "content/x/.git", "content/x/.git/config",
                     "content/x/.GIT/config", "content/x/.g\u200cit/config", "content/x/.git./a",
                     "content/x/git~1/config", "a/b/c/d/.git/HEAD"):
            with self.subTest(path=path):
                self.assertEqual(settle.git_control_path(path), "nested-git")
        for path in (".gitmodules", "content/.gitmodules", "a/.GITMODULES"):
            with self.subTest(path=path):
                self.assertEqual(settle.git_control_path(path), "gitmodules")
        for path in ("content/.gitkeep", "content/.github/workflows/a.yml", "content/.gitignore",
                     "content/x/.gitattributes", "content/x/a", "content/git/a.md",
                     "content/.gitmodules/a", "x.git", "a/.git-blame"):
            with self.subTest(path=path):
                self.assertIsNone(settle.git_control_path(path))


class GraftAdvice(Base):
    """s2-gate-graft-advice R9: settle's git children are the gate's. git prints its graft advice
    wherever a graft file opens, /dev/null among them, and reads GIT_ADVICE from 2.46 on; a git
    older than that prints it anyway, so `run_git`'s reason drops the `hint:` lines first."""

    def test_scrubbed_env_and_ancestrys_quiet_the_advice(self):
        base = dict(os.environ, GIT_ADVICE="1")
        self.assertEqual(settle.scrubbed_env(base)["GIT_ADVICE"], "0")
        self.assertEqual(settle.scrubbed_env()["GIT_ADVICE"], "0")
        from agentik_core import ancestry
        self.assertEqual(ancestry.Ancestry(str(WORK), {}, "refs/heads/main", base)
                         .env["GIT_ADVICE"], "0")

    def test_a_failing_reads_reason_holds_gits_fatal_line(self):
        # GIT_ADVICE taken out, as a git older than 2.46 reads the environment
        r = self.repo()
        env = settle.scrubbed_env(r.env)
        env.pop("GIT_ADVICE", None)
        with self.assertRaises(settle.GitError) as cm:
            settle.run_git(str(r.path), ["rev-list", "HEAD", "--not", "made-up-ref"], env)
        self.assertIn("fatal:", str(cm.exception))
        self.assertIn("made-up-ref", str(cm.exception))

    def test_advice_alone_is_kept_as_the_reason(self):
        said = b"hint: one\nhint: two\n"
        done = subprocess.CompletedProcess([], 1, b"", said)
        with mock.patch.object(settle.subprocess, "run", return_value=done):
            with self.assertRaises(settle.GitError) as cm:
                settle.run_git(str(WORK), ["rev-list", "HEAD"], {})
        self.assertIn("hint: one", str(cm.exception))
        self.assertIn("hint: two", str(cm.exception))

    def test_the_advice_is_dropped_before_the_cut(self):
        said = b"hint: " + b"x" * 400 + b"\nerror: the real reason\nhint: after\n"
        done = subprocess.CompletedProcess([], 128, b"", said)
        with mock.patch.object(settle.subprocess, "run", return_value=done):
            with self.assertRaises(settle.GitError) as cm:
                settle.run_git(str(WORK), ["rev-list", "HEAD"], {})
        self.assertIn("error: the real reason", str(cm.exception))
        self.assertNotIn("hint:", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
