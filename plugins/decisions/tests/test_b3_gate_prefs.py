"""b3-gate-prefs (design/packets/b3-gate-prefs.md): on a format-2 ledger, `render`,
`accept` and `prefer` list seven targets on the edit-gates list, the five of d48 R8 and
`PREFERENCES.md` and `preferences/log.jsonl` in the records folder. Rows: `r1` the seven,
with the records beside the ledger and in another checkout; `unchanged` a format-1 ledger
and a repo whose records are unset. The project is the made-up spool daemon `spoold`;
every folder is made under a temp dir."""

import io
import os
import subprocess
from unittest import mock

from decisions import common, format2, render
from tests.test_d48_format2_writes import DRAFTS, DRAFTS_PROSE, GATED, Base, in_prose
from tests.test_d55_preferences_verbs import P2_ADD, add_argv

PREFS = ["PREFERENCES.md", "preferences/log.jsonl"]
FORMAT1 = "# Decisions\n\n## In force\n"


def git(repo, *argv):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=", "-c",
                    "commit.gpgsign=false", "-C", repo] + list(argv), check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Fixture(Base):

    def lines(self, gates):
        """The non-comment lines of the list `gates`; none where it is absent."""
        if not os.path.exists(gates):
            return []
        return [line.strip() for line in self.read(gates).splitlines()
                if line.strip() and not line.startswith("#")]

    def own(self, top):
        return os.path.join(top, ".claude", "edit-gates")

    def runs(self, verb):
        """The verb's two runs: a first that lists, a second that must add no line."""
        if verb == "render":
            return [("render",), ("render",)]
        if verb == "accept":
            return [("accept", "3", "--source", "s"), ("accept", "5", "--source", "s")]
        return [tuple(add_argv()), tuple(P2_ADD)]

    def held(self, repo, verb, lists, expected):
        """Each run of `verb` leaves each list of `lists` holding `expected`, each once."""
        first, second = self.runs(verb)
        out = self.ok(*first)
        self.assertIn("now on the edit-gates list", out)
        for gates, want in zip(lists, expected):
            found = self.lines(gates)
            for line in want:
                self.assertEqual(found.count(line), 1, (verb, gates, found))
            self.assertEqual(len(found), len(set(found)), (verb, gates, found))
        before = [self.read(gates) for gates in lists]
        out = self.ok(*second)
        self.assertNotIn("now on the edit-gates list", out)
        self.assertEqual([self.read(gates) for gates in lists], before, verb)


class R1Seven(Fixture):
    """R1: the five and the two preference files, each once, with the records beside the
    ledger and in another checkout."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r1_records_beside_the_ledger", "test_r1_records_in_another_checkout")

    def test_one_gate_write_per_list_and_none_when_current(self):
        repo = self.repo(drafts={})
        ledger = os.path.join(repo, "DECISIONS.md")
        gates = self.own(repo)
        self.write(gates, "# Keep this comment")
        err = io.StringIO()
        with mock.patch.object(render, "write_text", wraps=render.write_text) as write:
            listed = format2.list_gates(ledger, err, "render", preferences=True)
            again = format2.list_gates(ledger, err, "render", preferences=True)
        self.assertEqual(err.getvalue(), "")
        write.assert_called_once()
        self.assertEqual([where for _, where in listed], [gates] * 7)
        self.assertEqual([where for _, where in again], [None] * 7)
        self.assertEqual(self.read(gates).splitlines(), ["# Keep this comment"] + GATED + PREFS)

    def test_busy_gate_folder_preserves_the_list_and_warns(self):
        repo = self.repo(drafts={})
        gates = self.own(repo)
        before, err = self.read(gates), io.StringIO()
        with mock.patch.object(render, "flocked", return_value=False), \
                mock.patch.object(render, "NEW_WAIT", 0):
            self.assertIsNone(render.list_gate(os.path.join(repo, "file.md"), err))
        self.assertIn("another writer", err.getvalue())
        self.assertEqual(self.read(gates), before)

    def test_r1_records_beside_the_ledger(self):
        for verb in ("render", "accept", "prefer"):
            with self.subTest(verb=verb):
                os.chdir(self.tmp)
                repo = self.repo(name="spoold-" + verb)
                self.held(repo, verb, [self.own(repo)], [GATED + PREFS])

    def test_r1_records_in_another_checkout(self):
        for verb in ("render", "accept", "prefer"):
            with self.subTest(verb=verb):
                os.chdir(self.tmp)
                hold = os.path.join(self.tmp, "hold-" + verb)
                records = os.path.join(hold, "repos", "spoold")
                os.makedirs(records)
                subprocess.run(["git", "-C", hold, "init", "-q", "-b", "main"], check=True)
                repo = os.path.join(self.tmp, "work-" + verb, "spoold")
                os.makedirs(repo)
                subprocess.run(["git", "-C", repo, "init", "-q", "-b", "main"], check=True)
                git(repo, "config", common.RECORDS_KEY, records)
                os.chdir(repo)
                self.ok("init", "--format", "2")
                self.decisions = os.path.join(repo, "decisions")
                for number in (3, 5):
                    self.draft(number, (DRAFTS_PROSE if in_prose(self) else DRAFTS)[number])
                self.held(repo, verb, [self.own(repo), self.own(hold)],
                          [GATED, ["repos/spoold/" + p for p in PREFS]])
                self.assertFalse([line for line in self.lines(self.own(repo))
                                  if line.endswith(PREFS[0]) or line.endswith(PREFS[1])])
                self.assertEqual(len(self.lines(self.own(hold))), 2)


class Unchanged(Fixture):
    """The format-1 list and the records-unset list are the pin's."""

    def test_unchanged_format1_render(self):
        repo = os.path.join(self.tmp, "spoold")
        os.makedirs(repo)
        subprocess.run(["git", "-C", repo, "init", "-q", "-b", "main"], check=True)
        os.chdir(repo)
        self.write(os.path.join(repo, "DECISIONS.md"), FORMAT1)
        self.ok("render")
        self.assertEqual(self.lines(self.own(repo)), ["CLAUDE.md"])

    def test_unchanged_records_unset(self):
        """With the records unset, each of the three verbs refuses as at the pin, and the
        list keeps what `init` wrote before the records were declared out."""
        repo = self.repo()
        before = self.read(self.own(repo))
        self.write(os.path.join(repo, ".hygiene-allow"), "records: out\n")
        git(repo, "add", ".hygiene-allow")
        git(repo, "commit", "-q", "-m", "declare")
        common.records_reset()
        self.addCleanup(common.records_reset)
        for argv in (("render",), ("accept", "3", "--source", "s"), tuple(add_argv())):
            with self.subTest(verb=argv[0]):
                code, out, err = self.run_cli(*argv)
                self.assertEqual(code, 2, out + err)
                self.assertIn("the key agentik.records is not set", err)
                self.assertEqual(self.read(self.own(repo)), before)

    def test_unchanged_records_unset_lists_the_five(self):
        """`list_gates` where the records are unset: the five, as at the pin."""
        repo = self.repo()
        self.write(os.path.join(repo, ".hygiene-allow"), "records: out\n")
        git(repo, "add", ".hygiene-allow")
        git(repo, "commit", "-q", "-m", "declare")
        common.records_reset()
        self.addCleanup(common.records_reset)
        ledger = os.path.join(repo, "DECISIONS.md")
        targets = [os.path.relpath(t, repo) for t in format2.gate_targets(ledger)]
        self.assertEqual(targets, GATED)


class R1Unset(Fixture):
    """R1: where the records are unset, the targets of the three verbs leave the two
    preference files out and keep the five."""

    def test_r1_records_unset_keeps_the_five(self):
        repo = self.repo()
        self.write(os.path.join(repo, ".hygiene-allow"), "records: out\n")
        git(repo, "add", ".hygiene-allow")
        git(repo, "commit", "-q", "-m", "declare")
        common.records_reset()
        self.addCleanup(common.records_reset)
        ledger = os.path.join(repo, "DECISIONS.md")
        targets = format2.gate_targets(ledger, verb="render")
        self.assertEqual([os.path.relpath(t, repo) for t in targets], GATED)

    def test_r1_records_beside_names_seven(self):
        repo = self.repo()
        ledger = os.path.join(repo, "DECISIONS.md")
        targets = format2.gate_targets(ledger, verb="render")
        self.assertEqual([os.path.relpath(t, repo) for t in targets], GATED + PREFS)
