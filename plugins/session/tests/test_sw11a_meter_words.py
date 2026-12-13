"""Row sw11a-session-burst, n640: past 100% a held window's words say the checkpoint came."""
import pytest
from claude_session import hooks


@pytest.mark.parametrize("ctx, turns", [(100.0, 1.0), (180.0, 4.0), (5.0, 100.0)])
def test_n640_past_100_a_held_window_says_the_checkpoint_came(ctx, turns):
    m = {"pct_context": ctx, "pct_turns": turns, "checkpoint_at": 0.8, "window_guessed": True}
    for burst in (None, 0.25):
        w = hooks._meter_words(m, burst)
        assert "is held" not in w and w.endswith("the checkpoint came at 100%; window: guessed"), w


def test_n640_below_100_the_held_words_are_main_s():
    m = {"pct_context": 99.9, "pct_turns": 1.0, "checkpoint_at": 0.8, "window_guessed": True}
    assert hooks._meter_words(m, 0.25) == (
        "session meter: 99% of context, 1% of turns; the checkpoint at 80%, or at a burst's end "
        "past 25%, is held; window: guessed")
