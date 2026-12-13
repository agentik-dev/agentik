"""`doctor`: this machine and this repo, one line per check.

    ok|note|warn|fail <name>: <detail>

Checks: python (3.9+, the plugin's floor, hq entry 6: under pyenv, a newer 3.x
pyenv can install a warn; the uv tool's or one outside pyenv, as the plugin's
launcher runs /usr/bin/python3, ok; below the floor a fail), tool
(`agentik-decisions` on PATH at this package's version; another version, none
its `--version` names, or only the old name `decisions`, is a warn), marketplace
and plugin (the two json files under ~/.claude/plugins/: `agentik` and
`decisions@agentik`, the old IDs a warn until r2), provider (the session's
resolved file, under the session's new state folder else its old one: in range,
none, out of range or unparsable), ledger (the DECISIONS.md `--ledger` names
or the git top holds: lint clean, absent at the git top as a warn, none named
outside a git work tree as a note, a named file absent or its problems as a fail)
and respeak (design d23 section 6, packet fk4: `ok` with the root
`speak.respeak_source` finds, by `RESPEAK_ROOT`, the suite's sources or the
installed file; none found is a note, since respeak is optional and only `ask`
renders through it and keeps its text without it; two installed and none said, or
a sources line naming one that is gone, a warn; a source other than the variable
or `respeak@agentik` leaves its id and root out of the detail and gives them in the
check's `source`). A `note` (GUIDE section 11.5) is true and asks nothing of a
person (id1-doctor-notes): it has no remedy and `warned` does not count it.
Exit 0 with no `fail` or `unknown`, 1 on `fail`, 3 on `unknown` (`fail` outranks `unknown`);
a `note` or a `warn` never changes it. `--json` prints the plug's doctor read (packet ak6):
{"schema": "agentik.doctor/1", "ok": true, "tool": "decisions", "failed", "warned",
"checks": [{name, status, detail, remedy}] (respeak's also `source`), "provider":
"none"|"session <v>, profile <p>"}; `ok` says the read ran, `failed` counts the fails. A
remedy is one command, set only where a constant or the detail names it (`remedy`).
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

from agentik_term import term

from . import format2
from .common import VERSION, Refusal, bounded, git_top
from .ledger import FormatRefusal, lint, locate
from .speak import respeak_source

__all__ = ["cmd_doctor", "run_checks", "read_provider", "session_state", "in_range", "first_path", "MARKETPLACE",
           "PLUGIN", "TOOL", "OLD_MARKETPLACE", "OLD_PLUGIN", "ALIAS", "SESSION_STATE",
           "PROVIDER_RANGE", "PATH_LINE", "remedy"]

MARKETPLACE = "agentik"
PLUGIN = "decisions@agentik"
TOOL = "agentik-decisions"
# agentik-r1 6.3, the fallbacks until r2: the old marketplace and plugin ID (c7) are
# accepted with a warn, the old entry point (c9) too, and the session's old state
# folder (c1) is read when the new one is absent.
OLD_MARKETPLACE = "claude-code-decisions"
OLD_PLUGIN = "decisions@claude-code-decisions"
ALIAS = "decisions"
SESSION_STATE = ("agentik-session", "claude-code-session")
MARKETPLACE_HINT = "claude plugin marketplace add agentik-dev/agentik-commons"
PLUGIN_HINT = "claude plugin install decisions@agentik"
LINT_HINT = "agentik decisions render --lint"
# fk4 R6: where the owner says which respeak stands when several are installed
SOURCES_HINT = "agentik config suite.sources.respeak"
RESPEAK_ABSENT = ("respeak not found (RESPEAK_ROOT or an installed plugin); optional: "
                  "`ask` keeps its text unrendered, every other verb runs the same")
NOT_CHECKED = "not checked: say which with the suite's sources"
# ak6: the launcher's mend in every case, since `make install` works only in a checkout and a
# launcher of another version cannot mend itself.
INSTALL_HINT = "/decisions:install-cli"
# id1 R3: where install-cli placed the launcher in ~/.local/bin and that folder is off PATH,
# the mend is the line setup prints for the shell profile; install-cli would place it again.
PATH_LINE = 'export PATH="$HOME/.local/bin:$PATH"'
MIN_PYTHON = (3, 9)    # the plugin's floor (hq entry 6, design/04 §2)
# `pyenv install --list` waits on pyenv's rehash lock under load (ADV6-6).
PYENV_TIMEOUT = 10
# `agentik-decisions --version` on PATH is a child too, so it is bounded (ADV6-6), and only
# its first TOOL_BYTES of output are read (B3).
TOOL_TIMEOUT = 10
TOOL_BYTES = 4096
# The session's conventions section 3: the resolved file is read only in range.
PROVIDER_RANGE = ">=2.0.0-alpha.1,<3.0.0"
_SEMVER = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")


def _home(env):
    return env.get("HOME") or os.path.expanduser("~")


def uv_tools(env):
    """uv's tool directory: UV_TOOL_DIR, else XDG_DATA_HOME/uv/tools, else under ~/.local/share."""
    if env.get("UV_TOOL_DIR"):
        return env["UV_TOOL_DIR"]
    data = env.get("XDG_DATA_HOME") or os.path.join(_home(env), ".local", "share")
    return os.path.join(data, "uv", "tools")


def below(path, root):
    """True when `path` lies under `root`, both resolved."""
    return os.path.realpath(path).startswith(os.path.realpath(root) + os.sep)


def check_python(env, prefix=None, version=None):
    prefix = sys.prefix if prefix is None else prefix
    version = tuple(sys.version_info[:3]) if version is None else tuple(version)
    have = "%d.%d.%d" % version
    pyenv_root = env.get("PYENV_ROOT") or os.path.join(_home(env), ".pyenv")
    tools = uv_tools(env)
    if version[:2] < MIN_PYTHON:
        return "fail", "%s at %s; want %d.%d+" % ((have, prefix) + MIN_PYTHON)
    if below(prefix, tools):
        # an install before d25 ran the tool under uv: its interpreter is uv's, not pyenv's.
        return "ok", "%s at %s (uv tool)" % (have, prefix)
    if not below(prefix, os.path.join(pyenv_root, "versions")):
        # the plugin's launcher runs /usr/bin/python3, or AGENTIK_PYTHON (design/04 §2)
        return "ok", "%s at %s (outside pyenv, newer releases unchecked)" % (have, prefix)
    pyenv = shutil.which("pyenv", path=env.get("PATH"))
    if not pyenv:
        return "warn", "%s at %s; pyenv not on PATH, newer releases unchecked" % (have, prefix)
    try:
        listed = bounded([pyenv, "install", "--list"], PYENV_TIMEOUT, env=dict(env))[1]
    except subprocess.TimeoutExpired:
        return "warn", "%s at %s; pyenv install --list timed out after %d s, newer " \
            "releases unchecked" % (have, prefix, PYENV_TIMEOUT)
    except OSError as exc:
        return "warn", "%s; pyenv install --list failed: %s" % (have, exc)
    stable = [tuple(int(p) for p in m.groups())
              for m in re.finditer(r"(?m)^\s*(3)\.(\d+)\.(\d+)\s*$", listed)]
    newest = max(stable) if stable else None
    if newest and newest > version:
        return "warn", "newer python available: %d.%d.%d (have %s)" % (newest + (have,))
    return "ok", "%s at %s" % (have, prefix)


def first_output(argv, env):
    """(returncode, the first TOOL_BYTES of stdout, decoded with replacement) of `argv`.

    The pipe closes after TOOL_BYTES, so a child still writing ends on SIGPIPE; its
    session is killed past TOOL_TIMEOUT, and `subprocess.TimeoutExpired` propagates."""
    child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, env=env, start_new_session=True)
    deadline = time.monotonic() + TOOL_TIMEOUT
    got = []
    reader = threading.Thread(target=lambda: got.append(child.stdout.read(TOOL_BYTES)),
                              daemon=True)
    reader.start()
    reader.join(TOOL_TIMEOUT)
    code = None
    if not reader.is_alive():
        child.stdout.close()
        try:
            code = child.wait(max(deadline - time.monotonic(), 0.01))
        except subprocess.TimeoutExpired:
            code = None
    if code is None:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except OSError:
            pass
        child.wait()
        reader.join(1)
        raise subprocess.TimeoutExpired(argv, TOOL_TIMEOUT)
    return code, got[0].decode("utf-8", errors="replace")


def first_path(*paths):
    """agentik-r1 6.3: the first of `paths` that exists, else the first; a writer
    writes where this resolved."""
    for path in paths:
        if os.path.lexists(path):
            return path
    return paths[0]


def placed_off_path(env):
    """id1 R3: True when the launcher stands in ~/.local/bin, a file this user can run,
    and that folder is no entry of PATH, each entry read by its letters as `shutil.which`
    reads it."""
    folder = os.path.join(_home(env), ".local", "bin")
    launcher = os.path.join(folder, TOOL)
    if not (os.path.isfile(launcher) and os.access(launcher, os.X_OK)):
        return False
    entries = [os.path.normpath(p)
               for p in (env.get("PATH") or "").split(os.pathsep) if p]
    return os.path.normpath(folder) not in entries


def check_tool(env):
    """ok: `agentik-decisions` on PATH names this package's version; warn: absent (placed
    in ~/.local/bin off PATH, the PATH line), another version, or only the old name
    `decisions` (the alias until r2)."""
    found = shutil.which(TOOL, path=env.get("PATH"))
    if not found:
        if placed_off_path(env):
            return "warn", "`%s` is placed in ~/.local/bin, and ~/.local/bin is not on PATH " \
                "(%s)" % (TOOL, PATH_LINE)
        alias = shutil.which(ALIAS, path=env.get("PATH"))
        if alias:
            return "warn", "%s: alias only; make install" % alias
        return "warn", "`%s` not on PATH (/decisions:install-cli)" % TOOL
    # B2: a PYTHONPATH naming a checkout would make the installed tool import it.
    clean = {k: v for k, v in env.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    try:
        code, said = first_output([found, "--version"], clean)
    except subprocess.TimeoutExpired:
        return "warn", "%s --version timed out after %d s; its version unchecked (make install)" \
            % (found, TOOL_TIMEOUT)
    except (OSError, ValueError) as exc:
        return "warn", "%s --version failed: %s (make install)" % (found, exc)
    match = re.search(r"(\d+\.\d+\.\d+\S*)\s*$", said.strip()) if code == 0 else None
    if match and match.group(1) == VERSION:
        return "ok", "%s %s" % (found, VERSION)
    have = "version %s" % match.group(1) if match else "a version it does not name"
    return "warn", "%s is %s, this package is %s (make install)" % (found, have, VERSION)


def _plugins_json(env, name):
    path = os.path.join(_home(env), ".claude", "plugins", name)
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle), path
    except (OSError, ValueError, RecursionError, MemoryError):
        # ak6 review 2 R2-F1: a file nested past the decoder's depth is unreadable, no traceback
        return None, path


def check_marketplace(env):
    data, path = _plugins_json(env, "known_marketplaces.json")
    if isinstance(data, dict) and MARKETPLACE in data:
        return "ok", "%s known" % MARKETPLACE
    if isinstance(data, dict) and OLD_MARKETPLACE in data:
        return "warn", "only the old %s in %s (%s)" % (OLD_MARKETPLACE, path, MARKETPLACE_HINT)
    return "warn", "%s not in %s (%s)" % (MARKETPLACE, path, MARKETPLACE_HINT)


def check_plugin(env):
    data, path = _plugins_json(env, "installed_plugins.json")
    plugins = data.get("plugins") if isinstance(data, dict) else None
    if isinstance(plugins, dict) and PLUGIN in plugins:
        return "ok", "%s installed" % PLUGIN
    if isinstance(plugins, dict) and OLD_PLUGIN in plugins:
        return "warn", "only the old %s in %s (%s)" % (OLD_PLUGIN, path, PLUGIN_HINT)
    return "warn", "%s not in %s (%s)" % (PLUGIN, path, PLUGIN_HINT)


def _version_key(text):
    """A sort key with semver precedence: a prerelease sorts before its release."""
    match = _SEMVER.match(text.strip())
    if not match:
        raise ValueError("not a version: %r" % text)
    core = tuple(int(match.group(i)) for i in (1, 2, 3))
    pre = match.group(4)
    if pre is None:
        return core + ((1,),)
    parts = []
    for ident in pre.split("."):
        # numeric identifiers sort before alphanumeric ones
        parts.append((0, int(ident), "") if ident.isdigit() else (1, 0, ident))
    return core + ((0, tuple(parts)),)


def in_range(version, spec=PROVIDER_RANGE):
    """True when `version` satisfies every comma-separated comparator of `spec`."""
    have = _version_key(version)
    for clause in spec.split(","):
        match = re.match(r"^\s*(>=|<=|>|<|==|=)?\s*(\S+)\s*$", clause)
        if not match:
            raise ValueError("not a comparator: %r" % clause)
        op, want = match.group(1) or "==", _version_key(match.group(2))
        ok = {">=": have >= want, "<=": have <= want, ">": have > want,
              "<": have < want, "==": have == want, "=": have == want}[op]
        if not ok:
            return False
    return True


def session_state(env):
    """The session tool's state folder: its new name's under XDG_STATE_HOME, else its old one's."""
    state = env.get("XDG_STATE_HOME") or os.path.join(_home(env), ".local", "state")
    return first_path(*(os.path.join(state, name) for name in SESSION_STATE))


def read_provider(env):
    """The session's resolved file: {status, version, profile, path, detail}."""
    session = env.get("CLAUDE_CODE_SESSION_ID")
    absent = {"status": "absent", "version": None, "profile": None, "path": None,
              "detail": "none (standalone)"}
    if not session:
        return absent
    path = os.path.join(session_state(env), "sessions", session, "resolved.json")
    if not os.path.isfile(path):
        return dict(absent, path=path)
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        provider = data["provider"]
        plugin, version = provider["plugin"], str(provider["version"])
        profile = provider.get("profile")
        inside = plugin == "session" and in_range(version)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError,
            MemoryError) as exc:
        return {"status": "unparsable", "version": None, "profile": None, "path": path,
                "detail": "unparsable %s: %s" % (path, exc)}
    if not inside:
        return {"status": "out-of-range", "version": version, "profile": profile,
                "path": path, "detail": "%s %s outside %s" % (plugin, version, PROVIDER_RANGE)}
    return {"status": "in-range", "version": version, "profile": profile, "path": path,
            "detail": "session %s, profile %s" % (version, profile)}


def check_provider(provider):
    status = {"absent": "ok", "in-range": "ok"}.get(provider["status"], "warn")
    detail = provider["detail"]
    if status == "warn":
        detail += "; running standalone"
    return status, detail


def check_ledger(ledger, cwd):
    """ok: the ledger lints clean; note: none named, outside a git work tree, where no
    ledger is asked for (id1 R1); warn: none at the git top; fail: a named ledger absent
    (F16), or the lint finds problems."""
    try:
        path = locate(ledger, cwd)
    except Refusal as exc:
        if isinstance(exc, FormatRefusal):
            try:
                # d47 R10: a format-2 ledger has its check; c4 R1: a format-2 file with no
                # decisions/ fails with the line the verbs give, not d45's
                found = format2.located(ledger, cwd, refuse=True)
            except Refusal as folderless:
                return "fail", str(folderless)
            if found is not None:
                return format2.doctor_line(found, cwd)
        if ledger or isinstance(exc, FormatRefusal):  # d45 R4: a format it cannot read fails
            return "fail", str(exc)
        try:
            outside = git_top(cwd) is None
        except Refusal as git_exc:
            return "unknown", str(git_exc)
        return ("note" if outside else "warn"), str(exc)
    try:
        found, problems = lint(path, cwd)
    except Refusal as exc:
        return "fail", str(exc)
    if problems:
        return "fail", "%s: %d lint problems (%s)" % (found.path, len(problems), LINT_HINT)
    return "ok", "%s: %d entries, lint clean" % (found.path, len(found.entries))


def respeak_line(found):
    """fk4 R6: (status, detail, source) of what `speak.respeak_source` found; `source`
    is None by the variable or for `respeak@agentik`, else its five keys."""
    root, kind, by = found["root"], found["kind"], found["by"]
    if by == "variable":
        return (("ok", "%s (RESPEAK_ROOT gave it)" % root, None) if root
                else ("note", RESPEAK_ABSENT, None))
    if kind == "own" and root:
        return "ok", root, None
    source = {key: found[key] for key in ("kind", "plugin", "root", "version", "declared")}
    declared = found["declared"]
    if root:
        return "ok", ("a folder a line of the suite's sources names" if kind == "folder" else
                      "the one respeak plugin installed" if by == "file" else
                      "the respeak plugin the suite's sources name"), source
    if kind == "undecided":
        count = len(found["seen"])
        if by == "file":
            return "warn", "%d respeak plugins installed; %s" % (count, NOT_CHECKED), source
        return "warn", ("%d respeak plugins installed and none said; `ask` keeps its text "
                        "unrendered (%s)" % (count, SOURCES_HINT)), source
    if kind in ("own", "plugin", "folder") and declared:      # review 1: own too
        return "warn", ("the sources line at %s:%d names %s; `ask` keeps its text unrendered"
                        % (declared["path"], declared["line"],
                           "a folder that is gone" if kind == "folder"
                           else "a plugin that is not installed")), source
    return "note", RESPEAK_ABSENT, source


def check_respeak(env, into=None):
    """ok: the respeak root `ask` would use; note: none, and `ask` keeps its text (id1 R2);
    warn: a choice the suite's sources leave open or name wrong. With
    `into`, `into["respeak"]` takes the check's `source` (R6)."""
    status, detail, source = respeak_line(
        respeak_source(env, os.path.join(_home(env), ".claude", "plugins", "cache")))
    if into is not None:
        into["respeak"] = source
    return status, detail


def run_checks(cwd=None, env=None, ledger=None, sources=None):
    """[(name, status, detail)] and the provider summary; `sources`, a dict, takes each
    check's `source` where it has one (fk4: respeak's)."""
    cwd = os.getcwd() if cwd is None else cwd
    env = os.environ if env is None else env
    provider = read_provider(env)
    checks = [("python",) + check_python(env), ("tool",) + check_tool(env),
              ("marketplace",) + check_marketplace(env), ("plugin",) + check_plugin(env),
              ("provider",) + check_provider(provider), ("ledger",) + check_ledger(ledger, cwd),
              ("respeak",) + check_respeak(env, sources)]
    summary = ("session %s, profile %s" % (provider["version"], provider["profile"])
               if provider["status"] == "in-range" else "none")
    return checks, summary


def remedy(name, status, detail):
    """ak6 R8: the one command that mends a check, or None; a note asks for none (id1 R4)."""
    if status in ("ok", "note"):
        return None
    if name == "tool":
        return PATH_LINE if detail.endswith("(%s)" % PATH_LINE) else INSTALL_HINT
    if name == "marketplace" and MARKETPLACE_HINT in detail:
        return MARKETPLACE_HINT
    if name == "plugin" and PLUGIN_HINT in detail:
        return PLUGIN_HINT
    if name == "ledger" and status == "fail" and detail.endswith("(%s)" % LINT_HINT):
        return LINT_HINT
    if name == "respeak" and detail.endswith("(%s)" % SOURCES_HINT):
        return SOURCES_HINT
    return None


def _doctor_term(args, out, err):
    """Return the active Term for doctor output, honoring injected streams and flags."""
    existing = getattr(args, "_term", None)
    if existing is not None:
        return existing
    flags = getattr(args, "_flags", None) or {}
    return term.Term(
        no_color=bool(flags.get("no_color")),
        env=os.environ,
        out=out,
        err=err,
        plain=bool(flags.get("plain")),
        force_color=bool(flags.get("force_color")),
        ascii_mode=bool(flags.get("ascii_mode")),
        accessible=bool(flags.get("accessible")),
    )


def _reading_grade(failed, unknowns, warned):
    """Map check counts to Reading's overall health grade."""
    if failed:
        return "unhealthy"
    if unknowns:
        return "unknown"
    if warned:
        return "degraded"
    return "healthy"


def cmd_doctor(args, out, err):
    t = _doctor_term(args, out, err)
    sources = {}
    checks, provider = run_checks(ledger=getattr(args, "ledger", None), sources=sources)
    statuses = [status for _, status, _ in checks]
    exit_code = term.grade_exit(statuses)
    if getattr(args, "json", False):
        rows = []
        for n, s, d in checks:
            rows.append({"name": n, "status": s, "detail": d, "remedy": remedy(n, s, d)})
            if n in sources:
                rows[-1]["source"] = sources[n]
        payload = {
            "schema": "agentik.doctor/1",
            "ok": True,
            "tool": "decisions",
            "failed": statuses.count("fail"),
            "warned": statuses.count("warn"),
            "checks": rows,
            "provider": provider,
        }
        if statuses.count("unknown"):
            payload["unknown"] = statuses.count("unknown")
        t.json(payload)
        return exit_code
    failed = statuses.count("fail")
    warned = statuses.count("warn")
    unknowns = statuses.count("unknown")
    passed = statuses.count("ok")
    reading_rows = []
    for name, status, detail in checks:
        root = (sources.get(name) or {}).get("root")
        finding = "%s%s" % (detail, " at %s" % root if root else "")
        reading_rows.append({
            "state": status,
            "label": name,
            "finding": finding,
            "fix": remedy(name, status, detail) or "",
        })
    t.reading(
        header="agentik decisions doctor",
        grade=_reading_grade(failed, unknowns, warned),
        rows=reading_rows,
        need=failed + warned,
        unknown=unknowns,
        passed=passed,
        all_rows=True,
    )
    return exit_code

