"""`adopt` of an ADR that was imported whole and then converted to no statement, as the ledger
tool exports it: `"prose": true`, no statement, no retirement, `superseded`, its coverage, and
`N.0` in `removed`. A log line that adds or retires a statement of it gives it a record whatever
`prose` says; an ADR in prose that no line touches, a rejected ADR and an ADR with no statement
and no line get none, as before.

Each test runs the tool as a child process in a temp home, inside a git repository the test
makes under its temp folder, with the user's git configuration switched off. The export is the
fixture `tests/fixtures/export-converted-prose.json`, which `converted_prose_export` gives and a
test compares with the file; every title, area, source and text in it is made up.
"""

import json
import os

from tests.test_sb3_adopt import Adopt, FIXTURES, NINE, event, export, ledger_adr, load

FILE = os.path.join(FIXTURES, "export-converted-prose.json")
ZERO = "sha256:" + "0" * 64
TAGS = {"tag-adr": "adr", "tag-reverses": "reverses-adr", "tag-milestone": "milestone",
        "tag-pending": "pending", "tag-manual": "manual"}
PRINCIPLES = ("Two principles guide the design.", "First, a command does one thing.",
              "Second, a command prints plain text.")
CONTEXT = "\n".join("- context: " + sentence for sentence in PRINCIPLES)
# ADR N: (title, area, the whole text of N.0, the statements N's convert line adds)
IMPORTED = {
    1: ("Build output", "Build",
        "The build writes one archive, and a checksum next to it.",
        (("1.1", "`widget build` MUST write one archive."),
         ("1.2", "`widget build` MUST write the archive's checksum next to it."))),
    2: ("Exit codes", "Interface",
        "A usage error exits 2.",
        (("2.1", "`widget` MUST exit 2 on a usage error."),)),
    3: ("Design principles", "Process", " ".join(PRINCIPLES), ()),
    4: ("The settings file", "Settings",
        "The settings file is TOML, and a key it does not know is an error.",
        (("4.1", "`widget` MUST read its settings from one TOML file."),
         ("4.2", "`widget` MUST refuse a settings key it does not know.")))}
RECORDS = ["0001-build-output.md", "0002-exit-codes.md", "0003-design-principles.md",
           "0004-the-settings-file.md"]


def converted_prose_export():
    """The export of a ledger whose ADRs 1 to 4 were imported, then converted, 3 to no
    statement; ADR 5 is in prose, named by an accept line that adds and retires nothing."""
    adrs, events = [], [{"event": "migrate", "date": "2026-03-01"}]
    for number, (title, area, whole, adds) in sorted(IMPORTED.items()):
        coverage = CONTEXT if not adds else "- %s: %s" % (
            adds[0][0] if len(adds) == 1 else "%s to %s" % (adds[0][0], adds[-1][0]), whole)
        adrs.append({"adr": number, "title": title, "area": area,
                     "date": "2026-02-%02d" % number, "source": None,
                     "status": "accepted" if adds else "superseded", "digest": ZERO,
                     "proof": None, "supersedes": [], "superseded_by": None,
                     "prose": not adds,
                     "statements": [{"id": i, "text": t, "rewords": [], "replaces": []}
                                    for i, t in adds],
                     "retires": [], "coverage": coverage})
        events.append({"event": "import", "adr": number, "date": "2026-03-01",
                       "digest": ZERO, "adds": ["%d.0" % number], "retires": [],
                       "source": "the import"})
    adrs.append({"adr": 5, "title": "Release notes", "area": "Process", "date": "2026-03-02",
                 "source": "the maintainer", "status": "accepted", "digest": ZERO,
                 "proof": None, "supersedes": [], "superseded_by": None, "prose": True,
                 "statements": [], "retires": [], "coverage": None})
    events.append({"event": "accept", "adr": 5, "date": "2026-03-02", "digest": ZERO,
                   "adds": [], "retires": [], "source": "the maintainer"})
    for number, (_title, _area, _whole, adds) in sorted(IMPORTED.items()):
        events.append({"event": "convert", "adr": number, "date": "2026-03-%02d" % (4 + number),
                       "digest": ZERO, "adds": [i for i, _ in adds],
                       "retires": ["%d.0" % number], "source": "the conversion"})
    in_force = [{"id": i, "text": t, "adr": number, "area": IMPORTED[number][1]}
                for number in sorted(IMPORTED) for i, t in IMPORTED[number][3]]
    removed = [{"id": "%d.0" % number, "how": "rewords", "by": number,
                "into": [i for i, _ in IMPORTED[number][3]]} for number in sorted(IMPORTED)]
    return {"schema": "agentik.decisions.statements-export/1", "tags": TAGS, "next": 6,
            "adrs": adrs, "log": [{"line": i, "event": e} for i, e in enumerate(events, 1)],
            "milestones": [], "in_force": in_force, "removed": removed}


class TheFixture(Adopt):
    def test_the_file_is_what_the_function_gives(self):
        self.assertEqual(load(FILE), converted_prose_export())
        three = [a for a in load(FILE)["adrs"] if a["adr"] == 3][0]
        self.assertEqual((three["prose"], three["statements"], three["retires"],
                          three["status"]), (True, [], [], "superseded"))
        self.assertIn({"id": "3.0", "how": "rewords", "by": 3, "into": []},
                      load(FILE)["removed"])


class TheAcceptance(Adopt):
    def test_line_1_adopt_gives_the_converted_adr_its_record(self):
        out = self.ok("adopt", FILE)
        self.assertEqual(out.splitlines()[:2], [
            "Adopted: 4 spec records, 5 statements in force, 4 removed, 0 milestones; the "
            "next number is 6.", "No spec record: ADR 5 (prose)."])
        self.assertEqual(sorted(n for n in os.listdir(self.path("spec")) if n[0].isdigit()),
                         RECORDS)
        text = self.read("spec", RECORDS[2])
        self.assertIn("\nstatus: superseded\n", text)
        self.assertIn("## Statements\n\n## Coverage\n%s\n" % CONTEXT, text)
        self.assertEqual([line for line in text.split("\n") if line.startswith("- ")
                          and not line.startswith("- context: ")], [])
        lines = self.log_lines()
        self.assertEqual([(e["spec"], e["as"], e["adds"], e["retires"]) for e in lines],
                         [(n, "import", ["%d.0" % n], []) for n in (1, 2, 3, 4)]
                         + [(n, "convert", [i for i, _ in IMPORTED[n][3]], ["%d.0" % n])
                            for n in (1, 2, 3, 4)])
        p = self.run_tool("render", "--check")
        self.assertEqual(p.returncode, 0, p.stderr)
        answer = json.loads(self.ok("statements", "--json", "--all"))
        self.assertEqual([s["id"] for s in answer["statements"]],
                         ["1.1", "1.2", "2.1", "4.1", "4.2"])
        gone = {s["id"]: s for s in answer["removed"]}
        self.assertEqual(sorted(gone), ["1.0", "2.0", "3.0", "4.0"])
        self.assertEqual((gone["3.0"]["by"]["kind"], gone["3.0"]["by"]["record"]),
                         ("rewords", 3))

    def test_line_2_preview_lists_the_record_and_writes_nothing(self):
        before = self.listing()
        out = self.ok("adopt", FILE, "--preview")
        self.assertIn("Adopt: 4 spec records,", out)
        self.assertIn("No spec record: ADR 5 (prose).\n", out)
        self.assertIn("would write spec/%s (" % RECORDS[2], out)
        self.assertIn("adopt --preview: nothing written\n", out)
        self.assertEqual(self.listing(), before)

    def test_line_3_a_second_adopt_is_refused_as_for_any_export(self):
        said = []
        for name, path in (("converted", FILE), ("nine", NINE)):
            top = self.checkout(name)
            self.ok("adopt", path, "--repo", top)
            before = self.listing(top)
            p = self.run_tool("adopt", path, "--repo", top)
            self.assertEqual(self.listing(top), before)
            said.append((p.returncode, p.stdout,
                         p.stderr.decode("utf-8").replace(top, "TOP")))
        self.assertEqual(said[0], said[1])
        self.assertEqual(said[0][0], 2)
        self.assertIn("holds a spec store already", said[0][2])

    def test_line_5_untouched_prose_rejected_and_no_statement_adrs_get_no_record(self):
        one = ledger_adr(1, [("1.1", "`widget` MUST hold.")])
        two = ledger_adr(2, [], prose=True)
        three = ledger_adr(3, [], status="rejected")
        four = ledger_adr(4, [])
        five = ledger_adr(5, [], prose=True)
        events = [event("accept", 1, ["1.1"]), event("import", 3, ["3.0"]),
                  event("accept", 5)]
        data = export([one, two, three, four, five], events, [("1.1", "`widget` MUST hold.")])
        out = self.ok("adopt", self.save(data))
        self.assertIn("No spec record: ADR 2 (prose), ADR 3 (rejected), ADR 4 (no statement), "
                      "ADR 5 (prose).\n", out)
        self.assertEqual([n for n in os.listdir(self.path("spec")) if n[0].isdigit()],
                         ["0001-decision-1.md"])
        self.assertEqual([e["spec"] for e in self.log_lines()], [1])
        self.assertEqual(self.run_tool("render", "--check").returncode, 0)
