"""Steps of features/propose.feature: the made-up spool daemon's format-2 ledger of
tests/test_d48_format2_writes.py, its repository with a linked worktree."""

import os
import re
import sys

from gherkin_run import step
from tests.test_d48_format2_writes import PROSE_ADR3, PROSE_ADR5, PROSE_ADR10

fx = sys.modules["gherkin_steps__fixture"]
DRAFTS = {3: PROSE_ADR3, 5: PROSE_ADR5, 10: PROSE_ADR10}
TITLE = "Queue limits come from the config file"


@step(r"a repository holding a format-2 ledger with draft (\d+), committed")
def format2_repo(ctx, number):
    number = int(number)
    ctx.repo = ctx.home.repo("spoold", {number: DRAFTS[number]})


@step(r"a linked worktree of it on the branch (\w+)")
def linked(ctx, branch):
    ctx.worktree = os.path.join(ctx.home.repos, "spoold-" + branch)
    ctx.home.git(ctx.repo, "worktree", "add", "-q", "-b", branch, ctx.worktree)
    ctx.main_before = fx.snapshot(ctx.repo, skip=(".git",))
    ctx.worktree_before = fx.snapshot(ctx.worktree)


@step(r"propose runs in the linked worktree with a title and an area")
def propose(ctx):
    ctx.p = ctx.home.run(["propose", "--title", TITLE, "--area", "Queue"], ctx.worktree)


@step(r"it exits 0 and prints a draft's path in the worktree's decisions/proposed/")
def proposed(ctx):
    p = ctx.p
    assert p.returncode == 0, ("exit", p.returncode, p.stdout[-600:], p.stderr[-600:])
    names = re.findall(r"decisions/proposed/(\d{4}-[^\s]+\.md)", p.stdout)
    assert names, ("no draft's path printed", p.stdout[-600:])
    ctx.draft = os.path.join(ctx.worktree, "decisions", "proposed", names[0])


@step(r"that draft is in the worktree and holds the title")
def draft_there(ctx):
    assert os.path.isfile(ctx.draft), ("no draft at", ctx.draft)
    assert TITLE in fx.read(ctx.draft).decode("utf-8"), "the draft lacks its title"
    name = os.path.basename(ctx.draft)
    assert not os.path.exists(os.path.join(ctx.repo, "decisions", "proposed", name)), \
        "the draft is in the main checkout too"


@step(r"accept runs in the linked worktree as (.+)")
def accept(ctx, form):
    ctx.p = ctx.home.run(["accept"] + form.split(), ctx.worktree)


@step(r"it exits 2 naming a linked worktree")
def refused(ctx):
    p = ctx.p
    assert p.returncode == 2, ("exit", p.returncode, p.stdout[-600:], p.stderr[-600:])
    assert "a linked worktree" in fx.said(p), ("the refusal names no linked worktree",
                                               fx.said(p)[-600:])


@step(r"the main checkout's tree is unchanged")
def main_unchanged(ctx):
    found = fx.changed(ctx.main_before, fx.snapshot(ctx.repo, skip=(".git",)))
    assert not found, ("the main checkout changed", found)


@step(r"the worktree's tree is unchanged")
def worktree_unchanged(ctx):
    found = fx.changed(ctx.worktree_before, fx.snapshot(ctx.worktree))
    assert not found, ("the worktree changed", found)
