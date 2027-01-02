"""Row 236, item 2, and review 1's F4: `AGENTIK_TEST_TIME_FACTOR` lengthens a test's own time
bounds, and some tests assert such a bound, so a factor proves the same as the landing's own only
where it is at most `gate.FACTOR_LOADED` or reads as the default. `land.env_digest` leaves such a
factor out as it leaves out the job's mark and its grant; a higher one is digested and compared.
An older record holds a digest of whatever was typed: 3 and 4 still prove, any other is
compared. No other name left the comparison. Every queue is under the test's temp roots."""
import pytest

from claude_session import gate, land

from test_nw5_check_proof import box, run  # noqa: F401  (box is a fixture)

OTHERS = {"PATH": "/bin", "HOME": "/h", "AGENTIK_OTHER": "1", "AGENTIK_TEST_TIME": "2",
          "TEST_TIME_FACTOR": "3", "AGENTIK_TEST_TIME_FACTORS": "4", "GOFLAGS": "-x",
          "PYTEST_ADDOPTS": "-q", "LANG": "C", "PWD": "/w"}
LEFT_OUT = {gate.JOB_MARK: "g", **{k: "1" for k in gate.GRANT_ENV}, gate.TIME_FACTOR: "4"}


def test_the_digest_leaves_out_the_factor_the_mark_and_the_grant_alone():
    assert gate.TIME_FACTOR == "AGENTIK_TEST_TIME_FACTOR"
    assert set(land.env_digest({**OTHERS, **LEFT_OUT})) == set(OTHERS)
    assert set(land.commit_digest({**OTHERS, **LEFT_OUT})) == set(OTHERS) - {"PWD"}


@pytest.mark.parametrize("value", ["3", "4", "1", "2.5", "4.0", "", "0", "-1", "0.5", "abc",
                                   "inf", "nan"])
def test_a_factor_at_most_the_loaded_one_or_read_as_the_default_is_left_out(value):
    was = land.env_digest({**OTHERS, gate.TIME_FACTOR: value})
    now = land.env_digest(OTHERS)
    assert was == now and land.env_differs(was, now) is None


@pytest.mark.parametrize("value", ["4.5", "5", "6", "50", "1e3"])
def test_a_higher_factor_is_kept_and_compared(value):
    was = land.env_digest({**OTHERS, gate.TIME_FACTOR: value})
    assert was[gate.TIME_FACTOR] == land._value_digest(value)
    for now in (land.env_digest(OTHERS), land.env_digest({**OTHERS, gate.TIME_FACTOR: "3"})):
        assert land.env_differs(was, now) == gate.TIME_FACTOR
        assert land.env_differs(now, was) == gate.TIME_FACTOR
    assert land.env_differs(was, land.env_digest({**OTHERS, gate.TIME_FACTOR: value})) is None


@pytest.mark.parametrize("value", ["3", "4"])
def test_an_older_record_that_digests_3_or_4_still_proves_its_tree(value):
    old = {**land.env_digest(OTHERS), gate.TIME_FACTOR: land._value_digest(value)}
    assert land.env_differs(old, land.env_digest(OTHERS)) is None
    assert land.env_differs(land.env_digest(OTHERS), old) is None
    assert land.env_differs(old, {**land.env_digest(OTHERS),
                                  gate.TIME_FACTOR: land._value_digest("3")}) is None


@pytest.mark.parametrize("value", ["1", "2", "", "abc", "50"])
def test_an_older_record_that_digests_any_other_is_compared(value):
    old = {**land.env_digest(OTHERS), gate.TIME_FACTOR: land._value_digest(value)}
    assert land.env_differs(old, land.env_digest(OTHERS)) == gate.TIME_FACTOR
    assert land.env_differs(land.env_digest(OTHERS), old) == gate.TIME_FACTOR


def test_every_other_name_is_still_compared():
    was = land.env_digest(OTHERS)
    for name in sorted(OTHERS):
        now = land.env_digest({**OTHERS, name: OTHERS[name] + "x"})
        assert land.env_differs(was, now) == name, name
        gone = land.env_digest({k: v for k, v in OTHERS.items() if k != name})
        assert land.env_differs(was, gone) == name, name


def test_a_check_run_under_a_typed_4_is_kept_without_it(box, monkeypatch):
    monkeypatch.setenv(gate.TIME_FACTOR, "4")
    gid = box.check()
    assert gate.TIME_FACTOR not in box.record(gid)["env"]
    monkeypatch.delenv(gate.TIME_FACTOR)
    rc, out, err = run("gate", "run", str(box.tree), "--check")
    assert (rc, out.splitlines()[0]) == (0, f"kept {gid}"), err
    monkeypatch.setenv(gate.TIME_FACTOR, "3")
    rc, out, err = run("gate", "run", str(box.tree), "--check")
    assert (rc, out.splitlines()[0]) == (0, f"kept {gid}"), err


def test_a_check_run_under_a_typed_50_proves_nothing_at_3(box, monkeypatch):
    monkeypatch.setenv(gate.TIME_FACTOR, "50")
    gid = box.check()
    assert gate.TIME_FACTOR in box.record(gid)["env"]
    monkeypatch.setenv(gate.TIME_FACTOR, "3")
    rc, out, err = run("gate", "run", str(box.tree), "--check")
    assert rc == 0 and out.splitlines()[0].startswith("queued"), (out, err)


def test_a_check_run_under_another_name_is_not_kept(box, monkeypatch):
    monkeypatch.setenv("AGENTIK_TEST_TIME", "6")
    box.check()
    monkeypatch.delenv("AGENTIK_TEST_TIME")
    rc, out, err = run("gate", "run", str(box.tree), "--check")
    assert rc == 0 and out.splitlines()[0].startswith("queued"), (out, err)
