"""Row s3-commit-job-survives-exit: a `commit` whose check is a gate job runs as one job, the
way `gate land` runs its own. R1: the caller's process group killed mid-job; the job finishes,
the commit made and its result written. R2: `gate status` lists the job, its id, exit and log,
and `gate wait <id>` returns its line. R3: the job itself killed reads the signal, never exit
0. Every repo, home and state root is the test's own; the `make` is a stub that sleeps."""
import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import time
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from claude_session import cli, gate, resolver

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "plugin" / "lib"
MAIN = "import runpy; runpy.run_module('claude_session', run_name='__main__', alter_sys=True)"


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            rc = cli.main(list(argv))
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else 1
    return rc, out.getvalue(), err.getvalue()


def git(cwd, *args):
    p = subprocess.run(["git", *args], cwd=cwd, text=True, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE)
    assert p.returncode == 0, (args, p.stderr)
    return p.stdout.strip()


def until(cond, secs=30):
    end = time.monotonic() + secs
    while not cond():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.05)


class Box:
    """A repo `scratch` with a.txt changed, a message file and a stub `make` that writes its
    pid to `.git/stubpid` and sleeps `nap` seconds; the caller's environment."""

    def __init__(self, tmp, nap):
        self.path = tmp / "scratch"
        self.path.mkdir()
        git(self.path, "init", "-q", "-b", "main")
        (self.path / "a.txt").write_text("base\n")
        (self.path / "Makefile").write_text("check:\n\t@true\n")
        git(self.path, "add", "a.txt", "Makefile")
        git(self.path, "commit", "-qm", "base")
        self.base = git(self.path, "rev-parse", "HEAD")
        (self.path / "a.txt").write_text("mine\n")
        self.msg = tmp / "msg"
        self.msg.write_text("the work\n")
        bin_ = tmp / "bin"
        bin_.mkdir()
        stub = bin_ / "make"
        stub.write_text(f"#!/bin/sh\necho $$ > .git/stubpid\nsleep {nap}\n")
        stub.chmod(0o755)
        self.pidf = self.path / ".git" / "stubpid"
        self.env = dict(os.environ, PYTHONPATH=str(LIB) + os.pathsep + str(LIB / "_vendor"),
                        PYTHONDONTWRITEBYTECODE="1",
                        PATH=f"{bin_}{os.pathsep}{os.environ['PATH']}")

    def caller(self):
        """`agentik session commit a.txt --check 'make check'` in its own process group."""
        return subprocess.Popen([sys.executable, "-c", MAIN, "commit", "a.txt", "--check",
                                 "make check", "--message-file", str(self.msg)],
                                cwd=self.path, env=self.env, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, start_new_session=True)

    def head(self):
        return git(self.path, "rev-parse", "HEAD")


@pytest.fixture
def box(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv(gate.JOB_MARK, raising=False)
    b = Box(tmp_path, nap=2)
    monkeypatch.chdir(b.path)
    yield b
    pid = (gate.runner_info(resolver.state_dir(os.environ)) or {}).get("pid")
    if isinstance(pid, int) and pid > 1:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)


def _running(box, p):
    """The one job's id, once its stub make runs."""
    until(lambda: (box.pidf.exists() and box.pidf.read_text().strip()) or p.poll() is not None)
    assert p.poll() is None, p.communicate()
    (gid,) = [x["id"] for x in gate.entries(resolver.state_dir(os.environ))]
    return gid


def _ended(gid, secs=45):
    root = resolver.state_dir(os.environ)
    until(lambda: gate.result_path(root, gid).exists(), secs=secs)
    return gate.wait(root, gid, timeout=0)[1]


# ---- R1: the caller's exit does not end the job ----------------------------------------------

@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGHUP, signal.SIGKILL])
def test_s3_r1_caller_group_killed_the_job_finishes_and_commits(box, sig):
    p = box.caller()
    try:
        gid = _running(box, p)
        os.killpg(p.pid, sig)
        p.communicate(timeout=30)
        r = _ended(gid)
        line = gate.last_line(r["log"], gid, "commit scratch: ")
        head = box.head()
        assert (r["exit"], r.get("cut")) == (0, None), r
        assert head != box.base and line == f"commit scratch: ok {head}", (line, r)
        assert git(box.path, "show", "--name-only", "--format=", "HEAD").split() == ["a.txt"]
    finally:
        with contextlib.suppress(OSError):
            os.killpg(p.pid, signal.SIGKILL)


# ---- R2: its result is a gate result ---------------------------------------------------------

def test_s3_r2_gate_status_and_gate_wait_read_the_commit_job(box):
    p = box.caller()
    try:
        gid = _running(box, p)
        os.killpg(p.pid, signal.SIGTERM)
        p.communicate(timeout=30)
        r = _ended(gid)
        rc, out, err = run("gate", "status")
        assert rc == 0, err
        (row,) = [ln for ln in out.splitlines() if gid in ln]
        assert "green" in row, out
        rc, out, err = run("gate", "status", "--json")
        assert rc == 0, err
        (x,) = [d for d in json.loads(out).get("done", []) if d.get("id") == gid]
        assert x.get("exit") == 0, x
        rc, out, err = run("gate", "wait", gid, "--timeout", "5")
        said = out + err
        assert rc == 0 and f"gate {gid} " in said and "exit 0" in said, said
        assert f"log {r['log']}" in said, said
        assert gate.last_line(r["log"], gid, "commit scratch: ") == f"commit scratch: ok " \
            f"{box.head()}", r
    finally:
        with contextlib.suppress(OSError):
            os.killpg(p.pid, signal.SIGKILL)


def test_s3_r2_a_caller_that_stays_prints_the_jobs_commit_line(box):
    p = box.caller()
    out, err = p.communicate(timeout=60)
    (gid,) = [d.name for d in gate.gate_dir(resolver.state_dir(os.environ)).iterdir()
              if gate.ID.match(d.name)]
    r = _ended(gid)
    assert (p.returncode, out.strip().splitlines()[-1]) == (0, f"commit scratch: ok "
                                                              f"{box.head()}"), (out, err)
    assert gate.last_line(r["log"], gid, "commit scratch: ") == out.strip().splitlines()[-1]


# ---- R3: a cut is never silent ---------------------------------------------------------------

def test_s3_r3_the_job_itself_killed_reads_the_signal(box):
    p = box.caller()
    try:
        gid = _running(box, p)
        os.killpg(os.getpgid(int(box.pidf.read_text())), signal.SIGTERM)
        out, err = p.communicate(timeout=60)
        r = _ended(gid)
        line = gate.last_line(r["log"], gid, "commit scratch: ")
        assert r["exit"] == 128 + signal.SIGTERM and r.get("cut") is None, r
        assert r["command"][-9:-4] == ["commit", "--in-job", str(box.path), "--check",
                                       "make check"], r
        assert line is None or line.startswith("commit scratch: red "), (line, r)
        said = f"commit scratch: red gate exit {128 + signal.SIGTERM}" if line is None else line
        assert (p.returncode, out.strip().splitlines()[-1]) == (128 + signal.SIGTERM, said), err
        assert box.head() == box.base
    finally:
        with contextlib.suppress(OSError):
            os.killpg(p.pid, signal.SIGKILL)


# ---- review 1 (R6 to R8): the race, the refusal's reason, the caller's identity -------------

def _caller(box, *paths, env=None):
    return subprocess.Popen([sys.executable, "-c", MAIN, "commit", *paths, "--check",
                             "make check", "--message-file", str(box.msg)],
                            cwd=box.path, env=env or box.env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, start_new_session=True)


def test_s3_r6_a_second_call_never_refuses_on_index_lock(box):
    """F1: one call in its commit step holds `agentik-commit.lock`, its git add's
    `index.lock` present; a second call in the same work tree waits and commits, never
    refused on `index.lock` (the base took its path test under the commit lock)."""
    import fcntl
    (box.path / "b.txt").write_text("new\n")
    held = os.open(box.path / ".git" / "agentik-commit.lock", os.O_RDWR | os.O_CREAT, 0o666)
    fcntl.flock(held, fcntl.LOCK_EX)
    os.pwrite(held, f"{os.getpid()}\n".encode(), 0)
    ilock = box.path / ".git" / "index.lock"
    ilock.write_text("")
    p = _caller(box, "b.txt")
    try:
        root = resolver.state_dir(os.environ)
        until(lambda: p.poll() is not None or gate.entries(root))
        time.sleep(1.0)
        ilock.unlink()
        os.close(held)
        out, err = p.communicate(timeout=60)
        assert "index.lock" not in err and "Another git process" not in err, err
        assert (p.returncode, out.strip().splitlines()[-1:]) == (0, [f"commit scratch: ok "
                                                                    f"{box.head()}"]), (out, err)
        assert git(box.path, "show", "--name-only", "--format=", "HEAD").split() == ["b.txt"]
    finally:
        with contextlib.suppress(OSError):
            os.killpg(p.pid, signal.SIGKILL)


def test_s3_r7_a_refusal_found_in_the_job_reaches_the_caller_with_its_reason(box):
    """F2: nothing to commit, met in the job; the caller refuses as it did before: exit 2,
    stdout empty, the `commit: <why>` line on stderr."""
    git(box.path, "checkout", "-q", "--", "a.txt")
    p = box.caller()
    out, err = p.communicate(timeout=60)
    assert (p.returncode, out) == (2, ""), (out, err)
    assert "commit: nothing to commit in the named paths" in err, err
    assert "red gate exit" not in out + err, (out, err)


def test_s3_r8_the_job_commits_with_the_callers_git_configuration(box):
    """F3: the caller's identity is its `GIT_CONFIG_*` pairs alone; the job's commit has that
    author and committer, as the caller's own commit had."""
    email = "probe" + "@" + "example.invalid"
    env = {k: v for k, v in box.env.items()
           if not k.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_", "GIT_CONFIG_"))}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="user.name",
               GIT_CONFIG_VALUE_0="Probe Caller", GIT_CONFIG_KEY_1="user.email",
               GIT_CONFIG_VALUE_1=email)
    p = _caller(box, "a.txt", env=env)
    out, err = p.communicate(timeout=60)
    assert p.returncode == 0, (out, err)
    who = git(box.path, "log", "-1", "--format=%an <%ae>|%cn <%ce>")
    assert who == f"Probe Caller <{email}>|Probe Caller <{email}>", who
