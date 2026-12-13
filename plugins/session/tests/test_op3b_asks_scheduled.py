"""Packet op3b-asks-scheduled (hq design/37 items 6 and 9 to 13): `agentik session schedule`
lists each tree's open asks under `fable next`, read from the rows tool's `asks` key alone; an
open ask makes its tree `run` and its level counts for `later`. Every file is made up under the
test's temp roots, the clock and the time zone are passed in, and the rows tool is a stub on a
temp PATH. No test reads the live state root or starts a runner."""
import builtins
import json
import os
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from claude_session import admission, config, ledger

UTC = timezone.utc
NOW = datetime(2026, 11, 26, 7, 30, tzinfo=UTC)
WEEK = datetime(2026, 11, 30, 21, 0, tzinfo=UTC)
KEY = "2026-11-30T21:00Z"
SA = "op3b-sess-aaaa-0001"
PIN_TREE_KEYS = ["tree", "live", "sitting", "rows", "rows_word", "top_level", "word", "why"]

STUB = """#!/bin/sh
[ "$1" = rows ] && [ "$2" = --json ] || exit 2
cat rows.json
"""


def schedule():
    from claude_session import schedule as s
    return s


def iso(t):
    return t.astimezone(UTC).isoformat(timespec="seconds")


def adm():
    d = admission.directory(os.environ)
    d.mkdir(parents=True, exist_ok=True)
    return d


def mac(gap):
    """The Mac's balance: a gap over 3 is `opus next`, under -3 `fable next`."""
    zulu = WEEK.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    r = {"ts": iso(NOW - timedelta(minutes=10)), "session": SA, "kind": "reading",
         "rateLimits": [{"kind": "seven_day", "percentUsed": 44.0, "resetsAt": zulu}]}
    (adm() / admission.LEDGER).write_text(json.dumps(r) + "\n")
    e = {"P7": 44.0, "week_resets": iso(WEEK),
         "mix": {"points": {"fable": 20.0 + gap, "opus": 20.0, "sonnet": 0.0, "haiku": 0.0},
                 "budgets": {"fable": 50.0, "opus": 50.0}}}
    (adm() / admission.BAND).write_text(json.dumps({**e, "accounts": {KEY: e}, "sessions": {}}))


@pytest.fixture
def env(tmp_path, monkeypatch):
    b = tmp_path / "bin"
    b.mkdir()
    s = b / "agentik-decisions"
    s.write_text(STUB)
    s.chmod(s.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{b}:/usr/bin:/bin")
    return os.environ


NO_KEY = object()


def tree(tmp_path, name, rows, asks=NO_KEY):
    """A made-up tree whose stub prints `rows` and, unless NO_KEY, `asks`."""
    d = tmp_path / "x" / name
    d.mkdir(parents=True, exist_ok=True)
    got = {"schema": "agentik.rows/1", "ok": True, "rows": rows}
    if asks is not NO_KEY:
        got["asks"] = asks
    (d / "rows.json").write_text(json.dumps(got))
    return d


def trees(*paths):
    p = ledger.path(config.state_dir(os.environ))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps({"session": f"op3b-s-{i}", "repo": str(t),
                                     "profile": "orchestrator", "ended": iso(NOW - timedelta(days=1))})
                         + "\n" for i, t in enumerate(paths)))


def row(name, state="waits", level="S2"):
    return {"row": name, "repo": "tool-a", "level": level, "from": "design/9 item 1",
            "depends_on": [], "waits": ["x"] if state == "waits" else [], "state": state,
            "stale": [], "branch": name, "worktree": f"/tmp/x/tool-a/.claude/worktrees/{name}",
            "tip": "0" * 40, "dirty": 0, "past": 0, "record": None, "head": "00000000",
            "gate": None, "ruling": None, "owed": 0, "cut": None, "asks": [],
            "next": {"text": "", "command": None}}


def ask(t, slug, kind="rule", level="S2", row=None):
    return {"kind": kind, "level": level, "row": row,
            "file": str(Path(t) / "history" / "sessions" / f"DESK-2026-11-27-{slug}.md")}


def gather(env):
    return schedule().gather(env, NOW, UTC)


def text(d):
    return "\n".join(schedule().lines(d))


def under(d):
    """The lines under the balance's own line: C3's list."""
    out = schedule().lines(d)
    i = next(i for i, x in enumerate(out) if x.startswith("  balance: "))
    return [x for x in out[i + 1:] if x.startswith("    ")]


def by_name(d):
    return {Path(t["tree"]).name: t for t in d["trees"]}


# ---- line 1, Q2: the asks under `fable next`, beside the rows ---------------------------------

def test_op3b_1_q2_listed(env, tmp_path):
    mac(-5.0)
    t = tree(tmp_path, "tree-a", [row("w-open", "waits", "S2")])
    a2, a1 = ask(t, "rule-b", "rule", "S2", "w-open"), ask(t, "design-a", "design", "S1")
    (t / "rows.json").write_text(json.dumps({"rows": [row("w-open")], "asks": [a1, a2]}))
    trees(t)
    d = gather(env)
    # one order, S1 first and no level last; at one level the tree's asks before its rows
    assert under(d) == [f"    tree-a ask S1 design {a1['file']}",
                        f"    tree-a ask S2 rule w-open {a2['file']}",
                        "    tree-a w-open waits S2"]
    assert [r.get("file", r.get("row")) for r in d["balance"]["rows"]] == \
        [a1["file"], a2["file"], "w-open"]
    assert by_name(d)["tree-a"]["asks"] == [a1, a2]
    mac(5.0)                                         # nothing is added under `opus next`
    assert [r["row"] for r in gather(env)["balance"]["rows"]] == []


# ---- line 2, Q1: the asks come from the JSON alone ---------------------------------------------

def test_op3b_2_q1_json_only(env, tmp_path):
    mac(-5.0)
    t = tree(tmp_path, "tree-a", [])
    listed = ask(t, "gone", "design", "S1")              # its file does not exist
    sessions = t / "history" / "sessions"
    sessions.mkdir(parents=True)
    (sessions / "DESK-2026-11-25-unlisted.md").write_text(
        "| item | value |\n|---|---|\n| kind | rule |\n| level | S1 |\n| answer | |\n")
    (t / "rows.json").write_text(json.dumps({"rows": [], "asks": ["junk", 3, None, listed]}))
    trees(t)
    seen = []

    def spy(mp, owner, name):
        real = getattr(owner, name)

        def f(p=".", *a, **k):
            seen.append(str(p))
            return real(p, *a, **k)
        mp.setattr(owner, name, f)
    with pytest.MonkeyPatch.context() as mp:
        for name in ("stat", "lstat", "scandir", "listdir"):
            spy(mp, os, name)
        spy(mp, builtins, "open")
        d = gather(env)
    assert [r["file"] for r in d["balance"]["rows"] if r.get("ask")] == [listed["file"]]
    assert by_name(d)["tree-a"]["asks"] == [listed]      # an item that is no object is left out
    assert "unlisted" not in text(d) and "junk" not in text(d)
    assert "junk" not in json.dumps(d)                   # left out of the text and the JSON
    assert seen and not [p for p in seen if str(sessions) in p], "a file under the tree was read"


# ---- line 3, Q1, Q5: no `asks` key, not a list, or `[]`: as at the pin -------------------------

GOLDEN = ["balance",                                     # the pin's text, `4a5d4c61`
          "  2026-11-30T21:00Z: 44 of 100; fable 15 of 50, opus 20 of 50, opus +5; no rate",
          "  balance: fable next (opus +5 on 2026-11-30T21:00Z)",
          "    tree-a w-open waits S2",
          "spent: mix off",
          "queue",
          "trees",
          "  tree-a: run (w-open waits); rows waits 1, briefed 1; top S2"]


GOLDEN_JSON = (                                          # the pin's JSON, `4a5d4c61`
    '{"schema": "agentik.session.schedule/1", "ok": true, "advice": true, "at": "2026-11-26T07:30+00:00", '
    '"logins": [{"key": "2026-11-30T21:00Z", "state": "no rate", "used": 44.0, "of": 100, '
    '"points": {"fable": 15.0, "opus": 20.0, "sonnet": 0.0, "haiku": 0.0}, '
    '"budgets": {"fable": 50.0, "opus": 50.0}, "gap": -5.0, "split": null, "rate": null, '
    '"end": null, "after_reset": null}], "balance": {"login": "2026-11-30T21:00Z", "gap": -5.0, '
    '"word": "fable next", "rows": [{"tree": "TREE", "row": "w-open", "state": "waits", '
    '"level": "S2", "family": "fable"}]}, "spent": {"mix": "off", "weight": null, "trees": []}, '
    '"queue": {"unread": null, "repos": [], "holds": [], "held": []}, '
    '"trees": [{"tree": "TREE", "live": false, "sitting": null, "rows": {"waits": 1, "briefed": 1}, '
    '"rows_word": null, "top_level": "S2", "word": "run", "why": "w-open waits"}]}')


@pytest.mark.parametrize("asks", [NO_KEY, "x", {"a": 1}, []])
def test_op3b_3_q1_absent(env, tmp_path, asks):
    mac(-5.0)
    t = tree(tmp_path, "tree-a", [row("w-open"), row("b-old", "briefed", "S2")], asks)
    trees(t)
    d = gather(env)
    tr = by_name(d)["tree-a"]
    if asks == []:
        assert tr.pop("asks") == []                      # Q4: the list as the tool gave it
    assert list(tr) == PIN_TREE_KEYS
    assert tr == {"tree": str(t), "live": False, "sitting": None,
                  "rows": {"waits": 1, "briefed": 1}, "rows_word": None, "top_level": "S2",
                  "word": "run", "why": "w-open waits"}
    assert d["balance"]["rows"] == [{"tree": str(t), "row": "w-open", "state": "waits",
                                     "level": "S2", "family": "fable"}]
    assert text(d).splitlines()[1:] == GOLDEN
    if asks is NO_KEY:                       # the coordinator's ruling: byte-equal to the pin's
        assert json.dumps(d).replace(str(t), "TREE") == GOLDEN_JSON


# ---- line 4, Q3: the tree's word -----------------------------------------------------------------

def test_op3b_4_q3_word(env, tmp_path):
    mac(-5.0)                                            # fable next
    only = tree(tmp_path, "ask-only", [])
    (only / "rows.json").write_text(json.dumps({"rows": [], "asks": [ask(only, "a", "rule", "S2")]}))
    none = tree(tmp_path, "none", [], [])
    beside = tree(tmp_path, "beside", [row("b", "briefed", "S3")])
    (beside / "rows.json").write_text(json.dumps({"rows": [row("b", "briefed", "S3")],
                                                  "asks": [ask(beside, "a", "rule", "S2")]}))
    alone = tree(tmp_path, "alone", [])
    (alone / "rows.json").write_text(json.dumps({"rows": [], "asks": [ask(alone, "a", "design", "S3")]}))
    trees(only, none, beside, alone)
    by = by_name(gather(env))
    assert (by["ask-only"]["word"], by["none"]["word"], by["beside"]["word"]) == ("run", "idle", "run")
    assert by["ask-only"]["why"].startswith("ask ")
    mac(5.0)                                             # opus next: against the ask's family
    by = by_name(gather(env))
    assert by["alone"]["word"] == "later" and "S3" in by["alone"]["why"]
    assert by["alone"]["top_level"] == "S3"
    assert by["ask-only"]["word"] == "run"               # S2 is never later


# ---- line 5, Q2: one order across the trees ------------------------------------------------------

def test_op3b_5_q2_order(env, tmp_path):
    mac(-5.0)
    a = tree(tmp_path, "tree-a", [])
    b = tree(tmp_path, "tree-b", [])
    a1, b3 = ask(a, "one", "rule", "S1"), ask(b, "three", "design", "S3")
    nolevel = ask(a, "nolevel", "owner", None)
    (a / "rows.json").write_text(json.dumps({"rows": [row("wa")], "asks": [a1, nolevel]}))
    (b / "rows.json").write_text(json.dumps({"rows": [row("wb")], "asks": [b3]}))
    trees(a, b)
    got = [(Path(r["tree"]).name, r.get("file", r.get("row")))
           for r in gather(env)["balance"]["rows"]]
    assert got == [("tree-a", a1["file"]), ("tree-a", "wa"), ("tree-b", "wb"),
                   ("tree-b", b3["file"]), ("tree-a", nolevel["file"])]

def test_sq6_the_highest_level_and_later(env, tmp_path):
    mac(5.0)                                             # opus next: each item is Fable's
    trees(*(tree(tmp_path, f"{r}-{a}", [row("w", level=r)], [ask("x", "a", level=a)])
            for r, a in (("S3", "S1"), ("S3", None), (None, "S9"))))
    got = {k: (t["word"], t["top_level"], t["why"]) for k, t in by_name(gather(env)).items()}
    assert got["S3-S1"] == ("run", "S1", "ask rule DESK-2026-11-27-a.md; S1 is never later")
    assert got["S3-None"][:2] == ("later", "S3")
    assert got["None-S9"][:2] == ("run", None) and "S0" not in got["None-S9"][2]


# ---- line 6, Q4: each figure of the text is the JSON's -------------------------------------------

def test_op3b_6_q4_json(env, tmp_path):
    mac(-5.0)
    t = tree(tmp_path, "tree-a", [])
    asks = [ask(t, "a", "rule", "S2", "w-x"), ask(t, "bb", None, None, None)]
    (t / "rows.json").write_text(json.dumps({"rows": [], "asks": asks}))
    trees(t)
    d = gather(env)
    json.dumps(d)
    got = [r for r in d["balance"]["rows"] if r.get("ask")]
    assert [{k: r[k] for k in ("kind", "level", "row", "file")} for r in got] == asks
    assert all(r["family"] == "fable" and r["tree"] == str(t) for r in got)
    assert under(d) == ["    " + " ".join(p for p in ("tree-a", "ask", r["level"], r["kind"],
                                                       r["row"], r["file"]) if p) for r in got]
    assert under(d)[1] == f"    tree-a ask {asks[1]['file']}"


# ---- build 2, U2 (review 1 F4): an ask with no file is no ask --------------------------------

@pytest.mark.parametrize("bad", [{}, {"kind": "rule", "level": "S3"}, {"file": "", "level": "S3"},
                                 {"kind": "design", "level": "S3", "row": "w-x", "file": None}])
def test_op3b_u2_an_ask_with_no_file_is_no_ask(env, tmp_path, bad):
    mac(5.0)                                             # opus next: an S3 ask would be later
    t = tree(tmp_path, "tree-a", [], [bad])
    trees(t)
    d = gather(env)
    tr = by_name(d)["tree-a"]
    assert tr["asks"] == [] and tr["word"] == "idle" and tr["top_level"] is None
    mac(-5.0)
    d = gather(env)
    assert d["balance"]["rows"] == [] and " ask " not in text(d)


# ---- build 2, U3 (review 1 F3): the type check on an ask's four keys --------------------------

@pytest.mark.parametrize("key", ["kind", "level", "row", "file"])
@pytest.mark.parametrize("bad", [["x"], 3])
def test_op3b_u3_an_ask_key_that_is_a_list_or_a_number_is_left_out(env, tmp_path, key, bad):
    mac(-5.0)
    t = tree(tmp_path, "tree-a", [row("w-open")])
    good = ask(t, "good", "rule", "S2", "w-open")
    (t / "rows.json").write_text(json.dumps({"rows": [row("w-open")], "asks": [good]}))
    trees(t)
    want = gather(env)
    want_text = text(want)
    (t / "rows.json").write_text(json.dumps({"rows": [row("w-open")],
                                             "asks": [good, {**ask(t, "odd", "design", "S3"), key: bad}]}))
    d = gather(env)
    assert text(d) == want_text and d == want
