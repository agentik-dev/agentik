"""Packets s4a-allocation and s4b-raise, the fixture: `tests/fixtures/requirements/desk/`'s
`allocation.jsonl`, its `proposals.jsonl` and two statements lists beside them,
`statements-<repo>.json`, of made-up repos.

After the intake of revision 1, `raise` gives the proposals log's records, and the writer's
commands for every line, revision 2 taken in where its lines begin, give the allocation's; the
intake of revision 2, which answers `P1: taken` and `P2: taken`, gives its two closes. `--check`
on the fixture exits 0 with the closing line's counts; with one line removed it names that id
`owed`. Every run is a child process in a temp git checkout with a temp home.
"""

import json
import os

from tests.test_s2_intake import DESK, Checkout, desk

ALLOCATION = os.path.join(DESK, "allocation.jsonl")
PROPOSALS = os.path.join(DESK, "proposals.jsonl")
LISTS = [os.path.join(DESK, "statements-counter-app.json"),
         os.path.join(DESK, "statements-till-service.json")]
CLOSING = ("allocation: loans revision 2: 25 allocated, 0 by choices alone, 2 deferred, "
           "0 to a proposal, 0 held, 0 owed\n")
SPARE = "unallocated: till-service/4: till-service/4.1 till-service/4.2\n"
DATE_2 = "2026-12-02"


def fixture_lines():
    with open(ALLOCATION, "rb") as fh:
        data = fh.read()
    return data, [json.loads(x) for x in data.decode("utf-8").split("\n") if x]


def commands(lines):
    """The writer's runs, in order: each run of lines of one revision, date and target as
    {"step": (revision, date, target), "ids": [...]}."""
    found = []
    for line in lines:
        target = dict((k, line[k]) for k in ("statements", "choices", "deferred", "proposal")
                      if k in line)
        step = (line["revision"], line["date"], target)
        if found and found[-1].get("step") == step:
            found[-1]["ids"].append(line["id"])
        else:
            found.append({"step": step, "ids": [line["id"]]})
    return found


def argv_of(target):
    argv = []
    for value in target.get("statements", []):
        argv += ["--to", value]
    for value in target.get("choices", []):
        argv += ["--choice", value]
    if "deferred" in target:
        argv += ["--defer", target["deferred"]]
    if "proposal" in target:
        argv += ["--proposal", target["proposal"]]
    return argv


def raise_argv(record):
    """The `raise` command of a record of the proposals log."""
    argv = ["raise", record["key"], "--kind", record["kind"]]
    for id_ in record["against"]:
        argv += ["--against", id_]
    argv += ["--from", record["from"], "--reason", record["reason"]]
    if record["proposed"] is not None:
        argv += ["--proposed", record["proposed"]]
    return argv


class TheFixture(Checkout):
    def setUp(self):
        Checkout.setUp(self)
        from tests.test_s4a_allocation_line import alloc
        self.allocation = alloc()
        self.alog = os.path.join(self.keydir, "allocation.jsonl")
        self.plog = os.path.join(self.keydir, "proposals.jsonl")

    def check(self, code, *argv):
        p = self.run_tool("allocation", "--check", *argv)
        self.assertEqual((p.returncode, p.stderr), (code, b""), p.stdout)
        return p.stdout.decode("utf-8")

    def test_the_writers_commands_give_the_fixtures_bytes(self):
        data, lines = fixture_lines()
        self.assertEqual(sorted(set(x["revision"] for x in lines)), [1, 2])
        self.taken(desk(1))
        whole = self.read(PROPOSALS)
        records = b"".join(x + b"\n" for x in whole.split(b"\n") if b'"kind"' in x)
        for raw in records.decode("utf-8").split("\n")[:-1]:
            record = json.loads(raw)
            p = self.run_tool(*raise_argv(record), AGENTIK_SPEC_DATE=record["date"])
            self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
            self.assertIn(" %s appended to " % record["id"], p.stdout.decode("utf-8"))
        self.assertEqual(self.read(self.plog), records)
        from spec import requirements
        for run in commands(lines):
            revision, date, target = run["step"]
            if revision == 2 and len(requirements.read_log(self.log, "loans")) == 1:
                self.taken(desk(2), AGENTIK_SPEC_DATE=DATE_2)
            p = self.run_tool("allocation", "loans", *(run["ids"] + argv_of(target)),
                              AGENTIK_SPEC_DATE=date)
            self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
        self.assertEqual(self.read(self.alog), data)
        self.assertEqual(self.read(self.plog), whole)
        self.assertEqual(self.check(0, "loans", "--statements", LISTS[0], "--statements",
                                    LISTS[1]), SPARE + CLOSING)

    def test_the_shape_two_proposals_a_held_quality_and_statements_serving_two_ids(self):
        _data, lines = fixture_lines()
        first = [x for x in lines if x["revision"] == 1]
        self.assertEqual(sorted(x["proposal"] for x in first if "proposal" in x), ["P1", "P2"])
        from tests.test_s4b_proposals_reader import props
        p = props()
        found = p.proposals_of(p.read_log(PROPOSALS, "loans"))
        self.assertEqual([(x.id, x.record["kind"], x.record["against"], x.close["closed"],
                           x.close["as"], x.close["revision"]) for x in found.values()],
                         [("P%s" % x["proposal"][1:], "question", [x["id"]], "taken", x["id"], 2)
                          for x in first if "proposal" in x])
        self.assertTrue(all(x.record["proposed"] for x in found.values()))
        self.assertNotIn("Q2", [x["id"] for x in first])
        self.assertEqual([x["id"] for x in lines if x["revision"] == 2],
                         ["R1.4", "R5.2", "Q2", "R3.5", "R6.2"])
        repos = [set(v.split("/")[0] for v in x["statements"]) for x in first
                 if "statements" in x]
        self.assertGreaterEqual(len([r for r in repos if len(r) == 2]), 2)
        named = [v for x in first for v in x.get("statements", [])]
        self.assertGreaterEqual(len(set(v for v in named if named.count(v) > 1)), 2)
        for path in LISTS:
            with open(path, encoding="utf-8") as fh:
                obj = json.load(fh)
            self.assertEqual("statements-%s.json" % obj["repo"], os.path.basename(path))

    def test_check_on_the_fixture_exits_0_and_one_line_removed_is_owed(self):
        self.taken(desk(1))
        # revision 2's answer lines name the proposals the log raised (row sp1 R3)
        self.write(self.plog, b"".join(x + b"\n" for x in self.read(PROPOSALS).split(b"\n")
                                       if x and b'"closed"' not in x))
        self.taken(desk(2))
        data, _lines = fixture_lines()
        self.write(self.alog, data)
        self.write(self.plog, self.read(PROPOSALS))
        lists = ["--statements", LISTS[0], "--statements", LISTS[1]]
        self.assertEqual(self.check(0, "loans", *lists), SPARE + CLOSING)
        self.assertEqual(self.check(0, *lists), SPARE + CLOSING)
        kept = [x for x in data.split(b"\n") if x and b'"id":"R2.3"' not in x]
        self.write(self.alog, b"".join(x + b"\n" for x in kept))
        self.assertEqual(self.check(1, "loans", *lists),
                         "allocation: loans: R2.3: owed since revision 1\n"
                         "unallocated: counter-app/2: counter-app/2.2\n" + SPARE
                         + CLOSING.replace("25 allocated", "24 allocated").replace(
                             "0 owed", "1 owed"))
