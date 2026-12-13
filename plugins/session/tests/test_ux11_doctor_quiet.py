"""ux11-doctor-quiet: the plugin's loaded descriptions fit the 1,024 B ceiling (GUIDE §1), with
the owner-typed commands hidden (R1), and `make check` runs the byte script (R2). R3, the
`two-places` warn, is tested beside its siblings in test_g1_instructions.py."""
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "plugin-description-bytes"
HIDDEN = ("install-cli", "report", "gate", "profile", "checkpoint", "setup")


def _bytes(plugin: Path, cwd: Path = ROOT):
    return subprocess.run([sys.executable, str(SCRIPT), str(plugin)], cwd=cwd,
                          capture_output=True, text=True, timeout=60)


def _front(path: Path) -> str:
    return path.read_text().split("---")[1]


def test_r1_the_plugin_is_under_the_ceiling():
    p = _bytes(ROOT / "plugin")
    assert p.returncode == 0, p.stdout + p.stderr
    total = int(re.search(r"^total (\d+) of 1024 B$", p.stdout, re.M).group(1))
    assert total <= 1024


@pytest.mark.parametrize("verb", HIDDEN)
def test_r1_an_owner_typed_command_is_hidden(verb):
    head = _front(ROOT / "plugin" / "commands" / f"{verb}.md")
    assert re.search(r"^disable-model-invocation: true$", head, re.M)


def _makefile():
    return (ROOT / "Makefile").read_text()


def _recipe(target: str) -> list[str]:
    lines = _makefile().splitlines()
    i = next(n for n, line in enumerate(lines) if line.startswith(target + ":"))
    out = []
    for line in lines[i + 1:]:
        if not line.startswith("\t"):
            break
        out.append(line[1:])
    return out


def test_r2_the_target_runs_the_script_on_the_plugin():
    [line] = _recipe("descriptions")
    assert line.split()[-2:] == ["scripts/plugin-description-bytes", "plugin"]
    head = next(x for x in _makefile().splitlines() if x.startswith("check-unlocked:"))
    assert "descriptions" in head.split("##")[0].split()
    assert re.search(r"^\.PHONY:.* descriptions( |$)", _makefile(), re.M)


def _fixture(tmp_path: Path, size: int) -> Path:
    skill = tmp_path / "plugin" / "skills" / "s"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: s\ndescription: " + "d" * size + "\n---\nbody\n")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / SCRIPT.name).write_bytes(SCRIPT.read_bytes())
    return tmp_path


def _run_recipe(cwd: Path):
    [line] = _recipe("descriptions")
    argv = [sys.executable if w == "$(PYTHON)" else w for w in shlex.split(line)]
    assert "$(" not in " ".join(argv), argv
    return subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=60)


def test_r2_the_recipe_fails_a_plugin_past_the_ceiling(tmp_path):
    p = _run_recipe(_fixture(tmp_path, 1025))
    assert p.returncode == 1, p.stdout + p.stderr
    assert "over the 1024 B ceiling" in p.stderr


def test_r2_the_recipe_passes_a_plugin_at_the_ceiling(tmp_path):
    p = _run_recipe(_fixture(tmp_path, 1024))
    assert p.returncode == 0, p.stdout + p.stderr
