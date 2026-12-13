"""Row sw9a-session-hooks-s4: wish-list rows of `hooks.py`, `plug.py`, `gate.py` and
`ledger.py`. n596: a prompt held back by posture off drops the cache line's state, as pacing
off does. n597: a compaction drops the state even when the start raises, and a state that
cannot be removed never raises out of the hook."""
import json
import os

import pytest

from claude_session import hooks
from test_band import SID
from test_ux14_cache_line import LINE_1H, _cache, _on


def _state():
    return hooks._session_dir(SID, os.environ, fallback=False) / hooks.CACHE_LINE


def _resolved(session: dict) -> None:
    f = hooks._session_dir(SID, os.environ) / "resolved.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"session": session}))


# ---- n596 ---------------------------------------------------------------------------------

def test_n596_posture_off_then_on_says_the_line_again(monkeypatch):
    _on(monkeypatch)
    assert _cache() == [LINE_1H]
    assert _state().exists()
    _resolved({"posture": "off", "pacing": {"enabled": True}})
    assert _cache() == []                       # posture off: held back, and the state dropped
    assert not _state().exists()
    _resolved({"posture": "signal", "pacing": {"enabled": True}})
    assert _cache() == [LINE_1H]                # back on: said again
    assert _cache() == []


# ---- n597 ---------------------------------------------------------------------------------

def test_n597_a_start_that_raises_still_drops_the_state(monkeypatch):
    _on(monkeypatch)
    assert _cache() == [LINE_1H]
    assert _state().exists()

    def boom(payload, env):
        raise RuntimeError("start failed")

    monkeypatch.setattr(hooks, "_start_said", boom)
    monkeypatch.setattr(hooks, "_left_line", lambda payload, env: None)
    with pytest.raises(RuntimeError, match="start failed"):
        hooks.session_start({"session_id": SID, "source": "compact"})
    assert not _state().exists()


def test_n597_a_compaction_meeting_an_unremovable_state_never_raises(monkeypatch):
    _on(monkeypatch)
    assert _cache() == [LINE_1H]
    st = _state()
    st.unlink()
    st.mkdir()                                  # unlink() on a folder raises
    (st / "x").write_text("x")
    hooks.session_start({"session_id": SID, "source": "compact"})
    hooks._cache_line_drop({"session_id": SID}, os.environ)
    assert st.is_dir()


# ---- n593 ---------------------------------------------------------------------------------

@pytest.mark.parametrize("line", ["house_rules: null", "house_rules: ~", "house_rules:"])
def test_n593_a_null_user_line_leaves_the_shipped_default_the_source(tmp_path, line):
    from test_ux_hr_source import _is_default, _row, _user_file
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    _user_file(f"defaults:\n  {line}\n")
    row = _row(cwd, dict(os.environ))
    assert row["value"] == "on"
    _is_default(row["source"])
    assert [v["layer"] for v in row["values"]] == ["default"], row["values"]


def test_n593_a_user_off_is_still_the_source(tmp_path):
    from test_ux_hr_source import _row, _user_file
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    _user_file('defaults:\n  house_rules: "off"\n')
    row = _row(cwd, dict(os.environ))
    assert row["value"] == "off"
    assert row["source"]["layer"] == "user-defaults" and row["source"]["line"] == 2


# ---- n591 (ux-answers-hooks review 2, N4) -------------------------------------------------

def test_n591_the_block_merged_into_a_user_files_own_defaults_resolves(tmp_path):
    """The printed block, merged by hand into a user file that already has a `defaults:`
    block (ux3's setup writes `profile:`), resolves to it and keeps the other key."""
    from pathlib import Path
    from claude_session import resolver
    from test_ux_answers_hooks import SID as UXAH, _house_row
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    user = Path(os.environ["HOME"]) / ".claude" / "agentik" / "profiles.yaml"
    user.parent.mkdir(parents=True, exist_ok=True)
    user.write_text("defaults:\n  profile: frontier\n")
    block = _house_row(cwd)["change"]["block"]
    assert block.splitlines()[0] == "defaults:"
    merged = block.splitlines()[1].replace('"on"', '"off"')
    user.write_text("defaults:\n  profile: frontier\n" + merged + "\n")   # what the user does
    r = resolver.resolve(cwd, UXAH, dict(os.environ))
    assert r.sections["session"]["house_rules"] == "off"
    assert r.sections["session"]["profile"] == "frontier"
    row = _house_row(cwd)
    assert row["value"] == "off"
    assert row["source"]["layer"] == "user-defaults" and row["source"]["line"] == 3


# ---- n595: report's window compares instants, not date strings ----------------------------

@pytest.mark.parametrize("ended, kept", [
    ("2026-12-03T23:59:59+00:00", False),       # the day before the window
    ("2026-12-04T00:00:00+00:00", True),        # its first second
    ("2026-12-04T00:00:00Z", True),
    ("2026-12-04T00:00:00", True),              # no offset: UTC, as the writer stamps
    ("2026-12-03T20:00:00-05:00", True),        # 2026-12-04T01:00Z, cut by its local date
    ("2026-12-04T10:00:00+14:00", False),       # 2026-12-03T20:00Z, let in by its local date
    ("garbage", False),                         # malformed: only --all shows it
    ("unknown", False),
    (None, False),
    (1796413749, False),
])
def test_n595_the_window_compares_the_utc_day(ended, kept):
    from claude_session import ledger
    rows = [{"session": "s1", "ended": ended}]
    assert ledger.fold(rows, "2026-12-04")[0] == (rows if kept else [])
    assert ledger.fold(rows, None)[0] == rows   # --all: every row
