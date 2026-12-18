"""Steps of features/sync.feature: spec record 12 over `agentik-harness sync`, run through its
entry module under the fixture home."""

import fcntl
import glob
import json
import os
import stat
import subprocess
import time

from gherkin_run import step
from features.steps import fixture as fx


def sync(ctx, driver="claude"):
    p = fx.harness(ctx, "sync", "--driver", driver, "--json", ctx.top)
    assert "Traceback" not in p.stderr, p.stderr[-1500:]
    return p


@step(r"a repository to sync")
def repo_to_sync(ctx):
    ctx.top = fx.repo(ctx, "proj", {"README.md": "# proj\n"})


@step(r"sync has run for the (claude|agy) driver")
def synced(ctx, driver):
    p = sync(ctx, driver)
    assert p.returncode == 0, (p.returncode, p.stdout[-400:], p.stderr[-400:])
    actions = json.loads(p.stdout)["actions"]
    ctx.targets = [a["target"] for a in actions if os.path.isfile(a["target"])]
    assert ctx.targets, p.stdout
    ctx.mtimes = {t: os.stat(t).st_mtime_ns for t in ctx.targets}


@step(r"sync runs for the (claude|agy) driver")
def run_sync(ctx, driver):
    ctx.p = sync(ctx, driver)


@step(r"sync runs for the claude driver under an audit hook")
def run_sync_audited(ctx):
    argv = fx.audited_harness_argv("sync", "--driver", "claude", "--json", ctx.top)
    ctx.p = fx.run(ctx, argv, env=fx.audit_env(ctx, "open", "os.rename", "os.remove"))
    assert "Traceback" not in ctx.p.stderr, ctx.p.stderr[-1500:]


@step(r"sync exits 0")
def sync_exits_0(ctx):
    p = ctx.p
    assert p.returncode == 0, (p.returncode, p.stdout[-400:], p.stderr[-400:])
    ctx.actions = json.loads(p.stdout)["actions"]


@step(r"a sync lock file is under the state folder")
def lock_in_state(ctx):
    found = glob.glob(os.path.join(ctx.state, "**", "sync-*.lock"), recursive=True)
    assert found, "no sync lock file under the state folder"


@step(r"no lock file is in the repository")
def no_lock_in_repo(ctx):
    found = [os.path.join(d, n) for d, _, ns in os.walk(ctx.top) for n in ns
             if n.endswith(".lock") and os.sep + ".git" + os.sep not in os.path.join(d, "")]
    assert not found, found


@step(r"each target reads fresh with its modification time unchanged")
def all_fresh(ctx):
    got = {a["target"]: a["status"] for a in ctx.actions}
    assert "wrote" not in got.values(), got
    assert set(got[t] for t in ctx.targets) == {"fresh"}, got
    after = {t: os.stat(t).st_mtime_ns for t in ctx.targets}
    assert after == ctx.mtimes, (ctx.mtimes, after)


@step(r"the claude settings are a symbolic link to a 0600 file")
def settings_link(ctx):
    ctx.real = fx.write(os.path.join(ctx.tmp, "kept", "settings.json"), "{}\n", 0o600)
    ctx.link = os.path.join(ctx.env["CLAUDE_CONFIG_DIR"], "settings.json")
    os.symlink(ctx.real, ctx.link)
    ctx.real_ino = os.stat(ctx.real).st_ino
    ctx.real_dir = sorted(os.listdir(os.path.dirname(ctx.real)))


@step(r"the claude settings are still a symbolic link to that file")
def still_link(ctx):
    assert os.path.islink(ctx.link) and os.readlink(ctx.link) == ctx.real, ctx.link


@step(r"that file was rewritten and its mode is 0600")
def mode_kept(ctx):
    with open(ctx.real, encoding="utf-8") as fh:
        assert fh.read() != "{}\n", "the settings were not written"
    assert stat.S_IMODE(os.stat(ctx.real).st_mode) == 0o600, oct(os.stat(ctx.real).st_mode)


@step(r"that file was replaced by a new file from a temporary file that is gone")
def replaced_atomically(ctx):
    # An atomic replace renames a new file over the old one: the name the link holds now names
    # another inode, and the folder holds the same names as before (the temporary one is gone).
    # A write in place into the old file keeps its inode.
    assert os.stat(ctx.real).st_ino != ctx.real_ino, "the file was written in place, not replaced"
    after = sorted(os.listdir(os.path.dirname(ctx.real)))
    assert after == ctx.real_dir, (ctx.real_dir, after)


@step(r"another process holds each sync lock file under the state folder (exclusively|shared)")
def hold_locks(ctx, how):
    # A shared holder blocks an exclusive request as an exclusive holder does, and lets a shared
    # one through: the shared row tells the statement's exclusive lock from a shared one.
    paths = glob.glob(os.path.join(ctx.state, "**", "sync-*.lock"), recursive=True)
    assert paths, "no sync lock file under the state folder"
    ctx.held = []
    for path in paths:
        fd = os.open(path, os.O_RDWR)
        fcntl.flock(fd, fcntl.LOCK_EX if how == "exclusively" else fcntl.LOCK_SH)
        ctx.held.append(fd)

    def release():
        for fd in ctx.held:
            os.close(fd)
        ctx.held = []
    ctx.release = release
    ctx.cleanup(release)


@step(r"sync starts for the claude driver")
def start_sync(ctx):
    # The child logs each flock it asks for as it asks, so the next step knows when sync has
    # reached the lock rather than guessing how long the interpreter takes to start.
    argv = fx.audited_harness_argv("sync", "--driver", "claude", "--json", ctx.top)
    ctx.proc = subprocess.Popen(argv, cwd=fx.TOP, env=fx.audit_env(ctx, "fcntl.flock"),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    ctx.cleanup(lambda: ctx.proc.poll() is None and ctx.proc.kill())


@step(r"sync asks for the lock and is still waiting two seconds later")
def still_waiting(ctx):
    deadline = time.monotonic() + 60
    while not [e for e in fx.audit_events(ctx) if e[2] != fcntl.LOCK_UN]:
        assert ctx.proc.poll() is None, ("sync finished and never asked for a lock",
                                         ctx.proc.returncode, ctx.proc.stderr.read()[-400:])
        assert time.monotonic() < deadline, "sync asked for no lock within 60 s"
        time.sleep(0.05)
    try:
        ctx.proc.wait(timeout=2.0)
    except subprocess.TimeoutExpired:
        return
    raise AssertionError(("sync finished while the lock was held", ctx.proc.returncode))


@step(r"sync exits 0 once the lock is released")
def exits_after_release(ctx):
    ctx.release()
    out, err = ctx.proc.communicate(timeout=60)
    assert ctx.proc.returncode == 0, (ctx.proc.returncode, out[-400:], err[-400:])
    assert json.loads(out)["actions"], out


@step(r"the new file was written under a temporary name and renamed onto that file")
def renamed_from_temporary(ctx):
    # The child's audit log, in order: the file the link names is never opened for writing nor
    # removed; a temporary file in its folder is opened for writing and then renamed onto it, and
    # that name no longer exists.
    folder = os.path.dirname(ctx.real)
    events = [e for e in fx.audit_events(ctx)
              if isinstance(e[1], str) and folder in (os.path.dirname(e[1]), e[1])
              or len(e) > 2 and isinstance(e[2], str) and os.path.dirname(e[2]) == folder]
    writing = os.O_WRONLY | os.O_RDWR
    wrote = [e[1] for e in events if e[0] == "open" and isinstance(e[1], str)
             and isinstance(e[3], int) and e[3] & writing]
    assert ctx.real not in wrote, ("the file was opened for writing in place", events)
    assert not [e for e in events if e[0] == "os.remove" and e[1] == ctx.real], events
    renames = [e for e in events if e[0] == "os.rename" and e[2] == ctx.real]
    assert len(renames) == 1, ("no single rename onto the file", events)
    tmp = renames[0][1]
    assert os.path.dirname(tmp) == os.path.dirname(ctx.real) and tmp != ctx.real, renames
    assert tmp in wrote, ("the renamed file was not opened for writing", events)
    assert events.index(renames[0]) > max(i for i, e in enumerate(events)
                                          if e[0] == "open" and e[1] == tmp), events
    assert not os.path.lexists(tmp), tmp
