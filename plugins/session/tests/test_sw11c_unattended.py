"""Row sw11c-session-unattended: four leads of wish-list row n626 against `unattended.py`.

n626a: `land`'s line names the repo it landed; a line naming another repo is no verdict on
this row. n626b: two rows sharing an id are refused at the plan, the id named. n626c: the land
job's `gate run --wait` gets the run's environment less the session id and the chain, so the
gate sends its result to no sitting. n626d: `--until`'s absolute form takes two-digit hours and
minutes only. Each test works in a temp folder through the `box` harness of test_unattended.py,
whose fake gate stands for the real one: no real gate job, no unattended run, no live state.
"""
import functools
import os

import pytest

from claude_session import gate, unattended
from test_unattended import OK, _land, _merge_on_green, box  # noqa: F401 - the fixture

SHA = "a" * 40
GID = "20261107T120000-7"


def _verdict(tmp_path, land: str, repo):
    log = tmp_path / "log"
    log.write_text(f"make check\n2489 passed\n{land}\n\ngate {GID}: exit 0 in 41 s\n")
    out = f"queued {GID} position 1\ngate {GID} /r: exit 0 in 0.7 min; log {log}\n"
    return unattended.verdict(0, out, SHA, repo)


# ---- n626a: the land line's repo ------------------------------------------------------------

def test_n626a_verdict_names_this_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _verdict(tmp_path, f"land repo: ok {SHA}, main readied", repo)[:2] == ("landed", None)
    assert _verdict(tmp_path, "land repo: red remove exit 1, the merge stands",
                    repo)[:2] == ("landed", "land-remove")
    assert _verdict(tmp_path, "land repo: red check exit 2", repo)[:2] == ("red", "land-check")
    for other in (f"land other: ok {SHA}, main readied",
                  "land other: red remove exit 1, the merge stands",
                  "land other: red check exit 2"):
        state, reason, rec = _verdict(tmp_path, other, repo)
        assert (state, reason) == ("red", "gate-unrun") and rec["land_line"] == other


def test_n626a_run_another_repos_line_is_unrun(box):                     # noqa: F811
    _merge_on_green(box)
    box.go([{"stream": "green.jsonl", "commit": True}], ["limit-row"], land=_land(box),
           gate=[{"verdict": "land other: ok {sha}, main readied", "exit": 0}])
    (row,), (g,) = box.kind("row"), box.kind("gate")
    assert (row["state"], row["reason"]) == ("red", "gate-unrun") and "resume" in row
    assert g["land_line"].startswith("land other: ok ")


# ---- n626b: one id, two rows ----------------------------------------------------------------

def test_n626b_shared_id_refused():
    q = unattended.read_queue("version: 1\nrows:\n  - id: a\n    packet: p\n  - id: b\n"
                              "  - id: a\n    packet: q\n")
    with pytest.raises(unattended.UnattendedError, match="queue: row id 'a' is in two rows"):
        unattended.plan(q, None, lambda _line: None)
    with pytest.raises(unattended.UnattendedError, match="row id 'a'"):
        unattended.plan(q, ["b"], lambda _line: None)     # refused whatever --rows keeps
    q = unattended.read_queue("version: 1\nrows:\n  - id: a\n  - id: b\n")
    assert [p["id"] for p in unattended.plan(q, None, lambda _line: None)] == ["a", "b"]


def test_n626b_run_refused(box):                                          # noqa: F811
    qf = box.repo / "relay" / "queue.yaml"
    text = qf.read_text()
    assert "- id: max-row" in text
    qf.write_text(text.replace("- id: max-row", "- id: green-row", 1))
    with pytest.raises(unattended.UnattendedError, match="row id 'green-row'"):
        box.go([], ["green-row"])
    assert not box.log.exists()                                         # no builder started


# ---- n626c: the land job's environment ------------------------------------------------------

def test_n626c_gate_env_drops_the_session(box, monkeypatch):             # noqa: F811
    envs = []

    def popen(argv, *a, **kw):
        if argv[:1] == [str(unattended.Path(__file__).parent / "fixtures" / "unattended" / "gate")]:
            envs.append(dict(kw.get("env") or {}))
        return unattended.subprocess.Popen(argv, *a, **kw)
    monkeypatch.setattr(unattended, "Fx", functools.partial(unattended.Fx, popen=popen))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "0b5e2c1a-1111-4222-8333-444455556666")
    monkeypatch.setenv(gate.CHAIN_VAR, "some-chain")
    monkeypatch.setenv("SW11C_KEPT", "1")
    _merge_on_green(box)
    box.go([{"stream": "green.jsonl", "commit": True}], ["limit-row"], land=_land(box), gate=[OK])
    (row,) = box.kind("row")
    assert row["state"] == "landed" and len(envs) == 1
    (env,) = envs
    assert "CLAUDE_CODE_SESSION_ID" not in env and gate.CHAIN_VAR not in env
    assert env["SW11C_KEPT"] == "1" and env["PATH"] == os.environ["PATH"]
    assert box.fx.env["CLAUDE_CODE_SESSION_ID"].startswith("0b5e2c1a")   # the run's own kept


# ---- n626d: two-digit hours and minutes -----------------------------------------------------

def test_n626d_until_two_digits():
    start = 1765000000.0
    assert unattended.until_at("2026-12-10T06:00", start) == unattended.time.mktime(
        (2026, 12, 10, 6, 0, 0, 0, 0, -1))
    for bad in ("2026-12-10T6:00", "2026-12-10T06:0", "2026-12-10T6:5", "2026-12-10T006:00"):
        with pytest.raises(unattended.UnattendedError, match="neither HH:MM"):
            unattended.until_at(bad, start)
    assert unattended.until_at("6:00", start) >= start                 # HH:MM keeps its reading
