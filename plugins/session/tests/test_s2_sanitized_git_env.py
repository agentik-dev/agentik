"""s2-live-wiring-settle-landing, the owner's ruling on update 19, Part 1.2 (a): one rule,
`sanitized_git_env`, for the children of every gate job kind (`--check`, a command, `land`,
`batch-merge`, `publish`): git's inherited config variables go (the push barrier's pairs aside),
GIT_REPLACE_REF_BASE, GIT_OBJECT_DIRECTORY and GIT_ALTERNATE_OBJECT_DIRECTORIES go,
GIT_NO_REPLACE_OBJECTS is 1, GIT_GRAFT_FILE /dev/null and GIT_ADVICE 0 (s2-gate-graft-advice
R1); nothing writes os.environ. Every repo,
queue and runner is under the test's temp roots, and every value is made up."""
import os
import re
import signal
import subprocess

import pytest

from claude_session import gate, land

from test_nw5_check_proof import box, digest, remake, run, seen  # noqa: F401

NRO, GRAFTS, BASE = "GIT_NO_REPLACE_OBJECTS", "GIT_GRAFT_FILE", "GIT_REPLACE_REF_BASE"
OBJECTS, ALTERNATES = "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES"
ADVICE = "GIT_ADVICE"   # s2-gate-graft-advice R1: the rule quiets the advice /dev/null brings
CONFIG = ("GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0", "GIT_CONFIG_PARAMETERS")


def hazards(box):
    """The nine hazards a caller can hold, each harmless to the test's own git calls."""
    alt = box.tmp / "alternates"
    alt.mkdir(exist_ok=True)
    grafts = box.tmp / "made-up-grafts"
    grafts.write_text("")
    return {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.abbrev",
            "GIT_CONFIG_VALUE_0": "12", "GIT_CONFIG_PARAMETERS": "'color.ui'='never'",
            BASE: "refs/made-up/", OBJECTS: str(box.path / ".git" / "objects"),
            ALTERNATES: str(alt), NRO: "0", GRAFTS: str(grafts), ADVICE: "1"}


def assert_sanitized(env):
    assert not {k for k in env if k in CONFIG or k in (BASE, OBJECTS, ALTERNATES)}, env
    assert (env.get(NRO), env.get(GRAFTS), env.get(ADVICE)) == ("1", os.devnull, "0")


def hold(monkeypatch, env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)


# ---- (a) one rule -------------------------------------------------------------------------

def test_the_rule_on_a_mapping(box):
    held = hazards(box)
    before = dict(held)
    barrier = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "remote.origin.pushurl",
               "GIT_CONFIG_VALUE_0": ""}
    out = land.sanitized_git_env({**held, "KEEP": "k"}, barrier)
    assert held == before
    assert out == {"KEEP": "k", **barrier, NRO: "1", GRAFTS: os.devnull, ADVICE: "0"}


@pytest.mark.parametrize("held", [{}, {ADVICE: "1"}, {ADVICE: "0"}, {ADVICE: ""}])
@pytest.mark.parametrize("kept", [None, {}, {ADVICE: "1"}])
def test_the_rule_quiets_the_advice_whatever_env_and_keep_hold(held, kept):
    """R1: GIT_ADVICE is 0 whatever the caller and `keep` hold, an inherited 1 included."""
    out = land.sanitized_git_env({"KEEP": "k", **held}, kept)
    assert out[ADVICE] == "0" and out["KEEP"] == "k"


def test_the_rules_callers_get_the_advice_setting(monkeypatch):
    """R1: set in `sanitized_git_env` alone; `git_env`, `bare_env` and `check_env` get it by
    the rule, an inherited GIT_ADVICE=1 included (`grant_env` is held above, by kind)."""
    import agentik_runner.land as runner
    assert runner.git_env({ADVICE: "1", "PATH": "/usr/bin:/bin"})[ADVICE] == "0"
    monkeypatch.setenv(ADVICE, "1")
    assert runner.git_env()[ADVICE] == "0"
    assert land.bare_env()[ADVICE] == "0"
    assert land.check_env(os.getcwd(), ())[ADVICE] == "0"
    assert land.PINNED == (NRO, GRAFTS)


def _git_version():
    out = subprocess.run(["git", "--version"], stdout=subprocess.PIPE,
                         universal_newlines=True).stdout
    m = re.search(r"(\d+)\.(\d+)", out)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def test_a_git_read_under_the_rule_writes_nothing_on_stderr(tmp_path):
    """A2: in a made-up repository, `git log -1` under the rule, `PATH` and `HOME` given, prints
    no graft advice: git reads GIT_ADVICE from 2.46 on."""
    if _git_version() < (2, 46):
        pytest.skip("git %d.%d is older than 2.46 and reads no GIT_ADVICE" % _git_version())
    home = tmp_path / "home"
    home.mkdir()
    repo = tmp_path / "made-up"
    env = dict(land.sanitized_git_env({}), PATH=os.environ.get("PATH", "/usr/bin:/bin"),
               HOME=str(home), GIT_CONFIG_NOSYSTEM="1")
    for args in (["init", "-q", str(repo)],
                 ["-C", str(repo), "-c", "user.name=made-up", "-c", "user.email=made-up@" +
                  "example.invalid", "commit", "-q", "--allow-empty", "-m", "one"]):
        subprocess.run(["git", *args], env=env, check=True, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    p = subprocess.run(["git", "-C", str(repo), "log", "-1", "--format=%s"], env=env,
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True)
    assert (p.returncode, p.stdout, p.stderr) == (0, "one\n", "")


@pytest.mark.parametrize("kind", ["check", "command", "land", "batch-merge", "publish"])
def test_every_job_kind_is_spawned_with_the_rule(box, kind):
    """The gate spawns every entry, whatever its kind, with `grant_env`."""
    command = {"check": [*gate.CHECK_JOB, str(box.tree)], "command": ["/bin/sh", "-c", "env"],
               "land": [*gate.LAND_JOB, str(box.path), "work", box.sha, str(box.message)],
               "batch-merge": [*gate.TRAIN_JOB, str(box.path), "work", box.sha,
                               str(box.message), "work2", box.sha, str(box.message)],
               "publish": [*gate.PUBLISH_CHECK, str(box.path), box.sha]}[kind]
    env = gate.grant_env({"id": "20261217-000000-0001", "command": command,
                          "env": {**hazards(box), "PATH": "/usr/bin:/bin"}})
    assert_sanitized(env)


def test_a_check_jobs_child(box, monkeypatch):
    remake(box)
    hold(monkeypatch, hazards(box))
    gid = box.check()
    assert_sanitized(seen(box, gid))
    rec = box.record(gid)["env"]
    assert (rec[NRO], rec[GRAFTS]) == (digest("1"), digest(os.devnull))


def test_a_command_jobs_child(box, monkeypatch):
    hold(monkeypatch, hazards(box))
    dump = box.out / "command.env"
    rc, out, err = run("gate", "run", str(box.path), "--", "/bin/sh", "-c", "env > %s" % dump)
    assert rc == 0, (out, err)
    assert_sanitized(dict(ln.split("=", 1) for ln in dump.read_text().splitlines() if "=" in ln))


def test_a_landings_child(box, monkeypatch):
    remake(box)
    hold(monkeypatch, hazards(box))
    rc, out, err = box.land("--fresh")
    assert rc == 0, err
    seen_files = sorted(box.out.glob("seen.*"))
    assert seen_files, err
    for path in seen_files:
        assert_sanitized(seen(box, path.name.split(".", 1)[1]))


def test_an_in_process_landing_leaves_os_environ_alone(box, monkeypatch):
    remake(box)
    hold(monkeypatch, hazards(box))
    before = dict(os.environ)
    old = signal.getsignal(signal.SIGTERM)
    try:
        code = land.main([str(box.path), "work", box.sha, str(box.message)])
    finally:
        signal.signal(signal.SIGTERM, old)
    assert code == 0
    assert dict(os.environ) == before
    seen_files = sorted(box.out.glob("seen.*"))
    assert seen_files
    for path in seen_files:
        env = dict(ln.split("=", 1) for ln in path.read_text().splitlines() if "=" in ln)
        assert_sanitized(env)
