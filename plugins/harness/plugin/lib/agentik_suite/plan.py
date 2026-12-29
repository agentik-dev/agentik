"""The setup plan: seven reads, each with a state, and what setup would do where it is not ok.

Every step is a read: it opens files and looks names up on PATH, and starts no process, `claude`
included, but one: a plugin that ships its command and has no launcher on PATH is asked
`describe --json` through the suite's own reader (tools.describe_all, its cache and its wall), and
one whose counted answer lists no `install-cli` verb runs from its own folder (row
sp1-launcher-step); and a chosen plugin's need that is a module, which each interpreter of PYTHONS in
turn is asked to import, from `/`, each under NEED_WALL seconds, until one does (rows ic2-needs R1,
sn1-need-notread R1). Each need not met is a step-1 row of
state `warn`, which setup runs on past. A plugin's files are Claude Code's own, under ${CLAUDE_CONFIG_DIR:-~/.claude}/plugins/:
known_marketplaces.json, an object keyed by marketplace name, and installed_plugins.json, read
through the finder (`sources`, row fk1-sources): steps 3, 4 and 7 plan by the source that stands
for each name (row fk2-plan), and setup installs no id outside its own marketplace. An absent or unreadable file
reads as nothing known, as does one that fails to parse. A step is a dict: n, id, state (ok, todo or blocked), subject, the
message id and values of its detail, the command (None when there is none) and its line: `run`, one
a yes runs (steps 2 to 5), `add` for the shell profile (step 6), or `later`, the reader's own to
run after setup (step 7's doctors), or `page`, a tool's page, which nothing opens: a tool whose
table row holds a `page` installs its own command, so steps 4 and 7 place, describe and run
nothing of it but the finder's file (row fh13), and its step 4 row then holds `page`. A
plugin's install-cli places the door, so while step 4 has a row to do the door's row names no line
(row sm1-setup-ask R2).
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys

import agentik_install

MARKETPLACE = "agentik"
SOURCE = "agentik-dev/agentik"
FORMER_SOURCES = ("agentik-dev/agentik-commons",)
FLOOR = (3, 9)
DOOR = agentik_install.DOOR
SUITE = "agentik-harness"  # the command the door hands a word it has no tool for
HOSTS = ("claude", "agy", "auggie")
HOST_CHOICES = ("claude", "agy", "auggie", "all")
DEFAULT_PLUGINS = ("session", "decisions", "agents")
PROFILE_LINE = 'export PATH="$HOME/.local/bin:$PATH"'
# How each word of a plugin's need is read: a command on PATH, and the Python it must run when there
# is one (row ic2-needs R1). A word with no reading makes no row. The word comes from a `needs` row
# of the tool's describe in the cache, whose `name` is the word in any case and whose `optional` is
# not true, else from public.json's `needs` (row ak10c5-table-gone R4); setup starts no describe.
NEEDS = {"Go": ("go", None), "PyYAML": ("python3", "import yaml"), "uv": ("uv", None)}
NEED_WALL = 2.0
# The interpreters a module need is asked of, in order (row sn1-need-notread R1): the python3 first
# on PATH, then those the needing tool's own launcher tries after it, in its order, so the plan finds
# a module where the tool finds it. A bare name is looked up on PATH, a path stands as it is.
PYTHONS = ("python3", "/usr/bin/python3", "/opt/homebrew/bin/python3", "/usr/local/bin/python3",
           "python3.13", "python3.12")


def needs_of(answer, words):
    """The need words of one tool: from a counted describe `answer`, each `needs` row not optional
    whose `name` is a word of NEEDS in any case; with no answer, `words` (public.json's) as given."""
    if answer is None:
        return list(words or ())
    by_case = {w.lower(): w for w in NEEDS}
    found = []
    for row in answer.get("needs") or ():
        name = row.get("name") if isinstance(row, dict) else None
        word = by_case.get(name.lower()) if isinstance(name, str) else None
        if word and row.get("optional") is not True and word not in found:
            found.append(word)
    return found


def _read_json(path):
    """The JSON at `path`, or None; a path that is no regular file is never opened (ak2b review 1)."""
    data = agentik_install.read_regular(path)
    if data is None:
        return None
    try:
        return json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):  # a file nested past the parser's depth too
        return None


def manifest(lib):
    """The manifest: in a frozen tree the copy beside the code, so the installed command plans
    the default set too; in the plugin its .claude-plugin/plugin.json."""
    if agentik_install.is_frozen(lib):
        path = os.path.join(lib, agentik_install.MANIFEST)
    else:
        path = os.path.join(os.path.dirname(lib), ".claude-plugin", agentik_install.MANIFEST)
    found = _read_json(path)
    return found if isinstance(found, dict) else {}


def own_command(lib, tool):
    """The path that runs this command: <plugin>/bin/<tool> in a plugin, <lib>/<runner> in a
    frozen tree, the runner's name from the conf."""
    if not agentik_install.is_frozen(lib):
        return os.path.join(os.path.dirname(lib), "bin", tool)
    try:
        return os.path.join(lib, agentik_install.names(lib)["runner"])
    except (OSError, ValueError):
        return os.path.join(lib, tool)


def _own_cmd_prefix(lib, tool):
    """Shell-quoted command prefix to run this command, invoking python -I on a frozen runner."""
    exe = own_command(lib, tool)
    if agentik_install.is_frozen(lib):
        return "%s -I %s" % (shlex.quote(sys.executable), shlex.quote(exe))
    return shlex.quote(exe)


def own_door(lib):
    """The door this command's install-cli writes: the plugin's bin/agentik, or the tree's."""
    if agentik_install.is_frozen(lib):
        return os.path.join(lib, agentik_install.DOOR)
    return os.path.join(os.path.dirname(lib), "bin", agentik_install.DOOR)


def default_set(lib):
    """The plugins the manifest's dependencies list, a bare name or {name, ...}, else DEFAULT_PLUGINS."""
    names = []
    for dep in manifest(lib).get("dependencies") or []:
        dep = dep.get("name") if isinstance(dep, dict) else dep
        if isinstance(dep, str) and dep and dep not in names:
            names.append(dep)
    return names or list(DEFAULT_PLUGINS)


def resolve_hosts(host_opt, env, for_doctor=False):
    """Active hosts tuple from ('claude', 'agy', 'auggie'), auto-detected when host_opt is None."""
    if host_opt == "all":
        return HOSTS
    if host_opt in HOSTS:
        return (host_opt,)
    search = env.get("PATH", "")
    found = [h for h in HOSTS if shutil.which(h, path=search)]
    if for_doctor and "claude" not in found:
        cdir = env.get("CLAUDE_CONFIG_DIR") or os.path.join(env.get("HOME") or "", ".claude")
        if os.path.isdir(os.path.join(cdir, "plugins")):
            found.insert(0, "claude")
    if not found and (env.get("ANTIGRAVITY_CONVERSATION_ID") or env.get("ANTIGRAVITY_LS_ADDRESS")):
        found.append("agy")
    if not found:
        return () if for_doctor else ("claude",)
    return tuple(found)


def known(env, lib):
    """The names setup plans, sorted (row ic2-needs R2): each name the suite knows (tools.known:
    the marketplace file's, public.json's, each installed `<name>@agentik`, each `sources`
    line's) and the suite's own."""
    from . import tools  # tools imports this module at its top
    return sorted(set(tools.known(env, lib)) | {manifest(lib).get("name") or "harness", "suite"})


def shown(path, home):
    """A path as the user would type it: under HOME, from `~`."""
    if home and (path == home or path.startswith(home.rstrip("/") + "/")):
        return "~" + path[len(home.rstrip("/")):]
    return path


def bin_on_path(home, search):
    """True when ~/.local/bin is one of PATH's folders: step 6's read."""
    entries = [os.path.normpath(p) for p in search.split(os.pathsep) if p]
    return os.path.normpath(os.path.join(home, ".local", "bin")) in entries


def door_off(env):
    """The door at ~/.local/bin/agentik, a regular executable file, while that folder is off PATH,
    else None: the state whose one act left is step 6's line, which setup's close and doctor's
    door row and close all name (row ic1-close R2)."""
    home = env.get("HOME") or ""
    if not home or bin_on_path(home, env.get("PATH", "")):
        return None
    door = os.path.join(home, ".local", "bin", DOOR)
    return door if os.path.isfile(door) and os.access(door, os.X_OK) else None


def interpreters(search):
    """The `(word, path)` of each interpreter of PYTHONS that stands here, in its order, one a real
    path: an interpreter met twice is asked once (row sn1-need-notread R1)."""
    found, seen = [], set()
    for word in PYTHONS:
        exe = shutil.which(word, path=search)
        real = os.path.realpath(exe) if exe else None
        if exe and real not in seen:
            seen.add(real)
            found.append((word, exe))
    return found


def _imports(exe, code, env):
    try:
        done = subprocess.run([exe, "-c", code], cwd="/", env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=NEED_WALL)
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def need_met(need, search, env):
    """True when `need` is met, False when not, None when it has no reading (NEEDS): its command
    on PATH; for a module, an interpreter of PYTHONS that imports it from `/`, stdin closed, each
    within NEED_WALL, the walk stopping at the first that does."""
    how = NEEDS.get(need)
    if how is None:
        return None
    if how[1] is None:
        return bool(shutil.which(how[0], path=search))
    return any(_imports(exe, how[1], env) for _, exe in interpreters(search))


def _market_lacks(entry, names, rows):
    """Chosen plugins planned from the agentik marketplace that the marketplace's own
    marketplace.json does not name; empty where the file is absent, unreadable, or lacks a
    plugins list (row cm1 R8)."""
    where = entry.get("installLocation") if isinstance(entry, dict) else None
    if not isinstance(where, str) or not where:
        return []
    market = _read_json(os.path.join(where, ".claude-plugin", "marketplace.json"))
    plugins = market.get("plugins") if isinstance(market, dict) else None
    if not isinstance(plugins, list):
        return []
    listed = {p["name"] for p in plugins if isinstance(p, dict) and isinstance(p.get("name"), str)}
    return [n for n in names if rows[n]["kind"] in ("own", "absent") and n not in listed]


def _step(n, sid, state, subject, mid, command=None, line="run", **values):
    return {"n": n, "id": sid, "state": state, "subject": subject, "mid": mid,
            "values": values, "command": command, "line": line}


def in_place(sources, env):
    """The names, of {name: command}, whose counted describe answer lists no verb install-cli; a
    command that answers nothing counted is not among them."""
    if not sources:
        return set()
    from . import tools  # tools imports this module at its top
    found, _ = tools.describe_all([{"name": n, "exe": e} for n, e in sorted(sources.items())], env)
    names = set()
    for name, (state, answer) in found.items():
        verbs = [v.get("name") if isinstance(v, dict) else v for v in (answer or {}).get("verbs") or ()]
        if state == "answers" and "install-cli" not in verbs:
            names.add(name)
    return names


def _real(path):
    try:
        return os.path.realpath(path)
    except (OSError, ValueError):
        return path


def _under(path, root):
    """True when `path`, resolved, is `root`, resolved, or lies inside it."""
    if not path or not root:
        return False
    path, root = _real(path), _real(root)
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def _same(a, b):
    """True when `a` and `b` are one file; never raises (review 1 F2)."""
    try:
        return os.path.samefile(a, b)
    except (OSError, ValueError):
        return False


def _earlier(path, bindir, search):
    """True when `path`'s folder comes before `bindir` on PATH, and `bindir` is on it; each folder
    resolved, so a folder linked to `bindir` is `bindir` (review 1 F2)."""
    entries = [_real(os.path.normpath(p or ".")) for p in search.split(os.pathsep)]
    here, there = _real(os.path.dirname(path)), _real(bindir)
    if there not in entries or here not in entries:
        return False
    return entries.index(here) < entries.index(there)


def _cwd(cwd):
    if cwd is not None:
        return cwd
    try:
        return os.getcwd()
    except OSError:
        return None


def _command(root, name):
    """The source's own `bin/agentik-<name>`, or None: a file that is not a regular file, or that
    resolves out of the root, is no command, as the finder holds it (review 1 F1)."""
    path = os.path.join(root, "bin", "agentik-" + name)
    return path if os.path.isfile(path) and _under(path, root) else None


def _page_runs(row, where):
    """The file that runs for a tool with a page: the one the finder names, else W when the
    finder's own test calls it executable, on PATH or not (row fh13 review 1 F2)."""
    from . import sources  # sources imports this module at its top
    runs = (row["runs"] or {}).get("path")
    return runs or (where if sources._executable(where) else None)


_RUNS_TREE = re.compile(r"\$\{?(TREE|CODE)\b")  # a launcher that runs from the folder it names
_RUNNER = re.compile(r'"\$\{?TREE\}?/([^"/\s]+)"')  # install-cli's `[ -f "$TREE/<runner>" ]`


def code_gone(path):
    """The tree the launcher at `path` runs from, when that folder or the runner in it is gone,
    a runner it cannot read counting as gone, as the launcher reads it, else None (row
    up1-tree-gone R1; up3-forward-only review 1 F2). A launcher runs from its tree when its text uses the `TREE`
    (or an older form's `CODE`) it names; one that never does is not read as gone. Never raises."""
    read = agentik_install.read_launcher(path)
    tree = (read or {}).get("tree")
    if not tree:
        return None
    data = agentik_install.read_regular(path, 65536) or b""
    text = data.decode("utf-8", "surrogateescape")
    if not _RUNS_TREE.search(text):
        return None
    runner = _RUNNER.search(text)
    if not os.path.isdir(tree) or (runner and not agentik_install.runner_stands(os.path.join(tree, runner.group(1)))):
        return tree
    return None


def _plugin_row(n, name, row, home):
    """Step 3 for a source that is not the marketplace's own: (step, (version, command) or None)."""
    root, ver = row["root"], row["version"]
    if row["kind"] == "undecided":
        seen = row["seen"]
        ids = list(dict.fromkeys(s["plugin"] for s in seen))  # plugins, not entries (review 1 F3)
        if len(seen) == 1 and seen[0]["scope"] in ("project", "local"):
            return _step(n, "plugin", "todo", name, "setup.plugin.held.repo", name=name), None
        if len(ids) == 1:
            return _step(n, "plugin", "todo", name, "setup.plugin.held.twice", name=name, id=ids[0]), None
        return _step(n, "plugin", "todo", name, "setup.plugin.held", name=name, count=len(ids)), None
    subject = row["plugin"] or (shown(root, home) if isinstance(root, str) else name)
    if row["found"] and isinstance(root, str) and os.path.isdir(root):
        if isinstance(ver, str) and ver:
            step = _step(n, "plugin", "ok", subject, "setup.plugin.source", name=name, version=ver)
        else:
            step = _step(n, "plugin", "ok", subject, "setup.plugin.source.none", name=name)
        return step, (ver, _command(root, name))
    at = row["declared"]
    if at and not row["found"]:
        return _step(n, "plugin", "todo", subject, "setup.plugin.declared",
                     at="%s:%s" % (shown(at["path"], home), at["line"])), None
    return _step(n, "plugin", "todo", subject, "setup.plugin.gone"), None


def build(names, env, lib, tool, version, cwd=None, hosts=None, check_hosts=False):
    from . import tools  # tools imports this module at its top
    active_hosts = ("claude",) if hosts is None else tuple(hosts)
    has_claude = "claude" in active_hosts
    home = env.get("HOME") or ""
    search = env.get("PATH", "")
    config = env.get("CLAUDE_CONFIG_DIR") or os.path.join(home, ".claude")
    bindir = os.path.join(home, ".local", "bin")
    steps = []

    # 1: what setup itself needs
    req_cmds = ("claude", "git") if has_claude else ("git",)
    for cmd in req_cmds:
        found = shutil.which(cmd, path=search)
        if found:
            steps.append(_step(1, "prereqs", "ok", cmd, "setup.cmd.found", path=found))
        else:
            steps.append(_step(1, "prereqs", "blocked", cmd, "setup.cmd.missing"))
    if check_hosts or not has_claude:
        for hcmd in active_hosts:
            if hcmd == "claude":
                continue
            found = shutil.which(hcmd, path=search)
            if found:
                steps.append(_step(1, "prereqs", "ok", hcmd, "setup.cmd.found", path=found))
            elif check_hosts:
                steps.append(_step(1, "prereqs", "blocked", hcmd, "setup.cmd.missing"))
    ver = "%d.%d.%d" % sys.version_info[:3]
    floor = "%d.%d" % FLOOR
    if sys.version_info[:2] >= FLOOR:
        steps.append(_step(1, "prereqs", "ok", "python3", "setup.python.ok",
                           version=ver, path=sys.executable, floor=floor))
    else:
        steps.append(_step(1, "prereqs", "blocked", "python3", "setup.python.low",
                           version=ver, path=sys.executable, floor=floor))
    # each chosen plugin's need, named when it is not met (row ic2-needs R1)
    rows = tools.rows(env, lib, _cwd(cwd), names=names) if has_claude else {}
    listed = tools.public(lib)["needs"] if has_claude else {}
    for name in (names if has_claude else ()):
        runs = rows[name].get("runs") if isinstance(rows.get(name), dict) else None
        exe = runs.get("path") if isinstance(runs, dict) else None
        told = tools.cached(name, exe, env) if exe else None
        for need in needs_of(told, listed.get(name)):
            if isinstance(need, str) and need_met(need, search, env) is False:
                program, module = NEEDS[need]
                tried = [word for word, _ in interpreters(search)] if module else []
                if tried:
                    steps.append(_step(1, "need", "warn", need, "setup.need.module", name=name,
                                       program=program, module=need, tried=", ".join(tried)))
                else:
                    steps.append(_step(1, "need", "warn", need, "setup.need.missing", name=name))

    have, pages, placed, inplace, direct = {}, {}, [], set(), set()
    if has_claude:
        # 2: the marketplace
        known_mkts = _read_json(os.path.join(config, "plugins", "known_marketplaces.json"))
        if isinstance(known_mkts, dict) and MARKETPLACE in known_mkts:
            entry = known_mkts.get(MARKETPLACE)
            lacking = _market_lacks(entry, names, rows)
            if lacking:
                source = entry.get("source") if isinstance(entry, dict) else None
                where = entry.get("installLocation") if isinstance(entry, dict) else None
                if isinstance(source, dict) and source.get("source") == "directory":
                    steps.append(_step(2, "marketplace", "warn", MARKETPLACE,
                                       "setup.market.lacks.local",
                                       names=", ".join(lacking),
                                       path=shown(where, home)))
                else:
                    steps.append(_step(2, "marketplace", "warn", MARKETPLACE,
                                       "setup.market.lacks",
                                       names=", ".join(lacking)))
            else:
                steps.append(_step(2, "marketplace", "ok", MARKETPLACE, "setup.market.ok"))
        else:
            steps.append(_step(2, "marketplace", "todo", MARKETPLACE, "setup.market.missing",
                               "claude plugin marketplace add %s" % SOURCE))

        # 3: each plugin by the source that stands for it
        for name in names:
            row = rows[name]
            if row["kind"] not in ("own", "absent"):
                step, got = _plugin_row(3, name, row, home)
                steps.append(step)
                if got:
                    have[name] = got
                continue
            key = "%s@%s" % (name, MARKETPLACE)
            install = "claude plugin install %s" % shlex.quote(key)
            ver, root = (row["version"], row["root"]) if row["kind"] == "own" else (None, None)
            if not (isinstance(ver, str) and ver):
                steps.append(_step(3, "plugin", "todo", key, "setup.plugin.missing", install))
            elif isinstance(root, str) and os.path.isdir(root):
                have[name] = (ver, _command(root, name))
                steps.append(_step(3, "plugin", "ok", key, "setup.plugin.ok", version=ver))
            else:
                steps.append(_step(3, "plugin", "todo", key, "setup.plugin.broken", install, version=ver))

        # 4: each plugin's launcher on the terminal's PATH
        pages = {n: p for n, p in ((n, tools.page(lib, n)) for n in names) if p}
        inplace = in_place({n: have[n][1] for n in names if n in have and have[n][1] and n not in pages
                            and agentik_install.read_launcher(os.path.join(bindir, "agentik-" + n)) is None},
                           env)
        for name in names:
            row = rows[name]
            if name not in have and row["kind"] not in ("own", "absent"):
                continue
            exe = "agentik-%s" % name
            where = os.path.join(bindir, exe)
            if name in pages:
                runs = _page_runs(row, where)
                if runs:
                    steps.append(_step(4, "launcher", "ok", shown(where, home), "setup.launcher.theirs",
                                       name=name, path=shown(runs, home)))
                else:
                    steps.append(_step(4, "launcher", "todo", shown(where, home), "setup.launcher.page",
                                       line="page", name=name))
                    steps[-1]["page"] = pages[name]
                continue
            read = agentik_install.read_launcher(where)
            if read is not None:
                placed.append(where)
            if name not in have:
                steps.append(_step(4, "launcher", "todo", shown(where, home), "setup.launcher.wait"))
                continue
            want, source = have[name]
            command = "%s install-cli" % shlex.quote(source) if source else None
            gone = code_gone(where) if read is not None else None
            runs = (row["runs"] or {}).get("path")
            if not source:
                steps.append(_step(4, "launcher", "ok", shown(where, home), "setup.launcher.none"))
                placed = [p for p in placed if p != where]
            elif runs and not _same(runs, where) and not _under(runs, row["root"]) \
                    and _earlier(runs, bindir, search):
                steps.append(_step(4, "launcher", "todo", shown(where, home), "setup.launcher.earlier",
                                   path=shown(runs, home)))
                direct.add(name)
            elif os.path.islink(where) and os.path.isfile(where) and _under(where, row["root"]):
                steps.append(_step(4, "launcher", "ok", shown(where, home), "setup.launcher.link"))
                direct.add(name)
            elif read is None and name in inplace:
                steps.append(_step(4, "launcher", "ok", shown(where, home), "setup.launcher.inplace"))
            elif read is None:
                steps.append(_step(4, "launcher", "todo", shown(where, home), "setup.launcher.missing",
                                   command))
            elif gone:
                steps.append(_step(4, "launcher", "todo", shown(where, home), "setup.launcher.gone",
                                   command, tree=shown(gone, home)))
            elif not (isinstance(want, str) and want):
                steps.append(_step(4, "launcher", "ok", shown(where, home), "setup.launcher.noversion"))
            elif read.get("version") == want:
                steps.append(_step(4, "launcher", "ok", shown(where, home), "setup.launcher.ok",
                                   version=want))
                placed.insert(0, placed.pop())
            elif row["kind"] == "own" and agentik_install.newer(read.get("version"), want):
                steps.append(_step(4, "launcher", "ok", shown(where, home), "setup.launcher.newer",
                                   have=read["version"], want=want))
            elif read.get("version"):
                mid = "setup.launcher.behind" if row["kind"] == "own" else "setup.launcher.other"
                steps.append(_step(4, "launcher", "todo", shown(where, home), mid,
                                   command, have=read["version"], want=want))
            else:
                steps.append(_step(4, "launcher", "todo", shown(where, home), "setup.launcher.unread",
                                   command, want=want))

    # 5: the suite's own launcher and the door, each placed by this command's own install-cli
    own = os.path.join(bindir, tool)
    read = agentik_install.read_launcher(own)
    place = "%s install-cli" % _own_cmd_prefix(lib, tool)
    theirs, newer = (read or {}).get("version"), False
    if theirs and theirs != version:
        a, b = agentik_install.order(theirs), agentik_install.order(version)
        newer = a is not None and b is not None and a > b
    gone = code_gone(own) if read is not None else None
    if read is None:
        steps.append(_step(5, "suite", "todo", shown(own, home), "setup.suite.missing", place))
    elif gone:  # whatever the versions say, from this command (row up1-tree-gone R1)
        steps.append(_step(5, "suite", "todo", shown(own, home), "setup.suite.gone", place,
                           tree=shown(gone, home)))
    elif theirs == version:
        steps.append(_step(5, "suite", "ok", shown(own, home), "setup.suite.ok", version=version))
    elif newer:  # never moved backward: its own install-cli places the door (ak2b review 1)
        steps.append(_step(5, "suite", "ok", shown(own, home), "setup.suite.newer",
                           have=theirs, want=version))
        place = "%s install-cli" % shlex.quote(own)
    elif theirs and agentik_install.order(theirs) is not None:
        steps.append(_step(5, "suite", "todo", shown(own, home), "setup.suite.behind", place,
                           have=read["version"], want=version))
    else:
        steps.append(_step(5, "suite", "todo", shown(own, home), "setup.suite.unread", place,
                           want=version))
    door = os.path.join(bindir, agentik_install.DOOR)
    fate = agentik_install.door_fate(door, own_door(lib))
    if fate == "keep":
        steps.append(_step(5, "door", "ok", shown(door, home), "setup.door.ok"))
    elif fate in ("link", "unversioned"):
        mid = {"link": "setup.door.link", "unversioned": "setup.door.unversioned"}[fate]
        steps.append(_step(5, "door", "ok", shown(door, home), mid))
    elif steps[-1]["command"]:
        steps.append(_step(5, "door", "todo", shown(door, home), "setup.door.above"))
    elif any(s["n"] == 4 and s["state"] == "todo" and (s["command"] or s["mid"] == "setup.launcher.wait")
             for s in steps):  # a plugin's install-cli places it
        steps.append(_step(5, "door", "todo", shown(door, home), "setup.door.plugin"))
    else:
        steps.append(_step(5, "door", "todo", shown(door, home), "setup.door.place", place))

    # 5b: multi-host preference and plugin sync (Claude Code / Antigravity / Auggie)
    if active_hosts:
        from agentik_harness.sync import default_agy_plugin_dir, default_claude_settings_path, sync_targets
        from agentik_harness.yaml_lite import find_git_top
        target_cwd = _cwd(cwd) or home
        runner_prefix = _own_cmd_prefix(lib, tool)
        if "claude" in active_hosts:
            csettings = default_claude_settings_path(env)
            sres = sync_targets(host="claude", repos=[target_cwd] if target_cwd else None,
                                dry_run=True, env=env)
            stale = any(a["status"] == "would_write" for a in sres["actions"])
            scmd = "%s sync --host claude" % runner_prefix
            steps.append(_step(5, "host", "todo" if stale else "ok", shown(csettings, home),
                               "setup.host.sync" if stale else "setup.host.ok",
                               scmd if stale else None, host="claude"))
        if "agy" in active_hosts:
            pdir = default_agy_plugin_dir(env)
            sres = sync_targets(host="agy", repos=[target_cwd] if target_cwd else None,
                                dry_run=True, env=env)
            stale = any(a["status"] == "would_write" for a in sres["actions"])
            scmd = "%s sync --host agy" % runner_prefix
            steps.append(_step(5, "host", "todo" if stale else "ok", shown(pdir, home),
                               "setup.host.sync" if stale else "setup.host.ok",
                               scmd if stale else None, host="agy"))
        if "auggie" in active_hosts and target_cwd:
            top = find_git_top(target_cwd) or target_cwd
            aug_dst = os.path.join(top, ".augment", "rules", "agentik.md")
            sres = sync_targets(host="auggie", repos=[top], dry_run=True, env=env)
            stale = any(a["status"] == "would_write" for a in sres["actions"])
            scmd = "%s sync --host auggie %s" % (runner_prefix, shlex.quote(top))
            steps.append(_step(5, "host", "todo" if stale else "ok", shown(aug_dst, home),
                               "setup.host.sync" if stale else "setup.host.ok",
                               scmd if stale else None, host="auggie"))

    # 6: ~/.local/bin on PATH
    if bin_on_path(home, search):
        steps.append(_step(6, "path", "ok", shown(bindir, home), "setup.path.ok"))
    else:
        steps.append(_step(6, "path", "todo", shown(bindir, home), "setup.path.missing",
                           PROFILE_LINE, line="add"))

    # 7: the doctors, last, each named once its launcher is placed
    if has_claude:
        for name in names:
            if name not in have and rows[name]["kind"] not in ("own", "absent"):
                continue
            exe = "agentik-%s" % name
            where = os.path.join(bindir, exe)
            runs = (rows[name]["runs"] or {}).get("path")
            if name in pages:
                runs = _page_runs(rows[name], where)
            if name in pages and not runs:
                steps.append(_step(7, "doctor", "todo", exe, "setup.doctor.page"))
            elif name in pages:
                steps.append(_step(7, "doctor", "todo", exe, "setup.doctor.todo",
                                   "%s doctor" % shlex.quote(runs), line="later"))
            elif name in have and not have[name][1]:
                steps.append(_step(7, "doctor", "ok", exe, "setup.doctor.nocmd"))
            elif name in inplace:
                steps.append(_step(7, "doctor", "todo", exe, "setup.doctor.todo",
                                   "%s doctor" % shlex.quote(runs or have[name][1]), line="later"))
            elif where in placed or name in direct:
                steps.append(_step(7, "doctor", "todo", exe, "setup.doctor.todo",
                                   "%s doctor" % shlex.quote(runs or where), line="later"))
            else:
                steps.append(_step(7, "doctor", "todo", exe, "setup.doctor.wait"))
        if not names:
            steps.append(_step(7, "doctor", "ok", tool, "setup.doctor.none"))
    else:
        h_label = active_hosts[0] if len(active_hosts) == 1 else "all"
        doc_cmd = shlex.quote(own) if read is not None else _own_cmd_prefix(lib, tool)
        steps.append(_step(7, "doctor", "todo", tool, "setup.doctor.host",
                           "%s doctor --host %s" % (doc_cmd, shlex.quote(h_label)),
                           line="later", host=h_label, tool=tool))

    # with step 1 blocked no line can work yet, so no step names one to run, and the door's row,
    # its message chosen after this pass, promises none
    if any(s["state"] == "blocked" for s in steps):
        for s in steps:
            if s["line"] in ("run", "later"):
                s["command"] = None
            if s["id"] == "door" and s["state"] != "ok":
                s["mid"] = "setup.door.blocked"
    return steps
