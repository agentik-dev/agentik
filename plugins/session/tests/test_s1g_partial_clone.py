"""Row s1-git-embedded-bare-repository, fix brief of build 20 item 3: an honest partial clone.
A local `file://` clone with `--filter=blob:none` holds the blobs of its checkout alone. The
owner's calls (the commit, `worktree add`) may fetch a missing blob, as before the row; the
reads take `GIT_NO_LAZY_FETCH=1` and ask no remote. Green at the base and after."""
import os
import subprocess

import pytest

from claude_session import codex_record, commit, deliver, gitinfo, hooks, machine, resume, unattended

ENV = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}


def git(d, *a):
    return subprocess.run(["git", "-C", str(d), "-c", "user.name=T", "-c", "user.email=t", *a],
                          capture_output=True, text=True, check=True, timeout=30).stdout.strip()


def missing(d):
    """The objects the clone knows of and does not hold."""
    out = git(d, "rev-list", "--objects", "--all", "--missing=print")
    return sum(1 for line in out.splitlines() if line.startswith("?"))


@pytest.fixture
def clone(tmp_path, monkeypatch):
    """(the clone, the far commit whose blob the clone lacks)."""
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("GIT_NO_LAZY_FETCH", raising=False)
    origin = tmp_path / "origin"
    git(tmp_path, "init", "-q", "-b", "main", str(origin))
    git(origin, "config", "uploadpack.allowFilter", "true")
    git(origin, "config", "uploadpack.allowAnySHA1InWant", "true")
    (origin / "a.txt").write_text("one\n")
    git(origin, "add", "a.txt")
    git(origin, "commit", "-q", "-m", "one")
    git(origin, "checkout", "-q", "-b", "far")
    (origin / "far.txt").write_text("far\n")
    git(origin, "add", "far.txt")
    git(origin, "commit", "-q", "-m", "far")
    far = git(origin, "rev-parse", "HEAD")
    git(origin, "checkout", "-q", "main")
    c = tmp_path / "clone"
    git(tmp_path, "clone", "-q", "--filter=blob:none", "--no-local",
        "file://" + str(origin), str(c))
    git(c, "config", "user.name", "T")
    git(c, "config", "user.email", "t")
    assert missing(c) >= 1, "the clone holds every blob: no partial clone"
    return c, far


def test_worktree_add_fetches_a_commit_whose_blobs_are_not_there(clone, tmp_path):
    c, far = clone
    tree = tmp_path / "far-tree"
    r = unattended._git(c, "worktree", "add", "--detach", str(tree), far)
    assert r.returncode == 0, r.stderr
    assert (tree / "far.txt").read_text() == "far\n"


def test_the_owner_commit_in_the_clone(clone, monkeypatch):
    c, _ = clone
    (c / "a.txt").write_text("two\n")
    (c / "b.txt").write_text("bee\n")
    monkeypatch.chdir(c)
    got = []
    assert commit.commit_paths(str(c), ["a.txt"], "in the clone", dict(os.environ), got) == 0
    assert git(c, "log", "-1", "--format=%s") == "in the clone"
    assert git(c, "status", "--porcelain") == "?? b.txt"


def test_each_read_on_the_clones_own_checkout(clone, monkeypatch):
    c, _ = clone
    f = str(c)
    head = git(c, "rev-parse", "HEAD")
    (c / "new.txt").write_text("new\n")
    assert gitinfo.is_repo(f) is True
    assert gitinfo.canonical_project(f) == os.path.realpath(f)
    rc, out = gitinfo._git(f, "rev-parse", "HEAD")
    assert (rc, out.strip()) == (0, head)
    assert gitinfo._untracked(f) == ["new.txt"]
    b = gitinfo.baseline(f)
    assert (b.is_repo, b.head) == (True, head)
    gitinfo.changes_since(f, head)
    hooks._session_start_drift({"cwd": f}, dict(os.environ))
    assert codex_record.project(c) == "clone"
    assert resume._git(f, "rev-parse", "HEAD").strip() == head
    assert resume._checkout_head(f) != []
    r = machine._git(machine.Probe(), f, *machine.GIT_STATUS)
    assert r is not None and r[0] == 0
    assert (deliver._git_out(f, "rev-parse", "HEAD") or "").strip() == head
    assert unattended._git(c, "rev-parse", "HEAD").stdout.strip() == head
    assert commit._top(f) == os.path.realpath(f)
