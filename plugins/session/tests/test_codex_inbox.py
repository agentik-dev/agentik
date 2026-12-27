"""Codex inbox snapshots use only the test checkout and temporary state."""
import json
import os
import re
import subprocess
import time

import pytest

from claude_session import cli, codex_chain, codex_statusline, lines, rules
from test_in3_line import SID, send, state
from test_lr3_standing import _codex_thread, verb


@pytest.fixture
def repos(tmp_path, monkeypatch):
    pair = [tmp_path / name for name in ("alpha", "beta")]
    for folder in pair:
        subprocess.run(["git", "init", "-q", str(folder)], check=True)
    monkeypatch.chdir(pair[0])
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    return [p.resolve() for p in pair]


def read(capsys, *args, code=0):
    rc, out, err = verb(capsys, "inbox", *args)
    assert rc == code, (out, err)
    cursor = re.search(r"^cursor ([a-f0-9]{32})$", out, re.M)
    assert cursor, out
    return cursor.group(1), out


def test_arrivals_between_calls_and_receipts(repos, capsys, monkeypatch):
    a, b = repos
    first, _ = read(capsys)
    assert not lines.box(state(), str(a)).exists()
    file_id = send(b, a, "private words")
    text_id = lines.send_text(state(), str(a), "private words")
    second, out = read(capsys, "--after", first, "--timeout", "1")
    assert first != second and file_id in out and text_id in out
    assert "waiting" in out and "private" not in out and str(a) not in out
    assert {x["state"] for x in lines.listing(state(), str(b))["sent"]} == {"waiting"}
    assert verb(capsys, "show", file_id)[0] == 0
    third, out = read(capsys, "--after", second, "--timeout", "1")
    assert third != second and file_id in out and "opened" in out
    assert lines.listing(state(), str(b))["sent"][0]["state"] == "opened"
    lines.close(state(), str(a), text_id, "done")
    new_id = lines.send_text(state(), str(a), "private words")
    fourth, out = read(capsys, "--after", third, "--timeout", "1")
    assert fourth != third and new_id in out and text_id not in out
    back, _ = lines.close(state(), str(a), file_id, "done")
    assert file_id not in read(capsys, "--after", fourth, "--timeout", "1")[1]
    monkeypatch.chdir(b)
    _, out = read(capsys)
    assert back in out and "reply" in out and new_id not in out and file_id not in out


@pytest.mark.parametrize("form", ["file", "text"])
@pytest.mark.parametrize("inherited", [False, True])
def test_cli_thread_exclusion_and_receipts(repos, monkeypatch, capsys, form, inherited):
    sender, recipient = repos
    if inherited:
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "outer-session")
    monkeypatch.setenv("CODEX_THREAD_ID", "first-thread")
    path = sender / "request.md"
    path.write_text("A request")
    arg = str(path) if form == "file" else "A notice"
    rc, out, err = verb(capsys, "send", str(recipient), "--" + form, arg)
    assert rc == 0, err
    lid = out.strip()
    assert lines.ID.fullmatch(lid)

    def check(checkout, thread, item, own):
        monkeypatch.chdir(checkout)
        monkeypatch.setenv("CODEX_THREAD_ID", thread)
        footer = codex_statusline.text({"thread": {"id": thread, "workspace": {"cwd": str(checkout)}}})
        assert footer.startswith("ak-cod · ctx " if own else "ak-cod · inbox 1 · ctx ")
        assert ("inbox 1" in footer) == (not own)
        assert (item in read(capsys)[1]) == (not own)
        rc, out, err = verb(capsys, "show", item)
        assert rc == 0, err
        assert "by" not in json.loads(out)["pointer"]
        assert json.loads(out)["state"] == ("waiting" if own else "opened")
        assert ("first-thread" not in out and "second-thread" not in out
                and "outer-session" not in out)

    check(recipient, "first-thread", lid, True)
    check(recipient, "second-thread", lid, False)
    rc, out, err = verb(capsys, "close", lid, "--as", "done")
    assert rc == 0, err
    if form == "file":
        reply = out.strip()
        assert lines.ID.fullmatch(reply)
        check(sender, "second-thread", reply, True)
        check(sender, "first-thread", reply, False)
    else:
        assert "no sender" in out


def test_arrival_during_poll_and_stable_timeout(repos, capsys, monkeypatch):
    from claude_session import line_inbox
    a, b = repos
    send(b, a)
    first, _ = read(capsys)
    clock = [0]
    arrived = []
    def step(delta):
        assert 0 < delta <= 5
        clock[0] += delta
        if not arrived:
            arrived.append(lines.send_text(state(), str(a), "later"))
    monkeypatch.setattr(line_inbox.time, "sleep", step)
    monkeypatch.setattr(line_inbox.time, "monotonic", lambda: clock[0])
    second, out = read(capsys, "--after", first)
    assert arrived[0] in out and second != first
    before = clock[0]
    last, out = read(capsys, "--after", second, "--timeout", "31", code=1)
    assert last == second and "timeout" in out and clock[0] == before + 31


def test_text_only_status_and_footer_then_reply(repos, tmp_path, monkeypatch, capsys):
    a, b = repos
    _codex_thread(a, tmp_path, monkeypatch)
    monkeypatch.setenv("AGENTIK_HOST", "codex")
    monkeypatch.setenv("AGENTIK_CODEX_CHAIN", "test-chain")
    monkeypatch.setenv("AGENTIK_CHAIN", "test-chain")
    monkeypatch.setenv("AGENTIK_CHAIN_GEN", "2")
    text_id = lines.send_text(state(), str(a), "private words")
    req = send(a, b)
    def check(n):
        capsys.readouterr()
        assert cli.main(["status", "--host", "codex"]) == 0
        out = capsys.readouterr().out
        assert "CHECKPOINT: 85%" in out and "line inbox" in out and "private" not in out
        assert "1 text" in out and ("1 reply" in out) == (n == 2)
        assert "line list" in out and "answer each request between items" in out
        assert "authorized" not in out and "receipt is optional" in out
        assert cli.main(["status", "--host", "codex", "--json"]) == 0
        status = json.loads(capsys.readouterr().out)
        assert "inbox" not in str(status)
        def footer(p):
            return codex_statusline.text({"thread": {"id": SID, "workspace": {"cwd": str(p)}}})
        assert f"inbox {n}" in footer(a) and "private" not in footer(a)
        assert "inbox " not in footer(tmp_path)
    check(1)
    back, _ = lines.close(state(), str(b), req, "done")
    check(2)
    assert back in read(capsys)[1]
    assert {x["id"] for x in lines.listing(state(), str(a))["to"]
            if x["state"] == "waiting"} == {text_id, back}
    monkeypatch.setenv("CLAUDE_SESSION_HELPER", "1")
    assert verb(capsys, "inbox")[0] == 2
    assert cli.main(["status", "--host", "codex"]) == 0
    assert "line inbox" not in capsys.readouterr().out


def test_age_and_aside_survive(repos, tmp_path, monkeypatch, capsys):
    a, b = repos
    _codex_thread(a, tmp_path, monkeypatch)
    send(b, a)
    aside = lines.box(state(), str(a)) / lines.ASIDE
    aside.mkdir()
    (aside / "0123456789ab.json").write_text("{}")
    assert cli.main(["status", "--host", "codex"]) == 0
    out = capsys.readouterr().out
    assert "1 requests open here, the oldest" in out and "1 set aside" in out


def test_excludes_own_text_and_linked_worktree(repos, capsys, tmp_path, monkeypatch):
    a, b = repos
    monkeypatch.setenv("CODEX_THREAD_ID", SID)
    mine = lines.send_text(state(), str(a), "mine", by=SID)
    assert mine not in read(capsys)[1]
    linked = tmp_path / "linked"
    linked.mkdir()
    (linked / ".git").write_text("gitdir: " + str(a / ".git"))
    monkeypatch.chdir(linked)
    assert verb(capsys, "inbox")[0] == 2


def test_unreadable_inbox(repos, capsys, monkeypatch):
    from claude_session import line_inbox
    a, b = repos
    send(b, a)
    def refused(path):
        raise PermissionError("unreadable")
    monkeypatch.setattr(line_inbox, "_read", refused)
    assert verb(capsys, "inbox")[0] == 2
    assert "unavailable" in line_inbox.summary(os.environ, str(a), SID)
    assert line_inbox.summary(os.environ, str(a), SID, compact=True) is None


def test_bounded_output_and_untrusted_entries(repos, capsys):
    a, b = repos
    ids = [lines.send_text(state(), str(a), "private words", now=time.time() + i) for i in range(22)]
    box = lines.box(state(), str(a))
    foreign = lines.send_text(state(), str(b), "private words")
    other = lines.box(state(), str(b)) / (foreign + ".json")
    (box / other.name).write_bytes(other.read_bytes())
    (box / "0123456789ab.json").write_text("{")
    os.mkfifo(box / "0123456789ac.json")
    (box / "0123456789ad.json").symlink_to(other)
    _, out = read(capsys)
    assert ids[-1] in out and ids[0] not in out and len(out) < 1024
    assert "private" not in out and foreign not in out and "0123456789" not in out


@pytest.mark.parametrize("args", [
    ("--after", "bad"), ("--timeout", "10"), ("--after", "a"*32, "--timeout", "-1"),
    ("--after", "a"*32, "--timeout", "3601"), ("--after", "a"*32, "--timeout", "bad")])
def test_invalid_inbox_arguments(repos, capsys, args):
    assert verb(capsys, "inbox", *args)[0] == 2


def test_restart_recovers_prior_sends_before_answering_new_file(repos, capsys):
    receiver, sender = repos
    prior = {}
    for _ in range(10):
        lid = send(sender, receiver)
        reply, _ = lines.close(state(), str(receiver), lid, "done")
        lines.close(state(), str(sender), reply, "done")
        prior[lid] = reply
    new = send(sender, receiver)
    _, snapshot = read(capsys)
    assert new in snapshot
    rc, out, _ = verb(capsys, "list", "--closed", "--json")
    assert rc == 0
    rows = json.loads(out)
    assert {r["closes"]: r["id"] for r in rows["sent"]} == prior
    pending = [r for r in rows["to"] if not r["closed"]]
    assert [r["id"] for r in pending] == [new]
    assert pending[0]["file"] and pending[0]["from"] == str(sender)
    assert pending[0]["state"] == "waiting"  # listing leaves the receipt untouched
    prior[new], _ = lines.close(state(), str(receiver), new, "waits", note="Owner approval is required")
    sent = lines.listing(state(), str(receiver))["sent"]
    assert len(sent) == len(prior) and {r["closes"]: r["id"] for r in sent} == prior


def test_optional_receipt_failure_does_not_block_reply(repos, capsys, monkeypatch):
    receiver, sender = repos
    lid = send(sender, receiver)
    monkeypatch.setattr(lines, "mark_opened", lambda *a: "permission denied")
    rc, out, err = verb(capsys, "show", lid)
    assert rc == 1 and json.loads(out)["pointer"]["file"]
    assert "receipt not recorded" in err and "permission denied" in err
    assert "optional for a reply" in err and "only if" in err and "with permission" in err
    _, snapshot = read(capsys)
    assert "optional" in snapshot and "line list --closed --json" in snapshot
    assert "waiting" in snapshot
    rc, reply, err = verb(capsys, "close", lid, "--as", "done")
    assert rc == 0, err
    sent = lines.listing(state(), str(receiver))["sent"]
    assert [(r["closes"], r["id"]) for r in sent] == [(lid, reply.strip())]


def test_startup_and_sender_advice(repos, capsys):
    a, b = repos
    prompt = codex_chain.prompt("start")
    assert prompt.endswith(codex_chain.METER) and "`agentik session line inbox`" in rules.MESSAGES
    rc, out, err = verb(capsys, "send", str(b), "--text", "private words")
    assert rc == 0 and "registered" in err and "line inbox" in err


@pytest.fixture
def mixed(repos, tmp_path, monkeypatch):
    a, b = repos
    c = (tmp_path / "gamma").resolve()
    subprocess.run(["git", "init", "-q", str(c)], check=True)
    _codex_thread(b, tmp_path, monkeypatch)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(c))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "outer-session")
    return a, b, c, send(a, b), send(a, c)


def test_checkout_exchange(mixed, capsys, monkeypatch):
    a, b, c, request, other = mixed
    sub = b / "sub"
    sub.mkdir()
    monkeypatch.chdir(sub)
    monkeypatch.setenv("AGENTIK_HOST", "codex")

    def call(*args):
        rc, out, err = verb(capsys, *args)
        assert rc == 0, err
        return out.strip()

    def sent():
        return {row["id"]: row["state"] for row in lines.listing(state(), str(a))["sent"]}

    inbox = call("inbox")
    assert request in inbox and other not in inbox
    assert [row["id"] for row in json.loads(call("list", "--json"))["to"]] == [request]
    assert sent() == {request: "waiting", other: "waiting"}
    assert json.loads(call("show", other))["state"] == "waiting"
    assert verb(capsys, "close", other, "--as", "done")[0] == 2
    assert json.loads(call("show", request))["state"] == "opened"
    assert sent() == {request: "opened", other: "waiting"}
    reply = call("close", request, "--as", "done")
    (sub / "request.md").write_text("reverse")
    reverse = call("send", str(a), "--file", "request.md")
    monkeypatch.chdir(a)
    monkeypatch.setenv("CODEX_THREAD_ID", "sender")
    rows = {row["id"]: row for row in json.loads(call("list", "--json"))["to"]}
    assert set(rows) == {reply, reverse}
    assert rows[reply]["closes"] == request and rows[reverse]["closes"] is None
    assert {row["from"] for row in rows.values()} == {str(b)}
    assert json.loads(call("show", reverse))["state"] == "opened"
    assert any(row["id"] == reverse and row["state"] == "opened"
               for row in lines.listing(state(), str(b))["sent"])
    assert lines.show(state(), other)["state"] == "waiting"


@pytest.mark.parametrize("marker,value", [("AGENTIK_HOST", "codex"),
                                          ("AGENTIK_CODEX_CHAIN", "test-chain"),
                                          ("CODEX_THREAD_ID", SID)])
def test_checkout_host_selection(mixed, capsys, tmp_path, monkeypatch, marker, value):
    a, b, c, request, other = mixed
    monkeypatch.delenv("CODEX_THREAD_ID")
    # An ordinary Claude session still uses its project after a directory change.
    assert other in read(capsys)[1]
    monkeypatch.setenv(marker, value)
    assert request in read(capsys)[1]
    monkeypatch.chdir(tmp_path)
    rc, _, err = verb(capsys, "inbox")
    assert rc == 2 and "in no checkout" in err
    assert verb(capsys, "close", other, "--as", "done")[0] == 2
    assert lines.show(state(), other)["state"] == "waiting"


def test_checkout_prompt_without_thread_env(mixed, monkeypatch):
    from claude_session import codex_hooks
    a, b, c, request, other = mixed
    monkeypatch.delenv("CODEX_THREAD_ID")
    monkeypatch.chdir(a)
    event = "UserPromptSubmit"
    payload = {"session_id": SID, "hook_event_name": event, "prompt": "go", "cwd": str(b)}
    out = codex_hooks.handle(event, payload, os.environ)
    assert request in out["hookSpecificOutput"]["additionalContext"]
    assert lines.show(state(), request)["state"] == "taken"
    assert lines.show(state(), other)["state"] == "waiting"
    assert lines.taker({"_agentik_host": "codex", "session_id": SID}, os.environ) is None


def test_checkout_status_and_footer(mixed, capsys, monkeypatch):
    a, b, c, request, other = mixed
    lines.send_text(state(), str(c), "extra")
    assert cli.main(["status", "--host", "codex"]) == 0
    assert "1 requests open here" in capsys.readouterr().out
    monkeypatch.delenv("CODEX_THREAD_ID")
    cli.main(["status", "--host", "codex"])
    output = capsys.readouterr()
    assert "1 requests open here" in output.out + output.err
    monkeypatch.chdir(a)

    def footer(folder):
        return codex_statusline.text({"thread": {"id": SID, "workspace": {"cwd": str(folder)}}})
    assert "inbox 1" in footer(b) and "inbox 2" in footer(c)
    assert lines.show(state(), request)["state"] == lines.show(state(), other)["state"] == "waiting"


def test_checkout_forget(mixed):
    from claude_session import standing
    from test_lr3_standing import rec_file
    a, b, c, request, other = mixed
    for folder in (b, c):
        path = rec_file(folder)
        path.parent.mkdir()
        path.write_text("invalid")
    standing.forget(state(), {"session_id": SID, "cwd": str(b)}, os.environ)
    assert not rec_file(b).exists() and rec_file(c).exists()


@pytest.mark.parametrize("host", ["claude", "codex", None])
def test_checkout_status_dispatch(mixed, host, capsys):
    a, b, c, request, other = mixed
    send(a, c)
    sid = os.environ["CLAUDE_CODE_SESSION_ID"]
    folder = state() / "sessions" / sid
    folder.mkdir(parents=True)
    (folder / "meter.json").write_text(json.dumps({
        "session_id": sid, "turns": 3, "context": 9000, "pct_context": 4.5, "pct_turns": 2.0,
        "ceilings": {"context": 200000, "turns": 150}, "at": time.time()}))
    flags = ["--host", host] if host else []
    assert cli.main(["status", *flags]) == 0
    count = 2 if host == "claude" else 1
    assert f"lines: {count} requests open here" in capsys.readouterr().out


@pytest.mark.parametrize("host", ["claude", None, "codex"])
def test_checkout_hook_dispatch(mixed, host, monkeypatch, capsys):
    import io
    from test_lr3_standing import rec_file
    a, b, c, request, other = mixed
    flags = ["--host", host] if host else []
    codex = host == "codex"
    sid = SID if codex else os.environ["CLAUDE_CODE_SESSION_ID"]
    if codex:
        monkeypatch.delenv("CODEX_THREAD_ID")

    def hook(event):
        payload = {"session_id": sid, "hook_event_name": event, "prompt": "go", "cwd": str(b)}
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
        assert cli.main(["hook", *flags, event]) == 0
        return capsys.readouterr().out

    selected, excluded = (request, other) if codex else (other, request)
    assert selected in hook("UserPromptSubmit")
    assert lines.show(state(), selected)["state"] == "taken"
    assert lines.show(state(), excluded)["state"] == "waiting"
    if not codex:
        for folder in (b, c):
            path = rec_file(folder, sid)
            path.parent.mkdir(exist_ok=True)
            path.write_text("invalid")
        hook("SessionEnd")
        assert rec_file(b, sid).exists() and not rec_file(c, sid).exists()


def test_a_refused_state_write_says_to_run_with_approval(repos, capsys):
    """A sandbox that refuses the state folder: send and close exit 2 and show exits 1, as
    before, and each says that the same command needs approval."""
    a, b = repos
    lid = send(b, a)
    (a / "request.md").write_text("A request")
    folders = [p for p in [state(), *state().rglob("*")] if p.is_dir() and not p.is_symlink()]
    try:
        for p in folders:
            p.chmod(0o555)
        rc, _, err = verb(capsys, "send", str(b), "--file", "request.md")
        assert rc == 2 and cli.LINE_SANDBOX in err, err
        rc, out, err = verb(capsys, "show", lid)
        assert rc == 1 and json.loads(out)["pointer"]["file"]
        assert "outside the sandbox" in err and "optional for a reply" in err, err
        rc, _, err = verb(capsys, "close", lid, "--as", "done")
        assert rc == 2 and cli.LINE_SANDBOX in err, err
    finally:
        for p in folders:
            p.chmod(0o700)
    assert lines.show(state(), lid)["state"] == "waiting"
