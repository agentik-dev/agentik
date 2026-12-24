"""Wish-list row n539: a pipe at the plugin's own `plugin.json` or the shipped `profiles.yaml`,
both read at import, no longer holds the import (and so a hook): each is opened without waiting
and read only where it is a regular file, as `instructionguard._read_list` reads. A regular file
is read as before. Every tree is a copy in a temp folder.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

from _timing import scaled

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugin"
WALL = scaled(8)


def _tree(tmp: Path) -> Path:
    top = tmp / "plugin"
    shutil.copytree(PLUGIN / ".claude-plugin", top / ".claude-plugin")
    shutil.copytree(PLUGIN / "lib" / "claude_session", top / "lib" / "claude_session",
                    ignore=shutil.ignore_patterns("__pycache__"))
    return top


def _import(top: Path) -> subprocess.CompletedProcess:
    code = ("import claude_session as c, claude_session.resolver as r; "
            "print(c.SEMVER); print(r._SHIPPED_AT_IMPORT[1] is None)")
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, "-c", code], cwd=str(top / "lib"), env=env,
                          capture_output=True, text=True, timeout=WALL)


def _pipe(path: Path) -> None:
    path.unlink()
    os.mkfifo(str(path))


def test_pipe_at_plugin_json(tmp_path):
    top = _tree(tmp_path)
    _pipe(top / ".claude-plugin" / "plugin.json")
    out = _import(top)
    assert out.returncode == 0, out.stderr
    assert out.stdout.split() == ["0.0.0-unknown", "False"]


def test_pipe_at_profiles(tmp_path):
    top = _tree(tmp_path)
    _pipe(top / "lib" / "claude_session" / "profiles.yaml")
    out = _import(top)
    assert out.returncode == 0, out.stderr
    assert out.stdout.split()[1] == "True"


def test_regular_files_read_as_before(tmp_path):
    top = _tree(tmp_path)
    out = _import(top)
    assert out.returncode == 0, out.stderr
    version, empty = out.stdout.split()
    assert version != "0.0.0-unknown" and empty == "False"
