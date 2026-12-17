"""Steps of features/breaker.feature: agentik_relay.triage's circuit breaker, each function called
in a child interpreter (the cut's fork 2). A reproducer is a script tracked in a fixture
repository, run from a detached worktree of it, that records its working folder and exits with
the code it is given. Statement 21.7 reuses the round 2 steps of transitions_steps.py."""

import os
import subprocess

from features.steps import common
from gherkin_run import step

DAY = 86400
REPRO = 'pwd -P >> "$REPRO_LOG"\nexit "$1"\n'

# The child: one call of a triage function; a refusal is returned, never raised.
CALL = """
from agentik_relay import triage as tr
try:
    if a["call"] == "validate":
        got = tr.validate_finding(a["finding"], worktree=a["worktree"])
    elif a["call"] == "s4":
        got = tr.s4_applies_to_task(a["finding"], a["paths"], now=a["now"])
    elif a["call"] == "bound":
        got = tr.is_spec_bound(a["finding"])
    else:
        got = tr.parse_triage_response(json.dumps(a["output"]), context_finding=a["finding"])
    print(json.dumps({"refused": None, "got": got}))
except tr.TriageError as e:
    print(json.dumps({"refused": str(e), "exit_code": e.exit_code}))
"""

FINDINGS = {
    "a failed check": {"failed_check": True},
    "a failed holdout scenario": {"failed_holdout": True},
    "a named criterion": {"criterion": "the login form keeps its input"},
    "a text naming R2.3": {"summary": "breaks R2.3 on a cold start"},
    "a text naming @spec-14.3": {"summary": "the holdout @spec-14.3 reads red"},
    "a text naming proj:R1.2": {"summary": "proj:R1.2 is not met"},
    "a plain text": {"summary": "the button is two pixels off"},
}


def call(ctx, **payload):
    ctx.got = common.child(ctx, CALL, payload)
    return ctx.got


@step(r"a fixture home")
def home(ctx):
    common.fixture(ctx)


@step(r"a fixture home with a detached check worktree of repository (\w+)")
def worktree(ctx, name):
    tmp = common.fixture(ctx)
    repo = os.path.join(tmp, name)
    common.write(os.path.join(repo, "repro.sh"), REPRO)
    git = ["git", "-c", "user.name=builder", "-c", "user.email=builder", "-C", repo]
    subprocess.run(["git", "init", "-q", repo], check=True, env=ctx.env)
    subprocess.run(git + ["add", "repro.sh"], check=True, env=ctx.env)
    subprocess.run(git + ["commit", "-q", "-m", "a reproducer"], check=True, env=ctx.env)
    ctx.worktree = os.path.join(tmp, "check")
    subprocess.run(git + ["worktree", "add", "-q", "--detach", ctx.worktree, "HEAD"], check=True, env=ctx.env)
    ctx.repro_log = os.path.join(tmp, "repro.log")
    ctx.env["REPRO_LOG"] = ctx.repro_log


@step(r"a (S1|S2) finding with a summary and no reproducer or test selector is validated in the worktree")
def no_reproducer(ctx, level):
    call(ctx, call="validate", worktree=ctx.worktree,
         finding={"level": level, "summary": "the parser drops the last line"})


@step(r"the finding is refused for its reproducer")
def refused_reproducer(ctx):
    assert ctx.got["refused"] and "reproducer" in ctx.got["refused"], ctx.got
    assert ctx.got["exit_code"] == 2, ctx.got
    assert not os.path.exists(ctx.repro_log), "a reproducer ran"


@step(r"an? (S1|S2) finding whose reproducer exits (\d+) is validated in the worktree")
def with_reproducer(ctx, level, code):
    """Both levels the statement names: an S2 row kills an exit rule kept for S1 alone (F5 of review 1)."""
    call(ctx, call="validate", worktree=ctx.worktree,
         finding={"level": level, "summary": "the parser drops the last line",
                  "reproducer": ["/bin/sh", "repro.sh", code]})


@step(r"the finding is refused for its exit 0")
def refused_zero(ctx):
    assert ctx.got["refused"] and "exited 0" in ctx.got["refused"], ctx.got


@step(r"the finding is refused as not runnable")
def refused_not_runnable(ctx):
    assert ctx.got["refused"] and "not executable" in ctx.got["refused"], ctx.got


@step(r"the finding is taken with its exit 1")
def taken_one(ctx):
    assert ctx.got["refused"] is None, ctx.got
    assert ctx.got["got"]["reproducer_exit_code"] == 1, ctx.got


@step(r"the reproducer ran once, in the detached check worktree")
def ran_in_worktree(ctx):
    with open(ctx.repro_log) as f:
        assert f.read().splitlines() == [os.path.realpath(ctx.worktree)]


@step(r"an S4 finding on (\S+) made at day (\d+)")
def s4_finding(ctx, path, day):
    ctx.finding = {"level": "S4", "path": path, "created_at": 1700000000 + int(day) * DAY,
                   "summary": "a comment is out of date"}


@step(r"an S4 finding on (\S+) made at day (\d+) expiring at day (\d+)")
def s4_finding_expiring(ctx, path, day, expiry):
    """The finding's own expires_at (F7 of review 2): honoured within 30 days of its date, refused past them."""
    s4_finding(ctx, path, day)
    ctx.finding["expires_at"] = 1700000000 + int(expiry) * DAY


@step(r"a task changing (\S+) asks for the finding at day (\d+(?:\.\d+)?)")
def s4_task(ctx, path, day):
    """A day may carry a fraction: day 30 and 30.5 tell a 30-day expiry from a 31-day one (F4 of review 1)."""
    call(ctx, call="s4", finding=ctx.finding, paths=[path], now=1700000000 + int(float(day) * DAY))


@step(r"the finding (applies|does not apply) to the task")
def s4_applies(ctx, applies):
    assert ctx.got["refused"] is None, ctx.got
    assert ctx.got["got"] is (applies == "applies"), ctx.got


@step(r"the finding is refused for an expiry past 30 days")
def s4_refused_expiry(ctx):
    assert ctx.got["refused"] and "expires_at must lie within 30 days" in ctx.got["refused"], ctx.got


@step(r"a finding with (.+) is read for its binding")
def binding(ctx, what):
    call(ctx, call="bound", finding=dict(FINDINGS[what], level="S2"))


@step(r"the finding is (spec-bound|not bound)")
def bound(ctx, verdict):
    assert ctx.got["refused"] is None, ctx.got
    assert ctx.got["got"] is (verdict == "spec-bound"), ctx.got


@step(r"a finding of a failed check")
def failed_check(ctx):
    ctx.finding = {"level": "S2", "failed_check": True, "summary": "the check reads red"}


@step(r"triage output of level (S\d) with a summary and no criterion field is parsed for the finding")
def triage_output(ctx, level):
    output = {"level": level, "summary": "a small slip"}
    call(ctx, call="triage", output=output, finding=ctx.finding)


@step(r"the triage output is refused as a spec-bound downgrade")
def downgrade_refused(ctx):
    assert ctx.got["refused"] and "spec-bound" in ctx.got["refused"], ctx.got
    assert ctx.got["exit_code"] == 2, ctx.got


@step(r"the triage output is taken")
def triage_taken(ctx):
    assert ctx.got["refused"] is None and ctx.got["got"]["spec_bound"] is True, ctx.got


@step(r"the second resolution reads specification-unmet")
def second_unmet(ctx):
    assert ctx.got["decisions"][1]["state"] == "specification-unmet", ctx.got
    assert len(common.claude_calls(ctx)) == 1, common.claude_calls(ctx)


@step(r"the proposals log holds no line")
def no_line(ctx):
    assert not os.path.exists(ctx.log) or open(ctx.log).read() == "", ctx.log
