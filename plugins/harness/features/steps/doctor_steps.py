"""Steps of features/doctor.feature: spec record 20 over `agentik-harness doctor`, run in the
fixture home after setup.feature's setup of the harness. Each other plugin is installed as a
fixture plugin: its manifest, and a command `agentik-<name>` placed in ~/.local/bin that answers
`describe --json` and `doctor --json` as a healthy plugin does."""

import json
import os
import sys

from gherkin_run import step
from features.steps import fixture as fx

TOP = os.path.dirname(os.path.dirname(fx.TOP))
TOOL = r'''
a = sys.argv[1:]
name = os.path.basename(sys.argv[0])[len("agentik-"):]
if a[:1] == ["describe"]:
    print(json.dumps({"schema": "agentik.describe/1", "name": name, "version": "1.0.0",
                      "verbs": [{"name": "doctor", "summary": "check"}]}))
elif a[:1] == ["doctor"]:
    print(json.dumps({"schema": "agentik.doctor/1", "ok": True, "checks": [
        {"name": "self", "status": "ok", "detail": name + " is in order", "remedy": None}]}))
'''


def manifest_names():
    with open(os.path.join(TOP, ".claude-plugin", "marketplace.json"), encoding="utf-8") as fh:
        return [p["name"] for p in json.load(fh)["plugins"]]


def install(ctx, names, nocmd=()):
    cfg = os.path.join(ctx.env["CLAUDE_CONFIG_DIR"], "plugins", "installed_plugins.json")
    with open(cfg, encoding="utf-8") as fh:
        doc = json.load(fh)
    bindir = os.path.join(ctx.home, ".local", "bin")
    for name in names:
        root = os.path.join(ctx.tmp, "plugins", name)
        fx.write(os.path.join(root, ".claude-plugin", "plugin.json"), json.dumps({"name": name, "version": "1.0.0"}))
        if name not in nocmd:  # a plugin that ships no command, as observer does
            exe = fx.write(os.path.join(root, "bin", "agentik-" + name),
                           "#!%s\nimport json, os, sys\n%s\n" % (sys.executable, TOOL), 0o755)
            os.symlink(exe, os.path.join(bindir, "agentik-" + name))
        doc["plugins"][name + "@agentik"] = [{"scope": "user", "version": "1.0.0", "installPath": root}]
    fx.write(cfg, json.dumps(doc))


@step(r"the (default set's|root marketplace's) other plugins installed as fixture plugins(?:, (\w+) with no command)?")
def others(ctx, which, nocmd=None):
    if which == "default set's":
        names = ["session", "decisions", "agents"]
    else:
        names = [n for n in manifest_names() if n != "harness"]
        assert len(names) == 8, names
    assert nocmd is None or nocmd in names, (nocmd, names)
    install(ctx, names, (nocmd,) if nocmd else ())


@step(r"doctor runs with ~/.local/bin first on PATH")
def doctor(ctx):
    env = dict(ctx.env, PATH=os.path.join(ctx.home, ".local", "bin") + os.pathsep + ctx.env["PATH"])
    ctx.p = fx.harness(ctx, "doctor", "--json", cwd=TOP, env=env)
    assert "Traceback" not in ctx.p.stderr, ctx.p.stderr[-1500:]
    ctx.doc = json.loads(ctx.p.stdout)


@step(r"doctor shows one group for each plugin of the root manifest, 9")
def nine_groups(ctx):
    groups = [g["name"] for g in ctx.doc["tools"]]
    assert sorted(groups) == sorted(manifest_names()) and len(groups) == 9, groups


@step(r"doctor exits 0 with no fail and no unknown row")
def healthy(ctx):
    d = ctx.doc
    assert ctx.p.returncode == 0, (ctx.p.returncode, ctx.p.stdout[-800:])
    rows = [c for g in d["tools"] for c in g["checks"]]
    bad = [c for c in rows if c["status"] in ("fail", "unknown")]
    assert not bad and d["failed"] == 0 and d["unknown"] == 0, bad
    assert sorted(g["name"] for g in d["tools"]) == ["agents", "decisions", "harness", "session"], d["tools"]
