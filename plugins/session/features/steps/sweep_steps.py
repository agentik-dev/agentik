"""Steps of features/sweep.feature: the sweep check, `agentik_core.git_sweep_guard.check`, the
copy vendored in plugin/lib/_vendor, called in a child interpreter on one shell line.

The statements name the module; the session's PreToolUse hook reads a sweep through its own
rule in `lineguard` (`sweeping`), so these scenarios hold the module alone.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from world import world  # noqa: E402

from gherkin_run import step  # noqa: E402

CHECK = r'''
import json, sys
from agentik_core import git_sweep_guard
print(json.dumps({"refused": git_sweep_guard.check(sys.argv[1]),
                  "module": git_sweep_guard.__file__}))
'''


@step(r"the sweep check reads the line `(.+)`")
def reads(ctx, line):
    p = world(ctx).child(CHECK, line, timeout=20)
    assert p.returncode == 0, ("the check failed", p.stderr[-600:])
    ctx.line, ctx.got = line, json.loads(p.stdout)


@step(r"it refuses the line, naming `(.+)`")
def refuses_naming(ctx, form):
    got = ctx.got["refused"]
    assert got is not None, ("passed", ctx.line)
    assert got.startswith(form), ("the refusal names another form", ctx.line, got)


@step(r"it refuses the line")
def refuses(ctx):
    assert ctx.got["refused"] is not None, ("passed", ctx.line)


@step(r"it passes the line")
def passes(ctx):
    assert ctx.got["refused"] is None, ("refused", ctx.line, ctx.got["refused"])
