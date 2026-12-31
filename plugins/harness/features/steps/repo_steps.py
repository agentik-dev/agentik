"""Steps of features/repo.feature and target.feature: spec record 18 over `agentik repo status`
and `agentik target add` and `status`, run as `agentik-harness <verb>` in fixture checkouts.
A checkout joins `ctx.repos`, so the verb and exit steps of `store_steps` run in it."""

import json
import os
import shutil
import time

from gherkin_run import step
from features.steps import fixture as fx

ROLE = "schema: agentik.repo/1\nrole: %s\n"


def checkouts(ctx):
    if not hasattr(ctx, "repos"):
        ctx.repos = {}
    return ctx.repos


def tree(top):
    """Each entry under `top`, `.git` included, with its kind, size and modification time."""
    seen = {}
    for folder, dirs, names in os.walk(top):
        for name in dirs + names:
            path = os.path.join(folder, name)
            st = os.lstat(path)
            seen[os.path.relpath(path, top)] = (st.st_mode, st.st_size, st.st_mtime_ns)
    return seen


def reading(ctx):
    return json.loads(ctx.p.stdout.strip().splitlines()[-1])


@step(r"an? (product|managed|content|unconfigured) checkout (\w+)(?: whose config adds the key (\w+))?")
def checkout(ctx, role, name, extra=None):
    files = {"README.md": "proj\n"}
    if role != "unconfigured":
        files[".claude/agentik/config.yaml"] = ROLE % role + ("%s:\n  kind: x\n" % extra if extra else "")
    os.makedirs(os.path.dirname(ctx.env["AGENTIK_STATE_DB"]), exist_ok=True)
    checkouts(ctx)[name] = fx.repo(ctx, name, files)


@step(r"(\w+) is registered as the external target (\w+) of (\w+)")
def registered(ctx, ext, target, prod):
    p = fx.harness(ctx, "target", "add", target, checkouts(ctx)[ext], "--json", cwd=checkouts(ctx)[prod])
    assert p.returncode == 0, (p.stdout[-600:], p.stderr[-600:])


@step(r"the repository reading's (\w+) is (.+)")
def reading_is(ctx, key, value):
    doc = reading(ctx)
    assert doc.get("ok"), doc
    assert doc["repo"][key] == json.loads(value), (key, doc["repo"][key], value)


@step(r"the error names the config file at line (\d+)")
def error_line(ctx, line):
    err = reading(ctx)["error"]
    assert err["path"].endswith(os.path.join(".claude", "agentik", "config.yaml")), err
    assert err["line"] == int(line) and (":%s:" % line) in err["message"], err
    assert "an unknown key 'flavour'" in err["message"], err


@step(r"a file is written in (\w+)")
def written(ctx, name):
    fx.write(os.path.join(checkouts(ctx)[name], "notes.txt"), "proj\n")


@step(r"a tracked file is (modified|modified and staged) in (\w+)")
def modified(ctx, how, name):
    top = checkouts(ctx)[name]
    with open(os.path.join(top, "README.md"), "a", encoding="utf-8") as fh:
        fh.write("an edit\n")
    if how == "modified and staged":
        fx.git(ctx, top, "add", "README.md")


@step(r"a lease on (\w+) is held by the session (\S+)")
def lease(ctx, name, sid):
    code = ("import sys, time, agentik_harness\nfrom agentik_core import state_db\n"
            "c = state_db.open(sys.argv[1], create=True)\n"
            "print('{}' if state_db.take_lease(c, sys.argv[2], sys.argv[3], 'build', 3600, time.time()) else 'no')\n")
    got = fx.child_json(ctx, code, ctx.env["AGENTIK_STATE_DB"], checkouts(ctx)[name], sid)
    assert got == {}, got


@step(r"the reading's leases name the holder (\S+)")
def lease_holder(ctx, sid):
    leases = reading(ctx)["repo"]["leases"]
    assert [x["session_id"] for x in leases] == [sid], leases


@step(r"the external checkout (\w+)'s tree is recorded")
def tree_recorded(ctx, name):
    ctx.ext_tree = tree(checkouts(ctx)[name])
    time.sleep(0.05)


@step(r"(\w+)'s tree is unchanged, `\.git` included")
def tree_same(ctx, name):
    now = tree(checkouts(ctx)[name])
    added = sorted(set(now) - set(ctx.ext_tree))
    changed = sorted(k for k in ctx.ext_tree if now.get(k) != ctx.ext_tree[k])
    assert not added and not changed, (added, changed)


@step(r"(\w+) holds (.+)")
def holds(ctx, name, rel):
    rel = rel.strip("`")
    path = os.path.join(checkouts(ctx)[name], rel)
    if rel.endswith("/"):
        os.makedirs(path)
    else:
        fx.write(path, "proj\n")


@step(r"(\w+)'s checkout is moved away")
def moved(ctx, name):
    top = checkouts(ctx)[name]
    shutil.move(top, top + "-gone")


@step(r"the target's remediation is a git inspection line and holds no rm")
def remediation(ctx):
    doc = reading(ctx)
    lines = [t["remedy"] for t in doc["targets"] if t.get("remedy")]
    assert lines, doc
    for line in lines:
        words = line.split()
        assert words[0] == "git" and words[1] == "-C" and words[3:] == ["status", "--short", "--ignored"], line
        assert "rm" not in words, line
    human = fx.harness(ctx, "target", "status", "beta", cwd=ctx.repos["proj"])
    for line in (human.stdout + human.stderr).splitlines():
        assert "rm -" not in line and " rm " not in line, line
