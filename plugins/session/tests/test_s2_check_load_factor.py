"""Row 236, item 1: where the gate starts a check (`--check`, a landing, a train, publish's
check) and the caller set no `AGENTIK_TEST_TIME_FACTOR`, it sets one from the judged load it
has just read against the ceiling: 3 at or under it, 4 over it or where the load was not read.
A typed factor of at least 1 stands, any other typed value counts as unset (review 1, F3);
any other job gets none. The result names the factor and the load. Every
queue and runner is under the test's temp roots; the clock and the load are passed in."""
import pytest

from claude_session import gate

from test_gate import ENV, World


def fx(w: World, loads, **over):
    return w.fx(idle=0, loads=loads, load=lambda: 0.0, cores=lambda: 16, **over)


def check_job(w: World, form="check", env=ENV):
    words = {"check": [*gate.CHECK_JOB, str(w.repo)],
             "land": [*gate.LAND_JOB, str(w.repo), "b", "a" * 40, "m"],
             "publish": [*gate.PUBLISH_CHECK, str(w.repo), "a" * 40]}[form]
    return gate.enqueue(w.root, str(w.repo), [*gate.self_argv(), *words], env, [], 5400, "",
                        None, w.t)


def ran(w: World):
    assert len(w.spawned) == 1
    return w.spawned[0][1]["env"]


@pytest.mark.parametrize("load,factor", [(12.0, 3), (0.5, 3), (12.5, 4), (40.0, 4)])
def test_the_factor_follows_the_judged_load_against_the_ceiling(tmp_path, load, factor):
    w = World(tmp_path)
    e = check_job(w)
    gate.serve(w.root, fx(w, lambda: (load, 1.0, 1.0)))
    assert ran(w)[gate.TIME_FACTOR] == str(factor)
    assert w.result(e["id"])["time_factor"] == {"value": factor, "load": load, "ceiling": 12.0,
                                                "set": "gate"}


def test_a_load_not_read_gives_the_higher_factor(tmp_path):
    w = World(tmp_path)
    e = check_job(w)

    def broken():
        raise OSError("no load")
    gate.serve(w.root, fx(w, broken))
    assert ran(w)[gate.TIME_FACTOR] == "4"
    assert w.result(e["id"])["time_factor"] == {"value": 4, "load": None, "ceiling": 12.0,
                                                "set": "gate"}


@pytest.mark.parametrize("form", ["land", "publish"])
def test_a_landing_and_publish_s_check_get_it_too(tmp_path, form):
    w = World(tmp_path)
    e = check_job(w, form)
    gate.serve(w.root, fx(w, lambda: (20.0, 1.0, 1.0)))
    assert ran(w)[gate.TIME_FACTOR] == "4"
    assert w.result(e["id"])["time_factor"]["value"] == 4


def test_a_typed_factor_stands_and_the_result_says_so(tmp_path):
    w = World(tmp_path)
    e = check_job(w, env={**ENV, gate.TIME_FACTOR: "6"})
    gate.serve(w.root, fx(w, lambda: (40.0, 1.0, 1.0)))
    assert ran(w)[gate.TIME_FACTOR] == "6"
    assert w.result(e["id"])["time_factor"] == {"value": "6", "load": 40.0, "ceiling": 12.0,
                                                "set": "caller"}


def test_another_job_gets_no_factor_and_its_result_names_none(tmp_path):
    w = World(tmp_path)
    e = w.put()
    gate.serve(w.root, fx(w, lambda: (40.0, 1.0, 1.0)))
    assert gate.TIME_FACTOR not in ran(w)
    assert "time_factor" not in w.result(e["id"])


def test_the_log_names_the_factor_and_the_load(tmp_path):
    w = World(tmp_path)
    e = check_job(w)
    gate.serve(w.root, fx(w, lambda: (20.0, 1.0, 1.0)))
    text = (gate.entry_dir(w.root, e["id"]) / "log").read_text()
    assert f"{gate.TIME_FACTOR}=4" in text and "20.0" in text and "12.0" in text


@pytest.mark.parametrize("typed", ["", "0", "-1", "0.5", "abc", "inf", "nan"])
def test_a_typed_value_that_is_no_factor_counts_as_unset(tmp_path, typed):
    """Review 1, F3: a value `_timing.scaled` would not take is no factor, so the gate sets its
    own, and the log's line says the typed one was not a factor."""
    w = World(tmp_path)
    e = check_job(w, env={**ENV, gate.TIME_FACTOR: typed})
    gate.serve(w.root, fx(w, lambda: (40.0, 1.0, 1.0)))
    assert ran(w)[gate.TIME_FACTOR] == "4"
    assert w.result(e["id"])["time_factor"] == {"value": 4, "load": 40.0, "ceiling": 12.0,
                                                "set": "gate", "typed": typed}
    line = next(ln for ln in (gate.entry_dir(w.root, e["id"]) / "log").read_text().splitlines()
                if f"{gate.TIME_FACTOR}=4" in ln)
    assert line.endswith(f"; the typed {typed!r} was not a factor"), line


@pytest.mark.parametrize("typed", ["1", "2.5", "4", "50"])
def test_a_typed_factor_of_at_least_1_stands(tmp_path, typed):
    w = World(tmp_path)
    e = check_job(w, env={**ENV, gate.TIME_FACTOR: typed})
    gate.serve(w.root, fx(w, lambda: (40.0, 1.0, 1.0)))
    assert ran(w)[gate.TIME_FACTOR] == typed
    assert w.result(e["id"])["time_factor"]["set"] == "caller"
    assert "not a factor" not in (gate.entry_dir(w.root, e["id"]) / "log").read_text()
