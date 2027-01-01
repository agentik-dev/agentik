"""design/71 section 4: a wake starts at most one turn, and only the idle turn it was offered for.

Every launch here is a hand-written `launch.json` in a temporary state folder; no Codex runs."""
import contextlib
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
    assert accepted == {"thread": SID, "turn": "turn-1"}
    out = writer.submit(text, "turn-3")                # a second copy finds no marker
    assert blocked(out) and writer.refused()["turn"] == "turn-3" and writer.offer() is None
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
    assert writer.marker.exists()
    writer.launch.unlink()
    assert _chain(box, "quit")[0] == 0
    assert not writer.marker.exists()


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
    assert said.index("STOP") < said.index(shown) < said.index(inbox)


@pytest.mark.parametrize("form", ["text", "file"])
def test_with_the_hooks_output_missing_the_line_is_in_the_inbox(writer, sent, capsys, form):
    _, _, inbox = quoted()
    lid, _ = sent(form)
    writer.end()
    assert writer.offer()                           # the host lets it through with no hook run
    rc, listed = run(capsys, inbox)
    kind = "text" if form == "text" else "request"
    assert rc == 0 and [lid, "waiting", kind] in [r.split() for r in listed.splitlines()], listed


@pytest.mark.parametrize("was", ["before", "shipped"])
def test_a_wake_the_version_before_wrote_is_no_owner_input(writer, was):
    """F1, item 3: a wake queued before the update and submitted after it is judged as a wake:
    accepted once for its idle turn, refused after, and never spends the marker as owner input.
    Fix brief 9, item 3: so is one in the text batch 0101 shipped."""
    from test_codex_offer import OLD
    writer.end()
    tag = codex_wake.TAG.search(writer.offer())[1]
    assert OLD[was] not in writer.offer() and OLD[was] not in codex_wake.TEXTS.values()
    old = f"{codex_wake.PREFIX}{OLD[was]} [agentik wake {tag}]"
    assert not blocked(writer.submit(old)) and not writer.marker.exists()
    assert json.loads((writer.home / "wake-accepted.json").read_text())["turn"] == "turn-1"
    assert blocked(writer.submit(old, "turn-3"))                    # a second copy finds none
    writer.end("turn-3")
    assert blocked(writer.submit(old, "turn-4")) and writer.marker.exists()   # stale: refused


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
EMPTY = "so an empty inbox does not mean there is nothing to do."
CLOSE = "once it is done"                           # n915: a message that is done is closed
OTHERS = "for any others that are still waiting"    # n915: and only one still waiting is another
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
    assert EMPTY in text
    # A job's result is whole where the text says; the reply is whole in the line shown.
    rc, whole = run(capsys, said["gate show"], JOB)
    assert (rc == 0 and json.loads(whole)["exit"] == 0) == (kind == "gate"), whole
    for clause in (STOP, SHOWN, STANDS, TAKEN, CLOSE, REFUSED, UNSEEN, OTHERS):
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
    # It was shown there, in the form that both texts quote.
    shown = [f.replace("<id>", JOB).removesuffix("...")
             for f in (forms(codex_wake.TEXT)["gate"], forms(codex_wake.TEXTS[2])["gate"])]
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
    for clause in (STOP, SHOWN, WORK, STANDS, TAKEN, EMPTY, CLOSE, REFUSED, OTHERS):
        assert clause in codex_wake.TEXT, clause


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
