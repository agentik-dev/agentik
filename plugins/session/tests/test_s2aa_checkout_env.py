"""Row s2aa-gate-checkout, packet 1: what `agentik_runner.checkout` shares with session.

A push is refused in `checkout.environment` wherever `land.check_env`, the environment of a
check today, refuses it: the push barrier's own cases (`test_ss1_check_reuse`) run through it,
each ending in a real `git push` to a made-up bare repository in a temp folder. The names the
runner's module holds for itself are the gate's."""
import os
import subprocess

import pytest

from agentik_runner import checkout
from claude_session import gate, land, unattended
from test_ss1_check_reuse import (
    COLOR, DENY, EMPTY, GH_REMOTE, LONG_COUNTS, SECRET_COUNTS, SK_REMOTE, TOKEN, _barrier, _group,
)

FORK = _barrier("fork")
FOUR = [("core.attributesFile", "/dev/null"), ("core.excludesFile", "/dev/null"),
        ("user.useConfigOnly", "true"), ("advice.graftFileDeprecated", "false")]


def deny(env, *remotes):
    return unattended.push_deny(env, list(remotes))


# (the caller's git names, the remotes whose push the barrier refuses)
CASES = {
    "the ruling's example": (deny({**_group(("color.ui", "always")),
                                   "GIT_CONFIG_PARAMETERS": "'core.autocrlf=true'"}, "origin"),
                             ["origin"]),
    "a token's pair before": (_group(TOKEN, EMPTY, DENY), ["origin"]),
    "a token's pair between": (_group(EMPTY, TOKEN, DENY), ["origin"]),
    "a token's pair after": (_group(EMPTY, DENY, TOKEN), ["origin"]),
    "two remotes": (deny(_group(COLOR), "origin", "fork"), ["origin", "fork"]),
    "numbers read as numbers": (_group(*[COLOR] * 2, EMPTY, *[COLOR] * 7, DENY), ["origin"]),
    "a stale empty pair": (_group(EMPTY, DENY, EMPTY), ["origin"]),
    "a stale empty pair, another case": (_group(EMPTY, DENY, ("REMOTE.origin.PushURL", "")),
                                         ["origin"]),
    "a stale pair at a long number": ({**_group(EMPTY, DENY, count="4x"),
                                       "GIT_CONFIG_KEY_10000000000": EMPTY[0],
                                       "GIT_CONFIG_VALUE_10000000000": ""}, ["origin"]),
    "a lone half": ({**_group(DENY, count="4x"), "GIT_CONFIG_KEY_1": EMPTY[0]}, ["origin"]),
}
for _n, _count in enumerate(("4x", "-1", "x", "", "00000000002") + SECRET_COUNTS):
    CASES["count %d no reader reads" % _n] = (_group(EMPTY, DENY, count=_count), ["origin"])
for _n, _count in enumerate(LONG_COUNTS):
    CASES["long count %d" % _n] = (
        deny({"GIT_CONFIG_COUNT": _count}, "origin", GH_REMOTE, SK_REMOTE),
        ["origin", GH_REMOTE, SK_REMOTE])


def pairs(env):
    return [(env["GIT_CONFIG_KEY_%d" % i], env["GIT_CONFIG_VALUE_%d" % i])
            for i in range(int(env["GIT_CONFIG_COUNT"]))]


@pytest.fixture
def box(tmp_path):
    """A made-up repository whose three remotes are one bare repository beside it."""
    home = tmp_path / "home"
    home.mkdir()
    base = {"PATH": "/usr/bin:/bin", "HOME": str(home), "GIT_CONFIG_NOSYSTEM": "1"}

    def git(cwd, *args, env=None):
        return subprocess.run(("git",) + args, cwd=cwd, env=base if env is None else env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True)

    repo, bare = tmp_path / "repo", tmp_path / "bare.git"
    assert git(tmp_path, "init", "-q", "-b", "main", str(repo)).returncode == 0
    assert git(tmp_path, "init", "-q", "--bare", str(bare)).returncode == 0
    assert git(repo, "-c", "user.name=a", "-c", "user.email=session-test", "commit", "-q",
               "--allow-empty", "-m", "one").returncode == 0
    for name in ("origin", "fork", GH_REMOTE, SK_REMOTE):
        assert git(repo, "remote", "add", name, str(bare)).returncode == 0
    return repo, bare, base, git


@pytest.mark.parametrize("case", sorted(CASES))
def test_a_push_the_barrier_refuses_stays_refused(box, monkeypatch, case):
    repo, bare, base, git = box
    caller, remotes = CASES[case]
    for name in list(os.environ):
        monkeypatch.delenv(name)
    for name, value in {**base, **caller}.items():
        monkeypatch.setenv(name, value)
    today = land.check_env(str(repo), ())
    env = checkout.environment(dict(os.environ), land.barrier_pairs(dict(os.environ)),
                               [str(repo)], tree=str(repo))
    assert pairs(env) == pairs(today) + FOUR
    for remote in remotes:
        for held in (today, env):
            push = git(repo, "push", remote, "HEAD:refs/heads/probe", env=held)
            assert push.returncode != 0 and unattended.DENIED_PUSH_URL in push.stderr
        assert git(bare, "show-ref", "-q", "refs/heads/probe").returncode != 0


def test_a_push_goes_where_the_barrier_is_not_there(box):
    """The cases above can fail: the same push with no barrier makes the ref."""
    repo, bare, base, git = box
    env = checkout.environment(dict(base), {}, [str(repo)], tree=str(repo))
    assert git(repo, "push", "origin", "HEAD:refs/heads/probe", env=env).returncode == 0
    assert git(bare, "show-ref", "-q", "refs/heads/probe").returncode == 0


def test_the_names_are_the_gates():
    assert checkout.JOB_MARK == gate.JOB_MARK
    assert checkout.GRANT == gate.GRANT_ENV
    assert set(land.DROPPED) - {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"} \
        <= set(checkout.DROPPED)
    assert land.FRESH in checkout.DROPPED
    for gid in ("20261218-101112-7", "20261218-101112-123456789012"):
        assert gate.ID.match(gid) and checkout.folder_name(gid) == gid
    for gid in ("20261218-101112-0", "20261218-101112-7\n", "x", "20261218-101112-1234567890123"):
        assert not gate.ID.match(gid)
        with pytest.raises(checkout.CheckoutError):
            checkout.folder_name(gid)


def test_session_checks_answer_in_place(box):
    """With no `gate.checkout` at main (`test_s2aa_check_job.py` has the key on)."""
    repo, _, _, git = box
    main = git(repo, "rev-parse", "HEAD").stdout.strip()
    c = land.SessionChecks()
    assert c.place(str(repo), main, main, "root", "20261218-101112-7", "log") is None
    assert c.place(str(repo), main, None) is None
