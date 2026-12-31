"""design/71 section 7: `wake.codex` ships off, and is read again at the launch, the offer and
the acceptance. With it off nothing is written, offered or refused. No Codex runs."""
import json
import time
from types import SimpleNamespace

import pytest

from claude_session import codex_wake, plug, resolver
from test_codex_chain import _chain, box as _box
from test_codex_wake import Writer, blocked

box = _box
ON = "session:\n  wake: {codex: \"on\"}\n"


def on(box):
    d = box["crate"] / resolver.REPO_DIR
    d.mkdir(parents=True, exist_ok=True)
    (d / "config.yaml").write_text(ON)


def test_shipped_off_in_every_profile(box):
    defaults, profiles = resolver.load_profiles({"HOME": "/nonexistent"})
    assert defaults["wake"] == {"codex": "off"} and defaults["lines"] == {"wake": "on"}
    assert not codex_wake.enabled(box["env"], str(box["crate"]))
    assert plug._choices("wake.codex", None) == ["on", "off"] and plug.SUMMARIES["wake.codex"]


def test_off_the_launch_does_not_opt_in(box):
    rc, _, _, c = _chain(box, "quit")
    assert rc == 0
    doc = json.loads((c.home / "launch.json").read_text())
    assert "wake" not in doc and c._issued is None


def test_on_the_launch_opts_in(box):
    on(box)
    assert codex_wake.enabled(box["env"], str(box["crate"]))
    rc, _, _, c = _chain(box, "quit")
    doc = json.loads((c.home / "launch.json").read_text())
    assert rc == 0 and doc["wake"] is True and type(doc["launched"]) is float
    assert c._issued == codex_wake.launch_id(c.name, doc)


def test_off_nothing_is_written_offered_or_refused(box):
    w = Writer(box)                                # an opted-in launch; the key is off now
    w.end()
    assert not w.marker.exists()
    text = codex_wake.PREFIX + "go [agentik wake " + "a" * 64 + "]"
    assert not blocked(w.submit(text)) and not (w.home / "wake-refused.json").exists()
    w.marker.write_text(json.dumps({"thread": "t", "turn": "turn-1"}))
    chain = SimpleNamespace(env=w.env, cwd=w.cwd, state=w.state, name="crate-none-codex", gen=1,
                            home=w.home, _capped=lambda now: False,
                            fx=SimpleNamespace(input_idle=lambda: float("inf"),
                                               queue=lambda *a: 1 / 0))
    record = SimpleNamespace(meta={"id": "t"}, limits=None, wakes_seen=set())
    offers = codex_wake.Offers(w.env[codex_wake.LAUNCH_VAR])
    assert offers.poll(chain, record, time.time() + 120) is None
    assert not (w.home / "wake-offer.json").exists()


def _offered_then(box, setting, stop=False):
    """A wake offered while the key is on; then a STOP, perhaps, and the settings as `setting`."""
    on(box)
    w = Writer(box)
    w.end()
    text = w.offer()
    assert text
    if stop:
        (w.home / "STOP").touch()
    (box["crate"] / resolver.REPO_DIR / "config.yaml").write_text(setting)
    return w, text


def _untouched(w):
    return (w.marker.exists() and not (w.home / "wake-accepted.json").exists()
            and not (w.home / "wake-refused.json").exists())


OFF = "session:\n  wake: {codex: \"off\"}\n"


def test_turned_on_then_off_takes_effect_at_once(box):
    """Review 2, F1: a wake queued while the key was on is blocked once it is off (design/71
    sections 4 and 7), and nothing is written."""
    w, text = _offered_then(box, OFF)
    out = w.submit(text)
    assert blocked(out) and "off" in out["reason"] and _untouched(w)


@pytest.mark.parametrize("setting", [OFF, "session: [\n", "session:\n  wake: {codex: \"maybe\"}\n"],
                         ids=["off", "torn", "invalid"])
def test_off_or_unreadable_a_wake_after_a_stop_is_blocked(box, setting):
    w, text = _offered_then(box, setting, stop=True)
    out = w.submit(text)
    assert blocked(out) and _untouched(w)


def test_off_an_owner_prompt_that_quotes_a_wake_goes_through(box):
    w, text = _offered_then(box, OFF)
    tag = text[text.rindex(" [agentik wake "):]
    for prompt in ("why did this come? " + text, text + " and what now?", text + "\n",
                   codex_wake.PREFIX + "go" + tag, "plain words"):
        out = w.submit(prompt)
        assert not blocked(out) and "decision" not in out, prompt
    assert _untouched(w)
