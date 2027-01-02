"""Row s1-git-embedded-bare-repository, fix brief of build 20 item 2: a git older than 2.44
refuses `--no-lazy-fetch`, and each caller would then read an honest checkout as none. A `git`
first on the path answers 129, as git 2.38 does, to a global option newer than 2.38 and hands
the rest to the real git; every session-folder caller answers for an honest checkout as it does
with the real git."""
import os
import shutil
import subprocess

import pytest

from claude_session import codex_record, commit, deliver, gitinfo, hooks, machine, resume, unattended

# Global options newer than git 2.38: `--attr-source` (2.40), `--no-lazy-fetch` (2.44),
# `--no-advice` (2.46).
NEWER = ("--no-lazy-fetch", "--no-advice", "--attr-source", "--attr-source=*")
SHIM = """#!/bin/sh
# git 2.38's answer to a global option it does not know: usage, exit 129.
skip=0
for a in "$@"; do
  if [ "$skip" = 1 ]; then skip=0; continue; fi
  case "$a" in
    -C|-c) skip=1 ;;
    %s) echo "unknown option: $a" >&2; echo "usage: git [-v | --version] ..." >&2; exit 129 ;;
    -*) ;;
    *) break ;;
  esac
done
exec %s "$@"
"""


def git(d, *a):
    return subprocess.run(["git", "-C", str(d), "-c", "user.name=T", "-c", "user.email=t", *a],
                          capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def older(tmp_path):
    """A function that puts the git 2.38 stand-in first on the path."""
    real = shutil.which("git")
    bin_ = tmp_path / "old-bin"
    bin_.mkdir()
    shim = bin_ / "git"
    shim.write_text(SHIM % ("|".join(NEWER), real))
    shim.chmod(0o755)

    def put(monkeypatch):
        monkeypatch.setenv("PATH", str(bin_) + os.pathsep + os.environ["PATH"])
    return put, shim


@pytest.fixture
def top(tmp_path):
    d = tmp_path / "main"
    git(tmp_path, "init", "-q", str(d))
    (d / "a.txt").write_text("one\n")
    git(d, "add", "a.txt")
    git(d, "commit", "-q", "-m", "init")
    (d / "new.txt").write_text("new\n")
    return d


def hook_answer(folder, monkeypatch):
    """The session-start hook's answer, and each of its git starts' exit and output."""
    seen, run = [], subprocess.run

    def spy(argv, *a, **kw):
        p = run(argv, *a, **kw)
        if argv and os.path.basename(str(argv[0])) == "git":
            seen.append((p.returncode, p.stdout))
        return p
    monkeypatch.setattr(hooks.subprocess, "run", spy)
    out = hooks._session_start_drift({"cwd": str(folder)}, dict(os.environ))
    monkeypatch.setattr(hooks.subprocess, "run", run)
    return out, seen


def answers(folder, monkeypatch):
    f = str(folder)
    b = gitinfo.baseline(f)
    r = machine._git(machine.Probe(), f, *machine.GIT_STATUS)
    u = unattended._git(f, "rev-parse", "HEAD")
    return {
        "is_repo": gitinfo.is_repo(f),
        "project": gitinfo.canonical_project(f),
        "head": gitinfo._git(f, "rev-parse", "HEAD"),
        "untracked": gitinfo._untracked(f),
        "baseline": (b.is_repo, b.head),
        "hook": hook_answer(folder, monkeypatch),
        "codex_record": codex_record.project(folder),
        "resume": resume._git(f, "rev-parse", "HEAD"),
        "resume_head": resume._checkout_head(f),
        "machine": None if r is None else r[0],
        "deliver": deliver._git_out(f, "rev-parse", "HEAD"),
        "unattended": (u.returncode, u.stdout),
        "commit_top": commit._top(f),
    }


def test_the_stand_in_refuses_a_newer_global_option(older, top):
    _, shim = older
    p = subprocess.run([str(shim), "-C", str(top), "--no-lazy-fetch", "status"],
                       capture_output=True, text=True)
    assert p.returncode == 129 and "unknown option: --no-lazy-fetch" in p.stderr
    p = subprocess.run([str(shim), "-C", str(top), "-c", "core.fsmonitor=false", "status"],
                       capture_output=True, text=True)
    assert p.returncode == 0


def test_every_caller_answers_an_honest_checkout_as_with_the_real_git(older, top, monkeypatch):
    put, _ = older
    real = answers(top, monkeypatch)
    assert real["is_repo"] is True and real["head"][0] == 0
    put(monkeypatch)
    assert shutil.which("git") == str(older[1])
    assert answers(top, monkeypatch) == real


def test_the_owner_commit_writes_with_the_older_git(older, top, monkeypatch):
    put, _ = older
    put(monkeypatch)
    git(top, "config", "user.name", "T")
    git(top, "config", "user.email", "t")
    (top / "a.txt").write_text("two\n")
    monkeypatch.chdir(top)
    got = []
    assert commit.commit_paths(str(top), ["a.txt"], "older git", dict(os.environ), got) == 0
    assert git(top, "log", "-1", "--format=%s") == "older git"


def test_the_environments_of_their_own_hold_no_lazy_fetch(top, monkeypatch):
    """The callers with an environment of their own end with GIT_NO_LAZY_FETCH=1 too."""
    envs = []

    class Probe(machine.Probe):
        def run(self, argv, env=None, **kw):
            envs.append(env)
            return super().run(argv, env=env, **kw)
    machine._git(Probe(), str(top), *machine.GIT_STATUS)
    assert envs[0]["GIT_NO_LAZY_FETCH"] == "1"
    assert resume._offline_env()["GIT_NO_LAZY_FETCH"] == "1"
    seen, run = [], subprocess.run

    def spy(argv, *a, **kw):
        seen.append(kw.get("env"))
        return run(argv, *a, **kw)
    monkeypatch.setattr(hooks.subprocess, "run", spy)
    hooks._session_start_drift({"cwd": str(top)}, dict(os.environ))
    monkeypatch.setattr(hooks.subprocess, "run", run)
    assert seen and all(e["GIT_NO_LAZY_FETCH"] == "1" for e in seen)
