"""`agentik-relay-serve doctor [--json]` (rl3 R4): the suite's doctor read (GUIDE §11.2, §11.5).

Four checks of what `serve` needs: the python it runs under, `claude` on PATH, the serve state root
and the installed launcher against the plugin's version. It reads alone: it writes nothing, starts
no process and asks nothing over a socket, so it ends well inside the read's 20 s. Standard library
only; Python 3.9."""

import json
import os
import shutil
import stat
import sys

FLOOR = (3, 9)
REMEDY = "/relay:install-cli"
TOOL = "relay-serve"


def _line(text):
    """One line: a control character, a newline among them, shows as `?`."""
    return "".join("?" if ord(ch) < 32 or ord(ch) == 127 else ch for ch in str(text))


def _check(name, status, detail, remedy=None):
    return {"name": name, "status": status, "detail": _line(detail), "remedy": remedy}


def python_check(version_info, executable):
    ver = ".".join(str(p) for p in tuple(version_info)[:3])
    where = "%s at %s" % (ver, executable or "an unknown path")
    if tuple(version_info)[:2] < FLOOR:
        return _check("python", "fail", "%s, under the minimum of %d.%d" % (where, FLOOR[0], FLOOR[1]))
    return _check("python", "ok", where)


def claude_check(env):
    found = shutil.which("claude", path=env.get("PATH", ""))
    if not found:
        return _check("claude", "warn", "no claude on PATH: serve cannot start a session")
    return _check("claude", "ok", "claude at %s" % found)


def state_check(env):
    from .cli import state_root
    root = state_root(env)
    if not os.path.lexists(root):
        return _check("state", "note", "no serve state at %s yet: no chain has been served" % root)
    try:
        st = os.lstat(root)
    except OSError as e:
        return _check("state", "fail", "%s cannot be read: %s" % (root, e.strerror or e))
    if not stat.S_ISDIR(st.st_mode):
        return _check("state", "fail", "%s is not a folder" % root)
    if st.st_uid != os.getuid():
        return _check("state", "fail", "%s is a folder of uid %d, not this user's" % (root, st.st_uid))
    return _check("state", "ok", "serve state at %s" % root)


def launcher_check(env):
    import agentik_install
    try:
        path = agentik_install.launcher_path(env)
    except (OSError, ValueError) as e:
        return _check("launcher", "warn", "the tool's names cannot be read: %s" % e, REMEDY)
    plugin = agentik_install.version()
    found = agentik_install.read_launcher(path)
    if found is None:
        return _check("launcher", "note", "no launcher at %s: the plugin's %s runs from the plugin" % (path, plugin))
    have = found.get("version")
    if not have or agentik_install.order(have) is None:
        return _check("launcher", "warn", "the launcher at %s names no version it can read" % path, REMEDY)
    if agentik_install.newer(plugin, have):
        return _check("launcher", "warn", "the launcher is %s, older than the plugin's %s" % (have, plugin), REMEDY)
    if agentik_install.newer(have, plugin):
        return _check("launcher", "note", "the launcher is %s, newer than this plugin's %s" % (have, plugin))
    return _check("launcher", "ok", "the launcher at %s is %s, the plugin's" % (path, have))


def checks(env, version_info=None, executable=None):
    return [python_check(sys.version_info if version_info is None else version_info,
                         sys.executable if executable is None else executable),
            claude_check(env), state_check(env), launcher_check(env)]


def run(args, env, usage):
    """The verb: 0, 1 when a check is `fail` (GUIDE §10), 2 on usage."""
    if args not in ([], ["--json"]):
        print(usage, file=sys.stderr)
        return 2
    found = checks(env)
    failed = sum(c["status"] == "fail" for c in found)
    if args:
        print(json.dumps({"schema": "agentik.doctor/1", "ok": True, "tool": TOOL, "failed": failed,
                          "warned": sum(c["status"] == "warn" for c in found), "checks": found}))
    else:
        for c in found:
            tail = "; remedy: %s" % c["remedy"] if c["remedy"] else ""
            print("%-4s %s: %s%s" % (c["status"], c["name"], c["detail"], tail))
    return 1 if failed else 0
