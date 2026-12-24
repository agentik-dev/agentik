"""Steps of features/setup.feature: spec record 19 over `agentik-harness setup` and
`agentik_install`, run in the fixture home. The stub `claude` does what Claude Code does with
the two commands setup gives it: `plugin marketplace add` records the marketplace, its install
location this repository's top (the folder that holds the root manifest), and `plugin install`
records the plugin at the folder the manifest names. doctor.feature starts from the same home."""

import json
import os

from gherkin_run import step
from features.steps import fixture as fx

TOP = os.path.dirname(os.path.dirname(fx.TOP))  # the repository's top: plugins/harness is two below
MANIFEST = os.path.join(TOP, ".claude-plugin", "marketplace.json")
CLAUDE = r'''
a = sys.argv[1:]
cfg = os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "plugins")
os.makedirs(cfg, exist_ok=True)
with open(os.environ["FEATURE_CLAUDE_LOG"], "a") as fh:
    fh.write(json.dumps(a) + "\n")
market = os.environ["FEATURE_MARKET"]
def load(n):
    try:
        with open(os.path.join(cfg, n)) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}
def save(n, doc):
    with open(os.path.join(cfg, n), "w") as fh:
        json.dump(doc, fh)
if a[:3] == ["plugin", "marketplace", "add"]:
    k = load("known_marketplaces.json")
    k["agentik"] = {"source": {"source": "github", "repo": a[3]}, "installLocation": market}
    save("known_marketplaces.json", k)
elif a[:2] == ["plugin", "install"]:
    name = a[2].split("@")[0]
    with open(os.path.join(market, ".claude-plugin", "marketplace.json")) as fh:
        m = json.load(fh)
    root = os.path.normpath(os.path.join(market, [p["source"] for p in m["plugins"] if p["name"] == name][0]))
    with open(os.path.join(root, ".claude-plugin", "plugin.json")) as fh:
        ver = json.load(fh)["version"]
    i = load("installed_plugins.json") or {"version": 2, "plugins": {}}
    i["plugins"][a[2]] = [{"scope": "user", "version": ver, "installPath": root}]
    save("installed_plugins.json", i)
'''


def claude_calls(ctx):
    try:
        with open(ctx.claude_log, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]
    except FileNotFoundError:
        return []


def files(top):
    """{path: bytes} of each regular file under `top`."""
    seen = {}
    for folder, _dirs, names in os.walk(top):
        for name in names:
            path = os.path.join(folder, name)
            if os.path.isfile(path) and not os.path.islink(path):
                with open(path, "rb") as fh:
                    seen[path] = fh.read()
    return seen


def stamps(top):
    """{path: (size, mtime)} of each regular file under `top`, past `.git`, bytecode and
    worktree folders: what setup could write in the folder it runs in."""
    seen = {}
    for folder, dirs, names in os.walk(top):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", "node_modules", "worktrees")]
        for name in names:
            path = os.path.join(folder, name)
            st = os.lstat(path)
            if not os.path.islink(path):
                seen[path] = (st.st_size, st.st_mtime_ns)
    return seen


@step(r"a stub claude that registers this repository's top as the agentik marketplace")
def stub_claude(ctx):
    fx.stub(ctx, "claude", CLAUDE)
    ctx.claude_log = os.path.join(ctx.tmp, "claude-calls.jsonl")
    ctx.env.update(FEATURE_MARKET=TOP, FEATURE_CLAUDE_LOG=ctx.claude_log)


@step(r"setup runs for the harness from the repository's top")
def setup(ctx):
    ctx.before = files(ctx.tmp)
    ctx.top_before = stamps(TOP)
    ctx.p = fx.harness(ctx, "setup", "--yes", "--json", "--host", "claude", "harness", cwd=TOP)
    assert "Traceback" not in ctx.p.stderr, ctx.p.stderr[-1500:]
    assert ctx.p.returncode == 0, (ctx.p.returncode, ctx.p.stdout[-800:], ctx.p.stderr[-800:])


@step(r"claude was asked once to add the marketplace agentik-dev/agentik")
def asked_add(ctx):
    adds = [c for c in claude_calls(ctx) if c[:3] == ["plugin", "marketplace", "add"]]
    assert adds == [["plugin", "marketplace", "add", "agentik-dev/agentik"]], claude_calls(ctx)


@step(r"the root manifest names the agentik marketplace with 9 plugins, each by a path relative to the top")
def manifest_relative(ctx):
    with open(MANIFEST, encoding="utf-8") as fh:
        doc = json.load(fh)
    assert doc["name"] == "agentik", doc.get("name")
    plugins = doc["plugins"]
    assert len(plugins) == 9 and len({p["name"] for p in plugins}) == 9, [p["name"] for p in plugins]
    for p in plugins:
        src = p["source"]
        assert isinstance(src, str) and src.startswith("./") and ".." not in src.split("/"), p
        root = os.path.normpath(os.path.join(TOP, src))
        assert root.startswith(TOP + os.sep), p
        assert os.path.isfile(os.path.join(root, ".claude-plugin", "plugin.json")), root


@step(r"the plugin setup installed is the one the root manifest names for harness")
def installed_from_manifest(ctx):
    installs = [c for c in claude_calls(ctx) if c[:2] == ["plugin", "install"]]
    assert installs == [["plugin", "install", "harness@agentik"]], claude_calls(ctx)
    p = os.path.join(ctx.env["CLAUDE_CONFIG_DIR"], "plugins", "installed_plugins.json")
    with open(p, encoding="utf-8") as fh:
        entry = json.load(fh)["plugins"]["harness@agentik"][0]
    assert entry["installPath"] == os.path.join(TOP, "plugins", "harness", "plugin"), entry


@step(r"sources.json under the state folder records the checkout as agentik-harness")
def sources_recorded(ctx):
    path = os.path.join(ctx.state, "agentik-harness", "sources.json")
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    # the observer is this repository's component too, so a checkout of the whole repository
    # records it beside the harness; nothing else is recorded
    assert doc.get("agentik-harness") == os.path.join(TOP, "plugins", "harness"), doc
    assert set(doc) <= {"agentik-harness", "agentik-observer"}, doc
    assert doc.get("agentik-observer", os.path.join(TOP, "plugins", "observer")) == \
        os.path.join(TOP, "plugins", "observer"), doc
    # the checkout's coordinates: each component path recorded and the repository's top,
    # so a second file that keeps only the top is refused too
    ctx.coords = [v.encode() for v in doc.values()] + [TOP.encode()]


@step(r"no other file setup wrote names the checkout, but its journal of commands and the command cache")
def nowhere_else(ctx):
    coords = ctx.coords
    kept = {os.path.join(ctx.state, "agentik-harness", n) for n in ("sources.json", "setup.jsonl")}
    claude_own = os.path.join(ctx.env["CLAUDE_CONFIG_DIR"], "plugins")  # the stub's, Claude Code's own
    cache = os.path.join(ctx.home, ".cache", "agentik")
    hits = []
    for path, data in files(ctx.tmp).items():
        if path in kept or path.startswith(claude_own + os.sep) or path.startswith(cache + os.sep):
            continue
        if ctx.before.get(path) != data and any(c in data for c in coords):
            hits.append(os.path.relpath(path, ctx.tmp))
    assert not hits, hits
    for folder in (ctx.env["XDG_CONFIG_HOME"], ctx.home):
        for path, data in files(folder).items():
            assert path.startswith(cache + os.sep) or not any(c in data for c in coords), path
    # the folder setup ran in, the repository's top: a file setup added or changed there
    for path, stamp in stamps(TOP).items():
        if ctx.top_before.get(path) != stamp:
            with open(path, "rb") as fh:
                data = fh.read()
            assert not any(c in data for c in coords), os.path.relpath(path, TOP)


@step(r"a launcher ~/.local/bin/agentik-harness placed by install-cli")
def placed(ctx):
    ctx.launcher = os.path.join(ctx.home, ".local", "bin", "agentik-harness")
    p = fx.harness(ctx, "install-cli", cwd=TOP)
    assert p.returncode == 0, (p.returncode, p.stdout[-600:], p.stderr[-600:])
    ctx.old_ino = os.lstat(ctx.launcher).st_ino


@step(r"install-cli runs again, audited")
def again(ctx):
    env = fx.audit_env(ctx, "open", "os.rename", "os.remove")
    ctx.p = fx.run(ctx, fx.audited_harness_argv("install-cli"), cwd=TOP, env=env)
    assert ctx.p.returncode == 0, (ctx.p.returncode, ctx.p.stdout[-600:], ctx.p.stderr[-600:])


@step(r"the launcher was replaced by one rename from a temporary file beside it, never opened for writing")
def renamed(ctx):
    events = fx.audit_events(ctx)
    lp = ctx.launcher
    renames = [e for e in events if e[0] == "os.rename" and e[2] == lp]
    assert len(renames) == 1, renames
    src = renames[0][1]
    assert os.path.dirname(src) == os.path.dirname(lp) and src != lp, src
    writes = [e for e in events if e[0] == "open" and e[1] == lp and (e[2] or "r") != "r"]
    assert not writes, writes
    assert any(e[0] == "open" and e[1] == src and (e[2] or "r") != "r" for e in events), src


@step(r"the launcher's inode differs and no temporary file is left in ~/.local/bin")
def new_inode(ctx):
    st = os.lstat(ctx.launcher)
    assert st.st_ino != ctx.old_ino, (st.st_ino, ctx.old_ino)
    left = sorted(n for n in os.listdir(os.path.dirname(ctx.launcher)) if n.endswith(".tmp") or n.startswith("."))
    assert not left, left
