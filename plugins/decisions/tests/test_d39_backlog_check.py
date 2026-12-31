"""d39 (agentik-hq design/14 §3.2, §3.3): `backlog --check --order FILE [REPO...]` holds each
row's state cell against git, read with `git -C` and never written; `--write` moves a landed
`building` row out to the done file. R7: the owner's file linked into a checkout stays the
owner's. Every repo, HANDOFF and list is made here under the temp home, with made-up names."""

import atexit
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import decisions
from decisions.render import GATES
from tests.hermetic import REPO, Hermetic
from tests.test_d38_gate_layers import Home, lines
from tests.test_render import MARKED

GIT = shutil.which("git") or "/usr/bin/git"
DATE = "2026-11-10"
HEADER = "| # | item | level | repo | where | state |\n|---|---|---|---|---|---|\n"
QUESTIONS = ("# Open questions\n\n## Open\n\n- 9. Whether the pear ripens\n\n"
             "## Answered\n\n- 4. Where the plums go: To the shed (2026-11-01; the owner)\n")
DONE_HEAD = ("# the build order's done items\n\n"
             "1 The first orchard row, done 2026-10-01 abc1234\n")


def git(repo, *argv):
    env = dict(os.environ, GIT_AUTHOR_DATE=DATE + " 12:00:00 +0000",
               GIT_COMMITTER_DATE=DATE + " 12:00:00 +0000")
    done = subprocess.run([GIT, "-C", repo, "-c", "user.name=f", "-c", "user.email=f",
                           "-c", "init.defaultBranch=main", "-c", "commit.gpgsign=false",
                           # no detached `git maintenance` in .git while a copy of it is made
                           "-c", "maintenance.auto=false"]
                          + list(argv), env=env, capture_output=True, text=True, check=True)
    return done.stdout.strip()


def commit(repo, name):
    with open(os.path.join(repo, name), "w", encoding="utf-8") as handle:
        handle.write(name + "\n")
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", "add " + name)
    return git(repo, "rev-parse", "HEAD")


def branch(repo, name, merge=None, delete=False):
    """A branch of one commit off main; merged with `merge` as its message when given."""
    git(repo, "checkout", "-q", "-b", name, "main")
    tip = commit(repo, name.replace("/", "-") + ".txt")
    git(repo, "checkout", "-q", "main")
    if merge is not None:
        git(repo, "merge", "-q", "--no-ff", "-m", merge, name)
    if delete:
        git(repo, "branch", "-q", "-D", name)
    return tip, git(repo, "rev-parse", "HEAD")


_PLANTED = {}   # the classes whose plant() built it: (its folder, plant's facts, its fault)


def planted(cls):
    """(folder, facts) of cls's repositories, built by cls.plant once a process in a folder of
    their own, which goes when the process ends. A build that failed is not kept and not tried
    again: each test that needs it is an error with the first fault."""
    key = tuple(c for c in cls.__mro__ if "plant" in vars(c))
    if key not in _PLANTED:
        folder = tempfile.mkdtemp(prefix="decisions-orchard-")
        atexit.register(shutil.rmtree, folder, True)
        try:
            _PLANTED[key] = (folder, cls.plant(folder), None)
        except Exception as fault:
            shutil.rmtree(folder, True)
            _PLANTED[key] = (None, None, "%s: %s" % (type(fault).__name__, fault))
    folder, facts, fault = _PLANTED[key]
    if fault is not None:
        raise RuntimeError("the repositories of %s were not built: %s" % (key[0].__name__, fault))
    return folder, facts


class Orchard(Hermetic):
    """An hq checkout holding HANDOFF.md, and one member, `pear`, with its branches. plant()
    builds the two once a process; each test works on its own copy of them, under self.tmp."""

    @classmethod
    def plant(cls, tmp):
        """Builds the repositories in tmp, under the first test's hermetic home. What it returns
        becomes each test's attributes: commits' ids, which every copy shares, never a path."""
        hq, pear = os.path.join(tmp, "orchard-hq"), os.path.join(tmp, "pear")
        for repo in (hq, pear):
            os.makedirs(repo)
            git(repo, "init", "-q")
        facts = {"hq_plain": commit(hq, "start.txt")}
        commit(pear, "start.txt")
        branch(pear, "p1-live")
        _, facts["p2_merge"] = branch(pear, "p2-done", merge="Merge p2-done: the drain")
        branch(pear, "g2")
        branch(pear, "g2b-edit-gates", merge="Merge g2b-edit-gates: the gates")
        _, facts["p5_merge"] = branch(pear, "p5-quiet", merge="Fold the orchard work")
        branch(pear, "p6-gone", merge="Fold more", delete=True)
        facts["side"], _ = branch(pear, "side")
        facts["pear_plain"] = commit(pear, "plain.txt")
        return facts

    def setUp(self):
        super().setUp()
        folder, facts = planted(type(self))
        self.tmp = tempfile.mkdtemp(prefix="decisions-d39-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        shutil.copytree(folder, self.tmp, symlinks=True, dirs_exist_ok=True)
        for name in os.listdir(folder):   # a copy's files are new inodes to its index
            git(os.path.join(self.tmp, name), "update-index", "-q", "--refresh")
        vars(self).update(facts)
        self.hq = os.path.join(self.tmp, "orchard-hq")
        self.pear = os.path.join(self.tmp, "pear")
        self.handoff = os.path.join(self.hq, "HANDOFF.md")
        self.done = os.path.join(self.hq, "history", "handoff-done.md")
        self.put(os.path.join(self.hq, "OPEN-QUESTIONS.md"), QUESTIONS)

    def put(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)

    def table(self, *rows):
        """HANDOFF.md with `rows`, each (n, repo, state)."""
        body = "".join("| %d | Row %d of the orchard | S3 | %s | `x.md` | %s |\n" % (n, n, repo, s)
                       for n, repo, s in rows)
        self.put(self.handoff, "# Handoff\n\n<!-- decisions: build order -->\n\n"
                 "## The build order\n\n" + HEADER + body
                 + "\n## After\n\nProse.\n")

    def check(self, *argv, repos=None):
        out, err = io.StringIO(), io.StringIO()
        named = [self.pear] if repos is None else list(repos)
        code = decisions.main(["backlog", "--check", "--order", self.handoff] + named
                              + list(argv), out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def reds(self, *rows, repos=None):
        """{n: red or None} of `rows` checked, by --json, and the exit."""
        self.table(*rows)
        code, out, err = self.check("--json", repos=repos)
        self.assertIn(code, (0, 1), err)
        got = json.loads(out)
        return {r["n"]: r["red"] for r in got["rows"]}, code

    def bytes_of(self, *paths):
        found = []
        for path in paths:
            with open(path, "rb") as handle:
                found.append(handle.read())
        return found


def files_of(folder):
    """{path under folder: (its mode, its inode, its links, its bytes)}, a folder's bytes None."""
    found = {}
    for top, dirs, names in os.walk(folder):
        for name in dirs + names:
            path = os.path.join(top, name)
            info, data = os.lstat(path), None
            if stat.S_ISREG(info.st_mode):
                with open(path, "rb") as handle:
                    data = handle.read()
            found[os.path.relpath(path, folder)] = (info.st_mode, info.st_ino, info.st_nlink, data)
    return found


class Copies(unittest.TestCase):
    """The orchard is planted once a process, and each test works on a whole copy of its own:
    what a build gives, with no way back to the template or to another test."""

    def run_tests(self, *cases):
        result = unittest.TestResult()
        for base, body in cases:
            type("Probe", (base,), {"runTest": body})().run(result)
        return result

    def green(self, *cases):
        result = self.run_tests(*cases)
        self.assertEqual([text for _, text in result.errors + result.failures], [])
        self.assertEqual(result.testsRun, len(cases))

    def counted(self, base=Orchard, extra=None):
        """A class of `base` with a template of its own, and the folders it was planted in."""
        built = []

        class Counted(base):
            @classmethod
            def plant(cls, tmp):
                built.append(tmp)
                facts = super().plant(tmp)
                if extra is not None:
                    extra(tmp)
                return facts
        return Counted, built

    def test_one_build_serves_every_test_a_whole_copy(self):
        base, built = self.counted()
        seen = []
        self.green(*[(base, lambda test: seen.append((test.tmp, files_of(test.tmp))))] * 3)
        self.assertEqual(len(built), 1)
        held = files_of(built[0])
        inodes = {row[1] for row in held.values()}
        self.assertTrue(inodes)
        for tmp, mine in seen:
            self.assertNotEqual(tmp, built[0])
            self.assertEqual(set(mine) - {os.path.join("orchard-hq", "OPEN-QUESTIONS.md")},
                             set(held))   # that file is each setUp's own
            self.assertFalse({row[1] for row in mine.values()} & inodes)
            for path, (mode, _, links, _) in mine.items():
                self.assertFalse(stat.S_ISLNK(mode), path)
                self.assertTrue(stat.S_ISDIR(mode) or links == 1, path)
                self.assertNotIn("alternates", path)

    def test_a_class_that_adds_a_repository_has_its_own_template(self):
        def plum(tmp):
            os.makedirs(os.path.join(tmp, "plum"))
            git(os.path.join(tmp, "plum"), "init", "-q")
        parent, planted = self.counted()
        child, added = self.counted(parent, plum)

        def body(names):
            return lambda test: self.assertEqual(sorted(os.listdir(test.tmp)), names)
        two, three = body(["orchard-hq", "pear"]), body(["orchard-hq", "pear", "plum"])
        self.green((child, three), (parent, two), (child, three), (parent, two))
        self.assertEqual((len(planted), len(added)), (2, 1))

    def test_a_copy_is_what_the_build_gave_and_needs_no_home(self):
        """The first test's hermetic home is gone when the second runs, on the same template."""
        base, built = self.counted()
        homes = []

        def body(test):
            homes.append(os.environ["HOME"])
            self.assertFalse(os.path.exists(homes[0]) and len(homes) > 1)
            mine, held = files_of(test.tmp), files_of(built[0])
            os.unlink(os.path.join(test.hq, "OPEN-QUESTIONS.md"))   # each setUp's own file
            for repo in (test.hq, test.pear):
                source = os.path.join(built[0], os.path.basename(repo))
                # diff-files first: status would refresh the index it reads
                self.assertEqual(git(repo, "diff-files"), "", repo)
                self.assertEqual(git(repo, "status", "--porcelain"), "", repo)
                for ask in (("fsck", "--no-progress"), ("show-ref", "--head"),
                            ("config", "--local", "--list"), ("symbolic-ref", "HEAD"),
                            ("ls-files", "--stage"), ("reflog", "--all")):
                    self.assertEqual(git(repo, *ask), git(source, *ask), ask)
            del mine[os.path.join("orchard-hq", "OPEN-QUESTIONS.md")]
            self.assertEqual({k: v[0] for k, v in mine.items()},
                             {k: v[0] for k, v in held.items()})
            told = [os.path.basename(built[0]).encode(),
                    os.path.basename(os.path.dirname(homes[0])).encode()]
            for path, row in held.items():
                data = mine[path][3] or b""
                if os.path.basename(path) != "index":   # its stat data is the copy's own
                    self.assertEqual(data, row[3] or b"", path)
                for name in told:
                    self.assertNotIn(name, data, path)
            self.assertNotIn(os.path.basename(built[0]), repr(vars(test)))
            commit(test.pear, "more.txt")
            self.assertEqual(git(test.pear, "log", "-1", "--format=%s"), "add more.txt")
        self.green((base, body), (base, body))
        self.assertEqual((len(built), len(set(homes))), (1, 2))
        self.assertFalse([home for home in homes if os.path.exists(home)])

    def test_a_test_that_wrecks_its_copy_leaves_the_template(self):
        base, built = self.counted()
        before = []

        def wreck(test):
            before.append(files_of(built[0]))
            for repo in (test.hq, test.pear):
                git(repo, "branch", "keep")
                commit(repo, "new.txt")
                git(repo, "commit", "-q", "--amend", "-m", "history rewritten")
                git(repo, "checkout", "-q", "--detach")
                git(repo, "update-ref", "-d", "refs/heads/main")
                git(repo, "reflog", "expire", "--expire=now", "--all")
                git(repo, "gc", "-q", "--prune=now")
            for path, row in files_of(test.tmp).items():
                if row[3] is not None:
                    os.chmod(os.path.join(test.tmp, path), 0o600)
                    with open(os.path.join(test.tmp, path), "r+b") as handle:   # in place
                        handle.write(b"wrecked")
        self.green((base, wreck))
        self.assertEqual(files_of(built[0]), before[0])

    def test_a_build_that_fails_is_an_error_in_every_test(self):
        def frost(tmp):
            if len(built) == 1:
                raise ValueError("the frost took the pears")
        base, built = self.counted(extra=frost)
        ran = []
        with tempfile.TemporaryDirectory() as folder, mock.patch("tempfile.tempdir", folder):
            result = self.run_tests(*[(base, lambda test: ran.append(test))] * 3)
            self.assertEqual(os.listdir(folder), [])
        self.assertEqual((len(result.errors), result.failures, ran), (3, [], []))
        for _, text in result.errors:
            self.assertIn("the frost took the pears", text)
        self.assertEqual(len(built), 1)

    def test_nothing_is_left_when_the_process_ends(self):
        script = """if True:
            import unittest
            from tests.test_d39_backlog_check import Orchard
            class Green(Orchard):
                def test(self): pass
            class Red(Orchard):
                def test(self): self.fail("red")
            class Unbuilt(Orchard):
                @classmethod
                def plant(cls, tmp):
                    super().plant(tmp)
                    raise ValueError("no build")
                def test(self): pass
            class Stopped(Orchard):
                def test(self): raise KeyboardInterrupt
            unittest.main()
        """
        path = os.pathsep.join([REPO, os.path.join(REPO, "plugin", "lib")])
        for names, told in ((["Green"], "OK"),
                            (["Green", "Red", "Unbuilt"], "FAILED (failures=1, errors=1)"),
                            (["Green", "Stopped"], "KeyboardInterrupt")):
            with self.subTest(names), tempfile.TemporaryDirectory() as folder:
                env = {"PATH": os.environ["PATH"], "HOME": folder, "TMPDIR": folder,
                       "PYTHONPATH": path, "PYTHONDONTWRITEBYTECODE": "1"}
                out = subprocess.run([sys.executable, "-c", script] + names, env=env, cwd=REPO,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                self.assertIn(told, out.stderr)
                self.assertEqual(out.returncode == 0, told == "OK", out.stderr)
                left = os.listdir(folder)
                if "Stopped" in names:   # an interrupted test's own folders stay, as they did
                    left = [n for n in left if not n.startswith(("decisions-d39-",
                                                                 "decisions-hermetic-"))]
                self.assertEqual(left, [])


class Reds(Orchard):
    """Acceptance 1: each red of R3, and the clean cell beside it."""

    def test_building_a_live_branch_is_clean_and_a_gone_one_is_stale(self):
        got, code = self.reds((1, "pear", "building p1-live"), (2, "pear", "building p9-none"))
        self.assertEqual(got, {1: None, 2: "stale: branch gone"})
        self.assertEqual(code, 1)

    def test_building_a_merged_branch_is_landed(self):
        got, code = self.reds((1, "pear", "building p2-done"))
        self.assertEqual(got, {1: "stale: landed %s %s" % (self.p2_merge[:7], DATE)})
        self.assertEqual(code, 1)

    def test_done_on_main_is_clean_and_off_it_red(self):
        got, code = self.reds((1, "pear", "done %s %s" % (DATE, self.p2_merge[:7])),
                              (2, "pear", "done %s %s" % (DATE, self.side[:7])),
                              (3, "pear", "done %s %s" % (DATE, self.pear_plain[:7])),
                              (4, "hq", "done %s %s" % (DATE, self.hq_plain[:7])))
        self.assertIsNone(got[1])
        self.assertTrue(got[2] and got[2].startswith("stale"), got)
        self.assertTrue(got[3] and got[3].startswith("stale"), got)
        self.assertIsNone(got[4])
        self.assertEqual(code, 1)

    def test_waiting_on_an_answered_question_is_red(self):
        got, code = self.reds((1, "hq", "waiting: owner 4; the shed"), (2, "hq", "waiting: owner 9"))
        self.assertEqual(got, {1: "answered", 2: None})
        self.assertEqual(code, 1)

    def test_waiting_on_a_row_gone_is_resolved(self):
        got, _ = self.reds((1, "suite", "waiting: row 2"), (2, "suite", "waiting: row 30"))
        self.assertEqual(got, {1: None, 2: "resolved"})

    def test_waiting_on_a_branch_is_checked_as_building(self):
        got, _ = self.reds((1, "suite", "waiting: pear p1-live; its review"),
                           (2, "suite", "waiting: pear p2-done"),
                           (3, "suite", "waiting: pear p9-none"), (9, "pear", "open"))
        self.assertEqual(got, {1: None, 2: "stale: landed %s %s" % (self.p2_merge[:7], DATE),
                               3: "stale: branch gone", 9: None})

    def test_the_owners_text_and_watch_are_never_red(self):
        got, code = self.reds((1, "hq", "waiting: the owner: picks the pears"),
                              (2, "pear", "watch: the first frost"), (3, "pear", "open"))
        self.assertEqual(got, {1: None, 2: None, 3: None})
        self.assertEqual(code, 0)

    def test_a_suite_row_building_another_repos_branch(self):
        got, _ = self.reds((1, "suite", "building pear p2-done"), (2, "suite", "building pear g2"),
                           (9, "pear", "open"))
        self.assertEqual(got, {1: "stale: landed %s %s" % (self.p2_merge[:7], DATE), 2: None,
                               9: None})

    def test_a_repo_is_a_name_of_the_tables_repo_column(self):
        # d43 R2: a REPO named is a name too, so `pear` is named by none here.
        got, _ = self.reds((1, "suite", "waiting: pear p9-none"), (2, "suite", "building pear g2"),
                           repos=[])
        self.assertEqual(got, {1: None, 2: "stale: branch gone"})

    def test_the_text_view_prints_one_line_a_red(self):
        self.table((1, "pear", "building p1-live"), (2, "pear", "building p9-none; later"))
        code, out, err = self.check()
        self.assertEqual(code, 1, err)
        red = [line for line in out.splitlines() if "stale" in line and line.startswith("2")]
        self.assertEqual(len(red), 1, out)
        self.assertIn("building p9-none", red[0])
        self.assertNotIn("p1-live", out)


class Landed(Orchard):
    """Acceptance 2: the whole name, the branch's tip, and §5's unprovable case."""

    def test_g2_is_not_landed_by_g2bs_merge(self):
        got, _ = self.reds((1, "pear", "building g2"))
        self.assertEqual(got, {1: None})

    def test_an_otherwise_worded_merge_of_the_tip_is_landed(self):
        got, _ = self.reds((1, "pear", "building p5-quiet"))
        self.assertEqual(got, {1: "stale: landed %s %s" % (self.p5_merge[:7], DATE)})

    def test_a_deleted_branch_after_an_unnamed_merge_is_gone(self):
        got, _ = self.reds((1, "pear", "building p6-gone"))
        self.assertEqual(got, {1: "stale: branch gone"})


class Skipped(Orchard):
    """Acceptance 3: an absent repo is skipped and named; with no REPO, hq and suite only."""

    def test_a_row_whose_repo_is_absent_is_skipped_and_named(self):
        self.table((1, "pear", "building p1-live"), (2, "plum", "building p9-none"))
        absent = os.path.join(self.tmp, "plum")
        code, out, err = self.check(repos=[self.pear, absent])
        self.assertEqual(code, 0, out + err)
        skip = [line for line in out.splitlines() if line.startswith("skipped")]
        self.assertEqual(len(skip), 1, out)
        self.assertIn("2 plum", skip[0])

    def test_no_repo_named_reads_the_hq_and_suite_rows_only(self):
        self.table((1, "pear", "building p9-none"), (2, "hq", "waiting: owner 9"),
                   (3, "suite", "waiting: row 30"))
        code, out, err = self.check("--json", repos=[])
        self.assertEqual(code, 1, err)
        rows = {r["n"]: r for r in json.loads(out)["rows"]}
        self.assertIsNone(rows[1]["red"])
        self.assertTrue(rows[1]["skipped"])
        self.assertEqual((rows[2]["red"], rows[3]["red"]), (None, "resolved"))
        self.assertFalse(rows[2]["skipped"] or rows[3]["skipped"])

    def test_a_repo_with_no_nice_file_is_still_checked(self):
        self.assertFalse(os.path.exists(os.path.join(self.pear, "NICE_TO_HAVE.md")))
        got, code = self.reds((1, "pear", "building p9-none"))
        self.assertEqual((got, code), ({1: "stale: branch gone"}, 1))


class Write(Orchard):
    """Acceptance 4 and 5: `--write` moves a landed row out whole; `--check` alone and a
    `--write` without `--check` write nothing."""

    def setUp(self):
        super().setUp()
        self.put(self.done, DONE_HEAD)

    def test_write_moves_the_landed_row_and_nothing_else(self):
        self.table((7, "pear", "building p1-live"), (8, "pear", "building p2-done"))
        with open(self.handoff, encoding="utf-8") as handle:
            before = handle.read()
        code, out, err = self.check("--write")
        self.assertEqual(code, 0, out + err)
        with open(self.handoff, encoding="utf-8") as handle:
            after = handle.read()
        landed = [line for line in before.splitlines(True) if line.startswith("| 8 |")]
        self.assertEqual(after, before.replace(landed[0], ""))
        with open(self.done, encoding="utf-8") as handle:
            done = handle.read()
        self.assertTrue(done.startswith(DONE_HEAD))
        self.assertEqual(done.splitlines()[-1],
                         "8 Row 8 of the orchard, done %s %s" % (DATE, self.p2_merge[:7]))
        snap = self.bytes_of(self.handoff, self.done)
        code, out, err = self.check("--write")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.bytes_of(self.handoff, self.done), snap)

    def test_a_bulleted_done_file_takes_a_bullet(self):
        self.put(self.done, DONE_HEAD + "- 2026-11-02 off the build order: a pruning\n")
        self.table((8, "pear", "building p2-done"))
        self.assertEqual(self.check("--write")[0], 0)
        with open(self.done, encoding="utf-8") as handle:
            last = handle.read().splitlines()[-1]
        self.assertEqual(last, "- 8 Row 8 of the orchard, done %s %s" % (DATE, self.p2_merge[:7]))

    def test_write_leaves_a_red_that_is_not_landed(self):
        self.table((7, "pear", "building p9-none"), (8, "pear", "building p2-done"))
        code, out, err = self.check("--write")
        self.assertEqual(code, 1, out + err)
        with open(self.handoff, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("building p9-none", text)
        self.assertNotIn("p2-done", text)

    def test_check_alone_writes_nothing(self):
        self.table((7, "pear", "building p1-live"), (8, "pear", "building p2-done"))
        snap = self.bytes_of(self.handoff, self.done)
        self.assertEqual(self.check()[0], 1)
        self.assertEqual(self.bytes_of(self.handoff, self.done), snap)

    def test_write_without_check_is_a_usage_error(self):
        self.table((8, "pear", "building p2-done"))
        snap = self.bytes_of(self.handoff, self.done)
        out, err = io.StringIO(), io.StringIO()
        code = decisions.main(["backlog", "--write", "--order", self.handoff, self.pear],
                              out=out, err=err)
        self.assertEqual(code, 2)
        self.assertEqual(self.bytes_of(self.handoff, self.done), snap)

    def test_check_without_order_is_a_usage_error(self):
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(decisions.main(["backlog", "--check", self.pear], out=out, err=err), 2)


class Json(Orchard):
    """Acceptance 6: `--json` carries each row's reference and red."""

    def test_json_carries_the_reference_and_the_red(self):
        self.table((1, "hq", "waiting: owner 4; the shed"), (2, "suite", "waiting: row 1"),
                   (3, "suite", "waiting: pear p1-live"), (4, "hq", "waiting: the owner: picks"),
                   (5, "pear", "building p2-done"), (6, "suite", "building pear g2"),
                   (7, "pear", "done %s %s" % (DATE, self.p2_merge[:7])), (8, "pear", "watch: frost"))
        code, out, err = self.check("--json")
        self.assertEqual(code, 1, err)
        rows = {r["n"]: r for r in json.loads(out)["rows"]}
        refs = {n: r["reference"] for n, r in rows.items()}
        self.assertEqual(refs[1], {"kind": "waiting", "on": "owner", "n": 4})
        self.assertEqual(refs[2], {"kind": "waiting", "on": "row", "n": 1})
        self.assertEqual(refs[3], {"kind": "waiting", "on": "branch", "repo": "pear",
                                   "branch": "p1-live"})
        self.assertEqual(refs[4], {"kind": "waiting", "on": "the owner"})
        self.assertEqual(refs[5], {"kind": "building", "repo": None, "branch": "p2-done"})
        self.assertEqual(refs[6], {"kind": "building", "repo": "pear", "branch": "g2"})
        self.assertEqual(refs[7], {"kind": "done", "date": DATE, "sha": self.p2_merge[:7]})
        self.assertEqual(refs[8], {"kind": "watch"})
        self.assertEqual(rows[1]["red"], "answered")
        self.assertTrue(rows[5]["red"].startswith("stale: landed"))
        self.assertEqual(json.loads(out)["stale"], 2)


class OwnerLink(Home):
    """Acceptance 7, R7: the owner's file that is a link into a checkout stays the owner's."""

    def test_the_owners_file_linked_into_a_checkout_is_the_owners(self):
        dots = os.path.join(self.home, "work", "dots")
        os.makedirs(os.path.join(dots, ".git"))
        with open(os.path.join(dots, "CLAUDE.md"), "w", encoding="utf-8") as handle:
            handle.write("# Mine\n" + MARKED)  # dc2 R7: render rewrites a block that is there
        target = os.path.join(self.home, ".claude", "CLAUDE.md")
        os.makedirs(os.path.dirname(target))
        os.symlink(os.path.join(dots, "CLAUDE.md"), target)
        for _ in range(2):
            code, _, err = self.render("--into", target)
            self.assertEqual(code, 0, err)
        self.assertEqual(lines(self.owner), ["~/.claude/CLAUDE.md"])
        self.assertFalse(os.path.exists(os.path.join(dots, ".claude", GATES)))
        self.assertTrue(os.path.islink(target))


class Round1(Orchard):
    """d39 r1: F1 a REPO by its real path, F3 no `main` is skipped, F5 a branch word's
    backticks and trailing mark, F4 the table's lines numbered one way."""

    ROWS = ((1, "pear", "building p2-done"), (2, "pear", "building p9-none"),
            (3, "pear", "building p1-live"))

    def test_f1_a_repo_is_named_by_its_real_path(self):
        plain = self.reds(*self.ROWS)
        link = os.path.join(self.tmp, "fruit")
        os.symlink(self.pear, link)
        for spelled in (self.pear + os.sep, link):
            self.assertEqual(self.reds(*self.ROWS, repos=[spelled]), plain, spelled)
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.pear)
        self.assertEqual(self.reds(*self.ROWS, repos=["."]), plain)
        self.assertEqual(plain[1], 1)

    def test_f3_a_repo_with_no_main_is_skipped_never_red_nor_moved(self):
        kiwi = os.path.join(self.tmp, "kiwi")
        os.makedirs(kiwi)
        git(kiwi, "init", "-q")
        git(kiwi, "symbolic-ref", "HEAD", "refs/heads/trunk")
        commit(kiwi, "start.txt")
        git(kiwi, "checkout", "-q", "-b", "feat")
        git(kiwi, "checkout", "-q", "-b", "f1")
        commit(kiwi, "f1.txt")
        git(kiwi, "checkout", "-q", "feat")
        git(kiwi, "merge", "-q", "--no-ff", "-m", "Merge f1: the kiwi", "f1")
        self.put(self.done, DONE_HEAD)
        self.table((3, "kiwi", "building f1"))
        snap = self.bytes_of(self.handoff, self.done)
        code, out, err = self.check("--json", "--write", repos=[kiwi])
        self.assertEqual(code, 0, out + err)
        row = json.loads(out)["rows"][0]
        self.assertIsNone(row["red"])
        self.assertTrue(row["skipped"])
        self.assertEqual(self.bytes_of(self.handoff, self.done), snap)
        code, out, _ = self.check(repos=[kiwi])
        self.assertIn("3 kiwi", [line for line in out.splitlines() if line.startswith("skipped")][0])

    def test_f5_a_branch_word_loses_backticks_and_one_trailing_mark(self):
        got, _ = self.reds((1, "pear", "building `p1-live`"), (2, "pear", "building p1-live: its review"),
                           (3, "pear", "building `p2-done`."), (4, "suite", "waiting: pear `p1-live`,"),
                           (5, "suite", "waiting: pear p2-done:"))
        landed = "stale: landed %s %s" % (self.p2_merge[:7], DATE)
        self.assertEqual(got, {1: None, 2: None, 3: landed, 4: None, 5: landed})

    def test_f4_a_form_feed_or_a_line_separator_above_the_table_moves_the_row(self):
        self.put(self.done, DONE_HEAD)
        self.table((7, "pear", "building p1-live"), (8, "pear", "building p2-done"))
        with open(self.handoff, encoding="utf-8", newline="") as handle:
            text = handle.read()
        text = text.replace("# Handoff\n", "# Handoff\n\nA\fpage, a line, a\rreturn.\n")
        self.put(self.handoff, text)
        code, out, err = self.check("--write")
        self.assertEqual(code, 0, out + err)
        with open(self.handoff, encoding="utf-8", newline="") as handle:
            after = handle.read()
        row = [line for line in text.split("\n") if line.startswith("| 8 |")][0] + "\n"
        self.assertEqual(after, text.replace(row, ""))


class Round1Owner(Home):
    """d39 r1 F2: a config folder that is itself a link into a checkout does not pull a file
    spelled inside that checkout into the owner's list (as at 9dd7af4)."""

    def test_f2_a_file_spelled_in_the_checkout_stays_the_checkouts(self):
        dots = os.path.join(self.home, "work", "dots")
        os.makedirs(os.path.join(dots, ".git"))
        os.makedirs(os.path.join(dots, "claude"))
        os.symlink(os.path.join(dots, "claude"), os.path.join(self.home, ".claude"))
        code, _, err = self.render("--into", os.path.join(dots, "claude", "CLAUDE.md"))
        self.assertEqual(code, 0, err)
        self.assertEqual(lines(os.path.join(dots, ".claude", GATES)), ["claude/CLAUDE.md"])
        self.assertFalse(os.path.exists(os.path.join(dots, "claude", GATES)))


class Round2(Orchard):
    """d39 r2 F1: the first word after `waiting:` loses a trailing `,` or `.` again."""

    def test_r2_f1_a_comma_after_the_first_waiting_word(self):
        got, code = self.reds((1, "suite", "waiting: pear, p2-done"), (2, "hq", "waiting: owner, 4"),
                              (3, "suite", "waiting: row. 30"), (9, "pear", "open"))
        landed = "stale: landed %s %s" % (self.p2_merge[:7], DATE)
        self.assertEqual(got, {1: landed, 2: "answered", 3: "resolved", 9: None})
        self.assertEqual(code, 1)
