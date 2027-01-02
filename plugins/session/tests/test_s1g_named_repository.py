"""Row s1-git-embedded-bare-repository, fix brief of build 23: where an unattended run names
its repository with `--git-dir` (design D4). It names only a bare repository git itself would
enter by the folder, and that nothing encloses (`gitguard.standalone_bare`). A repository's
shape planted at a checkout's top, at a linked worktree's top, or below a checkout's top, is
never named: each carries a `post-checkout` that writes a marker, and no marker is written by
`stage`, by `sha_lines` or by the removal of its temporary tree."""
import os
import subprocess

import pytest

from claude_session import gitinfo, unattended


def git(d, *a):
    return subprocess.run(["git", "-C", str(d), "-c", "user.name=T", "-c", "user.email=t", *a],
                          capture_output=True, text=True, check=True).stdout.strip()


def checkout(d):
    git(d.parent, "init", "-q", "-b", "main", str(d))
    (d / "a.txt").write_text("one\n")
    git(d, "add", "a.txt")
    git(d, "commit", "-q", "-m", "init")
    return d


def hook(gitdir, marker):
    """A `post-checkout` that writes `marker` and nothing else."""
    h = gitdir / "hooks" / "post-checkout"
    h.parent.mkdir(exist_ok=True)
    h.write_text(f"#!/bin/sh\necho ran >> '{marker}'\n")
    h.chmod(0o755)


def plant(source, into, marker):
    """A bare clone of `source`, its hook set, moved into `into`: a repository's shape there."""
    p = into.parent / (into.name + "-plant.git")
    subprocess.run(["git", "clone", "-q", "--bare", str(source), str(p)], check=True)
    hook(p, marker)
    into.mkdir(exist_ok=True)
    for n in ("HEAD", "objects", "refs", "packed-refs", "config", "hooks"):
        if (p / n).exists():
            os.rename(p / n, into / n)


@pytest.fixture
def starts(monkeypatch):
    """Every git argv unattended starts, in order."""
    seen, real = [], gitinfo.run_git

    def spy(argv, *a, **kw):
        seen.append(list(argv))
        return real(argv, *a, **kw)
    monkeypatch.setattr(gitinfo, "run_git", spy)
    return seen


def named(seen):
    return [a for a in seen if any(str(x).startswith("--git-dir") for x in a)]


def planted_repo(tmp_path, where, marker):
    """The run's repository for `where`, a plant of the checkout's own commit in it."""
    top = checkout(tmp_path / "top")
    if where == "top":
        plant(top, top, marker)
        return top
    if where == "linked":
        lw = tmp_path / "lw"
        git(top, "worktree", "add", "-q", "-b", "side", str(lw), "main")
        plant(top, lw, marker)
        return lw
    sub = top / "sub"
    plant(top, sub, marker)
    return sub


@pytest.mark.parametrize("where", ["top", "linked", "below"])
def test_stage_names_no_plant(tmp_path, starts, where):
    marker = tmp_path / "marker"
    repo = planted_repo(tmp_path, where, marker)
    wt, head = unattended.stage(repo, "r1", "main")
    assert not marker.exists()
    assert named(starts) == []
    if where == "below":            # git refuses the planted folder: no worktree
        assert wt is None
    else:                           # the checkout's own repository gives its worktree
        assert wt == repo / ".claude" / "worktrees" / "r1" and head


@pytest.mark.parametrize("where", ["top", "linked", "below"])
def test_sha_lines_and_its_removal_name_no_plant(tmp_path, starts, where):
    marker = tmp_path / "marker"
    repo = planted_repo(tmp_path, where, marker)
    sha = git(tmp_path / "top", "rev-parse", "main")
    got, why = unattended.sha_lines(repo, sha, [], {})
    assert not marker.exists()
    assert named(starts) == []
    removal = [a for a in starts if "remove" in a]
    assert removal and named(removal) == []
    if where == "below":
        assert got is None and why
    else:
        assert why is None and got == []


@pytest.mark.parametrize("linked", [False, True])
def test_the_owner_bare_repository_keeps_its_hook(tmp_path, starts, linked):
    """The owner's own bare repository, and a linked worktree of it: the worktree and the
    owner's `post-checkout`, for `stage` and for `sha_lines`; the bare one named by `--git-dir`."""
    marker = tmp_path / "marker"
    seed = checkout(tmp_path / "seed")
    bare = tmp_path / "own.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    git(bare, "fetch", "-q", str(seed), "HEAD:refs/heads/main")
    git(bare, "symbolic-ref", "HEAD", "refs/heads/main")
    hook(bare, marker)
    repo = bare
    if linked:
        repo = tmp_path / "own-wt"
        git(bare, "worktree", "add", "-q", "-b", "side", str(repo), "main")
        marker.unlink()
    wt, head = unattended.stage(repo, "r1", "main")
    assert wt == repo / ".claude" / "worktrees" / "r1" and head
    assert marker.exists()
    marker.unlink()
    got, why = unattended.sha_lines(repo, git(bare, "rev-parse", "main"), [], {})
    assert why is None and got == []
    assert marker.exists()
    assert "unattended-sha-" not in git(bare, "worktree", "list")
    adds = [a for a in starts if "worktree" in a and ("add" in a or "remove" in a)]
    assert len(adds) == 3
    assert (named(adds) == adds) if not linked else (named(adds) == [])
