"""design/71 section 7: `wake.codex` ships off, and is read again at the launch, the offer and
the acceptance. With it off nothing is offered; a wake that comes all the same is blocked, and
recorded for a launch that opted in. No Codex runs."""
import contextlib
import json
import os
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from claude_session import codex_chain, codex_wake, plug, resolver
from test_codex_chain import NOTE, _chain, _run, box as _box
from test_codex_wake import SID, Writer, blocked, whole

box = _box
ON = "session:\n  wake: {codex: \"on\"}\n"


def on(box):
    d = box["crate"] / resolver.REPO_DIR
    d.mkdir(parents=True, exist_ok=True)
    (d / "config.yaml").write_text(ON)


def test_shipped_off_in_every_profile(box):
    defaults, profiles = resolver.load_profiles({"HOME": "/nonexistent"})
    assert defaults["wake"] == {"codex": "off", "auggie": "off"} and defaults["lines"] == {"wake": "on"}
    assert not codex_wake.enabled(box["env"], str(box["crate"]))
    assert plug._choices("wake.codex", None) == ["on", "off"] and plug.SUMMARIES["wake.codex"]
    assert plug._choices("wake.auggie", None) == ["on", "off"] and plug.SUMMARIES["wake.auggie"]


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
    record = SimpleNamespace(meta={"id": "t"}, limits=None, woke=[])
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


def _recorded(w, text, turn="turn-2"):
    """The refusal alone is written: the marker stands, and the turn it began is no ended turn."""
    doc = w.refused()
    return (w.marker.exists() and not (w.home / "wake-accepted.json").exists()
            and doc["digest"] in text and doc["turns"] == [turn] and "off" in doc["reason"]
            and codex_wake.Offers(None).skipped(w.home) == {turn})


OFF = "session:\n  wake: {codex: \"off\"}\n"


def test_turned_on_then_off_takes_effect_at_once(box):
    """Review 2, F1: a wake queued while the key was on is blocked once it is off (design/71
    sections 4 and 7); review 3, F4: its refusal is recorded, since the launch opted in."""
    w, text = _offered_then(box, OFF)
    out = w.submit(text)
    assert blocked(out) and "off" in out["reason"] and _recorded(w, text)


@pytest.mark.parametrize("launch", ["never opted in", "none", "torn", "another generation"])
def test_off_a_wake_where_no_launch_opted_in_writes_nothing(box, launch):
    w = Writer(box, wake=launch != "never opted in")
    if launch == "none":
        w.launch.unlink()
    elif launch == "torn":
        w.launch.write_text("{")
    elif launch == "another generation":
        w.drift(gen=2)
    before = sorted(Path(w.state).rglob("*"))
    assert codex_wake.submitted(w.env, {"prompt": whole("a" * 64), "session_id": SID,
                                        "cwd": w.cwd, "turn_id": "turn-2"})
    assert sorted(Path(w.state).rglob("*")) == before


@pytest.mark.parametrize("setting", [OFF, "session: [\n", "session:\n  wake: {codex: \"maybe\"}\n"],
                         ids=["off", "torn", "invalid"])
def test_off_or_unreadable_a_wake_after_a_stop_is_blocked(box, setting):
    w, text = _offered_then(box, setting, stop=True)
    out = w.submit(text)
    assert blocked(out) and _recorded(w, text)


def test_off_an_owner_prompt_that_quotes_a_wake_goes_through(box):
    w, text = _offered_then(box, OFF)
    tag = text[text.rindex(" [agentik wake "):]
    for prompt in ("why did this come? " + text, text + " and what now?", text + "\n",
                   codex_wake.PREFIX + "go" + tag, "plain words"):
        out = w.submit(prompt)
        assert not blocked(out) and "decision" not in out, prompt
    assert not w.marker.exists() and not (w.home / "wake-accepted.json").exists()
    assert not (w.home / "wake-refused.json").exists()


def _owner(w, turn="turn-2"):
    """The owner's prompt at the wake's own entry: an unreadable setting stops the other hooks."""
    return codex_wake.submitted(w.env, {"prompt": "do this", "session_id": SID, "cwd": w.cwd,
                                        "turn_id": turn})


UNREAD = pytest.mark.parametrize("setting", [OFF, "session: [\n"], ids=["off", "torn"])


@UNREAD
@pytest.mark.parametrize("lock", ["free", "held"])
def test_off_owner_input_takes_the_marker(box, monkeypatch, setting, lock):
    """Review 3, F2: the owner's turn may be interrupted, with no Stop hook, and the key come back
    on: neither the wake queued before nor a fresh offer is for the idle turn that has passed."""
    monkeypatch.setattr(codex_wake, "LOCK_WAIT", 0.2)
    w, text = _offered_then(box, setting)
    with codex_chain.transition(w.home) if lock == "held" else contextlib.nullcontext():
        assert _owner(w) is None
    on(box)
    assert not w.marker.exists() and w.offer() is None
    out = w.submit(text, turn="turn-3")
    assert blocked(out) and "passed" in out["reason"]
    assert not (w.home / "wake-accepted.json").exists()


@UNREAD
@pytest.mark.parametrize("chain", ["opted in", "never", "no folder", "unnamed"])
def test_off_owner_input_creates_nothing(box, setting, chain):
    w = Writer(box, wake=chain == "opted in")
    on(box)
    (box["crate"] / resolver.REPO_DIR / "config.yaml").write_text(setting)
    if chain == "no folder":
        w.launch.unlink()
        w.home.rmdir()
    elif chain == "unnamed":
        w.env.update({"AGENTIK_CHAIN": "", codex_chain.CHAIN_VAR: ""})
    before = sorted(Path(w.state).rglob("*"))
    assert _owner(w) is None
    assert sorted(Path(w.state).rglob("*")) == before


PARTLY = {
    "quoted after": lambda t, tag: "why did this come? " + t,
    "followed": lambda t, tag: t + " and what now?",
    "newline after": lambda t, tag: t + "\nplease stop these",
    "part, tag last": lambda t, tag: codex_wake.PREFIX + "why do I get this one? " + tag,
    "twice, a question between": lambda t, tag: t + "\nwhat is the line above? it said:\n" + t,
    "edited in the middle": lambda t, tag: t.replace("end the turn.", "run the tests, then end the turn."),
}


@pytest.mark.parametrize("setting", [ON, OFF], ids=["on", "off"])
@pytest.mark.parametrize("stop", [False, True], ids=["", "stop"])
@pytest.mark.parametrize("shape", PARTLY)
def test_an_owner_prompt_that_partly_copies_a_wake_goes_through(box, setting, stop, shape):
    """Review 3, F1: a prompt is a wake only where it is one whole, key on or off."""
    w, text = _offered_then(box, ON, stop)
    w.submit("the owner's first prompt")           # the wake is stale now, as in a transcript
    (box["crate"] / resolver.REPO_DIR / "config.yaml").write_text(setting)
    out = w.submit(PARTLY[shape](text, text[text.rindex("[agentik wake "):]), turn="turn-3")
    assert "decision" not in out and not (w.home / "wake-refused.json").exists()


# ---- the checkpoint's lock (review 2, F2): only for a launch that opted in, before the commit --

def _checkpoint_ready(box, wake):
    if wake:
        on(box)
    _, _, _, c = _chain(box, "quit")
    assert (json.loads((c.home / "launch.json").read_text()).get("wake") is True) is wake
    env = {"AGENTIK_HOST": "codex", "AGENTIK_CHAIN": c.name, "AGENTIK_CHAIN_GEN": "1"}
    note = Path(box["crate"]) / NOTE
    note.parent.mkdir(parents=True)
    note.write_text("## Next act\nRESPAWN: ready\n")
    args = ["checkpoint", "--commit", NOTE, "--respawn", "--charter", NOTE]
    return c, (lambda: _run(box, *args, env=env)), c.home / "handoff-gen-1.json"


def _head(box):
    return subprocess.run(["git", "rev-parse", "-q", "--verify", "HEAD"], cwd=box["crate"],
                          capture_output=True, text=True).stdout.strip()


def _odd_lock(c, kind):
    lock = c.home / codex_chain.TRANSITION
    if kind == "link":
        lock.symlink_to(c.home / "elsewhere")
    elif kind == "folder":
        lock.mkdir()
    return lock


@pytest.mark.parametrize("kind", ["none", "link", "folder", "held"])
def test_off_the_checkpoint_runs_as_before(box, kind):
    c, run, handoff = _checkpoint_ready(box, wake=False)
    _odd_lock(c, kind)
    if kind == "held":
        with codex_chain.transition(c.home):
            rc, out, err = run()
    else:
        rc, out, err = run()
    assert rc == 0, err
    assert handoff.exists() and _head(box)
    if kind == "none":
        assert not os.path.lexists(c.home / codex_chain.TRANSITION)   # no lock file is made


@pytest.mark.parametrize("kind", ["link", "folder", "held"])
def test_on_a_lock_that_cannot_be_had_leaves_no_commit_and_a_retry_works(box, kind):
    c, run, handoff = _checkpoint_ready(box, wake=True)
    lock = _odd_lock(c, kind)
    if kind == "held":
        with codex_chain.transition(c.home):
            rc, out, err = run()
    else:
        rc, out, err = run()
    assert rc != 0 and not handoff.exists() and _head(box) == "", (rc, err)
    if kind == "link":
        lock.unlink()
    elif kind == "folder":
        lock.rmdir()
    rc, out, err = run()
    assert rc == 0 and handoff.exists() and _head(box), err


def test_on_a_handoff_written_during_the_checkpoint_is_kept(box):
    """Review 3, F5: the handoff is looked for again under the lock. A hook of the commit stands
    for another checkpoint of this generation."""
    c, run, handoff = _checkpoint_ready(box, wake=True)
    hook = box["tmp"] / "commit-hooks" / "pre-commit"
    hook.parent.mkdir()
    hook.write_text(f"#!/bin/sh\necho first > '{handoff}'\n")
    hook.chmod(0o755)
    subprocess.run(["git", "config", "core.hooksPath", str(hook.parent)], cwd=box["crate"], check=True)
    rc, out, err = run()
    assert rc != 0 and "already has a handoff" in err, (rc, out, err)
    assert handoff.read_text() == "first\n"
