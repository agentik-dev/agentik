"""What scripts/import and scripts/check-affected share: git, components.tsv and import.lock."""

import subprocess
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
    return result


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
