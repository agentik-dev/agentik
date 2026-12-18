"""s2-live-wiring-settle-landing, the owner's ruling on update 19, Part 1.2 (a): one rule,
`sanitized_git_env`, for the children of every gate job kind (`--check`, a command, `land`,
`batch-merge`, `publish`): git's inherited config variables go (the push barrier's pairs aside),
GIT_REPLACE_REF_BASE, GIT_OBJECT_DIRECTORY and GIT_ALTERNATE_OBJECT_DIRECTORIES go,
GIT_NO_REPLACE_OBJECTS is 1 and GIT_GRAFT_FILE /dev/null; nothing writes os.environ. Every repo,
queue and runner is under the test's temp roots, and every value is made up."""
import os
import signal

import pytest

from claude_session import gate, land

from test_nw5_check_proof import box, digest, remake, run, seen  # noqa: F401

NRO, GRAFTS, BASE = "GIT_NO_REPLACE_OBJECTS", "GIT_GRAFT_FILE", "GIT_REPLACE_REF_BASE"
OBJECTS, ALTERNATES = "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES"
CONFIG = ("GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0", "GIT_CONFIG_PARAMETERS")


def hazards(box):
    """The eight hazards a caller can hold, each harmless to the test's own git calls."""
    alt = box.tmp / "alternates"
    alt.mkdir(exist_ok=True)
    grafts = box.tmp / "made-up-grafts"
    grafts.write_text("")
    return {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.abbrev",
            "GIT_CONFIG_VALUE_0": "12", "GIT_CONFIG_PARAMETERS": "'color.ui'='never'",
            BASE: "refs/made-up/", OBJECTS: str(box.path / ".git" / "objects"),
            ALTERNATES: str(alt), NRO: "0", GRAFTS: str(grafts)}


def assert_sanitized(env):
    assert not {k for k in env if k in CONFIG or k in (BASE, OBJECTS, ALTERNATES)}, env
    assert (env.get(NRO), env.get(GRAFTS)) == ("1", os.devnull)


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
    assert out == {"KEEP": "k", **barrier, NRO: "1", GRAFTS: os.devnull}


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
