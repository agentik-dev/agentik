"""Row s3-commit-job-survives-exit: a `commit` whose check is a gate job runs as one job, the
way `gate land` runs its own. R1: the caller's process group killed mid-job; the job finishes,
the commit made and its result written. R2: `gate status` lists the job, its id, exit and log,
and `gate wait <id>` returns its line. R3: the job itself killed reads the signal, never exit
0. Every repo, home and state root is the test's own; the `make` is a stub that sleeps."""
import contextlib
import fcntl
import io
import json
import os
import signal
import subprocess
import sys
import threading
import time
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from claude_session import cli, commit, gate, resolver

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


# ---- review 2 (R12): never under another identity without a word -----------------------------

AT = "@" + "example.invalid"
SHAPED = "gh" + "p_" + "A1b2C3d4E5f6G7h8I9"                # a token's shape, made at run time
URLPW = "http:" + "//u:pw" + "@proxy.invalid:3128"


@pytest.fixture
def home_ident(box):
    """The home's `.gitconfig` names another identity, and the caller's environment none."""
    Path(os.environ["HOME"], ".gitconfig").write_text(
        f"[user]\n\tname = Home Ident\n\temail = home{AT}\n")
    box.env = {k: v for k, v in box.env.items()
               if not k.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_", "GIT_CONFIG_"))}
    box.env["GIT_CONFIG_NOSYSTEM"] = "1"
    return box


def _ids():
    try:
        return sorted((n for n in os.listdir(gate.gate_dir(resolver.state_dir(os.environ)))
                       if gate.ID.match(n)), key=lambda n: int(n.rsplit("-", 1)[1]))
    except OSError:
        return []


@pytest.mark.parametrize("name, value, secret", [
    ("GIT_CONFIG_PARAMETERS", f"'user.name'='Probe Caller' 'user.email'='probe{AT}' "
                              f"'http.proxy'='{URLPW}'", "u:pw"),
    ("GIT_AUTHOR_NAME", SHAPED, SHAPED),
    ("GIT_COMMITTER_NAME", SHAPED, SHAPED)], ids=["params", "author", "committer"])
def test_s3_r12_a_setting_the_gate_withholds_refuses_before_the_queue(home_ident, name, value,
                                                                     secret):
    """F1: the gate takes the variable out of the job, which then committed as the home's
    identity, exit 0; the call refuses, names the variable, prints no value, queues nothing."""
    box = home_ident
    p = _caller(box, "a.txt", env=dict(box.env, **{name: value}))
    out, err = p.communicate(timeout=60)
    assert box.head() == box.base, (out, err)
    assert (p.returncode, out) == (2, ""), (out, err)
    assert name in err and secret not in err and "Probe Caller" not in err, name
    assert not _ids() and not gate.entries(resolver.state_dir(os.environ)), err


@pytest.mark.parametrize("held, withheld, named", [
    ({}, ["GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0"], "GIT_CONFIG_KEY_0"),
    ({}, ["GIT_AUTHOR_NAME"], "GIT_AUTHOR_NAME"),
    ({}, ["GIT_CONFIG_GLOBAL"], "GIT_CONFIG_GLOBAL"),
    ({"GIT_CONFIG_COUNT": 1}, [], "GIT_CONFIG_COUNT"),
    ({"GIT_CONFIG_VALUE_0": 70707}, [], "GIT_CONFIG_VALUE_0"),
    ({"GIT_AUTHOR_NAME": 70707}, [], "GIT_AUTHOR_NAME")],
    ids=["pair-withheld", "author-withheld", "global-withheld", "count-number", "value-number",
         "author-number"])
def test_s3_r12_the_job_refuses_an_entry_that_lost_a_git_setting(home_ident, held, withheld,
                                                                named):
    """N1, N2: an entry that lists one as withheld, or holds one that is not a string."""
    box = home_ident
    gid = "20260101-000000-7"
    entry = {"id": gid, "env": held if withheld else {
        "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "user.name",
        "GIT_CONFIG_VALUE_0": "Probe Caller", **held}}
    if withheld:
        entry["withheld"] = withheld
    q = gate._queue(resolver.state_dir(os.environ))
    q.mkdir(parents=True)
    (q / f"{gid}.json").write_text(json.dumps(entry))
    p = subprocess.run([sys.executable, "-c", MAIN, "commit", "--in-job", str(box.path),
                        "--check", "make check", "--message-file", str(box.msg), "--", "a.txt"],
                       cwd=box.path, env={**box.env, gate.JOB_MARK: gid}, text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    assert box.head() == box.base, p.stderr
    assert (p.returncode, p.stdout) == (2, ""), p.stderr
    assert p.stderr.startswith("commit: ") and named in p.stderr, p.stderr
    assert "70707" not in p.stderr and "Probe Caller" not in p.stderr, p.stderr


# ---- review 3 (R16): every other variable git reads an identity from -------------------------

READ_FROM = ["GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "XDG_CONFIG_HOME", "HOME", "EMAIL"]


def _ident_by(box, name, part):
    """The caller's environment where git reads `Probe Caller` through `name` alone, its value
    holding `part`: a file or a folder under a folder `part`, or the address for `EMAIL`."""
    home, d = Path(os.environ["HOME"]), box.path.parent / part
    text = f"[user]\n\tname = Probe Caller\n\temail = {part}{AT}\n"
    (d / "git").mkdir(parents=True)
    quiet = Path(".claude", "agentik", "profiles.yaml")     # the fixture home's gate figures
    (d / quiet).parent.mkdir(parents=True)
    (d / quiet).write_text((home / quiet).read_text())
    for f in (d / "gitconfig", d / ".gitconfig", d / "git" / "config"):
        f.write_text(text)
    env = dict(box.env)
    if name == "EMAIL":
        (home / ".gitconfig").write_text("[user]\n\tname = Probe Caller\n")
        return {**env, name: part + AT}
    if name in ("GIT_CONFIG_SYSTEM", "XDG_CONFIG_HOME"):    # the home's file would win
        (home / ".gitconfig").unlink()
    if name == "GIT_CONFIG_SYSTEM":
        del env["GIT_CONFIG_NOSYSTEM"]
    return {**env, name: str(d / "gitconfig" if name.startswith("GIT_CONFIG_") else d)}


@pytest.mark.parametrize("name", READ_FROM)
def test_s3_r16_a_withheld_variable_git_reads_an_identity_from_refuses(home_ident, name,
                                                                       monkeypatch):
    """F1, N1: as R12's, for the variables that name git's config files and for `EMAIL`. `HOME`
    runs in this process, its queue write stubbed: a job with no HOME reads the account's own."""
    box = home_ident
    env = _ident_by(box, name, SHAPED)
    assert name in gate.entry_env(env)[1]
    if name == "HOME":
        def queued(*a, **kw):
            raise gate.GateError("the queue was reached")
        monkeypatch.setattr(gate, "enqueue", queued)
        monkeypatch.setenv("HOME", env["HOME"])
        rc, out, err = run("commit", "a.txt", "--check", "make check", "--message-file",
                           str(box.msg))
    else:
        p = _caller(box, "a.txt", env=env)
        out, err = p.communicate(timeout=60)
        rc = p.returncode
    assert box.head() == box.base, (out, err)
    assert (rc, out) == (2, ""), (out, err)
    assert name in err and SHAPED not in err and "Probe Caller" not in err, name
    assert not _ids() and not gate.entries(resolver.state_dir(os.environ)), err


@pytest.mark.parametrize("name", READ_FROM)
def test_s3_r16_a_plain_value_commits_under_the_callers_identity(home_ident, name):
    """The same variables with a value the gate keeps: the job reads them and commits as the
    caller would."""
    box = home_ident
    p = _caller(box, "a.txt", env=_ident_by(box, name, "plain"))
    out, err = p.communicate(timeout=60)
    assert p.returncode == 0, (out, err)
    who = git(box.path, "log", "-1", "--format=%an <%ae>|%cn <%ce>")
    assert who == "|".join([f"Probe Caller <plain{AT}>"] * 2), who


# ---- review 2 (R13): a job that holds the gate's slot never waits for the commit lock --------

BUSY = "commit scratch: red busy exit 123, nothing committed: "


def _take(box):
    """The commit lock, taken as another call holds it; its descriptor."""
    fd = os.open(box.path / ".git" / "agentik-commit.lock", os.O_RDWR | os.O_CREAT, 0o666)
    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


def _logs():
    root, out = resolver.state_dir(os.environ), ""
    for i in _ids():
        with contextlib.suppress(OSError):
            out += (gate.gate_dir(root) / i / "log").read_text()
    return out


INNER = """import os, sys, time
from claude_session import gate, resolver
g = os.path.join(sys.argv[1], '.git')
open(os.path.join(g, 'Aheld'), 'w').close()
end = time.time() + 40
while not os.path.exists(os.path.join(g, 'Bqueued')) and time.time() < end:
    time.sleep(0.05)
root = resolver.state_dir(os.environ)
e = gate.enqueue(root, sys.argv[1], ['true'], dict(os.environ), [], 60, '', None, time.time())
gate.spawn_serve(root)
rc, r = gate.wait(root, e['id'], poll=0.2, timeout=25)
sys.exit(0 if r and r.get('exit') == 0 else 9)
"""


def test_s3_r13_a_direct_check_that_waits_on_the_gate_and_a_queued_commit_both_pass(box):
    """F2: call A's direct check holds the commit lock and waits on a gate job of the repo;
    call B's job gives the repo's slot back, and B commits once A is through."""
    script = box.path.parent / "inner.py"
    script.write_text(INNER)
    (box.path / "b.txt").write_text("other\n")
    errf = box.path.parent / "b.err"
    a = subprocess.Popen([sys.executable, "-c", MAIN, "commit", "a.txt", "--check",
                          f"{sys.executable} {script} {box.path}", "--message-file",
                          str(box.msg)], cwd=box.path, env=box.env, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, start_new_session=True)
    b = None
    try:
        until(lambda: (box.path / ".git" / "Aheld").exists())
        with open(errf, "w") as fh:
            b = subprocess.Popen([sys.executable, "-c", MAIN, "commit", "b.txt", "--check",
                                  "make check", "--message-file", str(box.msg)], cwd=box.path,
                                 env=box.env, stdout=subprocess.PIPE, stderr=fh, text=True,
                                 start_new_session=True)
        until(lambda: "commit-step: waiting for" in errf.read_text() + _logs())
        (box.path / ".git" / "Bqueued").write_text("")
        oa, ea = a.communicate(timeout=60)
        ob, _ = b.communicate(timeout=60)
        assert a.returncode == 0, (oa, ea)
        assert (b.returncode, ob) == (0, f"commit scratch: ok {box.head()}\n"), errf.read_text()
        assert git(box.path, "rev-list", "--count", f"{box.base}..HEAD") == "2"
    finally:
        for p in (a, b):
            with contextlib.suppress(OSError, AttributeError):
                os.killpg(p.pid, signal.SIGKILL)


def test_s3_r13_the_lock_taken_after_the_queue_write_ends_the_job_and_queues_again(
        box, monkeypatch):
    """The lock is free at the queue write and held at the job's start: that job ends at once,
    nothing committed; the caller waits outside the gate and its second job commits."""
    for k in ("PYTHONPATH", "PATH"):
        monkeypatch.setenv(k, box.env[k])
    real, seen = gate.spawn_serve, {}

    def spawn(root, *a, **kw):
        if "fd" not in seen:
            assert [x["id"] for x in gate.entries(root)], "the entry is written"
            seen["fd"] = _take(box)
        return real(root, *a, **kw)

    def free():
        end = time.monotonic() + 20
        root = resolver.state_dir(os.environ)
        while time.monotonic() < end and not any(gate.result_path(root, i).exists()
                                                 for i in _ids()):
            time.sleep(0.05)
        seen["head"], seen["ended"] = box.head(), [i for i in _ids()
                                                   if gate.result_path(root, i).exists()]
        os.close(seen["fd"])
    monkeypatch.setattr(gate, "spawn_serve", spawn)
    t = threading.Thread(target=free)
    t.start()
    rc, out, err = run("commit", "a.txt", "--check", "make check", "--message-file",
                       str(box.msg))
    t.join()
    assert seen["ended"] and seen["head"] == box.base, "the job held its slot for the lock"
    first, second = [_ended(i) for i in _ids()]
    assert first["exit"] == 123 and second["exit"] == 0, (first, second)
    assert gate.last_line(first["log"], first["id"], "commit ").startswith(BUSY), err
    assert (rc, out) == (0, f"commit scratch: ok {box.head()}\n"), err


def test_s3_r13_the_caller_gone_the_result_says_nothing_was_committed(box):
    """R3's rule: with no caller to queue again, the job's own result stands, never exit 0."""
    held = _take(box)
    p = box.caller()
    try:
        until(lambda: "check queued" in p.stderr.readline())
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate(timeout=30)
        (gid,) = [x["id"] for x in gate.entries(resolver.state_dir(os.environ))] or _ids()
        r = _ended(gid, secs=20)
        assert r["exit"] == 123 and r.get("cut") is None, r
        assert gate.last_line(r["log"], gid, "commit ").startswith(BUSY), r
        rc, out, err = run("gate", "status")
        (row,) = [ln for ln in out.splitlines() if gid in ln]
        assert rc == 0 and "123" in row and "green" not in row, (out, err)
        assert box.head() == box.base
    finally:
        os.close(held)
        with contextlib.suppress(OSError):
            os.killpg(p.pid, signal.SIGKILL)


def test_s3_r13_the_callers_own_wait_ends_the_requeues(box, monkeypatch, capsys):
    """Each job finds the lock held and each look outside the gate finds it free, the trade two
    calls could go on with: past the caller's wait the call ends, `red lock exit 124`."""
    log, jobs = box.path.parent / "joblog", []
    log.write_text(BUSY + "another call\n")

    def busy(*a, **kw):
        jobs.append(a)
        assert len(jobs) < 200, "queued again for ever"
        time.sleep(0.02)
        return 0, {"id": "20260101-000000-7", "exit": 123, "log": str(log)}
    monkeypatch.setattr(commit, "_gate_job", busy)
    rc = commit._queued(str(box.path), ["a.txt"], "make check", str(box.msg), os.environ, None,
                        1, False)
    assert (rc, capsys.readouterr().out) == (124, "commit scratch: red lock exit 124\n")
    assert len(jobs) > 1 and box.head() == box.base, len(jobs)
