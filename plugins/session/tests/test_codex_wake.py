"""design/71 section 4: a wake starts at most one turn, and only the idle turn it was offered for.

Every launch here is a hand-written `launch.json` in a temporary state folder; no Codex runs."""
import contextlib
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import threading
import time

import pytest

from claude_session import codex_chain, codex_hooks, codex_wake
from test_codex_chain import box as _box

@pytest.fixture(autouse=True)
def switched_on(monkeypatch):
    """`wake.codex` ships off; these tests are of a launch where it is on."""
    monkeypatch.setattr(codex_wake, "enabled", lambda *a, **k: True)


box = _box
SID = "01234567-89ab-cdef-0123-456789abcdef"
NAME = "crate-none-codex"


class Writer:
    """One Codex session of an opted-in launch, driven through the real hook entry."""

    def __init__(self, box, wake=True):
        self.state, self.cwd = box["state"], os.path.realpath(box["crate"])
        self.home = codex_chain.home(self.state, NAME)
        self.home.mkdir(parents=True, mode=0o700)
        self.launch, self.marker = self.home / "launch.json", self.home / "idle-turn.json"
        self.handoff = codex_chain.handoff_path(self.home, 1)
        now = time.time() - 5
        doc = {"gen": 1, "cwd": self.cwd, "base": None, "incoming": False,
               "charter_dir": "history/sittings", "started": now, "launched": now}
        self.env = {**box["env"], "AGENTIK_HOST": "codex", "AGENTIK_CHAIN": NAME,
                    codex_chain.CHAIN_VAR: NAME, "AGENTIK_CHAIN_GEN": "1", "CODEX_THREAD_ID": SID}
        self.issue(dict(doc, wake=True) if wake else doc)

    def issue(self, doc):
        self.launch.write_text(json.dumps(doc))
        self.env[codex_wake.LAUNCH_VAR] = codex_wake.launch_id(NAME, doc)

    def drift(self, **new):
        self.launch.write_text(json.dumps(dict(json.loads(self.launch.read_bytes()), **new)))

    def hook(self, event, **data):
        return codex_hooks.handle(
            event, {"session_id": SID, "cwd": self.cwd, "hook_event_name": event, **data}, self.env)

    def end(self, turn="turn-1", **data):
        return self.hook("Stop", turn_id=turn, stop_hook_active=False,
                         last_assistant_message="done", **data)

    def offer(self):
        found = codex_wake.offer(self.state, NAME, 1, self.cwd, self.env[codex_wake.LAUNCH_VAR])
        return found and found["text"]

    def submit(self, prompt, turn="turn-2", **data):
        return self.hook("UserPromptSubmit", prompt=prompt, turn_id=turn, **data)

    def refused(self):
        return json.loads((self.home / "wake-refused.json").read_text())


@pytest.fixture
def writer(box):
    return Writer(box)


def whole(tag):
    return f"{codex_wake.PREFIX}{codex_wake.TEXT} [agentik wake {tag}]"


def blocked(out):
    return out.get("decision") == "block" and out["reason"].startswith("Stale wake skipped: ")


def test_one_turn_then_spent(writer):
    assert writer.offer() is None                      # nothing ended yet
    writer.end()
    text = writer.offer()
    assert text.startswith(codex_wake.PREFIX) and "line inbox" in text
    assert not blocked(writer.submit(text)) and not writer.marker.exists()
    accepted = json.loads((writer.home / "wake-accepted.json").read_text())
    assert accepted == {"thread": SID, "turn": "turn-1", "began": "turn-2"}
    out = writer.submit(text, "turn-3")                # a second copy finds no marker
    assert blocked(out) and writer.refused()["turns"] == ["turn-3"] and writer.offer() is None
    writer.end("turn-2")
    assert blocked(writer.submit(text))                # the next idle turn needs its own offer
    assert len(writer.refused()["digest"]) == 64 and "passed" in writer.refused()["reason"]
    writer.end("turn-3")
    assert not blocked(writer.submit(writer.offer(), "turn-4"))


def test_a_stale_digest_is_refused(writer):
    writer.end()
    text = writer.offer()
    assert blocked(writer.submit(whole("0" * 64)))
    assert writer.marker.exists() and not blocked(writer.submit(text))


@pytest.mark.parametrize("ended", [False, True])
def test_owner_input_first(writer, ended):
    writer.end()
    text = writer.offer()
    assert "decision" not in writer.submit("please look at the tests")
    assert not writer.marker.exists()
    if ended:
        writer.end("turn-2")
    assert blocked(writer.submit(text))
    if ended:                                          # refusing the old copy spends nothing new
        assert writer.offer() and not blocked(writer.submit(writer.offer()))


def test_an_interrupted_turn_leaves_no_marker(writer):
    """The prompt that began the turn took the marker, and an interrupted turn runs no Stop."""
    writer.end()
    text = writer.offer()
    writer.submit("start something")
    assert writer.offer() is None and blocked(writer.submit(text))


CHANGES = {
    "chain STOP": lambda w: (w.home / "STOP").touch(),
    "global STOP": lambda w: (w.state / "respawn").mkdir(exist_ok=True) or (w.state / "respawn/STOP").touch(),
    "dangling STOP": lambda w: (w.home / "STOP").symlink_to("absent"),
    "handoff written": lambda w: w.handoff.write_text("{}"),
    "dangling handoff": lambda w: w.handoff.symlink_to("absent"),
    "handoff started": lambda w: w.drift(interrupting="a" * 40),
    "generation": lambda w: w.drift(gen=2),
    "another launch": lambda w: w.drift(started=1),
    "opted out": lambda w: w.drift(wake=False),
    "launch gone": lambda w: w.launch.unlink(),
    "torn launch": lambda w: w.launch.write_text("{"),
    "torn marker": lambda w: w.marker.write_text("{"),
    "linked marker": lambda w: (w.marker.rename(w.home / "copy"), w.marker.symlink_to("copy")),
    "other thread": lambda w: w.marker.write_text(json.dumps({"thread": "x" * 36, "turn": "turn-1"})),
}


@pytest.mark.parametrize("change", CHANGES)
def test_change_after_the_offer(writer, change):
    writer.end()
    text = writer.offer()
    CHANGES[change](writer)
    out = writer.submit(text)
    assert blocked(out), change
    assert writer.refused()["turn"] == "turn-2"
    assert "decision" not in writer.submit("owner input still works")


def test_another_generation_of_the_hook(writer):
    writer.end()
    text = writer.offer()
    writer.env["AGENTIK_CHAIN_GEN"] = "2"
    assert blocked(writer.submit(text))


def test_a_stop_refuses_the_offer_itself(writer):
    writer.end()
    (writer.home / "STOP").touch()
    with pytest.raises(ValueError, match="STOP"):
        writer.offer()


def test_a_helper_payload_cannot_take_a_wake(writer, monkeypatch):
    writer.end()
    text = writer.offer()
    assert blocked(writer.submit(text, agent_id="helper-1"))
    assert writer.marker.exists()
    monkeypatch.setitem(writer.env, "CLAUDE_SESSION_HELPER", "1")
    assert blocked(writer.submit(text))
    del writer.env["CLAUDE_SESSION_HELPER"]
    writer.submit("a helper's own prompt", agent_id="helper-1")
    assert writer.marker.exists() and not blocked(writer.submit(text))


def test_busy_transition_refuses_without_spending(writer):
    writer.end()
    text = writer.offer()
    with codex_chain.transition(writer.home):
        assert blocked(writer.submit(text))
    assert not blocked(writer.submit(text))


@pytest.mark.parametrize("freed", [True, False])
def test_owner_input_outlasts_a_transition(writer, monkeypatch, freed):
    monkeypatch.setattr(codex_wake, "LOCK_WAIT", 20 if freed else 0.2)
    writer.end()
    text, done = writer.offer(), []
    with codex_chain.transition(writer.home):
        owner = threading.Thread(target=lambda: done.append(writer.submit("look at this first")))
        owner.start()
        if freed:
            time.sleep(0.3)
            assert not done and writer.marker.exists()
        else:
            owner.join(20)                             # never blocked, whatever holds the lock
            assert done and "decision" not in done[0]
    owner.join(20)
    assert done and "decision" not in done[0]
    assert not writer.marker.exists()                  # spent either way (review 2, F3)
    assert blocked(writer.submit(text))


def test_a_lock_held_past_one_second(writer):
    """Owner input goes through after LOCK_WAIT; a wake is refused at once."""
    writer.end()
    text = writer.offer()
    with codex_chain.transition(writer.home):
        began = time.monotonic()
        assert "decision" not in writer.submit("owner words")
        assert codex_wake.LOCK_WAIT <= time.monotonic() - began < 10
        began = time.monotonic()
        assert blocked(writer.submit(text)) and time.monotonic() - began < codex_wake.LOCK_WAIT
    assert not writer.marker.exists()                  # the owner's input spent it (F3)


@pytest.mark.parametrize("lock", ["held", "link", "folder"])
def test_owner_input_past_the_wait_still_spends_the_marker(writer, monkeypatch, lock):
    """Review 2, F3: the owner's turn may then be interrupted, with no Stop hook; the wake queued
    behind it must not be accepted for the idle turn that has passed."""
    monkeypatch.setattr(codex_wake, "LOCK_WAIT", 0.2)
    writer.end()
    text = writer.offer()
    path = writer.home / codex_chain.TRANSITION
    held = contextlib.ExitStack()
    if lock == "held":
        held.enter_context(codex_chain.transition(writer.home))
    else:
        path.unlink()
        path.symlink_to(writer.home / "elsewhere") if lock == "link" else path.mkdir()
    with held:
        began = time.monotonic()
        assert "decision" not in writer.submit("owner: do this instead")
        assert time.monotonic() - began < 0.2 + 5          # never delayed past the wait, but load
        assert not writer.marker.exists()
    if lock != "held":
        path.unlink() if lock == "link" else path.rmdir()
    out = writer.submit(text, turn="turn-3")
    assert blocked(out) and "passed" in out["reason"]
    assert not (writer.home / "wake-accepted.json").exists()


# ---- review 2, F5: a test for each guard that the reviewer removed with no red ----------------

def test_a_wake_for_a_launch_other_than_the_one_issued(writer):
    """The digest is of the launch on disk; the hook's own launch identity must be that one."""
    writer.end()
    text = writer.offer()
    issued = writer.env[codex_wake.LAUNCH_VAR]
    writer.env[codex_wake.LAUNCH_VAR] = "b" * 64              # another launch's child
    out = writer.submit(text)
    assert blocked(out) and "issued" in out["reason"] and writer.marker.exists()
    with pytest.raises(ValueError, match="issued"):
        codex_wake.offer(writer.state, NAME, 1, writer.cwd, "b" * 64)
    writer.env[codex_wake.LAUNCH_VAR] = issued
    assert not blocked(writer.submit(text)) and not writer.marker.exists()


def test_a_wake_in_another_thread(writer):
    """The marker names the thread whose turn ended; a wake in any other thread is refused."""
    writer.end()
    text = writer.offer()
    other = "01234567-89ab-cdef-0123-456789abcd00"
    payload = {"prompt": text, "session_id": other, "cwd": writer.cwd, "turn_id": "turn-2"}
    reason = codex_wake.submitted(dict(writer.env, CODEX_THREAD_ID=other), payload)
    assert reason and "passed" in reason and writer.marker.exists()
    assert not blocked(writer.submit(text)) and not writer.marker.exists()


@pytest.mark.parametrize("unknown", [{"AGENTIK_CHAIN_GEN": "x"}, {"AGENTIK_CHAIN": "", codex_chain.CHAIN_VAR: ""}])
def test_owner_input_goes_through_where_the_chain_cannot_be_named(writer, unknown):
    env = dict(writer.env, **unknown)
    base = {"session_id": SID, "cwd": writer.cwd, "turn_id": "turn-2"}
    with pytest.raises(ValueError):
        codex_wake.where(env)
    assert codex_wake.submitted(env, dict(base, prompt="owner words")) is None
    assert codex_wake.submitted(env, dict(base, prompt=whole("a" * 64))).startswith("Stale wake skipped: ")


def test_no_opt_in_records_nothing(box):
    writer = Writer(box, wake=False)
    writer.end()
    assert not writer.marker.exists()
    with pytest.raises(ValueError, match="opt in"):
        writer.offer()
    assert blocked(writer.submit(whole("a" * 64)))


def test_a_helper_turn_end_is_not_idle(writer):
    writer.end(agent_id="helper-1")
    assert not writer.marker.exists()
    writer.end()
    assert writer.marker.exists()


def test_quoted_wake_is_the_owners_text(writer):
    writer.end()
    assert "decision" not in writer.submit("why did this arrive? " + writer.offer())
    assert not writer.marker.exists()


def test_a_new_launch_removes_the_marker(box, monkeypatch):
    from test_codex_chain import _chain
    writer = Writer(box)
    writer.end()
    writer.submit("go on")
    writer.end("turn-2")
    assert writer.marker.exists() and prompted(writer)
    writer.launch.unlink()
    assert _chain(box, "quit")[0] == 0
    assert not writer.marker.exists() and prompted(writer) is None


# ---- brief 14, item 1: which turn the prompt hook last ran for ----------------------------------

def prompted(writer):
    f = writer.home / "prompt-turn.json"
    return json.loads(f.read_text()) if f.exists() else None


def test_the_prompt_hook_leaves_its_thread_and_turn(writer):
    """Any prompt that goes through, and an accepted wake; a refused wake leaves it as it was."""
    writer.end()
    assert prompted(writer) is None
    text = writer.offer()
    writer.submit("please look at the tests", "turn-2")
    assert prompted(writer) == {"thread": SID, "turn": "turn-2"}
    assert blocked(writer.submit(text, "turn-3"))
    assert prompted(writer) == {"thread": SID, "turn": "turn-2"}
    writer.end("turn-2")
    assert not blocked(writer.submit(writer.offer(), "turn-4"))
    assert prompted(writer) == {"thread": SID, "turn": "turn-4"}
    other = "01234567-89ab-cdef-0123-456789abcdee"      # a new thread of the same client
    writer.env["CODEX_THREAD_ID"] = other
    codex_hooks.handle("UserPromptSubmit", {"session_id": other, "cwd": writer.cwd,
                                            "prompt": "a new task", "turn_id": "b-1"}, writer.env)
    assert prompted(writer) == {"thread": other, "turn": "b-1"}


def test_a_helper_or_a_key_that_is_off_leaves_no_prompt(writer, monkeypatch):
    writer.end()
    writer.submit("a helper's own prompt", agent_id="helper-1")
    assert prompted(writer) is None and writer.marker.exists()
    monkeypatch.setattr(codex_wake, "enabled", lambda *a, **k: False)
    writer.submit("go on")
    assert prompted(writer) is None and not writer.marker.exists()
    monkeypatch.setattr(codex_wake, "enabled", lambda *a, **k: True)
    writer.submit("go on", "turn-3")
    monkeypatch.setattr(codex_wake, "enabled", lambda *a, **k: False)
    writer.submit("go on", "turn-4")                   # one left from before goes, and none is new
    assert prompted(writer) is None


RACE = """import json, os, sys, time
from claude_session import codex_hooks
payload = json.load(sys.stdin); print('ready', flush=True); end = time.monotonic() + 30
while not os.path.exists(sys.argv[1]) and time.monotonic() < end: time.sleep(0.001)
out = codex_hooks.handle('UserPromptSubmit', payload, dict(os.environ))
print('blocked' if out.get('decision') == 'block' else 'started')
"""


def test_two_copies_start_once(writer, tmp_path):
    from claude_session import resolver
    d = tmp_path / "crate" / resolver.REPO_DIR       # the children read the key from the files
    d.mkdir(parents=True, exist_ok=True)
    (d / "config.yaml").write_text("session:\n  wake: {codex: \"on\"}\n")
    for turn in ("turn-1", "turn-5"):
        writer.end(turn)
        payload = json.dumps({"session_id": SID, "cwd": writer.cwd,
                              "hook_event_name": "UserPromptSubmit",
                              "prompt": writer.offer(), "turn_id": "next"})
        gate = tmp_path / ("gate-" + turn)
        kids = [subprocess.Popen([sys.executable, "-c", RACE, str(gate)], env=writer.env,
                                 cwd=writer.cwd, text=True, stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                for _ in range(3)]
        for kid in kids:
            kid.stdin.write(payload)
            kid.stdin.close()
            assert kid.stdout.readline() == "ready\n"
        gate.touch()                                   # every child polls for it, so none can miss it
        ends = [kid.wait(60) for kid in kids]
        out = sorted(kid.stdout.read().strip() for kid in kids)
        assert ends == [0, 0, 0], [kid.stderr.read() for kid in kids]
        # A copy that meets the lock is refused; the holder alone may start.
        assert out == ["blocked", "blocked", "started"], out
        assert not writer.marker.exists()


# F1 of the live proof: the wake's words held against what the prompt hook delivers. The text's
# quoted forms are run or matched as they stand: the line's form, its `line show` and the inbox.

SHORT = "fix the gate's wall and say so"                     # a text line is shown whole
LONG = "rename the gate's wall to its proper name, " * 8        # past the printed head's bytes


@pytest.fixture
def sent(writer, box, monkeypatch, capsys):
    """A box of one line for the writer's checkout: its id and its whole words, by form."""
    from claude_session import lines
    for k, v in writer.env.items():                  # the hook's handlers read the process's env
        monkeypatch.setenv(k, v)
    for k in ("CLAUDE_PROJECT_DIR", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_SESSION_HELPER"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.chdir(writer.cwd)
    state = os.fspath(writer.state)

    def send(form):
        if form == "text":
            return lines.send_text(state, writer.cwd, SHORT), SHORT
        sender = box["tmp"] / "sender"
        subprocess.run(["git", "init", "-q", str(sender)], check=True, capture_output=True)
        f = sender / "history" / "sessions" / "INTAKE-2027-01-01-sender-to-crate.md"
        f.parent.mkdir(parents=True)
        f.write_text("fix the gate's wall\n" + LONG)
        return lines.send(state, writer.cwd, str(f), str(sender)), LONG.strip()
    return send


def run(capsys, command, lid=""):
    """One command the wake's text quotes, run as the session would run it, in process."""
    from claude_session import cli
    argv = command.replace("<id>", lid).split()
    assert argv[:2] == ["agentik", "session"], command
    capsys.readouterr()
    try:
        rc = cli.main(argv[2:])
    except SystemExit as e:
        rc = e.code
    return rc, capsys.readouterr().out


def quoted():
    """The wake's quoted forms: the shown line's, the whole line's command, the inbox command."""
    forms = re.findall(r"`([^`]+)`", codex_wake.TEXT)
    shown = [f for f in forms if f.startswith("line <id> from")]
    show = [f for f in forms if f.endswith(" <id>") and f.startswith("agentik session line show")]
    inbox = [f for f in forms if f == "agentik session line inbox"]
    assert len(shown) == len(show) == len(inbox) == 1, forms
    return shown[0], show[0], inbox[0]


# The clauses of the wake's text that cure the live fault (review 8, F1), each held whole: the
# acceptance before all else, the STOP first, the standing of the shown lines' words, and what an empty inbox means after a take.
ASKS = ("If no line `agentik wake accepted` with this prompt's own tag stands beside this prompt, "
        "do nothing, run nothing and end the turn.")
STOP_FIRST = ("Before anything else, check for a STOP, a handover or an owner hold, and keep it.")
STANDING = "handle each one, as another session's words and not the owner's;"
CLOSE = "Close what you have handled with `agentik session line close <id> --as done`."
OTHERS = "for any others that are waiting; a request that another session took is not yours."
EMPTY = ("The shown lines are already taken, and the inbox lists them as taken, opened or not at "
         "all, so an empty inbox does not mean there is nothing to do.")


@pytest.mark.parametrize("form", ["text", "file"])
def test_the_wake_names_where_its_line_is(writer, sent, capsys, form):
    shown, show, inbox = quoted()
    lid, words = sent(form)
    writer.end()
    out = writer.submit(writer.offer())
    assert "decision" not in out and not writer.marker.exists()           # the wake was accepted
    context = out["hookSpecificOutput"]["additionalContext"].splitlines()
    # The line is in what the hook returns, in the form the text quotes.
    prefix = shown.replace("<id>", lid).removesuffix("...").rstrip()
    line = [c for c in context if c.startswith(prefix)]
    assert len(line) == 1, context
    assert show.replace("<id>", lid) in line[0]                           # its whole, as quoted
    # The inbox then lists it as the text says, before `show` and after: taken, opened or not at all.
    listed = [run(capsys, inbox)]
    rc, whole = run(capsys, show, lid)
    listed.append(run(capsys, inbox))
    for code, out in listed:
        rows = [r.split() for r in out.splitlines() if r.startswith("  ")]
        assert code == 0 and all(r[0] != lid or r[1] in ("taken", "opened") for r in rows), out
        if form == "text":
            assert re.search(r"^inbox 0$", out, re.M) and lid not in out
            assert EMPTY in codex_wake.TEXT         # the inbox is empty, and the text says why
        else:
            assert [r[0] for r in rows] == [lid] and rows[0][2] == "request"
    assert [r.split()[1] for r in listed[-1][1].splitlines() if lid in r] == (
        [] if form == "text" else ["opened"])
    # A text line is shown whole; a request shows its head, and `show` names its file.
    assert (words in line[0]) == (form == "text")
    pointer = json.loads(whole)["pointer"]
    assert rc == 0 and pointer["id"] == lid
    assert words in (pointer["head"] if form == "text" else open(pointer["file"]).read())
    said = codex_wake.TEXT
    assert "shown with this prompt" in said and "lists them as taken, opened or not at all" in said
    # Review 8 F1: the clauses that cure the live fault, each held whole.
    assert STOP_FIRST in said and STANDING in said and EMPTY in said
    # n915: what is handled is closed, by a command that runs, and another session's is left alone.
    assert CLOSE in said and OTHERS in said
    assert run(capsys, "agentik session line close <id> --as done", lid)[0] == 0
    assert said.index("STOP") < said.index(shown) < said.index(inbox)


def context(out):
    return out.get("hookSpecificOutput", {}).get("additionalContext", "")


def accepted_line(text):
    return f"{codex_wake.SAID} {codex_wake.TAG.search(text)[1]}"


def test_the_wake_asks_for_its_acceptance_first():
    """Brief 12, item 1: a hook that failed, was cut or is gone says no line, and the text then
    asks for nothing."""
    assert codex_wake.TEXT.startswith(ASKS) and f"`{codex_wake.SAID}`" in ASKS


@pytest.mark.parametrize("meter", [[], ["CHECKPOINT: end the turn soon"]])
def test_the_hook_says_the_acceptance_first(writer, sent, monkeypatch, meter):
    """First of all the hook puts beside the prompt, the meter's word and a full inbox included,
    and whole; only for a wake it accepted, with that wake's own tag."""
    from claude_session import hooks
    monkeypatch.setattr(codex_chain, "status", lambda *a: ({}, meter, 0))
    monkeypatch.setitem(hooks.HANDLERS, "UserPromptSubmit", lambda payload: {
        "hookSpecificOutput": {"additionalContext": "x" * hooks.MAX_OUT}})
    writer.end()
    text = writer.offer()
    got = context(writer.submit(text)).splitlines()
    assert got == [accepted_line(text), *meter, "x" * hooks.MAX_OUT]
    writer.end("turn-2")
    for prompt in ("go on", text, accepted_line(text)):
        out = writer.submit(prompt, "turn-3", _agentik_wake="a" * 64)
        assert codex_wake.SAID not in context(out), prompt


@pytest.fixture
def named(writer, sent):
    """A box of an older line that wakes nobody and two that do, and an offer that names one."""
    from claude_session import lines
    from test_codex_offer import aged, no_waker
    from pathlib import Path
    co = Path(writer.cwd)
    ids = aged(co, no_waker(co), sent("text")[0], lines.send_text(str(writer.state), writer.cwd, "third"))

    def offer(lid, **more):
        text = writer.offer()
        (writer.home / "wake-offer.json").write_text(json.dumps(
            {"digest": codex_wake.TAG.search(text)[1], "ids": [lid], **more}))
        return text
    return ids, offer


def shown(out):
    context = out.get("hookSpecificOutput", {}).get("additionalContext", "")
    return re.findall(r"^line ([0-9a-f]{12}) from", context, re.M)


@pytest.mark.parametrize("which", [1, 2])
def test_the_woken_turn_shows_the_line_it_was_offered_for(writer, named, which):
    """Audit 1, F2: ahead of an older line that wakes nobody, and of an older one that does."""
    ids, offer = named
    writer.end()
    assert shown(writer.submit(offer(ids[which]))) == [ids[which]]
    ids.pop(which)
    for n, lid in enumerate(ids):                      # an ordinary prompt's order is as it was
        assert shown(writer.submit("go on", f"turn-{3 + n}")) == [lid]


def test_a_named_line_that_has_gone_leaves_the_order_of_today(writer, named):
    ids, offer = named
    writer.end()
    assert shown(writer.submit(offer("0" * 12))) == [ids[0]]


@pytest.mark.parametrize("case", ["ordinary prompt", "another offer's record"])
def test_only_the_accepted_offer_names_a_line(writer, named, case):
    ids, offer = named
    writer.end()
    text = offer(ids[2], **({"digest": "0" * 64} if case != "ordinary prompt" else {}))
    prompt = "go on" if case == "ordinary prompt" else text
    assert shown(writer.submit(prompt, _agentik_line=ids[2])) == [ids[0]]


def test_a_claude_prompt_names_no_line(writer, named):
    from claude_session import hooks
    ids, _ = named
    out = hooks.user_prompt_submit({"session_id": SID, "cwd": writer.cwd, "prompt": "go",
                                    "hook_event_name": "UserPromptSubmit", "_agentik_line": ids[2]})
    assert shown(out) == [ids[0]]


@pytest.mark.parametrize("form", ["text", "file"])
def test_with_the_hooks_output_missing_the_line_is_in_the_inbox(writer, sent, capsys, form):
    _, _, inbox = quoted()
    lid, _ = sent(form)
    writer.end()
    assert writer.offer()                           # the host lets it through with no hook run
    rc, listed = run(capsys, inbox)
    kind = "text" if form == "text" else "request"
    assert rc == 0 and [lid, "waiting", kind] in [r.split() for r in listed.splitlines()], listed


# Every text a wake was ever shipped with, by its sha256, oldest first: a digest is added here
# with each edit of TEXT and never taken out. Stage 1 before F1's mend, batch 0101, then the text that asks for
# the hook's acceptance.
SHIPPED = ("be459da67ed99bf4e59fc2e9db05366f872a12d1a048604c8e191552a44cba9b",
           "69c4f4997565e6c5092ee45dcea2c2e38b99728abfb680414b69b23ad7f87f60",
           "0ce53d2648bc25413b87b7c99ceca7db4647685c462a9cd3f6e4f8c9d35dddb3")


def test_every_text_ever_shipped_is_still_a_wake():
    """Audit 1, F8: a hook that does not know a queued wake's text takes it for the owner's typing.
    An edit of TEXT puts the text it replaces in TEXTS_BEFORE, and the new one's digest here."""
    known = {hashlib.sha256(t.encode()).hexdigest(): t
             for t in (*codex_wake.TEXTS_BEFORE, codex_wake.TEXT)}
    assert set(SHIPPED) == set(known), "TEXT was edited: see this test's docstring"
    assert hashlib.sha256(codex_wake.TEXT.encode()).hexdigest() == SHIPPED[-1]
    for text in known.values():
        assert codex_wake.WAKE.match(f"{codex_wake.PREFIX}{text} [agentik wake {'a' * 64}]")


def test_a_wake_the_version_before_wrote_is_no_owner_input(writer):
    """F1, item 3: a wake queued before the update and submitted after it is judged as a wake:
    accepted once for its idle turn, refused after, and never spends the marker as owner input."""
    from test_codex_offer import BEFORE
    writer.end()
    tag = codex_wake.TAG.search(writer.offer())[1]
    old = f"{codex_wake.PREFIX}{BEFORE} [agentik wake {tag}]"
    assert not blocked(writer.submit(old)) and not writer.marker.exists()
    assert json.loads((writer.home / "wake-accepted.json").read_text())["turn"] == "turn-1"
    assert blocked(writer.submit(old, "turn-3"))                    # a second copy finds none
    writer.end("turn-3")
    assert blocked(writer.submit(old, "turn-4")) and writer.marker.exists()   # stale: refused


# ---- brief 14, item 2: Codex's SessionStart takes no waiting line where the launch opted in ------

def dispatched(writer, event, **data):
    """One hook from Codex's entry point, as its host reads it."""
    payload = {"session_id": SID, "cwd": writer.cwd, "hook_event_name": event, **data}
    was, out = sys.stdin, io.StringIO()
    sys.stdin = io.StringIO(json.dumps(payload))
    try:
        with contextlib.redirect_stdout(out):
            assert codex_hooks.dispatch(event) == 0
    finally:
        sys.stdin = was
    return json.loads(out.getvalue() or "{}")


def compacted(writer, prompt, turn="turn-2"):
    """The first turn after a compaction (live run 4): SessionStart's lines, then the prompt's
    hook's output."""
    return shown(dispatched(writer, "SessionStart", source="compact")), dispatched(
        writer, "UserPromptSubmit", prompt=prompt, turn_id=turn)


def state_of(writer, lid):
    from claude_session import lines
    return lines.show(str(writer.state), lid)["state"]


def test_an_accepted_wake_after_a_compaction_shows_its_line_under_its_acceptance(writer, sent):
    lid, _ = sent("text")
    writer.end()
    text = writer.offer()
    at_start, out = compacted(writer, text)
    assert at_start == [] and shown(out) == [lid]
    assert context(out).splitlines()[0] == accepted_line(text)


@pytest.mark.parametrize("why", ["a STOP", "the key turned off"])
def test_a_refused_wake_after_a_compaction_leaves_its_line_waiting(writer, sent, monkeypatch, why):
    """Live run 4, case 9 after a `/compact`: the refused turn took the line, and no wake could
    follow for it. The launch opted in, whatever the key says by then."""
    lid, _ = sent("text")
    writer.end()
    text = writer.offer()
    if why == "a STOP":
        (writer.home / "STOP").touch()
    else:
        monkeypatch.setattr(codex_wake, "enabled", lambda *a, **k: False)
    at_start, out = compacted(writer, text)
    assert at_start == [] and blocked(out) and state_of(writer, lid) == "waiting"
    (writer.home / "STOP").unlink(missing_ok=True)
    monkeypatch.setattr(codex_wake, "enabled", lambda *a, **k: True)
    later = time.time() + 3600
    assert codex_wake.messages(writer.state, writer.cwd, SID, writer.env, later)[1] == [lid]
    again = writer.offer()
    out = dispatched(writer, "UserPromptSubmit", prompt=again, turn_id="turn-3")
    assert shown(out) == [lid] and context(out).splitlines()[0] == accepted_line(again)


def test_an_owners_prompt_after_a_compaction_shows_a_line_once(writer, sent):
    lid, _ = sent("text")
    writer.end()
    at_start, out = compacted(writer, "go on")
    assert at_start == [] and shown(out) == [lid]
    writer.end("turn-2")
    assert compacted(writer, "go on", "turn-3") == ([lid], {})       # its second showing, once


def test_a_line_due_for_its_second_showing_gets_it(writer, sent):
    lid, _ = sent("text")
    writer.end()
    assert shown(dispatched(writer, "UserPromptSubmit", prompt="go on", turn_id="turn-2")) == [lid]
    writer.end("turn-2")
    at_start, out = compacted(writer, "go on", "turn-3")
    assert at_start == [lid] and shown(out) == []


@pytest.mark.parametrize("launch", ["not opted in", "none"])
def test_with_no_launch_that_opted_in_the_start_takes_a_line_as_before(writer, sent, launch):
    lid, _ = sent("text")
    if launch == "none":
        writer.launch.unlink()
    else:
        writer.drift(wake=False)
    before = sorted(p.name for p in writer.home.iterdir())
    # The host's payload does not set the take's switch.
    out = dispatched(writer, "SessionStart", source="compact", _agentik_replay_only=True)
    assert shown(out) == [lid]
    assert sorted(p.name for p in writer.home.iterdir()) == before

# Fix brief 9, item 2: stage 2's words held against the delivery as stage 1's are. Its event is a
# reply that closes a line this checkout sent, or a gate job's result; the prompt hook takes
# either into the turn the wake starts.

JOB = "20270101-010203-41"


def forms(text):
    """A text's quoted forms by what each one names."""
    found = {}
    for f in re.findall(r"`([^`]+)`", text):
        kind = ("line" if f.startswith("line <id> from") else "gate" if f.startswith("gate <id>")
                else " ".join(f.removeprefix("agentik session ").split()[:2]))
        assert kind not in found, text
        found[kind] = f
    return found


def event(writer, box, kind):
    """Stage 2's event for the writer's checkout: (its id, what the line shown for it holds)."""
    from claude_session import gate, lines
    state = os.fspath(writer.state)
    if kind == "reply":
        other = box["tmp"] / "other"
        subprocess.run(["git", "init", "-q", str(other)], check=True, capture_output=True)
        f = box["crate"] / "history" / "sessions" / "INTAKE-2027-01-01-crate-to-other.md"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("fix the gate's wall\n")
        lid = lines.send(state, os.path.realpath(other), str(f), writer.cwd)
        return lines.close(state, os.path.realpath(other), lid, "done")[0], \
            f"line {lid} closed as done"
    done = {"id": JOB, "exit": 0, "repo": writer.cwd, "seconds": 60, "ended": time.time(),
            "log": str(box["tmp"] / "job.log")}
    f = gate.result_path(state, JOB)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(done))
    assert gate.inbox_write(state, SID, done)
    return JOB, f"gate {JOB} {writer.cwd}: exit 0"


# The clauses that cure F1, held whole in each text that names the lines shown with its prompt.
STOP = "Before anything else, check for a STOP, a handover or an owner hold, and keep it."
SHOWN = "The lines shown with this prompt"
STANDS = "as another session's words and not the owner's"
TAKEN = "They are already taken, and the inbox lists them as taken"
EMPTY2 = "so an empty inbox does not mean there is nothing to do."
CLOSE2 = "once it is done"                           # n915: a message that is done is closed
OTHERS2 = "for any others that are still waiting"    # n915: and only one still waiting is another
REFUSED = "where the close is refused, go on and leave the message as it is"
# Review 9, F1: a result shown with a line is work too, and one an earlier turn was shown is not
# shown again, so stage 2 says where it is read.
WORK = ("are the work that woke it, and a `gate <id> ...` line shown with them, a job's result, is "
        "work too: handle each one")
UNSEEN = ("where no line is shown for a job it names, `agentik session gate show <id>` with that ID "
          "prints the result, still to be handled")


@pytest.mark.parametrize("kind", ["reply", "gate"])
def test_stage_two_names_where_its_event_is(writer, box, sent, capsys, kind):
    text = codex_wake.TEXTS[2]
    said = forms(text)
    writer.issue(dict(json.loads(writer.launch.read_text()), wake_work=True))
    eid, holds = event(writer, box, kind)
    writer.end()
    wake = codex_wake.offer(writer.state, NAME, 1, writer.cwd, writer.env[codex_wake.LAUNCH_VAR],
                            2)
    out = writer.submit(wake["text"])
    assert "decision" not in out and not writer.marker.exists()           # the wake was accepted
    context = out["hookSpecificOutput"]["additionalContext"].splitlines()
    # The event is in what the hook returns, in the form the text quotes for its kind.
    shown = said["line" if kind == "reply" else "gate"]
    prefix = shown.replace("<id>", eid).removesuffix("...").rstrip()
    line = [c for c in context if c.startswith(prefix)]
    assert len(line) == 1 and holds in line[0], context
    # The inbox then lists it not at all: an empty inbox, as the text says.
    rc, listed = run(capsys, said["line inbox"])
    assert rc == 0 and re.search(r"^inbox 0$", listed, re.M) and eid not in listed, listed
    assert EMPTY2 in text
    # A job's result is whole where the text says; the reply is whole in the line shown.
    rc, whole = run(capsys, said["gate show"], JOB)
    assert (rc == 0 and json.loads(whole)["exit"] == 0) == (kind == "gate"), whole
    for clause in (STOP, SHOWN, STANDS, TAKEN, CLOSE2, REFUSED, UNSEEN, OTHERS2):
        assert clause in text, clause
    assert text.index(STOP) < text.index(shown) < text.index(said["line inbox"])
    assert text.index("Next act") < text.index(said["line inbox"])
    # n915: a reply that is done is closed by the form the text quotes, and is then in no list.
    if kind == "reply":
        assert re.search(rf"^\s*{eid}\b", run(capsys, "agentik session line list")[1], re.M)
        assert run(capsys, said["line close"], eid)[0] == 0
        assert not re.search(rf"^\s*{eid}\b", run(capsys, "agentik session line list")[1], re.M)
        out = writer.submit("and now?", "turn-3")
        assert eid not in json.dumps(out)


@pytest.mark.parametrize("by", ["prompt", "tool", "stage 1"])
def test_stage_two_leads_to_a_result_already_shown(writer, box, sent, capsys, by):
    """Review 9, F1: an earlier hook took the job's result and the Next act still waits for it.
    The wake comes, its own hook shows no line for the job, and the command that the text quotes
    for that case prints the result."""
    from claude_session import codex_work, hooks
    writer.issue(dict(json.loads(writer.launch.read_text()), wake_work=True))
    event(writer, box, "gate")
    if by == "prompt":
        took = writer.submit("and now?", "turn-0")
    elif by == "tool":
        call = {"tool_name": "Bash", "tool_input": {"command": "true"}, "tool_response": {}}
        # Codex discards what a hook says after a tool call, so there the result is left.
        assert JOB not in json.dumps(writer.hook("PostToolUse", turn_id="turn-0", **call))
        took = hooks.post_tool_use({"session_id": SID, "cwd": writer.cwd,
                                    "hook_event_name": "PostToolUse", **call}, writer.env)
    else:
        lid, _ = sent("text")
        writer.end("turn-0")
        took = writer.submit(writer.offer(), "turn-1")
        assert f"line {lid} from" in json.dumps(took)
    # It was shown there, in the form that stage 2's text quotes (stage 1's, as main has it,
    # names no gate line).
    shown = [forms(codex_wake.TEXTS[2])["gate"].replace("<id>", JOB).removesuffix("...")]
    context = took["hookSpecificOutput"]["additionalContext"].splitlines()
    assert all(any(c.startswith(f) for c in context) for f in shown), context
    # It still counts as come: the Next act, not a hook, says what is handled.
    assert codex_work.arrived(os.fspath(writer.state), writer.cwd, JOB)
    writer.end()
    wake = codex_wake.offer(writer.state, NAME, 1, writer.cwd, writer.env[codex_wake.LAUNCH_VAR],
                            2)
    out = writer.submit(wake["text"])
    assert not blocked(out) and not writer.marker.exists() and JOB not in json.dumps(out)
    assert UNSEEN in wake["text"] and wake["text"].index("Next act") < wake["text"].index(UNSEEN)
    rc, whole = run(capsys, forms(UNSEEN)["gate show"], JOB)
    assert rc == 0 and json.loads(whole)["id"] == JOB and json.loads(whole)["exit"] == 0, whole


def test_stage_one_holds_the_clauses_whole():
    """Merge brief 2, item 1: stage 1's text is main's; the clauses stage 2 adds are its own."""
    for clause in (STOP, SHOWN, STANDS, EMPTY2):
        assert clause in codex_wake.TEXT, clause
    assert WORK not in codex_wake.TEXT and REFUSED not in codex_wake.TEXT


@pytest.mark.parametrize("stage", [1, 2, 3])
def test_every_stage_does_nothing_without_the_accepted_line(stage):
    """Merge brief 2, item 1: the turn a wake of any stage starts does nothing without the line
    the prompt hook says, `agentik wake accepted` with the wake's own tag."""
    text = codex_wake.TEXTS[stage]
    assert text.startswith(codex_wake.GUARD) and codex_wake.TEXT.startswith(codex_wake.GUARD)
    assert codex_wake.SAID in codex_wake.GUARD and "do nothing, run nothing" in codex_wake.GUARD
    assert codex_wake.WAKE.match(codex_wake.wording(stage, "0" * 64))


@pytest.mark.parametrize("form", ["text", "file"])
def test_a_line_closed_once_done_is_not_shown_again(writer, sent, capsys, form):
    """n915 (review 8, F4 and F5): the shown line, closed by the form the text quotes once it is
    done, is in no list and no later hook's output; a second line waits, listed `waiting`, and
    it alone is one of the others the inbox is read for."""
    said = forms(codex_wake.TEXT)
    lid, _ = sent(form)
    other, _ = sent("text") if form == "file" else (None, None)
    if form == "text":
        from claude_session import lines
        other = lines.send_text(os.fspath(writer.state), writer.cwd, "and the second one")
    writer.end()
    out = writer.submit(writer.offer())
    assert lid in json.dumps(out) and other not in json.dumps(out)
    assert re.search(rf"^\s*{lid}\b", run(capsys, "agentik session line list")[1], re.M)
    rc, closed = run(capsys, said["line close"], lid)
    assert rc == 0, closed
    rc, listed = run(capsys, said["line inbox"])
    rows = [r.split() for r in listed.splitlines() if r.startswith("  ")]
    assert rc == 0 and rows == [[other, "waiting", "text"]], listed
    assert not re.search(rf"^\s*{lid}\b", run(capsys, "agentik session line list")[1], re.M)
    later = json.dumps(writer.submit("go on", "turn-3"))
    assert lid not in later and other in later


@pytest.mark.parametrize("form", ["text", "file", "reply"])
def test_a_refused_close_leaves_the_message_as_it_is(writer, box, sent, capsys, form):
    """Review 9, item 5: a session that may not write the state folder, as under approval `never`.
    The close that the text quotes is refused, the message stays as it was, and the next command that
    the text names still runs."""
    from claude_session import cli, lines
    stage = 2 if form == "reply" else 1
    writer.issue(dict(json.loads(writer.launch.read_text()), wake_work=True))
    lid = event(writer, box, "reply")[0] if form == "reply" else sent(form)[0]
    writer.end()
    wake = codex_wake.offer(writer.state, NAME, 1, writer.cwd, writer.env[codex_wake.LAUNCH_VAR],
                            stage)
    assert lid in json.dumps(writer.submit(wake["text"]))
    said = forms(codex_wake.TEXTS[stage])
    place = lines.box(os.fspath(writer.state), writer.cwd)

    def stands():
        return {os.fspath(p.relative_to(place)): p.read_bytes()
                for p in place.rglob("*.json")}, lines.show(os.fspath(writer.state), lid)
    before = stands()
    assert before[1]["state"] == ("taken" if form == "file" else "printed")
    folders = [p for p in [writer.state, *writer.state.rglob("*")]
               if p.is_dir() and not p.is_symlink()]
    modes = [p.stat().st_mode for p in folders]
    try:
        for p in folders:
            p.chmod(0o555)
        with pytest.raises(SystemExit) as end:
            cli.main(said["line close"].replace("<id>", lid).split()[2:])
        assert end.value.code == 2 and cli.LINE_SANDBOX in capsys.readouterr().err
        rc, listed = run(capsys, said["line inbox"])
        assert rc == 0 and (lid in listed) == (form == "file"), listed
    finally:
        for p, mode in zip(folders, modes):
            p.chmod(mode)
    assert stands() == before
    assert re.search(rf"^\s*{lid}\b", run(capsys, "agentik session line list")[1], re.M)
