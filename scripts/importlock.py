"""What scripts/import and scripts/check-affected share: git, components.tsv, depends.tsv and
import.lock, and whether a lock row is sound: its commit and tree agree, and HEAD's history
holds that commit's import at its prefix, by git subtree add and pull (lock_fault)."""

import subprocess
from functools import lru_cache
from pathlib import Path

LOCK_HEADER = "# name\tprefix\tcommit\ttree\n"


def git(cwd, *args, check=True):
    """Run git in cwd; return (code, stdout stripped). Raise on a failure when check is set."""
    out = subprocess.run(["git", *args], cwd=str(cwd), stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True)
    if check and out.returncode != 0:
        raise RuntimeError("git %s: %s" % (" ".join(args), out.stderr.strip()))
    return out.returncode, out.stdout.strip()


def top(cwd="."):
    """The working tree's top, for the folder cwd."""
    return Path(git(cwd, "rev-parse", "--show-toplevel")[1])


def main_checkout(cwd="."):
    """The main working tree's top, also from a linked worktree (the parent of the common git dir)."""
    common = Path(git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")[1])
    return common.parent


def rows(path):
    """The rows of a tab-separated file, skipping blank lines and lines starting with '#'."""
    result = []
    if not path.exists():
        return result
    for line in path.read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        result.append(line.split("\t"))
    return result


def components(root):
    """components.tsv as a list of (name, prefix, source folder name)."""
    result = []
    for row in rows(root / "components.tsv"):
        if len(row) != 3:
            raise ValueError("components.tsv: a row needs three fields: %r" % "\t".join(row))
        result.append(tuple(row))
    for name, prefix, _ in result:
        for other, oprefix, _ in result:
            if other != name and (oprefix.rstrip("/") + "/").startswith(prefix.rstrip("/") + "/"):
                raise ValueError("components.tsv: nested prefixes: %s (%s) holds %s (%s)"
                                 % (prefix, name, oprefix, other))
    return result


def read_depends(root, comps=None):
    """depends.tsv as {name: (the names it depends on, ...)} in components.tsv order.

    A row is a name, then the names it depends on, comma separated (none for a component that
    depends on nothing). Raise ValueError where the table is missing, a component has no row, a
    name has two rows, a name is not a component of components.tsv, or the rows make a cycle."""
    comps = components(root) if comps is None else comps
    names = [c[0] for c in comps]
    path = root / "depends.tsv"
    if not path.exists():
        raise ValueError("depends.tsv is missing")
    table = {}
    for row in rows(path):
        if len(row) > 2:
            raise ValueError("depends.tsv: a row has a name and one list: %r" % "\t".join(row))
        name = row[0].strip()
        deps = tuple(d.strip() for d in (row[1] if len(row) == 2 else "").split(",") if d.strip())
        if name in table:
            raise ValueError("depends.tsv: %s has a row twice" % name)
        for n in (name,) + deps:
            if n not in names:
                raise ValueError("depends.tsv: %s is not a component of components.tsv" % n)
        table[name] = deps
    missing = [n for n in names if n not in table]
    if missing:
        raise ValueError("depends.tsv: no row for %s" % ", ".join(missing))
    state = {}

    def visit(name, path):
        if state.get(name) == "done":
            return
        if state.get(name) == "open":
            raise ValueError("depends.tsv: a cycle: %s" % " -> ".join(path + [name]))
        state[name] = "open"
        for dep in table[name]:
            visit(dep, path + [name])
        state[name] = "done"

    for name in names:
        visit(name, [])
    return {n: table[n] for n in names}


def read_lock(root):
    """import.lock as {name: (prefix, commit, tree)}."""
    lock = {}
    for row in rows(root / "import.lock"):
        if len(row) == 4:
            lock[row[0]] = (row[1], row[2], row[3])
    return lock


def write_lock(root, lock, order):
    """Write import.lock: the rows in components.tsv order, then any others by name."""
    names = [n for n in order if n in lock] + sorted(n for n in lock if n not in order)
    text = LOCK_HEADER + "".join("%s\t%s\t%s\t%s\n" % ((n,) + lock[n]) for n in names)
    (root / "import.lock").write_text(text)


def tree_at(root, rev, prefix):
    """The tree id of prefix at rev, or None where it is absent."""
    code, out = git(root, "rev-parse", "--verify", "-q", "%s:%s" % (rev, prefix), check=False)
    return out if code == 0 and out else None


def is_ancestor(root, commit, rev="HEAD"):
    """Whether commit exists here and is an ancestor of rev."""
    code, _ = git(root, "cat-file", "-e", commit + "^{commit}", check=False)
    if code != 0:
        return False
    code, _ = git(root, "merge-base", "--is-ancestor", commit, rev, check=False)
    return code == 0


def commit_tree(root, commit):
    """The tree of commit here, or None where the commit is absent."""
    code, out = git(root, "rev-parse", "--verify", "-q", commit + "^{tree}", check=False)
    return out if code == 0 and out else None


@lru_cache(maxsize=None)
def _merges(root, head):
    """The merges reachable from head: ({second parent: [(merge, first parent)]},
    {subtree dir: [(merge, first parent, second parent)]}) for those whose message names a
    `git-subtree-dir:`, as git subtree add writes it."""
    by_second = {}
    for line in git(root, "rev-list", "--merges", "--parents", head)[1].splitlines():
        ids = line.split()
        by_second.setdefault(ids[2], []).append((ids[0], ids[1]))
    by_dir = {}
    out = git(root, "log", "--merges", "-F", "--grep=git-subtree-dir:", "--format=%H %P%n%B%x00",
              head)[1]
    for entry in out.split("\0"):
        lines = entry.strip().splitlines()
        if not lines:
            continue
        ids = lines[0].split()
        for line in lines[1:]:
            if line.startswith("git-subtree-dir:"):
                folder = line.split(":", 1)[1].strip().rstrip("/")
                by_dir.setdefault(folder, []).append((ids[0], ids[1], ids[2]))
    return by_second, by_dir


def import_fault(root, prefix, commit):
    """Why HEAD's history does not hold the import of commit at prefix, or None where it does.

    It holds it where a merge reachable from HEAD added prefix from a commit (its message names
    prefix as `git-subtree-dir`, prefix is absent at its first parent and holds its second
    parent's tree), and commit is that second parent, or descends from it and is the second
    parent of a merge that changed the tree at prefix, as git subtree pull writes it. That
    merge's tree at prefix is the locked tree, unless prefix carried edits of its own at the
    merge's first parent (its tree there is not the tree of the commit imported before), where
    the merge is a three-way result. A hand-made commit and an `-s ours` merge do not pass."""
    head = git(root, "rev-parse", "HEAD")[1]
    by_second, by_dir = _merges(str(root), head)
    folder = prefix.rstrip("/")
    added = [second for merge, first, second in by_dir.get(folder, [])
             if tree_at(root, first, folder) is None
             and tree_at(root, merge, folder) == commit_tree(root, second)]
    if not added:
        return "no git subtree add of %s in HEAD's history" % folder
    if commit in added:
        return None
    if not any(is_ancestor(root, a, commit) for a in added):
        return "%s does not descend from the commit added at %s" % (commit[:12], folder)
    locked = commit_tree(root, commit)
    for merge, first in by_second.get(commit, []):
        here, before = tree_at(root, merge, folder), tree_at(root, first, folder)
        if here == before:
            continue
        if here == locked:
            return None
        code, last = git(root, "merge-base", first, commit, check=False)
        if code == 0 and last and before != commit_tree(root, last):
            return None
    return "no merge brought %s into %s" % (commit[:12], folder)


def lock_fault(root, prefix, row):
    """Why a lock row cannot vouch for prefix, or None where it can: the row exists, names the
    prefix, its commit is an ancestor of HEAD, its tree is that commit's tree, and HEAD's
    history holds that commit's import at the prefix (import_fault)."""
    if row is None:
        return "no row in import.lock"
    lprefix, commit, tree = row
    if lprefix != prefix:
        return "import.lock has prefix %s, components.tsv %s" % (lprefix, prefix)
    if not is_ancestor(root, commit):
        return "%s is not an ancestor of HEAD" % commit[:12]
    if commit_tree(root, commit) != tree:
        return "the locked tree %s is not the tree of %s" % (tree[:12], commit[:12])
    return import_fault(root, prefix, commit)
