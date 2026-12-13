"""Packet hw8-reclaim-print: `machine reclaim --dry-run` names each row's cleanup and its exact
command, and `gate.reclaim_unattended`, empty as shipped, names the cleanups the owner
unlocks. Each test builds its world in a temp folder on the fake probe of test_hw3_machine;
nothing here runs a cleanup's command, reads the live state or sizes a live folder."""
import io
import json
import os
import shlex
import time
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from claude_session import cli, machine, resolver
from test_hw3_machine import _repo, mac_probe

OLD = 15 * 86400


def _world(tmp_path):
    """One old gate result and one new, a Go cache on its own volume, a merged clean
    worktree, an unmerged one, a dirty one and a transcripts folder."""
    now = time.time()
    gate = tmp_path / "state" / "example-tool" / "gate"
    old, new = gate / "20260101-000000-1", gate / "20260101-000000-2"
    for d in (old, new):
        d.mkdir(parents=True)
        (d / "log").write_bytes(b"x" * 4096)
    for p in (old / "log", old):
        os.utime(p, (now - OLD, now - OLD))
    transcripts = tmp_path / "claude" / "projects"
    transcripts.mkdir(parents=True)
    cache = tmp_path / "cache" / "go-build"
    cache.mkdir(parents=True)
    repo, wts = _repo(tmp_path)
    roots = {"gate": str(gate), "gocache": str(cache), "home": str(tmp_path),
             "repos": [str(repo)], "transcripts": str(transcripts)}
    return {"now": now, "gate": gate, "old": old, "new": new, "cache": cache, "repo": repo,
            "wts": wts, "transcripts": transcripts, "roots": roots}


def _probe(tmp_path, now):
    return mac_probe(gocache=str(tmp_path / "cache" / "go-build"), real=("git",), now=now,
                     du=(tmp_path, {"projects": 2 * 1024 ** 2}))


def _rows(tmp_path, w):
    rows = machine.consumers(w["roots"], probe=_probe(tmp_path, w["now"]), cleanups=True)
    return {os.path.basename(r["path"]): r for r in rows}


# ---- C1: a name ----------------------------------------------------------------------------

def test_c1_names(tmp_path):
    assert machine.CLEANUPS == ("gate-results", "go-cache", "merged-worktree")
    assert machine.KINDS == ("auto", "idle", "person")
    by = _rows(tmp_path, _world(tmp_path))
    assert by["gate"]["cleanup"] == "gate-results" and by["gate"]["kind"] == "auto"
    assert by["go-build"]["cleanup"] == "go-cache" and by["go-build"]["kind"] == "idle"
    assert by["landed"]["cleanup"] == "merged-worktree" and by["landed"]["kind"] == "idle"
    for name in ("ahead", "dirty", "projects"):
        assert by[name]["kind"] == "person" and by[name]["cleanup"] is None, name


def test_c1_names_stay_off_the_rows_unasked(tmp_path):
    w = _world(tmp_path)
    rows = machine.consumers(w["roots"], probe=_probe(tmp_path, w["now"]))
    assert rows and all(set(r) == {"path", "gb", "kind", "what"} for r in rows)


# ---- C2: the command -----------------------------------------------------------------------

def test_c2_commands(tmp_path):
    w = _world(tmp_path)
    by = _rows(tmp_path, w)
    assert by["gate"]["commands"] == [["rm", "-rf", str(w["old"])]]
    assert by["go-build"]["commands"] == [["go", "clean", "-cache"]]
    assert by["landed"]["commands"] == [["git", "-C", str(w["repo"]), "worktree", "remove",
                                         str(w["wts"] / "landed")]]
    assert "--force" not in by["landed"]["commands"][0]
    for name in ("ahead", "dirty", "projects"):
        assert by[name]["commands"] == [], name


# ---- C3: the key ---------------------------------------------------------------------------

@pytest.fixture
def layers(tmp_path):
    home, repo = tmp_path / "home", tmp_path / "repo"
    home.mkdir()
    repo.mkdir()
    env = {"HOME": str(home), "XDG_STATE_HOME": str(tmp_path / "xdg")}

    def put(layer, text):
        path = {"user": home / ".claude/agentik/profiles.yaml",
                "repo": repo / ".claude/agentik/config.yaml"}[layer]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return env, put


def test_c3_key(layers):
    env, put = layers
    assert resolver.GATE_DEFAULTS["reclaim_unattended"] == []
    assert resolver.gate_config(env)["reclaim_unattended"] == []
    put("repo", "gate:\n  reclaim_unattended: [gate-results]\n")
    assert resolver.gate_config(env)["reclaim_unattended"] == []
    put("user", "gate:\n  reclaim_unattended: [gate-results]\n")
    assert resolver.gate_config(env)["reclaim_unattended"] == ["gate-results"]
    put("user", "gate:\n  reclaim_unattended: [merged-worktree, go-cache, go-cache]\n")
    assert resolver.gate_config(env)["reclaim_unattended"] == ["merged-worktree", "go-cache"]
    for bad in ("[person]", "[x]", "gate-results", "[1]", "[go-cache, idle]"):
        put("user", f"gate:\n  reclaim_unattended: {bad}\n")
        said = []
        g = resolver.gate_config(env, log=said.append)
        assert g["reclaim_unattended"] == [], bad
        assert len(said) == 1 and "reclaim_unattended" in said[0], (bad, said)
    put("user", "gate:\n  wall: 77\n")
    resolver.gate_config(env)["reclaim_unattended"].append("go-cache")
    assert resolver.gate_config(env)["reclaim_unattended"] == []  # review 1 F5: not shared
    assert resolver.GATE_DEFAULTS["reclaim_unattended"] == []


def test_c3_key_shows_in_config():
    from claude_session import plug
    assert "reclaim_unattended" in plug.GATE_KEYS
    assert plug.TYPES["gate.reclaim_unattended"] == "list"


# ---- C4: the predicate ---------------------------------------------------------------------

def test_c4_predicate():
    every = list(machine.CLEANUPS)
    person = {"kind": "person", "cleanup": None, "commands": []}
    assert machine.unattended(person, every) is False
    odd = {"kind": "person", "cleanup": "gate-results", "commands": [["rm", "-rf", "/x"]]}
    assert machine.unattended(odd, every) is False
    row = {"kind": "auto", "cleanup": "gate-results", "commands": [["rm", "-rf", "/x"]]}
    assert machine.unattended(row, []) is False
    assert machine.unattended(row, ["go-cache"]) is False
    assert machine.unattended(row, ["gate-results"]) is True
    assert machine.unattended({"kind": "idle", "cleanup": "go-cache"}, every) is True
    assert machine.unattended({"kind": "idle", "cleanup": "x"}, ["x"]) is False


# ---- C5 and C6: the verb -------------------------------------------------------------------

def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            rc = cli.main(list(argv))
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else 1
    return rc, out.getvalue(), err.getvalue()


@pytest.fixture
def verb(tmp_path, monkeypatch):
    # review 1 F1: the world's paths need quoting (a space, a quote, a leading dash), so a
    # `run:` line built by a plain join differs from `shlex.join`'s
    base = tmp_path / "-odd it's" / "st ate"
    base.mkdir(parents=True)
    w = _world(base)
    home = tmp_path / "home"
    (home / ".claude" / "agentik").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    probes = []

    def probe():
        probes.append(_probe(base, w["now"]))
        return probes[-1]
    monkeypatch.setattr(machine, "default_probe", probe)
    monkeypatch.setattr(cli, "_machine_roots", lambda env, root: dict(w["roots"]))

    def key(text):
        (home / ".claude" / "agentik" / "profiles.yaml").write_text(
            f"gate:\n  reclaim_unattended: {text}\n")
    w.update(key=key, probes=probes)
    return w


def test_c5_print(verb):
    rc, plain, err = run("machine", "reclaim", "--dry-run")
    assert rc == 0, err
    lines = plain.splitlines()
    assert lines[0].startswith("auto: 1, ")
    assert lines[-2] == "unlocked to run unattended: none"
    assert lines[-1].startswith("would free: ") and lines[-1].endswith(
        " GB (auto and idle); a dry run, nothing removed")
    assert "    cleanup: gate-results; unattended: no" in lines
    verb["key"]("[gate-results, merged-worktree]")
    rc, out, err = run("machine", "reclaim", "--dry-run")
    assert rc == 0, err
    lines = out.splitlines()
    assert lines[0] == plain.splitlines()[0]
    i = lines.index("    cleanup: gate-results; unattended: yes")
    argv = ["rm", "-rf", str(verb["old"])]
    assert shlex.join(argv) != " ".join(argv) and shlex.split(lines[i + 1][9:]) == argv
    assert lines[i + 1] == "    run: " + shlex.join(argv)
    assert lines[i - 1].startswith("  ~/state/example-tool/gate ")
    i = lines.index("    cleanup: go-cache; unattended: no")
    assert lines[i + 1] == "    run: go clean -cache"
    i = lines.index("    cleanup: merged-worktree; unattended: yes")
    argv = ["git", "-C", str(verb["repo"]), "worktree", "remove", str(verb["wts"] / "landed")]
    assert shlex.join(argv) != " ".join(argv) and shlex.split(lines[i + 1][9:]) == argv
    assert lines[i + 1] == "    run: " + shlex.join(argv)
    assert lines.count("    cleanup: none; never removed") == 3      # ahead, dirty, transcripts
    assert lines[-2] == "unlocked to run unattended: gate-results, merged-worktree"
    assert lines[-1] == plain.splitlines()[-1]
    rc, out, _ = run("machine", "reclaim", "--dry-run", "--json")
    doc = json.loads(out)
    assert rc == 0 and doc["unlocked"] == ["gate-results", "merged-worktree"]
    by = {os.path.basename(r["path"]): r for r in doc["consumers"]}
    assert by["gate"]["unattended"] is True and by["gate"]["commands"] == [
        ["rm", "-rf", str(verb["old"])]]
    assert by["go-build"]["unattended"] is False and by["go-build"]["cleanup"] == "go-cache"
    assert by["dirty"]["unattended"] is False and by["dirty"]["cleanup"] is None
    assert by["dirty"]["commands"] == []


def test_c5_print_a_bad_key_is_none(verb):
    verb["key"]("[person]")
    rc, out, err = run("machine", "reclaim", "--dry-run")
    assert rc == 0 and out.splitlines()[-2] == "unlocked to run unattended: none"
    assert "reclaim_unattended" in err


def test_c6_nothing_runs(verb, monkeypatch):
    """hw10 R1 replaces the pin's `not built`: `reclaim` without `--dry-run` queues the
    reclaim job and runs no cleanup itself."""
    from claude_session import gate
    monkeypatch.setattr(gate, "spawn_serve", lambda root, popen=None: True)
    monkeypatch.delenv(gate.JOB_MARK, raising=False)
    verb["key"]("[gate-results, go-cache, merged-worktree]")
    rc, out, err = run("machine", "reclaim")
    assert rc == 0 and out.splitlines()[-1].startswith("queued ") and "not built" not in err
    for argv in (("machine", "reclaim", "--dry-run"), ("machine", "reclaim", "--dry-run", "--json")):
        rc, _, err = run(*argv)
        assert rc == 0, err
    for p in (verb["old"], verb["new"], verb["cache"], verb["transcripts"],
              verb["wts"] / "landed", verb["wts"] / "ahead", verb["wts"] / "dirty"):
        assert p.exists(), p
    calls = [c[0] for pr in verb["probes"] for c in pr.calls]
    assert calls
    assert not [c for c in calls if c[0] in ("rm", "go") or "remove" in c], calls


# ---- F12 (hw3-machine review 1): a symlink in the gate folder is not a result ---------------

def test_f12_a_linked_gate_id_is_not_followed(tmp_path):
    now = time.time()
    gate, outside = tmp_path / "gate", tmp_path / "outside"
    gate.mkdir()
    outside.mkdir()
    (outside / "big").write_bytes(b"x" * (3 * 1024 ** 2))
    for p in (outside / "big", outside):
        os.utime(p, (now - OLD, now - OLD))
    (gate / "20200101-000000-1").symlink_to(outside, target_is_directory=True)
    rows = machine.consumers({"gate": str(gate)}, probe=_probe(tmp_path, now), cleanups=True)
    assert rows[0]["what"] == "0 gate results past 14 days" and rows[0]["gb"] == 0.0
    assert rows[0]["commands"] == []
    assert (outside / "big").exists()


# ---- C7: the words -------------------------------------------------------------------------

def test_c7_words():
    rc, out, _ = run("machine", "reclaim", "--help")
    assert rc == 0 and "gate.reclaim_unattended lists the cleanups the owner" in " ".join(
        out.split())
    skill = (Path(__file__).resolve().parents[1] / "plugin" / "skills" / "machine"
             / "SKILL.md").read_text()
    assert "its command, never yours to run" in skill and len(skill.encode()) < 1200
