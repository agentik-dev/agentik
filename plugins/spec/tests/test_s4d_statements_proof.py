"""Packet s4d-status, item 1: `agentik spec statements --json [--all] --proof
[--results FILE]...`. Each statement in force gains `proof`, its word as `trace` prints it given
the same result files, whether its record expects a proof, and its citing tests; the object
gains `results`. With no `--proof` the output is as it was. The fixture is the proof's (ADRs 3,
4 and 9, the diag, dumps, notes and tags features), each case in a temp git checkout with a
temp home and the user's git configuration switched off.
"""

import json
import os
import re

from tests.test_s4a_allocation_check import Check
from tests.test_sb2_cucumber_results import Fixture, PASSED, godog, step
from tests.test_sb2_trace import ADR3, ADR4, ADR5, ADR9, DIAG

LINE = re.compile(r"^([0-9]+\.[0-9]+)   (uncited|pending|cited|contradicted|proven)\b")
LATER = "Feature: Later\n\n  @pending %s\n  Scenario: Not built yet\n    Then nothing\n"
FAILING = [{"uri": "features/later.feature", "elements": [
    {"line": 4, "steps": [step("Then ", "nothing", 5, {"status": "failed"})]}]}]
DUMPS_ONLY = [{"uri": "features/dumps.feature", "elements": [
    {"line": 4, "steps": [step("Then ", "it reads the dump", 6, PASSED)]}]}]


def entry(ident, text, record, area, rewords=(), replaces=()):
    return {"repo": "spoold", "id": ident, "text": text, "record": record, "area": area,
            "adr": None, "rewords": list(rewords), "replaces": list(replaces)}


class Proof(Fixture):

    def fixture(self, *args, **kwargs):
        kwargs.setdefault("adrs", ((3, ADR3), (4, ADR4), (5, ADR5), (9, ADR9)))
        Fixture.fixture(self, *args, **kwargs)

    def listed(self, *form):
        out = self.ok("statements", "--json", *form)
        self.assertTrue(out.endswith("}\n") and out.count("\n") == 1, out)
        return json.loads(out)

    def traced(self, *form):
        """{id: word} of `trace`'s lines."""
        words = {}
        for line in self.ok("trace", *form).splitlines():
            found = LINE.match(line)
            if found:
                words[found.group(1)] = found.group(2)
        return words

    def same_words(self, *results):
        form = [w for r in results for w in ("--results", r)]
        obj = self.listed("--all", "--proof", *form)
        words = dict((s["id"], s["proof"]["state"]) for s in obj["statements"])
        trace_form = ["--results"] + list(results) if results else []
        self.assertEqual(words, self.traced(*trace_form))
        self.assertEqual(obj["results"], len(results))
        return words, obj


class Line1(Proof):
    """Packet line 1, for each of the five words."""

    def test_proven_uncited_and_expected(self):
        self.fixture()
        words, obj = self.same_words(self.report("r.json", godog()))
        self.assertEqual(words, {"4.1": "proven", "5.1": "uncited", "9.1": "proven"})
        proof = dict((s["id"], s["proof"]) for s in obj["statements"])
        self.assertEqual(proof["9.1"], {"state": "proven", "expected": True, "tests": [
            {"path": "features/diag.feature", "line": 7, "failed": False},
            {"path": "features/diag.feature", "line": 15, "failed": False}]})
        self.assertEqual(proof["5.1"], {"state": "uncited", "expected": True, "tests": []})
        self.assertEqual(list(obj), ["schema", "ok", "tool", "repo", "statements", "removed",
                                     "results"])
        self.assertEqual(list(obj["statements"][0])[-1], "proof")
        self.assertNotIn("proof", obj["removed"][0])

    def test_contradicted_marks_the_failed_test(self):
        self.fixture()
        words, obj = self.same_words(self.report("r.json", godog({15: "failed"})))
        self.assertEqual(words["9.1"], "contradicted")
        proof = dict((s["id"], s["proof"]) for s in obj["statements"])
        self.assertEqual(proof["9.1"]["tests"], [
            {"path": "features/diag.feature", "line": 7, "failed": False},
            {"path": "features/diag.feature", "line": 15, "failed": True}])

    def test_cited_with_no_file_and_with_a_file_that_runs_none_of_its_tests(self):
        self.fixture()
        words, obj = self.same_words()
        self.assertEqual(words, {"4.1": "cited", "5.1": "uncited", "9.1": "cited"})
        self.assertEqual(obj["results"], 0)
        words, _ = self.same_words(self.report("r.json", DUMPS_ONLY))
        self.assertEqual(words["9.1"], "cited")

    def test_pending(self):
        self.fixture(features=False)
        self.write("features/diag.feature", DIAG)
        self.write("features/later.feature", LATER % "@spec-4.1")
        words, _ = self.same_words(self.report("r.json", FAILING))
        self.assertEqual(words["4.1"], "pending")


class Expected(Proof):
    def test_a_record_with_proof_none_expects_none_cited_or_not(self):
        self.fixture()
        obj = self.listed("--proof")
        proof = dict((s["id"], s["proof"]) for s in obj["statements"])
        self.assertEqual((proof["4.1"]["state"], proof["4.1"]["expected"]), ("cited", False))
        self.write("features/notes.feature", "Feature: Notes\n")
        self.write("features/tags.feature", "Feature: Tags\n")
        proof = dict((s["id"], s["proof"]) for s in self.listed("--proof")["statements"])
        self.assertEqual(proof["4.1"], {"state": "uncited", "expected": False, "tests": []})


class Results(Proof):
    def test_results_given_twice(self):
        self.fixture()
        one = self.report("one.json", godog())
        two = self.report("two.json", [{"uri": "features/diag.feature", "elements": [
            {"line": 15, "steps": [step("Then ", "it exits 2", 17, {"status": "failed"})]}]}])
        words, obj = self.same_words(one, two)
        self.assertEqual((words["9.1"], obj["results"]), ("contradicted", 2))

    def test_results_alone_is_usage(self):
        self.fixture()
        given = self.report("r.json", godog())
        for form in (("--results", given), ("--all", "--results", given)):
            with self.subTest(form=form):
                said = self.refused("statements", "--json", *form)
                self.assertIn("statements: --results reads with --proof", said)

    def test_a_file_trace_refuses_is_refused_in_the_same_words(self):
        self.fixture()
        for name, value in (("bad.json", b"not json"), ("top.json", {"uri": 1}),
                            ("absent.json", None)):
            with self.subTest(name=name):
                given = self.report(name, value) if value is not None \
                    else os.path.join("..", "runs", name)
                code, out, err = self.run_cli("trace", "--results", given)
                self.assertEqual((code, out), (2, ""))
                self.assertTrue(err.startswith("trace: "), err)
                self.refused("statements", "--json", "--proof", "--results", given)
                code, out, err2 = self.run_cli("statements", "--json", "--proof",
                                               "--results", given)
                self.assertEqual(err2, "statements: " + err[len("trace: "):])
                obj = json.loads(out)
                self.assertEqual((obj["ok"], obj["error"]["message"]), (False, err2[:-1]))

    def test_notes_go_to_stderr_and_stdout_is_one_object(self):
        self.fixture()
        given = self.report("r.json", godog() + [
            {"uri": "features/absent.feature", "elements": [{"line": 3}]}])
        code, out, err = self.run_cli("statements", "--json", "--proof", "--results", given)
        self.assertEqual(code, 0)
        self.assertEqual(err, "statements: ../runs/r.json: features/absent.feature names no "
                              "feature file read\n")
        self.assertEqual(json.loads(out)["results"], 1)


class NoProof(Proof):
    """With no `--proof`, the bytes of the pin, with and without `--all`."""

    S41 = "Only the owner MAY push a release tag of `spoold`."
    S51 = "`spoold` MUST keep at most `max_jobs` jobs queued."

    def test_the_pin_bytes(self):
        self.fixture()
        live = [entry("4.1", self.S41, 4, "Release"), entry("5.1", self.S51, 5, "Queue"),
                entry("9.1", "`spoold` MUST serve `Diag.Dump` only on the Unix socket "
                      "`admin.sock`, to a peer whose UID is in `admin_uids`, and refuse any "
                      "other peer with `not_admin`.", 9, "Transport")]
        head = {"schema": "agentik.spec.statements/1", "ok": True, "tool": "spec",
                "repo": "spoold", "statements": live}
        self.assertEqual(self.ok("statements", "--json"),
                         json.dumps(head, ensure_ascii=True) + "\n")
        removed = [
            {"repo": "spoold", "id": "3.1", "text": "`spoold` MUST serve `Diag.Dump` on TCP "
             "port `7070`.", "record": 3, "area": "Transport", "adr": None,
             "by": {"record": 9, "kind": "retires", "statement": None}},
            {"repo": "spoold", "id": "3.2", "text": "`spoold` SHOULD log each dump to "
             "`dumps.log`.", "record": 3, "area": "Transport", "adr": None,
             "by": {"record": 9, "kind": "unbuilt", "statement": None}}]
        head["removed"] = removed
        self.assertEqual(self.ok("statements", "--json", "--all"),
                         json.dumps(head, ensure_ascii=True) + "\n")


class AllocationReadsTheProof(Check):
    def test_a_list_with_proof_reads_as_one_without(self):
        from tests.test_s4a_allocation_write import desk
        from tests.test_s4a_allocation_due import SENTENCES_AND_QUALITIES
        self.take(desk(1))
        plain = self.stmts("counter", ["1.1", "2.1"])
        with open(plain, encoding="utf-8") as fh:
            obj = json.load(fh)
        for s in obj["statements"]:
            s["proof"] = {"state": "proven", "expected": True,
                          "tests": [{"path": "features/a.feature", "line": 3, "failed": False}]}
        obj["results"] = 1
        proved = self.write(os.path.join(self.tmp, "proved.json"), json.dumps(obj))
        self.ok("desk", *[x for x in SENTENCES_AND_QUALITIES if x not in ("Q2", "R1.1")],
                "--to", "counter/1.1")
        for form in ((), ("--json",)):
            with self.subTest(form=form):
                self.assertEqual(self.checked(1, "desk", "--statements", proved, *form),
                                 self.checked(1, "desk", "--statements", plain, *form))
