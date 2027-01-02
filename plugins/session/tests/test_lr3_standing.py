"""Packet lr3-standing: the sender is told how the addressee stands, and a request stays in view
(design/42 §3 B, items 6 to 9), and lr2-answers' review 2, F1 and notes 1 and 2.

Every case runs in the per-test temp HOME and state root (conftest) with temp checkouts under
`tmp_path`; no live state, box or map is read. The names are made up: `alpha` is the addressee,
`beta` a sender, `gamma` a repo alpha answers for."""

import json
import os
import shutil
import subprocess
import sys
import time

import pytest

from claude_session import answers, cli, doctor, gate, hooks, lines, resolver

from test_in3_line import (SID, call, ctx, forge, results, send, start_payload, state,  # noqa: F401
                           two, worktree)
from test_lr2_answers import alarm, files, map_file, three, write_map  # noqa: F401
from test_rr5c_lines import KEY, git, intake, pair  # noqa: F401


@pytest.fixture(autouse=True)
def plain(monkeypatch):
    for k in ("CLAUDE_CODE_ENTRYPOINT", "CLAUDE_PROJECT_DIR", "CLAUDE_SESSION_HELPER"):
        monkeypatch.delenv(k, raising=False)


DAY = 86400
HOUR = 3600


def routed_back(gamma, beta) -> str:
    """gamma's line to beta, closed there: the close-back's id, in alpha's box, its file gamma's."""
    back, why = lines.close(state(), str(beta.resolve()), send(gamma, beta), "done")
    assert why is None
    return back


def verb(capsys, *argv):
    capsys.readouterr()
    try:
        rc = cli.main(["line", *argv])
    except SystemExit as e:
        rc = e.code
    got = capsys.readouterr()
    return rc, got.out, got.err


# Acceptance 5, A5: review 2's F1 and notes 1 and 2.

@pytest.mark.parametrize("config", [False, True])
def test_a5_a_folder_that_cannot_be_searched_is_a_fault(three, tmp_path, monkeypatch, capsys,
                                                        config):
    alpha, beta, gamma = three
    d = map_file().parent
    if config:
        d = tmp_path / "ccd" / "agentik"
        d.mkdir(parents=True)
        shutil.move(str(map_file()), str(d / "answers.yaml"))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "ccd"))
    assert len(answers.read(os.environ)[0]) == 1
    os.chmod(d, 0)
    try:
        whom, fault = answers.read(os.environ)
        assert whom == {} and "Permission denied" in fault and str(d) in fault
        row = doctor._check_answers(os.environ)
        assert row.ok is False and "Permission denied" in row.detail
        send(beta, gamma)
        assert "Permission denied" in capsys.readouterr().err
    finally:
        os.chmod(d, 0o755)


def test_a5_a_loop_at_the_folder_is_a_fault_and_a_missing_file_is_none(three):
    d = map_file().parent
    map_file().unlink()
    assert answers.read(os.environ) == ({}, None) and doctor._check_answers(os.environ) is None
    shutil.rmtree(d)
    d.write_text("a file where the folder would be")
    assert answers.read(os.environ) == ({}, None) and doctor._check_answers(os.environ) is None
    d.unlink()
    os.symlink(d, d)
    assert "unreadable" in answers.read(os.environ)[1]
    assert doctor._check_answers(os.environ).ok is False


def _break(how):
    f = map_file()
    if how == "tab":
        f.write_text("answer:\n\tcheckout: x\n")
    elif how == "mode0":
        os.chmod(f, 0)
    elif how == "fifo":
        f.unlink()
        os.mkfifo(f)
    elif how == "folder":
        os.chmod(f.parent, 0)


@pytest.mark.parametrize("how", ["tab", "mode0", "fifo", "folder"])
def test_a5_a_fault_at_the_take_makes_a_routed_close_back_wait(three, how):
    alpha, beta, gamma = three
    back = routed_back(gamma, beta)
    text = map_file().read_text()
    _break(how)
    try:
        with alarm(10):
            for event in ("SessionStart", "UserPromptSubmit", "PostToolUse"):
                assert back not in ctx(call(event, alpha))
        assert files(alpha)[back][0] == "" and files(beta).keys() == {files(alpha)[back][1]["closes"]}
        assert [(it["id"], it["state"]) for it in lines.listing(state(), str(alpha.resolve()))["to"]] \
            == [(back, "waiting")]
    finally:
        os.chmod(map_file().parent, 0o755)
    os.chmod(map_file(), 0o600)
    map_file().unlink()
    map_file().write_text(text)
    assert back in ctx(call("UserPromptSubmit", alpha))


def test_a5_a_fault_widens_nothing(three):
    alpha, beta, gamma = three
    forge(alpha, beta, closes="aaaaaaaaaaaa", file="/nowhere/x.md",
          **{"for": str(gamma.resolve())})
    _break("tab")
    assert "0123456789ab" not in ctx(call("UserPromptSubmit", alpha))
    forge(alpha, beta, name="0123456789ac", file="/nowhere/x.md")        # no routed close-back
    call("UserPromptSubmit", alpha)
    assert files(alpha)["0123456789ac"][0] == "aside"


@pytest.mark.parametrize("how", ["tab", "folder", "dropped", "gone"])
def test_a5_a_printed_pointer_is_never_set_aside_for_the_map(three, how, capsys, monkeypatch):
    alpha, beta, gamma = three
    back = routed_back(gamma, beta)
    assert back in ctx(call("UserPromptSubmit", alpha))
    if how == "dropped":
        write_map({"answer": (alpha, [beta / "other"])})
    elif how == "gone":
        map_file().unlink()
    else:
        _break(how)
    try:
        assert files(alpha)[back][0] == "taken"
        call("SessionStart", alpha)
        assert files(alpha)[back][0] in ("taken", "again")
        assert len(files(beta)) == 1                                     # no report to the closer
        monkeypatch.chdir(alpha)
        rc, out, _ = verb(capsys, "list")
        assert rc == 0 and f"{back}  printed" in out and "set aside" not in out
        rc, out, _ = verb(capsys, "close", back, "--as", "done")
        assert rc == 0 and files(alpha)[back][0] == "closed"
        rc, out, _ = verb(capsys, "list", "--closed")    # ux10 R2: a closed line is hidden
        assert f"{back}  closed as done" in out
    finally:
        os.chmod(map_file().parent, 0o755)


# Acceptance 1, A1: the record of a session that can take.

NEW = {"session_id": SID}


@pytest.fixture
def mine(monkeypatch):
    """This test's own process stands for the session's `claude`."""
    from claude_session import harness
    monkeypatch.setattr(harness, "claude_process", lambda *a, **k: os.getpid())


def rec_file(co, sid=SID):
    return lines.box(state(), str(co.resolve())) / "sessions" / f"{sid}.json"


def started(pid=None):
    from claude_session import chain
    return chain.proc_started(os.getpid() if pid is None else pid)


def made_up(co, sid, last, pid=None, start=None, **more):
    """A made-up record of a session at `co` whose last hook is `last`."""
    f = rec_file(co, sid)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"session": sid, "pid": os.getpid() if pid is None else pid,
                             "started": started() if start is None else start, "at": last,
                             **more}))
    return f


def dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def test_a1_written_at_session_start_and_gone_at_session_end(two, mine):
    alpha, beta = two
    hooks.session_start(start_payload(alpha))
    d = json.loads(rec_file(alpha).read_text())
    assert d["session"] == SID and d["pid"] == os.getpid() and d["started"] == started()
    assert rec_file(alpha).stat().st_mode & 0o777 == 0o600
    hooks.session_end({"session_id": "another", "cwd": str(alpha)})
    hooks.session_end({"session_id": SID, "cwd": str(alpha), "agent_id": "a1"})
    assert rec_file(alpha).exists()
    hooks.session_end({"session_id": SID, "cwd": str(alpha)})
    assert list(rec_file(alpha).parent.iterdir()) == []


def test_a1_the_process_is_the_nearest_claude_ancestor():
    from claude_session import harness
    tree = {50: (40, "/bin/sh -c x"), 40: (30, "/a/b/claude --model m"), 30: (1, "claude")}
    assert harness.claude_process(tree.get, 50) == 40
    assert harness.claude_process({50: (1, "/bin/zsh")}.get, 50) is None


def test_a1_no_record_of_a_session_that_is_no_taker(three, mine, tmp_path, monkeypatch):
    alpha, beta, gamma = three
    wt = worktree(tmp_path, alpha, "row")
    for co, env, extra in ((wt, {}, {}), (alpha, {}, {"agent_id": "a1"}),   # lr6: gamma takes
                           (alpha, {"CLAUDE_SESSION_HELPER": "1"}, {}),
                           (alpha, {"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}, {})):
        with monkeypatch.context() as mp:
            mp.setenv("CLAUDE_PROJECT_DIR", str(co))
            for k, v in env.items():
                mp.setenv(k, v)
            hooks.session_start(start_payload(co, **extra))
        assert list((state() / "lines").rglob("sessions/*")) == []


def test_a1_no_record_where_the_process_is_not_found(two, monkeypatch):
    from claude_session import harness
    monkeypatch.setattr(harness, "claude_process", lambda *a, **k: None)
    hooks.session_start(start_payload(two[0]))
    assert not rec_file(two[0]).exists()


def test_a1_a_session_mapped_since_keeps_its_record(three, mine):          # lr6 R2: it takes
    alpha, beta, gamma = three
    rest = map_file().read_text()
    map_file().unlink()
    os.environ["CLAUDE_PROJECT_DIR"] = str(gamma)           # the fixture's monkeypatch undoes it
    hooks.session_start(start_payload(gamma))
    assert rec_file(gamma).exists()
    map_file().write_text(rest)
    hooks.session_start(start_payload(gamma, source="compact"))
    assert rec_file(gamma).exists()


@pytest.mark.parametrize("how", ["absent", "reused"])
def test_a1_a_gone_process_s_record_is_removed_by_send_and_by_a_start(two, mine, capsys, how):
    alpha, beta = two
    gone = {"pid": dead_pid()} if how == "absent" else {"start": started() - 5000}
    f = made_up(alpha, "s-gone", time.time(), **gone)
    rc, out, err = verb(capsys, "send", str(alpha), "--text", "a word")
    assert rc == 0 and "no session" in err and not f.exists()
    f = made_up(alpha, "s-gone", time.time(), **gone)
    hooks.session_start(start_payload(alpha))
    assert not f.exists() and rec_file(alpha).exists()


def test_a1_a_start_time_ps_cannot_say_is_no_gone_process(two, monkeypatch, capsys):
    from claude_session import chain
    f = made_up(two[0], "s-1", time.time())
    monkeypatch.setattr(chain, "proc_started", lambda pid: None)
    rc, out, err = verb(capsys, "send", str(two[0]), "--text", "a word")
    assert "live" in err and f.exists()


@pytest.mark.parametrize("how", ["fifo", "folder", "link", "loop", "empty", "list", "mode0",
                                 "big", "deep", "nan", "hugepid", "other", "str"])
def test_a1_a_broken_record_is_gone_and_blocks_no_hook(two, mine, capsys, tmp_path, how):
    alpha, beta = two
    good = {"session": SID, "pid": os.getpid(), "started": started(), "at": time.time()}
    f = rec_file(alpha)
    f.parent.mkdir(parents=True)

    def lay(f=f):
        if how == "fifo":
            os.mkfifo(f)
        elif how == "folder":
            f.mkdir()
        elif how == "link":
            (tmp_path / "r.json").write_text(json.dumps(good))
            os.symlink(tmp_path / "r.json", f)
        elif how == "loop":
            os.symlink(f, f)
        else:
            f.write_text({"empty": "", "list": "[1]", "big": json.dumps(good) + " " * 70000,
                          "deep": "[" * 60000,
                          "nan": json.dumps(dict(good, started=float("nan"), at=float("inf"))),
                          "hugepid": json.dumps(dict(good, pid=2 ** 80)),
                          "other": json.dumps(dict(good, session="another")),
                          "str": json.dumps(dict(good, pid="1")),
                          "mode0": json.dumps(good)}[how])
            if how == "mode0":
                os.chmod(f, 0)
    lay()
    with alarm(20):
        rc, out, err = verb(capsys, "send", str(alpha), "--text", "a word")
        assert rc == 0 and "no session" in err
        if not f.exists() and not f.is_symlink():
            lay()
        assert "agentik-session: profile" in ctx(call("SessionStart", alpha))
        for event in ("UserPromptSubmit", "PostToolUse"):
            call(event, alpha)
        hooks.session_end({"session_id": SID, "cwd": str(alpha)})
    assert not f.is_file()


def test_a1_a_linked_or_missing_folder_blocks_nothing(two, mine, capsys, tmp_path):
    alpha, beta = two
    d = rec_file(alpha).parent
    d.parent.mkdir(parents=True)
    (tmp_path / "far").mkdir()
    (tmp_path / "far" / "s-1.json").write_text("{}")
    os.symlink(tmp_path / "far", d)
    assert "no session" in verb(capsys, "send", str(alpha), "--text", "a word")[2]
    call("SessionStart", alpha)
    hooks.session_end({"session_id": SID, "cwd": str(alpha)})
    assert [p.name for p in (tmp_path / "far").iterdir()] == ["s-1.json"]


# Acceptance 2, A2: `send` says how the addressee stands.

def test_a2_the_state_is_a_pure_function_of_the_record():
    from claude_session import standing
    now = 1000000.0
    assert standing.state(None, now) == "no session"
    assert standing.state({"last": now - 599}, now) == "live"
    assert standing.state({"last": now - 601}, now) == "idle 10m, nothing will wake it"
    assert standing.state({"last": now - 21 * HOUR}, now) == "idle 21h, nothing will wake it"


def one_line(err):
    assert err.endswith("\n") and len(err.splitlines()) == 1
    return err.rstrip("\n")


def test_a2_send_file_and_text_say_each_state_and_stdout_is_the_id_alone(two, capsys, monkeypatch):
    alpha, beta = two
    f = beta / "x.md"
    f.write_text("a word\n")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(beta))
    now = time.time()
    for last, want in ((None, "no session"), (now - 30, ": live"),
                       (now - 3 * HOUR, "idle 3h, nothing will wake it")):
        if last is not None:
            made_up(alpha, "s-1", last)
        for how in (("--file", str(f)), ("--text", "a word")):
            rc, out, err = verb(capsys, "send", str(alpha), *how)
            assert rc == 0 and lines.ID.match(out[:-1]) and out == out[:12] + "\n"
            line = one_line(err)
            assert line.startswith(f"line send: box of {alpha.resolve()}: ") and want in line
            assert "wake armed" not in line and "by the map" not in line


def test_a2_the_newest_of_two_with_the_count(two, capsys):
    alpha, beta = two
    now = time.time()
    made_up(alpha, "s-1", now - 5 * HOUR)
    made_up(alpha, "s-2", now - 3 * HOUR)
    made_up(alpha, "s-3", now, pid=dead_pid())
    line = one_line(verb(capsys, "send", str(alpha), "--text", "a word")[2])
    assert line.endswith("idle 3h, nothing will wake it (the newest of 2 sessions)")
    hook = state() / "sessions" / "s-1" / "activity.json"       # the hooks' own stamp wins
    hook.parent.mkdir(parents=True)
    hook.write_text(json.dumps({"event": "PreToolUse", "tool": "Bash", "at": now - 5}))
    assert "live (the newest of 2" in verb(capsys, "send", str(alpha), "--text", "a word")[2]
    hook.write_text(json.dumps({"at": now + 10 * DAY}))         # a stamp far ahead is no stamp
    assert "idle 3h" in verb(capsys, "send", str(alpha), "--text", "a word")[2]
    hook.unlink()
    (hook.parent / "turn-ended.json").write_text(json.dumps({"at": now - HOUR * 2}))
    assert "idle 2h" in verb(capsys, "send", str(alpha), "--text", "a word")[2]


def test_a2_the_answerers_rule_is_said_where_the_map_routed(three, capsys):
    alpha, beta, gamma = three
    made_up(alpha, "s-1", time.time())
    made_up(gamma, "s-2", time.time() - DAY, pid=dead_pid())    # lr6 R1: a live one keeps it
    line = one_line(verb(capsys, "send", str(gamma), "--text", "a word")[2])
    assert line == (f"line send: box of {alpha.resolve()}, which answers for {gamma.resolve()} "
                    "by the map: live")


def test_a2_the_senders_own_session_is_no_reader(two, capsys, monkeypatch):
    alpha, beta = two
    made_up(alpha, SID, time.time())
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    assert "no session" in verb(capsys, "send", str(alpha), "--text", "a word")[2]
    made_up(alpha, "s-2", time.time() - DAY)
    assert verb(capsys, "send", str(alpha), "--text", "a word")[2].endswith(
        "idle 24h, nothing will wake it\n")


def test_a2_a_fault_of_the_state_loses_no_id(two, capsys, monkeypatch):
    from claude_session import standing

    def broke(*a, **k):
        raise RuntimeError("no")
    monkeypatch.setattr(standing, "live", broke)
    rc, out, err = verb(capsys, "send", str(two[0]), "--text", "a word")
    assert rc == 0 and lines.ID.match(out[:-1]) and "Traceback" not in err


def test_a2_a_refused_send_says_no_state(two, capsys):
    rc, out, err = verb(capsys, "send", str(two[0]), "--text", "")
    assert rc == 2 and out == "" and "box of" not in err


# Acceptance 3, A3: `opened`, the ages, and a set-aside pointer's show.

OTHER = "another-session"


def marks(co):
    b = lines.box(state(), str(co.resolve()))
    return sorted(p.name for p in b.iterdir() if p.name.endswith(".opened"))


def shown(capsys, lid):
    rc, out, _ = verb(capsys, "show", lid)
    assert rc == 0
    return json.loads(out)


def listed(co, lid, part="to"):
    return next(i for i in lines.listing(state(), str(co.resolve()))[part] if i["id"] == lid)


def test_a3_show_from_the_addressee_marks_opened_once(two, capsys, monkeypatch):
    alpha, beta = two
    lid = lines.send(state(), str(alpha), str(_note(beta)), str(beta), by=OTHER)
    p = lines.box(state(), str(alpha.resolve())) / f"{lid}.json"
    was = (p.read_bytes(), p.stat().st_ino, p.stat().st_mtime_ns)
    assert listed(alpha, lid)["state"] == "waiting" and marks(alpha) == []
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    d = shown(capsys, lid)
    assert d["state"] == "opened" and d["age"] == "0s" and d["pointer"]["file"] == str(
        _note(beta).resolve()) and "by" not in d["pointer"]
    assert marks(alpha) == [f"{lid}.opened"]
    mark = lines.box(state(), str(alpha.resolve())) / f"{lid}.opened"
    old = mark.stat().st_mtime_ns
    assert shown(capsys, lid)["state"] == "opened" and mark.stat().st_mtime_ns == old
    assert (p.read_bytes(), p.stat().st_ino, p.stat().st_mtime_ns) == was
    assert listed(alpha, lid)["state"] == listed(beta, lid, "sent")["state"] == "opened"
    assert lid in ctx(call("UserPromptSubmit", alpha))          # printed as before, and
    assert files(alpha)[lid][0] == "taken"
    assert listed(alpha, lid)["state"] == "opened"              # opened still, where it moved
    lines.close(state(), str(alpha.resolve()), lid, "done")
    assert listed(alpha, lid)["state"] == "closed as done" and "age" not in listed(alpha, lid)
    assert shown(capsys, lid)["state"] == "closed as done"


def _note(co):
    f = co / "note.md"
    f.write_text("a word\n")
    return f


def test_a3_the_senders_session_and_another_checkout_mark_nothing(two, capsys, monkeypatch,
                                                                  tmp_path):
    alpha, beta = two
    lid = lines.send(state(), str(alpha), str(_note(beta)), str(beta), by=SID)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    assert shown(capsys, lid)["state"] == "waiting" and marks(alpha) == []
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", OTHER)
    for co in (beta, worktree(tmp_path, alpha, "row"), tmp_path):
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(co))
        assert shown(capsys, lid)["state"] == "waiting" and marks(alpha) == []
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(alpha))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")                # a shell there is a process
    assert shown(capsys, lid)["state"] == "opened" and marks(alpha) == [f"{lid}.opened"]


def test_a3_a_closed_line_is_not_marked(two, capsys):
    alpha, beta = two
    lid = send(beta, alpha)
    lines.close(state(), str(alpha.resolve()), lid, "waits")
    assert shown(capsys, lid)["state"] == "closed as waits" and marks(alpha) == []


def test_a3_list_gives_each_open_one_its_age(two, capsys, monkeypatch):
    alpha, beta = two
    now = time.time()
    (alpha / "x.md").write_text("x\n")
    lids = [lines.send(state(), str(alpha), str(_note(beta)), str(beta), now=now - h * HOUR)
            for h in (5, 4, 3)]
    b = lines.box(state(), str(alpha.resolve()))
    for i, lid in enumerate(lids):                  # the take goes by the file's time
        os.utime(b / f"{lid}.json", (1000 + i, 1000 + i))
    assert lids[0] in ctx(call("UserPromptSubmit", alpha))
    shown(capsys, lids[1])
    rc, out, _ = verb(capsys, "list")
    for lid, want in zip(lids, ("taken 5h", "opened 4h", "waiting 3h")):
        assert f"  {lid}  {want}  from beta: a word\n" in out
    rc, out, _ = verb(capsys, "list", "--json")
    assert {i["id"]: (i["state"], i["age"]) for i in json.loads(out)["to"]} == dict(zip(
        lids, (("taken", "5h"), ("opened", "4h"), ("waiting", "3h"))))


@pytest.mark.parametrize("how,why", [
    ("outside", "its file is outside"), ("elsewhere", "another checkout's"),
    ("gone", "its sender is gone"), ("fields", "no pointer"), ("text", "no pointer"),
    ("big", "too long to print")])
def test_a3_show_of_a_set_aside_pointer_prints_no_field(two, capsys, how, why):
    alpha, beta = two
    secret = "words nobody vouched for"
    p = forge(alpha, beta, head=secret, **{
        "outside": {"file": "/nowhere/secret.md"}, "elsewhere": {"to": str(beta.resolve())},
        "gone": {"from": "/nowhere/beta", "file": "/nowhere/beta/x"}, "fields": {"sent": "x"},
        "text": {}, "big": {"note": "y" * 5000}}[how])
    if how == "text":
        p.write_text(secret)
    waiting = shown(capsys, "0123456789ab")                     # before a take, as `list` says it
    assert waiting == {"id": "0123456789ab", "why": why, "state":
                       "waiting" if how in ("elsewhere", "gone") else "set aside"}
    call("UserPromptSubmit", alpha)
    assert files_at(alpha, "0123456789ab") == "aside"
    d = shown(capsys, "0123456789ab")
    assert d == {"id": "0123456789ab", "state": "set aside", "why": why}
    assert marks(alpha) == []


def files_at(co, lid):
    b = lines.box(state(), str(co.resolve()))
    return next(p.parent.name for p in b.rglob(f"{lid}.json"))


def test_a3_a_set_aside_file_hides_no_good_line_of_its_id(two, capsys):
    alpha, beta = two
    lid = send(beta, alpha)
    for co in (alpha, beta):
        d = lines.box(state(), str(co.resolve())) / "aside"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{lid}.json").write_text("{")
    assert shown(capsys, lid)["pointer"]["id"] == lid


def test_a3_the_prune_takes_a_marker_with_its_pointer(two, capsys):
    alpha, beta = two
    now = time.time()
    done, kept = (lines.send(state(), str(alpha), str(_note(beta)), str(beta)) for _ in "ab")
    word = lines.send_text(state(), str(alpha), "a plain word")
    for lid in (done, kept, word):
        shown(capsys, lid)
    for _ in range(3):
        call("UserPromptSubmit", alpha)
    lines.close(state(), str(alpha.resolve()), done, "done")
    assert len(marks(alpha)) == 3
    lines.prune(state(), now + DAY)
    assert len(marks(alpha)) == 3
    lines.prune(state(), now + 15 * DAY)
    assert files(alpha).keys() == {kept} and marks(alpha) == [f"{kept}.opened"]


# Acceptance 4, A4: a sitting is told what is open in its box.

COUNT = "lines: {} requests open here, the oldest {}: agentik session line list"


def request(co, frm, age, folder="", name=None, **fields):
    """A request in `co`'s box, sent `age` seconds ago, in `folder`."""
    request.n = getattr(request, "n", 0) + 1
    p = forge(co, frm, name=name or f"{request.n:012x}", sent=time.time() - age, **fields)
    if folder:
        (p.parent / folder).mkdir(exist_ok=True)
        os.rename(p, p.parent / folder / p.name)
    return p.stem


@pytest.mark.parametrize("event", ["SessionStart", "UserPromptSubmit", "PostToolUse"])
def test_a4_once_a_session_in_the_first_hook_no_line_takes(two, event):
    alpha, beta = two
    lid = send(beta, alpha)
    request(alpha, beta, 5 * HOUR, "again")
    request(alpha, beta, HOUR, "again", by=SID)
    first = ctx(call("UserPromptSubmit", alpha))
    assert lid in first and "requests open here" not in first   # the share is a line's
    want = COUNT.format(2, "5h")
    if event == "SessionStart":                         # its second print takes the share
        os.rename(*(lines.box(state(), str(alpha.resolve())) / f / f"{lid}.json"
                    for f in ("taken", "again")))
    got = ctx(call(event, alpha)).splitlines()
    assert got.count(want) == 1
    for e in ("SessionStart", "UserPromptSubmit", "PostToolUse"):
        assert "requests open here" not in ctx(call(e, alpha))
    assert COUNT.format(3, "5h") in ctx(call("UserPromptSubmit", alpha, session_id=OTHER))


def test_a4_requests_alone_are_counted_in_any_folder(two):
    alpha, beta = two
    b, now = lines.box(state(), str(alpha.resolve())), time.time()
    request(alpha, beta, 3 * HOUR, "taken")
    request(alpha, beta, 2 * HOUR, "again")
    request(alpha, beta, DAY, "again", closes="aaaaaaaaaaaa")           # a close-back
    request(alpha, beta, DAY, "closed", closed={"as": "done", "note": None, "at": now})
    request(alpha, beta, DAY, "aside")
    request(alpha, beta, DAY, "again", by=SID)                          # this session's own
    request(alpha, beta, DAY, "again", to=str(beta.resolve()))          # another checkout's
    text = lines.send_text(state(), str(alpha), "a plain word")
    os.rename(b / f"{text}.json", b / "again" / f"{text}.json")
    (b / "again" / "bbbbbbbbbbbb.json").write_text("[1]")
    (b / "aside" / "cccccccccccc.json").write_text("{")
    assert ctx(call("UserPromptSubmit", alpha)) == (
        "lines: 2 requests open here, the oldest 3h, 2 set aside: agentik session line list")


def test_a4_a_waiting_one_counts_where_no_line_could_be_taken(two):
    alpha, beta = two
    request(alpha, beta, 49 * HOUR, by=OTHER)
    got = lines.open_here(state(), str(alpha.resolve()), SID)
    assert (got["open"], got["aside"]) == (1, 0) and 49 * HOUR <= got["oldest"] < 50 * HOUR
    assert lines.open_here(state(), str(alpha.resolve()), OTHER)["open"] == 0


def test_a4_nothing_at_a_count_of_nothing_and_set_aside_alone_is_said(two):
    alpha, beta = two
    assert ctx(call("UserPromptSubmit", alpha)) == ""
    request(alpha, beta, HOUR * 3, "taken")                     # the once is spent
    assert "requests" not in ctx(call("UserPromptSubmit", alpha))
    assert lines.count_line({"open": 0, "oldest": None, "aside": 0}) is None
    assert lines.count_line({"open": 0, "oldest": None, "aside": 2}) == (
        "lines: 0 requests open here, 2 set aside: agentik session line list")


@pytest.mark.parametrize("event", ["SessionStart", "UserPromptSubmit", "PostToolUse"])
def test_a4_within_the_hooks_bytes_beside_two_gate_lines(two, event):
    alpha, beta = two
    for _ in range(3):
        request(alpha, beta, 400 * DAY, "again")
    request(alpha, beta, DAY, "aside")
    for r in results(3, repo="/r/" + "x" * 40, log="/s/" + "y" * 60):
        gate.inbox_write(state(), SID, r)
    out = call(event, alpha)
    text = ctx(out)
    assert ("lines: 3 requests open here, the oldest 400d, 1 set aside: "
            "agentik session line list") in text.splitlines()
    if event != "SessionStart":
        assert text.count("gate ") >= 1 and "more" in text      # a result's line and the rest's
        assert len(json.dumps(out)) <= hooks.MAX_OUT


def test_a4_no_room_then_said(two, monkeypatch):
    alpha, beta = two
    request(alpha, beta, HOUR * 3, "taken")
    with monkeypatch.context() as mp:
        mp.setattr(hooks, "LINE_SHARE", hooks.MAX_OUT)
        assert "requests" not in ctx(call("PostToolUse", alpha))
    assert COUNT.format(1, "3h") in ctx(call("PostToolUse", alpha))


def test_a4_a_session_that_is_no_taker_is_told_nothing(three, monkeypatch):
    alpha, beta, gamma = three
    request(gamma, beta, HOUR * 3, "taken")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(gamma))               # lr6 R2: a mapped repo's
    assert COUNT.format(1, "3h") in ctx(call("UserPromptSubmit", gamma, session_id="s-gamma"))
    request(alpha, beta, HOUR * 3, "taken")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(alpha))
    assert "requests" not in ctx(call("UserPromptSubmit", alpha, agent_id="a1"))
    assert COUNT.format(1, "3h") in ctx(call("UserPromptSubmit", alpha))


def test_a4_a_folder_that_cannot_be_written_never_repeats_it(two):
    alpha, beta = two
    request(alpha, beta, HOUR * 3, "taken")
    sdir = state() / "sessions"
    sdir.mkdir(parents=True, exist_ok=True)
    (sdir / SID).write_text("a file where the folder would be")
    for _ in range(2):
        assert "requests" not in ctx(call("UserPromptSubmit", alpha))


def test_a4_status_prints_the_same_count(two, capsys, monkeypatch):
    alpha, beta = two
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    sdir = resolver.session_dir(state(), SID)
    sdir.mkdir(parents=True)
    (sdir / "meter.json").write_text(json.dumps({
        "session_id": SID, "turns": 3, "context": 9000, "pct_context": 4.5, "pct_turns": 2.0,
        "ceilings": {"context": 200000, "turns": 150}, "at": time.time()}))

    def status():
        capsys.readouterr()
        assert cli.main(["status"]) == 0
        return [x for x in capsys.readouterr().out.splitlines() if x.startswith("lines: ")]
    assert status() == []
    request(alpha, beta, 5 * HOUR, "taken")
    request(alpha, beta, DAY, "again", by=SID)
    assert status() == [COUNT.format(1, "5h")] == status()
    assert COUNT.format(1, "5h") in ctx(call("UserPromptSubmit", alpha))


# Review 1 of the row: F1 to F5, notes 5 and 6.

HUGE = 10 ** 400


@pytest.mark.parametrize("key", ["started", "at"])
@pytest.mark.parametrize("value", [HUGE, -HUGE, -1e308], ids=["huge", "neghuge", "neg"])
def test_r1_f1_a_number_past_a_floats_range_is_no_record(two, mine, capsys, key, value):
    alpha, beta = two
    f = made_up(alpha, "s-bad", time.time())
    f.write_text(json.dumps(dict(json.loads(f.read_text()), **{key: value})))
    assert "no session" in one_line(verb(capsys, "send", str(alpha), "--text", "a word")[2])
    assert not f.exists()
    f.write_text(json.dumps({"session": "s-bad", "pid": os.getpid(), "started": started(),
                             "at": time.time(), key: value}))
    call("SessionStart", alpha)
    assert [p.name for p in f.parent.iterdir()] == [f"{SID}.json"]
    assert ": live" in one_line(verb(capsys, "send", str(alpha), "--text", "a word")[2])


@pytest.mark.parametrize("name", ["activity.json", "turn-ended.json"])
@pytest.mark.parametrize("sign,zeros", [("", 400), ("-", 400), ("", 5000)])
def test_r1_f1_a_stamp_past_a_floats_range_is_no_stamp(two, capsys, name, sign, zeros):
    alpha, beta = two
    made_up(alpha, "s-1", time.time() - 3 * HOUR)
    f = state() / "sessions" / "s-1" / name
    f.parent.mkdir(parents=True)
    f.write_text('{"at": %s1%s}' % (sign, "0" * zeros))
    assert "idle 3h" in one_line(verb(capsys, "send", str(alpha), "--text", "a word")[2])


SENTS = {"huge": HUGE, "neghuge": -HUGE, "neg": -1e308, "minus": -1, "ahead": 1e308,
         "nan": float("nan"), "inf": float("inf"), "neginf": float("-inf"), "true": True,
         "str": "x", "none": None}
MADE = {"session_id": SID, "turns": 3, "context": 9000, "pct_context": 4.5, "pct_turns": 2.0,
        "ceilings": {"context": 200000, "turns": 150}}


@pytest.mark.parametrize("folder", ["", "taken", "again", "closed", "aside"])
@pytest.mark.parametrize("how", sorted(SENTS))
def test_r1_f2_no_reader_raises_on_any_sent_and_the_files_time_stands(
        two, capsys, monkeypatch, how, folder):
    alpha, beta = two
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", OTHER)
    sdir = resolver.session_dir(state(), OTHER)
    sdir.mkdir(parents=True)
    (sdir / "meter.json").write_text(json.dumps(dict(MADE, session_id=OTHER, at=time.time())))
    closed = {"closed": {"as": "done", "note": None, "at": 1.0}} if folder == "closed" else {}
    p = forge(alpha, beta, sent=SENTS[how], **closed)
    when = time.time() - 5 * HOUR
    os.utime(p, (when, when))
    if folder:
        (p.parent / folder).mkdir()
        os.rename(p, p.parent / folder / p.name)
    number = how not in ("true", "str", "none")
    for part in (("list", "--closed"), ("list", "--json"), ("show", "0123456789ab")):
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(beta if part[0] == "show" else alpha))
        rc, out, err = verb(capsys, *part)
        assert rc == 0 and "0123456789ab" in out
        if number and folder in ("", "taken", "again"):
            assert "5h" in out
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(alpha))
    capsys.readouterr()
    assert cli.main(["status"]) == 0
    want = COUNT.format(1, "5h") if number and folder in ("", "taken", "again") else None
    out = capsys.readouterr().out.splitlines()
    assert want is None or want in out
    said = ctx(call("PostToolUse", alpha)) + ctx(call("PostToolUse", alpha))
    assert want is None or want in said
    lines.prune(state(), time.time())


def test_r1_f2_a_sent_within_0_and_now_is_used_and_no_other(tmp_path):
    p = tmp_path / "x.json"
    p.write_text("{}")
    os.utime(p, (5000, 5000))
    for sent, want in ((0, 0), (1.5, 1.5), (9000, 9000), (9000.5, 5000), (-0.5, 5000),
                       *((v, 5000) for v in SENTS.values())):
        assert lines._sent_at(p, {"sent": sent}, 9000) == want


@pytest.mark.parametrize("event", ["UserPromptSubmit", "PostToolUse"])
def test_r1_f2_the_count_line_is_within_its_share_beside_three_gate_results(two, event):
    alpha, beta = two
    forge(alpha, beta, sent=-1e308)
    assert "0123456789ab" in ctx(call("UserPromptSubmit", alpha))
    for r in results(3, repo="/r/" + "x" * 40, log="/s/" + "y" * 60):
        gate.inbox_write(state(), SID, r)
    out = call(event, alpha)
    assert "lines: 1 requests open here" in ctx(out) and len(json.dumps(out)) <= hooks.MAX_OUT
    assert len(lines.count_line({"open": HUGE, "oldest": 1e308, "aside": HUGE})) <= lines.SHARE - 4


def _moved(beta):
    from claude_session import records
    shutil.move(str(beta), f"{beta}-moved")
    records.reset()


def _unset(beta):
    from claude_session import records
    git(beta, "config", "--unset", KEY)
    records.reset()


@pytest.mark.parametrize("become", [_moved, _unset])
@pytest.mark.parametrize("folder", ["taken", "again", "closed"])
def test_r1_f3_a_printed_one_is_shown_whole_whatever_its_senders_checkout_becomes(
        pair, capsys, become, folder):
    alpha, beta, rec = pair
    lid = lines.send(state(), str(alpha), str(intake(rec)), str(beta), by=OTHER)
    ptr = files(alpha)[lid][1]
    for _ in range(2 if folder == "again" else 1):
        assert lid in ctx(call("SessionStart", alpha))
    if folder == "closed":
        lines.close(state(), str(alpha), lid, "done")
        ptr = files(alpha)[lid][1]
    assert files(alpha)[lid][0] == folder
    become(beta)
    d = shown(capsys, lid)                                      # run at the addressee
    ptr.pop("by")
    assert d["pointer"] == ptr and "why" not in d
    assert d["state"] == ("closed as done" if folder == "closed" else "opened")
    assert marks(alpha) == ([] if folder == "closed" else [f"{lid}.opened"])


def test_r1_f3_a_printed_one_reads_its_folders_state_away_from_the_addressee(
        pair, capsys, monkeypatch, tmp_path):
    alpha, beta, rec = pair
    lid = lines.send(state(), str(alpha), str(intake(rec)), str(beta))
    call("UserPromptSubmit", alpha)
    _moved(beta)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    d = shown(capsys, lid)
    assert d["state"] == "taken" and d["age"] == "0s" and d["pointer"]["id"] == lid


@pytest.mark.parametrize("become,why", [(_moved, "its sender is gone"),
                                        (_unset, "its file is outside")])
def test_r1_f3_one_not_yet_printed_that_a_take_would_set_aside_prints_no_field(
        pair, capsys, become, why):
    alpha, beta, rec = pair
    lid = lines.send(state(), str(alpha), str(intake(rec)), str(beta))
    become(beta)
    d = shown(capsys, lid)
    assert set(d) == {"id", "state", "why"} and d["why"] == why and marks(alpha) == []
    call("UserPromptSubmit", alpha)
    assert files_at(alpha, lid) == "aside"
    assert shown(capsys, lid) == {"id": lid, "state": "set aside", "why": why}


def test_r1_f3_one_in_a_printed_folder_that_is_no_pointer_prints_no_field(two, capsys):
    alpha, beta = two
    p = forge(alpha, beta, id="another", head="words nobody vouched for")
    (p.parent / "taken").mkdir()
    os.rename(p, p.parent / "taken" / p.name)
    assert shown(capsys, "0123456789ab") == {"id": "0123456789ab", "state": "set aside",
                                             "why": "no pointer"}


@pytest.mark.parametrize("how", ["state", "fault"])
def test_r1_f4_with_stderr_closed_stdout_is_the_id_alone(three, how):
    alpha, beta, gamma = three
    if how == "fault":
        _break("tab")
    code = ("import sys; from claude_session import cli; "
            f"sys.exit(cli.main(['line', 'send', {str(alpha)!r}, '--text', 'a word']))")
    p = subprocess.run(["/bin/sh", "-c", 'exec "$0" -c "$1" 2>&-', sys.executable, code],
                       stdout=subprocess.PIPE, text=True, cwd=beta)
    assert p.returncode == 0 and lines.ID.match(p.stdout[:-1]) and len(p.stdout) == 13


@pytest.fixture
def others():
    ps = [subprocess.Popen(["/bin/sleep", "60"]) for _ in "ab"]
    yield ps
    for p in ps:
        p.kill()
        p.wait()


def test_r1_f5_an_end_leaves_the_record_of_another_live_process(two, others, capsys,
                                                                monkeypatch):
    from claude_session import harness
    alpha, beta = two
    a, b = others

    def at(p, fn, *args):
        monkeypatch.setattr(harness, "claude_process",
                            lambda *x, **k: None if p is None else p.pid)
        return fn(*args)
    end = {"session_id": SID, "cwd": str(alpha)}
    at(a, hooks.session_start, start_payload(alpha))
    at(b, hooks.session_start, start_payload(alpha, source="resume"))
    for p in (a, None):
        at(p, hooks.session_end, end)
        assert json.loads(rec_file(alpha).read_text())["pid"] == b.pid
        assert ": live" in verb(capsys, "send", str(alpha), "--text", "a word")[2]
    at(b, hooks.session_end, end)                               # its own
    assert not rec_file(alpha).exists()
    at(b, hooks.session_start, start_payload(alpha))
    b.kill()
    b.wait()
    at(a, hooks.session_end, end)                               # a gone process's
    assert not rec_file(alpha).exists()


def test_r1_n5_where_the_once_cannot_be_written_nothing_is_counted(two, monkeypatch):
    alpha, beta = two
    request(alpha, beta, HOUR * 3, "taken")
    sdir = state() / "sessions"
    sdir.mkdir(parents=True, exist_ok=True)
    (sdir / SID).write_text("a file where the folder would be")
    asked = []
    real = lines.open_here
    monkeypatch.setattr(lines, "open_here", lambda *a, **k: asked.append(a) or real(*a, **k))
    for _ in range(2):
        assert "requests" not in ctx(call("UserPromptSubmit", alpha))
    assert asked == []
    assert COUNT.format(1, "3h") in ctx(call("UserPromptSubmit", alpha, session_id=OTHER))
    assert len(asked) == 1


def test_r1_n6_the_once_is_looked_at_before_the_map_is_read(two, monkeypatch):
    alpha, beta = two
    request(alpha, beta, HOUR * 3, "taken")
    assert COUNT.format(1, "3h") in ctx(call("UserPromptSubmit", alpha))
    read = []
    real = lines.taker
    monkeypatch.setattr(lines, "taker", lambda *a: read.append(a) or real(*a))
    call("UserPromptSubmit", alpha)
    assert len(read) == 1                                       # the take's own


# Review 2, F1: a send that succeeded exits 0 whatever its stderr is.

LAUNCHER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "plugin", "bin", "agentik-session")
UNWRITABLE = {
    "a pipe whose reader has ended": "mkfifo f; exec 9<>f; exec 8>f; exec 9<&-; {} 2>&8",
    "a read-only descriptor": "{} 2</dev/null",
    "stderr alone to true": "{{ {} 2>&1 >&3 | true; exit ${{PIPESTATUS[0]}}; }} 3>&1",
    "closed": "{} 2>&-",
}


def launched(co, to, cwd, form, script):
    """(the process, the sender's pointers at `to`) of one send by the launcher under `script`."""
    (co / "intake.md").write_text("fix it\n")
    what = {"file": f"--file '{co / 'intake.md'}'", "text": "--text 'a word'"}[form]
    cmd = script.format(f"'{LAUNCHER}' line send '{to}' {what}")
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(co), AGENTIK_PYTHON=sys.executable)
    p = subprocess.run(["/bin/bash", "-c", cmd], env=env, cwd=cwd, stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", timeout=60)
    return p, sorted(f.stem for f in lines.box(state(), os.path.realpath(to)).glob("*.json"))


@pytest.mark.parametrize("form", ["file", "text"])
@pytest.mark.parametrize("how", sorted(UNWRITABLE))
def test_r2_f1_a_send_exits_0_where_stderr_cannot_be_written(two, tmp_path, how, form):
    alpha, beta = two
    p, ids = launched(beta, alpha, tmp_path, form, UNWRITABLE[how])
    assert len(ids) == 1
    assert (p.returncode, p.stdout, p.stderr) == (0, ids[0] + "\n", "")


@pytest.mark.parametrize("form", ["file", "text"])
@pytest.mark.parametrize("script", ["{}", "{} 2>said; rc=$?; cat said >&2; exit $rc"])
def test_r2_f1_a_good_stderr_gets_the_line_whole(two, tmp_path, script, form):
    alpha, beta = two
    alpha = alpha.rename(alpha.with_name("alph\u00e4"))          # more bytes than letters
    p, ids = launched(beta, alpha, tmp_path, form, script)
    assert (p.returncode, p.stdout) == (0, ids[0] + "\n") and len(ids) == 1
    assert p.stderr == (f"line send: box of {os.path.realpath(alpha)}: no session registered. "
                        "Only Claude sessions register today: a Codex session takes the "
                        "message at its next prompt, and one of another host has to read "
                        "agentik session line inbox\n")


def test_receipt_denied_then_retried(two, capsys, monkeypatch):
    alpha, beta = two
    lid = send(beta, alpha)
    box = lines.box(state(), str(alpha.resolve()))
    pointer, marker = box / f"{lid}.json", box / f"{lid}.opened"
    original = pointer.read_bytes(), pointer.stat().st_ino, pointer.stat().st_mtime_ns
    real_open = os.open

    def denied(path, flags, *args, **kwargs):
        if path == marker and flags & os.O_CREAT:
            raise PermissionError("denied")
        return real_open(path, flags, *args, **kwargs)

    with monkeypatch.context() as mp:
        mp.setattr(os, "open", denied)
        rc, out, err = verb(capsys, "show", lid)
        assert json.loads(out)["pointer"]["id"] == lid
        assert rc == 1 and "receipt" in err and f"agentik session line show {lid}" in err
        assert not marker.exists()
        assert listed(alpha, lid)["state"] == listed(beta, lid, "sent")["state"] == "waiting"
    assert shown(capsys, lid)["state"] == "opened"
    assert marker.stat().st_mode & 0o777 == 0o600 and marker.stat().st_size == 0
    assert listed(alpha, lid)["state"] == listed(beta, lid, "sent")["state"] == "opened"
    monkeypatch.setattr(os, "open", denied)
    assert shown(capsys, lid)["state"] == "opened"
    assert (pointer.read_bytes(), pointer.stat().st_ino, pointer.stat().st_mtime_ns) == original


def test_receipt_concurrent_creator(two, capsys, monkeypatch):
    alpha, beta = two
    lid = send(beta, alpha)
    marker = lines.box(state(), str(alpha.resolve())) / f"{lid}.opened"
    real_open = os.open

    def raced(path, flags, *args, **kwargs):
        if path == marker and flags & os.O_CREAT:
            os.close(real_open(path, flags, *args, **kwargs))
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", raced)
    assert shown(capsys, lid)["state"] == "opened"


@pytest.mark.parametrize("bad", ["directory", "symlink", "content"])
def test_receipt_invalid_existing_marker(two, capsys, bad):
    alpha, beta = two
    lid = send(beta, alpha)
    box = lines.box(state(), str(alpha.resolve()))
    marker = box / f"{lid}.opened"
    if bad == "directory":
        marker.mkdir()
    elif bad == "symlink":
        marker.symlink_to(box / "missing")
    else:
        marker.write_text("invalid")
    rc, out, err = verb(capsys, "show", lid)
    assert rc == 1 and json.loads(out)["state"] == "waiting" and "receipt" in err
    assert listed(alpha, lid)["state"] == listed(beta, lid, "sent")["state"] == "waiting"


def _codex_thread(alpha, tmp_path, monkeypatch):
    from test_codex_chain import _record
    monkeypatch.chdir(alpha)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    monkeypatch.setenv("CODEX_THREAD_ID", SID)
    _record({"env": os.environ, "crate": alpha}, 170000, tid=SID)


def test_codex_prompt_claims_after_tool(two, tmp_path, monkeypatch, capsys):
    from claude_session import codex_hooks
    alpha, beta = two
    _codex_thread(alpha, tmp_path, monkeypatch)
    lid = send(beta, alpha)
    job = gate.inbox_write(state(), SID, results(1)[0])

    def adapter(event, **fields):
        return codex_hooks.handle(event, {"session_id": SID, "hook_event_name": event,
                                          "cwd": str(alpha), **fields}, os.environ)

    assert not ctx(adapter("PostToolUse", tool_name="Bash", tool_input={"command": "ls"}))
    assert codex_hooks.observed(os.environ)["thread_id"] == SID
    assert job.exists() and listed(alpha, lid)["state"] == "waiting"
    first = ctx(adapter("UserPromptSubmit", prompt="go"))
    assert f"line show {lid}" in first and job.stem in first and "CHECKPOINT" in first
    assert not job.exists() and listed(alpha, lid)["state"] == "taken"
    second = ctx(adapter("UserPromptSubmit", prompt="again"))
    assert lid not in second and job.stem not in second and marks(alpha) == []
    assert shown(capsys, lid)["state"] == "opened"


def test_codex_status_counts_without_claims(two, tmp_path, monkeypatch, capsys):
    alpha, beta = two
    _codex_thread(alpha, tmp_path, monkeypatch)
    lid = send(beta, alpha)
    request(alpha, beta, HOUR, by=SID)
    capsys.readouterr()
    for _ in range(2):
        assert cli.main(["status", "--host", "codex"]) == 0
        out = capsys.readouterr().out
        assert "CHECKPOINT: 85%" in out and "lines: 1 requests open here" in out
    assert cli.main(["status", "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert "lines" not in doc and "requests open here" not in str(doc)
    assert marks(alpha) == [] and listed(alpha, lid)["state"] == "waiting"
    monkeypatch.chdir(tmp_path)
    assert cli.main(["status"]) == 0
    assert "requests open here" not in capsys.readouterr().out
    monkeypatch.setenv("CODEX_THREAD_ID", "missing-thread")
    assert cli.main(["status"]) == 1
    assert "unavailable" in capsys.readouterr().err
