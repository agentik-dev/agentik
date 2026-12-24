"""Packet S27b: the admission meter shown (design/admission-r1.md §3.5, §3.6, §5).

`band()` on a synthetic ledger against a hand count; `band.json` rewritten by `record` and
by `admit`, atomic and 0600, inside the lock; `band_line` pinned at 80 columns, each part
left out when absent, `no reading`, no mode's word (pl1), the age; the line Python and the module draw
from one shared fixture; the prompt hook's line with and without the file; `report`'s
window rows (`held`, `idle`, `under 90`) and `no ledger`."""
import fcntl
import io
import json
import os
import re
import stat
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from _timing import scaled
from claude_session import admission, cli, config, hooks, ledger, rules

UTC = timezone.utc
SID = "test-sess-0000-1111-2222"
ROOT = Path(__file__).resolve().parent.parent
HOOKS_DIR = ROOT / "plugin" / "hooks"


def iso(t: datetime) -> str:
    return t.astimezone(UTC).isoformat(timespec="seconds")


def at(h: int, m: int = 0, s: int = 0) -> datetime:
    return datetime(2026, 10, 12, h, m, s, tzinfo=UTC)


def reading(t, pct, resets, seven=None, sid=SID):
    lim = [{"kind": "five_hour", "percentUsed": pct, "resetsAt": iso(resets)}]
    if seven is not None:
        lim.append({"kind": "seven_day", "percentUsed": seven, "resetsAt": iso(at(23) + timedelta(days=3))})
    return {"ts": iso(t), "session": sid, "kind": "reading", "rateLimits": lim}


def spawn(t, aid, typ="general-purpose", model=None):
    return {"ts": iso(t), "session": SID, "kind": "spawn", "subagentType": typ, "model": model,
            "parentModel": "claude-opus-5-5", "background": True, "fork": False,
            "description": None, "tool_use_id": f"toolu_{aid}", "agentId": aid,
            "context": None, "rateLimits": []}


def done(t, aid, minutes):
    return {"ts": iso(t), "session": SID, "kind": "done", "agentId": aid, "tool_use_id": None,
            "durationMs": int(minutes * 60000), "usage": None, "swept": False}


def verdict(t, v):
    return {"ts": iso(t), "session": SID, "kind": "verdict", "tool_use_id": None, "verdict": v,
            "mode": "observe", "peak": None, "P": None, "T": None, "family": "opus",
            "type": "general-purpose"}


RESETS = at(14, 5)
NOW = at(12, 53)


def synthetic():
    return [
        spawn(at(11), "x1", typ="Explore", model="sonnet"), done(at(11, 10), "x1", 10),
        verdict(at(9), "deferred"),                  # before the window's start: not counted
        reading(at(12), 60, RESETS),
        reading(at(12, 20), 72, RESETS, seven=41),
        verdict(at(12, 25), "deferred"), verdict(at(12, 26), "wait"), verdict(at(12, 27), "admitted"),
        spawn(at(12, 30), "h1"), spawn(at(12, 50), "h2"),
    ]


def test_band_on_a_synthetic_ledger_matches_a_hand_count():
    b = admission.band(synthetic(), NOW, rules.admission({}), tz=UTC)
    T = 72.0                                         # 12:53 to 14:05
    a, b_opus, life = 0.10, 0.15, 15                 # the seeds: one interval, under 20
    rise = a * 1 * T                                 # one main thread read in the last 45 min
    rise += b_opus * min(T, max(life - 23, 5))       # h1, 23 minutes old: the 5-minute floor
    rise += b_opus * min(T, max(life - 3, 5))        # h2, 3 minutes old
    peak = 72 + rise                                 # 81.75
    each = b_opus * min(T, life)                     # one more opus general-purpose spawn
    room = 0
    while peak + (room + 1) * each + 3 <= 97:
        room += 1
    assert (round(peak, 2), room) == (81.75, 5)
    assert b == {"P": 72, "peak": 81.75, "ceiling": 97, "resetsAt": "2026-10-12T14:05:00+00:00",
                 "until": "2026-10-12T14:05:00+00:00", "bound": "five_hour", "running": 2, "room": room, "deferred": 2, "P7": 41,
                 "week_resets": "2026-10-15T23:00:00+00:00", "mode": "observe",   # pl2 R3
                 "read_at": int(at(12, 20).timestamp()),                       # hb1 L7 (a)
                 "read_keyed": True,                                           # hb1 L17
                 "week_read_at": int(at(12, 20).timestamp()),                  # hb1 L14
                 "at": iso(NOW), "window": "five_hour", "slot": "Thu-2300Z"}


def test_room_is_never_below_zero():
    rows = [reading(at(12, 50), 95, RESETS), spawn(at(12, 51), "h1")]
    assert admission.band(rows, NOW, rules.admission({}), tz=UTC)["room"] == 0


@pytest.mark.parametrize("rows", [[], [reading(at(9), 50, at(10))]], ids=["none", "past-reset"])
def test_no_five_hour_reading_is_the_week_s_entry(rows):
    """Packet S51 ruling 1: no fresh five-hour reading keeps `_band_none`'s week, here none."""
    assert admission.band(rows, NOW, rules.admission({}), tz=UTC) == {
        "P": None, "peak": None, "room": None, "P7": None, "ceiling_7d": 97, "resetsAt": None,
        "until": None, "bound": "seven_day", "running": 0, "week_read_at": None,
        "mode": "observe", "at": iso(NOW), "window": "five_hour", "slot": None}


# ---- band.json: rewritten by record and by admit, atomic, 0600, inside the lock ----

def env():
    return dict(os.environ)


def adir() -> Path:
    return config.state_dir(os.environ) / "admission"


def band_file() -> dict:
    return json.loads((adir() / "band.json").read_text())


def record(obj, now):
    return admission.record(SID, json.dumps(obj), env(), now)


def lim(pct, resets=RESETS):
    return [{"kind": "five_hour", "percentUsed": pct, "resetsAt": iso(resets)}]


def test_record_rewrites_band_json_atomically_and_0600():
    record({"kind": "start", "interactive": True}, at(12))
    f = band_file()                    # no schedule's key (packet rm-busy-hours R1)
    assert f == {
        "P": None, "peak": None, "room": None, "P7": None, "ceiling_7d": 97, "resetsAt": None,
        "until": None, "bound": "seven_day", "running": 0, "week_read_at": None,
        "mode": "observe", "at": iso(at(12)), "window": "five_hour", "slot": None,
        "sessions": {}}                # row hb1 L16: the map in every band, here naming none
    ino =(adir() / "band.json").stat().st_ino
    record({"kind": "reading", "rateLimits": lim(72)}, at(12, 1))
    b = band_file()
    assert (b["P"], b["at"], b["running"], b["deferred"]) == (72, iso(at(12, 1)), 0, 0)
    p = adir() / "band.json"
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    assert p.stat().st_ino != ino                    # replaced by a rename, never rewritten in place
    assert sorted(x.name for x in adir().iterdir()) == ["band.json", "band.lock", "ledger.jsonl", "ledger.lock"]


def test_admit_rewrites_band_json_with_its_verdict():
    record({"kind": "start", "interactive": True}, at(12))
    record({"kind": "reading", "rateLimits": lim(95)}, at(12, 1))
    out = admission.admit(SID, json.dumps({"model": "opus", "rateLimits": lim(95)}), env(), at(12, 2))
    assert out["verdict"] == "deferred"
    b = band_file()
    assert (b["deferred"], b["at"], b["room"]) == (1, iso(at(12, 2)), 0)


def test_a_held_lock_writes_no_band_json():
    adir().mkdir(parents=True, mode=0o700)
    fd = os.open(adir() / "ledger.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        with pytest.raises(admission.AdmissionError) as e:
            record({"kind": "start", "interactive": True}, at(12))
        assert e.value.code == 3
    finally:
        os.close(fd)
    assert not (adir() / "band.json").exists()


# ---- band_line: pinned at 80 columns; parts left out; no reading; no mode's word; age ----

FULL = {"P": 72, "peak": 91.2, "ceiling": 97, "resetsAt": "2026-10-12T14:05:00+00:00",
        "running": 3, "room": 2, "deferred": 1, "P7": 41, "mode": "observe",
        "at": "2026-10-12T12:52:30+00:00"}
LINE = ("5h 72% → 91% · resets 14:05 (1h12) · helpers 3/5 · "
        "1 deferred · 7d 41%")             # no mode's word (pl1 R1), no ceiling, n/m (pl2)


def test_band_line_is_pinned_at_40_columns():     # pl2: the line is 70 wide, so 40
    line = admission.band_line(FULL, NOW, 40)
    assert line == "5h 72% → 91% · resets 14:05 (1h12) · he…"
    assert len(line) == 40
    assert admission.band_line(FULL, NOW) == LINE


@pytest.mark.parametrize("key,line", [
    ("peak", LINE.replace(" → 91%", "")),
    ("ceiling", LINE),                  # pl2 R1: the ceiling is status's, never the line's
    ("resetsAt", LINE.replace(" · resets 14:05 (1h12)", "")),
    ("running", LINE.replace(" · helpers 3/5", "")),      # pl2 R3b: no running count, no part
    ("room", LINE.replace("helpers 3/5", "3 helpers")),
    ("deferred", LINE.replace(" · 1 deferred", "")),
    ("P7", LINE.replace(" · 7d 41%", "")),
    ("mode", LINE),                     # pl1 R1: the mode is status's, never the line's
])
def test_each_part_is_left_out_when_absent(key, line):
    assert admission.band_line({k: v for k, v in FULL.items() if k != key}, NOW) == line


def test_one_helper_and_enforce_and_a_bad_reset():
    b = {**FULL, "running": 1, "mode": "enforce", "resetsAt": "14:05"}
    assert admission.band_line(b, NOW) == ("5h 72% → 91% · helpers 1/3 · "
                                           "1 deferred · 7d 41%")


def test_no_reading():
    assert admission.band_line({"mode": "observe", "at": iso(NOW)}, NOW) == "5h no reading"


def test_the_age_past_120_s():
    assert admission.band_line({**FULL, "at": iso(NOW - timedelta(seconds=120))}, NOW) == LINE
    old = admission.band_line({**FULL, "at": iso(NOW - timedelta(seconds=300))}, NOW)
    assert old == LINE + " · 300s old"


def _fixture() -> tuple:
    """The one fixture both twins read: the module's test (its name spelled in pieces, as
    test_admission's reader is: test_mod's criterion 5 reads a quoted suffix as a reader)."""
    p = HOOKS_DIR / ("session.test." + "ts")
    if not p.exists():
        pytest.skip("no plugin/hooks/*.ts: the classic path stands alone")
    text = p.read_text()
    band = re.search(r"^const BAND = '(.*)'$", text, re.M).group(1)
    line = re.search(r"^const BAND_LINE = '(.*)'$", text, re.M).group(1)
    now = re.search(r"^const NOW = Date\.parse\('(.*)'\)$", text, re.M).group(1)
    return json.loads(band), line, datetime.fromisoformat(now)


def test_python_draws_the_module_s_fixture_line():
    band, line, now = _fixture()
    assert admission.band_line(band, now) == line


# ---- the prompt line: band_line from band.json, after the budget line; display only ----

def _context(out: dict) -> list:
    """The context's bits, less the cadence nudge (its count moves with every prompt)."""
    bits = out["hookSpecificOutput"]["additionalContext"].split("\n\n") if out else []
    return [x for x in bits if "since the last checkpoint" not in x]


def test_the_prompt_hook_adds_the_band_line_after_the_budget_line(monkeypatch):
    monkeypatch.setattr(hooks, "used_pct", lambda *a, **k: 97.0)
    without = _context(hooks.user_prompt_submit({"session_id": SID}))
    assert without and not any(x.startswith("5h ") for x in without)
    now = datetime.now(UTC)
    record({"kind": "reading", "rateLimits": lim(72, now + timedelta(hours=2))}, now)
    with_ = _context(hooks.user_prompt_submit({"session_id": SID}))
    [line] = [x for x in with_ if x.startswith("5h ")]
    assert line.startswith("5h 72% → ") and "observe" not in line           # pl1 R1
    assert [x for x in with_ if x != line and not x.startswith("cache ")] == without   # S30
    assert with_.index(line) == len(without)         # after the budget line


def test_the_prompt_hook_adds_nothing_without_a_readable_file(monkeypatch):
    monkeypatch.setattr(hooks, "used_pct", lambda *a, **k: 97.0)
    without = _context(hooks.user_prompt_submit({"session_id": SID}))
    adir().mkdir(parents=True, mode=0o700)
    (adir() / "band.json").write_text("{not json")
    assert _context(hooks.user_prompt_submit({"session_id": SID})) == without
    (adir() / "band.json").write_text("[1, 2]")
    assert _context(hooks.user_prompt_submit({"session_id": SID})) == without


# ---- S30: the prompt line names the prompt cache's lifetime, after the band line ----

S30_1H = "cache 1h (within plan usage): an idle wake waits at most 3300 s, so the cache survives"
S30_5M = ("cache 5m ({why}): a wait past about 270 s misses anyway; an idle wait takes the long "
          "fallback, never an early wake to keep the cache")


def test_s30_the_prompt_line_names_the_lifetime_after_the_band_line(monkeypatch):
    monkeypatch.setattr(hooks, "used_pct", lambda *a, **k: 97.0)
    now = datetime.now(UTC)
    record({"kind": "reading", "rateLimits": lim(72, now + timedelta(hours=2))}, now)
    bits = _context(hooks.user_prompt_submit({"session_id": SID}))
    [line] = [x for x in bits if x.startswith("5h ")]
    assert bits[bits.index(line) + 1:] == [S30_1H]
    record({"kind": "reading", "rateLimits": lim(100, now + timedelta(hours=2))},
           now + timedelta(seconds=1))
    bits = _context(hooks.user_prompt_submit({"session_id": SID}))
    assert bits[-1] == S30_5M.format(why="past plan usage")


def test_s30_the_prompt_line_without_a_lifetime_or_with_pacing_off(monkeypatch):
    monkeypatch.setattr(hooks, "used_pct", lambda *a, **k: 97.0)
    bits = _context(hooks.user_prompt_submit({"session_id": SID}))
    assert bits and not any(x.startswith("cache ") for x in bits)       # unknown: nothing
    monkeypatch.setenv("CLAUDE_CODE_PROMPT_CACHE_TTL", "5m")
    bits = _context(hooks.user_prompt_submit({"session_id": SID}))
    assert [x for x in bits if x.startswith("cache ")] == [
        S30_5M.format(why="CLAUDE_CODE_PROMPT_CACHE_TTL")]              # no band, an override
    sdir = config.state_dir(os.environ) / "sessions" / SID
    sdir.mkdir(parents=True, exist_ok=True)
    (sdir / "resolved.json").write_text(json.dumps({"session": {"pacing": {"enabled": False}}}))
    bits = _context(hooks.user_prompt_submit({"session_id": SID}))
    assert bits and not any(x.startswith("cache ") for x in bits)       # pacing off: nothing


def test_s30_f1_project_settings_come_from_the_project_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(hooks, "used_pct", lambda *a, **k: 97.0)
    now = datetime.now(UTC)
    record({"kind": "reading", "rateLimits": lim(72, now + timedelta(hours=2))}, now)
    repo = tmp_path / "repo"
    (repo / "sub").mkdir(parents=True)
    (repo / ".claude").mkdir()
    (repo / ".claude" / "settings.json").write_text(json.dumps({"promptCacheTtl": "5m"}))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))      # Claude's `cd` moves only cwd
    bits = _context(hooks.user_prompt_submit({"session_id": SID, "cwd": str(repo / "sub")}))
    assert bits[-1] == S30_5M.format(why="promptCacheTtl, project settings")
    monkeypatch.delenv("CLAUDE_PROJECT_DIR")                 # unset: the payload's cwd
    bits = _context(hooks.user_prompt_submit({"session_id": SID, "cwd": str(repo)}))
    assert not any(x.startswith("cache ") for x in bits)     # 5m again: not said again (ux14)
    assert hooks._lifetime(str(repo), os.environ, SID) == (
        "5m", "promptCacheTtl, project settings")            # the cwd leg's scope (ux14-cache-edges R4)
    bits = _context(hooks.user_prompt_submit({"session_id": SID, "cwd": str(repo / "sub")}))
    assert bits[-1] == S30_1H


def test_s30_f3_a_disabled_cache_reads_off_on_the_prompt_line(monkeypatch):
    monkeypatch.setattr(hooks, "used_pct", lambda *a, **k: 97.0)
    now = datetime.now(UTC)
    record({"kind": "reading", "rateLimits": lim(72, now + timedelta(hours=2))}, now)
    monkeypatch.setenv("DISABLE_PROMPT_CACHING", "1")
    bits = _context(hooks.user_prompt_submit({"session_id": SID}))
    assert bits[-1] == ("cache off (DISABLE_PROMPT_CACHING): no wait keeps it warm; an idle "
                        "wait takes the long fallback, never an early wake to keep a cache")


def test_s30_a_key_claims_no_lifetime_on_the_prompt_line(monkeypatch):
    monkeypatch.setattr(hooks, "used_pct", lambda *a, **k: 97.0)
    now = datetime.now(UTC)
    record({"kind": "reading", "rateLimits": lim(72, now + timedelta(hours=2))}, now)
    assert _context(hooks.user_prompt_submit({"session_id": SID}))[-1] == S30_1H   # the control
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    bits = _context(hooks.user_prompt_submit({"session_id": SID}))
    assert bits[-1].startswith("5h 72%") and not any(x.startswith("cache ") for x in bits)


# ---- report's window use: held, idle, under 90; no ledger ----

def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            rc = cli.main(list(argv))
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else 1
    return rc, out.getvalue(), err.getvalue()


def _write(name: str, rows: list) -> None:
    adir().mkdir(parents=True, exist_ok=True, mode=0o700)
    (adir() / name).write_text("".join(json.dumps(r) + "\n" for r in rows))


def _windows() -> list:
    _write("ledger.1.jsonl", [reading(at(5), 80, at(9, 5)), reading(at(8), 95, at(9, 5)),
                              verdict(at(8, 30), "wait")])
    _write("ledger.jsonl", [reading(at(12), 60, at(14, 5)), verdict(at(12, 10), "deferred"),
                            reading(at(13), 72, at(14, 5)), reading(at(15), 40, at(19, 5)),
                            verdict(at(15, 5), "admitted")])
    rc, out, err = run("report")
    return [ln.split() for ln in out.splitlines()[out.splitlines().index("admission: five-hour windows") + 1:]]


def test_report_prints_each_window_held_or_idle_and_under_90():
    rows = _windows()
    assert [r[2:] for r in rows] == [["95%", "held"], ["72%", "held", "under", "90"],
                                     ["40%", "idle", "under", "90"]]


def test_report_with_a_session_ledger_keeps_its_table_and_exit():
    ledger.append(config.state_dir(os.environ), {"session": "s1", "ended": "2026-10-12T01:00:00+00:00"})
    rc, out, _ = run("report", "--all")               # ux10 R1: a fixed day is past the window
    assert rc == 0 and out.splitlines()[-1] == "admission: no ledger" and "s1" in out
    rc, out, _ = run("report", "--json", "--all")
    assert rc == 0 and "admission" not in out


def test_report_with_no_admission_ledger():
    rc, out, err = run("report")
    assert rc == 2 and out == "admission: no ledger\n" and "ledger" in err and "none yet" in err


# ---- fix round 1: F1 same-second pairs, F2 room's bounds, F4 the file's kind, F5 one window ----

def test_two_spawns_in_one_second_still_rewrite_band_json():
    record({"kind": "reading", "rateLimits": lim(50)}, at(12))
    for tid in ("t1", "t2"):
        record({"kind": "spawn", "parentModel": "claude-opus-5-5", "tool_use_id": tid}, at(12, 0, 10))
    record({"kind": "reading", "rateLimits": lim(60)}, at(12, 0, 40))
    assert (band_file()["P"], band_file()["at"]) == (60, iso(at(12, 0, 40)))
    rows = [reading(at(12, 50), 72, RESETS), spawn(at(12, 51), "h1"), spawn(at(12, 51), "h2")]
    assert admission.band(rows, NOW, rules.admission({}), tz=UTC)["running"] == 2


def test_two_resumes_in_one_second_find_the_stale_run():
    t = at(12)
    rows = [{"ts": iso(t), "session": SID, "kind": "resume", "to": "a1"},
            {"ts": iso(t), "session": SID, "kind": "resume", "to": "a2"}]
    run_ = {"agentId": "a1", "tool_use_id": None, "start": at(11)}
    v = {"session": SID, "family": "other", "type": "other", "tool_use_id": None}
    assert admission._stale_run(rows, [run_], v, t) is run_


def test_a_band_that_cannot_be_written_says_so_on_one_stderr_line(monkeypatch, capsys):
    def boom(*a, **k):
        raise TypeError("two\nlines")
    monkeypatch.setattr(admission, "band", boom)
    record({"kind": "start", "interactive": True}, at(12))
    err = capsys.readouterr().err
    assert len(err.splitlines()) == 1 and "band.json" in err
    assert (adir() / "ledger.jsonl").exists() and not (adir() / "band.json").exists()


@pytest.mark.parametrize("secs", [59, 5, 0.5])
def test_no_room_is_computed_under_a_minute_from_the_reset(secs):
    resets = (NOW + timedelta(seconds=secs)).isoformat()
    rows = [{"ts": iso(NOW - timedelta(minutes=1)), "session": SID, "kind": "reading",
             "rateLimits": [{"kind": "five_hour", "percentUsed": 50, "resetsAt": resets}]}]
    assert admission.band(rows, NOW, rules.admission({}), tz=UTC)["room"] is None


@pytest.mark.parametrize("b", [1e-22, 1e-310, 1e-3])
def test_room_is_capped_and_never_overflows(b):
    cfg = rules.admission({"admission": {"seeds": {"b": {"opus": b}}}})
    out = admission.band([reading(at(12, 50), 50, at(14, 50))], NOW, cfg, tz=UTC)
    assert out["room"] == admission.ROOM_CAP == 99
    assert json.loads(json.dumps(out, allow_nan=False))["room"] == 99


def test_the_prompt_line_reads_only_a_small_regular_file():
    import threading
    adir().mkdir(parents=True, mode=0o700)
    p = adir() / "band.json"
    os.mkfifo(p, 0o600)
    got: list = []
    th = threading.Thread(target=lambda: got.append(hooks._admission_line()), daemon=True)
    th.start()
    th.join(scaled(3))
    if th.is_alive():                                # unblock the reader before failing
        os.close(os.open(p, os.O_WRONLY | os.O_NONBLOCK))
        th.join(scaled(3))
        pytest.fail("a FIFO at band.json blocked the prompt line")
    assert got == [None]
    p.unlink()
    p.write_text(json.dumps(FULL) + " " * (64 * 1024))
    assert hooks._admission_line() is None
    p.write_text(json.dumps(FULL))
    assert hooks._admission_line().startswith("5h 72% → 91%")


def test_a_verdict_at_a_reset_holds_only_the_next_window():
    rows = [reading(at(9, 30), 95, at(14)), verdict(at(14), "wait"), reading(at(15), 92, at(19))]
    assert [w["held"] for w in admission.windows(rows)] == [False, True]


def test_overlapping_windows_take_a_verdict_once():
    rows = [reading(at(10), 95, at(14)), reading(at(13, 40), 50, at(18, 30)),
            verdict(at(13, 45), "wait")]
    assert [w["held"] for w in admission.windows(rows)] == [True, False]


# ---- a main thread runs from its reading to its end line (the observer, 2026-10-13) ----

def end(t, sid):
    return {"ts": iso(t), "session": sid, "kind": "end", "reason": "prompt_input_exit"}


OTHER = "test-sess-3333-4444-5555"


def test_an_ended_session_is_not_a_running_main_thread():
    rows = [reading(at(12, 20), 72, RESETS), reading(at(12, 30), 72, RESETS, sid=OTHER),
            end(at(12, 31), OTHER)]
    b = admission.band(rows, NOW, rules.admission({}), tz=UTC)
    assert b["peak"] == round(72 + 0.10 * 1 * 72.0, 2)       # SID alone: 79.2


def test_a_resumed_session_reads_again_and_runs_again():
    rows = [reading(at(12, 20), 72, RESETS), reading(at(12, 30), 72, RESETS, sid=OTHER),
            end(at(12, 31), OTHER), reading(at(12, 40), 72, RESETS, sid=OTHER)]
    b = admission.band(rows, NOW, rules.admission({}), tz=UTC)
    assert b["peak"] == round(72 + 0.10 * 2 * 72.0, 2)       # both: 86.4


# ---- the horizon's bound (the owner, 2026-10-14 06:43): the weekly reset, when first ----

def _week_rows(seven_in: float, P: float = 72, five_in: float = 226) -> list:
    """P at 12:50, the five-hour reset `five_in` minutes after NOW, the seven-day one `seven_in`."""
    lim = [{"kind": "five_hour", "percentUsed": P, "resetsAt": iso(NOW + timedelta(minutes=five_in))},
           {"kind": "seven_day", "percentUsed": 41, "resetsAt": iso(NOW + timedelta(minutes=seven_in))}]
    return [{"ts": iso(at(12, 50)), "session": SID, "kind": "reading", "rateLimits": lim}]


def test_the_band_fills_by_a_seven_day_reset_that_comes_first():
    b = admission.band(_week_rows(77), NOW, rules.admission({}), tz=UTC)
    # T 77: one main thread, a 0.10 x 77 = 7.7; room: 79.7 + n x 0.15 x 15 + 3 <= 97, n = 6
    assert (b["P"], b["peak"], b["room"], b["P7"]) == (72, 79.7, 6, 41)
    # resetsAt stays the five-hour reset (the pacing rule wakes there: fix round F3)
    assert (b["resetsAt"], b["until"], b["bound"]) == ("2026-10-12T16:39:00+00:00",
                                                       "2026-10-12T14:10:00+00:00", "seven_day")


def test_the_band_keeps_the_five_hour_reset_when_the_seven_day_one_is_later():
    b = admission.band(_week_rows(300), NOW, rules.admission({}), tz=UTC)
    assert (b["peak"], b["resetsAt"], b["until"], b["bound"]) == (
        94.6, "2026-10-12T16:39:00+00:00", "2026-10-12T16:39:00+00:00", "five_hour")


@pytest.mark.parametrize("P,room", [(95, 0), (50, 19)])
def test_f2_room_near_the_weekly_reset_costs_each_spawn_over_the_five_hour_window(P, room):
    """Fix round F2: the week resets in 2 minutes, the five-hour window in 150. a·T runs to
    the week (0.10 x 2 = 0.2); each spawn costs 0.15 x min(150, 15) = 2.25, not 0.15 x 2.
    P 50: 50.2 + 2.25 n + 3 <= 97 gives 19, where the week-costed spawn gave 99."""
    b = admission.band(_week_rows(2, P=P, five_in=150), NOW, rules.admission({}), tz=UTC)
    assert (b["bound"], b["peak"], b["room"]) == ("seven_day", round(P + 0.2, 2), room)


def test_the_band_line_says_week_resets_when_the_seven_day_reset_bounds_it():
    week = admission.band_line({**FULL, "until": "2026-10-12T14:00:00+00:00", "bound": "seven_day"}, NOW)
    assert week == LINE.replace(" · resets 14:05 (1h12)", " · week resets 14:00 (1h07), 5h 14:05")
    five = {**FULL, "until": FULL["resetsAt"], "bound": "five_hour"}
    assert admission.band_line(five, NOW) == LINE
    # a seven-day bound with no readable until: the five-hour reset as before
    assert admission.band_line({**FULL, "bound": "seven_day"}, NOW) == LINE


def test_python_draws_the_module_s_week_fixture_line():
    _, _, now = _fixture()
    text = (HOOKS_DIR / ("session.test." + "ts")).read_text()
    band = re.search(r"^const BAND_WEEK = '(.*)'$", text, re.M).group(1)
    line = re.search(r"^const BAND_WEEK_LINE = '(.*)'$", text, re.M).group(1)
    assert "week resets" in line and admission.band_line(json.loads(band), now) == line


# ---- Packet al5-band: the API lane's running agents of this session, on the owner's band ----

def _api_fixture() -> tuple:
    """`API_CASES` and `API_NONE` from the module's test: [entry, records, line] each, and the
    record sets that count nothing; a record is an object (its JSON text) or a string. A
    string's quotes are escaped as the module's literal needs them (`\\"`), so the literal is
    read as JavaScript reads it: `\\\\`, `\\'` and `\\"` each stand for their second character."""
    text = (HOOKS_DIR / ("session.test." + "ts")).read_text(encoding="utf-8")
    js = lambda lit: re.sub(r"\\(['\"\\])", r"\1", lit)
    get = lambda name: json.loads(js(re.search(rf"^const {name} = '(.*)'$", text, re.M).group(1)))
    return get("API_CASES"), get("API_NONE"), [
        (json.loads(re.search(rf"^const {b} = '(.*)'$", text, re.M).group(1)),
         re.search(rf"^const {b}_LINE = '(.*)'$", text, re.M).group(1))
        for b in ("BAND", "BAND_NONE", "BAND_WEEK_ONLY")]


def _texts(recs: list) -> list:
    return [r if isinstance(r, str) else json.dumps(r) for r in recs]


def test_api_part_draws_the_module_s_cases():
    cases, _, _ = _api_fixture()
    _, _, now = _fixture()
    assert len(cases) >= 6
    for entry, recs, line in cases:
        assert admission.band_line(entry, now, api=_texts(recs)) == line, line
    lines = [c[2] for c in cases]
    assert any(" · api 3 · " in x for x in lines)
    assert any(x.endswith(" · api 1") for x in lines)
    assert any("api 4" in x for x in lines)        # two records summed


def test_api_part_stands_after_the_helpers_part_in_each_form():
    cases, _, forms = _api_fixture()
    _, _, now = _fixture()
    for entry, pin in forms:
        rec = {"schema": "agentik.api.live/1", "fanout": "f1", "running": [{"run": "r1", "type": "review"}],
               "beat": "2026-10-12T11:59:50Z", "ended": None}
        line = admission.band_line(entry, now, api=[json.dumps(rec)])
        helpers = re.search(r"helpers \d+/\d+|\d+ helpers?", pin).group(0)
        assert line == pin.replace(helpers, helpers + " · api 1", 1)


def test_api_none_draws_the_pin_s_line_in_all_three_forms():
    _, none, forms = _api_fixture()
    _, _, now = _fixture()
    assert len(none) >= 6
    for entry, pin in forms:
        assert admission.band_line(entry, now) == pin
        for recs in none:
            assert admission.band_line(entry, now, api=_texts(recs)) == pin, recs
            assert admission.band_line(entry, now, 80, api=_texts(recs)) == admission.band_line(entry, now, 80)


def test_api_none_holds_what_the_mod_refuses_beats_of_other_digits_and_json_s_constants():
    """al5-band fix 1 R2: a beat of fullwidth or Arabic-Indic digits, and a record that holds
    `NaN`, `Infinity` or `-Infinity`, count nothing in Python as in the Mod (whose regex and
    JSON.parse refuse them); each row of the fixture both twins read draws the pin's line."""
    _, none, forms = _api_fixture()
    _, _, now = _fixture()
    texts = [t for recs in none for t in _texts(recs)]
    beats = [json.loads(t).get("beat") for t in texts if t.startswith("{\"schema\"") and "NaN" not in t
             and "Infinity" not in t]
    assert "\uff12\uff10\uff12\uff16-\uff11\uff10-\uff11\uff12T\uff11\uff11:\uff15\uff19:\uff15\uff10Z" in beats
    assert "\u0662\u0660\u0662\u0666-\u0661\u0660-\u0661\u0662T\u0661\u0661:\u0665\u0669:\u0665\u0660Z" in beats
    assert "2026-10-12T11:59:50.\u0665Z" in beats
    for const in ("NaN", "Infinity", "-Infinity"):
        rows = [t for t in texts if f'"queued": {const},' in t]
        assert len(rows) == 1, const
        assert admission.api_part(rows, now) is None
        assert admission.api_part([rows[0].replace(const, "1")], now) == "api 1"
    for entry, pin in forms:
        for recs in none[-6:]:
            assert admission.band_line(entry, now, api=_texts(recs)) == pin, recs


LIVE = {"schema": "agentik.api.live/1", "fanout": "f1", "pid": 4242, "session": SID,
        "running": [{"run": "r1", "type": "explore"}, {"run": "r2", "type": "explore"},
                    {"run": "r3", "type": "review"}], "queued": 2, "ended": None}


def _live(beat_age_s: float = 2, **kw) -> str:
    beat = (datetime.now(UTC) - timedelta(seconds=beat_age_s)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return json.dumps({**LIVE, "beat": beat, **kw})


def test_api_part_counts_and_sums_records_read_from_a_folder(tmp_path):
    d = tmp_path / "live" / SID
    d.mkdir(parents=True)
    (d / "f1.json").write_text(_live())
    texts = admission.api_records(d)
    assert admission.api_part(texts, datetime.now(UTC)) == "api 3"
    (d / "f2.json").write_text(_live(running=[{"run": "r9", "type": "review"}]))
    texts = admission.api_records(d)
    assert admission.api_part(texts, datetime.now(UTC)) == "api 4"


def test_api_part_folder_is_the_account_s_home_never_home_or_xdg(tmp_path):
    import pwd
    home = pwd.getpwuid(os.getuid()).pw_dir
    assert admission.api_folder(SID) == Path(home, ".local/state/agentik-agents/api/live", SID)
    assert str(admission.api_folder(SID)).startswith(home) and os.environ["HOME"] != home
    assert admission.api_folder(SID, tmp_path) == tmp_path / ".local/state/agentik-agents/api/live" / SID
    for bad in (None, "", "../x", "a/b", "x" * 129, "a\n", 7):
        assert admission.api_folder(bad, tmp_path) is None


def test_api_none_from_a_folder_ended_stale_foreign_torn_or_a_fifo(tmp_path):
    import time
    d = tmp_path / "live" / SID
    d.mkdir(parents=True)
    now = datetime.now(UTC)
    assert admission.api_part(admission.api_records(tmp_path / "absent"), now) is None
    assert admission.api_part(admission.api_records(d), now) is None
    (d / "a.json").write_text(_live(ended="2026-10-12T11:59:00Z"))
    (d / "b.json").write_text(_live(beat_age_s=31))
    (d / "c.json").write_text(_live(schema="agentik.api.live/2"))
    (d / "d.json").write_text("{not json")
    (d / "e.json").mkdir()
    os.symlink(d / "a.json", d / "f.json")
    os.mkfifo(d / "g.json")
    t0 = time.monotonic()
    texts = admission.api_records(d)
    assert time.monotonic() - t0 < scaled(1.0)                       # the FIFO never hangs the read
    assert admission.api_part(texts, datetime.now(UTC)) is None
    assert len(texts) == 4                                   # a, b, c, d: no folder, link or pipe
    band = {"window": "none", "P7": 62, "running": 3}
    assert admission.band_line(band, now, api=texts) == admission.band_line(band, now)


def test_api_none_bounds_the_read_at_16_files_and_64_kb(tmp_path):
    d = tmp_path / "live" / SID
    d.mkdir(parents=True)
    (d / "big.json").write_text(_live(pad="x" * (64 * 1024)))
    assert admission.api_records(d) == []
    for i in range(20):
        (d / f"f{i:02d}.json").write_text(_live(running=[{"run": f"r{i}", "type": "review"}]))
    (d / "notes.txt").write_text(_live())
    texts = admission.api_records(d)
    assert len(texts) == 16
    assert admission.api_part(texts, datetime.now(UTC)) == "api 16"


def test_api_none_from_a_folder_that_cannot_be_read(tmp_path):
    d = tmp_path / "live" / SID
    d.mkdir(parents=True)
    (d / "f1.json").write_text(_live())
    d.chmod(0)
    try:
        assert admission.api_records(d) == [] or os.geteuid() == 0
    finally:
        d.chmod(0o700)


def test_api_none_the_prompt_hook_s_line_is_the_model_s_and_leaves_the_part_out(monkeypatch, tmp_path):
    """R6: the model's line and the owner's band are told apart at the call; the lane's own hook
    tells the model, so the prompt hook never reads the lane's folder."""
    d = tmp_path / "live" / SID
    d.mkdir(parents=True)
    (d / "f1.json").write_text(_live())
    monkeypatch.setattr(admission, "api_folder", lambda sid, home=None: d)
    monkeypatch.setattr(hooks, "used_pct", lambda *a, **k: 97.0)
    now = datetime.now(UTC)
    record({"kind": "reading", "rateLimits": lim(72, now + timedelta(hours=2))}, now)
    out = hooks.user_prompt_submit({"session_id": SID})["hookSpecificOutput"]["additionalContext"]
    assert "5h 72% → " in out and " · api " not in out


def test_api_clip_cuts_the_line_at_80_columns_as_the_others_are():
    cases, _, _ = _api_fixture()
    _, _, now = _fixture()
    entry, recs, line = next(c for c in cases if len(c[2]) > 60)    # al15c: `api N` is short
    clipped = admission.band_line(entry, now, 60, api=_texts(recs))
    assert len(clipped) == 60 and clipped == line[:59] + "…"
    assert admission.band_line(entry, now, 200, api=_texts(recs)) == line


# ---- Packet al15c-band-words: the owner's band says `sub N · api N`, this session's ----

OTHER = "test-sess-9999-8888-7777"


def _sub_cases() -> list:
    """`SUB_CASES` from the module's test: [band.json, session, lane records, line] each."""
    text = (HOOKS_DIR / ("session.test." + "ts")).read_text(encoding="utf-8")
    return json.loads(re.search(r"^const SUB_CASES = '(.*)'$", text, re.M).group(1))


def _theirs(t, aid, sid=OTHER):
    return {**spawn(t, aid), "session": sid}


def test_b1_b2_b3_python_draws_the_module_s_sub_cases():
    _, _, now = _fixture()
    cases = _sub_cases()
    assert len(cases) >= 12
    for raw, sid, recs, line in cases:
        b = admission.session_band(raw, sid)
        got = admission.band_line(b, now, api=_texts(recs), sub=admission.sub_count(raw, sid))
        assert got == line, line
    lines = [c[3] for c in cases]
    assert any(" · sub 0 · " in x for x in lines) and any(" · sub 1 · " in x for x in lines)
    assert any(" · sub 3 · api 2 · " in x for x in lines)                   # B3: sub, then api
    assert any(x.endswith(" · sub 2 · api 2") for x in lines)               # the `none` form


@pytest.mark.parametrize("raw,sid,n", [
    (None, SID, 0), ({}, SID, 0), ({"subs": None}, SID, 0), ({"subs": {SID: 2}}, None, 0),
    ({"subs": {SID: 2}}, SID, 2), ({"subs": {SID: 2.0}}, SID, 2), ({"subs": {SID: float("inf")}}, SID, 0),
    ({"subs": {SID: True}}, SID, 0), ({"subs": {SID: -1}}, SID, 0), ({"subs": {SID: "2"}}, SID, 0),
])
def test_b4_sub_count_reads_0_from_what_cannot_be_read(raw, sid, n):
    assert admission.sub_count(raw, sid) == n


def test_b1_subs_counts_this_session_s_helpers_in_flight_while_another_session_runs_its_own():
    seeds = rules.admission({})["seeds"]
    theirs = [_theirs(at(12, 40), "o1"), _theirs(at(12, 41), "o2")]
    assert admission.subs(theirs, NOW, seeds) == {OTHER: 2}                     # zero of ours
    one = theirs + [spawn(at(12, 45), "h1")]
    assert admission.subs(one, NOW, seeds) == {OTHER: 2, SID: 1}
    three = one + [spawn(at(12, 46), "h2"), spawn(at(12, 47), "h3"), spawn(at(12, 48), "h4"),
                   done(at(12, 50), "h2", 4)]
    assert admission.subs(three, NOW, seeds) == {OTHER: 2, SID: 3}
    old = [spawn(at(12) - timedelta(days=2), "h9")]  # aged out, as `running` ages it out
    assert admission.subs(old, NOW, seeds) == {}
    assert admission.band([reading(at(12, 50), 72, RESETS)] + old, NOW, rules.admission({}), tz=UTC)["running"] == 0


def test_b1_band_json_carries_subs_and_the_owner_s_line_reads_this_session_s():
    _write("ledger.jsonl", [_theirs(at(12, 40), "o1"), _theirs(at(12, 41), "o2"),
                            spawn(at(12, 45), "h1"), spawn(at(12, 46), "h2"), spawn(at(12, 47), "h3")])
    record({"kind": "reading", "rateLimits": lim(72)}, at(12, 53))
    raw = band_file()
    assert raw["subs"] == {OTHER: 2, SID: 3} and raw["running"] == 5        # the login's stays
    line = admission.band_line(admission.session_band(raw, SID), NOW, sub=admission.sub_count(raw, SID))
    assert line.endswith(" · sub 3") and "helpers" not in line
    model = admission.band_line(admission.session_band(raw, SID), NOW)      # the model's line
    assert re.search(r" · helpers 5/\d+$", model) and "sub " not in model


def test_b1_no_helper_in_flight_writes_no_subs():
    record({"kind": "reading", "rateLimits": lim(72)}, at(12, 53))
    assert "subs" not in band_file()
