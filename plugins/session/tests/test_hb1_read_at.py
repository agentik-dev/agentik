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
