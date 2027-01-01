"""c3-statements-out (design/packets/c3-statements-out.md): the statement code, `convert`,
`statements --export` and `release` leave. Rows r1 to r5 are the packet's rulings: r1 the
parse refusal, r2 the verbs and flags that leave, r3 the fold and the lint, r4 the views,
r5 the cases ported from the deleted files. `Unchanged` is acceptance line 2: a ledger of
each shape the live ledgers hold prints as at the pin. The project is the made-up print
daemon `spoold`; every folder is made under a temp dir."""

import hashlib
import inspect
import io
import json
import os
import shutil
import tempfile

import decisions
from decisions import adr, adrlog, audit, format2, plug, render
from tests.hermetic import Hermetic

DAY = "2027-04-01"
FRONT = "---\nformat: 2\n---\n"
SOURCE = "the owner"
COVERAGE = "- context: Why the queue holds jobs.\n"


def text(number, decision, status="accepted", area="Queue", supersedes=None,
         coverage=None):
    """An ADR file's text: `decision` the lines of its `## Decision`."""
    key = "" if supersedes is None else "supersedes: %s\n" % supersedes
    tail = "" if coverage is None else "\n## Coverage\n%s" % coverage
    return ("---\nadr: %d\ntitle: Decision %d\nstatus: %s\narea: %s\ndate: 2027-01-%02d\n%s"
            "---\n# ADR %d: Decision %d\n\n## Context\nWhy %d.\n\n## Decision\n%s\n\n"
            "## Consequences\nWhat follows.\n%s"
            % (number, number, status, area, number, key, number, number, number,
               "\n".join(decision), tail))


def said(number):
    return ["`spoold` keeps decision %d as one paragraph." % number]


def line(kind, number, body, **keys):
    event = {"event": kind, "adr": number, "date": DAY, "digest": adr.digest(body)}
    event.update(keys)
    return event


# Each live shape: [(N, file text or None, [log events])]; a None file is written by an
# earlier entry. The log is the events in list order.
OLD4 = text(4, ["- 4.0 `spoold` keeps the imported decision."], status="imported")
OLD5 = text(5, ["- 5.0 `spoold` keeps the imported decision."], status="imported")
FILE1 = text(1, said(1), area="Every session")
FILE2 = text(2, said(2), status="superseded")
FILE3 = text(3, said(3), status="rejected")
FILE4 = text(4, said(4))
FILE5 = text(5, [], status="superseded", coverage=COVERAGE)
FILE6 = text(6, said(6), status="superseded")
FILE7 = text(7, [], status="superseded")
FILE8 = text(8, said(8), supersedes="6", area="Every session")
FILE9 = text(9, said(9), area="Spool")
SHAPES = {
    # cli-base, agentik-decisions, agentik-consult: accepted with statements, released
    "released": [
        (2, FILE2, [line("accept", 2, FILE2, adds=["2.1"], retires=[])]),
        (1, FILE1, [line("accept", 1, FILE1, adds=["1.1"], retires=["2.1"])]),
        (3, FILE3, [line("reject", 3, FILE3)]),
        (1, None, [line("release", 1, FILE1, status="accepted", source=SOURCE)]),
        (2, None, [line("release", 2, FILE2, status="superseded", source=SOURCE)]),
        (3, None, [line("release", 3, FILE3, status="rejected", source=SOURCE)])],
    # agentik-relay, agentik-harness, agentik-session: imported, converted and released
    "converted": [
        (4, FILE4, [line("import", 4, OLD4, adds=["4.0"], retires=[]),
                    line("convert", 4, OLD4, adds=["4.1"], retires=["4.0"]),
                    line("release", 4, FILE4, status="accepted", source=SOURCE)])],
    # agentik-relay 11, agentik-observer 2 and 3: converted, never released
    "coverage": [
        (5, FILE5, [line("import", 5, OLD5, adds=["5.0"], retires=[]),
                    line("convert", 5, FILE5, adds=[], retires=["5.0"])])],
    # cli-base: milestone lines among the ADR lines
    "milestones": [
        (1, FILE1, [line("accept", 1, FILE1, adds=["1.1"], retires=[]),
                    {"event": "milestone-open", "milestone": 1, "date": DAY,
                     "title": "The first queue"},
                    line("release", 1, FILE1, status="accepted", source=SOURCE),
                    {"event": "milestone-accept", "milestone": 1, "date": DAY,
                     "digest": adr.digest("m1"), "source": SOURCE, "log": 3,
                     "commits": {"spoold": None}}])],
    # agentik-hq, agentik-agents, agentik-spec: imports and accepts in prose
    "prose": [
        (6, FILE6, [line("import", 6, FILE6, adds=[], retires=[])]),
        (7, FILE7, [line("import", 7, FILE7, adds=[], retires=[])]),
        (8, FILE8, [line("accept", 8, FILE8, adds=[], retires=[], supersedes=[6])]),
        (9, FILE9, [line("accept", 9, FILE9, adds=[], retires=[])])],
}
# d65 R5: an import line follows a migrate line
for _shape in ("converted", "coverage", "prose"):
    SHAPES[_shape].insert(0, (0, None, [{"event": "migrate", "date": DAY, "archive": {},
                                         "next": 10}]))


def build(root, shape):
    """The ledger of `shape` under `root`: `DECISIONS.md`, `CLAUDE.md` with an empty block,
    and `decisions/`. Returns the ledger's path."""
    folder = os.path.join(root, "decisions")
    for sub in ("proposed", "archive"):
        os.makedirs(os.path.join(folder, sub))
    events = []
    for number, body, lines in SHAPES[shape]:
        if body is not None:
            with open(os.path.join(folder, "%04d-decision-%d.md" % (number, number)), "w",
                      encoding="utf-8") as handle:
                handle.write(body)
        events += lines
    with open(os.path.join(folder, adrlog.LOG), "w", encoding="utf-8") as handle:
        handle.write("".join(json.dumps(event) + "\n" for event in events))
    ledger = os.path.join(root, "DECISIONS.md")
    with open(ledger, "w", encoding="utf-8") as handle:
        handle.write(FRONT)
    with open(os.path.join(root, render.TARGET), "w", encoding="utf-8") as handle:
        handle.write("# spoold\n\n%s\n%s\n" % (render.BEGIN, render.END))
    return ledger


def verb(ledger, *argv):
    """(exit code, stdout, stderr) of `argv` on `ledger`, as the CLI runs it."""
    out, err = io.StringIO(), io.StringIO()
    code = decisions.main(["--no-input", argv[0], "--ledger", ledger] + list(argv[1:]),
                          out=out, err=err)
    return code, out.getvalue(), err.getvalue()


def reads(shape):
    """The read verbs run on `shape`'s ledger, in order: `render` first."""
    numbers = sorted({number for number, _body, _lines in SHAPES[shape] if number})
    areas = sorted({adr.parse(body).area for _n, body, _l in SHAPES[shape] if body})
    return ([("render",), ("render", "--check"), ("render", "--lint"), ("log",),
             ("find", "spoold")] + [("show", "--area", area) for area in areas]
            + [(kind, str(n)) for n in numbers for kind in ("log", "show")])


def prints(root, shape):
    """{name: sha256} of what each read verb prints on `shape`'s ledger, and of the view and
    the block `render` writes; the root's path reads `<root>`."""
    ledger = build(root, shape)
    found = {}
    for argv in reads(shape):
        result = json.dumps(verb(ledger, *argv))
        for path in (os.path.realpath(root), root):
            result = result.replace(path, "<root>")
        found[" ".join(argv)] = hashlib.sha256(result.encode()).hexdigest()[:16]
    for name in ("DECISIONS.md", render.TARGET):
        with open(os.path.join(root, name), "rb") as handle:
            found[name] = hashlib.sha256(handle.read()).hexdigest()[:16]
    return found


def capture():
    """The pins of `Unchanged`, as the code on PYTHONPATH prints them."""
    pins = {}
    for shape in sorted(SHAPES):
        root = tempfile.mkdtemp(prefix="c3-pin-")
        try:
            pins[shape] = prints(root, shape)
        finally:
            shutil.rmtree(root, True)
    return pins


PINS = {'converted': {'CLAUDE.md': '3dc016c61c1fc5c7',
               'DECISIONS.md': 'a647d4ba65f9b52b',
               'find spoold': '0a36d62cc81e05af',
               'log': '4fa846bcb9d2aa82',
               'log 4': '614d10443f7b7c63',
               'render': 'e9fe90c627241714',
               'render --check': 'f1d9d67358edab00',
               'render --lint': 'e13c82354c9ffa4d',
               'show --area Queue': '8d1b461eaa46835c',
               'show 4': '16cd6e141605b9ec'},
 'coverage': {'CLAUDE.md': 'c4572c1bd08223ae',
              'DECISIONS.md': '755fe77eb03ff40c',
              'find spoold': '6cc431ca49b5960a',
              'log': '927c2e1294017a4f',
              'log 5': '8f147898a4ebfc47',
              'render': '3e3e5436df34a81a',
              'render --check': '17da1054f0731693',
              'render --lint': 'c68b9a2c89cc09db',
              'show --area Queue': '89783e13f2800cc9',
              'show 5': '15886215c8b8b8b3'},
 'milestones': {'CLAUDE.md': 'f799ac519381f11d',
                'DECISIONS.md': 'fdbf36d7a549b568',
                'find spoold': 'a683fa51c566209f',
                'log': '18b08f77dddc5fca',
                'log 1': '61ad9e130d58de7f',
                'render': '2ab97af98fecdbf1',
                'render --check': '52993890457a6710',
                'render --lint': 'f285e6312b8b1276',
                'show --area Every session': '00b7ebccc287e2ba',
                'show 1': '4c229ae8a81ee12e'},
 'prose': {'CLAUDE.md': '0e9c0b9773790a53',
           'DECISIONS.md': '3f97384e4a662bdc',
           'find spoold': 'd3e166b6cd529f01',
           'log': '626cc70a6c32d044',
           'log 6': '77b168e0f3287ae4',
           'log 7': 'e61cd4fbd0770676',
           'log 8': 'a99c14d8bf879db7',
           'log 9': '8e7dcd2494969614',
           'render': 'db3fe99bef851e9d',
           'render --check': '6b939a96c574c69e',
           'render --lint': '555fd65f84db6a12',
           'show --area Every session': '65c63ba15385d9b1',
           'show --area Queue': '2264d9e4e1209d9b',
           'show --area Spool': 'c852ea263724b829',
           'show 6': 'e54f93cfcad10731',
           'show 7': '323b2220811cffbb',
           'show 8': 'a09dabaa353a1eb2',
           'show 9': '912a2090b188b501'},
 'released': {'CLAUDE.md': 'f799ac519381f11d',
              'DECISIONS.md': '4380507a435bd4fc',
              'find spoold': 'a683fa51c566209f',
              'log': '648bd34b91f15eba',
              'log 1': '0344e9d8570bfc4e',
              'log 2': 'a63a2c74971fccb5',
              'log 3': 'f2494aa2d15c5eac',
              'render': '2ab97af98fecdbf1',
              'render --check': '52993890457a6710',
              'render --lint': 'f285e6312b8b1276',
              'show --area Every session': '00b7ebccc287e2ba',
              'show --area Queue': '11a65e132683bf40',
              'show 1': '4c229ae8a81ee12e',
              'show 2': '47bc5a93b21c4a60',
              'show 3': '5b02d79cc18f721c'}}


class Base(Hermetic):

    SHAPE = "released"

    def setUp(self):
        super().setUp()
        self.root = tempfile.mkdtemp(prefix="c3-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.ledger = build(self.root, self.SHAPE)
        self.folder = os.path.join(self.root, "decisions")

    def edit(self, number, old, new):
        path = os.path.join(self.folder, "%04d-decision-%d.md" % (number, number))
        with open(path, encoding="utf-8") as handle:
            body = handle.read()
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(body.replace(old, new))

    def append(self, event):
        adrlog.append(os.path.join(self.folder, adrlog.LOG), event)

    def statuses(self):
        state = adrlog.fold(self.folder)
        return {number: state.status(number) for number in sorted(state.logged)}


class R5Released(Base):
    """R5, from b2 `R3Fold`: a release line's digest is in force and its status stands; a
    statement key on a line before it is read past."""

    def test_r5_the_release_lines_digest_is_in_force(self):
        self.assertEqual(adrlog.lint(self.folder), [])
        self.edit(1, "one paragraph", "two paragraphs")
        self.assertEqual(adrlog.lint(self.folder), [
            "ADR 1: its file differs from the digest logged at log.jsonl:4"])

    def test_r5_the_carried_status_stands(self):
        self.assertEqual(self.statuses(), {1: "accepted", 2: "superseded", 3: "rejected"})

    def test_r5_a_supersedes_after_the_release_supersedes_it(self):
        body = text(10, said(10), supersedes="1")
        with open(os.path.join(self.folder, "0010-decision-10.md"), "w",
                  encoding="utf-8") as handle:
            handle.write(body)
        self.append(line("accept", 10, body, adds=[], retires=[], supersedes=[1]))
        self.edit(1, "status: accepted", "status: superseded")
        self.assertEqual(self.statuses()[1], "superseded")

    def test_r5_a_statement_key_before_a_release_line_is_read_past(self):
        events = adrlog.read(os.path.join(self.folder, adrlog.LOG))
        self.assertEqual(events[1]["adds"], ["1.1"])
        self.assertEqual(adrlog.lint(self.folder), [])
        self.assertEqual(verb(self.ledger, "render")[0], 0)
        self.assertEqual(verb(self.ledger, "render", "--check")[0], 0)


class R5Converted(Base):
    """R5, from d67b `Log`: a convert line after an import is the digest in force; an ADR
    converted and never released, its decision empty and a `## Coverage` section kept, folds
    superseded and lints clean."""

    SHAPE = "coverage"

    def test_r5_the_convert_lines_digest_is_in_force(self):
        self.assertEqual(adrlog.lint(self.folder), [])
        self.edit(5, "Why the queue", "Why the spool")
        self.assertEqual(adrlog.lint(self.folder), [
            "ADR 5: its file differs from the digest logged at log.jsonl:3"])

    def test_r5_it_folds_superseded_and_lints_clean(self):
        self.assertEqual(self.statuses(), {5: "superseded"})
        self.assertEqual(verb(self.ledger, "render")[0], 0)
        self.assertEqual(verb(self.ledger, "render", "--check")[0], 0)


class Unchanged(Hermetic):
    """Acceptance line 2: on each shape the live ledgers hold, `render --check` exits 0, and
    the view, the block and each read verb print as at the pin (`PINS`, by `capture`)."""

    def test_unchanged_each_live_shape(self):
        for shape in sorted(SHAPES):
            with self.subTest(shape=shape):
                root = tempfile.mkdtemp(prefix="c3-")
                self.addCleanup(shutil.rmtree, root, True)
                self.assertEqual(prints(root, shape), PINS[shape])
                self.assertEqual(verb(os.path.join(root, "DECISIONS.md"), "render",
                                      "--check")[0], 0)


STATEMENT = "`spoold` MUST log each refused job."
REFUSAL = ("an ADR's `## Decision` is prose, and this line is a statement; write a statement "
           "with `agentik spec propose`")


class R1Refusal(Base):
    """R1: `adr.parse` refuses a `## Decision` that holds a line in the form of an
    operation, naming `agentik spec propose`; `propose` and `answer`'s left draft write the
    prose placeholder."""

    SHAPE = "prose"

    def refused(self, decision, at):
        with self.assertRaises(adr.Malformed) as caught:
            adr.parse(text(11, decision, status="proposed"))
        self.assertEqual((caught.exception.line, caught.exception.message), (at, REFUSAL))

    def test_r1_a_statement_is_refused(self):
        self.refused(["- 11.1 " + STATEMENT], 14)

    def test_r1_a_retires_line_is_refused(self):
        self.refused(["- retires 9.1"], 14)

    def test_r1_both_forms_are_refused_at_the_first_statement(self):
        self.refused(["Prose first.", "- 11.1 " + STATEMENT], 15)

    def test_r1_accept_refuses_a_draft_with_a_statement_once(self):
        with open(os.path.join(self.folder, "proposed", "0011-decision-11.md"), "w",
                  encoding="utf-8") as handle:
            handle.write(text(11, ["- 11.1 " + STATEMENT], status="proposed"))
        code, out, err = verb(self.ledger, "accept", "11", "--source", SOURCE)
        self.assertNotEqual(code, 0)
        self.assertEqual((out + err).count("agentik spec propose"), 1, out + err)
        self.assertIn(REFUSAL, out + err)

    def test_r1_propose_writes_the_prose_placeholder(self):
        from decisions import format2
        code, out, err = verb(self.ledger, "propose", "--title", "Refused jobs", "--area",
                              "Queue")
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(self.folder, "proposed", "0010-refused-jobs.md"),
                  encoding="utf-8") as handle:
            self.assertIn("\n## Decision\n%s\n" % format2.PROSE_PLACEHOLDER, handle.read())
        self.assertNotIn("released", out)

    def test_r1_the_left_draft_holds_the_prose_placeholder(self):
        from decisions import format2, format2_questions
        left = format2_questions.left_text(text(11, said(11), status="proposed"), 11, "Yes")
        self.assertIn("\n## Decision\n%s\n" % format2.PROSE_PLACEHOLDER, left)
        self.assertEqual(adr.parse(left).prose, format2.PROSE_PLACEHOLDER)
        self.assertIn(format2_questions.DRAFTED % "Yes", left)
        self.assertNotIn("operations", format2_questions.DRAFTED)


class R2Verbs(Base):
    """R2: `convert`, `statements` and `release` leave the parser and the help tables; so do
    `accept --except`, `new --statement`, `new --retires`, `new --area` and `log N.K`."""

    def test_r2_the_verbs_exit_2_as_unknown(self):
        ask = ("--title", "T", "--stands", "S", "--choice", "C", "--option", "A: a",
               "--option", "B: b", "--recommend", "A")
        for argv in (("convert", "4", "--draft"), ("statements", "--export", "x.json"),
                     ("release", "x.json"), ("accept", "1", "--preview", "--except", "1.1"),
                     ("new",) + ask + ("--area", "Queue"), ("new",) + ask + ("--statement", "x"),
                     ("new",) + ask + ("--retires", "1.1")):
            with self.subTest(argv=argv[:2]):
                self.assertEqual(verb(self.ledger, *argv)[0], 2)

    def test_r2_the_help_tables_name_none(self):
        from decisions import cli
        grouped = {name for _group, names, _summary in cli.GROUPS for name in names}
        for name in ("convert", "statements", "release"):
            with self.subTest(name=name):
                self.assertNotIn(name, grouped)
                for table in (cli.SUMMARY, cli.DETAIL, cli.EXITS, cli.VERBS, cli.VERBS2):
                    self.assertNotIn(name, table)
                self.assertNotIn(name, cli.WRITES2)

    def test_r2_new_help_names_no_removed_flag(self):
        code, out, err = verb(self.ledger, "new", "--help")
        self.assertEqual(code, 0, err)
        for flag in ("--statement", "--retires", "--area"):
            self.assertNotIn(flag, out)
        self.assertIn("--recommend", out)

    def test_r2_log_takes_no_statement(self):
        code, _out, err = verb(self.ledger, "log", "1.1")
        self.assertEqual(code, 2)
        self.assertIn("log: `1.1` is no ADR number N", err)



class R3Fold(Base):
    """R3: `read` reads past `adds` and `retires` on any line; the lint checks no statement
    key, no statement owner and no conversion draft; `State.status` reads the five steps:
    released, rejected, an import with an empty decision superseded, prose superseded when
    named, else accepted."""

    SHAPE = "prose"

    def rewrite(self, number, **keys):
        """Set `keys` on ADR `number`'s last line of the log."""
        path = os.path.join(self.folder, adrlog.LOG)
        with open(path, encoding="utf-8") as handle:
            events = [json.loads(raw) for raw in handle]
        at = max(i for i, event in enumerate(events) if event.get("adr") == number)
        events[at].update(keys)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("".join(json.dumps(event) + "\n" for event in events))

    def test_r3_read_passes_a_statement_key_of_any_type(self):
        self.rewrite(9, adds="9.1", retires=3)
        events = adrlog.read(os.path.join(self.folder, adrlog.LOG))
        self.assertEqual(events[-1]["adds"], "9.1")
        self.assertEqual(adrlog.lint(self.folder), [])

    def test_r3_the_lint_reads_past_a_lines_statement_keys(self):
        self.rewrite(9, adds=["9.1"], retires=["6.1"])
        self.assertEqual(adrlog.lint(self.folder), [])
        self.assertEqual(verb(self.ledger, "render")[0], 0)
        self.assertEqual(verb(self.ledger, "render", "--check")[0], 0)

    def test_r3_a_release_line_with_statement_keys_is_read(self):
        self.append(line("release", 9, FILE9, status="accepted", source=SOURCE, adds=[],
                         retires=["9.0"]))
        self.assertEqual(adrlog.lint(self.folder), [])
        self.assertEqual(self.statuses()[9], "accepted")

    def test_r3_a_release_line_still_carries_no_supersedes(self):
        self.append(line("release", 9, FILE9, status="accepted", source=SOURCE,
                         supersedes=[6]))
        self.assertEqual(adrlog.lint(self.folder), [
            "log.jsonl:6: a release line carries no supersedes"])

    def test_r3_a_proposed_draft_shares_no_number_with_an_imported_adr(self):
        body = FILE7.replace("status: superseded", "status: imported")
        with open(os.path.join(self.folder, "0007-decision-7.md"), "w",
                  encoding="utf-8") as handle:
            handle.write(body)
        self.append(line("release", 7, body, status="imported", source=SOURCE))
        self.assertEqual(adrlog.lint(self.folder), [])
        with open(os.path.join(self.folder, "proposed", "0007-decision-7.md"), "w",
                  encoding="utf-8") as handle:
            handle.write(text(7, said(7), status="proposed"))
        self.assertEqual(adrlog.lint(self.folder), [
            "ADR 7: one number names 0007-decision-7.md, proposed/0007-decision-7.md"])

    def test_r3_the_fold_holds_no_statement(self):
        state = adrlog.State({}, [])
        self.assertEqual((state.adrs, state.logged), ({}, {}))
        for name in ("resolve", "_follow", "_listed", "_ids", "_removals"):
            with self.subTest(name=name):
                self.assertFalse(hasattr(adrlog, name))


class R3Converted(Base):
    """R3: a convert line after an import is the digest in force, whatever either line's
    statement keys hold; an import with an empty decision is superseded, and one in prose
    is accepted until named."""

    SHAPE = "coverage"

    def keys(self, kind, **keys):
        path = os.path.join(self.folder, adrlog.LOG)
        with open(path, encoding="utf-8") as handle:
            events = [json.loads(raw) for raw in handle]
        for event in events:
            if event.get("event") == kind:
                event.update(keys)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("".join(json.dumps(event) + "\n" for event in events))

    def test_r3_the_convert_lines_retires_are_read_past(self):
        self.keys("convert", retires=[])
        self.assertEqual(adrlog.lint(self.folder), [])
        self.assertEqual(self.statuses(), {5: "superseded"})

    def test_r3_the_import_lines_adds_are_read_past(self):
        self.keys("import", adds=["5.0", "5.1"])
        self.assertEqual(adrlog.lint(self.folder), [])
        self.edit(5, "Why the queue", "Why the spool")
        self.assertEqual(adrlog.lint(self.folder), [
            "ADR 5: its file differs from the digest logged at log.jsonl:3"])

    def test_r3_a_converted_adr_in_prose_is_accepted(self):
        body = text(5, said(5), coverage=COVERAGE)
        with open(os.path.join(self.folder, "0005-decision-5.md"), "w",
                  encoding="utf-8") as handle:
            handle.write(body)
        self.keys("convert", digest=adr.digest(body))
        self.assertEqual(self.statuses(), {5: "accepted"})
        self.assertEqual(adrlog.lint(self.folder), [])


class R4Views(Base):
    """R4: the views read ADRs in prose alone. The fold keeps no statement map, an accept
    line carries no statement key, `doctor` counts ADRs, `describe`'s format note and
    `audit` name no statement, and `adr` keeps no operation or coverage-row parser."""

    SHAPE = "prose"

    def test_r4_the_fold_keeps_no_statement_map(self):
        state = adrlog.fold(self.folder)
        for name in ("live", "removed", "reworded"):
            with self.subTest(name=name):
                self.assertFalse(hasattr(state, name))

    def test_r4_an_accept_line_carries_no_statement_key(self):
        body = text(10, said(10))
        event = adrlog.record("accept", adr.parse(body), body, DAY)
        self.assertEqual(sorted(event), ["adr", "date", "digest", "event"])

    def test_r4_check_accept_takes_no_rules(self):
        self.assertEqual(list(inspect.signature(adrlog.check_accept).parameters),
                         ["state", "parsed", "batch"])

    def test_r4_the_view_parts_hold_no_statement(self):
        for name in ("areas", "area_text", "statement_lines", "imported_numbers",
                     "imported_line", "draft_problems", "ident_key"):
            with self.subTest(name=name):
                self.assertFalse(hasattr(format2, name))
        found = format2.view_areas(adrlog.fold(self.folder))
        self.assertEqual({len(each) for each in found}, {2})

    def test_r4_doctor_counts_adrs_alone(self):
        state, detail = format2.doctor_line(self.ledger)
        self.assertEqual((state, detail.split(": ", 1)[1]), ("ok", "format 2: %d ADRs"
                                                            % len(adrlog.fold(self.folder).adrs)))

    def test_r4_the_format_note_names_no_statement(self):
        self.assertNotIn("statement", plug.SUMMARIES["format"])

    def test_r4_audit_reads_no_statement_line(self):
        for name in ("STATEMENT_LINE", "amended_times"):
            with self.subTest(name=name):
                self.assertFalse(hasattr(audit, name))

    def test_r4_adr_keeps_no_statement_parser(self):
        for name in ("_operations", "_coverage", "_ident", "precise", "IDENT", "ADD", "RETIRE",
                     "ROW", "Row", "Operation", "KINDS", "TARGETS", "IMPORTED"):
            with self.subTest(name=name):
                self.assertFalse(hasattr(adr, name))
        parsed = adr.parse(text(10, said(10), coverage=COVERAGE))
        for name in ("adds", "removes", "operations", "coverage"):
            with self.subTest(name=name):
                self.assertFalse(hasattr(parsed, name))
        self.assertEqual(parsed.sections[adr.COVERAGE], COVERAGE.strip())


class Text(Base):
    """c3 text: the help and the ask options that the removal made false."""

    def test_text_render_help_names_no_imported_count(self):
        code, out, err = verb(self.ledger, "render", "--help")
        self.assertEqual(code, 0, err)
        self.assertNotIn("imported", out)
        code, out, err = verb(self.ledger, "--help")
        self.assertIn("the lint, then the block rewritten in a ", out)

    def test_text_ask_options_name_no_statement(self):
        from decisions import format2_ask
        said = " ".join(label + " " + words for label, words in format2_ask.OPTIONS)
        self.assertNotIn("statement", said)
        self.assertEqual(format2_ask.OPTIONS[1][1], "Name the ADRs to leave out. Each stays a "
                         "draft, and the rest are recorded.")


# row 3: each line of `grep -rn statement plugin/lib/decisions` that stays, by file and the
# text it holds, with why: a refusal, a migrate sentence class, or a named comment or line
KEPT = (
    ("adr.py", "STATEMENT_REFUSAL = (", "refusal (c3 R1)"),
    ("adr.py", "\"statement with `agentik spec propose`\")", "refusal (c3 R1)"),
    ("preferences.py", "# RFC 2119's keywords", "comment of the refusal below"),
    ("preferences.py", "\"statements that a preference does not use.\"", "refusal (d56)"),
    ("migrate.py", "the import would not make an ADR with a statement", "migrate class"),
    ("migrate.py", "superseded, each an ADR with no statement: %s", "migrate class"),
    ("adrlog.py", "imported with no statement, whose file decides it", "comment: log before 0.52.0"),
    ("adrlog.py", "# d67b R6: accepted while one of its statements", "comment: log before 0.52.0"),
    ("audit.py", "WORDS2 = (", "citation word of text written before 0.52.0"),
    ("audit.py", "`statement N.K`, `<alias>", "comment of WORDS2"),
    ("audit.py", "a statement `N.K` cites ADR N", "comment of WORDS2"),
    ("audit.py", "names its parts only; a statement", "comment of WORDS2"),
    ("format2.py", "RELEASED_HEAD = (", "released ledger's head line (R4 keeps it)"),
    ("format2.py", "\"and `agentik spec statements` prints them.\")", "RELEASED_HEAD"),
    ("syntax.py", "PLACEHOLDER = (\"Replace this line with one line a statement", "old drafts' refusal"),
    ("syntax.py", "\"holds no statement.\")", "PROSE_PLACEHOLDER, old drafts' refusal"),
    ("rows.py", "statements: list[str]", "st1: row record type"),
    ("rows.py", "STATEMENTS: Final = \"statements\"", "st1: a build row's item and key, data only"),
    ("cli.py", "--json --closed adds each closed row", "st1 R5: the rows help"),
    ("cli.py", "row.md's item `statements`", "st1 R5: the rows help"),
    ("cli.py", "\"statements, read from its folder", "st1 R4: the --closed flag's help"))


class Row3(Hermetic):
    """Row 3: `grep -rn statement plugin/lib/decisions` finds only the lines KEPT names."""

    def test_row3_each_statement_line_is_named(self):
        top = os.path.dirname(decisions.__file__)
        found = []
        for name in sorted(os.listdir(top)):
            if name.endswith(".py"):
                with open(os.path.join(top, name), encoding="utf-8") as handle:
                    found += [(name, line) for line in handle if "statement" in line]
        unnamed = [(name, line.strip()) for name, line in found
                   if not any(name == kept and words in line for kept, words, _ in KEPT)]
        self.assertEqual(unnamed, [])
        self.assertEqual(len(found), len(KEPT))


class Docs(Hermetic):
    """c3 docs: the README source and the skills name no removed verb, flag or form."""

    GONE = ("`convert N", "convert N --", "statements --export", "release FILE", "`trace",
            "`milestone ", "--except", "--statement", "--retires", "new --area", "log N.K",
            "imported ADRs are", "design/release.md", "numbered statements")

    def test_docs_name_no_removed_form(self):
        top = os.path.join(os.path.dirname(decisions.__file__), os.pardir, os.pardir, os.pardir)
        skills = os.path.join(top, "plugin", "skills")
        paths = [os.path.join(top, "design", "readme", "source.md")] + [
            os.path.join(skills, name, "SKILL.md") for name in sorted(os.listdir(skills))]
        for path in paths:
            with open(path, encoding="utf-8") as handle:
                body = handle.read()
            for words in self.GONE:
                with self.subTest(path=os.path.basename(os.path.dirname(path)), words=words):
                    self.assertNotIn(words, body)
        with open(paths[0], encoding="utf-8") as handle:
            source = " ".join(handle.read().split())
        self.assertIn("belong to agentik-spec (ADR 10)", source)
        self.assertIn("A log written before 0.52.0 still reads", source)
