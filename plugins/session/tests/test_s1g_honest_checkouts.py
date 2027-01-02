"""Row s1-git-embedded-bare-repository, brief 17 item 4: D1's settings change no answer for an
honest checkout. Each case is green before the callers take `gitguard.git_argv` and after."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from claude_session import commit, gitinfo


def git(d, *a, **kw):
    return subprocess.run(["git", "-C", str(d), "-c", "user.name=T",
                           "-c", "user.email=t", *a],
                          capture_output=True, text=True, check=True, **kw).stdout.strip()


def checkout(d, *init):
    git(d.parent, "init", "-q", *init, str(d))
    (d / "a.txt").write_text("one\n")
    git(d, "add", "a.txt")
    git(d, "commit", "-q", "-m", "init")
    return d


def answers(folder):
    """What the session-folder reads answer for `folder`."""
    rc, head = gitinfo._git(str(folder), "rev-parse", "HEAD")
    return {"is_repo": gitinfo.is_repo(str(folder)),
            "project": gitinfo.canonical_project(str(folder)),
            "head": head.strip() if rc == 0 else None}


def test_main_checkout(tmp_path):
    top = checkout(tmp_path / "main")
    assert answers(top) == {"is_repo": True, "project": str(top.resolve()),
                            "head": git(top, "rev-parse", "HEAD")}


def test_a_linked_worktree(tmp_path):
    top = checkout(tmp_path / "main")
    linked = tmp_path / "linked"
    git(top, "worktree", "add", "-q", "--detach", str(linked))
    assert answers(linked) == {"is_repo": True, "project": str(linked.resolve()),
                               "head": git(top, "rev-parse", "HEAD")}


def test_a_submodule(tmp_path):
    other = checkout(tmp_path / "other")
    top = checkout(tmp_path / "main")
    git(top, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(other), "sub")
    sub = top / "sub"
    assert answers(sub) == {"is_repo": True, "project": str(sub.resolve()),
                            "head": git(other, "rev-parse", "HEAD")}


def test_a_folder_below_the_top(tmp_path):
    top = checkout(tmp_path / "main")
    below = top / "x" / "y"
    below.mkdir(parents=True)
    assert answers(below) == {"is_repo": True, "project": str(top.resolve()),
                              "head": git(top, "rev-parse", "HEAD")}


def test_separate_git_metadata(tmp_path):
    top = checkout(tmp_path / "main", "--separate-git-dir=" + str(tmp_path / "meta"))
    assert (top / ".git").is_file()
    assert answers(top) == {"is_repo": True, "project": str(top.resolve()),
                            "head": git(top, "rev-parse", "HEAD")}


def test_a_path_reached_by_a_link(tmp_path):
    top = checkout(tmp_path / "main")
    link = tmp_path / "link"
    link.symlink_to(top)
    assert answers(link) == {"is_repo": True, "project": str(top.resolve()),
                             "head": git(top, "rev-parse", "HEAD")}


def test_a_call_from_inside_a_git_hook(tmp_path):
    """A pre-commit hook has GIT_DIR and GIT_INDEX_FILE set; the reads answer as outside it."""
    top = checkout(tmp_path / "main")
    out = tmp_path / "inside.json"
    hook = top / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    lib = str(Path(gitinfo.__file__).resolve().parents[1])
    hook.write_text(
        "#!%s\nimport json, os, sys\nsys.path[:0] = %r\n"
        "from claude_session import gitinfo\n"
        "rc, head = gitinfo._git(%r, 'rev-parse', 'HEAD')\n"
        "json.dump({'env': [k for k in ('GIT_DIR', 'GIT_INDEX_FILE') if os.environ.get(k)],"
        " 'is_repo': gitinfo.is_repo(%r), 'project': gitinfo.canonical_project(%r),"
        " 'head': head.strip() if rc == 0 else None}, open(%r, 'w'))\n"
        % (sys.executable, [lib, os.path.join(lib, "_vendor")], str(top), str(top), str(top),
           str(out)))
    hook.chmod(0o755)
    before = answers(top)
    (top / "a.txt").write_text("two\n")
    git(top, "--git-dir=" + str(top / ".git"), "--work-tree=" + str(top), "commit", "-q", "-a",
        "-m", "second")
    inside = json.loads(out.read_text())
    assert inside.pop("env") == ["GIT_DIR", "GIT_INDEX_FILE"]
    assert inside == before


def test_commits_private_index_keeps_the_owner_hooks_and_signing(tmp_path, monkeypatch):
    """`commit_paths` stages through its witness index; the commit runs the owner's own hook
    and signs with the owner's program, since D1's read settings are not for that commit."""
    top = checkout(tmp_path / "main")
    ran = tmp_path / "hook-ran"
    hook = top / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text('#!/bin/sh\n: > "%s"\n' % ran)
    hook.chmod(0o755)
    gpg = tmp_path / "gpg"
    gpg.write_text("#!/bin/sh\ncat > /dev/null\necho '[GNUPG:] SIG_CREATED D 1 8 00 0 X' >&2\n"
                   "printf -- '-----BEGIN PGP SIGNATURE-----\\n\\nfixture\\n"
                   "-----END PGP SIGNATURE-----\\n'\n")
    gpg.chmod(0o755)
    git(top, "config", "gpg.program", str(gpg))
    git(top, "config", "commit.gpgSign", "true")
    git(top, "config", "user.name", "T")
    git(top, "config", "user.email", "t")
    (top / "a.txt").write_text("two\n")
    (top / "b.txt").write_text("bee\n")
    monkeypatch.chdir(top)
    got = []
    assert commit.commit_paths(str(top), ["a.txt"], "by the owner", dict(os.environ), got) == 0
    assert ran.exists()
    body = git(top, "cat-file", "commit", "HEAD")
    assert "gpgsig -----BEGIN PGP SIGNATURE-----" in body
    assert git(top, "log", "-1", "--format=%s") == "by the owner"
    assert git(top, "status", "--porcelain") == "?? b.txt"
    assert got == [git(top, "rev-parse", "HEAD")]


@pytest.mark.parametrize("linked", [False, True])
def test_unattended_gets_its_worktree_from_a_bare_repository(tmp_path, linked):
    """Review 14, F4 (build 23 item 3): at f2b2d7a09 a run in a bare repository the owner works
    in, or in a linked worktree of one, got its worktree; D4: the call names the repository."""
    from claude_session import unattended
    seed = tmp_path / "seed"
    checkout(seed)
    bare = tmp_path / "own.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    git(bare, "fetch", "-q", str(seed), "HEAD:refs/heads/main")
    git(bare, "symbolic-ref", "HEAD", "refs/heads/main")
    repo = bare
    if linked:
        repo = tmp_path / "own-wt"
        git(bare, "worktree", "add", "-q", "-b", "side", str(repo), "main")
    wt, head = unattended.stage(repo, "r1", "main")
    assert wt == repo / ".claude" / "worktrees" / "r1" and head, head
    sha = git(bare, "rev-parse", "main").strip()
    got, why = unattended.sha_lines(repo, sha, [], {})
    assert why is None and got == []
    assert "unattended-sha-" not in git(bare, "worktree", "list")
