"""Every way into the package from this checkout finds the runner package in plugin/lib/_vendor/
(row mr3-build, review 1's B2): scripts/window-proof's tool and its control child, and the
package search and data of pyproject.toml. A site that puts plugin/lib alone on the import path
leaves `claude_session.cli` and every module that imports `agentik_runner` unable to start."""
import ast
import fnmatch
import importlib.machinery
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _window_proof():
    path = ROOT / "scripts" / "window-proof"
    return importlib.machinery.SourceFileLoader("window_proof_mr3", str(path)).load_module()


def _bare_env(tmp_path):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items()
           if k != "PYTHONPATH" and not k.startswith(("CLAUDE", "RELAY_", "XDG_"))}
    env.update(HOME=str(home), XDG_STATE_HOME=str(home / "s"), XDG_CONFIG_HOME=str(home / "c"),
               XDG_DATA_HOME=str(home / "d"), XDG_CACHE_HOME=str(home / "k"), PYTHONDONTWRITEBYTECODE="1")
    return env


def test_window_proofs_tool_starts_the_package(tmp_path):
    wp = _window_proof()
    out = tmp_path / "out"
    wp.lay(out)
    r = subprocess.run([str(out / "bin" / "agentik-session"), "--version"], cwd=str(tmp_path),
                       env=_bare_env(tmp_path), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-400:]
    assert r.stdout.split()[0] == "agentik-session", r.stdout


def test_window_proofs_control_child_imports_the_runner(tmp_path, monkeypatch):
    wp = _window_proof()
    monkeypatch.setattr(wp, "CONTROL", "import json, agentik_runner\nprint(json.dumps({'ok': 1}))\n")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("PYTHONPATH", raising=False)
    assert wp.control(tmp_path / "out", tmp_path, "claude-opus-5-5") == {"ok": 1}


def _section(text, name):
    m = re.search(r"(?ms)^\[%s\]\n(.*?)(?=^\[|\Z)" % re.escape(name), text)
    assert m, name
    out = {}
    for line in m.group(1).splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = ast.literal_eval(v.strip())
    return out


def _found(where, include):
    """setuptools' package search, top level: each folder of `where` with an __init__.py whose
    name an `include` pattern takes, mapped to the folder it was found in."""
    got = {}
    for w in where:
        base = ROOT / w
        for d in sorted(base.iterdir()):
            if (d / "__init__.py").is_file() and any(fnmatch.fnmatchcase(d.name, p) for p in include):
                got.setdefault(d.name, base)
    return got


def test_pyprojects_package_search_finds_every_package_the_entry_point_imports():
    text = (ROOT / "pyproject.toml").read_text()
    find = _section(text, "tool.setuptools.packages.find")
    got = _found(find["where"], find["include"])
    assert {"claude_session", "agentik_term", "agentik_runner"} <= set(got), sorted(got)
    assert got["agentik_runner"] == ROOT / "plugin" / "lib" / "_vendor"


def test_pyprojects_entry_point_runs_from_the_folders_it_names(tmp_path):
    text = (ROOT / "pyproject.toml").read_text()
    find = _section(text, "tool.setuptools.packages.find")
    module, func = _section(text, "project.scripts")["agentik-session"].split(":")
    paths = [str(ROOT / w) for w in find["where"]]
    code = ("import sys; sys.path[:0] = %r; sys.argv = ['agentik-session', '--version']\n"
            "from %s import %s; raise SystemExit(%s())\n" % (paths, module, func, func))
    r = subprocess.run([sys.executable, "-I", "-B", "-c", code], cwd=str(tmp_path),
                       env=_bare_env(tmp_path), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-400:]
    assert r.stdout.split()[0] == "agentik-session", r.stdout


def test_pyprojects_package_data_names_no_retired_pin():
    data = _section((ROOT / "pyproject.toml").read_text(), "tool.setuptools.package-data")
    assert "PIN" not in [f for files in data.values() for f in files], data
