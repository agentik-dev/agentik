"""p1b change 3: a --check job's default wall follows its own history and the load at start (a
multiple of the median green of the same repo key and command kind, scaled by the load per core,
between a floor and a ceiling), an explicit --wall wins, and a job cut at its wall says in its
result line how far check-affected got (jobs 7765 and 7784 of hq session 2026-12-13-9)."""
import os
from pathlib import Path

import pytest

from claude_session import cli, gate
from test_fw2 import plant


def job(where="/w"):
    """A --check job's own command: the runner's argv, `gate run --check --in-job`, the
    worktree (the form `check_worktree` reads)."""
    return [*gate.self_argv(), *gate.CHECK_JOB, where]


@pytest.fixture
def state(tmp_path, monkeypatch):
    from claude_session import resolver
    monkeypatch.setattr(gate, "spawn_serve", lambda root, popen=None: False)
    root = resolver.state_dir(os.environ)
    assert str(root).startswith(str(tmp_path.parents[2])) or "/.local/state/" not in str(root), root
    return root


def greens(state, key, *seconds, at=200):
    for n, s in enumerate(seconds, 1):
        plant(state, at + n, seconds=float(s), key=key, command=job())


CFG = {"wall": 5400}


def test_no_history_is_the_configured_wall(state):
    wall, why = gate.check_wall(state, job(), "k", CFG, load=0.0, cores=16)
    assert wall == 5400 and "no estimate" in why


def test_the_wall_is_a_multiple_of_the_median_green(state):
    greens(state, "k", 3120, 3000, 4200)                      # median 3120 s, 52 min
    wall, why = gate.check_wall(state, job(), "k", CFG, load=0.0, cores=16)
    assert wall == 2 * 3120
    assert "median" in why and "52.0 min" in why


def test_the_load_at_start_scales_the_wall(state):
    greens(state, "k", 3120, 3120, 3120)
    idle, _ = gate.check_wall(state, job(), "k", CFG, load=0.0, cores=16)
    busy, why = gate.check_wall(state, job(), "k", CFG, load=8.0, cores=16)
    assert busy == round(idle * 1.5) and "load 8.0" in why


def test_floor_and_ceiling_bound_it_and_are_configurable(state):
    """Row p1b-check-guards P9: the floor is never below 5400 s or the configured wall; a
    configured floor only raises it."""
    greens(state, "k", 60, 60, 60)
    assert gate.CHECK_WALL_FLOOR == gate.WALL == 5400
    assert gate.check_wall(state, job(), "k", CFG, load=0.0, cores=16)[0] == 5400
    greens(state, "j", 9000, 9000, 9000, at=210)
    assert gate.check_wall(state, job(), "j", CFG, 0.0, 16)[0] == gate.CHECK_WALL_CEILING
    cfg = dict(CFG, check_wall_floor=600, check_wall_ceiling=7200, check_wall_factor=3)
    assert gate.check_wall(state, job(), "k", cfg, 0.0, 16)[0] == 5400
    assert gate.check_wall(state, job(), "j", cfg, 0.0, 16)[0] == 7200
    cfg = dict(cfg, check_wall_floor=6000)
    assert gate.check_wall(state, job(), "k", cfg, 0.0, 16)[0] == 6000
    assert gate.check_wall(state, job(), "k", dict(cfg, wall=6600), 0.0, 16)[0] == 6600


def test_a_bimodal_history_never_computes_a_full_check_below_5400(state):
    """Row p1b-check-guards P9 (review B9): three short checks after two full ones gave a
    median of 300 s and a wall of 1800 s, which cut the next 52-minute check."""
    greens(state, "k", 3120, 3120, 300, 300, 300)
    wall, why = gate.check_wall(state, job(), "k", CFG, load=0.0, cores=16)
    assert wall >= 5400 and wall == 5400, why
    busy = gate.check_wall(state, job(), "k", CFG, load=32.0, cores=16)[0]
    assert busy >= 5400


def test_a_huge_factor_is_the_ceiling_not_an_overflow(state):
    """Row p1b-check-guards N3: a factor of 1e308 raised OverflowError from round()."""
    greens(state, "k", 3120, 3120, 3120)
    for factor in (1e308, float("inf")):
        wall, _why = gate.check_wall(state, job(), "k", dict(CFG, check_wall_factor=factor),
                                     load=8.0, cores=16)
        assert type(wall) is int and wall == gate.CHECK_WALL_CEILING


def test_another_repos_or_another_commands_greens_do_not_count(state):
    greens(state, "other", 3120, 3120, 3120)
    for n in range(3):
        plant(state, 300 + n, seconds=3120.0, key="k", command=["true"])
    assert gate.check_wall(state, job(), "k", CFG, 0.0, 16)[0] == 5400


def test_the_cli_default_for_a_check_follows_its_history(state, monkeypatch,
                                                                      tmp_path):
    monkeypatch.setattr(gate, "_load_avg", lambda: 0.0)
    monkeypatch.setattr(os, "cpu_count", lambda: 16)
    (tmp_path / "repo").mkdir()
    repo = str(tmp_path / "repo")
    key = gate.repo_key(os.path.realpath(repo))
    greens(state, key, 3120, 3120, 3120)
    assert gate.repo_key(os.path.realpath(repo)) == key
    assert cli._gate_wall(os.environ, state, job(repo), repo) == 6240
    assert cli._gate_wall(os.environ) == 5400                 # a job not a check: unchanged


def test_a_wall_cut_says_how_far_check_affected_got(state):
    gid = plant(state, 400, exit=124, cut=gate.CUT_WALL, seconds=5400.0)
    log = gate.entry_dir(state, gid) / "log"
    body = ["session", "check-affected: run 10/12 harness", "x" * 200]
    body += ["check-affected: run 11/12 gamma"] + ["gamma test line %d" % i
                                                     for i in range(5000)]
    log.write_text("\n".join(body) + "\n")
    import json
    line = gate.wait_line(json.loads(gate.result_path(state, gid).read_text()))
    assert "reached check-affected: run 11/12 gamma; " in line


def test_a_green_or_a_red_not_cut_says_nothing_of_reach(state):
    gid = plant(state, 401, exit=2, seconds=60.0)
    (gate.entry_dir(state, gid) / "log").write_text("check-affected: run 1/12 commons\n")
    import json
    assert "reached" not in gate.wait_line(json.loads(gate.result_path(state, gid).read_text()))


def test_only_greens_of_the_check_jobs_own_form_count(state):
    """3 full checks of 52 min and 5 greens each of two components' checks and a
    hand `make check`, all of command kind `make check`: the wall follows the 3."""
    greens(state, "k", 3120, 3120, 3120)
    for n, command in enumerate((["make", "-C", "plugins/session", "check"],
                                 ["make", "-C", "plugins/spec", "check"], ["make", "check"])):
        for i in range(5):
            plant(state, 300 + 10 * n + i, seconds=600.0, key="k", command=command)
    wall, why = gate.check_wall(state, job(), "k", CFG, load=0.0, cores=16)
    assert wall == 2 * 3120 and "3 greens" in why
    assert gate.check_wall(state, ["make", "check"], "k", CFG, 0.0, 16)[0] == 5400


def user_gate(tmp_path, text):
    """An environment whose user layer's `gate:` section is `text`."""
    f = tmp_path / "home" / ".claude" / "agentik" / "profiles.yaml"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("gate:\n" + text)
    return {"HOME": str(tmp_path / "home")}


def test_a_clamped_wall_is_an_int_that_enqueue_takes(state, tmp_path):
    """A float bound gave a float wall, and enqueue refused every check at it."""
    greens(state, "k", 60, 60, 60)
    greens(state, "j", 9000, 9000, 9000, at=210)
    cfg = dict(CFG, check_wall_floor=6000.0, check_wall_ceiling=7200.0, check_wall_factor=1.5)
    for key, want in (("k", 6000), ("j", 7200)):
        wall = gate.check_wall(state, job(), key, cfg, 0.0, 16)[0]
        assert type(wall) is int and wall == want
    (tmp_path / "repo").mkdir()
    gate.enqueue(state, str(tmp_path / "repo"), ["true"], {}, [], wall, "", None, 0.0)


def test_the_resolver_takes_whole_seconds_alone_and_says_so(tmp_path):
    from claude_session import resolver
    env = user_gate(tmp_path, "  check_wall_floor: 1800.0\n  check_wall_ceiling: 7200\n"
                              "  check_wall_factor: 1.5\n")
    said = []
    cfg = resolver.gate_config(env, said.append)
    assert "check_wall_floor" not in cfg and cfg["check_wall_ceiling"] == 7200
    assert cfg["check_wall_factor"] == 1.5
    assert said == ["gate: check_wall_floor is no positive whole number of seconds; "
                    "the default stands"]
    said.clear()
    cfg = resolver.gate_config(user_gate(tmp_path, "  check_wall_ceiling: true\n"
                                                   "  check_wall_factor: 0\n"), said.append)
    assert not {"check_wall_ceiling", "check_wall_factor"} & set(cfg)
    assert len(said) == 2 and "check_wall_ceiling is no positive whole number" in said[0]


def test_a_floor_above_the_ceiling_is_a_config_error(tmp_path):
    from claude_session import resolver
    assert resolver.CHECK_WALL_BOUNDS == (gate.CHECK_WALL_FLOOR, gate.CHECK_WALL_CEILING)
    said = []
    cfg = resolver.gate_config(user_gate(tmp_path, "  check_wall_floor: 7200\n"
                                                   "  check_wall_ceiling: 3600\n"), said.append)
    assert not {"check_wall_floor", "check_wall_ceiling"} & set(cfg)
    assert said == ["gate: check_wall_floor 7200 is above check_wall_ceiling 3600; "
                    "both defaults stand"]
    said.clear()
    cfg = resolver.gate_config(user_gate(tmp_path, "  check_wall_ceiling: 900\n"), said.append)
    assert "check_wall_ceiling" not in cfg and "above check_wall_ceiling 900" in said[0]


def test_a_load_that_cannot_be_read_is_load_0(state, monkeypatch, tmp_path):
    def unread():
        raise OSError("getloadavg failed")
    monkeypatch.setattr(gate, "_load_avg", unread)
    monkeypatch.setattr(os, "cpu_count", lambda: 16)
    (tmp_path / "repo").mkdir()
    repo = str(tmp_path / "repo")
    greens(state, gate.repo_key(os.path.realpath(repo)), 3120, 3120, 3120)
    assert cli._gate_wall(os.environ, state, job(repo), repo) == 6240
    assert "load 0.0 (unread)" in gate.check_wall(state, job(repo), gate.repo_key(
        os.path.realpath(repo)), CFG)[1]


def test_the_resolver_keeps_no_floor_below_5400(tmp_path):
    """Row p1b-check-guards P9: a configured floor below a full check's least wall is refused."""
    from claude_session import resolver
    said = []
    cfg = resolver.gate_config(user_gate(tmp_path, "  check_wall_floor: 1800\n"), said.append)
    assert "check_wall_floor" not in cfg
    assert said == ["gate: check_wall_floor 1800 is below 5400 s, a full check's least wall; "
                    "the default stands"]
    said.clear()
    cfg = resolver.gate_config(user_gate(tmp_path, "  check_wall_floor: 6000\n"), said.append)
    assert cfg["check_wall_floor"] == 6000 and said == []


def test_the_resolver_bounds_the_factor(tmp_path):
    """Row p1b-check-guards N3: a factor of 1e308 passed the resolver and overflowed."""
    from claude_session import resolver
    said = []
    for text in ("1e308", "101", ".inf"):
        cfg = resolver.gate_config(user_gate(tmp_path, "  check_wall_factor: %s\n" % text),
                                   said.append)
        assert "check_wall_factor" not in cfg, text
    assert len(said) == 3 and all("check_wall_factor" in line for line in said), said
    assert resolver.gate_config(user_gate(tmp_path, "  check_wall_factor: 100\n"),
                                said.append)["check_wall_factor"] == 100


# R7 (review 1's B3 and note 11): no stored result makes `gate run --check` raise or lengthens
# a limit; any error of the estimate gives a full check's default.

def raw(state, n, text, key="k"):
    """A green of the check's form whose `seconds` is the JSON text given (a number that
    json.dumps cannot write: NaN, Infinity, a whole number too large for a float)."""
    gid = plant(state, n, seconds=1.0, key=key, command=job())
    p = gate.result_path(state, gid)
    doc = p.read_text().replace('"seconds": 1.0', '"seconds": %s' % text)
    assert text in doc
    p.write_text(doc)


def test_a_seconds_too_large_for_a_float_is_skipped_not_raised(state, monkeypatch, tmp_path):
    """Probe 61: one result of another repo with seconds 10**400 raised OverflowError before
    the job was queued; probes 31 and 32 the same through check_wall and key_estimates."""
    (tmp_path / "repo").mkdir()
    repo = str(tmp_path / "repo")
    key = gate.repo_key(os.path.realpath(repo))
    raw(state, 900, "1" + "0" * 400, key="some-other-repo")
    assert cli._gate_wall(os.environ, state, job(repo), repo) == 5400
    greens(state, key, 3120, 3120, 3120)
    monkeypatch.setattr(os, "cpu_count", lambda: 16)
    assert cli._gate_wall(os.environ, state, job(repo), repo) == 6240
    assert gate.check_wall(state, job(), key, CFG, 0.0, 16)[0] == 6240
    assert "some-other-repo" not in gate.key_estimates(state, job())


@pytest.mark.parametrize("text", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_a_seconds_that_is_not_finite_is_skipped(state, text):
    """Probe 20 (note 11): three greens of NaN or Infinity gave the ceiling, 14400 s."""
    for n in range(3):
        raw(state, 300 + n, text)
    wall, why = gate.check_wall(state, job(), "k", CFG, 0.0, 16)
    assert wall == 5400 and "no estimate" in why
    greens(state, "k", 3120, 3120, 3120, at=310)
    assert gate.check_wall(state, job(), "k", CFG, 0.0, 16)[0] == 6240


def test_any_error_of_the_estimate_gives_a_full_checks_default(state, monkeypatch, tmp_path):
    (tmp_path / "repo").mkdir()
    repo = str(tmp_path / "repo")

    def broken(*_a, **_k):
        raise RuntimeError("an estimate that fails")
    monkeypatch.setattr(gate, "key_estimates", broken)
    assert cli._gate_wall(os.environ, state, job(repo), repo) == 5400


# R8 (review 1's note 1): a full check queued without --wall never gets a wall below 5400 s, at
# any length of history, none included; a gate.wall set below 5400 does not lower it.

def test_a_configured_wall_below_5400_never_lowers_a_full_check(state):
    """Probes 02 and 04: no history, and two greens, with a configured wall of 1800."""
    low = {"wall": 1800}
    assert gate.check_wall(state, job(), "none", low, 0.0, 16)[0] == 5400
    greens(state, "two", 3120, 3120)
    assert gate.check_wall(state, job(), "two", low, 0.0, 16)[0] == 5400
    greens(state, "short", 60, 60, 60, at=210)     # mutant G1a: no constant 5400 in the floor
    assert gate.check_wall(state, job(), "short", low, 0.0, 16)[0] == 5400
    greens(state, "long", 3120, 3120, 3120, at=220)
    assert gate.check_wall(state, job(), "long", low, 0.0, 16)[0] == 6240


def test_a_configured_wall_above_5400_holds_with_or_without_history(state):
    high = {"wall": 9000}
    assert gate.check_wall(state, job(), "none", high, 0.0, 16)[0] == 9000
    greens(state, "short", 60, 60, 60)
    assert gate.check_wall(state, job(), "short", high, 0.0, 16)[0] == 9000


def test_the_cli_default_for_a_check_is_never_below_5400(state, monkeypatch, tmp_path):
    """Probe 50: gate.wall 1800 in the user layer, no history; a job that is no check keeps
    the configured wall, as on main."""
    monkeypatch.setattr(os, "cpu_count", lambda: 16)
    (tmp_path / "repo").mkdir()
    repo = str(tmp_path / "repo")
    env = dict(os.environ, **user_gate(tmp_path, "  wall: 1800\n"))
    assert cli._gate_wall(env, state, job(repo), repo) == 5400
    assert cli._gate_wall(env) == 1800

    def broken(*_a, **_k):
        raise RuntimeError("an estimate that fails")
    monkeypatch.setattr(gate, "key_estimates", broken)
    assert cli._gate_wall(env, state, job(repo), repo) == 5400


# R9 (a), review 1's note 2, mutant G7: the wall a check gets through `gate run --check`'s own
# path, read from the queued entry; no job runs.

@pytest.fixture
def queued(tmp_path, monkeypatch):
    """test_nw5_check_proof's box, with no runner: a `gate run --check` only queues."""
    from claude_session import land
    from test_nw5_check_proof import DROP, EIGHT, Box
    cfg = tmp_path / "gitconfig"
    cfg.write_text("[user]\n\tname = t\n\temail = t@" + "example.invalid\n"
                   "[commit]\n\tgpgsign = false\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    for name in EIGHT + (DROP, land.FRESH):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(gate, "spawn_serve", lambda root, popen=None: False)
    monkeypatch.setattr(os, "cpu_count", lambda: 16)
    return Box(tmp_path)


def queued_wall(box, *extra):
    from test_nw5_check_proof import run
    rc, out, err = run("gate", "run", str(box.tree), "--check", "--fresh", *extra)
    assert rc == 0, err
    gid = out.split()[1]
    entry = [e for e in gate.entries(box.root) if e.get("id") == gid]
    assert len(entry) == 1 and not gate.result_path(box.root, gid).exists(), (out, entry)
    return entry[0]["wall"]


def test_gate_run_check_queues_the_wall_its_history_gives(queued):
    greens(queued.root, gate.repo_key(os.path.realpath(str(queued.tree))), 3120, 3120, 3120)
    assert queued_wall(queued) == 6240


def test_gate_run_check_under_a_low_gate_wall_queues_5400_and_a_hand_wall_wins(queued):
    f = Path(os.environ["HOME"]) / ".claude" / "agentik" / "profiles.yaml"
    assert f.read_text().splitlines()[0] == "gate:" or "\ngate:\n" in f.read_text()
    f.write_text(f.read_text().rstrip("\n") + "\n  wall: 1800\n")
    assert queued_wall(queued) == 5400
    gate.drop(queued.root, gate.entries(queued.root)[0]["id"])
    assert queued_wall(queued, "--wall", "1800") == 1800


# R9 (b), review 1's note 9: how far the check got is the whole line wherever it falls against
# a chunk boundary of the backwards read.

@pytest.mark.parametrize("back", [-19, -2, -1, 0, 1, 2, 19, 20, 40])
def test_reached_is_the_whole_line_across_a_chunk_boundary(state, back):
    """Probe 70: a line starting 1 to about 19 bytes before a MiB boundary counted from the
    log's end came back cut, `check-affected: run 11`."""
    line = b"check-affected: run 11/12 gamma\n"
    back += gate.REACHED_CHUNK
    gid = plant(state, 1000, exit=124, cut=gate.CUT_WALL, seconds=5400.0)
    log = gate.entry_dir(state, gid) / "log"
    log.write_bytes(b"first line\n" + line + b"x" * (back - len(line) - 1) + b"\n")
    import json
    got = gate.reached_text(json.loads(gate.result_path(state, gid).read_text()))
    assert got == "check-affected: run 11/12 gamma", back


def test_reached_takes_no_mid_line_text_that_a_chunk_boundary_starts(state):
    """A chunk starts at the reader's choice, not at a line's: text that only looks like the
    line, in the middle of another, is not taken for it."""
    gid = plant(state, 1001, exit=124, cut=gate.CUT_WALL, seconds=5400.0)
    fake = b"check-affected: run 99/99 bogus\n"
    last = fake + b"y" * (gate.REACHED_CHUNK - len(fake) - 1) + b"\n"
    log = gate.entry_dir(state, gid) / "log"
    log.write_bytes(b"first line\ncheck-affected: run 11/12 gamma\nnoise " + last)
    import json
    got = gate.reached_text(json.loads(gate.result_path(state, gid).read_text()))
    assert got == "check-affected: run 11/12 gamma"
