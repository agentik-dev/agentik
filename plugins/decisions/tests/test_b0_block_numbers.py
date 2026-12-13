"""b0-block-numbers (design/packets/b0-block-numbers.md): in the block's Every session part and
in the tree's folder file, an ADR in prose's decision follows its number and title, as format
1 writes `N. **Title.** text`. Row r1 is the ruling; `unchanged` holds the block and the
tree's file of a ledger with no prose ADR to the pin's; `check` runs `render` then
`render --check`. The project is the made-up print daemon `spoold`; every folder is made under
a temp dir."""

import os
import unittest

from decisions import format2
from tests.test_a2_prose_views import P22, PROSE, STATEMENTS, Ledger
from tests.test_d46_adr_log import prose
from tests.test_d48_format2_writes import FRONT, Base, git

AREAS = "---\nformat: 2\nblock: areas\n---\n"
P26 = "Each session logs each job it starts.\n\nThe log names the job's number."
P27 = "- Each session reads `spool.conf`.\n- Each session reads `spool.d/`."
P28 = "Each session of the tree names its spool files by number"
TWO = [(26, prose(26, P26, area="Every session", title="Sessions log their jobs"), "accept"),
       (27, prose(27, P27, area="Every session", title="Sessions read two places?"), "accept"),
       (28, prose(28, P28, area="Every session of the tree", title="Numbered files."),
        "accept")]


class Prose(Ledger):
    """Statements of each kind, then the ADRs in prose of a2 and three more."""

    ENTRIES = STATEMENTS + PROSE + TWO


class R1Numbers(Prose):
    """R1: the number and title precede each decision; number order and one blank line
    between parts are kept."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r1_a_decision_stays_verbatim", "test_r1_by_areas_the_block_numbers_too")

    def test_r1_by_areas_the_block_numbers_too(self):
        self.assertEqual(format2.block_lines(AREAS, self.state())[0],
                         format2.block_lines(FRONT, self.state())[0])

    def test_r1_a_decision_stays_verbatim(self):
        every = "\n".join(format2.block_lines(FRONT, self.state())[0])
        for text in (P22, P26, P27):
            self.assertIn(text, every)


def pin_every(found, area):
    """`format2._every` as at the pin, 933402b."""
    lines = []
    for name, items, prose_adrs in found:
        if name.casefold() == area.casefold():
            lines += ["- %s %s" % item for item in items]
            for _number, _title, decision in prose_adrs:
                lines += [""] if lines else []
                lines.append(decision)
    return lines


def outputs(state):
    """The block's lines, plain and by areas, and the tree's file's lines of `state`."""
    return [format2.block_lines(FRONT, state), format2.block_lines(AREAS, state),
            format2.View(FRONT, state).tree_lines]


# The sha256 of `repr(outputs(...))` on `STATEMENTS` at the pin, 933402b.
PIN_DIGEST = "c04456f236a2f9297937c0a71bd37ba6edae502e122777bfe35c8d0de0811cfb"


class Unchanged(Ledger):
    """On a ledger with no prose ADR, the block and the tree's file are the pin's."""

class Check(Base):
    """Row 3: `render --check` after `render` exits 0 with an Every session prose ADR."""

    def rendered(self):
        """`render` on a repo with one Every session prose ADR: (its number, the block)."""
        repo = self.repo(drafts={})
        git(repo, "config", "user.name", "t")
        self.ok("propose", "--title", "Sessions read the config file", "--area", "Every session")
        folder = os.path.join(self.decisions, "proposed")
        path = os.path.join(folder, sorted(os.listdir(folder))[-1])
        number = int(path.rsplit("/", 1)[1][:4])
        self.write(path, self.read(path).replace(format2.PROSE_PLACEHOLDER, P22))
        self.ok("accept", str(number), "--source", "the owner")
        self.ok("render")
        return number, self.read(os.path.join(repo, "CLAUDE.md"))

    def test_check_after_render(self):
        _number, block = self.rendered()
        self.assertIn(P22, block)
        self.ok("render", "--check")

    def test_r1_the_rendered_block_numbers_the_decision(self):
        number, block = self.rendered()
        self.assertIn("\n%d. **Sessions read the config file.** %s\n" % (number, P22), block)


if __name__ == "__main__":
    unittest.main()
