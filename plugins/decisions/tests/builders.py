"""c2 R2: the shared test bases that the files leaving at c3 defined (d67a, d67b, d67c, b1
and b2), so that deleting those files breaks no import. The leaving files import them back
from here; a name two of them defined is renamed here, and each imports it back under its own
name."""

import os
import shutil

from decisions import adr, adrlog
from tests.test_d48_format2_writes import on_day
from tests.test_d64_migrate_plan import git
from tests.test_d65_migrate_import import Base as D65Base


# The conversion fixture of d67a (c2 R2: moved from test_d67a_coverage_draft.py)
# ADR 2's statement 2.0, as d64's fixture writes entry 2, cut by `ledger.sentences`
SENTENCE1 = ("The daemon keeps three limits: (1) at most ten jobs queued; (2) at most one "
             "printer per job; (3) no job older than a day.")
SENTENCE2 = "Each limit is a setting."
TAIL = "(2026-01-03; the owner; amended 2026-02-01, the review; amended 2026-03-01, the owner)"
FRONT = ("---\nadr: 2\ntitle: Three limits\nstatus: proposed\narea: Build\ndate: 2026-01-03\n"
         "source: the owner; amended 2026-02-01, the review; amended 2026-03-01, the owner\n"
         "---\n# ADR 2: Three limits\n\n## Context\n%s\n\n" % TAIL)
D2_NAME = "0002-three-limits.md"
D2 = FRONT + (
    "## Decision\n"
    "- 2.1 `spoold` MUST queue at most ten jobs, as `queue_max` sets.\n"
    "- 2.2 `spoold` MUST give a job at most one printer, as `printers_max` sets.\n"
    "- 2.3 `spoold` MUST drop a job older than a day, as `age_max` sets.\n\n"
    "## Consequences\n\n"
    "## Coverage\n"
    "- 2.1 to 2.3: %s\n"
    "- dropped (restates the settings file): %s\n" % (SENTENCE1, SENTENCE2))
OWN = ("---\nadr: 9\ntitle: Limits as set\nstatus: proposed\narea: Build\ndate: 2026-12-01\n"
       "---\n# ADR 9: Limits as set\n\n## Context\nThe limits move to a file.\n\n"
       "## Decision\n- 9.1 `spoold` MUST read its limits from `spoold.conf`.\n\n"
       "## Consequences\n%s")


class D67aBase(D65Base):
    """Fixture L imported, with a CLAUDE.md block, and committed; D2 and its writer."""

    D2, D2_NAME = D2, D2_NAME

    def converted_setup(self):
        """Fixture L imported and committed, so a linked worktree holds the import."""
        self.build(claude=True)
        self.imported()
        git(self.repo, "add", "DECISIONS.md", "CLAUDE.md", "decisions")
        git(self.repo, "commit", "-q", "-m", "import")

    def write_d2(self, text=None):
        """Draft D2, or `text`, at `decisions/proposed/0002-three-limits.md`."""
        os.makedirs(self.path("decisions", "proposed"), exist_ok=True)
        self.write(os.path.join("decisions", "proposed", D2_NAME), D2 if text is None else text)
        return self.path("decisions", "proposed", D2_NAME)


# The convert log's base of d67b (c2 R2: moved from test_d67b_convert_log.py)
DATE = "2026-12-09"
CONVERT_SOURCE = "the owner's conversion"


class D67bBase(D67aBase):
    """Fixture L imported and committed, and the hand conversion."""

    def name_of(self, number):
        return next(n for n in sorted(os.listdir(self.path("decisions")))
                    if n.startswith("%04d-" % number))

    def by_hand(self, number, draft=None, change=None, render=True):
        """Convert imported ADR `number` by hand from its draft in `proposed/` (or `draft`,
        written there first); the convert line appended, as `adrlog.record` writes it, or as
        `change` makes it from that, then `render` unless `render` is false."""
        name = self.name_of(number)
        place = os.path.join("decisions", "proposed", name)
        if draft is not None:
            os.makedirs(self.path("decisions", "proposed"), exist_ok=True)
            self.write(place, draft)
        text = self.read(place).decode("utf-8")
        text = adr.with_status(text, "accepted" if adr.parse(text).adds else "superseded")
        self.write(os.path.join("decisions", name), text)
        os.remove(self.path(place))
        event = adrlog.record("convert", adr.parse(text), text, DATE, CONVERT_SOURCE)
        if change is not None:
            event = change(event)
        adrlog.append(self.path("decisions", adrlog.LOG), event)
        if render:
            code, out, err = self.run_cli("render")
            self.assertEqual(code, 0, out + err)
        return event

    def converted_2(self):
        self.converted_setup()
        self.write_d2()
        return self.by_hand(2)

    def append(self, event):
        adrlog.append(self.path("decisions", adrlog.LOG), event)

    def set_line(self, index, event):
        """The log's line at `index`, from 0, set to `event`."""
        lines = self.read("decisions", adrlog.LOG).decode("utf-8").splitlines()
        lines[index] = adrlog.line(event)
        with open(self.path("decisions", adrlog.LOG), "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")

    def one_problem(self):
        lines = self.check(1)
        self.assertEqual(len(lines), 1, lines)
        return lines[0]


# The coverage rows of d67c (c2 R2: moved from test_d67c_convert.py)
# The coverage rows of D2, as d67a writes them
ROWS = "- 2.1 to 2.3: %s\n- dropped (restates the settings file): %s\n" % (SENTENCE1,
                                                                          SENTENCE2)


def with_rows(rows):
    """D2 with its coverage rows replaced by `rows`."""
    return D2.replace(ROWS, rows)


class D67cBase(D67aBase):
    """Fixture L imported and committed; `convert` and its refusals."""

    def setUp(self):
        on_day(self)               # s4f5 R2: the log's dates are one fixed day
        super().setUp()

    def preview_refused(self, text=None, *names):
        """`convert 2 --preview` on draft `text` (none written when `text` is False): exit
        2, nothing written, each of `names` in the refusal."""
        self.converted_setup()
        if text is not False:
            self.write_d2(text)
        said = self.refused("convert", "2", "--preview")
        for word in names:
            self.assertIn(word, said)
        self.assertIn("nothing written", said)
        return said

    def fresh(self):
        """The repo removed, so that one test builds fixture L again."""
        os.chdir(self.tmp)
        shutil.rmtree(self.repo)


FEATURE = "@milestone-0\nFeature: Limits\n\n  Scenario: A job waits\n    Then the job waits\n"


RELEASE_SOURCE = "the owner's batch"
DAY = "2027-04-01"


def text_of(number):
    """The made-up prose of ADR `number`."""
    return "`spoold` keeps decision %d as one paragraph." % number


def by_hand(folder, number, text, status, date=DAY):
    """ADR `number`'s file in `folder` with `text` as its decision and no coverage section,
    as the release writes it, and its release line appended; the line is returned."""
    path = os.path.join(folder, next(n for n in sorted(os.listdir(folder))
                                     if n.startswith("%04d-" % number)))
    with open(path, encoding="utf-8") as handle:
        old = handle.read()
    head, rest = old.split("\n## Decision\n", 1)
    tail = rest[rest.index("\n## Consequences\n"):]
    tail = tail.split("\n## Coverage\n", 1)[0] + ("\n" if "\n## Coverage\n" in tail else "")
    new = "%s\n## Decision\n%s\n%s" % (head, text, tail)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(new)
    event = {"event": "release", "adr": number, "date": date, "digest": adr.digest(new),
             "status": status, "source": RELEASE_SOURCE}
    adrlog.append(os.path.join(folder, adrlog.LOG), event)
    return event
