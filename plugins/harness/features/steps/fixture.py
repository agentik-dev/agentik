"""The fixture home every feature file of this folder runs in (the row's P1); it binds no step.

scripts/gherkin-run loads each file of features/steps and runs from the plugin's root, so a
steps file imports this one as `features.steps.fixture`. Each scenario gets a temporary folder
holding its HOME, XDG_STATE_HOME, XDG_CONFIG_HOME, TMPDIR, CLAUDE_CONFIG_DIR and
AGENTIK_STATE_DB, a folder of stubs first on PATH, and its git repositories; the code under
proof runs in a child interpreter under that environment alone, never the real home, store or
queue. PYTHONPATH is the runner's own, made absolute, so a scratch copy of plugin/lib put first
on it is the code a child runs.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

TOP = os.getcwd()
CORE = "import json, os, sys, agentik_harness\nfrom agentik_core import repo_config, content_fence\n"


def _pythonpath():
    parts = [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p]
    parts = [os.path.abspath(p) for p in parts] or [os.path.join(TOP, "plugin", "lib")]
    return os.pathsep.join(parts + [TOP])


def home(ctx):
    """Make the scenario's temporary home and its environment, `ctx.env`."""
    tmp = os.path.realpath(tempfile.mkdtemp(prefix="harness-feature-"))
    ctx.cleanup(lambda: shutil.rmtree(tmp, True))
    ctx.tmp = tmp
    ctx.stubs = os.path.join(tmp, "stubs")
    ctx.home = os.path.join(tmp, "home")
    ctx.state = os.path.join(tmp, "state")
    names = {"HOME": ctx.home, "XDG_STATE_HOME": ctx.state,
             "XDG_CONFIG_HOME": os.path.join(tmp, "config"), "TMPDIR": os.path.join(tmp, "tmp"),
             "CLAUDE_CONFIG_DIR": os.path.join(tmp, "claude")}
    for path in list(names.values()) + [ctx.stubs]:
        os.makedirs(path)
    names.update({
        "AGENTIK_STATE_DB": os.path.join(ctx.state, "agentik", "state.db"),
        "AGENTIK_AGY_PLUGIN_DIR": os.path.join(ctx.home, ".gemini", "config", "plugins", "agentik-agy"),
        "PATH": ctx.stubs + os.pathsep + "/usr/bin:/bin",
        "PYTHONPATH": _pythonpath(),
        "PYTHONDONTWRITEBYTECODE": "1",
        "GIT_CONFIG_NOSYSTEM": "1",
    })
    ctx.env = names
    return ctx.env


def write(path, text, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    if mode is not None:
        os.chmod(path, mode)
    return path


def stub(ctx, name, body):
    """A Python stub named `name` first on PATH; `body` runs after `import json, os, sys`."""
    text = "#!%s\nimport json, os, sys\n%s\n" % (sys.executable, body)
    return write(os.path.join(ctx.stubs, name), text, 0o755)


def git(ctx, cwd, *args):
    ident = ["-c", "user.name=proj", "-c", "user.email=proj" + "@" + "example.invalid"]
    return subprocess.run(["git", "-C", cwd] + ident + list(args), env=ctx.env, check=True,
                          capture_output=True, text=True).stdout


def repo(ctx, name="proj", files=None, commit=True):
    """A git repository under the temporary folder holding `files` (path to text)."""
    top = os.path.join(ctx.tmp, "repos", name)
    os.makedirs(top)
    git(ctx, top, "init", "-q", "-b", "main")
    for rel, text in (files or {}).items():
        write(os.path.join(top, rel), text)
    if commit:
        git(ctx, top, "add", "-A")
        git(ctx, top, "commit", "-q", "--allow-empty", "-m", "fixture")
    return top


def run(ctx, argv, cwd=None, stdin=None, env=None):
    return subprocess.run(argv, cwd=cwd or TOP, env=env or ctx.env, input=stdin,
                          capture_output=True, text=True, timeout=90)


def child(ctx, code, *args, cwd=None, stdin=None, env=None):
    """Run `code` in a child interpreter under the fixture's environment."""
    return run(ctx, [sys.executable, "-c", code] + [str(a) for a in args], cwd, stdin, env)


def child_json(ctx, code, *args, **kw):
    """The JSON a child prints on its last line; the child must exit 0."""
    p = child(ctx, code, *args, **kw)
    assert p.returncode == 0, ("child exit", p.returncode, p.stderr[-1500:])
    lines = p.stdout.strip().splitlines()
    assert lines, ("child printed nothing", p.stderr[-800:])
    return json.loads(lines[-1])


def harness(ctx, *argv, cwd=None, stdin=None, env=None):
    """`agentik-harness <argv>` through its entry module, under the fixture's environment."""
    return run(ctx, [sys.executable, "-m", "agentik_harness.cli_entry"] + [str(a) for a in argv],
               cwd, stdin, env)
