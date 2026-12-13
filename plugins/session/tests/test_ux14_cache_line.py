"""Row ux14-cache-line R1: the prompt's cache line prints at a session's first prompt and
then only when its lifetime (TTL) or its idle-wake bound differs from the last one this
session printed, kept in the session's own state; it carries no usage figure, which the
meter's own line gives. Row ux14-cache-edges: a compaction, or a prompt on which pacing
is off, drops that state, so the line is said again; the figure goes in any form; the
fallbacks (no id, a failed write, a corrupt state file) say it every prompt."""
import json
import os
from datetime import datetime, timedelta, timezone

import pytest

from claude_session import hooks, rules, store
from test_band import SID, _context, lim, record

UTC = timezone.utc
OTHER = "test-sess-0000-1111-3333"
LINE_1H = "cache 1h (within plan usage): an idle wake waits at most 3300 s, so the cache survives"
LINE_5M = ("cache 5m (past plan usage): a wait past about 270 s misses anyway; an idle wait "
           "takes the long fallback, never an early wake to keep the cache")


def _cache(sid=SID) -> list:
    return [x for x in _context(hooks.user_prompt_submit({"session_id": sid}))
            if x.startswith("cache ")]


def test_r1_two_prompts_with_the_same_ttl_and_bound_print_it_once(monkeypatch):
    monkeypatch.setattr(hooks, "used_pct", lambda *a, **k: 97.0)
    now = datetime.now(UTC)
    record({"kind": "reading", "rateLimits": lim(72, now + timedelta(hours=2))}, now)
    assert _cache() == [LINE_1H]
    record({"kind": "reading", "rateLimits": lim(80, now + timedelta(hours=2))},
           now + timedelta(seconds=1))
    assert _cache() == []                       # the figure moved; the TTL and bound did not
    assert _cache() == []


def test_r1_a_ttl_change_prints_it_again(monkeypatch):
    monkeypatch.setattr(hooks, "used_pct", lambda *a, **k: 97.0)
    now = datetime.now(UTC)
    record({"kind": "reading", "rateLimits": lim(72, now + timedelta(hours=2))}, now)
    assert _cache() == [LINE_1H]
    record({"kind": "reading", "rateLimits": lim(100, now + timedelta(hours=2))},
           now + timedelta(seconds=1))
    assert _cache() == [LINE_5M]
    assert _cache() == []
    record({"kind": "reading", "rateLimits": lim(40, now + timedelta(hours=2))},
           now + timedelta(seconds=2))
    assert _cache() == [LINE_1H]                # back to 1h: differs from the last printed


def test_r1_a_bound_change_prints_it_again(monkeypatch):
    monkeypatch.setattr(hooks, "used_pct", lambda *a, **k: 97.0)
    now = datetime.now(UTC)
    record({"kind": "reading", "rateLimits": lim(72, now + timedelta(hours=2))}, now)
    assert _cache() == [LINE_1H]
    monkeypatch.setitem(rules.WARM, "1h", 3000)
    assert _cache() == [LINE_1H.replace("3300", "3000")]
    assert _cache() == []


def test_r1_a_fresh_session_prints_it_at_its_first_prompt(monkeypatch):
    monkeypatch.setattr(hooks, "used_pct", lambda *a, **k: 97.0)
    now = datetime.now(UTC)
    record({"kind": "reading", "rateLimits": lim(72, now + timedelta(hours=2))}, now)
    assert _cache() == [LINE_1H]
    assert _cache() == []
    assert _cache(OTHER) == [LINE_1H]
    assert _cache(OTHER) == []


def test_r1_the_line_carries_no_usage_figure():
    assert rules.hint("1h", "within plan usage, 7d 93%") == LINE_1H
    assert rules.hint("1h", "within plan usage, 5h 41.5%") == LINE_1H
    assert rules.hint("5m", "past plan usage, 7d 100%") == LINE_5M
    assert rules.hint("5m", "promptCacheTtl, project settings").startswith(
        "cache 5m (promptCacheTtl, project settings): ")


def _on(monkeypatch):
    monkeypatch.setattr(hooks, "used_pct", lambda *a, **k: 97.0)
    now = datetime.now(UTC)
    record({"kind": "reading", "rateLimits": lim(72, now + timedelta(hours=2))}, now)


def _pacing(on: bool) -> None:
    """The session's resolved pacing set by hand: a start resolves the test home's profile."""
    resolved = hooks._session_dir(SID, os.environ) / "resolved.json"
    resolved.parent.mkdir(parents=True, exist_ok=True)
    resolved.write_text(json.dumps({"session": {"pacing": {"enabled": on}}}))


def test_edges_r1_a_compaction_between_two_prompts_says_the_line_again(monkeypatch):
    _on(monkeypatch)
    assert _cache() == [LINE_1H]
    assert _cache() == []
    hooks.session_start({"session_id": SID, "source": "compact"})
    _pacing(True)
    assert _cache() == [LINE_1H]
    assert _cache() == []


def test_edges_r1_a_resume_keeps_the_state(monkeypatch):
    _on(monkeypatch)
    assert _cache() == [LINE_1H]
    hooks.session_start({"session_id": SID, "source": "resume"})
    _pacing(True)
    assert _cache() == []                       # only a compaction drops it


def test_edges_r2_pacing_off_then_on_says_the_line_again(monkeypatch):
    _on(monkeypatch)
    assert _cache() == [LINE_1H]
    _pacing(False)
    assert _cache() == []                       # pacing off: held back
    _pacing(True)
    assert _cache() == [LINE_1H]                # back on: said again
    assert _cache() == []


@pytest.mark.parametrize("why", ["within plan usage, 5h 1e-05%", "within plan usage, 5h -3%",
                                 "within plan usage, 7d 1e+06%", "within plan usage, 7d 41.5%"])
def test_edges_r3_a_figure_in_any_form_is_dropped(why):
    assert rules.hint("1h", why) == LINE_1H


def test_edges_r3_lifetime_s_exponent_figure_is_dropped(tmp_path):
    band = {"P": 0.00001, "resetsAt": (datetime.now(UTC) + timedelta(hours=2)).isoformat()}
    ttl, why = rules.lifetime({"HOME": str(tmp_path)}, str(tmp_path), band)
    assert (ttl, why) == ("1h", "within plan usage, 5h 1e-05%")
    assert rules.hint(ttl, why) == LINE_1H


def test_edges_r4_no_id_says_it_every_prompt(monkeypatch):
    _on(monkeypatch)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    assert hooks._cache_line({}) == LINE_1H
    assert hooks._cache_line({}) == LINE_1H


def test_edges_r4_a_failed_write_says_it_every_prompt(monkeypatch):
    _on(monkeypatch)

    def boom(*a, **k):
        raise OSError("no room")
    monkeypatch.setattr(store, "_write_private", boom)
    assert hooks._cache_line({"session_id": SID}) == LINE_1H
    assert hooks._cache_line({"session_id": SID}) == LINE_1H


def test_edges_r4_a_corrupt_state_file_says_it_and_mends(monkeypatch):
    _on(monkeypatch)
    own = hooks._session_dir(SID, os.environ, fallback=False)
    own.mkdir(parents=True, exist_ok=True)
    (own / hooks.CACHE_LINE).write_text("{not json")
    assert _cache() == [LINE_1H]
    assert _cache() == []                       # the write mended it
