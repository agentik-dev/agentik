"""Wish-list row n512, fix 1 (review 1 F3): `charter show --json` run from a folder named U+65E5
under a locale whose stdout cannot hold it (`LC_ALL=en_US.ISO8859-1`) ends without a traceback
and prints the same JSON, the characters escaped; under UTF-8 it keeps them. The folder is no
git repo, so the read names the cwd as the OS gives it. A temp HOME, no session id, nothing of
the live state read.
"""
import json
import os
import subprocess
from pathlib import Path

LAUNCHER = str(Path(__file__).resolve().parents[1] / "plugin" / "bin" / "agentik-session")


def _run(tmp_path, locale):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    work = tmp_path / "日"
    work.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("CLAUDE", "AGENTIK", "RELAY", "XDG_", "LC_", "PYTHON"))
           and k not in ("LANG", "HOME")}
    env.update(HOME=str(home), XDG_STATE_HOME=str(home / "state"),
               XDG_CONFIG_HOME=str(home / "config"), LC_ALL=locale, PYTHONUTF8="0",
               PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([LAUNCHER, "charter", "show", "--json"], cwd=str(work), env=env,
                          capture_output=True, timeout=60)


def test_charter_show_json_latin1(tmp_path):
    out = _run(tmp_path, "en_US.ISO8859-1")
    assert out.returncode == 0, out.stderr.decode(errors="replace")
    text = out.stdout.decode("latin-1")
    assert "\\u65e5" in text
    assert "日" in json.dumps(json.loads(text), ensure_ascii=False)


def test_charter_show_json_utf8_keeps(tmp_path):
    out = _run(tmp_path, "en_US.UTF-8")
    assert out.returncode == 0, out.stderr.decode(errors="replace")
    text = out.stdout.decode("utf-8")
    assert "日" in text
    json.loads(text)
