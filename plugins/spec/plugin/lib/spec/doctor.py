"""`doctor`: this machine, one row a check (GUIDE section 11.5, schema agentik.doctor/1).

Rows, by the sibling tools' ids and wording where the subject is the same:

- python: the interpreter at the plugin's floor, 3.9; below it a fail.
- tool: `agentik-spec` on PATH and whether its `--version` names this code's version; absent
  or another version is a warn with the install-cli remedy; a `--version` that times out or
  cannot start is unknown. At this version, the frozen tree its launcher names is compared
  with this code by content: files that differ are a warn.
- marketplace: `agentik` among what `claude plugin marketplace list --json` prints.
- plugin: `spec@agentik` among what `claude plugin list --json` prints, and enabled. Until
  the marketplace lists `spec`, an absent plugin says so, a warn with the install line.

For the two `claude` rows: no `claude` on PATH is a warn, since nothing lists either; absent
from the list is a warn with the line that adds it; a list that times out, fails or is not the
JSON expected is unknown, never a pass. Each child is bounded and killed with its process group
at its timeout, so the read ends inside 20 s.

Exit 0 with no fail or unknown, 1 on a fail, 3 on an unknown and no fail (CLI style guide 1.2);
`--json` prints the object and keeps the exit.
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys

from agentik_term import term

from . import VERSION

TOOL = "agentik-spec"
MARKETPLACE = "agentik"
PLUGIN = "spec@agentik"
MIN_PYTHON = (3, 9)
INSTALL_HINT = "/spec:install-cli"
PATH_LINE = 'export PATH="$HOME/.local/bin:$PATH"'
MARKETPLACE_HINT = "claude plugin marketplace add agentik-dev/agentik-commons"
PLUGIN_HINT = "claude plugin install spec@agentik"
ENABLE_HINT = "claude plugin enable spec@agentik"
MARKETPLACE_LIST = ("plugin", "marketplace", "list", "--json")
PLUGIN_LIST = ("plugin", "list", "--json")
# three children at most, each bounded, so the read ends inside the guide's 20 s
TIMEOUT = 5
# the wait for the pipe to drain after the kill at the timeout
DRAIN = 1
OUT_BYTES = 1 << 20


def _home(env):
    return env.get("HOME") or os.path.expanduser("~")


def bounded(argv, env, timeout=None):
    """(exit code, stdout as text) of `argv`, in a session of its own, stdin /dev/null and
    stderr dropped; its process group is killed at `timeout` and TimeoutExpired raised."""
    child = subprocess.Popen(list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, env=dict(env), start_new_session=True)
    try:
        data, _ = child.communicate(timeout=TIMEOUT if timeout is None else timeout)
    except subprocess.TimeoutExpired as late:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except OSError:
            pass
        # a grandchild that left the group may still hold the pipe: the drain is bounded too,
        # then the pipe is closed and the killed child reaped, so the read ends inside 20 s
        try:
            child.communicate(timeout=DRAIN)
        except subprocess.TimeoutExpired:
            if child.stdout is not None:
                child.stdout.close()
            child.wait()
        raise late
    return child.returncode, data[:OUT_BYTES].decode("utf-8", errors="replace")


def check_python(version=None, prefix=None):
    version = tuple(sys.version_info[:3]) if version is None else tuple(version)
    prefix = sys.prefix if prefix is None else prefix
    have = "%d.%d.%d" % version
    if version[:2] < MIN_PYTHON:
        return "fail", "%s at %s; want %d.%d+" % ((have, prefix) + MIN_PYTHON), None
    return "ok", "%s at %s" % (have, prefix), None


def placed_off_path(env):
    """The launcher stands in ~/.local/bin, and that folder is no entry of PATH."""
    folder = os.path.join(_home(env), ".local", "bin")
    launcher = os.path.join(folder, TOOL)
    if not (os.path.isfile(launcher) and os.access(launcher, os.X_OK)):
        return False
    entries = [os.path.normpath(p) for p in (env.get("PATH") or "").split(os.pathsep) if p]
    return os.path.normpath(folder) not in entries


def check_tool(env):
    found = shutil.which(TOOL, path=env.get("PATH"))
    if not found:
        if placed_off_path(env):
            return ("warn", "`%s` is placed in ~/.local/bin, and ~/.local/bin is not on PATH"
                    % TOOL, PATH_LINE)
        return "warn", "`%s` not on PATH (%s)" % (TOOL, INSTALL_HINT), INSTALL_HINT
    # a PYTHONPATH naming a checkout would make the command on PATH import it
    clean = {k: v for k, v in env.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    try:
        code, said = bounded([found, "--version"], clean)
    except subprocess.TimeoutExpired:
        return ("unknown", "%s --version timed out after %d s; its version unread"
                % (found, TIMEOUT), "%s --version" % TOOL)
    except (OSError, ValueError) as exc:
        return "unknown", "%s --version failed: %s" % (found, exc), "%s --version" % TOOL
    if code != 0 or not said.strip():
        # a version that cannot be read is unknown, never a warn
        return ("unknown", "%s --version %s; its version unread"
                % (found, "exit %d" % code if code != 0 else "printed nothing"),
                "%s --version" % TOOL)
    match = re.search(r"(\d+\.\d+\.\d+\S*)\s*$", said.strip())
    if match and match.group(1) == VERSION:
        return same_code(found)
    have = "version %s" % match.group(1) if match else "a version it does not name"
    return ("warn", "%s is %s, this code is %s (%s)" % (found, have, VERSION, INSTALL_HINT),
            INSTALL_HINT)


def _raise(exc):
    raise exc


def listed(ai, root):
    """install-cli's files of `root`; a folder that cannot be listed raises its OSError where
    os.walk alone would drop it, so a tree never read is never said to differ."""
    for _, dirs, _ in os.walk(root, onerror=_raise):
        dirs[:] = [d for d in dirs if d not in ai.SKIP_DIRS]
    return ai._walk(root)


def same_code(found):
    """The command on PATH at this version, judged by content: the files of the frozen tree its
    launcher names, hashed as install-cli names a tree, against this code's. A stale tree at
    the same version is a warn; a command that names no frozen tree keeps the version's word."""
    import agentik_install as ai
    named = ai.read_launcher(os.path.realpath(found)) or {}
    tree = named.get("tree")
    if not tree or not os.path.isdir(tree):
        return "ok", "%s %s; it names no frozen tree, so its code is not compared" % (
            found, VERSION), None
    try:
        theirs = ai._hash(listed(ai, tree))
        lib, manifest, door = ai._source()
        files = listed(ai, lib)
        files[ai.MANIFEST], files[ai.DOOR] = manifest, door
        ours = ai._hash(files)
    except OSError as exc:
        return ("unknown", "%s runs %s, whose files could not be compared with this code's: %s"
                % (found, tree, exc.strerror or exc), INSTALL_HINT)
    if theirs == ours:
        return "ok", "%s %s, the same code as this tree" % (found, VERSION), None
    return ("warn", "%s runs %s, whose files differ from this code's at the same version %s (%s)"
            % (found, tree, VERSION, INSTALL_HINT), INSTALL_HINT)


def claude_list(env, words):
    """(list, None) as `claude <words>` prints it, (None, why) where it could not be read, or
    (None, None) where no `claude` is on PATH."""
    exe = shutil.which("claude", path=env.get("PATH"))
    if not exe:
        return None, None
    shown = "`claude %s`" % " ".join(words)
    try:
        code, said = bounded([exe] + list(words), env)
    except subprocess.TimeoutExpired:
        return None, "%s timed out after %d s" % (shown, TIMEOUT)
    except (OSError, ValueError) as exc:
        return None, "%s failed: %s" % (shown, exc)
    if code != 0:
        return None, "%s exit %d" % (shown, code)
    try:
        data = json.loads(said)
    except (ValueError, RecursionError):
        return None, "%s printed no JSON" % shown
    if not isinstance(data, list):
        return None, "%s printed no list" % shown
    if not all(isinstance(row, dict) for row in data):
        # a row that is no object is not the JSON expected: unknown, never "not listed"
        return None, "%s printed a list holding a row that is no object" % shown
    return data, None


def check_marketplace(env):
    rows, why = claude_list(env, MARKETPLACE_LIST)
    if why:
        return "unknown", why, "claude %s" % " ".join(MARKETPLACE_LIST)
    if rows is None:
        return ("warn", "`claude` not on PATH, so no marketplace is listed (%s)"
                % MARKETPLACE_HINT, MARKETPLACE_HINT)
    if any(row.get("name") == MARKETPLACE for row in rows):
        return "ok", "%s known" % MARKETPLACE, None
    return ("warn", "%s not listed by claude (%s)" % (MARKETPLACE, MARKETPLACE_HINT),
            MARKETPLACE_HINT)


def check_plugin(env):
    rows, why = claude_list(env, PLUGIN_LIST)
    if why:
        return "unknown", why, "claude %s" % " ".join(PLUGIN_LIST)
    if rows is None:
        return ("warn", "`claude` not on PATH, so no plugin is listed (%s)" % PLUGIN_HINT,
                PLUGIN_HINT)
    found = [row for row in rows if row.get("id") == PLUGIN]
    if not found:
        return ("warn", "%s not installed; the agentik marketplace may not list it yet (%s)"
                % (PLUGIN, PLUGIN_HINT), PLUGIN_HINT)
    row = found[0]
    version = row.get("version") if isinstance(row.get("version"), str) else "?"
    if row.get("enabled") is False:
        return ("warn", "%s %s installed, disabled (%s)" % (PLUGIN, version, ENABLE_HINT),
                ENABLE_HINT)
    return "ok", "%s %s installed" % (PLUGIN, version), None


def run_checks(env=None):
    """[(name, status, detail, remedy)] in the order the read prints them."""
    env = os.environ if env is None else env
    return [
        ("python",) + check_python(), ("tool",) + check_tool(env),
        ("marketplace",) + check_marketplace(env), ("plugin",) + check_plugin(env),
    ]


def _grade(statuses):
    if "fail" in statuses:
        return "unhealthy"
    if "unknown" in statuses:
        return "unknown"
    if "warn" in statuses:
        return "degraded"
    return "healthy"


def cmd_doctor(t, as_json=False, env=None):
    checks = run_checks(env)
    statuses = [status for _, status, _, _ in checks]
    code = term.grade_exit(statuses)
    if as_json:
        payload = {
            "schema": "agentik.doctor/1", "ok": True, "tool": "spec",
            "failed": statuses.count("fail"), "warned": statuses.count("warn"),
            "checks": [{"name": n, "status": s, "detail": d, "remedy": r}
                       for n, s, d, r in checks],
        }
        if "unknown" in statuses:
            payload["unknown"] = statuses.count("unknown")
        t.json(payload)
        return code
    t.reading(
        header="agentik spec doctor",
        grade=_grade(statuses),
        rows=[{"state": s, "label": n, "finding": d, "fix": r or ""} for n, s, d, r in checks],
        need=statuses.count("fail") + statuses.count("warn"),
        unknown=statuses.count("unknown"),
        passed=statuses.count("ok"),
        all_rows=True,
    )
    return code
