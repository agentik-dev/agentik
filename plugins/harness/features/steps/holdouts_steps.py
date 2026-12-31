"""Steps of features/holdouts.feature: spec record 21 over `run_holdouts`, called in a child
interpreter on a fixture product with one holdout suite, and over `agentik-harness milestone
distill` run in a fixture product repository."""

import json
import os

from gherkin_run import step
from features.steps import fixture as fx

DIFF = "expected 1, got 2: THE-ASSERTION-DIFF"
FEATURE = """Feature: blind

  @spec-1.1
  Scenario: passes
    Given a counted run

  @spec-1.2 @wip
  Scenario: fails
    Given a counted run
    Then it fails
"""
STEPS = """import os
from gherkin_run import step

@step(r'a counted run')
def counted(ctx):
    with open(%r, 'a') as fh:
        fh.write('run\\n')

@step(r'it fails')
def fails(ctx):
    assert 1 == 2, %r
"""
RUN = fx.CORE + """from agentik_core import holdouts
try:
    r = holdouts.run_holdouts(sys.argv[1], 'beta', retries=int(sys.argv[3]), gherkin_run=sys.argv[2])
except Exception as e:
    r = {'raised': type(e).__name__, 'message': str(e)}
print(json.dumps(r))
"""


@step(r"a product whose holdout suite for target beta has a passing and a failing scenario")
def suite(ctx):
    chk = fx.repo(ctx, "beta", {"README.md": "beta\n"})
    ctx.runs = os.path.join(ctx.tmp, "runs.log")
    ctx.product = fx.repo(ctx, "proj", {
        "targets/beta/target.yaml": "name: beta\ncheckout: %s\n" % chk,
        "holdouts/beta/blind.feature": FEATURE,
        "holdouts/beta/steps/blind_steps.py": STEPS % (ctx.runs, DIFF)})


@step(r"run_holdouts runs it with (\d+) retr(?:y|ies)")
def run(ctx, retries):
    ctx.p = fx.child(ctx, RUN, ctx.product, os.path.join(fx.TOP, "scripts", "gherkin-run"), retries)
    assert ctx.p.returncode == 0, (ctx.p.returncode, ctx.p.stderr[-1200:])
    ctx.text = ctx.p.stdout.strip().splitlines()[-1]
    ctx.result = json.loads(ctx.text)


@step(r"the result holds only the counts and the failed scenario's spec tag")
def counts_only(ctx):
    r = ctx.result
    assert set(r) == {"ok", "target", "passed", "failed", "total", "failed_tags", "attempts"}, r
    assert (r["ok"], r["passed"], r["failed"], r["total"]) == (False, 1, 1, 2), r
    assert r["failed_tags"] == ["@spec-1.2"], r


@step(r"no part of the assertion's message is in the result or the child's output")
def no_diff(ctx):
    for word in ("THE-ASSERTION-DIFF", "expected 1", "AssertionError", "1 == 2"):
        assert word not in ctx.p.stdout and word not in ctx.p.stderr, word


@step(r"the suite ran (\d+) times?(?:, attempts (\d+))?")
def ran(ctx, times, attempts=None):
    with open(ctx.runs, encoding="utf-8") as fh:
        lines = fh.read().split()
    assert len(lines) == 2 * int(times), len(lines)  # each run counts its two scenarios
    if attempts is not None:
        assert ctx.result.get("attempts") == int(attempts), ctx.result


@step(r"run_holdouts is refused as a usage error, the suite never run")
def refused(ctx):
    assert ctx.result.get("raised") == "HoldoutUsageError", ctx.result
    assert not os.path.exists(ctx.runs), "the suite ran"


@step(r"a product repository whose (STATE.md|DELTA-m1.md|state/snapshot-open.json|state folder) is a symbolic link to a file outside it")
def linked(ctx, which):
    ctx.product = fx.repo(ctx, "proj", {"README.md": "proj\n"})
    ctx.db = os.path.join(ctx.state, "agentik", "state.db")
    os.makedirs(os.path.dirname(ctx.db), exist_ok=True)
    made = fx.child(ctx, fx.CORE + "from agentik_core import state_db\nstate_db.open(sys.argv[1], create=True).close()\n", ctx.db)
    assert made.returncode == 0, made.stderr[-600:]
    outside = os.path.join(ctx.tmp, "outside")
    os.makedirs(outside)
    if which == "state folder":
        ctx.decoy = os.path.join(outside, "snapshot-open.json")
        fx.write(ctx.decoy, "safe\n")
        ctx.link = os.path.join(ctx.product, "state")
        os.symlink(outside, ctx.link)
    else:
        ctx.decoy = fx.write(os.path.join(outside, "decoy"), "safe\n")
        ctx.link = os.path.join(ctx.product, which)
        os.makedirs(os.path.dirname(ctx.link), exist_ok=True)
        os.symlink(ctx.decoy, ctx.link)
    ctx.before = sorted(os.listdir(outside)), os.lstat(ctx.decoy).st_mtime_ns


@step(r"milestone distill 1 runs in it")
def distill(ctx):
    ctx.p = fx.harness(ctx, "milestone", "distill", "1", "--repo", ctx.product, "--db", ctx.db,
                       "--item", "Task [non-spec]", "--json", cwd=ctx.product)
    assert "Traceback" not in ctx.p.stderr, ctx.p.stderr[-1500:]


@step(r"distill is refused naming a symbolic link, and the link and what it points at are unchanged")
def distill_refused(ctx):
    p = ctx.p
    assert p.returncode != 0, (p.returncode, p.stdout[-400:])
    assert "symlink" in (p.stdout + p.stderr).lower() or "symbolic" in (p.stdout + p.stderr).lower(), p.stdout[-400:]
    assert os.path.islink(ctx.link), ctx.link
    outside = os.path.dirname(ctx.decoy)
    assert (sorted(os.listdir(outside)), os.lstat(ctx.decoy).st_mtime_ns) == ctx.before
    with open(ctx.decoy, encoding="utf-8") as fh:
        assert fh.read() == "safe\n"
    for name in ("STATE.md", "DELTA-m1.md", "state/snapshot-open.json"):
        path = os.path.join(ctx.product, name)
        assert path == ctx.link or os.path.dirname(path) == ctx.link or not os.path.lexists(path), name
