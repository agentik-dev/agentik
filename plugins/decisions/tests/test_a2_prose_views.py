"""a2-prose-views (design/packets/a2-prose-views.md): `DECISIONS.md`, the block, `show`,
`find` and `log` read ADRs in prose. Rows r1 to r4 are the packet's rulings: r1 the live
view, r2 the block, r3 `show` and `find`, r4 `log` and `accept --preview`. The flow case runs
`propose`, `accept` and `render` in a temp git repo; `Unchanged` holds the bytes of a ledger
with no prose ADR to those printed at the pin. The project is the made-up print daemon
`spoold`; every folder is made under a temp dir."""

import io
import os

import decisions
from decisions import adrlog, format2
from tests.test_d46_adr_log import ADR3, ADR5, ADR9, ADR11, ADR12, P11, P12, P3, P5, P9,\
    Folder, in_prose, make, name, prose
from tests.test_d48_format2_writes import FRONT, Base, git

S61 = "Every session MUST read `spool.conf` before it starts a job."
ADR6 = make(6, ["- 6.1 " + S61], area="Every session", title="Sessions read the config")
S141 = "`spoold` MUST hold at most `max_jobs` jobs, queued or running. (replaces 11.1)"
ADR14 = make(14, ["- 14.1 " + S141], area="Queue", title="Running jobs count")
S251 = "Every session of the tree MUST keep `spool.d/` sorted."
ADR15 = make(15, ["- 15.1 " + S251], area="Every session of the tree", title="Sorted")
# Statements of each kind: adds, rewords (11.1), replaces (14.1), retires and unbuilt (9),
# rejected (12), Every session (6) and the tree's (15)
STATEMENTS = [(3, ADR3.replace("superseded", "accepted"), "accept"), (5, ADR5, "accept"),
              (6, ADR6, "accept"), (9, ADR9, "accept"), (11, ADR11, "accept"),
              (12, ADR12, "reject"), (14, ADR14, "accept"), (15, ADR15, "accept")]
DRAFT = make(16, ["- 16.1 `spoold` MUST log each refused job.", "- retires 14.1"],
             status="proposed", area="Queue", title="Refusals are logged")

P20 = "`spoold` keeps each job's spool file until the job ends.\n\nA reader acts on it."
P21 = "Each session reads `spool.conf` before it starts a job."
P22 = "Each session reads `spool.conf` and `spool.d/` before it starts a job."
P23 = "`spoold` names each spool file by its job's number."
P24 = "`spoold` names each spool file by its owner."
P25 = "Each session of the tree keeps `spool.d/` free of temp files."
PROSE = [(20, prose(20, P20, title="Spool files are kept"), "accept"),
         (21, prose(21, P21, area="Every session", title="Sessions read the config file",
                    status="superseded"), "accept"),
         (22, prose(22, P22, area="Every session", title="Sessions read both config places",
                    supersedes="21"), "accept"),
         (23, prose(23, P23, area="Spool", title="Spool files are numbered"), "accept"),
         (24, prose(24, P24, area="Spool", title="Spool files are named", status="rejected"),
          "reject"),
         (25, prose(25, P25, area="Every session of the tree", title="No temp files"),
          "accept")]


class Ledger(Folder):
    """A ledger beside its folder: `STATEMENTS`, then (in `Mixed`) `PROSE`."""

    ENTRIES = STATEMENTS

    def entries(self):
        """c2 R1: `ENTRIES`, each of `STATEMENTS` in its prose form where `in_prose`."""
        if not in_prose(self):
            return self.ENTRIES
        twin = {entry[0]: entry for entry in STATEMENTS_PROSE}
        return [twin.get(number, (number, text, event)) if (number, text, event) in STATEMENTS
                else (number, text, event) for number, text, event in self.ENTRIES]

    def setUp(self):
        super().setUp()
        for number, text, event in self.entries():
            self.put(name(number), text)
            self.log(number, text, event)
        self.ledger = os.path.join(self.tmp, "DECISIONS.md")
        with open(self.ledger, "w", encoding="utf-8") as handle:
            handle.write(FRONT)

    def state(self):
        return adrlog.fold(self.folder)

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        code = decisions.main(["--no-input", argv[0], "--ledger", self.ledger] + list(argv[1:]),
                              out=out, err=err)
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        return out.getvalue()


class Mixed(Ledger):

    ENTRIES = STATEMENTS + PROSE


# c2 R3: `STATEMENTS` in prose: each ADR's number, title, status and area, and its sentences
# in prose. Only 11 supersedes 5, since the statuses stay those of the operation form: 3 and
# 11 stay accepted there. `STATEMENTS_OPS` is the operation form under its explicit name, and
# `Ledger` keeps it while a statement test reads it
STATEMENTS_OPS = STATEMENTS
STATEMENTS_PROSE = [
    (3, prose(3, P3), "accept"),
    (5, prose(5, P5, status="superseded", area="Queue"), "accept"),
    (6, prose(6, "Every session reads `spool.conf` before it starts a job.",
              area="Every session", title="Sessions read the config"), "accept"),
    (9, prose(9, P9, title="Diagnostics go through the admin socket"), "accept"),
    (11, prose(11, P11, area="Queue", supersedes="5"), "accept"),
    (12, prose(12, P12, status="rejected", supersedes="9"), "reject"),
    (14, prose(14, "`spoold` holds at most `max_jobs` jobs, queued or running.", area="Queue",
               title="Running jobs count"), "accept"),
    (15, prose(15, "Each session of the tree keeps `spool.d/` sorted.",
               area="Every session of the tree", title="Sorted"), "accept")]


class AllProse(Ledger):
    """c2 R3: `Mixed` in prose."""
    ENTRIES = STATEMENTS_PROSE + PROSE


class R1LiveView(Mixed):
    """R1: each prose ADR in force under its area's heading, after the statements."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r1_the_order_of_areas_is_kept",)

    def test_r1_the_order_of_areas_is_kept(self):
        view = format2.live_view(FRONT, self.state())
        heads = [line for line in view.split("\n") if line.startswith("### ")]
        self.assertEqual(heads, ["### Every session", "### Every session of the tree",
                                 "### Queue", "### Spool", "### Transport"])


class R2Block(Mixed):
    """R2: the Every session decisions verbatim; a line for each other prose ADR."""

class R3ShowFind(Mixed):
    """R3: `show N`, `show --area`, bare `show` and `find` read prose ADRs."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r3_show_area", "test_r3_show_n")

    def test_r3_show_n(self):
        self.assertEqual(self.cli("show", "20"),
                         "ADR 20: Spool files are kept (Transport; accepted)\n%s\n" % P20)
        self.assertEqual(self.cli("show", "21"), "ADR 21: Sessions read the config file "
                         "(Every session; superseded by ADR 22)\n%s\n" % P21)
        self.assertEqual(self.cli("show", "24"),
                         "ADR 24: Spool files are named (Spool; rejected)\n%s\n" % P24)

    def test_r3_show_area(self):
        self.assertEqual(self.cli("show", "--area", "spool"),
                         "### Spool\n\n#### ADR 23: Spool files are numbered\n\n%s\n" % P23)
        bare = self.cli("show")
        self.assertIn("#### ADR 20: Spool files are kept\n\n%s\n" % P20, bare)
        self.assertNotIn(P21, bare)

class R4Log(Mixed):
    """R4: the accept line's `supersedes` in `log`, `log N` and `accept --preview`."""
    # c2 R1: the prose tests, on the prose form of the shared fixture
    PROSE = ("test_r4_log", "test_r4_log_n")

    def test_r4_log(self):
        lines = self.cli("log").splitlines()
        self.assertIn("2027-03-01 accept ADR 22 Sessions read both config places: "
                      "supersedes 21", lines)
        self.assertIn("2027-03-01 accept ADR 20 Spool files are kept", lines)

    def test_r4_log_n(self):
        self.assertEqual(self.cli("log", "21"), "2027-03-01 accept ADR 21 Sessions read the "
                         "config file\n2027-03-01 accept ADR 22 Sessions read both config "
                         "places: supersedes 21\n")
        self.assertEqual(self.cli("log", "22"), "2027-03-01 accept ADR 22 Sessions read both "
                         "config places: supersedes 21\n")

class Flow(Base):
    """Row 2: two prose ADRs, the second superseding the first, then `render`."""

    def proposed(self, title, text, supersedes=None):
        self.ok("propose", "--title", title, "--area", "Every session")
        folder = os.path.join(self.decisions, "proposed")
        path = os.path.join(folder, sorted(os.listdir(folder))[-1])
        draft = self.read(path)
        number = int(path.rsplit("/", 1)[1][:4])
        draft = draft.replace(format2.PROSE_PLACEHOLDER, text)
        if supersedes is not None:
            draft = draft.replace("\n---\n# ADR", "\nsupersedes: %d\n---\n# ADR" % supersedes)
        self.write(path, draft)
        return number

    def test_flow_render_holds_the_second(self):
        repo = self.repo(drafts={})
        git(repo, "config", "user.name", "t")
        first = self.proposed("Sessions read the config file", P21)
        self.ok("accept", str(first), "--source", "the owner")
        second = self.proposed("Sessions read both config places", P22, supersedes=first)
        # R4: `accept --preview` prints the key
        self.assertIn("\n  supersedes %d\n" % first, self.ok("accept", str(second), "--preview"))
        self.ok("accept", str(second), "--source", "the owner")
        self.ok("render")
        view = self.read(os.path.join(repo, "DECISIONS.md"))
        block = self.read(os.path.join(repo, "CLAUDE.md"))
        for text in (view, block):
            self.assertIn(P22, text)
            self.assertNotIn(P21, text)
        self.assertIn("#### ADR %d: Sessions read both config places" % second, view)
        self.ok("render", "--check")


def unchanged_bytes(case):
    """What the verbs write and print on `case`'s ledger, which holds no prose ADR."""
    state = case.state()
    said = [format2.live_view(FRONT, state),
            repr(format2.block_lines(FRONT, state)),
            repr(format2.block_lines("---\nformat: 2\nblock: areas\n---\n", state)),
            repr(format2.View(FRONT, state).tree_lines),
            repr([area.name for area in format2.View(FRONT, state).areas])]
    for argv in (("show",), ("show", "3", "5", "6", "9", "11", "12", "14", "15"),
                 ("show", "--full", "11"), ("show", "--area", "queue"), ("find", "spoold"),
                 ("find", "admin"), ("log",), ("log", "11"), ("log", "5.1"), ("log", "3"),
                 ("log", "--area", "Queue")):
        said.append(case.cli(*argv))
    case.put("proposed/0016-draft.md", DRAFT)
    said.append(format2.batch_text(format2.Batch(case.ledger, [16], "accept",
                                                 "2027-03-02"), ()))
    return "\x00".join(said)


# The sha256 of `unchanged_bytes` at the pin, 950289a, before any ruling of this packet.
PIN_DIGEST = "e296016cb002908e100d4a26e480848b50898027d612712e95bd8ed4d69d607f"


class Unchanged(Ledger):
    """On a ledger with no prose ADR, every byte these verbs write or print is the pin's."""
