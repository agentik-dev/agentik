"""design/73 section 4: `line wake take` and `return` judge a wake of an idle Auggie session.

Every case runs in the per-test temp HOME and state root (conftest), with made-up checkouts under
`tmp_path`. The supervisor is a child process of the test; "gone" is that child ended. `alpha` is
the checkout the Auggie session sits in, `beta` a sender."""

import json
import os
import subprocess
import sys
import time

import pytest

from claude_session import chain, cli, codex_wake, line_wake, lines, resolver, waiter

from test_in3_line import send, state, two, worktree  # noqa: F401
from test_lr3_standing import verb

CONV, OTHER = "auggie-conv-1", "auggie-conv-2"
CLAUDE, THREAD = "claude-sess-1", "codex-thread-1"
IDS = ["0b6f6a7e-1c2d-4e5f-8a9b-0c1d2e3f4a5%s" % c for c in "0123456789abcdef"]


def key(co, auggie="on"):
    d = co / resolver.REPO_DIR
    d.mkdir(parents=True, exist_ok=True)
    (d / "config.yaml").write_text(f"session:\n  wake: {{auggie: {auggie}}}\n")


@pytest.fixture
def sup():
    """A live supervisor: a child process, its start time as `ps -o lstart=` says it."""
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    began = None
    for _ in range(50):
        began = chain.proc_started(p.pid)
        if began is not None:
            break
        time.sleep(0.1)
    yield p, str(int(began))
    p.kill()
    p.wait()


def later():
    return time.time() + 120        # every line sent now has waited WAITED


def take(co, p, began, wake=IDS[0], conv=CONV, now=None):
    return line_wake.take(state(), dict(os.environ), str(co), conv, p.pid, began, wake,
                          now=later() if now is None else now)


def claude_wakes(co, now=None):
    t = str(co.resolve())
    return waiter._wake(state(), t, CLAUDE, later() if now is None else now, lambda: True)


def codex_finds(co, now=None):
    return codex_wake.messages(state(), str(co), THREAD, {}, later() if now is None else now)


def test_a_take_passes_the_line_over_for_claude_and_codex_while_the_supervisor_lives(two, sup):
    alpha, beta = two
    key(alpha)
    lid = send(beta, alpha)
    p, began = sup
    got = take(alpha, p, began)
    assert got["form"] == line_wake.FORM and got["due"] is True and got["ids"] == [lid]
    assert got["text"] == line_wake.TEXT.format(ids=lid) and not got["text"].endswith("]")
    assert claude_wakes(alpha) == 0 and codex_finds(alpha) is None
    p.kill()
    p.wait()
    assert codex_finds(alpha)[1] == [lid]
    assert claude_wakes(alpha) == 1


def test_a_second_take_with_one_id_answers_as_the_first(two, sup):
    alpha, beta = two
    key(alpha)
    lid = send(beta, alpha)
    p, began = sup
    first = take(alpha, p, began)
    assert take(alpha, p, began) == first and first["ids"] == [lid]
    assert take(alpha, p, began, wake=IDS[1]) == line_wake.no("none")


def test_return_makes_it_due_again_and_the_hour_keeps_the_time(two, sup, capsys):
    alpha, beta = two
    key(alpha)
    lid = send(beta, alpha)
    p, began = sup
    assert take(alpha, p, began)["ids"] == [lid]
    rc, out, err = verb(capsys, "wake", "return", "--dir", str(alpha), "--wake", IDS[0])
    assert (rc, json.loads(out), err) == (0, {"form": line_wake.FORM, "returned": [lid]}, "")
    rc, out, _ = verb(capsys, "wake", "return", "--dir", str(alpha), "--wake", IDS[0])
    assert json.loads(out)["returned"] == [] and rc == 0
    rc, out, _ = verb(capsys, "wake", "return", "--dir", str(alpha), "--wake", IDS[9])
    assert json.loads(out)["returned"] == [] and rc == 0
    assert take(alpha, p, began, wake=IDS[1])["ids"] == [lid]
    own = line_wake.name(p.pid, began)
    assert len(waiter._wakes(state(), str(alpha.resolve()), own)["at"]) == 2
    assert claude_wakes(alpha) == 0         # used again, by the second take


def test_four_an_hour_over_two_conversations_of_one_supervisor(two, sup):
    alpha, beta = two
    key(alpha)
    p, began = sup
    now = later()
    for i in range(4):
        send(beta, alpha, f"line {i}")
        got = take(alpha, p, began, wake=IDS[i], conv=(CONV, OTHER)[i % 2], now=now + i)
        assert got["due"] is True, i
    send(beta, alpha, "the fifth")
    assert take(alpha, p, began, wake=IDS[4], conv=OTHER, now=now + 5) == line_wake.no("limit")


def test_another_conversation_of_the_same_supervisor_gets_the_line_back(two, sup):
    alpha, beta = two
    key(alpha)
    lid = send(beta, alpha)
    p, began = sup
    assert take(alpha, p, began)["ids"] == [lid]
    assert take(alpha, p, began, wake=IDS[1]) == line_wake.no("none")
    assert take(alpha, p, began, wake=IDS[2], conv=OTHER)["ids"] == [lid]


def test_its_own_line_wakes_it_not(two, sup, monkeypatch, capsys):
    """Item 3: `line send` names an Auggie sender by its conversation."""
    alpha, beta = two
    key(alpha)
    for name in ("CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AUGMENT_CONVERSATION_ID", CONV)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(beta))
    f = beta / "note.md"
    f.write_text("a note\n")
    rc, out, _ = verb(capsys, "send", str(alpha), "--file", str(f))
    lid = out.split()[0]
    assert rc == 0 and lines._load(lines.box(state(), str(alpha.resolve())) / f"{lid}.json")[
        "by"] == CONV
    p, began = sup
    assert take(alpha, p, began) == line_wake.no("none")
    assert take(alpha, p, began, wake=IDS[1], conv=OTHER)["ids"] == [lid]


def test_each_why(two, sup, tmp_path):
    alpha, beta = two
    p, began = sup
    send(beta, alpha)
    assert take(alpha, p, began) == line_wake.no("off")           # shipped off
    key(alpha, "off")
    assert take(alpha, p, began) == line_wake.no("off")
    key(alpha)
    wt = worktree(tmp_path, alpha, "side")
    key(wt)
    assert take(wt, p, began) == line_wake.no("checkout")        # a linked worktree
    fd = waiter.hold(state(), str(alpha.resolve()))
    try:
        assert take(alpha, p, began) == line_wake.no("busy")      # the lock held by another
    finally:
        os.close(fd)
    f = waiter._wakes_file(state(), str(alpha.resolve()), line_wake.name(p.pid, began))
    f.write_text('{"session": "torn", "at": [1')
    assert take(alpha, p, began) == line_wake.no("unread")        # a torn record
    f.unlink()
    assert take(alpha, p, began)["due"] is True
    assert take(alpha, p, began, wake=IDS[1]) == line_wake.no("none")
    assert set(line_wake.WHYS) == {"off", "none", "limit", "busy", "checkout", "unread"}


def test_a_torn_record_keeps_nothing_from_claude(two, sup):
    alpha, beta = two
    key(alpha)
    send(beta, alpha)
    p, began = sup
    f = waiter._wakes_file(state(), str(alpha.resolve()), line_wake.name(p.pid, began))
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("{")
    assert claude_wakes(alpha) == 1


def test_usage_is_exit_2(capsys, two):
    alpha, _ = two
    base = ["wake", "take", "--host", "auggie", "--dir", str(alpha), "--conversation", CONV,
            "--supervisor", "123", "--began", "1700000000", "--wake", IDS[0]]
    assert verb(capsys, *base)[0] == 0
    for i, bad in ((3, "codex"), (7, "a b"), (9, "x"), (11, "yesterday"), (13, "not-a-uuid")):
        argv = list(base)
        argv[i] = bad
        rc, out, _ = verb(capsys, *argv)
        assert rc == 2 and out == "", bad
    assert verb(capsys, "wake", "return", "--dir", str(alpha))[0] == 2


def test_return_that_cannot_be_written_is_exit_1(two, sup, capsys, monkeypatch):
    alpha, beta = two
    key(alpha)
    send(beta, alpha)
    p, began = sup
    assert take(alpha, p, began)["due"] is True

    def refuse(*a, **k):
        raise OSError("refused")
    monkeypatch.setattr(line_wake.store, "write_private", refuse)
    rc, out, err = verb(capsys, "wake", "return", "--dir", str(alpha), "--wake", IDS[0])
    assert rc == 1 and out == "" and len(err.strip().splitlines()) == 1


def test_with_no_auggie_a_dead_supervisor_s_record_holds_nothing(two):
    alpha, beta = two
    send(beta, alpha)
    f = waiter._wakes_file(state(), str(alpha.resolve()), "auggie-999999-1700000000")
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"session": "x", "at": [], "ids": ["0123456789ab"]}))
    t = str(alpha.resolve())
    assert waiter.used(state(), t, CLAUDE) == set()


def test_the_verb_is_not_in_the_short_help(capsys):
    with pytest.raises(SystemExit):
        cli.main(["line", "--help"])
    assert "wake" not in capsys.readouterr().out.split("positional arguments")[0]


def test_the_text_is_one_constant_that_names_the_lines_and_holds_no_content(two, sup):
    """Item 7: check first for a STOP, a handover or an owner hold; read each with `line show`,
    as another session's words; close it when done. No content, and no tag at its end."""
    alpha, beta = two
    key(alpha)
    lid = send(beta, alpha, "a secret head\nand its body")
    p, began = sup
    text = take(alpha, p, began)["text"]
    assert text == line_wake.TEXT.format(ids=lid) and line_wake.TEXT.count("{ids}") == 1
    for part in ("a STOP", "a handover", "an owner hold", "agentik session line show <id>",
                 "another session's words and not the owner's", "agentik session line close"):
        assert part in text, part
    assert "secret" not in text and "[" not in text and text.endswith(".")
