"""Steps of features/usage.feature: spec record 13 over the status bar's usage cache, its
writer `agentik_harness.statusline._cache_usage_doc` called in a child interpreter."""

import json
import os

from gherkin_run import step
from features.steps import fixture as fx

DOC = {"command": {"data": {"groups": [{"name": "Antigravity", "buckets": [
    {"name": "proj-model", "used_ratio": 0.25}]}]}}}
AUGGIE = b'{"used_ratio": 0.5}\n'


def listing(top):
    seen = {}
    for folder, _, names in os.walk(top):
        for name in names:
            path = os.path.join(folder, name)
            seen[os.path.relpath(path, top)] = os.stat(path).st_mtime_ns
    return seen


@step(r"the state folder holds an Auggie usage cache")
def auggie_cache(ctx):
    ctx.sdir = fx.child_json(ctx, "import json, agentik_harness\nfrom agentik_harness import band\n"
                                  "print(json.dumps(band.state_dir()))")
    os.makedirs(ctx.sdir, exist_ok=True)
    ctx.auggie = os.path.join(ctx.sdir, "auggie-usage.json")
    with open(ctx.auggie, "wb") as fh:
        fh.write(AUGGIE)
    ctx.before = listing(ctx.state)


@step(r"the status bar caches an Antigravity usage document")
def cache_doc(ctx):
    code = ("import json, sys, agentik_harness\nfrom agentik_harness import statusline\n"
            "statusline._cache_usage_doc(json.loads(sys.argv[1]))\nprint('{}')\n")
    fx.child_json(ctx, code, json.dumps(DOC))


@step(r"the state folder's agy-usage.json holds that document")
def agy_cache(ctx):
    path = os.path.join(ctx.sdir, "agy-usage.json")
    assert os.path.isfile(path), ("no agy-usage.json", sorted(listing(ctx.state)))
    with open(path, encoding="utf-8") as fh:
        assert json.load(fh) == DOC


@step(r"the Auggie usage cache is unchanged")
def auggie_unchanged(ctx):
    with open(ctx.auggie, "rb") as fh:
        assert fh.read() == AUGGIE


@step(r"no other file of the state folder was written")
def nothing_else(ctx):
    after = listing(ctx.state)
    agy = os.path.relpath(os.path.join(ctx.sdir, "agy-usage.json"), ctx.state)
    changed = sorted(p for p in set(after) | set(ctx.before)
                     if p != agy and after.get(p) != ctx.before.get(p))
    assert not changed, changed
