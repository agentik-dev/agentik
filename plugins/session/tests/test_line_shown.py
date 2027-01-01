"""Packet line-shown: a line whose hook was cut before its output was out is shown again.

The cuts are of a real hook process, killed by its own SIGKILL at a named step, through both
hosts' entry points. Temp checkouts and a temp state root; the names are made up."""

import json
import os
import signal
import subprocess
import sys
import time

import pytest

from claude_session import gate, harness, hooks, line_inbox, lines, shown, stranded, waiter
from test_in3_line import checkout, send, state

SID = "01234567-89ab-cdef-0123-456789abcdef"
HOOK = """
import os, signal, sys
from claude_session import cli, lines, shown
step = sys.argv.pop(1)

def dies(owner, name, after):
    real = getattr(owner, name)
    def cut(*a, **k):
        if after:
            real(*a, **k)
        sys.stdout.flush()
        os.kill(os.getpid(), signal.SIGKILL)
    setattr(owner, name, cut)

if step == "unmarked":
    dies(shown, "make", False)
elif step == "marked":
    dies(shown, "make", True)
elif step == "moved":
    dies(lines, "take", True)
elif step == "output":
    dies(shown, "done", False)
elif step.startswith("late-"):
    import time
    real = shown.done
    def done(*a, **k):
        if shown._RUN:                  # the hook ends this many seconds after its start
            shown._RUN[0].began = time.monotonic() - float(step[5:])
        real(*a, **k)
    shown.done = done
elif step == "silent":
    real = lines.take
    def take(*a, **k):
        real(*a, **k)
        raise RuntimeError
    lines.take = take
sys.exit(cli.main(sys.argv[1:]))
"""
STEPS = ("unmarked", "marked", "moved", "output")
HOSTS = ("claude", "codex")


@pytest.fixture(autouse=True)
def no_hook_left():
    """`begun` starts a hook in this process; the next test's takes are of none."""
    yield
    shown._RUN.clear()
    shown._BEGAN.clear()


@pytest.fixture
def two(tmp_path, monkeypatch):
    alpha, beta = checkout(tmp_path, "alpha"), checkout(tmp_path, "beta")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(alpha))
    monkeypatch.delenv("CLAUDE_CODE_ENTRYPOINT", raising=False)
    return alpha, beta


def args(host, event):
    return ["hook", *(["--host", "codex"] if host == "codex" else []), event]


def payload(co, event, **more):
    return json.dumps({"session_id": SID, "cwd": str(co), "hook_event_name": event,
                       "prompt": "go", "source": "startup", "turn_id": "turn-9",
                       "tool_name": "Bash", "tool_input": {"command": "ls"}, **more})


def hook(co, host="claude", event="UserPromptSubmit", step="whole", sid=SID):
    """One hook of `host` in a process of its own, cut at `step`; what it printed."""
    env = dict(os.environ, **({"CODEX_THREAD_ID": sid} if host == "codex" else {}))
    r = subprocess.run([sys.executable, "-c", HOOK, step, *args(host, event)], text=True,
                       input=payload(co, event, session_id=sid), capture_output=True, env=env,
                       cwd=str(co), timeout=60)
    assert r.returncode == (-signal.SIGKILL if step in STEPS else 0), r.stderr
    return r.stdout


def box(co):
    return lines.box(state(), str(co))


def marks(co):
    return shown.names(box(co))


def where(co, lid):
    return [f for f in ("", "taken", "again", "closing", "closed", "aside")
            if (box(co) / f / f"{lid}.json").exists()]


def text(co, words="a text with no file"):
    return lines.send_text(state(), str(co), words)


def old(co, lid, folder="", seconds=3600):
    """The line was sent `seconds` ago, by its own member and its file's time."""
    p = box(co) / folder / f"{lid}.json"
    ptr = json.loads(p.read_text())
    ptr["sent"] -= seconds
    p.write_text(json.dumps(ptr))
    os.utime(p, (ptr["sent"],) * 2)


def listed(co, lid):
    return next(i["state"] for i in lines.listing(state(), str(co))["to"] if i["id"] == lid)


def mark(co, lid, **more):
    p = box(co) / "showing" / f"{lid}.json"
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps({"id": lid, "folder": "taken", "pid": None, "at": time.time(),
                             "wall": 5, "token": "t", **more}))
    return p


# ---- item 1: a mark around the showing ----

@pytest.mark.parametrize("host", HOSTS)
def test_a_whole_hook_leaves_no_mark(two, host):
    lid = text(two[0])
    assert lid in hook(two[0], host)
    assert where(two[0], lid) == ["taken"] and marks(two[0]) == []
    assert lid not in hook(two[0], host)
    assert listed(two[0], lid) == "printed"


@pytest.mark.parametrize("host", HOSTS)
def test_a_hook_that_takes_no_line_writes_nothing(two, host):
    alpha, beta = two
    hook(alpha, host)
    assert not box(alpha).exists() or not (box(alpha) / "showing").exists()


@pytest.mark.parametrize("step", STEPS)
@pytest.mark.parametrize("event", ("UserPromptSubmit", "SessionStart"))
@pytest.mark.parametrize("host", HOSTS)
def test_a_cut_at_each_step_never_hides_the_line(two, host, event, step):
    alpha, beta = two
    lid = text(alpha)
    printed = hook(alpha, host, event, step)
    assert (lid in printed) == (step == "output")
    assert marks(alpha) == ([] if step == "unmarked" else [lid])
    assert where(alpha, lid) == ["" if step in ("unmarked", "marked") else "taken"]
    assert listed(alpha, lid) == "waiting"
    assert lid in hook(alpha, host, "UserPromptSubmit")
    assert marks(alpha) == [] and where(alpha, lid) == ["taken"]
    assert lid not in hook(alpha, host, "UserPromptSubmit")


@pytest.mark.parametrize("step", STEPS)
def test_a_tool_calls_hook_has_the_same_cover(two, step):
    lid = text(two[0])
    hook(two[0], event="PostToolUse", step=step)
    assert lid in hook(two[0], event="PostToolUse")
    assert marks(two[0]) == []


@pytest.mark.parametrize("host", HOSTS)
def test_a_line_taken_and_left_out_of_the_output_waits_again(two, host):
    lid = text(two[0])
    assert lid not in hook(two[0], host, step="silent")
    assert marks(two[0]) == [lid] and listed(two[0], lid) == "waiting"
    assert lid in hook(two[0], host)


def begun(co, wall=5.0, **more):
    """In this process: a hook of `wall` seconds that has taken its line."""
    shown.begin(wall)
    return lines.take(state(), {"session_id": SID, **more}, os.environ)


class Out:
    def __init__(self, error=None):
        self.error, self.flushed = error, False

    def flush(self):
        self.flushed = True
        if self.error:
            raise self.error


def test_the_mark_goes_only_after_the_flush_and_inside_the_limit(two, monkeypatch):
    alpha = two[0]
    for out, late, left in ((Out(), 0, 0), (Out(BrokenPipeError()), 0, 1), (Out(), 4.5, 1)):
        lid = text(alpha)
        line = begun(alpha)
        assert lid in line and marks(alpha) == [lid]
        shown._RUN[0].began -= late
        shown.done(json.dumps({"c": line}), out)
        assert out.flushed and len(marks(alpha)) == left, late
        shown.drop(box(alpha), lid)


def test_the_limit_runs_from_the_shims_start(two):
    shown.started(str(time.time_ns() - 4_500_000_000))
    lid = text(two[0])
    line = begun(two[0])
    shown.done(json.dumps(line), Out())
    assert marks(two[0]) == [lid]


@pytest.mark.parametrize("took", [4.05, 4.45])
def test_a_hook_that_ends_inside_its_deadline_shows_its_line_once(two, took):
    """Review 10, F2: Claude takes a prompt hook's output up to 5 s, and the hook's own deadline is
    half a second inside that. One that ends between 4.0 and 4.5 s takes its mark off, and the next
    prompt shows the next line."""
    alpha = two[0]
    first = text(alpha, "the first")
    old(alpha, first)
    second = text(alpha, "the second")
    assert first in hook(alpha, step=f"late-{took}") and marks(alpha) == []
    out = hook(alpha)
    assert second in out and first not in out
    assert shown.SPARE is harness.HOOK_MARGIN           # one number, the hook's own


def test_a_mark_that_cannot_be_written_moves_nothing(two, monkeypatch):
    lid = text(two[0])

    def full(path, doc):
        raise OSError(28, "no space")
    monkeypatch.setattr(shown, "_write", full)
    assert begun(two[0]) is None
    assert where(two[0], lid) == [""] and marks(two[0]) == []


def test_a_line_that_did_not_move_keeps_no_mark(two, monkeypatch):
    lid = text(two[0])
    monkeypatch.setattr(lines, "_move", lambda p, folder: None)
    assert begun(two[0]) is None
    assert where(two[0], lid) == [""] and marks(two[0]) == []


@pytest.mark.parametrize("event", ("Stop", "UserPromptSubmit"))
def test_a_hook_is_over_when_its_dispatch_returns(two, monkeypatch, event):
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO(payload(two[0], event)))
    assert hooks.dispatch(event) == 0 and shown._RUN == []
    lid = text(two[0])
    assert lid in lines.take(state(), {"session_id": "s"}, os.environ)
    assert marks(two[0]) == []


# ---- item 2: a marked line whose hook is over waits again ----

def test_while_the_hook_runs_the_line_is_not_shown_twice(two):
    alpha = two[0]
    lid = text(alpha)
    began = time.time()
    other = subprocess.Popen(["/bin/sleep", "60"])
    try:
        assert lid in lines.take(state(), {"session_id": "s"}, os.environ)
        mark(alpha, lid, pid=other.pid, at=began)
        assert listed(alpha, lid) == "printed"
        for event in ("UserPromptSubmit", "SessionStart"):
            assert lid not in hook(alpha, event=event)
        assert marks(alpha) == [lid]
        # Its process id still answers, and its host's limit is SLACK behind: over.
        mark(alpha, lid, pid=other.pid, at=began - 5 - shown.SLACK - 1)
        assert listed(alpha, lid) == "waiting"
        mark(alpha, lid, pid=other.pid, at=began)
    finally:
        other.kill()
        other.wait()
    assert listed(alpha, lid) == "waiting"
    assert lid in hook(alpha)


def test_lines_are_shown_oldest_first(two):
    alpha = two[0]
    first, second, third = (text(alpha, w) for w in ("one", "two", "three"))
    for n, lid in enumerate((first, second, third)):
        old(alpha, lid, seconds=1000 - 100 * n)
    assert first in hook(alpha)
    hook(alpha, step="moved")
    assert where(alpha, second) == ["taken"]
    assert second in hook(alpha)
    assert third in hook(alpha)


@pytest.mark.parametrize("form", ("text", "request"))
def test_every_reader_says_waiting(two, form, capsys):
    alpha, beta = two
    lid = text(alpha) if form == "text" else send(beta, alpha)
    old(alpha, lid)
    hook(alpha, step="moved")
    assert listed(alpha, lid) == "waiting" and lines.show(state(), lid)["state"] == "waiting"
    for only in (False, True):
        rows = line_inbox.snapshot(state(), str(alpha), SID, waiting_only=only)
        assert rows[lid][:2] == ("waiting", form)
    env = dict(os.environ, CODEX_THREAD_ID=SID)
    assert line_inbox.summary(env, str(alpha), SID, compact=True) == "inbox 1"
    got, _ = stranded.sweep(state(), str(alpha), older=60)
    assert [(r["id"], r["state"]) for r in got["rows"]] == [(lid, "waiting")]
    assert marks(alpha) == [lid]                # no reader took it off
    hook(alpha)
    assert listed(alpha, lid) == ("printed" if form == "text" else "taken")


def test_an_idle_session_is_woken_for_it(two):
    alpha = two[0]
    lid = text(alpha)
    old(alpha, lid)
    now = time.time()
    assert waiter._wake(state(), str(alpha), SID, now, lambda: True) == 1
    assert waiter._wake(state(), str(alpha), SID, now + 1, lambda: True) == 0
    hook(alpha, step="moved")
    now = time.time()
    ready, _, here = waiter.due(state(), str(alpha), SID, now, waiter.used(
        state(), str(alpha), SID))
    assert ready == [lid] and here == {lid}
    # Woken once for that cut, and once more only for a newer one.
    assert waiter._wake(state(), str(alpha), SID, now + 1, lambda: True) == 1
    assert waiter._wake(state(), str(alpha), SID, now + 2, lambda: True) == 0
    assert lid in hook(alpha)
    assert waiter.due(state(), str(alpha), SID, now, set())[0] == []


def test_a_wake_for_another_line_keeps_a_cut_one_due(two):
    alpha = two[0]
    lid, other = text(alpha, "one"), text(alpha, "two")
    old(alpha, lid)
    root, t, now = state(), str(alpha), time.time()
    assert waiter.record(root, t, SID, now - 60, [lid], {lid, other})
    hook(alpha, step="moved")
    assert waiter.record(root, t, SID, time.time() + 1, [other], {lid, other})
    assert waiter.used(root, t, SID) == {other}


def test_of_hooks_at_once_one_shows_a_cut_line(two):
    alpha = two[0]
    lid = text(alpha)
    hook(alpha, step="moved")
    ps = [subprocess.Popen([sys.executable, "-c", HOOK, "whole", *args("claude", event)],
                           stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, cwd=alpha)
          for event in ("UserPromptSubmit", "SessionStart", "UserPromptSubmit")]
    for p, event in zip(ps, ("UserPromptSubmit", "SessionStart", "UserPromptSubmit")):
        p.stdin.write(payload(alpha, event))
        p.stdin.close()
    said = [p.stdout.read() for p in ps]
    for p in ps:
        p.stdout.close()
        assert p.wait(timeout=60) == 0
    # A SessionStart that came after the showing was out replays it: its once, as ever.
    shows = sum(lid in s for s in said)
    assert shows == 1 if where(alpha, lid) == ["taken"] else shows == 2
    assert marks(alpha) == []


# ---- item 3: where the mark is void, and the replay ----

def test_an_opened_line_is_not_shown_again(two):
    alpha, beta = two
    lid = send(beta, alpha)
    hook(alpha, step="moved")
    assert lines.mark_opened(state(), lid, str(alpha), by=SID) is None
    assert listed(alpha, lid) == "opened"
    assert lid not in hook(alpha)
    assert marks(alpha) == []


def test_a_closed_line_is_not_shown_again(two):
    alpha, beta = two
    lid = send(beta, alpha)
    hook(alpha, step="moved")
    lines.close(state(), str(alpha), lid, "done")
    assert lid not in hook(alpha)
    assert marks(alpha) == [] and where(alpha, lid) == ["closed"]


def test_a_line_that_an_older_version_replayed_is_not_shown_again(two):
    alpha = two[0]
    lid = text(alpha)
    hook(alpha, step="moved")
    (box(alpha) / "again").mkdir()
    os.rename(box(alpha) / "taken" / f"{lid}.json", box(alpha) / "again" / f"{lid}.json")
    assert listed(alpha, lid) == "printed"
    assert lid not in hook(alpha)
    assert marks(alpha) == []


def test_a_mark_whose_line_a_close_has_claimed_stays(two):
    alpha, beta = two
    lid = send(beta, alpha)
    hook(alpha, step="moved")
    (box(alpha) / "closing").mkdir()
    os.rename(box(alpha) / "taken" / f"{lid}.json", box(alpha) / "closing" / f"{lid}.json")
    assert lid not in hook(alpha) and marks(alpha) == [lid]
    os.rename(box(alpha) / "closing" / f"{lid}.json", box(alpha) / "taken" / f"{lid}.json")
    assert lid in hook(alpha)


@pytest.mark.parametrize("step", STEPS)
@pytest.mark.parametrize("host", HOSTS)
def test_the_replay_is_covered_and_its_once_stays_once(two, host, step):
    alpha = two[0]
    lid = text(alpha)
    assert lid in hook(alpha, host)
    hook(alpha, host, "SessionStart", step)
    assert where(alpha, lid) == ["taken" if step in ("unmarked", "marked") else "again"]
    assert listed(alpha, lid) == ("printed" if step in ("unmarked", "marked") else "waiting")
    assert lid in hook(alpha, host, "SessionStart")
    assert where(alpha, lid) == ["again"] and marks(alpha) == []
    assert lid not in hook(alpha, host, "SessionStart")


def test_a_cut_first_showing_keeps_its_replay(two):
    alpha = two[0]
    lid = text(alpha)
    hook(alpha, step="moved")
    assert lid in hook(alpha, event="SessionStart") and where(alpha, lid) == ["taken"]
    assert lid in hook(alpha, event="SessionStart") and where(alpha, lid) == ["again"]
    assert lid not in hook(alpha, event="SessionStart")


def test_a_replay_leaves_a_line_that_a_hook_began_to_show_meanwhile(two):
    """The listing came before the other hook's mark: the claim asks again under the lock."""
    alpha = two[0]
    lid = text(alpha)
    assert lid in lines.take(state(), {"session_id": "s"}, os.environ)
    p = box(alpha) / "taken" / f"{lid}.json"
    mark(alpha, lid, pid=os.getpid())
    assert not lines._claim(box(alpha), p, box(alpha) / "again", json.loads(p.read_text()), "x")
    mark(alpha, lid)
    assert not lines._claim(box(alpha), p, box(alpha) / "again", json.loads(p.read_text()), "x")
    mark(alpha, lid, pid=os.getpid())
    assert not lines._claim(box(alpha), p, box(alpha) / "taken", json.loads(p.read_text()), "x")
    assert where(alpha, lid) == ["taken"]


# ---- item 4: a line given back ----

@pytest.mark.parametrize("folder", ("taken", "again"))
@pytest.mark.parametrize("form", ("text", "request"))
def test_unshow_gives_a_taken_line_back(two, form, folder):
    alpha, beta = two
    lid = text(alpha) if form == "text" else send(beta, alpha)
    hook(alpha)
    if folder == "again":
        hook(alpha, event="SessionStart")
    assert where(alpha, lid) == [folder]
    assert lines.unshow(state(), str(alpha), lid) is True
    assert listed(alpha, lid) == "waiting" and where(alpha, lid) == [folder]
    assert lines.unshow(state(), str(alpha), lid) is True       # once more changes nothing
    assert lid in hook(alpha) and marks(alpha) == []
    assert lid not in hook(alpha)


def test_unshow_refuses_a_line_that_is_opened_closed_closing_or_not_there(two):
    alpha, beta = two
    root, t = state(), str(alpha)
    waits = send(beta, alpha)
    assert lines.unshow(root, t, waits) is False                # it waits already
    hook(alpha)
    lines.mark_opened(root, waits, t, by=SID)
    assert lines.unshow(root, t, waits) is False
    shut = send(beta, alpha)
    hook(alpha)
    with lines._exclusive(box(alpha) / "taken" / f"{shut}.json"):
        assert lines.unshow(root, t, shut) is False             # a close holds it
    (box(alpha) / "closing").mkdir(exist_ok=True)
    (box(alpha) / "closing" / f"{shut}.json").write_text("{}")
    assert lines.unshow(root, t, shut) is False
    (box(alpha) / "closing" / f"{shut}.json").unlink()
    lines.close(root, t, shut, "done")
    for lid in (shut, "0" * 12, "no id", None):
        assert lines.unshow(root, t, lid) is False
    assert lines.unshow(root, str(beta), waits) is False
    assert marks(alpha) == [] == marks(beta)


# ---- item 5: the prune, and a version without the marks ----

def test_the_prune_takes_marks_that_no_line_stands_behind(two):
    alpha, beta = two
    gone, kept, shut = text(alpha, "one"), text(alpha, "two"), send(beta, alpha)
    for _ in range(3):
        hook(alpha)
    for lid in (gone, kept, shut):
        mark(alpha, lid)
    assert marks(alpha) == sorted((gone, kept, shut))
    lines.close(state(), str(alpha), shut, "done")
    (box(alpha) / "taken" / f"{gone}.json").unlink()
    left = box(alpha) / "showing" / f".{gone}.json.abc"
    left.write_text("")
    lines.prune(state(), time.time())
    assert marks(alpha) == [kept] and left.exists()
    lines.prune(state(), time.time() + lines.KEEP + 60)
    assert not left.exists()
    assert where(alpha, kept) == ["taken"]          # a waiting notice never leaves
    assert kept in hook(alpha)
    lines.prune(state(), time.time() + lines.KEEP + 60)
    assert where(alpha, kept) == []


def test_a_mark_under_a_link_is_left(two, tmp_path):
    alpha = two[0]
    text(alpha)
    away = tmp_path / "away"
    away.mkdir()
    (away / ("a" * 12 + ".json")).write_text("{}")
    (box(alpha) / "showing").symlink_to(away)
    lines.prune(state(), time.time())
    assert (away / ("a" * 12 + ".json")).exists()


@pytest.mark.parametrize("raw", ("", "{", "[]", '{"pid": true, "at": "x", "wall": 1e999}',
                                 '{"pid": 99999999999999999999, "folder": 3}'))
def test_a_mark_that_cannot_be_read_gives_the_line_back(two, raw):
    alpha = two[0]
    lid = text(alpha)
    hook(alpha)
    mark(alpha, lid).write_text(raw)
    assert listed(alpha, lid) == "waiting"
    assert lid in hook(alpha) and marks(alpha) == []


# ---- item 6: what it costs where no mark stands ----

def test_a_hook_with_no_mark_standing_lists_one_folder_at_most(two, monkeypatch):
    alpha, beta = two
    seen = []
    real = {n: getattr(os, n) for n in ("listdir", "open")}
    for n in real:
        def spy(path, *a, _n=n, **k):
            if "showing" in str(path):
                seen.append((_n, str(path)))
            return real[_n](path, *a, **k)
        monkeypatch.setattr(os, n, spy)
    assert begun(beta) is None and seen == []               # a checkout with no box
    text(alpha)
    begun(alpha, hook_event_name="PostToolUse")
    shown._RUN.clear()
    for f in (box(alpha) / "showing").iterdir():
        f.unlink()
    seen.clear()
    assert begun(alpha) is None
    assert [n for n, _ in seen] == ["listdir"]
