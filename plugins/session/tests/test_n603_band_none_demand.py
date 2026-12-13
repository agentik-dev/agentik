"""Wish-list row n603 (rm-busy-hours review 1 N2): the TS twin's `BAND_NONE_CASES` keeps one
`none` case whose entry carries an old band.json's `demand` dict, so both twins pin that such a
file draws the plain line. Reads the module's test file only; writes nothing.
"""
import json

from claude_session import admission

from test_window_mode import _ts_fixture, _ts_now


def test_band_none_cases_hold_a_dict_demand_drawing_the_plain_line():
    now = _ts_now()
    cases = json.loads(_ts_fixture("BAND_NONE_CASES"))
    old = [(e, line) for e, line in cases if isinstance(e.get("demand"), dict)]
    assert old, "no BAND_NONE_CASES entry carries a dict demand"
    for entry, line in old:
        plain = {k: v for k, v in entry.items() if k != "demand"}
        assert entry.get("window") == "none"
        assert admission.band_line(entry, now) == line == admission.band_line(plain, now)
