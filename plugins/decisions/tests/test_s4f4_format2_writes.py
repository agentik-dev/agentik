"""s4f4-format2-writes (design/packets/s4f4-format2-writes.md): three S4 rows of the writes
and one probe. Rows: `r1` a target in the system's temp folder, outside the home folder and
any checkout, goes on no edit-gates list; `r2` a released ADR file ends with one newline;
`r3` the README source describes ADRs in prose and `release`; `p1` the probe of
`merge=union` on `decisions/log.jsonl`; `unchanged` the gate list in a checkout and below
the home folder. The project is the made-up spool daemon `spoold`; every folder is made
under a temp dir."""

import io
import json
import os
import subprocess
import tempfile

from decisions import adrlog, render
from tests.hermetic import REPO
from tests.test_d48_format2_writes import DRAFTS, DRAFTS_PROSE, Base, in_prose

GATES = os.path.join(".claude", "edit-gates")


def git(repo, *argv):
    """git in `repo` as the bare user `t`; (exit code, output)."""
    run = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=", "-c",
                          "commit.gpgsign=false", "-C", repo] + list(argv),
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         universal_newlines=True)
    # A warning on stderr is neither a revision nor a conflicted path.
    return run.returncode, run.stdout + (run.stderr if run.returncode else "")


class Gate(Base):
    """`list_gate` on targets in a temp home, beside a temp folder outside it."""

    def setUp(self):
        super().setUp()
        self.home = os.path.expanduser("~")
        self.owner = os.path.join(self.home, GATES)

    def lines(self, gates):
        if not os.path.exists(gates):
            return []
        return [line.strip() for line in self.read(gates).splitlines()
                if line.strip() and not line.startswith("#")]

    def gate(self, target):
        """(list written, warning text) of `list_gate` on `target`."""
        err = io.StringIO()
        return render.list_gate(target, err=err), err.getvalue()

    def checkout(self, where):
        os.makedirs(where)
        self.assertEqual(git(where, "init", "-q", "-b", "main")[0], 0)
        return where


class R1Temp(Gate):

    def test_r1_the_temp_home_is_under_the_temp_folder(self):
        temp = os.path.realpath(tempfile.gettempdir())
        for path in (self.tmp, self.home):
            self.assertTrue(os.path.realpath(path).startswith(temp + os.sep), path)
        self.assertFalse(os.path.realpath(self.tmp).startswith(
            os.path.realpath(self.home) + os.sep))

    def test_r1_a_temp_target_outside_home_and_any_checkout_is_listed_nowhere(self):
        for target in (os.path.join(self.tmp, "spoold", "DECISIONS.md"),
                       os.path.join(self.tmp, "DECISIONS.md"),
                       os.path.join(self.tmp, "spoold", "decisions", "[0-9]*.md")):
            with self.subTest(target=target):
                self.assertEqual(self.gate(target), (None, ""))
                self.assertFalse(os.path.exists(self.owner))
                self.assertFalse(os.path.exists(os.path.join(self.tmp, "spoold", GATES)))

    def test_r1_a_link_from_home_into_the_temp_folder_is_listed_nowhere(self):
        outside = os.path.join(self.tmp, "spoold")
        os.makedirs(outside)
        link = os.path.join(self.home, "spoold-link")
        os.symlink(outside, link)
        target = os.path.join(link, "DECISIONS.md")
        found = self.gate(target)
        self.assertEqual(found, (os.path.join(self.home, "spoold-link", GATES), ""))
        self.assertEqual(self.lines(found[0]), ["DECISIONS.md"])
        self.assertFalse(os.path.exists(self.owner))

    def test_r1_a_target_below_home_is_listed_as_at_the_pin(self):
        folder = os.path.join(self.home, "work", "spoold")
        found = self.gate(os.path.join(folder, "DECISIONS.md"))
        self.assertEqual(found, (os.path.join(folder, GATES), ""))
        self.assertEqual(self.lines(found[0]), ["DECISIONS.md"])
        self.assertFalse(os.path.exists(self.owner))


class Unchanged(Gate):

    def test_unchanged_a_checkout_in_the_temp_folder_lists_in_its_own_list(self):
        repo = self.checkout(os.path.join(self.tmp, "spoold"))
        found = self.gate(os.path.join(repo, "decisions", "log.jsonl"))
        self.assertEqual(found, (os.path.join(repo, GATES), ""))
        self.assertEqual(self.lines(found[0]), ["decisions/log.jsonl"])
        self.assertFalse(os.path.exists(self.owner))

    def test_unchanged_a_checkout_below_home_lists_in_its_own_list(self):
        repo = self.checkout(os.path.join(self.home, "code", "spoold"))
        found = self.gate(os.path.join(repo, "DECISIONS.md"))
        repo = os.path.realpath(repo)  # a checkout's list is found from its real path
        self.assertEqual(found, (os.path.join(repo, GATES), ""))
        self.assertEqual(self.lines(found[0]), ["DECISIONS.md"])

    def test_unchanged_the_owners_folder_lists_in_the_owners_list(self):
        found = self.gate(os.path.join(self.home, ".claude", "CLAUDE.md"))
        self.assertEqual(found, (self.owner, ""))
        self.assertEqual(self.lines(self.owner), ["~/.claude/CLAUDE.md"])

    def test_a_target_outside_home_and_temp_is_on_no_list(self):
        # dc3 R1: the owner's list takes only the user-scoped files, so a file outside the
        # home folder and any checkout goes on no list, in the temp folder or not
        target = "/spoold-nowhere/DECISIONS.md"
        temp = os.path.realpath(tempfile.gettempdir())
        self.assertFalse(os.path.realpath(target).startswith(temp + os.sep))
        self.assertEqual(self.gate(target), (None, ""))
        self.assertFalse(os.path.exists(self.owner))

    def test_unchanged_a_render_in_a_temp_checkout_lists_its_files(self):
        repo = self.repo(drafts={})
        self.ok("render")
        self.assertIn("decisions/log.jsonl", self.lines(os.path.join(repo, GATES)))
        self.assertFalse(os.path.exists(self.owner))


class R3Readme(Base):

    def test_r3_the_readme_source_names_prose_supersedes_and_release(self):
        source = self.read(os.path.join(REPO, "design", "readme", "source.md"))
        for word in ("`supersedes: N`", "`release` lines", "agentik-spec",
                     "in prose", "`migrate --import`"):
            self.assertIn(word, source)


class P1Union(Base):
    """P1, a probe: two branches each append a different event and the same event to
    `decisions/log.jsonl`, merged with the `.gitattributes` line `init` writes."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_p1_the_same_event_at_another_place_is_written_twice",
             "test_p1_the_same_event_last_on_both_branches_is_written_once",)

    def merged(self, ours, theirs):
        """The log after branch `a` accepts `ours` and branch `b` accepts `theirs`, each in
        order, and `a` merges `b`: (merge exit, log lines, fold problem or None, lint)."""
        drafts = DRAFTS_PROSE if in_prose(self) else DRAFTS  # c2 R1
        repo = self.repo(drafts={n: drafts[n] for n in (3, 5, 10)})
        self.ok("render")
        self.assertEqual(git(repo, "add", ".")[0], 0)
        self.assertEqual(git(repo, "commit", "-q", "-m", "drafts")[0], 0)
        # `accept` runs on branch main alone: branch `b` is main's work, kept aside, and
        # main is reset to the base before its own work
        status, revision = git(repo, "rev-parse", "HEAD")
        self.assertEqual(status, 0, revision)
        base = revision.strip()
        for branch, numbers in (("b", theirs), ("main", ours)):
            for number in numbers:
                self.ok("accept", str(number), "--source", "s")
            self.assertEqual(git(repo, "add", ".")[0], 0)
            self.assertEqual(git(repo, "commit", "-q", "-m", branch)[0], 0)
            if branch == "b":
                self.assertEqual(git(repo, "branch", "b")[0], 0)
                self.assertEqual(git(repo, "reset", "-q", "--hard", base)[0], 0)
        code, said = git(repo, "merge", "-q", "--no-edit", "b")
        log = self.read(os.path.join(self.decisions, adrlog.LOG)).splitlines()
        try:
            adrlog.fold(self.decisions)
            folded = None
        except Exception as exc:  # the probe records what the fold raises
            folded = "%s: %s" % (type(exc).__name__, exc)
        conflicts = git(repo, "diff", "--name-only", "--diff-filter=U")[1].split()
        return code, log, folded, adrlog.lint(self.decisions), conflicts

    def accepts(self, log):
        events = [json.loads(line) for line in log]
        return [e["adr"] for e in events if e["event"] == "accept"]

    def test_p1_the_same_event_last_on_both_branches_is_written_once(self):
        code, log, folded, lint, conflicts = self.merged((3, 10), (5, 10))
        self.assertEqual(self.accepts(log), [3, 5, 10])
        self.assertEqual(len(log), len(set(log)))
        self.assertIsNone(folded)
        self.assertEqual((code != 0, conflicts), (True, ["CLAUDE.md", "DECISIONS.md"]))
        self.assertEqual(lint, [])

    def test_p1_the_same_event_at_another_place_is_written_twice(self):
        code, log, folded, lint, conflicts = self.merged((10, 3), (5, 10))
        self.assertEqual(self.accepts(log), [10, 3, 5, 10])
        self.assertIsNone(folded)
        self.assertEqual((code != 0, conflicts), (True, ["CLAUDE.md", "DECISIONS.md"]))
        # the union writes ADR 10's accept line twice, and the lint names the second (qa3 R6)
        self.assertEqual(lint, ["log.jsonl:4: a second digest line for ADR 10, whose first "
                                "is line 1; the same bytes as line 1, which agentik decisions "
                                "render --repair removes"])
