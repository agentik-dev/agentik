"""Row s2-gate-command-env R1: a command-form gate job (`gate run <dir> -- <command>`) runs
without git's inherited config variables (`GIT_CONFIG_COUNT`, `GIT_CONFIG_KEY_<n>`,
`GIT_CONFIG_VALUE_<n>`, `GIT_CONFIG_PARAMETERS`), as a `--check` job's `make check` does; the
unattended push barrier's `remote.<r>.pushurl` pairs are kept, renumbered from 0, by the
function the landing uses (`land.git_bare`). The first two tests are red at cdf0a7ebb, the
third green there and here. Every repo, queue and runner is under the test's temp roots, and
every value is made up."""
import json
import os

import pytest

from claude_session import gate, land, unattended

from test_nw5_check_proof import box, git, run                  # noqa: F401  (box: the fixture)

PARAMETERS = "'color.ui'='never'"
CALLER = {"GIT_CONFIG_PARAMETERS": PARAMETERS, "GIT_CONFIG_COUNT": "2",
          "GIT_CONFIG_KEY_0": "core.abbrev", "GIT_CONFIG_VALUE_0": "12",
          "GIT_CONFIG_KEY_1": "color.diff", "GIT_CONFIG_VALUE_1": "never"}
DUMP = "env | sort > %s"
MAKEFILE = "check:\n\t@env | sort > %s\n"


def caller(monkeypatch, env):
    """This process's environment with `env` as its git config variables and no other."""
    for k in list(os.environ):
        if land.git_config_env(k):
            monkeypatch.delenv(k)
    for k, v in env.items():
        monkeypatch.setenv(k, v)


def git_vars(path):
    """The git config variables of an `env | sort` dump, name to value."""
    out = {}
    for ln in path.read_text().splitlines():
        name, eq, value = ln.partition("=")
        if eq and land.git_config_env(name):
            out[name] = value
    return out


def make_dir(b):
    """A repo of its own whose `make check` dumps the recipe's environment."""
    d = b.tmp / "maker"
    d.mkdir()
    git(d, "init", "-q", "-b", "main")
    (d / "Makefile").write_text(MAKEFILE % (b.out / "make.env"))
    git(d, "add", "Makefile")
    git(d, "commit", "-qm", "base")
    return d


def job(b, form):
    """Run one of review 1's F1 probes; the dump the job's command wrote."""
    dump = b.out / (form + ".env")
    if form == "make":
        argv = ["--no-queue", "--", "make", "check"]
        where, dump = make_dir(b), b.out / "make.env"
    else:
        flags = {"no-queue": ["--no-queue"], "within": ["--within", "30"], "plain": []}[form]
        argv = [*flags, "--", "/bin/sh", "-c", DUMP % dump]
        where = b.path
    rc, out, err = run("gate", "run", str(where), *argv)
    assert rc == 0, (out, err)
    return dump


@pytest.mark.parametrize("form", ["no-queue", "within", "make", "plain"])
def test_command_job_drops_git_config(box, monkeypatch, form):
    """F1's four probes: `--no-queue`, `--within`, `-- make check`, `-- sh -c env`."""
    caller(monkeypatch, CALLER)
    assert git_vars(job(box, form)) == {}


@pytest.mark.parametrize("form", ["no-queue", "within", "make", "plain"])
@pytest.mark.parametrize("remotes", [("origin",), ("origin", "fork")])
def test_command_job_keeps_push_barrier_pairs(box, monkeypatch, form, remotes):
    """The unattended child's barrier after the caller's own pairs: the barrier's pairs alone
    reach the job, numbered from 0, and git reads each remote's push refused there."""
    env = unattended.push_deny(CALLER, list(remotes))
    caller(monkeypatch, env)
    want = land.barrier_pairs(env)
    assert want["GIT_CONFIG_COUNT"] == str(2 * len(remotes))
    assert want["GIT_CONFIG_KEY_0"] == "remote.origin.pushurl"
    assert git_vars(job(box, form)) == want
    for r in remotes:
        git(box.path, "remote", "add", r, str(box.tmp / "made-up-remote"))
    line = "; ".join("git config --get-all remote.%s.pushurl > %s/%s.out" % (r, box.out, r)
                     for r in remotes)
    rc, out, err = run("gate", "run", str(box.path), "--no-queue", "--", "/bin/sh", "-c", line)
    assert rc == 0, (out, err)
    assert [(box.out / (r + ".out")).read_text() for r in remotes] \
        == ["\nrelay-denies-push\n"] * len(remotes)


@pytest.mark.parametrize("queued, served", [
    (unattended.push_deny(CALLER, ["origin"]), {}),
    (CALLER, unattended.push_deny({}, ["fork"])),
    (unattended.push_deny({}, ["origin"]), unattended.push_deny(CALLER, ["fork"])),
], ids=["runner-none", "caller-none", "both-differ"])
def test_command_job_reads_the_barrier_from_its_entry(box, monkeypatch, queued, served):
    """Fix 1 (review 1, F1): a job queued by one caller and served by a runner another
    session started reads the barrier its entry carries, never the runner's own environment."""
    caller(monkeypatch, queued)
    monkeypatch.setattr(gate, "spawn_serve", lambda root, popen=None: False)
    dump = box.out / "job.env"
    rc, out, err = run("gate", "run", str(box.path), "--", "/bin/sh", "-c", DUMP % dump)
    assert rc == 0, (out, err)
    caller(monkeypatch, served)                     # the runner's own environment
    gate.serve(box.root, gate.Fx(idle=0, poll=0.05))
    assert git_vars(dump) == land.barrier_pairs(queued)


def digest(v):
    import hashlib
    return hashlib.sha256(v.encode()).hexdigest()[:16]


@pytest.mark.parametrize("env", [CALLER, unattended.push_deny(CALLER, ["origin"])],
                         ids=["no-barrier", "barrier"])
def test_check_job_unchanged(box, monkeypatch, env):
    """A `--check` job's `make check` reads the barrier's pairs alone, as at the base, and its
    record digests the same names."""
    caller(monkeypatch, env)
    gid = box.check()
    rec = box.record(gid)
    assert (rec["exit"], rec["clean"]) == (0, True)
    assert {k: v for k, v in rec["env"].items() if land.git_config_env(k)} \
        == {k: digest(v) for k, v in land.barrier_pairs(env).items()}
    result = json.loads(gate.result_path(box.root, gid).read_text())
    assert result["exit"] == 0
