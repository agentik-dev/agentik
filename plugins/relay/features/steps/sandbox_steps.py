"""Steps of features/sandbox.feature: agentik_runner.sandbox_settings.compile, the vendored copy
in plugin/lib/_vendor, called in a child interpreter (the cut's fork 2) for a fixture repository's
tracked paths, as `git ls-files` lists them."""

import json
import os
import re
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
    """Every list under a key that names reading (denyRead, a Read(...) rule, a bare Read that
    denies every read: F5 of review 2), with its path."""
    out = []
    if isinstance(doc, dict):
        for k, v in doc.items():
            out += read_denies(v, where + (k,))
    elif isinstance(doc, list):
        if any("read" in k.lower() for k in where):
            out += [(where, x) for x in doc]
        out += [(where, x) for x in doc if isinstance(x, str) and (x.startswith("Read(") or x.strip() == "Read")]
    return out


def glob_re(pattern):
    """A path glob as a regex: `**` any depth, `*` and `?` within one part; a match of a folder
    covers every path under it."""
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("/**/", i):
            out, i = out + "/(?:.*/)?", i + 4
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] in "*?":
            out, i = out + ("[^/]*" if pattern[i] == "*" else "[^/]"), i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile(out.rstrip("/") + r"(?:/.*)?\Z", re.S)


def covers(entry, path, repo, home):
    """Whether a read deny, a Read(...) rule or a denyRead entry, covers the absolute `path`, by
    every reading of its form: `//x` absolute, `~/x` the home's, `/x` absolute or the repository's,
    `./x` the repository's (the working folder's, F4 of review 2), a bare `x` the repository's at
    any depth (F6 of review 1: a pattern, never a substring)."""
    if not isinstance(entry, str):
        return path in json.dumps(entry)
    if entry.strip() == "Read":
        return True
    m = re.match(r"Read\((.*)\)\Z", entry.strip(), re.S)
    e = m.group(1) if m else entry.strip()
    if e in ("", "*", "**", "/**", "//**"):
        return True
    if e.startswith("//"):
        targets = [e[1:]]
    elif e.startswith("~/"):
        targets = [home + e[1:]]
    elif e.startswith("/"):
        targets = [e, repo + e]
    elif e.startswith("./"):
        targets = [repo + "/" + e[2:].lstrip("/")]
    else:
        targets = [repo + "/" + e, repo + "/**/" + e]
    return any(glob_re(t).match(path) for t in targets)


@step(r"neither feature file is named by a read deny of the settings")
def readable(ctx):
    found = read_denies(ctx.settings)
    repo, home = os.path.realpath(ctx.repo), os.path.realpath(ctx.env["HOME"])
    for rel in ctx.features:
        path = real(ctx, rel)
        hits = [h for h in found                     # build 1's substring of the path or of rel kept
                if path in json.dumps(h[1]) or rel in json.dumps(h[1]) or covers(h[1], path, repo, home)]
        assert not hits, (rel, hits)


@step(r"a tracked file outside features is not in the denyWrite list")
def other_writable(ctx):
    assert real(ctx, OTHER) not in ctx.settings["sandbox"]["filesystem"]["denyWrite"], ctx.settings["sandbox"]
