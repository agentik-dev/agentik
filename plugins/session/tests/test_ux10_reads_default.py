"""Packet ux10-reads-default: `report`, `line list` and `gate status` lead with what matters now.

R1: `report` with no arguments shows the last 7 days, `--all` the whole ledger, and its project
column the repo's base name (the ledger's `repo`, else the cut name as before). R2: `line list`
prints open lines only, every state but closed; `--closed` adds the closed ones. R3: `gate
status`'s lines print the repo's base name, the label, the state in words and the age, an exit
as a word, the raw id kept on the line; `--json` is unchanged.

Every state is under the per-test temp roots (conftest); no test starts a `claude` or a `make`.
"""
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone

from claude_session import cli, gate, ledger, lines, resolver


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            rc = cli.main(list(argv))
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else 1
    return rc, out.getvalue(), err.getvalue()


def _ago(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")


def _ledger():
    state = resolver.state_dir(os.environ)
    ledger.append(state, {"session": "olderaaa-0001", "ended": _ago(30), "turns": 1,
                          "project": "-Users-someone-code-old-thing", "repo": None})
    ledger.append(state, {"session": "neweraaa-0002", "ended": _ago(1), "turns": 2,
                          "project": "-Users-someone-code-agentik-widget-deep-folder",
                          "repo": "/tmp/somewhere/very/long/path/to/agentik-widget"})
    ledger.append(state, {"session": "nrepoaaa-0003", "ended": _ago(2), "turns": 3,
                          "project": "-Users-someone-code-agentik-the-cut-name-folder"})


# ---- R1: report ---------------------------------------------------------------

def test_r1_report_defaults_to_the_last_seven_days():
    _ledger()
    rc, out, _ = run("report")
    assert rc == 0
    assert "neweraaa" in out and "nrepoaaa" in out and "olderaaa" not in out
    assert "--all" in out


def test_r1_report_all_shows_the_whole_ledger():
    _ledger()
    rc, out, _ = run("report", "--all")
    assert rc == 0 and "neweraaa" in out and "olderaaa" in out


def test_r1_report_json_follows_the_same_window():
    _ledger()
    rc, out, _ = run("report", "--json")
    assert rc == 0 and [r["session"] for r in json.loads(out)] == ["neweraaa-0002",
                                                                   "nrepoaaa-0003"]
    rc, out, _ = run("report", "--json", "--all")
    assert rc == 0 and len(json.loads(out)) == 3


def test_r1_report_since_still_names_its_own_day():
    _ledger()
    rc, out, _ = run("report", "--since", _ago(40)[:10])
    assert rc == 0 and "olderaaa" in out
    rc, _, err = run("report", "--since", _ago(40)[:10], "--all")
    assert rc == 2 and "--all" in err


def test_r1_report_project_is_the_repo_base_name():
    _ledger()
    rc, out, _ = run("report", "--all")
    row = next(x for x in out.splitlines() if "neweraaa" in x)
    assert " agentik-widget " in row and "deep-folder" not in row
    row = next(x for x in out.splitlines() if "nrepoaaa" in x)
    assert "agentik-the-cut-name-folder"[-24:] in row      # no repo: the cut name, as before


def test_r1_report_empty_window_names_all():
    state = resolver.state_dir(os.environ)
    ledger.append(state, {"session": "olderaaa-0001", "ended": _ago(30), "turns": 1})
    rc, _, err = run("report")
    assert rc == 2 and "--all" in err


# ---- R2: line list ------------------------------------------------------------

STATES = ("waiting", "taken", "printed", "opened", "set aside", "closed as done")


def _listing(monkeypatch, tmp_path):
    def item(i, st):
        return {"id": f"line-{i}", "state": st, "from": str(tmp_path / "sender"),
                "to": str(tmp_path), "head": f"head {st}"}
    got = {"checkout": str(tmp_path),
           "to": [item(i, st) for i, st in enumerate(STATES)],
           "sent": [item(10 + i, st) for i, st in enumerate(STATES)]}
    monkeypatch.setattr(lines, "here", lambda env: str(tmp_path))
    monkeypatch.setattr(lines, "own_checkout", lambda start: str(tmp_path))
    monkeypatch.setattr(lines, "listing", lambda root, t: got)
    return got


def test_r2_line_list_shows_open_lines_only(monkeypatch, tmp_path):
    _listing(monkeypatch, tmp_path)
    rc, out, _ = run("line", "list")
    assert rc == 0
    for st in STATES[:-1]:
        assert f"head {st}" in out
    assert "head closed as done" not in out and "closed as done" not in out
    assert "--closed" in out


def test_r2_line_list_closed_adds_the_closed(monkeypatch, tmp_path):
    _listing(monkeypatch, tmp_path)
    rc, out, _ = run("line", "list", "--closed")
    assert rc == 0
    for st in STATES:
        assert f"head {st}" in out
    assert out.count("  closed as done  ") == 2


def test_r2_line_list_json_is_unchanged(monkeypatch, tmp_path):
    got = _listing(monkeypatch, tmp_path)
    rc, out, _ = run("line", "list", "--json")
    assert rc == 0 and json.loads(out) == got


# ---- R3: gate status ----------------------------------------------------------

NOW = 1_800_000_000.0
IDS = {k: f"20270115-0800{i:02d}-{100 + i}" for i, k in
       enumerate(("run", "queue", "green", "red", "dropped", "cut"))}


def _result(root, gid, **kw):
    p = gate.result_path(root, gid)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"id": gid, "ended": NOW - 7200, **kw}))


def _queue(root):
    done = []
    for k, ex, cut, extra in (("green", 0, None, {"chain": "c1", "label": "row-green"}),
                              ("red", 2, None, {}),
                              ("dropped", 130, gate.CUT_CALLER, {"dropped": True}),
                              ("cut", 124, gate.CUT_WALL, {})):
        _result(root, IDS[k], exit=ex, cut=cut, **extra)
        done.append({"id": IDS[k], "repo": f"/tmp/x/worktrees/{k}-wt", "exit": ex,
                     "seconds": 540.0, "cut": cut, "load": None, "beside": None,
                     "dirty": None, "head": None, "land": None})
    return {"running": [{"id": IDS["run"], "repo": "/tmp/x/agentik-widget/", "label": "row-a",
                         "since": NOW - 180, "seconds": 180.0, "caller": None, "queued": None}],
            "queued": [{"id": IDS["queue"], "repo": "/tmp/x/agentik-gadget", "position": 1,
                        "lock": None, "label": "row-b", "key": "k", "wait": "lock /l",
                        "caller": None, "queued": NOW - 300}],
            "done": done, "runner": {"pid": 4242, "since": NOW - 3600}}


def test_r3_gate_status_lines_in_words(tmp_path):
    st = _queue(tmp_path)
    got = gate.status_lines(st, {IDS["run"]: 540.0}, now=NOW, root=tmp_path)
    run_, queue, green, red, dropped, cut, runner = got
    assert run_.startswith("running agentik-widget row-a, for 3m") and "est 9.0 min" in run_
    assert queue.startswith("queued agentik-gadget row-b, position 1, waits on lock /l, for 5m")
    assert green.startswith("green green-wt row-green, took 9 min, 2h ago")
    assert red.startswith("red 2 red-wt, took 9 min, 2h ago")
    assert dropped.startswith("dropped dropped-wt, ")
    assert cut.startswith("cut cut-wt, ")
    for k, line in zip(IDS, got):
        assert line.endswith(f"; id {IDS[k]}")              # the raw id, for `gate wait`
        assert "/tmp/x" not in line and "exit" not in line
    assert runner.startswith("runner: pid 4242")


def test_r3_gate_status_json_is_unchanged(tmp_path):
    st = _queue(tmp_path)
    before = json.dumps(st, sort_keys=True)
    gate.status_lines(st, {}, now=NOW, root=tmp_path)
    assert json.dumps(st, sort_keys=True) == before
    assert set(st["done"][0]) == {*gate.DONE_KEYS, "head", "land"}


def test_r3_gate_status_without_a_root_still_reads(tmp_path):
    st = _queue(tmp_path)
    got = gate.status_lines(st)
    assert got[2].startswith("green green-wt, took 9 min") and got[2].endswith(
        f"; id {IDS['green']}")
