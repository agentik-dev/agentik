"""r1-m2-launch: the launch module is the runner core's, in the plugin's vendored bundle,
plugin/lib/_vendor/ (the root's make build-plugins; mr3-build).

One module object serves the CLI, the chain and the tests (a test that rebinds a global
of it reaches every caller); the core's LaunchConfig protocol names nothing SessionConfig
lacks; the bundle's MANIFEST.sha256 lists exactly the bundled files and their digests hold
(the root's build-plugins --check holds them equal to the source); and no claude_session
module imports a launch module of its own.

r1-m3-chain-args: chain's argument reader and process layer are the core's claude_args and
process; chain re-exports each name as the same object, chain.Effects takes the eleven
process methods from ProcessEffects, no other session module binds a moved name by a
`from` import of chain (a patch on chain.<name> reaches every caller), and no core
function calls a name tests patch on chain.

r1-m5-land-train: land and train are the core's; session's land.py and train.py re-export, by
one explicit import list each, the names session's modules and tests read, each the same
object as the core's; neither list holds a global a landing or a train rebinds, nor a name
nobody reads; and no test or module rebinds a re-exported name on session's land or train.
"""

import ast
import dataclasses
import subprocess
import warnings
from pathlib import Path

from agentik_runner import claude_args, launch, process
from agentik_runner import land as runner_land, train as runner_train
from claude_session import chain, cli, land, train
from claude_session.sessionconfig import SessionConfig

ROOT = Path(__file__).resolve().parent.parent
LIB = ROOT / "plugin" / "lib"
VENDOR = LIB / "_vendor"
LIST = VENDOR / "MANIFEST.sha256"


def test_one_module_object():
    assert cli.launch is launch
    assert chain.launch is launch
    assert Path(launch.__file__).resolve() == VENDOR / "agentik_runner" / "launch.py"


def test_session_config_has_every_name_launch_config_lists():
    fields = {f.name for f in dataclasses.fields(SessionConfig)}
    attrs = set(launch.LaunchConfig.__annotations__)
    methods = {n for n, v in vars(launch.LaunchConfig).items()
               if callable(v) and not n.startswith("_")}
    assert "name" in attrs and "validate" in methods
    assert sorted(attrs - fields) == []
    assert [m for m in sorted(methods) if not callable(getattr(SessionConfig, m, None))] == []


def test_the_pin_list_is_exact_and_holds():
    listed = sorted(line.split("  ", 1)[1] for line in LIST.read_text().splitlines()
                    if line and not line.startswith("#"))
    on_disk = sorted(str(p.relative_to(VENDOR)) for p in VENDOR.rglob("*")
                     if p.is_file() and p.name != LIST.name and "__pycache__" not in p.parts)
    assert listed == on_disk
    assert "agentik_runner/launch.py" in listed
    subprocess.run(["shasum", "-a", "256", "-c", "--status", LIST.name], cwd=VENDOR, check=True)
    assert "# agentik_runner packages/agentik_runner/agentik_runner" in LIST.read_text().splitlines()


def _imports_own_launch(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            own = node.level > 0 or (node.module or "").split(".")[0] == "claude_session"
            mod = (node.module or "").split(".")
            if own and ("launch" in mod or (any(a.name == "launch" for a in node.names))):
                return node.lineno
        if isinstance(node, ast.Import) and any(a.name == "claude_session.launch" for a in node.names):
            return node.lineno
    return None


def test_no_session_module_imports_a_launch_of_its_own():
    hits = []
    for path in sorted((LIB / "claude_session").rglob("*.py")):
        line = _imports_own_launch(ast.parse(path.read_text(encoding="utf-8"), str(path)))
        if line:
            hits.append(f"{path.relative_to(ROOT)}:{line}")
    assert hits == []
    assert not (LIB / "claude_session" / "launch.py").exists()
    # the probe itself catches each form
    for text in ("from . import gate, launch\n", "from .launch import build\n",
                 "from claude_session import launch\n", "import claude_session.launch\n"):
        assert _imports_own_launch(ast.parse(text)) == 1, text
    assert _imports_own_launch(ast.parse("from agentik_runner import launch\n")) is None


MOVED = {
    claude_args: ("ALLOWED", "FORBIDDEN", "_BARE", "_LISTS", "_PRINT", "_COMPACT", "_LOOP",
                  "_EVERY", "_MINUTES", "_scan", "prompt_gap", "options", "prints", "long_loop"),
    process: ("termios", "on_tty", "_lstart", "_status"),
}
ELEVEN = ("now", "monotonic", "sleep", "uuid", "environ", "spawn", "wait", "send", "say",
          "tty_save", "tty_restore")
SIX = ("gate_start", "append", "halt", "reconcile", "restarts", "processes")
PATCHED = {"on_tty", "_lstart", "_status"}


def test_every_moved_name_is_one_object_in_chain_and_the_core():
    assert chain.process is process
    for mod, names in MOVED.items():
        for name in names:
            assert getattr(chain, name) is getattr(mod, name), name
    assert Path(process.__file__).resolve() == VENDOR / "agentik_runner" / "process.py"
    assert Path(claude_args.__file__).resolve() == VENDOR / "agentik_runner" / "claude_args.py"


def test_effects_takes_the_eleven_from_process_effects_and_keeps_its_six():
    assert process.ProcessEffects in chain.Effects.__mro__
    own = vars(chain.Effects)
    assert [m for m in ELEVEN if m in own] == []
    for m in ELEVEN:
        assert getattr(chain.Effects, m) is getattr(process.ProcessEffects, m), m
    assert [m for m in SIX if m not in own] == []


def _moved_from_chain(tree):
    names = {n for ns in MOVED.values() for n in ns}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if (node.level == 1 and mod == "chain") or mod == "claude_session.chain":
                if any(a.name in names or a.name == "*" for a in node.names):
                    return node.lineno
    return None


def test_no_session_module_binds_a_moved_name_from_chain():
    hits = []
    for path in sorted((LIB / "claude_session").rglob("*.py")):
        if path.name == "chain.py":
            continue
        line = _moved_from_chain(ast.parse(path.read_text(encoding="utf-8"), str(path)))
        if line:
            hits.append(f"{path.relative_to(ROOT)}:{line}")
    assert hits == []
    for text in ("from .chain import on_tty\n", "from claude_session.chain import prints\n",
                 "from .chain import *\n"):
        assert _moved_from_chain(ast.parse(text)) == 1, text
    assert _moved_from_chain(ast.parse("from . import chain\n")) is None


def _calls_patched(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
            if name in PATCHED:
                return node.lineno
    return None


def test_no_core_function_calls_a_name_tests_patch_on_chain():
    hits = []
    for path in sorted((VENDOR / "agentik_runner").rglob("*.py")):
        line = _calls_patched(ast.parse(path.read_text(encoding="utf-8"), str(path)))
        if line:
            hits.append(f"{path.relative_to(ROOT)}:{line}")
    assert hits == []
    assert _calls_patched(ast.parse("x = _status(rc)\n")) == 1
    assert _calls_patched(ast.parse("process.on_tty()\n")) == 1


REBINDS = {
    "land": {"REACHED", "STANDS", "LEFT", "UNSCANNED", "READIED", "PLUGIN", "KEPT", "TAIL"},
    "train": {"STEP", "CAR", "MOVED", "FIRST", "TRIED", "CLEANING", "REPO", "CARS"},
}
SESSION = {"land": LIB / "claude_session" / "land.py", "train": LIB / "claude_session" / "train.py"}


def _listed(name):
    """The names session's module imports from the core's module of the same name."""
    tree = ast.parse(SESSION[name].read_text(encoding="utf-8"))
    return [a.asname or a.name for n in tree.body if isinstance(n, ast.ImportFrom)
            and n.module == "agentik_runner." + name for a in n.names]


def _sources():
    for base in ("plugin", "tests"):
        for path in sorted((ROOT / base).rglob("*.py")):
            if "agentik_runner" not in path.parts and path.name != "test_r1_runner.py":
                with warnings.catch_warnings():     # a test file's own bad escape is not ours
                    warnings.simplefilter("ignore", SyntaxWarning)
                    yield path, ast.parse(path.read_text(encoding="utf-8"), str(path))


def test_every_re_exported_name_is_one_object_in_session_and_the_core():
    assert land._runner is runner_land and train._runner is runner_train
    assert Path(runner_land.__file__).resolve() == VENDOR / "agentik_runner" / "land.py"
    assert Path(runner_train.__file__).resolve() == VENDOR / "agentik_runner" / "train.py"
    for mod, core in ((land, runner_land), (train, runner_train)):
        names = _listed(mod.__name__.rsplit(".", 1)[1])
        assert names and "*" not in names
        for name in names:
            assert getattr(mod, name) is getattr(core, name), name


def _reads(tree, base):
    """Each `<base>.<name>` read in `tree`; a `setattr(<base>, "<name>", ...)` counts too."""
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
                and node.value.id == base:
            out.add(node.attr)
    return out


def test_the_import_lists_hold_no_rebinding_global_and_no_name_nobody_reads():
    for name in ("land", "train"):
        listed = set(_listed(name))
        assert listed & REBINDS[name] == set(), name
        read = set()
        for path, tree in _sources():
            if path != SESSION[name]:
                read |= _reads(tree, name)
        if name == "land":    # the check proof's own bodies read some by their bare name
            tree = ast.parse(SESSION["land"].read_text(encoding="utf-8"))
            read |= {n.id for d in tree.body if isinstance(d, (ast.FunctionDef, ast.ClassDef))
                     for n in ast.walk(d) if isinstance(n, ast.Name)}
        assert sorted(listed - read) == [], name
    assert _reads(ast.parse("land.read(x)\nland.MAIN\n"), "land") == {"read", "MAIN"}


def _rebinds(tree, names):
    """The line of a `setattr(land|train, "<name>", ...)`, a `patch.object` of one, or a
    `land.<name> = ...` for a listed name; None."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            fname = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
            if fname in ("setattr", "object") and len(node.args) >= 2 \
                    and isinstance(node.args[0], ast.Name) and node.args[0].id in names \
                    and isinstance(node.args[1], ast.Constant) \
                    and node.args[1].value in names[node.args[0].id]:
                return node.lineno
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] \
            if isinstance(node, (ast.AugAssign, ast.AnnAssign)) else []
        for t in targets:
            if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) \
                    and t.value.id in names and t.attr in names[t.value.id]:
                return node.lineno
    return None


def test_no_test_or_module_rebinds_a_re_exported_name():
    names = {"land": set(_listed("land")), "train": set(_listed("train"))}
    hits = []
    for path, tree in _sources():
        line = _rebinds(tree, names)
        if line:
            hits.append(f"{path.relative_to(ROOT)}:{line}")
    assert hits == []
    for text in ('monkeypatch.setattr(land, "run", f)\n', "land.read = f\n",
                 'mock.patch.object(train, "USAGE", "x")\n', "train.shape += 1\n"):
        assert _rebinds(ast.parse(text), names) == 1, text
    assert _rebinds(ast.parse('setattr(runner_land, "run", f)\nland.SessionChecks = f\n'),
                    names) is None
