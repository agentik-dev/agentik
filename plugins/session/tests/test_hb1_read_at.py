"""Row hb1-banner-usage, landing L7 (a) and L8: `band()` stamps each entry `read_at`, the time
of its newest five-hour reading, as whole UTC epoch seconds, so the harness's status line can
tell an older band figure from a session's newer one. Nothing else of the band changes."""
import json
import os
import re
from datetime import datetime, timedelta, timezone

from claude_session import admission, config, rules

UTC = timezone.utc
SID = "test-sess-hb1-read-at"
RESETS = datetime(2026, 10, 12, 14, 5, tzinfo=UTC)
NOW = datetime(2026, 10, 12, 12, 53, tzinfo=UTC)


def at(h, m=0, s=0, us=0):
    return datetime(2026, 10, 12, h, m, s, us, tzinfo=UTC)


def iso(t):
    return t.astimezone(UTC).isoformat()


def reading(t, pct, resets=RESETS, seven=None, sid=SID, ts=None):
    lim = [{"kind": "five_hour", "percentUsed": pct, "resetsAt": iso(resets)}]
    if seven is not None:
        lim.append({"kind": "seven_day", "percentUsed": seven,
                    "resetsAt": iso(at(23) + timedelta(days=3))})
    return {"ts": ts or iso(t), "session": sid, "kind": "reading", "rateLimits": lim}


def test_read_at_is_the_newest_five_hour_reading_s_time():
    rows = [reading(at(12, 20), 72, seven=41), reading(at(12), 60)]
    b = admission.band(rows, NOW, rules.admission({}), tz=UTC)
    assert b["read_at"] == int(at(12, 20).timestamp())
    assert b["P"] == 72                       # the same reading's figure


def test_read_at_is_whole_utc_epoch_seconds_in_any_zone():
    # L8: never a local or formatted time, and never a fraction of a second.
    zone = timezone(timedelta(hours=-5))
    rows = [reading(at(12, 20), 72, ts=iso(at(12, 20, 30, 700000)).replace("+00:00", "Z"))]
    b = admission.band(rows, NOW, rules.admission({}), tz=zone)
    assert type(b["read_at"]) is int
    assert b["read_at"] == int(at(12, 20, 30).timestamp())
    assert b["resetsAt"].endswith("-05:00")   # the band's other times stay local, as before


def test_each_account_entry_has_its_own_read_at():
    a = reading(at(12, 10), 50, seven=30)
    b = reading(at(12, 40), 20, seven=10, sid="other-sess")
    b["rateLimits"][1]["resetsAt"] = iso(at(23) + timedelta(days=5))
    out = admission.bands([a, b], NOW, rules.admission({}), tz=UTC)
    stamps = sorted(e["read_at"] for e in out["accounts"].values())
    assert stamps == [int(at(12, 10).timestamp()), int(at(12, 40).timestamp())]
    assert out["read_at"] in stamps           # the top level is the current login's entry


def test_an_entry_with_no_five_hour_reading_has_no_read_at():
    # `_band_none`'s week entry names no five-hour reading: it carries no read_at, so the
    # status line reads 0 and never replaces a payload figure from it.
    b = admission.band([reading(at(9), 50, resets=at(10))], NOW, rules.admission({}), tz=UTC)
    assert "read_at" not in b


def test_band_json_carries_read_at_as_a_json_integer():
    admission.record(SID, json.dumps({"kind": "reading", "rateLimits": [
        {"kind": "five_hour", "percentUsed": 72, "resetsAt": iso(RESETS)}]}),
        dict(os.environ), at(12, 1, 0, 400000))
    text = (config.state_dir(os.environ) / "admission" / "band.json").read_text()
    assert json.loads(text)["read_at"] == int(at(12, 1).timestamp())
    assert re.search(r'"read_at": \d+[,}]', text)


# ---- L11 (review 3 B1): a session whose readings carry no seven-day reset is a login of its own

A_SID, B_SID = "login-a-sess", "login-b-sess"


def _mixed():
    # Login A: 5h 14 and week 22, read 20 min ago. Login B: no seven-day part, 5h 80, its
    # five-hour reset 20 s after A's, read 2 min ago (the newest five-hour reading).
    return [reading(at(12, 33), 14, seven=22, sid=A_SID),
            reading(at(12, 51), 80, resets=RESETS + timedelta(seconds=20), sid=B_SID)]


def test_a_login_without_a_week_reset_never_lends_its_figure_to_another_login_s_week():
    out = admission.bands(_mixed(), NOW, rules.admission({}), tz=UTC)
    assert out["P"] == 14                     # A's own figure, never B's 80
    assert out["read_at"] == int(at(12, 33).timestamp())
    assert out["week_resets"] == iso(at(23) + timedelta(days=3))
    # nothing else of the band changes; L16: its map names A's session alone, never B's
    assert "accounts" not in out
    assert out["sessions"] == {A_SID: admission.account(_mixed()[0]["rateLimits"])}


def test_the_band_the_writer_writes_draws_a_s_own_figure_for_a_s_session():
    env = dict(os.environ)
    for sid, row, t in ((A_SID, _mixed()[0], at(12, 33)), (B_SID, _mixed()[1], at(12, 51))):
        obj = {"kind": "reading", "rateLimits": row["rateLimits"]}
        admission.record(sid, json.dumps(obj), env, t)
    b = json.loads((config.state_dir(env) / "admission" / "band.json").read_text())
    drawn = admission.session_band(b, A_SID)
    assert (drawn["P"], drawn["P7"]) == (14, 22)
    assert drawn["read_at"] == int(at(12, 33).timestamp())


def test_with_no_keyed_login_the_band_is_every_line_s_as_before():
    rows = [reading(at(12, 33), 14, sid=A_SID), reading(at(12, 51), 80, sid=B_SID)]
    out = admission.bands(rows, NOW, rules.admission({}), tz=UTC)
    # L16: the band gains its map alone, which names no session, since none has a login
    assert out == {**admission.band(rows, NOW, rules.admission({}), tz=UTC), "sessions": {}}
    assert out["P"] == 80


def test_with_every_session_keyed_the_band_is_unchanged():
    rows = [reading(at(12, 33), 14, seven=22, sid=A_SID), reading(at(12, 51), 30, seven=23, sid=B_SID)]
    out = admission.bands(rows, NOW, rules.admission({}), tz=UTC)
    key = admission.account(rows[0]["rateLimits"])
    # L16: the band gains its map alone, each session tied to the one login
    assert out == {**admission.band(rows, NOW, rules.admission({}), tz=UTC),
                   "sessions": {A_SID: key, B_SID: key}}
    assert out["P"] == 30


# ---- L16 (build 5's decide; it completes L12): the map of sessions in every band

def test_a_single_login_band_maps_each_of_its_sessions_to_its_login():
    rows = [reading(at(12, 33), 14, seven=22, sid=A_SID), reading(at(12, 51), 30, seven=23, sid=B_SID)]
    out = admission.bands(rows, NOW, rules.admission({}), tz=UTC)
    key = admission.account(rows[0]["rateLimits"])
    assert key is not None and "accounts" not in out
    assert out["sessions"] == {A_SID: key, B_SID: key}
    # every other key is the single login's entry, as before
    assert {k: v for k, v in out.items() if k != "sessions"} == admission.band(
        rows, NOW, rules.admission({}), tz=UTC)


def test_the_single_login_map_keeps_the_newest_sessions(monkeypatch):
    monkeypatch.setattr(admission, "MAX_SESSIONS", 2)
    rows = [reading(at(12, m), 14, seven=22, sid=f"s-{m}") for m in (10, 30, 20)]
    out = admission.bands(rows, NOW, rules.admission({}), tz=UTC)
    assert sorted(out["sessions"]) == ["s-20", "s-30"]


def test_band_json_of_one_login_names_the_writer_s_session():
    env = dict(os.environ)
    row = reading(at(12, 33), 14, seven=22)
    admission.record(SID, json.dumps({"kind": "reading", "rateLimits": row["rateLimits"]}),
                     env, at(12, 33))
    b = json.loads((config.state_dir(env) / "admission" / "band.json").read_text())
    assert "accounts" not in b
    assert b["sessions"] == {SID: admission.account(row["rateLimits"])}
    assert admission.session_band(b, SID) is b         # the top level, as before


# ---- L14 (review 3 N3): the week's figure is gated by its own reading's time

def test_week_read_at_is_the_newest_seven_day_reading_s_time():
    # The newest five-hour reading carries no seven-day part; the week's 70 is 50 min older.
    rows = [reading(at(12, 3, 40, 500000), 10, seven=70), reading(at(12, 52), 12)]
    b = admission.band(rows, NOW, rules.admission({}), tz=timezone(timedelta(hours=-5)))
    assert b["read_at"] == int(at(12, 52).timestamp())
    assert type(b["week_read_at"]) is int
    assert b["week_read_at"] == int(at(12, 3, 40).timestamp())
    assert b["P7"] == 70                      # the same reading's figure


def test_week_read_at_follows_the_week_s_own_newest_reading():
    rows = [reading(at(12, 3), 10, seven=70), reading(at(12, 40), 12, seven=71)]
    b = admission.band(rows, NOW, rules.admission({}), tz=UTC)
    assert b["week_read_at"] == b["read_at"] == int(at(12, 40).timestamp())


def test_an_entry_with_no_week_reading_has_no_week_time():
    b = admission.band([reading(at(12, 20), 72)], NOW, rules.admission({}), tz=UTC)
    assert b["P7"] is None and b["week_read_at"] is None
    # Nor has `_band_none`'s, whose key is null too (row s4-statusline-idle-week R1).
    b = admission.band([reading(at(9), 50, resets=at(10))], NOW, rules.admission({}), tz=UTC)
    assert b["P7"] is None and b["week_read_at"] is None


def test_a_login_with_no_five_hour_window_stamps_its_week():
    # Row s4-statusline-idle-week R1: the newest seven-day reading's time, so the status line of
    # an idle session replaces its older figure; no `read_at` or `read_keyed`, which gate the
    # five-hour figure.
    week = {"kind": "seven_day", "resetsAt": iso(at(23) + timedelta(days=3))}
    rows = [{"ts": iso(t), "session": SID, "kind": "reading",
             "rateLimits": [dict(week, percentUsed=pct)]}
            for t, pct in ((at(12, 40, 30, 700000), 42), (at(12), 41))]
    b = admission.bands(rows, NOW, rules.admission({}), tz=timezone(timedelta(hours=-5)))
    for entry in [b, *b["accounts"].values()]:
        assert (entry["window"], entry["P7"]) == ("none", 42)
        assert type(entry["week_read_at"]) is int
        assert entry["week_read_at"] == int(at(12, 40, 30).timestamp())
        assert "read_at" not in entry and "read_keyed" not in entry


def test_the_week_before_a_first_five_hour_reading_is_stamped():
    # `_band_none` writes this entry too: a five-hour login whose last window is over.
    b = admission.band([reading(at(9), 50, resets=at(10), seven=40)], NOW, rules.admission({}), tz=UTC)
    assert (b["window"], b["P7"], b["week_read_at"]) == ("five_hour", 40, int(at(9).timestamp()))
    assert "read_at" not in b and "read_keyed" not in b


def test_band_json_carries_week_read_at_as_a_json_integer():
    admission.record(SID, json.dumps({"kind": "reading", "rateLimits": [
        {"kind": "five_hour", "percentUsed": 72, "resetsAt": iso(RESETS)},
        {"kind": "seven_day", "percentUsed": 30, "resetsAt": iso(at(23) + timedelta(days=3))}]}),
        dict(os.environ), at(12, 1, 0, 400000))
    text = (config.state_dir(os.environ) / "admission" / "band.json").read_text()
    assert json.loads(text)["week_read_at"] == int(at(12, 1).timestamp())
    assert re.search(r'"week_read_at": \d+[,}]', text)


# ---- L17 (review 4 B1): a five-hour figure from a reading with no seven-day reset never
# replaces another session's figure; the writer stamps `read_keyed` beside `read_at`

S_SID = "switch-sess"


def _switch():
    # Review 4's case `switch`. Login A's session reads 5h 14 and week 22 twenty minutes ago.
    # Session S reads login A ten minutes ago, then, after a login switch to a login with no
    # seven-day reset, 5h 80 two minutes ago, its five-hour reset 20 s after A's.
    return [reading(at(12, 33), 14, seven=22, sid=A_SID),
            reading(at(12, 43), 15, seven=22, sid=S_SID),
            reading(at(12, 51), 80, resets=RESETS + timedelta(seconds=20), sid=S_SID)]


def test_switch_the_writer_s_band_tells_login_a_s_session_its_five_hour_reading_had_no_week():
    env = dict(os.environ)
    for row in _switch():
        obj = {"kind": "reading", "rateLimits": row["rateLimits"]}
        admission.record(row["session"], json.dumps(obj), env, datetime.fromisoformat(row["ts"]))
    b = json.loads((config.state_dir(env) / "admission" / "band.json").read_text())
    drawn = admission.session_band(b, A_SID)
    # the entry's newest five-hour reading is the switched login's, which carries no week
    assert drawn["read_at"] == int(at(12, 51).timestamp())
    assert drawn["read_keyed"] is False
    assert re.search(r'"read_keyed": false[,}]', json.dumps(b))


def test_read_keyed_is_true_where_the_newest_five_hour_reading_carries_the_login_s_week():
    b = admission.band(_switch()[:2], NOW, rules.admission({}), tz=UTC)
    assert (b["read_at"], b["read_keyed"]) == (int(at(12, 43).timestamp()), True)
    # N3's case: the login's own newest reading drops its seven-day part
    b = admission.band([reading(at(12, 3), 10, seven=70), reading(at(12, 52), 12)], NOW,
                       rules.admission({}), tz=UTC)
    assert b["read_keyed"] is False
    # with no keyed login at all, no reading carries a week
    b = admission.band([reading(at(12, 20), 72)], NOW, rules.admission({}), tz=UTC)
    assert b["read_keyed"] is False


def test_each_account_entry_stamps_its_own_reading_s_week():
    a = reading(at(12, 10), 50, seven=30)
    b = reading(at(12, 40), 20, seven=10, sid="other-sess")
    b["rateLimits"][1]["resetsAt"] = iso(at(23) + timedelta(days=5))
    switched = reading(at(12, 50), 80, resets=RESETS + timedelta(seconds=20))   # A's session
    out = admission.bands([a, b, switched], NOW, rules.admission({}), tz=UTC)
    stamps = {k: (e["read_at"], e["read_keyed"]) for k, e in out["accounts"].items()}
    assert stamps == {admission.account(a["rateLimits"]): (int(at(12, 50).timestamp()), False),
                      admission.account(b["rateLimits"]): (int(at(12, 40).timestamp()), True)}


def test_an_entry_with_no_five_hour_reading_has_no_read_keyed():
    b = admission.band([reading(at(9), 50, resets=at(10), seven=40)], NOW, rules.admission({}), tz=UTC)
    assert "read_keyed" not in b


# ---- L21 (review 5 B1 and N1): `read_keyed` comes from the picked reading's own row; no pair
# of time and session is matched, since the ledger's times are whole seconds

O_SID = "other-a-sess"


def _written(rows):
    """band.json as the session's own writer leaves it after recording `rows` in order."""
    env = dict(os.environ)
    for row in rows:
        obj = {"kind": "reading", "rateLimits": row["rateLimits"]}
        admission.record(row["session"], json.dumps(obj), env, datetime.fromisoformat(row["ts"]))
    return json.loads((config.state_dir(env) / "admission" / "band.json").read_text())


def test_same_second_an_unkeyed_reading_after_its_session_s_keyed_one_is_stamped_false():
    # Review 5's case `same-second`: as `switch`, but S's keyed reading (5h 15, week 22) and
    # its unkeyed one (5h 80) share one whole second, the unkeyed one the later line
    drawn = admission.session_band(_written([
        reading(at(12, 33), 14, seven=22, sid=A_SID),
        reading(at(12, 51, 0, 100000), 15, seven=22, sid=S_SID),
        reading(at(12, 51, 0, 600000), 80, resets=RESETS + timedelta(seconds=20), sid=S_SID)]), A_SID)
    assert (drawn["P"], drawn["read_at"]) == (80, int(at(12, 51).timestamp()))
    assert drawn["read_keyed"] is False


def test_another_session_s_keyed_reading_in_the_same_second_stamps_no_unkeyed_one():
    # Another session of login A reads 5h 20 with A's week in the second of S's unkeyed 80
    drawn = admission.session_band(_written([
        reading(at(12, 33), 14, seven=22, sid=A_SID),
        reading(at(12, 43), 15, seven=22, sid=S_SID),
        reading(at(12, 51), 20, seven=22, sid=O_SID),
        reading(at(12, 51), 80, resets=RESETS + timedelta(seconds=20), sid=S_SID)]), A_SID)
    assert (drawn["P"], drawn["read_at"]) == (80, int(at(12, 51).timestamp()))
    assert drawn["read_keyed"] is False
    # appended to the same ledger: the same second's keyed reading, now the later line, is true
    drawn = admission.session_band(_written([
        reading(at(12, 51), 80, resets=RESETS + timedelta(seconds=20), sid=S_SID),
        reading(at(12, 51), 20, seven=22, sid=O_SID)]), A_SID)
    assert (drawn["P"], drawn["read_keyed"]) == (20, True)
