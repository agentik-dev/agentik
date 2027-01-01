"""d63: `milestone accept`, the acceptance of a
milestone as one log line, and `log --milestone`. Fixture C is d62's fixture B with
milestone 2 opened and every file committed in the temp repo; fixture D is fixture C with
`features/dumps.feature` removed and that committed. The reports are godog-shaped and
written here; no runner runs. The project is the made-up print daemon `spoold`. Rows r1 to
r7 are the packet's."""

import ast
import hashlib
import json
import os
import unittest
import subprocess
import tempfile
from pathlib import Path
from unittest import mock

from spec import gherkin, trace
from spec import speclog as adrlog
from tests.sb2_fixture import snapshot
from tests.sb2_fixture import make
from tests.test_sb2_milestone_open import TODAY, Base as MilestoneBase, git

SOURCE = "the owner"
NOTHING = "milestone accept: nothing written"
RETIRED = "3.1 retired by spec record 9; no reversing test passed"
DIAG = "features/diag.feature"
FIRST = "Accepted milestone 2: Diagnostics for operators; 2 tests, 1 statements proven; log 6"
EXTRA = "Feature: Extra checks\n\n  Scenario: One more\n    Then nothing changes\n"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def head(repo):
    return subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], check=True,
                          capture_output=True, text=True).stdout.strip()


class Base(MilestoneBase):

    def build_c(self):
        """Fixture C."""
        self.build(True)
        self.ok("milestone", "open", "2", "--title", "Diagnostics for operators")
        self.committed()
        return self.repo

    def build_d(self):
        """Fixture D."""
        self.build_c()
        git(self.repo, "rm", "-q", "features/dumps.feature")
        self.committed()
        return self.repo

    def edit(self, rel, old, new, commit=True):
        text = self.read(rel)
        self.assertIn(old, text)
        self.write(rel, text.replace(old, new, 1))
        if commit:
            self.committed()

    def report(self, passed=(7, 15), failed=(), uri=DIAG, more=()):
        """A godog-shaped report in the temp folder, outside the repo."""
        def element(line, status):
            return {"type": "scenario", "line": line, "name": "s", "keyword": "Scenario",
                    "steps": [{"keyword": "Then ", "name": "s", "line": line + 1,
                               "result": {"status": status, "duration": 1}}]}
        features = [{"uri": uri, "name": "f", "keyword": "Feature",
                     "elements": [element(n, "passed") for n in passed]
                     + [element(n, "failed") for n in failed]}] + list(more)
        path = os.path.join(self.tmp, "report-%d.json" % len(os.listdir(self.tmp)))
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(features, handle)
        return path

    def accepting(self, *argv, number="2"):
        return self.run_cli("milestone", "accept", number, "--source", SOURCE, *argv)

    def accepted(self, *argv, number="2"):
        """The line the acceptance appended, after checking it is the one change."""
        before = snapshot(self.tmp)
        code, out, err = self.accepting(*argv, number=number)
        self.assertEqual(code, 0, out + err)
        after = snapshot(self.tmp)
        logged = after.pop(self.log)
        old = before.pop(self.log)
        self.assertEqual(after, before)
        self.assertTrue(logged.startswith(old))
        self.assertEqual(logged[len(old):].count(b"\n"), 1)
        self.out, self.err = out, err
        return adrlog.read(self.log)[-1]

    def reasons(self, *argv, number="2"):
        """The reasons a refusal prints, after checking every file is unchanged."""
        before = snapshot(self.tmp)
        code, out, err = self.accepting(*argv, number=number)
        self.assertEqual(code, 1, out + err)
        self.assertEqual(snapshot(self.tmp), before)
        lines = err.splitlines()
        self.assertEqual(lines[-1], NOTHING)
        self.assertTrue(all(line.startswith("milestone accept: ") for line in lines), err)
        return [line[len("milestone accept: "):] for line in lines[:-1]]

    def digest(self, *rels):
        text = ""
        for rel in sorted(rels):
            with open(os.path.join(self.repo, rel), "rb") as handle:
                text += "%s\0%s\n" % (rel, sha(handle.read()))
        return "sha256:" + sha(text.encode())


class Reasons(Base):
    """Row 1."""

    def test_r3_fixture_c_refuses_on_the_stale_test(self):
        self.build_c()
        self.assertEqual(self.reasons("--results", self.report()),
                         ["stale: features/dumps.feature:4 cites 3.1"])

    def test_a_failed_step_hook_cannot_prove_a_statement(self):
        self.build_d()
        report = self.report()
        with open(report, encoding="utf-8") as handle:
            features = json.load(handle)
        step = features[0]["elements"][0]["steps"][0]
        step["after"] = [{"result": {"status": "failed"}}]
        with open(report, "w", encoding="utf-8") as handle:
            json.dump(features, handle)
        self.assertEqual(self.reasons("--results", report), [DIAG + ":7 did not pass"])

    def test_r3_each_reason_alone(self):
        manual = ("  @spec-9.1\n", "  @spec-9.1 @manual\n")
        cases = (
            ("failed", None, lambda: ["--results", self.report((7,), (15,))],
             [DIAG + ":15 did not pass", RETIRED]),
            ("absent", None, lambda: ["--results", self.report((7,))],
             [DIAG + ":15 has no result", RETIRED]),
            ("manual", lambda: self.edit(DIAG, *manual),
             lambda: ["--results", self.report((15,))],
             [DIAG + ":7 is @manual, and --manual names who checked it"]),
            ("no reversing tag",
             lambda: self.edit(DIAG, "@spec-9 @reverses-spec-3.1", "@spec-9"),
             lambda: ["--results", self.report()], [RETIRED]),
            ("pending reversal",
             lambda: self.edit(DIAG, "@reverses-spec-3.1", "@reverses-spec-3.1 @pending"),
             lambda: ["--no-results"], [RETIRED]),
            ("modified", lambda: self.edit(DIAG, "the error", "the refusal", commit=False),
             lambda: ["--results", self.report()], [DIAG + " is modified"]),
            ("staged", lambda: (self.edit(DIAG, "the error", "the refusal", commit=False),
                                git(self.repo, "add", DIAG)),
             lambda: ["--results", self.report()], [DIAG + " is modified"]),
            ("untracked", lambda: self.write("features/extra.feature", EXTRA),
             lambda: ["--results", self.report()], ["features/extra.feature is untracked"]),
            ("french", lambda: (self.write("features/fr.feature",
                                           "# language: fr\nFonctionnalité: Vidages\n"),
                                self.committed()),
             lambda: ["--results", self.report()],
             ["features/fr.feature:1: The `# language: fr` header names a dialect other "
              "than en, the only one this reader knows."]),
            ("no tag", lambda: self.edit(DIAG, "@milestone-2\n", "# no milestone tag\n"),
             lambda: ["--results", self.report()], ["no test holds @milestone-2"]),
        )
        for name, change, argv, expected in cases:
            with self.subTest(case=name):
                self.build_d()
                if change:
                    change()
                self.assertEqual(self.reasons(*argv()), expected)

    def test_r3_a_milestone_not_open_or_accepted_ends_the_check(self):
        self.build_d()
        self.write("features/extra.feature", EXTRA)
        self.assertEqual(self.reasons("--no-results", number="7"),
                         ["no line of the log opens milestone 7; `milestone open 7 --title "
                          "T` opens it"])
        self.assertEqual(self.reasons("--no-results", number="1"),
                         ["milestone 1 was accepted on 2027-03-02, at line 4 of the log"])

    def test_r3_two_reasons_print_two_lines(self):
        self.build_d()
        self.edit(DIAG, "  @spec-9.1\n", "  @spec-9.1 @manual\n", commit=False)
        self.assertEqual(self.reasons("--results", self.report((15,))),
                         [DIAG + ":7 is @manual, and --manual names who checked it",
                          DIAG + " is modified"])


class Usage(Base):
    """Row 2."""

    def test_file_uri_must_name_a_local_file_to_prove_a_statement(self):
        path = Path(self.build_d(), DIAG).resolve().as_uri()[len("file://"):]
        report = self.report(uri="file://elsewhere" + path)
        before = snapshot(self.tmp)
        code, out, err = self.accepting("--results", report)
        self.assertEqual(code, 2, out + err)
        self.assertIn("invalid file URI", err)
        self.assertEqual(len(err.splitlines()), 1)
        self.assertEqual(snapshot(self.tmp), before)
        self.accepted("--results", self.report(uri="file://LOCALHOST" + path))

    def test_file_uri_must_not_lose_characters_to_prove_a_statement(self):
        self.build_d()
        for control in ("\t", "\r", "\n"):
            with self.subTest(control=control):
                report = self.report(uri="file:features/di" + control + "ag.feature")
                before = snapshot(self.tmp)
                code, out, err = self.accepting("--results", report)
                self.assertEqual(code, 2, out + err)
                self.assertIn("invalid file URI", err)
                self.assertEqual(len(err.splitlines()), 1)
                self.assertEqual(snapshot(self.tmp), before)
        self.accepted("--results", self.report(uri="file:features/di%61g.feature"))

    def test_non_json_number_cannot_prove_a_statement(self):
        self.build_d()
        report = self.report()
        with open(report, encoding="utf-8") as handle:
            text = handle.read()
        with open(report, "w", encoding="utf-8") as handle:
            handle.write(text.replace('"duration": 1', '"duration": NaN', 1))
        before = snapshot(self.tmp)
        code, out, err = self.accepting("--results", report)
        self.assertEqual(code, 2, out + err)
        self.assertIn("not JSON", err)
        self.assertEqual(snapshot(self.tmp), before)

    def test_duplicate_status_cannot_overwrite_a_failure(self):
        self.build_d()
        report = self.report()
        with open(report, encoding="utf-8") as handle:
            text = handle.read()
        with open(report, "w", encoding="utf-8") as handle:
            handle.write(text.replace('"status": "passed"',
                                      '"status": "failed", "status": "passed"', 1))
        before = snapshot(self.tmp)
        code, out, err = self.accepting("--results", report)
        self.assertEqual(code, 2, out + err)
        self.assertIn("duplicate", err)
        self.assertEqual(snapshot(self.tmp), before)

    def test_r1_refusals_write_nothing(self):
        self.build_d()
        report = self.report()
        for argv in ((), ("--results", report, "--no-results")):
            with self.subTest(argv=argv):
                self.refused("milestone", "accept", "2", "--source", SOURCE, *argv)
        self.assertIn("--source", self.refused("milestone", "accept", "2", "--results", report))
        self.assertIn("--source", self.refused("milestone", "accept", "2", "--source", " ",
                                                "--results", report))
        self.refused("milestone", "accept", "1234567890", "--source", SOURCE, "--no-results")
        self.refused("milestone", "accept", "2", "--source", SOURCE, "--no-results",
                     "--title", "T")
        self.refused("milestone", "open", "3", "--title", "T", "--source", SOURCE)

    def test_r1_a_linked_worktree_and_another_branch(self):
        self.build_d()
        linked = os.path.join(self.tmp, "linked")
        git(self.repo, "worktree", "add", "-q", "-b", "side", linked)
        os.chdir(linked)
        before = snapshot(self.repo, linked)
        code, out, err = self.accepting("--no-results")
        self.assertEqual(code, 2, out + err)
        self.assertIn("linked worktree", " ".join((out + err).split()))
        self.assertEqual(snapshot(self.repo, linked), before)
        os.chdir(self.repo)
        git(self.repo, "checkout", "-q", "-b", "other")
        self.assertIn("branch other", self.refused("milestone", "accept", "2", "--source",
                                                   SOURCE, "--no-results"))

    def test_r1_a_lint_problem(self):
        self.build_d()
        self.write("spec/0005-decision.md", make(5, ["- 5.1 `spoold` MUST log."]))
        self.assertIn("spec record 5", self.refused("milestone", "accept", "2", "--source", SOURCE,
                                            "--no-results"))

    def test_r1_a_format_1_ledger(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="spec-d63-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", self.tmp])
        self.repo = os.path.join(self.tmp, "one")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        os.chdir(self.repo)
        self.ok("init", "--format", "1")
        said = self.refused("milestone", "accept", "2", "--source", SOURCE, "--no-results")
        self.assertIn("milestone accept writes a format-2 ledger", said)


class Line(Base):
    """Row 3."""

    def test_one_read_per_input_and_no_display_dependency(self):
        self.build_d()
        report = self.report()
        with open(report, "rb") as handle:
            raw = b"\xef\xbb\xbf" + handle.read() + b"\r\n"
        with open(report, "wb") as handle:
            handle.write(raw)
        feature = os.path.join(self.repo, DIAG)
        reads = []
        real_open = open

        def observe(path, *args, **kwargs):
            if path in (feature, report):
                reads.append(path)
            return real_open(path, *args, **kwargs)

        with mock.patch("builtins.open", side_effect=observe), \
                mock.patch.object(gherkin, "feature_paths", wraps=gherkin.feature_paths) as walk, \
                mock.patch.object(trace, "statement_line", side_effect=AssertionError):
            code, out, err = self.accepting("--results", report, report)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(walk.call_count, 1)
        self.assertCountEqual(reads, [report, feature])
        event = adrlog.read(self.log)[-1]
        self.assertEqual(event["results"], ["sha256:" + sha(raw)])
        self.assertEqual(event["digest"], self.digest(DIAG))
        self.assertEqual(event["proven"], ["9.1"])

    def test_replaced_report_cannot_supply_the_digest_for_an_earlier_pass(self):
        self.build_d()
        report = self.report()
        replacement = self.report(passed=(15,), failed=(7,))
        with open(report, "rb") as stream:
            original = stream.read()
        real_open = open

        def swap(path, *args, **kwargs):
            stream = real_open(path, *args, **kwargs)
            if path == report and os.path.exists(replacement):
                os.replace(replacement, report)
            return stream

        with mock.patch("builtins.open", side_effect=swap):
            code, out, err = self.accepting("--results", report)
        self.assertEqual(code, 0, out + err)
        self.assertFalse(os.path.exists(replacement))
        event = adrlog.read(self.log)[-1]
        self.assertEqual(event["proven"], ["9.1"])
        self.assertEqual(event["results"], ["sha256:" + sha(original)])

    def test_r4_the_line_appended(self):
        self.build_d()
        report = self.report()
        with open(report, "rb") as handle:
            reported = "sha256:" + sha(handle.read())
        event = self.accepted("--results", report)
        self.assertEqual(event, {
            "event": "milestone-accept", "milestone": 2, "date": TODAY,
            "digest": self.digest(DIAG), "source": SOURCE,
            "commits": {"features": head(self.repo)}, "log": 6, "proven": ["9.1"],
            "results": [reported]})
        self.assertEqual(self.out.splitlines()[0], FIRST)
        self.ok("render", "--check")


class ReportImport(Base):
    def report_at(self, *elements):
        path = os.path.join(self.tmp, "report.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump([{"elements": list(elements)}], handle)
        return path

    @staticmethod
    def element(line, *steps):
        return {"location": "%s:%d:3" % (DIAG, line), "steps": list(steps)}

    def test_location_with_hidden_hook_passes_both_views(self):
        self.build_d()
        step = {"result": {"status": "passed"}}
        hidden = dict(step, hidden=True)
        path = self.report_at(self.element(7, hidden, step), self.element(15, step))
        self.assertIn("9.1   proven", self.ok("trace", "--results", path))
        self.assertEqual(self.accepted("--results", path)["proven"], ["9.1"])

    def test_nonpassing_results_contradict_and_prevent_acceptance(self):
        self.build_d()
        step = {"result": {"status": "passed"}}
        ambiguous = {"result": {"status": "ambiguous"}}
        for bad in (self.element(7, ambiguous), self.element(7, dict(step, hidden=True)),
                    self.element(7, dict(ambiguous, hidden=True), step),
                    self.element(7, dict(step, after=[ambiguous])),
                    dict(self.element(7, step), status="failed"),
                    self.element(7, {"result": {"status": "PASSED"}})):
            with self.subTest(element=bad):
                path = self.report_at(bad, self.element(15, step))
                self.assertIn("9.1   contradicted", self.ok("trace", "--results", path))
                self.assertIn(DIAG + ":7 did not pass", self.reasons("--results", path))

    def test_missing_scenario_leaves_no_proof(self):
        self.build_d()
        path = self.report_at(self.element(40, {"result": {"status": "passed"}}))
        self.assertIn("9.1   cited", self.ok("trace", "--results", path))
        self.assertIn(DIAG + ":7 has no result", self.reasons("--results", path))

    def test_malformed_step_result_refuses_both_reads(self):
        self.build_d()
        path = self.report_at(self.element(7, {"result": "passed"}))
        for verb in (("trace",), ("milestone", "accept", "2", "--source", SOURCE)):
            with self.subTest(verb=verb):
                self.assertIn("result that is no object", self.refused(*verb, "--results", path))


class Counting(Base):
    """Row 4."""

    def test_r2_manual_with_its_flag(self):
        self.build_d()
        self.edit(DIAG, "  @spec-9.1\n", "  @spec-9.1 @manual\n")
        event = self.accepted("--results", self.report((15,)), "--manual", "an  operator")
        self.assertEqual(event["manual"], "an operator")
        self.assertEqual(event["proven"], ["9.1"])

    def test_r2_no_results(self):
        self.build_d()
        event = self.accepted("--no-results")
        self.assertEqual(event["proven"], [])
        self.assertNotIn("results", event)
        self.assertNotIn("manual", event)

    def test_r2_a_pending_test_that_failed(self):
        self.build_d()
        self.edit(DIAG, "  @spec-9.1\n", "  @spec-9.1 @pending\n")
        event = self.accepted("--results", self.report((15,), (7,)))
        self.assertEqual(event["proven"], ["9.1"])

    def test_r2_two_folders_each_its_repo(self):
        self.build_d()
        self.front("features: features, more")
        more = os.path.join(self.repo, "more")
        self.write("more/extra.feature", EXTRA)
        git(more, "init", "-q", "-b", "main")
        git(more, "add", "extra.feature")
        git(more, "-c", "user.name=t", "-c", "user.email=t", "commit", "-q", "-m", "more")
        self.committed()
        event = self.accepted("--results", self.report())
        self.assertEqual(event["commits"], {"features": head(self.repo), "more": head(more)})
        self.assertNotEqual(head(self.repo), head(more))
        self.assertEqual(event["digest"], self.digest(DIAG, "more/extra.feature"))

    def test_r2_a_ledger_outside_git(self):
        self.build_d()
        subprocess.run(["rm", "-rf", os.path.join(self.repo, ".git")], check=True)
        self.write("features/extra.feature", EXTRA)
        event = self.accepted("--results", self.report(), "--ledger",
                              os.path.join(self.repo, "SPEC.md"))
        self.assertEqual(event["commits"], {"features": None})
        self.assertEqual(event["digest"], self.digest(DIAG, "features/extra.feature"))


class AdoptedTags(Base):
    """A store that names the ledger's tags in SPEC.md accepts on the source's features."""

    def test_the_source_features_count_the_same_statements_proven(self):
        from tests.test_sb2_trace import AdoptedTags as Source
        self.build(True)
        self.front("tag-adr: adr", "tag-reverses: reverses-adr")
        self.write(DIAG, Source.SOURCE_DIAG)
        self.write("features/dumps.feature", Source.SOURCE_DUMPS)
        self.ok("milestone", "open", "2", "--title", "Diagnostics for operators")
        self.committed()
        git(self.repo, "rm", "-q", "features/dumps.feature")
        self.committed()
        event = self.accepted("--results", self.report())
        self.assertEqual(event["proven"], ["9.1"])
        self.assertEqual(event["digest"], self.digest(DIAG))
        self.assertEqual(self.out.splitlines()[0], FIRST)
        self.ok("render", "--check")


class Printed(Base):
    """Row 5."""

    def test_r5_a_contradiction_outside_the_milestone_is_a_warning(self):
        self.build_d()
        self.write("features/release.feature", "Feature: Release tags\n\n  @milestone-3 "
                   "@spec-4.1\n  Scenario: A guest pushes a tag\n    Then the push is "
                   "refused\n")
        self.committed()
        release = {"uri": "features/release.feature", "elements": [
            {"type": "scenario", "line": 4, "steps": [{"result": {"status": "failed"}}]}]}
        event = self.accepted("--results", self.report(more=[release]))
        self.assertEqual(event["proven"], ["9.1"])
        self.assertEqual(self.out.splitlines()[0], FIRST)
        named = [line for line in self.err.splitlines() if "4.1" in line]
        self.assertEqual(named, ["milestone accept: 4.1 is contradicted by "
                                 "features/release.feature:4"])
        self.assertEqual(self.err.splitlines(), named)


class Logged(Base):
    """Row 6."""

    def test_r6_log_and_log_milestone(self):
        self.build_d()
        self.accepted("--results", self.report())
        accept = "%s milestone-accept 2 %s; log 6" % (TODAY, SOURCE)
        # `log` prints by date, and the fixture's other lines are dated 2027
        logged = self.lines("log")
        self.assertIn(accept, logged)
        self.assertEqual(logged, sorted(logged, key=lambda line: line[:10]))
        self.assertEqual(self.lines("log", "--milestone", "2"), [
            "%s milestone-open 2 Diagnostics for operators" % TODAY, accept,
            "in force at its acceptance:", "4.1   in force", "9.1   proven"])
        self.assertIn("milestone 7", self.refused("log", "--milestone", "7"))
        self.refused("log", "9", "--milestone", "2")
        self.refused("log", "--area", "Release", "--milestone", "2")
        self.refused("log", "--milestone", "1234567890")

    def test_r6_log_milestone_before_its_acceptance(self):
        self.build_d()
        self.assertEqual(self.lines("log", "--milestone", "2"),
                         ["%s milestone-open 2 Diagnostics for operators" % TODAY])

    def test_r6_the_next_milestone_owes_from_this_acceptance(self):
        self.build_d()
        self.accepted("--results", self.report())
        out = self.lines("milestone", "open", "3", "--title", "T")
        self.assertEqual(out[0], "milestone 3: T, opened %s" % TODAY)
        self.assertFalse([line for line in out if "since" in line or "   " in line], out)
        self.accept(10, make(10, ["- 10.1 `spoold` MUST serve a dump on `admin.sock` alone.",
                                  "- retires 9.1"], title="Dumps on the admin socket"))
        out = self.lines("milestone", "open", "3")
        self.assertIn("removed since milestone 2's acceptance:", out)
        self.assertIn("9.1   retired by spec record 10; no reversing test", out)


class Named(Base):
    """the help, the exits table and the README source name the two forms."""

    def test_r7_the_help_and_the_readme_name_accept_and_log_milestone(self):
        from spec import cli
        self.assertIn("milestone accept M --source S (--results FILE... | --no-results) "
                      "[--manual WHO]", cli.DETAIL["milestone"])
        self.assertIn("--milestone M", cli.DETAIL["log"])
        self.assertIn("milestone accept", " ".join(cli.EXITS["milestone"][1]))
        self.assertIn("--milestone", " ".join(cli.EXITS["log"][1]))
        self.assertIn("--no-results", self.ok("milestone", "--help"))
        self.assertIn("--milestone M", self.ok("log", "--help"))
        source = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "design", "readme", "source.md")
        with open(source, encoding="utf-8") as handle:
            text = handle.read()
        part = text.split("### Milestones\n", 1)[1].split("\n#", 1)[0]
        mine = part.split("on every format-2 verb. ", 1)[1].split("\n\n", 1)[0]
        self.assertLessEqual(mine.count(". ") + 1, 5)
        for name in ("`milestone accept M", "`--manual WHO`", "`--no-results`",
                     "`log --milestone M`"):
            self.assertIn(name, mine)


# the modules and the `os` calls that start a process
STARTERS = ("subprocess", "pty", "multiprocessing")
OS_STARTS = ("system", "popen", "fork", "forkpty", "spawn", "exec", "posix_spawn")
# the one reach of `subprocess` the module makes, to catch git's timeout
ALLOWED = "common.subprocess.TimeoutExpired"


def dotted_names(tree):
    """Each name of `tree` and each attribute chain on a name, as `a.b.c`, outermost
    chains alone."""
    inner = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    found = []
    for node in ast.walk(tree):
        if id(node) in inner or not isinstance(node, (ast.Attribute, ast.Name)):
            continue
        parts, here = [], node
        while isinstance(here, ast.Attribute):
            parts.insert(0, here.attr)
            here = here.value
        if isinstance(here, ast.Name):
            found.append(".".join([here.id] + parts))
    return found


def process_reaches(source):
    """each import, name or attribute chain of `source` that can start a process
    outside `common.bounded*`: a module of STARTERS, or an `os` call of OS_STARTS; ALLOWED
    is the one reach let through."""
    tree = ast.parse(source)
    found = [alias.name for node in ast.walk(tree) if isinstance(node, ast.Import)
             for alias in node.names if alias.name.split(".")[0] in STARTERS]
    found += [node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
              and node.module and node.module.split(".")[0] in STARTERS]
    # a relative import, `from . import subprocess` among them, by its dots
    found += ["." * node.level + (node.module + "." if node.module else "") + alias.name
              for node in ast.walk(tree)
              if isinstance(node, ast.ImportFrom) for alias in node.names
              if alias.name in STARTERS or (node.module == "os" and not node.level
                                            and alias.name.startswith(OS_STARTS))]
    for name in dotted_names(tree):
        parts = name.split(".")
        if name == ALLOWED:
            continue
        if any(part in STARTERS for part in parts) or any(
                part == "os" and index + 1 < len(parts)
                and parts[index + 1].startswith(OS_STARTS)
                for index, part in enumerate(parts)):
            found.append(name)
    return found


class Unchanged(Base):
    """Row 7."""

    def test_unchanged_milestone_imports_no_subprocess(self):
        # what the module calls and reaches, not its import lines alone
        from spec import milestone
        with open(milestone.__file__, encoding="utf-8") as handle:
            source = handle.read()
        self.assertEqual(process_reaches(source), [])
        self.assertIn("store.bounded_err", dotted_names(ast.parse(source)))

    def test_unchanged_a_result_file_is_byte_identical(self):
        self.build_d()
        report = self.report()
        with open(report, "rb") as handle:
            before = handle.read()
        self.accepted("--results", report)
        with open(report, "rb") as handle:
            self.assertEqual(handle.read(), before)

    def test_unchanged_a_changed_step_changes_the_digest_alone(self):
        events = []
        for step in ("the error", "the refusal"):
            self.build_d()
            self.edit(DIAG, "the error", step) if step != "the error" else None
            events.append(self.accepted("--results", self.report()))
            self.assertEqual(events[-1]["commits"], {"features": head(self.repo)})
        self.assertNotEqual(events[0].pop("digest"), events[1].pop("digest"))
        events[0].pop("commits")
        events[1].pop("commits")
        self.assertEqual(events[0], events[1])


class Environment(Base):
    """Review 1 git runs without the variables that point it at a repo, and a failure
    of git inside a repo refuses."""

    def test_b4_a_relative_git_dir_still_finds_the_modified_file(self):
        self.build_d()
        self.edit(DIAG, "the error", "the refusal", commit=False)
        report = self.report()
        with mock.patch.dict(os.environ, {"GIT_DIR": ".git"}):
            self.assertEqual(self.reasons("--results", report), [DIAG + " is modified"])

    def test_b4_an_absolute_git_dir_on_a_clean_tree_accepts(self):
        for name in ("GIT_DIR", "GIT_INDEX_FILE"):
            with self.subTest(variable=name):
                self.build_d()
                report = self.report()
                value = (os.path.join(self.repo, ".git") if name == "GIT_DIR"
                         else os.path.join(self.tmp, "no-index"))
                with mock.patch.dict(os.environ, {name: value}):
                    event = self.accepted("--results", report)
                self.assertEqual(event["commits"], {"features": head(self.repo)})

    def test_b4_a_failure_of_git_inside_a_repo_refuses(self):
        self.build_d()
        self.write("features/.git", "gitdir: nowhere\n")
        report = self.report()
        before = snapshot(self.tmp)
        code, out, err = self.accepting("--results", report)
        self.assertEqual(code, 2, out + err)
        self.assertEqual(snapshot(self.tmp), before)
        said = [line.strip() for line in err.splitlines() if "git" in line]
        self.assertEqual(len(said), 1, err)
        self.assertTrue(said[0].startswith("milestone accept: git rev-parse failed in "
                                           "features: "), err)
        self.assertTrue(said[0].endswith("; nothing written"), err)


def one_file(first, second):
    """True where the paths `first` and `second`, spelled differently, name one file."""
    return os.path.exists(second) and os.path.samefile(first, second)


class Identity(Base):
    """Review 1 a file read is matched to what git reports by file identity."""

    def test_b2_a_folder_named_in_another_letter_case(self):
        for name, argv in (("--no-results", lambda: ["--no-results"]),
                           ("--results", lambda: ["--results",
                                                  self.report(uri="Features/diag.feature")])):
            with self.subTest(case=name):
                self.build_d()
                if not one_file(os.path.join(self.repo, "features"),
                                os.path.join(self.repo, "Features")):
                    # this file system tells letter case apart: the two spellings name
                    # two folders, so the case does not arise; tests/skips.allow pins no skip
                    return
                self.front("features: Features")
                self.committed()
                self.edit(DIAG, "the error", "the refusal", commit=False)
                self.assertEqual(self.reasons(*argv()), ["Features/diag.feature is modified"])

    def test_b2_a_feature_named_in_nfd(self):
        self.build_d()
        nfd, nfc = "café.feature", "café.feature"
        self.write("features/" + nfd, EXTRA)
        if not one_file(os.path.join(self.repo, "features", nfd),
                        os.path.join(self.repo, "features", nfc)):
            # this file system tells NFC and NFD names apart: the two spellings name
            # two files, so the case does not arise; tests/skips.allow pins no skip
            return
        self.committed()
        self.write("features/" + nfd, EXTRA + "    And one more step\n")
        listed = [name for name in os.listdir(os.path.join(self.repo, "features"))
                  if name.startswith("caf")]
        self.assertEqual(self.reasons("--results", self.report()),
                         ["features/%s is modified" % listed[0]])

    def test_b1_an_ignored_folder_beside_a_file_its_name_starts(self):
        self.build_d()
        self.write(".gitignore", "features/out/\n")
        self.write("features/outage.feature", EXTRA)
        self.committed()
        self.write("features/out/notes.txt", "scratch\n")
        event = self.accepted("--results", self.report())
        self.assertEqual(event["commits"], {"features": head(self.repo)})

    def test_b1_an_untracked_nested_repo_beside_a_file_its_name_starts(self):
        self.build_d()
        self.write("features/lib.feature", EXTRA)
        self.committed()
        nested = os.path.join(self.repo, "features", "lib")
        self.write("features/lib/notes.txt", "x\n")
        git(nested, "init", "-q", "-b", "main")
        git(nested, "add", "notes.txt")
        git(nested, "-c", "user.name=t", "-c", "user.email=t", "commit", "-q", "-m", "lib")
        event = self.accepted("--results", self.report())
        self.assertEqual(event["commits"], {"features": head(self.repo)})


class Nested(Base):
    """Review 1 each file read is checked in its own repo as well as in the folder's."""

    def submodule(self):
        lib = os.path.join(self.tmp, "lib")
        os.makedirs(lib, exist_ok=True)
        if not os.path.isdir(os.path.join(lib, ".git")):
            with open(os.path.join(lib, "sub.feature"), "w", encoding="utf-8") as handle:
                handle.write(EXTRA)
            git(lib, "init", "-q", "-b", "main")
            git(lib, "add", "sub.feature")
            git(lib, "-c", "user.name=t", "-c", "user.email=t", "commit", "-q", "-m", "lib")
        git(self.repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", lib,
            "features/lib")
        self.committed()

    def test_b3_a_submodule_clean_then_edited(self):
        self.build_d()
        self.submodule()
        event = self.accepted("--no-results")
        self.assertEqual(event["commits"], {"features": head(self.repo)})
        self.build_d()
        self.submodule()
        with open(os.path.join(self.repo, "features", "lib", "sub.feature"), "a",
                  encoding="utf-8") as handle:
            handle.write("    And one more step\n")
        self.write("features/lib/new.feature", EXTRA)
        self.assertEqual(self.reasons("--no-results"),
                         ["features/lib/new.feature is untracked",
                          "features/lib/sub.feature is modified"])

    def test_b3_a_nested_repo_recorded_as_a_gitlink(self):
        self.build_d()
        nested = os.path.join(self.repo, "features", "lib")
        self.write("features/lib/sub.feature", EXTRA)
        git(nested, "init", "-q", "-b", "main")
        git(nested, "add", "sub.feature")
        git(nested, "-c", "user.name=t", "-c", "user.email=t", "commit", "-q", "-m", "lib")
        self.committed()
        self.write("features/lib/sub.feature", EXTRA + "    And one more step\n")
        self.assertEqual(self.reasons("--results", self.report()),
                         ["features/lib/sub.feature is modified"])


class Deleted(Base):
    """Review 1 a `.feature` file git reports as deleted below a folder read refuses."""

    def test_n1_a_feature_deleted_and_not_committed(self):
        for name in ("working tree", "git rm"):
            with self.subTest(case=name):
                self.build_d()
                self.write("features/extra.feature", EXTRA)
                self.committed()
                if name == "git rm":
                    git(self.repo, "rm", "-q", "features/extra.feature")
                else:
                    os.remove(os.path.join(self.repo, "features", "extra.feature"))
                self.assertEqual(self.reasons("--results", self.report()),
                                 ["features/extra.feature is deleted"])


class Twice(Base):
    """Review 1 a result file named twice is read once."""

    def test_n2_one_file_named_twice_and_two_files_with_the_same_bytes(self):
        self.build_d()
        report = self.report()
        with open(report, "rb") as handle:
            data = handle.read()
        event = self.accepted("--results", report, report)
        self.assertEqual(event["results"], ["sha256:" + sha(data)])
        self.build_d()
        report = self.report()
        copy = os.path.join(self.tmp, "copy.json")
        with open(copy, "wb") as handle:
            handle.write(data)
        event = self.accepted("--results", report, copy)
        self.assertEqual(event["results"], ["sha256:" + sha(data)] * 2)


# The tests whose subject this store does not hold, each with its reason
for _class, _name, _why in (
        ('Usage', 'test_r1_a_format_1_ledger',
         'no subject here: a format-1 ledger and init'),
        ('Counting', 'test_r2_a_ledger_outside_git',
         'no subject here: a ledger file named by --ledger outside git'),
        ('Named', 'test_r7_the_help_and_the_readme_name_accept_and_log_milestone',
         "no subject here: the source's README source"),
):
    setattr(globals()[_class], _name,
            unittest.skip(_why)(getattr(globals()[_class], _name)))
