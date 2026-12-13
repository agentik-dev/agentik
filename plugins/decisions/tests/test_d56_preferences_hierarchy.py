"""d56 (design/packets/d56-preferences-hierarchy.md): the two preferences files above a
repo's, the set in force across the three, the ADR keys `drawn-from` and `departs-from`, and
the views `prefs --drawn` and `prefs --departs`. The fixture: a temp home whose
`.claude/CLAUDE.md` names a format-2 ledger holding `P4`; the parent folder's `CLAUDE.md`
names a second one holding `P1`; under it the temp git repo of d55, the made-up print daemon
`spoold`, with the design's `P1` and `P2` and the design's ADR 9 drawn from `P1`. Rows r1 to
r7 and r1_render are the packet's."""

import os
from unittest import mock

from decisions import adr, format2, preferences
from tests.test_d45_format_guard import snapshot
from tests.test_d46_adr_log import PROSE9, in_prose, make, prose
from tests.test_d48_format2_writes import ADR3, ADR9, FRONT, PROSE_ADR3, PROSE_ADR5,\
    PROSE_ADR9, TODAY, Base
from tests.test_d50_preferences_log import P1_TEXT, P2_TEXT, STATE
from tests.test_d55_preferences_verbs import P1_TITLE, P2_TITLE, P2_ADD, add_argv

BLOCK = ("<!-- BEGIN GENERATED: decisions -->\nGenerated from `%s` by `agentik decisions "
         "render`; edit the ledger and rerun it, never this block.\n"
         "<!-- END GENERATED: decisions -->\n")
P4_TITLE = "Structured logs"
P4_TEXT = ("Each tool logs one JSON object a line, even over free text, because a reader can "
           "filter it. It yields for a one-shot script.")
T1_TITLE = "One binary per tool"
T1_TEXT = ("Each tool ships one static binary, even over a runtime and its packages, because a "
           "host needs nothing else. It yields for a plugin of a host program.")
OPS = "Operations"
ADR9_TITLE = "Diagnostics go through the admin socket"
ADR10_TITLE = "A full queue has its own exit status"


def keyed(text, *lines):
    """`text` with `lines` added last in its front matter."""
    return text.replace("\n---\n# ADR", "\n%s\n---\n# ADR" % "\n".join(lines), 1)


def event(ident, title, text, section=OPS, date="2026-11-01", **more):
    found = {"event": "prefer", "id": ident, "kind": "add", "date": date, "section": section,
             "title": title, "text": text, "source": "survey item 1"}
    found.update(more)
    return found


class Fixture(Base):

    def made(self, tree_names="hq/DECISIONS.md", user=True):
        """The repo with P1, P2 and the accepted ADRs 3 and 9, both drawn from P1; the
        user's ledger with P4 and the tree's with P1."""
        # c2 R1: a prose test's ADRs 3 and 9 in prose; 9 keeps 3 accepted, as its
        # operations did
        three, nine = (PROSE_ADR3, PROSE_ADR9.replace("supersedes: 3\n", "")) \
            if in_prose(self) else (ADR3, ADR9)
        repo = self.repo(drafts={3: keyed(three, "drawn-from: P1"),
                                 9: keyed(nine, "drawn-from: P1")})
        self.repo_path = repo
        self.home = os.environ["HOME"]
        self.user_ledger = os.path.join(self.home, "ledgers", "own", "DECISIONS.md")
        self.user_claude = os.path.join(self.home, ".claude", "CLAUDE.md")
        self.tree_ledger = os.path.join(self.tmp, "hq", "DECISIONS.md")
        self.tree_claude = os.path.join(self.tmp, "CLAUDE.md")
        if user:
            self.above(self.user_ledger, [event("P4", P4_TITLE, P4_TEXT)])
            self.write(self.user_claude, BLOCK % "~/ledgers/own/DECISIONS.md")
        self.above(self.tree_ledger, [event("P1", T1_TITLE, T1_TEXT)])
        self.write(self.tree_claude, BLOCK % tree_names)
        self.ok(*add_argv())
        self.ok(*P2_ADD)
        self.ok("accept", "3", "9", "--source", "question 9")
        return repo

    def above(self, ledger, events, front=FRONT):
        self.write(ledger, front + "# Decisions\n")
        self.write(os.path.join(os.path.dirname(ledger), "preferences", "log.jsonl"),
                   "".join(preferences.line(e) + "\n" for e in events))

    def user_log(self):
        return os.path.join(os.path.dirname(self.user_ledger), "preferences", "log.jsonl")

    def tilde(self, path):
        real, home = os.path.realpath(path), os.path.realpath(self.home)
        return "~" + real[len(home):] if real.startswith(home + os.sep) else real


REPO_PART = ("P1 %s (%s)\n%s\n\nP2 %s (%s)\n%s\n"
             % (P1_TITLE, STATE, P1_TEXT, P2_TITLE, STATE, P2_TEXT))


class Effective(Fixture):
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r1_a_log_above_that_cannot_be_read",
             "test_r1_none_above_prints_the_repo_line",
             "test_r1_the_repo_is_the_tree",
             "test_r1_the_user_is_the_tree",
             "test_r1_three_files_in_order",
             "test_r1_user_file_missing_format1_or_no_log",)

    def user_part(self):
        return "user: %s\nuser:P4 %s (%s)\n%s\n" % (self.tilde(self.user_ledger), P4_TITLE,
                                                     OPS, P4_TEXT)

    def tree_part(self):
        return "tree: %s\ntree:P1 %s (%s)\n%s\n" % (self.tilde(self.tree_ledger), T1_TITLE,
                                                     OPS, T1_TEXT)

    def repo_part(self):
        return "repo: %s\n%s" % (self.tilde(os.path.join(self.repo_path, "DECISIONS.md")),
                                 REPO_PART)

    def test_r1_three_files_in_order(self):
        self.made()
        code, out, err = self.run_cli("prefs")
        self.assertEqual((code, err), (0, ""), out + err)
        self.assertEqual(out, "\n".join((self.user_part(), self.tree_part(), self.repo_part())))
        self.assertTrue(out.startswith("user: ~/ledgers/own/DECISIONS.md\n"), out)

    def test_r1_user_file_missing_format1_or_no_log(self):
        self.made()
        expected = "\n".join((self.tree_part(), self.repo_part()))
        cases = [lambda: os.remove(self.user_claude),
                 lambda: self.write(self.user_ledger, "# Decisions\n"),
                 lambda: os.remove(self.user_log())]
        for spoil in cases:
            self.above(self.user_ledger, [event("P4", P4_TITLE, P4_TEXT)])
            self.write(self.user_claude, BLOCK % "~/ledgers/own/DECISIONS.md")
            spoil()
            code, out, err = self.run_cli("prefs")
            self.assertEqual((code, out, err), (0, expected, ""))

    def test_r1_a_log_above_that_cannot_be_read(self):
        self.made()
        with open(self.user_log(), "ab") as handle:
            handle.write(b"{not json\n")
        code, out, err = self.run_cli("prefs")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(out, "\n".join((self.tree_part(), self.repo_part())))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("prefs: warning: the user's preferences give nothing: "),
                        err)
        self.assertIn("log.jsonl:2", err)

    def test_r1_the_repo_is_the_tree(self):
        self.made(tree_names="spoold/DECISIONS.md")
        code, out, err = self.run_cli("prefs")
        self.assertEqual((code, err), (0, ""), out + err)
        self.assertEqual(out, "\n".join((self.user_part(), self.repo_part())))
        self.assertEqual(out.count("P2 "), 1)

    def test_r1_the_user_is_the_tree(self):
        self.made(tree_names=os.path.join(os.environ["HOME"], "ledgers", "own", "DECISIONS.md"))
        code, out, err = self.run_cli("prefs")
        self.assertEqual((code, err), (0, ""), out + err)
        self.assertEqual(out, "tree: %s\ntree:P4 %s (%s)\n%s\n\n%s"
                         % (self.tilde(self.user_ledger), P4_TITLE, OPS, P4_TEXT,
                            self.repo_part()))

    def test_r1_none_above_prints_the_repo_line(self):
        self.made(user=False)
        os.remove(self.tree_claude)
        # s4a R4: the repo's file holds preferences, so it has its `repo:` line
        self.assertEqual(self.ok("prefs"), self.repo_part())


P3_TITLE = "Logs as events"
P3_TEXT = ("`spoold` logs each job as one event line, even over a line of text, because the "
           "queue's tools read it back. It yields for a crash before the log opens.")
REPLACING = add_argv(P3_TITLE, P3_TEXT, "survey item 3", OPS, ["--replaces", "user:P4"])


class ReplacesRefused(Fixture):

    def unchanged(self, *argv):
        before = (snapshot(self.tmp), snapshot(self.home))
        code, out, err = self.run_cli(*argv)
        self.assertEqual(code, 2, out + err)
        self.assertEqual((snapshot(self.tmp), snapshot(self.home)), before)
        return " ".join((out + err).split())

class Keys(Fixture):
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r4_accept_reads_nothing_above_without_the_keys",
             "test_r4_parse",
             "test_r4_propose_writes_both_keys",)

    def malformed_at(self, text, line):
        with self.assertRaises(adr.Malformed) as caught:
            adr.parse(text)
        self.assertEqual(caught.exception.line, line, str(caught.exception))
        return str(caught.exception)

    def test_r4_parse(self):
        self.assertEqual(adr.parse(PROSE9).drawn_from, ("P1",))
        self.assertEqual(adr.parse(PROSE9).departs_from, ())
        two = keyed(PROSE_ADR3, "departs-from: P1, user:P4")
        self.assertEqual(adr.parse(two).departs_from, ("P1", "user:P4"))
        self.assertEqual(adr.parse(two).drawn_from, ())
        self.assertIn("drawn-from holds P<n>",
                      self.malformed_at(keyed(PROSE_ADR3, "drawn-from: p1"), 7))
        self.malformed_at(keyed(PROSE_ADR3, "source: s", "departs-from: P1,P2"), 8)
        self.malformed_at(keyed(PROSE_ADR3, "drawn-from: P1, P0"), 7)
        self.malformed_at(keyed(PROSE_ADR3, "drawn-from: home:P1"), 7)
        # an ADR without the keys digests as at the pin
        self.assertEqual(adr.digest(PROSE_ADR3), "sha256:c2a58005855097db1d8e9f0e193e0cbceed1bc4"
                         "722efcc22bc515ff7e9fb92f6")
        self.assertEqual(adr.digest(PROSE9), "sha256:9e9ebe5f82455840ce8b17719be1bb3d34e2c0b"
                         "05973395215db2b3b33f7298a")

    def test_r4_propose_writes_both_keys(self):
        repo = self.made()
        out = self.ok("propose", "--title", "Job history in files", "--area", "Queue",
                      "--drawn-from", "P1", "--departs-from", "user:P4",
                      "--departs-from", "tree:P1")
        draft = os.path.join(repo, out.split("wrote ")[1].split(",")[0])
        text = self.read(draft)
        self.assertIn("\ndate: %s\ndrawn-from: P1\ndeparts-from: user:P4, tree:P1\n---\n"
                      % TODAY, text)
        # the draft parses once its placeholder line is prose (c2 R1)
        parsed = adr.parse(text.replace(format2.PROSE_PLACEHOLDER,
                                        "`spoold` keeps history in files."))
        self.assertEqual((parsed.drawn_from, parsed.departs_from), (("P1",), ("user:P4",
                                                                               "tree:P1")))
        said = self.refused(repo, "propose", "--title", "T", "--area", "Queue",
                            "--drawn-from", "p1")
        self.assertIn("--drawn-from p1 is not P<n>", said)
        self.assertIn("takes no --drawn-from",
                      self.refused(repo, "propose", "--renumber", "12", "--drawn-from", "P1"))

    def test_r4_after_source(self):
        text = format2.with_after_source(keyed(ADR3, "source: s", "proof: none"),
                                         [("drawn-from", "P1")])
        self.assertIn("\nsource: s\ndrawn-from: P1\nproof: none\n---\n", text)

    def test_r4_accept_reads_nothing_above_without_the_keys(self):
        self.made()
        self.draft(5, PROSE_ADR5)
        with mock.patch("decisions.format2_prefs.above") as reached:
            code, out, err = self.run_cli("accept", "5", "--source", "q")
        self.assertEqual((code, err), (0, ""), out + err)
        reached.assert_not_called()


def departing(number, title, in_prose_form=False):
    """c2 R1: in prose where `in_prose_form`."""
    keys = dict(status="proposed", area="Queue", title=title)
    text = prose(number, "`spoold` may keep `history.db` in SQLite.", **keys) \
        if in_prose_form else \
        make(number, ["- %d.1 `spoold` MAY keep `history.db` in SQLite." % number], **keys)
    return keyed(text, "departs-from: P1")


class Reversal(Fixture):

    def reverse(self, ident, *more):
        return self.ok("prefer", "reverse", ident, "--title", "A service before files",
                       "--text", "A daemon keeps state in a database, even over plain files. "
                       "It yields for a one-host queue.", "--source", "question 5", *more)

class Render(Fixture):
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r1_render_reads_no_file_above",)

    def runs(self, repo):
        found = [self.run_cli(*argv) for argv in (["render"], ["render", "--check"],
                                                  ["render", "--lint"])]
        return found, snapshot(repo)

    def test_r1_render_reads_no_file_above(self):
        repo = self.made()
        self.ok(*REPLACING)
        out = self.ok("propose", "--title", "Logs as events", "--area", "Queue",
                      "--drawn-from", "user:P4", "--departs-from", "tree:P1")
        draft = os.path.join(repo, out.split("wrote ")[1].split(",")[0])
        number = int(os.path.basename(draft)[:4])
        self.write(draft, self.read(draft).replace(
            format2.PROSE_PLACEHOLDER, "`spoold` logs each job as one event line to "
            "`events.log`."))
        self.ok("accept", str(number), "--source", "q")
        with mock.patch("decisions.format2_prefs.above", side_effect=AssertionError) as reach:
            present = self.runs(repo)
        reach.assert_not_called()
        self.assertEqual([code for code, _out, _err in present[0]], [0, 0, 0], present[0])
        empty = os.path.join(self.tmp, "empty-home")
        os.makedirs(empty)
        os.remove(self.tree_claude)
        with mock.patch.dict(os.environ, {"HOME": empty}):
            absent = self.runs(repo)
        self.assertEqual(present, absent)


class ReviewOne(Fixture):
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r1_b1_departs_from_an_undated_last_line",
             "test_r1_n1_a_named_bare_identifier_shows_what_it_replaces",
             "test_r1_n4_an_identifier_ends_at_its_last_digit",
             "test_r1_n5_an_empty_view_identifier_is_malformed",)

    def undated(self, log, ident):
        with open(log, "a", encoding="utf-8") as handle:
            handle.write('{"event":"prefer","id":"%s","kind":"reword","title":"Reworded",'
                         '"source":"s"}\n' % ident)

    def departs_refused(self, ident, log):
        code, out, err = self.run_cli("prefs", "--departs", ident)
        self.assertEqual((code, out), (2, ""), err)
        # one line of the refusal, under the CLI's own line for a refused verb
        said = [line for line in err.splitlines() if line.strip().startswith("prefs:")]
        self.assertEqual(len(said), 1, err)
        self.assertIn(log, err)
        self.assertIn(ident, err)
        self.assertNotIn("None", err)

    def test_r1_b1_departs_from_an_undated_last_line(self):
        repo = self.made()
        own = os.path.join(repo, "preferences", "log.jsonl")
        self.undated(own, "P1")
        self.departs_refused("P1", "log.jsonl")
        self.draft(12, departing(12, "History in SQLite", in_prose(self)))
        self.ok("accept", "12", "--source", "q")
        self.departs_refused("P1", "log.jsonl")
        self.undated(self.user_log(), "P4")
        self.departs_refused("user:P4", self.tilde(self.user_log()).lstrip("~"))

    def test_r1_n1_a_named_bare_identifier_shows_what_it_replaces(self):
        self.made()
        self.ok(*REPLACING)
        line = "P3 %s (in place of user:P4) (%s)\n%s\n" % (P3_TITLE, OPS, P3_TEXT)
        self.assertEqual(self.ok("prefs", "P3"), line)
        self.assertIn(line, self.ok("prefs"))
        self.assertIn(line, self.ok("prefs", "P3", "user:P4"))

    def test_r1_n4_an_identifier_ends_at_its_last_digit(self):
        repo = self.made()
        for value in ("P1\n", "P1, user:P4\n"):
            self.assertIsNone(adr.PREFERENCES.match(value))
        self.assertIsNone(adr.PREFERENCE_ID.match("P1\n"))
        self.assertIn("is not P<n>", self.refused(repo, "propose", "--title", "T", "--area",
                                                  "Queue", "--drawn-from", "P1\n"))

    def test_r1_n5_an_empty_view_identifier_is_malformed(self):
        repo = self.made()
        for flag in ("--drawn", "--departs"):
            for value in ("", "P01"):
                self.assertIn("%s takes P<n>" % flag, self.refused(repo, "prefs", flag, value))
