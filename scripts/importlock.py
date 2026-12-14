"""What scripts/import and scripts/check-affected share: git, components.tsv, depends.tsv and
import.lock, and whether a lock row is sound: its commit and tree agree, and HEAD's history
holds that commit's import at its prefix, by git subtree add and pull (lock_fault)."""

import os
import subprocess
from functools import lru_cache
from pathlib import Path

LOCK_HEADER = "# name\tprefix\tcommit\ttree\n"
# hq R18, R25: the repository and object override variables, never in the environment of a git
# call of this module (git and _trees_at), which would point it at another repository
OVERRIDES = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
             "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_REPLACE_REF_BASE", "GIT_SHALLOW_FILE",
             "GIT_COMMON_DIR", "GIT_NAMESPACE")


# hq R29: the attribute source and every GIT_CONFIG* variable go too, then no system and no
# global config file is read
DROPPED = ("GIT_ATTR_SOURCE", "GIT_CONFIG")
CONFIG_SET = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}


def git_env():
    """hq R18, R25, R29: this process's environment without the override, attribute-source
    and config variables, with no system and no global config."""
    env = {k: v for k, v in os.environ.items()
           if k not in OVERRIDES and k not in DROPPED and not k.startswith("GIT_CONFIG_")}
    env.update(CONFIG_SET)
    return env


def git(cwd, *args, check=True):
    """Run git in cwd; return (code, stdout stripped). Raise on a failure when check is set."""
    out = subprocess.run(["git", *args], cwd=str(cwd), env=git_env(), stdout=subprocess.PIPE,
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


def _trees_at(root, revs, folder):
    """The tree id of folder at each of revs, None where it is absent, in one git call."""
    # hq R19: replacement off by the option, as every git call of the root's gate scripts; hq
    # R25: no override variable
    out = subprocess.run(["git", "--no-replace-objects", "cat-file",
                          "--batch-check=%(objectname) %(objecttype)"], env=git_env(),
                         cwd=str(root), input="".join("%s:%s\n" % (r, folder) for r in revs),
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
    result = []
    for line in out.stdout.splitlines():
        parts = line.split()
        result.append(parts[0] if len(parts) == 2 and parts[1] == "tree" else None)
    return result


def added_at(root, head, folder, adds):
    """The commit whose add brought head's tree at folder, else (None, why).

    Walk head's first-parent line back to the commit where folder appeared. Where that is a
    merge whose second parent holds the same tree at folder, the tree came from that side:
    walk its first-parent line in turn. Where it is a merge among adds (its message names folder
    as `git-subtree-dir`) whose tree at folder is its second parent's whole tree, that second
    parent is the commit added. Anything else, as an add on a branch joined with -s ours, which
    folder never came through, or folder written back by hand, has no add."""
    rev = head
    while True:
        chain = [line.split() for line in
                 git(root, "rev-list", "--first-parent", "--parents", rev)[1].splitlines()]
        trees = _trees_at(root, [ids[0] for ids in chain], folder)
        if trees[0] is None:
            return None, "%s is absent at %s" % (folder, rev[:12])
        i = 0
        while i + 1 < len(chain) and trees[i + 1] is not None:
            i += 1
        ids, here = chain[i], trees[i]
        if len(ids) < 3:
            return None, "%s appeared at %s, no merge" % (folder, ids[0][:12])
        if tree_at(root, ids[2], folder) == here:
            rev = ids[2]
            continue
        if ids[0] in adds and commit_tree(root, ids[2]) == here:
            return ids[2], None
        return None, "%s appeared at %s, no git subtree add" % (folder, ids[0][:12])


def import_fault(root, prefix, commit):
    """Why HEAD's history does not hold the import of commit at prefix, or None where it does.

    It holds it where the add that brought HEAD's tree at prefix (added_at: a merge whose
    message names prefix as `git-subtree-dir`, prefix absent at its first parent and holding its
    second parent's whole tree, on the line the prefix came down to HEAD, never one joined with
    -s ours) added a commit, and commit is that second parent, or descends from it and is the second
    parent of a merge that changed the tree at prefix, as git subtree pull writes it. That
    merge's tree at prefix is what a real merge of commit into its first parent gives
    (merged_tree): the locked tree, or the three-way result over the prefix's own edits. A
    hand-made commit and an `-s ours` merge do not pass."""
    head = git(root, "rev-parse", "HEAD")[1]
    by_second, by_dir = _merges(str(root), head)
    folder = prefix.rstrip("/")
    adds = {merge for merge, _first, _second in by_dir.get(folder, [])}
    added, why = added_at(root, head, folder, adds)
    if added is None:
        return why
    if commit == added:
        return None
    if not is_ancestor(root, added, commit):
        return "%s does not descend from the commit added at %s" % (commit[:12], folder)
    for merge, first in by_second.get(commit, []):
        here, before = tree_at(root, merge, folder), tree_at(root, first, folder)
        if here != before and here == merged_tree(root, first, commit, before):
            return None
    return "no merge brought %s into %s" % (commit[:12], folder)


def merged_tree(root, first, commit, before):
    """The tree a real merge of commit into first gives at the prefix, where first's tree there
    is before: three-way, from the tree of their merge base, as git subtree pull merges. None
    where it would conflict or the inputs are missing."""
    locked = commit_tree(root, commit)
    code, last = git(root, "merge-base", first, commit, check=False)
    base = commit_tree(root, last) if code == 0 and last else None
    if locked is None or before is None or base is None:
        return None
    if before == base:
        return locked
    code, out = git(root, "merge-tree", "--write-tree", "--merge-base=" + base, before, locked,
                    check=False)
    return out.splitlines()[0] if code == 0 and out else None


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
