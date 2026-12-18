"""Steps of features/handover.feature: spec record 14 over the hooks, `respawn`, the status
bar, `handover clear` and the banner, each in a child interpreter under the fixture home; the
conversation service `respawn` calls is the suite's own fake (tests/test_respawn_handover)."""

import json
import os
import subprocess

from gherkin_run import step
from features.steps import fixture as fx

CID, SUCC = "conv-proj-0001", "conv-beta-0009"
POINTER = ("handover_state", "successor_cid", "created_at", "handed_over_at", "handover_path")

CHILD = r'''
import io, json, os, sys, time
from unittest import mock
import agentik_harness
from agentik_harness import band, hooks, statusline, agy_banner, cli
from tests.test_harness import SAMPLE_USAGE
os.environ["AGENTIK_AGY_USAGE_JSON"] = json.dumps(SAMPLE_USAGE)
a = json.loads(sys.argv[1])
CID, SUCC, REPO = a["cid"], a["succ"], a["repo"]
out = {}

def handed():
    band.patch_meter(CID, {"handover_state": "completed", "successor_cid": SUCC,
                           "handed_over_at": 1796000000.0, "created_at": "2026-11-29T08:53:20Z",
                           "handover_path": os.path.join(REPO, "handover.md"), "workspace": REPO,
                           "estimated_tokens": 320000, "ceiling_tokens": 350000,
                           "mark": "RESPAWN", "running_subagents": 0})

def successor(pid):
    band.patch_meter(SUCC, {"agy_pid": os.getpid() if pid == "live" else pid})

def transcript(kind):
    rec = ({"step_index": 5, "type": "SYSTEM_MESSAGE", "source": "SYSTEM",
            "created_at": "2026-12-12T00:00:00Z", "content": "[scheduled] resume Next act"}
           if kind == "wakeup" else
           {"step_index": 5, "type": "USER_INPUT", "source": "USER_EXPLICIT",
            "created_at": "2026-12-12T00:00:00Z", "content": "one more question"})
    path = os.path.join(a["tmp"], "transcript-%s.jsonl" % kind)
    with open(path, "w") as fh:
        fh.write(json.dumps({"step_index": 4, "type": "PLANNER_RESPONSE", "source": "MODEL",
                             "input_tokens": 10}) + "\n" + json.dumps(rec) + "\n")
    return path

def pointer(cid=CID):
    m = band.read_meter(cid) or {}
    return {k: m.get(k) for k in a["fields"]}

def notice(resp):
    try:
        return resp["injectSteps"][0]["systemMessage"]["systemMessage"]
    except (KeyError, IndexError, TypeError):
        return ""

mode = a["mode"]
if mode == "pre":
    handed()
    if a.get("successor") is not None:
        successor(a["successor"])
    payload = {"conversationId": CID, "cwd": REPO, "transcriptPath": transcript(a["kind"])}
    for n in a["invocations"]:
        payload["invocationNum"] = n
        resp = hooks.handle_hook_event("PreInvocation", payload, host="agy")
        out.setdefault("ended", []).append(resp.get("terminationBehavior") == "terminate")
        out.setdefault("notice", []).append(notice(resp))
elif mode == "probe":
    handed()
    successor(4242)
    err = {"OverflowError": OverflowError("probe"), "OSError": OSError(5, "probe")}[a["error"]]
    real = os.kill
    def kill(pid, sig):
        if pid == 4242:
            raise err
        return real(pid, sig)
    payload = {"conversationId": CID, "cwd": REPO, "transcriptPath": transcript("wakeup"),
               "invocationNum": 0}
    with mock.patch.object(hooks.os, "kill", side_effect=kill) as k, \
            mock.patch("sys.stdin", io.StringIO(json.dumps(payload))):
        o, e = io.StringIO(), io.StringIO()
        out["rc"] = cli.main(["hook", "--host", "agy", "PreInvocation"], out=o, err=e)
    out["probed"] = any(c.args == (4242, 0) for c in k.call_args_list)
    out["stdout"] = o.getvalue()
elif mode == "pid":
    out["pid"] = hooks._recorded_pid({"agy_pid": a["value"]})
elif mode == "event":
    handed()
    successor("live")
    before = pointer()
    payloads = {
        "SessionStart": {"conversationId": CID, "cwd": REPO},
        "PreInvocation": {"conversationId": CID, "cwd": REPO, "transcriptPath": transcript("wakeup"),
                          "invocationNum": 0},
        "PreToolUse": {"conversationId": CID, "cwd": REPO,
                       "toolCall": {"name": "view_file", "args": {"path": "README.md"}}},
        "PostToolUse": {"conversationId": CID, "cwd": REPO,
                        "toolCall": {"name": "view_file", "args": {"path": "README.md"}}},
        "PostInvocation": {"conversationId": CID, "cwd": REPO},
        "Stop": {"conversationId": CID, "cwd": REPO, "terminationReason": "NO_TOOL_CALL",
                 "fullyIdle": True, "continuationActive": False},
    }
    hooks.handle_hook_event(a["event"], payloads[a["event"]], host="agy")
    out["before"], out["after"] = before, pointer()
elif mode == "segment":
    created = time.time() - a["minutes"] * 60
    meter = {"handover_state": "completed", "successor_cid": SUCC,
             "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(created))}
    out["text"] = statusline.handover_segment(meter)[0]
elif mode == "clear":
    handed()
    o, e = io.StringIO(), io.StringIO()
    out["rc"] = cli.main(["handover", "clear", CID, "--json"], out=o, err=e)
    out["stdout"], out["pointer"] = o.getvalue(), pointer()
elif mode == "respawn":
    from agentik_harness import conversations_client as cc
    from tests.test_respawn_handover import FakeLS
    for k, v in (("ANTIGRAVITY_CONVERSATION_ID", CID), ("ANTIGRAVITY_LS_ADDRESS", "127.0.0.1:9"),
                 ("ANTIGRAVITY_CSRF_TOKEN", "tok"), ("PWD", REPO)):
        os.environ[k] = v
    path = cc.ephemeral_handover_path(CID)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write("# Handover\n\n## Next act\nBuild the proj row.\n")
    band.patch_meter(CID, {"model": "Gemini 4 Carbon", "workspace": REPO, "estimated_tokens": 320000})
    o, e = io.StringIO(), io.StringIO()
    with mock.patch.object(cc, "call_conversation_service", FakeLS(new_cid=SUCC)):
        out["rc"] = cli.main(["respawn", "--ephemeral"], out=o, err=e)
    out["err"], out["pointer"] = e.getvalue()[-600:], pointer()
elif mode == "banner":
    from tests.test_s3_agy_banner import meter, rec
    busy = (meter(cid=CID, agent_state="working"), rec("blocked", cid=CID, since=100))
    idle = (meter(cid=SUCC), rec("blocked", cid=SUCC, since=200))
    move = agy_banner.next_move([busy, idle], here=a.get("here"))
    out["kind"], out["cid"] = move[0], move[1]
print(json.dumps(out))
'''


def call(ctx, mode, **args):
    if not hasattr(ctx, "top"):
        ctx.top = fx.repo(ctx, "proj", {"README.md": "# proj\n"})
    spec = dict(args, mode=mode, cid=CID, succ=SUCC, repo=ctx.top, tmp=ctx.tmp, fields=POINTER)
    ctx.out = fx.child_json(ctx, CHILD, json.dumps(spec))
    return ctx.out


def dead_pid():
    child = subprocess.Popen(["/usr/bin/true"])
    child.wait()
    return child.pid


@step(r"a handed-over conversation whose successor's recorded process is gone")
def gone(ctx):
    ctx.successor = dead_pid()


@step(r"a handed-over conversation whose successor runs")
def live(ctx):
    ctx.successor = "live"


@step(r"a (wakeup|person's turn) starts at invocations? ([\d, ]+)")
def pre(ctx, kind, numbers):
    call(ctx, "pre", kind="wakeup" if kind == "wakeup" else "owner", successor=ctx.successor,
         invocations=[int(n) for n in numbers.split(",")])


@step(r"the turn is not ended at invocation (\d+)")
def not_ended(ctx, n):
    out = ctx.out
    assert out["ended"][0] is False, out


@step(r"the turn at invocation 0 is ended")
def ended_at_zero(ctx):
    assert ctx.out["ended"][-1] is True, ctx.out


@step(r"the notice names the successor")
def names_successor(ctx):
    notes = ctx.out["notice"]
    assert notes and all("handed over to `%s`" % SUCC in n for n in notes), notes


@step(r"the recorded successor pid is (.+)")
def recorded_pid(ctx, value):
    call(ctx, "pid", value=json.loads(value))


@step(r"the pid (is not taken|reads (\d+))")
def pid_reads(ctx, _, pid):
    got = ctx.out["pid"]
    assert got == (None if pid is None else int(pid)), ctx.out


@step(r"the successor's process probe raises (OverflowError|OSError)")
def probe_raises(ctx, error):
    call(ctx, "probe", error=error)


@step(r"the hook exits 0 after probing the successor")
def hook_exits_0(ctx):
    out = ctx.out
    assert out["rc"] == 0 and out["probed"] is True, out
    json.loads(out["stdout"])


@step(r"respawn hands the conversation over")
def respawn(ctx):
    out = call(ctx, "respawn")
    assert out["rc"] == 0, out


@step(r"the pointer's created_at is in UTC")
def created_utc(ctx):
    created = ctx.out["pointer"]["created_at"]
    assert isinstance(created, str) and (created.endswith("Z") or created.endswith("+00:00")), \
        ctx.out["pointer"]
    assert ctx.out["pointer"]["successor_cid"] == SUCC, ctx.out["pointer"]


@step(r"the status bar reads a pointer created (\d+(?:\.\d+)?) minutes ago with its successor "
      r"unattached")
def segment(ctx, minutes):
    call(ctx, "segment", minutes=float(minutes))


@step(r"the status bar (shows|does not show) the unattached notice")
def unattached(ctx, shows):
    text = ctx.out["text"]
    assert text and text.startswith("HANDED"), text
    assert ("(unattached " in text) is (shows == "shows"), text


@step(r"handover clear runs for a handed-over conversation")
def clear(ctx):
    call(ctx, "clear")


@step(r"the pointer is removed")
def removed(ctx):
    out = ctx.out
    assert out["rc"] == 0 and json.loads(out["stdout"])["cleared"] is True, out
    p = out["pointer"]
    assert p["handover_state"] == "none" and not p["successor_cid"] and not p["created_at"], p


@step(r"the hook event (\w+) runs in a handed-over conversation")
def event(ctx, name):
    call(ctx, "event", event=name)


@step(r"the pointer is unchanged")
def pointer_unchanged(ctx):
    out = ctx.out
    assert out["before"]["successor_cid"] == SUCC and out["after"] == out["before"], out


@step(r"the banner reads a busy blocked conversation and another blocked conversation, shown from (no conversation|the busy one)")
def banner(ctx, here):
    call(ctx, "banner", here=CID if here == "the busy one" else None)


@step(r"the banner's move attaches the other conversation")
def attaches_other(ctx):
    assert ctx.out == {"kind": "attach", "cid": SUCC}, ctx.out
