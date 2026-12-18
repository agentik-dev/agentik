"""The fixture home the relay's feature steps share; this file binds no step.

Every scenario's HOME, XDG_STATE_HOME, TMPDIR, store, repositories and stubs live in one temporary
folder, removed after it; a stub `claude` first on PATH records each call and never reaches a model.
The Python side is the plugin/lib that PYTHONPATH reaches first, so a scratch copy put first there
is the code a scenario proves. A library statement runs in a child interpreter (the cut's fork 2).
The steps files load each other as `features.steps.<name>`: scripts/gherkin-run puts the working
folder on sys.path.
"""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile

ROOT = os.getcwd()                                  # plugins/relay: gherkin-run runs from there
STAND_IN = os.path.join(ROOT, "tests", "serve", "stand_in_child.py")
AGENTIK_STAND_IN = os.path.join(ROOT, "tests", "serve", "agentik")
CHILD_WALL = 60                                     # seconds a child may take


def lib():
    """The plugin/lib this run's PYTHONPATH reaches first."""
    import relay_serve
    return os.path.dirname(os.path.dirname(os.path.abspath(relay_serve.__file__)))


def fixture(ctx):
    """A fresh temporary home on ctx: ctx.tmp, ctx.bin, ctx.env, ctx.calls (the stub's record)."""
    tmp = os.path.realpath(tempfile.mkdtemp(prefix="relay-feature-"))
    ctx.cleanup(lambda: shutil.rmtree(tmp, True))
    ctx.tmp = tmp
    for d in ("home", "state", "tmp", "bin", "store"):
        os.makedirs(os.path.join(tmp, d))
    ctx.bin = os.path.join(tmp, "bin")
    ctx.calls = os.path.join(tmp, "claude-calls")
    top = lib()
    ctx.env = {"HOME": os.path.join(tmp, "home"), "XDG_STATE_HOME": os.path.join(tmp, "state"),
               "TMPDIR": os.path.join(tmp, "tmp"), "AGENTIK_STATE_DB": os.path.join(tmp, "store", "state.db"),
               "CLAUDE_CONFIG_DIR": os.path.join(tmp, "home", ".claude"),
               "PATH": ctx.bin + ":/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1",
               "PYTHONPATH": top + os.pathsep + os.path.join(top, "_vendor"), "LANG": "C.UTF-8"}
    return tmp


def write(path, text, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    if mode is not None:
        os.chmod(path, mode)
    return path


def stub_claude(ctx, then):
    """A stub `claude` first on PATH: it appends its arguments to ctx.calls, then runs `then`."""
    write(os.path.join(ctx.bin, "claude"),
          '#!/bin/sh\nprintf \'%%s\\n\' "$*" >> "%s"\n%s\n' % (ctx.calls, then), 0o755)


def claude_calls(ctx):
    try:
        with open(ctx.calls) as f:
            return f.read().splitlines()
    except FileNotFoundError:
        return []


def child(ctx, code, payload):
    """Run `code` in a child interpreter under the fixture home; `a` is the payload, and the
    child prints its result as one JSON line, which this returns."""
    prelude = "import json, sys\na = json.loads(sys.stdin.read())\n"
    p = subprocess.run([sys.executable, "-B", "-c", prelude + code], input=json.dumps(payload),
                       capture_output=True, text=True, env=ctx.env, cwd=ctx.tmp, timeout=CHILD_WALL)
    assert p.returncode == 0, ("the child exited %d" % p.returncode, p.stderr[-800:])
    return json.loads(p.stdout.strip().splitlines()[-1])


def mode_of(path):
    return stat.S_IMODE(os.lstat(path).st_mode)
