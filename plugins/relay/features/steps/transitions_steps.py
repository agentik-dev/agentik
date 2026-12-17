"""Steps of features/transitions.feature: the rate-limit wake of agentik_relay.transitions and
round 2's spec proposal of agentik_relay.triage, each called in a child interpreter (the cut's
fork 2). A proposal call runs the stub `claude`, which records its arguments and answers a fixed
JSON; the child appends a proposal line to the fixture's proposals log only when one was written.
No verb of the relay reaches these functions at the base, so the restart is the child's second
start over the same log (the row's open line on 19.21)."""

import json
import os

from features.steps import common
from gherkin_run import step

ANSWERS = {"a written proposal": {"proposal_written": True, "proposal_id": "P-1", "summary": "written"},
           "no written proposal": {"proposal_written": False, "summary": "none written"}}

# The child: one engine, a rate limit, then the next move at each probe clock.
ENGINE = """
from agentik_relay import transitions as t
s = t.apply(t.State(clock=a["clock"]), t.RateLimit("window", reset=a["reset"]))
moves = {}
for c in a["probes"]:
    moves[str(c)] = type(t.step(t.apply(s, t.Tick(c)))).__name__
print(json.dumps({"mode": s.mode, "wake_at": s.wake_at, "moves": moves}))
"""

# The child: round 2's end resolved `a["times"]` times for one item over the proposals log, as a
# service would after each start: the log read first, the call made through the stub claude.
ROUND2 = """
import subprocess
from agentik_relay import triage as tr
log = a["log"]
def logged():
    out = {}
    try:
        with open(log) as f:
            for line in f:
                row = json.loads(line)
                out[row["digest"]] = row["proposal_id"]
    except FileNotFoundError:
        pass
    return out
def runner(digest, finding):
    p = subprocess.run(["claude", "-p", "--output-format", "json", "spec-raise " + digest],
                       capture_output=True, text=True, check=True)
    return p.stdout
made, seen, got = a.get("made", 0), set(), []
if a.get("digest_seen"):                     # a resolution before this run already took the digest
    seen.add(tr.triage_digest(a["repo"], a["item"], "spec_raise", 2, a["sha"]))
for _ in range(a["times"]):
    d = tr.resolve_round2_spec_unmet(a["finding"], repo=a["repo"], item_key=a["item"],
                                     branch_sha=a["sha"], proposal_calls_made=made,
                                     existing_digests=frozenset(seen), logged_proposals=logged(),
                                     proposal_runner=runner)
    if d.spawned:
        made += 1
    if d.spawned and d.proposal_written:
        with open(log, "a") as f:
            f.write(json.dumps({"digest": d.digest, "proposal_id": d.proposal_id}) + "\\n")
    seen.add(d.digest)
    got.append({"state": d.state, "digest": d.digest, "spawned": d.spawned,
                "reconciled": d.reconciled, "proposal_id": d.proposal_id})
key = tr.triage_digest(a["repo"], a["item"], "spec_raise", 2, a["sha"])
print(json.dumps({"decisions": got, "key": key}))
"""

DIGEST = """
from agentik_relay import triage as tr
print(json.dumps(tr.triage_digest(a["repo"], a["item"], "spec_raise", 2, a["sha"])))
"""


@step(r"the engine running at clock (\d+)")
def engine(ctx, clock):
    common.fixture(ctx)
    ctx.clock = int(clock)


@step(r"a window rate limit with its reset at (\d+) reaches the engine")
def rate_limit(ctx, reset):
    ctx.reset = int(reset)


def engine_after(ctx, probes):
    return common.child(ctx, ENGINE, {"clock": ctx.clock, "reset": ctx.reset, "probes": probes})


@step(r"the engine is paused with its wake at (\d+)")
def paused(ctx, wake):
    got = engine_after(ctx, [])
    assert got["mode"] == "paused", got
    assert got["wake_at"] == int(wake), got


@step(r"the engine's next move at clock (\d+) is no wake")
def no_wake(ctx, clock):
    got = engine_after(ctx, [int(clock)])
    assert got["moves"][clock] != "Wake", got


@step(r"the engine's next move at clock (\d+) is the wake")
def wake(ctx, clock):
    got = engine_after(ctx, [int(clock)])
    assert got["moves"][clock] == "Wake", got


@step(r"a fixture home with a stub claude that answers (a written proposal|no written proposal)")
def stub(ctx, answer):
    tmp = common.fixture(ctx)
    ctx.written = ANSWERS[answer]["proposal_written"]
    answer = common.write(os.path.join(tmp, "answer.json"), json.dumps(ANSWERS[answer]))
    common.stub_claude(ctx, 'cat "%s"' % answer)
    ctx.log = os.path.join(tmp, "proposals.jsonl")


@step(r"work item (\w+) of repository (\w+) at round 2 with an unmet spec-bound criterion")
def item(ctx, name, repo):
    ctx.args = {"repo": repo, "item": name, "sha": "0123456789abcdef0123456789abcdef01234567",
                "log": ctx.log, "finding": {"level": "S2", "criterion": "R1.2",
                                            "summary": "the criterion is unmet at round 2"}}


def digest(ctx):
    return common.child(ctx, DIGEST, ctx.args)


@step(r"the proposals log already holds a proposal for the item's spec_raise triage digest")
def logged(ctx):
    common.write(ctx.log, json.dumps({"digest": digest(ctx), "proposal_id": "P-0"}) + "\n")


@step(r"round 2's end is resolved twice for work item \w+")
def twice(ctx):
    ctx.got = common.child(ctx, ROUND2, dict(ctx.args, times=2))


@step(r"round 2's end is resolved again after a restart")
def again(ctx):
    ctx.got = common.child(ctx, ROUND2, dict(ctx.args, times=1))


# F3 of review 1: each guard of round 2's one proposal alone, the call cap and the digest seen
ONE_GUARD = {"one proposal call already made": {"made": 1}, "its digest already seen": {"digest_seen": True}}


@step(r"round 2's end is resolved once for work item \w+ with (one proposal call already made|"
      r"its digest already seen)")
def once_guarded(ctx, guard):
    ctx.got = common.child(ctx, ROUND2, dict(ctx.args, times=1, **ONE_GUARD[guard]))


@step(r"the resolution spawns nothing and reads specification-unmet, keyed by the item's spec_raise triage digest")
def guarded(ctx):
    d, = ctx.got["decisions"]
    assert d["state"] == "specification-unmet" and not d["spawned"], d
    assert d["digest"] == ctx.got["key"], d
    assert not os.path.exists(ctx.log), ctx.log


@step(r"the stub claude was called once, naming the item's spec_raise triage digest")
def called_once(ctx):
    calls = common.claude_calls(ctx)
    assert len(calls) == 1, calls
    assert calls[0].endswith("spec-raise " + ctx.got["key"]), (calls, ctx.got["key"])


@step(r"the first resolution reads (proposal-raised|specification-unmet) and the second spawns nothing")
def first_and_second(ctx, state):
    first, second = ctx.got["decisions"]
    assert first["state"] == state and first["spawned"], first
    assert not second["spawned"], second


@step(r"both resolutions are keyed by the item's spec_raise triage digest")
def keyed(ctx):
    assert [d["digest"] for d in ctx.got["decisions"]] == [ctx.got["key"]] * 2, ctx.got
    rows = []
    if os.path.exists(ctx.log):
        with open(ctx.log) as f:
            rows = [json.loads(line) for line in f]
    assert [r["digest"] for r in rows] == [ctx.got["key"]] * ctx.written, rows


@step(r"the stub claude was not called")
def not_called(ctx):
    assert common.claude_calls(ctx) == [], common.claude_calls(ctx)


@step(r"the proposals log still holds one line")
def one_line(ctx):
    with open(ctx.log) as f:
        assert len(f.read().splitlines()) == 1


@step(r"the resolution reads proposal-raised, reconciled from the log")
def reconciled(ctx):
    (d,) = ctx.got["decisions"]
    assert d["state"] == "proposal-raised" and d["reconciled"] and not d["spawned"], d
    assert d["proposal_id"] == "P-0" and d["digest"] == ctx.got["key"], d
