"""Packet lr1-notice: a close-back and a text line are notices, a writer asks the take's
question, what is set aside is said to its sender, and a line's head says something.

Every case runs in the per-test temp HOME and state root (conftest) with temp checkouts under
`tmp_path`; none reads the live state or starts a `claude` process. The names are made up."""

import json
import os
import time
from pathlib import Path

import pytest

from claude_session import cli, gate, lines, records

from test_in3_line import call, checkout, ctx, forge, plain, said, send, state, two  # noqa: F401
from test_rr5c_lines import intake as rec_intake, pair  # noqa: F401

DAY = 86400


def pointer(lid: str) -> dict:
    return lines.show(state(), lid)["pointer"]


def box_files(co: Path) -> set:
    b = lines.box(state(), str(co.resolve()))
    return {p.stem for p in b.rglob("*.json")} if b.is_dir() else set()


def asks(lid: str) -> object:
    ptr = pointer(lid)
    return lines.question(ptr, lid, ptr["to"])


def round_trip(alpha: Path, beta: Path, monkeypatch, capsys):
    """beta sends alpha a line, alpha takes and closes it; beta takes the close-back."""
    lid = send(beta, alpha)
    assert lid in ctx(call("UserPromptSubmit", alpha))
    capsys.readouterr()
    assert cli.main(["line", "close", lid, "--as", "done"]) == 0
    back = capsys.readouterr().out.strip()
    assert lines.ID.match(back)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(beta))
    assert back in ctx(call("UserPromptSubmit", beta))
    return lid, back


# Acceptance 1, N3: every pointer a writer makes passes the take's question.

def test_n3_every_pointer_a_writer_makes_passes_the_question(two, monkeypatch, capsys):
    alpha, beta = two
    lid, back = round_trip(alpha, beta, monkeypatch, capsys)
    text = lines.send_text(state(), str(alpha), "a plain word")
    made = [lid, back, text]
    before = box_files(alpha) | box_files(beta)
    assert cli.main(["line", "close", back, "--as", "done"]) == 0        # a notice: none back
    assert box_files(alpha) | box_files(beta) == before
    bad = forge(alpha, beta, name="0123456789ab", file="/nowhere/x.md")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(alpha))
    assert text in ctx(call("UserPromptSubmit", alpha))
    assert ctx(call("UserPromptSubmit", alpha)) == ""
    assert (bad.parent / "aside" / bad.name).exists()
    (report,) = box_files(beta) - before - {back}
    made.append(report)
    for m in made:
        assert asks(m) is None, m


def test_n3_every_pointer_from_a_records_folder_passes_the_question(pair, monkeypatch, capsys):
    alpha, beta, rec = pair
    lid = lines.send(state(), str(alpha), str(rec_intake(rec)), str(beta))
    assert asks(lid) is None and lid in ctx(call("UserPromptSubmit", alpha))
    capsys.readouterr()
    assert cli.main(["line", "close", lid, "--as", "done"]) == 0
    back = capsys.readouterr().out.strip()
    assert lines.ID.match(back) and asks(back) is None


def test_n3_a_writer_refuses_what_the_take_would_set_aside(two, monkeypatch):
    alpha, beta = two
    monkeypatch.setattr(lines, "render", lambda ptr: None)
    with pytest.raises(lines.Refused) as e:
        send(beta, alpha)
    assert "too long to print" in str(e.value)
    with pytest.raises(lines.Refused) as e:
        lines.send_text(state(), str(alpha), "a word")
    assert "too long to print" in str(e.value)
    assert box_files(alpha) == set()


def test_n3_a_close_whose_line_back_fails_closes_and_sends_nothing(two, monkeypatch, capsys):
    alpha, beta = two
    lid = send(beta, alpha)
    real = lines.render
    monkeypatch.setattr(lines, "render", lambda ptr: None if "closes" in ptr else real(ptr))
    capsys.readouterr()
    assert cli.main(["line", "close", lid, "--as", "done"]) == 0
    out = capsys.readouterr().out
    assert "no line back" in out and "too long to print" in out
    assert lines.show(state(), lid)["state"] == "closed as done"
    assert box_files(beta) == set()


# Acceptance 2, N1: a close of a close-back writes no pointer, and with `--note` is refused.

def test_n1_close_of_a_close_back_writes_no_pointer_and_says_so(two, monkeypatch, capsys):
    alpha, beta = two
    lid, back = round_trip(alpha, beta, monkeypatch, capsys)
    assert lines.show(state(), back)["state"] == "printed"            # a notice is not open
    before = box_files(alpha) | box_files(beta)
    with pytest.raises(SystemExit) as e:
        cli.main(["line", "close", back, "--as", "done", "--note", "thanks"])
    err = capsys.readouterr().err
    assert e.value.code == 2 and "agentik session line send" in err and "notice" in err
    assert lines.show(state(), back)["state"] == "printed"
    assert cli.main(["line", "close", back, "--as", "done"]) == 0
    out = capsys.readouterr().out.strip()
    assert out.startswith(f"line close: {back} closed as done; no line back") and "notice" in out
    assert lines.show(state(), back)["state"] == "closed as done"
    assert box_files(alpha) | box_files(beta) == before


def test_n1_a_printed_text_line_lists_as_printed(two, capsys):
    alpha, beta = two
    lid = lines.send_text(state(), str(alpha), "a plain word")
    assert lines.show(state(), lid)["state"] == "waiting"
    assert lid in ctx(call("UserPromptSubmit", alpha))
    assert cli.main(["line", "list", "--json"]) == 0
    (item,) = json.loads(capsys.readouterr().out)["to"]
    assert item["state"] == "printed"


# Acceptance 3, N2: an old install's second close-back is printed.

def test_n2_an_old_installs_second_close_back_is_printed(two):
    alpha, beta = two
    p = forge(alpha, beta, name="0123456789ab", head="line abcdefabcdef closed as done",
              closes="abcdefabcdef")                        # file under beta, its `from`
    assert ctx(call("UserPromptSubmit", alpha)) == said("0123456789ab", "beta",
                                                        "line abcdefabcdef closed as done")
    assert not (p.parent / "aside" / p.name).exists()


def test_n2_a_close_back_under_neither_is_set_aside(two):
    alpha, beta = two
    p = forge(alpha, beta, file="/nowhere/x.md", closes="abcdefabcdef")
    assert ctx(call("UserPromptSubmit", alpha)) == ""
    assert (p.parent / "aside" / p.name).exists()


# Acceptance 4, N3: a take with no answer from the resolver leaves the pointer waiting.

def test_n3_no_answer_leaves_the_pointer_waiting(two, monkeypatch):
    alpha, beta = two
    p = forge(alpha, beta, file="/nowhere/x.md")
    real = records.answer
    monkeypatch.setattr(records, "answer", lambda f: records._failed(str(f), "timed out"))
    assert ctx(call("UserPromptSubmit", alpha)) == ""
    assert p.exists() and not (p.parent / "aside").exists() and box_files(beta) == set()
    monkeypatch.setattr(records, "answer", real)
    assert ctx(call("UserPromptSubmit", alpha)) == ""
    assert (p.parent / "aside" / p.name).exists()


# Acceptance 5, N4: a set-aside pointer writes its sender one line and no second.

@pytest.mark.parametrize("fields,why", [
    ({"file": "/nowhere/x.md"}, "its file is outside"),
    ({"sent": "now"}, "no pointer"),
    ({"to": "/nowhere/else"}, "another checkout's"),
])
def test_n4_one_line_to_the_sender_and_no_second(two, monkeypatch, fields, why):
    alpha, beta = two
    forge(alpha, beta, **fields)
    for _ in range(3):
        assert ctx(call("UserPromptSubmit", alpha)) == ""
    forge(alpha, beta, **fields)                                  # the same line, again
    assert ctx(call("UserPromptSubmit", alpha)) == ""
    (rid,) = box_files(beta)
    rep = pointer(rid)
    assert rep["head"] == f"line 0123456789ab to alpha was set aside ({why})"
    assert rep["tool"] is True and rep["form"] == "text" and "by" not in rep
    assert rep["to"] == str(beta.resolve())
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(beta))
    assert ctx(call("UserPromptSubmit", beta)) == said(rid, "no checkout", rep["head"])


def test_n4_a_gone_sender_or_a_text_line_set_aside_writes_nothing(two, tmp_path):
    alpha, beta = two
    forge(alpha, beta, name="0123456789ab", **{"from": str(tmp_path / "gone")})
    b = lines.box(state(), str(alpha.resolve()))
    (b / "abcdefabcdef.json").write_text(json.dumps(
        {"id": "abcdefabcdef", "to": str(alpha.resolve()), "head": "", "sent": 1.0,
         "form": "text"}))
    assert ctx(call("UserPromptSubmit", alpha)) == ""
    assert {p.name for p in (b / "aside").iterdir()} == {"0123456789ab.json",
                                                          "abcdefabcdef.json"}
    assert [p for p in Path(state(), "lines").rglob("*.json")
            if p.parent.name != "aside"] == []


# Acceptance 6, N1 and N4: the prune takes a printed notice and a set-aside pointer at 14 days.

def test_prune_takes_printed_notices_and_set_aside_at_14_days(two, tmp_path):
    alpha, beta = two
    a = str(alpha.resolve())
    old, now = time.time() - 15 * DAY, time.time() - 13 * DAY
    printed_old = lines.send_text(state(), a, "old word", now=old)
    printed_new = lines.send_text(state(), a, "new word", now=now)
    request_old = lines.send(state(), a, send_file(beta), str(beta), now=old)
    back_old = forge(alpha, beta, name="abcdefabcdef", closes="0123456789ab",
                     head="line 0123456789ab closed as done", sent=old).stem
    for _ in range(4):
        lines.take(state(), {"session_id": "s"}, {"CLAUDE_PROJECT_DIR": a})
    aside_old = forge(alpha, beta, name="111111111111", file="/nowhere/x.md", sent=old).stem
    aside_new = forge(alpha, beta, name="222222222222", file="/nowhere/y.md", sent=now).stem
    assert lines.take(state(), {"session_id": "s"}, {"CLAUDE_PROJECT_DIR": a}) is None
    unprinted = lines.send_text(state(), a, "never printed", now=old)
    b = lines.box(state(), a)
    assert {aside_old, aside_new} <= {p.stem for p in (b / "aside").iterdir()}
    assert unprinted in {p.stem for p in b.glob("*.json")}
    for p in b.rglob("*.json"):
        os.utime(p, (1.0, 1.0))                                    # any file's age
    gate._prune(state(), time.time())
    kept = {p.stem for p in b.rglob("*.json")}
    assert {printed_new, request_old, unprinted, aside_new} <= kept
    assert not {printed_old, back_old, aside_old} & kept


def send_file(co: Path) -> str:
    f = co / "x.md"
    f.write_text("a request\n")
    return str(f)


# Acceptance 7, N4: `sent` shows a set-aside row.

def test_sent_shows_a_set_aside_row(two, monkeypatch, capsys):
    alpha, beta = two
    forge(alpha, beta, file="/nowhere/x.md")
    call("UserPromptSubmit", alpha)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(beta))
    capsys.readouterr()
    assert cli.main(["line", "list", "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert {"id": "0123456789ab", "state": "set aside"} in doc["sent"]
    assert cli.main(["line", "list"]) == 0
    out = capsys.readouterr().out
    assert "sent: 1" in out and "0123456789ab  set aside" in out


# Acceptance 8, N5: a line's head is its first line that says something.

@pytest.mark.parametrize("text,head", [
    ("---\nstatus: proposed\nowner: someone\n---\n\n# The gate's wall ##\nbody", "The gate's wall"),
    ("---\n\n## fix the wall\n", "fix the wall"),
    ("===\n- - -\n#\n   ### three marks\n", "three marks"),
    ("Title\n=====\nbody", "Title"),
    ("#hashtag first\n", "#hashtag first"),
    ("---\nno end of the front matter\n", "no end of the front matter"),
])
def test_n5_the_head_skips_front_matter_and_rules(two, text, head):
    alpha, beta = two
    lid = send(beta, alpha, text)
    assert pointer(lid)["head"] == head


# Review 1's F1: a pointer the take leaves waiting is waiting everywhere.

def test_f1_a_line_left_waiting_lists_waiting_shows_in_sent_and_closes(pair, monkeypatch,
                                                                        capsys):
    alpha, beta, rec = pair
    lid = lines.send(state(), str(alpha), str(rec_intake(rec)), str(beta))
    monkeypatch.setattr(records, "answer", lambda f: records._failed(str(f), "timed out"))
    assert ctx(call("UserPromptSubmit", alpha)) == ""
    assert lines.show(state(), lid)["state"] == "waiting"
    capsys.readouterr()
    assert cli.main(["line", "list", "--json"]) == 0
    (item,) = json.loads(capsys.readouterr().out)["to"]
    assert item["id"] == lid and item["state"] == "waiting"
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(beta))
    assert cli.main(["line", "list", "--json"]) == 0
    assert [(i["id"], i["state"]) for i in json.loads(capsys.readouterr().out)["sent"]] \
        == [(lid, "waiting")]
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(alpha))
    assert cli.main(["line", "close", lid, "--as", "done"]) == 0
    assert lines.ID.match(capsys.readouterr().out.strip())
    assert lines.show(state(), lid)["state"] == "closed as done"
    assert not (lines.box(state(), str(alpha)) / "aside").exists()


# Review 1's F2, the coordinator's ruling: the prune never trusts a `sent` past now.

def test_f2_a_sent_in_the_future_or_infinite_is_aged_by_its_file(two):
    alpha, beta = two
    a = str(alpha.resolve())
    b = lines.box(state(), a)
    future = lines.send_text(state(), a, "a word from the future", now=1e15)
    (b / "abcdefabcdef.json").write_text(json.dumps(
        {"id": "abcdefabcdef", "to": a, "head": "an endless word", "sent": float("inf"),
         "form": "text"}))
    for _ in range(2):
        assert lines.take(state(), {"session_id": "s"}, {"CLAUDE_PROJECT_DIR": a})
    aside = forge(alpha, beta, name="111111111111", file="/nowhere/x.md", sent=1e15).stem
    assert lines.take(state(), {"session_id": "s"}, {"CLAUDE_PROJECT_DIR": a}) is None
    names = {future, "abcdefabcdef", aside}
    assert names <= {p.stem for p in b.rglob("*.json")}
    gate._prune(state(), time.time())                         # fresh files stay
    assert names <= {p.stem for p in b.rglob("*.json")}
    for p in b.rglob("*.json"):
        os.utime(p, (1.0, 1.0))
    gate._prune(state(), time.time())
    assert not names & {p.stem for p in b.rglob("*.json")}
