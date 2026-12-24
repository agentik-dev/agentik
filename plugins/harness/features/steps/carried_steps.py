"""Steps of features/carried.feature: the items harness-a's first build left, 14.7, 14.16's
`here` move and 16.12 from a checkout reached through a one-level symbolic link. The hook and
the banner run in a child interpreter under the fixture home; 16.12 runs `agentik-harness exec`
from drivers.feature's fixture, whose Given and Then steps this file shares by their text."""

import json
import os
import sys

from gherkin_run import step
from features.steps import fixture as fx

CID, SUCC = "conv-proj-0001", "conv-beta-0009"
CHILD = r'''
import json, os, sys
import agentik_harness
from agentik_harness import band, hooks, agy_banner
from tests.test_harness import SAMPLE_USAGE
os.environ["AGENTIK_AGY_USAGE_JSON"] = json.dumps(SAMPLE_USAGE)
a = json.loads(sys.argv[1])
CID, SUCC, REPO = a["cid"], a["succ"], a["repo"]
FIELDS = ("handover_state", "successor_cid", "created_at", "handed_over_at", "handover_path")
out = {}
def pointer():
    m = band.read_meter(CID) or {}
    return {k: m.get(k) for k in FIELDS}
if a["mode"] == "timers":
    band.patch_meter(CID, {"handover_state": "completed", "successor_cid": SUCC,
                           "handed_over_at": 1796000000.0, "created_at": "2026-11-29T08:53:20Z",
                           "handover_path": os.path.join(REPO, "handover.md"), "workspace": REPO,
                           "estimated_tokens": 320000, "ceiling_tokens": 350000,
                           "mark": "RESPAWN", "running_subagents": 0})
    band.patch_meter(SUCC, {"agy_pid": os.getpid()})
    before = pointer()
    out["ended"], out["pointer"] = [], []
    for n, step_index in enumerate(a["steps"]):
        path = os.path.join(a["tmp"], "transcript-%d.jsonl" % n)
        with open(path, "w") as fh:
            fh.write(json.dumps({"step_index": step_index - 1, "type": "PLANNER_RESPONSE",
                                 "source": "MODEL", "input_tokens": 10}) + "\n")
            fh.write(json.dumps({"step_index": step_index, "type": "SYSTEM_MESSAGE", "source": "SYSTEM",
                                 "created_at": "2026-12-12T00:%02d:00Z" % n,
                                 "content": "[scheduled] resume Next act"}) + "\n")
        payload = {"conversationId": CID, "cwd": REPO, "transcriptPath": path, "invocationNum": 0}
        resp = hooks.handle_hook_event("PreInvocation", payload, host="agy")
        out["ended"].append(resp.get("terminationBehavior") == "terminate")
        out["pointer"].append(pointer() == before)
elif a["mode"] == "banner":
    from tests.test_s3_agy_banner import meter, rec
    busy = (meter(cid=CID, agent_state="working"), rec("blocked", cid=CID, since=100))
    idle = (meter(cid=SUCC), rec("blocked", cid=SUCC, since=200))
    move = agy_banner.next_move([busy, idle], here=CID)
    out = {"kind": move.kind, "cid": move[1], "command": move.command}
print(json.dumps(out))
'''


def call(ctx, mode, **args):
    if not hasattr(ctx, "top"):
        ctx.top = fx.repo(ctx, "proj", {"README.md": "# proj\n"})
    spec = dict(args, mode=mode, cid=CID, succ=SUCC, repo=ctx.top, tmp=ctx.tmp)
    ctx.out = fx.child_json(ctx, CHILD, json.dumps(spec))
    return ctx.out


@step(r"timers fire at steps ([\d, ]+) of a handed-over conversation whose successor runs")
def timers(ctx, steps):
    call(ctx, "timers", steps=[int(s) for s in steps.split(",")])


@step(r"each timer's turn is ended and the pointer stands after each")
def each_ended(ctx):
    out = ctx.out
    assert out["ended"] and all(out["ended"]), out
    assert all(out["pointer"]), out


@step(r"the banner reads a busy blocked conversation and another, shown from the busy one itself")
def banner_here(ctx):
    call(ctx, "banner")


@step(r"the move is `here` for the busy conversation, with no resume line")
def here_move(ctx):
    assert ctx.out == {"kind": "here", "cid": CID, "command": None}, ctx.out


@step(r"exec plans a run at the checkout reached through a one-level symbolic link(?: to its (subdirectory))?")
def exec_link(ctx, sub=None):
    drivers = sys.modules["gherkin_steps_drivers_steps"]  # drivers.feature's steps, loaded by the runner
    ctx.link = os.path.join(ctx.tmp, "links", "beta-link")
    os.makedirs(os.path.dirname(ctx.link), exist_ok=True)
    os.symlink(os.path.join(ctx.ext, "src") if sub else ctx.ext, ctx.link)
    ctx.p = fx.harness(ctx, "exec", "--host", "claude", "--lane", "subscription", "--cwd", ctx.link,
                       "--dry-run", "--json", "--", "run", "check",
                       env=drivers.env(ctx, AGENTIK_PRODUCT_REPOS=os.pathsep.join(ctx.products),
                                       FAKE_CALL_LOG=ctx.log))
    assert "Traceback" not in ctx.p.stderr, ctx.p.stderr[-1500:]
