"""Offline packaging check. Only the temporary interpreter receives a wheel."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]


def smoke(tmp: Path) -> None:
    env = {"HOME": str(tmp), "PATH": os.environ["PATH"], "TMPDIR": str(tmp),
           "PIP_CONFIG_FILE": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": os.devnull, "AGENTIK_PYTHON": sys.executable,
           "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1"}

    def run(*args):
        return subprocess.run(args, cwd=tmp, env=env, check=True, timeout=120,
                              stdout=subprocess.PIPE, encoding="utf-8").stdout

    source = tmp / "source"
    shutil.copytree(ROOT / "plugin", source / "plugin",
                    ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
    shutil.copy2(ROOT / "pyproject.toml", source)
    pip = (sys.executable, "-I", "-m", "pip", "--disable-pip-version-check", "--no-cache-dir")
    run(*pip, "wheel", "--no-index", "--no-build-isolation", "--no-deps", source)
    wheel, = tmp.glob("*.whl")
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        for pkg in ("agentik_term", "decisions"):
            for file in (source / "plugin/lib" / pkg).glob("*.py"):
                if pkg + "/" + file.name not in names:
                    raise AssertionError("missing " + file.name)
        for file in ("agentik_install.py", "agentik_records.py",
                     "decisions/axes.md", "agentik_term/messages.md"):
            if file not in names:
                raise AssertionError("missing " + file)
    venv = tmp / "venv"
    run(sys.executable, "-I", "-m", "venv", "--without-pip", venv)
    python = venv / "bin/python"
    run(*pip, "--python", python, "install", "--no-index", "--no-deps", wheel)
    run(python, "-I", "-c", "import agentik_install, agentik_records; "
        "from agentik_term import catalogue; assert catalogue.load()")
    run(python, "-I", "-m", "decisions", "--help")
    run("git", "init", "-q", ".")
    ledger = tmp / "DECISIONS.md"
    ledger.write_text("---\nformat: 2\n---\n", encoding="utf-8")
    (tmp / "decisions").mkdir()
    axes = (source / "plugin/lib/decisions/axes.md").read_text(encoding="utf-8")
    for cli in (venv / "bin/agentik-decisions", venv / "bin/decisions",
                source / "plugin/bin/agentik-decisions"):
        if not run(cli, "--help").strip():
            raise AssertionError("empty help")
        if not json.loads(run(cli, "describe", "--json"))["ok"]:
            raise AssertionError("describe failed")
        if run(cli, "--ledger", ledger, "prefs", "--axes") != axes:
            raise AssertionError("wrong design axes")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="decisions-wheel-") as folder:
        smoke(Path(folder))
    print("wheel and plugin smoke passed")
