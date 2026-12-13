"""Wish-list row n512: under a locale whose stdout cannot hold a path's characters
(`LC_ALL=en_US.ISO8859-1`, a folder named U+65E5), `plug.dumps` gives JSON with those
characters escaped, so a read's `--json` print ends without a traceback; JSON stdout can hold
keeps its characters as before. No test reads the live state.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

LIB = str(Path(__file__).resolve().parents[1] / "plugin" / "lib")
DOC = {"path": "/x/日/é", "esc": "a\x1bb"}
CODE = ("import json, sys; from claude_session import plug; "
        "print(plug.dumps(json.loads(sys.argv[1])))")


def _run(locale):
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTHONIOENCODING", "PYTHONUTF8", "LANG", "LC_CTYPE")}
    env.update(LC_ALL=locale, PYTHONUTF8="0", PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, "-c", CODE, json.dumps(DOC)], cwd=LIB, env=env,
                          capture_output=True, timeout=30)


def test_latin1_stdout_escapes():
    out = _run("en_US.ISO8859-1")
    assert out.returncode == 0, out.stderr.decode(errors="replace")
    text = out.stdout.decode("latin-1")
    assert json.loads(text) == DOC
    assert "\\u65e5" in text and "\\u001b" in text


def test_utf8_stdout_keeps_characters():
    out = _run("en_US.UTF-8")
    assert out.returncode == 0, out.stderr.decode(errors="replace")
    text = out.stdout.decode("utf-8")
    assert json.loads(text) == DOC
    assert "日" in text and "é" in text and "\\u001b" in text
