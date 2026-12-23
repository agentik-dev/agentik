"""`doctor`: verify Python floor, launcher on PATH, preferences, Antigravity plugin, and siblings."""

import os
import shutil
import subprocess
import sys

from agentik_term import term

from . import VERSION
from .band import agy_next_dir, read_agy_next_records
from .sync import default_agy_plugin_dir
from .term_io import refuse, term_from_args
from .vocabulary import discover_vocabulary, load_vocabulary_spec
from .yaml_lite import load_merged_preferences

__all__ = ["cmd_doctor", "harness_checks", "run_doctor"]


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
    cwd = os.getcwd() if cwd is None else cwd
    env = os.environ if env is None else env
    checks = []

    # 1. Python floor (3.9+)
    vi = sys.version_info
    py_ver = "%d.%d.%d" % (vi[0], vi[1], vi[2])
    if (vi[0], vi[1]) >= (3, 9):
        checks.append(_check("python", "ok", "%s (%s)" % (py_ver, sys.executable)))
    else:
        checks.append(_check("python", "fail", "%s is below 3.9" % py_ver, "install Python 3.9+"))

    # 2. Launcher on PATH
    which_tool = shutil.which("agentik-harness", path=env.get("PATH"))
    if which_tool:
        try:
            proc = subprocess.run(
                [which_tool, "--version"], env=dict(env), capture_output=True, text=True, timeout=5
            )
            ver_line = proc.stdout.strip()
            if VERSION in ver_line:
                checks.append(_check("tool", "ok", "%s (%s)" % (ver_line, which_tool)))
            else:
                checks.append(
                    _check(
                        "tool",
                        "warn",
                        "%s on PATH reports %r, checkout is %s" % (which_tool, ver_line, VERSION),
                        "agentik-harness install-cli --force",
                    )
                )
        except subprocess.TimeoutExpired:
            checks.append(_check("tool", "unknown", "%s --version timed out" % which_tool, "agentik-harness --version"))
        except OSError as exc:
            checks.append(_check("tool", "warn", "could not run %s: %s" % (which_tool, exc)))
    else:
        checks.append(
            _check(
                "tool",
                "warn",
                "agentik-harness is not on PATH yet",
                "plugin/bin/agentik-harness install-cli",
            )
        )

    # 3. Preferences layers
    try:
        prefs, layers = load_merged_preferences(cwd=cwd, env=env)
        present = [ly["name"] for ly in layers if ly["present"]]
        ceil = (prefs.get("context") or {}).get("ceiling_tokens", 350000)
        checks.append(
            _check("preferences", "ok", "layers [%s], ceiling %d tokens" % (", ".join(present), ceil))
        )
    except Exception as exc:  # noqa: BLE001
        checks.append(_check("preferences", "fail", "unreadable preferences: %s" % exc))

    # 4. Antigravity plugin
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

    # 5. Vocabulary in current tree/repo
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

    # 6. Studio Next Move state (`$AGENTIK_AGY_NEXT_DIR` / `~/.local/state/agentik/agy-next`)
    checks.append(_agy_next_check(env))

    # 7. Sibling CLIs (optional)
    dec_bin = shutil.which("agentik-decisions", path=env.get("PATH"))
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


def cmd_doctor(args, out, err):
    env = getattr(args, "_env", None)
    t = term_from_args(args, out=out, err=err, env=env)
    if getattr(args, "plain", False) and getattr(args, "json", False):
        return refuse(t, "doctor", "--json and --plain name two surfaces: give one")
    doc = run_doctor(env=env)
    rc = term.grade_exit(doc["checks"])
    if getattr(args, "json", False):
        t.json(doc)
        return rc

    checks = doc["checks"]
    failed = doc["failed"]
    warned = doc["warned"]
    unknown = doc.get("unknown", 0)
    passed = len(checks) - failed - warned - unknown
    grade = (
        "unhealthy" if failed
        else ("unknown" if unknown else ("degraded" if warned else "healthy"))
    )
    rows = [
        {"state": c["status"], "label": c["name"], "finding": c["detail"]}
        for c in checks
    ]
    tail = []
    remedies = [c for c in checks if c.get("remedy") and c["status"] != "ok"]
    if remedies:
        tail.append("")
        for c in remedies:
            tail.append("  fix %s:" % c["name"])
            tail.append("    %s" % c["remedy"])
    if not failed:
        tail.extend([
            "",
            "Next commands:",
            "  Start an interactive project session:",
            "    agentik harness session",
            "    agentik harness session --host claude --profile orchestrator-opus --park",
            "  Run one non-interactive task:",
            '    agentik harness exec --host claude --model opus -- "<prompt>"',
            "  Open the live multi-project session and quota monitor:",
            "    agentik observer watch",
        ])
    t.reading(
        header="agentik harness doctor",
        grade=grade,
        rows=rows,
        need=failed + warned,
        unknown=unknown,
        passed=passed,
        tail=tail,
        all_rows=True,
    )
    return rc
