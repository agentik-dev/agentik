"""Steps of features/drivers.feature: spec record 16 over the hooks, the CLI's driver flag,
`exec` and its external targets, and the Auggie usage probe and `band`, under the fixture home
with stub `claude` and `auggie` first on PATH."""

import json
import os
import shutil
import sys

from gherkin_run import step
from features.steps import fixture as fx

CID, SUCC, DECOY, OTHER = "conv-proj-0001", "conv-beta-0009", "conv-beta-0002", "conv-other-0003"
PROMPT = "Follow the proj checkout's rules from the product's target stub."


def env(ctx, **extra):
    out = dict(ctx.env)
    out.update(extra)
    return out


@step(r"a hook payload names a handed-over conversation while the parent variables name another")
def decoy(ctx):
    ctx.top = fx.repo(ctx, "proj", {"README.md": "# proj\n"})
    code = ("import sys, agentik_harness\nfrom agentik_harness import band\n"
            "for cid, succ in ((sys.argv[1], sys.argv[2]), (sys.argv[3], sys.argv[4])):\n"
            "    band.patch_meter(cid, {'handover_state': 'completed', 'successor_cid': succ,\n"
            "                           'handed_over_at': 1796000000.0, 'workspace': sys.argv[5]})\n"
            "print('{}')\n")
    fx.child_json(ctx, code, CID, SUCC, DECOY, OTHER, ctx.top)
    tpath = fx.write(os.path.join(ctx.tmp, "t.jsonl"), json.dumps(
        {"step_index": 5, "type": "USER_INPUT", "source": "USER_EXPLICIT",
         "created_at": "2026-12-12T00:00:00Z", "content": "one more question"}) + "\n")
    payload = {"conversationId": CID, "cwd": ctx.top, "transcriptPath": tpath, "invocationNum": 0}
    ctx.p = fx.harness(ctx, "hook", "--host", "agy", "PreInvocation", stdin=json.dumps(payload),
                       env=env(ctx, AGENTIK_SESSION_ID=DECOY, ANTIGRAVITY_CONVERSATION_ID=DECOY,
                               AGENTIK_PARENT_SID=DECOY))


@step(r"the hook's notice names the payload's successor and not the other")
def payload_successor(ctx):
    p = ctx.p
    assert p.returncode == 0, (p.returncode, p.stderr[-600:])
    assert "`%s`" % SUCC in p.stdout and OTHER not in p.stdout, p.stdout[-600:]


@step(r"the subcommand line `(.+)` is parsed")
def parse(ctx, line):
    code = ("import json, sys, agentik_harness\nfrom agentik_harness import cli\n"
            "a = cli.build_parser().parse_args(sys.argv[1:])\n"
            "print(json.dumps({'driver': a.driver, 'host': a.host}))\n")
    ctx.parsed = fx.child_json(ctx, code, *line.split())


@step(r"its driver reads (\w+)")
def driver_reads(ctx, name):
    assert ctx.parsed == {"driver": name, "host": name}, ctx.parsed


def product(ctx, name, ext, prompt):
    top = fx.repo(ctx, name, {
        ".claude/agentik/config.yaml": "schema: agentik.repo/1\nrole: product\ntargets:\n"
                                       "  %s:\n    repo: %s\n    branch: main\n" % (name + "-ext", ext),
        "targets/%s-ext/prompt.md" % name: prompt + "\n"})
    return top


@step(r"a product repository whose target stub names an external checkout with a linked worktree")
def external(ctx):
    from tests.test_exec_run import FAKE_BIN_PY
    fx.write(os.path.join(ctx.stubs, "claude"), FAKE_BIN_PY % {"python": sys.executable}, 0o755)
    ctx.log = os.path.join(ctx.tmp, "calls.jsonl")
    ctx.ext = fx.repo(ctx, "beta", {"src/main.py": "print('ok')\n"})
    ctx.wt = os.path.join(ctx.tmp, "repos", "beta-wt")
    fx.git(ctx, ctx.ext, "worktree", "add", "-q", ctx.wt, "-b", "feat")
    ctx.products = [product(ctx, "proj", ctx.ext, PROMPT)]


@step(r"a second product repository names the same checkout")
def second(ctx):
    ctx.products.append(product(ctx, "other", ctx.ext, "other rules"))


@step(r'the target stub\'s config declares "([a-z_]+)" at line 2')
def stub_key(ctx, key):
    ctx.stub_config = fx.write(os.path.join(ctx.products[0], "targets", "proj-ext", "config.yaml"),
                               "schema: 1\n%s: proj-value\n" % key)


def run_exec(ctx, where, *extra):
    cwd = {"root": ctx.ext, "subdirectory": os.path.join(ctx.ext, "src"), "linked worktree": ctx.wt}[where]
    ctx.p = fx.harness(ctx, "exec", "--host", "claude", "--lane", "subscription", "--cwd", cwd,
                       *(list(extra) + ["--", "run", "check"]),
                       env=env(ctx, AGENTIK_PRODUCT_REPOS=os.pathsep.join(ctx.products),
                               FAKE_CALL_LOG=ctx.log))
    assert "Traceback" not in ctx.p.stderr, ctx.p.stderr[-1500:]


@step(r"exec runs a headless worker at the checkout's root")
def exec_live(ctx):
    run_exec(ctx, "root")


@step(r"exec plans a run at the checkout's (root|subdirectory|linked worktree)")
def exec_plan(ctx, where):
    run_exec(ctx, where, "--dry-run", "--json")


@step(r"the stub claude was handed the target's prompt through --append-system-prompt")
def handed_prompt(ctx):
    assert ctx.p.returncode == 0, (ctx.p.returncode, ctx.p.stderr[-600:])
    with open(ctx.log, encoding="utf-8") as fh:
        calls = [json.loads(line) for line in fh if line.strip()]
    assert len(calls) == 1, calls
    argv = calls[0]["argv"]
    assert argv[argv.index("--append-system-prompt") + 1] == PROMPT, argv


@step(r"the plan carries the target's prompt")
def plan_prompt(ctx):
    assert ctx.p.returncode == 0, (ctx.p.returncode, ctx.p.stdout[-400:], ctx.p.stderr[-400:])
    plan = json.loads(ctx.p.stdout)
    cmd = plan["command"]
    assert cmd[cmd.index("--append-system-prompt") + 1] == PROMPT, cmd
    assert plan["external_target"]["name"] == "proj-ext", plan["external_target"]


@step(r"exec is refused with exit 2 (as ambiguous|naming the stub's config at line 2)")
def refused(ctx, how):
    p = ctx.p
    assert p.returncode == 2, (p.returncode, p.stdout[-400:], p.stderr[-400:])
    error = json.loads(p.stdout)["error"]
    if how == "as ambiguous":
        assert "ambiguous" in error.lower(), error
    else:
        assert error.startswith(ctx.stub_config + ":2: "), error


@step(r"a stub auggie that reports no credit ratio")
def auggie(ctx):
    ctx.top = fx.repo(ctx, "proj", {"README.md": "# proj\n"})
    fx.stub(ctx, "auggie", "print('signed in as proj')")


@step(r"an Auggie JavaScript bundle is installed beside it")
def auggie_bundle(ctx):
    # The stubs folder stands as an npm prefix's `bin`: the bundle sits in the package folder
    # under the prefix's `lib/node_modules`, and one more beside the stub itself, so a probe that
    # reads a bundle where one exists is seen opening it.
    package = os.path.join(ctx.tmp, "lib", "node_modules", "@augmentcode", "auggie")
    for folder in (package, ctx.stubs):
        for name in ("augment.mjs", "augment.js"):
            fx.write(os.path.join(folder, name), "export const credits = 0.5;\n")


# The events the 16.8 probe is audited for. The hook (fixture.AUDIT) appends each to a file as it
# happens, so an event raised in a forked child (its exec, a Python open of a bundle) is kept;
# a fork is recorded too, and the probe may not fork at all.
AUGGIE_EVENTS = ("open", "socket.connect", "http.client.connect", "urllib.Request",
                 "subprocess.Popen", "os.exec", "os.posix_spawn", "os.spawn", "os.system",
                 "os.fork", "os.forkpty")


@step(r"the Auggie usage is read under an audit hook")
def audited(ctx):
    code = fx.AUDIT + (
        "import json, agentik_harness\nfrom agentik_harness import band\n"
        "r = band.read_auggie_usage(refresh=True)\n"
        "print(json.dumps({'ratio': r.get('used_ratio')}))\n")
    ratio = fx.child_json(ctx, code, env=fx.audit_env(ctx, *AUGGIE_EVENTS))["ratio"]
    seen, children, forks = [], [], []
    for event, *args in fx.audit_events(ctx):
        if event == "open" and str(args[0]).endswith((".js", ".mjs", ".cjs")):
            seen.append(["open", str(args[0])])
        elif event in ("socket.connect", "http.client.connect", "urllib.Request"):
            seen.append([event, repr(args)[:200]])
        elif event == "subprocess.Popen":
            argv = args[1] if isinstance(args[1], list) else [args[1]]
            children.append([str(a) for a in argv])
        elif event in ("os.exec", "os.posix_spawn"):
            children.append([str(args[0])])
        elif event == "os.spawn":
            children.append([str(args[1])])
        elif event == "os.system":
            children.append(["/bin/sh", "-c", str(args[0])])
        elif event in ("os.fork", "os.forkpty"):
            forks.append(event)
    ctx.audit = {"seen": seen, "children": children, "forks": forks, "ratio": ratio}


@step(r"no JavaScript file was opened and no connection made")
def no_js(ctx):
    assert ctx.audit["seen"] == [] and ctx.audit["ratio"] is None, ctx.audit


def found(ctx, name):
    if os.sep in name:
        return name
    return shutil.which(name, path=ctx.env["PATH"]) or name


@step(r"no process was started but the stub auggie")
def only_auggie(ctx):
    # A child outside the interpreter (a `cat` of the bundle, a `curl`) escapes the hook's open
    # and connect events; the probe may start the stub alone, and never forks: a forked child
    # can exec or open past any list of names.
    assert not ctx.audit["forks"], ctx.audit
    stub = os.path.realpath(os.path.join(ctx.stubs, "auggie"))
    others = [c for c in ctx.audit["children"]
              if not c or os.path.realpath(found(ctx, c[0])) != stub]
    assert not others, ctx.audit["children"]


@step(r"band runs for the auggie driver as an? (driver|worker|service) caller(| in JSON)")
def band(ctx, role, as_json):
    argv = ["band", "--driver", "auggie", "--repo", ctx.top] + (["--json"] if as_json else [])
    ctx.p = fx.harness(ctx, *argv, env=env(ctx, AGENTIK_DRIVER="auggie", AGENTIK_ROLE=role))
    assert "Traceback" not in ctx.p.stderr, ctx.p.stderr[-1500:]


@step(r"band exits 3 reading available false")
def band_3(ctx):
    p = ctx.p
    assert p.returncode == 3, (p.returncode, p.stdout[-400:], p.stderr[-400:])
    assert json.loads(p.stdout)["available"] is False, p.stdout[-400:]


@step(r"band exits 1 with remediation lines indented by four spaces that set no role variable")
def band_1(ctx):
    p = ctx.p
    assert p.returncode == 1, (p.returncode, p.stdout[-400:], p.stderr[-400:])
    text = p.stdout + p.stderr
    lines = [ln for ln in text.splitlines()
             if ln.strip() in ("auggie account status", "agentik harness quota --driver claude")]
    assert len(lines) == 2, text[-800:]
    assert all(ln.startswith("    ") and not ln.startswith("     ") for ln in lines), lines
    assert not any("AGENTIK_ROLE" in ln for ln in lines), lines
