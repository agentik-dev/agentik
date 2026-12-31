"""Packet s5c-merge, the choices' table of docs/spec-merge.md, `The choices by kind`, held against
the tool: for each row a proposal of that kind and shape is raised in the checkout of
tests/merge_fixture.py, and for each of the four forms a revision-2 file with that one line under
`## Answered` is linted with the intake log and the proposals log. A cell that names a choice, and
a `not offered` cell, is a form the lint passes; a `refused` cell is one it refuses, with one
finding that names the proposal. `raise` allows the table's shapes for each kind and no other.

Every run is a child process of the launcher in a temp git checkout with a temp home and the
user's git configuration switched off. A text is split on `\\n` alone.
"""

import unittest

from tests import merge_fixture
from tests.test_s5b_author_page import blocks, section, table
from tests.test_s5c_merge_page import LINT, LIVE, PAGE, Example

HEADING = "The choices by kind"
KINDS = ("question", "cannot-meet", "diverged", "uncovered", "remark")
FORMS = ("taken", "taken as <id>", "answered: <text>", "declined: <reason>")
CHOICES = {"taken": {"take it"}, "taken as <id>": {"take it as a new sentence", "not offered"},
           "answered: <text>": {"write my own", "answer"}, "declined: <reason>": {"decline"}}
IDS = {"one": ["R1.1"], "one or more": ["R1.1", "R2.1"], "none": []}
NAMED = "When a member takes a packet, the app shall lower that seed's count by the packets taken."
NEW = "When a packet is lent, the app shall note the member's name."


def rows():
    """The table's rows, each (kind, ids, proposed, {form: cell})."""
    head = [ln for ln in section(HEADING, PAGE) if ln.startswith("| kind |")][0]
    columns = [c.strip().strip("`") for c in head.strip("|").split(" | ")]
    out = []
    for cells in table(HEADING, PAGE):
        if len(cells) != len(columns):
            raise AssertionError(cells)
        out.append((cells[0], cells[1], cells[2], dict(zip(columns[3:], cells[3:]))))
    return out


def answer(form, n):
    """A revision-2 file's `## Answered` line for proposal n in a form."""
    if form == "taken":
        return "- P%d: taken" % n
    if form == "taken as <id>":
        return "- P%d: taken as R2.9" % n
    if form == "answered: <text>":
        return "- P%d: answered: The count stays as it is." % n
    return "- P%d: declined: The garden counts by hand." % n


class TheTable(unittest.TestCase):
    def test_the_table_has_the_four_forms_and_a_choice_or_a_verdict_in_each_cell(self):
        found = rows()
        self.assertEqual(len(found), 12)
        self.assertEqual(sorted(set(r[0] for r in found)), sorted(KINDS))
        for kind, ids, proposed, cells in found:
            with self.subTest(kind=kind, ids=ids, proposed=proposed):
                self.assertEqual(tuple(cells), FORMS)
                self.assertIn(ids, IDS)
                self.assertIn(proposed, ("a sentence", "none"))
                for form, cell in cells.items():
                    self.assertIn(cell, CHOICES[form] | {"refused"})
                offered = [c for c in cells.values() if c not in ("refused", "not offered")]
                self.assertIn(len(offered), (2, 3))
                self.assertEqual(offered[-1], "decline")

    def test_the_examples_batch_offers_its_rows_choices(self):
        found = dict(((k, i, p), c) for k, i, p, c in rows())
        batch = [ln.strip() for ln in blocks("A worked example", PAGE)[1]]
        lettered, current = [], None
        for line in batch:
            if line[:1].isdigit():
                current = []
                lettered.append(current)
            elif line[:3] in ("a. ", "b. ", "c. "):
                current.append(line[3:].split(" (recommended)")[0].rstrip(".").lower())
        self.assertEqual(len(lettered), 2)
        for line, key in zip(lettered, (("question", "one", "a sentence"),
                                        ("uncovered", "none", "a sentence"))):
            with self.subTest(key=key):
                want = [c for c in found[key].values() if c not in ("refused", "not offered")]
                self.assertEqual(line, want)


class TheLint(Example):
    def test_each_cell_agrees_with_the_lint_given_the_proposals_log(self):
        before = self.live().replace("\nrevision: 1\nstatus: ready\n",
                                     "\nrevision: 2\nstatus: draft\n", 1)
        old = [ln for ln in before.split("\n") if ln.startswith("- R1.1: ")][0]
        last = [ln for ln in before.split("\n") if ln.startswith("- R2.1: ")][0]
        n = len(merge_fixture.PROPOSALS)
        for kind, ids, proposed, cells in rows():
            n += 1
            argv = ["raise", "seeds", "--kind", kind, "--from", "a row", "--reason", "A reason."]
            for one in IDS[ids]:
                argv += ["--against", one]
            if proposed == "a sentence":
                argv += ["--proposed", NAMED if IDS[ids] else NEW]
            p = self.tool(*argv)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn(("P%d appended" % n).encode(), p.stdout)
            for form, cell in cells.items():
                text = before
                if form == "taken" and proposed == "a sentence" and IDS[ids]:
                    text = text.replace(old, "- R1.1: " + NAMED, 1)
                if form == "taken as <id>":
                    text = text.replace(last, last + "\n- R2.9: " + NEW, 1)
                self.place(text + "\n## Answered\n\n" + answer(form, n) + "\n")
                with self.subTest(kind=kind, ids=ids, proposed=proposed, form=form, cell=cell):
                    p = self.tool(*LINT)
                    if cell == "refused":
                        self.assertEqual(p.returncode, 1, p.stdout)
                        lines = p.stdout.decode("utf-8").split("\n")[:-1]
                        self.assertEqual(len(lines), 2, lines)
                        self.assertIn(": answered: P%d " % n, lines[0])
                    else:
                        self.assertEqual((p.returncode, p.stderr), (0, b""), p.stdout)
                        self.assertTrue(p.stdout.startswith(("reqlint: %s: ok, " % LIVE)
                                                            .encode()))

    def test_raise_allows_the_tables_shapes_for_each_kind_and_no_other(self):
        allowed = set()
        for kind, ids, proposed, _cells in rows():
            for count in ((1,) if ids == "one" else (1, 2) if ids == "one or more" else (0,)):
                allowed.add((kind, count, proposed == "a sentence"))
        for kind in KINDS:
            for count in (0, 1, 2):
                for has in (False, True):
                    argv = ["raise", "seeds", "--kind", kind, "--from", "a row", "--reason",
                            "A reason.", "--dry-run"]
                    for one in ["R1.1", "R2.1"][:count]:
                        argv += ["--against", one]
                    if has:
                        argv += ["--proposed", NAMED if count else NEW]
                    with self.subTest(kind=kind, ids=count, proposed=has):
                        p = self.tool(*argv)
                        self.assertEqual(p.returncode == 0, (kind, count, has) in allowed,
                                         p.stdout + p.stderr)
