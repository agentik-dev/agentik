"""Legacy ADR, migration and release fixtures for the format-2 tests."""

import os

from decisions import adr, adrlog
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


DATE = "2026-12-09"


class ImportedLedger(D65Base):
    """Fixture L imported, committed and available for log edits."""

    def converted_setup(self):
        """Fixture L imported and committed, so a linked worktree holds the import."""
        self.build(claude=True)
        self.imported()
        git(self.repo, "add", "DECISIONS.md", "CLAUDE.md", "decisions")
        git(self.repo, "commit", "-q", "-m", "import")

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


RELEASE_SOURCE = "the owner's batch"
DAY = "2027-04-01"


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
