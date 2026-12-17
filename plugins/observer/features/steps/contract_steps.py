"""Steps of features/contract.feature: statements 8.1 to 8.3 of spec record 8.

scripts/gherkin-run loads this file; `make acceptance` runs it from the component's folder with
PYTHONPATH=., as the tests import the package. Each verb runs in a child interpreter, the one
running these steps, from the folder that holds the `observer` package as this interpreter finds
it. The runner puts the working folder first on sys.path unless it is there already, so the
package proven is the working folder's: to prove a mutant, copy the whole component folder, edit
the copy, and run the runner from inside the copy with the copy on PYTHONPATH. A copy named on
PYTHONPATH alone, run from another folder, is not the one proven. The fixture home is a temporary
folder holding HOME, XDG_STATE_HOME, XDG_CONFIG_HOME, CLAUDE_CONFIG_DIR and TMPDIR; the child's
environment is built whole, so no variable of the caller's reaches it.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile

from gherkin_run import step

# The root keys `doctor --json` printed at 806a94920, the commit before the one that set the
# describe contract (946405691): doctor_facts()'s keys there, less `spec`, which doctor() kept
# out of the JSON (packet ob8-spec-moves R6).
ROOT_KEYS_BEFORE = ("version", "ok", "session", "relay", "harness", "observer", "agents", "config")

# Run under `python3 -I -S`: no PYTHON* variable, no site, no user site. It puts the package's
# folder first on sys.path, runs the verb through the entry pyproject.toml names, and at exit
# writes each module the run imported, one line each: name, origin, file. It imports nothing the
# interpreter had not loaded before it ran (sys and atexit are built in).
RECORDER = r"""
import sys, atexit
top, record, verb = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, top)
sys.argv = ["agentik-observer", verb, "--json"]
def _record():
    with open(record, "w") as out:
        for name, mod in sorted(sys.modules.items()):
            spec = getattr(mod, "__spec__", None)
            origin = getattr(spec, "origin", None) or ""
            out.write("%s\t%s\t%s\n" % (name, origin, getattr(mod, "__file__", None) or ""))
atexit.register(_record)
from observer.cli import main
sys.exit(main())
"""

WALL = 60


def package_top():
    """The folder that holds the `observer` package this interpreter imports."""
    spec = importlib.util.find_spec("observer")
    assert spec is not None and spec.submodule_search_locations, "no observer package on sys.path"
    return os.path.dirname(os.path.realpath(list(spec.submodule_search_locations)[0]))


@step(r"a (bare|session|full|legacy|readonly) fixture home")
def fixture_home(ctx, kind):
    """bare: no state root, so doctor's run is not ok. session: the session state root holds one
    session folder. full: as session, and the relay
    and harness state roots hold one folder each, the observer's config file is present, and stubs
    of agentik-spec and agentik-agents are first on PATH, so a read taken only on those paths is
    run too. A stub answers `describe --json` with a describe/1 object, as the real program does,
    prints nothing else and exits 0. legacy: each root found another way than by its
    agentik name, and two folders in each: the session root by its environment override, the relay
    root by its old name, the harness root by its name. readonly: as session, and the state home
    is not writable, so the observer's state root cannot be made and doctor exits 1."""
    base = os.path.realpath(tempfile.mkdtemp(prefix="observer-contract-"))
    locked = []

    def remove():
        for path in locked:
            os.chmod(path, 0o700)
        shutil.rmtree(base, ignore_errors=True)

    ctx.cleanup(remove)
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
    for name, sub in (("HOME", "home"), ("XDG_STATE_HOME", "home/.local/state"),
                      ("XDG_CONFIG_HOME", "home/.config"), ("CLAUDE_CONFIG_DIR", "home/.claude"),
                      ("TMPDIR", "tmp")):
        env[name] = os.path.join(base, sub)
        os.makedirs(env[name], exist_ok=True)
    state = env["XDG_STATE_HOME"]
    if kind in ("session", "full", "readonly"):
        os.makedirs(os.path.join(state, "agentik-session", "sessions", "s1"))
    if kind == "full":
        os.makedirs(os.path.join(state, "agentik-relay", "nights", "n1"))
        os.makedirs(os.path.join(state, "agentik-harness", "sessions", "h1"))
        config = os.path.join(env["XDG_CONFIG_HOME"], "agentik", "observer")
        os.makedirs(config)
        with open(os.path.join(config, "config.yaml"), "w", encoding="utf-8") as f:
            f.write("# a fixture: the observer reads no key of it yet\n")
        bin_dir = os.path.join(base, "bin")
        os.makedirs(bin_dir)
        for name in ("agentik-spec", "agentik-agents"):
            stub = os.path.join(bin_dir, name)
            answer = json.dumps({"schema": "agentik.describe/1", "ok": True,
                                 "tool": name[len("agentik-"):], "version": "0.0.0"})
            with open(stub, "w", encoding="utf-8") as f:
                f.write("#!/bin/sh\nif [ \"$1\" = describe ] && [ \"$2\" = --json ]; then\n"
                        "  printf '%%s\\n' '%s'\nfi\nexit 0\n" % answer)
            os.chmod(stub, 0o755)
        env["PATH"] = bin_dir + os.pathsep + env["PATH"]
    if kind == "legacy":
        session = os.path.join(base, "session-override")
        env["AGENTIK_SESSION_STATE"] = session
        for root, child in ((session, "sessions"), (os.path.join(state, "agent-relay"), "nights"),
                            (os.path.join(state, "agentik-harness"), "sessions")):
            for leaf in ("a", "b"):
                os.makedirs(os.path.join(root, child, leaf))
    if kind == "readonly":
        os.chmod(state, 0o500)
        locked.append(state)
    ctx.base, ctx.env, ctx.top = base, env, package_top()


def plain(ctx, verb):
    """The verb as the tests run it: this interpreter, site on, the package's folder on the path."""
    env = dict(ctx.env, PYTHONPATH=ctx.top, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, "-B", "-m", "observer", verb, "--json"], env=env,
                          cwd=ctx.env["HOME"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True, timeout=WALL)


def json_object(p):
    assert "Traceback" not in p.stderr, ("the verb raised", p.stderr[-600:])
    try:
        got = json.loads(p.stdout)
    except ValueError:
        raise AssertionError(("standard output is not JSON", p.stdout[:300], p.stderr[-300:]))
    assert isinstance(got, dict), ("standard output is not a JSON object", p.stdout[:300])
    return got


@step(r"(describe|doctor) --json runs as python3 -I -S, recording the modules it imports")
def isolated(ctx, verb):
    ctx.verb = verb
    ctx.record = os.path.join(ctx.base, "modules-%s.txt" % verb)
    ctx.p = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", RECORDER, ctx.top, ctx.record,
                            verb], env=ctx.env, cwd=ctx.env["HOME"], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True, timeout=WALL)


@step(r"it exits (\d+), as the same verb run with site on, and prints the same JSON")
def same_exit(ctx, code):
    before = plain(ctx, ctx.verb)
    assert before.returncode == int(code), ("the run with site on", before.returncode,
                                            before.stderr[-600:])
    assert ctx.p.returncode == before.returncode, ("exit under -I -S", ctx.p.returncode,
                                                   "with site on", before.returncode,
                                                   ctx.p.stderr[-600:])
    assert json_object(ctx.p) == json_object(before), ("the JSON differs under -I -S",
                                                       ctx.p.stdout[:300], before.stdout[:300])


def stdlib_dirs():
    paths = sysconfig.get_paths()
    return [os.path.realpath(paths[k]) for k in ("stdlib", "platstdlib") if paths.get(k)]


def own_or_stdlib(top, name, origin, path):
    """Whether one recorded module is of the standard library or the observer's own."""
    if name == "__main__":
        return True
    if origin in ("built-in", "frozen"):
        return True
    if not path:
        return False
    real = os.path.realpath(path)
    if name == "observer" or name.startswith("observer."):
        return real.startswith(os.path.join(top, "observer") + os.sep)
    for lib in stdlib_dirs():
        if real.startswith(lib + os.sep):
            rest = real[len(lib) + 1:].split(os.sep)
            return "site-packages" not in rest and "dist-packages" not in rest
    return False


@step(r"every module the run imported is of the standard library or the observer's own")
def only_stdlib(ctx):
    assert os.path.isfile(ctx.record), ("the run wrote no module record", ctx.p.stderr[-600:])
    with open(ctx.record, encoding="utf-8") as f:
        rows = [line.rstrip("\n").split("\t") for line in f if line.strip()]
    assert any(r[0] == "observer.cli" for r in rows), ("observer.cli is not in the record", rows[:5])
    others = [r for r in rows if not own_or_stdlib(ctx.top, *r)]
    assert not others, ("modules of neither the standard library nor the observer", others)


@step(r"(describe|doctor) --json runs in the fixture home")
def runs(ctx, verb):
    ctx.verb = verb
    ctx.p = plain(ctx, verb)


@step(r"it exits (\d+) with one JSON object")
def exits_with_object(ctx, code):
    assert ctx.p.returncode == int(code), ("exit", ctx.p.returncode, ctx.p.stderr[-600:])
    ctx.got = json_object(ctx.p)


@step(r"the object holds each root fact key doctor --json printed before the describe contract")
def keys_kept(ctx):
    lost = [k for k in ROOT_KEYS_BEFORE if k not in ctx.got]
    assert not lost, ("root keys lost since 806a94920", lost, sorted(ctx.got))


@step(r"the object is agentik.describe/1 and holds no top-level key spec")
def no_spec(ctx):
    assert ctx.got.get("schema") == "agentik.describe/1", ("schema", ctx.got.get("schema"))
    assert "spec" not in ctx.got, ("describe --json prints a top-level spec key", ctx.got["spec"])
