"""The shadow test of row s2-work-cutover (S1, S2, S6, S7): the old verb and `agentik work
status` over one fixture, `test_work_stage.Tree`. It compares two components, so it stands with
the root's proofs. A difference is allowed only where `CAUSES` names it. Everything is made up,
in temporary folders. Python 3.9 floor.
"""
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

TOP = Path(__file__).resolve().parents[1]
for part in ("lib", "tests"):
    sys.path.insert(0, str(TOP / "packages" / "commons" / part))

import test_work_stage as stage_tests  # noqa: E402  (its fixture)
from test_work_stage import WORDS, Own, Shared, TRAIN_TOOL, put, work_cli  # noqa: E402

setUpModule, tearDownModule = stage_tests.setUpModule, stage_tests.tearDownModule
OLD_TOOL = TOP / "plugins" / "decisions" / "src" / "decisions.py"
OLD_KEYS = work_cli.ROWS_22_KEYS
# `batch`: a row landed inside a batch merge reads `pushed`, and a row that waits on it waits no
# more. `verb`: a pushed row that owes nothing names the closing verb,
# and the new verb is another.
CAUSES = {("r-batch", "state"): "batch", ("r-batch", "next"): "batch",
          ("r-batch", "record"): "batch", ("r-after", "waits"): "batch",
          ("r-after", "state"): "batch", ("r-after", "next"): "batch",
          ("r-pushed", "next"): "verb"}


class Both:
    def old(self, *argv, tool="rows"):
        tree = self.tree
        got = subprocess.run([sys.executable, str(OLD_TOOL), tool] + list(argv) + (
            ["--root", str(tree.hq / "history" / "rows")] if tool == "rows" else []),
            env=tree.env, cwd=str(tree.hq), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=90)
        return got.returncode, got.stdout.decode("utf-8"), got.stderr.decode("utf-8")

    def both(self):
        return (self.json(self.old("--json", "--closed")),
                self.json(self.tree.new("status", "--json", "--closed")))


def differences(old, new):
    """{(row, key): (old, new)} over the old verb's keys, a row in one answer alone too."""
    found = {}
    a, b = ({r["row"]: r for r in doc["rows"]} for doc in (old, new))
    for name in sorted(set(a) | set(b)):
        if name not in a or name not in b:
            found[(name, "row")] = (name in a, name in b)
            continue
        for key in OLD_KEYS:
            if a[name][key] != b[name].get(key, "absent"):
                found[(name, key)] = (a[name][key], b[name].get(key, "absent"))
    return found


class TestS1EachFieldEquals(Both, Shared):
    def test_every_field_of_every_stage(self):
        old, new = self.both()
        self.assertEqual({r["state"] for r in old["rows"]}, WORDS)
        found = differences(old, new)
        self.assertEqual({k: v for k, v in found.items() if k not in CAUSES}, {})
        self.assertEqual({k for k in found}, set(CAUSES))
        for key in ("root", "home", "skipped", "trains", "asks", "closed"):
            self.assertEqual(new[key], old[key], key)
        self.assertEqual({g["why"] for g in old["skipped"]},
                         {"absent", "unreadable", "unreadable ask"})
        self.assertEqual([r["row"] for r in old["closed"]], ["r-done", "r-dropped", "r-false"])


class TestS2TheFlags(Both, Shared):
    HELP = ("usage: x gate train [-h] [--push] CHECKOUT\n\noptions:\n"
            "  --push   send it\n")

    def equal(self, flag, *more):
        old, new = self.old(flag), self.tree.new("status", flag)
        self.assertEqual((new[0], new[1], new[2]), (old[0], old[1], ""), old[2])
        return new[1]

    def test_handbacks_are_the_old_bytes(self):
        text = self.equal("--handbacks")
        for word in ("r-built  built", "r-rule  to rule", "F1 (block).", "F2 other",
                     "skipped (absent): quince: r-absent"):
            self.assertIn(word, text)
        self.assertNotIn("no title", text)

    def test_lines_are_the_old_bytes(self):
        text = self.equal("--lines")
        self.assertEqual([line.split()[3] for line in text.splitlines()], ["land", "land"])
        self.tree.tool(TRAIN_TOOL, "cat <<'EOF'\n%sEOF" % self.HELP)
        text = self.equal("--lines")
        self.assertEqual([line.split()[3] for line in text.splitlines()], ["train"])
        old, new = self.both()
        self.assertEqual((len(old["trains"]), new["trains"]), (1, old["trains"]))

    def test_check_names_each_contradiction(self):
        old, new = self.old("check"), self.tree.new("status", "--check")
        self.assertEqual((old[0], new[0]), (1, 1), old[2] + new[2])
        self.assertEqual(new[1], old[1])
        for word in ("r-gone  stale: branch", "r-level  stale: level S3 differs",
                     "r-wish  stale: level S2 differs", "r-false  stale: done abcdef1",
                     "r-briefed  stale: statements cell"):
            self.assertIn(word, new[1])
        a, b = (json.loads(got[1]) for got in (self.old("check", "--json"),
                                               self.tree.new("status", "--check", "--json")))
        self.assertEqual((b["stale"], b["checked"], b["skipped"]),
                         (a["stale"], a["checked"], a["skipped"]))


class Readers(Both, Shared):
    """The old and the new answer through each reader's own code."""

    def load_modules(self):
        for part in ("session", "spec", "harness"):
            lib = str(TOP / "plugins" / part / "plugin" / "lib")
            if lib not in sys.path:
                sys.path.append(lib)
        from agentik_suite import status_read
        from claude_session import schedule
        from spec import allocation
        return schedule, allocation, status_read

    def printing(self, doc):
        path = self.tree.bin / "answer"
        put(self.tree.scratch / "answer.json", json.dumps(doc))
        path.write_text("#!/bin/sh\ncat '%s'\n" % (self.tree.scratch / "answer.json"))
        path.chmod(0o755)
        return str(path)

    def unexplained(self, old, new):
        """Each reader's answers over two documents, less what `CAUSES` names."""
        schedule, allocation, status_read = self.load_modules()
        found = []
        batch = {key[0] for key, why in CAUSES.items() if why == "batch"}

        def scheduled(doc):
            asks = {}
            rows, why = schedule._rows(str(self.tree.hq), lambda _: self.printing(doc), asks)
            self.assertIsNone(why)
            return [(r["row"], r["state"], r["level"], schedule._family_of(r)) for r in rows], asks

        def allocated(doc):
            put(self.tree.scratch / "rows.json", json.dumps(doc))
            return allocation.read_rows(str(self.tree.scratch / "rows.json"), None)

        def suite(doc):
            src = status_read._source("rows", "x", [], 6, "x")
            src["answer"] = doc
            part = status_read._rows([src], {})
            self.assertEqual((src["changed"], src["fields"]), (False, []))
            return part["rows"]

        a, b = scheduled(old), scheduled(new)
        found.extend(x for x in set(a[0]) ^ set(b[0]) if x[0] not in batch)
        if a[1] != b[1]:
            found.append(("asks", a[1], b[1]))
        for pair in ((old, new), ({k: v for k, v in old.items() if k != "closed"},
                                  {k: v for k, v in new.items() if k != "closed"})):
            if allocated(pair[0]) != allocated(pair[1]):
                found.append(("allocation", allocated(pair[0]), allocated(pair[1])))
        a, b = ({r["row"]: r for r in suite(doc)} for doc in (old, new))
        for rows in (a, b):     # the cause `verb`: the next act's text alone
            if "r-pushed" in rows:
                rows["r-pushed"]["next"]["text"] = None
        found.extend((n, a.get(n), b.get(n)) for n in sorted(set(a) | set(b))
                     if a.get(n) != b.get(n) and n not in batch)
        return found


class TestS6TheShadow(Readers):
    def test_no_unexplained_difference(self):
        old, new = self.both()
        self.assertTrue(old["closed"] and old["skipped"] and any(r["stale"] for r in old["rows"]))
        self.assertEqual(self.unexplained(old, new), [])

    def test_a_close_is_allowed_for_the_same_rows(self):
        old, new = self.both()
        named, seen = {"r-batch", "r-owes"}, set()
        for row in new["rows"]:
            if row["row"] not in named and row["stage"] in seen:
                continue
            seen.add(row["stage"])
            code, out, err = self.old("close", row["row"], "--dry-run", "-y")
            allowed = row["stage"] == "pushed" and not row["owed"]
            if row["row"] == "r-batch":
                self.assertEqual((code, allowed), (2, True))    # the cause `batch`
                continue
            self.assertEqual(code == 0, allowed, (row["row"], row["stage"], out + err))


class TestS6WhatIsWritten(Own, Readers):
    def test_a_closed_row_leaves_both_answers_alike(self):
        code, out, err = self.tree.new("close", "r-pushed", "--json")
        self.assertEqual(code, 0, out + err)
        new = self.json(self.tree.new("status", "--json", "--closed"))
        code, out, err = self.old("close", "r-pushed", "-y")
        self.assertEqual(code, 0, out + err)
        old = self.json(self.old("--json", "--closed"))
        self.assertNotIn("r-pushed", [r["row"] for r in old["rows"]])
        self.assertIn("r-pushed", [r["row"] for r in old["closed"]])
        self.assertEqual({k for k in differences(old, new) if k not in CAUSES}, set())
        self.assertEqual(self.unexplained(old, new), [])
        # The sha of a closing made in the store is the write verbs' packet's.
        self.assertEqual([r["row"] for r in new["closed"]], [r["row"] for r in old["closed"]])

    def test_a_failed_read_is_no_answer_from_either(self):
        shutil.rmtree(str(self.tree.hq / "history" / "rows"))
        self.assertEqual(self.old("--json")[0], 2)
        doc = self.json(self.tree.new("status", "--json"))
        self.assertEqual(doc["rows"], [])
        self.assertIn("r-pushed", doc["no_folder"])          # named, never an empty answer
        os.unlink(str(self.tree.db))
        self.assertEqual(self.tree.new("status", "--json")[0], 2)


class TestS7Ranks(Both, Shared):
    def test_each_rank_is_the_old_tools(self):
        code, out, err = self.old("--json", str(self.tree.hq), tool="backlog")
        self.assertEqual(code, 0, err)
        old = json.loads(out)["repos"][0]
        code, out, err = self.tree.new("list", "--json", fn=work_cli.run_findings)
        self.assertEqual((code, err), (0, ""), out)
        new = json.loads(out)["repos"][0]
        keys = ("id", "rank", "title", "level", "placed_as", "level_from", "after_step", "span")
        self.assertEqual([{k: i[k] for k in keys} for i in new["items"]],
                         [{k: i[k] for k in keys} for i in old["items"]])
        for key in ("steps", "order", "handoff"):
            self.assertEqual(new[key], old[key], key)


if __name__ == "__main__":
    unittest.main()
