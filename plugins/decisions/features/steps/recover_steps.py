"""Steps of features/recover.feature: a journal of row qa3-decisions-recovery's shape whose
write stopped after the commit marker (the journal in place, its one file already holding the
bytes it names) and before its drafts were removed; `render --repair` at a pseudo-terminal."""

import hashlib
import json
import os
import sys

from gherkin_run import step
from tests.test_d48_format2_writes import PROSE_ADR3, PROSE_ADR5

fx = sys.modules["gherkin_steps__fixture"]
SCHEMA = "agentik.decisions.journal/1"     # recover.SCHEMA, written as a journal holds it
JOURNAL = ".new.journal"                   # recover.NAME, beside the records folder's lock


def sha(path):
    return hashlib.sha256(fx.read(path)).hexdigest()


@step(r"a repository holding a format-2 ledger with drafts 3 and 5, committed")
def repo(ctx):
    ctx.repo = os.path.realpath(ctx.home.repo("north", {3: PROSE_ADR3, 5: PROSE_ADR5}))


@step(r"a journal of a batch over drafts 3 and 5, written and its file replaced, its drafts "
      r"not removed")
def journal(ctx):
    proposed = os.path.join(ctx.repo, "decisions", "proposed")
    ctx.drafts = [os.path.join(proposed, "%04d-draft.md" % n) for n in (3, 5)]
    ctx.view = os.path.join(ctx.repo, "DECISIONS.md")
    ctx.view_bytes = fx.read(ctx.view)
    ctx.journal = os.path.join(ctx.repo, JOURNAL)
    fx.write(ctx.journal, json.dumps({
        "schema": SCHEMA, "pid": 4242,
        "files": [{"target": ctx.view, "temp": os.path.join(ctx.repo, ".decisions-stopped"),
                   "sha256": sha(ctx.view)}],
        "removes": [{"path": path, "sha256": sha(path)} for path in ctx.drafts]}) + "\n")


@step(r"render --repair runs at a terminal and the code is typed")
def repair(ctx):
    home = ctx.home
    ctx.r = home.at_terminal(home.tool("render", "--repair"), ctx.repo)


@step(r"it exits 0 naming each draft's removal")
def repaired(ctx):
    r = ctx.r
    assert r["exit"] == 0, ("exit", r["exit"], r["stdout"][-400:], r["stderr"][-600:],
                            r["terminal"][-300:])
    for path in ctx.drafts:
        assert os.path.basename(path) in r["stdout"], ("the removal is not named", path,
                                                       r["stdout"][-600:])


@step(r"the batch's drafts are gone")
def drafts_gone(ctx):
    left = [path for path in ctx.drafts if os.path.lexists(path)]
    assert not left, ("drafts left", left)


@step(r"the journal is gone")
def journal_gone(ctx):
    assert not os.path.lexists(ctx.journal), "the journal stays"


@step(r"the ledger's view holds the bytes the journal names")
def view_kept(ctx):
    assert fx.read(ctx.view) == ctx.view_bytes, "the view changed"
