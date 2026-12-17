"""Steps of features/serve.feature: agentik-relay-serve's entry (plugin/lib/agentik-relay-serve)
run as a child over a fixture checkout. The stub `claude` hands its streamed input to the tests'
stand-in child (tests/serve/stand_in_child.py), which answers once and writes a stop request; the
stub `agentik` is the tests' stand-in, printing the fixture's profile, lines and gates."""

import fcntl
import json
import os
import shutil
import subprocess
import sys
import time

from features.steps import common
from gherkin_run import step

PROFILE = {"profile": "service", "permission_mode": "dontAsk", "allowed_tools": ["Read", "Glob"],
           "disallowed_tools": ["AskUserQuestion"]}
TIMED_SWITCH = "serve timings with no switch, with the user's layer setting serve on as a switch"
CONFIGS = {
    "absent": None,
    "a relay section with no serve": "relay:\n  look: 5\n",
    "serve off": "relay:\n  serve: off\n",
    "serve on": ("relay:\n  serve:\n    enabled: on\n    floor: 0\n    settle: 0\n    grace: 0.3\n"
                 "    look: 5\n"),
    "absent, with the user's layer setting serve on": None,
    "serve on at the top level, with no relay section": ("serve:\n  enabled: on\n  floor: 0\n  settle: 0\n"
                                                         "  grace: 0.3\n  look: 5\n"),   # F2 of review 2
    TIMED_SWITCH: "relay:\n  serve:\n    floor: 0\n    settle: 0\n    grace: 0.3\n    look: 5\n",
}
USER_LAYER = "serve:\n  model: made-model\n"
USER_LAYER_ON = {                                    # F7 of review 1: the user's layer never turns serve on
    "absent, with the user's layer setting serve on": ("serve:\n  enabled: on\n  model: made-model\n  floor: 0\n"
                                                       "  settle: 0\n  grace: 0.3\n"),
    TIMED_SWITCH: "serve: on\n",                     # F3 of review 2: the scalar form, its own branch
}
PROFILE_MODEL = {TIMED_SWITCH: "made-model"}         # the scalar user layer sets no model: the profile does


def chain_home(ctx):
    return os.path.join(ctx.env["XDG_STATE_HOME"], "agentik-relay", "serve", "proj")


def lock(ctx):
    return os.path.join(chain_home(ctx), "supervisor.lock")


def private_home(ctx):
    top = os.path.join(ctx.env["XDG_STATE_HOME"], "agentik-relay")
    for d in (top, os.path.join(top, "serve"), chain_home(ctx)):
        os.makedirs(d, mode=0o700, exist_ok=True)
        os.chmod(d, 0o700)


@step(r"a fixture checkout named proj whose configuration is (absent|absent, with the user's layer setting serve on"
      r"|serve timings with no switch, with the user's layer setting serve on as a switch"
      r"|a relay section with no serve|serve on at the top level, with no relay section|serve off|serve on)")
def checkout(ctx, config):
    tmp = common.fixture(ctx)
    ctx.checkout = os.path.join(tmp, "proj")
    os.makedirs(ctx.checkout)
    subprocess.run(["git", "init", "-q", ctx.checkout], check=True, env=ctx.env)
    if CONFIGS[config] is not None:
        common.write(os.path.join(ctx.checkout, ".claude", "agentik", "config.yaml"), CONFIGS[config])
    common.write(os.path.join(ctx.env["HOME"], ".config", "agentik", "relay", "config.yaml"),
                 USER_LAYER_ON.get(config, USER_LAYER))
    fx, kid = os.path.join(tmp, "fx"), os.path.join(tmp, "child")
    os.makedirs(fx)
    os.makedirs(kid)
    profile = dict(PROFILE, model=PROFILE_MODEL[config]) if config in PROFILE_MODEL else PROFILE
    for name, obj in (("profile", profile), ("lines", {"checkout": ctx.checkout, "to": []}),
                      ("gates", {"chain": "proj", "jobs": []})):
        common.write(os.path.join(fx, name + ".json"), json.dumps(obj))
    shutil.copy(common.AGENTIK_STAND_IN, os.path.join(ctx.bin, "agentik"))
    common.stub_claude(ctx, 'exec "%s" -B "%s" "$@"' % (sys.executable, common.STAND_IN))
    ctx.env.update({"FIXTURES": fx, "STAND_IN_DIR": kid, "STAND_IN_MODE": "stop-after-1",
                    "STAND_IN_STOP": os.path.join(chain_home(ctx), "stop"), "CLAUDE_SESSION_DEPTH": "1"})


@step(r"the chain's lock file is (absent|left at mode 0644)")
def lock_before(ctx, before):
    if before == "absent":
        return
    private_home(ctx)
    common.write(lock(ctx), "", 0o644)
    assert common.mode_of(lock(ctx)) == 0o644


@step(r"another process holds the chain's lock(?: (exclusively|shared))?")
def held(ctx, how=None):
    """A shared hold (F1 of review 2) is refused only by an exclusive flock of serve's own: a
    shared one of serve's would be granted beside it."""
    private_home(ctx)
    fd = os.open(lock(ctx), os.O_RDWR | os.O_CREAT, 0o600)
    ctx.cleanup(lambda: os.close(fd))
    fcntl.flock(fd, (fcntl.LOCK_SH if how == "shared" else fcntl.LOCK_EX) | fcntl.LOCK_NB)


@step(r"the chain's lock path is a symbolic link to a file outside the state folder")
def linked(ctx):
    private_home(ctx)
    ctx.target = common.write(os.path.join(ctx.tmp, "elsewhere", "target"), "keep\n", 0o644)
    os.symlink(ctx.target, lock(ctx))


@step(r"serve runs over the checkout(?: until its first answer)?")
def run_serve(ctx):
    entry = os.path.join(common.lib(), "agentik-relay-serve")
    began = time.monotonic()
    ctx.p = subprocess.run([sys.executable, "-I", "-B", entry, "serve", ctx.checkout, "--profile", "service",
                            "--foreground"], capture_output=True, text=True, env=ctx.env, cwd=ctx.checkout,
                           timeout=common.CHILD_WALL)
    ctx.took = time.monotonic() - began


PAST_PRE_CHECK = """import os, sys
lib = os.path.dirname(a["entry"])
sys.path[:0] = [lib, os.path.join(lib, "_vendor")]
import agentik_install
agentik_install.restore_parent_env()
from relay_serve import cli
cli.held_by_other = lambda path: False       # the pre-check passes: the supervisor's own flock must refuse
raise SystemExit(cli.main(a["argv"]))
"""


class Timed:
    """A child that outlived the wall: no exit code, its stderr empty."""
    returncode, stderr = None, ""


@step(r"serve runs over the checkout with its pre-check of the lock passing")
def run_serve_past_pre_check(ctx):
    """The supervisor's own flock, not held_by_other's read before it, meets the held lock (F2 of
    review 1): the entry's preamble in a child, held_by_other replaced, then the CLI's main."""
    entry = os.path.join(common.lib(), "agentik-relay-serve")
    code = "import json, sys\na = json.loads(sys.stdin.read())\n" + PAST_PRE_CHECK
    payload = {"entry": entry, "argv": ["serve", ctx.checkout, "--profile", "service", "--foreground"]}
    began = time.monotonic()
    try:
        ctx.p = subprocess.run([sys.executable, "-I", "-B", "-c", code], input=json.dumps(payload),
                               capture_output=True, text=True, env=ctx.env, cwd=ctx.checkout, timeout=10)
    except subprocess.TimeoutExpired:
        ctx.p = Timed()
    ctx.took = time.monotonic() - began


@step(r"serve exits (\d+)")
def exits(ctx, code):
    assert ctx.p.returncode == int(code), ("exit", ctx.p.returncode, ctx.p.stderr[-800:])
    assert "Traceback" not in ctx.p.stderr, ctx.p.stderr[-800:]


@step(r"serve exits 2 naming the serve on switch")
def exits_not_served(ctx):
    exits(ctx, "2")
    assert "serve: on" in ctx.p.stderr, ctx.p.stderr


@step(r"serve exits 2 saying the lock is held by another process")
def exits_held(ctx):
    exits(ctx, "2")
    assert "lock is held by another process" in ctx.p.stderr, ctx.p.stderr


@step(r"serve returned within (\d+) seconds")
def within(ctx, seconds):
    assert ctx.took < int(seconds), ctx.took


@step(r"the stub claude was never called")
def never_called(ctx):
    assert common.claude_calls(ctx) == [], common.claude_calls(ctx)
    assert os.listdir(ctx.env["STAND_IN_DIR"]) == [], os.listdir(ctx.env["STAND_IN_DIR"])


@step(r"serve made no state folder for the chain")
def no_state(ctx):
    assert not os.path.lexists(chain_home(ctx)), os.listdir(ctx.env["XDG_STATE_HOME"])


@step(r"the chain's lock file is a plain file of mode 0600")
def lock_after(ctx):
    assert common.claude_calls(ctx), "the stub claude was never called"
    st = os.lstat(lock(ctx))
    assert not os.path.islink(lock(ctx)) and os.path.isfile(lock(ctx)), lock(ctx)
    assert common.mode_of(lock(ctx)) == 0o600, oct(st.st_mode)


@step(r"the link's target is unchanged")
def target_kept(ctx):
    assert os.path.islink(lock(ctx)), lock(ctx)
    with open(ctx.target) as f:
        assert f.read() == "keep\n"
    assert common.mode_of(ctx.target) == 0o644, oct(common.mode_of(ctx.target))
