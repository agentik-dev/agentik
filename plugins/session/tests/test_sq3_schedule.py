"""Packet sq3-schedule (hq design/36 section 3 C): `agentik session schedule [--json]`, a read
that prints each login's balance of Fable and Opus, who spent it, the gate's queue and a word
for each tree; the prompt line gains the gap. Every file is made up under the test's temp
state root, the clock and the time zone are passed in, and the rows tool is a stub on a temp
PATH. No test reads the live state root or starts a runner."""
import json
import os
import re
import shutil
import stat
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from claude_session import admission, cli, config, gate, hooks, ledger, meter, resolver, rules

UTC = timezone.utc
NOW = datetime(2026, 11, 26, 7, 30, tzinfo=UTC)
WEEK = datetime(2026, 11, 30, 21, 0, tzinfo=UTC)          # the login's seven-day reset
KEY = "2026-11-30T21:00Z"
GONE = "2026-11-20T21:00Z"                                # a login whose reset has passed
LONE = "2026-12-01T09:00Z"                                # a login with one reading
SA, SB, SL = "sq3-sess-aaaa-0001", "sq3-sess-bbbb-0002", "sq3-sess-live-0003"


def schedule():
    from claude_session import schedule as s
    return s


def iso(t):
    return t.astimezone(UTC).isoformat(timespec="seconds")


def zulu(t):
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def at(day, h, m=0):
    return datetime(2026, 11, day, h, m, tzinfo=UTC)


def reading(t, pct, sid=SA, week=WEEK):
    return {"ts": iso(t), "session": sid, "kind": "reading",
            "rateLimits": [{"kind": "seven_day", "percentUsed": pct, "resetsAt": zulu(week)}]}


def spend(t, sid, key=KEY, **usd):
    return {"ts": iso(t), "session": sid, "kind": "spend", "account": key, "spend": usd}


def state():
    return config.state_dir(os.environ)


def adm():
    d = admission.directory(os.environ)
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_ledger(rows, name=admission.LEDGER):
    (adm() / name).write_text("".join(json.dumps(r) + "\n" for r in rows))


def entry(P7=44.0, fable=29.1, opus=14.9, **kw):
    mx = {"points": {"fable": fable, "opus": opus, "sonnet": 0.4, "haiku": 0.0},
          "budgets": {"fable": 50.0, "opus": 50.0}} if fable is not None else None
    e = {"P7": P7, "week_resets": iso(WEEK), **kw}
    return {**e, "mix": mx} if mx else e


def write_band(accounts, current=KEY):
    b = {**accounts[current], "accounts": accounts, "sessions": {}}
    (adm() / admission.BAND).write_text(json.dumps(b))
    return b


def user_mix():
    p = resolver._user_file(os.environ)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("defaults:\n  admission:\n    mix:\n      shares:\n        fable: 1\n"
                 "        opus: 1\n")


def session_dir(sid):
    d = state() / "sessions" / sid
    d.mkdir(parents=True, exist_ok=True)
    return d


def session_rows(rows):
    p = ledger.path(state())
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))


def tree_row(sid, repo, profile="orchestrator", ended=NOW - timedelta(days=1)):
    return {"session": sid, "repo": str(repo), "profile": profile, "ended": iso(ended)}


STUB = """#!/bin/sh
[ "$1" = rows ] && [ "$2" = --json ] || exit 2
[ -f rows.exit ] && exit "$(cat rows.exit)"
cat rows.json
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    """os.environ with PATH at a temp bin holding the rows tool's stub, then the system's."""
    b = tmp_path / "bin"
    b.mkdir()
    s = b / "agentik-decisions"
    s.write_text(STUB)
    s.chmod(s.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{b}:/usr/bin:/bin")
    return os.environ


def tree(tmp_path, name, rows=None, exit=None):
    d = tmp_path / "x" / name
    d.mkdir(parents=True, exist_ok=True)
    if rows is not None:
        (d / "rows.json").write_text(json.dumps({"schema": "agentik.rows/1", "ok": True,
                                                 "rows": rows}))
    if exit is not None:
        (d / "rows.exit").write_text(str(exit))
    return d


def row(name, state="briefed", level="S2", waits=(), cut=None, gate=None, nxt=None,
        record=None, ruling=None):
    """A row in the rows tool's own shape (`agentik decisions rows --json`), made-up names."""
    return {"row": name, "repo": "tool-a", "level": level, "from": "design/9 item 1",
            "depends_on": [], "waits": list(waits), "state": state, "stale": [],
            "branch": name, "worktree": f"/tmp/x/tool-a/.claude/worktrees/{name}",
            "tip": "0" * 40, "dirty": 0, "past": 0, "record": record, "head": "00000000",
            "gate": gate, "ruling": ruling, "owed": 0, "cut": cut,
            "next": {"text": nxt or "", "command": None}}


def gather(env):
    return schedule().gather(env, NOW, UTC)


def text(d):
    return "\n".join(schedule().lines(d))


# ---- line 1: the verb, both forms, an empty root ----------------------------------------------

def test_sq3_1_both_forms_exit_0_on_an_empty_root(env, capsys):
    assert cli.main(["schedule"]) == 0
    out = capsys.readouterr().out
    assert "advice" in out.splitlines()[0]
    for part in ("balance", "spent", "queue", "trees"):
        assert re.search(rf"^{part}\b", out, re.M), part
    assert cli.main(["schedule", "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["schema"] == "agentik.session.schedule/1" and d["ok"] is True and d["advice"] is True
    assert {"logins", "balance", "spent", "queue", "trees"} <= set(d)


# ---- lines 2 and 3: the balance and the rate ---------------------------------------------------

def balance_files():
    write_ledger([reading(at(26, 5, 56), 35.0), reading(at(26, 6, 40), 40.0),   # S6: inside the hour
                  reading(at(26, 7, 20), 44.0),
                  reading(at(26, 7, 0), 12.0, sid=SB, week=datetime(2026, 12, 1, 9, 0, tzinfo=UTC))])
    return write_band({KEY: entry(), GONE: entry(P7=90.0), LONE: entry(P7=12.0, fable=None)})


def test_sq3_2_balance_points_gap_rate_and_end(env):
    balance_files()
    d = gather(env)
    lo = {x["key"]: x for x in d["logins"]}[KEY]
    assert lo["used"] == 44.0 and lo["of"] == 100
    assert lo["points"]["fable"] == 29.1 and lo["points"]["opus"] == 14.9
    assert lo["budgets"] == {"fable": 50.0, "opus": 50.0}
    assert lo["gap"] == pytest.approx(14.2) and lo["rate"] == 6.4
    assert lo["end"] == "2026-11-26T16:05+00:00"
    assert lo["points"]["sonnet"] == 0.4                     # in the JSON alone
    line = next(x for x in schedule().lines(d) if KEY in x)
    assert "44 of 100" in line and "fable 29 of 50, opus 15 of 50, fable +14" in line
    assert "6.4 an hour" in line and "16:05" in line and "sonnet" not in line


def test_sq3_3_no_reading_no_rate_no_family_split_and_past_the_reset(env):
    balance_files()
    d = gather(env)
    by = {x["key"]: x for x in d["logins"]}
    assert by[GONE]["state"] == "no reading" and by[GONE]["used"] is None
    assert by[GONE]["rate"] is None and by[GONE]["end"] is None
    assert by[LONE]["state"] == "no rate" and by[LONE]["rate"] is None and by[LONE]["end"] is None
    assert by[LONE]["split"] == "no family split" and by[LONE]["points"] is None
    t = text(d)
    assert f"{GONE}: no reading" in t and "no rate" in t and "no family split" in t
    # a rate that ends the week after its reset: said, with no time
    write_ledger([reading(at(26, 5, 0), 1.0), reading(at(26, 7, 20), 2.0)])
    write_band({KEY: entry(P7=2.0)})
    lo = gather(env)["logins"][0]
    assert lo["after_reset"] is True and lo["end"] is None
    assert "the week resets first" in text(gather(env))


# ---- line 4: the Mac's line ---------------------------------------------------------------------

@pytest.mark.parametrize("gap,word", [(3.5, "opus next"), (-3.5, "fable next"), (3.0, "even"),
                                      (-3.0, "even"), (0.0, "even")])
def test_sq3_4_the_macs_line_from_the_newest_readings_login(env, gap, word):
    write_ledger([reading(at(26, 7, 0), 30.0, sid=SB, week=datetime(2026, 12, 1, 9, 0, tzinfo=UTC)),
                  reading(at(26, 7, 20), 44.0)])
    write_band({KEY: entry(fable=20.0 + gap, opus=20.0), LONE: entry(fable=40.0, opus=1.0)})
    b = gather(env)["balance"]
    assert b["login"] == KEY and b["word"] == word
    assert f"balance: {word}" in text(gather(env))


# ---- lines 5 and 6: who spent it ----------------------------------------------------------------

USAGE = {"input_tokens": 100000, "output_tokens": 10000, "cache_creation_input_tokens": 0,
         "cache_read_input_tokens": 0}
BIG = {"input_tokens": 1000000, "output_tokens": 0, "cache_creation_input_tokens": 0,
       "cache_read_input_tokens": 0}


def spent_files(tmp_path):
    user_mix()
    ta, tb = tree(tmp_path, "tree-a"), tree(tmp_path, "tree-b")
    session_rows([tree_row(SA, ta)])
    sb = session_dir(SB)
    (sb / "request.json").write_text(json.dumps({"cwd": str(tb)}))
    sa = session_dir(SA)
    (sa / "meter-state.json").write_text(json.dumps({
        "own": {"by": {"fable": [1000000, 0, 0, 0], "opus": [1000000, 0, 0, 0]}},
        "builders": {"b1": {"by": {"opus": [1000000, 0, 0, 0]}}}}))
    write_ledger([
        reading(at(26, 5, 56), 35.0), reading(at(26, 7, 20), 44.0),
        spend(at(25, 12), SA, fable=3.0, opus=1.0),
        spend(at(26, 6), SA, fable=5.0, opus=2.0),
        spend(at(26, 7), SA, fable=6.0, opus=2.5),
        spend(at(24, 10), SB, opus=2.0),
        {"ts": iso(at(25, 9)), "session": SB, "kind": "spawn", "agentId": "ag-old",
         "model": "claude-opus-test", "tool_use_id": "tu-old"},
        {"ts": iso(at(25, 10)), "session": SB, "kind": "done", "agentId": "ag-old",
         "tool_use_id": "tu-old", "usage": BIG},
        {"ts": iso(at(26, 7, 5)), "session": SB, "kind": "spawn", "agentId": "ag-new",
         "model": "claude-opus-test", "tool_use_id": "tu-new"},
        {"ts": iso(at(26, 7, 8)), "session": SB, "kind": "done", "agentId": "ag-new",
         "tool_use_id": "tu-new", "usage": USAGE},
        spend(at(26, 7, 10), SB, opus=4.0, fable=1.0),
    ])
    # the week's base is older than the ledger: mix.json's carry of SA's line
    (adm() / admission.MIX_FILE).write_text(json.dumps({KEY: {
        "week": iso(WEEK), "drops": [], "last": {},
        "spend": {SA: [[iso(at(23, 20)), {"fable": 1.0, "opus": 0.5}]]}}}))
    write_band({KEY: entry()})
    return ta, tb


def priced(usage, prices):
    return sum(usage[k] * prices[p] for k, p in zip(meter.SPEND, meter.PRICE)) / 1e6


def test_sq3_5_spent_by_tree_window_and_family(env, tmp_path):
    ta, tb = spent_files(tmp_path)
    m = rules.mix(resolver.user_mix(env))
    w, prices = m["weights"], m["prices"]
    d = gather(env)
    trees = {t["tree"]: t for t in d["spent"]["trees"]}
    a, b = trees[str(ta)], trees[str(tb)]
    want_a = {"hour": {"fable": 1.0, "opus": 0.5}, "today": {"fable": 3.0, "opus": 1.5},
              "week": {"fable": 5.0, "opus": 2.0}}
    want_b = {"hour": {"fable": 1.0, "opus": 2.0}, "today": {"fable": 1.0, "opus": 2.0},
              "week": {"fable": 1.0, "opus": 4.0}}
    counted = {"fable": 6.0, "opus": 6.0}                    # each session's week, summed
    scale = 44.0 / sum(w[f] * x for f, x in counted.items())
    own = meter.spend({"own": {"by": {"opus": [1000000, 0, 0, 0]}}}, prices)["opus"]
    helpers = meter.spend({"builders": {"b1": {"by": {"opus": [1000000, 0, 0, 0]}}}}, prices)["opus"]
    new, old = priced(USAGE, prices["opus"]), priced(BIG, prices["opus"])
    for win in ("hour", "today", "week"):
        for t, want in ((a, want_a), (b, want_b)):
            got = t["windows"][win]
            assert got["usd"] == pytest.approx(want[win]), (win, t["tree"])
            for f in ("fable", "opus"):
                assert got["points"][f] == pytest.approx(want[win][f] * w[f] * scale)
            assert got["opus_per_fable"] == pytest.approx(want[win]["opus"] / want[win]["fable"])
        # tree-a's meter state: fable all its own, opus half its helper's
        ha = a["windows"][win]
        assert ha["helpers"].get("fable", 0.0) == pytest.approx(0.0)
        assert ha["helpers"]["opus"] == pytest.approx(want_a[win]["opus"] * helpers / (own + helpers))
        assert ha["coordinator"]["opus"] == pytest.approx(want_a[win]["opus"] * own / (own + helpers))
        # tree-b's done lines: a helper whole at its end, the coordinator never below 0
        hb = b["windows"][win]
        h = new + (old if win == "week" else 0.0)
        assert hb["helpers"]["opus"] == pytest.approx(h)
        assert hb["coordinator"]["opus"] == pytest.approx(max(0.0, want_b[win]["opus"] - h))
        assert hb["coordinator"]["fable"] == pytest.approx(1.0)
    assert d["spent"]["weight"] == w["fable"]
    assert f"{w['fable']:.2f}" in text(d)


def test_sq3_6_one_copy_of_the_weights_and_mix_off(env, tmp_path, monkeypatch):
    ta, _ = spent_files(tmp_path)
    monkeypatch.setattr(rules, "MIX_WEIGHTS", {"fable": 4.0})
    d = gather(env)
    a = {t["tree"]: t for t in d["spent"]["trees"]}[str(ta)]
    scale = 44.0 / (4.0 * 6.0 + 6.0)
    assert a["windows"]["hour"]["points"]["fable"] == pytest.approx(1.0 * 4.0 * scale)
    assert a["windows"]["hour"]["points"]["opus"] == pytest.approx(0.5 * scale)
    assert d["spent"]["weight"] == 4.0 and "4.00" in text(d)
    resolver._user_file(os.environ).unlink()
    d = gather(env)
    assert d["spent"]["mix"] == "off" and d["spent"]["trees"] == []
    assert re.search(r"^spent: mix off", text(d), re.M)


# ---- line 7: the queue --------------------------------------------------------------------------

def queue_files(monkeypatch):
    root = state()
    q = gate.gate_dir(root) / "queue"
    q.mkdir(parents=True, exist_ok=True)
    t0 = NOW.timestamp()

    def put(gid, repo, key, label):
        e = {"id": gid, "repo": f"/tmp/x/{repo}", "command": ["make", "check"], "env": {},
             "locks": [], "wall": 5400, "label": label, "caller": None, "queued": t0 - 600,
             "key": key, "key_name": repo, "chain": None}
        (q / f"{gid}.json").write_text(json.dumps(e))
    put("20261126-070000-11", "tree-a", "key-a", "a1")
    put("20261126-070100-12", "tree-a", "key-a", "a2")
    put("20261126-070200-13", "tree-b", "key-b", "b1")
    (gate.gate_dir(root) / "runner.json").write_text(json.dumps(
        {"pid": 4242, "since": t0 - 900, "running": [{"id": "20261126-070000-11", "pgid": 4242}]}))
    monkeypatch.setattr(gate, "_alive", lambda pid: pid == 4242)

    def result(gid, key, seconds, **kw):
        d = gate.entry_dir(root, gid)
        d.mkdir(parents=True, exist_ok=True)
        (d / "result.json").write_text(json.dumps({
            "id": gid, "repo": "/tmp/x/" + ("tree-a" if key == "key-a" else "tree-b"),
            "exit": 0, "seconds": seconds, "cut": None, "key": key,
            "command": ["make", "check"], "ended": t0 - 3600, **kw}))
    result("20261125-100000-1", "key-a", 600.0)
    result("20261125-110000-2", "key-a", 900.0, load_held=120.0, load_most=13.5)
    result("20261125-120000-3", "key-a", 1200.0)
    result("20261125-130000-4", "key-b", 300.0)
    result("20261125-140000-5", "key-b", 400.0)
    (gate.gate_dir(root) / gate.HOLDS).write_text(json.dumps(
        {"20261126-070200-13": {"what": "load", "since": t0 - 300,
                                "load_held": 300.0, "load_most": 14.25}}))


def test_sq3_7_the_queue_by_repo_drain_and_holds(env, monkeypatch):
    queue_files(monkeypatch)
    d = gather(env)
    by = {r["repo"]: r for r in d["queue"]["repos"]}
    a, b = by["tree-a"], by["tree-b"]
    assert (a["running"], a["queued"], b["running"], b["queued"]) == (1, 1, 0, 1)
    assert a["median_s"] == 900.0 and a["drain_min"] == pytest.approx(2 * 900.0 / 60)
    assert b["median_s"] is None and b["drain_min"] is None
    h = d["queue"]["holds"]
    assert [x["id"] for x in h] == ["20261126-070200-13"]
    assert h[0]["what"] == "load" and h[0]["since"] == "2026-11-26T07:25+00:00"
    assert h[0]["load_held"] == 300.0 and h[0]["load_most"] == 14.25
    res = {x["id"]: x for x in d["queue"]["held"]}
    assert set(res) == {"20261125-110000-2"}
    assert res["20261125-110000-2"]["load_held"] == 120.0
    for legacy in (h[0], res["20261125-110000-2"]):
        assert "load_alone" not in legacy and "load_alone_no_jobs" not in legacy
    t = text(d)
    assert "tree-a: 1 running, 1 queued, 30 min to drain" in t
    assert "tree-b: 0 running, 1 queued, no median" in t
    assert "load since 07:25" in t and "held 120 s for load 13.50" in t


# ---- line 8: it writes and starts nothing -------------------------------------------------------

def snapshot(root):
    return {str(p): (p.read_bytes() if p.is_file() else None, p.stat().st_mtime_ns)
            for p in sorted(Path(root).rglob("*"))}


def test_sq3_8_it_writes_and_starts_nothing(env, tmp_path, monkeypatch, capsys):
    spent_files(tmp_path)
    queue_files(monkeypatch)
    sl = session_dir(SL)
    (sl / "activity.json").write_text(json.dumps({"at": NOW.timestamp()}))
    (sl / "resolved.json").write_text(json.dumps({"session": {"profile": "frontier"}}))
    (sl / "request.json").write_text(json.dumps({"cwd": str(tree(tmp_path, "tree-c", []))}))
    stub = str(tmp_path / "bin" / "agentik-decisions")
    started = []
    real = subprocess.Popen.__init__

    gits = []

    def popen(self, args, *a, **kw):
        started.append(args[0])
        if list(args) == ["git", "rev-parse", "--show-toplevel"]:      # D3: the one git read
            gits.append((kw.get("cwd"), (kw.get("env") or {}).get("GIT_OPTIONAL_LOCKS")))
        elif args[0] != stub:
            raise AssertionError(f"a process started: {args!r}")
        return real(self, args, *a, **kw)
    monkeypatch.setattr(subprocess.Popen, "__init__", popen)

    def status(*a, **kw):
        raise AssertionError("git_state runs git status")
    monkeypatch.setattr(ledger, "git_state", status)

    def never(*a, **kw):
        raise AssertionError("spawn_serve")
    monkeypatch.setattr(gate, "spawn_serve", never)
    monkeypatch.setattr(os, "fork", never, raising=False)
    monkeypatch.setattr(os, "posix_spawn", never, raising=False)
    before = snapshot(config.state_dir(os.environ))
    queued = sorted(os.listdir(gate.gate_dir(state()) / "queue"))
    monkeypatch.setattr(schedule(), "now", lambda: NOW)
    assert cli.main(["schedule"]) == 0 and cli.main(["schedule", "--json"]) == 0
    capsys.readouterr()
    assert snapshot(config.state_dir(os.environ)) == before
    assert sorted(os.listdir(gate.gate_dir(state()) / "queue")) == queued
    assert started and set(started) == {stub, "git"}
    assert gits and all(lock == "0" for _, lock in gits)  # D3: a live cwd, no index written
    assert str(tmp_path / "x" / "tree-c") in {c for c, _ in gits}


# ---- lines 9 to 12: the trees, the lists and the words ------------------------------------------

def test_sq3_9_which_checkouts_are_trees_and_a_live_sitting(env, tmp_path):
    names = {p: tree(tmp_path, p, []) for p in ("tree-a", "tree-b", "tree-c", "tree-d",
                                                "tree-e", "tree-f")}
    session_rows([tree_row("sq3-s-1", names["tree-a"]),
                  tree_row("sq3-s-2", names["tree-b"], "orchestrator-opus"),
                  tree_row("sq3-s-3", names["tree-c"], "frontier"),
                  tree_row("sq3-s-4", names["tree-d"], "builder"),
                  tree_row("sq3-s-5", names["tree-e"], ended=NOW - timedelta(days=8))])
    sl = session_dir(SL)
    (sl / "activity.json").write_text(json.dumps({"at": NOW.timestamp()}))
    (sl / "resolved.json").write_text(json.dumps({"session": {"profile": "orchestrator"}}))
    (sl / "meter.json").write_text(json.dumps({"pct_context": 41.0, "pct_turns": 12.0,
                                               "model": "claude-fable-test"}))
    (sl / "request.json").write_text(json.dumps({"cwd": str(names["tree-f"])}))
    d = gather(env)
    by = {Path(t["tree"]).name: t for t in d["trees"]}
    assert set(by) == {"tree-a", "tree-b", "tree-c", "tree-f"}
    f = by["tree-f"]
    assert f["live"] is True and f["sitting"]["pct_context"] == 41.0
    assert f["sitting"]["family"] == "fable" and "zone" in f["sitting"]
    assert by["tree-a"]["live"] is False and by["tree-a"]["sitting"] is None
    assert "tree-f: idle" in text(d) and "live" in text(d)


def test_sq3_10_the_rows_tool_absent_or_unread(env, tmp_path, monkeypatch, capsys):
    ok, bad, nojson = (tree(tmp_path, "tree-a", [row("r1")]), tree(tmp_path, "tree-b", exit=1),
                       tree(tmp_path, "tree-c"))
    (nojson / "rows.json").write_text("not json\n")
    session_rows([tree_row("sq3-s-1", ok), tree_row("sq3-s-2", bad), tree_row("sq3-s-3", nojson)])
    d = gather(env)
    by = {Path(t["tree"]).name: t for t in d["trees"]}
    assert by["tree-a"]["rows"] == {"briefed": 1}
    assert by["tree-b"]["rows_word"] == "rows unread" and by["tree-c"]["rows_word"] == "rows unread"
    assert "tree-b: rows unread" in text(d)
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    d = gather(env)
    assert all(t["rows"] is None and t["rows_word"] == "rows tool absent" for t in d["trees"])
    assert "rows tool absent" in text(d)
    assert cli.main(["schedule"]) == 0
    capsys.readouterr()


LISTED = [row("w-cut", "waits", "S3", waits=["x"], cut="2026-11-27"),
          row("b-old", "briefed", "S2"), row("w-open", "waits", "S2", waits=["x"]),
          row("u-built", "built", "S4"), row("rul", "to rule", "S1", nxt="history/rows/rul/review-1.md",
              record="review-1.md"),
          row("r-ready", "ready", "S2"), row("p-pushed", "pushed", "S3"),
          row("bg", "building", "S3", gate={"id": "g", "exit": None})]


def mac(gap):
    write_ledger([reading(at(26, 7, 20), 44.0)])
    write_band({KEY: entry(fable=20.0 + gap, opus=20.0)})


@pytest.mark.parametrize("gap,want", [
    (5.0, ["b-old", "r-ready", "u-built"]),
    (-5.0, ["rul", "w-open"])])
def test_sq3_11_the_lists_under_each_word(env, tmp_path, gap, want):
    mac(gap)
    t = tree(tmp_path, "tree-a", LISTED)
    session_rows([tree_row("sq3-s-1", t)])
    d = gather(env)
    assert [r["row"] for r in d["balance"]["rows"]] == want
    assert all(r["tree"] == str(t) for r in d["balance"]["rows"])
    mac(0.0)
    assert gather(env)["balance"]["rows"] == []


def test_sq3_12_the_words(env, tmp_path):
    mac(5.0)                                   # opus next: the balance is against Fable
    trees = {"run": [row("b", "briefed", "S2")],
             "wait": [row("bg", "building", "S3", gate={"id": "g", "exit": None})],
             "idle": [],
             "later": [row("w", "waits", "S3", waits=["x"])],
             "later4": [row("w", "waits", "S4", waits=["x"])],
             "small": [row("w", "waits", "S2", waits=["x"])],
             "tiny": [row("w", "waits", "S1", waits=["x"])]}
    paths = {k: tree(tmp_path, k, v) for k, v in trees.items()}
    session_rows([tree_row(f"sq3-s-{i}", p) for i, p in enumerate(paths.values())])
    by = {Path(t["tree"]).name: t for t in gather(env)["trees"]}
    assert {k: by[k]["word"] for k in trees} == {
        "run": "run", "wait": "wait", "idle": "idle", "later": "later", "later4": "later",
        "small": "run", "tiny": "run"}
    assert all(by[k]["why"] for k in trees)
    mac(0.0)                                   # even marks none `later`
    by = {Path(t["tree"]).name: t for t in gather(env)["trees"]}
    assert by["later"]["word"] == "run" and by["wait"]["word"] == "wait"


# ---- line 13: the prompt line -------------------------------------------------------------------

@pytest.mark.parametrize("fable,opus,part", [(23.0, 20.0, None), (23.5, 20.0, "fable +4"),
                                             (20.0, 25.0, "opus +5")])
def test_sq3_13_the_prompt_line_gains_the_gap(env, monkeypatch, fable, opus, part):
    b = write_band({KEY: entry(fable=fable, opus=opus)})
    orig = admission.band_line
    monkeypatch.setattr(admission, "band_line", lambda b, now=None, *a, **kw: orig(b, NOW, *a, **kw))
    base = admission.band_line(admission.session_band(b, None))
    got = hooks._admission_line()
    assert got == (base + " · " + part if part else base)
    assert "ends" not in got
    monkeypatch.setattr(schedule(), "gap_part", lambda b: 1 / 0)
    assert hooks._admission_line() == base                   # a failure adds nothing


# ---- line 14: the text's figures are the JSON's ---------------------------------------------------

def test_sq3_14_each_figure_of_the_text_is_the_jsons(env, tmp_path, monkeypatch):
    spent_files(tmp_path)
    queue_files(monkeypatch)
    d = gather(env)
    t = text(d)
    lo = d["logins"][0]
    whole = schedule()._whole
    assert f"{whole(lo['used'])} of 100" in t and f"{lo['rate']:.1f} an hour" in t
    assert lo["end"][11:16] in t
    for tr in d["spent"]["trees"]:
        for win, x in tr["windows"].items():
            for f, usd in x["usd"].items():
                assert f"{f} ${usd:.2f} {x['points'][f]:.1f} pts" in t, (win, f)
            if x["opus_per_fable"] is not None:
                assert f"opus/fable {x['opus_per_fable']:.2f}" in t
    for r in d["queue"]["repos"]:
        if r["drain_min"] is not None:
            assert f"{whole(r['drain_min'])} min to drain" in t


# ---- build 2: review 1's rulings S1 to S5 -------------------------------------------------------

def test_sq3_s1_a_row_to_rule_is_fables_and_its_tree_runs(env, tmp_path):
    """S1 (F1): the tool's `to rule`, whose next is a review's path, is under `fable next`."""
    rows = [row("rl", "to rule", "S2", nxt="history/rows/rl/review-1.md", record="review-1.md"),
            row("rv", "reviewed", "S2", nxt="history/rows/rv/merge.txt", record="review-2.md",
                ruling="closed")]
    mac(-5.0)
    t = tree(tmp_path, "tree-a", rows)
    session_rows([tree_row("sq3-s-1", t)])
    d = gather(env)
    assert [r["row"] for r in d["balance"]["rows"]] == ["rl"]
    assert d["trees"][0]["word"] == "run" and "rl" in d["trees"][0]["why"]


def bad_bands():
    good = {"fable": 30.0, "opus": 20.0}
    return {"budgets-list": {**entry(), "mix": {"points": good, "budgets": [1, 2]}},
            "budgets-str": {**entry(), "mix": {"points": good, "budgets": {"fable": "50"}}},
            "huge": {**entry(), "mix": {"points": {"fable": 10 ** 400, "opus": 1}}},
            "inf": {**entry(), "mix": {"points": {"fable": float("inf"), "opus": 1.0}}},
            "big": {**entry(), "mix": {"points": {"fable": 1e300, "opus": 1.0}}},
            "points-list": {**entry(), "mix": {"points": [1, 2]}},
            "mix-str": {**entry(), "mix": "x"},
            "P7-str": {**entry(), "P7": "44"},
            "P7-huge": {**entry(), "P7": 10 ** 400}}


def test_sq3_s2_no_shape_of_band_raises(env, monkeypatch, capsys):
    """S2 (F2): each login and the Mac's gap are guarded; an unread value says `unread`."""
    monkeypatch.setattr(schedule(), "now", lambda: NOW)
    write_ledger([reading(at(26, 5, 56), 35.0), reading(at(26, 7, 20), 44.0)])
    for name, e in bad_bands().items():
        write_band({KEY: e})
        assert cli.main(["schedule"]) == 0, name
        out = capsys.readouterr().out
        for part in ("balance", "spent", "queue", "trees"):
            assert re.search(rf"^{part}\b", out, re.M), (name, part)
        line = next(x for x in out.splitlines() if x.startswith(f"  {KEY}:"))
        assert "unread" in line, (name, line)
        assert cli.main(["schedule", "--json"]) == 0, name
        json.loads(capsys.readouterr().out)
        if name in ("huge", "inf", "big", "points-list", "mix-str"):    # C7: no part drawn
            assert schedule().gap_part(e) is None, name
    write_band({KEY: bad_bands()["huge"]})
    assert gather(env)["balance"]["word"] == "unread"


def test_sq3_s3_a_falling_spend_starts_a_new_count(env, tmp_path):
    """S3 (F3): a session's cumulative spend that falls starts a new count."""
    user_mix()
    ta = tree(tmp_path, "tree-a")
    session_rows([tree_row(SA, ta)])
    write_ledger([reading(at(26, 7, 20), 44.0), spend(at(26, 6), SA, opus=10.0),
                  spend(at(26, 6, 50), SA, opus=5.0), spend(at(26, 7, 10), SA, opus=8.0)])
    write_band({KEY: entry()})
    w = gather(env)["spent"]["trees"][0]["windows"]
    assert w["hour"]["usd"]["opus"] == pytest.approx(8.0)          # 5, a new count, then 3
    assert w["today"]["usd"]["opus"] == pytest.approx(18.0)


def test_sq3_s4_no_negative_point_the_rounded_gap_the_slow_rate_and_whole(env):
    """S4 (F7, F9, F10)."""
    s = schedule()
    assert s.gap_part({"mix": {"points": {"fable": -10.0, "opus": 0.0}}}) is None
    assert s.gap_part({"mix": {"points": {"fable": 23.4, "opus": 20.0}}}) is None
    assert s.gap_part({"mix": {"points": {"fable": 23.5, "opus": 20.0}}}) == "fable +4"
    mac(3.4)
    assert gather(env)["balance"]["word"] == "even"
    write_ledger([reading(at(26, 6, 20), 44.0), reading(at(26, 7, 20), 44.04)])
    write_band({KEY: entry(P7=44.5)})
    d = gather(env)
    assert d["logins"][0]["state"] == "no rate" and d["logins"][0]["rate"] is None  # build 4
    d["queue"]["repos"] = [{"repo": "tool-a", "key": "k", "running": 1, "queued": 0,
                            "median_s": 750.0, "drain_min": 12.5}]
    t = text(d)
    assert "45 of 100" in t and "13 min to drain" in t


CLOCK = re.compile(r"\b\d\d:\d\d\b")


def login_at(env, first, second, P7):
    """The login's entry and its line, from readings at 06:20 and 07:20 and a band's P7."""
    write_ledger([reading(at(26, 6, 20), first), reading(at(26, 7, 20), second)])
    write_band({KEY: entry(P7=P7)})
    d = gather(env)
    return d["logins"][0], next(x for x in text(d).splitlines() if x.startswith(f"  {KEY}:"))


@pytest.mark.parametrize("P7,second", [(101.0, 44.0000001), (101.0, 44.00000000001),
                                       (150.0, 44.04), (44.0, 44.0000001),
                                       (44.0, 44.00000000001), (100.0, 44.0000001)])
def test_sq3_b4_a_rate_rounding_to_0_or_a_p7_over_100_is_no_end(env, P7, second):
    """Build 4 (review 2's F1): no clock time, no overflow; a P7 over 100 is unread at its
    source, and a rate that rounds to 0.0 an hour reads `no rate`, as at a63bf42b."""
    lo, line = login_at(env, 44.0, second, P7)
    assert lo["end"] is None and not CLOCK.search(line.split(": ", 1)[1]), line
    if P7 > 100:
        assert lo["state"] == "unread" and line.endswith(": unread")
    else:
        assert lo["state"] == "no rate" and lo["rate"] is None and "no rate" in line
        assert "unread" not in line
    seven = [(at(26, 6, 20), SA, 44.0, WEEK), (at(26, 7, 20), SA, second, WEEK)]
    bare = schedule()._login_of(KEY, entry(P7=P7), seven, NOW, UTC)   # the guard bears none
    assert bare["end"] is None and bare["state"] == lo["state"]


@pytest.mark.parametrize("rise,rate", [(0.0501, 0.1), (0.0499, None)])
def test_sq3_b4_the_rounding_edge(env, rise, rate):
    lo, line = login_at(env, 44.0, 44.0 + rise, 44.5)
    assert lo["rate"] == rate
    if rate is None:
        assert lo["state"] == "no rate" and line.endswith("no rate")
    else:
        assert lo["state"] == "ok" and "0.1 an hour, the week resets first" in line


@pytest.mark.parametrize("minutes,end", [(-1, "2026-11-30T20:59+00:00"), (1, None)])
def test_sq3_b4_an_end_a_minute_either_side_of_the_reset(env, minutes, end):
    left = ((WEEK - at(26, 7, 20)).total_seconds() / 60 + minutes) / 60     # hours at 0.5
    lo, line = login_at(env, 43.5, 44.0, 100 - 0.5 * left)
    assert lo["state"] == "ok" and lo["rate"] == 0.5 and lo["end"] == end
    assert ("ends 20:59" if end else "the week resets first") in line
    assert lo["after_reset"] is (end is None)


def test_sq3_b4_an_end_before_now_is_no_rate(env):
    lo, line = login_at(env, 43.5, 44.0, 100.0)               # spent at 07:20, now 07:30
    assert lo["state"] == "no rate" and lo["end"] is None and not CLOCK.search(line[20:])


def test_sq3_b4_leads_a_missing_family_and_odd_row_fields(env, tmp_path):
    """Review 2's F4 and F2."""
    s = schedule()
    xs = [(1, "k", {"opus": 10.0, "fable": 4.0}), (2, "k", {"opus": 5.0, "fable": 6.0}),
          (3, "k", {"opus": 6.0}), (4, "k", {"opus": 8.0, "fable": 7.0})]
    assert sum(d.get("fable", 0.0) for _, _, d in s._deltas(xs)) == pytest.approx(7.0)
    for bad in (["x"], {"x": 1}):
        for f in ("state", "level"):
            t = tree(tmp_path, f"odd-{f}-{type(bad).__name__}", [{**row("ok"), f: bad}])
            assert s._rows(str(t), lambda n: shutil.which(n, path=env["PATH"])) == (
                None, "rows unread")


def test_sq3_s5_a_row_not_an_object_is_unread_and_to_fix_is_opus(env, tmp_path):
    """S5 (F8, F11)."""
    mac(5.0)
    a = tree(tmp_path, "tree-a", [1, "x", None])
    b = tree(tmp_path, "tree-b", [row("ok"), 1])
    c = tree(tmp_path, "tree-c", [row("fx", "to fix", "S2", record="review-1.md", ruling="fix")])
    session_rows([tree_row("sq3-s-1", a), tree_row("sq3-s-2", b), tree_row("sq3-s-3", c)])
    d = gather(env)
    by = {Path(t["tree"]).name: t for t in d["trees"]}
    assert by["tree-a"]["rows_word"] == "rows unread" and by["tree-b"]["rows_word"] == "rows unread"
    assert by["tree-c"]["word"] == "run"
    assert [r["row"] for r in d["balance"]["rows"]] == ["fx"]
