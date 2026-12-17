"""Steps of features/sandbox.feature: agentik_runner.sandbox_settings.compile, the vendored copy
in plugin/lib/_vendor, called in a child interpreter (the cut's fork 2) for a fixture repository's
tracked paths, as `git ls-files` lists them."""

import json
import os
import subprocess

from features.steps import common
from gherkin_run import step

COMPILE = """
from agentik_runner import sandbox_settings as ss
c = ss.compile(a["worktree"], patterns=[], files=a["files"], state_dir=a["state"],
               git_dir=a["git_dir"], git_common_dir=a["git_dir"])
print(json.dumps(c.settings))
"""
OTHER = "src/app.py"


@step(r"a fixture repository (\w+) tracking (\S+) and (\S+)")
def repository(ctx, name, first, second):
    tmp = common.fixture(ctx)
    ctx.repo = os.path.join(tmp, name)
    ctx.features = [first, second]
    for rel in ctx.features + [OTHER]:
        common.write(os.path.join(ctx.repo, rel), "made\n")
    git = ["git", "-C", ctx.repo]
    subprocess.run(["git", "init", "-q", ctx.repo], check=True, env=ctx.env)
    subprocess.run(git + ["add", "--"] + ctx.features + [OTHER], check=True, env=ctx.env)
    ctx.files = subprocess.run(git + ["ls-files"], check=True, capture_output=True, text=True,
                               env=ctx.env).stdout.split()
    assert sorted(ctx.files) == sorted(ctx.features + [OTHER]), ctx.files


@step(r"a builder's sandbox settings are compiled for the repository with no gate pattern")
def compiled(ctx):
    state = os.path.join(ctx.tmp, "state", "agentik")
    os.makedirs(state)
    ctx.settings = common.child(ctx, COMPILE, {"worktree": ctx.repo, "files": ctx.files, "state": state,
                                                "git_dir": os.path.join(ctx.repo, ".git")})


def real(ctx, rel):
    return os.path.realpath(os.path.join(ctx.repo, rel))


@step(r"(\S+\.feature) is in the settings' denyWrite list and in an Edit deny rule")
def denied_write(ctx, rel):
    path = real(ctx, rel)
    assert path in ctx.settings["sandbox"]["filesystem"]["denyWrite"], (path, ctx.settings["sandbox"])
    assert "Edit(/%s)" % path in ctx.settings["permissions"]["deny"], ctx.settings["permissions"]


def read_denies(doc, where=()):
    """Every list under a key that names reading (denyRead, a Read(...) rule), with its path."""
    out = []
    if isinstance(doc, dict):
        for k, v in doc.items():
            out += read_denies(v, where + (k,))
    elif isinstance(doc, list):
        if any("read" in k.lower() for k in where):
            out += [(where, x) for x in doc]
        out += [(where, x) for x in doc if isinstance(x, str) and x.startswith("Read(")]
    return out


@step(r"neither feature file is named by a read deny of the settings")
def readable(ctx):
    found = read_denies(ctx.settings)
    for rel in ctx.features:
        path = real(ctx, rel)
        hits = [h for h in found if path in json.dumps(h[1]) or rel in json.dumps(h[1])]
        assert not hits, (rel, hits)


@step(r"a tracked file outside features is not in the denyWrite list")
def other_writable(ctx):
    assert real(ctx, OTHER) not in ctx.settings["sandbox"]["filesystem"]["denyWrite"], ctx.settings["sandbox"]
