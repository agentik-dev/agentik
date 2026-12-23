"""Packet sb1-band-dollars: the band's api part shows the API lane's dollars today.

D1 `api N · $X today`, then ` · month over pace` past the month's pace, from the lane's
`<state>/spend.json`; another day's dollars and another month's pace hidden. D2 a file that is
missing, unreadable, malformed, of another schema or not a regular file draws the count alone.
D3 the dollars show with no agent live, `api · $X today`; nothing at zero dollars. The twins:
the module's SPEND_CASES and SPEND_NONE, which the Mod's tests draw, are drawn alike here.
"""
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from _timing import scaled
from claude_session import admission

UTC = timezone.utc
HOOKS_DIR = Path(__file__).resolve().parent.parent / "plugin" / "hooks"
NOW = datetime(2026, 10, 12, 12, 0, tzinfo=UTC)
SID = "sess-1"


def _module() -> str:
    p = HOOKS_DIR / ("session.test." + "ts")
    if not p.exists():
        pytest.skip("no plugin/hooks/*.ts: the classic path stands alone")
    return p.read_text(encoding="utf-8")


def _const(name: str):
    """A JSON constant of the module's test, read as JavaScript reads its literal."""
    m = re.search(rf"^const {name} = '(.*)'$", _module(), re.M)
    assert m, name
    return json.loads(re.sub(r"\\(['\"\\])", r"\1", m.group(1)))


def _text(s):
    return None if s is None else s if isinstance(s, str) else json.dumps(s)


def _texts(recs):
    return [r if isinstance(r, str) else json.dumps(r) for r in recs]


SPEND = {"schema": "agentik.api.spend/1", "day": "2026-10-12", "day_usd": 3.4, "month": "2026-10",
         "month_usd": 10.0, "max_month_usd": 100.0, "at": "2026-10-12T11:58:00Z"}
REC = {"schema": "agentik.api.live/1", "fanout": "f1", "running": [{"run": "r1", "type": "review"}],
       "beat": "2026-10-12T11:59:50Z", "ended": None}
BAND = {"window": "none", "running": 3}


def _spend(**kw) -> str:
    return json.dumps({**SPEND, **kw})


# ---- D1 ----

def test_d1_today_s_dollars_beside_the_count():
    assert admission.spend_part(_spend(), NOW) == "$3.40 today"
    assert admission.api_part([json.dumps(REC)], NOW, _spend()) == "api 1 · $3.40 today"
    assert admission.band_line(BAND, NOW, api=[json.dumps(REC)], spend=_spend()) \
        == "no 5h window · 3 helpers · api 1 · $3.40 today"


def test_d1_the_pace_beside_them_where_the_month_passes_it():
    # 12:00 on the 12th of a 31-day month: 11.5/31 of it gone, a pace of 37.096774 on 100
    assert admission.spend_part(_spend(month_usd=37.096774), NOW) == "$3.40 today"
    assert admission.spend_part(_spend(month_usd=37.096775), NOW) == "$3.40 today · month over pace"
    assert admission.api_part([json.dumps(REC)], NOW, _spend(month_usd=50)) \
        == "api 1 · $3.40 today · month over pace"


def test_d1_another_day_hidden():
    assert admission.spend_part(_spend(day="2026-10-11", month_usd=50), NOW) is None
    assert admission.api_part([json.dumps(REC)], NOW, _spend(day="2026-10-11")) == "api 1"
    late = NOW + timedelta(hours=12)           # the next UTC day, the file not yet rewritten
    assert admission.spend_part(_spend(), late) is None


def test_d1_another_month_s_pace_hidden():
    assert admission.spend_part(_spend(month="2026-09", month_usd=50), NOW) == "$3.40 today"
    assert admission.spend_part(_spend(max_month_usd=None, month_usd=50), NOW) == "$3.40 today"
    assert admission.spend_part(_spend(max_month_usd=0, month_usd=50), NOW) == "$3.40 today"
    assert admission.spend_part(_spend(max_month_usd=True, month_usd=50), NOW) == "$3.40 today"


def test_d1_rounds_as_python_s_two_places():
    for usd, money in ((0.125, "$0.12"), (0.375, "$0.38"), (2.675, "$2.67"), (3, "$3.00"),
                       (0.004, "$0.00"), (1234.5, "$1234.50")):
        assert admission.spend_part(_spend(day_usd=usd), NOW) == f"{money} today"


# ---- D2 ----

def test_d2_each_bad_text_gives_the_count_alone():
    for bad in [None, "", "{not json", "[1, 2]", '"x"', _spend(schema="agentik.api.spend/2"),
                json.dumps({k: v for k, v in SPEND.items() if k != "schema"}), _spend(day_usd="3.4"),
                _spend(day_usd=True), _spend(day_usd=-1), _spend(day_usd=None), _spend(day=20261012),
                _spend().replace("3.4", "NaN"), _spend().replace("3.4", "Infinity"),
                _spend().replace("3.4", "1e400"), _spend().replace("3.4", "1" + "0" * 400),
                _spend(day_usd=1e21), "[" * 100000]:
        assert admission.spend_part(bad, NOW) is None, bad
        assert admission.api_part([json.dumps(REC)], NOW, bad) == "api 1"
        assert admission.api_part([], NOW, bad) is None


def test_d2_a_month_figure_too_big_for_a_float_never_raises():
    assert admission.spend_part(_spend().replace("10.0", "1" + "0" * 400), NOW) \
        == "$3.40 today · month over pace"
    assert admission.spend_part(_spend().replace("100.0", "1" + "0" * 400), NOW) == "$3.40 today"


def _state(tmp_path) -> Path:
    live = tmp_path / "api" / "live" / SID
    live.mkdir(parents=True)
    return live


def test_d2_the_file_is_read_beside_the_live_folder(tmp_path):
    live = _state(tmp_path)
    assert admission.api_spend(live) is None                 # missing
    (tmp_path / "api" / "spend.json").write_text(_spend())
    assert admission.api_spend(live) == _spend()
    assert admission.api_part([], NOW, admission.api_spend(live)) == "api · $3.40 today"
    assert admission.api_spend(None) is None


@pytest.mark.parametrize("make", ["dir", "link", "fifo", "big", "unreadable", "not utf-8"])
def test_d2_a_file_not_regular_too_big_or_unreadable_is_none(tmp_path, make):
    live = _state(tmp_path)
    f = tmp_path / "api" / "spend.json"
    if make == "dir":
        f.mkdir()
    elif make == "link":
        (tmp_path / "other.json").write_text(_spend())
        os.symlink(tmp_path / "other.json", f)
    elif make == "fifo":
        os.mkfifo(f)
    elif make == "big":
        f.write_text(_spend(pad="x" * 4096))
    elif make == "unreadable":
        f.write_text(_spend())
        f.chmod(0)
    else:
        f.write_bytes(b'{"schema": "\xff"}')
    t0 = time.monotonic()
    try:
        got = admission.api_spend(live)
    finally:
        if make == "unreadable":
            f.chmod(0o600)
    assert time.monotonic() - t0 < scaled(1.0)                       # a FIFO never hangs the read
    assert got is None or (make == "unreadable" and os.geteuid() == 0)


# ---- D3 ----

def test_d3_the_dollars_with_no_agent_live_and_nothing_at_zero():
    assert admission.api_part([], NOW, _spend()) == "api · $3.40 today"
    assert admission.band_line(BAND, NOW, spend=_spend()) == "no 5h window · 3 helpers · api · $3.40 today"
    assert admission.api_part([], NOW, _spend(day_usd=0)) is None
    assert admission.band_line(BAND, NOW, spend=_spend(day_usd=0)) == admission.band_line(BAND, NOW)
    assert admission.api_part([json.dumps(REC)], NOW, _spend(day_usd=0, month_usd=50)) == "api 1"


def test_d3_the_prompt_hook_s_line_is_untouched():
    assert admission.band_line(BAND, NOW) == "no 5h window · 3 helpers"


# ---- The twins ----

def test_twin_band_line_draws_the_module_s_spend_cases():
    cases = _const("SPEND_CASES")
    assert len(cases) >= 12
    for entry, recs, spend, line in cases:
        assert admission.band_line(entry, NOW, api=_texts(recs), spend=_text(spend)) == line, line
    lines = [c[3] for c in cases]
    assert any(" · api 3 · $3.40 today · month over pace · " in x for x in lines)
    assert any(" · api · $" in x for x in lines)


def test_twin_the_module_s_spend_none_draws_the_count_alone():
    rec = _texts([REC])
    for spend in _const("SPEND_NONE"):
        assert admission.spend_part(_text(spend), NOW) is None, spend
        assert admission.band_line(BAND, NOW, api=rec, spend=_text(spend)) == "no 5h window · 3 helpers · api 1"
