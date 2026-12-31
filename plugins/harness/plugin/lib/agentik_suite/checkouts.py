"""Local git checkout tracking (`sources.json` and `config.yaml`) for source-backed updates."""

import json
import os
import shutil
import subprocess
import tempfile

import agentik_install
from agentik_harness.yaml_lite import config_home, find_git_top, load_yaml_file

TRACKED_TOOLS = ("agentik-observer", "agentik-harness")
GIT_ENV_STRIP = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")


def state_sources_path(env):
    """Return `$XDG_STATE_HOME/agentik-harness/sources.json` (fallback `~/.local/state`)."""
    home = env.get("HOME") or ""
    state = env.get("XDG_STATE_HOME") or ""
    if not os.path.isabs(state):
        state = os.path.join(home, ".local", "state")
    return os.path.join(state, "agentik-harness", "sources.json")


def _is_git_checkout(path):
    """A clone's top (it holds its own `.git`), or a component's folder that the `components.tsv`
    at its work tree's top lists. A plain folder inside an outer repo is neither. The work tree
    is sought from the path as spelled and from the path with its links resolved, so a listed
    component that is a link, and a link to a listed component, are both found."""
    if not (isinstance(path, str) and bool(path) and os.path.isdir(path)):
        return False
    if os.path.exists(os.path.join(path, ".git")):
        return True
    tops = {find_git_top(path), find_git_top(os.path.realpath(path))} - {None}
    return any(folder and _same_folder(folder, path) for top in tops for _, folder in _components(top))


def _same_folder(a, b):
    """True where `a` and `b` are one folder on disk, whatever their spelling."""
    try:
        return os.path.samefile(a, b)
    except (OSError, ValueError):
        return False


def _components(top):
    """`(names, <top>/<prefix>)` for each row of the `components.tsv` at `top`; `names` holds the
    row's name and source, and the folder is None where the prefix leaves the top. Empty where
    the repo has no such file."""
    try:
        with open(os.path.join(top, "components.tsv"), encoding="utf-8") as fh:
            rows = fh.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    out = []
    for raw in rows:
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        cols = raw.split("\t")
        if len(cols) < 2 or not cols[1].strip():
            continue
        prefix = cols[1].strip()
        names = {cols[0].strip()} | ({cols[2].strip()} if len(cols) > 2 else set())
        unsafe = os.path.isabs(prefix) or ".." in prefix.split("/")
        out.append((names, None if unsafe else os.path.abspath(os.path.join(top, prefix))))
    return out


def _component_folder(top, names):
    """The folder `<top>/<prefix>` of the first `components.tsv` row whose name or source is in
    `names`, or None where the repo has no such file or row."""
    for row_names, folder in _components(top):
        if row_names & set(names):
            return folder
    return None


def repo_key(path):
    """The identity of the git work tree holding `path` (its top folder's device and inode), so
    two tools of one repo, however their paths are spelled, are known as one; None outside git.
    The path's links are resolved first: a folder's repo is the repo git acts on there."""
    top = find_git_top(os.path.realpath(path)) if isinstance(path, str) and path else None
    if top is None:
        return None
    try:
        st = os.stat(top)
    except OSError:
        return None
    return (st.st_dev, st.st_ino)


def _is_harness_checkout(path):
    if not _is_git_checkout(path):
        return False
    conf = os.path.join(path, "plugin", "lib", agentik_install.CONF)
    if os.path.isfile(conf):
        try:
            with open(conf, encoding="utf-8") as fh:
                return "tool_name=agentik-harness" in fh.read()
        except OSError:
            return False
    manifest = os.path.join(path, "plugin", ".claude-plugin", agentik_install.MANIFEST)
    if os.path.isfile(manifest):
        try:
            with open(manifest, encoding="utf-8") as fh:
                doc = json.load(fh)
            return isinstance(doc, dict) and doc.get("name") == "harness"
        except (OSError, ValueError):
            return False
    return False


def _is_observer_checkout(path):
    if not _is_git_checkout(path):
        return False
    base = os.path.basename(os.path.normpath(path))
    return base == "agentik-observer" or os.path.isfile(os.path.join(path, "pyproject.toml"))


def _expand_path(raw, home):
    if not isinstance(raw, str):
        return None
    val = raw.strip()
    if val == "~" or val.startswith("~/"):
        if not home:
            return None
        val = home.rstrip("/") + val[1:]
    if not os.path.isabs(val):
        return None
    return os.path.abspath(val)


def detect_checkouts(lib, env, cwd=None):
    """Detect local `agentik-harness` and `agentik-observer` git checkouts: two clones side by
    side, or two folders of one repository that `components.tsv` names."""
    home = env.get("HOME") or ""
    harness_root = None
    if lib and not agentik_install.is_frozen(lib):
        cand = os.path.dirname(os.path.dirname(os.path.abspath(lib)))
        if _is_harness_checkout(cand):
            harness_root = os.path.abspath(cand)
    if harness_root is None and cwd:
        top = find_git_top(cwd)
        if top and _is_harness_checkout(top):
            harness_root = os.path.abspath(top)
        elif top:
            comp = _component_folder(top, ("harness", "agentik-harness"))
            if comp and _is_harness_checkout(comp):
                harness_root = comp
    if harness_root is None and home:
        launcher = os.path.join(home, ".local", "bin", "agentik-harness")
        kept = agentik_install.checkout_of(lib, env, launcher) if lib else None
        if kept and _is_harness_checkout(kept):
            harness_root = os.path.abspath(kept)

    observer_root = None
    observer_names = ("observer", "agentik-observer")
    if harness_root:
        sibling = os.path.join(os.path.dirname(harness_root), "agentik-observer")
        if _is_observer_checkout(sibling):
            observer_root = os.path.abspath(sibling)
        else:
            top = find_git_top(harness_root)
            comp = _component_folder(top, observer_names) if top else None
            if comp and _is_observer_checkout(comp):
                observer_root = comp
    if observer_root is None and cwd:
        top = find_git_top(cwd)
        if top:
            comp = _component_folder(top, observer_names)
            if os.path.basename(os.path.normpath(top)) == "agentik-observer" and _is_observer_checkout(top):
                observer_root = os.path.abspath(top)
            elif comp and _is_observer_checkout(comp):
                observer_root = comp
            else:
                sibling = os.path.join(os.path.dirname(top), "agentik-observer")
                if _is_observer_checkout(sibling):
                    observer_root = os.path.abspath(sibling)

    found = {}
    if harness_root:
        found["agentik-harness"] = harness_root
    if observer_root:
        found["agentik-observer"] = observer_root
    return found


def _read_json_dict(path):
    data = agentik_install.read_regular(path)
    if data is None:
        return {}
    try:
        doc = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {}
    return doc if isinstance(doc, dict) else {}


def record_sources(lib, env, cwd=None):
    """Record detected source checkouts in `$XDG_STATE_HOME/agentik-harness/sources.json`."""
    found = detect_checkouts(lib, env, cwd=cwd)
    if not found:
        return None
    path = state_sources_path(env)
    existing = _read_json_dict(path)
    merged = dict(existing)
    merged.update(found)
    if merged == existing and os.path.isfile(path):
        return path
    folder = os.path.dirname(path)
    try:
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".sources.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(merged, fh, indent=2, sort_keys=True)
                fh.write("\n")
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except OSError:
        return None
    return path


def _config_yaml_sources(env):
    home = env.get("HOME") or ""
    cfg_path = os.path.join(config_home(env), "agentik", "config.yaml")
    if not os.path.isfile(cfg_path):
        return {}
    try:
        doc = load_yaml_file(cfg_path)
    except (OSError, ValueError):
        return {}
    block = doc.get("sources") if isinstance(doc, dict) else None
    if not isinstance(block, dict):
        return {}
    aliases = {
        "agentik-harness": "agentik-harness",
        "harness": "agentik-harness",
        "agentik-observer": "agentik-observer",
        "observer": "agentik-observer",
    }
    out = {}
    for key, raw in block.items():
        canon = aliases.get(key)
        if not canon:
            continue
        expanded = _expand_path(raw, home)
        if expanded:
            out[canon] = expanded
    return out


def load_recorded_sources(env):
    """Load existing local git checkouts from `sources.json` and `config.yaml` `sources:`."""
    home = env.get("HOME") or ""
    raw = _read_json_dict(state_sources_path(env))
    merged = {}
    for name in TRACKED_TOOLS:
        expanded = _expand_path(raw.get(name), home)
        if expanded:
            merged[name] = expanded
    merged.update(_config_yaml_sources(env))
    return {name: merged[name] for name in TRACKED_TOOLS if name in merged and _is_git_checkout(merged[name])}


def _git_env(env):
    return {k: v for k, v in env.items() if k not in GIT_ENV_STRIP}


def git_clean_and_upstream(repo, env, timeout=10):
    """Return `(True, None)` when `repo` has a clean working tree and an upstream branch."""
    git = shutil.which("git", path=env.get("PATH", ""))
    if not git or not _is_git_checkout(repo):
        return False, "git or checkout unavailable"
    genv = _git_env(env)
    try:
        st = subprocess.run(
            [git, "-C", repo, "status", "--porcelain"],
            env=genv,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if st.returncode != 0 or st.stdout.strip():
        return False, "working tree is dirty"
    try:
        up = subprocess.run(
            [git, "-C", repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"],
            env=genv,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if up.returncode != 0 or not up.stdout.strip():
        return False, "no upstream branch"
    return True, None


def pull_ff_only(repo, env, timeout=30):
    """Run `git -C <repo> pull --ff-only` with a bounded timeout; return `(returncode, detail)`."""
    git = shutil.which("git", path=env.get("PATH", ""))
    if not git:
        return 1, "git is not on PATH"
    genv = _git_env(env)
    try:
        proc = subprocess.run(
            [git, "-C", repo, "pull", "--ff-only"],
            env=genv,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return 124, "timed out after %ds" % timeout
    except OSError as exc:
        return 1, exc.strerror or str(exc)
    combined = (proc.stderr or "") + "\n" + (proc.stdout or "")
    lines = [ln.strip() for ln in combined.splitlines() if ln.strip()]
    return proc.returncode, (lines[-1] if lines else "")


def observer_installed(env):
    """True when `agentik-observer` is on PATH or in `~/.local/bin`."""
    if shutil.which("agentik-observer", path=env.get("PATH", "")):
        return True
    home = env.get("HOME") or ""
    if not home:
        return False
    cand = os.path.join(home, ".local", "bin", "agentik-observer")
    return os.path.isfile(cand) and os.access(cand, os.X_OK)
