"""Row 236, item 2: `AGENTIK_TEST_TIME_FACTOR` changes how long a test may wait and never what
it asserts, so two checks that differ in it alone prove the same. `land.env_digest` leaves it
out as it leaves out the job's mark and its grant, and `land.env_differs` never compares it, so
a record written with it, or before this rule, proves its tree; a typed value is treated so too.
No other name left the comparison. Every queue is under the test's temp roots."""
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


def test_two_records_that_differ_in_the_factor_alone_are_equal():
    was = land.env_digest({**OTHERS, gate.TIME_FACTOR: "6"})
    now = land.env_digest(OTHERS)
    assert was == now and land.env_differs(was, now) is None


def test_an_older_record_that_digests_the_factor_still_proves_its_tree():
    old = {**land.env_digest(OTHERS), gate.TIME_FACTOR: land._value_digest("3")}
    assert land.env_differs(old, land.env_digest(OTHERS)) is None
    assert land.env_differs(land.env_digest(OTHERS), old) is None
    assert land.env_differs(old, {**land.env_digest(OTHERS),
                                  gate.TIME_FACTOR: land._value_digest("4")}) is None


def test_every_other_name_is_still_compared():
    was = land.env_digest(OTHERS)
    for name in sorted(OTHERS):
        now = land.env_digest({**OTHERS, name: OTHERS[name] + "x"})
        assert land.env_differs(was, now) == name, name
        gone = land.env_digest({k: v for k, v in OTHERS.items() if k != name})
        assert land.env_differs(was, gone) == name, name


def test_a_check_run_under_a_typed_factor_is_kept_without_it(box, monkeypatch):
    monkeypatch.setenv(gate.TIME_FACTOR, "6")
    gid = box.check()
    assert gate.TIME_FACTOR not in box.record(gid)["env"]
    monkeypatch.delenv(gate.TIME_FACTOR)
    rc, out, err = run("gate", "run", str(box.tree), "--check")
    assert (rc, out.splitlines()[0]) == (0, f"kept {gid}"), err
    monkeypatch.setenv(gate.TIME_FACTOR, "4")
    rc, out, err = run("gate", "run", str(box.tree), "--check")
    assert (rc, out.splitlines()[0]) == (0, f"kept {gid}"), err


def test_a_check_run_under_another_name_is_not_kept(box, monkeypatch):
    monkeypatch.setenv("AGENTIK_TEST_TIME", "6")
    box.check()
    monkeypatch.delenv("AGENTIK_TEST_TIME")
    rc, out, err = run("gate", "run", str(box.tree), "--check")
    assert rc == 0 and out.splitlines()[0].startswith("queued"), (out, err)
