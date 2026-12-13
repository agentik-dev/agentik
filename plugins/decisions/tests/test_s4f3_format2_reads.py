"""s4f3-format2-reads (design/packets/s4f3-format2-reads.md): five reads and lint checks of a
format-2 ledger. Rows `r1` to `r5` are the packet's rulings: r1 an area's size counts its ADRs
in prose, r2 a prose decision that holds a marker line, r3 the lint reads each draft with
`accept --preview`'s text checks, r4 `questions` on an imported ledger, r5 a plain `find`
reaches an unnumbered superseded line of the archive; `unchanged` a format-1 ledger. The
project is the made-up spool daemon `spoold`; every folder is made under a temp dir."""

import json
import os

from decisions import adr, adrlog, format2, render
from decisions.common import Refusal
from tests.test_d46_adr_log import make, prose
from tests.test_d48_format2_writes import Base
from tests.test_d65_migrate_import import LEDGER, QUESTIONS, Base as D65Base

# d64's fixture L with its Proposed entry numbered as the question block it names
L = LEDGER.replace("5. **Retry count.**", "7. **Retry count.**")
SENTENCE = "`spoold` writes each spool file to `spool.d/` before the job starts. "
LONG = SENTENCE * 70
MARKED = "Each session reads `spool.conf` first.\n%s\nIt then starts the job." % render.END
TWO = make(20, ["- 20.1 `spoold` MUST queue each job and MAY drop it."], status="proposed",
           area="Queue", title="Jobs are queued")
ONE = make(20, ["- 20.1 `spoold` MUST queue each job."], status="proposed", area="Queue",
           title="Jobs are queued")


class Repo(Base):
    """A temp git repo made by `init --format 2`, its ADRs written and logged by hand."""

    def setUp(self):
        super().setUp()
        self.top = self.repo(drafts={})

    def accepted(self, number, text):
        self.write(os.path.join(self.decisions, "%04d-decision.md" % number), text)
        adrlog.append(os.path.join(self.decisions, adrlog.LOG),
                      adrlog.record("accept", adr.parse(text), text, "2027-03-01"))


class R1AreaSize(Repo):
    """R1: an area's size counts its ADRs in prose, title and decision."""

    def test_r1_a_long_adr_in_prose_is_warned(self):
        self.accepted(20, prose(20, LONG.strip(), area="Spool", title="Spool files are kept"))
        size = len(format2.area_part("Spool", [(20, "Spool files are kept", LONG.strip())])
                   .encode("utf-8"))
        self.assertGreater(size, format2.AREA_LIMIT)
        code, out, err = self.run_cli("render", "--lint")
        self.assertEqual(code, 0, out + err)
        self.assertIn("the area Spool of DECISIONS.md is %s B, past 4,096 B"
                      % "{:,}".format(size), err)
        self.assertEqual([("Spool", size)], format2.area_sizes(adrlog.fold(self.decisions)))


class R2Marker(Repo):
    """R2: a prose decision holding a marker line is refused naming its ADR and the line."""

    def test_r2_render_names_the_adr_and_the_line(self):
        self.accepted(21, prose(21, MARKED, area="Every session", title="Sessions read it"))
        said = self.refused(self.top, "render")
        self.assertIn("ADR 21", said)
        self.assertIn(render.END, said)
        self.assertNotIn("code fence", said)

    def test_r2_accept_names_the_adr_and_the_line(self):
        draft = prose(22, MARKED.replace(render.END, render.BEGIN), area="Every session",
                      title="Sessions read it", status="proposed")
        self.draft(22, draft)
        said = self.refused(self.top, "accept", "22", "--source", "s")
        self.assertIn("ADR 22", said)
        self.assertIn(render.BEGIN, said)

    def test_r2_the_fence_hint_stays(self):
        text = "%s\n```\n%s\n%s\n" % (render.BEGIN, render.END, render.END)
        with self.assertRaises(Refusal) as caught:
            render.one_block(text, "CLAUDE.md", "render")
        self.assertIn("a code fence left open above it", str(caught.exception))


class R3Drafts(Repo):
    """R3: `render --lint` and `--check` read each draft with the text checks of `accept
    --preview`."""

class Imported(D65Base):
    """Fixture L, its Proposed entry numbered 7, before and after `migrate --import`."""

    def setUp(self):
        super().setUp()
        self.build(L, QUESTIONS)


class R4Questions(Imported):
    """R4: `questions` on an imported ledger prints the archive's answered lines and the
    archived ledger's proposed date, as format 1 printed them."""

    def test_r4_text_and_json_as_before_the_import(self):
        before = [self.run_cli("questions", *flag) for flag in ((), ("--json",))]
        self.assertIn("1 open, 2 answered", before[0][1])
        self.assertIn('"proposed": "2026-02-02"', before[1][1])
        self.imported_prose()
        self.assertEqual([self.run_cli("questions", *flag) for flag in ((), ("--json",))],
                         before)

    def test_r4_the_folder_answered_lines_count_too(self):
        self.imported_prose()
        with open(self.path("decisions", "answered.md"), "w", encoding="utf-8") as handle:
            handle.write("- 9. Purge age: a week (2026-03-01; the owner)\n")
        code, out, err = self.run_cli("questions", "--json")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(json.loads(out)["repos"][0]["answered"], 3)


class R5Find(Imported):
    """R5: a plain `find` reaches the archive's unnumbered superseded line."""

    def test_r5_plain_find_prints_the_line(self):
        self.imported_prose()
        line = "- A daily purge: lapsed with entry 2, 2026-01-03."
        self.assertEqual(self.run_cli("find", "purge"),
                         (0, "L27 %s (legacy)\n" % line[2:], ""))
        self.assertEqual(self.run_cli("find", "--log", "purge"),
                         (0, "decisions/archive/DECISIONS.md:27: %s\n" % line, ""))


class Unchanged(Imported):
    """A format-1 ledger's lint, `questions` and `find` print what they printed at the pin."""

    def test_unchanged_format1_reads(self):
        self.write("CLAUDE.md", "# spoold\n\n%s\n%s\n" % (render.BEGIN, render.END))
        code, out, _err = self.run_cli("render", "--lint")
        self.assertEqual((code, out), (0, (
            "render: the block for CLAUDE.md is 466 B; it is loaded on every turn\nrender: "
            "CLAUDE.md loads 406 B, comments aside and imports included; the ceiling for a "
            "repo's file is 3,072 B\n")))
        self.assertEqual(self.run_cli("questions"), (0, (
            "== spoold  1 open, 2 answered, 0 decided without asking\n7  unreadable  Retry "
            "count  recommended: Once; proposed 2026-02-02; no base line, or more than one\n"),
            ""))
        self.assertEqual(self.run_cli("find", "purge"), (
            0, "- A daily purge: lapsed with entry 2, 2026-01-03. (Superseded)\n", ""))
        self.assertEqual(self.run_cli("find", "retry"), (0, "7 Retry count (Proposed)\n", ""))
