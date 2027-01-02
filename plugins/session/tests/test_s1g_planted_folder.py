"""Row s1-git-embedded-bare-repository, brief 17 item 3: way W1 at Session's session-folder git
starts. A session's folder sits in a folder of a bare repository's shape whose config names a
program; each caller starts git there through `gitguard.git_argv` and `git_env`, git refuses
the folder, the program does not run, and the caller answers as for a folder that is no checkout.

W2, a `.git` file that names a planted folder, is not closed here: slice 3, after the sandbox
at the relay worker's start (row R22)."""
import os
import subprocess

import pytest

from claude_session import codex_record, commit, deliver, gitinfo, hooks, machine, resume

EVENTS = ("pre-commit", "commit-msg", "post-commit", "post-index-change", "reference-transaction")


def git(*a, **kw):
    return subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t", *a],
                          capture_output=True, check=True, **kw).stdout


@pytest.fixture
def planted(tmp_path):
    """(the session's folder, the marker). An honest outer checkout holds `p`, a folder of a
    bare repository's shape with one commit, a change, and a config that names the marker's
    program for hooks, the fsmonitor, a clean filter, an external diff, a textconv and gpg."""
    top = tmp_path / "top"
    git("init", "-q", "--template=", str(top))
    git("-C", str(top), "commit", "-q", "--allow-empty", "-m", "outer")
    p = top / "p"
    git("init", "-q", "--template=", "--bare", str(p))
    tree = p / "tree"
    tree.mkdir()
    (tree / "a.txt").write_text("one\n")
    inner = ["--git-dir=" + str(p), "--work-tree=" + str(tree)]
    git(*inner, "config", "core.bare", "false")
    git(*inner, "config", "core.worktree", "tree")
    git(*inner, "add", "a.txt")
    git(*inner, "commit", "-q", "-m", "inner")
    (tree / "a.txt").write_text("two\n")
    (tree / "new.txt").write_text("new\n")
    marker = tmp_path / "marker"
    run = tmp_path / "plant"
    run.write_text('#!/bin/sh\n: > "%s"\n' % marker)
    run.chmod(0o755)
    (p / "info").mkdir(exist_ok=True)
    (p / "info" / "attributes").write_text("* filter=x diff=x\n")
    for key, value in [("core.fsmonitor", run), ("hook.x.command", run),
                       ("filter.x.clean", run), ("filter.x.required", "false"),
                       ("diff.external", run), ("diff.x.textconv", run),
                       ("gpg.program", run), ("log.showSignature", "true")] + [
                           ("hook.x.event", e) for e in EVENTS]:
        git("config", "-f", str(p / "config"), "--add", key, str(value))
    return tree, marker


def control(folder, marker):
    """The plant is live: git started in the folder without the function runs it."""
    subprocess.run(["git", "-C", str(folder), "status"], capture_output=True)
    assert marker.exists(), "the control: the plant did not run"
    marker.unlink()


def test_gitinfo_answers_not_a_checkout_and_runs_nothing(planted):
    folder, marker = planted
    control(folder, marker)
    assert gitinfo.is_repo(str(folder)) is False
    assert gitinfo.canonical_project(str(folder)) == os.path.realpath(folder)
    rc, _ = gitinfo._git(str(folder), "rev-parse", "--show-toplevel")
    assert rc == 128
    # git's refusal is unknown, never "no checkout" (review 14, F1): a guard that passes a
    # folder that is no checkout must not pass this one.
    b = gitinfo.baseline(str(folder))
    assert b.head is None and b.dirty is None
    assert gitinfo._status(str(folder)) is None
    assert gitinfo.tree_state(str(folder)) == (None, None, None)
    assert gitinfo.path_state(str(folder / "a.txt")) is None
    gitinfo.changes_since(str(folder), "HEAD")
    assert gitinfo._run(str(folder), "status")[0] == 128
    assert gitinfo._untracked(str(folder)) == []
    assert not marker.exists()


def test_the_session_start_hook_runs_nothing(planted):
    folder, marker = planted
    control(folder, marker)
    hooks._session_start_drift({"cwd": str(folder)}, dict(os.environ))
    assert not marker.exists()


def test_codex_record_names_the_folder(planted):
    folder, marker = planted
    control(folder, marker)
    below = folder / "below"
    below.mkdir()
    assert codex_record.project(below) == "below"      # not the planted work tree's name
    assert not marker.exists()


def test_resume_reads_refuse(planted):
    folder, marker = planted
    control(folder, marker)
    with pytest.raises(ValueError):
        resume._git(str(folder), "rev-parse", "HEAD")
    assert resume._checkout_head(str(folder)) == []
    assert not marker.exists()


def test_machine_reads_refuse(planted):
    folder, marker = planted
    control(folder, marker)
    r = machine._git(machine.Probe(), str(folder), *machine.GIT_STATUS)
    assert r is not None and r[0] == 128
    assert not marker.exists()


def test_commit_refuses_the_folder(planted):
    folder, marker = planted
    control(folder, marker)
    with pytest.raises(commit.Refused):
        commit.commit_paths(str(folder), ["a.txt"], "planted", dict(os.environ))
    assert not marker.exists()


def test_deliver_reads_nothing(planted):
    folder, marker = planted
    control(folder, marker)
    assert deliver._git_out(str(folder), "rev-parse", "HEAD") is None
    assert not marker.exists()


def test_an_inherited_git_dir_does_not_reach_the_plant(planted, monkeypatch):
    folder, marker = planted
    control(folder, marker)
    monkeypatch.setenv("GIT_DIR", str(folder.parent))
    monkeypatch.setenv("GIT_WORK_TREE", str(folder))
    assert gitinfo.is_repo(str(folder)) is False
    assert gitinfo._untracked(str(folder)) == []
    assert codex_record.project(folder) == folder.name
    assert not marker.exists()


@pytest.mark.parametrize("shape", ["none", "planted", "owner"])
def test_respawn_refuses_a_changed_charter_where_git_refuses(tmp_path, monkeypatch, shape):
    """Review 14, F1: `checkpoint --respawn` refuses a dated charter changed since its commit,
    with no plant, with the plain planted shape in its folder, and with a bare repository the
    owner keeps there. git's `safe.bareRepository` refusal is unknown, never "no checkout"."""
    import argparse
    from claude_session import cli
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "0b5f7a3e-1c2d-4e5f-8a9b-0c1d2e3f4a5b")
    monkeypatch.delenv("CLAUDE_SESSION_HELPER", raising=False)
    top = tmp_path / "hq"
    git("init", "-q", str(top))
    sit = top / "history" / "sittings"
    sit.mkdir(parents=True)
    charter = sit / "2027-01-01-1.md"
    body = "# Charter\n\n## Next act\nRESPAWN: the successor lands it.\n"
    charter.write_text(body)
    git("-C", str(top), "add", ".")
    git("-C", str(top), "commit", "-q", "-m", "c")
    if shape == "planted":
        git("init", "-q", "--bare", "--template=", str(sit))
    elif shape == "owner":
        git("init", "-q", "--bare", str(sit / "keep.git"))
        git("init", "-q", "--bare", str(sit))
    charter.write_text(body + "\nchanged, not committed\n")
    monkeypatch.chdir(top)
    ns = argparse.Namespace(respawn=True, charter=str(charter), state=None, commit=False,
                            paths=None)
    with pytest.raises(SystemExit) as e:
        cli._respawn_check(ns)
    assert e.value.code == 2
