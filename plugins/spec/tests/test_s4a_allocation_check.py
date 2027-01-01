"""Packet s4a-allocation, the check: `agentik spec allocation --check [<key>]
[--statements FILE]... [--json]`. It reads only: each run leaves the temp folder's listing and
bytes as they were.

Every run of the verb is a child process in a temp home, inside a git checkout the test makes
under its temp folder, with the user's git configuration switched off.
"""

import json
import os
import subprocess

from tests.test_s2_intake import LAUNCHER
from tests.test_s4a_allocation_due import SENTENCES_AND_QUALITIES
from tests.test_s4a_allocation_write import Desk, desk
from tests._timing import scaled

SCHEMA = "agentik.spec.allocation/1"
RECORD_P1 = (b'{"against":["R1.3"],"date":"2026-12-01","format":"agentik.spec-proposal/1",'
             b'"from":"conversion","id":"P1","key":"desk","kind":"question",'
             b'"proposed":null,"reason":"Two readings.","revision":1}\n')
ALL_BUT_HELD = [x for x in SENTENCES_AND_QUALITIES if x != "Q2"]


def closing(key, revision, allocated=0, choices=0, deferred=0, proposal=0, held=0, owed=0):
    return ("allocation: %s revision %d: %d allocated, %d by choices alone, %d deferred, "
            "%d to a proposal, %d held, %d owed\n" % (key, revision, allocated, choices,
                                                      deferred, proposal, held, owed))


class Check(Desk):
    def stmts(self, repo, live, removed=None, name=None):
        """A `statements --json` list of `repo` in the temp folder: its path."""
        obj = {"schema": "agentik.spec.statements/1", "ok": True, "tool": "spec", "repo": repo,
               "statements": [{"repo": repo, "id": i, "text": "The desk MUST hold.",
                               "record": int(i.split(".")[0]), "area": "Desk", "adr": None,
                               "rewords": [], "replaces": []} for i in live]}
        if removed is not None:
            obj["removed"] = [{"repo": repo, "id": i, "text": "The desk MUST hold.",
                               "record": int(i.split(".")[0]), "area": "Desk", "adr": None,
                               "by": by} for i, by in removed.items()]
        return self.write(os.path.join(self.tmp, name or "statements-%s.json" % repo),
                          json.dumps(obj))

    def checked(self, code, *argv):
        """A run of the check: its exit, nothing written, nothing on stderr; its stdout."""
        before = self.snapshot()
        p = self.run_tool("allocation", "--check", *argv)
        self.assertEqual((p.returncode, p.stderr), (code, b""), p.stdout)
        self.assertEqual(self.snapshot(), before)
        return p.stdout.decode("utf-8")

    def usage(self, *argv, said):
        before = self.snapshot()
        p = self.run_tool("allocation", "--check", *argv)
        self.assertEqual((p.returncode, p.stdout), (2, b""), p.stderr)
        self.assertEqual(p.stderr.decode("utf-8").count("\n"), 1, p.stderr)
        self.assertIn(said, p.stderr.decode("utf-8"))
        self.assertTrue(p.stderr.startswith(b"allocation: "), p.stderr)
        self.assertEqual(self.snapshot(), before)
        p = self.run_tool("allocation", "--check", "--json", *argv)
        obj = json.loads(p.stdout)
        self.assertEqual((p.returncode, obj["schema"], obj["ok"]), (2, SCHEMA, False))

    def all_to(self, value, ids=ALL_BUT_HELD):
        self.ok("desk", *(list(ids) + ["--to", value]))


class Row3OwedAndTheClosingLine(Check):
    def test_every_id_accounted_for_exits_0_with_the_counts_and_one_owed_exits_1(self):
        self.take(desk(1))
        a = self.stmts("counter", ["1.1", "2.1"])
        self.all_to("counter/1.1", ALL_BUT_HELD[1:])
        out = self.checked(1, "desk", "--statements", a)
        self.assertEqual(out, "allocation: desk: R1.1: owed since revision 1\n"
                              "unallocated: counter/2: counter/2.1\n"
                         + closing("desk", 1, allocated=25, held=1, owed=1))
        self.ok("desk", "R1.1", "--to", "counter/2.1")
        self.assertEqual(self.checked(0, "desk", "--statements", a),
                         closing("desk", 1, allocated=26, held=1))
        self.assertEqual(self.checked(0, "--statements", a), closing("desk", 1, allocated=26,
                                                                     held=1))


class Row4AReworkedRequirement(Check):
    def test_owed_until_a_line_at_2_names_the_same_statements_and_held_is_not_owed(self):
        self.take(desk(1))
        a = self.stmts("counter", ["1.1"])
        self.all_to("counter/1.1")
        self.assertEqual(self.checked(0, "desk", "--statements", a),
                         closing("desk", 1, allocated=26, held=1))
        self.take(desk(2))
        out = self.checked(1, "desk", "--statements", a)
        self.assertEqual(out, "allocation: desk: R1.4: owed since revision 2\n"
                              "allocation: desk: R5.2: owed since revision 2\n"
                              "allocation: desk: Q2: owed since revision 2\n"
                         + closing("desk", 2, allocated=24, owed=3))
        self.ok("desk", "R1.4", "R5.2", "Q2", "--to", "counter/1.1")
        before = self.snapshot()
        self.assertEqual(self.checked(0, "desk", "--statements", a),
                         closing("desk", 2, allocated=27))
        self.assertEqual(self.snapshot(), before)


class Row5AStatementThatLeftItsList(Check):
    def setUp(self):
        Check.setUp(self)
        self.take(desk(1))
        self.all_to("counter/2.2")
        self.ok("desk", "R1.1", "--to", "counter/1.1")

    def test_not_in_force_names_its_successor_from_all_and_none_without(self):
        rewords = {"record": 2, "kind": "rewords", "statement": "2.1"}
        every = self.stmts("counter", ["2.1", "2.2"], {"1.1": rewords})
        plain = self.stmts("counter", ["2.1", "2.2"], name="plain.json")
        self.assertEqual(self.checked(1, "desk", "--statements", every).splitlines()[0],
                         "allocation: desk: R1.1: not in force: counter/1.1, reworded as "
                         "counter/2.1")
        self.assertEqual(self.checked(1, "desk", "--statements", plain).splitlines()[0],
                         "allocation: desk: R1.1: not in force: counter/1.1, not in counter's "
                         "list")
        self.ok("desk", "R1.1", "--to", "counter/2.1")
        self.assertEqual(self.checked(0, "desk", "--statements", every),
                         closing("desk", 1, allocated=26, held=1))

    def test_a_statement_removed_with_no_successor(self):
        retired = {"record": 2, "kind": "retires", "statement": None}
        a = self.stmts("counter", ["2.2"], {"1.1": retired})
        self.assertEqual(self.checked(1, "desk", "--statements", a).splitlines()[0],
                         "allocation: desk: R1.1: not in force: counter/1.1, retired by spec "
                         "record 2")

    def test_a_statement_closed_unbuilt_is_said_so_and_never_as_retired(self):
        unbuilt = {"record": 2, "kind": "unbuilt", "statement": None}
        a = self.stmts("counter", ["2.2"], {"1.1": unbuilt})
        out = self.checked(1, "desk", "--statements", a)
        self.assertEqual(out.splitlines()[0], "allocation: desk: R1.1: not in force: "
                                              "counter/1.1, closed unbuilt by spec record 2")
        self.assertNotIn("retired", out)

    def test_a_statement_of_a_repo_with_no_list_is_unread(self):
        a = self.stmts("counter", ["1.1", "2.2"])
        self.ok("desk", "R1.2", "--to", "counter/2.2", "--to", "till/1.1")
        out = self.checked(1, "desk", "--statements", a)
        self.assertEqual(out.splitlines()[0],
                         "allocation: desk: R1.2: unread: till/1.1, no list of till given")
        b = self.stmts("till", ["1.1"])
        self.assertEqual(self.checked(0, "desk", "--statements", a, "--statements", b),
                         closing("desk", 1, allocated=26, held=1))


class Row5Targets(Check):
    def test_a_deferral_and_a_proposal_account_for_their_ids_and_choices_alone_count_apart(self):
        self.take(desk(1))
        a = self.stmts("counter", ["2.2"])
        self.all_to("counter/2.2", ALL_BUT_HELD[3:])
        self.ok("desk", "R1.1", "--defer", "waits for the kiosk")
        self.ok("desk", "R1.2", "--choice", "counter/9")
        with open(self.alog, "ab") as fh:
            fh.write(self.line("R1.3", 1, {"proposal": "P1"}))
        # the line's proposal is in the log, and names R1.3 (packet s4b-raise, R7)
        self.write(os.path.join(self.keydir, "proposals.jsonl"), RECORD_P1)
        self.assertEqual(self.checked(0, "desk", "--statements", a),
                         closing("desk", 1, allocated=23, choices=1, deferred=1, proposal=1,
                                 held=1))


class Row6TwoKeys(Check):
    def setUp(self):
        Check.setUp(self)
        self.take(desk(1))
        self.all_to("counter/2.2")
        self.write(os.path.join(self.req, "loans.md"), desk(1))
        p = self.run_tool("intake", "requirements/loans.md")
        self.assertEqual(p.returncode, 0, p.stderr)
        with open(os.path.join(self.req, "loans", "allocation.jsonl"), "wb") as fh:
            fh.write(self.allocation.line_bytes("loans", "R1.1", 1, "2026-12-01",
                                                {"statements": ["counter/2.1", "till/4.1"]}))
        self.a = self.stmts("counter", ["2.1", "2.2", "3.1", "3.2", "10.1"])
        self.b = self.stmts("till", ["4.1", "4.2"])

    def test_no_key_checks_each_key_in_name_order_and_lists_each_record_unallocated(self):
        out = self.checked(1, "--statements", self.b, "--statements", self.a)
        lines = out.splitlines()
        self.assertEqual(lines[0], "allocation: loans: R1.2: owed since revision 1")
        self.assertEqual(lines[-5:], [
            "unallocated: counter/3: counter/3.1 counter/3.2",
            "unallocated: counter/10: counter/10.1",
            "unallocated: till/4: till/4.2",
            closing("desk", 1, allocated=26, held=1).strip(),
            closing("loans", 1, allocated=1, held=1, owed=25).strip()])
        self.assertEqual(len([x for x in lines if ": owed since" in x]), 25)
        obj = json.loads(self.checked(1, "--statements", self.a, "--statements", self.b,
                                      "--json"))
        self.assertEqual((obj["schema"], obj["ok"]), (SCHEMA, True))
        self.assertEqual([k["key"] for k in obj["keys"]], ["desk", "loans"])
        self.assertEqual(obj["unallocated"], [
            {"repo": "counter", "record": 3, "statements": ["counter/3.1", "counter/3.2"]},
            {"repo": "counter", "record": 10, "statements": ["counter/10.1"]},
            {"repo": "till", "record": 4, "statements": ["till/4.2"]}])
        self.assertEqual(["allocation: %s: %s: %s" % (f["key"], f["id"], f["said"])
                          for f in obj["findings"]], lines[:25])
        desk_ = obj["keys"][0]
        self.assertEqual((desk_["revision"], desk_["counts"]["allocated"],
                          desk_["counts"]["held"]), (1, 26, 1))
        q2 = [i for i in desk_["ids"] if i["id"] == "Q2"][0]
        self.assertEqual((q2["due"], q2["state"], q2["line"], q2["held"]),
                         (1, "held", None, ["?1"]))
        r11 = desk_["ids"][0]
        self.assertEqual((r11["id"], r11["state"], r11["line"]["statements"]),
                         ("R1.1", "allocated", ["counter/2.2"]))

    def test_one_key_named_reads_that_key_alone(self):
        out = self.checked(0, "desk", "--statements", self.a, "--statements", self.b)
        self.assertEqual(out.splitlines()[-1], closing("desk", 1, allocated=26,
                                                       held=1).strip())
        self.assertNotIn("allocation: loans", out)

    def test_unallocated_under_one_key_reads_every_keys_lines_in_force(self):
        spare = ["unallocated: counter/3: counter/3.1 counter/3.2",
                 "unallocated: counter/10: counter/10.1",
                 "unallocated: till/4: till/4.2"]
        spare_json = [
            {"repo": "counter", "record": 3, "statements": ["counter/3.1", "counter/3.2"]},
            {"repo": "counter", "record": 10, "statements": ["counter/10.1"]},
            {"repo": "till", "record": 4, "statements": ["till/4.2"]}]
        for key, code in (("desk", 0), ("loans", 1)):
            with self.subTest(key=key):
                lines = self.checked(code, key, "--statements", self.a, "--statements",
                                     self.b).splitlines()
                self.assertEqual([x for x in lines if x.startswith("unallocated: ")], spare)
                self.assertEqual(lines[-1].split(" revision ")[0], "allocation: " + key)
                obj = json.loads(self.checked(code, key, "--statements", self.a,
                                              "--statements", self.b, "--json"))
                self.assertEqual(obj["unallocated"], spare_json)
                self.assertEqual([k["key"] for k in obj["keys"]], [key])
                self.assertEqual(set(f["key"] for f in obj["findings"]),
                                 set([key]) if code else set())

    def test_one_key_named_exits_2_on_another_keys_log_the_reader_refuses(self):
        with open(os.path.join(self.req, "loans", "allocation.jsonl"), "ab") as fh:
            fh.write(b"{not json\n")
        self.usage("desk", "--statements", self.a, said="loans/allocation.jsonl: line 2 is "
                                                        "not JSON")
        self.usage("--statements", self.a, said="loans/allocation.jsonl: line 2 is not JSON")


class Row6Places(Check):
    def test_a_holder_with_no_requirements_folder_exits_0_with_no_output(self):
        self.assertEqual(self.checked(0), "")
        self.assertEqual(self.checked(0, "--json").count('"keys": []'), 1)

    def test_a_key_with_no_intake_log_or_no_folder_exits_2(self):
        os.makedirs(os.path.join(self.req, "empty"))
        self.usage("empty", said="key `empty` has no intake log")
        self.usage("gone", said="key `gone` has no folder")
        self.usage("Not-a-key", said="is no key")
        self.usage("desk", "loans", said="--check takes one key or none")

    def test_stored_and_serialized_statements_have_identical_indexes(self):
        from spec import statement_lists
        path = self.stmts("counter", ["1.1"], {
            "1.2": {"record": 2, "kind": "retires", "statement": None}})
        data = self.read(path)
        self.assertEqual(statement_lists.index("the store", json.loads(data)),
                         statement_lists.read_list(path, data))

    def test_each_bad_statements_file_exits_2_on_one_line(self):
        self.take(desk(1))
        good = self.stmts("counter", ["1.1"])
        bad = self.write(os.path.join(self.tmp, "bad.json"), b"{not json")
        other = self.write(os.path.join(self.tmp, "other.json"),
                           json.dumps({"schema": "agentik.spec.intake/1", "repo": "counter",
                                       "statements": []}))
        twin = self.stmts("counter", ["2.1"], name="twin.json")
        self.usage("--statements", os.path.join(self.tmp, "missing.json"),
                   said="cannot read the statements list")
        self.usage("--statements", bad, said="is not JSON")
        self.usage("--statements", other, said="is no agentik.spec.statements/1 object")
        self.usage("--statements", good, "--statements", twin,
                   said="two statements lists of the repo `counter`")
        self.usage("--statements", "-", "--statements=-", said="reads standard input once")
        self.usage("--statements", said="--statements needs a value")
        self.usage("--defer", "x", said="no option `--defer` with --check")

    def test_a_list_whose_ok_is_not_true_exits_2_on_one_line(self):
        self.take(desk(1))
        for ok in (False, None, 1, "true"):
            with self.subTest(ok=ok):
                path = self.stmts("counter", ["1.1"], name="ok.json")
                obj = json.loads(self.read(path))
                if ok is None:
                    del obj["ok"]
                else:
                    obj["ok"] = ok
                self.write(path, json.dumps(obj))
                self.usage("--statements", path, said="is no agentik.spec.statements/1 object")

    def test_a_removed_entry_whose_by_is_not_of_the_schemas_form_exits_2_on_one_line(self):
        self.take(desk(1))
        good = {"record": 2, "kind": "retires", "statement": None}
        bys = ("spec record 2", None, [], {}, dict(good, record="2"), dict(good, record=True),
               dict(good, kind="moves"), dict(good, kind=None), dict(good, statement=3))
        for by in bys:
            with self.subTest(by=by):
                path = self.stmts("counter", ["2.2"], {"1.1": by}, name="by.json")
                self.usage("--statements", path, said="is no agentik.spec.statements/1 object")
        path = self.stmts("counter", ["2.2"], {"1.1": good}, name="by.json")
        obj = json.loads(self.read(path))
        del obj["removed"][0]["by"]
        self.write(path, json.dumps(obj))
        self.usage("--statements", path, said="is no agentik.spec.statements/1 object")

    def test_standard_input_is_read_for_dash(self):
        self.take(desk(1))
        self.all_to("counter/1.1")
        with open(self.stmts("counter", ["1.1"]), "rb") as fh:
            data = fh.read()
        p = subprocess.run([LAUNCHER, "allocation", "--check", "--statements", "-"],
                           cwd=self.repo, env=self.env, input=data, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=scaled(60))
        self.assertEqual((p.returncode, p.stderr), (0, b""))
        self.assertEqual(p.stdout.decode("utf-8"), closing("desk", 1, allocated=26, held=1))


class Row6TheCheckoutsOwnStore(Check):
    """A checkout that is its own records holder, its store made by this tool's verbs."""

    def test_no_list_given_reads_the_working_checkouts_own_store(self):
        self.env.update({"GIT_AUTHOR_NAME": "tester", "GIT_AUTHOR_EMAIL": "tester",
                         "GIT_COMMITTER_NAME": "tester", "GIT_COMMITTER_EMAIL": "tester"})
        subprocess.run(["git", "-C", self.repo, "symbolic-ref", "HEAD", "refs/heads/main"],
                       env=self.env, check=True, timeout=scaled(30))
        self.take(desk(1))
        self.all_to("widget/1.1", ALL_BUT_HELD[1:])
        self.ok("desk", "R1.1", "--to", "widget/1.3")
        self.assertEqual(self.checked(1, "desk").splitlines()[0],
                         "allocation: desk: R1.1: unread: widget/1.3, no list of widget given")
        p = self.run_tool("propose", "--title", "Loans are recorded", "--area", "Desk")
        self.assertEqual(p.returncode, 0, p.stderr)
        drafts = os.path.join(self.repo, "spec", "proposed")
        draft = os.path.join(drafts, os.listdir(drafts)[0])
        text = self.read(draft).decode("utf-8")
        self.write(draft, text[:text.index("Replace this line")]
                   + "- 1.1 The desk MUST record each loan.\n"
                     "- 1.2 The desk MUST date each loan.\n")
        p = self.run_tool("accept", "1", "--source", "the product side")
        self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))
        out = self.checked(1, "desk")
        self.assertEqual(out, "allocation: desk: R1.1: not in force: widget/1.3, not in "
                              "widget's list\n"
                              "unallocated: widget/1: widget/1.2\n"
                         + closing("desk", 1, allocated=26, held=1))
        self.ok("desk", "R1.1", "--to", "widget/1.2")
        self.assertEqual(self.checked(0, "desk"), closing("desk", 1, allocated=26, held=1))
