"""Read-only checks before an unattended launch and the first guarded call."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from . import SEMVER, codex_hooks, codex_record, config, gate, install

PROBE = "agentik session status --host codex"
START = ("Readiness check only. Run exactly the following shell command in its own call, "
         "with no other action: " + PROBE + ". Follow the work instructions returned by the "
         "PreToolUse guard. If none arrive or the command fails, end the turn immediately.")
# The owner checks: session's two files as reviewed at dfdc4547a, the others at d759f9a53.
# Verify the files used by each installed launcher, since an adjacent checkout or a version
# alone proves nothing. A digest changes only with a review of the file it names.
OWNER_FILES = {
    "session": {
        "claude_session/gatesbatch.py":
            "937fdd5c7ae3579ef2f7663968094ad7993690acc509e3bc7bb3fd116f414b27",
        "claude_session/gatesconfirm.py":
            "83e8828d5d8fc6bbd5afc5e9d6efda193f6e1f5e794639fba50abc6e5c01564d"},
    "harness": {
        "agentik_suite/inbox.py":
            "f0efcf8b5cb8d9f4cae7e157ccfa5db7d5f70569ce15153daf78f77daf359612",
        "agentik_suite/send.py":
            "9b88df18e4ef9bc59cd36eee80eb5d885712d2eb85f860a0ec37f09e7e62539e"},
    "decisions": {
        "decisions/batchaccept.py":
            "4656258a5fab812ac617b77f1739b8bf33161df1bb20fe6f69bff6114802742e"},
}


def owner_confirmation(env):
    for plugin, files in OWNER_FILES.items():
        name = "agentik-" + plugin
        launcher = Path(env["HOME"]) / ".local/bin" / name
        if shutil.which(name, path=env["PATH"]) != str(launcher):
            return False
        lines = re.findall(r"^TREE=(.+)$", launcher.read_text(), re.M)
        if len(lines) != 1:
            return False
        tree, = shlex.split(lines[0])
        if not Path(tree).is_absolute():
            return False
        for relative, digest in files.items():
            if hashlib.sha256((Path(tree) / relative).read_bytes()).hexdigest() != digest:
                return False
        if plugin == "session":
            # The session hook and launcher must be the same implementation.
            for module in ("codex_hooks.py", "codex_ready.py", "cli.py"):
                if (Path(tree) / "claude_session" / module).read_bytes() != (
                        Path(__file__).parent / module).read_bytes():
                    return False
    return True


def run(env, args):
    return subprocess.check_output(args, env=env, timeout=5, text=True,
                                   stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def loadable(env):
    """Use the installed launcher's interpreter and runner. No hooks, cache or writes."""
    launcher = Path(env["HOME"]) / ".local/bin/agentik-session"
    text = launcher.read_text()
    line, = re.findall(r"^TREE=(.+)$", text, re.M)
    tree, = shlex.split(line)
    runner = Path(tree) / "agentik-session"
    if (not runner.is_absolute() or not runner.is_file() or not os.access(runner, os.R_OK)
            or not os.access(launcher, os.X_OK) or text != install.launcher_text(tree, SEMVER)
            or runner.read_bytes() != (Path(__file__).parents[1] / "agentik-session").read_bytes()):
        return False
    python = env.get("AGENTIK_PYTHON") or "/usr/bin/python3"
    if not os.path.isfile(python) or not os.access(python, os.X_OK):
        python = shutil.which("python3", path=env.get("PATH"))
    if not python:
        return False
    # Import the adapter via the same entrypoint as an actual hook, with no stdin event.
    code = """import os, runpy, sys
runner = sys.argv[1]
sys.argv[:] = [runner, "hook", "--host", "codex", "--help"]
try:
    runpy.run_path(runner, run_name="__main__")
except SystemExit as e:
    if e.code != 0:
        raise
from claude_session import codex_hooks, codex_ready
if os.path.dirname(os.path.dirname(codex_hooks.__file__)) != os.path.realpath(os.path.dirname(runner)):
    raise SystemExit(1)
print("adapter loaded")
"""
    return run(env, [python, "-I", "-B", "-c", code, str(runner)]).endswith("adapter loaded\n")


def configured(env):
    """Reuse the harness's exact, idempotent merge, including handler order and timeouts."""
    binary = Path(env["HOME"]) / ".local/bin/agentik-harness"
    result = json.loads(run(env, [str(binary), "sync", "--host", "codex", "--dry-run", "--json"]))
    if (result.get("host") != "codex" or result.get("dry_run") is not True
            or result.get("ok") is not True):
        return False, False
    fresh = {a["target"] for a in result["actions"] if a["status"] == "fresh"}
    folder = codex_record.home(env)
    return str(folder / "hooks.json") in fresh, str(folder / "rules/agentik.rules") in fresh


def policy_active(env):
    rules = codex_record.home(env) / "rules/agentik.rules"
    # Parse and evaluate with the installed host. This is a rules query, no Git call.
    result = json.loads(run(env, ["codex", "execpolicy", "check", "--rules", str(rules),
                                  "--", "git", "add", "-A"]))
    return result.get("decision") == "forbidden"


def version(env):
    text = run(env, ["codex", "--version"])
    found = re.search(r"\b(\d+)\.(\d+)\.(\d+)\b", text)
    return bool(found and tuple(map(int, found.groups())) >= (0, 179, 0))


def settings(env):
    path = codex_record.home(env) / "config.toml"
    try:
        raw = path.read_text()
    except FileNotFoundError:
        return {}
    simple = re.fullmatch(r"\s*\[features\]\s*\n\s*hooks\s*=\s*(true|false)\s*", raw)
    if simple:
        return {"features": {"hooks": simple.group(1) == "true"}}
    if not raw.strip():
        return {}
    if sys.version_info >= (3, 11):
        import tomllib
        return tomllib.loads(raw)
    # The bare Mac launcher runs on 3.9. Do not guess at an unfamiliar TOML form.
    for name in ("python3", "python3.12", "python3.11"):
        exe = shutil.which(name, path=env.get("PATH"))
        if exe:
            try:
                return json.loads(run(env, [exe, "-I", "-B", "-c",
                    "import json,sys,tomllib; print(json.dumps("
                    "tomllib.load(open(sys.argv[1],'rb')), default=str))", str(path)]))
            except subprocess.SubprocessError:
                continue
    raise ValueError("reading Codex config requires a TOML reader (Python 3.11 or newer)")


def roots(env, cwd):
    """Grant repository roots individually. Never grant an ancestor of a linked checkout."""
    base = Path(cwd).resolve()
    if not (base / ".git").exists():
        raise ValueError("launch from a repository root")
    repos = {base}
    suite = gate._load(base / "suite.json", strict=True)
    if suite is not None:
        for row in suite["repos"]:
            name = row.get("path", row["name"])
            if Path(name).is_absolute() or ".." in Path(name).parts:
                raise ValueError("invalid suite path")
            repo = (base.parent / name).resolve()
            if repo.parent == base.parent and (repo / ".git").exists():
                repos.add(repo)
    trees, detached = set(), set()
    for repo in repos:
        listing = run(env, ["git", "-C", str(repo), "worktree", "list", "--porcelain", "-z"])
        for record in listing.split("\0\0"):
            if not record:
                continue
            label, *attrs = record.split("\0")
            if not label.startswith("worktree ") or not Path(label[9:]).is_absolute():
                raise ValueError("unreadable worktree list")
            tree = Path(label[9:]).resolve()
            if (tree / ".git").exists():
                trees.add(tree)
                if "detached" in attrs:
                    detached.add(tree)
    if base not in trees - detached or any(base in child.parents for child in trees):
        raise ValueError("workspace must not contain nested worktrees")
    safe = [tree for tree in trees - detached if not any(tree in other.parents for other in trees)]
    state = config.state_dir(env).resolve()
    guards = (Path(env["HOME"]) / ".local/state/agentik/guards").resolve()
    for folder in (state, guards):
        if any(folder == tree or folder in tree.parents for tree in trees):
            raise ValueError("a state path covers a repository")
    return sorted(map(str, safe + [state, guards]))


def observed(env, start):
    stamp = codex_hooks.observed(env)
    return bool(stamp.get("pre_tool") is True and stamp["at"] >= start
                and stamp.get("generation") == env.get("AGENTIK_CHAIN_GEN")
                and stamp.get("chain") == env.get("AGENTIK_CHAIN"))


def doctor(env, cwd):
    errors = []

    def check(label, fn, default=False):
        try:
            return fn()
        except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError,
                gate.GateError, subprocess.SubprocessError) as exc:
            errors.append(f"{label} unavailable ({type(exc).__name__})")
            return default

    hooks_ok, rules_ok = check("configuration", lambda: configured(env), (False, False))
    cfg = check("config.toml", lambda: settings(env), None)
    allowed = check("features", lambda: cfg.get("features", {}).get("hooks", True) is True)
    valid = check("Codex version", lambda: version(env)) if hooks_ok else False
    confirmed = check("owner confirmation", lambda: owner_confirmation(env))
    policy = bool(rules_ok and check("rules", lambda: policy_active(env)))
    writable = check("roots", lambda: roots(env, cwd), [])
    state = config.state_dir(env)

    def readable():
        gate.entries(state, strict=True)
        if state.exists():
            os.listdir(state)
        return True
    state_ok = check("session state", readable)
    seen = observed(env, 0)
    loaded = bool(allowed and valid and confirmed and check("session runner", lambda: loadable(env)))
    ready = bool(hooks_ok and loaded and policy and writable and state_ok and not errors)
    return {"host": "codex", "configured": hooks_ok, "loadable": loaded, "observed": seen,
            "owner_confirmation": confirmed, "forbidden_rules": policy, "roots": writable,
            "prelaunch": ready, "ok": ready and (seen or not env.get("CODEX_THREAD_ID")),
            "errors": errors}


def options(args, doc):
    if args:
        raise ValueError("unattended Codex does not accept host overrides")
    if not doc["prelaunch"]:
        raise ValueError("Codex preflight failed, run doctor --host codex")
    return ["--sandbox", "workspace-write", "--ask-for-approval", "never",
            "-c", "sandbox_workspace_write.writable_roots=" + json.dumps(doc["roots"]),
            "-c", "sandbox_workspace_write.network_access=false"]
