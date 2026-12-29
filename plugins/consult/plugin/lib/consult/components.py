"""Optional Consult hygiene scopes. Never import a reviewed checkout's scripts."""
import os
import re
import stat
import unicodedata
from pathlib import Path

from . import discover, table


class Incomplete(Exception):
    """An input did not identify an unambiguous scan."""


def _index(top, env, name):
    """Read one ordinary stage-zero blob by object ID, without filters."""
    code, listing = discover.git(top, env, "ls-files", "--stage", "-z", "--", name)
    if code:
        raise Incomplete("cannot read the Git index")
    if not listing:
        return None
    match = re.fullmatch(r"100(?:644|755) ([0-9a-f]{40,64}) 0\t" + re.escape(name) + "\0", listing)
    if not match:
        raise Incomplete("expected one regular indexed " + name)
    oid = match.group(1)
    code, size = discover.git(top, env, "--no-replace-objects", "cat-file", "-s", oid)
    if code or not size.strip().isdigit() or int(size) > 65536:
        raise Incomplete("cannot verify size of " + name)
    code, text = discover.git(top, env, "--no-replace-objects", "cat-file", "blob", oid)
    if code:
        raise Incomplete("cannot read " + name)
    try:
        text.encode("utf-8")
    except UnicodeError:
        raise Incomplete("invalid UTF-8 in " + name) from None
    return text


def _fold(name):
    return unicodedata.normalize("NFD", name).casefold()


def manifest(top, env):
    text = _index(top, env, "components.tsv")
    if not text:
        raise Incomplete("missing indexed components.tsv")
    names, paths = set(), {}
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        fields = line.split("\t")
        if len(fields) != 3 or not all(fields):
            raise Incomplete("bad components.tsv row %d" % number)
        name, prefix, _ = fields
        parts = prefix.split("/")
        if (not re.fullmatch(r"[\w.-]+", name) or _fold(name) in names
                or _fold(prefix) in paths or len(paths) >= 128
                or any(part.casefold() in {".", "..", ".git"}
                       or not re.fullmatch(r"[\w.-]+", part) for part in parts)):
            raise Incomplete("unsafe or duplicate components.tsv row %d" % number)
        names.add(_fold(name))
        paths[_fold(prefix)] = prefix
    if not names:
        raise Incomplete("empty components.tsv")
    return names, sorted(paths.values(), key=len, reverse=True)


def _folder(top, prefix):
    folder = Path(top)
    for part in Path(prefix).parts:
        folder = folder / part
        if not stat.S_ISDIR(folder.lstat().st_mode) or os.path.lexists(folder / ".git"):
            raise Incomplete("expected a component directory in this worktree")
    for name in (".hygiene-allow", ".hygiene-live"):
        policy = folder / name
        if os.path.lexists(policy) and not stat.S_ISREG(policy.lstat().st_mode):
            raise Incomplete("expected a regular " + name)
    return str(folder)


def _names_only(mod, top, path, compiled, names):
    """The root permits sibling matches only when all are manifest names."""
    lines, oversized = mod.read_lines(path, os.path.join(top, path))
    if oversized or any(groups is not mod.ALL for _, groups in lines):
        return False
    found = False
    for line, _ in lines:
        for group, pattern in compiled:
            if group == "sibling":
                for match in pattern.finditer(line):
                    if match.group():
                        if _fold(match.group()) not in names:
                            return False
                        found = True
    return found


def _scan(mod, top, prefix, owner, names, root_allow):
    folder = _folder(top, prefix)
    private = mod.load_private(mod.private_path(), False)
    compiled = mod.COMPILED + private
    groups = [name for name, _ in compiled] + [mod.IDENTITY_GROUP]
    if prefix:
        entries = mod.load_allow(os.path.join(folder, mod.ALLOW_FILE), False, groups, bool(private))
    else:
        entries = mod.parse_allow(root_allow, mod.ALLOW_FILE, groups, bool(private))
    declared = mod.tree_declares(folder, None) or (not prefix and mod.declares(root_allow))
    # Discovery can predate this scan by several checker runs. Observe the
    # scanner's own enumeration inside the serial as_child call. A second
    # listing could differ again. Restore the cached module on every exit.
    listed = set()
    files = mod.files

    def inventory(repo):
        paths = files(repo)
        listed.update(os.path.join(prefix, path) for path in paths)
        return paths

    mod.files = inventory
    try:
        result = mod.scan(folder, entries, compiled, declared)
    finally:
        mod.files = files
    rows = []
    for hit in result["files"]:
        path = os.path.join(prefix, hit["path"])
        if owner(path) != prefix:
            continue
        if not prefix and hit["group"] == "sibling" and _names_only(mod, top, path, compiled, names):
            continue
        rows.append(("fail", "%s: %s, %s line(s)" % (path, hit["group"], hit["lines"]), None))
    return table.Found(bool(rows), rows, "clean in this scope"), listed


def checks(repo, env, execute, row):
    """Run the bundled scanner per scope. Unverified scopes earn no file coverage."""
    try:
        names, prefixes = manifest(repo.top, env)
    except Incomplete as exc:
        names, prefixes = set(), []
        missing = str(exc)
    else:
        missing = None

    def owner(path):
        return next((p for p in prefixes if path.startswith(p + "/")), "")

    completed = {}

    def call(mod, run):
        prefix = run.about if run.about != "." else ""
        try:
            allow = "" if prefix else _index(repo.top, env, mod.ALLOW_FILE) or ""
            result, completed[prefix] = _scan(mod, repo.top, prefix, owner, names, allow)
            return result
        except Incomplete as exc:
            raise table.Usage(str(exc)) from None
        except (OSError, mod.UsageError, mod.Failure) as exc:
            raise table.Usage("cannot verify this scope (%s)" % type(exc).__name__) from None

    for f in repo.files:
        if "hygiene" in f.read:
            f.read.remove("hygiene")
    checker = table.Checker("hygiene", "components", table.runs_hygiene, (0,), (1,), None, call)
    rows = []
    for prefix in [""] + prefixes:
        reads = [f for f in repo.files if not f.records and owner(f.rel) == prefix]
        command = ["consult", "check", "--components", repo.top]
        run = table.Run("hygiene", command, prefix or ".", [], script="hygiene")
        if not prefix and missing:
            rows.append(row(repo, run, "unknown", missing + ". Scanning without component scopes."))
        results, _ = execute(repo, checker, run, env)
        scanned = completed.pop(prefix, None)
        if scanned is not None:
            missing_count = 0
            for f in reads:
                if f.rel in scanned:
                    f.read.append("hygiene")
                else:
                    missing_count += 1
            if missing_count:
                results = [r for r in results if r["status"] != "ok"]
                results.append(row(repo, run, "unknown",
                                   "%d discovered file(s) missing from the hygiene scan. "
                                   "Check the working tree and run again." % missing_count))
        rows.extend(results)
    return rows
