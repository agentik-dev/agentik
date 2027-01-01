"""`doctor`: verify Python floor, launcher on PATH, preferences, Antigravity plugin, and siblings."""

import os
import shutil
import subprocess
import sys

from . import VERSION
from .band import agy_next_dir, read_agy_next_records
from .paths import default_agy_plugin_dir
from .vocabulary import discover_vocabulary, load_vocabulary_spec
from .yaml_lite import load_merged_preferences

__all__ = ["harness_checks", "run_doctor"]


def _check(name, status, detail, remedy=None):
    return {"name": name, "status": status, "detail": detail, "remedy": remedy}


def _agy_next_check(env=None):
    ndir = agy_next_dir(env)
    if not ndir or not os.path.lexists(ndir):
        return _check(
            "agy-next",
            "note",
            "no Studio Next Move state directory at %s" % (ndir or "~/.local/state/agentik/agy-next"),
        )
    if os.path.islink(ndir) or not os.path.isdir(ndir):
        return _check("agy-next", "fail", "%s is not a directory" % ndir)
    records, invalid = read_agy_next_records(env=env)
    blocked = sum(1 for r in records if r.get("state") == "blocked")
    if invalid > 0:
        return _check(
            "agy-next",
            "warn",
            "%s (%d valid, %d invalid record(s), %d blocked)" % (ndir, len(records), invalid, blocked),
        )
    return _check(
        "agy-next",
        "ok",
        "%s (%d record(s), %d blocked)" % (ndir, len(records), blocked),
    )


def harness_checks(cwd=None, env=None, include_python=True):
    cwd = os.getcwd() if cwd is None else cwd
    env = os.environ if env is None else env
    checks = []

    if include_python:
        vi = sys.version_info
        py_ver = "%d.%d.%d" % (vi[0], vi[1], vi[2])
        if (vi[0], vi[1]) >= (3, 9):
            checks.append(_check("python", "ok", "%s (%s)" % (py_ver, sys.executable)))
        else:
            checks.append(_check("python", "fail", "%s is below 3.9" % py_ver, "install Python 3.9+"))

    try:
        prefs, layers = load_merged_preferences(cwd=cwd, env=env)
        present = [ly["name"] for ly in layers if ly["present"]]
        ceil = (prefs.get("context") or {}).get("ceiling_tokens", 350000)
        checks.append(
            _check("preferences", "ok", "layers [%s], ceiling %d tokens" % (", ".join(present), ceil))
        )
    except Exception as exc:  # noqa: BLE001
        checks.append(_check("preferences", "fail", "unreadable preferences: %s" % exc))

    pdir = default_agy_plugin_dir(env)
    manifest = os.path.join(pdir, "plugin.json")
    hooks_file = os.path.join(pdir, "hooks.json")
    if os.path.isfile(manifest) and os.path.isfile(hooks_file):
        checks.append(_check("agy-plugin", "ok", "%s (plugin.json + root hooks.json)" % pdir))
    else:
        checks.append(
            _check(
                "agy-plugin",
                "note",
                "not synced at %s" % pdir,
                "agentik harness sync --host agy",
            )
        )

    vpath = discover_vocabulary(cwd, env=env)
    if vpath:
        try:
            spec = load_vocabulary_spec(vpath)
            checks.append(
                _check(
                    "vocabulary",
                    "ok",
                    "%s (%d compiled rules)" % (vpath, len(spec.get("rules") or [])),
                )
            )
        except Exception as exc:  # noqa: BLE001
            checks.append(_check("vocabulary", "fail", "%s: %s" % (vpath, exc)))
    else:
        checks.append(_check("vocabulary", "note", "no .agentik/vocabulary.yaml in current directory"))

    checks.append(_agy_next_check(env))
    return checks


def run_doctor(cwd=None, env=None):
    """Standalone diagnostics. The suite supplies its own launcher and sibling checks."""
    env = os.environ if env is None else env
    checks = harness_checks(cwd=cwd, env=env)
    checks.insert(1, _launcher_check(env))
    dec_bin = shutil.which("agentik-decisions", path=env.get("PATH", ""))
    checks.append(
        _check(
            "decisions",
            "ok" if dec_bin else "note",
            dec_bin if dec_bin else "agentik-decisions not on PATH (standalone bridge active)",
        )
    )

    failed = sum(1 for c in checks if c["status"] == "fail")
    warned = sum(1 for c in checks if c["status"] == "warn")
    unknown = sum(1 for c in checks if c["status"] == "unknown")
    return {
        "schema": "agentik.doctor/1",
        "ok": True,
        "tool": "harness",
        "failed": failed,
        "warned": warned,
        "unknown": unknown,
        "checks": checks,
        "provider": "none",
    }


def _launcher_check(env):
    launcher = shutil.which("agentik-harness", path=env.get("PATH", ""))
    if not launcher:
        return _check("tool", "warn", "agentik-harness is not on PATH yet",
                      "plugin/bin/agentik-harness install-cli")
    try:
        proc = subprocess.run(
            [launcher, "--version"], env=dict(env), capture_output=True, text=True, timeout=5
        )
    except subprocess.TimeoutExpired:
        return _check("tool", "unknown", "%s --version timed out" % launcher, "agentik-harness --version")
    except OSError as exc:
        return _check("tool", "warn", "could not run %s: %s" % (launcher, exc))
    ver_line = proc.stdout.strip()
    if VERSION in ver_line:
        return _check("tool", "ok", "%s (%s)" % (ver_line, launcher))
    return _check("tool", "warn",
                  "%s on PATH reports %r, checkout is %s" % (launcher, ver_line, VERSION),
                  "agentik-harness install-cli --force")
